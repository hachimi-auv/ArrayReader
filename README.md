# ArrayReader — resistive sensor array readout for Windows

English · [简体中文](README.zh-CN.md)

**ArrayReader** reads passive resistive sensor arrays and shows them as a live heatmap on Windows. The board reports resistance (R16); the desktop app can convert resistance to pressure when a matching sensor calibration curve is supplied. It is built around the **L1 V1-mini 12 × 12** readout board and also has offline SIM profiles for development.

![ArrayReader main window: 12 × 12 resistance heatmap, selected-point reading and status bar (simulated data)](docs/images/arrayreader-main-zh-CN.png)

## Download

The current release is **ArrayReader 1.2.2** (Windows x64, 2026-12-28). The previous 1.2.1 release remains available unchanged. Go to [all releases](https://github.com/hachimi-auv/ArrayReader/releases) or [the latest release](https://github.com/hachimi-auv/ArrayReader/releases/latest).

| Download | What it is | Size (bytes) |
|---|---|---:|
| [ArrayReader-1.2.2-win-x64-setup.exe](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.2.2/ArrayReader-1.2.2-win-x64-setup.exe) | Windows x64 installer (Simplified Chinese / English wizard); recommended for most users | 51,923,872 |
| [ArrayReader-1.2.2-win-x64.zip](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.2.2/ArrayReader-1.2.2-win-x64.zip) | Portable Windows x64 package. Extract the whole archive and keep `_internal` next to `ArrayReader.exe` | 75,390,469 |
| [fw-L1-V1-mini-v1.0.1 release](https://github.com/hachimi-auv/ArrayReader/releases/tag/fw-L1-V1-mini-v1.0.1) | L1 V1-mini firmware 1.0.1 candidate: `firmware.bin` (56,128 bytes) and `firmware.hex` (157,963 bytes) | — |

This release attaches the installer and portable ZIP; the changes are summarised below. The signed Stable software update catalog is published at `distribution/software/stable.json` (sequence 1, valid until 2027-06-26, signed by `arrayreader-software-prod-2026`, fingerprint `3f581758f7f82609d3f980142b88027c575a237ed2fce0eaf83e4ba941327cb4`).

Checksums for the main downloads:

- installer: `3474b809abf95ed1c06a58eac6b84bc12baa2d7bef66c78505f31cc68176e7c7`
- portable ZIP: `33aaa14495886b6bc4b532a9a3bf5cb3a3f441b935736da835f46bf43e7e64d7`
- `ArrayReader.exe` inside the package: `50b6188596a50a4ad318973d75e8790eb3e24b9766e1f6fc53a94b3086cbdee9`

The packages are not code-signed. Windows may show a SmartScreen warning; verify the SHA-256 before running. The installer was compiled but has not been installed, upgraded or uninstalled on a clean machine. The portable archive is the fallback if you prefer not to run an installer.

## Changes in 1.2.2

- **Software update entry**: a permanent clickable software-update status at the far left of the bottom bar, a Ctrl+Shift+P command and a button at the bottom of the settings/theme dialog open the same Software Updates dialog. Network consent is off by default and independent from firmware/component consent; opening the dialog, ticking consent or switching channel sends no request.
- **Official signature and source**: Stable is preconfigured with the official Raw URL `https://raw.githubusercontent.com/hachimi-auv/ArrayReader/main/distribution/software/stable.json`; Beta remains unopened and never falls back to Stable. The software-only production public key `arrayreader-software-prod-2026` (fingerprint `3f581758f7f82609d3f980142b88027c575a237ed2fce0eaf83e4ba941327cb4`) is embedded separately from firmware/component trust. The signed Stable catalog (sequence 1, valid until 2027-06-26) lists the 1.2.2 installer and portable ZIP.
- **Install form and download**: the installer selects `setup.exe`, the portable copy selects `.zip`. Catalog, digest, size and signature are verified, then the download is exposed for a manual install; no installer is executed automatically. Source/channel/target/consent changes clear stale download state while keeping downloaded files; an expired higher sequence does not overwrite the last usable cache.
- **Preflight, reading and maintainer tool**: preflight verifies candidate-owned trust/sources and exact assets/URLs, and separately checks whether the declared target client (default Windows x64, protocol 1.0, Windows 10.0.22631; explicitly overridable) can receive the specified installer and portable versions. Reading long release notes preserves scroll position, selection and focus; menu 4 accepts `y/yes/是` and `n/no/否` and re-asks on unknown input.
- **Migration note**: 1.2.0 and 1.2.1 do not contain the permanent software-update entry, the production software key or the official source. Update manually once to 1.2.2, then enable online checks in Software Updates. The first catalog lists 1.2.2, so a successful first check reports the installed 1.2.2 as up to date; a future higher release is required to see a newer-version prompt.

## What it is for

- Reads a **12 × 12 passive resistive sensor array** (12 row leads, 12 column leads) through the L1 V1-mini board and draws a heatmap, selected-point values and time series.
- Records, replays and exports data (raw frames, index, temperature events, matrix and point CSV).
- Imports a sensor calibration curve and estimates pressure from resistance only when the curve matches the sensor; uncalibrated points stay visibly uncalibrated.
- Shows MCU die temperature separately from sensor temperature (L1 V1-mini: MCU die temperature only; sensor temperature is not equipped).
- **Software update centre**: signed catalogues from a local file or HTTPS plus the official Stable source; Stable (default) and voluntary Beta channels; semantic-version/platform/protocol filtering; explicit user download and no automatic installation. The production software key and signed Stable catalog are configured. Networking is off by default and only happens after explicit consent; Beta is not launched.
- **Extensions centre**: built-in L1 V1-mini and SIM support resources work offline; signed `.arboard` packages can be imported offline, verified for signature/digests/compatibility, updated, rolled back, disabled or restored to built-in. Acquisition locks the running version, and a staged version is enabled only by explicit user confirmation.
- Firmware centre with a signed-catalogue workflow, download verification and a simulator; it does not perform real L1 firmware writes.
- Same window, same program: 简体中文 and English switch at runtime; six themes; command palette and offline help; SMIL brand artwork and a fixed multi-size application icon.
- Offline SIM profiles (24 × 40, 32 × 32, 100 × 100 and small test fixtures) let you try the interface without a board.

## Quick start

1. Download the installer or the portable ZIP from the release table above. For the ZIP, extract the whole `ArrayReader-1.2.2-win-x64` folder; do not take out a bare EXE.
2. Start `ArrayReader.exe`. On first start choose 简体中文 or English on the welcome page. You can change it later from Settings → Language or Ctrl+Shift+P → Language / 语言.
3. No hardware? Use the demo / simulated profiles: the app can show a generated matrix and record/replay offline.
4. With the L1 V1-mini board, read the [L1 V1-mini quick start card](10_用户手册/02_L1_V1-mini_快速使用.md) ([English](10_用户手册/en-US/l1.md)) first. Check board ID and hardware revision before selecting firmware.
5. Need to run from source? Use Windows x64, CPython 3.13.15 and `01_通用上位机/源码/requirements.lock.txt`; then `python -B 01_通用上位机/源码/main.py`. The [source README](01_通用上位机/源码/README.en.md) has the details.

## Current hardware and compatibility

L1 V1-mini is a 12 × 12 board with 12 row leads and 12 column leads (24 ports), forward row-drive / column-receive only, with `ctia_adc` readout. Its firmware in this tree is 1.0.1 (`build_id dual01-1.0.1`, protocol 1.1). SIM boards (model 0xFF01) are virtual-only and for simulation/playback. Other boards or revisions are not registered by default and cannot be controlled. Signed external board-support packages are extension inputs, not additional officially supported hardware; they must match the reported board identity, protocol, mapping, firmware range and host, and do not enable real hardware writes.

See [board compatibility](docs/board-compatibility.md) for the table, rules and source-of-truth links (English).

## What is verified, and what is not

Verified in local source-level offline testing for 1.2.2:

- Software-update entry 01/02/03 regressions: core 6/6, 3/3 and 1/1; UI 5/5, 5/5 and 1/1; tool 3/3, 3/3 and 1/1. C shared contract suite 65/65 (software 29, component 22, update service 12, firmware 2) plus 2 additional checks; update/extension source suites: software 16/16, components 7/7, integration 4/4, 02 core 5/5, 02 UI 12/12, 03 rework 8/8 and 04 rework 4/4.
- Retained regressions: bilingual core 13/13, state 6/6, rework 23/23, validator 16/16, paths 13/13, themes 12/12, binding 6/6, branding 21/21 and feedback 3/3; 1,280 message pairs and 10 help-page pairs; 405 docstrings and 640 comment blocks checked; 20 installer static checks; self-check 10/10 in zh-CN and 10/10 in en-US.
- Simulated two-board recording for 60 s (500 Hz + 10 Hz) across 12 rounds of update, theme and language operations: 30,135 + 602 frames, zero gaps and zero bad CRCs; the offscreen geometry matrix passed all 288 combinations.
- Package 1.2.2: the extracted `ArrayReader.exe` reports `ArrayReader 1.2.2 (2026-12-28) protocol 1.0` and is 6,681,531 bytes (SHA-256 `50b6188596a50a4ad318973d75e8790eb3e24b9766e1f6fc53a94b3086cbdee9`); self-check passes 10/10 in both languages; all 339 ZIP entries pass CRC and use the `ArrayReader-1.2.2-win-x64/` prefix; the installer reports ProductVersion 1.2.2 and is unsigned.
- Firmware 1.0.1: core 328 tests and scan-flow 76 tests passed; 67-frame trace (30 host requests, 37 responses, 37 cases); BIN/HEX are unchanged before and after bilingual comments. Build success is not hardware validation.

Not verified: real L1 hardware, USB/UART transport, physical hot-plug, measurement accuracy or long-term stability; actual installer install/upgrade/uninstall or SmartScreen behaviour; visually checking the additional-tasks page in the real wizard; mixed-DPI on real displays; macOS/Linux/arm64; real HTTPS catalogue redirect/certificate edge cases, component updates on real hardware, an installed-copy online upgrade from 1.2.2 to a future higher version, and multi-hour/day runs. Known open issues: H03, H04 (host), F06, F07 (firmware).

**Firmware caution:** 1.0.1 is an offline-verified candidate. The board-side write path is disabled (`hardware_writes=false`, no update capability declared). Do not flash raw BIN/HEX or change BOOT options on a working board; a maintainer must use the board-specific SWD procedure. Read [firmware README](03_板卡/L1/V1-mini/固件/README.md) ([English](03_板卡/L1/V1-mini/固件/README.en.md)) before use.

## Documentation

- [Software user guide](10_用户手册/01_软件使用说明.md) ([English](10_用户手册/en-US/software.md))
- [L1 V1-mini quick start card](10_用户手册/02_L1_V1-mini_快速使用.md) ([English](10_用户手册/en-US/l1.md))
- [Installation, update and recovery notes](docs/install-update.md)
- [Board compatibility](docs/board-compatibility.md)
- [Firmware README](03_板卡/L1/V1-mini/固件/README.md) ([English](03_板卡/L1/V1-mini/固件/README.en.md))
- [Signed Stable software update catalog](distribution/software/stable.json)
- [Change log](CHANGELOG.md) · [Sharing notes](docs/share.md)

## Repository layout

| Path | Contents |
|---|---|
| `01_通用上位机/源码/` | Windows desktop source (Python 3.13 / PySide6 6.12): protocol, acquisition, recording, calibration, software update/extension centres, firmware centre, tests and installer source |
| `01_通用上位机/主题/` | Six theme JSON files |
| `03_板卡/L1/V1-mini/固件/` | L1 V1-mini firmware 1.0.1 candidate source, tests and bilingual docs |
| `09_发布/板端/L1/V1-mini/1.0.1/` | Tracked candidate `firmware.bin` and `firmware.hex` |
| `10_用户手册/` | Chinese help pages, English pages in `en-US/`, and `帮助索引.json` |
| `12_软件更新分发/` | Maintainer offline software-update tool and bilingual instructions (key/sign/verify; private keys are never stored here) |
| `distribution/software/` | Signed official Stable software-update catalog (sequence 1; production public key) |
| `SCH/`, `PCB/` | Empty placeholder directories (`.gitkeep`); no hardware design files are included |

## Keywords / 搜索关键词

resistive sensor array · passive sensor matrix · 12 × 12 array · sensor readout · data acquisition · resistance heatmap · pressure mapping · 无源电阻传感器阵列 · 电阻阵列 · 阵列读出 · 压力分布 · 数据采集 · 温度遥测 · Windows 上位机 · L1 V1-mini · STM32H743 · PySide6 · 中英双语

## Access and licence

This repository is public: anyone can view the source and download the releases. No project open-source licence has been selected. See [LICENSE-ArrayReader.txt](01_通用上位机/源码/assets/licenses/LICENSE-ArrayReader.txt) and [THIRD_PARTY_NOTICES.txt](01_通用上位机/源码/assets/licenses/THIRD_PARTY_NOTICES.txt); third-party components remain under their own licences.
