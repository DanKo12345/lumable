from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from app.panels.types import PanelHost
from app.timers import SLEEP, SUNRISE
from app.widgets.accent_switch import AccentSwitch
from app.widgets.timer_studio import (
    RampPreview,
    SleepButton,
    SleepDuration,
    StudioLabel,
    TimerCard,
    TimerPair,
    WakeColor,
    WakeDuration,
    WakeTime,
)


def _card(kind, title, editor, status, graph, switch=None):
    card = TimerCard(kind)
    layout = QVBoxLayout(card)
    layout.setContentsMargins(26, 24, 26, 0)
    layout.setSpacing(0)
    header = QHBoxLayout()
    header.addWidget(title, 1)
    if switch is not None:
        header.addWidget(switch)
    layout.addLayout(header)
    layout.addSpacing(19)
    layout.addWidget(editor)
    layout.addWidget(status)
    layout.addSpacing(16)
    layout.addWidget(graph, 1)
    layout.addSpacing(14)
    footer = QHBoxLayout()
    footer.setSpacing(6)
    footer.setContentsMargins(0, 14, 0, 14)
    layout.addLayout(footer)
    return card, footer


def build_timers_section(host: PanelHost) -> QWidget:
    host.timer_sleep_label = StudioLabel(host._tr("timers.sleep"), icon="moon", title=True)
    host.timer_sleep_pill = SleepDuration()
    host.timer_sleep_pill.set_purpose(host._tr("timers.sleep_after"))
    host.timer_sleep_status = StudioLabel("", soft=True)
    host.timer_sleep_graph = RampPreview(SLEEP)
    host.timer_sleep_row, sleep = _card(
        SLEEP, host.timer_sleep_label, host.timer_sleep_pill, host.timer_sleep_status, host.timer_sleep_graph
    )
    host.timer_sleep_presets = {}
    for minutes in (15, 30, 45, 60):
        button = SleepButton(minutes)
        host.timer_sleep_presets[minutes] = button
        sleep.addWidget(button)
    host.timer_sleep_unit = StudioLabel(host._tr("timers.minutes_short"), soft=True)
    sleep.addSpacing(2)
    sleep.addWidget(host.timer_sleep_unit)
    sleep.addStretch()
    host.timer_sleep_button = SleepButton()
    sleep.addWidget(host.timer_sleep_button)

    host.timer_sunrise_label = StudioLabel(host._tr("timers.sunrise"), icon="sunrise", title=True)
    host.timer_sunrise_time = WakeTime()
    host.timer_sunrise_time.set_picker_title(host._tr("timers.sunrise"))
    host.timer_sunrise_button = AccentSwitch()
    host.timer_sunrise_button.setFixedSize(42, 26)
    host.timer_sunrise_status = StudioLabel("", soft=True)
    host.timer_sunrise_graph = RampPreview(SUNRISE)
    host.timer_sunrise_row, sunrise = _card(
        SUNRISE, host.timer_sunrise_label, host.timer_sunrise_time, host.timer_sunrise_status,
        host.timer_sunrise_graph, host.timer_sunrise_button,
    )
    host.timer_sunrise_duration = StudioLabel(host._tr("timers.duration"), soft=True)
    host.timer_sunrise_pill = WakeDuration()
    host.timer_sunrise_pill.set_purpose(host._tr("timers.sunrise"))
    host.timer_sunrise_color_label = StudioLabel(host._tr("color.title"), soft=True)
    host.timer_sunrise_swatch = WakeColor()
    sunrise.addWidget(host.timer_sunrise_duration)
    sunrise.addWidget(host.timer_sunrise_pill)
    sunrise.addStretch()
    sunrise.addWidget(host.timer_sunrise_color_label)
    sunrise.addWidget(host.timer_sunrise_swatch, 0, Qt.AlignVCenter)

    host.timers_card = TimerPair(host.timer_sleep_row, host.timer_sunrise_row)
    return host.timers_card
