"""Shared surfaces and controls for modal Studio tools."""

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel

from app.localization import localization_manager
from app.theme import overlay_panel_colors, theme_manager
from app.widgets.studio_action import StudioAction
from app.widgets.sync_controls import _glyph, _ink


class StudioPanel(QFrame):
    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TranslucentBackground)

    def fit_content(self):
        # A fixed-width panel in a centered layout may only get a single line
        # per wrapped label. Measure the polished layout at its actual width.
        self.ensurePolished()
        layout = self.layout()
        layout.invalidate()
        height = layout.totalHeightForWidth(self.width())
        if height > 0:
            self.setFixedHeight(height)

    def paintEvent(self, event):
        dark = theme_manager.is_dark
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            top, bottom = overlay_panel_colors()
            # Flatten the theme's two stops into a single opaque surface.
            channels = zip(top.getRgb()[:3], bottom.getRgb()[:3], strict=True)
            fill = QColor.fromRgb(*[(a + b) // 2 for a, b in channels])
            p.setBrush(fill)
            p.setPen(QPen(QColor("#404249" if dark else "#d7dbe2"), 1))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 16, 16)


def dialog_header(title, icon, dismiss, *, danger=False, close_control=None):
    row = QHBoxLayout()
    row.setSpacing(10)
    if icon:
        mark = QLabel()
        color = _ink("accent_start" if theme_manager.is_dark else "accent_end")
        if danger:
            color = QColor("#ff9095" if theme_manager.is_dark else "#b11d35")
        mark.setPixmap(_glyph(icon, 21, mark.devicePixelRatioF(), color.rgba()))
        row.addWidget(mark)
    title.setTextFormat(Qt.PlainText)
    title.setWordWrap(True)
    title.setStyleSheet(f"font-size: 19px; font-weight: 600; color: {theme_manager.palette['text']};")
    row.addWidget(title, 1)
    row.addWidget(close_control if close_control is not None else close_button(dismiss))
    return row


def close_button(callback):
    button = StudioAction("", "x")
    button.setAccessibleName(localization_manager.t("dialog.close"))
    button.setAutoDefault(False)
    button.clicked.connect(callback)
    return button
