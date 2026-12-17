from __future__ import annotations

import shutil
import stat
import tempfile
from collections.abc import Callable
from pathlib import Path, PureWindowsPath
from typing import BinaryIO
from zipfile import ZipFile

from app.updates.manifest import EXE, PORTABLE

MAX_EXPANDED = 768 * 1024**2


class RestartUnconfirmed(OSError):
    """The replacement process might still be using the new files."""


def _valid_part(part: str) -> bool:
    return (
        bool(part)
        and not part.endswith((".", " "))
        and not PureWindowsPath(part).is_reserved()
        and not any(c in '<>:"\\|?*' or ord(c) < 32 for c in part)
    )


def unpack(file: BinaryIO, stage: Path) -> None:
    seen = set()
    expanded = 0
    with ZipFile(file) as archive:
        if len(archive.infolist()) > 20000:
            raise ValueError("Too many entries")
        for entry in archive.infolist():
            name = entry.orig_filename.removesuffix("/")
            parts = name.split("/")
            if (
                name.casefold() in seen
                or not all(_valid_part(p) for p in parts)
                or (name not in {EXE, PORTABLE} and parts[0] != "_internal")
                or stat.S_ISLNK(entry.external_attr >> 16)
                or entry.external_attr & stat.FILE_ATTRIBUTE_REPARSE_POINT
            ):
                raise ValueError("Unexpected ZIP entry")
            seen.add(name.casefold())
            expanded += entry.file_size
            if expanded > MAX_EXPANDED:
                raise ValueError("Expanded package too large")
            if entry.is_dir():
                continue
            dest = stage.joinpath(*parts)
            dest.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(entry) as source, dest.open("xb") as out:
                shutil.copyfileobj(source, out)
    if not (stage / PORTABLE).is_file() or not (stage / "_internal").is_dir() or not (stage / EXE).stat().st_size:
        raise ValueError("Incomplete portable package")


def replace_portable(root: Path, file: BinaryIO, restart: Callable[[], None]) -> None:
    """Stage on the same volume. Touch only the two PyInstaller-owned paths."""
    for name in (EXE, "_internal", PORTABLE):
        path = root / name
        if path.resolve(strict=True) != path.absolute():
            raise ValueError("Redirected installation")
    work = Path(tempfile.mkdtemp(dir=root, prefix=".lumable-swap-"))
    stage = work / "new"
    backup = work / "previous"
    moves: list[tuple[Path, Path]] = []

    def move(src: Path, dst: Path):
        src.rename(dst)
        moves.append((src, dst))

    try:
        stage.mkdir()
        backup.mkdir()
        unpack(file, stage)
        move(root / EXE, backup / EXE)
        move(root / "_internal", backup / "_internal")
        move(stage / "_internal", root / "_internal")
        move(stage / EXE, root / EXE)
        restart()
    except RestartUnconfirmed:
        # The replacement might still be alive. Leave the backup for recovery.
        raise
    except Exception:
        # If rollback itself fails (e.g. a file is locked), leave the backup
        # on disk for recovery. Never clean it in a finally block.
        for src, dst in reversed(moves):
            dst.rename(src)
        shutil.rmtree(work, ignore_errors=True)
        raise
    shutil.rmtree(work, ignore_errors=True)
