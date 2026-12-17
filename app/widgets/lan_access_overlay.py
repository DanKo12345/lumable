from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QEvent, QPoint, QPropertyAnimation, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QGraphicsOpacityEffect, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from app.theme import theme_manager
from app.widgets.animation_helpers import play_or_complete
from app.widgets.studio_action import StudioAction
from app.widgets.studio_dialog import StudioPanel, dialog_header


class _Panel(StudioPanel):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedWidth(510)


class LanAccessOverlay(QWidget):
    """Asks for deliberate consent before exposing the API on the LAN."""

    accepted = Signal()
    closed = Signal()

    def __init__(self, labels: dict[str, str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFocusPolicy(Qt.StrongFocus)
        self._fade_anim: QPropertyAnimation | None = None
        self._panel_anim: QPropertyAnimation | None = None
        if parent is not None:
            self.setGeometry(parent.rect())
        self._apply_style()

        self._opacity_effect = QGraphicsOpacityEffect(self)
        self._opacity_effect.setOpacity(0.0)
        self.setGraphicsEffect(self._opacity_effect)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addStretch(1)
        self._panel = _Panel(self)
        layout.addWidget(self._panel, 0, Qt.AlignCenter)
        layout.addStretch(1)

        panel_layout = QVBoxLayout(self._panel)
        panel_layout.setContentsMargins(24, 18, 24, 20)
        panel_layout.setSpacing(8)

        title = QLabel(labels["title"], self._panel)
        title.setObjectName("lanTitle")
        panel_layout.addLayout(dialog_header(title, "network", self.close_overlay))

        body = QLabel(labels["body"], self._panel)
        body.setObjectName("lanBody")
        body.setWordWrap(True)
        panel_layout.addWidget(body)

        note = QLabel(labels["note"], self._panel)
        note.setObjectName("lanNote")
        note.setWordWrap(True)
        panel_layout.addWidget(note)
        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 12, 0, 0)
        buttons.addStretch(1)
        buttons.setSpacing(10)
        cancel = StudioAction(labels["cancel"], role="ghost", parent=self._panel)
        cancel.setMinimumWidth(115)
        cancel.clicked.connect(self.close_overlay)
        allow = StudioAction(labels["allow"], role="accent", parent=self._panel)
        allow.setMinimumWidth(115)
        allow.clicked.connect(self._accept)
        buttons.addWidget(cancel)
        buttons.addWidget(allow)
        panel_layout.addLayout(buttons)

    def _accept(self) -> None:
        self.accepted.emit()
        self.close_overlay()

    def open(self) -> None:
        parent = self.parentWidget()
        if parent is not None:
            self.setGeometry(parent.rect())
            parent.installEventFilter(self)
        self._panel.fit_content()
        self.show()
        self.raise_()
        self.setFocus(Qt.PopupFocusReason)
        self.layout().activate()
        end_pos = self._panel.pos()
        self._panel.move(end_pos + QPoint(0, 14))
        self._opacity_effect.setOpacity(0.0)
        self._fade_anim = QPropertyAnimation(self._opacity_effect, b"opacity", self)
        self._fade_anim.setDuration(170)
        self._fade_anim.setStartValue(0.0)
        self._fade_anim.setEndValue(1.0)
        self._fade_anim.setEasingCurve(QEasingCurve.OutCubic)
        self._panel_anim = QPropertyAnimation(self._panel, b"pos", self)
        self._panel_anim.setDuration(210)
        self._panel_anim.setStartValue(end_pos + QPoint(0, 14))
        self._panel_anim.setEndValue(end_pos)
        self._panel_anim.setEasingCurve(QEasingCurve.OutCubic)
        play_or_complete(self._fade_anim)
        play_or_complete(self._panel_anim)

    def close_overlay(self) -> None:
        parent = self.parentWidget()
        if parent is not None:
            parent.removeEventFilter(self)
        self.hide()
        self.closed.emit()
        self.deleteLater()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(0, 0, 0, 48 if theme_manager.is_dark else 28))
        painter.drawRect(self.rect())

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Escape:
            self.close_overlay()
            return
        super().keyPressEvent(event)

    def eventFilter(self, watched, event) -> bool:
        if watched is self.parentWidget() and event.type() in {QEvent.Type.Resize, QEvent.Type.Move}:
            parent = self.parentWidget()
            if parent is not None:
                self.setGeometry(parent.rect())
        return super().eventFilter(watched, event)

    def _apply_style(self) -> None:
        palette = theme_manager.palette
        self.setStyleSheet(
            f"""
            #lanBody {{ color: {palette["text_soft"]}; font-size: 13px; font-weight: 500; }}
            #lanNote {{
                color: {palette["text_soft"]}; font-size: 12px; font-weight: 600;
                background: {palette["field_alt"]}; border: 1px solid {palette["field_border"]};
                border-radius: 10px; padding: 9px 12px;
            }}
            """
        )
