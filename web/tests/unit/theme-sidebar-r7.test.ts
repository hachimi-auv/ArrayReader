// Round 7 unit tests: pure activity-rail/sidebar decisions and workbench-scoped theme tokens/timing.
import { describe, expect, it } from 'vitest';
import {
  activityClickDecision, helpClickDecision, previewWipeDirection, shouldAutoCloseDrawer
} from '../../src/app/navigation';
import {
  THEMES, THEME_HOVER_DELAY_MS, THEME_WIPE_MS, applyWorkbenchThemeVars, clearWorkbenchThemeVars,
  getTheme, themeColorScheme, themeCssVars
} from '../../src/app/themes';

describe('Round 7: activity rail sidebar rules', () => {
  it('implements the six-row desktop click table exactly (current icon toggles, other icon only navigates)', () => {
    const rows = [
      { beforePage: 'heatmap', beforeOpen: true, click: 'heatmap', afterPage: 'heatmap', afterOpen: false },
      { beforePage: 'heatmap', beforeOpen: false, click: 'records', afterPage: 'records', afterOpen: false },
      { beforePage: 'records', beforeOpen: false, click: 'sensors', afterPage: 'sensors', afterOpen: false },
      { beforePage: 'sensors', beforeOpen: false, click: 'sensors', afterPage: 'sensors', afterOpen: true },
      { beforePage: 'sensors', beforeOpen: true, click: 'records', afterPage: 'records', afterOpen: true },
      { beforePage: 'records', beforeOpen: true, click: 'records', afterPage: 'records', afterOpen: false }
    ];
    for (const row of rows) {
      const d = activityClickDecision(row.beforePage, row.click);
      const afterOpen = d.toggleSidebar ? !row.beforeOpen : row.beforeOpen;
      expect(d.navigate, JSON.stringify(row)).toBe(row.beforePage !== row.click);
      expect(d.toggleSidebar, JSON.stringify(row)).toBe(row.beforePage === row.click);
      expect(afterOpen, JSON.stringify(row)).toBe(row.afterOpen);
      if (row.beforePage !== row.click) expect(d.toggleSidebar).toBe(false);
    }
  });

  it('never toggles the sidebar for any other-icon pair, and always toggles for a current-icon click', () => {
    const pages = ['welcome', 'boards', 'heatmap', 'sensors', 'wiring', 'records', 'export', 'tutorial'];
    for (const active of pages) {
      for (const clicked of pages) {
        const d = activityClickDecision(active, clicked);
        expect(d.navigate).toBe(active !== clicked);
        expect(d.toggleSidebar).toBe(active === clicked);
      }
    }
  });

  it('uses the real active page (empty workspace has no active icon) instead of a last-clicked icon', () => {
    // Fresh welcome workspace: the first rail click only opens the target and leaves the current sidebar state alone.
    expect(activityClickDecision('welcome', 'records')).toEqual({ navigate: true, toggleSidebar: false });
    expect(activityClickDecision(null, 'boards')).toEqual({ navigate: true, toggleSidebar: false });
    // Active page is now records even if it was opened by a tab/palette: clicking records toggles once.
    expect(activityClickDecision('records', 'records')).toEqual({ navigate: false, toggleSidebar: true });
  });

  it('treats Help as navigation to the tutorial page under the same page rule', () => {
    expect(helpClickDecision('heatmap')).toEqual({ navigate: true, toggleSidebar: false });
    expect(helpClickDecision('welcome')).toEqual({ navigate: true, toggleSidebar: false });
    expect(helpClickDecision('tutorial')).toEqual({ navigate: false, toggleSidebar: true });
  });

  it('auto-closes the narrow drawer only for non-rail navigation (tabs, palette, shortcuts, sidebar items)', () => {
    expect(shouldAutoCloseDrawer(true, true, 'activity')).toBe(false);
    expect(shouldAutoCloseDrawer(true, true, 'tabs')).toBe(true);
    expect(shouldAutoCloseDrawer(true, true, 'other')).toBe(true);
    expect(shouldAutoCloseDrawer(true, false, 'tabs')).toBe(false);
    expect(shouldAutoCloseDrawer(true, false, 'other')).toBe(false);
    expect(shouldAutoCloseDrawer(false, true, 'tabs')).toBe(false);
    expect(shouldAutoCloseDrawer(false, true, 'other')).toBe(false);
  });
});

describe('Round 7: theme preview tokens and timing', () => {
  it('uses a 240–320 ms wipe and an 80–120 ms hover dwell', () => {
    expect(THEME_WIPE_MS).toBeGreaterThanOrEqual(240);
    expect(THEME_WIPE_MS).toBeLessThanOrEqual(320);
    expect(THEME_HOVER_DELAY_MS).toBeGreaterThanOrEqual(80);
    expect(THEME_HOVER_DELAY_MS).toBeLessThanOrEqual(120);
  });

  it('returns exactly the 15 raw colour tokens of the requested theme, never derived root tokens', () => {
    const vars = themeCssVars('lavender');
    expect(Object.keys(vars).sort()).toEqual([
      '--accent', '--bg', '--border', '--error', '--nav', '--ok', '--on-accent', '--on-status',
      '--panel', '--selected', '--status', '--text', '--top', '--warn', '--weak'
    ]);
    const theme = getTheme('lavender');
    expect(vars['--bg']).toBe(theme.colors.bg);
    expect(vars['--panel']).toBe(theme.colors.panel);
    expect(vars['--accent']).toBe(theme.colors.accent);
    expect(vars['--on-accent']).toBe(theme.colors.onAccent);
    expect(vars['--status']).toBe(theme.colors.status);
    expect(vars).not.toHaveProperty('--panel-soft');
    expect(vars).not.toHaveProperty('--focus-ring');
  });

  it('keeps preview/apply directions: new candidate reveals left→right, returning to the locked candidate right→left', () => {
    expect(previewWipeDirection('graphite', 'lavender')).toBe('in');
    expect(previewWipeDirection('contrast-light', 'lavender')).toBe('in');
    expect(previewWipeDirection('lavender', 'lavender')).toBe('out');
    expect(previewWipeDirection('graphite', 'graphite')).toBe('out');
  });

  it('maps native colour-scheme and preview data for dark, light and high-contrast themes', () => {
    expect(themeColorScheme('lavender')).toBe('light');
    expect(themeColorScheme('graphite')).toBe('dark');
    expect(themeColorScheme('indigo')).toBe('dark');
    expect(themeColorScheme('contrast')).toBe('dark');
    expect(themeColorScheme('contrast-light')).toBe('light');
    for (const t of THEMES) {
      const expected = t.kind.startsWith('dark') || t.kind === 'hc-dark' ? 'dark' : 'light';
      expect(themeColorScheme(t.id), t.id).toBe(expected);
    }
  });

  it('writes preview tokens/dataset/color-scheme to the workbench element only, and clears them', () => {
    const props = new Map<string, string>();
    const fake = {
      dataset: {} as Record<string, string>,
      style: {
        colorScheme: '',
        setProperty(k: string, v: string) { props.set(k, v); },
        removeProperty(k: string) { props.delete(k); }
      }
    } as unknown as HTMLElement;
    applyWorkbenchThemeVars(fake, 'graphite');
    expect(props.size).toBe(15);
    expect(props.get('--bg')).toBe(getTheme('graphite').colors.bg);
    expect(fake.dataset.theme).toBe('graphite');
    expect(fake.dataset.themeKind).toBe('dark');
    expect((fake as unknown as { style: { colorScheme: string } }).style.colorScheme).toBe('dark');
    clearWorkbenchThemeVars(fake);
    expect(props.size).toBe(0);
    expect(fake.dataset.theme).toBeUndefined();
    expect(fake.dataset.themeKind).toBeUndefined();
    expect((fake as unknown as { style: { colorScheme: string } }).style.colorScheme).toBe('');
  });
});
