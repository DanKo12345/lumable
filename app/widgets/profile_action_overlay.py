from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QEvent, QPoint, QPropertyAnimation, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from app.theme import theme_manager
from app.widgets.accent_switch import AccentSwitch
from app.widgets.animation_helpers import play_or_complete
from app.widgets.studio_action import StudioAction
from app.widgets.studio_dialog import StudioPanel, dialog_header
from app.widgets.themed_line_edit import ThemedLineEdit


class _ProfileActionPanel(StudioPanel):
    def __init__(self, parent: QWidget | None = None, *, height: int = 248) -> None:
        super().__init__(parent)
        # Width is fixed for a stable dialog shape, but the height only sets a
        # floor: long localized messages must be able to grow the panel instead
        # of being clipped.
        self.setFixedWidth(460)
        self.setMinimumHeight(height)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Minimum)


class ProfileRenameOverlay(QWidget):
    nameSelected = Signal(str)
    closed = Signal()

    def __init__(self, labels: dict[str, str], current_name: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFocusPolicy(Qt.StrongFocus)
        self._labels = labels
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
        self._panel = _ProfileActionPanel(self, height=214)
        layout.addWidget(self._panel, 0, Qt.AlignCenter)
        layout.addStretch(1)

        panel_layout = QVBoxLayout(self._panel)
        panel_layout.setContentsMargins(24, 16, 24, 18)
        panel_layout.setSpacing(10)
        panel_layout.addLayout(dialog_header(QLabel(labels["title"]), "pencil", self.close_overlay))
        field_label = QLabel(labels["prompt"])
        field_label.setObjectName("profileActionFieldLabel")
        field_label.setWordWrap(True)
        self.name_input = ThemedLineEdit(self._panel)
        field_label.setBuddy(self.name_input)
        self.name_input.setObjectName("profileActionInput")
        self.name_input.setText(current_name)
        self.name_input.selectAll()
        self.name_input.returnPressed.connect(self._accept)
        panel_layout.addWidget(field_label)
        panel_layout.addWidget(self.name_input)
        panel_layout.addStretch(1)
        self._actions(panel_layout, labels["ok"], self._accept, "accent")

    def _actions(self, layout, label, accept, role):
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addStretch(1)
        self._cancel_button = StudioAction(self._labels["cancel"])
        self._cancel_button.clicked.connect(self.close_overlay)
        row.addWidget(self._cancel_button)
        self._confirm_button = StudioAction(label, "trash-2" if role == "danger" else "check", role=role)
        self._confirm_button.setMinimumWidth(96)
        self._confirm_button.clicked.connect(accept)
        row.addWidget(self._confirm_button)
        layout.addLayout(row)

    def open(self) -> None:
        parent = self.parentWidget()
        if parent is not None:
            self.setGeometry(parent.rect())
            parent.installEventFilter(self)
        self.show()
        self.raise_()
        self.setFocus(Qt.PopupFocusReason)
        self.name_input.setFocus(Qt.PopupFocusReason)
        self._start_open_animation()

    def _accept(self) -> None:
        self.nameSelected.emit(self.name_input.text())
        self.close_overlay()

    def _start_open_animation(self) -> None:
        self.layout().activate()
        end_pos = self._panel.pos()
        self._panel.move(end_pos + QPoint(0, 12))
        self._opacity_effect.setOpacity(0.0)
        self._fade_anim = QPropertyAnimation(self._opacity_effect, b"opacity", self)
        self._fade_anim.setDuration(170)
        self._fade_anim.setStartValue(0.0)
        self._fade_anim.setEndValue(1.0)
        self._fade_anim.setEasingCurve(QEasingCurve.OutCubic)
        self._panel_anim = QPropertyAnimation(self._panel, b"pos", self)
        self._panel_anim.setDuration(205)
        self._panel_anim.setStartValue(end_pos + QPoint(0, 12))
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
        painter.setBrush(QColor(0, 0, 0, 44 if theme_manager.is_dark else 26))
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
            #profileActionFieldLabel, #profileActionMessage {{
                color: {palette["text_soft"]};
                font-size: 14px;
                background: transparent;
            }}
            #profileMessageScroll, #profileMessageScroll > QWidget {{
                background: transparent;
                border: none;
            }}
            #profileActionInput:focus {{ border: 1px solid {palette["accent_start"]}; }}
            #profileActionInput {{
                background: {palette["field"]};
                border: 1px solid {palette["field_border"]};
                border-radius: 8px;
                color: {palette["text"]};
                padding: 0 14px;
                min-height: 40px;
                font-size: 14px;
                selection-background-color: {palette["list_sel"]};
                selection-color: {palette["text"]};
            }}
            """
        )


class ProfileConfirmOverlay(ProfileRenameOverlay):
    confirmed = Signal()

    def __init__(
        self,
        labels: dict[str, str],
        parent: QWidget | None = None,
        *,
        confirm_role: str = "accent",
        toggle_label: str = "",
        toggle_checked: bool = True,
    ) -> None:
        QWidget.__init__(self, parent)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFocusPolicy(Qt.StrongFocus)
        self._labels = labels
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
        self._panel = _ProfileActionPanel(self, height=192)
        layout.addWidget(self._panel, 0, Qt.AlignCenter)
        layout.addStretch(1)

        panel_layout = QVBoxLayout(self._panel)
        panel_layout.setContentsMargins(24, 16, 24, 18)
        panel_layout.setSpacing(12)
        self._title_label = QLabel(labels["title"])
        self._title_label.setMinimumHeight(36)
        danger = confirm_role == "danger"
        panel_layout.addLayout(dialog_header(
            self._title_label, "trash-2" if danger else "circle-dot", self.close_overlay, danger=danger
        ))
        message = QLabel(labels["message"])
        message.setObjectName("profileActionMessage")
        message.setTextFormat(Qt.PlainText)
        message.setWordWrap(True)
        message.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self._message_label = message

        # A compact scroll around the message: it sizes to the text and scrolls
        # only when a very long profile/device name would overflow the height the
        # window allows — so nothing is silently clipped, and no length limit has
        # to be imposed on names across storage/API/import. Heights set in open().
        msg_scroll = QScrollArea(self._panel)
        self._message_scroll = msg_scroll
        msg_scroll.setObjectName("profileMessageScroll")
        msg_scroll.setWidgetResizable(False)
        msg_scroll.setFrameShape(QFrame.NoFrame)
        msg_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        msg_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        msg_scroll.setAttribute(Qt.WA_TranslucentBackground)
        msg_scroll.viewport().setAutoFillBackground(False)
        msg_scroll.setFixedWidth(412)  # leave room for the scrollbar
        msg_scroll.setWidget(message)

        panel_layout.addStretch(1)
        panel_layout.addWidget(msg_scroll, 0, Qt.AlignHCenter)

        # Optional choice attached to the confirmation (e.g. whether the strip
        # being replaced stays connected). Checked by default so the existing
        # behaviour is what happens when the user just confirms.
        self._toggle = None
        if toggle_label:
            toggle = self._toggle = AccentSwitch()
            toggle.setChecked(toggle_checked)
            toggle.setAccessibleName(toggle_label)
            row = QHBoxLayout()
            text = QLabel(toggle_label)
            text.setWordWrap(True)
            text.setObjectName("profileActionFieldLabel")
            text.setBuddy(toggle)
            row.addWidget(text, 1)
            row.addWidget(toggle)
            panel_layout.addLayout(row)
            self._panel.setMinimumHeight(self._panel.minimumHeight() + 52)
        panel_layout.addStretch(1)
        self._actions(panel_layout, labels["confirm"], self._accept_confirm, confirm_role)

    def open(self) -> None:
        parent = self.parentWidget()
        if parent is not None:
            self.setGeometry(parent.rect())
            parent.installEventFilter(self)
        self.show()  # after show(), the stylesheet font is applied to the label
        self._fit_message_height()
        self.raise_()
        self.setFocus(Qt.PopupFocusReason)
        self._start_open_animation()

    def _fit_message_height(self) -> None:
        # The label always holds the full wrapped text; the scroll around it is
        # sized to the window. When the text is taller than the window allows,
        # the scroll shows a scrollbar instead of clipping — so even an
        # arbitrarily long profile/device name stays fully readable.
        if getattr(self, "_message_scroll", None) is None:
            return  # not built yet (an early resizeEvent during construction)
        message = self._message_label
        width = self._message_scroll.width() - 16
        wrapped = max(58, message.heightForWidth(width) + 4)
        message.setFixedSize(width, wrapped)
        visible = wrapped
        parent = self.parentWidget()
        if parent is not None:
            non_message = max(0, self._panel.minimumHeight() - 58)
            visible = max(58, min(wrapped, parent.height() - 24 - non_message))
        self._message_scroll.setFixedHeight(visible)
        # Cap the panel to the window so it can never overflow, regardless of when
        # the internal layout re-computes its size hint. The scroll already keeps
        # the message within this budget, so nothing is clipped.
        if parent is not None:
            self._panel.setMaximumHeight(max(self._panel.minimumHeight(), parent.height() - 24))
        self._panel.updateGeometry()
        self.layout().activate()

    def resizeEvent(self, event) -> None:
        # The base eventFilter resizes the overlay to the parent on every window
        # resize; recomputing here (rather than filtering the parent event
        # directly) reliably re-fits the message whenever the overlay's own size
        # changes — the window may have shrunk or grown.
        super().resizeEvent(event)
        self._fit_message_height()

    def toggle_checked(self) -> bool:
        """State of the optional choice; True when there is no toggle."""
        return True if self._toggle is None else bool(self._toggle.isChecked())

    def _accept_confirm(self) -> None:
        # Emitted before close_overlay, so a slot can still read toggle_checked().
        self.confirmed.emit()
        self.close_overlay()
