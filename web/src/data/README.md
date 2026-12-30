# `web/src/data` — desktop UI contract & tutorial content

Research-only data extracted from the **desktop ArrayReader 1.3.1** sources (read date 2026-12-30).
No Vue components, runtime logic or user data live here. The companion research report is
`验收/第01轮/research/ui-reference.md`.

## Files

| File | Purpose |
|---|---|
| `ui-contract.json` | Bilingual labels keyed by real desktop message IDs + 7 top menus, submenus, 76 commands (availability / completion / suggested web entry), 23 command shortcuts + browser-conflict table, shell/welcome/board-center/acquisition/sensor/wiring/gesture/CSV/recording/tutorial-index structures, 14 theme token sets, design tokens, brand mapping + licence notes. |
| `tutorials.json` | Complete desktop tutorial curriculum: 8 topics, 50 steps (title/body/hint/completion, zh-CN + en-US), 33 target labels, 37 completion signals, entry points, modes, first-run hint, read-only/close/progress rules. |
| `ui-contract.ts` | Typed façade: `uiContract`, `tutorials`, `label()`, `plainLabel()`, `formatText()`, `command()`, `commandsByTopMenu()`, `tutorialTopic()`, `tutorialTargetLabel()`, `COMMAND_IDS`, `THEME_IDS`. |
| `validate-contract.mjs` | Dependency-free Node validator (JSON, label references, menu/command refs, shortcuts, themes vs `src/assets/themes`, tutorial counts, privacy scan). |

## Counts (after validation)

- `ui-contract.json`: 76 commands, 7 top menus, 23 command shortcuts + 14 non-command shortcut notes, 1493 bilingual label entries, 14 theme token sets, 11 views. SHA-256 `99b44a3b64349d475d330d3a4c38328d1118dc1444b32f955205b461222c2baf` (516,930 bytes).
- `tutorials.json`: 8 topics (7/5/5/6/6/7/7/7 steps = 50), 37 completion signals, 33 targets + 1 unknown fallback. SHA-256 `7f6e603f6bfed03e7502060e03c34e94f79305f1b70f712be1da7bc0a5a13bdc` (112,512 bytes).
- All 14 theme JSON files in `src/assets/themes/` are field-identical to `01_通用上位机/主题/*.json` (checked by the validator).

## Usage

```ts
import { label, plainLabel, command, uiContract, tutorials, tutorialTopic } from '@/data/ui-contract';
label('ui.rate.label', 'zh');            // '整帧率'
label('ui.rate.range_line', 'en', { cap: '500', source: 'max_port', period: '2 ms' });
plainLabel('ui.menu.file', 'zh');        // '文件' (mnemonic stripped)
command('file.export_csv')?.availability.reasonKeys; // ['ui.csv.reason.no_source']
tutorialTopic('quick_start')?.steps.length;          // 7
```

Notes:

- `labels` are **verbatim** desktop zh-CN/en-US strings; placeholders such as `{_0}`, `{hz}`, `{req}` are preserved. Use `label()`/`formatText()` to interpolate. Some desktop strings contain `{_0:.1f}`-style format specs (e.g. `ui.rate.stats.estimated`); format those values before passing them as parameters.
- Top-menu raw labels keep `&` mnemonics (`文件(&F)` / `&File`); use `menus.topMenus[].plain` or `plainLabel()` for web buttons.
- `availability`, `completion`, `web.entry` and `entries` are research summaries (bilingual) written from the desktop source guards and prompt 01–05; they are not verbatim i18n. The `labels` map and tutorial texts are verbatim.
- `web.support` legend: `direct` = same action feasible; `adapted` = same goal via browser mechanism/mapped page; `desktop-only` = hide or explain (prompt 01).
- No UI or runtime logic is implemented here: wiring/tutorial/theme/font/CSV behaviour must still be built by the app; this package supplies data and lookup helpers only.

## Validate

From the project root (`13_网页上位机`):

```powershell
# Node is not on PATH in the original worker environment; use the absolute path there.
node web/src/data/validate-contract.mjs
```

Expected: JSON with `"ok": true` and 27 passed checks (exit code 0). It also prints byte sizes and SHA-256 of both JSON files.

Runtime self-test (performed 2026-12-30): bundled `ui-contract.ts` with esbuild and imported it in Node; `label()`, `plainLabel()`, `command()`, `tutorialTopic()`, `formatText()` and the 76/14 counts all returned the expected values.

Typecheck the façade in isolation:

```powershell
node web/node_modules/typescript/bin/tsc --noEmit --strict --noUncheckedIndexedAccess --resolveJsonModule --moduleResolution bundler --module esnext --target es2022 --skipLibCheck --esModuleInterop --lib es2022,dom web/src/data/ui-contract.ts
```

## Do not

- Do not treat `web.support = "direct"` as an implementation; the lead/other agents must still build the actions.
- Do not publish user paths, raw board UIDs, private profiles or real experiment files; the data files contain only synthetic/redacted examples.
- Do not copy desktop QSettings keys (`ui/*`, `theme`, `ui/font_scale`, `csv/*`, `record/*`) as web storage keys; use isolated web keys.
- Brand artwork and licence files are **not** copied here (write scope was `web/src/data/**` + research doc); see the report for the mapping and source paths.
