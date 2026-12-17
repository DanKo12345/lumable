"""Lightweight gallery previews. Only the current and hovered artwork ticks."""

from __future__ import annotations

import math
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QWidget

from app.motion_policy import motion_policy
from app.scene_looks import color_at, look_for
from app.software_effects import render
from app.widgets.effect_preview_strip import effect_semantic_key

_ART = Path(__file__).resolve().parents[1] / "assets" / "effects"
_COLORS = {
    "red": "#ff4944", "green": "#42dd86", "blue": "#438bff", "yellow": "#ffce40",
    "cyan": "#23d7e8", "magenta": "#f159dd", "white": "#eef5ff",
}


@lru_cache(maxsize=20)
def _picture(key: str) -> QPixmap:
    name = key.removeprefix("govee_")
    if not name.replace("_", "").isalnum():
        return QPixmap()
    path = _ART / f"{name}.jpg"
    return QPixmap(str(path)) if path.is_file() else QPixmap()


def palette(key: str, code: int, base: QColor) -> list[QColor]:
    if key.startswith("pc:"):
        return [QColor(*render(key[3:], i / 15, base.getRgb()[:3])) for i in range(15)]
    if not code:
        return [base] * 15
    look = look_for(key)
    if look:
        if len(look.palette) == 15:
            return [QColor(*rgb) for rgb in look.palette]
        colors = []
        for i in range(15):
            position = i * (len(look.palette) - 1) / 14
            start = look.palette[math.floor(position)]
            end = look.palette[math.ceil(position)]
            channels = zip(start, end, strict=True)
            colors.append(QColor(*(round(a + (b - a) * (position % 1)) for a, b in channels)))
        return colors
    parts = effect_semantic_key(key, code).split("_")
    colors = [QColor(_COLORS[k]) for k in parts if k in _COLORS]
    if not colors:
        return [QColor.fromHsv(round(i * 22), 190, 250) for i in range(15)]
    return [colors[i * len(colors) // 15] for i in range(15)]


class PaletteStrip(QWidget):
    def __init__(self):
        super().__init__()
        self.colors = []
        self.setMinimumWidth(32)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        step = (self.width() + 3) / max(1, len(self.colors))
        for i, color in enumerate(self.colors):
            p.setBrush(color)
            p.drawRoundedRect(QRectF(i * step, 0, max(1, step - 3), self.height()), 3, 3)


class EffectArt(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.key = ""
        self.base = QColor("white")
        self.colors = []
        self.active = False
        self.phase = 0.0
        self.timer = QTimer(self)
        self.timer.setInterval(40)
        self.timer.timeout.connect(self._step)
        motion_policy.changed.connect(self._sync)

    def set_source(self, key: str, code: int, base: QColor):
        self.key, self.base = key, base
        self.colors = palette(key, code, base)
        self.phase = 0
        self.update()

    def animate(self, enabled: bool):
        self.active = enabled
        self._sync()

    def hideEvent(self, event):
        self.timer.stop()

    def showEvent(self, event):
        self._sync()

    def _sync(self):
        if self.active and self.isVisible() and not motion_policy.reduced:
            if not self.timer.isActive():
                self.timer.start()
        else:
            self.timer.stop()
            self.phase = 0
            self.update()

    def _step(self):
        if self.window().isMinimized() or self.visibleRegion().isEmpty():
            return
        look = look_for(self.key)
        self.phase = (self.phase + .04 / (look.cycle_seconds if look else 6)) % 1
        self.update()

    def paintEvent(self, event):
        if not self.colors:
            return
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        area = QRectF(self.rect())
        path = QPainterPath()
        path.addRoundedRect(area, 7, 7)
        p.setClipPath(path)
        if self.key.startswith("pc:"):
            self._bars(p, area)
            return
        picture = _picture(self.key)
        if not picture.isNull():
            # Pan within the illustration; never flash the desktop for strobe presets.
            amount = math.sin(math.tau * self.phase)
            pad = self.width() * .045
            p.drawPixmap(area.adjusted(-pad, -pad / 2, pad, pad / 2).translated(pad * amount, 0),
                         picture, QRectF(picture.rect()))
            return
        look = look_for(self.key)
        gradient = QLinearGradient(area.topLeft(), area.bottomRight())
        for i, color in enumerate(self.colors):
            if look and self.timer.isActive() and look.motion not in ("flash", "strobe"):
                color = QColor(*color_at(look, self.phase, i / 14))
            gradient.setColorAt(i / 14, color)
        p.fillRect(area, gradient)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(5, 6, 20, 54))
        for k in range(4):
            wave = QPainterPath()
            wave.moveTo(0, area.height())
            for x in range(0, self.width() + 5, 4):
                t = x / area.width()
                y = .2 + k * .16 + .14 * math.sin(t * 5 + k * .8 + self.phase * math.tau)
                wave.lineTo(x, y * area.height())
            wave.lineTo(area.width(), area.height())
            p.drawPath(wave)

    def _bars(self, p, area):
        p.fillRect(area, QColor("#14161c"))
        p.setPen(Qt.NoPen)
        n = max(30, round(area.width() / 6))
        step = area.width() * .88 / n
        name = self.key[3:]
        loops = 2 if name in {"twinkle", "heartbeat", "breathing", "fireplace"} else 1
        for i in range(n):
            t = loops * (i / n + self.phase)
            color = QColor(*render(name, t, self.base.getRgb()[:3]))
            height = area.height() * (.07 + color.valueF() ** .65 * (.52 + .1 * math.cos(t * math.tau)))
            p.setBrush(color.lighter(118))
            p.drawRoundedRect(QRectF(area.width() * .06 + i * step, (area.height() - height) / 2,
                                     step * .76, height), 2, 2)
