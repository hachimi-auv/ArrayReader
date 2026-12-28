# Installation, update and recovery notes

English · [简体中文](install-update.zh-CN.md)

> Current release: **ArrayReader 1.3.0** (Windows x64, 2026-12-28). The installer and portable ZIP are on GitHub Releases. Source checks and package self-check passed; the installer has not been run on a clean machine and real hardware is not validated. The previous 1.2.2 release and assets are unchanged.

## Download and install

- **Installer (recommended):** [ArrayReader-1.3.0-win-x64-setup.exe](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.3.0/ArrayReader-1.3.0-win-x64-setup.exe), 52,402,080 bytes, SHA-256 `d597af47d13b88c1b5ff367cc63288e710ff9591e2480e0766eabc9f991fc7d3`. The reworked Inno Setup 6 wizard offers 简体中文 / English and installs per-user.
- **Portable ZIP:** [ArrayReader-1.3.0-win-x64.zip](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.3.0/ArrayReader-1.3.0-win-x64.zip), 75,503,112 bytes, SHA-256 `68f3da4e92dc3741a61244eb3eb06810cedc035fe8816f5d9cebff9621ca42ed`. Extract the whole `ArrayReader-1.3.0-win-x64` folder and keep `_internal` next to `ArrayReader.exe`.
- **Package EXE (inside the ZIP):** 6,764,777 bytes, SHA-256 `19e082e9353f03b1034240ba3a0917b67d07cd31a76e6ecb3ad5e89c9b22fd47`. The installer and portable ZIP are the two release attachments; their checksums are listed above.
- **All releases:** [github.com/hachimi-auv/ArrayReader/releases](https://github.com/hachimi-auv/ArrayReader/releases). 1.3.0 supersedes 1.2.2; 1.2.2, 1.2.1, 1.2.0, 1.1.0 and the old 1.0.0 ZIP remain available as historical releases.

The packages are not code-signed, so Windows may show a SmartScreen prompt. Check the SHA-256 before running (PowerShell: `Get-FileHash .\ArrayReader-1.3.0-win-x64-setup.exe -Algorithm SHA256`). The installer was compiled but an actual install, upgrade and uninstall have not yet been verified; the portable ZIP is the fallback.

## Changes in 1.3.0

- Rounded workbench with VS Code-style tabs, a rounded activity bar and two-state device sidebar, plus rounded cards, welcome page, inspector, output and status bar. Tab switching does not switch boards, restart capture or resend commands; multi-board Stop All snapshots its targets, revalidates before acting and cancels with a before/after report when targets change.
- The bilingual top bar allocates 520–1366 widths from actual layout rectangles; the small-window fixes move the bad-pixel count into a footer at 520×360. The installer wizard is reworked into a modern light bilingual flow with DPI-scaled brand images, Welcome/Directory/Options/Finish pages, a reflowing options note and safe restart prompts.
- Protocol 1.0, the recording format and firmware/component trust are unchanged; no new firmware is included. 1.2.2 and earlier release assets remain available unchanged.

## Software updates and migration

- 1.2.2 already has the permanent software-update entry, the embedded production software key (`arrayreader-software-prod-2026`, fingerprint `3f581758f7f82609d3f980142b88027c575a237ed2fce0eaf83e4ba941327cb4`) and the official Stable source. Users of 1.2.1 or earlier should update manually once from the 1.3.0 installer or portable ZIP above. Installed 1.2.2 clients can open Software Updates, enable online checks and reach the signed Stable catalog, which now offers 1.3.0 (sequence 2, issued 2026-12-28, expires 2027-06-26).
- After starting 1.3.0, open Software Updates from the bottom-bar status entry, Ctrl+Shift+P or the settings/theme dialog; tick “Allow online update checks” (networking is off by default), choose “Restore official source” and click “Check now”. The signed Stable catalog at `distribution/software/stable.json` is the authoritative list of online update offers, including whether a newer version is currently offered.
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
| Desktop software | The update centre supports signed local-file or HTTPS catalogues, Stable (default) and voluntary Beta channels, semantic-version/platform/protocol checks, explicit user download and no automatic installation. The official Stable source and software-only production public key are configured, and the signed Stable catalog is published (sequence 2 lists 1.3.0); networking is off by default and checks/downloads require explicit consent. Beta is not launched. |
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
