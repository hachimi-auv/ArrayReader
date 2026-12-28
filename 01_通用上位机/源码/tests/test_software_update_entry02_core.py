"""ZH: 软件更新入口02 核心返修回归：官方源模式跨重启、24h 节流、旧设置迁移、过期高序号与防回退/撤回。
EN: Software update entry 02 core rework regression: official source mode across restarts, 24h throttle, legacy migration, expired higher sequences and rollback/revocation guards.
"""
from __future__ import annotations

import base64
import gc
import hashlib
import json
import sys
import tempfile
import time
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
sys.path.insert(0, str(SRC))
OUT = ROOT / "08_验证" / "待复验" / "软件更新入口02" / "host" / "evidence"

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from PySide6.QtCore import QSettings

from arrayreader import firmware as F
from arrayreader import software_update as S

KEY = Ed25519PrivateKey.generate()
PUB = KEY.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
KEY_ID = "entry02-test-key"
TRUST = {"environment": "test", "purpose": "software", "keys": {KEY_ID: PUB}}
PINFO = {"os": "Windows", "arch": "x64", "os_version": "10.0.22631", "install_form": "portable"}
RES = {}


def note(name, fn):
    "ZH: 运行一个核心用例并记录结果。\n\nEN: Run one core case and record its result."
    try:
        RES[name] = {"passed": True, "detail": fn() or {}}
    except Exception as exc:
        RES[name] = {"passed": False, "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()}


def _qsettings(folder):
    "ZH: 打开磁盘 INI QSettings；每次返回独立对象以模拟关闭后重建。\n\nEN: Open a disk INI QSettings; return a fresh object to simulate close and rebuild."
    Path(folder).mkdir(parents=True, exist_ok=True)
    return QSettings(str(Path(folder) / "settings.ini"), QSettings.IniFormat)


def _asset_doc(version, *, channel="stable", sequence=1, issued=None, expires=None):
    "ZH: 构造仅测试用的已签名目录载荷（两形态、相对资产 URL）。\n\nEN: Build a test-only signed catalog payload (two forms, relative asset URLs)."
    now = datetime.now(timezone.utc)
    issued = issued or (now - timedelta(days=1))
    expires = expires or (now + timedelta(days=30))
    assets = []
    for form, name, fmt, data in (("installer", "ArrayReader-%s-win-x64-setup.exe" % version, "exe-installer", b"entry02 installer test bytes"),
                                   ("portable", "ArrayReader-%s-win-x64.zip" % version, "zip-portable", b"entry02 portable test bytes")):
        assets.append({"filename": name, "url": "assets/" + name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
                       "format": fmt, "os": "Windows", "arch": "x64", "install_form": form, "min_os": "10.0", "protocol_range": "1.0-1.0"})
    return {"schema": 1, "kind": "software", "channel": channel, "sequence": sequence,
            "issued_at": issued.strftime("%Y-%m-%dT%H:%M:%SZ"), "expires_at": expires.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "items": [{"id": "arrayreader", "version": version, "channel": channel, "status": "published",
                       "notes": {"zh-CN": "入口02核心测试", "en-US": "Entry 02 core test"}, "assets": assets}], "revoked": []}


def _envelope(doc):
    "ZH: 用临时测试密钥签软件目录信封。\n\nEN: Sign a software catalog envelope with the temporary test key."
    return F.make_envelope("software", "test", KEY_ID, doc, KEY)


def _bytes(doc):
    "ZH: 目录信封编码为 UTF-8 JSON 字节。\n\nEN: Encode the catalog envelope as UTF-8 JSON bytes."
    return json.dumps(_envelope(doc), ensure_ascii=False).encode("utf-8")


def _official_sources():
    "ZH: 测试用已上线官方源；绝不指向真实域名。\n\nEN: Test-only launched official sources; never real domains."
    return {"stable": {"url": "https://updates.invalid/software/stable.json", "launched": True},
            "beta": {"url": "https://updates.invalid/software/beta.json", "launched": True}}


def _service(folder, *, official=None, fetcher=None, now_fn=None, trust=TRUST, source=None, allow=None):
    "ZH: 用磁盘设置建立服务；不自动注入模式或授权。\n\nEN: Build a service with disk settings; never inject mode or consent automatically."
    qs = _qsettings(folder)
    svc = S.SoftwareUpdateService(qs, Path(folder) / "cache", host_version="1.2.1", trust=trust,
                                  official_sources=_official_sources() if official is None else official,
                                  fetcher=fetcher, platform_info=PINFO, protocol="1.0", now_fn=now_fn)
    if source is not None:
        svc.configure(source=str(source), allow_network=bool(allow))
    return qs, svc


def _fetch_once(svc, manual=True):
    "ZH: 发起检查并等待线程完成。\n\nEN: Start a check and wait for the worker to finish."
    started = svc.check_async(manual=manual)
    svc.wait_check(5.0)
    return started


def test_official_mode_across_restart_throttle_and_channel_switches():
    "ZH: 仅勾选授权零请求；官方模式在重启/通道切换后保持；24h 内自动检查零请求，25h 恰好一次；每通道节流独立。\n\nEN: Consent-only makes zero requests; official mode survives restart/channel switches; auto-check makes zero requests within 24h and exactly one after 25h; throttle is per channel."
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp) / "profile"
        clock = {"now": float(int(time.time()) + 60 * 86400)}
        now_fn = lambda: clock["now"]
        calls = []
        stable_doc = _asset_doc("1.3.0", sequence=11, issued=datetime.fromtimestamp(clock["now"], tz=timezone.utc) - timedelta(days=1),
                                expires=datetime.fromtimestamp(clock["now"], tz=timezone.utc) + timedelta(days=30))
        beta_doc = _asset_doc("1.3.1-beta.1", channel="beta", sequence=4, issued=datetime.fromtimestamp(clock["now"], tz=timezone.utc) - timedelta(days=1),
                              expires=datetime.fromtimestamp(clock["now"], tz=timezone.utc) + timedelta(days=30))
        payloads = {"https://updates.invalid/software/stable.json": _bytes(stable_doc),
                    "https://updates.invalid/software/beta.json": _bytes(beta_doc)}
        def fetcher(url):
            calls.append(url)
            return payloads[url]
        qs1, svc1 = _service(folder, fetcher=fetcher, now_fn=now_fn)
        assert svc1.source_mode == "official" and svc1.allow_network is False
        assert svc1.source == "https://updates.invalid/software/stable.json"
        assert str(qs1.value("software_updates/source_mode")) == "official" and not qs1.contains("software_updates/source")
        # ZH: 只切授权不请求；关闭重建后模式和授权保留、仍零请求。
        # EN: Consent alone makes no request; after close/rebuild mode and consent persist with still zero requests.
        svc1.configure(allow_network=True)
        assert calls == [] and svc1.allow_network is True
        assert svc1.decision()["state"] == "update_available" or svc1.decision()["state"] == "not_checked"
        qs1.sync(); del svc1, qs1; gc.collect()
        qs2, svc2 = _service(folder, fetcher=fetcher, now_fn=now_fn)
        assert calls == [], "restart after consent must not inject or send a request"
        assert svc2.source_mode == "official" and svc2.allow_network is True
        assert svc2.source == "https://updates.invalid/software/stable.json"
        assert str(qs2.value("software_updates/source_mode")) == "official" and not qs2.contains("software_updates/source")
        # ZH: 显式手动检查是一次动作，恰好发送一次请求；随后 23h 内自动检查不发请求。
        # EN: The explicit manual check is an action and sends exactly one request; auto-checks within 23h send none.
        assert svc2.check_async(manual=True) is True and svc2.wait_check(5.0)
        assert len(calls) == 1 and calls[0].endswith("/stable.json")
        assert svc2.decision()["state"] == "update_available" and svc2.decision()["target"]["version"] == "1.3.0"
        first_success = svc2.last_success
        qs2.sync(); del svc2, qs2; gc.collect()
        clock["now"] += 23 * 3600
        qs3, svc3 = _service(folder, fetcher=fetcher, now_fn=now_fn)
        assert svc3.check_async(manual=False) is False and svc3.wait_check(1.0)
        assert len(calls) == 1, calls
        assert svc3.source_mode == "official" and svc3.last_success == first_success
        assert svc3._meta()["cached"] is True and svc3.decision()["state"] == "update_available" and svc3.decision()["target"]["version"] == "1.3.0"
        # ZH: 切到 Beta 手动检查，再切回 Stable；Stable 的 24h 节流不能被 Beta 检查重置。
        # EN: Check Beta manually, then return to Stable; Stable throttle must not be reset by the Beta check.
        svc3.configure(channel="beta")
        assert svc3.source == "https://updates.invalid/software/beta.json" and svc3.source_mode == "official"
        assert len(calls) == 1
        assert _fetch_once(svc3) and len(calls) == 2 and calls[-1].endswith("/beta.json")
        assert svc3.decision()["target"]["version"] == "1.3.1-beta.1"
        svc3.configure(channel="stable")
        assert svc3.source == "https://updates.invalid/software/stable.json" and svc3.source_mode == "official"
        assert len(calls) == 2
        clock["now"] += 1800
        assert svc3.check_async(manual=False) is False and svc3.wait_check(1.0)
        assert len(calls) == 2, "returning to Stable must keep its own last_attempt"
        assert str(qs3.value("software_updates/source_mode")) == "official" and not qs3.contains("software_updates/source")
        qs3.sync(); del svc3, qs3; gc.collect()
        # ZH: 超过 24h 重启后自动检查恰好一次；同进程紧接着再次自动检查不得再请求。
        # EN: More than 24h later, restart auto-check runs exactly once; an immediate second auto-check must not request again.
        clock["now"] += 2 * 86400
        qs4, svc4 = _service(folder, fetcher=fetcher, now_fn=now_fn)
        assert svc4.channel == "stable" and svc4.source_mode == "official" and svc4.allow_network is True
        assert svc4.check_async(manual=False) is True and svc4.wait_check(5.0)
        assert len(calls) == 3 and calls[-1].endswith("/stable.json"), calls
        assert svc4.last_success == clock["now"]
        before = len(calls)
        assert svc4.check_async(manual=False) is False and svc4.wait_check(0.5) and len(calls) == before
        final_state = svc4.decision()["state"]
        qs4.sync()
        (OUT / "official_mode_restart_probe.json").write_text(json.dumps({"mode_before_restart": "official", "mode_after_restart": svc4.source_mode,
            "official_source": svc4.source, "requests_before_action": 0, "requests_total": len(calls), "requests_within_24h": 0,
            "auto_checks_after_25h": 1, "source_key_absent_in_official_mode": True, "final_state": final_state}, ensure_ascii=False, indent=1), encoding="utf-8")
        return {"mode_before_restart": "official", "mode_after_restart": svc4.source_mode, "requests_total": len(calls),
                "official_source": svc4.source, "source_key_absent_in_official_mode": True,
                "requests_within_24h": 0, "auto_checks_after_25h": 1, "channel_switch_preserved_mode": True,
                "source_key_absent_in_official_mode": True, "final_state": final_state}


def test_consent_revoke_and_legacy_settings_migration():
    "ZH: 首次授权后可撤销且跨重启禁用；旧设置无 source 键迁移官方、显式空/自定义源迁移自定义、任意其他键不推断清空；恢复官方保留自定义值。\n\nEN: First consent can be revoked and stays disabled across restart; legacy settings without source migrate to official, explicit-empty/custom sources migrate to custom, arbitrary keys never imply clearing; restoring official keeps the custom value."
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        official = _official_sources()
        doc = _asset_doc("1.3.0", sequence=2)
        data = _bytes(doc)
        calls = []
        def fetcher(url):
            calls.append(url)
            return data
        # ZH: 首次授权→检查→撤销→重启；撤销后手动和自动都不能发请求。
        # EN: Consent -> check -> revoke -> restart; neither manual nor auto may request after revocation.
        folder = base / "revoke"
        qs1, svc1 = _service(folder, official=official, fetcher=fetcher)
        svc1.configure(allow_network=True)
        assert _fetch_once(svc1) and len(calls) == 1
        svc1.configure(allow_network=False)
        assert str(qs1.value("software_updates/allow_network")) == "0" and str(qs1.value("software_updates/source_mode")) == "official"
        qs1.sync(); del svc1, qs1; gc.collect()
        qs2, svc2 = _service(folder, official=official, fetcher=fetcher)
        assert svc2.allow_network is False and svc2.source_mode == "official" and str(qs2.value("software_updates/allow_network")) == "0"
        assert svc2.check_async(manual=True) is False and svc2.check_async(manual=False) is False and len(calls) == 1
        assert str(qs2.value("software_updates/source_mode")) == "official"
        # ZH: 旧设置只有其他键、没有 source：迁移到官方模式，不因任意 software_updates/* 键推断自定义空源。
        # EN: Legacy settings have other keys but no source: migrate to official, never infer empty custom from arbitrary software_updates/* keys.
        folder_legacy = base / "legacy_no_key"
        ql = _qsettings(folder_legacy)
        ql.setValue("software_updates/channel", "beta"); ql.setValue("software_updates/allow_network", "1")
        ql.setValue("software_updates/last_attempt", "1700000000.0"); ql.setValue("software_updates/skipped", "{}")
        ql.sync(); del ql; gc.collect()
        qs_l, svc_l = _service(folder_legacy, official=official, fetcher=fetcher)
        assert svc_l.channel == "beta" and svc_l.source_mode == "official" and svc_l.source == official["beta"]["url"]
        assert svc_l.allow_network is True and svc_l.last_attempt == 1700000000.0
        assert str(qs_l.value("software_updates/source_mode")) == "official" and not qs_l.contains("software_updates/source")
        # ZH: 显式保存的空自定义源必须迁移为 custom，绝不回退官方；重启和授权变化后仍为 custom。
        # EN: Explicitly saved empty custom source must migrate to custom and never fall back to official, including after restart and consent changes.
        folder_empty = base / "legacy_empty_custom"
        qe = _qsettings(folder_empty)
        qe.setValue("software_updates/channel", "stable"); qe.setValue("software_updates/source", "")
        qe.setValue("software_updates/allow_network", "0"); qe.sync(); del qe; gc.collect()
        qs_e, svc_e = _service(folder_empty, official=official, fetcher=fetcher)
        assert svc_e.source_mode == "custom" and svc_e.source == ""
        assert svc_e.decision()["state"] == "no_source" and svc_e.decision().get("reason") == "custom_source_empty"
        svc_e.configure(allow_network=True)
        assert str(qs_e.value("software_updates/source_mode")) == "custom" and qs_e.contains("software_updates/source")
        qs_e.sync(); del svc_e, qs_e; gc.collect()
        qs_e2, svc_e2 = _service(folder_empty, official=official, fetcher=fetcher)
        assert svc_e2.source_mode == "custom" and svc_e2.source == "" and svc_e2.allow_network is True
        assert svc_e2.check_async(manual=True) is False and calls == [official["stable"]["url"]]
        # ZH: 自定义地址迁移保留并在重启后仍为 custom；恢复官方源保留自定义值且重启后仍为 official。
        # EN: Custom URLs survive migration and restart; restoring official keeps the custom value and remains official after restart.
        folder_custom = base / "legacy_custom"
        qc = _qsettings(folder_custom)
        custom = str(base / "custom_catalog.json")
        qc.setValue("software_updates/source", custom); qc.sync(); del qc; gc.collect()
        qs_c, svc_c = _service(folder_custom, official=official, fetcher=fetcher)
        assert svc_c.source_mode == "custom" and svc_c.source == custom and svc_c.custom_source == custom
        svc_c.configure(source_mode="official")
        assert svc_c.source_mode == "official" and svc_c.source == official["stable"]["url"] and svc_c.custom_source == custom
        qs_c.sync(); del svc_c, qs_c; gc.collect()
        qs_c2, svc_c2 = _service(folder_custom, official=official, fetcher=fetcher)
        assert svc_c2.source_mode == "official" and svc_c2.custom_source == custom and svc_c2.source == official["stable"]["url"]
        assert str(qs_c2.value("software_updates/source_mode")) == "official" and str(qs_c2.value("software_updates/source")) == custom
        qs_c2.sync()
        return {"consent_revoked_persisted": True, "legacy_no_source_to_official": True, "explicit_empty_custom_preserved": True,
                "legacy_custom_preserved": True, "restore_official_keeps_custom_value": True, "requests_after_revoke": 0}


def test_expired_higher_sequence_cache_and_rollback():
    "ZH: 有效 seq11→签名有效但过期 seq12 不更新 last_success/不覆盖缓存/重启仍过期且不推荐→更高有效 seq13 恢复→seq10 回退和同序号异内容被拒；稳定时钟下缓存到期。\n\nEN: Valid seq11 -> validly signed expired seq12 keeps last_success/cache untouched, survives restart as expired with no target -> higher valid seq13 recovers -> seq10 rollback and same-sequence different content rejected; cache expiry follows the stable clock."
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp) / "profile"
        source_dir = Path(tmp) / "source"
        source_dir.mkdir(parents=True)
        source_file = source_dir / "stable.json"
        now = float(int(time.time()) + 60 * 86400)
        clock = {"now": now}
        now_fn = lambda: clock["now"]
        def utc(ts):
            return datetime.fromtimestamp(ts, tz=timezone.utc)
        doc11 = _asset_doc("1.3.0", sequence=11, issued=utc(now) - timedelta(days=2), expires=utc(now) + timedelta(days=30))
        doc12 = _asset_doc("1.3.1", sequence=12, issued=utc(now) - timedelta(days=1), expires=utc(now) - timedelta(hours=1))
        source_file.write_bytes(_bytes(doc11))
        qs, svc = _service(folder, official={}, source=source_file, allow=True, now_fn=now_fn)
        assert svc.source_mode == "custom" and _fetch_once(svc) is True
        d1 = svc.decision()
        assert d1["state"] == "update_available" and d1["target"]["version"] == "1.3.0", d1
        success11 = svc.last_success
        assert success11 == now
        cache_path = svc._identity_path(); assert cache_path is not None and cache_path.is_file()
        cache_before = cache_path.read_bytes()
        # ZH: 更高序号但已过期的签名响应：只记已见，不推进成功时间，不覆盖最后可用缓存。
        # EN: Higher sequence but expired signed response: record seen only; do not advance success or overwrite the last usable cache.
        source_file.write_bytes(_bytes(doc12))
        clock["now"] = now + 60
        assert _fetch_once(svc) is True
        d2 = svc.decision()
        assert d2["state"] == "expired_catalog" and d2["target"] is None and d2.get("expired") is True, d2
        assert svc.last_success == success11 and svc.last_success != clock["now"]
        assert cache_path.read_bytes() == cache_before, "expired response must not overwrite the last usable cache"
        assert svc._expired_high and svc._expired_high["sequence"] == 12 and svc._max_seen_sequence == 12
        assert svc._meta()["expired"] is True and svc._meta()["expired_high_sequence"] == 12
        assert svc.skip_current() is False
        assert svc.check_async(manual=False) is False, "expired state already seen must not fall back to an older recommendation"
        # ZH: 用磁盘设置关闭重建；过期状态与旧缓存保留，重开后仍不推荐/可下载。
        # EN: Close and rebuild from disk settings; expired state and old cache remain, and restart still offers neither recommendation nor download.
        qs.sync(); del svc, qs; gc.collect()
        qs2, svc2 = _service(folder, official={}, now_fn=now_fn)
        assert svc2.source_mode == "custom" and svc2.source == str(source_file)
        d3 = svc2.decision()
        assert d3["state"] == "expired_catalog" and d3["target"] is None, d3
        assert svc2.last_success == success11 and cache_path.read_bytes() == cache_before
        assert svc2._meta()["max_seen_sequence"] == 12 and svc2._meta()["expired_high_sequence"] == 12
        assert svc2.skip_current() is False
        # ZH: 更高且有效的 seq13 才恢复推荐、更新成功时间并替换缓存，同时清除过期高序号。
        # EN: Only higher valid seq13 restores recommendation, advances success and replaces the cache, clearing the expired high sequence.
        now2 = now + 3600
        clock["now"] = now2
        doc13 = _asset_doc("1.4.0", sequence=13, issued=utc(now2) - timedelta(hours=1), expires=utc(now2) + timedelta(days=20))
        source_file.write_bytes(_bytes(doc13))
        assert _fetch_once(svc2) is True
        d4 = svc2.decision()
        assert d4["state"] == "update_available" and d4["target"]["version"] == "1.4.0" and not d4["expired"], d4
        assert svc2.last_success == now2 and svc2._expired_high is None and svc2._max_seen_sequence == 13
        cache_after13 = cache_path.read_bytes(); assert cache_after13 != cache_before
        # ZH: 更低序号必须报回退错误，不把更旧目录悄悄放行；缓存保持 seq13。
        # EN: Lower sequence must report rollback instead of silently offering an older catalog; cache stays at seq13.
        clock["now"] = now2 + 60
        doc10 = _asset_doc("1.2.9", sequence=10, issued=utc(clock["now"]) - timedelta(hours=1), expires=utc(clock["now"]) + timedelta(days=10))
        source_file.write_bytes(_bytes(doc10))
        assert _fetch_once(svc2) is True
        assert svc2.error == "catalog_rollback" and svc2.decision()["state"] == "error"
        assert svc2.decision()["target"] is None and svc2.last_success == now2
        assert cache_path.read_bytes() == cache_after13
        # ZH: 同序号不同摘要必须冲突，不推进成功时间/缓存。
        # EN: Same sequence with a different digest must conflict without advancing success or cache.
        doc13b = _asset_doc("1.4.0", sequence=13, issued=utc(now2) - timedelta(hours=1), expires=utc(now2) + timedelta(days=20))
        doc13b["items"][0]["notes"]["zh-CN"] = "入口02同序号冲突"
        source_file.write_bytes(_bytes(doc13b))
        assert _fetch_once(svc2) is True
        assert svc2.error == "catalog_conflict" and svc2.last_success == now2
        assert cache_path.read_bytes() == cache_after13
        # ZH: 稳定时钟推进到缓存有效期之后，重启加载缓存也必须过期且不推荐；不能使用系统时间放行。
        # EN: Advance the stable clock past cache expiry; even the loaded cache must be expired and unoffered on restart, never allowed by system time.
        qs2.sync(); del svc2, qs2; gc.collect()
        clock["now"] = now2 + 25 * 86400
        qs3, svc3 = _service(folder, official={}, now_fn=now_fn)
        d5 = svc3.decision()
        assert d5["state"] == "expired_catalog" and d5["target"] is None and d5.get("expired") is True, d5
        assert svc3.last_success == now2 and svc3._meta()["cached"] is True
        qs3.sync()
        (OUT / "expired_response_probe.json").write_text(json.dumps({"seq11_success": True, "expired_seq12_state": "expired_catalog",
            "last_success_unchanged": True, "cache_unchanged_after_expired": True, "expired_persisted_across_restart": True,
            "restart_target": None, "higher_valid_seq13_recovered": True, "seq10_rollback_rejected": True,
            "same_seq_conflict_rejected": True, "stable_clock_cache_expired": True}, ensure_ascii=False, indent=1), encoding="utf-8")
        return {"seq11_success": True, "expired_seq12_state": "expired_catalog", "last_success_unchanged": True,
                "cache_unchanged_after_expired": True, "expired_persisted_across_restart": True, "restart_target": None,
                "higher_valid_seq13_recovered": True, "seq10_rollback_rejected": True, "same_seq_conflict_rejected": True,
                "stable_clock_cache_expired": True}


def main():
    "ZH: 运行核心返修用例并写出结果。\n\nEN: Run core rework cases and write the result."
    OUT.mkdir(parents=True, exist_ok=True)
    for name, fn in (("official_mode_across_restart_throttle_and_channel_switches", test_official_mode_across_restart_throttle_and_channel_switches),
                     ("consent_revoke_and_legacy_settings_migration", test_consent_revoke_and_legacy_settings_migration),
                     ("expired_higher_sequence_cache_and_rollback", test_expired_higher_sequence_cache_and_rollback)):
        note(name, fn)
    ok = all(v["passed"] for v in RES.values())
    out = {"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES), "results": RES}
    (OUT / "software_update_entry02_core_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"], "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
