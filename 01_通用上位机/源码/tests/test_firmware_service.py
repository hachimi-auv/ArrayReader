"""ZH: 真实的本机 HTTPS 测试源 → FirmwareService → 缓存 → 下载 → 验证。
无互联网、无正式信任根。打印 JSON 报告并断言全部项目。
用法：python -B 01_通用上位机/源码/tests/test_firmware_service.py

EN: Real local HTTPS test source -> FirmwareService -> cache -> download -> verify.
No internet, no production trust.  Prints a JSON report and asserts everything.
"""
from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
sys.path.insert(0, str(SRC)); sys.path.insert(0, str(ROOT / "11_固件分发" / "tools"))
sys.path.insert(0, str(ROOT / "11_固件分发" / "tools"))

import https_test_server as HTS
from arrayreader import firmware as F
from arrayreader.firmware_service import FirmwareService, fetch_url


def main():
    src = ROOT / "08_验证" / "待复验" / "双端01" / "host" / "test_source"
    td = tempfile.TemporaryDirectory()
    cache = Path(td.name)
    srv = HTS.make_server(src, cache / "cert.pem", cache / "key.pem", 0, 0.0)
    th = threading.Thread(target=srv.serve_forever, daemon=True); th.start()
    port = srv.server_address[1]
    url = f"https://127.0.0.1:{port}/catalog-v1.json"
    svc = FirmwareService(cache / "fwcache", test_mode=True,
                          trust_path=str(src / "test_trust.json"))
    svc.cafile = str(cache / "cert.pem")
    svc.configure(source_url=url, online=True)
    assert svc.check_async(manual=True) is True
    assert svc.wait_check(10), "check timeout"
    assert svc.catalog is not None, (svc.error, svc.error_detail)
    assert svc.catalog["source_id"] == "r04-test-source"
    assert svc.catalog["generation"] == 1
    print("catalog loaded over HTTPS", len(svc.catalog["targets"]), "targets")

    dev = json.loads((src / "device_l1_1.2.0.json").read_text(encoding="utf-8"))
    from arrayreader import firmware as FF
    dec = FF.evaluate_version(dev, svc.version_context())
    assert dec.state == "download_only" and "仅下载" in dec.text and dec.target["version"] == "1.3.0", dec
    print("decision", dec.text)

    t = next(x for x in svc.catalog["targets"] if x["version"] == "1.3.0"
             and x["revision"] == "V1-mini")
    res = svc.download_target(dev, t)
    assert res.get("ok"), res
    assert Path(res["path"]).exists() and res["verified"]
    ok, ctx = svc.verify_cached_package(res["path"], t)
    assert ok, ctx
    print("download verified", res["size"], res["sha256"][:16])
    # tamper file -> re-verification must refuse | ZH: 篡改文件->重新验证必须拒绝
    blob = bytearray(Path(res["path"]).read_bytes()); blob[-1] ^= 1
    tam = cache / "tampered.arfw"; tam.write_bytes(blob)
    ok2, why = svc.verify_cached_package(tam, t)
    assert not ok2
    print("tampered rejected:", str(why)[:80])

    # offline cache reuse without network: new service, online=False; no request | ZH: 无网络情况下离线缓存复用：新服务，online=False；没有要求
    svc2 = FirmwareService(cache / "fwcache", test_mode=True,
                           trust_path=str(src / "test_trust.json"))
    svc2.configure(source_url=url, online=False)
    assert svc2.catalog is not None and svc2.cached
    dec2 = FF.evaluate_version(dev, svc2.version_context())
    assert dec2.cached and "（缓存）" in dec2.text, dec2
    print("offline cached decision", dec2.text)

    # production trust must reject the test envelope | ZH: 生产信托必须拒绝测试信封
    prod = FirmwareService(cache / "prod", test_mode=False).trust
    from arrayreader import firmware_pack as FP
    bad = 0
    try:
        F.verify_envelope(json.loads((src / "catalog-v1.json").read_text(encoding="utf-8")), prod)
    except F.TrustError as ex:
        bad = ex.code
    assert bad
    print("production trust rejects test envelope:", bad)

    # async non-blocking check with a delayed server (short delay in this test) | ZH: 使用延迟服务器进行异步非阻塞检查（此测试中延迟较短）
    srv.shutdown(); srv.server_close()
    srv2 = HTS.make_server(src, cache / "cert.pem", cache / "key.pem", 0, 1.2)
    th2 = threading.Thread(target=srv2.serve_forever, daemon=True); th2.start()
    url2 = f"https://127.0.0.1:{srv2.server_address[1]}/catalog-v1.json"
    svc3 = FirmwareService(cache / "fwcache3", test_mode=True,
                           trust_path=str(src / "test_trust.json"))
    svc3.cafile = str(cache / "cert.pem")
    svc3.configure(source_url=url2, online=True)
    t0 = time.monotonic(); assert svc3.check_async(manual=True); dt = time.monotonic() - t0
    assert dt < 0.3 and svc3.checking, dt
    mid = FF.evaluate_version(dev, svc3.version_context())
    assert "检查中" in mid.text
    assert svc3.wait_check(10) and svc3.catalog is not None
    print("delayed check non-blocking: returned in %.3fs; now %s" % (dt, svc3.catalog["generation"]))
    srv2.shutdown(); srv2.server_close()

    rep = {"ok": True, "https_catalog": True, "decision": dec.text,
           "downloaded_sha256": res["sha256"], "offline_cached": dec2.text,
           "production_rejects_test": bad, "nonblocking_return_s": round(dt, 3)}
    (ROOT / "08_验证" / "待复验" / "双端01" / "host" / "logs" / "firmware_service_check.json").write_text(
        json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(rep, ensure_ascii=False))


if __name__ == "__main__":
    main()
