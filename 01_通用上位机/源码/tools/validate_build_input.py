"""ZH: 候选输入校验：资源检查(resource_ok) 与候选可发布性(release_ok/ok) 分开。
EN: Candidate validation: resource checks (resource_ok) are separate from candidate releasability (release_ok/ok).
"""
from __future__ import annotations
import argparse, base64, json, re, sys
from pathlib import Path
from urllib.parse import urlparse
from string import Formatter

TOOLS = Path(__file__).resolve().parent
SRC = TOOLS.parent
ROOT = SRC.parents[1]
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
from arrayreader.theme_contract import (BUILTIN_THEME_COUNT, BUILTIN_THEME_IDS, COLOR_KEYS,
                                        validate_theme)
from arrayreader.brand_contract import missing_brand_files
from build_paths import version_format_ok

# ZH: 预期内置主题清单来自 theme_contract（14 套），独立于候选目录枚举；缺一套即资源检查失败。 
# EN: Expected built-in theme IDs come from theme_contract (14) independent of candidate directory enumeration; one missing fails the resource check.
THEMES = BUILTIN_THEME_IDS
SOURCE_HELP = ROOT / "10_用户手册" / "帮助索引.json"
SOURCE_VERSION = SRC / "arrayreader" / "version.py"


def _placeholders(text: str):
    out = set()
    try:
        for _, field, _, _ in Formatter().parse(text):
            if field is not None:
                out.add(field.split(".")[0].split("[")[0])
    except ValueError:
        return None
    return out


def _authority_ids():
    try:
        doc = json.loads(SOURCE_HELP.read_text(encoding="utf-8-sig"))
        return [e.get("id") for e in doc.get("entries", [])], None
    except Exception as exc:
        return None, "source help authority unreadable: " + str(exc)


def _source_version():
    try:
        m = re.search(r"^APP_VERSION\s*=\s*[\"']([^\"']+)", SOURCE_VERSION.read_text(encoding="utf-8"), re.M)
        return m.group(1) if m else None
    except Exception:
        return None


def validate_resources(input_dir) -> dict:
    """ZH: 只对候选资源做结构检查（不含版本/可发布性）。 EN: Structural checks for candidate resources only (no version/releasability)."""
    input_dir = Path(input_dir)
    r = {"resource_ok": False, "resource_checks": {}, "errors": [], "warnings": []}
    checks = r["resource_checks"]; errs = r["errors"]
    base = input_dir / "_internal" / "resources"
    i18n = base / "i18n"; zf, ef = i18n / "zh-CN.json", i18n / "en-US.json"
    checks["i18n_files"] = zf.is_file() and ef.is_file()
    if not checks["i18n_files"]: errs.append("bilingual i18n catalogs missing")
    else:
        try:
            z = json.loads(zf.read_text(encoding="utf-8"))
            e = json.loads(ef.read_text(encoding="utf-8"))
            zm = z.get("messages", {}); em = e.get("messages", {})
            checks["i18n_schema"] = z.get("schema") == 1 and e.get("schema") == 1
            checks["i18n_equal_keys"] = bool(zm) and set(zm) == set(em)
            checks["i18n_nonempty"] = bool(zm) and all(isinstance(v, str) and v.strip() for v in list(zm.values()) + list(em.values()))
            ph_bad = []
            for k in set(zm) & set(em):
                pz, pe = _placeholders(zm[k]), _placeholders(em[k])
                if pz is None or pe is None or pz != pe: ph_bad.append(k)
            checks["i18n_placeholders"] = not ph_bad
            if not checks["i18n_schema"]: errs.append("i18n schema must be 1 on both sides")
            if not checks["i18n_equal_keys"]: errs.append("bilingual catalog key sets differ")
            if not checks["i18n_nonempty"]: errs.append("zh-CN/en-US catalog contains empty or non-string values")
            if ph_bad: errs.append("placeholder mismatch: " + ", ".join(sorted(ph_bad)[:12]))
            r["placeholder_mismatch"] = sorted(ph_bad)[:50]
        except Exception as exc:
            checks["i18n_equal_keys"] = False; checks["i18n_nonempty"] = False; checks["i18n_placeholders"] = False
            errs.append("i18n JSON invalid: " + str(exc))
    tdir = base / "themes"; got = {}; bad_themes = {}
    for name in THEMES:
        fp = tdir / (name + ".json")
        try:
            d = json.loads(fp.read_text(encoding="utf-8-sig"))
            errs2 = validate_theme(d, expected_id=name)
            if errs2: bad_themes[name] = errs2
            else: got[name] = True
        except Exception as exc:
            bad_themes[name] = ["JSON/file: " + str(exc)]
    checks["themes_builtin"] = len(got) == BUILTIN_THEME_COUNT
    if not checks["themes_builtin"]:
        errs.append("built-in themes missing/invalid (%d/%d valid); bad=" % (len(got), BUILTIN_THEME_COUNT)
                    + json.dumps(bad_themes, ensure_ascii=False)[:800])
    # ZH: 额外主题文件只给警告（自定义扩展可用），但内置 14 套必须齐全且有效。 
    # EN: Extra theme files only warn (custom extensions stay usable), while all 14 built-in themes must be present and valid.
    try:
        extra = sorted(set(p.stem for p in tdir.glob("*.json")) - set(THEMES))
        if extra:
            r["warnings"].append("unexpected theme files: " + ", ".join(extra[:12]))
    except Exception:
        pass
    brand_missing = missing_brand_files(base / "brand")
    checks["brand_files"] = not brand_missing
    if brand_missing: errs.append("required brand assets missing or empty: " + ", ".join(brand_missing))
    # ZH: 软件更新专用信任与官方源必须随候选资源带齐；信任为空仅表示尚未配置生产公钥，不代表可正式联网。
    # EN: Software-update-only trust and official-source config must ship with candidates; empty keys only means no production key yet, not formal online readiness.
    sw_base = base / "software"
    sw_trust_f = sw_base / "trust" / "software_production_trust.json"
    sw_sources_f = sw_base / "sources.json"
    try:
        st = json.loads(sw_trust_f.read_text(encoding="utf-8-sig"))
        keys = st.get("keys")
        key_ok = isinstance(keys, list)
        if key_ok:
            for k in keys:
                try:
                    pub = base64.b64decode(k.get("public_b64", ""), validate=True)
                    key_ok = key_ok and isinstance(k, dict) and isinstance(k.get("key_id"), str) and len(pub) == 32
                except Exception:
                    key_ok = False
        checks["software_trust_file"] = bool(isinstance(st, dict) and st.get("schema") == 1 and st.get("environment") == "production"
                                             and st.get("purpose") == "software" and isinstance(keys, list) and key_ok)
        if not checks["software_trust_file"]:
            errs.append("software production trust missing or invalid (schema=1/environment=production/purpose=software/keys)")
    except Exception as exc:
        checks["software_trust_file"] = False
        errs.append("software production trust missing or invalid: " + str(exc))
    try:
        ss = json.loads(sw_sources_f.read_text(encoding="utf-8-sig"))
        chans = ss.get("channels") if isinstance(ss, dict) else None
        def _https(u):
            try:
                pu = urlparse(str(u or ""))
                return pu.scheme == "https" and bool(pu.netloc) and pu.username is None and pu.password is None
            except Exception:
                return False
        checks["software_sources_schema"] = bool(isinstance(ss, dict) and ss.get("schema") == 1 and isinstance(chans, dict)
                                                  and isinstance(chans.get("stable"), dict) and isinstance(chans.get("beta"), dict))
        s_stable = chans.get("stable") if isinstance(chans, dict) and isinstance(chans.get("stable"), dict) else {}
        s_beta = chans.get("beta") if isinstance(chans, dict) and isinstance(chans.get("beta"), dict) else {}
        checks["software_stable_source_https"] = _https(s_stable.get("url"))
        beta_url = s_beta.get("url")
        checks["software_beta_source_policy"] = (beta_url in (None, "")) or _https(beta_url)
        if not checks["software_sources_schema"]:
            errs.append("software official sources invalid (schema=1 with stable/beta entries)")
        if not checks["software_stable_source_https"]:
            errs.append("software stable official source must be HTTPS")
        if not checks["software_beta_source_policy"]:
            errs.append("software beta official source must be HTTPS or null")
    except Exception as exc:
        checks["software_sources_schema"] = False
        checks["software_stable_source_https"] = False
        checks["software_beta_source_policy"] = False
        errs.append("software official sources missing or invalid: " + str(exc))
    man = base / "manual"; idx = man / "帮助索引.json"; good = 0; total = 0; ids = []
    try:
        doc = json.loads(idx.read_text(encoding="utf-8-sig")); entries = doc.get("entries", [])
        total = len(entries)
        auth, auth_err = _authority_ids()
        if auth_err: errs.append(auth_err)
        if isinstance(entries, list):
            ids = [e.get("id") for e in entries if isinstance(e, dict)]
        checks["help_ids_nonempty"] = bool(ids) and all(isinstance(x, str) and x for x in ids)
        checks["help_ids_unique"] = len(ids) == len(set(ids))
        checks["help_id_set"] = auth is not None and set(ids) == set(auth)
        for ent in entries:
            i = (ent.get("i18n") or {}); z = i.get("zh-CN") or {}; en = i.get("en-US") or {}
            for lang, info in (("zh-CN", z), ("en-US", en)):
                rel = info.get("file") or ""
                fp = (man / rel)
                try: inside_ok = fp.resolve().is_relative_to(man.resolve())
                except Exception: inside_ok = False
                if rel and inside_ok and fp.is_file() and fp.stat().st_size > 0 and str(info.get("title", "")).strip():
                    pass
                else:
                    bad = (ent.get("id"), lang, rel)
                    errs.append("help page missing/empty/title: %s/%s %s" % bad)
            if (ent.get("i18n") or {}).get("zh-CN") is None or (ent.get("i18n") or {}).get("en-US") is None:
                errs.append("help entry lacks i18n language object: " + str(ent.get("id")))
        good = sum(1 for e in entries if all(
            (man / ((e.get("i18n") or {}).get(l) or {}).get("file", "")).is_file() for l in ("zh-CN", "en-US")))
        checks["help_bilingual_pages"] = (total > 0 and good == total and checks["help_id_set"]
                                           and checks["help_ids_unique"] and checks["help_ids_nonempty"])
    except Exception as exc:
        checks["help_bilingual_pages"] = False; checks["help_id_set"] = False; checks["help_ids_unique"] = False
        errs.append("help index invalid: " + str(exc))
    # ZH: 内置清单必须带齐登记资源，并明确区分正式板与模拟板。
    # EN: The built-in manifest must ship every registered resource and clearly separate official and simulation boards.
    try:
        md = json.loads((base / "builtin_manifest.json").read_text(encoding="utf-8-sig"))
        checks["builtin_manifest_schema"] = isinstance(md, dict) and md.get("schema") == 1
        need = []
        for ent in md.get("boards", []):
            if isinstance(ent, dict):
                need.append(("board", base / "boards" / str(ent.get("path", ""))))
            else:
                need.append(("board", base / "boards" / "__invalid__"))
        for name in md.get("schemes", []):
            need.append(("scheme", base / "schemes" / str(name)))
        for name in md.get("profiles", []):
            need.append(("profile", base / "profiles" / str(name)))
        for name in md.get("demos", []):
            need.append(("demo", base / "examples" / str(name)))
        missing = [label + ":" + str(p.name) for label, p in need if not p.is_file() or p.stat().st_size <= 0]
        checks["builtin_manifest_files"] = bool(need) and not missing
        if missing:
            errs.append("builtin manifest resources missing: " + ", ".join(missing[:10]))
        hids = md.get("help_ids", [])
        checks["builtin_manifest_help_ids"] = bool(hids) and set(hids) <= set(ids)
        if not checks["builtin_manifest_help_ids"]:
            errs.append("builtin manifest help ids missing from index: " + str(sorted(set(hids) - set(ids))[:10]))
        boards = [e for e in md.get("boards", []) if isinstance(e, dict)]
        l1 = any(str(e.get("path", "")).replace("\\", "/") == "L1/V1-mini/board.json" and e.get("support") == "official" for e in boards)
        checks["builtin_manifest_official_l1"] = l1
        if not l1:
            errs.append("builtin manifest must mark L1/V1-mini as official")
        sim_ok = all(e.get("support") == "simulation" for e in boards if "SIM/" in str(e.get("path", "")).replace("\\", "/"))
        checks["builtin_manifest_sim_tagged"] = sim_ok
        if not sim_ok:
            errs.append("SIM boards must be marked simulation in built-in manifest")
    except Exception as exc:
        for key in ("builtin_manifest_schema", "builtin_manifest_files", "builtin_manifest_help_ids",
                    "builtin_manifest_official_l1", "builtin_manifest_sim_tagged"):
            checks[key] = False
        errs.append("builtin manifest invalid: " + str(exc))
    r["resource_ok"] = all(isinstance(v, bool) and v for v in checks.values()) and not errs
    return r


def validate(version: str, input_dir) -> dict:
    """ZH: 区分资源结果和可发布性；版本来自候选 build_info.json，不看文件名。 EN: Separate resource and release checks; version comes from candidate build_info.json, not names."""
    input_dir = Path(input_dir).resolve()
    r = {"ok": False, "version": version, "input_dir": str(input_dir), "errors": [], "checks": {}}
    rr = validate_resources(input_dir)
    checks = r["checks"]; errs = r["errors"]
    checks.update(rr["resource_checks"]); errs.extend(rr["errors"])
    r["resource_ok"] = rr["resource_ok"]; r["resource_checks"] = rr["resource_checks"]
    r["placeholder_mismatch"] = rr.get("placeholder_mismatch", [])
    release_checks = {}
    vf = version_format_ok(version); release_checks["version_format"] = vf
    if not vf: errs.append("invalid or empty version: %r" % (version,))
    exe = input_dir / "ArrayReader.exe"
    release_checks["exe"] = exe.is_file() and exe.stat().st_size > 0
    if not release_checks["exe"]: errs.append("ArrayReader.exe missing or empty")
    # ZH: 打包候选（含 ZIP）不得自带安装器标记，避免便携包被误识别为安装版。
    # EN: The packaging candidate (and portable ZIP) must not contain the installer marker, or a portable copy would be misclassified.
    release_checks["portable_candidate_no_install_form_marker"] = not (input_dir / "install_form.json").exists()
    if not release_checks["portable_candidate_no_install_form_marker"]:
        errs.append("packaging candidate must not contain install_form.json (installed only marker)")
    meta_path = input_dir / "_internal" / "resources" / "build_info.json"
    cand_version = None
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8-sig"))
        if isinstance(meta, dict) and meta.get("schema") == 1 and meta.get("product") == "ArrayReader" and version_format_ok(str(meta.get("version", ""))):
            cand_version = str(meta.get("version"))
        else:
            errs.append("candidate build_info.json missing required schema/product/version")
    except Exception as exc:
        errs.append("candidate build_info.json missing/invalid: " + str(exc))
    sv = _source_version()
    release_checks["source_version_present"] = bool(sv)
    release_checks["candidate_version_metadata"] = cand_version is not None
    release_checks["candidate_version_matches_requested"] = cand_version is not None and cand_version == version
    release_checks["candidate_version_matches_source"] = cand_version is not None and cand_version == sv
    if cand_version is not None and cand_version != version: errs.append("candidate version mismatch: candidate=%s requested=%s" % (cand_version, version))
    if sv and cand_version is not None and cand_version != sv: errs.append("candidate version mismatch against source APP_VERSION: %s vs %s" % (cand_version, sv))
    checks.update(release_checks)
    r["release_checks"] = release_checks
    r["candidate_version"] = cand_version; r["source_version"] = sv
    r["resource_ok"] = rr["resource_ok"]
    r["release_ok"] = all(isinstance(v, bool) and v for v in list(release_checks.values()) + list(checks.values())) and not errs
    r["ok"] = r["release_ok"]
    return r


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", default=None)
    ap.add_argument("--input-dir", required=True)
    ap.add_argument("--json-out", default="")
    ap.add_argument("--resource-only", action="store_true")
    a = ap.parse_args()
    if a.resource_only:
        rep = validate_resources(Path(a.input_dir).resolve())
        rc = bool(rep["resource_ok"])
    else:
        if a.version is None:
            ap.error("--version is required unless --resource-only")
        rep = validate(a.version, Path(a.input_dir).resolve())
        rc = bool(rep["ok"])
    if a.json_out:
        Path(a.json_out).write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(rep, ensure_ascii=False))
    raise SystemExit(0 if rc else 1)
