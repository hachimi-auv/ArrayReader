# Round 5 fixtures (synthetic, repo-local)

Inputs derived from the internal main acceptance 04 set (all synthetic; no real user data, no machine paths; the acceptance originals and acceptance records are not included in this repository). **The JSON values of the 10 main files are equivalent to the main acceptance originals; only 3 are byte-identical; hashes are those of the committed files** (see the correction note below). The remaining files are test-only derived fixtures so CI never reads an acceptance directory.

> 说明：以下 10 份输入文件的 JSON 值与主验收原件等价（均为合成数据）；仅 3 份字节一致，哈希以提交文件为准。主验收原件与验收记录不随本仓库发布。

## Main fixtures (JSON-equivalent to internal main acceptance 04 originals; synthetic)

| File | Meaning | Expected on L1 (model 1, 12×12, FWD, V1-mini) |
|---|---|---|
| `Allowed.json` | A09 sample; combo `board_models:["1"]` | allowed |
| `LegacyAlias.json` | legacy-only `compatibility.boards:["l1_v1_mini"]` | allowed (legacy field still supported when it is the only source) |
| `AliasAgree.json` | `board_models:["1"]` **and** `boards:["l1_v1_mini"]` both match L1 | allowed |
| `AliasConflict.json` | `board_models:["other_12x12"]` plus legacy `boards:["l1_v1_mini"]` | **blocked** (`board_model_mismatch` + `board_model_conflict`): legacy allow-list cannot widen the current restriction |
| `WrongModel.json` | `board_models:["other_12x12"]` only | blocked (`board_model_mismatch`) |
| `SwipeAndWrong.json` | `board_models:["other_12x12"]` + `wiring.source=swipe`, `confirmed=false` | **blocked** (board-model block has priority; dialog kind `blocked`, not `confirm`; issues include `board_model_mismatch` + `wiring_unconfirmed`) |
| `Unconfirmed.json` | `wiring.source=swipe`, `confirmed=false`, no board restriction | needs confirmation (review-level pending; not auto-adopted) |
| `SwipeConfirmed.json` | `confirmed=true`, verified_utc set | allowed |
| `RevisionBlock.json` | current revision `compat.board_models:["other_12x12"]` (no `curve_compat`) | blocked (`curve_board_mismatch`, source = current revision compat) |
| `StaleCurve.json` | same revision exclusion as RevisionBlock **plus** `compatibility.curve_compat.board_models:["1"]` | **blocked** (`curve_board_mismatch` + `curve_board_conflict`): stale/allowing snapshot cannot override the current revision; sources listed |

## Derived fixtures (test-only)

Every derived file differs from the indicated source only in the fields listed. Expected verdicts are for the same L1 context.

| File | Derived from | Change | Expected on L1 |
|---|---|---|---|
| `AliasConflictReordered.json` | AliasConflict | `compatibility` keys reordered (`boards` before `board_models`) | blocked, same codes as AliasConflict (key order must not matter) |
| `AliasConflictReverse.json` | Allowed | `board_models:["1"]` (allows L1) + `boards:["other_12x12"]` (legacy excludes L1) | blocked (`board_model_mismatch` + `board_model_conflict`; legacy exclusion also blocks) |
| `LegacyExcludesCurrent.json` | Allowed | legacy-only `boards:["other_12x12"]` | blocked (`board_model_mismatch`) |
| `AliasBothExclude.json` | Allowed | `board_models:["other_12x12"]` and `boards:["other_12x12"]` (both exclude consistently) | blocked (`board_model_mismatch`, sources both; no conflict issue needed) |
| `EmptyCompatAllowed.json` | Allowed | `board_models:[]`, `boards:[]`, `curve_compat:{}`, revision `compat:{}` | allowed (empty lists/fields are not restrictions) |
| `MultiAllowedAliases.json` | Allowed | `board_models:["other_12x12","0x1"]`, `boards:["l1_v1_mini","other_12x12"]` | allowed (multi-value any-match + verified alias/hex normalization; both sources hit L1) |
| `StaleCurveReordered.json` | StaleCurve | `compatibility` keys reordered (`curve_compat` before `board_models`) | blocked, same codes as StaleCurve |
| `CurveSnapshotReverseBlock.json` | Allowed | revision `compat.board_models:["1"]`; `curve_compat.board_models:["other_12x12"]` | blocked (`curve_board_mismatch` + `curve_board_conflict`, snapshot excludes; strictest wins in either direction) |
| `CurveSnapshotOnlyBlock.json` | Allowed | no revision `compat`; `curve_compat.board_models:["other_12x12"]` | blocked (`curve_board_mismatch`, source = `curve_compat` snapshot) |
| `CurveBothExcludeBlock.json` | Allowed | revision `compat.board_models:["other_12x12"]` and `curve_compat.board_models:["other_12x12"]` | blocked (`curve_board_mismatch`, sources both; consistent exclusion) |
| `CurveSnapshotEmptyAllowed.json` | Allowed | revision `compat.board_models:["1"]`; `curve_compat: {board_models:[], boards:[], direction:"", wiring_preset_id:"", wiring_preset_version:null, mapping_id:"", mapping_version:null}` | allowed (empty snapshot fields are ignored, no false restriction) |
| `CurveSnapshotAgreeAllowed.json` | Allowed | revision `compat.board_models:["1"]`; `curve_compat.board_models:["1"]` | allowed (consistent declarations) |
| `CurveReviewNotErased.json` | Allowed | revision `compat: {direction:"REV", wiring_preset_id:"other_preset"}`; `curve_compat: {board_models:["1"], direction:"FWD", wiring_preset_id:"demo_s09", mapping_id:"demo_s09"}` | **review** (`curve_direction_mismatch` + `curve_wiring_changed` from the current revision; same-named snapshot fields cannot erase them) |
| `CurveSnapshotReview.json` | Allowed | revision `compat.board_models:["1"]`; `curve_compat: {direction:"REV"}` | review (`curve_direction_mismatch`, source = `curve_compat` snapshot) |
| `MixedAliasConflict.json` | round-4 `Mixed.json` | second combo becomes AliasConflict-style (`board_models:["other_12x12"]`, `boards:["l1_v1_mini"]`); the blocked candidate is placed **first** in `combos` | mixed: auto selection and change-combo use 测试组合 (`combo-22b0…85c1`, allowed, second in array); 第二种接线 (`combo-15c1…4d`) is blocked and disabled, and a forced DOM click cannot select it |
| `AllBlockedConflict.json` | round-4 `AllBlocked.json` | both combos become AliasConflict-style | blocked ×2, zero usable; only explicit board-only resistance is offered |

## Rules exercised by these fixtures

- `compatibility.board_models` (current field) and `compatibility.boards` (legacy alias) are **separate restriction sources**. Multiple values inside one list still match if any value matches the current board; verified aliases and `0x` hex normalize to the same known platform token. A match in one source never widens an exclusion in another source; any explicit exclusion blocks, and conflicts list both sources and values.
- Current revision `compat` and the combo’s `compatibility.curve_compat` snapshot are evaluated **separately** for board models, geometry, mapping, direction and wiring preset. The strictest result wins (`blocked` > `review` > `allowed`); the contributing source(s) are attached to each issue. An empty/missing snapshot field is ignored; an existing review condition is never replaced by a same-named snapshot field.
- `SwipeAndWrong` stays blocked by the board-model restriction (dialog kind `blocked`), while `wiring_unconfirmed` is still reported alongside it; a confirm dialog is not offered.
- All files are device-export envelopes (`kind: arrayreader.sensor.device_export`) parsed by the same desktop/web device parser and read only from `web/tests/fixtures/sensor/round5/`. Internal review copies and desktop-parity records are not included in this repository.

## Correction note / 勘误

Earlier wording in this README and in an internal acceptance report described the 10 main files as “byte-for-byte copies” of the acceptance inputs. That description was inaccurate and has been corrected in this public copy. Per `fixture-diff.json`, the **JSON values** of all 10 main files are equivalent to the main acceptance originals; **3 files are byte-identical** (`LegacyAlias.json`, `RevisionBlock.json`, `SwipeConfirmed.json`) and **7 files differ in text/formatting** (line endings and, in six files, integral values written as `100000` instead of `100000.0`). The **SHA-256 hashes of the committed files** are authoritative; the acceptance originals and their hashes are retained in the internal acceptance evidence, not in this repository.

早先本 README 与内部验收记录中的“逐字节复制”描述不准确，已在本公开副本中更正。按 `fixture-diff.json`，10 份主文件的 **JSON 值**均与主验收原件等价；其中 **3 份字节完全一致**（`LegacyAlias.json`、`RevisionBlock.json`、`SwipeConfirmed.json`），**7 份存在文本/格式差异**（换行，以及其中 6 份的整数写作 `100000` 而非 `100000.0`）。**以提交文件的 SHA-256 哈希为准**；主验收原件及其哈希保留在内部验收证据中，不随本仓库发布。
