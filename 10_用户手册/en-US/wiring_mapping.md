# Wiring mapping and swipe recognition

Across different FPCs, adapters and mounting orientations, the R1/C1 you see should always be the agreed first point on the sensor. Default wiring requires **zero configuration** (logical identity, preserving legacy display). Reversed cables, arbitrary order or a small array on a large board can be handled with per-wire editing, whole-row paste, templates or a finger swipe. Swiping is an optional aid — **manual editing always works on its own** — and both share one editable wiring table.

Applies to modules 10 (port wiring mapping) and 10B (automatic wiring recognition by swiping), together with 12 and 13. Related: [Small array on a large board](small_array.md) · [Sensor profiles and power-on reuse](sensor_profiles.md) · [Tutorial](tutorial.md).

## 1 Principles and entries

- **Default logical identity**: with no applied mapping, board R1..Rn → sensor R1..Rn and C1..Cm → sensor C1..Cm. A mapping takes effect only after an explicit **Apply to this board**; hardware roles are never rewritten.
- A mapping only decides **board channel → sensor row/column**; fixed-role boards cannot turn row drivers into receivers or change scan timing/firmware.
- The editor can be opened and previewed while running, but applying takes effect only after ending the board's old session and handling recording per 07; by default it takes effect at the **next manual start**, never implicitly STOPs, never alters already displayed frames and never touches other boards.
- Entries: the wiring row next to frame rate in Capture settings (Default order ▾ / Configure…); board details, sensor library and Command Palette port-mapping entries; the swipe wizard is also reachable at the top of the wiring editor.
- Without a board you may review instructions, edit templates and manage presets; choose a valid board and assign the draft to it before applying. Switching the target board shows the target and draft source and **never auto-applies the draft to the new board**.

## 2 Editor overview

The editor shows a board connector and per-wire table on the left and a sensor-grid preview on the right; narrow windows switch to Wires / Preview tabs while the bottom actions stay visible.

**Top quick actions**: Default order, Reverse rows, Reverse columns, Swap two wires…, Paste rows…, Paste columns…, Undo, Redo, Restore defaults; common mounting orientations offer Rotate 90°, Mirror and Reset pose; also Electrical pins…, Detect by swiping…, Press check…, Import CSV…, Export CSV template…, Presets….

**Columns**: group (row/column/all), board channel, connector/electrical pin, P port (blank when the protocol does not declare it — never guessed from GPIO/pin/ADC rank), sensor target, custom wire name (max 64 characters), status (mapped/unused/undetermined/error/warning).

- Sort by channel, pin or port — sorting only changes display; jump with `R5 / C9 / FPC2-5 / P12`.
- Selecting a row highlights the whole row/column in the preview; clicking the grid reverse-looks-up the two wires; hover shows original and mapped coordinates.
- When a target is occupied, choosing it offers a swap with the original owner; whole-table undo/redo is supported.

## 3 Three numbering levels and pose

The implementation and UI distinguish: **board facts (connector and electrical pins) → protocol DATA logical coordinates → sensor logical coordinates → display pose**.

| Concept | Meaning |
|---|---|
| Connector / electrical pin | FPC1, FPC2 and pin numbers from a verified hardware revision's pin table |
| Board channel | Board logical R1..R12, C1..C12 (1-based); P ports are 0-based per protocol and left blank when undeclared |
| Sensor coordinates | Agreed sensor rows/columns from 1; used by default for business logic and export |
| Display pose | Screen rotation 90°/180°/270° and mirroring; visual only, never changes export numbering, clicks are inverse-transformed |

**Verified L1/V1-mini pin facts** (only for the matching hardware revision):

- Board R1..R12 correspond to FPC2 electrical pins `5 8 7 6 1 3 4 2 10 12 11 9`;
- Board C1..C12 correspond to FPC1 electrical pins `5 8 7 6 11 12 10 9 1 3 4 2`.

Default logical identity is unaffected. Only when the user explicitly picks “from electrical pin 1, increasing” do the tables apply: then board R1/C1 land on sensor R5/C5 and board R5/C9 on sensor R1/C1. Pin templates are available only with a verified hardware revision and pin table; otherwise they show “unavailable: requires pin facts and verified hardware revision” and board logical channels should be used.

**Whole-axis swap** is an explicit switch exchanging logical dimensions and row/column labels (including rectangular arrays) and must be verified against the actual wiring. **Rotation/mirroring changes the view only** and never affects sensor coordinates or electrical calibration. Never apply the same operation twice.

## 4 Per-wire editing, paste and import

### 4.1 Per-wire editing and swaps

- Choose directly in the Sensor target column; an occupied target offers swapping with its original owner and cancelling performs no swap.
- Undo/redo single mistakes; the draft mapping and the applied mapping are shown separately.

### 4.2 Whole-row paste

Users who know their cable order paste a whole row or column. The paste dialog asks for mode and base:

- **Input mode**: from electrical pin 1, entering the sensor line for each pin in order (only available with verified pin facts/revision) or by board logical channel order (R1, R2… / C1, C2…).
- **Input base**: explicitly 1-based (first line = 1) or 0-based (first line = 0); a wrong base is detected and located.
- Optional start electrical pin and pin direction (ascending/descending); commas, spaces, newlines and Excel tabs are accepted; a complete row count is required.
- Diff and error locations (duplicates, out of range, undetermined, occupied targets) appear first; **the whole table commits only when valid — never partially**. Locked entries are never partially overwritten by a paste or extra swipe.

### 4.3 CSV template and JSON presets

- **Export CSV template…** writes a commented header: schema, `coordinate_base=1`, board model, board/sample dimensions and axis swap; columns are `group,channel,connector,electrical_pin,p_port,sensor_index,wire_name`. A blank `sensor_index` means “confirmed unused”; unused rows are not indexed. Import validates schema, size, connectors, pins, P ports, base, duplicates and bounds and rejects the whole file on any error.
- **Import/export JSON presets** use the same format as preset management; bounded data only, with schema, input coordinate definition, size and board compatibility — direction is never guessed from the file name.

## 5 Preview and checks

### 5.1 Preview

- Preview modes: “Sensor coords (mapped)” and “Board raw (read-only diagnostics)”; the source is labelled asymmetric synthetic markers (not measured), a frozen frame or the current raw frame (read-only).
- Synthetic cells show original board row·col numbers; the top-left triangle marks the R1/C1 start and rows grow down, columns grow right. In board-diagnostic mode cells show mapped sensor row·col; grey cells are confirmed unused and excluded from statistics/indexing.
- Hover shows original → mapped coordinates; clicking the grid reverse-lookups the row and column wires for that displayed cell; an unused crossing says “no corresponding wire”.
- When the draft fails validation, the preview uses the last valid/applied mapping with a notice. Pose changes state “rotation/mirror is visual only and never changes export numbering”.

### 5.2 Press check (read-only aid)

“Press check…” only checks whether the candidate mapping agrees at the selected position: choose an expected press position (top-left R1C1, top-right, bottom-left, bottom-right or custom), capture an unpressed baseline, then press and check.

- Match, mismatch and inconclusive are reported; weak change, multi-point crosstalk, invalid codes or shape mismatch are reported as inconclusive.
- It **cannot infer arbitrary order from three or four corners** and never replaces per-wire review; it never starts/stops capture or writes the mapping and is not a substitute for physical checks.
- Without a read-only live source, the per-wire checklist still works (manual checkboxes; no device writes, no auto-apply).

## 6 Applying, presets and reuse

### 6.1 Applying

“Apply to this board” opens a confirmation showing the target board, draft source, change count and errors, a diff list and any blocked reasons (recording/replay/busy, unassigned target, validation failure, no difference from the applied mapping).

- While this board is capturing it states “takes effect at the next manual start (never stops the current session, never alters already shown frames)”.
- During recording/replay/busy, wiring cannot be applied or changed until recording is finished and handled per 07.
- Applying freezes a restorable mapping snapshot; raw DATA is never rewritten; heat map, selection, trend, point details, alarms, calibration, replay and CSV share one transform service.

### 6.2 Wiring presets

“Save as preset…” stores the mapping and its compatibility information (name such as “Glove A · adapter rev 2”, board model/size, connector, modified UTC, unused count). Preset management can load into the draft, copy, rename, delete, import/export JSON; after loading, confirm Apply to this board in the editor.

- Overwriting a same-named preset bumps its version after confirmation; deleting a preset never affects frozen recording/replay snapshots.
- Presets can pair with sensor samples as a recommendation; **wiring versions are stored separately from resistance/pressure curves**.
- Reconnecting the same board or choosing the same sensor can reuse with one click, but first-time board/cable changes need review; no stable UID means no automatic association. USB1/USB2 are communication ports; one physical board shares wiring.

## 7 Data consistency and historical replay

- A mapping snapshot is frozen at session start (mapping ID/version, board model and interface definitions, size, channel/pin sources, bidirectional ordering, axis swap, mounting pose, unused list).
- Heat map, trend, selection, point details, alarms, calibration, replay and CSV share the same transform; quality codes, invalid reasons and raw codes follow the same point.
- Recording stores raw DATA plus the snapshot and never rewrites raw frames; replay uses the recording-time mapping, old records lacking a user mapping use legacy identity, unknown board mappings are marked unrecognized. History still replays after a preset is deleted.
- Module 08 export defaults to sensor coordinates and also offers “raw board coordinates / diagnostic export”; metadata records the chosen coordinate system, full mapping table, version and direction. Rotating the screen never silently changes export numbering.

## 8 Swipe recognition (10B)

Click **Detect by swiping…** in the wiring row of Capture settings or at the top of the wiring editor to open a compact embedded wizard. It keeps the current board name, source, effective frame rate, Back and Cancel visible; each step gives one main prompt and an array guide with a start dot, direction arrow and moving highlight. First-time users need neither advanced settings nor knowledge of row/column names.

### 8.1 Six stages

1. **Setup**: confirm the target size (tick small array and enter sample rows/columns, e.g. 9×9), the active channel set (Known: enter connected rows/columns, with a prefix shortcut filling the first N board-logical lines; Unknown: generate candidates on both axes without silently choosing the strongest N), and the rate (may use the recommended rate). The **Start recognition capture** button creates a **dedicated temporary session**; an existing suitable continuous stream may be **Reused read-only** after the user chooses it — the wizard never preempts, re-rates or stops a user session; **Recapture baseline** is also available.
2. **Orient and baseline**: agree the top-left in the real usage orientation; reading starts from raw board DATA, temporarily bypassing the user mapping and view rotation while keeping the old preset for comparison/restoration. Release your hand and keep the array still: the baseline is estimated from unpressed data and needs **at least 1 second and at least 10 usable frames**. Constantly pressed points, jitter, bad lines or range anomalies are explained with locations and remedies.
3. **Horizontal swipe**: one finger from the left edge along the middle to the right edge, then lift. The normal axis infers **columns**; pressing a single point is not required. Effective coverage (e.g. “10 / 12 lines”), rhythm and lift hints appear; leaving contact ends the run, and the return path is never mistaken for the same swipe.
4. **Vertical swipe**: from the top edge along the middle to the bottom edge, then lift, inferring **rows**. The two runs are independent; if the two observed axis sets are swapped, an axis-swap candidate with dimensions is shown and **waits for user confirmation**. A diagonal alone changes both axes and cannot tell which is horizontal.
5. **Independent check**: show “Board order / Recognized order” side by side and allow replaying the swipe; highlight missed lines and uncertain adjacent groups. Use a new asymmetric L-shaped path (e.g. top-left along the top edge to top-right, then down the right edge to bottom-right) to check hot-spot direction, continuity, endpoints, cross-line jumps and row/column coverage. A failed check names the retry direction and gives no green done mark; three corners never validate arbitrary internal order.
6. **Result and confirmation**: show changed wire count, axes and channels still needing manual review; missing evidence blocks one-click apply and offers **Redo horizontal only / Redo vertical only / Reverse slow swipe (compare reversed) / Redo L-path check / Fix manually** (a dialog edits row/column order and explicitly confirms an axis swap). Only after a passing check does the user explicitly click **Apply to this board** or **Save as wiring preset**; Cancel/close keeps the old wiring.

With an experiment still running only the candidate is stored and it applies by the next-session rule. The wizard ends only its own identifiable temporary session through normal STOP and confirmation; it changes no other board and creates no formal record or draft. Changing board, disconnecting, changing rate or a sid change aborts the current inference.

### 8.2 Frame rate drives guidance speed

Guidance uses the **effective received complete-matrix rate**, together with frame indices, timestamps and gaps. The initial target is about 4 effective frames per crossed line: duration per axis = `max(2 s, 4 × lines on that axis / effective Hz)`, rounded up (an initial empirical target, not a physical law):

| Array | Received rate | Suggested duration per swipe |
|---|---:|---:|
| 12×12 | 100 Hz | 2 s |
| 12×12 | 10 Hz | 5 s |
| 32×32 | 10 Hz | 13 s |

Too fast prompts “slow down and follow the highlight” so users do not calculate it themselves; a faster available interface or supported rate is recommended first. Localised gaps are never passed by total frame count; the user is never forced to 500 Hz and frame interpolation never adds evidence.

### 8.3 Algorithm and data definitions

- Frames are processed incrementally with a bounded background queue and reduced time series; queue overflow is reported; directions, devices and sessions are strictly isolated and timer rollover handled. Raw frames are never written; the preview may keep a small downsampled copy temporarily.
- The unpressed window takes a per-point median and robust noise estimate; for pressure-reduced arrays the conductance increment `ΔG = 1/R(t) − 1/R0` is thresholded and capped. R16 must be decoded first and only valid positive resistance is inverted; invalid, reserved, saturated, zero and over-range codes are never treated as 0 Ω. For high-resistance over-range, a conservative lower bound from the explicit range boundary may be used with a quality mark; persistent invalid data or unknown bounds triggers a retry. No pressure curve is required.
- Touch strength is aggregated per row and column each frame, fixed sensitivity differences suppressed per line, and the main contact interval, peak-relative weighted time centre and width extracted. Horizontal and vertical runs are compared for coverage and temporal spread on both channel sets; the two conclusions should complement each other. Determine the axis first, then order by passage time.
- **Forward order must be inverted**: if the horizontal passage order is board C3, C1, C2, then board C1/C2/C3 map to sensor C2/C3/C1, i.e. 1-based `col_to_sensor=[2,3,1]`. A 3-cycle exposes the mistake of using sort indices as the mapping. The protocol already normalises REV, so do not transpose again.
- Per-line checks cover baseline amplitude, valid sample count, spacing, peak shape, continuity, endpoints, repeatability, coverage and drops, reporting confirmed / needs review / not detected with reasons; no invented percentages before real calibration. Drift, a wide finger pad, retreat, multiple contacts, crosstalk or hard shorts can make adjacent lines indistinguishable; a reverse slow swipe is suggested and conflicting runs keep the candidates — line numbers never break ties.
- Recognition works for **whole row/column order relative to the user's agreed orientation**; resistance matrices cannot recover FPC absolute pin numbers not defined in the profile. If both swipes go against the prompt, the result may be globally mirrored, so independent physical verification is mandatory. Whole-axis swap is representable in software, but single cross-group wiring, broken lines or multiple permanently synchronised channels cannot be recovered by reordering; the UI asks to review wiring, use another path or check manually and **never fabricates points**.

### 8.4 Swiping with a small array on a large board

- Known wiring set: select the connected channels first, then infer the actual 9×9 order. Unknown set: enter the target size first, generate candidates on both 12×12 axes and show detected / suspect-extra / insufficient evidence.
- **Never silently choose the strongest 9** or mark absent channels unused; extra/missing detections need more swipes or manual correction; a bad line vs open port that cannot be distinguished must be confirmed by the user. The unused list and axis swap require explicit confirmation buttons, otherwise apply is blocked.
- Swipe duration uses the lines actually crossed (horizontal = sensor columns, vertical = sensor rows; 9 for 9×9, not the board's 12) and the effective received rate.

### 8.5 Safety and no side effects

- The wizard never probes real serial ports and never auto-applies a mapping; recognition uses raw coordinates and a temporary baseline and never writes the long-term zero-load calibration.
- It touches no other board, creates no formal record or draft, writes no Recent entry and never overwrites a saved wiring preset; cancel, board switch or disconnect keeps the old wiring.
- Real and simulated boards use the same data definitions; all thresholds and rejection rules come from isolated simulation and reproducible random seeds.

## 9 Limits and untested items

- This round changes host software only — firmware, protocol and existing records are untouched. It cannot recover undefined absolute FPC pin numbers, fix a single cross-group wire or broken line, or change driver/receiver roles on fixed-role boards.
- Recognition accuracy, rejection rate and retry counts come only from a simplified contact model (12×12, 32×32, 9×9, non-self-inverse 3-cycles, FWD/REV, missing columns, multi-finger, retreat, crosstalk, etc.); **real contact physics, user motion and production accuracy are unverified**, and thresholds are not product parameters.
- Real-board resistance/pin differences, grounding/shielding and finger cot/probe choice still need field review; see `08_验证/待复验/工作台交互与传感器库01/10_接线映射/`, `10B_划线识别/` and integration `未测项.md`.

## Related

- [Small array on a large board (12×12 → 9×9)](small_array.md)
- [Sensor profiles and power-on reuse](sensor_profiles.md)
- [CSV export and long recordings](csv_export.md)
- [Tutorial · Check wiring topic](tutorial.md)

