# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
from PyInstaller.utils.hooks import collect_submodules

SRC = Path(SPECPATH).resolve()
ROOT = SRC.parents[1]


def add_dir(src, dest, patterns=("**/*",)):
    src = Path(src)
    out = []
    for pat in patterns:
        for p in src.glob(pat):
            if p.is_file():
                rel = p.relative_to(src).as_posix()
                out.append((str(p), str(Path("resources") / dest / Path(rel).parent.as_posix())))
    return out


datas = []
# ZH: 主题清单来自 theme_contract（14 套内置主题，独立于目录枚举），缺一套立即让构建失败，避免把参考/临时 JSON 打进包。 
# EN: Theme list comes from theme_contract (14 built-ins independent of directory enumeration); a missing theme fails the build at once and stray/reference JSON never ships.
import importlib.util as _ilu
_theme_spec = _ilu.spec_from_file_location("ar_theme_contract", str(SRC / "arrayreader" / "theme_contract.py"))
_theme_contract = _ilu.module_from_spec(_theme_spec)
_theme_spec.loader.exec_module(_theme_contract)
_theme_root = ROOT / "01_通用上位机" / "主题"
_theme_missing = [tid for tid in _theme_contract.BUILTIN_THEME_IDS if not (_theme_root / (tid + ".json")).is_file()]
if _theme_missing:
    raise SystemExit("built-in themes missing: " + ", ".join(_theme_missing))
for _tid in _theme_contract.BUILTIN_THEME_IDS:
    datas.append((str(_theme_root / (_tid + ".json")), "resources/themes"))
# ZH: 板卡/方案/配置/示例/双语帮助全部由内置清单生成，新增正式板只要登记清单即进入下一次整包。
# EN: Boards/schemes/profiles/examples/bilingual help are generated from the built-in manifest; a newly listed official board enters the next package automatically.
_pack_spec = _ilu.spec_from_file_location("ar_builtin_packaging", str(SRC / "arrayreader" / "builtin_packaging.py"))
_pack = _ilu.module_from_spec(_pack_spec)
_pack_spec.loader.exec_module(_pack)
datas += _pack.manifest_datas(SRC, ROOT)
datas += add_dir(SRC / "arrayreader" / "i18n_data", "i18n", ("*.json",))
# ZH: SMIL 品牌图像/派生图标进入冻结 resources/brand；旧 ArrayReader.ico 保留回退。
# EN: SMIL brand images/derived icon go to frozen resources/brand; old ArrayReader.ico kept for fallback.
datas += add_dir(SRC / "assets" / "brand", "brand", ("*.png", "*.ico"))
# ZH/EN: candidate self-description for version-aware validation (not inferred from file name).
datas.append((str(SRC / "arrayreader" / "build_info.json"), "resources"))
# ZH: Qt 标准对话框的可选 zh-CN / en-US 翻译资源（只加这两个，避免全量体积）。
# EN: Optional zh-CN/en-US Qt translation resources (only these two, to keep size bounded).
try:
    import PySide6
    _qttr = Path(PySide6.__file__).parent / "translations"
    for _name in ("qtbase_zh_CN.qm", "qtbase_en.qm", "qt_zh_CN.qm"):
        if (_qttr / _name).is_file():
            datas.append((str(_qttr / _name), "resources/qt_translations"))
except Exception:
    pass
# ZH: 软件更新使用独立生产信任与官方源配置，不读取固件/组件公钥；源码与冻结路径布局一致。
# EN: Software updates use separate production trust and official-source config, never firmware/component keys; source and frozen layouts match.
datas += add_dir(SRC / "resources" / "software", "software", ("**/*",))
datas.append((str(ROOT / "11_固件分发" / "trust" / "production_trust.json"),
              "resources/firmware/trust"))
datas += add_dir(SRC / "assets" / "licenses", "licenses", ("*.txt",))

hiddenimports = collect_submodules("cryptography") + [
    "serial.tools.list_ports", "sqlite3", "encodings.utf_8_sig",
]

excludes = [
    "tkinter", "matplotlib", "scipy", "pandas", "IPython",
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick",
    "PySide6.QtWebChannel", "PySide6.QtWebSockets", "PySide6.QtQuick", "PySide6.QtQml",
    "PySide6.QtQmlModels", "PySide6.QtQuickWidgets", "PySide6.QtQuick3D",
    "PySide6.QtDesigner", "PySide6.Qt3DCore", "PySide6.Qt3DRender",
    "PySide6.QtMultimedia", "PySide6.QtMultimediaWidgets", "PySide6.QtPdf",
    "PySide6.QtPdfWidgets", "PySide6.QtCharts", "PySide6.QtDataVisualization",
    "PySide6.QtBluetooth", "PySide6.QtNfc", "PySide6.QtPositioning",
    "PySide6.QtSensors", "PySide6.QtSerialPort", "PySide6.QtSerialBus",
    "PySide6.QtRemoteObjects", "PySide6.QtScxml", "PySide6.QtStateMachine",
    "PySide6.QtTest", "PySide6.QtOpenGL", "PySide6.QtOpenGLWidgets",
    "PySide6.QtSql", "PySide6.QtXml", "PySide6.QtHelp", "PySide6.QtUiTools",
    "pyqtgraph",
]

a = Analysis(
    [str(SRC / "main.py")],
    pathex=[str(SRC)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="ArrayReader",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=str(SRC / "assets" / "brand" / "ArrayReader.ico"),
    version=str(SRC / "version_info.txt"),
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="ArrayReader",
)
