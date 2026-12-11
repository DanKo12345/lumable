from __future__ import annotations

from app.ble_drivers import detect_scan_driver, get_driver_by_id
from app.ble_drivers.base import LedBleDriver
from app.ble_drivers.zengge_mini_rgb import ZenggeMiniRGBDriver
from app.known_signatures import KnownDevice, identify_record
from app.scan_snapshot import AdvertisementRecord


def classify_advertisement(record: AdvertisementRecord) -> tuple[LedBleDriver | None, KnownDevice | None]:
    """Recommend a protocol from a scan without opening a connection or writing."""
    known = identify_record(record)
    if known is None:
        return detect_scan_driver(record.name, record.service_uuids), None
    # Model-level evidence outranks UUIDs shared by incompatible generations.
    if ZenggeMiniRGBDriver.matches_advertisement(record):
        return get_driver_by_id(ZenggeMiniRGBDriver.id), known
    return None, known
