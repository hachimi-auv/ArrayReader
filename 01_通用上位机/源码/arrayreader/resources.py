"""Locate documentation, themes, examples and board data in source and frozen builds."""
from __future__ import annotations

import json
import sys
from pathlib import Path


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def resource_base() -> Path:
    """Frozen: <_MEIPASS>/resources.  Source: the platform root (shared read-only data)."""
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


def read_json(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def load_themes() -> dict:
    """Load the six bundled schemas=1 themes; never mutates source files."""
    out = {}
    for path in sorted(themes_dir().glob("*.json")):
        t = read_json(path)
        if t.get("schema") != 1 or t.get("id") != path.stem or t.get("id") == "system":
            continue
        out[t["id"]] = t
    return out


def load_workbench_catalog() -> dict:
    """Read-only board/scheme/profile catalog for the offline workbench view."""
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
