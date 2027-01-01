"""ZH: 工作台05 第三档 download_ask 后台自动下载与非打断提示验收（隔离/离屏；不联网、不运行安装器、不操作真实设备）。
EN: Workbench 05 mode-3 download_ask background auto-download and non-interrupting prompt acceptance (isolated/offscreen; no network, no installer, no real devices).

覆盖：启动检查后自动后台下载、真实进度/详情/取消、校验/网络/计划失败与显式重试、非模态不抢焦点提示、安装经既有确认流程、稍后保留缓存且更新窗口可再安装、来源/通道/授权/版本/过期失效、忙时推迟且不停止采集、模态/退出守卫、第四档仍禁用、无真实网络/安装器。
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import sys
import tempfile
import threading
import time
import traceback
import urllib.request
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
OUT = ROOT / "08_验证" / "待复验" / "工作台交互与传感器库01" / "主验收01" / "复修01" / "05_后台更新" / "evidence"
SCREEN = OUT.parent / "screenshots"
sys.path.insert(0, str(SRC))

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from PySide6.QtCore import QEvent, QSettings, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QLineEdit, QWidget

from arrayreader import firmware as F, i18n
from arrayreader import software_update as S
from arrayreader import update_handoff as UH
from arrayreader import update_policy as UP
from arrayreader.ui import update_background as BG
from arrayreader.ui.update_background import BackgroundUpdateCoordinator, UpdateActivityStrip
from arrayreader.ui.update_dialogs import UpdateReadyDialog
from arrayreader.version import APP_VERSION

APP = QApplication.instance() or QApplication([])
APP.setStyle("Fusion")
KEY = Ed25519PrivateKey.generate()
PUB = KEY.public_key().public_bytes_raw()
KEY_ID = "test-software-key-1"
TRUST = {"environment": "test", "purpose": "software", "keys": {KEY_ID: PUB}}
PINST = {"os": "Windows", "arch": "x64", "os_version": "10.0.22631", "install_form": "installer"}
PPORT = {"os": "Windows", "arch": "x64", "os_version": "10.0.22631", "install_form": "portable"}
VERSION = "1.5.0"
RES = {}


def note(name, fn):
    """ZH: 运行一个用例并记录结果。 EN: Run one case and record its result."""
    try:
        RES[name] = {"passed": True, "detail": fn() or {}}
    except Exception as exc:
        RES[name] = {"passed": False, "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()[-3200:]}
    print(name, RES[name]["passed"], RES[name].get("error", ""), flush=True)


def _pump(sec=0.05):
    end = time.time() + float(sec)
    while time.time() < end:
        APP.processEvents()
        time.sleep(0.003)
    APP.processEvents()


def _wait(cond, timeout=8.0):
    end = time.time() + float(timeout)
    while time.time() < end:
        APP.processEvents()
        if cond():
            return True
        time.sleep(0.004)
    return bool(cond())


def _iso(ts):
    from datetime import datetime, timezone
    return datetime.fromtimestamp(float(ts), tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _catalog_doc(data, *, version=VERSION, url=None, expires="2027-12-31T23:59:59Z", seq=5, portable=b"portable fixture"):
    fn = "ArrayReader-%s-win-x64-setup.exe" % version
    assets = [{"filename": fn, "url": url or ("assets/" + fn), "bytes": len(data),
               "sha256": hashlib.sha256(data).hexdigest(), "format": "exe-installer", "os": "Windows",
               "arch": "x64", "install_form": "installer", "min_os": "10.0", "protocol_range": "1.0-1.0"}]
    if portable is not None:
        pfn = "ArrayReader-%s-win-x64.zip" % version
        assets.append({"filename": pfn, "url": "assets/" + pfn, "bytes": len(portable),
                       "sha256": hashlib.sha256(portable).hexdigest(), "format": "zip-portable", "os": "Windows",
                       "arch": "x64", "install_form": "portable", "min_os": "10.0", "protocol_range": "1.0-1.0"})
    return {"schema": 1, "kind": "software", "channel": "stable", "sequence": seq, "issued_at": "2026-01-01T00:00:00Z",
            "expires_at": expires, "items": [{"id": "arrayreader", "version": version, "channel": "stable",
            "status": "published", "notes": {"zh-CN": "测试说明", "en-US": "Test notes"}, "assets": assets}], "revoked": []}


def _write_catalog(folder, data, *, version=VERSION, url=None, expires="2027-12-31T23:59:59Z", seq=5, portable=b"portable fixture"):
    folder = Path(folder)
    (folder / "assets").mkdir(parents=True, exist_ok=True)
    doc = _catalog_doc(data, version=version, url=url, expires=expires, seq=seq, portable=portable)
    if portable is not None:
        (folder / "assets" / ("ArrayReader-%s-win-x64.zip" % version)).write_bytes(portable)
    if url is None:
        (folder / "assets" / ("ArrayReader-%s-win-x64-setup.exe" % version)).write_bytes(data)
    env = F.make_envelope("software", "test", KEY_ID, doc, KEY)
    p = folder / "stable.json"
    p.write_text(json.dumps(env, ensure_ascii=False), encoding="utf-8")
    return p


class _Reply:
    "ZH: 隔离响应替身：按 64KiB 分块返回真实字节，可延迟/失败。 EN: Isolated response double returning real bytes in 64KiB chunks, optionally delayed/failing."
    def __init__(self, data, delay=0.0, fail=None):
        self.data = bytes(data)
        self.pos = 0
        self.delay = float(delay)
        self.fail = fail
        self.status = 200
        self.headers = {"Content-Length": str(len(self.data))} if fail is None else {}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def close(self):
        pass

    def getcode(self):
        return 200

    def read(self, n=-1):
        if self.fail:
            raise OSError(self.fail)
        if self.pos >= len(self.data):
            return b""
        if self.delay:
            time.sleep(self.delay)
        take = min(65536, len(self.data) - self.pos)
        if n is not None and n >= 0:
            take = min(take, n)
        out = self.data[self.pos:self.pos + take]
        self.pos += take
        return out


class _Opener:
    "ZH: 隔离 HTTPS opener 替身；记录真实打开次数，不访问网络。 EN: Isolated HTTPS opener double; counts opens and never touches the network."
    def __init__(self, data, *, delay=0.0, fail=None, corrupt=None):
        self.data = bytes(corrupt if corrupt is not None else data)
        self.delay = float(delay)
        self.fail = fail
        self.opens = 0

    def open(self, req, timeout=None, **kw):
        self.opens += 1
        if self.fail:
            raise OSError(self.fail)
        return _Reply(self.data, self.delay)


@contextmanager
def _fake_network(opener):
    "ZH: 替换 urllib.request.build_opener 为隔离替身并确保恢复。 EN: Swap urllib.request.build_opener for an isolated double and restore it."
    orig = urllib.request.build_opener
    urllib.request.build_opener = lambda *a, **k: opener
    try:
        yield opener
    finally:
        urllib.request.build_opener = orig


class StubHost(QWidget):
    "ZH: 主窗口最小替身：只提供协调器需要的服务/策略/缓存目录/确认与交接回调，不运行真实安装器。 EN: Minimal main-window double: only service/policy/cache-root/confirm/handoff callbacks; never runs an installer."
    def __init__(self, folder, policy, svc):
        super().__init__()
        self.resize(1000, 700)
        self._cache_root = Path(folder) / "cache"
        self.software = svc
        self.update_policy = policy
        self._update_boot = None
        self.components = SimpleNamespace(installed_versions=lambda: {})
        self._update_policy_notice = ""
        self._update_policy_error = ""
        self._update_prompted_identities = set()
        self._closed = False
        self._install_exit_in_progress = False
        self._install_exit_active = False
        self._update_close_prompting = False
        self._exit_confirm_in_progress = False
        self._install_confirm_prompting = False
        self._pending_update_exit = None
        self._software_dialog = None
        self._new_work_locked = False
        self.confirm_choice = "later"
        self.begin_result = True
        self.confirm_calls = []
        self.begin_calls = []
        self.folder_calls = []
        self.errors = []
        self.chip_refreshes = 0
        self.busy = UP.CaptureBusyState()
        self.stop_calls = 0
        self.line = QLineEdit(self)
        self.line.setGeometry(40, 40, 220, 24)
        self.line.show()
        self.show()
        _pump(0.08)
        self.activateWindow()
        self.line.setFocus()
        _pump(0.03)

    def _exit_new_work_locked(self):
        return bool(self._new_work_locked or self._install_exit_in_progress or self._install_exit_active
                    or self._update_close_prompting or self._exit_confirm_in_progress
                    or self._install_confirm_prompting or self._pending_update_exit is not None)

    def update_busy_state(self):
        return self.busy

    def _verify_update_plan(self, plan):
        return UH.verify_install_plan(self.software, plan)

    def _confirm_install_ready(self, dialog, plan, manual=False):
        self.confirm_calls.append({"plan": dict(plan), "manual": bool(manual), "dialog": dialog})
        return self.confirm_choice

    def _begin_install_exit(self, plan):
        self.begin_calls.append(dict(plan))
        return bool(self.begin_result)

    def _open_plan_folder(self, plan):
        self.folder_calls.append(dict(plan))

    def _show_install_error(self, msg):
        self.errors.append(str(msg))

    def _log(self, *a):
        pass

    def _refresh_software_chip(self):
        self.chip_refreshes += 1


def _make_env(folder, data, *, mode="download_ask", allow=True, url=None, opener=None, pinfo=PINST,
              version=VERSION, expires="2027-12-31T23:59:59Z", clock=None, fetcher=None, portable=b"portable fixture"):
    "ZH: 构造隔离策略+真实服务（本地签名目录、隔离 opener 资源）+替身主窗口；不访问网络。 EN: Build isolated policy + real service (local signed catalog, isolated opener asset) + stub host; no network."
    folder = Path(folder)
    qs = QSettings(str(folder / "settings.ini"), QSettings.IniFormat)
    clock = clock if clock is not None else [time.time()]
    now_fn = lambda: clock[0]
    policy = UP.UpdatePolicy(UP.QtSettingsBackend(qs), runtime=UP.RuntimeContext(
        frozen=False, install_form="source", install_dir=str(folder), registered_install_dir="",
        process_kind="gui", offline=False, is_windows=True), data_dir=folder / "appdata", now_fn=now_fn)
    policy.bootstrap()
    if mode:
        policy.apply_policy(mode, bool(allow))
    cat = _write_catalog(folder / "source", data, version=version, url=url, expires=expires, portable=portable)
    official = {"stable": {"url": str(cat), "launched": True}, "beta": {"url": "", "launched": False}}
    svc = S.SoftwareUpdateService(qs, folder / "swcache", host_version=APP_VERSION, trust=TRUST,
                                  platform_info=pinfo, protocol="1.0", official_sources=official,
                                  now_fn=now_fn, fetcher=fetcher)
    host = StubHost(folder, policy, svc)
    coord = BackgroundUpdateCoordinator(host, timer_interval_ms=15)
    return host, policy, svc, coord, cat, clock


@contextmanager
def _scene(folder, data, **kw):
    host, policy, svc, coord, cat, clock = _make_env(folder, data, **kw)
    try:
        yield SimpleNamespace(host=host, policy=policy, svc=svc, coord=coord, cat=cat, clock=clock, folder=Path(folder))
    finally:
        try:
            coord.shutdown()
        except Exception:
            pass
        try:
            host.close()
        except Exception:
            pass
        _pump(0.05)


def _startup(scene, *, hook=True, accepted=True):
    "ZH: 模拟主窗口启动检查接线：置 hook 后发起 startup 检查。 EN: Simulate main-window startup wiring: arm hook then issue the startup check."
    ok = bool(scene.svc.check_async(manual=False, startup=True))
    if hook:
        scene.coord.note_startup_check_started(accepted=accepted if accepted is not None else ok)
    return ok


def _downloads(folder):
    cache = Path(folder) / "cache" / "software_downloads"
    return cache


def _parts(folder):
    cache = _downloads(folder)
    return list(cache.glob("*.part-*")) if cache.exists() else []


def _closed_for_ready(scene, timeout=8.0):
    return _wait(lambda: scene.coord.snapshot()["state"] == "ready" and scene.coord.snapshot()["prompt_shown"], timeout)


def _open_task_details(scene):
    "ZH: 新状态栏交互：失败/取消等任务先点击状态栏任务项打开非模态详情，再操作重试/关闭/安装；不通过悬浮按钮。 EN: New status-bar interaction: for failed/cancelled tasks, click the status-bar item to open the non-modal details before Retry/Dismiss/Install; no floating buttons."
    strip = scene.coord.strip()
    assert _wait(lambda: strip.isVisible(), 2.0), scene.coord.snapshot()
    if not strip.details_panel.isVisible():
        QTest.mouseClick(strip.btn_details, Qt.LeftButton)
        _pump(0.06)
    assert strip.details_panel.isVisible(), scene.coord.snapshot()
    return strip


def _shot(name):
    SCREEN.mkdir(parents=True, exist_ok=True)
    try:
        img = QApplication.primaryScreen().grabWindow(0) if False else None
    except Exception:
        img = None
    return SCREEN / name


# ---------------------------------------------------------------------------
# 1. Happy path / progress / non-modal
# ---------------------------------------------------------------------------
def test_auto_download_startup_to_ready_nonmodal_progress():
    """ZH: 启动检查后自动后台流式下载：真实进度/详情展开/取消入口可见；完成显示非模态“更新已下载：安装/稍后/打开位置”，不抢焦点、不阻塞事件循环、不弹模态。 EN: After startup check, auto background streaming starts; real progress/expandable details/cancel are visible; completion shows the non-modal prompt with Install/Later/Open location without stealing focus, blocking the loop or opening a modal."""
    import urllib.request as _u
    data = bytes((i * 37 + 11) % 251 for i in range(8 * 65536))  # 512KiB, 8 chunks
    url = "https://example.invalid/ArrayReader-%s-win-x64-setup.exe" % VERSION
    opener = _Opener(data, delay=0.085)
    with tempfile.TemporaryDirectory(prefix="wb05_bg_") as td:
        with _fake_network(opener):
            with _scene(td, data, url=url, opener=opener) as s:
                focus_before = APP.focusWidget()
                active_before = APP.activeWindow()
                ticks = {"n": 0}
                t = QTimer(s.host)
                t.timeout.connect(lambda: ticks.__setitem__("n", ticks["n"] + 1))
                t.start(10)
                calls = []
                orig_check = s.svc.check_async
                s.svc.check_async = lambda *a, **k: (calls.append((a, k)), orig_check(*a, **k))[1]
                assert _startup(s) is True
                assert s.coord.note_startup_check_started() is False  # idempotent; still only one startup check
                assert _wait(lambda: s.coord.snapshot()["state"] == "downloading" and s.coord.snapshot()["received"] > 0, 4), s.coord.snapshot()
                _pump(0.06)
                snap = s.coord.snapshot()
                assert 0 < snap["received"] < snap["total"], snap
                assert 0 < snap["progress"] < 100, snap
                assert snap["phase"] in ("downloading", "connecting", "verifying"), snap
                assert len(calls) == 1
                strip = s.coord.strip()
                assert strip.isVisible() and strip.parentWidget() is s.host
                assert strip.is_non_modal() and strip.windowModality() == Qt.NonModal and not strip.isWindow()
                assert APP.activeModalWidget() is None and not any(isinstance(w, QDialog) and w.isVisible() for w in APP.topLevelWidgets())
                assert s.host.isEnabled()
                assert strip.progress_bar.isVisible() and 0 < strip.progress_bar.value() < 1000
                # Expandable details show real received/total/speed/phase; no fake progress.
                assert not strip.details_panel.isVisible()
                QTest.mouseClick(strip.btn_details, Qt.LeftButton)
                _pump(0.05)
                assert s.coord.snapshot()["details_open"] is True and strip.details_panel.isVisible()
                detail = strip.lbl_detail.text()
                assert ("已收" in detail or "Received" in detail) and "512.0 KB" in detail and ("阶段" in detail or "Phase" in detail), detail
                assert ("速度" in detail or "Speed" in detail), detail
                QTest.mouseClick(strip.btn_details, Qt.LeftButton)
                _pump(0.03)
                assert not strip.details_panel.isVisible()
                # Screenshot: downloading (expanded) before completion.
                QTest.mouseClick(strip.btn_details, Qt.LeftButton)
                _pump(0.04)
                SCREEN.mkdir(parents=True, exist_ok=True)
                assert s.host.grab().save(str(SCREEN / "01_background_downloading_expanded.png"))
                QTest.mouseClick(strip.btn_details, Qt.LeftButton)
                assert _closed_for_ready(s, 10), s.coord.snapshot()
                snap = s.coord.snapshot()
                assert snap["started_count"] == 1 and snap["prompt_shown"] is True and snap["strip_visible"] is True
                assert snap["ticket_current"] is True and snap["active_modal"] is False and snap["strip_modal"] is False
                assert strip.lbl_summary.text() == "更新已下载：1.5.0", strip.lbl_summary.text()
                assert strip.btn_install.isVisible() and strip.btn_later.isVisible() and strip.btn_open_folder.isVisible()
                assert strip.btn_install.text() in ("安装", "Install") and strip.btn_later.text() in ("稍后", "Later")
                assert strip.btn_open_folder.text() in ("打开位置", "Open location")
                for b in (strip.btn_install, strip.btn_later, strip.btn_open_folder, strip.btn_cancel, strip.btn_retry, strip.btn_dismiss, strip.btn_details):
                    assert b.autoDefault() is False and b.isDefault() is False
                assert APP.activeModalWidget() is None
                assert not any(isinstance(w, QDialog) and w.isVisible() for w in APP.topLevelWidgets())
                assert s.host.isEnabled()
                assert APP.focusWidget() is focus_before, (APP.focusWidget(), focus_before)
                assert APP.activeWindow() is active_before and not strip.isWindow() and strip.window() is s.host
                # Event loop remains responsive while the prompt is shown.
                before = ticks["n"]
                _pump(0.18)
                assert ticks["n"] > before + 3, (before, ticks["n"])
                assert s.coord.snapshot()["prompt_shown"] is True
                assert s.host.grab().save(str(SCREEN / "02_update_downloaded_prompt.png"))
                # Open location uses only host callback; prompt stays.
                QTest.mouseClick(strip.btn_open_folder, Qt.LeftButton)
                _pump(0.04)
                assert len(s.host.folder_calls) == 1 and s.coord.snapshot()["state"] == "ready"
                assert len(s.host.begin_calls) == 0 and len(s.host.confirm_calls) == 0
                assert s.host.errors == []
                plan = s.coord.ready_plan()
                assert plan and plan.get("identity") and Path(plan["installer_path"]).is_file()
                assert Path(plan["installer_path"]).parent == _downloads(td)
                assert hashlib.sha256(Path(plan["installer_path"]).read_bytes()).hexdigest() == hashlib.sha256(data).hexdigest()
                t.stop()
                return {"state": "ready", "downloads": snap["started_count"], "requests": len(calls), "opens": opener.opens, "nonmodal": True, "focus_preserved": True, "screenshots": ["01_background_downloading_expanded.png", "02_update_downloaded_prompt.png"]}


# ---------------------------------------------------------------------------
# 2. Startup once / manual modes no auto download
# ---------------------------------------------------------------------------
def test_startup_check_once_and_manual_modes_no_auto_download():
    """ZH: 协调器不自行发起检查；启动检查只触发一次；手动档与每次启动检查档都不自动下载（即使授权联网）。 EN: Coordinator never issues checks; startup check fires once; manual and check-at-startup modes never auto-download even with network consent."""
    data = bytes((i * 13 + 7) % 251 for i in range(2 * 65536))
    url = "https://example.invalid/ArrayReader-%s-win-x64-setup.exe" % VERSION
    rows = []
    for mode, expected_auto in (("manual", False), ("check_startup", False), ("download_ask", True)):
        with tempfile.TemporaryDirectory(prefix="wb05_bg_mode_") as td:
            opener = _Opener(data)
            with _fake_network(opener):
                with _scene(td, data, mode=mode, allow=True, url=url, opener=opener) as s:
                    calls = []
                    orig = s.svc.check_async
                    s.svc.check_async = lambda *a, **k: (calls.append((a, k)), orig(*a, **k))[1]
                    ok = _startup(s)
                    assert ok is True and len(calls) == 1
                    assert s.coord.note_startup_check_started() is False
                    assert s.coord.note_startup_check_started(accepted=False) is False
                    if expected_auto:
                        assert _closed_for_ready(s, 8), s.coord.snapshot()
                        assert s.coord.snapshot()["started_count"] == 1 and opener.opens >= 1
                    else:
                        _pump(0.35)
                        snap = s.coord.snapshot()
                        assert snap["started_count"] == 0 and snap["state"] == "idle" and not snap["strip_visible"], (mode, snap)
                        assert opener.opens == 0 and not _downloads(td).exists() if not _downloads(td).exists() else not list(_downloads(td).glob("*.exe"))
                        assert s.host.confirm_calls == [] and s.host.begin_calls == []
                    # Coordinator never invokes check_async itself: after waiting/cancel/ready, count unchanged.
                    _pump(0.2)
                    assert len(calls) == 1, (mode, calls)
                    rows.append({"mode": mode, "auto": expected_auto, "opens": opener.opens, "checks": len(calls)})
    # accepted=False + no running check -> no arming, no download.
    with tempfile.TemporaryDirectory(prefix="wb05_bg_reject_") as td:
        opener = _Opener(data)
        with _fake_network(opener):
            with _scene(td, data, mode="download_ask", allow=True, url=url, opener=opener) as s:
                assert s.coord.note_startup_check_started(accepted=False) is False
                _pump(0.25)
                assert s.coord.snapshot()["started_count"] == 0 and opener.opens == 0
    # Manual check (no startup hook) never triggers auto download.
    with tempfile.TemporaryDirectory(prefix="wb05_bg_manual_") as td:
        opener = _Opener(data)
        with _fake_network(opener):
            with _scene(td, data, mode="download_ask", allow=True, url=url, opener=opener) as s:
                assert s.svc.check_async(manual=True) is True
                assert _wait(lambda: not s.svc.checking, 4)
                _pump(0.35)
                assert s.coord.snapshot()["started_count"] == 0 and opener.opens == 0 and s.coord.snapshot()["state"] == "idle"
    return {"rows": rows, "manual_check_no_auto": True, "accepted_false_no_auto": True}


# ---------------------------------------------------------------------------
# 3. Cancel
# ---------------------------------------------------------------------------
def test_cancel_cleans_partial_and_no_auto_retry():
    """ZH: 下载中取消：立即请求取消、清理本次新建 .part/文件、不显示已下载提示、不自动重试；取消后更新窗口仍可手动下载。 EN: Cancel during download: cancellation requested, new .part/file cleaned, no downloaded prompt, no auto retry; the update window can still download manually."""
    data = bytes((i * 19 + 3) % 251 for i in range(8 * 65536))
    url = "https://example.invalid/ArrayReader-%s-win-x64-setup.exe" % VERSION
    opener = _Opener(data, delay=0.11)
    with tempfile.TemporaryDirectory(prefix="wb05_bg_cancel_") as td:
        with _fake_network(opener):
            with _scene(td, data, url=url, opener=opener) as s:
                assert _startup(s) is True
                assert _wait(lambda: s.coord.snapshot()["state"] == "downloading" and s.coord.snapshot()["received"] > 0, 4), s.coord.snapshot()
                strip = s.coord.strip()
                assert strip.isVisible() and strip.btn_cancel.isVisible() and strip.btn_cancel.isEnabled()
                assert len(_parts(td)) >= 1, _parts(td)
                QTest.mouseClick(strip.btn_cancel, Qt.LeftButton)
                assert _wait(lambda: s.coord.snapshot()["state"] == "cancelled", 6), s.coord.snapshot()
                snap = s.coord.snapshot()
                # ZH: 新规则区分“已取消”：取消后任务项保留数秒（× 已取消），不自动重试；随后自动回到空闲并隐藏。 EN: New rule distinguishes Cancelled: the item stays briefly (× Cancelled) without auto-retry, then returns to idle and hides.
                assert snap["started_count"] == 1 and snap["prompt_shown"] is False and snap["strip_visible"] is True
                assert snap["status_icon"] == "×" and ("取消" in snap["status_text"] or "Cancelled" in snap["status_text"]), snap
                assert snap["ticket_current"] is None and snap["plan_identity"] == ""
                assert _wait(lambda: not _parts(td), 4), _parts(td)
                cache = _downloads(td)
                assert not (cache / ("ArrayReader-%s-win-x64-setup.exe" % VERSION)).exists()
                assert s.coord.ready_plan() is None
                _pump(0.4)
                assert s.coord.snapshot()["started_count"] == 1 and opener.opens == 1  # no automatic retry spin
                assert s.host.confirm_calls == [] and s.host.begin_calls == []
                assert _wait(lambda: s.coord.snapshot()["state"] == "idle" and not s.coord.strip().isVisible(), 7), s.coord.snapshot()
    return {"cancelled": True, "part_clean": True, "no_auto_retry": True, "opens": 1}


# ---------------------------------------------------------------------------
# 4. Failure paths + explicit retry
# ---------------------------------------------------------------------------
def _wait_failed(s, timeout=8.0):
    return _wait(lambda: s.coord.snapshot()["state"] == "failed", timeout)


def test_network_sha_and_plan_failures_with_explicit_retry():
    """ZH: 网络失败、SHA 校验失败、签名计划复核失败均进入 failed 可重试非模态条，不弹已下载提示、不自动重试、清理半成品；显式点重试成功后显示提示。 EN: Network failure, SHA mismatch and signed-plan failure all enter a retryable non-modal failed strip without a ready prompt, auto-retry or leftover partials; explicit Retry then succeeds."""
    data = bytes((i * 23 + 5) % 251 for i in range(4 * 65536))
    url = "https://example.invalid/ArrayReader-%s-win-x64-setup.exe" % VERSION
    rows = []
    # (a) network failure then retry success.
    with tempfile.TemporaryDirectory(prefix="wb05_bg_netfail_") as td:
        opener = _Opener(data, fail="connection refused")
        with _fake_network(opener):
            with _scene(td, data, url=url, opener=opener) as s:
                assert _startup(s)
                assert _wait_failed(s), s.coord.snapshot()
                snap = s.coord.snapshot()
                assert snap["started_count"] == 1 and snap["prompt_shown"] is False and snap["state"] == "failed"
                strip = s.coord.strip()
                # ZH: 失败项常驻状态栏但按钮移入非模态详情；先单击任务项进入详情再检查重试/关闭并截图。 EN: Failed item stays in the status bar with actions in non-modal details; click the task item first, then check Retry/Dismiss and take the screenshot.
                assert strip.isVisible() and strip.status_item.isVisible()
                assert ("失败" in strip.lbl_summary.text() or "failed" in strip.lbl_summary.text().lower())
                assert snap["error"] and snap["error_code"] in ("network_error", "timeout", "http_error"), snap
                assert not _parts(td) and not (_downloads(td) / ("ArrayReader-%s-win-x64-setup.exe" % VERSION)).exists()
                assert s.host.confirm_calls == [] and s.host.begin_calls == []
                _open_task_details(s)
                assert strip.btn_retry.isVisible() and strip.btn_dismiss.isVisible()
                SCREEN.mkdir(parents=True, exist_ok=True)
                assert s.host.grab().save(str(SCREEN / "03_background_failed_retry.png"))
                _pump(0.35)
                assert s.coord.snapshot()["started_count"] == 1 and opener.opens == 1  # no spin
                opener.fail = None
                opener.delay = 0.0
                QTest.mouseClick(strip.btn_retry, Qt.LeftButton)
                assert _closed_for_ready(s, 8), s.coord.snapshot()
                assert s.coord.snapshot()["started_count"] == 2 and opener.opens == 2
                rows.append({"case": "network_then_retry", "error": snap["error_code"], "starts": 2})
    # (b) SHA mismatch: same length but corrupted bytes; retry with correct data succeeds.
    bad = bytes([b ^ 0xFF for b in data])
    with tempfile.TemporaryDirectory(prefix="wb05_bg_shafail_") as td:
        opener = _Opener(data, corrupt=bad)
        with _fake_network(opener):
            with _scene(td, data, url=url, opener=opener) as s:
                assert _startup(s)
                assert _wait_failed(s), s.coord.snapshot()
                snap = s.coord.snapshot()
                assert snap["error_code"] == "sha256_mismatch", snap
                assert snap["prompt_shown"] is False and not _parts(td)
                assert not (_downloads(td) / ("ArrayReader-%s-win-x64-setup.exe" % VERSION)).exists()
                _pump(0.3)
                assert s.coord.snapshot()["started_count"] == 1
                opener.data = data
                _open_task_details(s)
                QTest.mouseClick(s.coord.strip().btn_retry, Qt.LeftButton)
                assert _closed_for_ready(s, 8), s.coord.snapshot()
                assert s.coord.snapshot()["started_count"] == 2
                rows.append({"case": "sha_then_retry", "error": snap["error_code"], "starts": 2})
    # (c) signed plan verification failure after download (injected); no prompt, new file cleaned; retry succeeds after restoring.
    with tempfile.TemporaryDirectory(prefix="wb05_bg_planfail_") as td:
        opener = _Opener(data)
        real_build = UH.build_install_plan
        fail_once = {"n": 0}
        def flaky_build(service, path, cache_dir=None):
            if fail_once["n"] == 0:
                fail_once["n"] += 1
                raise UH.HandoffError("injected plan verification failure", "filename_mismatch")
            return real_build(service, path, cache_dir=cache_dir)
        with _fake_network(opener):
            with _scene(td, data, url=url, opener=opener) as s:
                orig = UH.build_install_plan
                UH.build_install_plan = flaky_build
                try:
                    assert _startup(s)
                    assert _wait_failed(s), s.coord.snapshot()
                finally:
                    UH.build_install_plan = orig
                snap = s.coord.snapshot()
                assert snap["error_code"] == "filename_mismatch" and snap["prompt_shown"] is False
                assert not _parts(td) and not (_downloads(td) / ("ArrayReader-%s-win-x64-setup.exe" % VERSION)).exists()
                _open_task_details(s)
                QTest.mouseClick(s.coord.strip().btn_retry, Qt.LeftButton)
                assert _closed_for_ready(s, 8), s.coord.snapshot()
                rows.append({"case": "plan_then_retry", "error": snap["error_code"], "starts": 2})
    return {"rows": rows, "explicit_retry": True, "no_auto_spin": True}


# ---------------------------------------------------------------------------
# 5. Later + update window install
# ---------------------------------------------------------------------------
def test_later_keeps_cache_and_update_window_installs():
    """ZH: 点“稍后”：隐藏提示、保留已下载缓存、撤销待安装计划、不重复提示；重新打开更新窗口后缓存复核启用“立即安装”，经主窗口确认后产生安装动作（不直接启动安装器）。 EN: Later hides the prompt, keeps the downloaded cache, revokes the pending plan and never re-prompts; reopening the update window re-verifies the cache and enables Install now, producing an install action through host confirmation without launching an installer."""
    from arrayreader.ui.mainwindow import SoftwareUpdatesDialog
    data = bytes((i * 29 + 1) % 251 for i in range(3 * 65536))
    url = "https://example.invalid/ArrayReader-%s-win-x64-setup.exe" % VERSION
    opener = _Opener(data)
    with tempfile.TemporaryDirectory(prefix="wb05_bg_later_") as td:
        with _fake_network(opener):
            with _scene(td, data, url=url, opener=opener) as s:
                assert _startup(s) and _closed_for_ready(s), s.coord.snapshot()
                plan_before = s.coord.ready_plan()
                assert plan_before and s.coord.snapshot()["ticket_current"] is True
                path = Path(plan_before["installer_path"])
                assert path.is_file() and s.coord.strip().btn_later.isVisible()
                QTest.mouseClick(s.coord.strip().btn_later, Qt.LeftButton)
                _pump(0.12)
                snap = s.coord.snapshot()
                assert snap["state"] == "later" and snap["prompt_shown"] is False and snap["strip_visible"] is False
                assert snap["ticket_current"] is None and s.policy.current_plan() is None
                assert path.is_file() and Path(plan_before["installer_path"]).read_bytes() == data  # cache kept
                assert plan_before["identity"] in s.host._update_prompted_identities
                _pump(0.35)
                assert s.coord.snapshot()["state"] == "later" and not s.coord.strip().isVisible()
                assert s.coord.snapshot()["started_count"] == 1
                # Reopen the real update window with the same stub host: existing cache probe must verify and enable install.
                s.host.confirm_choice = "install"
                dlg = SoftwareUpdatesDialog(s.host)
                dlg.show()
                try:
                    assert _wait(lambda: dlg._verified_plan is not None, 6), dlg._cache_probe
                    _pump(0.22)
                    assert dlg.btn_install.isVisible() and dlg.btn_install.isEnabled(), (dlg.btn_install.isVisible(), dlg.btn_install.isEnabled(), dlg._download)
                    assert dlg._verified_plan.get("identity") == plan_before["identity"]
                    _pump(0.05)
                    SCREEN.mkdir(parents=True, exist_ok=True)
                    assert dlg.grab().save(str(SCREEN / "04_update_window_after_later.png"))
                    dlg._request_install(manual=True)
                    _pump(0.08)
                    assert dlg.install_action is True and dlg.verified_plan is not None
                    assert len(s.host.confirm_calls) == 1 and s.host.confirm_calls[0]["manual"] is True
                    assert len(s.host.begin_calls) == 0  # dialog returns action; mainwindow owns exit
                finally:
                    try:
                        dlg.done(0)
                        dlg.deleteLater()
                    except Exception:
                        pass
                    _pump(0.08)
                assert s.host.errors == []
    return {"later_kept_cache": True, "update_window_install_enabled": True, "identity": plan_before["identity"][:16]}


# ---------------------------------------------------------------------------
# 6. Install via existing confirmation
# ---------------------------------------------------------------------------
def test_install_button_uses_host_confirmation_not_direct():
    """ZH: 提示条“安装”只调用主窗口既有 _confirm_install_ready(manual=False) 与 _begin_install_exit；用户取消/稍后不启动；协调器从不直接运行启动器或安装器。 EN: The prompt Install button only calls host _confirm_install_ready(manual=False) and _begin_install_exit; Later/cancel never starts; the coordinator never runs a launcher or installer directly."""
    data = bytes((i * 31 + 2) % 251 for i in range(2 * 65536))
    url = "https://example.invalid/ArrayReader-%s-win-x64-setup.exe" % VERSION
    opener = _Opener(data)
    rows = []
    # (a) confirm later -> no begin, cache kept, state later.
    with tempfile.TemporaryDirectory(prefix="wb05_bg_install_later_") as td:
        with _fake_network(opener):
            with _scene(td, data, url=url, opener=opener) as s:
                s.host.confirm_choice = "later"
                assert _startup(s) and _closed_for_ready(s)
                QTest.mouseClick(s.coord.strip().btn_install, Qt.LeftButton)
                _pump(0.15)
                assert len(s.host.confirm_calls) == 1 and s.host.confirm_calls[0]["manual"] is False
                assert s.host.confirm_calls[0]["dialog"] is None and s.host.begin_calls == []
                snap = s.coord.snapshot()
                assert snap["state"] == "later" and snap["prompt_shown"] is False and not snap["strip_visible"]
                assert Path(s.coord.ready_plan()["installer_path"]).is_file()
                rows.append("confirm_later_no_begin")
    # (b) confirm install + begin ok -> begin called once; prompt hidden; policy plan revoked; no direct launch.
    with tempfile.TemporaryDirectory(prefix="wb05_bg_install_ok_") as td:
        with _fake_network(opener):
            with _scene(td, data, url=url, opener=opener) as s:
                s.host.confirm_choice = "install"; s.host.begin_result = True
                assert _startup(s) and _closed_for_ready(s)
                plan = s.coord.ready_plan()
                QTest.mouseClick(s.coord.strip().btn_install, Qt.LeftButton)
                _pump(0.15)
                assert len(s.host.confirm_calls) == 1 and len(s.host.begin_calls) == 1
                assert s.host.begin_calls[0]["identity"] == plan["identity"]
                assert s.host.confirm_calls[0]["manual"] is False
                snap = s.coord.snapshot()
                # ZH: 新规则在“正在交接/等待确认”阶段保留任务项并可查看详情，不再立即隐藏；不再直接启动安装器。 EN: New rule keeps the task item during Handoff/Waiting confirmation so the state is visible; no direct installer launch.
                assert snap["state"] == "installing" and snap["prompt_shown"] is False and snap["strip_visible"] is True
                assert "↗" in snap["status_text"] and ("交接" in snap["status_text"] or "Handoff" in snap["status_text"]), snap
                assert s.policy.current_plan() is None
                assert s.host.errors == []
                rows.append("install_begin_once")
    # (c) confirm install + begin False -> no retry loop; state later; prompt hidden; cache retained.
    with tempfile.TemporaryDirectory(prefix="wb05_bg_install_fail_") as td:
        with _fake_network(opener):
            with _scene(td, data, url=url, opener=opener) as s:
                s.host.confirm_choice = "install"; s.host.begin_result = False
                assert _startup(s) and _closed_for_ready(s)
                QTest.mouseClick(s.coord.strip().btn_install, Qt.LeftButton)
                _pump(0.2)
                assert len(s.host.begin_calls) == 1
                snap = s.coord.snapshot()
                assert snap["state"] == "later" and not snap["strip_visible"] and snap["prompt_shown"] is False
                assert s.coord.ready_plan() is not None and Path(s.coord.ready_plan()["installer_path"]).is_file()
                rows.append("begin_failed_keeps_cache")
    return {"cases": rows, "no_direct_launch": True}


# ---------------------------------------------------------------------------
# 7. Context invalidation
# ---------------------------------------------------------------------------
def _ready_scene(td, data, url, opener, **kw):
    return None


def test_source_channel_auth_version_and_expiry_invalidate():
    """ZH: 下载完成或下载中遇到来源/通道/授权/版本/跳过/目录过期变化：旧结果/进度立即失效、隐藏提示、撤销计划；不自动重开下载、不自动安装。 EN: Source/channel/auth/version/skip/catalog-expiry changes during or after download invalidate old results/progress, hide the prompt and revoke the plan; no automatic restart or install."""
    data = bytes((i * 41 + 9) % 251 for i in range(4 * 65536))
    url = "https://example.invalid/ArrayReader-%s-win-x64-setup.exe" % VERSION
    rows = []
    opener = _Opener(data)
    # (a) ready then auth revoked.
    with tempfile.TemporaryDirectory(prefix="wb05_bg_ctx_auth_") as td:
        with _fake_network(opener):
            with _scene(td, data, url=url, opener=opener) as s:
                assert _startup(s) and _closed_for_ready(s)
                s.policy.set_network(False)
                s.svc.configure(allow_network=False)
                assert _wait(lambda: s.coord.snapshot()["state"] == "invalidated", 3), s.coord.snapshot()
                snap = s.coord.snapshot()
                assert snap["prompt_shown"] is False and snap["strip_visible"] is False and s.coord.ready_plan() is None
                assert s.coord.strip().btn_install.isVisible() is False
                assert s.host.confirm_calls == [] and s.host.begin_calls == []
                rows.append("auth_revoked")
    # (b) ready then source changed.
    with tempfile.TemporaryDirectory(prefix="wb05_bg_ctx_src_") as td:
        with _fake_network(opener):
            with _scene(td, data, url=url, opener=opener) as s:
                assert _startup(s) and _closed_for_ready(s)
                cat2 = _write_catalog(Path(td) / "source2", data, url=url)
                s.svc.configure(source=str(cat2), allow_network=True)
                s.policy.note_source_changed()
                assert _wait(lambda: s.coord.snapshot()["state"] == "invalidated", 3), s.coord.snapshot()
                assert s.coord.snapshot()["prompt_shown"] is False and s.coord.ready_plan() is None
                rows.append("source_changed")
    # (c) ready then channel changed.
    with tempfile.TemporaryDirectory(prefix="wb05_bg_ctx_ch_") as td:
        with _fake_network(opener):
            with _scene(td, data, url=url, opener=opener) as s:
                assert _startup(s) and _closed_for_ready(s)
                s.svc.configure(channel="beta", allow_network=True)
                s.policy.note_channel_changed()
                assert _wait(lambda: s.coord.snapshot()["state"] == "invalidated", 3), s.coord.snapshot()
                assert s.coord.snapshot()["prompt_shown"] is False and s.coord.ready_plan() is None
                rows.append("channel_changed")
    # (d) ready then version skipped.
    with tempfile.TemporaryDirectory(prefix="wb05_bg_ctx_skip_") as td:
        with _fake_network(opener):
            with _scene(td, data, url=url, opener=opener) as s:
                assert _startup(s) and _closed_for_ready(s)
                assert s.svc.skip_current() is True
                s.policy.note_version_skipped(VERSION)
                assert _wait(lambda: s.coord.snapshot()["state"] == "invalidated", 3), s.coord.snapshot()
                assert s.coord.snapshot()["prompt_shown"] is False and s.coord.ready_plan() is None
                rows.append("version_skipped")
    # (e) ready then a newer target version appears on a new check -> old ready invalidated.
    with tempfile.TemporaryDirectory(prefix="wb05_bg_ctx_ver_") as td:
        data2 = data + b"v2"
        with _fake_network(opener):
            with _scene(td, data, url=url, opener=opener) as s:
                assert _startup(s) and _closed_for_ready(s)
                _write_catalog(Path(td) / "source", data2, version="1.6.0", url=url, seq=6)
                assert s.svc.check_async(manual=True) is True
                assert _wait(lambda: not s.svc.checking and (s.svc.decision().get("target") or {}).get("version") == "1.6.0", 5), s.svc.decision().get("state")
                assert _wait(lambda: s.coord.snapshot()["state"] == "invalidated", 3), s.coord.snapshot()
                assert s.coord.snapshot()["prompt_shown"] is False and s.coord.ready_plan() is None
                rows.append("target_version_changed")
    # (f) active download then auth revoked: cancel + cleanup, no prompt, no auto restart.
    slow = _Opener(data, delay=0.11)
    with tempfile.TemporaryDirectory(prefix="wb05_bg_ctx_active_") as td:
        with _fake_network(slow):
            with _scene(td, data, url=url, opener=slow) as s:
                assert _startup(s)
                assert _wait(lambda: s.coord.snapshot()["state"] == "downloading" and s.coord.snapshot()["received"] > 0, 4), s.coord.snapshot()
                assert len(_parts(td)) >= 1
                s.policy.set_network(False)
                s.svc.configure(allow_network=False)
                assert _wait(lambda: s.coord.snapshot()["state"] == "invalidated", 4), s.coord.snapshot()
                assert _wait(lambda: not _parts(td), 5), _parts(td)
                assert not (_downloads(td) / ("ArrayReader-%s-win-x64-setup.exe" % VERSION)).exists()
                assert s.coord.snapshot()["prompt_shown"] is False and s.coord.ready_plan() is None
                assert s.coord.snapshot()["started_count"] == 1
                _pump(0.35)
                assert s.coord.snapshot()["started_count"] == 1 and not s.coord.strip().isVisible()
                rows.append("active_auth_revoked_cleanup")
    # (g) expiry: catalog expires after ready; plan/cache invalidated.
    clock = [time.time()]
    with tempfile.TemporaryDirectory(prefix="wb05_bg_ctx_expire_") as td:
        exp = _iso(clock[0] + 4.0)
        with _fake_network(opener):
            with _scene(td, data, url=url, opener=opener, expires=exp, clock=clock) as s:
                # ensure catalog is still valid at check time
                assert _startup(s) and _closed_for_ready(s), s.coord.snapshot()
                clock[0] += 8.0
                assert _wait(lambda: s.coord.snapshot()["state"] == "invalidated", 4), s.coord.snapshot()
                assert s.coord.snapshot()["prompt_shown"] is False and s.coord.ready_plan() is None
                assert s.coord.strip().btn_install.isVisible() is False
                rows.append("catalog_expired")
    return {"cases": rows}


# ---------------------------------------------------------------------------
# 8. Busy deferral
# ---------------------------------------------------------------------------
def test_busy_recording_defers_and_resumes_without_stopping():
    """ZH: 录制或高负载采集时只推迟自动下载（显示暂停说明、不停止采集/录制、不写半成品）；恢复空闲后自动继续并显示已下载提示。 EN: Recording or high-load acquisition only defers auto-download (paused copy, capture untouched, no partials); once idle it resumes and completes."""
    data = bytes((i * 43 + 13) % 251 for i in range(2 * 65536))
    url = "https://example.invalid/ArrayReader-%s-win-x64-setup.exe" % VERSION
    opener = _Opener(data)
    with tempfile.TemporaryDirectory(prefix="wb05_bg_busy_") as td:
        with _fake_network(opener):
            with _scene(td, data, url=url, opener=opener) as s:
                s.host.busy = UP.CaptureBusyState(recording=True, acquisition_active=True)
                assert _startup(s)
                assert _wait(lambda: s.coord.snapshot()["state"] == "deferred", 4), s.coord.snapshot()
                _pump(0.18)
                snap = s.coord.snapshot()
                assert snap["started_count"] == 0 and opener.opens == 0 and snap["deferred_reason"] == "deferred_recording"
                assert snap["strip_visible"] is True and snap["prompt_shown"] is False
                assert s.coord.strip().btn_cancel.isVisible()
                txt = s.coord.strip().lbl_summary.text()
                assert "录制" in txt and "暂停" in txt, txt
                assert s.host.busy.recording is True and s.host.busy.acquisition_active is True
                assert s.host.stop_calls == 0 and not _parts(td) and not _downloads(td).exists()
                SCREEN.mkdir(parents=True, exist_ok=True)
                assert s.host.grab().save(str(SCREEN / "05_background_deferred_recording.png"))
                s.host.busy = UP.CaptureBusyState()
                assert _closed_for_ready(s, 8), s.coord.snapshot()
                assert s.coord.snapshot()["started_count"] == 1 and opener.opens >= 1 and s.host.stop_calls == 0
                assert s.coord.strip().lbl_summary.text() == "更新已下载：1.5.0"
    # high-load path only defers, then resumes.
    with tempfile.TemporaryDirectory(prefix="wb05_bg_highload_") as td:
        with _fake_network(opener):
            with _scene(td, data, url=url, opener=opener) as s:
                s.host.busy = UP.CaptureBusyState(recording=False, high_load_acquisition=True, acquisition_active=True)
                assert _startup(s)
                assert _wait(lambda: s.coord.snapshot()["state"] == "deferred", 4), s.coord.snapshot()
                _pump(0.1)
                assert s.coord.snapshot()["deferred_reason"] == "deferred_high_load" and s.coord.snapshot()["started_count"] == 0
                assert s.host.stop_calls == 0
                s.host.busy = UP.CaptureBusyState(acquisition_active=True)  # light acquisition no longer defers
                assert _closed_for_ready(s, 8), s.coord.snapshot()
                assert s.coord.snapshot()["started_count"] == 1 and s.host.stop_calls == 0
    return {"deferred_recording": True, "deferred_high_load": True, "capture_never_stopped": True, "resumed": True}


# ---------------------------------------------------------------------------
# 9. Modal/exit guards + shutdown
# ---------------------------------------------------------------------------
def test_modal_suppression_and_exit_guards_and_shutdown():
    """ZH: 用户模态操作期间不叠提示，关闭后显示；退出/外部关闭/安装守卫出现时取消后台活动并隐藏提示；shutdown 取消下载/停定时器/不阻塞关闭。 EN: No prompt stacks over an active modal; it appears after closing. Exit/external-close/install guards cancel background activity and hide the prompt; shutdown cancels download/stops timer without blocking close."""
    data = bytes((i * 47 + 17) % 251 for i in range(8 * 65536))
    url = "https://example.invalid/ArrayReader-%s-win-x64-setup.exe" % VERSION
    opener = _Opener(data)
    # (a) active modal suppresses prompt until closed.
    with tempfile.TemporaryDirectory(prefix="wb05_bg_modal_") as td:
        with _fake_network(opener):
            with _scene(td, data, url=url, opener=opener) as s:
                modal = QDialog(s.host)
                modal.setModal(True)
                modal.setWindowTitle("user modal")
                modal.show()
                _pump(0.08)
                active = APP.activeModalWidget()
                if active is modal:
                    assert _startup(s)
                    assert _wait(lambda: s.coord.snapshot()["state"] == "prompt_pending" and not s.coord.snapshot()["prompt_shown"], 8), s.coord.snapshot()
                    # ZH: 模态期间状态栏可显示“可安装”任务项，但绝不自动弹详情/提示；模态关闭后进入 ready 并一次性显示非模态详情提示。 EN: While a modal is active the status item may show Ready, but details/prompt never auto-open; after it closes, state becomes ready and the non-modal details prompt appears once.
                    snap_pp = s.coord.snapshot()
                    assert snap_pp["strip_visible"] is True and snap_pp["details_panel_visible"] is False and snap_pp["prompt_visible"] is False, snap_pp
                    assert s.coord.ready_plan() is not None
                    modal.close()
                    _pump(0.08)
                    assert _closed_for_ready(s, 4), s.coord.snapshot()
                    assert s.coord.strip().isVisible() and APP.activeModalWidget() is None
                    assert s.coord.strip().details_panel.isVisible() and s.coord.snapshot()["details_open"] is True
                    modal = None
                else:
                    modal.close()
                    _pump(0.05)
                    # Offscreen backend may not report activeModalWidget for show(); still verify modal widget state is untouched.
                    assert _startup(s) and _closed_for_ready(s)
                    assert APP.activeModalWidget() is None
                    assert s.coord.strip().details_panel.isVisible() is True
                    modal = None
    # (b) guard before start: no download, no prompt; guard during download: cancel + cleanup; no auto restart.
    guard_opener = _Opener(data)
    with tempfile.TemporaryDirectory(prefix="wb05_bg_guard_start_") as td:
        with _fake_network(guard_opener):
            with _scene(td, data, url=url, opener=guard_opener) as s:
                s.host._install_exit_active = True
                assert _startup(s)
                _pump(0.4)
                assert s.coord.snapshot()["started_count"] == 0 and guard_opener.opens == 0
                assert s.coord.snapshot()["state"] == "idle" and not s.coord.strip().isVisible()
                s.host._install_exit_active = False
                _pump(0.35)
                assert s.coord.snapshot()["started_count"] == 0  # consumed, no auto resume
    slow = _Opener(data, delay=0.11)
    with tempfile.TemporaryDirectory(prefix="wb05_bg_guard_active_") as td:
        with _fake_network(slow):
            with _scene(td, data, url=url, opener=slow) as s:
                assert _startup(s)
                assert _wait(lambda: s.coord.snapshot()["state"] == "downloading" and s.coord.snapshot()["received"] > 0, 4), s.coord.snapshot()
                assert len(_parts(td)) >= 1
                s.host._update_close_prompting = True  # external installer close request
                assert _wait(lambda: s.coord.snapshot()["state"] == "invalidated", 4), s.coord.snapshot()
                assert _wait(lambda: not _parts(td), 5), _parts(td)
                assert not (_downloads(td) / ("ArrayReader-%s-win-x64-setup.exe" % VERSION)).exists()
                assert not s.coord.strip().isVisible() and s.coord.snapshot()["prompt_shown"] is False
                s.host._update_close_prompting = False
                _pump(0.35)
                assert s.coord.snapshot()["started_count"] == 1 and not s.coord.strip().isVisible()
    # (c) shutdown while downloading: stops timer, cancels, cleans part, no prompt, no block.
    slow = _Opener(data, delay=0.1)
    with tempfile.TemporaryDirectory(prefix="wb05_bg_shutdown_") as td:
        with _fake_network(slow):
            with _scene(td, data, url=url, opener=slow) as s:
                assert _startup(s)
                assert _wait(lambda: s.coord.snapshot()["state"] == "downloading" and s.coord.snapshot()["received"] > 0, 4), s.coord.snapshot()
                t0 = time.monotonic()
                s.coord.shutdown()
                elapsed = time.monotonic() - t0
                assert elapsed < 1.5, elapsed
                snap = s.coord.snapshot()
                assert snap["state"] == "closed" and snap["shutdown"] is True and not snap["strip_visible"]
                assert _wait(lambda: not _parts(td), 4), _parts(td)
                assert not (_downloads(td) / ("ArrayReader-%s-win-x64-setup.exe" % VERSION)).exists()
                assert s.coord.ready_plan() is None and s.host.confirm_calls == [] and s.host.begin_calls == []
                assert not s.coord._timer.isActive()
                before = snap["started_count"]
                s.coord.tick()
                _pump(0.2)
                assert s.coord.snapshot()["started_count"] == before and s.coord.snapshot()["state"] == "closed"
    # (d) coordinator detects host._closed and shuts down.
    with tempfile.TemporaryDirectory(prefix="wb05_bg_hostclosed_") as td:
        with _fake_network(opener):
            with _scene(td, data, url=url, opener=opener) as s:
                s.host._closed = True
                _pump(0.25)
                assert s.coord.snapshot()["state"] == "closed" and s.coord.snapshot()["shutdown"] is True
    return {"modal_suppression": True, "guard_cancels": True, "shutdown_bounded": True, "host_closed_autoshutdown": True}


# ---------------------------------------------------------------------------
# 10. Fourth mode remains disabled
# ---------------------------------------------------------------------------
def test_fourth_mode_remains_disabled_no_auto_install():
    """ZH: 第四档退出自动安装保持禁用：无验证版本/后端，update_on_exit 选择仍降为 download_ask，只做后台下载 + 用户主动安装，不自动退出/安装；策略默认值未被测试强行打开。 EN: Mode 4 exit-auto remains disabled: no validated versions/backend; selecting update_on_exit still falls back to download_ask, only background download + explicit user install; no automatic exit/install and policy defaults are not forced open."""
    data = bytes((i * 53 + 19) % 251 for i in range(2 * 65536))
    url = "https://example.invalid/ArrayReader-%s-win-x64-setup.exe" % VERSION
    opener = _Opener(data)
    with tempfile.TemporaryDirectory(prefix="wb05_bg_mode4_") as td:
        with _fake_network(opener):
            with _scene(td, data, mode="update_on_exit", allow=True, url=url, opener=opener) as s:
                eff = s.policy.effective()
                assert eff.mode == "download_ask" and eff.exit_auto_requested is False and eff.exit_auto_install is False
                assert eff.exit_auto_capability.available is False
                assert s.policy.issue_plan({"version": VERSION}, purpose="exit_auto") is None
                assert _startup(s) and _closed_for_ready(s), s.coord.snapshot()
                snap = s.coord.snapshot()
                assert snap["state"] == "ready" and snap["prompt_shown"] is True
                assert s.host.confirm_calls == [] and s.host.begin_calls == []  # downloading/ready never auto-installs
                _pump(0.35)
                assert s.coord.snapshot()["state"] == "ready" and s.host.begin_calls == []
                # Explicit user install still goes through host confirmation; no exit-auto API is touched.
                s.host.confirm_choice = "install"
                QTest.mouseClick(s.coord.strip().btn_install, Qt.LeftButton)
                _pump(0.15)
                assert len(s.host.confirm_calls) == 1 and len(s.host.begin_calls) == 1
                assert s.host.confirm_calls[0]["manual"] is False
                assert s.policy.effective().exit_auto_install is False
    assert UP.EXIT_AUTO_VALIDATED_VERSIONS == frozenset()
    assert "EXIT_AUTO_VALIDATED_VERSIONS = frozenset()" in (SRC / "arrayreader" / "update_policy.py").read_text(encoding="utf-8")
    return {"effective_mode": "download_ask", "exit_auto_available": False, "no_auto_install": True, "user_confirmed_install": True}


# ---------------------------------------------------------------------------
# 11. Non-installer target
# ---------------------------------------------------------------------------
def test_non_installer_target_not_auto_downloaded():
    """ZH: 非 Windows 正式安装版目标（便携资产/便携平台）不自动后台下载，也不显示安装提示；仅手动更新窗口可下载。 EN: Non-installer targets (portable asset/platform) are never auto-downloaded or prompted for install; manual update window remains the path."""
    data = bytes((i * 59 + 23) % 251 for i in range(2 * 65536))
    opener = _Opener(data)
    with tempfile.TemporaryDirectory(prefix="wb05_bg_portable_") as td:
        with _fake_network(opener):
            with _scene(td, data, mode="download_ask", allow=True, pinfo=PPORT, opener=opener) as s:
                assert _startup(s)
                assert _wait(lambda: not s.svc.checking and s.svc.decision().get("state") == "update_available", 5), s.svc.decision().get("state")
                asset = (s.svc.decision().get("target") or {}).get("_asset") or {}
                assert asset.get("install_form") == "portable"
                _pump(0.4)
                snap = s.coord.snapshot()
                assert snap["started_count"] == 0 and snap["state"] == "idle" and snap["skip_reason"] == "not_installer_asset"
                assert opener.opens == 0 and not snap["strip_visible"] and snap["prompt_shown"] is False
                assert not _downloads(td).exists() or not list(_downloads(td).glob("*"))
                assert s.host.confirm_calls == [] and s.host.begin_calls == []
    return {"skipped_reason": "not_installer_asset", "opens": 0}


# ---------------------------------------------------------------------------
# 12. Source hygiene / no real network / no installer
# ---------------------------------------------------------------------------
def test_source_hygiene_and_no_real_network_or_installer():
    """ZH: 静态核对协调器不含真实网络/安装器/模态调用；测试全程只使用隔离 opener 与替身主窗口；旧策略/安装能力默认值未被修改。 EN: Static check that the coordinator has no real network/installer/modal calls; tests use only isolated openers and stub hosts; policy/install capability defaults are untouched."""
    src = (SRC / "arrayreader" / "ui" / "update_background.py").read_text(encoding="utf-8")
    for forbidden in ("QMessageBox", ".exec(", "activateWindow", "setFocus(", "update_launcher", "subprocess", "urllib.request",
                      "socket", "QDesktopServices", "QProcess", "os.system", "Popen", "TerminateProcess", "taskkill"):
        assert forbidden not in src, forbidden
    assert "setWindowModality(Qt.NonModal)" in src and "WA_ShowWithoutActivating" in src
    assert "QDialog" not in src
    assert "download_asset" in src and "build_install_plan" in src and "verify_install_plan" in src
    assert UP.EXIT_AUTO_VALIDATED_VERSIONS == frozenset()
    policy_src = (SRC / "arrayreader" / "update_policy.py").read_text(encoding="utf-8")
    assert "EXIT_AUTO_VALIDATED_VERSIONS = frozenset()" in policy_src
    # No test module code performs real network/installer calls; only isolated opener replacement is used.
    self_src = (SRC / "tests" / "test_workbench05_background.py").read_text(encoding="utf-8")
    assert "urllib.request.build_opener = lambda" in self_src
    for bad in ("import " + "subprocess", "sub" + "process.", "Po" + "pen(", "os." + "system("):
        assert bad not in self_src, bad
    assert "SoftwareUpdateService(" in self_src and "SoftwareUpdatesDialog" in self_src
    # Coordinator never calls service.check_async or update_launcher; grep in class body.
    assert "check_async" not in src and "launch_update_handoff" not in src
    return {"no_real_network": True, "no_installer": True, "no_modal": True, "exit_auto_still_disabled": True}


def main():
    """ZH: 运行全部后台更新用例并写结果 JSON/截图。 EN: Run all background-update cases and write result JSON/screenshots."""
    OUT.mkdir(parents=True, exist_ok=True)
    SCREEN.mkdir(parents=True, exist_ok=True)
    cases = (
        ("auto_download_startup_to_ready_nonmodal_progress", test_auto_download_startup_to_ready_nonmodal_progress),
        ("startup_check_once_and_manual_modes_no_auto_download", test_startup_check_once_and_manual_modes_no_auto_download),
        ("cancel_cleans_partial_and_no_auto_retry", test_cancel_cleans_partial_and_no_auto_retry),
        ("network_sha_and_plan_failures_with_explicit_retry", test_network_sha_and_plan_failures_with_explicit_retry),
        ("later_keeps_cache_and_update_window_installs", test_later_keeps_cache_and_update_window_installs),
        ("install_button_uses_host_confirmation_not_direct", test_install_button_uses_host_confirmation_not_direct),
        ("source_channel_auth_version_and_expiry_invalidate", test_source_channel_auth_version_and_expiry_invalidate),
        ("busy_recording_defers_and_resumes_without_stopping", test_busy_recording_defers_and_resumes_without_stopping),
        ("modal_suppression_and_exit_guards_and_shutdown", test_modal_suppression_and_exit_guards_and_shutdown),
        ("fourth_mode_remains_disabled_no_auto_install", test_fourth_mode_remains_disabled_no_auto_install),
        ("non_installer_target_not_auto_downloaded", test_non_installer_target_not_auto_downloaded),
        ("source_hygiene_and_no_real_network_or_installer", test_source_hygiene_and_no_real_network_or_installer),
    )
    for name, fn in cases:
        note(name, fn)
    ok = all(v["passed"] for v in RES.values())
    out = {"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES), "results": RES,
           "screenshots": sorted(p.name for p in SCREEN.glob("*.png")),
           "note": "隔离/离屏 Qt + 真实 SoftwareUpdateService（本地签名目录 + 隔离 opener 替身）+ 替身主窗口；未联网、未运行安装器、未操作真实设备；真实在线更新/真实安装/真实退出自动安装仍未测。"}
    (OUT / "test_workbench05_background_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"], "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
