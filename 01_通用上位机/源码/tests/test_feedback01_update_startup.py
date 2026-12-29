"""ZH: 1.3.0 实测反馈01：正常 GUI 每次冷启动检查一次（隔离子进程）与撤销授权 0 请求；验证启动不弹安装/更新对话框。
EN: 1.3.0 feedback 01: each normal GUI cold start checks once (isolated subprocesses), revoked consent makes 0 requests, and startup never opens update/install dialogs."""
from __future__ import annotations
import base64, hashlib, json, os, subprocess, sys, tempfile, traceback
from pathlib import Path
HERE = Path(__file__).resolve().parent; SRC = HERE.parent; ROOT = SRC.parents[1]
OUT = ROOT / "08_验证" / "待复验" / "1.3.0实测反馈01" / "update" / "evidence"
sys.path.insert(0, str(SRC))
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from PySide6.QtCore import QSettings
from arrayreader import firmware as F
RES = {}
KEY = Ed25519PrivateKey.generate()
KEY_ID = "test-software-key-1"

def note(name, fn):
    try:
        RES[name] = {"passed": True, "detail": fn() or {}}
    except Exception as exc:
        RES[name] = {"passed": False, "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()[-2400:]}
    print(name, RES[name]["passed"], RES[name].get("error", ""), flush=True)

def _catalog(tmp: Path, version="1.5.0"):
    data = b"installer-fixture-for-startup-check"
    sha = hashlib.sha256(data).hexdigest()
    assets = [{"filename": "ArrayReader-%s-win-x64-setup.exe" % version, "url": "assets/setup.exe", "bytes": len(data), "sha256": sha,
               "format": "exe-installer", "os": "Windows", "arch": "x64", "install_form": "installer", "min_os": "10.0", "protocol_range": "1.0-1.0"},
              {"filename": "ArrayReader-%s-win-x64.zip" % version, "url": "assets/portable.zip", "bytes": len(data), "sha256": sha,
               "format": "zip-portable", "os": "Windows", "arch": "x64", "install_form": "portable", "min_os": "10.0", "protocol_range": "1.0-1.0"}]
    doc = {"schema": 1, "kind": "software", "channel": "stable", "sequence": 9, "issued_at": "2026-01-01T00:00:00Z",
           "expires_at": "2027-12-31T23:59:59Z", "items": [{"id": "arrayreader", "version": version, "channel": "stable", "status": "published",
           "notes": {"zh-CN": "启动测试", "en-US": "startup test"}, "assets": assets}], "revoked": []}
    env = F.make_envelope("software", "test", KEY_ID, doc, KEY)
    path = tmp / "catalog.json"; path.write_text(json.dumps(env, ensure_ascii=False), encoding="utf-8")
    pub = base64.b64encode(KEY.public_key().public_bytes_raw()).decode("ascii")
    return path, pub

def _run_child(env_base, settings, catalog, pub, log, fail=False):
    env = dict(env_base)
    if fail:
        env["ARRAYREADER_TEST_FAIL_FETCH"] = "1"
    else:
        env.pop("ARRAYREADER_TEST_FAIL_FETCH", None)
    p = subprocess.run([sys.executable, "-B", str(HERE / "_feedback01_startup_child.py"), str(settings), str(catalog), str(log), pub, "1.5.0"],
                       env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=40)
    lines = [ln for ln in (p.stdout or "").splitlines() if ln.startswith("RESULT_JSON:")]
    if not lines:
        raise AssertionError("child produced no RESULT_JSON rc=%s stderr=%s stdout=%s" % (p.returncode, (p.stderr or "")[-1000:], (p.stdout or "")[-600:]))
    return json.loads(lines[-1].split("RESULT_JSON:", 1)[1]), p

def _set_consent(settings, on: bool):
    qs = QSettings(str(settings), QSettings.IniFormat)
    qs.setValue("software_updates/allow_network", "1" if on else "0")
    qs.setValue("software_updates/channel", "stable")
    qs.sync()

def test_per_launch_gui_check_and_consent():
    "ZH: 两次独立 GUI 进程（授权）各 1 次请求；上次断网不抑制；撤销授权后 0 次；全程不打开更新/安装对话框。 EN: Two independent authorized GUI processes each make 1 request; prior failure does not suppress; revoked consent makes 0; no update/install dialog opens."
    with tempfile.TemporaryDirectory(prefix="fb01_startup_") as td:
        tmp = Path(td); settings = tmp / "settings.ini"; log = tmp / "fetch.log"; catalog, pub = _catalog(tmp)
        for key in ("USERPROFILE", "APPDATA", "LOCALAPPDATA", "HOME", "XDG_CACHE_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME"):
            (tmp / key.lower()).mkdir(exist_ok=True)
        env = dict(os.environ)
        for key in ("USERPROFILE", "APPDATA", "LOCALAPPDATA", "HOME", "XDG_CACHE_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME"):
            env[key] = str(tmp / key.lower())
        env["QT_QPA_PLATFORM"] = "offscreen"; env["PYTHONIOENCODING"] = "utf-8"; env["PYTHONPATH"] = str(SRC)
        _set_consent(settings, True)
        log.write_text("", encoding="utf-8")
        # ZH: 第一次断网（仍记录尝试）；第二次立即冷启动必须再次请求，证明上次失败/冷却不抑制。
        r1, p1 = _run_child(env, settings, catalog, pub, log, fail=True)
        c1 = len([x for x in log.read_text(encoding="utf-8").splitlines() if x.strip()])
        r2, p2 = _run_child(env, settings, catalog, pub, log, fail=False)
        c2 = len([x for x in log.read_text(encoding="utf-8").splitlines() if x.strip()])
        _set_consent(settings, True)
        r3, p3 = _run_child(env, settings, catalog, pub, log, fail=False)
        c3 = len([x for x in log.read_text(encoding="utf-8").splitlines() if x.strip()])
        _set_consent(settings, False)
        r4, p4 = _run_child(env, settings, catalog, pub, log, fail=False)
        c4 = len([x for x in log.read_text(encoding="utf-8").splitlines() if x.strip()])
        assert r1["auto_checked"] and r2["auto_checked"] and r3["auto_checked"] and r4["auto_checked"]
        assert c1 == 1, ("first authorized launch should fetch once", c1, r1, p1.stderr[-500:])
        assert c2 == 2, ("failed then authorized cold launch must fetch again", c2, r2, p2.stderr[-500:])
        assert c3 == 3, ("each authorized cold launch must fetch once despite recent attempt", c3, r3, p3.stderr[-500:])
        assert c4 == 3, ("revoked consent must make zero requests", c4, r4, p4.stderr[-500:])
        assert r1["error"] and r2["state"] == "update_available" and r2["state"] == r3["state"]
        # P0/05 复修：未授权联网仍展示已核验缓存决策（05 既有语义）；硬要求是 0 请求/无弹窗/无自动下载。
        # 05 repair: without network consent a verified cached decision may still be shown (existing 05 semantics); hard requirements are zero requests/no dialog/no auto-download.
        assert r4["allow_network"] is False and r4["error"] in ("no_network", "") and r4["state"] in ("network_disabled", "no_source", "update_available", "up_to_date", "skipped")
        assert all(not r["dialog_open"] for r in (r1, r2, r3, r4)), "startup must not open update/install dialogs"
        # ZH: 不自动下载任何资产。 EN: never auto-download any asset.
        assert not any(p.suffix in (".exe", ".zip") for p in tmp.rglob("*")), "startup must not auto-download assets"
        return {"requests": [c1, c2, c3, c4], "states": [r["state"] for r in (r1, r2, r3, r4)], "errors": [r["error"] for r in (r1, r2, r3, r4)], "dialog_never_open": True}

def main():
    OUT.mkdir(parents=True, exist_ok=True)
    note("per_launch_gui_check_and_consent", test_per_launch_gui_check_and_consent)
    ok = all(v["passed"] for v in RES.values())
    out = {"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES), "results": RES}
    (OUT / "startup_gui_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"], "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False))
    return 0 if ok else 1
if __name__ == "__main__":
    raise SystemExit(main())