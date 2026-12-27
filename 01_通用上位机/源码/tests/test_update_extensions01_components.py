"""ZH: 更新扩展01 组件专项测试：.arboard 校验、安装生命周期、运行锁、恢复与设备匹配。
EN: Update/Extensions 01 component tests: .arboard validation, install lifecycle, runtime locks, recovery and device matching.

运行：python -B tests/test_update_extensions01_components.py；测试密钥只在进程内生成，不写入生产信任或用户数据。
"""
from __future__ import annotations

import hashlib
import io
import json
import shutil
import sys
import tempfile
import traceback
import zipfile
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
sys.path.insert(0, str(SRC))
OUT = ROOT / "08_验证" / "待复验" / "更新扩展01" / "host" / "evidence"

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from arrayreader import components as C
from arrayreader import firmware as F
from arrayreader.builtin_catalog import load_builtin

KEY = Ed25519PrivateKey.generate()
PUB = KEY.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
TRUST = {"environment": "test", "keys": {"test-key-1": PUB}}
BUILTIN_SCHEMES = load_builtin().schemes
RES = {}


def run(name, fn):
    try:
        RES[name] = {"passed": True, "detail": fn() or ""}
    except Exception as exc:
        RES[name] = {"passed": False, "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()}


def default_board(**over):
    b = {"schema": 1, "board_id": "TST", "revision": "V1", "model": 4242, "geometry": [4, 4], "ports": 16,
         "directions": ["FWD", "REV"], "map_ids": [77], "processor": "SIMTEST", "schemes": ["ctia_adc"],
         "protocol": "1.0", "status": "design", "hardware_writes": False}
    b.update(over)
    return b


def default_profile(board, **over):
    geom = board.get("geometry") or [4, 4]
    p = {"schema": 1, "id": "%s-%sx%s" % (board["board_id"], geom[0], geom[1]), "title": "Test profile",
         "board_id": board["board_id"], "revision": board["revision"], "scheme_id": board["schemes"][0],
         "scheme_version": 1, "rows": geom[0], "cols": geom[1], "wiring": "fixed", "map_id": board["map_ids"][0],
         "profile_rev": 1, "sensor_id": None, "source": "simulation"}
    p.update(over)
    return p


def build_arboard(*, board=None, profiles=None, schemes=None, package_id="TST-ext", version="1.2.0", channel="stable",
                  status="published", notes=None, compatibility=None, manuals=None, images=None, wiring=None,
                  extra_content=None, entry_extra=None, mutate_payload=None, mutate_env=None, sign_key=None,
                  env_kind="package", environment="test", key_id="test-key-1", tamper=None, raw_files=None):
    board = default_board() if board is None else board
    profiles = [default_profile(board)] if profiles is None else profiles
    content = {"board.json": json.dumps(board, ensure_ascii=False).encode("utf-8")}
    entry = {"board": "board.json", "schemes": [], "profiles": [], "wiring": [], "images": [], "manuals": {}}
    for s in (schemes or []):
        name = "schemes/%s.json" % s["scheme_id"]
        content[name] = json.dumps(s, ensure_ascii=False).encode("utf-8")
        entry["schemes"].append(name)
    for p in profiles:
        name = "profiles/%s.json" % p["id"]
        content[name] = json.dumps(p, ensure_ascii=False).encode("utf-8")
        entry["profiles"].append(name)
    zh, en = manuals or ("# 测试手册\n\n这是离线板卡包。", "# Test manual\n\nThis is an offline board package.")
    content["docs/manual.zh-CN.md"] = zh.encode("utf-8")
    content["docs/manual.en-US.md"] = en.encode("utf-8")
    entry["manuals"] = {"zh-CN": "docs/manual.zh-CN.md", "en-US": "docs/manual.en-US.md"}
    for img in (images or []):
        content[img] = content.get(img, b"\x89PNG\r\n\x1a\n")
        entry["images"].append(img)
    for w in (wiring or []):
        name = "wiring/%s.json" % w.get("id", "wiring")
        content[name] = json.dumps(w, ensure_ascii=False).encode("utf-8")
        entry["wiring"].append(name)
    all_content = dict(content)
    if extra_content:
        all_content.update(extra_content)
    files = [{"name": name, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
             for name, data in all_content.items()]
    payload = {"schema": 1, "package_type": "board_component", "id": package_id, "version": version,
               "channel": channel, "status": status,
               "notes": notes or {"zh-CN": "测试板卡包", "en-US": "Test board package"},
               "compatibility": compatibility if compatibility is not None else {"host_min": "1.0.0", "protocol_range": ["1.0", "1.0"]},
               "files": files, "entry": entry}
    if entry_extra:
        payload["entry"].update(entry_extra)
    if mutate_payload:
        mutate_payload(payload)
    env = F.make_envelope(env_kind, environment, key_id, payload, sign_key or KEY)
    if mutate_env:
        mutate_env(env)
    write = dict(all_content)
    if tamper:
        write.update(tamper)
    bio = io.BytesIO()
    with zipfile.ZipFile(bio, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(env, ensure_ascii=False).encode("utf-8"))
        for name, data in write.items():
            zf.writestr(name, data)
    if raw_files:
        with zipfile.ZipFile(bio, "a", zipfile.ZIP_DEFLATED) as zf:
            for name, data in raw_files:
                zf.writestr(name, data)
    return bio.getvalue()


def append_zip(blob, name, data, external_attr=None):
    bio = io.BytesIO(blob)
    with zipfile.ZipFile(bio, "a", zipfile.ZIP_DEFLATED) as zf:
        if external_attr is None:
            zf.writestr(name, data)
        else:
            zi = zipfile.ZipInfo(name)
            zi.external_attr = external_attr
            zf.writestr(zi, data)
    return bio.getvalue()


def manager(tmp, **kw):
    kw.setdefault("trust", TRUST)
    return C.ComponentManager(tmp, **kw)


def vbad(blob, **kw):
    kw.setdefault("trust", TRUST)
    kw.setdefault("builtin_schemes", BUILTIN_SCHEMES)
    return C.validate_component_archive_bytes(blob, **kw)


def expect_error(name, fn, code, out):
    try:
        fn()
        raise AssertionError("accepted bad case: " + name)
    except C.ComponentError as exc:
        out[name] = exc.code
        assert exc.code == code, (name, exc.code, str(exc), "expected", code)


def test_archive_validation():
    valid = build_arboard()
    ctx = C.validate_component_archive_bytes(valid, trust=TRUST, builtin_schemes=BUILTIN_SCHEMES)
    assert ctx["board_id"] == "TST" and ctx["revision"] == "V1" and ctx["profile_id" if "profile_id" in ctx else "package_id"] == "TST-ext"
    assert ctx["profiles"][0]["rows"] == 4 and ctx["manuals"]["zh-CN"].startswith("# 测试手冊") or ctx["manuals"]["zh-CN"].startswith("# 测试手册")
    assert ctx["payload"]["entry"]["board"] == "board.json"
    ok = {"valid": True, "files": len(ctx["payload"]["files"])}
    out = {}
    expect_error("not_zip", lambda: vbad(b"not a zip", trust=TRUST), "bad_zip", out)
    expect_error("env_kind_catalog", lambda: vbad(build_arboard(env_kind="catalog"), trust=TRUST), "bad_manifest", out)
    expect_error("signature_invalid", lambda: vbad(build_arboard(sign_key=Ed25519PrivateKey.generate()), trust=TRUST), "bad_signature", out)
    expect_error("untrusted_key", lambda: vbad(build_arboard(key_id="other-key"), trust=TRUST), "untrusted_key", out)
    expect_error("env_mismatch", lambda: vbad(build_arboard(environment="production"), trust=TRUST), "environment_mismatch", out)
    expect_error("unsafe_parent", lambda: vbad(build_arboard(raw_files=[("../evil.json", b"{}")]), trust=TRUST), "unsafe_path", out)
    expect_error("absolute_path", lambda: vbad(build_arboard(raw_files=[("/evil.json", b"{}")]), trust=TRUST), "unsafe_path", out)
    expect_error("ads_colon", lambda: vbad(build_arboard(raw_files=[("docs/a.md:evil", b"x")]), trust=TRUST), "unsafe_path", out)
    expect_error("duplicate_entry", lambda: vbad(append_zip(valid, "docs/manual.zh-CN.md", b"dup"), trust=TRUST), "duplicate_file", out)
    expect_error("case_collision", lambda: vbad(append_zip(valid, "Docs/manual.zh-CN.md", b"dup"), trust=TRUST), "duplicate_file", out)
    expect_error("symlink_entry", lambda: vbad(append_zip(valid, "docs/link.md", "target", (0o120777 << 16)), trust=TRUST), "link_forbidden", out)
    expect_error("path_not_in_manifest", lambda: vbad(append_zip(valid, "docs/extra.md", b"x"), trust=TRUST), "file_list_mismatch", out)
    expect_error("script_py", lambda: vbad(build_arboard(extra_content={"run.py": b"print(1)"}), trust=TRUST), "disallowed_file_type", out)
    expect_error("dll", lambda: vbad(build_arboard(extra_content={"lib.dll": b"MZ"}), trust=TRUST), "disallowed_file_type", out)
    expect_error("firmware_bin", lambda: vbad(build_arboard(extra_content={"boot.bin": b"X"}), trust=TRUST), "disallowed_file_type", out)
    expect_error("html_manual", lambda: vbad(build_arboard(extra_content={"docs/x.html": b"<script>"}), trust=TRUST), "disallowed_file_type", out)
    expect_error("unreferenced_json", lambda: vbad(build_arboard(extra_content={"extra.json": b"{}"}), trust=TRUST), "unreferenced_file", out)
    expect_error("hash_mismatch", lambda: vbad(build_arboard(tamper={"board.json": b"{}"}), trust=TRUST), "hash_mismatch", out)
    expect_error("missing_manual", lambda: vbad(build_arboard(mutate_payload=lambda p: p["entry"]["manuals"].pop("en-US")), trust=TRUST), "missing_manual", out)
    expect_error("hardware_writes", lambda: vbad(build_arboard(board=default_board(hardware_writes=True)), trust=TRUST), "hardware_writes_forbidden", out)
    expect_error("profile_identity", lambda: vbad(build_arboard(profiles=[default_profile(default_board(), board_id="OTHER")])), "identity_mismatch", out)
    expect_error("profile_geometry", lambda: vbad(build_arboard(profiles=[default_profile(default_board(), rows=8, cols=8)]), trust=TRUST), "geometry_mismatch", out)
    expect_error("profile_map", lambda: vbad(build_arboard(profiles=[default_profile(default_board(), map_id=88)]), trust=TRUST), "map_mismatch", out)
    expect_error("unknown_scheme", lambda: vbad(build_arboard(board=default_board(schemes=["nosuch"]), profiles=[default_profile(default_board(), scheme_id="nosuch")]), trust=TRUST), "bad_scheme", out)
    expect_error("draft_scheme", lambda: vbad(build_arboard(board=default_board(schemes=["newsch"]), profiles=[default_profile(default_board(), scheme_id="newsch")], schemes=[{"scheme_id": "newsch", "version": 1, "status": "draft", "label": "draft", "output": "R16"}]), trust=TRUST), "bad_scheme", out)
    expect_error("host_incompatible", lambda: vbad(build_arboard(compatibility={"host_min": "9.0.0", "protocol_range": ["1.0", "1.0"]}), trust=TRUST), "host_incompatible", out)
    expect_error("protocol_range_incompatible", lambda: vbad(build_arboard(compatibility={"host_min": "1.0.0", "protocol_range": ["1.1", "1.1"]}), trust=TRUST), "protocol_incompatible", out)
    expect_error("board_protocol_draft", lambda: vbad(build_arboard(board=default_board(protocol="1.1-draft")), trust=TRUST), "protocol_incompatible", out)
    expect_error("wrong_package_type", lambda: vbad(build_arboard(mutate_payload=lambda p: p.update(package_type="firmware")), trust=TRUST), "bad_payload", out)
    expect_error("draft_status", lambda: vbad(build_arboard(status="draft"), trust=TRUST), "bad_status", out)
    expect_error("bad_schema", lambda: vbad(build_arboard(mutate_payload=lambda p: p.update(schema=2)), trust=TRUST), "bad_schema", out)
    expect_error("duplicate_file_list", lambda: vbad(build_arboard(mutate_payload=lambda p: p["files"].append(dict(p["files"][0]))), trust=TRUST), "duplicate_file", out)
    expect_error("expression_key", lambda: vbad(build_arboard(board=default_board(expression="1+1")), trust=TRUST), "expression_forbidden", out)
    expect_error("expression_value", lambda: vbad(build_arboard(board=default_board(capabilities={"formula": "=SUM(A1)"})), trust=TRUST), "expression_forbidden", out)
    expect_error("test_channel_needs_permission", lambda: vbad(build_arboard(channel="test"), trust=TRUST), "channel_not_allowed", out)
    ok_test = vbad(build_arboard(channel="test"), allow_test=True)
    assert ok_test["channel"] == "test"
    expect_error("beta_channel_needs_permission", lambda: vbad(build_arboard(channel="beta"), trust=TRUST), "channel_not_allowed", out)
    assert vbad(build_arboard(channel="beta"), allow_beta=True)["channel"] == "beta"
    expect_error("big_file", lambda: vbad(build_arboard(extra_content={"big.json": b"A" * 9_000_000}), trust=TRUST), "too_large", out)
    expect_error("expansion_limit", lambda: vbad(build_arboard(extra_content={"big%d.json" % i: b"A" * 7_000_000 for i in range(5)}), trust=TRUST), "too_large", out)
    return {"valid": ok, "rejected": out}


def test_manager_install_update_rollback_disable_uninstall():
    with tempfile.TemporaryDirectory() as tmp:
        mgr = manager(tmp)
        r0 = mgr.install_archive(build_arboard(version="1.0.0"))
        assert r0["installed"] and r0["active_version"] == "1.0.0" and not r0["staged"], r0
        d1 = mgr.root / "TST" / "V1" / "TST-ext-1.0.0"
        assert (d1 / "manifest.json").is_file() and (d1 / "profiles" / "TST-4x4.json").is_file()
        res = mgr.resolve_board(4242, "V1", source="serial", map_id=77, rows=4, cols=4, protocol_minor=0, app_version="1.2.0")
        assert res["ok"] and res["source"] == "external" and res["version"] == "1.0.0" and res["profile_id"] == "TST-4x4"
        assert res["scheme_id"] == "ctia_adc" and res["status"] == "design" and res["support"] == "design", res
        r1 = mgr.install_archive(build_arboard(version="1.1.0"))
        assert r1["active_version"] == "1.1.0" and not r1["staged"]
        rec = mgr.registry["components"]["TST@V1"]
        assert rec["current"]["version"] == "1.1.0" and rec["previous"]["version"] == "1.0.0"
        assert mgr.resolve_board(4242, "V1", source="serial", map_id=77, rows=4, cols=4, protocol_minor=0, app_version="1.2.0")["version"] == "1.1.0"
        r2 = mgr.install_archive(build_arboard(version="1.2.0"))
        assert r2["active_version"] == "1.2.0"
        rec = mgr.registry["components"]["TST@V1"]
        assert rec["previous"]["version"] == "1.1.0" and not (mgr.root / "TST" / "V1" / "TST-ext-1.0.0").exists()
        rb = mgr.rollback("TST")
        assert rb == "1.1.0" and mgr.registry["components"]["TST@V1"]["previous"]["version"] == "1.2.0"
        assert mgr.resolve_board(4242, "V1", source="serial", map_id=77, rows=4, cols=4, protocol_minor=0, app_version="1.2.0")["version"] == "1.1.0"
        mgr.disable("TST")
        off = mgr.resolve_board(4242, "V1", source="serial", map_id=77, rows=4, cols=4, protocol_minor=0, app_version="1.2.0")
        assert not off["ok"] and off["read_only"], off
        listed = [x for x in mgr.list_components() if x["board_id"] == "TST" and x["source"] == "external"]
        assert listed and listed[0]["enabled"] is False and listed[0]["version"] == "1.1.0"
        mgr.enable("TST")
        assert mgr.resolve_board(4242, "V1", source="serial", map_id=77, rows=4, cols=4, protocol_minor=0, app_version="1.2.0")["ok"]
        assert mgr.installed_versions().get("TST") == "1.1.0"
        r3 = mgr.install_archive(build_arboard(version="1.2.1"))
        assert r3["active_version"] == "1.2.1"
        mgr.uninstall("TST")
        gone = mgr.resolve_board(4242, "V1", source="serial", map_id=77, rows=4, cols=4, protocol_minor=0, app_version="1.2.0")
        assert not gone["ok"] and gone["reason"] == "unknown_board"
        assert "TST@V1" not in mgr.registry["components"] and not (mgr.root / "TST").exists()
        return "v1.0.0→v1.1.0→v1.2.0, rollback, disable/enable, uninstall, previous kept and older pruned"


def l1_board():
    return default_board(board_id="L1", revision="V1-mini", model=1, geometry=[12, 12], ports=24, directions=["FWD"],
                         map_ids=[1], processor="STM32H743VIT6", schemes=["ctia_adc"], status="design")


def l1_profile(board, **over):
    p = default_profile(board, **over)
    p["id"] = "L1-12-ext"
    return p


def test_builtin_override_restore_fallback():
    with tempfile.TemporaryDirectory() as tmp:
        mgr = manager(tmp)
        b = l1_board()
        p = l1_profile(b)
        r = mgr.install_archive(build_arboard(board=b, profiles=[p], package_id="L1-ext", version="1.1.0"))
        assert r["active_version"] == "1.1.0", r
        res = mgr.resolve_board(1, "V1-mini", source="serial", map_id=1, rows=12, cols=12, protocol_minor=1, app_version="1.2.0")
        assert res["ok"] and res["source"] == "external" and res["version"] == "1.1.0" and res["board_id"] == "L1", res
        mgr.restore_builtin("L1")
        res2 = mgr.resolve_board(1, "V1-mini", source="serial", map_id=1, rows=12, cols=12, protocol_minor=1, app_version="1.2.0")
        assert res2["ok"] and res2["source"] == "builtin" and res2["profile_id"] == "L1-12" and res2["scheme_id"] == "ctia_adc", res2
        assert res2["status"] == "design" and res2["support"] == "official"
        assert "external" in [x for x in mgr.registry["components"]["L1@V1-mini"].values()] or mgr.registry["components"]["L1@V1-mini"]["enabled"] is False
        mgr.enable("L1")
        assert mgr.resolve_board(1, "V1-mini", source="serial", map_id=1, rows=12, cols=12, protocol_minor=1, app_version="1.2.0")["source"] == "external"
        mgr.uninstall("L1")
        built = mgr.resolve_board(1, "V1-mini", source="serial", map_id=1, rows=12, cols=12, protocol_minor=1, app_version="1.2.0")
        assert built["ok"] and built["source"] == "builtin", built
        bad_b = default_board(board_id="L1", revision="V1-mini", model=1, geometry=[20, 20], ports=24, directions=["FWD"],
                              map_ids=[1], schemes=["ctia_adc"], status="design")
        mgr.install_archive(build_arboard(board=bad_b, profiles=[default_profile(bad_b, id="L1-20-ext")], package_id="L1-bad", version="1.0.0"))
        fb = mgr.resolve_board(1, "V1-mini", source="serial", map_id=1, rows=12, cols=12, protocol_minor=1, app_version="1.2.0")
        assert fb["ok"] and fb["source"] == "builtin", fb
        wide = mgr.resolve_board(1, "V1-mini", source="serial", map_id=1, rows=20, cols=20, protocol_minor=1, app_version="1.2.0")
        assert wide["ok"] and wide["source"] == "external" and wide["profile_id"] == "L1-20-ext", wide
        mgr.uninstall("L1")
        return "external override wins; restore built-in; incompatible external geometry falls back; uninstall leaves built-in"


def test_ambiguity_capability_firmware_and_engine():
    with tempfile.TemporaryDirectory() as tmp:
        mgr = manager(tmp)
        mgr.install_archive(build_arboard())
        ok = mgr.resolve_board(4242, "V1", source="serial", map_id=77, rows=4, cols=4, protocol_minor=0, app_version="1.2.0")
        assert ok["ok"] and ok["source"] == "external"
        badmap = mgr.resolve_board(4242, "V1", source="serial", map_id=78, rows=4, cols=4, protocol_minor=0, app_version="1.2.0")
        assert not badmap["ok"] and badmap["reason"] == "map_mismatch" and badmap["read_only"], badmap
        badgeom = mgr.resolve_board(4242, "V1", source="serial", map_id=77, rows=8, cols=8, protocol_minor=0, app_version="1.2.0")
        assert not badgeom["ok"] and badgeom["reason"] == "geometry_mismatch", badgeom
        unknown = mgr.resolve_board(9999, "V1", source="serial", map_id=77, rows=4, cols=4, protocol_minor=0, app_version="1.2.0")
        assert not unknown["ok"] and unknown["reason"] == "unknown_board" and unknown["read_only"]
        b2 = default_board(board_id="TS2", package_id="TS2-ext")
        mgr.install_archive(build_arboard(board=b2, profiles=[default_profile(b2, id="TS2-4x4")], package_id="TS2-ext", version="1.0.0"))
        amb = mgr.resolve_board(4242, "V1", source="serial", map_id=77, rows=4, cols=4, protocol_minor=0, app_version="1.2.0")
        assert not amb["ok"] and amb["reason"] == "ambiguous_identity" and set(amb["candidates"]) == {"TST", "TS2"}, amb
        mgr.disable("TS2")
        only = mgr.resolve_board(4242, "V1", source="serial", map_id=77, rows=4, cols=4, protocol_minor=0, app_version="1.2.0")
        assert only["ok"] and only["board_id"] == "TST", only
        mgr.enable("TS2"); mgr.disable("TST")
        only2 = mgr.resolve_board(4242, "V1", source="serial", map_id=77, rows=4, cols=4, protocol_minor=0, app_version="1.2.0")
        assert only2["ok"] and only2["board_id"] == "TS2", only2
        mgr.uninstall("TS2"); mgr.uninstall("TST")
        fw_b = default_board(board_id="FWVE", revision="V1", model=4243)
        fw_p = default_profile(fw_b, id="FWVE-4x4")
        mgr.install_archive(build_arboard(board=fw_b, profiles=[fw_p], package_id="FWVE-ext", version="1.0.0",
                                          compatibility={"host_min": "1.0.0", "protocol_range": ["1.0", "1.0"], "firmware_min": "1.5.0", "firmware_max": "2.0.0"}))
        low = mgr.resolve_board(4243, "V1", source="serial", map_id=77, rows=4, cols=4, protocol_minor=0, app_version="1.2.0")
        assert not low["ok"] and low["reason"] == "firmware_incompatible", low
        okfw = mgr.resolve_board(4243, "V1", source="serial", map_id=77, rows=4, cols=4, protocol_minor=0, app_version="1.6.0")
        assert okfw["ok"] and okfw["source"] == "external", okfw
        nofw = mgr.resolve_board(4243, "V1", source="serial", map_id=77, rows=4, cols=4, protocol_minor=0, app_version=None)
        assert not nofw["ok"] and nofw["reason"] == "firmware_incompatible", nofw
        info_ok = SimpleNamespace(hw_revision="V1", map_id=77, rows=4, cols=4, minor=1, app_version="1.6.0")
        assert mgr.engine_controllable(4243, "V1", info_ok, "serial") == (True, "")
        info_bad = SimpleNamespace(hw_revision="V1", map_id=77, rows=4, cols=4, minor=1, app_version="1.2.0")
        ctrl, why = mgr.engine_controllable(4243, "V1", info_bad, "serial")
        assert ctrl is False and why == "firmware_incompatible", (ctrl, why)
        sim_b = default_board(board_id="SIMT", revision="S1", model=4343, status="simulation")
        mgr.install_archive(build_arboard(board=sim_b, profiles=[default_profile(sim_b, id="SIMT-4x4")], package_id="SIMT-ext", version="1.0.0"))
        rej = mgr.resolve_board(4343, "S1", source="serial", map_id=77, rows=4, cols=4, protocol_minor=0, app_version="1.2.0")
        assert not rej["ok"] and rej["reason"] == "simulation_only", rej
        acc = mgr.resolve_board(4343, "S1", source="sim", map_id=77, rows=4, cols=4, protocol_minor=0, app_version="1.2.0")
        assert acc["ok"] and acc["source"] == "external", acc
        mgr.uninstall("SIMT"); mgr.uninstall("FWVE")
        return "map/geometry mismatch, unknown, ambiguity, firmware range and simulation-only gates verified"


def test_locking_staging_and_confirmation():
    with tempfile.TemporaryDirectory() as tmp:
        mgr = manager(tmp)
        mgr.install_archive(build_arboard(version="1.0.0"))
        assert mgr.acquire_lock("TST", "capture") is True
        assert mgr.acquire_lock("TST", "recording") is False
        assert mgr.lock_state()["TST@V1"]["count"] == 2
        r = mgr.install_archive(build_arboard(version="1.1.0"))
        assert r["staged"] and r["active_version"] == "1.0.0" and r["pending_version"] == "1.1.0", r
        res = mgr.resolve_board(4242, "V1", source="serial", map_id=77, rows=4, cols=4, protocol_minor=0, app_version="1.2.0")
        assert res["version"] == "1.0.0"
        for name, fn in (("disable", lambda: mgr.disable("TST")), ("uninstall", lambda: mgr.uninstall("TST")),
                         ("rollback", lambda: mgr.rollback("TST")), ("commit", lambda: mgr.commit_pending("TST"))):
            try:
                fn(); raise AssertionError("locked operation allowed: " + name)
            except C.ComponentError as exc:
                assert exc.code == "component_locked", (name, exc.code)
        r2 = mgr.install_archive(build_arboard(version="1.2.0"))
        assert r2["staged"] and r2["pending_version"] == "1.2.0" and r2["active_version"] == "1.0.0", r2
        assert not (mgr.root / "TST" / "V1" / "TST-ext-1.1.0").exists()
        mgr.release_lock("TST", "capture")
        assert mgr.is_locked("TST")
        assert mgr.resolve_board(4242, "V1", source="serial", map_id=77, rows=4, cols=4, protocol_minor=0, app_version="1.2.0")["version"] == "1.0.0"
        mgr.release_lock("TST", "recording")
        assert not mgr.is_locked("TST")
        assert mgr.resolve_board(4242, "V1", source="serial", map_id=77, rows=4, cols=4, protocol_minor=0, app_version="1.2.0")["version"] == "1.0.0"
        v = mgr.commit_pending("TST")
        assert v == "1.2.0" and mgr.registry["components"]["TST@V1"]["previous"]["version"] == "1.0.0"
        assert mgr.resolve_board(4242, "V1", source="serial", map_id=77, rows=4, cols=4, protocol_minor=0, app_version="1.2.0")["version"] == "1.2.0"
        try:
            mgr.commit_pending("TST"); raise AssertionError("commit without pending accepted")
        except C.ComponentError as exc:
            assert exc.code == "no_pending"
        assert mgr.rollback("TST") == "1.0.0"
        assert mgr.rollback("TST") == "1.2.0"
        return "capture+recording locks counted; update staged while locked; confirmation required; locked mutations refused"


def test_recovery_after_corruption_restart_and_interrupt():
    with tempfile.TemporaryDirectory() as tmp:
        mgr = manager(tmp)
        mgr.install_archive(build_arboard(version="1.0.0"))
        mgr.install_archive(build_arboard(version="1.1.0"))
        mgr.acquire_lock("TST", "capture")
        mgr.install_archive(build_arboard(version="1.2.0"))
        pending = mgr.root / "TST" / "V1" / "TST-ext-1.2.0" / "profiles" / "TST-4x4.json"
        pending.write_text(pending.read_text(encoding="utf-8") + " ", encoding="utf-8")
        junk = mgr.root / ".staging" / "interrupted"
        junk.mkdir(parents=True); (junk / "partial.bin").write_bytes(b"partial")
        before = json.dumps(mgr.registry, sort_keys=True)
        try:
            mgr.install_archive(build_arboard(tamper={"board.json": b"{}"}))
            raise AssertionError("tampered install accepted")
        except C.ComponentError:
            pass
        assert json.dumps(mgr.registry, sort_keys=True) == before
        mgr2 = manager(tmp)
        assert "TST@V1" in mgr2.registry["components"]
        rec = mgr2.registry["components"]["TST@V1"]
        assert rec["current"]["version"] == "1.1.0" and rec["pending"] is None, rec
        assert not (mgr2.root / ".staging").exists() or not any((mgr2.root / ".staging").iterdir())
        assert any("pending" in x and "invalid" in x for x in mgr2.recovered), mgr2.recovered
        assert mgr2.resolve_board(4242, "V1", source="serial", map_id=77, rows=4, cols=4, protocol_minor=0, app_version="1.2.0")["version"] == "1.1.0"
        try:
            mgr2.commit_pending("TST"); raise AssertionError("corrupt pending activated")
        except C.ComponentError as exc:
            assert exc.code == "no_pending", exc.code
        cur = mgr2.root / "TST" / "V1" / "TST-ext-1.1.0" / "docs" / "manual.en-US.md"
        cur.write_text("# tampered", encoding="utf-8")
        mgr3 = manager(tmp)
        rec = mgr3.registry["components"]["TST@V1"]
        assert rec["current"]["version"] == "1.0.0" and rec["previous"] is None, rec
        assert any("restored previous" in x for x in mgr3.recovered), mgr3.recovered
        assert mgr3.resolve_board(4242, "V1", source="serial", map_id=77, rows=4, cols=4, protocol_minor=0, app_version="1.2.0")["version"] == "1.0.0"
        mgr2.registry = mgr3.registry
        regpath = mgr3.registry_path
        regpath.write_text("{broken registry", encoding="utf-8")
        mgr4 = manager(tmp)
        assert any("registry" in x for x in mgr4.recovered), mgr4.recovered
        assert mgr4.resolve_board(4242, "V1", source="serial", map_id=77, rows=4, cols=4, protocol_minor=0, app_version="1.2.0")["ok"]
        bak = mgr4.root / "registry.bak"
        regpath.write_text("{broken again", encoding="utf-8")
        if bak.exists():
            bak.write_text("{broken backup", encoding="utf-8")
        mgr5 = manager(tmp)
        assert mgr5.registry["components"] == {}
        unknown = mgr5.resolve_board(4242, "V1", source="serial", map_id=77, rows=4, cols=4, protocol_minor=0, app_version="1.2.0")
        assert not unknown["ok"]
        r = mgr5.install_archive(build_arboard(version="1.0.0"))
        assert r["active_version"] == "1.0.0" and mgr5.resolve_board(4242, "V1", source="serial", map_id=77, rows=4, cols=4, protocol_minor=0, app_version="1.2.0")["ok"]
        with tempfile.TemporaryDirectory() as tmp2:
            m = manager(tmp2)
            m.install_archive(build_arboard(version="1.0.0"))
            d = m.root / "TST" / "V1" / "TST-ext-1.0.0"
            shutil.rmtree(d); d.write_text("not a directory", encoding="utf-8")
            m2 = manager(tmp2)
            assert "TST@V1" not in m2.registry["components"]
            assert not m2.resolve_board(4242, "V1", source="serial", map_id=77, rows=4, cols=4, protocol_minor=0, app_version="1.2.0")["ok"]
            m3 = manager(tmp2)
            m3.install_archive(build_arboard(version="1.0.0"))
            assert m3.resolve_board(4242, "V1", source="serial", map_id=77, rows=4, cols=4, protocol_minor=0, app_version="1.2.0")["ok"]
        return "corrupt pending dropped, corrupt current restored previous, registry backup recovered, both-bad starts empty and reinstalls"


def test_install_permissions_and_trust():
    with tempfile.TemporaryDirectory() as tmp:
        mgr = manager(tmp)
        out = {}
        expect_error("beta_needs_permission", lambda: mgr.install_archive(build_arboard(version="1.0.0", channel="beta")), "channel_not_allowed", out)
        r = mgr.install_archive(build_arboard(version="1.0.0", channel="beta"), allow_beta=True)
        assert r["channel"] == "beta"
        expect_error("test_needs_permission", lambda: mgr.install_archive(build_arboard(version="1.1.0", channel="test")), "channel_not_allowed", out)
        r2 = mgr.install_archive(build_arboard(version="1.1.0", channel="test"), allow_test=True)
        assert r2["channel"] == "test"
        expect_error("host_requires_newer", lambda: mgr.install_archive(build_arboard(version="1.2.0", compatibility={"host_min": "1.3.0", "protocol_range": ["1.0", "1.0"]})), "host_incompatible", out)
        mgr_old = manager(Path(tmp) / "old", host_version="1.0.0")
        expect_error("host_too_old", lambda: mgr_old.install_archive(build_arboard(version="1.0.0", compatibility={"host_min": "1.1.0", "protocol_range": ["1.0", "1.0"]})), "host_incompatible", out)
        mgr_proto = manager(Path(tmp) / "proto", host_protocol="1.1")
        expect_error("host_protocol_mismatch", lambda: mgr_proto.install_archive(build_arboard(version="1.0.0")), "protocol_incompatible", out)
        prod = C.ComponentManager(Path(tmp) / "prod", trust={"environment": "production", "keys": {}})
        expect_error("test_trust_not_loaded_in_production", lambda: prod.install_archive(build_arboard(version="1.0.0")), "environment_mismatch", out)
        assert prod.registry["components"] == {}
        return out


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    tests = [
        ("archive_validation", test_archive_validation),
        ("install_update_rollback_disable_uninstall", test_manager_install_update_rollback_disable_uninstall),
        ("builtin_override_restore_fallback", test_builtin_override_restore_fallback),
        ("ambiguity_capability_firmware_and_engine", test_ambiguity_capability_firmware_and_engine),
        ("locking_staging_and_confirmation", test_locking_staging_and_confirmation),
        ("recovery_after_corruption_restart_and_interrupt", test_recovery_after_corruption_restart_and_interrupt),
        ("install_permissions_and_trust", test_install_permissions_and_trust),
    ]
    for name, fn in tests:
        run(name, fn)
    ok = all(v["passed"] for v in RES.values())
    out = {"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES), "results": RES}
    (OUT / "components_test_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"],
                      "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
