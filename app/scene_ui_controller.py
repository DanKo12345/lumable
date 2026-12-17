"""Desktop scenes card wiring.

Snapshots the current look into a scene, lists saved scenes, and applies or
deletes them. It reuses the API backend, the scene store and the apply service so
the PC, the phone remote and the Local API all drive one shared model. Since 0.3.3
a scene targets all strips, the main strip, or a group, resolved through BLE
addressed routing.
"""

from __future__ import annotations

from typing import Any, cast

from PySide6.QtGui import QColor
from PySide6.QtWidgets import QMenu, QWidget

from app import scene_store
from app.local_api.backend import QtApiBackend
from app.scene_apply import scene_from_status
from app.storage import save_settings
from app.widgets import ProfileConfirmOverlay, SceneTileData
from app.widgets.scene_tile_grid import SCENE_ICONS


class SceneUiController:
    def __init__(self, host: Any) -> None:
        self._host = host
        self._backend: QtApiBackend | None = None
        self._member_chips: list[tuple[str, Any]] = []
        self._active_scene_id = ""
        self._active_addresses: set[str] = set()
        self._group_state: dict[str, Any] | None = None
        # Applying a scene moves the sliders programmatically, and their signals
        # call note_manual_light_change(). The backend delivers those moves
        # synchronously (same-thread invoker), so a flag around the apply call
        # ignores exactly the echoes — and nothing else.
        self._applying_scene = False
        self._delete_overlay: ProfileConfirmOverlay | None = None

    def wire(self) -> None:
        host = self._host
        host.new_scene_button.clicked.connect(self._open_editor)
        host.scenes_save_button.clicked.connect(self._submit_editor)
        host.scenes_name_field.textChanged.connect(self._sync_save_action)
        host.scene_editor.finished.connect(self._editor_closed)
        host.scenes_grid.scene_activated.connect(self._apply_scene)
        host.scenes_grid.brightness_changed.connect(self._change_brightness)
        host.scenes_grid.scene_menu_requested.connect(self._open_scene_menu)
        host.groups_create_button.clicked.connect(self._create_group)
        host.groups_name_field.returnPressed.connect(self._create_group)
        host.groups_delete_button.clicked.connect(self._delete_group)
        self.refresh()

    # ── groups ────────────────────────────────────────────────────────
    def _refresh_group_members(self) -> None:
        """One toggle per connected strip, rebuilt from the live device list."""
        host = self._host
        layout = getattr(host, "groups_members_layout", None)
        if layout is None:
            return
        # The chips were registered in host._buttons by host._button(); they must
        # leave that list before deleteLater(), or the next theme refresh walks
        # into a dead C++ object and crashes.
        buttons_registry = getattr(host, "_buttons", None)
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                if buttons_registry is not None and widget in buttons_registry:
                    buttons_registry.remove(widget)
                widget.deleteLater()
        self._member_chips = []
        try:
            devices = self._get_backend().devices()
        except Exception:
            devices = []
        for device in devices:
            address = str(device.get("address", "")).strip()
            if not address:
                continue
            chip = host._button(str(device.get("name") or address), "ghost")
            chip.setCheckable(True)
            chip.set_icon_kind("bluetooth")
            chip.setToolTip(str(device.get("name") or address))
            index = len(self._member_chips)
            layout.addWidget(chip, index // 2, index % 2)
            self._member_chips.append((address, chip))
        has_strips = bool(self._member_chips)
        host.groups_members_container.setVisible(has_strips)
        host.groups_empty_state.setVisible(not has_strips)
        host.groups_create_button.setEnabled(has_strips)
        host.groups_create_row.setVisible(has_strips)

    def _refresh_groups_combo(self) -> None:
        host = self._host
        combo = host.groups_combo
        previous = combo.currentData()
        combo.blockSignals(True)
        combo.clear()
        groups = scene_store.list_groups(self._settings())
        for group in groups:
            combo.addItem(group["name"], group["group_id"])
        index = combo.findData(previous)
        combo.setCurrentIndex(index if index >= 0 else 0)
        combo.blockSignals(False)
        has_groups = bool(groups)
        combo.setEnabled(has_groups)
        host.groups_delete_button.setEnabled(has_groups)
        host.groups_manage_row.setVisible(has_groups)
        host.groups_saved_empty.setVisible(not has_groups)

    def _create_group(self) -> None:
        host = self._host
        name = host.groups_name_field.text().strip()
        members = [address for address, chip in self._member_chips if chip.isChecked()]
        if not name or not members:
            return
        if scene_store.save_group(self._settings(), name, members) is not None:
            save_settings(host._settings)
            host.groups_name_field.clear()
            host._log(host._tr("groups.created_log", name=name, count=len(members)))
            self.refresh()

    def _delete_group(self) -> None:
        group_id = str(self._host.groups_combo.currentData() or "")
        if group_id and scene_store.delete_group(self._settings(), group_id):
            save_settings(self._host._settings)
            self.refresh()

    def relocalize(self) -> None:
        host = self._host
        host.new_scene_button.setText(host._tr("scenes.create_section"))
        host.groups_toggle.setText(host._tr("groups.title"))
        host.scene_editor.setWindowTitle(host._tr("scenes.create_section"))
        host.scene_cancel.setText(host._tr("dialog.cancel"))
        host.scene_name_label.setText(host._tr("automations.field_name"))
        for i, key in enumerate(SCENE_ICONS):
            button = host.scene_icons.button(i)
            label = host._tr(f"scenes.icon.{key}")
            button.setAccessibleName(label)
            button.setToolTip(label)
        host.scenes_name_field.setPlaceholderText(host._tr("scenes.name_placeholder"))
        host.scenes_name_field.setAccessibleName(host._tr("scenes.name_placeholder"))
        host.scenes_create_heading.setText(host._tr("scenes.create_section"))
        host.scenes_saved_heading.setText(host._tr("scenes.saved_section"))
        host.scenes_empty_label.setText(host._tr("scenes.empty"))
        host.scenes_target_label.setText(host._tr("scenes.target_label"))
        host.scenes_target_combo.setToolTip(host._tr("scenes.hint"))
        host.scenes_target_combo.setAccessibleName(host._tr("scenes.target_label"))
        host.groups_name_field.setPlaceholderText(host._tr("groups.name_placeholder"))
        host.groups_create_button.setText(host._tr("groups.create"))
        host.groups_create_heading.setText(host._tr("groups.create_section"))
        host.groups_saved_heading.setText(host._tr("groups.saved_section"))
        host.groups_delete_button.setAccessibleName(host._tr("groups.delete"))
        host.groups_delete_button.setToolTip(host._tr("groups.delete"))
        host.groups_empty_label.setText(host._tr("groups.no_strips"))
        host.groups_saved_empty.setText(host._tr("groups.empty"))
        host.groups_name_field.setToolTip(host._tr("groups.hint"))
        self._refresh_targets()  # the built-in target names are translated too
        self._refresh_scenes_grid()  # tile target labels are translated too

    # ── helpers ───────────────────────────────────────────────────────
    def _get_backend(self) -> QtApiBackend:
        if self._backend is None:
            self._backend = QtApiBackend(self._host)
        return self._backend

    def _settings(self) -> dict[str, Any]:
        settings = self._host._settings
        return settings if isinstance(settings, dict) else {}

    def _selected_target(self) -> dict[str, Any]:
        """The target a newly saved scene should carry. 'all' keeps the familiar
        behaviour; primary or a group route as addressed BLE writes."""
        data = str(self._host.scenes_target_combo.currentData() or "all")
        if data.startswith("group:"):
            return {"kind": "group", "group_id": data.split(":", 1)[1]}
        if data == "primary":
            return {"kind": "primary"}
        return {"kind": "all"}

    def _refresh_targets(self) -> None:
        host = self._host
        combo = host.scenes_target_combo
        previous = combo.currentData()
        combo.blockSignals(True)
        combo.clear()
        combo.addItem(host._tr("scenes.target_all"), "all")
        combo.addItem(host._tr("scenes.target_primary"), "primary")
        for group in scene_store.list_groups(self._settings()):
            combo.addItem(group["name"], f"group:{group['group_id']}")
        index = combo.findData(previous)
        combo.setCurrentIndex(index if index >= 0 else 0)
        combo.blockSignals(False)

    # ── actions ───────────────────────────────────────────────────────
    def update_readout(self) -> None:
        host = self._host
        level = f"{host.brightness_slider.value()}%" if host.power_button.isChecked() else host._tr("schedule.off")
        color = host._current_color()
        host.editor_swatch.set_color(color)
        host.editor_readout.setText(f"{color.name().upper()}  ·  {level}")
        # A mirror-only scene leaves the main controls (and the editor's
        # snapshot) untouched. Its header must not pair two different strips.
        if self._group_state is not None:
            if self._group_state["rgb"]:
                color = QColor(*self._group_state["rgb"])
            level = self._scene_level(self._group_state)
        host.scene_swatch.set_color(color)
        host.scene_readout.setText(f"{color.name().upper()}  ·  {level}" if level else color.name().upper())

    def _open_editor(self) -> None:
        host = self._host
        self._refresh_targets()
        self._sync_save_action()
        self.update_readout()
        active = scene_store.get_scene(self._settings(), self._active_scene_id) or {}
        icon = active.get("icon")
        host.scene_icons.button(SCENE_ICONS.index(icon) if icon in SCENE_ICONS else 3).setChecked(True)
        host.scene_editor.adjustSize()
        host.scene_editor.open()
        host.scenes_name_field.setFocus()

    def _editor_closed(self) -> None:
        host = self._host
        host.scenes_target_combo.hidePopup()
        host.scenes_name_field.clear()
        host.new_scene_button.setFocus()

    def _submit_editor(self) -> None:
        choice = self._host.scene_icons.checkedId()
        self._save_current(SCENE_ICONS[choice] if choice >= 0 else "")

    def _sync_save_action(self) -> None:
        host = self._host
        name = host.scenes_name_field.text().strip().casefold()
        tiles = host.scenes_grid.tiles()
        replace = any(tile.data.name.casefold() == name for tile in tiles)
        full = not replace and len(tiles) >= scene_store.MAX_SCENES
        key = "scenes.replace" if replace else "scenes.full" if full else "scenes.save"
        host.scenes_save_button.setText(host._tr(key))
        host.scenes_save_button.setEnabled(bool(name) and not full)

    def _save_current(self, icon: str = "") -> None:
        host = self._host
        name = host.scenes_name_field.text().strip()
        if not name:
            return
        scene = scene_from_status(self._get_backend().status(), name, target=self._selected_target(), icon=icon)
        saved = scene_store.save_scene(self._settings(), scene)
        if saved is not None:
            save_settings(host._settings)
            if saved["scene_id"] == self._active_scene_id:
                self._set_active_scene("")
            if hasattr(host, "scene_editor"):
                host.scene_editor.accept()
            host.scenes_name_field.clear()
            host._log(host._tr("scenes.saved_log", name=name))
            self.refresh()

    def apply_scene(self, scene_id: str) -> None:
        """Apply a saved scene from outside the card — the tray uses this.

        A narrow door onto the same path the tiles take, so targeting, the
        report and the recent list cannot start differing between the two.
        """
        self._apply_scene(scene_id)

    def _apply_scene(self, scene_id: str) -> None:
        scene_id = str(scene_id or "")
        if not scene_id:
            return
        scene = scene_store.get_scene(self._settings(), scene_id)
        if scene is None:
            return
        # Go through the backend so the desktop uses the same targeting/report
        # path as the phone remote and the Local API.
        self._applying_scene = True
        try:
            report = self._get_backend().apply_scene(scene_id) or {}
        finally:
            self._applying_scene = False
        host = self._host
        name = scene.get("name", "")
        reached = report.get("targets") or []
        if reached:
            self._set_active_scene(scene_id)
            # Recorded only when the scene actually reached a strip: a menu of
            # "recent" scenes that lists ones which failed would be a list of
            # disappointments.
            scene_store.note_scene_applied(self._settings(), scene_id)
            save_settings(self._settings())
            host._log(host._tr("scenes.applied_to_log", name=name, targets=", ".join(reached)))
            return
        # The scene points at a group whose strips are gone or offline — say so
        # instead of claiming success, and hint at how to fix it.
        if str((scene.get("target") or {}).get("kind", "all")) != "all":
            host._show_error(host._tr("scenes.target_gone", name=name))
        else:
            self._set_active_scene(scene_id)
            host._log(host._tr("scenes.applied_log", name=name))

    def _set_active_scene(self, scene_id: str) -> None:
        self._active_scene_id = scene_id
        scene = scene_store.get_scene(self._settings(), scene_id) if scene_id else None
        self._active_addresses = self._connected_targets(scene) if scene else set()
        self._group_state = None
        if scene and self._active_addresses and self._host._ble.primary_address() not in self._active_addresses:
            self._group_state = scene["state"]
        grid = getattr(self._host, "scenes_grid", None)
        if grid is not None:
            grid.set_active(scene_id or None)
        if hasattr(self._host, "scene_current"):
            label = self._host.scene_current
            label.setText(scene["name"] if scene else "")
            label.setMaximumWidth(label.sizeHint().width())
            label.setVisible(bool(scene))
            self.update_readout()

    def _connected_targets(self, scene: dict) -> set[str]:
        host = self._host
        if not getattr(host, "_is_connected", False):
            return set()
        primary = host._ble.primary_address()
        if not primary:
            return set()
        connected = [primary, *host._ble.mirror_addresses()]
        targets = scene_store.resolve_target(
            self._settings(), scene["target"], primary=primary, all_addresses=connected,
        )
        return set(targets).intersection(connected)

    def _change_brightness(self, scene_id: str, value: int) -> None:
        host = self._host
        scene = scene_store.get_scene(self._settings(), scene_id)
        if not scene or scene["state"]["power"] is False or scene["state"]["brightness"] is None:
            return
        # Editing a preset is not activation. Never call apply_scene here: that
        # would replay power, colour, effects and possibly start a PC stream.
        targets = set()
        if scene_id == self._active_scene_id:
            targets = self._active_addresses.intersection(self._connected_targets(scene))
        primary = bool(targets) and host._ble.primary_address() in targets
        requested = value
        if primary:
            value = max(requested, host.brightness_slider.minimum())
        scene["state"]["brightness"] = value
        settings = self._settings().copy()
        if scene_store.save_scene(settings, scene) is None:
            self._refresh_scenes_grid()
            return
        try:
            save_settings(settings)
        except OSError:
            self._refresh_scenes_grid()
            host._show_error(host._tr("scenes.write_failed"))
            return
        self._settings()[scene_store.SCENES_KEY] = settings[scene_store.SCENES_KEY]
        if scene_id == self._active_scene_id and self._group_state is not None:
            self._group_state = scene["state"]
            self.update_readout()
        if requested != value:
            self._refresh_scenes_grid()
        if targets:
            state = scene["state"]
            rgb = state["rgb"] if not (state["effect"] or state["pc_mode"]) else None
            host._ble.set_brightness_for_addresses(
                value, sorted(targets), fallback_rgb=tuple(rgb) if rgb else None,
            )
        if primary:
            self._applying_scene = True
            try:
                with host._suppress_signals():
                    host.brightness_slider.setValue(value)
            finally:
                self._applying_scene = False

    def note_manual_light_change(self) -> None:
        """Clear the applied-scene highlight once the user changes the light by
        hand — the strip no longer shows that scene. Programmatic echoes from an
        in-flight apply are ignored via the _applying_scene flag."""
        if not self._active_scene_id or self._applying_scene:
            return
        self._set_active_scene("")

    def _open_scene_menu(self, scene_id: str, global_pos: Any) -> None:
        host = self._host
        if not isinstance(host, QWidget):  # headless (tests) — no popup to show
            return
        menu = QMenu(cast(QWidget, host))
        delete_action = menu.addAction(host._tr("scenes.delete"))
        chosen = menu.exec(global_pos)
        if chosen is delete_action:
            self._confirm_delete_scene(scene_id)

    def _confirm_delete_scene(self, scene_id: str) -> None:
        host = self._host
        scene = scene_store.get_scene(self._settings(), scene_id)
        if scene is None:
            return
        if self._delete_overlay is not None:
            return
        if not isinstance(host, QWidget):  # headless (tests): no dialog to show
            self._delete_scene(scene_id)
            return
        overlay = ProfileConfirmOverlay(
            {
                "title": host._tr("scenes.delete_confirm_title"),
                "message": host._tr("scenes.delete_confirm_text", name=scene.get("name", "")),
                "cancel": host._tr("dialog.cancel"),
                "confirm": host._tr("scenes.delete"),
            },
            cast(QWidget, host),
            confirm_role="danger",
        )
        self._delete_overlay = overlay
        overlay.confirmed.connect(lambda scene_id=scene_id: self._delete_scene(scene_id))
        overlay.closed.connect(lambda: setattr(self, "_delete_overlay", None))
        overlay.open()

    def _delete_scene(self, scene_id: str) -> None:
        if scene_id and scene_store.delete_scene(self._settings(), scene_id):
            save_settings(self._host._settings)
            if self._active_scene_id == scene_id:
                self._set_active_scene("")
            self.refresh()

    def _target_label(self, scene: dict[str, Any], group_names: dict[str, str]) -> str:
        host = self._host
        target = scene.get("target") or {}
        kind = str(target.get("kind", "all"))
        if kind == "primary":
            return host._tr("scenes.target_primary")
        if kind == "group":
            group_id = str(target.get("group_id", ""))
            return group_names.get(group_id) or host._tr("scenes.target_missing")
        return host._tr("scenes.target_all")

    def _scene_level(self, state: dict[str, Any]) -> str:
        if state.get("power") is False:
            return self._host._tr("schedule.off")
        level = state.get("brightness")
        return f"{level}%" if level is not None else ""

    def _refresh_scenes_grid(self) -> None:
        host = self._host
        grid = getattr(host, "scenes_grid", None)
        if grid is None:
            return
        scenes = scene_store.list_scenes(self._settings())
        group_names = {group["group_id"]: group["name"] for group in scene_store.list_groups(self._settings())}
        entries = [
            SceneTileData(
                scene_id=scene["scene_id"],
                name=scene.get("name", ""),
                color=str(scene.get("color", "")),
                target_label=self._target_label(scene, group_names),
                level=self._scene_level(scene["state"]),
                icon=scene["icon"] or ("power" if scene["state"]["power"] is False else "lightbulb"),
                brightness=scene["state"]["brightness"] if scene["state"]["power"] is not False else None,
            )
            for scene in scenes
        ]
        if self._active_scene_id and all(entry.scene_id != self._active_scene_id for entry in entries):
            self._set_active_scene("")
        grid.set_scenes(entries, active_id=self._active_scene_id)
        if hasattr(host, "scenes_save_button"):
            self._sync_save_action()
        has_scenes = bool(entries)
        grid.setVisible(has_scenes)
        host.scenes_empty_state.setVisible(not has_scenes)

    def refresh(self) -> None:
        self._refresh_group_members()
        self._refresh_groups_combo()
        self._refresh_targets()
        self._refresh_scenes_grid()
