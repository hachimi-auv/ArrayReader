// Round 7: pure navigation / sidebar decision rules for the left activity rail.
// 第 07 轮：左侧活动栏点击与侧栏开合判定（纯函数，便于单测）。

export type NavigationSource = 'activity' | 'tabs' | 'other';

export interface ActivityClickDecision {
  /** True when the click navigates to another page; false when it only toggles the sidebar. */
  navigate: boolean;
  /** True when the click toggles the sidebar (current active page rule). */
  toggleSidebar: boolean;
}

/**
 * Clicking the already-active activity icon toggles the sidebar once; clicking any other icon
 * only navigates and must not write the sidebar open state. The decision uses the real active
 * page (from the active tab), never a remembered last-clicked icon.
 */
export function activityClickDecision(activePage: string | null | undefined, clickedPage: string): ActivityClickDecision {
  if (activePage === clickedPage) return { navigate: false, toggleSidebar: true };
  return { navigate: true, toggleSidebar: false };
}

/** Help actually navigates to the tutorial page, so it follows the same page rule as the tutorial icon. */
export function helpClickDecision(activePage: string | null | undefined): ActivityClickDecision {
  return activityClickDecision(activePage, 'tutorial');
}

/**
 * App-level narrow drawer auto-close: drawer-internal actions (tabs, palette, shortcuts, sidebar items,
 * workbench actions) may yield the screen, but icon-rail navigation must leave the open/closed state untouched.
 */
export function shouldAutoCloseDrawer(narrow: boolean, sidebarOpen: boolean, source: NavigationSource): boolean {
  return Boolean(narrow && sidebarOpen && source !== 'activity');
}

/** Direction of the theme preview wipe: returning to the locked candidate is a reverse (right-to-left) wipe. */
export function previewWipeDirection(targetId: string, lockedId: string): 'in' | 'out' {
  return targetId === lockedId ? 'out' : 'in';
}
