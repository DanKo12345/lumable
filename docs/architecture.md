# LumaBLE architecture

| Follow this path | Start here |
| --- | --- |
| What the user clicked and which strip is selected | `app/main_window.py`, `app/ble_event_handler.py`, `app/device_status_controller.py` |
| What a controller broadcasts and how we recognise it | `app/scan_observations.py`, `app/ble_discovery.py`, `app/known_signatures.py` |
| How a model encodes colours, effects and state | Its class in `app/ble_drivers/` |
| Connection, reconnect, writes and state readback | `app/ble.py` |
| An extra strip falls behind in screen or music sync | `app/ble_frame_writer.py` and `BleController._write_mirror_frame` |
| Screen, sound and the colours composed from them | `app/ambient_controller.py`, `app/music_controller.py`, `app/fusion_core.py` |
| Settings, backup and background automations | `app/settings_writer.py`, `app/storage.py`, `app/automation/` |

Qt owns widgets and the in-memory settings. The preference writer snapshots only
the fields a widget changed, then merges them into the on-disk settings inside
the shared file lock. It must not save a full window snapshot or silently undo
an automation's power change. Backup restore freezes later writes, including
ones that were already waiting for the lock.

The Bluetooth loop owns connections and GATT writes. The primary strip and
ordinary operations still use the existing command lock. Extra strips take live
RGB frames through one latest-frame slot per connection. Before an ordinary
write to one of those links, discard its queued frame and wait for the in-flight
write to finish. If it does not, do not start a second write on that link. This
does not yet make an extra strip independent of primary reconnect. A callback
posted while the primary is busy may publish a newer colour to the extra links
only while that same primary RGB write still owns the command lock.

Controller recognition is evidence, not proof of working commands. Keep
identification, protocol selection and confirmed colour results separate in
diagnostics.
