# Boards and the two simulators

ArrayReader simulation starts by **choosing a board, connecting its simulator, setting parameters and explicitly clicking Start simulation**. Browsing board introductions never creates a device, opens a serial port, changes the current target, accesses the network or sends START.

## Open Boards

- Welcome primary entry “Simulate a board…”;
- Device sidebar “Add simulator…”;
- Simulation menu “Choose a board…”;
- Command palette search “Choose a board”;
- Empty workspace “Simulate a board…”.

All of these open or reuse the closable **Boards** tab. Legacy 2×3, 24×40, 100×100, a second L1 and old firmware presets remain under “Advanced simulation / test presets”; they must be chosen explicitly and are never added in bulk. Prerecorded files open from “Open Offline Example…” and add no device or live capture controls.

## L1 V1-mini · 12×12

L1 V1-mini reads a passive array with 12 rows and 12 columns. Each frame contains 144 sensing points. Rows drive the array and columns receive the signal. Practice capturing and recording data, then select a calibration curve from the sensor library to view resistance and calculated pressure at the same point.

- Array: 12×12 · 144 points · 12 rows + 12 columns
- Scan: FWD · row drive, column sense (fixed; reverse is unavailable)
- Readout design: integration with dual ADC sampling
- Simulated connection: USB1 native USB (recommended) / USB2 serial / both ports (one board, one UID)
- Measurement: R16 resistance; pressure is calculated by the host
- Temperature: simulated MCU temperature only when declared; never sensor temperature

**Try it** Select USB1, connect the simulator, then choose P2 at 10 Hz and click “Start simulation”. Inspect a point in Trends, then record and replay a session.

**Limits** Only forward scanning is supported. USB2 is for lower rates. Connecting both ports does not double the point count or acquisition rate. Simulated rates do not establish hardware performance; the L1 simulator advertises about 520.833 Hz on USB1 and 10 Hz on USB2, and the controls intersect those limits with the live INFO capability.

## 32×32 Bidirectional Array

This bidirectional readout board is in planning. Its offline simulator provides 32 rows and 32 columns. Explore 1,024 sensing points using the same logical coordinates in both scan directions. Check port mapping, heatmaps, trends and recorded sessions.

- Array: 32×32 · 1,024 points · 64 simulated array terminals
- Scan: FWD row drive / column sense; REV column drive / row sense
- Mapping: interleaved row/column mapping in this simulation; even terminals are rows and odd terminals are columns; R01/C01 are 1-based
- Simulation profile: SIM-32 · integration and comparator timing; current simulation limit 10 Hz
- Connection: virtual interface only
- Scope: no released wiring guide or firmware download; hardware architecture, interfaces, range, accuracy and refresh rate await a real board

**Try it** Connect the simulator and start in FWD. Select R03/C08, stop, then restart in REV. Compare scan direction and logical coordinates.

**Limits** The simulation exercises the data workflow. Generated resistance values do not model validated front-end errors, trace resistance or thermal drift. Do not present simulated results as measured accuracy or hardware ratings.

## Connect and start

1. Clicking a board in Boards only shows its introduction. A device is created only by “Connect simulator”. The button shows “Identifying…” during the handshake and rejects repeated submission; cancel and failure clean temporary resources and offer retry.
2. Selecting an already-connected model defaults to “Locate connected simulator”; “Create another simulator instance…” explicitly creates a new instance UID. Both ports of a dual-port device share one UID.
3. After a successful handshake the actual instance UID is selected; when space allows the device sidebar expands and Heat opens. Before any frame, only an empty matrix at the correct size and “Waiting to start simulation” are shown—no invented readings, progress or frame rate.
4. Choose mode, direction, single/continuous and rate in the sidebar (first use defaults to P2, FWD, continuous, 10 Hz, within INFO limits). Only an explicit “Start simulation” sends START. Real boards keep “Start acquisition”; a simulation command never starts a real board.
5. During capture the line above the heatmap shows simulated source, board, interface, mode, direction and requested/ACK/received rates. Timeline pause only freezes the display; stopping simulation ends capture. After stop the connection, parameters and last frame remain, labelled “Stopped · last frame”, and capture can start again.
6. If playback is open or another board is actively capturing, a new connection explicitly offers “Switch to new board” or “Keep current view”; it never silently leaves playback or interrupts background capture.
7. Disconnecting the simulator is a separate action. Unfinished capture/recording follows existing confirmation and persistence rules; an unconfirmed stop is never shown as disconnected.

## Help and data sources

Presentation data comes from the bundled `board.json`, `virtual.json`, `L1-12.json`, `SIM-32.json` profiles and related readout schemes. Actual connection, control and display follow the INFO handshake. SIM-32 is a planned simulation description only and is never registered as released hardware.
