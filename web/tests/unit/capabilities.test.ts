// Round 6 unit tests: capability report probing (raw API vs effective secure-context availability) and the
// deterministic presentation model (badges, hints, warnings, authorization note) for every environment state.
import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  apiProbeLabel, capabilityPresentation, capabilityWarningMessageKey, detectCapabilities,
  type CapabilityReport, type CapabilityRowKey,
} from '../../src/app/capabilities';
import { zh } from '../../src/i18n/zh';
import { en } from '../../src/i18n/en';

function caps(overrides: Partial<CapabilityReport> = {}): CapabilityReport {
  return {
    secureContext: true, serial: true, serialApi: true, fileSystemAccess: true, fileSaveApi: true,
    directoryPicker: true, directoryPickerApi: true, indexedDB: true, serviceWorker: true, storageEstimate: true,
    protocol: 'https:', userAgent: 'test-agent', language: 'zh-CN', online: true, ...overrides
  };
}
function row(p: ReturnType<typeof capabilityPresentation>, key: CapabilityRowKey) {
  const r = p.rows.find((x) => x.key === key);
  if (!r) throw new Error('missing row ' + key);
  return r;
}
const ALL_KEYS: CapabilityRowKey[] = ['secure', 'serial', 'fs', 'dir', 'idb', 'sw', 'storage'];
function expectI18nKeys(p: ReturnType<typeof capabilityPresentation>) {
  const messages = [zh, en] as unknown as Array<Record<string, string>>;
  for (const m of messages) {
    for (const r of p.rows) { expect(m[r.labelKey], 'label ' + r.labelKey).toBeTruthy(); expect(m[r.hintKey], 'hint ' + r.hintKey).toBeTruthy(); }
    for (const w of p.warnings) expect(m[capabilityWarningMessageKey(w)], 'warning ' + w).toBeTruthy();
    if (p.showAuthNote) expect(m['capabilities.authNote']).toBeTruthy();
  }
}

describe('Round 6: capability presentation derives every badge and warning from the probe result', () => {
  it('secure context with all APIs usable: all cards available, neutral hints, no negative warnings, auth note', () => {
    const p = capabilityPresentation(caps());
    expect(p.rows.map((r) => r.key)).toEqual(ALL_KEYS);
    expect(p.rows.every((r) => r.ok)).toBe(true);
    expect(row(p, 'secure').hintKey).toBe('capabilities.secureYes');
    expect(row(p, 'serial').hintKey).toBe('capabilities.serialNote');
    expect(row(p, 'fs').hintKey).toBe('capabilities.fsYes');
    expect(row(p, 'dir').hintKey).toBe('capabilities.dirYes');
    expect(row(p, 'idb').hintKey).toBe('capabilities.idbYes');
    expect(row(p, 'sw').hintKey).toBe('capabilities.offlineNote');
    expect(row(p, 'storage').hintKey).toBe('capabilities.storageYes');
    expect(p.warnings).toEqual([]);
    expect(p.showAuthNote).toBe(true);
    // Positive/neutral copy never claims authorization/connection: serial note explicitly says available != permission/connected.
    expect(zh['capabilities.serialNote']).toContain('不代表已授权或已连接');
    expect(en['capabilities.serialNote']).toContain('does not mean permission was granted or a board is connected');
    expect(zh['capabilities.fsYes']).toContain('不代表已授权写盘');
    expect(en['capabilities.fsYes']).toContain('does not mean writing is permitted');
    expectI18nKeys(p);
  });
  it('secure + only serial missing: only the serial warning/hint, save and secure stay positive', () => {
    const p = capabilityPresentation(caps({ serial: false, serialApi: false }));
    expect(row(p, 'secure').ok).toBe(true);
    expect(row(p, 'serial').ok).toBe(false);
    expect(row(p, 'serial').hintKey).toBe('capabilities.serialNoCard');
    expect(row(p, 'fs').ok).toBe(true);
    expect(row(p, 'fs').hintKey).toBe('capabilities.fsYes');
    expect(row(p, 'dir').ok).toBe(true);
    expect(p.warnings).toEqual(['serial']);
    expect(p.showAuthNote).toBe(true);
    expect(zh['capabilities.serialNo']).toContain('模拟板');
    expect(zh['capabilities.serialNo']).toContain('浏览器下载 CSV 仍可用');
    expect(en['capabilities.serialNo']).toContain('simulators');
    expect(en['capabilities.serialNo']).toContain('browser-download CSV still work');
    // Card hint and warning are not the same duplicated text.
    expect(row(p, 'serial').hintKey).not.toBe(capabilityWarningMessageKey('serial'));
    expectI18nKeys(p);
  });
  it('secure + only save missing: only the file-save warning; serial and directory picker remain independent', () => {
    const p = capabilityPresentation(caps({ fileSystemAccess: false, fileSaveApi: false }));
    expect(row(p, 'fs').ok).toBe(false);
    expect(row(p, 'fs').hintKey).toBe('capabilities.fsNoCard');
    expect(row(p, 'dir').ok).toBe(true);
    expect(row(p, 'dir').hintKey).toBe('capabilities.dirYes');
    expect(row(p, 'serial').ok).toBe(true);
    expect(row(p, 'secure').ok).toBe(true);
    expect(p.warnings).toEqual(['fs']);
    expect(p.showAuthNote).toBe(true);
    expect(zh['capabilities.fsNo']).toContain('浏览器下载');
    expect(en['capabilities.fsNo']).toContain('browser downloads');
    expect(row(p, 'fs').hintKey).not.toBe(capabilityWarningMessageKey('fs'));
    expectI18nKeys(p);
  });
  it('secure + serial, save and directory all missing: two independent warnings, secure stays available, no auth note', () => {
    const p = capabilityPresentation(caps({ serial: false, serialApi: false, fileSystemAccess: false, fileSaveApi: false, directoryPicker: false, directoryPickerApi: false }));
    expect(row(p, 'secure').ok).toBe(true);
    expect(row(p, 'serial').hintKey).toBe('capabilities.serialNoCard');
    expect(row(p, 'fs').hintKey).toBe('capabilities.fsNoCard');
    expect(row(p, 'dir').hintKey).toBe('capabilities.dirNo');
    expect(p.warnings).toEqual(['serial', 'fs']);
    expect(p.showAuthNote).toBe(false);
    expectI18nKeys(p);
  });
  it('insecure context with raw APIs present: environment is blamed first; only one warning, no browser-unsupported copy', () => {
    const p = capabilityPresentation(caps({ secureContext: false, serial: false, fileSystemAccess: false, directoryPicker: false }));
    expect(row(p, 'secure').ok).toBe(false);
    expect(row(p, 'secure').hintKey).toBe('capabilities.secureCardNo');
    expect(row(p, 'serial').ok).toBe(false);
    expect(row(p, 'serial').hintKey).toBe('capabilities.serialBlockedEnv');
    expect(row(p, 'fs').ok).toBe(false);
    expect(row(p, 'fs').hintKey).toBe('capabilities.fsBlockedEnv');
    expect(row(p, 'dir').ok).toBe(false);
    expect(row(p, 'dir').hintKey).toBe('capabilities.dirBlockedEnv');
    expect(p.warnings).toEqual(['secure']);
    expect(p.showAuthNote).toBe(false);
    // No environment-blocked hint equals a browser-unsupported message.
    expect(row(p, 'serial').hintKey).not.toBe('capabilities.serialNo');
    expect(row(p, 'serial').hintKey).not.toBe('capabilities.serialNoCard');
    expect(row(p, 'fs').hintKey).not.toBe('capabilities.fsNo');
    expect(row(p, 'fs').hintKey).not.toBe('capabilities.fsNoCard');
    expect(row(p, 'dir').hintKey).not.toBe('capabilities.dirNo');
    expect(zh['capabilities.secureNo']).toContain('HTTPS 地址或 localhost');
    expect(zh['capabilities.secureNo']).toContain('浏览器下载 CSV 仍可用');
    expect(en['capabilities.secureNo']).toContain('HTTPS or localhost');
    expect(en['capabilities.secureNo']).toContain('browser-download CSV still work');
    // Only one warning key is produced; insecure never adds serial/fs warnings even when raw APIs are missing.
    const p2 = capabilityPresentation(caps({ secureContext: false, serial: false, serialApi: false, fileSystemAccess: false, fileSaveApi: false, directoryPicker: false, directoryPickerApi: false }));
    expect(p2.warnings).toEqual(['secure']);
    expect(row(p2, 'serial').hintKey).toBe('capabilities.serialBlockedEnv');
    expect(row(p2, 'fs').hintKey).toBe('capabilities.fsBlockedEnv');
    expectI18nKeys(p);
  });
  it('directory picker is evaluated independently from file saving', () => {
    const dirOnlyMissing = capabilityPresentation(caps({ directoryPicker: false, directoryPickerApi: false }));
    expect(row(dirOnlyMissing, 'fs').ok).toBe(true);
    expect(row(dirOnlyMissing, 'dir').ok).toBe(false);
    expect(row(dirOnlyMissing, 'dir').hintKey).toBe('capabilities.dirNo');
    expect(dirOnlyMissing.warnings).toEqual([]);
    const saveOnlyMissing = capabilityPresentation(caps({ fileSystemAccess: false, fileSaveApi: false }));
    expect(row(saveOnlyMissing, 'fs').ok).toBe(false);
    expect(row(saveOnlyMissing, 'dir').ok).toBe(true);
    expect(saveOnlyMissing.warnings).toEqual(['fs']);
    const bothMissing = capabilityPresentation(caps({ fileSystemAccess: false, fileSaveApi: false, directoryPicker: false, directoryPickerApi: false }));
    expect(row(bothMissing, 'fs').ok).toBe(false);
    expect(row(bothMissing, 'dir').ok).toBe(false);
    expect(bothMissing.warnings).toEqual(['fs']);
  });
  it('storage/offline notes: IDB, Service Worker and quota failures use their own hints', () => {
    const p = capabilityPresentation(caps({ indexedDB: false, serviceWorker: false, storageEstimate: false }));
    expect(row(p, 'idb').ok).toBe(false);
    expect(row(p, 'idb').hintKey).toBe('capabilities.idbNo');
    expect(row(p, 'sw').ok).toBe(false);
    expect(row(p, 'sw').hintKey).toBe('capabilities.swNo');
    expect(row(p, 'storage').ok).toBe(false);
    expect(row(p, 'storage').hintKey).toBe('capabilities.storageNo');
    expect(p.warnings).toEqual([]);
    expect(zh['capabilities.offlineNote']).toContain('首次加载需要网络');
    expect(en['capabilities.offlineNote']).toContain('first load requires network');
    expect(zh['capabilities.swNo']).toContain('首次加载需要网络');
    expect(zh['capabilities.idbNo']).toContain('无法持久保存');
    expectI18nKeys(p);
  });
  it('warning message keys and diagnostic probe labels are stable', () => {
    expect(capabilityWarningMessageKey('secure')).toBe('capabilities.secureNo');
    expect(capabilityWarningMessageKey('serial')).toBe('capabilities.serialNo');
    expect(capabilityWarningMessageKey('fs')).toBe('capabilities.fsNo');
    expect(apiProbeLabel(true)).toBe('function');
    expect(apiProbeLabel(false)).toBe('undefined');
  });
});

describe('Round 6: detectCapabilities probes raw APIs separately from secured availability', () => {
  afterEach(() => { vi.unstubAllGlobals(); });
  function stubEnv(options: { secure: boolean; serialApi?: boolean; saveApi?: boolean; dirApi?: boolean }) {
    const serial = options.serialApi === false ? undefined : { requestPort: () => Promise.resolve({}) };
    vi.stubGlobal('window', {
      isSecureContext: options.secure,
      location: { protocol: options.secure ? 'https:' : 'http:' },
      ...(options.saveApi === false ? {} : { showSaveFilePicker: () => Promise.resolve({}) }),
      ...(options.dirApi === false ? {} : { showDirectoryPicker: () => Promise.resolve({}) })
    });
    vi.stubGlobal('navigator', {
      serial, userAgent: 'unit-agent', language: 'zh-CN', onLine: true,
      serviceWorker: {}, storage: { estimate: () => Promise.resolve({}) }
    });
    vi.stubGlobal('indexedDB', {});
  }
  it('secure context: raw API presence and effective availability are both true; raw flags survive missing APIs', () => {
    stubEnv({ secure: true });
    let c = detectCapabilities();
    expect(c.secureContext).toBe(true);
    expect([c.serialApi, c.serial, c.fileSaveApi, c.fileSystemAccess, c.directoryPickerApi, c.directoryPicker]).toEqual([true, true, true, true, true, true]);
    expect([c.indexedDB, c.serviceWorker, c.storageEstimate]).toEqual([true, true, true]);
    expect(c.protocol).toBe('https:');
    expect(capabilityPresentation(c).warnings).toEqual([]);
    stubEnv({ secure: true, serialApi: false, saveApi: false, dirApi: false });
    c = detectCapabilities();
    expect([c.serialApi, c.serial, c.fileSaveApi, c.fileSystemAccess, c.directoryPickerApi, c.directoryPicker]).toEqual([false, false, false, false, false, false]);
    expect(capabilityPresentation(c).warnings).toEqual(['serial', 'fs']);
  });
  it('insecure context: raw APIs may exist, but effective capabilities and the presentation are environment-blocked', () => {
    stubEnv({ secure: false });
    const c = detectCapabilities();
    expect(c.secureContext).toBe(false);
    expect([c.serialApi, c.fileSaveApi, c.directoryPickerApi]).toEqual([true, true, true]);
    expect([c.serial, c.fileSystemAccess, c.directoryPicker]).toEqual([false, false, false]);
    const p = capabilityPresentation(c);
    expect(p.warnings).toEqual(['secure']);
    expect(row(p, 'serial').hintKey).toBe('capabilities.serialBlockedEnv');
    expect(row(p, 'fs').hintKey).toBe('capabilities.fsBlockedEnv');
    expect(c.serialApi).toBe(true); // diagnostics can show the raw API while the environment blocks its use
  });
});

