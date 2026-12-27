# ArrayReader — resistive sensor array readout for Windows

English · [简体中文](README.zh-CN.md)

**ArrayReader** reads passive resistive sensor arrays and shows them as a live heatmap on Windows. The board reports resistance (R16); the desktop app can convert resistance to pressure when a matching sensor calibration curve is supplied. It is built around the **L1 V1-mini 12 × 12** readout board and also has offline SIM profiles for development.

![ArrayReader main window: 12 × 12 resistance heatmap, selected-point reading and status bar (simulated data)](docs/images/arrayreader-main-zh-CN.png)

## Download

The current release is **ArrayReader 1.2.1** (Windows x64, 2026-12-27). The previous 1.2.0 release remains available unchanged. Go to [all releases](https://github.com/hachimi-auv/ArrayReader/releases) or [the latest release](https://github.com/hachimi-auv/ArrayReader/releases/latest).

| Download | What it is | Size (bytes) |
|---|---|---:|
| [ArrayReader-1.2.1-win-x64-setup.exe](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.2.1/ArrayReader-1.2.1-win-x64-setup.exe) | Windows x64 installer (Simplified Chinese / English wizard); recommended for most users | 51,880,018 |
| [ArrayReader-1.2.1-win-x64.zip](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.2.1/ArrayReader-1.2.1-win-x64.zip) | Portable Windows x64 package. Extract the whole archive and keep `_internal` next to `ArrayReader.exe` | 75,351,475 |
| [SHA256SUMS.txt](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.2.1/SHA256SUMS.txt) | Checksums for the installer, ZIP, package EXE and attached release notes and running guides | 735 |
| [fw-L1-V1-mini-v1.0.1 release](https://github.com/hachimi-auv/ArrayReader/releases/tag/fw-L1-V1-mini-v1.0.1) | L1 V1-mini firmware 1.0.1 candidate: `firmware.bin` (56,128 bytes) and `firmware.hex` (157,963 bytes) | — |

The release also attaches the Chinese and English release notes and running guides as `RELEASE_NOTES.*.md` and `RUNNING_GUIDE.*.md` (ASCII asset names).

Checksums for the main downloads:

- installer: `5e2539c616eca5f9d8c699c42079a51a08ba2e538bb0064e804b78deca87d27d`
- portable ZIP: `bcb1ac0c7d3f8b65f159ecd4293bd11336771ea450a089a6b6d98e1f9f0f0832`
- `ArrayReader.exe` inside the package: `9dd75adb21b65b5b9679da26ac1764c6d862d22a68994864194a9e3e0ef0b8b6`

The packages are not code-signed. Windows may show a SmartScreen warning; verify the SHA-256 before running. The installer was compiled but has not been installed, upgraded or uninstalled on a clean machine. The portable archive is the fallback if you prefer not to run an installer.

## Changes in 1.2.1

- Simulated pressure now advances by real elapsed time since START instead of the frame index, so 500 Hz and 10 Hz share the same sample phase and resistance/pressure at the same absolute time. With the 500 Hz reference step kept (2 ms = 0.035), adjacent 10 Hz frames change more (the maintainer check measured a mean resistance change about 31.81× that of adjacent 500 Hz frames).
- All 11 left-rail buttons carry icon names and are recoloured from the theme text colour, so dark themes use light icons and light themes use dark icons in all six themes.
- Unified Segoe UI / Microsoft YaHei UI 13 px typography, 28 px top action buttons and 24 px combo/edit/spin controls (offscreen measurements); input borders are derived from the theme, hover/focus uses the accent colour; disabled controls use solid neutral borders and the blue tree focus outline is removed.
- The installer no longer inherits previous task selections (`UsePreviousTasks=no`); the desktop-shortcut task stays unchecked by default. Protocol 1.0, recording format, firmware update state machine and component/software update logic are unchanged; no new firmware is included.

## What it is for

- Reads a **12 × 12 passive resistive sensor array** (12 row leads, 12 column leads) through the L1 V1-mini board and draws a heatmap, selected-point values and time series.
- Records, replays and exports data (raw frames, index, temperature events, matrix and point CSV).
- Imports a sensor calibration curve and estimates pressure from resistance only when the curve matches the sensor; uncalibrated points stay visibly uncalibrated.
- Shows MCU die temperature separately from sensor temperature (L1 V1-mini: MCU die temperature only; sensor temperature is not equipped).
- **Software update centre**: signed catalogues from a local file or HTTPS, Stable (default) and voluntary Beta channels, semantic-version/platform/protocol filtering, explicit user download and no automatic installation. Production update sources and production trust are not configured; networking is off by default.
- **Extensions centre**: built-in L1 V1-mini and SIM support resources work offline; signed `.arboard` packages can be imported offline, verified for signature/digests/compatibility, updated, rolled back, disabled or restored to built-in. Acquisition locks the running version, and a staged version is enabled only by explicit user confirmation.
- Firmware centre with a signed-catalogue workflow, download verification and a simulator; it does not perform real L1 firmware writes.
- Same window, same program: 简体中文 and English switch at runtime; six themes; command palette and offline help; SMIL brand artwork and a fixed multi-size application icon.
- Offline SIM profiles (24 × 40, 32 × 32, 100 × 100 and small test fixtures) let you try the interface without a board.

## Quick start

1. Download the installer or the portable ZIP from the release table above. For the ZIP, extract the whole `ArrayReader-1.2.1-win-x64` folder; do not take out a bare EXE.
2. Start `ArrayReader.exe`. On first start choose 简体中文 or English on the welcome page. You can change it later from Settings → Language or Ctrl+Shift+P → Language / 语言.
3. No hardware? Use the demo / simulated profiles: the app can show a generated matrix and record/replay offline.
4. With the L1 V1-mini board, read the [L1 V1-mini quick start card](10_用户手册/02_L1_V1-mini_快速使用.md) ([English](10_用户手册/en-US/l1.md)) first. Check board ID and hardware revision before selecting firmware.
5. Need to run from source? Use Windows x64, CPython 3.13.15 and `01_通用上位机/源码/requirements.lock.txt`; then `python -B 01_通用上位机/源码/main.py`. The [source README](01_通用上位机/源码/README.en.md) has the details.

## Current hardware and compatibility

L1 V1-mini is a 12 × 12 board with 12 row leads and 12 column leads (24 ports), forward row-drive / column-receive only, with `ctia_adc` readout. Its firmware in this tree is 1.0.1 (`build_id dual01-1.0.1`, protocol 1.1). SIM boards (model 0xFF01) are virtual-only and for simulation/playback. Other boards or revisions are not registered by default and cannot be controlled. Signed external board-support packages are extension inputs, not additional officially supported hardware; they must match the reported board identity, protocol, mapping, firmware range and host, and do not enable real hardware writes.

See [board compatibility](docs/board-compatibility.md) for the table, rules and source-of-truth links (English).

## What is verified, and what is not

Verified in local source-level offline testing for 1.2.1:

- Feedback-fix 01 regression **3/3** (time-based simulation rate, six-theme rail icons and control sizing, installer task default); C contract suite **65/65** (software 29, component 22, update service 12, firmware 2) plus 6 additional checks (valid cache, old-sequence retention, real-time wave rate, version 1.2.1, versioned Beta filename, built-in catalogue); update/extension source suites: software 16/16, components 7/7, integration 4/4, 02 core 5/5, 02 UI 12/12, 03 rework 8/8 and 04 rework 4/4.
- Retained regressions: bilingual core 13/13, state 6/6, rework 23/23, validator 16/16, paths 13/13, themes 12/12, binding 6/6 and branding 21/21; 1,239 message pairs and 10 help-page pairs; 260 docstrings and 560 comment blocks checked; 19 installer static checks; self-check 10/10 in zh-CN and 10/10 in en-US.
- Simulated two-board recording for 60 s (500 Hz + 10 Hz) across 12 rounds of update, theme and language operations: 30,171 + 603 frames, zero gaps and zero bad CRCs; the offscreen geometry matrix passed all 288 combinations (6 themes × 2 languages × 3 sizes × 4 scale factors × 2 test files).
- Package 1.2.1: the freshly extracted `ArrayReader.exe` reports `ArrayReader 1.2.1 (2026-12-27) protocol 1.0` and is 6,659,882 bytes (SHA-256 `9dd75adb21b65b5b9679da26ac1764c6d862d22a68994864194a9e3e0ef0b8b6`); self-check passes 10/10 in both languages; all 337 ZIP entries pass CRC and use the `ArrayReader-1.2.1-win-x64/` prefix; the installer reports ProductVersion 1.2.1 and is unsigned.
- Firmware 1.0.1: core 328 tests and scan-flow 76 tests passed; 67-frame trace (30 host requests, 37 responses, 37 cases); BIN/HEX are unchanged before and after bilingual comments. Build success is not hardware validation.

Not verified: real L1 hardware, USB/UART transport, physical hot-plug, measurement accuracy or long-term stability; actual installer install/upgrade/uninstall or SmartScreen behaviour; visually checking the additional-tasks page in the real wizard; mixed-DPI on real displays; macOS/Linux/arm64; real HTTPS catalogue/certificate/redirect handling, a production update source or production signing; component updates on real hardware; an installed copy updating to 1.2.1 through an online catalogue. Known open issues: H03, H04 (host), F06, F07 (firmware).

**Firmware caution:** 1.0.1 is an offline-verified candidate. The board-side write path is disabled (`hardware_writes=false`, no update capability declared). Do not flash raw BIN/HEX or change BOOT options on a working board; a maintainer must use the board-specific SWD procedure. Read [firmware README](03_板卡/L1/V1-mini/固件/README.md) ([English](03_板卡/L1/V1-mini/固件/README.en.md)) before use.

## Documentation

- [Software user guide](10_用户手册/01_软件使用说明.md) ([English](10_用户手册/en-US/software.md))
- [L1 V1-mini quick start card](10_用户手册/02_L1_V1-mini_快速使用.md) ([English](10_用户手册/en-US/l1.md))
- [Installation, update and recovery notes](docs/install-update.md)
- [Board compatibility](docs/board-compatibility.md)
- [Firmware README](03_板卡/L1/V1-mini/固件/README.md) ([English](03_板卡/L1/V1-mini/固件/README.en.md))
- [Change log](CHANGELOG.md) · [Sharing notes](docs/share.md)

## Repository layout

| Path | Contents |
|---|---|
| `01_通用上位机/源码/` | Windows desktop source (Python 3.13 / PySide6 6.12): protocol, acquisition, recording, calibration, software update/extension centres, firmware centre, tests and installer source |
| `01_通用上位机/主题/` | Six theme JSON files |
| `03_板卡/L1/V1-mini/固件/` | L1 V1-mini firmware 1.0.1 candidate source, tests and bilingual docs |
| `09_发布/板端/L1/V1-mini/1.0.1/` | Tracked candidate `firmware.bin` and `firmware.hex` |
| `10_用户手册/` | Chinese help pages, English pages in `en-US/`, and `帮助索引.json` |
| `SCH/`, `PCB/` | Empty placeholder directories (`.gitkeep`); no hardware design files are included |

## Keywords / 搜索关键词

resistive sensor array · passive sensor matrix · 12 × 12 array · sensor readout · data acquisition · resistance heatmap · pressure mapping · 无源电阻传感器阵列 · 电阻阵列 · 阵列读出 · 压力分布 · 数据采集 · 温度遥测 · Windows 上位机 · L1 V1-mini · STM32H743 · PySide6 · 中英双语

## Access and licence

This repository is public: anyone can view the source and download the releases. No project open-source licence has been selected. See [LICENSE-ArrayReader.txt](01_通用上位机/源码/assets/licenses/LICENSE-ArrayReader.txt) and [THIRD_PARTY_NOTICES.txt](01_通用上位机/源码/assets/licenses/THIRD_PARTY_NOTICES.txt); third-party components remain under their own licences.
