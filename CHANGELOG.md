# Changelog

English · [简体中文](CHANGELOG.zh-CN.md)

## 1.2.0 · 2026-12-27

Windows x64 feature release with software update and board-extension centres, SMIL branding, and the accepted update/extension rework. The desktop app uses 1.2.0; the L1 V1-mini firmware remains the independently versioned 1.0.1 candidate. The published 1.1.0 release and assets are unchanged.

### Added

- **Software update centre**: signed catalogues from local files or HTTPS; Stable (default) and voluntary Beta channels; semantic-version, OS, architecture, install-form, minimum-OS and protocol filtering; explicit user download, no automatic installation and no channel switch. Per-source/channel cache, 24-hour throttling after user-enabled checking, coalesced requests, stale-result invalidation, replay guard and verified temporary downloads. Production update sources and production trust are not configured.
- **Extensions centre**: built-in L1 V1-mini and SIM support resources; signed `.arboard` board packages can be imported offline or from a signed catalogue, checked for signatures/digests/host/protocol/firmware ranges and board identity, updated, rolled back, disabled or restored to built-in. Foreground/acquisition/recording/playback locks the running version; a staged version is enabled only by explicit confirmation after the session. External packages are rejected if they request hardware writes.
- **Board/package tooling**: built-in resource manifest and manifest-driven packaging coverage for boards, readout schemes, profiles, examples and bilingual help; offline board discovery and compatibility status; invalid/missing examples, legacy draft support and unsigned test packages are not promoted to official assets.
- **Branding**: SMIL logo artwork in the title bar and welcome page, a fixed multi-size application icon, and light/dark wordmark selection based on actual background; old icon retained as fallback. Theme/DPI-aware image cache.
- **Manual and resource refresh**: current-version manuals and changelog at 1.2.0; 1239 bilingual message pairs and 10 help-page pairs.

### Changed and fixed

- Left activity bar navigation and the command palette now reach all pages and execute the selected command exactly once; selection and highlighting stay unique across simulated, empty, capture and playback states. Disabled actions explain their reason in both languages, while navigation and stop actions remain available.
- Software, board and firmware settings/caches/network consent remain independent; catalog source drafts are committed only explicitly.
- Board package revocation covers both top-level `revoked[]` and item-level `revoked` across offline import, download completion, enable, rollback, staged confirmation and restart recovery; a revoked staged package cannot be enabled.
- Component compatibility and discovery follow reported identity, revision, geometry, protocol, mapping, capabilities and host/firmware ranges; multi-revision packages are kept separate; registry/cache recovery distinguishes missing, invalid and valid entries.
- Version metadata, tests and current manuals updated to 1.2.0; version-related tests decoupled from the running app version.

### Verification

- Update/extension fixture suite: 65/65 (software 29, component 22, update service 12, firmware 2) plus two additional valid-cache/old-sequence checks.
- Update/extension source suites: software 16/16, components 7/7, integration 4/4, earlier-round core 5/5, UI 12/12, rework 8/8 and 4/4; navigation 33/33 and command palette 8/8; retained bilingual regressions core 13/13, state 6/6, rework 23/23, validator 16/16.
- 60 s simulated dual-board recording (500 Hz + 10 Hz) through 12 update/theme/language rounds: 30,136 + 602 frames, zero gaps and bad CRCs; bilingual comments/resources and 18 installer static checks pass; self-check 10/10 in each language.
- Package 1.2.0: installer 51,883,593 bytes (SHA-256 `e91318313ab7d451f024e349accdf48e4cb3eddf2af3e57085e2c4a9fa8e8670`), portable ZIP 75,348,997 bytes (SHA-256 `6c4f0311da4e8098843d1e9be7ccbaef1d8fac4a539ba26f3d602abb8358af7b`), package EXE 6,658,514 bytes (SHA-256 `c27de92ad3391af6158a5a971a0cafe4a75845a2203a9b7a8e3e4517258d2ad8`). Extracted EXE reports 1.2.0 and self-check 10/10 in both languages; ZIP has 337 entries, all CRC-checked; installer ProductVersion 1.2.0 and NotSigned.

### Not verified

Real L1 hardware, USB/UART transport, hot-plug, measurement accuracy and long-term stability; actual installer install/upgrade/uninstall; real mixed-DPI displays; macOS/Linux/arm64; real HTTPS catalogue/certificate/redirect handling, production update sources/signing and component updates on hardware. Known open issues: H03, H04 (host), F06, F07 (firmware).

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
