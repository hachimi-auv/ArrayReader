# Third-party notices and provenance

This file records dependencies, licenses and asset provenance for ArrayReader Web. It is not legal advice; confirm licenses and brand permissions before public redistribution.

## Bundled runtime dependencies (shipped in dist/)

| Package | Version (lockfile) | License | Use |
|---|---|---|---|
| vue | 3.5.x | MIT | UI runtime |
| @fontsource-variable/inter | 6.x | SIL Open Font License 1.1 (OFL-1.1); see LICENSE-Inter.txt (included in this directory) and the package's LICENSE | Local bundled Inter Variable font (no runtime CDN) |
| uplot | 1.6.x | MIT | Selected-point trend chart |
| fflate | 0.8.x | MIT | ZIP creation/extraction for recording archives (unit-tested core and UI build) |

The bundled font files are emitted from @fontsource-variable/inter into dist/assets/inter-*.woff2. Icons are hand-drawn SVG paths in src/components/icons.ts (project-authored), except the SMIL/ArrayReader brand images listed below.

## Development-only tooling (not shipped to the browser)

TypeScript (Apache-2.0), Vite (MIT), @vitejs/plugin-vue (MIT), Vue TSC (MIT), Vitest (MIT), @vue/test-utils (MIT), jsdom (MIT), fake-indexeddb (Apache-2.0), Playwright / @playwright/test (Apache-2.0), @types/node (MIT). Transitive dependencies retain their own licenses in node_modules; consult package metadata before redistribution. Playwright downloads no browser in this project; E2E uses the installed Google Chrome channel.

## Project source and desktop baseline

- Protocol, R16 tables, sensor-profile handling and CSV/recording compatibility were implemented from the ArrayReader platform's own desktop sources under 01_通用上位机/源码/arrayreader/ (read 2026-12-30; APP_VERSION 1.3.2). The acceptance records and desktop-reference fingerprints are kept in the internal acceptance evidence and are not included in this repository. This web project is a companion implementation, not a copy of the desktop application.
- Test fixtures under tests/fixtures/ are **synthetic**, generated in isolated temporary directories from the current desktop sources; internal acceptance evidence is not included in this repository. They contain no real device UIDs, real calibration data, user profiles, system paths or personal information. Generator scripts, commands and research notes are retained in the internal project workspace and are not included in this repository.
- Tutorial copy and structure come from the desktop tutorial/i18n resources (same project); the web tutorial is an adapted read-only workbench view, not a pixel copy of the Qt tutorial.

## Brand assets and themes (license caveat)

- SMIL / ArrayReader imagery copied from the desktop repository's assets/brand/ into web/public/assets/brand/ (smillogo.png, smillogo2-b.png, smillogo2-w.png, ArrayReader.ico, smillogo-wordmark-base.ico). PWA icons under public/assets/icons/ were generated for this project from smillogo.png on a light-lavender background.
- Color themes under src/assets/themes/*.json were copied from the platform's 01_通用上位机/主题 directory (14 themes) and drive the CSS variable themes.
- The desktop repository contains no separate license for these brand marks in the files inspected. They are used here as project-internal brand assets under the assumption that the site is deployed by the same project owner. **Before public redistribution or third-party hosting, confirm permission for the SMIL/ArrayReader marks or replace them with your own brand assets** (logo paths are limited to public/assets/brand/, public/assets/icons/ and the PWA manifest). Removing/replacing them does not affect functionality.
- The Inter font license text is included as LICENSE-Inter.txt in this directory (copied from the installed @fontsource-variable/inter package / SIL OFL 1.1).

## Data and privacy

The app has no analytics, telemetry, accounts, backend API or cloud storage. By default no experimental data leaves the browser. Browser-download CSV files and backup JSON are written to the browser's download location by the browser itself. Imported files are treated as untrusted text/data and parsed with size, depth and path checks; no user code is executed. See README.md and docs/USER_GUIDE.zh-CN.md for data handling.

## License of this web project

No new repository-wide license is declared by this task. The web sources are delivered for the ArrayReader project and inherit the project owner's terms; do not assume they may be redistributed separately from the brand/project context.
