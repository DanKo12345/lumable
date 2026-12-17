from __future__ import annotations

from PySide6.QtCore import QAbstractAnimation
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from app.constants import WINDOW_MIN_HEIGHT, WINDOW_MIN_WIDTH
from app.main_layout import select_section
from app.main_window import MainWindow
from app.widgets.license_overlay import LicenseOverlay
from app.widgets.logs_overlay import LogsOverlay

_LICENSE_LABELS = {
    "title": "LumaBLE Pro",
    "hero_title": "Разблокируйте все возможности",
    "subtitle": "Разблокируйте все возможности",
    "active_title": "Pro активен",
    "active_license": "Лицензия активна на этом ПК.",
    "active_dev": "Dev Pro активен.",
    "key_label": "Лицензионный ключ",
    "placeholder": "Вставьте ключ",
    "activate": "Активировать",
    "activating": "Проверка",
    "buy": "Купить LumaBLE Pro",
    "have_key": "У меня уже есть ключ",
    "back": "Назад",
    "ok": "ОК",
    "cancel": "Отмена",
    "close": "Закрыть",
    "invalid": "Неверный ключ",
    "activated": "Активировано",
    "buy_unavailable": "Страница покупки недоступна",
    "deactivate": "Деактивировать",
    "deactivate_confirm": "Точно деактивировать?",
    "deactivated": "Деактивировано",
    "feat_music": "Музыка",
    "feat_music_desc": "Свет под звук",
    "feat_screen": "Экран",
    "feat_screen_desc": "Синхронизация с экраном",
    "feat_diy": "DIY",
    "feat_diy_desc": "Свои эффекты",
    "feat_schedule": "Расписание",
    "feat_schedule_desc": "По времени",
    "feat_effects": "Эффекты",
    "feat_effects_desc": "Больше анимаций",
    "feat_profiles": "Профили",
    "feat_profiles_desc": "Наборы настроек",
}


def _settle_open_animation(overlay) -> None:
    """Drive an overlay's open animation straight to its end state.

    The panel slides in from a few pixels below where it comes to rest, so any
    geometry measured while it is still running sees a panel hanging past the
    window bottom. A fixed ``qWait`` only *probably* covers that: the confirm
    test waited 200ms for a 205ms animation and passed only because widgets left
    alive by earlier tests made ``processEvents()`` slow enough to cover the
    difference. Completing the animations removes the guesswork entirely.
    """
    app = QApplication.instance()
    # Some overlays kick the animation off from a zero-timer, so process events
    # first to let a deferred start fire, then complete whatever is running.
    for _ in range(3):
        app.processEvents()
        running = [
            anim
            for anim in overlay.findChildren(QAbstractAnimation)
            if anim.totalDuration() >= 0 and anim.state() == QAbstractAnimation.State.Running
        ]
        for anim in running:
            anim.setCurrentTime(anim.totalDuration())
        if running:
            app.processEvents()
            break


def _panel_fits(overlay, parent) -> bool:
    panel = overlay._panel
    top = panel.mapTo(parent, panel.rect().topLeft()).y()
    bottom = panel.mapTo(parent, panel.rect().bottomLeft()).y()
    return top >= 0 and bottom <= parent.height()


def _inside_panel(widget, panel) -> bool:
    bottom = widget.mapTo(panel, widget.rect().bottomLeft()).y()
    top = widget.mapTo(panel, widget.rect().topLeft()).y()
    return top >= 0 and bottom <= panel.height()


def test_dense_page_scrolls_at_the_minimum_window_size() -> None:
    """At the smallest window size the body must SCROLL, not compress: the
    vertical scrollbar has a positive range so the bottom row (the primary
    action) stays reachable."""
    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    try:
        window.resize(WINDOW_MIN_WIDTH, WINDOW_MIN_HEIGHT)
        # A hidden QScrollArea still has Qt's default 640x480 viewport.
        window.show()
        select_section(window, "color")
        app.processEvents()
        window.body_scroll.widget().adjustSize()
        app.processEvents()

        assert window.body_scroll.verticalScrollBar().maximum() > 0
        window.body_scroll.verticalScrollBar().setValue(window.body_scroll.verticalScrollBar().maximum())
        viewport = window.body_scroll.viewport()
        bottom = window.temperature_slider.mapTo(viewport, window.temperature_slider.rect().bottomLeft())
        assert viewport.rect().contains(bottom)
    finally:
        window._ble.shutdown()
        window.close()
        app.processEvents()


def test_music_slider_labels_fit_all_translations() -> None:
    from PySide6.QtGui import QFontDatabase, QFontMetrics

    from app.localization import localization_manager

    app = QApplication.instance() or QApplication([])
    font_ids = [QFontDatabase.addApplicationFont(path) for path in (
        "C:/Windows/Fonts/segoeui.ttf", "C:/Windows/Fonts/seguisb.ttf",
    )]
    window = MainWindow()
    try:
        window.resize(WINDOW_MIN_WIDTH, WINDOW_MIN_HEIGHT)
        select_section(window, "music")
        app.processEvents()
        widths = set()
        for key, label in window._slider_labels.items():
            if not key.startswith("music."):
                continue
            label.ensurePolished()
            metrics = QFontMetrics(label.font())
            assert metrics.inFont("S"), "The measurement requires real fonts"
            if key != "music.gate":  # The gate has its own row beside Calibrate.
                widths.add(label.width())
            for text in localization_manager.translation_variants(key):
                assert metrics.horizontalAdvance(text) <= label.contentsRect().width(), (key, text)
        assert len(widths) == 1
    finally:
        window._ble.shutdown()
        window.close()
        app.processEvents()
        for font_id in font_ids:
            if font_id >= 0:
                QFontDatabase.removeApplicationFont(font_id)


_AUTOMATION_RULES = [
    {
        "id": "evening",
        "name": "Evening",
        "trigger": {"kind": "time", "time_at": "21:00", "days": [0, 1, 2, 3, 4, 5, 6]},
        "action": {"type": "set_power", "power": True, "target": "primary"},
        "execution": "background",
    },
    {
        "id": "weekend-night",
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


def _fill_automations(window) -> None:
    """The busiest honest state of the automations page.

    Five rules of four different kinds, a pause the machine has not been told about
    (which is the two-line one), and the 0.3.5 bridge card. Anything that fits this
    fits the page.
    """
    from app.automation.runtime import PAUSE_PENDING
    from app.automation.windows_tasks import TaskSyncResult

    window._settings["automations"] = {
        "enabled": True,
        "rules": _AUTOMATION_RULES,
        "legacy_bridge": True,
    }
    window._settings["scenes"] = [
        {"scene_id": "scene-desk", "name": "Warm desk", "state": {"rgb": [255, 170, 90]}}
    ]
    controller = window._automations
    controller.is_running = lambda: True
    controller.pause_status = lambda: PAUSE_PENDING
    controller.paused_until = lambda: None
    controller._last_task_result = TaskSyncResult(unchanged=("evening", "weekend-night"))
    controller.journal = lambda limit=100: _automation_journal()[:limit]
    window._automation_ui.sync_controls()


def _automation_journal() -> list:
    """A few entries covering all four outcomes, so the history card has rows."""
    from datetime import datetime, timedelta

    from app.automation.journal import (
        KIND_CANCELLED,
        KIND_ERROR,
        KIND_SKIPPED,
        KIND_SUCCESS,
        JournalEntry,
    )

    now = datetime.now()
    kinds = (
        (KIND_SUCCESS, "coding", "scene_applied", "", 1),
        (KIND_SKIPPED, "evening", "", "disconnected", 6),
        (KIND_ERROR, "weekend-night", "execution_timeout", "", 1),
        (KIND_CANCELLED, "fallback", "execution_cancelled", "", 1),
    )
    return [
        JournalEntry(
            id=index,
            kind=kind,
            rule_id=rule_id,
            message_code=code,
            reason=reason,
            count=count,
            first_seen=now - timedelta(minutes=index * 30),
            last_seen=now - timedelta(minutes=index * 30),
            uid=f"entry-{index}",
        )
        for index, (kind, rule_id, code, reason, count) in enumerate(kinds)
    ]


def _fits_horizontally(widget, parent) -> bool:
    left = widget.mapTo(parent, widget.rect().topLeft()).x()
    right = widget.mapTo(parent, widget.rect().topRight()).x()
    return left >= 0 and right <= parent.width()


def test_the_refreshed_color_card_keeps_its_grid_at_the_minimum_window() -> None:
    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    try:
        window._settings["color_history"] = [
            {"r": index * 30, "g": 255 - index * 20, "b": 80 + index * 10}
            for index in range(12)
        ]
        window._refresh_color_history()
        window.show()
        window.resize(WINDOW_MIN_WIDTH, WINDOW_MIN_HEIGHT)
        select_section(window, "color")
        app.processEvents()
        window.body_scroll.widget().adjustSize()
        app.processEvents()

        visible_swatches = [button for button in window.color_history_buttons if button.isVisible()]
        assert visible_swatches, "the populated recent-colour row is hidden"
        assert all(_fits_horizontally(button, window.color_card) for button in visible_swatches)
        assert _fits_horizontally(window.pick_color_button, window.color_card)
        assert window.body_scroll.horizontalScrollBar().maximum() == 0
        history_top = window.color_history_label.mapTo(
            window.color_card, window.color_history_label.rect().topLeft()
        ).y()
        red_top = window.red_slider.mapTo(window.color_card, window.red_slider.rect().topLeft()).y()
        assert history_top < red_top
        assert window.color_channels_label.height() == window.color_light_label.height()
    finally:
        window._ble.shutdown()
        window.close()
        app.processEvents()


def test_the_refreshed_music_card_keeps_its_grid_at_the_minimum_window() -> None:
    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    try:
        window.show()
        window.resize(WINDOW_MIN_WIDTH, WINDOW_MIN_HEIGHT)
        select_section(window, "music")
        app.processEvents()
        window.body_scroll.widget().adjustSize()
        app.processEvents()

        window.music_fine_tune.click()
        app.processEvents()
        assert window.body_scroll.verticalScrollBar().maximum() > 0
        assert window.body_scroll.horizontalScrollBar().maximum() == 0
        for widget in (
            window.music_profiles,
            window.music_wave,
            window.music_toggle_button,
            window.music_source_segment,
            window.music_source_combo,
            window.music_sensitivity_slider,
            window.music_bass_swatch,
            window.music_mid_swatch,
            window.music_treble_swatch,
        ):
            assert _fits_horizontally(widget, window.music_card)

        band_items = [
            window.music_bass_swatch.parentWidget(),
            window.music_mid_swatch.parentWidget(),
            window.music_treble_swatch.parentWidget(),
        ]
        band_widths = [item.width() for item in band_items]
        assert max(band_widths) - min(band_widths) <= 1
        for band in ("bass", "mid", "treble"):
            caption = window.music_band_captions[band]
            swatch = getattr(window, f"music_{band}_swatch")
            gap = caption.geometry().left() - swatch.geometry().right() - 1
            assert 0 <= gap <= 10, "a band colour is detached from its label"
            meter = window.music_band_meters[band]
            assert meter.width() >= 48
            assert not meter.geometry().intersects(swatch.geometry())
        assert window.music_profiles.isVisible() and window.music_fine_tune.isVisible()
        assert window.music_source_segment.parentWidget() is window.music_source_combo.parentWidget()
        assert not window.music_source_segment.geometry().intersects(window.music_source_combo.geometry())
        assert window.music_source_combo.height() >= 30

        window._music_ui._source = "mic"
        window._music_ui._refresh_source_description()
        assert window.music_source_segment.accessibleDescription() == window._tr("music.source_mic_desc")
    finally:
        window._ble.shutdown()
        window.close()
        app.processEvents()


def test_the_active_music_card_fits_without_an_extra_scroll_on_a_regular_window() -> None:
    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    try:
        window.show()
        window.resize(1280, 860)
        select_section(window, "music")
        window._music_ui._show_preview()
        window._music_ui._set_gate_visible_instant(True)
        window.music_fine_tune.click()
        window.body_scroll.widget().adjustSize()
        app.processEvents()

        viewport = window.body_scroll.viewport()
        card_bottom = window.music_card.mapTo(viewport, window.music_card.rect().bottomLeft()).y()
        assert card_bottom <= viewport.height(), "the active music card requires an unnecessary scroll"
    finally:
        window._ble.shutdown()
        window.close()
        app.processEvents()


def test_scene_editor_preserves_target_and_warns_before_replacing(monkeypatch) -> None:
    from app import scene_store

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    try:
        monkeypatch.setattr("app.scene_ui_controller.save_settings", lambda _: None)
        monkeypatch.setattr(scene_store, "MAX_SCENES", 1)
        window._settings[scene_store.SCENES_KEY] = []
        group = scene_store.save_group(window._settings, "Office", ["AA:BB"])
        window._scene_ui.refresh()
        select_section(window, "scenes")
        window.show()
        app.processEvents()
        target = f"group:{group['group_id']}"
        combo = window.scenes_target_combo
        combo.setCurrentIndex(combo.findData(target))
        field, save = window.scenes_name_field, window.scenes_save_button
        field.setText("   ")
        assert not save.isEnabled()
        field.setText("Desk")
        select_section(window, "color")
        with window._suppress_signals():
            window.brightness_slider.setValue(39)
            window.power_button.setChecked(True)
            window._sync_power_button()
        select_section(window, "scenes")
        assert "39%" in window.scene_readout.text()
        assert combo.currentData() == target and field.text() == "Desk"
        assert save.text() == window._tr("scenes.save")
        save.click()
        tile, = window.scenes_grid.tiles()
        assert tile.data.target_label == "Office" and tile.data.level == "39%"
        assert not window.scenes_empty_state.isVisible()
        field.setText("Another")
        assert not save.isEnabled() and save.text() == window._tr("scenes.full")
        field.setText("  desk  ")
        assert save.isEnabled() and save.text() == window._tr("scenes.replace")
        with window._suppress_signals():
            window.power_button.setChecked(False)
            window._sync_power_button()
        save.click()
        replaced, = window.scenes_grid.tiles()
        assert replaced.scene_id == tile.scene_id
        assert replaced.data.level == window._tr("schedule.off")
    finally:
        window._ble.shutdown()
        window.close()
        app.processEvents()


def test_the_refreshed_groups_card_uses_a_compact_two_column_grid() -> None:
    from app.scene_store import save_group

    class _GroupsBackend:
        def devices(self):
            return [
                {"name": "Desk edge", "address": "AA:BB"},
                {"name": "Monitor back", "address": "CC:DD"},
                {"name": "Shelf", "address": "EE:FF"},
            ]

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    try:
        window._scene_ui._backend = _GroupsBackend()
        save_group(window._settings, "Desk lights", ["AA:BB", "CC:DD"])
        window._scene_ui.refresh()
        window.show()
        window.resize(WINDOW_MIN_WIDTH, WINDOW_MIN_HEIGHT)
        select_section(window, "scenes")
        assert not window.groups_card.isVisible()
        window.groups_toggle.click()
        window.body_scroll.widget().adjustSize()
        app.processEvents()

        chips = [chip for _address, chip in window._scene_ui._member_chips]
        assert len(chips) == 3
        assert chips[0].geometry().top() == chips[1].geometry().top()
        assert abs(chips[0].width() - chips[1].width()) <= 1
        assert chips[2].geometry().top() > chips[0].geometry().bottom()
        for widget in (
            *chips,
            window.groups_name_field,
            window.groups_create_button,
            window.groups_combo,
            window.groups_delete_button,
        ):
            assert _fits_horizontally(widget, window.groups_card)
        assert window.groups_manage_row.isVisibleTo(window.groups_card)
        assert not window.groups_saved_empty.isVisibleTo(window.groups_card)
        assert window.body_scroll.horizontalScrollBar().maximum() == 0
    finally:
        window._ble.shutdown()
        window.close()
        app.processEvents()


def _automation_page_is_intact(window) -> None:
    """Every card fits the page's width, and no row's control is cut off.

    Width is the axis that has no escape hatch: the page scrolls vertically, so a
    tall page is fine, but a card wider than the canvas takes its right-hand column —
    which is where every toggle on this screen lives — off the edge.
    """
    canvas = window.body_scroll.widget()
    page = window._nav_pages["automations"]
    cards = (
        window.automations_card,
        window.automations_rules_card,
        window.automations_bridge_card,
    )
    assert window.automations_journal_card.isHidden()
    for card in cards:
        assert card.isVisibleTo(page), "a card on the automations page is hidden"
        assert _fits_horizontally(card, canvas), "a card is wider than the page"

    for button in (
        window.automations_toggle_button,
        window.automations_pause_button,
        window.automations_bridge_button,
    ):
        assert _fits_horizontally(button, canvas), "a control fell off the page"

    # Each rule's own toggle stays inside its row, and the generated detail line is
    # given the height it needs rather than being clipped to one line.
    for row in window._automation_ui._rows:
        toggle = row.toggle
        assert _fits_horizontally(toggle, row), "a rule's toggle is outside its row"

    status = window.automations_pause_status
    assert "\n" in status.text(), "this check wants the two-line pause state"
    assert status.heightForWidth(status.width()) <= status.height(), "the pause caveat is clipped"
    window._automation_ui.show_tab("journal")
    QApplication.processEvents()
    assert window.automations_journal_card.isVisibleTo(page)
    assert _fits_horizontally(window.automations_journal_card, canvas)
    window._automation_ui.show_tab("rules")
    QApplication.processEvents()


def test_the_automations_page_scrolls_instead_of_clipping_at_the_minimum_window() -> None:
    """Five rules, a two-line pause row and the bridge card are together taller than a
    860×420 window. That has to scroll: the bridge card carries an irreversible action
    and a rule's toggle is its only switch, so neither may be cut off the bottom."""
    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    try:
        window.show()
        window.resize(WINDOW_MIN_WIDTH, WINDOW_MIN_HEIGHT)
        select_section(window, "automations")
        _fill_automations(window)
        app.processEvents()
        window.body_scroll.widget().adjustSize()
        app.processEvents()

        assert window.body_scroll.verticalScrollBar().maximum() > 0, "the page did not scroll"
        assert window.body_scroll.horizontalScrollBar().maximum() == 0, "the page scrolls sideways"
        _automation_page_is_intact(window)
    finally:
        window._ble.shutdown()
        window.close()
        app.processEvents()


def test_the_rule_editor_fits_and_scrolls_at_the_minimum_window() -> None:
    """The form is taller than a 860×420 window. Header and footer stay put while the
    fields scroll: the two things that may never be off-screen are the reason a rule
    cannot be saved and the button that saves it."""
    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    try:
        window.show()
        window.resize(WINDOW_MIN_WIDTH, WINDOW_MIN_HEIGHT)
        select_section(window, "automations")
        _fill_automations(window)
        app.processEvents()

        window.automations_add_button.click()
        editor = window._automation_ui._editor
        assert editor is not None
        _settle_open_animation(editor)
        app.processEvents()

        panel = editor._panel
        assert panel.mapTo(window, panel.rect().topLeft()).y() >= 0
        assert panel.mapTo(window, panel.rect().bottomLeft()).y() <= window.height()
        # Pinned: the title, the problem line, and every footer button.
        for widget in (
            editor._close_button,
            editor.problem_label,
            editor.cancel_button,
            editor.save_button,
        ):
            assert _inside_panel(widget, panel), f"{widget.objectName()} fell outside the panel"
        # And the fields give up the height instead, by scrolling.
        assert editor._scroll.verticalScrollBar().maximum() > 0
        # Seven day chips plus the label column have to fit the content width with
        # that scrollbar showing — otherwise Sunday sits underneath it.
        viewport = editor._scroll.viewport()
        for chip in editor.day_buttons:
            assert _fits_horizontally(chip, viewport), "a day chip is under the scrollbar"

        # Growing the window gives the panel its full height back.
        window.resize(1280, 860)
        editor._fit_to_parent()
        app.processEvents()
        from app.widgets.rule_editor_overlay import PANEL_MAX_H

        assert panel.maximumHeight() == PANEL_MAX_H
    finally:
        window._ble.shutdown()
        window.close()
        app.processEvents()


def test_the_current_nav_item_is_scrolled_into_view() -> None:
    """On a short window the rail scrolls, and a section can be opened from something
    other than its own button — restoring the last section on start-up, or the status
    card jumping to Settings. The highlight would then sit outside the visible part of
    the list, so the page said one thing and the sidebar showed another."""
    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    try:
        window.show()
        window.resize(WINDOW_MIN_WIDTH, WINDOW_MIN_HEIGHT)
        window._apply_compact_sidebar()
        app.processEvents()
        rail = window.nav_scroll
        assert rail.verticalScrollBar().maximum() > 0, "this check needs a rail that scrolls"

        # Settings stays pinned below the list.
        last_key = "automations"
        select_section(window, last_key)
        # The reveal is deferred by a zero timer: on the first pass the rail has not
        # been laid out, so scrolling immediately would move nothing.
        app.processEvents()
        app.processEvents()

        button = window._nav_buttons[last_key]
        viewport = rail.viewport()
        top = button.mapTo(viewport, button.rect().topLeft()).y()
        bottom = button.mapTo(viewport, button.rect().bottomLeft()).y()
        assert top >= 0, "the current nav item is above the visible part of the rail"
        assert bottom <= viewport.height(), "the current nav item is below it"
    finally:
        window._ble.shutdown()
        window.close()
        app.processEvents()


def test_the_automations_page_stays_intact_at_a_normal_window_size() -> None:
    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    try:
        window.show()
        # The size the committed snapshot in docs/screenshots was taken at, so the
        # picture and this check describe the same layout.
        window.resize(1280, 860)
        select_section(window, "automations")
        _fill_automations(window)
        app.processEvents()
        window.body_scroll.widget().adjustSize()
        app.processEvents()

        assert window.body_scroll.horizontalScrollBar().maximum() == 0
        _automation_page_is_intact(window)
    finally:
        window._ble.shutdown()
        window.close()
        app.processEvents()


def test_sidebar_compacts_at_minimum_height() -> None:
    """At the minimum window height the sidebar keeps the primary connection
    status and all nav items, but deliberately hides the secondary hint so the
    footer doesn't clip off the bottom of the rail."""
    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    try:
        # Show (offscreen) so QMainWindow actually constrains its central widget
        # to the window height — otherwise child geometry reflects the unbounded
        # size hint and the containment checks below are meaningless.
        window.show()
        window.resize(WINDOW_MIN_WIDTH, WINDOW_MIN_HEIGHT)
        window._apply_compact_sidebar()
        app.processEvents()

        # Primary status stays; every nav item stays reachable (via the nav
        # scroll); secondary hint is intentionally dropped in the compact sidebar.
        assert window.device_status.isVisibleTo(window)
        assert window._sidebar_compact is True
        assert not window.device_status_hint.isVisibleTo(window)

        # Prove no physical clip (not just the absence of hide()): the nav scroll
        # area and the status card sit fully inside the window, and the primary
        # status sits fully inside its card.
        def _contained_vertically(widget, parent) -> bool:
            top = widget.mapTo(parent, widget.rect().topLeft()).y()
            bottom = widget.mapTo(parent, widget.rect().bottomLeft()).y()
            return 0 <= top and bottom <= parent.height()

        assert _contained_vertically(window.nav_scroll, window)
        assert _contained_vertically(window.device_status_card, window)
        assert _contained_vertically(window.device_status, window.device_status_card)

        # The list scrolls independently of the remote and Settings.
        nav_list = window.nav_scroll.widget()
        for key, button in window._nav_buttons.items():
            if key == "settings":
                assert button.isVisibleTo(window) and _contained_vertically(button, window)
                assert button.parentWidget() is not nav_list
            else:
                assert button.parentWidget() is nav_list
        assert _contained_vertically(window.strip_remote, window)
        if window.nav_scroll.widget().height() > window.nav_scroll.viewport().height():
            assert window.nav_scroll.verticalScrollBar().maximum() > 0

        # Growing the window back restores the hint (it was wanted).
        window.resize(1320, 860)
        window._apply_compact_sidebar()
        app.processEvents()
        assert window._sidebar_compact is False
        assert window.device_status_hint.isVisibleTo(window)
    finally:
        window._ble.shutdown()
        window.close()
        app.processEvents()


def test_logs_overlay_panel_fits_the_minimum_window() -> None:
    """The logs panel must fit a 860×420 window so its close button (bottom of
    the panel) never falls off-screen — the log scrolls inside instead."""
    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    try:
        window.show()
        window.resize(WINDOW_MIN_WIDTH, WINDOW_MIN_HEIGHT)
        app.processEvents()

        labels = {"title": "Логи", "subtitle": "события", "empty": "пусто", "close": "Закрыть"}
        overlay = LogsOverlay(labels, "line\n" * 400, window)
        overlay.open()
        _settle_open_animation(overlay)

        panel = overlay._panel
        top = panel.mapTo(window, panel.rect().topLeft()).y()
        bottom = panel.mapTo(window, panel.rect().bottomLeft()).y()
        assert top >= 0
        assert bottom <= window.height()
    finally:
        window._ble.shutdown()
        window.close()
        app.processEvents()


def test_about_overlay_panel_fits_and_scrolls_at_minimum_window() -> None:
    """About panel fits 860×420 with header/footer pinned and the middle
    scrolling; both footer buttons stay inside the panel; growing the window
    restores the normal max height."""
    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    try:
        window.show()
        window.resize(WINDOW_MIN_WIDTH, WINDOW_MIN_HEIGHT)
        app.processEvents()

        window._show_about_overlay()
        overlay = window._overlay_controller._about_overlay
        overlay._fit_to_parent()
        _settle_open_animation(overlay)

        panel = overlay._panel
        assert panel.mapTo(window, panel.rect().topLeft()).y() >= 0
        assert panel.mapTo(window, panel.rect().bottomLeft()).y() <= window.height()

        # Both footer buttons stay inside the panel (not clipped by its bottom).
        for button in (overlay._guide_button, overlay._ok_button):
            assert button.mapTo(panel, button.rect().bottomLeft()).y() <= panel.height()

        # The middle content scrolls (the supported-controllers list is long).
        assert overlay._scroll.verticalScrollBar().maximum() > 0

        # Growing the window restores the normal max height.
        window.resize(1320, 860)
        overlay._fit_to_parent()
        app.processEvents()
        assert overlay._panel.maximumHeight() == 620
    finally:
        window._ble.shutdown()
        window.close()
        app.processEvents()


# --- Pro (License) overlay: three states must fit a 860×420 window ------------


def _open_license(parent, app, **kwargs) -> LicenseOverlay:
    overlay = LicenseOverlay(_LICENSE_LABELS, lambda _key: (False, "Invalid"), parent, **kwargs)
    overlay.open()
    _settle_open_animation(overlay)
    return overlay


def test_license_free_overlay_fits_and_scrolls_at_minimum_window() -> None:
    from PySide6.QtWidgets import QApplication, QWidget

    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    parent.resize(WINDOW_MIN_WIDTH, WINDOW_MIN_HEIGHT)
    parent.show()
    overlay = _open_license(parent, app, buy_callback=lambda: False)
    try:
        assert _panel_fits(overlay, parent)
        # Pinned CTA and close stay inside the panel; the benefits scroll.
        assert _inside_panel(overlay.buy_button, overlay._panel)
        assert _inside_panel(overlay._close_button, overlay._panel)
        assert overlay._scroll.verticalScrollBar().maximum() > 0
        assert overlay._hero_title is not None
        assert overlay.buy_button.width() == 400
        assert overlay.buy_button.height() == 52
    finally:
        overlay.close_overlay()
        parent.deleteLater()
        app.processEvents()


def test_license_active_overlay_fits_at_minimum_window() -> None:
    from PySide6.QtWidgets import QApplication, QWidget

    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    parent.resize(WINDOW_MIN_WIDTH, WINDOW_MIN_HEIGHT)
    parent.show()
    overlay = _open_license(parent, app, mode="dev")
    try:
        assert _panel_fits(overlay, parent)
        assert _inside_panel(overlay._cancel_button, overlay._panel)  # the OK button
        assert _inside_panel(overlay._close_button, overlay._panel)
    finally:
        overlay.close_overlay()
        parent.deleteLater()
        app.processEvents()


def test_license_revealed_key_fits_and_field_is_reachable() -> None:
    from PySide6.QtWidgets import QApplication, QWidget

    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    parent.resize(WINDOW_MIN_WIDTH, WINDOW_MIN_HEIGHT)
    parent.show()
    overlay = _open_license(parent, app, buy_callback=lambda: False)
    try:
        overlay._reveal_key()
        QTest.qWait(320)  # height animation + deferred ensureWidgetVisible
        assert _panel_fits(overlay, parent)
        # Back / Activate stay pinned inside the panel...
        assert _inside_panel(overlay._back_button, overlay._panel)
        assert _inside_panel(overlay._activate_button, overlay._panel)
        # ...and the key field was scrolled into the visible panel area.
        assert _inside_panel(overlay.key_input, overlay._panel)
    finally:
        overlay.close_overlay()
        parent.deleteLater()
        app.processEvents()


def test_license_key_field_is_centred_in_the_available_space() -> None:
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QApplication, QWidget

    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    parent.resize(1280, 860)
    parent.show()
    overlay = _open_license(parent, app, buy_callback=lambda: False)
    try:
        overlay._reveal_key()
        QTest.qWait(320)
        viewport = overlay._scroll.viewport()
        assert overlay._features_grid is not None
        features_bottom = overlay._features_grid.mapTo(
            viewport,
            QPoint(0, overlay._features_grid.height()),
        ).y()
        field_top = overlay._field_box.mapTo(viewport, QPoint()).y()
        field_bottom = overlay._field_box.mapTo(
            viewport,
            QPoint(0, overlay._field_box.height()),
        ).y()
        gap_above = field_top - features_bottom
        gap_below = viewport.height() - field_bottom
        assert abs(gap_above - gap_below) < 20
    finally:
        overlay.close_overlay()
        parent.deleteLater()
        app.processEvents()


def test_license_panel_restores_height_when_window_grows() -> None:
    from PySide6.QtWidgets import QApplication, QWidget

    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    parent.resize(WINDOW_MIN_WIDTH, WINDOW_MIN_HEIGHT)
    parent.show()
    overlay = _open_license(parent, app, buy_callback=lambda: False)
    try:
        assert overlay._panel.maximumHeight() < overlay._preferred_height()
        parent.resize(1320, 860)
        overlay._fit_to_parent()
        app.processEvents()
        assert overlay._panel.maximumHeight() == overlay._preferred_height()
    finally:
        overlay.close_overlay()
        parent.deleteLater()
        app.processEvents()


def test_license_close_is_guarded_while_activation_worker_runs() -> None:
    import threading

    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtWidgets import QApplication, QWidget

    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    parent.resize(WINDOW_MIN_WIDTH, WINDOW_MIN_HEIGHT)
    parent.show()

    release = threading.Event()

    def blocking_activate(_key):
        release.wait(2.0)
        return False, "Invalid"

    overlay = LicenseOverlay(_LICENSE_LABELS, blocking_activate, parent, buy_callback=lambda: False)
    overlay.open()
    QTest.qWait(50)
    try:
        overlay._reveal_key()
        overlay.key_input.setText("SOME-KEY")
        overlay._activate()
        QTest.qWait(30)
        worker = overlay._activate_worker
        assert worker is not None and worker.isRunning()

        # While a key check is in flight the footer actions are disabled...
        assert overlay._activate_button.isEnabled() is False
        assert overlay._back_button.isEnabled() is False

        # ...so × (close), Esc, Back and Activate must all be no-ops: no teardown
        # of the live thread, no footer state change, and no second worker.
        overlay.close_overlay()
        overlay.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key_Escape, Qt.NoModifier))
        overlay._back_button.click()
        overlay._activate_button.click()
        overlay._activate()  # a direct re-entry must also refuse

        assert overlay._activate_worker is worker  # same single worker, no new one
        assert worker.isRunning()
        assert not overlay.isHidden()
        assert overlay._key_revealed is True  # footer stayed on the key screen
    finally:
        release.set()
        QTest.qWait(200)
        overlay.close_overlay()
        parent.deleteLater()
        app.processEvents()


def test_confirm_overlay_grows_for_a_long_name_and_fits_window() -> None:
    from PySide6.QtWidgets import QApplication, QWidget

    from app.widgets.profile_action_overlay import ProfileConfirmOverlay

    long_name = "Гостиная — светодиодная лента за телевизором с очень длинным названием ELK-BLEDOM 8E"
    labels = {
        "title": "Удалить профиль?",
        "message": f"Профиль «{long_name}» будет удалён без возможности восстановления. "
        "Это действие нельзя отменить.",
        "cancel": "Отмена",
        "confirm": "Удалить профиль",
    }
    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    parent.resize(WINDOW_MIN_WIDTH, WINDOW_MIN_HEIGHT)
    parent.show()
    overlay = ProfileConfirmOverlay(
        labels, parent, confirm_role="danger", toggle_label="Оставить ленту подключённой", toggle_checked=True
    )
    overlay.open()
    _settle_open_animation(overlay)
    try:
        # The long name grew the message beyond its floor (not clipped in the box)...
        assert overlay._message_label.minimumHeight() > 58
        # ...and the panel, danger CTA and toggle still fit the window.
        assert _panel_fits(overlay, parent)
        assert _inside_panel(overlay._confirm_button, overlay._panel)
    finally:
        overlay.close_overlay()
        parent.deleteLater()
        app.processEvents()


def test_color_picker_fits_and_scrolls_at_minimum_window() -> None:
    from PySide6.QtGui import QColor
    from PySide6.QtWidgets import QApplication, QWidget

    from app.widgets.color_picker_overlay import COLOR_PLANE_HEIGHT, PANEL_HEIGHT_WITH_HISTORY, ColorPickerOverlay

    labels = {
        "hex": "HEX", "red": "Красный", "green": "Зелёный", "blue": "Синий",
        "recent": "Недавние", "cancel": "Отмена", "ok": "ОК",
    }
    history = [{"r": 255, "g": 0, "b": 0}, {"r": 0, "g": 255, "b": 0}, {"r": 0, "g": 0, "b": 255}]
    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    parent.resize(WINDOW_MIN_WIDTH, WINDOW_MIN_HEIGHT)
    parent.show()
    picker = ColorPickerOverlay("Выбор цвета", QColor(120, 80, 200), labels, history, parent)
    picker.open()
    _settle_open_animation(picker)
    try:
        # Panel fits; pinned OK/Cancel stay inside it; the middle controls scroll.
        assert _panel_fits(picker, parent)
        assert _inside_panel(picker._close_button, picker._panel)
        assert _inside_panel(picker._ok_button, picker._panel)
        assert _inside_panel(picker._cancel_button, picker._panel)
        assert picker._scroll.verticalScrollBar().maximum() > 0
        assert picker._scroll.horizontalScrollBar().maximum() == 0
        # The colour plane keeps its full precision height.
        assert picker.color_plane.height() == COLOR_PLANE_HEIGHT
        # Growing the window restores the preferred (with-history) height.
        parent.resize(1320, 860)
        picker._fit_to_parent()
        app.processEvents()
        assert picker._panel.maximumHeight() == PANEL_HEIGHT_WITH_HISTORY
        assert picker._scroll.verticalScrollBar().maximum() == 0
    finally:
        picker.reject()
        parent.deleteLater()
        app.processEvents()


def test_confirm_overlay_scrolls_overlong_message_and_recomputes_on_resize() -> None:
    from PySide6.QtWidgets import QApplication, QWidget

    from app.widgets.profile_action_overlay import ProfileConfirmOverlay

    # Long enough that it overflows the tiny window by a wide margin, yet still
    # fits a deliberately tall window — so the fit/overflow verdict can never be
    # borderline (font metrics vary a little with theme/language left by earlier
    # tests, which must not flip this result).
    huge = "Очень длинное имя профиля пользователя " * 30
    labels = {
        "title": "Удалить профиль?",
        "message": f"Профиль «{huge}» будет удалён навсегда.",
        "cancel": "Отмена",
        "confirm": "Удалить",
    }
    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    parent.resize(1320, 1400)  # start large enough that the whole message fits
    parent.show()
    overlay = ProfileConfirmOverlay(labels, parent, confirm_role="danger")
    overlay.open()
    _settle_open_animation(overlay)
    scrollbar = overlay._message_scroll.verticalScrollBar()
    try:
        # Large window: the whole message fits, no scrollbar.
        assert scrollbar.maximum() == 0

        # Shrink to the minimum: the message scrolls (not clipped) and the panel
        # + danger CTA still fit the window. The overlay's resizeEvent re-fits the
        # message; the base eventFilter drives this from the parent on a real
        # window, which we emulate deterministically with setGeometry here.
        parent.resize(WINDOW_MIN_WIDTH, WINDOW_MIN_HEIGHT)
        overlay.setGeometry(parent.rect())
        app.processEvents()
        assert scrollbar.maximum() > 0
        assert _panel_fits(overlay, parent)
        assert _inside_panel(overlay._confirm_button, overlay._panel)

        # Grow again: the scrollbar disappears — the message is shown in full.
        parent.resize(1320, 1400)
        overlay.setGeometry(parent.rect())
        app.processEvents()
        assert scrollbar.maximum() == 0
    finally:
        overlay.close_overlay()
        parent.deleteLater()
        app.processEvents()


def test_short_confirm_message_is_centred_between_title_and_actions() -> None:
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QApplication, QWidget

    from app.widgets.profile_action_overlay import ProfileConfirmOverlay

    labels = {
        "title": "Удалить сцену",
        "message": "Сцена «hhh» будет удалена.",
        "cancel": "Отмена",
        "confirm": "Удалить",
    }
    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    parent.resize(WINDOW_MIN_WIDTH, WINDOW_MIN_HEIGHT)
    parent.show()
    overlay = ProfileConfirmOverlay(labels, parent, confirm_role="danger")
    overlay.open()
    _settle_open_animation(overlay)
    try:
        title_bottom = overlay._title_label.mapTo(
            overlay._panel,
            QPoint(0, overlay._title_label.height()),
        ).y()
        message_top = overlay._message_scroll.mapTo(overlay._panel, QPoint()).y()
        message_bottom = overlay._message_scroll.mapTo(
            overlay._panel,
            QPoint(0, overlay._message_scroll.height()),
        ).y()
        actions_top = overlay._cancel_button.mapTo(overlay._panel, QPoint()).y()
        assert abs((message_top - title_bottom) - (actions_top - message_bottom)) < 6
    finally:
        overlay.close_overlay()
        parent.deleteLater()
        app.processEvents()
