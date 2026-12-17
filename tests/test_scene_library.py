"""Scene library interactions, using the real widgets and a disconnected transport."""

from unittest.mock import Mock

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from app import scene_store
from app.main_layout import select_section
from app.main_window import MainWindow
from app.scenes import make_scene


@pytest.fixture
def library(monkeypatch):
    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    try:
        monkeypatch.setattr("app.scene_ui_controller.save_settings", Mock())
        window._settings[scene_store.SCENES_KEY] = []
        window.resize(1100, 750)
        select_section(window, "scenes")
        window.show()
        app.processEvents()
        monkeypatch.setattr(window._ble, "set_brightness_for_addresses", Mock())
        monkeypatch.setattr(window._ble, "primary_address", lambda: "AA")
        monkeypatch.setattr(window._ble, "mirror_addresses", Mock(return_value=["BB"]))
        monkeypatch.setattr(window._ble, "set_brightness", Mock())
        monkeypatch.setattr(window._ble, "set_power", Mock())
        window._is_connected = True
        yield window
    finally:
        window._is_connected = False
        window._ble.shutdown()
        window.close()
        app.processEvents()


def _add(window, target=None, *, power=True, level=35):
    scene = make_scene(
        "Twilight", {"power": power, "brightness": level, "rgb": [140, 80, 120]},
        target=target or {"kind": "all"}, icon="moon", color="#8c5078",
    )
    scene_store.save_scene(window._settings, scene)
    window._scene_ui._refresh_scenes_grid()
    QApplication.processEvents()
    return window.scenes_grid.tiles()[0]


def test_drag_idle_scene_changes_only_saved_level(library):
    import app.scene_ui_controller as controller

    tile = _add(library)
    previous = scene_store.get_scene(library._settings, tile.scene_id)
    applied = Mock()
    library.scenes_grid.scene_activated.connect(applied)
    slider = tile.slider
    end = QPoint(slider.width() - 7, slider.height() // 2)
    QTest.mousePress(slider, Qt.LeftButton, pos=slider.rect().center())
    QTest.mouseMove(slider, end)
    assert slider.isSliderDown() and slider.value() == 35
    controller.save_settings.assert_not_called()
    QTest.mouseRelease(slider, Qt.LeftButton, pos=end)
    controller.save_settings.assert_called_once()
    previous["state"]["brightness"] = 100
    assert scene_store.get_scene(library._settings, tile.scene_id) == previous
    assert tile.data.brightness == 100
    assert not tile.isChecked()
    applied.assert_not_called()
    library._ble.set_brightness_for_addresses.assert_not_called()
    library._ble.set_power.assert_not_called()


def test_active_drag_can_cancel_and_does_not_add_new_devices(library):
    tile = _add(library)
    library._scene_ui._set_active_scene(tile.scene_id)
    library._ble.mirror_addresses.return_value = ["BB", "CC"]
    slider = tile.slider
    send = library._ble.set_brightness_for_addresses
    QTest.mousePress(slider, Qt.LeftButton, pos=slider.rect().center())
    QTest.keyClick(slider, Qt.Key_Escape)
    QTest.mouseRelease(slider, Qt.LeftButton, pos=slider.rect().center())
    assert slider.value() == 35 and slider.sliderPosition() == 35
    send.assert_not_called()
    QTest.mousePress(slider, Qt.LeftButton, pos=QPoint(10, 8))
    QTest.mouseMove(slider, slider.rect().center())
    send.assert_not_called()
    QTest.mouseRelease(slider, Qt.LeftButton, pos=QPoint(slider.width() // 2, 8))
    send.assert_called_once_with(50, ["AA", "BB"], fallback_rgb=(140, 80, 120))
    assert tile.isChecked() and library.brightness_slider.value() == 50
    library._ble.set_brightness.assert_not_called()
    library._ble.set_power.assert_not_called()


def test_keyboard_edit_group_does_not_change_primary(library):
    group = scene_store.save_group(library._settings, "Desk", ["BB", "CC"])
    tile = _add(library, {"kind": "group", "group_id": group["group_id"]})
    before = library.brightness_slider.value()
    library._scene_ui._set_active_scene(tile.scene_id)
    library._ble.mirror_addresses.return_value = ["BB", "CC"]
    QTest.keyClick(tile.slider, Qt.Key_Right)
    library._ble.set_brightness_for_addresses.assert_called_once_with(36, ["BB"], fallback_rgb=(140, 80, 120))
    assert library.brightness_slider.value() == before
    assert library.scene_readout.text() == "#8C5078  ·  36%"
    assert library.editor_readout.text() != library.scene_readout.text()
    library._ble.mirror_addresses.return_value = []
    QTest.keyClick(tile.slider, Qt.Key_Right)
    assert library._ble.set_brightness_for_addresses.call_count == 1


def test_primary_level_matches_device_minimum(library):
    library.brightness_slider.setMinimum(1)
    tile = _add(library, {"kind": "primary"})
    library._scene_ui._set_active_scene(tile.scene_id)
    tile.slider.setValue(0)
    library._ble.set_brightness_for_addresses.assert_called_once_with(1, ["AA"], fallback_rgb=(140, 80, 120))
    assert library.scenes_grid.tiles()[0].slider.value() == 1
    assert scene_store.get_scene(library._settings, tile.scene_id)["state"]["brightness"] == 1


def test_failed_save_restores_slider_and_does_not_send(library, monkeypatch):
    tile = _add(library)
    library._scene_ui._set_active_scene(tile.scene_id)
    monkeypatch.setattr("app.scene_ui_controller.save_settings", Mock(side_effect=TimeoutError))
    monkeypatch.setattr(library, "_show_error", Mock())
    tile.slider.setValue(80)
    library._show_error.assert_called_once()
    assert library.scenes_grid.tiles()[0].slider.value() == 35
    assert scene_store.get_scene(library._settings, tile.scene_id)["state"]["brightness"] == 35
    library._ble.set_brightness_for_addresses.assert_not_called()


def test_off_and_unspecified_levels_are_not_sliders(library):
    assert _add(library, power=False).slider is None
    assert _add(library, level=None).slider is None


def test_long_group_list_scrolls_inside_the_editor(library):
    for i in range(12):
        scene_store.save_group(library._settings, f"{i:02}" + "W" * 38, ["BB"])
    library.new_scene_button.click()
    combo = library.scenes_target_combo
    combo.showPopup()
    try:
        combo._open_slide.setCurrentTime(combo._open_slide.duration())
        QApplication.processEvents()
        assert library.scene_editor.rect().contains(combo._popup.geometry())
        assert combo._list.verticalScrollBar().maximum() > 0
    finally:
        combo.hidePopup()
        library.scene_editor.reject()


def test_editor_cancel_then_save_with_selected_icon(library):
    library.new_scene_button.click()
    assert library.scene_editor.isVisible()
    library.scenes_name_field.setText("Discard")
    QTest.keyClick(library.scenes_name_field, Qt.Key_Escape)
    assert not library.scene_editor.isVisible()
    assert not scene_store.list_scenes(library._settings)
    library.new_scene_button.click()
    assert not library.scenes_name_field.text()
    library.scenes_name_field.setText("Study")
    library.scene_icons.button(1).click()
    QTest.keyClick(library.scenes_name_field, Qt.Key_Return)
    assert not library.scene_editor.isVisible()
    scene, = scene_store.list_scenes(library._settings)
    assert scene["name"] == "Study" and scene["icon"] == "monitor"
    assert library.scenes_grid.tiles()[0].data.icon == "monitor"
