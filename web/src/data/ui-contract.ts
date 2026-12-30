/**
 * Typed façade for the desktop-derived UI contract and tutorial content.
 * 桌面 UI 契约与教程数据的类型化门面。
 *
 * Data sources (read-only extraction; see 验收/第01轮/research/ui-reference.md):
 *  - `./ui-contract.json`: menus, 76 commands, shortcuts, shell/wizard labels, design tokens and brand/licence notes.
 *  - `./tutorials.json`: all 8 tutorial topics and 50 steps extracted from arrayreader/tutorial.py + i18n.
 *
 * Bilingual note / 双语说明: labels are verbatim desktop zh-CN/en-US strings. Placeholders such as
 * `{_0}`, `{name}`, `{req}` are preserved; use `label()` / `formatText()` to interpolate them.
 */
import contractJson from './ui-contract.json';
import tutorialsJson from './tutorials.json';

export type Locale = 'zh' | 'en';

export interface Bilingual {
  zh: string;
  en: string;
}

export type WebSupport = 'direct' | 'adapted' | 'desktop-only';

export interface MenuPath {
  top: string;
  zh: string[];
  en: string[];
}

export interface CommandAvailability {
  summary: Bilingual;
  reasonKeys?: string[];
}

export interface CommandWebMapping {
  support: WebSupport;
  entry: Bilingual;
  note?: string;
  noteKeys?: string[];
}

export interface CommandContract {
  id: string;
  labelKey?: string | null;
  labelLiteral?: string;
  stateLabels?: Record<string, string>;
  speed?: string;
  shortcutHint?: string;
  shortcutKeys?: string[];
  checkable?: boolean;
  runtimeInjected?: boolean;
  menuPaths: MenuPath[];
  otherEntries: string[];
  availability: CommandAvailability;
  completion: Bilingual;
  web: CommandWebMapping;
}

export interface ShortcutEntry {
  id: string;
  commandId?: string | null;
  keys: string[];
  shortcutHint?: string;
  scope: string;
  browserRisk: 'low' | 'medium' | 'high';
  browserConflicts?: string[];
  webAlternative: Bilingual;
  note?: string;
}

export interface ThemeItem {
  id: string;
  kind: string;
  name: string;
  name_en: string;
  colors: Record<string, string>;
}

export interface TutorialStep {
  id: string;
  actionId: string;
  targets: string[];
  completionSignal: string;
  completionKey: string;
  completion: Bilingual;
  titleKey: string;
  title: Bilingual;
  bodyKey: string;
  body: Bilingual;
  hintKey: string;
  hint: Bilingual;
}

export interface TutorialTopic {
  id: string;
  titleKey: string;
  title: Bilingual;
  summaryKey: string;
  summary: Bilingual;
  stepCount: number;
  steps: TutorialStep[];
}

export interface TutorialsData {
  schema: string;
  meta: Record<string, unknown>;
  entryPoints: Record<string, unknown>;
  modes: Record<string, unknown>;
  topics: TutorialTopic[];
  targets: Record<string, { key: string; label: Bilingual; fallback?: boolean }>;
  ui: Record<string, Bilingual>;
  rules: Record<string, unknown>;
  limits: Record<string, unknown>;
}

export interface UiContract {
  schema: string;
  meta: {
    title: string;
    generated: string;
    readDate: string;
    desktopBaseline: Record<string, unknown>;
    languageOrder: string[];
    localeKeys: Record<Locale, string>;
    webEntryLegend: Record<string, string>;
    knownDivergences: string[];
    counts: Record<string, number>;
    [key: string]: unknown;
  };
  labels: Record<string, Bilingual>;
  menus: {
    topMenus: Array<{ id: string; labelKey: string; label: Bilingual; plain: Bilingual; mnemonic: string; items: unknown[] }>;
    submenus: Record<string, Record<string, unknown>>;
    otherMenus: Record<string, unknown>;
    commandPalette: Record<string, unknown>;
  };
  commands: Record<string, CommandContract>;
  shortcuts: {
    list: ShortcutEntry[];
    nonCommand: Array<Record<string, unknown>>;
    browserReservedKeys: Array<{ keys: string[]; browser: string }>;
    policy: string[];
  };
  ui: Record<string, Record<string, unknown>>;
  tutorial: { dataFile: string; schema: string; tutorialVersion: string; topicCount: number; stepCount: number; [key: string]: unknown };
  themes: { order: string[]; groups: Array<{ id: string; labelKey: string; themes: string[] }>; items: ThemeItem[] };
  design: Record<string, unknown>;
  brand: Record<string, unknown>;
}

/** Full desktop UI contract. / 完整桌面 UI 契约。 */
export const uiContract = contractJson as unknown as UiContract;

/** Tutorial curriculum (8 topics / 50 steps, bilingual). / 教程课程（8 专题 / 50 步，中英）。 */
export const tutorials = tutorialsJson as unknown as TutorialsData;

/** Stable command ids in declaration order (including the 6 replay-speed commands). */
export const COMMAND_IDS: readonly string[] = Object.keys(uiContract.commands);

/** Theme ids in picker order (14 built-in themes; `system` is a synthetic follow-system entry). */
export const THEME_IDS: readonly string[] = uiContract.themes.order;

/** Locale key used by the contract vs. the app locale code. / 契约语言键与应用 locale 的对应。 */
export const LOCALE_TO_CONTRACT: Record<Locale, string> = { zh: 'zh-CN', en: 'en-US' };

// Lazy merged index: contract labels + tutorial topics/steps/completion/targets/UI copy.
// 延迟合并索引：契约标签 + 教程专题/步骤/完成判据/目标/界面文案，统一由 label() 查询。
let labelIndex: Record<string, Bilingual> | null = null;

function buildLabelIndex(): Record<string, Bilingual> {
  if (labelIndex) return labelIndex;
  const index: Record<string, Bilingual> = { ...uiContract.labels };
  const add = (key: string, value: Bilingual | undefined): void => {
    if (key && value && !(key in index)) index[key] = value;
  };
  for (const [suffix, value] of Object.entries(tutorials.ui)) add(`ui.tutorial.${suffix}`, value);
  for (const [id, entry] of Object.entries(tutorials.targets)) add(`ui.tutorial.target.${id}.label`, entry.label);
  for (const topic of tutorials.topics) {
    add(topic.titleKey, topic.title);
    add(topic.summaryKey, topic.summary);
    for (const step of topic.steps) {
      add(step.titleKey, step.title);
      add(step.bodyKey, step.body);
      add(step.hintKey, step.hint);
      add(step.completionKey, step.completion);
    }
  }
  labelIndex = index;
  return index;
}

/** Resolve `{_0}`, `{0}` and `{name}` placeholders. / 解析 `{_0}`、`{0}` 与 `{name}` 占位符。 */
export function formatText(template: string, params: Record<string, string | number> = {}): string {
  return template.replace(/\{(_?\d+|[A-Za-z_][A-Za-z0-9_]*)\}/g, (match, token: string) => {
    const bare = token.startsWith('_') ? token.slice(1) : token;
    if (bare in params) return String(params[bare]);
    if (token in params) return String(params[token]);
    return match;
  });
}

/**
 * Resolve a desktop message id to the requested locale (optionally interpolating placeholders).
 * 按消息 ID 取当前语言文案（可选填充占位符）；未命中时返回 key 本身，便于发现缺译。
 */
export function label(key: string, locale: Locale = 'zh', params?: Record<string, string | number>): string {
  const entry = buildLabelIndex()[key];
  if (!entry) return key;
  const text = locale === 'en' ? entry.en : entry.zh;
  return params ? formatText(text, params) : text;
}

/** Strip desktop `&` mnemonics (e.g. `文件(&F)` → `文件`, `&File` → `File`) for web menus. */
export function stripMnemonic(text: string): string {
  return text.replace(/\(&[A-Za-z]\)/g, '').replace(/&/g, '');
}

/** Plain (mnemonic-free) localized label, safe to render in web menus/buttons. 去掉助记符的显示文案。 */
export function plainLabel(key: string, locale: Locale = 'zh', params?: Record<string, string | number>): string {
  return stripMnemonic(label(key, locale, params));
}

/** Look up a raw bilingual label entry (contract first, then tutorial copy). */
export function bilingual(key: string): Bilingual | undefined {
  return buildLabelIndex()[key];
}

/** Whether any label source (contract or tutorial) defines the key. */
export function hasLabel(key: string): boolean {
  return key in buildLabelIndex();
}

/** Look up one command by stable desktop id. / 按稳定命令 ID 查询。 */
export function command(id: string): CommandContract | undefined {
  return uiContract.commands[id];
}

/** Commands grouped by their first top-level menu (utility for menu builders). */
export function commandsByTopMenu(topId: string): CommandContract[] {
  return Object.values(uiContract.commands).filter((cmd) => cmd.menuPaths.some((p) => p.top === topId));
}

/** Look up a tutorial topic by id. / 按专题 ID 查询教程。 */
export function tutorialTopic(id: string): TutorialTopic | undefined {
  return tutorials.topics.find((topic) => topic.id === id);
}

/** Look up a tutorial target label (e.g. `side.rate` → 整帧率输入 / Frame-rate input). */
export function tutorialTargetLabel(targetId: string, locale: Locale = 'zh'): string {
  const entry = tutorials.targets[targetId];
  if (!entry) return targetId;
  return locale === 'en' ? entry.label.en : entry.label.zh;
}

export default uiContract;
