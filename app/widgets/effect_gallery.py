from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QAbstractButton, QGridLayout, QLabel, QScrollArea, QToolButton, QWidget

from app.theme import qcolor_from_token, theme_manager
from app.widgets.effect_art import EffectArt
from app.widgets.lucide_icon import lucide_renderer
from app.widgets.static_popup_combo_box import StaticPopupComboBox


@lru_cache(maxsize=80)
def glyph(name: str, color: str, size: int = 18) -> QIcon:
    pm = QPixmap(size * 2, size * 2)
    pm.setDevicePixelRatio(2)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    lucide_renderer(name).render(p, QRectF(0, 0, size, size))
    p.setCompositionMode(QPainter.CompositionMode_SourceIn)
    p.fillRect(0, 0, size, size, QColor(color))
    p.end()
    return QIcon(pm)


def ink(soft=False):
    return qcolor_from_token(theme_manager.palette["text_soft" if soft else "text"]).name()


def accent():
    return "#a5c9ff" if theme_manager.is_dark else "#235fba"


def tool(button, name, label, color=None):
    button.setIcon(glyph(name, color or ink(True)))
    button.setToolTip(label)
    button.setAccessibleName(label)
    button.setCursor(Qt.PointingHandCursor)


class EffectTitle(StaticPopupComboBox):
    """Keep the original model and keyboard picker, with a disclosure for the artwork."""

    disclosure = Signal()

    def __init__(self, host):
        super().__init__(lambda: host._theme_tokens, lambda: host._is_dark)
        self.expanded = False
        self.setMaxVisibleItems(5)
        self.setMinimumHeight(38)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizeAdjustPolicy(self.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.disclosure.emit()
            event.accept()
        else:
            super().mousePressEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Space, Qt.Key_Enter):
            self.disclosure.emit()
            return
        super().keyPressEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if self.hasFocus():
            p.setPen(QColor(accent()))
            p.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 6, 6)
        font = QFont(self.font())
        font.setPixelSize(18)
        font.setWeight(QFont.DemiBold)
        p.setFont(font)
        p.setPen(QColor(ink()))
        name = p.fontMetrics().elidedText(self.currentText(), Qt.ElideRight, max(0, self.width() - 36))
        p.drawText(self.rect().adjusted(5, 0, -25, 0), Qt.AlignVCenter | Qt.AlignLeft, name)
        arrow = "chevron-up" if self.expanded else "chevron-down"
        at = p.fontMetrics().horizontalAdvance(name) + 12
        glyph(arrow, ink(True)).paint(p, at, (self.height() - 16) // 2, 16, 16)


class EffectTile(QAbstractButton):
    def __init__(self, title, key, code, base, locked, parent):
        super().__init__(parent)
        self.key = key
        self.code = code
        self.locked = locked
        self.setText(title)
        self.setAccessibleName(title)
        self.setToolTip(title)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(158)
        self.art = EffectArt(self)
        self.art.set_source(key, code, base)
        self.marker = QLabel(self)
        self.marker.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.marker.setGeometry(12, 12, 21, 21)
        self.marker.setAlignment(Qt.AlignCenter)
        self.marker.setStyleSheet(f"background: {accent()}; border-radius: 10px;")
        self.marker.setPixmap(glyph("check", "#102038" if theme_manager.is_dark else "#ffffff", 15).pixmap(15, 15))
        self.marker.hide()
        self.favorite = QToolButton(self)
        self.favorite.setFixedSize(32, 32)
        self.favorite.setEnabled(not locked)
        self.favorite.setCheckable(not locked)
        self.current = False
        self.expanded = False

    def resizeEvent(self, event):
        self.art.setGeometry(2, 2, self.width() - 4, self.height() - 54)
        self.favorite.move(self.width() - 39, self.height() - 42)

    def enterEvent(self, event):
        self.art.animate(not self.locked)

    def leaveEvent(self, event):
        self.art.animate(self.current and not self.expanded)

    def select(self, current, expanded):
        self.current, self.expanded = current, expanded
        self.marker.setVisible(current)
        self.art.animate((current and not expanded) or (self.underMouse() and not self.locked))
        self.update()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.click()
        else:
            super().keyPressEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        dark = theme_manager.is_dark
        marked = self.current or self.hasFocus()
        edge = accent() if marked else ("#35373c" if dark else "#d7dbe3")
        p.setPen(QPen(QColor(edge), 2 if marked else 1))
        p.setBrush(QColor("#1c1e23" if dark else "#ffffff"))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 8, 8)
        font = QFont(self.font())
        font.setPixelSize(15)
        font.setWeight(QFont.DemiBold)
        p.setFont(font)
        p.setPen(QColor(ink()))
        rect = self.rect().adjusted(14, self.height() - 52, -40, 0)
        label = p.fontMetrics().elidedText(self.text(), Qt.ElideRight, max(0, rect.width()))
        p.drawText(rect, Qt.AlignLeft | Qt.AlignVCenter, label)


class EffectGrid(QScrollArea):
    """A fixed toolbar above a scrollable library. Hidden rows take no space."""

    def __init__(self):
        super().__init__()
        self.setWidgetResizable(True)
        self.setFrameShape(QScrollArea.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setMinimumHeight(146)
        self.setWidget(QWidget())
        self.widget().setObjectName("effectTiles")
        self.grid = QGridLayout(self.widget())
        self.grid.setContentsMargins(0, 0, 3, 0)
        self.grid.setSpacing(14)
        self.grid.setAlignment(Qt.AlignTop)
        self.tiles = []
        self.columns = 0

    def clear_tiles(self):
        for tile in self.tiles:
            self.grid.removeWidget(tile)
            tile.hide()
            tile.deleteLater()
        self.tiles.clear()
        self.verticalScrollBar().setValue(0)

    def relayout(self, force=False):
        columns = min(4, max(1, (self.viewport().width() + 10) // 211))
        if self.columns == columns and not force:
            return
        self.columns = columns
        while self.grid.count():
            self.grid.takeAt(0)
        for col in range(4):
            self.grid.setColumnStretch(col, int(col < columns))
        for i, tile in enumerate(self.tiles):
            self.grid.addWidget(tile, i // columns, i % columns)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.relayout()
