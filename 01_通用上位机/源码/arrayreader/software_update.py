"""ZH: 独立软件更新服务：签名目录、通道/平台兼容、24h 限频、缓存、并发失效和下载校验。
EN: Independent software update service: signed catalog, channel/platform compatibility, 24h throttle, cache, stale-request invalidation and verified download.

ZH: 本模块不替换 updater.py 的模拟固件事务，不启动安装器，也不自动下载；所有网络访问都是只读 GET。
EN: This module never replaces the simulated firmware transaction in updater.py, never launches an installer and never downloads automatically; every network access is a read-only GET.
"""
from __future__ import annotations

import base64
import hashlib
import http.client
import io
import json
import os
import re
import secrets
import shutil
import socket
import ssl
import sys
import threading
import time
import platform as _platform
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlparse

from . import firmware as F
from . import resources
from .firmware_service import InsecureRedirect, LimitRedirectHandler, fetch_url
from .semver import parse_semver
from .version import APP_VERSION, PROTOCOL_VERSION

SOFTWARE_SCHEMA = 1
SOFTWARE_KIND = "software"
SOFTWARE_TRUST_PURPOSE = "software"
CHANNELS = ("stable", "beta")
INSTALL_FORM_MARKER = "install_form.json"
INSTALLER_APP_ID = "{B7A7C55F-0C65-4B4D-9B03-53A6AA88E1D1}"
CHECK_INTERVAL = 24 * 60 * 60
MAX_CATALOG_BYTES = 4_000_000
MAX_DOWNLOAD_BYTES = 512 * 1024 * 1024
DOWNLOAD_CHUNK = 64 * 1024
DOWNLOAD_PHASES = ("connecting", "downloading", "verifying", "verified", "cached")
STATUSES = ("published", "revoked", "internal", "archived", "draft", "withdrawn")
VER_TOKEN = re.compile(r"(\d+\.\d+\.\d+)((?:-[0-9A-Za-z.]+)*)((?:\+[0-9A-Za-z.]+)?)")
PLATFORM_HINTS = ("win", "windows", "win32", "win64", "mac", "macos", "osx", "linux", "x64", "x86",
                  "x86_64", "amd64", "arm64", "aarch64", "setup", "installer", "portable", "offline",
                  "online", "full", "universal", "source", "bin", "exe")


def _version_tokens(text, filename=False):
    # ZH: 从文件名提取版本时先去掉文件扩展名，再忽略平台/架构/安装形态后缀；真正 prerelease 仍与载荷比对。
    # EN: Strip the file extension before extracting versions; platform/arch/install-form suffixes are then ignored, while real prereleases are still compared with the payload.
    text = str(text)
    if filename:
        low = text.lower()
        for ext in (".tar.gz", ".tgz", ".arboard", ".zip", ".exe", ".msi", ".dmg", ".pkg", ".deb", ".rpm", ".bin", ".7z"):
            if low.endswith(ext):
                text = text[:-len(ext)]
                break
        else:
            suffix = Path(text).suffix
            if suffix and 1 < len(suffix) <= 12 and suffix[1:].isalpha():
                text = text[:-len(suffix)]
    out = []
    for m in VER_TOKEN.finditer(text):
        core, pre, build = m.group(1), m.group(2), m.group(3)
        if filename and pre:
            keep = []
            for seg in pre.lstrip("-").split("-"):
                low = re.split(r"[.+]", seg)[0].lower()
                if low in PLATFORM_HINTS:
                    break
                keep.append(seg)
            pre = ("-" + "-".join(keep)) if keep else ""
        out.append(core + pre + build)
    return out


class SoftwareError(ValueError):
    """ZH: 软件更新错误（code 供 UI 与测试判断）。 EN: Software update error whose code is stable for UI and tests."""

    def __init__(self, message: str, code: str = ""):
        super().__init__(message)
        self.code = code or message


def _need(cond, msg, code=""):
    if not cond:
        raise SoftwareError(msg, code)


def _is_https_url(url) -> bool:
    "ZH: 只接受无用户名/令牌的 HTTPS 地址。\n\nEN: Accept only HTTPS URLs without embedded user names or tokens."
    try:
        u = urlparse(str(url or ""))
        return u.scheme.lower() == "https" and bool(u.netloc) and u.username is None and u.password is None
    except Exception:
        return False


def load_official_sources(path=None) -> dict:
    "ZH: 读取按通道配置的官方源；null/空地址保持未开通，不借用其他通道。\n\nEN: Load per-channel official sources; null/empty addresses stay unavailable and never borrow another channel."
    src = Path(path) if path is not None else resources.software_sources_path()
    doc = json.loads(src.read_text(encoding="utf-8-sig"))
    _need(isinstance(doc, dict) and doc.get("schema") == 1, "official source schema must be 1", "bad_official_sources")
    channels = doc.get("channels")
    _need(isinstance(channels, dict), "official source channels must be an object", "bad_official_sources")
    out = {}
    for ch in CHANNELS:
        ent = channels.get(ch)
        if not isinstance(ent, dict):
            continue
        url = ent.get("url")
        planned = ent.get("planned_url")
        if url not in (None, "") and not _is_https_url(url):
            raise SoftwareError("official source for %s must be HTTPS" % ch, "bad_official_sources")
        if planned not in (None, "") and not _is_https_url(planned):
            raise SoftwareError("planned official source for %s must be HTTPS" % ch, "bad_official_sources")
        out[ch] = {"url": str(url or ""), "planned_url": str(planned or ""),
                   "launched": bool(ent.get("launched", False)), "status": str(ent.get("status") or ""),
                   "note": str(ent.get("note") or "")}
    return out


def load_software_trust(path, *, environment="production") -> dict:
    "ZH: 读取软件专用公钥库；必须声明 purpose=software，且环境匹配。复用固件库的公钥/schema 解析。\n\nEN: Load a software-only public-key store; purpose=software and environment must match. Reuse the firmware key/schema parser."
    src = Path(path)
    doc = json.loads(src.read_text(encoding="utf-8-sig"))
    if not isinstance(doc, dict) or doc.get("schema") != F.ENVELOPE_SCHEMA:
        raise F.TrustError("bad_trust", "software trust schema must be 1")
    if doc.get("purpose") != SOFTWARE_TRUST_PURPOSE:
        raise F.TrustError("wrong_purpose", "software trust must declare purpose=software")
    if doc.get("environment") != environment:
        raise F.TrustError("environment_mismatch", "software trust environment mismatch")
    trust = F.load_trust(src, allow_software=True)
    if not isinstance(trust.get("keys"), dict):
        raise F.TrustError("bad_trust", "software trust keys must be a mapping")
    trust["purpose"] = SOFTWARE_TRUST_PURPOSE
    trust["trust_path"] = str(src)
    return trust


def _is_int(v):
    return type(v) is int


def _utc(text):
    if not isinstance(text, str) or not text:
        raise SoftwareError("missing UTC timestamp", "bad_time")
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(timezone.utc)
    except Exception as exc:
        raise SoftwareError("invalid UTC: " + str(text), "bad_time") from exc


def _ver_ok(v):
    return isinstance(v, str) and parse_semver(v) is not None


def _range_tuple(s):
    parts = re.split(r"[.\-+]", str(s))
    out = []
    for p in parts[:3]:
        try:
            out.append(int(p))
        except ValueError:
            out.append(0)
    while len(out) < 3:
        out.append(0)
    return tuple(out)


def _proto_range(item, asset):
    # ZH: 协议范围可放在条目或资产上；允许字符串、二元列表或对象写法。 EN: Protocol range may live on item or asset; string, pair or object forms are accepted.
    r = item.get("protocol_range", asset.get("protocol_range")) if isinstance(asset, dict) else item.get("protocol_range")
    if r is None:
        a = item.get("protocol_min", asset.get("protocol_min")) if isinstance(asset, dict) else item.get("protocol_min")
        b = item.get("protocol_max", asset.get("protocol_max")) if isinstance(asset, dict) else item.get("protocol_max")
        if a is None and b is None:
            return None
        return (str(a if a is not None else b), str(b if b is not None else a))
    if isinstance(r, dict):
        return (str(r.get("min", r.get("max", ""))), str(r.get("max", r.get("min", ""))))
    if isinstance(r, (list, tuple)) and len(r) == 2:
        return (str(r[0]), str(r[1]))
    if isinstance(r, str):
        if "-" in r:
            a, b = r.split("-", 1)
            return (a, b)
        return (r, r)
    raise SoftwareError("protocol_range must be string/list/object", "bad_protocol_range")


def _os_norm(x):
    s = str(x or "").strip().lower()
    if s in ("win32", "win64", "windows", "windows nt"):
        return "windows"
    if s in ("darwin", "macos", "mac os x", "mac os"):
        return "macos"
    return s


def _arch_norm(x):
    s = str(x or "").strip().lower()
    if s in ("x64", "amd64", "x86_64", "win64"):
        return "x64"
    if s in ("arm64", "aarch64"):
        return "arm64"
    if s in ("x86", "i386", "i686"):
        return "x86"
    return s


def _verify_software_envelope(env, trust):
    # ZH: 兼容现有 “catalog” 信封和独立 “software” 信封；验证规则与 firmware.verify_envelope 相同。 EN: Accept the existing catalog envelope and a dedicated software envelope with the same verification rules as firmware.verify_envelope.
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    from cryptography.exceptions import InvalidSignature
    if not isinstance(env, dict) or env.get("kind") not in ("catalog", "software"):
        raise F.TrustError("bad_envelope", "software envelope kind must be catalog or software")
    if env.get("schema") != F.ENVELOPE_SCHEMA:
        raise F.TrustError("bad_envelope", "software envelope schema must be 1")
    if trust.get("purpose") == SOFTWARE_TRUST_PURPOSE and env.get("kind") != "software":
        raise F.TrustError("wrong_purpose", "software trust accepts only software envelopes")
    if env.get("environment") != trust.get("environment"):
        raise F.TrustError("environment_mismatch", "software envelope environment does not match trust")
    key_id = env.get("key_id")
    key = trust.get("keys", {}).get(key_id)
    if key is None:
        raise F.TrustError("untrusted_key", "software signing key is not trusted")
    try:
        payload = base64.b64decode(env.get("payload_b64", ""), validate=True)
        sig = base64.b64decode(env.get("sig_b64", ""), validate=True)
    except Exception as exc:
        raise F.TrustError("bad_envelope", "software envelope base64 invalid") from exc
    if len(sig) != 64 or len(payload) > 2_000_000:
        raise F.TrustError("bad_envelope", "software envelope signature or payload size invalid")
    msg = F.signing_message("software" if env.get("kind") == "software" else "catalog", env.get("environment", ""), str(key_id), payload)
    try:
        Ed25519PublicKey.from_public_bytes(key).verify(sig, msg)
    except InvalidSignature as exc:
        raise F.TrustError("bad_signature", "software envelope signature invalid") from exc
    except Exception as exc:
        raise F.TrustError("bad_signature", "software envelope signature invalid") from exc
    try:
        obj = json.loads(payload.decode("utf-8"), object_pairs_hook=F._no_dup_keys)
    except Exception as exc:
        raise F.TrustError("bad_payload", "software envelope payload is not valid UTF-8 JSON") from exc
    if not isinstance(obj, dict):
        raise F.TrustError("bad_payload", "software envelope payload must be an object")
    return payload, obj


def verify_software_envelope(env, trust):
    """ZH: 验证软件/组件目录信封并返回（payload 字节, 对象）；不信任任何未经签名的字节。
    EN: Verify a software/component catalog envelope and return (payload bytes, object); unsigned bytes are never trusted."""
    if trust.get("purpose") == SOFTWARE_TRUST_PURPOSE:
        return _verify_software_envelope(env, trust)
    if isinstance(env, dict) and env.get("kind") == "catalog":
        return F.verify_envelope(env, trust)
    return _verify_software_envelope(env, trust)


def validate_software_catalog(doc: dict, expected_channel: str | None = None) -> dict:
    """ZH: 校验软件目录；拒绝未知 schema、重复版本、非法平台/协议、缺少双语说明及标签与载荷版本冲突。
    EN: Validate a software catalog; reject unknown schema, duplicate versions, bad platform/protocol fields, missing bilingual notes and tag/payload version conflicts."""
    _need(isinstance(doc, dict) and doc.get("schema") == SOFTWARE_SCHEMA, "unsupported software catalog schema", "bad_schema")
    _need(doc.get("kind") == SOFTWARE_KIND, "catalog kind must be software", "bad_kind")
    _need(doc.get("channel") in CHANNELS, "invalid catalog channel", "bad_channel")
    if expected_channel is not None:
        _need(doc["channel"] == expected_channel, "catalog channel does not match request", "channel_mismatch")
    _need(_is_int(doc.get("sequence")) and doc["sequence"] >= 1, "sequence must be positive int", "bad_sequence")
    issued = _utc(doc.get("issued_at"))
    expires = _utc(doc.get("expires_at"))
    _need(expires > issued, "expires_at must be after issued_at", "bad_time")
    items = doc.get("items")
    _need(isinstance(items, list), "items must be a list", "bad_items")
    seen = set()
    versions = set()
    for i, it in enumerate(items):
        _need(isinstance(it, dict), "item %d must be object" % i, "bad_item")
        id_ = it.get("id")
        _need(isinstance(id_, str) and id_.strip(), "item id missing", "bad_item")
        _need(_ver_ok(it.get("version")), "item version invalid at %d" % i, "bad_version")
        _need(it.get("channel") in CHANNELS, "item channel invalid at %d" % i, "bad_channel")
        _need(it.get("status") in STATUSES, "item status invalid at %d" % i, "bad_status")
        key = (id_, it.get("version"), it.get("channel"))
        _need(key not in seen, "duplicate software item: %r" % (key,), "duplicate_item")
        seen.add(key)
        vkey = (it.get("channel"), it.get("version"))
        _need(vkey not in versions, "duplicate software version: %r" % (vkey,), "duplicate_version")
        versions.add(vkey)
        notes = it.get("notes")
        _need(isinstance(notes, dict) and isinstance(notes.get("zh-CN"), str) and notes["zh-CN"].strip()
              and isinstance(notes.get("en-US"), str) and notes["en-US"].strip(),
              "notes.zh-CN and notes.en-US required", "missing_notes")
        assets = it.get("assets")
        _need(isinstance(assets, list) and assets, "assets missing", "missing_assets")
        names = set()
        for j, a in enumerate(assets):
            _need(isinstance(a, dict), "asset must be object", "bad_asset")
            fn = a.get("filename")
            _need(isinstance(fn, str) and fn and Path(fn).name == fn and "/" not in fn and "\\" not in fn
                  and not fn.startswith("."), "asset filename unsafe", "unsafe_filename")
            _need(fn.casefold() not in names, "duplicate asset filename", "duplicate_asset")
            names.add(fn.casefold())
            _need(isinstance(a.get("url"), str) and a["url"], "asset url missing", "bad_asset")
            _need(_is_int(a.get("bytes")) and 0 < a["bytes"] <= MAX_DOWNLOAD_BYTES, "asset bytes invalid", "bad_size")
            _need(isinstance(a.get("sha256"), str) and re.fullmatch(r"[0-9a-fA-F]{64}", a["sha256"]), "asset sha256 invalid", "bad_sha")
            _need(isinstance(a.get("format"), str) and a["format"], "asset format missing", "bad_asset")
            for k in ("os", "arch", "install_form"):
                v = a.get(k, it.get(k))
                _need(isinstance(v, str) and v, "asset %s required" % k, "bad_asset")
            _need(a.get("min_os", it.get("min_os")) is not None, "min_os required", "bad_asset")
            _need(_proto_range(it, a) is not None, "protocol range required", "bad_protocol_range")
            if "revoked" in a:
                _need(type(a["revoked"]) is bool, "asset revoked must be boolean", "bad_asset")
            # ZH: 文件名里出现的其他语义版本与载荷版本冲突即拒绝。 EN: A SemVer token in the filename that differs from the payload version is rejected.
            for tok in _version_tokens(fn, filename=True):
                if parse_semver(tok) is not None and tok != it["version"]:
                    raise SoftwareError("tag/payload version conflict in filename: %s != %s" % (tok, it["version"]), "tag_conflict")
        tag = it.get("tag")
        if isinstance(tag, str) and tag:
            for tok in _version_tokens(tag):
                if parse_semver(tok) is not None and tok != it["version"]:
                    raise SoftwareError("tag/payload version conflict: %s != %s" % (tok, it["version"]), "tag_conflict")
            if re.fullmatch(r"v?\d+(?:\.\d+){0,2}(?:-[0-9A-Za-z.-]+)?", tag.strip()):
                _need(tag.strip().lstrip("v") == it["version"], "tag/payload version conflict", "tag_conflict")
        if it.get("prerelease") is True:
            _need(parse_semver(it["version"]).is_prerelease, "prerelease flag conflicts with final version", "tag_conflict")
        if it.get("prerelease") is False:
            _need(not parse_semver(it["version"]).is_prerelease, "final flag conflicts with prerelease version", "tag_conflict")
    rev = doc.get("revoked", [])
    _need(isinstance(rev, list), "revoked must be list", "bad_revoked")
    for r in rev:
        _need(isinstance(r, dict) and isinstance(r.get("id"), str) and _ver_ok(r.get("version")), "revoked entry invalid", "bad_revoked")
    return doc


def _item_revoked(catalog, it):
    if it.get("revoked") is True or it.get("status") == "revoked":
        return True
    for r in catalog.get("revoked", []):
        if r.get("id") == it.get("id") and r.get("version") == it.get("version"):
            if r.get("channel") in (None, it.get("channel")):
                return True
    return False


def _asset_compatible(it, a, pinfo, protocol):
    if a.get("revoked") is True:
        return (False, "asset_revoked")
    if _os_norm(a.get("os", it.get("os"))) != _os_norm(pinfo.get("os")):
        return (False, "os")
    if _arch_norm(a.get("arch", it.get("arch"))) != _arch_norm(pinfo.get("arch")):
        return (False, "arch")
    if str(a.get("install_form", it.get("install_form"))).casefold() != str(pinfo.get("install_form", "")).casefold():
        return (False, "install_form")
    mo = a.get("min_os", it.get("min_os"))
    try:
        if mo is not None and pinfo.get("os_version") and _range_tuple(pinfo["os_version"]) < _range_tuple(mo):
            return (False, "min_os")
    except Exception:
        pass
    rng = _proto_range(it, a)
    try:
        p = _range_tuple(protocol)
        if p < _range_tuple(rng[0]) or p > _range_tuple(rng[1]):
            return (False, "protocol_range")
    except Exception:
        return (False, "protocol_range")
    return (True, "")


def _check_requires(ctx, installed_components):
    # ZH: 预告与新版本不兼容的已装组件；缺失组件也作为提醒给出。 EN: Preview installed components incompatible with the new version; missing required components are warned too.
    out = []
    for req in ctx.get("requires_components", []) or []:
        if not isinstance(req, dict):
            continue
        rid = str(req.get("id", ""))
        got = (installed_components or {}).get(rid)
        if rid and got is None:
            out.append({"id": rid, "installed": None, "need": req.get("min_version") or req.get("max_version") or "*"})
        elif rid:
            lo = req.get("min_version")
            hi = req.get("max_version")
            try:
                g = parse_semver(got)
                if g is None:
                    out.append({"id": rid, "installed": got, "need": req.get("min_version") or "*"})
                    continue
                a = parse_semver(lo) if lo else None
                b = parse_semver(hi) if hi else None
                if a is not None and g < a:
                    out.append({"id": rid, "installed": got, "need": lo})
                if b is not None and g > b:
                    out.append({"id": rid, "installed": got, "need": "<= " + hi})
            except Exception:
                out.append({"id": rid, "installed": got, "need": req.get("min_version") or "*"})
    for req in ctx.get("incompatible_components", []) or []:
        if not isinstance(req, dict):
            continue
        rid = str(req.get("id", ""))
        got = (installed_components or {}).get(rid)
        if rid and got == req.get("version"):
            out.append({"id": rid, "installed": got, "need": "not " + str(req.get("version"))})
    return out


def _installer_marker_present(exe_dir) -> bool:
    "ZH: 只有安装器写入的 install_form.json（schema=1、installer、固定标记）才算安装版。\n\nEN: Only the installer-written install_form.json (schema=1, installer, fixed marker) identifies an installed copy."
    try:
        doc = json.loads((Path(exe_dir) / INSTALL_FORM_MARKER).read_text(encoding="utf-8-sig"))
        return (isinstance(doc, dict) and doc.get("schema") == 1 and doc.get("marker") == "arrayreader.install_form"
                and doc.get("install_form") == "installer")
    except Exception:
        return False


def _legacy_installer_dir():
    "ZH: 兼容没有标记的旧 Inno 安装：只读当前用户卸载注册表，绝不以文件夹名猜测。\n\nEN: Cover older Inno installs without the marker: read the per-user uninstall registry only, never guess from folder names."
    if sys.platform != "win32":
        return None
    try:
        import winreg
        key = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\%s_is1" % INSTALLER_APP_ID
        views = [winreg.KEY_READ | getattr(winreg, "KEY_WOW64_64KEY", 0),
                 winreg.KEY_READ | getattr(winreg, "KEY_WOW64_32KEY", 0), winreg.KEY_READ]
        for view in views:
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0, view) as k:
                    loc, _typ = winreg.QueryValueEx(k, "InstallLocation")
                if isinstance(loc, str) and loc.strip():
                    return Path(loc)
            except OSError:
                continue
    except Exception:
        return None
    return None


def detect_install_form(exe_dir=None, *, frozen=None) -> str:
    "ZH: 源码为 source；冻结版由安装器标记（旧版回退注册表卸载位置）判定 installer，否则 portable；与目录名无关。\n\nEN: Source is source; frozen builds use the installer marker (legacy registry install location fallback) for installer, otherwise portable; never folder names."
    is_frozen = bool(getattr(sys, "frozen", False)) if frozen is None else bool(frozen)
    if not is_frozen:
        return "source"
    base = Path(exe_dir) if exe_dir is not None else Path(sys.executable).resolve().parent
    if _installer_marker_present(base):
        return "installer"
    loc = _legacy_installer_dir()
    if loc is not None:
        try:
            if Path(loc).resolve() == Path(base).resolve():
                return "installer"
        except Exception:
            pass
    return "portable"


def default_platform_info():
    """ZH: 默认使用当前操作系统/CPU 与 source/installer/portable 安装形态；测试可显式提供平台参数。
    EN: Default to the current OS/CPU and source/installer/portable install form; tests may supply platform fields explicitly."""
    sysname = sys.platform
    osname = "Windows" if sysname.startswith("win") else ("macOS" if sysname == "darwin" else "Linux")
    arch = _platform.machine().lower()
    arch = "x64" if arch in ("amd64", "x86_64") else arch
    ver = _platform.release() if osname == "Windows" else _platform.version()
    return {"os": osname, "arch": arch, "os_version": ver, "install_form": detect_install_form()}


def evaluate(catalog: dict | None, *, current_version: str, channel: str = "stable", pinfo: dict | None = None,
             protocol: str | None = None, skipped: dict | None = None, installed_components: dict | None = None,
             now_utc: datetime | None = None) -> dict:
    """ZH: 纯决策：仅推荐已发布、未撤回、当前通道/平台/协议兼容、高于当前且未跳过的最高语义版本。
    EN: Pure decision: recommend only the highest published, non-revoked, channel/platform/protocol-compatible version above current that is not skipped."""
    pinfo = pinfo or default_platform_info()
    protocol = protocol or PROTOCOL_VERSION
    now = now_utc or datetime.now(timezone.utc)
    cur = parse_semver(current_version)
    dec = {"state": "no_catalog", "current_version": current_version, "channel": channel, "target": None,
           "warnings": [], "eligible": [], "reason": "", "expired": False, "asset_state": ""}
    if catalog is None:
        return dec
    if channel not in CHANNELS:
        dec["state"] = "invalid_catalog"
        dec["reason"] = "invalid channel"
        return dec
    try:
        validate_software_catalog(catalog, expected_channel=channel)
    except SoftwareError as exc:
        dec["state"] = "invalid_catalog"
        dec["reason"] = str(exc)
        return dec
    if cur is None:
        dec["state"] = "invalid_current_version"
        dec["reason"] = current_version
        return dec
    try:
        if now >= _utc(catalog["expires_at"]):
            dec["state"] = "expired_catalog"
            dec["reason"] = "catalog expired at " + catalog["expires_at"]
            dec["expired"] = True
            return dec
    except SoftwareError:
        pass
    elig = []
    sk = (skipped or {}).get(channel)
    higher_without_asset = False
    incompatible_asset_reasons = set()
    for it in catalog.get("items", []):
        if it.get("status") != "published" or _item_revoked(catalog, it):
            continue
        if channel == "stable" and (it.get("channel") != "stable" or parse_semver(it["version"]).is_prerelease):
            continue
        if channel == "beta" and it.get("channel") not in ("stable", "beta"):
            continue
        v = parse_semver(it["version"])
        if v <= cur:
            continue
        matched = False
        for a in it.get("assets", []):
            ok, why = _asset_compatible(it, a, pinfo, protocol)
            if not ok:
                incompatible_asset_reasons.add(why)
                continue
            matched = True
            item = dict(it)
            item["_asset"] = a
            item["_warnings"] = _check_requires(it, installed_components or {})
            if sk and it["version"] == sk:
                item["_skipped"] = True
            elig.append(item)
            break
        if not matched:
            higher_without_asset = True
    # ZH: 按语义版本稳定排序；同版本稳定版优先于测试版，正式版优先于预发布。 EN: Stable SemVer ordering; on equal versions stable channel wins, final wins over prerelease.
    elig.sort(key=lambda it: (parse_semver(it["version"]), 1 if it["channel"] == "stable" else 0,
                              0 if parse_semver(it["version"]).is_prerelease else 1), reverse=True)
    dec["eligible"] = [{"version": x["version"], "channel": x["channel"], "skipped": bool(x.get("_skipped"))} for x in elig]
    dec["candidate_count"] = len(elig)
    chosen = next((x for x in elig if not x.get("_skipped")), None)
    if chosen is not None:
        dec["state"] = "update_available"
        dec["target"] = chosen
        dec["warnings"] = [w for w in chosen["_warnings"]]
        return dec
    if sk and any(x.get("_skipped") for x in elig):
        dec["state"] = "skipped"
        dec["reason"] = sk
        return dec
    max_stable = None
    for it in catalog.get("items", []):
        if it.get("status") == "published" and it.get("channel") == "stable" and not _item_revoked(catalog, it):
            if parse_semver(it["version"]).is_prerelease:
                continue
            v = parse_semver(it["version"])
            max_stable = v if max_stable is None or v > max_stable else max_stable
    if channel == "stable" and cur.is_prerelease and (max_stable is None or max_stable <= cur):
        dec["state"] = "waiting_for_stable"
        return dec
    dec["state"] = "up_to_date"
    if higher_without_asset:
        # ZH: 有更高版本但没有任何适配当前系统/架构/安装形态/协议的资产；保持 state 以兼容既有目录契约，同时暴露可观察的原因与子状态。
        # EN: A newer version exists but no asset matches this OS/architecture/install form/protocol; state stays compatible with the existing catalog contract while an observable reason/sub-state is exposed.
        dec["reason"] = "no_platform_asset"
        dec["asset_state"] = "no_platform_asset"
        dec["asset_reasons"] = sorted(incompatible_asset_reasons)
    return dec


def _identity_hash(source, channel):
    return hashlib.sha256((str(source) + "\n" + str(channel)).encode("utf-8")).hexdigest()[:24]


def _catalog_digest(payload):
    "ZH: 对已验证/已见目录载荷做稳定摘要，用于同序号不同内容的防冲突（包括过期响应）。\n\nEN: Stable digest of a verified/seen catalog payload for same-sequence conflict checks, including expired responses."
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def _is_remote(url):
    return isinstance(url, str) and url.lower().startswith("https://")


def resolve_asset_url(url, source):
    """ZH: 将资产 URL 相对目录/HTTPS 源解析为实际地址；绝对文件路径/URL 保持原样。
    EN: Resolve an asset URL against a directory/HTTPS source; absolute paths and URLs stay unchanged."""
    url = str(url or "")
    if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://", url):
        return url
    base = str(source or "")
    if base.lower().startswith("https://"):
        from urllib.parse import urljoin
        return urljoin(base, url)
    parent = Path(base).parent if base else Path.cwd()
    p = Path(url)
    return str(p if p.is_absolute() else (parent / p).resolve())


def _emit_phase(phase, name):
    # ZH: 阶段回调只通知 UI；回调异常不影响下载，未知阶段不发送。
    # EN: Phase callbacks only inform the UI; callback errors never break the download and unknown phases are not sent.
    if phase is None or name not in DOWNLOAD_PHASES:
        return
    try:
        phase(name)
    except Exception:
        pass


def _emit_progress(progress, done, total):
    # ZH: 进度按真实已写字节回调；UI 回调异常不能中断下载与清理。
    # EN: Progress reports real written bytes; a UI callback error must never break the download or its cleanup.
    if progress is None:
        return
    try:
        progress(int(done), int(total))
    except Exception:
        pass


def _as_download_error(exc):
    # ZH: 把网络/HTTP 异常映射为带稳定 code 的 SoftwareError；重定向降级继续沿用 insecure_redirect。
    # EN: Map network/HTTP exceptions to SoftwareError with stable codes; redirect downgrades keep insecure_redirect.
    if isinstance(exc, SoftwareError):
        return exc
    code = getattr(exc, "code", "")
    if isinstance(code, str) and code:
        return SoftwareError(str(exc), code)
    if isinstance(exc, (socket.timeout, TimeoutError)):
        return SoftwareError("download timed out", "timeout")
    if isinstance(exc, http.client.IncompleteRead):
        return SoftwareError("download body ended before Content-Length", "size_mismatch")
    if isinstance(exc, urllib.error.HTTPError):
        return SoftwareError("download HTTP error %s" % getattr(exc, "code", "?"), "http_error")
    if isinstance(exc, urllib.error.URLError):
        reason = getattr(exc, "reason", exc)
        rcode = getattr(reason, "code", "")
        if isinstance(rcode, str) and rcode:
            return SoftwareError(str(reason), rcode)
        if isinstance(reason, (socket.timeout, TimeoutError)) or "timed out" in str(reason).lower():
            return SoftwareError("download timed out", "timeout")
        return SoftwareError("download network error: %s" % (reason,), "network_error")
    if isinstance(exc, http.client.HTTPException):
        return SoftwareError("download network error: %s" % (exc,), "network_error")
    if isinstance(exc, OSError):
        if "timed out" in str(exc).lower():
            return SoftwareError("download timed out", "timeout")
        return SoftwareError("download network error: %s" % (exc,), "network_error")
    return exc


def _write_chunk_stream(part, src, expected, *, progress=None, cancel=None, phase=None, meta=None):
    # ZH: 从已打开的字节流按块写入唯一 .part；每块检查取消、总长上限并回调真实进度。
    # EN: Copy an opened byte stream into the unique .part chunk by chunk; every chunk checks cancellation and total limits and reports real progress.
    _emit_phase(phase, "downloading")
    written = 0
    try:
        with open(part, "wb") as out:
            while True:
                if cancel is not None and cancel.is_set():
                    raise SoftwareError("download cancelled", "cancelled")
                chunk = src.read(DOWNLOAD_CHUNK)
                if not chunk:
                    break
                if not isinstance(chunk, (bytes, bytearray)):
                    raise SoftwareError("invalid download chunk", "network_error")
                written += len(chunk)
                if written > expected or written > MAX_DOWNLOAD_BYTES:
                    raise SoftwareError("download exceeds declared bytes", "size_mismatch")
                try:
                    out.write(chunk)
                except OSError as exc:
                    if getattr(exc, "errno", None) == 28:
                        raise SoftwareError("insufficient free disk space", "disk_full") from exc
                    raise
                _emit_progress(progress, written, expected)
    except Exception as exc:
        mapped = _as_download_error(exc)
        if mapped is exc:
            raise
        raise mapped from exc
    if cancel is not None and cancel.is_set():
        raise SoftwareError("download cancelled", "cancelled")
    if written != expected:
        raise SoftwareError("download size mismatch", "size_mismatch")
    if meta is not None:
        meta["written"] = written
    return written


def _stream_https_to_part(url, part, expected, *, timeout=5.0, progress=None, cancel=None, cafile=None, phase=None, meta=None):
    # ZH: 真实 HTTPS 流式下载：校验 TLS 证书，限制重定向且只允许 HTTPS；不使用 Content-Length 截断，按块读取实际传输编码。
    # EN: Real streaming HTTPS download: validate TLS certificates, limit redirects to HTTPS only, never truncate by Content-Length and read the actual transfer encoding chunk by chunk.
    meta = meta if meta is not None else {}
    ctx = ssl.create_default_context(cafile=cafile) if cafile else ssl.create_default_context()
    opener = urllib.request.build_opener(LimitRedirectHandler, urllib.request.HTTPSHandler(context=ctx))
    req = urllib.request.Request(url, headers={
        "User-Agent": "ArrayReader/" + APP_VERSION,
        "Accept": "application/octet-stream",
        "Accept-Encoding": "identity",
    })
    _emit_phase(phase, "connecting")
    try:
        resp = opener.open(req, timeout=timeout)
    except Exception as exc:
        mapped = _as_download_error(exc)
        if mapped is exc:
            raise
        raise mapped from exc
    with resp:
        status = getattr(resp, "status", None)
        if isinstance(status, int) and status != 200:
            raise SoftwareError("unexpected HTTP status %s" % status, "http_error")
        headers = getattr(resp, "headers", None)

        def _header(name):
            try:
                return headers.get(name) if headers is not None else None
            except Exception:
                return None

        encoding = str(_header("Content-Encoding") or "").strip().lower()
        if encoding and encoding != "identity":
            raise SoftwareError("unsupported Content-Encoding: " + encoding, "bad_encoding")
        te = str(_header("Transfer-Encoding") or "").strip().lower()
        chunked = "chunked" in te
        cl_raw = _header("Content-Length")
        content_length = None
        if cl_raw is not None and not chunked:
            # ZH: 签名目录 bytes 是唯一可信总长；HTTP 头与之矛盾时直接按长度不符拒绝，绝不按其截断或续读。
            # EN: Signed-catalog bytes is the only trusted total; a conflicting HTTP header is rejected as a size mismatch and never used to truncate or continue.
            try:
                content_length = int(str(cl_raw).strip())
            except Exception as exc:
                raise SoftwareError("invalid Content-Length header", "size_mismatch") from exc
            if content_length != expected:
                raise SoftwareError("HTTP Content-Length %s does not match verified bytes %s" % (content_length, expected), "size_mismatch")
        meta.update({"content_length": content_length, "chunked": chunked, "encoding": encoding})
        _emit_phase(phase, "downloading")
        written = 0
        try:
            with open(part, "wb") as out:
                while True:
                    if cancel is not None and cancel.is_set():
                        raise SoftwareError("download cancelled", "cancelled")
                    try:
                        chunk = resp.read(DOWNLOAD_CHUNK)
                    except Exception as exc:
                        mapped = _as_download_error(exc)
                        if mapped is exc:
                            raise
                        raise mapped from exc
                    if not chunk:
                        break
                    if not isinstance(chunk, (bytes, bytearray)):
                        raise SoftwareError("invalid response body chunk", "network_error")
                    written += len(chunk)
                    if written > expected or written > MAX_DOWNLOAD_BYTES:
                        raise SoftwareError("download exceeds declared bytes", "size_mismatch")
                    try:
                        out.write(chunk)
                    except OSError as exc:
                        if getattr(exc, "errno", None) == 28:
                            raise SoftwareError("insufficient free disk space", "disk_full") from exc
                        raise
                    _emit_progress(progress, written, expected)
        except SoftwareError:
            raise
        except Exception as exc:
            mapped = _as_download_error(exc)
            if mapped is exc:
                raise
            raise mapped from exc
    if cancel is not None and cancel.is_set():
        raise SoftwareError("download cancelled", "cancelled")
    if written != expected:
        raise SoftwareError("download size mismatch", "size_mismatch")
    meta["written"] = written
    return written


def _download_stream(url, part, asset, *, source="", fetcher=None, allow_network=False, timeout=5.0,
                     progress=None, cancel=None, cafile=None, phase=None):
    # ZH: 边读边写唯一 .part 并回调 progress(done,total)/phase；失败由公共下载器清理，直接调用时本函数也会清理半成品。
    # EN: Stream into the unique .part with progress(done,total)/phase callbacks; the public downloader cleans up on failure and this function also removes its partial file when called directly.
    expected = asset.get("bytes", -1) if isinstance(asset, dict) else -1
    if type(expected) is not int or expected <= 0 or expected > MAX_DOWNLOAD_BYTES:
        raise SoftwareError("invalid asset size", "bad_size")
    resolved = resolve_asset_url(url, source)
    part = Path(part)
    meta = {"written": 0, "expected": expected, "content_length": None, "chunked": False, "encoding": ""}
    if cancel is not None and cancel.is_set():
        raise SoftwareError("download cancelled", "cancelled")
    ok = False
    try:
        if fetcher is not None:
            # ZH: 注入 fetcher 的离线路径保持兼容：仍要求返回完整 bytes，再按同一分块/进度/上限逻辑写入。
            # EN: The injected offline fetcher path stays compatible: it must still return full bytes, then uses the same chunking/progress/limit logic.
            raw = fetcher(resolved)
            if not isinstance(raw, (bytes, bytearray)):
                raise SoftwareError("asset fetcher must return bytes", "bad_asset")
            _write_chunk_stream(part, io.BytesIO(bytes(raw)), expected, progress=progress, cancel=cancel,
                                phase=phase, meta=meta)
        elif _is_remote(resolved):
            if not allow_network:
                raise SoftwareError("network access is not allowed", "no_network")
            _stream_https_to_part(resolved, part, expected, timeout=timeout, progress=progress, cancel=cancel,
                                  cafile=cafile, phase=phase, meta=meta)
        elif resolved.lower().startswith("http://"):
            raise SoftwareError("plain HTTP is not allowed", "insecure_source")
        else:
            src_path = Path(resolved[7:] if resolved.lower().startswith("file:") else resolved)
            if not src_path.is_file():
                raise SoftwareError("download source is not a file", "missing_file")
            with open(src_path, "rb") as src:
                _write_chunk_stream(part, src, expected, progress=progress, cancel=cancel, phase=phase, meta=meta)
        ok = True
        return meta
    finally:
        if not ok:
            try:
                part.unlink(missing_ok=True)
            except OSError:
                pass


def _reserve_part(dest_dir, filename):
    # ZH: 用 O_EXCL 预留随机 .part 名称，避免并发下载互相覆盖；失败由调用方清理。
    # EN: Reserve a random .part name with O_EXCL so concurrent downloads never overwrite each other; the caller cleans up failures.
    for _ in range(16):
        part = dest_dir / (filename + ".part-" + secrets.token_hex(8))
        try:
            fd = os.open(str(part), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            continue
        os.close(fd)
        return part
    raise SoftwareError("could not allocate a unique temporary file", "temp_file")


def download_verified_asset(asset, target_dir, *, source="", fetcher=None, allow_network=False, timeout=5.0,
                            progress=None, cancel=None, cafile=None, phase=None):
    """ZH: 无副作用公共下载器：磁盘/sha/大小校验、随机唯一 .part、边读边写与流式进度、原子替换、失败清理；不读写任何 QSettings 或服务通道/跳过状态。
    EN: Side-effect-free shared downloader: disk/sha/size validation, unique random .part, real streaming progress, atomic replace and failure cleanup; it never reads or writes QSettings or service channel/skip state."""
    if not isinstance(asset, dict):
        raise SoftwareError("asset must be an object", "bad_asset")
    fn = str(asset.get("filename", ""))
    if not fn or Path(fn).name != fn or "/" in fn or "\\" in fn or fn.startswith("."):
        raise SoftwareError("unsafe filename", "unsafe_filename")
    expected = asset.get("bytes")
    if not _is_int(expected) or expected <= 0 or expected > MAX_DOWNLOAD_BYTES:
        raise SoftwareError("invalid asset size", "bad_size")
    sha = str(asset.get("sha256", "")).lower()
    if not re.fullmatch(r"[0-9a-f]{64}", sha):
        raise SoftwareError("invalid asset sha256", "bad_sha")
    if cancel is not None and cancel.is_set():
        raise SoftwareError("download cancelled", "cancelled")
    dest_dir = Path(target_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    final = dest_dir / fn
    if final.is_file():
        try:
            if final.stat().st_size == expected:
                # ZH: 缓存命中先标“已缓存，正在复核”，只有重新计算 SHA-256 一致才算 verified。
                # EN: A cache hit first reports "cached, re-verifying"; it is verified only when the recomputed SHA-256 matches.
                _emit_phase(phase, "cached")
                if F.sha256_file(final).lower() == sha:
                    _emit_phase(phase, "verified")
                    return final
        except Exception:
            pass
    resolved = resolve_asset_url(asset.get("url", ""), source)
    if _is_remote(resolved) and fetcher is None and not allow_network:
        raise SoftwareError("network access is not allowed", "no_network")
    if resolved.lower().startswith("http://"):
        raise SoftwareError("plain HTTP is not allowed", "insecure_source")
    try:
        free = shutil.disk_usage(str(dest_dir)).free
        if free < expected + 65536:
            raise SoftwareError("insufficient free disk space", "disk_full")
    except OSError:
        pass
    part = _reserve_part(dest_dir, fn)
    renamed = False
    try:
        _download_stream(asset.get("url", ""), part, asset, source=source, fetcher=fetcher, allow_network=allow_network,
                         timeout=timeout, progress=progress, cancel=cancel, cafile=cafile, phase=phase)
        _emit_phase(phase, "verifying")
        actual = F.sha256_file(part).lower()
        if actual != sha:
            raise SoftwareError("download sha256 mismatch", "sha256_mismatch")
        if part.stat().st_size != expected:
            raise SoftwareError("download size mismatch", "size_mismatch")
        os.replace(part, final)
        renamed = True
        _emit_phase(phase, "verified")
        return final
    except OSError as exc:
        if getattr(exc, "errno", None) == 28:
            raise SoftwareError("insufficient free disk space", "disk_full") from exc
        raise
    finally:
        if not renamed:
            try:
                part.unlink(missing_ok=True)
            except OSError:
                pass


class SoftwareUpdateService:
    """ZH: 独立于固件的软件更新状态机；默认不联网，设置持久化，线程结果按 generation 失效。
    EN: Software-update state machine independent of firmware; offline by default, persisted settings, threaded results invalidated by generation."""

    def __init__(self, settings=None, cache_dir=None, host_version=None, *, trust=None, fetcher=None, platform_info=None,
                 protocol=None, now_fn=None, timeout=5.0, source=None, allow_network=None, channel=None,
                 official_sources=None, source_mode=None, cafile=None):
        """ZH: 软件服务默读软件专用生产信任和按通道官方源；显式传入测试信任/官方源仅供隔离测试。
        EN: By default the service reads software-only production trust and per-channel official sources; injected test trust/sources are for isolated tests only."""
        self.settings = settings
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.host_version = host_version or APP_VERSION
        self.protocol = protocol or PROTOCOL_VERSION
        self.platform_info = platform_info or default_platform_info()
        self.trust_error = ""
        self.trust = {"environment": "production", "keys": {}, "purpose": SOFTWARE_TRUST_PURPOSE}
        if trust is None:
            try:
                self.trust = load_software_trust(resources.software_trust_path())
            except Exception as exc:
                self.trust_error = getattr(exc, "code", "") or type(exc).__name__
        elif isinstance(trust, dict):
            self.trust = dict(trust)
            purpose = self.trust.get("purpose")
            if purpose not in (None, SOFTWARE_TRUST_PURPOSE):
                self.trust_error = "wrong_purpose"
            if self.trust.get("environment") not in ("production", "test"):
                self.trust_error = self.trust_error or "bad_trust"
            if purpose == SOFTWARE_TRUST_PURPOSE:
                self.trust["purpose"] = SOFTWARE_TRUST_PURPOSE
            keys = self.trust.get("keys")
            if not isinstance(keys, dict) or any(not isinstance(k, str) or not isinstance(v, (bytes, bytearray)) or len(v) != 32
                                                   for k, v in (keys or {}).items()):
                self.trust_error = self.trust_error or "bad_trust"
        else:
            self.trust_error = "bad_trust"
        self.official_sources = {}
        self.official_sources_error = ""
        if official_sources is None:
            try:
                self.official_sources = load_official_sources()
            except Exception as exc:
                self.official_sources_error = getattr(exc, "code", "") or type(exc).__name__
        elif isinstance(official_sources, dict):
            self.official_sources = {str(k): dict(v) for k, v in official_sources.items() if isinstance(v, dict)}
        self.cafile = str(cafile) if cafile else None
        self.fetcher = fetcher
        # ZH: 保存最近一次验签通过的目录信封，供交接收尾时重新验签（不只信任内存中的已解析对象）。
        # EN: Keep the last signature-verified catalog envelope so handoff can re-verify it (never trust only the parsed in-memory object).
        self._verified_envelope = None
        self.last_trigger = ""
        self.now = now_fn or time.time
        self.timeout = float(timeout)
        self._lock = threading.RLock()
        self._generation = 0
        self._thread = None
        self.checking = False
        self.coalesced = 0
        self.cached = False
        self.expired = False
        self.catalog = None
        self.error = ""
        self.error_detail = ""
        self.last_success = 0.0
        self.last_attempt = 0.0
        self.skip = {}
        self.channel = "stable"
        self.allow_network = False
        self.custom_source = ""
        self.source_mode = "official"
        self.source = ""
        self.source_origin = "official"
        self.source_reason = ""
        self.source_launched = False
        self._max_seen_sequence = 0
        self._max_seen_digest = ""
        self._expired_high = None
        self._restore()
        if any(x is not None for x in (source, allow_network, channel, source_mode)):
            self.configure(source=source, allow_network=allow_network, channel=channel, source_mode=source_mode, persist=False)

    def _get(self, key, default=""):
        if self.settings is None:
            return default
        try:
            v = self.settings.value(key, default)
            return default if v is None else v
        except Exception:
            return default

    def _set(self, key, val):
        if self.settings is not None:
            try:
                self.settings.setValue(key, val)
                self.settings.sync()
            except Exception:
                pass

    def _state_key(self):
        return "software_updates/state/" + _identity_hash(self.source, self.channel)

    def _load_identity_state(self):
        # ZH: 检查时间、成功时间按“源+通道”分别保存，跨重启保留且互不干扰。 EN: Attempt/success times are saved per source+channel, survive restart and do not leak across channels.
        fallback_attempt = float(self._get("software_updates/last_attempt", 0) or 0)
        fallback_success = float(self._get("software_updates/last_success", 0) or 0)
        self.last_attempt = 0.0
        self.last_success = 0.0
        self._max_seen_sequence = 0
        self._max_seen_digest = ""
        self._expired_high = None
        try:
            raw = str(self._get(self._state_key(), "") or "")
            if raw:
                obj = json.loads(raw)
                self.last_attempt = float(obj.get("last_attempt", 0) or 0)
                self.last_success = float(obj.get("last_success", 0) or 0)
                try:
                    self._max_seen_sequence = max(0, int(obj.get("max_seen_sequence", 0) or 0))
                    self._max_seen_digest = str(obj.get("max_seen_digest", "") or "")
                    eh = obj.get("expired_high")
                    if isinstance(eh, dict) and int(eh.get("sequence", 0) or 0) >= 1 and str(eh.get("digest", "")):
                        self._expired_high = {"sequence": int(eh["sequence"]), "digest": str(eh["digest"]),
                                              "expires_at": str(eh.get("expires_at", "")), "seen_at": eh.get("seen_at", 0)}
                        self._max_seen_sequence = max(self._max_seen_sequence, int(eh["sequence"]))
                except Exception:
                    self._max_seen_sequence = 0
                    self._max_seen_digest = ""
                    self._expired_high = None
            elif fallback_attempt or fallback_success:
                self.last_attempt, self.last_success = fallback_attempt, fallback_success
        except Exception:
            self.last_attempt, self.last_success = fallback_attempt, fallback_success

    def _save_identity_state(self):
        self._ensure_source_mode_persisted()
        self._set(self._state_key(), json.dumps({"last_attempt": self.last_attempt, "last_success": self.last_success,
                                                  "max_seen_sequence": self._max_seen_sequence,
                                                  "max_seen_digest": self._max_seen_digest,
                                                  "expired_high": self._expired_high}))

    def _settings_contains(self, key) -> bool:
        # ZH: 只检查某个精确键是否存在；不能用“存在任意 software_updates/* 键”推断用户清空了自定义源。
        # EN: Check one exact key; never infer an intentionally empty custom source from the existence of arbitrary software_updates/* keys.
        if self.settings is None:
            return False
        try:
            return bool(self.settings.contains(key))
        except Exception:
            return False

    def _ensure_source_mode_persisted(self):
        "ZH: 显式记录当前来源模式，尤其是默认官方源下只改动授权/通道或写入首条状态时。\n\nEN: Explicitly persist the source mode, especially when only consent/channel changes or the first state is written under the default official source."
        if self.settings is not None and str(self._get("software_updates/source_mode", "") or "") != self.source_mode:
            self._set("software_updates/source_mode", self.source_mode)

    def _official_entry(self, channel=None):
        ent = (self.official_sources or {}).get(channel or self.channel)
        return ent if isinstance(ent, dict) else {}

    def _apply_source(self):
        # ZH: 官方源和自定义源分开求值；Beta 空地址不回退 Stable，自定义空值与无官方源也分别保留原因。
        # EN: Resolve official and custom sources separately; an empty Beta address never falls back to Stable, and custom-empty vs no-official keep distinct reasons.
        if self.source_mode == "official":
            ent = self._official_entry()
            url = str(ent.get("url") or "")
            if url and bool(ent.get("launched", False)):
                self.source = url
                self.source_origin = "official"
                self.source_reason = ""
                self.source_launched = bool(ent.get("launched", False))
            else:
                self.source = ""
                self.source_origin = "official"
                self.source_reason = "official_channel_not_launched" if ent else "official_not_configured"
                self.source_launched = False
        else:
            self.source = self.custom_source
            self.source_origin = "custom"
            self.source_launched = False
            self.source_reason = "" if self.source else "custom_source_empty"

    def _restore(self):
        ch = str(self._get("software_updates/channel", "stable") or "stable")
        self.channel = ch if ch in CHANNELS else "stable"
        self.allow_network = str(self._get("software_updates/allow_network", "0")).lower() in ("1", "true", "yes")
        self.custom_source = str(self._get("software_updates/source", "") or "")
        mode = str(self._get("software_updates/source_mode", "") or "")
        if mode in ("official", "custom"):
            self.source_mode = mode
        elif self._settings_contains("software_updates/source"):
            self.source_mode = "custom"
        else:
            self.source_mode = "official"
        self._ensure_source_mode_persisted()
        self._apply_source()
        try:
            self.skip = json.loads(str(self._get("software_updates/skipped", "{}") or "{}"))
            if not isinstance(self.skip, dict):
                self.skip = {}
        except Exception:
            self.skip = {}
        self._load_identity_state()
        self._load_cache()

    def configure(self, *, channel=None, allow_network=None, source=None, source_mode=None, persist=True):
        """ZH: 切换通道/来源模式/授权的任一变化都递增 generation，丢弃进行中和旧缓存；显式 source 参数进入自定义源。
        EN: Any channel/source-mode/consent change increments generation and discards in-flight/cached results; an explicit source argument selects custom mode."""
        with self._lock:
            old_identity = (self.source, self.channel)
            channel_changed = allow_changed = mode_changed = custom_changed = False
            if channel is not None and channel in CHANNELS and channel != self.channel:
                self.channel = channel
                channel_changed = True
                if persist:
                    self._set("software_updates/channel", channel)
            if allow_network is not None and bool(allow_network) != self.allow_network:
                self.allow_network = bool(allow_network)
                allow_changed = True
                if persist:
                    self._set("software_updates/allow_network", "1" if self.allow_network else "0")
            if source_mode in ("official", "custom") and source_mode != self.source_mode:
                self.source_mode = source_mode
                mode_changed = True
            if source is not None:
                if source_mode is None and self.source_mode != "custom":
                    self.source_mode = "custom"
                    mode_changed = True
                new_custom = source or ""
                if new_custom != self.custom_source:
                    self.custom_source = new_custom
                    custom_changed = True
            if persist:
                if source is not None:
                    self._set("software_updates/source", self.custom_source)
                self._ensure_source_mode_persisted()
            self._apply_source()
            changed = channel_changed or allow_changed or mode_changed or custom_changed
            if changed:
                self._generation += 1
                self.checking = False
                self.error = ""
                self.error_detail = ""
                self.catalog = None
                self._verified_envelope = None
                self.cached = False
                self.expired = False
                if old_identity != (self.source, self.channel):
                    self._load_identity_state()
                self._load_cache()

    def _identity_path(self):
        if self.cache_dir is None:
            return None
        return self.cache_dir / ("software_" + _identity_hash(self.source, self.channel) + ".json")

    def _verify_payload(self, env, channel=None):
        _payload_bytes, payload = verify_software_envelope(env, self.trust)
        return validate_software_catalog(payload, expected_channel=channel or self.channel)

    def _load_cache(self):
        self._verified_envelope = None
        if not self.source or self.cache_dir is None:
            return
        p = self._identity_path()
        if p is None or not p.is_file():
            return
        try:
            rec = json.loads(p.read_text(encoding="utf-8"))
            if rec.get("source") != self.source or rec.get("channel") != self.channel:
                return
            payload = self._verify_payload(rec["envelope"], channel=self.channel)
            self.catalog = payload
            self._verified_envelope = rec["envelope"]
            self.cached = True
            self.expired = _utc(payload["expires_at"]) <= datetime.fromtimestamp(self.now(), tz=timezone.utc)
            if rec.get("fetched_at"):
                self.last_success = max(self.last_success, float(rec["fetched_at"]))
            self._cache_sequence = int(payload.get("sequence", 0))
            seq = int(payload.get("sequence", 0))
            dg = _catalog_digest(payload)
            if seq > self._max_seen_sequence:
                self._max_seen_sequence = seq
                self._max_seen_digest = dg
            elif seq == self._max_seen_sequence and not self._max_seen_digest:
                self._max_seen_digest = dg
        except Exception as exc:
            self.error = "cache_invalid"
            self.error_detail = str(exc)

    def _save_cache(self, env):
        if self.cache_dir is None:
            return
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        p = self._identity_path()
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps({"source": self.source, "channel": self.channel, "fetched_at": self.last_success,
                                   "envelope": env}, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, p)

    def _resolve_source_url(self, url, source=None):
        # ZH: 使用无副作用的公共 URL 解析，保持原有相对路径语义。 EN: Use the side-effect-free shared URL resolver with the same relative-path semantics.
        return resolve_asset_url(url, self.source if source is None else source)

    def _default_fetch(self, url, *, source=None, allow_network=None):
        url = self._resolve_source_url(url, source)
        if self.fetcher is not None:
            return self.fetcher(url)
        if url.lower().startswith("https://"):
            if allow_network is not None and not allow_network:
                raise SoftwareError("network access is not allowed", "no_network")
            return fetch_url(url, timeout=self.timeout, max_bytes=MAX_CATALOG_BYTES, cafile=self.cafile)
        if url.lower().startswith("http://"):
            raise SoftwareError("plain HTTP is not allowed", "insecure_source")
        p = Path(url[7:] if url.lower().startswith("file:") else url)
        data = p.read_bytes()
        if len(data) > MAX_CATALOG_BYTES:
            raise SoftwareError("catalog too large", "too_large")
        return data

    def _network_gate(self):
        # ZH: 仅 HTTPS 源需要联网授权；本地文件源离线可用。 EN: Only HTTPS sources need network authorisation; local file sources work offline.
        if _is_remote(self.source) and not self.allow_network:
            return "no_network"
        if self.source.lower().startswith("http://"):
            return "insecure_source"
        return ""

    def check_async(self, *, manual=False, startup=False):
        """ZH: 异步检查目录；startup=True 表示 GUI 冷启动触发，每次绕过跨启动 24h 冷却（保留授权/源/信任门禁与同进程并发合并）；manual 始终绕过冷却；普通自动触发仍按 24h 限频。
        EN: Start an async catalog check; startup=True is the GUI cold-start trigger and bypasses the cross-start 24h cooldown every time (authorisation/source/trust gates and in-process coalescing remain); manual always bypasses the cooldown; ordinary automatic triggers keep the 24h throttle."""
        with self._lock:
            gate = self._network_gate()
            if gate:
                self.error = gate
                self.error_detail = ""
                return False
            if not self.source:
                self.error = "no_source"
                self.error_detail = self.source_reason
                return False
            if self.trust_error or not self.trust.get("keys"):
                self.error = "no_trust"
                self.error_detail = self.trust_error or "missing trusted software signing key"
                return False
            if self.checking:
                self.coalesced += 1
                return False
            now = self.now()
            # ZH: 本轮明确变更：已授权时每次正常冷启动都检查一次，取代旧跨启动 24h 限制；非启动自动触发保留 24h 冷却，手动/启动均不触发下载或弹窗。
            # EN: This round explicitly replaces the old cross-start 24h rule: every authorised cold start checks once; non-startup automatic triggers keep the 24h cooldown, while manual and startup triggers never download or open prompts by themselves.
            if not manual and not startup and self.last_attempt and now - self.last_attempt < CHECK_INTERVAL:
                return False
            self.last_trigger = "manual" if manual else ("startup" if startup else "auto")
            self.checking = True
            self.error = ""
            self.error_detail = ""
            self.last_attempt = now
            self._save_identity_state()
            gen = self._generation
            source, channel = self.source, self.channel
            try:
                self._thread = threading.Thread(target=self._worker, args=(gen, source, channel),
                                                name="SoftwareUpdateCheck", daemon=True)
                self._thread.start()
            except Exception:
                self.checking = False
                return False
            return True

    def _worker(self, gen, source, channel):
        try:
            data = self._default_fetch(source, source=source)
            if isinstance(data, bytes):
                env = json.loads(data.decode("utf-8"), object_pairs_hook=F._no_dup_keys)
            else:
                env = data
            payload = self._verify_payload(env, channel=channel)
            with self._lock:
                if gen != self._generation or self.source != source or self.channel != channel:
                    return
                seq = int(payload.get("sequence", 0) or 0)
                dg = _catalog_digest(payload)
                if self._max_seen_sequence and seq < self._max_seen_sequence:
                    raise SoftwareError("older catalog sequence than already verified/seen catalog", "catalog_rollback")
                if self._max_seen_sequence and seq == self._max_seen_sequence and self._max_seen_digest and dg != self._max_seen_digest:
                    raise SoftwareError("same sequence with different catalog content", "catalog_conflict")
                at = datetime.fromtimestamp(self.now(), tz=timezone.utc)
                expired_now = _utc(payload["expires_at"]) <= at
                if expired_now:
                    # ZH: 签名有效但已过期的更高序号只记录“已见”以维持序号防回退；不更新最后成功时间、不覆盖最后可用缓存、不推荐/下载。
                    # EN: A validly signed but expired higher sequence only records "seen" for anti-rollback; it never advances last-success, overwrites the last usable cache or offers a download.
                    if seq > self._max_seen_sequence:
                        self._max_seen_sequence = seq
                        self._max_seen_digest = dg
                    elif seq == self._max_seen_sequence and not self._max_seen_digest:
                        self._max_seen_digest = dg
                    self._expired_high = {"sequence": seq, "digest": dg, "expires_at": str(payload.get("expires_at", "")),
                                          "seen_at": self.now()}
                    self.error = ""
                    self.error_detail = "verified catalog sequence %s expired at %s" % (seq, payload.get("expires_at", ""))
                    self._save_identity_state()
                    return
                if seq > self._max_seen_sequence:
                    self._max_seen_sequence = seq
                    self._max_seen_digest = dg
                elif seq == self._max_seen_sequence and not self._max_seen_digest:
                    self._max_seen_digest = dg
                self.catalog = payload
                self._verified_envelope = env
                self.cached = False
                self.expired = False
                self._cache_sequence = seq
                self._expired_high = None
                self.last_success = self.now()
                self.error = ""
                self.error_detail = ""
                self._save_identity_state()
                try:
                    self._save_cache(env)
                except Exception:
                    pass
        except Exception as exc:
            with self._lock:
                if gen == self._generation and self.source == source and self.channel == channel:
                    self.error = getattr(exc, "code", "") or type(exc).__name__
                    self.error_detail = str(exc)
        finally:
            with self._lock:
                if gen == self._generation and self.source == source and self.channel == channel:
                    self.checking = False

    def wait_check(self, timeout=None):
        t = self._thread
        if t is not None:
            t.join(self.timeout if timeout is None else timeout)
        return not self.checking

    def official_source_for(self, channel=None):
        "ZH: 返回指定通道官方源条目的副本（不切换、不请求）。\n\nEN: Return a copy of the official-source entry for a channel (no switching, no request)."
        return dict(self._official_entry(channel))

    def _meta(self):
        entry = self._official_entry()
        return {"current_version": self.host_version, "channel": self.channel, "source": self.source,
                "custom_source": self.custom_source, "source_mode": self.source_mode,
                "source_origin": self.source_origin, "source_reason": self.source_reason,
                "source_launched": bool(self.source_launched),
                "official_planned_url": str(entry.get("planned_url") or ""),
                "cached": bool(self.cached), "expired": bool(self.expired or self._expired_high),
                "max_seen_sequence": int(self._max_seen_sequence or 0),
                "expired_high_sequence": int((self._expired_high or {}).get("sequence", 0) or 0),
                "expired_high_expires_at": str((self._expired_high or {}).get("expires_at", "") or ""),
                "last_success": self.last_success, "last_attempt": self.last_attempt,
                "allow_network": bool(self.allow_network), "trust_ready": bool(self.trust.get("keys")) and not self.trust_error,
                "trust_environment": str(self.trust.get("environment", "")), "trust_error": self.trust_error,
                "trust_key_count": len(self.trust.get("keys") or {})}

    def decision(self, installed_components=None):
        with self._lock:
            meta = self._meta()
            if self.checking:
                return dict(meta, state="checking", target=None)
            # ZH: 已持久记忆的过期高序号优先于未联网/旧缓存分支，避免重启后把旧缓存重新推荐为可下载；状态本身不代表授权绕过。
            # EN: A persisted expired higher sequence takes precedence over network-off/stale-cache branches, so a restart cannot turn the old cache back into an offered download; the state grants no network bypass.
            if self._expired_high and self.source:
                return dict(meta, state="expired_catalog", target=None, expired=True, reason="catalog_expired",
                            detail=self.error_detail or ("verified catalog sequence %s expired" % self._expired_high.get("sequence", "")),
                            seen_sequence=self._expired_high.get("sequence", 0))
            cached_decision = None
            if self.error in ("no_source", "no_network"):
                # ZH: “无配置/未授权联网”不是“已是最新版本”；仍给出上次检查时间与缓存决定。 EN: Missing source or unauthorised network is not up-to-date; still report last check and any cached decision.
                if self.catalog is not None:
                    cached_decision = evaluate(self.catalog, current_version=self.host_version, channel=self.channel,
                                               pinfo=self.platform_info, protocol=self.protocol, skipped=self.skip,
                                               installed_components=installed_components,
                                               now_utc=datetime.fromtimestamp(self.now(), tz=timezone.utc))
                    cached_decision["cached"] = True
                    cached_decision["expired"] = bool(self.expired)
                state = "no_source" if self.error == "no_source" else "network_disabled"
                reason = (self.source_reason or "no_source") if self.error == "no_source" else self.error
                return dict(meta, state=state, target=None, reason=reason, detail=self.error_detail, cached_decision=cached_decision)
            if self.error:
                if self.catalog is not None:
                    cached_decision = evaluate(self.catalog, current_version=self.host_version, channel=self.channel,
                                               pinfo=self.platform_info, protocol=self.protocol, skipped=self.skip,
                                               installed_components=installed_components,
                                               now_utc=datetime.fromtimestamp(self.now(), tz=timezone.utc))
                    cached_decision["cached"] = True
                    cached_decision["expired"] = bool(self.expired)
                return dict(meta, state="error", target=None, reason=self.error, detail=self.error_detail,
                            cached_decision=cached_decision)
            if not self.source:
                return dict(meta, state="no_source", target=None, reason=self.source_reason or "no_source")
            if self.source.lower().startswith("http://"):
                return dict(meta, state="error", target=None, reason="insecure_source")
            if _is_remote(self.source) and not self.allow_network and self.catalog is None:
                return dict(meta, state="network_disabled", target=None, reason="no_network")
            if self.trust_error or not self.trust.get("keys"):
                return dict(meta, state="error", target=None, reason="no_trust",
                            detail=self.trust_error or "missing trusted software signing key")
            if self.catalog is None:
                return dict(meta, state="not_checked", target=None)
            d = evaluate(self.catalog, current_version=self.host_version, channel=self.channel,
                         pinfo=self.platform_info, protocol=self.protocol, skipped=self.skip,
                         installed_components=installed_components,
                         now_utc=datetime.fromtimestamp(self.now(), tz=timezone.utc))
            d.update(meta)
            return d

    def skip_current(self):
        d = self.decision()
        if d.get("state") != "update_available":
            return False
        self.skip[self.channel] = d["target"]["version"]
        self._set("software_updates/skipped", json.dumps(self.skip))
        return True

    def restore_skipped(self):
        self.skip.pop(self.channel, None)
        self._set("software_updates/skipped", json.dumps(self.skip))
        return True

    def revalidated_catalog(self):
        """ZH: 供交接/安装前重新验签：用当前软件信任重新验证已验目录信封（内存与磁盘缓存交叉核对），要求目录仍属于当前源/通道、与当前目录一致且未过期，也未记录过期更高序号；返回已验证 payload，失败抛带 code 的 SoftwareError。
        EN: Re-verify before handoff/install: re-check the signature-verified catalog envelope against current software trust (cross-checking memory and disk cache), require it to belong to the current source/channel, match the current catalog and remain unexpired without a persisted expired higher sequence; return the verified payload or raise SoftwareError with a code."""
        with self._lock:
            if self.trust_error or not self.trust.get("keys"):
                raise SoftwareError("no trusted software signing key", "no_trust")
            if not self.source:
                raise SoftwareError("no update source", "no_source")
            if self.source.lower().startswith("http://"):
                raise SoftwareError("plain HTTP is not allowed", "insecure_source")
            env = self._verified_envelope
            cache_env = None
            if self.cache_dir is not None:
                p = self._identity_path()
                if p is not None and p.is_file():
                    try:
                        rec = json.loads(p.read_text(encoding="utf-8"))
                    except Exception as exc:
                        raise SoftwareError("cached catalog is not readable", "cache_invalid") from exc
                    if not isinstance(rec, dict) or rec.get("source") != self.source or rec.get("channel") != self.channel:
                        raise SoftwareError("cached catalog identity does not match current source/channel", "cache_identity_mismatch")
                    cache_env = rec.get("envelope")
            payload = None
            if env is not None:
                try:
                    payload = self._verify_payload(env, channel=self.channel)
                except Exception as exc:
                    raise SoftwareError("signed catalog re-verification failed", getattr(exc, "code", "") or "bad_signature") from exc
            if cache_env is not None:
                try:
                    cached_payload = self._verify_payload(cache_env, channel=self.channel)
                except Exception as exc:
                    raise SoftwareError("cached signed catalog re-verification failed", getattr(exc, "code", "") or "bad_signature") from exc
                if payload is None:
                    payload = cached_payload
                elif _catalog_digest(cached_payload) != _catalog_digest(payload):
                    raise SoftwareError("cached catalog differs from current verified catalog", "catalog_changed")
            if payload is None:
                raise SoftwareError("no verified catalog envelope is available", "no_catalog")
            if self.catalog is not None and _catalog_digest(payload) != _catalog_digest(self.catalog):
                raise SoftwareError("current catalog differs from re-verified catalog", "catalog_changed")
            if _utc(payload["expires_at"]) <= datetime.fromtimestamp(self.now(), tz=timezone.utc):
                raise SoftwareError("catalog expired", "catalog_expired")
            if self._expired_high:
                raise SoftwareError("a newer verified catalog sequence has expired", "catalog_expired")
            return payload

    def _stream_to_part(self, url, part, asset, *, progress=None, cancel=None, phase=None):
        # ZH: 兼容旧私有入口：委托给同一个流式实现，保留当前源/授权/超时/证书设置。
        # EN: Compatibility private entry point: delegate to the same streaming implementation with the current source/consent/timeout/certificate settings.
        return _download_stream(url, part, asset, source=self.source, fetcher=self.fetcher, allow_network=self.allow_network,
                                timeout=self.timeout, progress=progress, cancel=cancel, cafile=self.cafile, phase=phase)

    def download_asset(self, asset, target_dir, *, progress=None, cancel=None, phase=None):
        """ZH: 用户主动下载委托给无副作用公共函数；本服务只提供当前源/平台/网络授权参数，不持久化其他服务设置。
        EN: User-initiated download delegates to the side-effect-free shared function; this service only supplies its source/fetcher/network consent and never persists other services' settings."""
        return download_verified_asset(asset, target_dir, source=self.source, fetcher=self.fetcher,
                                       allow_network=self.allow_network, timeout=self.timeout,
                                       progress=progress, cancel=cancel, cafile=self.cafile, phase=phase)

