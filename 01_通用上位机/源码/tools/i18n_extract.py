"""ZH: 提取界面字符串与稳定消息 ID 的开发工具。
EN: Developer tool that extracts UI strings and stable message IDs.

Run: python -B tools/i18n_extract.py <out.json>
It reads arrayreader/**/*.py (runtime), skips docstrings and comments, and emits
both plain constants and reconstructed f-string templates. IDs are content
addresses of the normalized template, so they survive line moves.
"""
from __future__ import annotations
import ast, hashlib, json, re, sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]
CJK = re.compile(r"[\u4e00-\u9fff]")


def has_cjk(s: str) -> bool:
    return bool(CJK.search(s or ""))


def msg_id(template: str) -> str:
    return "msg." + hashlib.sha1(template.encode("utf-8")).hexdigest()[:12]


def fstring_parts(node: ast.JoinedStr):
    "ZH: 返回（模板，arg exprs [str]，检查的转换/规范）。\n\nEN: Return (template, arg exprs [str], conversions/specs for checks)."
    parts = []
    args = []
    for v in node.values:
        if isinstance(v, ast.Constant) and isinstance(v.value, str):
            parts.append(v.value.replace("{", "{{").replace("}", "}}"))
        elif isinstance(v, ast.FormattedValue):
            i = len(args)
            args.append(ast.unparse(v.value))
            conv = {115: "!s", 114: "!r", 97: "!a"}.get(v.conversion, "")
            spec = ""
            if v.format_spec is not None:
                if not isinstance(v.format_spec, ast.JoinedStr) or any(
                        isinstance(x, ast.FormattedValue) for x in v.format_spec.values):
                    raise ValueError("nested format spec not supported")
                spec = "".join(x.value for x in v.format_spec.values
                               if isinstance(x, ast.Constant) and isinstance(x.value, str))
            parts.append("{" + "_" + str(i) + conv + ((":" + spec) if spec else "") + "}")
        else:
            raise ValueError("unsupported JoinedStr child")
    return "".join(parts), args


def enclosing_name(stack):
    bits = []
    for n in stack:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            bits.insert(0, n.name)
        elif isinstance(n, ast.ClassDef):
            bits.insert(0, n.name)
    return ".".join(bits)


def extract():
    out = {}
    for path in sorted((SRC / "arrayreader").rglob("*.py")):
        if "i18n" == path.stem:
            continue
        src = path.read_text(encoding="utf-8")
        tree = ast.parse(src)
        doc_ids = set()
        for n in ast.walk(tree):
            if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                b = n.body
                if b and isinstance(b[0], ast.Expr) and isinstance(b[0].value, ast.Constant) and isinstance(b[0].value.value, str):
                    doc_ids.add(id(b[0].value))

        class V(ast.NodeVisitor):
            def __init__(self):
                self.stack = []
            def visit_JoinedStr(self, node):
                if has_cjk(ast.unparse(node)):
                    try:
                        t, args = fstring_parts(node)
                    except ValueError as e:
                        print("SKIP fstring", path, node.lineno, e); return
                    if has_cjk(t):
                        mid = msg_id(t)
                        out.setdefault(mid, {"id": mid, "template": t, "zh": t, "en": "",
                                             "kind": "f-string", "placeholders": ["_" + str(i) for i in range(len(args))],
                                             "locations": []})
                        out[mid]["locations"].append({"file": path.relative_to(SRC).as_posix(),
                                                       "line": node.lineno, "col": node.col_offset,
                                                       "function": enclosing_name(self.stack),
                                                       "expr": ast.unparse(node)[:200]})
                self.generic_visit(node)
            def visit_Constant(self, node):
                if isinstance(node.value, str) and has_cjk(node.value) and id(node) not in doc_ids:
                    mid = msg_id(node.value)
                    out.setdefault(mid, {"id": mid, "template": node.value, "zh": node.value, "en": "",
                                         "kind": "constant", "placeholders": [],
                                         "locations": []})
                    out[mid]["locations"].append({"file": path.relative_to(SRC).as_posix(),
                                                   "line": node.lineno, "col": node.col_offset,
                                                   "function": enclosing_name(self.stack),
                                                   "expr": ast.unparse(node)[:200]})
            def generic_visit(self, node):
                self.stack.append(node)
                super().generic_visit(node)
                self.stack.pop()

        V().visit(tree)

    out = dict(sorted(out.items(), key=lambda kv: kv[1]["locations"][0].get("file", "")))
    return out


if __name__ == "__main__":
    out = extract()
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else (SRC / "tools" / "strings_raw.json")
    path.write_text(json.dumps(list(out.values()), ensure_ascii=False, indent=1), encoding="utf-8")
    print("messages", len(out), "->", path)
