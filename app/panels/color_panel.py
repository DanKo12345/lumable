from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from app.panels.list_rows import Hairline
from app.panels.types import PanelHost
from app.widgets import ColorSwatch
from app.widgets.color_studio import ColorWheel, DeskPreview


def build_color_section(host: PanelHost) -> QWidget:
    host.color_card = QWidget()
    host.color_card.setObjectName("colorStudio")
    layout = QVBoxLayout(host.color_card)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(host._sz(20))
    host.desk_preview = DeskPreview()
    layout.addWidget(host.desk_preview)

    controls = QHBoxLayout()
    controls.setContentsMargins(host._sz(10), 0, host._sz(10), 0)
    controls.setSpacing(host._sz(30))
    controls.addLayout(_palette(host), 4)
    controls.addLayout(_controls(host), 5)
    layout.addLayout(controls)
    return host.color_card


def _palette(host: PanelHost) -> QVBoxLayout:
    layout = QVBoxLayout()
    layout.setSpacing(host._sz(5))
    header = QHBoxLayout()
    host.color_history_label = QLabel(host._tr("color.recent"))
    host.color_history_label.setObjectName("sceneFormHeading")
    header.addWidget(host.color_history_label)
    host.wheel_title = QLabel(host._tr("color.wheel"))
    host.wheel_title.setObjectName("sceneFormHeading")
    header.addWidget(host.wheel_title)
    header.addStretch(1)
    host.pick_color_button = host._button("#000000", "ghost")
    host.pick_color_button.set_icon_kind("color")
    host.pick_color_button.setMinimumWidth(host._sz(123))
    header.addWidget(host.pick_color_button)
    layout.addLayout(header)

    swatches = QGridLayout()
    swatches.setContentsMargins(0, 0, 0, 0)
    swatches.setSpacing(host._sz(5))
    host.color_history_buttons = []
    for index in range(12):
        swatch = ColorSwatch(lambda: host._theme_tokens, flat=True)
        swatch.setFixedSize(host._sz(30), host._sz(30))
        swatch.hide()
        host.color_history_buttons.append(swatch)
        swatches.addWidget(swatch, index // 6, index % 6, Qt.AlignCenter)
    layout.addLayout(swatches)
    host.color_wheel = ColorWheel(host.pick_color_button)
    host.color_wheel.setMinimumHeight(host._sz(192))
    layout.addWidget(host.color_wheel, 1)
    return layout


def _controls(host: PanelHost) -> QVBoxLayout:
    host.red_slider = host._slider("red")
    host.green_slider = host._slider("green")
    host.blue_slider = host._slider("blue")
    host.red_slider.setRange(0, 255)
    host.green_slider.setRange(0, 255)
    host.blue_slider.setRange(0, 255)
    host.brightness_slider = host._slider("white")
    host.brightness_slider.setRange(0, 100)
    # Colour temperature: warm↔cool white emulated via RGB (no white channel on
    # cheap controllers). Range 2000K (warm) → 6500K (cool daylight).
    host.temperature_slider = host._slider("white")
    host.temperature_slider.setRange(2000, 6500)
    host.temperature_slider.setValue(4500)
    host.temperature_slider.set_track_gradient(
        [(0.0, (255, 176, 102)), (0.5, (251, 239, 224)), (1.0, (159, 196, 255))]
    )
    host.red_value = host._pill("0")
    host.green_value = host._pill("0")
    host.blue_value = host._pill("0")
    host.brightness_value = host._pill("100%")
    host.temperature_value = host._pill("4500K")
    # The strip's own white LED, for the controllers that have one. Shown only
    # once the strip has said so; the temperature above stays RGB-mixed.
    host.white_slider = host._slider("white")
    host.white_slider.setRange(0, 100)
    host.white_slider.setValue(0)
    host.white_value = host._pill("0%")

    layout = QVBoxLayout()
    layout.setSpacing(host._sz(6))
    host.color_channels_label = QLabel(host._tr("color.channels"))
    host.color_light_label = QLabel(host._tr("color.light"))
    for label in (host.color_channels_label, host.color_light_label):
        label.setObjectName("sceneFormHeading")
        label.setMinimumHeight(host._sz(36))

    def add_row(key, slider, chip):
        row = host._slider_row(host._tr(key), slider, chip, key)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(host._sz(9))
        host._slider_labels[key].setFixedWidth(host._sz(102))
        layout.addLayout(row)

    layout.addWidget(host.color_channels_label)
    add_row("slider.red", host.red_slider, host.red_value)
    add_row("slider.green", host.green_slider, host.green_value)
    add_row("slider.blue", host.blue_slider, host.blue_value)
    layout.addSpacing(host._sz(4))
    layout.addWidget(Hairline())
    layout.addSpacing(host._sz(4))
    layout.addWidget(host.color_light_label)
    add_row("slider.brightness", host.brightness_slider, host.brightness_value)
    add_row("slider.temperature", host.temperature_slider, host.temperature_value)
    add_row("slider.white_led", host.white_slider, host.white_value)
    for widget in (host._slider_labels["slider.white_led"], host.white_slider, host.white_value):
        widget.setToolTip(host._tr("color.white_led_hint"))
        widget.hide()
    return layout
