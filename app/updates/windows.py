"""Small Win32 boundary. Only the authenticated Inno installer requests UAC."""

from __future__ import annotations

import ctypes as c
import os
from collections.abc import Iterator
from contextlib import contextmanager
from ctypes import wintypes as w
from pathlib import Path
from typing import BinaryIO


def _function(dll, name, result, *args):
    func = getattr(c.WinDLL(dll, use_last_error=True), name)
    func.argtypes = args
    func.restype = result
    return func


def _close(handle):
    _function("kernel32", "CloseHandle", w.BOOL, w.HANDLE)(handle)


def wait(handle, timeout: int) -> None:
    result = _function("kernel32", "WaitForSingleObject", w.DWORD, w.HANDLE, w.DWORD)(handle, timeout)
    if result != 0:
        raise TimeoutError("Process has not exited")


@contextmanager
def parent_process(pid: int) -> Iterator[tuple[int, Path]]:
    query_limited = 0x1000
    synchronize = 0x100000
    handle = _function("kernel32", "OpenProcess", w.HANDLE, w.DWORD, w.BOOL, w.DWORD)(
        query_limited | synchronize, False, pid
    )
    if not handle:
        raise c.WinError(c.get_last_error())
    try:
        path = c.create_unicode_buffer(32768)
        size = w.DWORD(len(path))
        query = _function("kernel32", "QueryFullProcessImageNameW", w.BOOL,
                          w.HANDLE, w.DWORD, w.LPWSTR, c.POINTER(w.DWORD))
        if not query(handle, 0, path, c.byref(size)):
            raise c.WinError(c.get_last_error())
        yield handle, Path(path.value).resolve()
    finally:
        _close(handle)


def locked_file(path: Path) -> BinaryIO:
    """Deny replacement and writes from verification through installation."""
    import msvcrt

    create = _function("kernel32", "CreateFileW", w.HANDLE, w.LPCWSTR, w.DWORD, w.DWORD,
                       w.LPVOID, w.DWORD, w.DWORD, w.HANDLE)
    # GENERIC_READ, FILE_SHARE_READ, OPEN_EXISTING
    handle = create(str(path), 0x80000000, 1, None, 3, 0, None)
    if handle == w.HANDLE(-1).value:
        raise c.WinError(c.get_last_error())
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    except OSError:
        _close(handle)
        raise
    return os.fdopen(fd, "rb")


class _ExecuteInfo(c.Structure):
    _fields_ = [
        ("cbSize", w.DWORD), ("fMask", w.ULONG), ("hwnd", w.HWND),
        ("lpVerb", w.LPCWSTR), ("lpFile", w.LPCWSTR), ("lpParameters", w.LPCWSTR),
        ("lpDirectory", w.LPCWSTR), ("nShow", c.c_int), ("hInstApp", w.HINSTANCE),
        ("lpIDList", w.LPVOID), ("lpClass", w.LPCWSTR), ("hkeyClass", w.HKEY),
        ("dwHotKey", w.DWORD), ("hIcon", w.HANDLE), ("hProcess", w.HANDLE),
    ]


def run_setup(path: Path) -> None:
    info = _ExecuteInfo()
    info.cbSize = c.sizeof(info)
    info.fMask = 0x40 | 0x100  # SEE_MASK_NOCLOSEPROCESS | SEE_MASK_NOASYNC
    info.lpVerb = "runas"
    info.lpFile = str(path)
    info.lpDirectory = str(path.parent)
    info.lpParameters = "/SP- /SILENT /NORESTART /NOCLOSEAPPLICATIONS /NORESTARTAPPLICATIONS"
    info.nShow = 1
    execute = _function("shell32", "ShellExecuteExW", w.BOOL, c.POINTER(_ExecuteInfo))
    if not execute(c.byref(info)) or not info.hProcess:
        raise c.WinError(c.get_last_error())
    try:
        wait(info.hProcess, 0xFFFFFFFF)
        code = w.DWORD()
        status = _function("kernel32", "GetExitCodeProcess", w.BOOL, w.HANDLE, c.POINTER(w.DWORD))
        if not status(info.hProcess, c.byref(code)) or code.value:
            raise OSError("Installer failed")
    finally:
        _close(info.hProcess)
