// Round 8 local helpers for V1.1 dual-firmware / profiles / display / recording E2E acceptance.
// 第 8 轮 W 双固件/档位/显示/记录 E2E 本地辅助（不修改旧 helpers.ts 与旧 spec）。
import { expect, type Page } from '@playwright/test';
import {
  SENSOR_S04, downloadByClick, openApp, parseCsvFile, readLocal, saveDownload, skipTutorial, writeLocal,
  writeEvidence
} from './helpers';

export const SETTINGS_KEY = 'arrayreader.web.v1.settings';
export const BOARD_PREFS_KEY = 'arrayreader.web.v2.boardPrefs';
export const SENSOR_S04_ID = SENSOR_S04;

export type V11Variant = 'h743' | 'h750' | 'h743-exp' | 'h750-exp' | 'legacy' | 'unverified' | 'conflict';

export interface V11Identity {
  format: number; target: number; observed: number; status: number; flashKiB: number; devId: number; revId: number; layoutId: number;
}
export interface V11ProfileEntry {
  id: number; mode: number; n: number; flags: number; actualMhz: number; spanUs: number; integNs: number;
}
export interface V11ProfileStatus {
  boot: number; tableVersion: number; id: number; n: number; actualMhz: number; matricesTotal: number;
  discardedGroups: number; invalidPoints: number; txHighWater: number; maxConvertUs: number;
}
export interface V11Session {
  sid: number; mode: number; direction: number; requestedMhz: number; ackMhz: number; single?: boolean;
  strategy?: string; profileId?: number; profileN?: number; profileFlags?: number; tableVersion?: number;
  spanUs?: number; integNs?: number; actualMhz?: number; polarity?: string;
  target?: number | null; observed?: number | null; identityStatus?: number | null; layoutId?: number | null;
  firmwareVersion?: string | null; endReason?: string;
}
export interface V11Board {
  id: string; label: string; state: string; sourceKind: string; kind: string; role: number; roleOptions: number[];
  interfaces: Array<{ role: number; active: boolean; present: boolean }>;
  rateText: string; mode: number; single: boolean; rawMode: boolean;
  strategy: string | null; profileId: number | null; profileEntries: V11ProfileEntry[];
  profileStatus: V11ProfileStatus | null; experimentalAck: boolean;
  renderFps: number; displaySkipped: number; displayTargetHz: number; displayDetectedHz: number; viewEpoch: number;
  framesReceived: number; droppedFrames: number; effectiveFps: number; drawFps: number;
  latestFrameSeq: number | null; latestFrameIndex: number | null;
  displayFrameSeq: number | null; displayFrameIndex: number | null; displayFrameCount: number;
  viewPaused: boolean; activeRecordingId: string | null;
  admissionOk: boolean; admissionStatus: string | null; lastError: { code?: string; key?: string; detail?: string } | null;
  info: {
    firmwareVersion: string | null; minor: number | null; rows: number | null; cols: number | null; role: number | null;
    boot: number | null; uidHex: string | null; maxAcqMhz: number | null; maxPortMhz: any; caps: number | null;
    identity: V11Identity | null; identityPresent: boolean; identityProblem: string;
    profileTable: { format: number; count: number; version: number; entries: V11ProfileEntry[] } | null;
    profileTablePresent: boolean; profileTableProblem: string;
  } | null;
  session: V11Session | null; lastSession: V11Session | null;
  canUseProfiles: boolean | null; gate: any; sim: any; identityKey: string | null;
}
export interface V11Recording {
  id: string; name: string; status: string; frameCount: number; droppedFrames: number; defaultColumns: number | null;
  durationSeconds: number; firstFrameIndex: number | null; lastFrameIndex: number | null;
  session: V11Session & { startedUtc?: string }; board: any; anomalies: any; profileStatus: any;
  mappingSensor: string | null; dataLength: number | null; createdAt: string | null; endedAt: string | null; notes: string;
}
export interface V11State {
  ready: boolean;
  boards: V11Board[];
  recordings: V11Recording[];
  serialTraffic: Array<{ t: number; attempt: number; boardId: string; role: number | null; kind: string; sid: number; seq: number }>;
  serialFake: any[];
  serialPorts: any[];
  serialAttempts: any[];
  prefs: Record<string, { strategy: string; profileId: number | null; mode: number; rateText: string; experimentalAck: boolean }> | null;
  prefsRaw: string | null;
  prefsSnapshot: any;
  settings: any;
  toasts: string[];
  workbenchKeys: string[];
  lostDialogOpen: boolean;
  dialogState: any;
}

/** Open the app (debug hook on) and skip the tutorial. */
export async function openV11(page: Page, options: { serialMode?: string; testInit?: Record<string, unknown> } = {}): Promise<void> {
  await openApp(page, { debug: true, ...options });
  await skipTutorial(page);
}

/** Navigate to the Board Center (welcome -> choose sim, or activity rail). */
export async function gotoBoards(page: Page): Promise<void> {
  if (await page.getByTestId('boards-page').isVisible().catch(() => false)) return;
  if (await page.getByTestId('welcome-page').isVisible().catch(() => false)) {
    await page.getByTestId('welcome-choose-sim').click();
  } else {
    await page.getByTestId('activity-boards').click();
  }
  await expect(page.getByTestId('boards-page')).toBeVisible({ timeout: 10_000 });
}

/** Dismiss onboarding / reconnect prompts with a short bounded wait (unlike helpers.dismissConnectPrompt's 6 s). */
export async function dismissPrompts(page: Page, choice: 'cancel' | 'raw' = 'cancel', timeoutMs = 2_500): Promise<string> {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    const onboarding = page.getByTestId('onboarding-dialog');
    const reconnect = page.getByTestId('reconnect-dialog');
    if (await onboarding.isVisible().catch(() => false)) {
      await page.getByTestId(choice === 'raw' ? 'onboarding-raw' : 'onboarding-cancel').click();
      await expect(onboarding).toHaveCount(0, { timeout: 5_000 });
      return 'onboarding:' + choice;
    }
    if (await reconnect.isVisible().catch(() => false)) {
      await page.getByTestId('reconnect-cancel').click();
      await expect(reconnect).toHaveCount(0, { timeout: 5_000 });
      return 'reconnect:cancel';
    }
    await page.waitForTimeout(70);
  }
  return 'none';
}

/** Click a V1.1 simulator card button on the Board Center and wait for the board to connect. */
export async function addV11Board(
  page: Page,
  variant: V11Variant,
  options: { bind?: string | null; raw?: boolean; expectState?: string } = {}
): Promise<V11Board> {
  const before = (await readV11(page)).boards.length;
  await gotoBoards(page);
  const testid = 'board-start-l1-' + variant;
  await expect(page.getByTestId(testid)).toBeVisible({ timeout: 10_000 });
  await page.getByTestId(testid).click();
  await expect(page.getByTestId('heatmap-page')).toBeVisible({ timeout: 20_000 });
  let state = await waitV11(page, (s) => s.boards.length === before + 1 && Boolean(s.boards[s.boards.length - 1]!.info) && ['idle', 'rejected', 'session_lost', 'error'].includes(s.boards[s.boards.length - 1]!.state), 20_000);
  await dismissPrompts(page, options.raw ? 'raw' : 'cancel');
  const bind = options.bind === undefined ? SENSOR_S04 : options.bind;
  if (bind) {
    await page.getByTestId('sensor-select').selectOption(bind);
    await expect(page.getByTestId('binding-summary')).toBeVisible({ timeout: 8_000 });
    await dismissPrompts(page, 'cancel', 900);
  }
  if (options.expectState) {
    state = await waitV11(page, (s) => s.boards[s.boards.length - 1]!.state === options.expectState, 10_000);
  }
  return state.boards[state.boards.length - 1]!;
}

/** Ensure the Heatmap page is active (for sidebar controls after switching pages). */
export async function gotoHeatmap(page: Page): Promise<void> {
  if (await page.getByTestId('heatmap-page').isVisible().catch(() => false)) return;
  await page.getByTestId('activity-heatmap').click();
  await expect(page.getByTestId('heatmap-page')).toBeVisible({ timeout: 10_000 });
}

/** Select a board in the sidebar (title text, never the card centre). */
export async function selectV11Board(page: Page, boardId: string): Promise<void> {
  await gotoHeatmap(page);
  await page.getByTestId('board-card-' + boardId).locator('.device-name').click();
  await page.waitForTimeout(120);
}

/** Read the full V1.1 debug state (boards, recordings, serial traffic, prefs, settings, DOM dialogs). */
export async function readV11(page: Page): Promise<V11State> {
  return (await page.evaluate(() => {
    const d = (window as unknown as { __ARRAYREADER_DEBUG__?: Record<string, any> }).__ARRAYREADER_DEBUG__;
    const plain = (v: any) => { try { return v === undefined ? null : JSON.parse(JSON.stringify(v)); } catch { return null; } };
    const lostEl = document.querySelector('[data-testid="lost-dialog"]');
    if (!d) {
      return {
        ready: false, boards: [], recordings: [], serialTraffic: [], serialFake: [], serialPorts: [], serialAttempts: null,
        prefs: null, prefsRaw: null, prefsSnapshot: null, settings: null, toasts: [], workbenchKeys: [],
        lostDialogOpen: Boolean(lostEl), dialogState: {}
      };
    }
    const boards = d.boards.map((b: any) => {
      const rt = d.runtimes?.get?.(b.id);
      let sim: any = null;
      try {
        const snap = rt?.transport?.board?.snapshot?.();
        if (snap) sim = plain(snap);
      } catch { sim = null; }
      const info = b.info ?? rt?.info ?? null;
      const gate = typeof rt?.getIdentityGate === 'function' ? plain(rt.getIdentityGate()) : null;
      const session = plain(rt?.activeSession ?? b.session ?? null);
      let canUseProfiles: boolean | null = null;
      try {
        if (rt && typeof rt.canUseProfiles === 'boolean') canUseProfiles = rt.canUseProfiles;
        else if (rt && typeof rt.canUseProfiles === 'function') canUseProfiles = Boolean(rt.canUseProfiles());
      } catch { canUseProfiles = null; }
      return {
        id: b.id, label: b.label, state: b.state, sourceKind: b.sourceKind, kind: b.kind,
        role: Number(b.role ?? 0), roleOptions: plain(b.roleOptions) ?? [],
        interfaces: Array.isArray(b.interfaces) ? plain(b.interfaces) : [],
        rateText: String(b.rateText ?? ''),
        mode: Number(b.mode ?? 0), single: Boolean(b.single), rawMode: Boolean(b.rawMode),
        strategy: b.strategy ?? null, profileId: b.profileId ?? null,
        profileEntries: plain(b.profileEntries) ?? [],
        profileStatus: plain(b.profileStatus ?? rt?.profileStatus ?? null),
        experimentalAck: Boolean(b.experimentalAck),
        renderFps: Number(b.renderFps ?? 0), displaySkipped: Number(b.displaySkipped ?? 0),
        displayTargetHz: Number(b.displayTargetHz ?? 0), displayDetectedHz: Number(b.displayDetectedHz ?? 0),
        viewEpoch: Number(b.viewEpoch ?? 0),
        framesReceived: Number(b.framesReceived ?? 0), droppedFrames: Number(b.droppedFrames ?? 0),
        effectiveFps: Number(b.effectiveFps ?? 0), drawFps: Number(b.drawFps ?? 0),
        latestFrameSeq: b.latestFrame?.seq ?? null, latestFrameIndex: b.latestFrame?.index ?? null,
        displayFrameSeq: b.displayFrame?.seq ?? null, displayFrameIndex: b.displayFrame?.index ?? null,
        displayFrameCount: b.displayFrame?.codes ? b.displayFrame.codes.length : 0,
        viewPaused: Boolean(b.viewPaused), activeRecordingId: b.activeRecordingId ?? null,
        admissionOk: Boolean(b.admissionOk), admissionStatus: b.admissionStatus ?? null,
        lastError: plain(b.lastError),
        info: info ? {
          firmwareVersion: info.firmwareVersion ?? null, minor: info.minor ?? null,
          rows: info.rows ?? null, cols: info.cols ?? null, role: info.role ?? null, boot: info.boot ?? null,
          uidHex: info.uidHex ?? null, maxAcqMhz: info.maxAcqMhz ?? null, maxPortMhz: plain(info.maxPortMhz ?? null),
          caps: info.caps ?? null,
          identity: plain(info.identity ?? null), identityPresent: Boolean(info.identityPresent),
          identityProblem: String(info.identityProblem ?? ''),
          profileTable: plain(info.profileTable ?? null), profileTablePresent: Boolean(info.profileTablePresent),
          profileTableProblem: String(info.profileTableProblem ?? '')
        } : null,
        session, lastSession: plain(rt?.lastSession ?? b.lastSession ?? null),
        canUseProfiles, gate, sim, identityKey: b.identityKey ?? null
      };
    });
    const recordings = (d.recordings ?? []).map((r: any) => ({
      id: r.id, name: r.name, status: r.status, frameCount: Number(r.frameCount ?? 0),
      droppedFrames: Number(r.droppedFrames ?? 0), defaultColumns: r.defaultColumns ?? null,
      durationSeconds: Number(r.durationSeconds ?? 0),
      firstFrameIndex: r.firstFrameIndex ?? null, lastFrameIndex: r.lastFrameIndex ?? null,
      session: plain(r.session ?? null), board: plain(r.board ?? null),
      anomalies: plain(r.anomalies ?? null), profileStatus: plain(r.profileStatus ?? null),
      mappingSensor: r.mapping?.sensorId ?? null, dataLength: r.dataLength ?? null,
      createdAt: r.createdAt ?? null, endedAt: r.endedAt ?? null, notes: String(r.notes ?? '')
    }));
    const traffic = Array.isArray(d.serialTraffic) ? d.serialTraffic.map((e: any) => ({
      t: Number(e.t ?? 0), attempt: e.attempt, boardId: e.boardId, role: e.role, kind: e.kind, sid: e.sid, seq: e.seq
    })) : [];
    let prefsRaw: string | null = null;
    try { prefsRaw = localStorage.getItem('arrayreader.web.v2.boardPrefs'); } catch { prefsRaw = null; }
    let prefs: any = null; try { prefs = prefsRaw ? JSON.parse(prefsRaw) : null; } catch { prefs = null; }
    let settings: any = null;
    try { settings = JSON.parse(localStorage.getItem('arrayreader.web.v1.settings') ?? 'null'); } catch { settings = null; }
    let prefsSnapshot: any = null;
    try { prefsSnapshot = typeof d.boardPrefsSnapshot === 'function' ? plain(d.boardPrefsSnapshot()) : null; } catch { prefsSnapshot = null; }
    return {
      ready: true, boards, recordings, serialTraffic: traffic,
      serialFake: typeof d.serialFake === 'function' ? (plain(d.serialFake()) ?? []) : [],
      serialPorts: typeof d.serialPortsSnapshot === 'function' ? (plain(d.serialPortsSnapshot()) ?? []) : [],
      serialAttempts: d.serialAttempts && !Array.isArray(d.serialAttempts) ? Object.values(d.serialAttempts).map((a: any) => plain(a)) : (plain(d.serialAttempts) ?? []),
      prefs: plain(prefs), prefsRaw, prefsSnapshot, settings,
      toasts: Array.from(document.querySelectorAll('[data-testid="toast-item"]')).map((el) => (el as HTMLElement).innerText.replace(/\s+/g, ' ').trim()),
      workbenchKeys: d.workbench ? Object.keys(d.workbench) : [],
      lostDialogOpen: Boolean(lostEl),
      dialogState: plain(d.dialogs ?? null)
    };
  })) as V11State;
}

/** Poll readV11 until predicate is true or timeout. */
export async function waitV11(page: Page, predicate: (state: V11State) => boolean, timeout = 15_000): Promise<V11State> {
  const start = Date.now();
  let last: V11State | null = null;
  while (Date.now() - start < timeout) {
    last = await readV11(page);
    if (predicate(last)) return last;
    await page.waitForTimeout(110);
  }
  throw new Error('waitV11 timed out; last state: ' + JSON.stringify(last));
}

/** Start acquisition on the selected board and wait until the runtime reports acquiring. */
export async function startV11(page: Page, minFrames = 0, timeout = 15_000): Promise<V11State> {
  await page.getByTestId('start-acq').click();
  let state = await waitV11(page, (s) => s.boards.some((b) => b.state === 'acquiring' || b.state === 'single'), timeout);
  if (minFrames > 0) {
    state = await waitV11(page, (s) => {
      const b = s.boards.find((x) => x.state === 'acquiring' || x.state === 'single');
      return Boolean(b && b.framesReceived >= minFrames);
    }, timeout);
  }
  return state;
}

/** Stop the selected board via UI and wait for idle. */
export async function stopV11(page: Page, timeout = 15_000): Promise<V11State> {
  const btn = page.getByTestId('stop-board');
  if (await btn.isVisible().catch(() => false)) await btn.click();
  return waitV11(page, (s) => s.boards.some((b) => b.state === 'idle' || b.state === 'rejected'), timeout);
}

/** Open the settings dialog. */
export async function openSettings(page: Page): Promise<void> {
  await page.getByTestId('activity-settings').click();
  await expect(page.getByTestId('settings-dialog')).toBeVisible({ timeout: 8_000 });
}
export async function closeSettings(page: Page): Promise<void> {
  await page.getByTestId('settings-close').click();
  await expect(page.getByTestId('settings-dialog')).toHaveCount(0, { timeout: 8_000 });
}

/** Toggle the developer switch for experimental profiles (F/U). */
export async function setExperimentalProfiles(page: Page, enabled: boolean): Promise<void> {
  await openSettings(page);
  const box = page.getByTestId('settings-experimental-profiles');
  await expect(box).toBeVisible({ timeout: 8_000 });
  if ((await box.isChecked()) !== enabled) await box.setChecked(enabled);
  await expect(box).toBeChecked({ checked: enabled });
  await closeSettings(page);
  const settings = JSON.parse((await readLocal(page, SETTINGS_KEY)) ?? '{}');
  expect(settings.experimentalProfiles).toBe(enabled);
}

/** Select the display refresh option in settings and return the hint's data attributes/text. */
export async function setDisplayRefresh(page: Page, value: 'auto' | 30 | 60 | 90 | 120 | 144 | 165 | 200 | 240): Promise<{ detected: number; effective: number; setting: string; text: string }> {
  await openSettings(page);
  const select = page.getByTestId('settings-display-refresh');
  await expect(select).toBeVisible({ timeout: 8_000 });
  await select.selectOption(String(value));
  const hint = page.getByTestId('display-refresh-hint');
  await expect(hint).toBeVisible({ timeout: 8_000 });
  // Wait for the rAF-based screen detection to settle (fallback 60 is replaced once sampling finishes).
  const detectStart = Date.now();
  while (Date.now() - detectStart < 3_000) {
    const detected = Number(await hint.getAttribute('data-detected').catch(() => '0'));
    if (Number.isFinite(detected) && detected > 0) break;
    await page.waitForTimeout(80);
  }
  const data = await hint.evaluate((el) => ({
    detected: Number((el as HTMLElement).dataset.detected ?? 0),
    effective: Number((el as HTMLElement).dataset.effective ?? 0),
    setting: String((el as HTMLElement).dataset.setting ?? ''),
    text: (el as HTMLElement).innerText.replace(/\s+/g, ' ').trim()
  }));
  await closeSettings(page);
  void select;
  return data;
}

/** Click the diagnostics refresh button (0x09 GET_PROFILE_STATUS) and wait for the 0x89 snapshot to arrive. */
export async function refreshDiag(page: Page, boardId?: string, timeout = 8_000): Promise<V11State> {
  await page.getByTestId('diag-refresh').click();
  return waitV11(page, (s) => {
    const b = boardId ? s.boards.find((x) => x.id === boardId) : s.boards.find((x) => x.state === 'acquiring' || x.state === 'single') ?? s.boards[0];
    return Boolean(b && b.profileStatus);
  }, timeout);
}

/** Read the IndexedDB recording meta and all stored frame indices for one recording id. */
export async function readStoredRecording(page: Page, recId: string): Promise<{ meta: any; frameCount: number; indices: number[]; seqs: number[]; dataLengths: number[] }> {
  return (await page.evaluate(async (id: string) => {
    const db = await new Promise<IDBDatabase>((resolve, reject) => {
      const req = indexedDB.open('ArrayReaderWeb_v1_default', 1);
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => reject(req.error);
    });
    try {
      const meta = await new Promise<any>((resolve, reject) => {
        const tx = db.transaction('recordings', 'readonly');
        const get = tx.objectStore('recordings').get(id);
        get.onsuccess = () => resolve(get.result ?? null);
        get.onerror = () => reject(get.error);
      });
      const rows = await new Promise<any[]>((resolve, reject) => {
        const tx = db.transaction('frames', 'readonly');
        const out: any[] = [];
        const range = IDBKeyRange.bound([id, 0], [id, 1e9]);
        const cursor = tx.objectStore('frames').openCursor(range);
        cursor.onsuccess = () => {
          const cur = cursor.result;
          if (cur) { out.push(cur.value); cur.continue(); } else resolve(out);
        };
        cursor.onerror = () => reject(cursor.error);
      });
      rows.sort((a, b) => a.index - b.index);
      return {
        meta,
        frameCount: rows.length,
        indices: rows.map((r) => r.index),
        seqs: rows.map((r) => r.seq),
        dataLengths: rows.map((r) => r.codes?.length ?? 0)
      };
    } finally {
      db.close();
    }
  }, recId)) as any;
}

/** Read a stored localStorage JSON value (returns null when absent/invalid). */
export async function readLocalJson(page: Page, key: string): Promise<any> {
  const raw = await readLocal(page, key);
  if (!raw) return null;
  try { return JSON.parse(raw); } catch { return null; }
}

/** Save the metadata/manifest link produced by the CSV export result panel (real download). */
export async function saveCsvMetadata(page: Page, name: string): Promise<{ path: string; json: any }> {
  const link = page.locator('[data-testid^="csv-link-metadata-"], [data-testid^="csv-link-manifest-"]').first();
  await expect(link).toBeVisible({ timeout: 15_000 });
  const testid = await link.getAttribute('data-testid');
  const dl = await downloadByClick(page, '[data-testid="' + testid + '"]', { timeout: 25_000 });
  const file = await saveDownload(dl, name);
  const json = JSON.parse((await import('node:fs')).readFileSync(file, 'utf8'));
  return { path: file, json };
}

/** Export a saved recording to CSV via the Records -> CSV wizard and save both CSV and metadata downloads. */
export async function exportRecordingCsv(
  page: Page,
  recId: string,
  csvName: string,
  metaName: string
): Promise<{ csvPath: string; csv: ReturnType<typeof parseCsvFile>; metaPath: string | null; meta: any | null }> {
  // Only navigate when not already on Records: clicking the active activity icon toggles the sidebar closed.
  if (!(await page.getByTestId('records-page').isVisible().catch(() => false))) {
    await page.getByTestId('activity-records').click();
  }
  await expect(page.getByTestId('records-page')).toBeVisible({ timeout: 10_000 });
  await page.getByTestId('record-export-' + recId).click();
  await expect(page.getByTestId('csv-columns')).toHaveText('86', { timeout: 20_000 });
  const dl = await downloadByClick(page, '[data-testid="csv-export-download"]', { timeout: 30_000 });
  const csvPath = await saveDownload(dl, csvName);
  const csv = parseCsvFile(csvPath);
  let metaPath: string | null = null;
  let meta: any = null;
  const metaLink = page.locator('[data-testid^="csv-link-metadata-"], [data-testid^="csv-link-manifest-"]').first();
  if (await metaLink.isVisible().catch(() => false)) {
    const saved = await saveCsvMetadata(page, metaName);
    metaPath = saved.path; meta = saved.json;
  }
  return { csvPath, csv, metaPath, meta };
}

export function writeV11Evidence(name: string, data: unknown): string {
  return writeEvidence(name, data);
}

export { writeLocal };
/** Set the fake serial mode for the next connect (same test hook as helpers.setSerialMode). */
export async function setSerialModeV11(page: Page, mode: string): Promise<void> {
  await page.evaluate((m: string) => {
    const w = window as unknown as { __ARRAYREADER_TEST__?: Record<string, unknown> };
    if (!w.__ARRAYREADER_TEST__) w.__ARRAYREADER_TEST__ = {};
    w.__ARRAYREADER_TEST__.serialMode = m;
  }, mode);
}
/** Read render-w DisplayPipeline statistics via the test-only debug hook. */
export async function readDisplayStats(page: Page, boardId: string): Promise<any | null> {
  return (await page.evaluate((id: string) => {
    const d = (window as unknown as { __ARRAYREADER_DEBUG__?: Record<string, any> }).__ARRAYREADER_DEBUG__;
    const fn = d?.displayStats;
    if (typeof fn !== 'function') return null;
    try { return JSON.parse(JSON.stringify(fn(id))); } catch { return null; }
  }, boardId)) as any;
}

/** Override document.visibilityState and dispatch visibilitychange (headless-safe background-tab approximation). */
export async function setSyntheticVisibility(page: Page, hidden: boolean): Promise<void> {
  await page.evaluate((h: boolean) => {
    try {
      Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => (h ? 'hidden' : 'visible') });
      Object.defineProperty(document, 'hidden', { configurable: true, get: () => h });
    } catch {
      // Property already non-configurable: fall through to the event dispatch only.
    }
    document.dispatchEvent(new Event('visibilitychange'));
  }, hidden);
}

/** Read the StatusBar data-flow attributes (receive/render/record/display-skipped/data-dropped). */
export async function readStatusFlow(page: Page): Promise<{ rx: number; render: number; rec: number; skipped: number; dropped: number; text: string; title: string }> {
  const el = page.getByTestId('status-flow');
  await expect(el).toBeVisible({ timeout: 8_000 });
  return el.evaluate((e) => {
    const elx = e as HTMLElement;
    return {
      rx: Number(elx.dataset.rxFps ?? NaN),
      render: Number(elx.dataset.renderFps ?? NaN),
      rec: Number(elx.dataset.recFps ?? NaN),
      skipped: Number(elx.dataset.displaySkipped ?? NaN),
      dropped: Number(elx.dataset.dataDropped ?? NaN),
      text: (elx.innerText ?? '').replace(/\s+/g, ' ').trim(),
      title: elx.getAttribute('title') ?? ''
    };
  });
}

/** Read a diagnostics cell's data-value attribute as a number (NaN when placeholder). */
export async function diagValue(page: Page, testid: string): Promise<number> {
  const raw = await page.getByTestId(testid).getAttribute('data-value');
  return raw === null || raw === '' || raw === '—' ? Number.NaN : Number(raw);
}
