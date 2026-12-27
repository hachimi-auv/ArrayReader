"""ZH: 扫描并补全上位机自有 Python 注释/文档字符串的中英配对。
EN: Scan and complete paired ZH/EN comments and docstrings for host-owned Python.
"""
import ast, io, json, re, sys, time, tokenize, urllib.parse, urllib.request
from pathlib import Path

SRC = Path(sys.argv[1])
MODE = sys.argv[2] if len(sys.argv) > 2 else "extract"
OUT = SRC / "tools" / "comment_candidates.json"
CJK = re.compile(r"[\u4e00-\u9fff]")


def files():
    for p in sorted(SRC.rglob("*.py")):
        if any(x in p.parts for x in ("build", "dist", "__pycache__")):
            continue
        yield p


def scan():
    out = {}
    for p in files():
        s = p.read_text(encoding="utf-8")
        try:
            t = ast.parse(s)
        except Exception:
            continue
        for n in ast.walk(t):
            if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and n.body:
                b = n.body[0]
                if isinstance(b, ast.Expr) and isinstance(b.value, ast.Constant) and isinstance(b.value.value, str):
                    v = b.value.value
                    if "ZH:" not in v and "EN:" not in v and not CJK.search(v) and v.strip():
                        key = "doc:" + p.relative_to(SRC).as_posix() + ":" + str(b.lineno)
                        out[key] = {"kind": "doc", "text": v, "file": str(p), "line": b.lineno}
        for tk in tokenize.generate_tokens(io.StringIO(s).readline):
            if tk.type != tokenize.COMMENT:
                continue
            txt = tk.string
            low = txt.lower()
            if "coding" in low or "shebang" in low or not re.search(r"[A-Za-z]{2,}", txt):
                continue
            if "ZH:" in txt or "EN:" in txt:
                continue
            if txt.lstrip("#").strip().isdigit() or set(txt.strip("# ")) <= set("-=*_ "):
                continue
            prev = s.splitlines()[tk.start[0] - 2] if tk.start[0] >= 2 else ""
            if "ZH:" in prev or "EN:" in prev:
                continue
            if CJK.search(txt):
                continue
            key = "cm:" + p.relative_to(SRC).as_posix() + ":" + str(tk.start[0]) + ":" + str(tk.start[1])
            out[key] = {"kind": "comment", "text": txt, "file": str(p), "line": tk.start[0], "col": tk.start[1]}
    return out


def xlate(qs, sl, tl):
    url = "https://translate.googleapis.com/translate_a/t?" + urllib.parse.urlencode(
        [("client", "gtx"), ("sl", sl), ("tl", tl)] + [("q", q) for q in qs])
    for a in range(7):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            out = json.loads(urllib.request.urlopen(req, timeout=40).read().decode("utf-8"))
            if isinstance(out, str): out = [out]
            if len(out) == len(qs): return out
        except Exception as e:
            print("retry", a, str(e)[:80], flush=True)
        time.sleep(1 + a)
    raise RuntimeError("xlate fail")


def translate(cands):
    keys = list(cands)
    i = 0
    while i < len(keys):
        chunk = []; size = 0
        while i < len(keys) and len(chunk) < 20:
            k = keys[i]; q = cands[k]["text"]; e = len(urllib.parse.quote(q)) + 8
            if chunk and size + e > 3500: break
            chunk.append(k); size += e; i += 1
        vals = xlate([cands[k]["text"].lstrip("# ").strip() for k in chunk], "en", "zh-CN")
        for k, v in zip(chunk, vals): cands[k]["zh"] = v.replace("\u200b", "")
        print(i, "/", len(keys), flush=True)
    return cands


def apply(cands):
    byfile = {}
    for k, c in cands.items():
        byfile.setdefault(c["file"], []).append(c)
    for f, items in byfile.items():
        p = Path(f); s = p.read_text(encoding="utf-8")
        # document spans via AST offsets | ZH: 通过 AST 偏移量实现文档跨度
        tree = ast.parse(s)
        edits = []
        for n in ast.walk(tree):
            if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and n.body:
                b = n.body[0]
                if isinstance(b, ast.Expr) and isinstance(b.value, ast.Constant) and isinstance(b.value.value, str):
                    key = "doc:" + p.relative_to(SRC).as_posix() + ":" + str(b.lineno)
                    c = cands.get(key)
                    if c:
                        doc = c["text"]; zh = c.get("zh", "")
                        newdoc = ("ZH: " + zh + "\n\nEN: " + doc).strip()
                        start = _pos(s, b.lineno, b.col_offset); end = _pos(s, b.end_lineno, b.end_col_offset)
                        edits.append((start, end, json.dumps(newdoc, ensure_ascii=False)))
        # comment edits from tokenize positions | ZH: 标记化位置的评论编辑
        for tk in tokenize.generate_tokens(io.StringIO(s).readline):
            if tk.type != tokenize.COMMENT: continue
            key = "cm:" + p.relative_to(SRC).as_posix() + ":" + str(tk.start[0]) + ":" + str(tk.start[1])
            c = cands.get(key)
            if not c or not c.get("zh"): continue
            # keep comment marker/indent content; append ZH translation | ZH: 保留注释标记/缩进内容；附加 ZH 翻译
            new = tk.string.rstrip() + " | ZH: " + c["zh"].replace("\n", " ")
            a = _pos(s, tk.start[0], tk.start[1]); b = _pos(s, tk.end[0], tk.end[1])
            edits.append((a, b, new))
        for a, b, new in sorted(edits, reverse=True):
            s = s[:a] + new + s[b:]
        p.write_text(s, encoding="utf-8")
        print("applied", p.name, len(edits))


def _pos(s, ln, col):
    lines = s.splitlines(keepends=True)
    return sum(len(x) for x in lines[:ln - 1]) + len(lines[ln - 1].encode("utf-8")[:col].decode("utf-8"))


if __name__ == "__main__":
    if MODE == "extract":
        c = scan(); OUT.write_text(json.dumps(c, ensure_ascii=False, indent=1), encoding="utf-8")
        print("candidates", len(c))
    elif MODE == "translate":
        c = json.loads(OUT.read_text(encoding="utf-8")); c = translate(c)
        OUT.write_text(json.dumps(c, ensure_ascii=False, indent=1), encoding="utf-8"); print("translated")
    elif MODE == "apply":
        c = json.loads(OUT.read_text(encoding="utf-8")); apply(c)
