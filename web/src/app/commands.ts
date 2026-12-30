// Central command registry shared by menus, command palette, toolbar buttons and keyboard shortcuts.
// 中央命令注册表：菜单、命令面板、工具栏与快捷键复用同一动作与状态，避免重复发送命令。
import { t } from '../i18n';
import {
  activeTabId, capabilitiesOpen, closeTab, healthBoardId, healthOpen, openPage, openThemePicker,
  paletteOpen, settingsOpen, shortcutsOpen, toggleInspector, toggleOutput, toggleSidebar,
  aboutOpen, log, toast, setLanguage, settings
} from './ui';
import {
  activeBoard, addDualSimulation, addSimBoard, applyRateChange, boards, closeRateDialog, confirmRemoveSim,
  connectRealDevice, disconnectSelectedBoard, exportLocalBackup, fetchHealthStatus, findBoard, findRuntime,
  importRecordingFromPicker, injectFrameDrop, isBusyForReload, openRateDialog, openRecordingFromPicker,
  openRemoveSimDialog, openSerialDialog, openStopAllDialog, requestCsvExport, restoreLocalBackup,
  selectBoard, startAcquisition, stopBoard, targetMode, togglePauseView
} from './workbench';
import { pickLocalFiles } from '../core/export/filePick';

export type CommandGroup = 'file' | 'edit' | 'view' | 'device' | 'simulate' | 'go' | 'help';

export interface AppCommand {
  id: string;
  group: CommandGroup;
  labelKey: string;
  shortcut?: string;
  keywords?: string;
  run: () => unknown | Promise<unknown>;
  enabled?: () => boolean;
  disabledReasonKey?: string;
}

let lastTemplateState = 0;

function currentBoard() {
  return activeBoard.value;
}

export const COMMANDS: AppCommand[] = [
  // File
  { id: 'file.open_record', group: 'file', labelKey: 'menu.file.openRecord', keywords: 'open record zip 打开 记录 导入', run: () => openRecordingFromPicker() },
  { id: 'file.export_current', group: 'file', labelKey: 'menu.file.exportCurrent', keywords: 'csv export current 导出 当前 数据', run: () => requestCsvExport({ mode: 'current', target: targetMode.value }) },
  { id: 'file.backup', group: 'file', labelKey: 'menu.file.backup', keywords: 'backup local data 备份 本地 数据', run: () => exportLocalBackup() },
  {
    id: 'file.restore', group: 'file', labelKey: 'menu.file.restore', keywords: 'restore backup 恢复 备份',
    run: async () => {
      const files = await pickLocalFiles({ accept: '.json,application/json', multiple: false });
      if (files.length === 0) return;
      if (!window.confirm(t('settings.restoreWarning'))) return;
      await restoreLocalBackup(files[0]!);
    }
  },
  { id: 'file.close_tab', group: 'file', labelKey: 'menu.file.closeTab', keywords: 'close tab 关闭 标签', run: () => { const tab = activeTabId.value; if (tab !== 'welcome') closeTab(tab); } },

  // Edit
  { id: 'edit.undo', group: 'edit', labelKey: 'menu.edit.undo', keywords: 'undo wiring 撤销 接线', run: () => window.dispatchEvent(new CustomEvent('arrayreader:wiring-undo')), enabled: () => activeTabId.value === 'wiring' },
  { id: 'edit.redo', group: 'edit', labelKey: 'menu.edit.redo', keywords: 'redo wiring 重做 接线', run: () => window.dispatchEvent(new CustomEvent('arrayreader:wiring-redo')), enabled: () => activeTabId.value === 'wiring' },
  { id: 'edit.command_palette', group: 'edit', labelKey: 'menu.edit.commandPalette', shortcut: 'Ctrl+Shift+P', keywords: 'command palette 命令 面板', run: () => { paletteOpen.value = true; } },

  // View
  { id: 'view.sidebar', group: 'view', labelKey: 'menu.view.sidebar', shortcut: 'Ctrl+B', keywords: 'sidebar 侧栏', run: () => toggleSidebar() },
  { id: 'view.output', group: 'view', labelKey: 'menu.view.output', shortcut: 'Ctrl+J', keywords: 'output log 输出 日志', run: () => toggleOutput() },
  { id: 'view.inspector', group: 'view', labelKey: 'menu.view.inspector', shortcut: 'Ctrl+I', keywords: 'inspector 检查器', run: () => toggleInspector() },
  { id: 'view.appearance', group: 'view', labelKey: 'menu.view.appearance', shortcut: 'Ctrl+,', keywords: 'appearance settings theme font language 外观 偏好 主题 字号 语言', run: () => { settingsOpen.value = true; } },
  { id: 'view.theme', group: 'view', labelKey: 'settings.theme', keywords: 'theme color 主题 颜色', run: () => openThemePicker() },
  { id: 'view.language_zh', group: 'view', labelKey: 'common.zh', keywords: 'language 中文', run: () => setLanguage('zh') },
  { id: 'view.language_en', group: 'view', labelKey: 'common.en', keywords: 'language english 英文', run: () => setLanguage('en') },
  { id: 'view.tutorial', group: 'view', labelKey: 'menu.view.tutorial', shortcut: 'F1', keywords: 'tutorial help 教程 帮助', run: () => openPage('tutorial') },

  // Device
  { id: 'device.connect', group: 'device', labelKey: 'menu.device.connect', keywords: 'serial usb connect 串口 连接 真实 设备', run: () => { openSerialDialog(); openPage('boards'); } },
  { id: 'device.add_l1', group: 'device', labelKey: 'menu.device.addL1', keywords: 'sim l1 模拟', run: () => addSimBoard('l1') },
  { id: 'device.add_sim32', group: 'device', labelKey: 'menu.device.addSim32', keywords: 'sim 32 模拟', run: () => addSimBoard('sim32') },
  { id: 'device.add_dual', group: 'device', labelKey: 'menu.device.addDual', keywords: 'dual two boards 双板 仿真 123.456 8.125', run: () => addDualSimulation() },
  {
    id: 'device.refresh', group: 'device', labelKey: 'menu.device.refresh', keywords: 'refresh info reconnect 读取 身份',
    enabled: () => { const b = currentBoard(); return Boolean(b && b.sourceKind === 'sim' && (b.state === 'idle' || b.state === 'rejected' || b.state === 'session_lost')); },
    run: async () => { const b = currentBoard(); if (b) { const { reconnectBoard } = await import('./workbench'); await reconnectBoard(b.id); } }
  },
  {
    id: 'device.stop_board', group: 'device', labelKey: 'menu.device.stopBoard', keywords: 'stop board 停止 本板',
    enabled: () => { const b = currentBoard(); return Boolean(b && (b.state === 'acquiring' || b.state === 'single')); },
    run: async () => { const b = currentBoard(); if (b) await stopBoard(b.id); }
  },
  { id: 'device.stop_all', group: 'device', labelKey: 'menu.device.stopAll', keywords: 'stop all 停止 全部', run: () => openStopAllDialog('all') },
  {
    id: 'device.health', group: 'device', labelKey: 'menu.device.health', keywords: 'health status temperature 健康 温度 状态',
    run: () => { const b = currentBoard(); healthBoardId.value = b?.id ?? null; healthOpen.value = true; if (b) void fetchHealthStatus(b.id); }
  },
  {
    id: 'device.disconnect', group: 'device', labelKey: 'menu.device.disconnect', keywords: 'disconnect remove 断开 移除',
    enabled: () => Boolean(currentBoard()),
    run: () => { const b = currentBoard(); if (b) { if (b.sourceKind === 'sim') { openRemoveSimDialog(b.id); } else { void disconnectSelectedBoard(); } } }
  },

  // Simulate
  { id: 'simulate.add_l1', group: 'simulate', labelKey: 'menu.simulate.addL1', keywords: 'sim l1 模拟 520.833', run: () => addSimBoard('l1') },
  { id: 'simulate.add_sim32', group: 'simulate', labelKey: 'menu.simulate.addSim32', keywords: 'sim 32 双向 模拟 10', run: () => addSimBoard('sim32') },
  { id: 'simulate.dual', group: 'simulate', labelKey: 'menu.simulate.dual', keywords: 'dual 双板 123.456 8.125', run: () => addDualSimulation() },
  { id: 'simulate.drop', group: 'simulate', labelKey: 'menu.simulate.drop', keywords: 'drop lost frame test 漏帧 测试 缺帧', run: () => injectFrameDrop() },

  // Go
  { id: 'go.welcome', group: 'go', labelKey: 'menu.go.welcome', keywords: 'welcome start 欢迎 开始', run: () => openPage('welcome') },
  { id: 'go.boards', group: 'go', labelKey: 'menu.go.boards', keywords: 'board center 板卡 中心', run: () => openPage('boards') },
  { id: 'go.heatmap', group: 'go', labelKey: 'menu.go.heatmap', keywords: 'heatmap 热图', run: () => openPage('heatmap') },
  { id: 'go.sensors', group: 'go', labelKey: 'menu.go.sensors', keywords: 'sensor library 样片 传感器 档案', run: () => openPage('sensors') },
  { id: 'go.wiring', group: 'go', labelKey: 'menu.go.wiring', keywords: 'wiring mapping 接线 映射', run: () => openPage('wiring') },
  { id: 'go.records', group: 'go', labelKey: 'menu.go.records', keywords: 'recordings replay 记录 回放', run: () => openPage('records') },
  { id: 'go.export', group: 'go', labelKey: 'menu.go.export', keywords: 'csv export 导出', run: () => requestCsvExport({ mode: currentBoard()?.latestFrame ? 'current' : 'recording', recordingId: undefined, target: targetMode.value }) },
  { id: 'go.tutorial', group: 'go', labelKey: 'menu.go.tutorial', keywords: 'tutorial 教程', run: () => openPage('tutorial') },

  // Help
  { id: 'help.tutorial', group: 'help', labelKey: 'menu.help.tutorial', keywords: 'tutorial 教程', run: () => openPage('tutorial') },
  { id: 'help.shortcuts', group: 'help', labelKey: 'menu.help.shortcuts', keywords: 'shortcuts keyboard 快捷键', run: () => { shortcutsOpen.value = true; } },
  { id: 'help.capabilities', group: 'help', labelKey: 'menu.help.capabilities', keywords: 'browser capabilities serial 浏览器 设备 能力', run: () => { capabilitiesOpen.value = true; } },
  { id: 'help.about', group: 'help', labelKey: 'menu.help.about', keywords: 'about version 关于 版本', run: () => { aboutOpen.value = true; } }
];

export function getCommand(id: string): AppCommand | undefined {
  return COMMANDS.find((c) => c.id === id);
}

export function commandLabel(cmd: AppCommand): string {
  return t(cmd.labelKey);
}

export function isCommandEnabled(cmd: AppCommand): boolean {
  return cmd.enabled ? cmd.enabled() : true;
}

export async function executeCommand(cmd: AppCommand): Promise<void> {
  if (!isCommandEnabled(cmd)) {
    toast('info', t(cmd.disabledReasonKey ?? 'error.unsupportedCommand'));
    return;
  }
  try {
    await cmd.run();
  } catch (error) {
    const msg = error instanceof Error ? error.message : String(error);
    toast('error', t('error.unknown', { reason: msg }));
    log('error', t('error.unknown', { reason: msg }));
  }
}

export function searchCommands(query: string): AppCommand[] {
  const q = query.trim().toLowerCase();
  if (!q) return COMMANDS.slice();
  const scored: Array<{ cmd: AppCommand; score: number }> = [];
  for (const cmd of COMMANDS) {
    const label = commandLabel(cmd).toLowerCase();
    const hay = (label + ' ' + cmd.id + ' ' + (cmd.keywords ?? '') + ' ' + (cmd.shortcut ?? '')).toLowerCase();
    if (!hay.includes(q)) continue;
    let score = 0;
    if (label === q) score += 100;
    if (label.startsWith(q)) score += 50;
    if (label.includes(q)) score += 25;
    if (cmd.id.toLowerCase().includes(q)) score += 10;
    if (cmd.keywords?.toLowerCase().includes(q)) score += 5;
    scored.push({ cmd, score });
  }
  return scored.sort((a, b) => b.score - a.score).map((x) => x.cmd);
}