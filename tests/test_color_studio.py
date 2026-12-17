from unittest.mock import Mock

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from app.main_layout import select_section
from app.main_window import MainWindow


@pytest.fixture
def studio():
    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    try:
        window.resize(1320, 840)
        window.show()
        select_section(window, "color")
        app.processEvents()
        yield window
    finally:
        window._ble.shutdown()
        window.close()
        app.processEvents()


def test_color_wheel_uses_the_slider_debounce_and_respects_the_picker_lock(studio, monkeypatch):
    wheel = studio.color_wheel
    send = Mock()
    monkeypatch.setattr(studio._ble, "set_static_color", send)
    monkeypatch.setattr(studio._ble, "set_color_fade", send)
    studio._is_connected = True
    brightness = studio.brightness_slider.value()
    center = wheel.rect().center()
    radius = min(wheel.width(), wheel.height()) // 2 - 12
    QTest.mouseClick(wheel, Qt.LeftButton, pos=center)
    assert studio._current_color() == QColor("white")
    QTest.mouseClick(wheel, Qt.LeftButton, pos=center - QPoint(0, radius))
    red = studio._current_color()
    assert red.red() == 255 and max(red.green(), red.blue()) < 6
    assert studio.pick_color_button.text() == red.name().upper()
    QTest.keyClick(wheel, Qt.Key_Right)
    color = studio._current_color()
    assert color.green() > red.green()
    assert studio.brightness_slider.value() == brightness
    send.assert_not_called()
    assert studio._color_apply_debounce.isActive()
    studio._apply_queued_color_update()
    send.assert_called_once_with(color.red(), color.green(), color.blue(), brightness)
    studio.pick_color_button.setEnabled(False)
    assert not wheel.isEnabled()
    QTest.mouseClick(wheel, Qt.LeftButton, pos=center)
    assert studio._current_color() == color
    studio.pick_color_button.setEnabled(True)
    assert wheel.isEnabled()


def test_preview_reacts_to_rgb_brightness_and_power_without_feedback(studio):
    preview = studio.desk_preview
    picked = Mock()
    studio.color_wheel.picked.connect(picked)

    def peak():
        image = preview.grab().toImage()
        pixels = [image.pixelColor(x, y) for x in range(0, image.width(), 16) for y in range(0, image.height(), 12)]
        return max(pixels, key=lambda pixel: pixel.value())

    with studio._suppress_signals():
        studio._set_rgb_channels(QColor("red"))
        studio.brightness_slider.setValue(100)
        red = peak()
        assert red.red() > 200 and red.blue() < 60
        studio.blue_slider.setValue(255)
        studio.red_slider.setValue(0)
        blue = peak()
        assert blue.blue() > 200 and blue.red() < 60
        studio.brightness_slider.setValue(4)
        dim = peak()
        assert dim.blue() < blue.blue()
        studio._is_connected = True
        studio.power_button.setChecked(False)
        studio._sync_power_button()
        assert peak().blue() < dim.blue()
    picked.assert_not_called()


def test_color_layout_does_not_inherit_the_settings_page_height(studio):
    bar = studio.body_scroll.verticalScrollBar()
    for key in ("settings", "color", "scenes", "music", "scenes", "color"):
        select_section(studio, key)
        QApplication.processEvents()
        assert not studio.preview.isVisible()
        assert studio.studio_title.isVisible()
        assert studio.studio_title.text() == studio._tr(f"{key}.title")
        assert studio.quick_modes_row.isVisible()
        assert studio.quick_modes_row.y() > studio.body_scroll.y()
        if key in ("color", "scenes"):
            assert bar.maximum() == 0
