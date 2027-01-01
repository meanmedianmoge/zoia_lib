import base64
import io
import json
import struct
import unittest
import zipfile

from iPadOS.tools.make_sample import demo
from iPadOS.bridge.ipad_bridge import module_catalog, import_archive
from iPadOS.tests.test_patch_editor import transaction
from zoia_lib.backend.patch_binary import PatchBinary

EMPTY = struct.pack("<I16s3I", 13, b"Untitled patch", 0, 0, 1).ljust(32768, b"\0")


class CatalogTests(unittest.TestCase):
    def test_every_module_inserts_and_resets(self):
        items = json.loads(module_catalog(b""))
        self.assertEqual(len(items), 117)
        for item in items:
            with self.subTest(module=item["name"]):
                first = transaction(EMPTY, "insert", key=item["id"], values=item["defaults"])
                self.assertEqual(first["details"]["modules"][0]["type"], item["name"])
                self.assertEqual(first["configurations"][0]["values"], item["defaults"])
                self.assertEqual(transaction(first["data"], "reset", row=0)["data"], first["data"])
                self.assertEqual(transaction(first["data"], "delete", row=0)["data"], EMPTY)

    def test_option_remaps_and_reset(self):
        data = transaction(EMPTY, "insert", key="zoib:4", values=[0]*5+[1, 1])["data"]
        edited = transaction(data, "module", row=0, name="Wave", knobs={"1": 45678}, color="Purple")
        swing = transaction(edited["data"], "options", row=0, values=[0]*6+[1])
        self.assertEqual(swing["knobs"][0]["raw"], 45678)
        self.assertEqual(swing["knobs"][0]["jack"], 2)
        result = transaction(swing["data"], "reset", row=0)
        self.assertEqual(result["knobs"], [])
        self.assertEqual(result["details"]["modules"][0]["name"], "Wave")
        self.assertEqual(result["details"]["modules"][0]["color"], "Blue")

    def test_connected_and_starred_controls_are_protected(self):
        with self.assertRaisesRegex(ValueError, "Disconnect"):
            transaction(demo(), "options", row=1, values=[0])
        with self.assertRaisesRegex(ValueError, "Unstar"):
            transaction(demo(), "options", row=3, values=[1, 0, 0, 1, 0, 0])
        data = transaction(EMPTY, "insert", key="zoib:4", values=[0]*5+[1, 0])["data"]
        data = transaction(data, "module", row=0, name="", knobs={}, color="Blue", stars={"1": 42})["data"]
        with self.assertRaisesRegex(ValueError, "Unstar"):
            transaction(data, "reset", row=0)

    def test_reorder_preserves_attachments_and_order(self):
        edited = transaction(demo(), "reorder", row=1, raw=3)
        self.assertEqual(edited["details"]["routing"]["cables"][0]["target"]["module"], 3)
        self.assertEqual(edited["details"]["routing"]["stars"][1]["point"]["module"], 3)
        self.assertEqual(transaction(edited["data"], "reorder", row=3, raw=1)["data"], demo())

    def test_copy_settings_without_foreign_references(self):
        copied = transaction(EMPTY, "insert", row=3, donor=base64.b64encode(demo()).decode())
        self.assertEqual(copied["details"]["modules"][0]["name"], "Rate")
        self.assertEqual(copied["knobs"][0]["raw"], 8192)
        self.assertEqual(copied["details"]["routing"], {"cables": [], "stars": []})

    def test_sequencer(self):
        base = transaction(EMPTY, "insert", key="4", values=[0]*6)
        record = PatchBinary(initialize_library=False).parse_data(base["data"])["modules"][0]
        self.assertEqual(record["saved_data"][513], 1)
        self.assertEqual(record["size_of_saveable_data"], 572)
        extended = transaction(base["data"], "options", row=0, values=[15, 0, 0, 0, 0, 2])
        self.assertEqual(PatchBinary(initialize_library=False).parse_data(extended["data"])["modules"][0]["size_of_saveable_data"], 604)
        with self.assertRaises(ValueError):
            transaction(base["data"], "options", row=0, values=[31, 0, 0, 0, 0, 7])

    def test_pages(self):
        self.assertEqual(transaction(EMPTY, "renamePage", row=0, name="Page 1")["data"], EMPTY)
        added = transaction(demo(), "addPage")
        renamed = transaction(added["data"], "renamePage", row=2, name="Bridge")
        self.assertEqual(renamed["details"]["pages"][-1], "Bridge")
        self.assertEqual(transaction(renamed["data"], "removePage")["data"], demo())
        with self.assertRaises(ValueError):
            transaction(demo(), "removePage")

    def test_zip_mixed(self):
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("../pack/good.BIN", demo())
            z.writestr("pack/._bad.bin", b"")
            z.writestr("pack/song.wav", b"")
            z.writestr("pack/broken.bin", b"short")
        entries = json.loads(import_archive(stream.getvalue()))
        self.assertEqual([e["filename"] for e in entries], ["good.BIN", "broken.bin"])
        self.assertEqual(base64.b64decode(entries[0]["data"]), demo())
        self.assertIsNone(entries[1]["data"])

    def test_extended_wire_and_reorder(self):
        for raw in [-20000, -3389, 20000]:
            updated = transaction(demo(), "gain", row=4, raw=raw, extended=True)
            moved = transaction(updated["data"], "reorder", row=3, raw=0)
            self.assertEqual(moved["details"]["routing"]["cables"][4]["strengthRaw"], raw)
        with self.assertRaises(ValueError):
            transaction(demo(), "gain", row=4, raw=20001, extended=True)

    def test_combined_module_apply_preserves_raw_precision(self):
        changed = transaction(demo(), "module", row=3, name="Control", knobs={"0": 9937}, color="Green",
                              values=[2, 1, 0, 0, 0, 0])
        self.assertEqual(changed["details"]["modules"][3]["name"], "Control")
        self.assertEqual(changed["knobs"][1]["raw"], 9937)
        self.assertEqual(changed["details"]["routing"]["stars"][0]["cc"], 21)

    def test_too_many_pads(self):
        with self.assertRaisesRegex(ValueError, "43 pads"):
            transaction(EMPTY, "insert", key="16", values=[39])
