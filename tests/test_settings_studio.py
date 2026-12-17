"""Actual settings paths with transport and OS integrations replaced."""

from unittest.mock import Mock

import pytest
from PySide6.QtWidgets import QApplication, QLabel

from app.main_layout import select_section
from app.main_window import MainWindow


@pytest.fixture()
def window():
    app = QApplication.instance() or QApplication([])
    win = MainWindow()
    try:
        win.resize(1320, 860)
        win.show()
        select_section(win, "settings")
        app.processEvents()
        yield win
    finally:
        win._ble.shutdown()
        win.close()
        app.processEvents()


def test_theme_selection_preserves_the_full_motion_and_rate_options(window, monkeypatch):
    save = Mock()
    monkeypatch.setattr(window, "_queue_preferences", save)
    for mode in ("light", "dark", "auto"):
        window.theme_choices[mode].click()
        assert window._settings["theme_mode"] == mode
        assert [k for k, b in window.theme_choices.items() if b.isChecked()] == [mode]
    save.assert_called_with("theme_mode", "theme")
    assert window.motion_combo.count() == 3
    assert window.performance_combo.count() == 4


def test_overview_fits_and_follows_language(window):
    panel = window.settings_panel
    for language in ("ru", "es", "zh", "en"):
        window.language_combo.setCurrentIndex(window.language_combo.findData(language))
        QApplication.processEvents()
        assert window.studio_title.text() == window._tr("nav.settings")
        assert panel._switches["hotkeys"].accessibleName() == window._tr("hotkeys.title")
        assert window.body_scroll.verticalScrollBar().maximum() == 0
        assert window.body_scroll.horizontalScrollBar().maximum() == 0
        assert panel.devices.isVisible() and panel.updates.isVisible()
        assert not window.device_card.isVisible()


def test_group_editor_round_trip_preserves_scene_state(window, monkeypatch):
    monkeypatch.setattr(window._ble_events, "connect_or_scan", Mock())
    panel = window.settings_panel
    window.groups_toggle.setChecked(True)
    window.groups_name_field.setText("Desk")
    panel._links["groups"].click()
    assert window.groups_card.isVisible()
    assert not panel.overview.isVisible()
    select_section(window, "scenes")
    assert window.scenes_card.isAncestorOf(window.groups_card)
    assert window.groups_card.isVisible()
    assert window.groups_name_field.text() == "Desk"
    select_section(window, "settings")
    assert panel.overview.isVisible()
    window.device_status_card.click()
    assert window.device_card.isVisible()
    panel.back.click()
    assert panel.overview.isVisible()


def test_expanding_an_editor_does_not_enable_an_integration(window, monkeypatch):
    panel = window.settings_panel
    callbacks = [Mock() for _ in range(3)]
    for action, callback in zip(
        (window.api_enable_button, window.mqtt_enable_button, window.hotkeys_toggle_button),
        callbacks, strict=True,
    ):
        action.clicked.connect(callback)
    for key in ("api", "hotkeys", "mqtt"):
        panel._links[key].click()
        assert [k for k, widget in panel._editors.items() if widget.isVisible()] == [key]
    for callback in callbacks:
        callback.assert_not_called()
    monkeypatch.setattr(window, "_apply_hotkeys", Mock())
    monkeypatch.setattr("app.hotkey_ui_controller.save_settings", Mock())
    before = window.hotkeys_toggle_button.isChecked()
    panel._switches["hotkeys"].click()
    assert panel._switches["hotkeys"].isChecked() != before
    assert window.hotkeys_toggle_button.isChecked() != before
    callbacks[2].assert_called_once()


def test_failed_api_start_does_not_appear_enabled_or_open_lan(window, monkeypatch):
    api = window._local_api
    monkeypatch.setattr(api, "apply_settings", Mock())
    monkeypatch.setattr(api, "is_running", lambda: False)
    monkeypatch.setattr("app.local_api.controller.save_settings", Mock())
    window._settings["api"] = {}
    api.refresh()
    panel = window.settings_panel
    panel._switches["api"].click()
    assert not window._settings["api"]["allow_lan"]
    assert not panel._switches["api"].isChecked()
    assert window.api_card.isVisible()
    assert panel._links["api"].hint == window._tr("api.start_failed")


def test_search_enters_device_controls_without_writing_power(window, monkeypatch):
    scan, power = Mock(), Mock()
    monkeypatch.setattr(window._ble, "scan", scan)
    monkeypatch.setattr(window._ble, "set_power", power)
    window.settings_panel.check.click()
    assert window.device_card.isVisible()
    scan.assert_called_once()
    power.assert_not_called()


def test_device_picker_follows_the_live_strip_then_returns_to_discovery(window, monkeypatch):
    address = "02:00:00:00:00:01"
    main = {"name": "Desk", "address": address}
    extra = {"name": "Wall", "address": "02:00:00:00:00:02"}
    window._settings["last_device_address"] = ""
    window._devices = [main]
    monkeypatch.setattr(window._ble, "primary_address", lambda: address)
    window._ble_events.on_connected_changed(True, address)
    window.device_status_card.click()
    QApplication.processEvents()
    assert window.device_card.isVisible()
    assert window.device_card.address.text() == address
    assert window.add_mirror_button.isVisible()
    assert not window.device_combo.isVisible()
    assert not window.scan_button.isVisible()
    assert not window.last_device_label.isVisible()

    window._devices.append(extra)
    window._sync_connect_buttons()
    QApplication.processEvents()
    assert window.device_combo.isVisible()
    assert window.device_card.extras.isAncestorOf(window.device_combo)

    window._ble_events.on_connected_changed(False, "")
    QApplication.processEvents()
    assert window.device_combo.isVisible()
    assert not window.device_card.extras.isAncestorOf(window.device_combo)
    assert window.scan_button.isVisible()
    assert not window.add_mirror_button.isVisible()


@pytest.mark.parametrize("language", ["ru", "es", "zh", "en"])
def test_wrapped_network_instructions_are_complete_in_short_windows(window, language):
    window.language_combo.setCurrentIndex(window.language_combo.findData(language))
    window.resize(860, 420)
    controller = window._local_api
    controller._show_connect_help()
    controller._show_lan_confirmation()
    for overlay in (controller._connect_overlay, controller._lan_confirm_overlay):
        QApplication.processEvents()
        panel = overlay._panel
        assert window.rect().contains(panel.geometry())
        paragraphs = [label for label in panel.findChildren(QLabel) if label.wordWrap()]
        assert len(paragraphs) >= 3
        for label in paragraphs:
            assert label.height() >= label.heightForWidth(label.width()), label.text()
        overlay.close_overlay()
