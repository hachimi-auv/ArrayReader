# Support matrix (Software update entry · ArrayReader 1.2.2)

[Instructions for use](software.md) · [L1 use card](l1.md) · [Error code](errors.md)

> What this page records is the scope of **offline self-test and source code verification**; it is not the actual board acceptance. There is no real board, and all "tested" columns are untested.

## Board/Hardware Revision/Firmware

| board type | hardware revision | model | geometry | orientation | protocol | software status |
|---|---|---|---|---|---|---|
| L1 | V1-mini | 1 | 12×12 | Fixed FWD | V1.0 + temperature minor 1 draft | Fixed board support; read-only/documentation-only hardware |
| SIM (draft) | virtual / large | 0xFF01 | 2×3, 24×40, 32×32, 100×100 interleaved | FWD/REV | V1.1 draft | Offline simulation and playback only |
| Others | — | — | — | — | — | Unregistered → Read-only, cannot be controlled |

## Function support

| Function | Status | Description |
|---|---|---|
| Single USB1 or single USB2 handshake and display version | Implemented (simulated), serial port path untested | INFO tag1/tag2; no version → unknown |
| Dual-port merging on the same board, multiple boards of the same type | Implemented (simulation) | Press model+UID to verify boot/size/map/version/temperature statement |
| P2 500 Hz continuous, single, first frame after ACK, STOP, PING heartbeat | Implemented (simulation 12×12) | 300 frames ≈ 0.6 s; 500 Hz (simulation) |
| UART capped 10 Hz host preflight | Implemented | Overlimit request isolated emulation firmware verification only ACK RATE_LIMIT |
| R16 codec, quality code 0xFFFD/FE/FF | Implemented, shared vector | 65001 valid code, 65000 midpoint comparison shared script |
| Bidirectional 2×3 / 24×40 / 32×32 / 100×100 mapping | Implemented (only simulation/playback) | The reverse scan data is logical coordinates, and the host does not transpose twice |
| Temperature: MCU junction temperature; not equipped; expired; 0 °C; negative temperature; multi-source | Implemented (analog) | TLV 0x20; 1 Hz; read-only GET_TEMP; no renewal || Pressure curve import CSV/XLSX / PCHIP / Linear / Uncalibrated | Implemented | Unit header is required; non-monotonic and repetitive are rejected |
| Recording/random playback/temperature synchronization/CSV export | Implemented | schema arrayreader.recording/1 |
| Themes: Follow the system + 14 built-ins (light/dark/high contrast) | Implemented | File → Preferences → Theme → Color Theme / bottom-left gear / Ctrl+K Ctrl+T; searchable preview, whole-window try-on, fixed reveal and tooltip contrast; not verified on real hardware |
| Command Panel/Shortcut Keys | Implemented | Ctrl+Shift+P, F1, Ctrl+B/J |
| Firmware signature directory / cache / download verification / version determination | Implemented (test source) | Official source is not configured; test trust isolation |
| Firmware Center Installation (emulation updater) | Emulation target only | L1 real writing off; no real burning |
| Offline Help / F1 / Search Results / Board Manual | Implemented | Packaged with Markdown; does not load remote resources |
| Serial port real driver / physical USB plugging | Untested | Currently no real board and serial port hardware |
| Windows 10 22H2 Cleaner | Not tested | Only self-tested on Windows 11 24H2 (10.0.26300) || Multi-DPI real screen, cross-screen unplugging of secondary screen | Not tested (only off-screen logical size) | See 08_Verification for off-screen check |
| Long-term stability, noise/accuracy, overload protection | Not tested | Requires real board bench; cannot be replaced by simulation |
| Automatic pressure compensation | Not implemented (explicitly disabled) | Temperature does not participate in compensation |
| Multi-component (MCU/FPGA kit) | Not modeled | To be expanded later; currently rejecting incomplete packages |

## Running environment self-test record

| item | value |
|---|---|
| Development/Self-Test Systems | Windows 11 Pro for Workstations, 10.0.26300 x64 |
| Python | 3.13.15 (CPython x64) |
| PySide6 | 6.12.0; Qt 6.12 |
| NumPy | 2.5.3 |
| pyserial | 3.5 |
| pyqtgraph | 0.14.0 (main heatmap provided but not used; self-drawing) |
| cryptography | 51.0.1 |
| openpyxl | 3.1.5 |
| PyInstaller | 6.22.3 |
| Self-check | ArrayReader.exe --self-check, exit code 0, report JSON (logs/selfcheck_packaged.json) |

No independent verification of Windows 10 22H2, driverless clean machine, true DPI, signing certificate and anti-virus software whitelist.