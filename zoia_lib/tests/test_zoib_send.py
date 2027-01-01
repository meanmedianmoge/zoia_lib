from contextlib import nullcontext
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import Mock, patch

from zoia_lib.backend import zoib
from zoia_lib.backend.patch_binary import PatchBinary
from zoia_lib.backend.patch_encode import PatchEncoder


def native_patch(name, private_data=b"\x00" * 4):
    image = bytearray(zoib.PATCH_SIZE)
    struct.pack_into("<I16sI", image, 0, 24, name.encode(), 1)
    struct.pack_into("<10I", image, 24, 15, 6, 0, 0, 1, 0, 0, 4, 0, 0)
    image[64:68] = private_data
    struct.pack_into("<16s3I", image, 68, b"Module", 0, 0, 0)
    return bytes(image)


class TestSendToZoia(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name) / "backups"
        self.sdk = Mock()
        self.sdk.zoib_patch_put.return_value = 0
        self.original = native_patch("Original")
        self.outgoing = native_patch("From editor")
        self.state = (0, 123, 456)
        for name, replacement in (
            ("_patch_session", Mock(return_value=nullcontext((self.sdk, object(), Mock())))),
            ("_get_patch", Mock(return_value=self.original)),
            ("_patch_state", Mock(return_value=self.state)),
        ):
            patcher = patch.object(zoib, name, replacement)
            self.addCleanup(patcher.stop)
            patcher.start()

    def send(self, confirm):
        return zoib.send_patch(object(), Event(), self.outgoing, self.directory, confirm)

    def test_confirmation_sees_persisted_backup_and_can_cancel(self):
        def decline(backup, slot):
            self.assertEqual(slot, 0)
            self.assertEqual(backup.read_bytes(), self.original)
            self.sdk.zoib_patch_put.assert_not_called()
            return False

        self.assertIsNone(self.send(decline))
        self.sdk.zoib_patch_put.assert_not_called()
        self.assertEqual(len(list(self.directory.glob("*.bin"))), 1)

    def test_timeout_keeps_backup_without_resending(self):
        self.sdk.zoib_patch_put.side_effect = RuntimeError("timeout")
        with self.assertRaisesRegex(zoib.PatchSendError, "timeout") as error:
            self.send(Mock(return_value=True))
        self.assertEqual(error.exception.backup.read_bytes(), self.original)
        self.sdk.zoib_patch_put.assert_called_once()
        self.assertEqual(zoib._patch_session.call_args.kwargs.get("attempts"), 1)

    def test_confirmed_send_preserves_a_fresh_backup_when_playback_data_changes(self):
        current = native_patch("Original", b"\x01" * 4)
        zoib._get_patch.side_effect = [self.original, current]
        confirm = Mock(return_value=True)

        backup = self.send(confirm)

        self.assertEqual(confirm.call_args.args[0].read_bytes(), self.original)
        self.assertEqual(backup.read_bytes(), current)
        self.sdk.zoib_patch_put.assert_called_once()
        _, image, size = self.sdk.zoib_patch_put.call_args.args
        self.assertEqual(size, zoib.PATCH_SIZE)
        self.assertEqual(bytes(image), self.outgoing)

    def test_changed_snapshot_after_confirmation_prevents_send(self):
        zoib._get_patch.side_effect = [self.original, native_patch("Renamed on pedal")]
        with self.assertRaisesRegex(RuntimeError, "changed after the backup"):
            self.send(Mock(return_value=True))
        self.sdk.zoib_patch_put.assert_not_called()

    def custom_image(self):
        image = bytearray(self.outgoing)
        struct.pack_into("<I", image, 28, 250)
        image[63] = 192
        return bytes(image)

    def test_reject_legacy_slope_as_buffer_and_extended_lfo_on_old_package(self):
        for fid, name, count, message in ((17, "Buffer", 2, "Slope Filter"), (4, "Sync LFO", 5, "phase")):
            image = bytearray(self.custom_image())
            image[63] = fid
            if fid == 4:
                image[61] = 1
            struct.pack_into("<II", image, 48, 1, 0)
            self.outgoing = bytes(image)
            catalog = {fid: {"name": name, "options": [("option", ["off", "on"])] * count}}
            with self.subTest(fid=fid), patch.object(zoib, "_custom_catalog", return_value=catalog):
                with self.assertRaisesRegex(RuntimeError, message):
                    self.send(Mock(return_value=True))
                self.sdk.zoib_patch_put.assert_not_called()

    def test_live_send_rechecks_module_identity_after_confirmation(self):
        expected = {192: {"name": "Slope Filter", "options": [("mode", ["low", "high"])]}}
        for active in ({}, {192: {"name": "Other", "options": []}},
                       {192: {"name": "Slope Filter", "options": []}}):
            with self.subTest(active=active), patch.object(zoib, "_custom_catalog") as catalog:
                def confirm(backup, slot):
                    catalog.return_value = active
                    return True

                with self.assertRaisesRegex(RuntimeError, "#192"):
                    zoib.send_patch(object(), Event(), self.custom_image(), self.directory,
                                    confirm, expected_catalog=expected)
                self.sdk.zoib_patch_put.assert_not_called()
        with patch.object(zoib, "_custom_catalog", return_value=expected):
            zoib.send_patch(object(), Event(), self.custom_image(), self.directory,
                            Mock(return_value=True), expected_catalog=expected)
        self.sdk.zoib_patch_put.assert_called_once()

    def test_local_patch_conflicting_standard_id_is_not_sent(self):
        self.outgoing = self.custom_image()
        with patch.object(zoib, "_custom_catalog", return_value={192: {"name": "Other", "options": []}}):
            with self.assertRaisesRegex(RuntimeError, "Slope Filter"):
                self.send(Mock(return_value=True))
        self.sdk.zoib_patch_put.assert_not_called()

    def test_slope_survives_card_removal_until_the_device_catalog_changes(self):
        self.outgoing = self.custom_image()
        active = {192: {"name": "Slope Filter", "options": []}}
        with patch.object(zoib, "_custom_catalog", side_effect=[active, active, {}]), \
             patch.object(zoib.zoib_release, "check_module_files") as card_check:
            self.send(Mock(return_value=True))
            # After switching patches and returning, Slope is still in RAM.
            zoib._patch_state.return_value = (0, 321, 654)
            self.send(Mock(return_value=True))
            # A subsequent boot without Slope removes it from the catalog.
            with self.assertRaisesRegex(RuntimeError, "Slope Filter .*not active"):
                self.send(Mock(return_value=True))
            card_check.assert_not_called()
        self.assertEqual(self.sdk.zoib_patch_put.call_count, 2)
        self.sdk.zoib_sd_create.assert_not_called()

    def test_backup_error_prevents_confirmation_and_send(self):
        self.directory.write_text("Not a directory")
        confirm = Mock(return_value=True)
        with self.assertRaises(OSError):
            self.send(confirm)
        confirm.assert_not_called()
        self.sdk.zoib_patch_put.assert_not_called()

    def test_device_name_encoding_reserves_the_terminator(self):
        encoded = PatchEncoder.encode_text("a" * 14 + "é", 16, terminate=True)
        self.assertEqual(encoded, b"a" * 14 + b"\0\0")
        encoded = PatchEncoder.encode_text("1234567890123456", 16, terminate=True)
        self.assertEqual(encoded, b"123456789012345\0")

    def test_euroburo_panel_module_keeps_its_native_address(self):
        image = bytearray(native_patch("Euroburo"))
        struct.pack_into("<7I", image, 28, 97, 0, 127, 1, 44, 0, 1)
        patch = PatchBinary().parse_data(image)
        self.assertEqual(patch["modules"][0]["panel_key"], 44)

        encoded = PatchEncoder().encode(patch, terminate_names=True)
        self.assertEqual(struct.unpack_from("<3I", encoded, 36), (127, 1, 44))
