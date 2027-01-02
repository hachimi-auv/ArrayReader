# L1 V1-mini H743VI · 固件 1.1.0 候选构建记录 / Firmware 1.1.0 candidate build record

**状态 / Status:** 离线验证候选；未实板、未烧录 / offline-verified candidate; not tested on hardware, not flashed.  
**目标 / Target:** L1 V1-mini / STM32H743VIT6 / Flash 2048 KiB / layout01 / normal build  
**版本 / Version:** app **1.1.0** · base build_id **dualhsm01-1.1.0-h743vi** · protocol **1.1**  
**构建批次 / Build batch:** B 返修 02（2027-01-01）；与 B 返修 01 同版本同 build_id，但 BIN SHA-256 不同，烧录/联调必须以本记录与 manifest 的 BIN 摘要区分。 / B rework 02; same version/build_id as rework 01 but distinct BIN digest.

## 产物 / Artifacts

| 文件 / File | 字节 / Bytes | SHA-256 |
|---|---:|---|
| ArrayReader-fw-L1-V1-mini-H743VI-layout01-1.1.0-normal.bin | 62528 | `67b8e7b4c2e57973fd4bead670cd6f58c1ce2297c0e2fa49e565388223cec2ae` |
| ArrayReader-fw-L1-V1-mini-H743VI-layout01-1.1.0-normal.hex | 175963 | `522d53be9f09bbfe42ed5c7fa61c5ab9a1221f01a265234bc4a72aebc47890a7` |
| manifest-H743VI.json | 3688 | `2a99274bda6238b92caab3aa73813ae864fd15aecacbc9b80325978f3084f075` |
| firmware-H743VI.elf（本地归档，不上传 Release / local archive, not uploaded） | 2549940 | `8d1de72b9db0005d1038eda59431a35f96b1a1650828b906ba0c7c1fc82dacde` |
| firmware-H743VI.map（本地归档，不上传 Release / local archive, not uploaded） | 1598410 | `a58738f36b250af2c809ef82f64c310e2b8a1ed83858053c01c39c19bf73b294` |

下载附件以 Release 的 `FW-SHA256SUMS.txt` 及本表 BIN/HEX 摘要为准。 / Verify downloaded assets against `FW-SHA256SUMS.txt` and the BIN/HEX digests above.

## 构建信息 / Build facts

- 工具链 / Toolchain: xPack GNU Arm Embedded GCC **15.2.1 20251203** (`arm-none-eabi-gcc` 15.2.1-1.1); `-mcpu=cortex-m7 -mthumb -mfpu=fpv5-d16 -mfloat-abi=hard -std=c11 -O2 -g3`。
- 宏 / Macros: `-DSTM32H743xx`、`-DUSE_HAL_DRIVER`、`-DFW_TARGET_CODE=2`、`-DNDEBUG`（normal 变体，不含实验档公告）。manifest 的 `compile_defines` 仅列 FW_*；实际编译宏由构建日志核对（B-01 说明）。
- 内存占用 / Memory: FLASH **62528 B / 2097152 B (2.98%)**；RAM_D1 **89,368 B / 512 KiB (17.05%)**；RAM_D2 **2,304 B / 288 KiB (0.78%)**；ITCM/DTCM/RAM_D3 0。
- 源码输入 / Input digests (from manifest): `targets.json` `65c7fec117be2bd73fddc25706f5acb0a2660efd03f260dccf064f08e984e299`；`version.json` `b7207aeef9c1d855946c20fff5d4a4cbe7f7c60d7991ba02ef3229e682e72549`；`fw_target.h` `5f2999286b3ede2e7d0166735d7432af2b7c382ca7a7d410e7445116318fa52d`。
- 关键校验 / Checks: manifest 的 flash 边界/重叠/已用范围/数据初始化检查均为 true；C 受控构建核对 8/8（2 目标 × 4 变体）通过，含 normal 目标。
- 说明 / Note: 候选未声明固件写入/在线更新能力（`hardware_writes=false`、`update capability none declared`）；本记录只用于离线构建追溯，不构成烧录或发布授权。 / Candidate declares no firmware-write or online-update capability; this record is build provenance, not flashing or release authorization.
