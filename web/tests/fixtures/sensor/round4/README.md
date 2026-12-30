# Round 4 fixtures (synthetic, repo-local)

Inputs copied from the round-3 acceptance fixtures (`验收/主验收03/`; all synthetic, no real user data, no machine paths):

- `Allowed.json`: A09 sample with one declared 12×12→9×9 combo whose `compatibility.board_models` is `["1"]` (compatible with L1 INFO model 1; desktop `validate_combo` ok).
- `WrongModel.json`: identical to `Allowed.json` except `compatibility.board_models` is `["other_12x12"]` (desktop `validate_combo` blocks with `board_model_mismatch`).
- `MappedTwo.json` / `Swapped.json`: two declared combos (测试组合 S1,1→R8/C9; 第二种接线 S1,1→R5/C9) in both file orders, no explicit compatibility restriction (legacy `{}`).
- `Unconfirmed.json`: one declared combo with legal arrays but `wiring.source = "swipe"` and `wiring.confirmed = false`; desktop `validate_combo` does not block it, so the web app implements its own confirmation gate.

Derived synthetic fixtures (only the noted fields differ from the listed source; used by round-4 unit/E2E tests so CI never reads an acceptance directory):

| File | Derived from | Change | Expected on L1 (model 1, 12×12, FWD, hardware V1-mini) |
|---|---|---|---|
| `Mixed.json` | MappedTwo | 测试组合 `board_models:["1"]`; 第二种接线 `board_models:["other_12x12"]` | one allowed candidate, one blocked candidate |
| `AllBlocked.json` | MappedTwo | both combos `board_models:["other_12x12"]` | zero usable candidates (blocked) |
| `ExtraAllowed.json` | Allowed | `board_models:["1","other_12x12"]` | allowed (any matching known identity token) |
| `LegacyAlias.json` | Allowed | `compatibility.boards:["l1_v1_mini"]` (legacy alias used by built-in samples) | allowed |
| `DirectionReview.json` | Allowed | adds `compatibility.direction:"REV"` | review (current direction FWD) |
| `MappingReview.json` | Allowed | `compatibility.mapping_id:"other_mapping"`, `mapping_version:2` | review (actual snapshot demo_s09 v1) |
| `RevisionBlock.json` | Allowed | `revisions[0].compat.board_models:["other_12x12"]` | blocked (explicit revision exclusion) |
| `RevisionReview.json` | Allowed | `revisions[0].compat.direction:"REV"`, `wiring_preset_id:"other_preset"` | review |
| `SnapshotModelReview.json` | Allowed | `compatibility:{}`, snapshot `board_model:2`, `board_id:"other_12x12"` | review (frozen mapping provenance for another board) |
| `ConfigReview.json` | Allowed | snapshot `map_id:2`, `channel_source:"electrical_pin"`, `qualified_revisions:["V2-mini"]`, `board_revision:"V2-mini"` | review (board config/channel/version declared differently) |
| `SwipeConfirmed.json` | Unconfirmed | `wiring.confirmed:true`, `verified_utc` set | allowed (the persisted state after an explicit user confirmation) |

All files are device-export envelopes (`kind: arrayreader.sensor.device_export`), parse with the same desktop/web device parser, and are read only from `web/tests/fixtures/sensor/round4/` by tests. Copies for review tooling live in `验收/第04轮/tools/inputs/`.
