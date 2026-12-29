"""ZH: 双语资源静态检查（不联网、不打包）。
EN: static bilingual resource checks (no network, no packaging).
"""
from __future__ import annotations
import json, re, string, sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]
ROOT = SRC.parents[1]


def check():
    report = {"ok": True, "errors": [], "warnings": [], "counts": {}}
    cat = SRC / "arrayreader" / "i18n_data"
    zh = json.loads((cat / "zh-CN.json").read_text(encoding="utf-8"))["messages"]
    en = json.loads((cat / "en-US.json").read_text(encoding="utf-8"))["messages"]
    report["counts"]["zh_keys"] = len(zh); report["counts"]["en_keys"] = len(en)
    if set(zh) != set(en):
        report["ok"] = False; report["errors"].append("zh/en key sets differ")
    def ph(s):
        try: return {x[1] for x in string.Formatter().parse(s) if x[1] is not None}
        except Exception: return {"<bad-format>"}
    bph = [k for k in zh if ph(zh[k]) != ph(en.get(k, ""))]
    if bph: report["ok"] = False; report["errors"].append("placeholders differ: " + str(bph[:10]))
    whitelist = {"ui.welcome.language_label", "ui.language.title", "ui.language.set_zh", "ui.settings.language", "ui.language.set_en", "ui.menu.lang.zh"}
    cjk = [k for k in en if re.search(r"[\u4e00-\u9fff]", en[k]) and k not in whitelist]
    if cjk: report["ok"] = False; report["errors"].append("CJK in en catalog: " + str(cjk[:20]))
    used = set()
    for p in (SRC / "arrayreader").rglob("*.py"):
        # ZH: 检查所有字面量翻译键（含新增的 ui.update/ui.extensions 等），以点结尾的是动态前缀。 EN: Check all literal translation keys (including new ui.update/ui.extensions); dot-terminated keys are dynamic prefixes.
        used |= {k for k in re.findall(r'_tr\(\s*"([^"]+)"', p.read_text(encoding="utf-8")) if not k.endswith(".")}
    missing = used - set(zh)
    report["counts"]["used_ids"] = len(used)
    if missing: report["ok"] = False; report["errors"].append("used ids missing: " + str(sorted(missing)[:10]))
    # ZH: 帮助索引与帮助文件 / EN: help index and help files
    man = ROOT / "10_用户手册"
    doc = json.loads((man / "帮助索引.json").read_text(encoding="utf-8"))
    missing_en = []
    for e in doc["entries"]:
        for lang in ("zh-CN", "en-US"):
            i = (e.get("i18n") or {}).get(lang) or {}
            if not i.get("title") or not i.get("file"):
                report["ok"] = False; report["errors"].append("help index incomplete: " + e.get("id", "?")); continue
            if not (man / i["file"]).exists():
                if lang == "en-US" and e["id"] == "l1":
                    missing_en.append(e["id"])  # ZH: B 负责该页；EN: B owns this page
                else:
                    report["ok"] = False; report["errors"].append("help file missing: " + i["file"])
    report["counts"]["help_entries"] = len(doc["entries"])
    report["warnings"].append("en-US/l1.md pending (B-owned)") if missing_en else None
    # ZH: 英文文档链接 / EN: English docs links
    en_dir = man / "en-US"
    for p in en_dir.glob("*.md"):
        text = p.read_text(encoding="utf-8")
        for target in re.findall(r"\[[^\]]*\]\(([^)]+)\)", text):
            if not (p.parent / target.split("#")[0]).exists() and target.split("#")[0] != "l1.md":
                report["ok"] = False; report["errors"].append("broken help link: %s -> %s" % (p.name, target))
    spec = (SRC / "ArrayReader.spec").read_text(encoding="utf-8")
    bld = (SRC / "build.ps1").read_text(encoding="utf-8-sig")
    if "i18n_data" not in spec or "en-US" not in spec: report["ok"] = False; report["errors"].append("spec lacks bilingual data")
    if "en-US" not in bld: report["ok"] = False; report["errors"].append("build script lacks en-US copy")
    report["counts"]["en_help_pages"] = len(list(en_dir.glob("*.md")))
    return report


if __name__ == "__main__":
    r = check()
    print(json.dumps(r, ensure_ascii=False, indent=1))
    raise SystemExit(0 if r["ok"] else 1)
