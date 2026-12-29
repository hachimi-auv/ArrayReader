# Array reading software ArrayReader · Instructions for use

Applicable programs: ArrayReader 1.3.1 (field feedback 01 fixes · stable release, Windows x64)
Applicable hardware: L1/V1-mini 12×12 (physical capabilities are subject to the board manual and current firmware); offline simulation SIM board

Related reading: [L1 / V1-mini using card](l1.md) · [Firmware update and single-line prompt](wiring.md) · [Firmware version description](versions.md) · [Error code and troubleshooting](errors.md) · [Support matrix](matrix.md)

> The source mark on the interface is always valid: **actual measurement** = real serial port; **simulation·not actual measurement** = built-in virtual board;
> **Demo/History** = File or sample. Synthetic data is not labeled as measured.

## 1 Installation and first startup

1. Unzip the entire compressed package to a writable directory (a normal folder without administrator rights is recommended; the Chinese path has been tested).
2. Keep the _internal directory and package manual at the same level as ArrayReader.exe. Do not just copy the EXE.
3. Double-click ArrayReader.exe. No Python, Qt or Internet installation required; no administrator rights required.
4. The first startup is the "Start" page, which provides four entrances: **Offline experience/Connect device/Open record/Help**. There are also three offline demos above:
   V1 dialogue (12×12), bidirectional 2×3, bidirectional 24×40.

The program targets Windows 11 x64; Windows 10 22H2 x64 is a compatible target (see Measured Status in Support Matrix).
32-bit, ARM64, macOS, and Linux are not included in the first version commitment.

**Driver** USB1 (H743 native USB CDC) and USB2 (CH340X) may both appear as COM ports in the device manager.
When there is no CH340X driver, USB2 may not be visible in the serial port list; please install the driver according to the chip manufacturer's instructions. This program will not automatically install the driver.
Even if there is no driver or serial port, you can still use offline experience, demonstration, record playback and help.

**User directory** Settings, cache, and self-test reports do not write to the program directory:

- Settings: ArrayLab/ArrayReader/settings.ini under AppConfigLocation (separate by Windows users).
- Local data: ArrayLab/ArrayReader/ under AppLocalDataLocation, including firmware/ (signature directory cache, verified firmware package cache) and selfcheck_report.json.
- Recording: Directory selected by the user; defaults to ArrayReader_record/ in the user's home directory.

**Installer build (Windows setup; applies to later builds that include UI optimization 01)**

- Double-click `ArrayReader-<version>-win-x64-setup.exe` to start the native system wizard. It installs for the current user only into `%LOCALAPPDATA%\Programs\ArrayReader` and needs no administrator rights. Language selection keeps the system preselect and manual Simplified Chinese / English choice; it is asked once, and the wizard and the app use that language on first start. Change the app language later in the Command Palette (Ctrl+Shift+P).
- The Welcome page is always shown with copy valid for both fresh installs and upgrade/repair; the wizard no longer expands `{app}` before the folder is available to probe for an upgrade, fixing the "app constant was not initialized" internal error. Fresh-install vs upgrade/repair identity is frozen from the final chosen folder before files are copied, never re-derived from the new EXE afterwards. The Welcome and Select Location pages explain current-user scope and the setup/app language relationship.
- The install location can be edited or browsed. Long paths scroll inside the path field and wrap in the Ready summary; an invalid or unwritable path lets you go back and correct or browse another folder.
- Install Options uses native independent checkboxes (no longer relying on the task list to paint glyphs, so the left side of the check mark is not clipped). The desktop shortcut is always unchecked by default. “Also change the app language to English” (the Chinese wizard shows Simplified Chinese) appears only when the destination already contains an install and is unchecked by default; leaving it unchecked keeps the current app language. Returning to change the destination clears any previous check and refreshes the summary. A fresh app uses the setup language on first start; an upgrade keeps themes, workspace, recordings and network settings, and the installer never grants network permission.
- The Ready summary shows only the product/target version, mode (fresh or update/repair), final install location, shortcuts and app-language handling; it never shows an unknown current language or version. Installing uses native progress and cancel; the Finished page states fresh install or update/repair completion and offers the Launch ArrayReader checkbox, and the app is also reachable from the Start menu if not launched now.
- Shortcuts carry no `--lang`; `/SILENT` is never blocked by new interaction. A fresh install writes `install_language.txt`; an upgrade writes `language_override.txt` only with the explicit check; theme/workspace/records/network settings are not modified by the installer.
- Before replacing files, instances using the target install directory are identified for the same user (never by process name, never affecting portable copies or other paths): a new-protocol client writes `waiting` immediately on a valid close request (per-PID and shared mirror), and Setup continues a bounded wait of up to about 45 seconds, validating nonce, target directory, PID and request/ack timestamps; `exiting` still requires Restart Manager to confirm real exit, and `declined` aborts immediately with a visible reason. Only when no `waiting`/`exiting` arrives within the 8-second grace and the target `ArrayReader.exe` file version is readable and `<=1.3.0` is legacy confirmed: interactive mode reminds the user to stop and save captures/recordings, allows cancel, and only after consent requests a normal close through non-forced Restart Manager. Missing, unreadable or newer versions abort safely (UNCONFIRMED) instead of guessing legacy or requesting a legacy close; processes are never force-killed and installed files in use are never overwritten. Refusal, timeout or still-locked files offer retry/cancel; silent setup never closes legacy instances and fails if files are in use.
- Note: this round contains source fixes, isolated model/static tests and a candidate compile check, but has not performed a real install, upgrade or uninstall on a clean machine; native wizard pages, DPI, silent/cancel and legacy upgrade still require candidate-package field verification.

## 2 Window and shortcut keys

| Region | Content |
|---|---|
| Top Bar | Left: compact brand icon and real text menus (File/Edit/View/Device/Simulation/Go/Help); center: flexible/icon-capable command search; right: window-layout entries, source badge, current target (full or recognizable tail) and a short firmware entry. While real hardware is capturing, a target-labelled **Stop Current** and adjacent separate Stop All menu (stoppable targets and count listed first) appear. Offline/simulation no longer keeps Start, Record, Theme or Help buttons in this row; theme entry is File → Preferences → Theme → Color Theme |
| Left activity bar | Frequency-ordered: heat map, trend, records, health, calibration, Start, extensions, diagnostics, firmware, help; Settings stays at the bottom; short heights collect secondary entries under More Views |
| Device sidebar | Device tree (alias/model and status on the first line, firmware version in small print on the second), offline tour, add simulation, connect device, open recording, examples menu, acquisition settings |
| Central workspace | An operable editor tab strip on top; the current page (default resistance heat map) below it; the tab strip covers only the central area, not the output panel. A shared timeline sits below the data page and above the output panel/collapsed output bar, in the same upper splitter as the data page (the data page stretches while the timeline keeps its content height; no height is used on a static welcome page) |
| Output below | Output panel: all/warnings-and-errors filter, copy, export, clear, collapse; when collapsed it keeps an output bar, unread count and Show Output Panel (Ctrl+J) |
| Bottom bar | Left: permanent software-update entry, current board, source, state (including data age/anomalies), recording; right: protocol minor, mode and request/ACK, valid frames/s, drawing Hz, missing frames, temperature entry (secondary details fold away on narrow screens). The theme is no longer permanently shown here |

| Shortcut keys | Function |
|---|---|
| Ctrl+Shift+P | Command Panel: View, Devices, Simulation, Demo, Firmware, Help, Diagnostic Commands |
| Ctrl+K then Ctrl+T | Color theme: ↑↓/hover/search update the panel preview only; Try on window temporarily applies the full window; Enter applies, Esc cancels and restores |
| Ctrl+, | Preferences (Language, Color Theme, Software Update Settings; contains the Color Theme entry) |
| Alt+letter / arrow keys | Menu mnemonics and keyboard navigation; Left/Right switch menus, Up/Down select, Enter runs, Esc closes |
| Ctrl+B / Ctrl+J | Show and hide device sidebar / output panel |
| Ctrl+Tab / Ctrl+Shift+Tab | One cycle lives while Ctrl is held and ends on Ctrl release or focus loss: a complete shortcut toggles between the recent two pages, holding Ctrl and pressing Tab repeatedly traverses more pages; reverse is supported |
| Ctrl+PageUp / Ctrl+PageDown | Cycle tabs in visual order (including pinned views) |
| Ctrl+W | Close the active ordinary tab; pinned views stay open; editable text fields keep Ctrl+W for text editing |
| Ctrl+Shift+T | Reopen the most recently closed view and activate it |
| F1 | Help for the current page; right-click on the sidebar to open the current board usage card |
| Arrow keys | Heat map cell selection (click the heat map first to focus it); with the tab strip focused, switch adjacent tabs (Home/End jump to first/last) |
| Shift+F10 or Menu key | Open the tab context menu when the tab strip is focused |
| Esc | Closes the topmost dialog/menu; never stops acquisition implicitly |

**Workspace tabs**　The first activation of a view from the activity bar, Command Palette, welcome page, inspector or Help opens a tab; activating the same view again only focuses it. Tabs store stable view IDs; switching tabs never changes the selected board, restarts acquisition or resends commands. Drag a tab to reorder it (a drop line is shown); middle-click closes an ordinary tab; right-click acts on the clicked tab with Close Target View, Close Other Views (pinned stay open), Close Views to the Right (pinned stay open), Pin/Unpin and Reopen Closed View. Pinned views stay in the left cluster and bulk close skips them; Unpin is in the pinned tab menu. The active and hovered tabs expose a close glyph with its slot always reserved. When tabs overflow, the strip stays on one row, scrolls horizontally with the wheel or arrow buttons, keeps the active tab in view, and the right-end “…” menu lists every open view plus views not yet open. Closing the active tab returns to the most recently used remaining view; closing the last tab shows a recoverable empty workspace while the top-bar target and Stop remain available. Capture, recording, playback, upgrade tasks and unsaved input survive tab closing.

The rounded workbench exposes about 4 px window-background gaps between the rail, sidebar and central card. Expanded, the rail and device tree form one rounded region with a shared straight edge; collapsed, the rail is a standalone rounded strip and the central card shifts left. Rail buttons have an actual 44×43 hit area, 44 px center pitch, 23 px icons, a 32×32 rounded hover background and an accent icon plus thin vertical bar when selected; frequent entries sit at the top while Settings stays at the bottom. When the sidebar is collapsed, a Devices button at the left of the tab bar restores it with the mouse (Ctrl+B also remains). Tabs use rounded contours: about 7 px top corners and 5 px outward flare arcs at the lower sides merging into the content; normal themes have no full-width accent top line while high contrast keeps explicit borders. A fresh-install welcome page shows two real groups: Start actions (tour, open recording, connect, add simulated device, offline examples) and actual recent records.

Stop All is separate from Stop Current: opening its menu snapshots the stable device keys plus capture-session/start identities, lists stoppable targets and count first, and re-validates the complete set before acting. If a new board appears, a same-count board swap, reconnect, new session, lost target or state change occurs, the action is cancelled with the before/after lists and a re-confirm notice; newly appeared targets never receive STOP. Stopping/unconfirmed entries are report-only and never counted as stoppable targets. When the snapshot matches, each target stops through the existing engine with requested/failed/unconfirmed results, without touching idle boards, independent recordings, replay or user settings.

The window scales according to the actual available workspace: below 1050 pixels wide or 600 pixels high the sidebar and inspector collapse, and the output panel folds at short heights (the output bar and Ctrl+B / Ctrl+J still restore them). Open the inspector with Details in the heat-map summary row; it scrolls vertically inside its panel. At compact widths the source badge and search button use shorter labels, and the top version entry shows only the version while tooltips and the status bar keep the full meaning. The top “Stop · Board Name” stays visible while capturing. After a secondary screen is disconnected, the window keeps an operable position on an existing screen. “View · Restore Default Layout” in the Command Palette resets the sidebar, output, inspector, splitters and pin state without closing open views; you can also explicitly restore the tab layout saved from the previous session (UI state only; it never sends commands automatically).

**Color theme** The default is "Follow the system". There are 14 built-in themes: light — HRS Lavender, Paper, Celadon, Dune, Glacier, Rosewood; dark — Graphite, Deep Ocean, Indigo, Pine, Ember, Polar; high contrast — High Contrast Black and White ("Follow the system" is separate and not counted among the 14).
The primary entry is **File → Preferences → Theme → Color Theme**; the bottom-left settings gear opens the same menu family (Preferences, Color Theme, Language, Check for Software Updates), and the Command Palette and Ctrl+K then Ctrl+T open the same picker; Ctrl+, opens Preferences (and from there Color Theme). There is no permanent theme button in the top-right or status bar. The picker supports search, grouping, thumbnails and a workbench preview; hover, arrow keys and search update only the panel preview, and only Try on window temporarily applies the full window; Esc, focus loss, closing or opening Software Updates restores the original choice (including Follow the system).
Confirming applies once and uses a fixed ~340 ms reveal (new colours revealed left-to-right, no translation/zoom/bounce); there is no motion-style selector or replay item. Entering/leaving high contrast, system reduced motion, first launch or restored configuration switches instantly. During capture, recording or playback only static regions such as the top bar, sidebar and tab strip transition; the heat map, trends, alerts, stop area and shared timeline remain live.
Tooltips are painted by one app-wide opaque bubble with a clear border and foreground instead of inheriting transparent-label rules; normal themes target at least 4.5:1 contrast and high contrast at least 7:1. Tab, button, tree and elided-text hover tips use the same bubble and close on focus loss, theme change or destruction.
Switching only changes the interface color, not the resistance colour scale, point selection, session, count or device status; the measurement colour scale is fixed inside the heat map control. The theme is saved in the theme key of settings.ini and retained after restarting.

## 3. Connection, identification and multi-board

### 3.1 Offline experience / Add simulation

"Offline experience" will add two types of virtual devices (without opening any serial port): L1 / V1-mini dual port (firmware 1.2.0) and SIM 24×40 bidirectional (draft simulation board).
"Add Analog ▾" can also add items one by one: L1 USB1 only, USB2 only, dual port, second block (1.3.0), old firmware (no version/no temperature),
SIM 2×3, 24×40, 32×32 interleaved, 100×100.

The simulator talks about the real wire protocol: bytes are framed by the same Stream, CRC check, INFO TLV parsing and START/ACK/DATA/TEMP state machine.
The interface source logo shows "Simulated·Not Measured". The simulation board cannot be converted to "actual measurement".

### 3.2 Connecting to real devices

Click "Connect Device..." → A serial port list will pop up → Select a port (or enter manually, such as COM7) → Select the baud rate (default 115200) → "Connect the selected serial port".
The program only opens the port you selected, and will not automatically detect all COMs, nor will it change BOOT/NRST/RTS/DTR.

- Only USB1 or only USB2 can handshake independently and display the current running firmware version; there is no requirement to start acquisition first.
- USB1 and USB2 on the same board are merged into one device node according to model + UID after receiving valid INFO, and two ports are listed;
  The boot, size, fmt, map_id, version and temperature statements are inconsistent with the monogram conflict and are read-only.
- Multiple boards of the same model are distinguished by UID. The COM number can be changed; the device identity is based on the UID, not the COM or port order.
- Port is open but does not have any valid INFO: Device tree shows "Waiting for device answer / Not yet received valid INFO · No historical versions shown",
  This is not a recognized device, a START will not be issued to it, and it will not be patched.
- After disconnection, the last frame is retained and the data stream is marked as interrupted; after replugging or restarting, it will automatically re-handshake and clear the old session and old temperature.- When collecting or idle, the small characters under the board name display the current firmware version and update conclusion; click the small characters/firmware center to enter the corresponding board firmware center.

### 3.3 Device status words

Awaiting acquisition (handshake, not START) → Starting → Started, waiting for the first frame → Acquisition → Stop pending confirmation → Awaiting acquisition.
Exceptions: Stop unacknowledged (STOP no ACK), data flow interrupted (>2 s no valid frame), disconnected, read-only (conflict or unregistered board type).
**Only when a successful ACK is received will it enter "waiting for the first frame"; only when DATA is successfully received will it enter the acquisition process. **
Stopping only belongs to the board_key and connection generation at the time of clicking, and does not affect other boards.

## 4. Collection settings and start/stop

Sidebar "Acquisition Settings": Mode (P2/B/F), Rate (1/10/100/500/1000 Hz), Single Read, Direction (Analog Bidirectional Frontend Only).
Mode options are enabled in real time according to the INFO capabilities of the current device and current control interface: not declared in mode_table (or bidirectional limits for the current direction),
Or state that the mode with an upper limit of 0 is disabled (gray and unselectable); switch devices, disconnect an interface, or recalculate after reconnecting without hard-coding P2/F.
1. Select the target board in the device tree; it is recommended to check the remaining available speed prompts first (the upper limit of USB1 is 520.833 Hz, and the upper limit of USB2 is 10 Hz for L1 model).
   These are INFO's "currently declared upper limits for this port", not actual measured values; the actual achievable rates are subject to firmware and hardware timing constraints.
2. Click "Start · Board Name" on the top bar. The host first performs a capability pre-check; if it exceeds the limit, it will be directly rejected and explained that "the port currently declares the upper limit" (no slowdown will be performed secretly).The bottom bar displays separately request (selected rate)/ACK confirmation (session confirmation rate)/effective frame reception (actual effective DATA)/interface drawing (redraw frequency);
   When collecting, the bottom bar mode follows the current selection of the "Mode" drop-down box (P2 is no longer fixed).
3. After receiving a successful ACK, it will display "Started, waiting for the first frame"; after the first frame arrives, it will display "Collecting". Then send PING every 500 ms,
   If there is no matching PING on the board end for 2 seconds continuously, it will stop by itself. Host simultaneous watchdog: 2 s no valid frame to "data flow interrupted".
4. Click "Stop·Board Name" to send STOP (high priority, not occupied by temperature query); after receiving ACK, the last frame will be retained as historical data (displaying data age), and the status will return to "To be collected".
5. After "Single Read" is checked, a single START is sent; successful ACK → one frame of DATA → automatically ends (one session). A single session will not be retried a second time.6. Direction: L1 fixed row-to-column receive (FWD), only FWD for real or fixed boards. Bidirectional is only displayed for the simulation board (model 0xFF01 draft),
   To switch the direction, you must first STOP and then START_DIR, retain the selected point but clear the filter window; the host will not be transposed twice. Currently, the real serial port never sends START_DIR.

**Rate pre-check** (host side) and firmware side RATE_LIMIT double check. UART 500 Hz over-limit testing is only verified on isolation simulation firmware (ACK RATE_LIMIT),
An ultra vires request shall not be given in kind. This program will not issue an out-of-limit START on the real serial port.

## 5 Heat map and point selection

- The heat map draws a square grid according to the real rows×cols, the nearest neighbor is displayed, and no dead pixels are interpolated. The default color scale is **logarithmic Ω**, which can be switched to linear Ω;
  "Lock Range" prevents autoranging from changing with new data. The color of the color scale comes from the fixed color measurement table and does not change with the theme.
- Ctrl+wheel zooms the matrix around the selected cell; double-click the heat map to fit it again. Selection, matrix zoom, logarithmic/linear colour scale and range lock are kept separately for each device. Switching tabs never switches boards.
- Valid codes 0–65000 are displayed in Ω/kΩ/MΩ. 65001–65532 reserved, 0xFFFD saturated, 0xFFFE over-range, 0xFFFF invalid: displayed in the mass count,
  The corresponding grid is marked with gray/cross, does not participate in the average/peak value, and is not regarded as 0.
- Click the grid to fix the selection point (there is a frame when the mouse is hovering); move with the arrow keys; the right inspector displays R/C, original code, quality, Ω, time period and port role.
  L1 fixedly displays "L1 fixed row transmitter and column receiver · R16"; the bidirectional board displays drive Pn → receive Pm according to the port table of INFO (reverse scan is REV),
  The logical coordinates have been restored by the board end and not transposed by the host.- The summary row compactly shows valid points, peak values, received frames/s and missing frames (elided when narrow, with the full text in the tooltip); the inspector below shows minimum/maximum/average and quality code counts. In short windows the inspector starts collapsed and Details in the summary row expands it with vertical scrolling.
- 12×12 labels are denser; 32×32 / 100×100 automatically sparse row list labels (zoom in to show more).
- At short heights (minimum 520×360) the bad-pixel count occupies its own area at the bottom right, while the matrix size/direction/source note can be read in Details and stays in the Details button and matrix tooltips; the colour scale, units and range stay visible and expanding logs never overlaps the heatmap with the controls row.
- When there is no data, the prompt "No matrix data yet" is displayed. Demo/playback/simulation sources are marked in more than two places at the same time.

## 6. Select trend

The selected point trend shows the board end time and resistance of the latest buffer window (about 600 frames) (invalid codes are left blank as breakpoints). The curve uses plate end t_us relative time.
The temperature trend at the bottom uses sample time (seconds) independently and cannot be mixed with matrix time. The demo sample only has a single frame, so no fake time trend is drawn.

## 7 Pressure calibration

1. Open the "Calibration" page and click "Import CSV/XLSX Curve...". The file must provide both resistance and pressure columns and units (such as resistance_ohm, pressure_kpa).
2. Verification: resistance > 0; pressure is monotonic with conductance G=1/R; repeated resistance corresponding to different pressures will be rejected; the same file containing "load/unload" directions will also be rejected, please split according to the direction and import.
3. The interpolation is optional: monotonic PCHIP (conductance G=1/R → P) or piecewise linear. "Uncalibrated" is displayed outside the coverage range and will not be extrapolated. Pressure is a derived quantity;
   The original R16 code and quality code are always retained, and today’s curve will not be used to replace the recording information during playback (recording list with curve version).
   **Bind by board**: The curve is only bound to the currently selected board_key (device + UID); switching to another unbound board only displays Ω.The recording list saves a complete snapshot of the curve (points, units, conversion methods, directions, versions). Playback first restores the snapshot during recording; new curves on the online board do not change historical playback.
4. When there is no curve, only Ω is displayed, and the inspector displays "Pressure: Unbound Curve". Pressure is not automatically compensated by MCU junction temperature.
5. You can "Export current curve..." to CSV; "Unbind" to restore only Ω.

The current version does not have any built-in sensor curves; calibration must be imported and verified by the user against sensors, installation conditions and units.

## 8 Recording, temperature and synchronized playback

- When the collection is in an active session, click "Record" to start writing the original record; then click "End Record" or it will end automatically when the collection is stopped/disconnected.
  Default directory: User home directory ArrayReader_record/rec_<date_time>_<UID last 4>_s<session number>_<nanosecond suffix>_<random suffix>/.
  A directory is created exclusively for each recording; the specified directory that already exists and is not empty will be rejected and old records will not be overwritten.
- Recording directory structure (schema arrayreader.recording/1): manifest.json (full INFO, version, hardware, direction, session, timebase, count),
  frames.bin (complete original DATA frame, including frame header and CRC), index.jsonl (offset, seq, t_us, host reception time), temps.jsonl (independent temperature event stream).
- Failure to write to the disk will stop recording and give an error in the log; the prefix that has been written can still be read. Switching boards/picks/topics will not destroy collections or records.- Writing to the disk is performed in the independent writing thread queue, and the slow disk will not block the collection, heartbeat or interface; when the queue is full, the board will automatically stop recording (lossless) and give a count.
- List counts only count the current recording window (frames = data_frames = index_rows), separate from the cumulative count of the entire board;
  Each frame length and CRC are rechecked when reading, and corrupted or truncated records will not be exported as valid samples. Records that exit abnormally retain the recoverable flag of status=recording.
- "Record and Playback" page: open the recording directory (or double-click the latest record). The **shared timeline** below the data page and above the output panel/collapsed output bar stays across the heat map, trends, records and other pages, in the same upper splitter as the data page (the data page stretches while the timeline keeps its content height; it takes no height on a static welcome page). Record replay offers source/name, first/previous/play-pause/next/last, a ticked time ruler and draggable playhead, current/total frames, current/total time, 0.25–8× speed and Exit. Dragging synchronises the heat map, trend cursor and selected-point detail time; irregular timestamps, single frames and missing frames are supported, and playback stops at the end.
- A live simulated board defaults to an infinite stream; its timeline shows received frames, elapsed time, actual rate and a rolling history window. When no review cache is implemented, dragging is disabled with an explanation and no total duration or percentage is fabricated; finite/single runs show real progress. Pausing the view is separate from stopping generation. Stopping simulation, stopping real capture, exiting replay and ending recording stay independent.
- Offline demos follow demo.sessions, direction and timed frames: with a single frame only static display and direction switching are offered, and different directions are never pretended to be one continuous waveform. Exiting a demo/replay restores the previous board view and position; background hardware capture and recording are unaffected. Software-update downloads use network byte progress and never overwrite playback/simulation progress.
  Temperature is searched from the temp event stream according to the recording timeline (not the online device temperature; expired/invalid values stay blank, and the latest segment is taken across boot restarts); slider values map linearly to full duration (the midpoint of a 10 s recording is 5.000 s).- Export: **Selected point CSV** (frame, seq, t_us, host time, R/C, original code, Ω, quality, column-by-column), **Current frame matrix CSV** (all codes + Ω + quality),
  **Temperature CSV** (per source status/value/sample_us/age). UTF-8 BOM is convenient for Excel.
- The playback is a read-only history: no commands will be sent to any port, and collection will not be automatically continued. The firmware version in playback is the "firmware at the time of recording".
  Demonstration/playback is an independent read-only context: start/record/configuration controls are disabled; if there is still collection in the background, the main button is displayed
  "Stop · <board name> (background acquisition)" can still stop the target, and other "start" actions will not issue START. In narrow windows where the full wording does not fit, the button uses "Stop #tail (BG)" instead; the full background-acquisition meaning stays in the bilingual tooltip and accessible name, and clicking stops only the current board without leaving demo/playback.
- Long records are not read into memory at once; they are randomly positioned by index. Exporting and writing to disk are done by the recorder outside the interface thread; slow disks will not block heartbeat/control.- Three shared samples can be played directly in "Open Demo": dialogue.bin (12×12 V1 dialogue, 144 points per session, including quality code),
  sim_2x3_both.bin, sim_24x40_both.bin (two directions, two single sessions; R1C1=4.000 kΩ, R24C37=9.736 kΩ, the last three cells are saturated/overrange/invalid).
  The demonstration only parses the shared synthesis sample and does not write the demonstration commands to any serial port; the interface will also be marked "Demonstration · Offline Synthesis".

## 9 Equipment health and temperature

- The short entry in the bottom status bar displays the current board temperature; click it to open "Device Health". Temperature query is initiated by the host on one port per board per second via GET_TEMP:
  The current owner is used during acquisition, and USB1 is given priority when idle (only USB2 is acceptable).
- L1 only **MCU junction temperature** (Class 1, Source 1, ~1 Hz). The interface will also list "**Sensor Temperature Not Equipped**".
  The junction temperature cannot be called the temperature of the sensor body, FPC, environment or AFE; the junction temperature does not automatically perform pressure compensation, nor does it serve as a safety interlock.
- Status: Valid / Initializing / Not connected / Sampling failure / Calibration exception / Out of range / Expired / Waiting for readings / Not supported by old firmware (no GET_TEMP is sent when declared without 0x20).
  Valid 0.0 °C will be truly displayed; when status != 0, the value will not be displayed and will not be regarded as 0.
- Sample age = (TEMP header time − sample_us) mod 2^32, plus the local elapsed time after receipt; if it exceeds max(3×period, 3 s), it is marked as "expired".Cache receiving repeated sampling time will not refresh the sampling time. The old temperature is cleared after losing connection or restarting, and the TEMP of the old boot is rejected.
- Below is the temperature trend (sampling time axis) of each plate and each source. Threshold prompt (optional): threshold/duration/hysteresis are only local text prompts.
  Closed by default and only records; no automatic shutdown.
- 42.3 °C in the template/sample is a simulation value, and the interface is marked with "simulation".
- When the current reading is invalid/expired, the current value is separated from the last valid value: the health page grays out "MCU Junction Temperature has expired · Last 42.3 °C · 0.1 seconds ago",
  The bottom column also gives a "last" summary; if it has never been valid, it only displays "Expired (no historical valid value)" and never creates a number. Lost connection shows "offline",Change the board/restart to clear the old last value. Age = board end age when the sample arrives + host monotonic time after arrival; reading the same expired sample repeatedly will not make it younger.
  "Resurrection" of the same sample_us after it has expired will not be valid (new sample_us wrapped across 32 bits will still be accepted normally with delta32).
  The actual status=6 in the record remains unchanged (value_centi=null), and the trend breaks at this point; playback follows the recording timeline.
- During playback, the device health page and bottom column temperature read-only history temp event stream; the current temperature of the online board is no longer displayed.

## 10 Firmware Center (version, directory, download)

Enter from the firmware small print under the device name, right-click the device and "Open Firmware Center of this Board" or the activity bar. Entering the firmware center is an active operation by the user;
Access, reconnection, update discovery, network disconnection, and check failure will only update the line of small characters under the device name, without pop-up windows, page jumps, focus grabs, or selection board changes.

- **Network Settings (this section is the Firmware Center; the separate host software-update entry and consent are in section 11)**: Off by default. HTTPS requests will only be sent if "Allow Internet access to check for updates" is checked and the publishing source URL is saved.
  When the Internet is turned off, only the local verified cache can be read or snapshots can be imported offline without making any external requests.
- After the connection board obtains valid INFO, if the network is allowed and the source has been configured, the background will automatically check the directory asynchronously (same source merge, no duplication within 12 hours, 20 s backoff);
  Does not block the palette/input/acquisition/version display, and does not pop up windows. Click the version small print at the bottom of the device tree (or the version entry in the top bar of a narrow screen) to enter the firmware center of this board.
- **Release source**: You can fill in the HTTPS URL or local file path of the signature directory in the input box; when the official source has not been configured, "Update source not configured" will be displayed.
  "Unchecked" cannot be regarded as the latest version. You can "Import offline directory..." when offline (must be a trusted signed snapshot).- Signed: Ed25519. The official truststore is isolated from the test truststore; test signatures (environment=test) can never be used as official sources.
  Directory verification also checks the generation (rejection of downgrade, different content in the same generation), validity period, source, schema, field conflicts and withdrawal.
- Version table listed by version: Current / Recommended / Old version / Pre-release (beta) / Withdrawn / Incompatibility reason / Download only.
  Selecting, downloading, importing, and viewing historical versions will not trigger writing; installation can only proceed if a clear compatibility determination is passed and the user confirms.
- For L1/V1-mini, hardware_writes=false in board.json: only **viewing and downloading** are allowed. Even though USB1 high speed and USB2 communication are normal,
  It does not mean that it has safe burning capabilities; the firmware center displays "new version available, download only" and does not provide actual writing.- Download: Fetch the package only after you click "Download and Verify"; verify size, SHA-256, signature list, target identity and duplicate entries, then put in cache.
  Will be re-verified before use again. Caching packages is not performed automatically.
- Status small print (second line under device name) example:
  Firmware v1.2.0 · Checking / Can be updated to v1.3.0 / New version available, download only / Already recommended version / Higher than recommended version / No matching version /
  This version has been withdrawn / the catalog has expired / has not been checked / the update source is not configured / the update information is abnormal / the firmware version is unknown · cannot be determined /
  Firmware version conflict · Please check.
- The version source is tag 1 (application SemVer) and tag 2 (hardware revision) of this INFO. Missing/duplicate/illegal → Show unknown or conflicting, do not guess the historical version.
  Use SemVer 2.0.0 for comparison (1.10.0 > 1.9.9; 1.3.0 > 1.3.0-rc.1; build metadata does not participate in the comparison); pre-release is not recommended for the stable channel.- Wiring prompts are displayed when the function is turned on: single USB1, single USB2, dual port, no device, conflict, etc. have corresponding texts (see [Update and Wiring Change](wiring.md)).

## 11 Software Updates (the host application itself)

Software updates refer to the ArrayReader application itself, not board firmware. They have their own version, channel, signing public key, update source, cache and skipped-version state, and never replace the Firmware Center.

**Where to find it**:
- The far left of the bottom bar always shows a clickable compact software-update status, even with no devices, offline first run, no source or no newer version: for example "No update source", "Network off", "No software public key", "Update not checked", "Up to date", "Update X · View" and "Update check failed". These are the real source/consent/trust/catalog/result states; failures or missing sources are never shown as up to date.
- You can also use File → Preferences → Software Update Settings, search "Software Updates…" in the Command Palette (Ctrl+Shift+P), or click the Software Updates… button in the theme picker. Every entry opens the same Software Updates dialog.
- "Allow network update checks" is off by default. Software-update consent is independent from the Extensions "allow network component checks" consent and from Firmware Center network settings; toggling one never enables another. Changes in this dialog save immediately; checking "Allow network update checks" only grants consent. Without consent, opening the dialog, ticking the box, switching channels or reading state makes zero requests and no network access. Without consent, no request is sent. With consent and a usable source/trust, **every normal cold start performs one asynchronous check** (the old cross-launch 24-hour throttle is no longer used; in-process concurrency is still coalesced), and Check now remains available. A startup check only updates the bottom-bar status and entry: a new version never opens a dialog, interrupts work or downloads automatically. CLI `--version`, self-check, tests and the install handoff process never start an update check.

**What the dialog does**:
- Shows the current version, Stable/Beta, network consent, update source, last successful check and cache state (cached result / no cache / expired).
- The update source must be a trusted signed catalog: a local file or HTTPS; plain HTTP is rejected. Official sources are per channel: Stable now holds the formal GitHub Raw URL and is marked live (`launched=true`); only an official source marked live becomes active. With network consent the client requests that URL without requiring a manual URL entry. If the formal catalog or attachments are not yet published, unreadable or fail verification, the check fails honestly and never shows "up to date". The official Beta source is not open yet, so an unopened channel makes no request and never falls back to Stable. An empty custom source and no available official source are reported as different reasons.
- "Restore official source" selects the official configuration for the current channel only; it does not change network consent or clear skipped versions. Existing custom source text is retained but ignored in official mode. Editing the source manually enters custom mode.
- Actions include Check now, Restore skipped version, Skip this version (current channel), Download and verify, Cancel download, Retry download, Install now and Open containing folder. Skipping applies only to that version and channel; higher versions still notify. Stable does not recommend Beta/prerelease builds. Download always requires a click and never runs automatically in the background.
- **Real download progress**: HTTPS is read chunk by chunk and written into a unique `.part` temporary file while receiving; the dialog shows Connecting → Downloading → Verifying → Verified, ready to install, a progress bar, received/total bytes, percentage and optional speed (refreshed about every 200 ms, never fabricated), and the incomplete disk file grows with received bytes. Failures can be retried; cancellation cleans up `.part`. A cache hit shows Cached, re-verifying and only becomes verified after re-checking. Changing source/channel/consent or closing the window invalidates old work, so a stale task cannot overwrite current state.
- **Install prompt after download**: only for a Windows installed build, after the cached file is re-verified against the current trusted catalog (channel, product, architecture, platform, version, size, SHA-256), the main thread shows one "Update is ready" dialog. Body: "ArrayReader will update from {current} to {target}. Before installing, it will save the workspace and exit ArrayReader." Buttons: Exit and install, Later, Open folder; Esc or close means Later. After Later, Install now resumes from the update window without downloading again; reopening the dialog re-verifies the cache rather than downloading, and no prompt appears on every startup. If the file was changed, source/channel/target changed, the catalog expired or verification fails, Install now is disabled with a reason. A portable ZIP only offers extraction/upgrade and folder guidance and never switches to an installer build.
- **Exit and install**: after confirmation, the asset is re-verified again. If capturing/recording, the confirmation lists the boards and recordings and explains that they will be stopped and saved first. Before the dialog/exit, the board set, connection generations, boot identities, sessions, recording identities and recording directories are frozen; they are rechecked after confirmation, before every STOP, during stop/wait/save and before commit. A new board, reconnect, new session, recorder replacement or stop/save change aborts with a reason, and no new target is stopped without fresh confirmation. On confirm, new operations are locked, frozen targets are stopped, and the app waits for stop confirmation and real recorder flush. Busy firmware download/preparation/verification/write/installation or actual tasks, unconfirmed stop, recording-save failure, workspace/settings `QSettings.sync()` failure, target change or user cancel abort while keeping the app running with a reason; failures write no `exiting` and start no installer. Success persists exactly once; when idle it likewise saves theme, workspace, device selection and settings and exits. A launcher independent of the install directory verifies the original PID really exited (not by process name, fixed delay or force-kill), re-checks the installer SHA, then starts the verified installer interactively (no silent arguments) exactly once; launcher failures log, show a visible error and keep a manual-run recovery path.
- **Upgrading by running the installer directly**: before replacing files, the installer identifies running instances for the same user and target install directory. New versions use the close request/ack protocol to stop and flush safely, prompt during capture/recording and abort immediately if declined; Setup waits up to about 45 seconds and, once `waiting`/`exiting` is seen, never falls back to the legacy path merely because the app has not exited yet; timeout/decline can be retried or cancelled. Only instances whose file version is `<=1.3.0` and that send no protocol ack within the 8-second grace are treated as confirmed legacy: interactive mode reminds the user to save and allows cancel, then requests a normal close through non-forced Restart Manager after consent; unknown/newer versions or timeouts abort safely, with no force-kill or in-use overwrite. Multiple instances in one directory are isolated by per-PID acks; wrong-PID, stale or wrong-directory acks are rejected and late acks ignored. Old clients (1.2.2, 1.3.0) cannot be retrofitted: first migration still needs a manual installer run after saving captures/recordings. **Rework 02**: once the installer withdraws the request, starts a new round or changes the target PIDs, the old Exit and install confirmation becomes invalid; the app dismisses the old dialog automatically, releases locks, keeps the window and any running capture/recording, and shows the reason — it writes no stale ack for the old or new round, stops no remaining target, restarts no stopped target and never uses the legacy close path; only a valid new request that still targets this instance is handled afterwards. Installer end/abort/retry cleanup removes only files of its own round; a cross-process residual window remains between pre-request stale cleanup or the final check and the following action.
- For an available update the dialog shows current/target version, channel, platform, install form, size, filename, SHA-256, bilingual release notes and installed-component warnings. A failed check keeps the last-success time and cache information and is never reported as up to date.

**Production trust and source status (1.3.1)**: Software updates use a separate public-key resource (`01_通用上位机/源码/resources/software/trust/software_production_trust.json` in source; `resources/software/trust/` after packaging), now containing one maintainer-exported software production public key (key ID `arrayreader-software-prod-2026`). The client never fetches a first trusted key online and never trusts a test key. Official configuration in `resources/software/sources.json`: Stable is marked live (`launched=true`) and Beta is not open. Formal online updates are still usable only after the maintainer signs the catalog and publishes attachments readably; only after formal preflight and anonymous readback verification is the channel considered live. The currently signed Stable catalog lists 1.3.0 (sequence 2); 1.3.1 is locally packaged and awaits offline signing of the Stable catalog (sequence 3) and asset-first publication before the catalog is switched. Actual deployment state follows the release record; 1.3.1 online prompts/downloads and the 1.3.0→1.3.1 end-to-end flow require signing/publishing verification.
- Software updates, firmware and components use separate public keys and trust scopes; test keys are for isolated tests only and can never be used for the official source.
- The installer marker/uninstall registry location distinguishes installed and portable builds: an installed copy selects the `setup.exe` asset, a portable ZIP selects the `.zip` asset, and source runs remain `source`.

**Maintainer tooling**: The offline key, pending-manifest, signing, independent verification, renewal and key-rotation tool is in repository folder `12_软件更新分发` and is not part of the installer. See its Chinese/English README and key-management documents. Never put private keys or passphrases into the project, cloud sync, installer, logs or chat.

## 12 Diagnosis and Privacy

The Diagnostics page lists port tx/rx frames, bytes, CRC errors, pending, queue and status counts (GET_STATUS can be read manually).
"Copy desensitization diagnostic information" only includes version, model, last 4 digits of UID and count: it does not include full UID, local path, key or experimental data.
Logs are not automatically uploaded. Export logs and CSV to the location of your choice.
Please preview the content before exporting the diagnostic package; do not manually send the complete UID or screenshot of the record file page to public channels.

## 13 Frequently Asked Questions (Phenomena → Cause → Next Step)

| Phenomenon | Cause / Next Step |
|---|---|
| There is no window when double-clicking | Check whether the decompression is complete (missing _internal); view the log/self-check report under AppLocalDataLocation, or run ArrayReader.exe --self-check when there is a console |
| The serial port is not seen in the device tree | Refresh in "Connect Devices..."; confirm the CH340X driver; the charging cable may not have a data cable; unfamiliar ports will not be automatically detected |
| Display "Waiting for device response" | The port is open but there is no valid INFO: Confirm that the application has been started, the baud rate is correct, and the serial port is not occupied by other programs; do not blindly flash |
| Begins to be rejected: "The request for 500 Hz exceeds the upper limit of 10 Hz" | The USB2 serial port can only be used ≤10 Hz; stop first, and then switch to USB1 or 10 Hz |
| Stop without confirmation | STOP without ACK: waiting for watchdog timeout; do not restart or change ports repeatedly; look at the diagnostic page count || Data flow interrupted | No valid frame for 2 s (offline/firmware stalled). Keep the last frame as history and will not automatically continue to collect; manually select start after re-handshaking |
| Temperature display "not equipped" | L1 does not have a sensor body temperature measurement source, only the MCU junction temperature |
| Temperature "expired" | The latest sample age exceeds max(3×period, 3 s); check whether the sampling is blocked or the board has lost connection |
| "The firmware version is unknown · Unable to determine" | The old firmware INFO does not have tag1/tag2; historical records cannot be used to replace the current version |
| "Firmware version conflict · Please check" | The versions reported by the two ports on the same board are inconsistent: read-only, should not be started or updated |
| "Update source not configured / not checked / catalog out of date" | Update information is unknown; does not mean the latest. Configure official sources or import offline signature snapshots |
| "Update information exception" | Signature/source/freshness failed; refused to trust the directory || "A new version is available, download only" | L1 is not open for writing: it can be downloaded and viewed, but cannot be installed |
| Failed to import curve | Check column names and units; ensure resistance >0, pressure vs. conductance monotonic, no repeated conflicting values, and single direction |
| There is no trend/no data in playback | The demonstration only has a single frame; make sure the correct recording directory is opened before playback |

For more error codes, see [Error Codes and Troubleshooting](errors.md).

## 14 An end-to-end effective measurement (recommended process)

1. Confirm the current board identity, firmware version, and MCU junction temperature in device health; read "Sensor Temperature Not Equipped".
2. Import the curve corresponding to the sensor on the calibration page (or just use Ω first). Confirm the unit, direction, and coverage area.
3. Select the board, mode and speed; first "single read", check R/C, original code, quality, timestamp and direction, and confirm that it is consistent with the known position/resistance value.
4. Select open low-speed continuous (high-speed is available only for USB1); click "Start" and confirm "Collecting"; click "Record" and press/release once.
5. Observe the valid frames/s and missing frames; click "Stop" when completed, see "To be collected" and save the record. Disconnection is not necessary.
6. Re-open the directory just now in "Record and Playback", drag the timeline to position, press/release, and export the selected point CSV and temperature CSV.7. Use the original code to check: whether the valid code is within the expected range, whether the quality code classification is correct, and whether missing frames are recorded. If valid point=0 or no response is observed,
   First check the direction, wiring, power supply and curve. Don’t treat dead pixels as 0.
8. When the side bar of narrow screen (such as 911×512 logical size) is retracted, the top bar still displays the current firmware version entry; the stop key, error entry and data age remain visible.

## 15 Known limitations (this candidate)

- There is no real board to connect; actual measurement acquisition, USB/serial port stability, temperature absolute accuracy, etc. have not been accepted. See [Support Matrix](matrix.md).
- Real firmware writing is closed for all L1s; only simulated updater walkthrough on isolated simulated targets.
- Multiple components (MCU/FPGA kit) not yet modeled; 100×100 only verified offline with simulation.
- The two-way front end and START_DIR are drafts and are only simulated; they will not be used in real objects before the formal agreement is frozen.
- The temperature threshold prompt is a local text prompt, not a safety interlock.

## 16 Language / 语言

- The welcome page has Interface language / 语言 buttons: 简体中文 and English (the active one is checked ✓).
  Press Ctrl+Shift+P and search for Language or 语言 to use Settings · Language / 语言 or switch directly.
- A switch applies immediately: the window is not rebuilt, acquisition continues, and no START/STOP/PING or firmware
  check is re-sent. Devices, sessions, sid, selected point, recordings, replay position, theme, unsaved input and
  firmware target are kept. Old log lines stay as written; new lines use the new language.
- The preference is saved as ui/language in settings.ini. The temporary command line `--lang zh-CN` or
  `--lang en-US` affects only this run and invalid values never change the preference. A fresh install writes its
  install-language intent; upgrade/repair keeps the chosen application language unless the user explicitly checks
  "Also change the application interface language…".
- A ZIP/source first start offers the language selector on the welcome page and needs no network. A missing
  message falls back to English and records its message ID; a missing English help page temporarily shows the
  original page.
