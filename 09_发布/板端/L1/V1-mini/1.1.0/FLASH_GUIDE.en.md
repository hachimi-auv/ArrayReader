# L1 V1-mini 1.1.0 dual-target candidate · Maintainer flashing and recovery guide

**Status: offline-verified candidate; not hardware-tested, not flashed, not production-signed, online update not enabled.** For authorised maintainers on a controlled bench only; end users and the in-app update path do not use this procedure.

## 0. Read first

- This firmware targets **L1 V1-mini / layout01** (the 2026-12-31 1.0.2 wiring), app version **1.1.0**, protocol **1.1**. Two MCU targets: **H750VB = STM32H750VBT6, 128 KiB** and **H743VI = STM32H743VIT6, 2048 KiB**. Choose the file for the MCU actually fitted on the board.
- The historical `fw-L1-V1-mini-v1.0.1` release targets older wiring and **must not** be flashed to layout01 hardware; that release remains unchanged.
- This candidate has not been hardware-validated: identity, flashing/readback, real acquisition/accuracy/timing, power loss and rollback are unverified; `hardware_writes=false`. Do not treat it as a production release or an automatic update source.
- Desktop and web apps still expose no firmware write/install entry. Use the board-specific SWD procedure only; never use the in-app updater, serial raw writes or `BOOT0` system ROM as a firmware update path.
- BIN/HEX assets are **raw ARM images, not production-signed update packages**. This release publishes no `catalog-v2.json`, production trust or automatic-update catalog.

## 1. Identify the target and board

1. Confirm L1 / V1-mini hardware layout **layout01** and verify which MCU is fitted: STM32H750VBT6 or STM32H743VIT6.
2. Pick the matching asset:
   - H750VB (128 KiB): `ArrayReader-fw-L1-V1-mini-H750VB-layout01-1.1.0-normal.bin/.hex`
   - H743VI (2048 KiB): `ArrayReader-fw-L1-V1-mini-H743VI-layout01-1.1.0-normal.bin/.hex`
3. Never guess the MCU from a filename, USB port name, historical record or capacity. If the fitted MCU cannot be confirmed, stop.
4. SWD is the **custom CN2 2×5, 1.27 mm header, not a standard Cortex 10-pin connector**. Per the hardware guide: pin 1 → 100 Ω → NRST; pin 2 → 100 Ω → SWCLK; pin 4 → 100 Ω → SWDIO; pins 5/6 → GND; pins 7/8 tied and pulled down via 10 MΩ; pins 3/9/10 unconnected. Check every pin; do not attach a standard debug ribbon directly.

## 2. Before programming

- Disconnect the array excitation front end/load per the maintenance procedure; verify 3V3A/3V3D rails and 3.3 V adapter compatibility; common ground.
- Verify the matching BIN/HEX SHA-256 and byte count against `FW-SHA256SUMS.txt` and `manifest-*.json`; stop on any mismatch.
- Record the current firmware/board identity and have a recovery image ready.

## 3. Maintainer-only SWD programming (not performed here)

1. Use ST-LINK or an equivalent verified SWD probe; connect only SWDIO/SWCLK/NRST/GND/3V3, not BOOT0.
2. With the verified maintainer toolchain, write the target `*.hex`, or write `*.bin` at `0x08000000` (H750 has a single 128 KiB sector; H743 has dual banks, but this candidate uses only the starting application image and claims no OTA/dual-bank rollback). Example, only after confirming tool and target: `STM32_Programmer_CLI -c port=SWD -w <file>.hex -v -rst`.
3. Do not change option bytes, read protection or production configuration; do not erase unrelated regions; do not use full-chip erase as a routine step.
4. Reset and verify/read back the programmed image when supported; on failure, target mismatch or anomaly, stop and restore a known image.
5. After reset, read `GET_INFO` read-only as a maintainer: expect app `1.1.0`, protocol `1.1`, hardware `V1-mini`, layout01, matching the BIN digest. Stop if app/target/layout differs.
6. Hardware validation is still pending; complete the validation items below before any production use.

## 4. Recovery

- This candidate claims no automatic rollback, dual-partition or OTA. Recovery requires rewriting a known image for the same MCU target through the same SWD flow.
- No user-writable calibration region is provided. Do not change option bytes/read protection. After power loss, IWDG or fault, a reboot starts from safe idle; real power-loss recovery is unverified.

## 5. Pending hardware validation

- Per-image INFO readback, flashing/readback, real USB/UART acquisition, timing/throughput/endurance, ADC noise/offset/drift/crosstalk, real 5M/10M/30M/50M/open/100 Ω cases, F/U experimental profiles, power-loss/reset and rollback have not been executed.
- See the project's B rework 02 delivery, C re-verification and lead-acceptance records for detailed offline evidence and limits; this release page summarises the candidate and its validation boundary.
