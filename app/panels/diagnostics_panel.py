from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QTextEdit, QVBoxLayout, QWidget

from app.panels.list_rows import Hairline, divider, list_container, list_row
from app.panels.types import PanelHost
from app.widgets.studio_action import StudioAction
from app.widgets.timer_studio import StudioLabel

_LOG_TINT = "#78a7ff"
_SCAN_TINT = "#65d7ca"
_UPDATE_TINT = "#c69aff"


class DiagnosticsOutput(QTextEdit):
    """Render a fresh snapshot on entry; coalesce bursts while visible."""

    refresh_due = Signal()

    def __init__(self) -> None:
        super().__init__()
        self._refresh = QTimer(self)
        self._refresh.setSingleShot(True)
        self._refresh.setInterval(150)
        self._refresh.timeout.connect(self._render_if_visible)

    def request_refresh(self) -> None:
        if self.isVisible() and not self.window().isMinimized() and not self._refresh.isActive():
            self._refresh.start()

    def _render_if_visible(self) -> None:
        if self.isVisible() and not self.window().isMinimized():
            self.refresh_due.emit()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._refresh.stop()
        self._render_if_visible()

    def hideEvent(self, event) -> None:
        self._refresh.stop()
        super().hideEvent(event)


class DiagnosticsSection(QWidget):
    def __init__(self, host):
        super().__init__()
        self.content_layout = QVBoxLayout(self)
        self.content_layout.setContentsMargins(5, 0, 5, 4)
        self.content_layout.setSpacing(12)
        self.title_label = StudioLabel(host._tr("diagnostics.title"), title=True, icon="diagnostics")
        self.subtitle_label = QLabel(host._tr("diagnostics.subtitle"))
        self.subtitle_label.setObjectName("deviceStripMeta")
        self.subtitle_label.setWordWrap(True)
        self.content_layout.addWidget(self.title_label)
        self.content_layout.addWidget(self.subtitle_label)


def build_diagnostics_section(host: PanelHost) -> DiagnosticsSection:
    host.diagnostics_card = DiagnosticsSection(host)
    report_header = QHBoxLayout()
    report_header.setContentsMargins(0, host._sz(2), 0, 0)
    report_header.setSpacing(host._sz(8))
    host.diagnostics_report_label = QLabel(host._tr("diagnostics.report_section"))
    host.diagnostics_report_label.setObjectName("sceneFormHeading")
    report_header.addWidget(host.diagnostics_report_label, 0, Qt.AlignVCenter)
    report_header.addStretch(1)

    host.copy_diagnostics_button = _icon_action(
        "copy", host._tr("diagnostics.copy"), host._tr("diagnostics.support_hint")
    )
    host.export_diagnostics_button = _icon_action(
        "download", host._tr("diagnostics.export"), host._tr("diagnostics.support_hint")
    )
    host.report_device_button = StudioAction(host._tr("diagnostics.report"), "send", accent=True)
    host.report_device_button.setToolTip(host._tr("diagnostics.report_hint"))
    report_header.addWidget(host.copy_diagnostics_button, 0, Qt.AlignVCenter)
    report_header.addWidget(host.export_diagnostics_button, 0, Qt.AlignVCenter)
    report_header.addWidget(host.report_device_button, 0, Qt.AlignVCenter)
    host.diagnostics_card.content_layout.addLayout(report_header)

    # Moving to another PC, or keeping what you built before reinstalling. Next
    # to the diagnostics export because both are "get something out of the app",
    # and both open the same kind of file dialog.
    backup_row = QHBoxLayout()
    backup_row.setSpacing(8)
    host.backup_label = QLabel(host._tr("backup.title"))
    host.backup_label.setObjectName("sceneFormHeading")
    host.backup_hint_label = QLabel(host._tr("backup.subtitle"))
    host.backup_hint_label.setObjectName("sliderLabel")
    host.backup_hint_label.setWordWrap(True)
    host.export_backup_button = StudioAction(host._tr("backup.export_action"), "upload")
    host.import_backup_button = StudioAction(host._tr("backup.import_action"), "download")
    backup_row.addWidget(host.backup_label, 0, Qt.AlignVCenter)
    backup_row.addStretch(1)
    backup_row.addWidget(host.export_backup_button, 0, Qt.AlignVCenter)
    backup_row.addWidget(host.import_backup_button, 0, Qt.AlignVCenter)
    host.diagnostics_output = DiagnosticsOutput()
    host.diagnostics_output.setObjectName("diagnosticsOutput")
    host.diagnostics_output.setReadOnly(True)
    host.diagnostics_output.setMinimumHeight(host._sz(190))
    host.diagnostics_output.verticalScrollBar().setSingleStep(18)
    host.diagnostics_card.content_layout.addWidget(host.diagnostics_output)

    host.diagnostics_support_label = QLabel(host._tr("diagnostics.support_hint"))
    host.diagnostics_support_label.setObjectName("diagnosticsSupportHint")
    host.diagnostics_support_label.setWordWrap(True)
    host.diagnostics_support_label.hide()

    tools, tools_layout = list_container(host)
    host.diagnostics_tools_list = tools

    logs_row, logs_layout, host.diagnostics_logs_label, host.diagnostics_logs_hint, _ = list_row(
        host, "logs", _LOG_TINT, host._tr("diagnostics.logs_title")
    )
    assert host.diagnostics_logs_hint is not None
    host.diagnostics_logs_hint.setText(host._tr("diagnostics.logs_hint"))
    host.show_logs_button = StudioAction(host._tr("diagnostics.open"), accent=True)
    logs_layout.addWidget(host.show_logs_button, 0, Qt.AlignVCenter)
    tools_layout.addWidget(logs_row)
    tools_layout.addWidget(divider(host))

    scan_row, scan_layout, host.diagnostics_scan_label, host.diagnostics_scan_hint, _ = list_row(
        host, "diagnostics", _SCAN_TINT, host._tr("diagnostics.scan_title")
    )
    assert host.diagnostics_scan_hint is not None
    host.diagnostics_scan_hint.setText(host._tr("diagnostics.scan_hint"))
    host.export_scan_button = StudioAction(host._tr("diagnostics.save"), accent=True)
    host.export_scan_button.setToolTip(host._tr("scan_snapshot.export_hint"))
    scan_layout.addWidget(host.export_scan_button, 0, Qt.AlignVCenter)
    tools_layout.addWidget(scan_row)
    tools_layout.addWidget(divider(host))

    update_row, update_layout, host.diagnostics_update_label, host.diagnostics_update_hint, _ = list_row(
        host, "refresh-cw", _UPDATE_TINT, host._tr("diagnostics.updates_title")
    )
    assert host.diagnostics_update_hint is not None
    host.diagnostics_update_hint.setText(host._tr("diagnostics.updates_hint"))
    host.check_update_button = StudioAction(host._tr("updates.check"), accent=True)
    update_layout.addWidget(host.check_update_button, 0, Qt.AlignVCenter)
    tools_layout.addWidget(update_row)

    host.diagnostics_card.content_layout.addWidget(tools)
    host.diagnostics_card.content_layout.addWidget(Hairline())
    host.diagnostics_card.content_layout.addLayout(backup_row)
    host.diagnostics_card.content_layout.addWidget(host.backup_hint_label)
    resize_diagnostics_action_buttons(host)
    return host.diagnostics_card


def resize_diagnostics_action_buttons(host: PanelHost) -> None:
    row_buttons = (host.show_logs_button, host.export_scan_button, host.check_update_button)
    width = max(button.sizeHint().width() for button in row_buttons) + 10
    for button in row_buttons:
        button.setFixedWidth(width)


def _icon_action(icon: str, accessible_name: str, tooltip: str):
    button = StudioAction("", icon)
    button.setFixedSize(button.sizeHint())
    button.setAccessibleName(accessible_name)
    button.setToolTip(f"{accessible_name}\n{tooltip}")
    return button
