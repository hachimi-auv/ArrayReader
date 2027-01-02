// Shared Playwright helpers for ArrayReader Web acceptance tests.
// 所有测试使用真实浏览器、真实下载与本地构建；串口使用 test hook 替身，不访问真实端口。
import { expect, test, type Download, type Page } from '@playwright/test';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));

// Fallback only, used when the Playwright project file does not configure a baseURL and the page is not on an
// http(s) origin yet. E2E runs must follow the configured baseURL (for example a different local preview port),
// so openApp() resolves the URL through appUrl() instead of hardcoding this default.
// 仅作回退：E2E 必须跟随 Playwright 配置的 baseURL（例如更换本地预览端口），openApp() 通过 appUrl() 解析。
export const APP_URL = 'http://127.0.0.1:4173/ArrayReader/';

/** Resolve the app entry URL for the current Playwright test.
 *  Priority: 1) test.info().project.use.baseURL (what the run is actually configured/previewing, e.g. port 4187);
 *            2) the current page's real http(s) origin + /ArrayReader/ when a caller already navigated;
 *            3) APP_URL fallback. A baseURL without a trailing slash is normalised so the app root still loads. */
export function appUrl(page?: Page): string {
  try {
    const configured = test.info().project.use.baseURL;
    if (configured) {
      const resolved = new URL(configured).toString();
      return resolved.endsWith('/') ? resolved : resolved + '/';
    }
  } catch {
    // Outside a running test (e.g. a standalone diagnostic): fall through to the page/fallback URL.
  }
  if (page) {
    try {
      const current = new URL(page.url());
      if (current.protocol === 'http:' || current.protocol === 'https:') return current.origin + '/ArrayReader/';
    } catch {
      // about:blank or another non-URL before the first navigation: use the default fallback.
    }
  }
  return APP_URL;
}
// Round 4: when ARRAYREADER_ACCEPTANCE_DIR is not set, evidence goes to a local ignored test output
// directory (web/test-results/local-acceptance) instead of an old acceptance round. Acceptance runs must
// always set ARRAYREADER_ACCEPTANCE_DIR explicitly (e.g. ../验收/第04轮).
const DEFAULT_ACCEPTANCE_DIR = path.resolve(HERE, '../../test-results/local-acceptance');
export const ACCEPTANCE_DIR = process.env.ARRAYREADER_ACCEPTANCE_DIR
  ? path.resolve(process.env.ARRAYREADER_ACCEPTANCE_DIR)
  : DEFAULT_ACCEPTANCE_DIR;
export const DOWNLOAD_DIR = path.join(ACCEPTANCE_DIR, 'downloads');
export const SCREENSHOT_DIR = path.join(ACCEPTANCE_DIR, 'screenshots');
export const EVIDENCE_DIR = path.join(ACCEPTANCE_DIR, 'logs');
export const FIXTURES = path.resolve(HERE, '../fixtures');

export const SENSOR_S04 = '44444444-4444-4444-8444-444444444444'; // 合成样片 9×9 子集
export const SENSOR_S01 = '11111111-1111-4111-8111-111111111111'; // 合成样片 A（曲线）12×12
export const SENSOR_S02 = '22222222-2222-4222-8222-222222222222'; // 合成样片 B（仅电阻）9×9
export const SENSOR_S03 = '33333333-3333-4333-8333-333333333333'; // 合成样片 C（多版本）9×9
export const SENSOR_S06 = '66666666-6666-4666-8666-666666666666'; // 合成样片 32×32 交错

export function ensureDirs(): void {
  for (const dir of [DOWNLOAD_DIR, SCREENSHOT_DIR, EVIDENCE_DIR]) fs.mkdirSync(dir, { recursive: true });
}
ensureDirs();

export interface DebugBoard {
  id: string;
  state: string;
  label: string;
  sourceKind: string;
  rawMode: boolean;
  trustedIdentity: boolean;
  identityKey: string;
  physicalKey: string;
  fixedInstall: boolean;
  interfaces: Array<{ role: number; active: boolean; present: boolean }>;
  sid: number | null;
  sessionMappingSensor: string | null;
  sessionMappingRows: Array<number | null> | null;
  sessionMappingCols: Array<number | null> | null;
  bindingSensor: string | null;
  bindingSensorName: string | null;
  bindingRevisionId: string | null;
  bindingComboId: string | null;
  bindingMappingId: string | null;
  bindingMappingVersion: number | null;
  bindingFingerprint: string | null;
  rateText: string;
  mode: number;
  role: number;
  bindingRows: Array<number | null> | null;
  bindingCols: Array<number | null> | null;
  framesReceived: number;
  selectedRow: number;
  selectedCol: number;
  droppedFrames: number;
  badCrc: number;
  badHeader: number;
  latestFrameSeq: number | null;
  latestFrameLen: number | null;
  latestFrameCodes: number[] | null;
  fixedReview: string | null;
  sim: { state: string; stops: number; starts: number; dropped: number; sent: number; acquired: number; sid: number } | null;
}
export interface DebugTraffic {
  attempt: number;
  boardId: string;
  role: number | null;
  kind: string;
  sid: number;
  seq: number;
}
export interface DebugState {
  boards: DebugBoard[];
  recordings: Array<Record<string, unknown>>;
  replay: { active: boolean; demo: boolean; metaId: string | null; frameCount: number; framesLen: number; mappingSensor: string | null; defaultColumns: number | null; mappingRows?: Array<number | null> | null; mappingCols?: Array<number | null> | null; firstFrameCodes?: number[] | null; firstFrameIndex?: number | null };
  localSensors: string[];
  localPresets: string[];
  exportActive: boolean;
  serialTraffic: DebugTraffic[];
  serialAttempts: Array<{ attempt: number; boardId: string; role: number; kind: string }>;
  serialPorts: Array<{ boardId: string; roles: number[] }>;
  serialFake: Array<Record<string, unknown>>;
  fixedBindings: Array<{ key: string; sensorId: string; fingerprint: string; rowToSensor: Array<number | null>; colToSensor: Array<number | null>; revisionId: string; comboId: string }>;
  comboChoice?: { open: boolean; boardId: string; sensorId: string; selectedComboId: string; kind?: string; acknowledged?: boolean; choices: Array<{ comboId: string; comboName: string; adapter: string; revisionId: string; revisionLabel: string; unusedBoardRows: number[]; unusedBoardCols: number[]; sampleBoard: Record<string, string>; level?: string; blocked?: boolean; unconfirmedSwipe?: boolean; disposition?: string; declaredBoardModels?: string[]; currentBoardModel?: string; issues?: Array<{ code: string; severity: string; message: string }> }> };
  fixedStores?: { fixed: string | null; last: string | null };
  lastConfirmed: Array<{ key: string; sensorId: string; fingerprint: string }>;
  fixedReview: Record<string, string>;
  fixedStoreState: Record<string, unknown>;
  dialogs: { onboarding: boolean; reconnect: boolean; serialSwitch: boolean; serial: boolean };
  toasts: string[];
}

export async function openApp(page: Page, options: { debug?: boolean; serialMode?: string; testInit?: Record<string, unknown> } = {}): Promise<void> {
  const { debug = true, serialMode } = options;
  if (debug || serialMode || options.testInit) {
    await page.addInitScript(({ debug, serialMode, testInit }) => {
      const w = window as unknown as { __ARRAYREADER_TEST__?: Record<string, unknown> };
      w.__ARRAYREADER_TEST__ = { ...(w.__ARRAYREADER_TEST__ ?? {}), ...(debug ? { debug: true } : {}), ...(serialMode ? { serialMode } : {}), ...(testInit ?? {}) };
    }, { debug, serialMode, testInit: options.testInit ?? null });
  }
  await page.goto(appUrl(page), { waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('welcome-page')).toBeVisible({ timeout: 15_000 });
}

export async function skipTutorial(page: Page): Promise<void> {
  const btn = page.getByTestId('welcome-skip-tutorial');
  if (await btn.isVisible().catch(() => false)) await btn.click();
}

export async function addL1(page: Page): Promise<void> {
  await skipTutorial(page);
  await page.getByTestId('welcome-choose-sim').click();
  await expect(page.getByTestId('boards-page')).toBeVisible();
  await page.getByTestId('board-start-l1').click();
  await expect(page.getByTestId('heatmap-page')).toBeVisible({ timeout: 15_000 });
  await expect(page.getByTestId('sensor-select')).toBeVisible({ timeout: 15_000 });
  await expect(page.getByTestId('status-state')).toHaveAttribute('data-board-state', 'idle', { timeout: 15_000 });
  await dismissConnectPrompt(page, 'cancel');
}

/** Select a board by clicking its title text, never the card's geometric center (which can land on a port chip). */
export async function selectBoard(page: Page, boardId: string): Promise<void> {
  await page.getByTestId('board-card-' + boardId).locator('.device-name').click();
}

/** Dismiss the first-use onboarding (cancel) or the reconnect prompt if either appeared after connecting. */
export async function dismissConnectPrompt(page: Page, choice: 'cancel' | 'raw' = 'cancel'): Promise<string> {
  const onboarding = page.getByTestId('onboarding-dialog');
  const reconnect = page.getByTestId('reconnect-dialog');
  const deadline = Date.now() + 6_000;
  while (Date.now() < deadline) {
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
    await page.waitForTimeout(80);
  }
  return 'none';
}

/** From an already-open onboarding dialog: choose preset, load it in Wiring, confirm Apply, and return to Heatmap. */
export async function completeOnboardingPreset(page: Page, presetKey: string): Promise<void> {
  await expect(page.getByTestId('onboarding-dialog')).toBeVisible({ timeout: 8_000 });
  await page.getByTestId('onboarding-preset').click();
  await expect(page.getByTestId('wiring-page')).toBeVisible({ timeout: 8_000 });
  await expect(page.getByTestId('wiring-preset-select')).toBeVisible({ timeout: 8_000 });
  await page.getByTestId('wiring-preset-select').selectOption(presetKey);
  await page.getByTestId('wiring-preset-load').click();
  await expect(page.getByTestId('wiring-valid')).toBeVisible({ timeout: 5_000 });
  await page.getByTestId('wiring-apply').click();
  await expect(page.getByTestId('wiring-apply-dialog')).toBeVisible();
  await page.getByTestId('wiring-apply-confirm').click();
  await expect(page.getByTestId('wiring-apply-dialog')).toHaveCount(0, { timeout: 8_000 });
  await page.getByTestId('tab-heatmap').click();
  await expect(page.getByTestId('heatmap-page')).toBeVisible();
}

/** Bind a sample that has no declared mapping by explicitly choosing a preset in the wiring editor. */
export async function bindSensorWithPreset(page: Page, sensorId: string, presetKey: string, expectedName?: string): Promise<void> {
  await page.getByTestId('sensor-select').selectOption(sensorId);
  await expect(page.getByTestId('onboarding-dialog')).toBeVisible({ timeout: 8_000 });
  await completeOnboardingPreset(page, presetKey);
  await expect(page.getByTestId('binding-summary')).toContainText(expectedName ?? '');
}

export async function bindSensor(page: Page, sensorId: string, expectedName?: string): Promise<void> {
  await page.getByTestId('sensor-select').selectOption(sensorId);
  const summary = page.getByTestId('binding-summary');
  await expect(summary).toBeVisible();
  if (expectedName) await expect(summary).toContainText(expectedName);
}

export async function startAcq(page: Page): Promise<void> {
  await page.getByTestId('start-acq').click();
  await expect(page.getByTestId('status-state')).toHaveAttribute('data-board-state', 'acquiring', { timeout: 12_000 });
}

export async function stopBoard(page: Page): Promise<void> {
  const btn = page.getByTestId('stop-board');
  if (await btn.isVisible().catch(() => false)) await btn.click();
  await expect(page.getByTestId('status-state')).toHaveAttribute('data-board-state', 'idle', { timeout: 12_000 });
}

export async function readDebug(page: Page): Promise<DebugState> {
  return (await page.evaluate(() => {
    const d = (window as unknown as { __ARRAYREADER_DEBUG__?: Record<string, any> }).__ARRAYREADER_DEBUG__;
    if (!d) {
      return {
        boards: [], recordings: [],
        replay: { active: false, demo: false, metaId: null, frameCount: 0, framesLen: 0, mappingSensor: null, defaultColumns: null, mappingRows: null, mappingCols: null, firstFrameCodes: null, firstFrameIndex: null },
        localSensors: [], localPresets: [], exportActive: false,
        serialTraffic: [], serialAttempts: [], serialPorts: [], serialFake: [], fixedBindings: [], lastConfirmed: [], fixedReview: {},
        fixedStoreState: {}, dialogs: { onboarding: false, reconnect: false, serialSwitch: false, serial: false }, toasts: []
      };
    }
    const boards = d.boards.map((b: any) => {
      const rt = d.runtimes.get(b.id);
      let sim: any = null;
      try {
        const snap = rt?.transport?.board?.snapshot?.();
        if (snap) sim = { state: snap.state, stops: snap.stops, starts: snap.starts, dropped: snap.dropped, sent: snap.sent, acquired: snap.acquired, sid: snap.sid };
      } catch { sim = null; }
      return {
        id: b.id, state: b.state, label: b.label, sourceKind: b.sourceKind,
        rawMode: Boolean(b.rawMode), trustedIdentity: Boolean(b.trustedIdentity),
        identityKey: String(b.identityKey ?? ''), physicalKey: String(b.physicalKey ?? ''),
        fixedInstall: Boolean(b.fixedInstall),
        interfaces: Array.isArray(b.interfaces) ? b.interfaces.map((x: any) => ({ role: Number(x.role), active: Boolean(x.active), present: Boolean(x.present) })) : [],
        sid: rt?.activeSession?.sid ?? null,
        sessionMappingSensor: rt?.activeSession?.mapping?.sensorId ?? null,
        sessionMappingRows: rt?.activeSession?.mapping?.rowToSensor ? Array.from(rt.activeSession.mapping.rowToSensor) : null,
        sessionMappingCols: rt?.activeSession?.mapping?.colToSensor ? Array.from(rt.activeSession.mapping.colToSensor) : null,
        bindingSensor: b.binding?.sensorId ?? null,
        bindingSensorName: b.binding?.sensorName ?? null,
        bindingRevisionId: b.binding?.revisionId ?? null,
        bindingComboId: b.binding?.comboId ?? null,
        bindingMappingId: b.binding?.mappingId ?? null,
        bindingMappingVersion: b.binding?.mappingVersion ?? null,
        bindingFingerprint: b.binding?.mappingFingerprint ?? null,
        bindingCompatLevel: b.binding?.compatLevel ?? null,
        bindingCompatAcknowledged: Boolean(b.binding?.compatAcknowledgedUtc),
        rateText: String(b.rateText ?? ''), mode: Number(b.mode ?? 0), role: Number(b.role ?? 0),
        bindingRows: b.binding?.rowToSensor ? Array.from(b.binding.rowToSensor) : null,
        bindingCols: b.binding?.colToSensor ? Array.from(b.binding.colToSensor) : null,
        framesReceived: b.framesReceived, selectedRow: Number(b.selectedRow ?? 0), selectedCol: Number(b.selectedCol ?? 0),
        droppedFrames: b.droppedFrames, badCrc: b.badCrc, badHeader: b.badHeader,
        latestFrameSeq: b.latestFrame?.seq ?? null, latestFrameLen: b.latestFrame?.codes?.length ?? null,
        latestFrameCodes: b.displayFrame?.codes ? Array.from(b.displayFrame.codes) : (b.latestFrame?.codes ? Array.from(b.latestFrame.codes) : null),
        fixedReview: b.identityKey ? (d.fixedReviewReasons?.[b.identityKey] ?? null) : null,
        sim
      };
    });
    return {
      boards,
      recordings: d.recordings.map((r: any) => ({
        id: r.id, name: r.name, status: r.status, frameCount: r.frameCount, droppedFrames: r.droppedFrames,
        defaultColumns: r.defaultColumns, firstFrameIndex: r.firstFrameIndex ?? null, lastFrameIndex: r.lastFrameIndex ?? null,
        mappingSensor: r.mapping?.sensorId ?? null, mappingRows: r.mapping?.sensorRows ?? null, mappingCols: r.mapping?.sensorCols ?? null,
        rowToSensor: r.mapping?.rowToSensor ?? null, colToSensor: r.mapping?.colToSensor ?? null,
        sessionSid: r.session?.sid ?? null, durationSeconds: r.durationSeconds, estimatedBytes: r.estimatedBytes
      })),
      replay: {
        active: d.replay.active, demo: d.replay.demo, metaId: d.replay.meta?.id ?? null,
        frameCount: d.replay.frames?.length ?? 0, framesLen: d.replay.frames?.length ?? 0,
        mappingSensor: d.replay.meta?.mapping?.sensorId ?? null, defaultColumns: d.replay.meta?.defaultColumns ?? null,
        mappingRows: d.replay.meta?.mapping?.rowToSensor ? Array.from(d.replay.meta.mapping.rowToSensor) : null,
        mappingCols: d.replay.meta?.mapping?.colToSensor ? Array.from(d.replay.meta.mapping.colToSensor) : null,
        firstFrameCodes: d.replay.frames?.[0]?.codes ? Array.from(d.replay.frames[0].codes) : null,
        firstFrameIndex: d.replay.frames?.[0]?.index ?? null
      },
      localSensors: d.localSensors.map((s: any) => s.id),
      localPresets: d.localPresets.map((p: any) => p.id),
      exportActive: Boolean(d.exportTask?.active),
      serialTraffic: Array.isArray(d.serialTraffic) ? d.serialTraffic.map((e: any) => ({ attempt: e.attempt, boardId: e.boardId, role: e.role, kind: e.kind, sid: e.sid, seq: e.seq })) : [],
      serialAttempts: d.serialAttempts && !Array.isArray(d.serialAttempts)
        ? Object.values(d.serialAttempts).map((a: any) => ({ attempt: a.attempt, boardId: a.boardId, role: a.role, kind: a.kind }))
        : Array.isArray(d.serialAttempts) ? d.serialAttempts.map((a: any) => ({ attempt: a.attempt, boardId: a.boardId, role: a.role, kind: a.kind })) : [],
      serialPorts: typeof d.serialPortsSnapshot === 'function' ? d.serialPortsSnapshot() : [],
      serialFake: typeof d.serialFake === 'function' ? d.serialFake() : [],
      fixedBindings: Object.entries(d.fixedBindings ?? {}).map(([key, r]: [string, any]) => ({
        key, sensorId: r.binding.sensorId, fingerprint: r.bindingFingerprint,
        rowToSensor: r.binding.rowToSensor, colToSensor: r.binding.colToSensor, revisionId: r.binding.revisionId, comboId: r.binding.comboId
      })),
      lastConfirmed: Object.entries(d.lastConfirmedBindings ?? {}).map(([key, e]: [string, any]) => ({ key, sensorId: e.binding.sensorId, fingerprint: e.bindingFingerprint })),
      fixedReview: JSON.parse(JSON.stringify(d.fixedReviewReasons ?? {})),
      fixedStoreState: JSON.parse(JSON.stringify(d.fixedStoreState ?? {})),
      comboChoice: d.comboChoiceDialog ? {
        open: Boolean(d.comboChoiceDialog.open), boardId: String(d.comboChoiceDialog.boardId ?? ''), sensorId: String(d.comboChoiceDialog.sensorId ?? ''),
        selectedComboId: String(d.comboChoiceDialog.selectedComboId ?? ''),
        kind: String(d.comboChoiceDialog.kind ?? ''),
        acknowledged: Boolean(d.comboChoiceDialog.acknowledged),
        choices: (d.comboChoiceDialog.choices ?? []).map((c: any) => ({
          comboId: c.comboId, comboName: c.comboName, adapter: c.adapter, revisionId: c.revisionId, revisionLabel: c.revisionLabel,
          unusedBoardRows: c.unusedBoardRows, unusedBoardCols: c.unusedBoardCols,
          sampleBoard: Object.fromEntries((c.samplePoints ?? []).map((p: any) => [p.label, p.board])),
          level: c.level, blocked: Boolean(c.blocked), unconfirmedSwipe: Boolean(c.unconfirmedSwipe), disposition: c.disposition,
          declaredBoardModels: c.declaredBoardModels ?? [], currentBoardModel: c.currentBoardModel ?? '',
          issues: c.issues ?? []
        }))
      } : undefined,
      fixedStores: { fixed: localStorage.getItem('arrayreader.web.v2.fixedBindings'), last: localStorage.getItem('arrayreader.web.v2.lastBindings') },
      dialogs: {
        onboarding: Boolean(d.onboardingDialog?.open), reconnect: Boolean(d.reconnectDialog?.open),
        serialSwitch: Boolean(d.serialControlSwitch?.open), serial: Boolean(d.serialDialog?.open)
      },
      toasts: Array.from(document.querySelectorAll('[data-testid="toast-item"]')).map((el) => (el as HTMLElement).innerText.replace(/\s+/g, ' ').trim())
    };
  })) as DebugState;
}

/** Simulate an abrupt serial cable unplug on the fake ports (test-only). */
export async function unplugSerial(page: Page, role?: number, mode?: string): Promise<number> {
  return (await page.evaluate(({ role, mode }) => {
    const d = (window as unknown as { __ARRAYREADER_DEBUG__?: Record<string, any> }).__ARRAYREADER_DEBUG__;
    return typeof d?.unplugSerial === 'function' ? Number(d.unplugSerial(role, mode)) : 0;
  }, { role, mode })) as number;
}

export async function sendSerialConnect(page: Page): Promise<void> {
  await page.getByTestId('connect-device').click();
  await expect(page.getByTestId('serial-dialog')).toBeVisible();
  await page.getByTestId('serial-connect').click();
}

export async function waitFor(page: Page, predicate: (state: DebugState) => boolean, timeout = 12_000): Promise<DebugState> {
  const start = Date.now();
  let last: DebugState | null = null;
  while (Date.now() - start < timeout) {
    last = await readDebug(page);
    if (predicate(last)) return last;
    await page.waitForTimeout(120);
  }
  throw new Error('waitFor timed out; last state: ' + JSON.stringify(last));
}

export interface CsvTable {
  bytes: Buffer;
  text: string;
  hasBom: boolean;
  columns: string[];
  rows: string[][];
  rawLines: string[];
  crlf: boolean;
}
export function parseCsvFile(file: string): CsvTable {
  const bytes = fs.readFileSync(file);
  const hasBom = bytes.length >= 3 && bytes[0] === 0xef && bytes[1] === 0xbb && bytes[2] === 0xbf;
  const text = bytes.toString('utf8').replace(/^\uFEFF/, '');
  const crlf = text.includes('\r\n');
  const rawLines = text.split('\r\n').filter((l) => l.length > 0);
  const parseLine = (line: string): string[] => {
    const out: string[] = [];
    let cur = '';
    let quoted = false;
    for (let i = 0; i < line.length; i++) {
      const ch = line[i]!;
      if (quoted) {
        if (ch === '"') {
          if (line[i + 1] === '"') { cur += '"'; i++; } else quoted = false;
        } else cur += ch;
      } else if (ch === '"') quoted = true;
      else if (ch === ',') { out.push(cur); cur = ''; }
      else cur += ch;
    }
    out.push(cur);
    return out;
  };
  const columns = parseLine(rawLines[0] ?? '');
  const rows = rawLines.slice(1).map(parseLine);
  return { bytes, text, hasBom, columns, rows, rawLines, crlf };
}

/** Save a download event into the acceptance downloads folder and return the saved path. */
export async function saveDownload(download: Download, nameOverride?: string): Promise<string> {
  const suggested = download.suggestedFilename();
  const safe = (nameOverride ?? suggested).replace(/[<>:"/\\|?*]/g, '_');
  const target = path.join(DOWNLOAD_DIR, safe);
  await download.saveAs(target);
  return target;
}

export async function downloadByClick(page: Page, selector: string, options: { timeout?: number } = {}): Promise<Download> {
  const [download] = await Promise.all([
    page.waitForEvent('download', { timeout: options.timeout ?? 30_000 }),
    page.click(selector)
  ]);
  return download;
}

export async function screenshot(page: Page, name: string): Promise<void> {
  await page.waitForTimeout(250);
  await page.screenshot({ path: path.join(SCREENSHOT_DIR, name + '.png') });
}

export function writeEvidence(name: string, data: unknown): string {
  const file = path.join(EVIDENCE_DIR, name);
  fs.writeFileSync(file, JSON.stringify(data, null, 2));
  return file;
}

// ---------------------------------------------------------------------------
// Round-2 provenance helpers
// ---------------------------------------------------------------------------
export const SIM_UID_L1A = 'C0FB1D072A25054F743E6E57';
export const SIM_UID_L1B = 'ADADC6165632461B55AA52F7';
export const SIM_UID_SIM32 = 'BB82F8A965926CF426893730';

/** Import a sensor fixture JSON through the sidebar picker and confirm the preview; returns device_id. */
export async function importSensorFixture(page: Page, filePath: string): Promise<string> {
  const [fc] = await Promise.all([page.waitForEvent('filechooser'), page.getByTestId('sensor-import').click()]);
  await fc.setFiles(filePath);
  await expect(page.getByTestId('sensor-import-dialog')).toBeVisible({ timeout: 10_000 });
  await page.getByTestId('sensor-import-confirm').click();
  await expect(page.getByTestId('sensor-import-dialog')).toHaveCount(0, { timeout: 10_000 });
  const doc = JSON.parse(fs.readFileSync(filePath, 'utf8')) as { device?: { device_id: string }; device_id?: string };
  return String(doc.device?.device_id ?? doc.device_id ?? '');
}

const R16_SEGMENTS = [
  { base: 0, start: 0, step: 0.125 },
  { base: 32000, start: 4000, step: 1 },
  { base: 53000, start: 25000, step: 25 },
  { base: 56000, start: 100000, step: 250 },
  { base: 59600, start: 1_000_000, step: 2500 },
  { base: 63200, start: 10_000_000, step: 50000 }
];
/** Mirror of R16 decode (core/protocol/r16.ts) for independent value-position checks in E2E. */
export function decodeOhmsCode(code: number): number {
  if (!Number.isInteger(code) || code < 0 || code > 65000) return Number.NaN;
  let seg = R16_SEGMENTS[0]!;
  for (let i = R16_SEGMENTS.length - 1; i >= 0; i--) {
    if (code >= R16_SEGMENTS[i]!.base) { seg = R16_SEGMENTS[i]!; break; }
  }
  return seg.start + (code - seg.base) * seg.step;
}

/** Click a heatmap canvas cell (grid coordinates 0-based in the currently displayed grid). */
export async function clickHeatmapCell(page: Page, gridRow: number, gridCol: number, rows: number, cols: number): Promise<void> {
  const box = page.locator('.canvas-box');
  await expect(box).toBeVisible();
  const bb = await box.boundingBox();
  if (!bb) throw new Error('canvas box not measurable');
  const cell = Math.max(2, Math.floor(Math.min((bb.width - 38) / cols, (bb.height - 32) / rows)));
  const gridW = cell * cols;
  const gridH = cell * rows;
  const ox = 30 + Math.max(0, Math.floor((bb.width - 38 - gridW) / 2));
  const oy = 24 + Math.max(0, Math.floor((bb.height - 32 - gridH) / 2));
  await page.mouse.click(bb.x + ox + (gridCol + 0.5) * cell, bb.y + oy + (gridRow + 0.5) * cell);
  await page.waitForTimeout(150);
}

/** Read a board-position raw code from a board-order codes array returned in debug state. */
export function rawCodeAt(codes: number[], boardCols: number, boardRow1: number, boardCol1: number): number {
  return codes[(boardRow1 - 1) * boardCols + (boardCol1 - 1)]!;
}

/** Wait until the toast host contains the given text (works for the merged compact toast too). */
export async function expectToast(page: Page, text: string, timeout = 8_000): Promise<void> {
  await expect(page.getByTestId('toast-host')).toContainText(text, { timeout });
}

/** Connect the first L1 simulator WITHOUT dismissing any onboarding/reconnect dialog (for tests that inspect those prompts). */
export async function connectL1NoDismiss(page: Page): Promise<void> {
  await skipTutorial(page);
  await page.getByTestId('welcome-choose-sim').click();
  await expect(page.getByTestId('boards-page')).toBeVisible();
  await page.getByTestId('board-start-l1').click();
  await expect(page.getByTestId('heatmap-page')).toBeVisible({ timeout: 15_000 });
  await expect(page.getByTestId('sensor-select')).toBeVisible({ timeout: 15_000 });
  await expect(page.getByTestId('status-state')).toHaveAttribute('data-board-state', 'idle', { timeout: 15_000 });
}

/** Mutate a stored local sensor record in IndexedDB (e.g. remove a revision) to simulate library drift. */
export async function mutateStoredSensor(page: Page, sensorId: string, mutation: 'remove-revision' | 'remove-combo', targetId: string): Promise<number> {
  return (await page.evaluate(async ({ sensorId, mutation, targetId }) => {
    const db = await new Promise<IDBDatabase>((resolve, reject) => {
      const req = indexedDB.open('ArrayReaderWeb_v1_default', 1);
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => reject(req.error);
    });
    try {
      return await new Promise<number>((resolve, reject) => {
        const tx = db.transaction('sensors', 'readwrite');
        const store = tx.objectStore('sensors');
        const get = store.get(sensorId);
        get.onsuccess = () => {
          const rec = get.result;
          if (!rec) { resolve(-1); return; }
          if (mutation === 'remove-revision') {
            rec.device.revisions = rec.device.revisions.filter((r: any) => r.revision_id !== targetId);
            if (rec.device.default_revision_id === targetId) rec.device.default_revision_id = '';
          } else {
            rec.device.combos = rec.device.combos.filter((c: any) => c.combo_id !== targetId);
            if (rec.device.default_combo_id === targetId) rec.device.default_combo_id = '';
          }
          store.put(rec);
        };
        tx.oncomplete = () => resolve(1);
        tx.onerror = () => reject(tx.error);
      });
    } finally {
      db.close();
    }
  }, { sensorId, mutation, targetId })) as number;
}

/** Read the raw JSON of a localStorage key. */
export async function readLocal(page: Page, key: string): Promise<string | null> {
  return (await page.evaluate((k) => localStorage.getItem(k), key)) as string | null;
}

/** Write raw JSON to a localStorage key. */
export async function writeLocal(page: Page, key: string, value: string | null): Promise<void> {
  await page.evaluate(({ k, v }) => { if (v === null) localStorage.removeItem(k); else localStorage.setItem(k, v); }, { k: key, v: value });
}

/** Create a local sample via the editor (optional curve) and return its device id. */
export async function createLocalSample(page: Page, opts: { name: string; rows: number; cols: number; short?: string; points?: string; revisionId?: string }): Promise<string> {
  // Clicking the already-active activity icon toggles the sidebar; only navigate when Sensors is not already shown.
  if (!(await page.getByTestId('sensors-page').isVisible().catch(() => false))) {
    await page.getByTestId('activity-sensors').click();
  }
  await expect(page.getByTestId('sensors-page')).toBeVisible();
  await page.getByTestId('library-sensor-new').click();
  await expect(page.getByTestId('sensor-editor')).toBeVisible();
  await page.getByTestId('sensor-editor-name').fill(opts.name);
  if (opts.short) await page.getByTestId('sensor-editor-shortcode').fill(opts.short);
  await page.getByTestId('sensor-editor-rows').fill(String(opts.rows));
  await page.getByTestId('sensor-editor-cols').fill(String(opts.cols));
  if (opts.revisionId) await page.getByTestId('sensor-editor-revid').fill(opts.revisionId);
  if (opts.points) await page.getByTestId('sensor-editor-points').fill(opts.points);
  await page.getByTestId('sensor-editor-save').click();
  await expect(page.getByTestId('sensor-editor')).toHaveCount(0, { timeout: 10_000 });
  const state = await readDebug(page);
  const created = state.localSensors[state.localSensors.length - 1]!;
  return created;
}

/** Mirror UI ohm formatting for inspector value assertions. */
export function formatOhmsExpected(ohms: number): string {
  if (!Number.isFinite(ohms)) return '—';
  if (ohms >= 1_000_000) return (ohms / 1_000_000).toFixed(2) + ' MΩ';
  if (ohms >= 1000) return (ohms / 1000).toFixed(2) + ' kΩ';
  return ohms.toFixed(1) + ' Ω';
}

// ---------------------------------------------------------------------------
// Round-3 helpers: raw sensor storage, legacy migration setup, combo mutation, synthetic recordings
// ---------------------------------------------------------------------------
export async function readStoredSensorRaw(page: Page, sensorId: string): Promise<any> {
  return (await page.evaluate(async (id) => {
    const db = await new Promise<IDBDatabase>((resolve, reject) => {
      const req = indexedDB.open('ArrayReaderWeb_v1_default', 1);
      req.onsuccess = () => resolve(req.result); req.onerror = () => reject(req.error);
    });
    try {
      return await new Promise((resolve, reject) => {
        const tx = db.transaction('sensors', 'readonly');
        const get = tx.objectStore('sensors').get(id);
        get.onsuccess = () => resolve(get.result ?? null);
        get.onerror = () => reject(get.error);
      });
    } finally { db.close(); }
  }, sensorId)) as any;
}

export async function writeStoredSensorRaw(page: Page, record: any): Promise<void> {
  await page.evaluate(async (rec) => {
    const db = await new Promise<IDBDatabase>((resolve, reject) => {
      const req = indexedDB.open('ArrayReaderWeb_v1_default', 1);
      req.onsuccess = () => resolve(req.result); req.onerror = () => reject(req.error);
    });
    try {
      await new Promise<void>((resolve, reject) => {
        const tx = db.transaction('sensors', 'readwrite');
        tx.objectStore('sensors').put(rec);
        tx.oncomplete = () => resolve(); tx.onerror = () => reject(tx.error);
      });
    } finally { db.close(); }
  }, record);
}

/** Mutate a stored combo's real content (rename or row mapping) to simulate library drift. */
export async function mutateStoredSensorCombo(page: Page, sensorId: string, comboId: string, mutation: 'rename' | 'reverse-rows' | 'remove'): Promise<number> {
  return (await page.evaluate(async ({ sensorId, comboId, mutation }) => {
    const db = await new Promise<IDBDatabase>((resolve, reject) => {
      const req = indexedDB.open('ArrayReaderWeb_v1_default', 1);
      req.onsuccess = () => resolve(req.result); req.onerror = () => reject(req.error);
    });
    try {
      return await new Promise<number>((resolve, reject) => {
        const tx = db.transaction('sensors', 'readwrite');
        const store = tx.objectStore('sensors');
        let outcome = 0;
        const get = store.get(sensorId);
        get.onsuccess = () => {
          const rec = get.result;
          if (!rec) { outcome = -1; return; }
          const combo = (rec.device.combos ?? []).find((c: any) => c.combo_id === comboId);
          if (!combo) { outcome = -2; return; }
          if (mutation === 'remove') rec.device.combos = rec.device.combos.filter((c: any) => c.combo_id !== comboId);
          else if (mutation === 'rename') combo.name = String(combo.name || '') + ' (changed)';
          else if (mutation === 'reverse-rows') {
            const snap = combo.wiring?.snapshot;
            if (snap && Array.isArray(snap.row_to_sensor)) snap.row_to_sensor = [...snap.row_to_sensor].reverse();
          }
          store.put(rec);
          outcome = 1;
        };
        tx.oncomplete = () => resolve(outcome);
        tx.onerror = () => reject(tx.error);
      });
    } finally { db.close(); }
  }, { sensorId, comboId, mutation })) as number;
}

/** Seed a synthetic saved 12×12 recording (N frames) into IndexedDB; caller reloads and opens it for CSV export. */
export async function seedSyntheticRecording(page: Page, opts: { id: string; frameCount: number; binding: any; name?: string }): Promise<{ meta: any }> {
  return (await page.evaluate(async ({ id, N, binding, name }) => {
    const db = await new Promise<IDBDatabase>((resolve, reject) => {
      const req = indexedDB.open('ArrayReaderWeb_v1_default', 1);
      req.onsuccess = () => resolve(req.result); req.onerror = () => reject(req.error);
    });
    const now = Date.now();
    const baseEpochUs = now * 1000;
    const board = { key: 'sim:1:L1-A', label: 'L1 V1-mini #6E57', model: 1, modelLabel: 'L1 V1-mini', rows: 12, cols: 12, mapId: 1, protocolMinor: 1, sourceKind: 'sim', simulated: true, role: 1, firmwareVersion: '1.2.0', hardwareVersion: 'V1-mini', uidShort: '6E57', boot: 123 };
    const session = { sid: 9, mode: 2, direction: 'FWD', requestedMhz: 500000, ackMhz: 500000, startedUtc: new Date(now).toISOString(), startedEpochUs: baseEpochUs, single: false };
    const meta = {
      id, blobId: id, format: 'arrayreader.web.recording/1', status: 'saved', origin: 'web',
      name: name ?? ('合成记录 ' + N + ' 帧'), notes: 'Synthetic recording generated in-browser for CSV tests; deterministic synthetic codes, no real data.',
      createdAt: new Date(now).toISOString(), endedAt: new Date(now + (N - 1) * 2).toISOString(), savedAt: new Date(now + (N - 1) * 2).toISOString(),
      sourceKind: 'sim', simulated: true, board, session, mapping: binding, tempSources: [],
      frameCount: N, droppedFrames: 0, durationSeconds: (N - 1) * 0.002,
      firstHostRelUs: 0, lastHostRelUs: (N - 1) * 2000, firstHostEpochUs: baseEpochUs, lastHostEpochUs: baseEpochUs + (N - 1) * 2000,
      startDeviceUsRaw: 0, lastDeviceUsRaw: ((N - 1) * 2000) >>> 0,
      estimatedBytes: N * (288 + 130), defaultColumns: 86, dataLength: 288, firstFrameIndex: 0, lastFrameIndex: N - 1
    };
    await new Promise<void>((resolve, reject) => {
      const tx = db.transaction('recordings', 'readwrite'); tx.objectStore('recordings').put(meta);
      tx.oncomplete = () => resolve(); tx.onerror = () => reject(tx.error);
    });
    const BATCH = 4000;
    for (let start = 0; start < N; start += BATCH) {
      const end = Math.min(N, start + BATCH);
      await new Promise<void>((resolve, reject) => {
        const tx = db.transaction('frames', 'readwrite');
        const store = tx.objectStore('frames');
        for (let i = start; i < end; i++) {
          const codes = new Uint16Array(144);
          for (let p = 0; p < 144; p++) codes[p] = 1000 + ((i * 7 + p * 13) % 60000);
          store.put({ index: i, seq: 1000 + i, deviceUsRaw: (i * 2000) >>> 0, hostRelUs: i * 2000, hostEpochUs: baseEpochUs + i * 2000, codes }, [id, i]);
        }
        tx.oncomplete = () => resolve(); tx.onerror = () => reject(tx.error);
      });
    }
    db.close();
    return { meta };
  }, { id: opts.id, N: opts.frameCount, binding: opts.binding, name: opts.name ?? null })) as { meta: any };
}

export async function readBoardBinding(page: Page): Promise<any> {
  return (await page.evaluate(() => {
    const d = (window as unknown as { __ARRAYREADER_DEBUG__?: Record<string, any> }).__ARRAYREADER_DEBUG__;
    return d?.boards?.[0]?.binding ? JSON.parse(JSON.stringify(d.boards[0].binding)) : null;
  })) as any;
}

export async function readCsvSourcePerf(page: Page): Promise<any> {
  return (await page.evaluate(() => {
    const d = (window as unknown as { __ARRAYREADER_DEBUG__?: Record<string, any> }).__ARRAYREADER_DEBUG__;
    return d?.csvSourcePerf ? JSON.parse(JSON.stringify(d.csvSourcePerf)) : null;
  })) as any;
}

export async function readExportPerf(page: Page): Promise<any> {
  return (await page.evaluate(() => {
    const d = (window as unknown as { __ARRAYREADER_DEBUG__?: Record<string, any> }).__ARRAYREADER_DEBUG__;
    return d?.exportTask?.perf ? JSON.parse(JSON.stringify(d.exportTask.perf)) : null;
  })) as any;
}

/** Wait until a board has at least minFrames, pause live view, return the displayed frame codes and state. */
export async function pauseAndRead(page: Page, minFrames = 8): Promise<{ codes: number[]; state: DebugState }> {
  let st = await readDebug(page);
  const start = Date.now();
  while (st.boards[0]!.framesReceived < minFrames && Date.now() - start < 12_000) {
    await page.waitForTimeout(120);
    st = await readDebug(page);
  }
  await page.getByTestId('live-pause').click();
  await page.waitForTimeout(250);
  st = await readDebug(page);
  return { codes: st.boards[0]!.latestFrameCodes!, state: st };
}

/** Export the frozen current frame through File -> Export current data (browser download). */
export async function exportCurrentCsv(page: Page, fileName: string): Promise<{ path: string; columns: string[]; rows: string[][]; text: string }> {
  await page.getByTestId('menu-file').click();
  await page.getByTestId('cmd-file.export_current').click();
  await expect(page.getByTestId('csv-page')).toBeVisible();
  await expect(page.getByTestId('csv-columns')).not.toHaveText('—', { timeout: 15_000 });
  const dl = await downloadByClick(page, '[data-testid="csv-export-download"]', { timeout: 30_000 });
  const out = await saveDownload(dl, fileName);
  const table = parseCsvFile(out);
  return { path: out, columns: table.columns, rows: table.rows, text: table.text };
}

// ---------------------------------------------------------------------------
// Round-4 provenance helpers: serial stand-in control and applicability diagnostics
// ---------------------------------------------------------------------------
export async function setSerialMode(page: Page, mode: string): Promise<void> {
  await page.evaluate((m: string) => { (window as unknown as { __ARRAYREADER_TEST__: Record<string, unknown> }).__ARRAYREADER_TEST__.serialMode = m; }, mode);
}

/** Connect the serial stand-in from the top bar (caller should openApp with { serialMode }). */
export async function serialConnect(page: Page): Promise<void> {
  await page.getByTestId('connect-device').click();
  await expect(page.getByTestId('serial-dialog')).toBeVisible();
  await page.getByTestId('serial-connect').click();
  await expect(page.getByTestId('serial-dialog')).toHaveCount(0, { timeout: 15_000 });
  await expect(page.getByTestId('heatmap-page')).toBeVisible({ timeout: 15_000 });
}

export function attemptKinds(state: DebugState, attempt: number): string[] {
  return state.serialTraffic.filter((e) => e.attempt === attempt).map((e) => e.kind);
}

/** Round 4: run the app's own applicability scan for a board+sample (test-only debug hook). */
export async function assessCombos(page: Page, boardId: string, sensorId: string): Promise<any> {
  return page.evaluate(({ b, s }) => {
    const d = (window as unknown as { __ARRAYREADER_DEBUG__?: Record<string, any> }).__ARRAYREADER_DEBUG__;
    return typeof d?.evaluateCombos === 'function' ? d.evaluateCombos(b, s) : null;
  }, { b: boardId, s: sensorId });
}

/** Round 4: current binding's applicability (level/issues/acknowledged). */
export async function bindingCompat(page: Page, boardId: string): Promise<any> {
  return page.evaluate((b) => {
    const d = (window as unknown as { __ARRAYREADER_DEBUG__?: Record<string, any> }).__ARRAYREADER_DEBUG__;
    return typeof d?.bindingCompat === 'function' ? d.bindingCompat(b) : null;
  }, boardId);
}

/** Round 4: recompute app fingerprints when injecting/modifying frozen fixed/last records or combos. */
export async function debugFingerprint(page: Page, kind: 'combo' | 'revision' | 'binding', value: unknown): Promise<string> {
  return page.evaluate(({ k, v }) => {
    const d = (window as unknown as { __ARRAYREADER_DEBUG__?: Record<string, any> }).__ARRAYREADER_DEBUG__;
    const fn = k === 'combo' ? d?.fingerprintCombo : k === 'revision' ? d?.fingerprintRevision : d?.fingerprintBinding;
    return typeof fn === 'function' ? String(fn(v)) : '';
  }, { k: kind, v: value });
}
