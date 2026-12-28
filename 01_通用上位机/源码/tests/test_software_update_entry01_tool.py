"""ZH: 软件更新入口01 维护者工具回归：加密密钥、导出指纹、待签/签名、独立验签、续签、换钥合并、预检与 Windows 入口。
EN: Software update entry 01 maintainer-tool regression: encrypted keys, fingerprint export, pending/sign, independent verify, renewal, trust merge, preflight and Windows launcher.
"""
from __future__ import annotations

import base64
import hashlib
import importlib.util
import json
import os
import secrets
import subprocess
import sys
import tempfile
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
sys.path.insert(0, str(SRC)); sys.path.insert(0, str(SRC / "tools")); sys.path.insert(0, str(HERE))
OUT = ROOT / "08_验证" / "待复验" / "软件更新入口01" / "host" / "evidence"
TOOL_DIR = ROOT / "12_软件更新分发"
TOOL_FILE = TOOL_DIR / "tools" / "software_release.py"

from arrayreader import firmware as F
from arrayreader import software_update as S
from arrayreader import firmware_service as FS

spec = importlib.util.spec_from_file_location("software_release_tool", TOOL_FILE)
T = importlib.util.module_from_spec(spec); spec.loader.exec_module(T)
RES = {}


def note(name, fn):
    "ZH: 运行一个工具用例并记录结果。\n\nEN: Run one tool case and record its result."
    try:
        RES[name] = {"passed": True, "detail": fn() or {}}
    except Exception as exc:
        RES[name] = {"passed": False, "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()}


def _release_files(folder, version):
    "ZH: 在暂存目录写两个最终文件；仅测试用假字节，不是发布包。\n\nEN: Write two final files to a staging folder; test-only dummy bytes, not a release package."
    folder = Path(folder); folder.mkdir(parents=True, exist_ok=True)
    inst = folder / ("ArrayReader-%s-win-x64-setup.exe" % version)
    port = folder / ("ArrayReader-%s-win-x64.zip" % version)
    for p, tag in ((inst, "installer"), (port, "portable")):
        p.write_bytes(("test-only final %s %s\n" % (version, tag)).encode("utf-8"))
    return inst, port


def _new_key(tmp, name, env="production"):
    "ZH: 临时生成加密密钥/公钥，口令只存在于本函数局部变量。\n\nEN: Create a temporary encrypted key/public trust; the random passphrase exists only in local variables."
    key_file = Path(tmp) / (name + ".key.json"); trust = Path(tmp) / (name + ".trust.json")
    passphrase = secrets.token_urlsafe(24)
    T.generate_keypair(key_file, trust, key_id="software-" + name, environment=env, passphrase_provider=lambda: passphrase)
    return key_file, trust, passphrase


def _sign(draft, key_file, trust_file, out, passphrase):
    "ZH: 以固定确认回调调用工具签名函数（口令只在内存）。\n\nEN: Call the tool signing function with a confirming callback (passphrase in memory only)."
    return T.sign_draft(draft, key_file, trust_file, out, passphrase_provider=lambda: passphrase, confirm_provider=lambda p: True)


def test_key_export_backup_safety():
    "ZH: 私钥加密、拒绝明文/命令行口令/仓库与同步目录、拒绝覆盖；导出公钥指纹可验证；备份可做口令验签。\n\nEN: Encrypted private key, refuse plaintext/CLI passphrase/repo+sync locations/overwrite; exported public fingerprint verifies; backup works for keycheck."
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp)
        key_file, trust_file, passphrase = _new_key(tmp, "key-a", env="test")
        key_text = key_file.read_text(encoding="utf-8")
        assert "BEGIN ENCRYPTED PRIVATE KEY" in key_text and "BEGIN PRIVATE KEY" not in key_text
        assert passphrase not in key_text and passphrase not in trust_file.read_text(encoding="utf-8")
        key_doc = json.loads(key_text)
        assert key_doc["purpose"] == "software" and key_doc["environment"] == "test" and key_doc["algorithm"] == "Ed25519"
        pub = base64.b64decode(key_doc["public_b64"])
        assert key_doc["fingerprint_sha256"] == hashlib.sha256(pub).hexdigest()
        trust = S.load_software_trust(trust_file, environment="test")
        assert trust["purpose"] == "software" and trust["keys"][key_doc["key_id"]] == pub
        try:
            F.load_trust(trust_file)
            raise AssertionError("firmware loader accepted software trust")
        except F.TrustError as exc:
            assert exc.code == "wrong_purpose", exc.code
        try:
            T.generate_keypair(key_file, p / "other.json", passphrase_provider=lambda: "A-different-long-passphrase")
            raise AssertionError("overwrite accepted")
        except T.ReleaseError as exc:
            assert exc.code == "exists"
        try:
            T.generate_keypair(SRC / "forbidden-test-key.json", p / "forbidden.json", passphrase_provider=lambda: "A-different-long-passphrase")
            raise AssertionError("repository key path accepted")
        except T.ReleaseError as exc:
            assert exc.code == "unsafe_key_location"
        assert not (SRC / "forbidden-test-key.json").exists()
        assert T._key_location_forbidden(p / "OneDrive" / "x.json") and T._key_location_forbidden(p / "Dropbox" / "x.json")
        exported = T.export_public(key_file, p / "exported.trust.json")
        assert exported["fingerprint_sha256"] == key_doc["fingerprint_sha256"]
        assert S.load_software_trust(p / "exported.trust.json", environment="test")["keys"][key_doc["key_id"]] == pub
        assert T.keycheck(key_file, trust_file, passphrase_provider=lambda: passphrase)["ok"] is True
        try:
            T.keycheck(key_file, trust_file, passphrase_provider=lambda: "wrong-passphrase")
            raise AssertionError("wrong passphrase accepted")
        except T.ReleaseError as exc:
            assert exc.code == "bad_passphrase"
        backup = T.backup_key(key_file, trust_file, p / "offline-backup")
        assert Path(backup["backup_key"]).read_text(encoding="utf-8") == key_text and Path(backup["backup_trust"]).is_file()
        try:
            T.backup_key(key_file, trust_file, p / "offline-backup")
            raise AssertionError("backup overwrite accepted")
        except T.ReleaseError as exc:
            assert exc.code == "exists"
        return {"encrypted_pkcs8": True, "no_plaintext_or_passphrase_in_files": True, "fingerprint_matches": True,
                "repo_and_sync_paths_refused": True, "overwrite_refused": True, "keycheck_ok": True, "backup_ok": True}


def test_prepare_sign_verify_renew_rotation_preflight():
    "ZH: 完整演练：待签重算哈希→签名前篡改拒绝→签名后公开复验→到期预警→同版本续签序号+1→换钥合并→上线预检。\n\nEN: Full drill: pending rehash, tamper-before-sign rejected, public post-verify, expiry warning, same-version renewal sequence+1, trust merge, go-live preflight."
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp)
        key1, trust1, pass1 = _new_key(p, "key-one", env="production")
        key2, trust2, pass2 = _new_key(p, "key-two", env="production")
        stage = p / "release-1.2.2"
        inst1, port1 = _release_files(stage, "1.2.2")
        draft1 = stage / "pending-stable-1.2.2.json"
        prep = T.prepare_draft(draft1, channel="stable", version="1.2.2", sequence=1, installer=str(inst1), portable=str(port1),
                               notes_zh="中文测试说明", notes_en="English test notes", expires_days=60, environment="production", initial=True)
        draft_text = draft1.read_text(encoding="utf-8")
        assert str(p) not in draft_text and "C:\\" not in draft_text and "private" not in draft_text.lower()
        preview = T.preview_draft(draft1)
        for needle in ("1.2.2", "stable", "Sequence: 1", "host-v1.2.2", "ArrayReader-1.2.2-win-x64-setup.exe",
                       "SHA-256", "中文测试说明", "English test notes"):
            assert needle in preview["preview"], needle
        original = inst1.read_bytes()
        inst1.write_bytes(original + b"tampered")
        try:
            T.preview_draft(draft1)
            raise AssertionError("tampered final file accepted by preview")
        except T.ReleaseError as exc:
            assert exc.code == "asset_changed", exc.code
        inst1.write_bytes(original)
        try:
            T.sign_draft(draft1, key1, trust1, stage / "cancelled.json", passphrase_provider=lambda: pass1, confirm_provider=lambda p: False)
            raise AssertionError("unconfirmed signing accepted")
        except T.ReleaseError as exc:
            assert exc.code == "not_confirmed" and not (stage / "cancelled.json").exists()
        signed1 = stage / "stable.json"
        report = _sign(draft1, key1, trust1, signed1, pass1)
        assert report["post_sign_verified"] and report["version"] == "1.2.2" and report["sequence"] == 1
        signed_text = signed1.read_text(encoding="utf-8")
        assert "PRIVATE KEY" not in signed_text and pass1 not in signed_text and str(p) not in signed_text
        env1 = json.loads(signed_text)
        assert env1["kind"] == "software" and env1["environment"] == "production" and env1["key_id"] == "software-key-one"
        _pb, payload1 = S.verify_software_envelope(env1, S.load_software_trust(trust1))
        S.validate_software_catalog(payload1, expected_channel="stable")
        now = datetime.now(timezone.utc)
        for pinfo, fname in (({"os": "Windows", "arch": "x64", "os_version": "10.0.22631", "install_form": "installer"},
                              "ArrayReader-1.2.2-win-x64-setup.exe"),
                             ({"os": "Windows", "arch": "x64", "os_version": "10.0.22631", "install_form": "portable"},
                              "ArrayReader-1.2.2-win-x64.zip")):
            dec = S.evaluate(payload1, current_version="1.2.1", channel="stable", pinfo=pinfo, protocol="1.0", now_utc=now)
            assert dec["state"] == "update_available" and dec["target"]["_asset"]["filename"] == fname, dec
        v = T.verify_signed(signed1, trust1)
        assert v["ok"] and v["cryptographically_valid"] and not v["expiry_warning"] and 50 <= v["days_left"] <= 60, v
        warn = T.verify_signed(signed1, trust1, now=now + timedelta(days=45))
        assert warn["ok"] and warn["expiry_warning"], warn
        exp = T.verify_signed(signed1, trust1, now=now + timedelta(days=90))
        assert exp["expired"] and not exp["ok"], exp
        try:
            _sign(draft1, key1, trust1, signed1, pass1)
            raise AssertionError("signed catalog overwrite accepted")
        except T.ReleaseError as exc:
            assert exc.code == "exists"
        try:
            T.prepare_draft(stage / "same-seq.json", channel="stable", version="1.2.2", sequence=1, installer=str(inst1), portable=str(port1),
                            notes_zh="x", notes_en="x", previous=signed1, trust_file=trust1)
            raise AssertionError("same sequence with different draft accepted")
        except T.ReleaseError as exc:
            assert exc.code == "sequence_not_increasing", exc.code
        renew_draft = stage / "pending-renew.json"
        T.renew_draft(signed1, trust1, renew_draft, installer=str(inst1), portable=str(port1), expires_days=180)
        rd = json.loads(renew_draft.read_text(encoding="utf-8"))
        assert rd["sequence"] == 2 and rd["version"] == "1.2.2" and [a["sha256"] for a in rd["assets"]] == [a["sha256"] for a in payload1["items"][0]["assets"]]
        signed_renew = stage / "stable-renewed.json"
        rr = _sign(renew_draft, key1, trust1, signed_renew, pass1)
        assert rr["sequence"] == 2 and T.verify_signed(signed_renew, trust1)["ok"]
        # ZH: 旧附件字节改变时续签必须拒绝。 EN: Renewal must reject changed final bytes.
        inst1.write_bytes(original + b"changed")
        try:
            T.renew_draft(signed1, trust1, stage / "pending-bad-renew.json", installer=str(inst1), portable=str(port1))
            raise AssertionError("renewal accepted changed final bytes")
        except T.ReleaseError as exc:
            assert exc.code == "asset_changed"
        inst1.write_bytes(original)
        # ZH: 生成 1.2.3，用新钥签目录；旧钥信任只验证旧目录，合并信任验证过渡。 EN: Build 1.2.3 and sign with new key; old-only trust verifies only the old catalog, merged trust verifies the transition.
        stage3 = p / "release-1.2.3"
        inst3, port3 = _release_files(stage3, "1.2.3")
        merged = p / "merged.trust.json"
        mg = T.merge_trust(trust1, [key2], merged)
        assert len(mg["keys"]) == 2 and S.load_software_trust(merged)["keys"].keys() == {"software-key-one", "software-key-two"}
        assert T.verify_signed(signed1, merged)["ok"]
        draft3 = stage3 / "pending-stable-1.2.3.json"
        T.prepare_draft(draft3, channel="stable", version="1.2.3", sequence=3, installer=str(inst3), portable=str(port3),
                        notes_zh="过渡版本", notes_en="Transition version", previous=signed_renew, trust_file=merged, environment="production")
        signed3 = stage3 / "stable.json"
        r3 = _sign(draft3, key2, merged, signed3, pass2)
        assert r3["key_id"] == "software-key-two" and T.verify_signed(signed3, merged)["ok"]
        try:
            T.verify_signed(signed3, trust1)
            raise AssertionError("old-only trust accepted new-key catalog")
        except T.ReleaseError as exc:
            assert exc.code == "bad_catalog" and "untrusted_key" in str(exc), (exc.code, str(exc))
        # ZH: 同 key_id 不同公钥的合并必须拒绝。 EN: Merge must reject same key_id with different public key.
        key3, trust3, pass3 = _new_key(p, "key-three", env="production")
        conflict = json.loads(Path(key2).read_text(encoding="utf-8"))
        conflict["key_id"] = "software-key-one"
        conflict_file = p / "conflict.key.json"; conflict_file.write_text(json.dumps(conflict), encoding="utf-8")
        try:
            T.merge_trust(trust1, [conflict_file], p / "conflict.trust.json")
            raise AssertionError("conflicting key_id accepted")
        except T.ReleaseError as exc:
            assert exc.code == "key_conflict"
        # ZH: 预检正例使用临时生产形态测试密钥/本地数据，只证明工具流程；不会写入仓库生产信任。 EN: Preflight positive case uses temporary production-shaped test key/data to prove tooling only; never writes repository production trust.
        sources = p / "sources.json"
        sources.write_text(json.dumps({"schema": 1, "channels": {"stable": {"url": "https://example.invalid/stable.json", "launched": True},
                                                                    "beta": {"url": None, "planned_url": "https://example.invalid/beta.json", "launched": False}}}), encoding="utf-8")
        cand = p / "candidate"; (cand / "_internal" / "resources").mkdir(parents=True)
        (cand / "ArrayReader.exe").write_bytes(b"MZ dummy candidate")
        (cand / "_internal" / "resources" / "build_info.json").write_text(json.dumps({"schema": 1, "product": "ArrayReader", "version": "1.2.3"}), encoding="utf-8")
        res = cand / "_internal" / "resources"
        (res / "software" / "trust").mkdir(parents=True)
        (res / "software" / "trust" / "software_production_trust.json").write_bytes(Path(trust2).read_bytes())
        (res / "software" / "sources.json").write_bytes(sources.read_bytes())
        import software_update_preflight as PF
        rep = PF.preflight(trust_path=trust2, sources_path=sources, catalog_path=signed3, channel="stable", expected_version="1.2.3",
                           candidate_dir=cand, installer_path=inst3, portable_path=port3)
        assert rep["formal_online_ready"] is True and rep["local_ready"] is True and rep["ok"] is True, (rep["checks"], rep["errors"])
        assert rep["online_live_verified"] is False and rep["checks"]["catalog_signature_uses_candidate_trust"] is True
        rep_missing = PF.preflight(trust_path=trust2, sources_path=sources, catalog_path=signed3, channel="stable", expected_version="1.2.3")
        assert rep_missing["formal_online_ready"] is False and any("candidate" in e for e in rep_missing["errors"])
        prod = PF.preflight()
        assert prod["formal_online_ready"] is False and prod["checks"]["production_keys_present"] is True and prod["checks"]["official_channel_launched"] is True
        return {"prepare_rehash": True, "tamper_rejected": True, "signed_and_post_verified": True, "no_private_material_in_catalog": True,
                "expiry_warning_day45": True, "expired_day90": True, "overwrite_refused": True, "sequence_enforced": True,
                "renewal_sequence": 2, "renewal_same_bytes": True, "changed_final_renew_rejected": True,
                "rotation_merged_keys": 2, "old_key_catalog_ok_under_merged_trust": True, "new_key_requires_merged_trust": True,
                "key_conflict_rejected": True, "preflight_formal_ready_with_complete_temp_evidence": True,
                "preflight_source_production_not_ready": True}


def test_windows_launcher_and_cli_help():
    "ZH: Windows .cmd 入口与 CLI 帮助可运行；不涉及口令或签名。\n\nEN: Windows .cmd entry and CLI help run; no passphrase or signing involved."
    if os.name != "nt":
        return {"skipped": "not Windows"}
    cmd = TOOL_DIR / "ArrayReader_SoftwareUpdate_Tool.cmd"
    r1 = subprocess.run([str(cmd), "rotation-plan"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    assert r1.returncode == 0 and "Key rotation" in r1.stdout and "Same-version renewal" in r1.stdout, (r1.returncode, r1.stdout[-500:], r1.stderr[-500:])
    r2 = subprocess.run([sys.executable, "-B", str(TOOL_FILE), "--help"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    assert r2.returncode == 0 and "interactive" in r2.stdout and "merge-trust" in r2.stdout
    return {"cmd_rotation_plan": True, "cli_help": True}


def main():
    "ZH: 运行工具用例并写出结果。\n\nEN: Run tool cases and write the result."
    OUT.mkdir(parents=True, exist_ok=True)
    for name, fn in (("key_export_backup_safety", test_key_export_backup_safety),
                     ("prepare_sign_verify_renew_rotation_preflight", test_prepare_sign_verify_renew_rotation_preflight),
                     ("windows_launcher_and_cli_help", test_windows_launcher_and_cli_help)):
        note(name, fn)
    ok = all(v["passed"] for v in RES.values())
    out = {"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES), "results": RES}
    (OUT / "software_update_entry01_tool_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"], "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
