"""Small secrets kept in the settings file, encrypted for this Windows user.

A password for an MQTT broker has to be remembered, and a settings file is
plain JSON that gets copied into support threads and backups. So it is stored
encrypted with Windows' Data Protection API: only the same user on the same
machine can read it back. Anywhere else (another PC, a restored copy) it comes
back empty, and the person types it again — which is the right failure.

Qt-free; uses crypt32 through ctypes, so no extra dependency.
"""

from __future__ import annotations

import base64
import ctypes
import sys
from ctypes import wintypes

# Ties a blob to LumaBLE: another program running as the same user cannot hand
# one of its own DPAPI blobs to LumaBLE, or read LumaBLE's without knowing this.
_ENTROPY = b"LumaBLE secret v1"
_PREFIX = "dpapi:"
_UI_FORBIDDEN = 0x01  # CRYPTPROTECT_UI_FORBIDDEN: never show a prompt


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _blob(data: bytes) -> tuple[_Blob, ctypes.Array]:
    buffer = ctypes.create_string_buffer(data, len(data))
    return _Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))), buffer


def _crypt(function_name: str, data: bytes) -> bytes | None:
    if sys.platform != "win32":
        return None
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    source, _keep = _blob(data)
    entropy, _keep_entropy = _blob(_ENTROPY)
    result = _Blob()
    # Both calls take the same arguments: data in, description, entropy,
    # reserved, prompt, flags, data out.
    function = getattr(crypt32, function_name)
    ok = function(ctypes.byref(source), None, ctypes.byref(entropy), None, None, _UI_FORBIDDEN, ctypes.byref(result))
    if not ok:
        return None
    try:
        return ctypes.string_at(result.pbData, result.cbData)
    finally:
        kernel32.LocalFree(result.pbData)


def protect(secret: str) -> str:
    """``secret`` encrypted for this user, as text for the settings file; "" if
    it is empty or cannot be protected (never the secret itself)."""
    if not secret:
        return ""
    sealed = _crypt("CryptProtectData", secret.encode("utf-8"))
    return _PREFIX + base64.b64encode(sealed).decode("ascii") if sealed else ""


def reveal(stored: str) -> str:
    """The secret back, or "" if ``stored`` is empty, damaged, or was sealed by
    another user or machine."""
    text = str(stored or "")
    if not text.startswith(_PREFIX):
        return ""
    try:
        sealed = base64.b64decode(text[len(_PREFIX):], validate=True)
    except (ValueError, TypeError):
        return ""
    opened = _crypt("CryptUnprotectData", sealed)
    if opened is None:
        return ""
    try:
        return opened.decode("utf-8")
    except UnicodeDecodeError:
        return ""
