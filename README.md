<p align="center">
  <img src="app/assets/icon.png" width="96" alt="LumaBLE app icon">
</p>

<h1 align="center">LumaBLE</h1>

<p align="center">
  <b>Make Bluetooth LED strips follow your screen, music and daily routines on Windows. No hub required.</b>
</p>

<p align="center">
  <a href="https://github.com/DanKo12345/lumable/releases">
    <img alt="Download LumaBLE 0.4.7 beta for Windows" src="https://img.shields.io/badge/Download_for_Windows-0.4.7_beta-2f78d4?style=for-the-badge&logo=windows11&logoColor=white">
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

Bluetooth LED strips such as **ELK-BLEDOM**, **Triones** / Happy Lighting, **Magic Home**,
**BanlanX SP61x / SP62x**, and **Govee H617A** often come with just a phone app. LumaBLE gives them a
real Windows application: the strip follows what is on your screen, reacts to whatever the PC is
playing, and switches scenes by itself when you open a game.

No hub, no bridge, no account. The controller you already own, driven from the desktop.

![Screen and music preview in LumaBLE](docs/images/lumable-screen-preview-0.4.4-dark.png)

*Screen + music preview. The colours shown here are illustrative; no strip or audio device was connected.*

> LumaBLE is currently in beta. Controller protocols vary between manufacturers, so please attach a
> diagnostics report when requesting support for a new model.

## Highlights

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

## Inside The App

### Music reaction

![Music reaction and frequency meters in LumaBLE](docs/images/lumable-music-0.4.4-dark.png)

*Demonstration device and frequency levels in a temporary profile; no audio or Bluetooth connection was opened.*

### Automations

![Automation rules in LumaBLE](docs/images/lumable-automations-dark.png)

## Download And Start

1. Open the [Releases page](https://github.com/DanKo12345/lumable/releases).
2. Download `LumaBLE-Setup-<version>.exe` and run the installer.
3. Power on the LED controller and close any phone app currently connected to it.
4. Open LumaBLE, click the connection status and scan for the controller.

The current Windows beta is not code-signed, so Microsoft Defender SmartScreen may show an
"Unknown publisher" warning. Release files are built from this repository and published on GitHub.

## Free And Pro

Core controller discovery and light control are free. Pro unlocks screen sync, music sync, the full
effect library, DIY effects, import/export, unlimited profiles, custom quick modes, MQTT for Home
Assistant and schedules that run while LumaBLE is closed. Hardware compatibility is never restricted
to Pro.

## Supported Controllers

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

## Build From Source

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

## App Data

Application data is stored through `platformdirs`. On Windows this is normally:

```text
%APPDATA%\LumaBLE
```

Custom translation JSON files can be placed in `%APPDATA%\LumaBLE\i18n`.

## Reporting Issues

Use the matching GitHub form for a
[bug, feature request or unsupported controller](https://github.com/DanKo12345/lumable/issues/new/choose).
For BLE problems, scan once and then open **Settings → Diagnostics → Export diagnostics**. Attach the
exported `.txt` report to the issue; it contains the controller details needed to investigate protocol
support.

Author: `dollza`

Current release: `0.4.7 beta`
