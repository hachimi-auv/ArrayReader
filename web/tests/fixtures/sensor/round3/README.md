# Round 3 fixtures (synthetic, repo-local)

These files are copied/derived from the round-2 acceptance inputs (all synthetic; no real user data, no machine paths):

- `Two.json`: desktop-verified synthetic sample S09 with two declared 12×12→9×9 wiring combos. Combo order: 测试组合 (S1,1 → board R8/C9), 第二种接线 (S1,1 → board R5/C9).
- `Swapped.json`: byte-for-byte the same content as `Two.json` except the `combos` array order is reversed. Used to prove selection is by combo_id/content, never array index.
- `A09_extras.json`: `A09.json` (single declared combo, S1,1 → R8/C9) plus legal unknown extension fields at device/revision/combo/`extra`/wiring/snapshot/path/component/compensation levels. Used for storage round-trip and preservation tests.

The same input files live in `验收/主验收02/` as acceptance evidence; tests read only this in-repo copy so CI never depends on an acceptance directory.
