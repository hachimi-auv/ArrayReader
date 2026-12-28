"""ZH: 正式软件在线更新的只读上线预检：候选资源、受信公钥指纹、官方源、发布形态与签名目录一致性。
EN: Read-only go-live preflight for formal software updates: candidate resources, trusted key fingerprints, official sources, delivery forms and signed catalog consistency.

ZH: 本工具不生成密钥、不签名、不联网、不修改任何文件；正式模式只认候选自身资源，外部文件仅作批准值核对。
EN: This tool never generates keys, signs, accesses the network or modifies files; formal mode trusts only the candidate resources, and external files are only approved-value baselines.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

TOOLS = Path(__file__).resolve().parent
SRC = TOOLS.parent
ROOT = SRC.parents[1]
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from arrayreader import software_update as S
from arrayreader.version import APP_VERSION, PROTOCOL_VERSION

# ZH: 项目声明的 Windows x64/协议基线；目标版本与最低系统可按每次发版明确覆盖，不把未来版本硬编码为同一门槛。
# EN: Project-declared Windows x64/protocol baseline; target version and minimum OS can be overridden per release, never hardcoding future releases to the same threshold.
DEFAULT_TARGET_OS_VERSION = "10.0.22631"


def _https_no_credentials(url) -> bool:
    "ZH: 是否为无内嵌用户名/令牌的 HTTPS 地址。\n\nEN: Whether this is an HTTPS URL without embedded user names or tokens."
    try:
        u = urlparse(str(url or ""))
        return u.scheme.lower() == "https" and bool(u.netloc) and u.username is None and u.password is None
    except Exception:
        return False


def _official_asset_url(url, version, filename) -> bool:
    "ZH: GitHub 官方资产必须精确为 hachimi-auv/ArrayReader、host-v<版本> 标签段和真实附件名；非 GitHub 自定义 HTTPS 源保留版本/文件名规则。\n\nEN: Official GitHub assets must use the exact hachimi-auv/ArrayReader repository, host-v<version> tag segment and real attachment name; non-GitHub custom HTTPS sources keep the versioned filename rule."
    try:
        u = urlparse(str(url or ""))
        if (u.scheme.lower() != "https" or not u.netloc or u.username is not None or u.password is not None
                or u.query or u.fragment):
            return False
        if (u.hostname or "").lower() == "github.com":
            parts = [p for p in u.path.split("/") if p]
            return parts == ["hachimi-auv", "ArrayReader", "releases", "download", "host-v%s" % version, filename]
        return str(version) in u.path and u.path.rsplit("/", 1)[-1] == str(filename)
    except Exception:
        return False


def _expected_asset_filename(version, form) -> str:
    "ZH: 官方 Windows x64 资产名：安装版 setup.exe，便携版 ZIP。\n\nEN: Official Windows x64 asset names: installer setup.exe and portable ZIP."
    if form == "installer":
        return "ArrayReader-%s-win-x64-setup.exe" % version
    return "ArrayReader-%s-win-x64.zip" % version


def _fingerprint(public_bytes: bytes) -> str:
    "ZH: 公钥指纹为原始 32 字节 Ed25519 公钥的 SHA-256（十六进制）。\n\nEN: Public-key fingerprint is SHA-256 of the raw 32-byte Ed25519 public key in hex."
    return hashlib.sha256(public_bytes).hexdigest()


def _known_test_public_keys():
    "ZH: 只读收集仓库已知测试信任公钥；正式候选软件信任绝不能包含它们中的任何一个。\n\nEN: Read-only collection of repository test-trust public keys; formal candidate software trust must contain none of them."
    out = set()
    paths = [ROOT / "08_验证" / "待复验" / "更新扩展01" / "github" / "fixtures" / "trust" / "test_trust.json"]
    scan = ROOT / "08_验证" / "待复验"
    if scan.is_dir():
        try:
            paths += list(scan.rglob("test_trust*.json"))
        except Exception:
            pass
    for p in paths:
        try:
            doc = json.loads(p.read_text(encoding="utf-8-sig"))
            for k in doc.get("keys", []):
                raw = base64.b64decode(k.get("public_b64", ""), validate=True)
                if len(raw) == 32:
                    out.add(raw)
        except Exception:
            continue
    return out


def _add_error(errors, error_codes, code, message):
    "ZH: 追加带稳定错误码的可定位原因，并去重错误码列表。\n\nEN: Append a locatable reason with a stable error code and keep a de-duplicated code list."
    errors.append("%s: %s" % (code, message))
    if code not in error_codes:
        error_codes.append(code)


def _load_trust_checked(path, label, errors, error_codes):
    "ZH: 读取并验证一侧（候选或批准）的软件专用生产信任；失败时返回空信任和具体错误码。\n\nEN: Read and validate one side (candidate or approved) of software-only production trust; on failure return empty trust and specific error codes."
    result = {"exists": False, "doc": {}, "trust": {"environment": "", "keys": {}}, "fps": {}, "keys": {}}
    if not path or not Path(path).is_file():
        _add_error(errors, error_codes, label + "_trust_missing", "%s software production trust file missing: %s" % (label, path or "<not provided>"))
        return result
    result["exists"] = True
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        result["doc"] = doc if isinstance(doc, dict) else {}
    except Exception as exc:
        _add_error(errors, error_codes, label + "_trust_invalid_json", "%s software trust JSON invalid: %s" % (label, exc))
        return result
    doc = result["doc"]
    schema_ok = bool(doc.get("schema") == 1 and doc.get("environment") == "production" and doc.get("purpose") == "software")
    result["schema_ok"] = schema_ok
    if not schema_ok:
        _add_error(errors, error_codes, label + "_trust_schema", "%s software trust must be schema=1, environment=production, purpose=software" % label)
    try:
        trust = S.load_software_trust(path, environment="production")
    except Exception as exc:
        _add_error(errors, error_codes, label + "_trust_invalid", "%s software trust load failed: %s: %s" % (label, getattr(exc, "code", "") or type(exc).__name__, exc))
        return result
    keys = trust.get("keys") or {}
    result["trust"] = trust
    result["keys"] = keys
    if not keys:
        _add_error(errors, error_codes, label + "_keys_empty", "%s software trust contains no public key" % label)
    fps = {}
    for kid, pub in keys.items():
        if isinstance(pub, (bytes, bytearray)) and len(pub) == 32:
            fps[str(kid)] = _fingerprint(bytes(pub))
        else:
            _add_error(errors, error_codes, label + "_key_invalid", "%s software key %s is not a raw 32-byte Ed25519 public key" % (label, kid))
    result["fps"] = fps
    if keys and len(fps) != len(keys):
        _add_error(errors, error_codes, label + "_keys_invalid", "%s software trust has invalid public keys" % label)
    if set(keys.values()) & _known_test_public_keys():
        _add_error(errors, error_codes, label + "_test_key_present", "%s software trust contains a known test key" % label)
    return result


def _load_sources_checked(path, label, channel, errors, error_codes):
    "ZH: 读取一侧的官方源配置并独立检查目标通道是否存在、HTTPS 与 launched；不借用其他通道。\n\nEN: Read one side of official sources and independently check presence, HTTPS and launched for the target channel; never borrow another channel."
    result = {"exists": False, "schema_ok": False, "sources": {}, "channel": {}, "channel_present": False}
    if not path or not Path(path).is_file():
        _add_error(errors, error_codes, label + "_sources_missing", "%s official sources file missing: %s" % (label, path or "<not provided>"))
        return result
    result["exists"] = True
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except Exception as exc:
        _add_error(errors, error_codes, label + "_sources_invalid_json", "%s official sources JSON invalid: %s" % (label, exc))
        return result
    schema_ok = bool(isinstance(doc, dict) and doc.get("schema") == 1 and isinstance(doc.get("channels"), dict))
    result["schema_ok"] = schema_ok
    if not schema_ok:
        _add_error(errors, error_codes, label + "_sources_schema", "%s official sources must be schema=1 with a channels object" % label)
        return result
    raw_channel = doc["channels"].get(channel)
    result["channel_present"] = isinstance(raw_channel, dict)
    if not isinstance(raw_channel, dict):
        _add_error(errors, error_codes, label + "_channel_missing", "%s official sources has no %s channel" % (label, channel))
        return result
    try:
        loaded = S.load_official_sources(path)
    except Exception as exc:
        _add_error(errors, error_codes, label + "_sources_invalid", "%s official sources invalid: %s: %s" % (label, getattr(exc, "code", "") or type(exc).__name__, exc))
        return result
    result["sources"] = loaded
    ent = loaded.get(channel) or {}
    result["channel"] = ent
    if not _https_no_credentials(ent.get("url")):
        _add_error(errors, error_codes, label + "_source_url_https", "%s official %s source URL is missing or not HTTPS" % (label, channel))
    if not bool(ent.get("launched", False)):
        _add_error(errors, error_codes, label + "_channel_unlaunched", "%s official %s channel is not marked launched" % (label, channel))
    beta = loaded.get("beta") or {}
    if not (beta.get("url") in (None, "") or _https_no_credentials(beta.get("url"))):
        _add_error(errors, error_codes, label + "_beta_policy", "%s official beta source must be HTTPS or explicitly absent" % label)
    return result


def _asset_contract_errors(asset, version):
    "ZH: 独立核对单个官方 Windows 资产：形态、精确文件名、格式、OS/架构、版本命名和下载 URL；返回稳定错误码与说明。\n\nEN: Independently check one official Windows asset: form, exact filename, format, OS/architecture, version naming and download URL; return stable error codes and messages."
    problems = []
    form = asset.get("install_form")
    if form not in ("installer", "portable"):
        return [("catalog_asset_form", "asset install_form must be installer or portable: %r" % (form,))]
    filename = str(asset.get("filename") or "")
    expected_name = _expected_asset_filename(version, form)
    if filename != expected_name:
        problems.append(("catalog_asset_filename", "%s filename must be %s (got %s)" % (form, expected_name, filename)))
    expected_fmt = "exe-installer" if form == "installer" else "zip-portable"
    if str(asset.get("format") or "") != expected_fmt:
        problems.append(("catalog_asset_format", "%s format must be %s (got %s)" % (form, expected_fmt, asset.get("format"))))
    if S._os_norm(asset.get("os", "")) != "windows" or S._arch_norm(asset.get("arch", "")) != "x64":
        problems.append(("catalog_asset_platform", "%s must be os=Windows arch=x64 (got %s/%s)" % (form, asset.get("os"), asset.get("arch"))))
    if not _official_asset_url(asset.get("url"), version, filename):
        problems.append(("catalog_asset_url", "%s URL must be exact GitHub hachimi-auv/ArrayReader host-v%s attachment %s (or versioned custom HTTPS): %s" % (form, version, filename, asset.get("url"))))
    return problems


def _catalog_check(catalog_path, candidate_trust, channel, expected_version, errors, error_codes, checks):
    "ZH: 使用候选实际公钥验证签名目录，并独立核对版本、通道、有效期、两种官方 Windows 形态、精确 URL 和重复形态。\n\nEN: Verify the signed catalog with the candidate actual public keys and independently check version, channel, validity, both official Windows forms, exact URLs and duplicate forms."
    checks["catalog_provided"] = bool(catalog_path)
    if not catalog_path:
        _add_error(errors, error_codes, "catalog_missing", "no signed catalog provided; formal online readiness cannot be certified")
        return {}
    result = {}
    try:
        env = json.loads(Path(catalog_path).read_text(encoding="utf-8-sig"))
    except Exception as exc:
        checks["catalog_envelope_purpose"] = False
        checks["catalog_environment_production"] = False
        checks["catalog_signature_valid"] = False
        checks["catalog_signature_uses_candidate_trust"] = False
        checks["catalog_payload_valid"] = False
        _add_error(errors, error_codes, "catalog_invalid_json", "signed software catalog JSON invalid: %s" % exc)
        return result
    purpose_ok = bool(isinstance(env, dict) and env.get("kind") == "software")
    environment_ok = bool(isinstance(env, dict) and env.get("environment") == "production")
    checks["catalog_envelope_purpose"] = purpose_ok
    checks["catalog_environment_production"] = environment_ok
    if not purpose_ok:
        _add_error(errors, error_codes, "catalog_purpose_invalid", "signed catalog must use kind=software")
    if not environment_ok:
        _add_error(errors, error_codes, "catalog_environment_invalid", "signed catalog must declare environment=production")
    try:
        _payload_bytes, payload = S.verify_software_envelope(env, candidate_trust)
        checks["catalog_signature_valid"] = True
        checks["catalog_signature_uses_candidate_trust"] = True
    except Exception as exc:
        checks["catalog_signature_valid"] = False
        checks["catalog_signature_uses_candidate_trust"] = False
        checks["catalog_payload_valid"] = False
        _add_error(errors, error_codes, "catalog_signature_invalid", "signed software catalog failed verification with candidate keys: %s: %s" % (getattr(exc, "code", "") or type(exc).__name__, exc))
        return result
    try:
        S.validate_software_catalog(payload, expected_channel=channel)
        checks["catalog_payload_valid"] = True
        checks["catalog_channel_matches"] = payload.get("channel") == channel
    except Exception as exc:
        checks["catalog_payload_valid"] = False
        checks["catalog_channel_matches"] = False
        _add_error(errors, error_codes, "catalog_payload_invalid", "signed software catalog invalid: %s: %s" % (getattr(exc, "code", "") or type(exc).__name__, exc))
        return result
    try:
        checks["catalog_not_expired"] = S._utc(payload["expires_at"]).timestamp() > time.time()
    except Exception:
        checks["catalog_not_expired"] = False
    if not checks["catalog_not_expired"]:
        _add_error(errors, error_codes, "catalog_expired", "signed catalog is expired")
    items = [it for it in payload.get("items", []) if isinstance(it, dict) and it.get("channel") == channel
             and it.get("status") == "published" and not S._item_revoked(payload, it)]
    item = None
    if expected_version:
        item = next((it for it in items if it.get("version") == expected_version), None)
        checks["catalog_expected_version_present"] = item is not None
        if item is None:
            _add_error(errors, error_codes, "catalog_expected_version_missing", "signed catalog has no published item for expected version %s" % expected_version)
    else:
        checks["catalog_expected_version_present"] = False
        _add_error(errors, error_codes, "expected_version_missing", "expected version not provided")
    result = {"payload": payload, "item": item}
    # ZH: 没有匹配版本时仍核对现有候选资产并报告 false，避免把“空检查”误读成通过。
    # EN: Even without a matching version, still inspect available candidate assets and report false rather than treating an empty check as success.
    assets = list(item.get("assets", [])) if isinstance(item, dict) and isinstance(item.get("assets"), list) else []
    versions_for_assets = str(item.get("version") if isinstance(item, dict) else (expected_version or ""))
    declared_forms = [a.get("install_form") if isinstance(a, dict) else None for a in assets]
    installer_assets = [a for a in assets if isinstance(a, dict) and a.get("install_form") == "installer"]
    portable_assets = [a for a in assets if isinstance(a, dict) and a.get("install_form") == "portable"]
    forms_exact = (len(assets) == 2 and len(installer_assets) == 1 and len(portable_assets) == 1)
    checks["catalog_has_exactly_two_assets"] = len(assets) == 2
    checks["catalog_asset_forms_exact"] = bool(item is not None and forms_exact)
    checks["catalog_installer_asset_x64"] = bool(item is not None and len(installer_assets) == 1 and not _asset_contract_errors(installer_assets[0], versions_for_assets))
    checks["catalog_portable_asset_x64"] = bool(item is not None and len(portable_assets) == 1 and not _asset_contract_errors(portable_assets[0], versions_for_assets))
    checks["catalog_asset_contracts_valid"] = bool(item is not None and assets and all(not _asset_contract_errors(a, versions_for_assets) for a in assets if isinstance(a, dict)))
    checks["catalog_urls_versioned_https"] = bool(item is not None and assets and all(_official_asset_url(a.get("url"), versions_for_assets, str(a.get("filename") or "")) for a in assets if isinstance(a, dict)))
    checks["catalog_asset_identities_unique"] = bool(item is not None and assets)
    result.update({"forms": {"installer": len(installer_assets), "portable": len(portable_assets)}, "declared_forms": declared_forms})
    if item is not None and not forms_exact:
        _add_error(errors, error_codes, "catalog_asset_forms", "catalog must contain exactly one installer and one portable asset; got installer=%s portable=%s total=%s" % (len(installer_assets), len(portable_assets), len(assets)))
    if item is None:
        # ZH: 版本不存在时不再用“无资产”推断形态正确；显式记录 false。 EN: Missing version never implies asset presence; record false explicitly.
        _add_error(errors, error_codes, "catalog_assets_unavailable", "no matching catalog item; assets and URLs cannot be approved")
    for idx, a in enumerate(assets):
        if not isinstance(a, dict):
            _add_error(errors, error_codes, "catalog_asset_invalid", "catalog asset %d is not an object" % idx)
            continue
        for code, message in _asset_contract_errors(a, versions_for_assets):
            _add_error(errors, error_codes, code, "asset %d: %s" % (idx, message))
    names = [str(a.get("filename") or "").casefold() for a in assets if isinstance(a, dict)]
    shas = [str(a.get("sha256") or "").lower() for a in assets if isinstance(a, dict)]
    if len(set(names)) != len(names) or len(set(shas)) != len(shas):
        checks["catalog_asset_identities_unique"] = False
        _add_error(errors, error_codes, "catalog_asset_duplicate", "catalog has duplicate asset filename or SHA-256 across forms")
    return result


def _same_file(a, b):
    "ZH: 判断两个最终路径是否指向同一文件（含硬链接）；仅用于预检去重，不读取或改动内容。\n\nEN: Whether two final paths point to the same file (including hard links); used only for preflight de-duplication without reading or changing contents."
    try:
        if os.path.samefile(a, b):
            return True
    except Exception:
        pass
    try:
        return Path(a).resolve() == Path(b).resolve()
    except Exception:
        return False


def _artifact_check(path, item, form, errors, error_codes, checks, label, expected_version):
    "ZH: 独立核对最终发布文件与对应形态的目录资产：精确官方文件名、字节数、SHA-256；不信任未计算的文件。\n\nEN: Independently verify each final release file against the catalog asset for its form: exact official filename, byte count and SHA-256; never trust unhashed files."
    key = "catalog_" + label + "_file_verified"
    checks["catalog_" + label + "_file_provided"] = bool(path)
    if not path:
        checks[key] = False
        _add_error(errors, error_codes, "catalog_" + label + "_file_missing", label + " final file not provided")
        return None
    checks[key] = False
    p = Path(path)
    version = str(item.get("version") if isinstance(item, dict) else (expected_version or ""))
    expected_name = _expected_asset_filename(version, form)
    if p.name != expected_name:
        _add_error(errors, error_codes, "catalog_" + label + "_filename", "%s final file must be named %s (got %s)" % (label, expected_name, p.name))
        return None
    if item is None:
        return None
    assets = [a for a in item.get("assets", []) if isinstance(a, dict) and a.get("install_form") == form]
    asset = assets[0] if len(assets) == 1 else None
    if asset is None:
        _add_error(errors, error_codes, "catalog_" + label + "_asset_ambiguous", "%s form must have exactly one catalog asset" % label)
        return None
    if not p.is_file():
        _add_error(errors, error_codes, "catalog_" + label + "_file_missing", label + " final file does not exist: %s" % p)
        return None
    if asset.get("filename") != p.name:
        _add_error(errors, error_codes, "catalog_" + label + "_filename", "%s final filename differs from catalog asset: %s" % (label, p.name))
        return None
    data = p.read_bytes()
    ok = len(data) == asset.get("bytes") and hashlib.sha256(data).hexdigest() == str(asset.get("sha256", "")).lower()
    checks[key] = bool(ok)
    if not ok:
        _add_error(errors, error_codes, "catalog_" + label + "_file_mismatch", "%s final file size/SHA-256 differs from catalog: %s" % (label, p.name))
    return p


def _valid_protocol(text):
    "ZH: 协议基线是否由点分十进制段组成（例如 1.0/2.0）。\n\nEN: Whether a protocol baseline consists of dot-separated decimal segments (for example 1.0/2.0)."
    return bool(re.fullmatch(r"[0-9]+(?:\.[0-9]+)*", str(text or "")))


def _valid_os_version(text):
    "ZH: 目标 Windows 版本基线是否为点分数字（例如 10.0.22631）。\n\nEN: Whether the target Windows version baseline is dot-separated numbers (for example 10.0.22631)."
    return bool(re.fullmatch(r"[0-9]+(?:\.[0-9]+)+", str(text or "")))


def _target_form_applicability(payload, item, channel, expected_version, target, now_utc):
    "ZH: 对安装版/便携版分别调用正式客户端 evaluate 与资产兼容判断，返回目标客户端能否收到指定版本及实际选择的资产；不修改任何服务状态。\n\nEN: Call the real client evaluate and asset-compatibility logic separately for installer/portable, returning whether the target client receives the specified version and which asset it selects; never mutates service state."
    out = {}
    expected = str(item.get("version") or expected_version or "")
    ev = S.parse_semver(expected)
    tv = S.parse_semver(str(target.get("version") or ""))
    for form in ("installer", "portable"):
        pinfo = {"os": "Windows", "arch": "x64", "os_version": str(target["os_version"]), "install_form": form}
        # ZH: 这里必须与真实 SoftwareUpdateService.decision 使用同一份 evaluate 逻辑和同一目标参数。
        # EN: This must use the same evaluate logic and target parameters as the real SoftwareUpdateService.decision.
        dec = S.evaluate(payload, current_version=str(target["version"]), channel=channel, pinfo=pinfo,
                         protocol=str(target["protocol"]), now_utc=now_utc)
        assets = [a for a in item.get("assets", []) if isinstance(a, dict) and str(a.get("install_form") or "") == form]
        asset = assets[0] if len(assets) == 1 else None
        compatible, compat_reason = (S._asset_compatible(item, asset, pinfo, str(target["protocol"]))
                                     if asset is not None else (False, "missing_asset"))
        chosen_item = dec.get("target") or {}
        chosen_asset = chosen_item.get("_asset") or {}
        offered = str(chosen_item.get("version") or "")
        chosen_filename = str(chosen_asset.get("filename") or "")
        expected_filename = _expected_asset_filename(expected, form)
        if ev is not None and tv is not None:
            if ev > tv:
                offers = bool(dec.get("state") == "update_available" and offered == expected
                              and chosen_filename == expected_filename
                              and str(chosen_asset.get("install_form") or "") == form)
            elif ev == tv:
                # ZH: 首发版本等于旧客户端版本时，客户端返回 up_to_date 是正确结果；资产适用性仍在下面单独核实。
                # EN: On first release when the catalog version equals the old client version, up_to_date is correct; asset applicability is still checked separately below.
                offers = bool(dec.get("state") == "up_to_date")
            else:
                offers = False
        else:
            offers = False
        out[form] = {"expected_version": expected, "expected_asset": expected_filename,
                     "target_state": str(dec.get("state") or ""), "offered_version": offered,
                     "offered_asset": chosen_filename, "reason": str(dec.get("reason") or ""),
                     "asset_state": str(dec.get("asset_state") or ""),
                     "asset_compatible": bool(compatible), "asset_reason": str(compat_reason or ""),
                     "offers_expected_version": bool(offers),
                     "applicable": bool(offers and compatible)}
    return out


def _target_applicability_check(payload, item, channel, expected_version, target, checks, errors, error_codes, now_utc):
    "ZH: 汇总两形态的目标适用性，写独立检查名与可定位错误；与材料核对结果分开。\n\nEN: Summarize target applicability for both forms with distinct check names and locatable errors; kept separate from material verification."
    result = {"all_applicable": False, "forms": {}}
    if not isinstance(payload, dict) or not payload or not isinstance(item, dict):
        checks["target_applicability_available"] = False
        for form in ("installer", "portable"):
            checks["target_" + form + "_offers_expected_version"] = False
            checks["target_" + form + "_asset_compatible"] = False
            checks["target_" + form + "_applicable"] = False
        _add_error(errors, error_codes, "target_not_evaluated", "target applicability cannot be evaluated without a verified signed catalog item")
        return result
    checks["target_applicability_available"] = True
    forms = _target_form_applicability(payload, item, channel, expected_version, target, now_utc)
    for form, res in forms.items():
        checks["target_" + form + "_offers_expected_version"] = bool(res["offers_expected_version"])
        checks["target_" + form + "_asset_compatible"] = bool(res["asset_compatible"])
        checks["target_" + form + "_applicable"] = bool(res["applicable"])
        if not res["offers_expected_version"]:
            _add_error(errors, error_codes, "target_" + form + "_not_offered",
                       "target client %s cannot receive expected version %s for %s (state=%s, offered=%s, asset=%s)"
                       % (target["version"], res["expected_version"], form, res["target_state"], res["offered_version"] or "<none>", res["offered_asset"] or "<none>"))
        if not res["asset_compatible"]:
            _add_error(errors, error_codes, "target_" + form + "_asset_incompatible",
                       "target %s asset %s is incompatible with %s %s / Windows %s / protocol %s: %s"
                       % (form, res["expected_asset"], form, target["version"], target["os_version"], target["protocol"], res["asset_reason"] or "unknown"))
    result["forms"] = forms
    result["all_applicable"] = all(bool(forms[f]["applicable"]) for f in ("installer", "portable"))
    return result


def preflight(*, trust_path=None, sources_path=None, catalog_path=None, channel="stable", expected_version=None,
              current_version=None, target_version=None, target_protocol=None, current_protocol=None,
              target_os_version=None, current_os_version=None, candidate_dir=None, installer_path=None,
              portable_path=None, mode="formal", target_min_os=None) -> dict:
    "ZH: 运行完整只读预检并返回可机器读取报告；正式模式只把候选资源和候选实际公钥作为信任依据，外部文件只核对批准值。\n\nEN: Run the full read-only preflight and return a machine-readable report; formal mode trusts only candidate resources and candidate actual public keys, with external files only as approved-value baselines."
    mode = str(mode or "formal").lower()
    if mode not in ("formal", "development"):
        raise ValueError("mode must be formal or development")
    target_version = str(target_version or current_version or APP_VERSION)
    target_protocol = str(target_protocol or current_protocol or PROTOCOL_VERSION)
    target_os_version = str(target_os_version or current_os_version or target_min_os or DEFAULT_TARGET_OS_VERSION)
    target_client = {"version": target_version, "protocol": target_protocol, "os": "Windows", "arch": "x64",
                     "os_version": target_os_version}
    platform_baseline = {"os": "Windows", "arch": "x64", "protocol": PROTOCOL_VERSION,
                         "os_version": DEFAULT_TARGET_OS_VERSION, "default_client_version": APP_VERSION}
    checks = {}
    errors = []
    error_codes = []
    approved_trust_file = Path(trust_path) if trust_path else S.resources.software_trust_path()
    approved_sources_file = Path(sources_path) if sources_path else S.resources.software_sources_path()
    checks["trust_file_exists"] = approved_trust_file.is_file()
    checks["approved_trust_file_exists"] = approved_trust_file.is_file()
    checks["approved_sources_file_exists"] = approved_sources_file.is_file()
    approved_trust = _load_trust_checked(approved_trust_file, "approved", errors, error_codes)
    approved_sources = _load_sources_checked(approved_sources_file, "approved", channel, errors, error_codes)
    approved_fps = approved_trust["fps"]
    checks["trust_schema_production_purpose"] = bool(approved_trust.get("schema_ok"))
    checks["approved_trust_schema_production_purpose"] = checks["trust_schema_production_purpose"]
    checks["production_keys_present"] = bool(approved_trust["keys"])
    checks["approved_keys_present"] = checks["production_keys_present"]
    checks["production_keys_valid"] = bool(approved_trust["keys"]) and len(approved_fps) == len(approved_trust["keys"])
    checks["approved_keys_valid"] = checks["production_keys_valid"]
    checks["known_test_keys_absent"] = not (set(approved_trust["keys"].values()) & _known_test_public_keys())
    checks["approved_known_test_keys_absent"] = checks["known_test_keys_absent"]
    checks["sources_schema"] = bool(approved_sources.get("schema_ok"))
    checks["approved_sources_schema"] = checks["sources_schema"]
    checks["official_channel_url_https"] = bool(approved_sources.get("channel_present") and _https_no_credentials((approved_sources.get("channel") or {}).get("url")))
    checks["approved_channel_url_https"] = checks["official_channel_url_https"]
    checks["official_channel_launched"] = bool((approved_sources.get("channel") or {}).get("launched", False))
    checks["approved_channel_launched"] = checks["official_channel_launched"]
    approved_beta = (approved_sources.get("sources") or {}).get("beta") or {}
    checks["beta_policy_valid"] = bool(approved_sources.get("schema_ok") and approved_sources.get("sources") and (_https_no_credentials(approved_beta.get("url")) or approved_beta.get("url") in (None, "")))
    checks["approved_beta_policy_valid"] = checks["beta_policy_valid"]
    checks["expected_version_provided"] = bool(expected_version)
    if not expected_version:
        _add_error(errors, error_codes, "expected_version_missing", "expected release version not provided")
    candidate_trust_file = None
    candidate_sources_file = None
    candidate_trust = {"exists": False, "schema_ok": False, "trust": {"environment": "", "keys": {}}, "fps": {}, "keys": {}}
    candidate_sources = {"exists": False, "schema_ok": False, "channel": {}, "channel_present": False, "sources": {}}
    candidate_provided = bool(candidate_dir)
    checks["candidate_dir_provided"] = candidate_provided
    checks["candidate_dir_exists"] = False
    if not candidate_provided:
        _add_error(errors, error_codes, "candidate_dir_missing", "candidate directory not provided; formal mode cannot use external resources in its place")
    else:
        cd = Path(candidate_dir)
        checks["candidate_dir_exists"] = cd.is_dir()
        if not cd.is_dir():
            _add_error(errors, error_codes, "candidate_dir_missing", "candidate directory does not exist: %s" % cd)
        candidate_trust_file = cd / "_internal" / "resources" / "software" / "trust" / "software_production_trust.json"
        candidate_sources_file = cd / "_internal" / "resources" / "software" / "sources.json"
        candidate_trust = _load_trust_checked(candidate_trust_file, "candidate", errors, error_codes)
        candidate_sources = _load_sources_checked(candidate_sources_file, "candidate", channel, errors, error_codes)
        checks["candidate_exe_present"] = (cd / "ArrayReader.exe").is_file()
        checks["candidate_build_info_valid"] = False
        checks["candidate_version_matches"] = False
        try:
            bi = json.loads((cd / "_internal" / "resources" / "build_info.json").read_text(encoding="utf-8-sig"))
            checks["candidate_build_info_valid"] = bool(isinstance(bi, dict) and bi.get("schema") == 1 and bi.get("product") == "ArrayReader" and bi.get("version"))
            checks["candidate_version_matches"] = bool(expected_version) and bi.get("version") == expected_version
        except Exception as exc:
            _add_error(errors, error_codes, "candidate_build_info_invalid", "candidate _internal/resources/build_info.json invalid: %s" % exc)
        if not checks["candidate_build_info_valid"]:
            _add_error(errors, error_codes, "candidate_build_info_invalid", "candidate build_info.json must have schema=1, product=ArrayReader and a version")
        if not checks["candidate_exe_present"]:
            _add_error(errors, error_codes, "candidate_exe_missing", "candidate ArrayReader.exe missing")
        if not checks["candidate_version_matches"]:
            _add_error(errors, error_codes, "candidate_version_mismatch", "candidate build_info.json version does not match expected version %s" % expected_version)
        checks["candidate_portable_no_marker"] = not (cd / "install_form.json").exists()
        if not checks["candidate_portable_no_marker"]:
            _add_error(errors, error_codes, "candidate_install_marker_present", "candidate/portable package must not contain install_form.json (installer-only marker)")
    checks["candidate_trust_file_exists"] = bool(candidate_trust.get("exists"))
    checks["candidate_trust_schema_production_purpose"] = bool(candidate_trust.get("schema_ok"))
    checks["candidate_keys_present"] = bool(candidate_trust.get("keys"))
    checks["candidate_keys_valid"] = bool(candidate_trust.get("keys")) and len(candidate_trust.get("fps") or {}) == len(candidate_trust.get("keys") or {})
    checks["candidate_known_test_keys_absent"] = not (set((candidate_trust.get("keys") or {}).values()) & _known_test_public_keys())
    checks["candidate_sources_file_exists"] = bool(candidate_sources.get("exists"))
    checks["candidate_sources_schema"] = bool(candidate_sources.get("schema_ok"))
    checks["candidate_channel_present"] = bool(candidate_sources.get("channel_present"))
    checks["candidate_channel_url_https"] = bool(candidate_sources.get("channel_present") and _https_no_credentials((candidate_sources.get("channel") or {}).get("url")))
    checks["candidate_channel_launched"] = bool((candidate_sources.get("channel") or {}).get("launched", False))
    candidate_fps = candidate_trust.get("fps") or {}
    checks["candidate_fingerprints_match_approved"] = bool(candidate_fps) and bool(approved_fps) and set(candidate_fps.values()) == set(approved_fps.values())
    checks["candidate_key_ids_match_approved"] = bool(candidate_fps) and bool(approved_fps) and candidate_fps == approved_fps
    if candidate_fps and approved_fps and checks["candidate_fingerprints_match_approved"] and not checks["candidate_key_ids_match_approved"]:
        _add_error(errors, error_codes, "candidate_key_id_mismatch", "candidate key IDs do not map to the same approved key fingerprints")
    if candidate_fps and approved_fps and not checks["candidate_fingerprints_match_approved"]:
        _add_error(errors, error_codes, "candidate_fingerprint_mismatch", "candidate software public-key fingerprint set differs from the approved trust")
    candidate_url = str((candidate_sources.get("channel") or {}).get("url") or "")
    approved_url = str((approved_sources.get("channel") or {}).get("url") or "")
    checks["candidate_source_url_matches_approved"] = bool(candidate_url and approved_url and candidate_url == approved_url)
    if candidate_sources.get("channel_present") and candidate_url != approved_url:
        _add_error(errors, error_codes, "candidate_source_url_mismatch", "candidate %s source URL differs from the approved source URL" % channel)
    checks["candidate_source_launched_matches_approved"] = bool(candidate_sources.get("channel_present") and (candidate_sources.get("channel") or {}).get("launched", False) == (approved_sources.get("channel") or {}).get("launched", False))
    if candidate_sources.get("channel_present") and not checks["candidate_source_launched_matches_approved"]:
        _add_error(errors, error_codes, "candidate_source_launched_mismatch", "candidate %s launched flag differs from the approved source configuration" % channel)
    candidate_beta = (candidate_sources.get("sources") or {}).get("beta") or {}
    checks["candidate_beta_policy_valid"] = bool(candidate_sources.get("schema_ok") and candidate_sources.get("sources") and (_https_no_credentials(candidate_beta.get("url")) or candidate_beta.get("url") in (None, "")))
    catalog_info = _catalog_check(catalog_path, candidate_trust.get("trust") or {"environment": "", "keys": {}}, channel,
                                  expected_version, errors, error_codes, checks)
    payload, item = catalog_info.get("payload") or {}, catalog_info.get("item")
    if installer_path and portable_path and _same_file(installer_path, portable_path):
        checks["catalog_final_files_distinct"] = False
        _add_error(errors, error_codes, "duplicate_asset_file", "installer and portable final paths point to the same file")
    else:
        checks["catalog_final_files_distinct"] = True
    _artifact_check(installer_path, item, "installer", errors, error_codes, checks, "installer", expected_version)
    _artifact_check(portable_path, item, "portable", errors, error_codes, checks, "portable", expected_version)
    # ZH: 先固定“材料核对”结果，再单独运行“声明目标客户端能否收到指定更新”的判断，最后才合成正式上线就绪。
    # EN: Freeze material verification first, then run the declared-target applicability judgement separately, and only then combine formal readiness.
    material_errors = list(errors)
    material_error_codes = list(error_codes)
    material_bool_checks = {k: v for k, v in checks.items() if isinstance(v, bool)}
    material_ready = bool(material_bool_checks and all(material_bool_checks.values()) and not material_errors and item is not None)
    target_error_start = len(errors)
    target_code_start = len(error_codes)
    checks["target_version_valid"] = S.parse_semver(target_version) is not None
    checks["target_protocol_valid"] = _valid_protocol(target_protocol)
    checks["target_os_version_valid"] = _valid_os_version(target_os_version)
    if not checks["target_version_valid"]:
        _add_error(errors, error_codes, "target_version_invalid", "target client version is not valid semantic version: %s" % target_version)
    if not checks["target_protocol_valid"]:
        _add_error(errors, error_codes, "target_protocol_invalid", "target client protocol baseline is invalid: %s" % target_protocol)
    if not checks["target_os_version_valid"]:
        _add_error(errors, error_codes, "target_os_version_invalid", "target Windows version baseline is invalid: %s" % target_os_version)
    now_utc = datetime.fromtimestamp(time.time(), tz=timezone.utc)
    if checks["target_version_valid"] and checks["target_protocol_valid"] and checks["target_os_version_valid"]:
        target_applicability = _target_applicability_check(payload, item, channel, expected_version, target_client,
                                                            checks, errors, error_codes, now_utc)
    else:
        checks["target_applicability_available"] = False
        for form in ("installer", "portable"):
            checks["target_" + form + "_offers_expected_version"] = False
            checks["target_" + form + "_asset_compatible"] = False
            checks["target_" + form + "_applicable"] = False
        target_applicability = {"all_applicable": False, "forms": {}}
        _add_error(errors, error_codes, "target_not_evaluated", "target applicability cannot be evaluated with an invalid target baseline")
    target_errors = errors[target_error_start:]
    target_error_codes = error_codes[target_code_start:]
    target_bool_checks = {k: v for k, v in checks.items() if k.startswith("target_") and isinstance(v, bool)}
    target_ready = bool(target_bool_checks and all(target_bool_checks.values()) and not target_errors)
    requirement_change = {"changed": bool(target_protocol != PROTOCOL_VERSION or target_os_version != DEFAULT_TARGET_OS_VERSION),
                          "project_baseline": platform_baseline, "declared_target": target_client,
                          "baseline_client_results": None, "baseline_clients_still_supported": None,
                          "old_client_impact": "No change from the project Windows x64/protocol/OS baseline."}
    if requirement_change["changed"]:
        if item is not None and isinstance(payload, dict) and payload:
            baseline_target = {"version": target_version, "protocol": PROTOCOL_VERSION, "os_version": DEFAULT_TARGET_OS_VERSION}
            baseline_forms = _target_form_applicability(payload, item, channel, expected_version, baseline_target, now_utc)
            requirement_change["baseline_client_results"] = {
                form: {"target_state": r["target_state"], "offered_version": r["offered_version"], "offered_asset": r["offered_asset"],
                       "reason": r["reason"], "asset_compatible": r["asset_compatible"], "asset_reason": r["asset_reason"],
                       "applicable": r["applicable"]} for form, r in baseline_forms.items()}
            baseline_supported = all(bool(r["applicable"]) for r in baseline_forms.values())
            requirement_change["baseline_clients_still_supported"] = baseline_supported
            if baseline_supported:
                requirement_change["old_client_impact"] = ("The declared target changes the platform baseline, but clients at the project "
                                                            "baseline still receive this catalog update with a compatible asset.")
            else:
                requirement_change["old_client_impact"] = ("The declared target raises or changes the platform baseline. Clients that only meet the "
                                                            "project baseline no longer receive this update (no_platform_asset) and may need a manual upgrade.")
        else:
            requirement_change["old_client_impact"] = "Target baseline changed, but old-client impact could not be evaluated without a verified catalog item."
    local_ready = bool(material_ready and target_ready)
    formal_ready = local_ready
    command_ok = local_ready if mode == "formal" else True
    report = {
        "schema": 1, "mode": mode, "ok": command_ok, "formal_online_ready": formal_ready,
        "local_ready": local_ready, "material_ready": material_ready, "materials_ready": material_ready,
        "target_applicability_ready": target_ready, "target_upgrade_ready": target_ready, "online_live_verified": False,
        "online_live_status": "not_checked_offline_preflight",
        "readiness_scope": "local material verification plus declared target-client applicability; real official endpoints and attachments are not contacted",
        "source_build_only": True,
        "trust_file": str(approved_trust_file), "sources_file": str(approved_sources_file),
        "approved_trust_file": str(approved_trust_file), "approved_sources_file": str(approved_sources_file),
        "candidate_dir": str(candidate_dir) if candidate_dir else None,
        "candidate_trust_file": str(candidate_trust_file) if candidate_trust_file else None,
        "candidate_sources_file": str(candidate_sources_file) if candidate_sources_file else None,
        "trust_key_ids": sorted((approved_trust.get("keys") or {}).keys()),
        "trust_fingerprints_sha256": approved_fps,
        "approved_fingerprints_sha256": approved_fps,
        "candidate_key_ids": sorted((candidate_trust.get("keys") or {}).keys()),
        "candidate_fingerprints_sha256": candidate_fps,
        "official_sources": approved_sources.get("sources") or {},
        "candidate_official_sources": candidate_sources.get("sources") or {},
        "channel": channel, "expected_version": expected_version,
        "target_client": target_client, "platform_baseline": platform_baseline,
        "target_applicability": target_applicability, "target_requirement_change": requirement_change,
        "catalog_version": (item or {}).get("version") if item else None,
        "catalog_sequence": payload.get("sequence"), "catalog_expires_at": payload.get("expires_at"),
        "catalog_asset_forms": (catalog_info or {}).get("forms") or {},
        "checks": checks, "errors": errors, "error_codes": error_codes,
        "material_errors": material_errors, "target_errors": target_errors,
        "material_error_codes": material_error_codes, "target_error_codes": target_error_codes,
        "readiness": {"materials_ready": material_ready, "target_applicability_ready": target_ready,
                      "local_ready": local_ready, "formal_online_ready": formal_ready,
                      "online_live_verified": False, "online_live_status": "not_checked_offline_preflight"},
        "online_live": {
            "verified": False, "status": "not_checked_offline_preflight",
            "required_checks": ["official URLs are anonymously reachable over HTTPS",
                               "published catalog bytes match the approved signed catalog",
                               "published attachments match the approved final-file SHA-256 and sizes"],
        },
        "note": "Read-only local preflight. material_ready certifies candidate resources, signatures and artifacts; target_applicability_ready certifies the declared target client can receive the specified version with the correct form; local_ready/formal_online_ready require both. online_live_verified stays false and must be reported separately. Production keys must be created and kept by the maintainer; never store private keys or passphrases in the repository, logs, evidence or chat.",
    }
    report["command_ok"] = command_ok
    return report


def main(argv=None):
    "ZH: 命令行入口；正式模式仅在材料与声明目标适用性都通过时返回 0，开发模式保留空配置可运行（仍如实报告未就绪），从不把本地结果说成真实上线。\n\nEN: CLI entry; formal mode returns 0 only when material and declared-target applicability both pass, development mode remains runnable with empty config (still honestly reporting not-ready), and local results are never presented as live online verification."
    ap = argparse.ArgumentParser(description="ArrayReader software update go-live preflight (read-only)")
    ap.add_argument("--mode", choices=("formal", "development"), default="formal")
    ap.add_argument("--trust-file")
    ap.add_argument("--sources-file")
    ap.add_argument("--catalog")
    ap.add_argument("--channel", default="stable", choices=("stable", "beta"))
    ap.add_argument("--expected-version")
    ap.add_argument("--current-version", default=APP_VERSION, help="target client version (legacy alias)")
    ap.add_argument("--target-version", help="declared target client version; defaults to --current-version or APP_VERSION")
    ap.add_argument("--target-protocol", "--current-protocol", dest="target_protocol", default=PROTOCOL_VERSION,
                    help="protocol baseline of the target client (default: project PROTOCOL_VERSION)")
    ap.add_argument("--target-os-version", "--current-os-version", "--target-min-os", dest="target_os_version", default=DEFAULT_TARGET_OS_VERSION,
                    help="Windows version baseline of the target client (default: declared Windows baseline; override per release)")
    ap.add_argument("--candidate-dir")
    ap.add_argument("--installer")
    ap.add_argument("--portable")
    ap.add_argument("--json-out")
    a = ap.parse_args(argv)
    report = preflight(trust_path=a.trust_file, sources_path=a.sources_file, catalog_path=a.catalog, channel=a.channel,
                       expected_version=a.expected_version, current_version=a.current_version, target_version=a.target_version,
                       target_protocol=a.target_protocol, target_os_version=a.target_os_version, candidate_dir=a.candidate_dir,
                       installer_path=a.installer, portable_path=a.portable, mode=a.mode)
    text = json.dumps(report, ensure_ascii=False, indent=1)
    if a.json_out:
        Path(a.json_out).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if report.get("command_ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
