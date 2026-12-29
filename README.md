# ArrayReader — resistive sensor array readout for Windows

English · [简体中文](README.zh-CN.md)

**ArrayReader** reads passive resistive sensor arrays and shows them as a live heatmap on Windows. The board reports resistance (R16); the desktop app can convert resistance to pressure when a matching sensor calibration curve is supplied. It is built around the **L1 V1-mini 12 × 12** readout board and also has offline SIM profiles for development.

![ArrayReader main window: rounded lavender workbench with a 12 × 12 resistance heatmap, shared timeline and selected-point inspector (simulated data)](docs/images/arrayreader-main-en-US.png)

## Download

The current release is **ArrayReader 1.3.1** (Windows x64, 2026-12-29). The previous 1.3.0 release remains available unchanged. Go to [all releases](https://github.com/hachimi-auv/ArrayReader/releases) or [the latest release](https://github.com/hachimi-auv/ArrayReader/releases/latest).

| Download | What it is | Size (bytes) |
|---|---|---:|
| [ArrayReader-1.3.1-win-x64-setup.exe](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.3.1/ArrayReader-1.3.1-win-x64-setup.exe) | Windows x64 installer (Simplified Chinese / English wizard); recommended for most users | 52,718,432 |
| [ArrayReader-1.3.1-win-x64.zip](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.3.1/ArrayReader-1.3.1-win-x64.zip) | Portable Windows x64 package. Extract the whole archive and keep `_internal` next to `ArrayReader.exe` | 75,829,942 |
| [fw-L1-V1-mini-v1.0.1 release](https://github.com/hachimi-auv/ArrayReader/releases/tag/fw-L1-V1-mini-v1.0.1) | L1 V1-mini firmware 1.0.1 candidate: `firmware.bin` (56,128 bytes) and `firmware.hex` (157,963 bytes) | — |

This release attaches the installer and portable ZIP; the changes are summarised below. The signed Stable software update catalog is published at `distribution/software/stable.json` and is the authoritative list of online update offers; the software-only production key `arrayreader-software-prod-2026` (fingerprint `3f581758f7f82609d3f980142b88027c575a237ed2fce0eaf83e4ba941327cb4`) verifies it. The current catalog is sequence 3, issued 2026-12-29 and valid until 2027-06-27, listing the 1.3.1 installer and portable ZIP.

Checksums for the main downloads:

- installer: `47583ea42e990861c85da82a8ac297cf3f29e7cfcdfeecbfdb982b455d67ec12`
- portable ZIP: `e9e613cf579f5f7b63e9079eb04fa14212182fd8c139d294572c409107ff8673`
- `ArrayReader.exe` inside the package: `b58cfc1590210fa465f70d56c07239fae5ab5ccb84feefb711f91e8b4f3e6e11`

The packages are not code-signed. Windows may show a SmartScreen warning; verify the SHA-256 before running. The installer was compiled with Inno Setup 6.7.3 but has not been installed, upgraded or uninstalled on a clean machine. The portable archive is the fallback if you prefer not to run an installer.

## Changes in 1.3.1

- **Installer and running-instance handoff**: fixed the internal error from expanding `{app}` before the directory is available; Welcome always shows with copy valid for fresh and upgrade installs; options use native independent checkboxes with DPI-safe layout; the upgrade identity is frozen before copying. Before replacing files, running instances in the same user and target folder are identified. New-protocol clients use the close request/ack handshake (`waiting`/`exiting`/`declined`, per-PID preference, bounded 45-second wait, legacy confirmation after 8 seconds only via the target EXE version `<=1.3.0`, `UNCONFIRMED` safe abort for unknown/newer versions, non-forced Restart Manager, no force-kill); end, abort and retry cleanup is scoped to the current round `nonce`.
- **Round-bound external close requests (Rework 02)**: first acceptance records the original request identity (nonce, target folder, PID list, `requested_utc`, and so on); a dedicated liveness check (not reusing the first-acceptance 8-second limit or `waiting` dedupe) runs again at confirmation return, before every STOP, during wait/save and before writing `exiting`. If the request is withdrawn, replaced, its target PIDs change or it no longer targets this instance, the old confirmation is invalidated with a visible reason: locks are released, the window and running capture/recording are preserved, no stale `waiting`/`exiting`/`declined` ack is written, remaining targets are not stopped, stopped targets are not restarted and the legacy close path is not used. A valid request can still be confirmed at 9 s and 30 s; an invalid external request does not affect in-app update installation.
- **Exit protection and update confirmation**: external close requests and in-app installation share firmware, target, save and pre-commit checks across firmware download, preparation, verification, write, installation and actual tasks. Before confirmation it freezes the board set, connection generations, boot identities, sessions and recording identities, then rechecks after confirmation and during stop/wait/save. Active capture/recording is listed with consequences; a failed `QSettings.sync()` aborts while keeping the window open. An independent launcher waits for the original PID to exit, re-checks the installer SHA and starts it interactively; failures remain visible and leave a manual path.
- **Software update download and checks**: HTTPS responses are streamed into a unique `.part` with live connecting/downloading/verifying/verified status, progress, received/total bytes, percentage and speed; cancel, retry, cache verification and tamper disabling are supported. Normal cold starts check once, keeping consent gates, coalescing and skip semantics; startup discovery never opens dialogs or auto-downloads. Stable excludes pre-releases/Beta; unopened Beta never falls back to Stable.
- **Workbench, themes and tooltips**: the top bar becomes a brand icon plus File/Edit/View/Device/Simulation/Go/Help menus, command search, window-layout entries and real-capture protection. Theme entry moves to File → Preferences → Theme and the bottom-left settings gear; 8 themes were added (14 built-in total) with a searchable grouped thumbnail picker, explicit whole-window try-on and fixed reveal. The shared timeline sits below the data page and above the output/collapsed bar; the 520–1366 top bar is allocated from measured rectangles, with a 28×28 clickable/keyboard-open ellipsis in English. Tooltips use one opaque high-contrast painted bubble.
- **Compatibility and migration**: protocol 1.0, the recording format, firmware update state machine, component catalog rules and firmware/component trust scopes remain compatible; no new firmware. 1.3.1 is the first public build with the new close request/ack protocol; 1.3.0 and earlier remain legacy (legacy ceiling stays 1.3.0). When upgrading from a running 1.3.0 or earlier instance, save captures/recordings and exit manually before running the installer; interactive Setup retains the legacy save warning/cancel and non-forced Restart Manager consent path, and upgrades from 1.3.1 onward use the new protocol. 1.2.2 and 1.3.0 release assets remain unchanged. The signed Stable catalog now lists 1.3.1 (sequence 3, issued 2026-12-29, expires 2027-06-27); installed 1.3.0 clients can open Software Updates, enable online checks and use the official catalog.

## What it is for

- Reads a **12 × 12 passive resistive sensor array** (12 row leads, 12 column leads) through the L1 V1-mini board and draws a heatmap, selected-point values and time series.
- Records, replays and exports data (raw frames, index, temperature events, matrix and point CSV).
- Imports a sensor calibration curve and estimates pressure from resistance only when the curve matches the sensor; uncalibrated points stay visibly uncalibrated.
- Shows MCU die temperature separately from sensor temperature (L1 V1-mini: MCU die temperature only; sensor temperature is not equipped).
- **Software update centre**: signed catalogues from a local file or HTTPS plus the official Stable source; Stable (default) and voluntary Beta channels; semantic-version/platform/protocol filtering; streamed download progress, cancel/retry and cache/tamper checks; explicit user download and no automatic installation. The production software key and signed Stable catalog are configured. Networking is off by default and only happens after explicit consent; normal cold starts check once without opening dialogs or downloading; Beta is not launched.
- **Extensions centre**: built-in L1 V1-mini and SIM support resources work offline; signed `.arboard` packages can be imported offline, verified for signature/digests/compatibility, updated, rolled back, disabled or restored to built-in. Acquisition locks the running version, and a staged version is enabled only by explicit user confirmation.
- Firmware centre with a signed-catalogue workflow, download verification and a simulator; it does not perform real L1 firmware writes.
- Same window, same program: 简体中文 and English switch at runtime; 14 built-in themes (plus Follow System) with a searchable picker and preview; File/Edit/View/Device/Simulation/Go/Help menus, command search, shared timeline, context tooltips and offline help; SMIL brand artwork and a fixed multi-size application icon.
- Offline SIM profiles (24 × 40, 32 × 32, 100 × 100 and small test fixtures) let you try the interface without a board.

## Quick start

1. Download the installer or the portable ZIP from the release table above. For the ZIP, extract the whole `ArrayReader-1.3.1-win-x64` folder; do not take out a bare EXE.
2. Start `ArrayReader.exe`. On first start choose 简体中文 or English on the welcome page. You can change it later from Settings → Language or Ctrl+Shift+P → Language / 语言.
3. No hardware? Use the demo / simulated profiles: the app can show a generated matrix and record/replay offline.
4. With the L1 V1-mini board, read the [L1 V1-mini quick start card](10_用户手册/02_L1_V1-mini_快速使用.md) ([English](10_用户手册/en-US/l1.md)) first. Check board ID and hardware revision before selecting firmware.
5. Need to run from source? Use Windows x64, CPython 3.13.15 and `01_通用上位机/源码/requirements.lock.txt`; then `python -B 01_通用上位机/源码/main.py`. The [source README](01_通用上位机/源码/README.en.md) has the details.

## Current hardware and compatibility

L1 V1-mini is a 12 × 12 board with 12 row leads and 12 column leads (24 ports), forward row-drive / column-receive only, with `ctia_adc` readout. Its firmware in this tree is 1.0.1 (`build_id dual01-1.0.1`, protocol 1.1). SIM boards (model 0xFF01) are virtual-only and for simulation/playback. Other boards or revisions are not registered by default and cannot be controlled. Signed external board-support packages are extension inputs, not additional officially supported hardware; they must match the reported board identity, protocol, mapping, firmware range and host, and do not enable real hardware writes.

See [board compatibility](docs/board-compatibility.md) for the table, rules and source-of-truth links (English).

## What is verified, and what is not

Verified in local source-level offline testing for 1.3.1:

- All 56 test files passed: 345/345 known countable cases, plus 7 tests verified by exit status, result files or logs, including the 60-second dual-board soak. All 288 offscreen geometry rows across 8 processes passed; installer source/state/wait/cleanup checks 37/37.
- New or updated workbench, installer handoff, update download/startup, themes/picker, exit-protection and round-bound-close-request suites passed. Static audits: 1,212 docstrings and 1,168 comment blocks; 1,659 bilingual resource keys (1,233 used) and 10 help-page pairs; installer static checks 66/66; self-check 10/10 in zh-CN and 10/10 in en-US.
- Package 1.3.1: the extracted `ArrayReader.exe` reports `ArrayReader 1.3.1 (2026-12-29) protocol 1.0` and is 7,044,159 bytes (SHA-256 `b58cfc1590210fa465f70d56c07239fae5ab5ccb84feefb711f91e8b4f3e6e11`); self-check passes 10/10 in both languages; all 347 ZIP entries pass CRC and use the `ArrayReader-1.3.1-win-x64/` prefix; the installer reports ProductVersion 1.3.1 and is unsigned. Release verification passed 52 checks; old 1.3.0 and earlier release files (2,253) were unchanged.
- Firmware remains the independently versioned 1.0.1 candidate; no new firmware is included. Build success is not hardware validation.


Release verification: the two host-v1.3.1 attachments were anonymously downloaded with matching size and SHA-256; the signed Stable catalog (sequence 3, 2,253 bytes, SHA-256 `c866bd6c43699fd376865e044222354f0d653329c0f29a879a0666eeaa73dfde`) was anonymously read back byte-identically and verified with the production key; formal preflight for a declared 1.3.0 target passed all 72 checks for the installer and portable forms. The installed-client prompt/download itself was not exercised.

Not verified: real L1 hardware, USB/UART transport, physical hot-plug, measurement accuracy or long-term stability; actual installer install/upgrade/uninstall or SmartScreen behaviour; native wizard DPI, long paths, keyboard/silent/cancel/uninstall and first-run language; real Restart Manager, multi-instance/multi-user close handshakes and further residual file-protocol race windows; mixed-DPI on real displays; macOS/Linux/arm64; real HTTPS catalogue redirect/certificate edge cases; component updates on real hardware; an installed 1.3.0 client discovering and downloading 1.3.1 through the official Stable catalog end to end; multi-hour/day runs; and the historical external C shared-fixture suite was not rerun in this round. Previously recorded open issues H03, H04 (host) and F06, F07 (firmware) were not separately retested in this round.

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
| `01_通用上位机/主题/` | Fourteen theme JSON files |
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
