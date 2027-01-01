"""Shared Qt patch editor views and live editing controls."""

from copy import deepcopy
from dataclasses import replace
from functools import partial
from pathlib import Path

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSignalBlocker, QTimer, Qt
from PySide6.QtGui import QColor, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication, QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout,
    QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu, QMessageBox, QPushButton,
    QSlider, QTabWidget, QTableView, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout, QWidget,
)

from zoia_lib.backend import zoib_live
from zoia_lib.backend.zoib_layouts import matching_layouts
from zoia_lib.interface.routing_document import (
    Change, ModuleChange, PageChange, ParameterChange, ReorderChange, RoutingDocument, StarChange, gain,
)
from zoia_lib.interface.routing_options import COLORS, OptionChange, fields, stage_options
from zoia_lib.interface.routing_rack import RackTab
from zoia_lib.interface.routing_simple import SimpleRouting


LOCAL_HISTORY = (ModuleChange, OptionChange, PageChange, ParameterChange, ReorderChange, StarChange)


def button(text, callback):
    result = QPushButton(text)
    result.setObjectName("editor_btn")
    result.clicked.connect(callback)
    return result


def tree(*headers):
    widget = QTreeWidget()
    widget.setColumnCount(len(headers))
    widget.setHeaderLabels(headers)
    widget.setRootIsDecorated(False)
    widget.setUniformRowHeights(True)
    widget.setSelectionMode(QAbstractItemView.SingleSelection)
    widget.header().setStretchLastSection(False)
    for i in range(len(headers)):
        mode = QHeaderView.Stretch if i < len(headers) - 1 else QHeaderView.ResizeToContents
        widget.header().setSectionResizeMode(i, mode)
    return widget


def row(widget, key, *columns):
    item = QTreeWidgetItem(list(columns))
    item.setData(0, Qt.UserRole, key)
    for index, text in enumerate(columns):
        item.setToolTip(index, text)
    widget.addTopLevelItem(item)
    return item


class AddModuleDialog(QDialog):
    def __init__(self, panel, page, *, position=None):
        super().__init__(panel)
        self.setWindowTitle("Add Module")
        self.resize(420, 460)
        self.panel = panel
        self.doc = panel.doc
        self.position = position
        self.live = bool(panel.live)
        layout = QVBoxLayout(self)
        self.search = QLineEdit(placeholderText="Search modules or categories")
        self.search.setClearButtonEnabled(True)
        layout.addWidget(self.search)
        self.list = tree("Module", "Category")
        editor = panel.editor
        stock = (editor.patch_dict or {}).get("zoib_stock_types") if self.live else None
        for mid, mod in editor.module_index.items():
            if mid.startswith("zoib:"):
                if int(mid.split(":")[1]) not in editor.zoib_layouts:
                    continue
                category = "Custom"
            elif "euro" in mod["name"].lower() or (stock is not None and int(mid) not in stock):
                continue
            else:
                category = mod.get("category", "")
            item = row(self.list, mid, mod["name"], category)
            item.setToolTip(0, editor._module_tooltip(mid))
        for i, entry in enumerate(editor.supermodules):
            name = entry.get("name") or f"Supermodule {i + 1}"
            item = row(self.list, f"super:{i}", name, "Supermodules")
            item.setToolTip(0, editor._supermodule_tooltip(entry, name))
        self.list.sortItems(0, Qt.AscendingOrder)
        layout.addWidget(self.list)
        self.page = QComboBox()
        for i, name in enumerate(panel.doc.pages[:64]):
            self.page.addItem(f"{i + 1}  {name}", i)
        if self.page.count() < 64:
            self.page.addItem(f"New page ({self.page.count() + 1})", self.page.count())
        self.page.setCurrentIndex(max(0, self.page.findData(page)))
        self.page.setEnabled(position is None)
        form = QFormLayout()
        form.addRow("Page", self.page)
        self.preview = QLabel()
        form.addRow(self.preview)
        layout.addLayout(form)
        if self.live:
            layout.addWidget(QLabel("Live additions clear both undo histories."))
        buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.add = buttons.addButton("Add to ZOIA" if self.live else "Add Module", QDialogButtonBox.AcceptRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.list.itemActivated.connect(lambda *_: self.add.click())
        self.search.textChanged.connect(self._filter)
        self.list.currentItemChanged.connect(self._preview)
        self.page.currentIndexChanged.connect(self._preview)
        self._filter("")
        self.add.setDefault(True)
        self.search.setFocus()

    def _filter(self, text):
        first = None
        for i in range(self.list.topLevelItemCount()):
            item = self.list.topLevelItem(i)
            hidden = text.strip().casefold() not in f"{item.text(0)} {item.text(1)}".casefold()
            item.setHidden(hidden)
            if not hidden and first is None:
                first = item
        if self.list.currentItem() is first:
            self._preview()
        else:
            self.list.setCurrentItem(first)

    def _preview(self):
        item = self.list.currentItem()
        self.change = None
        message = "No matching modules"
        if item:
            try:
                mid = item.data(0, Qt.UserRole)
                self.change = self.doc.add_module(mid, self.page.currentData(), self.live,
                                                  position=self.position)
                if self.live and self.change.preset:
                    self.doc.request(self.panel.live, self.change)
                r, c = divmod(self.change.location[1], 8)
                placement = "First free position" if self.position is None else "Selected cell"
                message = f"{placement} · Row {r + 1}, column {c + 1}"
                if mid.startswith("super:"):
                    message += f" · {len(self.change.members)} modules"
                elif mid in self.panel.editor.module_overrides:
                    message += " · Classic override"
            except ValueError as error:
                self.change = None
                message = str(error)
        self.preview.setText(message)
        self.add.setEnabled(self.change is not None)


class ModuleOptionsDialog(QDialog):
    def __init__(self, panel, index):
        super().__init__(panel)
        self.setWindowTitle("Module Options")
        self.setMinimumWidth(370)
        self.editor = panel.editor
        self.live = panel.live
        self.index = index
        mid, config = self.editor.selected_modules[index]
        layout = QVBoxLayout(self)
        heading = QLabel(panel.doc.labels[index])
        heading.setTextFormat(Qt.PlainText)
        layout.addWidget(heading)
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        layout.addLayout(form)
        self.color = QComboBox()
        for i, name in enumerate(COLORS):
            self.color.addItem(name)
            self.color.setItemData(i, QColor(self.editor._get_color_hex(name)), Qt.DecorationRole)
        self.color.setCurrentText(config.get("color", "Blue"))
        self.color.setEnabled(not self.live or bool(self.live.features & zoib_live.COLOR))
        form.addRow("Color", self.color)
        self.choices = []
        for name, values, current in fields(self.editor.module_index, mid, config):
            combo = QComboBox()
            combo.addItems([str(value) for value in values])
            combo.setCurrentIndex(current)
            label = QLabel(name.replace("_", " "))
            label.setTextFormat(Qt.PlainText)
            form.addRow(label, combo)
            self.choices.append(combo)
        self.message = QLabel()
        self.message.setWordWrap(True)
        self.message.setTextFormat(Qt.PlainText)
        layout.addWidget(self.message)
        if self.live:
            layout.addWidget(QLabel("Applying to ZOIA clears both undo histories."))
        buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.apply = buttons.addButton("Apply to ZOIA" if self.live else "Apply", QDialogButtonBox.AcceptRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        for combo in [self.color, *self.choices]:
            combo.currentIndexChanged.connect(self._preview)
        self._preview()
        self.apply.setDefault(True)

    def _preview(self):
        self.change = None
        message = ("This ZoiB version cannot change colors live."
                   if not self.color.isEnabled() else "")
        try:
            options = {i: combo.currentIndex() for i, combo in enumerate(self.choices)}
            change = stage_options(self.editor, self.index, options, self.color.currentText(), self.live)
            if change:
                a, b = change.before, change.after
                old = self.editor._module_span_length(a, change.mid)
                new = self.editor._module_span_length(b, change.mid)
                if old != new:
                    message = f"Pads used: {old} → {new}."
                start = self.editor._module_start_position(b)
                if (b.get("page", 0), start) != change.location:
                    r, c = divmod(start, 8)
                    message += f" Moves to page {b['page'] + 1}, row {r + 1}, column {c + 1}."
                if change.wires:
                    message += " Cables will follow the matching jacks."
                if change.mid == "4" and b.get("size_of_saveable_data", 0) < a.get("size_of_saveable_data", 0):
                    message += " Reducing the sequence removes saved step data."
                self.change = change
        except ValueError as error:
            message = str(error)
        self.message.setText(message.strip())
        self.apply.setEnabled(self.change is not None)


class Matrix(QAbstractTableModel):
    """Large patches need only paint visible intersections."""

    def __init__(self, doc, parent):
        super().__init__(parent)
        self.doc = doc
        self.rows, self.columns = [], []

    def filter(self, signal, search):
        def include(key):
            return (self.doc.points[key].signal == signal
                    and (not search or search.casefold() in self.doc.label(key).casefold()))
        self.beginResetModel()
        self.rows = [k for k in self.doc.outputs if self.doc.points[k].signal == signal]
        self.columns = [k for k in self.doc.inputs if include(k)]
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.columns)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role not in (Qt.DisplayRole, Qt.ToolTipRole):
            return None
        horizontal = orientation == Qt.Horizontal
        keys = self.columns if horizontal else self.rows
        if not 0 <= section < len(keys):
            return None
        label = self.doc.label(keys[section])
        return label.replace(" · ", "\n") if horizontal and role == Qt.DisplayRole else label

    def pair(self, index):
        return self.rows[index.row()], self.columns[index.column()]

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        pair = self.pair(index)
        if role == Qt.DisplayRole:
            value = self.doc.values.get(pair)
            return gain(value) if value is not None else "+"
        if role == Qt.ToolTipRole:
            return " → ".join(map(self.doc.label, pair))
        if role == Qt.TextAlignmentRole:
            return Qt.AlignCenter
        if role == Qt.BackgroundRole and pair in self.doc.values:
            tint = self.parent().palette().highlight().color()
            tint.setAlpha(55)
            return tint
        if role == Qt.FontRole and pair in self.doc.values:
            font = self.parent().font()
            font.setBold(True)
            return font
        return None


class Control(QWidget):
    """One MIDI transaction per completed drag or numeric edit."""

    def __init__(self, knob, commit):
        super().__init__()
        self.knob = knob
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(0, 65535 if knob else 11200)
        self.slider.setSingleStep(64 if knob else 10)
        self.slider.setPageStep(3277 if knob else 100)
        self.slider.setTracking(False)
        self.spin = QDoubleSpinBox()
        self.spin.setDecimals(5 if knob else 2)
        self.spin.setRange(0 if knob else -100, 1 if knob else 12)
        self.spin.setSingleStep(.01 if knob else .1)
        if not knob:
            self.spin.setSuffix(" dB")
        self.spin.setKeyboardTracking(False)
        self.display = QLabel()
        self.display.setMinimumWidth(85)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.slider, 1)
        layout.addWidget(self.spin)
        layout.addWidget(self.display)
        self.slider.sliderMoved.connect(self._show)
        self.slider.valueChanged.connect(lambda raw: self._commit(raw, commit))
        self.spin.valueChanged.connect(lambda v: self._commit(
            round(v * 65535) if knob else round(v * 100) + 10000, commit
        ))

    def _show(self, raw):
        with QSignalBlocker(self.spin):
            self.spin.setValue(raw / 65535 if self.knob else raw / 100 - 100)

    def _commit(self, raw, callback):
        self.set_raw(raw)
        callback(raw)

    def set_raw(self, raw):
        with QSignalBlocker(self.slider):
            self.slider.setValue(raw)
        self._show(raw)


class RoutingEditor(QWidget):
    def __init__(self, editor):
        super().__init__(editor)
        self.setObjectName("routing_editor")
        self.editor = editor
        self.doc = RoutingDocument(
            editor.selected_modules, editor.connections, editor.module_index,
            layouts=editor.zoib_layouts, metadata=editor.patch_dict,
            module_name=editor._module_display_name,
            point_name=editor._patch_point_label, prepare_modules=editor._prepare_routing_modules,
        )
        self.classic = editor.builder
        self._classic_snapshot = None
        self.midi = getattr(editor.window, "live_editor", None)
        self.live = None
        self.pending = None
        self.busy = False
        self.awaiting_grid = False
        self.readback = QTimer(self)
        self.readback.setSingleShot(True)
        self.readback.setInterval(2500)
        self.readback.timeout.connect(self._retry_readback)
        self.default_gain = 10000
        self.source = self.target = None
        self._drawing = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        bar = QHBoxLayout()
        self.live_check = QCheckBox("Live edits (ZoiB)")
        self.live_check.toggled.connect(self._toggle_live)
        self.mode = QLabel()
        self.mode.setWordWrap(True)
        self.review = button("Review Changes", self._review)
        self.undo = button("Undo", self._undo)
        self.redo = button("Redo", self._redo)
        for key, callback in ((QKeySequence.Undo, self._undo), (QKeySequence.Redo, self._redo)):
            shortcut = QShortcut(key, self)
            shortcut.setContext(Qt.WidgetWithChildrenShortcut)
            shortcut.activated.connect(callback)
        bar.addWidget(self.live_check)
        bar.addWidget(self.mode, 1)
        for widget in (self.review, self.undo, self.redo, *editor.patch_actions):
            bar.addWidget(widget)
        actions = QPushButton("Modules")
        menu = QMenu(actions)
        actions.setMenu(menu)
        self.add_module = menu.addAction("Add Module…", self._add_module)
        self.options = menu.addAction("Module Options…", self._edit_options)
        self.remove_module = menu.addAction("Remove Module…", self._remove_module)
        menu.aboutToShow.connect(self._label_module_actions)
        bar.addWidget(actions)
        layout.addLayout(bar)
        self.module = QComboBox()
        self.module.setMinimumContentsLength(16)
        self.module.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.module.setAccessibleName("Patch module")
        self.module.setToolTip("Go to module")
        self.module.activated.connect(self._go_to_module)
        self.tabs = QTabWidget()
        self.tabs.setUsesScrollButtons(False)
        self.tabs.setElideMode(Qt.ElideRight)
        self.tabs.tabBar().setExpanding(True)
        layout.addWidget(self.tabs, 1)
        self.tabs.addTab(self.classic, "Classic")
        self.routing = QTabWidget()
        self.routing.setAccessibleName("Routing view")
        self.simple = SimpleRouting(self)
        self.simple.module_selected.connect(self._open_classic_module)
        self.simple.pair_selected.connect(self._block_selection)
        self.tabs.addTab(self.simple, "Block")
        self._matrix()
        self._tracker()
        self.rack = RackTab(self)
        self.tabs.addTab(self.rack, "Rack")
        self.copied_module = None
        self._pad_selected = False
        self.pads = editor.create_page_layout(self._pad)
        self.tabs.addTab(self.pads, "Pads")
        self.tabs.addTab(self.routing, "Routing")
        self.routing.currentChanged.connect(self._routing_changed)
        self.tabs.currentChanged.connect(self._tab_changed)

        selected = self.selected = QGroupBox("Selection")
        form = self.context = QFormLayout(selected)
        self.route = QLabel()
        self.route.setTextFormat(Qt.PlainText)
        self.route.setWordWrap(True)
        self.connect_button = button("Connect", self._toggle_wire)
        self.read_cv = button("Read CV", self._sample_cv)
        self.read_cv.setToolTip("Read the selected input’s incoming CV before adding its base value.")
        self.strength = Control(False, self._gain)
        self.knob = Control(True, lambda raw: self._edit(None, self.target, raw))
        connection = QHBoxLayout()
        connection.addWidget(self.route, 1)
        connection.addWidget(self.read_cv)
        connection.addWidget(self.connect_button)
        form.addRow(connection)
        form.addRow("Connection strength", self.strength)
        form.addRow("Base value", self.knob)
        layout.addWidget(selected)

        if self.midi:
            self.midi.disconnected.connect(self._disconnected)
        first = next((w for w in editor.connections
                      if self.doc.compatible(w["source"], w["destination"])), None)
        if first:
            self.source, self.target = first["source"], first["destination"]
        elif self.doc.inputs:
            self.target = next((k for k in self.doc.inputs if (None, k) in self.doc.values),
                               self.doc.inputs[0])
        elif self.doc.outputs:
            self.source = self.doc.outputs[0]
        self._populate_selectors(0)
        self._follow(self.target or self.source)
        self._refresh()

    def _label_module_actions(self):
        label = self.module.currentText().replace("&", "&&")
        self.options.setText(f"Options for {label}…" if label else "Module Options…")
        self.remove_module.setText(f"Remove {label}…" if label else "Remove Module…")

    def _block_selection(self, source, target):
        self.source, self.target = source, target
        self._follow(target or source)
        self._selection()

    def _open_classic_module(self, index):
        self._focus_module(index)
        self.tabs.setCurrentWidget(self.classic)

    def _routing_changed(self, _index):
        if self.tabs.currentWidget() is self.routing:
            self._tab_changed(self.tabs.currentIndex())

    def _inspect(self, item):
        if not item or self.busy:
            return
        self.source, self.target = item.data(0, Qt.UserRole)
        self._refresh()

    def show_live_details(self, index, parameters, connections, options):
        # Classic's native property widgets write immediately. Use acknowledged
        # edits and the same selection as the other tabs while live.
        form = QFormLayout()
        parameters.addLayout(form)
        mid, config = self.editor.selected_modules[index]
        details = tree("Patch point / cable", "Value")
        for key, point in self.doc.points.items():
            if point.module != index:
                continue
            output = point.kind.endswith("_out")
            raw = self.doc.values.get((None, key))
            if raw is not None:
                control = Control(True, partial(self._edit, None, key))
                control.set_raw(raw)
                control.setObjectName(key)
                control.slider.setAccessibleName(point.label)
                meta = self.editor._param_display_meta(mid, point.name, config.get("options"))
                if meta.get("unit"):
                    control.display.setText(self.editor._format_param_display(raw / 65535, meta))
                if self.live.features & zoib_live.SAMPLE_CV and self.live.ports.get(point.address) == "cv_in":
                    control.layout().addWidget(button("Read CV", partial(self._read_classic_cv, key)))
                form.addRow(point.label, control)
            item = row(details, (key if output else None, None if output else key),
                       point.label, "Output" if output else "Input")
            if key == (self.target or self.source):
                details.setCurrentItem(item)
        for wire in self.editor.connections:
            pair = wire["source"], wire["destination"]
            if self.doc.compatible(*pair) and any(self.doc.points[k].module == index for k in pair):
                item = row(details, pair, " → ".join(map(self.doc.label, pair)), gain(self.doc.values[pair]))
                if pair == (self.source, self.target):
                    details.setCurrentItem(item)
        if not form.rowCount():
            parameters.addWidget(QLabel("No editable parameters for this module."))
        details.currentItemChanged.connect(self._inspect)
        connections.addWidget(details)
        if self.target in self.doc.inputs:
            sources = QComboBox()
            sources.setAccessibleName("Compatible source")
            sources.addItem("Select a source…", None)
            for key in self.doc.outputs:
                if self.doc.compatible(key, self.target):
                    sources.addItem(self.doc.label(key), key)
            sources.setCurrentIndex(max(0, sources.findData(self.source)))
            sources.activated.connect(lambda i: self._classic_source(sources.itemData(i)))
            connections.addWidget(sources)
        options.addWidget(button("Module Options…", self._edit_options))

    def _read_classic_cv(self, key):
        self.source, self.target = None, key
        self._selection()
        self._sample_cv()

    def _classic_source(self, key):
        self.source = key
        self._selection()

    def add_from_classic(self, mid):
        page = self.editor.selected_modules[self.module.currentIndex()][1].get("page", 0) if self.module.count() else 0
        dialog = AddModuleDialog(self, page)
        for i in range(dialog.list.topLevelItemCount()):
            item = dialog.list.topLevelItem(i)
            if item.data(0, Qt.UserRole) == mid:
                dialog.list.setCurrentItem(item)
                if dialog.exec() and dialog.change and self.live:
                    self._submit(dialog.change, "edit")
                break
        else:
            self.editor.statusBar().showMessage("This module cannot be added live.")
        dialog.deleteLater()

    def classic_selected(self, index):
        if self.tabs.currentIndex() == 0 and index in self.doc.labels and not self._drawing:
            self._focus_module(index)
            self._selection()

    def classic_parameter(self, index, name, value):
        """Use routing history without reconstructing the slider during its signal."""
        if (self.live or self.busy or self.tabs.currentWidget() is not self.classic
                or not 0 <= index < len(self.doc.ids)):
            return False
        self._sync_classic()
        try:
            change = self.doc.change_parameter(index, name, round(value * 65535))
        except ValueError as error:
            self.editor.statusBar().showMessage(str(error), 4500)
            return False
        if change:
            self.doc.commit(change)
            self._classic_snapshot = deepcopy(self._classic_data())
            if isinstance(change, Change):
                self.source, self.target = None, change.target
            self._selection()
            self._mode()
        return True

    def classic_star(self, index, name, **edit):
        if self.tabs.currentWidget() is not self.classic or not 0 <= index < len(self.doc.ids):
            return
        if self.live or self.busy:
            self.editor.sync_star_controls(index, name)
            return
        self._sync_classic()
        try:
            change = self.doc.change_star(index, name, **edit)
        except ValueError as error:
            self.editor.statusBar().showMessage(str(error), 4500)
            self.editor.sync_star_controls(index, name)
            return
        if change:
            self._submit(change, "edit")

    def classic_changed(self):
        """Accept an explicit external builder update after its writes finish."""
        if self.tabs.currentWidget() is self.classic and not self._drawing:
            self._sync_classic()

    def classic_gain(self, row, raw):
        if self.live or self.busy or not 0 <= row < len(self.editor.connections):
            return
        self._sync_classic()
        if change := self.doc.change_gain(row, raw):
            self._submit(change, "edit")

    def classic_insert_modules(self, index, modules, wires=()):
        if self.busy or self.live:
            return
        self._sync_classic()
        self._submit(self.doc.insert_modules(index, modules, wires), "edit")

    def classic_reorder(self, order):
        if self.busy or self.live:
            return
        self._sync_classic()
        if change := self.doc.reorder_modules(order):
            # Qt has moved the list items, but the document still has the old rows.
            modules = self.editor.selected_list
            rows = [modules.row(item) for item in modules.selectedItems()]
            if len(rows) > 1:
                rows.sort(key=lambda row: row != modules.currentRow())
                change = replace(change, selected_ids=tuple(self.doc.ids[change.order[row]] for row in rows))
            self._submit(change, "edit")

    def classic_remove_modules(self, rows):
        if self.busy or self.live:
            return
        self._sync_classic()
        self._submit(self.doc.remove_modules(rows), "edit")

    def classic_add_wire(self, source, target, raw):
        if self.busy or self.live:
            return
        self._sync_classic()
        if (source, target) not in self.doc.values:
            # Classic has already validated these jacks against the file layout.
            self._edit(source, target, raw, classic_add=True)

    def classic_remove_wire(self, row):
        if self.busy or self.live or not 0 <= row < len(self.editor.connections):
            return
        self._sync_classic()
        self._submit(self.doc.remove_wire(row), "edit")

    def classic_options(self, index, changes, *, color=None, reset=False):
        if (self.busy or self.live or self.tabs.currentWidget() is not self.classic
                or not 0 <= index < len(self.editor.selected_modules)):
            return False
        try:
            change = stage_options(self.editor, index, changes, color=color, reset=reset)
        except ValueError as error:
            if self.editor.selected_modules[index][0].startswith("zoib:"):
                QMessageBox.warning(self.editor, "Cannot Change Option", str(error))
            else:
                self.editor.statusBar().showMessage(str(error), 5000)
            return False
        if change:
            self._sync_classic()
            self._submit(change, "edit")
        return True

    def _classic_data(self):
        return self.editor.selected_modules, self.editor.connections

    def _sync_classic(self):
        if self._classic_snapshot is None or self.live or self._classic_snapshot == self._classic_data():
            return
        self.editor.device_state = None
        self.doc.reset()
        self.rack.view.reset_modules()
        self._populate_selectors(self.current_page)
        self.source = self.target = None
        index = self.editor.selected_list.currentRow()
        if self.doc.labels:
            self._focus_module(index if index in self.doc.labels else 0)
        self._classic_snapshot = deepcopy(self._classic_data())
        self._selection()
        self._mode()

    def _draw_classic(self):
        editor = self.editor
        index = self.module.currentIndex()
        if editor.selected_list.currentRow() != index:
            with QSignalBlocker(editor.selected_list):
                editor.selected_list.setCurrentRow(index)
        editor.current_module_index = index
        editor._refresh_current_details()
        self._classic_snapshot = None if self.live else deepcopy(self._classic_data())

    def _populate_selectors(self, page):
        self.module.clear()
        for index, label in self.doc.labels.items():
            self.module.addItem(label, index)
        self.remove_module.setEnabled(bool(self.doc.labels))
        self.options.setEnabled(bool(self.doc.labels))
        self.current_page = max(0, min(page, len(self.doc.pages) - 1))
        with QSignalBlocker(self.from_box), QSignalBlocker(self.to_box):
            self.from_box.clear()
            self.to_box.clear()
            for key in self.doc.outputs:
                self.from_box.addItem(self.doc.label(key), key)

    def _focus_module(self, index):
        self.module.setCurrentIndex(index)
        inputs = [k for k in self.doc.inputs if self.doc.points[k].module == index]
        self.target = next((k for k in inputs if (None, k) in self.doc.values), inputs[0] if inputs else None)
        self.source = None
        if self.target is None:
            self.source = next((k for k in self.doc.outputs if self.doc.points[k].module == index), None)

    def _follow(self, key):
        if key:
            self.module.setCurrentIndex(int(key.split(".")[0]))

    def _go_to_module(self, index):
        if index < 0:
            return
        self._focus_module(index)
        self._selection()
        if self.tabs.currentWidget() is self.rack:
            self.rack.show_module(index)
            return
        self._tab_changed(self.tabs.currentIndex())

    def module_context_menu(self, index, global_pos):
        if self.busy or index not in self.doc.labels:
            return
        live = self.live
        config = self.editor.selected_modules[index][1]
        menu = QMenu(self)
        options = menu.addAction("Module Options…")
        remove = menu.addAction("Remove Module…")
        copy_module = menu.addAction("Copy Module")
        copy_module.setEnabled("panel_key" not in config)
        if live and "panel_key" in config:
            options.setEnabled(False)
            remove.setEnabled(False)
            menu.addAction("Panel modules require Async mode").setEnabled(False)
        action = menu.exec(global_pos)
        menu.deleteLater()
        # A deferred hardware readback can replace or reorder modules while the menu is open.
        if (not action or self.busy or live is not self.live or index not in self.doc.labels
                or self.editor.selected_modules[index][1] is not config):
            return
        if action is options:
            self._edit_options_for(index)
        elif action is remove:
            self._remove_module_at(index)
        elif action is copy_module:
            self.copied_module = deepcopy(self.editor.selected_modules[index])
            self.editor.statusBar().showMessage(
                "Module copied. Right-click an empty pad or Rack space to paste.", 4500)

    def _edit_options(self):
        self._edit_options_for(self.module.currentIndex())

    def _edit_options_for(self, index):
        if index < 0 or self.busy:
            return
        dialog = ModuleOptionsDialog(self, index)
        if dialog.exec() and dialog.change and dialog.live is self.live:
            self._submit(dialog.change, "edit")
        dialog.deleteLater()

    def _add_module(self):
        page = self.current_page
        if self.tabs.currentWidget() is not self.pads and self.module.currentIndex() >= 0:
            page = self.editor.selected_modules[self.module.currentIndex()][1].get("page", 0)
        self._choose_module(page)

    def page_button(self, page, *, rack=False):
        def choose():
            if rack:
                # A local insertion clears the graphics scene, including this button.
                # Let Qt finish dispatching the proxy's mouse release first.
                QTimer.singleShot(0, self, partial(self._choose_module, page))
            else:
                self._choose_module(page)

        control = button("Add Module…", choose)
        control.setAccessibleName(f"Add module to page {page + 1}")
        return control

    def add_context_menu(self, page, global_pos, position=None):
        if self.busy:
            return
        live = self.live
        menu = QMenu(self)
        add = menu.addAction("Add Module…")
        paste = menu.addAction("Paste Module")
        paste.setEnabled(self.copied_module is not None)
        if live:
            paste.setToolTip("Copies options, color and knob values. Cables, names, stars and saved data are omitted.")
            menu.setToolTipsVisible(True)
        action = menu.exec(global_pos)
        menu.deleteLater()
        if not action or self.busy or live is not self.live:
            return
        if action is add:
            self._choose_module(page, position)
        elif action is paste and self.copied_module:
            mid, config = self.copied_module
            try:
                change = self.doc.add_module(mid, page, bool(live), position=position, copied_config=config)
            except ValueError as error:
                self.editor.statusBar().showMessage(str(error), 5000)
                return
            self._submit(change, "edit")

    def _choose_module(self, page, position=None):
        if self.busy or not 0 <= page < min(64, len(self.doc.pages) + int(bool(self.live))):
            return
        live = self.live
        dialog = AddModuleDialog(self, page, position=position)
        if dialog.exec() and dialog.change and live is self.live:
            self._submit(dialog.change, "edit")
        dialog.deleteLater()

    def _remove_module(self):
        self._remove_module_at(self.module.currentIndex())

    def _remove_module_at(self, index):
        if index < 0 or self.busy:
            return
        change = self.doc.remove_module(index)
        live = self.live
        if live and "panel_key" in change.module[1]:
            QMessageBox.information(self, "Remove Module", "Panel modules can only be removed offline.")
            return
        count = len(change.cables)
        message = f"Remove {self.doc.labels[index]}?"
        if count:
            message += f"\n\nThis also removes {count} connected cable{'s' if count != 1 else ''}."
        if live:
            message += "\n\nThis edits ZOIA immediately and clears both undo histories."
        if QMessageBox.question(self, "Remove Module", message, QMessageBox.Yes | QMessageBox.Cancel,
                                QMessageBox.Cancel) == QMessageBox.Yes and live is self.live:
            self._submit(change, "edit")

    def edit_pages(self, operation, *args):
        if self.live or self.busy:
            return
        self._sync_classic()
        if change := operation(self.doc, *args):
            self._submit(change, "edit")

    def move_module(self, index, page, positions):
        self._sync_classic()
        mid, cfg = self.editor.selected_modules[index]
        if isinstance(cfg.get("position"), int):
            cfg = dict(cfg, position=[cfg["position"]])
        after = deepcopy(cfg)
        after["position"] = positions if len(cfg["position"]) > 1 else [min(positions)]
        after["page"] = page
        self._submit(OptionChange(index, mid, deepcopy(cfg), after, (), (), 0), "edit")

    def _matrix(self):
        page = self.matrix_page = QWidget()
        layout = QVBoxLayout(page)
        bar = QHBoxLayout()
        self.signal = QComboBox()
        self.signal.addItems(["CV", "Audio"])
        self.filter = QLineEdit(placeholderText="Filter destination columns")
        bar.addWidget(self.signal)
        bar.addWidget(self.filter, 1)
        layout.addLayout(bar)
        self.table = QTableView()
        self.matrix = Matrix(self.doc, self.table)
        self.table.setModel(self.matrix)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.horizontalHeader().setDefaultSectionSize(155)
        self.table.horizontalHeader().setMinimumHeight(48)
        self.table.verticalHeader().setMaximumWidth(260)
        self.table.clicked.connect(self._matrix_click)
        self.table.activated.connect(self._matrix_activate)
        self.table.selectionModel().currentChanged.connect(self._matrix_select)
        self.signal.currentIndexChanged.connect(self._refresh)
        self.filter.textChanged.connect(self._refresh)
        self.new_gain = QDoubleSpinBox()
        self.new_gain.setRange(-100, 12)
        self.new_gain.setSuffix(" dB")
        self.new_gain.setSingleStep(.1)
        self.new_gain.setKeyboardTracking(False)
        self.new_gain.valueChanged.connect(self._default_changed)
        bar.addWidget(QLabel("New connections"))
        bar.addWidget(self.new_gain)
        layout.addWidget(QLabel("Click + to connect an output (row) to an input (column)."))
        layout.addWidget(self.table, 1)
        self.routing.addTab(page, "Matrix")

    def _tracker(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        self.tracker = tree("Source", "Destination", "Signal", "Strength")
        self.tracker.currentItemChanged.connect(self._track)
        layout.addWidget(self.tracker)
        bar = QHBoxLayout()
        self.from_box, self.to_box = QComboBox(), QComboBox()
        for combo in (self.from_box, self.to_box):
            combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(15)
        bar.addWidget(QLabel("From"))
        bar.addWidget(self.from_box, 1)
        bar.addWidget(QLabel("To"))
        bar.addWidget(self.to_box, 1)
        self.from_box.currentIndexChanged.connect(self._tracker_source)
        self.to_box.currentIndexChanged.connect(self._tracker_target)
        layout.addLayout(bar)
        self.routing.addTab(page, "Tracker")

    def _tab_changed(self, _index):
        self._pad_selected = False
        page = self.tabs.currentWidget()
        if page is not self.classic:
            self._sync_classic()
            self._classic_snapshot = None
            if self.editor.page_layout_window:
                self.editor.page_layout_window.close()
        point = self.doc.points.get(self.target) or self.doc.points.get(self.source)
        if point:
            if page is self.pads and point.address[0] < len(self.doc.pages):
                self.current_page = point.address[0]
            elif page is self.routing:
                with QSignalBlocker(self.signal):
                    self.signal.setCurrentText(point.signal.upper() if point.signal == "cv" else "Audio")
        self._refresh()
        if point and self.tabs.currentWidget() is self.rack:
            self.rack.view.show_point(point.key)

    def _pad(self, page, position, module):
        if page < len(self.doc.pages):
            self.current_page = page
        self._pad_selected = module is not None
        if module is None:
            self._selection()
            return
        key = next((p.key for p in self.doc.points.values()
                    if p.module == module and p.cell == position), None)
        if key is None:
            self._focus_module(module)
            self._selection()
            return
        self._follow(key)
        if key in self.doc.outputs:
            self.source = key
            if not self.doc.compatible(key, self.target):
                self.target = None
        else:
            self.target = key
            if not self.doc.compatible(self.source, key):
                self.source = None
        self._selection()

    def _draw_matrix(self):
        signal = self.signal.currentText().lower()
        if getattr(self, "_matrix_filter", None) != (signal, self.filter.text()):
            self._matrix_filter = signal, self.filter.text()
            self.matrix.filter(*self._matrix_filter)
        else:
            self.table.viewport().update()
        if self.source in self.matrix.rows and self.target in self.matrix.columns:
            index = self.matrix.index(self.matrix.rows.index(self.source), self.matrix.columns.index(self.target))
            self.table.setCurrentIndex(index)
        else:
            self.table.setCurrentIndex(QModelIndex())

    def _matrix_select(self, index):
        if not self._drawing and index.isValid():
            self.source, self.target = self.matrix.pair(index)
            self._follow(self.target)
            self._selection()

    def _matrix_click(self, index):
        if not index.isValid() or self.busy:
            return
        self._matrix_select(index)
        self._connect_selected()

    def _matrix_activate(self, index):
        if not self.busy:
            self._matrix_click(index)

    def _track(self, item):
        if self._drawing or not item:
            return
        self.source, self.target = item.data(0, Qt.UserRole)
        self._follow(self.target)
        self._draw_combos()
        self._selection()

    def _draw_tracker(self):
        self.tracker.clear()
        for w in self.editor.connections:
            a, b = w["source"], w["destination"]
            ok = self.doc.compatible(a, b)
            item = row(self.tracker, (a, b), self.doc.label(a), self.doc.label(b),
                       self.doc.points[a].signal.upper() if ok else "Unresolved",
                       gain(self.doc.values[a, b]))
            if (a, b) == (self.source, self.target):
                self.tracker.setCurrentItem(item)
        self._draw_combos()

    def _draw_combos(self):
        with QSignalBlocker(self.from_box), QSignalBlocker(self.to_box):
            self.from_box.setCurrentIndex(self.from_box.findData(self.source))
            self.to_box.clear()
            for key in self.doc.inputs:
                if self.doc.compatible(self.source, key):
                    self.to_box.addItem(self.doc.label(key), key)
            self.to_box.setCurrentIndex(self.to_box.findData(self.target))

    def _tracker_source(self):
        self.source = self.from_box.currentData()
        self._follow(self.source)
        if not self.doc.compatible(self.source, self.target):
            self.target = None
        self._refresh()

    def _tracker_target(self):
        self.target = self.to_box.currentData()
        self._follow(self.target)
        self._refresh()

    def _refresh(self):
        self._drawing = True
        try:
            page = self.tabs.currentWidget()
            if page is self.classic:
                self._draw_classic()
            elif page is self.rack:
                self.rack.refresh()
            elif page is self.simple:
                self.simple.refresh()
            elif page is self.routing:
                if self.routing.currentWidget() is self.matrix_page:
                    self._draw_matrix()
                else:
                    self._draw_tracker()
            else:
                self.pads.refresh()
        finally:
            self._drawing = False
        self._selection()
        self._mode()

    def _selection(self):
        pair = self.source, self.target
        point = self.doc.points.get(self.target)
        self.read_cv.setVisible(bool(self.live and self.live.features & zoib_live.SAMPLE_CV
                                     and point and point.kind == "cv_in"
                                     and self.live.ports.get(point.address) == "cv_in"))
        valid = self.doc.compatible(*pair)
        existing = valid and pair in self.doc.values
        labels = [self.doc.label(key) for key in pair if key]
        self.route.setText(" → ".join(labels) or "Select a patch point")
        self.connect_button.setEnabled(valid)
        self.connect_button.setText("Disconnect" if existing else "Connect")
        self.strength.setEnabled(valid)
        self.strength.set_raw(self.doc.values[pair] if existing else self.default_gain)
        self.strength.display.setText("" if existing else "New cable" if valid else "")
        value = self.doc.values.get((None, self.target))
        self.knob.setEnabled(value is not None)
        self.knob.set_raw(value or 0)
        display = ""
        if value is not None:
            p = self.doc.points[self.target]
            mod_id, cfg = self.editor.selected_modules[p.module]
            meta = self.editor._param_display_meta(mod_id, p.name, cfg.get("options"))
            if meta.get("unit"):
                display = self.editor._format_param_display(value / 65535, meta)
        self.knob.display.setText(display)
        page = self.tabs.currentWidget()
        if page is self.pads:
            for key, button in self.pads.panel_buttons.items():
                button.setChecked(key in pair)
        classic = page is self.classic
        if page is self.simple:
            self.simple.sync_ports(*pair)
            valid = valid and self.simple.connections.isChecked() and pair == (
                self.simple.output.currentData(), self.simple.input.currentData())
        cable_visible = valid
        knob_visible = value is not None and page is self.pads
        self.context.setRowVisible(self.knob, knob_visible)
        self.context.setRowVisible(self.strength, cable_visible)
        self.connect_button.setVisible(cable_visible)
        if not cable_visible and point:
            self.route.setText(self.doc.label(self.target))
        show_cv = not classic and not self.read_cv.isHidden() and page is not self.routing
        contextual = self._pad_selected if page is self.pads else (not classic or self.live)
        self.selected.setVisible(bool(contextual and (cable_visible or knob_visible or (show_cv and page is not self.simple))))

    def _connect_selected(self):
        if self.doc.compatible(self.source, self.target) and (self.source, self.target) not in self.doc.values:
            self._toggle_wire()

    def _toggle_wire(self):
        value = None if (self.source, self.target) in self.doc.values else self.default_gain
        self._edit(self.source, self.target, value)

    def _gain(self, raw):
        if not self.doc.compatible(self.source, self.target):
            return
        if (self.source, self.target) in self.doc.values:
            self._edit(self.source, self.target, raw)
        else:
            self.new_gain.setValue(raw / 100 - 100)

    def _default_changed(self, db):
        self.default_gain = round(db * 100) + 10000
        self._selection()

    def _edit(self, source, target, value, *, classic_add=False):
        change = self.doc.change(source, target, value, classic_add=classic_add)
        if change:
            self._submit(change, "edit")

    def _undo(self):
        self._sync_classic()
        if change := self.doc.undo_change():
            self._submit(change, "undo")

    def _redo(self):
        self._sync_classic()
        if change := self.doc.redo_change():
            self._submit(change, "redo")

    def _submit(self, change, action):
        if self.busy:
            return
        if self.live:
            if action != "edit" and isinstance(change, LOCAL_HISTORY):
                self.editor.statusBar().showMessage("Switch to Async to undo or redo local module changes.")
                return
            try:
                request = self.doc.request(self.live, change)
            except ValueError as error:
                self.editor.statusBar().showMessage(str(error))
                self._selection()
                return
            self.pending = change, action
            self._start(request)
        else:
            self._commit(change, action)

    def _commit(self, change, action):
        previous = self.doc.points
        self.doc.commit(change, action)
        if isinstance(change, PageChange):
            self.current_page = min(self.current_page, len(self.doc.pages) - 1)
            if self.tabs.currentWidget() is self.pads:
                self.pads.sync_pages()
            elif self.tabs.currentWidget() is self.rack:
                self.rack.refresh()
            window = self.editor.page_layout_window
            if window and window.isVisible():
                window.centralWidget().sync_pages()
            self._mode()
            return
        if isinstance(change, StarChange):
            if self.tabs.currentWidget() is self.classic:
                self.editor.sync_star_controls(change.index, change.name)
                self._classic_snapshot = deepcopy(self._classic_data())
            self._mode()
            return
        if isinstance(change, ReorderChange):
            # The initial rowsMoved signal comes from the already reordered list.
            if action == "edit":
                row = self.editor.selected_list.currentRow()
                self._modules_changed(row if row >= 0 else None, list_moved=True)
            elif change.selected_ids:
                rows = {identity: row for row, identity in enumerate(self.doc.ids)}
                focus, *others = (rows[identity] for identity in change.selected_ids)
                self._modules_changed(focus, also_select=others)
            else:
                row = self.module.currentIndex()
                self._modules_changed(change.order.index(row) if row >= 0 else None)
            return
        if isinstance(change, (OptionChange, ParameterChange)):
            self._modules_changed(change.index, previous)
            return
        if isinstance(change, ModuleChange):
            self._modules_changed(change.index if change.insert else None)
            return
        if self.live:
            self.doc.mark_synced()
        if self.doc.points is not previous:
            self._modules_changed(self.module.currentData(), previous)
            return
        if change.source or not self.doc.compatible(self.source, change.target):
            self.source = change.source
        self.target = change.target
        if self.live or self.tabs.currentWidget() is not self.classic or change.source is None:
            self._follow(change.target)
        self._refresh()

    def _modules_changed(self, focus=None, previous=None, *, list_moved=False, also_select=()):
        editor = self.editor
        pair = self.source, self.target
        self.source = self.target = None
        editor.clear_module_details()
        if not list_moved:
            with QSignalBlocker(editor.selected_list):
                editor.selected_list.clear()
                for mid, config in editor.selected_modules:
                    editor.selected_list.addItem(editor._build_selected_list_item(mid, config))
                if focus is not None:
                    editor.selected_list.setCurrentRow(focus)
                for row in also_select:
                    editor.selected_list.item(row).setSelected(True)
        editor.current_module_index = focus
        self.rack.view.reset_modules()
        page = editor.selected_modules[focus][1].get("page", 0) if focus is not None else self.current_page
        self._populate_selectors(page)
        if focus is not None:
            self._focus_module(focus)
            # Keep the selected cable or knob when its native jacks survived.
            if previous:
                by_address = {p.address: p for p in self.doc.points.values()}
                points = [by_address.get(previous[k].address) if k in previous else None for k in pair]
                if any(p and p.module == focus for p in points):
                    self.source, self.target = (p.key if p else None for p in points)
        self._matrix_filter = self.signal.currentText().lower(), self.filter.text()
        self.matrix.filter(*self._matrix_filter)
        self._tab_changed(self.tabs.currentIndex())
        self.editor._refresh_page_layout_view()
        if focus is not None and self.tabs.currentWidget() is self.rack:
            self.rack.show_module(focus)

    def _load_live_modules(self, result, change):
        # Native insertions can reorder the patch or use different module defaults.
        editor = self.editor
        if change is None:
            index = self.module.currentIndex()
            location = None
            if index >= 0:
                config = editor.selected_modules[index][1]
                location = config["page"], editor._module_start_position(config)
        else:
            location = change.destination if isinstance(change, OptionChange) else change.location
        document = result.document
        document["zoib_connection_id"] = editor.patch_dict["zoib_connection_id"]
        editor.patch_dict = document
        editor.zoib_catalog = document.get("zoib_catalog", {})
        editor.zoib_layouts = matching_layouts(editor.zoib_catalog, document["modules"])
        editor.connections[:] = document["connections"]
        self.doc.layouts = editor.zoib_layouts
        self.doc.metadata = document
        self.doc.load_pages()
        editor.selected_modules.clear()
        with QSignalBlocker(editor.selected_list):
            editor.selected_list.clear()
            editor._load_patch_modules()
        previous = self.doc.points if change is None or isinstance(change, OptionChange) else None
        self.doc.reset()
        focus = None
        if change is None or isinstance(change, OptionChange) or change.insert:
            focus = next((i for i, (_, config) in enumerate(editor.selected_modules)
                          if "panel_key" not in config and
                          (config["page"], editor._module_start_position(config)) == location), None)
        self._modules_changed(focus, previous)

    def _mode(self):
        for control, history in ((self.undo, self.doc.undo), (self.redo, self.doc.redo)):
            local = bool(self.live and history and isinstance(history[-1], LOCAL_HISTORY))
            control.setEnabled(bool(history) and not local)
            control.setToolTip("Switch to Async to revisit local module edits." if local else "")
        editor = self.editor
        editor.selected_list.setDragDropMode(QAbstractItemView.NoDragDrop if self.live else QAbstractItemView.InternalMove)
        editor.selected_list.setContextMenuPolicy(Qt.NoContextMenu if self.live else Qt.CustomContextMenu)
        editor.selected_list.setSelectionMode(QAbstractItemView.SingleSelection if self.live else QAbstractItemView.ExtendedSelection)
        dirty = self.doc.dirty
        self.review.setVisible(dirty)
        self.review.setEnabled(dirty)
        available = bool(self.midi and self.midi.has_patch_connection and editor.device_state
                         and editor.patch_dict.get("zoib_connection_id") == self.midi.connection_id)
        self.live_check.setEnabled(available and not dirty)
        editor.send_to_zoia.setEnabled(not self.live and not self.awaiting_grid)
        editor.export_btn.setEnabled(not self.awaiting_grid)
        if self.awaiting_grid:
            message = ("Live edits active. Return to the ZOIA grid to refresh module defaults and enable export."
                       if self.live else "Incomplete module data. Use Read From ZOIA on the grid before exporting.")
        elif self.live:
            message = f"Live on slot {self.live.state[0]:03d}. Use Save on ZOIA to keep edits."
        elif dirty:
            count = sum(1 for _ in self.doc.differences())
            message = f"Async · {count} local change{'s' if count != 1 else ''}. Export or send the whole patch."
        elif available:
            message = f"Async · Slot {editor.device_state[0]:03d}. Changes stay in the editor."
        else:
            message = "Offline"
        self.live_check.setVisible(bool(self.live or available))
        self.mode.setToolTip(message)
        status = message.partition(". ")[0]
        if self.live and not self.awaiting_grid:
            status += " · Save on ZOIA"
        self.mode.setText(message if self.awaiting_grid else status)

    def _review(self):
        dialog = QMessageBox(self)
        dialog.setWindowTitle("Review Changes")
        changes = list(self.doc.differences())
        dialog.setTextFormat(Qt.PlainText)
        dialog.setText("Local changes")
        dialog.setInformativeText("\n".join(changes[:8]))
        if len(changes) > 8:
            dialog.setDetailedText("\n".join(changes))
        discard = dialog.addButton("Discard Changes…", QMessageBox.DestructiveRole)
        dialog.setDefaultButton(dialog.addButton(QMessageBox.Close))
        dialog.exec()
        if dialog.clickedButton() == discard and QMessageBox.question(
            self, "Discard Changes", "Discard the listed edits and clear the editor’s undo history?",
            QMessageBox.Discard | QMessageBox.Cancel, QMessageBox.Cancel,
        ) == QMessageBox.Discard:
            self.doc.discard()
            self._modules_changed()

    def review_send(self):
        if self.live or self.busy or self.awaiting_grid:
            return False
        if not self.midi or not self.midi.has_patch_connection:
            QMessageBox.information(self, "Send to ZOIA", "Connect both MIDI ports in the Live Editor tab first.")
            return False
        if not self.midi._ready_for_patch_transfer():
            self.editor.statusBar().showMessage("Another MIDI transfer is in progress.")
            return False
        return True

    def upload_started(self):
        if self.midi.transfer_origin is self.editor and self.midi.transfer:
            self._busy(True)

    def _toggle_live(self, checked):
        if not checked:
            self.stop_live()
            return
        self._sync_classic()
        state = self.editor.device_state
        if not state:
            self.stop_live()
            return
        if self.editor.page_layout_window:
            self.editor.page_layout_window.close()
        answer = QMessageBox.question(
            self, "Start Live Editing",
            f"Edit the active patch in slot {state[0]:03d}?\n\n"
            "Librarian will back up the patch first. Each edit changes the sound on ZOIA. "
            "Changing cables clears the pedal’s undo history. Module and option edits clear both undo histories. "
            "Start on the grid. You can browse lists while editing. Return to the grid to refresh "
            "module defaults. Use Save on ZOIA to keep changes.",
            QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel,
        )
        if answer != QMessageBox.Yes or self.editor.device_state != state:
            self.stop_live()
            return
        directory = Path(self.editor.window.path) / "Editor" / "MIDI Backups"
        self._start(partial(zoib_live.begin, state=state, directory=directory))

    def _sample_cv(self):
        target = self.doc.points[self.target].address
        self._start(partial(zoib_live.sample, live=self.live, target=target))

    def _start(self, request):
        if self.midi.edit_live(request, self.editor):
            self._busy(True)
        else:
            self.pending = None
            self.stop_live()
            self.editor.statusBar().showMessage("Check both MIDI ports and wait for other transfers to finish.")
            self._selection()

    def _busy(self, busy):
        self.busy = busy
        self.editor.centralWidget().setEnabled(not busy)

    def _retry_readback(self):
        if not self.live or not self.awaiting_grid:
            return
        if (self.busy or self.midi.transfer or QApplication.activeModalWidget()
                or QApplication.mouseButtons() or not self.isVisible()):
            self.readback.start()
            return
        self._start(partial(zoib_live.refresh_modules, live=self.live))

    def stop_live(self):
        self.readback.stop()
        if self.awaiting_grid:
            self.editor.device_state = None
        self.live = None
        if self.tabs.currentIndex() == 0:
            self._draw_classic()
        if self.tabs.currentWidget() is self.pads:
            self.pads.refresh()
        elif self.tabs.currentWidget() is self.rack:
            self.rack.refresh()
        self._selection()
        with QSignalBlocker(self.live_check):
            self.live_check.setChecked(False)
        self._mode()

    def _disconnected(self):
        self.editor.device_state = None
        self.pending = None
        self._busy(False)
        self.stop_live()
        self._selection()
        self.editor.statusBar().showMessage("MIDI disconnected. Reopen the active patch before editing live.")

    def transfer_finished(self, worker):
        if not self.busy:
            return
        self._busy(False)
        if worker.upload:
            if worker.sent or worker.error:
                self.editor.device_state = None
            if worker.sent:
                self.doc.mark_synced()
            self._mode()
            return
        pending, self.pending = self.pending, None
        if worker.error or worker.live_result is None:
            self.editor.device_state = None
            self.stop_live()
            self._selection()
            self.editor.statusBar().showMessage(
                f"Live editing stopped. {worker.error or 'No reply.'} Check ZOIA and read the patch again."
            )
            return
        if isinstance(worker.live_result, zoib_live.Reading):
            value = worker.live_result
            self.editor.statusBar().showMessage(
                f"{self.doc.label(self.target)}   Incoming CV: {value.signal:+.5f}   Base: {value.base:.5f}"
            )
            return
        result = worker.live_result
        self.live = result.live if isinstance(result, zoib_live.ModuleResult) else result
        self.editor.device_state = self.live.state
        if isinstance(result, zoib_live.ModuleResult):
            self.awaiting_grid = result.document is None
            self.readback.stop()
            if self.awaiting_grid:
                # The graph already confirmed the edit. Stage its visible effect
                # until the pedal can provide native order and defaults.
                if pending:
                    change, _ = pending
                    previous = self.doc.points if isinstance(change, OptionChange) else None
                    self.doc.commit(change)
                    self.doc.reset()
                    focus = change.index if isinstance(change, OptionChange) or change.insert else None
                    self._modules_changed(focus, previous)
                self._mode()
                self.readback.start()
                return
            self._load_live_modules(result, pending[0] if pending else None)
        elif pending:
            self._commit(*pending)
        else:
            self._refresh()
        if self.awaiting_grid:
            self.readback.start()
        self.editor.statusBar().showMessage(f"Live on slot {self.live.state[0]:03d}. Backup: {self.live.backup}")
