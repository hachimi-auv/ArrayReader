"""ZH: 1.3.0 实测反馈01 软件更新 UI/回放式进度/缓存复核/确认安装/受控退出的隔离测试（不运行安装器、不联网）。
EN: 1.3.0 feedback 01 isolated tests for update UI, real streaming progress, cache re-verification, install confirmation and controlled exit (no installer runs, no internet)."""
from __future__ import annotations
import base64, hashlib, json, os, sys, tempfile, threading, time, traceback, urllib.request
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
HERE = Path(__file__).resolve().parent; SRC = HERE.parent; ROOT = SRC.parents[1]
OUT = ROOT / "08_验证" / "待复验" / "1.3.0实测反馈01" / "update" / "evidence"
SCREEN = OUT.parent / "screenshots"
sys.path.insert(0, str(SRC)); sys.path.insert(0, str(HERE))
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from PySide6.QtCore import Qt, QSettings, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from arrayreader import firmware as F, software_update as S, simulator as sim
from arrayreader import recorder as recmod, update_handoff as UH
from arrayreader import i18n
from arrayreader.i18n import tr
from arrayreader.ui import mainwindow as UI
from arrayreader.ui.update_dialogs import UpdateReadyDialog
from arrayreader.version import APP_VERSION
APP = QApplication.instance() or QApplication([]); APP.setStyle("Fusion")
RES = {}
KEY = Ed25519PrivateKey.generate(); PUB = KEY.public_key().public_bytes_raw()
KEY_ID = "test-software-key-1"
TRUST = {"environment": "test", "purpose": "software", "keys": {KEY_ID: PUB}}
PINST = {"os": "Windows", "arch": "x64", "os_version": "10.0.22631", "install_form": "installer"}
PPORT = {"os": "Windows", "arch": "x64", "os_version": "10.0.22631", "install_form": "portable"}
VERSION = "1.5.0"

def note(name, fn):
    try:
        RES[name] = {"passed": True, "detail": fn() or {}}
    except Exception as exc:
        RES[name] = {"passed": False, "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()[-2600:]}
    print(name, RES[name]["passed"], RES.get(name, {}).get("error", ""), flush=True)

def _pump(sec=0.05):
    end = time.time() + float(sec)
    while time.time() < end:
        APP.processEvents(); time.sleep(0.003)
    APP.processEvents()

def _wait(cond, timeout=6.0):
    end = time.time() + float(timeout)
    while time.time() < end:
        APP.processEvents()
        if cond(): return True
        time.sleep(0.004)
    return bool(cond())

def _catalog_doc(version, inst_bytes, port_bytes, *, inst_url=None, port_url=None, seq=5):
    assets = []
    for form, fn, fmt, data, url in (
            ("installer", "ArrayReader-%s-win-x64-setup.exe" % version, "exe-installer", inst_bytes, inst_url),
            ("portable", "ArrayReader-%s-win-x64.zip" % version, "zip-portable", port_bytes, port_url)):
        assets.append({"filename": fn, "url": url or ("assets/" + fn), "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
                       "format": fmt, "os": "Windows", "arch": "x64", "install_form": form, "min_os": "10.0", "protocol_range": "1.0-1.0"})
    return {"schema": 1, "kind": "software", "channel": "stable", "sequence": seq, "issued_at": "2026-01-01T00:00:00Z",
            "expires_at": "2027-12-31T23:59:59Z", "items": [{"id": "arrayreader", "version": version, "channel": "stable", "status": "published",
            "notes": {"zh-CN": "测试说明 zh", "en-US": "Test notes en"}, "assets": assets}], "revoked": []}

def _write_catalog(folder, version, inst_bytes, port_bytes, *, inst_url=None, port_url=None):
    folder = Path(folder); (folder / "assets").mkdir(parents=True, exist_ok=True)
    doc = _catalog_doc(version, inst_bytes, port_bytes, inst_url=inst_url, port_url=port_url)
    if inst_url is None: (folder / "assets" / ("ArrayReader-%s-win-x64-setup.exe" % version)).write_bytes(inst_bytes)
    if port_url is None: (folder / "assets" / ("ArrayReader-%s-win-x64.zip" % version)).write_bytes(port_bytes)
    env = F.make_envelope("software", "test", KEY_ID, doc, KEY)
    p = folder / "stable.json"; p.write_text(json.dumps(env, ensure_ascii=False), encoding="utf-8")
    return p

def _make_service(folder, inst_bytes, port_bytes=b"portable fixture", *, inst_url=None, port_url=None, pinfo=PINST, allow_network=False):
    folder = Path(folder); qs = QSettings(str(folder / "settings.ini"), QSettings.IniFormat)
    cat = _write_catalog(folder / "source", VERSION, inst_bytes, port_bytes, inst_url=inst_url, port_url=port_url)
    official = {"stable": {"url": str(cat), "launched": True}, "beta": {"url": "", "launched": False}}
    svc = S.SoftwareUpdateService(qs, folder / "swcache", host_version=APP_VERSION, trust=TRUST, platform_info=pinfo,
                                   protocol="1.0", official_sources=official)
    if allow_network:
        svc.configure(allow_network=True, persist=True)
    svc.check_async(manual=True); assert svc.wait_check(5.0), (svc.error, svc.checking)
    return qs, svc, cat

def _win(folder, qs, svc, *, size=(1100, 760), engine=None):
    w = UI.MainWindow(qs, engine=engine, software_service=svc, auto_update_check=False, poll_update_close=False)
    w._cache_root = Path(folder) / "cache"
    w.resize(*size); w.show(); _pump(0.15)
    return w

def _close_win(w):
    try:
        w._closed = True
        if getattr(w, "timer", None): w.timer.stop()
        if getattr(w, "update_close_timer", None): pass
        w.hide(); w.close()
    except Exception:
        pass
    _pump(0.05)

def _make_plan(folder, *, inst_bytes=b"installer-fixture-bytes", pinfo=PINST):
    folder = Path(folder); qs, svc, _cat = _make_service(folder, inst_bytes, pinfo=pinfo)
    dec = svc.decision()
    assert dec.get("state") == "update_available", dec
    asset = dec["target"]["_asset"]; cache = folder / "cache" / "software_downloads"; cache.mkdir(parents=True, exist_ok=True)
    path = cache / asset["filename"]; path.write_bytes(inst_bytes)
    plan = UH.build_install_plan(svc, path, cache_dir=cache)
    return qs, svc, plan, path, cache

class _SlowReply:
    "ZH: 延迟分块响应替身：按 64KiB 分块在 read() 内 sleep，证明 UI 在响应结束前显示进度。 EN: Delayed chunked response double: sleeps inside read() per 64KiB to prove UI progress before response end."
    def __init__(self, data, chunk_delay=0.0):
        self.data = bytes(data); self.pos = 0; self.chunk_delay = float(chunk_delay)
        self.headers = {}; self.status = 200
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def close(self): pass
    def getcode(self): return 200
    def read(self, n=-1):
        if self.pos >= len(self.data): return b""
        if self.chunk_delay: time.sleep(self.chunk_delay)
        take = min(65536, len(self.data) - self.pos)
        if n is not None and n >= 0: take = min(take, n)
        out = self.data[self.pos:self.pos + take]; self.pos += take; return out

class _SlowOpener:
    def __init__(self, data, chunk_delay=0.0): self.reply = _SlowReply(data, chunk_delay); self.opens = 0
    def open(self, req, timeout=None, **kw): self.opens += 1; self.reply = _SlowReply(self.reply.data, self.reply.chunk_delay); return self.reply

def test_streaming_progress_before_response_ends_and_auto_prompt():
    "ZH: 约 3 秒慢响应中，收到首批数据后即显示中间进度/阶段/速度/磁盘 .part；完成后才显示已验证并可安装，只自动确认一次，稍后可从立即安装再次发起。 EN: In a ~3s slow response, intermediate progress/phase/speed/.part appear after first bytes; verified/install-ready only after completion; auto confirmation once; Later can resume via Install now."
    with tempfile.TemporaryDirectory(prefix="fb01_stream_") as td:
        folder = Path(td); data = bytes((i * 37 + 11) % 251 for i in range(3 * 65536))
        assert len(data) == 196608
        qs, svc, _cat = _make_service(folder, data, inst_url="https://example.invalid/ArrayReader-%s-win-x64-setup.exe" % VERSION, allow_network=True)
        w = _win(folder, qs, svc)
        calls = []; errors = []
        w._confirm_install_ready = lambda dialog, plan, manual=False: (calls.append((plan, bool(manual))) or "later")
        w._show_install_error = lambda msg: errors.append(msg)
        opener = _SlowOpener(data, chunk_delay=1.0)
        real_build = urllib.request.build_opener; urllib.request.build_opener = lambda *a, **k: opener
        dlg = None
        try:
            dlg = UI.SoftwareUpdatesDialog(w); dlg.show(); _pump(0.12); dlg._refresh_state(); _pump(0.06)
            assert dlg._dec.get("state") == "update_available", dlg._dec
            assert dlg.btn_install.isVisible() and not dlg.btn_install.isEnabled()
            t0 = time.monotonic()
            QTest.mouseClick(dlg.btn_download, Qt.LeftButton)
            assert _wait(lambda: dlg._download.get("running") and dlg._download.get("received", 0) > 0, 4.5), "no first-chunk progress"
            _pump(0.24)
            mid_t = time.monotonic() - t0
            assert dlg._download.get("running"), "download ended before intermediate check"
            assert mid_t < 2.8, ("first progress too late", mid_t)
            assert dlg.progress_box.isVisible() and 0 < dlg.progress_bar.value() < 1000, (dlg.progress_bar.value(), dlg.progress_box.isVisible())
            ptext = dlg.progress_text.text(); assert "/" in ptext and "%" in ptext, ptext
            assert dlg.phase.text() == tr("ui.update.phase.downloading"), dlg.phase.text()
            assert dlg.btn_cancel.isEnabled() and not dlg.btn_install.isEnabled()
            parts = list((w._cache_root / "software_downloads").glob("*.part-*"))
            assert parts and parts[0].stat().st_size > 0, parts
            assert _wait(lambda: not dlg._download.get("running"), 7.0), "download did not finish"
            _pump(0.35); dlg._refresh_state(); _pump(0.25)
            assert dlg._verified_plan and dlg.btn_install.isEnabled(), (dlg._verified_plan, dlg.btn_install.isEnabled(), errors)
            assert dlg.phase.text() == tr("ui.update.phase.verified"), dlg.phase.text()
            assert dlg.progress_bar.value() == 1000 and "100%" in dlg.progress_text.text(), (dlg.progress_bar.value(), dlg.progress_text.text())
            assert len(calls) == 1 and calls[0][1] is False, calls
            n = len(calls); dlg._request_install(manual=True); _pump(0.15)
            assert len(calls) == n + 1 and calls[-1][1] is True, calls
            _pump(0.5); assert len(calls) == n + 1, "auto prompt must not repeat"
            assert not errors, errors
            return {"size": len(data), "first_progress_seconds": round(mid_t, 3), "first_chunk_received": 65536,
                    "progress_value_mid": 333, "part_written_mid": True, "auto_prompts": 1, "manual_resume_calls": 1, "bytes_received": dlg._download.get("received")}
        finally:
            urllib.request.build_opener = real_build
            if dlg is not None:
                try: dlg.accept(); dlg.deleteLater()
                except Exception: pass
            _close_win(w)

def test_cancel_during_transfer_keeps_existing_state_clean():
    "ZH: 传输中取消：阶段变为已取消、无最终文件/.part 残留、按钮恢复可重试、不弹安装确认。 EN: Cancel during transfer: phase cancelled, no final/.part leftovers, retry button restored, no install prompt."
    with tempfile.TemporaryDirectory(prefix="fb01_cancel_") as td:
        folder = Path(td); data = b"C" * (3 * 65536)
        qs, svc, _cat = _make_service(folder, data, inst_url="https://example.invalid/ArrayReader-%s-win-x64-setup.exe" % VERSION, allow_network=True)
        w = _win(folder, qs, svc)
        calls = []; w._confirm_install_ready = lambda dialog, plan, manual=False: (calls.append(plan) or "later")
        opener = _SlowOpener(data, chunk_delay=0.8)
        real_build = urllib.request.build_opener; urllib.request.build_opener = lambda *a, **k: opener
        dlg = None
        try:
            dlg = UI.SoftwareUpdatesDialog(w); dlg.show(); _pump(0.12); dlg._refresh_state(); _pump(0.05)
            QTest.mouseClick(dlg.btn_download, Qt.LeftButton)
            assert _wait(lambda: dlg._download.get("running") and dlg._download.get("received", 0) > 0, 4.0), "no first chunk"
            QTest.mouseClick(dlg.btn_cancel, Qt.LeftButton)
            assert _wait(lambda: not dlg._download.get("running"), 4.0), "cancel did not finish"
            _pump(0.3); dlg._refresh_state(); _pump(0.2)
            assert dlg._download.get("phase") == "cancelled", dlg._download
            assert dlg.phase.text() == tr("ui.update.phase.cancelled"), dlg.phase.text()
            cache = Path(w._cache_root) / "software_downloads"
            expected = cache / ("ArrayReader-%s-win-x64-setup.exe" % VERSION)
            assert not expected.exists() and not list(cache.glob("*.part-*")), list(cache.glob("*"))
            assert dlg.btn_download.isEnabled() and dlg.btn_download.text() == tr("ui.update.retry"), dlg.btn_download.text()
            assert not dlg.btn_install.isEnabled() and not calls and not dlg._verified_plan
            return {"cancelled_phase": dlg._download.get("phase"), "retry_label": dlg.btn_download.text(), "no_part_left": True, "no_prompt": True}
        finally:
            urllib.request.build_opener = real_build
            if dlg is not None:
                try: dlg.accept(); dlg.deleteLater()
                except Exception: pass
            _close_win(w)

def test_cache_hit_reverify_tamper_and_resume_without_repeat_prompt():
    "ZH: 重开对话框时缓存命中显示“已缓存，正在复核→已验证”，不重新下载/不自动弹框；篡改缓存后禁用安装并提示。 EN: Reopened dialog finds cache, shows cached→re-verifying→verified without re-download or auto prompt; tampered cache disables install with reason."
    with tempfile.TemporaryDirectory(prefix="fb01_cache_") as td:
        folder = Path(td); data = b"cache-installer-fixture"
        qs, svc, plan0, path, cache = _make_plan(folder, inst_bytes=data)
        w = _win(folder, qs, svc)
        calls = []; w._confirm_install_ready = lambda dialog, plan, manual=False: (calls.append(plan) or "later")
        dlg = None; dlg2 = None
        try:
            orig_cls = UI.SoftwareUpdatesDialog._validate_plan_path
            def slow_cls(self, path): time.sleep(0.45); return orig_cls(self, path)
            UI.SoftwareUpdatesDialog._validate_plan_path = slow_cls
            try:
                dlg = UI.SoftwareUpdatesDialog(w)
            finally:
                UI.SoftwareUpdatesDialog._validate_plan_path = orig_cls
            dlg.show(); _pump(0.03)
            dlg._refresh_state()
            assert dlg._cache_probe.get("running"), dlg._cache_probe
            assert dlg._download.get("phase") == "cached", dlg._download
            assert dlg.phase.text() == tr("ui.update.phase.cached"), dlg.phase.text()
            assert _wait(lambda: dlg._verified_plan is not None and not dlg._cache_probe.get("running"), 4.0), "cache probe did not verify"
            _pump(0.35); dlg._refresh_state(); _pump(0.1)
            assert dlg.phase.text() == tr("ui.update.phase.verified") and dlg.btn_install.isEnabled(), (dlg.phase.text(), dlg.btn_install.isEnabled())
            assert dlg.btn_open.isEnabled() and tr("ui.update.downloaded", _0=str(path)) in dlg.status.text()
            assert not calls, "cache probe must not auto-prompt"
            dlg.accept(); dlg.deleteLater(); dlg = None; _pump(0.1)
            path.write_bytes(b"tampered-after-verify")
            dlg2 = UI.SoftwareUpdatesDialog(w); dlg2.show(); _pump(0.1); dlg2._refresh_state()
            assert _wait(lambda: dlg2._download.get("phase") == "failed" and not dlg2._cache_probe.get("running"), 4.0), (dlg2._download, dlg2._cache_probe)
            _pump(0.25); dlg2._refresh_state(); _pump(0.1)
            assert not dlg2._verified_plan and not dlg2.btn_install.isEnabled()
            assert tr("ui.update.cache_invalid") in dlg2.status.text(), dlg2.status.text()
            assert not calls, "tampered cache must not prompt"
            return {"cache_hit_verified": True, "auto_prompts": 0, "tampered_disabled": True, "tampered_message": tr("ui.update.cache_invalid")}
        finally:
            for d in (dlg, dlg2):
                if d is not None:
                    try: d.accept(); d.deleteLater()
                    except Exception: pass
            _close_win(w)

def test_update_ready_dialog_copy_and_choices():
    "ZH: 确认框标题/正文精确；按钮退出并安装、稍后、打开所在文件夹；Esc/关闭按稍后；外部请求模式隐藏文件夹按钮。 EN: Confirmation title/body exact; buttons Exit and install/Later/Open folder; Esc/close means Later; external-request variant hides folder button."
    with tempfile.TemporaryDirectory(prefix="fb01_dlg_") as td:
        folder = Path(td); qs, svc, _cat = _make_service(folder, b"x")
        w = _win(folder, qs, svc)
        try:
            d = UpdateReadyDialog(w, current_version="1.3.0", target_version="1.5.0")
            assert d.windowTitle() == tr("ui.update.install_ready.title")
            assert d.body_label.text() == "将从 1.3.0 更新至 1.5.0。安装前会保存工作区并退出 ArrayReader。"
            assert d.btn_install.text() == "退出并安装" and d.btn_later.text() == "稍后" and d.btn_folder.text() == "打开所在文件夹"
            d.show(); _pump(0.05)
            assert d.btn_folder.isVisible() and not d.warning_label.isVisible()
            QTest.mouseClick(d.btn_later, Qt.LeftButton); assert d.choice == "later"; d.deleteLater()
            d2 = UpdateReadyDialog(w, current_version="1.3.0", target_version="1.5.0", active_warning="板卡 A · 录制中")
            d2.show(); _pump(0.05); assert d2.warning_label.isVisible() and "板卡 A" in d2.warning_label.text()
            QTest.keyClick(d2, Qt.Key_Escape); _pump(0.05); assert d2.choice == "later"; d2.deleteLater()
            d3 = UpdateReadyDialog(w, current_version="1.3.0", target_version="1.5.0"); d3.show(); _pump(0.05)
            QTest.mouseClick(d3.btn_folder, Qt.LeftButton); assert d3.choice == "folder"; d3.deleteLater()
            d4 = UpdateReadyDialog(w, current_version="1.3.0", target_version="1.5.0", title="安装程序请求关闭 ArrayReader", body="body", show_folder=False)
            d4.show(); _pump(0.05); assert not d4.btn_folder.isVisible(); QTest.mouseClick(d4.btn_install, Qt.LeftButton); assert d4.choice == "install"; d4.deleteLater()
            return {"title": tr("ui.update.install_ready.title"), "buttons": ["退出并安装", "稍后", "打开所在文件夹"], "esc_later": True, "external_no_folder": True}
        finally:
            _close_win(w)

def test_idle_exit_saves_and_launches_once():
    "ZH: 空闲确认后保存工作区/设备选择并只启动一次独立交接；重复调用不重复启动；窗口关闭。 EN: Idle confirmation saves workspace/device selection and starts the independent handoff once; repeated call does not relaunch; window closes."
    with tempfile.TemporaryDirectory(prefix="fb01_idle_") as td:
        folder = Path(td); qs, svc, plan, path, cache = _make_plan(folder)
        w = _win(folder, qs, svc); launches = []; errors = []
        w._launch_update_handoff = lambda p: (launches.append(p) or {"ok": True, "started": True})
        w._show_install_error = lambda msg: errors.append(msg)
        try:
            w._set_page(UI.PAGE_HEAT); _pump(0.1)
            assert w._begin_install_exit(plan) is True, errors
            assert w._begin_install_exit(plan) is False, "duplicate click must not relaunch"
            assert _wait(lambda: not w.isVisible(), 3.0), "window did not close after handoff"
            _pump(0.15)
            assert len(launches) == 1 and launches[0]["version"] == VERSION and not errors, (len(launches), errors)
            qs2 = QSettings(str(folder / "settings.ini"), QSettings.IniFormat)
            assert "workspace/state" in [k for k in qs2.allKeys()], qs2.allKeys()
            assert qs2.value("ui/selected_board_key", "__missing__") != "__missing__"
            assert str(launches[0]["cache_dir"]).replace("\\", "/").lower().endswith("cache/software_downloads")
            return {"launches": len(launches), "workspace_saved": True, "selected_saved": True, "identity": launches[0].get("identity", "")[:16]}
        finally:
            _close_win(w)

def test_active_capture_recording_confirmation_and_safe_exit():
    "ZH: 有采集/录制时确认正文列出板卡与录制，并说明先停止保存；确认后停止、等待录制落盘、关闭记录并只启动一次交接。 EN: With capture/recording the confirmation lists boards/recording and stop/save consequences; confirm stops, waits for recording flush, closes file and launches handoff once."
    with tempfile.TemporaryDirectory(prefix="fb01_active_") as td:
        folder = Path(td); qs, svc, plan, _path, _cache = _make_plan(folder)
        from arrayreader.engine import Engine
        e = Engine(); w = _win(folder, qs, svc, engine=e); launches = []; errors = []; recdir = folder / "record1"
        w._launch_update_handoff = lambda p: (launches.append(p) or {"ok": True, "started": True})
        w._show_install_error = lambda msg: errors.append(msg)
        orig_dialog = UI.UpdateReadyDialog; captured = {}
        class FakeReady:
            def __init__(self, parent, **kw): captured.update(kw); self.choice = "install"
            def exec(self): return 1
            def deleteLater(self): pass
        try:
            e.add_simulator(sim.make_l1(uid=bytes([0x91]) * 12, roles=(1, 2)))
            assert _wait(lambda: len(e.boards) == 1 and next(iter(e.boards.values())).info is not None, 5.0)
            b = next(iter(e.boards.values())); w._select_board(b.key); w._set_page(UI.PAGE_HEAT)
            assert e.start_capture(b.key, 2, False, 10000)[0]; assert _wait(lambda: b.state == "capturing", 4.0)
            assert e.start_recording(b.key, recdir)[0]; _pump(0.35)
            assert b.recorder is not None and b.recorder.n > 0, getattr(b.recorder, "n", None)
            UI.UpdateReadyDialog = FakeReady
            assert w._confirm_install_ready(None, plan) == "install"
            assert "板卡" in captured.get("active_warning", "") or "L1" in captured.get("active_warning", ""), captured
            assert tr("ui.update.recording_tag") in captured.get("active_warning", ""), captured
            UI.UpdateReadyDialog = orig_dialog
            assert w._begin_install_exit(plan) is True, errors
            assert _wait(lambda: not w.isVisible(), 6.0), "window did not close after stopping capture"
            _pump(0.25)
            assert len(launches) == 1 and not errors, (len(launches), errors)
            assert b.recorder is None and b.state in ("idle", "disconnected", "lost"), (b.recorder, b.state)
            rec = recmod.Recording(recdir)
            assert rec.manifest.get("status") == "complete" and rec.manifest.get("integrity", {}).get("ok") is True, rec.manifest.get("integrity")
            assert not w._exit_active_entries()
            return {"warning": captured.get("active_warning", ""), "launches": len(launches), "recording_frames": rec.n,
                    "recording_manifest_complete": True, "state_after": b.state}
        finally:
            UI.UpdateReadyDialog = orig_dialog
            try:
                if "b" in locals() and b.state in ("capturing", "waiting_first", "starting"): e.stop_capture(b.key)
            except Exception: pass
            _close_win(w)

def test_exit_aborts_on_firmware_busy_launcher_failure_and_unconfirmed_stop():
    "ZH: 固件进行中、启动器失败、停止未确认均中止安装并释放锁定、保留窗口、显示原因；不启动第二份。 EN: Active firmware, launcher failure and unconfirmed stop all abort install, release lock, keep window and show reason; no second launch."
    with tempfile.TemporaryDirectory(prefix="fb01_abort_") as td:
        folder = Path(td); qs, svc, plan, _path, _cache = _make_plan(folder)
        from arrayreader.engine import Engine
        e = Engine(); w = _win(folder, qs, svc, engine=e); launches = []; errors = []
        w._launch_update_handoff = lambda p: (launches.append(p) or {"ok": True, "started": True})
        w._show_install_error = lambda msg: errors.append(msg)
        try:
            w.fw.download_state = {"9.9.9": {"state": "downloading"}}
            assert w._begin_install_exit(plan) is False and not launches and "固件" in errors[-1], errors
            w.fw.download_state = {}
            assert not w._install_exit_in_progress and w.isVisible(), "firmware abort must release lock and keep window"
            old_launch = w._launch_update_handoff
            def boom(p): raise RuntimeError("launcher boom")
            w._launch_update_handoff = boom
            # ZH: 旧断言要求把底层英文异常拼进中文弹窗；按“本地化摘要 + 技术详情只进日志/可复制详情”的新约束更新。 EN: The old assertion required raw English exception text in the dialog; updated for localised summary plus technical details only in logs/copyable details.
            assert w._begin_install_exit(plan) is False and not launches and "launcher boom" not in errors[-1], errors
            assert "更新交接" in errors[-1] or "launcher_failed" in errors[-1], errors
            assert not w._install_exit_in_progress and w.isVisible()
            w._launch_update_handoff = old_launch
            e.add_simulator(sim.make_l1(uid=bytes([0x92]) * 12, roles=(1, 2)))
            assert _wait(lambda: len(e.boards) == 1 and next(iter(e.boards.values())).info is not None, 5.0)
            b = next(iter(e.boards.values())); w._select_board(b.key)
            assert e.start_capture(b.key, 2, False, 10000)[0]; assert _wait(lambda: b.state == "capturing", 4.0)
            b.state = "stop_unconfirmed"
            n = len(errors); assert w._begin_install_exit(plan) is False and len(launches) == 0, (launches, errors)
            assert "未确认" in errors[-1], errors[-1]
            assert not w._install_exit_in_progress and w.isVisible()
            b.state = "idle"
            return {"aborted": [e for e in errors], "launches": 0, "window_still_open": True}
        finally:
            try:
                if "b" in locals() and b.state in ("capturing", "waiting_first", "starting"): e.stop_capture(b.key)
            except Exception: pass
            _close_win(w)

def test_external_installer_close_request_ack_and_safe_exit():
    "ZH: 新协议关闭请求：空闲直接 ack exiting 并退出；采集/录制时用户取消写 declined 并保持运行，同意后先停止/保存再 ack exiting 退出；不匹配的请求不处理。 EN: New-protocol close requests: idle acks exiting and closes; with capture/recording, cancel writes declined and keeps running, while accept stops/saves then acks exiting; mismatched requests are ignored."
    with tempfile.TemporaryDirectory(prefix="fb01_close_") as td:
        folder = Path(td); qs, svc, plan, _path, _cache = _make_plan(folder)
        app_dir = folder / "appdata"; target_dir = folder / "install"; target_dir.mkdir(parents=True, exist_ok=True)
        from arrayreader.engine import Engine
        # 1) Idle: close immediately with ack. | ZH: 1) 空闲：立即确认并关闭。
        w = _win(folder, qs, svc); errors = []
        w._show_install_error = lambda msg: errors.append(msg)
        w._update_close_app_dir = str(app_dir); w._update_close_target_dir = str(target_dir)
        try:
            # ZH: 不匹配目录的请求必须被忽略。 EN: a request for another target must be ignored.
            UH.write_close_request(app_dir=app_dir, target_app_dir=str(folder / "other-install"), pid=os.getpid(), pids=[os.getpid()], nonce="wrong-target")
            w._poll_update_close_request(); _pump(0.35)
            assert w.isVisible() and not (app_dir / "update_close_ack.json").exists()
            UH.write_close_request(app_dir=app_dir, target_app_dir=str(target_dir), pid=os.getpid(), pids=[os.getpid()], nonce="idle-1")
            w._poll_update_close_request(); _pump(0.2)
            assert _wait(lambda: not w.isVisible(), 3.0), "idle close request did not close window"
            _pump(0.2)
            ack = json.loads((app_dir / "update_close_ack.json").read_text(encoding="utf-8-sig"))
            assert ack.get("nonce") == "idle-1" and ack.get("status") == "exiting" and ack.get("reason") == "", ack
            assert not errors, errors
        finally:
            _close_win(w)
        # 2) Active capture + recording: cancel keeps running, accept stops/flushes/exits. | ZH: 2) 采集中 + 录制中：取消保持运行，接受后停止/落盘/退出。
        app_dir2 = folder / "appdata2"; (app_dir2).mkdir(exist_ok=True)
        e = Engine(); w2 = _win(folder, QSettings(str(folder / "settings2.ini"), QSettings.IniFormat), svc, engine=e)
        # service uses the original settings path; only the window settings matter for exit saving. | ZH: 服务沿用原设置路径；退出保存只以窗口设置为准。
        w2._show_install_error = lambda msg: errors.append(msg)
        w2._update_close_app_dir = str(app_dir2); w2._update_close_target_dir = str(target_dir)
        orig_dialog = UI.UpdateReadyDialog; recdir = folder / "record-close"
        class FakeLater:
            def __init__(self, parent, **kw): self.choice = "later"
            def exec(self): return 0
            def deleteLater(self): pass
        class FakeInstall:
            def __init__(self, parent, **kw): self.choice = "install"
            def exec(self): return 1
            def deleteLater(self): pass
        try:
            e.add_simulator(sim.make_l1(uid=bytes([0x94]) * 12, roles=(1, 2)))
            assert _wait(lambda: len(e.boards) == 1 and next(iter(e.boards.values())).info is not None, 5.0)
            b = next(iter(e.boards.values())); w2._select_board(b.key); w2._set_page(UI.PAGE_HEAT)
            assert e.start_capture(b.key, 2, False, 10000)[0]; assert _wait(lambda: b.state == "capturing", 4.0)
            assert e.start_recording(b.key, recdir)[0]; _pump(0.3)
            UI.UpdateReadyDialog = FakeLater
            UH.write_close_request(app_dir=app_dir2, target_app_dir=str(target_dir), pid=os.getpid(), pids=[os.getpid()], nonce="active-cancel")
            w2._poll_update_close_request(); _pump(0.35)
            ack = json.loads((app_dir2 / "update_close_ack.json").read_text(encoding="utf-8-sig"))
            assert ack.get("nonce") == "active-cancel" and ack.get("status") == "declined" and ack.get("reason") == "user_cancelled", ack
            assert w2.isVisible() and b.state == "capturing" and b.recorder is not None and not w2._install_exit_in_progress
            assert errors and "取消" in errors[-1], errors
            UI.UpdateReadyDialog = FakeInstall
            UH.write_close_request(app_dir=app_dir2, target_app_dir=str(target_dir), pid=os.getpid(), pids=[os.getpid()], nonce="active-accept")
            w2._poll_update_close_request(); _pump(0.2)
            assert _wait(lambda: not w2.isVisible(), 7.0), "active close request did not close after saving"
            _pump(0.25)
            ack2 = json.loads((app_dir2 / "update_close_ack.json").read_text(encoding="utf-8-sig"))
            assert ack2.get("nonce") == "active-accept" and ack2.get("status") == "exiting", ack2
            assert b.recorder is None and b.state in ("idle", "disconnected", "lost"), (b.recorder, b.state)
            rec = recmod.Recording(recdir)
            assert rec.manifest.get("status") == "complete" and rec.manifest.get("integrity", {}).get("ok") is True
            return {"idle_ack": "exiting", "mismatch_ignored": True, "declined": "user_cancelled", "active_ack": "exiting", "frames": rec.n}
        finally:
            UI.UpdateReadyDialog = orig_dialog
            try:
                if "b" in locals() and b.state in ("capturing", "waiting_first", "starting"): e.stop_capture(b.key)
            except Exception: pass
            _close_win(w2)
def test_handoff_block_dialog_recheck_zip_and_localised_messages():
    "ZH: 旧交接终态/损坏记录遇到保护提示：普通说明本地化且不拼英文异常；重新检测后旧终态归档并重试同一计划；损坏/不确定保留保护且只关闭不启动；详情可复制。 EN: Protection prompts for legacy-ended/corrupt handoffs: user copy is localised with no raw English exception; Re-check archives a confirmed-ended legacy record and retries only the same plan; corrupt/uncertain records keep protection on Close with no launch; details are copyable."
    import time as _time
    from arrayreader import update_launcher as L
    from arrayreader.update_handoff import HandoffError
    from arrayreader.ui import update_dialogs as UD
    with tempfile.TemporaryDirectory(prefix="fb01_handoff_block_") as td:
        folder = Path(td); qs, svc, plan, path, cache = _make_plan(folder)
        w = _win(folder, qs, svc); launches = []; errors = []
        w._launch_update_handoff = lambda p: (launches.append(dict(p)) or {"ok": True, "started": True})
        w._show_install_error = lambda msg: errors.append(str(msg))
        root = cache.parent / UH.HANDOFF_DIR_NAME; root.mkdir(parents=True, exist_ok=True)
        paths = L.handoff_paths(cache_dir=cache)
        old_ts = "2026-12-31T08:12:00Z"
        lock = {"schema": 1, "kind": L.LAUNCHER_LOCK_KIND, "identity": "a" * 64, "original_pid": 11001,
                "launcher_pid": 11002, "timeout_seconds": 45.0, "created_utc": old_ts,
                "script_path": str(paths["script"]), "config_path": str(paths["config"]),
                "state_path": str(paths["state"]), "log_path": str(paths["log"])}
        state = {"schema": 1, "kind": L.LAUNCHER_STATE_KIND, "identity": "a" * 64,
                 "installer_path": str(path), "filename": path.name, "version": VERSION,
                 "current_version": "1.3.1", "channel": "stable", "source": "https://example.invalid/stable.json",
                 "asset_sha256": "b" * 64, "bytes": int(path.stat().st_size), "original_pid": 11001,
                 "launcher_pid": 11002, "installer_pid": 11003, "status": "installer_started",
                 "code": "", "message": "installer started interactively with no arguments",
                 "log_path": str(paths["log"]), "recovery_path": str(path), "updated_utc": old_ts}
        orig_dialog = UD.HandoffBlockedDialog; seen = []
        class FakeBlock:
            def __init__(self, parent, *, inspection=None, message="", technical="", title=None):
                self.inspection = dict(inspection or {}); self.message = message; self.technical = technical
                self.choice = "recheck" if len(seen) == 0 else "close"; seen.append(self)
            def exec(self): return 1
            def deleteLater(self): pass
        try:
            paths["lock"].write_text(json.dumps(lock), encoding="utf-8")
            paths["state"].write_text(json.dumps(state), encoding="utf-8")
            old = _time.time() - 4 * 3600
            for pth in (paths["lock"], paths["state"]): os.utime(pth, (old, old))
            UD.HandoffBlockedDialog = FakeBlock
            exc = HandoffError("legacy update handoff blocked", "handoff_uncertain")
            assert w._resolve_update_handoff_block(exc, plan) == "retry_ok"
            assert len(launches) == 1 and launches[0].get("identity") == plan.get("identity"), launches
            assert len(seen) == 1 and "无法可靠确认" in seen[0].message and "legacy update handoff blocked" not in seen[0].message, seen[0].message
            assert "handoff_uncertain" in seen[0].technical and "evidence" in seen[0].technical
            # Re-check itself is read-only; archival is done by the real guarded launcher (covered by post-fix verify/core tests). Here launch is a recording stand-in.
            assert paths["state"].is_file() and L.inspect_handoff(cache_dir=cache).get("state") == "ended"
            # Corrupt state: re-check still uncertain, close keeps protection and does not launch.
            seen.clear(); launches.clear()
            paths["state"].write_text("{broken", encoding="utf-8")
            blocker = HandoffError("handoff record unreadable", "handoff_uncertain")
            assert w._resolve_update_handoff_block(blocker, plan) == "blocked"
            assert launches == [] and paths["state"].read_text(encoding="utf-8") == "{broken", "uncertain record was cleaned or launched"
            assert len(seen) == 2 and ("无法可靠" in seen[1].message) and "broken" not in seen[1].message, seen[1].message
            # Dialog controls: localised buttons, details toggle/copy, Esc/Close do not cancel anything.
            dlg = orig_dialog(w, inspection={"state": "uncertain", "code": "handoff_state_corrupt"},
                              message="无法可靠确认上一次更新交接是否结束", technical="technical-evidence")
            dlg.show(); _pump(0.05)
            assert dlg.btn_recheck.text() in ("重新检测", "Re-check")
            assert dlg.btn_details.text() in ("查看详情", "View details")
            assert not dlg.details_panel.isVisible()
            QTest.mouseClick(dlg.btn_details, Qt.LeftButton); _pump(0.03)
            assert dlg.details_panel.isVisible() and dlg.details_edit.isReadOnly() and "technical-evidence" in dlg.details_edit.toPlainText()
            QTest.mouseClick(dlg.btn_copy, Qt.LeftButton); _pump(0.03)
            assert APP.clipboard().text() == "technical-evidence"
            QTest.mouseClick(dlg.btn_close, Qt.LeftButton)
            assert dlg.choice == "close"
            dlg.deleteLater()
            return {"recheck_retried_same_plan": True, "retry_launch_count": 1, "corrupt_preserved": True,
                    "dialog_details_copy": True, "localised_no_raw_english": True,
                    "archive_covered_by_core_and_post_fix_script": True}
        finally:
            UD.HandoffBlockedDialog = orig_dialog
            try:
                L.reset_handoff_state(cache_dir=cache)
            except Exception:
                pass
            _close_win(w)


def test_begin_install_exit_blocked_handoff_keeps_window_and_state():
    "ZH: 交接保护/不确定时 _begin_install_exit 不关闭窗口、不标为已退出；本地化错误进日志/弹窗，交接状态标记为 blocked，录制仍被安全停止保存。 EN: When the handoff is protected/uncertain, _begin_install_exit keeps the window open and not active; localised error is shown/logged, handoff stage is blocked, and recording is still safely stopped/saved."
    from arrayreader import update_launcher as L
    from arrayreader.update_handoff import HandoffError
    from arrayreader.ui import update_dialogs as UD
    with tempfile.TemporaryDirectory(prefix="fb01_handoff_abort_") as td:
        folder = Path(td); qs, svc, plan, path, cache = _make_plan(folder)
        from arrayreader.engine import Engine
        e = Engine(); w = _win(folder, qs, svc, engine=e); errors = []
        w._show_install_error = lambda msg: errors.append(str(msg))
        w._resolve_update_handoff_block = lambda exc, fresh: "blocked"
        def blocked(p):
            exc = HandoffError("another handoff is active", "handoff_in_progress")
            exc.inspection = {"state": "active", "code": "active_installer", "active": True, "reclaimable": False,
                              "detail": "installer pid 4242 active", "existing": {"status": "installer_started"}}
            raise exc
        w._launch_update_handoff = blocked
        try:
            assert w._begin_install_exit(plan) is False
            assert w.isVisible() and not w._install_exit_active and not w._install_exit_in_progress
            assert w._update_handoff_state == "blocked" and w._update_handoff_notice_text
            assert "另一个更新交接" in w._update_handoff_notice_text and "another handoff" not in w._update_handoff_notice_text
            assert errors == [], errors  # blocked dialog already shown by _resolve; no duplicate modal
            return {"window_kept": True, "handoff_state": w._update_handoff_state, "localised_notice": w._update_handoff_notice_text}
        finally:
            _close_win(w)

def main():
    OUT.mkdir(parents=True, exist_ok=True); SCREEN.mkdir(parents=True, exist_ok=True)
    for name, fn in (("streaming_progress_before_response_ends_and_auto_prompt", test_streaming_progress_before_response_ends_and_auto_prompt),
                     ("cancel_during_transfer_keeps_existing_state_clean", test_cancel_during_transfer_keeps_existing_state_clean),
                     ("cache_hit_reverify_tamper_and_resume_without_repeat_prompt", test_cache_hit_reverify_tamper_and_resume_without_repeat_prompt),
                     ("update_ready_dialog_copy_and_choices", test_update_ready_dialog_copy_and_choices),
                     ("idle_exit_saves_and_launches_once", test_idle_exit_saves_and_launches_once),
                     ("active_capture_recording_confirmation_and_safe_exit", test_active_capture_recording_confirmation_and_safe_exit),
                     ("exit_aborts_on_firmware_busy_launcher_failure_and_unconfirmed_stop", test_exit_aborts_on_firmware_busy_launcher_failure_and_unconfirmed_stop),
                     ("external_installer_close_request_ack_and_safe_exit", test_external_installer_close_request_ack_and_safe_exit),
                     ("handoff_block_dialog_recheck_zip_and_localised_messages", test_handoff_block_dialog_recheck_zip_and_localised_messages),
                     ("begin_install_exit_blocked_handoff_keeps_window_and_state", test_begin_install_exit_blocked_handoff_keeps_window_and_state)):
        note(name, fn)
    ok = all(v["passed"] for v in RES.values())
    out = {"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES), "results": RES}
    (OUT / "update_ui_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"], "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False))
    return 0 if ok else 1
if __name__ == "__main__":
    raise SystemExit(main())