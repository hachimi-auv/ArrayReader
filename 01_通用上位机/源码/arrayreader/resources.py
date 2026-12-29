"ZH: 在源版本和冻结版本中查找文档、主题、示例和主板数据。\n\nEN: Locate documentation, themes, examples and board data in source and frozen builds."
from __future__ import annotations
from .i18n import tr as _tr
from .theme_contract import (BUILTIN_THEME_COUNT, BUILTIN_THEME_IDS,
                             missing_builtin_ids, validate_theme)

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
THEME_MISSING: list = []


def load_themes() -> dict:
    """ZH: 加载 schema=1 的捆绑主题，跳过/记录损坏 JSON，并按内置清单分组顺序排序；永不改源文件。缺失的内置 ID 记入 THEME_MISSING，额外有效主题排在末尾。

    EN: Load bundled schema=1 themes, skip/record corrupt JSON and order by the built-in grouped list; never mutates source files. Missing built-in IDs are recorded in THEME_MISSING and extra valid themes sort last."""
    raw = {}
    THEME_LOAD_ERRORS.clear()
    THEME_MISSING.clear()
    try:
        paths = sorted(themes_dir().glob("*.json"))
    except Exception:
        paths = []
    for path in paths:
        try:
            t = read_json(path)
            errs = validate_theme(t, expected_id=path.stem)
            if errs:
                THEME_LOAD_ERRORS.append(path.name + ": " + "; ".join(errs))
                continue
            raw[t["id"]] = t
        except Exception as exc:
            THEME_LOAD_ERRORS.append(path.name + ": " + type(exc).__name__)
    # ZH: 预期清单来自 theme_contract，不依赖目录里实际出现的文件；额外主题保持可用但排在末尾。
    # EN: The expected list comes from theme_contract, not the directory; extra themes stay usable and sort last.
    ordered = [tid for tid in BUILTIN_THEME_IDS if tid in raw]
    ordered += sorted(k for k in raw if k not in set(BUILTIN_THEME_IDS))
    THEME_MISSING.extend(missing_builtin_ids(raw.keys()))
    return {tid: raw[tid] for tid in ordered}


def expected_theme_ids() -> tuple:
    """ZH: 预期内置主题 ID（14 套，顺序固定，不含“跟随系统”）。 EN: Expected built-in theme IDs (14, fixed order, excluding follow-system)."""
    return BUILTIN_THEME_IDS


def missing_builtin_themes(themes=None) -> list:
    """ZH: 当前已加载集合缺少的内置主题 ID 列表；不传 themes 时重新扫描主题目录。 EN: Built-in IDs missing from the loaded set; rescans the themes directory when themes is None."""
    loaded = load_themes() if themes is None else themes
    return list(missing_builtin_ids((loaded or {}).keys()))


def theme_load_summary(themes=None) -> dict:
    """ZH: 资源完整性摘要，供主窗口提示与自检使用：期望数、实际数、缺失项、损坏记录、是否完整。 EN: Resource completeness summary for the main window and self-check: expected/loaded counts, missing IDs, corrupt records and completeness."""
    if themes is None:
        themes = load_themes()
    missing = list(missing_builtin_ids((themes or {}).keys()))
    errors = list(THEME_LOAD_ERRORS)
    return {"expected": BUILTIN_THEME_COUNT, "loaded": len(themes or {}), "missing": missing,
            "errors": errors, "complete": not missing and not errors}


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
