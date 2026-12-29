"""ZH: 软件更新交接层：安装计划（签名目录/源/通道/目标/路径/大小/SHA 绑定）、安装前复核，以及与安装器约定的正常退出请求/确认（close request/ack）纯函数。
EN: Software-update handoff layer: install plan bound to the signed catalog/source/channel/target/path/size/SHA, pre-install re-verification, and the close-request/close-ack protocol shared with the installer.

ZH: 新协议文件位于应用数据目录（Windows: %LOCALAPPDATA%\\ArrayLab\\ArrayReader，即 QSettings AppConfigLocation 同目录）：
    update_close_request.json        {schema:1, kind:"arrayreader.update.close", target_app_dir, pid, pids, nonce, requested_utc}
    update_close_ack.<pid>.json      {schema:1, kind:"arrayreader.update.close.ack", target_app_dir, pid, pids, nonce, status:"waiting"|"exiting"|"declined", reason, acked_utc, requested_utc}
    update_close_ack.json            {schema:1, kind:"arrayreader.update.close.ack", target_app_dir, pid, nonce, status, reason, acked_utc} (共享镜像，供兼容读取；多实例可互相覆盖)
EN: Protocol files live in the app data directory (Windows: %LOCALAPPDATA%\\ArrayLab\\ArrayReader, the QSettings AppConfigLocation directory):
    update_close_request.json, one per-PID update_close_ack.<pid>.json, and a shared update_close_ack.json mirror (which another instance may overwrite). Installers prefer the per-PID acknowledgement and only fall back to the shared mirror when its pid matches a target process.

ZH: App 侧轮询（500ms）：read_close_request(app_dir=..., target_app_dir=default_target_app_dir(), pid=os.getpid(), max_age_seconds=...)；收到有效请求立即 ack_close_request(req, "waiting") 表示已受理，安装器据此继续有界等待而不是判为旧版；确认并完成安全收尾后 ack_close_request(req, "exiting") 再退出；不能退出时 ack_close_request(req, "declined", 明确原因) 并保持运行。只对确认文件版本 <= 1.3.0 的旧版在交互授权后请求正常关闭，绝不强杀。
EN: App-side polling (500ms): read_close_request(...) with a freshness limit; immediately write ack_close_request(req, "waiting") on a valid request so the installer continues a bounded wait instead of classifying it as legacy; after confirmation and safe shutdown write ack_close_request(req, "exiting") before exiting; when it cannot exit write ack_close_request(req, "declined", explicit reason) and keep running. Only confirmed legacy targets (file version <= 1.3.0) may be asked to close normally after interactive consent, never force-killed.
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from . import software_update as S
from .version import APP_VERSION, PROTOCOL_VERSION

HANDOFF_SCHEMA = 1
PLAN_KIND = "software_install_plan"
PRODUCT = "ArrayReader"
PRODUCT_ID = "arrayreader"
INSTALLER_FORM = "installer"
INSTALLER_FORMAT = "exe-installer"
PLAN_BINDING_KEYS = (
    "schema", "kind", "product", "item_id", "installer_path", "filename", "version", "current_version",
    "channel", "target_channel", "source", "asset_sha256", "bytes", "install_form", "format", "os", "arch",
    "min_os", "protocol", "asset_url", "catalog_sequence", "catalog_expires_at", "cache_dir",
)
PLAN_REQUIRED_KEYS = (
    "schema", "kind", "product", "item_id", "installer_path", "filename", "version", "current_version", "channel",
    "target_channel", "source", "asset_sha256", "bytes", "install_form", "format", "os", "arch",
    "protocol", "asset_url", "catalog_sequence", "catalog_expires_at", "cache_dir", "identity",
)
CLOSE_REQUEST_KIND = "arrayreader.update.close"
CLOSE_ACK_KIND = "arrayreader.update.close.ack"
CLOSE_REQUEST_NAME = "update_close_request.json"
CLOSE_ACK_NAME = "update_close_ack.json"
CLOSE_PER_PID_ACK_FORMAT = "update_close_ack.{pid}.json"
CLOSE_REQUEST_TTL_SECONDS = 300
CLOSE_FUTURE_SKEW_SECONDS = 120
CLOSE_ACK_GRACE_SECONDS = 8.0
CLOSE_FINAL_WAIT_SECONDS = 45.0
CLOSE_APP_CONFIRM_TIMEOUT_SECONDS = 35.0
CLOSE_APP_TOTAL_TIMEOUT_SECONDS = 43.0
CLOSE_APP_REQUEST_MAX_AGE_SECONDS = 8.0
CLOSE_LEGACY_MAX_VERSION = "1.3.0"
CLOSE_ACK_INTERIM_STATUSES = ("waiting",)
CLOSE_ACK_FINAL_STATUSES = ("exiting", "declined")
CLOSE_ACK_STATUSES = ("waiting", "exiting", "declined")
CLOSE_DECLINE_REASONS = ("recording", "device_busy", "save_failed", "user_cancelled", "capture_active",
                         "firmware_busy", "target_changed", "timeout")
HANDOFF_DIR_NAME = "software_update_handoff"
APP_DATA_DIR_ENV = "ARRAYREADER_APP_DATA_DIR"
HANDOFF_DIR_ENV = "ARRAYREADER_UPDATE_HANDOFF_DIR"


class HandoffError(ValueError):
    """ZH: 交接错误（code 稳定，供 UI/测试判断；detail 为补充说明）。 EN: Handoff error with a stable code for UI/tests and optional detail."""

    def __init__(self, message: str, code: str = "", *, detail: str = ""):
        super().__init__(message)
        self.code = code or message
        self.detail = detail or ""


def _need(cond, message, code, *, detail=""):
    if not cond:
        raise HandoffError(message, code, detail=detail)


# ---------------------------------------------------------------------------
# Paths and normalisation | ZH: 路径与规范化
# ---------------------------------------------------------------------------
def app_data_dir() -> Path:
    """ZH: 应用数据目录（Windows: %LOCALAPPDATA%\\ArrayLab\\ArrayReader，与 QSettings AppConfigLocation 同目录）；可用 ARRAYREADER_APP_DATA_DIR 覆盖（仅测试/隔离）。 
    EN: App data directory (Windows: %LOCALAPPDATA%\\ArrayLab\\ArrayReader, same as QSettings AppConfigLocation); override with ARRAYREADER_APP_DATA_DIR for tests/isolation only."""
    override = os.environ.get(APP_DATA_DIR_ENV, "").strip()
    if override:
        return Path(override)
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "ArrayLab" / "ArrayReader"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "ArrayLab" / "ArrayReader"
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "ArrayLab" / "ArrayReader"


def default_handoff_root() -> Path:
    """ZH: 启动器脚本/参数/状态/日志的默认交接目录（应用数据目录下的 software_update_handoff，独立于安装目录）。 EN: Default handoff directory for launcher script/args/state/log (software_update_handoff under app data, independent of the install directory)."""
    override = os.environ.get(HANDOFF_DIR_ENV, "").strip()
    if override:
        return Path(override)
    return app_data_dir() / HANDOFF_DIR_NAME


def normalize_app_dir(path) -> str:
    """ZH: 规范化应用/安装目录：展开变量与用户目录、转绝对路径、规范分隔符与大小写（Windows 小写）。 EN: Normalise an app/install directory: expand variables/user, make absolute, normalise separators and case (lowercase on Windows)."""
    try:
        s = os.fspath(path)
    except TypeError:
        s = str(path or "")
    s = str(s or "").strip()
    if not s:
        return ""
    s = os.path.expandvars(os.path.expanduser(s))
    try:
        s = os.path.normcase(os.path.normpath(os.path.abspath(s)))
    except Exception:
        return ""
    return s


def canonical_app_dir(path) -> str:
    """ZH: 写协议文件用的目录文本：绝对路径、Windows 反斜杠、去末尾反斜杠、保留大小写（比较时另用规范化）。 EN: Directory text for protocol files: absolute, Windows backslashes, no trailing backslash, original case preserved (comparison normalises separately)."""
    try:
        s = os.fspath(path)
    except TypeError:
        s = str(path or "")
    s = str(s or "").strip()
    if not s:
        return ""
    s = os.path.expandvars(os.path.expanduser(s))
    try:
        return os.path.normpath(os.path.abspath(s))
    except Exception:
        return ""


def dirs_equal(a, b) -> bool:
    """ZH: 规范化、大小写不敏感地比较目录。 EN: Compare directories after normalisation, case-insensitively."""
    na, nb = normalize_app_dir(a), normalize_app_dir(b)
    return bool(na and nb and na.casefold() == nb.casefold())


def default_target_app_dir() -> str:
    """ZH: 当前运行实例的目标安装目录（冻结版=可执行文件所在目录；源码运行=源码根目录，不会匹配安装器目标）；安装器写请求时应填其安装目录。 EN: Target install directory of this instance (frozen = executable directory; source run = source root, which never matches an installer target); installers must write their install directory into requests."""
    if getattr(sys, "frozen", False):
        try:
            return canonical_app_dir(Path(sys.executable).resolve().parent)
        except Exception:
            return canonical_app_dir(Path(sys.executable).parent)
    return canonical_app_dir(Path(__file__).resolve().parents[1])


# ---------------------------------------------------------------------------
# Small helpers | ZH: 小工具
# ---------------------------------------------------------------------------
def _now_utc(now=None) -> datetime:
    if now is None:
        return datetime.now(timezone.utc)
    if isinstance(now, datetime):
        return now.astimezone(timezone.utc) if now.tzinfo else now.replace(tzinfo=timezone.utc)
    if isinstance(now, (int, float)):
        return datetime.fromtimestamp(float(now), tz=timezone.utc)
    return datetime.now(timezone.utc)


def _utc_text(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_utc(text):
    if not isinstance(text, str) or not text.strip():
        return None
    s = text.strip()
    try:
        if s.endswith("Z") or s.endswith("z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def _atomic_write_json(path: Path, doc: dict, *, compact: bool = False, ascii_safe: bool = True):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # ZH: 先写同目录唯一临时文件再原子替换；默认纯 ASCII JSON 便于脚本读取，close 协议用 UTF-8 无 BOM 单行 JSON（与安装器约定一致）。
    # EN: Write a unique sibling temp file then atomically replace; default pure-ASCII JSON for scripts, while the close protocol uses single-line UTF-8 without BOM JSON as agreed with the installer.
    tmp = path.with_name(path.name + ".tmp-" + secrets.token_hex(6))
    try:
        if compact:
            text = json.dumps(doc, ensure_ascii=bool(ascii_safe), separators=(",", ":"), sort_keys=False)
        else:
            text = json.dumps(doc, ensure_ascii=bool(ascii_safe), indent=1, sort_keys=False)
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def _read_json(path: Path):
    try:
        raw = Path(path).read_text(encoding="utf-8-sig")
        obj = json.loads(raw)
        return obj if isinstance(obj, dict) else None
    except FileNotFoundError:
        return None
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Install plan | ZH: 安装计划
# ---------------------------------------------------------------------------
def plan_identity(plan: dict) -> str:
    """ZH: 按绑定字段计算确定性身份（SHA-256，不含 verified/时间戳）。 EN: Deterministic identity (SHA-256) over binding fields only (never verified/timestamps)."""
    fields = {k: plan.get(k) for k in PLAN_BINDING_KEYS}
    canonical = json.dumps(fields, ensure_ascii=True, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _unwrap_plan(plan):
    if isinstance(plan, dict) and isinstance(plan.get("plan"), dict) and "installer_path" not in plan:
        return plan["plan"]
    return plan


def validate_install_plan(plan) -> dict:
    """ZH: 仅校验 plan 自身的结构、资产规则与 identity 自洽（不访问 service/文件）；篡改字段而 identity 未同步会抛 identity_mismatch。 EN: Validate only the plan's own shape, asset rules and identity self-consistency (no service/file access); tampered fields without a matching identity raise identity_mismatch."""
    if isinstance(plan, (str, bytes, os.PathLike, list, tuple)):
        raise HandoffError("a verified install plan is required; installer paths alone are never executed", "plan_required")
    p = _unwrap_plan(plan)
    _need(isinstance(p, dict), "install plan must be an object", "bad_plan")
    missing = [k for k in PLAN_REQUIRED_KEYS if k not in p]
    _need(not missing, "install plan is missing required fields: " + ", ".join(missing), "bad_plan", detail=",".join(missing))
    # ZH: 先核对 identity 自洽，任何未同步重算 identity 的字段篡改（版本/路径/摘要/源等）统一报 identity_mismatch。
    # EN: Check identity self-consistency first so any field tampering without a recomputed identity (version/path/digest/source/...) reports identity_mismatch uniformly.
    identity = str(p.get("identity") or "")
    _need(bool(identity), "install plan identity is missing", "identity_mismatch")
    _need(identity == plan_identity(p), "install plan identity does not match its binding fields", "identity_mismatch")
    _need(p.get("schema") == 1, "install plan schema must be 1", "bad_plan")
    _need(p.get("kind") == PLAN_KIND, "install plan kind is invalid", "bad_plan")
    _need(p.get("product") == PRODUCT, "install plan product must be ArrayReader", "product_mismatch")
    _need(isinstance(p.get("item_id"), str) and p["item_id"].strip() != "", "install plan item id is missing", "product_mismatch", detail="")
    form = str(p.get("install_form") or "").casefold()
    _need(form == INSTALLER_FORM, "only installer assets may be launched; portable ZIP packages are never auto-installed",
          "portable_not_installable" if form == "portable" else "install_form_mismatch")
    _need(str(p.get("format") or "").casefold() == INSTALLER_FORMAT, "install plan format must be exe-installer", "unsupported_format")
    fn = str(p.get("filename") or "")
    _need(bool(fn) and Path(fn).name == fn and "/" not in fn and "\\" not in fn and not fn.startswith("."),
          "install plan filename is unsafe", "unsafe_filename")
    _need(fn.casefold().endswith(".exe"), "installer filename must end with .exe", "unsupported_format")
    ip = str(p.get("installer_path") or "")
    _need(bool(ip) and "\x00" not in ip and not any(c in ip for c in "*?"), "installer path is invalid", "bad_path")
    _need(Path(ip).name == fn, "installer filename does not match plan filename", "filename_mismatch")
    _need(ip.casefold().endswith(".exe"), "installer path must end with .exe", "unsupported_format")
    _need(str(p.get("version") or "") == str(p.get("version") or "") and bool(p.get("version")), "install plan version is missing", "bad_plan")
    tokens = S._version_tokens(fn, filename=True)
    _need(bool(tokens) and all(tok == p.get("version") for tok in tokens),
          "installer filename version does not match plan version", "version_mismatch")
    product_prefix = PRODUCT.casefold() + "-"
    _need(fn.casefold().startswith(product_prefix), "installer filename is not an ArrayReader product asset", "product_mismatch")
    sha = str(p.get("asset_sha256") or "").lower()
    _need(bool(S.re.fullmatch(r"[0-9a-f]{64}", sha)), "install plan asset sha256 is invalid", "bad_sha")
    _need(type(p.get("bytes")) is int and 0 < p["bytes"] <= S.MAX_DOWNLOAD_BYTES, "install plan bytes is invalid", "bad_size")
    src = str(p.get("source") or "")
    _need(bool(src.strip()), "install plan source is missing", "no_source")
    _need(not src.lower().startswith("http://"), "plain HTTP sources are not allowed", "insecure_source")
    aurl = str(p.get("asset_url") or "")
    _need(not aurl.lower().startswith("http://"), "plain HTTP asset URLs are not allowed", "insecure_source")
    return dict(p)


def _resolve_cache_dir(service, cache_dir) -> Path:
    if cache_dir is not None and str(cache_dir) != "":
        raw = cache_dir
    else:
        base = getattr(service, "cache_dir", None)
        if base is None:
            raise HandoffError("cache directory is required to verify the installer file", "no_cache_dir")
        raw = Path(base).resolve().parent / "software_downloads"
    try:
        resolved = Path(os.path.abspath(os.fspath(raw))).resolve()
    except Exception as exc:
        raise HandoffError("installer cache directory is invalid: %s" % (exc,), "cache_dir_missing") from exc
    if not resolved.is_dir():
        raise HandoffError("installer cache directory is missing: %s" % resolved, "cache_dir_missing")
    return resolved


def check_installer_file(path, cache_dir, *, filename: str, bytes_: int, sha256: str) -> Path:
    """ZH: 在显式 cache_dir 内定位已下载安装器（禁止链接/越界/目录扫描），并核对文件名、大小与 SHA-256；返回解析后的真实路径。 EN: Locate a downloaded installer inside the explicit cache_dir (no links/escape/directory scanning) and check filename, size and SHA-256; returns the resolved real path."""
    try:
        raw = os.fspath(path)
    except TypeError:
        raise HandoffError("installer path must be a filesystem path", "bad_path")
    _need(isinstance(raw, str) and bool(raw.strip()) and "\x00" not in raw and not any(c in raw for c in "*?"),
          "installer path is invalid", "bad_path")
    cache = _resolve_cache_dir(None if cache_dir is None else type("_S", (), {"cache_dir": None})(), cache_dir)
    lexical = Path(os.path.abspath(raw))
    try:
        resolved = lexical.resolve(strict=False)
    except Exception as exc:
        raise HandoffError("installer path cannot be resolved: %s" % (exc,), "bad_path") from exc
    _need(not lexical.is_symlink() and not resolved.is_symlink(),
          "installer path must not be a symbolic link", "unsafe_path")
    _need(lexical.is_relative_to(cache) and resolved.is_relative_to(cache) and resolved != cache,
          "installer path is outside the verified download cache", "outside_cache", detail=str(resolved))
    _need(resolved.exists(), "installer file is missing: %s" % resolved, "missing_file")
    _need(resolved.is_file(), "installer path is not a regular file: %s" % resolved, "not_a_file")
    _need(resolved.name == str(filename), "installer filename does not match the signed catalog asset", "filename_mismatch")
    expected_bytes = int(bytes_) if type(bytes_) is int else -1
    actual_bytes = resolved.stat().st_size
    _need(actual_bytes == expected_bytes, "installer size mismatch: expected %s, got %s" % (expected_bytes, actual_bytes), "size_mismatch")
    actual_sha = S.F.sha256_file(resolved).lower()
    _need(actual_sha == str(sha256).lower(), "installer SHA-256 mismatch", "sha256_mismatch")
    return resolved


def _service_now(service) -> float:
    fn = getattr(service, "now", None)
    if callable(fn):
        try:
            return float(fn())
        except Exception:
            pass
    return time.time()


def _decision_error_code(state, reason=""):
    mapping = {
        "expired_catalog": "catalog_expired",
        "skipped": "target_skipped",
        "no_source": "no_source",
        "invalid_catalog": "invalid_catalog",
        "invalid_current_version": "not_available",
        "up_to_date": "not_available",
        "waiting_for_stable": "not_available",
        "no_catalog": "not_available",
        "not_checked": "not_available",
        "checking": "not_ready",
        "network_disabled": "not_available",
        "error": "not_available",
    }
    code = mapping.get(str(state or ""), "not_available")
    if code == "not_available" and reason in ("catalog_rollback", "catalog_conflict", "catalog_invalid", "no_trust", "cache_invalid"):
        code = reason
    return code


def build_install_plan(service, path, cache_dir=None) -> dict:
    """ZH: 用当前 service 重新验签目录并生成确定性安装计划：只接受当前可信/未过期目录中匹配渠道、产品、架构、平台、安装形态、版本的 installer 资产；校验缓存路径、大小、SHA-256。失败抛 HandoffError(code)。
    EN: Re-verify the signed catalog through the current service and build a deterministic install plan: accept only an unexpired installer asset from the current trusted catalog matching channel, product, architecture, platform, install form and version; verify cache path, size and SHA-256. Failures raise HandoffError(code)."""
    _need(service is not None, "software update service is required", "no_service")
    trust = getattr(service, "trust", None)
    _need(not getattr(service, "trust_error", "") and isinstance(trust, dict) and bool(trust.get("keys")),
          "software signing trust is not ready", "no_trust")
    source = str(getattr(service, "source", "") or "")
    _need(source, "no software update source is configured", "no_source")
    _need(not source.lower().startswith("http://"), "plain HTTP update sources are not allowed", "insecure_source")
    channel = str(getattr(service, "channel", "") or "")
    _need(channel in S.CHANNELS, "invalid software update channel", "bad_channel")
    revalidator = getattr(service, "revalidated_catalog", None)
    _need(callable(revalidator), "software update service cannot re-validate the signed catalog", "unsupported_service")
    try:
        payload = revalidator()
    except S.SoftwareError as exc:
        raise HandoffError("signed catalog re-verification failed: %s" % exc, exc.code or "catalog_invalid") from exc
    except Exception as exc:
        raise HandoffError("signed catalog re-verification failed: %s" % exc, getattr(exc, "code", "") or "catalog_invalid") from exc
    _need(isinstance(payload, dict), "re-verified catalog payload is invalid", "invalid_catalog")
    _need(payload.get("channel") == channel, "catalog channel does not match the current channel", "channel_changed")
    now_dt = _now_utc(_service_now(service))
    try:
        expires = S._utc(payload.get("expires_at"))
    except Exception as exc:
        raise HandoffError("signed catalog expiry is invalid", "catalog_expired") from exc
    _need(expires > now_dt, "signed software catalog is expired", "catalog_expired")
    _need(not getattr(service, "_expired_high", None), "a newer verified catalog sequence has expired", "catalog_expired")
    pinfo = getattr(service, "platform_info", None) or S.default_platform_info()
    protocol = str(getattr(service, "protocol", None) or PROTOCOL_VERSION)
    host_version = str(getattr(service, "host_version", None) or APP_VERSION)
    skipped = getattr(service, "skip", None) or {}
    fresh = S.evaluate(payload, current_version=host_version, channel=channel, pinfo=pinfo, protocol=protocol,
                       skipped=skipped, now_utc=now_dt)
    _need(fresh.get("state") == "update_available" and isinstance(fresh.get("target"), dict),
          "no installable update is available for the current state (%s)" % fresh.get("state"),
          _decision_error_code(fresh.get("state"), str(fresh.get("reason") or "")),
          detail=str(fresh.get("reason") or ""))
    target = fresh["target"]
    asset = target.get("_asset")
    _need(isinstance(asset, dict), "update target has no verified installer asset", "bad_asset")
    # ZH: 与当前 service.decision 交叉核对；检查中/最近网络失败/未授权但仍有未过期缓存时，以重新验签的目录为准（lead 已确认允许离线安装）。
    # EN: Cross-check the current service.decision; during checking, after a failed refresh or with network consent off while a verified unexpired cache exists, the re-verified catalog governs (offline install allowed, as agreed with the lead).
    try:
        dec = service.decision()
    except Exception:
        dec = {}
    dstate = str((dec or {}).get("state") or "")
    if dstate == "update_available":
        dtarget = (dec or {}).get("target") or {}
        dasset = dtarget.get("_asset") or {}
        _need(str(dtarget.get("version") or "") == str(target.get("version") or "")
              and str(dtarget.get("channel") or "") == str(target.get("channel") or "")
              and str(dasset.get("sha256") or "").lower() == str(asset.get("sha256") or "").lower(),
              "current decision target differs from the re-verified catalog target", "target_changed")
    elif dstate == "expired_catalog":
        raise HandoffError("signed software catalog is expired", "catalog_expired")
    elif dstate == "skipped":
        raise HandoffError("the target version is skipped by the user", "target_skipped")
    elif dstate == "no_source":
        raise HandoffError("no software update source is configured", "no_source")
    elif dstate in ("invalid_catalog", "invalid_current_version"):
        raise HandoffError("software catalog or current version is invalid", "invalid_catalog")
    # 1) Revocation / status / compatibility / product / version. | ZH: 1) 吊销/状态/兼容性/产品/版本校验。
    _need(target.get("status") == "published", "target item is not published", "target_not_published")
    _need(not S._item_revoked(payload, target), "target item is revoked", "target_revoked")
    _need(asset.get("revoked") is not True, "target installer asset is revoked", "asset_revoked")
    okay, why = S._asset_compatible(target, asset, pinfo, protocol)
    _need(okay, "installer asset is incompatible with this platform: " + str(why), "platform_mismatch" if why not in ("asset_revoked",) else "asset_revoked", detail=str(why))
    # ZH: 资产 URL 为远程时必须是 HTTPS；本地已验签目录允许相对/本地资产路径，明文 HTTP 一律拒绝。
    # EN: A remote asset URL must be HTTPS; local signed catalogs may use relative/local asset paths and plain HTTP is always rejected.
    asset_url_raw = str(asset.get("url") or "")
    _need(asset_url_raw, "installer asset URL is missing", "bad_asset")
    _need(not asset_url_raw.lower().startswith("http://"), "plain HTTP asset URLs are not allowed", "insecure_source")
    _need(not str(S.resolve_asset_url(asset_url_raw, source)).lower().startswith("http://"), "plain HTTP asset URLs are not allowed", "insecure_source")
    form = str(asset.get("install_form", target.get("install_form", "")) or "").strip().casefold()
    pform = str(pinfo.get("install_form", "") or "").strip().casefold()
    if form == "portable" or pform == "portable":
        raise HandoffError("portable ZIP packages are not auto-installed; open the folder and extract manually", "portable_not_installable")
    _need(form == INSTALLER_FORM, "target asset is not an installer (install_form=%r)" % form, "install_form_mismatch")
    _need(pform == INSTALLER_FORM, "the running app install form is not installer (install_form=%r)" % pform, "install_form_mismatch")
    _need(str(asset.get("format") or "").casefold() == INSTALLER_FORMAT, "installer asset format must be exe-installer", "unsupported_format")
    _need(S._os_norm(pinfo.get("os")) == "windows", "Windows installer handoff requires a Windows platform", "platform_mismatch")
    fname = str(asset.get("filename") or "")
    _need(bool(fname) and Path(fname).name == fname and "/" not in fname and "\\" not in fname and not fname.startswith("."),
          "installer asset filename is unsafe", "unsafe_filename")
    _need(fname.lower().endswith(".exe"), "installer asset must be an .exe", "unsupported_format")
    _need(fname.casefold().startswith(PRODUCT.casefold() + "-"), "installer asset filename is not an ArrayReader product asset", "product_mismatch")
    tokens = S._version_tokens(fname, filename=True)
    _need(bool(tokens) and all(tok == target.get("version") for tok in tokens),
          "installer filename version does not match the catalog target version", "version_mismatch")
    product = target.get("product")
    _need(product in (None, "", PRODUCT, PRODUCT_ID), "catalog product does not match ArrayReader", "product_mismatch")
    item_id = str(target.get("id") or "")
    _need(bool(item_id.strip()), "catalog target item id is missing", "product_mismatch")
    # 2) Downloaded cache file: inside explicit cache dir, filename/size/SHA. | ZH: 2) 已下载缓存文件：限定在显式缓存目录内，核对文件名/大小/SHA。
    bytes_ = asset.get("bytes")
    sha = str(asset.get("sha256") or "").lower()
    _need(type(bytes_) is int and 0 < bytes_ <= S.MAX_DOWNLOAD_BYTES, "installer asset size is invalid", "bad_size")
    _need(bool(S.re.fullmatch(r"[0-9a-f]{64}", sha)), "installer asset sha256 is invalid", "bad_sha")
    cache = _resolve_cache_dir(service, cache_dir)
    resolved_path = check_installer_file(path, cache, filename=fname, bytes_=bytes_, sha256=sha)
    plan = {
        "schema": HANDOFF_SCHEMA,
        "kind": PLAN_KIND,
        "product": PRODUCT,
        "item_id": item_id,
        "installer_path": str(resolved_path),
        "filename": fname,
        "version": str(target.get("version") or ""),
        "current_version": host_version,
        "channel": channel,
        "target_channel": str(target.get("channel") or channel),
        "source": source,
        "source_origin": str(getattr(service, "source_origin", "") or ""),
        "asset_sha256": sha,
        "bytes": int(bytes_),
        "install_form": form,
        "format": str(asset.get("format") or ""),
        "os": str(asset.get("os", target.get("os")) or ""),
        "arch": str(asset.get("arch", target.get("arch")) or ""),
        "min_os": str(asset.get("min_os", target.get("min_os")) or ""),
        "protocol": protocol,
        "asset_url": str(asset.get("url") or ""),
        "catalog_sequence": int(payload.get("sequence", 0) or 0),
        "catalog_expires_at": str(payload.get("expires_at") or ""),
        "cache_dir": str(cache),
    }
    plan["identity"] = plan_identity(plan)
    # ZH: 返回前再做一次纯自检，保证产物必可被 verify/launch 接受。 EN: Run the pure self-check before returning so the produced plan is always accepted by verify/launch.
    return validate_install_plan(plan)


def _plan_drift_code(service, plan, fresh=None) -> str:
    # ZH: 用当前 service 的基本状态/当前决策给旧计划漂移分类，返回最具体的原因。 EN: Classify why an old plan drifted using the current service basics/decision and return the most specific code.
    cur_host = str(getattr(service, "host_version", "") or "")
    if cur_host and str(plan.get("current_version") or "") != cur_host:
        return "current_version_changed"
    cur_source = str(getattr(service, "source", "") or "")
    if str(plan.get("source") or "") != cur_source:
        return "source_changed"
    cur_channel = str(getattr(service, "channel", "") or "")
    if str(plan.get("channel") or "") != cur_channel:
        return "channel_changed"
    try:
        dec = service.decision() or {}
    except Exception:
        dec = {}
    target = dec.get("target") or {}
    asset = target.get("_asset") or {}
    if dec.get("state") == "update_available":
        if str(target.get("version") or "") != str(plan.get("version") or ""):
            return "target_changed"
        if str(asset.get("sha256") or "").lower() != str(plan.get("asset_sha256") or "").lower():
            return "asset_changed"
        if str(asset.get("filename") or "") != str(plan.get("filename") or ""):
            return "installer_changed"
    if fresh is not None:
        if str(fresh.get("version") or "") != str(plan.get("version") or ""):
            return "target_changed"
        if str(fresh.get("asset_sha256") or "") != str(plan.get("asset_sha256") or ""):
            return "asset_changed"
        if str(fresh.get("installer_path") or "") != str(plan.get("installer_path") or ""):
            return "installer_changed"
        if str(fresh.get("cache_dir") or "") != str(plan.get("cache_dir") or ""):
            return "cache_dir_changed"
        if str(fresh.get("identity") or "") != str(plan.get("identity") or ""):
            return "identity_mismatch"
    return ""


def verify_install_plan(service, plan) -> dict:
    """ZH: 安装/启动前复核：重新验签目录与哈希缓存文件，逐项对比源/通道/目标/版本/当前版本/资产/路径/缓存目录/identity；失败抛 HandoffError(code)，成功返回重新构建的 plan + verified=True。 
    EN: Re-verify before install/launch: re-verify the signed catalog and hash the cached file, compare source/channel/target/version/current version/asset/path/cache dir/identity; raise HandoffError(code) on drift or return the rebuilt plan + verified=True."""
    p = validate_install_plan(plan)
    # ZH: 先基于当前 service 状态给出精确的漂移原因（不读取旧文件）。 EN: First classify drift from current service state (without reading the old file).
    drift = _plan_drift_code(service, p)
    if drift:
        raise HandoffError("install plan no longer matches the current update state: " + drift, drift)
    cache_dir = p.get("cache_dir")
    try:
        fresh = build_install_plan(service, p.get("installer_path"), cache_dir=cache_dir)
    except HandoffError as exc:
        # ZH: 若文件/目标检查前就已发生源/通道/版本漂移，用更具体的原因覆盖；否则保留原 code（如 filename_mismatch/sha256_mismatch）。 EN: Prefer a more specific source/channel/version drift code when the fresh build failed before file checks; otherwise keep the original code (e.g. filename_mismatch/sha256_mismatch).
        try:
            drift = _plan_drift_code(service, p)
        except Exception:
            drift = ""
        if drift:
            raise HandoffError("install plan no longer matches the current update state: " + drift, drift) from exc
        raise
    for key in PLAN_BINDING_KEYS:
        if p.get(key) != fresh.get(key):
            if key in ("current_version",):
                code = "current_version_changed"
            elif key == "source":
                code = "source_changed"
            elif key == "channel":
                code = "channel_changed"
            elif key in ("version", "target_channel"):
                code = "target_changed"
            elif key in ("asset_sha256", "asset_url"):
                code = "asset_changed"
            elif key in ("installer_path", "filename", "format", "install_form", "os", "arch"):
                code = "installer_changed"
            elif key == "cache_dir":
                code = "cache_dir_changed"
            else:
                code = "identity_mismatch"
            raise HandoffError("install plan field %r changed: %r -> %r" % (key, p.get(key), fresh.get(key)), code)
    if p.get("identity") != fresh.get("identity"):
        raise HandoffError("install plan identity changed", "identity_mismatch")
    out = dict(fresh)
    out["verified"] = True
    return out


# ---------------------------------------------------------------------------
# Close-request / close-ack protocol | ZH: 正常退出请求/确认协议
# ---------------------------------------------------------------------------
def close_request_path(app_dir=None) -> Path:
    """ZH: 安装器写入的关闭请求文件路径。 EN: Path of the close request written by the installer."""
    return Path(app_dir if app_dir is not None else app_data_dir()) / CLOSE_REQUEST_NAME


def write_close_request(*, app_dir=None, target_app_dir=None, pid=None, pids=None, nonce=None,
                        requested_utc=None) -> dict:
    """ZH: 安装器侧：写入正常退出请求（原子写）；pid/pids 为目标 App 的进程号，pid=0 表示广播；target_app_dir 必须是租户安装目录。 EN: Installer side: atomically write a graceful-close request; pid/pids identify target app processes (pid=0 broadcasts); target_app_dir must be the target install directory."""
    adir = Path(app_dir if app_dir is not None else app_data_dir())
    target = canonical_app_dir(target_app_dir if target_app_dir is not None else default_target_app_dir())
    _need(bool(target), "target_app_dir is required", "bad_close_request")
    plist = []
    if pids is not None:
        _need(isinstance(pids, (list, tuple)), "pids must be a list", "bad_close_request")
        for x in pids:
            _need(type(x) is int and x >= 0, "pids must contain non-negative integers", "bad_close_request")
            if x not in plist:
                plist.append(x)
    if pid is None:
        _need(bool(plist), "pid or pids is required", "bad_close_request")
        pid = plist[0]
    _need(type(pid) is int and pid >= 0, "pid must be a non-negative integer", "bad_close_request")
    if not plist:
        plist = [pid] if pid else []
    elif pid not in plist:
        plist.insert(0, pid)
    if nonce is None:
        nonce = secrets.token_hex(16)
    _need(isinstance(nonce, str) and 0 < len(nonce.strip()) <= 128, "nonce must be a non-empty string", "bad_close_request")
    nonce = nonce.strip()
    dt = _parse_utc(requested_utc) if requested_utc is not None else _now_utc()
    _need(dt is not None, "requested_utc must be an ISO-8601 UTC timestamp", "bad_close_request")
    doc = {
        "schema": 1,
        "kind": CLOSE_REQUEST_KIND,
        "target_app_dir": target,
        "pid": pid,
        "pids": plist,
        "nonce": nonce,
        "requested_utc": _utc_text(dt),
    }
    _atomic_write_json(close_request_path(adir), doc, compact=True, ascii_safe=False)
    return dict(doc)


def close_ack_path(app_dir=None, pid=None) -> Path:
    """ZH: 回执文件路径：pid=None 为共享镜像 update_close_ack.json；给定 PID 为专属 update_close_ack.<pid>.json。 EN: Path of an acknowledgement file: pid=None is the shared update_close_ack.json mirror; a PID selects the per-PID update_close_ack.<pid>.json."""
    base = Path(app_dir if app_dir is not None else app_data_dir())
    if pid is None:
        return base / CLOSE_ACK_NAME
    _need(type(pid) is int and pid > 0, "close ack pid must be a positive process id", "bad_close_ack")
    return base / CLOSE_PER_PID_ACK_FORMAT.format(pid=pid)


def _ack_doc_valid(doc, *, target_app_dir=None, nonce=None, pid=None, requested_utc=None,
                   now=None, max_age_seconds: float = CLOSE_REQUEST_TTL_SECONDS) -> bool:
    """ZH: 校验一条 ack 的 schema/kind/nonce/目标目录/PID/状态/原因/新鲜度与请求时间；waiting/exiting 无原因，declined 必须有原因。 EN: Validate one ack's schema/kind/nonce/target/PID/status/reason/freshness and request timestamp; waiting/exiting carry no reason, declined requires one."""
    if not isinstance(doc, dict):
        return False
    if type(doc.get("schema")) is not int or doc.get("schema") != 1:
        return False
    if doc.get("kind") != CLOSE_ACK_KIND:
        return False
    target = doc.get("target_app_dir")
    if not isinstance(target, str) or not target.strip():
        return False
    if target_app_dir is not None and not dirs_equal(target, target_app_dir):
        return False
    ack_nonce = doc.get("nonce")
    if not isinstance(ack_nonce, str) or not ack_nonce.strip() or len(ack_nonce) > 128:
        return False
    if nonce is not None and ack_nonce.strip() != str(nonce).strip():
        return False
    ack_pid = doc.get("pid")
    if type(ack_pid) is not int or ack_pid <= 0:
        return False
    if pid is not None:
        try:
            want_pid = int(pid)
        except Exception:
            return False
        if type(pid) is bool or want_pid <= 0 or ack_pid != want_pid:
            return False
    status = str(doc.get("status") or "")
    if status not in CLOSE_ACK_STATUSES:
        return False
    reason = doc.get("reason")
    if not isinstance(reason, str) or len(reason) > 200:
        return False
    if status == "declined":
        if not reason.strip():
            return False
    elif reason != "":
        return False
    ack_dt = _parse_utc(doc.get("acked_utc"))
    if ack_dt is None:
        return False
    age = (_now_utc(now) - ack_dt).total_seconds()
    try:
        max_age = float(max_age_seconds)
    except Exception:
        max_age = float(CLOSE_REQUEST_TTL_SECONDS)
    if age > max_age or age < -CLOSE_FUTURE_SKEW_SECONDS:
        return False
    doc_req_dt = None
    if doc.get("requested_utc") not in (None, ""):
        doc_req_dt = _parse_utc(doc.get("requested_utc"))
        if doc_req_dt is None:
            return False
    if requested_utc is not None:
        want_req_dt = _parse_utc(requested_utc)
        if want_req_dt is None:
            return False
        if doc_req_dt is not None and abs((doc_req_dt - want_req_dt).total_seconds()) > 0.5:
            return False
        if ack_dt < want_req_dt:
            return False
    elif doc_req_dt is not None and ack_dt < doc_req_dt:
        return False
    return True


def _ack_for_nonce(adir, nonce, target_norm, my_pid, *, now=None, max_age_seconds=CLOSE_REQUEST_TTL_SECONDS) -> bool:
    """ZH: 判断本实例是否已处理此请求：优先本 PID 专属回执，其次仅当共享镜像 pid 与本 PID 一致时回退；避免其他实例的回执互相抑制。 EN: Whether this instance already handled the request: prefer its per-PID ack, then a shared mirror only when its pid is this instance's PID; prevents another instance's ack from suppressing this one."""
    if my_pid > 0:
        own = _read_json(close_ack_path(adir, my_pid))
        if _ack_doc_valid(own, target_app_dir=target_norm, nonce=nonce, pid=my_pid, now=now,
                          max_age_seconds=max_age_seconds):
            return True
    shared = _read_json(close_ack_path(adir))
    return bool(_ack_doc_valid(shared, target_app_dir=target_norm, nonce=nonce,
                               pid=(my_pid if my_pid > 0 else None), now=now,
                               max_age_seconds=max_age_seconds))


def read_close_request(app_dir=None, *, target_app_dir=None, pid=None, now=None,
                       max_age_seconds: float = CLOSE_REQUEST_TTL_SECONDS):
    """ZH: App 侧纯函数：解析并校验关闭请求；仅 schema=1、kind 正确、target_app_dir 规范化大小写不敏感相等、自身 PID 在 pid/pids 或 pid=0、nonce/requested_utc 有效、未过期且本实例未确认过时返回请求 dict，否则 None。 EN: App-side pure function: parse and validate a close request; returns the request dict only when schema=1, kind matches, target_app_dir equals this install dir case-insensitively after normalisation, own PID is in pid/pids or pid=0, nonce/requested_utc are valid, the request is fresh and this instance has not acknowledged it; otherwise None."""
    adir = Path(app_dir if app_dir is not None else app_data_dir())
    path = close_request_path(adir)
    if not path.is_file():
        return None
    try:
        raw = path.read_text(encoding="utf-8-sig")
        doc = json.loads(raw)
    except Exception:
        return None
    if not isinstance(doc, dict):
        return None
    if type(doc.get("schema")) is not int or doc.get("schema") != 1:
        return None
    if doc.get("kind") != CLOSE_REQUEST_KIND:
        return None
    target = doc.get("target_app_dir")
    if not isinstance(target, str) or not target.strip():
        return None
    want_target = target_app_dir if target_app_dir is not None else default_target_app_dir()
    if not dirs_equal(target, want_target):
        return None
    try:
        my_pid = os.getpid() if pid is None else int(pid)
    except Exception:
        return None
    if my_pid < 0:
        return None
    pid0 = doc.get("pid")
    if type(pid0) is not int or pid0 < 0:
        return None
    pids_raw = doc.get("pids", [])
    if pids_raw is None:
        pids_raw = []
    if not isinstance(pids_raw, list) or any(type(x) is not int or x < 0 for x in pids_raw):
        return None
    pids = list(pids_raw)
    if pid0 and pid0 not in pids:
        pids.insert(0, pid0)
    matched = (pid0 == 0) or (my_pid == 0) or (my_pid == pid0) or (my_pid in pids) or (0 in pids)
    if not matched:
        return None
    nonce = doc.get("nonce")
    if not isinstance(nonce, str) or not nonce.strip() or len(nonce) > 128:
        return None
    nonce = nonce.strip()
    req_dt = _parse_utc(doc.get("requested_utc"))
    if req_dt is None:
        return None
    now_dt = _now_utc(now)
    age = (now_dt - req_dt).total_seconds()
    try:
        max_age = float(max_age_seconds)
    except Exception:
        max_age = float(CLOSE_REQUEST_TTL_SECONDS)
    if age > max_age or age < -CLOSE_FUTURE_SKEW_SECONDS:
        return None
    if _ack_for_nonce(adir, nonce, target, my_pid, now=now_dt, max_age_seconds=max_age):
        return None
    out = dict(doc)
    out["pids"] = pids
    return out




def close_request_identity(request) -> dict:
    """ZH: 构造一次关闭请求的规范化身份：schema/kind、规范化目标目录、pid/pids 集合、nonce 与 requested_utc；用于已受理请求的轮次绑定与失效判断。 EN: Build a canonical identity for one close request: schema/kind, normalised target folder, pid/pids set, nonce and requested_utc; used to bind an accepted round and detect invalidation."""
    _need(isinstance(request, dict), "close request must be an object", "bad_close_request")
    target = normalize_app_dir(request.get("target_app_dir"))
    plist = []
    pids_raw = request.get("pids") or []
    if isinstance(pids_raw, (list, tuple)):
        for item in pids_raw:
            if type(item) is int and item >= 0 and item not in plist:
                plist.append(item)
    req_dt = _parse_utc(request.get("requested_utc"))
    return {
        "schema": request.get("schema"),
        "kind": request.get("kind"),
        "target_app_dir": target,
        "pid": request.get("pid"),
        "pids": sorted(plist),
        "nonce": str(request.get("nonce") or "").strip(),
        "requested_utc": _utc_text(req_dt) if req_dt is not None else "",
    }


def inspect_close_request_current(app_dir=None, *, target_app_dir=None, pid=None, now=None):
    """ZH: 专门核对“当前磁盘请求”是否仍指向本实例，供已受理请求复核；返回 (状态, 请求)。状态为 missing/foreign_target/other_pid/invalid/valid。不做 waiting 去重、不施加 8 秒受理期限，也不信任历史回执；首次受理仍应使用 read_close_request。 EN: Dedicated inspection of the current on-disk request for liveness rechecks; returns (status, request) where status is missing/foreign_target/other_pid/invalid/valid. It performs no waiting dedupe, imposes no 8-second acceptance age limit and does not trust historical acks; initial acceptance must still use read_close_request."""
    adir = Path(app_dir if app_dir is not None else app_data_dir())
    path = close_request_path(adir)
    if not path.is_file():
        return "missing", None
    try:
        raw = path.read_text(encoding="utf-8-sig")
        doc = json.loads(raw)
    except Exception:
        return "invalid", None
    if not isinstance(doc, dict):
        return "invalid", None
    if type(doc.get("schema")) is not int or doc.get("schema") != 1:
        return "invalid", None
    if doc.get("kind") != CLOSE_REQUEST_KIND:
        return "invalid", None
    target = doc.get("target_app_dir")
    if not isinstance(target, str) or not target.strip():
        return "invalid", None
    want_target = target_app_dir if target_app_dir is not None else default_target_app_dir()
    if not dirs_equal(target, want_target):
        return "foreign_target", None
    try:
        my_pid = os.getpid() if pid is None else int(pid)
    except Exception:
        return "invalid", None
    if my_pid < 0:
        return "invalid", None
    pid0 = doc.get("pid")
    if type(pid0) is not int or pid0 < 0:
        return "invalid", None
    pids_raw = doc.get("pids", [])
    if pids_raw is None:
        pids_raw = []
    if not isinstance(pids_raw, list) or any(type(x) is not int or x < 0 for x in pids_raw):
        return "invalid", None
    pids = list(pids_raw)
    if pid0 and pid0 not in pids:
        pids.insert(0, pid0)
    matched = (pid0 == 0) or (my_pid == 0) or (my_pid == pid0) or (my_pid in pids) or (0 in pids)
    if not matched:
        return "other_pid", None
    nonce = doc.get("nonce")
    if not isinstance(nonce, str) or not nonce.strip() or len(nonce) > 128:
        return "invalid", None
    req_dt = _parse_utc(doc.get("requested_utc"))
    if req_dt is None:
        return "invalid", None
    if (_now_utc(now) - req_dt).total_seconds() < -CLOSE_FUTURE_SKEW_SECONDS:
        return "invalid", None
    out = dict(doc)
    out["pids"] = pids
    return "valid", out


def read_close_request_current(app_dir=None, *, target_app_dir=None, pid=None, now=None):
    """ZH: 仅返回当前仍有效且指向本实例的请求（不检查 waiting/回执去重与 8s 受理期限）；用于已受理请求的轮次复核。 EN: Return only the current request when it is valid and still targets this instance (no waiting/ack dedupe and no 8s acceptance limit); intended for rechecking an already accepted round."""
    status, req = inspect_close_request_current(app_dir=app_dir, target_app_dir=target_app_dir, pid=pid, now=now)
    return req if status == "valid" else None

def write_close_ack(*, nonce, status, reason="", app_dir=None, target_app_dir=None, pid=None,
                    acked_utc=None, pids=None, requested_utc=None) -> dict:
    """ZH: App 侧：原子写入关闭确认；waiting/exiting 时 reason 必须为空，declined 时必须给出非空 reason（上限200字符）。先写本 PID 专属回执，再写共享镜像供兼容读取。 EN: App side: atomically write a close acknowledgement; waiting/exiting require an empty reason and declined requires a non-empty reason (max 200 chars). Write the per-PID ack first, then the shared mirror for compatible readers."""
    _need(isinstance(nonce, str) and 0 < len(nonce.strip()) <= 128, "nonce must be a non-empty string", "bad_close_ack")
    nonce = nonce.strip()
    status = str(status or "")
    _need(status in CLOSE_ACK_STATUSES, "close ack status must be waiting, exiting or declined", "bad_close_ack")
    reason = "" if reason is None else str(reason)
    if status == "declined":
        _need(bool(reason.strip()), "declined close ack requires a reason", "bad_close_ack")
        _need(len(reason) <= 200, "close ack reason is too long", "bad_close_ack")
    else:
        _need(reason == "", "waiting/exiting close ack must not carry a decline reason", "bad_close_ack")
    target = canonical_app_dir(target_app_dir if target_app_dir is not None else default_target_app_dir())
    _need(bool(target), "target_app_dir is required for close ack", "bad_close_ack")
    if pid is None:
        own_pid = os.getpid()
    elif type(pid) is bool:
        own_pid = 0
    else:
        try:
            own_pid = int(pid)
        except Exception:
            own_pid = 0
    _need(own_pid > 0, "close ack pid must be a positive process id", "bad_close_ack")
    dt = _parse_utc(acked_utc) if acked_utc is not None else _now_utc()
    _need(dt is not None, "acked_utc must be an ISO-8601 UTC timestamp", "bad_close_ack")
    req_text = None
    if requested_utc is not None:
        req_dt = _parse_utc(requested_utc)
        _need(req_dt is not None, "requested_utc must be an ISO-8601 UTC timestamp", "bad_close_ack")
        req_text = _utc_text(req_dt)
    plist = None
    if pids is not None:
        _need(isinstance(pids, (list, tuple)), "pids must be a list", "bad_close_ack")
        plist = []
        for x in pids:
            _need(type(x) is int and x >= 0, "pids must contain non-negative integers", "bad_close_ack")
            if x not in plist:
                plist.append(x)
    adir = Path(app_dir if app_dir is not None else app_data_dir())
    doc = {
        "schema": 1,
        "kind": CLOSE_ACK_KIND,
        "target_app_dir": target,
        "pid": own_pid,
        "nonce": nonce,
        "status": status,
        "reason": reason if status == "declined" else "",
        "acked_utc": _utc_text(dt),
    }
    if plist is not None:
        doc["pids"] = plist
    if req_text is not None:
        doc["requested_utc"] = req_text
    _atomic_write_json(close_ack_path(adir, own_pid), doc, compact=True, ascii_safe=False)
    _atomic_write_json(close_ack_path(adir), doc, compact=True, ascii_safe=False)
    return dict(doc)


def ack_close_request(request, status, reason="", *, app_dir=None, target_app_dir=None, pid=None,
                      acked_utc=None) -> dict:
    """ZH: App 侧便捷入口：对 read_close_request 返回的请求写 ack，自动带 nonce/target_app_dir/pids/requested_utc；若显式 target_app_dir 与请求不一致则拒绝。 EN: App-side convenience: write the ack for a request returned by read_close_request, carrying nonce/target_app_dir/pids/requested_utc automatically; an explicit target_app_dir that disagrees with the request is rejected."""
    _need(isinstance(request, dict), "close request must be an object", "bad_close_request")
    nonce = request.get("nonce")
    req_target = request.get("target_app_dir")
    _need(isinstance(nonce, str) and nonce.strip() != "", "close request nonce is missing", "bad_close_request")
    _need(isinstance(req_target, str) and req_target.strip() != "", "close request target_app_dir is missing", "bad_close_request")
    target = req_target if target_app_dir is None else target_app_dir
    _need(dirs_equal(target, req_target), "close ack target_app_dir does not match the request", "close_target_mismatch")
    req_pids = request.get("pids")
    if req_pids is None:
        req_pids = None
    requested = request.get("requested_utc")
    if requested is not None:
        _need(_parse_utc(requested) is not None, "close request requested_utc is invalid", "bad_close_request")
    # ZH: ack 回显请求里原样的 target_app_dir，保持与安装器“同规范化”约定一致。 EN: Echo the request's exact target_app_dir in the ack to match the installer's same-normalisation rule.
    return write_close_ack(nonce=nonce, status=status, reason=reason, app_dir=app_dir, target_app_dir=req_target,
                           pid=pid, acked_utc=acked_utc, pids=req_pids, requested_utc=requested)




def clear_close_ack_for_round(request, *, app_dir=None, pid=None) -> list:
    """ZH: 仅清理属于指定外部请求轮次且由本实例写出的回执：本 PID 专属回执按 kind/nonce/目标/pid/status/requested_utc 匹配后删除，共享镜像只有 pid、nonce、目标和 requested_utc 都指向本实例本轮时才删除。绝不删除请求文件或其它 PID 的回执。 EN: Clear only ack files that belong to the given external request round and were written by this instance: the own per-PID ack is deleted when kind/nonce/target/pid/status/requested_utc match, and the shared mirror only when pid, nonce, target and requested_utc all identify this instance and round. Never deletes the request file or other PID acks."""
    if not isinstance(request, dict):
        return []
    adir = Path(app_dir if app_dir is not None else app_data_dir())
    try:
        own_pid = os.getpid() if pid is None else int(pid)
    except Exception:
        return []
    if type(pid) is bool or own_pid <= 0:
        return []
    nonce = str(request.get("nonce") or "").strip()
    target = request.get("target_app_dir")
    if not nonce or not isinstance(target, str) or not target.strip():
        return []
    req_dt = _parse_utc(request.get("requested_utc"))
    req_text = _utc_text(req_dt) if req_dt is not None else None
    def matches(doc):
        if not isinstance(doc, dict):
            return False
        if doc.get("kind") != CLOSE_ACK_KIND:
            return False
        if str(doc.get("nonce") or "").strip() != nonce:
            return False
        if not dirs_equal(doc.get("target_app_dir"), target):
            return False
        if doc.get("pid") != own_pid:
            return False
        if str(doc.get("status") or "") not in CLOSE_ACK_STATUSES:
            return False
        if req_text is not None and doc.get("requested_utc") not in (None, ""):
            if _parse_utc(doc.get("requested_utc")) != req_dt:
                return False
        return True
    removed = []
    for path in (close_ack_path(adir, own_pid), close_ack_path(adir)):
        try:
            if matches(_read_json(path)):
                path.unlink(missing_ok=True)
                removed.append(str(path))
        except Exception:
            pass
    return removed


def _read_ack_for_pid(adir, pid, *, target_app_dir=None, nonce=None, requested_utc=None, now=None,
                      max_age_seconds: float = CLOSE_REQUEST_TTL_SECONDS) -> dict | None:
    """ZH: 读取某目标 PID 的有效回执：专属文件优先，共享镜像仅当 pid 与目标一致时回退。 EN: Read a valid ack for one target PID: per-PID file first; fall back to the shared mirror only when its pid matches the target."""
    own = _read_json(close_ack_path(adir, pid))
    if _ack_doc_valid(own, target_app_dir=target_app_dir, nonce=nonce, pid=pid,
                      requested_utc=requested_utc, now=now, max_age_seconds=max_age_seconds):
        return dict(own)
    shared = _read_json(close_ack_path(adir))
    if _ack_doc_valid(shared, target_app_dir=target_app_dir, nonce=nonce, pid=pid,
                      requested_utc=requested_utc, now=now, max_age_seconds=max_age_seconds):
        return dict(shared)
    return None


def read_close_ack(app_dir=None, *, target_app_dir=None, nonce=None, now=None,
                   max_age_seconds: float = CLOSE_REQUEST_TTL_SECONDS, pid=None, pids=None,
                   requested_utc=None):
    """ZH: 安装器侧：读取并校验 App 的关闭确认（waiting/exiting/declined）；给定 pid/pids 时按目标 PID 专属回执优先读取，不匹配的 nonce/目标目录/PID/过期/损坏记录返回 None。未给 pid/pids 时仅读共享镜像以兼容旧调用。 EN: Installer side: read and validate the app's close acknowledgement (waiting/exiting/declined); with pid/pids, prefer target per-PID acks; mismatched nonce/target/PID, stale or corrupt records return None. Without pid/pids only the shared mirror is read for compatibility."""
    adir = Path(app_dir if app_dir is not None else app_data_dir())
    if pid is not None:
        try:
            target_pid = int(pid)
        except Exception:
            return None
        if type(pid) is bool or target_pid <= 0:
            return None
        return _read_ack_for_pid(adir, target_pid, target_app_dir=target_app_dir, nonce=nonce,
                                 requested_utc=requested_utc, now=now, max_age_seconds=max_age_seconds)
    if pids is not None:
        for item in pids:
            try:
                target_pid = int(item)
            except Exception:
                continue
            if type(item) is bool or target_pid <= 0:
                continue
            ack = _read_ack_for_pid(adir, target_pid, target_app_dir=target_app_dir, nonce=nonce,
                                    requested_utc=requested_utc, now=now, max_age_seconds=max_age_seconds)
            if ack is not None:
                return ack
        return None
    doc = _read_json(close_ack_path(adir))
    if _ack_doc_valid(doc, target_app_dir=target_app_dir, nonce=nonce, requested_utc=requested_utc,
                      now=now, max_age_seconds=max_age_seconds):
        return dict(doc)
    return None


def read_close_acks(app_dir=None, *, target_app_dir=None, nonce=None, now=None,
                    max_age_seconds: float = CLOSE_REQUEST_TTL_SECONDS, pids=None,
                    requested_utc=None, include_waiting: bool = True) -> dict:
    """ZH: 读取所有目标 PID 的有效回执，返回 {pid: ack}；专属文件优先，共享镜像仅作缺失时的回退且 pid 必须是目标 PID。 EN: Read valid acks for all target PIDs as {pid: ack}; per-PID files take priority and the shared mirror is only a fallback when absent, with its pid required to be a target PID."""
    adir = Path(app_dir if app_dir is not None else app_data_dir())
    wanted = None
    if pids is not None:
        wanted = []
        for item in pids:
            if type(item) is int and item > 0 and item not in wanted:
                wanted.append(item)
    else:
        discovered = []
        try:
            for path in adir.glob("update_close_ack.*.json"):
                name = path.name
                prefix = "update_close_ack."
                if name.startswith(prefix) and name.endswith(".json"):
                    middle = name[len(prefix):-len(".json")]
                    if middle.isdigit() and int(middle) > 0 and int(middle) not in discovered:
                        discovered.append(int(middle))
        except OSError:
            discovered = []
        wanted = discovered
    out = {}
    for target_pid in sorted(wanted):
        ack = _read_ack_for_pid(adir, target_pid, target_app_dir=target_app_dir, nonce=nonce,
                                requested_utc=requested_utc, now=now, max_age_seconds=max_age_seconds)
        if ack is None:
            continue
        if include_waiting or ack.get("status") in CLOSE_ACK_FINAL_STATUSES:
            out[target_pid] = ack
    shared = _read_json(close_ack_path(adir))
    if _ack_doc_valid(shared, target_app_dir=target_app_dir, nonce=nonce, requested_utc=requested_utc,
                      now=now, max_age_seconds=max_age_seconds):
        shared_pid = shared.get("pid")
        if (wanted is None or shared_pid in wanted) and shared_pid not in out:
            if include_waiting or shared.get("status") in CLOSE_ACK_FINAL_STATUSES:
                out[shared_pid] = dict(shared)
    return {pid: out[pid] for pid in sorted(out)}


def wait_for_close_ack(app_dir=None, *, nonce, target_app_dir=None, timeout: float = CLOSE_FINAL_WAIT_SECONDS,
                       poll: float = 0.25, pids=None, pid=None, requested_utc=None,
                       include_waiting: bool = False) -> dict | None:
    """ZH: 安装器侧辅助：轮询等待匹配 nonce 的目标回执；默认只返回最终状态（exiting/declined），include_waiting=True 时也返回 waiting；多个回执时 declined 优先于 exiting 优先于 waiting。超时返回 None，绝不结束任何进程。 EN: Installer-side helper: poll for matching target acks; by default only final states (exiting/declined) are returned, with include_waiting=True also returning waiting; when several exist declined takes priority over exiting over waiting. Returns None on timeout and never terminates any process."""
    deadline = time.monotonic() + max(0.0, float(timeout))
    priority = {"declined": 0, "exiting": 1, "waiting": 2}
    while True:
        acks = {}
        if pid is not None or pids is not None:
            wanted = [pid] if pid is not None else list(pids or [])
            acks = read_close_acks(app_dir=app_dir, target_app_dir=target_app_dir, nonce=nonce,
                                   pids=wanted, requested_utc=requested_utc,
                                   include_waiting=include_waiting)
        else:
            ack = read_close_ack(app_dir=app_dir, target_app_dir=target_app_dir, nonce=nonce,
                                 requested_utc=requested_utc)
            if ack is not None and (include_waiting or ack.get("status") in CLOSE_ACK_FINAL_STATUSES):
                acks = {ack.get("pid"): ack}
        if acks:
            ordered = sorted(acks.values(), key=lambda a: (priority.get(a.get("status"), 9), a.get("pid", 0)))
            return ordered[0]
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        time.sleep(min(max(0.02, float(poll)), remaining))
