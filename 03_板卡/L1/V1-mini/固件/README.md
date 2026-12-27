# L1 V1-mini 固件工程（STM32H743VIT6TR）· 1.0.1 修复02

语言 / Language: [简体中文](README.md) · [English](README.en.md)

**候选版本 1.0.1（修复02）· 双端01 · 离线验证，未实板、未烧录**  
应用版本 `1.0.1` · 硬件修订 `V1-mini` · model 1 · map_id 1 · fmt 1 · 协议 major 1 / minor 1  
修复02证据：`08_验证/待复验/双端01/firmware/修复02/`（旧 1.0.0 证据与发布都保留，未覆盖）  
发布候选：`09_发布/板端/L1/V1-mini/1.0.1`（不覆盖 1.0.0）

## 结构

| 路径 | 内容 |
|---|---|
| `src/core/` | 主机/目标共用 C：`proto.c/h`、`fw_core.c/h`、`r16.c/h`、`temp_cal.c/h`、`fw_version.h`（由 version.json 生成）、`adc_clock_plan.h`（F02修订→PLL3R/有效频率纯函数） |
| `src/target/` | `board_pins.c`, `clock.c`, `timebase.c`, `scan.c` (F01-F04), `temp_service.c` (F01/F05), `serial.c`, `usb_app.c`, `usbd_*.c`, `main.c`, `stm32h7xx_it.c`, `stm32h7xx_hal_conf.h`, `assert_failed.c` |
| `tests/` | `test_core.c` (328 断言) · `test_scan_flow.c` (76 断言，真实 scan.c/temp_service.c + host HAL stub) · `host_scan/`（HAL 伪寄存器模型） · `sim_board.c` · `make_trace.py` · `verify_trace.py` · `vectors.md` · `trace.jsonl` |
| `tools/` | `gen_version.py`, `build_host.py`, `build_target.py`（含 `--full-assert`）, `run_host_tests.py` |
| `linker/` | STM32H743VITX_FLASH.ld（FLASH 2MB, RAM_D1 512K, .dma_buffer 在 D2） |
| `third_party/` | ST HAL 1.11.7 + CMSIS device H7/core + ST USB Device Library（pinned commits 见 docs） |
| `docs/` | `引脚与时钟.md`, `采集时序预算.md`（已重写 F01-F05）, `温度与校准.md`, `实板核验清单.md`, `构建与复测.md`, `诊断与复测.md`, `已知问题.md`；每篇有 `.en.md`（同版英文，顶部互链） |
| `version.json` | 1.0.1，hardware V1-mini，protocol 1/1，build_id `dual01-1.0.1` |

## 修复02（相对 1.0.0）的要点
- **F01**：ADC1/ADC3 的 `c.Rank` 全部改 HAL `ADC_REGULAR_RANK_n` 常量（不是 1..12）。12 个 rank 指针
  的 SQR1..4 解码到 0x131C348B/0x11149204/0x0001038F/0，通道序 18,3,7,19,4,8,9,5,17,15,14,16；
  ADC3 SQR1=0x124C1/VREFINT19→TEMP18。host 直接走 `scan_init/scan_prepare/temp_service_init` 路径验证。
- **F02**：上电读 REV_ID；RevY PLL3_R=30 → 16MHz；RevV PLL3_R=15 → 32MHz 经模拟 ÷2 → 16MHz 有效。
  USB Q=10 48MHz 不变。未知修订 `board_rev_supported()=0` → ready=0（START 全 NOT_READY）。
  HAL Boost/CKMODE/PRESC 的推导值见 `docs/采集时序预算.md`（未实板读回）。
- **F03**：DMA block 改 `s_complete_seq` 单调完成序号 + `s_block_seq[2]` + `s_consumed_seq`；
  NDTR 转为 DMA 当前写块，处理前/快照拷贝后各查序号、所有权、ADC OVR/DMA 错。错序/缺口/覆盖 →
  未消费 seq 全标 invalid（acquired=invalid=data_seq 递增）→ fault BACKLOG，**绝不提交混合/旧帧**。
  main 的错误优先顺序也已改。
- **F04**：`scan_prepare()` 在 success ACK 入队前配置/武装（不触发），失败→ACK FAULT 回滚；ACK 入队成功
  才 `scan_commit()` 开 CEN/TRGO2。单次第24拍边界只是“计时器停触发”，等完成回调（可早/可晚）并校验
  后交单个 DATA；1000µs 未等到回调→fault ADC_DMA、owner=0、PB15 高。STOP 后 DMA 回调 → disarm 忽略。
- **F05**：新增 64 位扩展单调时钟（每次带 now 的 core API 用 uint32 差累加），AGE>3,000,000 就
  STALE 锁存并清值/时间；只有新 `fw_core_temp_update(VALID)` 才恢复。回绕不再复活旧样本。
  1Hz ADC3 采样新增安全窗：只在空闲或低速连续会话的 post-frame idle 有 ≥20ms 剩余时允许
  （10Hz N=1250→98,080µs 允许；500Hz→80µs 不允许；500Hz 仍 3s 后过期）。
- 其它不变：B/P2 公告（USB max 500000 mHz、UART 10000 mHz），F 不公告、不反扫、无更新能力；
  24 拍×2 触发×12 列=576 u16=144 R16/幅；无 TLV 0x21；无硬件写。

## 自测（1.0.1 未实板）
- `test_core.exe`：**328 passed, 0 failed**（原 290 + F02 时钟7 + F04 失败/回滚 + F05 回绕老化 等）；
- `test_scan_flow.exe`：**76 passed, 0 failed**（F01 SQR、F02 周期表位、F03 延迟/溢出、F04 早/晚/漏回调与 STOP）
- `trace.jsonl`：67 帧（30 host 请求 → 37 板端应答）、37 case，官方解析器 TRACE VALIDATION OK；版本变 1.0.1。
- 目标构建（xpack arm-none-eabi-gcc 15.2.1）：0 编译警告（libnosys 4 条 stub 链接警告）；
  FLASH 56,128 B (2.68%)、RAM_D1 94,000 B (17.93%)、RAM_D2 2,304 B (0.78%)。
  另做过 `--full-assert` (-DUSE_FULL_ASSERT) 调试 ARM 构建（FLASH 64,392B），成功。
- 未测：实板、示波器、DWT、500Hz 稳态、温度精度、热插拔、断电；见 `docs/实板核验清单.md`。

## 双语01（本轮）
- **只改注释/文档，不改行为、协议、时序或数据**：自有 C/LD 注释与 Python 注释/docstring 已按 ZH:/EN: 配对；
  源码与注释覆盖见 `08_验证/待复验/双语01/firmware/comment_stats.json`（机械计数，不代替语义审阅）。
- 文档：本 README 有 [English twin](README.en.md)；`docs/*.md` 各有 `.en.md`。构建步骤见 `docs/构建与复测.md`，
  诊断与复测见 `docs/诊断与复测.md`，人工诊断 ID 在 `08_验证/待复验/双语01/firmware/diagnostics.tsv`。
- 已知 F06（单次 DATA 入队失败只计数、无明确故障）与 F07（快照后的 t0 读取时序）单列在 `docs/已知问题.md`，
  **双语01 本轮没有修它们**，避免把行为改动混入翻译轮。上一轮 1.0.1 build/flash 哈希不变。

## 复测（在平台根目录）
```powershell
python -B 02_通信与协议/examples/check_v1.py
python -B 02_通信与协议/examples/check_bidirectional.py
python -B 02_通信与协议/examples/check_temperature.py
python -B "03_板卡/L1/V1-mini/固件/tools/run_host_tests.py" --cc "<host-gcc.exe>" `
  --evidence-dir "08_验证/待复验/双端01/firmware/修复02"
# ARM 正常构建（中文路径经 ASCII junction，例如 C:\fwlink）
python -B C:\fwlink\tools\build_target.py --gcc "<xpack-...>/bin"
python -B C:\fwlink\tools\build_target.py --full-assert --out build\target_assert --gcc "<xpack-...>/bin"
python -B "03_板卡/L1/V1-mini/固件/tools/gen_version.py" --check
python -B "03_板卡/L1/V1-mini/固件/tests/verify_trace.py" --trace "08_验证/待复验/双端01/firmware/修复02/trace.jsonl"
```
完整可执行路径/日志见 `08_验证/待复验/双端01/firmware/修复02/复测命令.md`。

## 环境备注
- 本机路径含中文：ARM GCC cc1 不接受中文 -I 路径 -> ASCII junction 后运行 build_target.py；
  主机 w64devkit GCC 写中文目录遇到沙箱 ACL 时给 build 目录低完整性标签，或换英文临时路径；
  `build_host.py` 已把子进程 TEMP/TMP 设为 `build/tmp`。
- `build/target/obj/` 是可再生 .o；成品 `build/target/firmware.{elf,map,hex,bin}`，debug assert 输出在
  `build/target_assert`，日志 `build/build_target.log` / `build/build_target_assert.log`。
