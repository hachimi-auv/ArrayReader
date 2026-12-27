# ArrayReader 1.2.0 · Source and reproduction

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
- The production trust store is empty; test keys/test trust stay only in the evidence-area test_source.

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
