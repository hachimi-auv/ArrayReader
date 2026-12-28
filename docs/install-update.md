# Installation, update and recovery notes

English · [简体中文](install-update.zh-CN.md)

> Current release: **ArrayReader 1.2.2** (Windows x64, 2026-12-28). The installer and portable ZIP are on GitHub Releases. Source checks and package self-check passed; the installer has not been run on a clean machine and real hardware is not validated. The previous 1.2.1 release and assets are unchanged.

## Download and install

- **Installer (recommended):** [ArrayReader-1.2.2-win-x64-setup.exe](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.2.2/ArrayReader-1.2.2-win-x64-setup.exe), 51,923,872 bytes, SHA-256 `3474b809abf95ed1c06a58eac6b84bc12baa2d7bef66c78505f31cc68176e7c7`. The Inno Setup 6 wizard offers 简体中文 / English and installs per-user.
- **Portable ZIP:** [ArrayReader-1.2.2-win-x64.zip](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.2.2/ArrayReader-1.2.2-win-x64.zip), 75,390,469 bytes, SHA-256 `33aaa14495886b6bc4b532a9a3bf5cb3a3f441b935736da835f46bf43e7e64d7`. Extract the whole `ArrayReader-1.2.2-win-x64` folder and keep `_internal` next to `ArrayReader.exe`.
- **Package EXE (inside the ZIP):** 6,681,531 bytes, SHA-256 `50b6188596a50a4ad318973d75e8790eb3e24b9766e1f6fc53a94b3086cbdee9`. The installer and portable ZIP are the two release attachments; their checksums are listed above.
- **All releases:** [github.com/hachimi-auv/ArrayReader/releases](https://github.com/hachimi-auv/ArrayReader/releases). 1.2.2 supersedes 1.2.1; 1.2.1, 1.2.0, 1.1.0 and the old 1.0.0 ZIP remain available as historical releases.

The packages are not code-signed, so Windows may show a SmartScreen prompt. Check the SHA-256 before running (PowerShell: `Get-FileHash .\ArrayReader-1.2.2-win-x64-setup.exe -Algorithm SHA256`). The installer was compiled but an actual install, upgrade and uninstall have not yet been verified; the portable ZIP is the fallback.

## Changes in 1.2.2

- Software update entry is always reachable from the bottom bar, Ctrl+Shift+P and the settings/theme dialog; network consent is off by default and independent from firmware/components. Installer/portable downloads are selected by install form and verified; no installer runs automatically.
- Official Stable source and software-only production public key are configured; the signed Stable catalog (sequence 1, valid until 2027-06-26) lists 1.2.2. Preflight checks candidate-owned trust/sources, exact assets and declared-target applicability; long release-note reading keeps scroll/selection/focus; menu 4 accepts y/yes/是 and n/no/否.
- Protocol 1.0, recording format and firmware/component trust are unchanged; no new firmware is included.

## Software updates and migration

- 1.2.2 is the first version with the permanent software-update entry, the embedded production software key (`arrayreader-software-prod-2026`, fingerprint `3f581758f7f82609d3f980142b88027c575a237ed2fce0eaf83e4ba941327cb4`) and the official Stable source. Users of 1.2.0/1.2.1 must update manually once to 1.2.2.
- After starting 1.2.2, open Software Updates from the bottom-bar status entry, Ctrl+Shift+P or the settings/theme dialog; tick “Allow online update checks” (networking is off by default), choose “Restore official source” and click “Check now”. The current Stable catalog lists 1.2.2, so the first successful check reports the installed 1.2.2 as up to date; a future higher version is required to receive a newer-version prompt.
- The app downloads and verifies a newer installer or ZIP only after the user clicks “Download and verify”; it does not run the installer or install automatically. Beta is not launched.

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
| Desktop software | The update centre supports signed local-file or HTTPS catalogues, Stable (default) and voluntary Beta channels, semantic-version/platform/protocol checks, explicit user download and no automatic installation. The official Stable source and software-only production public key are configured, and the signed Stable catalog is published; networking is off by default and checks/downloads require explicit consent. Beta is not launched. |
| Board support packages | L1 V1-mini and SIM resources are built in and work offline. Signed `.arboard` packages can be imported offline or from a signed catalogue; signature, digest, host/protocol/firmware range, board identity and revocation are checked. Captures lock the active version; staged versions need explicit confirmation. A production board catalogue is not configured; external packages are not additional officially validated hardware. |
| Firmware (L1 V1-mini) | `hardware_writes=false` and `update_capability: none_declared`; real firmware writes and flashing are unsupported. Existing firmware-centre catalogue verification remains, but the production trust store is empty. |

- The desktop app does not automatically download or install updates. The software-only production public key is embedded in 1.2.2 and the signed Stable catalog is published at `distribution/software/stable.json`; firmware/component production trust remains separate and empty. Do not embed a GitHub token or other credential in the client.
- Custom local-file or HTTPS catalogues can still be selected in Software Updates, but must be signed. The official Stable source is preconfigured; Beta remains unlaunched. Signing private keys are kept offline by the maintainer and are never included in the client or repository.
- For a newer desktop release, download its installer or ZIP from GitHub Releases and keep recordings and `settings.ini`. Software rollback to an older release is manual: keep a previous complete onedir folder. The extension centre supports rolling back a board support package and restoring the built-in version.

## Rollback and recovery

- Desktop software: close the application, keep your recording files and `settings.ini`, and return to the previous complete onedir folder or source snapshot. No automatic desktop rollback or installer rollback path has been validated; the software update centre does not replace the running installation.
- Board support packages: in the extension centre, choose a previously verified compatible version or **Restore built-in**. Staged versions require explicit confirmation after capture/recording/playback ends. No action changes real hardware writes.
- Firmware: L1 V1-mini has no supported software update or flashing path. A maintainer must verify the board ID and hardware revision before any wired recovery. Do not use raw BIN/HEX flashing, change BOOT options, or write another board's image.
- If anything unexpected happens (unexpected file, wrong version or board, failed check, interrupted write), stop; do not continue flashing and do not put the device into measurement use. Keep the evidence and contact the maintainer.
