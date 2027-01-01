import ctypes as c
import os
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import Mock, patch
from zlib import crc32

from zoia_lib.backend import zoib, zoib_packages as installer, zoib_release as release


class TestPackages(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.info = zoib.DeviceInfo(release.BASE_VERSION, release.BUILD_ID, release.RUNTIME_CHECKSUM,
                                    dict(release.REQUIRED_PACKAGES))
        self.packages = {name: name.encode() for name in release.PACKAGES}
        self.card = {name + ".ZPK": name.encode() for name in self.info.packages}
        self.card["BOOT.ZBX"] = b"boot"
        self.loads = []
        self.writes = []
        self.sdk = Mock()
        self.sdk.zoib_create.return_value = self.sdk.zoib_ping.return_value = zoib.OK
        self.sdk.zoib_pkg_install.side_effect = self.load
        self.contracts = {
            "ZBASE": [("ZMOD", 2, 9, True), ("SDFS", 1, 7, True), ("SCHED", 1, 3, False)],
            "MONITOR": [("MIDI", 2, 1, True)],
            "SDMIDI": [("SDFS", 1, 7, False), ("MIDI", 2, 1, False)],
            "SYNC_LFO": [("ZMOD", 2, 9, False)],
        }
        self.sdk.zoib_pkg_info_with_interfaces.side_effect = self.inspect
        self.sdk.zoib_sd_create.return_value = zoib.OK
        self.sdk.zoib_sd_get.side_effect = self.read
        self.sdk.zoib_sd_put.side_effect = self.write
        self.sdk.zoib_strerror.return_value = b"timeout"
        self.enterContext(patch.object(zoib, "load_sdk", return_value=self.sdk))
        self.probe = self.enterContext(patch.object(zoib, "_device_info", return_value=self.info))
        self.release = self.enterContext(patch.object(installer, "_release_files", return_value=(b"boot", self.packages)))

    def inspect(self, pointer, output, visitor, context):
        blob = pointer._obj
        name = bytes(blob.bytes[:blob.size])
        info = output._obj
        info.name = name
        info.build_id[:] = bytes.fromhex(release.BUILD_ID)
        info.crc = release.PACKAGES[name.decode()].crc
        for key, version, slots, provided in self.contracts.get(name.decode(), ()):
            item = zoib.ZoibPackageInterface(key.encode(), version, slots, provided)
            self.assertEqual(visitor(context, c.byref(item)), zoib.OK)
        return zoib.OK

    def load(self, session, pointer, output):
        blob = c.cast(pointer, c.POINTER(zoib.ZoibBlob)).contents
        data = bytes(blob.bytes[:blob.size])
        item = c.cast(output, c.POINTER(zoib.ZoibInstallItem)).contents
        item.package.name = data
        item.package.crc = crc32(data)
        self.loads.append(data.decode())
        return zoib.OK

    def read(self, sd, name, buffer, capacity, count):
        if name.decode() not in self.card:
            return installer.NOT_FOUND
        data = self.card[name.decode()]
        buffer[:len(data)] = data
        count._obj.value = len(data)
        return zoib.OK

    def write(self, sd, name, buffer, size, overwrite, count):
        self.assertEqual(overwrite, int(name.decode() in self.card))
        self.writes.append(name.decode())
        self.card[name.decode()] = bytes(buffer[:size])
        count._obj.value = size
        return zoib.OK

    def install(self, persistent=True, extras=None, pedal=False):
        request = installer.PackageInstall(self.info, self.root if persistent else None,
                                           extras=extras, pedal_confirmed=pedal)
        return installer.install_packages(Mock(), Event(), request, Mock())

    def test_extra_only_touches_selected_files_and_keeps_baseline_unchanged(self):
        self.card["PATCHMID.ZPK"] = b"custom version"
        self.card["NAM.ZPK"] = b"custom module"
        self.card["OTHER.ZPK"] = b"future module"
        self.info.packages.update(NAM=1, OTHER=2)
        del self.info.packages["SDMIDI"]
        previous = dict(self.card)
        self.install(extras=("SYNC_LFO", "TRANSPRT"))
        self.assertEqual(self.card, {**previous, "SYNC_LFO.ZPK": b"SYNC_LFO", "TRANSPRT.ZPK": b"TRANSPRT"})
        self.assertEqual(self.loads, ["SDMIDI", "TRANSPRT", "SYNC_LFO"])
        self.assertEqual(self.release.call_args.args[1], set(release.REQUIRED_PACKAGES) | {"TRANSPRT", "SYNC_LFO"})
        self.assertEqual(self.sdk.zoib_sd_get.call_count, 6)
        self.assertFalse(self.info.different)

    def test_wrong_interface_stops_before_helper_or_writes(self):
        del self.info.packages["SDMIDI"]
        for version, slots in [(1, 9), (2, 8)]:
            self.contracts["ZBASE"] = [("ZMOD", version, slots, True)]
            with self.assertRaisesRegex(RuntimeError, "SYNC_LFO needs ZMOD v2"):
                self.install(extras=("SYNC_LFO",))
        self.assertFalse(self.loads or self.writes)
        self.sdk.zoib_sd_create.assert_not_called()

    def test_card_provider_must_survive_reboot(self):
        del self.card["ZBASE.ZPK"]
        with self.assertRaisesRegex(RuntimeError, "ZBASE.ZPK on the card"):
            self.install(extras=("SYNC_LFO",))
        self.assertFalse(self.loads or self.writes)
        self.card["ZBASE.ZPK"] = b"ZBASE"
        self.install(extras=("SYNC_LFO",))
        self.assertEqual(self.writes, ["SYNC_LFO.ZPK"])

    def test_missing_inspection_and_corrupt_files_fail_closed(self):
        for inspector in (None, Mock(return_value=zoib.IO_ERROR)):
            self.sdk.zoib_pkg_info_with_interfaces = inspector
            with self.assertRaisesRegex(RuntimeError, "SDK|Cannot verify"):
                self.install(False, ("SYNC_LFO",))
        self.assertFalse(self.loads or self.writes)

    def test_provider_order_duplicates_and_unknown_builds(self):
        check = installer._dependencies
        with self.assertRaisesRegex(RuntimeError, "needs ZMOD"):
            check(self.contracts, {}, ["SYNC_LFO", "ZBASE"])
        with self.assertRaisesRegex(RuntimeError, "needs ZMOD"):
            check(self.contracts, {"ZBASE": 1}, ["SYNC_LFO"])
        self.assertEqual(check(self.contracts, {}, ["ZBASE", "SYNC_LFO"]), [])
        self.contracts["ZBASE"].append(("SCHED", 1, 3, True))
        with self.assertRaisesRegex(RuntimeError, "duplicates"):
            check(self.contracts, {}, ["ZBASE"])

    def test_delay_pair_needs_current_zbase_and_installs_buffer_first(self):
        self.info.packages["ZBASE"] = 0xDF55F564
        self.assertIn("matching ZBase", installer.extras_unavailable_reason(self.info))
        self.info.packages["ZBASE"] = release.REQUIRED_PACKAGES["ZBASE"]
        self.install(extras=("HEAD", "BUFFER"))
        self.assertEqual(self.loads, ["BUFFER", "HEAD"])
        self.assertEqual(self.card["BUFFER.ZPK"], b"BUFFER")
        self.assertEqual(self.card["HEAD.ZPK"], b"HEAD")

    def test_stage_transport_update_and_poly_pitch_together_for_reboot(self):
        self.info.packages["TRANSPRT"] = 0x0A323B84
        self.card["TRANSPRT.ZPK"] = b"previous transport"
        message = self.install(extras=("TRANSPRT", "PITCHCV"))
        self.assertIn("Reboot ZOIA to activate TRANSPRT, PITCHCV", message)
        self.assertFalse(self.loads)
        self.assertEqual(self.card["TRANSPRT.ZPK"], b"TRANSPRT")
        self.assertEqual(self.card["PITCHCV.ZPK"], b"PITCHCV")
        backup, = self.root.glob("*/TRANSPRT.ZPK")
        self.assertEqual(backup.read_bytes(), b"previous transport")
        self.assertEqual(release.MODULE_PACKAGES[193], "PITCHCV")

    def test_required_install_ignores_optional_versions_and_unknown_files(self):
        self.info.packages.update(CONV=0, OTHER=0)
        self.card.update({"CONV.ZPK": b"old", "OTHER.ZPK": b"unknown"})
        self.install()
        self.assertFalse(self.writes)
        self.assertEqual(self.sdk.zoib_sd_get.call_count, 7)
        self.assertEqual(self.release.call_args.args[1], set(release.REQUIRED_PACKAGES))

    def test_empty_or_invalid_extra_selection_cannot_fall_back_to_required(self):
        for extras in ((), ("PATCH",), ("PANEL",), ("SDMIDI",), ("SLOPE", "UNKNOWN"), ("NAM",), ("CONV",)):
            with self.assertRaises(ValueError):
                self.install(extras=extras)
        self.release.assert_not_called()
        self.assertFalse(self.writes)
        self.assertFalse(self.loads)

    def test_optional_dependencies_do_not_trigger_required_repairs(self):
        del self.info.packages["ZBASE"]
        with self.assertRaisesRegex(RuntimeError, "ZBase"):
            self.install(extras=("SLOPE",))
        self.release.assert_not_called()
        self.assertFalse(self.loads)

    def test_pedal_extras_can_load_without_patch_services_or_card(self):
        del self.info.packages["PATCHMID"]
        self.install(False, ("NAM", "CONV"), pedal=True)
        self.assertEqual(self.loads, ["NAM", "CONV"])
        self.sdk.zoib_sd_create.assert_not_called()

    def test_optional_update_only_stages_selected_files_and_backs_up(self):
        self.info.packages["SLOPE"] = 123
        self.card["SLOPE.ZPK"] = b"prior"
        with self.assertRaisesRegex(RuntimeError, "reboot"):
            self.install(False, ("SLOPE",))
        self.assertIn("Reboot", self.install(extras=("SLOPE",)))
        self.assertFalse(self.loads)
        self.assertEqual(self.writes, ["SLOPE.ZPK"])
        self.assertEqual(next(self.root.rglob("SLOPE.ZPK")).read_bytes(), b"prior")

    def test_standalone_patch_blocks_combined_service_before_writing(self):
        self.card["PATCH.ZPK"] = b"standalone"
        del self.card["PATCHMID.ZPK"]
        with self.assertRaisesRegex(RuntimeError, "standalone PATCH"):
            self.install()
        self.assertFalse(self.writes)
        self.assertEqual(self.card["PATCH.ZPK"], b"standalone")

    def test_required_services_load_once_and_persist_on_card(self):
        for name in ("PATCHMID", "PANEL", "SDMIDI"):
            del self.card[name + ".ZPK"]
            del self.info.packages[name]
        self.assertIn("verified", self.install())
        self.assertEqual(self.loads, ["SDMIDI", "PATCHMID", "PANEL"])
        self.assertEqual(self.writes, ["PATCHMID.ZPK", "PANEL.ZPK", "SDMIDI.ZPK"])
        self.assertEqual(self.sdk.zoib_sd_get.call_count, 10)
        self.sdk.zoib_sd_destroy.assert_called_once()
        self.assertFalse(list(self.root.iterdir()))

    def test_temporary_install_in_dependency_order_never_touches_sd(self):
        for name in ("ZBASE", "PATCHMID", "PANEL", "SDMIDI"):
            del self.info.packages[name]
        self.assertIn("until reboot", self.install(False))
        self.assertEqual(self.loads, ["ZBASE", "PATCHMID", "PANEL", "SDMIDI"])
        self.sdk.zoib_sd_create.assert_not_called()

    def test_back_up_and_stage_different_package_for_reboot(self):
        self.info.packages.update(PATCHMID=0, SDMIDI=123)
        self.card["PATCHMID.ZPK"] = b"custom"
        with self.assertRaisesRegex(RuntimeError, "reboot"):
            self.install(False)
        self.assertIn("Reboot", self.install())
        self.assertEqual(self.writes, ["PATCHMID.ZPK"])
        self.assertEqual(next(self.root.rglob("PATCHMID.ZPK")).read_bytes(), b"custom")
        self.assertFalse(self.loads)
        self.assertIn("already match", self.install())
        self.assertEqual(len(self.writes), 1)

    def test_failed_backup_stops_before_any_write(self):
        del self.card["PANEL.ZPK"]
        self.card["PATCHMID.ZPK"] = b"custom"
        with patch.object(Path, "write_bytes", side_effect=OSError("disk full")):
            with self.assertRaisesRegex(OSError, "disk full"):
                self.install()
        self.assertFalse(self.writes)
        self.sdk.zoib_sd_destroy.assert_called_once()

    def test_bad_readback_or_timeout_stops_before_next_write(self):
        for timeout in (False, True):
            with self.subTest(timeout=timeout):
                self.card.update({"PANEL.ZPK": b"old", "PATCHMID.ZPK": b"old"})
                def broken_write(*args):
                    self.write(*args)
                    self.card["PATCHMID.ZPK"] = b"partial"
                    return zoib.TIMEOUT if timeout else zoib.OK

                self.writes.clear()
                self.sdk.zoib_sd_put.side_effect = broken_write
                with self.assertRaisesRegex(RuntimeError, "PATCHMID.ZPK may be incomplete.*Backups"):
                    self.install()
                self.assertEqual(self.writes, ["PATCHMID.ZPK"])

    def test_bad_boot_or_unavailable_sd_never_writes(self):
        self.card["BOOT.ZBX"] = b"other"
        with self.assertRaisesRegex(RuntimeError, "boot.zbx"):
            self.install()
        self.sdk.zoib_sd_get.side_effect = None
        self.sdk.zoib_sd_get.return_value = zoib.BAD_VERSION
        with self.assertRaisesRegex(RuntimeError, "SdMidi"):
            self.install()
        self.assertFalse(self.writes)

    def test_changed_device_or_incompatible_setup_stops_before_loading(self):
        original = self.info
        for change in (dict(build_id="unknown"), dict(runtime_checksum=0), dict(packages={}),
                       dict(inventory_error="unknown")):
            self.info = replace(original, **change)
            with self.assertRaises(RuntimeError):
                self.install()
        self.release.assert_not_called()
        self.info = original
        self.probe.return_value = replace(original, packages={"MONITOR": 1})
        with self.assertRaisesRegex(RuntimeError, "changed"):
            self.install()
        self.assertFalse(self.loads)
        self.assertFalse(self.writes)


class TestReleaseSource(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("ZOIB_RELEASE_ZIP"), "set ZOIB_RELEASE_ZIP for native inspection")
    def test_pinned_package_interfaces(self):
        archive = Path(os.environ["ZOIB_RELEASE_ZIP"])
        self.assertTrue(archive.is_file())
        _, packages = installer._release_files(archive, release.PACKAGES)
        sdk = zoib.load_sdk()
        contracts = {name: installer._interfaces(sdk, name, data) for name, data in packages.items()}
        self.assertEqual(installer._dependencies(contracts, {}, tuple(release.PACKAGES)), [])
        self.assertEqual(installer._dependencies(contracts, release.REQUIRED_PACKAGES, ("PLAN",)), ["ZBASE"])
        self.assertIn(("ZCLEAR", 1, 1, False), contracts["PLAN"])
        with self.assertRaisesRegex(RuntimeError, "PLAN needs ZCLEAR"):
            installer._dependencies(contracts, {}, ("PLAN",))
        with self.assertRaisesRegex(RuntimeError, "Cannot verify"):
            installer._interfaces(sdk, "PLAN", packages["ZBASE"])

    def test_untrusted_archive_never_reaches_device(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "release.zip"
            path.write_bytes(b"incorrect")
            with self.assertRaisesRegex(ValueError, "checksum"):
                installer._release_files(path, {"PATCHMID"})

    @patch.object(installer.requests, "get")
    def test_download_is_bounded_and_verified(self, get):
        stream = get.return_value.__enter__.return_value
        for data, reason in ((b"corrupt", "checksum"), (bytes(installer.MAX_ARCHIVE + 1), "size")):
            stream.iter_content.return_value = [data]
            with self.assertRaisesRegex(ValueError, reason):
                installer._release_files(None, {"PATCHMID"})
        self.assertEqual(get.call_args.args, (release.DOWNLOAD_URL,))
