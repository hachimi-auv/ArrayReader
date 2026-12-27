"""ZH: 更新扩展02 核心返修回归：A03 下载设置隔离、A04 真实组件缓存/序号守卫、A05 引擎权限钩子、A06 目录与已验包交叉核对、A07 多修订身份迁移、A08 文件名与平台状态。
EN: Update/Extensions 02 core rework regression: A03 download/settings isolation, A04 real component cache/sequence guard, A05 engine permission hooks, A06 catalog/package cross-check, A07 multi-revision identity migration, A08 filename/platform states.
"""
from __future__ import annotations
import copy, hashlib, json, shutil, sys, tempfile, time, traceback
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent; SRC = HERE.parent; ROOT = SRC.parents[1]
OUT = ROOT / "08_验证" / "待复验" / "更新扩展02" / "host" / "evidence"
sys.path.insert(0, str(SRC))
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from arrayreader import firmware as F
from arrayreader import software_update as S
from arrayreader import components as C
from arrayreader.builtin_catalog import load_builtin
from arrayreader.semver import parse_semver

FIX = ROOT / "08_验证" / "待复验" / "更新扩展01" / "github" / "fixtures"
C_TRUST = F.load_trust(FIX / "trust" / "test_trust.json")
KEY = Ed25519PrivateKey.generate()
PUB = KEY.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
OWN_TRUST = {"environment": "test", "keys": {"own-key": PUB}}
RES = {}


def note(name, fn):
    try:
        RES[name] = {"passed": True, "detail": fn() or ""}
    except Exception as exc:
        RES[name] = {"passed": False, "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()}


def c_payload(rel):
    env = json.loads((FIX / rel).read_text(encoding="utf-8"))
    pb, doc = S.verify_software_envelope(env, C_TRUST)
    return doc, env


def own_env(payload, key_id="own-key", key=KEY):
    return F.make_envelope("catalog", "test", key_id, payload, key)


def write_env(path, env):
    Path(path).write_text(json.dumps(env, ensure_ascii=False), encoding="utf-8")
    return str(path)


def test_component_cache_persistence_and_guards():
    base, c_env = c_payload("distribution/boards/catalog.json")
    assert base["sequence"] == 31
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        cache = C.ComponentCatalogCache(tmp / "ccache", C_TRUST)
        source = "https://updates.invalid/ext01/boards/catalog.json"
        path = cache.save(source, c_env)
        store = json.loads(Path(path).read_text(encoding="utf-8"))
        assert store["sequence"] == 31 and store["digest"] == C.catalog_digest(base) and store["digest"]
        first = C.ComponentCatalogCache(tmp / "ccache", C_TRUST).load(source)
        assert first["state"] == "valid" and first["sequence"] == store["sequence"] == 31
        assert first["digest"] == store["digest"] == C.catalog_digest(base)
        assert [i["id"] for i in first["catalog"]["items"]] == [i["id"] for i in base["items"]]
        before = Path(path).read_bytes()
        old, old_env = c_payload("scenarios/boards_old_sequence.json")
        assert old["sequence"] == 30
        try:
            C.fetch_component_catalog(write_env(tmp / "old.json", old_env), trust=C_TRUST, previous_sequence=31,
                                      previous_digest=first["digest"], return_envelope=True)
            raise AssertionError("low sequence accepted")
        except C.ComponentError as exc:
            assert exc.code == "catalog_rollback", (exc.code, str(exc))
        assert Path(path).read_bytes() == before
        again = C.ComponentCatalogCache(tmp / "ccache", C_TRUST).load(source)
        assert again["state"] == "valid" and again["sequence"] == 31 and again["digest"] == store["digest"]
        # ZH: 自有临时密钥样本：同序号异内容、过期、无效签名都不得替换最后有效缓存。 EN: Ephemeral-key samples: same-sequence mutation, expiry and bad signature must never replace the last valid cache.
        own = copy.deepcopy(base); own["sequence"] = 41; own["expires_at"] = "2027-06-30T23:59:59Z"
        own_cache = C.ComponentCatalogCache(tmp / "owncache", OWN_TRUST)
        own_source = "https://updates.invalid/own/boards/catalog.json"
        own_path = own_cache.save(own_source, own_env(own))
        own_before = Path(own_path).read_bytes()
        own_first = C.ComponentCatalogCache(tmp / "owncache", OWN_TRUST).load(own_source)
        assert own_first["state"] == "valid" and own_first["sequence"] == 41 and own_first["digest"] == C.catalog_digest(own)
        same = copy.deepcopy(own)
        same["items"][0]["notes"]["zh-CN"] += "（同序号修改）"
        assert C.catalog_digest(same) != C.catalog_digest(own)
        try:
            C.catalog_sequence_guard(own, same)
            raise AssertionError("same sequence mutation accepted")
        except C.ComponentError as exc:
            assert exc.code == "catalog_conflict"
        try:
            C.fetch_component_catalog(write_env(tmp / "same.json", own_env(same)), trust=OWN_TRUST,
                                      previous_sequence=41, previous_digest=own_first["digest"], return_envelope=True)
            raise AssertionError("same sequence mutation fetched")
        except C.ComponentError as exc:
            assert exc.code == "catalog_conflict", exc.code
        low = copy.deepcopy(own); low["sequence"] = 40
        try:
            C.fetch_component_catalog(write_env(tmp / "low.json", own_env(low)), trust=OWN_TRUST,
                                      previous_sequence=41, previous_digest=own_first["digest"], return_envelope=True)
            raise AssertionError("own low sequence accepted")
        except C.ComponentError as exc:
            assert exc.code == "catalog_rollback"
        expired = copy.deepcopy(own); expired["sequence"] = 42; expired["issued_at"] = "2020-01-01T00:00:00Z"; expired["expires_at"] = "2021-01-01T00:00:00Z"
        try:
            C.fetch_component_catalog(write_env(tmp / "expired.json", own_env(expired)), trust=OWN_TRUST,
                                      previous_sequence=41, previous_digest=own_first["digest"], return_envelope=True)
            raise AssertionError("expired catalog fetched")
        except C.ComponentError as exc:
            assert exc.code == "expired_catalog", exc.code
        try:
            own_cache.save(own_source, own_env(expired))
            raise AssertionError("expired catalog saved")
        except C.ComponentError as exc:
            assert exc.code == "expired_catalog", exc.code
        bad = own_env(own)
        import base64
        sig = bytearray(base64.b64decode(bad["sig_b64"])); sig[0] ^= 1; bad["sig_b64"] = base64.b64encode(bytes(sig)).decode("ascii")
        try:
            own_cache.save(own_source, bad)
            raise AssertionError("bad signature saved")
        except Exception:
            pass
        bad_schema = copy.deepcopy(own); bad_schema["schema"] = 2
        try:
            own_cache.save(own_source, own_env(bad_schema))
            raise AssertionError("bad schema saved")
        except Exception:
            pass
        assert Path(own_path).read_bytes() == own_before
        final = C.ComponentCatalogCache(tmp / "owncache", OWN_TRUST).load(own_source)
        assert final["state"] == "valid" and final["sequence"] == 41 and final["digest"] == C.catalog_digest(own)
        assert C.ComponentCatalogCache(tmp / "owncache", OWN_TRUST).load("https://updates.invalid/other.json")["state"] == "missing"
        assert C.ComponentCatalogCache(tmp / "owncache", OWN_TRUST).load(own_source)["digest"] == final["digest"]
        calls = []
        def no_fetcher(url):
            calls.append(url); return own_env(own)
        try:
            C.fetch_component_catalog("https://updates.invalid/own/boards/catalog.json", trust=OWN_TRUST, fetcher=no_fetcher, allow_network=False)
            raise AssertionError("unauthorised fetch succeeded")
        except C.ComponentError as exc:
            assert exc.code == "no_network"
        assert calls == []
        corrupt_dir = tmp / "corrupt"; corrupt = C.ComponentCatalogCache(corrupt_dir, OWN_TRUST); cp = corrupt.save("x", own_env(own)); Path(cp).write_text("{broken", encoding="utf-8")
        bad_load = C.ComponentCatalogCache(corrupt_dir, OWN_TRUST).load("x")
        assert bad_load["state"] == "error" and bad_load["reason"] == "cache_invalid" and bad_load["catalog"] is None
        assert C.ComponentCatalogCache(tmp / "owncache", OWN_TRUST).load(own_source)["state"] == "valid"
        return "C seq31 write→new-instance read; low/same/expired/invalid keep last valid cache; corrupt/source-change/offline isolated"


def test_component_multi_revision_and_legacy_migration():
    with tempfile.TemporaryDirectory() as td:
        data = Path(td) / "comp"
        mgr = C.ComponentManager(data, trust=C_TRUST)
        p_v1 = FIX / "distribution/assets/boards/SIMTEST-V1-support-1.2.0.arboard"
        p_v1b = FIX / "distribution/assets/boards/SIMTEST-V1-beta-support.arboard"
        p_v2 = FIX / "distribution/assets/boards/SIMTEST-V2-support-1.2.0.arboard"
        assert mgr.install_archive(p_v1)["active_version"] == "1.2.0"
        assert mgr.install_archive(p_v1b, allow_beta=True)["active_version"] == "1.3.0-beta.1"
        assert mgr.install_archive(p_v2)["active_version"] == "1.2.0"
        def q(revision, app="1.2.0"):
            return mgr.resolve_board(4242, revision, source="sim", map_id=77, rows=4, cols=4, app_version=app)
        ext = {r["identity"]: r for r in mgr.list_components() if r["source"] == "external"}
        assert set(ext) == {"SIMTEST@V1", "SIMTEST@V2"}, ext.keys()
        assert ext["SIMTEST@V1"]["version"] == "1.3.0-beta.1" and ext["SIMTEST@V1"]["previous_version"] == "1.2.0"
        assert ext["SIMTEST@V2"]["version"] == "1.2.0"
        r1 = q("V1"); r2 = q("V2")
        assert r1["ok"] and r1["version"] == "1.3.0-beta.1" and r1["identity"] == "SIMTEST@V1", r1
        assert r2["ok"] and r2["version"] == "1.2.0" and r2["identity"] == "SIMTEST@V2", r2
        old_dirs = list((mgr.root / "SIMTEST" / "V1").glob("*"))
        assert old_dirs and all(p.is_dir() for p in old_dirs)
        assert mgr.acquire_lock("SIMTEST@V1", "test") is True
        for action in (lambda: mgr.disable("SIMTEST", "V1"), lambda: mgr.rollback("SIMTEST", "V1"), lambda: mgr.uninstall("SIMTEST", "V1")):
            try:
                action(); raise AssertionError("locked V1 action accepted")
            except C.ComponentError as exc:
                assert exc.code == "component_locked", exc.code
        assert mgr.disable("SIMTEST", "V2") is True
        assert not q("V2")["ok"] and q("V1")["ok"]
        assert mgr.enable("SIMTEST", "V2") is True
        mgr.release_lock("SIMTEST@V1", "test")
        assert mgr.rollback("SIMTEST", "V1") == "1.2.0"
        assert q("V1")["version"] == "1.2.0" and q("V2")["version"] == "1.2.0"
        assert mgr.uninstall("SIMTEST", "V2") is True
        assert not q("V2")["ok"] and q("V1")["ok"]
        assert mgr.disable("SIMTEST", "V1") is True and not q("V1")["ok"]
        assert mgr.enable("SIMTEST", "V1") is True and q("V1")["ok"]
        assert mgr.uninstall("SIMTEST", "V1") is True and not q("V1")["ok"]
        inst = mgr.installed_versions(); assert not inst
    with tempfile.TemporaryDirectory() as td:
        data = Path(td) / "legacy"
        mgr = C.ComponentManager(data, trust=C_TRUST)
        mgr.install_archive(FIX / "distribution/assets/boards/SIMTEST-V1-support-1.2.0.arboard")
        rec = mgr.registry["components"]["SIMTEST@V1"]
        ent = dict(rec["current"]); dirname = Path(ent["dir"]).name
        src = mgr.root / "SIMTEST" / "V1" / dirname; dest = mgr.root / "SIMTEST" / dirname
        shutil.move(str(src), str(dest))
        ent["dir"] = dirname
        old = {"schema": 1, "components": {"SIMTEST": {"enabled": True, "current": ent, "previous": None, "pending": None}}}
        (mgr.root / "registry.json").write_text(json.dumps(old, ensure_ascii=False), encoding="utf-8")
        try:
            (mgr.root / "registry.bak").unlink()
        except OSError:
            pass
        mgr2 = C.ComponentManager(data, trust=C_TRUST)
        assert mgr2.registry.get("schema") == 2 and "SIMTEST@V1" in mgr2.registry["components"]
        assert any("migrated" in r for r in mgr2.recovered), mgr2.recovered
        r = mgr2.resolve_board(4242, "V1", source="sim", map_id=77, rows=4, cols=4, app_version="1.2.0")
        assert r["ok"] and r["source"] == "external" and r["version"] == "1.2.0" and r["identity"] == "SIMTEST@V1", r
        assert (mgr2.root / "SIMTEST" / dirname / "manifest.json").is_file()
        return "V1/V2 coexist; lock/disable/rollback/uninstall isolated; legacy schema1 + legacy directory migrates and resolves"


def test_catalog_package_cross_check_and_revocation():
    base, c_env = c_payload("distribution/boards/catalog.json")
    item = copy.deepcopy(next(i for i in base["items"] if i["id"] == "simtest-v1-support" and i["version"] == "1.2.0" and i["channel"] == "stable"))
    ctx = C.validate_component_archive_bytes((FIX / "distribution/assets/boards/SIMTEST-V1-support-1.2.0.arboard").read_bytes(),
                                             trust=C_TRUST, host_version="1.1.0", host_protocol="1.0", builtin_schemes=load_builtin().schemes)
    ok, reasons = C.package_matches_catalog_item(ctx, item)
    assert ok and reasons == [], reasons
    mutations = {"host_min": ("host_min", "1.0.0"), "host_max": ("host_max", "9.99.0"), "host": ("host_max", "1.50.0"),
                 "fw_min": ("firmware_min", "0.9.0"), "fw_max": ("firmware_max", "1.50.0"), "maps": ("map_ids", [78]),
                 "scheme": ("scheme_id", "ctia_time"), "protocol": ("protocol_range", ["1.0", "1.1"]),
                 "version": ("version", "9.9.9"), "package": ("id", "other-id"), "revision": ("board_revision", "V2"),
                 "board": ("board_id", "OTHER"), "channel": ("channel", "beta"), "model": ("board_model", 4243)}
    for name, (field, value) in mutations.items():
        bad = copy.deepcopy(item); bad[field] = value
        ok2, why2 = C.package_matches_catalog_item(ctx, bad)
        assert not ok2 and why2, (name, ok2, why2)
    # ZH: 目录撤回/过滤。 EN: Catalog revocation/filtering.
    revoked, _env = c_payload("scenarios/boards_revoked.json")
    C.validate_component_catalog(revoked)
    target = next(i for i in revoked["items"] if i["id"] == "simtest-v1-support" and i["version"] == "1.2.0")
    assert C.component_catalog_item_state(revoked, target) == "revoked" and not C.component_catalog_item_eligible(revoked, target)
    assert target not in C.component_catalog_effective_items(revoked)
    assert C.component_catalog_item_state(base, item) == "published"
    assert item in C.component_catalog_effective_items(base)
    return "board/revision/model/package/version/channel/scheme/maps/protocol/host/firmware mismatches rejected; revoked items filtered"


def test_software_filename_and_platform_states():
    assert S._version_tokens("SIMTEST-V1-support-1.3.0-beta.1.arboard", filename=True) == ["1.3.0-beta.1"]
    assert S._version_tokens("ArrayReader-1.13.0-beta.10-win-x64-installer.bin", filename=True) == ["1.13.0-beta.10"]
    assert S._version_tokens("ArrayReader-1.12.0-win-x64-portable.bin", filename=True) == ["1.12.0"]
    boards_doc, _boards_env = c_payload("distribution/boards/catalog.json")
    boards_doc = copy.deepcopy(boards_doc)
    b_ok = copy.deepcopy(boards_doc)
    bi = next(i for i in b_ok["items"] if i["channel"] == "beta" and i["version"] == "1.3.0-beta.1")
    bi["assets"][0]["filename"] = "SIMTEST-V1-support-1.3.0-beta.1.arboard"
    C.validate_component_catalog(b_ok)
    b_bad = copy.deepcopy(boards_doc)
    bi2 = next(i for i in b_bad["items"] if i["channel"] == "beta" and i["version"] == "1.3.0-beta.1")
    bi2["assets"][0]["filename"] = "SIMTEST-V1-support-1.4.0.arboard"
    try:
        C.validate_component_catalog(b_bad); raise AssertionError("component filename version conflict accepted")
    except C.ComponentError as exc:
        assert exc.code == "tag_conflict", exc.code
    stable, _ = c_payload("distribution/software/stable.json")
    sw_bad = copy.deepcopy(stable); sit = next(i for i in sw_bad["items"] if i["version"] == "1.12.0")
    sit["assets"][0]["filename"] = "ArrayReader-1.13.0-win-x64-portable.bin"
    try:
        S.validate_software_catalog(sw_bad); raise AssertionError("software filename version conflict accepted")
    except S.SoftwareError as exc:
        assert exc.code == "tag_conflict" or exc.code == "", exc.code
    pi = {"os": "Windows", "arch": "x64", "os_version": "10.0.22631", "install_form": "portable"}
    now = datetime(2026, 12, 27, tzinfo=timezone.utc)
    for form in ("portable", "installer"):
        d = S.evaluate(stable, current_version="1.1.0", channel="stable", pinfo=dict(pi, install_form=form), protocol="1.0", now_utc=now)
        assert d["state"] == "update_available" and d["target"]["version"] == "1.12.0", (form, d["state"])
    d = S.evaluate(stable, current_version="1.1.0", channel="stable", pinfo=dict(pi, install_form="source"), protocol="1.0", now_utc=now)
    assert d["state"] == "up_to_date" and d["target"] is None and d["reason"] == "no_platform_asset" and d["asset_state"] == "no_platform_asset", d
    d = S.evaluate(stable, current_version="1.1.0", channel="stable", pinfo=dict(pi, os="Linux", arch="riscv64", install_form="portable"), protocol="1.0", now_utc=now)
    assert d["state"] == "up_to_date" and d["reason"] == "no_platform_asset" and d["asset_state"] == "no_platform_asset", d
    d0 = S.evaluate(stable, current_version="1.12.0", channel="stable", pinfo=pi, protocol="1.0", now_utc=now)
    assert d0["state"] == "up_to_date" and d0["reason"] == "" and not d0.get("asset_state"), d0
    had = hasattr(S.sys, "frozen"); old_frozen = getattr(S.sys, "frozen", None)
    try:
        S.sys.frozen = True
        assert S.default_platform_info()["install_form"] == "portable"
        S.sys.frozen = False
        assert S.default_platform_info()["install_form"] == "source"
    finally:
        if had:
            S.sys.frozen = old_frozen
        else:
            try:
                delattr(S.sys, "frozen")
            except Exception:
                pass
    with mock.patch.object(S.sys, "platform", "darwin"), mock.patch.object(S._platform, "machine", lambda: "arm64"), mock.patch.object(S._platform, "version", lambda: "14.0"):
        mac = S.default_platform_info()
        assert mac["os"] == "macOS" and mac["arch"] == "arm64" and mac["install_form"] == "source", mac
    return "beta.1 versioned .arboard accepted, real conflicts rejected; portable/installer update, source/no-platform distinct; injected frozen/platform probes"


def test_public_downloader_no_settings_side_effects():
    stable, _ = c_payload("distribution/software/stable.json")
    it = next(i for i in stable["items"] if i["version"] == "1.12.0")
    asset = copy.deepcopy(next(a for a in it["assets"] if a["install_form"] == "portable"))
    class Dummy:
        def __init__(self): self.d = {}
        def value(self, k, default=None): return self.d.get(k, default)
        def setValue(self, k, v): self.d[k] = v
        def sync(self): pass
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td); qs = Dummy()
        svc = S.SoftwareUpdateService(qs, tmp / "swcache", trust=OWN_TRUST)
        svc.configure(source=str(FIX / "distribution/software/stable.json"), channel="beta", allow_network=False)
        before = dict(qs.d); chan = svc.channel; source = svc.source; skip = dict(svc.skip)
        out1 = S.download_verified_asset(asset, tmp / "dl1", source=str(FIX / "distribution/software/stable.json"), allow_network=False)
        assert out1.is_file() and out1.stat().st_size == asset["bytes"] and hashlib.sha256(out1.read_bytes()).hexdigest() == asset["sha256"]
        assert dict(qs.d) == before and svc.channel == chan and svc.source == source and svc.skip == skip
        out2 = svc.download_asset(asset, tmp / "dl2")
        assert out2.is_file() and hashlib.sha256(out2.read_bytes()).hexdigest() == asset["sha256"]
        assert dict(qs.d) == before and svc.channel == chan and svc.source == source and svc.skip == skip
        return "public downloader and service download leave settings/service source/channel/skip untouched"


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for name, fn in (("component_cache_persistence_and_guards", test_component_cache_persistence_and_guards),
                     ("component_multi_revision_and_legacy_migration", test_component_multi_revision_and_legacy_migration),
                     ("catalog_package_cross_check_and_revocation", test_catalog_package_cross_check_and_revocation),
                     ("software_filename_and_platform_states", test_software_filename_and_platform_states),
                     ("public_downloader_no_settings_side_effects", test_public_downloader_no_settings_side_effects)):
        note(name, fn)
    ok = all(v["passed"] for v in RES.values())
    out = {"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES), "results": RES}
    (OUT / "rework_core_test_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"], "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
