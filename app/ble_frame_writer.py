from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable


class LatestFrameWriter:
    """One running write and one replaceable pending frame for a BLE link."""

    def __init__(self) -> None:
        self._task: asyncio.Task[None] | None = None
        self._pending: Callable[[], Awaitable[None]] | None = None
        self._retired = False

    def offer(self, write: Callable[[], Awaitable[None]]) -> None:
        if self._retired:
            return
        self._pending = write
        if self._task is None:
            self._task = asyncio.create_task(self._run())

    def busy(self) -> bool:
        return self._task is not None

    def discard(self) -> None:
        self._pending = None

    def retire(self) -> None:
        self._retired = True
        self.discard()

    async def quiesce(self, timeout: float) -> bool:
        self.discard()
        if self._task is None:
            return True
        # A timed-out WinRT call is not a guarantee that the packet will not
        # arrive. Do not cancel the old write or follow it with a new one.
        done, _ = await asyncio.wait((self._task,), timeout=timeout)
        return bool(done)

    async def _run(self) -> None:
        try:
            while self._pending is not None:
                write, self._pending = self._pending, None
                await write()
        finally:
            self._task = None
