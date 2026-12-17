"""Light connections: one editable surface and a separate switch per rule."""

from __future__ import annotations

from functools import lru_cache
from math import cos, pi, sin

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QPushButton, QSizePolicy, QVBoxLayout, QWidget

from app.theme import theme_manager
from app.widgets.accent_switch import AccentSwitch
from app.widgets.sync_controls import _font, _icon, _ink


def _alpha(color, value):
    copy = QColor(color)
    copy.setAlpha(value)
    return copy


@lru_cache(maxsize=24)
def _ribbons(shape):
    """Normalised paths shared across cards, independent of geometry and DPI."""
    paths = []
    for j in range(-15, 16):
        k = j / 15
        path = QPainterPath()
        for i in range(121):
            x = i / 120
            u = pi * x
            y = sin(u) * (.52 * sin(u * (2.2 + shape * .36) + shape * .8 + k * 1.6) + .46 * k * cos(u * 2.35))
            if i:
                path.lineTo(x, y)
            else:
                path.moveTo(x, y)
        paths.append((path, 245 if j == 0 else round(23 + 69 * (1 - abs(k)))))
    return paths


def _draw_connection(p, left, right, center, ink, glyph, end_icon, tone, amplitude):
    shape = 5 if end_icon == "power-off" else (tone.hue() % 360) // 45
    p.save()
    p.setBrush(Qt.NoBrush)
    p.translate(left + 19, center)
    p.scale(right - left - 38, amplitude)
    for path, alpha in _ribbons(shape):
        pen = QPen(_alpha(ink, alpha), 1.6 if alpha == 245 else .9)
        pen.setCosmetic(True)
        p.setPen(pen)
        p.drawPath(path)
    p.restore()
    for x, icon in ((left, glyph), (right, end_icon)):
        p.setPen(QPen(_alpha(ink, 81), 1))
        p.setBrush(_alpha(ink, 25 if x == left else 48))
        p.drawEllipse(QPointF(x, center), 19, 19)
        if icon:
            _icon(p, icon, x - 10, center, 20, ink)
        else:
            p.setPen(QPen(_alpha(_ink(), 72), 1))
            p.setBrush(tone)
            p.drawEllipse(QPointF(x, center), 10, 10)

class EmptyRuleArt(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(146)

    def paintEvent(self, event):
        center = self.width() / 2
        span = min(206, center - 32)
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            accent = _ink("accent_start")
            _draw_connection(p, center - span, center + span, 100, accent, "clock-3", "lightbulb", accent, 40)



class RuleSwitch(AccentSwitch):
    def __init__(self):
        super().__init__()
        self.setFixedSize(44, 26)

    def _accent(self):
        return QColor("#599fea" if theme_manager.is_dark else "#196ece")


class RuleSurface(QPushButton):
    """The whole background is a native edit button, not a mouse-only hot spot."""

    def __init__(self, title, trigger, action, icon, tone, end_icon, background):
        super().__init__()
        self.title = title
        self.trigger = trigger
        self.action = action
        self.glyph = icon
        self.tone = QColor(tone)
        self.end_icon = end_icon
        self.background = background
        self.running = True
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAttribute(Qt.WA_Hover)
        self.setAutoDefault(False)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def sizeHint(self):
        return QSize(380, 182)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            if not event.isAutoRepeat():
                self.click()
            return
        super().keyPressEvent(event)

    def paintEvent(self, event):
        dark = theme_manager.is_dark
        base = QColor("#1b1c1f" if dark else "#ffffff")
        tone = self.tone if self.running else QColor("#9da1ab")
        ink = QColor.fromHsl(tone.hslHue(), tone.hslSaturation(), 195 if dark else 72)
        w, h = self.width(), self.height()
        pad = 22 if w >= 460 else 16
        hot = self.underMouse() or self.hasFocus()
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
            p.setPen(Qt.NoPen)
            p.setBrush(base)
            p.drawRoundedRect(rect, 9, 9)
            wash = QLinearGradient(0, 0, w, h)
            wash.setColorAt(0, _alpha(tone, 35 if self.running else 8))
            wash.setColorAt(.64, _alpha(tone, 0))
            wash.setColorAt(1, _alpha(tone, 14 if self.running else 4))
            p.setBrush(wash)
            border = _ink("accent_start") if self.hasFocus() else _alpha(ink, 143 if hot else 59)
            p.setPen(QPen(border, 2 if self.hasFocus() else 1))
            p.drawRoundedRect(rect, 9, 9)
            if hot:
                _icon(p, "pencil", w - 91, 29, 16, _ink("text_soft"))
            if not self.running:
                p.setOpacity(.63)
            title_font = _font(self, 17)
            title_font.setWeight(QFont.DemiBold)
            p.setFont(title_font)
            p.setPen(_ink())
            width = w - pad - 104
            title = p.fontMetrics().elidedText(self.title, Qt.ElideRight, width)
            p.drawText(QRectF(pad, 12, width, 32), Qt.AlignLeft | Qt.AlignVCenter, title)
            _draw_connection(
                p, pad + 19, w - pad - 19, h / 2 + 1, ink, self.glyph, self.end_icon, tone, min(27, (h - 96) * .42)
            )
            x = pad
            if self.background:
                _icon(p, "monitor", pad, h - 28, 15, _ink("text_soft"))
                x += 22
            p.setFont(_font(self, 13))
            room = w - pad - x - 15
            trigger_w = p.fontMetrics().horizontalAdvance(self.trigger) + 2
            label_font = _font(self, 13, True)
            p.setFont(label_font)
            action_w = min(max(room - trigger_w, room // 2), p.fontMetrics().horizontalAdvance(self.action) + 3)
            action = p.fontMetrics().elidedText(self.action, Qt.ElideRight, action_w)
            p.setPen(ink)
            p.drawText(QRectF(w - pad - action_w, h - 40, action_w, 24), Qt.AlignRight | Qt.AlignVCenter, action)
            p.setFont(_font(self, 13))
            p.setPen(_ink("text_soft"))
            trigger = p.fontMetrics().elidedText(self.trigger, Qt.ElideRight, room - action_w)
            p.drawText(QRectF(x, h - 40, room - action_w, 24), Qt.AlignLeft | Qt.AlignVCenter, trigger)


class RuleCard(QWidget):
    def __init__(self, rule_id, edit):
        super().__init__()
        self.rule_id = rule_id
        self.edit = edit
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(edit)
        self.toggle = RuleSwitch()
        self.toggle.setParent(self)
        self.setFocusProxy(edit)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.toggle.move(self.width() - 62, 16)


class RuleGallery(QWidget):
    """Let the main page scroll rather than nesting a second scroll view."""

    GAP = 14

    def __init__(self):
        super().__init__()
        self.cards = []
        self._card_height = 185

    def set_cards(self, cards):
        for old in self.cards:
            old.hide()
            old.deleteLater()
        self.cards = cards
        for card in cards:
            card.setParent(self)
            card.show()
        self._arrange()

    def fit_height(self, window_height):
        self._card_height = min(216, max(154, (window_height - 308) // 3))
        self._arrange()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._arrange()

    def _arrange(self):
        columns = 2 if self.width() >= 770 else 1
        rows = (len(self.cards) + columns - 1) // columns
        width = (self.width() - self.GAP * (columns - 1)) // columns
        height = self._card_height
        self.setFixedHeight(max(0, rows * (height + self.GAP) - self.GAP))
        for i, card in enumerate(self.cards):
            row, col = divmod(i, columns)
            card.setGeometry(col * (width + self.GAP), row * (height + self.GAP), width, height)
