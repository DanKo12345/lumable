"""Deterministic profile covers. No files or per-card animation timers."""

from __future__ import annotations

from functools import lru_cache
from math import cos, sin, tau
from zlib import crc32

from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap

from app.widgets.effect_art import palette


def profile_cover(profile: dict, key: str) -> QPixmap:
    color = profile["color"]
    code = int(profile["effect_code"])
    return _cover(
        (color["r"], color["g"], color["b"]), key, code,
        profile["speed"] if code else 0, profile["brightness"],
    )


@lru_cache(maxsize=32)
def _cover(rgb, key, code, speed, brightness):
    # Fixed resolution bounds the cache even when dragging the window between monitors.
    image = QPixmap(600, 264)
    image.fill(QColor("#0c0d12"))
    width, height = image.width(), image.height()
    colors = palette(key, code, QColor(*rgb)) if key and code else [QColor(*rgb)] * 2
    gradient = QLinearGradient(0, 0, width, 0)
    for i, color in enumerate(colors):
        # Even a black preset needs a visible contour.
        color.setHsv(color.hsvHue(), color.hsvSaturation(), max(94, color.value()))
        gradient.setColorAt(i / (len(colors) - 1), color)

    seed = crc32(bytes((*rgb, code)))
    phase = tau * (seed % 1024) / 1024
    frequency = 3.8 + (seed >> 10) % 17 / 10 + speed / 100
    with QPainter(image) as painter:
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setOpacity(.12)
        painter.fillRect(image.rect(), gradient)
        painter.setCompositionMode(QPainter.CompositionMode_Plus)
        for layer in range(3):
            # Draw a fan of curves with a bright leading edge and a soft tail.
            for j in range(48):
                t = j / 48
                curve = QPainterPath()
                last_x = last_y = 0.0
                for step in range(25):
                    x = step / 24
                    y = (
                        .46 + .09 * (layer - 1)
                        + (.18 + .04 * layer) * sin(frequency * x + phase + 1.65 * layer + .75 * t)
                        + .09 * cos(8 * x + phase + 2 * t)
                        + t * (.37 + .17 * cos(5 * x + phase + layer))
                    )
                    px, py = width * x, height * y
                    if step == 0:
                        curve.moveTo(px, py)
                    elif step == 24:
                        curve.quadTo(last_x, last_y, px, py)
                    elif step > 1:
                        curve.quadTo(last_x, last_y, (last_x + px) / 2, (last_y + py) / 2)
                    last_x, last_y = px, py
                strength = (.58 + brightness * .004) * (1 if layer == 1 else .76)
                painter.setOpacity(strength * (.042 + .22 * (1 - t) ** 7 + .45 * (j == 0)))
                painter.setPen(QPen(gradient, 2 if not j else 3.2))
                painter.drawPath(curve)
    return image
