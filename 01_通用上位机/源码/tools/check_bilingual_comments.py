"""ZH: 中英配对注释/文档字符串审计（块级识别人话注释）。
EN: Auditor for paired ZH/EN comments and docstrings (block-level prose comments).
"""
from __future__ import annotations
import ast, io, json, re, tokenize
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CJK = re.compile(r"[\u4e00-\u9fff]")
LAT = re.compile(r"[A-Za-z]{2,}")


def main():
    files = [p for p in sorted(ROOT.rglob("*.py")) if not any(x in p.parts for x in ("build", "dist", "__pycache__"))]
    nd = nc = nbd = nbc = 0
    miss_doc = []; miss_cmt = []
    for p in files:
        s = p.read_text(encoding="utf-8")
        try: t = ast.parse(s)
        except Exception: continue
        for n in ast.walk(t):
            if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and n.body:
                b = n.body[0]
                if isinstance(b, ast.Expr) and isinstance(b.value, ast.Constant) and isinstance(b.value.value, str):
                    v = b.value.value; nd += 1
                    if "ZH:" in v and "EN:" in v and CJK.search(v): nbd += 1
                    else: miss_doc.append([str(p.relative_to(ROOT)), b.lineno, v[:90]])
        # ZH: 用 tokenize 取真正的注释（不把字符串里的 # 当注释）；连续纯注释行合块。
        # EN: Use tokenize for real comments only (not '#' inside strings); merge contiguous comment-only lines.
        try: ctoks = [tk for tk in tokenize.generate_tokens(io.StringIO(s).readline) if tk.type == tokenize.COMMENT]
        except Exception: ctoks = []
        byline = {tk.start[0]: tk.string for tk in ctoks}
        lines = s.splitlines(); i = 0
        while i < len(lines):
            ln = i + 1; st = lines[i].lstrip()
            if st.startswith("#") and ln in byline:
                j = i + 1; block = [lines[i]]
                while j < len(lines) and lines[j].lstrip().startswith("#") and (j+1) in byline:
                    block.append(lines[j]); j += 1
                txt = "\n".join(block)
                if "coding" not in txt.lower() and LAT.search(txt) and not txt.startswith("#!"):
                    nc += 1
                    if CJK.search(txt): nbc += 1
                    else: miss_cmt.append([str(p.relative_to(ROOT)), i+1, txt[:120]])
                i = j; continue
            if ln in byline and not st.startswith("#"):
                txt = byline[ln]
                if LAT.search(txt) and "coding" not in txt.lower():
                    nc += 1
                    if CJK.search(txt): nbc += 1
                    else: miss_cmt.append([str(p.relative_to(ROOT)), i+1, txt[:120]])
            i += 1
    out = {"ok": not miss_doc and not miss_cmt, "docstrings": nd, "bilingual_docstrings": nbd,
           "comment_blocks": nc, "bilingual_comment_blocks": nbc,
           "missing_docs": miss_doc[:100], "missing_comments": miss_cmt[:100]}
    print(json.dumps(out, ensure_ascii=False, indent=1)); return 0 if out["ok"] else 1

if __name__ == "__main__":
    raise SystemExit(main())
