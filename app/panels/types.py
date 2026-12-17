from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from PySide6.QtGui import QAction
from PySide6.QtWidgets import QAbstractButton, QLabel, QLayout, QLineEdit, QMenu, QWidget

from app.widgets import (
    AccentPreview,
    EffectPreviewStrip,
    LiquidButton,
    LiquidSlider,
    SceneTileGrid,
    StaticPopupComboBox,
    TimeButton,
    ValueChip,
)
from app.widgets.capture_area_selector import CaptureAreaSelector
from app.widgets.color_studio import ColorWheel, DeskPreview
from app.widgets.studio_action import StudioAction

if TYPE_CHECKING:
    from app.panels.studio_section import StudioSection


class PanelHost(Protocol):
    _control_height: int
    _chip_height: int
    _theme_tokens: dict[str, str]
    _is_dark: bool
    _effect_key_by_code: dict[int, str]

    device_card: QWidget
    device_combo: StaticPopupComboBox
    scan_button: QAbstractButton
    last_device_label: QLabel
    device_onboarding_label: QLabel
    device_status: QLabel
    device_primary_meta: QLabel
    device_primary_experimental: QLabel
    device_picker_experimental: QLabel
    strip_check_button: QAbstractButton
    strip_check_report: QAbstractButton
    strip_check_yes: QAbstractButton
    strip_check_no: QAbstractButton
    strip_check_status: QLabel
    scenes_create_heading: QLabel
    scenes_saved_heading: QLabel
    scenes_empty_label: QLabel
    scenes_empty_state: QWidget
    scenes_grid: SceneTileGrid
    new_scene_button: LiquidButton
    scene_readout: QLabel
    scenes_card: QWidget
    groups_card: QWidget
    groups_toggle: LiquidButton
    groups_create_row: QWidget
    groups_empty_state: QWidget
    connect_button: QAbstractButton
    disconnect_button: QAbstractButton
    logs_toggle_button: QAbstractButton
    supported_controllers_button: QAbstractButton
    rename_device_button: QAbstractButton

    api_card: StudioSection
    mqtt_card: StudioSection
    hotkeys_card: StudioSection
    automations_bridge_card: StudioSection
    app_triggers_card: StudioSection
    hotkeys_toggle_button: StudioAction
    mqtt_enable_button: StudioAction
    mqtt_tls_button: StudioAction
    app_triggers_toggle_button: StudioAction
    api_disconnect_phones_button: StudioAction
    api_enable_button: StudioAction
    api_status_label: QLabel
    api_reveal_button: StudioAction
    api_token_label: QLabel
    api_port_label: QLabel
    api_token_field: QLineEdit
    api_copy_token_button: StudioAction
    api_regenerate_button: StudioAction
    api_port_field: QLineEdit
    api_lan_button: StudioAction
    api_lan_host_field: QLineEdit
    api_lan_warning: QLabel
    api_security_note: QLabel
    api_advanced_toggle: StudioAction
    api_advanced_container: QWidget
    api_help_button: StudioAction
    api_pair_button: StudioAction

    color_card: QWidget
    color_wheel: ColorWheel
    wheel_title: QLabel
    desk_preview: DeskPreview
    preview: AccentPreview
    red_slider: LiquidSlider
    green_slider: LiquidSlider
    blue_slider: LiquidSlider
    brightness_slider: LiquidSlider
    white_slider: LiquidSlider
    red_value: ValueChip
    green_value: ValueChip
    blue_value: ValueChip
    brightness_value: ValueChip
    color_history_label: QLabel
    color_history_buttons: list
    color_channels_label: QLabel
    color_light_label: QLabel
    pick_color_button: LiquidButton
    power_button: LiquidButton

    effects_card: QWidget
    effect_combo: StaticPopupComboBox
    effect_preview: EffectPreviewStrip
    speed_slider: LiquidSlider
    speed_value: ValueChip

    configs_card: QWidget
    save_profile_button: LiquidButton
    profile_list: object
    import_profiles_button: LiquidButton
    export_profiles_button: LiquidButton
    configs_menu_button: LiquidButton
    configs_reset_menu: QMenu
    reset_profiles_action: QAction

    check_update_button: QAbstractButton

    diagnostics_card: QWidget
    diagnostics_output: object
    diagnostics_support_label: QLabel
    diagnostics_report_label: QLabel
    diagnostics_logs_label: QLabel
    diagnostics_logs_hint: QLabel
    diagnostics_scan_label: QLabel
    diagnostics_scan_hint: QLabel
    diagnostics_update_label: QLabel
    diagnostics_update_hint: QLabel
    diagnostics_tools_list: QWidget
    copy_diagnostics_button: QAbstractButton
    report_device_button: QAbstractButton
    show_logs_button: QAbstractButton
    export_diagnostics_button: QAbstractButton
    export_scan_button: QAbstractButton

    schedule_card: QWidget
    schedule_toggle_button: QAbstractButton
    schedule_startup_button: QAbstractButton
    schedule_on_label: QLabel
    schedule_off_label: QLabel
    schedule_on_time: TimeButton
    schedule_off_time: TimeButton

    ambient_card: QWidget
    ambient_toggle_button: LiquidButton
    ambient_area_selector: CaptureAreaSelector
    ambient_monitor_combo: object
    ambient_preview: object
    ambient_saturation_slider: LiquidSlider
    ambient_saturation_value: ValueChip
    ambient_smoothing_slider: LiquidSlider
    ambient_smoothing_value: ValueChip

    music_card: QWidget
    music_status_label: QLabel
    music_reaction_label: QLabel
    music_toggle_button: LiquidButton
    music_source_combo: StaticPopupComboBox
    music_wave: QWidget
    music_band_captions: dict[str, QLabel]

    def _tr(self, key: str, **kwargs: object) -> str: ...

    def _button(self, text: str, role: str) -> LiquidButton: ...

    def _slider(self, accent: str) -> LiquidSlider: ...

    def _pill(self, text: str) -> ValueChip: ...

    def _slider_row(self, name: str, slider: LiquidSlider, value: ValueChip, key: str | None = None) -> QLayout: ...
