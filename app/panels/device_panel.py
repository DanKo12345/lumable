from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from app.constants import ROW_SPACING_TIGHT
from app.panels.list_rows import Hairline
from app.panels.types import PanelHost
from app.widgets.settings_studio import SettingsCombo, StripBanner
from app.widgets.studio_action import StudioAction
from app.widgets.timer_studio import StudioLabel


class DeviceSection(QWidget):
    def __init__(self, host: PanelHost):
        super().__init__()
        self.title_label = StudioLabel(host._tr("device.title"), icon="bluetooth", title=True)
        self.primary = StripBanner(preview_offline=False)
        self.discovery = QWidget()
        self.name = QLabel()
        self.address = QLabel()
        self.extras = QWidget()
        self._host = host
        self._connected = None

    def sync_device(self, connected: bool, name: str):
        host = self._host
        self.name.setText(name)
        self.name.setToolTip(name)
        self.name.setVisible(bool(name))
        address = host._ble_events.primary_for_mirrors() if connected else ""
        self.address.setText(address if connected and name != address else "")
        self.address.setVisible(bool(self.address.text()))
        if self._connected != connected:
            self._connected = connected
            self.primary.connected = connected
            self.primary.update()
            # The same picker selects a primary before connection, then a mirror.
            if connected:
                self.extras.layout().insertWidget(2, self.discovery)
            else:
                self.layout().insertWidget(1, self.discovery)
            host.scan_button.setVisible(not connected)
            host.last_device_label.setVisible(not connected)
            host.add_mirror_button.setVisible(connected)
        self.sync_picker()

    def sync_picker(self):
        host = self._host
        self.extras.setVisible(self._connected or not host.mirror_list_container.isHidden())
        # With no other controller available, Add strip starts its own scan.
        self.discovery.setVisible(not self._connected or host._ble_events._has_mirror_candidate())


def build_device_section(host: PanelHost) -> DeviceSection:
    host.device_card = card = DeviceSection(host)
    layout = QVBoxLayout(card)
    layout.setContentsMargins(4, 0, 4, 0)
    layout.setSpacing(12)
    header = QHBoxLayout()
    header.addWidget(card.title_label)
    header.addStretch(1)
    host.supported_controllers_button = StudioAction(host._tr("device.supported"), "list-checks")
    header.addWidget(host.supported_controllers_button)
    layout.addLayout(header)

    row = QHBoxLayout(card.discovery)
    row.setSpacing(10)
    row.setContentsMargins(0, 0, 0, 0)
    host.device_combo = SettingsCombo(host, stretch=True)
    host.device_combo.setPlaceholderText(host._tr("device.primary_section"))
    host.device_picker_experimental = QLabel()
    host.device_picker_experimental.setObjectName("deviceExperimentalBadge")
    host.device_picker_experimental.hide()
    host.scan_button = StudioAction(host._tr("device.find"), "search", accent=True)
    row.addWidget(host.device_combo, 1)
    row.addWidget(host.device_picker_experimental, 0, Qt.AlignVCenter)
    row.addWidget(host.scan_button)

    host.last_device_label = QLabel("")
    host.last_device_label.setObjectName("lastDeviceHint")
    host.last_device_label.setTextFormat(Qt.PlainText)
    host.last_device_label.setWordWrap(True)
    host.last_device_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
    layout.addWidget(host.last_device_label)
    host.device_onboarding_label = QLabel(host._tr("device.onboarding_hint"))
    host.device_onboarding_label.setObjectName("deviceOnboardingHint")
    host.device_onboarding_label.setWordWrap(True)
    layout.addWidget(host.device_onboarding_label)

    host.primary_strip_row = card.primary
    primary_layout = QGridLayout(host.primary_strip_row)
    primary_layout.setContentsMargins(22, 18, 22, 18)
    primary_layout.setHorizontalSpacing(ROW_SPACING_TIGHT)
    primary_layout.setVerticalSpacing(10)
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
    card.primary.ribbon_labels = (card.name, host.device_primary_meta)
    heading_row = QHBoxLayout()
    heading_row.setSpacing(ROW_SPACING_TIGHT)
    heading_row.addWidget(host.device_primary_heading)
    heading_row.addWidget(host.device_primary_experimental, 0, Qt.AlignVCenter)
    card.address.setObjectName("lastDeviceHint")
    card.address.setTextFormat(Qt.PlainText)
    card.address.setTextInteractionFlags(Qt.TextSelectableByMouse)
    heading_row.addWidget(card.address)
    heading_row.addStretch(1)
    primary_info = QVBoxLayout()
    primary_info.setSpacing(host._sz(2))
    primary_info.addLayout(heading_row)
    card.name.setObjectName("studioTitle")
    card.name.setTextFormat(Qt.PlainText)
    card.name.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    card.name.hide()
    primary_info.addWidget(card.name)
    primary_info.addWidget(host.device_primary_meta)
    primary_layout.addLayout(primary_info, 0, 0, Qt.AlignVCenter)

    # device_status now lives in the persistent top region.
    host.connect_button = StudioAction(host._tr("device.connect"), "bluetooth", accent=True)
    host.disconnect_button = StudioAction(host._tr("device.disconnect"), "power-off")
    # Naming the main strip belongs with the main strip's actions — keeping it
    # next to the mirror list made two identical "Rename" buttons ambiguous.
    host.rename_device_button = StudioAction(host._tr("device.rename_primary"), "pencil")
    host.rename_device_button.setVisible(False)
    host.logs_toggle_button = StudioAction(host._tr("device.show_logs"), "logs")
    # Shown when a scan found no controller anybody here can drive, or when a
    # compatibility check has finished. Those are the two moments where the
    # report is the useful next step and where, until now, somebody had to know
    # that Diagnostics existed and what to look for inside it.
    host.save_report_button = StudioAction(host._tr("device.save_report"), "download")
    host.save_report_button.setVisible(False)
    setup_actions = QHBoxLayout()
    setup_actions.setSpacing(ROW_SPACING_TIGHT)
    setup_actions.addWidget(host.save_report_button)
    setup_actions.addWidget(host.connect_button)
    primary_layout.addLayout(setup_actions, 0, 1, Qt.AlignVCenter)

    # Keep the connected controls below the full-width badge and details at narrow widths.
    connected_actions = QHBoxLayout()
    connected_actions.setSpacing(ROW_SPACING_TIGHT)
    connected_actions.addWidget(host.disconnect_button)
    connected_actions.addWidget(host.rename_device_button)
    connected_actions.addWidget(host.logs_toggle_button)
    connected_actions.addStretch(1)
    primary_layout.addLayout(connected_actions, 1, 0, 1, 2)
    layout.addWidget(card.primary)

    host.strip_check_status = QLabel()
    host.strip_check_status.setObjectName("deviceStripMeta")
    host.strip_check_status.setWordWrap(True)
    layout.addWidget(host.strip_check_status)
    check_row = QHBoxLayout()
    check_row.setSpacing(ROW_SPACING_TIGHT)
    host.strip_check_button = StudioAction(host._tr("strip_check.title"), "scan", accent=True)
    host.strip_check_report = StudioAction(host._tr("strip_check.save"), "download")
    host.strip_check_yes = StudioAction(host._tr("strip_check.yes"), "check", accent=True)
    host.strip_check_no = StudioAction(host._tr("strip_check.no"), "x")
    for action in (host.strip_check_button, host.strip_check_yes, host.strip_check_no, host.strip_check_report):
        check_row.addWidget(action)
    check_row.addStretch(1)
    layout.addLayout(check_row)

    layout.addWidget(card.extras)
    extras = QVBoxLayout(card.extras)
    extras.setContentsMargins(0, 0, 0, 0)
    extras.setSpacing(10)
    extras.addWidget(Hairline())
    mirrors_row = QHBoxLayout()
    mirrors_row.setSpacing(ROW_SPACING_TIGHT)
    mirrors_row.setContentsMargins(0, host._sz(10), 0, 0)
    host.device_mirrors_heading = QLabel(host._tr("device.mirrors_section"))
    host.device_mirrors_heading.setObjectName("deviceSectionLabel")
    host.add_mirror_button = StudioAction(host._tr("device.add_mirror"), "plus", accent=True)
    host.add_mirror_button.setEnabled(False)
    mirrors_row.addWidget(host.device_mirrors_heading, 0, Qt.AlignVCenter)
    mirrors_row.addStretch(1)
    mirrors_row.addWidget(host.add_mirror_button)
    extras.addLayout(mirrors_row)

    # Says what the empty list means and how to fill it, instead of nothing.
    host.mirror_empty_label = QLabel(host._tr("device.mirrors_empty"))
    host.mirror_empty_label.setObjectName("lastDeviceHint")
    host.mirror_empty_label.setWordWrap(True)
    extras.addWidget(host.mirror_empty_label)

    # List of mirror controllers (each row: name + Rename + Remove). Built on
    # demand by the event handler from BleController.mirrors_changed.
    host.mirror_list_container = QWidget()
    host.mirror_list_layout = QVBoxLayout(host.mirror_list_container)
    host.mirror_list_layout.setContentsMargins(0, host._sz(6), 0, 0)
    host.mirror_list_layout.setSpacing(host._sz(4))
    host.mirror_list_container.setVisible(False)
    extras.addWidget(host.mirror_list_container)

    card.sync_device(False, "")
    return card
