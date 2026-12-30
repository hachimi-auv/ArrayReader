// Progressive enhancement: offline app shell, install prompt and user-gated updates.
// 渐进增强：离线应用外壳、安装提示与需用户确认的版本更新；不缓存实验记录或 CSV 文件。
import { reactive } from 'vue';
import { t } from '../i18n';
import { log, saveSettings, settings, toast } from './ui';
import { isBusyForReload } from './workbench';

interface BeforeInstallPromptEvent extends Event {
  prompt: () => Promise<void>;
  userChoice: Promise<{ outcome: 'accepted' | 'dismissed'; platform?: string }>;
}

export const pwaState = reactive({
  supported: typeof navigator !== 'undefined' && 'serviceWorker' in navigator,
  online: typeof navigator !== 'undefined' ? navigator.onLine : true,
  offlineReady: false,
  updateReady: false,
  updateDismissed: false,
  updateApplying: false,
  updateBlocked: false,
  installAvailable: false,
  installSupported: false,
  installed: false
});

let registration: ServiceWorkerRegistration | null = null;
let deferredPrompt: BeforeInstallPromptEvent | null = null;
let offlineToastShown = false;
let onlineListenersBound = false;

function swBase(): string {
  return import.meta.env.BASE_URL || '/';
}

function markUpdateReady(reg: ServiceWorkerRegistration): void {
  if (pwaState.updateApplying) return;
  registration = reg;
  pwaState.updateReady = true;
  pwaState.updateDismissed = false;
  pwaState.updateBlocked = isBusyForReload();
  const busy = pwaState.updateBlocked;
  log(busy ? 'warn' : 'info', t(busy ? 'pwa.updateBlocked' : 'pwa.updateReady'));
  if (!busy) toast('info', t('pwa.updateReady'), 5200);
}

/** Must be called once from the app shell after mount. */
export function initPwa(): void {
  if (typeof window === 'undefined' || onlineListenersBound) return;
  onlineListenersBound = true;
  window.addEventListener('online', () => {
    pwaState.online = true;
    toast('ok', t('pwa.online'), 2800);
  });
  window.addEventListener('offline', () => {
    pwaState.online = false;
    toast('warn', t('pwa.offline'), 4200);
  });
  window.addEventListener('beforeinstallprompt', (event) => {
    event.preventDefault();
    deferredPrompt = event as BeforeInstallPromptEvent;
    pwaState.installSupported = true;
    pwaState.installAvailable = true;
  });
  window.addEventListener('appinstalled', () => {
    pwaState.installAvailable = false;
    pwaState.installed = true;
    deferredPrompt = null;
    log('info', t('pwa.installed'));
    toast('ok', t('pwa.installed'), 3200);
  });
  if (!('serviceWorker' in navigator)) return;
  if (!import.meta.env.PROD) return;
  navigator.serviceWorker.addEventListener('controllerchange', () => {
    if (pwaState.updateApplying) window.location.reload();
  });
  void navigator.serviceWorker
    .register(swBase() + 'sw.js', { scope: swBase() })
    .then((reg) => {
      registration = reg;
      if (reg.waiting && navigator.serviceWorker.controller) markUpdateReady(reg);
      reg.addEventListener('updatefound', () => {
        const installing = reg.installing;
        if (!installing) return;
        installing.addEventListener('statechange', () => {
          if (installing.state === 'installed' && navigator.serviceWorker.controller) markUpdateReady(reg);
        });
      });
      void navigator.serviceWorker.ready.then(() => {
        // 'ready' resolves once this version's app shell is fully cached.
        if (!offlineToastShown) {
          offlineToastShown = true;
          pwaState.offlineReady = true;
          toast('info', t('pwa.offlineReady'), 3600);
        }
      });
    })
    .catch((error) => {
      log('warn', 'Service worker registration failed: ' + (error instanceof Error ? error.message : String(error)));
    });
}

/** Check for a new service worker now (also used by the update banner refresh path). */
export async function checkForUpdate(): Promise<void> {
  try {
    const reg = registration ?? (await navigator.serviceWorker.getRegistration());
    if (!reg) return;
    registration = reg;
    await reg.update();
    if (reg.waiting && navigator.serviceWorker.controller) markUpdateReady(reg);
  } catch (error) {
    log('warn', 'Update check failed: ' + (error instanceof Error ? error.message : String(error)));
  }
}

/** Activate the waiting version only when idle and explicitly chosen by the user. */
export function applyUpdate(): void {
  if (pwaState.updateApplying) return;
  if (isBusyForReload()) {
    pwaState.updateBlocked = true;
    toast('warn', t('pwa.updateBlocked'), 4600);
    return;
  }
  const waiting = registration?.waiting;
  pwaState.updateApplying = true;
  pwaState.updateBlocked = false;
  log('info', t('pwa.updateApplying'));
  toast('info', t('pwa.updateApplying'), 4000);
  if (waiting) {
    waiting.postMessage({ type: 'SKIP_WAITING' });
    // Fallback: if the controller does not change promptly, reload once anyway (we already verified idle).
    window.setTimeout(() => {
      if (pwaState.updateApplying) window.location.reload();
    }, 4000);
  } else {
    window.location.reload();
  }
}

export function dismissUpdate(): void {
  pwaState.updateDismissed = true;
}

export async function promptInstall(): Promise<void> {
  if (!deferredPrompt) return;
  const prompt = deferredPrompt;
  try {
    await prompt.prompt();
    const choice = await prompt.userChoice;
    deferredPrompt = null;
    pwaState.installAvailable = false;
    if (choice.outcome !== 'accepted') {
      log('info', t('pwa.installed'));
      toast('info', t('pwa.installed'), 2800);
    }
  } catch (error) {
    log('warn', 'Install prompt failed: ' + (error instanceof Error ? error.message : String(error)));
    pwaState.installAvailable = false;
  }
}

export function dismissInstall(): void {
  settings.installDismissed = true;
  saveSettings();
  pwaState.installAvailable = false;
}
