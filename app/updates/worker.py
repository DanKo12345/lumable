"""Run from a private copy of the current application, never from the ZIP."""

from __future__ import annotations

import ctypes
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from app.updates import windows
from app.updates.manifest import EXE, MANIFEST, MAX_MANIFEST, authenticate, distribution
from app.updates.portable import RestartUnconfirmed, replace_portable

_TOKEN = "LUMABLE_UPDATE_SESSION"


def _session(name: str) -> Path:
    if not re.fullmatch(r"LumaBLE-update-[a-z0-9_]{8}", name):
        raise ValueError("Invalid update session")
    path = Path(tempfile.gettempdir()).resolve() / name
    if path.resolve(strict=True) != path:
        raise ValueError("Redirected update session")
    return path


def confirm_start() -> None:
    name = os.environ.pop(_TOKEN, "")
    if not name or not getattr(sys, "frozen", False):
        return
    try:
        folder = _session(name)
        (folder / "started").touch(exist_ok=False)
    except (OSError, ValueError):
        return

    def cleanup():
        # The worker's runtime can only be removed once it has exited.
        for _ in range(10):
            time.sleep(3)
            try:
                shutil.rmtree(folder)
                return
            except OSError:
                continue

    threading.Thread(target=cleanup, daemon=True).start()


def _restart(root: Path, folder: Path) -> None:
    started = folder / "started"
    started.unlink(missing_ok=True)
    process = subprocess.Popen(
        [str(root / EXE)], cwd=root, env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1", _TOKEN: folder.name}
    )
    for _ in range(300):
        if started.exists():
            return
        if process.poll() is not None:
            raise OSError("Startup failed")
        time.sleep(0.1)
    if started.exists():
        return
    if process.poll() is None:
        try:
            process.terminate()
            process.wait(timeout=5)
        except (OSError, subprocess.TimeoutExpired) as exc:
            if process.poll() is None:
                raise RestartUnconfirmed("Replacement still running; backup retained") from exc
    raise OSError("Startup not confirmed")


def _same_build(image: Path, helper: Path) -> bool:
    with image.open("rb") as a, helper.open("rb") as b:
        return hashlib.file_digest(a, "sha256").digest() == hashlib.file_digest(b, "sha256").digest()


def _apply(root: Path, folder: Path, version: str, kind: str) -> None:
    with (folder / MANIFEST).open("rb") as stream:
        package = authenticate(stream.read(MAX_MANIFEST + 1), version, kind)
    path = folder / package.name
    if path.resolve(strict=True) != path:
        raise ValueError("Redirected package")
    with windows.locked_file(path) as file:
        package.verify(file)
        if kind == "portable":
            replace_portable(root, file, lambda: _restart(root, folder))
        else:
            windows.run_setup(path)
            _restart(root, folder)


def run(pid: int, version: str, kind: str, failure: str) -> int:
    helper = Path(sys.executable).resolve()
    folder = _session(helper.parent.parent.name)
    if helper != folder / "worker" / EXE or kind not in {"portable", "setup"}:
        return 1
    with windows.parent_process(pid) as (handle, image):
        root = image.parent
        if image.name != EXE or root == helper.parent or distribution(root) != kind or not _same_build(image, helper):
            return 1
        (folder / "ready").touch(exist_ok=False)
        windows.wait(handle, 90000)
    if not (folder / "commit").exists() or distribution(root) != kind or not _same_build(image, helper):
        return 1
    # Undo the frozen runtime DLL search path before launching external processes.
    ctypes.windll.kernel32.SetDllDirectoryW(None)
    try:
        _apply(root, folder, version, kind)
    except Exception:
        ctypes.windll.user32.MessageBoxW(None, failure, "LumaBLE", 0x10)
        if image.is_file() and _same_build(image, helper):
            _restart(root, folder)
        return 1
    return 0
