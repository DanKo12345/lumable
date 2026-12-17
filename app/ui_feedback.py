from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QFrame, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from app.localization import localization_manager
from app.widgets.studio_action import StudioAction
from app.widgets.studio_dialog import StudioPanel, close_button
from app.widgets.timer_studio import StudioLabel


class UiFeedback:
    def __init__(
        self,
        parent: QWidget,
        theme_provider: Callable[[], dict[str, str]],
        translate: Callable[[str], str],
    ) -> None:
        self._parent = parent
        self._theme_provider = theme_provider
        self._translate = translate
        # Localize on demand in the current language, not on every BLE event.
        self._raw_log_messages: deque[str] = deque(maxlen=2000)
        self._last_error_message = ""
        self._last_error_time = 0.0

    def show_error(self, message: str) -> None:
        theme = self._theme_provider()
        message = localization_manager.normalize_error_message(message).strip()
        if not message:
            message = self._translate("error.unknown")
        # De-dupe: don't spam an identical modal (e.g. "connect first" fired on
        # every action while disconnected). The error is still logged separately.
        now = time.monotonic()
        if message == self._last_error_message and (now - self._last_error_time) < 2.5:
            return
        self._last_error_message = message
        self._last_error_time = now
        dialog = QDialog(self._parent, Qt.Dialog | Qt.FramelessWindowHint)
        dialog.setAttribute(Qt.WA_TranslucentBackground)
        dialog.setWindowTitle(self._translate("dialog.title"))
        dialog.setModal(True)
        dialog.setFixedWidth(440)
        root = QVBoxLayout(dialog)
        root.setContentsMargins(0, 0, 0, 0)
        panel = StudioPanel(dialog)
        root.addWidget(panel)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(22, 16, 22, 18)
        layout.setSpacing(12)

        bluetooth_off = message == self._translate("error.bluetooth_off") and "\n" in message
        title, body = message.split("\n", 1) if bluetooth_off else (dialog.windowTitle(), message)
        header = QHBoxLayout()
        header.addWidget(StudioLabel(title, icon="bluetooth" if bluetooth_off else "diagnostics", title=True))
        header.addStretch(1)
        header.addWidget(close_button(dialog.reject))
        layout.addLayout(header)

        label = QLabel(body)
        label.setTextFormat(Qt.PlainText)
        label.setWordWrap(True)
        label.setStyleSheet(f"color: {theme['text_soft']}; background: transparent; font-size: 14px;")
        scroll = QScrollArea()
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("QScrollArea, QScrollArea > QWidget { background: transparent; }")
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(label)
        scroll.setFixedHeight(min(210, max(24, label.heightForWidth(dialog.width() - 62) + 2)))
        layout.addWidget(scroll)

        ok = StudioAction(self._translate("dialog.ok"), "check", accent=True)
        ok.setMinimumWidth(94)
        ok.setDefault(True)
        ok.clicked.connect(dialog.accept)
        layout.addWidget(ok, 0, Qt.AlignRight)
        ok.setFocus()
        dialog.adjustSize()
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

    def log(self, message: str) -> None:
        self._raw_log_messages.append(message)

    def raw_log_messages(self) -> list[str]:
        return list(self._raw_log_messages)

    def localized_log_text(self) -> str:
        return "\n".join(localization_manager.normalize_status_message(message) for message in self._raw_log_messages)
