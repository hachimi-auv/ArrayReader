# ArrayReader — resistive sensor array readout for Windows

English · [简体中文](README.zh-CN.md)

<p align="center">
  <a href="https://hachimi-auv.github.io/ArrayReader/">
    <img src="docs/images/arrayreader-web-button-en.png" alt="Open ArrayReader Web in your browser" width="340">
  </a>
</p>

**ArrayReader** reads passive resistive sensor arrays and shows them as a live heatmap on Windows. The board reports resistance (R16); the desktop app can convert resistance to pressure when a matching sensor calibration curve is supplied. It is built around the **L1 V1-mini 12 × 12** readout board and also has offline SIM profiles for development.

![ArrayReader main window: rounded lavender workbench with a 12 × 12 resistance heatmap, shared timeline and selected-point inspector (simulated data)](docs/images/arrayreader-main-en-US.png)

## Open in browser

[Open ArrayReader Web](https://hachimi-auv.github.io/ArrayReader/) — a browser workbench for simulated and Web Serial array readout. No installation or account is required: choose a simulated board or connect a local readout board, view heatmaps, reuse sensor profiles, save records and download CSV. The current web build also includes the V1.1 dual-firmware/high-speed acquisition UI (H750VB/H743VI, precision and gated experimental F/U profiles) and a **read-only** firmware identity panel; it never installs or flashes firmware, and package compatibility must be verified on the desktop.

- Recommended: a current desktop version of Chrome or Edge on Windows. Connecting a real board needs Web Serial in a secure context (the HTTPS site or localhost); choose the serial port manually in the browser prompt on first connection. Browsers without Web Serial can still use simulated boards, profiles, replay and CSV export.
- Experimental data, sensor profiles and recordings stay in this browser by default. The web app has no account, telemetry or backend and does not upload your data. Clearing site data or switching browser/device does not carry local items over; export anything you need to keep.
- Long acquisitions, firmware work and desktop-only features are best handled by the desktop app. Desktop downloads and manuals remain available in [Download](#download) and [Documentation](#documentation).

## Hardware design files — L1 V1-mini

Editable EasyEDA Pro (嘉立创 EDA 专业版) design files for the **L1 V1-mini 12 × 12** board are published under `hardware/L1/V1-mini/`. **This is a design-validation revision: it has not been board-validated and is not production-ready.**

- [Complete project and hardware notes](hardware/L1/V1-mini/README.md) — how to open the folder-based project, interfaces and pin maps, assembly cautions and firmware compatibility.
- [Schematics (SCH)](SCH/README.md) — five sheets: MCU, PHY, excitation front-end, readout front-end and power.
- [PCB](PCB/README.md) — PCB source and complete-project entry.

**Firmware caution:** the historical 1.0.1 firmware candidate targets older wiring and is **not compatible** with these hardware design files; do not flash it to this board. The [fw-L1-V1-mini-v1.1.0 pre-release](https://github.com/hachimi-auv/ArrayReader/releases/tag/fw-L1-V1-mini-v1.1.0) is an offline-verified, **hardware-unverified** candidate for layout01 (H750VB and H743VI); it is not an automatic update source, and desktop/web firmware writes remain disabled. See the [hardware guide](hardware/L1/V1-mini/README.md) and the release `FLASH_GUIDE` for SWD details.

## Download

The current release is **ArrayReader 1.3.4** (Windows x64, 2027-01-01). The previous 1.3.3 release remains available unchanged. Go to [all releases](https://github.com/hachimi-auv/ArrayReader/releases) or [the latest release](https://github.com/hachimi-auv/ArrayReader/releases/latest).

| Download | What it is | Size (bytes) |
|---|---|---:|
| [ArrayReader-1.3.4-win-x64-setup.exe](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.3.4/ArrayReader-1.3.4-win-x64-setup.exe) | Windows x64 installer (Simplified Chinese / English wizard); recommended for most users | 54,917,065 |
| [ArrayReader-1.3.4-win-x64.zip](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.3.4/ArrayReader-1.3.4-win-x64.zip) | Portable Windows x64 package. Extract the whole archive and keep `_internal` next to `ArrayReader.exe` | 78,201,228 |
| [fw-L1-V1-mini-v1.1.0 release](https://github.com/hachimi-auv/ArrayReader/releases/tag/fw-L1-V1-mini-v1.1.0) | L1 V1-mini **1.1.0 dual-target candidate** for layout01: H750VB / H743VI normal builds (BIN/HEX + manifests + build records + guides). Pre-release; hardware unverified; no production signature, catalog or online update | — |
| [fw-L1-V1-mini-v1.0.1 release](https://github.com/hachimi-auv/ArrayReader/releases/tag/fw-L1-V1-mini-v1.0.1) | Historical L1 V1-mini firmware 1.0.1 candidate for older wiring: `firmware.bin` (56,128 bytes) and `firmware.hex` (157,963 bytes); **not for layout01 hardware** | — |

This release attaches the installer and portable ZIP; the changes are summarised below. The signed Stable software update catalog is published at `distribution/software/stable.json` and is the authoritative list of online update offers; the software-only production key `arrayreader-software-prod-2026` (fingerprint `3f581758f7f82609d3f980142b88027c575a237ed2fce0eaf83e4ba941327cb4`) verifies it. The current catalog is sequence 6, issued 2027-01-01T04:03:12Z and valid until 2027-06-30T04:03:12Z, listing the 1.3.4 installer and portable ZIP; 1.3.4 online updates are enabled through the signed catalog.

Checksums for the main downloads:

- installer: `0ad2d10fd94ab5f1e98c6ffa77155513412fc9b7e0f4ca3ef9dd85abb12d042a`
- portable ZIP: `b40261425b9c7e756171a2d15cd33bdf566f775f7d6209a98c9414e6b7372a9f`
- `ArrayReader.exe` inside the package: `f4815e136941be43ce542c79fddf25057fee04013e8d5de4fdf97210d4760f0b`

The packages are not code-signed. Windows may show a SmartScreen warning; verify the SHA-256 before running. The installer was compiled with Inno Setup 6.7.3 but has not been installed, upgraded or uninstalled on a clean machine; candidate-package real acceptance is still pending. The portable archive is the fallback if you prefer not to run an installer.

### Firmware 1.1.0 candidate (pre-release, hardware unverified)

Following the offline dual-firmware and distribution acceptance, the repository now publishes the [`fw-L1-V1-mini-v1.1.0` pre-release](https://github.com/hachimi-auv/ArrayReader/releases/tag/fw-L1-V1-mini-v1.1.0) for **L1 V1-mini / layout01**: H750VB (`STM32H750VBT6`, 128 KiB) and H743VI (`STM32H743VIT6`, 2048 KiB), app 1.1.0 / protocol 1.1, normal builds. The release includes target-specific BIN/HEX, manifests, build records, bilingual maintainer `FLASH_GUIDE`s and `FW-SHA256SUMS.txt`. It is an offline-verified candidate only: **not hardware-tested, not production-signed and not an automatic-update source**; no production key, trust store, signed catalog or `.arfw` package is included. Desktop 1.3.4 and the web app keep firmware writes disabled. The old 1.0.1 candidate remains historical for older wiring and must not be flashed to layout01 hardware.

## Changes in 1.3.4

1.3.4 adds Update and Interaction Fixes 01 on top of the published 1.3.3. It uses a new version number, build date 2027-01-01 and a new tag; 1.3.3 and earlier release assets are unchanged.

- **Update-handoff concurrency and duplicate-exit protection**: one handoff task per update plan; other windows only reuse/follow progress or fail explicitly, without a second launch or a false exit. Only a trusted confirmed start lets the initiating window exit once. Active foreign, corrupt, uncertain or access-denied records keep protection with Re-check / View details; concurrent lock/state read conflicts use bounded write retries without changing ownership. The monitor remains until the installer process tree ends (Job Object, parent/child PID and time-window checks, named mutex).
- **Launcher readiness confirmation and non-blocking reuse/preparing notices**: after Exit and install, the window exits only after trusted same-task readiness (identity, `launch_token`, original PID, launcher ownership, consistent lock/arguments, status `waiting` or a later stage); slow preparation stays open in a recoverable pending state (about 3 s notice; about 60 s or early failure safely fails and keeps the workspace; late readiness still closes once). Ordinary reuse/preparing cases no longer show a `QMessageBox` or log ERROR; they use concise non-modal status-bar/details notices that do not steal focus or exit. Genuine failures still show the reason.
- **Cancellation consistency and late-install protection**: each attempt has an independent cancel-signal file and launcher acknowledgement (ack), separate from lock/state that may be held read-only. The PowerShell launcher re-checks cancellation and ownership at initialization, around verification and waiting for the original process, and before actually starting the installer; confirmed cancellation writes an ack, exits and installs nothing. Cancellation intent is strictly separated from confirmed cancellation; lock/state holds, permission failures, unreadable lock, late `waiting`, old-generation writeback, close during withdrawal, 63-second timeout and cancellation after installer start follow safe rules. No force-kill, lock deletion or skipped verification; an already-started installer is never reported as stopped.
- **Status-bar task item, non-modal details and sidebar four-state behavior**: background update jobs replace the status chip while active with a task item (custom progress/activity line; accessible narrow layout), open non-modal details on click/Enter/Space, and offer quick cancel/retry/install on right-click. Details cover checking, downloading, verifying, Ready, cancelled, failed, handoff and blocked states. Clicking the current sidebar page only toggles the sidebar; clicking another valid page navigates and keeps the current expanded/collapsed state; More-menu entries, disabled items, settings dialogs, layout reflow, narrow drawers, minimize/restore and multi-board switching never silently expand it.
- **Versions and compatibility**: application version, build metadata, source READMEs, manuals and changelogs move to 1.3.4 (build date 2027-01-01); the installer boundary 01 fixes and existing update preferences remain unchanged. 1.3.4 is unsigned. The bilingual comment audit does not fully pass (2,875/2,882 docstrings and 2,423/3,925 comment blocks; 7 single-language docstrings and 1,502 single-language comment blocks are pre-existing comment-standard gaps); this has no runtime effect and product assertions were not relaxed. See [CHANGELOG.md](CHANGELOG.md) for details.

## What it is for

- Reads a **12 × 12 passive resistive sensor array** (12 row leads, 12 column leads) through the L1 V1-mini board and draws a heatmap, selected-point values and time series.
- Records, replays and exports data (raw frames, index, temperature events, matrix and point CSV). The CSV export wizard supports long recordings and streamed output to a chosen directory without publishing drafts or changing the current playback or selection.
- **Sensor library, profiles and wiring**: keep reusable sensor profiles that load wiring, curve version and resistance settings together; browse the sensor library; map board ports to sensor rows/columns with manual edits or optional swipe-assisted recognition; and record per-row line resistance, R₀ baselines and temporary tare. Compensation remains off, line resistance is recorded only and not deducted, and a 12×12 board can present a 9×9 logical array with confirmed-unused channels.
- **Workbench and simulation**: a board centre for selecting and starting simulated boards, a custom whole-frame rate editor, an in-app tutorial, left activity rail with font scaling, shared timeline, context tooltips and offline help.
- Imports a sensor calibration curve and estimates pressure from resistance only when the curve matches the sensor; uncalibrated points stay visibly uncalibrated.
- Shows MCU die temperature separately from sensor temperature (L1 V1-mini: MCU die temperature only; sensor temperature is not equipped).
- **Software update centre**: signed catalogues from a local file or HTTPS plus the official Stable source; Stable (default) and voluntary Beta channels; semantic-version/platform/protocol filtering; streamed download progress, cancel/retry and cache/tamper checks; user-controlled download and installation, including an optional tier-3 background download with a status-bar task item and non-modal details (tier-4 update-on-exit remains disabled). The production software key and signed Stable catalog are configured. Networking is off by default and only happens after explicit consent; normal cold starts check once without opening dialogs, and background download occurs only when tier 3 is selected and the app is idle; Beta is not launched.
- **Extensions centre**: built-in L1 V1-mini and SIM support resources work offline; signed `.arboard` packages can be imported offline, verified for signature/digests/compatibility, updated, rolled back, disabled or restored to built-in. Acquisition locks the running version, and a staged version is enabled only by explicit user confirmation.
- Firmware centre with a signed-catalogue workflow, download verification and a simulator; it does not perform real L1 firmware writes.
- Same window, same program: 简体中文 and English switch at runtime; 14 built-in themes (plus Follow System) with a searchable picker and preview; File/Edit/View/Device/Simulation/Go/Help menus, command search, shared timeline, context tooltips and offline help; SMIL brand artwork and a fixed multi-size application icon.
- Offline SIM profiles (24 × 40, 32 × 32, 100 × 100 and small test fixtures) let you try the interface without a board.

## Quick start

1. Download the installer or the portable ZIP from the release table above. For the ZIP, extract the whole `ArrayReader-1.3.4-win-x64` folder; do not take out a bare EXE.
2. Start `ArrayReader.exe`. On first start choose 简体中文 or English on the welcome page. You can change it later from Settings → Language or Ctrl+Shift+P → Language / 语言.
3. No hardware? Use the board centre or the Welcome page to choose a simulated board and start it explicitly; the in-app tutorial walks through a first heatmap. Offline demos can also be opened from the examples menu.
4. With the L1 V1-mini board, read the [L1 V1-mini quick start card](10_用户手册/02_L1_V1-mini_快速使用.md) ([English](10_用户手册/en-US/l1.md)) first. Check board ID and hardware revision before selecting firmware.
5. Need to run from source? Use Windows x64, CPython 3.13.15 and `01_通用上位机/源码/requirements.lock.txt`; then `python -B 01_通用上位机/源码/main.py`. The [source README](01_通用上位机/源码/README.en.md) has the details.

## Current hardware and compatibility

L1 V1-mini is a 12 × 12 board with 12 row leads and 12 column leads (24 ports), forward row-drive / column-receive only, with `ctia_adc` readout. The [hardware design files](hardware/L1/V1-mini/README.md) are a design-validation layout. The historical 1.0.1 firmware candidate (`build_id dual01-1.0.1`, protocol 1.1) targets earlier wiring and is **not compatible** with it. The 1.1.0 dual-target pre-release (H750VB/H743VI, layout01) is an offline-verified, **hardware-unverified** candidate for this layout; no firmware is yet hardware-validated for the published layout. SIM boards (model 0xFF01) are virtual-only and for simulation/playback. Other boards or revisions are not registered by default and cannot be controlled. Signed external board-support packages are extension inputs, not additional officially supported hardware; they must match the reported board identity, protocol, mapping, firmware range and host, and do not enable real hardware writes.

See [board compatibility](docs/board-compatibility.md) for the table, rules and source-of-truth links (English).

## What is verified, and what is not

Verified for 1.3.4 by local source-level/offline tests and package checks:

- **Update and interaction fixes (1.3.4)**: the final rework-04 regression passed 15 steps with 16 checks true (cancellation 14 cases including 4 real PowerShell + no-install C# stand-in cases; original handoff 12, barrier 14, window 7, confirm 13, core 10, legacy update UI 10, statusbar 7, background 12, repair05 5, sidebar 25, case10 20 runs, main acceptance 03/04/05). The real installer was never started. The final 15-step run was before the version bump; functional source/test hashes did not change during packaging. After the version bump, 10 installer-related suites passed 66/66 (including the real Inno Setup 6.7.3/Restart Manager read-only query probe and isolated full `.iss` ISCC syntax compile), and version-sensitive tests passed 51/51 (tutorial 9/9, bilingual validator 19/19, bilingual02 rework 23/23). This is isolated/stand-in verification, not real installer or real-upgrade acceptance.
- **Static and resource checks**: bilingual checks pass (4,141 keys each in Chinese and English; 17 help entries); installer source static checks pass 83/83. **The bilingual comment audit did not fully pass**: 2,875/2,882 docstrings and 2,423/3,925 comment blocks are bilingual (7 single-language docstrings and 1,502 single-language comment blocks are pre-existing comment-standard gaps). This documented quality gap has no runtime effect; product assertions were not relaxed.
- **Package 1.3.4**: installer 54,917,065 bytes (SHA-256 `0ad2d10fd94ab5f1e98c6ffa77155513412fc9b7e0f4ca3ef9dd85abb12d042a`), portable ZIP 78,201,228 bytes (SHA-256 `b40261425b9c7e756171a2d15cd33bdf566f775f7d6209a98c9414e6b7372a9f`), package EXE 9,080,364 bytes (SHA-256 `f4815e136941be43ce542c79fddf25057fee04013e8d5de4fdf97210d4760f0b`). The EXE reports `ArrayReader 1.3.4 (2027-01-01) protocol 1.0`; FileVersion 1.3.4.0; installer ProductVersion 1.3.4; both are `NotSigned`. ZIP: 375 entries, CRC all pass, all entries use the `ArrayReader-1.3.4-win-x64/` prefix, ZIP/stage contents match and the unpacked package is 375 files / 184,971,834 bytes. Packaging-side release verification passed 52 checks; the 1.3.3 and earlier release folders (3,371 files) are byte-identical. Independent checks confirmed the installer/ZIP/EXE SHA-256 values, `SHA256SUMS.txt` 7/7, ZIP CRC/payload equality, unchanged files and self-check 10/10 in each locale at source, candidate, stage and extracted levels (8 reports).
- **Web round 08 + distribution recheck 01 and firmware 1.1.0 candidate (2027-01-02)**: the web workbench was deployed from commit `5be66e2` (workflow run `53281519034`); typecheck/build, 25 unit files 450/450, full headless-Chrome E2E 112/112 and GitHub Actions build + Pages deploy passed, and C independently reran W unit 17/17 and independent probe 15/15. The L1 V1-mini 1.1.0 dual-target candidate passed 8/8 build checks and C's 46/46 per-item re-verification (A-01…A-08); it remains offline-only, hardware-unverified and non-writable. Real hardware, real Web Serial, physical high-refresh displays and native file pickers were not validated.
- Firmware 1.1.0 (dual-target H750VB/H743VI, layout01) is an independently versioned **offline-verified candidate**; it is not part of the desktop 1.3.4 package and is not hardware-validated. The historical 1.0.1 candidate remains for older wiring. Build success is not hardware validation.

Release verification: both host-v1.3.4 attachments were anonymously downloaded with matching size and SHA-256; the signed Stable catalog (sequence 6, 2,621 bytes, SHA-256 `9baf9a74fd2fc677e5379630aad70e5c6a6436f351f34047cdd050ad1eca8f74`) was anonymously read back byte-identically and verified with the production key (`arrayreader-software-prod-2026`); formal preflight for a declared 1.3.3 target passed all 72 checks for the installer and portable forms. Installed 1.3.3 clients can use the official catalog; the installed-client GUI prompt/download itself was not exercised.

Not verified: real L1 hardware, USB/UART transport, physical hot-plug, measurement accuracy or long-term stability; actual installer install/upgrade/uninstall, candidate-package real acceptance (1.3.3/1.3.2/1.3.1→1.3.4, same-version repair, `/LOG` retention, preference keep/change, native wizard DPI/long paths/silent/cancel/retry/first-run language) or SmartScreen behaviour; real running-instance handoff and real desktop high-DPI, ACL/antivirus, physical keyboard/mouse and focus behaviour for the new update-handoff, launcher-readiness, cancellation and late-install paths; real process-tree/Job Object monitoring with an actual installer; real old-version launcher residue; real Restart Manager multi-instance/multi-user close handshakes; mixed-DPI on real displays; macOS/Linux/arm64; real HTTPS catalogue redirect/certificate edge cases; component updates on real hardware; an installed 1.3.3 client discovering, downloading and verifying 1.3.4 through the official catalog (and 1.3.4 not offering another update); real-device/user-interface integration of the workbench 01 features, including real swipe gestures and physical line-resistance/R₀/tare semantics (compensation remains off); multi-hour/day runs; and the historical external C shared-fixture suite was not rerun. Previously recorded open issues H03, H04 (host) and F06, F07 (firmware) were not separately retested.

**Firmware caution:** 1.1.0 is an offline-verified candidate, not hardware-validated. The board-side write path remains disabled (`hardware_writes=false`, no update capability declared). Do not flash raw BIN/HEX from the app or without matching the fitted MCU target; an authorised maintainer must use the board-specific SWD procedure and the release `FLASH_GUIDE`. The historical 1.0.1 candidate must not be used on layout01 hardware. Read [firmware README](03_板卡/L1/V1-mini/固件/README.md) ([English](03_板卡/L1/V1-mini/固件/README.en.md)) before use.

## Documentation

- [Software user guide](10_用户手册/01_软件使用说明.md) ([English](10_用户手册/en-US/software.md))
- [Sensor profiles and power-on reuse](10_用户手册/15_传感器档案与上电复用.md) ([English](10_用户手册/en-US/sensor_profiles.md))
- [Wiring mapping and swipe recognition](10_用户手册/14_接线映射与划线识别.md) ([English](10_用户手册/en-US/wiring_mapping.md))
- [Small array on a large board](10_用户手册/16_大板接小阵列.md) ([English](10_用户手册/en-US/small_array.md))
- [Board centre and simulation](10_用户手册/11_板卡中心与仿真.md) ([English](10_用户手册/en-US/boards.md))
- [Custom whole-frame rate](10_用户手册/13_自定义帧率.md) ([English](10_用户手册/en-US/frame_rate.md))
- [CSV export and long recordings](10_用户手册/12_CSV导出与长记录.md) ([English](10_用户手册/en-US/csv_export.md))
- [Tutorial](10_用户手册/17_使用教程.md) ([English](10_用户手册/en-US/tutorial.md))
- [L1 V1-mini quick start card](10_用户手册/02_L1_V1-mini_快速使用.md) ([English](10_用户手册/en-US/l1.md))
- [Installation, update and recovery notes](docs/install-update.md)
- [Hardware design files — L1 V1-mini](hardware/L1/V1-mini/README.md) · [SCH](SCH/README.md) · [PCB](PCB/README.md)
- [Board compatibility](docs/board-compatibility.md)
- [Firmware README](03_板卡/L1/V1-mini/固件/README.md) ([English](03_板卡/L1/V1-mini/固件/README.en.md))
- [Firmware 1.1.0 candidate release](https://github.com/hachimi-auv/ArrayReader/releases/tag/fw-L1-V1-mini-v1.1.0) · [Release notes and flash guide](09_发布/板端/L1/V1-mini/1.1.0/RELEASE_NOTES.en.md)
- [Signed Stable software update catalog](distribution/software/stable.json)
- [Change log](CHANGELOG.md) · [Sharing notes](docs/share.md)

## Repository layout

| Path | Contents |
|---|---|
| `01_通用上位机/源码/` | Windows desktop source (Python 3.13 / PySide6 6.12): protocol, acquisition, recording, calibration, software update/extension centres, firmware centre, tests and installer source |
| `01_通用上位机/主题/` | Fourteen theme JSON files |
| `03_板卡/L1/V1-mini/固件/` | L1 V1-mini firmware 1.0.1 candidate source, tests and bilingual docs |
| `09_发布/板端/L1/V1-mini/1.0.1/` | Historical tracked candidate `firmware.bin` and `firmware.hex` for older wiring |
| `09_发布/板端/L1/V1-mini/1.1.0/` | Tracked 1.1.0 dual-target candidate BIN/HEX, manifests, build records, maintainer flash guide, release notes and checksums (hardware unverified) |
| `10_用户手册/` | Chinese help pages, English pages in `en-US/`, and `帮助索引.json` |
| `12_软件更新分发/` | Maintainer offline software-update tool and bilingual instructions (key/sign/verify; private keys are never stored here) |
| `distribution/software/` | Signed official Stable software-update catalog (production public key) |
| `hardware/L1/V1-mini/` | Editable EasyEDA Pro design files for the L1 V1-mini 12 × 12 board, plus hardware notes and design-validation cautions |
| `SCH/` | Schematic browsing entrance with direct links to the five sheets under `hardware/` |
| `PCB/` | PCB browsing entrance with a direct link to the PCB source under `hardware/` |

### Not published in this repository

This public repository is a curated subset of the maintainer's local workspace. Three numbered folders from that workspace are intentionally not published:

- `06_传感器与标定/` — original measurement curves and calibration archives. It was empty when this note was added; Git does not track empty directories.
- `07_公共资料/` — third-party component manuals and interface/driver reference material, not redistributed here because of size and third-party redistribution terms.
- `08_验证/` — internal verification evidence, logs, screenshots and local release-package archives.

Some source READMEs under `01_通用上位机/源码/` refer to `08_验证/...` as a local packaging or regression-evidence path. Those paths exist only in the maintainer's local workspace; they are not needed to build or use the published source, desktop releases, firmware or web app.

## Keywords / 搜索关键词

resistive sensor array · passive sensor matrix · 12 × 12 array · sensor readout · data acquisition · resistance heatmap · pressure mapping · 无源电阻传感器阵列 · 电阻阵列 · 阵列读出 · 压力分布 · 数据采集 · 温度遥测 · Windows 上位机 · L1 V1-mini · STM32H743 · PySide6 · 中英双语

## Access and licence

This repository is public: anyone can view the source and download the releases. No project open-source licence has been selected. See [LICENSE-ArrayReader.txt](01_通用上位机/源码/assets/licenses/LICENSE-ArrayReader.txt) and [THIRD_PARTY_NOTICES.txt](01_通用上位机/源码/assets/licenses/THIRD_PARTY_NOTICES.txt); third-party components remain under their own licences.
