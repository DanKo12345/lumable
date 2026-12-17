# LumaBLE

面向 Windows 的桌面应用，用于控制 BLE RGB 灯带控制器。

LumaBLE 可以扫描附近受支持的蓝牙灯带控制器、连接设备、调整 RGB 颜色、亮度和电源、
应用内置效果、调整效果速度，并保存可重复使用的灯光配置。它还提供屏幕与音乐同步、
场景、自动化规则、本地 API、诊断以及浅色和深色主题。

作者：`dollza`

版本：`0.5.0 beta`。

可在 [Releases 页面](https://github.com/DanKo12345/lumable/releases/tag/v0.5.0-beta) 下载最新的 Windows 构建。

如果你使用的是 0.4.7 或更早的版本，请先手动安装 0.5.0。便携版请将整个 ZIP 解压到新文件夹，保留 `LumaBLE.portable`。从 0.5.0 开始，后续已签名的版本可在应用内下载和安装。

如果发现错误，或者控制器无法正常工作，请创建
[Issue](https://github.com/DanKo12345/lumable/issues)。

其他语言：

- [English](README.md)
- [Русский](README.ru.md)
- [Español](README.es.md)

![LumaBLE 新版颜色界面和侧栏灯带控制](docs/images/lumable-color-0.5.0.png)

*0.5.0 beta 界面。灯光颜色与连接状态仅供演示。*

[对比 0.4.7 和 0.5.0](docs/releases/0.5.0-before-after.md)

## 主要功能

- RGB、亮度、色温和电源控制。
- 场景、快捷模式、控制器效果和应用动画。
- “屏幕 + 音乐”模式：屏幕决定颜色，音乐根据节拍强弱改变亮度。
- 也可以单独使用屏幕同步或音乐同步。
- 按时间、前台应用、空闲时间、灯带连接和 Windows 状态触发自动化。
- 通过托盘快捷操作和可选的全局快捷键控制灯光。
- 安全备份场景、规则、分组和设置，不包含设备地址或密钥。
- **检查我的灯带**：仅保存所选控制器的报告，不包含蓝牙地址或附近的其他设备。连接 Govee H617A 后，还可检查灯带是否变色。
- Pro 电源计划可通过 Windows 在 LumaBLE 关闭时运行。
- 本地 API，可在同一网络中使用手机控制灯光。
- Home Assistant（Pro）：灯带会通过 MQTT discovery 自动作为灯出现在 Home Assistant 中。
- 状态回读：在支持的控制器上，LumaBLE 会显示灯带实际呈现的状态，包括用遥控器或厂商应用所做的更改。
- 为不受支持的控制器和 BLE 问题导出诊断信息。
- 键盘导航、减少动态效果和四种界面语言。

## 支持的控制器

- BLEDOM / ELK-BLEDOM 兼容控制器。
- Govee H617A（蓝牙）：整条灯带的颜色和亮度控制、34 种内置场景，以及 14 种由灯带自身播放的 DIY 图案。
  支持回读其状态。
- Magic Home / MagicLight BLE 控制器。
- BanlanX SP61x / SP62x BLE 控制器。
- Triones / Happy Lighting 兼容 BLE LED 控制器。

### 实验性支持

根据公开的协议说明编写，尚未在实际硬件上测试。LumaBLE 会将其标记为实验性；欢迎反馈哪些功能可用、哪些不可用。

- ELK-BLEDOB、ELK-BLEDOM0E、ELK-BLEDDM、ELK-LAMPL、ELK-BULB、MELK、JACKYLED、XROCKER 和 LEDBLE，
  各自使用自己的命令字节。
- 其他通过蓝牙连接的 Govee H6xxx 灯：电源、亮度和整条灯带的颜色。
- Zengge LEDnetWF Mini RGB（型号 0x33，协议版本 5 和 6）：电源、亮度和整条灯带的颜色。请先扫描以确认型号。
- 回读 Triones 和 Magic Home 控制器的状态，以及报告了白光通道（RGBW 或 RGB/W）的控制器的白光 LED。

### 可识别，暂不支持控制

- **BanlanX SP630E 和其他 Zengge LEDnetWF 型号**：LumaBLE 可识别这些控制器，但不会发送控制命令。

## 在 Windows 上开始使用

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

测试和发布构建工具：

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

## 启动

```powershell
.\run_app.bat
```

## 测试

```powershell
.\.venv311\Scripts\python.exe -m pytest
```

```powershell
.\.venv311\Scripts\python.exe -m ruff check .
```

## 应用数据

应用数据会通过 `platformdirs` 保存到标准的用户应用数据目录。
在 Windows 上通常是：

```text
%APPDATA%\LumaBLE
```

自定义翻译可以作为 JSON 文件放入：

```text
%APPDATA%\LumaBLE\i18n
```

项目中的 `data/` 文件夹只用于旧版开发配置和设置的首次迁移。
不要将它提交到仓库，也不要放进公开发布的源码压缩包。

## 报告问题

报告错误或不受支持的控制器时，请包含：

- Windows 版本。
- LumaBLE 版本。
- 应用中显示的控制器名称。
- 你尝试执行的操作。
- 实际发生的情况。
- 如果可以，请附上诊断报告。

导出诊断：

1. 打开 LumaBLE。
2. 打开设备诊断。
3. 点击 Copy diagnostics 或 Export diagnostics。
4. 将报告粘贴到 GitHub issue，或附上导出的 `.txt` 文件。
