# Changelog

English · [简体中文](CHANGELOG.zh-CN.md)

## 1.2.2 · 2026-12-28

Windows x64 software-update release. The desktop app uses 1.2.2; the L1 V1-mini firmware remains the independently versioned 1.0.1 candidate. Protocol 1.0, the recording format and firmware/component trust are unchanged. The published 1.2.1 and earlier releases and assets are unchanged.

### Added

- **Software update entry**: a permanent bottom-bar software-update status, Ctrl+Shift+P "Software Updates…" command and a settings/theme dialog button open the same dialog. Network consent is off by default and independent from firmware/components; opening, ticking or switching channels sends no request.
- **Official Stable source and software-only trust**: Stable is configured to `https://raw.githubusercontent.com/hachimi-auv/ArrayReader/main/distribution/software/stable.json` and marked launched; Beta is not launched and never falls back to Stable. Production public key `arrayreader-software-prod-2026` (fingerprint `3f581758f7f82609d3f980142b88027c575a237ed2fce0eaf83e4ba941327cb4`) is embedded for software updates only, separate from firmware/component trust. Signed Stable catalog sequence 1 (issued 2026-12-28, expires 2027-06-26) lists the 1.2.2 installer and portable ZIP.
- **Install-form-aware downloads**: installer selects `setup.exe`, portable selects `.zip`; catalog, digest, size and signature are verified, then the file is downloaded for manual installation only. Stale download state is cleared on source/channel/target/consent changes while downloaded files remain; an expired higher sequence does not replace the last usable cache.
- **Maintainer preflight and offline tool**: the read-only preflight uses candidate-bundled trust/sources, verifies exact assets/URLs and reports material readiness, declared-target applicability (Windows x64, protocol 1.0, Windows 10.0.22631 by default; explicit target version/protocol/OS overrides) and `online_live_verified` separately; the offline release tool covers encrypted key generation/export/backup, pending/signing, independent verification, renewal, key rotation and menu confirmations `y/yes/是` and `n/no/否`.

### Changed and fixed

- Long bilingual release notes preserve scroll position, selection and focus across the dialog's refresh timer; target/channel changes replace or clear old content.
- App/version metadata, manuals, source READMEs and build scripts are updated to 1.2.2; PowerShell build scripts use UTF-8 BOM for Windows PowerShell 5.1 compatibility.
- Users of 1.2.0/1.2.1 must update manually once to 1.2.2, then enable online checks in Software Updates. The first official catalog lists 1.2.2, so a successful first check reports the installed 1.2.2 as up to date; a future higher release is needed to test the newer-version prompt.

### Verification

- Software-update entry 01/02/03 regressions: core 6/6, 3/3 and 1/1; UI 5/5, 5/5 and 1/1; tool 3/3, 3/3 and 1/1. C shared contract suite 65/65 (software 29, component 22, update service 12, firmware 2) plus 2 additional checks; update/extension source suites: software 16/16, components 7/7, integration 4/4, 02 core 5/5, 02 UI 12/12, 03 rework 8/8 and 04 rework 4/4.
- Retained regressions: bilingual core 13/13, state 6/6, rework 23/23, validator 16/16, paths 13/13, themes 12/12, binding 6/6, branding 21/21 and feedback 3/3; 1,280 message pairs, 10 help-page pairs, 405 docstrings and 640 comment blocks checked; 20 installer static checks; self-check 10/10 in each language.
- 60 s simulated dual-board recording (500 Hz + 10 Hz) through 12 update/theme/language rounds: 30,135 + 602 frames, zero gaps and bad CRCs; offscreen geometry 288/288; signed Stable catalog signature verified with the production key fingerprint; release ZIP/installer hashes match the signed catalog.
- Package 1.2.2: installer 51,923,872 bytes (SHA-256 `3474b809abf95ed1c06a58eac6b84bc12baa2d7bef66c78505f31cc68176e7c7`), portable ZIP 75,390,469 bytes (SHA-256 `33aaa14495886b6bc4b532a9a3bf5cb3a3f441b935736da835f46bf43e7e64d7`), package EXE 6,681,531 bytes (SHA-256 `50b6188596a50a4ad318973d75e8790eb3e24b9766e1f6fc53a94b3086cbdee9`). Extracted EXE reports `ArrayReader 1.2.2 (2026-12-28) protocol 1.0`; ZIP has 339 entries, all CRC-checked; installer ProductVersion 1.2.2 and NotSigned.

### Not verified

Real L1 hardware, USB/UART transport, hot-plug, measurement accuracy and long-term stability; actual installer install/upgrade/uninstall or visually checking the additional-tasks page; real mixed-DPI displays; macOS/Linux/arm64; real HTTPS catalogue redirect/certificate edge cases; an installed-copy online upgrade from 1.2.2 to a future higher version; component updates on hardware; multi-hour/day runs. Known open issues: H03, H04 (host), F06, F07 (firmware).

## 1.2.1 · 2026-12-27

Windows x64 UI and simulation fix release (Feedback-fix 01) on top of 1.2.0. The desktop app uses 1.2.1; the L1 V1-mini firmware remains the independently versioned 1.0.1 candidate. The published 1.2.0, 1.1.0 and earlier releases and assets are unchanged; protocol 1.0, the recording format and update logic are unchanged.

### Fixed

- **Simulated pressure**: the wave phase now advances by real elapsed time since START instead of frame index, retaining the 500 Hz reference step (2 ms = 0.035). 500 Hz and 10 Hz produce identical DATA payloads at 200 ms and 300 ms after START; adjacent 10 Hz frames show a larger resistance/pressure change (mean resistance change 53.604 Ω vs 1705.236 Ω, about 31.81×).
- **Left rail**: all 11 rail/extension/settings buttons carry icon names and are recoloured from the theme text colour, so icons are light on dark themes and dark on light themes in all six themes.
- **Controls and typography**: unified Segoe UI / Microsoft YaHei UI 13 px; top action buttons measured at 28 px and combo/edit/spin controls at 24 px in offscreen tests; input borders derived from theme border/weak blending with accent hover/focus; solid neutral disabled state; dashed borders and the blue tree focus outline removed; flat compact styling with a 2 px radius.
- **Installer**: `UsePreviousTasks=no`; the desktop-shortcut task stays `unchecked` and is not inherited; `changelanguage` remains upgrade-only and unchecked. Covered by installer static checks (19/19), not exercised in the real installer wizard.

### Verification

- Feedback-fix 01 regression: 3/3. Update/extension contract suite: 65/65 (software 29, component 22, update service 12, firmware 2) plus 6 additional checks (valid component cache, old-sequence replay retention, real-time wave rate, version 1.2.1, versioned Beta filename, built-in catalogue).
- Update/extension source suites: software 16/16, components 7/7, integration 4/4, 02 core 5/5, 02 UI 12/12, 03 rework 8/8, 04 rework 4/4. Retained regressions: bilingual core 13/13, state 6/6, rework 23/23, validator 16/16, paths 13/13, themes 12/12, binding 6/6, branding 21/21.
- Static checks: 1239/1239 bilingual resource keys (960 used, 10 help-page pairs), 260/260 docstrings and 560/560 comment blocks; installer 19/19. 60 s simulated dual-board recording (500 Hz + 10 Hz): 30,171 + 603 frames across 12 theme/language rounds, zero gaps and bad CRCs. Offscreen geometry: 288/288 combinations. Self-check 10/10 in each language.
- Package 1.2.1: installer 51,880,018 bytes (SHA-256 `5e2539c616eca5f9d8c699c42079a51a08ba2e538bb0064e804b78deca87d27d`), portable ZIP 75,351,475 bytes (SHA-256 `bcb1ac0c7d3f8b65f159ecd4293bd11336771ea450a089a6b6d98e1f9f0f0832`), package EXE 6,659,882 bytes (SHA-256 `9dd75adb21b65b5b9679da26ac1764c6d862d22a68994864194a9e3e0ef0b8b6`). The EXE reports `ArrayReader 1.2.1 (2026-12-27) protocol 1.0`; ZIP has 337 entries, all CRC-checked; installer ProductVersion 1.2.1 and NotSigned.

### Not verified

Real L1 hardware, USB/UART transport, hot-plug, measurement accuracy and long-term stability; actual installer install/upgrade/uninstall or visually checking the additional-tasks page; real mixed-DPI displays; macOS/Linux/arm64; real HTTPS catalogue/certificate/redirect handling, production update sources/signing, an online update from an installed copy to 1.2.1, and component updates on hardware; multi-hour/day runs. Known open issues: H03, H04 (host), F06, F07 (firmware).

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
