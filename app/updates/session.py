"""One update prompt. Only the GUI thread touches widgets or starts shutdown."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from queue import Empty, SimpleQueue
from time import monotonic

from PySide6.QtCore import QObject, QTimer

from app.updates.download import prepare
from app.updates.manifest import EXE, distribution


def current_distribution() -> str | None:
    if sys.platform == "win32" and getattr(sys, "frozen", False):
        return distribution(Path(sys.executable).parent)
    return None


def _download(version, kind, cancel, events):
    try:
        folder = prepare(version, kind, cancel, events.put)
    except Exception as error:
        events.put(type(error).__name__)
        return
    events.put(folder)


def _discard(folder: Path) -> None:
    threading.Thread(target=shutil.rmtree, args=(folder,), kwargs={"ignore_errors": True}, daemon=True).start()


class UpdateSession(QObject):
    def __init__(self, host, overlay, version: str, kind: str):
        super().__init__(host)
        self.host = host
        self.overlay = overlay
        self.version = version
        self.kind = kind
        self.folder: Path | None = None
        self.child = None
        self.deadline = 0.0
        self.timer = QTimer(self)
        self.timer.setInterval(75)
        self.timer.timeout.connect(self.poll)
        self.events = SimpleQueue()
        self.cancel = threading.Event()
        self.committed = False
        overlay.update_requested.connect(self.start)
        overlay.closed.connect(self.close)
        host.destroyed.connect(self.cancel.set)

    def start(self):
        if self.timer.isActive() or self.cancel.is_set():
            return
        if self.folder is None:
            self.overlay.transfer("downloading", 0)
            threading.Thread(target=_download, args=(self.version, self.kind, self.cancel, self.events),
                             daemon=True).start()
        else:
            self.overlay.transfer("installing")
            worker = self.folder / "worker"
            try:
                self.child = subprocess.Popen(
                    [str(worker / EXE), "--apply-update", str(os.getpid()), self.version, self.kind,
                     self.host._tr("updates.install_failed")],
                    cwd=worker, env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"},
                )
            except OSError as error:
                self._error(type(error).__name__)
                return
            self.deadline = monotonic() + 30
        self.timer.start()

    def poll(self):
        if self.child is not None:
            self._handoff()
            return
        while True:
            try:
                item = self.events.get_nowait()
            except Empty:
                return
            if isinstance(item, int):
                if not self.cancel.is_set():
                    self.overlay.transfer("downloading", item)
                continue
            self.timer.stop()
            if isinstance(item, Path):
                self.folder = item
            if self.cancel.is_set():
                self.close()
            elif self.folder is None:
                self._error(item)
            else:
                self.overlay.transfer("ready")
            return

    def _handoff(self):
        if self.child.poll() is not None or monotonic() > self.deadline:
            self._error("helper unavailable")
            return
        if not (self.folder / "ready").exists():
            return
        try:
            (self.folder / "commit").touch(exist_ok=False)
        except OSError:
            self._error("handoff failed")
            return
        self.committed = True
        self.timer.stop()
        self.host._force_quit_requested = True
        self.host.close()

    def _error(self, reason):
        self.timer.stop()
        self.host._log(f"{self.host._tr('updates.transfer_error')} ({reason})")
        if self.folder is not None:
            _discard(self.folder)
        self.child = None
        self.folder = None
        self.overlay.transfer("failed")

    def close(self):
        if self.committed:
            return
        self.cancel.set()
        if self.timer.isActive():
            return
        if self.folder is not None:
            _discard(self.folder)
            self.folder = None
        self.deleteLater()
