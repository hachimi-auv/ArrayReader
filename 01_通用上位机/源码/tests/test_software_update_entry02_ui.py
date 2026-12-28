"""ZH: 软件更新入口02 UI 返修回归：官方模式跨重启、未勾选联网框浅深主题对比度、即时保存说明零请求、下载结果在目标/源/通道/授权变化时重置与旧异步结果丢弃。
EN: Software update entry 02 UI rework regression: official mode across restart, unchecked checkbox contrast in light/dark themes, immediate-save hint with zero requests, download result reset on target/source/channel/consent changes and stale async result discard.
"""
from __future__ import annotations

import gc
import hashlib
import json
import os
import sys
import tempfile
import threading
import traceback
from collections import Counter
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
sys.path.insert(0, str(SRC)); sys.path.insert(0, str(HERE))
OUT = ROOT / "08_验证" / "待复验" / "软件更新入口02" / "host" / "evidence"
SCREEN = OUT.parent / "screenshots"

from PySide6.QtCore import QPoint, QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QStyle, QStyleOptionButton

from arrayreader import firmware as F
from arrayreader import software_update as S
from arrayreader.ui import mainwindow as UI
import test_software_update_entry01_ui as U

APP = U.APP
T = U.T
RES = {}


def note(name, fn):
    "ZH: 运行一个 UI 用例并记录结果。\n\nEN: Run one UI case and record its result."
    try:
        RES[name] = {"passed": True, "detail": fn() or {}}
    except Exception as exc:
        RES[name] = {"passed": False, "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()}


def _write_catalog_at(folder, version, sequence):
    "ZH: 写本地隔离已签目录（指定序号）及测试资产，绝不联网。\n\nEN: Write a local isolated signed catalog with the requested sequence and test assets, never using the network."
    folder = Path(folder); (folder / "assets").mkdir(parents=True, exist_ok=True)
    for filename, data in (("ArrayReader-%s-win-x64-setup.exe" % version, U.ASSET_INSTALLER),
                           ("ArrayReader-%s-win-x64.zip" % version, U.ASSET_PORTABLE)):
        (folder / "assets" / filename).write_bytes(data)
    doc = U._catalog_doc(version); doc["sequence"] = int(sequence)
    env = F.make_envelope("software", "test", U.KEY_ID, doc, U.KEY)
    path = folder / "stable.json"; path.write_text(json.dumps(env, ensure_ascii=False), encoding="utf-8")
    return path


def _official(stable_path):
    "ZH: 测试用官方源配置：Stable 指向本地隔离目录，Beta 明确未配置。\n\nEN: Test official source config: Stable points to a local isolated catalog, Beta is explicitly unconfigured."
    return {"stable": {"url": str(stable_path), "launched": True}, "beta": {"url": "", "launched": False}}


def _raw_service(folder, qs, official, fetcher):
    "ZH: 只从给定磁盘设置重建服务，不调用 configure 注入任何模式或授权。\n\nEN: Rebuild the service only from the given disk settings, never calling configure to inject mode or consent."
    return S.SoftwareUpdateService(qs, Path(folder) / "swcache", host_version=UI.APP_VERSION, trust=U.TRUST, fetcher=fetcher,
                                   platform_info=U.PINFO, protocol="1.0", official_sources=official)


def _wait_available(dlg, svc, version="1.4.0"):
    "ZH: 点击立即检查并等待目录成为目标版本，再刷新界面。\n\nEN: Click Check now, wait for the target version, then refresh the dialog."
    dlg._check_now()
    assert U._wait(lambda: not svc.checking and svc.decision().get("state") == "update_available" and (svc.decision().get("target") or {}).get("version") == version, 6.0), (svc.error, svc.checking)
    T.pump(timeout=0.25); dlg._refresh_state(); T.pump(timeout=0.05)
    assert dlg._dec.get("state") == "update_available" and dlg._dec["target"]["version"] == version, dlg._dec


def _download(dlg, w, filename):
    "ZH: 点击下载并等待核验完成；返回最终文件。\n\nEN: Click download, wait for verification, and return the final file."
    QTest.mouseClick(dlg.btn_download, Qt.LeftButton)
    assert U._wait(lambda: not dlg._download.get("running") and (dlg.btn_open.isEnabled() or bool(dlg._download.get("message"))), 6.0), "download timeout"
    T.pump(timeout=0.2); dlg._refresh_state(); T.pump(timeout=0.05)
    out = Path(w._cache_root) / "software_downloads" / filename
    assert out.is_file() and dlg.btn_open.isEnabled(), (out, dlg.status.text())
    return out


def _assert_download_reset(dlg, kept_file):
    "ZH: 当前下载结果、消息和打开按钮必须清空，已下载文件保留。\n\nEN: The current download result, message and open button must be cleared while the downloaded file stays."
    assert not dlg._download.get("running") and dlg._download.get("identity") is None, dlg._download
    assert dlg._download.get("message") == "" and dlg._downloaded_path is None, dlg._download
    assert not dlg.btn_open.isEnabled() and Path(kept_file).is_file(), (dlg.btn_open.isEnabled(), kept_file)


def test_official_mode_across_window_and_service_restart():
    "ZH: 用磁盘 QSettings 关闭并重建 MainWindow/服务；仅勾选保存授权和官方模式，第二次初始化不注入来源/授权，不新增请求；重开后底栏从缓存显示新版。\n\nEN: Close and rebuild MainWindow/service from disk QSettings; consent-only saves consent and official mode, second initialization injects neither source nor consent and makes no additional request; after reopen the bottom bar shows the cached update."
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        source = _write_catalog_at(folder / "source", "1.4.0", 5)
        official = _official(source)
        calls = []
        def fetcher(url):
            calls.append(url)
            return Path(url).read_bytes()
        qs = QSettings(str(folder / "settings.ini"), QSettings.IniFormat)
        svc = _raw_service(folder, qs, official, fetcher)
        assert svc.source_mode == "official" and svc.allow_network is False and svc.source == str(source)
        assert calls == [] and str(qs.value("software_updates/source_mode")) == "official" and not qs.contains("software_updates/source")
        w = U._window(folder, qs, svc, suppress_auto=True)
        try:
            dlg = UI.SoftwareUpdatesDialog(w); dlg.show(); T.pump(timeout=0.15)
            assert calls == [] and not dlg.allow_net.isChecked()
            dlg.allow_net.setChecked(True); T.pump(timeout=0.2)
            assert svc.allow_network is True and calls == [], "ticking consent must only save, never request"
            assert str(qs.value("software_updates/allow_network")) == "1" and str(qs.value("software_updates/source_mode")) == "official"
            assert not qs.contains("software_updates/source")
            # ZH: 明确的立即检查动作只发一次请求并写入缓存；随后关闭重建，底栏应从缓存显示新版且不新增请求。
            # EN: The explicit Check now action sends one request and writes cache; after close/rebuild the bottom bar must show the cached update with no extra request.
            _wait_available(dlg, svc, "1.4.0")
            assert calls == [str(source)] and svc._meta()["cached"] is False and svc.decision()["target"]["version"] == "1.4.0"
            dlg.accept(); dlg.deleteLater(); T.pump(timeout=0.08)
        finally:
            T.close_window(w)
        qs.sync(); del svc, w, qs; gc.collect()
        # ZH: 第二次初始化只用磁盘设置构造，不调用 configure 注入。
        # EN: Second initialization constructs only from disk settings, without configure injection.
        qs2 = QSettings(str(folder / "settings.ini"), QSettings.IniFormat)
        svc2 = _raw_service(folder, qs2, official, fetcher)
        assert svc2.source_mode == "official" and svc2.allow_network is True and svc2.source == str(source), (svc2.source_mode, svc2.allow_network, svc2.source)
        assert len(calls) == 1 and str(source) in calls, "second initialization must not inject an additional request"
        assert str(qs2.value("software_updates/source_mode")) == "official" and not qs2.contains("software_updates/source")
        w2 = U._window(folder, qs2, svc2, suppress_auto=True)
        try:
            assert svc2._meta()["cached"] is True and svc2.decision()["state"] == "update_available" and svc2.decision()["target"]["version"] == "1.4.0"
            assert len(calls) == 1 and str(source) in calls, calls
            w2.refresh(); T.pump(timeout=0.15)
            chip2 = w2.sb_update.text()
            assert "1.4.0" in chip2 and ("发现新版" in chip2 or "Update" in chip2), chip2
            dlg2 = UI.SoftwareUpdatesDialog(w2); dlg2.show(); T.pump(timeout=0.15)
            assert dlg2.allow_net.isChecked() and svc2.source_mode == "official" and calls == [str(source)]
            assert "官方" in dlg2.lbl_source_mode.text() or "Official" in dlg2.lbl_source_mode.text()
            dlg2.accept(); dlg2.deleteLater(); T.pump(timeout=0.08)
        finally:
            T.close_window(w2)
        qs2.sync()
        return {"mode_before_restart": "official", "mode_after_restart": svc2.source_mode, "consent_persisted": True,
                "second_init_injected_consent_or_mode": False, "requests_before_action": 0, "requests_after_manual_check": len(calls),
                "cache_loaded_after_restart": bool(svc2._meta()["cached"]), "bottom_bar_after_restart": chip2,
                "source_key_absent": not qs2.contains("software_updates/source")}


def _luminance(rgb):
    "ZH: WCAG 相对亮度。\n\nEN: WCAG relative luminance."
    def ch(v):
        v = v / 255.0
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
    return 0.2126 * ch(rgb[0]) + 0.7152 * ch(rgb[1]) + 0.0722 * ch(rgb[2])


def _contrast(a, b):
    "ZH: 两颜色的 WCAG 对比度。\n\nEN: WCAG contrast ratio for two colors."
    la, lb = _luminance(a), _luminance(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def _indicator_data(cb, dlg):
    "ZH: 抓取对话框图上复选框指示器的像素、矩形与主色，用于对比度和勾选差异断言。\n\nEN: Capture checkbox-indicator pixels, rect and dominant color from the dialog grab for contrast and checked-difference assertions."
    opt = QStyleOptionButton(); cb.initStyleOption(opt)
    rect = cb.style().subElementRect(QStyle.SE_CheckBoxIndicator, opt, cb)
    assert rect.width() > 0 and rect.height() > 0, rect
    img = dlg.grab().toImage()
    origin = cb.mapTo(dlg, rect.topLeft())
    pixels = []
    for yy in range(rect.height()):
        for xx in range(rect.width()):
            c = img.pixelColor(origin.x() + xx, origin.y() + yy)
            pixels.append((c.red(), c.green(), c.blue()))
    bg = Counter(pixels).most_common(1)[0][0]
    max_contrast = max(_contrast(bg, p) for p in pixels)
    return {"contrast": round(max_contrast, 2), "pixels": pixels, "rect": [rect.width(), rect.height()], "bg": bg}


def _indicator_signature(cb, dlg):
    "ZH: 指示器像素签名。\n\nEN: Indicator pixel signature."
    return tuple(_indicator_data(cb, dlg)["pixels"])


def test_unchecked_consent_visibility_autosave_hint_and_docs():
    "ZH: 浅色/深色、中文/英文下未勾选联网框边框对比度达标且勾选出现不同状态；即时保存提示可见、无动作零请求；中英手册说明一致。\n\nEN: In light/dark and zh/en, the unchecked consent box border meets contrast and checking visibly differs; the immediate-save hint is visible with zero requests before action; Chinese/English manuals agree."
    with tempfile.TemporaryDirectory() as tmp:
        results = []
        for lang in ("zh-CN", "en-US"):
            for theme in ("paper", "graphite"):
                tag = "%s_%s" % (lang, theme)
                folder = Path(tmp) / tag
                source = _write_catalog_at(folder / "source", "1.4.0", 5)
                calls = []
                def fetcher(url):
                    calls.append(url); return Path(url).read_bytes()
                qs, svc = U._service(folder, official_sources=_official(source), allow_network=False, fetcher=fetcher)
                w = U._window(folder, qs, svc, suppress_auto=True)
                try:
                    w._apply_theme(theme, persist=False)
                    w.set_language(lang, persist=True); T.pump(timeout=0.15)
                    dlg = UI.SoftwareUpdatesDialog(w); dlg.show(); T.pump(timeout=0.18)
                    cb = dlg.allow_net; hint = dlg.lbl_autosave.text()
                    assert not cb.isChecked() and cb.isVisible() and dlg.lbl_autosave.isVisible()
                    assert cb.accessibleDescription() == hint and cb.toolTip() == hint
                    if lang == "zh-CN":
                        assert "即时保存" in hint and "不会发出请求" in hint, hint
                    else:
                        low = hint.lower(); assert "save immediately" in low and "no request" in low, hint
                    data = _indicator_data(cb, dlg)
                    assert data["contrast"] >= 3.0, (tag, data["contrast"], data["bg"], data["rect"])
                    unchecked_sig = tuple(data["pixels"])
                    unchecked_shot = dlg.grab(); unchecked_shot.save(str(SCREEN / ("entry02_%s_%s_allow_unchecked.png" % (lang, theme))))
                    cb.blockSignals(True); cb.setChecked(True); T.pump(timeout=0.12)
                    checked_sig = _indicator_signature(cb, dlg)
                    assert checked_sig != unchecked_sig, "checked state must visibly differ from unchecked"
                    checked_shot = dlg.grab(); checked_shot.save(str(SCREEN / ("entry02_%s_%s_allow_checked.png" % (lang, theme))))
                    cb.setChecked(False); cb.blockSignals(False); T.pump(timeout=0.08)
                    assert calls == [], "opening dialog/repainting before a user action must not request"
                    results.append({"lang": lang, "theme": theme, "unchecked_contrast": data["contrast"],
                                    "indicator_rect": data["rect"], "checked_pixels_differ": True})
                    dlg.accept(); dlg.deleteLater(); T.pump(timeout=0.08)
                finally:
                    T.close_window(w)
        zh = (ROOT / "10_用户手册" / "01_软件使用说明.md").read_text(encoding="utf-8")
        en = (ROOT / "10_用户手册" / "en-US" / "software.md").read_text(encoding="utf-8")
        assert "即时保存" in zh and "不会发出请求" in zh, "Chinese manual must state immediate save and no request before user action"
        assert "save immediately" in en.lower() and "no request" in en.lower(), "English manual must state immediate save and no request before user action"
        return {"cases": results, "min_unchecked_contrast": min(x["unchecked_contrast"] for x in results),
                "checked_state_visible": True, "zero_requests_before_action": True, "manual_zh_en_consistent": True}


def test_download_result_resets_on_target_source_channel_and_consent_changes():
    "ZH: 下载成功后目标版本、通道、来源或授权变化都会清空当前下载消息/打开目录按钮，旧文件保留。\n\nEN: After a successful download, target version, channel, source or consent changes clear the current download message/open-folder button while old files remain."
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        source = _write_catalog_at(folder / "source", "1.3.0", 5)
        official = _official(source)
        qs, svc = U._service(folder, official_sources=official, allow_network=True)
        w = U._window(folder, qs, svc, suppress_auto=True)
        try:
            dlg = UI.SoftwareUpdatesDialog(w); dlg.show(); T.pump(timeout=0.15)
            # 1) 下载 v1.3.0 后目标升级到 v1.4.0（同来源、更高序号）→ 重置。
            _wait_available(dlg, svc, "1.3.0")
            out1 = _download(dlg, w, "ArrayReader-1.3.0-win-x64.zip")
            assert out1.is_file() and dlg.btn_open.isEnabled()
            _write_catalog_at(folder / "source", "1.4.0", 6)
            _wait_available(dlg, svc, "1.4.0")
            _assert_download_reset(dlg, out1)
            # 2) 下载 v1.4.0 后切到未配置的 Beta → 重置。
            out2 = _download(dlg, w, "ArrayReader-1.4.0-win-x64.zip")
            assert out2.is_file() and out2 != out1
            dlg.channel.setCurrentIndex(1); T.pump(timeout=0.3)
            assert svc.channel == "beta" and svc.decision().get("state") == "no_source", svc.decision()
            _assert_download_reset(dlg, out1)
            assert Path(out2).is_file()
            # 3) 回到 Stable 下载后切换到自定义本地来源 → 重置。
            dlg.channel.setCurrentIndex(0); T.pump(timeout=0.15)
            _wait_available(dlg, svc, "1.4.0")
            out3 = _download(dlg, w, "ArrayReader-1.4.0-win-x64.zip")
            custom = U._write_source(folder / "custom", "1.4.0")
            dlg.source.setText(str(custom)); dlg._source_edited(); T.pump(timeout=0.25)
            assert svc.source_mode == "custom" and svc.source == str(custom)
            _assert_download_reset(dlg, out3)
            # 4) 自定义本地源下载成功后撤销联网授权（即使本地源仍可离线读取）→ 重置。
            _wait_available(dlg, svc, "1.4.0")
            out4 = _download(dlg, w, "ArrayReader-1.4.0-win-x64.zip")
            dlg.allow_net.setChecked(False); T.pump(timeout=0.25)
            assert svc.allow_network is False
            _assert_download_reset(dlg, out4)
            dlg.accept(); dlg.deleteLater(); T.pump(timeout=0.08)
            return {"reset_on_target_version_change": True, "reset_on_channel_change": True, "reset_on_source_change": True,
                    "reset_on_consent_revoke": True, "old_downloaded_files_kept": True, "old_messages_and_open_button_cleared": True}
        finally:
            T.close_window(w)


def test_in_progress_download_switch_discards_stale_async_result():
    "ZH: 传输中切换通道会取消并丢弃旧下载对象；旧线程完成后不得覆盖当前状态/打开目录按钮。\n\nEN: Switching channel during transfer cancels and discards the old download object; completion of the old thread must not overwrite current state or the open-folder button."
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        source = _write_catalog_at(folder / "source", "1.4.0", 5)
        official = _official(source)
        started = threading.Event(); release = threading.Event()
        def fetcher(url):
            if str(url).endswith(".zip"):
                started.set()
                release.wait(10.0)
                return U.ASSET_PORTABLE
            return Path(url).read_bytes()
        qs, svc = U._service(folder, official_sources=official, allow_network=True, fetcher=fetcher)
        w = U._window(folder, qs, svc, suppress_auto=True)
        try:
            dlg = UI.SoftwareUpdatesDialog(w); dlg.show(); T.pump(timeout=0.15)
            _wait_available(dlg, svc, "1.4.0")
            QTest.mouseClick(dlg.btn_download, Qt.LeftButton)
            assert U._wait(lambda: started.is_set() and dlg._download.get("running"), 5.0), "slow download did not start"
            old_dl = dlg._download
            dlg.channel.setCurrentIndex(1); T.pump(timeout=0.3)
            assert dlg._download is not old_dl, "stale download object must be detached"
            assert svc.channel == "beta" and svc.decision().get("state") == "no_source"
            assert not dlg._download.get("running") and dlg._download.get("identity") is None
            assert dlg._download.get("message") == "" and dlg._downloaded_path is None and not dlg.btn_open.isEnabled()
            release.set()
            assert U._wait(lambda: not old_dl.get("running"), 5.0), "old download thread did not finish"
            T.pump(timeout=0.35); dlg._refresh_state(); T.pump(timeout=0.1)
            assert dlg._download is not old_dl and dlg._download.get("identity") is None
            assert not dlg._download.get("running") and dlg._download.get("message") == "" and dlg._downloaded_path is None and not dlg.btn_open.isEnabled()
            assert dlg.status.text() == dlg._state_text(dlg._dec), (dlg.status.text(), dlg._state_text(dlg._dec))
            assert old_dl.get("result") is not None, "test must exercise a completed stale async result"
            dlg.accept(); dlg.deleteLater(); T.pump(timeout=0.08)
            return {"switch_during_transfer_reset": True, "old_object_detached": True, "stale_result_completed": True,
                    "stale_result_not_shown": True, "open_folder_disabled": True, "status_not_overwritten": True}
        finally:
            release.set()
            T.close_window(w)


def test_small_window_autosave_hint_visible():
    "ZH: 800×480 下新增即时保存/零请求提示仍完整可见，主要控件不被挤压隐藏。\n\nEN: At 800×480 the new immediate-save/no-request hint remains fully visible and primary controls are not squeezed away."
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        source = _write_catalog_at(folder / "source", "1.4.0", 5)
        calls = []
        def fetcher(url):
            calls.append(url); return Path(url).read_bytes()
        qs, svc = U._service(folder, official_sources=_official(source), allow_network=False, fetcher=fetcher)
        w = U._window(folder, qs, svc, suppress_auto=True, width=800, height=480)
        try:
            w._apply_theme("paper", persist=False); w.set_language("zh-CN", persist=True); T.pump(timeout=0.15)
            dlg = UI.SoftwareUpdatesDialog(w); dlg.show(); T.pump(timeout=0.2); dlg._refresh_state(); T.pump(timeout=0.1)
            assert dlg.width() <= 800 and dlg.height() <= 480, dlg.size().toTuple()
            hint = dlg.lbl_autosave
            assert hint.isVisible() and hint.text().strip() and hint.height() >= hint.fontMetrics().lineSpacing(), (hint.height(), hint.fontMetrics().lineSpacing())
            required_h = hint.heightForWidth(hint.width()) if hint.hasHeightForWidth() else hint.sizeHint().height()
            assert hint.height() >= required_h - 2, (hint.height(), required_h, hint.width())
            assert dlg.allow_net.isVisible() and dlg.status.isVisible() and calls == []
            for btn in (dlg.btn_check, dlg.btn_restore, dlg.btn_close, dlg.btn_skip, dlg.btn_download, dlg.btn_open):
                assert btn.isVisible(), btn.text()
            dlg.grab().save(str(SCREEN / "entry02_zh-CN_paper_800x480_allow_unchecked.png"))
            size_now = [dlg.width(), dlg.height()]; hint_now = hint.height()
            dlg.accept(); dlg.deleteLater(); T.pump(timeout=0.08)
            return {"dialog_size": size_now, "hint_visible_height": hint_now, "hint_required_height": required_h,
                    "allow_box_visible": True, "primary_controls_visible": True, "zero_requests": True}
        finally:
            T.close_window(w)


def main():
    "ZH: 运行 UI 返修用例并写出结果与截图。\n\nEN: Run UI rework cases and write results and screenshots."
    global SCREEN
    SCREEN = OUT.parent / "screenshots"
    OUT.mkdir(parents=True, exist_ok=True); SCREEN.mkdir(parents=True, exist_ok=True)
    for name, fn in (("official_mode_across_window_and_service_restart", test_official_mode_across_window_and_service_restart),
                     ("unchecked_consent_visibility_autosave_hint_and_docs", test_unchecked_consent_visibility_autosave_hint_and_docs),
                     ("download_result_resets_on_target_source_channel_and_consent_changes", test_download_result_resets_on_target_source_channel_and_consent_changes),
                     ("in_progress_download_switch_discards_stale_async_result", test_in_progress_download_switch_discards_stale_async_result),
                     ("small_window_autosave_hint_visible", test_small_window_autosave_hint_visible)):
        note(name, fn)
    ok = all(v["passed"] for v in RES.values())
    out = {"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES), "results": RES}
    (OUT / "software_update_entry02_ui_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"], "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
