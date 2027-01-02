# Board compatibility

English · [简体中文](board-compatibility.zh-CN.md)

Status for ArrayReader 1.3.4 (2027-01-01). These are source/profile facts, not a hardware-validation claim.

| Board ID | Hardware revision | Model | Geometry | Direction | Readout scheme | Firmware in this tree | Status |
|---|---|---|---|---|---|---|---|
| L1 | V1-mini | 1 | 12 × 12 | FWD only | ctia_adc | tracked 1.0.1 candidate (`dual01-1.0.1`, older wiring; not compatible with the published V1-mini hardware design files); 1.1.0 dual-target candidate pre-release (H750VB/H743VI, layout01) | Design; offline source/candidate verification passed; hardware unverified |
| SIM | virtual | 0xFF01 | SIM-24: 24 × 40; SIM-32: 32 × 32 | FWD / REV | SIM-24: ctia_adc; SIM-32: ctia_time | none | Offline simulation only |
| SIM | large | 0xFF01 | SIM-100: 100 × 100 | FWD / REV | ctia_adc | none | Offline simulation only |
| Other | — | — | — | — | — | none | Not registered: read-only, no control |

## Rules

- L1 V1-mini is a 12 × 12 board with 12 row leads and 12 column leads and 24 ports; only `ctia_adc` is registered and only forward (FWD) row-drive / column-receive is supported. Use profile `L1-12` (`05_配置组合/L1-12.json`). The board definition is `03_板卡/L1/V1-mini/board.json`; `03_板卡/L1/V1-mini/固件/version.json` records firmware 1.0.1, hardware revision V1-mini, protocol major 1 / minor 1 and build_id `dual01-1.0.1`.
- The [published L1 V1-mini hardware design files](../hardware/L1/V1-mini/README.md) are a design-validation layout. The tracked 1.0.1 firmware candidate targets earlier wiring and is **not compatible** with them; no firmware has been board-validated for the published layout. The 1.1.0 dual-target candidate is an offline-verified, hardware-unverified pre-release for layout01 (H750VB/H743VI); it is not an automatic-update source and does not enable in-app writes. See the [hardware guide](../hardware/L1/V1-mini/README.md) for the current pin maps, cautions and the release `FLASH_GUIDE`.
- The L1 V1-mini firmware has `hardware_writes=false` and no declared update capability. It reports only the MCU die temperature source; sensor temperature is not equipped. Do not use reverse direction on L1.
- SIM is a draft virtual board (model 0xFF01) for simulation and playback only. SIM-24 uses `03_板卡/SIM/virtual.json` (64 ports) with `ctia_adc`; SIM-32 uses the same board with `ctia_time`; SIM-100 uses `03_板卡/SIM/large.json` (200 ports) with `ctia_adc`. Do not send SIM-only bidirectional commands to a real serial port.
- Other boards or revisions are not registered by default: the application treats them as read-only and does not allow control. Signed, compatibility-checked external `.arboard` support packages may extend support, but are not additional officially bundled hardware or hardware validation; unknown, ambiguous, mismatched or incompatible boards remain read-only, and external packages must not declare real hardware writes.
- Board definitions have `hardware_writes=false`; this round does not test hardware or change any board definition.

## Source of truth

- L1: [`board.json`](../03_板卡/L1/V1-mini/board.json), [`L1-12.json`](../05_配置组合/L1-12.json), [`version.json`](../03_板卡/L1/V1-mini/固件/version.json), [published hardware design files](../hardware/L1/V1-mini/README.md)
- SIM: [`virtual.json`](../03_板卡/SIM/virtual.json), [`large.json`](../03_板卡/SIM/large.json), [`SIM-24.json`](../05_配置组合/SIM-24.json), [`SIM-32.json`](../05_配置组合/SIM-32.json), [`SIM-100.json`](../05_配置组合/SIM-100.json)
- Schemes: [`ctia_adc.json`](../04_读出方案/ctia_adc.json), [`ctia_time.json`](../04_读出方案/ctia_time.json)
