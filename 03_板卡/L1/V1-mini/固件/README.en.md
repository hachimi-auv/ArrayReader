# L1 V1-mini firmware (STM32H743VIT6TR) · 1.0.1 fix 02

Language / 语言: [English](README.en.md) · [简体中文](README.md)

**Candidate 1.0.1 (fix 02) · dual-end 01 · offline verification, not tested on hardware, not flashed**
Application version `1.0.1` · hardware revision `V1-mini` · model 1 · map_id 1 · fmt 1 · protocol major 1 / minor 1
Fix-02 evidence: `08_验证/待复验/双端01/firmware/修复02/` (old 1.0.0 evidence and release preserved)
Release candidate: `09_发布/板端/L1/V1-mini/1.0.1` (does not replace 1.0.0)

## Layout

| Path | Content |
|---|---|
| `src/core/` | Host/target shared C: `proto.c/h`, `fw_core.c/h`, `r16.c/h`, `temp_cal.c/h`, `fw_version.h` (generated from version.json), `adc_clock_plan.h` (F02 revision→PLL3R/effective clock pure functions) |
| `src/target/` | `board_pins.c`, `clock.c`, `timebase.c`, `scan.c` (F01-F04), `temp_service.c` (F01/F05), `serial.c`, `usb_app.c`, `usbd_*.c`, `main.c`, `stm32h7xx_it.c`, `stm32h7xx_hal_conf.h`, `assert_failed.c` |
| `tests/` | `test_core.c` (328 assertions) · `test_scan_flow.c` (76 assertions; real scan.c/temp_service.c + host HAL stub) · `host_scan/` (HAL register model) · `sim_board.c` · `make_trace.py` · `verify_trace.py` · `vectors.md` · `trace.jsonl` |
| `tools/` | `gen_version.py`, `build_host.py`, `build_target.py` (incl. `--full-assert`), `run_host_tests.py`, `check_bilingual_comments.py` |
| `linker/` | STM32H743VITX_FLASH.ld (FLASH 2 MB, RAM_D1 512 KB, .dma_buffer in D2) |
| `third_party/` | ST HAL 1.11.7 + CMSIS device H7/core + ST USB Device Library (pinned commits in docs) |
| `docs/` | `引脚与时钟.md`, `采集时序预算.md`, `温度与校准.md`, `实板核验清单.md`, `构建与复测.md`, `诊断与复测.md`, `已知问题.md`; each has a same-version `.en.md` twin with top links |
| `version.json` | 1.0.1, hardware V1-mini, protocol 1/1, build_id `dual01-1.0.1` |

## Fix 02 (relative to 1.0.0) highlights
- **F01**: every ADC1/ADC3 `c.Rank` now uses HAL `ADC_REGULAR_RANK_n` constants (not 1..12). Decoding the
  12 rank entries gives SQR1..4 = 0x131C348B/0x11149204/0x0001038F/0 and channel order
  18,3,7,19,4,8,9,5,17,15,14,16; ADC3 SQR1=0x124C1/VREFINT19→TEMP18. Host tests take the real
  `scan_init/scan_prepare/temp_service_init` path.
- **F02**: read REV_ID at boot; RevY PLL3_R=30 → 16 MHz; RevV PLL3_R=15 → 32 MHz analog ÷2 → 16 MHz effective.
  USB Q=10 48 MHz unchanged. Unknown revision `board_rev_supported()=0` → ready=0 (all STARTs NOT_READY).
  HAL Boost/CKMODE/PRESC derived values are in `docs/采集时序预算.en.md` (not a board readback).
- **F03**: DMA block now has `s_complete_seq` monotonic completion sequence + `s_block_seq[2]` + `s_consumed_seq`;
  NDTR gives the block currently written by DMA; check sequence/ownership/ADC OVR/DMA error before and
  after the snapshot copy. Wrong order/gap/overwrite → all unconsumed seqs marked invalid
  (acquired=invalid=data_seq advance) → fault BACKLOG; **never submit a mixed/stale frame**.
  The main loop now checks errors first.
- **F04**: `scan_prepare()` configures/arms before the success ACK is queued (no triggers); failure → ACK FAULT
  with rollback; only after ACK is queued `scan_commit()` enables CEN/TRGO2. The 24th boundary of a single
  frame just stops triggers; wait for completion callback (may be early or late), validate, then hand over
  the single DATA; 1000 µs without callback → fault ADC_DMA, owner=0, PB15 high. STOP disarms and late DMA
  callbacks are ignored.
- **F05**: new 64-bit extended monotonic clock (every timed core API adds uint32 differences); AGE>3,000,000
  latches STALE and zeroes value/time; only a new `fw_core_temp_update(VALID)` recovers. Wrap no longer revives
  old samples. 1 Hz ADC3 sampling now also allowed in the post-frame idle gap of low-rate sessions if
  >=20 ms remains (10 Hz N=1250 → 98,080 µs allowed; 500 Hz → 80 µs not allowed; 500 Hz goes stale after 3 s).
- Unchanged: B/P2 announced (USB max 500000 mHz, UART 10000 mHz), F not announced, no reverse scan, no update
  capability; 24 ticks×2 triggers×12 columns=576 u16=144 R16/frame; no TLV 0x21; no hardware writes.

## Self-test (1.0.1, not on hardware)
- `test_core.exe`: **328 passed, 0 failed** (old 290 + 7 F02 clock + F04 failure/rollback + F05 wrap aging etc.);
- `test_scan_flow.exe`: **76 passed, 0 failed** (F01 SQR, F02 timing registers, F03 delayed/overrun, F04 early/late/lost callback & STOP);
- `trace.jsonl`: 67 frames (30 host requests → 37 board responses), 37 cases, official TRACE VALIDATION OK; version is 1.0.1;
- target build (xpack arm-none-eabi-gcc 15.2.1): 0 compile warnings (4 libnosys unused-stub link warnings);
  FLASH 56,128 B (2.68%), RAM_D1 94,000 B (17.93%), RAM_D2 2,304 B (0.78%).
  A `--full-assert` (-DUSE_FULL_ASSERT) debug ARM build (FLASH 64,392 B) also succeeded.
- Not measured: hardware, oscilloscope, DWT, 500 Hz soak, temperature accuracy, hot-plug, power-off; see `docs/实板核验清单.en.md`.

## Bilingual01 (this round)
- **Comments/documentation only; behaviour, protocol, timing and data are unchanged.** Self-owned C/LD comments
  and Python comments/docstrings are paired by ZH:/EN:; see `08_验证/待复验/双语01/firmware/comment_stats.json`
  (lexical counts only, not a substitute for semantic review).
- Docs: this README has a [Chinese twin](README.md); every `docs/*.md` has an `.en.md`. Build steps:
  `docs/构建与复测.en.md`; diagnostics/retest: `docs/诊断与复测.en.md`; manual diagnostic IDs:
  `08_验证/待复验/双语01/firmware/diagnostics.tsv`.
- Known F06 (single DATA enqueue failure only increments counters) and F07 (post-snapshot t0 read timing) are
  tracked separately in `docs/已知问题.en.md`. **Bilingual01 did not fix them** (no behavioural changes in
  this translation round). The 1.0.1 build/flash hashes of the previous round are preserved.

## Retest (from the platform root)
```powershell
python -B 02_通信与协议/examples/check_v1.py
python -B 02_通信与协议/examples/check_bidirectional.py
python -B 02_通信与协议/examples/check_temperature.py
python -B "03_板卡/L1/V1-mini/固件/tools/run_host_tests.py" --cc "<host-gcc.exe>" `
  --evidence-dir "08_验证/待复验/双语01/firmware/after"
# ARM normal build (non-ASCII path via ASCII junction, e.g. C:\fwlink)
python -B C:\fwlink\tools\build_target.py --gcc "<xpack-...>/bin"
python -B C:\fwlink\tools\build_target.py --full-assert --out build\target_assert --gcc "<xpack-...>/bin"
python -B "03_板卡/L1/V1-mini/固件/tools/gen_version.py" --check
python -B "03_板卡/L1/V1-mini/固件/tests/verify_trace.py" --trace "08_验证/待复验/双语01/firmware/after/trace.jsonl"
```
Full commands/logs: `08_验证/待复验/双语01/firmware/复测命令.md`.

## Environment notes
- This host path contains Chinese: ARM GCC cc1 rejects non-ASCII -I paths -> use an ASCII junction; for host
  w64devkit GCC sandbox ACL issues on the Chinese directory, set the build directory low integrity or use an
  ASCII temp path; `build_host.py` sets the child TEMP/TMP to `build/tmp`.
- `build/target/obj/` is regenerable .o; outputs: `build/target/firmware.{elf,map,hex,bin}`, debug-assert in
  `build/target_assert`, logs `build/build_target.log` / `build/build_target_assert.log`.
