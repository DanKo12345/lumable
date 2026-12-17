from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any

from PySide6.QtCore import QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QFileDialog

from app.app_info import APP_VERSION
from app.device_names import device_display_name, validate_extra_addresses
from app.diagnostics import build_diagnostics_report
from app.scan_snapshot import (
    STATE_EMPTY,
    STATE_NO_SNAPSHOT,
    save_snapshot,
    snapshot_state,
)
from app.support import build_unsupported_report_url


class DiagnosticsController:
    """Builds the diagnostics report and handles its copy/export actions.

    Extracted from MainWindow to keep the window a thin orchestrator. Reads the
    live BLE snapshot, session log and ambient stats off the host on demand.
    """

    def __init__(self, host: Any) -> None:
        self._host = host
        self._save_after_scan = False
        discovered = getattr(getattr(host, "_ble", None), "devices_discovered", None)
        if discovered is not None and hasattr(discovered, "connect"):
            discovered.connect(self._on_scan_completed)

    def text(self, *, include_crashes: bool = False) -> str:
        host = self._host
        return build_diagnostics_report(
            self._snapshot_with_saved_strips(),
            host._ui_feedback.raw_log_messages(),
            include_crashes=include_crashes,
            ambient=host._ambient_ui.stats(),
            music=host._music_ui.stats(),
            fusion=host._fusion_ui.stats(),
        )

    def _snapshot_with_saved_strips(self) -> dict[str, Any]:
        """The BLE snapshot plus the strips that are remembered but offline.

        The BLE layer only knows live connections; the remembered set lives in
        settings. Merging here keeps that layering intact while making a report
        that shows "saved, unavailable" — which is exactly the state a user
        would be writing to support about.
        """
        host = self._host
        snapshot = host._ble.diagnostics_snapshot()
        settings = host._settings if isinstance(host._settings, dict) else {}
        saved = validate_extra_addresses(settings.get("extra_device_addresses", []))
        if not saved:
            return snapshot
        strips = list(snapshot.get("strips") or [])
        known = {str(item.get("address", "")).strip().upper() for item in strips}
        names = settings.get("device_names") if isinstance(settings.get("device_names"), dict) else {}
        for address in saved:
            if address in known:
                continue
            strips.append(
                {
                    "role": "extra",
                    "name": device_display_name(address, "", names),
                    "address": address,
                    "connected": False,
                }
            )
        snapshot["strips"] = strips
        return snapshot

    def refresh_view(self) -> None:
        host = self._host
        output = host.diagnostics_output
        if output is not None and host._ui_feedback is not None:
            bar = output.verticalScrollBar()
            position = bar.value()
            output.setPlainText(self.text())
            bar.setValue(position)

    def copy_report(self) -> None:
        host = self._host
        # Include crash logs in the copy too: pasting into a support chat is the
        # most common path, and it should carry the same detail as the export.
        QApplication.clipboard().setText(self.text(include_crashes=True))
        host._log(host._tr("diagnostics.copied"))

    def _device_identity(self) -> tuple[str, str]:
        """Best-effort (device name, detected-protocol hint) for a report."""
        host = self._host
        snapshot = host._ble.diagnostics_snapshot()
        device = snapshot.get("device", {}) if isinstance(snapshot, dict) else {}
        driver = snapshot.get("driver", {}) if isinstance(snapshot, dict) else {}
        name = str(device.get("name", "")).strip()
        if not name and isinstance(host._settings, dict):
            name = str(host._settings.get("last_device_name", "")).strip()
        return name, str(driver.get("name", "")).strip()

    def report_unsupported(self) -> None:
        """One-click report: copy the diagnostics to the clipboard and open a
        prefilled GitHub issue so adding support for a controller is easy."""
        host = self._host
        QApplication.clipboard().setText(self.text(include_crashes=True))
        name, hint = self._device_identity()
        url = build_unsupported_report_url(device_name=name, driver_hint=hint)
        QDesktopServices.openUrl(QUrl(url))
        host._log(host._tr("diagnostics.report_opened"))

    def export_report(self) -> None:
        host = self._host
        default_name = f"lumable-diagnostics-{APP_VERSION}.txt"
        path, _selected_filter = QFileDialog.getSaveFileName(
            host,
            host._tr("diagnostics.export_title"),
            str(Path.home() / "Desktop" / default_name),
            host._tr("diagnostics.file_filter"),
        )
        if not path:
            return
        if not path.lower().endswith(".txt"):
            path += ".txt"
        report = self.text(include_crashes=True)
        try:
            Path(path).write_text(report, encoding="utf-8")
        except OSError as exc:
            host._show_error(host._tr("diagnostics.export_error", error=str(exc)))
            return
        host._log(host._tr("diagnostics.exported", path=Path(path).name))
        # Reveal the saved file so it's ready to drag into an email or chat.
        self._reveal_in_explorer(Path(path))

    def export_scan_snapshot(self) -> None:
        """Save what the last scan actually broadcast.

        This is the file that makes a driver possible for a controller nobody
        here owns: it carries manufacturer data and service UUIDs for every
        device seen, including the ones filtered out of the visible list —
        which is precisely where an unrecognised controller ends up.
        """
        host = self._host
        snapshot = host._ble.scan_snapshot()
        state = snapshot_state(snapshot, len(getattr(host._ble, "_unknown_devices", [])))
        if state == STATE_NO_SNAPSHOT:
            self._save_after_scan = True
            if not host._ble_events.start_scan(auto_connect=False):
                self._save_after_scan = False
                return
            if hasattr(host, "settings_panel"):
                host.settings_panel.open_detail("devices")
            scroll = getattr(host, "body_scroll", None)
            card = getattr(host, "device_card", None)
            if scroll is not None and card is not None:
                scroll.ensureWidgetVisible(card, 0, 24)
            host._log(host._tr("scan_snapshot.started_for_export"))
            return
        if state == STATE_EMPTY:
            host._show_error(host._tr("scan_snapshot.nothing_found"))
            return

        default_name = f"lumable-scan-{APP_VERSION}.json"
        path, _selected_filter = QFileDialog.getSaveFileName(
            host,
            host._tr("scan_snapshot.export_title"),
            str(Path.home() / "Desktop" / default_name),
            host._tr("scan_snapshot.file_filter"),
        )
        if not path:
            return
        if not path.lower().endswith(".json"):
            path += ".json"
        if not save_snapshot(Path(path), snapshot):
            host._show_error(host._tr("scan_snapshot.save_failed"))
            return
        host._log(host._tr("scan_snapshot.saved", path=Path(path).name))
        self._reveal_in_explorer(Path(path))

    def _on_scan_completed(self, _devices: list[dict[str, Any]]) -> None:
        if not self._save_after_scan:
            return
        self._save_after_scan = False
        QTimer.singleShot(0, self._host, self.export_scan_snapshot)

    @staticmethod
    def _reveal_in_explorer(path: Path) -> None:
        """Open the file manager with the report selected (best-effort)."""
        try:
            if sys.platform.startswith("win"):
                subprocess.run(["explorer", f"/select,{path}"], check=False)
            elif sys.platform == "darwin":
                subprocess.run(["open", "-R", str(path)], check=False)
            else:
                subprocess.run(["xdg-open", str(path.parent)], check=False)
        except OSError:
            pass
