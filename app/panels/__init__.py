from .ambient_panel import build_ambient_section
from .app_triggers_panel import build_app_triggers_section
from .automations_panel import (
    build_automation_bridge_section,
    build_automation_journal_section,
    build_automation_rules_section,
    build_automations_section,
)
from .color_panel import build_color_section
from .configs_panel import build_configs_section
from .device_panel import build_device_section
from .diagnostics_panel import build_diagnostics_section
from .diy_panel import build_diy_section
from .effects_panel import build_effects_section
from .groups_panel import build_groups_section
from .hotkeys_panel import build_hotkeys_section
from .local_api_panel import build_local_api_section
from .mqtt_panel import build_mqtt_section
from .music_panel import build_music_section
from .scenes_panel import build_scenes_section
from .schedule_panel import build_schedule_section
from .software_effects_panel import build_software_effects_section
from .timers_panel import build_timers_section

__all__ = [
    "build_ambient_section",
    "build_app_triggers_section",
    "build_automation_bridge_section",
    "build_automation_journal_section",
    "build_automation_rules_section",
    "build_automations_section",
    "build_color_section",
    "build_configs_section",
    "build_device_section",
    "build_diagnostics_section",
    "build_diy_section",
    "build_effects_section",
    "build_groups_section",
    "build_hotkeys_section",
    "build_local_api_section",
    "build_mqtt_section",
    "build_music_section",
    "build_scenes_section",
    "build_schedule_section",
    "build_software_effects_section",
    "build_timers_section",
]
