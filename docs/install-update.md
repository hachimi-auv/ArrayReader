# Installation, update and recovery notes

English · [简体中文](install-update.zh-CN.md)

> Current release: **ArrayReader 1.3.2** (Windows x64, 2026-12-30). The installer and portable ZIP are on GitHub Releases. Source/offline checks and package self-checks passed; the installer has not been run on a clean machine, real hardware is not validated, and the bilingual comment audit is a documented gap. The previous 1.3.1 release and assets are unchanged.

## Download and install

- **Installer (recommended):** [ArrayReader-1.3.2-win-x64-setup.exe](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.3.2/ArrayReader-1.3.2-win-x64-setup.exe), 54,782,797 bytes, SHA-256 `654c9c9fbc98b5c3914c9cd02732969ab634e145f92d887c0fbb6a205c365a9d`. The Inno Setup 6.7.3 wizard offers 简体中文 / English and installs per-user.
- **Portable ZIP:** [ArrayReader-1.3.2-win-x64.zip](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.3.2/ArrayReader-1.3.2-win-x64.zip), 78,032,692 bytes, SHA-256 `80bcbd89ffdd40b99bdad3f270313f88648c23345888c07066c0b09e42ed667f`. Extract the whole `ArrayReader-1.3.2-win-x64` folder and keep `_internal` next to `ArrayReader.exe`.
- **Package EXE (inside the ZIP):** 8,955,448 bytes, SHA-256 `6e6bdb8789347e6628375b60780ae0dcf5c19392e792363cec6e012f4114ab27`. The installer and portable ZIP are the two release attachments; their checksums are listed above.
- **All releases:** [github.com/hachimi-auv/ArrayReader/releases](https://github.com/hachimi-auv/ArrayReader/releases). 1.3.2 supersedes 1.3.1; 1.3.1, 1.3.0, 1.2.2, 1.2.1, 1.2.0, 1.1.0 and the old 1.0.0 ZIP remain available as historical releases.

The packages are not code-signed, so Windows may show a SmartScreen prompt. Check the SHA-256 before running (PowerShell: `Get-FileHash .\ArrayReader-1.3.2-win-x64-setup.exe -Algorithm SHA256`). The installer was compiled but an actual install, upgrade and uninstall have not yet been verified; the portable ZIP is the fallback.

## Changes in 1.3.2

- **Workbench 01 feature set**: board centre for choosing and starting simulated boards; a sensor library and reusable profiles loading wiring, curve version and resistance settings; manual port-wiring mapping and optional swipe-assisted recognition; whole-frame rate editor; CSV export wizard with streamed long-record output; 9×9 small-array views on the 12×12 board; in-app tutorial; and matching Chinese/English manuals.
- **Mapping and wiring correctness (P0/P1)**: profile apply/clear, wiring, recording and current-frame export use one effective mapping; profile switches and same-size reordering cannot reuse stale wiring; mismatches block capture/recording and roll back. Nested wiring returns only after an explicit “Use this wiring” on a valid draft; cancel/Esc/close/no candidate leave the board unchanged. The 9×9 wizard pre-fills the actual size and known/unknown channels; manual 9×9 wiring remains independent.
- **Background update download**: tier 3 (“Download automatically, ask before installing”) may download and verify after a normal cold-start check when online checks are authorised, the source/trust are usable and the app is idle; a non-modal strip offers Install / Later / Open location without stopping capture/recording. Tier 4 (install on exit) remains disabled; “Check now” never starts a background download.
- **Line resistance, R₀ and temporary tare**: the main window adds “Line resistance and tare…” (Line resistance, R₀ baselines, Temporary tare) with per-row values, baseline save/restore/delete, manual/current-frame tare and undo, recording freeze and frozen-snapshot replay. Compensation stays off; line resistance is recorded only and not deducted; numeric CSV pressure columns keep the curve convention and carry an export note.
- **Bilingual and version updates**: fixed 5 labels that stayed Chinese after switching to English in the sensor-library view, rate editor and recording strip; version metadata, manuals and changelogs move to 1.3.2 (build date 2026-12-30). Protocol 1.0, the recording format, firmware update state machine and firmware/component trust scopes are unchanged; no new firmware. 1.3.2 is unsigned. The signed Stable catalog still lists 1.3.1 (sequence 3) at asset publication; 1.3.2's signed catalog (sequence 4) follows after the assets are live. The bilingual comment audit does not fully pass (2,714/2,718 docstrings and 2,340/3,665 comment blocks); this is a documented gap with no runtime effect.

## Software updates and migration

- 1.2.2 and later already contain the permanent software-update entry, the embedded production software key (`arrayreader-software-prod-2026`, fingerprint `3f581758f7f82609d3f980142b88027c575a237ed2fce0eaf83e4ba941327cb4`) and the official Stable source. The signed Stable catalog at `distribution/software/stable.json` is the authoritative list of online update offers; at 1.3.2 asset publication it lists 1.3.1 (sequence 3, issued 2026-12-29, expires 2027-06-27). The signed 1.3.2 catalog (sequence 4) is published after the 1.3.2 assets are live; until then, 1.3.2 is available by manual download and installed 1.3.1 clients see the existing 1.3.1 offer.
- Open Software Updates from the bottom-bar status entry, Ctrl+Shift+P or the window/menu entry; tick “Allow online update checks” (networking is off by default), choose “Restore official source” and click “Check now”. A normal cold start checks once after consent without opening dialogs or downloading automatically. Background download occurs only when tier 3 is selected, the source/trust are usable and the app is idle.
- After the user clicks “Download and verify”, HTTPS responses are streamed with progress, cancel/retry and cache/tamper checks; the app does not run the installer or install automatically. With tier 3, a verified background download shows the non-modal Install / Later / Open location strip; Install still enters the existing confirmation. Use the installer or portable ZIP to upgrade; users of 1.3.1 or earlier should save and exit manually before running Setup. Tier 4 (install on exit) remains disabled; Beta is not launched.

## First start and language

- On first start the welcome page offers 简体中文 / English. Later, switch from Settings → Language or Ctrl+Shift+P → Language / 语言. The saved preference is `ui/language` in `settings.ini`.
- Each run only: add `--lang zh-CN` or `--lang en-US`. An invalid value does not change the saved preference.
- Precedence: explicit one-run `--lang` → explicit installer upgrade override → saved preference → installer initial value → system language → English.
- The installer language-choice source is under `01_通用上位机/源码/installer/` (Inno Setup 6). The wizard uses `ChineseSimplified.isl` from jrsoftware/issrc (unofficial translations) and the bundled default English messages; that file is included for reproducible installer builds.

## Run from source

Requirements: Windows x64 and CPython 3.13.15. The lock file is `01_通用上位机/源码/requirements.lock.txt` (PySide6 6.12.0, numpy 2.5.3, pyserial 3.5, cryptography 51.0.1, openpyxl 3.1.5, Pillow 12.3.0, pyinstaller 6.22.3, pyinstaller-hooks-contrib 2026.8).

```powershell
python -m pip install -r 01_通用上位机/源码/requirements.lock.txt
python -B 01_通用上位机/源码/main.py
python -B 01_通用上位机/源码/main.py --self-check
```

The self-check uses built-in virtual boards only and never opens a serial port. See the [source README](../01_通用上位机/源码/README.en.md) for options.

## Update and extension status

| Area | Status |
|---|---|
| Desktop software | The update centre supports signed local-file or HTTPS catalogues, Stable (default) and voluntary Beta channels, semantic-version/platform/protocol checks and user-controlled download/installation. The official Stable source and production public key are configured; the signed Stable catalog lists 1.3.1 (sequence 3) at 1.3.2 asset publication, with the signed sequence 4 catalog following the assets. Tier 3 may download in the background when idle and shows a non-modal strip; tier 4 (install on exit) is disabled. Networking is off by default and checks/downloads require explicit consent. Beta is not launched. |
| Board support packages | L1 V1-mini and SIM resources are built in and work offline. Signed `.arboard` packages can be imported offline or from a signed catalogue; signature, digest, host/protocol/firmware range, board identity and revocation are checked. Captures lock the active version; staged versions need explicit confirmation. A production board catalogue is not configured; external packages are not additional officially validated hardware. |
| Firmware (L1 V1-mini) | `hardware_writes=false` and `update_capability: none_declared`; real firmware writes and flashing are unsupported. Existing firmware-centre catalogue verification remains, but the production trust store is empty. |

- The desktop app never installs or exits automatically; background download occurs only when tier 3 is selected, after consent and while idle. The software-only production public key is embedded in 1.2.2 and later and the signed Stable catalog is published at `distribution/software/stable.json`; firmware/component production trust remains separate and empty. Do not embed a GitHub token or other credential in the client.
- Custom local-file or HTTPS catalogues can still be selected in Software Updates, but must be signed. The official Stable source is preconfigured; Beta remains unlaunched. Signing private keys are kept offline by the maintainer and are never included in the client or repository.
- For a newer desktop release, download its installer or ZIP from GitHub Releases and keep recordings and `settings.ini`. Software rollback to an older release is manual: keep a previous complete onedir folder. The extension centre supports rolling back a board support package and restoring the built-in version.

## Rollback and recovery

- Desktop software: close the application, keep your recording files and `settings.ini`, and return to the previous complete onedir folder or source snapshot. No automatic desktop rollback or installer rollback path has been validated; the software update centre does not replace the running installation.
- Board support packages: in the extension centre, choose a previously verified compatible version or **Restore built-in**. Staged versions require explicit confirmation after capture/recording/playback ends. No action changes real hardware writes.
- Firmware: L1 V1-mini has no supported software update or flashing path. A maintainer must verify the board ID and hardware revision before any wired recovery. Do not use raw BIN/HEX flashing, change BOOT options, or write another board's image.
- If anything unexpected happens (unexpected file, wrong version or board, failed check, interrupted write), stop; do not continue flashing and do not put the device into measurement use. Keep the evidence and contact the maintainer.
