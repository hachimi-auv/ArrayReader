"""ZH: 独立软件更新服务：签名目录、通道/平台兼容、24h 限频、缓存、并发失效和下载校验。
EN: Independent software update service: signed catalog, channel/platform compatibility, 24h throttle, cache, stale-request invalidation and verified download.

ZH: 本模块不替换 updater.py 的模拟固件事务，不启动安装器，也不自动下载；所有网络访问都是只读 GET。
EN: This module never replaces the simulated firmware transaction in updater.py, never launches an installer and never downloads automatically; every network access is a read-only GET.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
import shutil
import sys
import threading
import time
import platform as _platform
from datetime import datetime, timezone
from pathlib import Path

from . import firmware as F
from .firmware_service import fetch_url
from .semver import parse_semver
from .version import APP_VERSION, PROTOCOL_VERSION

SOFTWARE_SCHEMA = 1
SOFTWARE_KIND = "software"
CHANNELS = ("stable", "beta")
CHECK_INTERVAL = 24 * 60 * 60
MAX_CATALOG_BYTES = 4_000_000
MAX_DOWNLOAD_BYTES = 512 * 1024 * 1024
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


def default_platform_info():
    """ZH: 默认使用当前操作系统/CPU 与源码或冻结形态；测试可显式提供平台参数。
    EN: Default to the current OS/CPU and source or frozen install form; tests may supply platform fields explicitly."""
    sysname = sys.platform
    osname = "Windows" if sysname.startswith("win") else ("macOS" if sysname == "darwin" else "Linux")
    arch = _platform.machine().lower()
    arch = "x64" if arch in ("amd64", "x86_64") else arch
    ver = _platform.release() if osname == "Windows" else _platform.version()
    return {"os": osname, "arch": arch, "os_version": ver, "install_form": "portable" if getattr(sys, "frozen", False) else "source"}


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


def _download_stream(url, part, asset, *, source="", fetcher=None, allow_network=False, timeout=5.0, progress=None, cancel=None):
    # ZH: 写随机临时文件并检查取消、大小与网络授权；失败由调用者清理。 EN: Write a random temporary file while checking cancel/size/network authorisation; the caller cleans up on failure.
    expected = int(asset.get("bytes", -1))
    resolved = resolve_asset_url(url, source)
    raw = None
    if fetcher is not None:
        raw = fetcher(resolved)
        if not isinstance(raw, (bytes, bytearray)):
            raise SoftwareError("asset fetcher must return bytes", "bad_asset")
        raw = bytes(raw)
    elif _is_remote(resolved):
        if not allow_network:
            raise SoftwareError("network access is not allowed", "no_network")
        try:
            raw = fetch_url(resolved, timeout=timeout, max_bytes=min(MAX_DOWNLOAD_BYTES, max(1, expected + 1)))
        except Exception as exc:
            if "too large" in str(exc).lower():
                raise SoftwareError("download size mismatch", "size_mismatch") from exc
            raise
    elif resolved.lower().startswith("http://"):
        raise SoftwareError("plain HTTP is not allowed", "insecure_source")
    with open(part, "wb") as f:
        written = 0
        if raw is not None:
            for i in range(0, len(raw), 65536):
                if cancel is not None and cancel.is_set():
                    raise SoftwareError("download cancelled", "cancelled")
                chunk = raw[i:i + 65536]
                written += len(chunk)
                if written > expected:
                    raise SoftwareError("download exceeds declared bytes", "size_mismatch")
                f.write(chunk)
                if progress:
                    progress(written, expected)
        else:
            p = Path(resolved[7:] if resolved.lower().startswith("file:") else resolved)
            with open(p, "rb") as sf:
                while True:
                    if cancel is not None and cancel.is_set():
                        raise SoftwareError("download cancelled", "cancelled")
                    chunk = sf.read(65536)
                    if not chunk:
                        break
                    written += len(chunk)
                    if written > expected:
                        raise SoftwareError("download exceeds declared bytes", "size_mismatch")
                    f.write(chunk)
                    if progress:
                        progress(written, expected)
    if cancel is not None and cancel.is_set():
        raise SoftwareError("download cancelled", "cancelled")
    if written != expected:
        raise SoftwareError("download size mismatch", "size_mismatch")


def download_verified_asset(asset, target_dir, *, source="", fetcher=None, allow_network=False, timeout=5.0, progress=None, cancel=None):
    """ZH: 无副作用公共下载器：磁盘/sha/大小校验、随机临时文件、原子替换、失败清理；不读写任何 QSettings 或服务通道/跳过状态。
    EN: Side-effect-free shared downloader: disk/sha/size validation, random temporary file, atomic replace and failure cleanup; it never reads or writes QSettings or service channel/skip state."""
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
            if final.stat().st_size == expected and F.sha256_file(final).lower() == sha:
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
    part = dest_dir / (fn + ".part-" + secrets.token_hex(6))
    renamed = False
    try:
        _download_stream(asset.get("url", ""), part, asset, source=source, fetcher=fetcher, allow_network=allow_network,
                         timeout=timeout, progress=progress, cancel=cancel)
        actual = F.sha256_file(part).lower()
        if actual != sha:
            raise SoftwareError("download sha256 mismatch", "sha256_mismatch")
        if part.stat().st_size != expected:
            raise SoftwareError("download size mismatch", "size_mismatch")
        os.replace(part, final)
        renamed = True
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
                 protocol=None, now_fn=None, timeout=5.0, source=None, allow_network=None, channel=None):
        self.settings = settings
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.host_version = host_version or APP_VERSION
        self.protocol = protocol or PROTOCOL_VERSION
        self.platform_info = platform_info or default_platform_info()
        self.trust = trust or {"environment": "test", "keys": {}}
        self.fetcher = fetcher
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
        self.source = ""
        self._restore()
        if source is not None or allow_network is not None or channel is not None:
            self.configure(source=source, allow_network=allow_network, channel=channel, persist=False)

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
        try:
            raw = str(self._get(self._state_key(), "") or "")
            if raw:
                obj = json.loads(raw)
                self.last_attempt = float(obj.get("last_attempt", 0) or 0)
                self.last_success = float(obj.get("last_success", 0) or 0)
            elif fallback_attempt or fallback_success:
                self.last_attempt, self.last_success = fallback_attempt, fallback_success
        except Exception:
            self.last_attempt, self.last_success = fallback_attempt, fallback_success

    def _save_identity_state(self):
        self._set(self._state_key(), json.dumps({"last_attempt": self.last_attempt, "last_success": self.last_success}))

    def _restore(self):
        ch = str(self._get("software_updates/channel", "stable") or "stable")
        self.channel = ch if ch in CHANNELS else "stable"
        self.allow_network = str(self._get("software_updates/allow_network", "0")).lower() in ("1", "true", "yes")
        self.source = str(self._get("software_updates/source", "") or "")
        try:
            self.skip = json.loads(str(self._get("software_updates/skipped", "{}") or "{}"))
            if not isinstance(self.skip, dict):
                self.skip = {}
        except Exception:
            self.skip = {}
        self._load_identity_state()
        self._load_cache()

    def configure(self, *, channel=None, allow_network=None, source=None, persist=True):
        """ZH: 切换通道/源或撤销联网时递增 generation，丢弃进行中与已缓存的旧结果。
        EN: Changing channel/source or revoking network access increments generation and discards in-flight and cached old results."""
        with self._lock:
            old_identity = (self.source, self.channel)
            changed = False
            if channel is not None and channel in CHANNELS and channel != self.channel:
                self.channel = channel
                changed = True
                if persist:
                    self._set("software_updates/channel", channel)
            if allow_network is not None and bool(allow_network) != self.allow_network:
                self.allow_network = bool(allow_network)
                changed = True
                if persist:
                    self._set("software_updates/allow_network", "1" if self.allow_network else "0")
            if source is not None and (source or "") != self.source:
                self.source = source or ""
                changed = True
                if persist:
                    self._set("software_updates/source", self.source)
            if changed and old_identity != (self.source, self.channel):
                self._generation += 1
                self.checking = False
                self.error = ""
                self.error_detail = ""
                self.catalog = None
                self.cached = False
                self.expired = False
                self._load_identity_state()
                self._load_cache()
            elif changed:
                self._generation += 1
                self.checking = False
                self.error = ""
                self.error_detail = ""
                self.catalog = None
                self.cached = False
                self.expired = False
                self._load_cache()

    def _identity_path(self):
        if self.cache_dir is None:
            return None
        return self.cache_dir / ("software_" + _identity_hash(self.source, self.channel) + ".json")

    def _verify_payload(self, env, channel=None):
        _payload_bytes, payload = verify_software_envelope(env, self.trust)
        return validate_software_catalog(payload, expected_channel=channel or self.channel)

    def _load_cache(self):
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
            self.cached = True
            self.expired = _utc(payload["expires_at"]) <= datetime.now(timezone.utc)
            if rec.get("fetched_at"):
                self.last_success = max(self.last_success, float(rec["fetched_at"]))
            self._cache_sequence = int(payload.get("sequence", 0))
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
            return fetch_url(url, timeout=self.timeout, max_bytes=MAX_CATALOG_BYTES)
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

    def check_async(self, *, manual=False):
        with self._lock:
            gate = self._network_gate()
            if gate:
                self.error = gate
                self.error_detail = ""
                return False
            if not self.source:
                self.error = "no_source"
                return False
            if not self.trust.get("keys"):
                self.error = "no_trust"
                return False
            if self.checking:
                self.coalesced += 1
                return False
            now = self.now()
            if not manual and self.last_attempt and now - self.last_attempt < CHECK_INTERVAL:
                return False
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
                old = self.catalog
                if isinstance(old, dict) and int(old.get("sequence", 0) or 0) > int(payload.get("sequence", 0) or 0):
                    raise SoftwareError("older catalog sequence than already verified cache", "catalog_rollback")
                if isinstance(old, dict) and int(old.get("sequence", 0) or 0) == int(payload.get("sequence", 0) or 0):
                    if old != payload:
                        raise SoftwareError("same sequence with different catalog content", "catalog_conflict")
                self.catalog = payload
                self.cached = False
                self.expired = _utc(payload["expires_at"]) <= datetime.fromtimestamp(self.now(), tz=timezone.utc)
                self._cache_sequence = int(payload.get("sequence", 0))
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

    def _meta(self):
        return {"current_version": self.host_version, "channel": self.channel, "source": self.source,
                "cached": bool(self.cached), "expired": bool(self.expired),
                "last_success": self.last_success, "last_attempt": self.last_attempt,
                "allow_network": bool(self.allow_network)}

    def decision(self, installed_components=None):
        with self._lock:
            meta = self._meta()
            if self.checking:
                return dict(meta, state="checking", target=None)
            cached_decision = None
            if self.error in ("no_source", "no_network"):
                # ZH: “无配置/未授权联网”不是“已是最新版本”；仍给出上次检查时间与缓存决定。 EN: Missing source or unauthorised network is not up-to-date; still report last check and any cached decision.
                if self.catalog is not None:
                    cached_decision = evaluate(self.catalog, current_version=self.host_version, channel=self.channel,
                                               pinfo=self.platform_info, protocol=self.protocol, skipped=self.skip,
                                               installed_components=installed_components)
                    cached_decision["cached"] = True
                    cached_decision["expired"] = bool(self.expired)
                state = "no_source" if self.error == "no_source" else "network_disabled"
                return dict(meta, state=state, target=None, reason=self.error, cached_decision=cached_decision)
            if self.error:
                if self.catalog is not None:
                    cached_decision = evaluate(self.catalog, current_version=self.host_version, channel=self.channel,
                                               pinfo=self.platform_info, protocol=self.protocol, skipped=self.skip,
                                               installed_components=installed_components)
                    cached_decision["cached"] = True
                    cached_decision["expired"] = bool(self.expired)
                return dict(meta, state="error", target=None, reason=self.error, detail=self.error_detail,
                            cached_decision=cached_decision)
            if not self.source:
                return dict(meta, state="no_source", target=None)
            if _is_remote(self.source) and not self.allow_network and self.catalog is None:
                return dict(meta, state="network_disabled", target=None, reason="no_network")
            if self.source.lower().startswith("http://"):
                return dict(meta, state="error", target=None, reason="insecure_source")
            if self.catalog is None:
                return dict(meta, state="not_checked", target=None)
            d = evaluate(self.catalog, current_version=self.host_version, channel=self.channel,
                         pinfo=self.platform_info, protocol=self.protocol, skipped=self.skip,
                         installed_components=installed_components)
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

    def _stream_to_part(self, url, part, asset, *, progress=None, cancel=None):
        # ZH: 写入随机临时文件并逐步检查取消/大小/可用空间；失败由调用者清理。 EN: Write a random temporary file while checking cancel/size/free space; the caller cleans up on failure.
        expected = int(asset.get("bytes", -1))
        raw = None
        src_path = None
        if self.fetcher is None and not _is_remote(url) and not url.lower().startswith("file:"):
            src_path = Path(url)
        if self.fetcher is not None:
            raw = self.fetcher(url)
            if not isinstance(raw, (bytes, bytearray)):
                raise SoftwareError("asset fetcher must return bytes", "bad_asset")
            raw = bytes(raw)
        elif _is_remote(url):
            raw = self._default_fetch(url, allow_network=self.allow_network)
        with open(part, "wb") as f:
            written = 0
            if raw is not None:
                for i in range(0, len(raw), 65536):
                    if cancel is not None and cancel.is_set():
                        raise SoftwareError("download cancelled", "cancelled")
                    chunk = raw[i:i + 65536]
                    written += len(chunk)
                    if written > expected:
                        raise SoftwareError("download exceeds declared bytes", "size_mismatch")
                    f.write(chunk)
                    if progress:
                        progress(written, expected)
            else:
                p = src_path if src_path is not None else Path(url[7:] if url.lower().startswith("file:") else url)
                with open(p, "rb") as sf:
                    while True:
                        if cancel is not None and cancel.is_set():
                            raise SoftwareError("download cancelled", "cancelled")
                        chunk = sf.read(65536)
                        if not chunk:
                            break
                        written += len(chunk)
                        if written > expected:
                            raise SoftwareError("download exceeds declared bytes", "size_mismatch")
                        f.write(chunk)
                        if progress:
                            progress(written, expected)
        if cancel is not None and cancel.is_set():
            raise SoftwareError("download cancelled", "cancelled")
        if written != expected:
            raise SoftwareError("download size mismatch", "size_mismatch")

    def download_asset(self, asset, target_dir, *, progress=None, cancel=None):
        """ZH: 用户主动下载委托给无副作用公共函数；本服务只提供当前源/平台/网络授权参数，不持久化其他服务设置。
        EN: User-initiated download delegates to the side-effect-free shared function; this service only supplies its source/fetcher/network consent and never persists other services' settings."""
        return download_verified_asset(asset, target_dir, source=self.source, fetcher=self.fetcher,
                                       allow_network=self.allow_network, timeout=self.timeout,
                                       progress=progress, cancel=cancel)
