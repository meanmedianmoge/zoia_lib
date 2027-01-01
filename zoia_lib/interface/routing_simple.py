"""Qt signal diagram with jack selection for the shared patch editor."""

from collections import defaultdict

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPainterPathStroker, QPen, QPolygonF
from PySide6.QtWidgets import (
    QGraphicsPathItem, QGraphicsRectItem, QGraphicsScene, QGraphicsView, QHBoxLayout,
    QComboBox, QLabel, QMenu, QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

from zoia_lib.interface.routing_document import gain

W, H = 132, 62
DX, DY = 178, 126


def components(nodes, edges):
    neighbors = defaultdict(set)
    for a, b in edges:
        neighbors[a].add(b)
        neighbors[b].add(a)
    remaining = set(nodes)
    while remaining:
        todo = [min(remaining)]
        group = set()
        while todo:
            n = todo.pop()
            if n in remaining:
                remaining.remove(n)
                group.add(n)
                todo.extend(neighbors[n] & remaining)
        yield group


def place(nodes, edges, outputs):
    """Layer connected groups left to right. Break cycles only for placement."""
    positions = {}
    row = 0
    groups = sorted(components(nodes, edges), key=lambda g: (not g & outputs, -len(g)))
    for group in groups:
        parents = {i: set() for i in group}
        fanout = defaultdict(int)
        for a, b in edges:
            if a in group and b in group and a != b:
                parents[b].add(a)
                fanout[a] += 1
        columns = {}
        spine = {}
        remaining = set(group)
        while remaining:
            # Prefer a cycle entry already reached from upstream.
            n = min(remaining, key=lambda i: (
                len(parents[i] & remaining), not parents[i] & columns.keys(), not fanout[i], fanout[i], i))
            upstream = parents[n] & columns.keys()
            columns[n] = 1 + max((columns[i] for i in upstream), default=-1)
            # Keep the shortest route to a physical output on the first row.
            prior = min((spine[i] for i in upstream), key=lambda path: (len(path), path), default=[])
            spine[n] = prior + [n]
            remaining.remove(n)
        end = max(group, key=lambda i: (i in outputs, columns[i], -i))
        main = set(spine[end])
        occupied = defaultdict(set)
        for branch in [main, *components(group - main, edges)]:
            lane = 0 if branch is main else 1
            for n in sorted(branch, key=lambda i: (columns[i], i)):
                level = lane
                while columns[n] in occupied[level]:
                    level += 1
                occupied[level].add(columns[n])
                positions[n] = (columns[n], row + level)
        row += len(occupied)
    return positions


def route(start, end, blocked, offset=0, spacing=DX):
    """Use the gutters between cells for detours and the space below for returns."""
    x, y = start
    u, v = end
    right, left = x + W, u
    middle = y + H / 2
    dest = v + H / 2 + offset
    if x == u and y == v:
        return [(right, middle), (right + 19, middle), (right + 19, y + H + 26),
                (x + W / 2, y + H + 26), (x + W / 2, y + H)]
    if y == v and x > u:
        return [(x + W / 2, y + H), (x + W / 2, y + H + 26),
                (u + W / 2 + offset, y + H + 26), (u + W / 2 + offset, v + H)]
    if x == u and not blocked:
        a, b = (y + H, v) if y < v else (y, v + H)
        return [(x + W / 2 + offset, a), (u + W / 2 + offset, b)]
    if x == u:
        side = x - 22
        return [(x, middle), (side, middle), (side, dest), (u, dest)]
    if y == v and not blocked:
        return [(right, dest), (left, dest)]
    if u - x == spacing:
        return [(right, middle), (right + 22, middle), (right + 22, dest), (left, dest)]
    track = y + H + 24 if v >= y else y - 24
    return [(right, middle), (right + 16, middle), (right + 16, track),
            (left - 16, track), (left - 16, dest), (left, dest)]


class Link(QGraphicsPathItem):
    def __init__(self, points, color, pairs, description):
        self.pairs = pairs
        points = [QPointF(*p) for p in points]
        path = QPainterPath(points[0])
        for a, b, c in zip(points, points[1:], points[2:]):
            before, after = a - b, c - b
            path.lineTo(b + before * min(.45, 9 / max(1, before.manhattanLength())))
            path.quadTo(b, b + after * min(.45, 9 / max(1, after.manhattanLength())))
        tip = points[-1]
        path.lineTo(tip)
        super().__init__(path)
        direction = (tip - points[-2]) / (tip - points[-2]).manhattanLength()
        base = tip - direction * 10
        side = QPointF(-direction.y(), direction.x()) * 5
        self.arrow = QPolygonF([tip, base + side, base - side])
        self.setPen(QPen(color, 2.6, Qt.SolidLine, Qt.RoundCap))
        self.setToolTip(description)
        self.setZValue(-1)

    def shape(self):
        return QPainterPathStroker(QPen(Qt.black, 13)).createStroke(self.path())

    def boundingRect(self):
        return self.path().boundingRect().adjusted(-7, -7, 7, 7)

    def paint(self, painter, option, widget=None):
        super().paint(painter, option, widget)
        painter.setPen(Qt.NoPen)
        painter.setBrush(self.pen().color())
        painter.drawPolygon(self.arrow)


class Block(QGraphicsRectItem):
    def __init__(self, number, name, detail, color, dark):
        super().__init__(0, 0, W, H)
        self.number, self.name, self.detail = number, name, detail
        self.color, self.dark = color, dark
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(f"Open {name} ({detail}) in Classic")

    def paint(self, painter, option, widget=None):
        painter.setBrush(QColor("#404750" if self.dark else "#ffffff"))
        painter.setPen(QPen(self.color if self.isUnderMouse() else QColor("#737b85"), 1))
        painter.drawRoundedRect(self.rect(), 5, 5)
        painter.fillRect(QRectF(6, 0, W - 12, 3), self.color)
        for text, size, top in [(self.name, 15, 9), (self.detail, 13, 32)]:
            font = painter.font()
            font.setPixelSize(size)
            font.setBold(top == 9)
            painter.setFont(font)
            painter.setPen(QColor("#f6f7fa" if self.dark else "#20252b"))
            painter.drawText(QRectF(4, top, W - 8, 22), Qt.AlignCenter,
                             painter.fontMetrics().elidedText(text, Qt.ElideRight, W - 10))


class Canvas(QGraphicsView):
    picked = Signal(int)
    cable_picked = Signal(object)
    hovered = Signal(str)

    def __init__(self):
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.setRenderHint(QPainter.Antialiasing)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setMouseTracking(True)
        self.auto_fit = True
        self.links = {}
        self.focus_item = None
        self.press = None

    def fit(self):
        self.auto_fit = True
        self.resetTransform()
        self.fitInView(self.sceneRect(), Qt.KeepAspectRatio)
        if self.transform().m11() > 1.3:
            self.resetTransform()
            self.scale(1.3, 1.3)
        self.centerOn(self.sceneRect().center())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.auto_fit:
            self.fit()

    def zoom(self, step):
        self.auto_fit = False
        factor = self.transform().m11()
        ratio = max(.08, min(3, factor * step)) / factor
        self.scale(ratio, ratio)

    def wheelEvent(self, event):
        if event.angleDelta().y() and not event.modifiers() & Qt.ShiftModifier:
            self.zoom(1.2 ** (event.angleDelta().y() / 120))
            event.accept()
        else:
            super().wheelEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.press = event.position().toPoint()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        item = self.itemAt(event.position().toPoint())
        if event.button() == Qt.LeftButton and self.press is not None:
            click = (event.position().toPoint() - self.press).manhattanLength() < 5
            self.press = None
            if click and isinstance(item, Block):
                self.picked.emit(item.number)
            elif click and isinstance(item, Link):
                self.cable_picked.emit(item.pairs)

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        if not event.buttons():
            self.highlight(self.itemAt(event.position().toPoint()))

    def leaveEvent(self, event):
        self.highlight(None)
        super().leaveEvent(event)

    def highlight(self, item):
        if not isinstance(item, (Block, Link)):
            item = None
        if self.focus_item is item:
            return
        self.focus_item = item
        self.hovered.emit(item.toolTip().replace("\n", "    ") if item else "")
        for edge, link in self.links.items():
            active = link is item or isinstance(item, Block) and item.number in edge[:2]
            link.setOpacity(1 if active or item is None else .16)
            link.setZValue(-.5 if active else -1)
        self.viewport().update()


class SimpleRouting(QWidget):
    module_selected = Signal(int)
    pair_selected = Signal(object, object)

    def __init__(self, panel):
        super().__init__()
        self.doc = panel.doc
        self.editor = panel.editor
        layout = QVBoxLayout(self)
        self.canvas = Canvas()
        self.canvas.setAccessibleName("Signal diagram")
        self.canvas.picked.connect(self._pick_module)
        self.canvas.cable_picked.connect(self._pick_cable)
        self.canvas.hovered.connect(self._hint)
        self.blocks = {}
        self.links = self.canvas.links
        self.info = QLabel()
        self.info.setTextFormat(Qt.PlainText)
        self.info.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        bar = QHBoxLayout()
        bar.addWidget(self.info, 1)
        self.connections = QPushButton("Connections")
        self.connections.setCheckable(True)
        self.connections.setToolTip("Select an output and input, including modules without cables.")
        bar.addWidget(self.connections)
        self.audio_only = QPushButton("Audio Only")
        self.modulation_only = QPushButton("Modulation Only")
        self.filters = {self.audio_only: "Audio Only", self.modulation_only: "Modulation Only"}
        for button, name in self.filters.items():
            button.setCheckable(True)
            button.setToolTip(f"Fit the diagram to {name.lower()}. Click again to show all routes.")
            button.clicked.connect(self._filter_changed)
            bar.addWidget(button)
        for name, action in (("−", lambda: self.canvas.zoom(.8)), ("+", lambda: self.canvas.zoom(1.25)),
                             ("Fit", self.canvas.fit)):
            button = QPushButton(name)
            button.setFixedWidth(48 if name == "Fit" else 32)
            button.clicked.connect(action)
            bar.addWidget(button)
        layout.addLayout(bar)
        self.ports = QWidget()
        selectors = QHBoxLayout(self.ports)
        selectors.setContentsMargins(0, 0, 0, 0)
        self.output, self.input = QComboBox(), QComboBox()
        for box, name in ((self.output, "Output"), (self.input, "Input")):
            box.setAccessibleName(name)
            box.setPlaceholderText("Select " + name.lower() + "…")
            box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            selectors.addWidget(box, 1)
        self.ports.hide()
        layout.addWidget(self.ports)
        self.connections.toggled.connect(self.ports.setVisible)
        self.connections.toggled.connect(self._toggle_connections)
        self.output.activated.connect(self._choose_output)
        self.input.activated.connect(self._choose_input)
        layout.addWidget(self.canvas, 1)
        self.positions = None

    def _allowed(self, key):
        signal = self.doc.points[key].signal
        return not (self.audio_only.isChecked() and signal != "audio"
                    or self.modulation_only.isChecked() and signal != "cv")

    def _toggle_connections(self, enabled):
        if not enabled:
            self._highlight_pair(None)
        self.pair_selected.emit(None, None)
        self._hint("")

    def sync_ports(self, source, target):
        """Refresh only on selection changes, never dispatch edits while drawing."""
        if not self.connections.isChecked():
            return
        if source not in self.doc.outputs or not self._allowed(source):
            source = None
        for box, keys, current in ((self.output, self.doc.outputs, source),
                                   (self.input, self.doc.inputs, target)):
            box.clear()
            for key in keys:
                if self._allowed(key) and (box is self.output or not source or self.doc.compatible(source, key)):
                    box.addItem(self.doc.label(key), key)
            box.setCurrentIndex(box.findData(current) if current else -1)
        self._highlight_pair((self.output.currentData(), self.input.currentData()))

    def _highlight_pair(self, pair):
        for link in self.links.values():
            pen = link.pen()
            pen.setWidthF(5 if pair in link.pairs else 2.6)
            link.setPen(pen)

    def _choose_output(self, index):
        source = self.output.itemData(index)
        target = self.input.currentData()
        self.pair_selected.emit(source, target if self.doc.compatible(source, target) else None)

    def _choose_input(self, index):
        self.pair_selected.emit(self.output.currentData(), self.input.itemData(index))

    def _pick_module(self, index):
        if not self.connections.isChecked():
            self.module_selected.emit(index)
            return
        menu = QMenu(self)
        choices = {}
        for box, title, select in ((self.output, "Output", self._choose_output),
                                   (self.input, "Input", self._choose_input)):
            for i in range(box.count()):
                point = self.doc.points[box.itemData(i)]
                if point.module == index:
                    action = menu.addAction(f"{title} · {point.label}")
                    choices[action] = select, i
        if choices:
            choice = choices.get(menu.exec(self.cursor().pos()))
            if choice:
                select, i = choice
                select(i)
        menu.deleteLater()

    def _pick_cable(self, pairs):
        if len(pairs) == 1:
            pair = pairs[0]
        else:
            menu = QMenu(self)
            choices = {menu.addAction(f"{self.doc.label(a)} → {self.doc.label(b)}   {gain(self.doc.values[a, b])}"):
                       (a, b) for a, b in pairs}
            pair = choices.get(menu.exec(self.cursor().pos()))
            menu.deleteLater()
            if not pair:
                return
        self.connections.setChecked(True)
        self.pair_selected.emit(*pair)

    def _hint(self, text):
        hint = "Choose jacks above or click a module. Click a cable to edit it."
        self.info.setText(text or (hint if self.connections.isChecked() else self.summary))

    def _filter_changed(self):
        for button, name in self.filters.items():
            if button is not self.sender():
                button.setChecked(False)
            button.setText("Show All" if button.isChecked() else name)
        self.canvas.auto_fit = True
        if self.connections.isChecked():
            self.pair_selected.emit(None, None)
        self.refresh()

    def refresh(self):
        modulation_only = self.modulation_only.isChecked()
        audio_only = self.audio_only.isChecked()
        # Classify by the full jack layout, even if the filter hides every output.
        # Audio sinks stay orange, while audio-to-CV converters follow their output.
        ports = defaultdict(set)
        for point in self.doc.points.values():
            ports[point.module].add(point.kind)
        audio_modules = {n for n, kinds in ports.items() if "audio_out" in kinds
                         or ("audio_in" in kinds and "cv_out" not in kinds)}
        routes = defaultdict(list)
        unresolved = 0
        for wire in self.doc.connections:
            a, b = wire["source"], wire["destination"]
            if not self.doc.compatible(a, b):
                unresolved += 1
                continue
            src, dst = self.doc.points[a], self.doc.points[b]
            if (modulation_only and src.signal != "cv") or (audio_only and src.signal != "audio"):
                continue
            routes[src.module, dst.module, src.signal].append((a, b))

        self.summary = "Click a cable to edit it. Click a module to open Classic. Scroll to zoom, drag to pan."
        if unresolved:
            self.summary = f"Unresolved connections in Tracker: {unresolved}"
        self._hint("")
        scene = self.canvas.scene()
        self.canvas.focus_item = None
        self.links.clear()
        self.blocks.clear()
        scene.clear()
        dark = self.editor.palette().window().color().lightness() < 128
        self.canvas.setBackgroundBrush(QColor("#292e34" if dark else "#f1f3f5"))
        colors = {"audio": QColor("#ffb148" if dark else "#be5600"),
                  "cv": QColor("#55d6cf" if dark else "#007877")}
        audio = {(a, b) for a, b, signal in routes if signal == "audio"}
        cv = {(a, b) for a, b, signal in routes if signal == "cv"}
        # Both endpoints belong in the filtered lane, regardless of block color.
        audio_nodes = {n for edge in audio for n in edge}
        if not audio_only:
            audio_nodes &= audio_modules
        cv_nodes = {n for edge in audio | cv for n in edge} - audio_nodes
        outputs = {b for a, b in audio} - {a for a, b in audio}
        grid = place(audio_nodes, audio, outputs)
        targets = {b for a, b in cv} - {a for a, b in cv} if modulation_only else {
            a for a, b in cv if b in audio_nodes}
        mod = place(cv_nodes, cv, targets)
        spacing = DX + 92 if modulation_only else DX
        bottom = (1 + max((y for x, y in grid.values()), default=-1)) * DY
        grid.update({n: (x, y + bottom // DY) for n, (x, y) in mod.items()})
        occupied = set(grid.values())
        for title, y, signal, nodes in (("Audio path", 0, "audio", audio_nodes),
                                        ("Modulation", bottom, "cv", cv_nodes)):
            if nodes:
                label = scene.addSimpleText(title)
                label.setBrush(colors[signal])
                font = label.font()
                font.setBold(True)
                font.setPixelSize(16)
                label.setFont(font)
                label.setPos(0, y - 30)
        if not grid:
            message = "No audio paths" if audio_only else "No resolved connections"
            if modulation_only:
                message = "No modulation paths"
            scene.addSimpleText(message).setBrush(colors["cv" if modulation_only else "audio"])
        for number, (col, row) in grid.items():
            editor = self.editor
            mid, cfg = editor.selected_modules[number]
            page = "Panel" if "panel_key" in cfg else f"P{cfg.get('page', 0) + 1}"
            block = Block(number, editor._module_display_name(mid, cfg), f"{page}   #{number}",
                          colors["audio" if number in audio_modules else "cv"], dark)
            self.blocks[number] = block
            scene.addItem(block)
            block.setPos(col * spacing, row * DY)
        incoming = defaultdict(list)
        bottom_inputs = defaultdict(list)
        for edge in routes:
            a, b, signal = edge
            x, y = grid[a]
            u, v = grid[b]
            # Approach audio modules from below when a control has a clear path.
            if (signal == "cv" and y > v and x < u and b in audio_nodes
                    and all((i, y) not in occupied for i in range(x + 1, u + 1))
                    and all((u, i) not in occupied for i in range(v + 1, y))):
                bottom_inputs[b].append(edge)
            else:
                incoming[b].append(edge)
        # Match incoming arrows to source height so parallel branches don't cross.
        for edges in incoming.values():
            edges.sort(key=lambda e: grid[e[0]][1])
        for edges in bottom_inputs.values():
            edges.sort(key=lambda e: grid[e[0]][1])
        labels = []
        for edge, pairs in routes.items():
            a, b, signal = edge
            x, y = grid[a]
            u, v = grid[b]
            blocked = any((i, y) in occupied for i in range(x + 1, u)) if y == v else any(
                (x, i) in occupied for i in range(min(y, v) + 1, max(y, v)))
            if edge in bottom_inputs[b]:
                entries = bottom_inputs[b]
                cx = u * spacing + W * (entries.index(edge) + 1) / (len(entries) + 1)
                cy = y * DY + H / 2
                points = [(x * spacing + W, cy), (cx, cy), (cx, v * DY + H)]
            else:
                entries = incoming[b]
                offset = (entries.index(edge) - (len(entries) - 1) / 2) * min(14, 42 / len(entries))
                points = route((x * spacing, y * DY), (u * spacing, v * DY), blocked, offset, spacing)
            if modulation_only or edge in bottom_inputs[b]:
                labels.append((points, pairs, colors[signal]))
            description = "\n".join(f"{self.doc.label(s)} → {self.doc.label(t)}   {gain(self.doc.values[s, t])}"
                                    for s, t in pairs)
            link = Link(points, colors[signal], pairs, description)
            self.links[edge] = link
            scene.addItem(link)
        # Check label clearance against all cables, regardless of patch file order.
        for points, pairs, color in labels:
            self._label_target(points, pairs, color)
        self.canvas.setSceneRect(scene.itemsBoundingRect().adjusted(-32, -24, 32, 30))
        if grid != self.positions or self.canvas.auto_fit:
            self.canvas.fit()
        self.positions = grid

    def _label_target(self, points, pairs, color):
        """Label the longest clear horizontal run, keeping all jack names in the tooltip."""
        runs = [(abs(x2 - x1), min(x1, x2), y1)
                for (x1, y1), (x2, y2) in zip(points, points[1:]) if y1 == y2]
        length, x, y = max(runs, default=(0, 0, 0))
        if length < 60:
            return
        scene = self.canvas.scene()
        text = scene.addSimpleText(", ".join(dict.fromkeys(self.doc.points[t].label for _, t in pairs)))
        text.setBrush(color)
        font = text.font()
        font.setPixelSize(15)
        text.setFont(font)
        bounds = text.boundingRect()
        if bounds.width() + 36 <= length:
            for top in (y - bounds.height() - 8, y + 8):
                text.setPos(x + 18, top)
                if not text.collidingItems():
                    return
        scene.removeItem(text)
