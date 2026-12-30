import { ref, computed } from 'vue';
import { zh, type MessageKey } from './zh';
import { en } from './en';

export type Locale = 'zh' | 'en';
export type { MessageKey };

// Locale is UI-only state; storage keys, point identifiers and CSV headers never depend on it.
// 语言仅用于界面显示；存储键、测点编号与 CSV 字段名不随语言变化。
export const locale = ref<Locale>('zh');

const dictionaries: Record<Locale, Record<string, string>> = { zh, en };

export function setLocale(next: Locale): void {
  locale.value = next === 'en' ? 'en' : 'zh';
  if (typeof document !== 'undefined') document.documentElement.lang = locale.value === 'en' ? 'en' : 'zh-CN';
}

export function t(key: MessageKey | string, params?: Record<string, string | number>): string {
  const dict = dictionaries[locale.value] || zh;
  let text = dict[key] ?? (zh as Record<string, string>)[key] ?? key;
  if (params) {
    for (const [name, value] of Object.entries(params)) {
      text = text.split('{' + name + '}').join(String(value));
    }
  }
  return text;
}

export const messages = computed(() => dictionaries[locale.value]);
