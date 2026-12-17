from __future__ import annotations

from typing import Any

from PySide6.QtCore import QEasingCurve, QParallelAnimationGroup, QPropertyAnimation, QSignalBlocker, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QGraphicsOpacityEffect

from app.ambient_controller import AmbientController
from app.feature_gate import can_use
from app.screen_profiles import normalize_profile_id
from app.storage import validate_zone_colors
from app.widgets.ambient_preview import Zones
from app.widgets.animation_helpers import play_or_complete

_DEFAULTS = {"region": "full", "saturation": 55, "smoothing": 65, "monitor": 0, "profile": "desktop"}


class AmbientUiController:
    """Wires the ambient screen-sync card to the capture/stream backend.

    Pro-gated. While ambient is running it owns the strip colour, so the manual
    colour and effect controls are disabled to avoid two writers fighting.
    """

    def __init__(self, host: Any) -> None:
        self._host = host
        self._ambient = AmbientController(host)
        self._layout = "single"
        self._swap_sides = False
        self._zones_active = False
        self._zone_source = "screen"
        self._zone_colors: Zones | None = None
        self._resume_screen_target: str | None = None
        self._manual_pending = False

    def wire(self) -> None:
        host = self._host
        self._setup_tune_reveal()
        self._setup_tune_button_reveal()
        host.ambient_toggle_button.clicked.connect(self._toggle)
        host.ambient_profile_segment.selected.connect(lambda _key: self._on_options_changed())
        host.ambient_layout_choice.currentIndexChanged.connect(
            lambda: self._set_layout(host.ambient_layout_choice.currentData())
        )
        host.ambient_zone_source_choice.currentIndexChanged.connect(
            lambda: self._set_zone_source(host.ambient_zone_source_choice.currentData())
        )
        for index, button in enumerate(host.ambient_zone_color_buttons):
            button.clicked.connect(lambda _checked=False, index=index: self._pick_zone_color(index))
        host.ambient_zone_swap_button.clicked.connect(self._swap_zones)
        host.ambient_zone_test_button.clicked.connect(host._fusion_ui.test_zones)
        host._ble.mirrors_changed.connect(lambda _addresses: self.refresh_status())
        host.fusion_mode_segment.selected.connect(self._on_mode_changed)
        host.fusion_tune_button.toggled.connect(self._on_tune_toggled)
        host.ambient_area_selector.selected.connect(lambda _region: self._on_options_changed())
        host.ambient_saturation_slider.valueChanged.connect(self._on_options_changed)
        host.ambient_smoothing_slider.valueChanged.connect(self._on_options_changed)
        if host.ambient_monitor_combo is not None:
            host.ambient_monitor_combo.currentIndexChanged.connect(self._on_options_changed)
        # The preview shows raw → final; only the final colour drives BLE (wired
        # to the engine inside the controller).
        self._ambient.screen_sampled.connect(self._update_preview, Qt.QueuedConnection)
        self._ambient.failed.connect(self._on_failed)
        # A reconnect is only Screen Sync's business while Screen Sync is the
        # one driving the strip; the signal itself belongs to the whole app.
        host._ble.reconnect_succeeded.connect(self._on_reconnected)
        self.sync_controls()
        self._size_zone_actions()
        self.refresh_lock()

    def _on_reconnected(self, _address: str) -> None:
        # The session token is what actually keeps another mode's reconnect out
        # of the Screen Sync report; this check only says so at the layer where
        # the signal arrives. Removing it changes no observable behaviour.
        if self._ambient.is_running():
            self._ambient.note_reconnect()

    def refresh_lock(self) -> None:
        """Show the Pro badge and disable the controls until screen sync is unlocked.

        The toggle stays enabled so a click still opens the Pro upsell.
        """
        host = self._host
        unlocked = can_use("ambient_sync")
        lock_label = getattr(host, "ambient_lock_label", None)
        if lock_label is not None:
            lock_label.setVisible(not unlocked)
        for widget in (
            host.ambient_profile_segment,
            host.ambient_area_selector,
            host.ambient_saturation_slider,
            host.ambient_smoothing_slider,
            host.ambient_preview,
            host.ambient_monitor_combo,
        ):
            if widget is not None:
                widget.setEnabled(unlocked)

    def sync_controls(self) -> None:
        host = self._host
        saved = host._settings.get("ambient", {}) if isinstance(host._settings, dict) else {}
        region = str(saved.get("region", _DEFAULTS["region"]))
        saturation = int(saved.get("saturation", _DEFAULTS["saturation"]))
        smoothing = int(saved.get("smoothing", _DEFAULTS["smoothing"]))
        profile = normalize_profile_id(saved.get("profile", _DEFAULTS["profile"]))

        host.ambient_saturation_slider.jump_to(saturation)
        host.ambient_smoothing_slider.jump_to(smoothing)
        host.ambient_profile_segment.set_current(profile, animate=False)

        host.ambient_area_selector.blockSignals(True)
        host.ambient_area_selector.set_current_region(region, animate=False)
        host.ambient_area_selector.blockSignals(False)

        if host.ambient_monitor_combo is not None:
            monitor = int(saved.get("monitor", _DEFAULTS["monitor"]))
            monitor_index = host.ambient_monitor_combo.findData(monitor)
            host.ambient_monitor_combo.blockSignals(True)
            host.ambient_monitor_combo.setCurrentIndex(monitor_index if monitor_index >= 0 else 0)
            host.ambient_monitor_combo.blockSignals(False)
        self._refresh_value_labels()
        self._layout = "zones" if saved.get("layout") == "zones" else "single"
        self._swap_sides = bool(saved.get("swap_sides", False))
        self._zone_colors = validate_zone_colors(saved.get("zone_colors"))
        self._refresh_layout()

    def is_running(self) -> bool:
        """Whether the screen is driving the strip — in either mode.

        The capture on its own is not the answer: in the combined mode the
        coordinator is what owns the output, and the card's button has to
        describe that rather than the thread underneath it.
        """
        return self._host._fusion_ui.is_running()

    # ── the mode chooser ──────────────────────────────────────────────
    def sync_mode_segment(self) -> None:
        host = self._host
        segment = getattr(host, "fusion_mode_segment", None)
        if segment is None:
            return
        segment.blockSignals(True)
        segment.set_current(host._fusion_ui.mode(), animate=False)
        segment.blockSignals(False)
        self.refresh_status()
        self._refresh_tune_visibility(animate=False)

    def _on_mode_changed(self, key: str) -> None:
        self._host._fusion_ui.set_mode(key)
        self.refresh_status()
        self._refresh_tune_visibility(animate=True)
        self._host._music_ui.refresh_shared_state()

    def _on_tune_toggled(self, opened: bool) -> None:
        button = getattr(self._host, "fusion_tune_button", None)
        if button is not None:
            button.set_role("accent_soft" if opened else "ghost")
        self._animate_tune(opening=bool(opened))

    def _setup_tune_reveal(self) -> None:
        row = getattr(self._host, "fusion_tune_row", None)
        if row is None:
            return
        row.setMaximumHeight(0)
        self._tune_anim = QPropertyAnimation(row, b"maximumHeight", self._host)
        self._tune_anim.setDuration(210)
        self._tune_anim.setEasingCurve(QEasingCurve.OutCubic)
        self._tune_hiding = False
        self._tune_anim.finished.connect(self._finish_tune_animation)

    def _setup_tune_button_reveal(self) -> None:
        button = getattr(self._host, "fusion_tune_button", None)
        slot = getattr(self._host, "fusion_tune_slot", None)
        if button is None or slot is None:
            return
        self._tune_button_width_px = slot.maximumWidth()
        effect = QGraphicsOpacityEffect(button)
        effect.setOpacity(0.0)
        button.setGraphicsEffect(effect)
        slot.setMaximumWidth(0)

        width = QPropertyAnimation(slot, b"maximumWidth", self._host)
        opacity = QPropertyAnimation(effect, b"opacity", self._host)
        for animation in (width, opacity):
            animation.setDuration(230)
            animation.setEasingCurve(QEasingCurve.OutCubic)
        group = QParallelAnimationGroup(self._host)
        group.addAnimation(width)
        group.addAnimation(opacity)
        group.finished.connect(self._finish_tune_button_animation)
        self._tune_button_effect = effect
        self._tune_button_width_anim = width
        self._tune_button_opacity_anim = opacity
        self._tune_button_anim = group
        self._tune_button_hiding = False

    def _set_tune_button_visible_instant(self, visible: bool) -> None:
        button = getattr(self._host, "fusion_tune_button", None)
        slot = getattr(self._host, "fusion_tune_slot", None)
        animation = getattr(self, "_tune_button_anim", None)
        effect = getattr(self, "_tune_button_effect", None)
        if button is None or slot is None or animation is None or effect is None:
            if button is not None:
                button.setVisible(visible)
            return
        animation.stop()
        slot.setMaximumWidth(self._tune_button_width_px if visible else 0)
        effect.setOpacity(1.0 if visible else 0.0)
        button.setVisible(visible)
        self._tune_button_hiding = False

    def _animate_tune_button(self, *, showing: bool) -> None:
        button = getattr(self._host, "fusion_tune_button", None)
        slot = getattr(self._host, "fusion_tune_slot", None)
        group = getattr(self, "_tune_button_anim", None)
        width = getattr(self, "_tune_button_width_anim", None)
        opacity = getattr(self, "_tune_button_opacity_anim", None)
        effect = getattr(self, "_tune_button_effect", None)
        if any(item is None for item in (button, slot, group, width, opacity, effect)):
            self._set_tune_button_visible_instant(showing)
            return

        group.stop()
        self._tune_button_hiding = not showing
        if showing:
            button.setVisible(True)
        width.setStartValue(slot.maximumWidth())
        width.setEndValue(self._tune_button_width_px if showing else 0)
        opacity.setStartValue(effect.opacity())
        opacity.setEndValue(1.0 if showing else 0.0)
        play_or_complete(group)

    def _finish_tune_button_animation(self) -> None:
        button = getattr(self._host, "fusion_tune_button", None)
        slot = getattr(self._host, "fusion_tune_slot", None)
        if button is None or slot is None:
            return
        if self._tune_button_hiding:
            slot.setMaximumWidth(0)
            button.setVisible(False)
            self._tune_button_hiding = False
            return
        slot.setMaximumWidth(self._tune_button_width_px)

    def _set_tune_open_instant(self, opened: bool) -> None:
        row = getattr(self._host, "fusion_tune_row", None)
        animation = getattr(self, "_tune_anim", None)
        if row is None or animation is None:
            return
        animation.stop()
        if opened:
            row.setVisible(True)
            row.setMaximumHeight(16777215)
            row.setMaximumHeight(row.sizeHint().height())
        else:
            row.setMaximumHeight(0)
            row.setVisible(False)
        self._tune_hiding = False

    def _animate_tune(self, *, opening: bool) -> None:
        row = getattr(self._host, "fusion_tune_row", None)
        animation = getattr(self, "_tune_anim", None)
        if row is None or animation is None:
            if row is not None:
                row.setVisible(opening)
            return

        animation.stop()
        self._tune_hiding = not opening
        if opening:
            start = row.maximumHeight() if not row.isHidden() else 0
            row.setVisible(True)
            row.setMaximumHeight(16777215)
            target = row.sizeHint().height()
            row.setMaximumHeight(start)
        else:
            start = row.maximumHeight()
            target = 0
        animation.setStartValue(start)
        animation.setEndValue(target)
        play_or_complete(animation)

    def _finish_tune_animation(self) -> None:
        row = getattr(self._host, "fusion_tune_row", None)
        if row is None:
            return
        if self._tune_hiding:
            row.setMaximumHeight(0)
            row.setVisible(False)
            self._tune_hiding = False
            return
        row.setMaximumHeight(16777215)
        row.setMaximumHeight(row.sizeHint().height())

    def _refresh_tune_visibility(self, *, animate: bool = False) -> None:
        """The settings belong to the combined mode, so they appear with it.

        Collapsed again on the way out rather than merely hidden: coming back to
        the mode later should look the way it looked the first time, not the way
        it was left in a session someone has forgotten.
        """
        host = self._host
        button = getattr(host, "fusion_tune_button", None)
        row = getattr(host, "fusion_tune_row", None)
        if button is None or row is None:
            return
        combined = host._fusion_ui.mode() == "screen_music"
        if animate:
            self._animate_tune_button(showing=combined)
        else:
            self._set_tune_button_visible_instant(combined)
        if not combined:
            button.blockSignals(True)
            button.setChecked(False)
            button.blockSignals(False)
            button.set_role("ghost")
            self._set_tune_open_instant(False)

    def refresh_status(self) -> None:
        """The one line under the row title, and the one place it is decided.

        Three things it can say, in order of what a person needs to know:
        something is stopping this mode, or it is running and which one, or it
        is simply off. A description of the chosen mode is not among them —
        while everything is fine the segments already say that, and while
        something is wrong the reason matters more than the description.
        """
        host = self._host
        label = getattr(host, "ambient_status_label", None)
        if label is None:
            return
        key = "ambient.layout.manual_status" if self.manual_zone_mode() else host._fusion_ui.status_key()
        label.setText(host._tr(key))
        active = key.startswith("fusion.status.")
        host.ambient_live_dot.setVisible(active)
        label.setWordWrap(not active)
        label.setVisible(True)
        self.sync_toggle_label()
        self._refresh_layout()

    def _layout_available(self) -> bool:
        host = self._host
        mode = getattr(host._fusion_ui, "mode", None)
        if mode is None or mode() != "screen":
            return False
        if not host._is_connected:
            return True
        supports = getattr(host._ble, "supports_screen_zones", None)
        return supports is not None and supports()

    def zones_active(self) -> bool:
        return self._layout == "zones" and self._layout_available()

    def manual_zone_mode(self) -> bool:
        return self._zone_source == "manual" and self.zones_active()

    def map_zones(self, zones):
        return (zones[1], zones[0]) if self._swap_sides else zones

    def _refresh_layout(self) -> None:
        host = self._host
        if not hasattr(host, "ambient_layout_row"):
            return
        visible = self._layout_available()
        active = self.zones_active()
        if not active:
            self._reset_zone_source()
        manual = self.manual_zone_mode()
        host.ambient_layout_row.setVisible(visible)
        host.ambient_layout_divider.setVisible(visible)
        host.ambient_zone_source_row.setVisible(active)
        for choice, key in (
            (host.ambient_layout_choice, self._layout),
            (host.ambient_zone_source_choice, self._zone_source),
        ):
            with QSignalBlocker(choice):
                choice.setCurrentIndex(choice.findData(key))
        host.ambient_zone_actions.setVisible(active)
        host.ambient_zone_test_button.setVisible(not manual)
        host.ambient_test_divider.setVisible(not manual)
        if host.ambient_capture_options.isHidden() != manual:
            host.ambient_capture_options.setVisible(not manual)
            host.ambient_card.toggle_details(host.ambient_fine_tune.isChecked())
        host.ambient_profile_segment.setEnabled(not manual and can_use("ambient_sync"))
        host.ambient_preview.setVisible(not manual)
        host.ambient_manual_zones.setVisible(manual)
        if manual:
            self._render_manual_zone_colors()
        else:
            host.sync_desk.set_manual(None)
        self._refresh_swap_button()
        host.ambient_preview.set_zone_layout(active)
        if active != self._zones_active:
            self._zones_active = active
            host._fusion_ui.zone_layout_changed(restart_capture=self._ambient.is_running())
        self.refresh_zone_test()

    def refresh_zone_test(self) -> None:
        host = self._host
        if hasattr(host, "ambient_zone_test_button"):
            active = self._zones_active
            host.ambient_zone_test_button.setEnabled(active and host._fusion_ui.can_test_zones())
            key = "stop_test" if active and host._fusion_ui.testing_zones() else "test"
            host.ambient_zone_test_button.setText(host._tr(f"ambient.layout.{key}"))

    def _size_zone_actions(self) -> None:
        host = self._host
        host.ambient_zone_test_button.reserve_labels(
            host._tr("ambient.layout.test"), host._tr("ambient.layout.stop_test")
        )
        host.ambient_zone_swap_button.reserve_labels(host._tr("ambient.layout.swap"))

    def _set_layout(self, key: str) -> None:
        self._layout = key
        self._persist()
        self._refresh_layout()

    def _swap_zones(self) -> None:
        if self.manual_zone_mode():
            first, second = self._manual_zone_colors()
            self._commit_manual_zone_colors((second, first))
            return
        self._swap_sides = not self._swap_sides
        self._refresh_swap_button()
        self._persist()
        self._host._fusion_ui.zone_layout_changed(restart_capture=False)

    def _refresh_swap_button(self) -> None:
        button = self._host.ambient_zone_swap_button
        swapped = self._swap_sides and not self.manual_zone_mode()
        button.setCheckable(not self.manual_zone_mode())
        button.setChecked(swapped)

    def _reset_zone_source(self) -> None:
        self._zone_source = "screen"
        self._resume_screen_target = None
        self._manual_pending = False

    def _set_zone_source(self, source: str) -> None:
        if source not in ("screen", "manual") or source == self._zone_source or not self.zones_active():
            return
        host = self._host
        if source == "manual":
            had_colors = self._zone_colors is not None
            self._zone_colors = self._manual_zone_colors()
            self._zone_source = "manual"
            if not had_colors:
                self._persist()
            if self.is_running():
                self._resume_screen_target = host._fusion_ui.target()
                self._stop()
            self.refresh_status()
            if had_colors and self._resume_screen_target != "preview_only":
                self._manual_pending = True
                self.apply_pending_zone_colors()
            return
        target = self._resume_screen_target
        self._reset_zone_source()
        self.refresh_status()
        if target == "preview_only" or (target == "live" and host.power_button.isChecked()):
            host.ambient_toggle_button.setChecked(True)
            self._start(target=target)

    def _manual_zone_colors(self) -> Zones:
        if self._zone_colors is not None:
            return self._zone_colors
        # From the screen, never from the preview: during "Test" the preview shows
        # the identification red and blue, which are not anybody's colours.
        screen = self._host._fusion_ui.last_screen_zones()
        if screen is not None:
            return screen
        color = self._host._current_color()
        rgb = (color.red(), color.green(), color.blue())
        return (rgb, rgb)

    def _can_write_manual_zones(self) -> bool:
        host = self._host
        return (
            self.manual_zone_mode() and host._is_connected
            and can_use("ambient_sync") and host.power_button.isChecked()
        )

    def _render_manual_zone_colors(self) -> None:
        host = self._host
        colors = self._manual_zone_colors()
        host.sync_desk.set_manual(colors)
        for index, (button, rgb) in enumerate(zip(host.ambient_zone_color_buttons, colors, strict=True)):
            color = QColor(*rgb)
            linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in color.getRgbF()[:3]]
            luminance = sum(c * weight for c, weight in zip(linear, (0.2126, 0.7152, 0.0722), strict=True))
            ink = "#000000" if luminance > 0.179 else "#ffffff"
            rounded = "left" if index == 0 else "right"
            button.setStyleSheet(
                f"QPushButton {{ background: {color.name()}; color: {ink}; border: 1px solid transparent;"
                f"border-top-{rounded}-radius: 8px; border-bottom-{rounded}-radius: 8px; padding: 0 9px; }}"
                f"QPushButton:hover, QPushButton:focus {{ border: 2px solid {ink}; }}"
            )
            button.setToolTip(f"{button.text()} · {color.name().upper()}")

    def _pick_zone_color(self, index: int) -> None:
        if not self.manual_zone_mode():
            return
        host = self._host
        button = host.ambient_zone_color_buttons[index]
        initial = QColor(*self._manual_zone_colors()[index])
        address = host._ble.primary_address() if host._is_connected else None

        def selected(color: QColor) -> None:
            if not self.manual_zone_mode() or not color.isValid():
                return
            colors = list(self._manual_zone_colors())
            colors[index] = (color.red(), color.green(), color.blue())
            same_strip = bool(address) and address == host._ble.primary_address()
            self._commit_manual_zone_colors((colors[0], colors[1]), apply_now=same_strip)

        host._open_color_picker(
            button.text(), initial, selected, lambda: button.setFocus() if button.isVisible() else None
        )

    def _commit_manual_zone_colors(self, colors: Zones, *, apply_now: bool = True) -> None:
        self._zone_colors = colors
        self._manual_pending = True
        self._persist()
        self._render_manual_zone_colors()
        if apply_now:
            self.apply_pending_zone_colors()

    def apply_pending_zone_colors(self) -> None:
        if not self._manual_pending or not self._can_write_manual_zones():
            return
        host = self._host
        host.stop_streams()
        host._color_apply_debounce.stop()
        host._local_color_debounce.stop()
        host._effect_debounce.stop()
        host._note_manual_scene_change()
        self._manual_pending = not host._ble.set_manual_zone_colors(self._manual_zone_colors())

    def sync_toggle_label(self) -> None:
        """What the button offers to do next: light the strip, or show it here."""
        host = self._host
        button = getattr(host, "ambient_toggle_button", None)
        if button is None:
            return
        button.setText(host._tr(host._fusion_ui.toggle_label_key()))
        manual = self.manual_zone_mode()
        button.setEnabled(not manual)
        caption = getattr(host, "ambient_preview_label", None)
        if caption is not None:
            key = host._fusion_ui.preview_hint_key()
            if manual:
                key = "ambient.layout.strip" if self._can_write_manual_zones() else "ambient.layout.manual_preview"
            caption.setText(host._tr(key))
            host.ambient_preview.setAccessibleName(host._tr(key))
            host.ambient_preview.setToolTip(host._tr(key))

    def stats(self) -> dict:
        return {
            "running": self._ambient.is_running(),
            # The frames are this controller's; the writes are not, once the
            # capture is feeding a composer. Said out loud so the report can
            # leave out numbers it is no longer measuring instead of printing
            # their zeros.
            #
            # Asked of the run, not of this instant: a report is usually
            # exported after stopping, and by then "is Fusion running" is False
            # while the numbers being described still belong to it.
            "link_owned_by_fusion": self._host._fusion_ui.has_run(),
            "errors": self._ambient.stream_error_count(),
            "last_error": self._ambient.last_stream_error(),
            # The last run's numbers survive its stop, so a report exported
            # after switching sync off still describes the run being asked about.
            "live_sync": self._ambient.live_sync_report(),
            "live_sync_settings": self._ambient.live_sync_settings(),
        }

    def stop_if_running(self) -> None:
        if self.is_running() or self._ambient.is_running():
            self._stop()

    # ── lending the capture to Fusion ─────────────────────────────────
    def connect_samples(self, slot) -> None:
        """Send every captured frame to ``slot`` as well as to the card.

        Queued on purpose: the frames are produced on the capture thread and the
        composer lives on the UI thread, which is also why a sample carries its
        own timestamp instead of being timed on arrival.
        """
        self._ambient.screen_sampled.connect(slot, Qt.QueuedConnection)

    def start_listening(self) -> int:
        """Capture the screen for someone else to compose with.

        The card's own options still apply and its preview still updates; what
        does not happen is this controller writing to the strip. Returns the
        session token every frame of this run will carry.
        """
        self._apply_options()
        return self._ambient.start_listening()

    def stop_listening(self) -> None:
        if self._ambient.is_running():
            self._ambient.stop()
            self._host.ambient_preview.clear()

    def activate(self, profile_id: str | None = None, mode: str | None = None) -> bool:
        """Start screen sync as if the card's toggle was pressed.

        A scene can pin ``profile_id`` (desktop/game/movie) — it is selected
        first, so applying the scene restores the exact look, and it applies
        live if screen sync is already running.

        Returns whether it is now *running*, which is no longer the same
        question as whether a strip is being lit: without a licence or without a
        strip the mode runs as a preview. A caller that needs the light itself —
        the Local API, answering a phone — has to ask about that separately.
        """
        host = self._host
        if self.manual_zone_mode():
            self._reset_zone_source()
            self.refresh_status()
        if mode is not None:
            # An explicit mode from a scene or the API. Set before the gate, so
            # the gate is asked about the mode being requested rather than the
            # one this machine happens to be showing.
            host._fusion_ui.set_mode(mode)
            self.sync_mode_segment()
        # Asked before the saved profile is touched. A licence and a strip are
        # no longer among the answers — they decide where the colours go, not
        # whether the mode runs — but the principle is unchanged: a start that
        # is going to refuse must not leave a changed profile behind it as the
        # only trace. What can still refuse is a missing audio device.
        if not self.is_running() and host._fusion_ui.unavailable_reason():
            host.ambient_toggle_button.setChecked(True)
            self._toggle()  # surfaces the reason
            return self.is_running()
        if profile_id:
            host.ambient_profile_segment.set_current(normalize_profile_id(profile_id), animate=False)
            self._on_options_changed()  # persist + reconfigure the live capture
        if self.is_running():
            return True
        host.ambient_toggle_button.setChecked(True)
        self._toggle()
        return self.is_running()

    def toggle(self) -> bool:
        """Start if stopped, stop if running. Returns whether it now runs.

        The one place that decision lives, so the tray menu and a global hotkey
        cannot drift apart from each other or from the card's own button — and
        neither of them has to know about the licence gate, the connection or
        the other modes, all of which ``activate`` already handles.
        """
        if self.is_running():
            self.stop_if_running()
            return False
        return self.activate()

    def shutdown(self) -> None:
        self._ambient.stop()

    def _toggle(self) -> None:
        host = self._host
        if not host.ambient_toggle_button.isChecked():
            self._stop()
            return
        self._start()

    def _start(self, *, target: str | None = None) -> None:
        host = self._host
        started = host._fusion_ui.activate() if target is None else host._fusion_ui.activate(target=target)
        if not started:
            host.ambient_toggle_button.setChecked(False)
            self.refresh_status()
            reason = host._fusion_ui.last_reason()
            if reason:
                host._show_error(host._tr(reason))
            return
        self._set_manual_controls_enabled(False)
        self.refresh_status()
        host._music_ui.refresh_shared_state()
        host._log(host._tr("ambient.started_log"))

    def _stop(self) -> None:
        host = self._host
        was_running = host._fusion_ui.is_running()
        host._fusion_ui.stop_if_running()
        self._ambient.stop()
        host.ambient_preview.clear()
        self._set_manual_controls_enabled(True)
        host.ambient_toggle_button.setChecked(False)
        self.refresh_status()
        host._music_ui.refresh_shared_state()
        if was_running:
            host._log(host._tr("ambient.stopped_log"))

    def _apply_options(self) -> None:
        host = self._host
        # The sliders are user nudges on top of the profile; the profile carries
        # the actual recipe. All resolution happens on the capture thread.
        self._ambient.configure(
            profile_id=host.ambient_profile_segment.current_key(),
            intensity=int(host.ambient_saturation_slider.value()),
            smoothness=int(host.ambient_smoothing_slider.value()),
            region=host.ambient_area_selector.current_region(),
            monitor_index=self._selected_monitor(),
            two_zones=self.zones_active(),
        )

    def _selected_monitor(self) -> int:
        combo = self._host.ambient_monitor_combo
        if combo is None:
            return 0
        return int(combo.currentData() or 0)

    def _on_options_changed(self) -> None:
        self._refresh_value_labels()
        self._persist()
        if self._ambient.is_running():
            self._apply_options()

    def _refresh_value_labels(self) -> None:
        host = self._host
        host.ambient_saturation_value.setText(f"{host.ambient_saturation_slider.value()}%")
        host.ambient_smoothing_value.setText(f"{host.ambient_smoothing_slider.value()}%")

        region = host.ambient_area_selector.current_region()
        area = host._tr("ambient.full_screen" if region == "full" else f"ambient.region.{region}")
        host.ambient_fine_tune.setAccessibleDescription(
            f"{area}     ·     {host._tr('ambient.intensity')} {host.ambient_saturation_slider.value()}%"
            f"     ·     {host._tr('ambient.smoothness')} {host.ambient_smoothing_slider.value()}%"
        )
        host.ambient_fine_tune.update()

    def refresh_texts(self) -> None:
        """Refresh dynamic copy after a language change."""
        host = self._host
        host.ambient_fine_tune.setText(host._tr("ambient.fine_tune"))
        host.ambient_profile_segment.set_descriptions(host._tr)
        self._refresh_value_labels()
        host.ambient_profile_title_label.setText(host._tr("ambient.profile_title"))
        host.ambient_layout_choice.setAccessibleName(host._tr("ambient.layout.title"))
        host.ambient_profile_segment.setAccessibleName(host._tr("ambient.profile_title"))
        host.fusion_mode_segment.setAccessibleName(host._tr("ambient.mode_title"))
        host.ambient_zone_source_choice.setAccessibleName(host._tr("ambient.layout.source"))
        host.ambient_zone_source_choice.set_labels(
            {key: host._tr(f"ambient.layout.source_{key}") for key in ("screen", "manual")}
        )
        for side, button in zip(("left", "right"), host.ambient_zone_color_buttons, strict=True):
            button.setText(host._tr(f"ambient.layout.{side}"))
        host.ambient_layout_choice.set_labels(
            {key: host._tr(f"ambient.layout.{key}") for key in ("single", "zones")}
        )
        host.ambient_zone_swap_button.setText(host._tr("ambient.layout.swap"))
        self._size_zone_actions()
        self.refresh_status()

    def _persist(self) -> None:
        host = self._host
        if not isinstance(host._settings, dict):
            return
        host._settings["ambient"] = {
            "region": host.ambient_area_selector.current_region(),
            "saturation": int(host.ambient_saturation_slider.value()),
            "smoothing": int(host.ambient_smoothing_slider.value()),
            "monitor": self._selected_monitor(),
            "profile": host.ambient_profile_segment.current_key(),
            "layout": self._layout,
            "swap_sides": self._swap_sides,
            "zone_colors": self._zone_colors,
        }
        host._queue_preferences("ambient")

    def _update_preview(self, sample) -> None:
        """The left half only: the screen as the capture found it.

        The right half used to be this controller's own finished colour, which
        stopped being the answer the moment music could move it. It now comes
        from the delivery itself, so the two capsules read "the screen" and
        "what the strip was given" rather than two stages of the same sum with
        the interesting part left out.
        """
        if not self._ambient.accepts_sample(sample):
            return
        if sample.raw_zones is not None and self.zones_active():
            self._host.ambient_preview.set_zone_source(sample.raw_zones)
        elif sample.raw_zones is None and sample.raw_rgb is not None and not self.zones_active():
            self._host.ambient_preview.set_source(sample.raw_rgb)

    def _on_failed(self, reason: str) -> None:
        host = self._host
        self._stop()
        # Log the raw reason (incl. the underlying import/capture error) so a
        # failure is diagnosable, but show the user a friendly message.
        host._log(host._tr("ambient.error", error=reason))
        if reason.startswith("screen_capture_unavailable"):
            host._show_error(host._tr("ambient.capture_failed"))
        else:
            host._show_error(host._tr("ambient.error", error=reason))

    def _set_manual_controls_enabled(self, enabled: bool) -> None:
        host = self._host
        # Note: power_button stays enabled so the user can always switch the
        # strip off — pressing it stops ambient first (see MainWindow._toggle_power).
        for widget in (
            host.red_slider,
            host.green_slider,
            host.blue_slider,
            host.brightness_slider,
            host.pick_color_button,
            host.effect_combo,
            host.speed_slider,
        ):
            widget.setEnabled(enabled)
