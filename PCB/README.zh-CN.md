# L1 V1-mini PCB

[English](README.md) · 简体中文

这是已公开的 **L1 V1-mini 12 × 12** PCB 源码浏览入口。**阶段：设计验证版；硬件尚未实板验收，不是可直接制造/贴片的成品。** 原生文件位于 [`hardware/L1/V1-mini/`](../hardware/L1/V1-mini/README.zh-CN.md)；本目录只是索引，不是第二份副本。

- **板型 / 修订：**L1 / V1-mini · 可编辑的嘉立创 EDA 专业版（EasyEDA Pro）文件夹化工程
- **PCB 源码：**[`PCB_12X12无源电阻读出验证板V1-mini.epcb2`](../hardware/L1/V1-mini/12X12无源电阻读出验证板V1-mini/pcb/PCB_12X12无源电阻读出验证板V1-mini.epcb2)
- **完整工程入口：**[`12X12无源电阻读出验证板V1-mini.eprj3`](../hardware/L1/V1-mini/12X12无源电阻读出验证板V1-mini/12X12无源电阻读出验证板V1-mini.eprj3)
- **完整工程与硬件说明：**[hardware/L1/V1-mini/README.zh-CN.md](../hardware/L1/V1-mini/README.zh-CN.md)
- **原理图浏览入口：**[SCH/README.zh-CN.md](../SCH/README.zh-CN.md) · **仓库首页：**[README.zh-CN.md](../README.zh-CN.md)

## 如何使用这些文件

请下载或检出完整仓库/目录层级，然后在兼容的嘉立创 EDA 专业版中打开工程入口 [`12X12无源电阻读出验证板V1-mini.eprj3`](../hardware/L1/V1-mini/12X12无源电阻读出验证板V1-mini/12X12无源电阻读出验证板V1-mini.eprj3)。`.epcb2` 是文件夹化工程的 PCB 源文件，不是可单独打开的 JSON/板文件；GitHub 预览不是原生编辑器。PCB 文件名保留 `PCB_` 前缀；工程和 PCB 文件名以 `-mini` 结尾，原理图子目录没有该后缀。

文件头记录 `editVersion` 4.1.128；本次发布未验证最低兼容版本。**本次发布未运行原生打开、ERC、DRC、重铺铜、未布线检查及制造输出检查**；在制板或装配前请在 EDA 中重新运行。当前公开的 1.0.1 固件候选对应旧布线，不能直接烧录到本版硬件。引脚、装配注意事项与固件兼容性见[硬件说明](../hardware/L1/V1-mini/README.zh-CN.md)。
