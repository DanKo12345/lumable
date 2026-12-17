#!/usr/bin/env python3
"""Render one section of the app to a PNG, for visual review of a change.

Run from the project root:

    python tools/shoot_screen.py automations --size 1280x860 --theme dark

Two things it is careful about, because both have bitten this repo before:

* **It never touches the real LumaBLE data.** The storage paths are pointed at a
  throwaway directory before anything is imported that might read them, so a run
  cannot leave demo rules in the user's settings.
* **It uses the real platform plugin, not ``offscreen``.** Offscreen renders every
  glyph as a box on Windows, which makes a screenshot useless for exactly the thing
  a screenshot is for. The window is opened fully transparent instead, so nothing
  flashes on screen while it is grabbed.

``--demo automations`` fills the automations screen with a rule of every kind, a
pause the machine has not been told about, and the 0.3.5 bridge card — the state a
screenshot has to show to be worth reviewing, and one nobody's real settings are in.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DEMO_RULES = [
    {
        "id": "evening",
        "name": "Evening",
        "trigger": {"kind": "time", "time_at": "21:00", "days": [0, 1, 2, 3, 4, 5, 6]},
        "action": {"type": "set_power", "power": True, "target": "primary"},
        "execution": "background",
    },
    {
        "id": "weekend-night",
        "name": "",
        "trigger": {"kind": "time", "time_at": "23:30", "days": [4, 5]},
        "action": {"type": "set_power", "power": False, "target": "primary"},
        "execution": "background",
    },
    {
        "id": "coding",
        "name": "Coding",
        "trigger": {"kind": "app_foreground", "app": "code.exe"},
        "action": {"type": "apply_scene", "scene_id": "scene-desk"},
    },
    {
        "id": "away",
        "name": "",
        "trigger": {"kind": "no_input", "minutes": 20},
        "action": {"type": "set_power", "power": False, "target": "primary"},
        "enabled": False,
    },
    {
        "id": "fallback",
        "name": "Movie night",
        "trigger": {"kind": "always"},
        "action": {"type": "apply_scene", "scene_id": "scene-gone"},
    },
]

DEMO_SCENES = [
    {"scene_id": "scene-desk", "name": "Warm desk", "state": {"rgb": [255, 170, 90], "brightness": 60}}
]


def _isolated_data_dir(theme: str, language: str) -> Path:
    """Point storage at a throwaway directory holding just enough settings."""
    data_dir = Path(tempfile.mkdtemp(prefix="lumable-shot-"))
    os.environ.update(LUMABLE_DATA_DIR=str(data_dir), LUMABLE_NO_STARTUP_SERVICES="1", LUMABLE_DISABLE_SCHTASKS="1")
    from app import storage

    storage.DATA_DIR = data_dir
    storage.SETTINGS_PATH = data_dir / "settings.json"
    storage.PROFILES_PATH = data_dir / "profiles.json"
    storage._migration_done = True
    storage._legacy_migration_pairs = lambda: []
    storage.SETTINGS_PATH.write_text(
        json.dumps(
            {
                "theme_mode": theme,
                "language": language,
                "onboarding_seen": True,
            }
        ),
        encoding="utf-8",
    )
    return data_dir


def _demo_journal_entries():
    """A handful of entries covering all four outcomes, newest first."""
    from datetime import datetime, timedelta

    from app.automation.journal import (
        KIND_CANCELLED,
        KIND_ERROR,
        KIND_SKIPPED,
        KIND_SUCCESS,
        JournalEntry,
    )

    now = datetime.now().replace(second=0, microsecond=0)
    rows = [
        (KIND_SUCCESS, "coding", "scene_applied", "", 1, now - timedelta(minutes=4)),
        (KIND_SKIPPED, "evening", "", "disconnected", 6, now - timedelta(minutes=38)),
        (KIND_ERROR, "weekend-night", "execution_timeout", "", 1, now - timedelta(hours=3)),
        (KIND_CANCELLED, "fallback", "execution_cancelled", "", 1, now - timedelta(hours=9)),
        (KIND_SUCCESS, "gone-rule", "power_set", "", 1, now - timedelta(days=1, hours=2)),
    ]
    return [
        JournalEntry(
            id=index,
            kind=kind,
            rule_id=rule_id,
            message_code=code,
            reason=reason,
            count=count,
            first_seen=seen,
            last_seen=seen,
            uid=f"demo-{index}",
        )
        for index, (kind, rule_id, code, reason, count, seen) in enumerate(rows)
    ]


def _apply_automations_demo(window) -> None:
    from app.automation.windows_tasks import TaskSyncResult
    from app.automation_ui_controller import PAUSE_PENDING

    window._settings["automations"] = {
        "enabled": True,
        "rules": DEMO_RULES,
        "legacy_bridge": True,
    }
    window._settings["scenes"] = DEMO_SCENES
    controller = window._automations
    # The screen reads these; the engine behind them is not running in a screenshot.
    controller.is_running = lambda: True
    controller.pause_status = lambda: PAUSE_PENDING
    controller.paused_until = lambda: None
    controller._last_task_result = TaskSyncResult(unchanged=("evening", "weekend-night"))
    entries = _demo_journal_entries()
    controller.journal = lambda limit=100: entries[:limit]
    window._automation_ui.sync_controls()


def _apply_journal_demo(window) -> None:
    """Show the history tab with sample outcomes."""
    from PySide6.QtWidgets import QApplication

    _apply_automations_demo(window)
    window._automation_ui.show_tab("journal")
    # The page has just been filled in; without letting the layout settle first, the
    # scroll would be computed against geometry that is still all zeroes.
    app = QApplication.instance()
    for _ in range(8):
        app.processEvents()
    # Not the scrollbar's maximum: the canvas keeps a stretch below the cards, so
    # the bottom of the range is empty space past the last one.
    window.body_scroll.ensureWidgetVisible(window.automations_journal_card, 0, 24)


def _apply_rule_new_demo(window) -> None:
    """The editor as it opens for a rule that does not exist yet."""
    _apply_automations_demo(window)
    window.automations_add_button.click()


def _apply_rule_edit_demo(window) -> None:
    """The editor on an existing rule: named, with a scene, and deletable."""
    from PySide6.QtTest import QTest

    _apply_automations_demo(window)
    window._automation_ui._edit_rule("coding")
    editor = window._automation_ui._editor
    if editor is not None:
        editor.advanced_button.setChecked(True)
        editor._toggle_advanced()
        QTest.qWait(240)


def _apply_license_demo(window) -> None:
    """Open the Free purchase view without touching a real licence."""
    window._show_license_overlay()


def _apply_license_key_demo(window) -> None:
    """Open the purchase view with the existing-key form revealed."""
    window._show_license_overlay()
    overlay = window._overlay_controller._license_overlay
    if overlay is not None:
        overlay._reveal_key()


def _apply_license_transfer_demo(window) -> None:
    """Open the transfer dialog with a deliberately fake licence key."""
    from app.widgets.license_transfer_overlay import LicenseTransferDialog

    dialog = LicenseTransferDialog(
        "DEMO-KEY-THAT-IS-NOT-A-LICENCE-0042",
        lambda: ("not_freed", ""),
        window._tr,
        parent=window,
    )
    window._screenshot_dialog = dialog
    dialog.open()


def _apply_about_demo(window) -> None:
    """Open the ordinary About view."""
    window._show_about_overlay()


def _apply_update_demo(window) -> None:
    """Show a representative update without checking the network."""
    from types import SimpleNamespace

    window._show_update_overlay(
        SimpleNamespace(
            current_version="0.4.2",
            latest_version="0.4.3",
            title="LumaBLE 0.4.3",
            notes="A more polished light theme, clearer licence states, and smaller fixes.",
        )
    )


def _apply_logs_demo(window) -> None:
    """Open the log viewer with the window's isolated startup entries."""
    window._show_logs_overlay()


def _apply_onboarding_demo(window) -> None:
    """Open the first-run guide over a fully built main window."""
    window.show_onboarding()


def _apply_confirm_demo(window) -> None:
    """Open the compact destructive confirmation used by scene deletion."""
    from app.widgets.profile_action_overlay import ProfileConfirmOverlay

    overlay = ProfileConfirmOverlay(
        {
            "title": "Удалить сцену",
            "message": "Сцена «hhh» будет удалена.",
            "cancel": "Отмена",
            "confirm": "Удалить",
        },
        window,
        confirm_role="danger",
    )
    window._screenshot_overlay = overlay
    overlay.open()


def _show_showcase_connection(window) -> None:
    """Present a connected controller without making a real BLE connection."""
    address = "AA:BB:CC:DD:EE:FF"
    window._devices = [{"name": "ELK-BLEDOM", "address": address, "rssi": "-48"}]
    window._settings["last_device_name"] = "ELK-BLEDOM"
    window._ble_events.on_connected_changed(True, address)
    window.power_button.setChecked(True)
    window._sync_power_button()


def _apply_readme_color_demo(window) -> None:
    """The main colour surface in a credible, connected showcase state."""
    _show_showcase_connection(window)
    window._settings["color_history"] = [
        {"r": red, "g": green, "b": blue}
        for red, green, blue in (
            (255, 92, 116),
            (255, 168, 88),
            (255, 216, 102),
            (92, 214, 174),
            (84, 174, 255),
            (116, 102, 255),
            (196, 92, 255),
            (255, 102, 196),
            (255, 238, 214),
            (116, 138, 168),
            (54, 72, 102),
            (28, 32, 42),
        )
    ]
    window._refresh_color_history()


def _apply_readme_automations_demo(window) -> None:
    """A calm automations overview for the public README."""
    from app.automation_ui_controller import PAUSE_OFF

    _apply_automations_demo(window)
    window._settings["automations"]["legacy_bridge"] = False
    window._settings["scenes"] = [
        *DEMO_SCENES,
        {"scene_id": "scene-gone", "name": "Cinema", "state": {"rgb": [140, 108, 255], "brightness": 36}},
    ]
    window._automations.pause_status = lambda: PAUSE_OFF
    window._automation_ui.sync_controls()
    _show_showcase_connection(window)


def _apply_readme_ambient_demo(window) -> None:
    """The combined screen-and-music controls in a connected showcase state."""
    from PySide6.QtTest import QTest

    _show_showcase_connection(window)
    window._fusion_ui.set_mode("screen_music")
    window._ambient_ui.sync_mode_segment()
    window.fusion_tune_button.setChecked(True)
    QTest.qWait(240)


def _apply_preview_demo(window) -> None:
    """Screen Sync running with no strip attached: the 0.4.1 preview state.

    Deliberately *not* a connected showcase. The whole point of the picture is
    the case where there is no hardware — the button offering a preview, the
    line saying so, and the two capsules showing the screen beside the colour a
    strip would have been given.
    """
    from PySide6.QtTest import QTest

    window._is_connected = False
    window.power_button.setChecked(False)
    window._sync_power_button()
    window._fusion_ui.set_mode("screen_music", persist=False)
    window._ambient_ui.sync_mode_segment()
    window.ambient_toggle_button.setChecked(True)
    window.ambient_toggle_button.setText(window._tr("ambient.toggle_on"))
    window.ambient_status_label.setText(window._tr("fusion.preview.no_strip"))
    window.ambient_preview_label.setText(window._tr("ambient.preview_hint_preview"))
    # A warm screen colour and the same colour as a beat would leave it: dimmed
    # by the music factor and lifted by a strike, which is the difference the
    # right-hand capsule exists to show.
    window.ambient_preview.set_source((214, 138, 74))
    window.ambient_preview.set_final((196, 126, 68))
    window.fusion_tune_button.setChecked(True)
    QTest.qWait(240)


def _apply_music_demo(window) -> None:
    """Show the music card in its active visual state without opening audio."""
    _show_showcase_connection(window)
    window.music_toggle_button.setChecked(True)
    window.music_toggle_button.setText(window._tr("music.toggle_on"))
    window.music_status_label.setText(window._tr("music.listening"))
    window._music_ui._feeding_a_light = lambda: True
    window._music_ui._apply_enabled_state()
    window._music_ui._show_preview()
    preview_anim = getattr(window._music_ui, "_preview_anim", None)
    if preview_anim is not None:
        preview_anim.setCurrentTime(preview_anim.totalDuration())
    window.music_preview.set_color(225, 84, 142)
    window.music_wave.set_signal((0.72, 0.49, 0.24), beat=True)
    for band, level in (("bass", 0.72), ("mid", 0.49), ("treble", 0.24)):
        window.music_band_meters[band].set_state(True, level)


def _apply_groups_demo(window) -> None:
    """Connected strips plus one saved group for reviewing both card sections."""
    from PySide6.QtWidgets import QApplication

    _show_showcase_connection(window)
    window._settings["device_groups"] = [
        {
            "group_id": "group-desk",
            "name": "Desk lights",
            "members": ["AA:BB:CC:DD:EE:FF", "11:22:33:44:55:66"],
        }
    ]
    window._scene_ui.refresh()
    app = QApplication.instance()
    for _ in range(6):
        app.processEvents()
    window.body_scroll.ensureWidgetVisible(window.groups_card, 0, 20)


def _apply_bottom_demo(window) -> None:
    """Scroll any long section to its last cards after layout has settled."""
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    for _ in range(8):
        app.processEvents()
    page = window._section_stack.currentWidget()
    layout = page.layout() if page is not None else None
    if layout is None:
        return
    for index in range(layout.count() - 1, -1, -1):
        widget = layout.itemAt(index).widget()
        if widget is not None:
            window.body_scroll.ensureWidgetVisible(widget, 0, 24)
            break


DEMOS = {
    "automations": _apply_automations_demo,
    "journal": _apply_journal_demo,
    "license": _apply_license_demo,
    "license-key": _apply_license_key_demo,
    "license-transfer": _apply_license_transfer_demo,
    "about": _apply_about_demo,
    "update": _apply_update_demo,
    "logs": _apply_logs_demo,
    "onboarding": _apply_onboarding_demo,
    "confirm": _apply_confirm_demo,
    "rule-new": _apply_rule_new_demo,
    "rule-edit": _apply_rule_edit_demo,
    "readme-color": _apply_readme_color_demo,
    "readme-automations": _apply_readme_automations_demo,
    "readme-ambient": _apply_readme_ambient_demo,
    "preview": _apply_preview_demo,
    "music": _apply_music_demo,
    "groups": _apply_groups_demo,
    "bottom": _apply_bottom_demo,
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("section", help="nav section key, e.g. color / scenes / automations")
    parser.add_argument("--size", default="1280x860", help="WIDTHxHEIGHT, default 1280x860")
    parser.add_argument("--theme", default="dark", choices=("dark", "light"))
    parser.add_argument("--language", default="en")
    parser.add_argument("--demo", default="", help="fill a section with review content")
    parser.add_argument("--out", default="", help="output PNG (default docs/screenshots/…)")
    args = parser.parse_args(argv)

    width, _, height = args.size.partition("x")
    _isolated_data_dir(args.theme, args.language)

    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    from app.main_layout import select_section
    from app.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    try:
        # Transparent before it is ever mapped: a grab renders the widget tree
        # directly, so nothing is lost by never letting the window be seen.
        window.setWindowOpacity(0.0)
        window.resize(int(width), int(height))
        window.show()
        select_section(window, args.section)
        demo = DEMOS.get(args.demo)
        if demo is not None:
            demo(window)
        for _ in range(8):
            app.processEvents()
        # Public snapshots should show the settled interface, not a frame from a
        # value or geometry transition that happened while the demo was applied.
        QTest.qWait(300)
        app.processEvents()

        # Named after the demo when there is one, so an overlay's snapshot does not
        # overwrite the screen's underneath it.
        stem = args.demo or args.section
        out = Path(args.out) if args.out else ROOT / "docs" / "screenshots" / (
            f"{stem}-{args.theme}-{width}x{height}.png"
        )
        out.parent.mkdir(parents=True, exist_ok=True)
        if args.demo == "preview":
            window.body_scroll.verticalScrollBar().setValue(0)
        target = getattr(window, "_screenshot_dialog", window)
        if not target.grab().save(str(out)):
            raise OSError(f"Could not save screenshot: {out}")
        print(out)
    finally:
        window._ble.shutdown()
        window.close()
        for _ in range(8):
            app.processEvents()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
