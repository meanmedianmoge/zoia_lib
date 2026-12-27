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
        self.assertEqual(doc["zoib_catalog"][1]["options"][0][1][-1], "255")
        module = doc["modules"][0]
        self.assertEqual(module["type"], "Example")
        self.assertEqual(module["zoib_options"], [("Mode", ["Slow", "Fast"])])
        self.assertEqual(module["options_binary"], list(self.options))
        self.assertTrue(module["blocks"]["Rate [3]"]["isParam"])
        self.assertEqual(module["blocks"]["Ping [7]"]["type"], "audio_out")

    def test_stale_graph_or_missing_star_keeps_original_jack(self):
        for self.revision, self.input_index in [(101, 3), (100, 4)]:
            doc = self.read()
            self.assertIn("zoib_warning", doc)
            self.assertTrue(doc["modules"][0]["blocks"]["in_3"]["isParam"])

    def test_unavailable_catalog_keeps_placeholder(self):
        self.sdk.zoib_patch_types.side_effect = RuntimeError("Catalog unavailable")
        doc = self.read()
        self.assertEqual(doc["zoib_warning"], "Catalog unavailable")
        self.assertEqual(doc["modules"][0]["function_id"], 42)
        self.sdk.zoib_patch_graph.assert_not_called()
