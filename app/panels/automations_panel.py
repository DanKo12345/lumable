"""Automation studio: rules and history share one toolbar and master switch."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from app.panels.list_rows import BTN_H, BTN_W, list_container
from app.panels.studio_section import StudioSection
from app.panels.types import PanelHost
from app.widgets import IconTile
from app.widgets.automation_studio import EmptyRuleArt, RuleGallery, RuleSwitch
from app.widgets.segmented_control import SegmentedControl
from app.widgets.studio_action import StudioAction
from app.widgets.sync_controls import _icon, _ink


def _tab_icon(painter, rect, key, active, enabled):
    _icon(painter, "workflow" if key == "rules" else "logs", rect.x(), rect.center().y(), 16,
          _ink("text" if active else "text_soft"))


def _note(text=""):
    note = QLabel(text)
    note.setObjectName("cardSubtitle")
    note.setWordWrap(True)
    return note


def _column():
    widget = QWidget()
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(14)
    return widget, layout


def build_automations_section(host: PanelHost) -> QWidget:
    host.automations_card, page = _column()
    bar = QHBoxLayout()
    bar.setSpacing(10)
    host.automations_tabs = SegmentedControl([
        ("rules", host._tr("automations.rules_title")),
        ("journal", host._tr("automations.journal_title")),
    ])
    host.automations_tabs.set_icon_painter(_tab_icon, (16, 16))
    host.automations_tabs.set_metrics(pad=12)
    bar.addWidget(host.automations_tabs)
    bar.addStretch()
    host.automations_pause_button = StudioAction(host._tr("automations.pause_button"), "pause")
    bar.addWidget(host.automations_pause_button)
    host.automations_add_button = StudioAction(host._tr("automations.editor_new"), "plus", accent=True)
    bar.addWidget(host.automations_add_button)
    page.addLayout(bar)

    host.automations_pause_row = QWidget()
    pause = QHBoxLayout(host.automations_pause_row)
    pause.setContentsMargins(0, 0, 0, 0)
    host.automations_pause_tile = IconTile("circle-play", "#72c7b7")
    host.automations_pause_status = _note()
    pause.addWidget(host.automations_pause_tile)
    pause.addWidget(host.automations_pause_status, 1)
    page.addWidget(host.automations_pause_row)

    host.automations_rules_card, rules = _column()
    host.automations_empty_art = EmptyRuleArt()
    rules.addWidget(host.automations_empty_art)
    host.automations_empty_hint = QLabel(host._tr("automations.empty_hint"))
    host.automations_empty_hint.setObjectName("settingsRowTitle")
    host.automations_empty_hint.setAlignment(Qt.AlignCenter)
    host.automations_empty_hint.setContentsMargins(0, 0, 0, 44)
    rules.addWidget(host.automations_empty_hint)
    host.automations_rules_list = RuleGallery()
    rules.addWidget(host.automations_rules_list)
    page.addWidget(host.automations_rules_card)

    host.automations_journal_card, journal = _column()
    host.automations_journal_empty = _note(host._tr("automations.journal_empty"))
    journal.addWidget(host.automations_journal_empty)
    host.automations_journal_list, host.automations_journal_layout = list_container(host)
    journal.addWidget(host.automations_journal_list)
    host.automations_journal_card.hide()
    page.addWidget(host.automations_journal_card)

    footer = QHBoxLayout()
    footer.setSpacing(10)
    host.automations_count = QLabel()
    host.automations_count.setObjectName("automationSummary")
    footer.addWidget(host.automations_count)
    host.automations_tasks_note = _note()
    host.automations_tasks_note.setObjectName("automationSummary")
    footer.addWidget(host.automations_tasks_note, 1)
    host.automations_master_label = QLabel(host._tr("automations.row_master"))
    host.automations_toggle_button = RuleSwitch()
    host.automations_master_label.setBuddy(host.automations_toggle_button)
    host.automations_toggle_button.setAccessibleName(host._tr("automations.row_master"))
    footer.addWidget(host.automations_master_label)
    footer.addWidget(host.automations_toggle_button)
    host.automations_legacy_button = StudioAction("", "app-window")
    host.automations_legacy_button.setFixedSize(36, 34)
    host.automations_legacy_button.setCheckable(True)
    footer.addWidget(host.automations_legacy_button)
    page.addLayout(footer)
    return host.automations_card


def build_automation_bridge_section(host: PanelHost) -> StudioSection:
    """The 0.3.5 handoff, shown only while there is something to hand over.

    Hidden from the start: on the vast majority of machines the bridge is not up,
    and a card explaining a migration that already happened would be noise.
    """
    host.automations_bridge_card = StudioSection(
        host._tr("automations.bridge_title"), icon="refresh-cw"
    )

    host.automations_bridge_hint = QLabel(host._tr("automations.bridge_hint"))
    host.automations_bridge_hint.setObjectName("cardSubtitle")
    host.automations_bridge_hint.setWordWrap(True)
    host.automations_bridge_card.content_layout.addWidget(host.automations_bridge_hint)

    host.automations_bridge_status = QLabel("")
    host.automations_bridge_status.setObjectName("cardSubtitle")
    host.automations_bridge_status.setWordWrap(True)
    host.automations_bridge_status.hide()
    host.automations_bridge_card.content_layout.addWidget(host.automations_bridge_status)

    host.automations_bridge_button = StudioAction(host._tr("automations.bridge_button"), role="accent_soft")
    host.automations_bridge_button.setFixedHeight(host._sz(BTN_H))
    host.automations_bridge_button.setMinimumWidth(host._sz(BTN_W))
    action_row = QHBoxLayout()
    action_row.setContentsMargins(0, 0, 0, 0)
    action_row.addStretch(1)
    action_row.addWidget(host.automations_bridge_button)
    host.automations_bridge_card.content_layout.addLayout(action_row)

    host.automations_bridge_card.hide()
    return host.automations_bridge_card
