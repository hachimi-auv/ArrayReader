# Round-2 acceptance input fixtures

Copied verbatim from the main acceptance package (验收/主验收01) on 2026-12-30 for self-contained Round-2 regression tests:

- `Ablank.json` — synthetic 9×9 blank sample (device id 20ccb383-d16f-46eb-91a2-d2d5457dba4b), 0 revisions, 0 wiring combos. It must never acquire S04 subset wiring by array size.
- `A09.json` — synthetic 9×9 sample with one declared manual combo "测试组合" (demo_s09): row_to_sensor [3,null,8,null,6,5,null,1,7,4,9,2], col_to_sensor [5,2,null,7,8,3,6,null,1,9,null,4]. It must bind from the declared combo only.

Both files contain synthetic data only (no personal paths or real user data). They remain public sensor profile/device_export JSON; format unchanged.
