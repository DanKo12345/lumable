"""Settings overview and routes to the existing device and integration editors."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from app.app_info import APP_VERSION, APP_VERSION_STAGE
from app.panels.device_panel import build_device_section
from app.panels.diagnostics_panel import build_diagnostics_section
from app.panels.hotkeys_panel import build_hotkeys_section
from app.panels.list_rows import Hairline, list_container
from app.panels.local_api_panel import build_local_api_section
from app.panels.mqtt_panel import build_mqtt_section
from app.widgets.accent_switch import AccentSwitch
from app.widgets.settings_studio import SettingLink, StripBanner, ThemeChoice
from app.widgets.studio_action import StudioAction
from app.widgets.timer_studio import StudioLabel, TimerPair


class SettingsPanel(QWidget):
    def __init__(self, host):
        super().__init__()
        self.host = host
        self.setObjectName("settingsStudio")
        self._texts = []
        self._api_failed = False
        self._detail = None
        self._editors = {
            "hotkeys": build_hotkeys_section(host),
            "api": build_local_api_section(host),
            "mqtt": build_mqtt_section(host),
        }
        self._details = {
            "devices": build_device_section(host),
            "diagnostics": build_diagnostics_section(host),
            "groups": host.groups_card,
        }
        self._links = {}
        self._switches = {}
        self._root = QVBoxLayout(self)
        self._root.setContentsMargins(0, 0, 0, 0)
        self._root.setSpacing(12)
        self.overview = QWidget()
        layout = QVBoxLayout(self.overview)
        layout.setContentsMargins(4, 5, 4, 0)
        layout.setSpacing(host._sz(18))
        layout.addWidget(self._banner())
        layout.addWidget(host.license_status_banner)
        layout.addWidget(TimerPair(self._appearance(), self._management()))
        # Editors span both columns: even at minimum width there is space for
        # key capture, masked network credentials and field-level errors.
        for key, card in self._editors.items():
            collapse = self._label(StudioAction("", "chevron-up"), "settings.collapse")
            collapse.clicked.connect(lambda checked=False, k=key: self._collapse(k))
            card.header_layout.addWidget(collapse)
            layout.addWidget(card)
            card.hide()
        layout.addWidget(Hairline())
        layout.addLayout(self._footer())
        self._root.addWidget(self.overview)
        self.back = StudioAction("", "chevron-left")
        self.back.clicked.connect(self.home)
        self._root.addWidget(self.back, 0, Qt.AlignLeft)
        self.back.hide()
        for key in ("devices", "diagnostics"):
            self._root.addWidget(self._details[key])
            self._details[key].hide()
        self.relocalize()

    def _label(self, widget, key):
        self._texts.append((widget, key))
        widget.setText(self.host._tr(key))
        return widget

    def _banner(self):
        host = self.host
        self.banner = banner = StripBanner()
        banner.setMinimumHeight(host._sz(184))
        stack = QVBoxLayout(banner)
        stack.setContentsMargins(host._sz(26), 16, 16, 16)
        stack.setSpacing(5)
        stack.setAlignment(Qt.AlignVCenter)
        stack.addWidget(self._label(StudioLabel("", icon="bluetooth"), "device.primary_section"))
        self.device_name = QLabel()
        self.device_name.setTextFormat(Qt.PlainText)
        self.device_name.setObjectName("studioTitle")
        self.device_name.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.device_status = StudioLabel("", soft=True)
        self.dot = QLabel()
        self.dot.setFixedSize(8, 8)
        status_line = QHBoxLayout()
        status_line.setSpacing(8)
        status_line.addWidget(self.dot)
        status_line.addWidget(self.device_status, 1)
        stack.addWidget(self.device_name)
        stack.addLayout(status_line)
        stack.addSpacing(8)
        row = QHBoxLayout()
        row.setSpacing(10)
        self.check = StudioAction("", "scan", accent=True)
        self.check.clicked.connect(self._device_action)
        row.addWidget(self.check)
        self.devices = self._label(StudioAction("", "layers-3"), "settings.devices")
        self.devices.clicked.connect(lambda: self.open_detail("devices"))
        row.addWidget(self.devices)
        row.addStretch(1)
        stack.addLayout(row)
        return banner

    def _device_action(self):
        host = self.host
        self.open_detail("devices")
        if host._is_connected:
            if not host.strip_check_button.isHidden():
                host.strip_check_button.click()
        else:
            host.scan_button.click()

    def sync_device(self):
        host = self.host
        connected = host._is_connected
        name = host.device_status_hint.text() if connected else ""
        self._details["devices"].sync_device(connected, name)
        if self.banner.connected != connected:
            self.banner.connected = connected
            self.banner.update()
        dot = "#39bc92" if connected else "#9197a1"
        style = f"background: {dot}; border-radius: 4px;"
        if self.dot.styleSheet() != style:
            self.dot.setStyleSheet(style)
        self.device_name.setText(name or host._tr("device.status.connected" if connected else "device.status.not_connected"))
        self.device_name.setToolTip(name)
        status = host._tr("device.status.connected") + "  ·  Bluetooth" if connected else host._tr("device.preview_hint")
        if connected and not host.device_primary_experimental.isHidden():
            status += "  ·  " + host._tr("device.experimental")
        self.device_status.setText(status)
        self.check.setText(host._tr("strip_check.title" if connected else "device.find_strip"))
        self.check.setEnabled((host.strip_check_button.isEnabled() or host.strip_check_button.isHidden())
                              if connected else host.scan_button.isEnabled())
        self.check.setToolTip(host.strip_check_button.toolTip() if connected else "")

    def _column(self, title):
        column = QWidget()
        box = QVBoxLayout(column)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(9)
        box.addWidget(self._label(StudioLabel("", title=True), title))
        surface, rows = list_container(self.host)
        box.addWidget(surface, 1)
        return column, rows

    def _row(self, rows, left, right=None):
        if rows.count():
            rows.addWidget(Hairline())
        widget = QWidget()
        widget.setMinimumHeight(self.host._sz(59))
        line = QHBoxLayout(widget)
        line.setContentsMargins(6, 2, 14, 2)
        line.setSpacing(6)
        line.addWidget(left, 1)
        if right is not None:
            line.addWidget(right)
        rows.addWidget(widget, 1)
        return line

    def _appearance(self):
        host = self.host
        column, rows = self._column("settings.interface")
        themes = QHBoxLayout()
        themes.setContentsMargins(12, 8, 12, 9)
        themes.setSpacing(6)
        host.theme_choices = {}
        for mode in ("auto", "light", "dark"):
            button = ThemeChoice(mode)
            button.clicked.connect(lambda checked=False, m=mode: host._theme_controller.set_theme(m))
            host.theme_choices[mode] = button
            themes.addWidget(button, 1)
        host.theme_button = host.theme_choices["auto"]
        rows.addLayout(themes)
        host._settings_labels = []
        for key, glyph, control in (
            ("settings.language", "globe", host.language_combo),
            ("settings.motion", "orbit", host.motion_combo),
            ("settings.fps", "gauge", host.performance_combo),
        ):
            label = StudioLabel(host._tr(key), icon=glyph)
            label.setBuddy(control)
            control.setAccessibleName(label.text())
            host._settings_labels.append((key, label, control))
            self._row(rows, label, control).setContentsMargins(16, 2, 14, 2)
        return column

    def _management(self):
        host = self.host
        column, rows = self._column("settings.manage")
        for key, title, icon, tint, action in (
            ("hotkeys", "hotkeys.title", "keyboard", "#baa7ff", host.hotkeys_toggle_button),
            ("api", "settings.remote", "network", "#63dac8", host.api_enable_button),
            ("mqtt", "settings.home", "workflow", "#ffc088", host.mqtt_enable_button),
        ):
            link = self._label(SettingLink(icon, tint, fold=True), title)
            self._links[key] = link
            link.clicked.connect(lambda opened, k=key: self._expand(k if opened else None))
            switch = AccentSwitch()
            switch.setFixedSize(host._sz(44), host._sz(26))
            self._switches[key] = switch
            # The editor owns consent, errors and persistence. Mirror its final
            # checked state even when a rejected click emits no toggled signal.
            action.toggled.connect(switch.setChecked)
            switch.clicked.connect(lambda checked=False, a=action, s=switch: self._toggle(a, s))
            line = self._row(rows, link, switch)
            if key == "mqtt":
                self.configure = self._label(StudioAction(""), "settings.configure")
                self.configure.clicked.connect(link.click)
                line.addWidget(self.configure)
        for key, title, icon, tint in (
            ("groups", "groups.title", "layers-3", "#88baff"),
            ("diagnostics", "settings.diagnostics", "diagnostics", "#69dac3"),
        ):
            link = self._label(SettingLink(icon, tint), title)
            self._links[key] = link
            link.clicked.connect(lambda checked=False, k=key: self.open_detail(k))
            self._row(rows, link)
        return column

    def _toggle(self, action, switch):
        action.click()
        switch.setChecked(action.isChecked())
        if action is self.host.api_enable_button and self._api_failed:
            self._expand("api")

    def sync_api(self, running, loopback, *, failed):
        self._api_failed = failed
        key = "api.start_failed" if failed else "api.title"
        if running:
            # Never repeat a revealed LAN address on the overview.
            key = "settings.local_only" if loopback else "api.running_masked"
        api = self._links["api"]
        api.hint = self.host._tr(key)
        api.setToolTip(api.hint)
        api.setAccessibleDescription(api.hint)
        api.update()

    def sync_mqtt(self, *, configured):
        host = self.host
        mqtt = self._links["mqtt"]
        mqtt.hint = host.mqtt_status_label.text() if host.mqtt_enable_button.isChecked() else "Home Assistant · MQTT"
        mqtt.setToolTip(mqtt.hint)
        mqtt.setAccessibleDescription(mqtt.hint)
        mqtt.update()
        configured = configured or host.mqtt_enable_button.isChecked()
        self.configure.setVisible(not configured)
        self._switches["mqtt"].setVisible(configured)

    def _footer(self):
        host = self.host
        row = QHBoxLayout()
        row.setSpacing(10)
        self.license = self._label(StudioAction("", "crown"), "transfer.row")
        self.license.clicked.connect(host._show_license_overlay)
        row.addWidget(self.license)
        self._label(host.transfer_license_button, "transfer.action")
        row.addWidget(host.transfer_license_button)
        row.addStretch(1)
        row.addWidget(host.about_button)
        version = f"{APP_VERSION} {APP_VERSION_STAGE}".strip()
        self.updates = StudioAction(version, "download")
        self.updates.clicked.connect(host.check_update_button.click)
        row.addWidget(self.updates)
        return row

    def relocalize(self):
        host = self.host
        for widget, key in self._texts:
            widget.setText(host._tr(key))
        for key, switch in self._switches.items():
            switch.setAccessibleName(self._links[key].text())
        self.back.setText(host._tr("dialog.back"))
        self.updates.setToolTip(host._tr("updates.check"))
        self.updates.setAccessibleName(host._tr("updates.check"))
        if hasattr(host, "device_status_hint"):
            self.sync_device()

    def _collapse(self, key):
        self._expand(None)
        self._links[key].setFocus(Qt.OtherFocusReason)
        self.host.body_scroll.verticalScrollBar().setValue(0)

    def _expand(self, key):
        for name, card in self._editors.items():
            self._links[name].setChecked(key == name)
            card.setVisible(key == name)
        if key:
            QTimer.singleShot(0, self, lambda: self._reveal(key))

    def _reveal(self, key):
        card = self._editors[key]
        if card.isVisible():
            scroll = self.host.body_scroll
            y = card.mapTo(scroll.widget(), card.rect().topLeft()).y()
            if y + card.height() > scroll.viewport().height() + scroll.verticalScrollBar().value():
                scroll.verticalScrollBar().setValue(y - self.host._sz(76))

    def open_detail(self, key):
        if self._detail == key:
            return
        self.home()
        self._detail = key
        self.overview.hide()
        self.back.show()
        card = self._details[key]
        if key == "groups":
            # Share the actual editor with Scenes, including unsaved input.
            self._root.addWidget(card)
        card.show()
        self.host.body_scroll.verticalScrollBar().setValue(0)
        self.back.setFocus(Qt.OtherFocusReason)

    def home(self):
        if not self._detail:
            return
        key = self._detail
        self._detail = None
        card = self._details[key]
        card.hide()
        if key == "groups":
            self.host.scenes_card.layout().insertWidget(2, card)
            card.setVisible(self.host.groups_toggle.isChecked())
        self.back.hide()
        self.overview.show()
        self.host.body_scroll.verticalScrollBar().setValue(0)
        self._links.get(key, self.devices).setFocus(Qt.OtherFocusReason)
