from __future__ import annotations

import hashlib
import shutil
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from threading import Event
from time import monotonic
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, build_opener

from app.app_info import APP_RELEASES_URL
from app.updates.manifest import EXE, MANIFEST, MAX_MANIFEST, authenticate, release_names


class Cancelled(Exception):
    pass


class ReleaseRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urlsplit(newurl)
        if parsed.scheme != "https" or parsed.netloc not in {"github.com", "release-assets.githubusercontent.com"}:
            raise ValueError("Unexpected release redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(folder: Path, version: str, kind: str, cancel: Event, progress: Callable[[int], None]) -> None:
    release_names(version)
    base = f"{APP_RELEASES_URL}/download/v{version}/"
    opener = build_opener(ReleaseRedirect())
    deadline = monotonic() + 600

    def check():
        if cancel.is_set():
            raise Cancelled
        if monotonic() > deadline:
            raise TimeoutError

    check()
    with opener.open(base + MANIFEST, timeout=15) as response:
        raw = response.read(MAX_MANIFEST + 1)
    package = authenticate(raw, version, kind)
    (folder / MANIFEST).write_bytes(raw)
    check()
    digest = hashlib.sha256()
    total = 0
    last = -1
    with opener.open(base + package.name, timeout=15) as response, (folder / package.name).open("xb") as file:
        while chunk := response.read(128 * 1024):
            check()
            total += len(chunk)
            if total > package.size:
                raise ValueError("Oversized download")
            digest.update(chunk)
            file.write(chunk)
            percent = total * 100 // package.size
            if last != percent:
                progress(percent)
                last = percent
    check()
    if total != package.size or digest.hexdigest() != package.sha256:
        raise ValueError("Corrupt download")


def prepare(version: str, kind: str, cancel: Event, progress: Callable[[int], None]) -> Path:
    folder = Path(tempfile.mkdtemp(prefix="LumaBLE-update-"))
    try:
        fetch(folder, version, kind, cancel, progress)
        # A frozen onedir process locks its own runtime. Run a private copy
        # outside the target, never a helper supplied by the download.
        root = Path(sys.executable).parent
        worker = folder / "worker"
        if worker.is_relative_to(root / "_internal"):
            raise ValueError("Unsafe temporary directory")
        worker.mkdir()
        shutil.copyfile(root / EXE, worker / EXE)

        def copy(source, destination):
            if cancel.is_set():
                raise Cancelled
            return shutil.copyfile(source, destination)

        shutil.copytree(root / "_internal", worker / "_internal", copy_function=copy)
        return folder
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise
