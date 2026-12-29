# Sensor profiles and power-on reuse

After the same hardware powers up again you do not need to re-arrange ports, swipe again or redo pressure calibration. One readout board can rotate several sensors and one sensor can be used on different readout boards. Day to day you pick one **saved combination** in Capture settings and the system loads the verified wiring, curve version and resistance parameters together.

Manual configuration always remains a complete path on its own; swipe recognition only produces a candidate that must be verified. This feature changes host software and profile data only — **no hardware change** is required. Applies to module 12 (together with 04, 10 and 10B).

Related: [Software guide](software.md) · [Wiring mapping and swipe recognition](wiring_mapping.md) · [Frame rate](frame_rate.md) · [CSV export and long recordings](csv_export.md) · [Small array on a large board](small_array.md).

## 1 The sensor selector (Capture settings)

The existing sensor selector in the sidebar's Capture settings is reused; no extra permanent button row is added. Collapsed, it shows **Sensor  Sample A · Cable 1 ▾  Details**; expanded, it shows the curve version, wiring, compensation status and last verified time. Advanced values (Zero-load R₀ / line resistances / path basis) are collapsed by default.

- Search filters by name, short code, model, tags and adapter; physical sensors can be labelled with short codes such as `S01`, which you can also type directly. Duplicate names show a batch or short ID.
- Without a board you can still browse and manage the library, but Apply is disabled with a reason.
- State clearly shows: applied sample, resistance-only (board coordinates), pending confirmation, auto-resumed, unbound, disconnected, etc.

## 2 Profile structure

The same sensor library is reused; no second same-named library is created. Data ownership (users do not need to think of four managers):

| Owner | Stored data | Effect of change |
|---|---|---|
| Sensor sample | Stable ID, short code, name, size, model/batch/tags/adapter/notes, chosen curve version (may be empty), zero-load reference R₀, optional line resistances | Same-model sensors may share a model curve or keep separate revisions |
| Wiring & installation | Sensor-to-board relation, connector and adapter, mounting orientation, verification source, external series parameters and version | One sensor may keep several wirings; a new cable never overwrites old versions |
| Board | Model, UID, environment, channel definitions, direction and firmware-provided board calibration declaration (if any) | Board calibration is never copied to another board; unknown stays unknown |
| Usage combination | Sample ID, exact curve version or empty, wiring version, path params/switches, compatibility conditions, last used and fixed option | Loads the whole combination atomically; several historical choices are kept; one “last used” never overwrites the rest |

## 3 First use: create a sample

Choose “New sample…” in the sensor row. Only **name and size** are required; the size is pre-filled from the selected board and can be edited (e.g. a 9×9 sample on a 12×12 board).

- Optional short code (auto-assigned `S01`, `S02`… when empty), model, batch, tags, adapter and notes.
- **Resistance-only is allowed**: tick “Resistance only (skip pressure curve)”. A curve and zero-load R₀ can both be skipped; no fabricated zero lead resistance or fake curve is created.
- Four wiring routes: **Use default wiring / Choose an existing preset / Configure manually / Detect by swiping**. When the sample size differs from the board, default logical wiring does not apply; choose a preset, manual or swipe.
- A swipe result is a candidate that must be verified and explicitly confirmed; it cannot take effect unverified.
- If wiring was already done in 10 or 10B, “Store as current sample / New sample” stores the board's active wiring as a new combination of the current sample or creates a new sample, without re-entering it.
- Finish with one confirmation, “Save and apply to this board”. If it was saved to the library but could not be applied, a clear message says so. Cancel changes no old binding.

## 4 Reboot, replug or restart: power-on reuse

Once a trusted board identity and the latest INFO are available, the sidebar shows a **non-blocking inline** prompt: “Last used S01 · Cable 1 · Curve v2  [Use] [Change] [Resistance only]”.

- Use takes one click with no multi-layer confirmation; it only restores configuration and **starts no capture and no calibration**. 
- Before confirmation the old configuration never feeds new frames; hardware info remains visible and you may explicitly choose “Resistance only (board coordinates)”.
- One confirmation holds for this effective connection across stop/start, menu switches and adding/removing a communication port on the same board; periodic refresh never prompts again.
- A short stop then start on the same board needs no second confirmation.

### 4.1 Optional fixed installation

Only enabled when the user explicitly ticks **“This board is fixed to this sensor; auto-restore on reconnect”**. It is off by default and states that “software cannot detect swapping a passive array”.

- It restores only when the **same reliable board UID**, source, compatible board model, size, channel definitions, mapping version, direction/compensation applicability and complete profile version all validate.
- Fixed installation only restores configuration and **never triggers START, writes the board, auto-zeros or records**.
- The status bar continuously shows the sample short code and “Auto · Change” so it is easy to check during capture and recording.
- Changing or unbinding the sensor revokes the old fixed association; fixed authorization is never silently transferred to another sensor.
- Conflicts, missing versions, archived/stale profiles or unknown identity fall back to manual selection. Without a reliable stable UID fixed installation is unavailable; legacy curve-only bindings are not migrated to fixed install.

## 5 Changing the sensor on the same board

Use “Change…” in the sidebar. Changing stops capture on this board first; if it is recording, that recording is finalized per 07 into a pending draft (**no formal record is published**) and other boards are unaffected. Then follow hardware instructions and power off — never hot-plug.

1. Confirm the swap / unbind old (“Swapped / unbind old”). The old binding leaves, clearing the active mapping, curve, derived pressure, internal-resistance corrections and temporary baseline; **the library is not deleted**, and this board's fixed-install authorization is revoked.
2. Select the new sample (e.g. S02) and “Apply to this board”, or choose “Resistance only (board coordinates)”. The list highlights differences from last time; existing compatible presets can be applied directly.
3. **A curve-less S02 shows resistance only** and never reuses S01's pressure values or compensation; selecting S01 again restores everything.
4. Cancelling before declaring a swap keeps the old state while still unbound; once a swap is declared or the board disconnected, cancelling never reactivates old values.
5. “Unbind this board” clears the active curve, mapping and derived pressure and revokes fixed-install authorization; the profile stays in the library.

## 6 Same sensor, new cable or board

- Select the original sample and load its existing compatible combination. A new adapter only needs matching wiring and path parameters; a preset with a known identical definition may be copied and verified.
- Measured curves containing old wiring or board-specific error **cannot be reused without a warning**; the system flags review. If the new path cannot be verified, measure resistance only first.
- Without a trusted identity profiles can still be saved permanently, but reconnection requires manual selection and never auto-matches.
- A short stop/start on the same board needs no second confirmation. If a same-model passive array is swapped without rebooting the board, software cannot guarantee detection from the board UID or a similar idle resistance alone; keep an eye on the sample short code while running and recording.

## 7 R₀, line resistances, path and compensation: what actually participates

“Internal resistance” is not an unexplained global subtraction. Each field is independent and supports unknown, source, date, units and applicability; all are collapsed under advanced parameters.

| Field | Recorded data | Used in conversion in this version? |
|---|---|---|
| Zero-load reference R₀ | Range or per-point baseline, environment, load conditions, source and date | **Relative change and health checks only**; never subtracted from raw frames as series parasitics; never acquired automatically — the user must confirm no pressure; supports temporary zeroing, undo and saving versions; never auto-zeroes at power-on; not required every time |
| Array internal line resistances | Per-line end-to-end Ω in sensor coordinates, method and terminals | **Recorded, not compensated**; 20 Ω on a whole line is not a per-crosspoint series resistance; shared-segment drop varies with load under multi-point pressure, so never subtract 20/40 Ω per point by default; not derived automatically from one swipe |
| External cable/adapter/contact/board offset | Belongs to the actual path/interface and direction; board-channel or sensor coordinates; unknown, measured 0 Ω and enabled compensation are strictly distinct | Not compensated by default; only an independently measured, condition-validated equivalent-series model matching the curve definition could be enabled; **this version enables no unvalidated model** and records parameters only |
| Curve resistance basis | Legacy unspecified (default) / measured combo reading including path / model-processed resistance / element-body resistance | Path-included curves use matching board readings and never deduct the path again; a changed path needs review; history keeps its original basis and marks unspecified; pressure conversion uses the recording-time basis |

**What actually enters pressure conversion**: raw board R16 codes (decoded to Ω by the engineering LUT) and the recording-time frozen curve snapshot/interpolation (PCHIP or linear). R₀, line resistances and path parameters are only stored and shown in this version; they are not automatically subtracted from raw readings and never produce a “compensation enabled” state. If compensated quantities are produced in future, they are shown/exported in separate columns with model name/version, all parameters, coordinate system and validity; a non-positive or invalid result is marked invalid, never clamped to zero and never converted to pressure.

Data fidelity: raw R16 codes, raw resistance, quality and direction are always preserved; gesture recognition uses raw coordinates and a temporary baseline and never writes the long-term zero-load calibration.

## 8 Snapshots, replay, CSV and library changes

- Recording/export/replay freeze a complete snapshot of the moment: sample ID/short code/name/size, curve points/version/method, wiring and mapping version, R₀/line/path parameters, compensation model/version/state/basis, source, direction and coordinate system.
- Later library changes, loss or deletion, board switches or current presets never change replay, pressure values or CSV exports.
- The old library maps original samples by stable device ID and keeps historical revisions and the last selection; missing wiring data keeps legacy logical coordinates marked as default; missing resistance data is unknown; existing users are never migrated to fixed install.
- Portable import/export stores complete data rather than external paths and **excludes board UIDs, auto-resume authorization and personal paths**; imports re-check compatibility and conflicts never overwrite.
- Changing sample/curve/compensation during recording is blocked with a reason; the whole switch runs only after stopping this board's capture and handling recording per 07; other boards are untouched. Confirming reuse alone creates no recording or draft.

## 9 Boundaries and untested items

- Real-board sensor swaps, real power cycles, real UID stability and physical line/path resistance measurement have not been hardware-verified; current evidence comes from isolated simulation, offscreen Qt and temporary libraries.
- Auto-resume restores configuration only and never starts capture or zeroes; software cannot detect swapping a passive array — a hardware limitation.
- See `08_验证/待复验/工作台交互与传感器库01/12_传感器档案与换片/`, `04_传感器库/` and integration `未测项.md`.
