from contextlib import nullcontext
from copy import deepcopy
from dataclasses import replace
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QPoint, QPointF, QTimer, Qt
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtWidgets import QMenu
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDoubleSpinBox, QFormLayout, QGroupBox, QLabel, QListWidget,
    QMainWindow, QMessageBox, QPushButton, QSpinBox, QTreeWidget, QLineEdit,
)

from zoia_lib.backend import zoib, zoib_live
from zoia_lib.backend.patch_binary import PatchBinary
from zoia_lib.backend.patch_encode import PatchEncoder
from zoia_lib.interface.ZOIALibrarian_editor import PatchBuilderEditor, PageLayoutCell, ZOIALibrarianEditor
from zoia_lib.interface.ZOIALibrarian_midi import LiveEditorTab, PatchUpload
from zoia_lib.interface.routing_editor import AddModuleDialog, Control, ModuleOptionsDialog
from zoia_lib.interface.routing_options import stage_options
from zoia_lib.interface.routing_simple import place


class TestRoutingEditor(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication(["test", "-platform", "offscreen"])
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.window = QMainWindow()
        self.window.path = self.folder.name
        self.addCleanup(self.window.close)
        self.midi = LiveEditorTab(self.window)
        self.window.live_editor = self.midi
        self.midi.connection = Mock(input=object(), output=object(), clock_running=False, clock_error=None)
        self.midi.connection.receive.return_value = iter(())
        self.addCleanup(self.midi.shutdown)
        builder = PatchBuilderEditor()
        for name, page, position in (("LFO", 0, 12), ("SV Filter", 1, 20)):
            mid = next(k for k, m in builder.module_index.items() if m["name"] == name)
            cfg = builder._default_module_config_base(mid)
            cfg.update(page=page, position=[position])
            builder.selected_modules.append((mid, cfg))
        builder.selected_modules[3][1]["parameters"]["frequency"] = 12345 / 65535
        self.data = PatchBinary().parse_data(PatchEncoder().encode(builder._build_patch_dict()))
        builder.close()
        self.state = (4, 123, 567)
        self.data.update(zoib_state=self.state, zoib_connection_id=0)
        self.editor = PatchBuilderEditor(window=self.window, patch_dict=self.data, from_device=True)
        self.addCleanup(self.editor.close)
        self.editor.routing_editor.tabs.setCurrentWidget(self.editor.routing_editor.rack)
        self.view = self.editor.routing_editor
        self.doc = self.view.doc

    def test_device_color_headers_and_sparse_page_names(self):
        encoder = PatchEncoder()
        for count in (0, 1, 2):
            with self.subTest(count=count):
                patch = self.editor._build_patch_dict()
                patch.update(pages=[""] * count, pages_count=count, page_name_count=count)
                patch["modules"][0].update(header_color_id=3, color="Blue")
                image = encoder.encode(patch, param_order_mode="order")
                doc = PatchBinary().parse_data(image)
                self.assertEqual(doc["pages"], ["", ""])
                self.assertEqual(doc["page_name_count"], count)
                editor = PatchBuilderEditor(patch_dict=doc, from_device=True)
                self.addCleanup(editor.close)
                self.assertEqual(encoder.encode(editor._build_patch_dict(), param_order_mode="order"), image)
                editor.toggle_page_layout_view()
                grid = editor.page_layout_window.centralWidget()
                name = grid.container.findChild(QLineEdit, "page_name_1")
                name.setText("Voices")
                name.editingFinished.emit()
                editor.selected_list.setCurrentRow(0)
                self.classic_option_combo(editor, "color").setCurrentText("green")
                edited = PatchBinary().parse_data(encoder.encode(editor._build_patch_dict()))
                self.assertEqual(edited["pages"], ["", "Voices"])
                self.assertEqual(edited["modules"][0]["header_color_id"], 2)
                self.assertEqual(edited["colors"][0], 2)

    def test_classic_default_and_nested_views(self):
        editor = PatchBuilderEditor()
        self.addCleanup(editor.close)
        view = editor.routing_editor
        self.assertIs(view.tabs.currentWidget(), editor.builder)
        for tabs, labels in ((view.tabs, ["Classic", "Block", "Rack", "Pads", "Routing"]),
                             (view.routing, ["Matrix", "Tracker"])):
            self.assertEqual([tabs.tabText(i) for i in range(tabs.count())], labels)
            self.assertEqual(tabs.currentIndex(), 0)
        self.assertFalse(hasattr(editor, "detail_tabs"))
        self.assertEqual(view.rack.zoom.currentText(), "80%")
        self.assertAlmostEqual(view.rack.view.transform().m11(), 0.8)
        self.assertFalse(editor.browser.isHidden())
        self.assertFalse(hasattr(view, "inspector_position"))

    def test_local_edit_opens_selected_version_in_block(self):
        local = Mock()
        local.get_local_selected.return_value = "63000_v2"
        local.get_viz.return_value = self.data
        before = deepcopy(self.data)
        launcher = ZOIALibrarianEditor(None, self.folder.name, None, None, self.window, local)
        self.addCleanup(launcher.close)
        launcher.edit_patch()
        editor = launcher.widget
        self.addCleanup(editor.close)
        routing = editor.routing_editor
        self.assertEqual(editor.patch_id, "63000_v2")
        self.assertIs(routing.tabs.currentWidget(), routing.simple)
        self.assertEqual(self.data, before)
        self.assertFalse(editor.from_device)
        editor.close()
        local.get_viz.return_value = None
        last = launcher.widget
        launcher.edit_patch()
        self.assertIs(launcher.widget, last)

    def test_patch_actions_in_shared_header(self):
        self.window.show_midi_test = Mock()
        self.window.read_patch_from_zoia = Mock()
        self.window.send_patch_to_zoia = Mock()
        editor = PatchBuilderEditor(window=self.window)
        self.addCleanup(editor.close)
        view = editor.routing_editor
        bar = view.layout().itemAt(0).layout()
        self.assertEqual([b.text() for b in editor.patch_actions],
                         ["Read From ZOIA", "Send to ZOIA", "Export Patch", "MIDI Test…"])
        for button in editor.patch_actions:
            self.assertGreater(bar.indexOf(button), bar.indexOf(view.redo))
        self.assertFalse(hasattr(editor, "toggle_page_layout_btn"))
        self.assertFalse(hasattr(editor, "toggle_routing_btn"))

    def test_simple_layout_handles_branches_cycles_and_self_loops(self):
        edges = [(1, 2), (2, 3), (1, 3), (2, 1), (0, 1), (4, 5), (5, 4), (7, 7)]
        nodes = {n for pair in edges for n in pair}
        grid = place(nodes, edges, {3})
        self.assertEqual(grid, place(nodes, edges[::-1], {3}))
        self.assertEqual(set(grid), nodes)
        self.assertEqual(len(set(grid.values())), len(nodes))
        self.assertEqual([grid[i][1] for i in (0, 1, 3)], [0, 0, 0])
        self.assertGreater(grid[2][1], 0)
        self.assertLess(grid[1][0], grid[2][0])

    def test_simple_parallel_cables_and_self_feedback(self):
        view = self.view
        pairs = [("0.0", "1.0"), ("0.1", "1.1"), ("0.0", "3.0"), ("2.3", "2.0")]
        for a, b in pairs:
            view._edit(a, b, 10000)
        view.tabs.setCurrentWidget(view.simple)
        graph = view.simple
        self.assertEqual(set(graph.blocks), {0, 1, 2, 3})
        self.assertEqual(graph.links[0, 1, "audio"].pairs, pairs[:2])
        self.assertEqual(len(graph.links), 3)
        self.assertGreater(graph.links[2, 2, "cv"].path().length(), 0)
        for (a, b, signal), link in graph.links.items():
            for n, block in graph.blocks.items():
                if n not in (a, b):
                    self.assertFalse(link.shape().intersects(block.sceneBoundingRect()))

    def test_block_audio_only_refits_and_restores_without_editing(self):
        view = self.view
        view._edit("2.3", "3.1", 7356)
        view._edit("0.0", "3.0", 9156)
        self.editor.showNormal()
        view.tabs.setCurrentWidget(view.simple)
        self.app.processEvents()
        graph = view.simple
        canvas = graph.canvas
        wires = deepcopy(self.editor.connections)
        history = len(view.doc.undo)
        for expected in ({0, 3}, {0, 2, 3}):
            canvas.zoom(3)
            graph.audio_only.click()
            self.app.processEvents()
            self.assertTrue(canvas.auto_fit)
            self.assertEqual(set(graph.blocks), expected)
            self.assertEqual(set(graph.links), {(0, 3, "audio")} if len(expected) == 2 else
                             {(0, 3, "audio"), (2, 3, "cv")})
            rect = canvas.mapFromScene(canvas.scene().itemsBoundingRect()).boundingRect()
            self.assertTrue(canvas.viewport().rect().contains(rect))
        self.assertEqual(self.editor.connections, wires)
        self.assertEqual(len(view.doc.undo), history)
        view._undo()
        graph.audio_only.click()
        self.assertFalse(graph.blocks)
        graph.audio_only.click()
        self.assertEqual(set(graph.blocks), {2, 3})

    def test_block_filters_color_modules_independently_of_cables(self):
        view = self.view
        mid = next(k for k, m in self.editor.module_index.items() if m["name"] == "Env Follower")
        view._submit(self.doc.add_module(mid, 2), "edit")
        view._edit("0.0", "4.0", 10000)
        view._edit("4.3", "3.1", 10000)
        view.tabs.setCurrentWidget(view.simple)
        graph = view.simple
        orange = graph.links[0, 4, "audio"].pen().color()
        teal = graph.links[4, 3, "cv"].pen().color()
        self.assertNotEqual(orange, teal)
        self.assertEqual(graph.blocks[4].color, teal)
        self.assertEqual(graph.blocks[3].color, orange)
        graph.audio_only.click()
        self.assertEqual(set(graph.links), {(0, 4, "audio")})
        self.assertEqual(graph.blocks[0].color, orange)
        self.assertEqual(graph.blocks[4].color, teal)
        graph.modulation_only.click()
        self.assertEqual(set(graph.links), {(4, 3, "cv")})
        self.assertEqual(graph.blocks[4].color, teal)
        self.assertEqual(graph.blocks[3].color, orange)

    def test_block_modulation_only_keeps_audio_targets_and_refits(self):
        view = self.view
        view._edit("0.0", "3.0", 9156)
        view._edit("2.3", "3.1", 7356)
        self.editor.showNormal()
        view.tabs.setCurrentWidget(view.simple)
        self.app.processEvents()
        graph = view.simple
        wires = deepcopy(self.editor.connections)
        history = len(view.doc.undo)
        graph.audio_only.click()
        graph.canvas.zoom(3)
        graph.modulation_only.click()
        self.app.processEvents()
        self.assertFalse(graph.audio_only.isChecked())
        self.assertTrue(graph.canvas.auto_fit)
        self.assertEqual(set(graph.blocks), {2, 3})
        self.assertEqual(set(graph.links), {(2, 3, "cv")})
        self.assertIn("frequency", graph.links[2, 3, "cv"].toolTip())
        rect = graph.canvas.mapFromScene(graph.canvas.scene().itemsBoundingRect()).boundingRect()
        self.assertTrue(graph.canvas.viewport().rect().contains(rect))
        graph.modulation_only.click()
        self.assertEqual(set(graph.blocks), {0, 2, 3})
        self.assertEqual(self.editor.connections, wires)
        self.assertEqual(len(view.doc.undo), history)
        view._undo()
        graph.modulation_only.click()
        self.assertFalse(graph.blocks)
        graph.audio_only.click()
        self.assertFalse(graph.modulation_only.isChecked())
        self.assertEqual(set(graph.blocks), {0, 3})

    def test_block_wires_unconnected_modules_and_edits_arrow(self):
        view = self.view
        graph = view.simple
        self.editor.showNormal()
        view.tabs.setCurrentWidget(graph)
        self.app.processEvents()
        self.assertFalse(graph.blocks)
        QTest.mouseClick(graph.connections, Qt.LeftButton)
        for box, key in ((graph.output, "2.3"), (graph.input, "3.1")):
            self.assertGreaterEqual(box.findData(key), 0)
            box.activated.emit(box.findData(key))
        self.assertEqual(graph.input.findData("3.0"), -1)
        view.strength.spin.setValue(-8.25)
        QTest.mouseClick(view.connect_button, Qt.LeftButton)
        self.assertEqual(self.doc.values["2.3", "3.1"], 9175)
        QTest.mouseClick(graph.connections, Qt.LeftButton)
        self.app.processEvents()
        link = graph.links[2, 3, "cv"]
        canvas = graph.canvas
        point = canvas.mapFromScene(link.path().pointAtPercent(.5))
        QTest.mouseClick(canvas.viewport(), Qt.LeftButton, Qt.NoModifier, point)
        self.assertTrue(graph.connections.isChecked())
        self.assertEqual(view.connect_button.text(), "Disconnect")
        view.strength.spin.setValue(-2.75)
        self.assertEqual(self.doc.values["2.3", "3.1"], 9725)
        QTest.mouseClick(view.connect_button, Qt.LeftButton)
        self.assertFalse(graph.links)
        view.undo.click()
        self.assertEqual(self.doc.values["2.3", "3.1"], 9725)
        view.redo.click()
        self.assertFalse(self.editor.connections)
        self.assertIs(view.tabs.currentWidget(), graph)

    def test_block_audio_jack_menu_stays_in_block(self):
        view = self.view
        graph = view.simple
        view._edit("0.0", "3.0", 9350)
        view.tabs.setCurrentWidget(graph)
        graph.audio_only.click()
        graph.connections.click()

        def choose_first():
            menu = self.app.activePopupWidget()
            menu.setActiveAction(menu.actions()[0])
            QTest.keyClick(menu, Qt.Key_Return)

        QTimer.singleShot(30, choose_first)
        graph.canvas.picked.emit(0)
        self.assertEqual(graph.output.currentData(), "0.0")
        graph.input.activated.emit(graph.input.findData("3.0"))
        self.assertEqual(view.strength.spin.value(), -6.5)
        view.connect_button.click()
        self.assertFalse(graph.links)
        view.connect_button.click()
        self.assertIn((0, 3, "audio"), graph.links)
        self.assertIs(view.tabs.currentWidget(), graph)

    def test_block_grouped_arrow_and_filters(self):
        view = self.view
        graph = view.simple
        view._edit("2.3", "3.1", 9000)
        view._edit("2.3", "3.2", 8000)
        view.tabs.setCurrentWidget(graph)
        graph.modulation_only.click()
        link = graph.links[2, 3, "cv"]
        self.assertEqual(len(link.pairs), 2)

        def pick_second():
            menu = self.app.activePopupWidget()
            pos = menu.actionGeometry(menu.actions()[1]).center()
            QTest.mouseMove(menu, pos)
            QTest.mouseClick(menu, Qt.LeftButton, Qt.NoModifier, pos)
            menu.close()

        QTimer.singleShot(50, pick_second)
        graph.canvas.cable_picked.emit(link.pairs)
        self.assertEqual(graph.input.currentData(), "3.2")
        self.assertEqual(view.strength.spin.value(), -20)
        view.connect_button.click()
        self.assertEqual(graph.links[2, 3, "cv"].pairs, [("2.3", "3.1")])
        graph.audio_only.click()
        self.assertTrue(view.selected.isHidden())
        self.assertEqual(graph.output.findData("2.3"), -1)
        self.assertGreaterEqual(graph.output.findData("0.0"), 0)
        self.assertEqual(self.doc.values["2.3", "3.1"], 9000)

    def test_simple_routing_follows_edits_and_opens_classic(self):
        view = self.view
        view._edit("2.3", "3.1", 7356)
        view._edit("0.0", "3.0", 9156)
        view.tabs.setCurrentWidget(view.simple)
        self.assertTrue(view.selected.isHidden())
        graph = view.simple
        self.assertEqual(set(graph.blocks), {0, 2, 3})
        self.assertEqual(set(graph.links), {(0, 3, "audio"), (2, 3, "cv")})
        self.assertIn("frequency", graph.links[2, 3, "cv"].toolTip())
        self.assertGreater(graph.positions[2][1], graph.positions[3][1])
        graph.canvas.highlight(graph.blocks[0])
        self.assertLess(graph.links[2, 3, "cv"].opacity(), 1)
        view._undo()
        self.assertEqual(set(graph.blocks), {2, 3})
        self.assertEqual(set(graph.links), {(2, 3, "cv")})
        self.editor.showNormal()
        self.app.processEvents()
        canvas = graph.canvas
        scale = canvas.transform().m11()
        canvas.zoom(1.25)
        self.assertGreater(canvas.transform().m11(), scale)
        canvas.fit()
        self.app.processEvents()
        point = canvas.mapFromScene(graph.blocks[3].sceneBoundingRect().center())
        QTest.mouseClick(canvas.viewport(), Qt.LeftButton, Qt.NoModifier, point)
        self.assertIs(view.tabs.currentWidget(), view.classic)
        self.assertEqual(self.editor.selected_list.currentRow(), 3)

    def test_classic_direct_edit_updates_rack_and_invalidates_device(self):
        self.view.tabs.setCurrentIndex(0)
        self.editor.selected_list.setCurrentRow(3)
        self.editor.param_controls["3_frequency"]["spinbox"].setValue(.6)
        self.app.processEvents()
        self.assertFalse(self.view.live_check.isEnabled())
        self.assertEqual(self.doc.values[None, "3.1"], round(.6 * 65535))
        self.view.tabs.setCurrentWidget(self.view.rack)
        self.assertEqual(self.doc.values[None, "3.1"], round(.6 * 65535))
        self.assertIn("3.1", self.view.rack.view.knobs)
        self.view.undo.click()
        self.assertEqual(self.doc.values[None, "3.1"], 12345)
        self.assertTrue(self.view.live_check.isEnabled())

    def test_live_classic_acknowledgement_and_tab_switch(self):
        view = self.view
        view.tabs.setCurrentIndex(0)
        self.arm()
        self.editor.selected_list.setCurrentRow(3)
        details = self.editor.details_scroll.widget().findChild(QTreeWidget)
        details.setCurrentItem(details.topLevelItem(1))
        sources = self.editor.details_scroll.widget().findChild(QComboBox)
        sources.activated.emit(sources.findData("2.3"))
        with patch.object(zoib_live, "apply", return_value=self.live) as edit:
            view.connect_button.click()
            self.assertEqual(self.editor.connections, [])
            self.wait_transfer()
            edit.assert_called_once()
            self.assertEqual(self.editor.connections[0]["source"], "2.3")
            for page in (view.rack, view.pads, view.routing, view.simple, view.classic):
                view.tabs.setCurrentWidget(page)
                self.assertIs(view.live, self.live)
                self.assertEqual((view.source, view.target), ("2.3", "3.1"))
                if page is view.routing:
                    view.routing.setCurrentIndex(1)
                    self.assertIs(view.live, self.live)
                    self.assertEqual(view.tracker.currentItem().text(3), "0.00 dB")
                elif page is view.simple:
                    self.assertIs(view.live, self.live)
                    self.assertEqual(len(view.simple.blocks), 2)
                    edit.assert_called_once()
            control = self.editor.details_scroll.widget().findChild(Control, "3.1")
            self.assertIsNotNone(control)
            control.slider.setValue(23456)
            self.assertEqual(self.doc.values[None, "3.1"], 12345)
            self.wait_transfer()
            self.assertEqual(self.doc.values[None, "3.1"], 23456)
            self.assertEqual(edit.call_count, 2)
        view.live_check.click()
        self.assertIsNone(view.live)
        self.assertIn("3_frequency", self.editor.param_controls)

    @staticmethod
    def pick_lfo(dialog):
        dialog.show()
        QTest.keyClicks(dialog.search, "lfo")
        dialog.page.setCurrentIndex(2)
        QTest.keyClick(dialog.search, Qt.Key_Return)
        return dialog.result()

    def test_add_and_remove_from_every_view(self):
        view = self.view
        rack = self.open_rack()
        for tab in range(view.tabs.count()):
            with self.subTest(view=view.tabs.tabText(tab)), \
                 patch.object(AddModuleDialog, "exec", self.pick_lfo), \
                 patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
                view.tabs.setCurrentIndex(tab)
                view.add_module.trigger()
                self.app.processEvents()
                self.assertEqual(view.tabs.currentIndex(), tab)
                self.assertEqual(view.module.currentText(), "P3  #4  LFO")
                self.assertEqual(self.doc.points["4.3"].address, (2, 0, 3))
                self.assertEqual(view.current_page, 2)
                self.assertEqual(self.editor.selected_list.count(), 5)
                self.assertNotEqual(view.from_box.findData("4.3"), -1)
                self.assertTrue(view.review.isEnabled())
                if view.tabs.currentWidget() is view.rack:
                    self.assertIn("4.3", rack.jacks)
                    self.assertEqual(view.rack.zoom.currentText(), "50%")
                view.remove_module.trigger()
                self.assertNotIn("4.3", self.doc.points)
                self.assertEqual(view.from_box.findData("4.3"), -1)
                self.assertEqual(len(view.doc.pages), 2)
                self.assertEqual(view.module.count(), 4)
                self.assertFalse(self.doc.dirty)
                self.assertTrue(view.live_check.isEnabled())
        self.assertNotIn(4, rack.panels)

    def test_remove_connected_module_undo_redo_discard(self):
        view = self.view
        view._edit("2.3", "3.1", 7356)
        view._edit("0.0", "3.0", 9156)
        self.doc.mark_synced()
        before = self.editor._build_patch_dict()
        image = PatchEncoder().encode(before)
        view.tabs.setCurrentWidget(view.pads)
        QTest.mouseClick(self.cell(0, 13), Qt.LeftButton)
        self.assertEqual(view.module.currentIndex(), 2)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Cancel) as confirm:
            view.remove_module.trigger()
            self.assertIn("1 connected cable", confirm.call_args.args[2])
            self.assertEqual(len(self.editor.connections), 2)
            confirm.return_value = QMessageBox.Yes
            view.remove_module.trigger()
        self.assertEqual(len(list(self.doc.differences())), 1)
        saved = PatchBinary().parse_data(PatchEncoder().encode(self.editor._build_patch_dict()))
        self.assertEqual(len(saved["connections"]), 1)
        self.assertEqual(saved["connections"][0]["destination"], "2.0")
        self.assertEqual(saved["connections"][0]["strength_raw"], 9156)
        view.undo.click()
        self.assertEqual(image, PatchEncoder().encode(self.editor._build_patch_dict()))
        view.redo.click()
        self.assertEqual(self.editor.selected_list.count(), 3)
        self.editor.routing_editor.tabs.setCurrentIndex(0)
        self.editor.routing_editor.tabs.setCurrentWidget(self.editor.routing_editor.rack)
        self.assertIs(self.editor.routing_editor, view)
        self.doc.discard()
        view._modules_changed()
        self.assertEqual(self.editor.selected_list.count(), 4)
        self.assertEqual(image, PatchEncoder().encode(self.editor._build_patch_dict()))
        self.assertFalse(self.doc.undo)

    def test_empty_patch_and_full_page(self):
        view = self.view
        for index in reversed(range(4)):
            view._submit(self.doc.remove_module(index), "edit")
        self.assertFalse(view.remove_module.isEnabled())
        self.assertTrue(view.add_module.isEnabled())
        for i in range(20):
            change = self.doc.add_module("5", 0)
            self.assertEqual(change.location, (0, i * 2))
            self.doc.commit(change)
        with self.assertRaisesRegex(ValueError, "No room"):
            self.doc.add_module("5", 0)
        self.assertEqual(self.doc.add_module("5", 1).location, (1, 0))

    @staticmethod
    def configure_lfo(dialog):
        dialog.choices[0].setCurrentText("sine")
        dialog.choices[1].setCurrentText("on")
        dialog.color.setCurrentText("Red")
        dialog.apply.click()
        return dialog.result()

    def context_event(self, widget, pos, action=None):
        labels = []
        def choose():
            menu = self.app.activePopupWidget()
            if not isinstance(menu, QMenu):
                return
            labels.extend(a.text() for a in menu.actions())
            if action is None or action >= len(labels):
                menu.close()
            else:
                menu.setActiveAction(menu.actions()[action])
                QTest.keyClick(menu, Qt.Key_Return)

        timer = QTimer()
        timer.setSingleShot(True)
        timer.timeout.connect(choose)
        timer.start(10)
        event = QContextMenuEvent(QContextMenuEvent.Mouse, pos, widget.mapToGlobal(pos))
        self.app.sendEvent(widget, event)
        timer.stop()
        return labels

    def test_module_context_menus_target_clicked_module(self):
        rack = self.open_rack()
        view = self.view
        original = PatchEncoder().encode(self.editor._build_patch_dict())
        for tab in (view.rack, view.pads):
            view.tabs.setCurrentWidget(tab)
            self.app.processEvents()
            for action in (0, 1):
                view.module.setCurrentIndex(0)
                if tab is view.rack:
                    widget = rack.viewport()
                    pos = rack.mapFromScene(rack.panels[2].pos() + QPointF(50, 14))
                else:
                    widget = self.cell(0, 13)  # An unlabeled cell of the LFO.
                    pos = widget.rect().center()
                with patch.object(ModuleOptionsDialog, "exec", self.configure_lfo), \
                     patch.object(QMessageBox, "question", return_value=QMessageBox.Yes) as confirm:
                    labels = self.context_event(widget, pos, action)
                    self.assertEqual(labels, ["Module Options…", "Remove Module…", "Copy Module"])
                if action == 0:
                    self.assertEqual(self.editor.selected_modules[2][1]["color"], "Red")
                else:
                    self.assertIn(self.doc.original_labels[2], confirm.call_args.args[2])
                    self.assertEqual([m for m, _ in self.editor.selected_modules], ["1", "2", "0"])
                view.undo.click()
                self.assertEqual(PatchEncoder().encode(self.editor._build_patch_dict()), original)

    def test_pads_empty_and_cancelled_context_menus(self):
        self.view.tabs.setCurrentWidget(self.view.pads)
        before = self.view.module.currentIndex()
        self.assertEqual(self.context_event(self.cell(0, 39), QPoint(5, 5)), ["Add Module…", "Paste Module"])
        self.assertTrue(self.context_event(self.cell(0, 0), QPoint(5, 5)))
        self.assertEqual(self.view.module.currentIndex(), before)
        self.assertFalse(self.doc.undo)

    def test_add_context_menus_exact_pad_and_rack_page(self):
        rack = self.open_rack()
        view = self.view
        original = PatchEncoder().encode(self.editor._build_patch_dict())
        selections = []

        def choose(dialog):
            dialog.search.setText("LFO")
            selections.append((dialog.page.currentData(), dialog.page.isEnabled(),
                               dialog.position, dialog.change.location))
            return 1

        with patch.object(AddModuleDialog, "exec", choose):
            top = next(y for y, page in rack.rails if page == 1)
            pos = rack.mapFromScene(QPointF(850, top + 120))
            self.assertFalse(rack.items(pos))
            self.assertEqual(self.context_event(rack.viewport(), pos, 0), ["Add Module…", "Paste Module"])
            self.assertEqual(selections[-1], (1, True, None, (1, 0)))
            self.assertEqual(rack.panels[4].page, 1)
            view.undo.click()
            view.tabs.setCurrentWidget(view.pads)
            cell = self.cell(0, 30)
            self.assertEqual(self.context_event(cell, cell.rect().center(), 0), ["Add Module…", "Paste Module"])
            self.assertEqual(selections[-1], (0, False, 30, (0, 30)))
            self.assertEqual(self.cell(0, 30).module_number, 4)
            view.undo.click()
            self.assertEqual(PatchEncoder().encode(self.editor._build_patch_dict()), original)

    def test_exact_pad_refuses_overlap_and_page_overflow(self):
        for pos in (11, 39):
            dialog = AddModuleDialog(self.view, 0, position=pos)
            dialog.search.setText("LFO")
            self.assertFalse(dialog.add.isEnabled())
            self.assertIsNone(dialog.change)
            self.assertIn("won't fit", dialog.preview.text())
            dialog.deleteLater()
        self.assertEqual(self.doc.add_module("81", 0, position=39).location, (0, 39))
        self.assertFalse(self.doc.undo)

    def test_device_signal_preserves_knob_order_for_copy(self):
        original = self.editor._default_module_config_base("12")
        original["options"]["rise_fall_time"] = "on"
        original["options_binary"]["rise_fall_time"] = 1
        original.update(position=[0], page=1, parameters={"rise_time": .53, "fall_time": .56})
        self.editor._update_stock_config("12", original)
        self.editor.selected_modules.append(("12", original))
        data = PatchBinary().parse_data(PatchEncoder().encode(self.editor._build_patch_dict()))
        received = []
        self.midi.patch_read.connect(received.append)
        self.midi.patch_read.emit(data)
        opened = PatchBuilderEditor(patch_dict=received[0])
        self.addCleanup(opened.close)
        view = opened.routing_editor
        mid, cfg = opened.selected_modules[-1]
        copy = view.doc.add_module(mid, 2, True, copied_config=cfg)
        self.arm()
        live = replace(self.live, features=zoib_live.COLOR | zoib_live.SAMPLE_CV)
        plan = view.doc.request(live, copy).keywords["modules"][0]
        self.assertEqual(dict(plan.knobs), {1: round(.53 * 65535), 2: round(.56 * 65535)})

    def test_cross_view_copy_is_independent_and_undoable(self):
        rack = self.open_rack()
        view = self.view
        self.editor.module_overrides["0"] = {"color": "Red", "parameters": {"frequency": .8}}
        before = PatchEncoder().encode(self.editor._build_patch_dict())
        pos = rack.mapFromScene(rack.panels[3].pos() + QPointF(50, 14))
        self.context_event(rack.viewport(), pos, 2)
        view.tabs.setCurrentWidget(view.pads)
        cell = self.cell(0, 25)
        self.context_event(cell, cell.rect().center(), 1)
        self.assertEqual(self.cell(0, 25).module_number, 4)
        self.assertEqual(self.doc.values[None, "4.1"], 12345)
        self.assertEqual(self.editor.selected_modules[4][1]["options"], self.editor.selected_modules[3][1]["options"])
        view._edit(None, "4.1", 23456)
        self.assertEqual(self.doc.values[None, "3.1"], 12345)
        view.undo.click()
        view.undo.click()
        self.assertEqual(PatchEncoder().encode(self.editor._build_patch_dict()), before)
        self.context_event(self.cell(0, 13), QPoint(5, 5), 2)
        view.tabs.setCurrentWidget(view.rack)
        top = next(y for y, page in rack.rails if page == 1)
        pos = rack.mapFromScene(QPointF(850, top + 120))
        self.context_event(rack.viewport(), pos, 1)
        self.assertEqual((rack.panels[4].page, rack.panels[4].start), (1, 0))
        self.assertEqual(self.editor.selected_modules[4][0], "5")
        view.undo.click()
        self.assertEqual(PatchEncoder().encode(self.editor._build_patch_dict()), before)

    def test_module_options_on_every_tab_and_undo(self):
        view = self.view
        rack = self.open_rack()
        original = PatchEncoder().encode(self.editor._build_patch_dict())
        for tab in range(view.tabs.count()):
            with self.subTest(view=view.tabs.tabText(tab)), \
                 patch.object(ModuleOptionsDialog, "exec", self.configure_lfo):
                view.tabs.setCurrentIndex(tab)
                view.module.setCurrentIndex(2)
                view.options.trigger()
                self.assertEqual(view.tabs.currentIndex(), tab)
                self.assertEqual(view.module.currentIndex(), 2)
                self.assertIn("2.2", self.doc.inputs)
                if view.tabs.currentWidget() is view.rack:
                    self.assertIn("2.2", rack.knobs)
                self.assertEqual(len(self.doc.undo), 1)
                self.assertTrue(view.review.isEnabled())
                self.assertTrue(any("waveform" in s and "sine" in s for s in self.doc.differences()))
                saved = PatchBinary().parse_data(PatchEncoder().encode(self.editor._build_patch_dict()))
                self.assertEqual(saved["modules"][2]["color"], "Red")
                self.assertEqual(saved["modules"][2]["options"]["swing_control"], "on")
                self.assertEqual(saved["modules"][3]["parameters_raw"][0], 12345)
                view.undo.click()
                self.assertNotIn("2.2", self.doc.inputs)
                self.assertFalse(self.doc.dirty)
                self.assertEqual(PatchEncoder().encode(self.editor._build_patch_dict()), original)
        view.redo.click()
        self.editor.routing_editor.tabs.setCurrentIndex(0)
        self.assertEqual(self.editor.selected_modules[2][1]["options"]["waveform"], "sine")
        self.editor.routing_editor.tabs.setCurrentWidget(self.editor.routing_editor.rack)
        self.assertIs(self.editor.routing_editor, view)
        self.doc.discard()
        self.assertEqual(PatchEncoder().encode(self.editor._build_patch_dict()), original)

    def test_options_no_change_cancel_and_jack_guards(self):
        self.assertIsNone(stage_options(self.editor, 2, {0: 0}))
        dialog = ModuleOptionsDialog(self.view, 2)
        dialog.choices[0].setCurrentIndex(1)
        dialog.reject()
        self.assertFalse(self.doc.dirty)
        self.assertEqual(self.editor.selected_modules[2][1]["options"]["waveform"], "square")
        self.view._edit("2.3", "2.0", 8123)
        with self.assertRaisesRegex(ValueError, "Disconnect"):
            stage_options(self.editor, 2, {3: 1})
        self.view.undo.click()
        self.view._submit(self.doc.change_star(2, "cv_control", checked=True), "edit")
        with self.assertRaisesRegex(ValueError, "Unstar"):
            stage_options(self.editor, 2, {3: 1})
        change = stage_options(self.editor, 2, {0: 1})
        self.view._submit(change, "edit")
        self.assertTrue(self.doc.dirty)
        self.assertFalse(self.view.live_check.isEnabled())
        self.assertEqual(self.doc.values, self.doc.baseline)
        differences = list(self.doc.differences())
        self.assertEqual(len(differences), 2)
        self.assertIn("Starred", differences[0])
        self.assertIn("waveform", differences[1])
        self.view.undo.click()
        self.assertEqual(list(self.doc.differences()), differences[:1])
        self.view.undo.click()
        self.assertFalse(self.doc.dirty)

    def classic_option_combo(self, editor, name):
        group = next(group for group in editor.details_scroll.widget().findChildren(QGroupBox)
                     if group.title() == "Module Options")
        grid = group.layout()
        for index in range(grid.count()):
            label = grid.itemAt(index).widget()
            if isinstance(label, QLabel) and label.text() == name:
                row, column, _, _ = grid.getItemPosition(index)
                return grid.itemAtPosition(row, column + 1).widget()
        self.fail(f"No Classic inline option named {name}")

    def test_classic_inline_color_preserves_rack_history_and_native_header(self):
        editor, view = self.editor, self.view
        editor.selected_modules[3][1].update(color="Blue", header_color_id=3)
        editor.connections.append(dict(source="2.3", destination="3.1", strength_raw=9175))
        self.doc.reset()
        encoder = PatchEncoder()

        def image():
            return encoder.encode(editor._build_patch_dict())

        original = image()
        rack = self.open_rack()
        knob = rack.mapFromScene(rack.knobs["3.1"].pos())
        self.drag(rack, knob, knob - QPoint(0, 15))
        self.assertEqual(self.doc.values[None, "3.1"], 18345)
        history = self.doc.undo.copy()
        self.assertEqual(len(history), 1)
        after_knob = image()
        before = deepcopy(view._classic_data())
        view.tabs.setCurrentWidget(view.classic)
        editor.selected_list.setCurrentRow(3)
        combo = self.classic_option_combo(editor, "color")
        self.assertEqual(combo.currentText(), "blue")
        combo.setCurrentText("blue")
        self.app.processEvents()
        self.assertEqual(view._classic_data(), before)
        self.assertEqual(self.doc.undo, history)

        combo.setCurrentText("green")
        self.app.processEvents()
        self.assertEqual(self.doc.undo[:-1], history)
        self.assertEqual(editor.selected_list.currentRow(), 3)
        self.assertEqual(self.classic_option_combo(editor, "color").currentText(), "green")
        self.assertTrue(any("Color" in line and "Green" in line for line in self.doc.differences()))
        after_color = image()
        parsed = PatchBinary().parse_data(after_color)
        self.assertEqual(parsed["modules"][3]["header_color_id"], 2)
        self.assertEqual(parsed["colors"][3], 2)
        self.assertEqual(parsed["connections"][0]["strength_raw"], 9175)
        self.assertEqual(parsed["modules"][3]["parameters_raw"][0], 18345)

        view.tabs.setCurrentWidget(view.rack)
        self.app.processEvents()
        for expected in (after_knob, original):
            view.undo.click()
            self.app.processEvents()
            self.assertEqual(image(), expected)
        self.assertFalse(self.doc.dirty)
        view.tabs.setCurrentWidget(view.classic)
        for expected in (after_knob, after_color):
            view.redo.click()
            self.app.processEvents()
            self.assertEqual(image(), expected)

    def test_classic_color_display_and_rejection_leave_missing_color_untouched(self):
        editor, view = self.editor, self.view
        config = editor.selected_modules[2][1]
        config.pop("color")
        self.doc.reset()
        view.tabs.setCurrentWidget(view.classic)
        editor.selected_list.setCurrentRow(2)
        combo = self.classic_option_combo(editor, "color")
        self.assertEqual(combo.currentText(), "blue")
        self.assertNotIn("color", config)
        with patch("zoia_lib.interface.routing_editor.stage_options", side_effect=ValueError("Rejected")):
            combo.setCurrentText("red")
        self.app.processEvents()
        self.assertEqual(combo.currentText(), "blue")
        self.assertNotIn("color", editor.selected_modules[2][1])
        self.assertFalse(self.doc.undo)

    def test_classic_inline_option_rejects_connected_and_starred_jack_changes(self):
        encoder = PatchEncoder()
        for connected, starred, reason in ((True, False, "Disconnect"), (False, True, "Unstar"),
                                            (True, True, "Unstar")):
            with self.subTest(connected=connected, starred=starred):
                data = deepcopy(self.data)
                if starred:
                    data["starred"] = [dict(module=2, block=0, midi_cc=10)]
                editor = PatchBuilderEditor(patch_dict=data)
                self.addCleanup(editor.close)
                view = editor.routing_editor
                view.tabs.setCurrentWidget(view.rack)
                view._edit(None, "3.1", 32456)
                if connected:
                    view._edit("2.3", "2.0", 8123)
                view.tabs.setCurrentWidget(view.classic)
                editor.selected_list.setCurrentRow(2)
                editor.module_overrides["5"] = {"options": {"waveform": "sine"}}
                before = deepcopy(view._classic_data())
                overrides = deepcopy(editor.module_overrides)
                history = view.doc.undo.copy()
                image = encoder.encode(editor._build_patch_dict(), param_order_mode="order")

                combo = self.classic_option_combo(editor, "input")
                self.assertEqual(combo.currentText(), "cv")
                combo.setCurrentIndex(combo.findText("tap"))
                self.app.processEvents()
                self.assertEqual(combo.currentText(), "cv")
                self.assertIn(reason, editor.statusBar().currentMessage())
                self.assertEqual(view._classic_data(), before)
                self.assertEqual(editor.module_overrides, overrides)
                self.assertEqual(view.doc.undo, history)
                self.assertEqual(encoder.encode(editor._build_patch_dict(), param_order_mode="order"), image)

    def test_classic_inline_option_commits_once_and_rolls_back_failed_recalculation(self):
        view = self.view
        view._edit("2.3", "2.0", 8123)
        view.tabs.setCurrentWidget(view.classic)
        self.editor.selected_list.setCurrentRow(2)
        before = deepcopy(view._classic_data())
        history = self.doc.undo.copy()
        combo = self.classic_option_combo(self.editor, "waveform")
        with patch.object(self.editor, "_update_stock_config", side_effect=KeyError("blocks")):
            combo.setCurrentIndex(combo.findText("sine"))
        self.assertEqual(combo.currentText(), "square")
        self.assertIn("Cannot resolve", self.editor.statusBar().currentMessage())
        self.assertEqual(view._classic_data(), before)
        self.assertEqual(self.doc.undo, history)

        combo.setCurrentIndex(combo.findText("sine"))
        self.app.processEvents()
        self.assertEqual(self.classic_option_combo(self.editor, "waveform").currentText(), "sine")
        self.assertEqual(self.doc.undo[:-1], history)
        self.assertEqual(len(self.doc.undo), len(history) + 1)
        self.assertEqual(self.editor.connections, before[1])
        self.assertIn("waveform", next(self.doc.differences()))
        view.undo.click()
        self.assertEqual(view._classic_data(), before)

    def test_classic_stock_reset_validates_before_forgetting_override(self):
        editor, view = self.editor, self.view
        view._submit(stage_options(editor, 2, {1: 1}), "edit")
        view._edit("2.3", "2.2", 8123)
        view.tabs.setCurrentWidget(view.classic)
        editor.selected_list.setCurrentRow(2)
        star = editor.param_controls["2_swing_amount"]["star_checkbox"]
        star.click()
        view._sync_classic()
        editor.module_overrides["5"] = {"options": {"swing_control": "on"}}

        def reset():
            root = editor.details_scroll.widget()
            next(button for button in root.findChildren(QPushButton)
                 if button.text() == "Reset to Module Defaults").click()

        before = deepcopy(view._classic_data())
        history = self.doc.undo.copy()
        with patch.object(editor, "_save_module_overrides") as save:
            reset()
            self.assertIn("Unstar", editor.statusBar().currentMessage())
            self.assertEqual(view._classic_data(), before)
            self.assertEqual(self.doc.undo, history)
            save.assert_not_called()

            editor.param_controls["2_swing_amount"]["star_checkbox"].click()
            reset()
            self.assertIn("Disconnect", editor.statusBar().currentMessage())
            self.assertIn("5", editor.module_overrides)
            save.assert_not_called()

            view._sync_classic()
            view._edit("2.3", "2.2", None)
            reset()
            self.assertEqual(self.classic_option_combo(editor, "swing_control").currentText(), "off")
            self.assertNotIn("5", editor.module_overrides)
            save.assert_called_once()
            view.undo.click()
            self.assertEqual(self.classic_option_combo(editor, "swing_control").currentText(), "on")
            self.assertNotIn("5", editor.module_overrides)

    def test_live_options_send_once_and_commit_readback(self):
        self.arm()
        self.view.live = replace(self.live, features=zoib_live.COLOR)
        self.view.module.setCurrentIndex(2)
        self.editor.patch_dict["zoib_option_counts"] = {5: [6, 2, 2, 3, 2, 2]}
        updated = replace(self.view.live, state=(4, 124, 568))
        data = deepcopy(self.data)
        data["zoib_state"] = updated.state
        config = data["modules"][2]
        config.update(color="Red")
        config["options"].update(waveform="sine", swing_control="on")
        config["options_binary"].update(waveform=1, swing_control=1)
        config["blocks"] = PatchBinary()._calc_blocks(config)
        config["parameters"].update(swing_amount=.5)
        with patch.object(ModuleOptionsDialog, "exec", self.configure_lfo), \
             patch.object(zoib_live, "configure_module", return_value=zoib_live.ModuleResult(updated, data)) as edit:
            self.view.options.trigger()
            self.assertTrue(self.view.busy)
            self.assertNotIn("2.2", self.doc.inputs)
            self.wait_transfer()
            edit.assert_called_once()
            self.assertEqual(edit.call_args.kwargs["options"], ((0, 0, 1), (1, 0, 1)))
            self.assertEqual(edit.call_args.kwargs["color"], 3)
            self.assertEqual(edit.call_args.kwargs["location"], (0, 12))
            self.assertIn("2.2", self.doc.inputs)
            self.assertEqual(self.view.module.currentIndex(), 2)
            self.assertFalse(self.doc.dirty)
            self.assertFalse(self.doc.undo)
            self.assertIs(self.view.live, updated)
            edit.side_effect = RuntimeError("revision changed")
            change = stage_options(self.editor, 2, {0: 0}, live=updated)
            self.view._submit(change, "edit")
            self.wait_transfer()
            self.assertIsNone(self.view.live)
            self.assertEqual(self.editor.selected_modules[2][1]["options"]["waveform"], "sine")

    def test_sequencer_options_use_pedal_order_and_resize_saved_state(self):
        self.view._submit(self.doc.add_module("4", 2), "edit")
        config = self.editor.selected_modules[4][1]
        config.update(self.editor._build_patch_dict()["modules"][4])
        change = stage_options(self.editor, 4, {0: 16, 1: 2, 5: 1})
        self.assertEqual(change.options, ((0, 0, 16), (2, 0, 2), (1, 0, 1)))
        self.view._submit(change, "edit")
        saved = PatchBinary().parse_data(PatchEncoder().encode(self.editor._build_patch_dict()))
        self.assertEqual(saved["modules"][4]["size_of_saveable_data"], 584)
        with self.assertRaisesRegex(ValueError, "255"):
            stage_options(self.editor, 4, {0: 31, 5: 7})

    def test_classic_inline_sequencer_options_reject_oversized_saved_state(self):
        editor, view = self.editor, self.view
        view._submit(self.doc.add_module("4", 2), "edit")
        editor.selected_modules[4][1].update(editor._build_patch_dict()["modules"][4])
        view.tabs.setCurrentWidget(view.classic)
        editor.selected_list.setCurrentRow(4)
        self.classic_option_combo(editor, "number_of_pages").setCurrentText("8")
        self.classic_option_combo(editor, "number_of_steps").setCurrentText("31")
        before = deepcopy(editor.selected_modules[4][1])
        history = self.doc.undo.copy()
        self.assertEqual(before["size_of_saveable_data"], 1004)
        self.assertEqual(history[-2].options, ((1, 0, 7),))

        steps = self.classic_option_combo(editor, "number_of_steps")
        steps.setCurrentText("32")
        self.assertEqual(steps.currentText(), "31")
        self.assertIn("255 sequencer steps", editor.statusBar().currentMessage())
        self.assertEqual(editor.selected_modules[4][1], before)
        self.assertEqual(self.doc.undo, history)

    def test_live_module_readback_uses_native_order_and_defaults(self):
        self.arm()
        view = self.view
        after = deepcopy(self.data)
        inserted = deepcopy(after["modules"][2])
        inserted.update(page=2, position=[0], name="Device LFO", number=0)
        after["modules"].insert(0, inserted)
        for i, module in enumerate(after["modules"]):
            module["number"] = i
        after.update(zoib_state=(4, 124, 568))
        new_live = replace(self.live, state=after["zoib_state"])
        with patch.object(AddModuleDialog, "exec", self.pick_lfo), \
             patch.object(zoib_live, "edit_module", return_value=zoib_live.ModuleResult(new_live, after)) as edit:
            view.add_module.trigger()
            self.assertEqual(len(self.editor.selected_modules), 4)
            self.wait_transfer()
            self.assertTrue(edit.call_args.kwargs["insert"])
            self.assertEqual(edit.call_args.kwargs["location"], (2, 0))
            self.assertEqual(view.module.currentText(), "P3  #0  Device LFO")
            self.assertEqual(self.editor.device_state, new_live.state)
            self.assertEqual(self.doc.values[None, "4.1"], 12345)
            self.assertFalse(self.doc.dirty)
            self.assertFalse(self.doc.undo)
            self.assertTrue(view.live_check.isChecked())
            edit.side_effect = RuntimeError("revision changed")
            with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
                view.remove_module.trigger()
                self.wait_transfer()
            self.assertFalse(edit.call_args.kwargs["insert"])
            self.assertEqual(len(self.editor.selected_modules), 5)
            self.assertFalse(view.live_check.isChecked())

    def cell(self, page, pos):
        return next(c for c in self.view.pads.container.findChildren(PageLayoutCell)
                    if (c._page_index, c._position) == (page, pos))

    def test_page_views_and_cancelled_export_preserve_working_positions(self):
        editor, view = self.editor, self.view

        def switch_views():
            with patch.object(editor, "_build_patch_dict", wraps=editor._build_patch_dict) as build:
                for view_tab in (view.rack, view.classic, view.simple, view.routing, view.pads):
                    view.tabs.setCurrentWidget(view_tab)
                    self.app.processEvents()
            build.assert_not_called()

        def refresh_layout():
            with patch.object(editor, "_build_patch_dict", wraps=editor._build_patch_dict) as build:
                editor._refresh_page_layout_view()
                editor._refresh_page_layout_view()
            build.assert_not_called()

        def cancel_export():
            mid = editor.selected_modules[2][0]
            with patch.dict(editor.module_index[mid], cpu=101), \
                 patch.object(QMessageBox, "warning", return_value=QMessageBox.Cancel) as warning:
                editor.export_btn.click()
            warning.assert_called_once()
            self.assertEqual(warning.call_args.args[1], "High CPU Usage")

        for operation in (switch_views, refresh_layout, cancel_export):
            for placement in ({}, {"position": []}, {"position": 0}, {"position": [0]}):
                with self.subTest(operation=operation.__name__, placement=placement):
                    view.tabs.setCurrentWidget(view.classic)
                    editor.toggle_page_layout_view()
                    config = editor.selected_modules[2][1]
                    original = config.pop("position")
                    config.update(placement)
                    before = deepcopy(editor.selected_modules)
                    try:
                        operation()
                        self.assertEqual(editor.selected_modules, before)
                    finally:
                        config["position"] = original
                        if editor.page_layout_window:
                            editor.page_layout_window.close()
                        self.app.processEvents()

    def test_load_and_export_place_missing_modules_without_moving_native_positions(self):
        data = deepcopy(self.data)
        data["modules"][2].pop("position")
        data["modules"][2]["page"] = 1
        data["modules"][3]["position"] = 0
        editor = PatchBuilderEditor(patch_dict=data)
        self.addCleanup(editor.close)
        lfo, filter_config = [entry[1] for entry in editor.selected_modules[2:]]
        self.assertEqual(filter_config["position"], [0])
        self.assertEqual(lfo["page"], 1)
        self.assertEqual(lfo["position"], [len(filter_config["blocks"])])

        # Even incomplete working configs can be serialized without updating them.
        lfo["position"] = []
        filter_config["position"] = 0
        before = deepcopy(editor.selected_modules)
        encoder = PatchEncoder()
        first = encoder.encode(editor._build_patch_dict(), param_order_mode="order")
        self.assertEqual(encoder.encode(editor._build_patch_dict(), param_order_mode="order"), first)
        self.assertEqual(editor.selected_modules, before)
        decoded = PatchBinary().parse_data(first)
        self.assertEqual(min(decoded["modules"][2]["position"]), len(filter_config["blocks"]))
        self.assertEqual(min(decoded["modules"][3]["position"]), 0)

    def test_page_controls_preserve_rack_history(self):
        editor, view = self.editor, self.view
        encoder = PatchEncoder()

        def image():
            return encoder.encode(editor._build_patch_dict())

        original = image()
        rack = self.open_rack()
        knob = rack.mapFromScene(rack.knobs["3.1"].pos())
        self.drag(rack, knob, knob - QPoint(0, 15))
        self.assertEqual(self.doc.values[None, "3.1"], 18345)
        history = self.doc.undo.copy()
        self.assertEqual(len(history), 1)
        after_knob = image()
        modules = deepcopy(editor.selected_modules)
        for floating in (False, True):
            with self.subTest(floating=floating):
                view.tabs.setCurrentWidget(view.classic if floating else view.pads)
                if floating:
                    editor.toggle_page_layout_view()
                    grid = editor.page_layout_window.centralWidget()
                else:
                    grid = view.pads
                self.app.processEvents()
                edit = grid.container.findChild(QLineEdit, "page_name_1")
                edit.selectAll()
                QTest.keyClicks(edit, "Voices")
                QTest.keyClick(edit, Qt.Key_Return)
                self.app.processEvents()
                after_rename = image()
                self.assertEqual(PatchBinary().parse_data(after_rename)["pages"][1], "Voices")
                self.assertEqual(self.doc.undo[:-1], history)
                grid.add_page.click()
                self.app.processEvents()
                after_add = image()
                self.assertEqual(PatchBinary().parse_data(after_add)["pages"][2], "Page 3")
                self.assertEqual(self.doc.undo[:-2], history)
                grid.remove_page.click()
                self.app.processEvents()
                self.assertEqual(image(), after_rename)
                self.assertEqual(self.doc.undo[:-3], history)
                self.assertEqual(editor.selected_modules, modules)
                self.assertFalse(grid.remove_page.isEnabled())
                view.tabs.setCurrentWidget(view.rack)
                self.app.processEvents()
                for expected in (after_add, after_rename, after_knob, original):
                    view.undo.click()
                    self.app.processEvents()
                    self.assertEqual(image(), expected)
                self.assertFalse(self.doc.dirty)
                for expected in (after_knob, after_rename, after_add, after_rename):
                    view.redo.click()
                    self.app.processEvents()
                    self.assertEqual(image(), expected)
                for _ in range(3):
                    view.undo.click()
                self.assertEqual(self.doc.undo, history)

    def test_page_review_and_discard_restore_sparse_names_and_knob(self):
        editor, view = self.editor, self.view
        view.tabs.setCurrentWidget(view.pads)
        original = PatchEncoder().encode(editor._build_patch_dict())
        edit = view.pads.container.findChild(QLineEdit, "page_name_1")
        edit.editingFinished.emit()
        self.assertFalse(self.doc.undo)
        edit.setText("Voices")
        edit.editingFinished.emit()
        self.assertTrue(view.review.isEnabled())
        self.assertFalse(view.live_check.isEnabled())
        self.assertEqual(list(self.doc.differences()), ["Page 2 · unnamed → Voices"])
        view.pads.add_page.click()
        view._edit(None, "3.1", 23456)
        self.assertEqual(len(self.doc.undo), 3)

        def discard():
            dialog = self.app.activeModalWidget()
            next(button for button in dialog.buttons() if "Discard" in button.text()).click()

        with patch.object(QMessageBox, "question", return_value=QMessageBox.Discard):
            QTimer.singleShot(0, discard)
            view.review.click()
        self.app.processEvents()
        self.assertFalse(self.doc.dirty)
        self.assertFalse(self.doc.undo)
        self.assertTrue(view.live_check.isEnabled())
        self.assertEqual(self.doc.values[None, "3.1"], 12345)
        self.assertEqual(len(self.doc.pages), 2)
        self.assertEqual(PatchEncoder().encode(editor._build_patch_dict()), original)

    def test_blank_added_page_survives_sparse_export_and_undo(self):
        data = deepcopy(self.data)
        data.update(page_name_count=0, pages=["", ""])
        editor = PatchBuilderEditor(patch_dict=data)
        self.addCleanup(editor.close)
        view = editor.routing_editor
        view.tabs.setCurrentWidget(view.pads)
        encoder = PatchEncoder()
        original = encoder.encode(editor._build_patch_dict())
        view.pads.add_page.click()
        edit = view.pads.container.findChild(QLineEdit, "page_name_2")
        edit.clear()
        edit.editingFinished.emit()
        saved = encoder.encode(editor._build_patch_dict())
        parsed = PatchBinary().parse_data(saved)
        self.assertEqual(parsed["pages"], ["", "", ""])
        self.assertEqual(parsed["page_name_count"], 3)
        view.pads.remove_page.click()
        self.assertEqual(encoder.encode(editor._build_patch_dict()), original)
        self.assertFalse(view.doc.dirty)
        view.undo.click()
        self.assertEqual(encoder.encode(editor._build_patch_dict()), saved)
        view.undo.click()
        view.undo.click()
        self.assertEqual(encoder.encode(editor._build_patch_dict()), original)

    def test_pads_and_classic_share_page_layout(self):
        ed, view = self.editor, self.view
        view.tabs.setCurrentIndex(0)
        ed.toggle_page_layout_view()
        popout = ed.page_layout_window.centralWidget()
        def layout(grid):
            return [(c._page_index, c._position, c.module_number, c.text(), c.styleSheet())
                    for c in grid.container.findChildren(PageLayoutCell)]
        reference = layout(popout)
        self.assertEqual(len(reference), 80)
        view.tabs.setCurrentWidget(view.pads)
        self.assertEqual(layout(view.pads), reference)
        self.assertFalse(view.pads.remove_page.isEnabled())
        view.pads.add_page.click()
        self.assertEqual(len(layout(view.pads)), 120)
        self.assertTrue(view.pads.remove_page.isEnabled())
        name = view.pads.container.findChild(QLineEdit, "page_name_2")
        name.setText("Control")
        name.editingFinished.emit()
        ed._on_page_layout_drop(2, 13, 2, 6)
        self.assertEqual(self.cell(2, 5).module_number, 2)
        self.assertEqual(self.doc.points["2.3"].address, (2, 5, 3))
        self.assertFalse(view.pads.remove_page.isEnabled())
        data = PatchBinary().parse_data(PatchEncoder().encode(ed._build_patch_dict()))
        self.assertEqual(data["pages"][2], "Control")
        self.assertEqual(data["modules"][2]["page"], 2)
        view.undo.click()
        self.assertEqual(self.cell(0, 12).module_number, 2)
        view.pads.remove_page.click()
        self.assertEqual(len(layout(view.pads)), 80)
        self.assertEqual(len(ed._build_patch_dict()["pages"]), 2)

    def test_pads_reject_overlaps_and_out_of_bounds(self):
        self.view.tabs.setCurrentWidget(self.view.pads)
        for page, pos in [(1, 20), (0, 39), (2, 0), (0, -1)]:
            self.editor._on_page_layout_drop(2, 12, page, pos)
        self.assertEqual(self.doc.points["2.3"].address, (0, 12, 3))
        self.assertFalse(self.doc.undo)

    def test_live_pads_offer_one_virtual_page(self):
        self.arm()
        view = self.view
        view.tabs.setCurrentWidget(view.pads)
        self.assertIsNone(self.cell(2, 39).module_number)
        QTest.mouseClick(self.cell(2, 1), Qt.LeftButton)
        self.assertLess(view.current_page, 2)
        self.assertEqual(self.editor._build_patch_dict()["pages_count"], 2)
        data = deepcopy(self.data)
        data["modules"][2].update(page=2, position=[5])
        updated = replace(self.live, state=(4, 124, 568))
        data["zoib_state"] = updated.state
        with patch.object(zoib_live, "move_module", return_value=zoib_live.ModuleResult(updated, data)) as move:
            self.editor._on_page_layout_drop(2, 13, 3, 6)
            move.assert_not_called()
            self.editor._on_page_layout_drop(2, 13, 2, 6)
            self.assertEqual(len(view.doc.pages), 2)
            self.wait_transfer()
        self.assertEqual(move.call_args.kwargs["destination"], (2, 5))
        self.assertEqual(self.cell(2, 5).module_number, 2)
        self.assertIsNone(self.cell(3, 0).module_number)
        self.assertEqual(len(view.doc.pages), 3)
        view.stop_live()
        self.assertEqual(len(view.pads.container.findChildren(PageLayoutCell)), 120)

    def test_live_pad_move_waits_for_ack(self):
        self.arm()
        self.view.tabs.setCurrentWidget(self.view.pads)
        self.assertFalse(self.view.pads.add_page.isEnabled())
        self.assertTrue(self.view.pads.container.findChild(QLineEdit, "page_name_0").isReadOnly())
        data = deepcopy(self.data)
        data["modules"][2].update(page=1, position=[5])
        updated = replace(self.live, state=(4, 124, 568))
        data["zoib_state"] = updated.state
        with patch.object(zoib_live, "move_module", return_value=zoib_live.ModuleResult(updated, data)) as move:
            self.editor._on_page_layout_drop(2, 13, 1, 6)
            self.assertEqual(self.cell(0, 12).module_number, 2)
            self.wait_transfer()
        self.assertEqual(move.call_args.kwargs["destination"], (1, 5))
        self.assertEqual(self.cell(1, 5).module_number, 2)
        self.assertEqual(self.view.module.currentIndex(), 2)
        self.assertIs(self.view.live, updated)

    def test_views_share_routes_and_export_exact_values(self):
        view = self.view
        self.assertEqual(self.doc.values[None, "3.1"], 12345)
        view.tabs.setCurrentWidget(view.pads)
        QTest.mouseClick(self.cell(0, 13), Qt.LeftButton)
        self.assertEqual(view.source, "2.3")
        QTest.mouseClick(self.cell(1, 21), Qt.LeftButton)
        view.strength.spin.setValue(-8.25)
        view.connect_button.click()
        self.assertFalse(view.live_check.isEnabled())
        view.tabs.setCurrentWidget(view.routing)
        view.routing.setCurrentIndex(0)
        index = view.table.currentIndex()
        self.assertEqual(index.data(), "-8.25 dB")
        view.table.clicked.emit(index)
        self.assertEqual(len(self.editor.connections), 1)
        view.tabs.setCurrentWidget(view.routing)
        view.routing.setCurrentIndex(1)
        self.assertEqual(view.tracker.topLevelItemCount(), 1)
        self.assertEqual(view.tracker.topLevelItem(0).text(3), "-8.25 dB")
        view.tabs.setCurrentWidget(view.rack)
        self.assertEqual(view.target, "3.1")
        view.knob.slider.setValue(32456)
        self.editor.routing_editor.tabs.setCurrentIndex(0)
        self.editor.routing_editor.tabs.setCurrentWidget(self.editor.routing_editor.rack)
        self.assertIs(self.editor.routing_editor, view)
        saved = PatchBinary().parse_data(PatchEncoder().encode(self.editor._build_patch_dict()))
        self.assertEqual(saved["connections"][0]["strength_raw"], 9175)
        self.assertEqual(saved["modules"][3]["parameters_raw"][0], 32456)
        self.assertEqual(self.data["modules"][3]["parameters_raw"][0], 12345)
        self.assertEqual(self.data["connections"], [])
        view.undo.click()
        view.undo.click()
        self.assertEqual(self.doc.values, self.doc.baseline)
        self.assertTrue(view.live_check.isEnabled())
        view.redo.click()
        self.assertEqual(self.editor.connections[0]["strength_raw"], 9175)

    def classic_editor_with_ccs(self, frequency_cc, resonance_cc, lfo_cc=30):
        data = deepcopy(self.data)
        data["starred"] = [
            dict(module=2, block=0, midi_cc=lfo_cc),
            dict(module=3, block=1, midi_cc=frequency_cc),
            dict(module=3, block=2, midi_cc=resonance_cc),
        ]
        editor = PatchBuilderEditor(patch_dict=data)
        self.addCleanup(editor.close)
        editor.routing_editor.tabs.setCurrentWidget(editor.routing_editor.classic)
        editor.selected_list.setCurrentRow(3)
        return editor

    def encoded_ccs(self, editor):
        image = PatchEncoder().encode(editor._build_patch_dict(), param_order_mode="order")
        return {(star["module"], star["block"]): star["midi_cc"]
                for star in PatchBinary().parse_data(image)["starred"]}

    def test_classic_star_and_cc_preserve_rack_history(self):
        editor, view = self.editor, self.view
        encoder = PatchEncoder()

        def image():
            return encoder.encode(editor._build_patch_dict(), param_order_mode="order")

        original = image()
        rack = self.open_rack()
        knob = rack.mapFromScene(rack.knobs["3.1"].pos())
        self.drag(rack, knob, knob - QPoint(0, 15))
        self.assertEqual(self.doc.values[None, "3.1"], 18345)
        history = self.doc.undo.copy()
        self.assertEqual(len(history), 1)
        after_knob = image()
        view.tabs.setCurrentWidget(view.classic)
        editor.selected_list.setCurrentRow(3)
        controls = editor.param_controls["3_frequency"]
        star, cc = controls["star_checkbox"], controls["cc_spinbox"]
        star.click()
        self.app.processEvents()
        self.assertTrue(cc.isEnabled())
        self.assertEqual(cc.value(), 0)
        after_star = image()
        with self.subTest(action="star"):
            self.assertEqual(self.doc.undo[:-1], history)

        cc.lineEdit().selectAll()
        QTest.keyClicks(cc.lineEdit(), "73")
        QTest.keyClick(cc.lineEdit(), Qt.Key_Return)
        self.app.processEvents()
        after_cc = image()
        self.assertEqual(self.encoded_ccs(editor), {(3, 1): 73})
        view.tabs.setCurrentWidget(view.rack)
        self.app.processEvents()
        self.assertEqual(self.doc.undo[:-2], history)
        self.assertTrue(any("CC 73" in line for line in self.doc.differences()))
        view.tabs.setCurrentWidget(view.classic)
        for expected, checked, value in ((after_star, True, 0), (after_knob, False, -1)):
            view.undo.click()
            self.app.processEvents()
            self.assertEqual(image(), expected)
            controls = editor.param_controls["3_frequency"]
            self.assertEqual(controls["star_checkbox"].isChecked(), checked)
            self.assertEqual(controls["cc_spinbox"].isEnabled(), checked)
            self.assertEqual(controls["cc_spinbox"].value(), value)
        view.undo.click()
        self.assertEqual(image(), original)
        self.assertFalse(self.doc.dirty)
        self.assertTrue(view.live_check.isEnabled())
        for expected in (after_knob, after_star, after_cc):
            view.redo.click()
            self.app.processEvents()
            self.assertEqual(image(), expected)

    def test_classic_star_only_review_discard_and_live_guard(self):
        editor, view = self.editor, self.view
        view.tabs.setCurrentWidget(view.classic)
        editor.selected_list.setCurrentRow(3)
        original = deepcopy(editor.selected_modules)
        controls = editor.param_controls["3_frequency"]
        controls["star_checkbox"].click()
        self.assertTrue(view.review.isEnabled())
        self.assertFalse(view.live_check.isEnabled())
        controls["cc_spinbox"].setValue(-1)
        self.assertTrue(self.doc.dirty)
        self.assertEqual(self.encoded_ccs(editor), {(3, 1): "None"})
        self.doc.discard()
        view._modules_changed()
        self.assertEqual(editor.selected_modules, original)
        self.assertFalse(self.doc.undo)
        self.assertFalse(view.review.isEnabled())
        self.assertTrue(view.live_check.isEnabled())

    def test_classic_cc_only_history_and_imported_order(self):
        image, expected = self.interleaved_star_patch()
        editor = PatchBuilderEditor(patch_dict=PatchBinary().parse_data(image))
        self.addCleanup(editor.close)
        view = editor.routing_editor
        editor.selected_list.setCurrentRow(4)
        controls = editor.param_controls["4_sustain"]
        cc = controls["cc_spinbox"]
        star = controls["star_checkbox"]

        def exported():
            return PatchEncoder().encode(editor._build_patch_dict(), param_order_mode="order")

        cc.setValue(21)
        self.assertEqual(cc.value(), 7)
        self.assertFalse(view.doc.undo)
        self.assertEqual(exported(), image)
        cc.setValue(127)
        self.app.processEvents()
        self.assertTrue(view.review.isEnabled())
        changes = list(view.doc.differences())
        self.assertEqual(len(changes), 1)
        self.assertIn("CC 7 → CC 127", changes[0])
        self.assertEqual(PatchBinary().parse_data(exported())["starred"],
                         [dict(expected[0], midi_cc=127)] + expected[1:])
        view.undo.click()
        self.assertEqual(cc.value(), 7)
        self.assertEqual(exported(), image)
        self.assertFalse(view.doc.dirty)
        star.click()
        star.click()
        cc.setValue(7)
        self.assertEqual(PatchBinary().parse_data(exported())["starred"], expected[1:] + expected[:1])
        self.assertEqual(list(view.doc.differences()), ["Changed starred parameter order"])
        self.assertFalse(view.doc.redo)
        for _ in range(3):
            view.undo.click()
        self.assertEqual(exported(), image)
        self.assertFalse(view.doc.dirty)

    def test_classic_cc_change_and_unstar_leave_other_assignments_alone(self):
        editor = self.classic_editor_with_ccs(10, 20)
        frequency = editor.param_controls["3_frequency"]["cc_spinbox"]
        resonance = editor.param_controls["3_resonance"]["cc_spinbox"]
        star = editor.param_controls["3_resonance"]["star_checkbox"]
        config = editor.selected_modules[3][1]
        self.assertEqual((frequency.value(), resonance.value()), (10, 20))

        resonance.stepUp()
        self.assertEqual((frequency.value(), resonance.value()), (10, 21))
        self.assertEqual(config["starred_cc"], {"frequency": 10, "resonance": 21})
        self.assertEqual(self.encoded_ccs(editor), {(2, 0): 30, (3, 1): 10, (3, 2): 21})
        resonance.setValue(30)
        self.assertEqual(resonance.value(), 21)

        resonance.setValue(-1)
        self.assertTrue(star.isChecked())
        self.assertEqual((frequency.value(), resonance.value()), (10, -1))
        self.assertEqual(config["starred_cc"], {"frequency": 10})
        self.assertEqual(self.encoded_ccs(editor), {(2, 0): 30, (3, 1): 10, (3, 2): "None"})
        resonance.lineEdit().selectAll()
        QTest.keyClicks(resonance.lineEdit(), "127")
        self.assertEqual(config["starred_cc"], {"frequency": 10})
        QTest.keyClick(resonance.lineEdit(), Qt.Key_Return)
        self.assertEqual(self.encoded_ccs(editor), {(2, 0): 30, (3, 1): 10, (3, 2): 127})

        star.click()
        self.assertFalse(resonance.isEnabled())
        self.assertEqual((frequency.value(), resonance.value()), (10, -1))
        self.assertEqual(config["starred_cc"], {"frequency": 10})
        self.assertEqual(self.encoded_ccs(editor), {(2, 0): 30, (3, 1): 10})
        star.click()
        self.assertEqual((frequency.value(), resonance.value()), (10, 0))
        self.assertEqual(self.encoded_ccs(editor), {(2, 0): 30, (3, 1): 10, (3, 2): 0})

    def test_classic_cc_rejects_new_conflicts_and_preserves_imported_duplicates(self):
        editor = self.classic_editor_with_ccs(10, 20, lfo_cc=10)
        resonance = editor.param_controls["3_resonance"]["cc_spinbox"]
        self.assertEqual(self.encoded_ccs(editor), {(2, 0): 10, (3, 1): 10, (3, 2): 20})
        resonance.setValue(10)
        self.assertEqual(resonance.value(), 20)
        resonance.setValue(21)
        self.assertEqual(self.encoded_ccs(editor), {(2, 0): 10, (3, 1): 10, (3, 2): 21})

    def test_classic_star_stays_unassigned_when_all_ccs_are_taken(self):
        editor = self.classic_editor_with_ccs(10, 20)
        controls = editor.param_controls["3_resonance"]
        controls["star_checkbox"].click()
        with patch.object(editor.routing_editor.doc, "_all_starred_cc_values", return_value=set(range(128))):
            controls["star_checkbox"].click()
        self.assertTrue(controls["star_checkbox"].isChecked())
        self.assertEqual(controls["cc_spinbox"].value(), -1)
        self.assertEqual(self.encoded_ccs(editor), {(2, 0): 30, (3, 1): 10, (3, 2): "None"})

    def interleaved_star_patch(self):
        editor = self.editor
        mid = next(k for k, module in editor.module_index.items() if module["name"] == "ADSR")
        config = editor._default_module_config_base(mid)
        config.update(page=0, position=[22])
        editor.selected_modules.append((mid, config))
        patch = editor._build_patch_dict()
        patch["starred"] = [
            dict(module=4, block=config["blocks"]["sustain"]["position"], midi_cc=7),
            dict(module=3, block=2, midi_cc=21),
            dict(module=4, block=config["blocks"]["attack"]["position"], midi_cc="None"),
            dict(module=2, block=99, midi_cc=31),
            dict(module=4, block=config["blocks"]["decay"]["position"], midi_cc=12),
        ]
        patch["meta"]["n_starred"] = len(patch["starred"])
        return PatchEncoder().encode(patch, param_order_mode="order"), patch["starred"]

    def test_interleaved_star_exports_match_across_hash_seeds(self):
        image, expected = self.interleaved_star_patch()
        script = """
import sys
from PySide6.QtWidgets import QApplication
from zoia_lib.backend.patch_binary import PatchBinary
from zoia_lib.backend.patch_encode import PatchEncoder
from zoia_lib.interface.ZOIALibrarian_editor import PatchBuilderEditor

app = QApplication(["test", "-platform", "offscreen"])
editor = PatchBuilderEditor(patch_dict=PatchBinary().parse_data(sys.stdin.buffer.read()))
encoder = PatchEncoder()
sys.stdout.buffer.write(encoder.encode(editor._build_patch_dict(), param_order_mode="order"))
editor.routing_editor.tabs.setCurrentWidget(editor.routing_editor.classic)
editor.selected_list.setCurrentRow(4)
star = editor.param_controls["4_sustain"]["star_checkbox"]
star.click()
star.click()
sys.stdout.buffer.write(encoder.encode(editor._build_patch_dict(), param_order_mode="order"))
"""
        exports = [
            subprocess.run(
                [sys.executable, "-c", script], input=image, capture_output=True, check=True,
                env=dict(os.environ, PYTHONHASHSEED=str(seed)), timeout=30,
            ).stdout
            for seed in (1, 2, 3, 4)
        ]
        for seed, exported in enumerate(exports, start=1):
            with self.subTest(seed=seed):
                original = PatchBinary().parse_data(exported[:len(image)])
                edited = PatchBinary().parse_data(exported[len(image):])
                self.assertEqual(original["starred"], expected)
                self.assertEqual(edited["starred"], expected[1:] + [dict(expected[0], midi_cc=0)])
                self.assertEqual(exported, exports[0])

    def test_star_order_survives_reorder_remove_undo_and_restar(self):
        image, original = self.interleaved_star_patch()
        editor = PatchBuilderEditor(patch_dict=PatchBinary().parse_data(image))
        self.addCleanup(editor.close)
        view = editor.routing_editor
        view.tabs.setCurrentWidget(view.classic)

        def exported_stars():
            data = PatchEncoder().encode(editor._build_patch_dict(), param_order_mode="order")
            return PatchBinary().parse_data(data)["starred"]

        model = editor.selected_list.model()
        self.assertTrue(model.moveRow(editor.selected_list.rootIndex(), 4,
                                      editor.selected_list.rootIndex(), 2))
        self.app.processEvents()
        remap = {4: 2, 3: 4, 2: 3}
        reordered = [dict(star, module=remap[star["module"]]) for star in original]
        self.assertEqual(exported_stars(), reordered)

        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            view._remove_module_at(2)
        self.assertEqual(exported_stars(), [dict(reordered[1], module=3), dict(reordered[3], module=2)])
        view.undo.click()
        self.assertEqual(exported_stars(), reordered)
        view.redo.click()
        view.undo.click()
        self.assertEqual(exported_stars(), reordered)

        editor.selected_list.setCurrentRow(2)
        star = editor.param_controls["2_sustain"]["star_checkbox"]
        star.click()
        self.assertEqual(exported_stars(), reordered[1:])
        star.click()
        self.assertEqual(exported_stars(), reordered[1:] + [dict(reordered[0], midi_cc=0)])

    def test_supermodule_stars_append_in_saved_order(self):
        image, original = self.interleaved_star_patch()
        editor = PatchBuilderEditor(patch_dict=PatchBinary().parse_data(image))
        self.addCleanup(editor.close)
        view = editor.routing_editor
        editor.supermodules = [{"modules": [
            {"mod_id": mid, "config": deepcopy(config)} for mid, config in editor.selected_modules[3:]
        ]}]
        view._submit(view.doc.add_module("super:0", 1), "edit")
        encoded = PatchEncoder().encode(editor._build_patch_dict(), param_order_mode="order")
        stars = PatchBinary().parse_data(encoded)["starred"]
        self.assertEqual(stars[:len(original)], original)
        self.assertEqual([(star["module"], star["block"]) for star in stars[len(original):]],
                         [(star["module"] + 2, star["block"]) for star in original if star["module"] != 2])

    def test_supermodule_cc_reserves_all_exported_records(self):
        image, stars = self.interleaved_star_patch()
        encoder, parser = PatchEncoder(), PatchBinary()
        unresolved = [*stars[:3], dict(stars[3], midi_cc=0), stars[4]]
        repeated = [dict(stars[0], midi_cc=0), stars[1], stars[2], stars[0], stars[4]]
        incoming = [dict(stars[1], midi_cc=0), dict(stars[3], module=3, midi_cc=0), stars[1]]
        full = [stars[1]] + [dict(stars[3], midi_cc=n) for n in range(128) if n != 21]
        for case, original, assigned in (
            ("unresolved", unresolved, [1]), ("repeated", repeated, [1]),
            ("incoming", incoming, [1, 2, 3]), ("full", full, ["None"]),
        ):
            for classic in (False, True):
                with self.subTest(case=case, classic=classic):
                    data = parser.parse_data(image)
                    data["starred"] = original
                    data["meta"]["n_starred"] = len(original)
                    editor = PatchBuilderEditor(patch_dict=parser.parse_data(encoder.encode(data)))
                    self.addCleanup(editor.close)
                    view = editor.routing_editor
                    mid, config = editor.selected_modules[3]
                    group = {"name": "Copy", "modules": [{"mod_id": mid, "config": deepcopy(config)}]}
                    editor.supermodules = [deepcopy(group)]

                    def decoded():
                        return parser.parse_data(encoder.encode(editor._build_patch_dict()))["starred"]

                    self.assertEqual(decoded(), original)
                    if classic:
                        view.tabs.setCurrentWidget(view.classic)
                        editor._refresh_supermodule_list()
                        editor.module_list.setCurrentItem(editor.supermodule_category.child(0))
                        editor.add_module_btn.click()
                    else:
                        view._submit(view.doc.add_module("super:0", 1), "edit")
                    self.app.processEvents()
                    copied = [star for star in original if star["module"] == 3]
                    expected = original + [dict(star, module=5, midi_cc=cc)
                                           for star, cc in zip(copied, assigned, strict=True)]
                    self.assertEqual(decoded(), expected)
                    self.assertEqual(editor.supermodules, [group])
                    self.assertEqual(editor.selected_modules[5][1]["starred_cc"],
                                     {} if case == "full" else {"resonance": assigned[-1]})
                    view.undo.click()
                    self.assertEqual(decoded(), original)
                    view.redo.click()
                    self.assertEqual(decoded(), expected)

    def test_duplicate_reassigns_cc_without_changing_the_original(self):
        image, original = self.interleaved_star_patch()
        editor = PatchBuilderEditor(patch_dict=PatchBinary().parse_data(image))
        self.addCleanup(editor.close)
        view = editor.routing_editor
        view.tabs.setCurrentWidget(view.classic)
        editor._duplicate_module_at_index(3)
        expected = [dict(star, module=5) if star["module"] == 4 else star for star in original]
        expected.append(dict(original[1], module=4, midi_cc=0))
        self.assertEqual(editor._build_patch_dict()["starred"], expected)
        view.undo.click()
        self.assertEqual(editor._build_patch_dict()["starred"], original)
        view.redo.click()
        self.assertEqual(editor._build_patch_dict()["starred"], expected)

    def classic_connections_group(self, title):
        return next(group for group in self.editor.details_scroll.widget().findChildren(QGroupBox)
                    if group.title() == title)

    def click_classic_remove_cable(self, row=0):
        group = self.classic_connections_group("Module Connections")
        group.findChild(QListWidget).setCurrentRow(row)
        next(button for button in group.findChildren(QPushButton)
             if button.text() == "Remove Selected Connection").click()
        self.app.processEvents()

    def test_classic_module_add_and_remove_preserve_rack_history(self):
        editor, view = self.editor, self.view
        editor.connections.append(dict(source="2.3", destination="3.1", strength_raw=9175))
        self.doc.reset()
        encoder = PatchEncoder()

        def image():
            return encoder.encode(editor._build_patch_dict())

        original = image()
        rack = self.open_rack()
        knob = rack.mapFromScene(rack.knobs["3.1"].pos())
        self.drag(rack, knob, knob - QPoint(0, 15))
        self.assertEqual(self.doc.values[None, "3.1"], 18345)
        after_knob = image()
        history = self.doc.undo.copy()
        self.assertEqual(len(history), 1)
        view.tabs.setCurrentWidget(view.classic)
        tree = editor.module_list
        tree.setCurrentItem(tree.findItems("LFO", Qt.MatchExactly | Qt.MatchRecursive)[0])
        editor.add_module_btn.click()
        self.app.processEvents()
        self.assertEqual(editor.selected_list.currentRow(), 4)
        self.assertEqual(editor.selected_modules[4][0], "5")
        after_add = image()
        with self.subTest(action="add"):
            self.assertEqual(self.doc.undo[:-1], history)
            self.assertTrue(view.review.isEnabled())

        editor.selected_list.setCurrentRow(2)
        editor.remove_module_btn.click()
        self.app.processEvents()
        self.assertFalse(editor.connections)
        self.assertEqual(self.doc.values[None, "2.1"], 18345)
        after_remove = image()
        view.tabs.setCurrentWidget(view.rack)
        self.app.processEvents()
        self.assertEqual(self.doc.undo[:1], history)
        self.assertEqual(len(self.doc.undo), 3)
        for expected in (after_add, after_knob, original):
            view.undo.click()
            self.app.processEvents()
            self.assertEqual(image(), expected)
        self.assertFalse(self.doc.dirty)
        for expected in (after_knob, after_add, after_remove):
            view.redo.click()
            self.app.processEvents()
            self.assertEqual(image(), expected)

    def test_classic_group_add_and_noncontiguous_removal_are_one_step_each(self):
        editor, view = self.editor, self.view
        editor.supermodules = [{
            "name": "Pair",
            "modules": [dict(mod_id=mid, config=editor._default_module_config_base(mid))
                        for mid in ("5", "0")],
            "connections": [dict(source="0.3", destination="1.1", strength_raw=9175)],
        }]
        editor._refresh_supermodule_list()
        view._edit("2.3", "3.1", 8123)
        view.tabs.setCurrentWidget(view.classic)
        editor.module_list.setCurrentItem(editor.supermodule_category.child(0))
        editor.add_module_btn.click()
        self.app.processEvents()
        self.assertEqual(len(self.doc.undo), 2)
        self.assertEqual(editor.selected_list.currentRow(), 4)
        view._edit("2.3", "5.1", 11200)
        view._edit("4.3", "3.1", 8654)
        before = PatchEncoder().encode(editor._build_patch_dict())
        ids = self.doc.ids.copy()
        editor.selected_list.clearSelection()
        for row in (2, 5):
            editor.selected_list.item(row).setSelected(True)
        editor.remove_module_btn.click()
        self.app.processEvents()
        self.assertEqual(len(self.doc.undo), 5)
        self.assertEqual(self.doc.ids, [ids[i] for i in (0, 1, 3, 4)])
        self.assert_cable_endpoints([("3.3", "2.1", 8654)])
        view.undo.click()
        self.app.processEvents()
        self.assertEqual(self.doc.ids, ids)
        self.assertEqual(PatchEncoder().encode(editor._build_patch_dict()), before)
        view.redo.click()
        self.assert_cable_endpoints([("3.3", "2.1", 8654)])
        for _ in range(4):
            view.undo.click()
        self.assertEqual(len(editor.selected_modules), 4)
        self.assert_cable_endpoints([("2.3", "3.1", 8123)])
        self.assertEqual(len(self.doc.undo), 1)

    def test_classic_cable_add_and_remove_preserve_rack_knob_history(self):
        view = self.view
        encoder = PatchEncoder()
        original = encoder.encode(self.editor._build_patch_dict())
        rack = self.open_rack()
        knob = rack.mapFromScene(rack.knobs["3.1"].pos())
        self.drag(rack, knob, knob - QPoint(0, 15))
        after_knob = encoder.encode(self.editor._build_patch_dict())
        self.assertEqual(self.doc.values[None, "3.1"], 18345)
        knob_history = self.doc.undo.copy()
        self.assertEqual(len(knob_history), 1)
        view.tabs.setCurrentWidget(view.classic)
        self.editor.selected_list.setCurrentRow(2)

        group = self.classic_connections_group("Add Connection")
        form = group.layout()
        for row, value in enumerate((2, 3, 3, 1)):
            combo = form.itemAt(row, QFormLayout.FieldRole).widget()
            combo.setCurrentIndex(combo.findData(value))
            self.assertEqual(combo.currentData(), value)
        group.findChild(QSpinBox).setValue(82)
        group.findChild(QPushButton).click()
        self.app.processEvents()
        self.assertEqual(self.doc.undo[:-1], knob_history)
        self.assertEqual(len(self.doc.undo), 2)
        self.assertEqual(self.editor.selected_list.currentRow(), 2)
        with_cable = encoder.encode(self.editor._build_patch_dict())
        wire = PatchBinary().parse_data(with_cable)["connections"][0]
        self.assertEqual((wire["source"], wire["destination"], wire["strength_raw"]), ("2.3", "3.1", 8200))
        self.assertTrue(view.review.isEnabled())

        self.click_classic_remove_cable()
        self.assertEqual(self.doc.undo[:1], knob_history)
        self.assertEqual(len(self.doc.undo), 3)
        self.assertEqual(encoder.encode(self.editor._build_patch_dict()), after_knob)

        view.tabs.setCurrentWidget(view.rack)
        self.app.processEvents()
        for image in (with_cable, after_knob, original):
            view.undo.click()
            self.assertEqual(encoder.encode(self.editor._build_patch_dict()), image)
        for image in (after_knob, with_cable, after_knob):
            view.redo.click()
            self.assertEqual(encoder.encode(self.editor._build_patch_dict()), image)
        self.doc.discard()
        self.assertFalse(self.doc.undo)
        self.assertEqual(encoder.encode(self.editor._build_patch_dict()), original)

    def test_classic_cable_remove_uses_the_exact_duplicate_or_unresolved_row(self):
        view = self.view
        wires = [
            dict(source="2.3", destination="3.1", strength=81.23),
            dict(source="2.3", destination="3.1", strength=81, strength_raw=8123,
                 source_raw=2, source_block_raw=3, dest_raw=3, dest_block_raw=1),
            dict(source="2.3", destination="3.99", strength=77.77),
        ]
        self.editor.connections.extend(deepcopy(wires))
        self.doc.reset()
        rack = self.open_rack()
        knob = rack.mapFromScene(rack.knobs["3.1"].pos())
        self.drag(rack, knob, knob - QPoint(0, 15))
        view.tabs.setCurrentWidget(view.classic)
        self.editor.selected_list.setCurrentRow(2)

        self.click_classic_remove_cable()
        self.assertTrue(self.doc.dirty)
        self.assertTrue(any("2 cables → 1 cable" in diff for diff in self.doc.differences()))
        self.assertEqual(self.editor.connections, wires[1:])
        self.assertTrue(self.doc.compatible("2.3", "3.1"))
        self.click_classic_remove_cable(row=1)
        self.assertEqual(self.editor.connections, wires[1:2])
        view.undo.click()
        self.assertEqual(self.editor.connections, wires[1:])
        view.undo.click()
        self.assertEqual(self.editor.connections, wires)
        self.assertFalse(self.doc.compatible("2.3", "3.1"))
        self.assertEqual(self.doc.values[None, "3.1"], 18345)
        view.undo.click()
        self.assertEqual(self.doc.values[None, "3.1"], 12345)
        self.assertFalse(self.doc.dirty)

    def assert_cable_endpoints(self, expected):
        wires = self.editor.connections
        self.assertEqual(len(wires), len(expected))
        for wire, (source, target, _) in zip(wires, expected):
            self.assertEqual((wire["source"], wire["destination"]), (source, target))
            self.assertEqual((wire["source_raw"], wire["source_block_raw"]),
                             tuple(map(int, source.split("."))))
            self.assertEqual((wire["dest_raw"], wire["dest_block_raw"]),
                             tuple(map(int, target.split("."))))
        encoded = PatchEncoder().encode(self.editor._build_patch_dict(), param_order_mode="order")
        decoded = PatchBinary().parse_data(encoded)["connections"]
        self.assertEqual([(wire["source"], wire["destination"], wire["strength_raw"])
                          for wire in decoded], expected)

    def test_classic_duplicate_and_reorder_preserve_rack_history(self):
        editor, view = self.editor, self.view
        editor.connections.extend([
            dict(source="2.3", destination="3.1", strength_raw=9175),
            dict(source="2.3", destination="3.1", strength_raw=11200),
            dict(source="2.3", destination="2.0", strength_raw=8123),
        ])
        self.doc.reset()
        encoder = PatchEncoder()

        def image():
            return encoder.encode(editor._build_patch_dict())

        original = image()
        rack = self.open_rack()
        knob = rack.mapFromScene(rack.knobs["3.1"].pos())
        self.drag(rack, knob, knob - QPoint(0, 15))
        self.assertEqual(self.doc.values[None, "3.1"], 18345)
        history = self.doc.undo.copy()
        self.assertEqual(len(history), 1)
        after_knob = image()
        view.tabs.setCurrentWidget(view.classic)
        modules = editor.selected_list
        modules.setCurrentRow(2)
        self.app.processEvents()
        point = modules.visualItemRect(modules.item(2)).center()
        self.assertEqual(self.context_event(modules.viewport(), point, 0), ["Duplicate Module"])
        self.app.processEvents()
        self.assertEqual(modules.currentRow(), 3)
        self.assertIsNot(editor.selected_modules[3][1], editor.selected_modules[2][1])
        self.assert_cable_endpoints([("2.3", "4.1", 9175), ("2.3", "4.1", 11200), ("2.3", "2.0", 8123)])
        after_duplicate = image()
        with self.subTest(action="duplicate"):
            self.assertEqual(self.doc.undo[:-1], history)
            self.assertEqual(self.doc.ids, [0, 1, 2, 4, 3])

        root = modules.rootIndex()
        modules.setCurrentRow(4)
        self.assertTrue(modules.model().moveRow(root, 4, root, 2))
        self.app.processEvents()
        self.assert_cable_endpoints([("3.3", "2.1", 9175), ("3.3", "2.1", 11200), ("3.3", "3.0", 8123)])
        self.assertEqual(self.doc.ids, [0, 1, 3, 2, 4])
        self.assertEqual(self.doc.values[None, "2.1"], 18345)
        self.assertEqual(modules.currentRow(), 2)
        self.assertEqual(self.doc.undo[:1], history)
        self.assertEqual(len(self.doc.undo), 3)
        self.assertTrue(view.review.isEnabled())
        after_move = image()

        view.tabs.setCurrentWidget(view.rack)
        self.app.processEvents()
        for expected in (after_duplicate, after_knob, original):
            view.undo.click()
            self.app.processEvents()
            self.assertEqual(image(), expected)
        self.assertFalse(self.doc.dirty)
        view.tabs.setCurrentWidget(view.classic)
        for expected in (after_knob, after_duplicate, after_move):
            view.redo.click()
            self.app.processEvents()
            self.assertEqual(image(), expected)
        self.assertEqual(self.doc.ids, [0, 1, 3, 2, 4])
        self.assertEqual(modules.item(2).text(), "SV Filter")

    def test_classic_multi_selection_drop_has_one_history_entry(self):
        view, modules = self.view, self.editor.selected_list
        view.tabs.setCurrentWidget(view.classic)
        modules.setCurrentRow(0)
        modules.item(2).setSelected(True)
        root = modules.rootIndex()

        def move_ranges(event):
            # Simulate Qt splitting one drop into two moves on the actual list model.
            self.assertTrue(modules.model().moveRow(root, 2, root, 4))
            self.assertTrue(modules.model().moveRow(root, 0, root, 3))

        with patch.object(QListWidget, "dropEvent", side_effect=move_ranges):
            modules.dropEvent(None)
        self.app.processEvents()
        self.assertEqual(self.doc.ids, [1, 3, 0, 2])
        self.assertEqual(len(self.doc.undo), 1)
        self.assertEqual(list(self.doc.differences()), ["Changed module order"])

        def check_selection(rows):
            self.app.processEvents()
            self.assertEqual(sorted(modules.row(item) for item in modules.selectedItems()), rows)
            self.assertEqual(self.doc.ids[modules.currentRow()], 0)
            self.assertEqual(view.module.currentIndex(), modules.currentRow())
            self.assertEqual(self.editor.current_module_index, modules.currentRow())

        check_selection([2, 3])
        view.undo.click()
        self.assertEqual(self.doc.ids, [0, 1, 2, 3])
        self.assertFalse(self.doc.dirty)
        check_selection([0, 2])
        # A different focus between actions must not overwrite the drop selection.
        modules.setCurrentRow(3)
        view.tabs.setCurrentWidget(view.rack)
        view.redo.click()
        view.tabs.setCurrentWidget(view.classic)
        self.assertEqual(self.doc.ids, [1, 3, 0, 2])
        check_selection([2, 3])
        self.assertEqual(len(self.doc.undo), 1)
        self.doc.discard()
        self.assertEqual(self.doc.ids, [0, 1, 2, 3])

    def test_classic_module_reorder_insert_delete_and_paste_remap_cables(self):
        editor, view = self.editor, self.view
        editor.connections.extend([
            dict(source="2.3", destination="2.0", strength_raw=8123),
            dict(source="2.3", destination="3.1", strength_raw=9175),
            dict(source="2.3", destination="3.1", strength_raw=11200),
            dict(source="2.3", destination="3.2", strength=79.81),
        ])
        view.tabs.setCurrentWidget(view.classic)
        model = editor.selected_list.model()
        root = editor.selected_list.rootIndex()
        self.assertTrue(model.moveRow(root, 3, root, 2))
        self.assert_cable_endpoints([("3.3", "3.0", 8123), ("3.3", "2.1", 9175),
                                     ("3.3", "2.1", 11200), ("3.3", "2.2", 7981)])
        self.assertEqual(editor.selected_modules[3][0], "5")
        self.assertEqual(editor.selected_modules[2][0], "0")

        editor._duplicate_module_at_index(2)
        self.assert_cable_endpoints([("4.3", "4.0", 8123), ("4.3", "2.1", 9175),
                                     ("4.3", "2.1", 11200), ("4.3", "2.2", 7981)])
        editor.selected_list.clearSelection()
        for row in (2, 3):
            editor.selected_list.item(row).setSelected(True)
        editor.remove_selected_module()
        self.assert_cable_endpoints([("2.3", "2.0", 8123)])

        group = {
            "modules": [dict(mod_id=mid, config=editor._default_module_config_base(mid))
                        for mid in ("5", "0")],
            "connections": [dict(source="0.3", destination="1.1", strength_raw=8654),
                            dict(source="0.3", destination="0.0", strength_raw=0)],
        }
        original_group = deepcopy(group)
        editor._insert_supermodule(group, 1, True)
        self.assert_cable_endpoints([("4.3", "4.0", 8123), ("1.3", "2.1", 8654), ("1.3", "1.0", 0)])
        self.assertEqual(group, original_group)

        editor.selected_list.clearSelection()
        for row in (1, 2):
            editor.selected_list.item(row).setSelected(True)
        with patch.object(editor, "_prompt_supermodule_metadata", return_value=("Test group", "", True)), \
             patch.object(editor, "_save_supermodules"):
            editor.save_selected_supermodule()
        saved = editor.supermodules[-1]
        self.assertEqual([(wire["source"], wire["destination"], wire["strength_raw"])
                          for wire in saved["connections"]], [("0.3", "1.1", 8654), ("0.3", "0.0", 0)])

        invalid = deepcopy(saved)
        invalid["connections"][0]["destination"] = "5.1"
        before = deepcopy(editor.selected_modules), deepcopy(editor.connections)
        with patch.object(QMessageBox, "warning") as warning:
            editor._insert_supermodule(invalid, 1, True)
        self.assertIn("outside the group", warning.call_args.args[2])
        self.assertEqual((editor.selected_modules, editor.connections), before)

    def test_routing_preset_and_delete_undo_preserve_exact_cables(self):
        editor, view = self.editor, self.view
        view._edit("2.3", "3.1", 9175)
        original = [("2.3", "3.1", 9175)]
        editor.supermodules = [{
            "modules": [dict(mod_id=mid, config=editor._default_module_config_base(mid))
                        for mid in ("5", "0")],
            "connections": [dict(source="0.3", destination="1.1", strength_raw=11021)],
        }]
        pasted = original + [("4.3", "5.1", 11021)]
        view._submit(self.doc.add_module("super:0", 1), "edit")
        self.assert_cable_endpoints(pasted)
        view.undo.click()
        self.assert_cable_endpoints(original)
        view.redo.click()
        self.assert_cable_endpoints(pasted)
        view._submit(self.doc.remove_module(3), "edit")
        self.assert_cable_endpoints([("3.3", "4.1", 11021)])
        view.undo.click()
        self.assert_cable_endpoints(pasted)
        view.redo.click()
        self.assert_cable_endpoints([("3.3", "4.1", 11021)])

    def test_export_resolves_endpoints_independently_of_raw_gain(self):
        patch = self.editor._build_patch_dict()
        wire = dict(source="2.3", destination="3.1", source_raw=0, strength_raw=9175)
        patch["connections"] = [wire]
        patch["meta"]["n_connections"] = 1
        encode = PatchEncoder().encode
        parsed = PatchBinary().parse_data(encode(patch))["connections"][0]
        self.assertEqual((parsed["source"], parsed["destination"], parsed["strength_raw"]),
                         ("2.3", "3.1", 9175))
        wire.pop("destination")
        wire.update(dest_raw=3, dest_block_raw=1)
        parsed = PatchBinary().parse_data(encode(patch))["connections"][0]
        self.assertEqual(parsed["destination"], "3.1")
        wire.pop("dest_block_raw")
        with self.assertRaisesRegex(ValueError, "destination endpoint"):
            encode(patch)

    def adjust_classic_gain(self, *, module=3, row=0, db=None, button="Apply"):
        view = self.view
        view.tabs.setCurrentWidget(view.classic)
        self.editor.selected_list.setCurrentRow(module)
        group = next(g for g in self.editor.findChildren(QGroupBox)
                     if g.title() == "Module Connections" and not g.isHidden())
        group.findChild(QListWidget).setCurrentRow(row)
        initial = []

        def close_dialog():
            dialog = QApplication.activeModalWidget()
            spin = dialog.findChild(QDoubleSpinBox)
            if spin is not None:
                initial.append(spin.value())
                if db is not None:
                    spin.setValue(db)
            next(b for b in dialog.findChildren(QPushButton) if b.text() == button).click()

        QTimer.singleShot(0, close_dialog)
        next(b for b in group.findChildren(QPushButton)
             if b.text() == "Adjust Connection Strength").click()
        self.app.processEvents()
        self.assertEqual(len(initial), 1)
        return initial[0]

    def test_classic_gain_untouched_apply_and_cancel(self):
        encoder = PatchEncoder()
        view = self.view
        for raw, db in ((0, -100), (9175, -8.25), (10000, 0), (11200, 12)):
            with self.subTest(raw=raw):
                view._edit("2.3", "3.1", raw)
                self.doc.mark_synced()
                view._mode()
                self.assertTrue(view.live_check.isEnabled())
                history = self.doc.undo.copy()
                before = encoder.encode(self.editor._build_patch_dict())

                self.assertEqual(self.adjust_classic_gain(), db)
                self.assertEqual(self.adjust_classic_gain(db=-17.53, button="Cancel"), db)

                self.assertEqual(encoder.encode(self.editor._build_patch_dict()), before)
                self.assertEqual(self.doc.undo, history)
                self.assertFalse(self.doc.dirty)
                self.assertTrue(view.live_check.isEnabled())

    def test_classic_gain_edit_preserves_history_and_matches_shared_control(self):
        view = self.view
        encoder = PatchEncoder()
        view._edit("2.3", "3.1", 9175)
        before_knob = encoder.encode(self.editor._build_patch_dict())
        rack = self.open_rack()
        knob = rack.mapFromScene(rack.knobs["3.1"].pos())
        self.drag(rack, knob, knob - QPoint(0, 15))
        self.assertEqual(self.doc.values[None, "3.1"], 18345)
        after_knob = encoder.encode(self.editor._build_patch_dict())

        self.adjust_classic_gain(module=2, db=11.12)
        self.assertEqual(self.editor.selected_list.currentRow(), 2)
        classic = encoder.encode(self.editor._build_patch_dict())
        self.assertEqual(PatchBinary().parse_data(classic)["connections"][0]["strength_raw"], 11112)
        self.assertEqual(len(self.doc.undo), 3)
        self.assertTrue(self.doc.dirty)
        self.assertFalse(view.live_check.isEnabled())

        working = deepcopy(view._classic_data())
        view.tabs.setCurrentWidget(view.rack)
        self.app.processEvents()
        self.assertEqual(view._classic_data(), working)
        view.undo.click()
        self.assertEqual(encoder.encode(self.editor._build_patch_dict()), after_knob)
        view.undo.click()
        self.assertEqual(encoder.encode(self.editor._build_patch_dict()), before_knob)
        view.redo.click()
        view.redo.click()
        self.assertEqual(encoder.encode(self.editor._build_patch_dict()), classic)
        view.undo.click()
        view.tabs.setCurrentWidget(view.routing)
        view.strength.spin.setValue(11.12)
        self.assertEqual(encoder.encode(self.editor._build_patch_dict()), classic)

    def test_classic_unrouted_parameter_preserves_rack_history(self):
        # The stored knob is still editable in Classic without a usable routing jack.
        config = self.editor.selected_modules[3][1]
        config["blocks"] = deepcopy(config["blocks"])
        config["blocks"]["resonance"]["type"] = "unknown"
        config["parameters"]["resonance"] = 9175 / 65535
        self.doc.reset()
        self.view._modules_changed(3)
        self.assertNotIn((None, "3.2"), self.doc.values)
        encoder = PatchEncoder()
        images = [encoder.encode(self.editor._build_patch_dict())]
        rack = self.open_rack()
        knob = rack.mapFromScene(rack.knobs["3.1"].pos())
        self.drag(rack, knob, knob - QPoint(0, 15))
        images.append(encoder.encode(self.editor._build_patch_dict()))
        history = self.doc.undo.copy()
        self.assertEqual(len(history), 1)
        self.view.tabs.setCurrentWidget(self.view.classic)
        self.editor.selected_list.setCurrentRow(3)
        controls = self.editor.param_controls["3_resonance"]
        for step, (control, value) in enumerate((("slider", 61), ("spinbox", .32123)), 1):
            controls[control].setValue(value)
            self.app.processEvents()
            self.assertIs(self.editor.param_controls["3_resonance"], controls)
            self.assertEqual(self.doc.undo[:-step], history)
            self.assertTrue(any("resonance" in line for line in self.doc.differences()))
            images.append(encoder.encode(self.editor._build_patch_dict()))
        self.assertEqual(len(set(map(bytes, images))), 4)
        self.view.tabs.setCurrentWidget(self.view.rack)
        for expected in reversed(images[:-1]):
            self.view.undo.click()
            self.assertEqual(encoder.encode(self.editor._build_patch_dict()), expected)
        self.assertFalse(self.doc.dirty)
        self.assertTrue(self.view.live_check.isEnabled())
        for expected in images[1:]:
            self.view.redo.click()
            self.assertEqual(encoder.encode(self.editor._build_patch_dict()), expected)

    def test_classic_row_gain_preserves_rack_history(self):
        wires = [dict(source="2.3", destination="3.1", strength=91.75),
                 dict(source="2.3", destination="3.1", strength_raw=7500),
                 dict(source="2.3", destination="3.99", strength_raw=8601)]
        self.editor.connections.extend(deepcopy(wires))
        self.doc.reset()
        encoder = PatchEncoder()
        images = [encoder.encode(self.editor._build_patch_dict())]
        rack = self.open_rack()
        knob = rack.mapFromScene(rack.knobs["3.1"].pos())
        self.drag(rack, knob, knob - QPoint(0, 15))
        images.append(encoder.encode(self.editor._build_patch_dict()))
        history = self.doc.undo.copy()
        self.assertEqual(len(history), 1)
        self.adjust_classic_gain(row=0, db=-5.34)
        self.assertEqual(self.doc.undo[:-1], history)
        self.assertEqual(self.doc.values["2.3", "3.1"], 7500)
        self.assertTrue(any("-8.25 dB" in line and "-5.34 dB" in line for line in self.doc.differences()))
        images.append(encoder.encode(self.editor._build_patch_dict()))
        self.adjust_classic_gain(row=2, db=-14.52)
        self.assertEqual(self.doc.undo[:-2], history)
        images.append(encoder.encode(self.editor._build_patch_dict()))
        parsed = PatchBinary().parse_data(images[-1])
        self.assertEqual([w["strength_raw"] for w in parsed["connections"]], [9466, 7500, 8548])
        self.view.tabs.setCurrentWidget(self.view.rack)
        for expected in reversed(images[:-1]):
            self.view.undo.click()
            self.assertEqual(encoder.encode(self.editor._build_patch_dict()), expected)
        self.assertFalse(self.doc.dirty)
        self.assertEqual(self.editor.connections, wires)
        self.assertTrue(self.view.live_check.isEnabled())
        for expected in images[1:]:
            self.view.redo.click()
            self.assertEqual(encoder.encode(self.editor._build_patch_dict()), expected)
        self.doc.discard()
        self.adjust_classic_gain(row=0, db=-5.34)
        self.assertTrue(self.doc.dirty)
        self.assertFalse(self.view.live_check.isEnabled())

    def test_classic_gain_handles_legacy_wire_and_explicit_rows(self):
        view = self.view
        legacy = dict(source="2.3", destination="3.1", strength=82.37)
        self.editor.connections.append(legacy)
        self.doc.reset()
        self.assertEqual(self.adjust_classic_gain(), -17.63)
        self.assertNotIn("strength_raw", legacy)
        self.adjust_classic_gain(db=-7.89)
        encoder = PatchEncoder()
        wire = PatchBinary().parse_data(encoder.encode(self.editor._build_patch_dict()))["connections"][0]
        self.assertEqual((wire["source"], wire["destination"], wire["strength_raw"]),
                         ("2.3", "3.1", 9211))
        view.undo.click()
        self.assertEqual(legacy["strength_raw"], 8237)

        self.editor.connections.extend([
            dict(legacy, strength=75, strength_raw=7500),
            dict(source="2.3", destination="3.99", strength=86),
        ])
        view.classic_changed()
        self.app.processEvents()
        self.assertFalse(self.doc.compatible("2.3", "3.1"))
        self.assertEqual(self.doc.values["2.3", "3.99"], 8600)
        self.assertIsNone(self.editor.device_state)
        self.assertEqual(self.adjust_classic_gain(row=0, db=-5.34), -17.63)
        self.assertEqual(self.adjust_classic_gain(row=2, db=-14.52), -14)
        wires = PatchBinary().parse_data(encoder.encode(self.editor._build_patch_dict()))["connections"]
        self.assertEqual([w["strength_raw"] for w in wires], [9466, 7500, 8548])
        self.assertEqual(wires[2]["destination"], "3.99")

    def test_tracker_audio_and_matrix_filter(self):
        view = self.view
        view.tabs.setCurrentWidget(view.routing)
        view.routing.setCurrentIndex(1)
        view.from_box.setCurrentIndex(view.from_box.findData("0.0"))
        self.assertEqual(view.to_box.findData("3.1"), -1)
        view.to_box.setCurrentIndex(view.to_box.findData("3.0"))
        view.connect_button.click()
        view.tabs.setCurrentWidget(view.routing)
        view.routing.setCurrentIndex(0)
        self.assertEqual(view.signal.currentText(), "Audio")
        view.filter.setText("SV Filter")
        self.assertEqual(view.matrix.columnCount(), 1)
        view.connect_button.click()
        self.assertFalse(self.editor.connections)
        with self.assertRaises(ValueError):
            self.doc.change("0.0", "3.1", 10000)

    def open_rack(self):
        self.editor.showNormal()
        self.editor.resize(1100, 850)
        self.view.tabs.setCurrentWidget(self.view.rack)
        self.view.rack.zoom.setCurrentText("50%")
        self.app.processEvents()
        rack = self.view.rack.view
        rack.verticalScrollBar().setValue(0)
        return rack

    def drag(self, rack, start, end):
        area = rack.viewport()
        for p in (start, end):
            self.assertTrue(area.rect().contains(p), str(p))
        QTest.mousePress(area, Qt.LeftButton, Qt.NoModifier, start)
        QTest.mouseMove(area, end)
        QTest.mouseRelease(area, Qt.LeftButton, Qt.NoModifier, end)

    def test_zebu_panel_stays_visible_and_patchable(self):
        rack = self.open_rack()
        self.assertIsNone(rack.fixed)
        for mid, key in (("99", 50), ("88", 46)):
            cfg = self.editor._default_module_config_base(mid)
            cfg.update(panel_key=key, page=0, position=[0])
            self.editor.selected_modules.append((mid, cfg))
        self.editor.selected_modules[3][1]["page"] = 7
        self.doc.reset()
        self.view._modules_changed(2)
        self.app.processEvents()
        self.assertEqual(list(self.doc.zebu), [5, 4])
        self.assertNotIn(127, [page for _, page in rack.rails])

        def jack(key):
            return rack.mapFromScene(rack.jacks[key].scenePos())

        rack.verticalScrollBar().setValue(0)
        self.drag(rack, jack("5.0"), jack("2.0"))
        pair = ("5.0", "2.0")
        self.assertIn(pair, rack.cables)
        for zoom in ("50%", "125%"):
            self.view.rack.zoom.setCurrentText(zoom)
            self.app.processEvents()
            bar = rack.verticalScrollBar()
            bar.setValue(0)
            before = jack("5.0")
            self.assertGreater(bar.maximum(), 0)
            bar.setValue(bar.maximum())
            self.assertEqual(jack("5.0"), before)
            self.assertEqual(rack.cables[pair].path().pointAtPercent(0), rack.jacks["5.0"].scenePos())
            self.assertTrue(rack.viewport().rect().contains(jack("4.0")))

        pads = self.view.pads
        self.view.tabs.setCurrentWidget(pads)
        self.app.processEvents()
        self.assertEqual(list(pads.panel_buttons), ["5.0", "4.0"])
        button = pads.panel_buttons["4.0"]
        before = button.mapTo(pads, button.rect().center())
        bar = pads.scroll.verticalScrollBar()
        self.assertGreater(bar.maximum(), 0)
        bar.setValue(bar.maximum())
        self.assertEqual(button.mapTo(pads, button.rect().center()), before)
        button.click()
        self.assertEqual(self.view.target, "4.0")
        self.assertTrue(button.isChecked())

    def test_rack_drag_cables_select_gain_and_undo(self):
        rack = self.open_rack()
        def jack(key):
            return rack.mapFromScene(rack.jacks[key].pos())

        self.view.rack.level.setValue(-8.25)
        self.drag(rack, jack("0.0"), jack("3.1"))
        self.assertFalse(self.editor.connections)
        self.drag(rack, jack("3.1"), jack("2.3"))
        self.assertEqual(self.editor.connections[0]["strength_raw"], 9175)
        self.assertEqual(self.view.new_gain.value(), -8.25)
        self.drag(rack, jack("2.3"), jack("3.1"))
        self.assertEqual(len(self.editor.connections), 1)
        self.assertEqual(len(self.doc.undo), 1)
        wire = rack.cables["2.3", "3.1"]
        QTest.mouseClick(rack.viewport(), Qt.LeftButton, Qt.NoModifier, jack("0.0"))
        self.view.rack.cable_mode.setCurrentIndex(1)
        self.assertFalse(wire.isVisible())
        self.view.rack.cable_mode.setCurrentIndex(0)
        pos = rack.mapFromScene(wire.path().pointAtPercent(.45))
        QTest.mouseClick(rack.viewport(), Qt.LeftButton, Qt.NoModifier, pos)
        self.assertEqual((self.view.source, self.view.target), ("2.3", "3.1"))
        self.view.strength.spin.setValue(-13.5)
        self.view.tabs.setCurrentWidget(self.view.routing)
        self.view.routing.setCurrentIndex(1)
        self.assertEqual(self.view.tracker.currentItem().text(3), "-13.50 dB")
        self.view.tabs.setCurrentWidget(self.view.rack)
        self.view.connect_button.click()
        self.assertFalse(rack.cables)
        self.view.undo.click()
        self.assertIn(("2.3", "3.1"), rack.cables)

    def test_pads_scroll_only_during_drag(self):
        self.editor.showNormal()
        self.view.tabs.setCurrentWidget(self.view.pads)
        pads = self.view.pads
        pads.scroll.setFixedHeight(200)
        self.app.processEvents()
        area = pads.scroll.viewport()
        bar = pads.scroll.verticalScrollBar()
        timer = pads.drag_scroll
        cell = self.cell(0, 12)

        def hold_drag(action):
            with patch("zoia_lib.interface.drag_scroll.QCursor") as cursor:
                cursor.pos.return_value = area.mapToGlobal(QPoint(50, area.height() - 1))
                QTest.qWait(95)
                down = bar.value()
                cursor.pos.return_value = area.mapToGlobal(area.rect().center())
                QTest.qWait(45)
                middle = bar.value()
                cursor.pos.return_value = area.mapToGlobal(QPoint(50, 0))
                QTest.qWait(65)
                results.extend([down, middle, bar.value()])
            return Qt.IgnoreAction

        results = []
        with patch("zoia_lib.interface.ZOIALibrarian_editor.QDrag") as drag:
            drag.return_value.exec.side_effect = hold_drag
            QTest.mousePress(cell, Qt.LeftButton, Qt.NoModifier, QPoint(2, 2))
            QTest.mouseMove(cell, QPoint(25, 5))
            QTest.mouseRelease(cell, Qt.LeftButton)
        down, middle, up = results
        self.assertGreater(down, 0)
        self.assertEqual(down, middle)
        self.assertLess(up, middle)
        self.assertFalse(timer.isActive())
        self.assertFalse(self.doc.undo)

    def test_rack_reorder_changes_only_display_order(self):
        rack = self.open_rack()
        before = self.editor._build_patch_dict()
        def title(number):
            return rack.mapFromScene(rack.panels[number].pos() + QPointF(50, 14))

        self.drag(rack, title(0), title(2))
        self.assertEqual([p.number for p in rack.order], [1, 2, 0, 3])
        self.assertEqual(self.editor._build_patch_dict(), before)
        self.assertFalse(self.doc.undo)

    def test_rack_scroll_between_pages_and_undo(self):
        rack = self.open_rack()
        rack.setFixedHeight(225)
        self.view.rack.zoom.setCurrentText("100%")
        self.app.processEvents()
        bar = rack.verticalScrollBar()
        bar.setValue(0)
        area = rack.viewport()
        before = self.editor._build_patch_dict()
        start = rack.mapFromScene(rack.panels[2].pos() + QPointF(50, 14))
        self.assertFalse(area.rect().contains(rack.mapFromScene(rack.panels[3].pos())))
        QTest.mousePress(area, Qt.LeftButton, Qt.NoModifier, start)
        QTest.mouseMove(area, QPoint(80, area.height() - 1))
        QTest.qWait(90)
        self.assertGreater(bar.value(), 0)
        for _ in range(25):
            if bar.value() >= 350:
                break
            rack.drag_scroll._tick()
        end = rack.mapFromScene(rack.panels[3].pos() + QPointF(50, 65))
        self.assertTrue(area.rect().contains(end))
        QTest.mouseRelease(area, Qt.LeftButton, Qt.NoModifier, end)
        self.assertFalse(rack.drag_scroll.isActive())
        self.assertEqual(rack.panels[2].page, 1)
        self.view.undo.click()
        self.assertEqual(self.editor._build_patch_dict(), before)

    def test_live_rack_new_page_follows_acknowledged_move(self):
        rack = self.open_rack()
        before = self.editor._build_patch_dict()
        self.assertEqual(rack.rails[-1][1], 1)
        self.arm()
        self.assertEqual(self.editor._build_patch_dict(), before)
        self.assertEqual(rack.rails[-1][1], 2)
        start = rack.mapFromScene(rack.panels[3].pos() + QPointF(50, 14))
        end = rack.mapFromScene(QPointF(80, rack.rails[-1][0] + 70))
        data = deepcopy(self.data)
        data["modules"][3].update(page=2, position=[20])
        updated = replace(self.live, state=(4, 124, 568))
        data["zoib_state"] = updated.state
        with patch.object(zoib_live, "move_module", return_value=zoib_live.ModuleResult(updated, data)) as move:
            self.drag(rack, start, end)
            self.assertEqual(len(self.doc.pages), 2)
            self.wait_transfer()
        self.assertEqual(move.call_args.kwargs["destination"], (2, 20))
        self.assertEqual(rack.panels[3].page, 2)
        self.assertEqual([p for _, p in rack.rails], [0, 1, 2, 3])
        self.assertEqual(len(self.doc.pages), 3)
        self.view.stop_live()
        self.assertEqual([p for _, p in rack.rails], [0, 1, 2])
        self.assertEqual(set(rack.page_proxies), {0, 1, 2})

    def test_page_buttons_supermodule_overrides_and_undo(self):
        ed, view = self.editor, self.view
        rack = self.open_rack()
        before = ed._build_patch_dict()
        ed.module_overrides["0"] = {"color": "Green", "parameters": {"frequency": 0.7}}
        ed.supermodules = [dict(name="Modulated filter", modules=[
            dict(mod_id=mid, config=deepcopy(cfg)) for mid, cfg in ed.selected_modules[2:]
        ], connections=[dict(source="0.3", destination="1.1", strength_raw=8345)])]
        selected = []
        def choose(dialog):
            selected.append(dialog.page.currentData())
            dialog.search.setText("Modulated filter" if len(selected) == 1 else "SV Filter")
            return 1

        with patch.object(AddModuleDialog, "exec", choose):
            proxy = rack.page_proxies[1]
            pos = rack.mapFromScene(proxy.pos()) + proxy.widget().rect().center()
            QTest.mouseClick(rack.viewport(), Qt.LeftButton, Qt.NoModifier, pos)
            self.app.processEvents()
            self.assertEqual([cfg["page"] for _, cfg in ed.selected_modules[4:]], [1, 1])
            self.assertEqual(self.doc.values["4.3", "5.1"], 8345)
            self.assertEqual(self.doc.values[None, "5.1"], 12345)
            view.undo.click()
            self.assertEqual(ed._build_patch_dict(), before)
            view.redo.click()
            self.assertEqual(self.doc.values["4.3", "5.1"], 8345)
            view.undo.click()
            view.tabs.setCurrentWidget(view.pads)
            QTest.mouseClick(view.pads.page_buttons[0], Qt.LeftButton)
            self.assertEqual(selected, [1, 0])
            self.assertEqual(ed.selected_modules[-1][1]["color"], "Green")
            self.assertEqual(self.doc.values[None, "4.1"], round(.7 * 65535))

    def test_live_preset_settings_and_no_space(self):
        self.editor.module_overrides["0"] = {"color": "Green", "parameters": {"frequency": 0.7}}
        self.arm()
        live = replace(self.live, features=zoib_live.COLOR | zoib_live.SAMPLE_CV)
        change = self.doc.add_module("0", 1, live=True)
        plan = self.doc.request(live, change).keywords["modules"][0]
        self.assertEqual(plan.location, (1, 0))
        self.assertIn((1, round(.7 * 65535)), plan.knobs)
        self.assertNotEqual(plan.color, 0)
        with patch.object(self.editor, "_occupied_positions_exact", return_value=set(range(40))):
            with self.assertRaisesRegex(ValueError, "No room"):
                self.doc.add_module("0", 1, live=True)

    def test_live_new_page_buttons_choose_next_page(self):
        rack = self.open_rack()
        self.assertIsNone(rack.new_page_proxy)
        self.arm()
        view = self.view
        pages = []
        def choose(dialog):
            pages.append(dialog.page.currentData())
            if len(pages) == 1:
                return 0
            dialog.search.setText("lfo")
            return 1

        with patch.object(AddModuleDialog, "exec", choose), \
             patch.object(zoib_live, "edit_module") as edit:
            for tab in (view.rack, view.pads):
                view.tabs.setCurrentWidget(tab)
                self.app.processEvents()
                index = len(view.doc.pages)
                data = deepcopy(self.editor._build_patch_dict())
                inserted = deepcopy(data["modules"][2])
                inserted.update(page=index, position=[0], number=len(data["modules"]))
                data["modules"].append(inserted)
                updated = replace(view.live, state=(4, 124 + index, 568))
                data["zoib_state"] = updated.state
                edit.return_value = zoib_live.ModuleResult(updated, data)
                if tab is view.rack:
                    proxy = rack.new_page_proxy
                    rack.ensureVisible(proxy)
                    pos = rack.mapFromScene(proxy.pos()) + proxy.widget().rect().center()
                    QTest.mouseClick(rack.viewport(), Qt.LeftButton, Qt.NoModifier, pos)
                    self.app.processEvents()
                    edit.assert_not_called()
                    self.assertEqual(len(pages), 1)
                    QTest.mouseClick(rack.viewport(), Qt.LeftButton, Qt.NoModifier, pos)
                    self.app.processEvents()
                else:
                    QTest.mouseClick(tab.new_page_button, Qt.LeftButton)
                self.wait_transfer()
                self.assertEqual(edit.call_args.kwargs["location"], (index, 0))
                self.assertTrue(edit.call_args.kwargs["insert"])
                self.assertEqual(len(view.doc.pages), index + 1)
        self.assertEqual(pages, [2, 2, 3])
        view.stop_live()
        self.assertIsNone(view.pads.new_page_button)
        view.tabs.setCurrentWidget(view.rack)
        self.assertTrue(rack.new_page_proxy is None or not rack.new_page_proxy.isVisible())

    def test_rack_live_page_limit(self):
        rack = self.open_rack()
        rack.sync(None, None, 64)
        self.assertEqual([p for _, p in rack.rails], list(range(64)))

    def test_rack_live_page_move_only_on_valid_drop(self):
        rack = self.open_rack()
        self.arm()
        start, end = [rack.mapFromScene(rack.panels[i].pos() + QPointF(50, 14)) for i in (2, 3)]
        data = deepcopy(self.data)
        data["modules"][2].update(page=1, position=[12])
        updated = replace(self.live, state=(4, 124, 568))
        data["zoib_state"] = updated.state
        with patch.object(zoib_live, "move_module", return_value=zoib_live.ModuleResult(updated, data)) as move:
            with patch.object(self.editor, "_occupied_positions_exact", return_value=set(range(40))):
                self.drag(rack, start, end)
                move.assert_not_called()
            self.drag(rack, start, end)
            self.wait_transfer()
            move.assert_called_once()
            self.assertEqual(move.call_args.kwargs["destination"], (1, 12))
        self.assertIs(self.view.live, updated)
        self.assertEqual(rack.panels[2].page, 1)

    def test_rack_cable_scroll_and_cancel(self):
        rack = self.open_rack()
        rack.setFixedHeight(225)
        self.app.processEvents()
        bar = rack.verticalScrollBar()
        bar.setValue(bar.maximum())
        area = rack.viewport()
        start = rack.mapFromScene(rack.jacks["3.1"].pos())
        QTest.mousePress(area, Qt.LeftButton, Qt.NoModifier, start)
        QTest.mouseMove(area, QPoint(90, 1))
        QTest.qWait(80)
        self.assertLess(bar.value(), bar.maximum())
        self.assertEqual(rack.lead.path().currentPosition(), rack.mapToScene(QPoint(90, 1)))
        QTest.keyClick(rack, Qt.Key_Escape)
        self.assertFalse(rack.drag_scroll.isActive())
        QTest.mouseRelease(area, Qt.LeftButton, Qt.NoModifier, QPoint(90, 1))
        self.assertFalse(self.doc.undo)

    def test_rack_knob_sends_one_live_change_on_release(self):
        rack = self.open_rack()
        self.arm()
        pos = rack.mapFromScene(rack.knobs["3.1"].pos())
        area = rack.viewport()
        with patch.object(zoib_live, "apply", return_value=self.live) as apply:
            QTest.mousePress(area, Qt.LeftButton, Qt.NoModifier, pos)
            for step in (5, 10, 15):
                QTest.mouseMove(area, pos - QPoint(0, step))
            self.assertEqual(self.doc.values[None, "3.1"], 12345)
            apply.assert_not_called()
            QTest.mouseRelease(area, Qt.LeftButton, Qt.NoModifier, pos - QPoint(0, 15))
            self.wait_transfer()
            apply.assert_called_once()
            self.assertEqual(apply.call_args.kwargs["target"], (1, 20, 1))
            self.assertEqual(apply.call_args.kwargs["new"], 18345)
        self.assertEqual(self.doc.values[None, "3.1"], 18345)
        self.assertEqual(len(self.doc.undo), 1)

    def test_async_discard_restores_controls_and_connections(self):
        self.view._edit("2.3", "3.1", 7865)
        self.view._edit(None, "3.1", 60123)
        self.assertEqual(len(list(self.doc.differences())), 2)
        self.doc.discard()
        self.assertEqual(self.editor.connections, [])
        self.assertFalse(self.doc.undo)
        self.assertEqual(self.doc.baseline, self.doc.values)
        saved = PatchBinary().parse_data(PatchEncoder().encode(self.editor._build_patch_dict()))
        self.assertEqual(saved["modules"][3]["parameters_raw"][0], 12345)

    def test_async_send_uses_full_transfer_and_only_clears_pending_on_success(self):
        def upload(name, image, origin):
            self.midi.send_to_zoia(PatchUpload(name, image, Path(self.folder.name)), origin=origin)

        def send(connection, cancelled, image, directory, confirm, **kwargs):
            self.assertEqual(PatchBinary().parse_data(image)["connections"][0]["strength_raw"], 8654)
            return directory / "backup.bin" if confirm(directory / "backup.bin", 4) else None

        self.window.send_patch_to_zoia = upload
        self.view._edit("2.3", "3.1", 8654)
        for accepted in (False, True):
            with patch("zoia_lib.interface.ZOIALibrarian_midi.send_patch", side_effect=send), \
                 patch.object(self.midi, "_confirm_upload", side_effect=lambda *_: self.midi.transfer.confirm(accepted)):
                self.editor._send_to_zoia()
                self.assertTrue(self.view.busy)
                self.wait_transfer()
                self.assertEqual(self.doc.baseline == self.doc.values, accepted)
        self.assertFalse(self.view.live_check.isEnabled())

    def test_builder_changes_invalidate_live_and_old_undo(self):
        self.view._edit(None, "3.1", 18345)
        self.view._edit(None, "3.1", 20000)
        self.view.undo.click()
        self.assertTrue(self.doc.undo)
        self.assertTrue(self.doc.redo)
        self.editor.routing_editor.tabs.setCurrentIndex(0)
        self.editor.selected_modules[2][1]["position"] = [15]
        self.editor.routing_editor.tabs.setCurrentWidget(self.editor.routing_editor.rack)
        self.assertIs(self.view, self.editor.routing_editor)
        self.assertFalse(self.doc.undo)
        self.assertFalse(self.doc.redo)
        self.assertFalse(self.doc.dirty)
        self.assertIsNone(self.editor.device_state)
        self.assertFalse(self.editor.routing_editor.live_check.isEnabled())

    def test_legacy_sequencer_uses_saved_output_numbers(self):
        self.editor.routing_editor.tabs.setCurrentIndex(0)
        cfg = self.editor._default_module_config_base("4")
        cfg.update(position=[0], page=2)
        self.editor.selected_modules.append(("4", cfg))
        self.editor.connections.append(dict(source="4.34", destination="3.1", strength=100))
        self.editor.routing_editor.tabs.setCurrentWidget(self.editor.routing_editor.rack)
        doc = self.editor.routing_editor.doc
        self.assertEqual(doc.points["4.34"].name, "out_track_1")
        self.assertTrue(doc.compatible("4.34", "3.1"))
        self.view._modules_changed(4)
        self.view.tabs.setCurrentWidget(self.view.classic)
        self.editor.selected_list.setCurrentRow(4)
        self.click_classic_remove_cable()
        self.assertNotIn("4.34", doc.outputs)
        self.assertEqual(doc.points["4.36"].name, "out_track_1")
        self.view.undo.click()
        self.assertTrue(doc.compatible("4.34", "3.1"))
        self.assertEqual(self.editor.connections, [dict(source="4.34", destination="3.1", strength=100)])

    def wait_transfer(self):
        for _ in range(100):
            if not self.view.busy:
                break
            QTest.qWait(10)
        self.assertFalse(self.view.busy)
        self.assertIsNone(self.midi.transfer)

    def arm(self):
        self.live = zoib_live.LivePatch(self.state, {}, {(1, 20, 1): "cv_in", (0, 12, 3): "cv_out"},
                                       {}, 2, Path(self.folder.name) / "backup.bin")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes), \
             patch.object(zoib_live, "begin", return_value=self.live):
            self.view.live_check.click()
            self.wait_transfer()
        self.assertIs(self.view.live, self.live)

    def test_menu_edit_continues_until_grid_readback(self):
        self.editor.show()
        self.arm()
        change = self.doc.add_module("5", 2, live=True)
        updated = replace(self.live, state=(4, 124, 568))
        with patch.object(zoib_live, "edit_module", return_value=zoib_live.ModuleResult(updated, None)) as edit:
            self.view._submit(change, "edit")
            self.wait_transfer()
            self.assertTrue(self.view.readback.isActive())
            self.assertFalse(self.editor.export_btn.isEnabled())
            self.assertEqual(len(self.editor.selected_modules), 5)
            self.assertFalse(self.doc.dirty)
            latest = replace(updated, state=(4, 125, 569))
            with patch.object(zoib_live, "apply", return_value=latest):
                self.view._edit("2.3", "3.1", 8250)
                self.wait_transfer()
            data = PatchBinary().parse_data(PatchEncoder().encode(self.editor._build_patch_dict()))
            data["zoib_state"] = latest.state
            with patch.object(zoib_live, "refresh_modules", return_value=zoib_live.ModuleResult(latest, data)) as read:
                self.view._retry_readback()
                self.wait_transfer()
                self.assertIs(read.call_args.kwargs["live"], latest)
            edit.assert_called_once()
            self.assertTrue(self.editor.export_btn.isEnabled())
            self.assertFalse(self.view.readback.isActive())
            self.assertTrue(self.view.live_check.isChecked())
            self.assertEqual(self.editor.connections[0]["strength_raw"], 8250)

    def test_live_write_timeout_requires_fresh_read_without_replay(self):
        self.arm()
        self.view.live = replace(self.live, features=zoib_live.CHECKED_SET)
        sdk = Mock()
        device_values = []

        def lost_reply(handle, address, value, *guards):
            device_values.append(value)
            return zoib.TIMEOUT

        sdk.zoib_patch_checked_set.side_effect = lost_reply
        check = Mock(side_effect=RuntimeError("timeout"))
        with patch.object(zoib, "_patch_session", return_value=nullcontext((sdk, object(), check))):
            self.view._edit(None, "3.1", 1024)
            self.wait_transfer()
            self.view._retry_readback()
            self.wait_transfer()
        self.assertEqual(device_values, [1024])
        sdk.zoib_patch_set_at.assert_not_called()
        self.assertEqual(self.doc.values[None, "3.1"], 12345)
        self.assertFalse(self.doc.undo)
        self.assertIsNone(self.view.pending)
        self.assertIsNone(self.view.live)
        self.assertIsNone(self.editor.device_state)
        self.assertFalse(self.view.live_check.isEnabled())
        self.assertFalse(self.view.readback.isActive())
        self.assertIn("timeout", self.editor.statusBar().currentMessage())

    def test_disconnect_during_native_readback_blocks_export_and_send(self):
        self.editor.show()
        self.arm()
        change = self.doc.add_module("5", 2, live=True)
        updated = replace(self.live, state=(4, 124, 568))

        def late_read(connection, cancelled, *, live):
            cancelled.wait(1)
            return zoib_live.ModuleResult(live, self.data)

        with patch.object(zoib_live, "edit_module", return_value=zoib_live.ModuleResult(updated, None)) as edit, \
             patch.object(zoib_live, "refresh_modules", side_effect=late_read) as read:
            self.view._submit(change, "edit")
            self.wait_transfer()
            self.assertTrue(self.view.readback.isActive())
            self.view._retry_readback()
            self.assertTrue(self.view.busy)
            self.midi._disconnect()
            self.app.processEvents()
            self.view._retry_readback()
            edit.assert_called_once()
            read.assert_called_once()
        self.assertIsNone(self.editor.device_state)
        self.assertIsNone(self.view.live)
        self.assertFalse(self.view.busy)
        self.assertFalse(self.view.readback.isActive())
        self.assertTrue(self.view.awaiting_grid)
        self.assertFalse(self.editor.export_btn.isEnabled())
        self.assertFalse(self.editor.send_to_zoia.isEnabled())
        self.assertFalse(self.view.live_check.isEnabled())
        self.assertIn("Read From ZOIA", self.view.mode.text())

        # Available ports alone cannot complete the provisional document.
        self.midi.connection = Mock(input=object(), output=object(), clock_running=False, clock_error=None)
        self.window.send_patch_to_zoia = Mock()
        with patch.object(self.editor, "_build_patch_dict", return_value=self.data) as build, \
             patch("zoia_lib.interface.ZOIALibrarian_editor.QInputDialog.getText", return_value=("", False)):
            self.editor.export_patch()
            self.editor._send_to_zoia()
            build.assert_not_called()
        self.window.send_patch_to_zoia.assert_not_called()

    def test_worker_commits_only_acknowledged_edits(self):
        self.arm()
        with patch.object(zoib_live, "apply", return_value=self.live) as apply:
            self.view._edit("2.3", "3.1", 8250)
            self.assertEqual(self.editor.connections, [])
            self.wait_transfer()
            self.assertEqual(apply.call_args.kwargs["target"], (1, 20, 1))
            self.assertEqual(apply.call_args.kwargs["source"], (0, 12, 3))
            self.assertEqual(self.editor.connections[0]["strength_raw"], 8250)
            self.view.undo.click()
            self.wait_transfer()
            self.assertIsNone(apply.call_args.kwargs["new"])
            self.assertEqual(self.editor.connections, [])
        with patch.object(zoib_live, "apply", side_effect=RuntimeError("revision changed")):
            self.view._edit(None, "3.1", 99)
            self.wait_transfer()
        self.assertEqual(self.doc.values[None, "3.1"], 12345)
        self.assertFalse(self.view.live_check.isChecked())
        self.assertFalse(self.view.live_check.isEnabled())
        self.assertIn("revision changed", self.editor.statusBar().currentMessage())

    def test_old_worker_completion_after_reconnect_ignores_new_editor(self):
        self.arm()
        stale = replace(self.live, state=(4, 124, 568))

        def late_reply(connection, cancelled, **kwargs):
            cancelled.wait(1)
            return stale

        # Disconnect joins the thread, but its finished signal is still queued.
        with patch.object(zoib_live, "apply", side_effect=late_reply):
            self.view._edit(None, "3.1", 1024)
            old = self.midi.transfer
            self.midi._disconnect()
            self.assertIs(old.live_result, stale)

        self.midi.connection = Mock(input=object(), output=object(), clock_running=False, clock_error=None)
        self.midi.connection.receive.return_value = iter(())
        fresh = replace(self.live, state=(7, 201, 900))
        data = dict(self.data, zoib_state=fresh.state, zoib_connection_id=self.midi.connection_id)
        editor = PatchBuilderEditor(window=self.window, patch_dict=data, from_device=True)
        self.addCleanup(editor.close)
        view = editor.routing_editor
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes), \
             patch.object(zoib_live, "begin", return_value=fresh), \
             patch.object(editor, "editor_transfer_finished", wraps=editor.editor_transfer_finished) as finish:
            view.live_check.click()
            current = self.midi.transfer
            self.assertTrue(view.busy)
            self.assertTrue(current.wait(2000))
            self.app.processEvents()
            finish.assert_called_once_with(current)
        self.assertIsNone(self.midi.transfer)
        self.assertIsNone(self.midi.transfer_origin)
        self.assertFalse(view.busy)
        self.assertIs(view.live, fresh)
        self.assertEqual(editor.device_state, fresh.state)
        self.assertEqual(view.doc.values[None, "3.1"], 12345)
        self.assertFalse(view.doc.dirty)
        self.assertFalse(view.undo.isEnabled())

    def test_disconnect_cancels_live_without_local_commit(self):
        self.arm()
        def wait_for_cancel(connection, cancelled, **kwargs):
            cancelled.wait(1)
            raise RuntimeError("cancelled")
        with patch.object(zoib_live, "apply", side_effect=wait_for_cancel):
            self.view._edit(None, "3.1", 1024)
            self.midi._disconnect()
        self.assertFalse(self.view.busy)
        self.assertFalse(self.view.live_check.isChecked())
        self.assertEqual(self.doc.values[None, "3.1"], 12345)
