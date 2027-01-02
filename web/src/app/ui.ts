import { reactive, ref, computed, nextTick } from 'vue';
import {
  applyThemeVars, applyWorkbenchThemeVars, getTheme, THEMES, THEME_WIPE_ATTR,
  WORKBENCH_THEME_SCOPE_SELECTOR, type ThemeDef
} from './themes';
import { previewWipeDirection, type NavigationSource } from './navigation';
import { locale, setLocale, t, type Locale, type MessageKey } from '../i18n';
import { DISPLAY_REFRESH_OPTIONS, normalizeDisplayRefreshSetting, type DisplayRefreshSetting } from '../core/display';

// ---------------------------------------------------------------------------
// Browser-local settings / 浏览器本地设置
// ---------------------------------------------------------------------------
export const SETTINGS_KEY = 'arrayreader.web.v1.settings';
export const APP_VERSION = '1.0.0';
export const DESKTOP_REF_VERSION = '1.3.2';
export const DESKTOP_REF_DATE = '2026-12-30';
export const PROTOCOL_VERSION = '1.0';

export type PageId = 'welcome' | 'boards' | 'heatmap' | 'sensors' | 'wiring' | 'records' | 'export' | 'tutorial';

// Display refresh setting (Round 8): re-exported from the display core so the settings UI, pipeline and
// detectors share one type/option list. / 显示刷新率设置复用显示核心的类型与选项，设置界面、管线与检测器保持同一来源。
export { DISPLAY_REFRESH_OPTIONS, type DisplayRefreshSetting };
export const DISPLAY_REFRESH_MANUAL_OPTIONS: readonly number[] = DISPLAY_REFRESH_OPTIONS.filter((v): v is Exclude<DisplayRefreshSetting, 'auto'> => v !== 'auto');

export interface AppSettings {
  locale: Locale;
  theme: string;
  fontScale: number;
  /** Legacy display cap kept for migration/compatibility; new UI reads displayRefresh. / 旧绘制上限，保留用于迁移与兼容。 */
  drawFps: 30 | 60;
  /** Display refresh setting: 'auto' follows the detected screen. / 显示刷新率：auto 跟随屏幕。 */
  displayRefresh: DisplayRefreshSetting;
  /** Developer switch for experimental F/U profiles; off by default and never board-validated. / 实验档 F/U 开发开关，默认关，未实板验收。 */
  experimentalProfiles: boolean;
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
    displayRefresh: 'auto',
    experimentalProfiles: false,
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
    const parsed = JSON.parse(raw) as Partial<AppSettings> & { displayRefresh?: unknown; experimentalProfiles?: unknown };
    const merged = { ...base, ...parsed };
    if (merged.locale !== 'zh' && merged.locale !== 'en') merged.locale = base.locale;
    if (!THEMES.some((x) => x.id === merged.theme)) merged.theme = 'lavender';
    if (typeof merged.fontScale !== 'number' || merged.fontScale < 0.9 || merged.fontScale > 1.5) merged.fontScale = 1;
    if (merged.drawFps !== 30 && merged.drawFps !== 60) merged.drawFps = 30;
    // Migration: old storage only had drawFps (30/60). Without displayRefresh map 30/60; an explicit
    // displayRefresh wins and invalid values fall back to auto. / 迁移：旧存储只有 drawFps 时映射为 30/60；显式新值优先，非法回退 auto。
    if (parsed.displayRefresh === undefined || parsed.displayRefresh === null) {
      merged.displayRefresh = merged.drawFps === 60 ? 60 : 30;
    } else if (!isDisplayRefreshSetting(parsed.displayRefresh)) {
      merged.displayRefresh = 'auto';
    } else {
      merged.displayRefresh = parsed.displayRefresh;
    }
    merged.experimentalProfiles = typeof parsed.experimentalProfiles === 'boolean' ? parsed.experimentalProfiles : false;
    merged.sidebarWidth = Math.min(420, Math.max(240, Number(merged.sidebarWidth) || 288));
    merged.inspectorWidth = Math.min(420, Math.max(230, Number(merged.inspectorWidth) || 288));
    merged.outputHeight = Math.min(360, Math.max(72, Number(merged.outputHeight) || 112));
    return merged;
  } catch {
    return base;
  }
}

export const settings = reactive<AppSettings>(loadSettings());

export function isDisplayRefreshSetting(value: unknown): value is DisplayRefreshSetting {
  return (DISPLAY_REFRESH_OPTIONS as readonly unknown[]).includes(value);
}

export function normalizeDisplayRefresh(value: unknown): DisplayRefreshSetting {
  return normalizeDisplayRefreshSetting(value);
}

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

let lastNavigationSourceValue: NavigationSource = 'other';
/** Last navigation origin, used by the app shell to distinguish icon-rail clicks from drawer-internal navigation. */
export function getLastNavigationSource(): NavigationSource {
  return lastNavigationSourceValue;
}

export function openPage(page: PageId, options?: { refreshTitle?: string; source?: NavigationSource }): Tab {
  lastNavigationSourceValue = options?.source ?? 'other';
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
  if (tabs.some((tab) => tab.id === id)) {
    lastNavigationSourceValue = 'tabs';
    activeTabId.value = id;
  }
}

export function closeTab(id: string): void {
  const index = tabs.findIndex((tab) => tab.id === id);
  if (index < 0) return;
  const tab = tabs[index]!;
  if (tab.pinned) return;
  tabs.splice(index, 1);
  if (activeTabId.value === id) {
    const fallback = tabs[Math.min(index, tabs.length - 1)] ?? tabs[0];
    if (fallback) {
      lastNavigationSourceValue = 'tabs';
      activeTabId.value = fallback.id;
    }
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

/** Set the display refresh preference (auto or a manual cap) and persist it. / 设置并保存显示刷新率。 */
export function setDisplayRefresh(value: DisplayRefreshSetting): void {
  settings.displayRefresh = normalizeDisplayRefresh(value);
  saveSettings();
}

/** Toggle the experimental F/U profile developer switch. / 切换实验档开发开关。 */
export function setExperimentalProfiles(enabled: boolean): void {
  settings.experimentalProfiles = Boolean(enabled);
  saveSettings();
}

// ---------------------------------------------------------------------------
// Theme picker with scoped workbench preview / 主题选择：仅工作台揭色预览
// ---------------------------------------------------------------------------
/**
 * Three independent picker states: original (committed at entry), locked (candidate), preview (shown
 * in the picker copy). `shown` is the theme currently rendered by the workbench scope; it changes
 * inside the View Transition update callback so the old/new snapshots differ only in the workbench.
 * The root document stays on the committed theme, so the picker modal and its backdrop are stable.
 */
export const themePicker = reactive({
  open: false,
  original: settings.theme,
  locked: settings.theme,
  preview: settings.theme,
  shown: settings.theme
});

/** Reactive theme id the workbench canvases should paint (preview while a picker is open). */
export const activeWorkbenchThemeId = computed(() => themePicker.shown);

function reducedMotion(): boolean {
  return typeof window !== 'undefined' && Boolean(window.matchMedia?.('(prefers-reduced-motion: reduce)').matches);
}

interface ActiveViewTransition {
  skipTransition(): void;
  finished: Promise<unknown>;
}

let activeTransition: ActiveViewTransition | null = null;
let transitionToken = 0;
let previewSeq = 0;

function themeScopeEl(): HTMLElement | null {
  return typeof document !== 'undefined' ? document.querySelector<HTMLElement>(WORKBENCH_THEME_SCOPE_SELECTOR) : null;
}

function clearWipeAttr(): void {
  if (typeof document !== 'undefined') delete document.documentElement.dataset[THEME_WIPE_ATTR];
}

/** Synchronously set the workbench scope DOM, reactive state and canvas redraws (via sync watchers). */
function applyWorkbenchThemeNow(id: string): void {
  if (typeof document !== 'undefined') applyWorkbenchThemeVars(themeScopeEl(), id);
  themePicker.shown = id;
}

function cancelActiveTransition(): void {
  transitionToken++;
  const vt = activeTransition;
  activeTransition = null;
  clearWipeAttr();
  if (vt) {
    try { vt.skipTransition(); } catch { /* transition already finished */ }
  }
}

function finishTransition(token: number): void {
  if (token !== transitionToken) return;
  activeTransition = null;
  clearWipeAttr();
}

function canAnimateWipe(): boolean {
  return typeof document !== 'undefined'
    && typeof (document as Document & { startViewTransition?: unknown }).startViewTransition === 'function'
    && !reducedMotion();
}

/**
 * Reveal the target workbench theme (left→right for a new preview, right→left when restoring/cancelling).
 * Uses the browser's native View Transition snapshots of the real page: the picker modal is outside the
 * workbench scope and its UI is updated before the transition starts, so old and new snapshots differ only
 * in the workbench area and the modal stays visually stable. No DOM overlay, no copied components.
 * Reduced motion / unsupported browsers switch directly; stale callbacks are ignored by token.
 */
async function runWorkbenchWipe(targetId: string, direction: 'in' | 'out'): Promise<void> {
  if (typeof document === 'undefined') { themePicker.shown = targetId; return; }
  if (!canAnimateWipe()) {
    cancelActiveTransition();
    applyWorkbenchThemeNow(targetId);
    return;
  }
  cancelActiveTransition();
  const token = ++transitionToken;
  const root = document.documentElement;
  root.dataset[THEME_WIPE_ATTR] = direction;
  type VT = ActiveViewTransition & { ready?: Promise<unknown> };
  let vt: VT | null = null;
  try {
    vt = (document as Document & { startViewTransition: (cb: () => void) => VT }).startViewTransition(() => {
      if (token !== transitionToken) {
        try { vt?.skipTransition(); } catch { /* ignore */ }
        return;
      }
      applyWorkbenchThemeNow(targetId);
    });
  } catch {
    applyWorkbenchThemeNow(targetId);
    if (token === transitionToken) { activeTransition = null; clearWipeAttr(); }
    return;
  }
  activeTransition = vt;
  const done = (): void => finishTransition(token);
  // Skipping a transition rejects its ready/updateCallbackDone/finished promises; attach handlers to all
  // three so a superseded preview never surfaces as an unhandled AbortError in the page console.
  const vtAny = vt as unknown as { ready?: Promise<unknown>; updateCallbackDone?: Promise<unknown> };
  vtAny.ready?.catch(() => {});
  vtAny.updateCallbackDone?.catch(() => {});
  Promise.resolve(vt.finished).then(done, done);
  try { await vt.finished; } catch { /* skipped by a newer selection/cancel/apply */ }
}

export function openThemePicker(): void {
  cancelActiveTransition();
  previewSeq++;
  const committed = settings.theme;
  applyThemeVars(committed);
  applyWorkbenchThemeNow(committed);
  themePicker.original = committed;
  themePicker.locked = committed;
  themePicker.preview = committed;
  themePicker.open = true;
  settingsOpen.value = false;
  void openModalBase('theme');
}

export async function previewTheme(id: string): Promise<void> {
  if (!themePicker.open || themePicker.preview === id) return;
  themePicker.preview = id;
  const target = id;
  const seq = ++previewSeq;
  await nextTick();
  if (seq !== previewSeq || !themePicker.open) return;
  if (themePicker.shown === target) return;
  await runWorkbenchWipe(target, previewWipeDirection(target, themePicker.locked));
}

/** Restore the locked candidate (reverse wipe). Used when the pointer/focus leaves the preview cards. */
export async function restoreThemePicker(): Promise<void> {
  if (!themePicker.open) return;
  const target = themePicker.locked;
  const seq = ++previewSeq;
  if (themePicker.preview !== target) themePicker.preview = target;
  await nextTick();
  if (seq !== previewSeq || !themePicker.open) return;
  if (themePicker.shown === target) return;
  await runWorkbenchWipe(target, 'out');
}

export async function lockTheme(id: string): Promise<void> {
  if (!themePicker.open) return;
  const previousLocked = themePicker.locked;
  themePicker.locked = id;
  themePicker.preview = id;
  const seq = ++previewSeq;
  if (themePicker.shown === id) return;
  await nextTick();
  if (seq !== previewSeq || !themePicker.open) return;
  const direction: 'in' | 'out' = id === previousLocked ? 'out' : 'in';
  await runWorkbenchWipe(id, direction);
}

export async function cancelThemePicker(): Promise<void> {
  if (!themePicker.open) return;
  const original = themePicker.original;
  previewSeq++;
  cancelActiveTransition();
  themePicker.open = false;
  themePicker.preview = original;
  themePicker.locked = original;
  resetModal();
  await nextTick();
  if (themePicker.shown === original) { applyWorkbenchThemeNow(original); return; }
  await runWorkbenchWipe(original, 'out');
}

/** Commit the locked candidate exactly once. Returns false for duplicate calls / already-closed picker. */
export async function applyThemePicker(): Promise<boolean> {
  if (!themePicker.open) return false;
  const chosen = themePicker.locked;
  previewSeq++;
  cancelActiveTransition();
  themePicker.open = false;
  themePicker.original = chosen;
  themePicker.locked = chosen;
  themePicker.preview = chosen;
  settings.theme = chosen;
  saveSettings();
  // Root and workbench switch to the chosen theme in the same task, so the closing picker never
  // causes a second wipe or a flash; reopening reads the newly committed theme from the root.
  applyThemeVars(chosen);
  applyWorkbenchThemeNow(chosen);
  resetModal();
  log('info', t('theme.current') + ': ' + themeName(chosen));
  return true;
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
  /** Board-scoped success/info hint; hidden while another board is selected so stale session hints never show on a new board. */
  /** 板级成功/信息提示的归属板；切换到其它板时隐藏，避免旧会话成功提示留在新板上。 */
  boardId?: string;
}
export const toasts = reactive<ToastItem[]>([]);
let toastSeq = 1;
export function toast(kind: ToastItem['kind'], text: string, timeout = 4200, boardId?: string): number {
  const id = toastSeq++;
  toasts.push({ id, kind, text, ...(boardId ? { boardId } : {}) });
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
/** Pure predicate: global hints always show; board-scoped hints show only on their owning board. */
/** 纯谓词：全局提示始终显示；板级提示只在所属板显示。 */
export function toastVisibleForBoard(item: ToastItem, boardId: string | null | undefined): boolean {
  return !item.boardId || item.boardId === boardId;
}
export function visibleToastsForBoard(items: ToastItem[], boardId: string | null | undefined): ToastItem[] {
  return items.filter((item) => toastVisibleForBoard(item, boardId));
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
