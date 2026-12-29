# CSV export and long recordings

CSV export is **independent of saving a recording**: it only reads a chosen source and writes the result to a different folder you select. It never publishes a draft, never adds the CSV to Recent, and never changes the playback position, selection, timeline, current board or history list. The existing single-point time series, current-frame matrix, temperature-event and calibration-curve CSV entries remain available.

Applies to module 08 (the export wizard and streaming export service). Related: [Frame rate](frame_rate.md) · [Software guide](software.md) · [Sensor profiles and power-on reuse](sensor_profiles.md).

## 1 Where to open it

- **File → Export current data → Export CSV…** (new first item; opens this wizard).
- The Records page and the shared timeline's More menu; search “Export CSV” in the Command Palette.
- The “…” menus on the heat map and trend pages open the same wizard and pre-fill the **current frame** or **selected points** from the current context.
- The legacy quick entries (single-point CSV, current-frame matrix CSV, temperature CSV, Export current curve…) remain with their original fields and behaviour; new full-range exports use Export CSV….

## 2 The wizard (four groups)

From top to bottom: **Source → Content, range & extraction → Fields & layout → Destination, size estimate & preview**. Files are written only after you click Export; the wizard takes no permanent space on the workbench.

### 2.1 Source

The top always shows the record name, real/simulated, board, array size, direction, session, valid frames, actual start/end, and the **recording-time** calibration name/version/method (never the current sensor library).

- Available sources: formal record, finalized draft (ready; an interrupted draft requires ticking “I understand this draft/record is interrupted or incomplete; export only verified index frames”), and the current-frame snapshot.
- A draft that is recording/organizing/saving cannot be exported as a full range; end recording first or switch to the current-frame matrix.
- The current frame is **deep-copied and frozen** when the wizard opens, so later live data never changes the snapshot. Without a complete received frame the option is disabled with an explanation.
- When an active board and a replay coexist, the explicitly selected source wins and boards never mix. Multiple boards export independently; there is no cross-board merged timeline. Without recording history, the recent bounded cache is never passed off as the whole experiment.

### 2.2 Content, range & extraction

**Content**: full-array time series (recommended, listed first), selected single/multiple points, row/column range, current-frame matrix, temperature event stream. Calibration curves are still exported from the Calibration page.

**Range** (defaults to the whole segment and all valid frames; the UI shows actual coverage, first/last original frame and hit frames):

| Mode | Meaning |
|---|---|
| All (every valid frame) | Every CRC-verified frame |
| Time range [start, end) | `HH:MM:SS.ffffff`, hours may exceed 24; end excluded by default; tick Include end frame / to end (or leave end empty) to include the last frame |
| Frame indices | 0-based original frame indices, both ends inclusive; playhead can pre-fill |
| Last N seconds | 10 s / 1 min / 5 min / custom seconds, based on actual receive time and including the last frame |
| Custom duration | Start time + length |
| Row/column range | 1-based, both ends inclusive; engineering logical coordinates; REV is not transposed |

Times always use the **monotonic receive time relative to the original first frame**, never “duration × configured rate”; non-uniform timestamps, identical timestamps and gaps are never zero-filled, inserted or carried forward.

**Extraction** (default: none): every Nth frame, or the first existing sample every Δt seconds; clearly labelled “Sampled, not averaged”. Intervals created by extraction are not dropped frames. Live sampling rate, display refresh rate and export extraction rate are shown separately.

### 2.3 Fields & layout

- By default every frame exports Ω values. Optionally add raw R16 `_code`, quality enum `_quality`, pressure kPa and unwrapped device time `device_us_unwrapped`; the five frame identity fields are always kept.
- **Wide** (default): one row per frame, one column per logical point in row-major order; with only Ω, columns look like `R01C01_ohm`.
- **Long**: one row per frame per point with `frame_index,seq,device_us_raw,host_rel_s,host_utc,row1,col1,resistance_ohm` (plus any extra selected measure columns). Data rows = output frames × exported points; wide format is recommended for full-array high-rate data.
- **Current-frame matrix** can use the row×column labelled grid (`matrix`) or keep the legacy per-point detail format.
- **Temperature event stream** is exported independently, never repeated per pixel: `host_utc,host_rel_s,frame_us,boot,source_id,kind,status,value_c,value_centi_c,sample_us,age_us`. Disabled with an explanation when the source has no temperature events.
- **Coordinate space**: sensor coordinates by default when a mapping snapshot exists (e.g. 12×12 board → 9×9 sensor = 81 points); raw board coordinates / diagnostic export must be chosen explicitly and keeps raw readings of unused channels (149 columns for 12×12). Nothing is silently trimmed. Unused ≠ bad point.
- **Metadata**: optionally write a metadata JSON / manifest; multi-volume or multi-table output always carries `manifest.json`.

Value rules (stable ASCII meanings, independent of UI language or theme):

- Valid R16 codes (0–65000) decode to Ω through the engineering LUT, at most 3 decimals with trailing zeros removed; **0 Ω is valid** and written as `0`.
- Invalid, reserved, saturated or over-range codes leave Ω/pressure blank and write quality `invalid` / `reserved` / `saturated` / `over_range` / `ok`.
- Pressure kPa always uses the **recording-time curve snapshot** and its interpolation method; out-of-range, no calibration or invalid data stays blank. Historical data is never recomputed with the current library.
- The 32-bit device microsecond counter wraps about every 71 min 35 s; `device_us_raw` is preserved unchanged and an unwrapped column can be added. Never sort by the raw counter.

### 2.4 Destination, estimate, preview and export

- Suggested name: `record_board_12x12_direction[_SIM][_boarddiag]_20261229_153012_content.csv`; the timestamp is the record start time in local time (the time zone is documented in metadata). You may rename it; on conflict a non-conflicting `_2` suggestion is offered and existing CSV/metadata/folders are **never overwritten**.
- Destination priority: the folder chosen in this wizard → Preferences “Default CSV export folder” or the ticked “Remember this folder after a successful export” → suggested Documents folder. Only success is remembered; clear or change it in Preferences → Data and records. CSV destinations are separate from record save locations and the draft workspace.
- The export target must lie outside the source record/draft folder. Unwritable folders, missing folders, disconnected removable drives and over-long paths give actionable messages; nothing silently falls back to another disk.
- After option changes a background sample estimates size: estimated range, data/header/metadata bytes, chunks/tables, data rows, free space, required space with a 10% margin and temp peak. Insufficient space suggests another folder, a shorter range, fewer points or extraction (**chunking never reduces total size**).
- The first-rows preview may omit columns for display only; the export itself is never truncated.

After clicking Export, the bottom of the workspace shows processed frames/total, data rows, written/estimated size, current chunk, speed, ETA and Cancel. Export runs in the background, so you can switch pages, use other boards or stop capture. Cancelling removes only this task's temp files and commits no partial files. Completion shows units, data rows, files, elapsed time, final path and Open containing folder.

## 3 Destination, chunking and long recordings

### 3.1 Chunking

- **Auto (recommended)**: **256 MiB or 1,000,000 data rows per chunk**, whichever comes first; headers count toward bytes and add rows.
- **Custom**: bytes (MiB/chunk), frames or seconds — whichever comes first; 0 means unlimited. Long tables split on whole-frame boundaries; a single frame larger than the configured chunk is reported and kept whole.
- **Single file**: no splitting; may exceed Excel limits (confirmation required) and is simpler for Python/MATLAB.
- Multi-volume output goes to a dedicated same-named folder (`part_0001.csv…` + `manifest.json`). Each chunk has its own BOM and header, with no lost or duplicated frames, and can be restored by frame key. `manifest.json` records the schema, record ID, simulation marker, geometry, direction, capture/export settings, calibration ID/version, quality definitions, chunk files, frame ranges, column groups and actual row counts.
- Files are staged in a task-owned temporary folder and committed atomically after verification. Cancel, write failure, disk full or a removed drive only cleans this task's temp files and never leaves a “successful” partial result.

### 3.2 Excel limits

- Excel worksheets hold at most **1,048,576 rows including the header and 16,384 columns**. The wizard warns when a wide table exceeds rows/columns or a long table exceeds rows; exporting anyway requires ticking “I understand this exceeds Excel worksheet limits and still want to export with these settings (for Python/MATLAB)”.
- When there are more than 16,384 columns, “Split over-wide tables by point/column” is on by default and every table keeps the same frame keys. Disabling the split requires explicit confirmation of a single wide table.
- Auto chunking targets 1,000,000 data rows per chunk, inside Excel's row limit; choose a custom smaller chunk if needed.

### 3.3 Size and time reference

These numbers are order-of-magnitude guidance only (5 common fields + one Ω column per point, sample serialization, decimal MB/GB, headers and manifests ignored; actual estimates are dynamic):

| Scenario | Frame rate | Bytes/frame approx. | 1 min | 10 min | 1 hour |
|---|---:|---:|---:|---:|---:|
| 12×12 example | 500 Hz | 829 | 24.9 MB | 249 MB | 1.49 GB |
| 32×32 current simulation tier | 10 Hz | 5,493 | 3.30 MB | 33.0 MB | 198 MB |
| 32×32 capacity-planning assumption | 500 Hz | 5,494 | 165 MB | 1.65 GB | 9.89 GB |

- 12×12 at 500 Hz for 10 minutes (no gaps assumed) is 300,000 frames: wide = 300,000 data rows and 149 columns; long = 43,200,000 data rows. The wizard states this difference before export.
- 32×32 at 500 Hz is only a storage stress assumption, not a capability claim for the simulator or real hardware.
- Recording settings can also show a space budget for 1 minute / 10 minutes / 1 hour or a planned duration (raw frames, index and temperature overhead). It is **budget only** — it never schedules a stop or stops capture — and differs from CSV export size.

## 4 Boundaries and verification notes

- Export streams frames with bounded batches and verifies CRC once; it never loads the whole index or a frame×point float array/large string into memory and never walks data on the GUI thread.
- If the source changes, a draft is disposed, source files disappear or the target volume drops out, export aborts safely and cleans its temp files; it never publishes a draft or appends Recent.
- During exit and software-update handoff, an active export is asked to wait or cancel; export never blocks the required stop of capture.
- Real GB-scale disk writes, unplugging USB drives, disk-full and read-only ACLs have not been fully verified on a physical machine; 500 Hz×1 h and similar runs use streaming synthesis/counting writers to verify rows, chunk boundaries, estimates and memory, while controllable real writes record elapsed time and throughput. See evidence folder `08_CSV导出/` and integration `未测项.md`.

## Related

- [Frame rate](frame_rate.md) (request/ack/received and data-volume basis)
- [Software guide](software.md) (section 8: drafts, saving and playback)
- [Small array on a large board](small_array.md) (default 9×9 export vs board diagnostic export)
- [Sensor profiles and power-on reuse](sensor_profiles.md) (recording-time curve/wiring/path snapshots)
