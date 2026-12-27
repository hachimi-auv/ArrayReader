# Installation, update and recovery notes

English · [简体中文](install-update.zh-CN.md)

> Current release: **ArrayReader 1.2.1** (Windows x64, 2026-12-27). The installer and portable ZIP are on GitHub Releases. Source checks and package self-check passed; the installer has not been run on a clean machine and real hardware is not validated. The previous 1.2.0 release and assets are unchanged.

## Download and install

- **Installer (recommended):** [ArrayReader-1.2.1-win-x64-setup.exe](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.2.1/ArrayReader-1.2.1-win-x64-setup.exe), 51,880,018 bytes, SHA-256 `5e2539c616eca5f9d8c699c42079a51a08ba2e538bb0064e804b78deca87d27d`. The Inno Setup 6 wizard offers 简体中文 / English and installs per-user.
- **Portable ZIP:** [ArrayReader-1.2.1-win-x64.zip](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.2.1/ArrayReader-1.2.1-win-x64.zip), 75,351,475 bytes, SHA-256 `bcb1ac0c7d3f8b65f159ecd4293bd11336771ea450a089a6b6d98e1f9f0f0832`. Extract the whole `ArrayReader-1.2.1-win-x64` folder and keep `_internal` next to `ArrayReader.exe`.
- **Checksums:** [SHA256SUMS.txt](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.2.1/SHA256SUMS.txt). The `ArrayReader.exe` inside the package is 6,659,882 bytes with SHA-256 `9dd75adb21b65b5b9679da26ac1764c6d862d22a68994864194a9e3e0ef0b8b6`.
- **All releases:** [github.com/hachimi-auv/ArrayReader/releases](https://github.com/hachimi-auv/ArrayReader/releases). 1.2.1 supersedes 1.2.0; 1.2.0, 1.1.0 and the old 1.0.0 ZIP remain available as historical releases.

The packages are not code-signed, so Windows may show a SmartScreen prompt. Check the SHA-256 before running (PowerShell: `Get-FileHash .\ArrayReader-1.2.1-win-x64-setup.exe -Algorithm SHA256`). The installer was compiled but an actual install, upgrade and uninstall have not yet been verified; the portable ZIP is the fallback.

## Changes in 1.2.1

- Simulated pressure advances by real elapsed time since START instead of frame index, so 500 Hz and 10 Hz agree at the same absolute time and lower sample rates show larger adjacent-frame changes.
- All 11 left-rail buttons are recoloured from the theme text colour; typography, button/input heights and input borders are unified (Segoe UI / Microsoft YaHei UI 13 px; 28 px top buttons and 24 px combos/inputs in offscreen measurements).
- The installer does not inherit previous task selections and leaves the desktop-shortcut task unchecked by default; protocol 1.0, recording format and update logic are unchanged; no new firmware is included.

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
| Desktop software | The update centre supports signed local-file or HTTPS catalogues, Stable (default) and voluntary Beta channels, semantic-version/platform/protocol checks, explicit user download and no automatic installation. The production catalogue and production trust are not configured; networking is off by default. |
| Board support packages | L1 V1-mini and SIM resources are built in and work offline. Signed `.arboard` packages can be imported offline or from a signed catalogue; signature, digest, host/protocol/firmware range, board identity and revocation are checked. Captures lock the active version; staged versions need explicit confirmation. A production board catalogue is not configured; external packages are not additional officially validated hardware. |
| Firmware (L1 V1-mini) | `hardware_writes=false` and `update_capability: none_declared`; real firmware writes and flashing are unsupported. Existing firmware-centre catalogue verification remains, but the production trust store is empty. |

- The desktop app does not automatically download or install updates. `11_固件分发/trust/production_trust.json` has an empty `keys` list; no production software, board or firmware catalogue is signed. Do not embed a GitHub token or other credential in the client.
- To configure a software catalogue, use the update centre with a signed catalogue you trust (local file or HTTPS). A signed catalogue is only offered for the selected channel and compatible platform. Production deployments still need controlled signing keys and a published HTTPS source.
- For a newer desktop release, download its installer or ZIP from GitHub Releases and keep recordings and `settings.ini`. Software rollback to an older release is manual: keep a previous complete onedir folder. The extension centre supports rolling back a board support package and restoring the built-in version.

## Rollback and recovery

- Desktop software: close the application, keep your recording files and `settings.ini`, and return to the previous complete onedir folder or source snapshot. No automatic desktop rollback or installer rollback path has been validated; the software update centre does not replace the running installation.
- Board support packages: in the extension centre, choose a previously verified compatible version or **Restore built-in**. Staged versions require explicit confirmation after capture/recording/playback ends. No action changes real hardware writes.
- Firmware: L1 V1-mini has no supported software update or flashing path. A maintainer must verify the board ID and hardware revision before any wired recovery. Do not use raw BIN/HEX flashing, change BOOT options, or write another board's image.
- If anything unexpected happens (unexpected file, wrong version or board, failed check, interrupted write), stop; do not continue flashing and do not put the device into measurement use. Keep the evidence and contact the maintainer.
