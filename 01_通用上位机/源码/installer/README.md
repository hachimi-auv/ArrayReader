# ArrayReader installer source (ZH / EN)

这是 Inno Setup 6 安装向导的**源码**与静态检查；本轮按用户指示不生成安装包。
This is Inno Setup 6 installer-wizard **source** and a static checklist; no installer is built in this round.

- `ArrayReader.iss`: language dialog (`ShowLanguageDialog=yes`) before Welcome pages; per-user (`PrivilegesRequired=lowest`) in `{localappdata}\Programs\ArrayReader`.
- Language files: uses Inno bundled `ChineseSimplified.isl` / `Default.isl`; custom messages for launch/change-language task are in the `.iss`.
- Handoff: fresh install writes `%LOCALAPPDATA%\ArrayLab\ArrayReader\install_language.txt` (`zh-CN` / `en-US`). It is written after the install step, so choosing "do not launch now" still applies from a later shortcut.
- Upgrade/repair: no language file is written unless the user checks "Also change the application interface language…". That writes `language_override.txt`; `MainWindow.__init__` consumes it, saves explicit `ui/language`, and deletes the file. Otherwise saved preferences and other settings remain.
- Task selection is not inherited from a previous installation: the desktop-shortcut task is unchecked by default on every install/upgrade.
- Install form marker: `install_form.json` is shipped by the installer into `{app}` only; the portable candidate/ZIP must not contain it. `software_update.detect_install_form()` uses this marker (and, for older 1.2.0/1.2.1 Inno installs without the marker, the per-user uninstall registry location) to select installer vs portable assets.
- The shortcut has no `--lang` parameter; `--lang zh-CN|en-US` only affects the current process and is never persisted.
- Not run: ISCC compile, signed installer, install/upgrade/uninstall on real Windows. Those remain untested until a later packaging instruction.


## 双语02 参数化与升级状态

- `.\build_installer.ps1 -Version <v> -InputDir <validated onedir> -OutputDir <dir>`；ISCC 必须提供 `/DARRAYREADER_VERSION /DARRAYREADER_INPUT_DIR /DARRAYREADER_OUTPUT_DIR` 三个 /D 参数之一缺失即 `#error`。
- Upgrade state is frozen at `CurStepChanged(ssInstall)` before copying files (never rechecked in `ssPostInstall`). Fresh install writes `install_language.txt`; upgrade/repair default writes nothing; only the unchecked-by-default `changelanguage` task writes `language_override.txt`.
- `validate_build_input.py` rejects old 1.0.0 candidates (no i18n / no en-US help). No installer is built in this round.
