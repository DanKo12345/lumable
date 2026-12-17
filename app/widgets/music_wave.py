"""Audio-reactive light ribbons. Only the UI consumes the latest meter levels."""

from __future__ import annotations

from functools import lru_cache
from math import exp, sqrt
from time import perf_counter

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from app.theme import theme_manager
from app.widgets.animation_helpers import motion_reduced
from app.widgets.band_meter import FLASH_S, follow_level

_SILENCE = (0.0, 0.0, 0.0)
_STRANDS = 29
_STEPS = 64


@lru_cache(maxsize=1)
def _ribbons():
    # Keep numpy off the startup path. The audio analyser loads it before the
    # first live reading. Each band has a different spatial frequency and speed.
    import numpy as np

    x = np.linspace(0, 1, _STEPS + 1)
    k = np.linspace(-1, 1, _STRANDS)[:, None]
    shapes = []
    for center, width, cycles, speed in ((.20, .14, 3.9, 1.7), (.49, .15, 5.2, 2.4), (.78, .14, 7.3, 3.5)):
        envelope = np.exp(-((x - center) / width)**2) * np.minimum(1, np.sin(np.pi * x) * 3)
        phase = (x - center) * cycles * 2 * np.pi + k * 1.66
        phase += .4 * np.sin(x * 25 + k) + .23 * np.sin(x * 55 - k * 2)
        shapes.append((envelope * (1 - .18 * k * k), phase, speed))
    return shapes


def _paths(width, height, levels, phase, beat):
    import numpy as np

    y = np.zeros((_STRANDS, _STEPS + 1))
    for level, (envelope, carrier, speed) in zip(levels, _ribbons(), strict=True):
        y += sqrt(level) * envelope * np.sin(carrier - phase * speed)
    y *= height * (.415 + .07 * beat)
    # Use midpoints as quadratic endpoints so the same mesh stays smooth on
    # wide displays without sampling the waveform once per physical pixel.
    dx = width / _STEPS
    for row in y.tolist():
        path = QPainterPath()
        path.moveTo(0, 0)
        for i in range(1, _STEPS):
            path.quadTo(i * dx, row[i], (i + .5) * dx, (row[i] + row[i + 1]) * .5)
        path.lineTo(width, 0)
        yield path


class MusicWave(QWidget):
    """The meters supply targets at 20 Hz. Interpolate only while visible."""

    def __init__(self):
        super().__init__()
        self._colors = (QColor("#ff5046"), QColor("#b45aff"), QColor("#3cbeff"))
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._advance)
        self._phase = 0.0
        self._last_frame = 0.0
        self._levels = self._targets = _SILENCE
        self._beat = 0.0

    def set_colors(self, colors):
        self._colors = tuple(QColor(color) for color in colors)
        self.update()

    def set_signal(self, levels, beat=False):
        if not self.isVisible():
            return
        self._targets = tuple(min(1.0, max(0.0, value)) for value in levels)
        if motion_reduced():
            self._timer.stop()
            self._beat = 0.0
            if self._levels != self._targets:
                self._levels = self._targets
                self.update()
            return
        if beat:
            self._beat = 1.0
        if not self._timer.isActive() and (any(self._targets) or any(self._levels)):
            self._last_frame = perf_counter()
            self._timer.start()

    def clear(self):
        self._timer.stop()
        self._beat = 0.0
        self._targets = self._levels = _SILENCE
        self.update()

    def hideEvent(self, event):
        self.clear()
        super().hideEvent(event)

    def _advance(self):
        now = perf_counter()
        dt = min(now - self._last_frame, .1)
        self._last_frame = now
        self._levels = tuple(
            follow_level(old, target, dt) for old, target in zip(self._levels, self._targets, strict=True)
        )
        if not any(self._targets) and max(self._levels) < .001:
            self.clear()
            return
        self._phase += dt * (.55 + max(self._levels) + .4 * self._beat)
        self._beat *= exp(-dt * 3 / FLASH_S)
        self.update()

    def paintEvent(self, event):
        width = self.width()
        dark = theme_manager.is_dark
        gradient = QLinearGradient(0, 0, width, 0)
        for position, color in zip((.16, .5, .84), self._colors, strict=True):
            if dark and color.lightness() < 55:
                color = QColor.fromHsl(color.hslHue(), color.hslSaturation(), 55)
            elif not dark and color.lightness() > 176:
                color = QColor.fromHsl(color.hslHue(), color.hslSaturation(), 176)
            gradient.setColorAt(position, color)
        with QPainter(self) as painter:
            painter.translate(0, self.height() / 2)
            if not any(self._levels):
                painter.setOpacity(.55)
                painter.fillRect(QRectF(0, 0, width, 2), gradient)
                return
            painter.setRenderHint(QPainter.Antialiasing)
            for i, path in enumerate(_paths(width, self.height(), self._levels, self._phase, self._beat)):
                edge = abs(2 * i / (_STRANDS - 1) - 1)
                if i in (0, _STRANDS - 1):
                    # Only the sharp contour needs antialiasing, not its broad halo.
                    for thickness, opacity in ((18, .05), (7, .115), (1.7, .97)):
                        painter.setRenderHint(QPainter.Antialiasing, thickness < 3)
                        painter.setOpacity(min(1.0, opacity * (1 + self._beat)))
                        painter.setPen(QPen(gradient, thickness))
                        painter.drawPath(path)
                else:
                    painter.setOpacity(.26 + .34 * edge**4)
                    painter.setPen(QPen(gradient, 1))
                    painter.drawPath(path)
