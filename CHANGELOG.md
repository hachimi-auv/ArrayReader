# Changelog

English · [简体中文](CHANGELOG.zh-CN.md)

## 1.3.2 · 2026-12-30

Windows x64 workbench 01 release (board centre, sensor library and profiles, wiring mapping and wizard, custom whole-frame rate, CSV export, small-array views and tutorial, plus the lead-acceptance rework). The desktop app uses 1.3.2; the L1 V1-mini firmware remains the independently versioned 1.0.1 candidate. Protocol 1.0, the recording format, firmware update state machine, component catalog rules and firmware/component trust scopes are unchanged. Published 1.3.1 and earlier releases and assets are unchanged. The signed Stable catalog now lists 1.3.2 (sequence 4, issued 2026-12-29T17:34:23Z, expires 2027-06-27T17:34:23Z).

### Added and fixed

- **Workbench 01 feature set**: a board centre for selecting and explicitly starting simulated boards; a sensor library and reusable sensor profiles that load wiring, curve version and resistance settings together; manual port-wiring mapping with optional swipe-assisted recognition; a custom whole-frame rate editor; a CSV export wizard with streamed output for long recordings; 9×9 small-array views on the 12×12 board with confirmed-unused channels; an in-app tutorial; and matching Chinese/English manuals for these workflows.
- **Mapping source unified (P0)**: after applying or clearing a profile, changing wiring, recording and current-frame export use one effective mapping. Choosing another profile or reordering same-size mappings no longer reuses stale wiring; mismatches fail explicitly without starting capture/recording, and failures roll back completely. The previous last frame keeps its original snapshot and replay stays independent.
- **Nested wiring and 9×9 wizard (P1)**: choosing wiring or swiping inside a profile returns a result only after an explicit “Use this wiring” on a valid draft (a swipe candidate also needs a checked candidate and user confirmation). Cancel, Esc, close, no click, no candidate or a cancelled parent leaves the board unchanged. The 9×9 subset wizard pre-fills the actual size and known/unknown channels; manual 9×9 wiring remains available independently.
- **Background update download and non-modal strip**: update tier 3 (“Download automatically, ask before installing”) downloads and verifies in the background after a normal cold-start check when online checks are authorised, the source/trust are usable and the app is idle. When finished, a non-modal strip offers Install / Later / Open location without stealing focus or stopping capture/recording. Install still enters the existing confirmation; tier 4 (install on exit) remains disabled, and “Check now” does not start a background download.
- **Line resistance, R₀ and temporary tare**: the main window adds “Line resistance and tare…” with Line resistance, R₀ baselines and Temporary tare tabs: per-row values, save/restore/delete baselines, manual/current-frame tare and undo, recording freeze and replay from the frozen snapshot. Compensation stays off; line resistance is recorded only and not deducted; numeric CSV pressure columns keep the curve convention and carry an export note.
- **Bilingual and version updates**: fixed 5 labels that remained Chinese after switching to English in the sensor-library view, rate editor and recording strip. Application version, build metadata, manuals and changelogs move to 1.3.2 (build date 2026-12-30); 1.3.1 and earlier release assets remain available. 1.3.2 is unsigned.

### Verification

- After packaging, 22 targeted regression suites passed: 358/358 countable cases, including installer source/state/wait/cleanup checks, bilingual/validator suites, workbench rail/sensor-library/rate/recording/tutorial/profile/small-array suites, and focused P0/P1/05/12 integration checks. The full workbench 01 lead-acceptance rework regression was completed before packaging; the packaging round did not rerun the older 56-file release matrix.
- Static and resource checks: 4,092 bilingual resource keys; 17 help entries with 17 English help pages; installer static checks 78/78; self-check 10/10 in Chinese and 10/10 in English at source, stage and extracted-package levels (six runs). The bilingual comment audit did not fully pass: 2,714/2,718 docstrings and 2,340/3,665 comment blocks are bilingual (1,325 English-only comments and 4 single-language docstrings from workbench 01 additions); this is a documented quality gap with no runtime effect, and product assertions were not relaxed.
- Package 1.3.2: installer 54,782,797 bytes (SHA-256 `654c9c9fbc98b5c3914c9cd02732969ab634e145f92d887c0fbb6a205c365a9d`), portable ZIP 78,032,692 bytes (SHA-256 `80bcbd89ffdd40b99bdad3f270313f88648c23345888c07066c0b09e42ed667f`), package EXE 8,955,448 bytes (SHA-256 `6e6bdb8789347e6628375b60780ae0dcf5c19392e792363cec6e012f4114ab27`). The EXE reports `ArrayReader 1.3.2 (2026-12-30) protocol 1.0`; FileVersion 1.3.2.0; installer ProductVersion 1.3.2 and NotSigned. ZIP has 375 files/entries, all CRC-checked and using the `ArrayReader-1.3.2-win-x64/` prefix; stage and extracted bytes match. Packaging-side release verification passed 52 checks; the 1.3.1 and earlier release folders (2,607 files) are byte-identical. Independent checks confirmed the installer/ZIP/EXE SHA-256 values, `SHA256SUMS.txt` 7/7, ZIP CRC/payload equality and the 2,607 unchanged files.
- Release verification: both host-v1.3.2 attachments were anonymously downloaded with matching size and SHA-256; the signed Stable catalog (sequence 4, 2,521 bytes, SHA-256 `03d55ea53b5cacb34e6b5bb8d4e1a0244bef51aa00a0f96a3124ed833cab066b`) was anonymously read back byte-identically and verified with the production key; formal preflight for a declared 1.3.1 target passed 72/72 checks for the installer and portable forms. The installed-client prompt/download was not exercised.

### Not verified

Real L1 hardware, USB/UART transport, physical hot-plug, measurement accuracy and long-term stability; actual installer install/upgrade/uninstall or SmartScreen behaviour; native wizard DPI, long paths, keyboard/silent/cancel/uninstall and first-run language; real Restart Manager, multi-instance/multi-user close handshakes and further residual file-protocol race windows; real mixed-DPI displays; macOS/Linux/arm64; real HTTPS catalogue redirect/certificate edge cases; an installed 1.3.1 client discovering and downloading 1.3.2 through the official Stable catalog end to end (and a 1.3.2 client not offering another update); real-device/user-interface integration of the workbench 01 round, including real swipe gestures and physical line-resistance/R₀/tare semantics (compensation remains off); component updates on hardware; multi-hour/day runs; and the historical external C shared-fixture suite was not rerun in this round. Previously recorded open issues H03, H04 (host) and F06, F07 (firmware) were not separately retested in this round.

## 1.3.1 · 2026-12-29

Windows x64 field-feedback fix release (1.3.0 field feedback 01 plus reworks 01/02). The desktop app uses 1.3.1; the L1 V1-mini firmware remains the independently versioned 1.0.1 candidate. Protocol 1.0, the recording format, firmware update state machine, component catalog rules and firmware/component trust scopes are unchanged. Published 1.3.0 and earlier releases and assets are unchanged.

### Added and fixed

- **Installer and running-instance handoff**: fixed the internal error from expanding `{app}` before the directory is available; Welcome always shows with copy valid for fresh and upgrade installs; install options use native independent checkboxes with DPI-safe layout; upgrade identity is frozen before copying. Before replacing files, running instances in the same user and target folder are identified. New-protocol clients use the close request/ack handshake (`waiting`/`exiting`/`declined`, per-PID preference, bounded 45-second wait, legacy confirmation after 8 seconds only via the target EXE version `<=1.3.0`, `UNCONFIRMED` safe abort for unknown/newer versions, non-forced Restart Manager, no force-kill), and end/abort/retry cleanup is scoped to the current round `nonce`.
- **Round-bound external close requests (Rework 02)**: first acceptance records the original request identity (nonce, target folder, PID list, `requested_utc`, etc.). A dedicated liveness check (not reusing the first-acceptance 8-second limit or `waiting` dedupe) rechecks at confirmation return, before every STOP, during wait/save and before writing `exiting`. If the request is withdrawn, replaced, its target PIDs change or it no longer targets this instance, the old confirmation is invalidated with a visible reason: locks are released, the window and running capture/recording are preserved, no stale `waiting`/`exiting`/`declined` ack is written, remaining targets are not stopped, stopped targets are not restarted and the legacy close path is not used. A valid request can still be confirmed at 9 s and 30 s; an invalid external request does not affect in-app update installation.
- **Exit protection and update confirmation**: external close requests and in-app installation share firmware/target/save/pre-commit checks covering firmware download, preparation, verification, write, installation and actual tasks. The board set, connection generations, boot identities, sessions and recording identities are frozen before confirmation and rechecked after confirmation and during stop/wait/save. Active capture/recording is listed with consequences in the confirmation body; a failed `QSettings.sync()` aborts while keeping the window open. An independent launcher waits for the original PID to exit, re-checks the installer SHA and starts it interactively; failures are visible and leave a manual path.
- **Software update download and checks**: HTTPS responses are streamed into a unique `.part` with live connecting/downloading/verifying/verified status, progress, received/total bytes, percentage and speed; cancel, retry, cache verification and tamper disabling are supported. Normal cold starts check once, keeping consent gates, coalescing and skip semantics; startup discovery never opens dialogs or auto-downloads. Stable excludes pre-releases/Beta; unopened Beta never falls back to Stable.
- **Workbench, themes and tooltips**: the top bar becomes brand icon + File/Edit/View/Device/Simulation/Go/Help menus, command search, window-layout entries and real-capture protection; theme entry moves to File → Preferences → Theme and the bottom-left settings gear. Added 8 themes (14 built-in total), a searchable grouped thumbnail picker, explicit whole-window try-on and fixed reveal; the shared timeline sits below the data page and above the output/collapsed bar; the 520–1366 top bar is allocated from measured rectangles, with a clickable/keyboard-open 28×28 ellipsis in English; tooltips use one opaque high-contrast painted bubble.
- **Version, migration and catalog status**: application version, `version_info`, build manifest, source READMEs, Chinese/English manuals and changelogs move to 1.3.1; the installer keeps its AppId, per-user install, uninstall and language/shortcut semantics. 1.3.1 is the first public build with the new close request/ack protocol; 1.3.0 and earlier remain legacy (legacy ceiling stays 1.3.0). When upgrading from a running 1.3.0 or earlier instance, save captures/recordings and exit manually before running the installer; interactive Setup retains the legacy save warning/cancel and non-forced Restart Manager consent path, and upgrades from 1.3.1 onward use the new protocol. The signed Stable catalog now lists 1.3.1 (sequence 3, issued 2026-12-29, expires 2027-06-27); installed 1.3.0 clients can use Software Updates after enabling online checks. 1.3.1 is unsigned.

### Verification

- All 56 test files passed: 345/345 known countable cases, plus 7 tests verified by exit status, result files or logs, including the 60-second dual-board soak. All 288 offscreen geometry rows across 8 processes passed; installer source/state/wait/cleanup checks 37/37.
- New or updated workbench, installer handoff, update download/startup, themes/picker, exit-protection and round-bound-close-request suites passed. Static audits: 1,212 docstrings and 1,168 comment blocks; 1,659 bilingual resource keys (1,233 used) and 10 help-page pairs; installer static checks 66/66; self-check 10/10 in zh-CN and 10/10 in en-US.
- Package 1.3.1: installer 52,718,432 bytes (SHA-256 `47583ea42e990861c85da82a8ac297cf3f29e7cfcdfeecbfdb982b455d67ec12`), portable ZIP 75,829,942 bytes (SHA-256 `e9e613cf579f5f7b63e9079eb04fa14212182fd8c139d294572c409107ff8673`), package EXE 7,044,159 bytes (SHA-256 `b58cfc1590210fa465f70d56c07239fae5ab5ccb84feefb711f91e8b4f3e6e11`). Extracted EXE reports `ArrayReader 1.3.1 (2026-12-29) protocol 1.0`; ZIP has 347 entries, all CRC-checked; installer ProductVersion 1.3.1 and NotSigned; release verification passed 52 checks and old 1.3.0 and earlier release files (2,253) were unchanged.
- Release: both host-v1.3.1 attachments were anonymously downloaded with matching size and SHA-256; the signed Stable catalog (sequence 3, 2,253 bytes, SHA-256 `c866bd6c43699fd376865e044222354f0d653329c0f29a879a0666eeaa73dfde`) was anonymously read back byte-identically and verified; formal preflight for a declared 1.3.0 target passed 72/72 checks for the installer and portable forms. The installed-client prompt and download were not exercised.

### Not verified

Real L1 hardware, USB/UART transport, physical hot-plug, measurement accuracy and long-term stability; actual installer install/upgrade/uninstall or SmartScreen behaviour; native wizard DPI, long paths, keyboard/silent/cancel/uninstall and first-run language; real Restart Manager, multi-instance/multi-user close handshakes and further residual file-protocol race windows; real mixed-DPI displays; macOS/Linux/arm64; real HTTPS catalogue redirect/certificate edge cases; an installed 1.3.0 client discovering and downloading 1.3.1 through the official Stable catalog end to end; component updates on hardware; multi-hour/day runs; and the historical external C shared-fixture suite was not rerun in this round. Previously recorded open issues H03, H04 (host) and F06, F07 (firmware) were not separately retested in this round.

## 1.3.0 · 2026-12-28

Windows x64 UI optimization release. The desktop app uses 1.3.0; the L1 V1-mini firmware remains the independently versioned 1.0.1 candidate. Protocol 1.0, the recording format, firmware update state machine, component catalog rules and firmware/component trust scopes are unchanged. Published 1.2.2 and earlier releases and assets are unchanged.

### Added

- **Rounded workbench and VS Code-style tabs**: stable view IDs in a single rounded tab row with drag reorder, pin, close, reopen recently closed, overflow and context menus. Switching tabs never switches boards, restarts capture or resends commands; Ctrl+Tab / Ctrl+Shift+Tab cycle while Ctrl is held and end on release or focus loss, retaining Ctrl+W, Ctrl+Shift+T and accessible tab focus.
- **Rounded activity bar and two-state device sidebar**: frequency-ordered rail with 44×43 hit targets, 44 px pitch, 23 px icons, 32×32 rounded hover background and an accent selection line; the collapsed rail is a separate rounded strip with a Devices restore entry, while the expanded rail shares its outer rounded region with the device tree. Central cards, tabs, the two-column welcome page, scrollable inspector, collapsible output and grouped status bar are rounded.
- **Multi-board Stop All**: separate from Stop Current; opening the menu snapshots stable device keys plus capture-session/this-start identities, and the menu and action share the list, revalidated before acting. New boards, same-count swaps, same-board new sessions, lost targets or report-only changes cancel the action, record before/after lists and ask for re-confirmation, never sending STOP to newly appeared targets. Stopping/unconfirmed entries are report-only, Stop Current remains independent, independent recordings continue, and replay/idle boards receive no command.
- **Bilingual top bar and narrow windows**: widths 520–1366 are allocated from actual fonts, icons, margins and final layout rectangles; source, target tail and Stop Current keep priority, search shrinks in stages and Theme/Help/Record/Start move into More as needed, while firmware keeps a short entry and full tooltip. English `Commands` and `FWD`/`REV` instrument wording is corrected; direction controls use `Row TX / Col RX` and `Col TX / Row RX` short labels with full direction tooltips.
- **Reworked installer wizard**: modern light bilingual wizard with rounded branded side and header images in seven DPI sizes and no baked text. Fresh installs show Welcome; upgrades/repairs can return to the directory page with the previous location prefilled. The options page reuses the native top note and reflows by available height; the finish page replaces body text only on normal completion and preserves restart prompts. Upgrade language, the unchecked-by-default shortcut, silent/cancel and install-form semantics are retained.

### Changed and fixed

- **Small-window fixes**: during demo/record playback with background capture, Stop switches to `Stop #9191 (BG)` / `停止 #9191（后台）` only when the measured full background label does not fit, retaining Stop, the full target tail, background marker, full tooltip/accessibility meaning and the same STOP. At 520×360 (including expanded logs), the bad-pixel count has its own footer and the matrix size/direction/source note moves into Details and tooltips, leaving colour scale, units and range visible with the 520×360 minimum preserved.
- App/version metadata, version_info, build manifest, source READMEs, Chinese/English manuals and changelogs move to 1.3.0; installer AppId, per-user install, unchecked-by-default shortcut, upgrade language, silent/cancel and uninstall semantics remain.
- Users of 1.2.1 or earlier update manually once from the 1.3.0 package; installed 1.2.2 can use Software Updates with the official Stable catalog, which now offers 1.3.0 (sequence 2, issued 2026-12-28, expires 2027-06-26). 1.3.0 is unsigned.

### Verification

- Complete host suite: 31 test files and 218/218 countable cases; terms check passed, 60-second dual-board soak passed, and 288/288 offscreen geometry combinations passed. New UI suites: workspace 9/9, UI02 rework 4/4, UI03 rework 5/5, small-window 3/3 and simulated UI 3/3; installer state/source UI01 4/4 and 4/4, UI02 3/3 and 3/3; installer static 48/48.
- Bilingual, branding, software-update entry 01/02/03 and update/extensions 01–04 suites passed. Shared contract suite 65/65 (software 29, component 22, update service 12, firmware 2) plus 2 additional checks; 1,354 bilingual resource keys (1,050 used) and 10 help-page pairs; 668 docstrings and 790 comment blocks; self-check 10/10 in zh-CN and 10/10 in en-US.
- Package 1.3.0: installer 52,402,080 bytes (SHA-256 `d597af47d13b88c1b5ff367cc63288e710ff9591e2480e0766eabc9f991fc7d3`), portable ZIP 75,503,112 bytes (SHA-256 `68f3da4e92dc3741a61244eb3eb06810cedc035fe8816f5d9cebff9621ca42ed`), package EXE 6,764,777 bytes (SHA-256 `19e082e9353f03b1034240ba3a0917b67d07cd31a76e6ecb3ad5e89c9b22fd47`). Extracted EXE reports `ArrayReader 1.3.0 (2026-12-28) protocol 1.0`; ZIP has 339 entries, all CRC-checked; installer ProductVersion 1.3.0 and NotSigned.
- Release: both host-v1.3.0 attachments were anonymously downloaded with matching size and SHA-256; the signed Stable catalog (sequence 2, 1,985 bytes, SHA-256 `a45da3165f927e68d857ca90228e7cfde9fc2735e6ce4cf54d34af1d9488fbbe`) was read back anonymously byte-identically and verified, and formal preflight for a declared 1.2.2 target passed 72/72 checks for the installer and portable forms. The installed-client prompt and download were not exercised.

### Not verified

Real L1 hardware, USB/UART transport, physical hot-plug, measurement accuracy and long-term stability; actual installer install/upgrade/uninstall, SmartScreen behaviour and the reworked wizard at different DPIs, long text, silent/cancel/uninstall and first-run language on real systems; real mixed-DPI displays; macOS/Linux/arm64; real HTTPS catalogue redirect/certificate edge cases; an installed 1.2.2 client discovering and downloading 1.3.0 through the official Stable catalog end to end; component updates on hardware; multi-hour/day runs. Known open issues: H03, H04 (host), F06, F07 (firmware).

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
