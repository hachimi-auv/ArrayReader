# ArrayReader update log


## 1.3.4 · launcher readiness / cancellation consistency / non-blocking notices (stable release) · 2027-01-01

This release adds Update & Interaction Fix 01 (A and reworks 02/03/04) on top of the published 1.3.3: concurrent-handoff and duplicate-exit protection, asynchronous launcher readiness confirmation with non-blocking reuse/preparing notices, cancellation consistency (independent cancel signal + launcher ack) and late-install protection, plus the status-bar task item, non-modal details and sidebar four-state fixes. **The 1.3.4 installer and portable ZIP are published as `host-v1.3.4`; the signed Stable catalog now lists and serves 1.3.4 (sequence 6, issued 2027-01-01T04:03:12Z, expires 2027-06-30T04:03:12Z), so online 1.3.4 updates are enabled**; real-package acceptance and the 1.3.3→1.3.4 online end-to-end flow remain pending.

### Fixes and improvements

- **Concurrent handoff / duplicate exit (A rework 02)**: one handoff task per plan; other windows only reuse/follow progress or fail explicitly, never start twice or exit falsely; active foreign, corrupt, uncertain or access-denied records keep protection with Re-check/View details; window exit and launch confirmation share one handoff entry and retain capture/recording/save/cancel protections.
- **Launcher readiness confirmation and pending state (A rework 03)**: the default real launch path confirms asynchronously; it never exits/closes before trusted same-task `waiting` (identity, token, original PID, launcher ownership, consistent lock/arguments); late readiness still closes exactly once; early failure, persistent no-state, cancel, old-token or contradictory records never authorise exit; about 3 s slow notice, about 60 s safe failure, window/workspace kept and retry available; the PowerShell launcher re-checks ownership and cancellation.
- **Non-blocking reuse/preparing notices (A rework 03)**: `reused`/`preparing` no longer show a `QMessageBox` warning or log ERROR; they use concise bilingual text in the existing bottom-bar task item and update details, non-modal, without stealing focus or covering content; genuine failures/unknown ownership still show the reason.
- **Cancellation consistency and late-install protection (A rework 04)**: each attempt has an independent cancel signal file and launcher acknowledgement (ack), independent of lock/state that may be held read-only; PowerShell re-checks cancellation/ownership at initialization, after verification, before and after waiting for the original process and before starting the installer; cancellation intent is separated from confirmed cancellation — before confirmation it never shows cancelled, allows no second task and does not exit; lock/state holds, permission failures, unreadable lock, late waiting, old-generation writeback, close during withdrawal, 63 s timeout and cancellation after installer start are handled safely; no force-kill, lock deletion or skipped verification; an already-started installer is never reported as stopped.
- **Verification**: the A rework 04 final regression passed all 15 steps with 16 checks true (14 cancellation cases including 4 real PowerShell + no-install C# stand-in cases; original handoff 12, barrier 14, window 7, confirm 13, core 10, legacy update UI 10, statusbar 7, background 12, repair05 5, sidebar 25, case10 20 runs, main acceptance 03/04/05); 1.3.4 packaging, self-checks and artifact verification are under `08_验证/待复验/发布1.3.4_取消一致性/host`.

### Boundaries

- 1.3.4 is published as `host-v1.3.4` but **not code-signed**; 1.3.3 and earlier artifacts are unchanged; the signed Stable catalog is now 1.3.4 (sequence 6, 2,621 bytes, SHA-256 `9baf9a74fd2fc677e5379630aad70e5c6a6436f351f34047cdd050ad1eca8f74`); online 1.3.4 updates are enabled, while real install/upgrade and the 1.3.3→1.3.4 online end-to-end flow are still unverified.
- No real installer/upgrade or real desktop/board acceptance was run; C#/Python stand-in boundaries and untested items are documented in the A rework 04 materials.

## 1.3.3 · installer boundary 01 fixes (stable release) · 2026-12-31

This release adds the installer boundary 01 targeted repair on top of the published 1.3.2: it fixes the Preparing-stage `Runtime error / Out Of Range` and hardens the running-instance query, session cleanup and exception blocking; source, isolated regression, a real Inno/Restart Manager query probe, local packaging and artifact verification are complete, without overwriting published 1.3.2 or earlier assets. The release was subsequently signed and published: the signed Stable catalog lists 1.3.3 (sequence 5, issued 2026-12-31T08:59:07Z, expires 2027-06-29T08:59:07Z), and the 1.3.3 installer and portable ZIP are published with online updates enabled.

### Fixes and improvements

- **Root cause of the Preparing-stage out-of-range error fixed**: `QueryTargetProcesses` declared `Needed`, `Have` and `I` as `UINT`; on an empty target `Needed=0` still ran `for I := 0 to Needed - 1`, causing unsigned underflow/out-of-range, and PIDs were copied using `Needed` instead of the actually filled `Have`. The Restart Manager UINT API parameters are kept; internal capacity and attempt count are separate, the index is a signed `Integer`, and only the actual filled `Have` is used on success; `Have=0` returns empty success without entering any loop.
- **Bounded retries and data validation**: reallocation happens only on `ERROR_MORE_DATA` using `Needed` for at most 8 attempts; `Needed=0`, `Needed>4096`, `Have>allocated capacity` and short records block as inconsistent data (error 13) before any file copy; retry exhaustion returns error 234.
- **Session ownership and call sites**: new `EndRmSession` ends the session and clears the handle first (even an exception from the end call never leaks it); `QueryTargetProcesses` ends the session on empty success/failure/exception/inconsistency/retry exhaustion and keeps it open only on non-empty success for the confirmed-legacy non-forced `RmShutdown`; every exit/retry/cancel path in `PrepareToInstall` closes it via `EndRmSession`; `TargetProcessCount`/`WaitTargetClear` are safe for zero after exit and report a negative result on failure rather than treating it as idle.
- **Exception blocking instead of swallowing**: query exceptions return `RM_QUERY_EXCEPTION_CODE=12200` and become bilingual blocking prompts `CloseCheckException`/`CloseCheckInconsistent`/`CloseCheckUnavailable`; `PrepareToInstall` adds outer guards around the initial query and close-protocol call, offering Retry/Cancel interactively and returning a blocking message silently. Exceptions are never treated as idle, the process check is never bypassed, no force-kill is used and the exit-auto-update switch is not involved; exact target, new protocol `waiting/exiting/declined`, per-PID, bounded waits, capture/recording protection, interactive consent, language and update-preference logic remain unchanged.
- **Verification**: 8 new regression cases plus existing installer-related suites pass 66/66, static checks pass 83/83, the full installer script passes isolated ISCC syntax compilation, and the real Inno Setup 6.7.3 + Restart Manager query probe reproduces `Out Of Range` on an empty target before the fix and reports `0/0/1/3` for empty/no-EXE/1/3 occupants after the fix, all `0` after normal exit. See `08_验证/待复验/安装器越界01/host` and `08_验证/待复验/发布1.3.3_安装器越界01/host`.

### Boundaries

- The real candidate package has not yet been run in an isolated user/VM to upgrade from 1.3.1 or 1.3.2 or to perform same-version repair; `/LOG`, keep/change preference effectiveness and before/after version evidence await candidate-package acceptance; real install/upgrade/uninstall was not run on a clean machine.
- The real Inno probe only verifies the query function and Restart Manager (minimal read-only probe with `InitializeSetup` returning `False`; no install, no real settings); 1.3.3 did not run real hardware/board or real online HTTPS update end-to-end; the built artifacts are unsigned.
- The published 1.3.2 installer, portable package and the then-signed Stable catalog (sequence 4) are unmodified; the signed Stable catalog was subsequently switched to 1.3.3 (sequence 5).

## 1.3.2 · workbench 01 lead-acceptance rework (stable release) · 2026-12-30

This release adds the workbench 01 lead-acceptance rework on top of the published 1.3.1: source, isolated verification, local packaging and artifact verification are complete; published 1.3.1 and earlier artifacts are preserved and not overwritten. The signed Stable catalog still lists the published 1.3.1 (sequence 3); 1.3.2 awaits offline signing by the maintainer (sequence 4) and asset-first publication before the catalog is switched; actual deployment and online-update status follow the release record.

### Fixes and improvements

- P0 mapping source unified: after profile apply, “resistances only” clear or wiring apply, START, recording and current-frame export use one effective mapping source; swapping profiles or reordering same-size mappings no longer reuses stale wiring; mismatches fail loudly without START/recording and roll back fully; the previous last frame keeps its original snapshot and replay stays independent.
- P1 nested wiring and wizard: choosing wiring or swiping inside a profile confirms only on an explicit “Use this wiring” with a valid draft (swipe also needs a checked candidate and explicit user confirmation); cancel, Esc, close, no click, no candidate or a cancelled parent returns None and leaves the board unchanged. The 9×9 subset wizard pre-fills the actual size and known/unknown channels; manual 9×9 wiring still works independently.
- Background update and strip: tier 3 “Download automatically, ask before installing” auto-downloads and verifies in the background after a normal cold-start check when network consent is given, source/trust is usable and the app is idle, then shows a non-modal bottom strip “Update downloaded: Install / Later / Open location”; Install enters only the existing confirmation, and tier-4 update-on-exit remains disabled. Manual Check now does not trigger a background download; while busy it only defers and never stops capture/recording.
- Line resistance and temporary tare: the real main window adds a “Line resistance and tare…” entry (Line resistance, R₀ baselines, Temporary tare tabs) with manual line-resistance rows, R₀ save/restore/delete, manual and current-frame temporary tare/undo, recording freeze and replay applying the frozen snapshot; compensation stays off, line resistance is recorded only and never deducted, and numeric CSV pressure columns keep the curve convention with an explicit export note.
- Key table and history isolation: English button copy `ui.board_raw.q_ok.en` unified to `OK`; legacy `repair03`/`repair02_extra` tests now default to temporary output so historical evidence is not rewritten; product behavior assertions were not relaxed.

### Boundaries

- No real install/upgrade/uninstall or candidate installer run on a clean machine; native wizard DPI, checkbox/keyboard, silent/cancel, legacy in-use and upgrade flows still need candidate verification.
- No real online-update end-to-end, mixed-DPI, hardware/USB-UART, real gestures, physical keyboard/mouse or macOS/Linux verification; unsigned and unpublished.
- 1.3.2 covers source, isolated regression, the lead-acceptance rework, local packaging and a real ISCC compile; real-installer withdrawal/new-round/concurrent cleanup, native dialog auto-dismiss and multi-monitor DPI, real-board capture/recording, and clean-machine install/upgrade/uninstall remain untested; line resistance/R₀/temporary tare use manual input and software simulation, and numeric CSV pressure columns keep the curve convention; online Stable catalog signing/publishing and the 1.3.1→1.3.2 end-to-end flow follow the formal release record; see `08_验证/待复验/发布1.3.2_主验收复修01/host/未测项.md`.

## 1.3.1 · field feedback 01 fixes (stable release) · 2026-12-29

This stable release incorporates field feedback 01 and reworks 01/02 on top of 1.3.0: source, isolated verification, local packaging and artifact verification are complete. The signed Stable update catalog must be signed offline by the maintainer and published assets-first before the catalog is switched; actual deployment and online-update status follow the release record. Published 1.3.0 and earlier artifacts are preserved and not overwritten.

### Fixes and improvements

- Installer: removed the “app constant was not initialized” error caused by expanding `{app}` before the directory was available; Welcome always shows with copy valid for fresh and upgrade installs; Install Options uses native independent checkboxes so the left side of the check glyph is not clipped; upgrade identity is frozen from the final folder before copying. Running instances in the target directory are handled before replacement: new-protocol instances stop/flush/ack safely and legacy ones use normal close/Restart Manager fallback, without force-killing or silent overwrite.
- Software updates: HTTPS is streamed chunk by chunk into a unique `.part` with live Connecting/Downloading/Verifying/Verified, progress bar, received/total bytes, percentage and speed; cancel, retry, cache re-verification and tamper disabling are supported. Every normal cold start checks once (replacing the old cross-launch 24-hour throttle) while keeping consent gates, in-process coalescing and skip semantics; startup discovery never opens dialogs or auto-downloads.
- Confirmation and exit: only a Windows installed build asks once in “Update is ready” after asset verification; Later can resume via Install now. With active captures/recordings the copy lists targets and stop/save consequences; on confirm, new actions are locked, target sessions stop, ACK/recording flush completes and theme/workspace/device selection are saved. An independent launcher waits for the original PID, re-checks SHA and starts the installer interactively; failures are visible, logged and leave a recovery path.
- Workbench: the top bar becomes a brand icon + File/Edit/View/Device/Simulation/Go/Help menus, command search, window-layout entries and real-capture protection. Theme entry moves to File → Preferences → Theme → Color Theme and the bottom-left settings menu; permanent theme buttons are removed from the top-right and status bar. A shared timeline below the data page and above the output panel/collapsed output bar (same upper splitter; the data page stretches while the timeline keeps its content height) covers real recording replay, live simulation and static examples, restores the previous board view on exit and leaves background capture/recording unaffected.
- Themes and tooltips: added Celadon, Dune, Glacier, Rosewood, Indigo, Pine, Ember and Polar for 14 built-in themes in total (Follow system is separate). The picker becomes a searchable grouped thumbnail panel with a workbench preview; hover/arrows/search only update the panel preview and an explicit Try on window temporarily applies the whole window. Confirming uses a fixed ~340 ms left-to-right reveal (no motion selector or replay); high contrast/reduced motion/first launch/restore are instant. Tooltips use one opaque high-contrast painted bubble, fixing transparent backgrounds and dark-on-dark text.

### Rework 01 (review-return revision)

- Exit protection: external close requests and in-app installation share firmware/target/save/pre-commit checks, covering firmware download, preparation, verification, write and installation plus actual tasks; the board set, connection generations, boot identities, sessions and recording identities are frozen before confirmation and rechecked after confirmation, before every STOP and during stop/save; a failed `QSettings.sync()` aborts while keeping the window open, without exiting or starting the installer.
- Wait protocol: a new client writes `waiting` immediately (per-PID and shared mirror); only after 8 seconds without a protocol ack may the installer confirm legacy from a file version `<=1.3.0`; unknown/newer versions abort safely. The bounded wait is 45 seconds, late acks are ignored, and only confirmed legacy gets a non-forced normal close after interactive consent; no force-killing; wrong-PID/stale/wrong-directory/nonce-mismatched acks are rejected.
- Layout and themes: the shared timeline moved below the data page and above the output panel/collapsed bar; the 520-width English overflow button is a 28×28 ellipsis clickable and keyboard-openable; preview embedded text is drawn only when complete with full tooltip/accessibility hints, and dynamic resizing no longer stops at 769; fixed an offscreen exit `0xC0000005` caused by an unparented `QProxyStyle`; the 14 themes, reveal, tooltips and per-startup check after consent are preserved.

### Rework 02 (second review-return revision)

- External close-request binding: on first accepting an installer close request, the app records the original identity (nonce, target directory, PIDs, `requested_utc`, etc.); a dedicated liveness check, separate from the first-acceptance 8-second limit and `waiting` dedupe, rechecks at confirmation return, before every STOP, during wait/save and before writing `exiting`. If the request is withdrawn, replaced, its target PIDs change or it no longer targets this instance, the old confirmation is dismissed automatically with a reason, locks are released, the window and still-running capture/recording are preserved, no stale `waiting`/`exiting`/`declined` ack is written, remaining targets are not stopped, stopped targets are not restarted, and the legacy close path is not used. A valid request can still be confirmed at 9 s and 30 s; confirmation/round timeouts and decline behavior are unchanged, and an invalid external request does not affect the in-app update installation.
- Installer cleanup: end, abort and retry cleanup is scoped to the current round's `nonce` (`CleanupCloseRound`), removing only this round's request, shared ack and target per-PID acks so an old cleanup cannot delete a new request/ack; the initial stale-residue cleanup before the request is written still has no round identity. Cross-process no-transaction residual windows (between the final check and STOP/writing `exiting`, non-atomic request writes, byte-identical same-round rewrites) are documented; no atomic guarantee is claimed.

### Boundaries

- No real install/upgrade/uninstall or candidate installer run on a clean machine; native wizard DPI, checkbox/keyboard, silent/cancel, legacy in-use and upgrade flows still need candidate verification.
- No real online-update end-to-end, mixed-DPI, hardware/USB-UART, physical keyboard/mouse or macOS/Linux verification; unsigned and unpublished.
- 1.3.1 covers source, isolated regression, local packaging and a real ISCC compile; real-installer withdrawal/new-round/concurrent cleanup, native dialog auto-dismiss and multi-monitor DPI, real-board capture/recording, and clean-machine install/upgrade/uninstall remain untested; online Stable catalog signing/publishing and the 1.3.0→1.3.1 end-to-end flow follow the formal release record; see `08_验证/待复验/发布1.3.1/host/未测项.md`.

## 1.3.0 · UI optimization 01/02/03 · 2026-12-28

New rounded workbench and installer wizard (offline verification version; firmware versioned independently). This release adds UI optimization 01/02/03 and the small-window fix on top of 1.2.2, using the new 1.3.0 version number while preserving 1.2.2 and earlier published assets.

### New and improved

- Workspace tabs: stable view IDs in a single-row rounded tab strip with click, drag reorder, pin, close, reopen-closed, overflow menu and right-click menu; switching tabs never switches boards, restarts capture or resends commands; Ctrl+Tab held-cycle/release semantics, Ctrl+W, Ctrl+Shift+T, keyboard focus and accessible descriptions.
- Rounded workbench and activity bar: when the sidebar is collapsed the rail becomes a separate rounded strip with a Devices restore entry; expanded it shares the outer rounded corner with the device tree; 44×43 hit targets, 44 pitch, 23 icons and frequency ordering; rounded central card and tabs, two-column welcome content, scrollable inspector, collapsible output and grouped status bar.
- Stop All: separate from Stop Current, snapshots stable device keys plus capture-session/start identities when the menu opens; new boards, board swaps, same-board new sessions, lost targets or report-only changes cancel with re-confirmation guidance; stopping/unconfirmed entries are report-only and excluded from the stoppable count; per-board results and real STOP commands are preserved and Stop Current stays independent.
- Bilingual top bar and narrow windows: allocates 520–1366 widths from actual fonts, icons and completed layout rectangles, prioritising source, target tail and Stop Current; search shrinks in stages, Theme/Help/Record/Start move into More as needed, and firmware keeps a short entry with full tooltip. English Commands and FWD/REV instrument wording are corrected; direction controls use Row TX / Col RX short labels with full tooltips.
- Small-window fix: during demo/playback with background capture, an overflowing full background label becomes `Stop #9191 (BG)` / `停止 #9191（后台）`, with full tooltip/accessibility meaning and unchanged STOP; at 520×360 (including expanded logs) the bad-pixel count gets a separate footer area, the matrix note moves into Details and tooltips, and the colour scale/units/range stay visible with the 520×360 minimum window preserved.
- Installer wizard: modern light bilingual wizard with rounded branded side/header images (seven DPI sizes, no baked text); fresh installs show Welcome and upgrades/repairs can return to the directory page; the options page reuses the native note and reflows by available height; the finish page replaces body text only on normal completion and preserves restart prompts; upgrade language, unchecked-by-default shortcut, silent/cancel and install-form semantics are retained.
- Version and packaging: application version, version info, build manifest and manuals move to 1.3.0; local portable folder/ZIP, installer, run guides, release notes and SHA256SUMS were built; source/stage/extracted EXE self-checks pass 10/10 in zh-CN and en-US; workspace/simulated UI/bilingual/theme/branding/software-update/extensions regressions pass.

### Boundaries

- The installer was compiled with Inno Setup 6 but real install/upgrade/uninstall was not executed on a clean machine; packages are unsigned; native wizard DPI/silent/cancel/long-path, real hardware/USB-UART, mixed-DPI, physical keyboard/mouse and macOS/Linux remain for real-machine acceptance.
- Software updates continue to use the existing software-only production key and live official Stable source; the locally signed Stable catalog still lists 1.2.2, so 1.3.0 online update prompts/downloads require the maintainer to sign and publish a new Stable catalog/attachments first.

## 1.2.2 · Software update entry · 2026-12-28

Software update entry and pre-release small fixes (offline verification version; firmware versioned independently). This release packages the software update entry, independent consent, official/custom sources, software-only trust, install-form asset selection and offline maintainer tooling, plus pre-release target applicability, reading position and Chinese menu-input fixes.

### New and fixed

- Always-visible bottom-bar software update entry with one shared dialog; official Stable/custom sources, restore official source and independent network consent; signed catalog/package, size/SHA-256 verification, verified download and open-folder (no automatic install).
- Software-only production trust now embeds one maintainer-exported public key, separate from firmware/component trust. The official Stable source is configured and marked live; Beta remains unopened.
- Installer/portable install-form selection chooses `setup.exe`/`.zip`; expired higher sequences never overwrite the last usable cache or advance last success; download state resets on source/channel/target/consent changes.
- Go-live preflight separates material consistency from declared target reachability; installer/portable check protocol, minimum OS and asset selection; first-release same-version still checks asset applicability.
- Software update notes/detail/warnings rewrite only when text changes, preserving scroll, selection and focus; maintainer menu first confirmation accepts y/yes/是 and n/no/否, Enter means no and invalid input re-asks.

### Boundaries

- Formal online updates still depend on signed catalog/attachments actually being published, anonymous readback and preflight; not code-signed, no real online-distribution or real install/upgrade test.
- No real board, USB/UART, mixed-DPI or macOS hardware validation; firmware version remains independent.

## 1.2.1 · Feedback-fix 01 · 2026-12-27

UI and simulation fixes (offline verification version; firmware is versioned independently). This release addresses issues reported after installing 1.2.0 and uses the new version number 1.2.1 so the published 1.2.0 assets are not overwritten.

### Fixes

- Simulated pressure now advances at a real-time rate: the 500 Hz reference phase step is preserved so different sample rates have the same phase at the same absolute time; lower sample rates show larger pressure differences between adjacent frames instead of depending on the frame index.
- Left-rail icons are recoloured from the theme text colour and stay visible in all six themes (light icons on dark themes).
- Top start/stop, record, theme, help and search buttons share the same height and padding; disabled controls use neutral fills and solid borders instead of dashed outlines.
- Combo boxes and numeric inputs use clearer borders with accent hover/focus; buttons, inputs and combos share consistent fonts and padding for a flatter, compact VS Code-like style.
- Installer additional tasks no longer inherit the previous selection (`UsePreviousTasks=no`), so the desktop-shortcut task is unchecked by default on every install/upgrade; the upgrade-only language-switch task also stays unchecked.

### Boundaries

- No real-board, real USB/UART, real mixed-DPI, macOS hardware or network-distribution validation; the installer was compiled and statically checked but install/upgrade/uninstall were not exercised; not code-signed.
- Firmware remains independently versioned; H03/H04 were not separately retested.


## 1.2.0 · Update/Extensions 05 · 2026-12-27

Update/Extensions with pre-release small fixes (offline verification version; firmware is versioned independently). This version uses a new number above the published 1.1.0 so published assets are not overwritten and installed copies/update checks can recognize the new version.

### New

- Software updates and component catalog/Extensions page: signed catalogs, channel and host/protocol/firmware compatibility, revocation knowledge (top-level revoked and item-level status=revoked), cache/sequence protection, catalog-vs-signed-package cross-check, component lock/confirm/rollback, discovery candidates and source draft/commit state.
- Bilingual Chinese/English Extensions page, software update dialog, command palette and offline help continue with six themes.

### Fixes

- When a staged version is revoked by a trusted catalog, list/detail/status-bar hints and the enable button prioritize revocation; the running version is not mislabeled as revoked.
- A checked catalog with no available components now says "Checked; no available components.", distinct from not checked, no source or request failure.
- If capture starts again after stopping without confirming, staged hints return to waiting; after the second stop they return to ready. Notice ownership stays with component identity and version, without overwriting other boards or recent independent status.

### Boundaries

- No real-board, real USB/UART, real mixed-DPI, macOS or network-distribution validation; the installer was compiled and statically checked but install/upgrade/uninstall were not exercised.
- Firmware remains independently versioned; H03/H04 were not separately retested.

## 1.0.0 · Double-ended 01 · 2026-12-26

The first universal host computer candidate (offline verification version).

### New

- Formal protocol stack: V1.0 byte stream parsing/encoding; INFO TLV (version tag1/2, temperature 0x20), GET_TEMP/TEMP; bidirectional draft START_DIR/0x10–0x13 (emulation only).
- Binary virtual board: L1/V1-mini (USB1/USB2 dual role, 12×12, 500 Hz P2, MCU junction temperature) and SIM bidirectional (2×3, 24×40, 32×32, 100×100).
- Multi-board/dual-port merging, connection generation, heartbeat PING, stop confirmation, data flow watchdog, status word.
- Recorder: original frame + index + temperature event stream + manifest, random positioning playback, point selection/matrix/temperature CSV export.
- Heat map, point selection trend, temperature trend, pressure calibration (CSV/XLSX, PCHIP/linear, uncalibrated), equipment health.
- Switchable themes (follow the system + graphite/paper white/light purple/deep sea/high contrast black/high contrast white), command panel, shortcut keys, responsive layout.
- Firmware Center: Signature directory/package (Ed25519), cache generation protection, version determination, compatibility check, download verification, simulated updater.- Offline help: F1, current page context, device right-click card, search, error code, support matrix, feedback template.
- Maintainer tools with isolated HTTPS test sources; self-check --self-check; packaged ArrayReader.exe (onedir).

### Clear boundaries

- There is no real board: the real serial port/USB driver, physical plugging, accuracy, and stability have not been tested and cannot be accepted as a real board.
- Currently all L1 real firmware writing is closed; only simulated updater walkthrough.
- Bidirectional is a draft: only used for simulation and playback, not sent to the real serial port.
- Automatic pressure compensation is disabled; temperature thresholds are only local prompts.

### reserve

- Unmodified 02_Communication and Protocol, 03_Board, historical releases and preview versions.

## Repair 02 · First round of independent acceptance repair (source code, not packaged)

- A01 port re-identification/restart: the old binding is released, the connection generation + guard is verified, and the failed port is restored after being consistent again.
- A02 demo/playback read-only context; background acquisition still retains stop entry with target.
- A03 has a unique name for the recording directory atom and refuses to be overwritten; A04 is bound to the calibration board and writes the recording snapshot.
- A05 START waits for ACK cancellation intention, STOP/PING ACK sid/seq/owner verification, disconnection cleanup, half-packet timeout recovery.
- A06 record count is changed to this recording window; CRC/length check is performed for reading/exporting; writing is threaded (slow disk is not blocked).
- A07 playback slider maps full duration at 0..100%; historical temperature comes from recording temp event stream and synchronizes playback time.
- A08 allows automatic asynchronous checking of the directory after connecting the board when connected to the Internet; click the small words to enter the firmware center.
- A09 Displays the signature version directory even if there is no device; asynchronous download signature verification background; source cleanup checking; SemVer sorting; ROM spelling.- The A10 boot logo is separate from the bootloader version; the processor/scheme is taken from the board file, and the unknown is not based on compatibility; filtering recommendations and downloads are withdrawn.
- A11 light bottom bar button contrast, temperature legend overlap, narrow screen top bar current version entry.

## Repair 03 · Double-ended retest 02 two items on the host computer (source code, not packaged)

- H01 Temperature expiration retains the last valid value and age: increase the last valid cache according to the TempState of board/boot/source;
  The health page and the bottom bar are grayed out with "Expired · Last xx °C · n seconds ago", no history, no numbers; disconnection is displayed as offline; changing the board/restarting will clear it.
  Repeated expired samples will not be young; expired resurrections with sample_us will be rejected; delta32 true wraparound new samples will be accepted normally;
  Record retention status=6, value=null, historical playback is still based on recording time.
- H02 Capability Tip: The upper limit of INFO is renamed as "the upper limit of the port's current declaration"; the status bar distinguishes requests/ACK confirmations/effective frame reception/interface drawing;
  The mode drop-down menu enables or disables according to the capability table of the current device/port/direction. The mode to be collected in the bottom column follows the current selection.
