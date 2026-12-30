# Corrupted sensor fixtures (negative samples)

These fixed, de-identified JSON files are intentional corruptions of valid in-repo fixtures.
They exist so Round 2 unit tests can assert that the web core rejects or flags bad input without
depending on any acceptance directory outside `web/`. Each file contains only synthetic data and
no personal or machine paths.

Derivation (deterministic mutation of existing fixtures; the base fixtures are unchanged):

| File | Base fixture | Corruption | Expected rejection / flag |
|---|---|---|---|
| `digest_mismatch_export.json` | `samples/sample_a_curve/desktop_export.json` | Revision point pressure changed 50.0 -> 51.0; `data_digest` left stale. | `parseDeviceDocument`/`safeParseDeviceDocument`: `digest_mismatch` at `device.revisions[0].data_digest`. |
| `truncated_points_export.json` | `samples/sample_a_curve/desktop_export.json` | `revisions[0].points` truncated to a single point. | `too_few_points` at `device.revisions[0].points`. |
| `truncated_point_row_export.json` | `samples/sample_a_curve/desktop_export.json` | Third point row truncated from `[R, P]` to `[R]`. | `bad_point_row` at `device.revisions[0].points[2]`. |
| `malformed_geometry_export.json` | `samples/sample_a_curve/desktop_export.json` | `device.array_rows` set to `0` (array dimension must be an integer 1..256). | `invalid_array_dim` at `device.array_rows`. |
| `duplicate_row_target_snapshot.json` | `presets/preset_2x3_asymmetric/desktop_preset.json` -> `mapping` snapshot | `row_to_sensor` becomes `[2, 2, 1, null]` (rows 1 and 2 both target sensor row 2); 0-based companion updated. | `parseWiringSnapshotDocument`: `snapshot_invalid` with issue `duplicate_target` at `row_to_sensor[1]`; `validateMapping` flags the same issue. |
| `duplicate_col_target_snapshot.json` | same 2x3 snapshot | `col_to_sensor` becomes `[3, null, 3, 2, null]` (cols 1 and 3 both target sensor col 3); 0-based companion updated. | `snapshot_invalid` with issue `duplicate_target` at `col_to_sensor[2]`; `validateMapping` flags the same issue. |
| `incomplete_mapping_snapshot.json` | same 2x3 snapshot | `mapping_complete` set to `false`; all arrays remain valid. | `snapshot_invalid` (message mentions incomplete); `validateMapping` still reports the arrays valid, so the snapshot-level flag is what rejects it. |
| `malformed_geometry_snapshot.json` | same 2x3 snapshot | `sensor_rows` changed from `2` to `9` while only 2 row lines are connected. | `snapshot_invalid` with issue `sensor_size_mismatch` at `sensorRows`; `validateMapping` flags the same issue. |
| `truncated_mapping_snapshot.json` | same 2x3 snapshot | `row_to_sensor` truncated to 3 entries and `col_to_sensor` truncated to 4 entries; 0-based companions truncated too. | `snapshot_invalid` with issues `missing_lines` at `row_to_sensor` and `col_to_sensor`; `validateMapping` flags both. |

The tests that consume these files live in `web/tests/unit/sensor.test.ts` under
`In-repo desktop expectations, semantic equality and corrupted samples`.
