from __future__ import annotations

from contextlib import contextmanager
from threading import Event

from app import crash_logging, storage
from app.automation.file_lock import file_lock
from app.settings_writer import SettingsWriter


def test_busy_file_leaves_ui_free_and_latest_changes_preserve_automation_power():
    settings = storage.load_settings()
    storage.save_settings(settings)
    writer = SettingsWriter(storage.SETTINGS_PATH)
    with file_lock(storage._settings_lock_path(), timeout=0) as locked:
        assert locked
        writer.submit({"motion_mode": "reduced"}, last_state={"brightness": 70})
        writer.submit({"motion_mode": "full", "theme_mode": "light"})
        # This is what an automation would have committed before giving up the lock.
        storage._write_json(storage.SETTINGS_PATH, {
            **settings, "last_state": {**settings["last_state"], "power": False},
        })
        assert writer.busy()
    assert writer.wait(3)
    result = storage.load_settings()
    assert result["motion_mode"] == "full"
    assert result["theme_mode"] == "light"
    assert result["last_state"]["power"] is False
    assert result["last_state"]["brightness"] == 70


def test_pending_preferences_coalesce_without_borrowing_widget_owned_data(monkeypatch):
    entered, finish = Event(), Event()
    commits = []

    def store(mutate, *, path):
        if not entered.is_set():
            entered.set()
            assert finish.wait(3)
        values = {}
        mutate(values)
        commits.append(values)

    monkeypatch.setattr(storage, "update_settings", store)
    writer = SettingsWriter(storage.SETTINGS_PATH)
    writer.submit({"theme_mode": "dark"})
    assert entered.wait(2)
    writer.submit({"motion_mode": "full"})
    pref = {"colors": {"a": [1, 2, 3]}}
    writer.submit({"motion_mode": "reduced", "music": pref})
    pref["colors"]["a"][0] = 9
    finish.set()
    assert writer.wait(3)
    assert commits == [
        {"theme_mode": "dark"},
        {"motion_mode": "reduced", "music": {"colors": {"a": [1, 2, 3]}}},
    ]


def test_write_waiting_for_lock_does_not_replace_restored_settings(monkeypatch):
    settings = storage.load_settings()
    settings["theme_mode"] = "dark"
    storage.save_settings(settings)

    @contextmanager
    def restore_before_acquire(path, *, timeout):
        replacement = dict(settings, theme_mode="light")
        storage._write_json(storage.SETTINGS_PATH, replacement)
        monkeypatch.setattr(storage, "_writes_frozen", True)
        yield True

    monkeypatch.setattr(storage, "file_lock", restore_before_acquire)
    writer = SettingsWriter(storage.SETTINGS_PATH)
    writer.submit({"theme_mode": "auto"}, closing=True)
    assert writer.wait(3)
    assert storage._read_json(storage.SETTINGS_PATH, {})["theme_mode"] == "light"


def test_background_failure_is_reported_and_writer_can_accept_another_change(monkeypatch):
    recorded = []
    real_update = storage.update_settings

    def disk_full(mutate, *, path):
        raise OSError("disk full")

    monkeypatch.setattr(storage, "update_settings", disk_full)
    monkeypatch.setattr(crash_logging, "write_current_exception", lambda *, context: recorded.append(context))
    writer = SettingsWriter(storage.SETTINGS_PATH)
    writer.submit({"theme_mode": "light"}, closing=True)
    assert writer.wait(3)
    assert recorded == ["close_save_settings"]
    monkeypatch.setattr(storage, "update_settings", real_update)
    writer.submit({"theme_mode": "light"})
    assert writer.wait(3)
    assert storage.load_settings()["theme_mode"] == "light"
