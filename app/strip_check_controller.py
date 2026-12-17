from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from PySide6.QtWidgets import QFileDialog

from app.ble import BleOperationResult
from app.scan_choices import normalize_address
from app.scan_snapshot import GattInspection
from app.strip_check_report import build_strip_check_report


class StripCheckController:
    def __init__(self, host: Any) -> None:
        self._host = host
        self._address = ""
        self._status = ""
        self._outcome = "unverified"
        self._method = ""
        self._inspection_token: int | None = None
        self._operation_id: int | None = None

    def wire(self) -> None:
        host = self._host
        host.strip_check_button.clicked.connect(self.start)
        host.strip_check_yes.clicked.connect(lambda: self.answer(True))
        host.strip_check_no.clicked.connect(lambda: self.answer(False))
        host.strip_check_report.clicked.connect(self.save_report)
        host._ble.operation_finished.connect(self.operation_finished)

    def _target(self) -> tuple[str, str]:
        host = self._host
        selected = host._selected_device() or {}
        return normalize_address(selected.get("address") or host._ble.primary_address()), str(selected.get("name", ""))

    def sync(self) -> None:
        host = self._host
        address, _ = self._target()
        selected_result = bool(address and address == self._address)
        busy = bool(host._scan_in_progress or host._connect_in_progress or host._inspect_in_progress
                    or self._operation_id is not None)
        needs_answer = selected_result and self._status in {"question", "manual_question"}
        host.strip_check_button.setText(host._tr("strip_check.title"))
        host.strip_check_button.setVisible(not needs_answer)
        host.strip_check_button.setEnabled(not busy and not needs_answer)
        host.strip_check_button.setToolTip(
            host._tr("strip_check.visual_hint" if host._is_connected else "strip_check.inspect_hint")
        )
        host.strip_check_report.setText(host._tr("strip_check.save"))
        host.strip_check_report.setVisible(selected_result and bool(self._status) and not busy and not needs_answer)
        host.strip_check_yes.setText(host._tr("strip_check.yes"))
        host.strip_check_no.setText(host._tr("strip_check.no"))
        host.strip_check_yes.setVisible(needs_answer)
        host.strip_check_no.setVisible(needs_answer)
        host.strip_check_status.setText(host._tr(f"strip_check.{self._status}") if selected_result and self._status else "")
        host.strip_check_status.setVisible(selected_result and bool(self._status))
        if hasattr(host, "settings_panel"):
            host.settings_panel.sync_device()

    def start(self) -> None:
        host = self._host
        address, name = self._target()
        if not host.strip_check_button.isEnabled():
            return
        if not address:
            host._ble_events.start_scan(auto_connect=False)
            return
        self._address = address
        self._outcome = "unverified"
        self._method = ""
        self._inspection_token = None
        if not host._is_connected:
            self._status = "reading"
            self._inspection_token = host._ble_events.inspect_selected(address, name)
        elif normalize_address(host._ble.primary_address()) != address:
            self._status = "visual_unavailable"
        elif any(controller.is_running() for controller in (
            host._ambient_ui, host._fusion_ui, host._music_ui, host._software_fx_ui, host._diy_ui,
        )):
            self._status = "stop_sync"
        elif host._ble.active_driver_id() != "govee_h617a":
            self._status = "manual_question"
            self._method = "user_manual"
        else:
            self._status = "changing"
            self._method = "timed_colour"
            self._operation_id = host._ble.check_primary_colour(address)
        self.sync()

    def inspection_finished(self, inspection: GattInspection) -> bool:
        if self._inspection_token != inspection.token:
            return False
        self._inspection_token = None
        self._status = "read_failed" if inspection.error else "read_done"
        return True

    def operation_finished(self, result: BleOperationResult) -> None:
        if self._operation_id != result.operation_id:
            return
        self._operation_id = None
        if result.ok:
            self._status = "question"
        else:
            self._status = "test_incomplete"
            self._outcome = "colour_check_unavailable"
        self.sync()

    def answer(self, changed: bool) -> None:
        if self._status not in {"question", "manual_question"} or self._target()[0] != self._address:
            return
        self._status = self._outcome = "colour_changed" if changed else "no_change"
        self.sync()

    def save_report(self) -> None:
        host = self._host
        address, _ = self._target()
        if host.strip_check_report.isHidden() or address != self._address:
            return
        report = build_strip_check_report(
            host._ble.scan_snapshot(), address,
            connected=host._ble.diagnostics_snapshot(), outcome=self._outcome, method=self._method,
        )
        if report is None:
            host._show_error(host._tr("strip_check.no_report"))
            return
        path, _ = QFileDialog.getSaveFileName(
            host, host._tr("strip_check.save"), "lumable-strip-check.json", host._tr("scan_snapshot.file_filter"),
        )
        if not path:
            return
        target = Path(path if path.lower().endswith(".json") else path + ".json")
        try:
            target.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        except OSError as exc:
            host._show_error(host._tr("diagnostics.export_error", error=str(exc)))
