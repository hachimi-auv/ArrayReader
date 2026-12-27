# ArrayReader — resistive sensor array readout for Windows

English · [简体中文](README.zh-CN.md)

**ArrayReader** reads passive resistive sensor arrays and shows them as a live heatmap on Windows. The board reports resistance (R16); the desktop app can convert resistance to pressure when a matching sensor calibration curve is supplied. It is built around the **L1 V1-mini 12 × 12** readout board and also has offline SIM profiles for development.

![ArrayReader main window: 12 × 12 resistance heatmap, selected-point reading and status bar (simulated data)](docs/images/arrayreader-main-zh-CN.png)

## Download

The current release is **ArrayReader 1.2.0** (Windows x64, 2026-12-27). The previous 1.1.0 release remains available unchanged. Go to [all releases](https://github.com/hachimi-auv/ArrayReader/releases) or [the latest release](https://github.com/hachimi-auv/ArrayReader/releases/latest).

| Download | What it is | Size (bytes) |
|---|---|---:|
| [ArrayReader-1.2.0-win-x64-setup.exe](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.2.0/ArrayReader-1.2.0-win-x64-setup.exe) | Windows x64 installer (Simplified Chinese / English wizard); recommended for most users | 51,883,593 |
| [ArrayReader-1.2.0-win-x64.zip](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.2.0/ArrayReader-1.2.0-win-x64.zip) | Portable Windows x64 package. Extract the whole archive and keep `_internal` next to `ArrayReader.exe` | 75,348,997 |
| [SHA256SUMS.txt](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.2.0/SHA256SUMS.txt) | Checksums for the installer, ZIP, package EXE and attached release notes and running guides | 735 |
| [fw-L1-V1-mini-v1.0.1 release](https://github.com/hachimi-auv/ArrayReader/releases/tag/fw-L1-V1-mini-v1.0.1) | L1 V1-mini firmware 1.0.1 candidate: `firmware.bin` (56,128 bytes) and `firmware.hex` (157,963 bytes) | — |

The release also attaches the Chinese and English release notes and running guides as `RELEASE_NOTES.*.md` and `RUNNING_GUIDE.*.md` (ASCII asset names).

Checksums for the main downloads:

- installer: `e91318313ab7d451f024e349accdf48e4cb3eddf2af3e57085e2c4a9fa8e8670`
- portable ZIP: `6c4f0311da4e8098843d1e9be7ccbaef1d8fac4a539ba26f3d602abb8358af7b`
- `ArrayReader.exe` inside the package: `c27de92ad3391af6158a5a971a0cafe4a75845a2203a9b7a8e3e4517258d2ad8`

The packages are not code-signed. Windows may show a SmartScreen warning; verify the SHA-256 before running. The installer was compiled but has not been installed, upgraded or uninstalled on a clean machine. The portable archive is the fallback if you prefer not to run an installer.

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

1. Download the installer or the portable ZIP from the release table above. For the ZIP, extract the whole `ArrayReader-1.2.0-win-x64` folder; do not take out a bare EXE.
2. Start `ArrayReader.exe`. On first start choose 简体中文 or English on the welcome page. You can change it later from Settings → Language or Ctrl+Shift+P → Language / 语言.
3. No hardware? Use the demo / simulated profiles: the app can show a generated matrix and record/replay offline.
4. With the L1 V1-mini board, read the [L1 V1-mini quick start card](10_用户手册/02_L1_V1-mini_快速使用.md) ([English](10_用户手册/en-US/l1.md)) first. Check board ID and hardware revision before selecting firmware.
5. Need to run from source? Use Windows x64, CPython 3.13.15 and `01_通用上位机/源码/requirements.lock.txt`; then `python -B 01_通用上位机/源码/main.py`. The [source README](01_通用上位机/源码/README.en.md) has the details.

## Current hardware and compatibility

L1 V1-mini is a 12 × 12 board with 12 row leads and 12 column leads (24 ports), forward row-drive / column-receive only, with `ctia_adc` readout. Its firmware in this tree is 1.0.1 (`build_id dual01-1.0.1`, protocol 1.1). SIM boards (model 0xFF01) are virtual-only and for simulation/playback. Other boards or revisions are not registered by default and cannot be controlled. Signed external board-support packages are extension inputs, not additional officially supported hardware; they must match the reported board identity, protocol, mapping, firmware range and host, and do not enable real hardware writes.

See [board compatibility](docs/board-compatibility.md) for the table, rules and source-of-truth links (English).

## What is verified, and what is not

Verified in local source-level offline testing for 1.2.0:

- Update/extension contract suite **65/65** (software 29, component 22, update service 12, firmware 2) plus two additional valid-cache/old-sequence checks; update/extension source suites: software 16/16, components 7/7, integration 4/4, earlier-round core 5/5, UI 12/12, rework 8/8 and 4/4; left navigation 33/33 and command palette 8/8.
- Retained bilingual regressions: core 13/13, state 6/6, rework 23/23, validator 16/16; 1,239 message pairs and 10 help-page pairs; 250 docstrings and 556 comment blocks checked; 18 installer static checks; self-check 10/10 in zh-CN and 10/10 in en-US.
- Simulated two-board recording for 60 s (500 Hz + 10 Hz) across 12 rounds of update, theme and language operations: 30,136 + 602 frames, zero gaps, zero bad CRCs and consistent counts.
- Package 1.2.0: the freshly extracted `ArrayReader.exe` reports `ArrayReader 1.2.0 (2026-12-27) protocol 1.0`; self-check passes 10/10 in both languages; all 337 ZIP entries pass CRC and use the `ArrayReader-1.2.0-win-x64/` prefix; the installer reports ProductVersion 1.2.0 and is unsigned.
- Firmware 1.0.1: core 328 tests and scan-flow 76 tests passed; 67-frame trace (30 host requests, 37 responses, 37 cases); BIN/HEX are unchanged before and after bilingual comments. Build success is not hardware validation.

Not verified: real L1 hardware, USB/UART transport, physical hot-plug, measurement accuracy or long-term stability; real installer install/upgrade/uninstall or SmartScreen behaviour; mixed-DPI on real displays; macOS/Linux/arm64; real HTTPS catalogue/certificate/redirect handling, a production update source or production signing; component updates on real hardware. Known open issues: H03, H04 (host), F06, F07 (firmware).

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
