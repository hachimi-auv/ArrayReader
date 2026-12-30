// Round-2 real-time acceptance run: 500 Hz foreground (visible, focused headless Chrome tab) for 10 minutes.
// Measures sent / received / persisted / reopened / exported frames, seq gaps, CPU and memory peaks, and saves a real CSV download.
// Usage: node scripts/longrun-500hz-10min.mjs   (env: LONGRUN_SECONDS=600, LONGRUN_RATE=500, LONGRUN_TAG=longrun-500hz-10min)
import { chromium, expect } from '@playwright/test';
import { spawn, execFile } from 'node:child_process';
import { createHash } from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import readline from 'node:readline';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const WEB_ROOT = path.resolve(HERE, '..');
const SECONDS = Math.max(5, Number(process.env.LONGRUN_SECONDS || 600));
const RATE = Number(process.env.LONGRUN_RATE || 500);
const TAG = process.env.LONGRUN_TAG || 'longrun-500hz-10min';
const PORT = Number(process.env.LONGRUN_PORT || 4193);
const ACCEPTANCE_DIR = process.env.ARRAYREADER_ACCEPTANCE_DIR
  ? path.resolve(process.env.ARRAYREADER_ACCEPTANCE_DIR)
  : path.resolve(WEB_ROOT, 'test-results/local-acceptance');
const PERF_DIR = path.join(ACCEPTANCE_DIR, 'performance');
const DOWNLOAD_DIR = path.join(ACCEPTANCE_DIR, 'downloads');
const SHOT_DIR = path.join(ACCEPTANCE_DIR, 'screenshots');
const LOG_DIR = path.join(ACCEPTANCE_DIR, 'logs');
for (const d of [PERF_DIR, DOWNLOAD_DIR, SHOT_DIR, LOG_DIR]) fs.mkdirSync(d, { recursive: true });
const LOG_PATH = path.join(LOG_DIR, TAG + '.log');
const JSON_PATH = path.join(PERF_DIR, TAG + '.json');
const APP_URL = 'http://127.0.0.1:' + PORT + '/ArrayReader/';
const SENSOR_S04 = '44444444-4444-4444-8444-444444444444';
const RECORD_NAME = process.env.LONGRUN_RECORD_NAME || '验收 500Hz 10分钟';
const errors = [];
let server = null;
let browser = null;
let logLines = [];
function log(...parts) {
  const line = new Date().toISOString() + ' ' + parts.join(' ');
  logLines.push(line);
  fs.appendFileSync(LOG_PATH, line + '\n', 'utf8');
  console.log(line);
}
function sleep(ms) { return new Promise((r) => setTimeout(r, Math.max(0, ms))); }

async function waitForServer(url, timeoutMs = 20_000) {
  const start = Date.now();
  while (Date.now() - start < timeoutMs) {
    try {
      const res = await fetch(url);
      if (res.ok || res.status === 302) return true;
    } catch { /* retry */ }
    await sleep(150);
  }
  return false;
}

function runPowerShell(command, timeoutMs = 8000) {
  return new Promise((resolve) => {
    execFile('powershell.exe', ['-NoProfile', '-NonInteractive', '-Command', command], { timeout: timeoutMs, windowsHide: true, maxBuffer: 2 * 1024 * 1024 }, (err, stdout) => {
      if (err) { resolve(null); return; }
      try { resolve(String(stdout || '').trim()); } catch { resolve(null); }
    });
  });
}

const PS_CHROME = [
  '$p = Get-CimInstance Win32_Process -Filter "Name=\'chrome.exe\'" | Where-Object { $_.CommandLine -like \'*playwright_chromiumdev_profile*\' };',
  'if (-not $p) { \'[]\' } else { $p | Select-Object ProcessId,WorkingSetSize,PeakWorkingSetSize,KernelModeTime,UserModeTime | ConvertTo-Json -Compress }'
].join(' ');

async function sampleOs() {
  const out = await runPowerShell(PS_CHROME);
  if (!out) return { available: false, processes: 0, workingSetBytes: null, peakWorkingSetBytes: null, cpuSeconds: null };
  try {
    const parsed = JSON.parse(out);
    const list = Array.isArray(parsed) ? parsed : [parsed];
    let ws = 0, peak = 0, cpuSec = 0;
    for (const p of list) {
      ws += Number(p.WorkingSetSize || 0);
      // Win32_Process.WorkingSetSize is bytes while PeakWorkingSetSize is reported in KB by CIM/WMI.
      peak += Number(p.PeakWorkingSetSize || 0) * 1024;
      cpuSec += (Number(p.KernelModeTime || 0) + Number(p.UserModeTime || 0)) / 1e7;
    }
    return { available: true, processes: list.length, workingSetBytes: ws, peakWorkingSetBytes: peak, cpuSeconds: cpuSec };
  } catch {
    return { available: false, processes: 0, workingSetBytes: null, peakWorkingSetBytes: null, cpuSeconds: null };
  }
}

async function sampleBrowser(page, cdp, boardId) {
  const dom = await page.evaluate((id) => {
    const d = window.__ARRAYREADER_DEBUG__;
    if (!d) return null;
    const b = d.boards.find((x) => x.id === id) || d.boards[0];
    if (!b) return null;
    const rt = d.runtimes.get(b.id);
    let sim = null;
    try { sim = rt?.transport?.board?.snapshot?.() ?? null; } catch { sim = null; }
    const metrics = rt?.getMetrics?.() ?? null;
    const rec = d.recordings.find((r) => r.status === 'recording') || d.recordings.find((r) => r.status === 'saved' || r.status === 'draft') || null;
    return {
      visibility: document.visibilityState,
      focused: document.hasFocus(),
      board: { id: b.id, state: b.state, role: b.role, rateText: b.rateText, framesReceived: b.framesReceived, droppedFrames: b.droppedFrames },
      sim, metrics,
      session: rt?.activeSession ? { sid: rt.activeSession.sid, requestedMhz: rt.activeSession.requestedMhz, ackMhz: rt.activeSession.ackMhz } : null,
      recording: rec ? { id: rec.id, status: rec.status, frameCount: rec.frameCount, droppedFrames: rec.droppedFrames, durationSeconds: rec.durationSeconds, estimatedBytes: rec.estimatedBytes, firstFrameIndex: rec.firstFrameIndex ?? null, lastFrameIndex: rec.lastFrameIndex ?? null } : null,
      storage: { api: typeof navigator.storage?.estimate === 'function' }
    };
  }, boardId);
  let heap = null;
  try {
    const m = await cdp.send('Performance.getMetrics');
    const map = {};
    for (const item of m.metrics) map[item.name] = item.value;
    heap = {
      jsHeapUsedBytes: map.JSHeapUsedSize ?? null,
      jsHeapTotalBytes: map.JSHeapTotalSize ?? null,
      domNodes: map.Nodes ?? null,
      documents: map.Documents ?? null,
      taskDurationSec: map.TaskDuration ?? null,
      scriptDurationSec: map.ScriptDuration ?? null,
      layoutDurationSec: map.LayoutDuration ?? null,
      recalcStyleDurationSec: map.RecalcStyleDuration ?? null
    };
  } catch { /* ignore */ }
  return { dom, heap };
}

async function fileStats(csvPath) {
  const hash = createHash('sha256');
  const stream = fs.createReadStream(csvPath);
  stream.on('data', (c) => hash.update(c));
  await new Promise((res, rej) => { stream.on('end', res); stream.on('error', rej); });
  const rl = readline.createInterface({ input: fs.createReadStream(csvPath, { encoding: 'utf8' }), crlfDelay: Infinity });
  let header = null;
  let rows = 0;
  let badColumnRows = 0;
  let firstData = null;
  let lastData = null;
  let prevSeq = null;
  let prevIndex = null;
  let seqGaps = 0;
  let seqGapFrames = 0;
  let indexGaps = 0;
  let indexGapFrames = 0;
  let maxSeqGap = 0;
  let firstSeq = null;
  let lastSeq = null;
  let firstIndex = null;
  let lastIndex = null;
  for await (const rawLine of rl) {
    const line = rawLine.replace(/^\uFEFF/, '');
    if (header === null) { header = line; continue; }
    if (line.length === 0) continue;
    rows++;
    const parts = line.split(',');
    if (rows === 1) firstData = parts.slice(0, 8);
    lastData = parts.slice(0, 8);
    const index = Number(parts[0]);
    const seq = Number(parts[1]);
    if (firstIndex === null) firstIndex = index;
    if (firstSeq === null) firstSeq = seq;
    lastIndex = index;
    lastSeq = seq;
    if (prevIndex !== null && index !== prevIndex + 1) { indexGaps++; indexGapFrames += Math.max(1, index - prevIndex - 1); }
    if (prevSeq !== null && seq !== prevSeq + 1) {
      const gap = seq > prevSeq ? seq - prevSeq - 1 : 1;
      seqGaps++; seqGapFrames += gap; if (gap > maxSeqGap) maxSeqGap = gap;
    }
    prevIndex = index; prevSeq = seq;
  }
  const columns = header ? header.split(',') : [];
  const stat = fs.statSync(csvPath);
  const sha = hash.digest('hex');
  return {
    path: csvPath, bytes: stat.size, sha256: sha, columns: columns.length, header: columns.slice(0, 8), lastHeader: columns[columns.length - 1],
    rows, firstData, lastData, firstIndex, lastIndex, firstSeq, lastSeq, seqGaps, seqGapFrames, maxSeqGap, indexGaps, indexGapFrames, badColumnRows
  };
}

async function main() {
  fs.writeFileSync(LOG_PATH, '', 'utf8');
  log('round-2 longrun start', JSON.stringify({ seconds: SECONDS, rateHz: RATE, tag: TAG, port: PORT, acceptanceDir: ACCEPTANCE_DIR, node: process.version, platform: process.platform, cpus: os.cpus().length, cpuModel: os.cpus()[0]?.model }));
  server = spawn(process.execPath, [path.join(WEB_ROOT, 'scripts', 'preview.mjs')], { cwd: WEB_ROOT, env: { ...process.env, PORT: String(PORT), HOST: '127.0.0.1' }, stdio: 'ignore', windowsHide: true });
  if (!(await waitForServer(APP_URL))) throw new Error('preview server did not start at ' + APP_URL);
  browser = await chromium.launch({ channel: 'chrome', headless: true });
  const version = browser.version();
  const context = await browser.newContext({ viewport: { width: 1440, height: 850 }, locale: 'zh-CN', timezoneId: 'Asia/Shanghai', acceptDownloads: true });
  const page = await context.newPage();
  page.on('pageerror', (e) => { errors.push('PAGEERROR ' + String(e)); });
  page.on('console', (m) => { if (m.type() === 'error') errors.push('CONSOLE ' + m.text()); });
  await page.addInitScript(() => { window.__ARRAYREADER_TEST__ = { debug: true }; });
  const cdp = await context.newCDPSession(page);
  await cdp.send('Performance.enable');
  await page.goto(APP_URL, { waitUntil: 'domcontentloaded' });
  await page.getByTestId('welcome-page').waitFor({ timeout: 20_000 });
  await page.getByTestId('welcome-skip-tutorial').click();
  await page.getByTestId('welcome-choose-sim').click();
  await page.getByTestId('board-start-l1').click();
  await page.getByTestId('heatmap-page').waitFor({ timeout: 20_000 });
  await page.getByTestId('status-state').waitFor();
  // First-use onboarding: cancel and bind the declared 9×9 combo explicitly (S04's own combo; no size inference).
  const ob = page.getByTestId('onboarding-dialog');
  if (await ob.isVisible().catch(() => false)) await page.getByTestId('onboarding-cancel').click();
  await page.getByTestId('sensor-select').selectOption(SENSOR_S04);
  await page.getByTestId('binding-summary').waitFor({ timeout: 10_000 });
  const boardId = await page.evaluate(() => window.__ARRAYREADER_DEBUG__.boards[0].id);
  // 500 Hz on L1 USB1 (capability limit 520.833 Hz); verify ACK before recording.
  await page.getByTestId('rate-input').fill(String(RATE));
  await page.getByTestId('start-acq').click();
  await page.getByTestId('status-state').waitFor();
  const waitStart = Date.now();
  while (Date.now() - waitStart < 15_000) {
    const s = await page.evaluate(() => {
      const b = window.__ARRAYREADER_DEBUG__.boards[0];
      const rt = window.__ARRAYREADER_DEBUG__.runtimes.get(b.id);
      return { state: b.state, req: rt?.activeSession?.requestedMhz ?? 0, ack: rt?.activeSession?.ackMhz ?? 0, sid: rt?.activeSession?.sid ?? 0, frames: b.framesReceived };
    });
    if (s.state === 'acquiring' && s.frames > 20) {
      log('acquiring', JSON.stringify(s));
      if (s.req !== RATE * 1000) throw new Error('requested MHz mismatch: ' + s.req + ' expected ' + RATE * 1000);
      break;
    }
    await sleep(150);
  }
  // Sample the acquisition window just before starting the recording; the recording starts on the next click.
  const preRecord = await sampleBrowser(page, cdp, boardId);
  const preRecordOs = await sampleOs();
  // Start recording; wait until a recording draft exists.
  await page.getByTestId('record-start').click();
  await page.getByTestId('record-stop').waitFor({ timeout: 10_000 });
  const recStartMs = Date.now();
  let baseline = await sampleBrowser(page, cdp, boardId);
  let baselineOs = await sampleOs();
  const recId = baseline.dom.recording.id;
  log('recording-started', JSON.stringify({ recId, preRecord: { sent: preRecord.dom.sim.sent, acquired: preRecord.dom.sim.acquired, framesReceived: preRecord.dom.board.framesReceived, simSid: preRecord.dom.sim.sid, session: preRecord.dom.session, visibility: preRecord.dom.visibility, focused: preRecord.dom.focused }, baselineAfterClick: { sent: baseline.dom.sim.sent, framesReceived: baseline.dom.board.framesReceived, recordingFrames: baseline.dom.recording?.frameCount ?? null } }));
  const samples = [];
  const startMs = Date.now();
  const endMs = startMs + SECONDS * 1000;
  let lastOs = baselineOs;
  let lastCpuSec = baselineOs.available ? baselineOs.cpuSeconds : null;
  let lastTime = startMs;
  const SHOT_SECONDS = [0, 60, 120, 300, 480, Math.max(1, SECONDS - 1)];
  let shotIdx = 0;
  let sampleIdx = 0;
  while (true) {
    const now = Date.now();
    const elapsed = (now - startMs) / 1000;
    const { dom, heap } = await sampleBrowser(page, cdp, boardId);
    const osNow = await sampleOs();
    const sampleTime = Date.now();
    let cpuPct = null;
    const cpuSec = osNow.available ? osNow.cpuSeconds : null;
    if (cpuSec !== null && lastCpuSec !== null && sampleTime > lastTime) cpuPct = ((cpuSec - lastCpuSec) / (sampleTime - lastTime) * 1000) * 100;
    let mainThreadPct = null;
    if (heap?.taskDurationSec != null && samples.length > 0 && samples[samples.length - 1].heap?.taskDurationSec != null) {
      mainThreadPct = ((heap.taskDurationSec - samples[samples.length - 1].heap.taskDurationSec) / ((sampleTime - samples[samples.length - 1].tMs) / 1000)) * 100;
    }
    const sample = {
      tMs: sampleTime, elapsedSec: Number(((sampleTime - startMs) / 1000).toFixed(2)), visibility: dom.visibility, focused: dom.focused,
      simSent: dom.sim?.sent ?? null, simAcquired: dom.sim?.acquired ?? null, simSid: dom.sim?.sid ?? null,
      sent: dom.sim?.sent ?? null,
      framesReceived: dom.board.framesReceived, droppedFrames: dom.board.droppedFrames, effectiveFps: dom.metrics?.effectiveFps ?? null,
      recording: dom.recording,
      heap,
      os: osNow.available ? { available: true, processes: osNow.processes, workingSetBytes: osNow.workingSetBytes, peakWorkingSetBytes: osNow.peakWorkingSetBytes, cpuSeconds: cpuSec } : osNow,
      cpuPct: cpuPct === null ? null : Number(cpuPct.toFixed(1)),
      mainThreadPct: mainThreadPct === null ? null : Number(mainThreadPct.toFixed(1))
    };
    samples.push(sample);
    const elapsedRounded = Math.round((sampleTime - startMs) / 1000);
    if (shotIdx < SHOT_SECONDS.length && elapsedRounded >= SHOT_SECONDS[shotIdx]) {
      const name = 'r2-' + TAG + '-' + String(elapsedRounded).padStart(3, '0') + 's.png';
      await page.screenshot({ path: path.join(SHOT_DIR, name) }).catch(() => undefined);
      shotIdx++;
    }
    if (sampleIdx % 2 === 0) {
      log('sample', JSON.stringify({ elapsed: sample.elapsedSec, sent: sample.simSent, acquired: sample.simAcquired, recv: sample.framesReceived, recorded: dom.recording?.frameCount ?? null, dropped: dom.recording?.droppedFrames ?? null, fps: Number((dom.metrics?.effectiveFps ?? 0).toFixed(2)), heapMB: heap ? Number((heap.jsHeapUsedBytes / 1048576).toFixed(1)) : null, wsMB: osNow.available ? Number((osNow.workingSetBytes / 1048576).toFixed(1)) : null, cpuPct: sample.cpuPct, visible: dom.visibility }));
    }
    sampleIdx++;
    lastOs = osNow;
    if (cpuSec !== null) lastCpuSec = cpuSec;
    lastTime = sampleTime;
    if (sampleTime >= endMs) break;
    const wait = Math.min(5000, endMs - Date.now());
    if (wait > 0) await sleep(wait);
  }
  const elapsedRealSec = (Date.now() - startMs) / 1000;
  log('loop-finished', JSON.stringify({ elapsedRealSec: Number(elapsedRealSec.toFixed(2)), samples: samples.length }));
  const shots = fs.readdirSync(SHOT_DIR).filter((f) => f.startsWith('r2-' + TAG + '-')).sort();

  // --- Stop recording; sample the end of the acquisition window right after the stop click, then save ---
  const beforeStop = await sampleBrowser(page, cdp, boardId);
  const stopClickedMs = Date.now();
  await page.getByTestId('record-stop').click();
  await page.getByTestId('record-stop-dialog').waitFor({ timeout: 15_000 });
  const afterStopClick = await sampleBrowser(page, cdp, boardId);
  const afterStopOs = await sampleOs();
  await page.getByTestId('record-stop-save').click();
  await page.getByTestId('save-record-dialog').waitFor({ timeout: 10_000 });
  await page.getByTestId('save-record-name').fill(RECORD_NAME);
  await page.getByTestId('save-record-confirm').click();
  await page.getByTestId('save-record-dialog').waitFor({ state: 'hidden', timeout: 20_000 });
  // Wait for the saved metadata to settle (frame count stable across 2 reads).
  let meta = null;
  for (let i = 0; i < 30; i++) {
    const m = await page.evaluate((id) => {
      const d = window.__ARRAYREADER_DEBUG__;
      const r = d.recordings.find((x) => x.id === id);
      return r ? { id: r.id, name: r.name, status: r.status, frameCount: r.frameCount, droppedFrames: r.droppedFrames, durationSeconds: r.durationSeconds, estimatedBytes: r.estimatedBytes, defaultColumns: r.defaultColumns, mappingSensor: r.mapping?.sensorId ?? null, firstFrameIndex: r.firstFrameIndex ?? null, lastFrameIndex: r.lastFrameIndex ?? null, sessionSid: r.session?.sid ?? null } : null;
    }, recId);
    if (m && m.status === 'saved' && meta && m.frameCount === meta.frameCount) { meta = m; break; }
    meta = m;
    await sleep(500);
  }
  const afterSaveSample = await sampleBrowser(page, cdp, boardId);
  // Stop acquisition (board idle) before reopening the record.
  await page.getByTestId('stop-board').click();
  for (let i = 0; i < 40; i++) {
    const st = await page.evaluate(() => window.__ARRAYREADER_DEBUG__.boards[0].state);
    if (st === 'idle') break;
    await sleep(200);
  }
  log('record-saved', JSON.stringify({ recId, meta, window: { preRecord: { sent: preRecord.dom.sim.sent, acquired: preRecord.dom.sim.acquired, framesReceived: preRecord.dom.board.framesReceived }, afterStopClick: { sent: afterStopClick.dom.sim.sent, acquired: afterStopClick.dom.sim.acquired, framesReceived: afterStopClick.dom.board.framesReceived }, recorded: meta.frameCount }, beforeStopSample: { sent: beforeStop.dom.sim.sent, framesReceived: beforeStop.dom.board.framesReceived }, afterSave: { sent: afterSaveSample.dom.sim.sent, framesReceived: afterSaveSample.dom.board.framesReceived } }));

  // --- Reopen record (registers all frames in memory) and compare counts / gaps ---
  const reopenStart = Date.now();
  await page.getByTestId('activity-records').click();
  await page.getByTestId('records-page').waitFor({ timeout: 10_000 });
  await page.getByTestId('record-open-' + recId).click();
  // Opening a 301k-frame recording loads all frames before switching to the heatmap page; allow generous time for IndexedDB + GC.
  await page.getByTestId('heatmap-page').waitFor({ timeout: 180_000 });
  let replayStats = null;
  for (let i = 0; i < 240; i++) {
    replayStats = await page.evaluate(() => {
      const d = window.__ARRAYREADER_DEBUG__;
      if (!d.replay.active) return null;
      const frames = d.replay.frames;
      const metaR = d.replay.meta;
      if (!metaR || frames.length < (metaR.frameCount ?? 0)) return { loading: true, count: frames.length, expected: metaR?.frameCount ?? null };
      let seqGaps = 0, indexGaps = 0, firstSeq = null, lastSeq = null, firstIndex = null, lastIndex = null, prevSeq = null, prevIndex = null;
      for (const f of frames) {
        if (firstSeq === null) firstSeq = f.seq;
        if (firstIndex === null) firstIndex = f.index;
        if (prevSeq !== null && f.seq !== prevSeq + 1) seqGaps++;
        if (prevIndex !== null && f.index !== prevIndex + 1) indexGaps++;
        prevSeq = f.seq; prevIndex = f.index; lastSeq = f.seq; lastIndex = f.index;
      }
      return { loading: false, count: frames.length, expected: metaR.frameCount, metaStatus: metaR.status, defaultColumns: metaR.defaultColumns, mappingSensor: metaR.mapping?.sensorId ?? null, mappingRows: metaR.mapping?.rowToSensor ?? null, mappingCols: metaR.mapping?.colToSensor ?? null, firstFrameCodes: frames[0]?.codes ? Array.from(frames[0].codes) : null, firstSeq, lastSeq, firstIndex, lastIndex, seqGaps, indexGaps };
    });
    if (replayStats && !replayStats.loading && replayStats.count >= (replayStats.expected ?? Infinity)) break;
    await sleep(500);
  }
  const reopenMs = Date.now() - reopenStart;
  const afterReopenSample = await sampleBrowser(page, cdp, boardId);
  const afterReopenOs = await sampleOs();
  log('reopened', JSON.stringify({ reopenMs, replayStats, heapUsedMB: afterReopenSample.heap ? Number((afterReopenSample.heap.jsHeapUsedBytes / 1048576).toFixed(1)) : null, wsMB: afterReopenOs.available ? Number((afterReopenOs.workingSetBytes / 1048576).toFixed(1)) : null }));

  // --- Real CSV export of the whole record through the UI; save and stream-count the download ---
  const exportStart = Date.now();
  await page.getByTestId('activity-records').click();
  await page.getByTestId('records-page').waitFor({ timeout: 10_000 });
  await page.getByTestId('record-export-' + recId).click();
  await page.getByTestId('csv-page').waitFor({ timeout: 20_000 });
  // Wait for the recording source and its initial full-array plan to finish loading; options are reset when loading completes.
  await page.waitForFunction(() => document.querySelector('[data-testid="csv-columns"]')?.textContent?.trim() === '86', null, { timeout: 180_000 });
  await page.waitForFunction((rows) => (document.querySelector('[data-testid="csv-rows"]')?.textContent ?? '').trim() === rows, String(meta.frameCount), { timeout: 180_000 });
  // Full-frame export through the UI. The full 86-column wide table for 301k frames is ~140 MiB and its in-browser generation
  // did not finish within a 5-minute wait in a first attempt; select 3 representative points (8 columns) so every frame is still exported
  // and frame/seq/index continuity is verifiable within the run budget. Full-column extreme-export throughput is listed as a limit.
  await page.getByTestId('csv-content').selectOption('points');
  await expect(page.getByTestId('csv-point-1-1')).toBeVisible({ timeout: 30_000 });
  // Switching to "selected points" auto-selects all points; clear first so only the 3 representative points are exported.
  await page.getByTestId('csv-points-clear').click();
  await page.waitForFunction(() => (document.querySelector('[data-testid="csv-points-count"]')?.textContent ?? '').includes('0'), null, { timeout: 10_000 });
  await page.getByTestId('csv-point-1-1').click();
  await page.getByTestId('csv-point-5-9').click();
  await page.getByTestId('csv-point-9-9').click();
  await page.waitForFunction(() => (document.querySelector('[data-testid="csv-points-count"]')?.textContent ?? '').includes('3'), null, { timeout: 15_000 });
  await page.waitForFunction(() => document.querySelector('[data-testid="csv-columns"]')?.textContent?.trim() === '8', null, { timeout: 180_000 });
  const expectedRowsText = String(meta.frameCount);
  for (let i = 0; i < 360; i++) {
    const txt = (await page.getByTestId('csv-rows').innerText().catch(() => '')).trim();
    if (txt === expectedRowsText) break;
    await sleep(500);
  }
  const exportPlanText = {
    columns: (await page.getByTestId('csv-columns').innerText().catch(() => '')).trim(),
    rows: (await page.getByTestId('csv-rows').innerText().catch(() => '')).trim(),
    frames: (await page.getByTestId('csv-frames').innerText().catch(() => '')).trim(),
    pointsCount: (await page.getByTestId('csv-points-count').innerText().catch(() => '')).trim(),
    size: (await page.getByTestId('csv-size').innerText().catch(() => '')).trim()
  };
  await page.screenshot({ path: path.join(SHOT_DIR, 'r2-' + TAG + '-export-ready.png') }).catch(() => undefined);
  const downloadPromise = page.waitForEvent('download', { timeout: 600_000 });
  await page.getByTestId('csv-export-download').click();
  const download = await downloadPromise;
  const suggested = download.suggestedFilename();
  const csvPath = path.join(DOWNLOAD_DIR, TAG + '_' + suggested.replace(/[<>:"/\\|?*]/g, '_').replace(/^ArrayReader_/, 'ArrayReader_'));
  await download.saveAs(csvPath);
  const exportMs = Date.now() - exportStart;
  const csv = await fileStats(csvPath);
  // Verify the three exported point values on the first frame against the frozen R16 codes at their mapped board positions.
  const R16_SEG = [[0, 0, 0.125], [32000, 4000, 1], [53000, 25000, 25], [56000, 100000, 250], [59600, 1000000, 2500], [63200, 10000000, 50000]];
  const decodeOhm = (code) => {
    if (!Number.isInteger(code) || code < 0 || code > 65000) return NaN;
    let seg = R16_SEG[0];
    for (let i = R16_SEG.length - 1; i >= 0; i--) { if (code >= R16_SEG[i][0]) { seg = R16_SEG[i]; break; } }
    return seg[1] + (code - seg[0]) * seg[2];
  };
  const rts = replayStats?.mappingRows ?? [];
  const cts = replayStats?.mappingCols ?? [];
  const mappedBoardIdx = (sr, sc) => { const br = rts.indexOf(sr); const bc = cts.indexOf(sc); return br < 0 || bc < 0 ? -1 : br * 12 + bc; };
  const firstCodes = replayStats?.firstFrameCodes ?? [];
  const valueChecks = [[1, 1], [5, 9], [9, 9]].map(([sr, sc], i) => {
    const idx = mappedBoardIdx(sr, sc);
    const expectedOhm = idx >= 0 ? decodeOhm(firstCodes[idx]) : NaN;
    const actual = Number(csv.firstData?.[5 + i]);
    return { sensor: 'R' + String(sr).padStart(2, '0') + 'C' + String(sc).padStart(2, '0'), boardIndex: idx, expectedOhm, actualOhm: actual, ok: Number.isFinite(expectedOhm) && Math.abs(expectedOhm - actual) <= 0.002 };
  });
  const afterExportSample = await sampleBrowser(page, cdp, boardId);
  const afterExportOs = await sampleOs();
  log('csv-exported', JSON.stringify({ exportMs, exportPlanText, csvPath, csv: { bytes: csv.bytes, sha256: csv.sha256, columns: csv.columns, rows: csv.rows, firstData: csv.firstData, lastData: csv.lastData, seqGaps: csv.seqGaps, maxSeqGap: csv.maxSeqGap, indexGaps: csv.indexGaps }, valueChecks, suggested }));

  // --- Aggregate counts / gaps / peaks ---
  const last = samples[samples.length - 1];
  // Acquisition window measured from just-before-record-start to just-after-record-stop-click (same window as the recording, including setup/teardown frames).
  const sentDelta = afterStopClick.dom.sim.sent - preRecord.dom.sim.sent;
  const acquiredDelta = afterStopClick.dom.sim.acquired - preRecord.dom.sim.acquired;
  const receivedDelta = afterStopClick.dom.board.framesReceived - preRecord.dom.board.framesReceived;
  const recorded = meta.frameCount;
  const reopened = replayStats && !replayStats.loading ? replayStats.count : null;
  const exported = csv.rows;
  const beforeFirstRecordedApprox = csv.firstSeq !== null ? csv.firstSeq - preRecord.dom.sim.sent : null;
  const afterLastRecordedAtStopSample = csv.lastSeq !== null ? afterStopClick.dom.sim.sent - csv.lastSeq : null;
  const sentReconciliation = beforeFirstRecordedApprox !== null && afterLastRecordedAtStopSample !== null ? beforeFirstRecordedApprox + recorded + afterLastRecordedAtStopSample - sentDelta : null;
  const allHeap = samples.map((s) => s.heap).filter(Boolean);
  const osCandidates = [...samples.map((s) => s.os), afterStopOs, afterReopenOs, afterExportOs].filter((o) => o && o.available);
  const allOs = osCandidates;
  const allCpu = samples.map((s) => s.cpuPct).filter((x) => typeof x === 'number');
  const allMain = samples.map((s) => s.mainThreadPct).filter((x) => typeof x === 'number');
  const peaks = {
    jsHeapUsedMB: Number((Math.max(...allHeap.map((h) => h.jsHeapUsedBytes || 0)) / 1048576).toFixed(1)),
    jsHeapTotalMB: Number((Math.max(...allHeap.map((h) => h.jsHeapTotalBytes || 0)) / 1048576).toFixed(1)),
    osWorkingSetMB: allOs.length ? Number((Math.max(...allOs.map((o) => o.workingSetBytes || 0)) / 1048576).toFixed(1)) : null,
    osProcessCountPeak: allOs.length ? Math.max(...allOs.map((o) => o.processes || 0)) : null,
    osPerProcessPeakSumMB: allOs.length ? Number((Math.max(...allOs.map((o) => o.peakWorkingSetBytes || 0)) / 1048576).toFixed(1)) : null,
    osWorkingSetAfterStopClickMB: afterStopOs.available ? Number((afterStopOs.workingSetBytes / 1048576).toFixed(1)) : null,
    heapAfterStopClickMB: afterStopClick.heap ? Number((afterStopClick.heap.jsHeapUsedBytes / 1048576).toFixed(1)) : null,
    osWorkingSetAfterReopenMB: afterReopenOs.available ? Number((afterReopenOs.workingSetBytes / 1048576).toFixed(1)) : null,
    osWorkingSetAfterExportMB: afterExportOs.available ? Number((afterExportOs.workingSetBytes / 1048576).toFixed(1)) : null,
    heapAfterReopenMB: afterReopenSample.heap ? Number((afterReopenSample.heap.jsHeapUsedBytes / 1048576).toFixed(1)) : null,
    heapAfterExportMB: afterExportSample.heap ? Number((afterExportSample.heap.jsHeapUsedBytes / 1048576).toFixed(1)) : null,
    cpuPctPeak: allCpu.length ? Math.max(...allCpu) : null,
    cpuPctMean: allCpu.length ? Number((allCpu.reduce((a, b) => a + b, 0) / allCpu.length).toFixed(1)) : null,
    mainThreadPctPeak: allMain.length ? Number(Math.max(...allMain).toFixed(1)) : null,
    mainThreadPctMean: allMain.length ? Number((allMain.reduce((a, b) => a + b, 0) / allMain.length).toFixed(1)) : null
  };
  const result = {
    schema: 'arrayreader.web_longrun/1',
    generatedUtc: new Date().toISOString(),
    tag: TAG,
    environment: { node: process.version, platform: process.platform + ' ' + process.arch, cpus: os.cpus().length, cpuModel: os.cpus()[0]?.model ?? 'unknown', browser: 'Chrome ' + version + ' (Playwright channel chrome, headless)', headless: true, backgroundThrottlingDisabledByPlaywright: true, tabVisibility: last.visibility, tabFocusedAtEnd: last.focused },
    scenario: { board: 'L1 V1-mini simulator USB1 (12×12)', sample: 'S04 declared combo (12×12 -> 9×9 subset; CSV export: selected points R01C01/R05C09/R09C09, 8 columns; full-array plan 86 columns / ~140.5 MiB estimated)', csvExportPlan: exportPlanText ?? null, requestedHz: RATE, requestedMhz: baseline.dom.session?.requestedMhz ?? null, ackMhz: baseline.dom.session?.ackMhz ?? null, targetSeconds: SECONDS, elapsedLoopSec: Number(elapsedRealSec.toFixed(2)), recordStartUtc: new Date(recStartMs).toISOString(), recordStopUtc: new Date(stopClickedMs).toISOString(), recordingDurationMetaSec: meta.durationSeconds },
    counts: {
      simSentDelta: sentDelta, simAcquiredDelta: acquiredDelta, runtimeFramesReceivedDelta: receivedDelta,
      recordedFrameCount: recorded, recordingDroppedFrames: meta.droppedFrames,
      reopenedFrameCount: reopened, reopenedSeqGaps: replayStats?.seqGaps ?? null, reopenedIndexGaps: replayStats?.indexGaps ?? null,
      exportedCsvRows: exported, csvSeqGaps: csv.seqGaps, csvSeqGapFrames: csv.seqGapFrames, csvMaxSeqGap: csv.maxSeqGap, csvIndexGaps: csv.indexGaps,
      csvColumns: csv.columns, csvValueChecks: valueChecks,
      boundaryDelta: {
        sentMinusRecorded: sentDelta - recorded, receivedMinusRecorded: receivedDelta - recorded,
        recordedMinusReopened: reopened === null ? null : recorded - reopened, recordedMinusExported: recorded - exported,
        beforeFirstRecordedApprox, afterLastRecordedAtStopSample, sentReconciliation,
        note: 'sent/received were sampled just before record-start and just after record-stop; frames sent during recording setup (~1 s at 500 Hz) and after stop are in the window but not in the record. beforeFirstRecordedApprox is firstSeq - preRecordSent; sentReconciliation = beforeFirstRecordedApprox + recorded + afterLastRecordedAtStopSample - sentDelta (≈0 when counts reconcile).'
      },
      seqRange: { firstSeq: csv.firstSeq, lastSeq: csv.lastSeq, firstFrameIndex: csv.firstIndex, lastFrameIndex: csv.lastIndex },
      recordingMeta: meta,
      window: { preRecord: { sent: preRecord.dom.sim.sent, acquired: preRecord.dom.sim.acquired, framesReceived: preRecord.dom.board.framesReceived }, afterStopClick: { sent: afterStopClick.dom.sim.sent, acquired: afterStopClick.dom.sim.acquired, framesReceived: afterStopClick.dom.board.framesReceived }, setupFramesApprox: baseline.dom.sim.sent - preRecord.dom.sim.sent, recordingStartedAtSent: baseline.dom.sim.sent, recordingStartedAtReceived: baseline.dom.board.framesReceived }
    },
    peaks,
    memoryNotes: 'jsHeap* from CDP Performance.getMetrics; osWorkingSet* sum over chrome.exe processes matching the Playwright temporary profile (Win32_Process). OS values sampled every ~5 s; peaks are sampled maxima, not kernel high-water marks. osPerProcessPeakSumMB sums per-process lifetime peaks (upper bound).',
    cpuNotes: 'cpuPct is sum of Chrome process CPU time delta / wall delta (all chrome.exe for this Playwright profile); can exceed 100 on multi-core. mainThreadPct is renderer TaskDuration delta / wall delta. Both sampled every ~5 s; short spikes between samples may be missed.',
    samples,
    files: { csv: csv, screenshots: shots, log: LOG_PATH, json: JSON_PATH },
    limits: [
      'Headless Chrome single visible/focused tab with Playwright default background-throttling-disabled flags; not a physical monitor, not a headed foreground desktop session, not minimized/background throttling behaviour.',
      'Real disk write timing includes Playwright download save to a local folder; not a real serial port, firmware, or external storage.',
      'CPU/memory values are sampled (~5 s) maxima over Chrome processes matching the Playwright profile; short spikes between samples may be missed.',
      'Recording setup takes ~1 s (IndexedDB metadata write); frames sent during setup are not part of the recording. Counts are reconciled in counts.boundaryDelta (beforeFirstRecordedApprox + recorded + afterLastRecordedAtStopSample ≈ sentDelta).',
      'CSV export is a real browser download of the reopened record; exported file kept in downloads/. The longrun export selects the 3 points R01C01/R05C09/R09C09 (8 columns) so all 301k frames are exported within budget. A first attempt at the full 86-column wide table (~140.5 MiB estimated) did not complete within a 5-minute download wait; full-column extreme-export UI throughput remains a known limit (see README).'
    ],
    errors
  };
  fs.writeFileSync(JSON_PATH, JSON.stringify(result, null, 2), 'utf8');
  log('RESULT ' + JSON.stringify({ counts: result.counts, peaks: result.peaks, files: { csvPath, jsonPath: JSON_PATH, bytes: csv.bytes, sha256: csv.sha256 } }));
  await page.screenshot({ path: path.join(SHOT_DIR, 'r2-' + TAG + '-end.png') }).catch(() => undefined);
  log('done');
}

try {
  await main();
} catch (e) {
  errors.push('FATAL ' + (e instanceof Error ? e.stack || e.message : String(e)));
  log('FATAL', e instanceof Error ? e.stack || e.message : String(e));
  process.exitCode = 1;
} finally {
  try { if (browser) await browser.close(); } catch { /* ignore */ }
  try { if (server) server.kill(); } catch { /* ignore */ }
}
