# Installation, update and recovery notes

English · [简体中文](install-update.zh-CN.md)

> Current release: **ArrayReader 1.1.0** (Windows x64, 2026-12-27). The installer and portable ZIP are on GitHub Releases. Source checks and package self-check passed; the installer has not been run on a clean machine and real hardware is not validated.

## Download and install

- **Installer (recommended):** [ArrayReader-1.1.0-win-x64-setup.exe](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.1.0/ArrayReader-1.1.0-win-x64-setup.exe), 51,184,927 bytes, SHA-256 `8c7ddeca5439cf3531b42d57fa5c4a3b75af9468436b4d44ae3b561c59cb22ca`. The Inno Setup 6 wizard offers 简体中文 / English and installs per-user.
- **Portable ZIP:** [ArrayReader-1.1.0-win-x64.zip](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.1.0/ArrayReader-1.1.0-win-x64.zip), 74,628,678 bytes, SHA-256 `e576bfcec35aff56c3c1f2e38accd55552fb2fcd9f406c609528ec0450b38b8a`. Extract the whole `ArrayReader-1.1.0-win-x64` folder and keep `_internal` next to `ArrayReader.exe`.
- **Checksums:** [SHA256SUMS.txt](https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.1.0/SHA256SUMS.txt). The `ArrayReader.exe` inside the package is 6,418,824 bytes with SHA-256 `d17c0a591aa14a7a929204bd44aa3ff5db502b50da99ba9bf58a9858b1bceced`.
- **All releases:** [github.com/hachimi-auv/ArrayReader/releases](https://github.com/hachimi-auv/ArrayReader/releases). The old 1.0.0 ZIP is a historical archive; 1.1.0 supersedes it.

The packages are not code-signed, so Windows may show a SmartScreen prompt. Check the SHA-256 before running (PowerShell: `Get-FileHash .\ArrayReader-1.1.0-win-x64-setup.exe -Algorithm SHA256`). The installer was compiled but an actual install, upgrade and uninstall have not yet been verified; the portable ZIP is the fallback.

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

## Update status

| Step | Status |
|---|---|
| Version query | Source implemented: reads the firmware version from device INFO; real USB/UART is untested. |
| Download | Only from an accepted, signed source. The production trust store has no keys, so no production catalogue is configured. |
| Offline verification | Signature and digest verification exist; the internal evidence uses a test source only, never production trust. |
| Actual flashing | L1 V1-mini has `hardware_writes=false` and `update_capability: none_declared`; not supported. |

- There is no automatic update for the desktop app or firmware. `11_固件分发/trust/production_trust.json` has an empty `keys` list; no production catalogue is signed. Do not embed a GitHub token or other credential in the client.
- For a newer desktop release, download its installer or ZIP from GitHub Releases and keep recordings and `settings.ini`. Never overwrite a running installation in place.

## Rollback and recovery

- Desktop software: close the application, keep your recording files and `settings.ini`, and return to the previous complete onedir folder or source snapshot. No installer rollback path has been validated.
- Firmware: L1 V1-mini has no supported software update or flashing path in this round. A maintainer must verify the board ID and hardware revision before any wired recovery. No hardware flashing procedure was executed or validated here; do not use raw BIN/HEX flashing, change BOOT options, or write another board's image.
- If anything unexpected happens (unexpected file, wrong version or board, failed check, interrupted write), stop; do not continue flashing and do not put the device into measurement use. Keep the evidence and contact the maintainer.
