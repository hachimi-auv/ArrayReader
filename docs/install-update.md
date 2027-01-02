# Installation, update and recovery notes

English · [简体中文](install-update.zh-CN.md)

> Current release: **ArrayReader 1.3.4** (Windows x64, 2027-01-01). The installer and portable ZIP are on GitHub Releases. Source/offline checks and package self-checks passed; the installer has not been run on a clean machine, candidate-package real acceptance is pending, real hardware is not validated, and the bilingual comment audit is a documented gap. The previous 1.3.3 release and assets are unchanged. The signed Stable catalog now lists 1.3.4 (sequence 6, issued 2027-01-01T04:03:12Z, expires 2027-06-30T04:03:12Z).

## Download and install

- **Installer (recommended):** [ArrayReader-1.3.4-win-x64-setup.exe](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.3.4/ArrayReader-1.3.4-win-x64-setup.exe), 54,917,065 bytes, SHA-256 `0ad2d10fd94ab5f1e98c6ffa77155513412fc9b7e0f4ca3ef9dd85abb12d042a`. The Inno Setup 6.7.3 wizard offers 简体中文 / English and installs per-user.
- **Portable ZIP:** [ArrayReader-1.3.4-win-x64.zip](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.3.4/ArrayReader-1.3.4-win-x64.zip), 78,201,228 bytes, SHA-256 `b40261425b9c7e756171a2d15cd33bdf566f775f7d6209a98c9414e6b7372a9f`. Extract the whole `ArrayReader-1.3.4-win-x64` folder and keep `_internal` next to `ArrayReader.exe`.
- **Package EXE (inside the ZIP):** 9,080,364 bytes, SHA-256 `f4815e136941be43ce542c79fddf25057fee04013e8d5de4fdf97210d4760f0b`. The installer and portable ZIP are the two release attachments; their checksums are listed above.
- **All releases:** [github.com/hachimi-auv/ArrayReader/releases](https://github.com/hachimi-auv/ArrayReader/releases). 1.3.4 supersedes 1.3.3; 1.3.3, 1.3.2, 1.3.1, 1.3.0, 1.2.2, 1.2.1, 1.2.0, 1.1.0 and the old 1.0.0 ZIP remain available as historical releases.

The packages are not code-signed, so Windows may show a SmartScreen prompt. Check the SHA-256 before running (PowerShell: `Get-FileHash .\ArrayReader-1.3.4-win-x64-setup.exe -Algorithm SHA256`). The installer was compiled but an actual install, upgrade and uninstall have not yet been verified, and candidate-package real acceptance is still pending; the portable ZIP is the fallback.

## Changes in 1.3.4

- **Update-handoff concurrency and duplicate-exit protection**: one handoff task per update plan; other windows only reuse/follow progress or fail explicitly, with no second launch or false exit. Only a trusted confirmed start lets the initiating window exit once; active foreign, corrupt, uncertain or access-denied records remain protected with Re-check / View details, while concurrent lock/state read conflicts use bounded write retries without changing ownership. The monitor runs until the installer process tree ends.
- **Launcher readiness confirmation and non-blocking notices**: after Exit and install, the window exits only on trusted same-task readiness (identity, launch token, original PID, launcher ownership, consistent lock/arguments, and status `waiting` or a later stage). Slow preparation stays open in a pending state (about 3 s notice; about 60 s or early failure safely fails and keeps the workspace; late readiness closes once). Ordinary reuse/preparing cases no longer show a `QMessageBox` or log ERROR; they show concise non-modal status-bar/details notices. Genuine failures still show the reason.
- **Cancellation consistency and late-install protection**: each attempt uses an independent cancel-signal file and launcher ack, separate from lock/state that may be held read-only. The PowerShell launcher re-checks cancellation and ownership at initialization, around verification and waiting for the original process, and before installing; confirmed cancellation writes an ack, exits and installs nothing. Cancellation intent is separate from confirmed cancellation; lock/state holds, permission failures, unreadable lock, late waiting, old-generation writeback, close during withdrawal, 63-second timeout and cancellation after installer start follow safe rules. No process kill, lock deletion or skipped verification; an installer already started is never reported as stopped.
- **Status-bar task item, non-modal details and sidebar four-state fixes**: background update tasks replace the status chip while active with a task item (custom progress/activity line; accessible narrow layout), open non-modal details on click/Enter/Space and quick cancel/retry/install on right-click. Clicking the current sidebar page only toggles the sidebar; clicking another valid page navigates and keeps the current expanded/collapsed state; More-menu entries, disabled items, settings dialogs, layout reflow, narrow drawers, minimize/restore and multi-board switching never silently expand it.
- **Versions and compatibility**: application version, build metadata, manuals and changelogs move to 1.3.4 (build date 2027-01-01); protocol 1.0, the recording format, firmware update state machine, installer AppId/per-user/language/shortcut semantics, firmware/component trust scopes and existing update preferences are unchanged; no new firmware. 1.3.4 is unsigned. The installer boundary 01 fixes are unchanged. The bilingual comment audit does not fully pass (2,875/2,882 docstrings and 2,423/3,925 comment blocks; pre-existing comment-standard gaps).

## Software updates and migration

- 1.2.2 and later already contain the permanent software-update entry, the embedded production software key (`arrayreader-software-prod-2026`, fingerprint `3f581758f7f82609d3f980142b88027c575a237ed2fce0eaf83e4ba941327cb4`) and the official Stable source. The signed Stable catalog at `distribution/software/stable.json` is the authoritative list of online update offers; it now lists 1.3.4 (sequence 6, issued 2027-01-01T04:03:12Z, expires 2027-06-30T04:03:12Z). Installed 1.3.3 clients can use the official catalog; formal preflight for a declared 1.3.3 target passed 72/72 checks for the installer and portable forms, while the installed-client GUI prompt/download itself was not exercised.
- Open Software Updates from the bottom-bar status entry (when a background task is active, click its status-bar task item for non-modal details), Ctrl+Shift+P or the window/menu entry; tick “Allow online update checks” (networking is off by default), choose “Restore official source” and click “Check now”. A normal cold start checks once after consent without opening dialogs or downloading automatically. Background download occurs only when tier 3 is selected, the source/trust are usable and the app is idle.
- After the user clicks “Download and verify”, HTTPS responses are streamed with progress, cancel/retry and cache/tamper checks; the app does not run the installer or install automatically. With tier 3, a verified background download marks the status-bar task item Ready and shows a one-time non-modal details prompt “Install / Later / Open location”; Install still enters the existing confirmation. Use the installer or portable ZIP to upgrade; users of 1.3.3 or earlier should save and exit manually before running Setup. Tier 4 (install on exit) remains disabled; Beta is not launched.
- 1.3.3 and earlier do not contain the 1.3.4 update-handoff, launcher-readiness, cancellation, status-bar or sidebar fixes. If an older build reports “another update handoff is in progress”, do not delete handoff locks/state; stop capture/recording, exit normally, verify and run the 1.3.4 installer or portable ZIP manually, then use the new build for later updates. See the [user guide](../10_用户手册/en-US/software.md) section 11.1.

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
| Desktop software | The update centre supports signed local-file or HTTPS catalogues, Stable (default) and voluntary Beta channels, semantic-version/platform/protocol checks and user-controlled download/installation. The official Stable source and production public key are configured; the signed Stable catalog now lists 1.3.4 (sequence 6, issued 2027-01-01T04:03:12Z, expires 2027-06-30T04:03:12Z). Online 1.3.4 updates are enabled; the installed-client GUI prompt/download was not exercised. Tier 3 may download in the background when idle and shows a status-bar task item with non-modal details; tier 4 (install on exit) is disabled. Networking is off by default and checks/downloads require explicit consent. Beta is not launched. |
| Board support packages | L1 V1-mini and SIM resources are built in and work offline. Signed `.arboard` packages can be imported offline or from a signed catalogue; signature, digest, host/protocol/firmware range, board identity and revocation are checked. Captures lock the active version; staged versions need explicit confirmation. A production board catalogue is not configured; external packages are not additional officially validated hardware. |
| Firmware (L1 V1-mini) | `hardware_writes=false` and `update_capability: none_declared`; real firmware writes and flashing are unsupported. Existing firmware-centre catalogue verification remains, but the production trust store is empty. The 1.1.0 dual-target candidate (layout01, H750VB/H743VI; hardware unverified) is published separately as a pre-release with raw BIN/HEX assets and a maintainer SWD guide; it is not an in-app update source and does not change production trust. |

- The desktop app never installs or exits automatically; background download occurs only when tier 3 is selected, after consent and while idle. The software-only production public key is embedded in 1.2.2 and later and the signed Stable catalog is published at `distribution/software/stable.json`; firmware/component production trust remains separate and empty. Do not embed a GitHub token or other credential in the client.
- Custom local-file or HTTPS catalogues can still be selected in Software Updates, but must be signed. The official Stable source is preconfigured; Beta remains unlaunched. Signing private keys are kept offline by the maintainer and are never included in the client or repository.
- For a newer desktop release, download its installer or ZIP from GitHub Releases and keep recordings and `settings.ini`. Software rollback to an older release is manual: keep a previous complete onedir folder. The extension centre supports rolling back a board support package and restoring the built-in version.

## Rollback and recovery

- Desktop software: close the application, keep your recording files and `settings.ini`, and return to the previous complete onedir folder or source snapshot. No automatic desktop rollback or installer rollback path has been validated; the software update centre does not replace the running installation.
- Board support packages: in the extension centre, choose a previously verified compatible version or **Restore built-in**. Staged versions require explicit confirmation after capture/recording/playback ends. No action changes real hardware writes.
- Firmware: L1 V1-mini has no supported software update or flashing path. The 1.1.0 candidate pre-release provides raw normal-build BIN/HEX plus `FLASH_GUIDE` for maintainer SWD use only; it is hardware-unverified and not production-signed. A maintainer must verify the fitted MCU target, board ID and layout before any wired recovery. Do not flash from the app, use unverified raw BIN/HEX, change BOOT options, or write another target's image; never use the historical 1.0.1 candidate on layout01 hardware.
- If anything unexpected happens (unexpected file, wrong version or board, failed check, interrupted write), stop; do not continue flashing and do not put the device into measurement use. Keep the evidence and contact the maintainer.
