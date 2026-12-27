"""ZH: 双语03 路径安全测试（纯路径函数、哨兵、联接、已有目标不覆盖）。
EN: Bilingual03 path safety tests (pure path functions, sentinels, junctions, existing targets not overwritten).
"""
from __future__ import annotations
import hashlib, os, shutil, subprocess, sys, tempfile
from pathlib import Path
HERE=Path(__file__).resolve().parent; SRC=HERE.parent; ROOT=SRC.parents[1]
OUT=ROOT/"08_验证"/"待复验"/"双语03"/"host"
sys.path.insert(0,str(SRC/"tools"))
import build_paths as BP
res={}
def note(n,ok,**kw): res[n]={"passed":bool(ok),**kw}
def digest(d):
    h=hashlib.sha256()
    for p in sorted(Path(d).rglob("*")):
        if p.is_file(): h.update(p.relative_to(d).as_posix().encode()); h.update(p.read_bytes())
    return h.hexdigest()

def main():
    with tempfile.TemporaryDirectory() as td0:
        td=Path(td0); inp=td/"input"; inp.mkdir(); (inp/"sentinel.txt").write_text("keep me",encoding="utf-8"); before=digest(inp)
        out=td/"newout"
        p=BP.plan_bundle("1.2.3",inp,out)
        note("paths_valid_plan_pure_no_write", p["ok"] and Path(p["stage"])==out/"ArrayReader-1.2.3-win-x64" and Path(p["zip"])==out/"ArrayReader-1.2.3-win-x64.zip" and Path(p["manifest"]).name=="版本清单.json" and not out.exists() and digest(inp)==before, fields={k:p[k] for k in ("stage","zip","manifest","evidence")})
        # reviewer exact scenario: input == stage, output exists as parent | ZH: 审查者原场景：输入等于 stage，输出作为父目录存在。
        out2=td/"releases"; out2.mkdir(); inp2=out2/"ArrayReader-1.2.3-win-x64"; inp2.mkdir(); (inp2/"keep.txt").write_text("precious",encoding="utf-8"); h2=digest(inp2)
        r=BP.plan_bundle("1.2.3",inp2,out2); note("paths_reviewer_input_equals_stage_refused", not r["ok"] and (inp2/"keep.txt").read_text(encoding="utf-8")=="precious" and digest(inp2)==h2, errors=r["errors"][:4])
        # nested output inside input | ZH: 输出嵌在输入内。
        r=BP.plan_bundle("1.2.3",inp,inp/"nestedout"); note("paths_output_inside_input_refused", not r["ok"] and not (inp/"nestedout").exists(), errors=r["errors"][:3])
        # evidence inside input | ZH: 证据目录嵌在输入内。
        r=BP.plan_bundle("1.2.3",inp,td/"o3",inp/"evidence_inside"); note("paths_evidence_inside_input_refused", not r["ok"] and not (inp/"evidence_inside").exists(), errors=r["errors"][:3])
        # existing output dir must not be changed | ZH: 已有输出目录不得被修改。
        out4=td/"existing"; out4.mkdir(); (out4/"other.txt").write_text("sentinel",encoding="utf-8"); h4=digest(out4)
        r=BP.plan_bundle("1.2.3",inp,out4); note("paths_existing_output_refused_unchanged", not r["ok"] and digest(out4)==h4 and "OutputDir already exists" in " ".join(r["errors"]), errors=r["errors"][:2])
        # existing zip/stage targeted | ZH: 针对已有 zip/stage。
        out5=td/"haszip"; (out5).mkdir(); zp=out5/"ArrayReader-1.2.3-win-x64.zip"; zp.write_text("oldzip",encoding="utf-8"); h5=digest(out5)
        r=BP.plan_bundle("1.2.3",inp,out5); note("paths_existing_zip_refused_unchanged", not r["ok"] and zp.read_text(encoding="utf-8")=="oldzip" and digest(out5)==h5 and any("zip" in e for e in r["errors"]), errors=r["errors"][:4])
        out6=td/"hasstage"; (out6/"ArrayReader-1.2.3-win-x64").mkdir(parents=True); h6=digest(out6)
        r=BP.plan_bundle("1.2.3",inp,out6); note("paths_existing_stage_refused_unchanged", not r["ok"] and digest(out6)==h6 and any("stage" in e for e in r["errors"]), errors=r["errors"][:4])
        # case-insensitive conflict (Windows normcase) | ZH: 大小写不敏感冲突（Windows normcase）。
        out7=td/"CASEroot"/"OUT"; r=BP.plan_bundle("1.2.3",inp,out7); okbase=r["ok"]
        # make input contain an upper-case variant output that shares prefix case-insensitively | ZH: 输入路径与大小写变体输出前缀冲突。
        inp8=td/"MiXedInput"; inp8.mkdir(); (inp8/"x.txt").write_text("x",encoding="utf-8")
        r=BP.plan_bundle("1.2.3",inp8,td/"mixedinput"/"out8"); note("paths_case_insensitive_nesting_refused", not r["ok"], errors=r["errors"][:3])
        # junction alias resolves to real input then overlaps output | ZH: 目录联接别名解析为真实输入后与输出重叠。
        real=td/"realinput"; real.mkdir(); (real/"jfile").write_text("junction",encoding="utf-8"); link=td/"joinalias"
        c=subprocess.run(["cmd","/c","mklink","/J",str(link),str(real)],capture_output=True,text=True)
        junction_created=(c.returncode==0 and link.exists())
        if junction_created:
            r=BP.plan_bundle("1.2.3",link,real/"out"); same=(Path(r["input"]).resolve()==real.resolve())
            note("paths_junction_alias_overlap_refused", (not r["ok"]) and same and not (real/"out").exists(), errors=r["errors"][:3], resolved=r["input"])
            try: os.rmdir(link)
            except OSError: pass
        else: note("paths_junction_alias_overlap_refused", False, error=c.stderr[:200])
        # installer normal + existing refused | ZH: 安装器：正常规划 + 已有输出拒绝。
        pi=BP.plan_installer("1.2.3",inp,td/"instout")
        note("installer_plan_valid_no_write", pi["ok"] and Path(pi["setup"]).name=="ArrayReader-1.2.3-win-x64-setup.exe" and not (td/"instout").exists(), setup=pi.get("setup"))
        outi=td/"instexist"; outi.mkdir(); (outi/"ArrayReader-1.2.3-win-x64-setup.exe").write_text("oldinstaller",encoding="utf-8"); hi=digest(outi)
        r2=BP.plan_installer("1.2.3",inp,outi); note("installer_existing_output_refused_unchanged", (not r2["ok"]) and digest(outi)==hi and any("setup" in e for e in r2["errors"]), errors=r2["errors"][:3])
        # manifest must not contain local absolute path | ZH: 发布清单不得含本机绝对路径。
        ps=(SRC/"build.ps1").read_text(encoding="utf-8-sig"); ips=(SRC/"installer"/"build_installer.ps1").read_text(encoding="utf-8-sig")
        note("build_paths_wired_and_manifest_no_abs_path", "build_paths.py" in ps and "build_paths.py" in ips and "input_dir = $inputPath" not in ps and "Remove-Item" not in ps.split("if (-not $SkipTests)",1)[0], build_uses="build_paths.py" in ps, installer_uses="build_paths.py" in ips)
        note("path_tests_input_digest_unchanged", digest(inp)==before, digest=before[:16])
    OUT.mkdir(parents=True,exist_ok=True); import json; (OUT/"bilingual03_paths_result.json").write_text(json.dumps(res,ensure_ascii=False,indent=1),encoding="utf-8")
    print(json.dumps({k:v["passed"] for k,v in res.items()},ensure_ascii=False)); return 0 if res and all(v["passed"] for v in res.values()) else 1

if __name__=="__main__": raise SystemExit(main())
