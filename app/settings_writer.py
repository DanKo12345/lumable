from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from threading import Event, Lock, Thread
from typing import Any

from app import crash_logging, storage


class SettingsWriter:
    """Write the window's changed fields, in order, without holding the GUI."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = Lock()
        self._idle = Event()
        self._idle.set()
        self._values: dict[str, Any] = {}
        self._last_state: dict[str, Any] = {}
        self._close_pending = False

    def submit(
        self, values: dict[str, Any], *, last_state: dict[str, Any] | None = None, closing: bool = False
    ) -> None:
        if "last_state" in values:
            raise ValueError("Submit runtime state by field, not as a settings snapshot")
        values, state = deepcopy((values, last_state or {}))
        with self._lock:
            self._values.update(values)
            self._last_state.update(state)
            self._close_pending |= closing
            if self._idle.is_set():
                self._idle.clear()
                try:
                    Thread(target=self._run, name="LumaBLE-settings", daemon=True).start()
                except RuntimeError:
                    self._idle.set()
                    raise

    def busy(self) -> bool:
        return not self._idle.is_set()

    def wait(self, timeout: float) -> bool:
        return self._idle.wait(timeout)

    def _run(self) -> None:
        while True:
            with self._lock:
                if not self._values and not self._last_state:
                    self._close_pending = False
                    self._idle.set()
                    return
                values, last_state = self._values, self._last_state
                closing = self._close_pending
                self._values, self._last_state = {}, {}
                self._close_pending = False

            try:
                self._write(values, last_state)
            except Exception:
                try:
                    crash_logging.write_current_exception(
                        context="close_save_settings" if closing else "settings_background_save"
                    )
                except OSError:
                    # A full or unwritable disk can prevent writing the error too.
                    pass

    def _write(self, values: dict[str, Any], last_state: dict[str, Any]) -> None:
        def apply(settings: dict[str, Any]) -> None:
            settings.update(values)
            if last_state:
                settings.setdefault("last_state", {}).update(last_state)

        storage.update_settings(apply, path=self._path)
