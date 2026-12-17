<p align="center">
  <img src="app/assets/icon.png" width="96" alt="LumaBLE app icon">
</p>

<h1 align="center">LumaBLE</h1>

<p align="center">
  <b>Bluetooth lighting for Windows. In sync with your screen, music and routines.</b>
</p>

<p align="center">
  <a href="https://github.com/DanKo12345/lumable/releases/tag/v0.5.0-beta">
    <img alt="Download LumaBLE 0.5.0 beta for Windows" src="https://img.shields.io/badge/Download_for_Windows-0.5.0_beta-2f78d4?style=for-the-badge&logo=windows11&logoColor=white">
  </a>
</p>

<p align="center">
  <a href="#supported-controllers">Supported controllers</a>
  &nbsp;&middot;&nbsp;
  <a href="https://github.com/DanKo12345/lumable/issues/new/choose">Report a problem</a>
</p>

<p align="center">
  <sub>
    Read in:
    <a href="README.ru.md">Русский</a> &nbsp;·&nbsp;
    <a href="README.es.md">Español</a> &nbsp;·&nbsp;
    <a href="README.zh.md">中文</a>
  </sub>
</p>

Set the colour from your PC, let a strip follow the screen or react to music, and save
the lighting you come back to. LumaBLE connects directly over Bluetooth. No hub required.

Works with [supported controllers](#supported-controllers) including Govee H617A, ELK-BLEDOM,
BanlanX, Triones and Magic Home BLE.

[![The redesigned LumaBLE colour controls and sidebar](docs/images/lumable-color-0.5.0.png)](docs/images/lumable-color-0.5.0.png)

*The new colour workspace in 0.5.0. Power and brightness stay in the sidebar, whichever page is open.*

[Watch the 0.5.0 redesign](docs/releases/0.5.0-before-after.md) · [Changelog](CHANGELOG.md)

> LumaBLE is currently in beta. Controller protocols vary between manufacturers, so please attach a
> diagnostics report when requesting support for a new model.

## Light your way

- **Check my strip**: inspect one controller and save a report without Bluetooth addresses
  or nearby devices. On a connected Govee H617A, you can also check for a visible colour change.
- **Direct light control** — RGB, brightness, colour temperature, power and a HEX/HSV picker.
- **Scenes and effects** — reusable scenes, quick modes, controller effects and app-rendered animations.
- **Screen + music** — keep the screen's colour while music adds brightness and stronger beat pulses.
- **Screen or audio sync** — use either source on its own whenever the combined mode is not needed.
- **Automations** — react to time, foreground apps, idle time, strip connection and Windows lock or sleep.
- **Windows shortcuts** — use tray actions and optional global hotkeys without opening the main window.
- **Background schedules** — Pro power rules can run through Windows even while LumaBLE is closed.
- **Local API** — pair a phone on the same network and control lights from a mobile browser.
- **Home Assistant** — with Pro, the strip appears in Home Assistant as a light through MQTT discovery.
- **State read back** — on controllers that can say, LumaBLE shows what the strip is actually showing,
  including changes made with its remote or the maker's app.
- **Portable backup** — move scenes, rules, groups and settings without exporting device addresses or secrets.
- **Diagnostics** — export controller, protocol and BLE details without digging through log files.
- **Accessible desktop UI** — keyboard navigation, reduced-motion support, light and dark themes.
- **Four interface languages** — English, Russian, Spanish and Chinese, detected on first launch.

## A closer look

### Follow the screen

![Screen and music preview in LumaBLE](docs/images/lumable-ambient-0.5.0.png)

*The screen sets the colour; music adds a pulse.*

### See your music

![Music reaction and frequency meters in LumaBLE](docs/images/lumable-music-0.5.0.png)

*Demonstration device and frequency levels in a temporary profile; no audio or Bluetooth connection was opened.*

### Set the routine

![Automation rules in LumaBLE](docs/images/lumable-automations-0.5.0.png)

### Settings in light mode

![LumaBLE settings in the light theme](docs/images/lumable-settings-0.5.0-light.png)

## Get started on Windows

1. Open the [0.5.0 beta release](https://github.com/DanKo12345/lumable/releases/tag/v0.5.0-beta).
2. Run `LumaBLE-Setup-0.5.0.exe`, or extract the complete portable ZIP and open `LumaBLE.exe`.
3. Power on the LED controller and close any phone app currently connected to it.
4. Open LumaBLE, click the connection status and scan for the controller.

Coming from 0.4.7 or earlier? Install 0.5.0 manually once. For the portable edition, extract the complete ZIP into a new folder, including `LumaBLE.portable`. From 0.5.0, LumaBLE can download and install subsequent signed releases in the app.

The current Windows beta is not code-signed, so Microsoft Defender SmartScreen may show an
"Unknown publisher" warning. Release files are built from this repository and published on GitHub.

## Free and Pro

Core controller discovery and light control are free. Pro unlocks screen sync, music sync, the full
effect library, DIY effects, import/export, unlimited profiles, custom quick modes, MQTT for Home
Assistant and schedules that run while LumaBLE is closed. Hardware compatibility is never restricted
to Pro.

## Supported controllers

- BLEDOM / ELK-BLEDOM compatible controllers.
- Govee H617A over Bluetooth: whole-strip colour, brightness, 34 built-in scenes and 14 DIY patterns
  that run on the strip. Its state is read back.
- Magic Home / MagicLight BLE controllers.
- BanlanX SP61x / SP62x BLE controllers.
- Triones / Happy Lighting compatible BLE controllers.

### Experimental

Written from published protocol notes and not yet tried on the hardware. LumaBLE marks them as
experimental; a report of what works and what does not is very welcome.

- ELK-BLEDOB, ELK-BLEDOM0E, ELK-BLEDDM, ELK-LAMPL, ELK-BULB, MELK, JACKYLED, XROCKER and LEDBLE, each
  with its own command bytes.
- Other Govee H6xxx lights over Bluetooth: power, brightness and whole-strip colour.
- Zengge LEDnetWF Mini RGB (legacy product 0x33, protocol versions 5 and 6): power,
  whole-strip colour and brightness. Scan first so LumaBLE can verify the model.
- Reading back the state of Triones and Magic Home controllers, and the white LED of those that
  report one (RGBW or RGB/W).

### Recognised, control not yet supported

- **BanlanX SP630E** — LumaBLE identifies it from its advertisement, but does not send it commands.
  The command protocol has not been verified against real hardware yet. Select it and use
  **Check my strip** for a read-only inspection, then **Save strip report** and attach it to
  [issue #2](https://github.com/DanKo12345/lumable/issues/2).
- **Other Zengge LEDnetWF models**: LumaBLE recognises the family but does not send commands.

### Reporting a controller LumaBLE does not know

Scan, select the controller, then choose **Check my strip** and **Save strip report**.
For a more detailed scan, use **Diagnostics → BLE scan report**. That file records what every nearby device
broadcast — including devices filtered out of the visible list, which is where an unrecognised
controller ends up. It can contain technical identifiers inside the advertised payloads, so have a
look before posting it publicly.

Support depends on the protocol advertised by the controller, not only the product name. If a model
is missing, use the
[Unsupported controller form](https://github.com/DanKo12345/lumable/issues/new?template=unsupported_controller.yml).

## Build from source

LumaBLE targets Python 3.11 on Windows.
See the [architecture map](docs/architecture.md) for the UI, settings, and Bluetooth paths.

```powershell
py -3.11 -m venv .venv311
.\.venv311\Scripts\python.exe -m pip install -r requirements.txt
.\run_app.bat
```

Developer tools:

```powershell
.\.venv311\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv311\Scripts\python.exe -m pytest
.\.venv311\Scripts\python.exe -m ruff check .
```

## App data

Application data is stored through `platformdirs`. On Windows this is normally:

```text
%APPDATA%\LumaBLE
```

Custom translation JSON files can be placed in `%APPDATA%\LumaBLE\i18n`.

## Report a problem

Use the matching GitHub form for a
[bug, feature request or unsupported controller](https://github.com/DanKo12345/lumable/issues/new/choose).
For BLE problems, scan once and then open **Settings → Diagnostics → Export diagnostics**. Attach the
exported `.txt` report to the issue; it contains the controller details needed to investigate protocol
support.

Author: `dollza`

Current release: `0.5.0 beta`.
