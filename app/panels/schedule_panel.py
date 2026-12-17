from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from app.panels.card_header import pro_badge
from app.panels.list_rows import Hairline
from app.panels.types import PanelHost
from app.widgets.accent_switch import AccentSwitch
from app.widgets.day_toggle import DayToggle
from app.widgets.timer_studio import ScheduleTime, StudioLabel


def _row(layout, height=62):
    row = QWidget()
    row.setFixedHeight(height)
    controls = QHBoxLayout(row)
    controls.setContentsMargins(0, 0, 0, 0)
    controls.setSpacing(8)
    layout.addWidget(row)
    return controls


def _time_cell(row, text, default_time):
    label = StudioLabel(text, soft=True)
    editor = ScheduleTime(default_time)
    editor.setFixedSize(88, 36)
    row.addWidget(label)
    row.addWidget(editor)
    return label, editor


def build_schedule_section(host: PanelHost) -> QWidget:
    host.schedule_card = QWidget()
    layout = QVBoxLayout(host.schedule_card)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(0)
    header = _row(layout, 52)
    host.schedule_master_label = StudioLabel(host._tr("schedule.title"), title=True)
    host.schedule_lock_label = pro_badge(host, "schedule.pro_locked")
    host.schedule_toggle_button = AccentSwitch()
    host.schedule_toggle_button.setFixedSize(42, 26)
    header.addWidget(host.schedule_master_label)
    header.addWidget(host.schedule_lock_label, 0, Qt.AlignVCenter)
    header.addStretch()
    header.addWidget(host.schedule_toggle_button)

    layout.addWidget(Hairline())
    hours = _row(layout)
    host.schedule_hours_label = StudioLabel(host._tr("schedule.hours"), icon="clock-3")
    hours.addWidget(host.schedule_hours_label)
    hours.addStretch()
    host.schedule_on_label, host.schedule_on_time = _time_cell(hours, host._tr("schedule.row_on"), "19:00")
    hours.addSpacing(16)
    host.schedule_off_label, host.schedule_off_time = _time_cell(hours, host._tr("schedule.row_off"), "23:00")

    layout.addWidget(Hairline())
    days = _row(layout)
    host.schedule_days_label = StudioLabel(host._tr("schedule.row_days"), icon="calendar")
    days.addWidget(host.schedule_days_label)
    days.addStretch()
    host.schedule_day_buttons = []
    for index in range(7):
        chip = DayToggle(host._tr(f"schedule.day_{index}"), lambda: host._theme_tokens, flat=True)
        chip.setFixedSize(36, 36)
        host.schedule_day_buttons.append(chip)
        days.addWidget(chip)

    layout.addWidget(Hairline())
    startup = _row(layout, 66)
    labels = QVBoxLayout()
    labels.setSpacing(0)
    host.schedule_startup_label = StudioLabel(host._tr("schedule.row_startup"), icon="monitor")
    host.schedule_startup_status = StudioLabel(host._tr("schedule.startup_hint"), soft=True)
    host.schedule_startup_status.setContentsMargins(28, 0, 0, 0)
    labels.addStretch()
    labels.addWidget(host.schedule_startup_label)
    labels.addWidget(host.schedule_startup_status)
    labels.addStretch()
    startup.addLayout(labels, 1)
    host.schedule_startup_button = AccentSwitch()
    host.schedule_startup_button.setFixedSize(42, 26)
    startup.addWidget(host.schedule_startup_button)
    host.schedule_card.setFixedHeight(layout.sizeHint().height())
    return host.schedule_card
