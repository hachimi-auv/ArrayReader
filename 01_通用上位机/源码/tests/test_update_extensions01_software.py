"""ZH: 更新扩展01 软件更新服务专项测试：语义版本、通道、平台、24h/重启、并发、缓存、重放、下载失败清理。
EN: Update/Extensions 01 software-service tests: SemVer, channels, platform, 24h/restart, concurrency, cache, replay and failed-download cleanup.

运行：python -B tests/test_update_extensions01_software.py；测试密钥仅在进程内临时生成，不写入产品信任。
"""
from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import threading
import time
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
sys.path.insert(0, str(SRC))
OUT = ROOT / "08_验证" / "待复验" / "更新扩展01" / "host" / "evidence"

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from PySide6.QtCore import QSettings

from arrayreader import firmware as F
from arrayreader import software_update as S
from arrayreader.semver import parse_semver
from arrayreader.version import PROTOCOL_VERSION

KEY = Ed25519PrivateKey.generate()
PUB = KEY.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
TRUST = {"environment": "test", "keys": {"test-key-1": PUB}}
PINFO = {"os": "Windows", "arch": "x64", "os_version": "10.0.22631", "install_form": "portable"}
PAYLOAD = b"simulated-software-asset-bytes-not-an-installer"
NOW = 1_000_000.0
RES = {}


def run(name, fn):
    try:
        RES[name] = {"passed": True, "detail": fn() or ""}
    except Exception as exc:
        RES[name] = {"passed": False, "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()}


def env_for(payload, kind="catalog", key=KEY, key_id="test-key-1", environment="test"):
    return F.make_envelope(kind, environment, key_id, payload, key)


def make_item(version="1.2.0", channel="stable", status="published", asset_os="Windows", asset_arch="x64",
              install_form="portable", data=PAYLOAD, min_os="10.0", proto="1.0-1.0", sha=None, url=None,
              notes=None, item_id=None, filename=None, extra=None, assets=None):
    if assets is None:
        fn = filename or ("ArrayReader-%s-win-x64.bin" % version)
        assets = [{"filename": fn, "url": url or ("assets/" + fn), "bytes": len(data),
                   "sha256": sha or hashlib.sha256(data).hexdigest(), "format": "simulated-bin",
                   "os": asset_os, "arch": asset_arch, "install_form": install_form, "min_os": min_os,
                   "protocol_range": proto}]
    it = {"id": item_id or ("software-test-" + channel), "version": version, "channel": channel,
          "status": status, "notes": notes or {"zh-CN": "测试变更说明 " + version, "en-US": "Test release notes " + version},
          "assets": assets}
    if extra:
        it.update(extra)
    return it


def make_catalog(items, channel="stable", sequence=5, issued="2026-01-01T00:00:00Z", expires="2027-01-01T00:00:00Z",
                 revoked=None, extra=None):
    doc = {"schema": 1, "kind": "software", "channel": channel, "sequence": sequence, "issued_at": issued,
           "expires_at": expires, "items": items, "revoked": revoked or []}
    if extra:
        doc.update(extra)
    return doc


def settings_for(tmp):
    return QSettings(str(Path(tmp) / "settings.ini"), QSettings.IniFormat)


def make_service(tmp, fetcher, *, channel="stable", allow_network=True,
                 source="https://updates.invalid/software/stable.json", trust=TRUST, now=None,
                 current="1.1.0", pinfo=None, protocol=PROTOCOL_VERSION, timeout=5.0,
                 cache_dir=None, settings=None):
    qs = settings if settings is not None else settings_for(tmp)
    svc = S.SoftwareUpdateService(qs, cache_dir or (Path(tmp) / "cache"), host_version=current,
                                  trust=trust, fetcher=fetcher, platform_info=pinfo or PINFO,
                                  protocol=protocol, now_fn=now or (lambda: NOW), timeout=timeout)
    svc.configure(channel=channel, allow_network=allow_network, source=source)
    return svc, qs


def done_check(svc, timeout=3.0):
    ok = svc.wait_check(timeout)
    assert ok, "check did not finish within bounded timeout"
    return svc.decision()


def test_semver_cases():
    assert parse_semver("1.3.0-beta.10") > parse_semver("1.3.0-beta.2")
    assert parse_semver("1.3.0") > parse_semver("1.3.0-beta.10")
    assert parse_semver("1.10.0") > parse_semver("1.9.0")
    cat = make_catalog([make_item("1.3.0-beta.2", "beta"), make_item("1.3.0-beta.10", "beta")], channel="beta")
    d = S.evaluate(cat, current_version="1.2.0", channel="beta", pinfo=PINFO, protocol="1.0", now_utc=datetime(2026, 6, 1, tzinfo=timezone.utc))
    assert d["state"] == "update_available" and d["target"]["version"] == "1.3.0-beta.10", d
    cat2 = make_catalog([make_item("1.3.0", "stable"), make_item("1.3.0-beta.10", "beta")], channel="beta")
    d2 = S.evaluate(cat2, current_version="1.2.0", channel="beta", pinfo=PINFO, protocol="1.0", now_utc=datetime(2026, 6, 1, tzinfo=timezone.utc))
    assert d2["target"]["version"] == "1.3.0" and d2["target"]["channel"] == "stable", d2
    cat3 = make_catalog([make_item("1.10.0", "stable"), make_item("1.9.0", "stable")])
    d3 = S.evaluate(cat3, current_version="1.8.0", channel="stable", pinfo=PINFO, protocol="1.0", now_utc=datetime(2026, 6, 1, tzinfo=timezone.utc))
    assert d3["target"]["version"] == "1.10.0", d3
    return "beta.10>beta.2, final>prerelease, 1.10>1.9"


def test_catalog_validation():
    S.validate_software_catalog(make_catalog([make_item()]))
    bad_cases = {}
    docs = {}
    docs["schema"] = make_catalog([make_item()], extra={"schema": 2})
    docs["kind"] = make_catalog([make_item()], extra={"kind": "firmware"})
    docs["duplicate_item"] = make_catalog([make_item(), make_item()])
    docs["duplicate_asset"] = make_catalog([make_item(assets=[
        make_item()["assets"][0], dict(make_item()["assets"][0])])])
    docs["missing_notes"] = make_catalog([make_item(notes={"zh-CN": "中文", "en-US": "  "})])
    docs["bad_sha"] = make_catalog([make_item(sha="xyz")])
    docs["unsafe_filename"] = make_catalog([make_item(filename="../evil.bin")])
    docs["tag_conflict"] = make_catalog([make_item(version="1.2.0", extra={"tag": "v1.3.0"})])
    docs["filename_conflict"] = make_catalog([make_item(version="1.2.0", filename="ArrayReader-1.3.0-win-x64.bin")])
    docs["prerelease_flag"] = make_catalog([make_item(version="1.2.0", extra={"prerelease": True})])
    docs["bad_time"] = make_catalog([make_item()], issued="2026-02-01T00:00:00Z", expires="2026-01-01T00:00:00Z")
    docs["bad_protocol"] = make_catalog([make_item(proto=None)])
    docs["no_assets"] = make_catalog([make_item(assets=[])])
    for nm, doc in docs.items():
        try:
            S.validate_software_catalog(doc)
            raise AssertionError("accepted bad catalog: " + nm)
        except S.SoftwareError as exc:
            bad_cases[nm] = exc.code
    try:
        S.validate_software_catalog(make_catalog([make_item(channel="beta")], channel="beta"), expected_channel="stable")
        raise AssertionError("channel mismatch accepted")
    except S.SoftwareError as exc:
        bad_cases["channel_mismatch"] = exc.code
    return bad_cases


def test_platform_and_status_matrix():
    future = datetime(2026, 6, 1, tzinfo=timezone.utc)
    base = make_item("1.2.0")
    cases = [
        ({"os": "macOS"}, "up_to_date"), ({"arch": "arm64"}, "up_to_date"),
        ({"install_form": "source"}, "up_to_date"), ({"protocol": "2.0"}, "up_to_date"),
        ({"os_version": "6.1"}, "up_to_date"), ({}, "update_available")]
    out = {}
    for pinfo, want in cases:
        d = S.evaluate(make_catalog([base]), current_version="1.1.0", channel="stable", pinfo=dict(PINFO, **pinfo),
                       protocol=pinfo.get("protocol", "1.0"), now_utc=future)
        assert d["state"] == want, (pinfo, d["state"], d["reason"])
        out[str(pinfo)] = d["state"]
    for status in ("internal", "archived", "draft", "withdrawn", "revoked"):
        d = S.evaluate(make_catalog([make_item(status=status)]), current_version="1.1.0", channel="stable", pinfo=PINFO, protocol="1.0", now_utc=future)
        assert d["state"] == "up_to_date", (status, d["state"])
    d = S.evaluate(make_catalog([make_item()], revoked=[{"id": "software-test-stable", "version": "1.2.0"}]),
                   current_version="1.1.0", channel="stable", pinfo=PINFO, protocol="1.0", now_utc=future)
    assert d["state"] == "up_to_date"
    d = S.evaluate(make_catalog([make_item("1.2.0-beta.3", "beta")]), current_version="1.1.0", channel="stable", pinfo=PINFO, protocol="1.0", now_utc=future)
    assert d["state"] == "up_to_date"
    d = S.evaluate(make_catalog([make_item("1.2.0-beta.3", "beta")], channel="beta"), current_version="1.1.0", channel="beta", pinfo=PINFO, protocol="1.0", now_utc=future)
    assert d["state"] == "update_available"
    return out


def test_beta_switch_waiting_and_cross_channel():
    future = datetime(2026, 6, 1, tzinfo=timezone.utc)
    cat_beta = make_catalog([make_item("1.4.0", "stable"), make_item("1.4.0-beta.2", "beta")], channel="beta")
    d_beta = S.evaluate(cat_beta, current_version="1.4.0-beta.2", channel="beta", pinfo=PINFO, protocol="1.0", now_utc=future)
    assert d_beta["state"] == "update_available" and d_beta["target"]["version"] == "1.4.0" and d_beta["target"]["channel"] == "stable"
    cat_stable = make_catalog([make_item("1.4.0", "stable")], channel="stable")
    d_stable = S.evaluate(cat_stable, current_version="1.4.0-beta.2", channel="stable", pinfo=PINFO, protocol="1.0", now_utc=future)
    assert d_stable["state"] == "update_available" and d_stable["target"]["version"] == "1.4.0", d_stable
    cat_old = make_catalog([make_item("1.3.0", "stable")], channel="stable")
    d_wait = S.evaluate(cat_old, current_version="1.5.0-beta.2", channel="stable", pinfo=PINFO, protocol="1.0", now_utc=future)
    assert d_wait["state"] == "waiting_for_stable" and d_wait["target"] is None, d_wait
    cat_old_beta = make_catalog([make_item("1.3.0", "stable")], channel="beta")
    d_no_down = S.evaluate(cat_old_beta, current_version="1.5.0-beta.2", channel="beta", pinfo=PINFO, protocol="1.0", now_utc=future)
    assert d_no_down["state"] == "up_to_date" and d_no_down["target"] is None, d_no_down
    return "beta sees newer stable 1.4.0; installed beta 1.5.0-beta.2 on stable waits, never downgrades"


def test_skip_and_restore():
    future = datetime(2026, 6, 1, tzinfo=timezone.utc)
    cat = make_catalog([make_item("1.2.0"), make_item("1.3.0")])
    d = S.evaluate(cat, current_version="1.1.0", channel="stable", pinfo=PINFO, protocol="1.0", skipped={"stable": "1.3.0"}, now_utc=future)
    assert d["state"] == "update_available" and d["target"]["version"] == "1.2.0", d
    cat2 = make_catalog([make_item("1.3.0")])
    d2 = S.evaluate(cat2, current_version="1.1.0", channel="stable", pinfo=PINFO, protocol="1.0", skipped={"stable": "1.3.0"}, now_utc=future)
    assert d2["state"] == "skipped" and d2["target"] is None and d2["reason"] == "1.3.0", d2
    cat_beta = make_catalog([make_item("1.3.0", "stable")], channel="beta")
    d3 = S.evaluate(cat_beta, current_version="1.1.0", channel="beta", pinfo=PINFO, protocol="1.0", skipped={"stable": "1.3.0"}, now_utc=future)
    assert d3["state"] == "update_available" and d3["target"]["version"] == "1.3.0"
    d4 = S.evaluate(cat2, current_version="1.1.0", channel="stable", pinfo=PINFO, protocol="1.0", now_utc=future)
    assert d4["state"] == "update_available"
    return "skip is version+channel only; higher version still shown; other channel unaffected"


def test_warnings_requires():
    future = datetime(2026, 6, 1, tzinfo=timezone.utc)
    it = make_item("1.2.0", extra={"requires_components": [{"id": "TST", "min_version": "1.2.0"}]})
    cat = make_catalog([it])
    d = S.evaluate(cat, current_version="1.1.0", channel="stable", pinfo=PINFO, protocol="1.0",
                   installed_components={"TST": "1.0.0"}, now_utc=future)
    assert d["state"] == "update_available" and d["warnings"] and d["warnings"][0]["id"] == "TST", d
    d2 = S.evaluate(cat, current_version="1.1.0", channel="stable", pinfo=PINFO, protocol="1.0",
                    installed_components={"TST": "1.2.0"}, now_utc=future)
    assert d2["warnings"] == []
    return d["warnings"]


def test_expired_rejected():
    d = S.evaluate(make_catalog([make_item()], expires="2026-01-02T00:00:00Z"), current_version="1.1.0", channel="stable",
                   pinfo=PINFO, protocol="1.0", now_utc=datetime(2026, 6, 1, tzinfo=timezone.utc))
    assert d["state"] == "expired_catalog" and d["target"] is None and d["expired"], d
    return "expired catalog is never 'up to date'"


def test_no_network_zero_requests():
    with tempfile.TemporaryDirectory() as tmp:
        calls = []
        def fetcher(url):
            calls.append(url)
            return json.dumps(env_for(make_catalog([make_item()]))).encode("utf-8")
        svc, _qs = make_service(tmp, fetcher, allow_network=False)
        assert svc.check_async(manual=True) is False
        assert calls == [], calls
        assert svc.error == "no_network"
        d = svc.decision()
        assert d["state"] == "network_disabled" and d["cached"] is False and d["last_success"] == 0
        assert d.get("target") is None
        return "zero fetcher calls; state=network_disabled"


def test_24h_restart_manual_and_time_shift():
    with tempfile.TemporaryDirectory() as tmp:
        now = [NOW]
        calls = []
        def fetcher(url):
            calls.append(url)
            return json.dumps(env_for(make_catalog([make_item()], expires="2027-01-01T00:00:00Z"))).encode("utf-8")
        svc, qs = make_service(tmp, fetcher, now=lambda: now[0])
        assert svc.check_async(manual=False) is True
        d = done_check(svc)
        assert d["state"] == "update_available" and d["target"]["version"] == "1.2.0", d
        assert len(calls) == 1
        assert svc.check_async(manual=False) is False and len(calls) == 1
        assert svc.check_async(manual=True) is True
        done_check(svc)
        assert len(calls) == 2
        now[0] += 23 * 3600
        assert svc.check_async(manual=False) is False and len(calls) == 2
        now[0] += 3601
        assert svc.check_async(manual=False) is True
        done_check(svc)
        assert len(calls) == 3
        first_success = svc.last_success
        qs2 = settings_for(tmp)
        now2 = [now[0] + 23 * 3600]
        calls.clear()
        svc2, _ = make_service(tmp, fetcher, now=lambda: now2[0], settings=qs2)
        assert svc2.channel == "stable" and svc2.allow_network is True and svc2.source.endswith("stable.json")
        assert svc2.check_async(manual=False) is False and calls == []
        assert svc2.last_success >= first_success
        d2 = svc2.decision()
        assert d2["state"] in ("update_available", "cached") and d2["cached"] is True
        now2[0] += 3601
        assert svc2.check_async(manual=False) is True
        done_check(svc2)
        assert len(calls) == 1
        return "checked at t0, blocked t0+23h across restart, allowed at t0+24h, manual bypass"


def test_concurrency_coalesce_timeout():
    with tempfile.TemporaryDirectory() as tmp:
        entered = threading.Event(); release = threading.Event(); calls = []
        def fetcher(url):
            calls.append(url)
            entered.set()
            release.wait(5)
            return json.dumps(env_for(make_catalog([make_item()]))).encode("utf-8")
        svc, _ = make_service(tmp, fetcher, timeout=0.1)
        assert svc.check_async(manual=True) is True
        assert entered.wait(2), "fetcher not entered"
        assert svc.check_async(manual=True) is False
        svc.check_async(manual=True)
        assert svc.coalesced == 2, svc.coalesced
        assert len(calls) == 1
        t0 = time.monotonic()
        assert svc.wait_check(0.05) is False
        assert time.monotonic() - t0 < 1.0
        assert svc.decision()["state"] == "checking"
        release.set()
        assert svc.wait_check(2) is True
        assert len(calls) == 1
        assert svc.decision()["state"] == "update_available"
        return "single request, coalesced=2, bounded wait returned while running"


def test_generation_invalidation():
    with tempfile.TemporaryDirectory() as tmp:
        entered = threading.Event(); release = threading.Event(); calls = []
        holder = {"block": True}
        def fetcher(url):
            calls.append(url)
            if holder["block"]:
                entered.set(); release.wait(5)
            return json.dumps(env_for(make_catalog([make_item("1.3.0")], sequence=6))).encode("utf-8")
        svc, _ = make_service(tmp, fetcher)
        assert svc.check_async(manual=True) is True
        assert entered.wait(2)
        svc.configure(source="https://updates.invalid/other/stable.json")
        release.set()
        time.sleep(0.2)
        assert svc.catalog is None and svc.checking is False, (svc.catalog, svc.checking)
        assert svc.decision()["state"] in ("not_checked", "error")
        svc.configure(source="https://updates.invalid/software/stable.json")
        holder["block"] = False
        assert svc.check_async(manual=True) is True
        d = done_check(svc)
        assert d["state"] == "update_available" and d["target"]["version"] == "1.3.0", d
        svc.cache_dir = None
        svc.catalog = None
        svc.configure(allow_network=True)
        holder["block"] = True
        entered.clear(); release.clear(); calls.clear()
        assert svc.check_async(manual=True) is True
        assert entered.wait(2)
        svc.configure(allow_network=False)
        release.set()
        time.sleep(0.2)
        assert svc.decision()["state"] == "network_disabled", svc.decision()["state"]
        assert svc.catalog is None
        entered.clear(); release.clear(); calls.clear()
        svc.configure(channel="beta", allow_network=True)
        holder["block"] = True
        entered.clear(); release.clear()
        assert svc.check_async(manual=True) is True
        entered.wait(2)
        svc.configure(channel="stable")
        release.set()
        time.sleep(0.2)
        assert svc.catalog is None and svc.decision()["state"] in ("not_checked", "error")
        return "source/channel/network switches discard in-flight results"


def test_cache_offline_corrupt_and_signature():
    with tempfile.TemporaryDirectory() as tmp:
        calls = []
        def fetcher(url):
            calls.append(url)
            return json.dumps(env_for(make_catalog([make_item()], expires="2027-01-01T00:00:00Z"))).encode("utf-8")
        svc, qs = make_service(tmp, fetcher)
        assert svc.check_async(manual=True) is True
        done_check(svc)
        assert len(calls) == 1
        svc2, _ = make_service(tmp, fetcher, allow_network=False, settings=settings_for(tmp))
        d2 = svc2.decision()
        assert d2["state"] == "update_available" and d2["cached"] is True and d2["last_success"] > 0, d2
        assert len(calls) == 1
        cpath = Path(svc._identity_path())
        cpath.write_text("{broken json", encoding="utf-8")
        svc3, _ = make_service(tmp, fetcher, allow_network=False, settings=settings_for(tmp))
        d3 = svc3.decision()
        assert d3["state"] == "error" and d3["reason"] == "cache_invalid" and d3.get("target") is None, d3
        rec = json.loads(json.dumps({"source": str(svc4_source(svc2)), "channel": "stable", "fetched_at": NOW,
                                     "envelope": env_for(make_catalog([make_item()]))}))
        cpath.write_text(json.dumps(rec), encoding="utf-8")
        svc4, _ = make_service(tmp, fetcher, allow_network=False, settings=settings_for(tmp))
        assert svc4.decision()["state"] == "update_available"
        env_bad = rec["envelope"]; raw = bytearray(__import__("base64").b64decode(env_bad["sig_b64"])); raw[0] ^= 1
        env_bad["sig_b64"] = __import__("base64").b64encode(bytes(raw)).decode()
        cpath.write_text(json.dumps(rec), encoding="utf-8")
        svc5, _ = make_service(tmp, fetcher, allow_network=False, settings=settings_for(tmp))
        assert svc5.decision()["state"] == "error"
        calls.clear()
        ok = svc5.check_async(manual=True)
        assert ok is False and calls == []
        svc6, _ = make_service(tmp, fetcher, trust={"environment": "test", "keys": {}}, allow_network=True)
        assert svc6.check_async(manual=True) is False and svc6.decision()["state"] == "error"
        return "cache survives restart offline; corrupted JSON/bad signature never recommends; empty trust refuses"


def svc4_source(svc):
    return svc._meta()["source"]


def test_replay_and_sequence_conflict():
    with tempfile.TemporaryDirectory() as tmp:
        holder = {"seq": 5, "notes": "first"}
        def fetcher(url):
            return json.dumps(env_for(_seq_catalog(holder["seq"], holder["notes"]))).encode("utf-8")
        svc, _ = make_service(tmp, fetcher)
        assert svc.check_async(manual=True) is True
        d = done_check(svc)
        assert d["state"] == "update_available" and d["target"]["version"] == "1.2.0", d
        holder["seq"] = 4
        assert svc.check_async(manual=True) is True
        d = done_check(svc)
        assert d["state"] == "error" and d["reason"] == "catalog_rollback", d
        assert d["cached_decision"] and d["cached_decision"]["target"]["version"] == "1.2.0"
        holder["seq"] = 5
        holder["notes"] = "changed"
        assert svc.check_async(manual=True) is True
        d = done_check(svc)
        assert d["state"] == "error" and d["reason"] == "catalog_conflict", d
        holder["seq"] = 6
        assert svc.check_async(manual=True) is True
        d = done_check(svc)
        assert d["state"] == "update_available" and d["target"]["version"] == "1.2.0", d
        assert d["last_success"] > 0
        return "lower sequence and same-sequence mutation rejected; newer sequence accepted"


def _seq_catalog(seq, notes):
    it = make_item("1.2.0")
    it["notes"] = {"zh-CN": "说明" + notes, "en-US": "Notes " + notes}
    doc = make_catalog([it], sequence=seq)
    doc["issued_at"] = "2026-02-01T00:00:00Z"
    return doc


def test_download_success_progress_reuse():
    with tempfile.TemporaryDirectory() as tmp:
        data = b"X" * 150000 + b"simulated-asset"
        sha = hashlib.sha256(data).hexdigest()
        asset = {"filename": "ArrayReader-1.2.0-win-x64.bin", "url": "../assets/asset.bin", "bytes": len(data), "sha256": sha}
        dist = Path(tmp) / "dist"; (dist / "assets").mkdir(parents=True); (dist / "software").mkdir()
        (dist / "assets" / "asset.bin").write_bytes(data)
        svc, _ = make_service(tmp, None, allow_network=False, source=str(dist / "software" / "stable.json"))
        prog = []
        dest = Path(tmp) / "downloads"
        final = svc.download_asset(asset, dest, progress=lambda done, total: prog.append((done, total)))
        assert final.is_file() and final.read_bytes() == data
        assert prog and prog[-1] == (len(data), len(data))
        before = len(prog)
        again = svc.download_asset(asset, dest, progress=lambda d, t: prog.append((d, t)))
        assert again == final and len(prog) == before
        assert list(dest.glob("*.part-*")) == []
        return "downloaded 150 KB with progress; verified; reused without re-download"


def test_download_failures_clean():
    with tempfile.TemporaryDirectory() as tmp:
        data = b"Y" * 100000
        good = {"filename": "ArrayReader-1.2.0-win-x64.bin", "url": "assets/asset.bin", "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest()}
        dest = Path(tmp) / "dl"
        results = {}
        svc, _ = make_service(tmp, lambda url: data, allow_network=False,
                              source=str(Path(tmp) / "dist" / "software" / "stable.json"))
        for nm, asset in [
            ("sha_mismatch", dict(good, sha256="0" * 64)),
            ("size_short", dict(good, bytes=len(data) + 5)),
            ("size_long", dict(good, bytes=len(data) - 5)),
            ("unsafe", dict(good, filename="../escape.bin")),
            ("empty_name", dict(good, filename="")),
        ]:
            try:
                svc.download_asset(asset, dest)
                raise AssertionError("accepted " + nm)
            except S.SoftwareError as exc:
                results[nm] = exc.code or str(exc)
            assert not (dest / good["filename"]).exists(), nm
            assert list(dest.glob("*.part-*")) == [], nm
        cancel = threading.Event(); seen = []
        def progress(done, total):
            seen.append(done)
            cancel.set()
        try:
            svc.download_asset(good, dest, progress=progress, cancel=cancel)
            raise AssertionError("cancel ignored")
        except S.SoftwareError as exc:
            results["cancelled"] = exc.code
        assert seen and list(dest.glob("*.part-*")) == [] and not (dest / good["filename"]).exists()
        real_du = S.shutil.disk_usage
        try:
            S.shutil.disk_usage = lambda path: type("DU", (), {"free": 0, "total": 0, "used": 0})()
            try:
                svc.download_asset(good, dest)
                raise AssertionError("disk full ignored")
            except S.SoftwareError as exc:
                results["disk_full"] = exc.code
        finally:
            S.shutil.disk_usage = real_du
        assert list(dest.glob("*.part-*")) == [] and not (dest / good["filename"]).exists()
        calls = []
        svc_net, _ = make_service(tmp, None, allow_network=False)
        try:
            svc_net.download_asset(dict(good, url="https://updates.invalid/assets/a.bin"), dest)
            raise AssertionError("network download without permission")
        except S.SoftwareError as exc:
            results["no_network"] = exc.code
        assert calls == []
        return results


def test_decision_states():
    with tempfile.TemporaryDirectory() as tmp:
        svc, _ = make_service(tmp, lambda u: b"", allow_network=False, source="")
        assert svc.decision()["state"] == "no_source"
        assert svc.check_async() is False
        svc.configure(source="https://updates.invalid/stable.json", allow_network=True)
        assert svc.decision()["state"] == "not_checked"
        svc.configure(allow_network=False)
        assert svc.decision()["state"] == "network_disabled"
        svc.configure(source="/nonexistent/stable.json")
        calls = []
        svc.fetcher = lambda u: (_ for _ in ()).throw(FileNotFoundError("missing"))
        assert svc.check_async(manual=True) is True
        d = done_check(svc)
        assert d["state"] == "error" and d["reason"] == "FileNotFoundError", d
        assert "last_success" in d and "cached" in d and "last_attempt" in d
        return "no_source/not_checked/network_disabled/error distinguished; never up_to_date on failure"


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    tests = [
        ("semver_cases", test_semver_cases), ("catalog_validation", test_catalog_validation),
        ("platform_and_status_matrix", test_platform_and_status_matrix),
        ("beta_switch_waiting_and_cross_channel", test_beta_switch_waiting_and_cross_channel),
        ("skip_and_restore", test_skip_and_restore), ("warnings_requires", test_warnings_requires),
        ("expired_rejected", test_expired_rejected), ("no_network_zero_requests", test_no_network_zero_requests),
        ("24h_restart_manual_and_time_shift", test_24h_restart_manual_and_time_shift),
        ("concurrency_coalesce_timeout", test_concurrency_coalesce_timeout),
        ("generation_invalidation", test_generation_invalidation),
        ("cache_offline_corrupt_and_signature", test_cache_offline_corrupt_and_signature),
        ("replay_and_sequence_conflict", test_replay_and_sequence_conflict),
        ("download_success_progress_reuse", test_download_success_progress_reuse),
        ("download_failures_clean", test_download_failures_clean), ("decision_states", test_decision_states),
    ]
    for name, fn in tests:
        run(name, fn)
    ok = all(v["passed"] for v in RES.values())
    out = {"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES), "results": RES}
    (OUT / "software_update_test_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"],
                      "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
