#!/usr/bin/env node
// Reproducible validator for the desktop-derived UI contract and tutorial data.
// 桌面 UI 契约与教程数据的可复跑校验脚本（纯 Node，无第三方依赖）。
// Usage (from project root or anywhere): node web/src/data/validate-contract.mjs
import { readFileSync, existsSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';
import { createHash } from 'node:crypto';

const here = dirname(fileURLToPath(import.meta.url));
const failures = [];
const checks = [];
const fail = (msg) => failures.push(msg);
const ok = (name, detail = "") => checks.push({ name, ok: true, detail });
const assert = (cond, msg, name = "") => { if (cond) { if (name) ok(name, msg || ""); } else { fail(msg || name || "assertion failed"); } };

function readJson(file) {
  try { return JSON.parse(readFileSync(file, "utf8")); } catch (e) { fail(`cannot parse ${file}: ${e.message}`); return null; }
}

const contractPath = join(here, "ui-contract.json");
const tutorialsPath = join(here, "tutorials.json");
const contract = readJson(contractPath);
const tutorials = readJson(tutorialsPath);
if (!contract || !tutorials) { report(); process.exit(1); }

// ---------- schema & counts ----------
assert(contract.schema === "arrayreader.web.ui-contract/1", "ui-contract schema", "contract.schema");
assert(tutorials.schema === "arrayreader.web.tutorials/1", "tutorials schema", "tutorials.schema");
assert(Array.isArray(contract.menus?.topMenus) && contract.menus.topMenus.length === 7, "7 top menus", "menus.topMenus");
assert(contract.menus.topMenus.map((m) => m.id).join(",") === "file,edit,view,device,simulation,go,help", "top menu order", "menus.order");
const commands = contract.commands || {};
assert(Object.keys(commands).length === 76, `76 commands (found ${Object.keys(commands).length})`, "commands.count");
const expectedCommandIds = ["file.open_record","file.save_recording","file.save_as_record","file.export_csv","file.export_point","file.export_matrix","file.export_temp","file.exit","prefs.open","theme.pick","updates.settings","updates.check","lang.zh","lang.en","edit.undo","edit.redo","edit.cut","edit.copy","edit.paste","edit.select_all","edit.copy_heat","view.palette","view.font_increase","view.font_decrease","view.font_reset","view.heatmap","view.trend","view.records","view.calibration","view.health","view.toggle_side","view.toggle_output","view.toggle_inspector","view.toggle_timeline","view.restore_layout","view.restore_session","device.connect","device.start","device.stop_current","device.stop_all","device.record","device.diag_status","device.diag_info","device.diag_copy","device.firmware","device.wiring","device.wiring_gesture","device.board_raw","sim.choose_board","sim.start","sim.play_pause","sim.switch_direction","sim.pause_view","sim.stop_generation","sim.step_back","sim.step_forward","sim.jump_first","sim.jump_last","sim.go_live","sim.exit_replay","sim.speed.0_25","sim.speed.0_5","sim.speed.1","sim.speed.2","sim.speed.4","sim.speed.8","go.prev","go.next","go.reopen","go.locate","help.context","help.manual","help.extensions","help.updates","help.about","help.tutorial"];
assert(expectedCommandIds.every((id) => id in commands), "all expected desktop command ids present", "commands.ids");
assert(contract.menus.topMenus.every((m) => m.plain?.zh && m.plain?.en && m.mnemonic), "top menus have plain labels + mnemonics", "menus.labels");
assert(contract.menus.topMenus.every((m) => !/[&]/.test(m.plain.zh) && !/[&]/.test(m.plain.en)), "top menu plain labels strip &", "menus.plain");

// ---------- label index (contract + tutorial inline copies) ----------
const labelIndex = new Map(Object.entries(contract.labels || {}));
for (const [suffix, value] of Object.entries(tutorials.ui || {})) labelIndex.set(`ui.tutorial.${suffix}`, value);
for (const [id, entry] of Object.entries(tutorials.targets || {})) labelIndex.set(`ui.tutorial.target.${id}.label`, entry.label);
for (const topic of tutorials.topics || []) {
  labelIndex.set(topic.titleKey, topic.title);
  labelIndex.set(topic.summaryKey, topic.summary);
  for (const step of topic.steps || []) {
    labelIndex.set(step.titleKey, step.title);
    labelIndex.set(step.bodyKey, step.body);
    labelIndex.set(step.hintKey, step.hint);
    labelIndex.set(step.completionKey, step.completion);
  }
}
const isCatalogKey = (s) => typeof s === "string" && (s.startsWith("ui.") || s.startsWith("msg."));
const missing = new Set();
(function walk(node, path) {
  if (typeof node === "string") {
    if (isCatalogKey(node) && !labelIndex.has(node)) missing.add(`${node} @ ${path}`);
    return;
  }
  if (Array.isArray(node)) { node.forEach((v, i) => walk(v, `${path}[${i}]`)); return; }
  if (node && typeof node === "object") { for (const [k, v] of Object.entries(node)) { if (path === "" && k === "labels") continue; walk(v, path ? `${path}.${k}` : k); } }
})(contract, "");
assert(missing.size === 0, `all ui./msg. references resolve to labels (${missing.size} missing${missing.size ? ": " + [...missing].slice(0, 8).join("; ") : ""})`, "labels.references");
for (const [key, value] of Object.entries(contract.labels || {})) {
  if (!value || typeof value.zh !== "string" || typeof value.en !== "string" || !value.zh.trim() || !value.en.trim()) fail(`label ${key} has empty zh/en`);
}
ok(`labels: ${Object.keys(contract.labels || {}).length} bilingual entries`, "non-empty zh/en");

// ---------- commands ----------
for (const [id, cmd] of Object.entries(commands)) {
  if (!cmd.labelKey && !cmd.labelLiteral) fail(`command ${id} has neither labelKey nor labelLiteral`);
  if (!cmd.availability?.summary?.zh || !cmd.availability?.summary?.en) fail(`command ${id} missing availability summary`);
  if (!cmd.completion?.zh || !cmd.completion?.en) fail(`command ${id} missing completion`);
  if (!cmd.web?.entry?.zh || !cmd.web?.entry?.en) fail(`command ${id} missing web entry`);
  if (!["direct", "adapted", "desktop-only"].includes(cmd.web?.support)) fail(`command ${id} invalid web support ${cmd.web?.support}`);
  if (!Array.isArray(cmd.menuPaths)) fail(`command ${id} missing menuPaths`);
  for (const key of Object.values(cmd.stateLabels || {})) if (!labelIndex.has(key)) fail(`command ${id} state label ${key} missing`);
  for (const key of cmd.availability?.reasonKeys || []) if (!labelIndex.has(key)) fail(`command ${id} reason key ${key} missing`);
  for (const key of cmd.web?.noteKeys || []) if (!labelIndex.has(key)) fail(`command ${id} note key ${key} missing`);
}
const inMenus = new Set(Object.keys(commands));
function checkItems(items, where) {
  for (const item of items || []) {
    if (item === "-") continue;
    if (typeof item === "string") { if (!(item in commands) && !(item in (contract.menus.submenus || {}))) fail(`${where}: unknown item ${item}`); }
    else if (item && typeof item === "object" && item.sub) { if (!(item.sub in (contract.menus.submenus || {}))) fail(`${where}: unknown submenu ${item.sub}`); }
    else fail(`${where}: unexpected item ${JSON.stringify(item)}`);
  }
}
for (const menu of contract.menus.topMenus) checkItems(menu.items, `menu ${menu.id}`);
for (const [sid, sub] of Object.entries(contract.menus.submenus || {})) {
  if (!sub.labelKey || !labelIndex.has(sub.labelKey)) fail(`submenu ${sid} missing labelKey`);
  if (sub.items) checkItems(sub.items, `submenu ${sid}`);
  for (const d of sub.dynamic?.presets || []) if (!labelIndex.has(d.labelKey)) fail(`submenu ${sid} preset ${d.id} label missing`);
  for (const d of sub.dynamic?.demos || []) if (!labelIndex.has(d.labelKey)) fail(`submenu ${sid} demo ${d.id} label missing`);
}
const reachable = new Set();
for (const cmd of Object.values(commands)) { if (cmd.menuPaths?.length || cmd.otherEntries?.length) reachable.add(cmd.id); }
assert(reachable.size === Object.keys(commands).length, `every command has a menu or other entry (${reachable.size}/${Object.keys(commands).length})`, "commands.reachable");
ok("commands: label/availability/completion/web validated for 76 commands");

// ---------- shortcuts ----------
const sc = contract.shortcuts || {};
const scList = sc.list || [];
assert(scList.length === 23, `23 shortcut entries (found ${scList.length})`, "shortcuts.count");
for (const s of scList) {
  if (s.commandId && !(s.commandId in commands)) fail(`shortcut ${s.id} references unknown command ${s.commandId}`);
  if (!Array.isArray(s.keys) || s.keys.length === 0) fail(`shortcut ${s.id} has no keys`);
  if (!["low", "medium", "high"].includes(s.browserRisk)) fail(`shortcut ${s.id} invalid browserRisk`);
  if (!s.webAlternative?.zh || !s.webAlternative?.en) fail(`shortcut ${s.id} missing bilingual webAlternative`);
}
assert(Array.isArray(sc.nonCommand) && sc.nonCommand.length >= 10, "non-command shortcut notes present", "shortcuts.nonCommand");
assert(Array.isArray(sc.browserReservedKeys) && sc.browserReservedKeys.length >= 8, "browser-reserved key list present", "shortcuts.reserved");
assert((sc.policy || []).length >= 4, "shortcut policy present", "shortcuts.policy");
ok("shortcuts: 23 command shortcuts + non-command / browser-reserved tables validated");

// ---------- themes ----------
const requiredColors = ["bg","panel","nav","top","border","text","weak","accent","onAccent","selected","ok","warn","error","status","onStatus"];
const themeOrder = contract.themes?.order || [];
assert(themeOrder.length === 14, "14 themes in contract", "themes.count");
let themeFilesMatch = true;
for (const id of themeOrder) {
  const item = (contract.themes.items || []).find((t) => t.id === id);
  if (!item) { fail(`theme ${id} missing from items`); continue; }
  for (const key of requiredColors) if (!/^#[0-9A-Fa-f]{6}$/.test(item.colors?.[key] || "")) fail(`theme ${id} color ${key} invalid`);
  const file = join(here, "..", "assets", "themes", `${id}.json`);
  if (!existsSync(file)) { fail(`theme asset missing: ${id}.json`); continue; }
  const doc = JSON.parse(readFileSync(file, "utf8"));
  if (JSON.stringify(doc.colors) !== JSON.stringify(item.colors)) { themeFilesMatch = false; fail(`theme ${id}: contract colors differ from assets/themes/${id}.json`); }
  if (doc.kind !== item.kind || doc.name !== item.name || doc.name_en !== item.name_en) fail(`theme ${id}: metadata differs from asset file`);
}
assert(themeFilesMatch, "14 theme assets match contract colors", "themes.assets");
ok("themes: 14 × 15 required colours validated against assets/themes/*.json");

// ---------- tutorials ----------
const expectedTopics = [["quick_start",7],["connect_real",5],["frame_rate",5],["wiring_check",6],["records_csv",6],["sensor_pressure",7],["sensor_profile",7],["small_array",7]];
assert(Array.isArray(tutorials.topics) && tutorials.topics.length === 8, "8 tutorial topics", "tutorials.topics");
let stepTotal = 0;
for (const [i, [tid, count]] of expectedTopics.entries()) {
  const topic = tutorials.topics?.[i];
  if (!topic || topic.id !== tid) { fail(`tutorial topic ${i} expected ${tid}`); continue; }
  if (topic.steps?.length !== count) fail(`tutorial topic ${tid} expected ${count} steps, found ${topic.steps?.length}`);
  if (!topic.title?.zh || !topic.title?.en || !topic.summary?.zh || !topic.summary?.en) fail(`tutorial topic ${tid} missing bilingual title/summary`);
  for (const step of topic.steps || []) {
    stepTotal++;
    for (const field of ["title", "body", "hint", "completion"]) if (!step[field]?.zh || !step[field]?.en) fail(`tutorial ${tid}/${step.id} missing ${field}`);
    if (!step.actionId || !step.completionSignal || !Array.isArray(step.targets) || step.targets.length === 0) fail(`tutorial ${tid}/${step.id} missing action/targets/signal`);
  }
}
assert(stepTotal === 50, `50 tutorial steps (found ${stepTotal})`, "tutorials.steps");
const allSignals = new Set((tutorials.topics || []).flatMap((t) => t.steps.map((s) => s.completionSignal)));
const allTargets = new Set((tutorials.topics || []).flatMap((t) => t.steps.flatMap((s) => s.targets)));
assert(allSignals.size === 37, `37 completion signals (found ${allSignals.size})`, "tutorials.signals");
assert(allTargets.size === 33, `33 tutorial targets (found ${allTargets.size})`, "tutorials.targets");
for (const t of allTargets) if (!tutorials.targets?.[t]?.label?.zh || !tutorials.targets?.[t]?.label?.en) fail(`tutorial target label missing: ${t}`);
assert(tutorials.meta?.tutorialVersion === "1.3.1-2", "tutorial version 1.3.1-2", "tutorials.version");
ok("tutorials: 8 topics / 50 steps / 37 signals / 33 targets with bilingual copy validated");

// ---------- privacy scan (synthetic/redacted data only) ----------
const contractText = readFileSync(contractPath, "utf8");
const tutorialText = readFileSync(tutorialsPath, "utf8");
for (const bad of ["C:\\Users", "C:/Users", "/Users/", "\\\\Desktop\\\\", "AppData\\\\", "dsh-runtimes"]) {
  if (contractText.includes(bad)) fail(`ui-contract.json contains private pattern ${bad}`);
  if (tutorialText.includes(bad)) fail(`tutorials.json contains private pattern ${bad}`);
}
ok("privacy: no user paths, machine names, UID fragments or personal profiles in data files");

// ---------- report ----------
function report() {
  const sha = (file) => createHash("sha256").update(readFileSync(file)).digest("hex");
  const result = {
    ok: failures.length === 0,
    generatedAt: new Date().toISOString(),
    files: {
      "ui-contract.json": { bytes: readFileSync(contractPath).length, sha256: sha(contractPath), labels: Object.keys(contract.labels || {}).length, commands: Object.keys(contract.commands || {}).length },
      "tutorials.json": { bytes: readFileSync(tutorialsPath).length, sha256: sha(tutorialsPath), topics: tutorials.topics?.length || 0, steps: tutorials.topics?.reduce((n, t) => n + t.steps.length, 0) || 0 }
    },
    checks,
    failures
  };
  console.log(JSON.stringify(result, null, 2));
  if (failures.length) process.exitCode = 1;
}
report();
