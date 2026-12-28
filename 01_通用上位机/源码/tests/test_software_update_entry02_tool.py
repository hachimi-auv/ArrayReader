"""ZH: 软件更新入口02 工具返修回归：显式首次/上份序号、待签与签名前资产合约、Git/云同步位置、候选预检与错误码、CLI 正式/开发模式。
EN: Software update entry 02 tool rework regression: explicit initial/previous sequence, pending/pre-sign asset contracts, Git/cloud locations, candidate preflight/error codes and formal/development CLI modes.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
sys.path.insert(0, str(SRC)); sys.path.insert(0, str(SRC / "tools")); sys.path.insert(0, str(HERE))
OUT = ROOT / "08_验证" / "待复验" / "软件更新入口02" / "host" / "evidence"

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from arrayreader import firmware as F
import software_update_preflight as PF
import test_software_update_entry01_tool as Z

T = Z.T
RES = {}


def note(name, fn):
    "ZH: 运行一个工具用例并记录结果。\n\nEN: Run one tool case and record its result."
    try:
        RES[name] = {"passed": True, "detail": fn() or {}}
    except Exception as exc:
        RES[name] = {"passed": False, "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()}


def _expect_release_error(code, fn):
    "ZH: 断言工具以指定错误码拒绝，且不写出结果文件。\n\nEN: Assert the tool rejects with the requested error code and writes no result file."
    try:
        fn()
    except T.ReleaseError as exc:
        assert exc.code == code, (exc.code, str(exc), code)
        return exc
    raise AssertionError("expected ReleaseError %s but call succeeded" % code)


def _clone_draft(src, dst, mutate):
    "ZH: 复制待签 JSON 并应用测试变更，模拟被手工篡改的草稿。\n\nEN: Copy a pending JSON draft and apply a test mutation to simulate a hand-edited draft."
    doc = json.loads(Path(src).read_text(encoding="utf-8"))
    mutate(doc)
    Path(dst).write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    return Path(dst)


def _preview_and_sign_reject(draft, key, trust, passwd, out, code):
    "ZH: 预览和签名前复检都拒绝同一错误草稿，且不产生签名文件。\n\nEN: Both preview and pre-sign validation reject the same bad draft and produce no signed file."
    _expect_release_error(code, lambda: T.preview_draft(draft))
    _expect_release_error(code, lambda: T.sign_draft(draft, key, trust, out, passphrase_provider=lambda: passwd,
                                                    confirm_provider=lambda p: False))
    assert not Path(out).exists()


def test_release_sequence_explicit_initial_and_verified_previous():
    "ZH: 后续发版不能省略上份清单；显式 initial 只允许序号1且无上份；同序号、错误信任/篡改上份都拒绝；续签也必须验证上份。\n\nEN: Later releases cannot omit the previous catalog; explicit initial allows only sequence 1 with no previous; same sequence, wrong trust and tampered previous are rejected; renewal also verifies the previous catalog."
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp)
        key, trust, passwd = Z._new_key(p, "seq-one")
        other_key, other_trust, other_pass = Z._new_key(p, "seq-other")
        stage = p / "release"; inst, port = Z._release_files(stage, "1.2.2")
        common = dict(channel="stable", version="1.2.2", notes_zh="中文测试", notes_en="English test", expires_days=30)
        # ZH: 无 initial 且无 previous 的首次发版也必须拒绝，不能自动推断首次。
        # EN: First release without initial and without previous must also be rejected; first-time status is never inferred.
        _expect_release_error("previous_required", lambda: T.prepare_draft(stage / "no-prev.json", sequence=1, installer=str(inst), portable=str(port), **common))
        init_draft = stage / "init.json"
        T.prepare_draft(init_draft, sequence=1, installer=str(inst), portable=str(port), initial=True, **common)
        init_doc = json.loads(init_draft.read_text(encoding="utf-8"))
        assert init_doc["previous"] == {"initial": True} and init_doc["sequence"] == 1
        signed1 = stage / "stable-1.json"; Z._sign(init_draft, key, trust, signed1, passwd)
        _expect_release_error("initial_with_previous", lambda: T.prepare_draft(stage / "init-prev.json", sequence=1, installer=str(inst), portable=str(port),
                                                                               previous=signed1, trust_file=trust, initial=True, **common))
        _expect_release_error("initial_sequence_not_one", lambda: T.prepare_draft(stage / "init-two.json", sequence=2, installer=str(inst), portable=str(port), initial=True, **common))
        _expect_release_error("missing_trust", lambda: T.prepare_draft(stage / "no-trust.json", sequence=2, installer=str(inst), portable=str(port), previous=signed1, **common))
        _expect_release_error("sequence_not_increasing", lambda: T.prepare_draft(stage / "same-seq.json", sequence=1, installer=str(inst), portable=str(port),
                                                                              previous=signed1, trust_file=trust, **common))
        _expect_release_error("previous_required", lambda: T.prepare_draft(stage / "seq-two-no-prev.json", sequence=2, installer=str(inst), portable=str(port), **common))
        _expect_release_error("untrusted_key", lambda: T.prepare_draft(stage / "wrong-trust.json", sequence=2, installer=str(inst), portable=str(port),
                                                                     previous=signed1, trust_file=other_trust, **common))
        bad_prev = stage / "tampered-previous.json"
        env = json.loads(signed1.read_text(encoding="utf-8"))
        raw = bytearray(base64.b64decode(env["sig_b64"])); raw[0] ^= 1; env["sig_b64"] = base64.b64encode(bytes(raw)).decode("ascii")
        bad_prev.write_text(json.dumps(env, ensure_ascii=False), encoding="utf-8")
        _expect_release_error("bad_signature", lambda: T.prepare_draft(stage / "tampered-prev.json", sequence=2, installer=str(inst), portable=str(port),
                                                                     previous=bad_prev, trust_file=trust, **common))
        _expect_release_error("bad_signature", lambda: T.renew_draft(bad_prev, trust, stage / "tampered-renew.json", installer=str(inst), portable=str(port)))
        draft2 = stage / "pending-seq2.json"
        T.prepare_draft(draft2, sequence=2, installer=str(inst), portable=str(port), previous=signed1, trust_file=trust, **common)
        doc2 = json.loads(draft2.read_text(encoding="utf-8"))
        assert doc2["sequence"] == 2 and doc2["previous"]["sequence"] == 1
        assert doc2["previous"]["sha256"] == hashlib.sha256(signed1.read_bytes()).hexdigest()
        # ZH: 手改草稿丢弃 previous 或把 initial 记录改成序号2，预览/签名前同样拒绝。
        # EN: Dropping previous from a hand-edited draft or making an initial record sequence 2 is likewise rejected in preview/pre-sign.
        _expect_release_error("previous_required", lambda: T.preview_draft(_clone_draft(draft2, stage / "dropped-previous.json", lambda d: d.pop("previous", None))))
        _expect_release_error("initial_sequence_not_one", lambda: T.preview_draft(_clone_draft(init_draft, stage / "initial-seq2.json", lambda d: d.update({"sequence": 2}))))
        Z._sign(draft2, key, trust, stage / "stable-2.json", passwd)
        return {"initial_requires_explicit_flag": True, "initial_only_sequence_1": True, "initial_forbids_previous": True,
                "subsequent_requires_previous_and_trust": True, "same_sequence_rejected": True, "wrong_trust_previous_rejected": True,
                "tampered_previous_rejected": True, "renew_tampered_previous_rejected": True, "valid_previous_sequence_2": True}


def test_asset_contract_rejects_before_sign_and_independent_preflight():
    "ZH: 待签生成、预览、签名前复检、独立预检分别拒绝 EXE/ZIP 填反、后缀错误、错标签/仓库但含版本、重复/缺少形态、同一文件重复；正例两形态正确选包。\n\nEN: Draft generation, preview, pre-sign validation and independent preflight each reject EXE/ZIP swaps, wrong suffixes, wrong tag/repo with version in filename, duplicate/missing forms and same-file reuse; valid samples select each form correctly."
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp)
        key, trust, passwd = Z._new_key(p, "asset-contract")
        stage = p / "release"; inst, port = Z._release_files(stage, "1.2.2")
        inst_bytes, port_bytes = inst.read_bytes(), port.read_bytes()
        common = dict(channel="stable", version="1.2.2", notes_zh="中文测试", notes_en="English test", expires_days=30, initial=True)
        base_args = dict(sequence=1, installer=str(inst), portable=str(port), **common)
        # ZH: 生成阶段（待签草稿）逐项拒绝。
        # EN: Generation stage (pending draft) rejects each invalid combination.
        _expect_release_error("bad_asset_filename", lambda: T.prepare_draft(stage / "swapped.json", sequence=1, installer=str(port), portable=str(inst), **common))
        bad_suffix = stage / "ArrayReader-1.2.2-win-x64-setup.exe.bak"; bad_suffix.write_bytes(b"wrong suffix installer")
        _expect_release_error("bad_asset_filename", lambda: T.prepare_draft(stage / "bad-suffix.json", sequence=1, installer=str(bad_suffix), portable=str(port), **common))
        _expect_release_error("bad_asset_url", lambda: T.prepare_draft(stage / "bad-tag.json", sequence=1, installer=str(inst), portable=str(port),
                                                                      installer_url="https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.2.1/" + inst.name, **common))
        _expect_release_error("bad_asset_url", lambda: T.prepare_draft(stage / "bad-repo.json", sequence=1, installer=str(inst), portable=str(port),
                                                                      installer_url="https://github.com/someone-else/ArrayReader/releases/download/host-v1.2.2/" + inst.name, **common))
        _expect_release_error("duplicate_asset_file", lambda: T.prepare_draft(stage / "same-path.json", sequence=1, installer=str(inst), portable=str(inst), **common))
        _expect_release_error("missing_asset", lambda: T.prepare_draft(stage / "missing-form.json", sequence=1, installer=str(inst), portable="", **common))
        port.write_bytes(inst_bytes)
        _expect_release_error("duplicate_asset_file", lambda: T.prepare_draft(stage / "same-content.json", sequence=1, installer=str(inst), portable=str(port), **common))
        port.write_bytes(port_bytes)
        good_draft = stage / "good.json"; T.prepare_draft(good_draft, **base_args)
        signed = stage / "signed.json"; Z._sign(good_draft, key, trust, signed, passwd)
        # ZH: 篡改草稿在预览和签名前复检均被拒绝；签名输出不得产生。
        # EN: Tampered drafts are rejected in preview and pre-sign validation; no signed output may appear.
        bad_suffix_asset = stage / "ArrayReader-1.2.2-win-x64-setup.exe.bak"; bad_suffix_asset.write_bytes(inst_bytes)
        def wrong_suffix(doc):
            a = next(x for x in doc["assets"] if x["install_form"] == "installer")
            a["file"] = bad_suffix_asset.name; a["filename"] = bad_suffix_asset.name
        _preview_and_sign_reject(_clone_draft(good_draft, stage / "preview-bad-suffix.json", wrong_suffix), key, trust, passwd, stage / "preview-bad-suffix-signed.json", "bad_asset_filename")
        def wrong_format(doc):
            next(x for x in doc["assets"] if x["install_form"] == "installer")["format"] = "zip-portable"
        _preview_and_sign_reject(_clone_draft(good_draft, stage / "preview-bad-format.json", wrong_format), key, trust, passwd, stage / "preview-bad-format-signed.json", "bad_asset_format")
        def wrong_tag(doc):
            a = next(x for x in doc["assets"] if x["install_form"] == "installer")
            a["url"] = "https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.2.1/" + a["filename"]
        _preview_and_sign_reject(_clone_draft(good_draft, stage / "preview-bad-tag.json", wrong_tag), key, trust, passwd, stage / "preview-bad-tag-signed.json", "bad_asset_url")
        def wrong_repo(doc):
            a = next(x for x in doc["assets"] if x["install_form"] == "portable")
            a["url"] = "https://github.com/someone-else/ArrayReader/releases/download/host-v1.2.2/" + a["filename"]
        _preview_and_sign_reject(_clone_draft(good_draft, stage / "preview-bad-repo.json", wrong_repo), key, trust, passwd, stage / "preview-bad-repo-signed.json", "bad_asset_url")
        def missing_form(doc):
            doc["assets"] = [x for x in doc["assets"] if x["install_form"] == "installer"]
        _preview_and_sign_reject(_clone_draft(good_draft, stage / "preview-missing-form.json", missing_form), key, trust, passwd, stage / "preview-missing-form-signed.json", "bad_asset_forms")
        dup_file = stage / "ArrayReader-1.2.2-win-x64-portable-copy.zip"; dup_file.write_bytes(b"second portable form bytes")
        def duplicate_form(doc):
            a = next(x for x in doc["assets"] if x["install_form"] == "portable")
            extra = dict(a); extra.update({"file": dup_file.name, "filename": dup_file.name, "bytes": len(dup_file.read_bytes()), "sha256": hashlib.sha256(dup_file.read_bytes()).hexdigest(),
                                           "url": "https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.2.2/" + dup_file.name})
            doc["assets"].append(extra)
        _preview_and_sign_reject(_clone_draft(good_draft, stage / "preview-dup-form.json", duplicate_form), key, trust, passwd, stage / "preview-dup-form-signed.json", "bad_asset_forms")
        def same_file(doc):
            a0 = next(x for x in doc["assets"] if x["install_form"] == "installer"); a1 = next(x for x in doc["assets"] if x["install_form"] == "portable")
            a1["file"] = a0["file"]; a1["filename"] = a0["filename"]; a1["bytes"] = a0["bytes"]; a1["sha256"] = a0["sha256"]
        _preview_and_sign_reject(_clone_draft(good_draft, stage / "preview-same-file.json", same_file), key, trust, passwd, stage / "preview-same-file-signed.json", "duplicate_asset_file")
        def swapped_assets(doc):
            a0 = next(x for x in doc["assets"] if x["install_form"] == "installer"); a1 = next(x for x in doc["assets"] if x["install_form"] == "portable")
            for field in ("file", "filename", "bytes", "sha256"):
                a0[field], a1[field] = a1[field], a0[field]
        _preview_and_sign_reject(_clone_draft(good_draft, stage / "preview-swapped.json", swapped_assets), key, trust, passwd, stage / "preview-swapped-signed.json", "bad_asset_filename")
        # ZH: 客户端安装版/便携版各选正确文件（正例已签目录）。
        # EN: Installer and portable clients each select the correct file from the valid signed catalog.
        from arrayreader import software_update as S
        trust_loaded = S.load_software_trust(trust)
        _pb, payload = S.verify_software_envelope(json.loads(signed.read_text(encoding="utf-8")), trust_loaded)
        picked = {}
        for form in ("installer", "portable"):
            dec = S.evaluate(payload, current_version="1.2.1", channel="stable", pinfo={"os": "Windows", "arch": "x64", "os_version": "10.0.22631", "install_form": form}, protocol="1.0")
            picked[form] = dec["target"]["_asset"]["filename"]
        assert picked == {"installer": inst.name, "portable": port.name}, picked
        # ZH: 独立预检用直接签名的错误目录，绕过待签工具，验证预检自身也拒绝。
        # EN: Independent preflight uses directly signed bad catalogs, bypassing the draft tool, proving preflight rejects on its own.
        priv = Ed25519PrivateKey.generate(); pub = priv.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        key_id = "entry02-preflight"; now = datetime.now(timezone.utc)
        trust_doc = {"schema": 1, "environment": "production", "purpose": "software",
                     "keys": [{"key_id": key_id, "public_b64": base64.b64encode(pub).decode("ascii"), "fingerprint_sha256": hashlib.sha256(pub).hexdigest()}]}
        sources_doc = {"schema": 1, "channels": {"stable": {"url": "https://updates.example.invalid/software/stable.json", "launched": True},
                                                "beta": {"url": None, "planned_url": "https://updates.example.invalid/software/beta.json", "launched": False}}}
        def asset_for(path, form):
            data = path.read_bytes(); fmt = "exe-installer" if form == "installer" else "zip-portable"
            return {"filename": path.name, "url": "https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.2.2/" + path.name,
                    "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(), "format": fmt, "os": "Windows", "arch": "x64",
                    "install_form": form, "min_os": "10.0", "protocol_range": "1.0-1.0"}
        def payload_for(a0=None, a1=None):
            assets = [a0 or asset_for(inst, "installer"), a1 or asset_for(port, "portable")]
            return {"schema": 1, "kind": "software", "channel": "stable", "sequence": 1,
                    "issued_at": (now - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "expires_at": (now + timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "items": [{"id": "arrayreader", "version": "1.2.2", "channel": "stable", "status": "published",
                               "notes": {"zh-CN": "预检测试", "en-US": "Preflight test"}, "assets": assets}], "revoked": []}
        def sign_payload(payload, name):
            env = F.make_envelope("software", "production", key_id, payload, priv)
            path = p / (name + ".json"); path.write_text(json.dumps(env, ensure_ascii=False), encoding="utf-8"); return path
        approved_trust = p / "approved.trust.json"; approved_trust.write_text(json.dumps(trust_doc, ensure_ascii=False), encoding="utf-8")
        approved_sources = p / "approved.sources.json"; approved_sources.write_text(json.dumps(sources_doc, ensure_ascii=False), encoding="utf-8")
        def make_candidate(name):
            cd = p / ("cand_" + name); res = cd / "_internal" / "resources"
            (res / "software" / "trust").mkdir(parents=True, exist_ok=True)
            (cd / "ArrayReader.exe").write_bytes(b"MZ entry02 candidate")
            (res / "build_info.json").write_text(json.dumps({"schema": 1, "product": "ArrayReader", "version": "1.2.2"}), encoding="utf-8")
            (res / "software" / "trust" / "software_production_trust.json").write_text(json.dumps(trust_doc, ensure_ascii=False), encoding="utf-8")
            (res / "software" / "sources.json").write_text(json.dumps(sources_doc, ensure_ascii=False), encoding="utf-8")
            return cd
        def flight(catalog, cand, i=inst, z=port):
            return PF.preflight(trust_path=approved_trust, sources_path=approved_sources, catalog_path=catalog, channel="stable",
                                expected_version="1.2.2", current_version="1.2.1", candidate_dir=cand, installer_path=i, portable_path=z)
        good_cat = sign_payload(payload_for(), "good-catalog"); good_cand = make_candidate("good")
        rep = flight(good_cat, good_cand)
        assert rep["local_ready"] is True and rep["formal_online_ready"] is True and rep["ok"] is True and not rep["errors"], rep["errors"]
        assert rep["online_live_verified"] is False and rep["checks"]["catalog_signature_uses_candidate_trust"] is True
        assert rep["candidate_fingerprints_sha256"] == rep["approved_fingerprints_sha256"]
        assert rep["catalog_asset_forms"] == {"installer": 1, "portable": 1}
        (OUT / "preflight_candidate_positive.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
        negative_reports = []
        # ZH: 预检的每个独立反例。
        # EN: Each independent preflight negative case.
        def contract_case(name, payload, code, cand=None, i=inst, z=port):
            cat = sign_payload(payload, "cat-" + name); c = cand if cand is not None else make_candidate(name)
            r = flight(cat, c, i=i, z=z)
            assert r["local_ready"] is False and r["formal_online_ready"] is False and r["ok"] is False, (name, r["errors"])
            assert code in r["error_codes"], (name, code, r["error_codes"])
            negative_reports.append({"stage": "preflight_asset", "case": name, "required_code": code, "error_codes": r["error_codes"], "errors": r["errors"]})
            return r
        base = payload_for()
        swapped0 = dict(base["items"][0]["assets"][1], install_form="installer"); swapped1 = dict(base["items"][0]["assets"][0], install_form="portable")
        r = contract_case("exe_zip_swapped", payload_for(swapped0, swapped1), "catalog_asset_filename")
        assert r["catalog_asset_forms"] == {"installer": 1, "portable": 1}
        wrong_suffix = dict(base["items"][0]["assets"][0]); wrong_suffix.update({"filename": "ArrayReader-1.2.2-win-x64-setup.exe.bak", "url": "https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.2.2/ArrayReader-1.2.2-win-x64-setup.exe.bak"})
        contract_case("wrong_suffix", payload_for(wrong_suffix), "catalog_asset_filename")
        wrong_tag = dict(base["items"][0]["assets"][0]); wrong_tag["url"] = "https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.2.1/" + wrong_tag["filename"]
        contract_case("wrong_tag", payload_for(wrong_tag), "catalog_asset_url")
        wrong_repo = dict(base["items"][0]["assets"][1]); wrong_repo["url"] = "https://github.com/someone/ArrayReader/releases/download/host-v1.2.2/" + wrong_repo["filename"]
        contract_case("wrong_repo", payload_for(a1=wrong_repo), "catalog_asset_url")
        missing = dict(base); missing["items"] = [dict(base["items"][0], assets=[base["items"][0]["assets"][0]])]
        contract_case("missing_form", missing, "catalog_asset_forms")
        dup_path = stage / "ArrayReader-1.2.2-win-x64-installer-copy.exe"; dup_path.write_bytes(b"another installer form bytes")
        dup_asset = dict(base["items"][0]["assets"][0]); dup_asset.update({"filename": dup_path.name, "url": "https://github.com/hachimi-auv/ArrayReader/releases/download/host-v1.2.2/" + dup_path.name,
                                                                          "bytes": len(dup_path.read_bytes()), "sha256": hashlib.sha256(dup_path.read_bytes()).hexdigest()})
        duplicate = dict(base); duplicate["items"] = [dict(base["items"][0], assets=base["items"][0]["assets"] + [dup_asset])]
        contract_case("duplicate_form", duplicate, "catalog_asset_forms")
        r = contract_case("same_file_twice", payload_for(), "duplicate_asset_file", i=inst, z=inst)
        # ZH: 候选中心资源缺失、空钥、不同公钥、源 URL 不同、未上线、安装标记错误都必须拒绝；外部文件不能顶替。
        # EN: Missing candidate resources, empty keys, different key, different source URL, unlaunched channel and wrong install marker are all rejected; external files never substitute.
        def candidate_case(name, mutate, codes, i=inst, z=port):
            cand = make_candidate("case_" + name)
            mutate(cand)
            r = flight(good_cat, cand, i=i, z=z)
            assert r["local_ready"] is False and r["formal_online_ready"] is False, (name, r["errors"])
            for code in codes:
                assert code in r["error_codes"], (name, code, r["error_codes"])
            negative_reports.append({"stage": "preflight_candidate", "case": name, "required_codes": codes, "error_codes": r["error_codes"], "errors": r["errors"]})
            return r
        def remove_resources(cd):
            shutil.rmtree(cd / "_internal" / "resources" / "software")
        r = candidate_case("missing_resources", remove_resources, ["candidate_trust_missing", "candidate_sources_missing"])
        def empty_keys(cd):
            doc = json.loads(trust_doc_text()); doc["keys"] = []
            (cd / "_internal" / "resources" / "software" / "trust" / "software_production_trust.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        trust_doc_text = lambda: json.dumps(trust_doc, ensure_ascii=False)
        candidate_case("empty_keys", empty_keys, ["candidate_keys_empty"])
        other_priv = Ed25519PrivateKey.generate(); other_pub = other_priv.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        def different_key(cd):
            doc = json.loads(trust_doc_text()); doc["keys"][0]["public_b64"] = base64.b64encode(other_pub).decode("ascii"); doc["keys"][0]["fingerprint_sha256"] = hashlib.sha256(other_pub).hexdigest()
            (cd / "_internal" / "resources" / "software" / "trust" / "software_production_trust.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        candidate_case("different_key", different_key, ["candidate_fingerprint_mismatch", "catalog_signature_invalid"])
        def different_url(cd):
            path = cd / "_internal" / "resources" / "software" / "sources.json"; doc = json.loads(path.read_text(encoding="utf-8")); doc["channels"]["stable"]["url"] = "https://updates.example.invalid/other/stable.json"
            path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        candidate_case("different_url", different_url, ["candidate_source_url_mismatch"])
        def unlaunched(cd):
            path = cd / "_internal" / "resources" / "software" / "sources.json"; doc = json.loads(path.read_text(encoding="utf-8")); doc["channels"]["stable"]["launched"] = False
            path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        candidate_case("unlaunched", unlaunched, ["candidate_channel_unlaunched"])
        def wrong_marker(cd):
            (cd / "install_form.json").write_text(json.dumps({"schema": 1, "install_form": "portable"}), encoding="utf-8")
        candidate_case("wrong_marker", wrong_marker, ["candidate_install_marker_present"])
        def wrong_purpose(cd):
            doc = json.loads(trust_doc_text()); doc["purpose"] = "firmware"
            (cd / "_internal" / "resources" / "software" / "trust" / "software_production_trust.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        candidate_case("wrong_purpose", wrong_purpose, ["candidate_trust_schema"])
        def wrong_env(cd):
            doc = json.loads(trust_doc_text()); doc["environment"] = "test"
            (cd / "_internal" / "resources" / "software" / "trust" / "software_production_trust.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        candidate_case("wrong_env", wrong_env, ["candidate_trust_schema"])
        def wrong_version(cd):
            path = cd / "_internal" / "resources" / "build_info.json"; doc = json.loads(path.read_text(encoding="utf-8")); doc["version"] = "1.2.1"; path.write_text(json.dumps(doc), encoding="utf-8")
        candidate_case("wrong_version", wrong_version, ["candidate_version_mismatch"])
        # ZH: 缺少候选目录与旧“缺资源候选”一样拒绝，外部信任/源/目录无法顶替。
        # EN: Missing candidate directory and the old resource-less candidate are rejected alike; external trust/sources/catalog cannot substitute.
        missing_dir = PF.preflight(trust_path=approved_trust, sources_path=approved_sources, catalog_path=good_cat, channel="stable", expected_version="1.2.2",
                                   installer_path=inst, portable_path=port)
        assert missing_dir["local_ready"] is False and "candidate_dir_missing" in missing_dir["error_codes"]
        negative_reports.append({"stage": "preflight_candidate", "case": "candidate_dir_missing", "required_codes": ["candidate_dir_missing"], "error_codes": missing_dir["error_codes"], "errors": missing_dir["errors"]})
        # ZH: 源码正式预检未就绪且非零；开发模式空配置命令可运行但绝不宣称上线。
        # EN: Source formal preflight is not ready and non-zero; development mode runs with empty config but never claims live.
        src_formal = PF.preflight()
        assert src_formal["local_ready"] is False and src_formal["formal_online_ready"] is False and src_formal["online_live_verified"] is False
        assert src_formal["checks"]["production_keys_present"] is True and src_formal["checks"]["official_channel_launched"] is True
        src_dev = PF.preflight(mode="development")
        assert src_dev["mode"] == "development" and src_dev["local_ready"] is False and src_dev["command_ok"] is True and src_dev["online_live_verified"] is False
        tool_script = SRC / "tools" / "software_update_preflight.py"
        env = dict(os.environ); env["PYTHONIOENCODING"] = "utf-8"
        formal = subprocess.run([sys.executable, "-B", str(tool_script), "--mode", "formal"], cwd=str(SRC), capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=120)
        assert formal.returncode == 1, formal.stderr[-500:]
        formal_doc = json.loads(formal.stdout); assert formal_doc["local_ready"] is False and formal_doc["online_live_verified"] is False
        dev = subprocess.run([sys.executable, "-B", str(tool_script), "--mode", "development"], cwd=str(SRC), capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=120)
        assert dev.returncode == 0, dev.stderr[-500:]
        dev_doc = json.loads(dev.stdout); assert dev_doc["local_ready"] is False and dev_doc["online_live_verified"] is False and dev_doc["mode"] == "development"
        (OUT / "preflight_negative_summary.json").write_text(json.dumps({"cases": negative_reports, "count": len(negative_reports)}, ensure_ascii=False, indent=1), encoding="utf-8")
        return {"candidate_fingerprints_sha256": rep["candidate_fingerprints_sha256"], "approved_fingerprints_sha256": rep["approved_fingerprints_sha256"],
                "rejection_locations": {"exe_zip_swapped": ["prepare_draft", "preview_draft", "sign_draft", "preflight"],
                                         "wrong_suffix": ["prepare_draft", "preview_draft", "sign_draft", "preflight"],
                                         "wrong_tag_repo": ["prepare_draft", "preview_draft", "sign_draft", "preflight"],
                                         "duplicate_or_missing_forms": ["prepare_draft", "preview_draft", "sign_draft", "preflight"],
                                         "same_file_reused": ["prepare_draft", "preview_draft", "sign_draft", "preflight"]},
                "swapped_paths_rejected": True, "wrong_suffix_rejected": True, "wrong_tag_rejected": True, "wrong_repo_rejected": True,
                "duplicate_path_rejected": True, "missing_form_rejected": True, "same_content_rejected": True, "preview_and_presign_reject_tampered_drafts": True,
                "client_installer_pick": picked["installer"], "client_portable_pick": picked["portable"],
                "preflight_exe_zip_swapped_rejected": True, "preflight_wrong_suffix_rejected": True, "preflight_wrong_tag_rejected": True,
                "preflight_wrong_repo_rejected": True, "preflight_missing_form_rejected": True, "preflight_duplicate_form_rejected": True,
                "preflight_same_file_rejected": True, "candidate_missing_resources_rejected": True, "candidate_empty_keys_rejected": True,
                "candidate_different_key_rejected": True, "candidate_different_url_rejected": True, "candidate_unlaunched_rejected": True,
                "candidate_marker_rejected": True, "candidate_wrong_purpose_rejected": True, "candidate_wrong_env_rejected": True,
                "candidate_version_mismatch_rejected": True, "candidate_dir_missing_rejected": True, "candidate_actual_fingerprints_equal_approved": True,
                "source_formal_not_ready_nonzero": True, "source_development_empty_runnable": True, "online_live_never_claimed": True}


def test_key_locations_git_worktrees_and_cloud_sync_roots():
    "ZH: 生成/备份目标拒绝工程、普通克隆、独立上传克隆、.git 文件式 worktree、OneDrive 企业名与实际环境同步根；普通临时目录允许。\n\nEN: Keygen/backup targets reject project, normal clone, independent upload clone, .git-file worktree, OneDrive business names and actual environment sync roots; an ordinary temp folder is allowed."
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp)
        # ZH: 普通临时目录（无 Git、无同步根）允许真实生成和备份，仅临时测试材料。
        # EN: An ordinary temp folder (no Git, no sync root) allows real keygen and backup with temporary test-only material.
        safe = p / "safe_offline"; safe.mkdir()
        with mock.patch.dict(os.environ, {}, clear=True):
            assert T._key_location_forbidden(safe / "k.key.json") == ""
            key, trust, passwd = Z._new_key(safe, "location-safe")
            assert Path(trust).is_file() and T.keycheck(key, trust, passphrase_provider=lambda: passwd)["ok"] is True
            res = T.backup_key(key, trust, safe / "backup")
            assert Path(res["backup_key"]).is_file() and Path(res["backup_trust"]).is_file()
        # ZH: 工程根目录直接检查路径，不向真实仓库写任何文件。
        # EN: Check the project root by path only; never write anything into the real repository.
        assert T._key_location_forbidden(ROOT / "12_软件更新分发" / "never-write.key.json")
        # ZH: 普通 .git 目录、独立上传克隆与 .git 文件式 worktree。
        # EN: Ordinary .git directory, independent upload clone and file-based .git worktree.
        with mock.patch.dict(os.environ, {}, clear=True):
            clone = p / "independent_upload_clone"; (clone / ".git").mkdir(parents=True)
            assert T._key_location_forbidden(clone / "keys" / "a.key.json")
            _expect_release_error("unsafe_key_location", lambda: T.generate_keypair(clone / "a.key.json", p / "a.trust.json", passphrase_provider=lambda: "Temp-Test-Passphrase-1234"))
            wt = p / "linked_worktree"; wt.mkdir(); (wt / ".git").write_text("gitdir: C:/fake/main/.git/worktrees/linked\n", encoding="utf-8")
            assert T._key_location_forbidden(wt / "sub" / "b.key.json")
            _expect_release_error("unsafe_key_location", lambda: T.generate_keypair(wt / "b.key.json", p / "b.trust.json", passphrase_provider=lambda: "Temp-Test-Passphrase-1234"))
        # ZH: 企业 OneDrive 名称、OneDrive for Business 以及环境变量声明的真实同步根。
        # EN: OneDrive for Business names, OneDrive for Business labels and actual sync roots declared by environment variables.
        with mock.patch.dict(os.environ, {}, clear=True):
            named = p / "OneDrive - Contoso Ltd" / "keys"; named.mkdir(parents=True)
            assert T._key_location_forbidden(named / "c.key.json")
            named2 = p / "OneDrive for Business" / "keys"; named2.mkdir(parents=True)
            assert T._key_location_forbidden(named2 / "d.key.json")
        company_root = p / "BusinessSyncRoot"; company_root.mkdir()
        with mock.patch.dict(os.environ, {"OneDriveCommercial": str(company_root)}, clear=True):
            assert T._key_location_forbidden(company_root / "e.key.json")
            _expect_release_error("unsafe_key_location", lambda: T.generate_keypair(company_root / "e.key.json", p / "e.trust.json", passphrase_provider=lambda: "Temp-Test-Passphrase-1234"))
            _expect_release_error("unsafe_key_location", lambda: T.backup_key(key, trust, company_root / "backup"))
            assert not (company_root / "e.key.json").exists() and not (company_root / "backup").exists()
        # ZH: 备份目标若落在 Git worktree 内同样拒绝。
        # EN: A backup target inside a Git worktree is likewise rejected.
        with mock.patch.dict(os.environ, {}, clear=True):
            _expect_release_error("unsafe_key_location", lambda: T.backup_key(key, trust, wt / "backup"))
        return {"safe_temp_generate_and_backup_allowed": True, "project_rejected": True, "normal_clone_rejected": True,
                "independent_upload_clone_rejected": True, "git_file_worktree_rejected": True, "onedrive_business_name_rejected": True,
                "onedrive_for_business_label_rejected": True, "actual_sync_env_root_rejected": True, "backup_sync_root_rejected": True,
                "backup_worktree_rejected": True, "no_write_into_rejected_targets": True}


def main():
    "ZH: 运行工具返修用例并写出结果。\n\nEN: Run tool rework cases and write the result."
    OUT.mkdir(parents=True, exist_ok=True)
    for name, fn in (("release_sequence_explicit_initial_and_verified_previous", test_release_sequence_explicit_initial_and_verified_previous),
                     ("asset_contract_rejects_before_sign_and_independent_preflight", test_asset_contract_rejects_before_sign_and_independent_preflight),
                     ("key_locations_git_worktrees_and_cloud_sync_roots", test_key_locations_git_worktrees_and_cloud_sync_roots)):
        note(name, fn)
    ok = all(v["passed"] for v in RES.values())
    out = {"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES), "results": RES}
    (OUT / "software_update_entry02_tool_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"], "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
