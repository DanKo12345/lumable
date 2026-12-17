from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QBoxLayout,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from app.capture_regions import REGION_IDS
from app.panels.card_header import pro_badge
from app.panels.list_rows import Hairline
from app.panels.types import PanelHost
from app.screen_profiles import PROFILE_IDS
from app.ui_metrics import SPACE_MD
from app.widgets import StaticPopupComboBox
from app.widgets.capture_area_selector import CaptureAreaSelector
from app.widgets.segmented_control import SegmentedControl
from app.widgets.sync_controls import FineTuneButton, ResponseProfiles, SyncChoice, SyncLights, SyncTabs, ZoneAction
from app.widgets.sync_desk import SyncDesk


def _build_fusion_tune_row(host: PanelHost):
    """The combined mode's settings, unadorned and hidden until asked for.

    Deliberately not a card and not a permanent row: these are set once and then
    left alone. The controls here are *views* of the music card's values, not a
    second set — one slider, one saved number, one handler. A copy would drift,
    and the first person to notice would be someone whose beat behaved
    differently depending on which screen they had set it from.
    """
    host.fusion_tune_row = QWidget()
    host.fusion_tune_row.setObjectName("fusionTuneRow")
    layout = QHBoxLayout(host.fusion_tune_row)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(host._sz(10))

    host.fusion_source_segment = SegmentedControl([
        ("system", host._tr("music.source_system")),
        ("mic", host._tr("music.source_mic")),
    ])
    host.fusion_source_segment.set_metrics(pad=host._sz(10))
    host.fusion_source_segment.setAccessibleName(host._tr("music.source_title"))

    host.fusion_beat_label = QLabel(host._tr("music.beat"))
    host.fusion_beat_label.setObjectName("sliderLabel")
    host.fusion_beat_slider = host._slider("green")
    host.fusion_beat_slider.setRange(0, 100)
    host.fusion_beat_slider.setAccessibleName(host._tr("music.beat"))
    host.fusion_beat_value = host._pill("40%")

    layout.addWidget(host.fusion_source_segment, 0, Qt.AlignVCenter)
    layout.addSpacing(host._sz(6))
    layout.addWidget(host.fusion_beat_label, 0, Qt.AlignVCenter)
    layout.addWidget(host.fusion_beat_slider, 1)
    layout.addWidget(host.fusion_beat_value, 0, Qt.AlignVCenter)

    host.fusion_tune_row.setVisible(False)
    return host.fusion_tune_row


class SyncStudio(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("syncStudio")
        self.content = QVBoxLayout(self)
        self.content.setContentsMargins(2, 2, 2, 6)
        self.content.setSpacing(16)
        self.zones = QBoxLayout(QBoxLayout.LeftToRight)
        self.options = QBoxLayout(QBoxLayout.LeftToRight)

    def toggle_details(self, opened):
        self.details.setVisible(opened)
        self._size_desk()

    def _size_desk(self):
        height = min(336, round(self.width() * .28))
        if not self.details.isHidden() and not self.capture.isHidden():
            height -= 96 if self.width() >= 930 else 54
        self.desk.setFixedHeight(max(130, height))

    def resizeEvent(self, event):
        self._size_desk()
        width = event.size().width()
        for layout, threshold in ((self.zones, 870), (self.options, 930)):
            narrow = width < threshold
            layout.setDirection(QBoxLayout.TopToBottom if narrow else QBoxLayout.LeftToRight)
            layout.setSpacing(10 if narrow else 24)


class ModeRow(QWidget):
    """Keep long preview and error messages readable beside the mode tabs."""

    def __init__(self, host):
        super().__init__()
        self.setObjectName("settingsRow")
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(12)
        self.grid.setVerticalSpacing(3)
        self.grid.setColumnStretch(1, 1)
        self.grid.addWidget(host.fusion_mode_controls, 0, 0)
        host.ambient_status_label = QLabel(host._tr("ambient.status_off"))
        host.ambient_status_label.setObjectName("settingsRowStatus")
        host.ambient_status_label.setWordWrap(True)
        host.ambient_status_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        host.ambient_status_label.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        self.status = QWidget()
        line = QHBoxLayout(self.status)
        line.setContentsMargins(0, 0, 0, 0)
        line.addStretch(1)
        host.ambient_live_dot = QLabel()
        host.ambient_live_dot.setFixedSize(8, 8)
        host.ambient_live_dot.setStyleSheet("background: #32bc90; border-radius: 4px;")
        host.ambient_live_dot.hide()
        line.addWidget(host.ambient_live_dot, 0, Qt.AlignVCenter)
        line.addWidget(host.ambient_status_label)
        line.addWidget(host.ambient_lock_label, 0, Qt.AlignVCenter)
        self.grid.addWidget(host.ambient_toggle_button, 0, 2)
        self.grid.addWidget(self.status, 0, 1)
        self._compact = False

    def resizeEvent(self, event):
        compact = event.size().width() < 780
        if compact != self._compact:
            self._compact = compact
            self.grid.removeWidget(self.status)
            if compact:
                self.grid.addWidget(self.status, 1, 0, 1, 3)
            else:
                self.grid.addWidget(self.status, 0, 1)


def _build_mode(host: PanelHost) -> QWidget:
    host.ambient_lock_label = pro_badge(host, "ambient.pro_locked")
    host.ambient_toggle_button = host._button(host._tr("ambient.toggle_off"), "accent_soft")
    host.ambient_toggle_button.setCheckable(True)
    host.ambient_toggle_button.setFixedSize(max(158, host._sz(158)), host._sz(42))
    host.fusion_mode_segment = SyncTabs(
        [(key, host._tr(f"fusion.mode.{key}")) for key in ("screen", "screen_music")]
    )
    host.fusion_tune_button = host._button("", "ghost")
    host.fusion_tune_button.set_icon_kind("sliders-horizontal")
    host.fusion_tune_button.setIconSize(QSize(host._sz(16), host._sz(16)))
    host.fusion_tune_button.setCheckable(True)
    host.fusion_tune_button.setFixedSize(host._sz(32), host._sz(34))
    host.fusion_tune_button.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
    host.fusion_tune_button.setAccessibleName(host._tr("fusion.tune"))
    host.fusion_tune_button.setToolTip(host._tr("fusion.tune"))

    # Animate a permanent slot rather than the button itself. Removing a hidden
    # widget from QHBoxLayout also removes one layout gap, which made the last
    # frame of the exit animation jump even after the button had faded out.
    host.fusion_tune_slot = QWidget()
    host.fusion_tune_slot.setObjectName("fusionTuneSlot")
    host.fusion_tune_slot.setMinimumWidth(0)
    host.fusion_tune_slot.setMaximumWidth(host._sz(32 + SPACE_MD))
    host.fusion_tune_slot.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
    tune_slot_layout = QHBoxLayout(host.fusion_tune_slot)
    tune_slot_layout.setContentsMargins(host._sz(SPACE_MD), 0, 0, 0)
    tune_slot_layout.setSpacing(0)
    tune_slot_layout.addWidget(host.fusion_tune_button, 0, Qt.AlignVCenter)

    host.fusion_mode_controls = QWidget()
    mode_controls_layout = QHBoxLayout(host.fusion_mode_controls)
    mode_controls_layout.setContentsMargins(0, 0, 0, 0)
    mode_controls_layout.setSpacing(0)
    mode_controls_layout.addWidget(host.fusion_mode_segment, 0, Qt.AlignVCenter)
    mode_controls_layout.addWidget(host.fusion_tune_slot, 0, Qt.AlignVCenter)
    return ModeRow(host)


def _build_zones(host: PanelHost, panel: SyncStudio):
    host.ambient_layout_row = QWidget()
    host.ambient_layout_row.setLayout(panel.zones)
    panel.zones.setContentsMargins(0, 0, 0, 0)
    choices = QHBoxLayout()
    choices.setSpacing(12)
    host.ambient_layout_choice = SyncChoice(
        host, [(key, host._tr(f"ambient.layout.{key}")) for key in ("single", "zones")]
    )
    choices.addWidget(host.ambient_layout_choice)
    host.ambient_zone_source_row = QWidget()
    source = QHBoxLayout(host.ambient_zone_source_row)
    source.setContentsMargins(0, 0, 0, 0)
    source.setSpacing(12)
    separator = Hairline(vertical=True)
    separator.setFixedHeight(21)
    source.addWidget(separator, 0, Qt.AlignVCenter)
    host.ambient_zone_source_choice = SyncChoice(
        host, [(key, host._tr(f"ambient.layout.source_{key}")) for key in ("screen", "manual")]
    )
    source.addWidget(host.ambient_zone_source_choice)
    choices.addWidget(host.ambient_zone_source_row)
    choices.addStretch()
    panel.zones.addLayout(choices)
    host.ambient_layout_row.hide()
    host.ambient_layout_divider = Hairline()
    host.ambient_layout_divider.hide()

    host.ambient_preview = SyncLights()
    host.ambient_manual_zones = QWidget()
    manual_colors = QHBoxLayout(host.ambient_manual_zones)
    manual_colors.setContentsMargins(0, 0, 0, 0)
    manual_colors.setSpacing(host._sz(4))
    host.ambient_preview_label = QLabel(host._tr("ambient.layout.strip"))
    host.ambient_preview_label.setObjectName("sceneFormHeading")
    manual_colors.addWidget(host.ambient_preview_label)
    manual_colors.addSpacing(12)
    host.ambient_zone_color_buttons = tuple(
        QPushButton(host._tr(f"ambient.layout.{side}"), host.ambient_manual_zones)
        for side in ("left", "right")
    )
    for button in host.ambient_zone_color_buttons:
        button.setFixedHeight(host._sz(42))
        button.setCursor(Qt.PointingHandCursor)
        button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        manual_colors.addWidget(button, 1)
    host.ambient_manual_zones.hide()
    host.ambient_zone_actions = QWidget()
    zone_actions = QHBoxLayout(host.ambient_zone_actions)
    zone_actions.setContentsMargins(0, 0, 0, 0)
    zone_actions.setSpacing(12)
    zone_actions.addWidget(host.ambient_preview)
    host.ambient_zone_test_button = ZoneAction("scan", host._tr("ambient.layout.test"))
    host.ambient_zone_swap_button = ZoneAction("arrow-right-left", host._tr("ambient.layout.swap"))
    host.ambient_zone_swap_button.setCheckable(True)
    zone_actions.addWidget(host.ambient_zone_swap_button)
    host.ambient_test_divider = Hairline(vertical=True)
    host.ambient_test_divider.setFixedHeight(21)
    zone_actions.addWidget(host.ambient_test_divider, 0, Qt.AlignVCenter)
    zone_actions.addWidget(host.ambient_zone_test_button)
    panel.zones.addWidget(host.ambient_zone_actions, 0, Qt.AlignLeft)
    host.ambient_zone_actions.hide()


def _build_capture(host: PanelHost, panel: SyncStudio):
    host.ambient_capture_options = panel.capture = QWidget()
    profile = QVBoxLayout(panel.capture)
    profile.setContentsMargins(2, 3, 2, 0)
    profile.setSpacing(16)
    host.ambient_profile_title_label = QLabel(host._tr("ambient.profile_title"))
    host.ambient_profile_title_label.setObjectName("syncProfileHeading")
    profile.addWidget(host.ambient_profile_title_label)
    host.ambient_profile_segment = ResponseProfiles(
        [(pid, host._tr(f"ambient.profile.{pid}")) for pid in PROFILE_IDS]
    )
    profile.addWidget(host.ambient_profile_segment)
    profile.addSpacing(8)
    profile.addWidget(Hairline())
    host.ambient_fine_tune = FineTuneButton()
    host.ambient_fine_tune.setText(host._tr("ambient.fine_tune"))
    host.ambient_fine_tune.toggled.connect(panel.toggle_details)
    profile.addWidget(host.ambient_fine_tune)
    panel.details = QWidget()
    panel.details.setLayout(panel.options)
    panel.options.setContentsMargins(0, 0, 0, 0)
    panel.details.hide()
    profile.addWidget(panel.details)
    area = QVBoxLayout()
    panel.options.addLayout(area, 1)
    capture_options = QVBoxLayout()
    capture_options.setSpacing(2)
    panel.options.addLayout(capture_options, 1)
    host.ambient_area_selector = CaptureAreaSelector(
        {region: host._tr(f"ambient.region.{region}") for region in REGION_IDS}
    )
    host.ambient_area_selector.set_texts(
        title=host._tr("ambient.area_title"),
        help_text=host._tr("ambient.area_help"),
        labels={region: host._tr(f"ambient.region.{region}") for region in REGION_IDS},
        tooltips={region: host._tr(f"ambient.region_tip.{region}") for region in REGION_IDS},
    )
    host.ambient_area_selector.layout().setSpacing(8)
    host.ambient_area_selector.title.setObjectName("sceneFormHeading")
    area.addWidget(host.ambient_area_selector)

    host.ambient_saturation_slider = host._slider("purple")
    host.ambient_saturation_slider.setRange(0, 100)
    host.ambient_saturation_value = host._pill("55%")
    capture_options.addLayout(
        host._slider_row(
            host._tr("ambient.intensity"),
            host.ambient_saturation_slider,
            host.ambient_saturation_value,
            "ambient.intensity",
        )
    )

    host.ambient_smoothing_slider = host._slider("blue")
    host.ambient_smoothing_slider.setRange(0, 100)
    host.ambient_smoothing_value = host._pill("65%")
    capture_options.addLayout(
        host._slider_row(
            host._tr("ambient.smoothness"),
            host.ambient_smoothing_slider,
            host.ambient_smoothing_value,
            "ambient.smoothness",
        )
    )

    for slider in (host.ambient_saturation_slider, host.ambient_smoothing_slider):
        slider.setMinimumHeight(44)
    for key in ("ambient.intensity", "ambient.smoothness"):
        host._slider_labels[key].setFixedWidth(host._sz(118))

    host.ambient_monitor_combo = None
    screens = QGuiApplication.screens()
    if len(screens) > 1:
        monitor = StaticPopupComboBox(lambda: host._theme_tokens, lambda: host._is_dark)
        monitor.setMinimumHeight(host._control_height)
        monitor.setMinimumWidth(host._sz(168))
        for index, screen in enumerate(screens):
            geometry = screen.geometry()
            monitor.addItem(f"{host._tr('ambient.monitor')} {index + 1} ({geometry.width()}×{geometry.height()})", index)
        host.ambient_monitor_combo = monitor
        area.addWidget(monitor, 0, Qt.AlignLeft)


def build_ambient_section(host: PanelHost) -> QWidget:
    panel = SyncStudio()
    host.ambient_card = panel
    panel.content.addWidget(_build_mode(host))
    panel.content.addWidget(_build_fusion_tune_row(host))
    _build_zones(host, panel)
    _build_capture(host, panel)
    host.sync_desk = panel.desk = SyncDesk(host.ambient_preview, host.ambient_area_selector)
    panel.content.addWidget(panel.desk)
    panel.content.addWidget(host.ambient_layout_row)
    panel.content.addWidget(host.ambient_layout_divider)
    panel.content.addWidget(host.ambient_manual_zones)
    panel.content.addWidget(panel.capture)
    return panel
