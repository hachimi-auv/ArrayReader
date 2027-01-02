# L1 V1-mini firmware 1.1.0 · dual-target offline-verified candidate (hardware unverified)

**Tag:** `fw-L1-V1-mini-v1.1.0` · **Date:** 2027-01-02 · **Pre-release**

**Status: offline-verified candidate; not hardware-tested, not flashed, not production-signed; automatic updates disabled.** This is not a production update source. Desktop and web apps keep firmware writes closed; do not treat it as hardware-accepted firmware.

## What is included

- Target: L1 V1-mini, **layout01** (the 2026-12-31 1.0.2 wiring), protocol 1.1, app **1.1.0**.
- Two MCU targets, normal build (BIN/HEX, manifest, build record each):
  - **H750VB** · STM32H750VBT6 · 128 KiB · build_id `dualhsm01-1.1.0-h750vb` · BIN SHA-256 `6bd2583354bd6de7757fce9d04950eefbc88dc6799c36ddcd5afb408af5e16cc`
  - **H743VI** · STM32H743VIT6 · 2048 KiB · build_id `dualhsm01-1.1.0-h743vi` · BIN SHA-256 `67b8e7b4c2e57973fd4bead670cd6f58c1ce2297c0e2fa49e565388223cec2ae`
- Based on **B rework 02**; same app version/build_id as rework 01 but distinct BIN digests. Always distinguish candidates by BIN SHA-256.
- Also includes `manifest-H750VB/H743VI.json`, `build_record-H750VB/H743VI.md`, bilingual `FLASH_GUIDE`, `RELEASE_NOTES` and `FW-SHA256SUMS.txt`.

## Compatibility and warnings

- **Do not use the historical 1.0.1 candidate on this hardware.** `fw-L1-V1-mini-v1.0.1` targets older wiring and remains unchanged as history; never flash it to layout01 V1-mini.
- **Never flash from the desktop or web app.** In-app firmware write/install stays disabled; the web app shows firmware identity read-only and marks packages as not verified. This release contains no automatic-update catalog, production trust, production signature or `.arfw` update package.
- **Maintainer SWD only.** CN2 is a custom 2×5 1.27 mm header, not a standard Cortex 10-pin connector; verify every pin. See `FLASH_GUIDE`.
- **Hardware validation pending.** Real INFO readback, flashing/readback, real USB/UART acquisition, accuracy/noise/timing/endurance, F/U experimental profiles, power-loss recovery and rollback have not been executed. H750 promises no dual-partition lossless rollback; H743 dual-bank is not OTA.

## Completed offline verification

- Controlled build checks 8/8 (2 targets × normal/assert/experimental_normal/experimental_assert); only normal builds are attached here.
- Host tests, protocol vectors, build manifests, host INFO evidence and C strict source checks pass; A distribution fix 01 A-01…A-08 and C post-change re-verification pass (candidate remains `installable=false`, `hardware_writes=false`, `hardware_verified=false`).
- Desktop baseline/new tests 312/312 and 280/280, C independent per-item 46/46; W web read-only identity/session regression passed. All are offline/simulated/isolated evidence, not a substitute for hardware acceptance.

## How to use

1. Confirm L1 V1-mini / layout01 and the MCU actually fitted on the board.
2. Download only the matching BIN/HEX; verify SHA-256 against `FW-SHA256SUMS.txt`.
3. An authorised maintainer writes it using the SWD flow in `FLASH_GUIDE`, resets, and reads `GET_INFO` read-only (app 1.1.0, protocol 1.1, layout01, correct target).
4. Stop and restore a known image on any mismatch, verification failure or incomplete hardware validation.

## Not included

- No production key was generated/used; `production_trust.json` stays empty. This release is not a formal release, online update source or flashing authorization.
- Previous releases, legacy `catalog-v1.json`, legacy source and the desktop 1.3.4 assets are unchanged; no new desktop/web installer is attached.

Full evidence and limits: repository README, `FLASH_GUIDE` and the offline dual-firmware acceptance records in the project archive.