from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from app import storage
from app.main_layout import select_section
from app.main_window import MainWindow
from app.profile_actions import ProfileActions
from app.widgets.profile_art import profile_cover
from app.widgets.profile_list_delegate import ProfileListDelegate


def test_profile_click_loads_config_without_load_button(monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr("app.main_window.save_settings", lambda _settings: None)
    calls: list[str] = []
    monkeypatch.setattr(ProfileActions, "load_selected_profile", lambda _self: calls.append("loaded"))
    window = MainWindow()
    try:
        window._profile_actions.load_selected_profile = lambda: calls.append("loaded")
        item = window.profile_list.item(0)

        window.profile_list.itemClicked.emit(item)

        assert calls == ["loaded"]
        assert not hasattr(window, "load_profile_button")
    finally:
        window._ble.shutdown()
        window.close()
        app.processEvents()


def test_replacing_and_resetting_profiles_require_confirmation(gallery, monkeypatch):
    ui = gallery._profile_actions
    overlays = []
    monkeypatch.setattr("app.profile_actions.ProfileConfirmOverlay.open", lambda overlay: overlays.append(overlay))
    ui._request_save("Evening")
    before = gallery._profiles[-1]["brightness"]
    gallery.brightness_slider.setValue(39 if before != 39 else 72)
    ui._request_save("evening")
    assert gallery._profiles[-1]["brightness"] == before
    overlays.pop().confirmed.emit()
    assert gallery._profiles[-1]["brightness"] == gallery.brightness_slider.value()
    ui.reset_profiles()
    assert gallery._profiles[-1]["name"] == "Evening"
    overlays.pop().confirmed.emit()
    assert gallery._profiles == storage.default_profiles()


def test_config_header_uses_compact_actions(monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr("app.main_window.save_settings", lambda _settings: None)
    window = MainWindow()
    try:
        assert window.import_profiles_button.toolTip() == window._tr("configs.import_tooltip")
        assert window.export_profiles_button.toolTip() == window._tr("configs.export_tooltip")
        assert window.configs_menu_button.toolTip() == window._tr("configs.menu")
        assert window.import_profiles_button.accessibleName() == window._tr("configs.import_tooltip")
        assert window.export_profiles_button.accessibleName() == window._tr("configs.export_tooltip")
        assert window.configs_menu_button.accessibleName() == window._tr("configs.menu")
        assert window.reset_profiles_action.text() == window._tr("configs.menu_reset")
    finally:
        window._ble.shutdown()
        window.close()
        app.processEvents()


@pytest.fixture
def gallery(monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr("app.main_window.save_settings", lambda _settings: None)
    window = MainWindow()
    window.resize(1320, 860)
    window.show()
    select_section(window, "profiles")
    for _ in range(6):
        app.processEvents()
    try:
        yield window
    finally:
        window.profile_list.menu.close()
        window._ble.shutdown()
        window.close()
        app.processEvents()


@pytest.mark.parametrize(("width", "columns"), [(1320, 3), (860, 2)])
def test_gallery_fits_and_scrolls_to_the_last_profile(gallery, width, columns):
    gallery.resize(width, 860)
    view = gallery.profile_list
    for _ in range(6):
        QApplication.processEvents()
    assert gallery._studio_header.isVisible()
    assert not gallery.preview.isVisible()
    assert gallery.body_scroll.horizontalScrollBar().maximum() == 0
    assert view.horizontalScrollBar().maximum() == 0
    for control in (view.tabs, gallery.save_profile_button, gallery.configs_menu_button):
        rect = control.rect().translated(control.mapTo(gallery.configs_card, control.rect().topLeft()))
        assert gallery.configs_card.rect().contains(rect)
    rects = [view.visualItemRect(view.item(i)) for i in range(view.count())]
    assert rects[0].top() == rects[columns - 1].top() < rects[columns].top()
    assert view.viewport().rect().contains(rects[columns * 3 - 1])
    last = view.item(view.count() - 1)
    view.scrollToItem(last)
    assert view.viewport().rect().contains(view.visualItemRect(last))


def test_menu_does_not_apply_and_keyboard_applies_once(gallery, monkeypatch):
    view = gallery.profile_list
    calls = []
    actions = gallery._profile_actions
    monkeypatch.setattr(actions, "apply_profile_payload", lambda p, **kw: calls.append(p["name"]))
    rect = view.visualItemRect(view.item(0))
    QTest.mouseClick(view.viewport(), Qt.LeftButton, pos=rect.center())
    assert calls == [gallery._profiles[0]["name"]]
    second = view.visualItemRect(view.item(1))
    point = ProfileListDelegate.action_rect(second).center().toPoint()
    QTest.mouseClick(view.viewport(), Qt.LeftButton, pos=point)
    assert view.menu.isVisible() and view.currentRow() == 1
    view.menu.close()
    assert len(calls) == 1 and view.applied_name == calls[0]
    QTest.keyClick(view, Qt.Key_Return)
    assert calls == [p["name"] for p in gallery._profiles[:2]]
    view.tabs.setCurrentIndex(1)
    assert view.currentItem() is None
    assert len(calls) == 2


def test_new_profile_and_rename_survive_real_qt_item_copies(gallery):
    view = gallery.profile_list
    view.tabs.setCurrentIndex(2)
    gallery.save_profile_button.click()
    field = gallery._profile_actions._rename_overlay.name_input
    field.setText("Work")
    QTest.keyClick(field, Qt.Key_Return)
    QApplication.processEvents()
    assert view.tabs.currentIndex() == 1
    assert view.currentItem().text() == "Work"
    assert not view.currentItem().isHidden()
    assert all(view.item(i).isHidden() for i in range(view.count() - 1))
    QTest.keyClick(view, Qt.Key_F2)
    field = gallery._profile_actions._rename_overlay.name_input
    field.setText("Study")
    QTest.keyClick(field, Qt.Key_Return)
    QApplication.processEvents()
    assert storage.load_profiles()[-1]["name"] == "Study"
    assert view.item(view.count() - 1).text() == "Study"
    view.tabs.setCurrentIndex(0)
    assert not any(view.item(i).isHidden() for i in range(view.count()))


def test_mine_tab_keeps_three_columns_when_scrollbar_disappears(gallery):
    view = gallery.profile_list
    profiles = gallery._profiles
    profiles.extend(dict(profiles[0], preset_key="", name=f"Desk {i}") for i in range(6))
    gallery._refresh_profiles()
    view.tabs.setCurrentIndex(1)
    for _ in range(6):
        QApplication.processEvents()
    assert view.visualItemRect(view.item(view.count() - 4)).top() == 0
    assert view.verticalScrollBar().maximum() == 0


def test_covers_are_stable_across_names_and_distinct_for_effects(gallery):
    p = gallery._profiles[0]
    original = profile_cover(p, "")
    custom = dict(p, name="Test", preset_key="")
    assert original.cacheKey() == profile_cover(custom, "").cacheKey()
    for color in (0, 255):
        custom["color"] = dict.fromkeys("rgb", color)
        cover = profile_cover(custom, "").toImage()
        assert cover != original.toImage()
        assert len({cover.pixel(260, y) for y in range(cover.height())}) > 10
    fade = profile_cover(dict(p, effect_code=6), "fade_red")
    spectrum = profile_cover(dict(p, effect_code=4), "fade_spectrum")
    assert fade.toImage() != spectrum.toImage() != original.toImage()


def test_delete_config_requires_confirmation(monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr("app.main_window.save_settings", lambda _settings: None)
    window = MainWindow()
    calls: list[str] = []
    overlays = []

    def fake_open(self):
        overlays.append(self)

    try:
        window.profile_list.setCurrentRow(0)
        window._profile_controller.delete_selected_profile = lambda *_args: calls.append("deleted")

        monkeypatch.setattr("app.profile_actions.ProfileConfirmOverlay.open", fake_open)
        window._profile_actions.delete_selected_profile()
        assert calls == []

        overlays[-1].confirmed.emit()
        assert calls == ["deleted"]
    finally:
        window._ble.shutdown()
        window.close()
        app.processEvents()
