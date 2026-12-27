# Changelog

English · [简体中文](CHANGELOG.zh-CN.md)

## 1.1.0 · 2026-12-27

First public Windows x64 release; includes the accepted bilingual host source, bilingual firmware documentation and the repository home pages. The firmware has its own version (1.0.1 candidate); 1.1.0 is the desktop app version.

### Added

- Windows x64 installer `ArrayReader-1.1.0-win-x64-setup.exe` (51,184,927 bytes) and portable ZIP `ArrayReader-1.1.0-win-x64.zip` (74,628,678 bytes); the onedir package contains `ArrayReader.exe` (6,418,824 bytes), `_internal`, bilingual manuals, the version manifest and first-read notes. Release assets: installer, ZIP, SHA256SUMS.txt.
- Runtime switch between 简体中文 (zh-CN) and English (en-US) in one window: welcome page, Settings → Language and the command palette (Ctrl+Shift+P). 1039 message pairs with stable message IDs and named placeholders; 10 Chinese/English help-page pairs; `ui/language` saved in `settings.ini`, `--lang zh-CN|en-US` applies to one run only.
- Installer language-selection source (Inno Setup 6, Simplified Chinese / English, per-user): a fresh install writes the language initial value; an ordinary upgrade keeps the user's choice; an explicit override is one-shot. Source and static checks only; no real install was run.
- Firmware documentation and comments: 10 document pairs, a 35-row diagnostics table across 7 domains, and the L1 quick start card now covers USB1/USB2 single/dual connection, UART speed limit, SWD wiring and recovery. Own-source comments: 515 paired comments/docstrings, 163 recorded lexical exemptions, 0 missing (lexical scan only).

### Changed

- Version metadata bumped to 1.1.0 (app, file version, build_info.json, current manuals and changelog). Packaging: PyInstaller 6.22.3 onedir candidate validated, ZIP staged, Inno Setup 6 installer compiled (36.157 s). The historical 1.0.0 package is untouched.
- Build path checks reject overlapping input/stage/output/ZIP/evidence directories before writing and never overwrite an existing candidate; the manifest contains no local absolute path. Theme validation falls back on malformed themes; message-ID bindings do not translate user values; the candidate validator checks help IDs, both languages, placeholders and version metadata.
- Help pages no longer link to unpublished internal documents: 14 link markups to 5 missing targets were removed (labels kept). All relative links in the repository documentation resolve.
- Firmware comments, docstrings and documentation only. Version stays 1.0.1 (`dual01-1.0.1`), protocol 1.1, 12×12 FWD, R16 unchanged. Normal-build BIN and HEX, all 7 loaded sections, stripped ELF and symbol addresses are identical before and after; only DWARF line information and MAP debug bookkeeping changed.

### Verification

- Host source (latest independent review): 47/47 targeted checks plus regressions — engine 10/10, interfaces 16/16, UI 14/14, bilingual core 13/13, state 6/6, 56 glossary checks, 60.001 s dual-board simulated recording with 20 language switches (30026 + 600 frames; zero gaps, duplicates, stale frames or CRC errors), geometry 144/144, comment audit 172 docstrings + 325 comment blocks, resources 1039 key pairs + 10 help pairs, self-check 10/10 in each language. After the version bump the 8 kept suites still pass: core 13, state 6, rework 23, terms ok, paths 13, themes 12, validator 16, binding 6.
- Package 1.1.0: extracted `ArrayReader.exe` reports `ArrayReader 1.1.0 (2026-12-27) protocol 1.0`; self-check 10/10 zh-CN and 10/10 en-US; ZIP 328 entries all pass CRC and match the staged files; main hashes match. The installer compiled but was not executed.
- Firmware bilingual 01 acceptance: 328 core tests and 76 scan-flow tests passed; 67 frames (30 host requests, 37 responses, 37 cases); BIN/HEX equal before and after; 0 missing comment pairs by lexical scan. Hardware checks: 0 passed, 48 pending.
- Not tested: real L1 hardware, USB/UART transport, physical hot-plug, measurement accuracy and long-term stability, actual install/upgrade/uninstall, mixed DPI on real displays, macOS. Known open issues: H03, H04 (host), F06, F07 (firmware). The production trust store is empty; L1 has hardware_writes=false and no update capability declared.

## 1.0.0 · 2026-12-26 · historical archive

Initial Windows x64 source candidate (offline only). Kept as the `host-v1.0.0-archive` prerelease; the archive predates later fixes and its exact source commit is unverified. Superseded by 1.1.0.
