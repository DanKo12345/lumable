from __future__ import annotations

import re
from typing import Any

from app.app_info import APP_VERSION
from app.ble_drivers import get_driver_by_id
from app.ble_drivers.govee_ble import govee_model
from app.known_signatures import identify_record
from app.scan_choices import normalize_address
from app.scan_snapshot import ScanSnapshot

_UUID = re.compile(r"(?:[a-f0-9]{4}|[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12})")
_PROPERTIES = frozenset({"read", "write", "write-without-response", "notify", "indicate"})
_RESULTS = frozenset({"unverified", "colour_changed", "no_change", "colour_check_unavailable"})


def build_strip_check_report(
    snapshot: ScanSnapshot,
    address: str,
    *,
    connected: dict[str, Any],
    outcome: str = "unverified",
    method: str = "",
) -> dict[str, Any] | None:
    """Keep useful discovery evidence, never device names, addresses or raw BLE data."""
    target = normalize_address(address)
    if not target:
        return None
    advert = next((row for row in snapshot.records if normalize_address(row.address) == target), None)
    inspection = next(
        (row for row in reversed(snapshot.inspections) if normalize_address(row.address) == target), None
    )
    active = normalize_address((connected.get("device") or {}).get("address")) == target
    if advert is None and inspection is None and not active:
        return None

    addresses = {
        re.sub(r"[:-]", "", normalize_address(value)).lower()
        for value in (target, *(row.address for row in snapshot.records))
    }

    def public_uuid(value: str) -> str:
        uuid = str(value).strip().lower()
        compact = uuid.replace("-", "")
        if not _UUID.fullmatch(uuid) or any(len(mac) == 12 and mac in compact for mac in addresses):
            return ""
        return uuid

    def properties(values) -> list[str]:
        return sorted(_PROPERTIES.intersection(str(value).lower() for value in values))

    services = []
    if inspection is not None and not inspection.error:
        for item in inspection.services:
            uuid = public_uuid(item.uuid)
            if uuid:
                services.append({
                    "uuid": uuid,
                    "characteristics": [
                        {"uuid": char_uuid, "properties": properties(char.properties)}
                        for char in item.characteristics
                        if (char_uuid := public_uuid(char.uuid))
                    ],
                })
    known = identify_record(advert) if advert is not None else None
    model = known.key if known is not None else (
        govee_model(advert.name if advert is not None else "")
        or govee_model(inspection.name if inspection is not None else "")
        or (govee_model((connected.get("device") or {}).get("name")) if active else None)
    )
    write = (connected.get("write") or {}) if active else {}
    driver = get_driver_by_id((connected.get("driver") or {}).get("id")) if active else None
    return {
        "version": "lumable.controller-check.v1",
        "app_version": APP_VERSION,
        "model": model or "",
        "driver": driver.id if driver is not None else "",
        "advertised_services": sorted({uuid for value in (advert.service_uuids if advert else ())
                                       if (uuid := public_uuid(value))}),
        "manufacturer_ids": sorted(advert.manufacturer_data) if advert is not None else [],
        "services": services,
        "inspection": ("unavailable" if inspection.error else "read") if inspection is not None else "not_run",
        "write": {"uuid": public_uuid(write.get("selected_uuid", "")),
                  "properties": properties(write.get("selected_properties") or ())} if write else None,
        "colour": outcome if outcome in _RESULTS else "unverified",
        "colour_check_method": method if method in {"timed_colour", "user_manual"} else "not_run",
    }
