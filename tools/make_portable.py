"""Build the portable Windows download and check it with the installed updater."""

from __future__ import annotations

import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from app.app_info import APP_VERSION, APP_VERSION_STAGE
from app.updates.manifest import MAX_PACKAGE, PORTABLE, release_names
from app.updates.portable import unpack


def _files(root: Path) -> dict[str, Path]:
    return {path.relative_to(root).as_posix(): path for path in root.rglob("*") if path.is_file()}


def _digest(path: Path) -> bytes:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").digest()


def verify_portable(archive: Path, source: Path) -> None:
    if not 0 < archive.stat().st_size <= MAX_PACKAGE:
        raise ValueError("Invalid portable download size")
    with TemporaryDirectory() as tmp, archive.open("rb") as stream:
        extracted = Path(tmp)
        unpack(stream, extracted)
        expected = _files(source)
        actual = _files(extracted)
        if expected.keys() != actual.keys():
            raise ValueError("Portable archive does not match the build file list")
        for name, path in expected.items():
            if _digest(path) != _digest(actual[name]):
                raise ValueError(f"Portable file differs: {name}")


def build_portable(dist: Path) -> Path:
    version = APP_VERSION + ("-beta" if APP_VERSION_STAGE == "beta" else "")
    target = dist / "installer" / release_names(version)["portable"]
    source = dist / "LumaBLE"
    if not source.is_dir():
        raise FileNotFoundError(source)
    marker = source / PORTABLE
    if not marker.exists():
        marker.touch(exist_ok=False)
    if not marker.is_file() or marker.stat().st_size:
        raise ValueError("Invalid portable marker")
    target.parent.mkdir(parents=True, exist_ok=True)
    # Publish only a fully verified ZIP. Never replace an existing release file.
    with TemporaryDirectory(dir=target.parent) as tmp:
        candidate = Path(tmp) / target.name
        with ZipFile(candidate, "x", ZIP_DEFLATED) as archive:
            for name, path in sorted(_files(source).items()):
                archive.write(path, name)
        verify_portable(candidate, source)
        if target.exists():
            raise FileExistsError(target)
        candidate.rename(target)
    return target


if __name__ == "__main__":
    print(build_portable(Path("dist")))
