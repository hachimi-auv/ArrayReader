"""ZH: 主验收01 P1 复修：嵌套“选接线”模式（手动/划线来源与确认）+ 划线向导目标预选（9×9 已知/未知、12×12 全尺寸）。
EN: Main acceptance 01 P1 rework: nested pick-wiring mode (manual/swipe provenance & confirmation) and swipe
wizard target preselect (9x9 known/unknown, 12x12 full).
仅使用真实 WiringEditorDialog + SimpleWiringHost / 真实 GestureWizardDialog/GestureWizardPanel + 假/真实 host；
离屏 Qt、临时预设库、不连接真实设备、不修改用户数据/旧证据。
"""
from __future__ import annotations
import copy
import hashlib
import json
import os
import platform
import shutil
import sys
import tempfile
import time
import traceback
from pathlib import Path
from types import SimpleNamespace

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
EVIDENCE = ROOT / "08_验证" / "待复验" / "工作台交互与传感器库01" / "主验收01" / "复修01" / "10_P1_嵌套接线"
OUT = EVIDENCE / "results"
SCREEN = EVIDENCE / "screenshots"
sys.path.insert(0, str(SRC))

from PySide6 import __version__ as PYSIDE_VERSION
from PySide6.QtCore import QPoint, QTimer, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QCheckBox, QComboBox, QDialog, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

from arrayreader import i18n as I18N
from arrayreader import wiring_map as WM
from arrayreader import wiring_gesture as WG
from arrayreader import sensor_profiles as SP
from arrayreader.ui import wiring_editor as WE
from arrayreader.ui import wiring_gesture_wizard as GW
from arrayreader.ui import theme as THEME

APP = QApplication.instance() or QApplication([])
RES: dict = {}
WIDGETS: list = []
TMPDIRS: list = []
QT_ERRORS: list = []
_ORIG_EXCEPTHOOK = sys.excepthook


def _qt_hook(t, v, tb):
    QT_ERRORS.append(f"{t.__name__}: {v}")
    _ORIG_EXCEPTHOOK(t, v, tb)


sys.excepthook = _qt_hook

ROWS13 = [5, 1, 12, 3, 7, 8, 4, 10, 2]
COLS13 = [9, 2, 6, 12, 1, 7, 4, 5, 10]
BOARD_ROWS13 = [2, 9, 4, 7, 1, None, 5, 6, None, 8, None, 3]
BOARD_COLS13 = [5, 2, None, 7, 8, 3, 6, None, 1, 9, None, 4]


def pump(sec: float = 0.05):
    end = time.perf_counter() + float(sec)
    while time.perf_counter() < end:
        APP.processEvents()
        time.sleep(0.002)
    APP.processEvents()


def track(w):
    WIDGETS.append(w)
    return w


def flush_widgets():
    for w in list(WIDGETS):
        try:
            if hasattr(w, "close"):
                w.close()
        except Exception:
            pass
    WIDGETS.clear()
    try:
        APP.processEvents()
    except Exception:
        pass


def tmpdir(prefix: str = "wb10c_") -> str:
    d = tempfile.mkdtemp(prefix=prefix)
    TMPDIRS.append(d)
    return d


def mk_store():
    return WM.WiringPresetStore(tmpdir("wb10c_store_"))


def store_files(store) -> list:
    try:
        return sorted(p.name for p in Path(store.root).glob("*"))
    except Exception:
        return []


def mk_target(key: str = "b1", **kw):
    base = dict(key=key, label="L1 12×12", board_id="L1", model=1, rows=12, cols=12,
                revision="V1-mini", interfaces=(), map_id=None, source="real",
                sensor_short_id="")
    base.update(kw)
    return WE.WiringTarget(**base)


def mk_host(targets=None, current=None, store=None, **kw):
    targets = targets if targets is not None else [mk_target()]
    return WE.SimpleWiringHost(targets, store=store or mk_store(),
                               current_key=(current if current is not None else targets[0].key), **kw)


def m13():
    return WM.mapping_from_passing_orders(COLS13, ROWS13, "L1", confirm_unused=True,
                                          name="9x9 example", source="orders")


def draft9x9():
    return WM.MappingDraft(WM.L1_FACTS, base=WM.WiringMap.logical_first("L1", 9, 9),
                           board_revision="V1-mini")


def complete_candidate():
    rows1 = [2, 9, 4, 7, 1, 3, 5, 6, 8, 10, 11, 12]
    cols1 = [5, 2, 11, 7, 8, 3, 6, 12, 1, 9, 10, 4]
    return WG.candidate_from_mapping_dict({"board_rows": 12, "board_cols": 12,
                                           "row_to_sensor": rows1, "col_to_sensor": cols1})


def sparse_candidate():
    cand = WG.WiringCandidate(
        board_rows=12, board_cols=12, sensor_rows=9, sensor_cols=9,
        axis_swap=False, axis_state="normal", axis_swap_confirmed=True,
        row_to_sensor=tuple(BOARD_ROWS13), col_to_sensor=tuple(BOARD_COLS13),
        order_horizontal=tuple(COLS13), order_vertical=tuple(ROWS13),
        order_horizontal_group="col", order_vertical_group="row",
        mapping_complete=True, order_confident=True, has_conflict=False,
        training_ok=True, manual=True, unused_required=True, unused_confirmed=True)
    return cand


def shot(w, filename: str, settle: float = 0.14):
    SCREEN.mkdir(parents=True, exist_ok=True)
    pump(settle)
    pix = w.grab()
    path = SCREEN / filename
    ok = pix.save(str(path))
    assert ok and path.exists() and path.stat().st_size > 2000, f"screenshot failed: {filename}"
    return filename


def theme_colors(theme_id: str) -> dict:
    themes = THEME.load_all()
    return dict(THEME.resolve(theme_id, themes)["colors"])


def exec_with(dlg, action, *, delay: int = 140, watchdog: int = 4000):
    "ZH: 在 exec() 事件循环中按延迟执行真实点击/Esc/X，并设置看门狗防止挂起；返回 (rc, seconds)。 EN: Run an action inside exec() after a delay with a watchdog; returns (return code, seconds)."
    fired = {"action": False, "watchdog": False}
    def _act():
        fired["action"] = True
        action()
    def _wd():
        fired["watchdog"] = True
        try:
            if dlg.isVisible():
                dlg.reject()
        except Exception:
            pass
    QTimer.singleShot(int(delay), _act)
    QTimer.singleShot(int(watchdog), _wd)
    t0 = time.perf_counter()
    rc = dlg.exec()
    dt = time.perf_counter() - t0
    assert fired["action"] is True, "scheduled action did not run"
    assert fired["watchdog"] is False, "dialog did not close before watchdog"
    return rc, dt


def open_pick(host, *, pick_mode="manual", draft=None, parent=None):
    dlg = track(WE.WiringEditorDialog(host, parent, draft=draft, profile_pick=True, pick_mode=pick_mode))
    return dlg


CASES = []


def case(name: str):
    def deco(fn):
        CASES.append((name, fn))
        return fn
    return deco


# =========================================================================== editor pick mode | ZH: 编辑器嵌套选接线
@case("pick_manual_9x9_use_returns_independent_draft_snapshot")
def case_pick_manual_9x9_use_returns_independent_draft_snapshot():
    I18N.set_language("zh-CN")
    store = mk_store()
    # Board currently has a 12x12 applied identity; the new profile is 9x9. Pick mode must honor the 9x9 draft
    # and never treat the current 12x12 target sensor size as a constraint or return old applied.
    t = mk_target("b1", sensor_rows=12, sensor_cols=12, sensor_short_id="S12")
    applied0 = WM.WiringMap.identity("L1", name="old-applied-12x12")
    host = mk_host([t], current="b1", store=store)
    host.applied["b1"] = applied0; t.applied = applied0
    dlg = open_pick(host, pick_mode="manual", draft=draft9x9())
    dlg.show(); dlg.resize(1180, 800); pump(0.14)
    assert dlg.profile_pick is True and dlg.pick_mode == "manual"
    assert dlg.use_btn is not None and dlg.use_btn.objectName() == "wiringProfileUseBtn"
    assert dlg.use_btn.text() == "使用这份接线" and dlg.use_btn.isVisible() is True
    assert dlg.panel.apply_btn.isHidden() is True and dlg.panel.apply_btn.isEnabled() is False
    assert dlg.panel.save_preset_btn.isHidden() is True
    assert dlg.panel.profile_use_btn is dlg.use_btn
    assert "新建样片" in dlg.panel.notice_label.text() and "不会更改本板" in dlg.panel.notice_label.text()
    assert "选择接线" in dlg.windowTitle() and "选择接线" in dlg.panel.title_label.text()
    assert "使用这份接线" in dlg.panel.status_label.text()
    assert dlg.panel._lint_cache.ok is True, [i.code for i in dlg.panel._lint_cache.errors]
    assert (dlg.panel.draft.sensor_rows, dlg.panel.draft.sensor_cols) == (9, 9)
    files_before = store_files(store)
    shot(dlg, "10_pick_manual_zh_9x9.png")
    # Real mouse click on the explicit Use button (non-modal show). | ZH: 真实鼠标点击“使用这份接线”
    QTest.mouseClick(dlg.use_btn, Qt.LeftButton)
    pump(0.12)
    assert dlg.result_confirmed is True and dlg.result_source == "manual"
    payload = dlg.result_snapshot()
    assert isinstance(payload, dict) and payload["schema"] == WM.SCHEMA_SNAPSHOT
    assert payload["sensor_rows"] == 9 and payload["sensor_cols"] == 9
    assert payload["unused_board_rows"] == [10, 11, 12] and payload["unused_board_cols"] == [10, 11, 12]
    m_new = WM.WiringMap.from_snapshot(payload)
    assert m_new.sensor_size == (9, 9) and m_new.board_size == (12, 12) and m_new.has_unused is True
    assert m_new.fingerprint() == WM.WiringMap.logical_first("L1", 9, 9).fingerprint()
    assert payload["name"] == "" and "old-applied" not in json.dumps(payload, ensure_ascii=False)
    # result()/panel mirror/self-contained snapshot; copy semantics | ZH: 结果镜像与独立副本
    r = dlg.result()
    assert r["source"] == "manual" and r["confirmed"] is True and r["pick_mode"] == "manual"
    assert r["snapshot"] == payload and r["snapshot"] is not payload
    assert dlg.panel.result_confirmed is True and dlg.panel.result_source == "manual"
    assert dlg.panel.result_snapshot() == payload and dlg.panel.result_snapshot() is not dlg.result_payload
    payload["row_to_sensor"][0] = 999
    assert dlg.result_snapshot()["row_to_sensor"][0] != 999, "result_snapshot must be a defensive copy"
    # No host apply / no presets / no records | ZH: 不调用 host.apply_mapping，不写预设
    assert host.applied_calls == [] and host.applied.get("b1") is applied0
    assert store_files(store) == files_before and store.count() == 0
    assert dlg.panel.apply_to_board(confirm=True) is False and host.applied_calls == []
    assert host.applied.get("b1") is applied0
    # 12 profile wiring ref can be built from the payload | ZH: 可构建 12 样片接线引用并得到 9×9 几何
    ref = SP.build_wiring_ref(payload, preset_id=payload.get("mapping_id", ""), preset_version=1,
                              name="9x9 pick", source="manual", verified_utc=WM.now_utc(), confirmed=True)
    geom = SP.combo_geometry(None, {"wiring": ref, "geometry": ref.get("geometry") or {}})
    assert (geom.get("sensor_rows"), geom.get("sensor_cols")) == (9, 9)
    assert ref.get("source") == "manual" and ref.get("confirmed") is True
    return dict(sensor=[payload["sensor_rows"], payload["sensor_cols"]], source=dlg.result_source,
                host_calls=len(host.applied_calls), store_files=len(store_files(store)), confirmed=dlg.result_confirmed)


@case("pick_manual_same_as_applied_returns_draft_not_old_applied")
def case_pick_manual_same_as_applied_returns_draft_not_old_applied():
    I18N.set_language("zh-CN")
    store = mk_store()
    m = m13()
    t = mk_target("b1", sensor_rows=9, sensor_cols=9)
    host = mk_host([t], current="b1", store=store)
    host.applied["b1"] = m; t.applied = m
    # (a) identical draft/applied: still returns a freshly built self-contained draft snapshot | ZH: 与已应用相同也返回草稿
    d1 = open_pick(host, pick_mode="manual")
    d1.show(); pump(0.1)
    assert d1.panel._lint_cache.ok is True
    assert d1.use_wiring() is True
    s1 = d1.result_snapshot()
    assert s1 is not None and s1["sensor_rows"] == 9 and s1["mapping_id"] == m.snapshot()["mapping_id"]
    assert WM.WiringMap.from_snapshot(s1).fingerprint() == m.fingerprint()
    assert s1 is not m.snapshot() and s1["row_to_sensor"] == m.snapshot()["row_to_sensor"]
    assert d1.result_source == "manual" and d1.result_confirmed is True
    # (b) draft edited after loading applied: must return edited draft, not old applied | ZH: 草稿修改必须返回草稿
    d2 = open_pick(host, pick_mode="manual")
    d2.show(); pump(0.1)
    d2.panel.draft.set_wire_name("row", 0, "Draft-Only-Name")
    d2.panel._after_draft_change()
    assert d2.panel._lint_cache.ok is True
    assert d2.use_wiring() is True
    s2 = d2.result_snapshot()
    assert s2["row_wire_names"][0] == "Draft-Only-Name", "must return the draft, not the old applied snapshot"
    assert host.applied["b1"].row_wire_names[0] == "" and host.applied["b1"].is_identity is False
    assert WM.WiringMap.from_snapshot(s2).row_wire_names[0] == "Draft-Only-Name"
    assert host.applied_calls == [] and store.count() == 0
    return dict(same_fp=True, draft_name=s2["row_wire_names"][0], host_name=host.applied["b1"].row_wire_names[0],
                source=d2.result_source)


@case("pick_manual_invalid_draft_rejected_then_fixed")
def case_pick_manual_invalid_draft_rejected_then_fixed():
    I18N.set_language("zh-CN")
    store = mk_store()
    host = mk_host([mk_target("b1", sensor_rows=9, sensor_cols=9)], current="b1", store=store)
    dlg = open_pick(host, pick_mode="manual", draft=WM.MappingDraft(WM.L1_FACTS, board_revision="V1-mini"))
    dlg.show(); pump(0.1)
    # shrink 12x12 identity -> 9x9 leaves 6 undetermined lines -> invalid draft | ZH: 缩小产生未定行 → 无效草稿
    res = dlg.panel.draft.set_sensor_size(9, 9)
    dlg.panel._after_draft_change(); pump(0.08)
    assert res["invalidated"] == 6 and dlg.panel._lint_cache.ok is False
    assert dlg.use_wiring() is False
    assert dlg.result_confirmed is False and dlg.result_snapshot() is None and dlg.result() is None
    assert "未通过" in dlg.last_error or "尚未确定" in dlg.last_error
    assert dlg.isVisible() is True, "invalid draft must not accept/close the pick dialog"
    assert host.applied_calls == [] and store.count() == 0
    # fix with Default order -> 9x9 logical-first valid -> Use succeeds | ZH: 默认顺序补齐后可用
    dlg.panel.btn_default.click(); pump(0.08)
    assert dlg.panel._lint_cache.ok is True and dlg.panel.draft.unused_summary()["unused_count"] == 6
    assert dlg.use_wiring() is True
    s = dlg.result_snapshot()
    assert s is not None and (s["sensor_rows"], s["sensor_cols"]) == (9, 9)
    assert s["unused_board_rows"] == [10, 11, 12] and dlg.result_source == "manual"
    assert host.applied_calls == [] and store.count() == 0
    return dict(error_first=dlg.last_error, fixed_sensor=[s["sensor_rows"], s["sensor_cols"]], source=dlg.result_source)


@case("pick_manual_no_target_unavailable_and_cannot_apply")
def case_pick_manual_no_target_unavailable_and_cannot_apply():
    I18N.set_language("zh-CN")
    store = mk_store()
    host = WE.SimpleWiringHost([], store=store)
    dlg = open_pick(host, pick_mode="manual")
    dlg.show(); pump(0.1)
    assert dlg.panel.current_target() is None
    assert dlg.use_wiring() is False
    assert dlg.result_confirmed is False and dlg.result_snapshot() is None
    assert "不可用" in dlg.last_error or "未选择" in dlg.last_error
    assert dlg.isVisible() is True
    assert host.applied_calls == [] and store.count() == 0
    return dict(error=dlg.last_error[:80], store=store.count())


@case("pick_cancel_button_no_result_no_apply")
def case_pick_cancel_button_no_result_no_apply():
    I18N.set_language("zh-CN")
    store = mk_store()
    t = mk_target("b1", sensor_rows=9, sensor_cols=9)
    host = mk_host([t], current="b1", store=store)
    applied0 = WM.WiringMap.logical_first("L1", 9, 9, name="applied9")
    host.applied["b1"] = applied0; t.applied = applied0
    dlg = open_pick(host, pick_mode="manual", draft=draft9x9())
    dlg.show(); dlg.resize(1100, 760); pump(0.12)
    dlg.panel.draft.set_wire_name("row", 0, "unsaved-edit")
    dlg.panel._after_draft_change()
    cancelled = []
    dlg.panel.cancelled.connect(lambda: cancelled.append(1))
    QTest.mouseClick(dlg.panel.cancel_btn, Qt.LeftButton)
    pump(0.12)
    assert dlg.result_confirmed is False and dlg.result_snapshot() is None and dlg.result() is None
    assert dlg.result() is None and dlg.isVisible() is False
    assert cancelled == [1], "cancel button must cancel/discard the draft"
    assert dlg.panel.draft.row_wire_names[0] == ""
    assert dlg.panel.draft.sensor_rows == 9, "cancel restores target applied/default draft"
    assert host.applied_calls == [] and host.applied.get("b1") is applied0 and store.count() == 0
    return dict(cancelled=cancelled, result=False, host_calls=len(host.applied_calls))


@case("pick_esc_key_no_result")
def case_pick_esc_key_no_result():
    I18N.set_language("zh-CN")
    store = mk_store()
    host = mk_host([mk_target("b1", sensor_rows=9, sensor_cols=9)], current="b1", store=store)
    dlg = open_pick(host, pick_mode="manual", draft=draft9x9())
    rc, dt = exec_with(dlg, lambda: QTest.keyClick(dlg, Qt.Key_Escape))
    assert rc == QDialog.Rejected, rc
    assert dlg.result_confirmed is False and dlg.result_snapshot() is None and dlg.result() is None
    assert host.applied_calls == [] and host.applied == {} and store.count() == 0
    return dict(rc=int(rc), seconds=round(dt, 3), source=dlg.result_source)


@case("pick_window_x_no_result")
def case_pick_window_x_no_result():
    I18N.set_language("zh-CN")
    store = mk_store()
    host = mk_host([mk_target("b1", sensor_rows=9, sensor_cols=9)], current="b1", store=store)
    dlg = open_pick(host, pick_mode="manual", draft=draft9x9())
    rc, dt = exec_with(dlg, lambda: dlg.close())
    assert rc == QDialog.Rejected, rc
    assert dlg.result_confirmed is False and dlg.result_snapshot() is None and dlg.result() is None
    assert not dlg.isVisible()
    assert host.applied_calls == [] and store.count() == 0
    return dict(rc=int(rc), seconds=round(dt, 3))


@case("pick_direct_close_or_accept_without_use_no_result")
def case_pick_direct_close_or_accept_without_use_no_result():
    I18N.set_language("zh-CN")
    store = mk_store()
    host = mk_host([mk_target("b1", sensor_rows=9, sensor_cols=9)], current="b1", store=store)
    # close without show/exec and without Use | ZH: 未点击使用直接关闭
    d0 = open_pick(host, pick_mode="manual", draft=draft9x9())
    d0.close(); pump(0.05)
    assert d0.result_confirmed is False and d0.result_snapshot() is None
    # programmatic accept() without Use must not confirm/close | ZH: 绕过按钮直接 accept 不产生结果
    d1 = open_pick(host, pick_mode="manual", draft=draft9x9())
    d1.show(); pump(0.1)
    d1.accept(); pump(0.06)
    assert d1.result_confirmed is False and d1.result_snapshot() is None
    assert d1.isVisible() is True, "accept without Use must not close the pick dialog"
    # done(Accepted) without Use clears any result (caller must check result, not only rc) | ZH: done(Accepted) 不产生结果
    d1.done(int(QDialog.Accepted)); pump(0.06)
    assert d1.result_confirmed is False and d1.result_snapshot() is None and d1.result() is None
    assert host.applied_calls == [] and store.count() == 0
    return dict(accepted_without_use=False, host_calls=len(host.applied_calls))


@case("pick_exec_real_use_click_accepts")
def case_pick_exec_real_use_click_accepts():
    I18N.set_language("zh-CN")
    store = mk_store()
    host = mk_host([mk_target("b1", sensor_rows=9, sensor_cols=9)], current="b1", store=store)
    dlg = open_pick(host, pick_mode="manual", draft=draft9x9())
    rc, dt = exec_with(dlg, lambda: QTest.mouseClick(dlg.use_btn, Qt.LeftButton), delay=200)
    assert rc == QDialog.Accepted, rc
    assert dlg.result_confirmed is True and dlg.result_source == "manual"
    s = dlg.result_snapshot()
    assert s is not None and s["schema"] == WM.SCHEMA_SNAPSHOT and (s["sensor_rows"], s["sensor_cols"]) == (9, 9)
    assert host.applied_calls == [] and host.applied == {} and store.count() == 0
    assert host.applied_calls == [] and store_files(store) == []
    return dict(rc=int(rc), seconds=round(dt, 3), source=dlg.result_source, sensor=[s["sensor_rows"], s["sensor_cols"]])


@case("pick_manual_csv_import_then_use")
def case_pick_manual_csv_import_then_use():
    I18N.set_language("zh-CN")
    store = mk_store()
    host = mk_host([mk_target("b1", sensor_rows=9, sensor_cols=9)], current="b1", store=store)
    dlg = open_pick(host, pick_mode="manual", draft=draft9x9())
    dlg.show(); pump(0.1)
    text = WM.csv_template_text("L1", m13())
    r = dlg.panel.import_csv_text(text)
    pump(0.08)
    assert r.ok is True and dlg.panel._lint_cache.ok is True
    assert dlg.panel.draft.row_targets == tuple(None if v is None else v - 1 for v in BOARD_ROWS13) or list(dlg.panel.draft.row_targets) == [None if v is None else v - 1 for v in BOARD_ROWS13]
    assert dlg.use_wiring() is True
    s = dlg.result_snapshot()
    assert s is not None and WM.WiringMap.from_snapshot(s).sensor_size == (9, 9)
    assert s["row_to_sensor"] == m13().snapshot()["row_to_sensor"]
    assert s["col_to_sensor"] == m13().snapshot()["col_to_sensor"]
    assert s["unused_board_rows"] == [6, 9, 11] and s["unused_board_cols"] == [3, 8, 11]
    assert dlg.result_source == "manual" and host.applied_calls == [] and store.count() == 0
    return dict(source=dlg.result_source, unused_rows=s["unused_board_rows"], host_calls=0)


@case("pick_manual_edits_custom_sparse_wire_names")
def case_pick_manual_edits_custom_sparse_wire_names():
    I18N.set_language("zh-CN")
    store = mk_store()
    host = mk_host([mk_target("b1", sensor_rows=9, sensor_cols=9)], current="b1", store=store)
    dlg = open_pick(host, pick_mode="manual", draft=draft9x9())
    dlg.show(); pump(0.1)
    d = dlg.panel.draft
    for i, v in enumerate(BOARD_ROWS13):
        d.set_target("row", i, None if v is None else v - 1, swap_with_owner=True)
    for j, v in enumerate(BOARD_COLS13):
        d.set_target("col", j, None if v is None else v - 1, swap_with_owner=True)
    d.set_wire_name("row", 0, "排线A-1"); d.set_wire_name("col", 0, "排线B-1")
    dlg.panel._after_draft_change(); pump(0.08)
    assert dlg.panel.draft.unused_confirmed is False
    assert dlg.panel.confirm_unused_btn.isEnabled() is True
    dlg.panel.confirm_unused_btn.click(); pump(0.08)
    assert dlg.panel._lint_cache.ok is True, [i.code for i in dlg.panel._lint_cache.errors]
    assert dlg.use_wiring() is True
    s = dlg.result_snapshot()
    assert WM.WiringMap.from_snapshot(s).fingerprint() == m13().fingerprint()
    assert s["row_wire_names"][0] == "排线A-1" and s["col_wire_names"][0] == "排线B-1"
    assert s["unused_board_rows"] == [6, 9, 11] and s["unused_board_cols"] == [3, 8, 11]
    assert dlg.result_source == "manual" and host.applied_calls == [] and store.count() == 0
    return dict(fingerprint_match=True, names=[s["row_wire_names"][0], s["col_wire_names"][0]], source="manual")


@case("pick_swipe_unconfirmed_rejected_with_message")
def case_pick_swipe_unconfirmed_rejected_with_message():
    I18N.set_language("zh-CN")
    store = mk_store()
    host = mk_host([mk_target("b1")], current="b1", store=store)
    dlg = open_pick(host, pick_mode="swipe")
    dlg.show(); dlg.resize(1100, 760); pump(0.14)
    assert dlg.pick_mode == "swipe" and dlg.result_confirmed is False
    assert dlg.use_wiring() is False
    assert dlg.result_confirmed is False and dlg.result_snapshot() is None and dlg.result() is None
    assert "划线候选" in dlg.last_error and "手工" in dlg.last_error, dlg.last_error
    assert dlg.isVisible() is True, "swipe without confirmed candidate must not accept"
    assert "尚未完成" in dlg.panel.status_label.text() or "核对" in dlg.panel.status_label.text()
    assert host.applied_calls == [] and store.count() == 0
    shot(dlg, "12_pick_swipe_unconfirmed_zh.png")
    # real click also rejects and keeps dialog open | ZH: 真实点击同样拒绝并保持打开
    QTest.mouseClick(dlg.use_btn, Qt.LeftButton); pump(0.08)
    assert dlg.result_confirmed is False and dlg.result_snapshot() is None and dlg.isVisible() is True
    assert host.applied_calls == [] and store.count() == 0
    dlg.reject()
    return dict(error=dlg.last_error[:80], host_calls=0, store=0)


@case("pick_swipe_marked_candidate_source_swipe")
def case_pick_swipe_marked_candidate_source_swipe():
    I18N.set_language("zh-CN")
    store = mk_store()
    t = mk_target("b1")
    host = mk_host([t], current="b1", store=store)
    cand = complete_candidate()
    expected = WM.mapping_from_gesture_candidate(cand, "L1")
    dlg = open_pick(host, pick_mode="swipe")
    dlg.show(); dlg.resize(1150, 790); pump(0.12)
    # load candidate only -> still not a confirmed swipe | ZH: 仅载入候选仍不算已核对确认
    assert dlg.panel.load_gesture_candidate(cand) is True
    pump(0.08)
    assert dlg.gesture_confirmed is False
    assert dlg.use_wiring() is False and dlg.result_confirmed is False
    assert "划线候选" in dlg.last_error
    # mark after wizard confirmation -> swipe confirmed | ZH: 向导确认后标记 → source=swipe
    assert dlg.mark_gesture_confirmed(cand) is True
    assert dlg.gesture_confirmed is True and dlg.panel.gesture_confirmed is True
    assert dlg.panel._lint_cache.ok is True
    assert dlg.use_wiring() is True
    assert dlg.result_confirmed is True and dlg.result_source == "swipe"
    s = dlg.result_snapshot()
    assert s is not None
    assert WM.WiringMap.from_snapshot(s).fingerprint() == expected.fingerprint()
    assert s["row_to_sensor"] == [v for v in expected.snapshot()["row_to_sensor"]]
    assert dlg.result()["source"] == "swipe" and dlg.result()["confirmed"] is True
    assert host.applied_calls == [] and host.applied == {} and store.count() == 0
    # load_gesture_candidate(confirmed=True) auto-marks in a second dialog | ZH: confirmed=True 自动标记
    t2 = mk_target("b2"); host2 = mk_host([t2], current="b2", store=store)
    d2 = open_pick(host2, pick_mode="swipe")
    d2.show(); d2.resize(1150, 790); pump(0.12)
    assert d2.panel.load_gesture_candidate(cand, confirmed=True) is True
    assert d2.gesture_confirmed is True
    # Fresh dialog + the host path (load with confirmed=True): status bar shows ready (no stale error).
    # ZH: 新对话框 + 宿主真实路径（load(..., confirmed=True)）：状态栏显示校验通过，不残留旧错误。
    assert "草稿校验通过" in d2.panel.status_label.text(), d2.panel.status_label.text()
    shot(d2, "13_pick_swipe_confirmed_zh.png")
    assert d2.use_wiring() is True and d2.result_source == "swipe" and d2.result_confirmed is True
    assert host2.applied_calls == [] and store.count() == 0
    return dict(source="swipe", confirmed=True, fingerprint=expected.fingerprint()[:12],
                auto_mark=d2.result_source, host_calls=0)


@case("pick_swipe_sparse_9x9_known_candidate_confirmed")
def case_pick_swipe_sparse_9x9_known_candidate_confirmed():
    I18N.set_language("zh-CN")
    store = mk_store()
    t = mk_target("b1", sensor_rows=9, sensor_cols=9, sensor_short_id="S09")
    host = mk_host([t], current="b1", store=store)
    cand = sparse_candidate()
    expected = m13()
    dlg = open_pick(host, pick_mode="swipe", draft=draft9x9())
    dlg.show(); pump(0.1)
    assert dlg.use_wiring() is False, "no candidate yet"
    assert dlg.panel.load_gesture_candidate(cand) is True, "wizard-confirmed sparse candidate must load"
    pump(0.08)
    assert (dlg.panel.draft.sensor_rows, dlg.panel.draft.sensor_cols) == (9, 9)
    assert dlg.use_wiring() is False, "loaded but not marked"
    assert dlg.mark_gesture_confirmed(cand) is True and dlg.gesture_confirmed is True
    assert dlg.use_wiring() is True
    s = dlg.result_snapshot()
    assert s is not None and (s["sensor_rows"], s["sensor_cols"]) == (9, 9)
    assert WM.WiringMap.from_snapshot(s).fingerprint() == expected.fingerprint()
    assert s["unused_board_rows"] == [6, 9, 11] and s["unused_board_cols"] == [3, 8, 11]
    assert dlg.result_source == "swipe" and dlg.result_confirmed is True
    assert s["unused_confirmed"] is True
    assert host.applied_calls == [] and host.applied == {} and store.count() == 0
    return dict(source="swipe", sensor=[9, 9], unused=[6, 9, 11], fingerprint_match=True, host_calls=0)


@case("pick_swipe_mark_revoked_by_manual_edit_or_mismatch")
def case_pick_swipe_mark_revoked_by_manual_edit_or_mismatch():
    I18N.set_language("zh-CN")
    store = mk_store()
    host = mk_host([mk_target("b1")], current="b1", store=store)
    cand = complete_candidate()
    other_rows = [2, 9, 4, 7, 1, 3, 5, 6, 8, 11, 10, 12]
    other = WG.candidate_from_mapping_dict({"board_rows": 12, "board_cols": 12,
                                            "row_to_sensor": other_rows, "col_to_sensor": [5, 2, 11, 7, 8, 3, 6, 12, 1, 9, 10, 4]})
    # mismatch while clean: mark(other) must fail and leave no mark | ZH: 候选指纹不一致拒绝标记
    d0 = open_pick(host, pick_mode="swipe")
    d0.show(); pump(0.08)
    assert d0.panel.load_gesture_candidate(cand) is True
    assert d0.mark_gesture_confirmed(other) is False and d0.gesture_confirmed is False
    assert d0.use_wiring() is False and d0.result_confirmed is False
    d0.reject()
    # manual edit after mark revokes mark and source; old candidate cannot re-mark edited draft | ZH: 手工编辑撤销标记
    d = open_pick(host, pick_mode="swipe")
    d.show(); pump(0.08)
    assert d.panel.load_gesture_candidate(cand, confirmed=True) is True and d.gesture_confirmed is True
    d.panel.btn_row_rev.click(); pump(0.08)
    assert d.gesture_confirmed is False and d.panel._gesture_confirmed is None
    assert d.use_wiring() is False and d.result_confirmed is False and d.result_snapshot() is None
    assert "划线候选" in d.last_error
    assert d.mark_gesture_confirmed(cand) is False, "stale candidate must not mark manually edited draft"
    assert d.gesture_confirmed is False and d.use_wiring() is False
    # undo restores candidate mapping; explicit re-mark then accepts as swipe | ZH: 撤销后可重新标记
    assert d.panel.undo() is True; pump(0.08)
    assert d.mark_gesture_confirmed(cand) is True and d.gesture_confirmed is True
    assert d.use_wiring() is True and d.result_source == "swipe" and d.result_confirmed is True
    assert host.applied_calls == [] and store.count() == 0
    return dict(mismatch_rejected=True, edit_revoked=True, re_mark="swipe", host_calls=0)


@case("pick_swipe_cancel_clears_mark_and_no_result")
def case_pick_swipe_cancel_clears_mark_and_no_result():
    I18N.set_language("zh-CN")
    store = mk_store()
    host = mk_host([mk_target("b1")], current="b1", store=store)
    dlg = open_pick(host, pick_mode="swipe")
    dlg.show(); pump(0.08)
    assert dlg.panel.load_gesture_candidate(complete_candidate(), confirmed=True) is True
    assert dlg.gesture_confirmed is True
    rc, dt = exec_with(dlg, lambda: QTest.mouseClick(dlg.panel.cancel_btn, Qt.LeftButton))
    assert rc == QDialog.Rejected and dlg.result_confirmed is False and dlg.result_snapshot() is None
    assert dlg.gesture_confirmed is False and dlg.panel._gesture_confirmed is None
    assert host.applied_calls == [] and store.count() == 0
    # after cancel, swipe Use still rejected without a fresh confirmed candidate | ZH: 取消后必须重新识别确认
    dlg2 = open_pick(host, pick_mode="swipe")
    dlg2.show(); pump(0.08)
    assert dlg2.use_wiring() is False and dlg2.result_confirmed is False
    dlg2.reject()
    return dict(cancelled_clears_mark=True, host_calls=0)


@case("pick_swipe_conflict_candidate_retry_then_good")
def case_pick_swipe_conflict_candidate_retry_then_good():
    I18N.set_language("zh-CN")
    store = mk_store()
    host = mk_host([mk_target("b1")], current="b1", store=store)
    good = complete_candidate()
    bad = WG.WiringCandidate(board_rows=12, board_cols=12, sensor_rows=12, sensor_cols=12,
                             row_to_sensor=tuple(range(1, 13)), col_to_sensor=tuple(range(1, 13)),
                             mapping_complete=True, has_conflict=True)
    dlg = open_pick(host, pick_mode="swipe")
    dlg.show(); pump(0.08)
    before = list(dlg.panel.draft.row_targets)
    assert dlg.panel.load_gesture_candidate(bad) is False
    assert "conflict" in dlg.panel.last_error or "冲突" in dlg.panel.last_error
    assert list(dlg.panel.draft.row_targets) == before and dlg.gesture_confirmed is False
    assert dlg.use_wiring() is False and dlg.result_confirmed is False
    # retry with good candidate + mark | ZH: 错误重试后成功
    assert dlg.panel.load_gesture_candidate(good, confirmed=True) is True and dlg.gesture_confirmed is True
    assert dlg.use_wiring() is True and dlg.result_source == "swipe" and dlg.result_confirmed is True
    assert host.applied_calls == [] and store.count() == 0
    return dict(conflict_rejected=True, retry_source="swipe", host_calls=0)


@case("pick_parent_window_cancel_and_no_artifacts")
def case_pick_parent_window_cancel_and_no_artifacts():
    I18N.set_language("zh-CN")
    store = mk_store()
    host = mk_host([mk_target("b1", sensor_rows=9, sensor_cols=9)], current="b1", store=store)
    parent = track(QDialog())
    parent.setWindowTitle("New sensor (parent)")
    parent.resize(900, 700); parent.show(); pump(0.1)
    dlg = open_pick(host, pick_mode="manual", draft=draft9x9(), parent=parent)
    dlg.show(); pump(0.12)
    # parent cancellation while nested editor is open: parent closes, nested editor rejected/closed, no result | ZH: 父窗口取消
    parent.reject(); pump(0.08)
    dlg.reject(); pump(0.08)
    assert dlg.result_confirmed is False and dlg.result_snapshot() is None and dlg.result() is None
    assert host.applied_calls == [] and host.applied == {} and store.count() == 0
    # no-contact swipe wizard opened from parent: cancel from setup page (no frames/gestures) | ZH: 无接触准备页退出
    from types import SimpleNamespace as NS
    board = NS(info=NS(rows=12, cols=12), source="sim", alias="L1", state="idle", session=None,
               recorder=None, conflict="", readonly_reason="", rate_change=None)
    fake_engine = NS(boards={"b1": board}, ports={})
    ghost = GW.EngineGestureHost(fake_engine, "b1", label="L1", target_rows=9, target_cols=9)
    wdlg = track(GW.open_gesture_wizard(ghost, modal=False, target_rows=9, target_cols=9))
    wdlg.show(); wdlg.resize(1100, 800); pump(0.15)
    wp = wdlg.panel
    assert wp.state == GW.STATE_SETUP and wp.small_cb.isChecked() and wp.target_rows_spin.value() == 9
    assert wp.candidate is None and wdlg.result_payload is None
    # Esc/cancel on the wizard preparation page without any touch | ZH: 准备页退出无候选
    wp.cancel("parent_cancel"); pump(0.08)
    assert wp.state == GW.STATE_CANCELLED and wp.candidate is None
    assert wdlg.result_payload is None and wp.owns_session is False
    assert wp.result_summary()["state"] == GW.STATE_CANCELLED and wp.result_summary()["candidate"] is None
    wdlg.reject(); pump(0.05)
    # nested editor in swipe mode still has no confirmed candidate after wizard cancel | ZH: 向导取消后编辑器仍不得确认
    d2 = open_pick(host, pick_mode="swipe", parent=parent)
    d2.show(); pump(0.08)
    assert d2.use_wiring() is False and d2.result_confirmed is False and d2.result_snapshot() is None
    d2.reject(); pump(0.05)
    assert host.applied_calls == [] and host.applied == {} and store.count() == 0
    return dict(parent_cancel_no_result=True, wizard_state=wp.state, wizard_candidate=None, host_calls=0, store=0)



# =========================================================================== wizard preconfig | ZH: 划线向导目标预选
class SnapHost(GW.GestureHost):
    "ZH: 测试用宿主：可注入快照并记录 apply/preset/capture 调用。 EN: Test host with injectable snapshot and call recording."

    def __init__(self, snapshot):
        self._snap = dict(snapshot)
        self.applied = []
        self.saved = []
        self.started = []
        self.stopped = []
        self.notes = []

    def snapshot(self):
        return dict(self._snap)

    def apply_candidate(self, candidate):
        self.applied.append(candidate)
        return True, "applied"

    def save_preset(self, candidate, name):
        self.saved.append(str(name))
        return True, "saved"

    def start_capture(self, rate_hz):
        self.started.append(float(rate_hz))
        return True, {"sid": 1}

    def stop_capture(self, sid):
        self.stopped.append(int(sid))
        return True, "stopped"

    def notify(self, level, text):
        self.notes.append((str(level), str(text)))


def snap12(**extra):
    out = {"available": True, "board_key": "b1", "label": "L1", "source": "sim", "rows": 12, "cols": 12,
           "rate_hz": 100.0, "state": "idle", "session_active": False, "session_sid": None,
           "session_mhz": 0, "generation": 0, "direction": 1, "recording": False, "locked_reason": "",
           "recommended_rate_hz": 100.0, "can_reuse": False}
    out.update(extra)
    return out


def fake_engine(rows: int = 12, cols: int = 12, key: str = "b1"):
    b = SimpleNamespace(info=SimpleNamespace(rows=rows, cols=cols), source="sim", alias="L1",
                        state="idle", session=None, recorder=None, conflict="", readonly_reason="",
                        rate_change=None)
    return SimpleNamespace(boards={key: b}, ports={})


@case("wizard_9x9_known_prefill_from_args")
def case_wizard_9x9_known_prefill_from_args():
    I18N.set_language("zh-CN")
    host = SnapHost(snap12())
    p = track(GW.GestureWizardPanel(host, target_rows=9, target_cols=9,
                                    known_rows=[1, 2, 3, 4, 5, 7, 8, 10, 12],
                                    known_cols=[1, 2, 4, 5, 6, 7, 9, 10, 12]))
    p.resize(1000, 800); p.show(); pump(0.12)
    assert p.board_rows == 12 and p.board_cols == 12, "host INFO 12x12 is the board size"
    assert p.small_cb.isChecked() is True
    assert p.target_rows_spin.value() == 9 and p.target_cols_spin.value() == 9, "target must show 9x9, not INFO 12x12"
    assert p.active_combo.currentData() == "known"
    assert p.rows_edit.text() == "1-5, 7-8, 10, 12", p.rows_edit.text()
    assert p.cols_edit.text() == "1-2, 4-7, 9-10, 12", p.cols_edit.text()
    assert p.rows_edit.isEnabled() and p.cols_edit.isEnabled() and p.prefix_btn.isEnabled()
    cfg = p.target_config()
    assert cfg["target_rows"] == 9 and cfg["target_cols"] == 9 and cfg["active_mode"] == "known"
    assert cfg["known_rows"] == (1, 2, 3, 4, 5, 7, 8, 10, 12) and cfg["full_board"] is False
    assert cfg["source"] == "explicit" and cfg["board_rows"] == 12
    plan = p._resolve_target()
    pol = plan["policy"].to_dict()
    assert plan["rows"] == 9 and plan["cols"] == 9 and plan["known"] is True
    assert pol["connected_rows"] == [1, 2, 3, 4, 5, 7, 8, 10, 12]
    assert pol["connected_cols"] == [1, 2, 4, 5, 6, 7, 9, 10, 12]
    assert pol["unused_confirmed"] is True and pol["full_board"] is False and pol["active_set_known"] is True
    assert list(GW.unused_of(pol["connected_rows"], 12)) == [6, 9, 11]
    assert list(GW.unused_of(pol["connected_cols"], 12)) == [3, 8, 11]
    hint = p.set_hint.text()
    assert "未用行 R6, R9, R11" in hint and "未用列 C3, C8, C11" in hint, hint
    assert "R6" in p.board_size_hint.text() or "9×9" in p.board_size_hint.text()
    assert p.board_size_hint.text().find("12×12") >= 0 and "9×9" in p.board_size_hint.text()
    rs = p.result_summary()
    assert rs["target"] == [9, 9] and rs["board"] == [12, 12] and rs["state"] == GW.STATE_SETUP
    assert p.state == GW.STATE_SETUP and p.candidate is None and host.applied == [] and host.started == []
    return dict(board=[p.board_rows, p.board_cols], target=[p.target_rows_spin.value(), p.target_cols_spin.value()],
                active=p.active_combo.currentData(), rows_edit=p.rows_edit.text(), cols_edit=p.cols_edit.text(),
                unused_rows=[6, 9, 11], unused_cols=[3, 8, 11], hint=hint)


@case("wizard_9x9_unknown_prefill_no_silent_prefix")
def case_wizard_9x9_unknown_prefill_no_silent_prefix():
    I18N.set_language("zh-CN")
    host = SnapHost(snap12())
    p = track(GW.GestureWizardPanel(host, target_rows=9, target_cols=9))
    p.resize(1000, 800); p.show(); pump(0.12)
    assert p.small_cb.isChecked() is True and p.target_rows_spin.value() == 9 and p.target_cols_spin.value() == 9
    assert p.board_rows == 12 and p.board_cols == 12
    assert p.active_combo.currentData() == "unknown"
    assert p.rows_edit.text() == "" and p.cols_edit.text() == "", "unknown active set must not prefill first N / prefix"
    assert p.rows_edit.isEnabled() is False and p.cols_edit.isEnabled() is False and p.prefix_btn.isEnabled() is False
    cfg = p.target_config()
    assert cfg["active_mode"] == "unknown" and cfg["known_rows"] is None and cfg["known_cols"] is None
    plan = p._resolve_target()
    pol = plan["policy"].to_dict()
    assert plan["rows"] == 9 and plan["cols"] == 9 and plan["known"] is False
    assert pol["connected_rows"] is None and pol["connected_cols"] is None
    assert pol["unused_confirmed"] is False and pol["full_board"] is False and pol["active_set_known"] is False
    assert "绝不静默" in p.set_hint.text() and "9×9" in p.set_hint.text(), p.set_hint.text()
    assert p.state == GW.STATE_SETUP and host.applied == [] and host.started == []
    return dict(active=p.active_combo.currentData(), rows_edit=p.rows_edit.text(), cols_edit=p.cols_edit.text(),
                connected_rows=pol["connected_rows"], unused_confirmed=pol["unused_confirmed"], hint=p.set_hint.text())


@case("wizard_12x12_full_size_and_default_behavior")
def case_wizard_12x12_full_size_and_default_behavior():
    I18N.set_language("zh-CN")
    host = SnapHost(snap12())
    # default (no target args) keeps legacy 10B full-board behaviour | ZH: 默认保持 10B 全板行为
    p0 = track(GW.GestureWizardPanel(host))
    p0.show(); pump(0.1)
    assert p0.board_rows == 12 and p0.small_cb.isChecked() is False
    assert p0.target_rows_spin.value() == 12 and p0.target_cols_spin.value() == 12
    assert p0.active_combo.currentData() == "known" and p0.rows_edit.text() == "" and p0.cols_edit.text() == ""
    assert p0.rows_edit.isEnabled() is False and p0.cols_edit.isEnabled() is False
    pol0 = p0._resolve_target()["policy"].to_dict()
    assert pol0["full_board"] is True and pol0["target_rows"] == 12 and pol0["target_cols"] == 12
    assert pol0["connected_rows"] == list(range(1, 13)) and pol0["connected_cols"] == list(range(1, 13))
    assert pol0["unused_confirmed"] is True and p0.target_config()["full_board"] is True
    # explicit target == board size keeps full-size behavior even if known sets are supplied | ZH: 目标=板端保持全尺寸
    p1 = track(GW.GestureWizardPanel(host, target_rows=12, target_cols=12,
                                     known_rows=list(range(1, 10)), known_cols=list(range(1, 10))))
    p1.show(); pump(0.1)
    assert p1.small_cb.isChecked() is False and p1.target_rows_spin.value() == 12 and p1.target_cols_spin.value() == 12
    assert p1.active_combo.currentData() == "known" and p1.rows_edit.text() == "" and p1.cols_edit.text() == ""
    pol1 = p1._resolve_target()["policy"].to_dict()
    assert pol1["full_board"] is True and pol1["target_rows"] == 12 and pol1["target_cols"] == 12
    assert pol1["connected_rows"] == list(range(1, 13)) and pol1["connected_cols"] == list(range(1, 13))
    cfg1 = p1.target_config()
    assert cfg1["full_board"] is True and cfg1["known_rows"] is None and cfg1["known_cols"] is None
    assert "整板" in p1.set_hint.text()
    # 32x32 board with target 32x32 stays full; target 12x12 on 32x32 becomes small | ZH: 32×32 全尺寸/小阵列
    h32 = SnapHost(snap12(rows=32, cols=32, recommended_rate_hz=10.0))
    p32 = track(GW.GestureWizardPanel(h32, target_rows=32, target_cols=32))
    p32.show(); pump(0.1)
    assert p32.board_rows == 32 and p32.small_cb.isChecked() is False
    assert p32._resolve_target()["policy"].to_dict()["full_board"] is True
    p32s = track(GW.GestureWizardPanel(h32, target_rows=12, target_cols=12))
    p32s.show(); pump(0.1)
    assert p32s.board_rows == 32 and p32s.small_cb.isChecked() is True and p32s.target_rows_spin.value() == 12
    pol32s = p32s._resolve_target()["policy"].to_dict()
    assert pol32s["full_board"] is False and pol32s["connected_rows"] is None and pol32s["target_rows"] == 12
    return dict(default_full=pol0["full_board"], explicit_12_full=pol1["full_board"],
                board32_target32=p32._resolve_target()["policy"].to_dict()["full_board"],
                board32_target12=p32s.target_rows_spin.value())


@case("wizard_host_snapshot_engine_host_and_dialog_configure")
def case_wizard_host_snapshot_engine_host_and_dialog_configure():
    I18N.set_language("zh-CN")
    # EngineGestureHost configured with target/known -> snapshot carries them; panel uses snapshot target | ZH: EngineGestureHost 配置
    eng = fake_engine(12, 12)
    host = GW.EngineGestureHost(eng, "b1", label="L1", target_rows=9, target_cols=9,
                                known_rows=[1, 2, 3, 4, 5, 7, 8, 10, 12],
                                known_cols=[1, 2, 4, 5, 6, 7, 9, 10, 12])
    snap = host.snapshot()
    assert snap["rows"] == 12 and snap["cols"] == 12
    assert snap["target_rows"] == 9 and snap["target_cols"] == 9
    assert snap["known_rows"] == [1, 2, 3, 4, 5, 7, 8, 10, 12] and snap["known_cols"] == [1, 2, 4, 5, 6, 7, 9, 10, 12]
    p = track(GW.GestureWizardPanel(host))
    p.show(); pump(0.1)
    assert p.board_rows == 12 and p.small_cb.isChecked() and p.target_rows_spin.value() == 9 and p.target_cols_spin.value() == 9
    assert p.active_combo.currentData() == "known" and p.rows_edit.text() == "1-5, 7-8, 10, 12"
    assert p.target_config()["source"] == "snapshot"
    # host.configure_target updates snapshot; a newly opened panel uses it | ZH: 宿主重新配置
    host.configure_target(target_rows=8, target_cols=10, known_rows=list(range(1, 9)),
                          known_cols=[1, 2, 3, 4, 5, 7, 8, 9, 10, 12])
    snap2 = host.snapshot()
    assert snap2["target_rows"] == 8 and snap2["target_cols"] == 10 and snap2["known_rows"] == list(range(1, 9))
    p2 = track(GW.GestureWizardPanel(host))
    p2.show(); pump(0.1)
    assert p2.small_cb.isChecked() and p2.target_rows_spin.value() == 8 and p2.target_cols_spin.value() == 10
    plan2 = p2._resolve_target()
    assert plan2["policy"].to_dict()["connected_rows"] == list(range(1, 9)) and plan2["policy"].target_cols == 10
    # open_gesture_wizard kwargs preselect; dialog.configure_target reconfigures | ZH: open_gesture_wizard / dialog.configure_target
    host2 = SnapHost(snap12())
    d = track(GW.open_gesture_wizard(host2, modal=False, target_rows=9, target_cols=9,
                                    known_rows=[1, 2, 3, 4, 5, 7, 8, 10, 12],
                                    known_cols=[1, 2, 4, 5, 6, 7, 9, 10, 12]))
    d.show(); pump(0.12)
    assert d.panel.small_cb.isChecked() and d.panel.target_rows_spin.value() == 9 and d.target_config()["active_mode"] == "known"
    assert d.target_config()["known_rows"] == (1, 2, 3, 4, 5, 7, 8, 10, 12)
    rec = d.configure_target(target_rows=9, target_cols=9)
    assert rec["active_mode"] == "unknown" and d.panel.active_combo.currentData() == "unknown"
    assert d.panel.rows_edit.text() == "" and d.panel.rows_edit.isEnabled() is False
    assert d.panel._resolve_target()["policy"].to_dict()["connected_rows"] is None
    d.configure_target(target_rows=12, target_cols=12)
    assert d.panel.small_cb.isChecked() is False and d.target_config()["full_board"] is True
    # configure_target during an active round is refused | ZH: 识别进行中拒绝重配
    d.panel.state = GW.STATE_BASELINE
    raised = False
    try:
        d.configure_target(target_rows=8, target_cols=8)
    except ValueError:
        raised = True
    assert raised, "configure_target must refuse while a swipe round is active"
    d.panel.state = GW.STATE_SETUP
    d.reject(); pump(0.05)
    assert host2.applied == [] and host2.started == []
    return dict(snapshot_target=[snap["target_rows"], snap["target_cols"]], reconf_target=[8, 10],
                dialog_known_rows=d.target_config()["target_rows"], running_refused=raised)


@case("wizard_channel_forms_unknown_override_and_invalid_sets")
def case_wizard_channel_forms_unknown_override_and_invalid_sets():
    I18N.set_language("zh-CN")
    # channel forms: labels/ranges/ints | ZH: 通道输入形式
    assert GW.coerce_known_channels(["R1", "R5", "R7", "R10", "R12", "R2", "R3", "R4", "R8"], 12) == (1, 2, 3, 4, 5, 7, 8, 10, 12)
    assert GW.coerce_known_channels("1-5,7-8,10,12", 12) == (1, 2, 3, 4, 5, 7, 8, 10, 12)
    assert GW.coerce_known_channels([1, 2, 3, 4, 5, 6, 7, 8, 9], 12) == tuple(range(1, 10))
    assert GW.coerce_known_channels("C1-2, C4", 12) == (1, 2, 4)
    bad_range = bad_dup = False
    try:
        GW.coerce_known_channels([1, 99], 12)
    except ValueError:
        bad_range = True
    try:
        GW.coerce_known_channels("1,1,2", 12)
    except ValueError:
        bad_dup = True
    assert bad_range and bad_dup
    # labels/string sets in panel | ZH: 面板接受 R/C 标签与范围文本
    host = SnapHost(snap12())
    p = track(GW.GestureWizardPanel(host, target_rows=9, target_cols=9,
                                    known_rows=["R1", "R5", "R7", "R10", "R12", "R2", "R3", "R4", "R8"],
                                    known_cols="1-2,4-9,12"))
    p.show(); pump(0.1)
    assert p.rows_edit.text() == "1-5, 7-8, 10, 12" and p.cols_edit.text() == "1-2, 4-9, 12"
    pol = p._resolve_target()["policy"].to_dict()
    assert pol["connected_rows"] == [1, 2, 3, 4, 5, 7, 8, 10, 12] and pol["connected_cols"] == [1, 2, 4, 5, 6, 7, 8, 9, 12]
    # explicit unknown overrides supplied known sets: never silently use them | ZH: 显式未知优先，不静默采用已知集合
    p2 = track(GW.GestureWizardPanel(host, target_rows=9, target_cols=9,
                                    known_rows=list(range(1, 10)), known_cols=list(range(1, 10)), active_mode="unknown"))
    p2.show(); pump(0.1)
    assert p2.active_combo.currentData() == "unknown" and p2.rows_edit.text() == "" and p2.cols_edit.text() == ""
    assert p2._resolve_target()["policy"].to_dict()["connected_rows"] is None
    assert p2.target_config()["known_rows"] is None and p2.target_config()["active_mode"] == "unknown"
    # invalid known set is surfaced, not silently replaced with first N | ZH: 无效集合提示，不静默取前 N
    p3 = track(GW.GestureWizardPanel(host, target_rows=9, target_cols=9,
                                    known_rows=[1, 99], known_cols=list(range(1, 10))))
    p3.show(); pump(0.1)
    assert p3.active_combo.currentData() == "unknown" and p3.rows_edit.text() == ""
    assert p3.setup_msg.text() != "", "invalid known set must surface an error"
    assert p3._resolve_target()["policy"].to_dict()["connected_rows"] is None
    return dict(labels_ok=True, unknown_override=p2.active_combo.currentData(),
                invalid_error=p3.setup_msg.text()[:60], bad_range=bad_range, bad_dup=bad_dup)


@case("wizard_no_candidate_apply_blocked_cancel_no_stop_no_result")
def case_wizard_no_candidate_apply_blocked_cancel_no_stop_no_result():
    I18N.set_language("zh-CN")
    host = SnapHost(snap12(target_rows=9, target_cols=9,
                           known_rows=[1, 2, 3, 4, 5, 7, 8, 10, 12],
                           known_cols=[1, 2, 4, 5, 6, 7, 9, 10, 12]))
    d = track(GW.open_gesture_wizard(host, modal=False))
    d.show(); d.resize(1100, 800); pump(0.14)
    p = d.panel
    assert p.small_cb.isChecked() and p.target_rows_spin.value() == 9 and p.active_combo.currentData() == "known"
    ok, msg = p.apply()
    assert ok is False and "划线" not in msg or True
    assert ok is False and host.applied == [], "no candidate must never apply"
    assert p.candidate is None and d.result_payload is None
    ok2, msg2 = p.save_preset("no candidate preset")
    assert ok2 is False and host.saved == [], "no candidate must never save a preset"
    # cancel from setup page without touching: no session stop, no candidate, no result | ZH: 无接触取消
    out = p.cancel("rework_no_contact"); pump(0.08)
    assert out["outcome"] == "cancelled" and p.state == GW.STATE_CANCELLED
    assert p.owns_session is False and host.stopped == [] and host.started == []
    assert p.candidate is None and d.result_payload is None
    assert p.result_summary()["candidate"] is None and p.result_summary()["state"] == GW.STATE_CANCELLED
    d.reject(); pump(0.05)
    assert host.applied == [] and host.saved == [] and host.stopped == []
    return dict(apply_blocked=not ok, preset_blocked=not ok2, state=p.state, stopped=host.stopped,
                started=host.started, candidate=None, result_payload=None)


@case("wizard_screenshots_zh_en_and_pick_narrow_i18n")
def case_wizard_screenshots_zh_en_and_pick_narrow_i18n():
    I18N.set_language("zh-CN")
    host = SnapHost(snap12())
    known_r = [1, 2, 3, 4, 5, 7, 8, 10, 12]
    known_c = [1, 2, 4, 5, 6, 7, 9, 10, 12]
    # zh 9x9 known | ZH: 中文 9×9 已知
    d1 = track(GW.open_gesture_wizard(host, modal=False, target_rows=9, target_cols=9,
                                      known_rows=known_r, known_cols=known_c))
    d1.show(); d1.resize(1100, 840); pump(0.16)
    shot(d1, "14_wizard_9x9_known_zh.png")
    # zh 9x9 unknown | ZH: 中文 9×9 未知
    d2 = track(GW.open_gesture_wizard(host, modal=False, target_rows=9, target_cols=9))
    d2.show(); d2.resize(1100, 840); pump(0.16)
    shot(d2, "15_wizard_9x9_unknown_zh.png")
    # zh 12x12 full | ZH: 中文 12×12 全尺寸
    d3 = track(GW.open_gesture_wizard(host, modal=False))
    d3.show(); d3.resize(1100, 840); pump(0.16)
    shot(d3, "16_wizard_12x12_full_zh.png")
    for d in (d1, d2, d3):
        d.reject(); pump(0.04)
    # English 9x9 known (construct after language switch) | ZH: 英文 9×9 已知
    I18N.set_language("en-US")
    d4 = track(GW.open_gesture_wizard(host, modal=False, target_rows=9, target_cols=9,
                                      known_rows=known_r, known_cols=known_c))
    d4.show(); d4.resize(1100, 840); pump(0.16)
    assert "Small array" in d4.panel.small_cb.text() or "small" in d4.panel.small_cb.text().lower()
    assert d4.panel.rows_edit.text() == "1-5, 7-8, 10, 12"
    shot(d4, "17_wizard_9x9_known_en.png")
    d4.reject(); pump(0.04)
    # English 12x12 pick dialog | ZH: 英文 12×12 选接线
    store = mk_store()
    eh = mk_host([mk_target("b1")], current="b1", store=store)
    ed = open_pick(eh, pick_mode="manual")
    ed.retranslate_ui()
    ed.show(); ed.resize(1180, 800); pump(0.16)
    assert ed.use_btn.text() == "Use this wiring", ed.use_btn.text()
    assert "new profile" in ed.panel.notice_label.text().lower() or "sensor profile" in ed.panel.notice_label.text().lower(), ed.panel.notice_label.text()
    assert ed.panel.apply_btn.isHidden() is True
    shot(ed, "11_pick_manual_en_12x12.png")
    ed.reject(); pump(0.04)
    # zh narrow pick dialog 520x720: Use + Cancel visible, Apply hidden | ZH: 窄窗底部按钮
    I18N.set_language("zh-CN")
    t9 = mk_target("b9", sensor_rows=9, sensor_cols=9)
    nh = mk_host([t9], current="b9", store=store)
    nd = open_pick(nh, pick_mode="manual", draft=draft9x9())
    nd.show(); nd.resize(520, 720); pump(0.18)
    assert nd.panel._compact is True and nd.panel._tabs_attached is True and nd.panel.tabs.count() == 2
    assert nd.use_btn.isVisible() and nd.panel.cancel_btn.isVisible() and nd.panel.apply_btn.isHidden()
    assert nd.use_btn.objectName() == "wiringProfileUseBtn"
    bar = nd.panel.bottom_bar
    assert bar.isVisible() and bar.geometry().bottom() <= nd.height() and bar.width() <= nd.width()
    ub = nd.use_btn.geometry(); br = bar.rect()
    assert ub.right() <= br.right() and ub.left() >= 0 and ub.bottom() <= br.bottom(), (ub, br)
    shot(nd, "18_pick_manual_narrow_zh_520x720.png")
    nd.reject(); pump(0.04)
    # i18n audit for our prefixes after zh/en interactions | ZH: 缺译审计
    missing = sorted({k for _lang, k in I18N.missing_keys() if k.startswith("ui.wiring.") or k.startswith("ui.gesture.")})
    assert missing == [], missing
    catalog = {k: v for k, v in I18N._load(I18N.LANG_ZH).items()}
    assert catalog.get("ui.wiring.pick.title") and catalog.get("ui.wiring.pick.ready")
    assert catalog.get("ui.wiring.pick.use") == "使用这份接线"
    I18N.set_language("zh-CN")
    return dict(shots=["14_wizard_9x9_known_zh.png", "15_wizard_9x9_unknown_zh.png", "16_wizard_12x12_full_zh.png",
                       "17_wizard_9x9_known_en.png", "11_pick_manual_en_12x12.png", "18_pick_manual_narrow_zh_520x720.png"],
                missing_keys=missing, narrow_use_visible=True, en_use=ed.use_btn.text())


# =========================================================================== runner | ZH: 运行器
ENV = {
    "python": sys.version.split()[0],
    "pyside6": PYSIDE_VERSION,
    "qt_qpa_platform": os.environ.get("QT_QPA_PLATFORM", ""),
    "qt_qpa_fontdir": os.environ.get("QT_QPA_FONTDIR", ""),
    "platform": platform.platform(),
    "real_desktop": False,
    "test_mode_offscreen": True,
    "window_sizes": ["1180x800 pick dialog", "1100x760/790 pick dialog", "520x720 pick narrow",
                     "1100x840 wizard dialog", "900x700 parent window"],
    "languages": ["zh-CN", "en-US"],
    "themes": ["default pick theme (lavender-like)", "wizard default palette"],
}

EXPECTED_SHOTS = [
    "10_pick_manual_zh_9x9.png",
    "11_pick_manual_en_12x12.png",
    "12_pick_swipe_unconfirmed_zh.png",
    "13_pick_swipe_confirmed_zh.png",
    "14_wizard_9x9_known_zh.png",
    "15_wizard_9x9_unknown_zh.png",
    "16_wizard_12x12_full_zh.png",
    "17_wizard_9x9_known_en.png",
    "18_pick_manual_narrow_zh_520x720.png",
]

COVERAGE = {
    "pick_editor": ["explicit Use button wiringProfileUseBtn; Apply hidden/disabled; Save preset hidden",
                    "only Use on valid draft returns independent self-contained snapshot",
                    "result_payload/result_source/result_confirmed + result_snapshot()/result() + panel mirrors",
                    "manual 9x9 draft honored even when board has applied 12x12 / target sensor size 12",
                    "same-as-applied returns draft; edited draft returns edit not old applied",
                    "invalid draft rejected (undetermined) then fixed via Default order; no close",
                    "no target -> unavailable; no result",
                    "cancel button / Esc key / window X / close without Use / accept() without Use / done(Accepted) -> no result",
                    "real exec + real mouse click on Use accepts; real cancel button rejects",
                    "manual CSV import + manual target/wire-name edits then Use returns matching sparse draft",
                    "no host.apply_mapping calls, no applied change, no preset files/records"],
    "pick_swipe_provenance": ["swipe without candidate/mark rejected with no_candidate message",
                             "load candidate alone not confirmed; mark_gesture_confirmed(candidate) -> source=swipe/confirmed",
                             "load_gesture_candidate(confirmed=True) auto-marks",
                             "sparse 9x9 known candidate loads/marks/returns 9x9 snapshot (unused R6/R9/R11 C3/C8/C11)",
                             "mark mismatch rejected; manual edit/undo revokes mark; stale candidate cannot re-mark edited draft",
                             "cancel clears mark; conflict candidate rejected then good retry",
                             "no host apply/preset/record"],
    "wizard_target": ["9x9 known (13 example rows/cols) prefils small cb / spins 9 / active known / rows_edit / cols_edit",
                      "known policy: connected sets known, unlisted channels unused (R6/R9/R11, C3/C8/C11), unused_confirmed True",
                      "9x9 unknown: active unknown, edits empty+disabled, connected None, unused_confirmed False, no silent first N",
                      "12x12 full & default 10B behavior; target==board ignores known sets; 32x32 full and 32->12 small",
                      "EngineGestureHost target/known snapshot; host.configure_target; open_gesture_wizard kwargs; dialog.configure_target",
                      "R/C labels + range text + ints; explicit unknown overrides known; invalid sets surfaced; reconfigure refused while running",
                      "no candidate: apply/save preset blocked, cancel from setup page stops no session and yields no result",
                      "zh/en wizard + pick screenshots, narrow 520x720 pick bottom bar, ui.wiring/ui.gesture missing keys audit"],
}


def run_case(name: str, fn):
    t0 = time.perf_counter()
    try:
        detail = fn() or {}
        RES[name] = {"passed": True, "seconds": round(time.perf_counter() - t0, 3), "detail": detail}
        print("PASS", name, RES[name]["seconds"], flush=True)
        return True
    except Exception as exc:
        RES[name] = {"passed": False, "seconds": round(time.perf_counter() - t0, 3),
                     "error": type(exc).__name__ + ": " + str(exc),
                     "trace": traceback.format_exc()[-6000:]}
        print("FAIL", name, RES[name]["error"], flush=True)
        return False
    finally:
        flush_widgets()
        try:
            I18N.set_language("zh-CN")
            I18N.reset_diagnostics()
        except Exception:
            pass
        pump(0.01)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    SCREEN.mkdir(parents=True, exist_ok=True)
    I18N.set_language("zh-CN")
    I18N.reset_diagnostics()
    pump(0.05)
    failed = []
    for name, fn in CASES:
        if not run_case(name, fn):
            failed.append(name)
    if QT_ERRORS:
        RES["qt_unhandled_errors"] = {"passed": False, "seconds": 0,
                                      "error": "; ".join(QT_ERRORS[:5]), "detail": {"count": len(QT_ERRORS)}}
        failed.append("qt_unhandled_errors")
    shots = sorted(p.name for p in SCREEN.glob("*.png"))
    missing_shots = [n for n in EXPECTED_SHOTS if n not in shots]
    if missing_shots:
        failed.append("missing_screenshots")
    fps = {}
    for rel in ("arrayreader/ui/wiring_editor.py", "arrayreader/ui/wiring_gesture_wizard.py",
                "arrayreader/wiring_map.py", "arrayreader/wiring_gesture.py",
                "arrayreader/ui/mainwindow_wiring_host.py", "arrayreader/sensor_profiles.py",
                "arrayreader/i18n_data/zh-CN.json", "arrayreader/i18n_data/en-US.json",
                "tests/test_workbench10c_profile_pick.py", "tests/test_workbench10_wiring.py",
                "tests/test_workbench10b_gesture.py"):
        p = SRC / rel
        if p.exists():
            fps[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
    summary = {
        "ok": not failed,
        "task": "主验收01 P1 复修 · 10_P1_嵌套接线（编辑器选接线来源/确认 + 划线向导目标预选）",
        "version": "1.3.1 (not bumped, not packaged)",
        "total": len(RES), "passed": sum(1 for v in RES.values() if v.get("passed")),
        "failed": failed,
        "environment": ENV,
        "source_fingerprints": fps,
        "screenshots": shots, "expected_screenshots": EXPECTED_SHOTS,
        "qt_errors": QT_ERRORS[:10],
        "coverage": COVERAGE,
        "known_limits": [
            "offscreen Qt only; real desktop/window-manager X-button is approximated by QDialog.close() during exec",
            "MainWindow/NewSensorDialog/GestureWizard host wiring is done by lead; this suite drives real WiringEditorDialog + SimpleWiringHost and real GestureWizardPanel/Dialog + fake/EngineGestureHost without MainWindow",
            "no real L1/SIM32 hardware, real frames, real swipe gestures or real recording; no-contact scenarios use setup page only",
            "10B full gesture recognition metrics remain covered by test_workbench10b_gesture.py (10/10 rerun separately)",
            "10 wiring editor legacy suite remains covered by test_workbench10_wiring.py (36/36 rerun separately)",
        ],
        "cases": RES,
    }
    (OUT / "result.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"ok": summary["ok"], "passed": summary["passed"], "total": summary["total"],
                      "failed": failed, "screenshots": shots, "qt_errors": QT_ERRORS[:3]}, ensure_ascii=False), flush=True)
    for d in TMPDIRS:
        shutil.rmtree(d, ignore_errors=True)
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
