"""ZH: 将界面中文字面量改写为带稳定消息 ID 的 _tr() 调用。
EN: Codemod replacing Chinese UI literals with _tr() calls carrying stable IDs.

- Skips docstrings and compare/containment literals (input synonyms, tests).
- Handles constants and f-strings (including nested literals by iterative passes).
- Run from source root: python -B tools/i18n_codemod.py
"""
from __future__ import annotations
import ast, json, re, sys
from pathlib import Path
from i18n_extract import fstring_parts, msg_id, SRC, has_cjk

RAW = SRC / "tools" / "strings_raw.json"

def docstring_ids(tree):
    ids = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and n.body:
            b = n.body[0]
            if isinstance(b, ast.Expr) and isinstance(b.value, ast.Constant) and isinstance(b.value.value, str):
                ids.add(id(b.value))
    return ids

def in_compare(node, parents):
    p = parents.get(node)
    while p is not None and not isinstance(p, (ast.Module,)) :
        if isinstance(p, ast.Compare):
            return True
        p = parents.get(p)
    return False

def insert_import(src, path):
    if "from .i18n import tr as _tr" in src or "from ..i18n import tr as _tr" in src:
        return src
    rel = ".." if "ui" in path.parts else "."
    line = "from " + rel + "i18n import tr as _tr\n"
    lines = src.splitlines(keepends=True)
    # after future import if present, otherwise after module docstring, otherwise first line | ZH: 在未来导入之后（如果存在），否则在模块文档字符串之后，否则在第一行
    pos = 0
    m = re.search(r"^from __future__ import [^\n]+\n", src, re.M)
    if m:
        pos = m.end()
    else:
        try:
            tr = ast.parse(src)
            if tr.body and isinstance(tr.body[0], ast.Expr) and isinstance(tr.body[0].value, ast.Constant) and isinstance(tr.body[0].value.value, str):
                pos = sum(len(x) for x in lines[:tr.body[0].end_lineno])
            else:
                pos = 0
        except Exception:
            pos = 0
    return src[:pos] + line + src[pos:]

def transform_file(path, ids, stats):
    src = path.read_text(encoding="utf-8")
    tree = ast.parse(src)
    parents = {c: p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}
    docs = docstring_ids(tree)
    edits = []
    skip_ids = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.JoinedStr):
            try:
                t, args = fstring_parts(n)
            except ValueError:
                continue
            if has_cjk(t) and id(n) not in docs and not in_compare(n, parents):
                mid = ids.get(t)
                if mid is None:
                    stats["unknown"].append((str(path), n.lineno, t[:120]))
                    continue
                text = ast.get_source_segment(src, n)
                # Use original expression source for keyword args | ZH: 使用关键字参数的原始表达式源
                kwargs = []
                arg_exprs = [v for v in n.values if isinstance(v, ast.FormattedValue)]
                for i, v in enumerate(arg_exprs):
                    ex = ast.get_source_segment(src, v.value) or ast.unparse(v.value)
                    kwargs.append("_" + str(i) + "=" + ex)
                new = '_tr(' + json.dumps(mid) + ((", " + ", ".join(kwargs)) if kwargs else "") + ')'
                edits.append((_pos(src, n.lineno, n.col_offset), _pos(src, n.end_lineno, n.end_col_offset), new))
                for x in ast.walk(n):
                    skip_ids.add(id(x))
    for n in ast.walk(tree):
        if id(n) in skip_ids:
            continue
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and has_cjk(n.value) and id(n) not in docs and not in_compare(n, parents):
            mid = ids.get(n.value)
            if mid is None:
                stats["unknown"].append((str(path), n.lineno, n.value[:120]))
                continue
            s = _pos(src, n.lineno, n.col_offset); e = _pos(src, n.end_lineno, n.end_col_offset)
            # avoid nested edits (already skipped by skip_ids) | ZH: 避免嵌套编辑（已被skip_ids跳过）
            edits.append((s, e, '_tr(' + json.dumps(mid) + ')'))
    if not edits:
        return 0
    edits.sort(key=lambda x: x[0], reverse=True)
    for s, e, new in edits:
        src = src[:s] + new + src[e:]
    first = path.relative_to(SRC).as_posix()
    src = insert_import(src, path)
    path.write_text(src, encoding="utf-8")
    stats["files"][first] = stats["files"].get(first, 0) + len(edits)
    return len(edits)

def _pos(src, lineno, col):
    # ast col offsets are UTF-8 byte offsets | ZH: ast col 偏移量是 UTF-8 字节偏移量
    lines = src.splitlines(keepends=True)
    line = lines[lineno - 1]
    c = len(line.encode("utf-8")[:col].decode("utf-8"))
    return sum(len(x) for x in lines[:lineno - 1]) + c

def main():
    raw = json.loads(RAW.read_text(encoding="utf-8"))
    ids = {x["template"]: x["id"] for x in raw}
    stats = {"files": {}, "unknown": []}
    total = 0
    for roundno in range(5):
        c = 0
        for path in sorted((SRC / "arrayreader").rglob("*.py")):
            if path.stem == "i18n":
                continue
            c += transform_file(path, ids, stats)
        total += c
        print("round", roundno, "replaced", c)
        if c == 0:
            break
    print("total", total, json.dumps(stats["files"], ensure_ascii=False))
    print("unknown", len(stats["unknown"]), stats["unknown"][:20])
    (SRC / "tools" / "codemod_log.json").write_text(json.dumps(stats, ensure_ascii=False, indent=1), encoding="utf-8")

if __name__ == "__main__":
    main()
