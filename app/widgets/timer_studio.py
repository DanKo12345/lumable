"""Light timer previews and editable values for the timer studio."""

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget

from app.theme import theme_manager
from app.timers import SLEEP, ramp_level
from app.widgets.color_swatch import ColorSwatch
from app.widgets.sync_controls import _font, _icon, _ink
from app.widgets.time_button import TimeButton
from app.widgets.value_chip import ValueChip


def _alpha(color, value):
    tinted = QColor(color)
    tinted.setAlpha(value)
    return tinted


def _violet():
    return QColor("#b1afff" if theme_manager.is_dark else "#5550b6")


class StudioLabel(QLabel):
    def __init__(self, text, *, icon="", title=False, soft=False):
        super().__init__(text)
        self.icon = icon
        self.title = title
        self.soft = soft
        self.setContentsMargins((30 if title else 28) if icon else 0, 0, 0, 0)
        self.setMinimumHeight(26 if title else 21)

    def _label_font(self):
        font = _font(self, 17 if self.title else 13)
        if self.title:
            font.setWeight(QFont.DemiBold)
        return font

    def sizeHint(self):
        metrics = QFontMetrics(self._label_font())
        width = metrics.horizontalAdvance(self.text()) + self.contentsMargins().left() + 3
        return QSize(width, max(metrics.height(), self.minimumHeight()))

    def minimumSizeHint(self):
        return self.sizeHint()

    def paintEvent(self, event):
        with QPainter(self) as p:
            if self.icon:
                tint = _ink("text_soft")
                if self.icon == "moon":
                    tint = _violet()
                elif self.icon == "sunrise":
                    tint = QColor("#ffba7d" if theme_manager.is_dark else "#ae560f")
                _icon(p, self.icon, 0, self.height() / 2, 20 if self.title else 17, tint)
            p.setFont(self._label_font())
            p.setPen(_ink("text_soft" if self.soft else "text"))
            p.drawText(self.contentsRect(), Qt.AlignLeft | Qt.AlignVCenter, self.text())


class TimerPair(QWidget):
    def __init__(self, sleep, sunrise):
        super().__init__()
        self.cards = QHBoxLayout(self)
        self.cards.setContentsMargins(0, 0, 0, 0)
        self.cards.setSpacing(16)
        self.cards.addWidget(sleep, 1)
        self.cards.addWidget(sunrise, 1)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        minimum = max(self.cards.itemAt(i).minimumSize().width() for i in range(2))
        stacked = event.size().width() < 2 * minimum + self.cards.spacing()
        direction = QHBoxLayout.TopToBottom if stacked else QHBoxLayout.LeftToRight
        if self.cards.direction() != direction:
            self.cards.setDirection(direction)
            self.updateGeometry()


class TimerCard(QWidget):
    def __init__(self, kind):
        super().__init__()
        self.kind = kind
        self.setMinimumWidth(390)
        self.setMinimumHeight(350)
        self.setMaximumHeight(480)

    def paintEvent(self, event):
        dark = theme_manager.is_dark
        tint = _violet() if self.kind == SLEEP else QColor("#ffb066")
        gradient = QLinearGradient(0, 0, self.width() * .25, self.height())
        base = QColor("#191b1e" if dark else "#ffffff")
        gradient.setColorAt(0, _alpha(tint, 20 if dark else 24))
        gradient.setColorAt(.95, _alpha(tint, 0))
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            rect = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
            p.setPen(Qt.NoPen)
            p.setBrush(base)
            p.drawRoundedRect(rect, 8, 8)
            p.setBrush(gradient)
            p.setPen(QPen(_alpha(tint, 76 if self.property("active") else 48), 1))
            p.drawRoundedRect(rect, 8, 8)
            p.setPen(_ink("surface_line"))
            p.drawLine(1, self.height() - 64, self.width() - 1, self.height() - 64)


class RampPreview(QWidget):
    def __init__(self, kind):
        super().__init__()
        self.kind = kind
        self.start = self.end = ""
        self.color = QColor()
        self.fraction = None
        self.setMinimumHeight(102)

    def configure(self, start, end, color=None):
        self.start, self.end = start, end
        self.color = QColor(color) if color is not None else QColor()
        self.update()

    def set_progress(self, fraction):
        if fraction != self.fraction:
            self.fraction = fraction
            self.update()

    def paintEvent(self, event):
        dark = theme_manager.is_dark
        tint = _violet() if self.kind == SLEEP else QColor(self.color)
        line = QColor(tint)
        # Keep the outline readable even for near-black or white wake colours.
        luma = .213 * tint.red() + .715 * tint.green() + .072 * tint.blue()
        if dark and luma < 165:
            line = QColor.fromHsl(tint.hslHue(), tint.hslSaturation(), 202)
        elif not dark and luma > 125:
            line = QColor.fromHsl(tint.hslHue(), tint.hslSaturation(), 99)
        x, y = 9, 12
        w, h = self.width() - 2 * x, self.height() - y - 36
        base = y + h

        def point(fraction, scale=1):
            level = ramp_level(fraction, 1, kind=self.kind)
            return QPointF(x + w * fraction, base - h * level * scale)

        def curve(scale):
            # The cubic with horizontal end tangents is exactly smoothstep.
            a, b = point(0, scale), point(1, scale)
            path = QPainterPath(a)
            path.cubicTo(x + w / 3, a.y(), x + w * 2 / 3, b.y(), b.x(), b.y())
            return path

        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            outline = curve(1)
            fill = QPainterPath(outline)
            fill.lineTo(x + w, base)
            fill.lineTo(x, base)
            gradient = QLinearGradient(0, y, 0, base)
            gradient.setColorAt(0, _alpha(tint, 70))
            gradient.setColorAt(1, _alpha(tint, 0))
            p.fillPath(fill, gradient)
            for i in range(1, 28):
                p.setPen(QPen(_alpha(line, round(114 * (1 - i / 28) ** 2)), .9))
                p.drawPath(curve(1 - i / 32))
            for width, opacity in ((14, 8), (9, 15), (5, 28), (2.5, 255)):
                p.setPen(QPen(_alpha(line, opacity), width))
                p.drawPath(outline)
            p.setPen(_ink("field_border"))
            for i in range(33):
                tick = x + w * i / 32
                p.drawLine(QPointF(tick, base + 3), QPointF(tick, base + (9 if i % 8 == 0 else 6)))
            p.setBrush(QColor("#191b1e" if dark else "#ffffff"))
            p.setPen(QPen(line, 1.8))
            for end in (0, 1):
                p.drawEllipse(point(end), 4.5, 4.5)
            if self.fraction is not None:
                dot = point(self.fraction)
                p.setPen(QPen(_alpha(line, 170), 1.2))
                p.drawLine(dot, QPointF(dot.x(), base + 8))
                p.setBrush(line)
                p.setPen(QPen(_ink("text"), 1.5))
                p.drawEllipse(dot, 5.5, 5.5)
            p.setFont(_font(self, 13))
            p.setPen(_ink("text_soft"))
            p.drawText(self.rect(), Qt.AlignBottom | Qt.AlignLeft, self.start)
            p.drawText(self.rect(), Qt.AlignBottom | Qt.AlignRight, self.end)


def _paint_value(widget):
    with QPainter(widget) as p:
        p.setRenderHint(QPainter.Antialiasing)
        if widget.hasFocus():
            p.setPen(QPen(_ink("accent_start"), 1.5))
            p.drawRoundedRect(widget.rect().adjusted(1, 1, -1, -1), 6, 6)
        value, _, unit = widget.text().partition(" ")
        font = _font(widget, 49)
        font.setWeight(QFont.DemiBold)
        p.setFont(font)
        p.setPen(_ink())
        p.drawText(2, 50, value)
        x = p.fontMetrics().horizontalAdvance(value) + 10
        if unit:
            p.setFont(_font(widget, 19, True))
            p.drawText(x, 50, unit)
            x += p.fontMetrics().horizontalAdvance(unit)
        if widget.isEnabled():
            _icon(p, "pencil", x + 12, 32, 14, _ink("accent_start" if widget.underMouse() else "muted"))


class SleepDuration(ValueChip):
    def __init__(self):
        super().__init__("")
        self.setObjectName("sleepDuration")
        self.setFixedSize(205, 64)

    def paintEvent(self, event):
        _paint_value(self)


def _paint_field(widget):
    with QPainter(widget) as p:
        p.setRenderHint(QPainter.Antialiasing)
        if not widget.isEnabled():
            p.setOpacity(.55)
        border = _ink("accent_start" if widget.hasFocus() else "field_border")
        p.setPen(QPen(border, 1.5 if widget.hasFocus() else 1))
        p.setBrush(_ink("field_alt" if widget.underMouse() else "field"))
        p.drawRoundedRect(QRectF(widget.rect()).adjusted(1, 1, -1, -1), 8, 8)
        p.setFont(_font(widget, 15, True))
        p.setPen(_ink())
        p.drawText(widget.rect(), Qt.AlignCenter, widget.text())


class ScheduleTime(TimeButton):
    def paintEvent(self, event):
        _paint_field(self)


class WakeDuration(ValueChip):
    def __init__(self):
        super().__init__("")
        self.setObjectName("wakeDuration")
        self.setFixedSize(84, 36)

    def paintEvent(self, event):
        _paint_field(self)


class WakeColor(ColorSwatch):
    def __init__(self):
        super().__init__(lambda: theme_manager.palette, flat=True)
        self.setFixedSize(28, 28)
        self.setFocusPolicy(Qt.StrongFocus)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Space, Qt.Key_Enter, Qt.Key_Return):
            if not event.isAutoRepeat():
                self.clicked.emit()
            return
        super().keyPressEvent(event)

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.hasFocus():
            with QPainter(self) as p:
                p.setRenderHint(QPainter.Antialiasing)
                p.setPen(QPen(_ink("accent_start"), 2))
                p.drawEllipse(self.rect().adjusted(1, 1, -1, -1))


class WakeTime(TimeButton):
    def __init__(self):
        super().__init__("07:00")
        self.setFixedSize(175, 64)

    def paintEvent(self, event):
        _paint_value(self)


class SleepButton(QPushButton):
    def __init__(self, minutes=None):
        super().__init__(str(minutes) if minutes else "")
        self.minutes = minutes
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(37 if minutes else 116, 34 if minutes else 36)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            if not self.isEnabled():
                p.setOpacity(.48)
            accent = _violet()
            active = self.isChecked() or not self.minutes
            hover = self.underMouse() and self.isEnabled()
            radius = 6 if self.minutes else 18
            p.setBrush(_alpha(accent, 68 if hover else 38) if active else _ink("field_alt" if hover else "field"))
            border = _alpha(accent, 135 if self.minutes else 68) if active else _alpha(accent, 0)
            p.setPen(QPen(accent if self.hasFocus() else border, 1.5 if self.hasFocus() else 1))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), radius, radius)
            p.setFont(_font(self, 13, True))
            p.setPen(accent if active else _ink())
            if not self.minutes:
                x = (self.width() - p.fontMetrics().horizontalAdvance(self.text()) - 20) / 2
                _icon(p, "circle-stop" if self.isChecked() else "circle-play", x, self.height() / 2, 15, accent)
            p.drawText(self.rect().adjusted(0 if self.minutes else 20, 0, 0, 0), Qt.AlignCenter, self.text())
