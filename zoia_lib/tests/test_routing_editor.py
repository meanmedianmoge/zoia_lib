from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QPoint, QPointF, QTimer, Qt
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtWidgets import QMenu
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QComboBox, QMainWindow, QMessageBox, QTreeWidget, QLineEdit

from zoia_lib.backend import zoib_live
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
                editor._pending_page_names = {1: "Voices"}
                editor._on_color_changed(0, ["Green"], 0)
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
        self.editor.selected_modules[2][1]["starred_params"] = {"cv_control"}
        with self.assertRaisesRegex(ValueError, "Unstar"):
            stage_options(self.editor, 2, {3: 1})
        change = stage_options(self.editor, 2, {0: 1})
        self.view._submit(change, "edit")
        self.assertTrue(self.doc.dirty)
        self.assertFalse(self.view.live_check.isEnabled())
        self.assertEqual(self.doc.values, self.doc.baseline)
        self.assertEqual(len(list(self.doc.differences())), 1)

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
        self.editor.routing_editor.tabs.setCurrentIndex(0)
        self.editor.selected_modules[2][1]["position"] = [15]
        self.editor.routing_editor.tabs.setCurrentWidget(self.editor.routing_editor.rack)
        self.assertIs(self.view, self.editor.routing_editor)
        self.assertFalse(self.doc.undo)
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
