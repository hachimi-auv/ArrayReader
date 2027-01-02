// R8 display benchmark: 60 s acquisition + rendering + recording runs against the V1.1 simulator in
// headless Chrome. Measures announced rate, actual received/parsed frames, recorded frames, drawn frames,
// display-skipped frames, data drops, draw intervals, long tasks and receive-to-draw latency quantiles.
// 显示性能基准：在 headless Chrome 中对 V1.1 模拟器跑 60 秒采集/渲染/录制，分别统计公告率、实际收包/解析、
// 记录条数、渲染条数、显示跳过、数据缺帧、帧间隔、长任务与收帧→显示延迟分位数。
//
// Boundary / 边界：自动化、离屏（headless Chromium，无真实高刷屏）、仅模拟器（无实板）。结果不代表实屏呈现或
// 实板时序；公告/设计速率按协议表，实际收包/渲染以本脚本实测为准。
//
// Usage / 用法:
//   node scripts/bench-r8.mjs --plan pilot --duration 3 --dist dist-bench --port 4188
//   node scripts/bench-r8.mjs --plan core --duration 60 --dist dist-bench --label r8-core-60s
// Options: --plan core|full|rates|caps, --rates, --caps, --rate-cap, --cap-rate, --trend on|off,
//          --chrome default|unthrottled, --headful true|false, --out <dir>, --label <name>
import { chromium } from '@playwright/test';
import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';
import crypto from 'node:crypto';
import os from 'node:os';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const WEB = path.resolve(HERE, '..');
const PLATFORM_ROOT = path.resolve(WEB, '../..');
const DEFAULT_OUT = path.resolve(PLATFORM_ROOT, '08_验证/待复验/双固件与高速采集01/W/perf');
const APP_BASE = '/ArrayReader/';

function parseArgs(argv) {
  const out = {};
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (!a.startsWith('--')) continue;
    const key = a.slice(2);
    const next = argv[i + 1];
    if (next !== undefined && !next.startsWith('--')) { out[key] = next; i++; } else out[key] = 'true';
  }
  return out;
}

const args = parseArgs(process.argv.slice(2));
const PLAN = String(args.plan || 'core');
const DURATION_S = Math.max(1, Number(args.duration || 60));
const TREND = String(args.trend ?? 'on') !== 'off';
const DIST = path.resolve(String(args.dist || path.join(WEB, 'dist-bench')));
const PORT = Number(args.port || 4188);
const OUT_DIR = path.resolve(String(args.out || DEFAULT_OUT));
const RATE_CAP = String(args['rate-cap'] || '120');
const CAP_RATE = String(args['cap-rate'] || '500');
const CAPS = String(args.caps || '30,60,120,200').split(',').map((s) => s.trim()).filter(Boolean);
const RATES = String(args.rates || '10,100,500,975.609,1876.172').split(',').map((s) => s.trim()).filter(Boolean);
const CHROME_MODE = String(args.chrome || 'default');
const HEADFUL = String(args.headful || 'false') === 'true';
const STAMP = new Date().toISOString().replace(/[-:]/g, '').replace(/\..*$/, '').replace('T', '-');
const LABEL = String(args.label || `${PLAN}-${DURATION_S}s-${STAMP}`);

const RATE_DEFS = {
  '10': { key: '10', sourceLabel: 'P2 10 Hz ×32 (id1)', advertisedHz: 10, advertisedMhz: 10000, variant: 'h743', strategy: 'precision', profileId: 1, mode: 'P2', n: 32, experimental: false },
  '100': { key: '100', sourceLabel: 'P2 100 Hz ×5 (id4)', advertisedHz: 100, advertisedMhz: 100000, variant: 'h743', strategy: 'precision', profileId: 4, mode: 'P2', n: 5, experimental: false },
  '500': { key: '500', sourceLabel: 'P2 500 Hz ×1 (id7)', advertisedHz: 500, advertisedMhz: 500000, variant: 'h743', strategy: 'precision', profileId: 7, mode: 'P2', n: 1, experimental: false },
  '975.609': { key: '975.609', sourceLabel: 'F 975.609 Hz ×1 (id8, experimental)', advertisedHz: 975.609, advertisedMhz: 975609, variant: 'h743-exp', strategy: 'high-speed', profileId: 8, mode: 'F', n: 1, experimental: true },
  '1876.172': { key: '1876.172', sourceLabel: 'U 1876.172 Hz ×1 (id9, experimental)', advertisedHz: 1876.172, advertisedMhz: 1876172, variant: 'h743-exp', strategy: 'extreme', profileId: 9, mode: 'U', n: 1, experimental: true }
};

function rateDef(key) {
  const n = Number(key);
  if (Math.abs(n - 975.609) <= 1 || (n >= 1000 && Math.abs(n - 970) <= 40)) return RATE_DEFS['975.609'];
  if (Math.abs(n - 1876.172) <= 1 || n >= 2000) return RATE_DEFS['1876.172'];
  const found = RATE_DEFS[String(n)];
  if (!found) throw new Error('Unknown source rate: ' + key);
  return found;
}

function normalizeDisplaySetting(value) {
  if (value === 'auto') return 'auto';
  const n = Number(value);
  return Number.isFinite(n) && n > 0 ? String(Math.round(n)) : 'auto';
}

function buildCells() {
  const cells = [];
  const add = (sourceKey, displaySetting, purpose) => {
    const def = rateDef(sourceKey);
    const setting = normalizeDisplaySetting(displaySetting);
    const key = `rate:${def.key}|display:${setting}`;
    if (cells.some((c) => c.key === key)) return;
    cells.push({ key, def, displaySetting: setting, purpose });
  };
  if (PLAN === 'full') {
    for (const r of RATES) for (const cap of CAPS) add(r, cap, 'matrix');
  } else if (PLAN === 'rates') {
    for (const r of RATES) add(r, RATE_CAP, 'rate');
  } else if (PLAN === 'caps') {
    for (const cap of CAPS) add(CAP_RATE, cap, 'cap');
  } else {
    for (const r of RATES) add(r, RATE_CAP, 'rate');
    for (const cap of CAPS) add(CAP_RATE, cap, 'cap');
  }
  return cells;
}

const MIME = {
  '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.mjs': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8', '.json': 'application/json; charset=utf-8', '.webmanifest': 'application/manifest+json; charset=utf-8',
  '.png': 'image/png', '.ico': 'image/x-icon', '.svg': 'image/svg+xml', '.woff2': 'font/woff2', '.txt': 'text/plain; charset=utf-8',
  '.bin': 'application/octet-stream'
};

function startStaticServer(distDir, port) {
  return new Promise((resolve, reject) => {
    const server = http.createServer((req, res) => {
      try {
        const url = new URL(req.url || '/', `http://127.0.0.1:${port}`);
        if (!url.pathname.startsWith(APP_BASE)) { res.writeHead(404); res.end('not found'); return; }
        let rel = decodeURIComponent(url.pathname.slice(APP_BASE.length));
        if (!rel || rel.endsWith('/')) rel += 'index.html';
        let file = path.normalize(path.join(distDir, rel));
        if (!file.startsWith(distDir + path.sep) && file !== distDir) { res.writeHead(403); res.end('forbidden'); return; }
        if (!fs.existsSync(file) || !fs.statSync(file).isFile()) {
          if (rel === 'index.html' || !path.extname(rel)) file = path.join(distDir, 'index.html');
          else { res.writeHead(404); res.end('not found'); return; }
        }
        const noCache = rel === 'index.html' || rel === 'sw.js' || rel.endsWith('.webmanifest');
        res.writeHead(200, {
          'Content-Type': MIME[path.extname(file).toLowerCase()] || 'application/octet-stream',
          'Content-Length': fs.statSync(file).size,
          'Cache-Control': noCache ? 'no-cache' : 'public, max-age=31536000, immutable'
        });
        fs.createReadStream(file).pipe(res);
      } catch (error) { res.writeHead(500); res.end(String(error)); }
    });
    server.on('error', reject);
    server.listen(port, '127.0.0.1', () => resolve(server));
  });
}

/** Start the static server on the requested port, falling back to nearby ports if it is occupied by a stale pilot. */
async function startStaticServerWithFallback(distDir, preferredPort) {
  let lastError = null;
  for (let offset = 0; offset < 12; offset++) {
    const port = preferredPort + offset;
    try {
      const server = await startStaticServer(distDir, port);
      return { server, port };
    } catch (error) {
      lastError = error;
      if (error && error.code === 'EADDRINUSE') continue;
      throw error;
    }
  }
  throw lastError || new Error('no free port');
}

function sha256File(file) {
  return crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex');
}

function snapshotDist(copyDir, sourceDir) {
  const assetsDir = path.join(copyDir, 'assets');
  const assets = fs.existsSync(assetsDir) ? fs.readdirSync(assetsDir).filter((f) => /\.(js|css)$/.test(f)).sort() : [];
  return {
    source: sourceDir,
    servedCopy: copyDir,
    indexHtmlSha256: sha256File(path.join(copyDir, 'index.html')),
    assets: assets.map((f) => ({ file: f, sha256: sha256File(path.join(assetsDir, f)), bytes: fs.statSync(path.join(assetsDir, f)).size })),
    files: fs.readdirSync(copyDir).length
  };
}

function copyDist(source, target) {
  fs.rmSync(target, { recursive: true, force: true });
  fs.cpSync(source, target, { recursive: true });
  return target;
}

function round(v, digits = 2) {
  if (v === null || v === undefined || !Number.isFinite(Number(v))) return null;
  const f = 10 ** digits;
  return Math.round(Number(v) * f) / f;
}

function median(values) {
  const arr = values.filter((v) => Number.isFinite(v)).sort((a, b) => a - b);
  if (arr.length === 0) return null;
  return arr[Math.floor(arr.length / 2)];
}

const SAMPLE_JS = `(boardId) => {
  const d = window.__ARRAYREADER_DEBUG__;
  if (!d) return null;
  const b = (boardId && d.boards.find((x) => x.id === boardId)) || d.boards[d.boards.length - 1];
  if (!b) return null;
  const rt = d.runtimes.get(b.id);
  let metrics = null;
  try { metrics = rt ? rt.getMetrics() : null; } catch {}
  let sim = null;
  try {
    const s = rt && rt.transport && rt.transport.board ? rt.transport.board.snapshot() : null;
    if (s) sim = { state: s.state, acquired: s.acquired, sent: s.sent, dropped: s.dropped, starts: s.starts, stops: s.stops, profileId: s.profileId, profileN: s.profileN, matricesTotal: s.matricesTotal, invalidFrame: s.invalidFrame, dropTx: s.dropTx, backlogDropped: s.backlogDropped, backlogEvents: s.backlogEvents, peakPollFrames: s.peakPollFrames };
  } catch {}
  let display = null;
  try { display = d.displayStats ? d.displayStats(b.id) : null; } catch {}
  return {
    t: performance.now(),
    board: { id: b.id, state: b.state, strategy: b.strategy, profileId: b.profileId, rateText: b.rateText, rawMode: b.rawMode, framesReceived: b.framesReceived, droppedFrames: b.droppedFrames, effectiveFps: b.effectiveFps, displayIndex: b.displayFrame ? b.displayFrame.index : null, renderFps: b.renderFps, displaySkipped: b.displaySkipped, targetHz: b.displayTargetHz, detectedHz: b.displayDetectedHz, activeRecordingId: b.activeRecordingId || null, lastError: b.lastError || null },
    metrics: metrics ? { framesReceived: metrics.framesReceived, droppedFrames: metrics.droppedFrames, invalidFrames: metrics.invalidFrames, badCrc: metrics.badCrc, badHeader: metrics.badHeader, effectiveFps: metrics.effectiveFps, lateDuplicates: metrics.lateDuplicates } : null,
    display,
    sim,
    longtasks: window.__BENCH_LT__ || null,
    memory: performance.memory ? { usedJSHeapSize: performance.memory.usedJSHeapSize, totalJSHeapSize: performance.memory.totalJSHeapSize } : null
  };
}`;

async function sampleState(page, boardId) {
  return page.evaluate(`(${SAMPLE_JS})(${JSON.stringify(boardId)})`);
}

async function waitForDebug(page) {
  await page.waitForFunction(() => Boolean(window.__ARRAYREADER_DEBUG__), null, { timeout: 20000 });
}

async function setDisplaySetting(page, setting) {
  await page.getByTestId('activity-settings').click();
  const select = page.getByTestId('settings-display-refresh');
  await select.waitFor({ timeout: 8000 });
  await select.selectOption(String(setting));
  await page.getByTestId('settings-close').click();
  await page.waitForTimeout(150);
}

async function ensureExperimentalProfiles(page) {
  await page.getByTestId('activity-settings').click();
  const box = page.getByTestId('settings-experimental-profiles');
  await box.waitFor({ timeout: 8000 });
  const checked = await box.isChecked();
  if (!checked) await box.check();
  await page.getByTestId('settings-close').click();
  await page.waitForTimeout(150);
  return !checked;
}

async function runCell(context, cell, env, durationSec = DURATION_S) {
  const def = cell.def;
  const errors = [];
  const page = await context.newPage();
  const onPageError = (e) => errors.push('PAGEERROR ' + e.message);
  const onConsole = (m) => { if (m.type() === 'error') errors.push('CONSOLE ' + m.text()); };
  page.on('pageerror', onPageError);
  page.on('console', onConsole);
  const record = { key: cell.key, purpose: cell.purpose, def, displaySetting: cell.displaySetting, startedAt: new Date().toISOString() };
  try {
    await page.goto(env.appUrl, { waitUntil: 'domcontentloaded' });
    await page.getByTestId('welcome-page').waitFor({ timeout: 20000 });
    await waitForDebug(page);
    const skip = page.getByTestId('welcome-skip-tutorial');
    if (await skip.isVisible().catch(() => false)) await skip.click();
    // Fresh browser context per cell: enable experimental F/U profiles and set the display cap through the real dialogs.
    // 每个单元使用全新浏览器上下文（隔离 IndexedDB/内存）：通过真实设置对话框开启实验档并设置显示上限。
    await ensureExperimentalProfiles(page);
    await setDisplaySetting(page, cell.displaySetting);
    const setup = await page.evaluate(async (d) => {
      const dbg = window.__ARRAYREADER_DEBUG__;
      await dbg.workbench.addSimBoard('l1', { variant: d.variant, ephemeral: true, silent: true });
      const b = dbg.boards[dbg.boards.length - 1];
      const id = b.id;
      let selected = true;
      if (d.strategy === 'precision') {
        dbg.workbench.selectBoardProfile(id, d.profileId);
        selected = b.profileId === d.profileId;
      } else {
        selected = await dbg.workbench.selectBoardStrategy(id, d.strategy);
        dbg.workbench.acknowledgeExperimental(id, d.strategy, true);
      }
      let summary = null;
      try { const s = dbg.workbench.profileSummaryForBoard(b); summary = { strategy: s.strategy, profileId: s.profileId, n: s.n, actualMhz: s.actualMhz, modeName: s.modeName, available: s.available, reasonKey: s.reasonKey || null }; } catch {}
      return {
        id, selected, strategy: b.strategy, profileId: b.profileId, experimentalAck: b.experimentalAck,
        profileEntries: (b.profileEntries || []).map((e) => ({ id: e.id, mode: e.mode, n: e.n, flags: e.flags, actualMhz: e.actualMhz, spanUs: e.spanUs })),
        summary, info: b.info ? { firmwareVersion: b.info.firmwareVersion, target: b.info.identity ? b.info.identity.target : null, observed: b.info.identity ? b.info.identity.observed : null, identityStatus: b.info.identity ? b.info.identity.status : null } : null
      };
    }, def);
    record.setup = setup;
    await page.getByTestId('heatmap-page').waitFor({ timeout: 15000 });
    await page.waitForFunction((id) => { const d = window.__ARRAYREADER_DEBUG__; const b = d.boards.find((x) => x.id === id); return Boolean(b && b.info && b.state === 'idle'); }, setup.id, { timeout: 15000 });
    const idleSnap = await sampleState(page, setup.id);
    record.idleDisplay = idleSnap ? { targetHz: idleSnap.display ? idleSnap.display.targetHz : null, detectedHz: idleSnap.display ? idleSnap.display.detectedHz : null, setting: idleSnap.display ? idleSnap.display.setting : null, boardTargetHz: idleSnap.board.targetHz, boardDetectedHz: idleSnap.board.detectedHz } : null;
    // Start acquisition through the normal UI button. / 通过正常 UI 按钮启动采集。
    await page.getByTestId('start-acq').click();
    await page.waitForFunction((id) => { const d = window.__ARRAYREADER_DEBUG__; const b = d.boards.find((x) => x.id === id); return Boolean(b && (b.state === 'acquiring' || b.state === 'single')); }, setup.id, { timeout: 15000 });
    await page.waitForFunction((id) => { const d = window.__ARRAYREADER_DEBUG__; const b = d.boards.find((x) => x.id === id); const rt = d.runtimes.get(id); return Boolean(b && b.displayFrame && rt && rt.getMetrics().framesReceived > 0); }, setup.id, { timeout: 15000 });
    await page.waitForTimeout(350);
    let trendInfo = null;
    if (TREND) {
      try {
        await page.getByTestId('btn-trend').click({ timeout: 6000 });
        await page.waitForFunction(() => { const el = document.querySelector('[data-testid="trend-chart"]'); return Boolean(el && Number(el.getAttribute('data-samples') || '0') > 0); }, null, { timeout: 8000 });
        trendInfo = await page.evaluate(() => { const el = document.querySelector('[data-testid="trend-chart"]'); return el ? { samples: Number(el.getAttribute('data-samples') || 0), buckets: Number(el.getAttribute('data-buckets') || 0), gaps: Number(el.getAttribute('data-gaps') || 0), peakToPeak: el.getAttribute('data-peak-to-peak'), capHz: el.getAttribute('data-cap-hz'), canvases: el.querySelectorAll('canvas').length } : null; });
      } catch (e) { trendInfo = { error: String(e && e.message ? e.message : e) }; }
    }
    record.trend = { enabled: TREND, info: trendInfo };
    // Reset page long-task observer and begin recording, then take the measurement start snapshot.
    await page.evaluate(() => { window.__BENCH_LT__ = { count: 0, totalMs: 0, maxMs: 0, entries: [] }; });
    const beforeRecord = await sampleState(page, setup.id);
    await page.getByTestId('live-record').click();
    await page.waitForFunction((id) => { const d = window.__ARRAYREADER_DEBUG__; const b = d.boards.find((x) => x.id === id); return Boolean(b && b.activeRecordingId); }, setup.id, { timeout: 10000 });
    await page.waitForTimeout(150);
    const windowStart = await sampleState(page, setup.id);
    record.recordingStartError = null;
    const series = [];
    const t0 = windowStart.t;
    while (true) {
      const snap = await sampleState(page, setup.id);
      if (!snap) break;
      series.push({
        elapsedSec: round((snap.t - t0) / 1000, 2),
        received: snap.metrics ? snap.metrics.framesReceived : null,
        receivedFps: snap.metrics ? round(snap.metrics.effectiveFps, 1) : null,
        drawn: snap.display ? snap.display.drawnFrames : null,
        renderFps: snap.display ? round(snap.display.renderFps, 1) : null,
        skipped: snap.display ? snap.display.displaySkipped : null,
        dropped: snap.metrics ? snap.metrics.droppedFrames : null,
        longTasks: snap.display ? snap.display.longTasks : null,
        heapMB: snap.memory ? round(snap.memory.usedJSHeapSize / 1048576, 1) : null
      });
      if ((snap.t - t0) / 1000 >= durationSec) break;
      await page.waitForTimeout(Math.max(200, Math.min(1000, durationSec * 1000 - (snap.t - t0))));
    }
    const preStop = await sampleState(page, setup.id);
    // Capture the active recording id before stopping so the meta lookup is exact even though recordings
    // persisted in IndexedDB accumulate across cells in this browser context.
    // 停止前记录 activeRecordingId，按 id 精确读取录制 meta（上下文内 IndexedDB 跨单元累积，不能取首尾）。
    const recordingId = preStop && preStop.board ? preStop.board.activeRecordingId : null;
    await page.getByTestId('live-stop-record').click();
    await page.getByTestId('record-stop-dialog').waitFor({ state: 'visible', timeout: 10000 });
    await page.waitForTimeout(350);
    const rec = await page.evaluate((rid) => {
      const d = window.__ARRAYREADER_DEBUG__;
      const rs = d.recordings || [];
      const meta = (rid && rs.find((r) => r.id === rid)) || rs.find((r) => r.status === 'draft' && r.id === rid) || rs[0];
      if (!meta) return null;
      return {
        id: meta.id, status: meta.status, frameCount: meta.frameCount, droppedFrames: meta.droppedFrames, durationSeconds: meta.durationSeconds, estimatedBytes: meta.estimatedBytes, defaultColumns: meta.defaultColumns,
        firstFrameIndex: meta.firstFrameIndex ?? null, lastFrameIndex: meta.lastFrameIndex ?? null,
        session: meta.session ? { sid: meta.session.sid, strategy: meta.session.strategy ?? null, profileId: meta.session.profileId ?? null, profileN: meta.session.profileN ?? null, profileFlags: meta.session.profileFlags ?? null, actualMhz: meta.session.actualMhz ?? null, polarity: meta.session.polarity ?? null, mode: meta.session.mode, ackMhz: meta.session.ackMhz } : null,
        anomalies: meta.anomalies || null, profileStatus: meta.profileStatus || null
      };
    }, recordingId);
    await page.getByTestId('record-stop-later').click();
    await page.waitForTimeout(150);
    const recStopSnap = await sampleState(page, setup.id);
    await page.getByTestId('live-stop').click();
    await page.waitForFunction((id) => { const d = window.__ARRAYREADER_DEBUG__; const b = d.boards.find((x) => x.id === id); return Boolean(b && b.state === 'idle'); }, setup.id, { timeout: 15000 });
    await page.waitForTimeout(250);
    const postStop = await sampleState(page, setup.id);
    record.raw = { beforeRecord, windowStart, preStop, rec, recStopSnap, postStop };
    record.series = series;
    record.recording = rec;
    record.errors = errors.slice(0, 10);
    record.ok = true;
  } catch (error) {
    record.ok = false;
    record.error = String(error && error.stack ? error.stack : error);
    record.errors = errors.slice(0, 10);
    try { record.raw = { preStop: await sampleState(page, null) }; } catch {}
  } finally {
    page.off('pageerror', onPageError);
    page.off('console', onConsole);
  }
  return record;
}

function summarizeCell(record, env) {
  if (!record.ok || !record.raw || !record.raw.windowStart || !record.raw.preStop) {
    return { key: record.key, purpose: record.purpose, ok: false, error: record.error || 'no data', displaySetting: record.displaySetting, sourceLabel: record.def.sourceLabel, advertisedHz: record.def.advertisedHz };
  }
  const { windowStart, preStop, rec } = record.raw;
  const start = windowStart;
  const end = preStop;
  const elapsedSec = Math.max(0.001, (end.t - start.t) / 1000);
  const rx = end.metrics ? end.metrics.framesReceived - (start.metrics ? start.metrics.framesReceived : 0) : 0;
  const dropped = end.metrics ? end.metrics.droppedFrames - (start.metrics ? start.metrics.droppedFrames : 0) : 0;
  const invalid = end.metrics ? end.metrics.invalidFrames - (start.metrics ? start.metrics.invalidFrames : 0) : 0;
  const badCrc = end.metrics ? end.metrics.badCrc - (start.metrics ? start.metrics.badCrc : 0) : 0;
  const badHeader = end.metrics ? end.metrics.badHeader - (start.metrics ? start.metrics.badHeader : 0) : 0;
  const processed = end.metrics ? end.metrics.framesReceived - (start.metrics ? start.metrics.framesReceived : 0) : 0;
  const drawn = end.display && start.display ? end.display.drawnFrames - start.display.drawnFrames : 0;
  const skipped = end.display && start.display ? end.display.displaySkipped - start.display.displaySkipped : 0;
  const duplicates = end.display && start.display ? end.display.duplicateFrames - start.display.duplicateFrames : 0;
  const simAcquired = end.sim && start.sim ? end.sim.acquired - start.sim.acquired : null;
  const simSent = end.sim && start.sim ? end.sim.sent - start.sim.sent : null;
  const simBacklogDropped = end.sim && start.sim ? end.sim.backlogDropped - start.sim.backlogDropped : null;
  const simDropped = end.sim && start.sim ? end.sim.dropped - start.sim.dropped : null;
  const ds = end.display || {};
  const recMeta = rec || {};
  const recDuration = Number(recMeta.durationSeconds || 0);
  const recorded = Number(recMeta.frameCount || 0);
  const recordStartRx = record.raw.beforeRecord && record.raw.beforeRecord.metrics ? record.raw.beforeRecord.metrics.framesReceived : null;
  const recordExpectedRx = recordStartRx !== null && end.metrics ? end.metrics.framesReceived - recordStartRx : null;
  const heapStart = start.memory ? start.memory.usedJSHeapSize : null;
  const heapEnd = end.memory ? end.memory.usedJSHeapSize : null;
  return {
    key: record.key, purpose: record.purpose, ok: true,
    sourceLabel: record.def.sourceLabel, rateKey: record.def.key, advertisedHz: record.def.advertisedHz, advertisedMhz: record.def.advertisedMhz,
    strategy: record.def.strategy, profileId: record.setup ? record.setup.profileId : null, profileSummary: record.setup ? record.setup.summary : null,
    variant: record.def.variant, experimental: record.def.experimental,
    displaySetting: record.displaySetting, detectedHz: ds.detectedHz ?? null, effectiveCapHz: ds.targetHz ?? null,
    trendEnabled: record.trend ? record.trend.enabled : false, trendInfo: record.trend ? record.trend.info : null,
    durationTargetSec: DURATION_S, elapsedSec: round(elapsedSec, 3),
    // received / parsed
    receivedFrames: rx, receivedFps: round(rx / elapsedSec, 2), reportedEffectiveRxFps: end.metrics ? round(end.metrics.effectiveFps, 2) : null,
    parseErrors: invalid + badCrc + badHeader, invalidFrames: invalid, badCrc, badHeader,
    dataDroppedFrames: dropped, dataDroppedFps: round(dropped / elapsedSec, 2),
    // simulator
    simAcquired, simSent, simDropped, simBacklogDropped,
    simSentMinusReceived: simSent === null ? null : simSent - rx,
    simProfileId: end.sim ? end.sim.profileId : null, simProfileN: end.sim ? end.sim.profileN : null, simMatricesTotal: end.sim ? end.sim.matricesTotal : null,
    // recording
    recordedFrames: recorded, recordingDurationSec: round(recDuration, 3), recordedFps: recDuration > 0 ? round(recorded / recDuration, 2) : null,
    recordingExpectedRx: recordExpectedRx, recordingCoverage: recordExpectedRx && recordExpectedRx > 0 ? round(recorded / recordExpectedRx, 4) : null,
    recordingDroppedFrames: recMeta.droppedFrames ?? null, recordingAnomalies: recMeta.anomalies || null, recordingSession: recMeta.session || null, recordingStatus: recMeta.status || null,
    // rendering
    drawnFrames: drawn, drawnFps: round(drawn / elapsedSec, 2), renderFpsRolling: ds.renderFps !== undefined ? round(ds.renderFps, 2) : null, averageRenderFps: ds.averageRenderFps !== undefined ? round(ds.averageRenderFps, 2) : null,
    displaySkipped: skipped, displaySkippedFps: round(skipped / elapsedSec, 2), duplicateFrames: duplicates,
    drawIntervalMs: { p50: round(ds.drawIntervalMsP50), p95: round(ds.drawIntervalMsP95), p99: round(ds.drawIntervalMsP99), max: round(ds.drawIntervalMsMax) },
    rafIntervalMs: { p50: round(ds.rafIntervalMsP50), p95: round(ds.rafIntervalMsP95), p99: round(ds.rafIntervalMsP99) },
    drawMs: { p50: round(ds.drawMsP50, 3), p95: round(ds.drawMsP95, 3), p99: round(ds.drawMsP99, 3), max: round(ds.maxDrawMs, 3) },
    latencyMs: { p50: round(ds.latencyMsP50), p95: round(ds.latencyMsP95), p99: round(ds.latencyMsP99), max: round(ds.latencyMsMax) },
    longTasks: ds.longTasks ?? null, longTaskThresholdMs: ds.longTaskMs ?? null, stalls: ds.stalls ?? null,
    pageLongTasks: end.longtasks ? end.longtasks.count : null, pageLongTaskTotalMs: end.longtasks ? round(end.longtasks.totalMs, 1) : null, pageLongTaskMaxMs: end.longtasks ? round(end.longtasks.maxMs, 1) : null,
    pipelineSampleCounts: ds.sampleCounts || null, pipelineListenerErrors: ds.listenerErrors ?? null,
    heapMB: heapEnd !== null ? round(heapEnd / 1048576, 1) : null, heapDeltaMB: heapStart !== null && heapEnd !== null ? round((heapEnd - heapStart) / 1048576, 1) : null,
    errors: record.errors || [],
    raw: record.raw
  };
}

function fmt(v, digits = 1) {
  if (v === null || v === undefined || v === '') return '—';
  if (typeof v === 'number') return Number.isInteger(v) ? String(v) : v.toFixed(digits);
  return String(v);
}

function renderMarkdown(result) {
  const m = result.meta;
  const lines = [];
  lines.push(`# R8 display benchmark · ${m.label}`);
  lines.push('');
  lines.push(`生成时间 / Generated: ${m.generatedAt}`);
  lines.push(`计划 / Plan: **${m.plan}** · 时长 / Duration: **${m.durationSec}s** per cell · 趋势图 / Trend chart: **${m.trend ? 'on' : 'off'}**`);
  lines.push('');
  lines.push('## 边界 / Scope and boundaries');
  lines.push('- **自动化 / 离屏 / 仅模拟**: Playwright + headless Google Chrome (' + m.chromeVersion + '), viewport ' + m.viewport.width + '×' + m.viewport.height + ', DPR ' + m.dpr + '. **非实屏高刷、非实板**；rAF 由 headless Chrome 驱动，不代表物理显示器扫描出图。');
  lines.push('- **模拟源**: V1.1 H743 模拟器 (`makeL1V11Sim`)，H743 非实验变体用于 P2 10/100/500 Hz，实验变体 + `experimentalProfiles` 用于 F/U 档（975.609 / 1876.172 Hz 公告值）。公告/设计值来自协议档表，**不是实板测量**。');
  lines.push('- **显示上限**: 脚本通过 SettingsDialog 设置 displayRefresh；有效上限 = min(手动设置, 检测刷新率)。本机 headless 检测值见每行 `detectedHz`，若选择 200 Hz 高于检测值则按检测值生效（报告同时列出 `displaySetting` 与 `effectiveCapHz`）。');
  lines.push('- **统计口径**: `receivedFrames` = 运行窗口内 Runtime 解析成功的 DATA 帧（= 收包/解析帧）；`recordedFrames` = 录制 meta.frameCount（全量保存，不因显示跳过少存）；`drawnFrames` = DisplayPipeline 实际完成绘制次数（每帧最多一次）；`displaySkipped` = received - drawn - pending（仅显示跳过，与通信丢帧无关）；`dataDroppedFrames` = Runtime 缺帧计数；`latencyMs` = onFrame publish（主机收帧）→ rAF 绘制开始，不含面板扫描呈现；`longTasks` = 单次绘制回调 ≥ 50 ms，`pageLongTasks` = 页面 PerformanceObserver longtask 条目（若可用）；`stalls` = 连续两次绘制间隔 > 50 ms 的次数（含低源率下无新帧的正常空闲间隔，需结合源率/绘制间隔解读）。');
  lines.push('- **启动标志**: ' + (m.chromeArgs.length ? '`' + m.chromeArgs.join(' ') + '`' : '(默认 headless 标志)') + '；rAF 采样估计 ' + m.detectedHzSummary + ' Hz。');
  lines.push('- **dist**: 服务冻结副本 `' + m.dist.servedCopy + '`（源 `' + m.dist.source + '`），index.html sha256 `' + m.dist.indexHtmlSha256 + '`' + (m.dist.assets[0] ? '，JS `' + m.dist.assets.find((a) => a.file.endsWith('.js'))?.file + '` sha256 `' + (m.dist.assets.find((a) => a.file.endsWith('.js'))?.sha256 || '') + '`' : '') + '。');
  lines.push('');
  lines.push('## 结果 / Results');
  lines.push('');
  lines.push('| 源 / Source | 显示设置→有效上限 | 公告 Hz | 实收帧 | 实收 FPS | 解析错误 | 数据缺帧 | 记录帧 | 绘制帧 | 绘制 FPS | 显示跳过 | 渲染p50/p95/p99 ms | 绘制耗时p95 ms | 长任务(绘制/页面) | 延迟p50/p95/p99 ms |');
  lines.push('|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|---|---|');
  for (const c of result.cells) {
    if (!c.ok) { lines.push(`| ${c.sourceLabel || c.key} | ${c.displaySetting} | ${fmt(c.advertisedHz)} | FAILED: ${c.error ? String(c.error).slice(0, 80) : 'error'} | | | | | | | | | | | |`); continue; }
    const lat = c.latencyMs || {};
    const di = c.drawIntervalMs || {};
    lines.push('| ' + [
      c.sourceLabel,
      `${c.displaySetting}→${fmt(c.effectiveCapHz, 0)} Hz (检测 ${fmt(c.detectedHz, 0)})`,
      fmt(c.advertisedHz, 3),
      fmt(c.receivedFrames, 0),
      fmt(c.receivedFps, 2),
      fmt(c.parseErrors, 0),
      fmt(c.dataDroppedFrames, 0),
      fmt(c.recordedFrames, 0) + (c.recordingCoverage !== null ? ` (${Math.round(c.recordingCoverage * 100)}%)` : ''),
      fmt(c.drawnFrames, 0),
      fmt(c.drawnFps, 2),
      fmt(c.displaySkipped, 0),
      `${fmt(di.p50)}/${fmt(di.p95)}/${fmt(di.p99)}`,
      fmt(c.drawMs ? c.drawMs.p95 : null, 2),
      `${fmt(c.longTasks, 0)}/${fmt(c.pageLongTasks, 0)}`,
      `${fmt(lat.p50)}/${fmt(lat.p95)}/${fmt(lat.p99)}`
    ].join(' | ') + ' |');
  }
  lines.push('');
  lines.push('## 逐项说明 / Per-cell notes');
  for (const c of result.cells) {
    if (!c.ok) { lines.push(`- **${c.key}**: 失败 — ${c.error || 'unknown'}`); continue; }
    const trendNote = c.trendEnabled && c.trendInfo && !c.trendInfo.error ? `趋势图开启（samples ${c.trendInfo.samples}, buckets ${c.trendInfo.buckets}, gaps ${c.trendInfo.gaps}）` : (c.trendEnabled ? `趋势图异常: ${JSON.stringify(c.trendInfo)}` : '仅热图');
    lines.push(`- **${c.key}** (${c.purpose}): 公告 ${fmt(c.advertisedHz, 3)} Hz / 档 ${c.profileId}；实际收包 ${fmt(c.receivedFrames, 0)} 帧 @ ${fmt(c.receivedFps, 2)} FPS；模拟器 acquired=${fmt(c.simAcquired, 0)} sent=${fmt(c.simSent, 0)} backlogDropped=${fmt(c.simBacklogDropped, 0)}；记录 ${fmt(c.recordedFrames, 0)} 帧（${fmt(c.recordedFps, 2)} FPS，覆盖率 ${fmt(c.recordingCoverage, 3)}）；绘制 ${fmt(c.drawnFrames, 0)} 帧 @ ${fmt(c.drawnFps, 2)} FPS（有效上限 ${fmt(c.effectiveCapHz, 0)} Hz，滚动 ${fmt(c.renderFpsRolling, 2)} FPS）；显示跳过 ${fmt(c.displaySkipped, 0)}；数据缺帧 ${fmt(c.dataDroppedFrames, 0)}；绘制耗时 p50/p95/p99=${fmt(c.drawMs?.p50, 2)}/${fmt(c.drawMs?.p95, 2)}/${fmt(c.drawMs?.p99, 2)} ms；rAF 间隔 p50/p95=${fmt(c.rafIntervalMs?.p50)}/${fmt(c.rafIntervalMs?.p95)} ms；长任务(绘制/页面)=${fmt(c.longTasks, 0)}/${fmt(c.pageLongTasks, 0)}；stalls=${fmt(c.stalls, 0)}；${trendNote}；heap ${fmt(c.heapMB, 1)} MB；errors=${c.errors.length}。`);
  }
  lines.push('');
  lines.push('## 结论与限制 / Findings and limitations');
  for (const note of result.summary.notes) lines.push('- ' + note);
  lines.push('');
  return lines.join('\n');
}

async function main() {
  const cells = buildCells();
  if (!fs.existsSync(path.join(DIST, 'index.html'))) throw new Error(`dist not found: ${DIST} (build a private copy with: node node_modules/vite/bin/vite.js build --outDir dist-bench)`);
  fs.mkdirSync(OUT_DIR, { recursive: true });
  const copyDir = copyDist(DIST, path.join(WEB, 'test-results', `bench-dist-${LABEL}`));
  const distInfo = snapshotDist(copyDir, DIST);
  const { server, port: actualPort } = await startStaticServerWithFallback(copyDir, PORT);
  if (actualPort !== PORT) console.error(`[bench] port ${PORT} busy; serving frozen copy on ${actualPort}`);
  const appUrl = `http://127.0.0.1:${actualPort}${APP_BASE}`;
  const chromeArgs = CHROME_MODE === 'unthrottled' ? ['--disable-frame-rate-limit', '--disable-gpu-vsync', '--enable-precise-memory-info'] : ['--enable-precise-memory-info'];
  const browser = await chromium.launch({ channel: 'chrome', headless: !HEADFUL, args: chromeArgs });
  // Fresh instrumented browser context per cell: isolates IndexedDB/heap between cells so long recordings
  // never accumulate, and re-applies settings through the real dialogs. / 每单元全新上下文，隔离 IndexedDB/堆。
  async function newContext() {
    const context = await browser.newContext({ viewport: { width: 1440, height: 850 }, locale: 'zh-CN', timezoneId: 'Asia/Shanghai', acceptDownloads: true });
    await context.addInitScript(() => {
      window.__ARRAYREADER_TEST__ = { ...(window.__ARRAYREADER_TEST__ || {}), debug: true };
      window.__BENCH_LT__ = { count: 0, totalMs: 0, maxMs: 0, entries: [] };
      try {
        const po = new PerformanceObserver((list) => {
          const lt = window.__BENCH_LT__;
          if (!lt) return;
          for (const e of list.getEntries()) {
            lt.count++; lt.totalMs += e.duration; if (e.duration > lt.maxMs) lt.maxMs = e.duration;
            if (lt.entries.length < 200) lt.entries.push({ start: Math.round(e.startTime), duration: Math.round(e.duration * 100) / 100 });
          }
        });
        po.observe({ entryTypes: ['longtask'] });
      } catch (e) { window.__BENCH_LT_ERROR__ = String(e); }
    });
    return context;
  }
  // Prime one context to capture environment facts (and validate the experimental-profile control exists).
  const primeCtx = await newContext();
  const primePage = await primeCtx.newPage();
  await primePage.goto(appUrl, { waitUntil: 'domcontentloaded' });
  await primePage.getByTestId('welcome-page').waitFor({ timeout: 20000 });
  await waitForDebug(primePage);
  await ensureExperimentalProfiles(primePage);
  const envInfo = await primePage.evaluate(() => ({ ua: navigator.userAgent, hardwareConcurrency: navigator.hardwareConcurrency, dpr: window.devicePixelRatio, screen: { width: screen.width, height: screen.height }, visibility: document.visibilityState }));
  await primeCtx.close();
  // Warm-up: one short 100 Hz acquisition so JIT/caches are warm before measurements.
  if (String(args['no-warmup'] || 'false') !== 'true') {
    const warmCtx = await newContext();
    const warm = { key: 'warmup', purpose: 'warmup', def: RATE_DEFS['100'], displaySetting: 'auto' };
    const r = await runCell(warmCtx, warm, { appUrl }, Math.min(3, DURATION_S));
    await warmCtx.close();
    console.error('[bench] warmup', r.ok ? 'ok' : 'failed: ' + r.error);
  }
  const results = [];
  let index = 0;
  for (const cell of cells) {
    index++;
    console.error(`[bench] (${index}/${cells.length}) ${cell.key} duration=${DURATION_S}s trend=${TREND ? 'on' : 'off'} ...`);
    const cellCtx = await newContext();
    let record;
    try {
      record = await runCell(cellCtx, cell, { appUrl });
    } finally {
      await cellCtx.close().catch(() => {});
    }
    const summary = summarizeCell(record, envInfo);
    results.push(summary);
    const brief = summary.ok ? `rx=${summary.receivedFrames} @${summary.receivedFps}fps rec=${summary.recordedFrames} draw=${summary.drawnFrames} @${summary.drawnFps}fps skip=${summary.displaySkipped} cap=${summary.effectiveCapHz}Hz(long ${summary.displaySetting}) latP95=${summary.latencyMs?.p95}ms` : `FAILED ${summary.error}`;
    console.error(`[bench]   ${brief}`);
    // Persist incrementally so a long run survives interruption.
    const cellFile = path.join(OUT_DIR, `bench-r8-${LABEL}.partial.json`);
    fs.writeFileSync(cellFile, JSON.stringify({ meta: { label: LABEL, plan: PLAN, durationSec: DURATION_S, trend: TREND, generatedAt: new Date().toISOString(), inProgress: true, done: results.length, total: cells.length }, cells: results.map(publicCell) }, null, 2));
  }
  await browser.close();
  await new Promise((resolve) => server.close(resolve));
  const detectedList = results.filter((c) => c.ok && typeof c.detectedHz === 'number').map((c) => Math.round(c.detectedHz));
  const detectedSummary = detectedList.length ? `${Math.min(...detectedList)}–${Math.max(...detectedList)}` : 'n/a';
  const meta = {
    label: LABEL, generatedAt: new Date().toISOString(), plan: PLAN, durationSec: DURATION_S, trend: TREND,
    automation: 'Playwright + headless Google Chrome (offscreen); V1.1 simulator only; no physical high-refresh display, no real board',
    chromeVersion: browser.version(), chromeArgs, headless: !HEADFUL, appUrl, port: actualPort,
    viewport: { width: 1440, height: 850 }, dpr: envInfo.dpr, screen: envInfo.screen,
    host: { hostname: os.hostname(), platform: process.platform, release: os.release(), arch: process.arch, cpus: os.cpus().length, cpuModel: (os.cpus()[0] && os.cpus()[0].model) || '', totalMemMiB: Math.round(os.totalmem() / 1048576) },
    node: process.version,
    userAgent: envInfo.ua, hardwareConcurrency: envInfo.hardwareConcurrency,
    dist: distInfo,
    detectedHzSummary: detectedSummary,
    rateCap: RATE_CAP, capRate: CAP_RATE, caps: CAPS, rates: RATES,
    boundaries: [
      '自动化/离屏：headless Google Chrome；无真实高刷显示器，rAF 由 headless 浏览器调度，不代表物理面板扫描呈现。',
      '仅 V1.1 模拟器（H743 非实验/实验变体），无实板、无固件时序实测；公告/设计速率来自协议档表，实际值以 receivedFrames/drawnFrames 为准。',
      '显示上限 = min(displayRefresh 设置, rAF 检测屏幕刷新率)；选择 200 Hz 时若检测值更低则按检测值生效（见每行 detectedHz/effectiveCapHz）。',
      '显示跳过 displaySkipped = received - drawn - pending，仅表示显示管线跳过；与 Runtime 数据缺帧 dataDroppedFrames 分开统计。',
      '记录条数来自录制 meta.frameCount（全量保存）；不因显示上限降采样。',
      'latencyMs = onFrame publish（主机收帧）→ rAF 绘制开始；不含面板扫描呈现，也不把 MCU t_us 与 PC 时钟直接相减。',
      'longTasks = 单次绘制回调 ≥50 ms；pageLongTasks 来自 PerformanceObserver longtask（若 headless 支持）；受宿主负载影响。'
    ]
  };
  const notes = [
    '目标/公告率（档表）与实际收包率、解析率、记录条数、绘制条数、显示跳过、数据缺帧分别列示；高码率下模拟器/浏览器实际达不到公告值时，以 receivedFrames/drawnFrames 为准，不把目标当实测。',
    '渲染 FPS 受有效显示上限与 rAF 调度约束；在 headless 检测屏约 ' + detectedSummary + ' Hz 下，选择 200 Hz 会按检测值生效（若适用）。',
    '所有单元均为自动化/离屏结果；实屏高刷（120/144/165/200/240 Hz 面板呈现）与实板 1000/2000 Hz 时序仍需在真实硬件上复测（待验）。',
    '记录路径与显示路径独立：录制条数来自全部接收帧，显示跳过只影响画面；CPU 堆内存与长任务受测试机负载影响。'
  ];
  const full = { meta, cells: results.map(publicCell), summary: { cells: results.length, ok: results.filter((c) => c.ok).length, failed: results.filter((c) => !c.ok).length, notes } };
  const jsonPath = path.join(OUT_DIR, `bench-r8-${LABEL}.json`);
  const mdPath = path.join(OUT_DIR, `bench-r8-${LABEL}.md`);
  fs.writeFileSync(jsonPath, JSON.stringify(full, null, 2));
  fs.writeFileSync(mdPath, renderMarkdown(full));
  try { fs.rmSync(path.join(OUT_DIR, `bench-r8-${LABEL}.partial.json`), { force: true }); } catch {}
  console.log(JSON.stringify({ json: jsonPath, md: mdPath, cells: results.length, ok: full.summary.ok, failed: full.summary.failed, detectedHzSummary: detectedSummary, distIndexSha256: distInfo.indexHtmlSha256 }));
}

function publicCell(cell) {
  const copy = { ...cell };
  delete copy.raw;
  return copy;
}

main().catch((error) => { console.error('[bench] fatal:', error); process.exitCode = 1; });
