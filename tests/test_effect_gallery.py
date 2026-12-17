from __future__ import annotations

from unittest.mock import Mock

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from app.ble_drivers.govee_h617a import GoveeH617ADriver
from app.main_layout import select_section
from app.main_window import MainWindow
from app.motion_policy import motion_policy
from app.software_effects import EFFECT_KEYS
from app.storage import validate_effect_gallery, validate_software_fx


@pytest.fixture
def window(monkeypatch):
    app = QApplication.instance() or QApplication([])
    win = MainWindow()
    try:
        for name in ("set_effect", "set_static_color", "set_color_fade", "set_brightness",
                     "set_power", "set_color_stream", "set_effect_with_speed"):
            monkeypatch.setattr(win._ble, name, Mock())
        monkeypatch.setattr(win, "_show_license_overlay", Mock())
        monkeypatch.setattr(win, "_queue_preferences", Mock())
        presets = GoveeH617ADriver().effects
        monkeypatch.setattr(win._ble, "effect_presets", lambda: presets)
        monkeypatch.setattr(win._ble, "supports_effect_speed", lambda: False)
        win._is_connected = True
        win.power_button.setChecked(True)
        win._refresh_effect_names()
        win.resize(1320, 840)
        select_section(win, "effects")
        win.show()
        app.processEvents()
        yield win
    finally:
        win._is_connected = False
        win.stop_streams()
        win._ble.shutdown()
        win.close()
        app.processEvents()


def test_browsing_and_starring_are_local(window):
    panel = window.effects_card
    assert panel.grid.columns == 4
    first = panel._entries[1]
    QTest.mouseMove(first)
    QTest.mouseClick(first.favorite, Qt.LeftButton)
    assert panel.prefs["favorites"] == [first.key]
    panel.stars.click()
    assert list(panel._entries) == [1]
    panel.search.setText("not an effect")
    assert panel.empty.isVisible()
    panel.search.clear()
    panel.stars.click()
    QTest.mouseClick(window.effect_combo, Qt.LeftButton)
    assert panel.art.isVisible()
    assert validate_effect_gallery(panel.prefs) == {"expanded": True, "favorites": [first.key]}
    window._queue_preferences.assert_called_with("effect_gallery")
    window._refresh_effect_names()
    assert panel._entries[1].favorite.isChecked()
    panel.switch("software")
    assert len(panel._entries) == len(EFFECT_KEYS)
    panel.switch("custom")
    assert window.diy_card.isVisible() and not panel.grid.isVisible()
    panel.switch("strip")
    assert window.effect_combo.currentData() == 0
    assert not window._effect_debounce.isActive()
    window._ble.set_effect.assert_not_called()
    window._ble.set_static_color.assert_not_called()
    window._ble.set_power.assert_not_called()


def test_dimming_and_locked_tiles_do_not_replace_the_active_preset(window, monkeypatch):
    panel = window.effects_card
    panel._entries[1].click()
    assert window._effect_debounce.isActive()
    window._effect_debounce.stop()
    window._apply_selected_effect()
    code = window.effect_combo.currentData()
    window._ble.set_effect.assert_called_once_with(code)
    assert panel._entries[1].current
    next(tile for tile in panel.grid.tiles if tile.locked).click()
    window._show_license_overlay.assert_called_once()
    assert window.effect_combo.currentData() == code
    panel.brightness.setValue(42)
    assert window.brightness_slider.value() == 42
    window._ble.set_brightness.assert_called_once_with(42)
    assert not window._color_apply_debounce.isActive()
    window._ble.set_static_color.assert_not_called()
    window._ble.set_color_fade.assert_not_called()
    monkeypatch.setattr(window._ble, "supports_effect_brightness", lambda: False)
    panel.sync_selection()
    assert not panel.level.isVisible()
    panel.stop.click()
    assert window.effect_combo.currentData() == 0
    window._effect_debounce.stop()
    window._apply_selected_effect()
    window._ble.set_static_color.assert_called_once()


def test_animation_takes_over_even_with_a_preset_still_pending(window):
    panel = window.effects_card
    panel._entries[1].click()
    assert window._effect_debounce.isActive()
    panel.switch("software")
    panel._entries[2].click()
    assert window._software_fx_ui.is_running()
    assert not window._effect_debounce.isActive()
    assert window.effect_combo.currentData() == 0
    assert panel._entries[2].current
    panel.switch("strip")
    assert window._software_fx_ui.is_running()
    panel._entries[2].click()
    assert not window._software_fx_ui.is_running()
    assert window.effect_combo.currentIndex() == 2
    window._effect_debounce.stop()


def test_changing_driver_drops_stale_tiles(window, monkeypatch):
    presets = window._ble.effect_presets()
    monkeypatch.setattr(window._ble, "effect_presets", lambda: presets[:1])
    window._refresh_effect_names()
    panel = window.effects_card
    assert panel.empty.isVisible() and not panel.grid.tiles
    panel.switch("software")
    assert panel.grid.isVisible()


def test_preview_obeys_motion_and_theme_changes(window, preserve_motion_policy):
    panel = window.effects_card
    motion_policy.set_mode("full")
    panel._entries[1].click()
    window._effect_debounce.stop()
    panel._fold()
    assert panel.art.timer.isActive()
    motion_policy.set_mode("reduced")
    assert not panel.art.timer.isActive()
    panel.search.setText(window.effect_combo.currentText())
    window._is_dark = not window._is_dark
    window._theme_controller.apply_theme()
    assert panel._dark == window._is_dark
    assert panel._entries[1].current
    assert not panel.art.timer.isActive()
    window._ble.set_effect.assert_not_called()


def test_all_animations_and_valid_favorites_survive_loading():
    for key in EFFECT_KEYS:
        assert validate_software_fx({"effect": key})["effect"] == key
    assert validate_effect_gallery({"expanded": "false", "favorites": [1, "", "pc:lava", "pc:lava"]}) == {
        "expanded": False, "favorites": ["pc:lava"],
    }
