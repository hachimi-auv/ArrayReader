# ArrayReader Web User Guide (English)

This guide explains how to use the web workbench for simulator acquisition, samples and wiring, compatibility checks, recording and replay, CSV export, backup and offline use. ArrayReader Web is a static, local-first browser workbench that shares protocol and data formats with the ArrayReader desktop application (desktop reference baseline 1.3.2). **This is a local build and local preview; it is not yet publicly released and no online URL is offered.** Read section 13, “Real devices and known limits”, before trying real hardware. For the feature overview, build and test details, see [README](../README.md).

Third-party dependencies, licences and brand provenance are documented in [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md) and [LICENSE-Inter.txt](../LICENSE-Inter.txt): Inter is OFL-1.1, uPlot/fflate/Vue are MIT, and the SMIL/ArrayReader brand images and themes come from the same project's desktop repository — confirm brand permission or replace them before public redistribution; this web project declares no new repository-wide open-source licence.

## 1. First use

1. **Run locally**: from `web/` in the repository root, run `npm ci`, `npm run build`, `npm run preview`, then open http://127.0.0.1:4173/ArrayReader/ in desktop Chrome or Edge. For development, run `npm run dev` and open http://127.0.0.1:5173/. No online hosting address is currently offered.
2. The Welcome page shows a first-use prompt: choose **Tutorial** or **Skip tutorial, start directly**. The tutorial can be replayed from Help → Tutorial or F1.
3. The tutorial and read-only demo are in-memory only: they never access a serial port, write library profiles, or create formal records.
4. If you are unsure what the current environment supports, open Help → **Browser & device capabilities…** (section 10). It only probes APIs and never requests ports or files, or connects devices.

## 2. Simulator loop (9×9 → 86 columns)

1. On the Welcome page click **Choose a board simulator…**, or use Sidebar → **Add simulator** and select L1 (12×12) or SIM 32×32.
2. The board handshakes to **Idle** automatically. Simulators never auto-start acquisition or auto-record. First use opens **Confirm mapping source**: Manual wiring / Load preset / Board-only resistance. Cancel leaves the board unconfirmed (Start stays disabled).
3. In Sidebar → Sensor choose **S04 · synthetic 9×9 subset**: its own declared combo supplies the complete wiring and binds directly (S[1,1] = board R5/C9, 9×9, 81/81 points). If a sample declares **multiple compatible combos** (e.g. built-in S03, imported Two.json / Swapped.json), a compact **Choose wiring combo** dialog opens first: each card shows combo name/ID, adapter, curve revision, unused rows/columns, sample-coordinate differences, plus allowed board models, current board and disposition (see section 9 for allowed / needs-review / blocked); you can inspect a preview (diff lines and full row/column maps) before confirming or cancelling. Samples with no declared wiring (blank 9×9, 12×12 S01, resistance-only S02) are never auto-bound by size; selecting one offers the mapping-source choices again.
4. In acquisition settings confirm mode P2, direction FWD and frame rate (default 123.456 Hz for the L1 simulator). Click **Start acquisition**; the status bar shows acquiring, session id, and requested/ACK/actual/draw rates.
5. **Record** writes a browser-local draft; the status bar shows recording duration and frames. **Stop recording** ends only the recording; acquisition continues.
6. The end-of-recording dialog offers Save recording / Later / Discard draft / Export CSV. Save recording asks for a name and notes.

## 3. Swapping samples, frozen mappings, fixed install and reconnect

- Switching the sample in the sidebar while acquiring does not stop acquisition; the sidebar and heat map show **Pending; takes effect at next start**, and frames already received keep the old frozen mapping. Stop and start to activate the new binding.
- Only a declared combo (complete row/column arrays in the sample), a preset you load and confirm in the wiring editor, or manual editing can become an effective binding; array size never implies wiring. 12×12 S01 has no declared combo: select Load preset in the mapping-source prompt, choose identity 12×12 in the wiring editor, preview, Apply to board and confirm. A custom 9×9 sample can use the `subset9x9` preset.
- **Draft target vs effective binding**: the wiring page has a separate **Draft target sample** selector. A new target starts with a blank draft (no implicit subset9x9 prefill). Loading a preset or editing lines changes only the draft; **Apply to board** plus confirmation replaces the effective binding. Cancel draft, navigating away or cancelling the mapping-source prompt keep the old effective binding and active session. Wiring can be entered from the unbound/unconfirmed state too.
- **Board-only resistance**: choose it in the mapping-source prompt or reconnect prompt, or use the unbound state action (**Unbind / Unbound · resistance only**). It clears the sample binding, sample coordinates, pressure and subset CSV, and the next START acquires all 12×12 = 144 points in board coordinates (149-column CSV). If switched while acquiring, the old last frame remains displayed under the old snapshot and is marked pending; current-frame export is blocked with an explicit mismatch message until you restart acquisition or export an old record.
- **Start / recording / rate guards**: unconfirmed mapping source, sample-vs-mapping size mismatch, or a missing/changed library revision/combo blocks Start with a reason. Recording is blocked when the active session still uses an older mapping than the current configuration (pending swap/raw); rate changes during that pending mismatch are blocked too (stop and restart first). Current-frame export is blocked when the displayed frame's configuration differs from the current binding. Old records and their exports keep their frozen snapshots.
- Historical records and replay opened in Records & replay use the sample, curve and wiring snapshot captured at recording time; they do not follow today's library changes.
- 9×9 subset: a full raw frame still contains the 12×12 board's 144 points (protocol/recordings stay raw); the heat map and CSV default to the 81 logical points (86 columns). A 12×12 sample yields 144 points (149 columns). After reversing S04 rows, S[1,1] points to board R8/C9 (D1→S3); A09.json's declared combo likewise has S[1,1] = R8/C9 and can be cross-checked in the inspector, current-frame CSV and old-record replay/export.
- **Multi-combo selection**: only compatible declared combos are candidates (revision exists, mapping complete, geometry matches, not marked incomplete). The app never picks the first array element and never invents wiring. Zero compatible combos keep the manual/preset/board-only routes; one compatible combo keeps the original simple flow; multiple combos require an explicit choice when there is no verified selection. Cancel/close changes neither the current binding, fixed records nor the active session; before confirmation no candidate is activated, no fixed record is written, no sample data is acquired or exported using it. The active session keeps its old snapshot; a confirmed new binding shows **Pending; takes effect at next start**. After applying you can switch deliberately via **Change combo…** in the sidebar or sensor library. If a fixed/last record's combo is missing or its revision/combo content changed, it requires review instead of being auto-applied. Across Two.json and Swapped.json (identical except combos array order), the same named/ID combo gives the same result: 测试组合 → S[1,1] = R8/C9; 第二种接线 → S[1,1] = R5/C9.
- **Fixed install (v2)**: stores the complete immutable binding (sample, stable combo_id, revision/combo fingerprints and content, geometry, full row/col arrays including nulls, mapping version, board full UID/model/hardware+firmware version/geometry, whole-binding fingerprint); it never stores the combo's array index. Same-page remove/re-add or reload reconnect restores only when the full UID and hardware identity match, the recipe is still valid and the board is idle; it never auto-starts, writes the board or records. Legacy v1 recipes, missing/changed revisions or combos, altered line arrays, or corrupted/unreadable storage are never auto-applied: the UI marks “Fixed install needs review” and disables Keep and explains why. If persisting a fixed update fails, the UI reports it and turns fixed install off instead of claiming a stale recipe. Turning fixed install off revokes the recipe but keeps the last-confirmed binding for reconnect Keep; unbind, board-only resistance, Change, or deleting a bound sample revokes both. Boards without a complete trusted UID cannot enable fixed install.
- **Reconnect Keep / Change / Board-only resistance**: shown when a board with the same UID connects and no valid fixed recipe was auto-restored. Keep re-validates the last binding against the current library (revision/combo/geometry still equivalent) and restores the full line order without auto-START; if equivalence cannot be proven, Keep is disabled with the reason (legacy record, missing/changed revision, missing/changed combo, missing sample, corrupted storage, fingerprint mismatch). Change clears old fixed/last links and opens the sample library; Board-only resistance enters raw mode; Cancel keeps the records for the next reconnect (Start stays blocked until confirmed).
- **Simulator identity and demo isolation**: same-model instances receive a complete UID preferring idle existing fixed/recent records; active UIDs are never reused. Removing a board and adding another never reuses an active instance's UID/key and never inherits its fixed binding. The dual-board demo uses ephemeral `DEMO-*` identities that neither write nor revoke normal fixed installs/recent wirings and never modify user samples; on exit or reload, normal boards restore from their original fixed/recent records and stay idle.

## 4. Heat map, inspector, timeline

- Toolbar: sensor vs board raw coordinates, log/linear Ω, lock range, rotate/mirror, inspector toggle, stop-all-simulators.
- Click a cell for raw code, sample/board R/C, pressure (with a curve), quality code and session/sequence; the right side plots the selected point with uPlot. Hover details are positioned against the viewport, flip vertically/horizontally and avoid the stop button, so they are not clipped at 520×360 in Chinese/English at 150% font size.
- The timeline shows elapsed time and a bounded buffer in real time; it never invents a completion percentage. Continuous acquisition shows only the buffer and never passes unrecorded cache off as a full timeline.
- **Pause view** freezes only the display, not acquisition/recording. Resuming live display does not replay stale backlog.

## 5. CSV export and where files go

Entry points: File → Export current data; Records & replay → Export CSV; Stop-recording dialog → Export CSV. One wizard serves all.

1. **Source**: current-frame deep snapshot (copied and frozen when entering; **Refreeze** to capture another; frame index stays the original session index) or a whole recording/draft (a stopped draft can be exported without saving it as a record).
2. **Content**: full array (default ohm wide table) / selected points / temperature event stream; wide or long; sensor or board raw coordinates (all channels kept, including unconnected).
3. **Range**: whole record, start/end original frame index, last N seconds; optional every N-th frame. Original frame_index values are never renumbered and never zero-padded; seq keeps board-side gaps.
4. **Fields**: resistance Ω, pressure kPa (requires a curve), raw R16 code, quality enum, unwrapped device time (32-bit wrap). Default wide column counts: 9×9 = 86, 12×12 = 149, 32×32 = 1029; never truncated (ultra-wide tables follow core split/warning rules).
5. **Name & volumes**: editable name; paths and illegal characters stripped. Desktop policy splits at 256 MiB or 1,000,000 data rows, whichever comes first; browser-download mode splits at 32 MiB or 1,000,000 rows. A single volume triggers one real download; multiple volumes provide per-volume links and a manifest link but never auto-trigger many downloads.
6. **Save methods**:
   - **Save as CSV… (File System Access)**: shown only in supported Chrome/Edge over HTTPS/localhost. Clicking opens the system picker; only after a successful close does the UI show **Saved <file>**. Cancelling never silently falls back to a browser download. Single-file mode writes only the CSV; metadata stays in the result (no sibling JSON). Multi-volume single-file FSA is refused with an explanation; use browser download (directory mode is not wired into the UI in this build).
   - **Start export and download**: generates a UTF-8 BOM + CRLF CSV and a metadata.json link, and triggers one CSV download. **Files land in the browser's download folder** (Chrome's default Downloads folder or wherever your browser settings put them; if “Ask where to save” is enabled, the browser prompts). The page cannot know the final path and therefore only says “Download initiated — check your browser downloads”, never claiming a directory. If you do not see the files, check the download list or click the result links again (links remain until you leave the page or start a new export).
   - **Volumes and performance notes**: browser-download mode allows up to 32 MiB (or 1,000,000 rows) per volume. A full 9×9, 86-column export of about 300k frames is about 179 MiB and splits into 6 volumes + manifest: the result area states “Volumes generated. Click each volume to download (multiple downloads are not triggered automatically).” Choosing the single-file download for about 179 MiB shows an in-memory warning (the browser assembles the whole file in memory; low-memory devices may stall or fail); prefer split volumes or **Save as CSV…** (streams to disk where supported). The bottom progress bar can cancel an export; cancelling leaves no links and triggers no download; retry regenerates complete files.
7. **Draft vs record vs download**: exporting never publishes a draft, never adds a recent record, and never affects acquisition/replay. The manifest records fields, units, time definitions, frozen mapping, calibration snapshot, chunk boundaries and the CSV SHA-256.
8. Previews omit the BOM; actual files start with BOM. Files use commas and CRLF; headers are fixed English regardless of UI language.
9. **Directory mode**: the unified CSV core supports directory multi-volume writing and a manifest written last, but this version's Web UI does not provide a directory-picker entry. The Browser & device capabilities window shows the directory-picker capability separately (`showDirectoryPicker`); Available there only means a directory request may be made, not that CSV will write to a directory (see section 10).

## 6. Records, replay and import

- Records & replay has three tabs: Saved records / Local drafts / Import.
- Drafts can be continued (save/discard/export); after reload or a crash the index is retained and the draft is restored; stopping a board finalizes its draft automatically but never promotes it to a formal record.
- **Open replay** is an independent target and does not stop other boards' acquisition; controls include scrub, play/pause, step, speed and exit. Replay uses frozen snapshots (e.g. an old 9×9 record always stays at 86 columns).
- Archive: **Export archive** on a record card creates a ZIP (manifest.json, frames.bin, index.jsonl, temps.jsonl or equivalent metadata) for offline storage or desktop import.
- Import accepts the ZIP or the four files (manifest.json, frames.bin, index.jsonl, temps.jsonl). A successful import only adds the recording to the local list: it does **not** auto-open and does not overwrite existing records; click Open replay to play it. Failed validation keeps the reason; truncated/corrupted/oversized files are rejected.
- Deleting a formal record or discarding a draft asks for confirmation and cannot be undone; live acquisition is unaffected.

## 7. Sensor library (desktop JSON interchange)

1. **Import sample…** selects a desktop-exported JSON. A preview first shows name, short code, model, batch, geometry, revision/combo counts and points_digest status; nothing is committed yet.
2. Conflicts (same name or ID) offer **Keep existing** (do not import), **Save as new sample** (new ID, name suffix “imported copy”) or **Cancel import**.
3. Committing adds to the local library only; click **Apply to current board** to bind (or use the explicit **Save-and-apply** shortcut). Applying never changes history/replay. If the sample declares multiple compatible combos, applying first opens the combo chooser (section 3); an already-bound sample also offers **Change combo…** in the sensor library or sidebar.
4. **Export sample** downloads the full device_export JSON (including name, revisions, combos, line resistance, R₀ and other existing fields; real board UIDs/system-path-like content removed). The browser-local sample library stores records in the same canonical external format (storage_version 2): unknown extension fields survive import → save → export/refresh inside the web app; the desktop library ignores unknown fields at device/revision/combo-root/path/compensation levels and strips them on re-export, but preserves unknown fields nested in the raw wiring.snapshot and includes them in its content digest (so the same UUID with and without those snapshot extras shows a duplicate-content conflict instead of silently overwriting). Compare desktop readback by known fields and ignore the updated_utc refresh performed by desktop import. Legacy local records are migrated automatically on first load without losing revisions/combos and without creating nested extra.extra wrappers.
5. Built-in synthetic samples are read-only (edit/delete disabled); duplicate one to create an editable local copy. **New sample** supports name, model, batch, short code, rows/columns, notes and an optional pressure curve (lines “resistance Ω, pressure kPa”, ≥2 points; linear/pchip; leave empty for resistance-only).
6. Editing a local sample updates metadata only by default; tick the new-revision box to add curve points and make them the default revision. Old revisions are never deleted.
7. Deleting a local sample makes a bound board fall back to resistance-only; historical records and exports are untouched.
8. Wiring with `wiring.source=swipe` and `confirmed=false` is marked pending and must be explicitly confirmed before applying; see section 9. Built-in sample combos are read-only; local samples can write the combo snapshot on the wiring page.

## 8. Wiring map

- Choose the target board in the board selector and the sample to edit in **Draft target sample** (defaults to the effective binding's sample; onboarding passes in the selected target). Without a target sample only a hint is shown, no editor; selecting a new target starts a fully unconnected draft (no implicit subset9x9/identity prefill).
- Only presets matching the current board and draft target geometry are listed (identical mappings de-duplicated): a 12×12 board with a 9×9 target lists `subset9x9` etc.; a 12×12 board with a 12×12 target lists identity 12×12. Loading a preset changes the draft only; Apply and confirm are still required.
- Row/column mapping: per-line selects for sample S1..Sn or **unconnected**. Also whole-row/column paste (comma separated; `-` = unconnected), reverse rows/columns, swap two lines, restore applied mapping, and undo/redo (toolbar or Edit menu).
- Validation: every sample row and column must be mapped exactly once without duplicates; unconnected rows/columns are allowed. Incomplete drafts disable **Apply to board** and state how many are missing.
- Previews: sample-coordinate grid (showing board R/C) and board raw grid (showing mapped S r/c); reverse lookup accepts e.g. 1,1 and returns board R/C.
- Presets: load (draft only) → click **Apply to board**; save as preset; export preset JSON download; import a preset into the browser-local library (mismatched geometry is stored but not loaded, with a notice; matching geometry loads into the draft).
- Applying asks for confirmation (shows target board and target sample). Applying while acquiring shows **Pending; takes effect at next start**; frames already received keep the old snapshot. Switching boards with an unapplied draft asks whether to discard unsaved changes; **Cancel draft** discards edits and restores the effective binding without touching the session.
- An unbound board can enter this page directly, choose a target sample and apply (it becomes the effective binding; if the board has an active raw session, the new binding takes effect at the next START).
- Built-in sample combos are read-only and have no “write combo snapshot” option; local samples can tick it. The option appears only when the draft target and effective binding are the same sample.
- Wiring compatibility (allowed / needs review / blocked), conflicting sources, unconfirmed drafts and fixed/Keep guards are in section 9. A blocked combo cannot be bypassed through wiring presets, manual combo save or Apply; choose another allowed combo or explicitly use board-only resistance.
- The gesture-recognition wiring assistant is **not delivered** in this version; the bottom of the page says so. Manual wiring, paste, presets, import/export and reverse lookup are fully available.

## 9. Compatibility, unconfirmed wiring and conflicts

When you select a sample or change combo, the app compares the current board (L1 V1-mini model 1 or SIM32 model 0xFF01, including config, channel definitions and hardware revision) with the combo/curve declarations and frozen-snapshot provenance, and shows the allowed board models, current board and disposition in the sensor library, sidebar and chooser.

### 9.1 Allowed / needs review / blocked

- **Allowed** (green): unrestricted legacy archives (e.g. built-in 32×32 interleaved) and archives matching the current platform. Multiple values within one allow-list match if any value matches; verified aliases and `0x` hex tokens normalize (e.g. `["other_12x12","0x1"]` is allowed on L1); empty lists/fields are not restrictions. An unknown board identity is never accepted just because a string happens to match.
- **Needs review** (yellow): direction mismatch, mapping id/version mismatch, geometry/config/channel-definition/hardware-revision mismatch, snapshot provenance for another board, unverifiable board identity, or a swipe draft that is not confirmed. You must tick the explicit acknowledgement before every application; review-level combos are never stored in fixed installs or last-confirmed, and must be acknowledged each time.
- **Blocked** (red): the combo or curve revision `board_models` explicitly excludes the current board, or the sample size contradicts the declared size. A third board model unrelated to the current known board is treated as excluded. A blocked combo can never be applied, fixed or kept — the sensor library, sidebar, explicit `combo_id`, change-combo, wiring preset, fixed restore and reconnect Keep all refuse it; cancelling leaves the existing binding, fixed records and active session untouched. The archive remains viewable, exportable and saveable.
- Chinese and English conflict messages list the conflicting source values, the current board, which source excludes it, and how to reselect: choose a wiring combo/combo or curve compatible with the current board, or explicitly select board-only resistance.

### 9.2 Conflicting board-model sources: `board_models` vs legacy `boards`

- `compatibility.board_models` (current field) and `compatibility.boards` (legacy alias) are **separate restriction sources**; neither may widen the other.
- Any source explicitly excluding the current board blocks: for example `board_models:["other_12x12"]` plus `boards:["l1_v1_mini"]` (AliasConflict) is blocked on L1 and lists both fields and the excluding source; the reverse conflict (legacy excludes while current allows) also blocks; both excluding also blocks.
- Legacy-only archives still work (LegacyAlias); agreeing fields (AliasAgree), multi-value lists (MultiAllowedAliases) and empty lists (EmptyCompatAllowed) remain allowed; both fields missing/empty means no restriction.
- `SwipeAndWrong` still blocks by board model first (dialog kind blocked, no confirm dialog) and still reports `wiring_unconfirmed` among the issues.

### 9.3 Current revision vs `curve_compat` snapshot

- The current revision `compat` and the combo's `compatibility.curve_compat` snapshot are evaluated separately for board models, geometry, mapping, direction and wiring preset; the strictest result (**blocked > review > allowed**) wins, and the contributing sources are attached to each issue.
- Any source explicitly excluding the current known board blocks: current revision excludes L1 while the snapshot allows 1 (StaleCurve) and revision-only exclusion (RevisionBlock) both block; reverse-direction old snapshots (current allows, snapshot excludes) and snapshot-only exclusions also block; consistent exclusion from both sides blocks too.
- Same-named snapshot fields (direction, wiring preset, mapping, etc.) cannot erase review conditions from the current revision (CurveReviewNotErased stays review); review conditions declared by the snapshot itself also apply (CurveSnapshotReview).
- Empty strings, `null` and empty arrays count as undeclared; agreeing declarations do not add a conflict; empty fields and agreeing declarations cause no false positives. Unknown extension fields outside `curve_compat` never participate in the decision.

### 9.4 Every entry shares the result; active sessions stay untouched

- The block/review result applies equally to the sensor library, sidebar, explicit `combo_id`, mixed candidates, change-combo, wiring presets, fixed restore, reconnect Keep and restart. Blocked archives stay viewable, exportable and saveable; only an explicit board-only-resistance choice proceeds (it inherits no incompatible wiring or calibration, clears the sample binding, and after restarting acquires all 12×12 = 144 board coordinates with one new START).
- Idle rejection paths send extra START=0/STOP=0; rejecting during an active session/recording keeps the original sid, recording id and binding, the recording keeps accumulating frames, no extra START or STOP is sent, and other boards are unaffected.
- Old recordings and replay keep their frozen snapshot (e.g. R8/C9) even if that library combo later becomes blocked.
- Valid fixed installs (AliasAgree, MultiAllowedAliases, LegacyAlias) restore idle after reload without auto-START.

### 9.5 Fixed restore, Keep and start guards re-evaluate the current library

- A fixed recipe whose frozen combo is blocked or needs review, or whose frozen recipe itself contains a `board_models`/`boards` conflict or a stale `curve_compat` snapshot, enters review on restore (`fixed.review.compatBlocked`): it is not applied and not auto-started, and reconnect Keep is disabled with a reason. Only an explicit board-only-resistance choice proceeds (one new START).
- Last-confirmed records also store a hardware-identity snapshot; changed or unrecorded hardware identity on reconnect requires review and disables Keep. Review-level combos cannot be saved with the fixed toggle.
- Fixed restore, reconnect Keep and start/recording guards also re-evaluate the **current browser sample library** in addition to the frozen binding: a library-only `revision.compat` drift (invisible to the frozen fingerprints) is detected and enters review instead of being bypassed by the old snapshot.

### 9.6 Unconfirmed wiring drafts (`swipe`)

- Samples with `wiring.source=swipe` and `confirmed=false` can be imported, viewed, exported and manually corrected, but are marked pending; complete arrays or selecting the archive never auto-confirm or auto-adopt them.
- Choosing one opens a **Confirm wiring** dialog; cancel keeps the prior state; a full page refresh keeps it unconfirmed.
- After an explicit tick, applying persists `confirmed=true` (source stays swipe; confirmation time `verified_utc`/`updated_utc` written) into the browser-local sample library; refresh, fixed install and reconnect Keep then treat it as confirmed.
- Continue-manual-correction prefills the draft; viewing/cancelling never changes confirmation state; applying still requires the explicit tick. Confirmation updates the local sample library and recomputes combo/binding fingerprints, but never rewrites the imported raw JSON file and never writes back to the desktop library.

### 9.7 Differences from the desktop validator (desktop untouched)

- The web app implements the requirements — explicit exclusion must block, unconfirmed drafts must not be auto-adopted, unknown identity is not verified — independently; desktop sources are unchanged.
- Desktop `validate_combo` treats revision-level explicit exclusion as review rather than blocked; ignores the `curve_compat` snapshot and legacy `boards` alias; does not check snapshot provenance (board model/id, config map, channel definitions, hardware revision); returns ok for unconfirmed swipe drafts; does not normalize `0x1`; and reports only combo-level `board_model_mismatch` without conflict sources.
- Desktop may therefore allow legacy archives or reverse conflicts that the web blocks. Real desktop fixes, desktop GUI behaviour and whether a desktop re-export preserves confirmation fields are outside the web scope.

## 10. Browser and device capability window

Entry: **Help → Browser & device capabilities…**. This window shows which requests the current environment allows; it is not for connecting devices or testing permissions.

### 10.1 Cards and diagnostics

- Cards show: secure context (HTTPS / localhost), Web Serial (`navigator.serial`), File System Access (file save), directory picker (`showDirectoryPicker`), IndexedDB local storage, Service Worker / offline cache, and StorageManager quota estimate. Each card shows an **Available / Unavailable** badge and a hint; badges, hints and bottom warnings are all derived from the actual probe, so an available capability never shows a failure message.
- Capabilities are detected by object/API probes (`navigator.serial.requestPort`, `window.showSaveFilePicker`, `window.showDirectoryPicker`, `indexedDB`, `serviceWorker`, `navigator.storage.estimate`), **never guessed from the User-Agent**. The window re-probes every time it opens.
- Expand **Browser / Diagnostics** to see the User-Agent, protocol, secure-context flag, language, online flag and the raw API probe values (`function` / `undefined`). Diagnostics are for troubleshooting; availability is determined by the cards and warnings.

### 10.2 Secure context and HTTPS/localhost

- Web Serial, file saving and directory picking all require a **secure context** (HTTPS or localhost). When it is absent, the dependent capabilities stay unavailable.
- In an insecure context (e.g. HTTP on a non-localhost address), the window **explains the environment limitation first** and gives the HTTPS/localhost fix; it does not blame browser support for environment-caused unavailability and shows exactly one environment warning. The affected cards state that the capability is limited by the current insecure context.
- After switching to an HTTPS address or localhost and reopening the window, actual availability is probed again.

### 10.3 Web Serial: Available does not mean granted or connected

- **Available** for Web Serial only means the browser allows requesting a port, i.e. the page may call `requestPort`. It does not mean permission was granted, a port was chosen, a board is connected or acquisition started.
- A real connection only happens when you click **Connect device…** and choose a port in the browser picker; cancelling, declining or not choosing a port never connects.
- Even after granting port access, that does not prove you selected the correct board; system browsers cannot guarantee native COM numbers or silent reconnection.
- When a secure context lacks Web Serial, only the serial limitation is warned; simulators, tutorial, sensor profiles, recordings, replay and browser-download CSV still work.

### 10.4 File saving: Available does not mean write access

- **Available** for File System Access (file save) only means a save request may be made; it does not mean writing is permitted or has occurred.
- After clicking **Save as CSV…**, you still choose the location and allow writing in the system dialog; only after the file closes successfully does the UI show **Saved <file>**. Cancelling never silently falls back to a browser download and never writes.
- When the save API is missing, only the CSV fallback to browser download is warned (no direct write to a chosen directory); simulators, recordings, replay and browser-download CSV are unaffected.
- Browser-download CSV always remains available: even when the save API is available, you can still choose **Start export and download**; files land in the browser's download folder (section 5).

### 10.5 Directory picker is evaluated separately

- The directory-picker card is shown separately and follows the `showDirectoryPicker` API and secure context; it is evaluated independently of file saving. File saving being unavailable does not imply the directory picker is unavailable, and vice versa.
- **Available** for the directory picker only means a directory request may be made; choosing, allowing and writing are decided by you in the system dialog. CSV directory mode is not wired into the UI in this version, so an available card does not mean CSV offers a directory-write entry.

### 10.6 Independent warnings when capabilities are missing

- **Missing serial only**: only the Web Serial limitation is warned; save and environment issues are not misreported. Simulators, tutorial, sensor profiles, recordings, replay and browser-download CSV still work.
- **Missing save API only**: only the CSV browser-download fallback is warned; serial and secure-context issues are not misreported.
- **Both serial and save API missing**: the two limitations are evaluated and reported separately; browser-download CSV and other local features still work.
- These decisions are independent; one missing capability never drags in unrelated errors.

### 10.7 Authorization, offline and data notes

- When the context is secure and at least one requestable capability is available, a neutral authorization note appears at the bottom: “Available” only means the browser allows making a request; a real serial connection requires you to click **Connect device…** and choose a port; local saving and directory picking require your explicit permission in the system dialog; cancelling, declining or not choosing a port never connects, writes or starts acquisition.
- Offline note: the first load requires network; the app shell can open offline only after it is cached; experimental files and recordings never enter the HTTP cache. If Service Worker is unavailable, online features still work, but the app cannot open offline.
- Local storage note: sensor profiles, recordings, drafts and settings are stored in the current browser profile's IndexedDB / localStorage; changing browser or origin, or clearing site data, can lose them. If IndexedDB is unavailable, nothing persists — export a backup first. The quota estimate is informational; lacking it does not affect locally stored data or export.
- Help → **About ArrayReader Web…** shows versions, protocol and brand/licence notes. Diagnostics and all window copy can be switched between Chinese and English.

### 10.8 The window has no side effects

- Opening, closing or reopening the capability window only re-probes APIs and updates the display. It **never requests a port or file, connects, starts acquisition, writes files or modifies local experimental data** such as sensor profiles or recordings, and never changes an existing connection or session. Switching the UI language only updates the window copy; the app merely stores the locale preference (`locale` in `arrayreader.web.v1.settings`) and still triggers no such request, acquisition or file write.
- Probing itself never calls `requestPort`, `showSaveFilePicker` or `showDirectoryPicker`; actual requests happen only when you click **Connect device…**, **Save as CSV…** or a similar action. Saving the language preference is neither a file write nor an experimental-data write.

## 11. Backup, settings and cleanup

- Settings (gear at the bottom of the activity bar, or View → Appearance): theme, font scale 90%–150% (reset), language, draw cap 30/60 FPS, show output panel, backup/restore local data, site storage estimate.
- **Back up local data** downloads JSON containing the sensor library, wiring presets, recordings/drafts and frames, settings, etc. Restore replaces the current local data and requires confirmation; it is refused while acquiring/recording/exporting or while the save-record dialog is open.
- Back up before clearing browser site data. Changing origin/browser, private windows or quota pressure can lose the library. Do not mistake “export to browser downloads” for writing into the record library.
- Backup files may contain experimental data; manage them accordingly and do not upload them to public repositories.
- Themes (14 sets, including at least lavender, graphite, contrast and contrast-light) support hover/arrow/click preview; cancel restores, and only Apply persists. Reveal runs left to right; reduced motion switches directly. Font scale and zh/en switching apply immediately without changing numbers, storage keys, point numbering or CSV field names.

## 12. Offline, install and updates

- The first load needs network. Once loading completes and caching finishes, the UI says “App shell cached and ready for offline use”. Offline reloads work afterwards; an uncached first visit does not.
- Install: Chrome may offer installation; the banner offers **Install app** and **Do not install, keep using the web**. Choosing not to install is remembered.
- New version: when a new Service Worker is detected in the background, the banner says it is ready. While acquiring/recording/exporting or saving a record, the refresh button is disabled and explained. When idle, only an explicit user click activates and reloads; nothing reloads automatically. You can dismiss for later; the next load prompts again. Only this app's old caches are cleaned.
- Offline caches the app shell and static assets only, never experimental data, recordings or CSV; those depend on browser local storage and your backups.

## 13. Real devices and known limits

- Browser direct connection uses Web Serial and requires desktop Chrome/Edge over HTTPS/localhost; you must click **Connect device…** and choose a port in the browser picker. Permission does not prove you selected the correct board.
- Real serial hardware was **not tested**. Automated tests use a serial stand-in and cover cancel, permission denial, busy port, driver failure, spoofed simulator model, unknown model, successful USB1 capture/recording/CSV, and the USB2 10 Hz role/low-rate acquisition.
- **Single control (Web layer + stand-in evidence)**: after GET_INFO, controllers are arbitrated by the complete 12-byte UID plus hardware identity (model, hardware/firmware versions, geometry). USB1+USB2 of the same UID merge into one board showing its interfaces; the original session/sid stays untouched and the temporary handshake sends no START/STOP/PING. Duplicate same-role or contradictory identities reject the second controller and release the temporary port. Different UIDs run in parallel; a simulator and a serial port with the same UID conflict; incomplete/invalid UIDs are refused by INFO validation. Control-interface switching is explicit, idle-only, and blocked while recording/exporting; it creates a fresh transport, sends no STOP and no auto-START. The stand-in can simulate an abrupt unplug: the board enters “session interrupted” with no STOP, and you can reconnect from the lost dialog on the saved port without auto-START while keeping the binding.
- These merge/reject/switch/unplug results are Web-layer and stand-in evidence only; they do **not** prove real firmware, USB enumeration/driver, power-loss behaviour or CH340X behaviour. Real USB1+USB2, real unplug/replug/sleep, real 500 Hz serial throughput and CH340X drivers are untested.
- A 10-minute 500 Hz run used the L1 simulator in a visible/focused headless Chrome tab (Playwright background throttling disabled), including real IndexedDB persistence, reopen/replay and a full-frame-range CSV download (3 selected points / 8 columns). A full 9×9, 86-column export of about 300k frames is about 179 MiB, splits into 6 volumes + manifest, and was downloaded volume by volume; the single-file alternative needs to assemble the whole file in memory. These results share the same headless environment, not a physical monitor foreground session, real serial port or external disk. The script is `web/scripts/longrun-500hz-10min.mjs` (`npm run test:long`); output goes to the evidence directory and is not shipped in the repository.
- Unknown/spoofed/identity-mismatched devices are marked read-only diagnostic and never receive START. Real L1 is fixed FWD; bidirectional operation is simulator 32×32 only.
- No real 32×32/100×100 board; firmware flashing, desktop updates, plugins and cloud sync are out of scope; no firmware centre is provided.
- R₀ baseline, per-line line resistance and temporary tare are not exposed in the UI or auto-subtracted; pressure conversion uses the recorded curve (PCHIP/linear) without temperature compensation; built-in samples are read-only and editing is limited to metadata plus an optional new curve revision.
- Real Web Serial permission prompts, system COM lists and native save/directory pickers are untested; CSV export runs on the main thread without Web Workers, so the UI may be busy during large exports; FSA directory mode is not wired into the UI; there is no URL deep-link routing — refresh returns to the app shell/Welcome page.

## 14. FAQ

- **I clicked export but cannot find the file.** Check the browser download list; the result area has a download-again link. Multiple volumes never download automatically — click each one. For FSA saves, only **Saved <file>** confirms success; the location comes from the system picker.
- **Why does acquisition show no data?** Confirm acquisition has started and no error is shown (the tab/status bar shows the session sid); check that the sensor binding is complete. A busy port or driver failure is explained in a dialog or the status bar; real serial ports are not retried automatically.
- **Why does the heat map still show the old point count after swapping?** Swapping while acquiring takes effect only after stop and restart (the UI shows “Pending; takes effect at next start”); replaying an old record always uses its old snapshot.
- **Why is there some English in the Chinese UI?** Some core error/CSV warning texts come from the cross-platform compatibility layer and stay English; CSV column names are fixed English per the desktop specification.
- **The UI grows or overflows.** Font scale goes up to 150%; 1024×640 and 1440×850 were automatically checked for visible stop controls and no horizontal overflow; 520×360 short screens were covered for zh/en at 100/125/150% with non-overlapping notices (the toolbar/timeline are more compact, the heat map shrinks but remains clickable, and Stop this board / Stop all are visible). Smaller phone screens and real devices are untested.
- **Why does a combo chooser appear after selecting a sample?** That sample declares multiple compatible combos (e.g. S03, Two.json, Swapped.json), and the web app cannot guess for you. Review the cards and preview, choose the combo matching the physical wiring, then confirm; cancelling leaves the current binding/session unchanged. You can change later via **Change combo…** in the sidebar or sensor library.
- **Why did an 86-column export of about 300k frames produce 6 download links?** Browser-download mode allows at most 32 MiB per volume, so about 179 MiB splits into 5×32 MiB + tail volume + manifest; the page never auto-downloads multiple volumes, so click each one. The single-file option assembles about 179 MiB in memory and shows a warning; **Save as CSV…** can stream to disk where supported. See section 5.
- **Why did selecting a Blob sample not auto-apply subset9x9?** Wiring comes only from declared sample combos, presets you confirm, manual editing, or explicit board-only resistance — never from size. Choose **Manual wiring**, or **Load preset** then confirm, or **Board-only resistance**.
- **Why can't I record, change rate or export the current frame after swapping mid-acquisition?** The active session still uses the old mapping and the new configuration is pending until the next START; stop and restart acquisition first. Old records can be opened or exported in Records & replay.
- **Why does a fixed install require review after reconnect?** Automatic Keep happens only when equivalence can be proven (full UID/hardware identity, idle, complete line order/version fingerprints, revisions/combos still present and unchanged, and compatibility not turned blocked by the current library). Otherwise the reason is shown and Keep is disabled; choose Change or Board-only resistance. Legacy v1 fixed records are never auto-applied.
- **How do I choose on reconnect?** The prompt offers Keep last configuration / Change sample or wiring / Board-only resistance; Cancel keeps the records and the prompt returns on the next reconnect. A valid fixed install restores automatically without a prompt and never auto-starts.
- **Why is a sample shown as “blocked” or “needs review”?** Check the card's allowed board models, current board and conflicting sources: `board_models` and legacy `boards` cannot widen each other; current revision `compat` and `curve_compat` snapshot are evaluated with the strictest result. When blocked, choose a combo/curve compatible with the current board or explicitly select board-only resistance; when review is required, tick the confirmation each time. See section 9.
- **Why does the desktop app allow archives the web app blocks?** The web app independently implements stricter rules (revision-level explicit exclusion, `curve_compat` snapshot, legacy `boards` alias, unconfirmed swipe drafts, hex normalization, etc.), while desktop `validate_combo` uses different thresholds and is unchanged; see section 9.7.
- **Does “Available” in the capability window mean connected or able to write?** No. Web Serial “Available” only means a port may be requested — you must click **Connect device…** and choose a port. File-save “Available” only means a save request may be made — you must choose a location and allow writing. Browser-download CSV always remains available. See section 10.
- **Why does the capability window warn about the secure context, missing Web Serial or missing save API?** Over non-HTTPS, non-localhost pages the window first explains the environment limitation and suggests HTTPS/localhost. If the environment is secure but Web Serial is missing, only real serial is affected; simulators, tutorial, profiles, recordings, replay and browser-download CSV still work. If the save API is missing, CSV falls back to browser downloads. See section 10.
- **Where are the long-run results?** Run `npm run test:long` (script `web/scripts/longrun-500hz-10min.mjs`); output goes to the evidence directory — `web/test-results/local-acceptance/` when `ARRAYREADER_ACCEPTANCE_DIR` is unset, or the directory you set. The repository does not ship run evidence.
