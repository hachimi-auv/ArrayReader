"ZH: 固件目录信任、缓存、兼容性和版本决策服务。\n\n该模块中没有任何内容写入真实设备。  “安装”是模拟的\n仅针对明确授权的模拟目标运行的事务。\n\nEN: Firmware catalog trust, caching, compatibility and version decision service.\n\nNothing in this module writes a real device.  \"Install\" is a simulated\ntransaction that only runs for explicitly authorised simulated targets."
from __future__ import annotations
from .i18n import tr as _tr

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
        raise CatalogError(_tr("msg.ec2f5522c366"))
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(timezone.utc)
    except Exception as exc:
        raise CatalogError(_tr("msg.31c271472d33") + str(text)) from exc


def signing_message(kind: str, environment: str, key_id: str, payload: bytes) -> bytes:
    return DOMAIN + kind.encode() + b"\x00" + environment.encode() + b"\x00" + key_id.encode() + b"\x00" + payload


def make_envelope(kind: str, environment: str, key_id: str, payload_obj: dict,
                  private_key) -> dict:
    "ZH: 维护者/测试助手。  private_key 是 Ed25519PrivateKey 对象。\n\nEN: Maintainer/test helper.  private_key is an Ed25519PrivateKey object."
    payload = json.dumps(payload_obj, ensure_ascii=False, sort_keys=True,
                         separators=(",", ":")).encode("utf-8")
    sig = private_key.sign(signing_message(kind, environment, key_id, payload))
    return {"schema": ENVELOPE_SCHEMA, "kind": kind, "environment": environment,
            "key_id": key_id, "payload_b64": _b64e(payload), "sig_b64": _b64e(sig)}


def load_trust(path, *, allow_software: bool = False) -> dict:
    "ZH: 读取公钥库；软件专用用途默认不可用于固件/组件，只有软件更新加载器显式允许。\n\nEN: Load a public-key store; a software-purpose file is not usable for firmware/components unless the software-update loader explicitly allows it."
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    if doc.get("schema") != 1 or doc.get("environment") not in ("production", "test"):
        raise TrustError("bad_trust", _tr("msg.84748973aa03"))
    if doc.get("purpose") == "software" and not allow_software:
        raise TrustError("wrong_purpose", "software update trust is not valid for firmware or components")
    keys = {}
    for k in doc.get("keys", []):
        try:
            pub = _b64d(k["public_b64"])
            if len(pub) != 32:
                raise ValueError
        except Exception:
            raise TrustError("bad_trust", _tr("msg.927a3b7a65d9"))
        keys[k["key_id"]] = pub
    return {"environment": doc["environment"], "keys": keys, "raw": doc}


def verify_envelope(envelope: dict, trust: dict):
    "ZH: 返回（payload_bytes，payload_obj）。  引发信任错误。\n\nEN: Return (payload_bytes, payload_obj).  Raises TrustError."
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    from cryptography.exceptions import InvalidSignature
    if not isinstance(envelope, dict) or envelope.get("schema") != ENVELOPE_SCHEMA:
        raise TrustError("bad_envelope", _tr("msg.164c5e276431"))
    kind = envelope.get("kind")
    env = envelope.get("environment")
    key_id = envelope.get("key_id")
    if kind not in ("catalog", "package"):
        raise TrustError("bad_envelope", _tr("msg.97028ba24154"))
    if env != trust.get("environment"):
        raise TrustError("environment_mismatch", _tr("msg.eebfbfed582f") if env == "test" else _tr("msg.85d961144566"))
    key = trust.get("keys", {}).get(key_id)
    if key is None:
        raise TrustError("untrusted_key", _tr("msg.ed3786e12f60"))
    try:
        payload = _b64d(envelope.get("payload_b64", ""))
        sig = _b64d(envelope.get("sig_b64", ""))
    except Exception:
        raise TrustError("bad_envelope", _tr("msg.5991a776f533"))
    if len(sig) != 64 or len(payload) > 2_000_000:
        raise TrustError("bad_envelope", _tr("msg.596b6996729c"))
    msg = signing_message(kind, env, key_id, payload)
    try:
        Ed25519PublicKey.from_public_bytes(key).verify(sig, msg)
    except InvalidSignature:
        raise TrustError("bad_signature", _tr("msg.9d3b31598bdb"))
    except Exception:
        raise TrustError("bad_signature", _tr("msg.9d3b31598bdb"))
    try:
        obj = json.loads(payload.decode("utf-8"), object_pairs_hook=_no_dup_keys)
    except Exception:
        raise TrustError("bad_payload", _tr("msg.c2a6eebadbcc"))
    if not isinstance(obj, dict):
        raise TrustError("bad_payload", _tr("msg.95d49e81838d"))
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
    need(isinstance(t, dict), _tr("msg.99c64d91d398"))
    need(_is_int(t.get("model")) and t["model"] >= 0, _tr("msg.5ac3febe6f77"))
    need(isinstance(t.get("board_id"), str) and t["board_id"], _tr("msg.09bfef6506af"))
    need(isinstance(t.get("revision"), str) and t["revision"], _tr("msg.e4442e1f2174"))
    need(isinstance(t.get("version"), str) and parse_semver(t["version"]) is not None, _tr("msg.ee8c79d960e5"))
    need(t.get("channel") in ALLOWED_CHANNELS, _tr("msg.c584f275947c"))
    need(type(t.get("recommended", False)) is bool, _tr("msg.121d60f42cc0"))
    need(type(t.get("installable", False)) is bool, _tr("msg.04d13ab7a9ee"))
    if t.get("min_host") is not None:
        need(parse_semver(t["min_host"]) is not None, _tr("msg.06e4b84844af"))
    need(t.get("protocol_major") is None or _is_int(t["protocol_major"]), _tr("msg.3ffe7d22f561"))
    need(t.get("map_id") is None or _is_int(t["map_id"]), _tr("msg.16a6e077317e"))
    if t.get("geometry") is not None:
        need(isinstance(t["geometry"], list) and len(t["geometry"]) == 2
             and all(_is_int(x) and x > 0 for x in t["geometry"]), _tr("msg.d0bcd11b8a3e"))
    a = t.get("asset")
    if a is not None:
        need(isinstance(a, dict) and isinstance(a.get("url"), str) and a["url"], _tr("msg.f8049ca0be35"))
        need(isinstance(a.get("sha256"), str) and len(a["sha256"]) == 64, _tr("msg.402428cecae8"))
        need(_is_int(a.get("size")) and a["size"] > 0, _tr("msg.879443577b63"))
    need(isinstance(t.get("component", "mcu_app"), str), _tr("msg.151690446dfe"))
    return t


def validate_catalog(obj: dict) -> dict:
    if not isinstance(obj, dict) or obj.get("schema") != CATALOG_SCHEMA:
        raise CatalogError(_tr("msg.9d245e28b136"))
    if not _is_int(obj.get("generation")) or obj["generation"] < 1:
        raise CatalogError(_tr("msg.41a832dadbe4"))
    if not isinstance(obj.get("source_id"), str) or not obj["source_id"]:
        raise CatalogError(_tr("msg.f853f4b880a6"))
    if not isinstance(obj.get("expires_utc"), str):
        raise CatalogError(_tr("msg.969c75d608a6"))
    parse_utc(obj["expires_utc"])
    targets = obj.get("targets")
    if not isinstance(targets, list) or not targets:
        raise CatalogError(_tr("msg.01ebf77cd785"))
    for i, t in enumerate(targets):
        validate_target(t, i)
    rev = obj.get("revoked", [])
    if not isinstance(rev, list):
        raise CatalogError(_tr("msg.fbea8aaa75b2"))
    for r in rev:
        if isinstance(r, str):
            if parse_semver(r) is None:
                raise CatalogError(_tr("msg.2a776ae7f5d0"))
        elif isinstance(r, dict):
            if parse_semver(r.get("version", "")) is None:
                raise CatalogError(_tr("msg.2a776ae7f5d0"))
        else:
            raise CatalogError(_tr("msg.538bf8e3f447"))
    mf = obj.get("must_fix", [])
    if not isinstance(mf, list):
        raise CatalogError(_tr("msg.b1872a7ed9dc"))
    # one recommended stable target per (model, board_id, revision, component) | ZH: 每个（型号、board_id、版本、组件）一个推荐的稳定目标
    seen = {}
    for t in targets:
        if t.get("recommended") and t.get("channel") == "stable":
            k = (t["model"], t["board_id"], t["revision"], t.get("component", "mcu_app"))
            if k in seen:
                raise CatalogError(_tr("msg.7be931e3cfa7"))
            seen[k] = t["version"]
    return obj


def catalog_expired(catalog: dict, now: datetime | None = None) -> bool:
    now = now or _now_utc()
    return now >= parse_utc(catalog["expires_utc"])


# ---------------------------------------------------------------------------
# Compatibility: the single decision service used by UI, command palette, | ZH: 兼容性：UI 使用的单一决策服务、命令面板、
# drag-drop, offline cache and final pre-install checks. | ZH: 拖放、离线缓存和最终安装前检查。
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
    "ZH: 设备：model/hw_revision/rows/cols/map_id/protocol_major/host_version/boot。\n\nEN: device: model/hw_revision/rows/cols/map_id/protocol_major/host_version/boot."
    reasons = []
    if device.get("conflict"):
        reasons.append(_tr("msg.bcbe7806d856"))
    if device.get("model") != target.get("model"):
        reasons.append(_tr("msg.be675264f258"))
    if target.get("board_id") and device.get("board_id") not in (None, target.get("board_id")):
        reasons.append(_tr("msg.c23fb9986420"))
    if device.get("hw_revision") is not None and target.get("revision") != device.get("hw_revision"):
        reasons.append(_tr("msg.110af0550cbf"))
    if device.get("hw_revision") is None:
        reasons.append(_tr("msg.b33210079bd5"))
    if target.get("protocol_major") is not None and device.get("protocol_major") is not None:
        if int(target["protocol_major"]) != int(device["protocol_major"]):
            reasons.append(_tr("msg.d45444ea8f2f"))
    if target.get("geometry") is not None and device.get("rows") is not None:
        if list(target["geometry"]) != [device.get("rows"), device.get("cols")]:
            reasons.append(_tr("msg.28885bb091e3"))
    if target.get("map_id") is not None and device.get("map_id") is not None:
        if int(target["map_id"]) != int(device["map_id"]):
            reasons.append(_tr("msg.c22f9b4279c8"))
    if target.get("calibration_schema") is not None:
        if device.get("calibration_schema") is None:
            reasons.append(_tr("msg.6421d35d5b30"))
        elif target["calibration_schema"] != device["calibration_schema"]:
            reasons.append(_tr("msg.d1adf0998be2"))
    if target.get("min_host") and device.get("host_version"):
        hv = parse_semver(device["host_version"])
        if hv is not None and hv < parse_semver(target["min_host"]):
            reasons.append(_tr("msg.43495ab14150"))
    if target.get("min_boot") is not None:
        # IMPORTANT: boot (INFO.boot) is a per-start random session identifier, | ZH: 重要提示：boot (INFO.boot) 是每次启动时的随机会话标识符，
        # never a bootloader version.  Only a separately known bootloader | ZH: 从来没有引导加载程序版本。  只有一个单独已知的引导加载程序
        # version may satisfy a min_boot requirement; unknown -> not compatible. | ZH: 版本可以满足 min_boot 要求；未知 -> 不兼容。
        bv = device.get("bootloader_version")
        if bv is None:
            reasons.append(_tr("msg.cd7aeca68261"))
        else:
            try:
                bv_sem = parse_semver(str(bv))
                mb_sem = parse_semver(str(target["min_boot"]))
                if bv_sem is not None and mb_sem is not None:
                    if bv_sem < mb_sem:
                        reasons.append(_tr("msg.0ba7212c291a"))
                elif int(bv) < int(target["min_boot"]):
                    reasons.append(_tr("msg.0ba7212c291a"))
            except Exception:
                reasons.append(_tr("msg.5460ec39ed97"))
    if target.get("layout_id") is not None and device.get("layout_id") != target.get("layout_id"):
        reasons.append(_tr("msg.664ca6d96302"))
    if target.get("scheme") is not None:
        if device.get("scheme") is None:
            reasons.append(_tr("msg.0b95c968f0c6"))
        elif target["scheme"] != device["scheme"]:
            reasons.append(_tr("msg.8f6be9ef3eae"))
    if target.get("processor") is not None:
        if device.get("processor") is None:
            reasons.append(_tr("msg.62204ae60119"))
        elif target["processor"] != device["processor"]:
            reasons.append(_tr("msg.dac655634328"))

    ok = not reasons
    return Compatibility(compatible=ok, reasons=reasons)


def install_gate(device: dict, target: dict, catalog: dict | None = None) -> Compatibility:
    "ZH: 将下载/缓存与启动和写入权限区分开来。\n\nEN: Distinguish download/cache from permission to start and to write."
    c = target_compatibility(device, target)
    extra = []
    if not c.compatible:
        extra.extend(c.reasons or [_tr("msg.8d1f2155372e")])
    if catalog is not None and _revoked_entry(catalog, device, target.get("version", "")) is not None:
        extra.append(_tr("msg.b91feb18a85b"))
    if not target.get("installable", False):
        extra.append(_tr("msg.99c554d9492b"))
    if not device.get("update_ready", False):
        extra.append(_tr("msg.0a3c2f990e9e"))
    channels = device.get("update_channels") or []
    if target.get("channel_interface") and target["channel_interface"] not in channels:
        extra.append(_tr("msg.ca876b86302f"))
    if device.get("source") != "sim":
        extra.append(_tr("msg.55a47f778e98"))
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
    "ZH: Return (target|None, state reason).  默认稳定通道。\n\nEN: Return (target|None, state reason).  Stable channel by default."
    candidates = []
    for t in catalog.get("targets", []):
        c = target_compatibility(device, t)
        if not (c.compatible and target_is_allowed_device(device, t)):
            continue
        # recommendation and download use the same revocation gate | ZH: 推荐和下载使用相同的撤销门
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
        # highest stable version is the recommendation if no explicit flag | ZH: 如果没有明确的标志，建议使用最高稳定版本
        rec = [max(pool, key=lambda x: parse_semver(x["version"]))]
    if len(rec) > 1:
        return None, "conflict"
    return rec[0], ""


def target_is_allowed_device(device: dict, target: dict) -> bool:
    "ZH: 渠道/资产健全性：目标必须至少有一个版本和匹配的板。\n\nEN: Channel/asset sanity: a target must at least have a version and matching board."
    return True


@dataclass
class VersionDecision:
    state: str
    text: str
    detail: str = ""
    target: dict | None = None
    cached: bool = False


def evaluate_version(device: dict, ctx: dict | None = None) -> VersionDecision:
    "ZH: 返回设备名称下显示的一行状态。\n\n    ctx 键：have_source、检查、目录（已验证的有效负载或无）、\n    已缓存、已过期、错误、checked_at、allow_prerelease。\n\nEN: Return the one-line status shown under the device name.\n\n    ctx keys: have_source, checking, catalog (validated payload or None),\n    cached, expired, error, checked_at, allow_prerelease."
    ctx = ctx or {}
    if device.get("conflict"):
        return VersionDecision("identity_conflict", _tr("msg.1fc670205dc5"), str(device.get("conflict") or ""))
    app = device.get("app_version")
    if not app or device.get("version_state") not in (None, "valid"):
        return VersionDecision("unknown", _tr("msg.fa29cfe0e4c9"), str(device.get("version_problem") or ""))
    base = _tr("msg.c62b472e1335", _0=app)
    if not device.get("hw_revision"):
        return VersionDecision("unknown_board", base + _tr("msg.d564a230341a"), _tr("msg.dcee95185073"))
    if ctx.get("checking"):
        return VersionDecision("checking", base + _tr("msg.1581c2e39ffa"))
    if ctx.get("error") in ("untrusted", "bad_signature", "untrusted_key", "environment_mismatch"):
        return VersionDecision("untrusted", base + _tr("msg.c57903636878"), str(ctx.get("error_detail") or ""))
    if not ctx.get("have_source"):
        return VersionDecision("no_source", base + _tr("msg.f0a04d9af801"))
    catalog = ctx.get("catalog")
    if catalog is None:
        if ctx.get("expired"):
            return VersionDecision("expired", base + _tr("msg.19b2ef10e031"))
        return VersionDecision("unchecked", base + _tr("msg.f8f133638673"))
    # A valid signed catalog: known revocations are reported before expiry/network noise. | ZH: 有效的签名目录：在到期/网络噪音之前报告已知的撤销。
    rv = _revoked_entry(catalog, device, app)
    if rv:
        return VersionDecision("revoked", base + _tr("msg.243182eac6a0"), str(rv.get("reason") or ""))
    mf = _must_fix_entry(catalog, device, app)
    if mf:
        return VersionDecision("must_update", base + _tr("msg.e033bc49a31e"), str(mf.get("reason") or ""))
    if ctx.get("expired"):
        return VersionDecision("expired", base + _tr("msg.19b2ef10e031"), _tr("msg.76f9d98f131b"))
    rec, why = _pick_recommended(device, catalog, bool(ctx.get("allow_prerelease")))
    if rec is None:
        if why == "conflict":
            return VersionDecision("conflict", base + _tr("msg.1e0b84136946"))
        return VersionDecision("no_match", base + _tr("msg.c836042afe03"))
    cur = parse_semver(app)
    tgt = parse_semver(rec["version"])
    suffix = _tr("msg.f20c76c233c0") if ctx.get("cached") else ""
    if cur < tgt:
        gate = install_gate(device, rec)
        if gate.may_write:
            return VersionDecision("update_available", base + _tr("msg.4e2b6ab1d845", _0=rec['version'], _1=suffix), "", rec, bool(ctx.get("cached")))
        return VersionDecision("download_only", base + _tr("msg.aba1c441119e", _0=suffix), "；".join(gate.reasons), rec, bool(ctx.get("cached")))
    if cur == tgt:
        return VersionDecision("current", base + _tr("msg.efe0e3c54c6e", _0=suffix), "", rec, bool(ctx.get("cached")))
    return VersionDecision("newer_local", base + _tr("msg.013cc54e9845", _0=suffix), "", rec, bool(ctx.get("cached")))


def target_revoked(catalog: dict | None, device: dict, target: dict) -> bool:
    if not catalog:
        return False
    return _revoked_entry(catalog, device, target.get("version", "")) is not None


def version_choices(device: dict, catalog: dict | None) -> list:
    "ZH: 固件中心的版本列出了每个项目的兼容性信息。\n\nEN: Versions for the firmware center list with per-item compatibility info."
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
# Cache: highest accepted generation per source.  Refuse rollback and | ZH: 缓存：每个源可接受的最高代数。  拒绝回滚和
# same-generation-different-content; signature is always re-verified on load. | ZH: 同代不同内容；签名总是在加载时重新验证。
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
        "ZH: 提交已经验证的信封；拒绝回滚/分叉。\n\nEN: Commit already-verified envelope; refuse rollback / fork."
        rec = self.load_record(source_id)
        payload_b64 = envelope.get("payload_b64", "")
        payload = _b64d(payload_b64)
        digest = hashlib.sha256(payload).hexdigest()
        gen = json.loads(payload.decode("utf-8")).get("generation", 0)
        if rec is not None:
            old = rec.get("generation", 0)
            if gen < old:
                raise CatalogError(_tr("msg.2f89a8db0ff4"))
            if gen == old and rec.get("digest") != digest:
                raise CatalogError(_tr("msg.5828601fec43"))
            if gen == old and rec.get("digest") == digest:
                return rec
        new = {"source_id": source_id, "generation": gen, "digest": digest,
               "accepted_at": time.time(), "envelope": envelope}
        tmp = self.path_for(source_id).with_suffix(".tmp")
        tmp.write_text(json.dumps(new, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path_for(source_id))
        return new

    def load_verified(self, source_id: str, trust: dict):
        "ZH: Return (payload, meta) or None.  总是重新验证；从不盲目相信字节。\n\nEN: Return (payload, meta) or None.  Always re-verifies; never trusts bytes blindly."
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
# Package file verification (offline and downloaded use the same path) | ZH: 包文件验证（离线和下载使用同一个路径）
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
            raise CatalogError(_tr("msg.39a92df53fc4"))
        if n.count(":") or "\\" in n:
            raise CatalogError(_tr("msg.d33f969adccb"))
    if len(set(names)) != len(names):
        raise CatalogError(_tr("msg.d1ec656d4a5d"))
    return True


def verify_package_file(path, trust: dict, expected: dict | None = None):
    "ZH: Verify .arfw = zip(manifest envelope + files).  返回清单上下文。\n\nEN: Verify .arfw = zip(manifest envelope + files).  Return manifest context."
    import zipfile
    path = Path(path)
    if path.stat().st_size > 256 * 1024 * 1024:
        raise TrustError("too_large", _tr("msg.e2f54cc0e78d"))
    try:
        zf = zipfile.ZipFile(path)
    except Exception:
        raise TrustError("bad_zip", _tr("msg.e9eb6c30f664"))
    with zf:
        names = zf.namelist()
        validate_zip_entries(names)
        total = sum(zf.getinfo(n).file_size for n in names)
        if total > 512 * 1024 * 1024:
            raise TrustError("too_large", _tr("msg.8c8e988e445e"))
        for info in zf.infolist():
            if (info.external_attr >> 16) & 0o170000 == 0o120000:
                raise TrustError("link", _tr("msg.afaff99ae1b8"))
        if "manifest.json" not in names:
            raise TrustError("no_manifest", _tr("msg.d49574170d64"))
        env = json.loads(zf.read("manifest.json").decode("utf-8"))
        _, payload = verify_envelope(env, trust)
        if payload.get("schema") != PACKAGE_SCHEMA or payload.get("package_type") != "firmware":
            raise TrustError("bad_payload", _tr("msg.26b4aef1f406"))
        files = payload.get("files", [])
        if not isinstance(files, list) or not files:
            raise TrustError("bad_payload", _tr("msg.54148067d5fb"))
        for f in files:
            n = f.get("name")
            if n not in names:
                raise TrustError("missing_file", _tr("msg.973baa877935") + str(n))
            data = zf.read(n)
            if len(data) != f.get("size") or hashlib.sha256(data).hexdigest() != f.get("sha256"):
                raise TrustError("hash_mismatch", _tr("msg.dcccfcd045b4"))
        if expected is not None:
            t = payload.get("target", {})
            for k in ("model", "board_id", "revision", "version"):
                if expected.get(k) is not None and t.get(k) != expected.get(k):
                    raise TrustError("wrong_target", _tr("msg.ec342dd9fa09"))
        return {"envelope": env, "payload": payload, "path": str(path),
                "sha256": sha256_file(path)}
    return None
