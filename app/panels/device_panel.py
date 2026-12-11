from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from app.constants import (
    DEVICE_ACTION_MIN_WIDTH,
    DEVICE_CONTENT_TOP_MARGIN,
    ROW_SPACING,
    ROW_SPACING_TIGHT,
    ROW_TOP_MARGIN,
    SCAN_BUTTON_MIN_WIDTH,
)
from app.panels.types import PanelHost
from app.widgets import GlassCard, StaticPopupComboBox


def build_device_section(host: PanelHost) -> GlassCard:
    host.device_card = host._card(host._tr("device.title"), host._tr("device.subtitle"), icon="device")
    host.device_card.setMinimumHeight(host._sz(162))
    host.device_card.content_layout.setContentsMargins(0, DEVICE_CONTENT_TOP_MARGIN, 0, 0)

    row = QHBoxLayout()
    row.setSpacing(ROW_SPACING)
    row.setContentsMargins(0, ROW_TOP_MARGIN, 0, 0)
    host.device_combo = StaticPopupComboBox(lambda: host._theme_tokens, lambda: host._is_dark)
    host.device_combo.setMinimumHeight(host._control_height)
    host.device_picker_experimental = QLabel()
    host.device_picker_experimental.setObjectName("deviceExperimentalBadge")
    host.device_picker_experimental.hide()
    host.scan_button = host._button(host._tr("device.find"), "accent")
    host.scan_button.setMinimumWidth(SCAN_BUTTON_MIN_WIDTH)
    row.addWidget(host.device_combo, 1)
    row.addWidget(host.device_picker_experimental, 0, Qt.AlignVCenter)
    row.addWidget(host.scan_button)
    host.device_card.content_layout.addLayout(row)

    host.last_device_label = QLabel("")
    host.last_device_label.setObjectName("lastDeviceHint")
    host.last_device_label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
    host.last_device_label.setMinimumHeight(22)
    host.last_device_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
    host.device_card.content_layout.addWidget(host.last_device_label)

    host.device_onboarding_label = QLabel(host._tr("device.onboarding_hint"))
    host.device_onboarding_label.setObjectName("deviceOnboardingHint")
    host.device_onboarding_label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
    host.device_onboarding_label.setWordWrap(True)
    host.device_onboarding_label.setMinimumHeight(24)
    host.device_card.content_layout.addWidget(host.device_onboarding_label)

    # ── Main strip ────────────────────────────────────────────────────
    # Discovery stays above. The actual controller gets a compact, self-contained
    # row so its name and actions read as one unit instead of floating apart.
    host.primary_strip_row = QWidget()
    host.primary_strip_row.setObjectName("deviceStripRow")
    primary_layout = QGridLayout(host.primary_strip_row)
    primary_layout.setContentsMargins(host._sz(14), host._sz(10), host._sz(12), host._sz(10))
    primary_layout.setHorizontalSpacing(ROW_SPACING_TIGHT)
    primary_layout.setVerticalSpacing(host._sz(2))
    primary_layout.setColumnStretch(0, 1)

    host.device_primary_heading = QLabel(host._tr("device.primary_section"))
    host.device_primary_heading.setObjectName("deviceStripTitle")
    host.device_primary_heading.setMinimumHeight(host._sz(20))
    host.device_primary_experimental = QLabel()
    host.device_primary_experimental.setObjectName("deviceExperimentalBadge")
    host.device_primary_experimental.hide()
    host.device_primary_meta = QLabel(host._tr("device.primary_empty"))
    host.device_primary_meta.setObjectName("deviceStripMeta")
    host.device_primary_meta.setWordWrap(True)
    heading_row = QHBoxLayout()
    heading_row.setSpacing(ROW_SPACING_TIGHT)
    heading_row.addWidget(host.device_primary_heading)
    heading_row.addWidget(host.device_primary_experimental, 0, Qt.AlignVCenter)
    heading_row.addStretch(1)
    primary_info = QVBoxLayout()
    primary_info.setSpacing(host._sz(2))
    primary_info.addLayout(heading_row)
    primary_info.addWidget(host.device_primary_meta)
    primary_layout.addLayout(primary_info, 0, 0, Qt.AlignVCenter)

    # device_status now lives in the persistent top region.
    host.connect_button = host._button(host._tr("device.connect"), "accent_soft")
    host.disconnect_button = host._button(host._tr("device.disconnect"), "ghost")
    # Naming the main strip belongs with the main strip's actions — keeping it
    # next to the mirror list made two identical "Rename" buttons ambiguous.
    host.rename_device_button = host._button(host._tr("device.rename_primary"), "ghost")
    host.rename_device_button.setVisible(False)
    host.logs_toggle_button = host._button(host._tr("device.show_logs"), "ghost")
    # Shown when a scan found no controller anybody here can drive, or when a
    # compatibility check has finished. Those are the two moments where the
    # report is the useful next step and where, until now, somebody had to know
    # that Diagnostics existed and what to look for inside it.
    host.save_report_button = host._button(host._tr("device.save_report"), "ghost")
    host.save_report_button.setVisible(False)
    for button in (
        host.connect_button,
        host.disconnect_button,
        host.rename_device_button,
        host.logs_toggle_button,
        host.save_report_button,
    ):
        button.setMinimumWidth(DEVICE_ACTION_MIN_WIDTH)
    setup_actions = QHBoxLayout()
    setup_actions.setSpacing(ROW_SPACING_TIGHT)
    setup_actions.addWidget(host.save_report_button)
    setup_actions.addWidget(host.connect_button)
    primary_layout.addLayout(setup_actions, 0, 1, Qt.AlignVCenter)

    # Keep the connected controls below the full-width badge and details at narrow widths.
    connected_actions = QHBoxLayout()
    connected_actions.setSpacing(ROW_SPACING_TIGHT)
    connected_actions.addStretch(1)
    connected_actions.addWidget(host.disconnect_button)
    connected_actions.addWidget(host.rename_device_button)
    connected_actions.addWidget(host.logs_toggle_button)
    primary_layout.addLayout(connected_actions, 1, 0, 1, 2)
    host.device_card.content_layout.addWidget(host.primary_strip_row)

    host.strip_check_status = QLabel()
    host.strip_check_status.setObjectName("deviceStripMeta")
    host.strip_check_status.setWordWrap(True)
    host.device_card.content_layout.addWidget(host.strip_check_status)
    check_row = QHBoxLayout()
    check_row.setSpacing(ROW_SPACING_TIGHT)
    host.strip_check_button = host._button(host._tr("strip_check.title"), "ghost")
    host.strip_check_report = host._button(host._tr("strip_check.save"), "ghost")
    host.strip_check_yes = host._button(host._tr("strip_check.yes"), "ghost")
    host.strip_check_no = host._button(host._tr("strip_check.no"), "ghost")
    for action in (host.strip_check_button, host.strip_check_yes, host.strip_check_no, host.strip_check_report):
        check_row.addWidget(action)
    check_row.addStretch(1)
    host.device_card.content_layout.addLayout(check_row)

    # ── Extra strips ──────────────────────────────────────────────────
    # "Add strip" now sits with the list it adds to, so it reads as one idea.
    mirrors_row = QHBoxLayout()
    mirrors_row.setSpacing(ROW_SPACING_TIGHT)
    mirrors_row.setContentsMargins(0, host._sz(10), 0, 0)
    host.device_mirrors_heading = QLabel(host._tr("device.mirrors_section"))
    host.device_mirrors_heading.setObjectName("deviceSectionLabel")
    host.add_mirror_button = host._button(host._tr("device.add_mirror"), "ghost")
    host.add_mirror_button.setMinimumWidth(DEVICE_ACTION_MIN_WIDTH)
    host.add_mirror_button.setEnabled(False)
    mirrors_row.addWidget(host.device_mirrors_heading, 0, Qt.AlignVCenter)
    mirrors_row.addStretch(1)
    mirrors_row.addWidget(host.add_mirror_button)
    host.device_card.content_layout.addLayout(mirrors_row)

    # Says what the empty list means and how to fill it, instead of nothing.
    host.mirror_empty_label = QLabel(host._tr("device.mirrors_empty"))
    host.mirror_empty_label.setObjectName("lastDeviceHint")
    host.mirror_empty_label.setWordWrap(True)
    host.device_card.content_layout.addWidget(host.mirror_empty_label)

    # List of mirror controllers (each row: name + Rename + Remove). Built on
    # demand by the event handler from BleController.mirrors_changed.
    host.mirror_list_container = QWidget()
    host.mirror_list_layout = QVBoxLayout(host.mirror_list_container)
    host.mirror_list_layout.setContentsMargins(0, host._sz(6), 0, 0)
    host.mirror_list_layout.setSpacing(host._sz(4))
    host.mirror_list_container.setVisible(False)
    host.device_card.content_layout.addWidget(host.mirror_list_container)

    # A quiet, always-available link to the in-app catalog of supported
    # controller families (opens About). Last, so it never crowds the actions.
    catalog_row = QHBoxLayout()
    catalog_row.setContentsMargins(0, host._sz(10), 0, 0)
    catalog_row.setSpacing(ROW_SPACING_TIGHT)
    host.supported_controllers_button = host._button(host._tr("device.supported"), "ghost")
    host.supported_controllers_button.setMinimumWidth(DEVICE_ACTION_MIN_WIDTH)
    catalog_row.addWidget(host.supported_controllers_button)
    catalog_row.addStretch(1)
    host.device_card.content_layout.addLayout(catalog_row)
    return host.device_card
