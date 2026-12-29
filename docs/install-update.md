# Installation, update and recovery notes

English · [简体中文](install-update.zh-CN.md)

> Current release: **ArrayReader 1.3.1** (Windows x64, 2026-12-29). The installer and portable ZIP are on GitHub Releases. Source checks and package self-check passed; the installer has not been run on a clean machine and real hardware is not validated. The previous 1.3.0 release and assets are unchanged.

## Download and install

- **Installer (recommended):** [ArrayReader-1.3.1-win-x64-setup.exe](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.3.1/ArrayReader-1.3.1-win-x64-setup.exe), 52,718,432 bytes, SHA-256 `47583ea42e990861c85da82a8ac297cf3f29e7cfcdfeecbfdb982b455d67ec12`. The Inno Setup 6.7.3 wizard offers 简体中文 / English and installs per-user.
- **Portable ZIP:** [ArrayReader-1.3.1-win-x64.zip](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.3.1/ArrayReader-1.3.1-win-x64.zip), 75,829,942 bytes, SHA-256 `e9e613cf579f5f7b63e9079eb04fa14212182fd8c139d294572c409107ff8673`. Extract the whole `ArrayReader-1.3.1-win-x64` folder and keep `_internal` next to `ArrayReader.exe`.
- **Package EXE (inside the ZIP):** 7,044,159 bytes, SHA-256 `b58cfc1590210fa465f70d56c07239fae5ab5ccb84feefb711f91e8b4f3e6e11`. The installer and portable ZIP are the two release attachments; their checksums are listed above.
- **All releases:** [github.com/hachimi-auv/ArrayReader/releases](https://github.com/hachimi-auv/ArrayReader/releases). 1.3.1 supersedes 1.3.0; 1.3.0, 1.2.2, 1.2.1, 1.2.0, 1.1.0 and the old 1.0.0 ZIP remain available as historical releases.

The packages are not code-signed, so Windows may show a SmartScreen prompt. Check the SHA-256 before running (PowerShell: `Get-FileHash .\ArrayReader-1.3.1-win-x64-setup.exe -Algorithm SHA256`). The installer was compiled but an actual install, upgrade and uninstall have not yet been verified; the portable ZIP is the fallback.

## Changes in 1.3.1

- **Installer and running-instance handoff**: fixed the `{app}` expansion error; Welcome/options layout and native independent checkboxes are fixed; the upgrade identity is frozen before copying. Running instances in the same user and target folder are identified with the new `waiting`/`exiting`/`declined` close handshake, per-PID preference, bounded 45-second wait, an 8-second legacy version gate, `UNCONFIRMED` safe abort and non-forced Restart Manager with no force-kill. Round-bound external close-request invalidation and round-scoped cleanup are covered by rework 02.
- **Exit protection and update confirmation**: close requests and in-app installation share firmware/target/save/pre-commit checks; board, connection, boot, session and recording identities are frozen before confirmation and rechecked; failed `QSettings.sync()` aborts; a separate launcher waits for the original PID, re-checks the installer SHA and starts interactively.
- **Software update downloads**: HTTPS bodies stream into a unique `.part` with live status, progress, byte counts, percentage and speed; cancel, retry, cache verification and tamper disabling are supported. Normal cold starts check once with consent gates and no dialogs or automatic downloads.
- **Workbench, themes and tooltips**: File/Edit/View/Device/Simulation/Go/Help menus, command search, window-layout and real-capture protection; 8 new themes (14 built-in total), a searchable grouped thumbnail picker, explicit whole-window try-on and fixed reveal; the shared timeline sits below the data page and above the output/collapsed bar; measured 520–1366 top-bar layout and 28×28 English ellipsis; opaque high-contrast tooltips.
- Protocol 1.0, the recording format, firmware update state machine and firmware/component trust scopes are unchanged; no new firmware. 1.3.1 is the first public build with the new close protocol; users upgrading from a running 1.3.0 or earlier should save captures/recordings and exit manually before running the installer. 1.3.0 and earlier release assets remain available unchanged.

## Software updates and migration

- 1.2.2 and later already contain the permanent software-update entry, the embedded production software key (`arrayreader-software-prod-2026`, fingerprint `3f581758f7f82609d3f980142b88027c575a237ed2fce0eaf83e4ba941327cb4`) and the official Stable source. The signed Stable catalog at `distribution/software/stable.json` is the authoritative list of online update offers; it currently lists 1.3.0 (sequence 2, issued 2026-12-28, expires 2027-06-26). 1.3.1 is available for manual download above; the maintainer signs and publishes the 1.3.1 catalog separately.
- Open Software Updates from the bottom-bar status entry, Ctrl+Shift+P or the window/menu entry; tick “Allow online update checks” (networking is off by default), choose “Restore official source” and click “Check now”. A normal cold start checks once after consent without opening dialogs or downloading automatically.
- After the user clicks “Download and verify”, HTTPS responses are streamed with progress, cancel/retry and cache/tamper checks; the app does not run the installer or install automatically. Use the installer or portable ZIP to upgrade; users of 1.3.0 or earlier should save and exit manually before running Setup. Beta is not launched.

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
| Desktop software | The update centre supports signed local-file or HTTPS catalogues, Stable (default) and voluntary Beta channels, semantic-version/platform/protocol checks, explicit user download and no automatic installation. The official Stable source and software-only production public key are configured, and the signed Stable catalog is published; 1.3.1 is available for manual download and its catalog is signed and published separately. Networking is off by default and checks/downloads require explicit consent. Beta is not launched. |
| Board support packages | L1 V1-mini and SIM resources are built in and work offline. Signed `.arboard` packages can be imported offline or from a signed catalogue; signature, digest, host/protocol/firmware range, board identity and revocation are checked. Captures lock the active version; staged versions need explicit confirmation. A production board catalogue is not configured; external packages are not additional officially validated hardware. |
| Firmware (L1 V1-mini) | `hardware_writes=false` and `update_capability: none_declared`; real firmware writes and flashing are unsupported. Existing firmware-centre catalogue verification remains, but the production trust store is empty. |

- The desktop app does not automatically download or install updates. The software-only production public key is embedded in 1.2.2 and later and the signed Stable catalog is published at `distribution/software/stable.json`; firmware/component production trust remains separate and empty. Do not embed a GitHub token or other credential in the client.
- Custom local-file or HTTPS catalogues can still be selected in Software Updates, but must be signed. The official Stable source is preconfigured; Beta remains unlaunched. Signing private keys are kept offline by the maintainer and are never included in the client or repository.
- For a newer desktop release, download its installer or ZIP from GitHub Releases and keep recordings and `settings.ini`. Software rollback to an older release is manual: keep a previous complete onedir folder. The extension centre supports rolling back a board support package and restoring the built-in version.

## Rollback and recovery

- Desktop software: close the application, keep your recording files and `settings.ini`, and return to the previous complete onedir folder or source snapshot. No automatic desktop rollback or installer rollback path has been validated; the software update centre does not replace the running installation.
- Board support packages: in the extension centre, choose a previously verified compatible version or **Restore built-in**. Staged versions require explicit confirmation after capture/recording/playback ends. No action changes real hardware writes.
- Firmware: L1 V1-mini has no supported software update or flashing path. A maintainer must verify the board ID and hardware revision before any wired recovery. Do not use raw BIN/HEX flashing, change BOOT options, or write another board's image.
- If anything unexpected happens (unexpected file, wrong version or board, failed check, interrupted write), stop; do not continue flashing and do not put the device into measurement use. Keep the evidence and contact the maintainer.
