"""ZH: 更新扩展02 UI 返修回归：A01/A02 导航/选择态/命令面板/设备树，A03 设置隔离与延迟取消，A04 缓存界面，A05 4242 权限同步，A06 目录状态与错配，A07 多修订，A08 平台状态。
EN: Update/Extensions 02 UI rework regression: A01/A02 navigation, unique selection, palette and tree; A03 settings isolation and late-result cancellation; A04 cache UI; A05 4242 permission sync; A06 catalog states/mismatch; A07 multiple revisions; A08 platform states.

Run: python -B tests/test_update_extensions02_ui.py (offscreen Qt, local simulated assets only).
"""
from __future__ import annotations

import copy, hashlib, json, sys, tempfile, threading, time, traceback, uuid
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
sys.path.insert(0, str(SRC)); sys.path.insert(0, str(HERE))
OUT = ROOT / "08_验证" / "待复验" / "更新扩展02" / "host" / "evidence"

from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog

from arrayreader import components as C
from arrayreader import firmware as F
from arrayreader import simulator as simmod
from arrayreader import software_update as S
from arrayreader.firmware_service import FirmwareService
from arrayreader.i18n import tr
from arrayreader.ui import mainwindow as UI
import test_update_extensions01_components as CT
import test_update_extensions01_integration as T

APP = T.APP
FIX = ROOT / "08_验证" / "待复验" / "更新扩展01" / "github" / "fixtures"
C_TRUST = F.load_trust(FIX / "trust" / "test_trust.json")
COMPAT = {"host_min": "1.0.0", "host_max": "1.99.0", "protocol_range": ["1.0", "1.0"],
          "firmware_min": "1.0.0", "firmware_max": "1.99.0"}
RES = {}


def note(name, fn):
    try:
        RES[name] = {"passed": True, "detail": fn() or ""}
    except Exception as exc:
        RES[name] = {"passed": False, "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()}


def make_win(tmp, *, trust=None, settings=None):
    root = Path(tmp)
    root.mkdir(parents=True, exist_ok=True)
    tr_ = trust if trust is not None else CT.TRUST
    qs = settings or QSettings(str(root / "settings.ini"), QSettings.IniFormat)
    svc = S.SoftwareUpdateService(qs, root / "swcache", trust=tr_)
    mgr = C.ComponentManager(root / "components", trust=tr_)
    fw = FirmwareService(root / "fwcache")
    w = UI.MainWindow(qs, firmware_service=fw, software_service=svc, components_manager=mgr)
    w._cache_root = root / "cache"
    w._ext_catalog_cache = C.ComponentCatalogCache(w._cache_root / "component_catalog", trust=mgr.trust)
    w.resize(1366, 768)
    w.show()
    APP.processEvents()
    return w, qs, svc, mgr


def save_settings(qs):
    qs.sync()
    return {k: qs.value(k) for k in qs.allKeys()}


def changed(before, after, prefix):
    return {k: (before.get(k), after.get(k)) for k in sorted(set(before) | set(after))
            if k.startswith(prefix) and before.get(k) != after.get(k)}


def make_package(root, board, version, *, package_id="TST-ext", archive_version=None, archive_name=None,
                 item_version=None, channel="stable", item_extra=None, asset_extra=None):
    # ZH: 进程内临时密钥签名的 .arboard 与对应目录项，仅用于本地测试。 EN: In-process test-key .arboard plus matching catalog item for local tests only.
    root = Path(root); root.mkdir(parents=True, exist_ok=True)
    av = archive_version or version
    iv = item_version or version
    archive = CT.build_arboard(board=board, profiles=[CT.default_profile(board)], package_id=package_id,
                               version=av, channel=channel, compatibility=dict(COMPAT))
    fn = archive_name or ("%s-%s.arboard" % (package_id, iv))
    ap = root / fn
    ap.write_bytes(archive)
    item = {"id": package_id, "version": iv, "channel": channel, "status": "published",
            "notes": {"zh-CN": "测试组件说明", "en-US": "Test component notes"},
            "board_id": board["board_id"], "board_revision": board["revision"], "board_model": board["model"],
            "host_min": COMPAT["host_min"], "host_max": COMPAT["host_max"],
            "protocol_range": list(COMPAT["protocol_range"]),
            "firmware_min": COMPAT["firmware_min"], "firmware_max": COMPAT["firmware_max"],
            "map_ids": list(board["map_ids"]), "scheme_id": board["schemes"][0], "scheme_version": 1,
            "assets": [{"filename": fn, "url": fn, "bytes": len(archive),
                        "sha256": hashlib.sha256(archive).hexdigest(), "format": "arboard",
                        "os": T.PINFO["os"], "arch": T.PINFO["arch"], "install_form": T.PINFO["install_form"]}]}
    if item_extra:
        item.update(item_extra)
    if asset_extra:
        item["assets"][0].update(asset_extra)
    return item, ap


def write_catalog(root, items, *, name="catalog.json", doc_extra=None, sign=True):
    root = Path(root); root.mkdir(parents=True, exist_ok=True)
    doc = {"schema": 1, "kind": "board_catalog", "channel": "stable", "sequence": 1,
           "issued_at": "2026-01-01T00:00:00Z", "expires_at": "2027-01-01T00:00:00Z",
           "items": list(items), "revoked": []}
    if doc_extra:
        doc.update(doc_extra)
    env = F.make_envelope("catalog", "test", "test-key-1", doc, CT.KEY) if sign else doc
    p = root / name
    p.write_text(json.dumps(env, ensure_ascii=False), encoding="utf-8")
    return p, doc, env


def own_catalog_tree(root, *, board=None, version="1.3.0", **kw):
    board = board or CT.default_board()
    item, ap = make_package(root, board, version, **kw)
    cat, doc, env = write_catalog(root, [item])
    return cat, item, doc, env, ap


def goto_extensions(w):
    QTest.mouseClick(w.rail_extensions, Qt.LeftButton)
    T.pump(timeout=0.12)


def click_catalog_check(w, expect_ok=True, timeout=4.0):
    QTest.mouseClick(w.ext_check_btn, Qt.LeftButton)
    assert T.pump(lambda: not w._ext_catalog_loading, timeout), "component catalog thread timeout"
    T.pump(timeout=0.25)
    if expect_ok:
        assert w._ext_catalog_error == "", (w._ext_catalog_error, w.ext_status_label.text())
    return w._ext_catalog_items


def select_ext_row(w, pred):
    w._refresh_extensions()
    T.pump(timeout=0.05)
    idx = None
    for i, r in enumerate(w._ext_entries):
        if pred(r):
            idx = i
            break
    assert idx is not None, [(r.get("kind"), r.get("board_id"), r.get("revision"), r.get("version")) for r in w._ext_entries]
    item = w.ext_tree.topLevelItem(idx)
    assert item is not None
    w.ext_tree.scrollToItem(item)
    T.pump(timeout=0.05)
    rect = w.ext_tree.visualItemRect(item)
    QTest.mouseClick(w.ext_tree.viewport(), Qt.LeftButton, Qt.NoModifier, rect.center())
    T.pump(timeout=0.08)
    assert w._ext_current is not None, w.ext_status_label.text()
    return w._ext_current


def click_ext_action(w, pred, attr):
    row = select_ext_row(w, pred)
    btn = getattr(w, attr)
    assert btn.isVisible() and btn.isEnabled(), (attr, row, btn.toolTip(), w.ext_status_label.text())
    QTest.mouseClick(btn, Qt.LeftButton)
    T.pump(timeout=0.15)
    return row


def wait_install(w, timeout=6.0):
    assert T.pump(lambda: not w._ext_install_state.get("running"), timeout), (w._ext_install_state, w.ext_status_label.text())
    T.pump(timeout=0.35)


def rail_click_assert(w, i, phase, rows, *, sleep=70):
    btns = w.rail_buttons + [w.rail_extensions]
    btn = btns[i]
    before = w.page
    assert btn.isEnabled() and btn.isVisible(), (phase, i, btn.isEnabled(), btn.isVisible())
    QTest.mouseClick(btn, Qt.LeftButton)
    immediate = w.stack.currentIndex()
    QTest.qWait(sleep)
    final = w.stack.currentIndex()
    checked = [j for j, b in enumerate(btns) if b.isChecked()]
    title = w.page_title.text()
    assert immediate == i and final == i, (phase, i, before, immediate, final)
    assert type(w.page) is int, (phase, i, type(w.page))
    assert checked == [i], (phase, i, checked)
    assert title == UI.PAGE_TITLES[i], (phase, i, title, UI.PAGE_TITLES[i])
    rows.append({"phase": phase, "page": i, "title": title, "checked": checked,
                 "immediate": immediate, "after_ms": final, "title_ok": True})


def test_navigation_theme_language_replay_ui():
    w, qs, svc, mgr = make_win(tempfile.mkdtemp(prefix="upd02_nav_"))
    rows = []
    try:
        assert w.set_language("zh-CN", persist=False)
        T.pump(timeout=0.1)
        # ZH: 未连接 → 模拟空闲 → 采集中 → 回放；含中英与六主题。 EN: Offline -> simulated idle -> acquiring -> replay, in Chinese/English and six themes.
        for i in list(range(10)) + [2]:
            rail_click_assert(w, i, "offline-zh", rows)
        w.set_language("en-US", persist=False); T.pump(timeout=0.1); w.refresh()
        assert w.record_btn.toolTip() == tr("ui.controls.record.disabled.no_board")
        for i in list(range(10)) + [2]:
            rail_click_assert(w, i, "offline-en", rows)
        w.set_language("zh-CN", persist=False); T.pump(timeout=0.1)
        themes = [k for k in ("graphite", "paper", "lavender", "ocean", "contrast", "contrast-light") if k in w.themes]
        assert len(themes) == 6, themes
        for th in themes:
            w._apply_theme(th, persist=False); T.pump(timeout=0.06)
            rail_click_assert(w, UI.PAGE_EXTENSIONS, "theme-" + th, rows, sleep=45)
            rail_click_assert(w, UI.PAGE_TREND, "theme-" + th, rows, sleep=45)
        w._apply_theme("graphite", persist=False)
        # ZH: 模拟空闲（两块板）：通过高级显式预设添加；主入口只打开板卡中心。 EN: Simulation idle with two boards: add via explicit advanced presets; the primary entry only opens Boards.
        before_boards = len(w.engine.boards)
        QTest.mouseClick(w.btn_experience, Qt.LeftButton); T.pump(timeout=0.12)
        assert w.page == UI.PAGE_BOARDS and len(w.engine.boards) == before_boards
        w._add_sim_preset("l1_dual"); w._add_sim_preset("sim24")
        assert T.pump(lambda: len(w.engine.boards) >= 2 and all(b.info for b in w.engine.boards.values()), 4.0)
        w.refresh(); T.pump(timeout=0.1)
        for i in list(range(10)) + [2]:
            rail_click_assert(w, i, "simulation-idle-zh", rows)
        assert w.record_btn.isEnabled() is False
        assert w.record_btn.toolTip() == tr("ui.controls.record.disabled.no_session")
        # ZH: 采集中：所有导航必须保持当前会话对象。 EN: Acquiring: all navigation must preserve the active session object.
        w._set_page(1)
        w._main_action()
        assert T.pump(lambda: any(b.session is not None and b.session.active for b in w.engine.boards.values()), 4.0), "capture did not start"
        active_b = next(b for b in w.engine.boards.values() if b.session is not None and b.session.active)
        sess = active_b.session
        ports_before = dict(active_b.ports)
        for i in list(range(10)) + [2]:
            rail_click_assert(w, i, "acquiring-zh", rows)
            assert active_b.session is sess and sess.active and active_b.state == "capturing", (i, active_b.state)
            assert dict(active_b.ports) == ports_before
        # ZH: 用真实工具栏按钮录制，再回放生成的记录目录。 EN: Record through the actual toolbar button, then replay the resulting directory.
        w._select_board(active_b.key); w.refresh(); T.pump(timeout=0.1)
        assert w.record_btn.isEnabled(), w.record_btn.toolTip()
        QTest.mouseClick(w.record_btn, Qt.LeftButton)
        assert T.pump(lambda: active_b.recorder is not None, 4.0), "recorder did not start"
        T.pump(timeout=0.45)
        rec_dir = active_b.recording_dir
        QTest.mouseClick(w.record_btn, Qt.LeftButton)
        assert T.pump(lambda: active_b.recorder is None, 4.0), "recorder did not stop"
        w._select_board(active_b.key)
        w._main_action()
        assert T.pump(lambda: not (active_b.session and active_b.session.active), 4.0), active_b.state
        w.refresh(); T.pump(timeout=0.1)
        assert rec_dir and (Path(rec_dir) / "manifest.json").is_file()
        assert w._load_recording(str(rec_dir))
        T.pump(timeout=0.15); w.refresh()
        rec_loaded = w.recording
        assert rec_loaded is not None
        for i in list(range(10)) + [2]:
            rail_click_assert(w, i, "replay-zh", rows)
            assert w.recording is rec_loaded
        assert not w.record_btn.isEnabled() and w.record_btn.toolTip() == tr("ui.controls.record.disabled.replay")
        assert not w.dir_combo.isEnabled() and w.dir_combo.toolTip() == tr("ui.controls.dir.disabled.replay")
        w.set_language("en-US", persist=False); T.pump(timeout=0.12); w.refresh()
        assert w.record_btn.toolTip() == tr("ui.controls.record.disabled.replay")
        assert w.dir_combo.toolTip() == tr("ui.controls.dir.disabled.replay")
        for i in list(range(10)) + [2]:
            rail_click_assert(w, i, "replay-en", rows)
            assert w.recording is rec_loaded
        w.set_language("zh-CN", persist=False); T.pump(timeout=0.1)
        # ZH: 同时只打开一个命令面板，具体面板行为由专用测试覆盖。 EN: Only one CommandPalette at a time is exercised by the dedicated palette test.
        return {"click_count": len(rows), "themes": themes, "phases": sorted({r["phase"] for r in rows})}
    finally:
        T.close_window(w)


def test_palette_once_and_cancel_ui():
    w, qs, svc, mgr = make_win(tempfile.mkdtemp(prefix="upd02_pal_"))
    try:
        assert w.set_language("zh-CN", persist=False)
        w._add_sim_preset("l1_dual"); w._add_sim_preset("sim24")
        assert T.pump(lambda: len(w.engine.boards) == 2 and all(b.info for b in w.engine.boards.values()), 4.0)
        out = {"nav": [], "esc": {}, "cancel": {}, "no_match": {}, "non_nav": {}}

        def run_palette(keyword, action, r, top=None, item_kw=None):
            def check():
                dlg = QApplication.activeModalWidget()
                r["opened"] = type(dlg).__name__ if dlg is not None else ""
                if isinstance(dlg, UI.CommandPalette):
                    dlg.edit.setText(keyword)
                    QTest.qWait(25)
                    it = None
                    if item_kw is not None:
                        it = next((dlg.items.item(j) for j in range(dlg.items.count()) if item_kw in dlg.items.item(j).text()), None)
                        if it is not None:
                            dlg.items.setCurrentItem(it)
                            dlg.items.scrollToItem(it)
                            QTest.qWait(25)
                    if action == "click":
                        it = it or dlg.items.currentItem()
                        r["found"] = it.text() if it is not None else ""
                        assert it is not None
                        QTest.mouseClick(dlg.items.viewport(), Qt.LeftButton, Qt.NoModifier, dlg.items.visualItemRect(it).center())
                    elif action == "enter":
                        QTest.keyClick(dlg.edit, Qt.Key_Return)
                    elif action == "esc":
                        QTest.keyClick(dlg.edit, Qt.Key_Escape)
                    elif action == "cancel":
                        dlg.reject()
                    elif action == "nomatch":
                        r["count"] = dlg.items.count()
                        QTest.keyClick(dlg.edit, Qt.Key_Return)
                        r["still_open_after_enter"] = dlg.isVisible()
                        dlg.reject()
                    r["choice_type"] = type(dlg.choice).__name__ if dlg.choice is not None else "None"
                    if dlg.isVisible():
                        dlg.reject()
            QTimer.singleShot(80, check)
            if top is not None:
                top.activateWindow()
                QTest.qWait(70)
            QTest.keyClick(w, Qt.Key_P, Qt.ControlModifier | Qt.ShiftModifier)
            QTest.qWait(120)

        # ZH: 8 个视图命令，交替使用鼠标与回车。 EN: 8 view commands, alternating mouse and Enter.
        for i, kw in zip(range(2, 10), ["趋势", "标定", "记录", "健康", "诊断", "固件", "帮助", "扩展"]):
            r = {"keyword": kw, "expected": i}
            run_palette("视图", "click" if i % 2 == 0 else "enter", r, w, item_kw=kw)
            r["page"] = w.stack.currentIndex()
            assert r["page"] == i and r["opened"] == "CommandPalette" and r["choice_type"] == "function", r
            assert not any(isinstance(x, UI.CommandPalette) and x.isVisible() for x in QApplication.topLevelWidgets())
            out["nav"].append(r)
        # ZH: Esc：页面不变，不执行任何命令。 EN: Esc: page unchanged, no command executed.
        w._set_page(UI.PAGE_WELCOME); T.pump(timeout=0.1)
        r = {}; run_palette("视图", "esc", r, w); r["page"] = w.stack.currentIndex()
        assert r["page"] == UI.PAGE_WELCOME and r["choice_type"] == "None", r
        out["esc"] = r
        # ZH: 取消（reject/关闭）：不执行命令。 EN: Cancel (reject / close): no command.
        before = w.page
        r = {}; run_palette("视图", "cancel", r, w); r["page"] = w.stack.currentIndex()
        assert r["page"] == before and r["choice_type"] == "None", r
        out["cancel"] = r
        # ZH: 无匹配：回车既不确认也不执行，面板保持打开直到 reject。 EN: No match: Enter neither accepts nor executes; dialog remains open until reject.
        before = w.page
        r = {}; run_palette("zzzz-no-such-command", "nomatch", r, w); r["page"] = w.stack.currentIndex()
        assert r["count"] == 0 and r["still_open_after_enter"] and r["page"] == before and r["choice_type"] == "None", r
        out["no_match"] = r
        # ZH: 非导航命令只执行一次，可见性只切换一次。 EN: Non-navigation command executes exactly once and toggles visibility once.
        orig = w._toggle_log
        count = [0]
        def wrapped():
            count[0] += 1
            orig()
        w._toggle_log = wrapped
        vis0 = w.logframe.isVisible(); page0 = w.page
        r = {}
        try:
            run_palette("切换输出面板", "enter", r, w)
            T.pump(timeout=0.15)
        finally:
            w._toggle_log = orig
        r.update({"count": count[0], "visibility_before": vis0, "visibility_after": w.logframe.isVisible(),
                  "page_same": w.page == page0})
        assert count[0] == 1 and w.logframe.isVisible() != vis0 and w.page == page0, r
        assert not any(isinstance(x, UI.CommandPalette) and x.isVisible() for x in QApplication.topLevelWidgets())
        out["non_nav"] = r
        out["total_nav"] = len(out["nav"])
        return out
    finally:
        T.close_window(w)


def test_tree_info_items_noninteractive():
    w, qs, svc, mgr = make_win(tempfile.mkdtemp(prefix="upd02_tree_"))
    try:
        w._add_sim_preset("l1_dual"); w._add_sim_preset("sim24")
        assert T.pump(lambda: len(w.engine.boards) == 2 and all(b.info for b in w.engine.boards.values()), 4.0)
        w.refresh(); T.pump(timeout=0.15)
        boards = list(w.engine.boards.values())
        b1, b2 = boards[0], boards[1]
        w._select_board(b1.key); w.refresh(); T.pump(timeout=0.1)
        assert w.selected_key == b1.key
        item2 = None
        info_checked = 0
        for i in range(w.tree.topLevelItemCount()):
            it = w.tree.topLevelItem(i)
            if it.data(0, Qt.UserRole) == b2.key:
                item2 = it
                break
        assert item2 is not None
        assert item2.childCount() >= 1
        for j in range(item2.childCount()):
            ch = item2.child(j)
            assert not (ch.flags() & Qt.ItemIsSelectable), (j, ch.text(0))
            assert ch.data(0, Qt.UserRole) is None
            assert ch.toolTip(0) == tr("ui.tree.info_only"), (j, ch.toolTip(0))
            info_checked += 1
        # 10/12 集成后侧栏内容增多，设备树可视高度变小；先滚动到第二块板再点击可见行（产品行为不变）。
        # After 10/12 sidebar additions the tree viewport is shorter; scroll item2 into view before real mouse clicks.
        w.tree.scrollToItem(item2); T.pump(timeout=0.08)
        first = item2.child(0)
        rect = w.tree.visualItemRect(first)
        assert rect.isValid() and rect.height() > 0
        QTest.mouseClick(w.tree.viewport(), Qt.LeftButton, Qt.NoModifier, rect.center())
        T.pump(timeout=0.12); w.refresh(); T.pump(timeout=0.05)
        assert w.selected_key == b1.key, (w.selected_key, b1.key)
        cur = w.tree.currentItem()
        assert cur is not None and cur.data(0, Qt.UserRole) == b1.key
        # ZH: 板卡父行仍可通过真实视口点击选中。 EN: Parent board row remains selectable via the real viewport click.
        w.tree.scrollToItem(item2); T.pump(timeout=0.05)
        rect2 = w.tree.visualItemRect(item2)
        assert rect2.top() >= 0 and rect2.bottom() <= w.tree.viewport().height(), ("item2 not visible", rect2.getRect(), w.tree.viewport().height())
        QTest.mouseClick(w.tree.viewport(), Qt.LeftButton, Qt.NoModifier, rect2.center())
        T.pump(timeout=0.1)
        assert w.selected_key == b2.key, w.selected_key
        return {"info_children_checked": info_checked, "selected_after_info_click": b1.key, "parent_click_selects": True}
    finally:
        T.close_window(w)


def test_disabled_action_reason_tooltips():
    w, qs, svc, mgr = make_win(tempfile.mkdtemp(prefix="upd02_tips_"))
    try:
        assert w.set_language("zh-CN", persist=False); T.pump(timeout=0.1); w.refresh()
        assert not w.record_btn.isEnabled() and w.record_btn.toolTip() == tr("ui.controls.record.disabled.no_board")
        assert not w.dir_combo.isEnabled() and w.dir_combo.toolTip() == tr("ui.controls.dir.disabled.no_board")
        assert all(b.isEnabled() for b in w.rail_buttons + [w.rail_extensions])
        vb = simmod.make_l1(roles=(1,))
        w.engine.add_simulator(vb)
        assert T.pump(lambda: bool(w.engine.boards) and all(b.info for b in w.engine.boards.values()), 4.0)
        b = list(w.engine.boards.values())[0]
        w._select_board(b.key); w.refresh(); T.pump(timeout=0.1)
        assert not w.record_btn.isEnabled() and w.record_btn.toolTip() == tr("ui.controls.record.disabled.no_session")
        assert not w.dir_combo.isEnabled() and w.dir_combo.toolTip() == tr("ui.controls.dir.disabled.unidirectional")
        assert all(b.isEnabled() for b in w.rail_buttons + [w.rail_extensions])
        w._main_action()
        assert T.pump(lambda: b.session is not None and b.session.active, 4.0), (b.state, b.last_error)
        w.refresh(); T.pump(timeout=0.1)
        assert w.record_btn.isEnabled()
        assert w.dir_combo.toolTip() == tr("ui.controls.dir.disabled.capturing")
        assert all(b.isEnabled() for b in w.rail_buttons + [w.rail_extensions])
        w.set_language("en-US", persist=False); T.pump(timeout=0.12); w.refresh()
        assert w.dir_combo.toolTip() == tr("ui.controls.dir.disabled.capturing")
        w.set_language("zh-CN", persist=False); T.pump(timeout=0.1)
        w._main_action()
        assert T.pump(lambda: not (b.session and b.session.active), 4.0), b.state
        return "no-board/no-session/unidirectional tooltips and enabled navigation; record enabled only when capturing"
    finally:
        T.close_window(w)


def _seed_beta(settings_path, beta_path):
    qs = QSettings(str(settings_path), QSettings.IniFormat)
    svc = S.SoftwareUpdateService(qs, Path(settings_path).parent / "swseed", trust=CT.TRUST)
    svc.configure(channel="beta", source=str(beta_path), allow_network=False)
    qs.setValue("software_updates/skipped", json.dumps({"beta": "1.3.0-beta.2"})); qs.sync()
    return qs


def test_settings_isolation_two_orders_ui():
    out = {}
    # ZH: 顺序 1：已预存 Beta 后重启窗口，通过界面检查目录并安装组件。 EN: Order 1: Beta already stored, then window restarts; inspect/install component through UI.
    with tempfile.TemporaryDirectory(prefix="upd02_set1_") as td:
        root = Path(td)
        cat, item, doc, env, arc = own_catalog_tree(root / "boards")
        stable, beta = T.sw_env("stable", [T.sw_item("1.2.0", "stable")]), T.sw_env("beta", [T.sw_item("1.2.0", "stable"), T.sw_item("1.3.0-beta.2", "beta")])
        (root / "software").mkdir()
        sp, bp = root / "software" / "stable.json", root / "software" / "beta.json"
        sp.write_text(json.dumps(stable, ensure_ascii=False), encoding="utf-8"); bp.write_text(json.dumps(beta, ensure_ascii=False), encoding="utf-8")
        qs = _seed_beta(root / "settings.ini", bp)
        qs.setValue("extensions/catalog_source", str(cat)); qs.sync()
        w, qs, svc, mgr = make_win(root, settings=qs)
        try:
            svc.wait_check(3.0); T.pump(timeout=0.25)  # ZH: 等窗口启动后的软件自动检查结束再取基线。 EN: Let the startup software auto-check finish before taking the baseline.
            assert svc.channel == "beta" and Path(svc.source) == bp and not svc.allow_network
            assert svc.skip == {"beta": "1.3.0-beta.2"}
            before = save_settings(qs)
            goto_extensions(w)
            assert not w.ext_allow_network.isChecked() and not w.ext_allow_test.isChecked()
            items = click_catalog_check(w)
            assert len(items) == 1, (w._ext_catalog_error, items)
            row = select_ext_row(w, lambda r: r["kind"] == "catalog" and r.get("compatible"))
            assert w.ext_action_install.isEnabled() and w.ext_action_install.text() == tr("ui.extensions.action.install")
            QTest.mouseClick(w.ext_action_install, Qt.LeftButton)
            wait_install(w)
            assert w._ext_install_state.get("error") in (None, ""), w._ext_install_state
            assert "TST@V1" in mgr.registry.get("components", {})
            after = save_settings(qs)
            assert changed(before, after, "software_updates/") == {}, changed(before, after, "software_updates/")
            assert qs.value("software_updates/channel") == "beta"
            assert Path(str(qs.value("software_updates/source"))) == bp
            assert json.loads(str(qs.value("software_updates/skipped"))) == {"beta": "1.3.0-beta.2"}
            assert str(qs.value("extensions/allow_test", "0")) == "0"
            assert str(qs.value("extensions/allow_network", "0")) == "0"
            assert qs.value("extensions/catalog_source") == str(cat)
            q2 = QSettings(str(root / "settings.ini"), QSettings.IniFormat)
            s2 = S.SoftwareUpdateService(q2, root / "recheck", trust=CT.TRUST)
            assert s2.channel == "beta" and Path(s2.source) == bp and not s2.allow_network and s2.skip == {"beta": "1.3.0-beta.2"}
            out["prestored_beta"] = {"channel": s2.channel, "source_kept": Path(s2.source) == bp,
                                     "allow_network": s2.allow_network, "skip": s2.skip,
                                     "component_source_kept": q2.value("extensions/catalog_source") == str(cat)}
        finally:
            T.close_window(w)
    # ZH: 顺序 2：以 Stable 启动，在真实对话框切换到 Beta，再通过界面检查目录并安装组件。 EN: Order 2: start Stable, switch to Beta in the real dialog, then inspect/install component through UI.
    with tempfile.TemporaryDirectory(prefix="upd02_set2_") as td:
        root = Path(td)
        cat, item, doc, env, arc = own_catalog_tree(root / "boards")
        stable, beta = T.sw_env("stable", [T.sw_item("1.2.0", "stable")]), T.sw_env("beta", [T.sw_item("1.2.0", "stable"), T.sw_item("1.3.0-beta.2", "beta")])
        (root / "software").mkdir()
        sp, bp = root / "software" / "stable.json", root / "software" / "beta.json"
        sp.write_text(json.dumps(stable, ensure_ascii=False), encoding="utf-8"); bp.write_text(json.dumps(beta, ensure_ascii=False), encoding="utf-8")
        qs0 = QSettings(str(root / "settings.ini"), QSettings.IniFormat)
        svc0 = S.SoftwareUpdateService(qs0, root / "swseed", trust=CT.TRUST)
        svc0.configure(channel="stable", source=str(sp), allow_network=False)
        qs0.setValue("software_updates/skipped", json.dumps({"stable": "1.4.0"})); qs0.sync()
        w, qs, svc, mgr = make_win(root, settings=qs0)
        try:
            svc.wait_check(3.0); T.pump(timeout=0.25)  # ZH: 软件自动检查完成后取基线。 EN: Baseline after the startup software auto-check finishes.
            assert svc.channel == "stable"
            dlg = UI.SoftwareUpdatesDialog(w); dlg.show(); T.pump(timeout=0.15)
            dlg.channel.setCurrentIndex(1); T.pump(timeout=0.15)
            assert svc.channel == "beta" and Path(svc.source) == bp, (svc.channel, svc.source)
            assert not svc.allow_network
            dlg.accept(); dlg.deleteLater(); T.pump(timeout=0.1)
            goto_extensions(w)
            w.ext_source_edit.setText(str(cat))  # ZH: 在可见字段输入源，再点击按钮检查。 EN: type the source in the visible field, then check via the button
            items = click_catalog_check(w)
            assert len(items) == 1, (w._ext_catalog_error, items)
            before = save_settings(qs)
            row = select_ext_row(w, lambda r: r["kind"] == "catalog" and r.get("compatible"))
            assert w.ext_action_install.isEnabled() and w.ext_action_install.text() == tr("ui.extensions.action.install")
            QTest.mouseClick(w.ext_action_install, Qt.LeftButton)
            wait_install(w)
            assert "TST@V1" in mgr.registry.get("components", {})
            after = save_settings(qs)
            assert changed(before, after, "software_updates/") == {}, changed(before, after, "software_updates/")
            assert qs.value("software_updates/channel") == "beta" and Path(str(qs.value("software_updates/source"))) == bp
            assert json.loads(str(qs.value("software_updates/skipped"))) == {"stable": "1.4.0"}
            assert str(qs.value("extensions/allow_network", "0")) == "0" and str(qs.value("extensions/allow_test", "0")) == "0"
            assert qs.value("extensions/catalog_source") == str(cat)
            q2 = QSettings(str(root / "settings.ini"), QSettings.IniFormat)
            s2 = S.SoftwareUpdateService(q2, root / "recheck", trust=CT.TRUST)
            assert s2.channel == "beta" and Path(s2.source) == bp and not s2.allow_network
            assert s2.skip == {"stable": "1.4.0"}
            out["switched_beta"] = {"channel": s2.channel, "source_swapped": Path(s2.source) == bp,
                                    "allow_network": s2.allow_network, "skip": s2.skip,
                                    "component_source_kept": q2.value("extensions/catalog_source") == str(cat)}
        finally:
            T.close_window(w)
    return out


def test_component_network_gate_zero_requests_and_cancel():
    out = {}
    # ZH: 未授权 HTTPS 组件目录：零获取/下载调用，软件设置不变。 EN: Unauthorised HTTPS component catalog: zero fetch/download calls, software settings untouched.
    with tempfile.TemporaryDirectory(prefix="upd02_net0_") as td:
        root = Path(td)
        w, qs, svc, mgr = make_win(root)
        real_fetch, real_dl = UI.fetch_component_catalog, UI.download_verified_asset
        calls = []
        def forbidden(*a, **k):
            calls.append(("call", a[:1]))
            raise AssertionError("network function invoked without consent")
        UI.fetch_component_catalog = forbidden; UI.download_verified_asset = forbidden
        try:
            assert w.set_language("zh-CN", persist=False)
            goto_extensions(w)
            w.ext_source_edit.setText("https://catalog.invalid/boards/catalog.json")
            before = save_settings(qs)
            QTest.mouseClick(w.ext_check_btn, Qt.LeftButton)
            T.pump(timeout=0.3)
            assert calls == [], calls
            assert w._ext_catalog_error == "no_network" and not w._ext_catalog_items
            after = save_settings(qs)
            assert changed(before, after, "software_updates/") == {}
            # ZH: 授权组件下载只写入组件专用键。 EN: Authorising component downloads writes only the extension-specific key.
            before = save_settings(qs)
            QTest.mouseClick(w.ext_allow_network, Qt.LeftButton)
            T.pump(timeout=0.15)
            assert w.ext_allow_network.isChecked() and w._ext_allow_network()
            after = save_settings(qs)
            assert str(after.get("extensions/allow_network")) == "1"
            assert changed(before, after, "software_updates/") == {}
            assert calls == []
            out["unauthorised_calls"] = 0
            out["allowed_toggle"] = "extensions/allow_network only"
        finally:
            UI.fetch_component_catalog, UI.download_verified_asset = real_fetch, real_dl
            T.close_window(w)
    # ZH: 延迟目录结果：换源、撤权和测试通道变化都必须丢弃旧结果。 EN: Delayed catalog results: source change, consent revocation and test-channel change must discard old result.
    for route in ("source", "network", "channel"):
        with tempfile.TemporaryDirectory(prefix="upd02_catcancel_") as td:
            root = Path(td)
            cat, item, doc, env, arc = own_catalog_tree(root / "boards")
            other, _i2, _d2, _e2, _a2 = own_catalog_tree(root / "boards2", version="1.4.0")
            w, qs, svc, mgr = make_win(root)
            entered, release = threading.Event(), threading.Event()
            real = UI.fetch_component_catalog
            fetched = C.fetch_component_catalog(str(cat), trust=CT.TRUST, return_envelope=True)
            fetched_other = C.fetch_component_catalog(str(other), trust=CT.TRUST, return_envelope=True)
            calls = []
            def slow(src, **kw):
                calls.append(src)
                entered.set()
                release.wait(5.0)
                return fetched_other if src == str(other) else fetched
            UI.fetch_component_catalog = slow
            try:
                assert w.set_language("zh-CN", persist=False)
                goto_extensions(w)
                src = str(cat)
                if route == "network":
                    src = "https://catalog.invalid/boards/catalog.json"
                    w.ext_source_edit.setText(src)
                    QTest.mouseClick(w.ext_allow_network, Qt.LeftButton)
                    assert w.ext_allow_network.isChecked()
                else:
                    w.ext_source_edit.setText(src)
                QTest.mouseClick(w.ext_check_btn, Qt.LeftButton)
                assert entered.wait(4.0), "catalog fetch did not start"
                gen0 = w._ext_catalog_generation
                if route == "source":
                    w.ext_source_edit.setText(str(other))  # ZH: 仅输入草稿不发请求、不取消旧请求。 EN: Editing only drafts, without request or cancelling the old request.
                    T.pump(timeout=0.15)
                    assert len(calls) == 1 and w._ext_catalog_loading, calls  # ZH: 草稿不取消已提交来源的在途请求。 EN: Draft does not cancel committed-source work.
                    QTest.mouseClick(w.ext_check_btn, Qt.LeftButton)  # ZH: 检查目录才提交并切换来源。 EN: Check is what commits and switches source.
                    assert T.pump(lambda: len(calls) >= 2, 2.0), calls
                elif route == "network":
                    QTest.mouseClick(w.ext_allow_network, Qt.LeftButton)
                    assert not w.ext_allow_network.isChecked()
                else:
                    QTest.mouseClick(w.ext_allow_test, Qt.LeftButton)
                    assert w.ext_allow_test.isChecked()
                gen1 = w._ext_catalog_generation
                assert gen1 > gen0, (route, gen0, gen1)
                release.set()
                T.pump(timeout=0.7)
                assert not w._ext_catalog_loading
                if route == "source":
                    assert calls == [src, str(other)], (route, calls)
                    assert len(w._ext_catalog_items) == 1 and w._ext_catalog_items[0]["version"] == "1.4.0", (route, w._ext_catalog_items)
                    assert w._ext_catalog_source_used == str(other) and w._ext_catalog_error == "", (w._ext_catalog_source_used, w._ext_catalog_error)
                    out["catalog_cancel_" + route] = {"generation": [gen0, gen1], "late_old_items": 0, "new_version": "1.4.0",
                                                      "error": w._ext_catalog_error}
                else:
                    assert w._ext_catalog_items == [], (route, w._ext_catalog_items)
                    assert calls and calls[0] == src, (route, calls)
                    out["catalog_cancel_" + route] = {"generation": [gen0, gen1], "late_items": 0,
                                                      "error": w._ext_catalog_error}
            finally:
                release.set(); UI.fetch_component_catalog = real
                T.pump(timeout=0.15)
                T.close_window(w)
    return out


def test_delayed_install_cancel_and_cleanup():
    out = {}
    for route in ("source", "network", "channel"):
        with tempfile.TemporaryDirectory(prefix="upd02_instcancel_") as td:
            root = Path(td)
            cat, item, doc, env, arc = own_catalog_tree(root / "boards")
            other, _i2, _d2, _e2, _a2 = own_catalog_tree(root / "boards2", version="1.4.0")
            w, qs, svc, mgr = make_win(root)
            entered, release = threading.Event(), threading.Event()
            real_dl, real_fetch = UI.download_verified_asset, UI.fetch_component_catalog
            download_calls = []
            held = []
            def slow_download(asset, target_dir, **kw):
                download_calls.append(asset.get("filename"))
                target_dir = Path(target_dir); target_dir.mkdir(parents=True, exist_ok=True)
                p = target_dir / ("held-" + uuid.uuid4().hex + ".arboard")
                p.write_bytes(Path(arc).read_bytes())
                held.append(p)
                entered.set()
                release.wait(5.0)
                return p
            UI.download_verified_asset = slow_download
            if route == "network":
                def fake_fetch(src, **kw):
                    return C.fetch_component_catalog(str(cat), trust=CT.TRUST, return_envelope=True)
                UI.fetch_component_catalog = fake_fetch
            try:
                assert w.set_language("zh-CN", persist=False)
                goto_extensions(w)
                if route == "network":
                    # ZH: 已授权的 HTTPS 形式源由注入的获取器支持（不访问真实网络）。 EN: Authorised HTTPS-like source backed by an injected fetcher (no real network).
                    w.ext_source_edit.setText("https://catalog.invalid/boards/catalog.json")
                    QTest.mouseClick(w.ext_allow_network, Qt.LeftButton)
                    assert w.ext_allow_network.isChecked()
                else:
                    w.ext_source_edit.setText(str(cat))
                items = click_catalog_check(w)
                assert len(items) == 1, (route, w._ext_catalog_error, items)
                select_ext_row(w, lambda r: r["kind"] == "catalog")
                assert w.ext_action_install.isEnabled(), w.ext_action_install.toolTip()
                assert w.ext_action_install.isVisible(), "install button not visible"
                QTest.mouseClick(w.ext_action_install, Qt.LeftButton)
                if not entered.wait(4.0):
                    raise AssertionError(("download did not start", route, w._ext_install_state, w.ext_status_label.text(),
                                          w.ext_action_install.isEnabled(), bool(w._ext_current)))
                if route == "source":
                    w.ext_source_edit.setText(str(other))  # ZH: 仅改草稿不取消在途安装。 EN: Draft edit does not cancel an in-flight install.
                    T.pump(timeout=0.2)
                    assert w._ext_install_state.get("running") is True, w._ext_install_state
                    QTest.mouseClick(w.ext_check_btn, Qt.LeftButton)  # ZH: 只有检查目录提交新源才取消旧安装。 EN: Only committing the new source via Check cancels the old install.
                    T.pump(timeout=0.15)
                elif route == "network":
                    QTest.mouseClick(w.ext_allow_network, Qt.LeftButton)
                    assert not w.ext_allow_network.isChecked()
                else:
                    QTest.mouseClick(w.ext_allow_test, Qt.LeftButton)
                    assert w.ext_allow_test.isChecked()
                release.set()
                wait_install(w)
                assert w._ext_install_state.get("error_code") == "cancelled", (route, w._ext_install_state)
                assert mgr.registry.get("components") == {}, (route, mgr.registry)
                assert held and all(not p.exists() for p in held), (route, held)
                assert download_calls == [item["assets"][0]["filename"]], download_calls
                out["install_cancel_" + route] = {"error_code": "cancelled", "registry": "unchanged",
                                                   "temp_removed": True, "download_calls": len(download_calls)}
            finally:
                release.set(); UI.download_verified_asset, UI.fetch_component_catalog = real_dl, real_fetch
                T.pump(timeout=0.15)
                T.close_window(w)
    return out


def test_catalog_cache_valid_and_corrupt_ui():
    with tempfile.TemporaryDirectory(prefix="upd02_cache_") as td:
        root = Path(td)
        cat, item, doc, env, arc = own_catalog_tree(root / "boards")
        qs = QSettings(str(root / "settings.ini"), QSettings.IniFormat)
        qs.setValue("extensions/catalog_source", str(cat)); qs.sync()
        cache = C.ComponentCatalogCache(root / "cache" / "component_catalog", trust=CT.TRUST)
        fp = cache.save(str(cat), env)
        w, qs, svc, mgr = make_win(root, settings=qs)
        try:
            assert w.set_language("zh-CN", persist=False)
            goto_extensions(w); T.pump(timeout=0.2)
            assert w._ext_catalog_error == "" and len(w._ext_catalog_items) == 1, (w._ext_catalog_error, w._ext_catalog_items)
            assert any(r["kind"] == "catalog" for r in w._ext_entries)
        finally:
            T.close_window(w)
        fp = cache.path_for(str(cat))
        fp.write_text("{broken cache", encoding="utf-8")
        w, qs, svc, mgr = make_win(root, settings=qs)
        try:
            goto_extensions(w); T.pump(timeout=0.2)
            assert w._ext_catalog_error == "cache_invalid", w._ext_catalog_error
            assert w._ext_catalog_items == []
            assert "cache_invalid" in w.ext_status_label.text(), w.ext_status_label.text()
            assert not any(r["kind"] == "catalog" for r in w._ext_entries)
            return {"valid_cache_items": 1, "corrupt_cache": "cache_invalid and ignored"}
        finally:
            T.close_window(w)


SIMTEST_BOARD = {"schema": 1, "board_id": "SIMTEST", "revision": "V1", "model": 4242, "geometry": [4, 4],
                 "ports": 8, "directions": ["FWD"], "map_ids": [77], "processor": "SIMTEST-ONLY",
                 "schemes": ["ctia_adc"], "protocol": "1.0", "status": "simulation", "hardware_writes": False}
SIMTEST_PROFILE = {"schema": 1, "id": "SIMTEST-V1-profile", "title": "SIMTEST fixture profile (not hardware)",
                   "board_id": "SIMTEST", "revision": "V1", "scheme_id": "ctia_adc", "scheme_version": 1,
                   "rows": 4, "cols": 4, "wiring": "simtest-map77", "map_id": 77, "profile_rev": 1,
                   "sensor_id": None, "source": "simulation"}
SIMTEST_COMPAT = {"host_min": "1.1.0", "host_max": "1.99.0", "protocol_range": ["1.0", "1.0"],
                  "firmware_min": "1.0.0", "firmware_max": "1.99.0"}


def simtest_archive(version):
    return CT.build_arboard(board=dict(SIMTEST_BOARD), profiles=[dict(SIMTEST_PROFILE)],
                            package_id="simtest-v1-support", version=version, compatibility=dict(SIMTEST_COMPAT))


def add_4242(w, uid=23):
    vb = simmod.VirtualBoard(model=4242, uid=bytes([uid]) * 12, rows=4, cols=4, minor=1, fmt=1, map_id=77,
                            app_version="1.2.0", hw_revision="V1", roles=(1,), max_acq=10000, max_port=10000, caps=7)
    w.engine.add_simulator(vb)
    assert T.pump(lambda: bool(w.engine.boards) and all(b.info for b in w.engine.boards.values()), 4.0)
    b = next(iter(w.engine.boards.values()))
    w._select_board(b.key); w.refresh(); T.pump(timeout=0.1)
    return b


def test_simtest4242_lifecycle_and_engine_sync_ui():
    with tempfile.TemporaryDirectory(prefix="upd02_4242_") as td:
        root = Path(td)
        w, qs, svc, mgr = make_win(root)
        try:
            assert w.set_language("zh-CN", persist=False)
            pkg12 = root / "simtest-1.2.0.arboard"; pkg12.write_bytes(simtest_archive("1.2.0"))
            pkg13 = root / "simtest-1.3.0.arboard"; pkg13.write_bytes(simtest_archive("1.3.0"))
            b = add_4242(w)
            assert w._resolve_device(b)["ok"] is False and b.readonly_reason, b.readonly_reason
            # ZH: 只读板主开始按钮禁用；引擎层仍独立拒绝开始。 EN: Start is disabled for a read-only board and the engine still refuses independently.
            assert w.main_btn.isEnabled() is False and w.main_btn.toolTip()
            assert w.engine.start_capture(b.key, mode=2, mhz=10000)[0] is False
            assert w._import_component_path(str(pkg12))
            T.pump(timeout=0.15); w.refresh(); T.pump(timeout=0.1)
            res = w._resolve_device(b)
            assert res["ok"] and res["source"] == "external" and res["identity"] == "SIMTEST@V1" and res["version"] == "1.2.0", res
            assert b.component_external and b.controllable and not b.readonly_reason
            assert w.main_btn.isEnabled()
            # ZH: 通过真实主按钮开始，不调用引擎或手动刷新扩展页。 EN: Start through the real main button without engine calls or manual extension refresh.
            QTest.mouseClick(w.main_btn, Qt.LeftButton)
            assert T.pump(lambda: b.session is not None and b.session.active, 4.0), (b.state, b.last_error)
            assert T.pump(lambda: w._locked_boards.get(b.key) == "SIMTEST@V1", 3.0), w._locked_boards
            sess = b.session; ports0 = dict(b.ports); map0 = b.info.map_id
            goto_extensions(w)
            row = select_ext_row(w, lambda r: r["kind"] == "external" and r["board_id"] == "SIMTEST")
            assert row.get("locked") is True
            # ZH: 使用中禁用、卸载、回退、恢复内置、确认启用均应灰态并给出同一中英原因。 EN: While in use disable/uninstall/rollback/restore/commit are greyed with the shared bilingual reason.
            for attr in ("ext_action_toggle", "ext_action_uninstall", "ext_action_rollback", "ext_action_restore"):
                btn = getattr(w, attr)
                assert not btn.isEnabled(), (attr, btn.toolTip())
                assert btn.toolTip() == tr("ui.extensions.tip.locked"), (attr, btn.toolTip())
            assert mgr.registry["components"]["SIMTEST@V1"]["enabled"] is True
            assert b.session is sess and sess.active and b.state == "capturing" and dict(b.ports) == ports0 and b.info.map_id == map0
            assert b.component_external and b.controllable
            # ZH: 通过真实导入按钮（仅文件选择器返回临时包）在锁定期间暂存，不提升或重启；扩展页当前行自动变为“暂存 + 锁定”。 EN: Stage through the real Import button (the file dialog only returns the temporary package) while locked; no promotion or restart occurs and the current row updates itself to staged + locked.
            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(pkg13), "*.arboard")):
                QTest.mouseClick(w.ext_import_btn, Qt.LeftButton)
            T.pump(timeout=0.2); T.pump(lambda: (w._ext_current or {}).get("pending_version") == "1.3.0", 2.0)
            ent = mgr.registry["components"]["SIMTEST@V1"]
            assert ent["current"]["version"] == "1.2.0" and ent["pending"]["version"] == "1.3.0", ent
            assert w._resolve_device(b)["version"] == "1.2.0"
            assert b.session is sess and sess.active and b.state == "capturing" and dict(b.ports) == ports0
            assert w._ext_current.get("locked") is True and not w.ext_action_commit.isEnabled()
            assert w.ext_action_commit.toolTip() == tr("ui.extensions.tip.locked")
            # ZH: 真实点击停止后不切页、不手动刷新；原页自动解锁并允许主动确认，绝不自动升级。 EN: Real stop click with no page switch or manual refresh; the same page unlocks and permits explicit confirmation, never auto-promotes.
            QTest.mouseClick(w.main_btn, Qt.LeftButton)
            assert T.pump(lambda: not (b.session and b.session.active), 4.0), b.state
            assert T.pump(lambda: (w._ext_current or {}).get("locked") is False, 3.0), w._ext_current
            assert T.pump(lambda: w.ext_action_commit.isEnabled(), 2.0), (w.ext_action_commit.text(), w.ext_action_commit.toolTip())
            assert w._ext_current.get("pending_version") == "1.3.0" and w._ext_current.get("version") == "1.2.0"
            assert w._resolve_device(b)["version"] == "1.2.0", "pending version must not auto-activate"
            assert b.key not in w._locked_boards
            QTest.mouseClick(w.ext_action_commit, Qt.LeftButton)
            assert T.pump(lambda: mgr.registry["components"]["SIMTEST@V1"]["current"]["version"] == "1.3.0", 3.0)
            T.pump(lambda: (w._ext_current or {}).get("version") == "1.3.0", 2.0)
            w.refresh(); T.pump(timeout=0.15)
            assert w._resolve_device(b)["version"] == "1.3.0" and b.component_external and b.controllable
            assert w.ext_action_rollback.isEnabled(), (w.ext_action_rollback.toolTip(), w._ext_current, mgr.registry["components"]["SIMTEST@V1"])
            QTest.mouseClick(w.ext_action_rollback, Qt.LeftButton)
            assert T.pump(lambda: mgr.registry["components"]["SIMTEST@V1"]["current"]["version"] == "1.2.0", 3.0)
            T.pump(lambda: (w._ext_current or {}).get("version") == "1.2.0", 2.0)
            w.refresh(); T.pump(timeout=0.15)
            assert w._resolve_device(b)["version"] == "1.2.0" and b.component_external and b.controllable
            assert w.ext_action_toggle.isEnabled() and w.ext_action_toggle.text() == tr("ui.extensions.action.disable")
            QTest.mouseClick(w.ext_action_toggle, Qt.LeftButton)
            assert T.pump(lambda: not b.component_external and not b.controllable, 3.0)
            w.refresh(); T.pump(timeout=0.15)
            assert b.readonly_reason
            ok2, msg2 = w.engine.start_capture(b.key, mode=2, mhz=10000)
            assert not ok2 and msg2, (ok2, msg2)
            assert w.ext_action_toggle.isEnabled() and w.ext_action_toggle.text() == tr("ui.extensions.action.enable")
            QTest.mouseClick(w.ext_action_toggle, Qt.LeftButton)
            assert T.pump(lambda: mgr.registry["components"]["SIMTEST@V1"]["enabled"] is True, 3.0)
            w.refresh(); T.pump(timeout=0.15)
            assert b.component_external and b.controllable
            QTest.mouseClick(w.ext_action_uninstall, Qt.LeftButton)
            assert T.pump(lambda: "SIMTEST@V1" not in mgr.registry["components"], 3.0)
            w.refresh(); T.pump(timeout=0.15)
            assert not b.component_external and not b.controllable and b.readonly_reason
            assert w.engine.start_capture(b.key, mode=2, mhz=10000)[0] is False
            # ZH: 空闲时直接管理器变更由刷新检测（无界面动作）：重装并重验。 EN: Direct manager change while idle is detected by refresh (no UI action): reinstall and re-check.
            mgr.install_archive(str(pkg12), source="offline")
            w.refresh(); T.pump(timeout=0.2)
            assert b.component_external and b.controllable, (b.component_external, b.controllable, b.readonly_reason)
            assert w._resolve_device(b)["identity"] == "SIMTEST@V1"
            return {"install_then_resolve": "external controllable", "locked_actions": "all destructive actions disabled with locked reason",
                    "staging": "1.2.0 current / 1.3.0 pending not promoted", "stop_without_navigation_or_manual_refresh": True,
                    "commit": "1.3.0", "rollback": "1.2.0", "disable": "engine read-only and START refused",
                    "enable": "external controllable", "uninstall": "read-only", "direct_manager_refresh": "permissions recomputed"}
        finally:
            T.close_window(w)


def test_catalog_discovery_states_and_mismatch_ui():
    with tempfile.TemporaryDirectory(prefix="upd02_disc_") as td:
        root = Path(td)
        cat, item, doc, env, arc = own_catalog_tree(root / "boards")
        qs = QSettings(str(root / "settings.ini"), QSettings.IniFormat)
        qs.setValue("extensions/catalog_source", str(cat)); qs.sync()
        w, qs, svc, mgr = make_win(root, settings=qs)
        try:
            assert w.set_language("zh-CN", persist=False)
            b = add_4242(w)
            assert T.pump(lambda: len(w._ext_catalog_items) == 1 and not w._ext_catalog_loading, 4.5), (w._ext_catalog_error, w._ext_catalog_items)
            w.refresh(); T.pump(timeout=0.15)
            v1 = next(iter(w.engine.boards.values()))
            assert w._device_catalog_match() == []  # ZH: 缺少包几何/仿真证据时只能是候选。 EN: Without package geometry/simulation evidence this can only be a candidate.
            offers = w._device_catalog_offers()
            assert offers and offers[0][1]["id"] == "TST-ext" and offers[0][2] == "candidate", offers
            assert not w.ext_discovery.isHidden() and w.ext_discovery.text() == tr("ui.extensions.discovery.candidate")
            # ZH: 发现入口导航并选中匹配的目录行。 EN: Discovery entry navigates and selects the matching catalog row.
            QTest.mouseClick(w.ext_discovery, Qt.LeftButton); T.pump(timeout=0.1)
            assert w.page == UI.PAGE_EXTENSIONS and w._ext_current is not None
            # ZH: 目录存在时的未知板卡，没有任何兼容身份。 EN: Unknown board without any compatible identity while a catalog exists.
            vb2 = simmod.VirtualBoard(model=4242, uid=bytes([41]) * 12, rows=4, cols=4, minor=1, fmt=1, map_id=77,
                                      app_version="1.2.0", hw_revision="V9", roles=(1,), max_acq=10000, max_port=10000, caps=7)
            w.engine.add_simulator(vb2)
            assert T.pump(lambda: len(w.engine.boards) == 2 and all(x.info for x in w.engine.boards.values()), 4.0)
            w.refresh(); T.pump(timeout=0.15)
            st = {x["board"].key: x for x in w._device_catalog_status()}
            assert st[b.key]["state"] == "candidate" and any(x["state"] == "unknown" for x in st.values()), st
            assert "未找到兼容" in w.ext_discovery_note.text() and "候选" in w.ext_discovery_note.text(), w.ext_discovery_note.text()
            # ZH: 主机范围不兼容与撤回资产不推荐；安装按钮禁用并给出双语原因。 EN: Incompatible host range and revoked asset are not recommended; install button disabled with bilingual reason.
            doc2 = copy.deepcopy(doc); bad = doc2["items"][0]; bad["host_min"], bad["host_max"] = "88.0.0", "99.0.0"
            w._ext_catalog_doc = doc2; w._ext_catalog_items = [bad]
            w._refresh_discovery_link(); T.pump(timeout=0.1)
            assert w.ext_discovery.isHidden() and tr("ui.extensions.reason.host_incompatible") in w.ext_discovery_note.text(), w.ext_discovery_note.text()
            w._refresh_extensions(True); T.pump(timeout=0.1)
            crow = next(r for r in w._ext_entries if r["kind"] == "catalog")
            assert crow["compatible"] is False and crow["compat_reason"] == "host_incompatible", crow
            select_ext_row(w, lambda r: r["kind"] == "catalog")
            assert w.ext_action_install.isVisible() and not w.ext_action_install.isEnabled()
            assert w.ext_action_install.toolTip() == tr("ui.extensions.reason.host_incompatible")
            item3 = copy.deepcopy(item); item3["assets"][0]["revoked"] = True
            w._ext_catalog_doc = doc; w._ext_catalog_items = [item3]
            assert w._component_compatible_with_host(item3) == (False, "no_platform_asset")
            w._refresh_discovery_link(); w._refresh_extensions(True); T.pump(timeout=0.1)
            select_ext_row(w, lambda r: r["kind"] == "catalog")
            assert not w.ext_action_install.isEnabled()
            assert w.ext_action_install.toolTip() == tr("ui.extensions.reason.no_platform_asset"), w.ext_action_install.toolTip()
            # ZH: 完全没有目录：未知板型提示，无发现链接（清源以免自动查询重载）。 EN: No catalog at all: unknown-family hint, no discovery link (clear source so auto-query cannot reload it).
            qs.setValue("extensions/catalog_source", ""); qs.sync(); w.ext_source_edit.setText("")
            w._ext_catalog_source_used = ""; w._ext_catalog_doc = None; w._ext_catalog_items = []
            w.refresh(); T.pump(timeout=0.12)
            assert w.ext_discovery.isHidden() and "未识别板卡" in w.ext_discovery_note.text(), w.ext_discovery_note.text()
            # ZH: 无需为下方远程门控窗口恢复有效目录。 EN: Restore effective catalog for the remote-gate window below is not needed.
        finally:
            T.close_window(w)
    # ZH: 远程授权门：勾选前零请求，勾选后使用假获取器。 EN: Remote permission gate: zero requests before opt-in, fake fetch after opt-in.
    with tempfile.TemporaryDirectory(prefix="upd02_gate_") as td:
        root = Path(td)
        cat, item, doc, env, arc = own_catalog_tree(root / "boards")
        w, qs, svc, mgr = make_win(root)
        calls = []
        real = UI.fetch_component_catalog
        def fake(src, **kw):
            calls.append(src)
            return C.fetch_component_catalog(str(cat), trust=CT.TRUST, return_envelope=True)
        UI.fetch_component_catalog = fake
        try:
            goto_extensions(w)
            url = "https://catalog.invalid/boards/catalog.json"
            w.ext_source_edit.setText(url)
            QTest.mouseClick(w.ext_check_btn, Qt.LeftButton); T.pump(timeout=0.3)
            assert calls == [] and w._ext_catalog_error == "no_network", (calls, w._ext_catalog_error)
            QTest.mouseClick(w.ext_allow_network, Qt.LeftButton); T.pump(timeout=0.1)
            assert w.ext_allow_network.isChecked()
            items = click_catalog_check(w)
            assert calls == [url] and len(items) == 1, (calls, items, w._ext_catalog_error)
        finally:
            UI.fetch_component_catalog = real
            T.close_window(w)
    # ZH: 目录与包错配：下载归档有效但属于另一版本；注册表不变。 EN: Catalog/package mismatch: downloaded archive is valid but belongs to another version; registry unchanged.
    with tempfile.TemporaryDirectory(prefix="upd02_mismatch_") as td:
        root = Path(td)
        cat, item, doc, env, arc = own_catalog_tree(root / "boards", version="9.9.9", archive_version="1.3.0",
                                                    archive_name="TST-ext-9.9.9.arboard")
        w, qs, svc, mgr = make_win(root)
        try:
            goto_extensions(w); w.ext_source_edit.setText(str(cat))
            items = click_catalog_check(w); assert len(items) == 1
            select_ext_row(w, lambda r: r["kind"] == "catalog")
            assert w.ext_action_install.isEnabled() and w.ext_action_install.text() == tr("ui.extensions.action.install")
            QTest.mouseClick(w.ext_action_install, Qt.LeftButton)
            wait_install(w)
            assert w._ext_install_state.get("error_code") == "catalog_mismatch", w._ext_install_state
            assert mgr.registry.get("components") == {}
            assert tr("ui.extensions.reason.catalog_mismatch") in w.ext_status_label.text(), w.ext_status_label.text()
            return {"states": "discovered/unknown/incompatible/revoked/no-catalog", "remote_gate": "0 before opt-in, 1 after",
                    "mismatch": "catalog_mismatch, registry unchanged"}
        finally:
            T.close_window(w)


def test_multi_revision_install_update_rows_ui():
    with tempfile.TemporaryDirectory(prefix="upd02_multi_") as td:
        root = Path(td)
        w, qs, svc, mgr = make_win(root)
        try:
            assert w.set_language("zh-CN", persist=False)
            b1 = CT.default_board(revision="V1")
            b2 = CT.default_board(revision="V2")
            old_item, old_path = make_package(root / "dist" / "old", b1, "1.1.0")
            assert w._import_component_path(str(old_path))
            T.pump(timeout=0.15)
            assert mgr.registry["components"]["TST@V1"]["current"]["version"] == "1.1.0"
            i1, _p1 = make_package(root / "dist", b1, "1.2.0")
            i2, _p2 = make_package(root / "dist", b2, "1.2.0", package_id="TST-v2-ext")
            cat, doc, env = write_catalog(root / "dist", [i1, i2])
            goto_extensions(w); w.ext_source_edit.setText(str(cat))
            items = click_catalog_check(w); assert len(items) == 2, items
            w._refresh_extensions(True); T.pump(timeout=0.1)
            def crow(rev):
                return next(r for r in w._ext_entries if r["kind"] == "catalog" and r.get("revision") == rev)
            r1, r2 = crow("V1"), crow("V2")
            assert r1["update"] is True and not r1.get("installed_current") and r1["status"] == tr("ui.extensions.status.update_available"), r1
            assert r2["update"] is False and not r2.get("installed_current") and r2["status"] == tr("ui.extensions.status.available"), r2
            select_ext_row(w, lambda r: r["kind"] == "catalog" and r.get("revision") == "V2")
            assert w.ext_action_install.text() == tr("ui.extensions.action.install") and w.ext_action_install.isEnabled()
            QTest.mouseClick(w.ext_action_install, Qt.LeftButton)
            wait_install(w)
            assert mgr.registry["components"]["TST@V2"]["current"]["version"] == "1.2.0"
            assert mgr.registry["components"]["TST@V1"]["current"]["version"] == "1.1.0", "other revision must stay at its own version"
            w._refresh_extensions(True); T.pump(timeout=0.1)
            r1, r2 = crow("V1"), crow("V2")
            assert r1["update"] is True and r1["status"] == tr("ui.extensions.status.update_available")
            assert r2["update"] is False and r2["installed_current"] is True and r2["status"] == tr("ui.extensions.status.installed"), r2
            select_ext_row(w, lambda r: r["kind"] == "catalog" and r.get("revision") == "V2")
            assert not w.ext_action_install.isEnabled() and w.ext_action_install.text() == tr("ui.extensions.action.installed")
            assert w.ext_action_install.toolTip() == tr("ui.extensions.tip.installed_current")
            select_ext_row(w, lambda r: r["kind"] == "catalog" and r.get("revision") == "V1")
            assert w.ext_action_install.isEnabled() and w.ext_action_install.text() == tr("ui.extensions.action.update"), w.ext_action_install.text()
            QTest.mouseClick(w.ext_action_install, Qt.LeftButton)
            wait_install(w)
            assert mgr.registry["components"]["TST@V1"]["current"]["version"] == "1.2.0"
            assert mgr.registry["components"]["TST@V2"]["current"]["version"] == "1.2.0"
            w._refresh_extensions(True); T.pump(timeout=0.1)
            assert crow("V1")["installed_current"] and crow("V1")["update"] is False
            assert crow("V2")["installed_current"] and crow("V2")["update"] is False
            select_ext_row(w, lambda r: r["kind"] == "catalog" and r.get("revision") == "V1")
            assert not w.ext_action_install.isEnabled() and w.ext_action_install.text() == tr("ui.extensions.action.installed")
            return {"installed_v1": "1.1.0", "catalog_rows": {"V1": "Update", "V2": "Install (different identity)"},
                    "after_v2_install": {"V1": "Update", "V2": "Installed disabled"},
                    "after_v1_update": {"V1": "Installed disabled", "V2": "Installed disabled"}}
        finally:
            T.close_window(w)


def test_software_dialog_state_and_platform_asset():
    w, qs, svc, mgr = make_win(tempfile.mkdtemp(prefix="upd02_dlg_"))
    try:
        assert w.set_language("zh-CN", persist=False); T.pump(timeout=0.1)
        dec_np = {"state": "up_to_date", "reason": "no_platform_asset", "asset_state": "no_platform_asset", "target": None}
        zh_np = UI.SoftwareUpdatesDialog._state_text(None, dec_np)
        zh_up = UI.SoftwareUpdatesDialog._state_text(None, {"state": "up_to_date"})
        assert zh_np == tr("ui.update.state.no_platform_asset") and zh_np != zh_up, (zh_np, zh_up)
        w.set_language("en-US", persist=False); T.pump(timeout=0.1)
        en_np = UI.SoftwareUpdatesDialog._state_text(None, dec_np)
        assert en_np == tr("ui.update.state.no_platform_asset") and en_np != zh_np and "no asset matches" in en_np.lower(), en_np
        w.set_language("zh-CN", persist=False); T.pump(timeout=0.1)
        # ZH: 无目标：下载禁用。使用仅含旧版本的本地稳定目录。 EN: No target: download is disabled. Use a local stable catalog whose only version is older than current.
        stable_env = T.sw_env("stable", [T.sw_item("1.0.0", "stable")])
        sp = Path(tempfile.mkdtemp(prefix="upd02_sw_")) / "stable.json"
        sp.write_text(json.dumps(stable_env, ensure_ascii=False), encoding="utf-8")
        svc.configure(source=str(sp), channel="stable", allow_network=False)
        dlg = UI.SoftwareUpdatesDialog(w); dlg.show(); T.pump(timeout=0.15)
        dlg._check_now()
        assert svc.wait_check(3.0), "software check timeout"
        T.pump(timeout=0.25); dlg._refresh_state(); T.pump(timeout=0.1)
        assert dlg._dec.get("state") == "up_to_date" and dlg._dec.get("target") is None, dlg._dec
        assert not dlg.btn_download.isEnabled(), "download must be disabled with no target"
        assert dlg._state_text(dlg._dec) == tr("ui.update.state.up_to_date")
        dlg.accept(); dlg.deleteLater(); T.pump(timeout=0.1)
        return {"zh_no_platform_asset": zh_np, "en_no_platform_asset": en_np,
                "up_to_date_distinct": True, "download_disabled_without_target": True}
    finally:
        T.close_window(w)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    tests = [
        ("navigation_theme_language_replay_ui", test_navigation_theme_language_replay_ui),
        ("palette_once_and_cancel_ui", test_palette_once_and_cancel_ui),
        ("tree_info_items_noninteractive", test_tree_info_items_noninteractive),
        ("disabled_action_reason_tooltips", test_disabled_action_reason_tooltips),
        ("settings_isolation_two_orders_ui", test_settings_isolation_two_orders_ui),
        ("component_network_gate_zero_requests_and_cancel", test_component_network_gate_zero_requests_and_cancel),
        ("delayed_install_cancel_and_cleanup", test_delayed_install_cancel_and_cleanup),
        ("catalog_cache_valid_and_corrupt_ui", test_catalog_cache_valid_and_corrupt_ui),
        ("simtest4242_lifecycle_and_engine_sync_ui", test_simtest4242_lifecycle_and_engine_sync_ui),
        ("catalog_discovery_states_and_mismatch_ui", test_catalog_discovery_states_and_mismatch_ui),
        ("multi_revision_install_update_rows_ui", test_multi_revision_install_update_rows_ui),
        ("software_dialog_state_and_platform_asset", test_software_dialog_state_and_platform_asset),
    ]
    for name, fn in tests:
        note(name, fn)
    ok = all(v["passed"] for v in RES.values())
    out = {"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES), "results": RES}
    (OUT / "ui_rework_test_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"],
                      "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
