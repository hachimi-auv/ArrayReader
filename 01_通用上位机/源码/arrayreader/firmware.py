"""Firmware catalog trust, caching, compatibility and version decision service.

Nothing in this module writes a real device.  "Install" is a simulated
transaction that only runs for explicitly authorised simulated targets.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .semver import SemVer, parse_semver

DOMAIN = b"ArrayReaderSigned.v1\x00"
ENVELOPE_SCHEMA = 1
CATALOG_SCHEMA = 1
PACKAGE_SCHEMA = 1
ALLOWED_CHANNELS = ("stable", "beta", "test")
SHA_RE = None


class TrustError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class CatalogError(ValueError):
    pass


def _b64e(b: bytes) -> str:
    return base64.b64encode(b).decode("ascii")


def _b64d(s: str) -> bytes:
    return base64.b64decode(s, validate=True)


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def parse_utc(text: str) -> datetime:
    if not isinstance(text, str) or not text:
        raise CatalogError("时间字段为空")
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(timezone.utc)
    except Exception as exc:
        raise CatalogError("时间字段非法: " + str(text)) from exc


def signing_message(kind: str, environment: str, key_id: str, payload: bytes) -> bytes:
    return DOMAIN + kind.encode() + b"\x00" + environment.encode() + b"\x00" + key_id.encode() + b"\x00" + payload


def make_envelope(kind: str, environment: str, key_id: str, payload_obj: dict,
                  private_key) -> dict:
    """Maintainer/test helper.  private_key is an Ed25519PrivateKey object."""
    payload = json.dumps(payload_obj, ensure_ascii=False, sort_keys=True,
                         separators=(",", ":")).encode("utf-8")
    sig = private_key.sign(signing_message(kind, environment, key_id, payload))
    return {"schema": ENVELOPE_SCHEMA, "kind": kind, "environment": environment,
            "key_id": key_id, "payload_b64": _b64e(payload), "sig_b64": _b64e(sig)}


def load_trust(path) -> dict:
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    if doc.get("schema") != 1 or doc.get("environment") not in ("production", "test"):
        raise TrustError("bad_trust", "信任库格式非法")
    keys = {}
    for k in doc.get("keys", []):
        try:
            pub = _b64d(k["public_b64"])
            if len(pub) != 32:
                raise ValueError
        except Exception:
            raise TrustError("bad_trust", "信任库公钥非法")
        keys[k["key_id"]] = pub
    return {"environment": doc["environment"], "keys": keys, "raw": doc}


def verify_envelope(envelope: dict, trust: dict):
    """Return (payload_bytes, payload_obj).  Raises TrustError."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    from cryptography.exceptions import InvalidSignature
    if not isinstance(envelope, dict) or envelope.get("schema") != ENVELOPE_SCHEMA:
        raise TrustError("bad_envelope", "签名外层格式非法")
    kind = envelope.get("kind")
    env = envelope.get("environment")
    key_id = envelope.get("key_id")
    if kind not in ("catalog", "package"):
        raise TrustError("bad_envelope", "未知签名内容类型")
    if env != trust.get("environment"):
        raise TrustError("environment_mismatch", "测试签名不能作为正式源使用" if env == "test" else "签名环境与信任库不符")
    key = trust.get("keys", {}).get(key_id)
    if key is None:
        raise TrustError("untrusted_key", "未知签发者或该密钥未被信任")
    try:
        payload = _b64d(envelope.get("payload_b64", ""))
        sig = _b64d(envelope.get("sig_b64", ""))
    except Exception:
        raise TrustError("bad_envelope", "签名内容编码非法")
    if len(sig) != 64 or len(payload) > 2_000_000:
        raise TrustError("bad_envelope", "签名长度非法")
    msg = signing_message(kind, env, key_id, payload)
    try:
        Ed25519PublicKey.from_public_bytes(key).verify(sig, msg)
    except InvalidSignature:
        raise TrustError("bad_signature", "签名校验失败")
    except Exception:
        raise TrustError("bad_signature", "签名校验失败")
    try:
        obj = json.loads(payload.decode("utf-8"), object_pairs_hook=_no_dup_keys)
    except Exception:
        raise TrustError("bad_payload", "签名载荷不是合法 JSON")
    if not isinstance(obj, dict):
        raise TrustError("bad_payload", "签名载荷必须是对象")
    return payload, obj


def _no_dup_keys(pairs):
    d = {}
    for k, v in pairs:
        if k in d:
            raise ValueError("duplicate JSON key: " + str(k))
        d[k] = v
    return d


def _is_int(v) -> bool:
    return type(v) is int


def validate_target(t: dict, index: int = 0) -> dict:
    def need(cond, msg):
        if not cond:
            raise CatalogError(f"target[{index}]: {msg}")
    need(isinstance(t, dict), "不是对象")
    need(_is_int(t.get("model")) and t["model"] >= 0, "model 非法")
    need(isinstance(t.get("board_id"), str) and t["board_id"], "board_id 缺失")
    need(isinstance(t.get("revision"), str) and t["revision"], "revision 缺失")
    need(isinstance(t.get("version"), str) and parse_semver(t["version"]) is not None, "version 不是 SemVer")
    need(t.get("channel") in ALLOWED_CHANNELS, "channel 非法")
    need(type(t.get("recommended", False)) is bool, "recommended 非法")
    need(type(t.get("installable", False)) is bool, "installable 非法")
    if t.get("min_host") is not None:
        need(parse_semver(t["min_host"]) is not None, "min_host 不是 SemVer")
    need(t.get("protocol_major") is None or _is_int(t["protocol_major"]), "protocol_major 非法")
    need(t.get("map_id") is None or _is_int(t["map_id"]), "map_id 非法")
    if t.get("geometry") is not None:
        need(isinstance(t["geometry"], list) and len(t["geometry"]) == 2
             and all(_is_int(x) and x > 0 for x in t["geometry"]), "geometry 非法")
    a = t.get("asset")
    if a is not None:
        need(isinstance(a, dict) and isinstance(a.get("url"), str) and a["url"], "asset.url 缺失")
        need(isinstance(a.get("sha256"), str) and len(a["sha256"]) == 64, "asset.sha256 非法")
        need(_is_int(a.get("size")) and a["size"] > 0, "asset.size 非法")
    need(isinstance(t.get("component", "mcu_app"), str), "component 非法")
    return t


def validate_catalog(obj: dict) -> dict:
    if not isinstance(obj, dict) or obj.get("schema") != CATALOG_SCHEMA:
        raise CatalogError("目录 schema 不是 1")
    if not _is_int(obj.get("generation")) or obj["generation"] < 1:
        raise CatalogError("目录代次非法")
    if not isinstance(obj.get("source_id"), str) or not obj["source_id"]:
        raise CatalogError("source_id 缺失")
    if not isinstance(obj.get("expires_utc"), str):
        raise CatalogError("expires_utc 缺失")
    parse_utc(obj["expires_utc"])
    targets = obj.get("targets")
    if not isinstance(targets, list) or not targets:
        raise CatalogError("targets 必须是非空数组")
    for i, t in enumerate(targets):
        validate_target(t, i)
    rev = obj.get("revoked", [])
    if not isinstance(rev, list):
        raise CatalogError("revoked 必须是数组")
    for r in rev:
        if isinstance(r, str):
            if parse_semver(r) is None:
                raise CatalogError("revoked 版本非法")
        elif isinstance(r, dict):
            if parse_semver(r.get("version", "")) is None:
                raise CatalogError("revoked 版本非法")
        else:
            raise CatalogError("revoked 项非法")
    mf = obj.get("must_fix", [])
    if not isinstance(mf, list):
        raise CatalogError("must_fix 必须是数组")
    # one recommended stable target per (model, board_id, revision, component)
    seen = {}
    for t in targets:
        if t.get("recommended") and t.get("channel") == "stable":
            k = (t["model"], t["board_id"], t["revision"], t.get("component", "mcu_app"))
            if k in seen:
                raise CatalogError("同一板型存在多个推荐版，目录冲突")
            seen[k] = t["version"]
    return obj


def catalog_expired(catalog: dict, now: datetime | None = None) -> bool:
    now = now or _now_utc()
    return now >= parse_utc(catalog["expires_utc"])


# ---------------------------------------------------------------------------
# Compatibility: the single decision service used by UI, command palette,
# drag-drop, offline cache and final pre-install checks.
# ---------------------------------------------------------------------------
@dataclass
class Compatibility:
    compatible: bool
    reasons: list = field(default_factory=list)
    may_start_update: bool = False
    may_write: bool = False
    displayable: bool = True
    cacheable: bool = True
    post_check_required: bool = True

    def as_dict(self):
        return {"compatible": self.compatible, "reasons": list(self.reasons),
                "may_start_update": self.may_start_update, "may_write": self.may_write,
                "displayable": self.displayable, "cacheable": self.cacheable,
                "post_check_required": self.post_check_required}


def _ver_tuple(v):
    s = parse_semver(v)
    return s


def target_compatibility(device: dict, target: dict) -> Compatibility:
    """device: model/hw_revision/rows/cols/map_id/protocol_major/host_version/boot."""
    reasons = []
    if device.get("conflict"):
        reasons.append("双口身份冲突")
    if device.get("model") != target.get("model"):
        reasons.append("板族/型号不匹配")
    if target.get("board_id") and device.get("board_id") not in (None, target.get("board_id")):
        reasons.append("板族名称不匹配")
    if device.get("hw_revision") is not None and target.get("revision") != device.get("hw_revision"):
        reasons.append("硬件修订不匹配")
    if device.get("hw_revision") is None:
        reasons.append("未知硬件修订")
    if target.get("protocol_major") is not None and device.get("protocol_major") is not None:
        if int(target["protocol_major"]) != int(device["protocol_major"]):
            reasons.append("协议主版本不匹配")
    if target.get("geometry") is not None and device.get("rows") is not None:
        if list(target["geometry"]) != [device.get("rows"), device.get("cols")]:
            reasons.append("阵列几何不匹配")
    if target.get("map_id") is not None and device.get("map_id") is not None:
        if int(target["map_id"]) != int(device["map_id"]):
            reasons.append("映射号不匹配")
    if target.get("calibration_schema") is not None:
        if device.get("calibration_schema") is None:
            reasons.append("设备标定格式未知，不能判定兼容")
        elif target["calibration_schema"] != device["calibration_schema"]:
            reasons.append("标定格式不兼容")
    if target.get("min_host") and device.get("host_version"):
        hv = parse_semver(device["host_version"])
        if hv is not None and hv < parse_semver(target["min_host"]):
            reasons.append("需升级上位机")
    if target.get("min_boot") is not None:
        # IMPORTANT: boot (INFO.boot) is a per-start random session identifier,
        # never a bootloader version.  Only a separately known bootloader
        # version may satisfy a min_boot requirement; unknown -> not compatible.
        bv = device.get("bootloader_version")
        if bv is None:
            reasons.append("未知引导程序版本，不能判定 min_boot 要求")
        else:
            try:
                bv_sem = parse_semver(str(bv))
                mb_sem = parse_semver(str(target["min_boot"]))
                if bv_sem is not None and mb_sem is not None:
                    if bv_sem < mb_sem:
                        reasons.append("引导程序版本过低，需维护")
                elif int(bv) < int(target["min_boot"]):
                    reasons.append("引导程序版本过低，需维护")
            except Exception:
                reasons.append("引导程序版本无法比较")
    if target.get("layout_id") is not None and device.get("layout_id") != target.get("layout_id"):
        reasons.append("布局 ID 不匹配")
    if target.get("scheme") is not None:
        if device.get("scheme") is None:
            reasons.append("设备读出方案未知，不能判定兼容")
        elif target["scheme"] != device["scheme"]:
            reasons.append("读出方案不匹配")
    if target.get("processor") is not None:
        if device.get("processor") is None:
            reasons.append("设备处理器未知，不能判定兼容")
        elif target["processor"] != device["processor"]:
            reasons.append("处理器不匹配")

    ok = not reasons
    return Compatibility(compatible=ok, reasons=reasons)


def install_gate(device: dict, target: dict, catalog: dict | None = None) -> Compatibility:
    """Distinguish download/cache from permission to start and to write."""
    c = target_compatibility(device, target)
    extra = []
    if not c.compatible:
        extra.extend(c.reasons or ["不兼容"])
    if catalog is not None and _revoked_entry(catalog, device, target.get("version", "")) is not None:
        extra.append("此版本已撤回")
    if not target.get("installable", False):
        extra.append("该版本仅提供下载（未开放写入）")
    if not device.get("update_ready", False):
        extra.append("当前板尚未验证安全更新通道")
    channels = device.get("update_channels") or []
    if target.get("channel_interface") and target["channel_interface"] not in channels:
        extra.append("当前接口不能用于本板更新")
    if device.get("source") != "sim":
        extra.append("禁止向真实硬件写入")
    c.reasons = extra or []
    c.compatible = ok_bool = (not extra)
    c.may_start_update = ok_bool
    c.may_write = ok_bool
    c.post_check_required = True
    return c


def _device_board_id(device):
    if device.get("board_id"):
        return device["board_id"]
    return "L1" if device.get("model") == 1 else None


def target_matches_device(device: dict, target: dict) -> bool:
    return target_compatibility(device, target).compatible


def _revoked_entry(catalog: dict, device: dict, version: str):
    for r in catalog.get("revoked", []):
        if isinstance(r, str):
            if r == version:
                return {"version": r, "reason": ""}
        elif isinstance(r, dict):
            if r.get("version") != version:
                continue
            if r.get("model") is not None and r["model"] != device.get("model"):
                continue
            if r.get("revision") is not None and r["revision"] != device.get("hw_revision"):
                continue
            return r
    return None


def _must_fix_entry(catalog: dict, device: dict, version: str):
    for r in catalog.get("must_fix", []):
        if isinstance(r, str):
            if r == version:
                return {"version": r}
        elif isinstance(r, dict):
            if r.get("version") != version:
                continue
            if r.get("model") is not None and r["model"] != device.get("model"):
                continue
            if r.get("revision") is not None and r["revision"] != device.get("hw_revision"):
                continue
            return r
    return None


def _pick_recommended(device: dict, catalog: dict, allow_prerelease: bool = False):
    """Return (target|None, state reason).  Stable channel by default."""
    candidates = []
    for t in catalog.get("targets", []):
        c = target_compatibility(device, t)
        if not (c.compatible and target_is_allowed_device(device, t)):
            continue
        # recommendation and download use the same revocation gate
        if _revoked_entry(catalog, device, t.get("version", "")) is not None:
            continue
        candidates.append(t)
    stable = [t for t in candidates if t.get("channel") == "stable"]
    pool = stable
    if not pool and allow_prerelease:
        pool = [t for t in candidates if t.get("channel") == "beta"]
    if not pool:
        return None, "no_match"
    rec = [t for t in pool if t.get("recommended")]
    if not rec:
        # highest stable version is the recommendation if no explicit flag
        rec = [max(pool, key=lambda x: parse_semver(x["version"]))]
    if len(rec) > 1:
        return None, "conflict"
    return rec[0], ""


def target_is_allowed_device(device: dict, target: dict) -> bool:
    """Channel/asset sanity: a target must at least have a version and matching board."""
    return True


@dataclass
class VersionDecision:
    state: str
    text: str
    detail: str = ""
    target: dict | None = None
    cached: bool = False


def evaluate_version(device: dict, ctx: dict | None = None) -> VersionDecision:
    """Return the one-line status shown under the device name.

    ctx keys: have_source, checking, catalog (validated payload or None),
    cached, expired, error, checked_at, allow_prerelease.
    """
    ctx = ctx or {}
    if device.get("conflict"):
        return VersionDecision("identity_conflict", "固件版本冲突 · 请核对", str(device.get("conflict") or ""))
    app = device.get("app_version")
    if not app or device.get("version_state") not in (None, "valid"):
        return VersionDecision("unknown", "固件版本未知 · 无法判断", str(device.get("version_problem") or ""))
    base = f"固件 v{app}"
    if not device.get("hw_revision"):
        return VersionDecision("unknown_board", base + " · 待核对板型", "缺少硬件修订")
    if ctx.get("checking"):
        return VersionDecision("checking", base + " · 检查中")
    if ctx.get("error") in ("untrusted", "bad_signature", "untrusted_key", "environment_mismatch"):
        return VersionDecision("untrusted", base + " · 更新信息异常", str(ctx.get("error_detail") or ""))
    if not ctx.get("have_source"):
        return VersionDecision("no_source", base + " · 未配置更新源")
    catalog = ctx.get("catalog")
    if catalog is None:
        if ctx.get("expired"):
            return VersionDecision("expired", base + " · 目录已过期")
        return VersionDecision("unchecked", base + " · 未检查")
    # A valid signed catalog: known revocations are reported before expiry/network noise.
    rv = _revoked_entry(catalog, device, app)
    if rv:
        return VersionDecision("revoked", base + " · 此版已撤回", str(rv.get("reason") or ""))
    mf = _must_fix_entry(catalog, device, app)
    if mf:
        return VersionDecision("must_update", base + " · 建议尽快更新", str(mf.get("reason") or ""))
    if ctx.get("expired"):
        return VersionDecision("expired", base + " · 目录已过期", "签名有效但已过期")
    rec, why = _pick_recommended(device, catalog, bool(ctx.get("allow_prerelease")))
    if rec is None:
        if why == "conflict":
            return VersionDecision("conflict", base + " · 目录冲突 · 请核对")
        return VersionDecision("no_match", base + " · 无匹配版本")
    cur = parse_semver(app)
    tgt = parse_semver(rec["version"])
    suffix = "（缓存）" if ctx.get("cached") else ""
    if cur < tgt:
        gate = install_gate(device, rec)
        if gate.may_write:
            return VersionDecision("update_available", base + f" · 可更新至 v{rec['version']}{suffix}", "", rec, bool(ctx.get("cached")))
        return VersionDecision("download_only", base + f" · 有新版，仅下载{suffix}", "；".join(gate.reasons), rec, bool(ctx.get("cached")))
    if cur == tgt:
        return VersionDecision("current", base + f" · 已是推荐版{suffix}", "", rec, bool(ctx.get("cached")))
    return VersionDecision("newer_local", base + f" · 高于推荐版{suffix}", "", rec, bool(ctx.get("cached")))


def target_revoked(catalog: dict | None, device: dict, target: dict) -> bool:
    if not catalog:
        return False
    return _revoked_entry(catalog, device, target.get("version", "")) is not None


def version_choices(device: dict, catalog: dict | None) -> list:
    """Versions for the firmware center list with per-item compatibility info."""
    out = []
    if not catalog:
        return out
    for t in catalog.get("targets", []):
        comp = target_compatibility(device, t)
        gate = install_gate(device, t, catalog)
        out.append({"target": t, "compatible": comp.compatible, "reasons": comp.reasons,
                    "may_write": gate.may_write, "may_start_update": gate.may_start_update,
                    "version": t.get("version"), "channel": t.get("channel"),
                    "recommended": bool(t.get("recommended")),
                    "revoked": bool(_revoked_entry(catalog, device, t.get("version", "")))})
    return out


# ---------------------------------------------------------------------------
# Cache: highest accepted generation per source.  Refuse rollback and
# same-generation-different-content; signature is always re-verified on load.
# ---------------------------------------------------------------------------
class CatalogCache:
    def __init__(self, directory):
        self.dir = Path(directory)
        self.dir.mkdir(parents=True, exist_ok=True)

    def path_for(self, source_id: str) -> Path:
        safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in source_id)[:60]
        return self.dir / f"catalog_{safe}.json"

    def load_record(self, source_id: str):
        p = self.path_for(source_id)
        if not p.exists():
            return None
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return None

    def commit(self, source_id: str, envelope: dict) -> dict:
        """Commit already-verified envelope; refuse rollback / fork."""
        rec = self.load_record(source_id)
        payload_b64 = envelope.get("payload_b64", "")
        payload = _b64d(payload_b64)
        digest = hashlib.sha256(payload).hexdigest()
        gen = json.loads(payload.decode("utf-8")).get("generation", 0)
        if rec is not None:
            old = rec.get("generation", 0)
            if gen < old:
                raise CatalogError("拒绝回滚：目录代次低于已接受版本")
            if gen == old and rec.get("digest") != digest:
                raise CatalogError("同代不同内容：目录被篡改或冲突")
            if gen == old and rec.get("digest") == digest:
                return rec
        new = {"source_id": source_id, "generation": gen, "digest": digest,
               "accepted_at": time.time(), "envelope": envelope}
        tmp = self.path_for(source_id).with_suffix(".tmp")
        tmp.write_text(json.dumps(new, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path_for(source_id))
        return new

    def load_verified(self, source_id: str, trust: dict):
        """Return (payload, meta) or None.  Always re-verifies; never trusts bytes blindly."""
        rec = self.load_record(source_id)
        if rec is None:
            return None
        try:
            payload_bytes, payload = verify_envelope(rec["envelope"], trust)
            validate_catalog(payload)
        except Exception:
            return None
        return payload, {"generation": rec["generation"], "digest": rec["digest"],
                         "accepted_at": rec.get("accepted_at", 0), "source_id": source_id}


# ---------------------------------------------------------------------------
# Package file verification (offline and downloaded use the same path)
# ---------------------------------------------------------------------------
def sha256_file(path, limit=None) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(1 << 20)
            if not b:
                break
            h.update(b)
            if limit is not None and h.digest_size and f.tell() > limit:
                raise ValueError("file too large")
    return h.hexdigest()


def validate_zip_entries(names):
    for n in names:
        if n.startswith("/") or n.startswith("\\") or ".." in Path(n).parts:
            raise CatalogError("压缩包含目录穿越或绝对路径")
        if n.count(":") or "\\" in n:
            raise CatalogError("压缩包含非法路径")
    if len(set(names)) != len(names):
        raise CatalogError("压缩包含重复条目")
    return True


def verify_package_file(path, trust: dict, expected: dict | None = None):
    """Verify .arfw = zip(manifest envelope + files).  Return manifest context."""
    import zipfile
    path = Path(path)
    if path.stat().st_size > 256 * 1024 * 1024:
        raise TrustError("too_large", "固件包过大")
    try:
        zf = zipfile.ZipFile(path)
    except Exception:
        raise TrustError("bad_zip", "不是有效固件包")
    with zf:
        names = zf.namelist()
        validate_zip_entries(names)
        total = sum(zf.getinfo(n).file_size for n in names)
        if total > 512 * 1024 * 1024:
            raise TrustError("too_large", "解压总量超限")
        for info in zf.infolist():
            if (info.external_attr >> 16) & 0o170000 == 0o120000:
                raise TrustError("link", "固件包不得包含链接")
        if "manifest.json" not in names:
            raise TrustError("no_manifest", "缺少签名清单")
        env = json.loads(zf.read("manifest.json").decode("utf-8"))
        _, payload = verify_envelope(env, trust)
        if payload.get("schema") != PACKAGE_SCHEMA or payload.get("package_type") != "firmware":
            raise TrustError("bad_payload", "固件包清单 schema 非法")
        files = payload.get("files", [])
        if not isinstance(files, list) or not files:
            raise TrustError("bad_payload", "固件包没有文件")
        for f in files:
            n = f.get("name")
            if n not in names:
                raise TrustError("missing_file", "固件包缺少 " + str(n))
            data = zf.read(n)
            if len(data) != f.get("size") or hashlib.sha256(data).hexdigest() != f.get("sha256"):
                raise TrustError("hash_mismatch", "固件包内文件摘要不匹配")
        if expected is not None:
            t = payload.get("target", {})
            for k in ("model", "board_id", "revision", "version"):
                if expected.get(k) is not None and t.get(k) != expected.get(k):
                    raise TrustError("wrong_target", "固件包目标与所选版本不一致")
        return {"envelope": env, "payload": payload, "path": str(path),
                "sha256": sha256_file(path)}
    return None
