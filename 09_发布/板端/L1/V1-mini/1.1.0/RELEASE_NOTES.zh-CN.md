# L1 V1-mini 固件 1.1.0 · 双目标离线验证候选（未实板）

**标签 / Tag:** `fw-L1-V1-mini-v1.1.0` · **日期 / Date:** 2027-01-02 · **预发布 / Pre-release**

**状态：离线验证候选；未实板、未烧录、非生产签名、未启用自动更新。** 本发布不是正式生产更新源，桌面/网页端仍不提供固件写入入口；请勿将其当作已实板验收版本。

## 内容 / What is included

- 目标：L1 V1-mini、**layout01**（2026-12-31 的 1.0.2 接线）、v1.1 协议、应用 **1.1.0**。
- 两个 MCU 目标，normal 构建（各带 BIN/HEX、manifest、build record）：
  - **H750VB** · STM32H750VBT6 · 128 KiB · build_id `dualhsm01-1.1.0-h750vb` · BIN SHA-256 `6bd2583354bd6de7757fce9d04950eefbc88dc6799c36ddcd5afb408af5e16cc`
  - **H743VI** · STM32H743VIT6 · 2048 KiB · build_id `dualhsm01-1.1.0-h743vi` · BIN SHA-256 `67b8e7b4c2e57973fd4bead670cd6f58c1ce2297c0e2fa49e565388223cec2ae`
- 本发布基于 **B 返修 02**；与 B 返修 01 同版本同 build_id，但 BIN 摘要不同，联调/烧录必须以 BIN SHA-256 区分。
- 附件还包含 `manifest-H750VB/H743VI.json`、`build_record-H750VB/H743VI.md`、双语 `FLASH_GUIDE`、`RELEASE_NOTES` 和 `FW-SHA256SUMS.txt`。

## 兼容性与重要警告 / Compatibility and warnings

- **旧 1.0.1 候选不能用于本硬件。** 旧 `fw-L1-V1-mini-v1.0.1` 面向旧布线，继续保留作历史；不要烧到 layout01 V1-mini。
- **不要从桌面或网页应用烧录。** 应用内固件写入/安装继续关闭；网页只读显示固件身份与“固件包未核验”。本 Release 不含自动更新目录、生产信任、生产签名或 `.arfw` 更新包。
- **仅维护者按 SWD 流程操作。** CN2 为自定义 2×5 1.27 mm 排针，不是标准 Cortex 10 针接口；逐针确认后再接。详见 `FLASH_GUIDE`。
- **未实板验收。** 真实 INFO 回读、烧录/回读、USB/UART 真实采集、精度/噪声/时序/长稳、F/U 实验档、断电恢复和回滚均未执行；H750 不承诺双分区/断电无损回滚，H743 双 Bank 不等于 OTA。

## 已完成的离线验证 / Offline verification

- 受控构建核对 8/8（2 目标 × normal/assert/experimental_normal/experimental_assert）；本发布仅附 normal 构建。
- 主机测试、协议向量、构建清单、host INFO 证据和 C 严格源校验通过；A 分发修正 01 的 A-01…A-08 与 C 变更后复验通过（候选仍 `installable=false`、`hardware_writes=false`、`hardware_verified=false`）。
- 桌面基线/新增测试 312/312、280/280，C 独立逐项 46/46；网页 W 只读身份与会话回归通过。上述均为离线/模拟/隔离证据，不替代实板验收。

## 使用入口 / How to use

1. 确认硬件为 L1 V1-mini / layout01，并核对板上实际 MCU 型号。
2. 只下载匹配 MCU 的 BIN/HEX；用 `FW-SHA256SUMS.txt` 核对 SHA-256。
3. 由有权限的维护者按 `FLASH_GUIDE` 的 SWD 流程写入，复位后只读核对 `GET_INFO`（app 1.1.0、protocol 1.1、layout01、目标正确）。
4. 任何目标不符、校验失败或未完成实板验证的情况，停止使用并恢复已知镜像。

## 未发布内容 / Not included

- 未生成/使用生产密钥，未修改 `production_trust.json`（仍为空）；不构成正式发布、在线升级源或烧录授权。
- 旧 Release、旧 `catalog-v1.json`、旧源、桌面 1.3.4 发布资产保持不变；本发布未新增桌面/网页安装包。

完整证据与边界见仓库 README、`FLASH_GUIDE` 与项目内双固件离线验收记录。 / Full evidence and limits: repository README, `FLASH_GUIDE` and the offline acceptance records in the project archive.