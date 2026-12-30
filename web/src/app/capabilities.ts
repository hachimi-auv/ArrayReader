// Capability detection by API probing, never by User-Agent guessing.
// 通过对象/API 探测浏览器能力，不按 User-Agent 猜测。

export interface CapabilityReport {
  secureContext: boolean;
  /** Effective availability: the API exists AND the page is a secure context. */
  serial: boolean;
  /** Raw API probe result, independent of the secure-context requirement. */
  serialApi: boolean;
  /** Effective availability: showSaveFilePicker exists AND secure context. */
  fileSystemAccess: boolean;
  /** Raw API probe result (window.showSaveFilePicker). */
  fileSaveApi: boolean;
  /** Effective availability: showDirectoryPicker exists AND secure context. */
  directoryPicker: boolean;
  /** Raw API probe result (window.showDirectoryPicker). */
  directoryPickerApi: boolean;
  indexedDB: boolean;
  serviceWorker: boolean;
  storageEstimate: boolean;
  protocol: string;
  userAgent: string;
  language: string;
  online: boolean;
}

export function detectCapabilities(): CapabilityReport {
  const hasWindow = typeof window !== 'undefined';
  const nav = typeof navigator !== 'undefined' ? navigator : undefined;
  const secure = hasWindow ? window.isSecureContext === true : false;
  const serialObj = (nav as Navigator & { serial?: { requestPort?: unknown } } | undefined)?.serial;
  const serialApi = Boolean(serialObj && typeof serialObj.requestPort === 'function');
  const fileSaveApi = hasWindow && typeof (window as Window & { showSaveFilePicker?: unknown }).showSaveFilePicker === 'function';
  const directoryPickerApi = hasWindow && typeof (window as Window & { showDirectoryPicker?: unknown }).showDirectoryPicker === 'function';
  return {
    secureContext: secure,
    serial: serialApi && secure,
    serialApi,
    fileSystemAccess: fileSaveApi && secure,
    fileSaveApi,
    directoryPicker: directoryPickerApi && secure,
    directoryPickerApi,
    indexedDB: hasWindow && typeof indexedDB !== 'undefined',
    serviceWorker: Boolean(nav && 'serviceWorker' in nav),
    storageEstimate: Boolean(nav && nav.storage && typeof nav.storage.estimate === 'function'),
    protocol: hasWindow ? window.location.protocol : 'unknown:',
    userAgent: nav?.userAgent ?? 'unknown',
    language: nav?.language ?? 'unknown',
    online: nav ? nav.onLine : true
  };
}

export function serialUnsupportedReason(caps = detectCapabilities()): string {
  if (!caps.secureContext) return 'serial.insecure';
  return 'serial.unsupported';
}

export function fileSystemAccessSupported(): boolean {
  const caps = detectCapabilities();
  return caps.fileSystemAccess && caps.secureContext;
}

export type CapabilityRowKey = 'secure' | 'serial' | 'fs' | 'dir' | 'idb' | 'sw' | 'storage';
export type CapabilityWarningKey = 'secure' | 'serial' | 'fs';

export interface CapabilityRowView {
  key: CapabilityRowKey;
  ok: boolean;
  labelKey: string;
  hintKey: string;
}

export interface CapabilityPresentation {
  rows: CapabilityRowView[];
  /** Warning paragraphs shown below the cards. Insecure context yields ONLY the environment warning. */
  warnings: CapabilityWarningKey[];
  /** Neutral authorization/permission note (shown only in a secure context with a requestable capability). */
  showAuthNote: boolean;
}

/**
 * Round 6: derive every card's badge/hint and the bottom warnings from the capability report.
 * Rules:
 *  - Positive/neutral copy when an API is usable in a secure context; permission/connection never implied.
 *  - Secure + missing serial warns only about serial (simulation/profiles/records/CSV still work).
 *  - Secure + missing save API warns only about local file saving (browser-download CSV still works).
 *  - File saving and directory picking are evaluated independently from their own APIs.
 *  - Insecure context explains the environment limitation first; effective API unavailability caused by the
 *    insecure context is never attributed to browser support and only one environment warning is shown.
 */
export function capabilityPresentation(caps: CapabilityReport): CapabilityPresentation {
  const rows: CapabilityRowView[] = [
    {
      key: 'secure', ok: caps.secureContext, labelKey: 'capabilities.secure',
      hintKey: caps.secureContext ? 'capabilities.secureYes' : 'capabilities.secureCardNo'
    },
    {
      key: 'serial', ok: caps.serial, labelKey: 'capabilities.serial',
      hintKey: caps.serial ? 'capabilities.serialNote' : (caps.secureContext ? 'capabilities.serialNoCard' : 'capabilities.serialBlockedEnv')
    },
    {
      key: 'fs', ok: caps.fileSystemAccess, labelKey: 'capabilities.fs',
      hintKey: caps.fileSystemAccess ? 'capabilities.fsYes' : (caps.secureContext ? 'capabilities.fsNoCard' : 'capabilities.fsBlockedEnv')
    },
    {
      key: 'dir', ok: caps.directoryPicker, labelKey: 'capabilities.dir',
      hintKey: caps.directoryPicker ? 'capabilities.dirYes' : (caps.secureContext ? 'capabilities.dirNo' : 'capabilities.dirBlockedEnv')
    },
    {
      key: 'idb', ok: caps.indexedDB, labelKey: 'capabilities.idb',
      hintKey: caps.indexedDB ? 'capabilities.idbYes' : 'capabilities.idbNo'
    },
    {
      key: 'sw', ok: caps.serviceWorker, labelKey: 'capabilities.sw',
      hintKey: caps.serviceWorker ? 'capabilities.offlineNote' : 'capabilities.swNo'
    },
    {
      key: 'storage', ok: caps.storageEstimate, labelKey: 'capabilities.storage',
      hintKey: caps.storageEstimate ? 'capabilities.storageYes' : 'capabilities.storageNo'
    }
  ];
  const warnings: CapabilityWarningKey[] = [];
  if (!caps.secureContext) {
    // Environment limitation first: do not add browser-support warnings for APIs the environment blocks.
    warnings.push('secure');
  } else {
    if (!caps.serial) warnings.push('serial');
    if (!caps.fileSystemAccess) warnings.push('fs');
  }
  return {
    rows,
    warnings,
    showAuthNote: caps.secureContext && (caps.serial || caps.fileSystemAccess || caps.directoryPicker)
  };
}

export function capabilityWarningMessageKey(key: CapabilityWarningKey): string {
  switch (key) {
    case 'secure': return 'capabilities.secureNo';
    case 'serial': return 'capabilities.serialNo';
    default: return 'capabilities.fsNo';
  }
}

export function apiProbeLabel(present: boolean): 'function' | 'undefined' {
  return present ? 'function' : 'undefined';
}

