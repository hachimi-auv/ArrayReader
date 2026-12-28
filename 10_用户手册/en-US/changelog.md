# ArrayReader update log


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