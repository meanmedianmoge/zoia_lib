import base64
import json
from pathlib import Path
import unittest
from unittest.mock import patch
import zipfile

from iPadOS.tools.make_sample import demo
from iPadOS.bridge.ipad_bridge import patch_transaction
from zoia_lib.backend.patch_binary import PatchBinary
from zoia_lib.backend.patch_encode import PatchEncoder


def transaction(data, op=None, **kwargs):
    request = {"data": base64.b64encode(data).decode()}
    if op:
        request["change"] = dict(op=op, **kwargs)
    response = json.loads(patch_transaction(json.dumps(request).encode()))
    response["data"] = base64.b64decode(response["data"])
    return response


def module(**kwargs):
    return transaction(demo(), "module", **dict(dict(row=1, name="Pulse", color="Orange", knobs={}), **kwargs))


class EditorTests(unittest.TestCase):
    def test_embedded_edit_does_not_initialize_desktop_storage(self):
        with patch("zoia_lib.backend.patch.Patch._create_backend_directories") as initialize:
            updated = module(name="Drive")
            self.assertTrue(updated["editable"])
            initialize.assert_not_called()

    def test_signed_gain_survives_unrelated_edit(self):
        decoder = PatchBinary(initialize_library=False)
        source = decoder.parse_data(demo())
        source["connections"][-1]["strength_raw"] = -3751
        data = PatchEncoder(initialize_library=False).encode(source)
        updated = transaction(data, "module", row=1, name="Drive", color="Orange", knobs={})
        decoded = decoder.parse_data(updated["data"])
        self.assertEqual(decoded["connections"][-1]["strength_raw"], -3751)

    def test_diagram(self):
        image = transaction(demo())
        self.assertTrue(image["editable"])
        self.assertEqual([link["rows"] for link in image["links"]], [[0, 1], [2, 3], [4]])
        self.assertEqual([link["audio"] for link in image["links"]], [True, True, False])
        self.assertEqual(len(image["nodes"]), 4)

    def test_module(self):
        self.assertEqual(module()["data"], demo())
        updated = module(knobs={"0": 32769}, color="Red", name="Drive", page=1, position=18, stars={"2": 0})
        result = PatchBinary(initialize_library=False).parse_data(updated["data"])
        self.assertEqual(result["modules"][1]["parameters_raw"], [32769])
        self.assertEqual(result["modules"][1]["position"][0], 18)
        self.assertEqual(result["modules"][1]["page"], 1)
        self.assertEqual(result["modules"][1]["name"], "Drive")
        self.assertEqual(result["modules"][1]["color"], "Red")
        self.assertEqual([s["midi_cc"] for s in result["starred"]], [21, 0])
        self.assertEqual(result["connections"], PatchBinary(initialize_library=False).parse_data(demo())["connections"])

    def test_invalid_module(self):
        for changes in [dict(stars={"2": 21}), dict(page=0, position=1), dict(page=0, position=39),
                        dict(knobs={"0": 65536}), dict(knobs={"1": 20}), dict(name="A" * 17)]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                module(**changes)

    def test_duplicate_delete_is_reversible(self):
        copied = transaction(demo(), "duplicate", row=1)
        routing = copied["details"]["routing"]
        self.assertEqual(len(routing["cables"]), 5)
        self.assertEqual(routing["cables"][2]["target"]["module"], 3)
        self.assertEqual([s["cc"] for s in routing["stars"]], [21, None, 0])
        self.assertEqual(transaction(copied["data"], "delete", row=2)["data"], demo())
        deleted = transaction(demo(), "delete", row=1)
        self.assertEqual(deleted["links"], [])
        self.assertEqual(len(deleted["nodes"]), 3)
        self.assertEqual(deleted["details"]["routing"]["stars"][0]["point"]["module"], 2)

    def test_exact_gain_and_parallel_rows(self):
        p = PatchBinary(initialize_library=False).parse_data(demo())
        p["connections"].append(p["connections"][0].copy())
        p["meta"]["n_connections"] += 1
        data = PatchEncoder(initialize_library=False).encode(p)
        changed = transaction(data, "gain", row=5, raw=8601)
        self.assertEqual(changed["details"]["routing"]["cables"][0]["strengthRaw"], 10000)
        self.assertEqual(changed["details"]["routing"]["cables"][5]["strengthRaw"], 8601)
        self.assertEqual(transaction(changed["data"], "disconnect", row=5)["data"], demo())

    def test_cable_validation(self):
        for target in ("1.0", "1.2", "1.4", "99.0"):
            with self.subTest(target=target), self.assertRaises(ValueError):
                transaction(demo(), "connect", source="0.0", target=target, raw=10000)
        for raw in (-1, 11201):
            with self.assertRaises(ValueError):
                transaction(demo(), "gain", row=1, raw=raw)
        added = transaction(demo(), "connect", source="0.0", target="2.0", raw=11200)
        self.assertEqual(transaction(added["data"], "disconnect", row=5)["data"], demo())

    def test_legacy_read_only(self):
        data = (Path(__file__).resolve().parents[2] / "zoia_lib/tests" / "sample_files/input_test.bin").read_bytes()
        self.assertFalse(transaction(data)["editable"])
        with self.assertRaises(ValueError):
            transaction(data, "rename", name="Oops")

    def test_juniper(self):
        with zipfile.ZipFile(Path(__file__).resolve().parents[2] / "zoia_lib/tests" / "sample_files/sampleZIPBytes.bin") as archive:
            data = archive.read("000_zoia_Juniper.bin")
        edited = transaction(data, "rename", name="New Juniper")
        self.assertEqual(len(edited["nodes"]), 75)
        self.assertEqual(edited["data"][20:], data[20:])
        self.assertEqual(transaction(edited["data"], "rename", name="Juniper")["data"], data)
