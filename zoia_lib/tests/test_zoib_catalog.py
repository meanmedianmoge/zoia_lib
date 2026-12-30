from contextlib import nullcontext
import ctypes as c
import struct
from threading import Event
import unittest
from unittest.mock import Mock, patch

from zoia_lib.backend import zoib


class TestDeviceCatalog(unittest.TestCase):
    def setUp(self):
        self.options = bytes([1, 0, 0, 0, 0, 0, 0, 42])
        self.raw = struct.pack(
            "<I16sI8I8sI16sII16sIHHI", 30, b"Check", 1, 15, 250, 0, 0, 1, 5, 1, 0,
            self.options, 12345, b"", 0, 1, b"Page", 1, 0, 3, 1,
        ).ljust(zoib.PATCH_SIZE, b"\0")
        self.sdk = Mock()
        self.sdk.zoib_patch_types.side_effect = self.catalog
        self.sdk.zoib_patch_graph.side_effect = self.graph
        self.revision = 100
        self.input_index = 3

    def catalog(self, handle, visit, context):
        visit(context, c.pointer(zoib.ZoibType(b"LFO", 5, 0)))
        entry = zoib.ZoibType(b"Example", 298, 1)
        mode = entry.options[0]
        mode.name, mode.named, mode.count = b"Mode", 1, 2
        mode.choices[0].value, mode.choices[1].value = b"Slow", b"Fast"
        visit(context, c.pointer(entry))
        entry.name, entry.code = b"Other", 257
        mode.name, mode.named, mode.count = b"Number", 0, 256
        return visit(context, c.pointer(entry))

    def graph(self, handle, visit, context):
        node = zoib.ZoibNode(b"Example", 1, 298, 0, 5, 1)
        node.options[:] = self.options
        jacks = (zoib.ZoibJack * 2)(
            zoib.ZoibJack(b"Rate", 0, 5, self.input_index, 1, 0),
            zoib.ZoibJack(b"Ping", 0, 5, 7, 0, 1),
        )
        graph = zoib.ZoibGraph(100, 1, 2, 0, c.pointer(node), jacks, None)
        return visit(context, c.pointer(graph))

    def read(self):
        session = nullcontext((self.sdk, object(), Mock()))
        with patch.object(zoib, "_patch_session", return_value=session), \
             patch.object(zoib, "_get_patch", return_value=self.raw), \
             patch.object(zoib, "_patch_state", return_value=(0, self.revision, 0)):
            document = zoib.read_editor_patch(object(), Event())
        self.sdk.zoib_patch_put.assert_not_called()
        return document

    def test_catalog_includes_unused_types_and_instance_has_typed_jacks(self):
        doc = self.read()
        self.assertEqual(doc["zoib_stock_types"], [5])
        self.assertEqual(doc["zoib_catalog"][1]["options"][0][1][-1], "255")
        module = doc["modules"][0]
        self.assertEqual(module["type"], "Example")
        self.assertEqual(module["zoib_options"], [("Mode", ["Slow", "Fast"])])
        self.assertEqual(module["options_binary"], list(self.options))
        self.assertTrue(module["blocks"]["Rate [3]"]["isParam"])
        self.assertEqual(module["blocks"]["Ping [7]"]["type"], "audio_out")

    def test_module_snapshot_reuses_verified_jacks_but_checks_final_state(self):
        session = (self.sdk, object(), Mock())
        before = (40, self.revision, 5)
        with patch.object(zoib, "_get_patch", return_value=self.raw), \
             patch.object(zoib, "_patch_state", side_effect=[before, before, (40, 101, 5)]):
            jacks = zoib._custom_jacks(*session)
            doc = zoib._editor_snapshot(session, Event(), before, jacks)
            self.assertEqual(doc["zoib_state"], before)
            self.assertIn("Ping [7]", doc["modules"][0]["blocks"])
            stale = zoib._editor_snapshot(session, Event(), before, jacks)
            self.assertNotIn("zoib_state", stale)
        self.sdk.zoib_patch_graph.assert_called_once()

    def test_stale_graph_or_missing_star_keeps_original_jack(self):
        for self.revision, self.input_index in [(101, 3), (100, 4)]:
            doc = self.read()
            self.assertIn("zoib_warning", doc)
            self.assertTrue(doc["modules"][0]["blocks"]["in_3"]["isParam"])

    def test_reused_id_warns_even_when_jacks_match(self):
        self.raw = bytearray(self.raw)
        self.raw[63] = 192
        options = list(self.raw[56:64])
        blocks = {"Resonance [3]": {"position": 3, "type": "cv_in", "isParam": True}}
        catalog = {192: {"name": "Fake Slope", "options": []}}
        with patch.object(zoib, "_custom_catalog", return_value=catalog), \
             patch.object(zoib, "_custom_jacks", return_value={(0, 5): (192, options, blocks)}):
            doc = self.read()
            self.assertIn("Fake Slope", doc["zoib_warning"])
            self.assertIn("ID 192", doc["zoib_warning"])
            self.assertIn("Slope Filter", doc["zoib_warning"])
            self.assertIn("silently drop connections to missing outputs", doc["zoib_warning"])
            self.assertEqual(doc["modules"][0]["type"], "Fake Slope")
            self.assertTrue(doc["modules"][0]["zoib_jacks"])
            self.assertNotIn("zoib_placeholder", doc["modules"][0])
            catalog[192]["name"] = "Slope Filter"
            self.assertNotIn("zoib_warning", self.read())

    def test_module_warning_survives_rejected_graph(self):
        # libzoib can reject a retained CV-to-audio cable before returning any jacks.
        self.raw = bytearray(self.raw)
        self.raw[63] = 192
        catalog = {192: {"name": "CV Slope", "options": []}}
        with patch.object(zoib, "_custom_catalog", return_value=catalog), \
             patch.object(zoib, "_custom_jacks", side_effect=RuntimeError("Invalid graph")):
            doc = self.read()
        warning = doc["zoib_warning"]
        self.assertIn("Invalid graph", warning)
        self.assertIn("CV Slope", warning)
        self.assertIn("Slope Filter", warning)
        self.assertIn("audio-to-CV", warning)
        self.assertTrue(warning.startswith("Mute monitoring"))
        self.assertIn("replaces an audio output with a CV output", warning)
        self.assertIn("loud, continuous audio", warning)
        self.assertNotIn("zoib_jacks", doc["modules"][0])

    def test_unused_conflicting_id_does_not_warn(self):
        with patch.object(zoib, "_custom_catalog", return_value={
            192: {"name": "Fake Slope", "options": []}, 42: {"name": "Example", "options": []},
        }):
            self.assertNotIn("zoib_warning", self.read())

    def test_custom_grid_uses_active_jacks_and_ignores_panel_keys(self):
        wide = {"type": "Wide Slope", "page": 0, "position": [16], "zoib_jacks": True,
                "blocks": {i: {"position": i} for i in (0, 1, 3, 4)}}
        drive = {"type": "OD & Distortion", "page": 0, "position": [20]}
        panel = {"type": "Panel", "page": 0, "position": [18], "panel_key": 18}
        modules = [drive, panel, wide]
        self.assertFalse(zoib._custom_grid_warning(modules))
        wide["blocks"][5] = {"position": 5}
        message = zoib._custom_grid_warning(modules)
        self.assertIn("Wide Slope overlaps OD & Distortion", message)
        self.assertIn("row 3, column 5", message)
        self.assertIn("One block may hide the other", message)
        drive["page"] = 1
        self.assertFalse(zoib._custom_grid_warning(modules))
        wide["position"] = [35]
        self.assertFalse(zoib._custom_grid_warning(modules))
        wide["position"] = [36]
        self.assertIn("past the end of page 1", zoib._custom_grid_warning(modules))
        wide.pop("zoib_jacks")
        self.assertFalse(zoib._custom_grid_warning(modules))

    def test_unavailable_catalog_keeps_placeholder(self):
        self.sdk.zoib_patch_types.side_effect = RuntimeError("Catalog unavailable")
        doc = self.read()
        self.assertEqual(doc["zoib_warning"], "Catalog unavailable")
        self.assertEqual(doc["modules"][0]["function_id"], 42)
        self.sdk.zoib_patch_graph.assert_not_called()

    def test_missing_function_warns_against_saving_the_snapshot(self):
        self.sdk.zoib_patch_types.side_effect = None
        self.sdk.zoib_patch_types.return_value = zoib.OK
        doc = self.read()
        self.assertIn("Custom #42", doc["zoib_warning"])
        self.assertIn("Load modules from SD", doc["zoib_warning"])
        self.assertIn("Reboot", doc["zoib_warning"])
        self.assertIn("Don’t save", doc["zoib_warning"])
        self.assertTrue(doc["modules"][0]["zoib_placeholder"])
        self.assertEqual(doc["modules"][0]["parameters_raw"], [12345])
        self.assertNotIn("zoib_jacks", doc["modules"][0])

    def test_package_restored_before_patch_reload_keeps_placeholder_until_fresh_read(self):
        def placeholder(handle, visit, context):
            node = zoib.ZoibNode(b"Renamed", 1, 298, 0, 5, 1)
            node.options[:] = self.options
            jack = zoib.ZoibJack(b"unknown fn", 0, 5, 0, 1, 0)
            graph = zoib.ZoibGraph(100, 1, 1, 0, c.pointer(node), c.pointer(jack), None)
            return visit(context, c.pointer(graph))

        self.sdk.zoib_patch_graph.side_effect = placeholder
        stale = self.read()
        self.assertIn(42, stale["zoib_catalog"])
        self.assertIn("Reload the original patch", stale["zoib_warning"])
        self.assertNotIn("Load modules from SD", stale["zoib_warning"])
        self.assertTrue(stale["modules"][0]["zoib_placeholder"])
        self.assertNotIn("zoib_jacks", stale["modules"][0])
        self.assertIn("in_3", stale["modules"][0]["blocks"])

        self.sdk.zoib_patch_graph.side_effect = self.graph
        restored = self.read()
        self.assertNotIn("zoib_warning", restored)
        self.assertNotIn("zoib_placeholder", restored["modules"][0])
        self.assertTrue(restored["modules"][0]["zoib_jacks"])
        self.assertEqual(restored["modules"][0]["type"], "Example")
