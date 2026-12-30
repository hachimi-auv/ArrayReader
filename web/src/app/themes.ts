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

/** Apply CSS custom properties for a theme without persisting it. / 只应用主题变量，不持久化。 */
export function applyThemeVars(id: string): void {
  if (typeof document === 'undefined') return;
  // Inline view-transition animations from older builds must not survive a hot update.
  try {
    if (document.documentElement.style.viewTransitionName) document.documentElement.style.viewTransitionName = '';
  } catch {
    // ignore unsupported style property
  }
  const theme = getTheme(id);
  const root = document.documentElement;
  for (const [key, cssVar] of Object.entries(cssVarMap) as [keyof ThemeColors, string][]) {
    root.style.setProperty(cssVar, theme.colors[key]);
  }
  root.dataset.theme = theme.id;
  root.dataset.themeKind = theme.kind;
  root.style.colorScheme = theme.kind.startsWith('dark') || theme.kind === 'contrast' ? 'dark' : 'light';
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.setAttribute('content', theme.colors.top);
}

// Active wipe overlay. It never receives pointer events, so theme preview/cancel can never trap input
// even when a browser throttles animations (background tab, headless automation, low-power mode).
// 揭色遮罩不接收指针事件；即使动画被后台节流，也不会阻塞点击或键盘操作。
interface ActiveWipe {
  el: HTMLElement;
  timer: number;
}
let activeWipe: ActiveWipe | null = null;

function clearWipe(): void {
  if (!activeWipe) return;
  window.clearTimeout(activeWipe.timer);
  activeWipe.el.remove();
  activeWipe = null;
}

/**
 * Wipe a theme change from left to right (preview/apply) or right to left (cancel).
 * A solid overlay in the previous theme's colours slides away above the already-applied new theme;
 * it uses a real DOM element (not View Transitions), so it is testable and never blocks interaction.
 * 使用真实 DOM 遮罩实现从左向右揭色（取消时反向），遮罩不拦截交互；减少动效时直接切换。
 */
export async function wipeThemeTo(
  targetId: string,
  direction: 'in' | 'out' = 'in',
  reducedMotion = false
): Promise<void> {
  if (typeof document === 'undefined') return;
  const root = document.documentElement;
  const from = getTheme(root.dataset.theme || targetId);
  const target = getTheme(targetId);
  clearWipe();
  applyThemeVars(targetId);
  if (reducedMotion) return;
  const overlay = document.createElement('div');
  overlay.className = 'arrayreader-theme-wipe';
  overlay.setAttribute('aria-hidden', 'true');
  overlay.style.cssText = 'position:fixed;inset:0;z-index:1500;pointer-events:none;background:' + from.colors.bg + ';';
  const band = document.createElement('div');
  band.style.cssText = 'position:absolute;left:0;right:0;top:0;height:' + '42px' + ';background:' + from.colors.top + ';';
  overlay.appendChild(band);
  document.body.appendChild(overlay);
  const fromClip = 'inset(0 0 0 0)';
  // "in": old theme is removed from the left while the new one appears left→right.
  // "out": old (preview) theme is removed from the right while the original appears right→left.
  const toClip = direction === 'in' ? 'inset(0 0 0 100%)' : 'inset(0 100% 0 0)';
  let animation: Animation | null = null;
  try {
    animation = overlay.animate([{ clipPath: fromClip }, { clipPath: toClip }], {
      duration: 320,
      easing: 'cubic-bezier(.22,.8,.25,1)',
      fill: 'forwards'
    });
  } catch {
    // Web Animations unavailable: remove the overlay immediately; the new theme is already applied.
    overlay.remove();
    return;
  }
  const timer = window.setTimeout(() => {
    if (activeWipe && activeWipe.el === overlay) clearWipe();
  }, 460);
  activeWipe = { el: overlay, timer };
  try {
    await animation.finished;
  } catch {
    // Animation cancelled by a newer wipe; that wipe owns cleanup now.
  }
  if (activeWipe && activeWipe.el === overlay) clearWipe();
}

export function themeDisplayName(theme: ThemeDef, locale: 'zh' | 'en'): string {
  return locale === 'en' ? theme.name_en : theme.name;
}
