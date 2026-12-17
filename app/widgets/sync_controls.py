"""Controls for the screen sync studio."""

from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QAbstractButton, QSizePolicy

from app.theme import qcolor_from_token, theme_manager
from app.widgets.ambient_preview import AmbientPreview
from app.widgets.lucide_icon import lucide_renderer
from app.widgets.segmented_control import SegmentedControl
from app.widgets.static_popup_combo_box import StaticPopupComboBox


def _ink(token="text"):
    return qcolor_from_token(theme_manager.palette[token])


@lru_cache(maxsize=64)
def _glyph(kind, size, ratio, color):
    pixels = round(size * ratio)
    image = QPixmap(pixels, pixels)
    image.setDevicePixelRatio(ratio)
    image.fill(Qt.transparent)
    with QPainter(image) as painter:
        lucide_renderer(kind).render(painter, QRectF(0, 0, size, size))
        painter.setCompositionMode(QPainter.CompositionMode_SourceIn)
        painter.fillRect(0, 0, size, size, QColor.fromRgba(color))
    return image


def _icon(painter, kind, x, y, size, ink):
    glyph = _glyph(kind, size, painter.device().devicePixelRatioF(), ink.rgba())
    painter.drawPixmap(QPointF(round(x), round(y - size / 2)), glyph)


def _font(widget, size, bold=False):
    font = QFont(widget.font())
    font.setPixelSize(size)
    font.setWeight(QFont.Medium if bold else QFont.Normal)
    return font


def _highlight(painter, rect, focused, hover):
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(QPen(_ink("accent_start"), 1.5) if focused else Qt.NoPen)
    painter.setBrush(_ink("surface_soft") if hover else Qt.NoBrush)
    painter.drawRoundedRect(rect.adjusted(1, 1, -1, -1), 7, 7)


class SyncTabs(SegmentedControl):
    """Keep the mode switch's keyboard handling and animated selection."""

    def __init__(self, items, *, icons=("monitor", "audio-lines")):
        super().__init__(items)
        self._icons = icons

    def sizeHint(self):
        metrics = QFontMetrics(_font(self, 15, True))
        return QSize(sum(metrics.horizontalAdvance(s) + 52 for s in self._labels.values()), 50)

    def _split(self):
        first = QFontMetrics(_font(self, 15, True)).horizontalAdvance(self._labels[self._keys[0]]) + 52
        return first * self.width() / self.sizeHint().width()

    def _segment_index_at(self, x):
        return int(x >= self._split())

    def paintEvent(self, event):
        split = self._split()
        with QPainter(self) as painter:
            if not self.isEnabled():
                painter.setOpacity(.5)
            for key, icon, x, width in (
                (self._keys[0], self._icons[0], 0, split),
                (self._keys[1], self._icons[1], split, self.width() - split),
            ):
                active = key == self._current
                rect = QRectF(x, 0, width, self.height() - 3)
                color = _ink("text" if active else "text_soft")
                _highlight(painter, rect, active and self._show_focus_ring, False)
                _icon(painter, icon, x + 8, rect.center().y(), 18, color)
                painter.setPen(color)
                painter.setFont(_font(self, 15, active))
                painter.drawText(rect.adjusted(35, 0, 0, 0), Qt.AlignLeft | Qt.AlignVCenter, self._labels[key])
            width = split + (self.width() - 2 * split) * self._pos
            painter.fillRect(QRectF(split * self._pos, self.height() - 2, width - 8, 2), _ink("accent_start"))


class SyncChoice(StaticPopupComboBox):
    def __init__(self, host, items):
        super().__init__(lambda: host._theme_tokens, lambda: host._is_dark)
        for key, label in items:
            self.addItem(label, key)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)

    def set_labels(self, labels):
        for key, label in labels.items():
            self.setItemText(self.findData(key), label)
        self.updateGeometry()

    def sizeHint(self):
        metrics = QFontMetrics(_font(self, 14, True))
        return QSize(max(metrics.horizontalAdvance(self.itemText(i)) for i in range(self.count())) + 78, 42)

    def minimumSizeHint(self):
        return self.sizeHint()

    def paintEvent(self, event):
        icons = {"single": "square", "zones": "columns-2", "manual": "color", "screen": "monitor"}
        with QPainter(self) as painter:
            _highlight(painter, QRectF(self.rect()), self.hasFocus(), self.underMouse())
            _icon(painter, icons[self.currentData()], 7, self.height() / 2, 17, _ink("text_soft"))
            painter.setFont(_font(self, 14, True))
            painter.setPen(_ink())
            painter.drawText(self.rect().adjusted(32, 0, -26, 0), Qt.AlignVCenter, self.currentText())
            _icon(painter, "chevron-down", self.width() - 23, self.height() / 2, 15, _ink("text_soft"))


class SyncLights(AmbientPreview):
    """Two output samples, in strip order. No colour is distinct from black."""

    def __init__(self):
        super().__init__()
        self.setFixedSize(46, 34)

    def paintEvent(self, event):
        colors = self.light_pair(source=False)
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(QPen(_ink("surface_border"), 1))
            for i, x in enumerate((12, 34)):
                painter.setBrush(QColor(*colors[i]) if colors else _ink("surface_soft"))
                painter.drawEllipse(QPointF(x, 17), 8, 8)


class ResponseProfiles(SegmentedControl):
    _art = {
        "desktop": ("briefcase-business", "#9ac7ff"),
        "game": ("gamepad-2", "#cfadff"),
        "movie": ("clapperboard", "#ffba85"),
    }

    def __init__(self, items, *, art=None, prefix="ambient.profile"):
        super().__init__(items)
        self._prefix = prefix
        if art is not None:
            self._art = art
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMouseTracking(True)
        self._hover = None
        self._details = {}

    def clear_selection(self):
        """Manual slider values need not correspond to any preset."""
        self._anim.stop()
        self._current = ""
        self._pos = -1.0
        self.update()

    def set_descriptions(self, tr):
        self._details = {key: tr(f"{self._prefix}.{key}_short") for key in self._keys}
        self.set_tooltips({key: tr(f"{self._prefix}.{key}_desc") for key in self._keys})
        self.update()

    def sizeHint(self):
        return QSize(440, 90)

    def mouseMoveEvent(self, event):
        hover = self._segment_index_at(event.position().x())
        if hover != self._hover:
            self._hover = hover
            self.update()

    def leaveEvent(self, event):
        self._hover = None
        self.update()

    def paintEvent(self, event):
        dark = theme_manager.is_dark
        width = self.width() / len(self._keys)
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            if not self.isEnabled():
                painter.setOpacity(.5)
            for i, key in enumerate(self._keys):
                active = self._current == key
                rect = QRectF(i * (width + 5) + 1, 1, width - 12, self.height() - 2)
                color = QColor("#4473ba") if dark else _ink("accent_start")
                color.setAlpha(round(35 * max(0, 1 - abs(self._pos - i))) + (17 if self._hover == i else 0))
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor("#1b1c20" if dark else "#ffffff"))
                painter.drawRoundedRect(rect, 8, 8)
                painter.setBrush(color)
                edge = _ink("accent_start" if active else "surface_border")
                painter.setPen(QPen(edge, 2 if active and self._show_focus_ring else 1))
                painter.drawRoundedRect(rect, 8, 8)
                kind, tint = self._art[key]
                ink = QColor(tint)
                compact = width < 255
                x = rect.left() + (12 if compact else 22)
                y = rect.center().y()
                _icon(painter, kind, x, y-11 if compact else y, 18 if compact else 24,
                      ink if dark else ink.darker(180))
                if active:
                    _icon(painter, "check", rect.right()-30, y-11 if compact else y, 16, _ink("accent_start"))
                title = rect.adjusted(38 if compact else 66, 0, -32, 0)
                painter.setPen(_ink())
                painter.setFont(_font(self, 15 if compact else 16, True))
                painter.drawText(title.translated(0, -11), Qt.AlignVCenter, self._labels[key])
                painter.setPen(_ink("text_soft"))
                painter.setFont(_font(self, 12 if compact else 13))
                detail = rect.adjusted(12 if compact else 66, 0, -10 if compact else -32, 0)
                text = painter.fontMetrics().elidedText(self._details.get(key, ""), Qt.ElideRight, int(detail.width()))
                painter.drawText(detail.translated(0, 13), Qt.AlignVCenter, text)


class ZoneAction(QAbstractButton):
    def __init__(self, icon, text):
        super().__init__()
        self._icon = icon
        self.setText(text)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Fixed)

    def reserve_labels(self, *labels):
        metrics = QFontMetrics(_font(self, 14))
        self.setMinimumWidth(max(metrics.horizontalAdvance(label) for label in labels) + 52)

    def sizeHint(self):
        return QSize(self.minimumWidth(), 40)

    def paintEvent(self, event):
        with QPainter(self) as painter:
            if not self.isEnabled():
                painter.setOpacity(.45)
            _highlight(painter, QRectF(self.rect()), self.hasFocus(), self.underMouse() or self.isChecked())
            color = _ink("accent_start" if self.isChecked() else "text_soft")
            painter.setFont(_font(self, 14))
            painter.setPen(color)
            x = (self.width() - painter.fontMetrics().horizontalAdvance(self.text()) - 25) / 2
            _icon(painter, self._icon, x, self.height() / 2, 16, color)
            painter.drawText(QRectF(x + 25, 0, self.width() - x - 25, self.height()), Qt.AlignVCenter, self.text())


class FineTuneButton(QAbstractButton):
    def __init__(self):
        super().__init__()
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setFocusPolicy(Qt.StrongFocus)

    def sizeHint(self):
        return QSize(240, 46)

    def paintEvent(self, event):
        with QPainter(self) as painter:
            _highlight(painter, QRectF(self.rect()), self.hasFocus(), self.underMouse())
            y = self.height() / 2
            _icon(painter, "sliders-horizontal", 7, y, 18, _ink("accent_start"))
            painter.setPen(_ink())
            painter.setFont(_font(self, 15, True))
            painter.drawText(self.rect().adjusted(35, 0, 0, 0), Qt.AlignVCenter, self.text())
            if not self.isChecked():
                start = painter.fontMetrics().horizontalAdvance(self.text()) + 56
                painter.setFont(_font(self, 13))
                painter.setPen(_ink("text_soft"))
                area = self.rect().adjusted(start, 0, -42, 0)
                text = painter.fontMetrics().elidedText(self.accessibleDescription(), Qt.ElideRight, area.width())
                painter.drawText(area, Qt.AlignVCenter | Qt.AlignRight, text)
            kind = "chevron-up" if self.isChecked() else "chevron-down"
            _icon(painter, kind, self.width() - 24, y, 16, _ink("text_soft"))
