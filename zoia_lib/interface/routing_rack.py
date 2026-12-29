"""Qt modular rack for the patch editor."""

from collections import defaultdict
from math import ceil, cos, radians, sin

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor, QLinearGradient, QPainter, QPainterPath, QPainterPathStroker, QPen, QRadialGradient,
)
from PySide6.QtWidgets import (
    QComboBox, QDoubleSpinBox, QGraphicsEllipseItem, QGraphicsPathItem, QGraphicsRectItem,
    QGraphicsScene, QGraphicsView, QHBoxLayout, QLabel, QMenu, QVBoxLayout, QWidget,
)

from zoia_lib.interface.drag_scroll import DragScroll
from zoia_lib.interface.routing_document import gain


HEIGHT = 352
GAP = 4
RAIL = 26


def caption(painter, rect, text, color, size=11, bold=False, align=Qt.AlignCenter):
    font = painter.font()
    font.setPixelSize(size)
    font.setBold(bold)
    painter.setFont(font)
    painter.setPen(color)
    painter.drawText(rect, align, painter.fontMetrics().elidedText(text, Qt.ElideRight, int(rect.width())))


def circle(painter, center, radius, fill, edge=Qt.NoPen):
    painter.setBrush(fill)
    painter.setPen(edge)
    painter.drawEllipse(center, radius, radius)


def path_between(start, end):
    path = QPainterPath(start)
    dx = end.x() - start.x()
    drop = min(140, 52 + abs(dx) * .14)
    bottom = max(start.y(), end.y()) + drop
    # Pull the lead off the column of sockets directly below each plug.
    bend = 70 if abs(dx) < 45 else min(95, abs(dx) * .22)
    left = bend if abs(dx) < 45 or dx > 0 else -bend
    right = bend if abs(dx) < 45 else -left
    path.cubicTo(start.x() + left, bottom, end.x() + right, bottom, end.x(), end.y())
    return path


class Panel(QGraphicsRectItem):
    def __init__(self, rack, number, points):
        self.rack = rack
        self.number = number
        editor = rack.doc.editor
        mid, cfg = editor.selected_modules[number]
        self.name = editor._module_display_name(mid, cfg)
        self.kind = editor._module_type_label(mid, cfg)
        self.color = QColor(editor._get_color_hex(cfg.get("color", "Blue")))
        self.page = 127 if "panel_key" in cfg else cfg.get("page", 0)
        self.start = editor._module_start_position(cfg)
        knobs = [p for p in points if (None, p.key) in rack.doc.values]
        inputs = [p for p in points if p.kind.endswith("_in")]
        outputs = [p for p in points if p.kind.endswith("_out")]
        # Allow two rows per bank. Widen dense modules so labels never overlap.
        cols = max(2, ceil(max(len(knobs), len(inputs), len(outputs)) / 2))
        if len(knobs) > cols and len(inputs) > cols and len(outputs) > cols:
            cols = max(cols, min(len(inputs), len(outputs)))
        width = 28 + cols * 82
        super().__init__(0, 0, width, HEIGHT)
        self.setToolTip(f"{rack.doc.labels[number]}  ({self.kind})\n"
                        "Drag the title to reorder the rack or move the module to another page.")
        self.banks = []
        self.controls = []
        groups = [(label, group, space) for label, group, space in
                  (("", knobs, 74), ("IN", inputs, 48), ("OUT", outputs, 48)) if group]
        extra = (HEIGHT - 56 - sum(ceil(len(g) / cols) * h for _, g, h in groups)) / max(1, len(groups))
        y = 44
        for label, group, space in groups:
            rows = ceil(len(group) / cols)
            height = rows * space + extra
            if label:
                self.banks.append((label, y, height))
            per_row = ceil(len(group) / rows)
            for j, point in enumerate(group):
                line, col = divmod(j, per_row)
                count = min(per_row, len(group) - line * per_row)
                margin = 21 if label else 2
                cell = (width - margin - 3) / count
                pos = QPointF(margin + cell * (col + .5), y + extra / 2 + space * (line + .5))
                if label:
                    pos.setY(pos.y() + 5)
                control = Part(rack, point, not label, min(112, cell - 2))
                self.controls.append((control, pos))
                (rack.jacks if label else rack.knobs)[point.key] = control
                rack.scene().addItem(control)
            y += height

    def place(self, x, y):
        self.setPos(x, y)
        for part, offset in self.controls:
            part.setPos(self.pos() + offset)

    def paint(self, painter, option, widget=None):
        dark = self.rack.dark()
        ink = QColor("#f2f3f5" if dark else "#23282e")
        width = self.rect().width()
        body = QLinearGradient(0, 0, width, 0)
        body.setColorAt(0, QColor("#4a4f57" if dark else "#d9dce0"))
        body.setColorAt(.48, QColor("#535862" if dark else "#f2f3f5"))
        body.setColorAt(1, QColor("#41474f" if dark else "#d4d7da"))
        painter.fillRect(self.rect(), body)
        painter.setPen(QPen(QColor("#191b20"), 1))
        painter.drawRect(self.rect())
        painter.fillRect(QRectF(1, 1, width - 2, 4), self.color)
        for x in (9, width - 9):
            for y in (14, HEIGHT - 7):
                circle(painter, QPointF(x, y), 3.3, QColor("#a1a6ab"), QColor("#282c31"))
                painter.drawLine(QPointF(x - 2, y + 1), QPointF(x + 2, y - 1))
        caption(painter, QRectF(16, 6, width - 32, 20), self.name, ink, 14, True)
        subtitle = f"#{self.number}  ·  {self.kind}" if self.name != self.kind else f"#{self.number}"
        caption(painter, QRectF(10, 24, width - 20, 16), subtitle, ink, 11)
        for label, y, height in self.banks:
            output = label == "OUT"
            band = QRectF(4, y + 1, width - 8, height - 2)
            painter.fillRect(band, QColor("#272b30") if output else QColor(255, 255, 255, 30))
            painter.save()
            painter.translate(13, band.center().y())
            painter.rotate(-90)
            caption(painter, QRectF(-21, -8, 42, 16), label, QColor("white") if output else ink, 10, True)
            painter.restore()
        if not self.controls:
            caption(painter, self.rect(), "No known jacks", ink)


class Part(QGraphicsEllipseItem):
    """One parameter dial or patch socket. The editor owns the actual value."""

    def __init__(self, rack, point, knob, width):
        radius = 23 if knob else 15
        super().__init__(-radius, -radius, 2 * radius, 2 * radius)
        self.rack, self.point, self.knob, self.width = rack, point, knob, width
        self.setZValue(4)
        self.setCursor(Qt.SizeVerCursor if knob else Qt.CrossCursor)
        self.setToolTip(f"{rack.doc.label(point.key)}  ({'base value' if knob else point.kind.replace('_', ' ')})")

    def boundingRect(self):
        h = 37 if self.knob else 29
        return QRectF(-self.width / 2, -h, self.width, h * 2)

    def paint(self, painter, option, widget=None):
        rack, point = self.rack, self.point
        key = point.key
        selected = key in rack.selected
        label_ink = QColor("#f4f5f6" if rack.dark() or point.kind.endswith("_out") else "#16191c")
        if self.knob:
            raw = rack.preview if rack.drag is self and rack.preview is not None else rack.doc.values[None, key]
            if not self.parentItem():
                caption(painter, QRectF(-self.width / 2, -37, self.width, 14), point.label, label_ink, 11, True)
                caption(painter, QRectF(-self.width / 2, 21, self.width, 15), f"{raw / 65535:.3f}", label_ink)
            for step in range(11):
                angle = radians(135 + 27 * step)
                delta = QPointF(cos(angle), sin(angle))
                painter.setPen(QPen(label_ink, 1))
                painter.drawLine(delta * 19, delta * 21)
            face = QRadialGradient(-5, -6, 24)
            face.setColorAt(0, QColor("#50545b"))
            face.setColorAt(1, QColor("#181b20"))
            circle(painter, QPointF(), 16, face, QPen(rack.signal_color(key) if selected else QColor("#131519"), 2))
            angle = radians(135 + raw * 270 / 65535)
            delta = QPointF(cos(angle), sin(angle))
            painter.setPen(QPen(QColor("white"), 2.5, Qt.SolidLine, Qt.RoundCap))
            painter.drawLine(delta * 5, delta * 14)
            return
        color = rack.signal_color(key)
        center = QPointF()
        plugged = key in rack.connected
        candidate = rack.drag and not rack.drag.knob and rack.pair(rack.drag.point.key, key)
        if selected or candidate:
            circle(painter, center, 14, Qt.NoBrush, QPen(label_ink, 2))
        circle(painter, center, 11, QColor("#afb4ba"), QColor("#17191d"))
        circle(painter, center, 8, QColor("#111317"), QPen(color, 2))
        if plugged:
            circle(painter, center, 5, color)
        if not self.parentItem():
            caption(painter, QRectF(-self.width / 2, -28, self.width, 13), point.label, label_ink, 11)


class ZebuPanel(QGraphicsRectItem):
    """Viewport-sized controls in the same scene as the patch cables."""

    width = 182
    header = 26

    def __init__(self, rack):
        super().__init__()
        self.rack = rack
        self.setZValue(6)
        self.rows = []
        for number, point in rack.doc.zebu.items():
            jack = rack.jacks[point.key] = Part(rack, point, False, 32)
            jack.setParentItem(self)
            knob = None
            if (None, point.key) in rack.doc.values:
                knob = rack.knobs[point.key] = Part(rack, point, True, 48)
                knob.setParentItem(self)
            self.rows.append((rack.doc.panel_name(number), jack, knob))

    def pin(self):
        rack = self.rack
        height = rack.viewport().height()
        self.setScale(1 / rack.transform().m11())
        self.setPos(rack.mapToScene(rack.viewport().width() - self.width, 0))
        if self.rect().height() == height:
            return
        self.setRect(0, 0, self.width, height)
        self.step = max(1, (height - self.header) / len(self.rows))
        for i, (_, jack, knob) in enumerate(self.rows):
            y = round(self.header + (i + .5) * self.step)
            jack.setPos(14, y)
            jack.setScale(min(.85, self.step / 32))
            if knob:
                knob.setPos(self.width - 20, y)
                knob.setScale(min(.72, self.step / 48))

    def paint(self, painter, option, widget=None):
        dark = self.rack.dark()
        ink = QColor("#f2f3f5" if dark else "#23282e")
        painter.fillRect(self.rect(), QColor("#272b30" if dark else "#c4c7cb"))
        caption(painter, QRectF(0, 0, self.width, self.header), "Zebu panel", ink, 12, True)
        for i, (name, jack, knob) in enumerate(self.rows):
            y = self.header + i * self.step
            rect = QRectF(1, y, self.width - 1, self.step - 1)
            painter.fillRect(rect, QColor("#484e56" if dark else "#e2e5e8"))
            if jack.point.key in self.rack.selected:
                painter.fillRect(rect, self.rack.palette().highlight())
                color = self.rack.palette().highlightedText().color()
            else:
                color = ink
            caption(painter, rect.adjusted(30, 0, -39 if knob else -4, 0), name,
                    color, 12, False, Qt.AlignLeft | Qt.AlignVCenter)


class Cable(QGraphicsPathItem):
    def __init__(self, rack, pair):
        a, b = pair
        super().__init__(path_between(rack.jacks[a].scenePos(), rack.jacks[b].scenePos()))
        self.rack, self.pair = rack, pair
        self.setCursor(Qt.PointingHandCursor)
        self.setAcceptHoverEvents(True)
        self.setPen(QPen(rack.signal_color(a), 4, Qt.SolidLine, Qt.RoundCap))

    def shape(self):
        return QPainterPathStroker(QPen(Qt.black, 10)).createStroke(self.path())

    def boundingRect(self):
        return self.path().boundingRect().adjusted(-6, -6, 6, 6)

    def paint(self, painter, option, widget=None):
        selected = self.rack.selected == self.pair
        hover = self.isUnderMouse()
        painter.setOpacity(1 if selected or hover else .47)
        painter.setPen(QPen(QColor("#191b21"), 7 if selected or hover else 5, Qt.SolidLine, Qt.RoundCap))
        painter.drawPath(self.path())
        super().paint(painter, option, widget)


class RackView(QGraphicsView):
    selected_pair = Signal(object, object)
    module_selected = Signal(int)
    patched = Signal()
    adjusted = Signal(str, int)

    def __init__(self, doc):
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.doc = doc
        self.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        self.setRenderHint(QPainter.Antialiasing)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        self.setMinimumHeight(220)
        self.setAccessibleName("Patch rack")
        self.selected = (None, None)
        self.drag = self.preview = self.lead = self.moving = None
        self.visibility = 0
        self.live_pages = None
        self.order = []
        self.drag_scroll = DragScroll(self)
        self.drag_scroll.scrolled.connect(self._preview_drag)
        self.reset_modules()

    def reset_modules(self):
        self.cancel()
        if self.order:
            self._positions = {(p.page, p.start): i for i, p in enumerate(self.order)}
        self.fixed = None
        self.scene().clear()
        self.page_proxies = {}
        self.new_page_proxy = None
        self.rail_height = RAIL
        self.panels, self.knobs, self.jacks, self.cables = {}, {}, {}, {}
        self.connected = set()
        self.rails = []
        self.order = []
        self.layout_width = 0

    def dark(self):
        return self.doc.editor.palette().window().color().lightness() < 128

    def signal_color(self, key):
        if self.doc.points[key].signal == "audio":
            return QColor("#ffb148" if self.dark() else "#f18821")
        return QColor("#55d6cf" if self.dark() else "#159fa4")

    def populate(self):
        by_module = defaultdict(list)
        for point in self.doc.points.values():
            by_module[point.module].append(point)
        if self.doc.zebu:
            self.fixed = ZebuPanel(self)
            self.scene().addItem(self.fixed)
        self.setMinimumHeight(max(220, 50 + 20 * len(self.doc.zebu)))
        for number in self.doc.labels:
            if number in self.doc.zebu:
                continue
            panel = Panel(self, number, by_module[number])
            self.panels[number] = panel
            self.scene().addItem(panel)
        positions = getattr(self, "_positions", {})
        self.order = sorted(self.panels.values(), key=lambda p: (
            p.page, positions.get((p.page, p.start), len(positions)), p.start, p.number))
        self.arrange()

    def arrange(self):
        width = self.viewport().width() / self.transform().m11()
        right = GAP
        self.layout_width = width
        reserve = self.fixed.width / self.transform().m11() if self.fixed else 0
        width -= reserve
        self.rails.clear()
        groups = defaultdict(list)
        for panel in self.order:
            groups[panel.page].append(panel)
        # Keep vacated pages reachable and the new-page target below fixed panel jacks.
        self.page_count = len(self.doc.pages)
        count = self.live_pages if self.live_pages is not None else len(self.doc.pages)
        pages = sorted(set(groups).union(range(count)))
        if self.live_pages is not None and count < 64:
            pages.append(count)
        scale = self.transform().m11()
        for page in self.page_proxies.keys() - set(pages):
            proxy = self.page_proxies.pop(page)
            self.scene().removeItem(proxy)
            proxy.deleteLater()
        for page in pages:
            if page < 64 and page not in self.page_proxies:
                control = self.doc.editor.routing_editor.page_button(page, rack=True)
                proxy = self.scene().addWidget(control)
                proxy.setFlag(proxy.GraphicsItemFlag.ItemIgnoresTransformations)
                self.page_proxies[page] = proxy
        self.new_page_proxy = self.page_proxies.get(self.live_pages)
        height = max((p.widget().height() for p in self.page_proxies.values()), default=0)
        self.rail_height = max(RAIL, ceil((height + 6) / scale))
        row = HEIGHT + self.rail_height
        for page in pages:
            x = GAP
            self.rails.append((len(self.rails) * row, page))
            if page in self.page_proxies:
                self.page_proxies[page].setPos(6 / scale, self.rails[-1][0] + 3 / scale)
            for panel in groups[page]:
                w = panel.rect().width()
                if x + w > width and x != GAP:
                    x = GAP
                    self.rails.append((len(self.rails) * row, page))
                panel.place(x, self.rails[-1][0] + self.rail_height)
                x += w + GAP
                right = max(right, x)
        self.setSceneRect(0, 0, max(right, width) + reserve, max(1, len(self.rails)) * row + 125)
        if self.fixed:
            self.fixed.pin()
        for pair, cable in self.cables.items():
            cable.setPath(path_between(*(self.jacks[key].scenePos() for key in pair)))

    def _pin_panel(self):
        if self.fixed:
            self.fixed.pin()
            for pair, cable in self.cables.items():
                a, b = (self.jacks[key] for key in pair)
                if a.parentItem() or b.parentItem():
                    cable.setPath(path_between(a.scenePos(), b.scenePos()))
            self.viewport().update()

    def scrollContentsBy(self, dx, dy):
        super().scrollContentsBy(dx, dy)
        self._pin_panel()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if (self.panels or self.fixed) and self.viewport().width() != round(self.layout_width * self.transform().m11()):
            self.arrange()
            self.show_point(self.selected[1] or self.selected[0])
        else:
            self._pin_panel()

    def drawBackground(self, painter, rect):
        painter.fillRect(rect, QColor("#191b20" if self.dark() else "#82878e"))
        for y, page in self.rails:
            if y > rect.bottom() or y + self.rail_height < rect.top():
                continue
            painter.fillRect(QRectF(0, y, self.sceneRect().width(), self.rail_height), QColor("#363a41"))
            name = self.doc.pages[page] if page < len(self.doc.pages) else ""
            text = "Panel" if page == 127 else f"Page {page + 1}"
            if page == self.live_pages:
                text += "    Add or drop a module to create this page"
            elif name and name != text:
                text += f"    {name}"
            proxy = self.page_proxies.get(page)
            scale = self.transform().m11()
            left = (proxy.widget().width() + 14) / scale if proxy and proxy.y() < y + self.rail_height and proxy.y() >= y else 10
            caption(painter, QRectF(left, y, 450 / scale, self.rail_height), text,
                    QColor("#eef0f3"), round(12 / scale), True, Qt.AlignVCenter)

    def sync(self, source, target, live_pages=None):
        changed = self.live_pages != live_pages
        self.live_pages = live_pages
        if not self.panels and not self.fixed:
            self.populate()
        elif changed or len(self.doc.pages) != self.page_count:
            self.arrange()
        self.selected = source, target
        pairs = {(w["source"], w["destination"]) for w in self.doc.editor.connections
                 if self.doc.compatible(w["source"], w["destination"])}
        self.connected = {key for pair in pairs for key in pair}
        for pair in self.cables.keys() - pairs:
            self.scene().removeItem(self.cables.pop(pair))
        for pair in pairs - self.cables.keys():
            cable = Cable(self, pair)
            self.scene().addItem(cable)
            self.cables[pair] = cable
        for pair, cable in self.cables.items():
            cable.setToolTip(" → ".join(map(self.doc.label, pair)) + "   " + gain(self.doc.values[pair]))
        self.highlight()

    def highlight(self):
        for pair, cable in self.cables.items():
            active = any(key in self.selected for key in pair)
            cable.setVisible(self.visibility == 0 or self.visibility == 1 and active)
            cable.setZValue(3 if pair == self.selected else 2 if active else 1)
        self.viewport().update()

    def show_point(self, key):
        if key in self.jacks and not self.jacks[key].parentItem():
            point = self.doc.points[key]
            panel = self.panels[point.module]
            y = panel.y() + HEIGHT / 2 if self.viewport().height() >= HEIGHT * self.transform().m11() else self.jacks[key].y()
            self.centerOn(self.jacks[key].x(), y)

    def pair(self, a, b):
        if self.doc.compatible(a, b):
            return a, b
        if self.doc.compatible(b, a):
            return b, a
        return None

    def _hit(self, pos):
        for item in self.items(pos):
            if isinstance(item, (Part, Cable)):
                return item
            if item is self.fixed:
                # The label is also a target for its single jack.
                y = item.mapFromScene(self.mapToScene(pos)).y() - item.header
                row = int(y // item.step)
                return item.rows[row][1] if 0 <= row < len(item.rows) else None

    def _over_panel(self, pos):
        return self.fixed and pos.x() >= self.viewport().width() - self.fixed.width

    def _panel_at(self, pos):
        if self._over_panel(pos):
            return None
        return next((item for item in self.items(pos) if isinstance(item, Panel)), None)

    def _title_at(self, pos):
        panel = self._panel_at(pos)
        if panel and self.mapToScene(pos).y() - panel.y() < 44:
            return panel

    def contextMenuEvent(self, event):
        panel = self._title_at(event.pos())
        if panel:
            event.accept()
            self.doc.editor.routing_editor.module_context_menu(panel.number, event.globalPos())
            return
        item = self._hit(event.pos())
        if not isinstance(item, Part):
            if not self.items(event.pos()):
                y = self.mapToScene(event.pos()).y()
                for top, page in self.rails:
                    if page < 64 and top <= y < top + self.rail_height + HEIGHT:
                        event.accept()
                        self.doc.editor.routing_editor.add_context_menu(page, event.globalPos())
                        break
            return
        key = item.point.key
        menu = QMenu(self)
        for pair in sorted(self.cables):
            if key in pair:
                other = pair[1] if key == pair[0] else pair[0]
                label = self.doc.label(other).replace("&", "&&")
                action = menu.addAction(f"Go to {label}    ({gain(self.doc.values[pair])})")
                action.setData((pair, other))
        if not menu.isEmpty():
            action = menu.exec(event.globalPos())
            if action:
                pair, other = action.data()
                self.select(*pair)
                self.show_point(other)
        menu.deleteLater()

    def mousePressEvent(self, event):
        pos = event.position().toPoint()
        item = self._hit(pos)
        panel = self._title_at(pos)
        if event.button() == Qt.LeftButton and panel:
            self.module_selected.emit(panel.number)
            self.setFocus()
            self.moving = panel
            self.origin = event.position()
            self.viewport().setCursor(Qt.ClosedHandCursor)
            return
        if event.button() != Qt.LeftButton or not item:
            super().mousePressEvent(event)
            return
        if isinstance(item, Cable):
            self.select(*item.pair)
            self.module_selected.emit(self.doc.points[item.pair[1]].module)
            return
        self.setFocus()
        self.drag = item
        self.origin = event.position()
        key = item.point.key
        if item.knob:
            self.initial = self.doc.values[None, key]
            self.preview = self.initial
        src, dst = self.selected
        if item.point.kind.endswith("_out"):
            self.select(key, dst if self.doc.compatible(key, dst) else None)
        else:
            self.select(src if self.doc.compatible(src, key) else None, key)
        self.module_selected.emit(item.point.module)

    def select(self, source, target):
        self.selected = source, target
        self.highlight()
        self.selected_pair.emit(source, target)

    def mouseMoveEvent(self, event):
        if self.moving:
            if self.lead or (self.origin - event.position()).manhattanLength() >= 5:
                self.drag_scroll.track(event.position().toPoint())
                self._preview_drag()
            return
        if not self.drag:
            super().mouseMoveEvent(event)
            return
        delta = self.origin - event.position()
        if self.drag.knob:
            step = 40 if event.modifiers() & Qt.ShiftModifier else 400
            self.preview = max(0, min(65535, self.initial + round(delta.y() * step)))
            self.drag.update()
        elif self.lead or delta.manhattanLength() >= 5:
            self.drag_scroll.track(event.position().toPoint())
            self._preview_drag()

    def _page_target(self, pos):
        """A different rack row can move the module only if its entire span fits."""
        if self._over_panel(pos) or self.moving.page >= 64 or not self.viewport().rect().contains(pos):
            return None
        y = self.mapToScene(pos).y()
        for top, page in self.rails:
            if not top <= y < top + self.rail_height + HEIGHT:
                continue
            if page == self.moving.page or page >= 64:
                return None
            editor = self.doc.editor
            cells, _ = editor._module_positions_for_index(self.moving.number)
            occupied = editor._occupied_positions_exact(page)
            for start in (self.moving.start, *range(41 - len(cells))):
                if start + len(cells) <= 40 and occupied.isdisjoint(range(start, start + len(cells))):
                    return page, start, QRectF(2, top + 2, self.sceneRect().width() - 4, HEIGHT + self.rail_height - 4)
        return None

    def _preview_drag(self):
        pos = self.drag_scroll.position
        if self.moving:
            dest = self._panel_at(pos) if self.viewport().rect().contains(pos) else None
            target = self._page_target(pos)
            if not self.lead:
                self.lead = self.scene().addRect(QRectF(), QPen(self.palette().highlight(), 4))
                self.lead.setZValue(5)
            self.lead.setVisible(bool(target or (dest and dest.page == self.moving.page)))
            if target:
                self.lead.setRect(target[2])
            elif dest:
                self.lead.setRect(dest.sceneBoundingRect())
        elif self.drag:
            start = self.drag.scenePos()
            end = self.mapToScene(pos)
            if not self.lead:
                self.lead = self.scene().addPath(QPainterPath(), QPen(self.signal_color(self.drag.point.key), 5))
                self.lead.setZValue(5)
            self.lead.setPath(path_between(start, end))

    def cancel(self):
        self.drag_scroll.stop()
        if self.lead:
            self.scene().removeItem(self.lead)
        if self.moving:
            self.viewport().unsetCursor()
        self.lead = self.drag = self.preview = self.moving = None
        self.viewport().update()

    def keyPressEvent(self, event):
        if (self.drag or self.moving) and event.key() == Qt.Key_Escape:
            self.cancel()
        else:
            super().keyPressEvent(event)

    def hideEvent(self, event):
        self.cancel()
        super().hideEvent(event)

    def mouseReleaseEvent(self, event):
        if self.moving and event.button() == Qt.LeftButton:
            panel = self.moving
            pos = event.position().toPoint()
            dest = self._panel_at(pos) if self.viewport().rect().contains(pos) else None
            target = self._page_target(pos) if self.lead else None
            self.cancel()
            if target:
                page, start, _ = target
                self.doc.editor._move_module_to_position(panel.number, page, start)
            elif dest and dest is not panel and dest.page == panel.page:
                # Reordering within a page changes the display only.
                index = self.order.index(dest)
                self.order.remove(panel)
                self.order.insert(index, panel)
                self.arrange()
                self.viewport().update()
            return
        if not self.drag or event.button() != Qt.LeftButton:
            super().mouseReleaseEvent(event)
            return
        item, value = self.drag, self.preview
        self.cancel()
        if item.knob:
            if value != self.initial:
                self.adjusted.emit(item.point.key, value)
            return
        other = self._hit(event.position().toPoint())
        if isinstance(other, Part) and not other.knob:
            pair = self.pair(item.point.key, other.point.key)
            if pair:
                self.select(*pair)
                self.patched.emit()


class RackTab(QWidget):
    def __init__(self, editor):
        super().__init__()
        self.editor = editor
        self.view = RackView(editor.doc)
        layout = QVBoxLayout(self)
        bar = QHBoxLayout()
        self.view.module_selected.connect(self._module_selected)
        self.cable_mode = QComboBox()
        self.cable_mode.addItems(["All cables", "Selected jacks", "Hide cables"])
        self.cable_mode.currentIndexChanged.connect(self._mode)
        if len(editor.doc.editor.connections) > 32:
            self.cable_mode.setCurrentIndex(1)
        bar.addWidget(editor.module, 1)
        bar.addWidget(self.cable_mode)
        self.zoom = QComboBox()
        for percent in (50, 65, 80, 100, 125, 150):
            self.zoom.addItem(f"{percent}%", percent / 100)
        self.zoom.setCurrentIndex(self.zoom.findData(0.8))
        self.view.scale(self.zoom.currentData(), self.zoom.currentData())
        self.zoom.currentIndexChanged.connect(self._zoom)
        bar.addWidget(QLabel("Zoom"))
        bar.addWidget(self.zoom)
        self.level = QDoubleSpinBox()
        self.level.setRange(-100, 12)
        self.level.setSingleStep(.1)
        self.level.setSuffix(" dB")
        self.level.setKeyboardTracking(False)
        self.level.valueChanged.connect(editor.new_gain.setValue)
        editor.new_gain.valueChanged.connect(self.level.setValue)
        bar.addWidget(QLabel("New connections"))
        bar.addWidget(self.level)
        layout.addLayout(bar)
        layout.addWidget(QLabel("Drag titles to reorder or move between pages. Drag between jacks to connect. Audio is orange, CV is teal."))
        layout.addWidget(self.view, 1)
        self.view.selected_pair.connect(self._select)
        self.view.patched.connect(editor._connect_selected)
        self.view.adjusted.connect(lambda key, value: editor._edit(None, key, value))

    def _module_selected(self, index):
        editor = self.editor
        if not any(editor.doc.points[key].module == index for key in (editor.source, editor.target)
                   if key in editor.doc.points):
            editor._focus_module(index)
            self.view.select(editor.source, editor.target)
        editor.module.setCurrentIndex(index)
        editor._selection()

    def _select(self, source, target):
        self.editor.source, self.editor.target = source, target
        self.editor._follow(target or source)
        self.editor._selection()

    def _mode(self, index):
        self.view.visibility = index
        self.view.highlight()

    def _zoom(self):
        self.view.resetTransform()
        factor = self.zoom.currentData()
        self.view.scale(factor, factor)
        self.view.arrange()
        self.view.show_point(self.editor.target or self.editor.source)

    def show_module(self, index):
        if index in self.view.doc.zebu:
            return
        panel = self.view.panels[index]
        self.view.centerOn(panel.pos() + QPointF(min(panel.rect().width() / 2, 200), HEIGHT / 2))

    def refresh(self):
        live_pages = len(self.editor.doc.pages) if self.editor.live else None
        self.view.sync(self.editor.source, self.editor.target, live_pages)
