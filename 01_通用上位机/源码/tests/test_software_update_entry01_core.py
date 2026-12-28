"""ZH: 软件更新入口01 核心回归：官方源/设置迁移、软件专用信任隔离、安装形态、真实本地 HTTPS、缓存与反例、构建资源预检。
EN: Software update entry 01 core regression: official sources/settings migration, software-only trust isolation, install form, real local HTTPS, cache/negatives and build resource checks.
"""
from __future__ import annotations

import base64
import hashlib
import ipaddress
import json
import os
import ssl
import sys
import tempfile
import threading
import time
import traceback
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
sys.path.insert(0, str(SRC)); sys.path.insert(0, str(HERE))
OUT = ROOT / "08_验证" / "待复验" / "软件更新入口01" / "host" / "evidence"

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.x509.oid import NameOID
from arrayreader import firmware as F
from arrayreader import resources
from arrayreader import software_update as S
from arrayreader.version import APP_VERSION
from arrayreader import firmware_service as FS

RES = {}
PINFO_PORTABLE = {"os": "Windows", "arch": "x64", "os_version": "10.0.22631", "install_form": "portable"}
PINFO_INSTALLER = dict(PINFO_PORTABLE, install_form="installer")


def note(name, fn):
    "ZH: 运行一个用例并记录结果。\n\nEN: Run one case and record its result."
    try:
        RES[name] = {"passed": True, "detail": fn() or {}}
    except Exception as exc:
        RES[name] = {"passed": False, "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()}


def _settings(tmp):
    "ZH: 隔离的 QSettings 文件。\n\nEN: Isolated QSettings file."
    from PySide6.QtCore import QSettings
    Path(tmp).mkdir(parents=True, exist_ok=True)
    return QSettings(str(Path(tmp) / "settings.ini"), QSettings.IniFormat)


def _write_trust(path, key, *, environment="test", purpose="software", key_id="test-software-key-1"):
    "ZH: 写临时公开信任文件（不保存私钥）。\n\nEN: Write a temporary public trust file (never a private key)."
    pub = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    doc = {"schema": 1, "environment": environment, "keys": [{"key_id": key_id, "public_b64": base64.b64encode(pub).decode("ascii"),
                                                                   "fingerprint_sha256": hashlib.sha256(pub).hexdigest()}]}
    if purpose is not None:
        doc["purpose"] = purpose
    Path(path).write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    return doc


def _catalog(version="1.3.0", *, channel="stable", seq=3, base="https://example.invalid", extra_asset=None):
    "ZH: 测试软件目录（含 Windows x64 安装版/便携版两种资产）。\n\nEN: Test software catalog with both Windows x64 installer/portable assets."
    data = b"ArrayReader test asset bytes"
    assets = []
    for form, filename, fmt in (("installer", "ArrayReader-%s-win-x64-setup.exe" % version, "exe-installer"),
                                ("portable", "ArrayReader-%s-win-x64.zip" % version, "zip-portable")):
        assets.append({"filename": filename, "url": base + "/host-v%s/%s" % (version, filename), "bytes": len(data),
                       "sha256": hashlib.sha256(data).hexdigest(), "format": fmt, "os": "Windows", "arch": "x64",
                       "install_form": form, "min_os": "10.0", "protocol_range": "1.0-1.0"})
    item = {"id": "arrayreader", "version": version, "channel": channel, "status": "published",
            "notes": {"zh-CN": "测试更新说明", "en-US": "Test release notes"}, "assets": assets}
    if extra_asset:
        item["assets"].append(extra_asset)
    return {"schema": 1, "kind": "software", "channel": channel, "sequence": seq,
            "issued_at": "2026-01-01T00:00:00Z", "expires_at": "2027-12-31T23:59:59Z", "items": [item], "revoked": []}


def test_official_sources_and_settings():
    "ZH: 未上线官方源不成为活动源（新装 no_source、零请求）；已上线官方源在未授权时仍零请求；Beta 未开通不回退；自定义/显式空源迁移保留；恢复官方源可用。\n\nEN: An unlaunched official source is not active (fresh install no_source, zero requests); a launched official source still makes zero requests without consent; unopened Beta never falls back; custom/explicit-empty migration preserved; restore official works."
    from PySide6.QtCore import QSettings
    with tempfile.TemporaryDirectory() as tmp:
        calls = []
        official = S.load_official_sources()
        # ZH: 1.2.2 正式资源内置生产公钥，并将 Stable 标记为已上线；Beta 仍未开通。
        # EN: 1.2.2 production resources embed the production key and mark Stable live; Beta remains unopened.
        assert official["stable"]["url"].startswith("https://") and official["stable"]["launched"] is True
        assert official["beta"]["url"] == "" and official["beta"]["launched"] is False
        assert S.load_software_trust(S.resources.software_trust_path()).get("keys"), "production software public key missing"
        # ZH: 当前已上线 Stable 在未授权联网时仍是活动源但零请求；显式未上线条目必须 no_source 且零请求。
        # EN: The current launched Stable is active but makes zero requests without consent; an explicitly unlaunched entry must be no_source with zero requests.
        default_svc = S.SoftwareUpdateService(_settings(Path(tmp) / "default"), Path(tmp) / "cache_default", host_version="1.2.2",
                                              trust={"environment": "test", "keys": {}}, official_sources=official,
                                              fetcher=lambda u: calls.append(u) or b"", platform_info=PINFO_PORTABLE)
        dd = default_svc.decision()
        assert default_svc.channel == "stable" and default_svc.allow_network is False and default_svc.source_mode == "official"
        assert default_svc.source == official["stable"]["url"] and dd["state"] == "network_disabled", dd
        assert default_svc.check_async(manual=False) is False and calls == []
        unlaunched = {"stable": {"url": official["stable"]["url"], "launched": False}, "beta": {"url": "", "launched": False}}
        gated_svc = S.SoftwareUpdateService(_settings(Path(tmp) / "gated"), Path(tmp) / "cache_gated", host_version="1.2.2",
                                            trust={"environment": "test", "keys": {}}, official_sources=unlaunched,
                                            fetcher=lambda u: calls.append(u) or b"", platform_info=PINFO_PORTABLE)
        gd = gated_svc.decision()
        assert gated_svc.source == "" and gd["state"] == "no_source" and gd.get("reason") == "official_channel_not_launched", gd
        assert gated_svc.check_async(manual=False) is False and calls == []
        # ZH: 只有配置发布的官方源（launched=true）才成为活动源；联网默认关闭时仍零请求。
        # EN: Only an official source marked launched=true becomes active; with network off it still makes zero requests.
        live = {"stable": {"url": official["stable"]["url"], "launched": True}, "beta": {"url": "", "launched": False}}
        svc = S.SoftwareUpdateService(_settings(Path(tmp) / "live"), Path(tmp) / "cache_live", host_version="1.2.1",
                                      trust={"environment": "test", "keys": {}}, official_sources=live,
                                      fetcher=lambda u: calls.append(u) or b"", platform_info=PINFO_PORTABLE, now_fn=lambda: 1_800_000_000.0)
        d = svc.decision()
        assert svc.channel == "stable" and svc.allow_network is False and svc.source_mode == "official"
        assert svc.source == live["stable"]["url"] and d["state"] == "network_disabled", (svc.source, d["state"])
        assert svc.check_async(manual=False) is False and calls == []
        svc.configure(channel="beta")
        d = svc.decision()
        assert svc.source == "" and svc.source_mode == "official" and d["state"] == "no_source"
        assert d.get("reason") == "official_channel_not_launched" and d.get("source_reason") == "official_channel_not_launched", d
        assert svc.check_async(manual=True) is False and calls == []
        svc.configure(channel="stable")
        assert svc.source == live["stable"]["url"] and svc.decision()["state"] == "network_disabled"
        custom = str(Path(tmp) / "stable.json")
        svc.configure(source=custom)
        assert svc.source_mode == "custom" and svc.source == custom and svc.custom_source == custom
        svc.configure(source_mode="official")
        assert svc.source_mode == "official" and svc.source == live["stable"]["url"] and svc.custom_source == custom
    with tempfile.TemporaryDirectory() as tmp:
        qs = _settings(tmp)
        qs.setValue("software_updates/channel", "stable"); qs.setValue("software_updates/allow_network", "0")
        qs.setValue("software_updates/source", str(Path(tmp) / "legacy.json")); qs.sync()
        legacy = S.SoftwareUpdateService(qs, Path(tmp) / "cache", trust={"environment": "test", "keys": {}}, official_sources={}, platform_info=PINFO_PORTABLE)
        assert legacy.source_mode == "custom" and legacy.source == str(Path(tmp) / "legacy.json")
    with tempfile.TemporaryDirectory() as tmp:
        qs = _settings(tmp)
        qs.setValue("software_updates/channel", "stable"); qs.setValue("software_updates/source", ""); qs.sync()
        empty_legacy = S.SoftwareUpdateService(qs, Path(tmp) / "cache", trust={"environment": "test", "keys": {}}, official_sources={}, platform_info=PINFO_PORTABLE)
        d = empty_legacy.decision()
        assert empty_legacy.source_mode == "custom" and empty_legacy.source == "" and d["state"] == "no_source"
        assert d.get("reason") == "custom_source_empty", d
    with tempfile.TemporaryDirectory() as tmp:
        fresh = S.SoftwareUpdateService(_settings(tmp), Path(tmp) / "cache", trust={"environment": "test", "keys": {}}, official_sources={}, platform_info=PINFO_PORTABLE)
        d = fresh.decision()
        assert fresh.source_mode == "official" and fresh.source == "" and d["state"] == "no_source" and d.get("reason") == "official_not_configured", d
    return {"source_stable_launched_true": True, "production_software_public_key_present": True,
            "unlaunched_official_not_active": True, "fresh_launched_network_disabled_zero_requests": True,
            "launched_official_network_disabled_zero_requests": True, "beta_unlaunched_no_fallback": True,
            "legacy_custom_preserved": True, "legacy_empty_no_source": True}


def test_trust_scope_purpose_and_no_trust():
    "ZH: 软件专用信任必须 purpose=software；固件/组件加载器拒绝；空信任以 no_trust 拒绝且零请求；错误环境/用途拒绝。\n\nEN: Software-only trust requires purpose=software; firmware/component loaders reject it; empty trust refuses as no_trust with zero requests; wrong environment/purpose rejected."
    key = Ed25519PrivateKey.generate()
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp)
        trust_file = p / "software_trust.json"
        _write_trust(trust_file, key, environment="test", purpose="software")
        trust = S.load_software_trust(trust_file, environment="test")
        assert trust["purpose"] == "software" and len(trust["keys"]) == 1
        try:
            F.load_trust(trust_file)
            raise AssertionError("firmware loader accepted purpose=software trust")
        except F.TrustError as exc:
            assert exc.code == "wrong_purpose", exc.code
        wrong_purpose = p / "wrong_purpose.json"
        _write_trust(wrong_purpose, key, environment="test", purpose="firmware")
        try:
            S.load_software_trust(wrong_purpose, environment="test")
            raise AssertionError("software loader accepted wrong purpose")
        except F.TrustError as exc:
            assert exc.code == "wrong_purpose", exc.code
        try:
            S.load_software_trust(trust_file, environment="production")
            raise AssertionError("production loader accepted test environment")
        except F.TrustError as exc:
            assert exc.code == "environment_mismatch", exc.code
        prod_trust = p / "prod_trust.json"
        _write_trust(prod_trust, key, environment="production", purpose="software")
        assert S.load_software_trust(prod_trust)["environment"] == "production"
        empty_trust = p / "empty_trust.json"
        pub = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        empty_trust.write_text(json.dumps({"schema": 1, "environment": "test", "purpose": "software", "keys": []}), encoding="utf-8")
        empty = S.load_software_trust(empty_trust, environment="test")
        source = p / "stable.json"
        source.write_text(json.dumps(F.make_envelope("software", "test", "k", _catalog(), key)), encoding="utf-8")
        calls = []
        svc = S.SoftwareUpdateService(_settings(tmp), p / "cache", host_version="1.2.1", trust=empty,
                                      fetcher=lambda u: calls.append(u) or b"", source=str(source), allow_network=True,
                                      platform_info=PINFO_PORTABLE)
        assert svc.check_async(manual=True) is False and calls == []
        d = svc.decision()
        assert d["state"] == "error" and d["reason"] == "no_trust" and d.get("target") is None and d.get("cached", False) is False, d
        # ZH: 软件信任只接受 software 信封；固件验证器继续拒绝 software 信封。 EN: Software trust accepts software envelopes only; the firmware verifier still rejects software envelopes.
        env = F.make_envelope("software", "test", "test-software-key-1", _catalog(), key)
        _pb, payload = S.verify_software_envelope(env, trust)
        assert payload["kind"] == "software"
        try:
            F.verify_envelope(env, F.load_trust(trust_file, allow_software=True))
            raise AssertionError("firmware verifier accepted software envelope kind")
        except F.TrustError as exc:
            assert exc.code == "bad_envelope", exc.code
        try:
            S.verify_software_envelope({"schema": 1, "kind": "catalog", "environment": "test", "key_id": "test-software-key-1", "payload_b64": "e30=", "sig_b64": "AA=="}, trust)
            raise AssertionError("software-purpose trust accepted catalog envelope kind")
        except F.TrustError as exc:
            assert exc.code == "wrong_purpose", exc.code
        # ZH: 1.2.2 生产资源内置维护者软件生产公钥；固件生产信任仍为独立空库。
        # EN: 1.2.2 production resources embed the maintainer software production key; firmware production trust remains its separate empty store.
        prod_sw = S.load_software_trust(resources.software_trust_path())
        assert prod_sw["environment"] == "production" and prod_sw["purpose"] == "software"
        assert len(prod_sw["keys"]) == 1 and "arrayreader-software-prod-2026" in prod_sw["keys"]
        assert hashlib.sha256(prod_sw["keys"]["arrayreader-software-prod-2026"]).hexdigest() == "3f581758f7f82609d3f980142b88027c575a237ed2fce0eaf83e4ba941327cb4"
        assert F.load_trust(ROOT / "11_固件分发" / "trust" / "production_trust.json").get("keys") == {}
        return {"software_purpose_required": True, "firmware_rejects_software_trust": True, "wrong_purpose_rejected": True,
                "wrong_environment_rejected": True, "empty_trust_no_request": True, "production_software_public_key_present": True}


def test_install_form_detection_and_asset_selection():
    "ZH: 安装标记/旧注册表回退可靠区分 installer/portable/source，不靠目录名；评估器选择 setup.exe 或 ZIP。\n\nEN: Installer marker/legacy registry fallback reliably distinguishes installer/portable/source, never folder names; evaluator selects setup.exe or ZIP."
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        installer_dir = base / "portable-looking-name"; installer_dir.mkdir()
        (installer_dir / S.INSTALL_FORM_MARKER).write_text(json.dumps({"schema": 1, "marker": "arrayreader.install_form", "install_form": "installer"}), encoding="utf-8")
        assert S.detect_install_form(installer_dir, frozen=True) == "installer"
        plain = base / "installer-looking-name"; plain.mkdir()
        old = S._legacy_installer_dir
        try:
            S._legacy_installer_dir = lambda: None
            assert S.detect_install_form(plain, frozen=True) == "portable"
            assert S.detect_install_form(plain, frozen=False) == "source"
            S._legacy_installer_dir = lambda: plain
            assert S.detect_install_form(plain, frozen=True) == "installer"
            S._legacy_installer_dir = lambda: installer_dir
            assert S.detect_install_form(plain, frozen=True) == "portable"
        finally:
            S._legacy_installer_dir = old
    key = Ed25519PrivateKey.generate()
    doc = _catalog("1.3.0")
    S.validate_software_catalog(doc, expected_channel="stable")
    for pinfo, expected in ((PINFO_INSTALLER, "ArrayReader-1.3.0-win-x64-setup.exe"), (PINFO_PORTABLE, "ArrayReader-1.3.0-win-x64.zip")):
        d = S.evaluate(doc, current_version="1.2.1", channel="stable", pinfo=pinfo, protocol="1.0",
                       now_utc=datetime(2026, 12, 28, tzinfo=timezone.utc))
        assert d["state"] == "update_available" and d["target"]["_asset"]["filename"] == expected, (pinfo, d)
    bad_platform = S.evaluate(doc, current_version="1.2.1", channel="stable", pinfo=dict(PINFO_PORTABLE, os="macOS"),
                              protocol="1.0", now_utc=datetime(2026, 12, 28, tzinfo=timezone.utc))
    assert bad_platform["state"] == "up_to_date" and bad_platform.get("reason") == "no_platform_asset" and bad_platform.get("target") is None
    bad_proto = S.evaluate(doc, current_version="1.2.1", channel="stable", pinfo=PINFO_PORTABLE, protocol="2.0",
                           now_utc=datetime(2026, 12, 28, tzinfo=timezone.utc))
    assert bad_proto["state"] == "up_to_date" and bad_proto.get("reason") == "no_platform_asset"
    return {"marker_installer": True, "folder_name_not_used": True, "legacy_registry_fallback": True,
            "installer_selects_setup": True, "portable_selects_zip": True, "incompatible_platform_no_target": True}


def test_stable_beta_skip_expiry_and_negative_states():
    "ZH: Stable 排除预发布/Beta；跳过只影响当前通道且更高版本仍提醒；过期目录不推荐；失败保留上次成功时间。\n\nEN: Stable excludes prereleases/Beta; skipping is per-channel and higher versions still notify; expired catalogs do not recommend; failures keep last-success time."
    now = datetime(2026, 12, 28, tzinfo=timezone.utc)
    beta_item = {"id": "arrayreader", "version": "1.3.0-beta.2", "channel": "beta", "status": "published",
                 "notes": {"zh-CN": "预发布", "en-US": "Prerelease"}, "assets": [dict(_catalog("1.3.0-beta.2", channel="beta")["items"][0]["assets"][1], filename="ArrayReader-1.3.0-beta.2-win-x64.zip",
                                                                                                                     url="https://example.invalid/host-v1.3.0-beta.2/ArrayReader-1.3.0-beta.2-win-x64.zip")]}
    stable_prerelease = dict(beta_item); stable_prerelease["channel"] = "stable"
    for channel, items in (("stable", [stable_prerelease, beta_item]), ("beta", [beta_item])):
        cat = {"schema": 1, "kind": "software", "channel": channel, "sequence": 1, "issued_at": "2026-01-01T00:00:00Z",
               "expires_at": "2027-01-01T00:00:00Z", "items": items, "revoked": []}
        d = S.evaluate(cat, current_version="1.2.1", channel=channel, pinfo=PINFO_PORTABLE, protocol="1.0", now_utc=now)
        if channel == "stable":
            assert d["state"] == "up_to_date" and d["target"] is None, d
        else:
            assert d["state"] == "update_available" and d["target"]["version"] == "1.3.0-beta.2", d
    cat = _catalog("1.3.0")
    cat["items"].append(dict(_catalog("1.3.1")["items"][0]))
    skipped = S.evaluate(cat, current_version="1.2.1", channel="stable", pinfo=PINFO_PORTABLE, protocol="1.0", skipped={"stable": "1.3.1"}, now_utc=now)
    assert skipped["state"] == "update_available" and skipped["target"]["version"] == "1.3.0", skipped
    skipped_beta = S.evaluate(cat, current_version="1.2.1", channel="stable", pinfo=PINFO_PORTABLE, protocol="1.0", skipped={"beta": "1.3.1"}, now_utc=now)
    assert skipped_beta["state"] == "update_available" and skipped_beta["target"]["version"] == "1.3.1", skipped_beta
    expired = dict(cat, expires_at="2026-01-02T00:00:00Z")
    exp = S.evaluate(expired, current_version="1.2.1", channel="stable", pinfo=PINFO_PORTABLE, protocol="1.0", now_utc=now)
    assert exp["state"] == "expired_catalog" and exp["target"] is None and exp["expired"] is True, exp
    key = Ed25519PrivateKey.generate()
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp)
        _write_trust(p / "trust.json", key)
        trust = S.load_software_trust(p / "trust.json", environment="test")
        source = p / "stable.json"; source.write_text(json.dumps(F.make_envelope("software", "test", "test-software-key-1", _catalog("1.3.0"), key)), encoding="utf-8")
        svc = S.SoftwareUpdateService(_settings(tmp), p / "cache", host_version="1.2.1", trust=trust, source=str(source),
                                      allow_network=True, platform_info=PINFO_PORTABLE, protocol="1.0")
        assert svc.check_async(manual=True) is True and svc.wait_check(3.0)
        d = svc.decision(); assert d["state"] == "update_available" and d["target"]["version"] == "1.3.0", d
        last_ok = svc.last_success; assert last_ok > 0
        bad = F.make_envelope("software", "test", "test-software-key-1", _catalog("1.3.0"), key)
        raw = bytearray(base64.b64decode(bad["sig_b64"])); raw[0] ^= 1; bad["sig_b64"] = base64.b64encode(bytes(raw)).decode()
        source.write_text(json.dumps(bad), encoding="utf-8")
        assert svc.check_async(manual=True) is True and svc.wait_check(3.0)
        d = svc.decision(); assert d["state"] == "error" and d["reason"] == "bad_signature" and d["target"] is None, d
        assert svc.last_success == last_ok
    return {"stable_excludes_beta_and_prerelease": True, "beta_channel_lists_prerelease": True, "skip_is_channel_specific": True,
            "higher_version_still_notifies": True, "expired_catalog_no_target": True, "failure_keeps_last_success": True}


def test_local_https_redirect_and_download():
    "ZH: 在本机隔离 HTTPS 服务验证签名目录检查、HTTPS→HTTPS 重定向、下载核验，以及重定向到 HTTP 被拒绝；无授权/无信任零请求。\n\nEN: Isolated local HTTPS server verifies signed catalog checks, HTTPS-to-HTTPS redirects, verified download and HTTP downgrade rejection; no consent/no trust make zero requests."
    key = Ed25519PrivateKey.generate()
    data = b"ArrayReader local HTTPS asset bytes"
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp)
        # ZH: 仅测试用自签证书和私钥都在临时目录，结束即删除。 EN: Test-only self-signed certificate and private key live only in the temporary directory and are removed afterwards.
        rsa_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        now = datetime.now(timezone.utc)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "127.0.0.1")])
        cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(rsa_key.public_key())
                .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=2))
                .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
                .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.IPv4Address("127.0.0.1"))]), critical=False)
                .sign(rsa_key, hashes.SHA256()))
        cert_f, key_f = p / "cert.pem", p / "key.pem"
        cert_f.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        key_f.write_bytes(rsa_key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        trust_file = p / "trust.json"
        _write_trust(trust_file, key, environment="test", purpose="software")
        trust = S.load_software_trust(trust_file, environment="test")
        state = {"source": None, "requests": []}

        class Handler(BaseHTTPRequestHandler):
            "ZH: 本地测试 HTTPS 处理器。\n\nEN: Local test HTTPS handler."
            def log_message(self, *a):
                pass
            def do_GET(self):
                path = urlparse(self.path).path
                state["requests"].append(path)
                port = self.server.server_address[1]
                if path == "/stable.json":
                    self.send_response(302); self.send_header("Location", "/catalog/stable.json"); self.end_headers(); return
                if path == "/to-http.json":
                    self.send_response(302); self.send_header("Location", "http://127.0.0.1:%d/catalog/stable.json" % port); self.end_headers(); return
                if path == "/catalog/stable.json" and state["source"] is not None:
                    body = state["source"]; self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body); return
                if path == "/assets/ArrayReader-1.3.0-win-x64.zip":
                    self.send_response(200); self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data); return
                if path == "/redirect-asset":
                    self.send_response(302); self.send_header("Location", "http://127.0.0.1:%d/assets/x" % port); self.end_headers(); return
                self.send_response(404); self.end_headers()

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); ctx.load_cert_chain(str(cert_f), str(key_f))
        server.socket = ctx.wrap_socket(server.socket, server_side=True)
        port = server.server_address[1]; base = "https://127.0.0.1:%d" % port
        thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
        try:
            doc = _catalog("1.3.0", base=base)
            # ZH: 资产改成本机 HTTPS 且保持版本化路径。 EN: Assets use local HTTPS with versioned paths.
            for asset, form, suffix in zip(doc["items"][0]["assets"], ("installer", "portable"), ("-setup.exe", ".zip")):
                asset["url"] = base + "/assets/ArrayReader-1.3.0-win-x64%s" % suffix
                if form == "portable":
                    asset["bytes"] = len(data); asset["sha256"] = hashlib.sha256(data).hexdigest()
                else:
                    asset["bytes"] = len(data); asset["sha256"] = hashlib.sha256(data).hexdigest()
            state["source"] = json.dumps(F.make_envelope("software", "test", "test-software-key-1", doc, key)).encode("utf-8")
            official = {"stable": {"url": base + "/stable.json", "launched": True, "planned_url": base + "/stable.json"}}
            svc = S.SoftwareUpdateService(_settings(tmp), p / "cache", host_version="1.2.1", trust=trust, official_sources=official,
                                          allow_network=True, platform_info=PINFO_PORTABLE, protocol="1.0", cafile=str(cert_f))
            assert svc.source == base + "/stable.json"
            assert svc.check_async(manual=True) is True and svc.wait_check(5.0), svc.error
            d = svc.decision()
            assert d["state"] == "update_available" and d["target"]["version"] == "1.3.0", d
            asset = d["target"]["_asset"]
            assert asset["filename"] == "ArrayReader-1.3.0-win-x64.zip" and asset["install_form"] == "portable"
            assert "/catalog/stable.json" in state["requests"] and "/stable.json" in state["requests"]
            out = svc.download_asset(asset, p / "downloads")
            assert out.is_file() and out.read_bytes() == data and hashlib.sha256(out.read_bytes()).hexdigest() == asset["sha256"]
            assert not list((p / "downloads").glob("*.part-*"))
            # ZH: 无授权和无信任都必须在发起网络前拒绝。 EN: No consent and empty trust both must refuse before any network request.
            before = len(state["requests"])
            no_net = S.SoftwareUpdateService(_settings(p / "nonet"), p / "cache_nonet", host_version="1.2.1", trust=trust, official_sources=official,
                                             allow_network=False, platform_info=PINFO_PORTABLE, protocol="1.0", cafile=str(cert_f))
            assert no_net.check_async(manual=True) is False and no_net.decision()["state"] == "network_disabled"
            no_trust = S.SoftwareUpdateService(_settings(p / "notrust"), p / "cache_notrust", host_version="1.2.1",
                                               trust={"environment": "test", "keys": {}}, official_sources=official, allow_network=True,
                                               platform_info=PINFO_PORTABLE, protocol="1.0", cafile=str(cert_f))
            assert no_trust.check_async(manual=True) is False and no_trust.decision()["reason"] == "no_trust"
            assert len(state["requests"]) == before
            # ZH: 目录重定向到明文 HTTP 必须失败且不推荐。 EN: A catalog redirect to plain HTTP must fail and never recommend.
            bad_official = {"stable": {"url": base + "/to-http.json", "launched": True}}
            bad_svc = S.SoftwareUpdateService(_settings(p / "badredir"), p / "cache_badredir", host_version="1.2.1", trust=trust,
                                              official_sources=bad_official, allow_network=True, platform_info=PINFO_PORTABLE, protocol="1.0", cafile=str(cert_f))
            assert bad_svc.check_async(manual=True) is True and bad_svc.wait_check(5.0)
            bd = bad_svc.decision(); assert bd["state"] == "error" and bd["reason"] == "insecure_redirect" and bd["target"] is None, bd
            bad_asset = dict(asset, url=base + "/redirect-asset")
            try:
                bad_svc.download_asset(bad_asset, p / "bad_downloads")
                raise AssertionError("HTTP redirect download accepted")
            except Exception as exc:
                assert getattr(exc, "code", "") == "insecure_redirect", (type(exc).__name__, str(exc))
            assert not (p / "bad_downloads" / asset["filename"]).exists() and not list((p / "bad_downloads").glob("*.part-*"))
            return {"https_catalog_redirect_ok": True, "target": "1.3.0", "asset": asset["filename"], "download_verified": True,
                    "no_consent_zero_requests": True, "no_trust_zero_requests": True, "http_redirect_rejected": True}
        finally:
            server.shutdown(); server.server_close(); thread.join(2)


def test_build_resource_checks():
    "ZH: 构建预检资源必须包含软件专用信任/官方源；候选不得带安装器标记。\n\nEN: Build resource checks must require software-only trust/official sources; candidates must not contain the installer marker."
    import test_bilingual03_validator as VF
    import validate_build_input as V
    with tempfile.TemporaryDirectory() as tmp:
        cand = VF.make_candidate(Path(tmp) / "cand")
        rr = V.validate_resources(cand)
        for key in ("software_trust_file", "software_sources_schema", "software_stable_source_https", "software_beta_source_policy"):
            assert rr["resource_checks"].get(key) is True, (key, rr["resource_checks"], rr["errors"])
        tfile = cand / "_internal" / "resources" / "software" / "trust" / "software_production_trust.json"
        original = tfile.read_bytes(); tfile.unlink()
        bad = V.validate_resources(cand); assert not bad["resource_ok"] and bad["resource_checks"]["software_trust_file"] is False
        not_purpose = json.loads(original); not_purpose["purpose"] = "firmware"; tfile.write_text(json.dumps(not_purpose), encoding="utf-8")
        bad2 = V.validate_resources(cand); assert not bad2["resource_ok"] and bad2["resource_checks"]["software_trust_file"] is False
        tfile.write_bytes(original)
        marker = cand / "install_form.json"; marker.write_text(json.dumps({"schema": 1, "install_form": "installer"}), encoding="utf-8")
        rel = V.validate(APP_VERSION, cand)
        assert rel["checks"].get("portable_candidate_no_install_form_marker") is False and not rel["ok"]
        marker.unlink()
        assert V.validate_resources(cand)["resource_ok"]
    return {"software_trust_required": True, "software_sources_required": True, "test_or_wrong_purpose_rejected": True,
            "candidate_installer_marker_rejected": True}


def main():
    "ZH: 运行核心用例并写出 JSON 结果。\n\nEN: Run core cases and write a JSON result."
    OUT.mkdir(parents=True, exist_ok=True)
    for name, fn in (("official_sources_and_settings", test_official_sources_and_settings),
                     ("trust_scope_purpose_and_no_trust", test_trust_scope_purpose_and_no_trust),
                     ("install_form_detection_and_asset_selection", test_install_form_detection_and_asset_selection),
                     ("stable_beta_skip_expiry_and_negative_states", test_stable_beta_skip_expiry_and_negative_states),
                     ("local_https_redirect_and_download", test_local_https_redirect_and_download),
                     ("build_resource_checks", test_build_resource_checks)):
        note(name, fn)
    ok = all(v["passed"] for v in RES.values())
    out = {"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES), "results": RES}
    (OUT / "software_update_entry01_core_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"], "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

