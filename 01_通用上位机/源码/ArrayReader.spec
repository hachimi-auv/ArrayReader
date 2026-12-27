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
datas += add_dir(ROOT / "01_通用上位机" / "主题", "themes", ("*.json",))
datas += add_dir(ROOT / "03_板卡" / "L1", "boards", ("V1-mini/board.json",))
datas += add_dir(ROOT / "03_板卡" / "SIM", "boards", ("SIM/*.json",))
datas += add_dir(ROOT / "04_读出方案", "schemes", ("*.json",))
datas += add_dir(ROOT / "05_配置组合", "profiles", ("*.json",))
datas += add_dir(ROOT / "02_通信与协议" / "examples", "examples",
                 ("*.bin", "*.json", "profiles/*.json"))
datas += add_dir(ROOT / "10_用户手册", "manual", ("*.md", "帮助索引.json"))
datas += add_dir(ROOT / "10_用户手册" / "en-US", "manual/en-US", ("*.md",))
datas += add_dir(SRC / "arrayreader" / "i18n_data", "i18n", ("*.json",))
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
    icon=str(SRC / "assets" / "ArrayReader.ico"),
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
