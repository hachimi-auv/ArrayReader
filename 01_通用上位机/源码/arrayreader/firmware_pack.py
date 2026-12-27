"ZH: 维护者助手：测试密钥生成、目录创建、签名包。\n\nEN: Maintainer helpers: test key generation, catalog creation, signed packages."
from __future__ import annotations

import base64
import hashlib
import io
import json
import zipfile
from pathlib import Path

from . import firmware as F


def gen_test_key(key_id="test-2026-01", environment="test"):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives import serialization
    k = Ed25519PrivateKey.generate()
    raw = k.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw,
                          serialization.NoEncryption())
    pub = k.public_key().public_bytes(serialization.Encoding.Raw,
                                      serialization.PublicFormat.Raw)
    return {"key_id": key_id, "environment": environment,
            "private_b64": base64.b64encode(raw).decode(), "public_b64": base64.b64encode(pub).decode()}


def private_key_from_doc(doc):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    return Ed25519PrivateKey.from_private_bytes(base64.b64decode(doc["private_b64"]))


def trust_from_key_doc(doc, path=None):
    trust = {"schema": 1, "environment": doc.get("environment", "test"),
             "keys": [{"key_id": doc["key_id"], "public_b64": doc["public_b64"],
                       "status": "active"}],
             "note": "TEST ONLY - not a production trust anchor"}
    if path:
        Path(path).write_text(json.dumps(trust, ensure_ascii=False, indent=1), encoding="utf-8")
    return trust


def build_target(*, model, board_id, revision, version, channel="stable",
                 recommended=False, installable=False, geometry=None, map_id=1,
                 protocol_major=1, min_host=None, min_boot=None, scheme=None,
                 processor=None, calibration_schema=None, component="mcu_app",
                 asset=None, notes="", release_notes="", channel_interface=None):
    t = {"model": model, "board_id": board_id, "revision": revision, "version": version,
         "channel": channel, "recommended": recommended, "installable": installable,
         "map_id": map_id, "protocol_major": protocol_major, "component": component,
         "notes": notes, "release_notes": release_notes}
    if geometry is not None:
        t["geometry"] = geometry
    if min_host:
        t["min_host"] = min_host
    if min_boot is not None:
        t["min_boot"] = min_boot
    if scheme:
        t["scheme"] = scheme
    if processor:
        t["processor"] = processor
    if calibration_schema is not None:
        t["calibration_schema"] = calibration_schema
    if asset is not None:
        t["asset"] = asset
    if channel_interface:
        t["channel_interface"] = channel_interface
    return t


def sign_catalog(payload: dict, private_key, key_id="test-2026-01", environment="test"):
    F.validate_catalog(payload)
    return F.make_envelope("catalog", environment, key_id, payload, private_key)


def make_package_bytes(files: dict, payload: dict, private_key, key_id="test-2026-01",
                       environment="test") -> bytes:
    "ZH: 文件：名称 -> 字节，清单除外。  有效负载必须有文件列表。\n\nEN: files: name -> bytes, manifest excluded.  payload must have files list."
    env = F.make_envelope("package", environment, key_id, payload, private_key)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(env, ensure_ascii=False))
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


def build_package_payload(*, target: dict, source_id: str, generation: int, files: dict,
                          release_notes="", issued_utc=None):
    import datetime
    now = issued_utc or datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"schema": 1, "package_type": "firmware", "source_id": source_id,
            "generation": generation, "issued_utc": now,
            "target": {k: target.get(k) for k in
                       ("model", "board_id", "revision", "version", "component", "channel",
                        "geometry", "map_id", "protocol_major") if target.get(k) is not None},
            "version": target["version"],
            "release_notes": release_notes,
            "files": [{"name": n, "size": len(d), "sha256": hashlib.sha256(d).hexdigest()}
                      for n, d in files.items()]}
