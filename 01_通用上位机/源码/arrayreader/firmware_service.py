"""Firmware center service: local file / HTTPS catalog, cache, async check.

The production trust store is empty (no official source configured).  Test
trust is a separate file with environment='test'; a production build never
loads it unless the caller explicitly constructs FirmwareService(test_mode=True)
in the test harness.
"""
from __future__ import annotations

import hashlib
import json
import os
import ssl
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import firmware as F
from . import resources
from .version import APP_VERSION


class LimitRedirectHandler(urllib.request.HTTPRedirectHandler):
    max_redirections = 3

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch_url(url: str, *, timeout: float = 5.0, max_bytes: int = 4_000_000,
              cafile: str | None = None) -> bytes:
    """One read-only GET with hard size limit.  file:// is allowed for a local source."""
    if url.startswith("file:"):
        p = Path(urllib.parse.unquote(urllib.parse.urlparse(url).path.lstrip("/")))
        # on Windows urlparse of file:///C:/x gives /C:/x
        if not p.exists():
            p = Path(urllib.parse.unquote(url[7:]))
        data = p.read_bytes()
        if len(data) > max_bytes:
            raise ValueError("file too large")
        return data
    if not url.lower().startswith("https://"):
        raise ValueError("只允许 HTTPS 发布源或本地文件源")
    ctx = ssl.create_default_context(cafile=cafile) if cafile else ssl.create_default_context()
    # Limit redirects by installing a handler with max 3; also never allow file: redirects.
    opener = urllib.request.build_opener(LimitRedirectHandler, urllib.request.HTTPSHandler(context=ctx))
    req = urllib.request.Request(url, headers={"User-Agent": "ArrayReader/" + APP_VERSION,
                                                "Accept": "application/json, application/octet-stream"})
    with opener.open(req, timeout=timeout) as r:
        data = r.read(max_bytes + 1)
        if len(data) > max_bytes:
            raise ValueError("response too large")
        return data


def _default_trust_path(environment: str) -> Path:
    name = "production_trust.json" if environment == "production" else "test_trust.json"
    return resources.firmware_dir() / "trust" / name


class FirmwareService:
    def __init__(self, cache_dir, *, host_version=APP_VERSION, test_mode=False,
                 trust_path=None):
        self.cache_dir = Path(cache_dir)
        self.cache = F.CatalogCache(self.cache_dir / "catalog_cache")
        self.downloads = self.cache_dir / "packages"
        self.downloads.mkdir(parents=True, exist_ok=True)
        self.host_version = host_version
        self.test_mode = bool(test_mode)
        self.environment = "test" if test_mode else "production"
        self.trust_path = Path(trust_path) if trust_path else _default_trust_path(self.environment)
        self.trust = {"environment": self.environment, "keys": {}}
        try:
            self.trust = F.load_trust(self.trust_path)
        except Exception:
            pass
        self.source_url = None
        self.source_kind = "none"   # none|https|file
        self.online = False
        self.checking = False
        self.catalog = None
        self.catalog_meta = {}
        self.cached = False
        self.expired = False
        self.error = ""
        self.error_detail = ""
        self.last_check = 0.0
        self.allow_prerelease = False
        self.cafile = None
        self._lock = threading.RLock()
        self._generation = 0
        self._thread = None
        self.download_state = {}

    # ------------------------------------------------------------------ source config
    def configure(self, *, source_url=None, source_kind=None, online: bool = False):
        with self._lock:
            self.source_url = source_url or None
            if source_kind is None:
                source_kind = ("file" if self.source_url and not self.source_url.lower().startswith("https://")
                               else ("https" if self.source_url else "none"))
            self.source_kind = source_kind
            self.online = bool(online)
            self._generation += 1
            # any in-flight check belongs to the previous source/generation:
            # it becomes obsolete and must not keep "checking" stuck true.
            self.checking = False
            self.error = ""
            self.error_detail = ""
            self._load_cached()

    def _load_cached(self):
        """Load signed cache for configured source without any network access."""
        if not self.source_url:
            self.catalog = None
            self.cached = False
            self.expired = False
            return
        try:
            rec = self.cache.load_record(self._source_id())
            verified = self.cache.load_verified(self._source_id(), self.trust) if rec else None
        except Exception:
            verified = None
        if verified:
            self.catalog, meta = verified
            self.cached = True
            self.catalog_meta = meta
            self.expired = F.catalog_expired(self.catalog)
        else:
            # don't leave catalog from another source in view
            self.catalog = None
            self.cached = False
            self.expired = False

    def _source_id(self):
        return self.source_url or "unconfigured"

    # ------------------------------------------------------------------ context for version line
    def version_context(self) -> dict:
        with self._lock:
            return {"have_source": bool(self.source_url), "checking": self.checking,
                    "catalog": self.catalog, "cached": self.cached,
                    "expired": self.expired, "error": self.error,
                    "error_detail": self.error_detail,
                    "checked_at": self.last_check,
                    "allow_prerelease": self.allow_prerelease}

    def context_for(self, device):
        return self.version_context()

    # ------------------------------------------------------------------ async checking
    def check_async(self, *, manual=False) -> bool:
        """Fetch the signed catalog in a background thread. Never blocks capture."""
        with self._lock:
            if not self.source_url:
                return False
            if self.checking:
                return False
            if not manual and not self.online:
                # no network permission -> still allowed to consult local verified cache
                self._load_cached()
                return False
            self.checking = True
            self._generation += 1
            gen = self._generation
            self.error = ""
            self.error_detail = ""
            url = self.source_url
            kind = self.source_kind
        self._thread = threading.Thread(target=self._check_worker, args=(gen, url, kind),
                                        name="FirmwareCheck", daemon=True)
        self._thread.start()
        return True

    def _check_worker(self, gen, url, kind):
        try:
            if kind == "file" or url.startswith("file:"):
                path = url[7:] if url.startswith("file:") else url
                data = Path(path).read_bytes()
            else:
                data = fetch_url(url, timeout=5.0, max_bytes=4_000_000, cafile=self.cafile)
            env = json.loads(data.decode("utf-8"))
            payload_bytes, payload = F.verify_envelope(env, self.trust)
            F.validate_catalog(payload)
            with self._lock:
                if gen != self._generation:
                    return
                try:
                    self.cache.commit(self._source_id(), env)
                except F.CatalogError as e:
                    self.error = "catalog_conflict"
                    self.error_detail = str(e)
                    return
                self.catalog = payload
                self.cached = False
                self.expired = F.catalog_expired(payload)
                self.catalog_meta = {"generation": payload.get("generation"),
                                     "accepted_at": time.time()}
                self.last_check = time.time()
                self.error = ""
        except F.TrustError as e:
            with self._lock:
                if gen == self._generation:
                    self.error = e.code
                    self.error_detail = e.message
        except Exception as e:
            with self._lock:
                if gen == self._generation:
                    self.error = type(e).__name__
                    self.error_detail = str(e)
        finally:
            with self._lock:
                if gen == self._generation:
                    self.checking = False

    def wait_check(self, timeout=20.0):
        t = self._thread
        if t is not None:
            t.join(timeout)
        return not self.checking

    # ------------------------------------------------------------------ offline snapshot import
    def import_catalog_file(self, path):
        """Verify a signed snapshot file and commit if newer; raises on untrusted."""
        env = json.loads(Path(path).read_text(encoding="utf-8"))
        payload_bytes, payload = F.verify_envelope(env, self.trust)
        F.validate_catalog(payload)
        self.cache.commit(self._source_id() if self.source_url else payload["source_id"], env)
        with self._lock:
            self.catalog = payload
            self.cached = True
            self.expired = F.catalog_expired(payload)
            self.catalog_meta = {"generation": payload["generation"]}
            self.error = ""
        return payload

    # ------------------------------------------------------------------ downloads
    def download_target(self, device: dict, target: dict, *, async_download=True):
        """Verify and cache a package.  Returns dict with state and path."""
        with self._lock:
            if device:   # no device context: browser/cache download is allowed, install never is
                comp = F.target_compatibility(device, target)
                if not comp.compatible:
                    return {"ok": False, "error": "；".join(comp.reasons)}
            if F.target_revoked(self.catalog, device, target):
                return {"ok": False, "error": "此版本已撤回，禁止下载/安装"}
            if not target.get("asset"):
                return {"ok": False, "error": "此版本没有可下载的包（asset 为空）"}
            asset = target["asset"]
            url = asset.get("url", "")
            if not (url.startswith("https://") or url.startswith("file:")):
                # relative to the configured catalog source directory
                base = self.source_url or ""
                url = urllib.parse.urljoin(base, url)
            self.download_state[target["version"]] = {"state": "downloading", "error": ""}
            if url.startswith("file:") or Path(url).is_absolute() or self.source_kind == "file":
                if self.source_kind == "file" and not url.startswith("file:"):
                    local = Path(self.source_url).parent / url if not Path(url).is_absolute() else Path(url)
                    url = local.as_uri()
            return self._do_download(target, url, asset)

    def _do_download(self, target, url, asset):
        try:
            data = fetch_url(url, max_bytes=int(asset["size"]) + 1, cafile=self.cafile)
            if len(data) != asset["size"]:
                raise F.TrustError("size_mismatch", "下载大小不符")
            if hashlib.sha256(data).hexdigest() != asset["sha256"]:
                raise F.TrustError("hash_mismatch", "下载摘要不符")
            part = self.downloads / (hashlib.sha256(data).hexdigest() + ".part")
            part.write_bytes(data)
            ctx = F.verify_package_file(part, self.trust, expected=target)
            final = self.downloads / (hashlib.sha256(data).hexdigest() + ".arfw")
            os.replace(part, final)
            rec = {"ok": True, "state": "cached", "path": str(final),
                   "sha256": asset["sha256"], "size": len(data), "version": target["version"],
                   "verified": True}
            self.download_state[target["version"]] = rec
            return rec
        except Exception as e:
            res = {"ok": False, "state": "failed", "error": str(e)}
            self.download_state[target["version"]] = res
            return res

    def verify_cached_package(self, path, target):
        """Re-open and verify before use (defends against replacement)."""
        try:
            asset = target.get("asset") or {}
            if asset.get("sha256") and F.sha256_file(path) != asset["sha256"]:
                return False, "文件摘要与目录不一致（包可能被替换）"
            if asset.get("size") and Path(path).stat().st_size != asset["size"]:
                return False, "文件大小与目录不一致"
            ctx = F.verify_package_file(path, self.trust, expected=target)
            return True, ctx
        except Exception as e:
            return False, str(e)

    def installed_record(self, version):
        return self.download_state.get(version)
