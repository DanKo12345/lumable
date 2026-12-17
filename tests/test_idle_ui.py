from types import SimpleNamespace
from unittest.mock import Mock

from PySide6.QtTest import QSignalSpy
from PySide6.QtWidgets import QApplication, QWidget

from app.diagnostics_controller import DiagnosticsController
from app.panels.diagnostics_panel import DiagnosticsOutput
from app.ui_feedback import UiFeedback
from app.widgets.aurora_background import AuroraBackground
from app.widgets.effect_preview_strip import EffectPreviewStrip


def test_log_is_bounded_and_translated_only_on_demand(monkeypatch):
    normalize = Mock(side_effect=lambda message: f"new:{message}")
    monkeypatch.setattr("app.ui_feedback.localization_manager.normalize_status_message", normalize)
    feedback = UiFeedback(None, dict, str)
    for i in range(2500):
        feedback.log(str(i))
    normalize.assert_not_called()
    assert feedback.raw_log_messages() == [str(i) for i in range(500, 2500)]
    assert feedback.localized_log_text().splitlines()[-1] == "new:2499"


def test_hidden_report_never_builds_and_visible_bursts_coalesce():
    app = QApplication.instance() or QApplication([])
    output = DiagnosticsOutput()
    host = SimpleNamespace(diagnostics_output=output, _ui_feedback=object())
    controller = DiagnosticsController(host)
    controller.text = Mock(return_value="initial\n" * 100)
    output.refresh_due.connect(controller.refresh_view)
    try:
        for _ in range(100):
            output.request_refresh()
        assert not output._refresh.isActive()
        controller.text.assert_not_called()
        output.show()
        app.processEvents()
        controller.text.assert_called_once()
        bar = output.verticalScrollBar()
        bar.setValue(20)
        controller.text.return_value = "updated\n" * 100
        refreshes = QSignalSpy(output.refresh_due)
        for _ in range(100):
            output.request_refresh()
        assert output._refresh.isActive()
        assert refreshes.wait(2000)
        assert refreshes.count() == 1
        assert not output._refresh.isActive()
        assert controller.text.call_count == 2
        assert output.toPlainText().startswith("updated")
        assert bar.value() == 20
        output.request_refresh()
        output.hide()
        assert not output._refresh.isActive()
        output.show()
        app.processEvents()
        assert controller.text.call_count == 3
    finally:
        output.close()
        output.deleteLater()


def test_minimized_window_cannot_restart_preview_timers(preserve_motion_policy):
    app = QApplication.instance() or QApplication([])
    policy = preserve_motion_policy
    policy.set_provider(None)
    policy.set_mode("full")
    window = QWidget()
    background = AuroraBackground(window)
    preview = EffectPreviewStrip(window)
    try:
        window.show()
        app.processEvents()
        assert preview._timer.isActive() and background._timer.isActive()
        background.set_capture_compatibility(True)
        assert not background._timer.isActive()
        background.set_capture_compatibility(False)
        assert background._timer.isActive()
        window.showMinimized()
        app.processEvents()
        policy.set_mode("reduced")
        policy.set_mode("full")
        assert not preview._timer.isActive() and not background._timer.isActive()
        window.showNormal()
        app.processEvents()
        assert preview._timer.isActive() and background._timer.isActive()
    finally:
        window.close()
        window.deleteLater()
