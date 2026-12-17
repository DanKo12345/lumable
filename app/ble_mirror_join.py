"""Pending extra-strip connections, owned exclusively by the BLE event loop."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from app.scan_choices import normalize_address

if TYPE_CHECKING:
    from app.ble import BleController


class MirrorJoins:
    def __init__(self) -> None:
        self._pending: dict[str, asyncio.Task] = {}
        # Avoid starting a scanner per saved strip. Neither the scanner nor
        # service discovery needs the lock that serializes light commands.
        self._discovery = asyncio.Lock()

    def cancel(self, address: str) -> None:
        task = self._pending.pop(normalize_address(address), None)
        if task is not None:
            task.cancel()

    def cancel_all(self) -> None:
        for address in tuple(self._pending):
            self.cancel(address)

    async def join(self, ble: BleController, address: str, primary) -> None:
        key = normalize_address(address)
        task = asyncio.current_task()
        if not key or key in self._pending or task is None:
            return

        def wanted() -> bool:
            return (
                self._pending.get(key) is task
                and not ble._shutdown_started
                and not ble._manual_disconnect_requested
                and primary is ble._client
                and ble._connection_is_open(primary)
                and normalize_address(ble._primary_address()) != key
                and all(normalize_address(c.address) != key for c in ble._mirror_connections)
            )

        self._pending[key] = task
        conn = None
        try:
            async with self._discovery:
                if not wanted():
                    return
                conn = await ble._establish_connection(address, ble._scan_driver_hints.get(address))

            async with ble._operation_lock:
                # The same address can now belong to a different session. Do
                # not publish a late result or send it any initial commands.
                if not wanted():
                    return
                if not ble._connection_is_open(conn.client):
                    raise RuntimeError("Extra strip disconnected during setup.")
                conn.driver.remember_brightness(ble._last_brightness)
                del self._pending[key]
                ble._mirror_connections.append(conn)
                joined, conn = conn, None  # the controller owns the link from here
                await ble._mirror_joined(joined)
        finally:
            if self._pending.get(key) is task:
                del self._pending[key]
            if conn is not None:
                try:
                    await asyncio.wait_for(conn.client.disconnect(), timeout=5)
                except Exception:
                    pass
