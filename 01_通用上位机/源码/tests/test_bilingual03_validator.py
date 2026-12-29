"""ZH: 双语03 候选校验器测试：权威帮助 IDs、重复、双语文页、空白/占位符、版本、资源 vs 可发布性。
EN: Bilingual03 candidate validator tests: authority help IDs, duplicates, bilingual pages, blanks/placeholders, version, resource vs release.
"""
from __future__ import annotations
import copy, json, shutil, sys, tempfile
from pathlib import Path
HERE=Path(__file__).resolve().parent; SRC=HERE.parent; ROOT=SRC.parents[1]; OUT=ROOT/"08_验证"/"待复验"/"双语03"/"host"
sys.path.insert(0,str(SRC)); sys.path.insert(0,str(SRC/"tools"))
import validate_build_input as V
from arrayreader.version import APP_VERSION
res={}
def note(n,ok,**kw): res[n]={"passed":bool(ok),**kw}

def make_candidate(root: Path):
    root.mkdir(parents=True)
    (root/"ArrayReader.exe").write_bytes(b"MZ dummy candidate, not a built executable")
    r=root/"_internal"/"resources"; r.mkdir(parents=True)
    shutil.copytree(SRC/"arrayreader"/"i18n_data", r/"i18n")
    shutil.copytree(ROOT/"01_通用上位机"/"主题", r/"themes")
    shutil.copytree(ROOT/"10_用户手册", r/"manual")
    shutil.copytree(SRC/"assets"/"brand", r/"brand")
    shutil.copytree(SRC/"resources"/"software", r/"software")
    shutil.copyfile(SRC/"arrayreader"/"build_info.json", r/"build_info.json")
    # ZH: 更新扩展01 起，候选须由内置清单带齐板卡/方案/配置/示例。 EN: Since Update/Extensions 01 the candidate must ship manifest-registered boards/schemes/profiles/examples.
    shutil.copyfile(SRC/"arrayreader"/"builtin_manifest.json", r/"builtin_manifest.json")
    man=json.loads((SRC/"arrayreader"/"builtin_manifest.json").read_text(encoding="utf-8"))
    def cp(srcf, dstf):
        dstf.parent.mkdir(parents=True, exist_ok=True); shutil.copyfile(srcf, dstf)
    for ent in man.get("boards", []): cp(ROOT/"03_板卡"/ent["path"], r/"boards"/ent["path"])
    for name in man.get("schemes", []): cp(ROOT/"04_读出方案"/name, r/"schemes"/name)
    for name in man.get("profiles", []): cp(ROOT/"05_配置组合"/name, r/"profiles"/name)
    for name in man.get("demos", []): cp(ROOT/"02_通信与协议"/"examples"/name, r/"examples"/name)
    for pf in (ROOT/"02_通信与协议"/"examples").glob("*.json"): cp(pf, r/"examples"/pf.name)
    for pf in (ROOT/"02_通信与协议"/"examples"/"profiles").glob("*.json"): cp(pf, r/"examples"/"profiles"/pf.name)
    return root

def main():
    with tempfile.TemporaryDirectory() as td0:
        td=Path(td0); cand=make_candidate(td/"cand")
        good=V.validate(APP_VERSION,cand)
        note("validator_valid_and_resource_release_true",good["ok"] and good["resource_ok"] and good["release_ok"] and good["candidate_version"]==APP_VERSION, resource=good["resource_ok"], release=good["release_ok"])
        rr=V.validate_resources(cand); note("validator_resource_only_ok",rr["resource_ok"], checks=rr["resource_checks"])
        b=V.validate("",cand); note("validator_blank_version_rejected_but_resources_ok",(not b["ok"]) and b["resource_ok"] and not b["release_ok"] and any("invalid or empty version" in e for e in b["errors"]), error=b["errors"][:3])
        b2=V.validate("not-a-version",cand); note("validator_illegal_version_rejected",(not b2["ok"]) and b2["resource_ok"],error=b2["errors"][:2])
        b3=V.validate("1.0.1",cand); note("validator_candidate_version_mismatch_rejected",(not b3["ok"]) and any("candidate version mismatch" in e for e in b3["errors"]),error=b3["errors"][:3])
        # metadata mismatch different from requested | ZH: 元数据版本与请求版本不同。
        c2=td/"candmeta"; shutil.copytree(cand,c2); m=json.loads((c2/"_internal/resources/build_info.json").read_text(encoding="utf-8")); m["version"]="0.9.9"; (c2/"_internal/resources/build_info.json").write_text(json.dumps(m),encoding="utf-8")
        b4=V.validate("0.9.9",c2); note("validator_metadata_mismatch_source_rejected",not b4["ok"] and any("against source" in e for e in b4["errors"]),errors=b4["errors"][:3])
        idx=cand/"_internal/resources/manual/帮助索引.json"; orig=idx.read_bytes()
        doc=json.loads(orig.decode("utf-8")); src_ids=[e["id"] for e in json.loads((ROOT/"10_用户手册/帮助索引.json").read_text(encoding="utf-8"))["entries"]]
        d=copy.deepcopy(doc); d["entries"]=d["entries"][:-1]; idx.write_text(json.dumps(d,ensure_ascii=False),encoding="utf-8")
        r=V.validate(APP_VERSION,cand); note("validator_missing_authority_help_id_rejected", (not r["resource_ok"]) and (not r["ok"]) and not r["resource_checks"]["help_id_set"],errors=r["errors"][:2]); idx.write_bytes(orig)
        d=copy.deepcopy(doc); d["entries"].append(copy.deepcopy(d["entries"][0])); idx.write_text(json.dumps(d,ensure_ascii=False),encoding="utf-8")
        r=V.validate(APP_VERSION,cand); note("validator_duplicate_help_entry_rejected",(not r["resource_ok"]) and not r["resource_checks"]["help_ids_unique"],dups=len(d["entries"])-len(set(e["id"] for e in d["entries"]))); idx.write_bytes(orig)
        d=copy.deepcopy(doc); d["entries"].append({"id":"extra-fake","i18n":{"zh-CN":{"file":"x.md","title":"x"},"en-US":{"file":"en-US/x.md","title":"x"}}}); idx.write_text(json.dumps(d,ensure_ascii=False),encoding="utf-8")
        r=V.validate(APP_VERSION,cand); note("validator_extra_help_id_rejected",(not r["resource_ok"]) and not r["resource_checks"]["help_id_set"]); idx.write_bytes(orig)
        # bilingual page existence: remove en-US software page and zh software page one by one | ZH: 双语文页存在性：逐个移除 en-US / zh 的 software 页面。
        enp=cand/"_internal/resources/manual/en-US/software.md"; orig_en=enp.read_bytes(); enp.unlink()
        r=V.validate(APP_VERSION,cand); note("validator_missing_en_help_page_rejected",(not r["resource_ok"]) and any("en-US" in e or "help page" in e for e in r["errors"]),errors=r["errors"][:2]); enp.write_bytes(orig_en)
        zhp=cand/"_internal/resources/manual/01_软件使用说明.md"; orig_zh=zhp.read_bytes(); zhp.unlink()
        r=V.validate(APP_VERSION,cand); note("validator_missing_zh_help_page_rejected",(not r["resource_ok"]),errors=r["errors"][:2]); zhp.write_bytes(orig_zh)
        # whitespace / empty in both language catalogs | ZH: 两侧词表中的空白/空值。
        zp=cand/"_internal/resources/i18n/zh-CN.json"; ep=cand/"_internal/resources/i18n/en-US.json"; oz=zp.read_bytes(); oe=ep.read_bytes()
        z=json.loads(oz); z["messages"][next(iter(z["messages"]))]="   "; zp.write_text(json.dumps(z,ensure_ascii=False),encoding="utf-8")
        r=V.validate(APP_VERSION,cand); note("validator_blank_zh_catalog_value_rejected",(not r["resource_ok"]) and not r["resource_checks"]["i18n_nonempty"],errors=[e for e in r["errors"] if "empty" in e][:1]); zp.write_bytes(oz)
        e=json.loads(oe); e["messages"][next(iter(e["messages"]))]=" \u3000 "; ep.write_text(json.dumps(e,ensure_ascii=False),encoding="utf-8")
        r=V.validate(APP_VERSION,cand); note("validator_blank_en_catalog_value_rejected",(not r["resource_ok"]),errors=[x for x in r["errors"] if "empty" in x][:1]); ep.write_bytes(oe)
        # placeholder mismatch both directions | ZH: 两侧占位符不匹配。
        z=json.loads(oz); e=json.loads(oe); key=next(k for k in (set(z["messages"]) & set(e["messages"])) if "{_0}" in z["messages"][k]); e["messages"][key]=e["messages"][key].replace("{_0}",""); ep.write_text(json.dumps(e,ensure_ascii=False),encoding="utf-8")
        r=V.validate(APP_VERSION,cand); note("validator_placeholder_mismatch_rejected",(not r["resource_ok"]) and not r["resource_checks"]["i18n_placeholders"] and key in r.get("placeholder_mismatch",[]),key=key,errors=[x for x in r["errors"] if "placeholder" in x][:1]); ep.write_bytes(oe)
        # ZH: 候选缺任一必需内置主题（旧 paper 与新 polar）都失败；14 套清单来自 theme_contract。 EN: A missing required built-in theme (old paper or new polar) fails; the 14-theme list comes from theme_contract.
        th= cand/"_internal/resources/themes/paper.json"; oth=th.read_bytes(); th.unlink()
        r=V.validate(APP_VERSION,cand); note("validator_missing_theme_rejected",(not r["resource_ok"]) and not r["resource_checks"]["themes_builtin"]); th.write_bytes(oth)
        thn= cand/"_internal/resources/themes/polar.json"; othn=thn.read_bytes(); thn.unlink()
        r=V.validate(APP_VERSION,cand); note("validator_missing_new_theme_rejected",(not r["resource_ok"]) and not r["resource_checks"]["themes_builtin"] and any("built-in themes missing" in e for e in r["errors"]), errors=r["errors"][:2]); thn.write_bytes(othn)
        # ZH: 候选只带旧六套也必须拒绝（预期 14 套独立于目录枚举）。 EN: A candidate with only the legacy six is rejected too (expected 14 independent of directory enumeration).
        legacy=td/"candlegacy"; shutil.copytree(cand,legacy)
        for p in (legacy/"_internal/resources/themes").glob("*.json"):
            if p.stem not in ("graphite","paper","lavender","ocean","contrast","contrast-light"): p.unlink()
        r=V.validate(APP_VERSION,legacy); note("validator_legacy_six_candidate_rejected",(not r["resource_ok"]) and not r["resource_checks"]["themes_builtin"], errors=[e for e in r["errors"] if "themes" in e][:2])
        rr_extra=V.validate_resources(cand); note("validator_theme_check_key_renamed", "themes_builtin" in rr_extra["resource_checks"] and "themes_six" not in rr_extra["resource_checks"], checks=sorted(k for k in rr_extra["resource_checks"] if k.startswith("themes")))
        # after all restores good again | ZH: 全部还原后再次通过。
        note("validator_restored_good",V.validate(APP_VERSION,cand)["ok"])
    OUT.mkdir(parents=True,exist_ok=True); (OUT/"bilingual03_validator_result.json").write_text(json.dumps(res,ensure_ascii=False,indent=1),encoding="utf-8")
    print(json.dumps({k:v["passed"] for k,v in res.items()},ensure_ascii=False)); return 0 if res and all(v["passed"] for v in res.values()) else 1

if __name__=="__main__": raise SystemExit(main())
