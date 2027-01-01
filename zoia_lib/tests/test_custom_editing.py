from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QComboBox, QGroupBox, QLabel, QMessageBox, QPushButton

from zoia_lib.backend.patch_binary import PatchBinary
from zoia_lib.backend.patch_encode import PatchEncoder
from zoia_lib.backend.zoib_layouts import matching_layouts, resolve_offline_jacks
from zoia_lib.interface.ZOIALibrarian_editor import PatchBuilderEditor
from zoia_lib.interface.routing_options import stage_options


class TestCustomEditing(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication(["test", "-platform", "offscreen"])
        definitions = Path(__file__).parents[1] / "common/schemas/ZoiBLayouts.json"
        self.catalog = {int(k): {"name": v["name"], "options": [tuple(p) for p in v["options"]]}
                        for k, v in json.loads(definitions.read_text()).items()}
        self.catalog[197] = {"name": "Unrecognized", "options": []}
        self.editor = PatchBuilderEditor(
            patch_dict={"modules": [], "zoib_catalog": self.catalog, "name": "Local"},
            from_device=True,
        )
        self.addCleanup(self.editor.close)
        self.tree = self.editor.module_list
        self.group = self.tree.topLevelItem(self.tree.topLevelItemCount() - 1)

    def add(self, fid):
        item = next(self.group.child(i) for i in range(self.group.childCount())
                    if self.group.child(i).data(0, Qt.UserRole) == fid)
        self.tree.setCurrentItem(item)
        self.editor.add_module_btn.click()

    def option_combo(self, option):
        root = self.editor.details_scroll.widget()
        group = next(g for g in root.findChildren(QGroupBox) if g.title() == "Module Options")
        return group.findChildren(QComboBox)[option + 1]

    def choose(self, option, value):
        self.option_combo(option).setCurrentIndex(value)

    def round_trip(self):
        image = PatchEncoder().encode(self.editor._build_patch_dict(), terminate_names=True)
        return PatchBinary().parse_data(image)

    def test_transport_outputs_round_trip_and_protect_cables(self):
        self.add(3)
        ed = self.editor
        original = self.round_trip()["modules"][0]
        self.assertEqual(original["options_binary"], [3, 1, 0, 0, 0, 0, 0, 3])
        resolve_offline_jacks([original])
        self.assertEqual(len(original["blocks"]), 3)
        self.assertEqual(len(stage_options(ed, 0, {4: 1}, live=object()).after["blocks"]), 7)
        self.choose(4, 1)
        self.add(16)
        ed._add_connection(0, 6, 1, 0, 100, 0)
        with self.assertRaisesRegex(ValueError, "Disconnect reset out"):
            stage_options(ed, 0, {4: 0}, live=object())
        doc = self.round_trip()
        self.assertEqual(doc["connections"][0]["source"], "0.6")
        module = doc["modules"][0]
        self.assertEqual(module["options_binary"], [3, 1, 0, 0, 1, 0, 0, 3])
        self.assertEqual(module["parameters_raw"], original["parameters_raw"])
        resolve_offline_jacks([module])
        self.assertEqual([k for k, v in module["blocks"].items() if v["type"] == "cv_out"],
                         ["running [3]", "start [4]", "stop [5]", "reset out [6]"])

    def test_transport_legacy_catalog_accepts_only_original_inputs(self):
        self.add(3)
        module = self.round_trip()["modules"][0]
        resolve_offline_jacks([module])
        self.catalog[3]["options"] = self.catalog[3]["options"][:4]
        layout = matching_layouts(self.catalog, [module])[3]
        self.assertEqual(len(layout["options"]), 4)
        self.assertEqual(layout["defaults"], [3, 1, 0, 0])
        self.assertEqual(len(layout["jacks"]), 3)
        module["options_binary"][4] = 1
        self.assertNotIn(3, matching_layouts(self.catalog, [module]))
        self.catalog[3]["options"].pop()
        self.assertNotIn(3, matching_layouts(self.catalog, []))

    def test_transport_live_expansion_needs_free_pads(self):
        self.add(3)
        self.add(4)
        with self.assertRaisesRegex(ValueError, "free pads"):
            stage_options(self.editor, 0, {4: 1}, live=object())
        self.assertEqual(self.round_trip()["modules"][0]["options_binary"][4], 0)

    def test_sync_lfo_inputs_round_trip(self):
        self.add(4)
        for phase, swing in ((0, 0), (1, 0), (1, 1), (0, 1), (0, 0)):
            with self.subTest(phase=phase, swing=swing):
                self.choose(5, phase)
                self.choose(6, swing)
                module = self.round_trip()["modules"][0]
                self.assertEqual(module["options_binary"], [0, 0, 0, 0, 0, phase, swing, 4])
                self.assertEqual(module["parameters_raw"], [32768] * (phase + swing))
                resolve_offline_jacks([module])
                expected = ["out [0]"] + ["phase [1]"] * phase + ["swing [2]"] * swing
                self.assertEqual(list(module["blocks"]), expected)

    def test_sync_lfo_live_edits_preserve_swing_and_out(self):
        self.add(4)
        ed = self.editor
        change = stage_options(ed, 0, {5: 1, 6: 1}, live=object())
        self.assertEqual(change.options, ((5, 0, 1), (6, 0, 1)))
        self.choose(5, 1)
        self.choose(6, 1)
        ed.selected_modules[0][1]["parameters_raw"] = [10000, 45678]
        self.add(4)
        ed._add_connection(1, 0, 0, 2, 100, 0)
        ed._add_connection(0, 0, 0, 1, 100, 0)
        with self.assertRaisesRegex(ValueError, "Disconnect swing"):
            stage_options(ed, 0, {6: 0}, live=object())
        with self.assertRaisesRegex(ValueError, "Disconnect phase"):
            stage_options(ed, 0, {5: 0}, live=object())
        ed.connections.pop()
        change = stage_options(ed, 0, {5: 0}, live=object())
        self.assertFalse(change.wires)
        change.apply(ed)
        doc = self.round_trip()
        self.assertEqual(doc["modules"][0]["parameters_raw"], [45678])
        self.assertEqual(doc["connections"][0]["destination"], "0.2")
        self.assertEqual(doc["connections"][0]["source"], "1.0")

    def test_sync_lfo_legacy_catalog_only_accepts_original_layout(self):
        self.add(4)
        module = self.round_trip()["modules"][0]
        resolve_offline_jacks([module])
        self.catalog[4]["options"].pop()
        self.assertNotIn(4, matching_layouts(self.catalog, []))
        self.catalog[4]["options"].pop()
        layout = matching_layouts(self.catalog, [module])[4]
        self.assertEqual(layout["defaults"], [0] * 5)
        self.assertEqual(layout["jacks"], [{"name": "out", "type": "cv_out"}])
        module["options_binary"][6] = 1
        self.assertNotIn(4, matching_layouts(self.catalog, [module]))

    def test_buffer_and_head_live_options_and_file_round_trip(self):
        self.add(17)
        self.choose(0, 15)
        self.choose(1, 5)
        self.add(18)
        self.choose(0, 15)
        self.choose(2, 7)
        ed = self.editor
        ed._add_connection(1, 2, 0, 0, 100, 0)
        self.assertEqual(ed.selected_modules[1][1]["parameters_raw"], [16384, 0, 0])
        ed.selected_modules[1][1]["parameters_raw"] = [1234, 5678, 9012]
        edit = stage_options(ed, 1, {1: 1, 3: 15, 4: 6, 5: 1}, live=object())
        self.assertFalse(edit.wires)
        edit.apply(ed)
        doc = self.round_trip()
        self.assertEqual(doc["connections"][0]["source"], "1.2")
        resolve_offline_jacks(doc["modules"])
        buffer, head = doc["modules"]
        self.assertEqual(buffer["options_binary"], [15, 5, 0, 0, 0, 0, 0, 17])
        self.assertEqual(head["options_binary"], [15, 1, 7, 15, 6, 1, 0, 18])
        self.assertEqual(head["parameters_raw"], [5678, 9012])
        self.assertEqual(list(head["blocks"]), ["spread [1]", "audio out [2]", "gain shape [3]"])
        single = stage_options(ed, 1, {2: 0}, live=object())
        self.assertEqual(list(single.after["blocks"]), ["audio out [2]"])
        self.assertEqual(single.after["parameters_raw"], [])

    def test_head_prevents_removing_wired_time_or_spread(self):
        self.add(18)
        self.choose(2, 1)
        self.add(4)
        ed = self.editor
        for jack in (0, 1):
            ed._add_connection(1, 0, 0, jack, 100, 0)
        with self.assertRaisesRegex(ValueError, "Disconnect time"):
            stage_options(ed, 0, {1: 1}, live=object())
        with self.assertRaisesRegex(ValueError, "Disconnect spread"):
            stage_options(ed, 0, {2: 0}, live=object())

    def test_sync_gate_transport_and_duration(self):
        self.add(16)
        for i, value in enumerate([15, 7, 6, 9]):
            self.choose(i, value)
        module = self.round_trip()["modules"][0]
        self.assertEqual(module["options_binary"], [15, 7, 6, 9, 0, 0, 0, 16])
        resolve_offline_jacks([module])
        self.assertEqual(module["type"], "Sync Gate")
        self.assertEqual(len(module["blocks"]), 4)

    def test_poly_pitch_auto_and_legacy_detection(self):
        self.add(193)
        module = self.round_trip()["modules"][0]
        resolve_offline_jacks([module])
        self.assertEqual(module["options_binary"][5], 3)
        self.assertEqual(module["zoib_options"][5][1][3], "Auto")
        self.catalog[193]["options"][5][1].pop()
        self.assertNotIn(193, matching_layouts(self.catalog, [module]))
        module["options_binary"][5] = 2
        legacy = matching_layouts(self.catalog, [module])[193]
        self.assertEqual(legacy["defaults"][5], 0)
        self.assertEqual(legacy["options"][5][1], ["Fundamental", "Direct", "Phase"])

    def test_poly_pitch_options_and_conditional_outputs(self):
        self.add(193)
        for i, value in enumerate([5, 3, 6, 0, 0, 1]):
            self.choose(i, value)
        module = self.round_trip()["modules"][0]
        self.assertEqual(module["options_binary"], [5, 3, 6, 0, 0, 1, 0, 193])
        resolve_offline_jacks([module])
        self.assertEqual(module["type"], "Poly Pitch")
        self.assertEqual(len(module["blocks"]), 13)
        self.choose(5, 2)
        self.choose(2, 0)
        self.choose(0, 1)
        self.choose(1, 2)
        self.choose(3, 1)
        self.choose(4, 1)
        module = self.round_trip()["modules"][0]
        self.assertEqual(module["options_binary"], [1, 2, 0, 1, 1, 2, 0, 193])
        resolve_offline_jacks([module])
        self.assertEqual(len(module["blocks"]), 3)

    def test_function_ids_are_only_in_tooltips(self):
        for i in range(self.group.childCount()):
            item = self.group.child(i)
            fid = item.data(0, Qt.UserRole)
            self.tree.setCurrentItem(item)
            self.assertEqual(item.text(0), self.catalog[fid]["name"])
            preview = self.editor.details_layout.itemAt(0).widget()
            self.assertNotIn("Function ID", preview.text())
            self.assertEqual(preview.toolTip(), f"Function ID {fid}")
            self.assertEqual(item.toolTip(0), preview.toolTip())
        self.add(192)
        header = self.editor.details_layout.itemAt(0).widget()
        self.assertEqual(header.text(), "<b>Slope Filter</b>")
        self.assertIn("Function ID 192", header.toolTip())
        self.assertIn("Function ID 192", self.editor.selected_list.item(0).toolTip())

    def test_custom_patch_point_labels_and_tooltips(self):
        self.add(4)
        self.add(192)
        root = self.editor.details_scroll.widget()
        labels = {label.text(): label.toolTip() for label in root.findChildren(QLabel)}
        self.assertEqual(labels["cutoff:"], "cutoff [1]")
        self.assertEqual(labels["resonance:"], "resonance [3]")
        form = next(g.layout() for g in root.findChildren(QGroupBox) if g.title() == "Add Connection")
        source, output, dest, inp = [form.itemAt(i, form.ItemRole.FieldRole).widget() for i in range(4)]
        self.assertEqual(output.currentText(), "4: audio out")
        self.assertEqual(output.toolTip(), "audio out [4]")
        source.setCurrentIndex(0)
        dest.setCurrentIndex(1)
        self.assertEqual(output.toolTip(), "out [0]")
        self.assertEqual(inp.itemData(0, Qt.ToolTipRole), "cutoff [1]")
        inp.setCurrentIndex(1)
        self.assertEqual(inp.currentText(), "3: resonance")
        self.assertEqual(inp.toolTip(), "resonance [3]")
        self.assertEqual(inp.currentData(), 3)

    def test_add_and_edit_device_modules(self):
        for fid in [2, 3, 4, 192]:
            self.add(fid)
        doc = self.round_trip()
        self.assertEqual([m["function_id"] for m in doc["modules"]], [2, 3, 4, 192])
        self.assertEqual([m["parameters_raw"] for m in doc["modules"]],
                         [[32768], [13093, 65535, 0], [], [36988, 0]])
        self.assertEqual([m["size"] for m in doc["modules"]], [15, 17, 14, 16])
        for i, option, value in [(0, 0, 4), (1, 3, 2), (2, 3, 4), (3, 0, 1)]:
            self.editor.selected_list.setCurrentRow(i)
            self.choose(option, value)
        doc = self.round_trip()
        self.assertEqual([m["options_binary"] for m in doc["modules"]], [
            [4, 0, 0, 0, 0, 0, 0, 2], [3, 1, 0, 2, 0, 0, 0, 3],
            [0, 0, 0, 4, 0, 0, 0, 4], [1, 1, 1, 0, 0, 0, 0, 192],
        ])

    def test_offline_custom_audio_and_modulation_in_simple(self):
        for fid in (2, 192, 4):
            self.add(fid)
        self.editor.connections = [
            {"source": "0.2", "destination": "1.0", "strength": 100},
            {"source": "2.0", "destination": "1.1", "strength": 100},
        ]
        data = self.round_trip()
        editor = PatchBuilderEditor(patch_dict=data)
        self.addCleanup(editor.close)
        view = editor.routing_editor
        view.tabs.setCurrentWidget(view.simple)
        self.assertTrue(view.doc.compatible("0.2", "1.0"))
        self.assertTrue(view.doc.compatible("2.0", "1.1"))
        self.assertNotIn("1.2", view.doc.points)
        self.assertEqual(view.doc.points["1.4"].kind, "audio_out")
        self.assertEqual([view.simple.blocks[i].name for i in (0, 1)], ["Repitch", "Slope Filter"])
        self.assertIn("cutoff", view.simple.links[2, 1, "cv"].toolTip())
        self.assertFalse(editor.zoib_catalog)
        self.assertFalse(editor.zoib_layouts)
        self.assertNotIn("zoib_jacks", data["modules"][0])
        rebuilt = PatchBinary().parse_data(PatchEncoder().encode(editor._build_patch_dict(), terminate_names=True))
        self.assertEqual(rebuilt["modules"], data["modules"])
        self.assertEqual(rebuilt["connections"], data["connections"])

    def test_offline_layout_rejects_incompatible_data_and_device_placeholders(self):
        self.add(192)
        for changes in (
            {"params": 1}, {"version": 1}, {"size_of_saveable_data": 4}, {"zoib_placeholder": True},
            {"options_binary": [0, 0, 2, 0, 0, 0, 0, 192]},
            {"blocks": {"out_2": {"position": 2, "type": "out", "isParam": False}}},
            {"blocks": {"in_0": {"position": 0, "type": "in", "isParam": True}}},
        ):
            with self.subTest(changes=changes):
                module = dict(self.round_trip()["modules"][0], **changes)
                resolve_offline_jacks([module])
                self.assertNotIn("zoib_jacks", module)
        editor = PatchBuilderEditor(patch_dict=self.round_trip(), from_device=True)
        self.addCleanup(editor.close)
        self.assertNotIn("zoib_jacks", editor.selected_modules[0][1])

    def test_restored_slope_in_picker_does_not_enable_sending_a_placeholder(self):
        self.add(192)
        doc = self.round_trip()
        doc["zoib_catalog"] = self.catalog
        doc["modules"][0]["zoib_placeholder"] = True
        editor = PatchBuilderEditor(patch_dict=doc, from_device=True)
        self.addCleanup(editor.close)
        self.assertIn("unknown fn", editor.selected_list.item(0).text())
        self.assertNotIn(192, editor.zoib_layouts)
        with patch.object(QMessageBox, "warning") as warning:
            editor._send_to_zoia()
        self.assertIn("Read From ZOIA", warning.call_args.args[2])

    def click_reset(self):
        buttons = self.editor.details_scroll.widget().findChildren(QPushButton)
        next(b for b in buttons if b.text() == "Reset to Module Defaults").click()

    def drag_cutoff_in_rack(self):
        ed = self.editor
        view = ed.routing_editor
        ed.showNormal()
        ed.resize(1100, 850)
        view.tabs.setCurrentWidget(view.rack)
        view.rack.zoom.setCurrentText("50%")
        self.app.processEvents()

        rack = view.rack.view
        start = rack.mapFromScene(rack.knobs["0.1"].pos())
        end = start - QPoint(0, 15)
        QTest.mousePress(rack.viewport(), Qt.LeftButton, Qt.NoModifier, start)
        QTest.mouseMove(rack.viewport(), end)
        QTest.mouseRelease(rack.viewport(), Qt.LeftButton, Qt.NoModifier, end)
        self.assertEqual(view.doc.values[None, "0.1"], 42988)

    def test_classic_custom_color_preserves_rack_history(self):
        self.add(192)
        ed = self.editor
        view = ed.routing_editor
        self.drag_cutoff_in_rack()
        history = view.doc.undo.copy()
        before = deepcopy(ed.selected_modules[0][1])
        view.tabs.setCurrentWidget(view.classic)
        ed.selected_list.setCurrentRow(0)
        group = next(g for g in ed.details_scroll.widget().findChildren(QGroupBox)
                     if g.title() == "Module Options")
        group.layout().itemAtPosition(0, 1).widget().setCurrentText("purple")
        self.app.processEvents()
        self.assertEqual(view.doc.undo[:-1], history)
        self.assertEqual(ed.selected_modules[0][1], dict(before, color="Purple"))
        view.undo.click()
        self.assertEqual(ed.selected_modules[0][1], before)
        view.undo.click()
        self.assertEqual(view.doc.values[None, "0.1"], 36988)
        view.redo.click()
        view.redo.click()
        self.assertEqual(ed.selected_modules[0][1], dict(before, color="Purple"))

    def test_classic_custom_option_and_reset_preserve_rack_history(self):
        self.add(192)
        self.add(2)
        ed = self.editor
        view = ed.routing_editor
        view._edit("0.4", "1.0", 9175)

        def image():
            return PatchEncoder().encode(ed._build_patch_dict(), terminate_names=True)

        original = image()
        self.drag_cutoff_in_rack()
        after_knob = image()
        history = view.doc.undo.copy()
        self.assertEqual(history[-1].new, 42988)

        view.tabs.setCurrentWidget(view.classic)
        ed.selected_list.setCurrentRow(0)
        self.choose(2, 0)
        self.app.processEvents()
        after_option = image()
        self.assertEqual(ed.connections[0]["source"], "0.2")
        self.assertEqual(ed.connections[0]["strength_raw"], 9175)
        self.assertEqual(ed.selected_modules[0][1]["parameters_raw"], [42988])
        with self.subTest(action="option"):
            self.assertEqual(view.doc.undo[:-1], history)

        ed.module_overrides["zoib:192"] = {"color": "Red"}
        with patch.object(ed, "_save_module_overrides") as save:
            self.click_reset()
            self.app.processEvents()
            save.assert_called_once()
        self.assertNotIn("zoib:192", ed.module_overrides)
        self.assertEqual(ed.selected_modules[0][1]["parameters_raw"], [36988, 0])
        self.assertEqual(ed.connections[0]["source"], "0.4")
        self.assertEqual(image(), original)
        self.assertEqual(view.doc.undo[:-2], history)
        self.click_reset()
        self.app.processEvents()
        self.assertEqual(len(view.doc.undo), len(history) + 2)
        view.tabs.setCurrentWidget(view.rack)
        for expected in (after_option, after_knob, original):
            view.undo.click()
            self.app.processEvents()
            self.assertEqual(image(), expected)
        self.assertNotIn("zoib:192", ed.module_overrides)
        for expected in (after_knob, after_option, original):
            view.redo.click()
            self.app.processEvents()
            self.assertEqual(image(), expected)

    def test_rejected_custom_combo_and_reset_preserve_cable_star_and_override(self):
        self.add(4)
        self.choose(5, 1)
        ed = self.editor
        view = ed.routing_editor
        ed.param_controls["0_phase [1]"]["star_checkbox"].click()
        view._sync_classic()
        view._edit("0.0", "0.1", 8123)
        ed.module_overrides["zoib:4"] = {"values": [0, 0, 0, 0, 0, 1, 0]}
        with patch.object(ed, "_save_module_overrides") as save:
            for reason in ("Unstar", "Disconnect"):
                before = deepcopy(view._classic_data())
                history = view.doc.undo.copy()
                with patch.object(QMessageBox, "warning") as warning:
                    self.choose(5, 0)
                    self.assertEqual(self.option_combo(5).currentIndex(), 1)
                    self.assertIn(reason, warning.call_args.args[2])
                    self.click_reset()
                    self.assertEqual(warning.call_count, 2)
                    self.assertIn(reason, warning.call_args.args[2])
                self.app.processEvents()
                self.assertEqual(view._classic_data(), before)
                self.assertEqual(view.doc.undo, history)
                self.assertIn("zoib:4", ed.module_overrides)
                save.assert_not_called()
                if reason == "Unstar":
                    ed.param_controls["0_phase [1]"]["star_checkbox"].click()
                    view._sync_classic()
                    view._edit("0.0", "0.1", 9175)

    def test_custom_reset_with_unchanged_options_restores_knob_only(self):
        self.add(192)
        ed = self.editor
        view = ed.routing_editor
        ed.param_controls["0_cutoff [1]"]["spinbox"].setValue(0.25)
        history = view.doc.undo.copy()
        self.click_reset()
        self.app.processEvents()
        self.assertEqual(view.doc.undo[:-1], history)
        self.assertEqual(view.doc.values[None, "0.1"], 36988)
        view.undo.click()
        self.assertEqual(self.round_trip()["modules"][0]["parameters_raw"], [16384, 0])

    def test_stock_layout_and_custom_defaults(self):
        ed = self.editor
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        ed.patch_save = SimpleNamespace(back_path=directory.name)
        self.add(2)
        self.add(192)
        root = ed.details_scroll.widget()
        group = next(g for g in root.findChildren(QGroupBox) if g.title() == "Module Options")
        grid = group.layout()
        self.assertEqual([grid.itemAtPosition(i, j).widget().text()
                          for i in (0, 1) for j in (0, 2)], ["color", "mode", "slope", "resonance"])

        def click(text):
            buttons = ed.details_scroll.widget().findChildren(QPushButton)
            next(b for b in buttons if b.text() == text).click()

        grid.itemAtPosition(0, 1).widget().setCurrentIndex(2)
        self.choose(2, 0)
        ed.param_controls["1_cutoff [1]"]["spinbox"].setValue(0.25)
        with patch.object(QMessageBox, "information"):
            click("Save as Default Override")
        ed._load_module_overrides()
        self.add(192)
        module = self.round_trip()["modules"][2]
        self.assertEqual(module["color"], "Red")
        self.assertEqual(module["parameters_raw"], [16384])
        self.assertEqual(module["options_binary"][2], 0)
        ed._add_connection(2, 2, 0, 0, 100, 2)
        click("Reset to Module Defaults")
        doc = self.round_trip()
        self.assertEqual(doc["connections"][0]["source"], "2.4")
        self.assertEqual(doc["modules"][2]["parameters_raw"], [36988, 0])
        self.assertEqual(doc["modules"][2]["color"], "Blue")
        self.assertEqual(doc["modules"][1]["parameters_raw"], [16384])
        ed._load_module_overrides()
        self.assertNotIn("zoib:192", ed.module_overrides)

    def test_conditional_ports_and_wires(self):
        for fid in [2, 4, 192]:
            self.add(fid)
        ed = self.editor
        ed.selected_modules[2][1]["parameters_raw"][0] = 12345
        ed._add_connection(2, 4, 0, 0, 97, 2)
        ed._add_connection(1, 0, 2, 1, 52, 2)
        ed._add_connection(1, 0, 2, 0, 45, 2)  # CV to audio
        ed._add_connection(1, 0, 2, 1, 52, 2)  # duplicate
        self.choose(2, 0)
        doc = self.round_trip()
        self.assertEqual(doc["modules"][2]["parameters_raw"], [12345])
        self.assertEqual(doc["modules"][2]["size"], 15)
        self.assertEqual([(w["source"], w["destination"], w["strength_raw"])
                          for w in doc["connections"]], [("2.2", "0.0", 9700), ("1.0", "2.1", 5200)])
        self.choose(2, 1)
        ed._add_connection(1, 0, 2, 3, 80, 2)
        with patch.object(QMessageBox, "warning") as warning:
            self.choose(2, 0)
            warning.assert_called_once()
        doc = self.round_trip()
        self.assertEqual(doc["connections"][0]["source"], "2.4")
        self.assertEqual(doc["modules"][2]["parameters_raw"], [12345, 0])
        self.assertEqual(doc["modules"][2]["options_binary"][2], 1)

    def test_experimental_options_remap_conditional_output_and_undo(self):
        self.add(192)
        self.add(2)
        ed = self.editor
        ed.selected_modules[0][1]["parameters_raw"] = [23456, 45678]
        ed._add_connection(0, 4, 1, 0, 97, 0)
        ed.routing_editor.tabs.setCurrentWidget(ed.routing_editor.rack)
        panel = ed.routing_editor
        with self.assertRaisesRegex(ValueError, "Disconnect"):
            stage_options(ed, 0, {2: 0}, live=object())
        panel._submit(stage_options(ed, 0, {2: 0}, "Green"), "edit")
        data = self.round_trip()
        self.assertEqual(data["connections"][0]["source"], "0.2")
        self.assertEqual(data["modules"][0]["parameters_raw"], [23456])
        self.assertEqual(data["modules"][0]["color"], "Green")
        panel.undo.click()
        data = self.round_trip()
        self.assertEqual(data["connections"][0]["source"], "0.4")
        self.assertEqual(data["modules"][0]["parameters_raw"], [23456, 45678])

    def test_existing_instance_preserves_raw_values_and_star(self):
        self.add(192)
        module = self.editor.selected_modules[0][1]
        module["parameters_raw"] = [23456, 45678]
        module["starred_params"] = {"resonance [3]"}
        module["starred_cc"] = {"resonance [3]": 14}
        doc = self.editor._build_patch_dict()
        doc["zoib_catalog"] = self.catalog
        self.editor = PatchBuilderEditor(patch_dict=doc, from_device=True)
        self.addCleanup(self.editor.close)
        self.editor.selected_list.setCurrentRow(0)
        self.choose(0, 1)
        with patch.object(QMessageBox, "warning") as warning:
            self.choose(2, 0)
            warning.assert_called_once()
        result = self.round_trip()
        self.assertEqual(result["modules"][0]["parameters_raw"], [23456, 45678])
        self.assertEqual(result["modules"][0]["options_binary"][:3], [1, 1, 1])
        self.assertEqual(result["starred"], [{"module": 0, "block": 3, "midi_cc": 14}])

    def test_mismatch_does_not_guess_a_layout(self):
        self.add(197)
        self.editor.add_selected_module()
        self.assertFalse(self.editor.selected_modules)
        self.add(192)
        module = self.editor.selected_modules[0][1]
        module["blocks"].pop("audio out [4]")
        self.assertNotIn(192, matching_layouts(self.catalog, [module]))
        self.catalog[2]["options"][0][1].reverse()
        self.assertNotIn(2, matching_layouts(self.catalog, []))
