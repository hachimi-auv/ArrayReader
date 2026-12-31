# L1 V1-mini PCB

English · [简体中文](README.zh-CN.md)

This is the browsing entrance for the published **L1 V1-mini 12 × 12** PCB source. **Stage: design-validation; the hardware has not been board-validated and is not fabrication-ready.** The actual native file lives under [`hardware/L1/V1-mini/`](../hardware/L1/V1-mini/README.md); this folder is an index, not a second copy.

- **Board / revision:** L1 / V1-mini · editable EasyEDA Pro (嘉立创 EDA 专业版) folder-based project
- **PCB source:** [`PCB_12X12无源电阻读出验证板V1-mini.epcb2`](../hardware/L1/V1-mini/12X12无源电阻读出验证板V1-mini/pcb/PCB_12X12无源电阻读出验证板V1-mini.epcb2)
- **Complete project entry:** [`12X12无源电阻读出验证板V1-mini.eprj3`](../hardware/L1/V1-mini/12X12无源电阻读出验证板V1-mini/12X12无源电阻读出验证板V1-mini.eprj3)
- **Complete project and hardware notes:** [hardware/L1/V1-mini/README.md](../hardware/L1/V1-mini/README.md)
- **Schematic browsing entrance:** [SCH/README.md](../SCH/README.md) · **Repository home:** [README.md](../README.md)

## How to use these files

Download or check out the complete repository/folder hierarchy and open the project index [`12X12无源电阻读出验证板V1-mini.eprj3`](../hardware/L1/V1-mini/12X12无源电阻读出验证板V1-mini/12X12无源电阻读出验证板V1-mini.eprj3) in a compatible EasyEDA Pro version. `.epcb2` is a folder-based-project PCB source, not a standalone JSON/board file; GitHub's preview is not the native editor. The PCB filename keeps its `PCB_` prefix; the project and PCB filenames end in `-mini`, while the schematic subdirectory does not.

The file headers record `editVersion` 4.1.128; no minimum compatible version was verified. **Native opening, ERC, DRC, repour, unrouted and manufacturing-output checks were not run for this publication**; re-run them in the EDA tool before fabrication or assembly. The current publicly published firmware 1.0.1 candidate targets older wiring and must not be flashed to this layout. See the [hardware guide](../hardware/L1/V1-mini/README.md) for pinout, assembly cautions and firmware compatibility.
