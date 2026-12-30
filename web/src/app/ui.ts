import { reactive, ref, computed } from 'vue';
import { applyThemeVars, getTheme, THEMES, wipeThemeTo, type ThemeDef } from './themes';
import { locale, setLocale, t, type Locale, type MessageKey } from '../i18n';

// ---------------------------------------------------------------------------
// Browser-local settings / 浏览器本地设置
// ---------------------------------------------------------------------------
export const SETTINGS_KEY = 'arrayreader.web.v1.settings';
export const APP_VERSION = '1.0.0';
export const DESKTOP_REF_VERSION = '1.3.2';
export const DESKTOP_REF_DATE = '2026-12-30';
export const PROTOCOL_VERSION = '1.0';

export type PageId = 'welcome' | 'boards' | 'heatmap' | 'sensors' | 'wiring' | 'records' | 'export' | 'tutorial';

export interface AppSettings {
  locale: Locale;
  theme: string;
  fontScale: number;
  drawFps: 30 | 60;
  outputVisible: boolean;
  sidebarOpen: boolean;
  sidebarWidth: number;
  inspectorVisible: boolean;
  inspectorWidth: number;
  outputHeight: number;
  tutorialSeen: boolean;
  installDismissed: boolean;
}

export interface Tab {
  id: string;
  page: PageId;
  titleKey: MessageKey | string;
  pinned?: boolean;
}

function defaultSettings(): AppSettings {
  const savedLocale = (typeof navigator !== 'undefined' && navigator.language || '').toLowerCase().startsWith('zh') ? 'zh' : 'en';
  return {
    locale: savedLocale,
    theme: 'lavender',
    fontScale: 1,
    drawFps: 30,
    outputVisible: typeof window !== 'undefined' ? window.innerHeight >= 700 : true,
    sidebarOpen: typeof window !== 'undefined' ? window.innerWidth >= 1000 : true,
    sidebarWidth: 288,
    inspectorVisible: true,
    inspectorWidth: 288,
    outputHeight: 112,
    tutorialSeen: false,
    installDismissed: false
  };
}

function loadSettings(): AppSettings {
  const base = defaultSettings();
  try {
    const raw = localStorage.getItem(SETTINGS_KEY);
    if (!raw) return base;
    const parsed = JSON.parse(raw) as Partial<AppSettings>;
    const merged = { ...base, ...parsed };
    if (merged.locale !== 'zh' && merged.locale !== 'en') merged.locale = base.locale;
    if (!THEMES.some((x) => x.id === merged.theme)) merged.theme = 'lavender';
    if (typeof merged.fontScale !== 'number' || merged.fontScale < 0.9 || merged.fontScale > 1.5) merged.fontScale = 1;
    if (merged.drawFps !== 30 && merged.drawFps !== 60) merged.drawFps = 30;
    merged.sidebarWidth = Math.min(420, Math.max(240, Number(merged.sidebarWidth) || 288));
    merged.inspectorWidth = Math.min(420, Math.max(230, Number(merged.inspectorWidth) || 288));
    merged.outputHeight = Math.min(360, Math.max(72, Number(merged.outputHeight) || 112));
    return merged;
  } catch {
    return base;
  }
}

export const settings = reactive<AppSettings>(loadSettings());

export function saveSettings(): void {
  try {
    localStorage.setItem(SETTINGS_KEY, JSON.stringify(settings));
  } catch {
    // Quota or private mode; UI still works for this tab. / 隐私模式或配额不足时仅本次会话有效。
  }
}

export function applyFontScale(): void {
  if (typeof document !== 'undefined') {
    document.documentElement.style.setProperty('--font-scale', String(settings.fontScale));
  }
}

export function applyInitialPreferences(): void {
  setLocale(settings.locale);
  applyThemeVars(settings.theme);
  applyFontScale();
  if (typeof document !== 'undefined') document.title = t('app.title');
}

// ---------------------------------------------------------------------------
// Tabs / 多标签工作区
// ---------------------------------------------------------------------------
export const tabs = reactive<Tab[]>([
  { id: 'welcome', page: 'welcome', titleKey: 'tabs.welcome', pinned: true }
]);
export const activeTabId = ref('welcome');

const pageTitleKeys: Record<PageId, MessageKey> = {
  welcome: 'tabs.welcome',
  boards: 'tabs.boards',
  heatmap: 'tabs.heatmap',
  sensors: 'tabs.sensors',
  wiring: 'tabs.wiring',
  records: 'tabs.records',
  export: 'tabs.export',
  tutorial: 'tabs.tutorial'
};

export function openPage(page: PageId, options?: { refreshTitle?: string }): Tab {
  const existing = tabs.find((tab) => tab.page === page);
  if (existing) {
    if (options?.refreshTitle) existing.titleKey = options.refreshTitle;
    activeTabId.value = existing.id;
    return existing;
  }
  const tab: Tab = {
    id: page,
    page,
    titleKey: options?.refreshTitle ?? pageTitleKeys[page],
    pinned: page === 'welcome'
  };
  tabs.push(tab);
  activeTabId.value = tab.id;
  return tab;
}

export function activateTab(id: string): void {
  if (tabs.some((tab) => tab.id === id)) activeTabId.value = id;
}

export function closeTab(id: string): void {
  const index = tabs.findIndex((tab) => tab.id === id);
  if (index < 0) return;
  const tab = tabs[index]!;
  if (tab.pinned) return;
  tabs.splice(index, 1);
  if (activeTabId.value === id) {
    const fallback = tabs[Math.min(index, tabs.length - 1)] ?? tabs[0];
    if (fallback) activeTabId.value = fallback.id;
  }
}

export const activeTab = computed(() => tabs.find((tab) => tab.id === activeTabId.value) ?? tabs[0]!);

export function tabLabel(tab: Tab): string {
  return t(tab.titleKey);
}

// ---------------------------------------------------------------------------
// Sidebar / inspector / output layout and responsive state
// ---------------------------------------------------------------------------
export const viewport = reactive({
  width: typeof window !== 'undefined' ? window.innerWidth : 1440,
  height: typeof window !== 'undefined' ? window.innerHeight : 850,
  narrow: typeof window !== 'undefined' ? window.innerWidth < 980 : false,
  short: typeof window !== 'undefined' ? window.innerHeight < 620 : false
});

export function updateViewport(): void {
  if (typeof window === 'undefined') return;
  viewport.width = window.innerWidth;
  viewport.height = window.innerHeight;
  viewport.narrow = window.innerWidth < 980;
  viewport.short = window.innerHeight < 620;
}

export function toggleSidebar(force?: boolean): void {
  settings.sidebarOpen = force ?? !settings.sidebarOpen;
  if (viewport.narrow && settings.sidebarOpen) settings.inspectorVisible = false;
  saveSettings();
}

export function toggleOutput(force?: boolean): void {
  settings.outputVisible = force ?? !settings.outputVisible;
  saveSettings();
}

export function toggleInspector(force?: boolean): void {
  settings.inspectorVisible = force ?? !settings.inspectorVisible;
  saveSettings();
}

export function setFontScale(value: number): void {
  settings.fontScale = Math.min(1.5, Math.max(0.9, Math.round(value * 100) / 100));
  applyFontScale();
  saveSettings();
}

export function setLanguage(next: Locale): void {
  settings.locale = next;
  setLocale(next);
  saveSettings();
  if (typeof document !== 'undefined') document.title = t('app.title');
}

// ---------------------------------------------------------------------------
// Theme picker with left-to-right wipe / 主题选择与揭色预览
// ---------------------------------------------------------------------------
export const themePicker = reactive({
  open: false,
  original: 'lavender',
  locked: 'lavender',
  preview: 'lavender'
});

function reducedMotion(): boolean {
  return typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
}

export function openThemePicker(): void {
  themePicker.original = settings.theme;
  themePicker.locked = settings.theme;
  themePicker.preview = settings.theme;
  themePicker.open = true;
  settingsOpen.value = false;
  void openModalBase('theme');
}

export async function previewTheme(id: string): Promise<void> {
  if (!themePicker.open || themePicker.preview === id) return;
  themePicker.preview = id;
  await wipeThemeTo(id, 'in', reducedMotion());
}

export async function lockTheme(id: string): Promise<void> {
  if (!themePicker.open) return;
  const wasSame = themePicker.preview === id;
  themePicker.locked = id;
  themePicker.preview = id;
  if (!wasSame) await wipeThemeTo(id, 'in', reducedMotion());
}

export async function cancelThemePicker(): Promise<void> {
  if (!themePicker.open) return;
  const original = themePicker.original;
  themePicker.open = false;
  await wipeThemeTo(original, 'out', reducedMotion());
  resetModal();
}

export async function applyThemePicker(): Promise<void> {
  const chosen = themePicker.locked;
  settings.theme = chosen;
  saveSettings();
  themePicker.open = false;
  // Ensure root reflects the chosen theme even if preview was interrupted.
  applyThemeVars(chosen);
  resetModal();
  log('info', t('theme.current') + ': ' + themeName(chosen));
}

export function themeName(id: string): string {
  return getTheme(id)[settings.locale === 'en' ? 'name_en' : 'name'];
}

// Keep body scroll locked while any modal is open. A small stack handles nested modals.
export const modalStack = reactive<string[]>([]);
export function openModalBase(name: string): void {
  if (!modalStack.includes(name)) modalStack.push(name);
  document.body.classList.add('modal-open');
}
export function closeModalBase(name: string): void {
  const i = modalStack.indexOf(name);
  if (i >= 0) modalStack.splice(i, 1);
  if (modalStack.length === 0) document.body.classList.remove('modal-open');
}
function resetModal(): void {
  closeModalBase('theme');
}

// ---------------------------------------------------------------------------
// App-level overlays / 应用级弹窗
// ---------------------------------------------------------------------------
export const settingsOpen = ref(false);
export const paletteOpen = ref(false);
/** Reactive count of open BaseModal instances; avoids stale DOM lookups in global shortcut handling. */
export const baseModalOpenCount = ref(0);
export const shortcutsOpen = ref(false);
export const capabilitiesOpen = ref(false);
export const aboutOpen = ref(false);
export const healthOpen = ref(false);
export const healthBoardId = ref<string | null>(null);

// ---------------------------------------------------------------------------
// Toasts and output log / 提示与输出日志
// ---------------------------------------------------------------------------
export interface ToastItem {
  id: number;
  kind: 'info' | 'ok' | 'warn' | 'error';
  text: string;
}
export const toasts = reactive<ToastItem[]>([]);
let toastSeq = 1;
export function toast(kind: ToastItem['kind'], text: string, timeout = 4200): number {
  const id = toastSeq++;
  toasts.push({ id, kind, text });
  if (toasts.length > 5) toasts.splice(0, toasts.length - 5);
  if (timeout > 0) {
    setTimeout(() => dismissToast(id), timeout);
  }
  return id;
}
export function dismissToast(id: number): void {
  const i = toasts.findIndex((x) => x.id === id);
  if (i >= 0) toasts.splice(i, 1);
}

export interface LogEntry {
  id: number;
  time: number;
  level: 'info' | 'warn' | 'error';
  text: string;
}
export const outputLog = reactive<LogEntry[]>([]);
let logSeq = 1;
export function log(level: LogEntry['level'], text: string): void {
  outputLog.push({ id: logSeq++, time: Date.now(), level, text });
  if (outputLog.length > 600) outputLog.splice(0, outputLog.length - 600);
}
export function clearLog(): void {
  outputLog.splice(0, outputLog.length);
}

export function errorText(error: unknown, fallbackKey: MessageKey = 'error.unknown'): string {
  if (error instanceof Error && error.message) return error.message;
  if (typeof error === 'string' && error) return error;
  return t(fallbackKey, { reason: String(error ?? '') });
}

// Generic focus trap helper used by modal components.
export function getFocusable(root: HTMLElement | null): HTMLElement[] {
  if (!root) return [];
  return Array.from(
    root.querySelectorAll<HTMLElement>(
      'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'
    )
  ).filter((el) => el.offsetParent !== null || el === document.activeElement);
}
