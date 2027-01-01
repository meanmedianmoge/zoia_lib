import base64
import io
import json
import unittest
import zipfile

from iPadOS.bridge.ipad_bridge import export_bank
from zoia_lib.backend.utilities import generate_blank_patch


class BankExportTests(unittest.TestCase):
    def request(self, entries, name="Live Set"):
        return json.dumps({"name": name, "entries": entries}).encode()

    def entry(self, slot, filename="007_zoia_Dream_Mender.bin", data=None):
        return {"slot": slot, "filename": filename, "data": base64.b64encode(data if data is not None else bytes(range(256)) * 128).decode()}

    def test_all_slots_and_originals(self):
        entries = [self.entry(0), self.entry(63, "another.bin", b"x" * 32768)]
        with zipfile.ZipFile(io.BytesIO(export_bank(self.request(entries)))) as archive:
            self.assertEqual(len(archive.namelist()), 64)
            self.assertEqual(archive.read("Live_Set/000_zoia_Dream_Mender.bin"), bytes(range(256)) * 128)
            self.assertEqual(archive.read("Live_Set/063_zoia_another.bin"), b"x" * 32768)
            self.assertEqual(archive.read("Live_Set/001_zoia_.bin"), generate_blank_patch())
            self.assertEqual({int(name.split("/")[1][:3]) for name in archive.namelist()}, set(range(64)))
            self.assertIsNone(archive.testzip())

    def test_path_names_are_flat_and_safe(self):
        payload = self.request([self.entry(9, "../../evil\\099_zoia_évil?.BIN")], "../../Live\\Set")
        with zipfile.ZipFile(io.BytesIO(export_bank(payload))) as archive:
            self.assertTrue(all(len(name.split("/")) == 2 and ".." not in name for name in archive.namelist()))
            self.assertTrue(any(name.endswith("009_zoia_evil.bin") for name in archive.namelist()))

    def test_invalid_or_duplicate_slots(self):
        for entries in ([self.entry(-1)], [self.entry(64)], [self.entry(True)], [self.entry(2), self.entry(2)]):
            with self.subTest(entries=entries), self.assertRaises(ValueError):
                export_bank(self.request(entries))

    def test_invalid_patch_and_empty_bank(self):
        for entries in ([], [self.entry(0, data=b"bad")]):
            with self.assertRaises(ValueError):
                export_bank(self.request(entries))

    def test_fallback_names(self):
        with zipfile.ZipFile(io.BytesIO(export_bank(self.request([self.entry(10, "zoia_.bin")], "!!!")))) as archive:
            self.assertIn("ZOIA_Bank/010_zoia_patch.bin", archive.namelist())
