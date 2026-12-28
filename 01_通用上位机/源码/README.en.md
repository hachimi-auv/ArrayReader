# ArrayReader 1.2.2 · Source and reproduction

Chinese: [README.md](README.md)

- Entry: main.py — run from source with python -B main.py. Options include --version, --self-check, --trace <out>, --interop <trace.jsonl> [--out report.json], --screenshots <dir>, --demo <file>, --open-record <dir>, and --lang zh-CN|en-US (this run only; invalid values are ignored).
- Core package: arrayreader/ (protocol, r16, semver, simulator, engine, recorder, calibration, firmware, firmware_service, updater, demo, trace, interop, selfcheck, shots, ui/).
- Tests: tests/r04_evidence.py (34 cases), make_trace_and_interop.py, test_firmware_service.py, and the bilingual01 host tests.
- Packaging: build.ps1 / ArrayReader.spec / requirements.lock.txt / version_info.txt / assets/. Build the onedir candidate with the pinned toolchain, then bundle it with build.ps1.
- Dependencies: Windows x64; CPython 3.13.15; PySide6 6.12.0, numpy 2.5.3, pyserial 3.5, cryptography 51.0.1, openpyxl 3.1.5, Pillow 12.3.0, pyinstaller 6.22.3, pyinstaller-hooks-contrib 2026.8.

## Self-check

    python -B main.py --self-check --report <optional-json-path>
    dist\ArrayReader\ArrayReader.exe --self-check
    dist\ArrayReader\ArrayReader.exe --version-out <text file>

The self-check uses built-in virtual boards only: it never enumerates or opens a serial port. Exit 0 means pass. It writes UTF-8 JSON to AppLocalDataLocation\ArrayLab\ArrayReader\selfcheck_report.json (or --report / ARRAYREADER_SELFCHECK_REPORT).

## Core constraints

- A real serial port opens only after the user explicitly picks it in Connect device…; no auto-probe of all COM ports, no changes to BOOT/NRST/RTS/DTR.
- Only a successful START ACK plus DATA enters Capturing. 500 ms PING; 2 s without a frame marks the stream interrupted; no automatic continuation.
- GET_TEMP at 1 Hz, 100 ms timeout, no retry; STOP/PING have priority. L1 shows only MCU die temperature plus Sensor temperature — not equipped.
- Bidirectional START_DIR and TLV 0x10–0x13 are enabled only for simulated model 0xFF01; real serial ports refuse them.
- Real firmware writes are closed for L1 (view/download only); the simulated updater writes only a local ledger and opens no serial port.
- The firmware production trust store remains empty; software-only production trust now embeds the maintainer public key. Test keys/test trust stay only in the evidence-area test_source.

## Software update entry (Software Update Entry 01/02/03, 1.2.2 packaging batch)

- Permanent entry: the far-left bottom bar always shows a clickable real software-update status (no source / network off / no software public key / not checked / up to date / update available / check failed); the Ctrl+Shift+P "Software Updates…" command and the permanent button at the bottom of the theme/settings-style dialog (Ctrl+,) both enter the same singleton `_open_software_updates` dialog.
- Stable by default, network off. Official sources are configured per channel in `resources/software/sources.json`; only an entry with `launched=true` is active. Stable now holds the formal GitHub Raw URL and is marked `launched=true`; Beta is not open (no request, no fallback to Stable). Restore official source, existing custom source storage and explicit consent state are supported. With consent the official source is requested; if the formal catalog/attachments are not published or readable, the check fails honestly and never reports up-to-date. Manually entered local/HTTPS sources must pass the software-only signature check. The application version is 1.2.2 and is used for the local packaging candidate; remote upload/publication follows the release record.
- Software updates use the separate public-key resource `resources/software/trust/software_production_trust.json` (same layout under `resources/software/...` in source and frozen builds; see `resources.py` and `ArrayReader.spec`). It now embeds one maintainer software production public key (key ID `arrayreader-software-prod-2026`, fingerprint `3f581758f7f82609d3f980142b88027c575a237ed2fce0eaf83e4ba941327cb4`). Firmware `11_固件分发/trust/production_trust.json` and component trust scopes are unchanged, and a software-purpose trust file cannot be loaded as firmware/component trust; formal online updates still depend on the signed catalog and attachments actually being published.
- Install form: `installer/install_form.json` is written into the installation directory only by Inno Setup; `software_update.detect_install_form()` uses that marker plus the legacy uninstall registry location to distinguish installer/portable/source, and `evaluate()` selects setup.exe or ZIP accordingly. See `tools/validate_build_input.py` and the static checks on `installer/ArrayReader.iss`.
- Offline maintainer tool: `12_软件更新分发` (encrypted Ed25519 key, public fingerprint, pending/sign, independent verify, renewal, trust merge, expiry warning and go-live preflight); it is not shipped in the client installer.
- Rework 02: `software_updates/source_mode` is persisted explicitly, distinguishing no `source` key, an explicitly empty custom source and an existing custom URL; consent-only/channel switches/first state never lose official mode, and restarts inject neither consent nor mode. A validly signed expired higher sequence records only seen state and never advances `last_success`, overwrites the last usable cache or offers a download; it persists as `expired_catalog`. Only a higher valid sequence recovers, while lower sequences and same-sequence different content are still rejected. Download results are bound to source/channel/consent/target version/asset; switches cancel and clear messages/open-folder state without deleting downloaded files, and stale async results cannot overwrite. Formal preflight now reads the candidate resources plus candidate actual public key verification, independently checking exact assets/URLs; `--mode development` remains runnable with empty config while `online_live_verified` always stays false.
- Rework 03: preflight adds layered `material_ready`, `target_applicability_ready` and `online_live_verified`; installer/portable each reuse the client `evaluate` and asset compatibility logic to check whether the declared target old client receives the specified version (default Windows x64/protocol 1.0/Windows 10.0.22631, overridable by `--target-version`/`--target-protocol`/`--target-os-version`), first-release same-version still checks asset applicability, and raised thresholds report baseline old-client impact. Notes/detail/warnings/status are written only when display text really changes, preserving reading selection, focus and scroll position; maintainer menu 4 first question accepts y/yes/是, later n/no/否, Enter means no and unrecognized input re-asks.
- Tests: `tests/test_software_update_entry01_{core,ui,tool}.py`, `tests/test_software_update_entry02_{core,ui,tool}.py` and `tests/test_software_update_entry03_{preflight,tool,ui}.py`; isolated evidence is under `08_验证/待复验/软件更新入口01/host`, `08_验证/待复验/软件更新入口02/host` and `08_验证/待复验/软件更新入口03/host`.

## Bilingual UI (双语01)

- Languages: 简体中文 / English. Switch on the welcome-page buttons or in Ctrl+Shift+P (search Language or 语言) → “设置 · 语言 / Language”.
- Catalogs: arrayreader/i18n_data/{zh-CN,en-US}.json use stable msg.<hash> message IDs and named placeholders; service: arrayreader/i18n.py.
- Preference: settings.ini ui/language. `python -B main.py --lang zh-CN|en-US` affects only this process.
- Help: 10_用户手册/en-US/<id>.md. Each 帮助索引.json entry has i18n.zh-CN / i18n.en-US while the old fields remain readable.
- Installer source: installer/ArrayReader.iss (Inno Setup 6), built separately with installer/build_installer.ps1.
- Tests: tests/test_bilingual01_host.py, test_bilingual01_state.py, test_bilingual01_soak.py, test_bilingual01_geometry.py.

## Bilingual02 build parameters

    .\build.ps1 -Version <version> -InputDir <built onedir candidate> -OutputDir <output dir>

All three parameters are mandatory: there is no default version or legacy output path. validate_build_input.py first checks the EXE, bilingual catalogs, six themes and bilingual help; missing pieces or the old 1.0.0 candidate are rejected before any output is written. build.ps1 no longer calls PyInstaller; InputDir comes from a separately pinned toolchain build.
