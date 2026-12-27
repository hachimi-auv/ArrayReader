"""ZH: 板卡支持包（.arboard）校验、安装、回退/禁用、运行锁与设备匹配。
EN: Board support package (.arboard) verification, installation, rollback/disable, runtime locks and device matching.

ZH: 包是纯数据 ZIP：签名清单、板卡、方案、配置、映射、图片和双语手册；不会执行脚本/表达式，不联网加载说明资源。
EN: Packages are pure-data ZIPs of a signed manifest, board, schemes, profiles, wiring, images and bilingual manuals; no script/expression is evaluated and manuals never auto-load remote resources.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import threading
import time
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from . import firmware as F
from .builtin_catalog import load_builtin
from .semver import parse_semver
from .version import APP_VERSION, PROTOCOL_VERSION

COMPONENT_SCHEMA = 1
PACKAGE_TYPE = "board_component"
MAX_ARCHIVE_BYTES = 40 * 1024 * 1024
MAX_TOTAL_BYTES = 32 * 1024 * 1024
MAX_FILE_BYTES = 8 * 1024 * 1024
MAX_FILES = 200
MAX_MANIFEST_BYTES = 512 * 1024
ALLOWED_SUFFIXES = (".json", ".md", ".png", ".jpg", ".jpeg", ".webp")
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp")
SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
BAD_PAYLOAD_KEYS = ("$eval", "__proto__", "expression", "script", "eval", "exec")


class ComponentError(ValueError):
    """ZH: 组件错误（code 供界面与测试稳定判断）。 EN: Component error with a stable code for UI and tests."""

    def __init__(self, message: str, code: str = "bad_component"):
        super().__init__(message)
        self.code = code


def _need(cond, msg, code="bad_component"):
    if not cond:
        raise ComponentError(msg, code)


def trust_fingerprint(trust):
    """ZH: 计算信任配置指纹，用于隔离测试与生产等不同用途的撤回知识。
    EN: Fingerprint a trust configuration so revocation knowledge stays isolated by purpose (for example test keys versus production keys)."""
    t = trust or {}
    keys = {}
    for k, v in sorted((t.get("keys") or {}).items()):
        keys[str(k)] = v.hex() if isinstance(v, (bytes, bytearray)) else str(v)
    data = {"environment": str(t.get("environment") or "production"), "keys": keys}
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def _json_bytes(data: bytes, what: str):
    try:
        return json.loads(data.decode("utf-8"), object_pairs_hook=F._no_dup_keys)
    except ComponentError:
        raise
    except Exception as exc:
        raise ComponentError(what + " is not valid UTF-8 JSON", "bad_json") from exc


def _safe_rel(name) -> str:
    # ZH: 拒绝绝对路径、盘符、反斜杠、ADS 冒号、上级目录、隐藏文件、尾点/空格与控制字符。
    # EN: Reject absolute paths, drive letters, backslashes, ADS colons, parent segments, hidden names, trailing dot/space and control characters.
    _need(isinstance(name, str) and 1 <= len(name) <= 160, "unsafe archive path", "unsafe_path")
    _need("\\" not in name and ":" not in name and "\x00" not in name, "unsafe archive path", "unsafe_path")
    _need(not name.startswith("/") and not re.match(r"^[A-Za-z]:", name), "absolute archive path", "unsafe_path")
    _need(all(ord(ch) >= 32 for ch in name), "control character in path", "unsafe_path")
    parts = name.split("/")
    _need(1 <= len(parts) <= 4, "archive path depth limit", "unsafe_path")
    for part in parts:
        _need(part and part not in (".", "..") and not part.startswith("."), "unsafe path segment", "unsafe_path")
        _need(not part.endswith((".", " ")) and part == part.strip(), "unsafe path segment ending", "unsafe_path")
        _need(len(part) <= 64, "path segment too long", "unsafe_path")
    return name


def _check_suffix(name, suffixes=ALLOWED_SUFFIXES):
    low = name.lower()
    _need(any(low.endswith(s) for s in suffixes), "file type not allowed in a board package: " + name, "disallowed_file_type")
    return name


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _host_ok(host_version):
    return parse_semver(host_version) is not None


def _protocol_tuple(text):
    s = str(text or "").strip().lower()
    if "draft" in s or "pre" in s or "alpha" in s or "beta" in s or "rc" in s:
        return None
    m = re.match(r"^(\d+)\.(\d+)(?:\.(\d+))?$", s)
    if not m:
        return None
    return (int(m.group(1)), int(m.group(2)))


def _protocol_compatible(board_protocol, host_protocol) -> bool:
    # ZH: 外部组件只能声明与主机已发布协议相同的版本；草案/更高版本须随软件更新。
    # EN: External components may only declare the host's released protocol; drafts or higher versions need a software update.
    a = _protocol_tuple(board_protocol)
    b = _protocol_tuple(host_protocol)
    return a is not None and b is not None and a == b


def _range_contains(proto_range, host_protocol) -> bool:
    if proto_range is None:
        return True
    try:
        if isinstance(proto_range, dict):
            lo = proto_range.get("min", proto_range.get("max"))
            hi = proto_range.get("max", proto_range.get("min"))
        elif isinstance(proto_range, (list, tuple)) and len(proto_range) == 2:
            lo, hi = proto_range
        elif isinstance(proto_range, str) and "-" in proto_range:
            lo, hi = proto_range.split("-", 1)
        else:
            lo = hi = proto_range
        a, b, c = _protocol_tuple(lo), _protocol_tuple(hi), _protocol_tuple(host_protocol)
        return a is not None and b is not None and c is not None and a <= c <= b
    except Exception:
        return False


def _geometry_pair(value):
    if value is None:
        return None
    if isinstance(value, (list, tuple)) and len(value) == 2:
        try:
            r, c = int(value[0]), int(value[1])
        except Exception:
            return None
        return (r, c) if r > 0 and c > 0 else None
    if isinstance(value, dict):
        r, c = value.get("rows"), value.get("cols")
        if type(r) is int and type(c) is int and r > 0 and c > 0:
            return (r, c)
    return None


def _no_bad_keys(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            _need(isinstance(k, str) and k not in BAD_PAYLOAD_KEYS and not k.startswith("$"), "expression-like key is forbidden: " + str(k), "expression_forbidden")
            _need(not (isinstance(v, str) and v.lstrip().startswith("=")), "expression-like value is forbidden", "expression_forbidden")
            _no_bad_keys(v)
    elif isinstance(obj, list):
        for v in obj:
            _no_bad_keys(v)


def validate_component_payload(payload, *, host_version=APP_VERSION, host_protocol=PROTOCOL_VERSION,
                               allow_beta=False, allow_test=False, check_host=True, check_permissions=True):
    """ZH: 校验清单载荷结构与主机/协议兼容；返回纯数据文件清单。
    EN: Validate manifest payload structure and host/protocol compatibility; return the pure-data file list."""
    _need(isinstance(payload, dict), "package payload must be an object", "bad_payload")
    _need(payload.get("schema") == COMPONENT_SCHEMA, "unsupported component schema", "bad_schema")
    _need(payload.get("package_type") == PACKAGE_TYPE, "package_type must be board_component", "bad_payload")
    pid = payload.get("id")
    _need(isinstance(pid, str) and SAFE_ID.fullmatch(pid), "component id unsafe", "bad_id")
    version = payload.get("version")
    _need(isinstance(version, str) and parse_semver(version) is not None, "component version invalid", "bad_version")
    channel = payload.get("channel")
    _need(channel in ("stable", "beta", "test"), "component channel invalid", "bad_channel")
    if check_permissions:
        _need(not (channel == "test" and not allow_test), "test component requires explicit permission", "channel_not_allowed")
        _need(not (channel == "beta" and not (allow_beta or allow_test)), "beta component requires explicit permission", "channel_not_allowed")
    _need(payload.get("status") == "published", "only published board packages are installable", "bad_status")
    notes = payload.get("notes")
    _need(isinstance(notes, dict) and isinstance(notes.get("zh-CN"), str) and notes["zh-CN"].strip()
          and isinstance(notes.get("en-US"), str) and notes["en-US"].strip(),
          "bilingual package notes are required", "missing_notes")
    comp = payload.get("compatibility", {})
    _need(isinstance(comp, dict), "compatibility must be an object", "bad_compatibility")
    host_min = comp.get("host_min", payload.get("host_min", "1.0.0"))
    host_max = comp.get("host_max", payload.get("host_max"))
    _need(isinstance(host_min, str) and parse_semver(host_min) is not None, "host_min invalid", "bad_compatibility")
    if host_max is not None:
        _need(isinstance(host_max, str) and parse_semver(host_max) is not None, "host_max invalid", "bad_compatibility")
    if check_host:
        hv = parse_semver(host_version)
        _need(hv is not None, "host version invalid", "bad_compatibility")
        _need(hv >= parse_semver(host_min), "package requires a newer host", "host_incompatible")
        if host_max is not None:
            _need(hv <= parse_semver(host_max), "package does not support this host", "host_incompatible")
    proto_range = comp.get("protocol_range")
    if proto_range is None and (comp.get("protocol_min") or comp.get("protocol_max")):
        proto_range = [comp.get("protocol_min") or comp.get("protocol_max"), comp.get("protocol_max") or comp.get("protocol_min")]
    if check_host:
        _need(_range_contains(proto_range, host_protocol), "package protocol range excludes this host", "protocol_incompatible")
    # ZH: 固件上下限统一按闭区间解析；最高版本可缺省或为 null，非法值与倒置顺序仍拒绝。
    # EN: Firmware bounds share one inclusive parser; the upper bound may be absent or null while invalid values and reversed order are rejected.
    _fw_min, _fw_max, _fw_ok = firmware_version_bounds(comp)
    _need(_fw_ok, "firmware range invalid", "bad_compatibility")
    files = payload.get("files")
    _need(isinstance(files, list) and files, "files list missing", "bad_files")
    _need(len(files) <= MAX_FILES, "too many files", "too_large")
    seen = set()
    total = 0
    for f in files:
        _need(isinstance(f, dict), "file entry must be an object", "bad_files")
        name = _safe_rel(f.get("name"))
        _need(name != "manifest.json", "manifest.json must not be listed as a payload file", "bad_files")
        _check_suffix(name)
        folded = name.casefold()
        _need(folded not in seen, "duplicate or case-colliding file: " + name, "duplicate_file")
        seen.add(folded)
        size = f.get("size")
        _need(type(size) is int and 0 < size <= MAX_FILE_BYTES, "file size invalid", "too_large")
        total += size
        _need(total <= MAX_TOTAL_BYTES, "archive expands beyond limit", "too_large")
        sha = f.get("sha256")
        _need(isinstance(sha, str) and re.fullmatch(r"[0-9a-fA-F]{64}", sha), "file sha256 invalid", "bad_sha")
    entry = payload.get("entry")
    _need(isinstance(entry, dict), "entry missing", "bad_entry")
    board_path = entry.get("board")
    _need(isinstance(board_path, str) and board_path.endswith(".json"), "entry.board required", "bad_entry")
    refs = {board_path: "json"}
    for key in ("schemes", "profiles", "wiring"):
        arr = entry.get(key, [])
        _need(isinstance(arr, list), "entry.%s must be a list" % key, "bad_entry")
        for p in arr:
            _need(isinstance(p, str) and p.endswith(".json"), "entry.%s must reference JSON files" % key, "bad_entry")
            _need(p not in refs, "duplicate entry reference: " + p, "bad_entry")
            refs[p] = "json"
    arr = entry.get("images", [])
    _need(isinstance(arr, list), "entry.images must be a list", "bad_entry")
    for p in arr:
        _need(isinstance(p, str) and Path(p).suffix.lower() in IMAGE_SUFFIXES, "entry.images must reference pure images", "bad_entry")
        _need(p not in refs, "duplicate entry reference: " + p, "bad_entry")
        refs[p] = "image"
    manuals = entry.get("manuals")
    _need(isinstance(manuals, dict) and isinstance(manuals.get("zh-CN"), str) and isinstance(manuals.get("en-US"), str),
          "bilingual manuals (zh-CN, en-US) required", "missing_manual")
    for key, p in manuals.items():
        _need(isinstance(p, str) and p.endswith(".md"), "manual must be markdown: " + str(p), "bad_entry")
        _need(p not in refs, "duplicate entry reference: " + p, "bad_entry")
        refs[p] = "manual"
    by_name = {f["name"]: f for f in files}
    _need(set(refs) == set(by_name), "package files must be exactly those referenced by entry", "unreferenced_file")
    return files


def _build_context(payload, envelope, manifest_bytes, file_bytes, *, host_version, host_protocol, check_host=True,
                   builtin_schemes=None):
    # ZH: 从已校验字节构建解析后的板卡/方案/配置/手册上下文；任何引用、身份或几何不一致均拒绝。
    # EN: Build the resolved board/scheme/profile/manual context from verified bytes; any reference, identity or geometry mismatch is rejected.
    files = {f["name"]: f for f in payload["files"]}
    entry = payload["entry"]
    for name, meta in files.items():
        data = file_bytes.get(name)
        _need(data is not None, "missing file: " + name, "missing_file")
        _need(len(data) == meta["size"] and _sha(data) == meta["sha256"].lower(), "size/hash mismatch: " + name, "hash_mismatch")
    _need(len(set(file_bytes) - set(files)) == 0, "unexpected archive files", "unreferenced_file")
    board = _json_bytes(file_bytes[entry["board"]], "board.json")
    _need(isinstance(board, dict), "board.json must be an object", "bad_board")
    _no_bad_keys(board)
    bid = board.get("board_id")
    rev = board.get("revision")
    _need(isinstance(bid, str) and SAFE_ID.fullmatch(bid), "board_id unsafe", "bad_board")
    _need(isinstance(rev, str) and 1 <= len(rev) <= 64 and SAFE_ID.fullmatch(rev), "revision unsafe", "bad_board")
    model = board.get("model")
    _need(type(model) is int and 0 <= model <= 65535, "board model code invalid", "bad_board")
    status = board.get("status")
    _need(isinstance(status, str) and status.strip(), "board status required", "bad_board")
    _need(board.get("hardware_writes", False) is False, "external board packages cannot enable hardware writes", "hardware_writes_forbidden")
    protocol = board.get("protocol")
    _need(isinstance(protocol, str) and protocol, "board protocol required", "bad_board")
    if check_host:
        _need(_protocol_compatible(protocol, host_protocol), "board protocol is not supported by this host", "protocol_incompatible")
    geom = _geometry_pair(board.get("geometry"))
    _need("geometry" in board and (board.get("geometry") is None or geom is not None), "board geometry invalid", "bad_board")
    map_ids = board.get("map_ids")
    _need(isinstance(map_ids, list) and map_ids and all(type(m) is int for m in map_ids), "board map_ids required", "bad_board")
    directions = board.get("directions")
    _need(isinstance(directions, list) and directions and all(isinstance(d, str) and d for d in directions), "board directions required", "bad_board")
    ports = board.get("ports")
    _need(ports is None or (type(ports) is int and ports >= 0), "board ports invalid", "bad_board")
    board_schemes = board.get("schemes")
    _need(isinstance(board_schemes, list) and board_schemes and all(isinstance(s, str) and s for s in board_schemes), "board schemes required", "bad_board")
    schemes = []
    scheme_map = {}
    for p in entry.get("schemes", []):
        s = _json_bytes(file_bytes[p], p)
        _need(isinstance(s, dict), "scheme must be an object", "bad_scheme")
        _no_bad_keys(s)
        sid, sver = s.get("scheme_id"), s.get("version")
        _need(isinstance(sid, str) and sid and type(sver) is int, "scheme identity invalid", "bad_scheme")
        _need(isinstance(s.get("status"), str) and s["status"].lower() not in ("draft", "template", "unsupported"), "draft/template scheme is not a supported component scheme", "bad_scheme")
        _need(isinstance(s.get("label"), str) and s["label"].strip() and isinstance(s.get("output"), str) and s["output"], "scheme label/output required", "bad_scheme")
        _need((sid, sver) not in scheme_map, "duplicate scheme identity: %s %s" % (sid, sver), "bug_duplicate_scheme")
        s2 = dict(s); s2["_source"] = "external"
        schemes.append(s2)
        scheme_map[(sid, sver)] = s2
    base_schemes = dict(builtin_schemes or {})
    for sid in board_schemes:
        _need(any(k[0] == sid for k in scheme_map) or any(k[0] == sid for k in base_schemes), "board references an unknown scheme: " + sid, "bad_scheme")
    profiles = []
    for p in entry.get("profiles", []):
        pr = _json_bytes(file_bytes[p], p)
        _need(isinstance(pr, dict), "profile must be an object", "bad_profile")
        _no_bad_keys(pr)
        _need(isinstance(pr.get("id"), str) and SAFE_ID.fullmatch(pr["id"]), "profile id unsafe", "bad_profile")
        _need(pr.get("board_id") == bid and pr.get("revision") == rev, "profile identity does not match board_id/revision", "identity_mismatch")
        _need(pr.get("scheme_id") in board_schemes, "profile scheme is not declared by the board", "scheme_mismatch")
        _need(type(pr.get("scheme_version")) is int, "profile scheme_version invalid", "bad_profile")
        _need((pr.get("scheme_id"), pr.get("scheme_version")) in scheme_map or (pr.get("scheme_id"), pr.get("scheme_version")) in base_schemes,
              "profile references an unknown scheme version", "scheme_mismatch")
        rows, cols = pr.get("rows"), pr.get("cols")
        _need(type(rows) is int and type(cols) is int and rows > 0 and cols > 0, "profile geometry invalid", "bad_profile")
        _need(geom is None or (rows, cols) == geom, "profile geometry does not match board geometry", "geometry_mismatch")
        _need(pr.get("map_id") in map_ids, "profile map_id is not declared by the board", "map_mismatch")
        _need(type(pr.get("profile_rev")) is int and pr["profile_rev"] >= 1, "profile_rev invalid", "bad_profile")
        _need(isinstance(pr.get("wiring"), str) and pr["wiring"], "profile wiring required", "bad_profile")
        p2 = dict(pr); p2["_source"] = "external"
        profiles.append(p2)
    _need(profiles, "board package must provide at least one profile", "no_profiles")
    wiring = []
    for p in entry.get("wiring", []):
        w = _json_bytes(file_bytes[p], p)
        _need(isinstance(w, dict), "wiring map must be an object", "bad_wiring")
        _no_bad_keys(w)
        w2 = dict(w); w2["_file"] = p; w2["_source"] = "external"
        wiring.append(w2)
    manuals = {}
    for lang in ("zh-CN", "en-US"):
        raw = file_bytes[entry["manuals"][lang]]
        try:
            text = raw.decode("utf-8")
        except Exception as exc:
            raise ComponentError("manual must be UTF-8", "bad_manual") from exc
        _need(text.strip(), "manual must not be empty", "bad_manual")
        manuals[lang] = text
    for lang, raw in file_bytes.items():
        if lang.endswith(".md") and lang not in entry["manuals"].values():
            pass
    return {"payload": payload, "envelope": envelope, "manifest_bytes": manifest_bytes, "board": board,
            "board_id": bid, "revision": rev, "version": payload["version"], "package_id": payload["id"],
            "channel": payload["channel"], "schemes": schemes, "schemes_by_key": scheme_map, "profiles": profiles,
            "wiring": wiring, "manuals": manuals, "images": list(entry.get("images", [])),
            "compatibility": payload.get("compatibility", {}), "archive_sha256": ""}


def validate_component_archive_bytes(blob: bytes, *, trust: dict, host_version=APP_VERSION, host_protocol=PROTOCOL_VERSION,
                                     allow_beta=False, allow_test=False, builtin_schemes=None):
    """ZH: 在线与离线共用的完整校验管线：ZIP 结构→签名清单→文件摘要→板卡/方案/配置/手册；返回已解析上下文。
    EN: The single validation pipeline shared by online and offline installs: ZIP structure, signed manifest, per-file digests, board/schemes/profiles/manuals; returns the parsed context."""
    _need(isinstance(blob, (bytes, bytearray)) and len(blob) <= MAX_ARCHIVE_BYTES, "archive too large or empty", "too_large")
    try:
        zf = zipfile.ZipFile(io.BytesIO(blob))
    except Exception as exc:
        raise ComponentError("not a valid .arboard ZIP archive", "bad_zip") from exc
    with zf:
        infos = zf.infolist()
        _need(len(infos) <= MAX_FILES + 1, "too many archive entries", "too_large")
        names = []
        total = 0
        for info in infos:
            name = _safe_rel(info.filename)
            _need(not info.is_dir(), "directory entries are not allowed: " + name, "unsafe_path")
            mode = (info.external_attr >> 16) & 0o170000
            _need(mode not in (0o120000, 0o140000, 0o020000, 0o060000, 0o040000, 0o010000), "links/special files are forbidden: " + name, "link_forbidden")
            _need(not (info.flag_bits & 0x1), "encrypted entries are forbidden", "encrypted")
            _need(info.file_size <= MAX_FILE_BYTES, "file too large: " + name, "too_large")
            if info.file_size > 1024 * 1024 and info.compress_size > 0 and info.file_size / info.compress_size > 200:
                raise ComponentError("suspicious compression ratio: " + name, "too_large")
            total += info.file_size
            _need(total <= MAX_TOTAL_BYTES, "archive expands beyond limit", "too_large")
            names.append(name)
        folded = [n.casefold() for n in names]
        _need(len(set(folded)) == len(folded), "duplicate or case-colliding archive entries", "duplicate_file")
        _need("manifest.json" in names, "manifest.json missing", "no_manifest")
        _check_suffix("manifest.json")
        manifest_bytes = zf.read("manifest.json")
        _need(len(manifest_bytes) <= MAX_MANIFEST_BYTES, "manifest too large", "too_large")
        env = _json_bytes(manifest_bytes, "manifest.json")
        _need(isinstance(env, dict) and env.get("kind") == "package", "manifest must be a signed package envelope", "bad_manifest")
        try:
            _payload_bytes, payload = F.verify_envelope(env, trust)
        except F.TrustError as exc:
            raise ComponentError("manifest signature/trust rejected: " + str(exc), getattr(exc, "code", "trust_error")) from exc
        _need(isinstance(payload, dict), "payload must be an object", "bad_payload")
        files = validate_component_payload(payload, host_version=host_version, host_protocol=host_protocol,
                                           allow_beta=allow_beta, allow_test=allow_test, check_host=True, check_permissions=True)
        actual = set(n for n in names if n != "manifest.json")
        _need(set(f["name"] for f in files) == actual, "archive entries do not match manifest file list", "file_list_mismatch")
        file_bytes = {}
        for f in files:
            data = zf.read(f["name"])
            _need(len(data) == f["size"] and _sha(data) == f["sha256"].lower(), "size/hash mismatch: " + f["name"], "hash_mismatch")
            file_bytes[f["name"]] = data
    ctx = _build_context(payload, env, manifest_bytes, file_bytes, host_version=host_version, host_protocol=host_protocol,
                         check_host=True, builtin_schemes=builtin_schemes)
    ctx["archive_sha256"] = _sha(bytes(blob))
    return ctx


def load_component_dir(directory, *, trust: dict, host_version=APP_VERSION, host_protocol=PROTOCOL_VERSION,
                       builtin_schemes=None, check_permissions=False, allow_beta=True, allow_test=True):
    """ZH: 重新验证已安装目录（不信任缓存字节）；损坏、缺文件、多文件、签名或摘要错误都会被拒绝。
    EN: Re-verify an installed directory without trusting cached bytes; corruption, missing/extra files, signature or digest errors are rejected."""
    d = Path(directory)
    _need(d.is_dir() and not d.is_symlink(), "component directory is missing", "missing_dir")
    manifest_path = d / "manifest.json"
    _need(manifest_path.is_file() and not manifest_path.is_symlink(), "manifest.json missing in installed component", "no_manifest")
    manifest_bytes = manifest_path.read_bytes()
    _need(len(manifest_bytes) <= MAX_MANIFEST_BYTES, "manifest too large", "too_large")
    env = _json_bytes(manifest_bytes, "manifest.json")
    _need(isinstance(env, dict) and env.get("kind") == "package", "installed manifest envelope invalid", "bad_manifest")
    try:
        _payload, payload = F.verify_envelope(env, trust)
    except F.TrustError as exc:
        raise ComponentError("installed manifest signature/trust rejected: " + str(exc), getattr(exc, "code", "trust_error")) from exc
    files = validate_component_payload(payload, host_version=host_version, host_protocol=host_protocol,
                                       allow_beta=allow_beta, allow_test=allow_test, check_host=True,
                                       check_permissions=check_permissions)
    expected = set(f["name"] for f in files)
    actual = set()
    for root, dirs, fnames in os.walk(d):
        for dn in dirs:
            _need(not (Path(root) / dn).is_symlink(), "symlink directory in installed component", "link_forbidden")
        for fn in fnames:
            full = Path(root) / fn
            rel = full.relative_to(d).as_posix()
            _need(not full.is_symlink(), "symlink file in installed component", "link_forbidden")
            if rel != "manifest.json":
                actual.add(rel)
    _need(actual == expected, "installed component files differ from manifest", "file_list_mismatch")
    file_bytes = {}
    for f in files:
        fp = d / f["name"]
        _need(fp.is_file(), "installed file missing: " + f["name"], "missing_file")
        data = fp.read_bytes()
        _need(len(data) == f["size"] and _sha(data) == f["sha256"].lower(), "installed file digest mismatch: " + f["name"], "hash_mismatch")
        file_bytes[f["name"]] = data
    ctx = _build_context(payload, env, manifest_bytes, file_bytes, host_version=host_version, host_protocol=host_protocol,
                         check_host=True, builtin_schemes=builtin_schemes)
    ctx["archive_sha256"] = ""
    return ctx


class ComponentManager:
    """ZH: 用户数据目录内的外部板卡组件管理：按完整身份（board_id+revision）与版本隔离、原子切换、保留上一版、崩溃/损坏恢复和运行锁。
    EN: External board component manager under user data: isolated by full identity (board_id+revision) and version, atomic switches, previous-version retention, crash/corruption recovery and runtime locks."""

    def __init__(self, data_dir, *, trust=None, host_version=APP_VERSION, host_protocol=PROTOCOL_VERSION,
                 now_fn=None, builtin=None):
        self.root = Path(data_dir) / "extensions"
        self.root.mkdir(parents=True, exist_ok=True)
        self.registry_path = self.root / "registry.json"
        self.revocation_path = self.root / "revocations.json"
        self._revocation_records = []
        self._revocations = []
        self.trust = trust or {"environment": "production", "keys": {}}
        self.host_version = host_version
        self.host_protocol = host_protocol
        self.now = now_fn or time.time
        self.builtin = builtin or load_builtin()
        self._builtin_schemes = dict(self.builtin.schemes)
        self._lock = threading.RLock()
        self._locks = {}
        self.registry = self._empty_registry()
        self.recovered = []
        self._migrated = False
        self._cleanup_staging()
        self._load_registry()
        self._load_revocations()
        self._verify_all()

    @staticmethod
    def _identity(board_id, revision):
        # ZH: 组件身份字符串；修订可为空仅用于兼容极旧数据，新安装必须有安全修订。
        # EN: Component identity string; an empty revision is only tolerated for very old data, new installs require a safe revision.
        return "%s@%s" % (board_id, revision or "")

    @staticmethod
    def _split_identity(identity):
        text = str(identity)
        if "@" in text:
            return text.split("@", 1)
        return text, ""

    def _empty_registry(self):
        return {"schema": 2, "components": {}}

    def _verified_catalog_payload(self, envelope):
        """ZH: 重新验签并校验目录信封以提取撤回信息；历史撤回不因目录过期而失效。
        EN: Re-verify and validate a catalog envelope before extracting revocations; historical revocations do not expire with the catalog."""
        from .software_update import verify_software_envelope
        _pb, payload = verify_software_envelope(envelope, self.trust)
        return validate_component_catalog(payload)

    def _load_revocations(self):
        """ZH: 重启时只接受当前信任用途且可重新验签的撤回记录；篡改、换信任或损坏记录被忽略。
        EN: On restart accept only re-verifiable revocations for the current trust purpose; tampered, other-trust or corrupt records are ignored."""
        self._revocation_records = []
        self._revocations = []
        if not self.revocation_path.is_file():
            return
        try:
            doc = json.loads(self.revocation_path.read_text(encoding="utf-8"))
        except Exception as exc:
            self.recovered.append("revocation store unreadable: " + str(exc))
            return
        if not isinstance(doc, dict) or doc.get("schema") != 1:
            self.recovered.append("revocation store bad schema")
            return
        if doc.get("trust") != trust_fingerprint(self.trust):
            # ZH: 测试密钥/生产密钥等不同信任用途不共享撤回结论。 EN: Test/production trust purposes never share revocations.
            self.recovered.append("revocation store ignored for different trust purpose")
            return
        seen = set()
        for rec in doc.get("catalogs") or []:
            if not isinstance(rec, dict):
                continue
            try:
                payload = self._verified_catalog_payload(rec.get("envelope"))
                source = str(rec.get("source") or "")
                digest = catalog_digest(payload)
                key = (source, digest)
                if key in seen:
                    continue
                seen.add(key)
                self._revocation_records.append({"source": source, "envelope": rec["envelope"],
                                                  "sequence": int(payload.get("sequence", 0) or 0),
                                                  "digest": digest, "_payload": payload})
            except Exception as exc:
                self.recovered.append("revocation catalog invalid: " + str(exc))
        self._rebuild_revocations()

    def _save_revocations(self):
        """ZH: 以完整已验签目录历史原子保存撤回知识，供离线重启复用。
        EN: Atomically persist the history of verified catalogs backing revocations for offline restarts."""
        doc = {"schema": 1, "trust": trust_fingerprint(self.trust),
               "catalogs": [{"source": r["source"], "sequence": r.get("sequence", 0),
                             "digest": r.get("digest", ""), "envelope": r["envelope"]}
                            for r in self._revocation_records]}
        self.root.mkdir(parents=True, exist_ok=True)
        tmp = self.revocation_path.with_suffix(".json.tmp-" + uuid.uuid4().hex[:8])
        try:
            tmp.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.revocation_path)
        finally:
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass

    def _rebuild_revocations(self):
        # ZH: 合并已验签目录的顶层撤回与条目级 status=revoked；按包 ID、版本、可选通道去重，全通道项覆盖同版本的其他通道项。
        # EN: Merge top-level revocations and item-level status=revoked from verified catalogs; deduplicate by package id, version and optional channel so an all-channel entry subsumes narrower channels.
        found = {}

        def add(rid, version, channel, rec, payload, origin):
            if not isinstance(rid, str) or not isinstance(version, str):
                return
            if channel not in (None, "stable", "beta", "test"):
                return
            key = (rid, version, channel or "")
            if key in found:
                return
            if channel is not None and (rid, version, "") in found:
                return
            if channel is None:
                for old in [k for k in found if k[0] == rid and k[1] == version and k[2] != ""]:
                    found.pop(old, None)
            found[key] = {"id": rid, "version": version, "channel": channel,
                          "source": rec.get("source", ""), "catalog_channel": payload.get("channel", ""),
                          "catalog_sequence": rec.get("sequence", 0), "origin": origin}

        for rec in self._revocation_records:
            payload = rec.get("_payload") or {}
            for r in payload.get("revoked") or []:
                if isinstance(r, dict):
                    add(r.get("id"), r.get("version"), r.get("channel"), rec, payload, "top")
            for it in payload.get("items") or []:
                # ZH: 只有条目自身明确 status=revoked 才进入可信撤回；withdrawn 等状态保持“不推荐”语义，不扩展为永久撤回。
                # EN: Only an item's explicit status=revoked enters trusted revocations; withdrawn and other states stay not-recommended without becoming permanent revocations.
                if isinstance(it, dict) and it.get("status") == "revoked":
                    add(it.get("id"), it.get("version"), it.get("channel"), rec, payload, "item")
        self._revocations = list(found.values())

    def absorb_component_catalog(self, source, envelope):
        """ZH: 接纳已验签目录中的撤回信息并持久化；撤回知识只增不减，供离线安装与激活入口使用。
        EN: Absorb revocations from a verified catalog and persist them; knowledge only grows and is reused by offline install and activation paths."""
        src = str(source or "")
        _need(bool(src), "component catalog source missing", "no_source")
        payload = self._verified_catalog_payload(envelope)
        digest = catalog_digest(payload)
        with self._lock:
            if any(r.get("source") == src and r.get("digest") == digest for r in self._revocation_records):
                return list(self._revocations)
            self._revocation_records.append({"source": src, "envelope": envelope,
                                             "sequence": int(payload.get("sequence", 0) or 0),
                                             "digest": digest, "_payload": payload})
            self._rebuild_revocations()
            try:
                self._save_revocations()
            except Exception as exc:
                self.recovered.append("revocation store save failed: " + str(exc))
            return list(self._revocations)

    def revocation_for_package(self, package_id, version, channel):
        """ZH: 按包 ID、版本和通道适用范围查找可信撤回；无通道撤回适用于所有通道。
        EN: Find a trusted revocation by package id, version and applicable channel; a channel-less entry applies to all channels."""
        cid, ver, ch = str(package_id or ""), str(version or ""), str(channel or "")
        for r in self._revocations:
            if r["id"] != cid or r["version"] != ver:
                continue
            if r.get("channel") in (None, "") or r.get("channel") == ch:
                return dict(r)
        return None

    def is_package_revoked(self, package_id, version, channel):
        """ZH: 包是否被当前信任用途的已知可信目录撤回。 EN: Whether a package is revoked by a trusted catalog for the current trust purpose."""
        return self.revocation_for_package(package_id, version, channel) is not None

    def is_entry_revoked(self, entry):
        """ZH: 注册表条目是否命中可信撤回（使用条目自身的包 ID、版本与通道）。
        EN: Whether a registry entry hits a trusted revocation using its own package id, version and channel."""
        if not isinstance(entry, dict):
            return False
        return self.is_package_revoked(entry.get("package_id"), entry.get("version"), entry.get("channel"))

    def trusted_catalog_baseline(self, source):
        """ZH: 从已验签撤回历史中给出同源最近序号/摘要，供缓存缺失时仍拒绝旧目录重放。
        EN: Return the newest trusted sequence/digest for a source from verified catalog history so old replay is rejected even if the disk cache is gone."""
        with self._lock:
            best = None
            for rec in self._revocation_records:
                if rec.get("source") == str(source) and isinstance(rec.get("_payload"), dict):
                    if best is None or int(rec.get("sequence", 0) or 0) > int(best.get("sequence", 0) or 0):
                        best = rec
            if best is None:
                return {"state": "missing", "catalog": None, "envelope": None, "sequence": 0, "digest": "", "reason": ""}
            return {"state": "valid", "catalog": best["_payload"], "envelope": best.get("envelope"),
                    "sequence": int(best.get("sequence", 0) or 0), "digest": best.get("digest", ""), "reason": ""}

    def installed_context_for_item(self, item):
        """ZH: 查找与目录项包 ID/版本/通道一致的已安装、暂存或上一版上下文，用于发现时核对已知几何/仿真属性。
        EN: Find an installed, pending or previous context matching a catalog item's package id/version/channel so discovery can verify known geometry/simulation properties."""
        if not isinstance(item, dict):
            return None
        bid, rev = item.get("board_id"), item.get("board_revision")
        with self._lock:
            for identity, rec in self.registry.get("components", {}).items():
                if not isinstance(rec, dict) or rec.get("board_id") != bid or rec.get("revision") != rev:
                    continue
                for slot in ("current", "pending", "previous"):
                    entry = rec.get(slot)
                    if (isinstance(entry, dict) and entry.get("package_id") == item.get("id")
                            and entry.get("version") == item.get("version") and entry.get("channel") == item.get("channel")):
                        try:
                            return self._verify_entry(entry, bid, rev)
                        except Exception:
                            continue
        return None

    def _cleanup_staging(self):
        # ZH: 启动时清除上次中断的暂存区与注册表临时文件。 EN: Remove interrupted staging directories and registry temp files on startup.
        try:
            staging = self.root / ".staging"
            if staging.is_dir():
                shutil.rmtree(staging, ignore_errors=True)
            for pat in ("registry.json.tmp*", "registry.bak.tmp*"):
                for p in self.root.glob(pat):
                    try:
                        p.unlink()
                    except OSError:
                        pass
        except Exception:
            pass

    def _migrate_registry_v1(self, doc):
        # ZH: 旧 schema 1 按 board_id 保存；迁移为 schema 2 的 board_id+revision 身份，目录字段原样保留以供旧布局读取。
        # EN: Legacy schema 1 was keyed by board_id; migrate to schema 2 board_id+revision identities, keeping directory fields for legacy layout reading.
        out = self._empty_registry()
        for old_key, rec in (doc.get("components") or {}).items():
            if not isinstance(rec, dict):
                continue
            board_id = str(rec.get("board_id") or old_key)
            for slot in ("current", "previous", "pending"):
                ent = rec.get(slot)
                if not isinstance(ent, dict):
                    continue
                revision = str(ent.get("revision") or rec.get("revision") or "")
                identity = self._identity(board_id, revision)
                group = out["components"].setdefault(identity, {
                    "board_id": board_id, "revision": revision, "enabled": bool(rec.get("enabled", True)),
                    "current": None, "previous": None, "pending": None})
                if slot == "current" and group.get("current") is None:
                    group["current"] = ent
                elif slot == "previous" and group.get("previous") is None:
                    group["previous"] = ent
                elif slot == "pending" and group.get("pending") is None:
                    group["pending"] = ent
                else:
                    group.setdefault("_legacy_extra", []).append(ent)
        return out

    def _load_registry(self):
        candidates = [self.registry_path, self.root / "registry.bak"]
        for p in candidates:
            if not p.is_file():
                continue
            try:
                doc = json.loads(p.read_text(encoding="utf-8"))
                if not isinstance(doc, dict) or not isinstance(doc.get("components"), dict):
                    raise ValueError("bad registry shape")
                schema = doc.get("schema")
                if schema == 1:
                    doc = self._migrate_registry_v1(doc)
                    self._migrated = True
                    self.recovered.append("registry migrated from schema 1 to 2")
                elif schema != 2:
                    raise ValueError("bad registry schema")
                self.registry = doc
                if p != self.registry_path:
                    self.recovered.append("registry restored from backup")
                return
            except Exception:
                self.recovered.append("registry unreadable: " + p.name)
        self.registry = self._empty_registry()

    def _save_registry(self):
        self.root.mkdir(parents=True, exist_ok=True)
        tmp = self.registry_path.with_suffix(".json.tmp-" + uuid.uuid4().hex[:8])
        tmp.write_text(json.dumps(self.registry, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
        if self.registry_path.is_file():
            try:
                shutil.copyfile(self.registry_path, self.root / "registry.bak")
            except OSError:
                pass
        os.replace(tmp, self.registry_path)

    def _entry_dir(self, board_id, revision, entry):
        # ZH: 新布局 <root>/<board_id>/<revision>/<package-version>；兼容旧布局 <root>/<board_id>/<package-version>。
        # EN: New layout <root>/<board_id>/<revision>/<package-version>; legacy <root>/<board_id>/<package-version> is still readable.
        _need(isinstance(entry, dict) and entry.get("dir"), "no such installed component", "missing_component")
        parts = Path(str(entry.get("dir"))).parts
        _need(all(p not in ("", ".", "..") for p in parts) and 1 <= len(parts) <= 2, "registry path unsafe", "unsafe_path")
        if len(parts) == 2:
            _need(parts[0] == str(revision or parts[0]), "registry revision path mismatch", "unsafe_path")
            d = self.root / board_id / parts[0] / parts[1]
        else:
            d = self.root / board_id / parts[0]
        board_root = (self.root / board_id).resolve()
        dr = d.resolve()
        _need(dr != board_root and dr.is_relative_to(board_root), "registry path escapes component root", "unsafe_path")
        return d

    def _verify_entry(self, entry, board_id, revision):
        d = self._entry_dir(board_id, revision, entry)
        return load_component_dir(d, trust=self.trust, host_version=self.host_version, host_protocol=self.host_protocol,
                                  builtin_schemes=self._builtin_schemes)

    def _verify_all(self):
        with self._lock:
            changed = bool(self._migrated)
            for identity, rec in list(self.registry["components"].items()):
                if not isinstance(rec, dict):
                    del self.registry["components"][identity]
                    changed = True
                    continue
                board_id, rev_from_key = self._split_identity(identity)
                board_id = str(rec.get("board_id") or board_id)
                revision = str(rec.get("revision") if rec.get("revision") is not None else rev_from_key)
                if "@" not in identity or self._identity(board_id, revision) != identity:
                    # ZH: 兼容早期缺少 @ 的键；按记录身份重命名。 EN: Tolerate early keys lacking @ by renaming to the recorded identity.
                    new_identity = self._identity(board_id, revision)
                    if new_identity not in self.registry["components"]:
                        rec["board_id"], rec["revision"] = board_id, revision
                        self.registry["components"][new_identity] = rec
                    del self.registry["components"][identity]
                    changed = True
                    identity = new_identity
                rec["board_id"], rec["revision"] = board_id, revision
                revoked_slots = set()
                for slot in ("pending", "current", "previous"):
                    ent = rec.get(slot)
                    if not ent:
                        continue
                    try:
                        _need(isinstance(ent, dict), "bad entry")
                        ent.setdefault("board_id", board_id)
                        ent.setdefault("revision", revision)
                        ctx = self._verify_entry(ent, board_id, revision)
                        _need(ctx is not None and ctx["board_id"] == board_id, "installed board identity does not match registry", "identity_mismatch")
                        if revision and ctx["revision"] != revision:
                            raise ComponentError("installed revision does not match registry identity", "identity_mismatch")
                        if ent.get("version") != ctx["version"] or ent.get("package_id") != ctx["package_id"]:
                            raise ComponentError("installed version/package mismatch", "identity_mismatch")
                        if self.is_entry_revoked(ent):
                            revoked_slots.add(slot)
                    except Exception as exc:
                        self.recovered.append("%s/%s/%s invalid: %s" % (identity, slot, ent.get("version") if isinstance(ent, dict) else "?", exc))
                        rec[slot] = None
                        changed = True
                if revoked_slots:
                    # ZH: 保留已安装/暂存证据并记录撤回；启动恢复不得自动提升被撤回版本。 EN: Keep installed/staged evidence and note revocations; startup recovery never promotes revoked versions.
                    for slot in sorted(revoked_slots):
                        self.recovered.append("%s/%s revoked by trusted catalog" % (identity, slot))
                if (rec.get("current") is None and rec.get("previous") is not None
                        and "previous" not in revoked_slots):
                    rec["current"] = rec["previous"]
                    rec["previous"] = None
                    rec["enabled"] = True
                    self.recovered.append(identity + ": current invalid, restored previous")
                    changed = True
                if rec.get("current") is None:
                    if rec.get("pending") is not None and "pending" not in revoked_slots:
                        rec["current"] = rec["pending"]
                        rec["pending"] = None
                        rec["enabled"] = True
                        self.recovered.append(identity + ": restored verified pending version")
                        changed = True
                    else:
                        del self.registry["components"][identity]
                        changed = True
                        continue
                self._sanitize_entry_dirs(identity, rec)
            if changed:
                self._migrated = False
                try:
                    self._save_registry()
                except Exception:
                    pass

    def _sanitize_entry_dirs(self, identity, rec):
        for slot in ("current", "previous", "pending"):
            ent = rec.get(slot)
            if not isinstance(ent, dict):
                continue
            rel = Path(str(ent.get("dir", "")))
            parts = [p for p in rel.parts if p not in ("", ".")]
            if not parts or len(parts) > 2 or any(p == ".." for p in parts):
                rec[slot] = None
                self.recovered.append(identity + ": invalid directory path in " + slot)
            else:
                ent["dir"] = "/".join(parts)

    def _ctx_for(self, board_id, revision, entry):
        _need(entry and entry.get("dir"), "no such installed component", "missing_component")
        d = self._entry_dir(board_id, revision, entry)
        return load_component_dir(d, trust=self.trust, host_version=self.host_version, host_protocol=self.host_protocol,
                                  builtin_schemes=self._builtin_schemes, check_permissions=False)

    def _write_component_dir(self, ctx):
        # ZH: 先写随机临时目录并复验摘要，再原子改名到身份/版本目录；失败清理临时目录。
        # EN: Write a random temporary directory, re-verify digests, then atomically rename into the identity/version directory; failures clean up.
        board_id, revision, package_id, version = ctx["board_id"], ctx["revision"], ctx["package_id"], ctx["version"]
        _need(SAFE_ID.fullmatch(str(revision)) is not None, "board revision unsafe for component directory", "unsafe_path")
        safe_ver = re.sub(r"[^A-Za-z0-9._-]", "_", version)
        dirname = (package_id + "-" + safe_ver)[:96]
        target_parent = self.root / board_id / revision
        target_parent.mkdir(parents=True, exist_ok=True)
        dest = target_parent / dirname
        if dest.is_dir():
            try:
                existing = load_component_dir(dest, trust=self.trust, host_version=self.host_version,
                                              host_protocol=self.host_protocol, builtin_schemes=self._builtin_schemes,
                                              check_permissions=False)
                if _context_equal(existing, ctx):
                    return revision + "/" + dirname
            except Exception:
                pass
            shutil.rmtree(dest, ignore_errors=True)
        staging_root = self.root / ".staging"
        staging_root.mkdir(parents=True, exist_ok=True)
        tmp = staging_root / uuid.uuid4().hex
        tmp.mkdir(parents=True)
        try:
            for name, data in ctx["_file_bytes"].items():
                fp = tmp / name
                fp.parent.mkdir(parents=True, exist_ok=True)
                fp.write_bytes(data)
            (tmp / "manifest.json").write_bytes(ctx["manifest_bytes"])
            check = load_component_dir(tmp, trust=self.trust, host_version=self.host_version, host_protocol=self.host_protocol,
                                       builtin_schemes=self._builtin_schemes, check_permissions=False)
            _need(_context_equal(check, ctx), "staged component verification mismatch", "verify_failed")
            if dest.exists():
                shutil.rmtree(dest, ignore_errors=True)
            os.replace(tmp, dest)
            return revision + "/" + dirname
        finally:
            if tmp.exists():
                shutil.rmtree(tmp, ignore_errors=True)

    def install_archive(self, path_or_bytes, *, allow_beta=False, allow_test=False, source="offline"):
        """ZH: 在线/离线同管线安装；锁定中的组件身份只暂存新版本，不切换运行中的版本；不同修订互不影响。
        EN: Install through the same online/offline pipeline; a locked component identity only stages a new version without switching the running one; different revisions are independent."""
        if isinstance(path_or_bytes, (bytes, bytearray)):
            blob = bytes(path_or_bytes)
        else:
            p = Path(path_or_bytes)
            try:
                blob = p.read_bytes()
            except OSError as exc:
                raise ComponentError("cannot read package: " + str(p), "read_failed") from exc
        ctx = validate_component_archive_bytes(blob, trust=self.trust, host_version=self.host_version,
                                               host_protocol=self.host_protocol, allow_beta=allow_beta,
                                               allow_test=allow_test, builtin_schemes=self._builtin_schemes)
        ctx["_file_bytes"] = _extract_file_bytes(blob, ctx["payload"])
        with self._lock:
            board_id, revision = ctx["board_id"], ctx["revision"]
            identity = self._identity(board_id, revision)
            if self.is_package_revoked(ctx["package_id"], ctx["version"], ctx["channel"]):
                raise ComponentError("component package is revoked by a trusted catalog", "revoked")
            dirname = self._write_component_dir(ctx)
            entry = {"package_id": ctx["package_id"], "version": ctx["version"], "dir": dirname,
                     "board_id": board_id, "revision": revision, "channel": ctx["channel"],
                     "installed_at": self.now(), "archive_sha256": ctx["archive_sha256"], "source": source}
            rec = self.registry["components"].setdefault(identity, {
                "board_id": board_id, "revision": revision, "enabled": True,
                "current": None, "previous": None, "pending": None})
            locked = self.is_locked(identity)
            if locked:
                if rec.get("current") and rec["current"].get("version") == entry["version"] and rec["current"].get("package_id") == entry["package_id"]:
                    rec["current"] = dict(entry, installed_at=rec["current"].get("installed_at", entry["installed_at"]))
                    active = rec["current"]; rec["pending"] = None
                elif rec.get("pending") and rec["pending"].get("version") == entry["version"] and rec["pending"].get("package_id") == entry["package_id"]:
                    rec["pending"] = entry
                    active = rec.get("current")
                else:
                    if rec.get("pending"):
                        self._remove_entry_dir(board_id, revision, rec["pending"])
                    rec["pending"] = entry
                    active = rec.get("current")
            else:
                rec["pending"] = None
                if rec.get("current") and (rec["current"].get("version") != entry["version"] or rec["current"].get("package_id") != entry["package_id"]):
                    if rec.get("previous"):
                        self._remove_entry_dir(board_id, revision, rec["previous"])
                    rec["previous"] = rec["current"]
                rec["current"] = entry
                rec["enabled"] = True
                active = rec["current"]
            self._save_registry()
            self._prune_dirs(identity, rec)
            return {"installed": True, "staged": locked, "locked": locked, "board_id": board_id, "identity": identity,
                    "package_id": ctx["package_id"], "version": ctx["version"], "revision": revision,
                    "active_version": active.get("version") if active else None,
                    "pending_version": (rec.get("pending") or {}).get("version") if isinstance(rec.get("pending"), dict) else None,
                    "dir": dirname, "channel": ctx["channel"], "notes": ctx["payload"]["notes"]}

    def _remove_entry_dir(self, board_id, revision, entry):
        try:
            d = self._entry_dir(board_id, revision, entry)
            if d.is_dir():
                shutil.rmtree(d, ignore_errors=True)
        except Exception:
            pass

    def _prune_dirs(self, identity, rec):
        board_id, revision = rec.get("board_id"), rec.get("revision")
        keep = set()
        for slot in ("current", "previous", "pending"):
            e = rec.get(slot)
            if isinstance(e, dict) and e.get("dir"):
                parts = Path(e["dir"]).parts
                if len(parts) == 2 and parts[0] == revision:
                    keep.add(parts[1])
        parent = self.root / str(board_id) / str(revision)
        if not parent.is_dir():
            return
        for p in parent.iterdir():
            if p.is_dir() and p.name not in keep:
                try:
                    shutil.rmtree(p, ignore_errors=True)
                except Exception:
                    pass

    def _lock_candidates(self, key):
        text = str(key)
        if "@" in text:
            return [text]
        matches = [ident for ident in self.registry.get("components", {}) if self._split_identity(ident)[0] == text]
        return matches + [text]

    def is_locked(self, key):
        text = str(key)
        if self._locks.get(text):
            return True
        if "@" in text:
            bare = text.split("@", 1)[0]
            return bool(self._locks.get(bare))
        return any(ident.startswith(text + "@") and bool(rec) for ident, rec in self._locks.items())

    def acquire_lock(self, key, reason=""):
        """ZH: 采集/录盘/回放开始时锁定完整组件身份（或单修订旧调用的唯一身份）；返回是否首次锁定。
        EN: Lock the full component identity when capture/recording/replay starts (or the unique identity for legacy single-revision calls); returns whether newly locked."""
        with self._lock:
            candidates = self._lock_candidates(key)
            lock_key = candidates[0] if len(candidates) > 1 else str(key)
            rec = self._locks.setdefault(lock_key, {"count": 0, "reasons": []})
            rec["count"] += 1
            rec["reasons"].append(reason or "session")
            return rec["count"] == 1

    def release_lock(self, key, reason=None):
        with self._lock:
            candidates = self._lock_candidates(key)
            lock_key = candidates[0] if len(candidates) > 1 else str(key)
            if lock_key not in self._locks and str(key) in self._locks:
                lock_key = str(key)
            rec = self._locks.get(lock_key)
            if not rec:
                return False
            if reason is not None:
                try:
                    rec["reasons"].remove(reason)
                except ValueError:
                    pass
            rec["count"] = max(0, rec["count"] - 1)
            if rec["count"] == 0:
                del self._locks[lock_key]
            return True

    def lock_state(self):
        return {k: {"count": v["count"], "reasons": list(v["reasons"])} for k, v in self._locks.items()}

    def _guard_unlocked(self, key):
        _need(not self.is_locked(key), "component is in use by capture/recording/replay", "component_locked")

    def _identity_for_action(self, board_id, revision=None):
        comps = self.registry.get("components", {})
        if revision is not None:
            identity = self._identity(board_id, revision)
            _need(identity in comps, "no such external component", "missing_component")
            return identity
        keys = [ident for ident in comps if self._split_identity(ident)[0] == board_id]
        _need(bool(keys), "no such external component", "missing_component")
        if len(keys) > 1:
            raise ComponentError("multiple revisions installed for this board; specify revision", "revision_required")
        return keys[0]

    def list_components(self):
        """ZH: 列出内置与外部组件（外部按完整身份/修订分别列出当前/上一版/暂存版本），稳定排序。
        EN: List built-in and external components (external current/previous/pending per full identity/revision), stably sorted."""
        out = []
        _need(self.builtin is not None, "builtin catalog unavailable")
        for (bid, rev), b in sorted(self.builtin.boards.items()):
            prof = self.builtin.profile_for(bid, rev)
            out.append({"board_id": bid, "revision": rev, "identity": self._identity(bid, rev), "source": "builtin", "version": "",
                        "support": b.get("_support", "unknown"), "status": b.get("status", ""),
                        "model": b.get("model"), "geometry": _geometry_pair(b.get("geometry")) or
                        (_geometry_pair({"rows": (prof or {}).get("rows"), "cols": (prof or {}).get("cols")}),
                         (prof or {}).get("scheme_id")),
                        "directions": list(b.get("directions") or []),
                        "names": (b.get("name"), b.get("name_en")), "profiles": [prof] if prof else [],
                        "manuals": {lang: "" for lang in ("zh-CN", "en-US")}, "package_id": "", "external": None,
                        "notes": {"zh-CN": "随应用内置；状态见 board.json。", "en-US": "Built into the application; status comes from board.json."},
                        "source_case": "builtin"})
        for identity, rec in sorted(self.registry.get("components", {}).items()):
            cur = rec.get("current") if isinstance(rec, dict) else None
            if not isinstance(cur, dict):
                continue
            bid, rev = rec.get("board_id"), rec.get("revision", "")
            try:
                ctx = self._ctx_for(bid, rev, cur)
            except Exception as exc:
                out.append({"board_id": bid, "revision": rev or "?", "identity": identity, "source": "external", "version": cur.get("version", "?"),
                            "support": "broken", "status": "invalid", "model": None, "geometry": None, "directions": [],
                            "names": None, "profiles": [], "manuals": {}, "package_id": cur.get("package_id", ""),
                            "external": rec, "notes": {"zh-CN": "组件校验失败，已停用以保护采集。", "en-US": "Component verification failed; disabled to protect acquisition."},
                            "error": str(exc), "enabled": False})
                continue
            b = ctx["board"]
            geom = _geometry_pair(b.get("geometry"))
            p0 = sorted(ctx["profiles"], key=lambda p: (p.get("profile_rev", 0), p.get("id", "")))[-1]
            builtin_has = (bid, ctx["revision"]) in self.builtin.boards
            out.append({"board_id": bid, "revision": ctx["revision"], "identity": identity, "source": "external", "version": ctx["version"],
                        "support": b.get("status", ""), "status": b.get("status", ""), "model": b.get("model"),
                        "geometry": geom or (_geometry_pair({"rows": p0.get("rows"), "cols": p0.get("cols")}), p0.get("scheme_id")),
                        "directions": list(b.get("directions") or []), "names": None, "profiles": ctx["profiles"],
                        "manuals": ctx["manuals"], "package_id": ctx["package_id"], "external": rec,
                        "notes": ctx["payload"]["notes"], "enabled": bool(rec.get("enabled", True)),
                        "builtin_override": builtin_has, "warnings": [w for w in (rec.get("warnings") or [])],
                        "compatibility": ctx.get("compatibility", {}), "locked": self.is_locked(identity),
                        "pending_version": (rec.get("pending") or {}).get("version") if isinstance(rec.get("pending"), dict) else None,
                        "previous_version": (rec.get("previous") or {}).get("version") if isinstance(rec.get("previous"), dict) else None,
                        "previous_package_id": (rec.get("previous") or {}).get("package_id") if isinstance(rec.get("previous"), dict) else None,
                        "previous_channel": (rec.get("previous") or {}).get("channel") if isinstance(rec.get("previous"), dict) else None,
                        "revoked": self.is_entry_revoked(cur),
                        "pending_revoked": self.is_entry_revoked(rec.get("pending")),
                        "previous_revoked": self.is_entry_revoked(rec.get("previous")),
                        "installed_at": cur.get("installed_at", 0), "wiring": ctx["wiring"], "images": ctx["images"]})
        return out

    def external_entry(self, board_id, revision=None):
        try:
            identity = self._identity_for_action(board_id, revision)
        except Exception:
            return None
        rec = self.registry.get("components", {}).get(identity)
        if not isinstance(rec, dict) or not rec.get("enabled", True) or not rec.get("current"):
            return None
        return rec["current"]

    def active_contexts(self):
        # ZH: 返回所有启用且当前校验通过的外部组件上下文（键为完整身份）。 EN: Return contexts of all enabled external components whose current version verifies (keyed by full identity).
        result = {}
        for identity, rec in list(self.registry.get("components", {}).items()):
            if not isinstance(rec, dict) or not rec.get("enabled", True) or not rec.get("current"):
                continue
            if self.is_entry_revoked(rec["current"]) and not self.is_locked(identity):
                # ZH: 已锁定的运行中会话不被撤回强制中断；解锁后不再作为可用组件。 EN: A locked running session is not interrupted by revocation; after unlock the package is no longer usable.
                continue
            try:
                result[identity] = self._ctx_for(rec.get("board_id"), rec.get("revision", ""), rec["current"])
            except Exception:
                continue
        return result

    def active_signature(self):
        # ZH: 当前启用外部组件身份/版本签名，用于空闲板权限与缓存重算。 EN: Signature of enabled external identities/versions for idle-board permission and cache recomputation.
        sig = []
        for identity, rec in self.registry.get("components", {}).items():
            if isinstance(rec, dict) and rec.get("current"):
                cur = rec["current"]
                sig.append((identity, bool(rec.get("enabled", True)), cur.get("package_id", ""), cur.get("version", "")))
        # ZH: 撤回知识变化也改变签名，使空闲板权限/扩展页无需手动刷新即可重算；活动会话仍由 recheck 跳过。
        # EN: Revocation knowledge changes the signature so idle-board permissions and Extensions recompute without manual refresh; active sessions are still skipped by recheck.
        sig.append(("__revocations__", tuple(sorted((r.get("id", ""), r.get("version", ""), r.get("channel") or "") for r in self._revocations))))
        return tuple(sorted(sig))

    def resolve_board(self, model, revision, *, source=None, map_id=None, rows=None, cols=None, protocol_minor=None,
                      app_version=None, firmware_problem="", allow_builtin=True):
        """ZH: 按型号、修订、协议、映射、几何、状态与固件范围解析唯一组件；外部启用且验证通过优先，否则回退内置；未知/歧义只读。
        EN: Resolve a unique component by model, revision, protocol, map, geometry, status and firmware range; a verified enabled external wins, else built-in; unknown/ambiguous is read-only."""
        def compatible(ctx, board, profile, scheme, source_kind):
            if board.get("model") is None:
                return False, "no_model"
            if board.get("hardware_writes", False) is not False:
                return False, "hardware_writes_forbidden"
            if source_kind == "external":
                if not _protocol_compatible(board.get("protocol"), self.host_protocol):
                    return False, "protocol_incompatible"
                if str(board.get("status", "")).lower() == "simulation" and source != "sim":
                    return False, "simulation_only"
                if firmware_problem:
                    return False, "firmware_unknown"
                comp = ctx.get("compatibility", {})
                fmin, fmax, fw_ok = firmware_version_bounds(comp)
                if not fw_ok:
                    return False, "firmware_incompatible"
                if fmin is not None or fmax is not None:
                    fv = parse_semver(app_version) if app_version else None
                    if fv is None:
                        return False, "firmware_incompatible"
                    if fmin is not None and fv < parse_semver(fmin):
                        return False, "firmware_incompatible"
                    if fmax is not None and fv > parse_semver(fmax):
                        return False, "firmware_incompatible"
            else:
                support = board.get("_support", "")
                if support == "simulation" and source != "sim":
                    return False, "simulation_only"
            if map_id is not None and map_id not in (board.get("map_ids") or []):
                return False, "map_mismatch"
            geom = _geometry_pair(board.get("geometry"))
            if rows is not None and cols is not None:
                if geom is not None and (rows, cols) != geom:
                    return False, "geometry_mismatch"
                if geom is None and profile is not None and (rows, cols) != (profile.get("rows"), profile.get("cols")):
                    return False, "geometry_mismatch"
            if protocol_minor is not None:
                host = _protocol_tuple(self.host_protocol)
                if host is not None and type(protocol_minor) is int:
                    # ZH: INFO 协议次版本必须与主机一致或更新，不能靠外部配置绕过。 EN: INFO protocol minor must match or exceed the host; external config cannot bypass it.
                    try:
                        if protocol_minor < int(host[1]) and source_kind == "external":
                            return False, "protocol_incompatible"
                    except Exception:
                        return False, "protocol_incompatible"
            if profile is None and not (source_kind == "builtin" and geom is None):
                return False, "scheme_unavailable"
            if profile is not None and not scheme:
                return False, "scheme_unavailable"
            return True, ""

        def choose_profile(profiles, board, bid, rev):
            candidates = [p for p in profiles if p and p.get("board_id") == bid and p.get("revision") == rev
                          and p.get("scheme_id") in (board.get("schemes") or [])]
            if rows is not None and cols is not None:
                filtered = [p for p in candidates if (p.get("rows"), p.get("cols")) == (rows, cols)]
                if filtered:
                    candidates = filtered
                elif _geometry_pair(board.get("geometry")) is None:
                    # ZH: 内置 SIM 无固定几何时，没有精确配置仍保留身份但不绑定方案；外部包必须精确匹配。 EN: Built-in SIM without fixed geometry keeps identity but no profile when none matches; external packages must match exactly.
                    candidates = []
            candidates.sort(key=lambda p: (p.get("profile_rev", 0), p.get("id", "")), reverse=True)
            return candidates[0] if candidates else None

        def scheme_for(ctx, profile):
            if profile is None:
                return None
            key = (profile.get("scheme_id"), profile.get("scheme_version"))
            if ctx is not None and key in ctx.get("schemes_by_key", {}):
                return ctx["schemes_by_key"][key]
            return self.builtin.schemes.get(key)

        # ZH: 外部候选以完整身份区分多个修订；恰好一个兼容外部优先，否则回退内置；多个兼容身份视为歧义。
        # EN: External candidates use full identities to keep revisions distinct; exactly one compatible external wins, otherwise fall back to built-in; several compatible identities are ambiguous.
        ext_contexts = self.active_contexts()
        ext_candidates = []
        for identity, ctx in ext_contexts.items():
            b = ctx["board"]
            bid, _rev = self._split_identity(identity)
            if b.get("model") == model and b.get("revision") == revision:
                prof = choose_profile(ctx["profiles"], b, bid, revision)
                ext_candidates.append(("external", bid, ctx, b, prof, identity))
        builtin_candidates = []
        if allow_builtin:
            for (bid, rev), b in self.builtin.boards.items():
                if b.get("model") == model and b.get("revision") == revision:
                    all_profiles = [p for p in self.builtin.profiles.values()
                                    if p.get("board_id") == bid and p.get("revision") == rev]
                    prof = choose_profile(all_profiles, b, bid, rev)
                    builtin_candidates.append(("builtin", bid, None, b, prof, self._identity(bid, rev)))
        if not ext_candidates and not builtin_candidates and model == 0xFF01 and revision is None and source == "sim" and allow_builtin:
            # ZH: 既有模拟器 INFO 可能不带硬件修订；仅在模拟源按几何选唯一 SIM 内置配置，绝不用于实物。 EN: Legacy simulator INFO may omit hardware revision; pick a unique built-in SIM profile by geometry for simulation only, never real hardware.
            sims = []
            for (bid, rev), b in sorted(self.builtin.boards.items()):
                if b.get("model") == model and b.get("_support") == "simulation":
                    all_profiles = [p for p in self.builtin.profiles.values()
                                    if p.get("board_id") == bid and p.get("revision") == rev]
                    prof = choose_profile(all_profiles, b, bid, rev)
                    sims.append(("builtin", bid, None, b, prof, self._identity(bid, rev)))
            exact = [c for c in sims if c[4] is not None]
            if len(exact) == 1:
                builtin_candidates = exact
            elif not exact and sims:
                builtin_candidates = [sims[0]]
            elif len(exact) > 1:
                builtin_candidates = exact

        def ambiguous(cands):
            return {"ok": False, "read_only": True, "reason": "ambiguous_identity", "board": None, "profile": None,
                    "scheme": None, "source": None, "board_id": None, "revision": revision, "version": "",
                    "package_id": "", "support": "unknown", "component_id": None, "profile_id": None, "scheme_id": None,
                    "component_version": "", "candidates": [c[0][1] if isinstance(c[0], tuple) else c[1] for c in cands]}

        def missing(reason):
            return {"ok": False, "read_only": True, "reason": reason, "board": None, "profile": None, "scheme": None,
                    "source": None, "board_id": None, "revision": revision, "version": "", "package_id": "",
                    "support": "unknown", "component_id": None, "profile_id": None, "scheme_id": None,
                    "component_version": ""}

        evaluated = []
        for c in ext_candidates:
            sc = scheme_for(c[2], c[4])
            ok, why = compatible(c[2], c[3], c[4], sc, "external")
            evaluated.append((c, sc, ok, why))
        ok_ext = [e for e in evaluated if e[2]]
        if len(ok_ext) > 1:
            return ambiguous(ok_ext)
        if len(ok_ext) == 1:
            chosen, scheme = ok_ext[0][0], ok_ext[0][1]
            source_kind, bid, ctx, board, profile, identity = chosen
        else:
            evaluated_b = []
            for c in builtin_candidates:
                sc = scheme_for(None, c[4])
                ok, why = compatible(None, c[3], c[4], sc, "builtin")
                evaluated_b.append((c, sc, ok, why))
            ok_b = [e for e in evaluated_b if e[2]]
            if len(ok_b) > 1:
                return ambiguous(ok_b)
            if len(ok_b) == 1:
                chosen, scheme = ok_b[0][0], ok_b[0][1]
                source_kind, bid, ctx, board, profile, identity = chosen
            else:
                reasons = [e[3] for e in evaluated + evaluated_b if e[3]]
                all_c = ext_candidates + builtin_candidates
                if not all_c:
                    return missing("unknown_board")
                if len(all_c) > 1 and not reasons:
                    return ambiguous(all_c)
                return missing(reasons[0] if reasons else "unknown_board")
        rec = self.registry.get("components", {}).get(identity) if source_kind == "external" else None
        return {"ok": True, "read_only": False, "reason": "", "board": board, "profile": profile,
                "scheme": scheme, "source": source_kind, "board_id": bid, "revision": board.get("revision", revision),
                "version": ctx["version"] if ctx else "", "package_id": ctx["package_id"] if ctx else "",
                "support": board.get("_support", board.get("status", "")), "status": board.get("status", ""),
                "component_id": identity, "identity": identity, "profile_id": profile.get("id") if profile else None,
                "scheme_id": profile.get("scheme_id") if profile else None,
                "component_version": ctx["version"] if ctx else "",
                "manuals": ctx["manuals"] if ctx else {}, "notes": (ctx["payload"]["notes"] if ctx else {}),
                "external": rec, "enabled": bool(rec.get("enabled", True)) if rec else True,
                "context": ctx}

    def engine_controllable(self, model, revision, info, source):
        """ZH: 引擎收到有效 INFO 后的可采集判定；内置保留既有 L1/SIM 能力，新型号必须有唯一验证组件。
        EN: Controllability decision after valid INFO in the engine; built-in L1/SIM keep existing capabilities, new models need one verified component."""
        try:
            res = self.resolve_board(model, revision, source=source, map_id=getattr(info, "map_id", None),
                                     rows=getattr(info, "rows", None), cols=getattr(info, "cols", None),
                                     protocol_minor=getattr(info, "minor", None), app_version=getattr(info, "app_version", None))
            if res.get("ok") and res.get("source") == "external":
                return True, ""
            if res.get("ok") and res.get("source") == "builtin":
                return False, "builtin_handled_by_engine"
            return False, res.get("reason", "unknown_board")
        except Exception as exc:
            return False, str(exc)

    def commit_pending(self, board_id, revision=None, *, force=False):
        with self._lock:
            identity = self._identity_for_action(board_id, revision)
            self._guard_unlocked(identity)
            rec = self.registry.get("components", {}).get(identity)
            _need(rec and rec.get("pending"), "no pending version for this component", "no_pending")
            bid, rev = rec.get("board_id"), rec.get("revision", "")
            try:
                ctx = self._verify_entry(dict(rec["pending"]), bid, rev)
                _need(ctx is not None, "pending component invalid", "verify_failed")
            except Exception:
                bad = rec["pending"]
                rec["pending"] = None
                self._save_registry()
                self._remove_entry_dir(bid, rev, bad)
                raise
            if self.is_package_revoked(ctx["package_id"], ctx["version"], ctx["channel"]):
                raise ComponentError("staged component version is revoked by a trusted catalog", "revoked")
            if rec.get("previous"):
                self._remove_entry_dir(bid, rev, rec["previous"])
            rec["previous"] = rec.get("current")
            rec["current"] = rec["pending"]
            rec["pending"] = None
            rec["enabled"] = True
            self._save_registry()
            self._prune_dirs(identity, rec)
            return rec["current"]["version"]

    def rollback(self, board_id, revision=None):
        with self._lock:
            identity = self._identity_for_action(board_id, revision)
            self._guard_unlocked(identity)
            rec = self.registry.get("components", {}).get(identity)
            _need(rec and rec.get("previous"), "no previous version available", "no_previous")
            bid, rev = rec.get("board_id"), rec.get("revision", "")
            try:
                ctx = self._verify_entry(dict(rec["previous"]), bid, rev)
                _need(ctx is not None, "previous component invalid", "verify_failed")
            except Exception:
                bad = rec["previous"]
                rec["previous"] = None
                self._save_registry()
                self._remove_entry_dir(bid, rev, bad)
                raise
            if self.is_package_revoked(ctx["package_id"], ctx["version"], ctx["channel"]):
                raise ComponentError("previous component version is revoked by a trusted catalog", "revoked")
            rec["previous"], rec["current"] = rec.get("current"), rec["previous"]
            rec["enabled"] = True
            self._save_registry()
            return rec["current"]["version"]

    def disable(self, board_id, revision=None):
        with self._lock:
            identity = self._identity_for_action(board_id, revision)
            self._guard_unlocked(identity)
            rec = self.registry.get("components", {}).get(identity)
            _need(rec and rec.get("current"), "no such external component", "missing_component")
            rec["enabled"] = False
            self._save_registry()
            return True

    def enable(self, board_id, revision=None):
        with self._lock:
            identity = self._identity_for_action(board_id, revision)
            rec = self.registry.get("components", {}).get(identity)
            _need(rec and rec.get("current"), "no such external component", "missing_component")
            try:
                ctx = self._verify_entry(dict(rec["current"]), board_id, rec.get("revision", ""))
                _need(ctx is not None, "component invalid", "verify_failed")
            except Exception as exc:
                raise ComponentError("component failed re-verification", "verify_failed") from exc
            if self.is_package_revoked(ctx["package_id"], ctx["version"], ctx["channel"]):
                raise ComponentError("component version is revoked by a trusted catalog", "revoked")
            rec["enabled"] = True
            self._save_registry()
            return True

    def restore_builtin(self, board_id, revision=None):
        with self._lock:
            identity = self._identity_for_action(board_id, revision)
            rec = self.registry.get("components", {}).get(identity)
            _need(rec and rec.get("current"), "no external override installed", "missing_component")
            _need((board_id, rec.get("revision", "")) in self.builtin.boards, "no built-in component with this identity", "no_builtin")
            self._guard_unlocked(identity)
            rec["enabled"] = False
            self._save_registry()
            return True

    def _revision_of_external(self, board_id):
        keys = [ident for ident in self.registry.get("components", {}) if self._split_identity(ident)[0] == board_id]
        if len(keys) == 1:
            return self._split_identity(keys[0])[1]
        return ""

    def uninstall(self, board_id, revision=None):
        with self._lock:
            identity = self._identity_for_action(board_id, revision)
            self._guard_unlocked(identity)
            rec = self.registry.get("components", {}).get(identity)
            _need(rec and rec.get("current"), "no such external component", "missing_component")
            bid, rev = rec.get("board_id"), rec.get("revision", "")
            self._remove_entry_dir(bid, rev, rec["current"])
            for slot in ("previous", "pending"):
                if rec.get(slot):
                    self._remove_entry_dir(bid, rev, rec[slot])
            del self.registry["components"][identity]
            self._save_registry()
            try:
                parent = self.root / str(bid) / str(rev)
                if parent.is_dir() and not any(parent.iterdir()):
                    parent.rmdir()
                top = self.root / str(bid)
                if top.is_dir() and not any(top.iterdir()):
                    top.rmdir()
            except Exception:
                pass
            return True

    def installed_versions(self):
        # ZH: 供软件更新预告与兼容界面使用；单一修订保留旧的 board_id 键，多修订追加完整身份键。
        # EN: Used by software-update warnings and compatibility UI; single-revision keeps legacy board_id keys, multiple revisions add full identity keys.
        groups = {}
        out = {}
        for identity, rec in self.registry.get("components", {}).items():
            if isinstance(rec, dict) and rec.get("current") and rec.get("enabled", True):
                bid, rev = rec.get("board_id"), rec.get("revision", "")
                groups.setdefault(bid, []).append((rev, rec["current"].get("version", ""), identity))
        for bid, items in groups.items():
            if len(items) == 1:
                out[bid] = items[0][1]
            for rev, version, identity in items:
                out[identity] = version
        return out


def _extract_file_bytes(blob, payload):
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        return {f["name"]: zf.read(f["name"]) for f in payload["files"]}


def _context_equal(a, b):
    # ZH: 清单字节覆盖文件列表与逐文件摘要，是同一包的稳定身份。 EN: Manifest bytes cover the file list and digests and identify the same package.
    return a.get("manifest_bytes") == b.get("manifest_bytes")



CATALOG_SCHEMA = 1
CATALOG_KIND = "board_catalog"
CATALOG_STATUSES = ("published", "revoked", "internal", "archived", "draft", "withdrawn")


def validate_component_catalog(doc):
    """ZH: 校验签名板卡组件目录；只允许已发布条目和 .arboard 资产，注释/说明须中英双语。
    EN: Validate a signed board-component catalog; only published items and .arboard assets with bilingual notes are allowed."""
    from .software_update import _utc, _version_tokens
    _need(isinstance(doc, dict), "component catalog must be an object", "bad_catalog")
    _need(doc.get("schema") == CATALOG_SCHEMA, "unsupported component catalog schema", "bad_schema")
    _need(doc.get("kind") == CATALOG_KIND, "component catalog kind must be board_catalog", "bad_kind")
    _need(doc.get("channel") in ("stable", "beta", "test"), "component catalog channel invalid", "bad_channel")
    _need(type(doc.get("sequence")) is int and doc["sequence"] >= 1, "component catalog sequence invalid", "bad_sequence")
    issued = _utc(doc.get("issued_at"))
    expires = _utc(doc.get("expires_at"))
    _need(expires > issued, "component catalog expires_at must be after issued_at", "bad_time")
    items = doc.get("items")
    _need(isinstance(items, list), "component catalog items must be a list", "bad_items")
    seen = set()
    for i, it in enumerate(items):
        _need(isinstance(it, dict), "catalog item must be an object", "bad_item")
        _need(isinstance(it.get("id"), str) and SAFE_ID.fullmatch(it["id"]), "catalog item id unsafe", "bad_item")
        _need(isinstance(it.get("version"), str) and parse_semver(it["version"]) is not None, "catalog item version invalid", "bad_version")
        _need(it.get("channel") in ("stable", "beta", "test"), "catalog item channel invalid", "bad_channel")
        _need(it.get("status") in CATALOG_STATUSES, "catalog item status invalid", "bad_status")
        key = (it["id"], it["version"], it["channel"])
        _need(key not in seen, "duplicate catalog item", "duplicate_item")
        seen.add(key)
        notes = it.get("notes")
        _need(isinstance(notes, dict) and isinstance(notes.get("zh-CN"), str) and notes["zh-CN"].strip()
              and isinstance(notes.get("en-US"), str) and notes["en-US"].strip(), "catalog notes zh-CN/en-US required", "missing_notes")
        _need(isinstance(it.get("board_id"), str) and SAFE_ID.fullmatch(it["board_id"]), "catalog board_id required", "bad_item")
        _need(isinstance(it.get("board_revision"), str) and 1 <= len(it["board_revision"]) <= 64 and SAFE_ID.fullmatch(it["board_revision"]),
              "catalog board_revision required", "bad_item")
        _need(type(it.get("board_model")) is int and 0 <= it["board_model"] <= 65535, "catalog board_model invalid", "bad_item")
        # ZH: 目录选择元数据（主机/固件/协议/映射/方案）须为纯数据且可解析；缺必要证据时后续兼容检查不会推荐。
        # EN: Catalog selection metadata (host/firmware/protocol/maps/scheme) must be plain data and parseable; missing required evidence is never recommended by compatibility checks.
        for key in ("host_min", "host_max", "firmware_min", "firmware_max"):
            if it.get(key) is not None:
                _need(isinstance(it[key], str) and parse_semver(it[key]) is not None, "catalog item %s invalid" % key, "bad_item")
        for lo_key, hi_key in (("host_min", "host_max"), ("firmware_min", "firmware_max")):
            lo, hi = it.get(lo_key), it.get(hi_key)
            if lo is not None and hi is not None:
                _need(parse_semver(lo) <= parse_semver(hi), "catalog item %s must not exceed %s" % (lo_key, hi_key), "bad_item")
        if it.get("protocol_range") is not None:
            pr = it["protocol_range"]
            _need(isinstance(pr, (list, tuple, str, dict)) and
                  (not isinstance(pr, (list, tuple)) or len(pr) == 2), "catalog item protocol_range invalid", "bad_item")
        if it.get("map_ids") is not None:
            mids = it["map_ids"]
            _need(isinstance(mids, list) and mids and all(type(m) is int for m in mids), "catalog item map_ids invalid", "bad_item")
        if it.get("scheme_id") is not None:
            _need(isinstance(it["scheme_id"], str) and it["scheme_id"], "catalog item scheme_id invalid", "bad_item")
        if it.get("scheme_version") is not None:
            _need(type(it["scheme_version"]) is int and it["scheme_version"] >= 1, "catalog item scheme_version invalid", "bad_item")
        if it.get("board_rows") is not None or it.get("board_cols") is not None:
            _need(type(it.get("board_rows")) is int and type(it.get("board_cols")) is int
                  and it["board_rows"] > 0 and it["board_cols"] > 0, "catalog item board geometry invalid", "bad_item")
        if it.get("geometry") is not None:
            _need(_geometry_pair(it.get("geometry")) is not None, "catalog item geometry invalid", "bad_item")
        if "simulation_only" in it:
            _need(type(it["simulation_only"]) is bool, "catalog item simulation_only invalid", "bad_item")
        if it.get("capabilities_required") is not None:
            _need(type(it["capabilities_required"]) is int and it["capabilities_required"] >= 0, "catalog item capabilities_required invalid", "bad_item")
        for key in ("board_status", "support"):
            if it.get(key) is not None:
                _need(isinstance(it[key], str) and it[key].strip(), "catalog item %s invalid" % key, "bad_item")
        assets = it.get("assets")
        _need(isinstance(assets, list) and assets, "catalog assets required", "bad_asset")
        names = set()
        for a in assets:
            _need(isinstance(a, dict), "catalog asset must be an object", "bad_asset")
            fn = a.get("filename")
            _need(isinstance(fn, str) and fn.lower().endswith(".arboard") and Path(fn).name == fn
                  and "/" not in fn and "\\" not in fn and not fn.startswith("."), "catalog asset filename unsafe", "unsafe_filename")
            _need(fn.casefold() not in names, "duplicate catalog asset filename", "duplicate_asset")
            names.add(fn.casefold())
            for tok in _version_tokens(fn, filename=True):
                if parse_semver(tok) is not None and tok != it["version"]:
                    raise ComponentError("catalog asset filename version conflicts with item version", "tag_conflict")
            _need(isinstance(a.get("url"), str) and a["url"], "catalog asset url required", "bad_asset")
            _need(type(a.get("bytes")) is int and 0 < a["bytes"] <= MAX_ARCHIVE_BYTES, "catalog asset bytes invalid", "bad_size")
            _need(isinstance(a.get("sha256"), str) and re.fullmatch(r"[0-9a-fA-F]{64}", a["sha256"]), "catalog asset sha256 invalid", "bad_sha")
            _need(a.get("format") == "arboard", "catalog asset format must be arboard", "bad_asset")
            for k in ("os", "arch", "install_form"):
                if a.get(k) is not None:
                    _need(isinstance(a[k], str) and a[k], "catalog asset %s invalid" % k, "bad_asset")
            if "revoked" in a:
                _need(type(a["revoked"]) is bool, "catalog asset revoked must be boolean", "bad_asset")
    rev = doc.get("revoked", [])
    _need(isinstance(rev, list), "component catalog revoked must be a list", "bad_revoked")
    for r in rev:
        _need(isinstance(r, dict) and isinstance(r.get("id"), str) and isinstance(r.get("version"), str)
              and parse_semver(r["version"]) is not None, "component catalog revoked entry invalid", "bad_revoked")
        _need(r.get("channel") in (None, "stable", "beta", "test"), "component catalog revoked channel invalid", "bad_revoked")
    return doc


def catalog_digest(doc):
    """ZH: 目录载荷的稳定摘要（与序号一起用于旧目录重放/同序号突变判断）。
    EN: Stable digest of a catalog payload (paired with the sequence to detect replay or same-sequence mutation)."""
    return hashlib.sha256(json.dumps(doc, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()


def catalog_sequence_guard(previous, incoming):
    """ZH: 拒绝比重启前/已验证缓存更旧的序号，以及同序号不同内容的目录；返回新目录摘要。
    EN: Reject a sequence older than the previously verified cache and same-sequence content mutations; return the new catalog digest."""
    if previous is not None:
        old_seq = int(previous.get("sequence", 0) or 0)
        new_seq = int(incoming.get("sequence", 0) or 0)
        if new_seq < old_seq:
            raise ComponentError("older catalog sequence than already verified cache", "catalog_rollback")
        if new_seq == old_seq and catalog_digest(previous) != catalog_digest(incoming):
            raise ComponentError("same sequence with different catalog content", "catalog_conflict")
    return catalog_digest(incoming)


def component_catalog_item_state(doc, item):
    """ZH: 条目安装资格：撤回列表命中或 status 非 published 时不可安装；返回状态字符串。
    EN: Item install eligibility: a revoked entry or non-published status is not installable; returns the state string."""
    if not isinstance(item, dict):
        return "invalid"
    st = str(item.get("status", ""))
    if st == "revoked":
        return "revoked"
    for r in doc.get("revoked", []) or []:
        if isinstance(r, dict) and r.get("id") == item.get("id") and r.get("version") == item.get("version"):
            if r.get("channel") in (None, item.get("channel")):
                return "revoked"
    if st != "published":
        return st or "unknown"
    return "published"


def component_catalog_item_eligible(doc, item):
    """ZH: 只有已发布且未撤回的组件目录条目可显示为可安装。 EN: Only published, non-revoked component catalog items are installable."""
    return component_catalog_item_state(doc, item) == "published"


def component_catalog_effective_items(doc):
    """ZH: 过滤掉撤回/非发布条目；频道权限仍由安装与显示层单独判断。 EN: Drop revoked/non-published items; channel permission is still checked separately by UI and installer."""
    return [it for it in doc.get("items", []) if isinstance(it, dict) and component_catalog_item_eligible(doc, it)]


class ComponentCatalogCache:
    """ZH: 组件目录磁盘缓存：保存已验证信封，重启加载时重新验签/校验/过期检查；损坏返回 error/cache_invalid，不采用。
    EN: On-disk component catalog cache: stores verified envelopes and re-verifies signature/schema/expiry on load; corruption yields error/cache_invalid and is never used."""

    def __init__(self, cache_dir, trust):
        self.dir = Path(cache_dir)
        self.trust = trust

    def path_for(self, source):
        h = hashlib.sha256(str(source).encode("utf-8")).hexdigest()[:24]
        return self.dir / ("component_catalog_" + h + ".json")

    def save(self, source, envelope, fetched_at=None):
        """ZH: 先完整验签/校验/时效检查，全部通过后才写临时文件并原子替换；无效输入抛出错误且保留旧缓存文件。
        EN: Verify signature/schema/expiry first; only after all checks pass write a temp file and atomically replace; invalid input raises and keeps the previous cache file untouched."""
        from .software_update import verify_software_envelope, _utc
        _need(isinstance(source, str) and source, "component cache source missing", "no_source")
        _pb, payload = verify_software_envelope(envelope, self.trust)
        payload = validate_component_catalog(payload)
        if _utc(payload["expires_at"]) <= datetime.now(timezone.utc):
            raise ComponentError("component catalog has expired", "expired_catalog")
        rec = {"source": str(source), "fetched_at": fetched_at if fetched_at is not None else time.time(),
               "sequence": int(payload.get("sequence", 0) or 0), "digest": catalog_digest(payload), "envelope": envelope}
        self.dir.mkdir(parents=True, exist_ok=True)
        p = self.path_for(source)
        tmp = p.with_suffix(".tmp-" + uuid.uuid4().hex[:8])
        try:
            tmp.write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, p)
        finally:
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass
        return p

    def load(self, source, now=None):
        """ZH: 返回 {state: missing|valid|error, catalog, envelope, sequence, digest, reason}；损坏绝不降级为可用。
        EN: Returns {state: missing|valid|error, catalog, envelope, sequence, digest, reason}; corruption never degrades to usable."""
        p = self.path_for(source)
        if not p.is_file():
            return {"state": "missing", "catalog": None, "envelope": None, "sequence": 0, "digest": "", "reason": ""}
        try:
            from .software_update import verify_software_envelope
            rec = json.loads(p.read_text(encoding="utf-8"))
            if rec.get("source") != str(source):
                raise ValueError("cache source mismatch")
            _pb, payload = verify_software_envelope(rec["envelope"], self.trust)
            payload = validate_component_catalog(payload)
            from .software_update import _utc
            if _utc(payload["expires_at"]) <= (now or datetime.now(timezone.utc)):
                raise ValueError("cached component catalog expired")
            return {"state": "valid", "catalog": payload, "envelope": rec["envelope"],
                    "sequence": int(payload.get("sequence", 0) or 0), "digest": catalog_digest(payload), "reason": ""}
        except Exception as exc:
            return {"state": "error", "catalog": None, "envelope": None, "sequence": 0, "digest": "",
                    "reason": "cache_invalid", "detail": str(exc)}

    def valid_entries(self, now=None):
        """ZH: 列出磁盘上签名/校验/时效都有效的全部目录缓存记录，用于离线首启吸收撤回知识。
        EN: List every on-disk catalog cache record that still verifies by signature/schema/expiry, for offline-start revocation absorption."""
        results = []
        if not self.dir.is_dir():
            return results
        for p in sorted(self.dir.glob("component_catalog_*.json")):
            try:
                rec = json.loads(p.read_text(encoding="utf-8"))
                source = rec.get("source")
                if not isinstance(source, str) or not source:
                    continue
                res = self.load(source, now=now)
                if res.get("state") == "valid":
                    results.append({"source": source, **res})
            except Exception:
                continue
        return results


def firmware_version_bounds(obj):
    """ZH: 解析固件版本闭区间，最高版本缺省或 null 表示无上限；返回 (min, max, valid)。
    EN: Parse inclusive firmware bounds; absent or null max means no declared upper bound; returns (min, max, valid)."""
    if not isinstance(obj, dict):
        return None, None, False
    fmin, fmax = obj.get("firmware_min"), obj.get("firmware_max")
    if fmin is not None and (not isinstance(fmin, str) or parse_semver(fmin) is None):
        return None, None, False
    if fmax is not None:
        if not isinstance(fmax, str) or parse_semver(fmax) is None:
            return None, None, False
        if fmin is not None and parse_semver(fmin) > parse_semver(fmax):
            return None, None, False
    return fmin, fmax, True


def _range_bounds_simple(value):
    # ZH: 统一目录协议范围写法为 (min,max) 字符串对；不合法返回 None。 EN: Normalise catalog protocol ranges to a (min,max) string pair; invalid returns None.
    if value is None:
        return None
    try:
        if isinstance(value, dict):
            return (str(value.get("min", value.get("max"))), str(value.get("max", value.get("min"))))
        if isinstance(value, (list, tuple)) and len(value) == 2:
            return (str(value[0]), str(value[1]))
        if isinstance(value, str):
            if "-" in value:
                a, b = value.split("-", 1)
                return (a, b)
            return (value, value)
    except Exception:
        return None
    return None


def package_matches_catalog_item(ctx, item):
    """ZH: 将已验签/验摘要的组件上下文与所选目录项交叉核对；返回 (ok, 差异代码列表)。
    EN: Cross-check a verified component context against the selected catalog item; returns (ok, list of mismatch codes)."""
    reasons = []
    if not isinstance(ctx, dict) or not isinstance(item, dict):
        return False, ["bad_input"]
    board = ctx.get("board") or {}
    comp = ctx.get("compatibility") or {}
    if ctx.get("board_id") != item.get("board_id"):
        reasons.append("board_id")
    if ctx.get("revision") != item.get("board_revision"):
        reasons.append("revision")
    if board.get("model") != item.get("board_model"):
        reasons.append("model")
    if ctx.get("package_id") != item.get("id"):
        reasons.append("package_id")
    if ctx.get("version") != item.get("version"):
        reasons.append("version")
    if ctx.get("channel") != item.get("channel"):
        reasons.append("channel")
    board_maps = board.get("map_ids") or []
    item_maps = item.get("map_ids")
    if not isinstance(item_maps, list) or set(item_maps) != set(board_maps):
        reasons.append("map_ids")
    profiles = ctx.get("profiles") or []
    if not any(p.get("scheme_id") == item.get("scheme_id") and p.get("scheme_version") == item.get("scheme_version")
               and p.get("map_id") in (item_maps or []) for p in profiles):
        reasons.append("scheme")
    ir = _range_bounds_simple(item.get("protocol_range"))
    cr = _range_bounds_simple(comp.get("protocol_range"))
    if ir is None or cr is None or ir != cr or not _range_contains(item.get("protocol_range"), board.get("protocol")):
        reasons.append("protocol_range")
    if str(item.get("host_min")) != str(comp.get("host_min", "1.0.0")):
        reasons.append("host_min")
    if (item.get("host_max") is None and comp.get("host_max") is not None) or (item.get("host_max") is not None and comp.get("host_max") != item.get("host_max")):
        reasons.append("host_max")
    imin, imax, iok = firmware_version_bounds(item)
    cmin, cmax, cok = firmware_version_bounds(comp)
    if not iok or not cok or imin != cmin or imax != cmax:
        reasons.append("firmware_range")
    return (not reasons), reasons


def fetch_component_catalog(source, *, trust, fetcher=None, allow_network=False, timeout=5.0,
                           previous_sequence=None, previous_digest=None, return_envelope=False):
    """ZH: 读取并验证签名板卡组件目录（本地文件或 HTTPS）；未授权联网时绝不发出网络请求。
    EN: Read and verify a signed board-component catalog (local file or HTTPS); no network request is made without authorisation."""
    src = str(source or "")
    _need(bool(src), "no component catalog source", "no_source")
    low = src.lower()
    if low.startswith("http://"):
        raise ComponentError("plain HTTP is not allowed", "insecure_source")
    if low.startswith("https://"):
        if not allow_network:
            raise ComponentError("network access is not allowed", "no_network")
        if fetcher is not None:
            data = fetcher(src)
        else:
            from .firmware_service import fetch_url
            data = fetch_url(src, timeout=timeout, max_bytes=2_000_000)
    else:
        if fetcher is not None:
            data = fetcher(src)
        else:
            p = Path(src[7:] if low.startswith("file:") else src)
            try:
                data = p.read_bytes()
            except OSError as exc:
                raise ComponentError("cannot read component catalog: " + str(exc), "read_failed") from exc
            _need(len(data) <= 2_000_000, "component catalog too large", "too_large")
    if isinstance(data, (bytes, bytearray)):
        try:
            env = json.loads(bytes(data).decode("utf-8"), object_pairs_hook=F._no_dup_keys)
        except Exception as exc:
            raise ComponentError("component catalog is not valid UTF-8 JSON", "bad_json") from exc
    else:
        env = data
    from .software_update import verify_software_envelope
    try:
        _pb, payload = verify_software_envelope(env, trust)
    except F.TrustError as exc:
        raise ComponentError("component catalog signature/trust rejected: " + str(exc), getattr(exc, "code", "trust_error")) from exc
    payload = validate_component_catalog(payload)
    from .software_update import _utc
    if datetime.now(timezone.utc) >= _utc(payload["expires_at"]):
        raise ComponentError("component catalog has expired", "expired_catalog")
    digest = catalog_digest(payload)
    if previous_sequence is not None and int(payload.get("sequence", 0) or 0) < int(previous_sequence):
        raise ComponentError("older catalog sequence than already verified cache", "catalog_rollback")
    if previous_sequence is not None and int(payload.get("sequence", 0) or 0) == int(previous_sequence) and previous_digest and digest != previous_digest:
        raise ComponentError("same sequence with different catalog content", "catalog_conflict")
    if return_envelope:
        return payload, env
    return payload
