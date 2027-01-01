import ctypes as c
from threading import Event
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from zoia_lib.backend import zoib, zoib_release as release
from zoia_lib.interface import ZOIALibrarian_midi as midi


class TestMonitor(unittest.TestCase):
    def setUp(self):
        self.sdk = Mock()
        self.sdk.zoib_create.return_value = zoib.OK
        self.sdk.zoib_ping.return_value = zoib.OK
        self.sdk.zoib_status.side_effect = self.status
        self.sdk.zoib_packages.side_effect = self.inventory
        self.packages = dict(release.REQUIRED_PACKAGES, SLOPE=123)
        loader = patch.object(zoib, "load_sdk", return_value=self.sdk)
        loader.start()
        self.addCleanup(loader.stop)

    @staticmethod
    def status(session, output):
        status = c.cast(output, c.POINTER(zoib.ZoibStatus)).contents
        status.version = b"0541"
        status.build_id[:] = bytes.fromhex(release.BUILD_ID)
        status.runtime_checksum = 0xABCDEF01
        return zoib.OK

    def inventory(self, session, visit, context):
        for name, crc in self.packages.items():
            package = zoib.ZoibLivePackage(name=name.encode(), crc=crc)
            self.assertEqual(visit(context, c.pointer(package)), zoib.OK)
        return zoib.OK

    def test_metrics_copy_signed_values_and_discard_incomplete_samples(self):
        def sample(session, query, visit, context):
            self.assertEqual(query, b".state")
            item = zoib.ZoibMetric(package=b"NAM", name=b"state", value=b"-2", raw=0xfffffffe,
                                   instance=1, module=3, page=0, cell=7)
            self.assertEqual(visit(context, c.pointer(item)), zoib.OK)
            item.value = b"2"
            return result

        self.sdk.zoib_metrics.side_effect = sample
        result = zoib.OK
        self.assertEqual(zoib.read_metrics(Mock(), Event(), ".state"),
                         [zoib.Metric("NAM", "state", "-2", (3, 0, 7))])
        result = zoib.STALE
        with self.assertRaisesRegex(RuntimeError, "patch changed"):
            zoib.read_metrics(Mock(), Event(), ".state")

    def test_older_abi5_library_still_reads_inventory(self):
        del self.sdk.zoib_metrics
        info = zoib.read_device_info(Mock(), Event())
        self.assertFalse(info.metrics_available)
        self.assertEqual(info.packages, self.packages)

    def test_inventory_is_independent_of_patch_service(self):
        self.packages.pop("PATCHMID")
        self.packages["PANEL"] ^= 1
        info = zoib.read_device_info(Mock(), Event())
        self.assertTrue(info.known_build)
        self.assertEqual(info.firmware, "5.41")
        self.assertEqual(info.runtime_checksum, 0xABCDEF01)
        self.assertEqual(info.packages, self.packages)
        self.assertEqual(info.missing, ["PATCHMID"])
        self.assertEqual(info.different, ["PANEL"])
        self.sdk.zoib_patch_create.assert_not_called()
        self.sdk.zoib_destroy.assert_called_once()

    def test_inventory_failure_keeps_firmware_without_inventing_missing_packages(self):
        self.sdk.zoib_packages.side_effect = None
        self.sdk.zoib_packages.return_value = zoib.TIMEOUT
        self.sdk.zoib_strerror.return_value = b"timeout"
        info = zoib.read_device_info(Mock(), Event())
        self.assertTrue(info.known_build)
        self.assertIn("timeout", info.inventory_error)
        self.assertFalse(info.missing)

    def test_no_reply_or_incompatible_monitor_never_blames_patchmid(self):
        for result, message in ((zoib.TIMEOUT, "No response"), (zoib.BAD_VERSION, "Incompatible Monitor"),
                                (zoib.NO_SERVICE, "monitor.zpk")):
            with self.subTest(result=result):
                self.sdk.zoib_ping.return_value = result
                with self.assertRaisesRegex(RuntimeError, message):
                    zoib.read_device_info(Mock(), Event())
        self.sdk.zoib_packages.assert_not_called()

    def test_patch_protocol_mismatch_is_distinct(self):
        self.sdk.zoib_patch_create.return_value = zoib.OK
        self.sdk.zoib_patch_observe.return_value = zoib.BAD_VERSION
        with self.assertRaisesRegex(RuntimeError, "Incompatible PatchMid"):
            zoib.read_active_slot(Mock(), Event())

    def test_meter_negotiated_once_then_no_ping_or_patch_scan(self):
        def features(handle, pointer):
            c.cast(pointer, c.POINTER(c.c_uint32))[0] = zoib.PATCH_METER
            return zoib.OK

        def meter(handle, pointer):
            c.cast(pointer, c.POINTER(zoib.ZoibMeter))[0] = zoib.ZoibMeter(40, 800, 1)
            return zoib.OK

        self.sdk.zoib_patch_create.return_value = zoib.OK
        self.sdk.zoib_patch_features.side_effect = features
        self.sdk.zoib_patch_meter.side_effect = meter
        first = zoib.read_active_status(Mock(), Event(), probe=True)
        self.assertIsInstance(first, zoib.ZoibMeter)
        reading = zoib.read_active_status(Mock(), Event(), fast=True)
        self.assertEqual((reading.slot, reading.dsp_tenths, reading.dsp_source), (40, 800, 1))
        self.sdk.zoib_patch_meter.side_effect = None
        self.sdk.zoib_patch_meter.return_value = zoib.BUSY
        with self.assertRaisesRegex(RuntimeError, "busy"):
            zoib.read_active_status(Mock(), Event(), fast=True)
        self.sdk.zoib_patch_features.assert_called_once()
        self.sdk.zoib_ping.assert_called_once()
        self.sdk.zoib_patch_observe.assert_not_called()

    def test_older_patchmid_uses_original_status_request(self):
        self.sdk.zoib_patch_create.return_value = zoib.OK
        self.sdk.zoib_patch_observe.return_value = zoib.OK
        for result in (zoib.NOT_SUPPORTED, zoib.OK):
            self.sdk.zoib_patch_features.return_value = result
            self.assertIsInstance(zoib.read_active_status(Mock(), Event(), probe=True), zoib.ZoibObservation)
        self.sdk.zoib_patch_meter.assert_not_called()

    def test_slot_and_dsp_are_read_with_one_observation(self):
        def observe(handle, pointer):
            result = c.cast(pointer, c.POINTER(zoib.ZoibObservation)).contents
            result.slot, result.dsp_source, result.dsp_tenths = 40, 2, 814
            return zoib.OK

        self.sdk.zoib_patch_create.return_value = zoib.OK
        self.sdk.zoib_patch_observe.side_effect = observe
        info = zoib.read_active_status(Mock(), Event())
        self.assertEqual((info.slot, info.dsp_source, info.dsp_tenths), (40, 2, 814))
        self.sdk.zoib_patch_observe.assert_called_once()
        self.sdk.zoib_patch_get.assert_not_called()


class TestSetupPanel(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication(["test", "-platform", "offscreen"])
        self.tab = midi.LiveEditorTab(None)
        self.addCleanup(self.tab.close)
        self.addCleanup(self.tab.shutdown)
        connection = self.tab.connection
        connection.ports = lambda: (["From pedal"], ["To pedal"])
        connection.receive = lambda: iter(())
        connection.connect = lambda i, o: self.set_ports(i, o)
        connection.close = lambda: self.set_ports(None, None)
        self.tab.refresh_ports()
        self.tab.input_port.setCurrentIndex(1)
        self.tab.output_port.setCurrentIndex(1)
        self.info = zoib.DeviceInfo("5.41", release.BUILD_ID, release.RUNTIME_CHECKSUM, dict(release.REQUIRED_PACKAGES))
        info = patch.object(midi, "read_device_info", return_value=self.info)
        slot = patch.object(midi, "read_active_status", return_value=zoib.ZoibObservation(
            slot=7, dsp_tenths=802, dsp_source=1))
        self.read_info = info.start()
        self.slot = slot.start()
        self.addCleanup(info.stop)
        self.addCleanup(slot.stop)

    def set_ports(self, i, o):
        self.tab.connection.input, self.tab.connection.output = i, o

    def finish(self):
        loop = QEventLoop()
        self.tab.transfer.finished.connect(loop.quit)
        QTimer.singleShot(2000, loop.quit)
        loop.exec()
        self.assertIsNone(self.tab.transfer)

    def test_connect_auto_checks_and_slot_poll_does_not_repeat_inventory(self):
        self.tab.connect_button.click()
        self.finish()
        self.assertIn(release.VERSION, self.tab.firmware.text())
        self.assertIn("PATCHMID", self.tab.packages.text())
        self.assertIn("Ready", self.tab.setup_status.text())
        self.assertEqual(self.tab.active_slot.text(), "007")
        self.assertEqual(self.tab.dsp.text(), "DSP 80.2% (grid meter)")
        self.slot.return_value = zoib.ZoibObservation(slot=40, dsp_source=2, dsp_tenths=915)
        self.tab.read_status.click()
        self.finish()
        self.assertEqual(self.tab.active_slot.text(), "040")
        self.assertEqual(self.tab.dsp.text(), "DSP 91.5% (last block)")
        self.read_info.assert_called_once()
        self.tab.connect_button.click()
        self.assertEqual(self.tab.dsp.text(), "DSP —")
        self.assertIsNone(self.tab.device_info)
        self.assertEqual(self.tab.packages.text(), "—")
        self.assertFalse(self.tab.recheck.isEnabled())

    @patch.object(midi, "read_metrics")
    def test_metrics_only_run_on_request(self, metrics):
        self.read_info.return_value = zoib.DeviceInfo(
            "5.41", release.BUILD_ID, release.RUNTIME_CHECKSUM, self.info.packages, metrics_available=True)
        self.tab.connect_button.click()
        self.finish()
        self.tab.read_status.click()
        self.finish()
        metrics.assert_not_called()
        self.assertFalse(self.tab.metrics_button.isHidden())
        metrics.return_value = [zoib.Metric("POWF", "hits", "47"),
                                zoib.Metric("CONV", "peak", "524288", (5, 2, 7))]
        self.tab.metrics_button.click()
        self.finish()
        metrics.assert_called_once()
        dialog = self.tab.findChild(midi.MetricsDialog)
        table = dialog.findChild(midi.QTreeWidget)
        self.assertEqual(table.topLevelItem(0).text(2), "47")
        self.assertEqual(table.topLevelItem(1).text(2), "≥ 524288 cycles")
        self.assertEqual(table.topLevelItem(1).text(5), "7")
        dialog.close()
        metrics.return_value = []
        self.tab.metrics_button.click()
        self.finish()
        self.assertIn("No active", self.tab.status.text())

    def test_idle_connection_and_tab_switches_do_not_query_the_pedal(self):
        self.tab.slot_timer.setInterval(15)
        self.tab.show()
        self.tab.connect_button.click()
        self.finish()
        self.assertFalse(self.tab.auto_refresh.isChecked())
        self.assertTrue(self.tab.timer.isActive())
        self.assertFalse(self.tab.slot_timer.isActive())
        self.tab.hide()
        self.tab.show()
        QTest.qWait(70)
        self.slot.assert_called_once()
        self.read_info.assert_called_once()
        self.assertIsNone(self.tab.transfer)

    def test_quick_refresh_starts_on_capable_device_and_honors_opt_out(self):
        self.info.packages.update(release.REQUIRED_PACKAGES)
        self.slot.return_value = zoib.ZoibMeter(40, 800, 1)
        self.tab.show()
        self.tab.connect_button.click()
        self.finish()
        self.assertTrue(self.slot.call_args.kwargs["probe"])
        self.assertIn("Quick refresh", self.tab.auto_refresh.text())
        self.assertIn(f"Ready. Required packages match ZoiB {release.VERSION}", self.tab.setup_status.text())
        self.assertTrue(self.tab.slot_timer.isActive())
        self.tab.slot_timer.timeout.emit()
        self.finish()
        self.assertEqual(self.slot.call_args.kwargs, {"fast": True, "probe": False})
        self.read_info.assert_called_once()
        self.tab.auto_refresh.click()
        self.tab.recheck.click()
        self.finish()
        self.assertFalse(self.tab.slot_timer.isActive())
        self.tab.auto_refresh.click()
        self.slot.side_effect = RuntimeError("No reply")
        self.tab.recheck.click()
        self.finish()
        self.assertFalse(self.tab.slot_timer.isActive())
        self.assertNotIn("Quick", self.tab.auto_refresh.text())

    def test_251_requires_loader_upgrade_before_midi_installs(self):
        old = dict(ZBASE=0x258399F8, MONITOR=0x81CF7B72, PATCH=0xBCFB888D,
                   PATCHMID=0xE9394716, PANEL=0xF327D6BD, SDMIDI=0x58DE00C5)
        self.read_info.return_value = zoib.DeviceInfo("5.41", release.BUILD_ID, 0x64C0848C, old)
        self.tab.connect_button.click()
        self.finish()
        self.assertEqual(set(self.read_info.return_value.different), set(old) - {"PATCH"})
        self.assertIn("boot.zbx", self.tab.setup_status.text())
        self.assertNotIn("matches 2.6.2", self.tab.firmware.text())
        self.assertFalse(self.tab.install_button.isEnabled())

    def test_standalone_patch_requires_removal(self):
        self.info.packages["PATCH"] = 0x5E057084
        self.tab.connect_button.click()
        self.finish()
        self.assertIn("standalone PATCH.ZPK", self.tab.setup_status.text())
        self.assertFalse(self.tab.install_button.isEnabled())

    def test_matching_loader_can_repair_mismatched_patch_services(self):
        self.info.packages.update(PATCHMID=0x706131FE)
        self.tab.connect_button.click()
        self.finish()
        self.assertEqual(self.info.different, ["PATCHMID"])
        self.assertIn("Install Required", self.tab.setup_status.text())
        self.assertNotIn("Quick refresh", self.tab.auto_refresh.text())
        self.assertFalse(self.tab.auto_refresh.isChecked())

    def test_auto_refresh_is_opt_in_and_resets_on_disconnect(self):
        self.tab.show()
        self.tab.connect_button.click()
        self.finish()
        self.tab.auto_refresh.click()
        self.assertTrue(self.tab.slot_timer.isActive())
        self.tab.slot_timer.timeout.emit()
        self.finish()
        self.assertEqual(self.slot.call_count, 2)
        self.tab.hide()
        self.assertFalse(self.tab.slot_timer.isActive())
        self.tab.show()
        self.assertTrue(self.tab.slot_timer.isActive())
        self.tab.midi_test_button.click()
        self.assertFalse(self.tab.slot_timer.isActive())
        self.tab.midi_test_button.click()
        self.assertTrue(self.tab.slot_timer.isActive())
        self.tab.auto_refresh.click()
        self.assertFalse(self.tab.slot_timer.isActive())
        self.tab.auto_refresh.click()
        self.tab.connect_button.click()
        self.assertFalse(self.tab.auto_refresh.isChecked())
        self.assertFalse(self.tab.slot_timer.isActive())

    def test_busy_pedal_during_slot_change_does_not_trigger_an_inventory(self):
        self.slot.side_effect = [zoib.ZoibMeter(40, 800, 1), zoib.DeviceBusy("Busy"), zoib.ZoibMeter(61, 400, 1)]
        self.tab.show()
        self.tab.connect_button.click()
        self.finish()
        for expected in ("Unavailable", "061"):
            self.tab.slot_timer.timeout.emit()
            self.finish()
            self.assertEqual(self.tab.active_slot.text(), expected)
            self.assertTrue(self.tab.slot_timer.isActive())
        self.read_info.assert_called_once()

    def test_missing_packages_and_changed_build_on_recheck(self):
        self.info.packages.pop("PATCHMID")
        self.tab.connect_button.click()
        self.finish()
        self.assertIn("patchmid.zpk", self.tab.setup_status.text())
        self.assertTrue(self.tab.install_button.isEnabled())
        self.slot.assert_not_called()
        self.read_info.return_value = zoib.DeviceInfo(
            "5.42", "ab" * 16, 2, dict(release.REQUIRED_PACKAGES, PATCHMID=123)
        )
        self.tab.recheck.click()
        self.finish()
        self.assertIn("unverified", self.tab.firmware.text())
        self.assertFalse(self.tab.install_button.isEnabled())
        self.assertIn("PATCH", self.tab.setup_status.text())
        self.assertIn("responds", self.tab.setup_status.text())
        self.assertNotIn("Ready", self.tab.setup_status.text())
        self.assertTrue(self.tab.read_button.isEnabled())

    def test_incompatible_slot_service_keeps_the_inventory(self):
        self.slot.side_effect = RuntimeError("Incompatible PatchMid MIDI protocol.")
        self.tab.connect_button.click()
        self.finish()
        self.assertIn("Incompatible PatchMid", self.tab.setup_status.text())
        self.assertIn("MONITOR", self.tab.packages.text())

    def test_midi_recovery_checks_the_new_device(self):
        self.read_info.side_effect = [RuntimeError("No response from ZoiB."), self.info]
        self.tab.connect_button.click()
        self.finish()
        self.assertIn("No response", self.tab.setup_status.text())
        self.assertIsNone(self.tab.device_info)
        self.tab.refresh_active_slot()
        # The first successful slot read after a timeout schedules a new inventory.
        loop = QEventLoop()
        self.tab.transfer.finished.connect(loop.quit)
        QTimer.singleShot(2000, loop.quit)
        loop.exec()
        if self.tab.transfer is not None:
            self.finish()
        self.assertEqual(self.read_info.call_count, 2)
        self.assertIn("Ready", self.tab.setup_status.text())

    def test_disconnect_cancels_check_and_preserves_midi_test(self):
        def wait_for_disconnect(connection, cancelled):
            cancelled.wait(2)
            return self.info

        self.read_info.side_effect = wait_for_disconnect
        self.tab.connect_button.click()
        self.tab.connect_button.click()
        self.app.processEvents()
        self.assertIsNone(self.tab.transfer)
        self.assertIsNone(self.tab.device_info)
        self.tab.input_port.setCurrentIndex(0)
        self.tab.connect_button.click()
        self.assertIsNone(self.tab.transfer)
        self.assertTrue(self.tab.send_controls.isEnabled())
        self.assertIn("both ports", self.tab.status.text())

    @patch.object(midi.zoib_packages, "install_packages")
    def test_install_requires_confirmation_and_refreshes_inventory(self, install):
        self.info.packages.pop("PATCHMID")
        self.tab.connect_button.click()
        self.finish()
        with patch.object(midi.QMessageBox, "exec", return_value=0):
            self.tab.install_button.click()
        install.assert_not_called()
        self.assertIsNone(self.tab.transfer)

        def choose_temporary():
            prompt = self.app.activeModalWidget()
            for button in prompt.buttons():
                if button.text() == "Load Until Reboot":
                    button.click()
                    return
            prompt.reject()

        install.return_value = "Loaded until reboot"
        self.read_info.return_value = zoib.DeviceInfo(
            "5.41", release.BUILD_ID, release.RUNTIME_CHECKSUM, dict(release.REQUIRED_PACKAGES)
        )
        QTimer.singleShot(0, choose_temporary)
        self.tab.install_button.click()
        self.assertTrue(self.tab.installing_packages)
        self.assertFalse(self.tab.connect_button.isEnabled())
        self.assertFalse(self.tab.read_button.isEnabled())
        self.assertFalse(self.tab.install_button.isEnabled())
        loop = QEventLoop()
        self.tab.transfer.finished.connect(loop.quit)
        QTimer.singleShot(2000, loop.quit)
        loop.exec()
        if self.tab.transfer is not None:
            self.finish()
        self.assertIsNone(install.call_args.args[2].backup_root)
        self.assertIn("Ready", self.tab.setup_status.text())
        self.assertIn("until reboot", self.tab.status.text())
        self.assertTrue(self.tab.connect_button.isEnabled())

    def test_unknown_and_changed_extras_do_not_affect_required_status(self):
        self.info.packages.update(SLOPE=123, FUTURE=456)
        self.tab.connect_button.click()
        self.finish()
        self.assertIn("Ready", self.tab.setup_status.text())
        self.assertNotIn("SLOPE", self.tab.packages.text())
        self.assertIn("FUTURE", self.tab.active_extras.text())
        self.assertIn("SLOPE", self.tab.active_extras.text())
        self.assertTrue(self.tab.extras_button.isEnabled())
        self.tab.connect_button.click()
        self.assertFalse(self.tab.extras_button.isEnabled())
        self.assertEqual(self.tab.active_extras.text(), "—")

    def test_system_packages_are_identified_but_installed_manually(self):
        self.info.packages.update(POWF=release.PACKAGES["POWF"].crc, SRAM=0, UNITY=0, PLAN=release.PACKAGES["PLAN"].crc)
        self.tab._show_device_info(self.info)
        self.tab._show_setup_status("")
        self.assertIn("Ready", self.tab.setup_status.text())
        details = self.tab.active_extras.toolTip().splitlines()
        self.assertTrue(any("POWF" in line and "matches ZoiB" in line for line in details))
        self.assertTrue(any("SRAM" in line and "differs from ZoiB" in line for line in details))
        self.assertTrue(any("PLAN" in line and "matches ZoiB" in line for line in details))
        self.assertTrue(any("UNITY" in line and "differs from ZoiB" in line for line in details))
        dialog = midi.ExtrasDialog(self.tab, self.info)
        self.addCleanup(dialog.close)
        for name in ("POWF", "SRAM", "UNITY", "PLAN"):
            self.assertNotIn(name, dialog.choices)
            self.assertNotIn(name, release.REQUIRED_PACKAGES)
            request = midi.zoib_packages.PackageInstall(self.info, None, extras=(name,))
            with self.assertRaises(ValueError):
                request.targets()

    def test_extras_dialog_requires_opt_in_and_limits_temporary_loading(self):
        self.info.packages.update(SLOPE=123, TRANSPRT=release.EXTRAS["TRANSPRT"].crc)
        dialog = midi.ExtrasDialog(self.tab, self.info)
        self.addCleanup(dialog.close)
        self.assertFalse(dialog.selected)
        self.assertFalse(dialog.save.isEnabled())
        self.assertFalse(dialog.temporary.isEnabled())
        self.assertTrue(set(dialog.choices).isdisjoint(release.REQUIRED_PACKAGES))
        self.assertFalse(dialog.choices["NAM"].isEnabled())
        dialog.pedal.click()
        dialog.choices["NAM"].click()
        self.assertEqual(dialog.selected, ("NAM",))
        dialog.pedal.click()
        self.assertFalse(dialog.selected)
        dialog.choices["TRANSPRT"].click()
        self.assertTrue(dialog.save.isEnabled())
        self.assertFalse(dialog.temporary.isEnabled())
        dialog.choices["REPITCH"].click()
        self.assertTrue(dialog.temporary.isEnabled())
        dialog.choices["SLOPE"].click()
        self.assertFalse(dialog.temporary.isEnabled())
        self.assertIn("reboot", dialog.summary.text())

    def test_extras_disabled_when_zbase_needs_repair(self):
        self.info.packages.pop("ZBASE")
        self.tab.connect_button.click()
        self.finish()
        self.assertTrue(self.tab.install_button.isEnabled())
        self.assertFalse(self.tab.extras_button.isEnabled())
        self.assertIn("ZBase", self.tab.extras_button.toolTip())

    def test_panel_and_sdmidi_are_required_for_setup(self):
        self.info.packages.pop("PANEL")
        self.info.packages["SDMIDI"] ^= 1
        self.tab.connect_button.click()
        self.finish()
        self.assertIn("panel.zpk", self.tab.setup_status.text())
        self.assertIn("SDMIDI", self.tab.setup_status.text())
        self.assertIn("SDMIDI", self.tab.packages.text())
        self.assertNotIn("SDMIDI", self.tab.active_extras.text())
        self.assertNotIn("Ready", self.tab.setup_status.text())
        self.assertTrue(self.tab.install_button.isEnabled())
