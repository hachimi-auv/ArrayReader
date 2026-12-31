# L1 V1-mini schematics (SCH)

English · [简体中文](README.zh-CN.md)

This is the browsing entrance for the published **L1 V1-mini 12 × 12** schematic sources. **Stage: design-validation; the hardware has not been board-validated and is not fabrication-ready.** The actual native files live under [`hardware/L1/V1-mini/`](../hardware/L1/V1-mini/README.md); this folder is an index, not a second copy.

- **Board / revision:** L1 / V1-mini · **editable EasyEDA Pro (嘉立创 EDA 专业版) folder-based project**
- **Complete project and hardware notes:** [hardware/L1/V1-mini/README.md](../hardware/L1/V1-mini/README.md)
- **Complete project entry:** [`12X12无源电阻读出验证板V1-mini.eprj3`](../hardware/L1/V1-mini/12X12无源电阻读出验证板V1-mini/12X12无源电阻读出验证板V1-mini.eprj3)
- **PCB browsing entrance:** [PCB/README.md](../PCB/README.md) · **Repository home:** [README.md](../README.md)

## Five schematic sheets

| Sheet | Direct file |
|---|---|
| MCU | [MCU.esch2](../hardware/L1/V1-mini/12X12无源电阻读出验证板V1-mini/sch/12X12无源电阻读出验证板V1/MCU.esch2) |
| PHY | [PHY.esch2](../hardware/L1/V1-mini/12X12无源电阻读出验证板V1-mini/sch/12X12无源电阻读出验证板V1/PHY.esch2) |
| Excitation front-end | [激励前端.esch2](../hardware/L1/V1-mini/12X12无源电阻读出验证板V1-mini/sch/12X12无源电阻读出验证板V1/激励前端.esch2) |
| Readout front-end | [读出前端.esch2](../hardware/L1/V1-mini/12X12无源电阻读出验证板V1-mini/sch/12X12无源电阻读出验证板V1/读出前端.esch2) |
| Power | [电源.esch2](../hardware/L1/V1-mini/12X12无源电阻读出验证板V1-mini/sch/12X12无源电阻读出验证板V1/电源.esch2) |

- **Schematic configuration:** [`12X12无源电阻读出验证板V1.ecfg`](../hardware/L1/V1-mini/12X12无源电阻读出验证板V1-mini/sch/12X12无源电阻读出验证板V1/12X12无源电阻读出验证板V1.ecfg).
- **Project folder note:** the schematic subdirectory is `sch/12X12无源电阻读出验证板V1/` — it has **no `-mini` suffix**. Keep the original folder names and hierarchy.

## How to use these files

Download or check out the complete repository/folder hierarchy, then open the [`12X12无源电阻读出验证板V1-mini.eprj3`](../hardware/L1/V1-mini/12X12无源电阻读出验证板V1-mini/12X12无源电阻读出验证板V1-mini.eprj3) index in a compatible EasyEDA Pro version. The folder-based project uses `sch/` and `pcb/` siblings; opening a single downloaded `.esch2` is not a complete project. GitHub's file preview is not the native editor. The file headers record `editVersion` 4.1.128; no minimum compatible version was verified.

The schematic, pinout, firmware-compatibility and assembly cautions are maintained in the [hardware guide](../hardware/L1/V1-mini/README.md). **Native opening, ERC and DRC were not run for this publication**; re-run them in the EDA tool before fabrication or assembly. The current publicly published firmware 1.0.1 candidate targets older wiring and must not be flashed to this layout.
