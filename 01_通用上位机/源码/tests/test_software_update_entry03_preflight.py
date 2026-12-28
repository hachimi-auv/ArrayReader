"""ZH: 软件更新入口03 发布预检回归：覆盖 1.2.2→1.2.3、续签、协议/最低系统不兼容反例、首发同版本资产适用性与提高门槛影响。
EN: Software update entry 03 preflight regression: 1.2.2 to 1.2.3, renewal, protocol/minimum-OS incompatibility counterexamples, first-release same-version asset applicability and raised-threshold impact.
"""
from __future__ import annotations

import io
import json
import subprocess
import sys
import tempfile
import traceback
from contextlib import redirect_stdout
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
sys.path.insert(0, str(SRC)); sys.path.insert(0, str(SRC / "tools")); sys.path.insert(0, str(HERE))
OUT = ROOT / "08_验证" / "待复验" / "软件更新入口03" / "host" / "evidence"
REVIEW = ROOT / "08_验证" / "待复验" / "软件更新入口02" / "review" / "evidence" / "release_chain.json"

import software_update_preflight as PF
import test_software_update_entry01_tool as Z
from arrayreader import software_update as S

T = Z.T
RES = {}


def note(name, fn):
    "ZH: 运行一个预检用例并记录结果。\n\nEN: Run a preflight case and record its result."
    try:
        RES[name] = {"passed": True, "detail": fn() or {}}
    except Exception as exc:
        RES[name] = {"passed": False, "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()}


def test_release_chain_and_target_applicability():
    "ZH: 对照 release_chain 的三个正例和两个兼容性反例；正例材料与目标适用性都通过，反例材料通过但目标不适用且 local/formal 为 false；额外覆盖同版本首发资产不适用、提高门槛时的基线旧端影响与 CLI 目标参数。\n\nEN: Cover the three positives and two compatibility negatives from release_chain: positives pass material and target applicability; negatives pass material but fail target applicability and local/formal readiness; additionally cover incompatible first-release same-version assets, baseline old-client impact when thresholds are raised and CLI target flags."
    with tempfile.TemporaryDirectory(prefix="entry03_pf_") as tmp:
        p = Path(tmp)
        key, trust, passwd = Z._new_key(p, "unit-entry03-only")
        sources = p / "sources.json"
        sources.write_text(json.dumps({"schema": 1, "channels": {"stable": {"url": "https://example.invalid/software/stable.json", "launched": True},
                                                                    "beta": {"url": None, "launched": False}}}), encoding="utf-8")
        cand = p / "candidate"; res = cand / "_internal" / "resources"
        (res / "software" / "trust").mkdir(parents=True, exist_ok=True)
        (cand / "ArrayReader.exe").write_bytes(b"MZ entry03 candidate placeholder")
        (res / "software" / "trust" / "software_production_trust.json").write_bytes(Path(trust).read_bytes())
        (res / "software" / "sources.json").write_bytes(sources.read_bytes())
        def make(ver, seq, previous=None, protocol="1.0-1.0", min_os="10.0", suffix=""):
            "ZH: 用工具生成并签名一个测试清单；仅使用临时密钥与临时文件。\n\nEN: Create and sign a test catalog with the tool using temporary keys/files only."
            st = p / (ver + suffix); st.mkdir(parents=True, exist_ok=True)
            ins, port = Z._release_files(st, ver)
            draft = st / "pending.json"; signed = st / "stable.json"
            kwargs = dict(channel="stable", version=ver, sequence=seq, installer=str(ins), portable=str(port),
                          notes_zh="隔离复验", notes_en="Isolated check", expires_days=30, protocol_range=protocol, min_os=min_os)
            if previous is None:
                T.prepare_draft(draft, initial=True, **kwargs)
            else:
                T.prepare_draft(draft, previous=str(previous), trust_file=str(trust), **kwargs)
            Z._sign(draft, key, trust, signed, passwd)
            return signed, ins, port
        def evaluate(case):
            "ZH: 运行预检并同时记录真实客户端 evaluate 的安装版/便携版决策。\n\nEN: Run preflight and record real client evaluate decisions for installer/portable."
            sig, ins, port, target_ver, target_protocol, target_os = case
            env = json.loads(Path(sig).read_text(encoding="utf-8"))
            _pb, doc = S.verify_software_envelope(env, S.load_software_trust(trust))
            ver = doc["items"][0]["version"]
            bi_path = res / "build_info.json"
            bi_path.write_text(json.dumps({"schema": 1, "product": "ArrayReader", "version": ver,
                                           "protocol": str(target_protocol).split("-")[0]}), encoding="utf-8")
            rep = PF.preflight(trust_path=trust, sources_path=sources, catalog_path=sig, channel="stable", expected_version=ver,
                               current_version=target_ver, target_protocol=target_protocol, target_os_version=target_os,
                               candidate_dir=cand, installer_path=ins, portable_path=port)
            out = {"target_client": rep["target_client"], "seq": doc.get("sequence"), "version": ver,
                   "material_ready": rep["material_ready"], "target_applicability_ready": rep["target_applicability_ready"],
                   "local_ready": rep["local_ready"], "formal_online_ready": rep["formal_online_ready"],
                   "online_live_verified": rep["online_live_verified"], "error_codes": rep["error_codes"],
                   "material_error_codes": rep["material_error_codes"], "target_error_codes": rep["target_error_codes"],
                   "target_requirement_change": rep["target_requirement_change"],
                   "target_forms": rep["target_applicability"]["forms"]}
            for form, asset_path in (("installer", ins), ("portable", port)):
                dec = S.evaluate(doc, current_version=target_ver, channel="stable",
                                 pinfo={"os": "Windows", "arch": "x64", "os_version": target_os, "install_form": form},
                                 protocol=target_protocol, now_utc=datetime.fromtimestamp(__import__("time").time(), tz=timezone.utc))
                out[form] = {"state": dec.get("state"), "reason": dec.get("reason"),
                             "asset": (dec.get("target") or {}).get("_asset", {}).get("filename"),
                             "asset_state": dec.get("asset_state")}
            return out
        first = make("1.2.2", 1)
        nextcase = make("1.2.3", 2, previous=first[0])
        renewed_draft = nextcase[0].parent / "renew-pending.json"
        renewed_sig = nextcase[0].parent / "renewed.json"
        T.renew_draft(nextcase[0], trust, renewed_draft, installer=nextcase[1], portable=nextcase[2], expires_days=210)
        Z._sign(renewed_draft, key, trust, renewed_sig, passwd)
        proto_case = make("1.2.3", 2, previous=first[0], protocol="2.0-2.0", suffix="-proto")
        os_case = make("1.2.3", 2, previous=first[0], protocol="1.0-1.0", min_os="99.0", suffix="-os")
        first_bad = make("1.2.2", 1, protocol="2.0-2.0", suffix="-firstbad")
        target_ver = "1.2.2"
        first_rep = evaluate((first[0], first[1], first[2], target_ver, "1.0", "10.0.22631"))
        next_rep = evaluate((nextcase[0], nextcase[1], nextcase[2], target_ver, "1.0", "10.0.22631"))
        renew_rep = evaluate((renewed_sig, nextcase[1], nextcase[2], target_ver, "1.0", "10.0.22631"))
        proto_rep = evaluate((proto_case[0], proto_case[1], proto_case[2], target_ver, "1.0", "10.0.22631"))
        os_rep = evaluate((os_case[0], os_case[1], os_case[2], target_ver, "1.0", "10.0.22631"))
        first_bad_rep = evaluate((first_bad[0], first_bad[1], first_bad[2], target_ver, "1.0", "10.0.22631"))
        raised_proto = evaluate((proto_case[0], proto_case[1], proto_case[2], target_ver, "2.0", "10.0.22631"))
        raised_os = evaluate((os_case[0], os_case[1], os_case[2], target_ver, "1.0", "99.0"))
        # ZH: 三个正例的客户端行为与本地预检必须一致。
        # EN: Client behavior and local preflight must agree for all three positive cases.
        for rep in (first_rep, next_rep, renew_rep):
            assert rep["material_ready"] is True and rep["target_applicability_ready"] is True, rep
            assert rep["local_ready"] is True and rep["formal_online_ready"] is True and rep["online_live_verified"] is False, rep
            assert rep["material_error_codes"] == [] and rep["target_error_codes"] == [], rep
        assert first_rep["installer"]["state"] == "up_to_date" and first_rep["portable"]["state"] == "up_to_date"
        assert first_rep["target_forms"]["installer"]["asset_compatible"] is True and first_rep["target_forms"]["portable"]["asset_compatible"] is True
        assert next_rep["installer"]["state"] == "update_available" and next_rep["installer"]["asset"] == "ArrayReader-1.2.3-win-x64-setup.exe"
        assert next_rep["portable"]["state"] == "update_available" and next_rep["portable"]["asset"] == "ArrayReader-1.2.3-win-x64.zip"
        assert renew_rep["seq"] == 3 and renew_rep["installer"]["state"] == "update_available" and renew_rep["portable"]["state"] == "update_available"
        # ZH: 两个兼容性反例：材料仍一致，但声明目标不能收到；不得再声称升级就绪。
        # EN: Two compatibility counterexamples: material is still consistent but the declared target cannot receive it; never claim upgrade readiness.
        for rep, reason in ((proto_rep, "protocol_range"), (os_rep, "min_os")):
            assert rep["material_ready"] is True, rep
            assert rep["target_applicability_ready"] is False and rep["local_ready"] is False and rep["formal_online_ready"] is False, rep
            assert rep["online_live_verified"] is False
            assert rep["installer"]["state"] == "up_to_date" and rep["installer"]["reason"] == "no_platform_asset", rep
            assert rep["portable"]["state"] == "up_to_date" and rep["portable"]["reason"] == "no_platform_asset", rep
            assert rep["target_forms"]["installer"]["asset_compatible"] is False and rep["target_forms"]["installer"]["asset_reason"] == reason, rep
            assert rep["target_forms"]["portable"]["asset_compatible"] is False and rep["target_forms"]["portable"]["asset_reason"] == reason, rep
            for code in ("target_installer_not_offered", "target_portable_not_offered", "target_installer_asset_incompatible", "target_portable_asset_incompatible"):
                assert code in rep["target_error_codes"], (reason, code, rep["target_error_codes"])
        # ZH: 首发当前版本等于清单版本时，客户端 up_to_date 正确，但协议不适用的资产仍必须被预检拒绝。
        # EN: On first release when current version equals catalog version, up_to_date is correct, yet an inapplicable asset must still be rejected by preflight.
        assert first_bad_rep["material_ready"] is True and first_bad_rep["target_applicability_ready"] is False and first_bad_rep["formal_online_ready"] is False, first_bad_rep
        assert first_bad_rep["installer"]["state"] == "up_to_date" and first_bad_rep["installer"]["reason"] == "", first_bad_rep
        assert first_bad_rep["target_forms"]["installer"]["asset_compatible"] is False and first_bad_rep["target_forms"]["installer"]["asset_reason"] == "protocol_range"
        # ZH: 明确提高目标协议/系统后，应按声明目标通过，同时列出项目基线旧客户端无法接收的影响。
        # EN: Explicitly raising target protocol/OS passes for the declared target while reporting that project-baseline old clients cannot receive it.
        for rep in (raised_proto, raised_os):
            assert rep["material_ready"] is True and rep["target_applicability_ready"] is True and rep["local_ready"] is True and rep["formal_online_ready"] is True, rep
            change = rep["target_requirement_change"]
            assert change["changed"] is True and change["baseline_clients_still_supported"] is False, change
            assert change["baseline_client_results"]["installer"]["applicable"] is False, change
            assert change["baseline_client_results"]["portable"]["applicable"] is False, change
            assert "manual upgrade" in change["old_client_impact"].lower(), change
        # ZH: CLI 目标参数必须进入报告，且开发模式仍可运行、不宣称上线。
        # EN: CLI target flags must appear in the report; development mode remains runnable and never claims live.
        env = dict(__import__("os").environ); env["PYTHONIOENCODING"] = "utf-8"
        cli = subprocess.run([sys.executable, "-B", str(SRC / "tools" / "software_update_preflight.py"), "--mode", "development",
                              "--target-version", "1.2.2", "--target-protocol", "2.0", "--target-os-version", "99.0"],
                             cwd=str(SRC), capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=120)
        assert cli.returncode == 0, cli.stderr[-800:]
        cli_doc = json.loads(cli.stdout)
        assert cli_doc["target_client"] == {"version": "1.2.2", "protocol": "2.0", "os": "Windows", "arch": "x64", "os_version": "99.0"}, cli_doc["target_client"]
        assert cli_doc["target_requirement_change"]["changed"] is True and cli_doc["online_live_verified"] is False
        results = {"first_same_version": first_rep, "next_release": next_rep, "renewed": renew_rep,
                   "protocol_2_only": proto_rep, "requires_future_os": os_rep,
                   "first_same_version_incompatible_protocol": first_bad_rep,
                   "raised_target_protocol": raised_proto, "raised_target_os": raised_os,
                   "cli_target_flags": {"target_client": cli_doc["target_client"], "mode": cli_doc["mode"],
                                        "local_ready": cli_doc["local_ready"], "online_live_verified": cli_doc["online_live_verified"]}}
        (OUT / "release_chain_result.json").write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
        before = {}
        try:
            old = json.loads(REVIEW.read_text(encoding="utf-8"))
            for k in ("first_same_version", "next_release", "renewed", "protocol_2_only", "requires_future_os"):
                if k in old:
                    before[k] = {"formal_online_ready": old[k].get("formal_online_ready"), "code": old[k].get("code"),
                                 "installer": old[k].get("installer"), "portable": old[k].get("portable")}
        except Exception:
            before = {}
        (OUT / "release_chain_compare.json").write_text(json.dumps({"review_before": before, "new_after": {
            k: {kk: results[k][kk] for kk in ("version", "material_ready", "target_applicability_ready", "local_ready", "formal_online_ready",
                                              "error_codes", "installer", "portable")} for k in ("first_same_version", "next_release", "renewed",
                                                                                                   "protocol_2_only", "requires_future_os")}}, ensure_ascii=False, indent=1), encoding="utf-8")
        return {"positives_ready": 3, "compatibility_negatives_rejected": 2, "first_same_version_asset_negative_rejected": True,
                "raised_targets_accepted_with_old_client_impact": True, "cli_target_flags": True,
                "before_after_file": "release_chain_compare.json"}


def main():
    "ZH: 运行 03 预检用例并写出结果。\n\nEN: Run entry03 preflight cases and write the result."
    OUT.mkdir(parents=True, exist_ok=True)
    note("release_chain_and_target_applicability", test_release_chain_and_target_applicability)
    ok = all(v["passed"] for v in RES.values())
    out = {"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES), "results": RES}
    (OUT / "software_update_entry03_preflight_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"], "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
