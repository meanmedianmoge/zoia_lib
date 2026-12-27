import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QComboBox, QGroupBox, QLabel, QMessageBox, QPushButton

from zoia_lib.backend.patch_binary import PatchBinary
from zoia_lib.backend.patch_encode import PatchEncoder
from zoia_lib.backend.zoib_layouts import matching_layouts
from zoia_lib.interface.ZOIALibrarian_editor import PatchBuilderEditor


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

    def choose(self, option, value):
        root = self.editor.details_scroll.widget()
        group = next(g for g in root.findChildren(QGroupBox) if g.title() == "Module Options")
        group.findChildren(QComboBox)[option + 1].setCurrentIndex(value)

    def round_trip(self):
        image = PatchEncoder().encode(self.editor._build_patch_dict(), terminate_names=True)
        return PatchBinary().parse_data(image)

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
        self.add(15)
        header = self.editor.details_layout.itemAt(0).widget()
        self.assertEqual(header.text(), "<b>Slope Filter</b>")
        self.assertIn("Function ID 15", header.toolTip())
        self.assertIn("Function ID 15", self.editor.selected_list.item(0).toolTip())

    def test_custom_patch_point_labels_and_tooltips(self):
        self.add(4)
        self.add(15)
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
        for fid in [2, 3, 4, 15]:
            self.add(fid)
        doc = self.round_trip()
        self.assertEqual([m["function_id"] for m in doc["modules"]], [2, 3, 4, 15])
        self.assertEqual([m["parameters_raw"] for m in doc["modules"]],
                         [[32768], [13093, 65535, 0], [], [36988, 0]])
        self.assertEqual([m["size"] for m in doc["modules"]], [15, 17, 14, 16])
        for i, option, value in [(0, 0, 4), (1, 3, 2), (2, 3, 4), (3, 0, 1)]:
            self.editor.selected_list.setCurrentRow(i)
            self.choose(option, value)
        doc = self.round_trip()
        self.assertEqual([m["options_binary"] for m in doc["modules"]], [
            [4, 0, 0, 0, 0, 0, 0, 2], [3, 1, 0, 2, 0, 0, 0, 3],
            [0, 0, 0, 4, 0, 0, 0, 4], [1, 1, 1, 0, 0, 0, 0, 15],
        ])

    def test_stock_layout_and_custom_defaults(self):
        ed = self.editor
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        ed.patch_save = SimpleNamespace(back_path=directory.name)
        self.add(2)
        self.add(15)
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
        self.add(15)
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
        self.assertNotIn("zoib:15", ed.module_overrides)

    def test_conditional_ports_and_wires(self):
        for fid in [2, 4, 15]:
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

    def test_existing_instance_preserves_raw_values_and_star(self):
        self.add(15)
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
        self.add(15)
        module = self.editor.selected_modules[0][1]
        module["blocks"].pop("audio out [4]")
        self.assertNotIn(15, matching_layouts(self.catalog, [module]))
        self.catalog[2]["options"][0][1].reverse()
        self.assertNotIn(2, matching_layouts(self.catalog, []))
