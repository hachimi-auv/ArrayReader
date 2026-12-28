# ArrayReader — resistive sensor array readout for Windows

English · [简体中文](README.zh-CN.md)

**ArrayReader** reads passive resistive sensor arrays and shows them as a live heatmap on Windows. The board reports resistance (R16); the desktop app can convert resistance to pressure when a matching sensor calibration curve is supplied. It is built around the **L1 V1-mini 12 × 12** readout board and also has offline SIM profiles for development.

![ArrayReader main window: 12 × 12 resistance heatmap, selected-point reading and status bar (simulated data)](docs/images/arrayreader-main-zh-CN.png)

## Download

The current release is **ArrayReader 1.3.0** (Windows x64, 2026-12-28). The previous 1.2.2 release remains available unchanged. Go to [all releases](https://github.com/hachimi-auv/ArrayReader/releases) or [the latest release](https://github.com/hachimi-auv/ArrayReader/releases/latest).

| Download | What it is | Size (bytes) |
|---|---|---:|
| [ArrayReader-1.3.0-win-x64-setup.exe](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.3.0/ArrayReader-1.3.0-win-x64-setup.exe) | Windows x64 installer with the reworked bilingual wizard (Simplified Chinese / English); recommended for most users | 52,402,080 |
| [ArrayReader-1.3.0-win-x64.zip](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.3.0/ArrayReader-1.3.0-win-x64.zip) | Portable Windows x64 package. Extract the whole archive and keep `_internal` next to `ArrayReader.exe` | 75,503,112 |
| [fw-L1-V1-mini-v1.0.1 release](https://github.com/hachimi-auv/ArrayReader/releases/tag/fw-L1-V1-mini-v1.0.1) | L1 V1-mini firmware 1.0.1 candidate: `firmware.bin` (56,128 bytes) and `firmware.hex` (157,963 bytes) | — |

This release attaches the installer and portable ZIP; the changes are summarised below. The signed Stable software update catalog is published at `distribution/software/stable.json` and is the authoritative list of online update offers. The current catalog is sequence 2, issued 2026-12-28 and valid until 2027-06-26, listing the 1.3.0 installer and portable ZIP; it is verified with the software-only production key `arrayreader-software-prod-2026` (fingerprint `3f581758f7f82609d3f980142b88027c575a237ed2fce0eaf83e4ba941327cb4`).

Checksums for the main downloads:

- installer: `d597af47d13b88c1b5ff367cc63288e710ff9591e2480e0766eabc9f991fc7d3`
- portable ZIP: `68f3da4e92dc3741a61244eb3eb06810cedc035fe8816f5d9cebff9621ca42ed`
- `ArrayReader.exe` inside the package: `19e082e9353f03b1034240ba3a0917b67d07cd31a76e6ecb3ad5e89c9b22fd47`

The packages are not code-signed. Windows may show a SmartScreen warning; verify the SHA-256 before running. The installer was compiled with Inno Setup 6 but has not been installed, upgraded or uninstalled on a clean machine. The portable archive is the fallback if you prefer not to run an installer.

## Changes in 1.3.0

- **Rounded workbench and VS Code-style tabs**: stable view IDs in one rounded tab row with drag reorder, pin, close, reopen recently closed, overflow and context menus. Switching tabs never switches boards, restarts capture or resends commands; Ctrl+Tab / Ctrl+Shift+Tab cycle while Ctrl is held and stop on release or focus loss, and Ctrl+W, Ctrl+Shift+T and accessible tab focus remain.
- **Rounded activity bar and two-state device sidebar**: frequency-ordered rail with 44×43 hit targets, 44 px pitch, 23 px icons, 32×32 rounded hover background and an accent selection line; the collapsed rail is a separate rounded strip with a Devices restore entry, while the expanded rail shares its outer rounded region with the device tree. Central cards, tabs, the two-column welcome page, scrollable inspector, collapsible output and grouped status bar are rounded.
- **Stop All for multiple boards**: separate from Stop Current. Opening the menu snapshots stable device keys plus capture-session/this-start identities, and the menu and action share the list, revalidated before acting. New boards, same-count swaps, new sessions on the same board, lost targets or report-only changes cancel the action, record before/after lists and ask for re-confirmation; STOP is never sent to newly appeared targets. Stopping/unconfirmed entries are report-only, Stop Current stays independent, independent recordings continue, and replay/idle boards receive no command.
- **Bilingual top bar and narrow windows**: widths 520–1366 are allocated from actual fonts, icons, margins and final layout rectangles. Source, target tail and Stop Current keep priority; search shrinks in stages and Theme/Help/Record/Start move into More as needed, while firmware keeps a short entry and full tooltip. English `Commands` and `FWD`/`REV` instrument wording is corrected; direction controls use `Row TX / Col RX` and `Col TX / Row RX` short labels with full direction tooltips.
- **Small-window fixes**: when demo/record playback and background capture coexist, Stop switches to `Stop #9191 (BG)` / `停止 #9191（后台）` only when the measured full background label does not fit, retaining Stop, the full target tail, background marker, full tooltip/accessibility meaning and the same STOP. At 520×360 (including expanded logs), the bad-pixel count has its own footer and the matrix size/direction/source note moves into Details and tooltips, leaving colour scale, units and range visible with the 520×360 minimum window preserved.
- **Reworked installer wizard**: a modern light bilingual wizard with rounded branded side and header images in seven DPI sizes and no baked text. Fresh installs show Welcome; upgrades/repairs can return to the directory page with the previous location prefilled. The options page reuses the native top note and reflows by available height; the finish page replaces body text only on normal completion and preserves restart prompts. Upgrade language, the unchecked-by-default shortcut, silence/cancel and install-form semantics are retained.
- **Compatibility and migration**: protocol 1.0, the recording format, firmware update state machine, component catalog rules and firmware/component trust scopes remain compatible. 1.2.2 and earlier release assets remain unchanged. Users of 1.2.1 or earlier update manually once from this 1.3.0 package; installed 1.2.2 clients can open Software Updates, enable online checks and use the official Stable catalog, which lists 1.3.0.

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

1. Download the installer or the portable ZIP from the release table above. For the ZIP, extract the whole `ArrayReader-1.3.0-win-x64` folder; do not take out a bare EXE.
2. Start `ArrayReader.exe`. On first start choose 简体中文 or English on the welcome page. You can change it later from Settings → Language or Ctrl+Shift+P → Language / 语言.
3. No hardware? Use the demo / simulated profiles: the app can show a generated matrix and record/replay offline.
4. With the L1 V1-mini board, read the [L1 V1-mini quick start card](10_用户手册/02_L1_V1-mini_快速使用.md) ([English](10_用户手册/en-US/l1.md)) first. Check board ID and hardware revision before selecting firmware.
5. Need to run from source? Use Windows x64, CPython 3.13.15 and `01_通用上位机/源码/requirements.lock.txt`; then `python -B 01_通用上位机/源码/main.py`. The [source README](01_通用上位机/源码/README.en.md) has the details.

## Current hardware and compatibility

L1 V1-mini is a 12 × 12 board with 12 row leads and 12 column leads (24 ports), forward row-drive / column-receive only, with `ctia_adc` readout. Its firmware in this tree is 1.0.1 (`build_id dual01-1.0.1`, protocol 1.1). SIM boards (model 0xFF01) are virtual-only and for simulation/playback. Other boards or revisions are not registered by default and cannot be controlled. Signed external board-support packages are extension inputs, not additional officially supported hardware; they must match the reported board identity, protocol, mapping, firmware range and host, and do not enable real hardware writes.

See [board compatibility](docs/board-compatibility.md) for the table, rules and source-of-truth links (English).

## What is verified, and what is not

Verified in local source-level offline testing for 1.3.0:

- Complete host suite: 31 test files and 218/218 countable cases; terms check passed, 60-second dual-board soak passed, and all 288 offscreen geometry combinations passed. New UI suites: workspace 9/9, UI02 rework 4/4, UI03 rework 5/5, small-window 3/3 and simulated UI 3/3; installer state/source UI01 4/4 and 4/4, UI02 3/3 and 3/3; installer static 48/48.
- Bilingual, branding, software-update entry 01/02/03 and update/extensions 01–04 suites passed. Shared contract suite 65/65 (software 29, component 22, update service 12, firmware 2) plus 2 additional checks; 1,354 bilingual resource keys (1,050 used) and 10 help-page pairs; 668 docstrings and 790 comment blocks; self-check 10/10 in zh-CN and 10/10 in en-US.
- Package 1.3.0: the extracted `ArrayReader.exe` reports `ArrayReader 1.3.0 (2026-12-28) protocol 1.0` and is 6,764,777 bytes (SHA-256 `19e082e9353f03b1034240ba3a0917b67d07cd31a76e6ecb3ad5e89c9b22fd47`); self-check passes 10/10 in both languages; all 339 ZIP entries pass CRC and use the `ArrayReader-1.3.0-win-x64/` prefix; the installer reports ProductVersion 1.3.0 and is unsigned.
- Firmware 1.0.1: core 328 tests and scan-flow 76 tests passed; 67-frame trace (30 host requests, 37 responses, 37 cases); BIN/HEX are unchanged before and after bilingual comments. Build success is not hardware validation.


Release verification: the two host-v1.3.0 attachments were anonymously downloaded with matching size and SHA-256; the signed Stable catalog (sequence 2, 1,985 bytes, SHA-256 `a45da3165f927e68d857ca90228e7cfde9fc2735e6ce4cf54d34af1d9488fbbe`) was anonymously read back byte-identically and verified with the production key; formal preflight for a declared 1.2.2 target passed all 72 checks for the installer and portable forms. The installed-client prompt/download itself was not exercised.

Not verified: real L1 hardware, USB/UART transport, physical hot-plug, measurement accuracy or long-term stability; actual installer install/upgrade/uninstall or SmartScreen behaviour; the reworked wizard at different DPIs, long text, silent/cancel/uninstall and first-run language on real systems; mixed-DPI on real displays; macOS/Linux/arm64; real HTTPS catalogue redirect/certificate edge cases, component updates on real hardware, an installed 1.2.2 client discovering and downloading 1.3.0 through the official Stable catalog end to end, and multi-hour/day runs. Known open issues: H03, H04 (host), F06, F07 (firmware).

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
| `distribution/software/` | Signed official Stable software-update catalog (production public key) |
| `SCH/`, `PCB/` | Empty placeholder directories (`.gitkeep`); no hardware design files are included |

## Keywords / 搜索关键词

resistive sensor array · passive sensor matrix · 12 × 12 array · sensor readout · data acquisition · resistance heatmap · pressure mapping · 无源电阻传感器阵列 · 电阻阵列 · 阵列读出 · 压力分布 · 数据采集 · 温度遥测 · Windows 上位机 · L1 V1-mini · STM32H743 · PySide6 · 中英双语

## Access and licence

This repository is public: anyone can view the source and download the releases. No project open-source licence has been selected. See [LICENSE-ArrayReader.txt](01_通用上位机/源码/assets/licenses/LICENSE-ArrayReader.txt) and [THIRD_PARTY_NOTICES.txt](01_通用上位机/源码/assets/licenses/THIRD_PARTY_NOTICES.txt); third-party components remain under their own licences.
