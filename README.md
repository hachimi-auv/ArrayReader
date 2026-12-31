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

[Open ArrayReader Web](https://hachimi-auv.github.io/ArrayReader/) — a browser workbench for simulated and Web Serial array readout. No installation or account is required: choose a simulated board or connect a local readout board, view heatmaps, reuse sensor profiles, save records and download CSV.

- Recommended: a current desktop version of Chrome or Edge on Windows. Connecting a real board needs Web Serial in a secure context (the HTTPS site or localhost); choose the serial port manually in the browser prompt on first connection. Browsers without Web Serial can still use simulated boards, profiles, replay and CSV export.
- Experimental data, sensor profiles and recordings stay in this browser by default. The web app has no account, telemetry or backend and does not upload your data. Clearing site data or switching browser/device does not carry local items over; export anything you need to keep.
- Long acquisitions, firmware work and desktop-only features are best handled by the desktop app. Desktop downloads and manuals remain available in [Download](#download) and [Documentation](#documentation).

## Download

The current release is **ArrayReader 1.3.2** (Windows x64, 2026-12-30). The previous 1.3.1 release remains available unchanged. Go to [all releases](https://github.com/hachimi-auv/ArrayReader/releases) or [the latest release](https://github.com/hachimi-auv/ArrayReader/releases/latest).

| Download | What it is | Size (bytes) |
|---|---|---:|
| [ArrayReader-1.3.2-win-x64-setup.exe](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.3.2/ArrayReader-1.3.2-win-x64-setup.exe) | Windows x64 installer (Simplified Chinese / English wizard); recommended for most users | 54,782,797 |
| [ArrayReader-1.3.2-win-x64.zip](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.3.2/ArrayReader-1.3.2-win-x64.zip) | Portable Windows x64 package. Extract the whole archive and keep `_internal` next to `ArrayReader.exe` | 78,032,692 |
| [fw-L1-V1-mini-v1.0.1 release](https://github.com/hachimi-auv/ArrayReader/releases/tag/fw-L1-V1-mini-v1.0.1) | L1 V1-mini firmware 1.0.1 candidate: `firmware.bin` (56,128 bytes) and `firmware.hex` (157,963 bytes) | — |

This release attaches the installer and portable ZIP; the changes are summarised below. The signed Stable software update catalog is published at `distribution/software/stable.json` and is the authoritative list of online update offers; the software-only production key `arrayreader-software-prod-2026` (fingerprint `3f581758f7f82609d3f980142b88027c575a237ed2fce0eaf83e4ba941327cb4`) verifies it. The current catalog is sequence 4, issued 2026-12-29T17:34:23Z and valid until 2027-06-27T17:34:23Z, listing the 1.3.2 installer and portable ZIP.

Checksums for the main downloads:

- installer: `654c9c9fbc98b5c3914c9cd02732969ab634e145f92d887c0fbb6a205c365a9d`
- portable ZIP: `80bcbd89ffdd40b99bdad3f270313f88648c23345888c07066c0b09e42ed667f`
- `ArrayReader.exe` inside the package: `6e6bdb8789347e6628375b60780ae0dcf5c19392e792363cec6e012f4114ab27`

The packages are not code-signed. Windows may show a SmartScreen warning; verify the SHA-256 before running. The installer was compiled with Inno Setup 6.7.3 but has not been installed, upgraded or uninstalled on a clean machine. The portable archive is the fallback if you prefer not to run an installer.

## Changes in 1.3.2

1.3.2 adds the workbench 01 feature set and its lead-acceptance rework on top of the published 1.3.1. It uses a new version number, build date 2026-12-30 and a new tag; 1.3.1 and earlier release assets are unchanged.

- **Workbench 01 feature set**: a board centre for selecting and explicitly starting simulated boards; a sensor library and reusable sensor profiles that load wiring, curve version and resistance settings together; manual port-wiring mapping with optional swipe-assisted recognition; a custom whole-frame rate editor; a CSV export wizard with streamed output for long recordings; 9×9 small-array views on the 12×12 board with confirmed-unused channels; an in-app tutorial; and matching Chinese/English manuals for these workflows.
- **Mapping source unified (P0)**: after applying or clearing a profile, changing wiring, recording and current-frame export use one effective mapping. Choosing another profile or reordering same-size mappings no longer reuses stale wiring; mismatches fail explicitly without starting capture/recording, and failures roll back completely. The previous last frame keeps its original snapshot and replay stays independent.
- **Nested wiring and 9×9 wizard (P1)**: choosing wiring or swiping inside a profile returns a result only after an explicit “Use this wiring” on a valid draft (a swipe candidate also needs a checked candidate and user confirmation). Cancel, Esc, close, no click, no candidate or a cancelled parent leaves the board unchanged. The 9×9 subset wizard pre-fills the actual size and known/unknown channels; manual 9×9 wiring remains available independently.
- **Background update download and non-modal strip**: update tier 3 (“Download automatically, ask before installing”) downloads and verifies in the background after a normal cold-start check when online checks are authorised, the source/trust are usable and the app is idle. When finished, a non-modal strip offers Install / Later / Open location without stealing focus or stopping capture/recording. Install still enters the existing confirmation; tier 4 (install on exit) remains disabled, and “Check now” does not start a background download.
- **Line resistance, R₀ and temporary tare**: the main window adds “Line resistance and tare…” with Line resistance, R₀ baselines and Temporary tare tabs: per-row values, save/restore/delete baselines, manual/current-frame tare and undo, recording freeze and replay from the frozen snapshot. Compensation stays off; line resistance is recorded only and not deducted; numeric CSV pressure columns keep the curve convention and carry an export note.
- **Bilingual and version updates**: fixed 5 labels that remained Chinese after switching to English in the sensor-library view, rate editor and recording strip. Application version, build metadata, manuals and changelogs move to 1.3.2; protocol 1.0, the recording format, firmware update state machine and firmware/component trust scopes are unchanged. No new firmware. The bilingual comment audit does not fully pass in this build (2,714 of 2,718 docstrings and 2,340 of 3,665 comment blocks are bilingual; the gap comes from workbench 01 additions). It does not affect runtime behaviour and no product assertion was relaxed. See [CHANGELOG.md](CHANGELOG.md) for details.

## What it is for

- Reads a **12 × 12 passive resistive sensor array** (12 row leads, 12 column leads) through the L1 V1-mini board and draws a heatmap, selected-point values and time series.
- Records, replays and exports data (raw frames, index, temperature events, matrix and point CSV). The CSV export wizard supports long recordings and streamed output to a chosen directory without publishing drafts or changing the current playback or selection.
- **Sensor library, profiles and wiring**: keep reusable sensor profiles that load wiring, curve version and resistance settings together; browse the sensor library; map board ports to sensor rows/columns with manual edits or optional swipe-assisted recognition; and record per-row line resistance, R₀ baselines and temporary tare. Compensation remains off, line resistance is recorded only and not deducted, and a 12×12 board can present a 9×9 logical array with confirmed-unused channels.
- **Workbench and simulation**: a board centre for selecting and starting simulated boards, a custom whole-frame rate editor, an in-app tutorial, left activity rail with font scaling, shared timeline, context tooltips and offline help.
- Imports a sensor calibration curve and estimates pressure from resistance only when the curve matches the sensor; uncalibrated points stay visibly uncalibrated.
- Shows MCU die temperature separately from sensor temperature (L1 V1-mini: MCU die temperature only; sensor temperature is not equipped).
- **Software update centre**: signed catalogues from a local file or HTTPS plus the official Stable source; Stable (default) and voluntary Beta channels; semantic-version/platform/protocol filtering; streamed download progress, cancel/retry and cache/tamper checks; user-controlled download and installation, including an optional tier-3 background download with a non-modal strip (tier-4 update-on-exit remains disabled). The production software key and signed Stable catalog are configured. Networking is off by default and only happens after explicit consent; normal cold starts check once without opening dialogs, and background download occurs only when tier 3 is selected and the app is idle; Beta is not launched.
- **Extensions centre**: built-in L1 V1-mini and SIM support resources work offline; signed `.arboard` packages can be imported offline, verified for signature/digests/compatibility, updated, rolled back, disabled or restored to built-in. Acquisition locks the running version, and a staged version is enabled only by explicit user confirmation.
- Firmware centre with a signed-catalogue workflow, download verification and a simulator; it does not perform real L1 firmware writes.
- Same window, same program: 简体中文 and English switch at runtime; 14 built-in themes (plus Follow System) with a searchable picker and preview; File/Edit/View/Device/Simulation/Go/Help menus, command search, shared timeline, context tooltips and offline help; SMIL brand artwork and a fixed multi-size application icon.
- Offline SIM profiles (24 × 40, 32 × 32, 100 × 100 and small test fixtures) let you try the interface without a board.

## Quick start

1. Download the installer or the portable ZIP from the release table above. For the ZIP, extract the whole `ArrayReader-1.3.2-win-x64` folder; do not take out a bare EXE.
2. Start `ArrayReader.exe`. On first start choose 简体中文 or English on the welcome page. You can change it later from Settings → Language or Ctrl+Shift+P → Language / 语言.
3. No hardware? Use the board centre or the Welcome page to choose a simulated board and start it explicitly; the in-app tutorial walks through a first heatmap. Offline demos can also be opened from the examples menu.
4. With the L1 V1-mini board, read the [L1 V1-mini quick start card](10_用户手册/02_L1_V1-mini_快速使用.md) ([English](10_用户手册/en-US/l1.md)) first. Check board ID and hardware revision before selecting firmware.
5. Need to run from source? Use Windows x64, CPython 3.13.15 and `01_通用上位机/源码/requirements.lock.txt`; then `python -B 01_通用上位机/源码/main.py`. The [source README](01_通用上位机/源码/README.en.md) has the details.

## Current hardware and compatibility

L1 V1-mini is a 12 × 12 board with 12 row leads and 12 column leads (24 ports), forward row-drive / column-receive only, with `ctia_adc` readout. Its firmware in this tree is 1.0.1 (`build_id dual01-1.0.1`, protocol 1.1). SIM boards (model 0xFF01) are virtual-only and for simulation/playback. Other boards or revisions are not registered by default and cannot be controlled. Signed external board-support packages are extension inputs, not additional officially supported hardware; they must match the reported board identity, protocol, mapping, firmware range and host, and do not enable real hardware writes.

See [board compatibility](docs/board-compatibility.md) for the table, rules and source-of-truth links (English).

## What is verified, and what is not

Verified for 1.3.2 by local source-level/offline tests and package checks:

- After packaging, 22 targeted regression suites passed: 358/358 countable cases, including installer source/state/wait/cleanup checks, bilingual/validator suites, workbench rail/sensor-library/rate/recording/tutorial/profile/small-array suites, and focused P0/P1/05/12 integration checks. The full workbench 01 lead-acceptance rework regression was completed before packaging; the packaging round did not rerun the older 56-file release matrix.
- Static and resource checks: 4,092 bilingual resource keys; 17 help entries with 17 English help pages; installer static checks 78/78; self-check 10/10 in Chinese and 10/10 in English at source, stage and extracted-package levels (six runs). **The bilingual comment audit did not fully pass**: 2,714/2,718 docstrings and 2,340/3,665 comment blocks are bilingual (1,325 English-only comments and 4 single-language docstrings from the workbench 01 additions). This documented quality gap has no runtime effect; product assertions were not relaxed.
- Package 1.3.2: installer 54,782,797 bytes (SHA-256 `654c9c9fbc98b5c3914c9cd02732969ab634e145f92d887c0fbb6a205c365a9d`), portable ZIP 78,032,692 bytes (SHA-256 `80bcbd89ffdd40b99bdad3f270313f88648c23345888c07066c0b09e42ed667f`), package EXE 8,955,448 bytes (SHA-256 `6e6bdb8789347e6628375b60780ae0dcf5c19392e792363cec6e012f4114ab27`). The EXE reports `ArrayReader 1.3.2 (2026-12-30) protocol 1.0`; FileVersion 1.3.2.0; installer ProductVersion 1.3.2; both are `NotSigned`. ZIP: 375 files/entries, CRC all pass, all entries use the `ArrayReader-1.3.2-win-x64/` prefix, and stage/extracted bytes match. Packaging-side release verification passed 52 checks; the 1.3.1 and earlier release folders (2,607 files) are byte-identical. Independent checks confirmed the installer/ZIP/EXE SHA-256 values, `SHA256SUMS.txt` 7/7, ZIP CRC/payload equality and the 2,607 unchanged files.
- Firmware remains the independently versioned 1.0.1 candidate; no new firmware is included. Build success is not hardware validation.

Release verification: both host-v1.3.2 attachments were anonymously downloaded with matching size and SHA-256; the signed Stable catalog (sequence 4, 2,521 bytes, SHA-256 `03d55ea53b5cacb34e6b5bb8d4e1a0244bef51aa00a0f96a3124ed833cab066b`) was anonymously read back byte-identically and verified with the production key (`arrayreader-software-prod-2026`); formal preflight for a declared 1.3.1 target passed all 72 checks for the installer and portable forms. Installed 1.3.1 clients can open Software Updates, enable online checks and use the official catalog; the installed-client prompt/download itself was not exercised.

Not verified: real L1 hardware, USB/UART transport, physical hot-plug, measurement accuracy or long-term stability; actual installer install/upgrade/uninstall or SmartScreen behaviour; native wizard DPI, long paths, keyboard/silent/cancel/uninstall and first-run language; real Restart Manager, multi-instance/multi-user close handshakes and further residual file-protocol race windows; mixed-DPI on real displays; macOS/Linux/arm64; real HTTPS catalogue redirect/certificate edge cases; component updates on real hardware; an installed 1.3.1 client discovering and downloading 1.3.2 through the official Stable catalog end to end (and a 1.3.2 client not offering another update); real-device/user-interface integration of the workbench 01 round, including real swipe gestures and physical line-resistance/R₀/tare semantics (compensation remains off); multi-hour/day runs; and the historical external C shared-fixture suite was not rerun in this round. Previously recorded open issues H03, H04 (host) and F06, F07 (firmware) were not separately retested in this round.

**Firmware caution:** 1.0.1 is an offline-verified candidate. The board-side write path is disabled (`hardware_writes=false`, no update capability declared). Do not flash raw BIN/HEX or change BOOT options on a working board; a maintainer must use the board-specific SWD procedure. Read [firmware README](03_板卡/L1/V1-mini/固件/README.md) ([English](03_板卡/L1/V1-mini/固件/README.en.md)) before use.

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
