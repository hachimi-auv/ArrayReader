# L1 V1-mini 原理图（SCH）

[English](README.md) · 简体中文

这是已公开的 **L1 V1-mini 12 × 12** 原理图源码浏览入口。**阶段：设计验证版；硬件尚未实板验收，不是可直接制造/贴片的成品。** 原生文件位于 [`hardware/L1/V1-mini/`](../hardware/L1/V1-mini/README.zh-CN.md)；本目录只是索引，不是第二份副本。

- **板型 / 修订：**L1 / V1-mini · **可编辑的嘉立创 EDA 专业版（EasyEDA Pro）文件夹化工程**
- **完整工程与硬件说明：**[hardware/L1/V1-mini/README.zh-CN.md](../hardware/L1/V1-mini/README.zh-CN.md)
- **完整工程入口：**[`12X12无源电阻读出验证板V1-mini.eprj3`](../hardware/L1/V1-mini/12X12无源电阻读出验证板V1-mini/12X12无源电阻读出验证板V1-mini.eprj3)
- **PCB 浏览入口：**[PCB/README.zh-CN.md](../PCB/README.zh-CN.md) · **仓库首页：**[README.zh-CN.md](../README.zh-CN.md)

## 五个原理图页

| 页 | 文件直达 |
|---|---|
| MCU | [MCU.esch2](../hardware/L1/V1-mini/12X12无源电阻读出验证板V1-mini/sch/12X12无源电阻读出验证板V1/MCU.esch2) |
| PHY | [PHY.esch2](../hardware/L1/V1-mini/12X12无源电阻读出验证板V1-mini/sch/12X12无源电阻读出验证板V1/PHY.esch2) |
| 激励前端 | [激励前端.esch2](../hardware/L1/V1-mini/12X12无源电阻读出验证板V1-mini/sch/12X12无源电阻读出验证板V1/激励前端.esch2) |
| 读出前端 | [读出前端.esch2](../hardware/L1/V1-mini/12X12无源电阻读出验证板V1-mini/sch/12X12无源电阻读出验证板V1/读出前端.esch2) |
| 电源 | [电源.esch2](../hardware/L1/V1-mini/12X12无源电阻读出验证板V1-mini/sch/12X12无源电阻读出验证板V1/电源.esch2) |

- **原理图配置：**[`12X12无源电阻读出验证板V1.ecfg`](../hardware/L1/V1-mini/12X12无源电阻读出验证板V1-mini/sch/12X12无源电阻读出验证板V1/12X12无源电阻读出验证板V1.ecfg)。
- **目录提示：**原理图子目录是 `sch/12X12无源电阻读出验证板V1/`，末尾**没有 `-mini`**。请保留原目录名与层级。

## 如何使用这些文件

请下载或检出完整仓库/目录层级，然后在兼容的嘉立创 EDA 专业版中打开 [`12X12无源电阻读出验证板V1-mini.eprj3`](../hardware/L1/V1-mini/12X12无源电阻读出验证板V1-mini/12X12无源电阻读出验证板V1-mini.eprj3) 入口。该工程需要同级的 `sch/` 与 `pcb/`；只下载单个 `.esch2` 不构成完整工程。GitHub 文件预览不是原生编辑器。文件头记录 `editVersion` 4.1.128；本次发布未验证最低兼容版本。

原理图、引脚、固件兼容性与装配注意事项见[硬件说明](../hardware/L1/V1-mini/README.zh-CN.md)。**本次发布未运行原生打开、ERC 或 DRC**；在制板或装配前请在 EDA 中重新运行。当前公开的 1.0.1 固件候选对应旧布线，不能直接烧录到本版硬件。
