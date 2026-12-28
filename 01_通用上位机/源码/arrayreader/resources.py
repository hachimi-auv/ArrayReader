"ZH: 在源版本和冻结版本中查找文档、主题、示例和主板数据。\n\nEN: Locate documentation, themes, examples and board data in source and frozen builds."
from __future__ import annotations
from .i18n import tr as _tr

import json
import sys
from pathlib import Path


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def resource_base() -> Path:
    "ZH: 冻结：<_MEIPASS>/资源。  来源：平台根（共享只读数据）。\n\nEN: Frozen: <_MEIPASS>/resources.  Source: the platform root (shared read-only data)."
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent)) / "resources"
    return Path(__file__).resolve().parents[3]


def themes_dir() -> Path:
    return (resource_base() / "themes") if is_frozen() else (resource_base() / "01_通用上位机" / "主题")


def boards_dir() -> Path:
    return (resource_base() / "boards") if is_frozen() else (resource_base() / "03_板卡")


def schemes_dir() -> Path:
    return (resource_base() / "schemes") if is_frozen() else (resource_base() / "04_读出方案")


def profiles_dir() -> Path:
    return (resource_base() / "profiles") if is_frozen() else (resource_base() / "05_配置组合")


def examples_dir() -> Path:
    return (resource_base() / "examples") if is_frozen() else (resource_base() / "02_通信与协议" / "examples")


def manual_dir() -> Path:
    return (resource_base() / "manual") if is_frozen() else (resource_base() / "10_用户手册")


def firmware_dir() -> Path:
    return (resource_base() / "firmware") if is_frozen() else (resource_base() / "11_固件分发")


def licenses_dir() -> Path:
    return (resource_base() / "licenses") if is_frozen() else (resource_base() / "01_通用上位机" / "源码" / "assets" / "licenses")


def software_dir() -> Path:
    """ZH: 软件更新专用资源目录：源码 resources/software，冻结 resources/software。 EN: Software-update-only resource directory: source resources/software, frozen resources/software."""
    if is_frozen():
        return resource_base() / "software"
    return Path(__file__).resolve().parents[1] / "resources" / "software"


def software_trust_path() -> Path:
    """ZH: 软件专用生产信任文件路径；与固件/组件信任完全分开。 EN: Software-only production trust path, kept separate from firmware/component trust."""
    return software_dir() / "trust" / "software_production_trust.json"


def software_sources_path() -> Path:
    """ZH: 按通道配置的官方软件更新源文件路径。 EN: Per-channel official software-update source configuration path."""
    return software_dir() / "sources.json"


def i18n_dir() -> Path:
    """ZH: 语言词表目录。 EN: Directory holding zh-CN/en-US message catalogs."""
    if is_frozen():
        return resource_base() / "i18n"
    return Path(__file__).resolve().parent / "i18n_data"


def read_json(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


THEME_LOAD_ERRORS: list = []


def load_themes() -> dict:
    "ZH: 加载 schema=1 的捆绑主题，跳过损坏 JSON 并记录；永不改源文件。\n\nEN: Load bundled schema=1 themes, skipping/recording corrupt JSON; never mutates source files."
    out = {}
    THEME_LOAD_ERRORS.clear()
    try:
        paths = sorted(themes_dir().glob("*.json"))
    except Exception:
        paths = []
    from .theme_contract import validate_theme
    for path in paths:
        try:
            t = read_json(path)
            errs = validate_theme(t, expected_id=path.stem)
            if errs:
                THEME_LOAD_ERRORS.append(path.name + ": " + "; ".join(errs))
                continue
            out[t["id"]] = t
        except Exception as exc:
            THEME_LOAD_ERRORS.append(path.name + ": " + type(exc).__name__)
    return out


def load_workbench_catalog() -> dict:
    "ZH: 离线工作台视图的只读板/方案/配置文件目录。\n\nEN: Read-only board/scheme/profile catalog for the offline workbench view."
    boards, schemes, profiles = {}, {}, {}
    for path in sorted(boards_dir().rglob("*.json")):
        if path.name == "board.json" or path.parent.name == "SIM":
            try:
                b = read_json(path)
            except Exception:
                continue
            if "board_id" in b and "revision" in b:
                boards[(b["board_id"], b["revision"])] = b
    for path in sorted(schemes_dir().glob("*.json")):
        try:
            s = read_json(path)
        except Exception:
            continue
        if "scheme_id" in s and "version" in s:
            schemes[(s["scheme_id"], s["version"])] = s
    for path in sorted(profiles_dir().glob("*.json")):
        try:
            p = read_json(path)
        except Exception:
            continue
        key = (p.get("board_id"), p.get("revision"))
        if key in boards and (p.get("scheme_id"), p.get("scheme_version")) in schemes:
            p = dict(p)
            p["board"] = boards[key]
            p["scheme"] = schemes[(p["scheme_id"], p["scheme_version"])]
            profiles[p["id"]] = p
    return profiles


def load_wiring_profile(name: str) -> dict | None:
    path = examples_dir() / "profiles" / (name + ".json")
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception:
        return None


def brand_dir() -> Path:
    """ZH: 品牌素材目录：源码 assets/brand，冻结 resources/brand。 EN: Brand artwork dir: source assets/brand, frozen resources/brand."""
    if is_frozen():
        return resource_base() / "brand"
    return Path(__file__).resolve().parents[1] / "assets" / "brand"


def brand_file(name: str) -> Path:
    """ZH: 单个品牌素材路径（调用者自行判断存在与解码失败）。 EN: Path to one brand asset (caller handles missing/decode failure)."""
    return brand_dir() / name


def builtin_manifest_path() -> Path:
    """ZH: 内置组件清单路径（源码 arrayreader/，冻结 resources/）。 EN: Built-in component manifest path (source arrayreader/, frozen resources/)."""
    if is_frozen():
        return resource_base() / "builtin_manifest.json"
    return Path(__file__).resolve().parent / "builtin_manifest.json"
