// Theme catalogue loaded from the desktop baseline JSON files.
// 主题目录来自桌面基线 JSON 文件。
export interface ThemeColors {
  bg: string;
  panel: string;
  nav: string;
  top: string;
  border: string;
  text: string;
  weak: string;
  accent: string;
  onAccent: string;
  selected: string;
  ok: string;
  warn: string;
  error: string;
  status: string;
  onStatus: string;
}

export interface ThemeDef {
  schema: number;
  id: string;
  name: string;
  name_en: string;
  kind: 'light' | 'dark' | 'hc-light' | 'hc-dark' | string;
  colors: ThemeColors;
}

const modules = import.meta.glob('../assets/themes/*.json', {
  eager: true,
  import: 'default'
}) as Record<string, ThemeDef>;

const preferredOrder = ['lavender', 'graphite', 'contrast', 'contrast-light'];
const allThemes = Object.values(modules).filter((t) => t && t.schema === 1 && t.colors);
export const THEMES: ThemeDef[] = [...allThemes].sort((a, b) => {
  const ai = preferredOrder.indexOf(a.id);
  const bi = preferredOrder.indexOf(b.id);
  if (ai !== -1 || bi !== -1) {
    if (ai === -1) return 1;
    if (bi === -1) return -1;
    return ai - bi;
  }
  return a.id.localeCompare(b.id);
});

export function getTheme(id: string): ThemeDef {
  return THEMES.find((t) => t.id === id) ?? THEMES[0]!;
}

/** Timing and selectors shared by the app and acceptance tests. */
export const THEME_WIPE_MS = 280;
export const THEME_HOVER_DELAY_MS = 100;
export const WORKBENCH_THEME_SCOPE_SELECTOR = '.workbench-theme-scope';
export const THEME_WIPE_ATTR = 'themeWipe';

const cssVarMap: Record<keyof ThemeColors, string> = {
  bg: '--bg',
  panel: '--panel',
  nav: '--nav',
  top: '--top',
  border: '--border',
  text: '--text',
  weak: '--weak',
  accent: '--accent',
  onAccent: '--on-accent',
  selected: '--selected',
  ok: '--ok',
  warn: '--warn',
  error: '--error',
  status: '--status',
  onStatus: '--on-status'
};

/** Raw theme colour tokens. Derived tokens (--panel-soft, --focus-ring, …) are recomputed by CSS
 * inside both :root and .workbench-theme-scope from these colours, so a workbench preview never
 * inherits derived colours resolved for the committed modal theme.
 */
export function themeCssVars(id: string): Record<string, string> {
  const theme = getTheme(id);
  const vars: Record<string, string> = {};
  for (const [key, cssVar] of Object.entries(cssVarMap) as [keyof ThemeColors, string][]) {
    vars[cssVar] = theme.colors[key];
  }
  return vars;
}

/** Native form colour-scheme for a theme (dark for dark kinds and the dark high-contrast theme). */
export function themeColorScheme(id: string): 'dark' | 'light' {
  const kind = getTheme(id).kind;
  return kind.startsWith('dark') || kind === 'hc-dark' ? 'dark' : 'light';
}

/** Apply the committed theme to the document root. Modals, overlays and the theme picker live under
 * this root scope, so they keep the committed theme while only .workbench-theme-scope previews another.
 */
export function applyThemeVars(id: string): void {
  if (typeof document === 'undefined') return;
  // Inline view-transition animations from older builds must not survive a hot update.
  try {
    if (document.documentElement.style.viewTransitionName) document.documentElement.style.viewTransitionName = '';
  } catch {
    // ignore unsupported style property
  }
  // Legacy solid wipe layer from older builds must never survive a hot update.
  if (typeof document.querySelectorAll === 'function') {
    for (const el of Array.from(document.querySelectorAll('.arrayreader-theme-wipe'))) el.remove();
  }
  const theme = getTheme(id);
  const root = document.documentElement;
  for (const [cssVar, value] of Object.entries(themeCssVars(theme.id))) {
    root.style.setProperty(cssVar, value);
  }
  root.dataset.theme = theme.id;
  root.dataset.themeKind = theme.kind;
  root.style.colorScheme = themeColorScheme(theme.id);
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.setAttribute('content', theme.colors.top);
}

/**
 * Apply a preview theme to the workbench wrapper only (inline colour tokens + dataset + native
 * color-scheme). Called synchronously inside the View Transition update callback so the new
 * snapshot is captured with the real workbench content and theme. The modal is outside this scope.
 */
export function applyWorkbenchThemeVars(el: HTMLElement | null, id: string): void {
  if (!el) return;
  const theme = getTheme(id);
  for (const [cssVar, value] of Object.entries(themeCssVars(theme.id))) el.style.setProperty(cssVar, value);
  el.dataset.theme = theme.id;
  el.dataset.themeKind = theme.kind;
  el.style.colorScheme = themeColorScheme(theme.id);
}

export function clearWorkbenchThemeVars(el: HTMLElement | null): void {
  if (!el) return;
  for (const cssVar of Object.values(cssVarMap)) el.style.removeProperty(cssVar);
  delete el.dataset.theme;
  delete el.dataset.themeKind;
  el.style.removeProperty('color-scheme');
  el.style.colorScheme = '';
}

export function themeDisplayName(theme: ThemeDef, locale: 'zh' | 'en'): string {
  return locale === 'en' ? theme.name_en : theme.name;
}
