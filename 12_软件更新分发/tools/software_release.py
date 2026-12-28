"""ZH: ArrayReader 软件更新离线维护者工具：生成/备份加密 Ed25519 密钥、导出公钥指纹、生成待签清单、预览签名、独立验签、续签、换钥合并。
EN: Offline maintainer tool for ArrayReader software updates: encrypted Ed25519 keys/backup, public-key/fingerprint export, pending manifest, preview/sign, independent verification, renewal and trust merge.

ZH: 私钥只以口令加密的 PKCS#8 PEM 写入用户指定的仓库/云同步目录之外的位置；本工具拒绝命令行口令与明文私钥导出。
EN: Private keys are stored only as passphrase-encrypted PKCS#8 PEM outside the repository and cloud-sync folders; command-line passphrases and plaintext private-key export are refused.
"""
from __future__ import annotations

import argparse
import base64
import getpass
import hashlib
import json
import os
import secrets
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

TOOL_FILE = Path(__file__).resolve()
TOOL_PACKAGE = TOOL_FILE.parents[1]
PROJECT_ROOT = TOOL_FILE.parents[2]
CLIENT_SRC = PROJECT_ROOT / "01_通用上位机" / "源码"
if str(CLIENT_SRC) not in sys.path:
    sys.path.insert(0, str(CLIENT_SRC))

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from arrayreader import firmware as F
from arrayreader import software_update as S
from arrayreader.semver import parse_semver

KEY_SCHEMA = 1
KEY_KIND = "arrayreader.software.signing-key"
DRAFT_SCHEMA = 1
DRAFT_KIND = "arrayreader.software.pending"
KEY_PURPOSE = "software"
DEFAULT_URL = "https://github.com/hachimi-auv/ArrayReader/releases/download/host-v{version}/{filename}"
ALLOWED_ENVIRONMENTS = ("production", "test")


class ReleaseError(RuntimeError):
    "ZH: 清理过的维护者工具错误（code 便于脚本判断）。\n\nEN: Sanitised maintainer-tool error with a stable code for scripts."

    def __init__(self, message, code="error"):
        super().__init__(message)
        self.code = code


def _fail(message, code="error"):
    "ZH: 抛出带稳定代码的错误。\n\nEN: Raise an error with a stable code."
    raise ReleaseError(message, code)


def say(zh, en=""):
    "ZH: 双行输出中文与英文，方便非开发者阅读。\n\nEN: Print Chinese and English on separate lines for non-developer readability."
    print(zh)
    if en:
        print(en)


def fingerprint(public_bytes):
    "ZH: 原始 32 字节 Ed25519 公钥的 SHA-256（十六进制）。\n\nEN: SHA-256 hex of the raw 32-byte Ed25519 public key."
    return hashlib.sha256(bytes(public_bytes)).hexdigest()


def _utc_now():
    "ZH: 当前 UTC 时间（秒精度）。\n\nEN: Current UTC time at second precision."
    return datetime.now(timezone.utc).replace(microsecond=0)


def _iso(dt):
    "ZH: 输出 Z 结尾的 UTC ISO 时间。\n\nEN: Render a UTC ISO timestamp ending in Z."
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _parse_time(text, label):
    "ZH: 解析 ISO 时间并要求 UTC/带偏移；无效值明确报错。\n\nEN: Parse an ISO timestamp requiring UTC/offset; reject invalid values explicitly."
    try:
        value = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
        if value.tzinfo is None:
            raise ValueError("timezone offset required")
        return value.astimezone(timezone.utc).replace(microsecond=0)
    except Exception as exc:
        _fail("%s must be an ISO-8601 time with Z/offset: %s" % (label, exc), "bad_time")


def _json_dump_text(obj):
    "ZH: 稳定、可读的 UTF-8 JSON。\n\nEN: Stable human-readable UTF-8 JSON."
    return json.dumps(obj, ensure_ascii=False, indent=1, sort_keys=False) + "\n"


def _write_new_text(path, text, *, secret=False):
    "ZH: 独占新建写入；目标存在就拒绝，私钥文件尽量设置为仅当前用户可读写。\n\nEN: Exclusive create; refuse an existing target and restrict a private-key file to the current user where possible."
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(p, "x", encoding="utf-8", newline="\n") as f:
            f.write(text)
    except FileExistsError:
        _fail("refusing to overwrite existing file: %s" % p, "exists")
    if secret:
        try:
            os.chmod(p, 0o600)
        except OSError:
            pass
    return p


def _key_location_forbidden(path):
    "ZH: 拒绝工程根目录、任意 Git 工作树（.git 目录或文件式 worktree）、环境变量声明的同步根及常见 OneDrive/云同步目录名；这是尽力检测，仍需维护者人工确认物理位置。\n\nEN: Reject the project root, any Git work tree (.git directory or file-based worktree), environment-declared sync roots and common OneDrive/cloud folder names; this is best-effort detection and still requires maintainer confirmation of the physical location."
    p = Path(path).resolve()
    try:
        if p == PROJECT_ROOT.resolve() or p.is_relative_to(PROJECT_ROOT.resolve()):
            return "inside the ArrayReader project/repository"
    except Exception:
        pass
    # ZH: .git 可能是目录（普通克隆）或文件（git worktree/子模块）；从目标及所有祖先检查。
    # EN: .git may be a directory (normal clone) or a file (worktree/submodule); check the target and every ancestor.
    for node in [p, *p.parents]:
        try:
            if (node / ".git").exists():
                return "inside a Git work tree (%s)" % node
        except OSError:
            continue
    sync_roots = []
    for key, value in os.environ.items():
        if str(key).lower() in {"onedrive", "onedrivecommercial", "onedriveconsumer", "dropbox", "googledrive",
                               "googledrivesync", "iclouddrive", "nextcloud", "syncthing"}:
            try:
                if value and Path(value).is_absolute():
                    sync_roots.append(Path(value).resolve())
            except Exception:
                pass
    for root in sync_roots:
        try:
            if p == root or p.is_relative_to(root):
                return "inside an active cloud-sync root (%s)" % root
        except Exception:
            pass
    sync_prefixes = ("onedrive", "dropbox", "googledrive", "iclouddrive", "icloud", "boxsync", "box",
                     "nextcloud", "syncthing", "megasync", "pcloud", "amazonclouddrive", "creativecloudfiles")
    for part in p.parts:
        norm = "".join(ch for ch in str(part).lower() if ch.isalnum())
        # ZH: OneDrive/OneDrive for Business/OneDrive - Demo 等都从 onedrive 前缀识别，不只是精确名。
        # EN: OneDrive, OneDrive for Business and OneDrive - Demo all match the onedrive prefix rather than only an exact name.
        if any(norm.startswith(pref) for pref in sync_prefixes):
            return "inside a cloud-sync folder (%s)" % part
    return ""


def _require_private_destination(path):
    "ZH: 写入私钥/备份之前强制检查禁止位置。\n\nEN: Enforce forbidden-location checks before writing a private key or backup."
    why = _key_location_forbidden(path)
    if why:
        _fail("private key material must not be stored %s; choose offline/local storage outside the project and sync folders" % why, "unsafe_key_location")


def _prompt_new_passphrase():
    "ZH: 交互式隐藏口令（两次确认）；不回显、不进入命令行。\n\nEN: Interactive hidden passphrase (confirmed twice), never echoed or passed on the command line."
    try:
        a = getpass.getpass("设置私钥口令（至少 12 个字符，输入时不回显）/ New passphrase (>=12 chars, hidden): ")
        b = getpass.getpass("再次输入口令 / Repeat passphrase: ")
    except (EOFError, KeyboardInterrupt) as exc:
        _fail("passphrase entry cancelled", "cancelled")
    if a != b:
        _fail("passphrases do not match", "passphrase_mismatch")
    if len(a) < 12:
        _fail("passphrase must contain at least 12 characters", "weak_passphrase")
    return a


def _prompt_passphrase(label="私钥口令 / Private-key passphrase: "):
    "ZH: 交互式读取现有口令。\n\nEN: Read an existing passphrase interactively."
    try:
        return getpass.getpass(label)
    except (EOFError, KeyboardInterrupt) as exc:
        _fail("passphrase entry cancelled", "cancelled")


def _key_id_default():
    "ZH: 生成不含秘密的默认密钥 ID。\n\nEN: Generate a default non-secret key ID."
    return "software-%s-%s" % (_utc_now().strftime("%Y%m%d"), secrets.token_hex(4))


def _valid_key_id(key_id):
    "ZH: 密钥 ID 只允许字母、数字、点、下划线和连字符。\n\nEN: Key IDs use only letters, digits, dot, underscore and hyphen."
    return isinstance(key_id, str) and 3 <= len(key_id) <= 64 and all(ch.isalnum() or ch in "._-" for ch in key_id)


def _trust_document(environment, entries, note=""):
    "ZH: 软件专用公钥库文档（schema 1 + purpose=software）。\n\nEN: Software-only public trust document (schema 1 + purpose=software)."
    return {"schema": 1, "environment": environment, "purpose": KEY_PURPOSE, "keys": entries,
            "note": note or "Software-only public trust. Keep private keys offline; never add test keys, firmware/component keys or tokens. / 软件专用公钥库。私钥必须离线保管；不得加入测试密钥、固件/组件公钥或令牌。"}


def _write_key_and_trust(key_file, trust_out, key_id, environment, passphrase):
    "ZH: 在工作函数内生成密钥、加密私钥并导出公钥库。\n\nEN: Generate a key, encrypt the private key and export the public trust inside one worker function."
    if not _valid_key_id(key_id):
        _fail("invalid key_id (use 3-64 letters/digits/dot/underscore/hyphen)", "bad_key_id")
    if environment not in ALLOWED_ENVIRONMENTS:
        _fail("environment must be production or test", "bad_environment")
    key_path, trust_path = Path(key_file), Path(trust_out)
    _require_private_destination(key_path)
    if key_path.exists():
        _fail("refusing to overwrite existing key file: %s" % key_path, "exists")
    if trust_path.exists():
        _fail("refusing to overwrite existing public trust file: %s" % trust_path, "exists")
    if len(passphrase) < 12:
        _fail("passphrase must contain at least 12 characters", "weak_passphrase")
    private_key = Ed25519PrivateKey.generate()
    public_bytes = private_key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    pem = private_key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                    serialization.BestAvailableEncryption(passphrase.encode("utf-8"))).decode("ascii")
    created = _iso(_utc_now())
    key_doc = {"schema": KEY_SCHEMA, "kind": KEY_KIND, "environment": environment, "purpose": KEY_PURPOSE,
               "algorithm": "Ed25519", "key_id": key_id, "created_utc": created,
               "public_b64": base64.b64encode(public_bytes).decode("ascii"),
               "fingerprint_sha256": fingerprint(public_bytes),
               "private_key": {"format": "PKCS8-PEM-encrypted", "encrypted_pem": pem}}
    entry = {"key_id": key_id, "public_b64": base64.b64encode(public_bytes).decode("ascii"),
             "fingerprint_sha256": fingerprint(public_bytes)}
    trust_doc = _trust_document(environment, [entry],
                                "Software-only public trust exported for ArrayReader software updates. / 软件专用公钥库，仅用于 ArrayReader 软件更新。")
    wrote = []
    try:
        _write_new_text(key_path, _json_dump_text(key_doc), secret=True)
        wrote.append(key_path)
        _write_new_text(trust_path, _json_dump_text(trust_doc))
        wrote.append(trust_path)
    except Exception:
        for w in wrote:
            try:
                w.unlink(missing_ok=True)
            except OSError:
                pass
        raise
    return {"key_id": key_id, "environment": environment, "fingerprint_sha256": fingerprint(public_bytes),
            "public_b64": entry["public_b64"], "key_file": str(key_path), "trust_file": str(trust_path)}


def generate_keypair(key_file, trust_out, *, key_id=None, environment="production", passphrase_provider=None):
    "ZH: 生成软件更新 Ed25519 密钥；口令只通过隐藏交互式输入读取。\n\nEN: Generate a software-update Ed25519 key; the passphrase is read only through hidden interactive input."
    provider = passphrase_provider or _prompt_new_passphrase
    passphrase = provider()
    return _write_key_and_trust(key_file, trust_out, key_id or _key_id_default(), environment, passphrase)


def _load_key_doc(key_file):
    "ZH: 只读取公开元数据；不输出/返回私钥密文。\n\nEN: Read public metadata only; never print/return the encrypted private-key material."
    try:
        doc = json.loads(Path(key_file).read_text(encoding="utf-8-sig"))
    except Exception as exc:
        _fail("key file unreadable: %s" % exc, "bad_key_file")
    if not (isinstance(doc, dict) and doc.get("schema") == KEY_SCHEMA and doc.get("kind") == KEY_KIND
            and doc.get("purpose") == KEY_PURPOSE and doc.get("algorithm") == "Ed25519" and doc.get("environment") in ALLOWED_ENVIRONMENTS):
        _fail("key file schema/purpose/environment invalid", "bad_key_file")
    try:
        pub = base64.b64decode(doc["public_b64"], validate=True)
        if len(pub) != 32 or fingerprint(pub) != doc.get("fingerprint_sha256"):
            _fail("key file public key or fingerprint invalid", "bad_key_file")
    except ReleaseError:
        raise
    except Exception:
        _fail("key file public key invalid", "bad_key_file")
    return doc


def _public_entry_from_key_file(key_file):
    "ZH: 从密钥文件公开元数据构建公钥库条目；不需要口令读取私钥。\n\nEN: Build a trust entry from key-file public metadata; the private key is not decrypted."
    doc = _load_key_doc(key_file)
    return {"key_id": doc["key_id"], "public_b64": doc["public_b64"], "fingerprint_sha256": doc["fingerprint_sha256"]}, doc


def export_public(key_file, trust_out):
    "ZH: 导出单把密钥的公开信任文件并打印指纹；拒绝覆盖已有文件。\n\nEN: Export a single-key public trust file and print its fingerprint; refuse to overwrite."
    entry, doc = _public_entry_from_key_file(key_file)
    trust_doc = _trust_document(doc["environment"], [entry],
                                "Software-only public trust exported for ArrayReader software updates. / 软件专用公钥库，仅用于 ArrayReader 软件更新。")
    _write_new_text(trust_out, _json_dump_text(trust_doc))
    return {"key_id": entry["key_id"], "environment": doc["environment"], "public_b64": entry["public_b64"],
            "fingerprint_sha256": entry["fingerprint_sha256"], "trust_file": str(trust_out)}


def merge_trust(old_trust, key_files, out):
    "ZH: 生成过渡信任库：保留旧公钥并追加新公钥；同 key_id 不同公钥立即拒绝。\n\nEN: Build a transition trust store: retain old keys and append new ones; reject a duplicate key_id with different public bytes."
    old_path = Path(old_trust)
    try:
        old = json.loads(old_path.read_text(encoding="utf-8-sig"))
        if not (old.get("schema") == 1 and old.get("environment") in ALLOWED_ENVIRONMENTS and old.get("purpose") == KEY_PURPOSE):
            _fail("old trust must be schema=1 purpose=software with a valid environment", "bad_trust")
        entries = [dict(k) for k in old.get("keys", [])]
    except ReleaseError:
        raise
    except Exception as exc:
        _fail("old trust unreadable: %s" % exc, "bad_trust")
    env = old["environment"]
    by_id = {k["key_id"]: k["public_b64"] for k in entries}
    for kf in key_files:
        entry, doc = _public_entry_from_key_file(kf)
        if doc["environment"] != env:
            _fail("key-file environment %s does not match old trust %s" % (doc["environment"], env), "environment_mismatch")
        if entry["key_id"] in by_id:
            if by_id[entry["key_id"]] != entry["public_b64"]:
                _fail("key_id already exists with different public key: %s" % entry["key_id"], "key_conflict")
            continue
        by_id[entry["key_id"]] = entry["public_b64"]
        entries.append(entry)
    _write_new_text(out, _json_dump_text(_trust_document(env, entries)))
    return {"trust_file": str(out), "environment": env,
            "keys": [{"key_id": e["key_id"], "fingerprint_sha256": e.get("fingerprint_sha256") or fingerprint(base64.b64decode(e["public_b64"]))} for e in entries]}


def backup_key(key_file, trust_file, out_dir):
    "ZH: 备份加密私钥与公钥库到离线介质目录；绝不写明文私钥，不覆盖已有文件。\n\nEN: Back up the encrypted private key and public trust to offline media; never write plaintext keys or overwrite files."
    src_key, src_trust = Path(key_file), Path(trust_file)
    _load_key_doc(src_key)
    if not src_trust.is_file():
        _fail("trust file missing: %s" % src_trust, "bad_trust")
    dst_dir = Path(out_dir)
    dst_key, dst_trust = dst_dir / src_key.name, dst_dir / src_trust.name
    _require_private_destination(dst_key)
    if dst_key.exists() or dst_trust.exists():
        _fail("backup target already exists; choose a new empty folder", "exists")
    dst_dir.mkdir(parents=True, exist_ok=True)
    _write_new_text(dst_key, src_key.read_text(encoding="utf-8"), secret=True)
    try:
        _write_new_text(dst_trust, src_trust.read_text(encoding="utf-8-sig"))
    except Exception:
        try:
            dst_key.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return {"backup_key": str(dst_key), "backup_trust": str(dst_trust), "encrypted": True}


def _load_private_key(key_doc, passphrase):
    "ZH: 用口令解密 PKCS#8 私钥并核对 AI 生成文件记录的公钥；错误口令不泄露任何密钥材料。\n\nEN: Decrypt the PKCS#8 key with the passphrase and verify it against the recorded public key; a bad passphrase leaks no key material."
    try:
        pem = key_doc["private_key"]["encrypted_pem"]
        key = serialization.load_pem_private_key(pem.encode("ascii"), password=passphrase.encode("utf-8"))
    except Exception:
        _fail("passphrase incorrect or private key unreadable", "bad_passphrase")
    if not isinstance(key, Ed25519PrivateKey):
        _fail("private key is not Ed25519", "bad_key_file")
    pub = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    if base64.b64encode(pub).decode("ascii") != key_doc.get("public_b64"):
        _fail("private key does not match recorded public key", "bad_key_file")
    return key, pub


def keycheck(key_file, trust_file, *, passphrase_provider=None):
    "ZH: 输入口令验证私钥与公钥库匹配并打印指纹；只用于恢复/备份演练。\n\nEN: Verify key decryption and trust match with a hidden passphrase and print the fingerprint; used for restore/backup drills."
    doc = _load_key_doc(key_file)
    key, pub = _load_private_key(doc, (passphrase_provider or _prompt_passphrase)())
    trust = S.load_software_trust(trust_file, environment=doc["environment"])
    trusted = trust.get("keys", {}).get(doc["key_id"])
    ok = trusted == pub
    if not ok:
        _fail("public key is not trusted by the supplied trust file", "untrusted_key")
    return {"ok": True, "key_id": doc["key_id"], "environment": doc["environment"], "fingerprint_sha256": fingerprint(pub)}


def _rel_inside(path, root):
    "ZH: 只允许最终文件位于待签清单目录树内，草稿不记录绝对本机路径。\n\nEN: Final files must live inside the draft directory tree; drafts never record absolute machine paths."
    p = Path(path).resolve()
    try:
        if not p.is_relative_to(Path(root).resolve()):
            raise ValueError
        return p.relative_to(Path(root).resolve()).as_posix()
    except Exception:
        _fail("final asset must be inside the draft/release folder so no absolute local path is stored: %s" % path, "asset_outside_folder")


def _https_versioned_url(url, version, filename):
    "ZH: 资产链接必须是无用户名/口令的 HTTPS、路径包含版本且文件名为最后一段（没有查询/片段）。\n\nEN: Asset URLs must be credential-free HTTPS, contain the version and end with the filename (no query/fragment)."
    try:
        u = urlparse(str(url))
        if u.scheme.lower() != "https" or not u.netloc or u.username is not None or u.password is not None:
            return False
        if u.query or u.fragment:
            return False
        if str(version) not in u.path:
            return False
        return u.path.rsplit("/", 1)[-1] == str(filename)
    except Exception:
        return False


def _official_asset_url(url, version, filename):
    "ZH: 正式 GitHub Release 路径必须精确为 hachimi-auv/ArrayReader、标签 host-v<版本>、真实附件名；自定义非 GitHub HTTPS 源仍按版本/文件名规则。\n\nEN: The official GitHub Release path must be exactly hachimi-auv/ArrayReader, tag host-v<version> and the real asset filename; custom non-GitHub HTTPS sources keep the version/filename rule."
    try:
        u = urlparse(str(url))
        if u.scheme.lower() != "https" or not u.netloc or u.username is not None or u.password is not None or u.query or u.fragment:
            return False
        if u.hostname and u.hostname.lower() == "github.com":
            parts = [p for p in u.path.split("/") if p]
            return parts == ["hachimi-auv", "ArrayReader", "releases", "download", "host-v%s" % version, filename]
        return _https_versioned_url(url, version, filename)
    except Exception:
        return False


def _expected_asset_filename(version, install_form):
    "ZH: 官方 Windows x64 资产名：安装版 setup.exe，便携版 ZIP。\n\nEN: Official Windows x64 asset names: installer setup.exe and portable ZIP."
    if install_form == "installer":
        return "ArrayReader-%s-win-x64-setup.exe" % version
    return "ArrayReader-%s-win-x64.zip" % version


def _check_asset_contract(a):
    "ZH: 独立核对资产形态、文件名、格式、OS、架构与 URL；任何不匹配都在生成/签名/预检前拒绝。\n\nEN: Independently check asset form, filename, format, OS, architecture and URL; every mismatch is rejected before generation/signing/preflight."
    form = a.get("install_form")
    if form not in ("installer", "portable"):
        _fail("asset install_form must be installer or portable", "bad_asset_form")
    version = str(a.get("version", ""))
    if not version:
        _fail("asset version missing", "bad_asset_version")
    if str(a.get("filename", "")) != _expected_asset_filename(version, form):
        _fail("asset filename does not match official Windows %s name for version %s: %s" % (form, version, a.get("filename")), "bad_asset_filename")
    expected_fmt = "exe-installer" if form == "installer" else "zip-portable"
    if str(a.get("format", "")) != expected_fmt:
        _fail("asset format must be %s for %s" % (expected_fmt, form), "bad_asset_format")
    if S._os_norm(a.get("os", "")) != "windows" or S._arch_norm(a.get("arch", "")) != "x64":
        _fail("official Windows assets must be os=Windows arch=x64", "bad_asset_platform")
    if not _official_asset_url(a.get("url"), version, a.get("filename")):
        _fail("asset URL must be a versioned GitHub host-v%s release URL with exact repository/tag/filename, or a custom HTTPS versioned URL: %s" % (version, a.get("url")), "bad_asset_url")
    return True


def _asset_spec(file_path, root, url, version, install_form, *, fmt=None, os_name="Windows", arch="x64", min_os="10.0", protocol_range="1.0-1.0"):
    "ZH: 计算最终文件字节数/SHA-256 并构造资产清单字段。\n\nEN: Compute final-file bytes/SHA-256 and build the asset manifest fields."
    p = Path(file_path)
    if not p.is_file():
        _fail("final asset file missing: %s" % p, "missing_asset")
    rel = _rel_inside(p, root)
    filename = p.name
    expected_name = _expected_asset_filename(version, install_form)
    if filename != expected_name:
        _fail("final %s file must be named %s (got %s)" % (install_form, expected_name, filename), "bad_asset_filename")
    expected_fmt = "exe-installer" if install_form == "installer" else "zip-portable"
    if fmt is not None and fmt != expected_fmt:
        _fail("asset format must be %s for %s" % (expected_fmt, install_form), "bad_asset_format")
    if S._os_norm(os_name) != "windows" or S._arch_norm(arch) != "x64":
        _fail("official Windows assets must be os=Windows arch=x64", "bad_asset_platform")
    if not _official_asset_url(url, version, filename):
        _fail("asset URL must be a versioned GitHub host-v%s release URL with exact repository/tag/filename, or a custom HTTPS versioned URL: %s" % (version, url), "bad_asset_url")
    data = p.read_bytes()
    a = {"file": rel, "filename": filename, "url": str(url), "bytes": len(data),
         "sha256": hashlib.sha256(data).hexdigest(), "format": expected_fmt,
         "os": os_name, "arch": arch, "install_form": install_form, "min_os": min_os,
         "protocol_range": protocol_range}
    _check_asset_contract(dict(a, version=str(version)))
    return a


def _draft_payload(draft):
    "ZH: 从待签草稿生成客户端目录载荷（schema=1、kind=software、单项 item）。\n\nEN: Build the client catalog payload from a pending draft (schema=1, kind=software, single item)."
    if not (isinstance(draft, dict) and draft.get("schema") == DRAFT_SCHEMA and draft.get("kind") == DRAFT_KIND
            and draft.get("purpose") == KEY_PURPOSE):
        _fail("not an ArrayReader software pending draft (schema=1, purpose=software)", "bad_draft")
    if draft.get("channel") not in S.CHANNELS:
        _fail("draft channel invalid", "bad_channel")
    if draft.get("environment") not in ALLOWED_ENVIRONMENTS:
        _fail("draft environment invalid", "bad_environment")
    if parse_semver(str(draft.get("version", ""))) is None:
        _fail("draft version invalid", "bad_version")
    raw_assets = draft.get("assets", [])
    if not isinstance(raw_assets, list) or len(raw_assets) != 2:
        _fail("draft must contain exactly two assets: one installer and one portable", "bad_asset_forms")
    forms = [a.get("install_form") for a in raw_assets if isinstance(a, dict)]
    if sorted(forms) != ["installer", "portable"]:
        _fail("draft must contain exactly one installer and one portable asset (duplicate/missing form refused)", "bad_asset_forms")
    assets = []
    for a in raw_assets:
        if not isinstance(a, dict):
            _fail("draft asset must be an object", "bad_draft")
        checked = dict(a, version=str(draft["version"]))
        _check_asset_contract(checked)
        assets.append({k: v for k, v in checked.items() if k not in ("file", "version")})
    item = {"id": draft.get("item_id") or "arrayreader", "version": draft["version"], "channel": draft["channel"],
            "status": draft.get("status") or "published", "notes": draft.get("notes"), "assets": assets}
    payload = {"schema": 1, "kind": "software", "channel": draft["channel"], "sequence": draft.get("sequence"),
               "issued_at": draft.get("issued_at"), "expires_at": draft.get("expires_at"), "items": [item], "revoked": []}
    return payload


def validate_draft(draft_path):
    "ZH: 重新读取最终文件并复算长度/SHA-256，校验 URL、版本、通道与客户端目录规则。\n\nEN: Re-read final files, recompute bytes/SHA-256 and validate URLs, version, channel and client catalog rules."
    draft_path = Path(draft_path)
    try:
        draft = json.loads(draft_path.read_text(encoding="utf-8-sig"))
    except Exception as exc:
        _fail("pending draft unreadable: %s" % exc, "bad_draft")
    root = draft_path.resolve().parent
    rehashed = []
    for a in draft.get("assets", []):
        if not (isinstance(a, dict) and isinstance(a.get("file"), str)):
            _fail("draft asset lacks relative final-file reference", "bad_draft")
        p = Path(a["file"])
        if p.is_absolute() or ".." in p.parts:
            _fail("draft must not contain absolute or escaping file paths", "unsafe_path")
        fp = (root / p).resolve()
        _rel_inside(fp, root)
        if not fp.is_file():
            _fail("final asset missing: %s" % fp, "missing_asset")
        data = fp.read_bytes()
        if len(data) != a.get("bytes") or hashlib.sha256(data).hexdigest() != str(a.get("sha256", "")).lower():
            _fail("final file changed after draft creation; regenerate pending draft: %s" % fp.name, "asset_changed")
        if fp.name != a.get("filename"):
            _fail("asset filename does not match final file", "bad_filename")
        rehashed.append({"file": a["file"], "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})
    raw_assets = draft.get("assets", [])
    if isinstance(raw_assets, list):
        files = [str(a.get("file", "")) for a in raw_assets if isinstance(a, dict)]
        shas = [str(a.get("sha256", "")).lower() for a in raw_assets if isinstance(a, dict)]
        names = [str(a.get("filename", "")).casefold() for a in raw_assets if isinstance(a, dict)]
        if len(set(files)) != len(files) or len(set(shas)) != len(shas) or len(set(names)) != len(names):
            _fail("duplicate final file/asset across installer and portable forms", "duplicate_asset_file")
    # ZH: 签名前也检查草稿的来源记录：首次只能序号1，后续必须有更低序号的上份摘要记录；不能手改成无来源的后续发版。
    # EN: Pre-sign validation also checks the draft provenance record: initial allows only sequence 1, later drafts need a lower-sequence previous digest record; a hand-edited later release cannot drop provenance.
    prev_rec = draft.get("previous")
    seq = draft.get("sequence")
    if not isinstance(seq, int) or seq < 1:
        _fail("draft sequence must be a positive integer", "bad_sequence")
    if not isinstance(prev_rec, dict):
        _fail("pending draft lacks previous catalog provenance; regenerate with --initial or --previous", "previous_required")
    if prev_rec.get("initial") is True:
        if seq != 1:
            _fail("initial source provenance requires sequence 1", "initial_sequence_not_one")
    else:
        prev_seq = prev_rec.get("sequence")
        if (not isinstance(prev_seq, int) or prev_seq < 1 or prev_seq >= seq
                or not isinstance(prev_rec.get("sha256"), str) or len(prev_rec.get("sha256", "")) != 64
                or not str(prev_rec.get("filename") or "")):
            _fail("later pending drafts require a valid lower-sequence previous catalog record", "bad_previous_record")
    payload = _draft_payload(draft)
    try:
        S.validate_software_catalog(payload, expected_channel=draft.get("channel"))
    except Exception as exc:
        _fail("draft violates client catalog validation: %s" % exc, getattr(exc, "code", "") or "bad_draft")
    issued = _parse_time(draft.get("issued_at"), "issued_at")
    expires = _parse_time(draft.get("expires_at"), "expires_at")
    if expires <= issued:
        _fail("expires_at must be after issued_at", "bad_time")
    if parse_semver(str(draft.get("version", ""))).is_prerelease and draft.get("channel") == "stable":
        _fail("stable channel must not publish a prerelease version", "bad_version")
    return draft, payload, rehashed


def _days_left(expires_at, now=None):
    "ZH: 相对当前 UTC 的剩余天数（可为负）。\n\nEN: Remaining days relative to UTC now (may be negative)."
    return int((_parse_time(expires_at, "expires_at") - (now or _utc_now())).total_seconds() // 86400)


def _preview_text(draft, rehashed):
    "ZH: 给维护者确认的中英双语摘要：版本、通道、序号、有效期、URL、文件、大小与 SHA-256。\n\nEN: Bilingual confirmation summary for the maintainer: version, channel, sequence, validity, URLs, files, sizes and SHA-256."
    lines = ["版本 / Version: %s" % draft.get("version"), "通道 / Channel: %s" % draft.get("channel"),
             "序号 / Sequence: %s" % draft.get("sequence"), "环境 / Environment: %s" % draft.get("environment"),
             "发布 / Issued: %s" % draft.get("issued_at"), "到期 / Expires: %s (%s days left)" % (draft.get("expires_at"), _days_left(draft.get("expires_at"))),
             "中文说明 / zh-CN: %s" % draft.get("notes", {}).get("zh-CN", ""),
             "English notes: %s" % draft.get("notes", {}).get("en-US", "")]
    for a, r in zip(draft.get("assets", []), rehashed):
        lines += ["资产 / Asset: %s (%s)" % (a.get("filename"), a.get("install_form")),
                  "  URL: %s" % a.get("url"), "  Final file: %s" % a.get("file"),
                  "  Bytes: %s" % r["bytes"], "  SHA-256: %s" % r["sha256"]]
    return "\n".join(lines)


def prepare_draft(out_path, *, channel, version, sequence, installer, portable, notes_zh, notes_en,
                  installer_url=None, portable_url=None, issued_at=None, expires_days=180, expires_at=None,
                  previous=None, trust_file=None, environment="production", item_id="arrayreader",
                  os_name="Windows", arch="x64", min_os="10.0", protocol_range="1.0-1.0", initial=False):
    "ZH: 根据最终 EXE/ZIP 生成待签清单；文件必须位于输出目录树内，拒绝覆盖已有草稿。\n\nEN: Build a pending manifest from final EXE/ZIP files; files must be inside the output folder tree and existing drafts are never overwritten."
    if channel not in S.CHANNELS:
        _fail("channel must be stable or beta", "bad_channel")
    if environment not in ALLOWED_ENVIRONMENTS:
        _fail("environment must be production or test", "bad_environment")
    if parse_semver(str(version)) is None:
        _fail("version is not valid semantic version", "bad_version")
    if not isinstance(sequence, int) or sequence < 1:
        _fail("sequence must be a positive integer", "bad_sequence")
    if not str(notes_zh).strip() or not str(notes_en).strip():
        _fail("both zh-CN and en-US release notes are required", "missing_notes")
    out_path = Path(out_path)
    if out_path.exists():
        _fail("refusing to overwrite existing pending draft: %s" % out_path, "exists")
    root = out_path.resolve().parent
    root.mkdir(parents=True, exist_ok=True)
    issued = _parse_time(issued_at, "issued_at") if issued_at else _utc_now()
    if expires_at:
        expires = _parse_time(expires_at, "expires_at")
    else:
        try:
            days = int(expires_days)
        except Exception:
            days = 0
        if days < 1 or days > 3650:
            _fail("expires_days must be 1..3650", "bad_time")
        expires = issued + timedelta(days=days)
    if expires <= issued or expires <= _utc_now():
        _fail("expires_at must be after issued_at and in the future", "bad_time")
    prev_info = None
    if initial and previous:
        _fail("initial source creation must not include a previous catalog", "initial_with_previous")
    if previous:
        if not trust_file:
            _fail("--previous requires --trust-file so the previous catalog can be verified", "missing_trust")
        trust = S.load_software_trust(trust_file, environment=environment)
        try:
            env_prev = json.loads(Path(previous).read_text(encoding="utf-8-sig"))
            _pb, old = S.verify_software_envelope(env_prev, trust)
            S.validate_software_catalog(old, expected_channel=channel)
        except Exception as exc:
            _fail("previous signed catalog failed verification: %s" % exc, getattr(exc, "code", "") or "bad_previous")
        if int(old.get("sequence", 0)) >= int(sequence):
            _fail("sequence must increase for each channel: previous=%s new=%s" % (old.get("sequence"), sequence), "sequence_not_increasing")
        prev_info = {"sequence": old.get("sequence"), "sha256": hashlib.sha256(Path(previous).read_bytes()).hexdigest(), "filename": Path(previous).name}
    elif not initial:
        _fail("subsequent release requires --previous with its verified --trust-file (or an independent trusted sequence record); use --initial only for the first source initialization", "previous_required")
    else:
        if int(sequence) != 1:
            _fail("explicit initial source creation must use sequence 1", "initial_sequence_not_one")
        prev_info = {"initial": True}
    if not installer or not portable:
        _fail("both final installer (.exe) and portable (.zip) files are required", "missing_asset")
    if Path(installer).resolve() == Path(portable).resolve():
        _fail("installer and portable must be two different final files", "duplicate_asset_file")
    inst_url = installer_url or DEFAULT_URL.format(version=version, filename=Path(installer).name)
    port_url = portable_url or DEFAULT_URL.format(version=version, filename=Path(portable).name)
    assets = [_asset_spec(installer, root, inst_url, version, "installer", fmt="exe-installer", os_name=os_name, arch=arch, min_os=min_os, protocol_range=protocol_range),
              _asset_spec(portable, root, port_url, version, "portable", fmt="zip-portable", os_name=os_name, arch=arch, min_os=min_os, protocol_range=protocol_range)]
    if assets[0]["filename"].casefold() == assets[1]["filename"].casefold() or assets[0]["sha256"] == assets[1]["sha256"]:
        _fail("installer and portable contain duplicate file identity/content", "duplicate_asset_file")
    draft = {"schema": DRAFT_SCHEMA, "kind": DRAFT_KIND, "environment": environment, "purpose": KEY_PURPOSE,
             "created_utc": _iso(_utc_now()), "item_id": item_id, "version": version, "channel": channel,
             "sequence": sequence, "issued_at": _iso(issued), "expires_at": _iso(expires),
             "notes": {"zh-CN": str(notes_zh).strip(), "en-US": str(notes_en).strip()}, "assets": assets,
             "previous": prev_info}
    _draft_payload(draft)
    try:
        S.validate_software_catalog(_draft_payload(draft), expected_channel=channel)
    except Exception as exc:
        _fail("draft violates client catalog validation: %s" % exc, getattr(exc, "code", "") or "bad_draft")
    _write_new_text(out_path, _json_dump_text(draft))
    return {"draft": str(out_path), "preview": _preview_text(draft, validate_draft(out_path)[2])}


def renew_draft(previous, trust_file, out_path, *, installer, portable, expires_days=180, issued_at=None):
    "ZH: 同版本续签：验证旧目录、重读最终文件并核对未改动，生成序号+1、新的有效期草稿。\n\nEN: Renew the same version: verify the old catalog, re-read final files and confirm they are unchanged, then build a draft with sequence+1 and new validity."
    trust = S.load_software_trust(trust_file, environment="production")
    try:
        env_prev = json.loads(Path(previous).read_text(encoding="utf-8-sig"))
        _pb, old = S.verify_software_envelope(env_prev, trust)
        S.validate_software_catalog(old)
    except Exception as exc:
        _fail("previous signed catalog failed verification: %s" % exc, getattr(exc, "code", "") or "bad_previous")
    if env_prev.get("environment") != "production" or env_prev.get("kind") != "software":
        _fail("renewal requires a production software-signed catalog", "bad_previous")
    items = old.get("items", [])
    if len(items) != 1:
        _fail("renewal supports single-item software catalogs produced by this tool", "bad_previous")
    item = items[0]
    if item.get("status") != "published" or int(old.get("sequence", 0)) < 1:
        _fail("only a published single item can be renewed", "bad_previous")
    out_path = Path(out_path)
    if out_path.exists():
        _fail("refusing to overwrite existing pending draft: %s" % out_path, "exists")
    root = out_path.resolve().parent
    root.mkdir(parents=True, exist_ok=True)
    asset_by_form = {a.get("install_form"): a for a in item.get("assets", []) if isinstance(a, dict)}
    if not installer or not portable or "installer" not in asset_by_form or "portable" not in asset_by_form:
        _fail("both installer and portable final files are required to renew", "missing_asset")
    issued = _parse_time(issued_at, "issued_at") if issued_at else _utc_now()
    try:
        days = int(expires_days)
    except Exception:
        days = 0
    if days < 1 or days > 3650:
        _fail("expires_days must be 1..3650", "bad_time")
    expires = issued + timedelta(days=days)
    if expires <= issued:
        _fail("expires_at must be after issued_at", "bad_time")
    new_assets = []
    for form, path in (("installer", installer), ("portable", portable)):
        prev_asset = asset_by_form[form]
        spec = _asset_spec(path, root, prev_asset.get("url"), item.get("version"), form,
                           fmt=prev_asset.get("format"), os_name=prev_asset.get("os", "Windows"), arch=prev_asset.get("arch", "x64"),
                           min_os=prev_asset.get("min_os", "10.0"), protocol_range=prev_asset.get("protocol_range", "1.0-1.0"))
        if (spec["filename"] != prev_asset.get("filename") or spec["bytes"] != prev_asset.get("bytes")
                or spec["sha256"] != str(prev_asset.get("sha256", "")).lower()):
            _fail("final %s file differs from the signed catalog; a renewal must keep the same bytes" % form, "asset_changed")
        new_assets.append(spec)
    draft = {"schema": DRAFT_SCHEMA, "kind": DRAFT_KIND, "environment": "production", "purpose": KEY_PURPOSE,
             "created_utc": _iso(_utc_now()), "item_id": item.get("id"), "version": item.get("version"), "channel": old.get("channel") or item.get("channel"),
             "sequence": int(old["sequence"]) + 1, "issued_at": _iso(issued), "expires_at": _iso(expires),
             "notes": dict(item.get("notes") or {}), "assets": new_assets,
             "previous": {"sequence": old.get("sequence"), "sha256": hashlib.sha256(Path(previous).read_bytes()).hexdigest(), "filename": Path(previous).name}}
    _draft_payload(draft)
    try:
        S.validate_software_catalog(_draft_payload(draft), expected_channel=draft["channel"])
    except Exception as exc:
        _fail("renewal draft violates client catalog validation: %s" % exc, getattr(exc, "code", "") or "bad_draft")
    _write_new_text(out_path, _json_dump_text(draft))
    return {"draft": str(out_path), "preview": _preview_text(draft, validate_draft(out_path)[2])}


def preview_draft(draft_path):
    "ZH: 只读预览待签清单并在签名前重新核对最终文件。\n\nEN: Read-only pending-draft preview that rechecks final files before signing."
    draft, payload, rehashed = validate_draft(draft_path)
    return {"draft": str(draft_path), "payload": payload, "preview": _preview_text(draft, rehashed), "rehashed": rehashed}


def _verify_catalog_file(catalog_path, trust, environment=None):
    "ZH: 仅用公开信任文件验证签名、载荷与结构；不接触私钥。\n\nEN: Verify signature, payload and structure using only public trust; never touches a private key."
    try:
        env = json.loads(Path(catalog_path).read_text(encoding="utf-8-sig"))
        _pb, payload = S.verify_software_envelope(env, trust)
        S.validate_software_catalog(payload)
    except Exception as exc:
        _fail("signed catalog invalid: %s: %s" % (getattr(exc, "code", "") or type(exc).__name__, exc), "bad_catalog")
    if environment and env.get("environment") != environment:
        _fail("catalog environment mismatch", "environment_mismatch")
    return env, payload


def verify_signed(catalog_path, trust_file, *, warn_days=30, now=None):
    "ZH: 独立验签并提示到期；校验签名、结构、通道、到期预警。\n\nEN: Independent signature verification with expiry reminder; checks signature, structure, channel and expiry warning."
    trust_doc = json.loads(Path(trust_file).read_text(encoding="utf-8-sig"))
    if not (isinstance(trust_doc, dict) and trust_doc.get("schema") == 1 and trust_doc.get("purpose") == KEY_PURPOSE and trust_doc.get("environment") in ALLOWED_ENVIRONMENTS):
        _fail("trust file must be schema=1 purpose=software", "bad_trust")
    trust = S.load_software_trust(trust_file, environment=trust_doc["environment"])
    env, payload = _verify_catalog_file(catalog_path, trust, environment=trust_doc["environment"])
    days = _days_left(payload.get("expires_at"), now=now)
    expired = days < 0
    warning = (not expired) and days <= int(warn_days)
    fp = {kid: fingerprint(pub) for kid, pub in trust.get("keys", {}).items()}
    return {"ok": not expired, "cryptographically_valid": True, "expired": expired, "days_left": days,
            "expiry_warning": warning, "warn_days": int(warn_days), "environment": env.get("environment"),
            "key_id": env.get("key_id"), "fingerprints_sha256": fp,
            "version": (payload.get("items") or [{}])[0].get("version"), "channel": payload.get("channel"),
            "sequence": payload.get("sequence"), "issued_at": payload.get("issued_at"), "expires_at": payload.get("expires_at")}


def sign_draft(draft_path, key_file, trust_file, out_path, *, passphrase_provider=None, confirm_provider=None):
    "ZH: 重读最终文件、预览确认、用加密私钥签名；写盘后仅用公开文件复验并核对摘要。拒绝覆盖。\n\nEN: Re-read final files, preview/confirm, sign with encrypted private key; after writing verify using public files only and check digests. Existing outputs are never overwritten."
    draft, payload, rehashed = validate_draft(draft_path)
    preview = _preview_text(draft, rehashed)
    confirm = confirm_provider or _confirm_sign
    if not confirm(preview):
        _fail("signing not confirmed", "not_confirmed")
    key_doc = _load_key_doc(key_file)
    if key_doc["environment"] != draft.get("environment"):
        _fail("key-file environment does not match draft environment", "environment_mismatch")
    passphrase = (passphrase_provider or _prompt_passphrase)()
    key, pub = _load_private_key(key_doc, passphrase)
    trust = S.load_software_trust(trust_file, environment=key_doc["environment"])
    if trust.get("keys", {}).get(key_doc["key_id"]) != pub:
        _fail("key is not trusted by the supplied trust file", "untrusted_key")
    if Path(out_path).exists():
        _fail("refusing to overwrite existing signed catalog: %s" % out_path, "exists")
    envelope = F.make_envelope("software", key_doc["environment"], key_doc["key_id"], payload, key)
    _write_new_text(out_path, _json_dump_text(envelope))
    # ZH: 签名后再用公开信任文件独立验证，并再次核对最终文件，防止签名期间被替换。
    # EN: After writing, independently verify using public trust and recheck the final files so they cannot change during signing.
    env, verified = _verify_catalog_file(out_path, trust, environment=key_doc["environment"])
    if verified != payload:
        _fail("signed payload differs from approved draft", "bad_catalog")
    after_draft, after_payload, after_rehashed = validate_draft(draft_path)
    if after_rehashed != rehashed:
        _fail("final files changed during signing", "asset_changed")
    v = verify_signed(out_path, trust_file)
    return {"signed_file": str(out_path), "key_id": key_doc["key_id"], "environment": key_doc["environment"],
            "fingerprint_sha256": fingerprint(pub), "version": payload["items"][0]["version"],
            "channel": payload["channel"], "sequence": payload["sequence"], "expires_at": payload["expires_at"],
            "days_left": v["days_left"], "expiry_warning": v["expiry_warning"], "post_sign_verified": True}


def _confirm_sign(preview):
    "ZH: 打印摘要并要求维护者输入 SIGN 确认；默认不签名。\n\nEN: Print the summary and require the maintainer to type SIGN; no signature by default."
    print(preview)
    try:
        return input("确认签名请输入 SIGN / Type SIGN to sign: ").strip() == "SIGN"
    except (EOFError, KeyboardInterrupt):
        return False


def rotation_plan_text():
    "ZH: 正常换钥/同版本续签/到期提醒/丢钥应急的双语操作计划。\n\nEN: Bilingual plan for normal key rotation, same-version renewal, expiry reminders and lost-key handling."
    return "\n".join([
        "换钥过渡 / Key rotation",
        "1. 旧钥仍可信，生成新钥并导出新公钥库；用 merge-trust 生成旧+新过渡信任库。",
        "2. 把过渡信任库随下一次应用版本内置并手动/正常发布；该版本仍用旧钥签名的目录可被存量版本验证。",
        "3. 确认过渡版本已安装后，用新钥以更高序号重新签目录；只带旧钥的旧版本不能验证新钥目录，所以必须先完成过渡版本。",
        "4. 过渡完成后从下一版信任库移除旧钥；旧私钥归档离线，不删除到错误位置。 / Keep the old key until transition builds are installed, then remove it.",
        "同版本续签 / Same-version renewal",
        "在旧签名目录到期前（建议剩余 <= 30 天）用 renew 生成序号+1 的同版本草稿，重新核对最终文件哈希后预览并签名；不要修改旧附件。",
        "Renew with sequence+1, same final bytes, preview/sign; publish the new signed catalog before the old one expires.",
        "丢钥应急 / Lost key",
        "如果加密私钥和备份都丢失：无法用旧钥签出任何存量版本信任的更新目录。不要再伪造旧钥或上传测试钥；发布手工下载说明，让用户手动升级到内置新公钥的新应用版本。",
        "If both encrypted key and backup are lost, no old client can trust a replacement signed catalog; publish manual upgrade instructions for a new app build embedding a new key. Renewal before expiry is the protection.",
    ])


# ZH: 以下为交互菜单；菜单只调用上面的库函数，不复制签名/校验逻辑。 EN: The interactive menu below only calls the library functions above; it never duplicates signing/validation logic.
def _ask(label, default=""):
    "ZH: 交互输入，带默认值提示。\n\nEN: Interactive input with an optional default."
    try:
        text = input(label + ((" [%s]" % default) if default else "") + ": ").strip()
    except (EOFError, KeyboardInterrupt):
        raise ReleaseError("cancelled", "cancelled")
    return text or default


def _ask_int(label, default=""):
    "ZH: 交互整数输入，非法值转成工具错误。\n\nEN: Interactive integer input that maps invalid values to a tool error."
    text = _ask(label, default)
    try:
        return int(text)
    except Exception:
        _fail("invalid integer: %s" % text, "bad_input")


def _ask_yes_no(label, default=False):
    "ZH: 交互是/否确认：接受 y/yes/是 与 n/no/否，空输入安全取默认，无法识别时重新询问。\n\nEN: Interactive yes/no confirmation: accepts y/yes/是 and n/no/否, an empty answer takes the safe default, and unrecognized input is asked again."
    fallback = "Y" if default else "N"
    while True:
        reply = _ask(label, fallback).strip().lower()
        if reply in ("", "n", "no", "否"):
            return False
        if reply in ("y", "yes", "是"):
            return True
        say("无法识别该回答。请输入 y/yes/是 或 n/no/否；直接回车默认为否。",
            "Unrecognized answer. Enter y/yes/是 or n/no/否; press Enter alone for no.")


def _menu_keygen():
    "ZH: 菜单：首次生成并导出公钥。\n\nEN: Menu: first-time key generation and public export."
    say("请把加密私钥保存在仓库和云同步目录之外（例如离线 U 盘/本地专用文件夹）。", "Store the encrypted private key outside the repository and cloud-sync folders.")
    kf = _ask("加密私钥文件完整路径 / Encrypted key file path")
    tf = _ask("导出公钥文件完整路径 / Public trust output path")
    kid = _ask("密钥 ID（可留空自动生成）/ Key ID (blank = auto)", "")
    res = generate_keypair(kf, tf, key_id=kid or None)
    say("已生成软件更新密钥。把公钥文件和指纹交给开发/发布负责人；不要发送私钥或口令。", "Software key generated. Hand over only the public trust file and fingerprint; never send the private key or passphrase.")
    say("密钥 ID / Key ID: " + res["key_id"])
    say("公钥指纹 / Fingerprint SHA-256: " + res["fingerprint_sha256"])
    say("公钥文件 / Trust file: " + res["trust_file"])
    say("请立即使用菜单 3 做一份离线加密备份，并试一次恢复验签。", "Use menu 3 now to make an offline encrypted backup and test a restore/signature drill.")


def _menu_export():
    "ZH: 菜单：导出公钥与指纹。\n\nEN: Menu: export public trust and fingerprint."
    kf = _ask("加密私钥文件 / Encrypted key file")
    tf = _ask("导出公钥文件（不能已存在）/ New public trust file")
    res = export_public(kf, tf)
    say("公钥文件 / Trust file: " + res["trust_file"])
    say("公钥指纹 / Fingerprint SHA-256: " + res["fingerprint_sha256"])
    say("公钥 Base64 / Public key: " + res["public_b64"])


def _menu_backup():
    "ZH: 菜单：备份加密密钥与公钥。\n\nEN: Menu: backup encrypted key and public trust."
    kf = _ask("加密私钥文件 / Encrypted key file")
    tf = _ask("公钥文件 / Public trust file")
    od = _ask("离线备份文件夹（不能已有同名文件）/ Offline backup folder")
    res = backup_key(kf, tf, od)
    say("备份完成（仍是加密私钥）/ Backup complete (private key remains encrypted): ", "")
    say(res["backup_key"])
    say(res["backup_trust"])


def _menu_prepare():
    "ZH: 菜单：从最终 EXE/ZIP 生成待签清单。\n\nEN: Menu: build a pending manifest from final EXE/ZIP files."
    say("请先把最终安装版 EXE、便携 ZIP 放进同一个发布暂存文件夹；不要把私钥放进去。", "Put final installer EXE and portable ZIP into one release staging folder first; never put the private key there.")
    folder = _ask("发布暂存文件夹 / Release staging folder")
    channel = _ask("通道 stable/beta / Channel", "stable")
    version = _ask("版本（例如 1.2.2）/ Version")
    initial = _ask_yes_no("是否显式首次建源/发版？请输入 y/yes/是（仅首次，序号 1）或 n/no/否（后续必须有上份已签目录）；直接回车为否 / Explicit first source initialization? Enter y/yes/是 (first only, sequence 1) or n/no/否 (later releases need a previous signed catalog); Enter alone means no",
                          default=False)
    sequence = _ask_int("该通道新序号（必须大于旧目录）/ New channel sequence")
    installer = _ask("安装版 EXE 完整路径 / Installer EXE path")
    portable = _ask("便携 ZIP 完整路径 / Portable ZIP path")
    previous = "" if initial else _ask("上一份已签目录（后续发版必填）/ Previous signed catalog (required for subsequent releases)")
    trust = "" if initial else _ask("上一份目录使用的公钥文件（必填）/ Trust file for previous catalog")
    nz = _ask("中文更新说明（一行）/ Chinese notes (one line)")
    ne = _ask("English notes (one line)")
    days = _ask_int("有效期天数 / Validity days", "180")
    out = Path(folder) / ("pending-%s-%s.json" % (channel, version))
    res = prepare_draft(out, channel=channel, version=version, sequence=sequence, installer=installer, portable=portable,
                        notes_zh=nz, notes_en=ne, expires_days=days, previous=previous or None, trust_file=trust or None,
                        initial=initial)
    say("待签清单已生成；下一步用菜单 5 预览并签名。", "Pending manifest created; use menu 5 to preview and sign.")
    say(res["draft"])
    print(res["preview"])


def _menu_sign():
    "ZH: 菜单：预览并确认签名。\n\nEN: Menu: preview and confirm signing."
    draft = _ask("待签清单文件 / Pending draft file")
    kf = _ask("加密私钥文件 / Encrypted key file")
    tf = _ask("公钥信任文件 / Public trust file")
    out = _ask("签名后的清单文件（不能已存在）/ New signed catalog file")
    res = sign_draft(draft, kf, tf, out)
    say("已签名并用公开文件复验；请交给发布负责人，不要发送任何私钥或口令。", "Signed and post-verified with public files; hand the catalog to the release owner, never the private key or passphrase.")
    say("已签目录 / Signed catalog: " + res["signed_file"])
    say("版本/序号/到期 / Version/sequence/expires: %s / %s / %s" % (res["version"], res["sequence"], res["expires_at"]))
    say("到期剩余 / Days left: %s" % res["days_left"])


def _menu_verify():
    "ZH: 菜单：独立验签与到期提醒。\n\nEN: Menu: independent verification and expiry reminder."
    c = _ask("已签目录文件 / Signed catalog file")
    t = _ask("公开信任文件 / Public trust file")
    res = verify_signed(c, t)
    say("验签通过；版本 / Verified; version: " + str(res["version"]))
    say("通道/序号 / Channel/sequence: %s / %s" % (res["channel"], res["sequence"]))
    say("有效期 / Expires: %s" % res["expires_at"])
    say("剩余天数 / Days left: %s" % res["days_left"])
    if res["expiry_warning"]:
        say("到期预警：请在到期前用同版本续签（新序号、重新核对最终文件后签名）。", "Expiry warning: renew the same version before expiry with a higher sequence and rehashed final files.")
    say("指纹 / Fingerprints: " + json.dumps(res["fingerprints_sha256"], ensure_ascii=False))


def _menu_renew():
    "ZH: 菜单：同版本续签草稿。\n\nEN: Menu: same-version renewal draft."
    prev = _ask("上一份已签目录 / Previous signed catalog")
    tf = _ask("公开信任文件 / Public trust file")
    folder = _ask("放有同一批最终文件的暂存文件夹 / Staging folder with unchanged final files")
    installer = _ask("安装版 EXE 完整路径 / Installer EXE path")
    portable = _ask("便携 ZIP 完整路径 / Portable ZIP path")
    days = _ask_int("新有效期天数 / New validity days", "180")
    out = Path(folder) / ("pending-renew-%s.json" % Path(prev).stem)
    res = renew_draft(prev, tf, out, installer=installer, portable=portable, expires_days=days)
    say("续签草稿已生成（序号+1）；请用菜单 5 预览并签名。", "Renewal draft created (sequence+1); use menu 5 to preview and sign.")
    say(res["draft"])
    print(res["preview"])


def _menu_merge():
    "ZH: 菜单：合并旧+新公钥过渡信任库。\n\nEN: Menu: merge old+new public keys into a transition trust store."
    print(rotation_plan_text())
    old = _ask("旧公开信任文件 / Old public trust file")
    newk = _ask("新密钥文件（公开元数据读取，不需要口令）/ New key file (public metadata only)")
    out = _ask("新过渡公开信任文件（不能已存在）/ New transition trust file")
    res = merge_trust(old, [newk], out)
    say("过渡信任库已写入，请先内置到过渡应用版本后再用新钥签目录。", "Transition trust written; embed it in the transition app build before signing catalogs with the new key.")
    say(res["trust_file"])
    print(json.dumps(res["keys"], ensure_ascii=False, indent=1))


def _menu_keycheck():
    "ZH: 菜单：恢复/备份口令验签演练。\n\nEN: Menu: restore/backup key-decryption drill."
    kf = _ask("加密私钥文件（可用备份）/ Encrypted key file (backup allowed)")
    tf = _ask("对应公开信任文件 / Public trust file")
    res = keycheck(kf, tf)
    say("口令正确且公钥匹配 / Passphrase OK and public key matches")
    say("密钥 ID / Key ID: " + res["key_id"])
    say("指纹 / Fingerprint SHA-256: " + res["fingerprint_sha256"])


def interactive():
    "ZH: 数字菜单交互入口；退出返回 0。\n\nEN: Numbered interactive menu; returns 0 on exit."
    actions = [("1", "首次生成软件更新密钥并导出公钥 / Generate software update key and export public trust", _menu_keygen),
               ("2", "导出公钥与指纹 / Export public trust and fingerprint", _menu_export),
               ("3", "备份加密密钥与公钥 / Back up encrypted key and public trust", _menu_backup),
               ("4", "从最终 EXE/ZIP 生成待签清单 / Build pending manifest from final EXE/ZIP", _menu_prepare),
               ("5", "预览并确认签名清单 / Preview and confirm signing", _menu_sign),
               ("6", "独立验签并检查到期 / Independently verify and check expiry", _menu_verify),
               ("7", "同版本续签（新序号）/ Renew same version with higher sequence", _menu_renew),
               ("8", "换钥计划与合并过渡公钥库 / Rotation plan and merge transition public keys", _menu_merge),
               ("9", "恢复演练：口令验证私钥与公钥匹配 / Restore drill: decrypt key and match public trust", _menu_keycheck)]
    while True:
        print()
        say("ArrayReader 软件更新离线工具 / ArrayReader software update offline tool", "")
        for k, label, _fn in actions:
            print("  %s) %s" % (k, label))
        print("  0) 退出 / Exit")
        choice = _ask("请选择 / Choose", "0")
        if choice == "0":
            return 0
        fn = next((f for k, _l, f in actions if k == choice), None)
        if fn is None:
            say("无效选择 / Invalid choice", "")
            continue
        try:
            fn()
        except ReleaseError as exc:
            say("错误 / Error (%s): %s" % (exc.code, exc), "")


def _cli_text(text, label):
    "ZH: 允许 @文件 读取说明，避免在命令行粘贴长文本。\n\nEN: Support @file for notes so long text need not be pasted on the command line."
    if isinstance(text, str) and text.startswith("@") and len(text) > 1:
        try:
            return Path(text[1:]).read_text(encoding="utf-8").strip()
        except Exception as exc:
            _fail("%s file unreadable: %s" % (label, exc), "bad_notes")
    return text


def main(argv=None):
    "ZH: 命令行入口；交互式口令只由终端隐藏输入或菜单提供。\n\nEN: CLI entry; interactive passphrases come only from hidden terminal input or the menu."
    if argv is None:
        argv = sys.argv[1:]
    if not argv:
        return interactive()
    ap = argparse.ArgumentParser(description="ArrayReader software update offline maintainer tool")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("interactive", help="numbered interactive menu")
    kg = sub.add_parser("keygen"); kg.add_argument("--key-file", required=True); kg.add_argument("--trust-out", required=True); kg.add_argument("--key-id"); kg.add_argument("--environment", default="production", choices=ALLOWED_ENVIRONMENTS)
    ep = sub.add_parser("export-public"); ep.add_argument("--key-file", required=True); ep.add_argument("--trust-out", required=True)
    bk = sub.add_parser("backup"); bk.add_argument("--key-file", required=True); bk.add_argument("--trust-file", required=True); bk.add_argument("--out-dir", required=True)
    kc = sub.add_parser("keycheck"); kc.add_argument("--key-file", required=True); kc.add_argument("--trust-file", required=True)
    pr = sub.add_parser("prepare"); pr.add_argument("--out", required=True); pr.add_argument("--channel", choices=S.CHANNELS, required=True); pr.add_argument("--version", required=True); pr.add_argument("--sequence", type=int, required=True); pr.add_argument("--installer", required=True); pr.add_argument("--portable", required=True); pr.add_argument("--installer-url"); pr.add_argument("--portable-url"); pr.add_argument("--notes-zh", required=True); pr.add_argument("--notes-en", required=True); pr.add_argument("--issued-at"); pr.add_argument("--expires-days", type=int, default=180); pr.add_argument("--expires-at"); pr.add_argument("--previous"); pr.add_argument("--trust-file"); pr.add_argument("--initial", action="store_true", help="explicit first source initialization (no previous catalog; sequence 1)"); pr.add_argument("--environment", default="production", choices=ALLOWED_ENVIRONMENTS); pr.add_argument("--item-id", default="arrayreader"); pr.add_argument("--os", dest="os_name", default="Windows"); pr.add_argument("--arch", default="x64"); pr.add_argument("--min-os", default="10.0"); pr.add_argument("--protocol-range", default="1.0-1.0")
    pv = sub.add_parser("preview"); pv.add_argument("--draft", required=True)
    sg = sub.add_parser("sign"); sg.add_argument("--draft", required=True); sg.add_argument("--key-file", required=True); sg.add_argument("--trust-file", required=True); sg.add_argument("--out", required=True)
    vs = sub.add_parser("verify"); vs.add_argument("--catalog", required=True); vs.add_argument("--trust-file", required=True); vs.add_argument("--warn-days", type=int, default=30)
    rn = sub.add_parser("renew"); rn.add_argument("--previous", required=True); rn.add_argument("--trust-file", required=True); rn.add_argument("--out", required=True); rn.add_argument("--installer", required=True); rn.add_argument("--portable", required=True); rn.add_argument("--expires-days", type=int, default=180); rn.add_argument("--issued-at")
    mg = sub.add_parser("merge-trust"); mg.add_argument("--trust", required=True); mg.add_argument("--key-file", action="append", required=True); mg.add_argument("--out", required=True)
    sub.add_parser("rotation-plan")
    a = ap.parse_args(argv)
    if a.cmd in (None, "interactive"):
        return interactive()
    try:
        if a.cmd == "keygen":
            res = generate_keypair(a.key_file, a.trust_out, key_id=a.key_id or None, environment=a.environment)
            print(json.dumps(res, ensure_ascii=False, indent=1))
        elif a.cmd == "export-public":
            print(json.dumps(export_public(a.key_file, a.trust_out), ensure_ascii=False, indent=1))
        elif a.cmd == "backup":
            print(json.dumps(backup_key(a.key_file, a.trust_file, a.out_dir), ensure_ascii=False, indent=1))
        elif a.cmd == "keycheck":
            print(json.dumps(keycheck(a.key_file, a.trust_file), ensure_ascii=False, indent=1))
        elif a.cmd == "prepare":
            print(json.dumps(prepare_draft(a.out, channel=a.channel, version=a.version, sequence=a.sequence, installer=a.installer,
                                           portable=a.portable, notes_zh=_cli_text(a.notes_zh, "zh notes"), notes_en=_cli_text(a.notes_en, "en notes"),
                                           installer_url=a.installer_url, portable_url=a.portable_url, issued_at=a.issued_at,
                                           expires_days=a.expires_days, expires_at=a.expires_at, previous=a.previous or None,
                                           trust_file=a.trust_file or None, environment=a.environment, item_id=a.item_id,
                                           os_name=a.os_name, arch=a.arch, min_os=a.min_os, protocol_range=a.protocol_range,
                                           initial=a.initial), ensure_ascii=False, indent=1))
        elif a.cmd == "preview":
            res = preview_draft(a.draft); print(res["preview"])
        elif a.cmd == "sign":
            print(json.dumps(sign_draft(a.draft, a.key_file, a.trust_file, a.out), ensure_ascii=False, indent=1))
        elif a.cmd == "verify":
            res = verify_signed(a.catalog, a.trust_file, warn_days=a.warn_days)
            print(json.dumps(res, ensure_ascii=False, indent=1))
            return 0 if res["ok"] else 1
        elif a.cmd == "renew":
            print(json.dumps(renew_draft(a.previous, a.trust_file, a.out, installer=a.installer, portable=a.portable,
                                        expires_days=a.expires_days, issued_at=a.issued_at), ensure_ascii=False, indent=1))
        elif a.cmd == "merge-trust":
            print(json.dumps(merge_trust(a.trust, a.key_file, a.out), ensure_ascii=False, indent=1))
        elif a.cmd == "rotation-plan":
            print(rotation_plan_text())
        return 0
    except ReleaseError as exc:
        say("错误 / Error (%s): %s" % (exc.code, exc), "")
        return 1
    except Exception as exc:
        say("错误 / Error (%s): %s" % (type(exc).__name__, exc), "")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
