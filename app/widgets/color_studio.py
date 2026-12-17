from __future__ import annotations

import math
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QConicalGradient, QImage, QPainter, QPainterPath, QPen, QRadialGradient, qRgb
from PySide6.QtWidgets import QSizePolicy, QWidget


@lru_cache(maxsize=1)
def _desk() -> QImage:
    path = Path(__file__).resolve().parents[1] / "assets" / "desk.png"
    return QImage(str(path)).convertToFormat(QImage.Format_Grayscale8)


class DeskPreview(QWidget):
    """Treat the monochrome scene as an intensity map, not a screen capture."""

    def __init__(self) -> None:
        super().__init__()
        self._scene = QImage()
        self._color = QColor(88, 182, 255)
        self._brightness = 100
        self._powered = True
        self._dirty = True
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_light(self, color: QColor, brightness: int) -> None:
        if (color, brightness) != (self._color, self._brightness):
            self._color = QColor(color)
            self._brightness = brightness
            self._dirty = True
            self.update()

    def set_powered(self, powered: bool) -> None:
        if self._powered != powered:
            self._powered = powered
            self._dirty = True
            self.update()

    def _palette(self) -> list[int]:
        # Keep the desk visible under ambient room light even with the strip off.
        level = math.sqrt(self._brightness / 100) if self._powered else 0
        red, green, blue, _ = self._color.getRgbF()
        colors = []
        for value in range(256):
            base = 3 + int(value * (0.2 - 0.15 * level * self._color.valueF()))
            light = value * 2.25 * level
            colors.append(qRgb(
                min(255, base + int(light * red)),
                min(255, base + int(light * green)),
                min(255, base + 3 + int(light * blue)),
            ))
        return colors

    def paintEvent(self, event) -> None:
        size = self.size() * self.devicePixelRatioF()
        if self._scene.size() != size:
            image = _desk().scaled(size, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            if image.isNull():
                QPainter(self).fillRect(self.rect(), self._color.darker(175))
                return
            crop = (image.width() - size.width()) // 2, (image.height() - size.height()) // 2
            # Reuse the grey pixels as indices. A drag changes just 256 colours.
            self._scene = image.copy(*crop, size.width(), size.height())
            self._scene.reinterpretAsFormat(QImage.Format_Indexed8)
            self._dirty = True
        if self._dirty:
            self._scene.setColorTable(self._palette())
            self._dirty = False
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()), 8, 8)
        painter.setClipPath(path)
        painter.drawImage(self.rect(), self._scene)


class ColorWheel(QWidget):
    """Hue clockwise from the top, saturation outwards. Brightness is independent."""

    picked = Signal(QColor)

    def __init__(self, picker: QWidget) -> None:
        super().__init__()
        self._color = QColor("white")
        self._hue = 0.0
        self._dragging = False
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.CrossCursor)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setEnabled(picker.isEnabled())
        # All live modes already lock the picker. Follow that single permission.
        picker.installEventFilter(self)

    def eventFilter(self, watched, event) -> bool:
        if event.type() == QEvent.EnabledChange:
            self.setEnabled(watched.isEnabled())
            self._dragging = False
        return False

    def sizeHint(self) -> QSize:
        return QSize(200, 200)

    def set_color(self, color: QColor) -> None:
        if color == self._color:
            return
        self._color = QColor(color)
        if color.hsvHueF() >= 0:
            self._hue = color.hsvHueF()
        self.update()

    def _radius(self) -> float:
        return max(1.0, min(self.width(), self.height()) / 2 - 12)

    def _center(self) -> QPointF:
        return QRectF(self.rect()).center()

    def _choose(self, pos: QPointF) -> None:
        delta = pos - self._center()
        distance = math.hypot(delta.x(), delta.y())
        hue = math.atan2(delta.x(), -delta.y()) / math.tau % 1.0
        # An even-sized wheel has its centre between pixels. Make pure white
        # easy to hit without asking for subpixel precision.
        saturation = min(1.0, distance / self._radius()) if distance > 3 else 0.0
        self.picked.emit(QColor.fromHsvF(hue, saturation, 1.0).toRgb())

    def mousePressEvent(self, event) -> None:
        offset = event.position() - self._center()
        if event.button() == Qt.LeftButton and math.hypot(offset.x(), offset.y()) <= self._radius() + 10:
            self._dragging = True
            self._choose(event.position())
        else:
            event.ignore()

    def mouseMoveEvent(self, event) -> None:
        if self._dragging and event.buttons() & Qt.LeftButton:
            self._choose(event.position())

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._dragging = False

    def keyPressEvent(self, event) -> None:
        hue = self._hue
        saturation = self._color.hsvSaturationF()
        if event.key() in (Qt.Key_Left, Qt.Key_Right):
            hue = (hue + (1 if event.key() == Qt.Key_Right else -1) / 180) % 1.0
            saturation = max(0.04, saturation)
        elif event.key() in (Qt.Key_Up, Qt.Key_Down):
            saturation = min(1.0, max(0.0, saturation + (0.02 if event.key() == Qt.Key_Up else -0.02)))
        else:
            super().keyPressEvent(event)
            return
        self.picked.emit(QColor.fromHsvF(hue, saturation, 1.0).toRgb())

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(0.4)
        center, radius = self._center(), self._radius()
        hues = QConicalGradient(center, 90)
        for i in range(7):
            hues.setColorAt(i / 6, QColor.fromHsv((-60 * i) % 360, 255, 255))
        white = QRadialGradient(center, radius)
        white.setColorAt(0, QColor(255, 255, 255))
        white.setColorAt(1, QColor(255, 255, 255, 0))
        painter.setPen(Qt.NoPen)
        for gradient in (hues, white):
            painter.setBrush(gradient)
            painter.drawEllipse(center, radius, radius)
        if self.hasFocus():
            painter.setPen(QPen(self.palette().highlight(), 2))
            painter.setBrush(Qt.NoBrush)
            painter.drawEllipse(center, radius + 4, radius + 4)
        angle = self._hue * math.tau
        marker = center + QPointF(math.sin(angle), -math.cos(angle)) * (radius * self._color.hsvSaturationF())
        painter.setBrush(self._color)
        painter.setPen(QPen(QColor(0, 0, 0, 100), 5))
        painter.drawEllipse(marker, 9, 9)
        painter.setPen(QPen(Qt.white, 3))
        painter.drawEllipse(marker, 9, 9)
