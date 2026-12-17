from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from app.app_info import APP_UPDATE_PRERELEASES, APP_VERSION
from app.updates.version import is_newer_version

PUBLIC_KEY = bytes.fromhex("a9c27b8d17f84be4b85d9a7dd0dbe636a86d6df6313a2808c1df185190c5c90f")
MANIFEST = "LumaBLE-update.v1"
DOMAIN = b"LumaBLE Windows x64 update v1\0"
MAX_MANIFEST = 8192
MAX_PACKAGE = 256 * 1024**2
PORTABLE = "LumaBLE.portable"
EXE = "LumaBLE.exe"


def release_names(version: str) -> dict[str, str]:
    if not re.fullmatch(r"[0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,5}(-beta)?", version):
        raise ValueError("Invalid release tag")
    return {
        "setup": f"LumaBLE-Setup-{version.removesuffix('-beta')}.exe",
        "portable": f"LumaBLE-{version}-windows.zip",
    }


@dataclass(frozen=True)
class Package:
    name: str
    size: int
    sha256: str

    def verify(self, file: BinaryIO) -> None:
        if file.seek(0, 2) != self.size:
            raise ValueError("Wrong length")
        file.seek(0)
        if hashlib.file_digest(file, "sha256").hexdigest() != self.sha256:
            raise ValueError("Invalid package digest")
        file.seek(0)


def authenticate(raw: bytes, version: str, kind: str) -> Package:
    if not 64 < len(raw) <= MAX_MANIFEST:
        raise ValueError("Invalid manifest size")
    signature, body = raw[:64], raw[64:]
    Ed25519PublicKey.from_public_bytes(PUBLIC_KEY).verify(signature, DOMAIN + body)
    data = json.loads(body)
    names = release_names(version)
    if data["version"] != version or not is_newer_version(version, APP_VERSION):
        raise ValueError("Wrong target version")
    if version.endswith("-beta") and not APP_UPDATE_PRERELEASES:
        raise ValueError("Beta not allowed")
    if type(data["expires"]) is not int or data["expires"] <= time.time():
        raise ValueError("Expired release")
    name = names[kind]
    record = data["packages"][name]
    size = record["size"]
    if type(size) is not int or not 0 < size <= MAX_PACKAGE or not re.fullmatch("[0-9a-f]{64}", record["sha256"]):
        raise ValueError("Invalid package metadata")
    return Package(name, size, record["sha256"])


def installed_directory() -> Path | None:
    import winreg

    key = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\{9F04E5C5-2B4B-43E4-A0E8-2CB916B0E8E8}_is1"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as handle:
            location = winreg.QueryValueEx(handle, "InstallLocation")[0]
            return Path(location).resolve() if location else None
    except FileNotFoundError:
        return None


def distribution(root: Path) -> str | None:
    try:
        installed = installed_directory() == root.resolve()
        marker = root / PORTABLE
        if not (root / EXE).is_file() or not (root / "_internal").is_dir():
            return None
        uninstall = any(root.glob("unins*.exe"))
        if installed and uninstall and not marker.exists():
            return "setup"
        if not installed and not uninstall and marker.is_file() and not marker.is_symlink():
            return "portable"
    except (OSError, ImportError):
        return None
    return None
