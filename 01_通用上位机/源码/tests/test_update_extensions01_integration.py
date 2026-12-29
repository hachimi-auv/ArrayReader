"""ZH: 更新扩展01 UI 与集成测试：软件更新对话框/状态栏、扩展中心、签名组件目录发现与安装、采集锁、录制快照、内置清单与打包校验。
EN: Update/Extensions 01 UI and integration tests: software dialog/status chip, extensions centre, signed component catalog discovery/install, capture locks, recording snapshot, manifest/packaging validation.

运行：python -B tests/test_update_extensions01_integration.py（离屏 Qt，仅本地模拟资产）。
"""
from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import time
import traceback
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
sys.path.insert(0, str(SRC)); sys.path.insert(0, str(HERE)); sys.path.insert(0, str(SRC / "tools"))
OUT = ROOT / "08_验证" / "待复验" / "更新扩展01" / "host" / "evidence"

from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QSettings

from arrayreader import components as C
from arrayreader import firmware as F
from arrayreader import software_update as S
from arrayreader import simulator as simmod
from arrayreader.builtin_catalog import load_builtin
from arrayreader.builtin_packaging import manifest_datas
from arrayreader.firmware_service import FirmwareService
from arrayreader.i18n import tr
from arrayreader.ui import mainwindow as UI
from arrayreader.version import APP_VERSION
import test_update_extensions01_components as CT

APP = QApplication.instance() or QApplication([])
PINFO = S.default_platform_info()
ASSET_BYTES = b"simulated software asset; not an executable installer"
RES = {}


def run(name, fn):
    try:
        RES[name] = {"passed": True, "detail": fn() or ""}
    except Exception as exc:
        RES[name] = {"passed": False, "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()}


def pump(cond=lambda: False, timeout=4.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        APP.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    APP.processEvents()
    return bool(cond())


def make_window(tmp, software=None, manager=None):
    settings = QSettings(str(Path(tmp) / "settings.ini"), QSettings.IniFormat)
    if software is None:
        software = S.SoftwareUpdateService(settings, Path(tmp) / "swcache", trust=CT.TRUST)
    if manager is None:
        manager = C.ComponentManager(Path(tmp) / "component_data", trust=CT.TRUST)
    fw = FirmwareService(Path(tmp) / "fwcache")
    w = UI.MainWindow(settings, firmware_service=fw, software_service=software, components_manager=manager)
    w._cache_root = Path(tmp) / "cache"
    w._ext_catalog_cache = C.ComponentCatalogCache(w._cache_root / "component_catalog", trust=CT.TRUST)
    w.resize(1366, 768)
    w.show()
    APP.processEvents()
    return w, settings, software, manager


def close_window(w):
    try:
        w._closed = True
        w.timer.stop()
        for key, cid in list(w._locked_boards.items()):
            w.components.release_lock(cid, key)
        w._locked_boards.clear()
        w.hide()
        w.engine.shutdown()
        APP.processEvents()
    except Exception:
        pass


def sw_item(version, channel="stable", data=ASSET_BYTES):
    fn = "ArrayReader-%s-win-x64.bin" % version
    asset = {"filename": fn, "url": "assets/" + fn, "bytes": len(data),
             "sha256": hashlib.sha256(data).hexdigest(), "format": "simulated-bin",
             "os": PINFO["os"], "arch": PINFO["arch"], "install_form": PINFO["install_form"],
             "min_os": "1.0", "protocol_range": "1.0-1.0"}
    return {"id": "software-test-%s-%s" % (channel, version), "version": version, "channel": channel,
            "status": "published", "notes": {"zh-CN": "测试变更说明 " + version, "en-US": "Test release notes " + version},
            "assets": [asset]}


def sw_env(channel, items):
    doc = {"schema": 1, "kind": "software", "channel": channel, "sequence": 1,
           "issued_at": "2026-01-01T00:00:00Z", "expires_at": "2027-01-01T00:00:00Z",
           "items": items, "revoked": []}
    return F.make_envelope("catalog", "test", "test-key-1", doc, CT.KEY)


def test_software_dialog_chip_and_download():
    with tempfile.TemporaryDirectory() as tmp:
        calls = []
        stable_env = sw_env("stable", [sw_item("1.2.0", "stable")])
        beta_env = sw_env("beta", [sw_item("1.2.0", "stable"), sw_item("1.3.0-beta.2", "beta"), sw_item("1.3.0-beta.10", "beta")])

        def fetcher(url):
            calls.append(url)
            if url.endswith("stable.json"):
                return json.dumps(stable_env).encode("utf-8")
            if url.endswith("beta.json"):
                return json.dumps(beta_env).encode("utf-8")
            return ASSET_BYTES
        settings = QSettings(str(Path(tmp) / "settings.ini"), QSettings.IniFormat)
        svc = S.SoftwareUpdateService(settings, Path(tmp) / "swcache", host_version="1.1.0", trust=CT.TRUST, fetcher=fetcher, timeout=2.0)
        svc.configure(channel="stable", allow_network=False, source="https://updates.invalid/software/stable.json")
        w, settings, svc, mgr = make_window(tmp, software=svc)
        try:
            pump(timeout=0.3)
            assert calls == [], "auto-check without network consent made requests: " + str(calls)
            # 任务05：新装/未授权默认“仅手动”，不发起启动检查；服务保持未检查或网络关闭，不得出现自动请求。
            assert svc.error in ("", "no_network"), svc.error
            assert svc.decision().get("state") in ("not_checked", "network_disabled"), svc.decision()
            assert not w.sb_update.isHidden() and w.sb_update.text().strip(), w.sb_update.text()
            dlg = UI.SoftwareUpdatesDialog(w)
            dlg.show()
            pump(timeout=0.1)
            assert dlg._dec.get("state") == "network_disabled", dlg._dec
            assert dlg.source.text() == svc.source
            dlg.allow_net.setChecked(True)
            dlg.source.setText(svc.source)
            dlg._settings_changed()
            assert svc.allow_network is True
            dlg._check_now()
            assert svc.wait_check(3.0), "software check thread timeout"
            pump(timeout=0.15)
            dlg._refresh_state()
            d = svc.decision()
            assert d["state"] == "update_available" and d["target"]["version"] == "1.2.0", d
            assert len([u for u in calls if u.endswith(".json")]) == 1, calls
            assert "发现新版 1.2.0" in dlg.status.text() or "1.2.0" in dlg.detail.text(), dlg.status.text()
            notes = dlg.notes.toPlainText()
            assert "测试变更说明 1.2.0" in notes and "Test release notes 1.2.0" in notes
            assert "Windows" in dlg.detail.text() and "1.2.0" in dlg.detail.text()
            assert dlg.badge.isHidden() is True
            w.refresh()
            assert not w.sb_update.isHidden() and "1.2.0" in w.sb_update.text(), (w.sb_update.isHidden(), w.sb_update.text())
            dlg._skip()
            assert svc.decision()["state"] == "skipped" and svc.skip.get("stable") == "1.2.0"
            w._refresh_software_chip()
            assert not w.sb_update.isHidden() and "1.2.0" in w.sb_update.text(), w.sb_update.text()
            dlg._restore_skipped()
            assert svc.decision()["state"] == "update_available"
            dlg.channel.setCurrentIndex(1)
            dlg._check_now()
            assert svc.wait_check(3.0)
            pump(timeout=0.15)
            dlg._refresh_state()
            db = svc.decision()
            assert db["state"] == "update_available" and db["target"]["version"] == "1.3.0-beta.10", db
            assert not dlg.badge.isHidden() and "预发行" in dlg.badge.text(), dlg.badge.text()
            w.refresh()
            assert "1.3.0-beta.10" in w.sb_update.text(), w.sb_update.text()
            dlg.channel.setCurrentIndex(0)
            dlg._check_now()
            assert svc.wait_check(3.0)
            pump(timeout=0.15)
            dlg._refresh_state()
            dlg._start_download()
            assert pump(lambda: not dlg._download.get("running"), 5.0), "download thread timeout"
            pump(timeout=0.1)
            dlg._refresh_state()
            fn = "ArrayReader-1.2.0-win-x64.bin"
            out = w._cache_root / "software_downloads" / fn
            assert out.is_file() and out.read_bytes() == ASSET_BYTES, out
            assert not list(out.parent.glob("*.part-*"))
            assert not dlg.btn_open.isEnabled() is False or dlg.btn_open.isEnabled()
            assert "已下载并核验" in dlg.status.text(), dlg.status.text()
            assert dlg.status.text().find(str(out)) >= 0
            assert not dlg._download.get("running")
            dlg.allow_net.setChecked(False)
            dlg._settings_changed()
            assert svc.allow_network is False
            cached_dec = svc.decision()
            assert cached_dec.get("state") == "update_available" and cached_dec.get("cached") is True, cached_dec
            assert cached_dec.get("allow_network") is False and cached_dec["target"]["version"] == "1.2.0", cached_dec
            assert "显示缓存结果" in dlg.lbl_last.text() or "无缓存" not in dlg.lbl_last.text(), dlg.lbl_last.text()
            assert "从未" not in dlg.lbl_last.text(), dlg.lbl_last.text()
            w._refresh_software_chip()
            assert w.sb_update.text() == tr("ui.update.chip.network_disabled"), w.sb_update.text()
            assert dlg.status.text().startswith(tr("ui.update.state.no_network")) and tr("ui.update.cached") in dlg.status.text(), dlg.status.text()
            assert not dlg.btn_download.isEnabled(), "remote cached update must not be downloadable without consent"
            dlg.accept()
            dlg.deleteLater()
            return "no network → zero requests; manual check, chip, beta badge, skip/restore, verified download, cached offline state"
        finally:
            close_window(w)


def test_extensions_lifecycle_lock_snapshot_and_language():
    with tempfile.TemporaryDirectory() as tmp:
        w, settings, svc, mgr = make_window(tmp)
        try:
            vb = simmod.make_l1(roles=(1,))
            w.engine.add_simulator(vb)
            assert pump(lambda: bool(w.engine.boards), 4.0)
            b = list(w.engine.boards.values())[0]
            assert pump(lambda: b.info is not None, 4.0), "sim L1 INFO missing"
            w.selected_key = b.key
            w._set_page(UI.PAGE_EXTENSIONS)
            pump(timeout=0.05)
            builtin_rows = [r for r in w._ext_entries if r["kind"] == "builtin"]
            assert {r["board_id"] for r in builtin_rows} == {"L1", "SIM"}, [r["board_id"] for r in builtin_rows]
            l1row = [r for r in builtin_rows if r["board_id"] == "L1"][0]
            w._ext_show_entry(l1row)
            assert "已内置" in w.ext_detail_title.text()
            assert not w.ext_action_uninstall.isEnabled() and not w.ext_action_toggle.isEnabled()
            assert not w.ext_action_restore.isEnabled() and not w.ext_action_install.isEnabled()
            w.ext_search.setText("L1")
            pump(timeout=0.05)
            assert w._ext_entries and all("L1" in str(r["board_id"]) for r in w._ext_entries), [r["board_id"] for r in w._ext_entries]
            w.ext_search.setText("")
            pump(timeout=0.05)
            archive1 = CT.build_arboard(board=CT.l1_board(), profiles=[CT.l1_profile(CT.l1_board())], package_id="L1-ext", version="1.1.0")
            p1 = Path(tmp) / "L1-ext-1.1.0.arboard"; p1.write_bytes(archive1)
            assert w._import_component_path(str(p1))
            assert "已安装" in w.ext_status_label.text() and "1.1.0" in w.ext_status_label.text(), w.ext_status_label.text()
            res = w._resolve_device(b)
            assert res["ok"] and res["source"] == "external" and res["version"] == "1.1.0", res
            dd = w._device_dict(b)
            assert dd["component_source"] == "external" and dd["component_version"] == "1.1.0" and dd["board_id"] == "L1"
            snap = w._component_snapshot_for_board(b)
            assert snap["source"] == "external" and snap["component_version"] == "1.1.0"
            assert snap["profile_id"] == "L1-12-ext" and snap["scheme_id"] == "ctia_adc" and snap["map_id"] == 1
            assert snap["board_digest"] and snap["profile_digest"] and snap["scheme_digest"]
            ext_rows = [r for r in w._ext_entries if r["kind"] == "external" and r["board_id"] == "L1"]
            assert ext_rows and ext_rows[0]["version"] == "1.1.0" and ext_rows[0]["source"] == "外部"
            # ZH: 开始采集与录盘，锁定外部组件并核对快照写入录制清单。 EN: Start capture/recording, lock the external component and verify the snapshot in the recording manifest.
            w._main_action()
            assert pump(lambda: b.session is not None and b.session.active, 5.0), (b.state, b.last_error)
            w.refresh()
            assert w._locked_boards.get(b.key) == "L1@V1-mini", w._locked_boards
            assert mgr.is_locked("L1")
            w._toggle_record()
            assert pump(lambda: b.recorder is not None, 3.0)
            pump(timeout=0.35)
            rec_dir = b.recording_dir
            w._toggle_record()
            assert pump(lambda: b.recorder is None, 3.0)
            manifest = json.loads((Path(rec_dir) / "manifest.json").read_text(encoding="utf-8"))
            comp = manifest.get("components") or {}
            assert comp.get("available") and comp.get("source") == "external", comp
            assert comp.get("board_id") == "L1" and comp.get("component_version") == "1.1.0", comp
            assert comp.get("profile_id") == "L1-12-ext" and comp.get("scheme_id") == "ctia_adc" and comp.get("map_id") == 1, comp
            assert manifest.get("board", {}).get("board_id") == "L1", manifest.get("board")
            assert (Path(rec_dir) / "index.jsonl").is_file()
            # ZH: 锁定期间 UI 拒绝禁用，只暂存新版本。 EN: While locked the UI refuses disabling and only stages the new version.
            w._refresh_extensions()
            ext_rows = [r for r in w._ext_entries if r["kind"] == "external" and r["board_id"] == "L1"]
            w._ext_show_entry(ext_rows[0])
            assert not w._ext_action_simple("toggle")
            assert "锁定" in w.ext_status_label.text(), w.ext_status_label.text()
            assert mgr.registry["components"]["L1@V1-mini"]["enabled"] is True
            archive2 = CT.build_arboard(board=CT.l1_board(), profiles=[CT.l1_profile(CT.l1_board())], package_id="L1-ext", version="1.2.0")
            p2 = Path(tmp) / "L1-ext-1.2.0.arboard"; p2.write_bytes(archive2)
            assert w._import_component_path(str(p2))
            assert "已暂存" in w.ext_status_label.text(), w.ext_status_label.text()
            assert mgr.registry["components"]["L1@V1-mini"]["current"]["version"] == "1.1.0"
            assert mgr.registry["components"]["L1@V1-mini"]["pending"]["version"] == "1.2.0"
            assert w._resolve_device(b)["version"] == "1.1.0"
            w._main_action()
            assert pump(lambda: b.session is None or not b.session.active, 5.0), b.state
            w.refresh()
            assert pump(lambda: not mgr.is_locked("L1"), 2.0), mgr.lock_state()
            assert w._resolve_device(b)["version"] == "1.1.0", "locked update must not auto-activate"
            w._refresh_extensions()
            ext_rows = [r for r in w._ext_entries if r["kind"] == "external" and r["board_id"] == "L1"]
            w._ext_show_entry(ext_rows[0])
            assert w.ext_action_commit.isEnabled(), w.ext_action_commit.text()
            assert w._ext_action_simple("commit")
            assert mgr.registry["components"]["L1@V1-mini"]["current"]["version"] == "1.2.0"
            assert w._resolve_device(b)["version"] == "1.2.0"
            w._refresh_extensions()
            ext_rows = [r for r in w._ext_entries if r["kind"] == "external" and r["board_id"] == "L1"]
            w._ext_show_entry(ext_rows[0])
            assert w._ext_action_simple("restore")
            assert w._resolve_device(b)["source"] == "builtin"
            assert mgr.registry["components"]["L1@V1-mini"]["enabled"] is False
            w._refresh_extensions()
            ext_rows = [r for r in w._ext_entries if r["kind"] == "external" and r["board_id"] == "L1"]
            w._ext_show_entry(ext_rows[0])
            assert w._ext_action_simple("toggle")
            assert w._resolve_device(b)["source"] == "external"
            w._refresh_extensions()
            ext_rows = [r for r in w._ext_entries if r["kind"] == "external" and r["board_id"] == "L1"]
            w._ext_show_entry(ext_rows[0])
            assert w._ext_action_simple("rollback")
            assert w._resolve_device(b)["version"] == "1.1.0"
            w._refresh_extensions()
            ext_rows = [r for r in w._ext_entries if r["kind"] == "external" and r["board_id"] == "L1"]
            w._ext_show_entry(ext_rows[0])
            assert w._ext_action_simple("uninstall")
            assert w._resolve_device(b)["source"] == "builtin"
            assert not any(r["kind"] == "external" and r["board_id"] == "L1" for r in w._ext_entries)
            l1row = [r for r in w._ext_entries if r["kind"] == "builtin" and r["board_id"] == "L1"][0]
            w._ext_show_entry(l1row)
            assert not w.ext_action_uninstall.isEnabled()
            # ZH: 语言实时切换时扩展页静态文案与条目同步更新。 EN: Live language switch updates extensions static text and rows.
            assert w.set_language("en-US", persist=False)
            pump(timeout=0.1)
            assert w.ext_filter.itemText(0) == "All", w.ext_filter.itemText(0)
            assert w.ext_check_btn.text() == "Check component catalog", w.ext_check_btn.text()
            w._set_page(UI.PAGE_EXTENSIONS)
            assert w.page_title.text() == "Extensions", w.page_title.text()
            assert w.set_language("zh-CN", persist=False)
            pump(timeout=0.1)
            assert w.ext_filter.itemText(0) == "全部"
            assert w.page_title.text() == "扩展"
            return "builtin list/no uninstall; external install/snapshot/lock/staging/commit/restore/enable/rollback/uninstall; live language switch"
        finally:
            close_window(w)


def test_component_catalog_discovery_and_install():
    with tempfile.TemporaryDirectory() as tmp:
        w, settings, svc, mgr = make_window(tmp)
        try:
            dist = Path(tmp) / "dist"; (dist / "boards").mkdir(parents=True)
            archive = CT.build_arboard(version="1.3.0", compatibility={"host_min": "1.0.0", "host_max": "1.99.0", "protocol_range": ["1.0", "1.0"], "firmware_min": "1.0.0", "firmware_max": "1.99.0"})
            fn = "TST-ext-1.3.0.arboard"
            (dist / "boards" / fn).write_bytes(archive)
            item = {"id": "TST-ext", "version": "1.3.0", "channel": "stable", "status": "published",
                    "notes": {"zh-CN": "新板测试包", "en-US": "New board test package"},
                    "board_id": "TST", "board_revision": "V1", "board_model": 4242,
                    "host_min": "1.0.0", "host_max": "1.99.0", "protocol_range": ["1.0", "1.0"],
                    "firmware_min": "1.0.0", "firmware_max": "1.99.0", "map_ids": [77],
                    "scheme_id": "ctia_adc", "scheme_version": 1,
                    "assets": [{"filename": fn, "url": fn, "bytes": len(archive),
                                "sha256": hashlib.sha256(archive).hexdigest(), "format": "arboard",
                                "os": PINFO["os"], "arch": PINFO["arch"], "install_form": PINFO["install_form"]}]}
            doc = {"schema": 1, "kind": "board_catalog", "channel": "stable", "sequence": 1,
                   "issued_at": "2026-01-01T00:00:00Z", "expires_at": "2027-01-01T00:00:00Z",
                   "items": [item], "revoked": []}
            env = F.make_envelope("catalog", "test", "test-key-1", doc, CT.KEY)
            cat_path = dist / "boards" / "catalog.json"
            cat_path.write_text(json.dumps(env, ensure_ascii=False), encoding="utf-8")
            # ZH: 先验证目录校验器正反例，再通过真实 UI 查询与安装。 EN: Check catalog validator examples first, then query/install through the real UI.
            bad = dict(doc, package_type="wrong")
            try:
                C.validate_component_catalog(doc)
                C.validate_component_catalog(dict(doc, kind="firmware"))
                raise AssertionError("bad kind accepted")
            except C.ComponentError as exc:
                assert exc.code == "bad_kind", exc.code
            bad_item = dict(item, assets=[dict(item["assets"][0], filename="TST-ext-1.4.0.arboard")])
            try:
                C.validate_component_catalog(dict(doc, items=[bad_item]))
                raise AssertionError("asset version conflict accepted")
            except C.ComponentError as exc:
                assert exc.code == "tag_conflict", exc.code
            w._set_page(UI.PAGE_EXTENSIONS)
            w.ext_source_edit.setText(str(cat_path))
            w._check_component_catalog()
            assert pump(lambda: not w._ext_catalog_loading, 4.0), "component catalog thread timeout"
            pump(timeout=0.25)
            assert len(w._ext_catalog_items) == 1, (w._ext_catalog_error, w._ext_catalog_items)
            assert "组件目录：1 项" in w.ext_status_label.text(), w.ext_status_label.text()
            w._refresh_extensions(True)
            cat_rows = [r for r in w._ext_entries if r["kind"] == "catalog"]
            assert cat_rows and cat_rows[0]["version"] == "1.3.0" and cat_rows[0]["compatible"], cat_rows
            fake = SimpleNamespace(key="fake:TST", model=4242, source="serial", info_serial=1,
                                   info=SimpleNamespace(model=4242, hw_revision="V1", rows=4, cols=4, map_id=77, minor=0, app_version="1.2.0"))
            w.engine.boards[fake.key] = fake
            try:
                w._refresh_discovery_link()
                assert not w.ext_discovery.isHidden() and "候选" in w.ext_discovery.text(), w.ext_discovery.text()
                assert w._device_catalog_match() == []  # ZH: 目录未提供几何/仿真证据，不能确认。 EN: Catalog lacks geometry/simulation evidence, so it cannot be confirmed.
                offers = w._device_catalog_offers()
                assert len(offers) == 1 and offers[0][1]["id"] == "TST-ext" and offers[0][2] == "candidate"
            finally:
                w.engine.boards.pop(fake.key, None)
            assert w._ext_select_catalog_item(item)
            assert w.ext_action_install.isEnabled()
            w._ext_action_install()
            assert pump(lambda: not w._ext_install_state.get("running"), 6.0), "component install thread timeout"
            pump(timeout=0.3)
            assert "已安装" in w.ext_status_label.text() and "TST 1.3.0" in w.ext_status_label.text(), w.ext_status_label.text()
            assert mgr.registry["components"]["TST@V1"]["current"]["version"] == "1.3.0"
            assert mgr.resolve_board(4242, "V1", source="serial", map_id=77, rows=4, cols=4, protocol_minor=0, app_version="1.2.0")["ok"]
            assert any(r["kind"] == "external" and r["board_id"] == "TST" for r in w._ext_entries)
            # ZH: 目录无匹配时不显示设备旁提示，但仍保留重新检查/离线导入/兼容说明。 EN: No catalog match hides the device hint but keeps re-check/offline import/compatibility notes.
            w._ext_catalog_items = [dict(item, id="other-ext", board_model=9999)]
            w.engine.boards[fake.key] = fake
            try:
                w._refresh_discovery_link()
                assert w.ext_discovery.isHidden()
                assert w._device_catalog_match() == []
            finally:
                w.engine.boards.pop(fake.key, None)
            w._ext_catalog_items = [item]
            w.ext_source_edit.setText("https://catalog.invalid/boards/catalog.json")
            w.software.configure(allow_network=False)
            w._check_component_catalog()
            assert w._ext_catalog_error == "no_network"
            assert "失败" in w.ext_status_label.text(), w.ext_status_label.text()
            return "signed catalog validated/queried; discovery hint; catalog install via verified download; no-match/no-network states"
        finally:
            close_window(w)


def test_builtin_manifest_packaging_and_validator():
    builtin = load_builtin()
    assert builtin.errors == [], builtin.errors
    assert len(builtin.boards) == 3 and len(builtin.schemes) == 2 and len(builtin.profiles) == 4, (len(builtin.boards), len(builtin.schemes), len(builtin.profiles))
    assert len(builtin.demos) == 4 and "matrix_306.bin" in builtin.demos, builtin.demos
    assert len(builtin.help_ids) == 10 and builtin.validate_coverage() == []
    l1 = builtin.boards[("L1", "V1-mini")]
    assert l1["_support"] == "official" and l1["status"] == "design" and l1["protocol"] == "1.0"
    assert builtin.boards[("SIM", "virtual")]["_support"] == "simulation" and builtin.boards[("SIM", "large")]["_support"] == "simulation"
    snap = builtin.snapshot_for_board("L1", "V1-mini")
    assert snap["profile_id"] == "L1-12" and snap["scheme_id"] == "ctia_adc" and snap["map_id"] == 1 and snap["board_digest"]
    sim24 = builtin.profile_for("SIM", "virtual")
    assert sim24["id"] == "SIM-32"
    datas = manifest_datas(SRC, ROOT)
    dests = {d + "|" + Path(p).name: p for p, d in datas}
    for key in ("resources|builtin_manifest.json", "resources/boards/L1/V1-mini|board.json",
                "resources/boards/SIM|virtual.json", "resources/boards/SIM|large.json",
                "resources/schemes|ctia_adc.json", "resources/profiles|L1-12.json",
                "resources/examples|dialogue.bin", "resources/examples|matrix_306.bin",
                "resources/examples/profiles|24x40.json", "resources/manual|帮助索引.json",
                "resources/manual/en-US|software.md", "resources/manual|01_软件使用说明.md"):
        assert key in dests and Path(dests[key]).is_file(), key
    assert len(datas) == len(set((d, Path(p).name) for p, d in datas)), "duplicate packaging destination"
    # ZH: 新正式板只需登记清单即可进入资源列表；缺失或非法支持分类会报错。 EN: A new official board entered in the manifest is packaged; missing files or invalid support categories fail.
    with tempfile.TemporaryDirectory() as tmp:
        fake_src = Path(tmp) / "src"; fake_root = Path(tmp) / "root"
        (fake_src / "arrayreader").mkdir(parents=True)
        man = {"schema": 1, "boards": [{"path": "N1/V2/board.json", "support": "official"}],
               "schemes": ["ctia_adc.json"], "profiles": ["N1-8.json"], "demos": [], "help_ids": ["h1"]}
        (fake_src / "arrayreader" / "builtin_manifest.json").write_text(json.dumps(man), encoding="utf-8")
        (fake_root / "03_板卡" / "N1" / "V2").mkdir(parents=True)
        (fake_root / "03_板卡" / "N1" / "V2" / "board.json").write_text(json.dumps({"board_id": "N1", "revision": "V2"}), encoding="utf-8")
        (fake_root / "04_读出方案").mkdir(parents=True); (fake_root / "04_读出方案" / "ctia_adc.json").write_text("{}", encoding="utf-8")
        (fake_root / "05_配置组合").mkdir(parents=True); (fake_root / "05_配置组合" / "N1-8.json").write_text("{}", encoding="utf-8")
        (fake_root / "02_通信与协议" / "examples").mkdir(parents=True)
        (fake_root / "10_用户手册" / "en-US").mkdir(parents=True)
        (fake_root / "10_用户手册" / "zh.md").write_text("# 中文", encoding="utf-8")
        (fake_root / "10_用户手册" / "en-US" / "en.md").write_text("# English", encoding="utf-8")
        idx = {"schema": 1, "entries": [{"id": "h1", "i18n": {"zh-CN": {"file": "zh.md", "title": "帮助"}, "en-US": {"file": "en-US/en.md", "title": "Help"}}}]}
        (fake_root / "10_用户手册" / "帮助索引.json").write_text(json.dumps(idx, ensure_ascii=False), encoding="utf-8")
        picked = manifest_datas(fake_src, fake_root)
        keys = {d + "|" + Path(p).name for p, d in picked}
        assert "resources/boards/N1/V2|board.json" in keys and "resources/manual/en-US|en.md" in keys, keys
        (fake_root / "03_板卡" / "N1" / "V2" / "board.json").unlink()
        try:
            manifest_datas(fake_src, fake_root)
            raise AssertionError("missing registered board accepted")
        except FileNotFoundError:
            pass
        (fake_root / "03_板卡" / "N1" / "V2" / "board.json").write_text("{}", encoding="utf-8")
        man["boards"] = [{"path": "N1/V2/board.json", "support": "template"}]
        (fake_src / "arrayreader" / "builtin_manifest.json").write_text(json.dumps(man), encoding="utf-8")
        try:
            manifest_datas(fake_src, fake_root)
            raise AssertionError("template support category accepted")
        except ValueError:
            pass
    # ZH: 候选输入校验在当前仓库资源上通过，缺板卡/清单/帮助页时应失败。 EN: Candidate validation passes on real resources and fails when a board/manifest/help page is removed.
    import test_bilingual03_validator as VF
    import validate_build_input as VB
    with tempfile.TemporaryDirectory() as tmp:
        cand = VF.make_candidate(Path(tmp) / "cand")
        rr = VB.validate_resources(cand)
        assert rr["resource_ok"], rr["errors"]
        for key in ("builtin_manifest_schema", "builtin_manifest_files", "builtin_manifest_help_ids",
                    "builtin_manifest_official_l1", "builtin_manifest_sim_tagged"):
            assert rr["resource_checks"].get(key) is True, (key, rr["resource_checks"].get(key))
        res = cand / "_internal" / "resources"
        bp = res / "boards" / "L1" / "V1-mini" / "board.json"
        orig = bp.read_bytes(); bp.unlink()
        rr2 = VB.validate_resources(cand)
        assert not rr2["resource_ok"] and rr2["resource_checks"]["builtin_manifest_files"] is False
        assert any("builtin manifest resources missing" in e for e in rr2["errors"]), rr2["errors"]
        bp.write_bytes(orig)
        mp = res / "builtin_manifest.json"; origm = mp.read_bytes(); mp.unlink()
        rr3 = VB.validate_resources(cand)
        assert not rr3["resource_ok"] and rr3["resource_checks"]["builtin_manifest_schema"] is False
        mp.write_bytes(origm)
        assert VB.validate_resources(cand)["resource_ok"]
    return {"boards": len(builtin.boards), "datas": len(datas), "validator": "pass + missing board/manifest rejected"}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    tests = [("software_dialog_chip_and_download", test_software_dialog_chip_and_download),
             ("extensions_lifecycle_lock_snapshot_and_language", test_extensions_lifecycle_lock_snapshot_and_language),
             ("component_catalog_discovery_and_install", test_component_catalog_discovery_and_install),
             ("builtin_manifest_packaging_and_validator", test_builtin_manifest_packaging_and_validator)]
    for name, fn in tests:
        run(name, fn)
    ok = all(v["passed"] for v in RES.values())
    out = {"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES), "results": RES}
    (OUT / "integration_test_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"],
                      "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
