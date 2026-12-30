/// <reference types="vite/client" />

interface Window {
  /** Test-only hook installed by Playwright to exercise Web Serial and failure paths. Never present in normal use. */
  __ARRAYREADER_TEST__?: {
    serialMode?: 'ok' | 'usb2' | 'cancel' | 'deny' | 'busy' | 'driver' | 'spoof' | 'unknown';
    skipTutorial?: boolean;
    forceOpenSettings?: boolean;
    /** Expose read-only reactive state for automated tests. */
    debug?: boolean;
  };
}
