"""ZH: ArrayReader 1.3.0 实测反馈01 · 软件更新底层隔离回归：真实 HTTPS 流式下载、每次启动检查、安装资产交接校验、独立启动器与 close request/ack 协议。
EN: ArrayReader 1.3.0 feedback 01 isolated update-core regression: real HTTPS streaming download, per-startup checking, install asset handoff validation, independent launcher and the close request/ack protocol.

运行：python -B tests/test_update_feedback01_core.py
只使用本机 127.0.0.1 自签 TLS 服务、临时设置/缓存目录和无安装行为的替身；不运行真实安装器，不写真实用户设置/下载目录。
Run: python -B tests/test_update_feedback01_core.py
Only a local 127.0.0.1 self-signed TLS server, temporary settings/cache directories and no-install stand-ins are used; no real installer runs and no real user settings/download directory is written.
"""
from __future__ import annotations

import base64
import hashlib
import ipaddress
import json
import os
import re
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlparse

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", str(Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"))
HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
OUT = ROOT / "08_验证" / "待复验" / "1.3.0实测反馈01" / "update" / "evidence"
PROMPT_DIR = ROOT / "开发提示词" / "1.3.0实测反馈01"
sys.path.insert(0, str(SRC)); sys.path.insert(0, str(HERE))

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.x509.oid import NameOID
from PySide6.QtCore import QSettings

from arrayreader import firmware as F
from arrayreader import software_update as S
from arrayreader import update_handoff as H
from arrayreader import update_launcher as L
from arrayreader.version import APP_VERSION, PROTOCOL_VERSION

RES = {}
KEY = Ed25519PrivateKey.generate()
PUB = KEY.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
KEY_ID = "test-feedback01-software-key"
TRUST = {"environment": "test", "keys": {KEY_ID: PUB}}
PINFO_INSTALLER = {"os": "Windows", "arch": "x64", "os_version": "10.0.22631", "install_form": "installer"}
PINFO_PORTABLE = dict(PINFO_INSTALLER, install_form="portable")
NOW = 1_800_000_000.0  # 2027-01-15 UTC; test catalog expiry is 2027-12-31 | ZH: 2027-01-15 UTC；测试目录有效期至 2027-12-31。


def note(name, fn):
    "ZH: 运行一个用例并记录结果；证据文件由用例自行写入 OUT。 EN: Run one case and record its result; the case writes its evidence files under OUT."
    t0 = time.monotonic()
    try:
        detail = fn() or {}
        RES[name] = {"passed": True, "seconds": round(time.monotonic() - t0, 3), "detail": detail}
        print("PASS", name, "%.2fs" % (time.monotonic() - t0), flush=True)
    except Exception as exc:
        RES[name] = {"passed": False, "seconds": round(time.monotonic() - t0, 3),
                     "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()}
        print("FAIL", name, type(exc).__name__ + ": " + str(exc), flush=True)
        print(traceback.format_exc(), flush=True)


def write_evidence(name, obj):
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / name).write_text(json.dumps(obj, ensure_ascii=False, indent=1, default=str), encoding="utf-8")


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def make_trust_file(path):
    pub = KEY.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    doc = {"schema": 1, "environment": "test", "purpose": "software",
           "keys": [{"key_id": KEY_ID, "public_b64": base64.b64encode(pub).decode("ascii"),
                     "fingerprint_sha256": hashlib.sha256(pub).hexdigest()}]}
    Path(path).write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    return doc


def make_qsettings(path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    return QSettings(str(path), QSettings.IniFormat)


def make_tls_files(tmp):
    "ZH: 仅测试用自签证书 + 私钥，放临时目录，结束即删。 EN: Test-only self-signed certificate/key in the temp directory, removed afterwards."
    p = Path(tmp)
    rsa_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    now = datetime.now(timezone.utc)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "127.0.0.1")])
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(rsa_key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=3))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.IPv4Address("127.0.0.1"))]), critical=False)
            .sign(rsa_key, hashes.SHA256()))
    cert_f, key_f = p / "cert.pem", p / "key.pem"
    cert_f.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_f.write_bytes(rsa_key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    return cert_f, key_f


class TLSServer:
    "ZH: 本机 127.0.0.1 TLS 服务器包装，自动选端口与清理。 EN: Local 127.0.0.1 TLS server wrapper with automatic port and cleanup."

    def __init__(self, tmp, handler):
        cert_f, key_f = make_tls_files(tmp)
        self.cert_f = cert_f
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.httpd.daemon_threads = True
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(str(cert_f), str(key_f))
        self.httpd.socket = ctx.wrap_socket(self.httpd.socket, server_side=True)
        self.port = self.httpd.server_address[1]
        self.base = "https://127.0.0.1:%d" % self.port
        self.thread = threading.Thread(target=self.httpd.serve_forever, name="Feedback01TLSServer", daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        try:
            self.httpd.shutdown()
        except Exception:
            pass
        try:
            self.httpd.server_close()
        except Exception:
            pass
        self.thread.join(3)


def make_signed_source(root, *, version="2.0.0", body=b"ArrayReader stand-in installer bytes", sequence=1,
                       expires="2027-12-31T23:59:59Z", issued="2026-01-01T00:00:00Z", channel="stable",
                       installer_url=None, installer_format="exe-installer", installer_bytes=None,
                       installer_sha=None, include_portable=True, include_installer=True, extra_assets=None,
                       env_kind="software", source_name="stable.json"):
    "ZH: 生成仅用于测试的签名本地软件源（安装器 + 便携 ZIP）。 EN: Build a test-only signed local software source (installer + portable ZIP)."
    root = Path(root)
    sw, assets = root / "software", root / "assets"
    sw.mkdir(parents=True, exist_ok=True); assets.mkdir(parents=True, exist_ok=True)
    version = str(version)
    installer_name = "ArrayReader-%s-win-x64-setup.exe" % version
    portable_name = "ArrayReader-%s-win-x64.zip" % version
    ib = bytes(body if installer_bytes is None else installer_bytes)
    isha = (installer_sha or sha256_bytes(ib)).lower()
    asset_list = []
    if include_installer:
        (assets / installer_name).write_bytes(ib)
        asset_list.append({
            "filename": installer_name,
            "url": installer_url if installer_url is not None else ("../assets/" + installer_name),
            "bytes": len(ib), "sha256": isha, "format": installer_format,
            "os": "Windows", "arch": "x64", "install_form": "installer", "min_os": "10.0",
            "protocol_range": "1.0-1.0"})
    if include_portable:
        pb = b"PK\x03\x04 stand-in portable zip " + ib[:64]
        (assets / portable_name).write_bytes(pb)
        asset_list.append({
            "filename": portable_name, "url": "../assets/" + portable_name, "bytes": len(pb),
            "sha256": sha256_bytes(pb), "format": "zip-portable", "os": "Windows", "arch": "x64",
            "install_form": "portable", "min_os": "10.0", "protocol_range": "1.0-1.0"})
    if extra_assets:
        asset_list.extend(extra_assets)
    item = {"id": "arrayreader", "version": version, "channel": channel, "status": "published",
            "notes": {"zh-CN": "测试更新说明 " + version, "en-US": "Test release notes " + version},
            "assets": asset_list}
    doc = {"schema": 1, "kind": "software", "channel": channel, "sequence": sequence,
           "issued_at": issued, "expires_at": expires, "items": [item], "revoked": []}
    env = F.make_envelope(env_kind, "test", KEY_ID, doc, KEY)
    source = sw / source_name
    source.write_text(json.dumps(env, ensure_ascii=False), encoding="utf-8")
    return {"source": str(source), "version": version, "installer_name": installer_name, "installer_bytes": ib,
            "installer_sha": isha, "portable_name": portable_name, "asset_bytes": len(ib),
            "assets_dir": str(assets), "root": str(root), "env": env, "doc": doc}


def make_service(tmp, source, *, host="1.2.1", pinfo=None, allow_network=False, now_fn=None, fetcher=None,
                 cache_name="swcache", settings=None, channel="stable", timeout=5.0):
    qs = settings if settings is not None else make_qsettings(Path(tmp) / "settings.ini")
    svc = S.SoftwareUpdateService(qs, Path(tmp) / cache_name, host_version=host, trust=TRUST, fetcher=fetcher,
                                  platform_info=pinfo or PINFO_INSTALLER, protocol="1.0",
                                  now_fn=now_fn or (lambda: NOW), timeout=timeout)
    svc.configure(source=source, channel=channel, allow_network=allow_network, persist=False)
    return svc, qs


def checked(svc, timeout=6.0):
    assert svc.check_async(manual=True) is True, "check_async did not start: %r" % (svc.error,)
    assert svc.wait_check(timeout), "check did not finish: %r" % (svc.error,)
    return svc.decision()


def download_and_plan(tmp, source_info, *, host="1.2.1", service=None, pinfo=None, phases=None, progress=None):
    "ZH: 走真实 check → download_asset → build_install_plan 流程。 EN: Run the real check → download_asset → build_install_plan flow."
    tmp = Path(tmp)
    svc = service or make_service(tmp, source_info["source"], host=host, pinfo=pinfo)[0]
    dec = checked(svc)
    assert dec["state"] == "update_available", dec
    cache = tmp / "software_downloads"
    out = svc.download_asset(dec["target"]["_asset"], cache, progress=progress, phase=phases)
    plan = H.build_install_plan(svc, out, cache_dir=cache)
    return svc, cache, out, plan


def standin_exe_bytes():
    "ZH: 无安装行为的 EXE 替身（复制系统 whoami.exe，启动后只打印用户并退出）。 EN: A no-install EXE stand-in (copy of system whoami.exe that only prints the user and exits)."
    p = Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32" / "whoami.exe"
    return p.read_bytes()


# ---------------------------------------------------------------------------
# 1. Offline probe from the task package | ZH: 任务包离线探针
# ---------------------------------------------------------------------------
def test_offline_download_probe():
    "ZH: 用任务自带下载回归.py 验证真实流式读取（不访问外网）：逐块 read、progress 在响应结束前发生，而非读完才回调。 EN: Run the task's own 下载回归.py to verify real streaming: chunked reads and progress events before the response ends, not after the whole body."
    probe = PROMPT_DIR / "下载回归.py"
    assert probe.is_file(), probe
    cp = subprocess.run([sys.executable, "-B", str(probe), str(SRC)], cwd=str(ROOT), capture_output=True,
                        text=True, encoding="utf-8", errors="replace", timeout=60)
    assert cp.returncode == 0, (cp.returncode, cp.stdout, cp.stderr)
    raw = json.loads(cp.stdout)
    write_evidence("下载回归_修复后.json", raw)
    size = int(raw["size"])
    reads = raw["reads"]
    prog = raw["progress"]
    nz = [(n, t) for n, t in reads if n > 0]
    last_read_t = float(reads[-1][1])
    first_prog_t = float(prog[0][1])
    prog_before_end = [t for _n, t in prog if float(t) < last_read_t - 0.2]
    analysis = {
        "probe": str(probe),
        "size": size,
        "read_count": len(reads),
        "nonzero_read_count": len(nz),
        "max_read_chunk": max(n for n, _t in reads),
        "first_read_seconds": reads[0][1],
        "last_read_seconds": last_read_t,
        "progress_count": len(prog),
        "first_progress_seconds": first_prog_t,
        "progress_before_response_end_count": len(prog_before_end),
        "progress_span_seconds": round(float(prog[-1][1]) - first_prog_t, 4),
        "old_bug_would_put_first_progress_after_last_read": bool(first_prog_t >= last_read_t),
        "passed": bool(len(nz) >= 8 and len(prog) >= 8 and first_prog_t < last_read_t - 0.2
                       and len(prog_before_end) >= 2 and (float(prog[-1][1]) - first_prog_t) > 0.4
                       and prog[-1][0] == size),
    }
    write_evidence("下载回归_分析.json", analysis)
    assert analysis["passed"], analysis
    # ZH: 同时确认流式路径不再调用一次性 fetch_url。 EN: Also confirm the streaming path never calls the read-all fetch_url.
    assert len(nz) >= 8 and first_prog_t < last_read_t - 0.2, analysis
    return analysis


# ---------------------------------------------------------------------------
# 2. Real HTTPS slow response >= 3s | ZH: 真实 HTTPS 3 秒以上慢响应
# ---------------------------------------------------------------------------
def test_real_https_slow_stream():
    "ZH: 本机真实 TLS 慢响应（约 3.5 秒）：边读边写 .part，progress/phase 在响应结束前到达；校验阶段在传输结束后。 EN: Real local TLS slow response (~3.5s): read/write .part incrementally with progress/phase before the response ends and verification after transfer."
    body = b"S" * (512 * 1024)
    chunk = 32768
    delay = 0.22
    ts = {"t0": None, "writes": [], "end": None, "requests": 0, "path": ""}

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        def log_message(self, *a):
            pass
        def do_GET(self):
            ts["requests"] += 1; ts["path"] = self.path
            if urlparse(self.path).path != "/asset/slow":
                self.send_response(404); self.send_header("Content-Length", "0"); self.end_headers(); return
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            try:
                for i in range(0, len(body), chunk):
                    self.wfile.write(body[i:i + chunk]); self.wfile.flush()
                    ts["writes"].append(time.monotonic() - ts["t0"])
                    if i + chunk < len(body):
                        time.sleep(delay)
                ts["end"] = time.monotonic() - ts["t0"]
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            self.close_connection = True

    with tempfile.TemporaryDirectory() as td, TLSServer(td, Handler) as srv:
        ts["t0"] = time.monotonic()
        dest = Path(td) / "downloads"
        filename = "ArrayReader-2.0.0-win-x64-setup.exe"
        asset = {"filename": filename, "url": srv.base + "/asset/slow", "bytes": len(body), "sha256": sha256_bytes(body)}
        progress_events = []
        phase_events = []

        def progress(done, total):
            parts = sorted(dest.glob("*.part-*"))
            progress_events.append({"done": int(done), "total": int(total), "t": round(time.monotonic() - ts["t0"], 4),
                                    "part_count": len(parts),
                                    "part_size": parts[0].stat().st_size if parts else None})

        def phase(name):
            phase_events.append({"phase": name, "t": round(time.monotonic() - ts["t0"], 4)})

        t_call = time.monotonic()
        out = S.download_verified_asset(asset, dest, allow_network=True, timeout=12.0, progress=progress,
                                        phase=phase, cafile=str(srv.cert_f))
        elapsed = time.monotonic() - t_call
        server_end = ts["end"]
        phases = [p["phase"] for p in phase_events]
        intermediate = [e for e in progress_events if e["done"] < e["total"]]
        phase_map = {p["phase"]: p["t"] for p in phase_events}
        evidence = {
            "url": srv.base + "/asset/slow",
            "bytes": len(body),
            "server_chunk_bytes": chunk,
            "server_chunk_delay_seconds": delay,
            "server_write_count": len(ts["writes"]),
            "server_first_write_seconds": ts["writes"][0] if ts["writes"] else None,
            "server_last_write_seconds": ts["writes"][-1] if ts["writes"] else None,
            "server_response_end_seconds": server_end,
            "download_elapsed_seconds": round(elapsed, 3),
            "progress_events": progress_events,
            "phase_events": phase_events,
            "phases": phases,
            "first_progress_seconds": progress_events[0]["t"] if progress_events else None,
            "first_intermediate_progress_seconds": intermediate[0]["t"] if intermediate else None,
            "intermediate_progress_count": len(intermediate),
            "intermediate_before_server_end": [e for e in intermediate if server_end is not None and e["t"] < server_end - 0.5],
            "final_path": str(out),
            "final_exists": out.is_file(),
            "final_size": out.stat().st_size if out.is_file() else 0,
            "part_files_left": [p.name for p in dest.glob("*.part-*")],
        }
        write_evidence("慢响应3秒_证据.json", evidence)
        assert server_end is not None and server_end >= 3.0, evidence
        assert elapsed >= 3.0, elapsed
        assert out.is_file() and out.stat().st_size == len(body) and out.read_bytes() == body
        assert not evidence["part_files_left"]
        assert len(intermediate) >= 4, evidence
        first_mid = intermediate[0]
        assert first_mid["t"] < server_end - 1.0, ("first progress was not mid-response", first_mid, server_end)
        assert first_mid["part_count"] == 1 and first_mid["part_size"] == first_mid["done"] and first_mid["done"] > 0, first_mid
        assert all(e["part_count"] == 1 and e["part_size"] == e["done"] for e in intermediate), evidence["progress_events"]
        assert progress_events[-1]["done"] == len(body) and progress_events[-1]["total"] == len(body)
        assert phases[:2] == ["connecting", "downloading"], phases
        assert phases[-2:] == ["verifying", "verified"], phases
        assert phase_map["verifying"] >= server_end - 0.02, ("verification started before response ended", phase_map, server_end)
        assert phases.count("connecting") == 1 and phases.count("verified") == 1
        return {k: evidence[k] for k in ("bytes", "server_response_end_seconds", "download_elapsed_seconds",
                                         "first_intermediate_progress_seconds", "intermediate_progress_count",
                                         "phases", "final_size")}


# ---------------------------------------------------------------------------
# 3. Real HTTPS transport edge cases | ZH: HTTPS 传输边界
# ---------------------------------------------------------------------------
def test_https_transport_edge_cases():
    "ZH: 真实 HTTPS 覆盖无 Content-Length、chunked、错误长度头、超长/截断正文、SHA 失败、超时、断网/连接重置、取消、HTTPS→HTTP 降级、http:// 拒绝、未授权零请求。 EN: Real HTTPS covers missing Content-Length, chunked, wrong length header, overlong/truncated bodies, SHA failure, timeout, connection reset/refusal, cancel, HTTPS→HTTP downgrade, http:// rejection and zero requests without consent."
    BODY = b"A" * 200000
    state = {"requests": [], "counts": {}}
    routes = {
        "/asset/nolength": {"body": BODY[:120000], "kind": "nolength"},
        "/asset/chunked": {"body": BODY[:150000], "kind": "chunked"},
        "/asset/wrongheader": {"body": BODY[:50000], "kind": "wrongheader"},
        "/asset/wrongbodylong": {"body": BODY[:50000] + b"Z" * 100, "kind": "normal"},
        "/asset/truncated": {"body": BODY[:50000], "kind": "truncated"},
        "/asset/shabad": {"body": b"B" * 40000, "kind": "normal"},
        "/asset/timeout": {"body": BODY[:40000], "kind": "timeout"},
        "/asset/reset": {"body": BODY[:40000], "kind": "reset"},
        "/asset/cancel": {"body": b"C" * 300000, "kind": "cancel"},
        "/asset/redirhttp": {"body": BODY[:50000], "kind": "redirhttp"},
        "/asset/normal": {"body": BODY[:40000], "kind": "normal"},
    }

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        def log_message(self, *a):
            pass
        def do_GET(self):
            p = urlparse(self.path).path
            state["requests"].append(p); state["counts"][p] = state["counts"].get(p, 0) + 1
            spec = routes.get(p)
            try:
                if spec is None:
                    self.send_response(404); self.send_header("Content-Length", "0"); self.end_headers(); return
                kind, body = spec["kind"], spec["body"]
                if kind == "redirhttp":
                    self.send_response(302)
                    self.send_header("Location", "http://127.0.0.1:%d/asset/normal" % self.server.server_address[1])
                    self.send_header("Content-Length", "0"); self.send_header("Connection", "close"); self.end_headers()
                    self.close_connection = True; return
                if kind == "nolength":
                    self.send_response(200); self.send_header("Connection", "close"); self.end_headers()
                    self.wfile.write(body); self.wfile.flush(); self.close_connection = True; return
                if kind == "chunked":
                    self.send_response(200); self.send_header("Transfer-Encoding", "chunked")
                    self.send_header("Connection", "close"); self.end_headers()
                    for i in range(0, len(body), 10000):
                        c = body[i:i + 10000]
                        self.wfile.write(("%x\r\n" % len(c)).encode("ascii") + c + b"\r\n"); self.wfile.flush()
                    self.wfile.write(b"0\r\n\r\n"); self.wfile.flush(); self.close_connection = True; return
                if kind == "wrongheader":
                    self.send_response(200); self.send_header("Content-Length", str(len(body) + 100))
                    self.send_header("Connection", "close"); self.end_headers()
                    self.wfile.write(body); self.wfile.flush(); self.close_connection = True; return
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Connection", "close"); self.end_headers()
                if kind == "truncated":
                    self.wfile.write(body[:len(body) // 2]); self.wfile.flush(); self.close_connection = True; return
                if kind == "timeout":
                    self.wfile.flush(); time.sleep(1.5)
                    try:
                        self.wfile.write(body); self.wfile.flush()
                    except (BrokenPipeError, ConnectionResetError, OSError):
                        pass
                    self.close_connection = True; return
                if kind == "reset":
                    self.wfile.write(body[:5000]); self.wfile.flush(); time.sleep(0.05)
                    try:
                        self.connection.shutdown(socket.SHUT_RDWR); self.connection.close()
                    except OSError:
                        pass
                    self.close_connection = True; return
                if kind == "cancel":
                    for i in range(0, len(body), 30000):
                        self.wfile.write(body[i:i + 30000]); self.wfile.flush(); time.sleep(0.2)
                    self.close_connection = True; return
                self.wfile.write(body); self.wfile.flush(); self.close_connection = True
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass

    results = {}
    with tempfile.TemporaryDirectory() as td, TLSServer(td, Handler) as srv:
        dest = Path(td) / "dl"
        def run_case(name, route, *, expected=None, sha=None, expected_bytes=None, timeout=5.0,
                     allow_network=True, cancel_after=None, url=None, filename=None):
            body = routes.get(route, {}).get("body", b"")
            fn = filename or ("ArrayReader-2.0.0-win-x64-setup.exe")
            asset = {"filename": fn, "url": url if url is not None else srv.base + route,
                     "bytes": int(expected_bytes if expected_bytes is not None else len(body)),
                     "sha256": sha if sha is not None else sha256_bytes(expected if expected is not None else body)}
            before = len(state["requests"])
            ev = {"progress": [], "phases": []}
            cancel = threading.Event()
            def prog(done, total):
                ev["progress"].append([int(done), int(total)])
                if cancel_after is not None and len(ev["progress"]) >= int(cancel_after):
                    cancel.set()
            t0 = time.monotonic()
            err = None
            out = None
            try:
                out = S.download_verified_asset(asset, dest / name, allow_network=allow_network, timeout=timeout,
                                                cafile=str(srv.cert_f), progress=prog,
                                                phase=lambda ph: ev["phases"].append(str(ph)),
                                                cancel=cancel if cancel_after is not None else None)
            except S.SoftwareError as exc:
                err = {"type": type(exc).__name__, "code": getattr(exc, "code", ""), "message": str(exc)}
            except Exception as exc:
                err = {"type": type(exc).__name__, "code": getattr(exc, "code", ""), "message": str(exc)}
            elapsed = time.monotonic() - t0
            d = dest / name
            leftover_parts = [p.name for p in d.glob("*.part-*")] if d.exists() else []
            rec = {"route": route, "url": asset["url"], "expected_bytes": asset["bytes"], "elapsed": round(elapsed, 3),
                   "error": err, "out": str(out) if out else None,
                   "final_exists": bool(out and out.is_file()), "final_size": out.stat().st_size if out and out.is_file() else 0,
                   "part_files_left": leftover_parts, "progress_count": len(ev["progress"]),
                   "last_progress": ev["progress"][-1] if ev["progress"] else None, "phases": ev["phases"],
                   "requests_before": before, "requests_after": len(state["requests"]),
                   "requests_for_case": len(state["requests"]) - before}
            results[name] = rec
            return rec, ev

        # No Content-Length (close-delimited) | ZH: 无 Content-Length（以连接关闭界定长度）
        rec, ev = run_case("nolength", "/asset/nolength")
        assert rec["error"] is None and rec["final_exists"] and rec["final_size"] == len(routes["/asset/nolength"]["body"]), rec
        assert rec["last_progress"] == [len(routes["/asset/nolength"]["body"])] * 2 and rec["phases"] == ["connecting", "downloading", "verifying", "verified"], rec
        # chunked | ZH: 分块传输
        rec, ev = run_case("chunked", "/asset/chunked")
        assert rec["error"] is None and rec["final_exists"] and rec["final_size"] == len(routes["/asset/chunked"]["body"]), rec
        assert rec["last_progress"] == [len(routes["/asset/chunked"]["body"])] * 2, rec
        # wrong Content-Length header (larger than catalog bytes) => fail fast, no truncation | ZH: Content-Length 头错误（大于目录字节数）→ 立即失败，不截断
        rec, ev = run_case("wrong_header", "/asset/wrongheader")
        assert rec["error"] and rec["error"]["code"] == "size_mismatch", rec
        assert not rec["final_exists"] and rec["part_files_left"] == [], rec
        # declared header matches actual overlong body, but catalog says shorter => fail as soon as expected exceeded | ZH: 声明长度与实际超长响应体一致，但目录更短 → 超过预期即失败
        rec, ev = run_case("wrong_body_long", "/asset/wrongbodylong", expected_bytes=50000, sha=sha256_bytes(BODY[:50000]))
        assert rec["error"] and rec["error"]["code"] == "size_mismatch", rec
        assert not rec["final_exists"] and rec["part_files_left"] == [], rec
        # truncated body (header promises catalog bytes) | ZH: 响应体截断（头部承诺目录字节数）
        rec, ev = run_case("truncated", "/asset/truncated")
        assert rec["error"] and rec["error"]["code"] in ("size_mismatch", "network_error"), rec
        assert rec["error"]["code"] == "size_mismatch", rec
        assert not rec["final_exists"] and rec["part_files_left"] == [], rec
        # SHA mismatch with correct length | ZH: 长度正确但 SHA 不匹配
        rec, ev = run_case("sha_bad", "/asset/shabad", expected=BODY[:40000])
        assert rec["error"] and rec["error"]["code"] == "sha256_mismatch", rec
        assert not rec["final_exists"] and rec["part_files_left"] == [], rec
        assert rec["phases"][-2:] == ["downloading", "verifying"] or "verifying" in rec["phases"], rec
        # timeout (server stalls after headers) | ZH: 超时（服务器在响应头后停滞）
        rec, ev = run_case("timeout", "/asset/timeout", timeout=0.4)
        assert rec["error"] and rec["error"]["code"] == "timeout", rec
        assert rec["elapsed"] < 1.2, rec
        assert not rec["final_exists"] and rec["part_files_left"] == [], rec
        # connection reset after partial body | ZH: 部分响应体后连接重置
        rec, ev = run_case("reset", "/asset/reset")
        assert rec["error"] and rec["error"]["code"] in ("network_error", "size_mismatch"), rec
        assert not rec["final_exists"] and rec["part_files_left"] == [], rec
        # connection refused (offline / network down) | ZH: 连接被拒绝（离线/断网）
        sock = socket.socket(); sock.bind(("127.0.0.1", 0)); closed_port = sock.getsockname()[1]; sock.close()
        rec, ev = run_case("refused", "/asset/normal", url="https://127.0.0.1:%d/asset/normal" % closed_port, timeout=2.0)
        assert rec["error"] and rec["error"]["code"] in ("network_error", "timeout"), rec
        assert not rec["final_exists"] and rec["part_files_left"] == [], rec
        # cancel mid-stream | ZH: 流式下载中途取消
        rec, ev = run_case("cancel", "/asset/cancel", cancel_after=2)
        assert rec["error"] and rec["error"]["code"] == "cancelled", rec
        assert rec["elapsed"] < 2.0 and 2 <= rec["progress_count"] < 10, rec
        assert not rec["final_exists"] and rec["part_files_left"] == [], rec
        # HTTPS redirect downgrade | ZH: HTTPS 重定向降级
        rec, ev = run_case("redirect_http", "/asset/redirhttp")
        assert rec["error"] and rec["error"]["code"] == "insecure_redirect", rec
        assert not rec["final_exists"] and rec["part_files_left"] == [], rec
        # plain http asset rejected before any request | ZH: 明文 HTTP 资产在发出请求前被拒绝
        before = len(state["requests"])
        rec, ev = run_case("plain_http", "/asset/normal", url="http://127.0.0.1:%d/asset/normal" % srv.port)
        assert rec["error"] and rec["error"]["code"] == "insecure_source", rec
        assert len(state["requests"]) == before, "plain HTTP made a request"
        # no consent => no request | ZH: 未授权 → 零请求
        before = len(state["requests"])
        rec, ev = run_case("no_network", "/asset/normal", allow_network=False)
        assert rec["error"] and rec["error"]["code"] == "no_network", rec
        assert len(state["requests"]) == before, "no-consent download made a request"
        write_evidence("HTTPS边界_证据.json", {"cases": results, "request_counts": state["counts"],
                                              "tls": "127.0.0.1 self-signed cert via cafile", "no_external_network": True})
    summary = {k: (v["error"]["code"] if v["error"] else "ok") for k, v in results.items()}
    assert summary["nolength"] == "ok" and summary["chunked"] == "ok"
    return summary


def expect_handoff_code(fn, code=None):
    "ZH: 断言抛 HandoffError 并返回 code。 EN: Assert HandoffError (optionally with a specific code) and return the code."
    try:
        fn()
    except H.HandoffError as exc:
        if code is not None:
            assert exc.code == code, ("expected %r, got %r: %s" % (code, exc.code, exc))
        return exc.code
    raise AssertionError("expected HandoffError%s" % ((" code=" + code) if code else ""))


# ---------------------------------------------------------------------------
# 4. Cache, offline restart, source switch and stale tasks | ZH: 缓存、离线重启、换源与旧任务
# ---------------------------------------------------------------------------
def test_cache_switch_and_stale_tasks():
    "ZH: 缓存命中标 cached→verified 且不重复下载；缓存被换/尺寸不符时重新下载；离线重启可复核计划；换源旧计划 source_changed；旧任务覆盖新文件后 verify 失败；换源时旧检查不回写。 EN: Cache hit reports cached→verified without re-download; replaced/wrong-size cache is re-downloaded; offline restart verifies plan; switched source makes old plan source_changed; an old task overwriting the new file makes verify fail; in-flight old checks never write back after a source switch."
    body_a = b"A" * 150000
    body_b = b"B" * 150000
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        info_a = make_signed_source(tmp / "srcA", version="2.0.0", body=body_a, sequence=1)
        info_b = make_signed_source(tmp / "srcB", version="2.0.0", body=body_b, sequence=1)
        work = tmp / "work"; work.mkdir()
        svc, qs = make_service(work, info_a["source"])
        dec = checked(svc)
        asset = dec["target"]["_asset"]
        cache = work / "software_downloads"
        calls = []
        current = {"body": body_a}
        def fetcher(url):
            calls.append(url)
            return current["body"]
        svc.fetcher = fetcher
        phases1, prog1 = [], []
        out1 = svc.download_asset(asset, cache, progress=lambda d, t: prog1.append((d, t)), phase=phases1.append)
        assert out1.is_file() and out1.read_bytes() == body_a, out1
        assert phases1 == ["downloading", "verifying", "verified"], phases1
        assert prog1 and prog1[-1] == (len(body_a), len(body_a)) and len(calls) == 1, (prog1, calls)
        ev = {"first_download": {"phases": phases1, "progress_events": len(prog1), "calls": len(calls)}}
        # Cache hit: cached -> verified, no progress, no fetch. | ZH: 缓存命中：cached → verified，无进度、无抓取。
        phases2, prog2 = [], []
        out2 = svc.download_asset(asset, cache, progress=lambda d, t: prog2.append((d, t)), phase=phases2.append)
        assert out2 == out1 and phases2 == ["cached", "verified"], phases2
        assert prog2 == [] and len(calls) == 1, (prog2, calls)
        ev["cache_hit"] = {"phases": phases2, "progress_events": len(prog2), "calls": len(calls)}
        # Same-size corruption: reports cached, re-verification fails, re-downloads. | ZH: 同大小损坏：报告缓存，复核失败后重新下载。
        out1.write_bytes(b"X" * len(body_a))
        phases3 = []
        out3 = svc.download_asset(asset, cache, phase=phases3.append)
        assert out3.read_bytes() == body_a and len(calls) == 2, (phases3, calls)
        assert phases3[0] == "cached" and phases3[-2:] == ["verifying", "verified"] and "downloading" in phases3, phases3
        ev["same_size_cache_corruption"] = {"phases": phases3, "calls": len(calls)}
        # Different-size corruption: not a cache hit; fresh download. | ZH: 不同大小损坏：不算缓存命中，重新下载。
        out3.write_bytes(b"short")
        phases4 = []
        out4 = svc.download_asset(asset, cache, phase=phases4.append)
        assert out4.read_bytes() == body_a and len(calls) == 3 and "cached" not in phases4, (phases4, calls)
        assert phases4 == ["downloading", "verifying", "verified"], phases4
        ev["different_size_cache_corruption"] = {"phases": phases4, "calls": len(calls)}
        # Offline restart: cache catalog + cached installer; plan is deterministic and re-verifiable. | ZH: 离线重启：缓存目录 + 缓存安装包；计划确定且可复核。
        offline, _ = make_service(work, info_a["source"])
        dec_off = offline.decision()
        assert dec_off["state"] == "update_available" and dec_off.get("cached") is True, dec_off
        plan_online = H.build_install_plan(svc, out4, cache_dir=cache)
        plan_offline = H.build_install_plan(offline, out4, cache_dir=cache)
        assert plan_online == plan_offline and plan_online["identity"] == plan_offline["identity"]
        offline_phases = []
        out_off = offline.download_asset(dec_off["target"]["_asset"], cache, phase=offline_phases.append)
        assert out_off == out4 and offline_phases == ["cached", "verified"], offline_phases
        assert H.verify_install_plan(offline, plan_offline).get("verified") is True
        ev["offline_restart"] = {"decision_state": dec_off["state"], "cached": dec_off["cached"],
                                 "identity": plan_offline["identity"], "cache_hit_phases": offline_phases}
        # Source switch: old plan is source_changed; new source downloads its own bytes.
        # ZH: 先清掉只用于下载计数的 fetcher，否则检查会拿到资产字节而不是签名目录。
        # EN: Clear the download-counting fetcher first, otherwise the check would receive asset bytes instead of a signed catalog.
        svc.fetcher = None
        svc.configure(source=info_b["source"])
        dec_b = checked(svc)
        svc.fetcher = fetcher
        assert dec_b["target"]["_asset"]["sha256"] == sha256_bytes(body_b), dec_b
        current["body"] = body_b
        phases_b = []
        out_b = svc.download_asset(dec_b["target"]["_asset"], cache, phase=phases_b.append)
        assert out_b.read_bytes() == body_b and len(calls) == 4, (phases_b, calls)
        assert phases_b[0] == "cached" and phases_b[-1] == "verified", phases_b
        plan_b = H.build_install_plan(svc, out_b, cache_dir=cache)
        assert plan_b["source"] == info_b["source"] and plan_b["identity"] != plan_online["identity"]
        code_old_plan = expect_handoff_code(lambda: H.verify_install_plan(svc, plan_online), "source_changed")
        ev["source_switch"] = {"old_plan_verify": code_old_plan, "plan_b_source": plan_b["source"],
                               "download_phases": phases_b, "calls": len(calls)}
        # Simulate the old task finishing after the new one and overwriting the cache file. | ZH: 模拟旧任务在新任务之后完成并覆盖缓存文件。
        out_b.write_bytes(body_a)
        code_sha = expect_handoff_code(lambda: H.verify_install_plan(svc, plan_b), "sha256_mismatch")
        code_build = expect_handoff_code(lambda: H.build_install_plan(svc, out_b, cache_dir=cache), "sha256_mismatch")
        out_b.write_bytes(body_b)
        assert H.verify_install_plan(svc, plan_b).get("verified") is True
        ev["stale_task_after_new"] = {"old_task_overwrote_file": True, "verify_code": code_sha, "build_code": code_build,
                                      "restored_verify": True}
        # In-flight old check must not write back after source switch. | ZH: 进行中的旧检查在换源后不得回写。
        chk = tmp / "chk"; chk.mkdir()
        info_a2 = make_signed_source(chk / "srcA", version="3.0.0", body=b"a", sequence=1)
        info_b2 = make_signed_source(chk / "srcB", version="3.0.1", body=b"b", sequence=2)
        env_a = json.dumps(info_a2["env"]).encode("utf-8")
        env_b = json.dumps(info_b2["env"]).encode("utf-8")
        entered = threading.Event(); release = threading.Event(); check_calls = []
        def blocking_fetcher(url):
            check_calls.append(url)
            if len(check_calls) == 1:
                entered.set(); release.wait(5)
                return env_a
            return env_b
        svc_chk, _ = make_service(chk, "https://updates.invalid/a/stable.json", allow_network=True,
                                  fetcher=blocking_fetcher, host="2.0.0")
        assert svc_chk.check_async(manual=True) is True and entered.wait(2), "first check did not enter fetcher"
        svc_chk.configure(source="https://updates.invalid/b/stable.json")
        release.set(); time.sleep(0.3)
        assert svc_chk.catalog is None and svc_chk.decision()["state"] in ("not_checked", "error"), svc_chk.decision()
        assert svc_chk.check_async(manual=True) is True and svc_chk.wait_check(5), svc_chk.error
        d_chk = svc_chk.decision()
        assert d_chk["state"] == "update_available" and d_chk["target"]["version"] == "3.0.1", d_chk
        ev["inflight_check_after_source_switch"] = {"calls": check_calls, "state": d_chk["state"],
                                                   "target": d_chk["target"]["version"]}
        write_evidence("缓存与换源_证据.json", ev)
    return {"cache_hit_phases": ["cached", "verified"], "old_plan": "source_changed",
            "stale_overwrite": code_sha, "inflight_source_switch": "old result discarded"}


# ---------------------------------------------------------------------------
# 5. Install plan validation | ZH: 安装计划与资产校验
# ---------------------------------------------------------------------------
def test_install_plan_validation():
    "ZH: 只接受当前可信/未过期目录中匹配渠道、产品、架构、平台、安装形态、版本的 installer 资产；验证确定性 plan、篡改/换文件/越界/便携 ZIP/换源换通道换目标/过期/跳过/缓存签名/明文 HTTP 全部拒绝。 EN: Accept only an unexpired installer asset matching channel, product, arch, platform, install form and version from the current trusted catalog; verify deterministic plan and reject tamper, swapped file, path escape, portable ZIP, source/channel/target changes, expiry, skip, cache signature tamper and plain HTTP."
    standin = standin_exe_bytes()

    def full_flow(root, name, version="2.0.0", body=None, *, pinfo=None, source_kwargs=None, host="1.2.1"):
        work = Path(root) / name
        work.mkdir(parents=True, exist_ok=True)
        info = make_signed_source(work / "src", version=version, body=standin if body is None else body,
                                  **(source_kwargs or {}))
        svc, qs = make_service(work, info["source"], pinfo=pinfo, host=host)
        cache = work / "software_downloads"
        dec = checked(svc)
        out = svc.download_asset(dec["target"]["_asset"], cache)
        plan = H.build_install_plan(svc, out, cache_dir=cache)
        return {"work": work, "info": info, "svc": svc, "cache": cache, "out": out, "plan": plan, "dec": dec, "qs": qs}

    ev = {"positive": {}, "cases": {}}
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        # ---- Positive: deterministic plan bound to asset identity. | ZH: ---- 正向：与资产身份绑定的确定性计划。
        flow = full_flow(tmp, "base")
        svc, cache, out, plan, info = flow["svc"], flow["cache"], flow["out"], flow["plan"], flow["info"]
        required = ("installer_path", "filename", "version", "current_version", "channel", "source",
                    "asset_sha256", "bytes", "identity")
        assert all(k in plan for k in required), [k for k in required if k not in plan]
        assert plan["schema"] == 1 and plan["kind"] == "software_install_plan" and plan["product"] == "ArrayReader"
        assert plan["item_id"] == "arrayreader" and plan["installer_path"] == str(out.resolve())
        assert plan["filename"] == info["installer_name"] and plan["version"] == "2.0.0"
        assert plan["current_version"] == "1.2.1" and plan["channel"] == "stable" and plan["target_channel"] == "stable"
        assert plan["source"] == info["source"] and plan["asset_sha256"] == info["installer_sha"]
        assert plan["bytes"] == len(standin) and plan["install_form"] == "installer" and plan["format"] == "exe-installer"
        assert plan["cache_dir"] == str(cache.resolve()) and re.fullmatch(r"[0-9a-f]{64}", plan["identity"])
        json.dumps(plan)  # JSON-serialisable | ZH: JSON 可序列化
        plan_again = H.build_install_plan(svc, out, cache_dir=cache)
        assert plan_again == plan and H.plan_identity(plan) == plan["identity"]
        plan_default_cache = H.build_install_plan(svc, out)  # derives service.cache_dir.parent/software_downloads | ZH: 推导 service.cache_dir.parent/software_downloads
        assert plan_default_cache == plan, "default cache_dir derivation differs"
        verified = H.verify_install_plan(svc, plan)
        assert verified.get("verified") is True and verified["identity"] == plan["identity"]
        assert {k: verified[k] for k in H.PLAN_BINDING_KEYS} == {k: plan[k] for k in H.PLAN_BINDING_KEYS}
        assert H.validate_install_plan(plan) == plan
        ev["positive"] = {"required_fields_present": list(required), "plan_field_count": len(plan),
                          "identity": plan["identity"], "deterministic": True, "verified": True,
                          "default_cache_dir_matches": True, "installer_path": plan["installer_path"]}

        # ---- Rejections without rebuilding fixtures. | ZH: ---- 拒绝项（不重建夹具）。
        tampered = dict(plan, version="9.9.9")
        ev["cases"]["plan_tampered_identity"] = expect_handoff_code(lambda: H.verify_install_plan(svc, tampered), "identity_mismatch")
        assert expect_handoff_code(lambda: H.validate_install_plan(tampered), "identity_mismatch") == "identity_mismatch"
        tampered_path = dict(plan, installer_path=str(cache / "other.exe"))
        ev["cases"]["plan_tampered_path"] = expect_handoff_code(lambda: H.verify_install_plan(svc, tampered_path), "identity_mismatch")
        ev["cases"]["path_only_requires_plan"] = expect_handoff_code(lambda: H.validate_install_plan(str(out)), "plan_required")

        original = out.read_bytes()
        try:
            out.write_bytes(b"Z" * len(original))  # same size, different bytes | ZH: 同大小、不同字节
            ev["cases"]["file_swapped_same_size"] = expect_handoff_code(lambda: H.verify_install_plan(svc, plan), "sha256_mismatch")
            assert expect_handoff_code(lambda: H.build_install_plan(svc, out, cache_dir=cache), "sha256_mismatch") == "sha256_mismatch"
            out.write_bytes(original[:len(original) // 2])
            ev["cases"]["file_swapped_size"] = expect_handoff_code(lambda: H.verify_install_plan(svc, plan), "size_mismatch")
            out.write_bytes(original)
            assert H.verify_install_plan(svc, plan).get("verified") is True
        finally:
            out.write_bytes(original)

        outside = tmp / "outside" / info["installer_name"]
        outside.parent.mkdir(parents=True, exist_ok=True); outside.write_bytes(original)
        ev["cases"]["outside_cache"] = expect_handoff_code(lambda: H.build_install_plan(svc, outside, cache_dir=cache), "outside_cache")
        traversal = cache / ".." / "outside" / info["installer_name"]
        try:
            code_trav = H.build_install_plan(svc, traversal, cache_dir=cache)
            ev["cases"]["traversal_resolves_inside"] = "accepted" if Path(code_trav["installer_path"]).is_relative_to(cache) else "bad"
        except H.HandoffError as exc:
            ev["cases"]["traversal_escape"] = exc.code
        renamed = cache / ("Renamed-" + info["installer_name"])
        renamed.write_bytes(original)
        ev["cases"]["renamed_in_cache"] = expect_handoff_code(lambda: H.build_install_plan(svc, renamed, cache_dir=cache), "filename_mismatch")
        missing_path = cache / info["installer_name"]
        backup = missing_path.read_bytes(); missing_path.unlink()
        ev["cases"]["missing_file"] = expect_handoff_code(lambda: H.build_install_plan(svc, missing_path, cache_dir=cache), "missing_file")
        missing_path.write_bytes(backup)
        link = cache / ("Link-" + info["installer_name"])
        try:
            os.symlink(str(outside), str(link))
            ev["cases"]["symlink_installer"] = expect_handoff_code(lambda: H.build_install_plan(svc, link, cache_dir=cache), "unsafe_path")
        except (OSError, NotImplementedError) as exc:
            ev["cases"]["symlink_installer"] = "skipped_no_symlink_privilege: " + type(exc).__name__
        # cache_dir None with no service cache -> no_cache_dir | ZH: cache_dir 为 None 且服务无缓存 → no_cache_dir
        old_cache_dir = svc.cache_dir
        try:
            svc.cache_dir = None
            ev["cases"]["no_cache_dir"] = expect_handoff_code(lambda: H.build_install_plan(svc, out, cache_dir=None), "no_cache_dir")
        finally:
            svc.cache_dir = old_cache_dir

        # ---- Portable ZIP never yields an install plan. | ZH: ---- 便携 ZIP 永不产生安装计划。
        pwork = tmp / "portable"; pwork.mkdir()
        pinfo = make_signed_source(pwork / "src", version="2.0.0", body=standin)
        psvc, _ = make_service(pwork, pinfo["source"], pinfo=PINFO_PORTABLE)
        pdec = checked(psvc)
        assert pdec["target"]["_asset"]["install_form"] == "portable", pdec["target"]["_asset"]
        pcache = pwork / "software_downloads"
        pout = psvc.download_asset(pdec["target"]["_asset"], pcache)
        ev["cases"]["portable_zip"] = expect_handoff_code(lambda: H.build_install_plan(psvc, pout, cache_dir=pcache), "portable_not_installable")
        assert H.verify_install_plan(svc, plan).get("verified") is True  # base plan still valid in its own service | ZH: 基础计划在其所属服务中仍有效
        # ---- Wrong format / product / http asset. | ZH: ---- 错误格式/产品/HTTP 资产。
        fwork = tmp / "badformat"; fwork.mkdir()
        finfo = make_signed_source(fwork / "src", version="2.0.0", body=standin, installer_format="zip-portable")
        fsvc, _ = make_service(fwork, finfo["source"])
        fdec = checked(fsvc); fcache = fwork / "software_downloads"; fout = fsvc.download_asset(fdec["target"]["_asset"], fcache)
        ev["cases"]["installer_bad_format"] = expect_handoff_code(lambda: H.build_install_plan(fsvc, fout, cache_dir=fcache), "unsupported_format")
        prwork = tmp / "badproduct"; prwork.mkdir()
        prinfo = make_signed_source(prwork / "src", version="2.0.0", body=standin)
        bad_doc = json.loads(json.dumps(prinfo["doc"]))
        bad_name = "OtherTool-2.0.0-win-x64-setup.exe"
        bad_doc["items"][0]["assets"][0]["filename"] = bad_name
        bad_doc["items"][0]["assets"][0]["url"] = "../assets/" + bad_name
        prinfo["source"] = str(Path(prinfo["source"]))
        Path(prinfo["source"]).write_text(json.dumps(F.make_envelope("software", "test", KEY_ID, bad_doc, KEY)), encoding="utf-8")
        prsvc, _ = make_service(prwork, prinfo["source"])
        prdec = checked(prsvc); prcache = prwork / "software_downloads"; prcache.mkdir()
        (prcache / bad_name).write_bytes(standin)
        ev["cases"]["non_arrayreader_product"] = expect_handoff_code(lambda: H.build_install_plan(prsvc, prcache / bad_name, cache_dir=prcache), "product_mismatch")
        hwork = tmp / "httpasset"; hwork.mkdir()
        hinfo = make_signed_source(hwork / "src", version="2.0.0", body=standin,
                                   installer_url="http://127.0.0.1:9/" + "ArrayReader-2.0.0-win-x64-setup.exe")
        hsvc, _ = make_service(hwork, hinfo["source"])
        hdec = checked(hsvc); hcache = hwork / "software_downloads"; hcache.mkdir()
        (hcache / hinfo["installer_name"]).write_bytes(standin)
        ev["cases"]["http_asset_url"] = expect_handoff_code(lambda: H.build_install_plan(hsvc, hcache / hinfo["installer_name"], cache_dir=hcache), "insecure_source")
        # ---- Temporal / state drift. | ZH: ---- 时间/状态漂移。
        ework = tmp / "expired"; ework.mkdir()
        einfo = make_signed_source(ework / "src", version="2.0.0", body=standin)
        esvc, _ = make_service(ework, einfo["source"])
        edec = checked(esvc); ecache = ework / "software_downloads"; eout = esvc.download_asset(edec["target"]["_asset"], ecache)
        eplan = H.build_install_plan(esvc, eout, cache_dir=ecache)
        esvc.now = lambda: NOW + 400 * 86400
        ev["cases"]["catalog_expired"] = expect_handoff_code(lambda: H.verify_install_plan(esvc, eplan), "catalog_expired")
        assert expect_handoff_code(lambda: H.build_install_plan(esvc, eout, cache_dir=ecache), "catalog_expired") == "catalog_expired"
        # Skipped target. | ZH: 已跳过的目标。
        swork = tmp / "skipped"; swork.mkdir()
        sinfo = make_signed_source(swork / "src", version="2.0.0", body=standin)
        ssvc, _ = make_service(swork, sinfo["source"])
        sdec = checked(ssvc); scache = swork / "software_downloads"; sout = ssvc.download_asset(sdec["target"]["_asset"], scache)
        splan = H.build_install_plan(ssvc, sout, cache_dir=scache)
        assert ssvc.skip_current() is True
        ev["cases"]["target_skipped"] = expect_handoff_code(lambda: H.verify_install_plan(ssvc, splan), "target_skipped")
        # Channel change. | ZH: 通道变更。
        cwork = tmp / "channel"; cwork.mkdir()
        cinfo = make_signed_source(cwork / "src", version="2.0.0", body=standin)
        csvc, _ = make_service(cwork, cinfo["source"])
        cdec = checked(csvc); ccache = cwork / "software_downloads"; cout = csvc.download_asset(cdec["target"]["_asset"], ccache)
        cplan = H.build_install_plan(csvc, cout, cache_dir=ccache)
        csvc.configure(channel="beta")
        ev["cases"]["channel_changed"] = expect_handoff_code(lambda: H.verify_install_plan(csvc, cplan), "channel_changed")
        # Current version change. | ZH: 当前版本变更。
        vwork = tmp / "version"; vwork.mkdir()
        vinfo = make_signed_source(vwork / "src", version="2.0.0", body=standin)
        vsvc, _ = make_service(vwork, vinfo["source"])
        vdec = checked(vsvc); vcache = vwork / "software_downloads"; vout = vsvc.download_asset(vdec["target"]["_asset"], vcache)
        vplan = H.build_install_plan(vsvc, vout, cache_dir=vcache)
        vsvc2, _ = make_service(vwork, vinfo["source"], host="1.2.2")
        ev["cases"]["current_version_changed"] = expect_handoff_code(lambda: H.verify_install_plan(vsvc2, vplan), "current_version_changed")
        # Target version change (same source, new sequence/catalog). | ZH: 目标版本变更（同来源、新序号/目录）。
        twork = tmp / "target"; twork.mkdir()
        tinfo = make_signed_source(twork / "src", version="2.0.0", body=standin, sequence=1)
        tsvc, _ = make_service(twork, tinfo["source"])
        tdec = checked(tsvc); tcache = twork / "software_downloads"; tout = tsvc.download_asset(tdec["target"]["_asset"], tcache)
        tplan = H.build_install_plan(tsvc, tout, cache_dir=tcache)
        make_signed_source(twork / "src", version="2.0.1", body=standin, sequence=2)
        tdec2 = checked(tsvc)
        assert tdec2["target"]["version"] == "2.0.1", tdec2
        ev["cases"]["target_changed"] = expect_handoff_code(lambda: H.verify_install_plan(tsvc, tplan), "target_changed")
        assert expect_handoff_code(lambda: H.build_install_plan(tsvc, tout, cache_dir=tcache), "filename_mismatch") == "filename_mismatch"
        # Source change. | ZH: 来源变更。
        s2work = tmp / "source"; s2work.mkdir()
        s2a = make_signed_source(s2work / "srcA", version="2.0.0", body=standin)
        s2svc, _ = make_service(s2work, s2a["source"])
        s2dec = checked(s2svc); s2cache = s2work / "software_downloads"; s2out = s2svc.download_asset(s2dec["target"]["_asset"], s2cache)
        s2plan = H.build_install_plan(s2svc, s2out, cache_dir=s2cache)
        s2b = make_signed_source(s2work / "srcB", version="2.0.0", body=standin + b"B")
        s2svc.configure(source=s2b["source"]); checked(s2svc)
        ev["cases"]["source_changed"] = expect_handoff_code(lambda: H.verify_install_plan(s2svc, s2plan), "source_changed")
        # Signed catalog cache tamper (revalidated_catalog cross-check). | ZH: 已签名目录缓存被篡改（revalidated_catalog 交叉核对）。
        svc2, _ = make_service(tmp / "cachetamper", info["source"])
        svc2.cache_dir.mkdir(parents=True, exist_ok=True)
        checked(svc2)
        cpath = Path(svc2._identity_path())
        cbackup = cpath.read_bytes()
        try:
            rec = json.loads(cbackup.decode("utf-8"))
            sig = bytearray(base64.b64decode(rec["envelope"]["sig_b64"])); sig[0] ^= 1
            rec["envelope"]["sig_b64"] = base64.b64encode(bytes(sig)).decode("ascii")
            cpath.write_text(json.dumps(rec), encoding="utf-8")
            code_cat = expect_handoff_code(lambda: H.verify_install_plan(svc2, plan))
            assert code_cat in ("bad_signature", "cache_invalid"), code_cat
            ev["cases"]["cached_catalog_signature_tampered"] = code_cat
        finally:
            cpath.write_bytes(cbackup)
        # Plain HTTP source and missing trust. | ZH: 明文 HTTP 来源与信任缺失。
        http_svc, _ = make_service(tmp / "httpsrc", "http://127.0.0.1:9/stable.json", allow_network=True)
        ev["cases"]["http_source"] = expect_handoff_code(lambda: H.build_install_plan(http_svc, out, cache_dir=cache), "insecure_source")
        notrust_svc = S.SoftwareUpdateService(None, tmp / "notrust_cache", host_version="1.2.1", trust={"environment": "test", "keys": {}},
                                              platform_info=PINFO_INSTALLER, protocol="1.0", now_fn=lambda: NOW)
        notrust_svc.configure(source=info["source"], allow_network=False)
        ev["cases"]["no_trust"] = expect_handoff_code(lambda: H.build_install_plan(notrust_svc, out, cache_dir=cache), "no_trust")
        write_evidence("交接校验_证据.json", ev)
    return {"positive": ev["positive"], "cases": ev["cases"]}


# ---------------------------------------------------------------------------
# 6. Launcher with a fake spawn stand-in | ZH: 启动器（假 spawn 替身）
# ---------------------------------------------------------------------------
def test_launcher_fake_spawn():
    "ZH: 用假 spawn 记录 argv：固定脚本/JSON 参数、不拼接 shell、无静默参数、不执行任意路径；重复点击只 spawn 一次；不同计划活跃时拒绝；spawn 失败写日志/状态/提示/恢复路径且可重试；文件被换/缓存目录不符/仅路径均拒绝。 EN: Fake spawn records argv: fixed script/JSON args, no shell concatenation, no silent flags, no arbitrary paths; repeated clicks spawn once; a different plan is refused while active; spawn failure writes log/state/notice/recovery path and can be retried; swapped file, wrong cache dir and path-only are rejected."
    standin = standin_exe_bytes()
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        work = tmp / "work"; work.mkdir()
        info = make_signed_source(work / "src", version="2.0.0", body=standin)
        svc, _ = make_service(work, info["source"])
        dec = checked(svc); cache = work / "software_downloads"
        out = svc.download_asset(dec["target"]["_asset"], cache)
        plan = H.build_install_plan(svc, out, cache_dir=cache)
        state_dir = tmp / "handoff"
        calls = []
        class FakeProc:
            def __init__(self, pid): self.pid = pid
        def fake_spawn(argv):
            calls.append(list(argv)); return FakeProc(os.getpid())
        notes = []
        ev = {"spawn_calls": [], "notes": []}
        res = L.launch_update_handoff(plan, pid=os.getpid(), cache_dir=cache, spawn=fake_spawn,
                                      notify=lambda t, m: notes.append((t, m)), timeout=10, state_dir=state_dir)
        assert res["ok"] is True and res["started"] is True and res["duplicate"] is False, res
        assert len(calls) == 1 and all(isinstance(x, str) for x in calls[0]), calls
        argv = calls[0]
        assert argv[0].lower().endswith("powershell.exe"), argv[0]
        assert "-File" in argv and "-ConfigPath" in argv, argv
        script = Path(argv[argv.index("-File") + 1]); config = Path(argv[argv.index("-ConfigPath") + 1])
        assert script == state_dir / L.SCRIPT_NAME and config == state_dir / L.CONFIG_NAME, (script, config)
        assert script.is_file() and config.is_file(), "fixed script/config missing"
        forbidden = ["/S", "/VERYSILENT", "/SILENT", "/QUIET", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-", "-silent", "--silent"]
        assert not any(x in argv for x in forbidden), ("silent flag in argv", argv)
        assert not any(x.lower() in ("cmd.exe", "cmd", "/c") for x in argv), argv
        assert not any("://" in x for x in argv), argv
        raw_script = script.read_bytes()
        text = raw_script.decode("utf-8-sig")
        assert raw_script.startswith(b"\xef\xbb\xbf"), "PowerShell script must be UTF-8 BOM for PS 5.1"
        assert text == L.PS_SCRIPT_TEMPLATE, "script differs from fixed template"
        for token in ("Assert-Installer", "Wait-OriginalProcess", "GetProcessById", "WaitForExit", "UseShellExecute = $false",
                      "$psi.Arguments = ''", "WScript.Shell", "interactive_no_args", "exe-installer"):
            assert token in text, ("missing script guard", token)
        for banned in ("Invoke-Expression", "cmd /c", "taskkill", "Stop-Process", "Get-ChildItem", "Start-Process",
                       "ArgumentList", "http://", "https://", "ArrayReader_UpdateHandoff.args.json"):
            assert banned not in text, ("unexpected script token", banned)
        assert str(out) not in text and str(cache) not in text, "script must not interpolate paths; config carries them"
        cfg = json.loads(config.read_text(encoding="utf-8"))
        # ZH: 新 schema 2 增加 app_dir/token/mutex/lock_path；旧 schema 1 记录仍由恢复测试覆盖。 EN: Schema 2 adds app_dir/token/mutex/lock_path; legacy schema 1 records are covered by the recovery tests.
        assert cfg["schema"] == 2 and cfg["kind"] == "arrayreader.update.launcher" and cfg["mode"] == "interactive_no_args"
        assert cfg["app_dir"] and cfg["launch_token"] and cfg["mutex_name"] and cfg["lock_path"] == str(state_dir / L.LOCK_NAME)
        assert cfg["identity"] == plan["identity"] and cfg["installer_path"] == plan["installer_path"]
        assert cfg["filename"] == plan["filename"] and cfg["expected_sha256"] == plan["asset_sha256"]
        assert cfg["expected_bytes"] == plan["bytes"] and cfg["original_pid"] == os.getpid()
        assert cfg["install_form"] == "installer" and cfg["format"] == "exe-installer"
        assert cfg["interactive_prompt"] is False  # injected notify suppresses the script popup | ZH: 注入的 notify 抑制脚本弹窗
        assert notes == []
        st1 = L.read_handoff_state(cache, state_dir)
        assert st1["status"] == "starting" and st1["identity"] == plan["identity"] and st1["original_pid"] == os.getpid()
        assert st1["recovery_path"] == plan["installer_path"] and Path(st1["log_path"]).is_file()
        ev["launch"] = {"argv": argv, "config": cfg, "state": {k: st1.get(k) for k in ("status", "identity", "original_pid", "launcher_pid")},
                        "script_encoding": "utf-8-sig", "script_bytes": len(raw_script), "silent_flags_in_argv": False,
                        "script_interpolates_paths": False}
        # Repeated clicks: same plan => duplicate, no second spawn. | ZH: 重复点击：同一计划 → duplicate，不二次启动。
        res2 = L.launch_update_handoff(plan, pid=os.getpid(), cache_dir=cache, spawn=fake_spawn,
                                       notify=lambda t, m: notes.append((t, m)), timeout=10, state_dir=state_dir)
        res3 = L.launch_update_handoff(plan, pid=os.getpid(), cache_dir=cache, spawn=fake_spawn,
                                       notify=lambda t, m: notes.append((t, m)), timeout=10, state_dir=state_dir)
        assert res2["duplicate"] is True and res2["started"] is False and res3["duplicate"] is True, (res2, res3)
        assert len(calls) == 1, ("repeated clicks spawned again", len(calls))
        ev["duplicate_click"] = {"result": {k: res2.get(k) for k in ("ok", "started", "duplicate", "already_started", "status")},
                                 "spawn_count_after_3_calls": len(calls)}
        # A different plan while the first handoff is active => refused, never overwrites. | ZH: 第一个交接进行中时提交不同计划 → 拒绝，绝不覆盖。
        work_b = tmp / "workB"; work_b.mkdir()
        info_b = make_signed_source(work_b / "src", version="2.1.0", body=standin)
        svc_b, _ = make_service(work_b, info_b["source"])
        dec_b = checked(svc_b); out_b = svc_b.download_asset(dec_b["target"]["_asset"], cache)
        plan_b = H.build_install_plan(svc_b, out_b, cache_dir=cache)
        assert plan_b["identity"] != plan["identity"]
        code_busy = expect_handoff_code(lambda: L.launch_update_handoff(
            plan_b, pid=os.getpid(), cache_dir=cache, spawn=fake_spawn, notify=lambda t, m: None, timeout=10, state_dir=state_dir),
            "handoff_in_progress")
        assert len(calls) == 1
        ev["different_plan_while_active"] = {"code": code_busy, "spawn_count": len(calls)}
        # Reset -> the new plan can start afterwards. | ZH: 重置后新计划可启动。
        L.reset_handoff_state(cache, state_dir)
        res_b = L.launch_update_handoff(plan_b, pid=os.getpid(), cache_dir=cache, spawn=fake_spawn,
                                        notify=lambda t, m: None, timeout=10, state_dir=state_dir)
        assert res_b["started"] is True and len(calls) == 2, (res_b, calls)
        L.reset_handoff_state(cache, state_dir)
        # Path-only is never executed. | ZH: 仅路径计划绝不执行。
        n_before = len(calls)
        ev["path_only"] = expect_handoff_code(lambda: L.launch_update_handoff(
            str(out), pid=os.getpid(), cache_dir=cache, spawn=fake_spawn, notify=lambda t, m: None, state_dir=state_dir), "plan_required")
        # Cache dir mismatch. | ZH: 缓存目录不匹配。
        other = tmp / "other_cache"; other.mkdir()
        ev["cache_dir_mismatch"] = expect_handoff_code(lambda: L.launch_update_handoff(
            plan, pid=os.getpid(), cache_dir=other, spawn=fake_spawn, notify=lambda t, m: None, state_dir=state_dir), "cache_dir_changed")
        # File swapped before launch: re-hash at launch rejects even if plan identity is intact. | ZH: 启动前文件被替换：即使计划身份未变，启动时重新哈希也会拒绝。
        backup = out.read_bytes()
        try:
            out.write_bytes(b"Q" * len(backup))
            ev["file_swapped_before_launch"] = expect_handoff_code(lambda: L.launch_update_handoff(
                plan, pid=os.getpid(), cache_dir=cache, spawn=fake_spawn, notify=lambda t, m: None, state_dir=state_dir), "sha256_mismatch")
        finally:
            out.write_bytes(backup)
        assert len(calls) == n_before, "rejected launches must not spawn"
        # Spawn failure: log + visible notice + recovery path + failed state, then retry works once lock is released. | ZH: 启动失败：日志 + 可见提示 + 恢复路径 + failed 状态；释放锁后可重试。
        def boom(argv):
            raise OSError("simulated spawn failure")
        notes.clear()
        try:
            L.launch_update_handoff(plan, pid=os.getpid(), cache_dir=cache, spawn=boom,
                                    notify=lambda t, m: notes.append((t, m)), timeout=10, state_dir=state_dir)
            raise AssertionError("spawn failure was ignored")
        except H.HandoffError as exc:
            spawn_err_log = str(getattr(exc, "log_path", ""))
            spawn_err_state = str(getattr(exc, "state_path", ""))
            assert exc.code == "launcher_spawn_failed" and spawn_err_log and Path(spawn_err_log).is_file(), (exc.code, str(exc))
            assert Path(spawn_err_log).read_text(encoding="utf-8").strip(), "failure log is empty"
            assert exc.recovery_path == plan["installer_path"], exc.recovery_path
            assert spawn_err_state and Path(spawn_err_state).is_file()
            fail_state = json.loads(Path(spawn_err_state).read_text(encoding="utf-8"))
            assert fail_state["status"] == "failed" and fail_state["code"] == "launcher_spawn_failed"
            assert fail_state["recovery_path"] == plan["installer_path"] and fail_state["log_path"]
        assert len(notes) == 1 and plan["installer_path"] in notes[0][1] and spawn_err_log in notes[0][1], notes
        ev["spawn_failure"] = {"error_code": "launcher_spawn_failed", "notify_count": len(notes), "recovery_in_notice": True,
                               "log_has_text": True, "state": "failed"}
        # Retry after spawn failure (no manual reset): allowed. | ZH: 启动失败后重试（无需手动重置）：允许。
        res_retry = L.launch_update_handoff(plan, pid=os.getpid(), cache_dir=cache, spawn=fake_spawn,
                                            notify=lambda t, m: None, timeout=10, state_dir=state_dir)
        assert res_retry["started"] is True and len(calls) == n_before + 1, (res_retry, calls)
        L.reset_handoff_state(cache, state_dir)
        ev["retry_after_spawn_failure"] = {"started": True, "spawn_count_delta": 1}
        write_evidence("启动器_无安装替身_证据.json", ev)
    return {"argv_tail": ev["launch"]["argv"][-6:], "duplicate_spawn_count": 1, "handoff_in_progress": code_busy,
            "spawn_failure_code": "launcher_spawn_failed", "retry_after_failure": True}


# ---------------------------------------------------------------------------
# 7. Launcher with the real PowerShell script and a no-install stand-in | ZH: 真实脚本 + 无安装替身
# ---------------------------------------------------------------------------
def test_launcher_real_script():
    "ZH: 用真实 PowerShell 脚本和无安装行为的 whoami.exe 替身：等待原 PID（非进程名、非固定延时、不杀进程）真正退出后才启动且仅启动一次；超时/无效可执行文件失败不启动安装器并写日志/状态/恢复路径。 EN: Use the real PowerShell script with a no-install whoami.exe stand-in: wait for the original PID (not process name, no fixed delay, no kill) to truly exit before launching exactly once; timeout/invalid-exe failures never launch the installer and write log/state/recovery path."
    standin = standin_exe_bytes()
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        work = tmp / "work"; work.mkdir()
        info = make_signed_source(work / "src", version="2.0.0", body=standin)
        svc, _ = make_service(work, info["source"])
        dec = checked(svc); cache = work / "software_downloads"
        out = svc.download_asset(dec["target"]["_asset"], cache)
        plan = H.build_install_plan(svc, out, cache_dir=cache)
        state_dir = tmp / "handoff"
        notes = []
        notify = lambda t, m: notes.append((t, m))
        ev = {"cases": {}, "notes": notes}
        children = []
        try:
            # ---- Case A: wait for the original PID, with a same-name decoy process still running. | ZH: ---- 用例 A：等待原 PID，同时存在同名诱饵进程。
            child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(1.8)"])
            decoy = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(6)"])
            children += [child, decoy]
            t0 = time.monotonic()
            res = L.launch_update_handoff(plan, pid=child.pid, cache_dir=cache, timeout=12, notify=notify, state_dir=state_dir)
            t_launch_returned = time.monotonic() - t0
            assert res["started"] is True and res["status"] == "waiting", res
            assert t_launch_returned < 1.6, ("launcher confirmation should return once waiting, not after the exit", t_launch_returned)
            st_wait = L.read_handoff_state(cache, state_dir)
            assert st_wait["status"] == "waiting" and st_wait["installer_pid"] is None and st_wait["original_pid"] == child.pid, st_wait
            assert child.poll() is None, "test child exited too early"
            assert decoy.poll() is None, "decoy exited too early"
            child.wait(6)
            t_child_exit = time.monotonic()
            deadline = time.time() + 10
            st_start = {}
            while time.time() < deadline:
                st_start = L.read_handoff_state(cache, state_dir) or {}
                if st_start.get("status") in ("installer_started", "failed"):
                    break
                time.sleep(0.05)
            t_start_observed = time.monotonic()
            assert st_start.get("status") == "installer_started", st_start
            assert type(st_start.get("installer_pid")) is int and st_start["installer_pid"] > 0, st_start
            assert t_start_observed >= t_child_exit, "installer start observed before original child exit"
            decoy_alive_at_start = decoy.poll() is None
            assert decoy_alive_at_start, "decoy same-name process should still be alive when the installer starts"
            log_path = Path(res["log_path"])
            deadline = time.time() + 3; log_text = ""
            while time.time() < deadline:
                log_text = log_path.read_text(encoding="utf-8")
                if "installer started interactively" in log_text:
                    break
                time.sleep(0.05)
            lines = [ln for ln in log_text.splitlines() if ln.strip()]
            inst_lines = [ln for ln in lines if "installer started interactively" in ln]
            assert len(inst_lines) == 1 and "arguments=<empty>" in inst_lines[0], lines
            assert not any("failed[" in ln for ln in lines), lines
            idx_wait = next(i for i, ln in enumerate(lines) if "waiting for original pid" in ln)
            idx_exit = next(i for i, ln in enumerate(lines) if "exited; re-verifying installer" in ln)
            idx_start = next(i for i, ln in enumerate(lines) if "installer started interactively" in ln)
            assert idx_wait < idx_exit < idx_start, lines
            # Duplicate click after installer started: no second launch / log entry. | ZH: 安装器启动后重复点击：不二次启动/不重复写日志。
            dup = L.launch_update_handoff(plan, pid=child.pid, cache_dir=cache, timeout=12, notify=notify, state_dir=state_dir)
            assert dup["duplicate"] is True and dup["started"] is False, dup
            time.sleep(0.3)
            log_after = log_path.read_text(encoding="utf-8")
            assert log_after.count("installer started interactively") == 1, log_after
            ev["cases"]["wait_for_pid"] = {
                "original_pid": child.pid, "device_pid": None, "launch_return_seconds": round(t_launch_returned, 3),
                "state_at_return": st_wait["status"], "installer_pid_while_original_running": st_wait["installer_pid"],
                "child_exit_seconds_after_start": round(t_child_exit - t0, 3),
                "installer_started_observed_seconds": round(t_start_observed - t0, 3),
                "installer_started_after_child_exit": t_start_observed >= t_child_exit,
                "same_name_decoy_alive_at_installer_start": decoy_alive_at_start,
                "installer_pid": st_start["installer_pid"], "installer_start_log_count": len(inst_lines),
                "duplicate": {k: dup.get(k) for k in ("duplicate", "started", "status")},
                "log_lines": lines,
            }
            decoy.terminate(); decoy.wait(3)
            L.reset_handoff_state(cache, state_dir)
            # ---- Case B: timeout while the original PID is still alive => no installer, failed state/log. | ZH: ---- 用例 B：原 PID 仍存活时超时 → 不启动安装器，记录 failed 状态/日志。
            child2 = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
            children.append(child2)
            big_note = len(notes)
            t_b = time.monotonic()
            res_t = L.launch_update_handoff(plan, pid=child2.pid, cache_dir=cache, timeout=1.2, notify=notify, state_dir=state_dir)
            assert res_t["status"] == "waiting", res_t
            deadline = time.time() + 10; st_to = {}
            while time.time() < deadline:
                st_to = L.read_handoff_state(cache, state_dir) or {}
                if st_to.get("status") == "failed":
                    break
                time.sleep(0.05)
            t_to = time.monotonic() - t_b
            assert st_to.get("status") == "failed" and st_to.get("code") == "wait_timeout", st_to
            assert st_to.get("installer_pid") is None, st_to
            assert child2.poll() is None, "launcher must not kill the original process"
            log_to = Path(res_t["log_path"]).read_text(encoding="utf-8")
            assert "failed[wait_timeout]" in log_to, log_to
            # ZH: 同一日志追加自 Case A，超时用例不能新增 installer_started 记录。 EN: The log appends to Case A; the timeout case must not add another installer_started record.
            assert log_to.count("installer started interactively") == 1, "timeout case must not launch another installer: " + log_to
            assert len(notes) == big_note, "script-prompt disabled in test mode; no Python notice expected for async timeout"
            ev["cases"]["timeout_no_installer"] = {
                "status": st_to["status"], "code": st_to["code"], "installer_pid": st_to.get("installer_pid"),
                "original_process_still_alive": child2.poll() is None, "failure_seconds": round(t_to, 2),
                "log_has_wait_timeout": "failed[wait_timeout]" in log_to, "installer_started": False,
                "recovery_path": st_to.get("recovery_path"), "log_path": st_to.get("log_path"),
            }
            child2.terminate(); child2.wait(3)
            L.reset_handoff_state(cache, state_dir)
            # ---- Case C: invalid executable => Start fails after original exit; failed state/log, no installer. | ZH: ---- 用例 C：无效可执行文件 → 原进程退出后 Start 失败；failed 状态/日志，不启动安装器。
            bad = b"NOT_A_PE_FILE " * 500
            work_bad = tmp / "bad"; work_bad.mkdir()
            info_bad = make_signed_source(work_bad / "src", version="2.0.2", body=bad)
            svc_bad, _ = make_service(work_bad, info_bad["source"])
            dec_bad = checked(svc_bad); out_bad = svc_bad.download_asset(dec_bad["target"]["_asset"], cache)
            plan_bad = H.build_install_plan(svc_bad, out_bad, cache_dir=cache)
            child3 = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(0.7)"])
            children.append(child3)
            res_bad = L.launch_update_handoff(plan_bad, pid=child3.pid, cache_dir=cache, timeout=10, notify=notify, state_dir=state_dir)
            assert res_bad["status"] == "waiting", res_bad
            deadline = time.time() + 12; st_bad = {}
            while time.time() < deadline:
                st_bad = L.read_handoff_state(cache, state_dir) or {}
                if st_bad.get("status") in ("failed", "installer_started"):
                    break
                time.sleep(0.08)
            assert st_bad.get("status") == "failed", st_bad
            assert st_bad.get("code") == "launcher_failed" and st_bad.get("installer_pid") is None, st_bad
            log_bad = Path(res_bad["log_path"]).read_text(encoding="utf-8")
            assert "failed[launcher_failed]" in log_bad, log_bad
            # ZH: 前面 Case A 已有一条成功启动记录；无效 exe 用例不得新增。 EN: Case A already logged one successful start; the invalid-exe case must not add another.
            assert log_bad.count("installer started interactively") == 1, "invalid exe must not count as installer started: " + log_bad
            assert st_bad.get("recovery_path") == plan_bad["installer_path"] and st_bad.get("log_path"), st_bad
            ev["cases"]["invalid_exe_start_failure"] = {
                "status": st_bad["status"], "code": st_bad["code"], "message": st_bad.get("message"),
                "installer_started_by_this_case": log_bad.count("installer started interactively") > 1,
                "installer_start_count_total_log": log_bad.count("installer started interactively"),
                "recovery_path": st_bad.get("recovery_path"), "log_path": st_bad.get("log_path"),
            }
            try:
                child3.terminate(); child3.wait(2)
            except Exception:
                pass
            time.sleep(0.5)
            ps = subprocess.run(["powershell", "-NoProfile", "-Command",
                                 "Get-CimInstance Win32_Process | Where-Object { $_.Name -eq 'powershell.exe' -and $_.CommandLine -like '*%s*' -and $_.CommandLine -notlike '*Get-CimInstance*' } | Select-Object -ExpandProperty ProcessId" % str(state_dir).replace("'", "''")],
                                capture_output=True, text=True, timeout=20)
            leftover = [x for x in (ps.stdout or "").split() if x.strip()]
            ev["leftover_launcher_pids"] = leftover
            assert leftover == [], ("launcher script still running", leftover)
        finally:
            for ch in children:
                try:
                    if ch.poll() is None:
                        ch.terminate(); ch.wait(3)
                except Exception:
                    pass
            try:
                L.reset_handoff_state(cache, state_dir)
            except Exception:
                pass
        write_evidence("启动器_真实脚本_证据.json", ev)
    return {"wait": {k: ev["cases"]["wait_for_pid"][k] for k in ("launch_return_seconds", "child_exit_seconds_after_start",
                                                                  "installer_started_observed_seconds", "installer_started_after_child_exit",
                                                                  "same_name_decoy_alive_at_installer_start", "installer_start_log_count")},
            "timeout": ev["cases"]["timeout_no_installer"], "invalid_exe": ev["cases"]["invalid_exe_start_failure"]}


def expect_handoff_code(fn, code=None):
    "ZH: 断言抛 HandoffError 并返回 code。 EN: Assert HandoffError (optionally with a specific code) and return the code."
    try:
        fn()
    except H.HandoffError as exc:
        if code is not None:
            assert exc.code == code, ("expected %r, got %r: %s" % (code, exc.code, exc))
        return exc.code
    raise AssertionError("expected HandoffError%s" % ((" code=" + code) if code else ""))


# ---------------------------------------------------------------------------
# 8. Startup gates, per-startup bypass, 24h retention, coalescing, skip, no auto-download
#    (isolated in-process service-level; full GUI subprocess cold starts are covered by
#     tests/test_feedback01_update_startup.py + test_feedback01_update_ui.py from the lead)
#    ZH: 启动门禁、每次启动绕过 24h、24h 保留、同进程并发合并、跳过、启动不自动下载（进程内服务级；完整 GUI 子进程冷启动由 lead 的启动/UI 测试覆盖）
# ---------------------------------------------------------------------------
def test_startup_gates_skip_and_concurrency():
    "ZH: startup=True 保留未授权/无源/无信任门禁；每次 startup 绕过跨启动 24h，普通自动触发仍 24h，manual 仍强制；同进程并发合并；跳过版本下次启动仍 skipped 且不自动下载；发现新版只检查目录。 EN: startup=True keeps no-consent/no-source/no-trust gates; each startup bypasses the cross-start 24h cooldown while ordinary automatic triggers still keep 24h and manual still forces; in-process labels coalesce; a skipped version stays skipped on the next start and nothing is auto-downloaded; discovering an update only checks the catalog."
    ev = {}
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        # Gates: remote source with no consent -> zero fetcher calls. | ZH: 门禁：远程来源未授权 → 零抓取调用。
        calls = []
        def forbidden_fetch(url):
            calls.append(url); return b""
        svc, _ = make_service(tmp / "gate1", "https://updates.invalid/stable.json", allow_network=False, fetcher=forbidden_fetch)
        assert svc.check_async(manual=False, startup=True) is False and svc.error == "no_network" and calls == [], (svc.error, calls)
        ev["startup_no_consent"] = {"started": False, "error": svc.error, "fetcher_calls": len(calls)}
        svc, _ = make_service(tmp / "gate2", "https://updates.invalid/stable.json", allow_network=True, fetcher=forbidden_fetch)
        svc.configure(source="", channel="stable", allow_network=True)
        assert svc.check_async(manual=False, startup=True) is False and svc.error == "no_source" and calls == [], (svc.error, calls)
        ev["startup_no_source"] = {"started": False, "error": svc.error, "fetcher_calls": len(calls)}
        notrust = S.SoftwareUpdateService(None, tmp / "gate3cache", host_version="1.2.1", trust={"environment": "test", "keys": {}},
                                          fetcher=forbidden_fetch, platform_info=PINFO_INSTALLER, protocol="1.0")
        notrust.configure(source="https://updates.invalid/stable.json", allow_network=True)
        assert notrust.check_async(manual=False, startup=True) is False and notrust.error == "no_trust" and calls == [], (notrust.error, calls)
        ev["startup_no_trust"] = {"started": False, "error": notrust.error, "fetcher_calls": len(calls)}

        # Cold-instance semantics via shared QSettings/cache: startup every time, auto still 24h, manual forces. | ZH: 通过共享 QSettings/缓存的冷启动语义：启动每次都查、auto 仍保留 24h、manual 强制。
        info = make_signed_source(tmp / "cold" / "src", version="2.0.0", body=b"x" * 1000)
        env_bytes = json.dumps(info["env"]).encode("utf-8")
        settings = tmp / "cold" / "settings.ini"
        qs = make_qsettings(settings)
        qs.setValue("software_updates/allow_network", "1")
        qs.setValue("software_updates/source_mode", "custom")
        qs.setValue("software_updates/source", "https://updates.invalid/cold/stable.json")
        qs.setValue("software_updates/channel", "stable")
        qs.setValue("software_updates/skipped", "{}")
        qs.sync()
        cache = tmp / "cold" / "cache"
        fetch_state = {"calls": 0, "fail": False}
        def cold_fetch(url):
            fetch_state["calls"] += 1
            if fetch_state["fail"]:
                raise OSError("simulated offline")
            return env_bytes
        def new_cold_service():
            return S.SoftwareUpdateService(QSettings(str(settings), QSettings.IniFormat), str(cache), host_version="1.2.1",
                                           trust=TRUST, fetcher=cold_fetch, platform_info=PINFO_INSTALLER, protocol="1.0",
                                           official_sources={"stable": {"url": "", "launched": False}})
        cold = {}
        svc = new_cold_service()
        assert svc.check_async(manual=False, startup=True) is True and svc.wait_check(6.0), svc.error
        d = svc.decision(); assert d["state"] == "update_available" and d["target"]["version"] == "2.0.0", d
        assert fetch_state["calls"] == 1 and svc.last_trigger == "startup" and svc.last_attempt > 0
        cold["authorised_startup_1"] = {"calls": fetch_state["calls"], "state": d["state"], "trigger": svc.last_trigger}
        # Immediately new instance + startup => bypasses 24h. | ZH: 立即新实例 + startup → 绕过 24h。
        svc = new_cold_service()
        assert svc.check_async(manual=False, startup=True) is True and svc.wait_check(6.0), svc.error
        assert fetch_state["calls"] == 2 and svc.decision()["state"] == "update_available", (fetch_state, svc.decision())
        cold["authorised_startup_2_immediate"] = {"calls": fetch_state["calls"], "state": svc.decision()["state"]}
        # Immediately new instance + ordinary auto => 24h cooldown still suppresses. | ZH: 立即新实例 + 普通 auto → 24h 冷却仍抑制。
        svc = new_cold_service()
        assert svc.check_async(manual=False, startup=False) is False and fetch_state["calls"] == 2, (svc.error, fetch_state)
        cold["auto_within_24h"] = {"started": False, "calls": fetch_state["calls"]}
        # Manual bypasses cooldown. | ZH: 手动检查绕过冷却。
        svc = new_cold_service()
        assert svc.check_async(manual=True) is True and svc.wait_check(6.0) and fetch_state["calls"] == 3, (svc.error, fetch_state)
        assert svc.last_trigger == "manual"
        cold["manual_bypass"] = {"calls": fetch_state["calls"], "trigger": svc.last_trigger}
        # Revoke consent => startup gated, 0 new requests, network_disabled. | ZH: 撤销授权 → 启动被门禁，零新请求，network_disabled。
        qs = make_qsettings(settings); qs.setValue("software_updates/allow_network", "0"); qs.sync()
        svc = new_cold_service()
        assert svc.check_async(manual=False, startup=True) is False and fetch_state["calls"] == 3, (svc.error, fetch_state)
        assert svc.error == "no_network" and svc.decision()["state"] == "network_disabled", (svc.error, svc.decision())
        cold["revoked_startup"] = {"started": False, "error": svc.error, "calls": fetch_state["calls"],
                                   "state": svc.decision()["state"]}
        # Re-enable; previous failure must not suppress the next cold start. | ZH: 重新启用；上次失败不得抑制下次冷启动。
        qs = make_qsettings(settings); qs.setValue("software_updates/allow_network", "1"); qs.sync()
        fetch_state["fail"] = True
        svc = new_cold_service()
        assert svc.check_async(manual=False, startup=True) is True and svc.wait_check(6.0), svc.error
        assert fetch_state["calls"] == 4 and svc.decision()["state"] == "error", (fetch_state, svc.decision())
        cold["failed_startup"] = {"calls": fetch_state["calls"], "state": svc.decision()["state"], "error": svc.error}
        fetch_state["fail"] = False
        svc = new_cold_service()
        assert svc.check_async(manual=False, startup=True) is True and svc.wait_check(6.0), svc.error
        assert fetch_state["calls"] == 5 and svc.decision()["state"] == "update_available", (fetch_state, svc.decision())
        cold["startup_after_failure"] = {"calls": fetch_state["calls"], "state": svc.decision()["state"]}
        ev["cold_instance_semantics"] = cold
        assert [cold[k]["calls"] for k in ("authorised_startup_1", "authorised_startup_2_immediate", "manual_bypass",
                                           "revoked_startup", "failed_startup", "startup_after_failure")] == [1, 2, 3, 3, 4, 5]
        ev["cold_instance_semantics"]["calls_after_failure_recovery"] = fetch_state["calls"]

        # Coalescing for startup triggers (same process). | ZH: 启动触发的同进程并发合并。
        entered = threading.Event(); release = threading.Event(); fetch_calls = []
        info_c = make_signed_source(tmp / "coal" / "src", version="2.0.0", body=b"x" * 1000)
        env_c = json.dumps(info_c["env"]).encode("utf-8")
        def blocking_fetch(url):
            fetch_calls.append(url); entered.set(); release.wait(5); return env_c
        svc_c, _ = make_service(tmp / "coal", "https://updates.invalid/coal/stable.json", allow_network=True, fetcher=blocking_fetch)
        assert svc_c.check_async(manual=False, startup=True) is True, svc_c.error
        assert entered.wait(2), "fetcher not entered"
        assert svc_c.check_async(manual=False, startup=True) is False
        assert svc_c.check_async(manual=True) is False
        assert svc_c.coalesced == 2 and len(fetch_calls) == 1 and svc_c.last_trigger == "startup", (svc_c.coalesced, fetch_calls, svc_c.last_trigger)
        assert svc_c.decision()["state"] == "checking"
        release.set()
        assert svc_c.wait_check(5) is True
        d_c = svc_c.decision(); assert d_c["state"] == "update_available" and d_c["target"]["version"] == "2.0.0", d_c
        ev["startup_coalescing"] = {"coalesced": svc_c.coalesced, "fetcher_calls": len(fetch_calls), "state": d_c["state"],
                                    "trigger": svc_c.last_trigger}

        # Skip + no automatic download on startup. | ZH: 跳过版本 + 启动时不自动下载。
        skip_root = tmp / "skip"; skip_root.mkdir()
        info_s = make_signed_source(skip_root / "src", version="2.0.0", body=b"y" * 5000, sequence=1)
        svc_s, qs_s = make_service(skip_root, info_s["source"])
        d_s = checked(svc_s)
        assert d_s["state"] == "update_available" and svc_s.skip_current() is True
        svc_s2, _ = make_service(skip_root, info_s["source"], settings=make_qsettings(skip_root / "settings.ini"))
        download_dir = skip_root / "software_downloads"
        download_calls = []
        real_dl = S.download_verified_asset
        def forbidden_download(*a, **kw):
            download_calls.append((a, kw)); raise AssertionError("check_async must never auto-download")
        S.download_verified_asset = forbidden_download
        try:
            assert svc_s2.check_async(manual=False, startup=True) is True and svc_s2.wait_check(6.0), svc_s2.error
            d_s2 = svc_s2.decision()
            assert d_s2["state"] == "skipped" and d_s2.get("target") is None, d_s2
            assert d_s2["reason"] == "2.0.0", d_s2
            assert download_calls == [] and not (download_dir.exists() and any(download_dir.iterdir())), download_calls
            assert svc_s2.restore_skipped() is True
            assert svc_s2.check_async(manual=False, startup=True) is True and svc_s2.wait_check(6.0), svc_s2.error
            d_s3 = svc_s2.decision()
            assert d_s3["state"] == "update_available" and d_s3["target"]["version"] == "2.0.0", d_s3
            assert download_calls == [] and not (download_dir.exists() and any(download_dir.iterdir())), download_calls
        finally:
            S.download_verified_asset = real_dl
        ev["skip_and_no_auto_download"] = {
            "skipped_state": d_s2["state"], "skipped_reason": d_s2["reason"], "skipped_target": d_s2.get("target"),
            "download_calls_while_skipped": len(download_calls), "restored_state": d_s3["state"],
            "restored_target": d_s3["target"]["version"], "auto_download_after_discovery": 0,
            "download_dir_created": download_dir.exists(),
        }
        write_evidence("启动检查门禁_证据.json", ev)
    return {"no_consent": ev["startup_no_consent"], "coalesced": 2, "cold_semantics": ev["cold_instance_semantics"],
            "skip": ev["skip_and_no_auto_download"], "no_auto_download_calls": 0,
            "note": "full GUI subprocess cold-start/consent/no-dialog coverage lives in tests/test_feedback01_update_startup.py"}


# ---------------------------------------------------------------------------
# 9. CLI / self-check / handoff processes never trigger update checks
#    ZH: 9. CLI / 自检 / 交接进程绝不触发更新检查
# ---------------------------------------------------------------------------
def test_cli_selfcheck_handoff_do_not_check():
    "ZH: 用 sitecustomize 包装 SoftwareUpdateService.check_async 记录调用；--version、--self-check 与交接层子进程均不触发检查（先用阳性对照确认挂钩生效）。 EN: Wrap SoftwareUpdateService.check_async via sitecustomize to log calls; --version, --self-check and a handoff-layer child never trigger checks (a positive control first proves the hook works)."
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        hook_dir = tmp / "hook"; hook_dir.mkdir()
        hook_log = tmp / "hook_calls.log"
        (hook_dir / "sitecustomize.py").write_text("\n".join([
            "import os",
            "def _install():",
            "    try:",
            "        from arrayreader import software_update as _sw",
            "    except Exception:",
            "        return",
            "    _orig = _sw.SoftwareUpdateService.check_async",
            "    def _wrapped(self, *a, **kw):",
            "        p = os.environ.get('AR_UPDATE_CHECK_HOOK_LOG')",
            "        if p:",
            "            with open(p, 'a', encoding='utf-8') as f:",
            "                f.write('check_async\\n')",
            "        return _orig(self, *a, **kw)",
            "    _sw.SoftwareUpdateService.check_async = _wrapped",
            "_install()",
        ]), encoding="utf-8")
        env = os.environ.copy()
        env["PYTHONPATH"] = str(hook_dir) + os.pathsep + str(SRC) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        env["AR_UPDATE_CHECK_HOOK_LOG"] = str(hook_log)
        env["QT_QPA_PLATFORM"] = "offscreen"
        env["LOCALAPPDATA"] = str(tmp / "localappdata")
        (tmp / "localappdata").mkdir()
        ev = {"commands": [], "hook_log": str(hook_log)}

        def run(args, label, timeout=180):
            cp = subprocess.run(args, cwd=str(SRC), env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
            rec = {"label": label, "argv": args, "returncode": cp.returncode,
                   "stdout_tail": (cp.stdout or "")[-400:], "stderr_tail": (cp.stderr or "")[-400:]}
            ev["commands"].append(rec)
            return cp, rec

        # Positive control: the hook really records a check_async call (no source => returns False without network). | ZH: 正向对照：钩子确实记录 check_async 调用（无源 → 返回 False 且不访问网络）。
        cp, _rec = run([sys.executable, "-B", "-c",
                        "import sys; sys.path.insert(0, %r); from arrayreader.software_update import SoftwareUpdateService; "
                        "SoftwareUpdateService(None).check_async(startup=True)" % str(SRC)], "positive_control_hook")
        assert hook_log.is_file() and hook_log.read_text(encoding="utf-8").count("check_async") == 1, "hook did not record positive control"
        hook_log.unlink()
        # --version | ZH: --version 版本命令
        cp, _rec = run([sys.executable, "-B", str(SRC / "main.py"), "--version"], "cli_version")
        assert cp.returncode == 0 and "ArrayReader" in (cp.stdout or ""), (cp.returncode, cp.stdout, cp.stderr)
        assert not hook_log.exists() or hook_log.read_text(encoding="utf-8") == "", "CLI --version triggered check_async"
        # --self-check | ZH: --self-check 自检命令
        report = tmp / "selfcheck.json"
        cp, _rec = run([sys.executable, "-B", str(SRC / "main.py"), "--self-check", "--report", str(report)], "cli_self_check")
        assert report.is_file(), (cp.returncode, cp.stdout[-1000:], cp.stderr[-1000:])
        sc = json.loads(report.read_text(encoding="utf-8"))
        # ZH: 本用例只验证自检不触发更新检查；自检自身受其他模块并发改动影响时记录其失败项，不把它误判为更新层回归。
        # EN: This case only proves self-check never triggers an update check; if self-check itself fails because of concurrent work on other modules, record those failures instead of blaming the update layer.
        selfcheck_failures = [t["name"] for t in sc.get("tests", []) if not t.get("ok")]
        assert not hook_log.exists() or hook_log.read_text(encoding="utf-8") == "", "self-check triggered check_async"
        # Handoff-layer child: request/read/ack + launcher paths, no update check. | ZH: 交接层子进程：请求/读取/确认 + 启动器路径，不触发更新检查。
        handoff_child = tmp / "handoff_child.py"
        handoff_child.write_text("\n".join([
            "import json, sys, tempfile",
            "from pathlib import Path",
            "sys.path.insert(0, %r)" % str(SRC),
            "from arrayreader import update_handoff as H, update_launcher as L",
            "with tempfile.TemporaryDirectory() as td:",
            "    t = Path(td); appdir = t / 'app'; target = t / 'install' / 'ArrayReader'; target.mkdir(parents=True)",
            "    shared = {'app_dir': str(appdir), 'target_app_dir': str(target)}",
            "    req = H.write_close_request(pid=4242, nonce='handoff01', **shared)",
            "    got = H.read_close_request(pid=4242, **shared)",
            "    H.ack_close_request(got, 'exiting', '', pid=4242, **shared)",
            "    ack = H.read_close_ack(nonce='handoff01', target_app_dir=str(target), app_dir=str(appdir))",
            "    paths = L.handoff_paths(cache_dir=t / 'software_downloads', state_dir=t / 'handoff')",
            "    print('RESULT ' + json.dumps({'req': bool(got and got.get('nonce') == 'handoff01'), 'ack': (ack or {}).get('status'), 'state_path': str(paths['state'])}))",
        ]), encoding="utf-8")
        cp, _rec = run([sys.executable, "-B", str(handoff_child)], "handoff_layer_child", timeout=60)
        lines = [ln for ln in (cp.stdout or "").splitlines() if ln.startswith("RESULT ")]
        assert cp.returncode == 0 and lines, (cp.returncode, cp.stdout, cp.stderr)
        hr = json.loads(lines[-1][7:])
        assert hr["req"] is True and hr["ack"] == "exiting", hr
        assert not hook_log.exists() or hook_log.read_text(encoding="utf-8") == "", "handoff child triggered check_async"
        ev["hook_log_after"] = hook_log.read_text(encoding="utf-8") if hook_log.exists() else ""
        ev["selfcheck_ok"] = sc.get("ok")
        ev["selfcheck_returncode"] = cp.returncode
        ev["selfcheck_failures_unrelated"] = selfcheck_failures
        ev["handoff_child"] = hr
        ev["positive_control_recorded"] = True
        write_evidence("CLI自检不触发_证据.json", ev)
    return {"version_returncode": 0, "selfcheck_ok": sc.get("ok"), "selfcheck_failures_unrelated": selfcheck_failures,
            "handoff_req_ack": True, "hook_calls_after_positive_control": 0,
            "note": "installer handoff processes are PowerShell/EXE and never import software_update; verified by hook + handoff child"}


# ---------------------------------------------------------------------------
# 10. Close-request / close-ack protocol | ZH: 正常退出请求/确认协议
# ---------------------------------------------------------------------------
def test_close_protocol():
    "ZH: 按安装器约定验证 close request/ack：UTF-8 无 BOM 单行 JSON、target_app_dir 保留大小写/反斜杠/去尾斜杠且比较大小写不敏感、pid/pids/pid=0、nonce、过期/未来、同 nonce 只响应一次、ack 原子写与回显、declined 原因、等待辅助；并核对默认数据目录与 QStandardPaths.AppConfigLocation 一致。 EN: Verify the installer-agreed close request/ack: single-line UTF-8 no-BOM JSON, target_app_dir keeps case/backslashes/strips trailing separator while comparing case-insensitively, pid/pids/pid=0, nonce, expiry/future, one response per nonce, atomic ack echoing target, decline reasons and wait helper; also confirm the default data directory matches QStandardPaths.AppConfigLocation."
    from PySide6.QtCore import QCoreApplication, QStandardPaths
    from datetime import datetime as _dt
    app = QCoreApplication.instance() or QCoreApplication([])
    app.setOrganizationName("ArrayLab"); app.setApplicationName("ArrayReader")
    qcfg = Path(QStandardPaths.writableLocation(QStandardPaths.AppConfigLocation))
    assert H.dirs_equal(H.app_data_dir(), qcfg), (H.app_data_dir(), qcfg)
    assert H.app_data_dir().parts[-2:] == ("ArrayLab", "ArrayReader")
    assert H.dirs_equal(H.default_target_app_dir(), SRC), (H.default_target_app_dir(), SRC)
    ev = {"app_data_dir": str(H.app_data_dir()), "qsettings_app_config": str(qcfg),
          "default_target_app_dir": H.default_target_app_dir(), "cases": {}}
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        app_dir = tmp / "appdata"; app_dir.mkdir()
        target = tmp / "Install Dir" / "ArrayReader"; target.mkdir(parents=True)
        tstr = str(target)
        tcanon = os.path.normpath(os.path.abspath(tstr))
        req = H.write_close_request(app_dir=str(app_dir), target_app_dir=tstr + "\\", pid=1234, pids=[1234, 5678],
                                    nonce="deadbeef01", requested_utc="2026-06-01T00:00:00Z")
        req_raw = Path(H.close_request_path(app_dir)).read_bytes()
        assert req_raw[:3] != b"\xef\xbb\xbf" and b"\n" not in req_raw.strip() and b"\r" not in req_raw.strip(), req_raw
        req_read = json.loads(req_raw.decode("utf-8"))
        assert req_read == req and req["schema"] == 1 and req["kind"] == "arrayreader.update.close", req
        assert req["target_app_dir"] == tcanon and req["target_app_dir"].endswith("ArrayReader"), req
        assert req["pid"] == 1234 and req["pids"] == [1234, 5678] and req["nonce"] == "deadbeef01"
        assert req["requested_utc"] == "2026-06-01T00:00:00Z"
        ev["cases"]["request"] = {"raw_single_line_utf8_no_bom": True, "target_app_dir": req["target_app_dir"],
                                 "pid": req["pid"], "pids": req["pids"], "nonce": req["nonce"], "requested_utc": req["requested_utc"]}
        now_ok = _dt(2026, 6, 1, 0, 1, 0, tzinfo=timezone.utc)
        r = H.read_close_request(app_dir=str(app_dir), target_app_dir=tstr, pid=1234, now=now_ok)
        assert r and r["nonce"] == "deadbeef01" and r["pid"] == 1234 and r["pids"] == [1234, 5678], r
        r_slash = H.read_close_request(app_dir=str(app_dir), target_app_dir=tstr.replace("\\", "/") + "/", pid=1234, now=now_ok)
        assert r_slash and r_slash["nonce"] == "deadbeef01", "normalized slashes/trailing separator should match"
        r_upper = H.read_close_request(app_dir=str(app_dir), target_app_dir=tstr.upper(), pid=1234, now=now_ok) if os.name == "nt" else r
        assert r_upper and r_upper["nonce"] == "deadbeef01", "case-insensitive target match"
        assert H.read_close_request(app_dir=str(app_dir), target_app_dir=str(tmp / "Other"), pid=1234, now=now_ok) is None
        assert H.read_close_request(app_dir=str(app_dir), target_app_dir=tstr, pid=9999, now=now_ok) is None
        r_pids = H.read_close_request(app_dir=str(app_dir), target_app_dir=tstr, pid=5678, now=now_ok)
        assert r_pids and r_pids["nonce"] == "deadbeef01", "pids member should match"
        assert H.read_close_request(app_dir=str(app_dir), target_app_dir=tstr, pid=1234, now=_dt(2026, 6, 1, 0, 6, 0, tzinfo=timezone.utc)) is None
        assert H.read_close_request(app_dir=str(app_dir), target_app_dir=tstr, pid=1234, now=_dt(2026, 5, 31, 23, 56, 0, tzinfo=timezone.utc)) is None
        ev["cases"]["request_matching"] = {"own_pid": True, "pids_member": True, "normalized_slash_trailing": True,
                                           "case_insensitive": True, "wrong_target": True, "wrong_pid": True,
                                           "stale": True, "future": True}
        # Malformed variants are ignored. | ZH: 畸形变体被忽略。
        bad_docs = [dict(req, schema=2), dict(req, kind="arrayreader.update.close.bad"), dict(req, target_app_dir=""),
                    dict(req, target_app_dir=str(tmp / "Other")), dict(req, pid=True), dict(req, pid=-1),
                    dict(req, pids=["x"]), dict(req, pids=[1234, "x"]), dict(req, nonce=""), dict(req, requested_utc="not-a-time"),
                    {k: v for k, v in req.items() if k != "pid"}]
        mal = {}
        for i, doc in enumerate(bad_docs):
            H.close_request_path(app_dir).write_text(json.dumps(doc), encoding="utf-8")
            mal["variant_%d" % i] = H.read_close_request(app_dir=str(app_dir), target_app_dir=tstr, pid=1234, now=now_ok) is None
            assert mal["variant_%d" % i], ("malformed request accepted", doc)
        # Broadcast pid=0 matches any pid. | ZH: 广播 pid=0 匹配任意 pid。
        H.write_close_request(app_dir=str(app_dir), target_app_dir=tstr, pid=0, pids=[], nonce="bcast0001",
                              requested_utc="2026-06-01T00:00:00Z")
        rb = H.read_close_request(app_dir=str(app_dir), target_app_dir=tstr, pid=9999, now=now_ok)
        assert rb and rb["nonce"] == "bcast0001" and rb["pid"] == 0 and rb["pids"] == [], rb
        mal["broadcast_pid0"] = True
        ev["cases"]["malformed_ignored"] = mal
        # Ack: exiting, echo target, atomic, single-line no BOM; same request ignored afterwards. | ZH: 确认：exiting、回显目标、原子写、单行无 BOM；同一请求后续被忽略。
        H.write_close_request(app_dir=str(app_dir), target_app_dir=tstr, pid=1234, pids=[1234, 5678], nonce="deadbeef01",
                              requested_utc="2026-06-01T00:00:00Z")
        rq = H.read_close_request(app_dir=str(app_dir), target_app_dir=tstr, pid=1234, now=now_ok)
        ack = H.ack_close_request(rq, "exiting", "", app_dir=str(app_dir), target_app_dir=tstr.upper() if os.name == "nt" else tstr,
                                  pid=1234, acked_utc="2026-06-01T00:01:00Z")
        ack_raw = Path(H.close_ack_path(app_dir)).read_bytes()
        assert ack_raw[:3] != b"\xef\xbb\xbf" and b"\n" not in ack_raw.strip() and b"\r" not in ack_raw.strip(), ack_raw
        ack_read = json.loads(ack_raw.decode("utf-8"))
        assert ack_read == ack and ack["schema"] == 1 and ack["kind"] == "arrayreader.update.close.ack", ack
        assert ack["status"] == "exiting" and ack["reason"] == "" and ack["nonce"] == "deadbeef01" and ack["pid"] == 1234
        assert ack["target_app_dir"] == req["target_app_dir"], (ack["target_app_dir"], req["target_app_dir"])
        assert ack["acked_utc"] == "2026-06-01T00:01:00Z"
        assert H.read_close_request(app_dir=str(app_dir), target_app_dir=tstr, pid=1234, now=now_ok) is None, "acked request must not be handled twice"
        ra = H.read_close_ack(app_dir=str(app_dir), target_app_dir=tstr.replace("\\", "/"), nonce="deadbeef01", now=now_ok)
        assert ra and ra["status"] == "exiting", ra
        assert H.read_close_ack(app_dir=str(app_dir), target_app_dir=str(tmp / "Other"), nonce="deadbeef01", now=now_ok) is None
        assert H.read_close_ack(app_dir=str(app_dir), target_app_dir=tstr, nonce="other", now=now_ok) is None
        assert H.read_close_ack(app_dir=str(app_dir), target_app_dir=tstr, nonce="deadbeef01", now=_dt(2026, 6, 1, 0, 30, 0, tzinfo=timezone.utc)) is None
        assert not list(app_dir.glob("*.tmp-*")), "atomic temp files left behind"
        ev["cases"]["ack_exiting"] = {"single_line_no_bom": True, "status": ack["status"], "reason": ack["reason"],
                                      "pid": ack["pid"], "nonce": ack["nonce"], "echo_target": ack["target_app_dir"] == req["target_app_dir"],
                                      "request_already_acked_ignored": True, "ack_match_normalized": True,
                                      "ack_wrong_nonce_ignored": True, "ack_wrong_target_ignored": True, "ack_stale_ignored": True}
        # Declined with reason; new nonce after old ack still handled. | ZH: 带原因 declined；旧确认后的新 nonce 仍被处理。
        rq2 = H.write_close_request(app_dir=str(app_dir), target_app_dir=tstr, pid=1234, nonce="declined01",
                                    requested_utc="2026-06-01T00:02:00Z")
        got2 = H.read_close_request(app_dir=str(app_dir), target_app_dir=tstr, pid=1234, now=_dt(2026, 6, 1, 0, 2, 5, tzinfo=timezone.utc))
        assert got2 and got2["nonce"] == "declined01", got2
        ack2 = H.ack_close_request(got2, "declined", "recording", app_dir=str(app_dir), pid=4321, acked_utc="2026-06-01T00:02:06Z")
        assert ack2["status"] == "declined" and ack2["reason"] == "recording", ack2
        assert H.read_close_ack(app_dir=str(app_dir), target_app_dir=tstr, nonce="declined01", now=now_ok)["reason"] == "recording"
        H.write_close_request(app_dir=str(app_dir), target_app_dir=tstr, pid=1234, nonce="newnonce01",
                              requested_utc="2026-06-01T00:03:00Z")
        got3 = H.read_close_request(app_dir=str(app_dir), target_app_dir=tstr, pid=1234, now=_dt(2026, 6, 1, 0, 3, 5, tzinfo=timezone.utc))
        assert got3 and got3["nonce"] == "newnonce01", "a stale ack for another nonce must not suppress a new request"
        ev["cases"]["ack_declined"] = {"status": ack2["status"], "reason": ack2["reason"], "new_nonce_after_old_ack": True}
        # Error cases. | ZH: 错误情况。
        ec = {}
        ec["exiting_with_reason"] = expect_handoff_code(lambda: H.ack_close_request(got3, "exiting", "oops", app_dir=str(app_dir), pid=4321), "bad_close_ack")
        ec["declined_without_reason"] = expect_handoff_code(lambda: H.ack_close_request(got3, "declined", "", app_dir=str(app_dir), pid=4321), "bad_close_ack")
        ec["bad_status"] = expect_handoff_code(lambda: H.ack_close_request(got3, "done", "", app_dir=str(app_dir), pid=4321), "bad_close_ack")
        ec["target_mismatch"] = expect_handoff_code(lambda: H.ack_close_request(got3, "exiting", "", app_dir=str(app_dir), target_app_dir=str(tmp / "Other"), pid=4321), "close_target_mismatch")
        ev["cases"]["errors"] = ec
        # Non-ASCII target dir: UTF-8 without BOM, no ASCII escaping. | ZH: 非 ASCII 目标目录：UTF-8 无 BOM、不做 ASCII 转义。
        target_cn = tmp / "安装目录 测试" / "ArrayReader"; target_cn.mkdir(parents=True)
        H.write_close_request(app_dir=str(app_dir), target_app_dir=str(target_cn) + "\\", pid=1234, nonce="cn000001",
                              requested_utc="2026-06-01T00:00:00Z")
        raw_cn = Path(H.close_request_path(app_dir)).read_bytes()
        assert raw_cn[:3] != b"\xef\xbb\xbf" and "安装目录".encode("utf-8") in raw_cn, raw_cn
        got_cn = H.read_close_request(app_dir=str(app_dir), target_app_dir=str(target_cn), pid=1234, now=now_ok)
        assert got_cn and got_cn["nonce"] == "cn000001", got_cn
        ack_cn = H.ack_close_request(got_cn, "exiting", "", app_dir=str(app_dir), pid=4321, acked_utc="2026-06-01T00:01:00Z")
        assert "安装目录".encode("utf-8") in Path(H.close_ack_path(app_dir)).read_bytes() and ack_cn["target_app_dir"] == got_cn["target_app_dir"]
        ev["cases"]["unicode_target_dir"] = {"request_utf8_no_bom": True, "ack_utf8_no_bom": True}
        # wait_for_close_ack helper. | ZH: wait_for_close_ack 辅助函数。
        def late_ack():
            time.sleep(0.4)
            H.write_close_ack(app_dir=str(app_dir), nonce="wait0001", status="exiting", target_app_dir=str(target), pid=4321)
        th = threading.Thread(target=late_ack, daemon=True); th.start()
        waited = H.wait_for_close_ack(app_dir=str(app_dir), nonce="wait0001", target_app_dir=str(target), timeout=3.0, poll=0.05)
        th.join(2)
        assert waited and waited["status"] == "exiting", waited
        t0 = time.monotonic()
        missing = H.wait_for_close_ack(app_dir=str(app_dir), nonce="absent01", target_app_dir=str(target), timeout=0.25, poll=0.05)
        assert missing is None and time.monotonic() - t0 < 1.0
        ev["cases"]["wait_for_close_ack"] = {"matched": True, "timeout_returns_none": True}
        write_evidence("close_protocol_证据.json", ev)
    return {"app_data_dir_matches_app_config": True, "request_match": ev["cases"]["request_matching"],
            "ack_exiting": ev["cases"]["ack_exiting"], "ack_declined": ev["cases"]["ack_declined"],
            "errors": ev["cases"]["errors"], "unicode": ev["cases"]["unicode_target_dir"]}


# ---------------------------------------------------------------------------
# Runner | ZH: 运行入口
# ---------------------------------------------------------------------------
def main():
    OUT.mkdir(parents=True, exist_ok=True)
    tests = [
        ("offline_download_probe", test_offline_download_probe),
        ("real_https_slow_stream", test_real_https_slow_stream),
        ("https_transport_edge_cases", test_https_transport_edge_cases),
        ("cache_switch_and_stale_tasks", test_cache_switch_and_stale_tasks),
        ("install_plan_validation", test_install_plan_validation),
        ("launcher_fake_spawn", test_launcher_fake_spawn),
        ("launcher_real_script", test_launcher_real_script),
        ("startup_gates_skip_and_concurrency", test_startup_gates_skip_and_concurrency),
        ("cli_selfcheck_handoff_do_not_check", test_cli_selfcheck_handoff_do_not_check),
        ("close_protocol", test_close_protocol),
    ]
    for name, fn in tests:
        note(name, fn)
    ok = all(v["passed"] for v in RES.values())
    summary = {
        "ok": ok,
        "passed": sum(1 for v in RES.values() if v["passed"]),
        "total": len(RES),
        "failed": [k for k, v in RES.items() if not v["passed"]],
        "timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "app_version": APP_VERSION,
        "protocol_version": PROTOCOL_VERSION,
        "evidence_dir": str(OUT),
        "results": RES,
        "scope": "isolated update-core: streaming download, per-startup service semantics, install handoff, launcher no-install stand-ins, close protocol; no real installer, no external network",
        "related_lead_tests": ["tests/test_feedback01_update_startup.py", "tests/test_feedback01_update_ui.py"],
    }
    write_evidence("结果.json", summary)
    print(json.dumps({k: summary[k] for k in ("ok", "passed", "total", "failed")}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

