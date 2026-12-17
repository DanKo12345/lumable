import io
import os
import subprocess
import sys
import threading
import zipfile
from pathlib import Path
from unittest.mock import Mock

import pytest
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.updates import download, manifest, portable, windows, worker
from app.updates.manifest import EXE, MANIFEST, PORTABLE, authenticate, distribution, release_names
from tools.make_portable import build_portable, verify_portable
from tools.sign_update import sign

VERSION = "9.0.0-beta"


def archive(extra=None):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as package:
        for path, content in {PORTABLE: b"", EXE: b"new", "_internal/new.dll": b"data", **(extra or {})}.items():
            package.writestr(path, content)
    # Windows ZipFile normalises backslashes on write. Preserve the malformed
    # entry in both the local header and the central directory.
    return stream.getvalue().replace(b"_internal/a/b", b"_internal/a\\b")


@pytest.fixture
def signed(tmp_path, monkeypatch):
    folder = tmp_path / "assets"
    folder.mkdir()
    key = Ed25519PrivateKey.generate()
    monkeypatch.setattr(manifest, "PUBLIC_KEY", key.public_key().public_bytes_raw())
    names = release_names(VERSION)
    (folder / names["setup"]).write_bytes(b"setup")
    (folder / names["portable"]).write_bytes(archive())
    (folder / MANIFEST).write_bytes(sign(key, VERSION, folder))
    return folder


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(manifest, "installed_directory", lambda: None)
    root = tmp_path / "portable"
    root.mkdir()
    (root / PORTABLE).touch()
    (root / EXE).write_bytes(b"old")
    (root / "_internal").mkdir()
    (root / "_internal/old.dll").touch()
    (root / "personal.txt").write_text("mine")
    return root


def test_release_packager_verifies_real_paths_and_contents(tmp_path):
    source = tmp_path / "LumaBLE"
    (source / "_internal/assets").mkdir(parents=True)
    (source / EXE).write_bytes(b"exe")
    icon = source / "_internal/assets/icon.png"
    icon.write_bytes(b"test")
    output = build_portable(tmp_path)
    with zipfile.ZipFile(output) as package:
        assert package.read(PORTABLE) == b""
        assert package.read("_internal/assets/icon.png") == b"test"
    icon.write_bytes(b"changed")
    with pytest.raises(ValueError, match="differs"):
        verify_portable(output, source)
    with pytest.raises(FileExistsError):
        build_portable(tmp_path)


def test_release_packager_rejects_bad_zip_and_leaves_no_download(tmp_path):
    source = tmp_path / "LumaBLE"
    source.mkdir()
    (source / EXE).write_bytes(b"exe")
    (source / "personal.txt").write_bytes(b"must not ship")
    with pytest.raises(ValueError, match="Unexpected ZIP entry"):
        build_portable(tmp_path)
    assert not list((tmp_path / "installer").glob("*.zip"))


def test_identify_distribution_without_guessing(root, monkeypatch):
    assert distribution(root) == "portable"
    (root / PORTABLE).unlink()
    assert distribution(root) is None
    (root / "unins000.exe").touch()
    assert distribution(root) is None
    monkeypatch.setattr(manifest, "installed_directory", lambda: root)
    assert distribution(root) == "setup"
    (root / PORTABLE).touch()
    assert distribution(root) is None


def test_signed_version_channel_and_expiry(signed, monkeypatch):
    raw = (signed / MANIFEST).read_bytes()
    with pytest.raises(InvalidSignature):
        authenticate(raw[:-1] + b"!", VERSION, "setup")
    with pytest.raises(ValueError):
        authenticate(raw, "9.0.1", "setup")
    with monkeypatch.context() as m:
        m.setattr(manifest, "APP_VERSION", "10.0.0")
        with pytest.raises(ValueError):
            authenticate(raw, VERSION, "setup")
    with monkeypatch.context() as m:
        m.setattr(manifest, "APP_UPDATE_PRERELEASES", False)
        with pytest.raises(ValueError):
            authenticate(raw, VERSION, "setup")
    monkeypatch.setattr(manifest.time, "time", lambda: 10**12)
    with pytest.raises(ValueError):
        authenticate(raw, VERSION, "setup")


@pytest.mark.parametrize("kind", ["portable", "setup"])
def test_fetch_selects_only_authenticated_asset(signed, tmp_path, monkeypatch, kind):
    seen = []

    class Local:
        def open(self, url, timeout):
            assert url.startswith(f"https://github.com/DanKo12345/lumable/releases/download/v{VERSION}/")
            seen.append(url.split("/")[-1])
            return (signed / seen[-1]).open("rb")

    monkeypatch.setattr(download, "build_opener", lambda *_: Local())
    progress = []
    cancel = threading.Event()
    name = release_names(VERSION)[kind]
    download.fetch(tmp_path, VERSION, kind, cancel, progress.append)
    assert seen == [MANIFEST, name]
    assert progress[-1] == 100
    with (tmp_path / name).open("rb") as stream:
        authenticate((tmp_path / MANIFEST).read_bytes(), VERSION, kind).verify(stream)
    (tmp_path / name).unlink()
    (signed / name).write_bytes(b"x" * (signed / name).stat().st_size)
    with pytest.raises(ValueError, match="Corrupt"):
        download.fetch(tmp_path, VERSION, kind, cancel, progress.append)
    (tmp_path / name).unlink()
    with pytest.raises(download.Cancelled):
        download.fetch(tmp_path, VERSION, kind, cancel, lambda _: cancel.set())
    cancel.clear()
    seen.clear()
    (signed / MANIFEST).write_bytes(b"!" * 128)
    with pytest.raises(InvalidSignature):
        download.fetch(tmp_path, VERSION, kind, cancel, progress.append)
    assert seen == [MANIFEST]


@pytest.mark.parametrize("url", ["http://github.com/a", "https://github.com.evil.example/a", "file:///x"])
def test_redirect_allowlist(url):
    with pytest.raises(ValueError):
        download.ReleaseRedirect().redirect_request(None, None, 302, "", {}, url)


@pytest.mark.parametrize("path", ["../a", "C:/bad", "user.txt", "_internal/../x", "_internal/x:ads",
                                  "_internal/CON", "_internal/NEW.dll", "_internal/a\\b", "_internal/dir./a"])
def test_unexpected_path_rejected_before_swap(root, path):
    with pytest.raises(ValueError):
        portable.replace_portable(root, io.BytesIO(archive({path: b"bad"})), lambda: pytest.fail("launched"))
    assert (root / EXE).read_bytes() == b"old"
    assert (root / "_internal/old.dll").exists()
    assert (root / "personal.txt").read_text() == "mine"


def test_swap_and_rollback(root):
    def failed_start():
        assert (root / EXE).read_bytes() == b"new"
        raise OSError("failed to start")

    with pytest.raises(OSError):
        portable.replace_portable(root, io.BytesIO(archive()), failed_start)
    assert (root / EXE).read_bytes() == b"old"
    assert (root / "_internal/old.dll").exists()
    portable.replace_portable(root, io.BytesIO(archive()), lambda: None)
    assert (root / EXE).read_bytes() == b"new"
    assert not (root / "_internal/old.dll").exists()
    assert (root / "personal.txt").read_text() == "mine"
    assert not list(root.glob(".lumable-swap-*"))


@pytest.mark.skipif(sys.platform != "win32", reason="Windows handle semantics")
def test_parent_and_package_handles(signed):
    with windows.parent_process(os.getpid()) as (handle, image):
        # A Windows venv launcher runs the base interpreter in a child.
        assert image in {Path(sys.executable).resolve(), Path(sys._base_executable).resolve()}
        with pytest.raises(TimeoutError):
            windows.wait(handle, 0)
    path = signed / release_names(VERSION)["setup"]
    with windows.locked_file(path) as locked:
        with pytest.raises(PermissionError):
            path.write_bytes(b"other")
        with pytest.raises(PermissionError):
            path.unlink()
        assert locked.read() == b"setup"


@pytest.mark.parametrize("kind", ["portable", "setup"])
def test_worker_rechecks_bytes_before_install(root, signed, monkeypatch, kind):
    events = []
    monkeypatch.setattr(windows, "run_setup", lambda path: events.append(path.name))
    monkeypatch.setattr(worker, "_restart", lambda *_: events.append("restart"))
    if sys.platform != "win32":
        monkeypatch.setattr(windows, "locked_file", lambda path: path.open("rb"))
    path = signed / release_names(VERSION)[kind]
    original = path.read_bytes()
    path.write_bytes(b"!" * len(original))
    with pytest.raises(ValueError):
        worker._apply(root, signed, VERSION, kind)
    assert not events
    assert (root / EXE).read_bytes() == b"old"
    path.write_bytes(original)
    worker._apply(root, signed, VERSION, kind)
    assert events == ([path.name, "restart"] if kind == "setup" else ["restart"])


@pytest.mark.parametrize("outcome", ["confirmed", "terminates", "still_running"])
def test_portable_backup_survives_until_restart_is_confirmed(root, signed, monkeypatch, outcome):
    child = Mock()
    child.poll.return_value = None
    if outcome == "still_running":
        child.wait.side_effect = subprocess.TimeoutExpired(EXE, 5)
    (signed / "started").touch()  # A marker from an earlier attempt is not an acknowledgement.

    def spawn(*args, **kwargs):
        backup, = root.glob(".lumable-swap-*/previous")
        assert (backup / EXE).read_bytes() == b"old"
        assert not (signed / "started").exists()
        if outcome == "confirmed":
            (signed / "started").touch()
        return child

    monkeypatch.setattr(worker.subprocess, "Popen", spawn)
    monkeypatch.setattr(worker.time, "sleep", lambda _: None)
    if sys.platform != "win32":
        monkeypatch.setattr(windows, "locked_file", lambda path: path.open("rb"))
    if outcome == "confirmed":
        worker._apply(root, signed, VERSION, "portable")
        assert (root / EXE).read_bytes() == b"new"
        child.terminate.assert_not_called()
    elif outcome == "terminates":
        with pytest.raises(OSError, match="Startup not confirmed"):
            worker._apply(root, signed, VERSION, "portable")
        assert (root / EXE).read_bytes() == b"old"
        assert (root / "_internal/old.dll").exists()
        child.terminate.assert_called_once()
        child.wait.assert_called_once_with(timeout=5)
    else:
        with pytest.raises(portable.RestartUnconfirmed):
            worker._apply(root, signed, VERSION, "portable")
        assert (root / EXE).read_bytes() == b"new"
        backup, = root.glob(".lumable-swap-*/previous")
        assert (backup / EXE).read_bytes() == b"old"
        assert (backup / "_internal/old.dll").exists()

    assert (root / "personal.txt").read_text() == "mine"
    if outcome != "still_running":
        assert not list(root.glob(".lumable-swap-*"))
