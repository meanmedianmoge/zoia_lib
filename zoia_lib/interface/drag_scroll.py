"""Vertical edge scrolling for native Qt drags and graphics-view gestures."""

from PySide6.QtCore import QTimer, Signal
from PySide6.QtGui import QCursor


class DragScroll(QTimer):
    scrolled = Signal()

    def __init__(self, area):
        super().__init__(area)
        self.area = area
        self.setInterval(16)
        self.timeout.connect(self._tick)
        self.position = None

    def track(self, position=None):
        # A native QDrag runs its own event loop. Poll the pointer even over
        # gaps between drop targets, where Qt sends no dragMoveEvent.
        self.position = position
        if not self.isActive():
            self.start()

    def _tick(self):
        viewport = self.area.viewport()
        if not viewport.isVisible():
            self.stop()
            return
        pos = self.position
        if pos is None:
            pos = viewport.mapFromGlobal(QCursor.pos())
        if not viewport.rect().contains(pos):
            return
        edge = min(56, viewport.height() // 4)
        bottom = viewport.height() - 1 - pos.y()
        distance = min(pos.y(), bottom)
        if distance >= edge:
            return
        speed = 1 + round(15 * (1 - distance / edge) ** 2)
        bar = self.area.verticalScrollBar()
        old = bar.value()
        bar.setValue(old + (speed if bottom < pos.y() else -speed))
        if bar.value() != old:
            self.scrolled.emit()
