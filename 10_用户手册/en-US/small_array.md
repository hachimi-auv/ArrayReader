# Small array on a large board (12×12 → 9×9)

A 12×12 readout board can drive a 9×9 passive array with 9 row lines and 9 column lines. **The board remains hardware 12×12**: firmware, protocol, raw frames and per-frame payload are unchanged. The host only builds a 9×9 logical view above raw frames from the real size and confirmed wiring, and offers a read-only 12×12 board diagnostic when needed.

Applies to module 13 (together with 10, 10B, 12 and 06–09, 11). Related: [Wiring mapping and swipe recognition](wiring_mapping.md) · [Sensor profiles and power-on reuse](sensor_profiles.md) · [CSV export and long recordings](csv_export.md).

## 1 Three different situations — do not mix them up

| Situation | Meaning | Handling |
|---|---|---|
| Small array on a large board | A 12×12 fixed-direction board drives a 9×9 passive array; the extra 3 row outputs and 3 column inputs stay **independently open** on the sensor/adapter side | Mark as “confirmed unused” in wiring/sample; 81 logical points |
| Viewing a sub-area | A full 12×12 sensor is still connected and you only want to look at 9×9 | A display/export selection; hidden lines are still in the network and **must not be marked physically unused** |
| Bad point or broken line | A point or line failed | Keep the original coordinate and quality; **never shrink the array automatically** |

With a small array on a large board, the 3 unused rows and 3 unused columns must stay independently open — never shorted, merged, grounded or powered. The board still scans all 12×12; **unused does not mean high-impedance off**. Use a suitable adapter when connectors do not match; follow the hardware manual and never rewire while powered. A software mask never replaces physical disconnection.

## 2 Capacity and hardware boundaries

- Fixed-role boards validate rows and columns separately: 9×12, 8×10 and similar fit; **13×8 is rejected even though the total line count is below 24** and cannot be scanned directly.
- A whole-axis swap requires explicit verification of the actual wiring and swapped dimensions; a single cross-group line cannot be fixed by software.
- Bidirectional boards may only select subsets of the row/column sets declared in the current INFO; electrical roles cannot be changed arbitrarily.
- The current L1 `fw_core.h` fixes 12 rows × 12 columns; scanning, packing, INFO, engine length checks, seq, device time, frame rate, raw records and protocol all stay 12×12.
- The payload remains 288 B per frame (306 B including header and CRC); at 500 frames/s the protocol payload is about 153000 B/s (excluding outer interface overhead). **Showing 9×9 does not speed anything up or save bandwidth**; START is unchanged, reserved bits are not taken and MCU sampling is not skipped.

## 3 First-time setup

1. The board title reads “L1 · hardware 12×12”. Select or create a sample with size **9 × 9**; the normal view reads “L1 12×12 → sample S09 9×9 · 81 points”. Users need not understand the protocol or change firmware.
2. In the wiring editor choose a shortcut: **first 9 board-logical lines / consecutive connector electrical pins / start pin with reverse / per-line or paste / swipe assist**. These methods can differ completely. Pin-number templates appear only for a verified hardware revision and pin table, showing both connector ends and the board R/C lines to be used — never defaulting to top-left. Preview before switching templates; never partially overwrite locked manual entries.
3. The port table lists all 24 lines, each as “mapped to sensor line / confirmed unused / undetermined”, and shows “Rows 9/9, columns 9/9, 6 lines left”. The unused list is confirmed **once**, not in per-line popups; Apply requires no undetermined entries. Manual configuration is complete on its own without swiping.
4. Swipe recognition: with a known wiring set, select the connected channels first and infer the 9×9 order; without it, enter the target size first and generate candidate channels on both 12×12 axes, showing detected / suspect-extra / insufficient evidence. **Never silently pick the strongest 9 and mark the other 3 unused.** No response may mean too little pressure, a bad line, an edge miss or over-range; extra/missing detections require more strokes or manual checks, and an indistinguishable bad line vs open port must be confirmed by the user. Swipe timing uses the lines actually crossed and the effective received rate.
5. Saving stores the real size, wiring preset and unused list together with the 12×12 set; reboot can use one-click resume or the authorized fixed-install policy without recalibration.
6. Switching from S09 back to 12×12 clears the old selection mask, cache and derived data and restores 144 points; switching 12×12 → 9×9 never reuses the old sample's resistance curve, line resistances or baseline.

## 4 Bidirectional index and example

Compute a bidirectional index once between raw frames and the business layer: reuse the board→sensor arrays, represent confirmed unused lines as `null` or an explicit mask, and store or derive the reverse lookup. Each sensor line has exactly one connected board channel and used board channels form a bijection with the corresponding sensor axis; validate direction consistency, bounds, duplicates, axis and dimensions. Unused markers never take part in array indexing (in particular -1 must not land on the last line). Old full-size templates are unchanged.

Acceptance example (**1-based board logical numbers**, in sensor order):

- Rows `[5,1,12,3,7,8,4,10,2]`, columns `[9,2,6,12,1,7,4,5,10]`;
- Unused rows `6,9,11`, unused columns `3,8,11`;
- `S[1,1] = D[5,9]`, `S[9,9] = D[2,10]`;
- Convert to zero-based and use `S = D[np.ix_(row_indices, col_indices)]` or an equivalent Cartesian product (never pairwise coordinates only); a precomputed 1-D index `r * board_cols + c` with stride 12 may be used; REV is not transposed again; quality and raw codes follow the same point.

## 5 Display, statistics and pressure

- All business behaviour defaults to 9×9: display, point selection, trend, sensor calibration, per-point line resistance parameters, sensor-library compatibility checks and CSV export.
- The **63 unused intersections** are excluded from logical statistics, colour scale, point count, average, baseline, alarms and pressure conversion.
- **Bad points inside the logical array remain bad points** and count in quality statistics with their original coordinates; board-level ADC/DMA alarms are never masked.
- Raw records keep all 144 codes plus the full mapping snapshot, so replay needs no current preset; historical full-size records use the legacy identity mapping.

### 5.1 View raw board 12×12 (read-only diagnostics)

Open “View raw board 12×12 (read-only diagnostics)…” for the read-only matrix page (`ui.board_raw.*`):

- Titled “Raw board matrix · read-only diagnostic”; sends no START/STOP, writes no mapping and records nothing;
- Unused cells are greyed; a decodable reading on an unused cell only suggests “review wiring” and **never auto-rebinds or shrinks the array**;
- Wired bad points are marked “logical bad point”, not unused; with a whole-axis swap it notes that the raw scan roles are unchanged;
- Summarizes board cells, wired/unused, logical points, ok/bad and unused-channel review count; selecting a cell shows raw code, quality and resistance.

## 6 Export and capacity

- CSV defaults to **sensor coordinates**: with a 12×12 board and a 9×9 sample, the default full-array Ω wide table has **81 points + 5 common fields = 86 columns** per frame; board diagnostic export must be chosen explicitly and has **149 columns** (including raw readings of unused channels).
- Metadata records dimensions, mapping, unused rows/columns and the unused-vs-bad distinction; size estimates separately use the raw record size (144 points/frame) and the export size (81 points).
- Raw frames remain 12×12; a smaller display never changes rate or protocol payload.

## 7 Untested items and limits

- Hardware-stage checks still required: whether open inputs cause crosstalk or saturation in the active area, and deviations with known resistors and multi-point presses. Software behaviour above is verified with synthetic frames and offscreen tests; **software tests do not replace physical verification**.
- Arbitrary reassignment of single row/column electrical roles, skipping MCU sampling, packing only 81 points or changing the transport protocol is not supported; those are future capability-negotiation tasks.
- See `08_验证/待复验/工作台交互与传感器库01/13_小阵列适配/` and integration `未测项.md`.
