"""Visualise sampled colours and delivered light without capturing screen pixels."""

from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, qRgb
from PySide6.QtWidgets import QWidget

from app.capture_regions import region_box
from app.widgets.ambient_preview import AmbientPreview, Zones
from app.widgets.capture_area_selector import CaptureAreaSelector
from app.widgets.color_studio import _desk


class SyncDesk(QWidget):
    """The monitor follows capture, the surrounding light follows output."""

    def __init__(self, preview: AmbientPreview, area: CaptureAreaSelector):
        super().__init__()
        self._preview = preview
        self._area = area
        self._manual = None
        self._scene = QPixmap()
        self._screen = QRectF()
        self._cache_size = QSize()
        self._last_output = None
        preview.changed.connect(self._refresh)
        area.region_changed.connect(self.update)

    def _refresh(self) -> None:
        if self._manual is not None:
            return
        # Capture often ticks faster than delivery. Only the screen changes in between.
        output = self._preview.light_pair(source=False)
        if output == self._last_output and not self._screen.isEmpty():
            self.update(self._screen.toAlignedRect().adjusted(-1, -1, 1, 1))
        else:
            self._last_output = output
            self.update()

    def set_manual(self, colors: Zones | None) -> None:
        if self._manual != colors:
            self._manual = colors
            self.update()

    def _prepare(self, size: QSize) -> None:
        # Keep the monitor visible even when the window is unusually wide.
        w, h = size.width(), size.height()
        height = max(h, round(min(w, h * 4.6) / 3))
        image = _desk().scaled(w, height, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        top = (height - h) // 2
        image = image.copy(0, top, w, h)
        image.reinterpretAsFormat(QImage.Format_Indexed8)
        levels = [min(255, 4 + round(i * 1.92)) for i in range(256)]
        image.setColorTable([qRgb(i, i, i) for i in levels])
        self._scene = QPixmap.fromImage(image)
        self._cache_size = size
        # The inside edges of the bezel in the original 2172 x 724 photograph.
        self._screen = QRectF(
            self.width() * 639 / 2172, (height * 220 / 724 - top) * self.height() / h,
            self.width() * 895 / 2172, height * 259 / 724 * self.height() / h,
        )

    def _tint(self, colors: Zones | None, *, screen: bool) -> QLinearGradient:
        if colors is None:
            neutral = (118, 144, 187) if screen else (63, 77, 102)
            colors = (neutral, neutral)
        gradient = QLinearGradient(0, 0, self.width(), 0)
        edge = 0.02 if screen else 0.21
        for position, rgb in zip((0.5 - edge, 0.5 + edge), colors, strict=True):
            # Leave enough room light to distinguish black from a missing image.
            gradient.setColorAt(position, QColor(*(min(255, 18 + c) for c in rgb)))
        return gradient

    def paintEvent(self, event) -> None:
        size = self.size() * self.devicePixelRatioF()
        if size.isEmpty():
            return
        if self._cache_size != size:
            self._prepare(size)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        monitor = self._screen
        frame = QPainterPath()
        frame.addRoundedRect(QRectF(self.rect()), 8, 8)
        painter.setClipPath(frame)
        painter.drawPixmap(self.rect(), self._scene)
        source = None if self._manual else self._preview.light_pair(source=True)
        painter.setCompositionMode(QPainter.CompositionMode_Multiply)
        wall = self._manual or self._preview.light_pair(source=False)
        frame.addRect(monitor)
        painter.fillPath(frame, self._tint(wall, screen=False))
        painter.fillRect(monitor, self._tint(source, screen=True))
        painter.setCompositionMode(QPainter.CompositionMode_SourceOver)
        region = self._area.current_region()
        if not self._manual and region != "full":
            box = region_box(region)
            crop = QRectF(
                monitor.x() + monitor.width() * box.left, monitor.y() + monitor.height() * box.top,
                monitor.width() * box.width, monitor.height() * box.height,
            )
            mask = self._monitor_path()
            mask.addRect(crop)
            painter.fillPath(mask, QColor(0, 0, 0, 138))
            painter.setPen(QPen(QColor(255, 255, 255, 218), 1.5))
            painter.drawRect(crop.adjusted(1, 1, -1, -1))

    def _monitor_path(self) -> QPainterPath:
        path = QPainterPath()
        path.addRect(self._screen)
        return path
