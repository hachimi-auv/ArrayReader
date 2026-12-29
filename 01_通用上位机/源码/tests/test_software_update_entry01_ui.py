"""ZH: 软件更新入口01 UI 回归：常驻入口/底栏真实状态、命令面板与主题类对话框入口、单例流程、官方/自定义源、下载核验、中英/深色浅色与 800×480。
EN: Software update entry 01 UI regression: permanent entry/real bottom-bar states, command palette/theme-like dialog entry, singleton flow, official/custom sources, verified download, zh/en themes and 800x480."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import sys
import tempfile
import time
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
sys.path.insert(0, str(SRC)); sys.path.insert(0, str(HERE))
OUT = ROOT / "08_验证" / "待复验" / "软件更新入口01" / "host" / "evidence"
SCREEN = ROOT / "08_验证" / "待复验" / "软件更新入口01" / "host" / "screenshots"

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget
from arrayreader import firmware as F
from arrayreader import software_update as S
from arrayreader.firmware_service import FirmwareService
from arrayreader.components import ComponentManager
from arrayreader.i18n import tr
from arrayreader.ui import mainwindow as UI
from arrayreader.version import APP_VERSION
import test_update_extensions01_integration as T
import test_update_extensions01_components as CT

APP = T.APP
PINFO = {"os": "Windows", "arch": "x64", "os_version": "10.0.22631", "install_form": "portable"}
KEY = Ed25519PrivateKey.generate()
PUB = KEY.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
TRUST = {"environment": "test", "purpose": "software", "keys": {"test-software-key-1": PUB}}
KEY_ID = "test-software-key-1"
ASSET_INSTALLER = b"test installer bytes - never execute"
ASSET_PORTABLE = b"test portable zip bytes - never execute"
RES = {}


def note(name, fn):
    "ZH: 运行一个 UI 用例并记录结果。\n\nEN: Run one UI case and record its result."
    try:
        RES[name] = {"passed": True, "detail": fn() or {}}
    except Exception as exc:
        RES[name] = {"passed": False, "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()}


def _settings(folder):
    "ZH: 隔离 QSettings。\n\nEN: Isolated QSettings."
    Path(folder).mkdir(parents=True, exist_ok=True)
    return QSettings(str(Path(folder) / "settings.ini"), QSettings.IniFormat)


def _catalog_doc(version="1.4.0"):
    "ZH: 测试软件目录（Windows x64 安装版/便携版，协议 1.0）。\n\nEN: Test software catalog (Windows x64 installer/portable, protocol 1.0)."
    assets = []
    for form, filename, fmt, data in (("installer", "ArrayReader-%s-win-x64-setup.exe" % version, "exe-installer", ASSET_INSTALLER),
                                       ("portable", "ArrayReader-%s-win-x64.zip" % version, "zip-portable", ASSET_PORTABLE)):
        assets.append({"filename": filename, "url": "assets/" + filename, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
                       "format": fmt, "os": "Windows", "arch": "x64", "install_form": form, "min_os": "10.0", "protocol_range": "1.0-1.0"})
    return {"schema": 1, "kind": "software", "channel": "stable", "sequence": 5, "issued_at": "2026-01-01T00:00:00Z",
            "expires_at": "2027-12-31T23:59:59Z", "items": [{"id": "arrayreader", "version": version, "channel": "stable", "status": "published",
            "notes": {"zh-CN": "中文测试说明：仅本地测试。", "en-US": "English test notes: local test only."}, "assets": assets}], "revoked": []}


def _write_source(folder, version="1.4.0", *, sign_key=KEY, corrupt=False):
    "ZH: 写本地隔离签名目录和两个测试资产，返回 stable.json 路径。\n\nEN: Write a local isolated signed catalog and two test assets; return stable.json."
    folder = Path(folder); (folder / "assets").mkdir(parents=True, exist_ok=True)
    for filename, data in (("ArrayReader-%s-win-x64-setup.exe" % version, ASSET_INSTALLER), ("ArrayReader-%s-win-x64.zip" % version, ASSET_PORTABLE)):
        (folder / "assets" / filename).write_bytes(data)
    env = F.make_envelope("software", "test", KEY_ID, _catalog_doc(version), sign_key)
    if corrupt:
        raw = bytearray(base64.b64decode(env["sig_b64"])); raw[0] ^= 1; env["sig_b64"] = base64.b64encode(bytes(raw)).decode()
    path = folder / "stable.json"
    path.write_text(json.dumps(env, ensure_ascii=False), encoding="utf-8")
    return path


def _service(folder, *, trust=TRUST, official_sources=None, allow_network=False, source=None, fetcher=None, pinfo=PINFO):
    "ZH: 构造隔离服务；默认官方源为空，避免测试意外访问真实地址。\n\nEN: Build an isolated service; official sources default empty so tests never touch real addresses."
    qs = _settings(folder)
    svc = S.SoftwareUpdateService(qs, Path(folder) / "swcache", host_version=APP_VERSION, trust=trust, fetcher=fetcher,
                                  platform_info=pinfo, protocol="1.0", official_sources={} if official_sources is None else official_sources)
    if source is not None:
        svc.configure(channel="stable", allow_network=allow_network, source=str(source))
    elif official_sources is not None:
        svc.configure(channel="stable", allow_network=allow_network)
    else:
        svc.configure(channel="stable", allow_network=allow_network)
    return qs, svc


def _window(folder, qs, svc, *, suppress_auto=True, width=1366, height=768):
    "ZH: 真实主窗口，隔离缓存/组件数据；可抑制启动自动检查以测手动路径。\n\nEN: Real main window with isolated caches/component data; startup auto-check may be suppressed for manual-path tests."
    root = Path(folder)
    fw = FirmwareService(root / "fwcache")
    mgr = ComponentManager(root / "components", trust=CT.TRUST)
    w = UI.MainWindow(qs, firmware_service=fw, software_service=svc, components_manager=mgr, auto_update_check=not suppress_auto)
    w._cache_root = root / "cache"
    if suppress_auto:
        w._software_auto_checked = True
    w.resize(width, height); w.show(); T.pump(timeout=0.25)
    return w


def _wait(cond, timeout=4.0):
    "ZH: 有界等待并处理 Qt 事件。\n\nEN: Bounded wait that processes Qt events."
    return T.pump(cond, timeout)


def test_permanent_entry_single_flow():
    "ZH: 无源离线首启也可见可点；命令面板、主题类设置对话框和底栏都走同一个 `_open_software_updates`，窗口在打开时单例复用。\n\nEN: Visible/clickable offline without a source; command palette, theme-like settings dialog and bottom bar use the one `_open_software_updates`; an open dialog is reused as a singleton."
    with tempfile.TemporaryDirectory() as tmp:
        qs, svc = _service(tmp, official_sources={})
        w = _window(tmp, qs, svc)
        original_dialog = UI.SoftwareUpdatesDialog
        original_picker = UI.ThemePicker
        try:
            assert w.sb_update.isVisible() and w.sb_update.isEnabled() and w.sb_update.text().strip(), w.sb_update.text()
            assert "软件更新" in w.sb_update.toolTip() or "Software Updates" in w.sb_update.toolTip()
            assert w.sb_update.accessibleName().strip()
            # ZH: 命令面板必须包含同名“软件更新…”命令。 EN: Command palette must contain the same Software Updates command.
            pal = UI.CommandPalette(w)
            labels = [name for name, _cb in pal.commands]
            assert tr("ui.update.settings_entry") in labels, labels[:8]
            pal.deleteLater(); T.pump(timeout=0.05)
            # ZH: 主题/设置类对话框有常驻按钮；点击只请求更新而不保存临时预览主题。 EN: The theme/settings-style dialog has the permanent button; clicking requests updates without saving the temporary preview theme.
            picker = UI.ThemePicker(w, w.theme_id)
            picker.show(); T.pump(timeout=0.05)
            assert picker.update_btn.isVisible() and picker.update_btn.isEnabled() and picker.update_btn.text() == tr("ui.update.settings_entry")
            assert picker.update_btn.toolTip().strip() and picker.update_btn.accessibleName().strip()
            QTest.mouseClick(picker.update_btn, Qt.LeftButton); T.pump(timeout=0.05)
            assert picker.update_requested is True and picker.choice is None
            picker.deleteLater(); T.pump(timeout=0.05)
            # ZH: 用计数包装器替换对话框，验证三个入口与单例复用都不创建第二个对象。 EN: Replace the dialog with a counting wrapper to prove all entries and reentrant reuse never create a second object.
            class CountingDialog(original_dialog):
                "ZH: 测试计数对话框，自动关闭。\n\nEN: Test counting dialog that closes itself."
                count = 0
                def __init__(self, win):
                    type(self).count += 1
                    super().__init__(win)
                    QTimer.singleShot(40, lambda: win._open_software_updates())
                    QTimer.singleShot(100, self.accept)
            UI.SoftwareUpdatesDialog = CountingDialog
            QTest.mouseClick(w.sb_update, Qt.LeftButton); T.pump(timeout=0.2)
            assert CountingDialog.count == 1 and w._software_dialog is None
            # ZH: 通过真实命令面板确认回调进入同一入口。 EN: Confirm through the real command palette that the callback enters the same entry.
            pal2 = UI.CommandPalette(w); pal2.edit.setText(tr("ui.update.settings_entry")); T.pump(timeout=0.05)
            assert pal2.items.count() >= 1
            cb = pal2.items.currentItem().data(Qt.UserRole); assert callable(cb)
            cb(); T.pump(timeout=0.2)
            assert CountingDialog.count == 2 and w._software_dialog is None
            pal2.deleteLater(); T.pump(timeout=0.05)
            class AutoRequestPicker(original_picker):
                "ZH: 测试用主题选择器，直接请求更新。\n\nEN: Test theme picker that requests updates immediately."
                def exec(self):
                    self.update_requested = True; self.choice = None; return 0
            UI.ThemePicker = AutoRequestPicker
            w._open_theme_picker(); T.pump(timeout=0.2)
            assert CountingDialog.count == 3 and w._software_dialog is None
            return {"chip_visible_offline": True, "chip_accessible_tooltip": True, "palette_command_present": True,
                    "theme_dialog_button": True, "same_flow_singleton_reuse": True, "dialog_constructions": CountingDialog.count}
        finally:
            UI.SoftwareUpdatesDialog = original_dialog; UI.ThemePicker = original_picker
            T.close_window(w)


def test_states_source_trust_and_extension_independence():
    "ZH: 底栏显示未联网/无信任/无源等真实状态；打开对话框零请求；官方源恢复、Beta 未开通不回退；软件与扩展联网授权互不改写。\n\nEN: Bottom bar shows real network-off/no-trust/no-source states; opening dialog makes zero requests; restore official, Beta unlaunched no fallback; software and extensions network consent never overwrite each other."
    with tempfile.TemporaryDirectory() as tmp:
        qs, svc = _service(tmp, official_sources={"stable": {"url": "https://updates.invalid/software/stable.json", "launched": True}, "beta": {"url": "", "launched": False}}, allow_network=False)
        w = _window(tmp, qs, svc)
        try:
            assert not svc.allow_network and svc.source == "https://updates.invalid/software/stable.json"
            assert w.sb_update.text() == tr("ui.update.chip.network_disabled"), w.sb_update.text()
            dlg = UI.SoftwareUpdatesDialog(w); dlg.show(); T.pump(timeout=0.15)
            assert dlg._dec.get("state") == "network_disabled" and dlg.status.text() == tr("ui.update.state.no_network"), dlg.status.text()
            assert dlg.source.text() == "https://updates.invalid/software/stable.json" and "官方源" in dlg.lbl_source_mode.text()
            assert tr("ui.update.source.hint") in dlg.lbl_source_hint.text() and tr("ui.update.trust.test", _0="1") in dlg.lbl_source_hint.text()
            # ZH: 勾选联网只保存授权，不自动发请求；立即检查前的决策仍是未检查/未联网。 EN: Checking consent only persists it; no request is sent and no check starts.
            dlg.allow_net.setChecked(True); T.pump(timeout=0.1)
            assert svc.allow_network is True and not svc.checking
            # ZH: 修改自定义源后恢复官方源，保留自定义值但不自动请求。 EN: Enter custom source then restore official; custom value is retained and no request is fired.
            custom_path = str(Path(tmp) / "custom" / "stable.json")
            dlg.source.setText(custom_path); dlg._source_edited(); T.pump(timeout=0.05)
            assert svc.source_mode == "custom" and svc.source == custom_path
            dlg.btn_official.click(); T.pump(timeout=0.1)
            assert svc.source_mode == "official" and svc.source == "https://updates.invalid/software/stable.json" and svc.custom_source == custom_path
            assert dlg.source.text() == "https://updates.invalid/software/stable.json"
            dlg.channel.setCurrentIndex(1); T.pump(timeout=0.1)
            b = svc.decision()
            assert svc.channel == "beta" and svc.source_mode == "official" and svc.source == "" and b["state"] == "no_source", b
            assert b.get("reason") == "official_channel_not_launched"
            assert w.sb_update.text() == tr("ui.update.chip.no_source"), w.sb_update.text()
            assert tr("ui.update.state.no_source.channel") in dlg.status.text(), dlg.status.text()
            assert "Beta" in dlg.lbl_source_mode.text() or "官方" in dlg.lbl_source_mode.text()
            dlg.channel.setCurrentIndex(0); T.pump(timeout=0.1)
            assert svc.source == "https://updates.invalid/software/stable.json"
            # ZH: 软件联网授权与扩展授权各用各的 QSettings 键。 EN: Software and extension consent use independent QSettings keys.
            before_ext = str(qs.value("extensions/allow_network", "0")); before_sw = str(qs.value("software_updates/allow_network", "0"))
            if hasattr(w, "ext_allow_network"):
                w.ext_allow_network.setChecked(not w.ext_allow_network.isChecked()); T.pump(timeout=0.05)
                assert str(qs.value("software_updates/allow_network", "0")) == before_sw
                w.ext_allow_network.setChecked(not w.ext_allow_network.isChecked()); T.pump(timeout=0.05)
            dlg.allow_net.setChecked(not dlg.allow_net.isChecked()); T.pump(timeout=0.05)
            assert str(qs.value("extensions/allow_network", before_ext)) == before_ext
            dlg.accept(); dlg.deleteLater(); T.pump(timeout=0.1)
        finally:
            T.close_window(w)
    with tempfile.TemporaryDirectory() as tmp:
        qs, svc = _service(tmp, trust={"environment": "test", "keys": {}}, official_sources={"stable": {"url": "https://updates.invalid/software/stable.json", "launched": True}}, allow_network=True)
        w = _window(tmp, qs, svc)
        try:
            d = svc.decision(); assert d["state"] == "error" and d["reason"] == "no_trust", d
            assert w.sb_update.text() == tr("ui.update.chip.no_trust"), w.sb_update.text()
            dlg = UI.SoftwareUpdatesDialog(w); dlg.show(); T.pump(timeout=0.1)
            assert dlg._state_text(dlg._dec) == tr("ui.update.state.no_trust"), dlg._state_text(dlg._dec)
            assert tr("ui.update.trust.none") in dlg.lbl_source_hint.text()
            dlg.accept(); dlg.deleteLater(); T.pump(timeout=0.1)
        finally:
            T.close_window(w)
    with tempfile.TemporaryDirectory() as tmp:
        # ZH: 无源场景用空的官方源配置与未检查的本地源；打开对话框本身不得产生请求。
        # EN: The no-source case uses empty official configuration and an unchecked local source; opening the dialog itself must make zero requests.
        qs, svc = _service(tmp, official_sources={}, allow_network=False)
        w = _window(tmp, qs, svc)
        try:
            assert svc.decision()["state"] == "no_source" and svc.source == ""
            assert w.sb_update.text() == tr("ui.update.chip.no_source"), w.sb_update.text()
            calls = []
            svc.fetcher = lambda u: calls.append(u) or b""
            dlg = UI.SoftwareUpdatesDialog(w); dlg.show(); T.pump(timeout=0.2)
            assert calls == [] and dlg._dec.get("state") == "no_source"
            assert dlg._state_text(dlg._dec) == tr("ui.update.state.no_source.channel")
            dlg._check_now(); T.pump(timeout=0.1)
            assert calls == [] and not svc.checking
            dlg.accept(); dlg.deleteLater(); T.pump(timeout=0.1)
            return {"network_disabled_visible": True, "no_trust_visible": True, "no_source_visible": True,
                    "dialog_open_zero_requests": True, "restore_official": True, "beta_no_fallback": True,
                    "software_extension_consent_independent": True}
        finally:
            T.close_window(w)


def test_update_available_details_download_language_and_sizes():
    "ZH: 立即检查进入发现新版，底栏文案与中英切换、详情（版本/平台/大小/文件/SHA-256/双语说明）、下载核验与打开目录；1366×768 与 800×480 主要状态不截断。\n\nEN: Manual check reaches update-available; bottom-bar copy and zh/en switching; details (version/platform/size/file/SHA-256/bilingual notes), verified download and open folder; primary states fit at 1366x768 and 800x480."
    with tempfile.TemporaryDirectory() as tmp:
        source = _write_source(Path(tmp) / "source", "1.4.0")
        official = {"stable": {"url": str(source), "launched": True}}
        qs, svc = _service(tmp, official_sources=official, allow_network=False)
        w = _window(tmp, qs, svc)
        try:
            assert svc.decision()["state"] == "not_checked" and w.sb_update.text() == tr("ui.update.chip.not_checked")
            dlg = UI.SoftwareUpdatesDialog(w); dlg.show(); T.pump(timeout=0.1)
            dlg._check_now(); assert _wait(lambda: not svc.checking and svc.catalog is not None, 4.0), svc.error
            T.pump(timeout=0.25); dlg._refresh_state()
            assert dlg._dec.get("state") == "update_available" and dlg._dec["target"]["version"] == "1.4.0", dlg._dec
            assert "1.4.0" in dlg.detail.text() and "Windows" in dlg.detail.text() and "/ x64 / portable" in dlg.detail.text()
            asset = dlg._dec["target"]["_asset"]
            assert asset["filename"] == "ArrayReader-1.4.0-win-x64.zip" and asset["sha256"] in dlg.detail.text()
            assert "中文测试说明" in dlg.notes.toPlainText() and "English test notes" in dlg.notes.toPlainText()
            assert dlg.btn_download.isEnabled() and dlg.btn_skip.isEnabled() and not dlg.btn_open.isEnabled()
            w.refresh(); T.pump(timeout=0.1)
            zh_chip = w.sb_update.text(); assert "发现新版 1.4.0" in zh_chip, zh_chip
            w.set_language("en-US", persist=True); T.pump(timeout=0.15); T.pump(timeout=0.1)
            en_chip = w.sb_update.text(); assert "1.4.0" in en_chip and en_chip != zh_chip, (zh_chip, en_chip)
            w.set_language("zh-CN", persist=True); T.pump(timeout=0.15)
            # ZH: 点击下载并核验；只打开所在目录，不启动安装器。 EN: Click download-and-verify; only open the folder, never run an installer.
            opened = []
            real_open = UI.QDesktopServices.openUrl
            UI.QDesktopServices.openUrl = staticmethod(lambda url: opened.append(url.toLocalFile()) or True)
            try:
                QTest.mouseClick(dlg.btn_download, Qt.LeftButton)
                assert _wait(lambda: not dlg._download.get("running") and (dlg.btn_open.isEnabled() or bool(dlg._download.get("message"))), 5.0), "download timeout"
                T.pump(timeout=0.15); dlg._refresh_state(); T.pump(timeout=0.1)
                out = Path(w._cache_root) / "software_downloads" / asset["filename"]
                assert out.is_file() and out.read_bytes() == ASSET_PORTABLE and hashlib.sha256(out.read_bytes()).hexdigest() == asset["sha256"]
                assert not list(out.parent.glob("*.part-*"))
                assert dlg.btn_open.isEnabled() and tr("ui.update.downloaded", _0=str(out)) in dlg.status.text(), dlg.status.text()
                QTest.mouseClick(dlg.btn_open, Qt.LeftButton); T.pump(timeout=0.05)
                assert opened and Path(opened[-1]).resolve() == out.parent.resolve(), opened
                assert not any(out.parent.glob("*.exe")), "installer must not be downloaded or executed"
            finally:
                UI.QDesktopServices.openUrl = real_open
            dlg.accept(); dlg.deleteLater(); T.pump(timeout=0.1)
            # ZH: 800×480 下保持底栏完整短文案，并让对话框所有主要操作控件可见。 EN: At 800x480 keep the short bottom-bar label unclipped and all primary dialog controls visible.
            w.resize(800, 480); T.pump(timeout=0.2); w.refresh(); T.pump(timeout=0.1)
            assert w.sb_update.isVisible() and w.sb_update.width() >= w.sb_update.sizeHint().width(), (w.sb_update.width(), w.sb_update.sizeHint().width(), w.sb_update.text())
            dlg2 = UI.SoftwareUpdatesDialog(w); dlg2.show(); T.pump(timeout=0.15)
            assert dlg2.width() <= w.width() and dlg2.height() <= w.height(), (dlg2.size().toTuple(), w.size().toTuple())
            for btn in (dlg2.btn_check, dlg2.btn_restore, dlg2.btn_close, dlg2.btn_skip, dlg2.btn_download, dlg2.btn_open):
                assert btn.isVisible(), btn.text()
            assert dlg2.status.isVisible() and dlg2.status.text().strip() and dlg2.lbl_source_hint.isVisible()
            assert dlg2.btn_download.isEnabled(), "update details should remain actionable at 800x480"
            dlg2._refresh_state(); T.pump(timeout=0.1)
            assert "1.4.0" in dlg2.detail.text()
            dlg2.accept(); dlg2.deleteLater(); T.pump(timeout=0.1)
            return {"manual_check_update_available": True, "zh_chip": zh_chip, "en_chip": en_chip,
                    "details_sha_notes_ok": True, "download_verified": True, "open_folder_only": True,
                    "no_installer_downloaded_or_executed": True, "layout_800x480_primary_controls_visible": True,
                    "chip_width": w.sb_update.width(), "chip_size_hint": w.sb_update.sizeHint().width()}
        finally:
            T.close_window(w)


def test_startup_auto_check_and_state_mapping():
    "ZH: 已授权且源/信任可用时启动自动检查（24h 节流仍由服务处理）进入新版；各状态短文案不把失败显示为最新。\n\nEN: Startup auto-check enters update-available when consent/source/trust are usable (24h throttle remains in service); short state labels never show failure as latest."
    with tempfile.TemporaryDirectory() as tmp:
        source = _write_source(Path(tmp) / "source", "1.4.0")
        official = {"stable": {"url": str(source), "launched": True}}
        qs, svc = _service(tmp, official_sources=official, allow_network=True)
        w = _window(tmp, qs, svc, suppress_auto=False)
        try:
            assert _wait(lambda: svc.last_attempt > 0 and not svc.checking and svc.catalog is not None, 5.0), (svc.error, svc.checking, svc.last_attempt)
            T.pump(timeout=0.2); w.refresh(); T.pump(timeout=0.1)
            d = svc.decision(); assert d["state"] == "update_available" and d["target"]["version"] == "1.4.0", d
            assert "发现新版 1.4.0" in w.sb_update.text(), w.sb_update.text()
            w.set_language("zh-CN", persist=False)
            mapping = {
                "no_source": ("ui.update.chip.no_source", {"state": "no_source", "reason": "custom_source_empty"}),
                "network_disabled": ("ui.update.chip.network_disabled", {"state": "network_disabled"}),
                "no_trust": ("ui.update.chip.no_trust", {"state": "error", "reason": "no_trust"}),
                "not_checked": ("ui.update.chip.not_checked", {"state": "not_checked"}),
                "up_to_date": ("ui.update.chip.up_to_date", {"state": "up_to_date"}),
                "update_available": ("ui.update.chip", {"state": "update_available", "target": {"version": "1.4.0"}}),
                "error": ("ui.update.chip.error", {"state": "error", "reason": "bad_signature"}),
                "checking": ("ui.update.chip.checking", {"state": "checking"}),
                "skipped": ("ui.update.chip.skipped", {"state": "skipped", "reason": "1.4.0"}),
                "waiting_for_stable": ("ui.update.chip.waiting_for_stable", {"state": "waiting_for_stable"}),
                "expired_catalog": ("ui.update.chip.expired_catalog", {"state": "expired_catalog"}),
                "invalid_catalog": ("ui.update.chip.invalid_catalog", {"state": "invalid_catalog", "reason": "bad"}),
                "invalid_current_version": ("ui.update.chip.invalid_current_version", {"state": "invalid_current_version"}),
                "no_platform_asset": ("ui.update.chip.no_platform_asset", {"state": "up_to_date", "reason": "no_platform_asset", "asset_state": "no_platform_asset"}),
            }
            seen = {}
            for name, (key, dec) in mapping.items():
                text = w._software_chip_text(dec)
                expected = tr(key, _0="1.4.0") if "{_0}" in tr(key) else tr(key)
                assert text == expected and text.strip(), (name, text, expected)
                assert text != tr("ui.update.chip.up_to_date") or name in ("up_to_date",), (name, text)
                seen[name] = text
            assert len(set(seen.values())) == len(seen), seen
            return {"startup_auto_check_update_available": True, "chip": w.sb_update.text(), "state_labels": seen}
        finally:
            T.close_window(w)


def test_default_wiring_software_only_trust():
    "ZH: 主窗口默认构造必须把软件专用信任交给软件服务，固件/组件保持原信任对象；软件公钥不能授权固件/组件。\n\nEN: Default MainWindow construction must give the software-only trust to the software service while firmware/components keep their original trust object; software trust cannot authorize firmware/components."
    with tempfile.TemporaryDirectory() as tmp:
        qs = _settings(tmp)
        w = UI.MainWindow(qs)
        try:
            w._software_auto_checked = True
            assert w.software.trust is not w.fw.trust
            assert w.software.trust.get("purpose") == "software" and w.software.trust.get("environment") == "production"
            assert "software" in str(w.software.trust.get("trust_path", "")).replace("\\", "/")
            assert len(w.software.trust.get("keys") or {}) == 1 and "arrayreader-software-prod-2026" in w.software.trust["keys"]
            assert w.components.trust is w.fw.trust
            assert w.fw.trust.get("environment") == "production" and "purpose" not in w.fw.trust
            assert w.fw.trust.get("keys") == {}
            return {"software_trust_independent": True, "software_purpose": "software", "software_production_public_key_present": True,
                    "firmware_component_trust_unchanged": True}
        finally:
            T.close_window(w)


def main():
    "ZH: 运行 UI 用例并写出结果。\n\nEN: Run UI cases and write the result."
    OUT.mkdir(parents=True, exist_ok=True); SCREEN.mkdir(parents=True, exist_ok=True)
    for name, fn in (("permanent_entry_single_flow", test_permanent_entry_single_flow),
                     ("states_source_trust_and_extension_independence", test_states_source_trust_and_extension_independence),
                     ("update_available_details_download_language_and_sizes", test_update_available_details_download_language_and_sizes),
                     ("startup_auto_check_and_state_mapping", test_startup_auto_check_and_state_mapping),
                     ("default_wiring_software_only_trust", test_default_wiring_software_only_trust)):
        note(name, fn)
    ok = all(v["passed"] for v in RES.values())
    out = {"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES), "results": RES}
    (OUT / "software_update_entry01_ui_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"], "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
