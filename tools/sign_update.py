"""Run as python -m tools.sign_update. Never package this module."""

import argparse
import getpass
import hashlib
import json
import os
import time
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.secret_store import protect, reveal
from app.updates.manifest import DOMAIN, MANIFEST, MAX_PACKAGE, PUBLIC_KEY, release_names


def sign(key: Ed25519PrivateKey, version: str, folder: Path) -> bytes:
    packages = {}
    for name in release_names(version).values():
        path = folder / name
        size = path.stat().st_size
        if not 0 < size <= MAX_PACKAGE:
            raise ValueError(f"Bad package size: {name}")
        with path.open("rb") as stream:
            packages[name] = {"size": size, "sha256": hashlib.file_digest(stream, "sha256").hexdigest()}
    body = json.dumps({"version": version, "packages": packages, "expires": int(time.time()) + 365 * 86400}).encode()
    return key.sign(DOMAIN + body) + body


def main():
    parser = argparse.ArgumentParser()
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("init")
    actions.add_parser("public")
    actions.add_parser("backup").add_argument("path", type=Path)
    release = actions.add_parser("sign")
    release.add_argument("version")
    release.add_argument("folder", type=Path)
    args = parser.parse_args()
    secret = Path(os.environ["LOCALAPPDATA"]) / "LumaBLE-Release" / "update-v1.dpapi"
    if args.action == "init":
        if PUBLIC_KEY:
            raise SystemExit("Key already pinned")
        sealed = protect(Ed25519PrivateKey.generate().private_bytes_raw().hex())
        if not sealed:
            raise SystemExit("DPAPI unavailable")
        secret.parent.mkdir(exist_ok=True)
        with secret.open("x", encoding="ascii") as output:
            output.write(sealed)
    key = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(reveal(secret.read_text("ascii"))))
    public = key.public_key().public_bytes_raw()
    if args.action in {"init", "public"}:
        print(public.hex())
        return
    if public != PUBLIC_KEY:
        raise SystemExit("Release key mismatch")
    if args.action == "backup":
        password = getpass.getpass("Backup password: ")
        if len(password) < 16 or password != getpass.getpass("Repeat password: "):
            raise SystemExit("Use a matching password of at least 16 characters")
        pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.BestAvailableEncryption(password.encode()))
        with args.path.open("xb") as output:
            output.write(pem)
        return
    signed = sign(key, args.version, args.folder)
    with (args.folder / MANIFEST).open("xb") as output:
        output.write(signed)


if __name__ == "__main__":
    main()
