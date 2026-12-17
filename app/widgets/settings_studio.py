"""Native controls for the settings overview."""

from __future__ import annotations

from math import cos, pi, sin

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QAbstractButton, QSizePolicy, QWidget

from app.theme import theme_manager
from app.widgets.static_popup_combo_box import StaticPopupComboBox
from app.widgets.sync_controls import _font, _highlight, _icon, _ink


class StripBanner(QWidget):
    """The ribbon is decorative, not a reading from the light. Cache it between paints."""

    def __init__(self, *, preview_offline=True):
        super().__init__()
        self._preview_offline = preview_offline
        self.ribbon_labels = ()
        self._key = None
        self.connected = False

    def paintEvent(self, event):
        start = max(self.width() * .32, self.layout().minimumSize().width() - 22)
        for label in self.ribbon_labels:
            if not label.isHidden():
                start = max(start, label.x() + label.fontMetrics().horizontalAdvance(label.text()) + 16)
        key = self.size(), self.devicePixelRatioF(), theme_manager.is_dark, self.connected, start
        if key != self._key:
            self._key = key
            ratio = self.devicePixelRatioF()
            self._art = QPixmap(self.size() * ratio)
            self._art.setDevicePixelRatio(ratio)
            self._art.fill(Qt.transparent)
            with QPainter(self._art) as painter:
                painter.setRenderHint(QPainter.Antialiasing)
                self._draw(painter, start)
        with QPainter(self) as painter:
            painter.drawPixmap(0, 0, self._art)

    def _draw(self, p, start):
        dark = theme_manager.is_dark
        box = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        bg = QLinearGradient(box.topLeft(), box.bottomRight())
        bg.setColorAt(0, QColor("#1b1d21" if dark else "#ffffff"))
        bg.setColorAt(.65, QColor("#152337" if dark else "#e2efff"))
        bg.setColorAt(1, QColor("#25253f" if dark else "#e8e9ff"))
        p.save()
        clip = QPainterPath()
        clip.addRoundedRect(box, 11, 11)
        p.setClipPath(clip)
        if not self.connected:
            p.setOpacity(.38)
        if self.connected or self._preview_offline:
            self._ribbon(p, start)
        p.restore()
        p.setCompositionMode(QPainter.CompositionMode_DestinationOver)
        p.setPen(QPen(QColor("#40506a" if dark else "#b1cbed"), 1))
        p.setBrush(bg)
        p.drawRoundedRect(box, 11, 11)

    def _ribbon(self, p, start):
        dark = theme_manager.is_dark
        w, h = self.width() - start, self.height()
        if w < 160:
            return
        scale = min(1.2, w / 420, h / 180)
        p.translate(start, 0)
        wave = QPainterPath()
        for x in range(round(w) + 32):
            t = x / w
            y = h * (.52 + .26 * cos((t - .05) * pi * 2.83) + .05 * sin(t * 11) - .07 * t)
            if x:
                wave.lineTo(x, y)
            else:
                wave.moveTo(x, y)
        ribbon = QLinearGradient(0, 0, w, 0)
        ribbon.setColorAt(0, QColor("#4099ff"))
        ribbon.setColorAt(.35, QColor("#64bcff"))
        ribbon.setColorAt(.7, QColor("#848dff"))
        ribbon.setColorAt(1, QColor("#c397ff"))
        p.setBrush(Qt.NoBrush)
        for width in range(28, 91, 4):
            color = QColor("#7aa8ff")
            color.setAlpha(round((102 - width) * (.22 if dark else .15)))
            p.setPen(QPen(color, width * scale))
            p.drawPath(wave)
        for width, brush in [(24, QColor("#5e78bb")), (21, QColor("#cfeeff")), (19, ribbon)]:
            p.setPen(QPen(brush, width * scale))
            p.drawPath(wave)
            p.translate(0, -.55 * scale)
        p.setPen(Qt.NoPen)
        # Uniform spacing along the arc, even on the steep bends.
        distance = 0
        length = wave.length()
        while distance < length:
            t = wave.percentAtLength(distance)
            position = wave.pointAtPercent(t)
            p.save()
            p.translate(position)
            p.rotate(-wave.angleAtPercent(t))
            p.scale(scale, scale)
            for size, alpha in ((17, 26), (12, 100), (8, 205)):
                p.setBrush(QColor(246, 253, 255, alpha))
                p.drawRoundedRect(QRectF(-size / 2, -size / 2, size, size), 2, 2)
            for y in (-5, 0, 5):
                p.drawRoundedRect(QRectF(13, y - 1, 4, 2), 1, 1)
            p.restore()
            distance += 30 * scale
        p.resetTransform()
        p.setOpacity(1)
        fade = QLinearGradient(start, 0, start + w * .32, 0)
        fade.setColorAt(0, QColor(0, 0, 0, 0))
        fade.setColorAt(1, QColor(0, 0, 0, 255))
        p.setCompositionMode(QPainter.CompositionMode_DestinationIn)
        p.fillRect(self.rect(), fade)


class SettingsCombo(StaticPopupComboBox):
    def __init__(self, host, *, stretch=False):
        super().__init__(lambda: host._theme_tokens, lambda: host._is_dark)

        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(host._sz(36))
        if stretch:
            self.setObjectName("deviceCombo")
            self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            self.setMinimumWidth(100)
        else:
            self.setObjectName("languageCombo")
            self.setFixedWidth(host._sz(198))

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(QPen(_ink("accent_start" if self.hasFocus() else "field_border"), 1))
            p.setBrush(_ink("list_hover" if self.underMouse() else "surface_soft"))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 8, 8)
            _icon(p, "chevron-down", self.width()-24, self.height()/2, 15, _ink("text_soft"))
            p.setPen(_ink())
            p.setFont(_font(self, 13))
            rect = self.rect().adjusted(12, 0, -29, 0)
            p.drawText(rect, Qt.AlignLeft | Qt.AlignVCenter,
                       p.fontMetrics().elidedText(self.currentText() or self.placeholderText(), Qt.ElideRight, rect.width()))


class ThemeChoice(QAbstractButton):
    def __init__(self, mode):
        super().__init__()
        self.mode = mode
        self.setCheckable(True)
        self.setAutoExclusive(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def sizeHint(self):
        return QSize(94, 94)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            r = QRectF(self.rect()).adjusted(5, 6, -5, -28)
            mask = QPainterPath()
            mask.addRoundedRect(r, 6, 6)
            p.setPen(Qt.NoPen)
            for dark in (True, False):
                if self.mode == ("light" if dark else "dark"):
                    continue
                p.save()
                p.setClipPath(mask)
                if self.mode == "auto":
                    half = r.width() / 2
                    p.setClipRect(r.adjusted(half if dark else 0, 0, 0 if dark else -half, 0),
                                  Qt.IntersectClip)
                bg = QLinearGradient(r.topLeft(), r.bottomRight())
                bg.setColorAt(0, QColor("#284464" if dark else "#d7f0ff"))
                bg.setColorAt(1, QColor("#544986" if dark else "#9cbefa"))
                p.fillRect(r, bg)
                x, y = r.left() + .13 * r.width(), r.top() + 11
                frame = QRectF(x, y, .74 * r.width(), r.height())
                p.setBrush(QColor("#161d2d" if dark else "#f9fbff"))
                p.drawRoundedRect(frame, 5, 5)
                p.setBrush(QColor("#2a3142" if dark else "#e6edf9"))
                p.drawRoundedRect(QRectF(x, y, frame.width() * .31, r.height()), 4, 4)
                p.fillRect(QRectF(x+4, y+13, frame.width()*.31-8, 4), QColor("#77a2da"))
                bar = QRectF(x+frame.width()*.39, y+10, frame.width()*.53, 10)
                glow = QLinearGradient(bar.topLeft(), bar.topRight())
                glow.setColorAt(0, QColor("#51bdff"))
                glow.setColorAt(1, QColor("#ad9aff"))
                p.setBrush(glow)
                p.drawRoundedRect(bar, 2, 2)
                p.setBrush(QColor(130, 144, 174, 60))
                p.drawRoundedRect(bar.translated(0, 17), 2, 2)
                p.restore()
            if self.isChecked() or self.hasFocus() or self.underMouse():
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(_ink("accent_start" if self.isChecked() else "text_soft"), 2 if self.isChecked() else 1))
                p.drawRoundedRect(r.adjusted(-3, -3, 3, 3), 9, 9)
            selected = _ink("accent_start") if theme_manager.is_dark else QColor("#155fa6")
            p.setPen(selected if self.isChecked() else _ink("text_soft"))
            p.setFont(_font(self, 12, self.isChecked()))
            p.drawText(self.rect().adjusted(0, self.height()-23, 0, 0), Qt.AlignCenter, self.text())


class SettingLink(QAbstractButton):
    def __init__(self, glyph, tint, *, fold=False):
        super().__init__()
        self.glyph = glyph
        self.tint = tint
        self.hint = ""
        self.setCheckable(fold)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def sizeHint(self):
        return QSize(180, 51)

    def paintEvent(self, event):
        with QPainter(self) as p:
            _highlight(p, QRectF(self.rect()), self.hasFocus(), self.underMouse())
            mid = self.height()/2
            color = QColor(self.tint)
            if not theme_manager.is_dark:
                color = color.darker(165)
            _icon(p, self.glyph, 10, mid, 18, color)
            p.setFont(_font(self, 14, True))
            p.setPen(_ink())
            width = self.width()-66
            title = p.fontMetrics().elidedText(self.text(), Qt.ElideRight, width)
            p.drawText(QRectF(39, mid-10-(9 if self.hint else 0), width, 20),
                       Qt.AlignLeft | Qt.AlignVCenter, title)
            title_width = p.fontMetrics().horizontalAdvance(title)
            if self.hint:
                p.setPen(_ink("text_soft"))
                p.setFont(_font(self, 12))
                p.drawText(QRectF(39, mid+1, self.width()-47, 19), Qt.AlignLeft | Qt.AlignVCenter,
                           p.fontMetrics().elidedText(self.hint, Qt.ElideRight, self.width()-47))
            if self.isCheckable():
                _icon(p, "chevron-up" if self.isChecked() else "chevron-down",
                      45+title_width, mid-(9 if self.hint else 0), 14, _ink("text_soft"))
            else:
                p.translate(self.width()-14, mid)
                p.rotate(-90)
                _icon(p, "chevron-down", -8, 0, 16, _ink("text_soft"))
