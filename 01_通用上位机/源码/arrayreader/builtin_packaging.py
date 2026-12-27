"""ZH: 按内置清单生成 PyInstaller 资源数据列表（纯函数，可直接测试）；缺任一登记文件即报错。
EN: Build PyInstaller resource-data entries from the built-in manifest (pure and testable); any missing registered file is an error.
"""
from __future__ import annotations
import json
from pathlib import Path


def manifest_datas(src, root):
    """ZH: 返回（源文件绝对路径, 冻结相对目录）列表，覆盖板卡、方案、配置、示例、接线档案和双语帮助页。
    EN: Return (absolute source file, frozen relative destination) entries covering boards, schemes, profiles, examples, wiring files and bilingual help pages."""
    src = Path(src); root = Path(root)
    man_path = src / "arrayreader" / "builtin_manifest.json"
    if not man_path.is_file():
        raise FileNotFoundError("builtin manifest missing: " + str(man_path))
    doc = json.loads(man_path.read_text(encoding="utf-8-sig"))
    if not isinstance(doc, dict) or doc.get("schema") != 1:
        raise ValueError("builtin manifest schema must be 1")
    out = [(str(man_path), "resources")]

    def add(p, dest):
        p = Path(p)
        if not p.is_file() or p.stat().st_size <= 0:
            raise FileNotFoundError("built-in manifest entry missing or empty: " + str(p))
        out.append((str(p), dest))

    for ent in doc.get("boards", []):
        if not isinstance(ent, dict) or ent.get("support") not in ("official", "simulation"):
            raise ValueError("builtin board support category invalid: " + repr(ent))
        p = Path(str(ent.get("path", "")))
        if p.is_absolute() or ".." in p.parts or not str(p):
            raise ValueError("builtin board path unsafe: " + repr(ent))
        rel = p.parent.as_posix()
        add(root / "03_板卡" / p, "resources/boards" if rel == "." else "resources/boards/" + rel)
    for name in doc.get("schemes", []):
        add(root / "04_读出方案" / name, "resources/schemes")
    for name in doc.get("profiles", []):
        add(root / "05_配置组合" / name, "resources/profiles")
    for name in doc.get("demos", []):
        add(root / "02_通信与协议" / "examples" / name, "resources/examples")
    # ZH: 接线档案与协议样例 JSON 是现有读取器的运行依赖，随包提供。
    # EN: Wiring profiles and protocol JSON examples are runtime dependencies of existing readers and ship with the app.
    for p in sorted((root / "02_通信与协议" / "examples").glob("*.json")):
        add(p, "resources/examples")
    prof_dir = root / "02_通信与协议" / "examples" / "profiles"
    if prof_dir.is_dir():
        for p in sorted(prof_dir.glob("*.json")):
            add(p, "resources/examples/profiles")
    man_root = root / "10_用户手册"
    idx_path = man_root / "帮助索引.json"
    idx = json.loads(idx_path.read_text(encoding="utf-8-sig"))
    entries = {e.get("id"): e for e in idx.get("entries", []) if isinstance(e, dict)}
    hids = doc.get("help_ids", [])
    if not hids:
        raise ValueError("builtin manifest has no help_ids")
    for hid in hids:
        e = entries.get(hid)
        if not e:
            raise FileNotFoundError("builtin manifest help id missing in index: " + str(hid))
        for lang in ("zh-CN", "en-US"):
            f = ((e.get("i18n") or {}).get(lang) or {}).get("file")
            if not f:
                raise FileNotFoundError("help entry lacks language file: %s %s" % (hid, lang))
            parent = Path(f).parent.as_posix()
            add(man_root / f, "resources/manual" if parent == "." else "resources/manual/" + parent)
    add(idx_path, "resources/manual")
    added = {Path(p).resolve() for p, _ in out}
    for p in sorted(man_root.rglob("*.md")):
        if p.resolve() not in added:
            rel = p.relative_to(man_root)
            add(p, "resources/manual" if rel.parent.as_posix() == "." else "resources/manual/" + rel.parent.as_posix())
    # ZH: 目标目录不重复（同一源文件被重复登记会暴露清单错误）。 EN: Destinations must be unique; a duplicate registration is a manifest error.
    seen = set()
    for p, dest in out:
        key = (dest, Path(p).name)
        if key in seen:
            raise ValueError("duplicate built-in resource destination: %s/%s" % key)
        seen.add(key)
    return out
