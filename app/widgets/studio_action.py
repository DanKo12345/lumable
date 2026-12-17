"""Compact actions shared by studio toolbars and settings."""

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QPushButton, QSizePolicy

from app.theme import theme_manager
from app.widgets.sync_controls import _font, _icon, _ink


class StudioAction(QPushButton):
    def __init__(self, label, icon="", *, accent=False, role=None, parent=None):
        super().__init__(label, parent)
        self.icon_name = icon
        self.set_role(role or ("accent" if accent else "ghost"))
        self.setFixedHeight(36)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.setCursor(Qt.PointingHandCursor)

    def set_icon_kind(self, icon):
        self.icon_name = icon
        self.updateGeometry()
        self.update()

    def set_role(self, role):
        self._role = role
        self.accent = role != "ghost"
        self.update()

    def sizeHint(self):
        if not self.text():
            return QSize(36, 36)
        return QSize(QFontMetrics(_font(self, 13, True)).horizontalAdvance(self.text()) + (54 if self.icon_name else 24), 36)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            accent = self.accent or self.isChecked()
            color = _ink("accent_start" if theme_manager.is_dark else "accent_end") if accent else _ink("text_soft")
            if not theme_manager.is_dark and accent:
                color = color.darker(125)
            if self._role == "danger":
                color = QColor("#ff9095" if theme_manager.is_dark else "#b11d35")
            elif self._role == "premium":
                color = QColor("#ffce78" if theme_manager.is_dark else "#88530c")
            if not self.isEnabled():
                p.setOpacity(.48)
            fill = QColor(color)
            fill.setAlpha(65 if self.isDown() else 46 if self.underMouse() else 31 if accent else 0)
            p.setBrush(fill)
            edge = QColor(color)
            edge.setAlpha(210 if self.hasFocus() else 74 if accent else 0)
            p.setPen(QPen(edge, 1.5))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 17, 17)
            p.setFont(_font(self, 13, True))
            p.setPen(color)
            if not self.text():
                _icon(p, self.icon_name, (self.width()-18)/2, self.height()/2, 18, color)
                return
            rect = self.rect()
            if self.icon_name:
                width = p.fontMetrics().horizontalAdvance(self.text())
                left = max(6, (self.width() - width - 24) / 2)
                _icon(p, self.icon_name, left, self.height()/2, 16, color)
                rect.adjust(24, 0, 0, 0)
            p.setPen(color)
            p.drawText(rect, Qt.AlignCenter, self.text())
