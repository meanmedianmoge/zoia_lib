"""Run independently of the Qt application and its event loop."""

from copy import deepcopy
import unittest

from zoia_lib.backend.patch_binary import ZOIB_MODULE_ID
from zoia_lib.interface.routing_document import RoutingDocument


class TestRoutingDocument(unittest.TestCase):
    def setUp(self):
        self.modules = [
            ("0", {"position": [2]}),
            ("1", {"position": [9], "parameters": {"frequency": 12345 / 65535}}),
        ]
        self.wires = []
        catalog = {
            "0": {"name": "Source", "blocks": {"out": {"position": 3, "type": "cv_out"}}},
            "1": {"name": "Filter", "blocks": {
                "frequency": {"position": 1, "type": "cv_in", "isParam": True},
            }},
        }
        self.doc = RoutingDocument(self.modules, self.wires, catalog)

    def test_edit_undo_redo(self):
        doc = self.doc
        original = deepcopy(self.modules)
        self.assertIsNone(doc.undo_change())
        self.assertIsNone(doc.change(None, "1.1", 12345))
        with self.assertRaises(ValueError):
            doc.change(None, "1.1", 65536)
        edit = doc.change(None, "1.1", 54321)
        self.assertEqual(self.modules, original)
        self.assertFalse(doc.dirty)
        doc.commit(edit)
        self.assertEqual(self.modules[1][1]["parameters"]["frequency"], 54321 / 65535)
        self.assertEqual(doc.values[None, "1.1"], 54321)
        self.assertTrue(doc.dirty)
        self.assertEqual(len(list(doc.differences())), 1)

        inverse = doc.undo_change()
        self.assertEqual(doc.undo, [edit])  # Staging a Live undo must not move history.
        doc.commit(inverse, "undo")
        self.assertEqual(self.modules, original)
        self.assertEqual(doc.values, doc.baseline)
        self.assertFalse(doc.dirty)
        self.assertEqual(list(doc.differences()), [])
        self.assertIsNone(doc.undo_change())

        doc.commit(doc.redo_change(), "redo")
        self.assertEqual(self.modules[1][1]["parameters"]["frequency"], 54321 / 65535)
        self.assertEqual(doc.values[None, "1.1"], 54321)
        self.assertEqual(doc.undo, [edit])
        self.assertIsNone(doc.redo_change())
        self.assertTrue(doc.dirty)

    def test_cable_and_module_history(self):
        doc = self.doc
        doc.commit(doc.change("0.3", "1.1", 9175))
        wire = dict(source="0.3", destination="1.1", strength_raw=9175, strength=91,
                    source_raw=0, source_block_raw=3, dest_raw=1, dest_block_raw=1)
        self.assertEqual(self.wires, [wire])
        doc.commit(doc.remove_module(0))
        self.assertEqual(self.wires, [])
        self.assertEqual(doc.values[None, "0.1"], 12345)
        doc.commit(doc.undo_change(), "undo")
        self.assertEqual(self.wires, [wire])
        doc.commit(doc.undo_change(), "undo")
        self.assertFalse(doc.dirty)
        self.assertEqual(self.wires, [])
        doc.commit(doc.redo_change(), "redo")
        self.assertEqual(self.wires, [wire])
        doc.commit(doc.change("0.3", "1.1", 0))
        self.assertIsNone(doc.redo_change())
        self.assertEqual(self.wires[0]["strength_raw"], 0)

    def test_page_bounds_occupied_tail_and_live_guard(self):
        doc = self.doc
        self.assertIsNone(doc.remove_page())
        for _ in range(63):
            doc.commit(doc.add_page())
        self.assertEqual(len(doc.pages), 64)
        self.assertIsNone(doc.add_page())
        self.assertIsNone(doc.rename_page(64, "Overflow"))
        change = doc.rename_page(63, "Last")
        with self.assertRaisesRegex(ValueError, "Async"):
            doc.request(object(), change)
        doc.commit(change)
        self.assertEqual(doc.pages[-1], "Last")
        doc.commit(doc.remove_page())
        doc.commit(doc.undo_change(), "undo")
        self.assertEqual(doc.pages[-1], "Last")
        self.modules[1][1]["page"] = 63
        doc.reset()
        self.assertIsNone(doc.remove_page())

    def test_star_and_cc_are_reversible_offline_changes(self):
        doc = self.doc
        original = deepcopy(self.modules)
        star = doc.change_star(1, "frequency", checked=True)
        self.assertEqual(self.modules, original)
        with self.assertRaisesRegex(ValueError, "Async"):
            doc.request(object(), star)
        doc.commit(star)
        self.assertEqual(doc.stars, ((1, 1, 0),))
        self.assertIsNone(doc.change_star(1, "frequency", checked=True))
        self.assertIsNone(doc.change_star(1, "frequency", cc=0))
        doc.commit(doc.change_star(1, "frequency", cc=127))
        doc.commit(doc.reorder_modules([1, 0]))
        self.assertEqual(doc.stars, ((1, 1, 127),))
        self.assertTrue(doc.dirty)
        for _ in range(3):
            doc.commit(doc.undo_change(), "undo")
        self.assertEqual(self.modules, original)
        self.assertFalse(doc.dirty)
        for _ in range(3):
            doc.commit(doc.redo_change(), "redo")
        self.assertEqual(self.modules[0][1]["starred_cc"], {"frequency": 127})
        self.assertEqual(doc.stars, ((1, 1, 127),))

    def test_reorder_validation_and_inverse(self):
        doc = self.doc
        doc.commit(doc.change("0.3", "1.1", 9175))
        history = doc.undo.copy()
        self.assertIsNone(doc.reorder_modules([0, 1]))
        for order in ([0], [1, 1], [-1, 0], [1, 2]):
            with self.assertRaises(ValueError):
                doc.reorder_modules(order)
        change = doc.reorder_modules([1, 0])
        with self.assertRaisesRegex(ValueError, "Async"):
            doc.request(object(), change)
        self.assertEqual(doc.undo, history)
        self.assertEqual(doc.ids, [0, 1])
        doc.commit(change)
        self.assertEqual(doc.values["1.3", "0.1"], 9175)
        doc.commit(doc.undo_change(), "undo")
        self.assertEqual(doc.values["0.3", "1.1"], 9175)
        self.assertEqual(doc.undo, history)

    def test_legacy_group_reserves_later_free_cc_before_resolving_collisions(self):
        doc = self.doc
        doc.commit(doc.change_star(1, "frequency", checked=True))
        # Older groups only have lists and CC maps, without ordered records.
        group = [("1", dict(position=[pos], starred_params=["frequency"], starred_cc={"frequency": cc}))
                 for pos, cc in ((12, 0), (14, 1), (16, 1))]
        original = deepcopy(group)
        change = doc.insert_modules(1, group)
        self.assertEqual(group, original)
        doc.commit(change)
        self.assertEqual([cc for _, _, cc in doc.stars], [0, 2, 1, 3])
        doc.commit(doc.undo_change(), "undo")
        self.assertEqual(doc.stars, ((1, 1, 0),))
        doc.commit(doc.redo_change(), "redo")
        self.assertEqual([cc for _, _, cc in doc.stars], [0, 2, 1, 3])

    def test_classic_only_edits_are_local_and_reversible(self):
        config = dict(mod_idx=ZOIB_MODULE_ID, function_id=7, parameters_raw=[9175],
                      parameters={"param_0": 9175 / 65535},
                      blocks={"depth": dict(position=4, type="unknown", isParam=True)})
        wires = [dict(source="0.5", destination="0.4", strength=86.01)]
        original = deepcopy((config, wires))
        doc = RoutingDocument([("zoib:7", config)], wires, {"zoib:7": {}}, layouts={7: {}})
        self.assertIsNone(doc.change_parameter(0, "depth", 9175))
        self.assertIsNone(doc.change_gain(0, 8601))
        knob = doc.change_parameter(0, "depth", 65534)
        cable = doc.change_gain(0, 11200)
        self.assertEqual((config, wires), original)
        for change in (knob, cable):
            with self.assertRaisesRegex(ValueError, "Async"):
                doc.request(object(), change)
            doc.commit(change)
        self.assertEqual(config["parameters_raw"], [65534])
        self.assertEqual(config["parameters"]["param_0"], 65534 / 65535)
        self.assertEqual(wires[0]["strength_raw"], 11200)
        doc.commit(doc.undo_change(), "undo")
        self.assertTrue(doc.dirty)
        self.assertIn("depth", next(doc.differences()))
        doc.commit(doc.undo_change(), "undo")
        self.assertFalse(doc.dirty)
        self.assertEqual((config, wires), original)
        doc.commit(doc.redo_change(), "redo")
        self.assertEqual(config["parameters_raw"], [65534])

    def test_custom_knob_follows_jack_order(self):
        config = dict(mod_idx=ZOIB_MODULE_ID, function_id=7, parameters_raw=[10, 20],
                      parameters={"param_0": 10 / 65535, "param_1": 20 / 65535},
                      blocks={"high": dict(position=4, type="cv_in", isParam=True),
                              "low": dict(position=1, type="cv_in", isParam=True)})
        original = deepcopy(config)
        doc = RoutingDocument([("zoib:7", config)], [], {"zoib:7": {}}, layouts={7: {}})
        doc.commit(doc.change(None, "0.4", 65534))
        self.assertEqual(config["parameters_raw"], [10, 65534])
        self.assertEqual(config["parameters"]["param_1"], 65534 / 65535)
        doc.commit(doc.undo_change(), "undo")
        self.assertEqual(config, original)
        doc.commit(doc.redo_change(), "redo")
        self.assertEqual(config["parameters_raw"], [10, 65534])
