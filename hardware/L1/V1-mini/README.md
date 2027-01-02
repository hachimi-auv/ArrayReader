# L1 V1-mini · 12 × 12 array readout board hardware design files

English · [简体中文](README.zh-CN.md)

**Stage: design-validation — hardware has not yet been brought up or accepted.** This directory publishes the editable EasyEDA Pro (嘉立创 EDA 专业版) design files for the L1 V1-mini 12 × 12 board for design review, hardware/firmware coordination and issue reproduction. It is not a production release, not a direct-order or fabrication/assembly-ready package, and it makes no claim of measured performance or compatibility with arbitrary historical firmware.

[Complete project](#complete-project) · [Schematics (SCH)](../../../SCH/README.md) · [PCB](../../../PCB/README.md) · [Repository home](../../../README.md)

## At a glance

| Item | Current design |
|---|---|
| Board / revision | L1 / V1-mini |
| Array | 12 rows × 12 columns, 24 ports |
| Scan direction | Forward row-drive / column-receive only (`FWD`); reverse scan is not supported |
| Readout | Column CTIA + ADC (`ctia_adc`) |
| Processor | STM32H743VIT6TR (U38, LQFP-100) |
| PCB | 6 layers; outline approximately **75.0 × 42.0 mm** with R1.0 mm corners; 266 placed components and 153 named nets (snapshot counts) |
| Project format | Folder-based EasyEDA Pro project (`.eprj3` + `sch/` + `pcb/`) |
| Board-side firmware writes | No firmware-write or online-update capability is declared for this revision; do not flash from the app and do not raw-flash BIN/HEX |
| Hardware status | **Not powered/brought up, measured or flashed/integrated**; no measured power, clock, ADC, accuracy, hot-plug or long-term result |

## Complete project

```text
hardware/L1/V1-mini/
  README.md
  README.zh-CN.md
  12X12无源电阻读出验证板V1-mini/
    12X12无源电阻读出验证板V1-mini.eprj3
    sch/12X12无源电阻读出验证板V1/
      12X12无源电阻读出验证板V1.ecfg
      MCU.esch2
      PHY.esch2
      激励前端.esch2
      读出前端.esch2
      电源.esch2
    pcb/PCB_12X12无源电阻读出验证板V1-mini.epcb2
```

- **Complete project entry (native index):** [`12X12无源电阻读出验证板V1-mini.eprj3`](12X12无源电阻读出验证板V1-mini/12X12无源电阻读出验证板V1-mini.eprj3).
- Keep the original project name, case, Chinese directory names and levels. Note that the **schematic subdirectory has no `-mini` suffix** (`sch/12X12无源电阻读出验证板V1/`), and the PCB filename has the `PCB_` prefix.
- `SCH/` and `PCB/` at the repository root are browsing entrances with notes and direct links; the native files live here, not in duplicate copies.
- `eprj3-intro.md` (format introduction, not a project dependency) is not copied here. This directory also does not contain a BOM, Gerber, pick-and-place/coordinate file, stencil, purchase order, order data or supplier PDFs. Firmware and release assets are elsewhere in the repository, not in this hardware directory.
- **How to open:** download or check out the whole repository (or this complete directory hierarchy), then open the `.eprj3` index in a compatible EasyEDA Pro version. Downloading only the `.eprj3` or a single `.esch2`/`.epcb2` is not a complete project; GitHub's file preview is not the native editor. The native headers record `editVersion` `4.1.128`; no minimum compatible version or native-open result was verified for this publication.

## Five schematic sheets

| Sheet | File | Main contents |
|---|---|---|
| MCU | [MCU.esch2](12X12无源电阻读出验证板V1-mini/sch/12X12无源电阻读出验证板V1/MCU.esch2) | STM32H743VIT6TR, 25 MHz crystal X1 with C15/C16, USB1 native USB, U33 CH340X (USB2→UART8), SWD, reset/boot, decoupling and row/column signal routing |
| PHY | [PHY.esch2](12X12无源电阻读出验证板V1-mini/sch/12X12无源电阻读出验证板V1/PHY.esch2) | USB1/USB2 Type-C, FPC1/FPC2, ESD/protection, keys, CN2 programming/debug header |
| Excitation front-end | [激励前端.esch2](12X12无源电阻读出验证板V1-mini/sch/12X12无源电阻读出验证板V1/激励前端.esch2) | 12 row-selection switches, row buffer op-amps, `+1V65` midpoint and `EX` common node, `ROW1…ROW12` outputs |
| Readout front-end | [读出前端.esch2](12X12无源电阻读出验证板V1-mini/sch/12X12无源电阻读出验证板V1/读出前端.esch2) | 12 CTIA column integrators (U7/U14/U17), 12 reset switches, integration capacitors C1–C12, `ADC1…ADC12` outputs and common `AFE_RST` |
| Power | [电源.esch2](12X12无源电阻读出验证板V1-mini/sch/12X12无源电阻读出验证板V1/电源.esch2) | Dual-USB VBUS combining, CH217A, 3.3 V digital/analog rails, reference and `VREF+/VREF−/+1V65/EX` polarity switching, LEDs and filtering |

## Interfaces and pinouts

### External interfaces

- **USB1 Type-C:** native MCU USB (PA11/PA12), with R42/R43 22 Ω series resistors and ESD protection.
- **USB2 Type-C:** U33 CH340X USB-UART bridge; TXD/RXD pass through R50/R49 100 Ω to MCU UART8 (PE0 = RXD, PE1 = TXD).
- **FPC1 (columns) and FPC2 (rows):** 12-pin 0.5 mm FPC connectors. The 12 signal pins used in this design are listed below; the remaining pins are unconnected.
- **CN2:** custom 2×5, 1.27 mm header, **not a standard Cortex 10-pin debug connector**. Verified connections: pin 1 → 100 Ω → `MCU_NRST`; pin 2 → 100 Ω → `SWCLK`; pin 4 → 100 Ω → `SWDIO`; pin 5/6 → GND; pins 7/8 are tied together, pulled to GND through R69 10 MΩ and ESD-protected; pins 3/9/10 are unconnected. Check every pin before attaching a probe; do not plug in a standard debug ribbon directly.
- **Power:** USB1/USB2 VBUS are combined through D7/D8 and feed U32 CH217A (`VCC`); U42 generates `+3V3D`, U34 generates `+3V3A`, and L1 filters `VDDA`. There is no independent VBUS sense. Single-cable, dual-cable, unplug-one, sleep and backfeed behaviour needs first-board measurement.

### Row map (1-based; FPC2 pin numbers from the PCB netlist)

| Row | Row switch | Buffer op-amp | Row-select MCU GPIO | FPC2 pin |
|---|---|---|---|---|
| ROW1 | U4 | U1 | PE11 | 6 |
| ROW2 | U3 | U1 | PE13 | 7 |
| ROW3 | U5 | U1 | PE14 | 8 |
| ROW4 | U6 | U1 | PE12 | 5 |
| ROW5 | U25 | U24 | PE7 | 2 |
| ROW6 | U23 | U24 | PE9 | 3 |
| ROW7 | U22 | U24 | PE10 | 4 |
| ROW8 | U21 | U24 | PE8 | 1 |
| ROW9 | U30 | U29 | PE15 | 10 |
| ROW10 | U28 | U29 | PB13 | 11 |
| ROW11 | U27 | U29 | PB14 | 12 |
| ROW12 | U26 | U29 | PB12 | 9 |

- Row-select signals leave the MCU through 47 Ω resistor arrays RN4/RN5/RN6 to become `SEL1…SEL12`; the GPIO allocation is **PE7…PE15 (GPIOE mask `0xFF80`) and PB12…PB14 (GPIOB mask `0x7000`)**. PB15 is not a row select; it drives `AFE_RST` separately. Do not overwrite whole GPIO ports in firmware.
- Row switches are 74LVC1G3157 devices: **SEL high selects `EX`; SEL low selects `+1V65`**. Unselected rows remain at the `+1V65` midpoint.
- **PD8 drives the U37 select input through R75 47 Ω** (R71 10 kΩ pull-down): **PD8 low selects `VREF+`; PD8 high selects `VREF−`**. The positive forward phase therefore uses **PD8 low**. The U37 output drives `EX` through U44 and R73 47 Ω.
- `AFE_RST` is driven by **PB15 through R72 33 Ω** with R61 4.7 kΩ pulling up to `+3V3A`; the net connects to all 12 reset switches.

### Column map (1-based; FPC1 pin numbers from the PCB netlist)

| Column | Integrator op-amp | Reset switch | Integration cap | ADC1 channel | MCU GPIO | FPC1 pin |
|---|---|---|---|---:|---|---|
| COL1 | U7 | U2 | C1 | INP18 | PA4 | 6 |
| COL2 | U7 | U8 | C2 | INP7 | PA7 | 7 |
| COL3 | U7 | U9 | C3 | INP3 | PA6 | 8 |
| COL4 | U7 | U11 | C4 | INP19 | PA5 | 5 |
| COL5 | U14 | U15 | C8 | INP4 | PC4 | 11 |
| COL6 | U14 | U13 | C7 | INP9 | PB0 | 12 |
| COL7 | U14 | U12 | C6 | INP5 | PB1 | 10 |
| COL8 | U14 | U10 | C5 | INP8 | PC5 | 9 |
| COL9 | U17 | U16 | C9 | INP16 | PA0 | 1 |
| COL10 | U17 | U18 | C10 | INP15 | PA3 | 2 |
| COL11 | U17 | U19 | C11 | INP14 | PA2 | 4 |
| COL12 | U17 | U20 | C12 | INP17 | PA1 | 3 |

- U7 integrates COL1–4, U14 integrates COL5–8, and U17 integrates COL9–12; C1–C12 are the integration capacitors. `ADC1…ADC12` connect through 47 Ω arrays RN1/RN2/RN3 to the MCU.
- The regular ADC1 channel sequence for columns 1→12 is **`18, 7, 3, 19, 4, 9, 5, 8, 16, 15, 14, 17`** (the INP column above). Note that columns 2/3/4 use `PA7/PA6/PA5`, so the sequence is not monotonic; verify against the actual netlist before configuring the ADC.
- Columns use single-ended CTIA readout; the board supports forward scan only. Noise, settling, linearity and 500 Hz transfer have not been measured.

## Firmware compatibility (important)

**The historical L1 V1-mini firmware 1.0.1 candidate (`dual01-1.0.1`) was not built for this wiring and must not be flashed directly to this hardware.** The [fw-L1-V1-mini-v1.1.0 pre-release](https://github.com/hachimi-auv/ArrayReader/releases/tag/fw-L1-V1-mini-v1.1.0) is an offline-verified, **hardware-unverified** candidate for this layout01 wiring (H750VB and H743VI normal builds). No firmware in this repository has yet been validated on this board revision, and neither desktop nor web applications expose a firmware write path.

| Item | This hardware layout | Published 1.0.1 candidate assumes |
|---|---|---|
| Row select | PE7…PE15 (split across GPIOE/GPIOB: `0xFF80` / `0x7000`) | PE4…PE15 on one port |
| EX polarity | PD8 low = `VREF+` (positive phase low) | positive phase = PD8 high |
| ADC1 column sequence | `18, 7, 3, 19, 4, 9, 5, 8, 16, 15, 14, 17` | a different column order |
| USB2 serial | CH340X → UART8 (PE0 RX / PE1 TX) | USART1 (PA9/PA10, not connected) |

- The **1.1.0 dual-target candidate** (`layout01`, app 1.1.0, protocol 1.1) is published as a pre-release with raw normal-build BIN/HEX assets, manifests, build records and a maintainer `FLASH_GUIDE`. It is offline-verified only, not hardware-validated, not production-signed and not an online-update source; no `.arfw` catalog package or production trust is published. Do not flash it from the app or without verifying the fitted MCU target; authorised maintainers must follow the SWD procedure and target checks in the release guide.
- The public `fw-L1-V1-mini-v1.0.1` Release ([tag](https://github.com/hachimi-auv/ArrayReader/releases/tag/fw-L1-V1-mini-v1.0.1)) is an older-wiring candidate and remains unchanged as a historical asset; it cannot be used with this hardware.
- Do not adapt this board through in-app updates, raw unverified `firmware.bin`/`firmware.hex` flashing or BOOT-option changes. Any firmware write needs the board-specific SWD procedure, target verification and datasheet review by the maintainer; the 1.1.0 candidate's `FLASH_GUIDE` documents the custom CN2 header and recovery limits.

## Design points to verify before fabrication and assembly

The items below come from checking effective attributes, footprints and nets in this snapshot. This is not a complete review or a production-ready BOM. **Before any fabrication, assembly or power-up, re-run native ERC/DRC, repour, unrouted checks and material review in EasyEDA Pro.**

| Item | What the current files show | Risk / what to confirm |
|---|---|---|
| Native EDA checks | Only file/record-level structural checks were performed for this publication | Native open, ERC, DRC, repour, unrouted/netlist export and Gerber/BOM output were **not run**; do not treat this as completed pre-fabrication review |
| Quad op-amp package | U1, U7, U14, U17, U24, U29 use effective part `TLV9064QDRQ1` with a **TSSOP-14** PCB footprint (0.65 mm) | The `DR` suffix denotes SOIC-14; confirm a TSSOP/PW orderable part or correct the footprint. Do not assemble the current combination as-is without resolving this |
| Analog-switch package | U3–U6, U21–U23, U25–U28, U30, U37 use effective part `SN74LVC1G3157DBVR` with a **SOT-363** PCB footprint (0.65 mm) | `DBV` is normally SOT-23-6; confirm a DCK/SOT-363 orderable part or correct the footprint. U43/U44 are `TLV9061IDCKR` in SOT-353 with the DCK pinout; do not substitute a DBV pinout |
| Crystal X1 | Device/description is `X322525MOB4SI` (3225 series, 25 MHz), while the PCB footprint is **X2016** | Confirm the final 25 MHz 2016 part, load, ESR, and pin 1/3 signal vs pin 2/4 ground; current device, footprint and 3D model disagree |
| C145/C146 | Effective `Value` is **1 nF**, but the underlying device `GCM155R71H104KE02D` and its description still say **100 nF** | Assembling the underlying 100 nF part changes the RC time constant around U44/R73–R75; confirm 1 nF in the BOM/assembly data |
| C34/C35 | Effective `Value` is **10 nF**, but the underlying device `GRM1555C1H102JA01D` is still **1 nF** | Confirm 10 nF in the BOM/assembly data, and check the actual regulator vendor data for output capacitance and DC-bias derating |
| R47 | Effective `Name` is **4.7 kΩ**, while the underlying device name is still `1k` | Do not assemble 4.7 Ω from the base device name or take a wrong BOM value; LED/fault-indicator current and brightness still need board measurement |
| Other R/C/arrays | Many parts use a generic library device plus an effective-value override — e.g. R61 = 4.7 kΩ, R72 = 33 Ω, R73–R75 = 47 Ω, RN1–RN6 = 47 Ω arrays — and the underlying `DeviceName` may differ | Generate the BOM/assembly data from the **effective schematic/PCB attributes** and verify item by item; do not rely on library device names or same-package substitutions |
| U34/U42 | Two `TPS7A9201DSKR-HX` regulators | Do not substitute TI documents for a prefix-matched part; verify reference, output voltage, EN/PG absolute limits, per-output capacitor requirements and DC-bias derating against the actual supplier data |
| Dual USB power | D7/D8 combine USB1/USB2 VBUS; no independent VBUS sense | Measure single-port, two-port sequential insertion, unplug-one, sleep/shutdown, backfeed and hot-plug current/ringing on the first board; do not assume software can guarantee supply compliance |
| CN2 | Custom 2×5, 1.27 mm pinout | Not the standard ARM Cortex 10-pin SWD pinout; a wrong adapter can drive or short signals. Verify pin by pin |
| First-board tests | X1, references/bias, 3V3 rails, USB/UART, row/column drive, CTIA integration, ADC, 500 Hz, accuracy, temperature drift, hot-plug and long-run | **All not done**; this design is not validated hardware or a production basis |

### Suggested first-board checks

1. For the first power-up, use a current-limited lab supply, verify `+3V3D`, `+3V3A`, `VDDA`, `+1V65`, `VREF+`, `VREF−` and `EX` before connecting a sensor or MCU debug probe.
2. Confirm the actual X1 part/load capacitors, reset/BOOT, custom SWD pin order and supply rails before attempting any download or row/column scan.
3. Until all rework/assembly and firmware adaptation checks are complete, do not use this board for measurement conclusions, high-value samples or automated systems where a wrong installation could cause harm.

## Validation status and what was not done

**Structural checks performed before publication:** all 8 native files are present; the `.eprj3` references for the five sheets, configuration and PCB match the files and titles on disk; every native record line parses without a format error; the public copy was produced from an isolated snapshot with account fields cleaned; the public copy preserves the circuit, components, nets, coordinates and sheet structure. These are file/record-level checks only, not EasyEDA's built-in schema validation, ERC or DRC.

**Not done:** native opening in EasyEDA Pro, ERC/DRC/repour/unrouted checks/netlist export, Gerber/assembly/BOM output validation, power or signal-integrity simulation, power-up, oscilloscope, clock, ADC/CTIA accuracy, USB/UART, 500 Hz, temperature, hot-plug, long-run testing, any firmware flashing or board acceptance. Online 3D-model preview after masking account fields has not been tested.

## Publication scope and metadata notes

- This change adds only these hardware design files and directly related bilingual documentation; it does not change software, firmware, version numbers, signed catalogues, Releases, tags, the website or CI.
- In the public copy, the former project account-owner UUID occurred only in `.eprj3` owner/creator/modifier/profile.owner, `META.source` and `3D Model` references. Those owner segments have been replaced with an unrelated random 32-hex placeholder while preserving the model/source-ID structure. The title-block `Draw By` value is now `N/A`; `Company` is a generic placeholder and is unchanged. `DOCHEAD.user` values `CONFIG` / empty / the document's own UUID are not account identifiers and were left unchanged.
- No global UUID replacement was performed: only the former account-owner UUID (in project owner fields, `META.source` and `3D Model` references) and the title-block `Draw By` value were cleaned. No circuit, electrical/part-number attribute, net, footprint, pad or layout was changed. In addition, the five sheets' repeated JLCEDA title-block SVG logo (embedded as base64 in `OBJ` records) had its non-visible `<desc>` author/email metadata removed while the visible artwork was retained; after this cleanup, no local paths, email addresses, credentials, order or payment data were found. The original public supplier datasheet/product-image URLs and part identifiers remain as component metadata; no supplier PDFs are uploaded.
- `eprj3-intro.md` was omitted from the public copy; no internal review, log, screenshot or local path is included.

## Related entries

- [Repository home (English)](../../../README.md) · [中文首页](../../../README.zh-CN.md)
- [Schematic browsing entrance](../../../SCH/README.md) · [PCB browsing entrance](../../../PCB/README.md)
- [Public firmware 1.0.1 candidate Release (older wiring; not for this hardware)](https://github.com/hachimi-auv/ArrayReader/releases/tag/fw-L1-V1-mini-v1.0.1)
