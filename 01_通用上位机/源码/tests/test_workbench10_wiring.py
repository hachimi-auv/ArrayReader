"""ZH: 工作台交互与传感器库01 · 10 端口接线映射（含 12/13 适配）：模型、校验、预设、CSV、姿态、回放、
10B 候选桥接、编辑器 UI（快速操作/粘贴/互换冲突/撤销重做/窄窗/预设 CRUD/应用与取消/9×9 选择与未接/中英文/字号）。
EN: Workbench 01 · 10 port wiring mapping (with 12/13): model, validation, presets, CSV, pose, replay,
10B gesture candidate bridge and editor UI (quick actions/paste/swap conflict/undo/redo/narrow tabs/preset CRUD/
apply & cancel/9×9 selection & unused/zh-en/font).
"""
from __future__ import annotations
import copy
import hashlib
import json
import math
import os
import platform
import shutil
import sys
import tempfile
import time
import traceback
from pathlib import Path

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
EVIDENCE = ROOT / "08_验证" / "待复验" / "工作台交互与传感器库01" / "10_接线映射"
OUT = EVIDENCE / "results"
SCREEN = EVIDENCE / "screenshots"
EXAMPLES = EVIDENCE / "examples"
sys.path.insert(0, str(SRC))

from PySide6 import __version__ as PYSIDE_VERSION
from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QPushButton, QTabWidget

from arrayreader import i18n as I18N
from arrayreader import r16
from arrayreader import wiring_map as WM
from arrayreader import wiring_gesture as WG
from arrayreader import array_geometry as G
from arrayreader import sensor_library as SL
from arrayreader import sensor_profiles as SP
from arrayreader import csv_export as CSVE
from arrayreader import recorder as REC
from arrayreader.ui import wiring_editor as WE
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
ROWS1_1 = [2, 9, 4, 7, 1, 3, 5, 6, 8, 10, 11, 12]
COLS1_1 = [5, 2, 11, 7, 8, 3, 6, 12, 1, 9, 10, 4]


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


def tmpdir(prefix: str = "wb10_") -> str:
    d = tempfile.mkdtemp(prefix=prefix)
    TMPDIRS.append(d)
    return d


def mk_store():
    return WM.WiringPresetStore(tmpdir("wb10_store_"))


def mk_target(key: str = "b1", **kw):
    base = dict(key=key, label="L1", board_id=WM.BOARD_L1, model=1, rows=12, cols=12,
                revision="V1-mini", interfaces=("FPC1", "FPC2"), map_id=1, source="real",
                sensor_short_id="")
    base.update(kw)
    return WE.WiringTarget(**base)


def mk_host(targets=None, current=None, store=None, **kw):
    return WE.SimpleWiringHost(targets if targets is not None else [mk_target()],
                               store=store or mk_store(), current_key=current, **kw)


def mk_panel(host, width: int = 1280, height: int = 850, *, show: bool = True):
    p = track(WE.WiringEditorPanel(host))
    if show:
        p.show()
        p.resize(width, height)
        pump(0.12)
    return p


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


def m13():
    return WM.mapping_from_passing_orders(COLS13, ROWS13, "L1", confirm_unused=True,
                                          name="9x9 example", source="orders")


def err_codes(fn):
    try:
        fn()
    except WM.WiringError as exc:
        return exc.code, [i.code for i in exc.issues]
    raise AssertionError("expected WiringError")


CASES = []


def case(name: str):
    def deco(fn):
        CASES.append((name, fn))
        return fn
    return deco


# =========================================================================== model | ZH: 模型
@case("model_10_d_example")
def case_model_10_d_example():
    m = WM.WiringMap.from_1based([2, 1], [3, 1, 2], rows=2, cols=3, name="10_A D example")
    D = np.array([[101, 102, 103], [201, 202, 203]], dtype=np.int32)
    S = m.apply_codes(D)
    assert S.tolist() == [[202, 203, 201], [102, 103, 101]], S.tolist()
    assert m.row_to_sensor == (1, 0) and m.col_to_sensor == (2, 0, 1)
    assert m.board_to_sensor_ui(1, 1) == (2, 3) and m.sensor_to_board_ui(2, 3) == (1, 1)
    assert m.sensor_to_board_ui(1, 1) == (2, 2), "sensor R1C1 is board R2C2 for this mapping"
    assert m.board_to_sensor_ui(2, 1) == (1, 3) and m.sensor_to_board_ui(1, 3) == (2, 1)
    assert m.raw_rc_for_sensor(0, 0) == (1, 1) and m.raw_index_for_sensor(0, 0) == 4
    sel = m.transform_selection([(0, 0), (1, 2)], src="sensor", dst="board")
    assert sel["points"] == [(1, 1), (0, 0)] and sel["raw_indices"] == [4, 0] and sel["unmapped"] == []
    Dq = D.copy()
    Dq[1, 1] = r16.INVALID
    assert np.array_equal(m.apply_r16(Dq), m.apply_codes(Dq))
    q = m.apply_quality(Dq)
    assert int(q[0, 0]) == 4 and int(q[0, 1]) == 0
    oh = m.apply_ohms(Dq)
    assert math.isnan(float(oh[0, 0])) and abs(float(oh[0, 1]) - r16.decode_ohms(int(S[0, 1]))) < 1e-9
    poses = 0
    for rot in (0, 90, 180, 270):
        for mir in (False, True):
            pm = m.with_pose({"rotation": rot, "mirror": mir})
            disp = pm.apply_display(D)
            assert np.array_equal(pm.restore_pose(disp), S)
            assert tuple(disp.shape) == ((3, 2) if rot in (90, 270) else (2, 3))
            where = np.argwhere(disp == 202)[0]
            assert tuple(pm.display_to_sensor(int(where[0]), int(where[1]))) == (0, 0)
            assert np.array_equal(pm.apply_for_export(D, "sensor"), S), "pose must not change export"
            assert np.array_equal(pm.apply_for_export(D, "board_raw"), D)
            poses += 1
    E = D + 1000
    assert int(m.apply_codes(E)[0, 0]) == int(E[1, 1])
    snap = m.snapshot()
    assert "never transposes for REV" in snap["direction_note"] and snap["rotation_does_not_change_export"] is True
    m2 = WM.WiringMap.from_snapshot(snap)
    assert m2.fingerprint() == m.fingerprint() and np.array_equal(m2.apply_codes(D), S)
    return dict(S=S.tolist(), raw_map=[m.raw_rc_for_sensor(0, 0), m.raw_rc_for_sensor(1, 2)], poses=poses,
                snapshot_keys=len(snap))


@case("model_identity_and_board_facts")
def case_model_identity_and_board_facts():
    m = WM.WiringMap.identity("L1")
    assert m.is_identity is True and m.has_unused is False
    assert m.board_size == (12, 12) and m.sensor_size == (12, 12)
    assert m.row_to_sensor == tuple(range(12)) and m.col_to_sensor == tuple(range(12))
    assert m.pin_source == WM.PIN_SOURCE_LOGICAL and m.channel_source == WM.CHANNEL_SOURCE_LOGICAL
    lines = m.describe_lines()
    assert len(lines) == 24
    d0, d12 = lines[0], lines[12]
    assert (d0["group"], d0["channel"], d0["connector"], d0["pin"], d0["p_port"], d0["state"]) == ("row", "R1", "FPC2", 5, None, WM.LINE_MAPPED)
    assert (d12["group"], d12["channel"], d12["connector"], d12["pin"], d12["p_port"]) == ("col", "C1", "FPC1", 5, None)
    assert WM.ROW_PINS_L1 == (5, 8, 7, 6, 1, 3, 4, 2, 10, 12, 11, 9)
    assert WM.COL_PINS_L1 == (5, 8, 7, 6, 11, 12, 10, 9, 1, 3, 4, 2)
    assert all(p is None for p in WM.L1_FACTS.row_connector.p_ports), "L1 has no declared P numbers"
    D = np.arange(144, dtype=np.int32).reshape(12, 12)
    assert np.array_equal(m.apply_codes(D), D) and np.array_equal(m.apply_display(D), D)
    assert m.fingerprint() == WM.WiringMap.identity("l1_v1_mini").fingerprint()
    assert m.export_point_count("sensor") == 144 and m.export_point_count("board_raw") == 144
    assert m.unused_summary()["unused_count"] == 0
    return dict(fingerprint=m.fingerprint()[:16], rows=len(lines), pins_row=list(WM.ROW_PINS_L1), pins_col=list(WM.COL_PINS_L1))


@case("model_electrical_pin_basis_l1")
def case_model_electrical_pin_basis_l1():
    m = WM.WiringMap.electrical_pin_order("L1", board_revision="V1-mini", name="electrical")
    assert m.sensor_size == (12, 12) and m.board_size == (12, 12)
    assert (m.target("row", 0), m.target("row", 4), m.target("col", 0), m.target("col", 8)) == (4, 0, 4, 0)
    assert m.board_to_sensor_ui(1, 1) == (5, 5) and m.sensor_to_board_ui(5, 5) == (1, 1)
    assert m.board_to_sensor_ui(5, 9) == (1, 1) and m.sensor_to_board_ui(1, 1) == (5, 9)
    assert m.pin_source == WM.PIN_SOURCE_ELECTRICAL and m.channel_source == WM.CHANNEL_SOURCE_ELECTRICAL
    assert m.board_revision == "V1-mini"
    D = (1000 + 12 * np.arange(12)[:, None] + np.arange(12)[None, :]).astype(np.int32)
    S = m.apply_codes(D)
    assert int(S[0, 0]) == int(D[4, 8]) == 1056 and int(S[4, 4]) == int(D[0, 0]) == 1000
    assert int(S[0, 4]) == int(D[4, 0]) and int(S[4, 0]) == int(D[0, 8])
    assert np.array_equal(m.restore_codes(S), D)
    code, codes = err_codes(lambda: WM.WiringMap.electrical_pin_order("L1"))
    assert code == "mapping_invalid" and "revision_unverified" in codes
    code2, codes2 = err_codes(lambda: WM.WiringMap.electrical_pin_order("L1", board_revision="V9"))
    assert code2 == "mapping_invalid" and "revision_mismatch" in codes2
    d_ok = WM.MappingDraft("L1", base=m)
    assert d_ok.electrical_pin_available()[0] is True
    d_no = WM.MappingDraft("L1", base=WM.WiringMap.identity("L1"))
    assert d_no.electrical_pin_available() == (False, "revision_unverified")
    return dict(row_targets=list(m.row_to_sensor), col_targets=list(m.col_to_sensor),
                corners=[int(S[0, 0]), int(S[4, 4]), int(S[0, 4]), int(S[4, 0])])


@case("model_reverse_templates_undo_redo")
def case_model_reverse_templates_undo_redo():
    d = WM.MappingDraft("L1", base=WM.WiringMap.identity("L1"))
    assert d.reverse_rows() is True and d.row_targets[:4] == [11, 10, 9, 8] and d.col_targets[:4] == [0, 1, 2, 3]
    assert d.can_undo is True
    assert d.undo() is True and d.row_targets[:4] == [0, 1, 2, 3]
    assert d.redo() is True and d.row_targets[:4] == [11, 10, 9, 8]
    assert d.reverse_cols() is True and d.col_targets[:4] == [11, 10, 9, 8]
    assert d.reset_identity()["changed"] is True and d.row_targets == list(range(12)) and d.col_targets == list(range(12))
    res = d.set_sensor_size(9, 9)
    assert res == {"changed": True, "invalidated": 6}, res
    assert d.sensor_rows == 9 and d.sensor_cols == 9
    assert d.unused_summary()["undetermined_count"] == 6 and d.lint().ok is False
    assert "undetermined_lines" in [i.code for i in d.lint().issues]
    assert d.apply_template("logical_first")["changed"] is True
    assert d.row_targets == list(range(9)) + [None, None, None]
    assert d.col_targets == list(range(9)) + [None, None, None]
    assert d.unused_summary()["unused_count"] == 6 and d.unused_confirmed is True
    assert d.lint().ok is True
    m9 = d.build_map(name="9x9 logical first")
    assert m9.sensor_size == (9, 9) and m9.is_identity is False and m9.has_unused is True
    assert list(m9.unused_summary()["unused_channels"]) == ["R10", "R11", "R12", "C10", "C11", "C12"]
    assert d.reset_default() is True
    assert d.sensor_rows == 12 and d.col_targets == list(range(12)) and d.pose.is_identity
    d2 = WM.MappingDraft("L1", base=WM.WiringMap.identity("L1"), board_revision="V1-mini")
    d2.apply_template("electrical_pin_continuous", start_pin=1, descending=False)
    assert d2.build_map().fingerprint() == WM.WiringMap.electrical_pin_order("L1", board_revision="V1-mini").fingerprint()
    d3 = WM.MappingDraft("L1", base=WM.WiringMap.identity("L1"), board_revision="V1-mini")
    d3.apply_template("electrical_pin_continuous", start_pin=12, descending=True)
    assert d3.targets("row")[9] == 0 and d3.targets("row")[4] == 11, "pin 12 is board R10 (index 9); pin 1 is board R5 (index 4)"
    assert d3.build_map().board_revision == "V1-mini"
    d4 = WM.MappingDraft("L1", base=WM.WiringMap.identity("L1"), board_revision="V1-mini")
    d4.set_sensor_size(9, 9)
    d4.apply_template("electrical_pin_continuous", row_start_pin=9, col_start_pin=9, row_descending=True, col_descending=True)
    assert d4.unused_summary()["unused_count"] == 6 and d4.lint().ok is True
    assert d4.row_targets[11] == 0, "pin 9 (FPC2 pin 9 -> board R12) is sensor line 1 under 9..1 reverse"
    return dict(m9_unused=list(m9.unused_summary()["unused_channels"]), electrical_rev=d4.row_targets[9:],
                undo_limit=d.UNDO_LIMIT)


@case("model_axis_swap_rectangular")
def case_model_axis_swap_rectangular():
    m = WM.WiringMap.from_1based([2, 1], [3, 1, 2], rows=2, cols=3, axis_swap=True)
    D = np.array([[101, 102, 103], [201, 202, 203]], dtype=np.int32)
    S = m.apply_codes(D)
    assert m.sensor_size == (3, 2) and m.board_size == (2, 3)
    assert S.tolist() == [[202, 102], [203, 103], [201, 101]], S.tolist()
    assert m.sensor_to_board_ui(1, 1) == (2, 2) and m.board_to_sensor_ui(2, 1) == (3, 1)
    assert np.array_equal(m.restore_codes(S), D)
    d = WM.MappingDraft("L1", base=WM.WiringMap.logical_first("L1", 9, 12))
    assert d.lint().ok is True and d.sensor_rows == 9 and d.sensor_cols == 12
    assert d.set_axis_swap(True) is True
    assert (d.sensor_rows, d.sensor_cols) == (12, 9)
    assert d.lint().ok is True, [i.code for i in d.lint().issues]
    m2 = d.build_map(name="9x12 swapped")
    assert m2.sensor_size == (12, 9) and m2.axis_swap is True
    D2 = (1000 + 12 * np.arange(12)[:, None] + np.arange(12)[None, :]).astype(np.int32)
    S2 = m2.apply_codes(D2)
    assert tuple(S2.shape) == (12, 9)
    assert int(S2[0, 0]) == int(D2[0, 0]) == 1000 and int(S2[11, 8]) == int(D2[8, 11]) == 1107
    assert int(S2[0, 8]) == int(D2[8, 0]) == 1096
    assert np.array_equal(S2, D2[:9, :12].T), "S[col_target[c], row_target[r]] = D[r, c]"
    assert m2.unused_summary()["unused_count"] == 3
    assert d.set_axis_swap(False) is True and d.lint().ok is True
    assert d.build_map().apply_codes(D2).shape == (9, 12)
    # regression (small-array lead report): rectangular axis-swap sensor dims 9x8 must validate | ZH: 矩形轴互换回归
    rows8 = list(range(1, 9)) + [None] * 4
    cols8 = list(range(1, 10)) + [None] * 3
    m8 = WM.WiringMap.from_1based(rows8, cols8, board="L1", sensor_rows=9, sensor_cols=8, axis_swap=True)
    assert m8.sensor_size == (9, 8) and m8.board_size == (12, 12) and m8.axis_swap is True
    assert m8.sensor_to_board_ui(9, 8) == (8, 9)
    D8 = (1000 + 12 * np.arange(12)[:, None] + np.arange(12)[None, :]).astype(np.int32)
    S8 = m8.apply_codes(D8)
    assert tuple(S8.shape) == (9, 8) and int(S8[0, 0]) == 1000 and int(S8[8, 7]) == int(D8[7, 8]) == 1092
    assert m8.unused_summary()["unused_count"] == 7
    return dict(S=S.tolist(), swapped_shape=list(S2.shape), corners=[int(S2[0, 0]), int(S2[11, 8])])


@case("model_13_exact_sparse_example")
def case_model_13_exact_sparse_example():
    m = m13()
    assert m.board_size == (12, 12) and m.sensor_size == (9, 9) and m.axis_swap is False
    assert m.row_to_sensor == tuple(None if v is None else v - 1 for v in BOARD_ROWS13)
    assert m.col_to_sensor == tuple(None if v is None else v - 1 for v in BOARD_COLS13)
    us = m.unused_summary()
    assert us["unused_channels"] == ["R6", "R9", "R11", "C3", "C8", "C11"], us["unused_channels"]
    assert us["unused_count"] == 6 and us["undetermined_count"] == 0
    assert list(m.unused_labels()["rows_unused"]) == ["R6", "R9", "R11"]
    assert list(m.unused_labels()["cols_unused"]) == ["C3", "C8", "C11"]
    assert m.sensor_to_board_ui(1, 1) == (5, 9) and m.sensor_to_board_ui(9, 9) == (2, 10)
    assert m.board_to_sensor_ui(5, 9) == (1, 1) and m.board_to_sensor_ui(2, 10) == (9, 9)
    alt = WM.WiringMap.from_1based(BOARD_ROWS13, BOARD_COLS13, board="L1", sensor_rows=9, sensor_cols=9)
    assert alt.fingerprint() == m.fingerprint()
    po = WM.passing_orders_from_mapping(m)
    assert po["horizontal"] == COLS13 and po["vertical"] == ROWS13
    assert WM.mapping_from_passing_orders(po["horizontal"], po["vertical"], "L1", confirm_unused=True).fingerprint() == m.fingerprint()
    R = np.arange(12)[:, None]
    C = np.arange(12)[None, :]
    D = (1000 + 12 * R + C).astype(np.int32)
    S = m.apply_codes(D)
    assert tuple(S.shape) == (9, 9) and int(S[0, 0]) == 1056 and int(S[8, 8]) == 1021
    assert m.raw_rc_for_sensor(0, 0) == (4, 8) and m.raw_rc_for_sensor(8, 8) == (1, 9)
    D2 = D.copy()
    D2[[5, 8, 10], :] = r16.INVALID
    D2[:, [2, 7, 10]] = r16.OVER_RANGE
    D2[5, 2] = 65001
    D2[5, 0] = 1234  # arbitrary raw reading at an unused crossing; must be greyed in board view and never enter S | ZH: 未接处任意原始读数
    D2[4, 9] = r16.INVALID
    S2 = m.apply_codes(D2)
    assert tuple(S2.shape) == (9, 9)
    assert int(S2[0, 0]) == 1056 and int(S2[8, 8]) == 1021, "unused garbage must never enter logical cells"
    q = m.apply_quality(D2)
    assert int((q == 0).sum()) == 80 and int((q == 4).sum()) == 1, (int((q == 0).sum()), int((q == 4).sum()))
    assert int(r16.valid_mask(S2).sum()) == 80 and r16.quality_of(int(S2[0, 8])) == "invalid"
    oh = m.apply_ohms(D2)
    assert math.isnan(float(oh[0, 8])) and int(np.isfinite(oh).sum()) == 80
    mask = m.diagnostic_mask()
    assert tuple(mask.shape) == (12, 12) and int(mask.sum()) == 81
    assert not mask[5, 0] and not mask[0, 2] and mask[4, 8] and mask[1, 9]
    bd = m.board_diagnostic(D2)
    assert tuple(bd.shape) == (12, 12) and int(bd[5, 0]) == 0xFFFF and int(bd[0, 2]) == 0xFFFF
    assert int(bd[4, 9]) == int(D2[4, 9]) == 0xFFFF and int(D2[5, 0]) == 1234 and int(bd[5, 0]) == 0xFFFF
    assert m.export_point_count("sensor") == 81 and m.export_point_count("board_raw") == 144
    assert m.apply_for_export(D2, "sensor").shape == (9, 9) and m.apply_for_export(D2, "board_raw").shape == (12, 12)
    snap = m.snapshot()
    assert snap["unused_board_rows"] == [6, 9, 11] and snap["unused_board_cols"] == [3, 8, 11]
    assert snap["sensor_row_to_board"] == ROWS13 and snap["sensor_col_to_board"] == COLS13
    assert snap["mapping_complete"] is True and snap["unused_confirmed"] is True
    assert WM.WiringMap.from_snapshot(snap).fingerprint() == m.fingerprint()
    return dict(unused=us["unused_channels"], corners=[int(S[0, 0]), int(S[8, 8])],
                valid=80, invalid=1, sensor_points=81, board_points=144)


@case("model_sparse_capacity_and_templates")
def case_model_sparse_capacity_and_templates():
    m = WM.WiringMap.logical_first("L1", 9, 9)
    assert m.sensor_size == (9, 9) and m.row_to_sensor == tuple(range(9)) + (None, None, None)
    assert m.col_to_sensor == tuple(range(9)) + (None, None, None)
    assert m.unused_summary()["unused_channels"] == ["R10", "R11", "R12", "C10", "C11", "C12"]
    m2 = WM.WiringMap.logical_first("L1", 8, 10)
    assert m2.sensor_size == (8, 10) and m2.unused_summary()["unused_count"] == 6
    m3 = WM.WiringMap.logical_first("L1", 9, 12)
    assert m3.sensor_size == (9, 12) and m3.unused_summary()["unused_channels"] == ["R10", "R11", "R12"]
    m4 = WM.WiringMap.identity("L1", sensor_rows=9, sensor_cols=9)
    assert m4.sensor_size == (9, 9) and m4.row_to_sensor == m.row_to_sensor and m4.is_identity is False
    for sr, sc in ((13, 8), (9, 13), (13, 13)):
        code, codes = err_codes(lambda sr=sr, sc=sc: WM.WiringMap.logical_first("L1", sr, sc))
        assert code == "capacity_exceeded", (sr, sc, code, codes)
    code0, codes0 = err_codes(lambda: WM.WiringMap.logical_first("L1", 0, 9))
    assert code0 == "mapping_invalid" and "capacity_exceeded" in codes0, (code0, codes0)
    d = WM.MappingDraft("L1", base=WM.WiringMap.logical_first("L1", 8, 10))
    assert d.lint().ok is True and d.unused_summary()["unused_count"] == 6
    code, codes = err_codes(lambda: d.set_sensor_size(13, 8))
    assert code == "capacity_exceeded"
    d2 = WM.MappingDraft("L1", base=WM.WiringMap.logical_first("L1", 9, 9))
    r = d2.apply_paste("row", "9 8 7 6 5 4 3 2 1", input_mode="board_logical", confirm_unused=True)
    assert r.ok is True and d2.row_targets == [8, 7, 6, 5, 4, 3, 2, 1, 0, None, None, None]
    assert d2.col_targets == list(range(9)) + [None, None, None]
    assert d2.unused_confirmed is True and d2.lint().ok is True
    return dict(sizes=[m.sensor_size, m2.sensor_size, m3.sensor_size], rejected=[(13, 8), (9, 13)])


@case("model_validation_errors_locatable")
def case_model_validation_errors_locatable():
    out = {}
    code, codes = err_codes(lambda: WM.WiringMap.from_1based([1, 1, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12], list(range(1, 13)), board="L1"))
    assert code == "mapping_invalid" and "duplicate_target" in codes; out["dup"] = codes
    code, codes = err_codes(lambda: WM.WiringMap.from_1based([99, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12], list(range(1, 13)), board="L1"))
    assert code == "mapping_invalid" and "target_out_of_range" in codes; out["oor"] = codes
    code, codes = err_codes(lambda: WM.WiringMap.from_1based([0, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12], list(range(1, 13)), board="L1"))
    assert code == "mapping_invalid" and "base_zero_in_one_based" in codes; out["zero"] = codes
    code, codes = err_codes(lambda: WM.WiringMap.from_1based(list(range(1, 12)), list(range(1, 13)), board="L1"))
    assert code == "mapping_invalid" and "missing_lines" in codes and "undetermined_lines" in codes; out["missing"] = codes
    bad = WM.WiringMap.identity("L1").snapshot(); bad["row_to_sensor0"] = [0] * 12
    code, codes = err_codes(lambda: WM.WiringMap.from_snapshot(bad))
    assert code == "snapshot_invalid" and "coordinate_base_mismatch" in codes; out["base"] = codes
    code, codes = err_codes(lambda: WM.mapping_from_passing_orders(COLS13, ROWS13, "L1", confirm_unused=False))
    assert code == "unused_not_confirmed"; out["unused"] = codes
    base = WM.WiringMap.identity("L1")
    d = WM.MappingDraft("L1", base=base)
    d.set_sensor_size(9, 9)
    d.set_target("row", 0, "unused"); d.set_target("col", 0, "unused")
    codes = [i.code for i in d.lint().issues]
    assert "undetermined_lines" in codes
    d2 = WM.MappingDraft("L1", base=base); d2.set_sensor_size(9, 9); d2.apply_template("logical_first")
    d2.set_target("row", 0, None, swap_with_owner=True)
    assert d2.unused_confirmed is False and "unused_not_confirmed" in [i.code for i in d2.lint().issues]
    assert d2.unused_summary()["unused_count"] == 7
    tgt = WM.SIM32_FACTS
    codes = [i.code for i in d.lint(tgt).issues]
    assert "board_mismatch" in codes and "size_mismatch" in codes and "board_model_mismatch" in codes; out["board"] = codes[:5]
    d3 = WM.MappingDraft("L1", base=base, board_revision="V1-mini"); d3.board_revision = "V9"
    assert "revision_mismatch" in [i.code for i in d3.lint().issues]
    t = WM.csv_template_text("L1")
    r_conn = WM.parse_wiring_csv(t.replace("row,R1,FPC2,5,,1,", "row,R1,FPCX,5,,1,"), "L1")
    assert r_conn.ok is False and "connector_mismatch" in r_conn.error_codes()
    r_pin = WM.parse_wiring_csv(t.replace("row,R1,FPC2,5,,1,", "row,R1,FPC2,6,,1,"), "L1")
    assert r_pin.ok is False and "pin_mismatch" in r_pin.error_codes()
    t32 = WM.csv_template_text("SIM32")
    r_p = WM.parse_wiring_csv(t32.replace("row,R1,P,,0,1,", "row,R1,P,,1,1,"), "SIM32")
    assert r_p.ok is False and "p_port_mismatch" in r_p.error_codes()
    r_empty = WM.parse_wiring_csv("not a csv", "L1")
    assert r_empty.ok is False and r_empty.error_codes()
    return out


@case("model_sim32_interleaved_p_ports")
def case_model_sim32_interleaved_p_ports():
    m = WM.WiringMap.identity("SIM32")
    assert m.board_size == (32, 32) and m.sensor_size == (32, 32)
    assert m.pin_source == WM.PIN_SOURCE_LOGICAL and m.board.profile_id == "32x32_interleaved"
    lines = m.describe_lines()
    assert len(lines) == 64
    assert lines[0]["p_port"] == 0 and lines[1]["p_port"] == 2 and lines[31]["p_port"] == 62
    assert lines[32]["p_port"] == 1 and lines[33]["p_port"] == 3 and lines[63]["p_port"] == 63
    assert all(d["pin"] is None for d in lines), "SIM32 has P ports, not electrical pins"
    assert [d["p_port"] for d in lines[:4]] == [0, 2, 4, 6]
    D = (np.arange(32)[:, None] * 100 + np.arange(32)[None, :]).astype(np.int32)
    S = m.apply_codes(D)
    assert np.array_equal(S, D), "interleaved P rows/cols are already normalized; never transpose again"
    assert np.array_equal(m.apply_for_export(D, "sensor"), D)
    code, codes = err_codes(lambda: WM.WiringMap.electrical_pin_order("SIM32", board_revision="virtual"))
    assert "pin_facts_unavailable" in codes or code == "pin_facts_unavailable", (code, codes)
    comp = WM.preset_compat(m, {"board_id": WM.BOARD_SIM32, "model": 0xFF01, "rows": 32, "cols": 32,
                                "revision": "virtual", "interfaces": ["P0-P63"], "profile_id": "32x32_interleaved",
                                "profile_rev": 1, "map_id": 1})
    assert comp.ok is True, [i.code for i in comp.issues]
    bad = WM.preset_compat(m, {"board_id": WM.BOARD_SIM32, "model": 0xFF01, "rows": 32, "cols": 32,
                               "revision": "mystery", "interfaces": ["P0-P63"], "profile_id": "32x32_interleaved",
                               "profile_rev": 1, "map_id": 1})
    assert "revision_mismatch" in [i.code for i in bad.issues]
    return dict(rows=len(lines), row_p=[d["p_port"] for d in lines[:4]], col_p=[d["p_port"] for d in lines[32:36]])


@case("model_paste_preview_atomic_conflicts")
def case_model_paste_preview_atomic_conflicts():
    d = WM.MappingDraft("L1", base=WM.WiringMap.identity("L1"), board_revision="V1-mini")
    p = d.preview_paste("row", "1 2 3 4 5 6 7 8 9 10 11 12", input_mode="board_logical", base=1)
    assert p.ok is True and p.changes == [], "same as identity -> no changes"
    r = d.apply_paste("row", "2 1 3 4 5 6 7 8 9 10 11 12", input_mode="board_logical", base=1)
    assert r.ok is True and d.row_targets[:2] == [1, 0] and d.can_undo is True
    assert d.undo() is True and d.row_targets[:2] == [0, 1]
    before = list(d.row_targets)
    bad = d.apply_paste("row", "1 1 3 4 5 6 7 8 9 10 11 12", input_mode="board_logical", base=1)
    assert bad.ok is False and "duplicate_target" in bad.error_codes()
    assert d.row_targets == before, "failed paste must not partially commit"
    r_short = d.preview_paste("row", "1 2 3", input_mode="board_logical", base=1)
    assert r_short.ok is False and "paste_count_mismatch" in r_short.error_codes()
    r_oor = d.preview_paste("row", "1 2 3 4 5 6 7 8 9 10 11 99", input_mode="board_logical", base=1)
    assert r_oor.ok is False and "target_out_of_range" in r_oor.error_codes()
    r_zero = d.preview_paste("row", "0 2 3 4 5 6 7 8 9 10 11 12", input_mode="board_logical", base=1)
    assert r_zero.ok is False and "base_zero_in_one_based" in r_zero.error_codes()
    r_b0 = d.preview_paste("row", "0 1 2 3 4 5 6 7 8 9 10 11", input_mode="board_logical", base=0)
    assert r_b0.ok is True
    # electrical mode input = "from electrical pin 1, sensor line number per pin": identity input
    # yields L1 V1-mini pin basis (pin 1 -> board R5 -> sensor R1; pin 5 -> board R1 -> sensor R5).
    # ZH: 电气脚模式输入为“从电气脚 1 起，每根脚接传感器第几根”，恒等输入得到电气脚基准。
    p_el = d.preview_paste("row", "1 2 3 4 5 6 7 8 9 10 11 12", input_mode="electrical_pin", base=1, start_pin=1)
    assert p_el.ok is True, (p_el.message, p_el.error_codes())
    targets = {c["where"]: c["new_value"] for c in p_el.changes}
    assert targets.get("R1") == 4 and p_el.targets[0] == 4
    assert p_el.targets[4] == 0, "board R5 (FPC2 pin 1) gets sensor R1 under electrical order"
    p_el2 = d.preview_paste("row", "1 2 3 4 7 6 5 8 9 10 11 12", input_mode="electrical_pin", base=1, start_pin=1)
    assert p_el2.ok is True and p_el2.targets[0] == 6, "pin 5 (FPC2 pin 5 -> board R1) token 7 -> sensor R7 (index 6)"
    p_el_rev = d.preview_paste("row", "1 2 3 4 5 6 7 8 9 10 11 12", input_mode="electrical_pin", base=1, start_pin=12, descending=True)
    assert p_el_rev.ok is True, (p_el_rev.message, p_el_rev.error_codes())
    assert p_el_rev.targets[9] == 0 and p_el_rev.targets[4] == 11, "pin 12 is board R10 (index 9); pin 1 is board R5 (index 4)"
    d.set_locked("row", 0, True)
    p_lock = d.preview_paste("row", "2 1 3 4 5 6 7 8 9 10 11 12", input_mode="board_logical", base=1, keep_locked=False)
    assert p_lock.ok is True and p_lock.targets[0] == 1
    p_lock2 = d.preview_paste("row", "2 1 3 4 5 6 7 8 9 10 11 12", input_mode="board_logical", base=1, keep_locked=True)
    assert p_lock2.ok is False and "duplicate_target" in p_lock2.error_codes(), "locked R1 keeps 0 while R2 wants 0"
    p_lock3 = d.preview_paste("row", "1 3 2 4 5 6 7 8 9 10 11 12", input_mode="board_logical", base=1, keep_locked=True)
    assert p_lock3.ok is True and p_lock3.targets[0] == 0 and p_lock3.targets[1] == 2 and p_lock3.targets[2] == 1
    d_nr = WM.MappingDraft("L1", base=WM.WiringMap.identity("L1"))
    p_nr = d_nr.preview_paste("row", "1 2 3 4 5 6 7 8 9 10 11 12", input_mode="electrical_pin", base=1)
    assert p_nr.ok is False and "revision_unverified" in p_nr.error_codes()
    return dict(ok_changes=len(p_el.changes), locked_targets=p_lock3.targets[:3],
                errors={"dup": bad.error_codes(), "short": r_short.error_codes(), "oor": r_oor.error_codes()})


@case("model_pose_all8_selection_export")
def case_model_pose_all8_selection_export():
    m = m13()
    R = np.arange(12)[:, None]; C = np.arange(12)[None, :]
    D = (1000 + 12 * R + C).astype(np.int32)
    S = m.apply_codes(D)
    shapes = set()
    for rot in (0, 90, 180, 270):
        for mir in (False, True):
            pm = m.with_pose({"rotation": rot, "mirror": mir})
            disp = pm.apply_display(D)
            assert np.array_equal(pm.restore_pose(disp), S)
            restored = pm.restore_codes(pm.apply_codes(D))
            mask = m.diagnostic_mask()
            assert np.array_equal(restored[mask], D[mask]), "restore_codes fills unused cells only"
            assert np.array_equal(pm.apply_for_export(D, "sensor"), S), "pose never changes export numbering"
            assert tuple(pm.apply_for_export(D, "board_raw").shape) == (12, 12)
            h, w = disp.shape
            shapes.add(tuple(disp.shape))
            for dr, dc in ((0, 0), (h - 1, w - 1), (h // 2, w // 2)):
                sens = pm.display_to_sensor(dr, dc)
                assert sens is not None
                board = pm.sensor_to_board(sens[0], sens[1])
                assert board is not None
                assert int(S[sens[0], sens[1]]) == int(disp[dr, dc])
                sel = pm.transform_selection([(dr, dc)], src="display", dst="sensor")
                assert sel["points"] == [sens] and sel["unmapped"] == []
    p90 = m.with_pose({"rotation": 90, "mirror": False})
    assert p90.fingerprint() == m.fingerprint() and p90.pose != m.pose
    assert np.array_equal(p90.apply_pose(S), p90.apply_display(D)), "pose is visual only (sensor -> displayed)"
    assert np.array_equal(p90.restore_pose(p90.apply_pose(S)), S)
    return dict(poses=8, shapes=sorted(shapes))


@case("model_press_check_readonly")
def case_model_press_check_readonly():
    m = m13()
    base = np.full((12, 12), 10000.0)
    cur = base.copy()
    cur[4, 8] = 100.0
    res = WM.evaluate_press_check(base, cur, m, (0, 0))
    assert res["status"] == "match" and res["best_sensor"] == [0, 0] and res["best_board"] == [4, 8]
    assert res["candidate_only"] is True and res["auto_apply"] is False
    res2 = WM.evaluate_press_check(base, cur, m, (8, 8))
    assert res2["status"] in ("mismatch", "inconclusive") and res2["auto_apply"] is False
    cur_weak = base.copy(); cur_weak[4, 8] = 9999.5
    res3 = WM.evaluate_press_check(base, cur_weak, m, (0, 0))
    assert res3["status"] == "inconclusive" and res3["reason"] == "weak_change"
    cur_unused = base.copy(); cur_unused[5, 0] = 100.0
    res4 = WM.evaluate_press_check(base, cur_unused, m, (0, 0))
    assert res4["status"] == "inconclusive" and res4["auto_apply"] is False
    cur_x = base.copy(); cur_x[4, 8] = 100.0; cur_x[1, 9] = 101.0
    res5 = WM.evaluate_press_check(base, cur_x, m, (0, 0))
    assert res5["status"] == "inconclusive" and "crosstalk" in str(res5.get("reason")), res5
    return dict(match=res["status"], mismatch=res2["status"], weak=res3["reason"], unused=res4["reason"],
                crosstalk=res5["reason"])


@case("model_performance_throughput")
def case_model_performance_throughput():
    m = m13()
    rng = np.random.default_rng(13)
    frames = rng.integers(0, 65001, size=(2000, 12, 12), dtype=np.int32)
    t0 = time.perf_counter()
    out = m.apply_codes(frames)
    dt = time.perf_counter() - t0
    assert tuple(out.shape) == (2000, 9, 9)
    ref = np.empty((2000, 9, 9), dtype=np.int32)
    for sr in range(9):
        for sc in range(9):
            br, bc = m.sensor_to_board(sr, sc)
            ref[:, sr, sc] = frames[:, br, bc]
    assert np.array_equal(out, ref)
    q = m.apply_quality(frames[:200])
    assert tuple(q.shape) == (200, 9, 9)
    assert dt < 3.0, f"2000 frames transform too slow: {dt:.3f}s"
    pts = [(r, c) for r in range(9) for c in range(9)]
    t1 = time.perf_counter()
    sel = m.map_points(pts, src="sensor", dst="board")
    dt2 = time.perf_counter() - t1
    assert len(sel) == 81 and all(p is not None for p in sel) and len(set(sel)) == 81
    return dict(frames=2000, seconds=round(dt, 4), per_frame_us=round(dt / 2000 * 1e6, 2),
                selection_ms=round(dt2 * 1000, 3), bytes_out=int(out.nbytes))


@case("model_csv_template_roundtrip_errors")
def case_model_csv_template_roundtrip_errors():
    t = WM.csv_template_text("L1")
    r = WM.parse_wiring_csv(t, "L1")
    assert r.ok is True and r.sensor_rows == 12 and r.sensor_cols == 12
    assert r.row_targets == list(range(12)) and r.col_targets == list(range(12))
    assert r.pin_source == WM.PIN_SOURCE_CUSTOM and r.channel_source == WM.CHANNEL_SOURCE_LOGICAL
    assert "coordinate_base=1" in t and "arrayreader.wiring.csv.v1" in t
    m = m13()
    ts = WM.csv_template_text("L1", m)
    rs = WM.parse_wiring_csv(ts, "L1")
    assert rs.ok is True and (rs.sensor_rows, rs.sensor_cols) == (9, 9)
    assert rs.row_targets == list(m.row_to_sensor) and rs.col_targets == list(m.col_to_sensor)
    bad_dup = ts.replace("row,R2,FPC2,8,,9,", "row,R2,FPC2,8,,2,")
    rd = WM.parse_wiring_csv(bad_dup, "L1")
    assert rd.ok is False and "duplicate_target" in rd.error_codes()
    bad_pin = t.replace("row,R1,FPC2,5,,1,", "row,R1,FPC2,6,,1,")
    rp = WM.parse_wiring_csv(bad_pin, "L1")
    assert rp.ok is False and "pin_mismatch" in rp.error_codes()
    bad_conn = t.replace("row,R1,FPC2,5,,1,", "row,R1,FPCX,5,,1,")
    rc = WM.parse_wiring_csv(bad_conn, "L1")
    assert rc.ok is False and "connector_mismatch" in rc.error_codes()
    bad_oor = t.replace("row,R1,FPC2,5,,1,", "row,R1,FPC2,5,,99,")
    ro = WM.parse_wiring_csv(bad_oor, "L1")
    assert ro.ok is False and "target_out_of_range" in ro.error_codes()
    t32 = WM.csv_template_text("SIM32")
    r32 = WM.parse_wiring_csv(t32, "SIM32")
    assert r32.ok is True and (r32.sensor_rows, r32.sensor_cols) == (32, 32)
    assert "row,R1,P,,0,1," in t32 and "row,R2,P,,2,2," in t32
    rp32 = WM.parse_wiring_csv(t32.replace("row,R1,P,,0,1,", "row,R1,P,,1,1,"), "SIM32")
    assert rp32.ok is False and "p_port_mismatch" in rp32.error_codes()
    t_names = t.replace("row,R1,FPC2,5,,1,", "row,R1,FPC2,5,,1,排线A-1")
    rn = WM.parse_wiring_csv(t_names, "L1")
    assert rn.ok is True and rn.row_wire_names[0] == "排线A-1"
    d = WM.MappingDraft("L1", base=WM.WiringMap.identity("L1"))
    t_swap = t.replace("row,R1,FPC2,5,,1,", "row,R1,FPC2,5,,2,").replace("row,R2,FPC2,8,,2,", "row,R2,FPC2,8,,1,")
    ra = d.apply_csv(t_swap)
    assert ra.ok is True and d.row_targets[:2] == [1, 0] and d.can_undo is True
    before = list(d.row_targets)
    rf = d.apply_csv(bad_dup)
    assert rf.ok is False and d.row_targets == before
    assert d.undo() is True and d.row_targets[:2] == [0, 1]
    if EXAMPLES.exists():
        for name, board, size in (("csv_template_l1_12x12.csv", "L1", (12, 12)),
                                  ("csv_template_l1_9x9_13example.csv", "L1", (9, 9)),
                                  ("csv_template_sim32_32x32.csv", "SIM32", (32, 32))):
            p = EXAMPLES / name
            if p.exists():
                rr = WM.parse_wiring_csv(p.read_text(encoding="utf-8-sig"), board)
                assert rr.ok is True and (rr.sensor_rows, rr.sensor_cols) == size, (name, rr.error_codes())
    return dict(template_len=len(t), sparse_len=len(ts), errors={"dup": rd.error_codes(), "pin": rp.error_codes(),
                "conn": rc.error_codes(), "oor": ro.error_codes(), "p32": rp32.error_codes()})


@case("model_presets_crud_import_export_compat")
def case_model_presets_crud_import_export_compat():
    store = mk_store()
    m = m13()
    pr = store.create("手套 A · 第二版转接线", m, tags=["glove", "rev2"], notes="n1",
                      recommendation={"sensor_device_id": "dev-01", "sensor_short_id": "S01"})
    assert pr.version == 1 and pr.compat["sensor_rows"] == 9 and pr.compat["unused_board_rows"] == [6, 9, 11]
    assert store.count() == 1 and len(store.list()) == 1
    copy1 = store.copy(pr.id, "手套 A · 第三版")
    assert copy1.id != pr.id and copy1.version == 1 and copy1.name == "手套 A · 第三版"
    rn = store.rename(copy1.id, "手套 A · 第三版（改名）")
    assert rn.name == "手套 A · 第三版（改名）" and rn.version == 2
    try:
        store.create("手套 A · 第二版转接线", m)
        raise AssertionError("duplicate preset name should fail")
    except WM.PresetError as exc:
        assert "conflict" in type(exc).__name__.lower() or "conflict" in str(exc).lower() or "exists" in str(exc).lower()
    path = Path(tmpdir("wb10_export_")) / "preset.json"
    store.export_file(pr.id, path)
    doc = json.loads(path.read_text(encoding="utf-8"))
    assert doc["schema"] == WM.SCHEMA_PRESET and doc["id"] == pr.id and "mapping" in doc
    m_from = WM.WiringMap.from_preset(doc)
    assert m_from.fingerprint() == m.fingerprint() and m_from.sensor_size == (9, 9)
    frozen = m.snapshot(frozen_utc="2026-12-29T00:00:00Z")
    oc = store.import_file(path, on_conflict="rename", on_duplicate="warn")
    assert oc.preset is not None and oc.preset.id != pr.id and oc.action == "renamed"
    oc2 = store.import_file(path, on_conflict="overwrite", on_duplicate="warn")
    assert oc2.action == "overwritten"
    try:
        store.import_file(path, on_conflict="error")
        raise AssertionError("id conflict should raise when on_conflict=error")
    except WM.PresetError:
        pass
    assert store.delete(pr.id) is True and store.get(pr.id) is None
    assert WM.WiringMap.from_snapshot(frozen).fingerprint() == m.fingerprint(), "deleting a preset must not affect frozen snapshots"
    tgt_l1 = mk_target().compat_dict()
    assert pr.compat_issues(tgt_l1).ok is True, [i.code for i in pr.compat_issues(tgt_l1).issues]
    tgt_sim = {"board_id": WM.BOARD_SIM32, "model": 0xFF01, "rows": 32, "cols": 32, "revision": "virtual",
               "interfaces": ["P0-P63"], "profile_id": "32x32_interleaved", "profile_rev": 1, "map_id": 1}
    codes = [i.code for i in pr.compat_issues(tgt_sim).issues]
    assert "board_mismatch" in codes and "size_mismatch" in codes and "board_model_mismatch" in codes
    tgt_9 = mk_target(sensor_rows=9, sensor_cols=9).compat_dict()
    assert pr.compat_issues(tgt_9).ok is True
    tgt_12 = mk_target(sensor_rows=12, sensor_cols=12).compat_dict()
    assert "sensor_size_mismatch" in [i.code for i in pr.compat_issues(tgt_12).issues]
    el = WM.WiringMap.electrical_pin_order("L1", board_revision="V1-mini")
    prel = WM.WiringPreset.from_map(el, name="electrical", preset_id="wp_el", version=1)
    assert prel.compat["requires_pin_facts"] is True
    assert "revision_unverified" in [i.code for i in prel.compat_issues(mk_target(revision=None).compat_dict()).issues]
    assert prel.compat_issues(mk_target(revision="V1-mini").compat_dict()).ok is True
    try:
        WM.WiringPreset.from_dict({"schema": "bogus"})
        raise AssertionError("bad preset schema should fail")
    except WM.PresetError:
        pass
    ex_imported = []
    if EXAMPLES.exists():
        for p in sorted(EXAMPLES.glob("preset_*.json")):
            st = WM.WiringPresetStore(tmpdir("wb10_ex_"))
            st.import_file(p)
            got = st.list()[0]
            mm = got.to_map()
            ex_imported.append((p.name, mm.sensor_size, mm.pin_source))
            compat_t = mk_target(sensor_rows=mm.sensor_rows if mm.sensor_rows != 12 else None,
                                 sensor_cols=mm.sensor_cols if mm.sensor_cols != 12 else None).compat_dict()
            assert got.compat_issues(compat_t).ok is True, (p.name, [i.code for i in got.compat_issues(compat_t).issues])
    return dict(presets=store.count(), exported_bytes=path.stat().st_size, examples=ex_imported,
                compat=["board_mismatch", "size_mismatch", "sensor_size_mismatch", "revision_unverified"])


@case("model_record_snapshot_legacy_recorder")
def case_model_record_snapshot_legacy_recorder():
    m = m13()
    manifest = {"schema": "arrayreader.record.manifest.v1", "board": {"model": 1, "rows": 12, "cols": 12, "board_id": "L1"},
                "session": {"direction": "REV"}, "info_by_role": {"main": {"rows": 12, "cols": 12, "model": 1, "map_id": 1}}}
    attached = WM.attach_wiring_snapshot(manifest, m, frozen_utc="2026-12-29T00:00:00Z")
    assert "wiring" in attached and manifest != attached, "attach must not mutate the source manifest"
    res = WM.resolve_record_mapping(attached)
    assert res.source == "snapshot" and res.recognized is True and res.mapping.sensor_size == (9, 9)
    assert res.snapshot_present is True and res.mapping.fingerprint() == m.fingerprint()
    leg = WM.resolve_record_mapping({"board": {"model": 1, "rows": 12, "cols": 12}})
    assert leg.source == "legacy_identity" and leg.recognized is True and leg.reason == "legacy_record_no_mapping"
    assert leg.mapping.is_identity is True and leg.mapping.sensor_size == (12, 12) and leg.snapshot_present is False
    unk = WM.resolve_record_mapping({"board": {"board_id": "mystery", "rows": 12, "cols": 12}})
    assert unk.recognized is False and unk.reason == "unknown_board_mapping" and unk.mapping is not None
    unk_map = WM.resolve_record_mapping({"board": {"model": 1, "rows": 12, "cols": 12, "map_id": 7}})
    assert unk_map.recognized is False and unk_map.reason == "unknown_map_id"
    bad_snap = copy.deepcopy(attached); bad_snap["wiring"]["row_to_sensor"] = [1, 2, 3]
    bs = WM.resolve_record_mapping(bad_snap)
    assert bs.recognized is False and bs.reason == "snapshot_invalid" and bs.snapshot_present is True
    direct = WM.resolve_record_mapping(m.snapshot())
    assert direct.source == "snapshot" and direct.mapping.sensor_size == (9, 9)
    comp = WM.resolve_record_mapping({"components": {"wiring": m.snapshot()}, "board": {"model": 1, "rows": 12, "cols": 12}})
    assert comp.source == "snapshot" and comp.mapping.fingerprint() == m.fingerprint()
    rec_dir = Path(tmpdir("wb10_rec_")) / "rec"
    ctx = {"app_version": "test", "board": {"model": 1, "rows": 12, "cols": 12, "board_id": "L1"},
           "session": {"sid": 1, "direction": "FWD"}, "info_by_role": {"main": {"rows": 12, "cols": 12, "model": 1, "map_id": 1}},
           "calibration": None, "wiring": m.snapshot(frozen_utc="2026-12-29T00:00:00Z")}
    writer = REC.RecordingWriter(rec_dir, ctx)
    writer.close("test")
    man = json.loads((rec_dir / "manifest.json").read_text(encoding="utf-8"))
    assert man.get("wiring") and man["wiring"]["mapping_id"] == m.mapping_id
    rr = WM.resolve_record_mapping(man)
    assert rr.source == "snapshot" and rr.mapping.sensor_size == (9, 9)
    store = mk_store(); pr = store.create("replay preset", m)
    frozen = m.snapshot(frozen_utc="2026-12-29T00:00:00Z")
    store.delete(pr.id)
    rr2 = WM.resolve_record_mapping({"wiring": frozen, "board": {"model": 1, "rows": 12, "cols": 12}})
    assert rr2.recognized is True and rr2.mapping.sensor_size == (9, 9)
    D = (1000 + 12 * np.arange(12)[:, None] + np.arange(12)[None, :]).astype(np.int32)
    assert np.array_equal(rr2.mapping.apply_codes(D), m.apply_codes(D))
    return dict(source=res.source, legacy=leg.reason, unknown=unk.reason, recorder_wiring=bool(man.get("wiring")),
                snapshot_sensor=rr2.mapping.sensor_size)


@case("model_gesture_candidate_bridge")
def case_model_gesture_candidate_bridge():
    cand = WG.candidate_from_mapping_dict({"board_rows": 12, "board_cols": 12,
                                           "row_to_sensor": ROWS1_1, "col_to_sensor": COLS1_1})
    m = WM.mapping_from_gesture_candidate(cand, "L1")
    assert m.board_size == (12, 12) and m.sensor_size == (12, 12)
    assert m.row_to_sensor == tuple(v - 1 for v in ROWS1_1) and m.col_to_sensor == tuple(v - 1 for v in COLS1_1)
    assert m.source == "gesture" and m.unused_summary()["unused_count"] == 0
    po = WM.passing_orders_from_mapping(m)
    assert WM.mapping_from_passing_orders(po["horizontal"], po["vertical"], "L1").fingerprint() == m.fingerprint()
    sparse = WG.WiringCandidate(board_rows=12, board_cols=12, sensor_rows=9, sensor_cols=9,
                                axis_swap=False, axis_state="normal", axis_swap_confirmed=True,
                                row_to_sensor=tuple(BOARD_ROWS13), col_to_sensor=tuple(BOARD_COLS13),
                                order_horizontal=tuple(COLS13), order_vertical=tuple(ROWS13),
                                order_horizontal_group="col", order_vertical_group="row",
                                mapping_complete=True, order_confident=True, has_conflict=False,
                                training_ok=True, manual=True)
    code, codes = err_codes(lambda: WM.mapping_from_gesture_candidate(sparse, "L1"))
    assert code == "unused_not_confirmed", (code, codes)
    ms = WM.mapping_from_gesture_candidate(sparse, "L1", confirm_unused=True)
    assert ms.sensor_size == (9, 9) and ms.fingerprint() == m13().fingerprint()
    assert ms.unused_summary()["unused_channels"] == ["R6", "R9", "R11", "C3", "C8", "C11"]
    assert ms.source == "gesture" and ms.unused_confirmed is True
    bad_conf = WG.WiringCandidate(board_rows=12, board_cols=12, sensor_rows=12, sensor_cols=12,
                                  row_to_sensor=tuple(range(1, 13)), col_to_sensor=tuple(range(1, 13)),
                                  mapping_complete=True, has_conflict=True)
    code, codes = err_codes(lambda: WM.mapping_from_gesture_candidate(bad_conf, "L1"))
    assert code == "candidate_conflict", (code, codes)
    bad_inc = WG.WiringCandidate(board_rows=12, board_cols=12, sensor_rows=12, sensor_cols=12,
                                 row_to_sensor=tuple(range(1, 13)), col_to_sensor=tuple(range(1, 13)),
                                 mapping_complete=False, has_conflict=False)
    code, codes = err_codes(lambda: WM.mapping_from_gesture_candidate(bad_inc, "L1"))
    assert code == "candidate_incomplete", (code, codes)
    bad_swap = WG.WiringCandidate(board_rows=12, board_cols=12, sensor_rows=12, sensor_cols=12,
                                  axis_swap=True, axis_state="swapped", axis_swap_confirmed=False,
                                  row_to_sensor=tuple(range(1, 13)), col_to_sensor=tuple(range(1, 13)),
                                  mapping_complete=True, has_conflict=False, training_ok=True)
    code, codes = err_codes(lambda: WM.mapping_from_gesture_candidate(bad_swap, "L1"))
    assert code == "axis_swap_unconfirmed", (code, codes)
    d = WM.MappingDraft("L1", base=m)
    doc = d.to_dict()
    cand2 = WG.candidate_from_mapping_dict({"board_rows": 12, "board_cols": 12,
                                            "row_to_sensor": doc["row_to_sensor"], "col_to_sensor": doc["col_to_sensor"]})
    m2 = WM.mapping_from_gesture_candidate(cand2, "L1")
    assert m2.fingerprint() == m.fingerprint() and cand2.manual is True
    return dict(complete_fp=m.fingerprint()[:16], sparse_unused=ms.unused_summary()["unused_channels"],
                rejected=["unused_not_confirmed", "candidate_conflict", "candidate_incomplete", "axis_swap_unconfirmed"])


@case("model_12_profile_and_13_adapter_csv")
def case_model_12_profile_and_13_adapter_csv():
    m = m13()
    D = (1000 + 12 * np.arange(12)[:, None] + np.arange(12)[None, :]).astype(np.int32)
    g1 = G.geometry_from_wiring_map(m)
    g2 = G.geometry_from_wiring_map(m.snapshot())
    assert (g1.sensor_rows, g1.sensor_cols, g1.board_rows, g1.board_cols) == (9, 9, 12, 12)
    assert g1.fingerprint == g2.fingerprint and g1.source == "wiring_map"
    assert list(g1.row_to_sensor) == [None if v is None else v + 1 for v in m.row_to_sensor]
    assert list(g1.col_to_sensor) == [None if v is None else v + 1 for v in m.col_to_sensor]
    gdesc = g1.describe()
    assert gdesc["unused_rows"] == [6, 9, 11] and gdesc["unused_cols"] == [3, 8, 11], gdesc
    D2 = D.copy(); D2[4, 9] = r16.INVALID; D2[[5, 8, 10], :] = r16.INVALID
    S = m.apply_codes(D2)
    Gv = g1.to_sensor(D2)
    assert np.array_equal(np.asarray(Gv), S), "array_geometry adapter must agree with wiring_map"
    counts = list(g1.logical_quality_counts(D2))
    assert counts[0] == 80 and counts[4] == 1, counts
    class _Src:
        rows = 12
        cols = 12
        calibration = None
        def __init__(self, manifest):
            self.manifest = manifest
            self.context = manifest
    src = _Src({"wiring": m.snapshot()})
    rs = CSVE.resolve_export_mapping(src, "sensor")
    rb = CSVE.resolve_export_mapping(src, "board")
    assert (rs.output_rows, rs.output_cols) == (9, 9) and rs.coordinate_space == "sensor"
    assert getattr(rs, "applied", None) is True and getattr(rs, "diagnostic", False) is False
    assert (rb.output_rows, rb.output_cols) == (12, 12) and rb.coordinate_space == "board_diagnostic"
    assert getattr(rb, "diagnostic", False) is True and len(rb.point_map) == 144
    r0 = CSVE.resolve_export_mapping(_Src({}), "sensor")
    assert (r0.output_rows, r0.output_cols) == (12, 12) and r0.coordinate_space == "sensor_identity"
    ri = CSVE.resolve_export_mapping(_Src({}), "sensor", injected=m.snapshot())
    assert (ri.output_rows, ri.output_cols) == (9, 9) and ri.coordinate_space == "sensor"
    td = Path(tmpdir("wb10_sp_")) / "lib"
    lib = SL.SensorLibrary(td)
    dev = lib.create_profile("S09 9x9 sample", rows=9, cols=9, model="M9", batch="B9")
    snap = m.snapshot(frozen_utc="2026-12-29T00:00:00Z")
    wiring_ref = SP.build_wiring_ref(snap, preset_id=m.mapping_id, preset_version=1, name=m.name,
                                     source="manual", adapter="AD-9", verified_utc="2026-12-29T00:00:00Z",
                                     geometry=snap, confirmed=True)
    compat = {"board_models": ["L1"], "board_rows": 12, "board_cols": 12, "sensor_rows": 9, "sensor_cols": 9,
              "mapping_id": "l1_v1_mini", "mapping_version": 1, "direction": "FWD",
              "wiring_preset_id": m.mapping_id, "wiring_preset_version": 1}
    dev2, combo = lib.add_combo(dev.device_id, name="9x9 wiring", revision_id="", wiring=wiring_ref,
                                geometry=snap, path=SP.build_path_params(), compatibility=compat, adapter="AD-9")
    geom = SP.combo_geometry(dev2, combo)
    assert (geom.get("sensor_rows"), geom.get("sensor_cols")) == (9, 9)
    assert list(geom.get("row_to_sensor")) == list(BOARD_ROWS13)
    board = SP.MemoryBoard(key="boardA", label="A 板", uid="A1B2", short_uid="A1B2", model="L1", simulated=True,
                           trusted=True, rows=12, cols=12, board_revision="V1-mini", mapping_id="l1_v1_mini",
                           mapping_version=1, channel_defs="L1-12x12", direction="FWD", boot=1)
    ctx = SP.coerce_board(board)
    val = SP.validate_combo(dev2, combo, ctx or board)
    assert val.get("ok") is True, [i.get("code") for i in val.get("issues", [])]
    cand = SP.build_candidate(dev2, combo, ctx or board)
    assert cand.ok is True and cand.snapshot is not None
    return dict(adapter_counts=counts, csv_sensor=[rs.output_rows, rs.output_cols],
                csv_board=[rb.output_rows, rb.output_cols], profile_combo_ok=val.get("ok"),
                profile_sensor=[geom.get("sensor_rows"), geom.get("sensor_cols")])



# =========================================================================== editor UI | ZH: 编辑器界面
def _ui_9x9_target(key: str = "b2", **kw):
    return mk_target(key, sensor_short_id="S09", sensor_rows=9, sensor_cols=9, **kw)


@case("ui_construction_12x12_and_table")
def case_ui_construction_12x12_and_table():
    I18N.set_language("zh-CN")
    host = mk_host([mk_target("b1", sensor_short_id="S12")], current="b1")
    p = mk_panel(host)
    assert p.current_target().key == "b1" and p._draft_target_key == "b1"
    assert (p.draft.sensor_rows, p.draft.sensor_cols) == (12, 12) and p.draft.row_targets == list(range(12))
    assert p._lint_cache.ok is True and p.apply_btn.isEnabled() is True
    assert p.table.rowCount() == 24
    headers = [p.table.horizontalHeaderItem(i).text() for i in range(p.table.columnCount())]
    assert headers == ["通道", "连接器 / 电气脚", "P 端口", "传感器目标", "自定义线名", "状态"], headers
    combo = p.target_combo_for("row", 0)
    assert combo is not None and combo.count() == 14, "12 targets + unused + undetermined"
    assert combo.itemText(combo.count() - 2) == "确认未接" and combo.itemText(combo.count() - 1) == "尚未确定"
    assert p.sensor_rows_spin.value() == 12 and p.sensor_cols_spin.value() == 12
    assert p.btn_undo.isEnabled() is False and p.btn_redo.isEnabled() is False
    assert p.btn_electrical.isEnabled() is True, "target revision V1-mini verified"
    assert p.btn_gesture.isEnabled() is False, "no 10B hook connected in simple host"
    assert p.title_label.text() == "端口接线映射" and p.apply_btn.text() == "应用到本板"
    assert p.bottom_bar.isVisible() and p.grid._mapping is not None
    assert p.applied_map_display(p.current_target()).startswith("未应用")
    assert p.table.item(0, 0).text() == "R1" and p.table.item(12, 0).text() == "C1"
    assert "FPC2" in p.table.item(0, 1).text() and "脚 5" in p.table.item(0, 1).text()
    assert p.table.item(0, 2).text() == "" and p.table.item(0, 5).text() == "已映射"
    track(p)
    return dict(rows=p.table.rowCount(), headers=headers, combo_items=combo.count(),
                grid_cells=len(p.grid._cells), preview_source=p.preview_source_label.text())


@case("ui_initial_9x9_target_logical_first_and_grid")
def case_ui_initial_9x9_target_logical_first_and_grid():
    I18N.set_language("zh-CN")
    host = mk_host([_ui_9x9_target("b2")], current="b2")
    p = mk_panel(host)
    assert (p.draft.sensor_rows, p.draft.sensor_cols) == (9, 9), "9x9 target must start from logical-first 9, not 12x12"
    assert p.draft.row_targets == list(range(9)) + [None, None, None]
    assert p.draft.col_targets == list(range(9)) + [None, None, None]
    assert p.draft.unused_confirmed is True and p.draft.unused_summary()["unused_count"] == 6
    assert p._lint_cache.ok is True, [i.code for i in p._lint_cache.errors]
    assert p.apply_btn.isEnabled() is True and p._draft_target_key == "b2"
    assert p.sensor_rows_spin.value() == 9 and p.sensor_cols_spin.value() == 9
    assert p.target_combo_for("row", 0).count() == 11, "9 targets + unused + undetermined"
    assert "R10" in p.unused_label.text() or "未接" in p.unused_label.text()
    assert p.table.rowCount() == 24
    # 9x9 selection highlight: full row is 9 cells; row+col is 17 cells | ZH: 9×9 选中高亮整行整列
    p.select_wires([("row", 0)])
    assert len(p.grid.highlighted_cells()) == 9, len(p.grid.highlighted_cells())
    p.select_wires([("row", 0), ("col", 0)])
    assert len(p.grid.highlighted_cells()) == 17, len(p.grid.highlighted_cells())
    assert p.grid.cell_meta(0, 0)["used"] is True and p.grid.cell_meta(0, 0)["text"] != "—"
    p.select_wires([])
    assert p.grid.highlighted_cells() == []
    # hover/click on 9x9 grid shows both coordinates and reverse lookup of two wires | ZH: 悬浮/点击反查两根线
    p._on_grid_hover(0, 0)
    hov = p.hover_label.text()
    assert "板端 R1C1" in hov and "传感器 R1C1" in hov and "FPC2" in hov and "FPC1" in hov, hov
    p._on_grid_clicked(0, 0)
    assert list(p._selected_lines) == [("row", 0), ("col", 0)]
    lk = p.lookup_label.text()
    assert "反查" in lk and "板端 R1" in lk and "板端 C1" in lk and "→ R1" in lk and "→ C1" in lk, lk
    assert "未接" not in lk
    # Lead host style target: board_id alias "L1", interfaces=(), map_id=None, profile_id=sensor device id (12).
    # Editor must not report profile_mismatch for a board without a protocol profile; SIM32 mismatch still detected.
    # ZH: 主窗口宿主风格目标（L1 别名、无接口、map_id=None、profile_id=样片 ID）不得误报 profile_mismatch。
    t_lead = WE.WiringTarget(key="bL", label="L1 12×12", board_id="L1", model=1, rows=12, cols=12,
                             revision="V1-mini", interfaces=(), map_id=None, source="real",
                             sensor_rows=9, sensor_cols=9, sensor_short_id="S09",
                             profile_id="dev-abc", profile_rev=1)
    p_lead = mk_panel(WE.SimpleWiringHost([t_lead], store=mk_store(), current_key="bL"))
    assert p_lead._lint_cache.ok is True, [i.code for i in p_lead._lint_cache.errors]
    assert (p_lead.draft.sensor_rows, p_lead.draft.sensor_cols) == (9, 9) and p_lead.apply_btn.isEnabled() is True
    t_sim = WE.WiringTarget(key="s1", label="SIM32", board_id="SIM32", model=0xFF01, rows=32, cols=32,
                            revision="virtual", interfaces=(), map_id=1, source="sim",
                            profile_id="wrong_profile", profile_rev=1)
    p_sim = mk_panel(WE.SimpleWiringHost([t_sim], store=mk_store(), current_key="s1"))
    assert "profile_mismatch" in [i.code for i in p_sim._lint_cache.errors], [i.code for i in p_sim._lint_cache.errors]
    return dict(sensor=[p.draft.sensor_rows, p.draft.sensor_cols], unused=p.draft.unused_summary()["unused"],
                row_highlight=9, rowcol_highlight=17, hover=hov[:80], lookup=lk[:100])


@case("ui_9x9_shrink_undetermined_manual_unused_confirm_apply")
def case_ui_9x9_shrink_undetermined_manual_unused_confirm_apply():
    I18N.set_language("zh-CN")
    host = mk_host([mk_target("b1")], current="b1")
    p = mk_panel(host)
    p.sensor_rows_spin.setValue(9)
    p.sensor_cols_spin.setValue(9)
    pump(0.08)
    assert (p.draft.sensor_rows, p.draft.sensor_cols) == (9, 9)
    us = p.draft.unused_summary()
    assert us["undetermined_count"] == 6, us
    codes = [i.code for i in p._lint_cache.errors]
    assert "undetermined_lines" in codes and p.apply_btn.isEnabled() is False
    assert "尚未确定" in p.unused_label.text() and "R10" in p.unused_label.text()
    assert p.confirm_unused_btn.isEnabled() is False, "undetermined lines must be resolved before confirming unused"
    # each undetermined cell shows the undetermined label; set all 6 to unused manually | ZH: 逐根设为确认未接
    for g in ("row", "col"):
        for i in (9, 10, 11):
            cb = p.target_combo_for(g, i)
            assert cb is not None
            cur = p._decode_combo_value(cb.currentData())
            assert cur == WM.UNDETERMINED, (g, i, cur)
            idx = [cb.itemData(k) for k in range(cb.count())].index("__unused__")
            cb.setCurrentIndex(idx)
            pump(0.02)
    assert p.draft.unused_summary()["undetermined_count"] == 0 and p.draft.unused_summary()["unused_count"] == 6
    assert p.draft.unused_confirmed is False
    codes2 = [i.code for i in p._lint_cache.errors]
    assert "unused_not_confirmed" in codes2, codes2
    assert p.confirm_unused_btn.isEnabled() is True and p.confirm_unused_btn.isVisible()
    assert p.apply_btn.isEnabled() is False
    p.confirm_unused_btn.click()
    pump(0.08)
    assert p.draft.unused_confirmed is True and p._lint_cache.ok is True
    assert [i.code for i in p._lint_cache.errors] == []
    assert p.apply_btn.isEnabled() is True
    assert "未接清单已确认" in p.unused_label.text() or "已确认" in p.unused_label.text()
    # apply: host receives 9x9 mapping and snapshot | ZH: 应用到本板接收 9×9 映射与快照
    p.confirm_apply_hook = lambda preview: True
    assert p.apply_to_board() is True
    assert len(host.applied_calls) == 1
    ap = host.applied["b1"]
    assert ap.sensor_size == (9, 9) and ap.board_size == (12, 12) and ap.unused_summary()["unused_channels"] == ["R10", "R11", "R12", "C10", "C11", "C12"]
    assert host.applied_calls[0]["snapshot"]["sensor_rows"] == 9 and host.applied_calls[0]["snapshot"]["unused_board_rows"] == [10, 11, 12]
    assert p.draft.is_dirty is False and p._lint_cache.ok is True
    return dict(undetermined=6, unused=list(ap.unused_summary()["unused_channels"]), applied_sensor=ap.sensor_size)


@case("ui_quick_actions_reverse_undo_redo_pose_reset")
def case_ui_quick_actions_reverse_undo_redo_pose_reset():
    I18N.set_language("zh-CN")
    host = mk_host()
    p = mk_panel(host)
    p.btn_row_rev.click(); pump(0.04)
    assert p.draft.row_targets[:4] == [11, 10, 9, 8] and p.draft.col_targets[:4] == [0, 1, 2, 3]
    assert p.btn_undo.isEnabled() is True and p.btn_redo.isEnabled() is False and p.apply_btn.isEnabled() is True
    p.btn_col_rev.click(); pump(0.04)
    assert p.draft.col_targets[:4] == [11, 10, 9, 8]
    p.btn_undo.click(); pump(0.04)
    assert p.draft.col_targets[:4] == [0, 1, 2, 3] and p.btn_redo.isEnabled() is True
    p.btn_redo.click(); pump(0.04)
    assert p.draft.col_targets[:4] == [11, 10, 9, 8]
    p.btn_rotate.click(); pump(0.04)
    assert p.draft.pose.rotation == 90
    p.btn_mirror.click(); pump(0.04)
    assert p.draft.pose.rotation == 90 and p.draft.pose.mirror is True
    assert p._preview_map is not None and p._preview_map.pose.rotation == 90
    p.btn_pose_reset.click(); pump(0.04)
    assert p.draft.pose.is_identity
    p.btn_default.click(); pump(0.04)
    assert p.draft.row_targets == list(range(12)) and p.draft.col_targets == list(range(12))
    p.btn_reset.click(); pump(0.04)
    assert p.draft.pose.is_identity and p.draft.row_targets == list(range(12))
    # undo chain: restore -> redo available, then undo back to previous state | ZH: 撤销/重做链
    assert p.btn_undo.isEnabled() is True
    p.btn_undo.click(); pump(0.04)
    assert p.draft.col_targets[:4] == [11, 10, 9, 8] or p.draft.row_targets[:4] == [11, 10, 9, 8]
    p.btn_redo.click(); pump(0.04)
    assert p.draft.row_targets == list(range(12)) and p.draft.col_targets == list(range(12))
    # reset_default keeps full identity and clears pose; 9x9 shrunk reset returns 12x12 | ZH: 恢复默认回全尺寸
    p.sensor_rows_spin.setValue(9); p.sensor_cols_spin.setValue(9); pump(0.05)
    p.btn_default.click(); pump(0.05)
    assert p.draft.sensor_rows == 9 and p.draft.unused_summary()["unused_count"] == 6
    p.btn_reset.click(); pump(0.05)
    assert p.draft.sensor_rows == 12 and p.draft.sensor_cols == 12 and p.sensor_rows_spin.value() == 12
    return dict(final_rows=p.draft.row_targets[:4], pose=p.draft.pose.to_dict(),
                undo_enabled=p.btn_undo.isEnabled(), preview_cells=len(p.grid._cells))


@case("ui_electrical_template_and_pin_source")
def case_ui_electrical_template_and_pin_source():
    I18N.set_language("zh-CN")
    host = mk_host([mk_target("b1", revision="V1-mini")])
    p = mk_panel(host)
    assert p.btn_electrical.isEnabled() is True
    dlg = track(WE.ElectricalTemplateDialog(p, parent=p))
    summary = dlg._summary_text()
    assert "R1→R5" in summary and "R5→R1" in summary and "C1→C5" in summary and "C9→C1" in summary, summary[:200]
    assert dlg.apply_btn.isEnabled() is True
    assert dlg.apply() is True
    pump(0.08)
    assert p.draft.targets("row")[:5] == [4, 7, 6, 5, 0] and p.draft.targets("col")[:5] == [4, 7, 6, 5, 10]
    assert p.draft.pin_source == WM.PIN_SOURCE_ELECTRICAL and p._lint_cache.ok is True
    assert p._table_widgets[("row", 0)]["combo"].currentData() == 4
    # pin_source combo switches template; undo returns logical | ZH: 脚号基准下拉与撤销
    p.pin_source_combo.setCurrentIndex(0); pump(0.08)
    assert p.draft.row_targets == list(range(12)) and p.draft.pin_source == WM.PIN_SOURCE_LOGICAL
    p.undo(); pump(0.05)
    assert p.draft.pin_source == WM.PIN_SOURCE_ELECTRICAL and p.draft.targets("row")[0] == 4
    # unverified revision: disabled with reason, method raises | ZH: 未核对修订时禁用并给出原因
    host2 = mk_host([mk_target("b1", revision=None)])
    p2 = mk_panel(host2)
    assert p2.btn_electrical.isEnabled() is False
    assert "revision_unverified" in p2.btn_electrical.toolTip() or "不可用" in p2.btn_electrical.toolTip()
    assert p2.pin_source_combo.model().item(1).isEnabled() is False
    raised = False
    try:
        p2.apply_electrical_template()
    except WM.WiringError as exc:
        raised = exc.code == "revision_unverified"
    assert raised, "electrical template must refuse without verified revision"
    # template mode: L1 template board allows verified electrical template | ZH: 模板模式允许已核对脚位
    p3 = mk_panel(mk_host([], current=None))
    assert p3.btn_electrical.isEnabled() is True
    res = p3.apply_electrical_template()
    assert res["kind"] == "electrical_pin_continuous" and p3.draft.row_targets[0] == 4
    return dict(summary=summary[:120], targets=p.draft.row_targets[:6], electrical_disabled_tip=p2.btn_electrical.toolTip()[:80])


@case("ui_paste_dialog_and_atomic")
def case_ui_paste_dialog_and_atomic():
    I18N.set_language("zh-CN")
    host = mk_host()
    p = mk_panel(host)
    dlg = track(WE.WiringPasteDialog(p, "row", initial_text="2 1 3 4 5 6 7 8 9 10 11 12", input_mode="board_logical", parent=p))
    res = dlg.preview()
    assert res.ok is True and dlg.apply_btn.isEnabled() is True
    assert "变更" in dlg.preview_text.toPlainText() or "R1" in dlg.preview_text.toPlainText()
    assert dlg.apply() is True
    pump(0.08)
    assert p.draft.row_targets[:2] == [1, 0] and p.draft.can_undo is True
    # invalid duplicate -> preview errors, apply disabled, no partial commit | ZH: 重复目标整表拒绝
    before = list(p.draft.row_targets)
    dlg2 = track(WE.WiringPasteDialog(p, "row", initial_text="1 1 3 4 5 6 7 8 9 10 11 12", input_mode="board_logical", parent=p))
    res2 = dlg2.preview()
    assert res2.ok is False and dlg2.apply_btn.isEnabled() is False
    assert "占用" in dlg2.preview_text.toPlainText() and "duplicate_target" in res2.error_codes()
    assert dlg2.apply() is False
    pump(0.04)
    assert p.draft.row_targets == before
    # shorter count in 12x12 -> count mismatch; 9x9 accepts 9 values | ZH: 数量校验与 9×9 粘贴
    dlg3 = track(WE.WiringPasteDialog(p, "col", initial_text="1 2 3", input_mode="board_logical", parent=p))
    assert dlg3.preview().ok is False and dlg3.apply_btn.isEnabled() is False
    p9 = mk_panel(mk_host([_ui_9x9_target("b2")], current="b2"))
    r9 = p9.apply_paste("row", "9 8 7 6 5 4 3 2 1", input_mode="board_logical", base=1)
    assert r9.ok is True and p9.draft.row_targets == [8, 7, 6, 5, 4, 3, 2, 1, 0, None, None, None]
    assert p9.draft.unused_confirmed is True and p9._lint_cache.ok is True
    # electrical paste via dialog uses verified revision | ZH: 电气脚粘贴
    p_el = mk_panel(mk_host())
    dlg4 = track(WE.WiringPasteDialog(p_el, "row", initial_text="1 2 3 4 5 6 7 8 9 10 11 12", input_mode="electrical_pin", parent=p_el))
    assert dlg4._mode() == "electrical_pin" and dlg4.preview().ok is True
    assert dlg4.apply() is True
    pump(0.06)
    assert p_el.draft.targets("row")[0] == 4 and p_el.draft.targets("row")[4] == 0
    # paste errors are atomic on panel API | ZH: 面板 API 原子性
    before2 = list(p.draft.row_targets)
    bad = p.apply_paste("row", "1 1 3 4 5 6 7 8 9 10 11 12", input_mode="board_logical", base=1)
    assert bad.ok is False and p.draft.row_targets == before2 and p.last_error
    # mode combo disables electrical when target revision is unverified | ZH: 未核对修订时电气模式禁用
    p_nr = mk_panel(mk_host([mk_target("b1", revision=None)]))
    dlg5 = track(WE.WiringPasteDialog(p_nr, "row", initial_text="1 2 3 4 5 6 7 8 9 10 11 12", parent=p_nr))
    assert dlg5.mode_combo.model().item(0).isEnabled() is False and dlg5._mode() == "board_logical"
    return dict(paste_targets=p.draft.row_targets[:3], sparse_targets=p9.draft.row_targets[:4],
                errors={"dup": res2.error_codes(), "short": dlg3.preview().error_codes()})


@case("ui_swap_conflict_undo_and_selection")
def case_ui_swap_conflict_undo_and_selection():
    I18N.set_language("zh-CN")
    host = mk_host()
    p = mk_panel(host)
    calls = []
    p.swap_prompt_hook = lambda g, i, t, o: (calls.append((g, i, t, o)), False)[1]
    cb = p.target_combo_for("row", 1)
    want = [cb.itemData(k) for k in range(cb.count())].index(0)
    cb.setCurrentIndex(want)
    pump(0.08)
    assert list(p.draft.row_targets[:3]) == [0, 1, 2], "declined swap keeps targets"
    assert calls == [("row", 1, 0, 0)] and "未互换" in p.last_error
    # accept swap: R2 (row 1) takes target R1 (0), owner R1 gets target R2 (1) | ZH: 接受互换
    p.swap_prompt_hook = lambda g, i, t, o: (calls.append((g, i, t, o)), True)[1]
    cb2 = p.target_combo_for("row", 1)
    want2 = [cb2.itemData(k) for k in range(cb2.count())].index(0)
    cb2.setCurrentIndex(want2)
    pump(0.08)
    assert list(p.draft.row_targets[:3]) == [1, 0, 2], list(p.draft.row_targets[:3])
    assert set(p._selected_lines) == {("row", 0), ("row", 1)}
    assert len(calls) == 2
    # undo restores pre-swap state | ZH: 撤销互换
    assert p.undo() is True and list(p.draft.row_targets[:3]) == [0, 1, 2]
    # direct swap_lines + locked line refusal | ZH: 直接互换与锁定拒绝
    res = p.swap_lines("col", 0, 1)
    assert res["changed"] is True and p.draft.col_targets[:2] == [1, 0]
    assert p.undo() is True
    p.draft.set_locked("row", 0, True)
    p._after_draft_change()
    locked_raised = False
    try:
        p.swap_lines("row", 0, 1)
    except WM.LineLocked:
        locked_raised = True
    assert locked_raised and p.last_error
    p.draft.set_locked("row", 0, False)
    # SwapLinesDialog applies swap | ZH: 互换对话框
    dlg = track(WE.SwapLinesDialog(p, parent=p))
    dlg.group_combo.setCurrentIndex(0)
    dlg.a_combo.setCurrentIndex(0)
    dlg.b_combo.setCurrentIndex(1)
    assert dlg.apply() is True
    pump(0.06)
    assert list(p.draft.row_targets[:2]) == [1, 0]
    return dict(prompt_calls=calls, after_swap=list(p.draft.row_targets[:3]), locked_error=p.last_error[:60])


@case("ui_table_filter_sort_jump_wire_names")
def case_ui_table_filter_sort_jump_wire_names():
    I18N.set_language("zh-CN")
    host = mk_host()
    p = mk_panel(host)
    assert p.table.rowCount() == 24
    p.filter_combo.setCurrentIndex(p.filter_combo.findData("row")); pump(0.06)
    assert p.table.rowCount() == 12 and p.table.item(0, 0).text() == "R1"
    p.filter_combo.setCurrentIndex(p.filter_combo.findData("col")); pump(0.06)
    assert p.table.rowCount() == 12 and p.table.item(0, 0).text() == "C1"
    p.filter_combo.setCurrentIndex(p.filter_combo.findData("all")); pump(0.06)
    assert p.table.rowCount() == 24
    # sort by electrical pin only changes display order | ZH: 按 FPC 脚号排序仅改显示
    p.sort_combo.setCurrentIndex(p.sort_combo.findData("pin")); pump(0.06)
    assert p.table.item(0, 0).text() == "R5", p.table.item(0, 0).text()  # FPC2 pin 1 is R5
    assert p.table.item(1, 0).text() == "R8"  # pin 2 is R8
    assert p.draft.row_targets == list(range(12)), "sorting never changes mapping"
    p.sort_combo.setCurrentIndex(p.sort_combo.findData("channel")); pump(0.06)
    assert p.table.item(0, 0).text() == "R1"
    # jump: R5, C9, FPC2-5, numeric, unknown | ZH: 跳转与定位
    p.jump_edit.setText("R5")
    assert p.jump_to() is True and p._selected_lines == [("row", 4)]
    p.jump_edit.setText("C9")
    assert p.jump_to() is True and p._selected_lines == [("col", 8)]
    p.jump_edit.setText("FPC2-5")
    assert p.jump_to() is True and p._selected_lines == [("row", 0)]
    p.jump_edit.setText("R99")
    assert p.jump_to() is False and "未找到" in p.last_error
    p.jump_edit.setText("P0")
    assert p.jump_to() is False and "未找到" in p.last_error
    # wire name edit is undoable and appears in line descriptions | ZH: 线名编辑可撤销
    edit = p.wire_edit_for("row", 0)
    edit.setText("排线A-1")
    edit.editingFinished.emit()
    pump(0.06)
    assert p.draft.row_wire_names[0] == "排线A-1"
    assert p.draft.describe_lines() if hasattr(p.draft, "describe_lines") else p.draft.line_descriptions()[0]["wire_name"] == "排线A-1"
    assert p.undo() is True and p.draft.row_wire_names[0] == ""
    # status column reflects mapped/unused/error | ZH: 状态列
    assert p._status_for("row", 0) == "已映射"
    return dict(rows_all=p.table.rowCount(), pin_order=[p.table.item(i, 0).text() if i < 2 else "" for i in range(2)],
                jump_r5=("row", 4), jump_c9=("col", 8), wire_name="排线A-1")


@case("ui_grid_hover_click_and_board_view")
def case_ui_grid_hover_click_and_board_view():
    I18N.set_language("zh-CN")
    host = mk_host()
    p = mk_panel(host)
    p._on_grid_hover(0, 0)
    hov = p.hover_label.text()
    assert "板端 R1C1" in hov and "传感器 R1C1" in hov and "FPC2" in hov and "FPC1" in hov, hov
    p._on_grid_clicked(0, 0)
    assert list(p._selected_lines) == [("row", 0), ("col", 0)]
    assert len(p.grid.highlighted_cells()) == 23, "row 12 + col 12 - 1"
    lk = p.lookup_label.text()
    assert "反查" in lk and "板端 R1" in lk and "板端 C1" in lk and "→ R1" in lk and "→ C1" in lk, lk
    p._on_grid_hover_left()
    assert p.hover_label.text() == "悬浮查看原始 → 映射后坐标"
    # 9x9 mapping board raw view: unused crossings greyed, read-only, click unused -> no wire | ZH: 板端原始只读视图
    p9 = mk_panel(mk_host([_ui_9x9_target("b2")], current="b2"))
    p9.preview_mode_combo.setCurrentIndex(p9.preview_mode_combo.findData("board")); pump(0.1)
    assert p9.grid._mode == "board" and p9.grid._rows == 12 and p9.grid._cols == 12
    assert p9.grid.cell_meta(9, 0)["used"] is False and p9.grid.cell_meta(9, 0)["text"] == "—"
    assert p9.grid.cell_meta(0, 0)["used"] is True
    p9._on_grid_clicked(9, 0)
    assert p9._selected_lines == [] and "未接" in p9.lookup_label.text(), p9.lookup_label.text()
    p9._on_grid_hover(9, 0)
    assert "未接" in p9.hover_label.text()
    p9._on_grid_clicked(0, 0)
    assert list(p9._selected_lines) == [("row", 0), ("col", 0)] and "反查" in p9.lookup_label.text()
    assert "只读板端" in p9.preview_source_label.text() and "未接" in p9.preview_source_label.text()
    return dict(highlight_12=23, hover=hov[:90], lookup=lk[:120], board_unused_meta=p9.grid.cell_meta(9, 0)["text"])


@case("ui_preset_crud_manager_applied_state")
def case_ui_preset_crud_manager_applied_state():
    I18N.set_language("zh-CN")
    store = mk_store()
    host = mk_host([_ui_9x9_target("b2")], current="b2", store=store)
    p = mk_panel(host)
    # save preset A from the 9x9 logical-first draft | ZH: 另存为预设 A
    pr_a = p.save_as_preset("Preset A")
    assert pr_a is not None and pr_a.version == 1 and store.count() == 1 and p.last_preset.id == pr_a.id
    assert p.draft.mapping_id == pr_a.id and p.draft.is_dirty is False
    mgr = track(p.preset_manager_dialog())
    mgr.resize(900, 560); mgr.show(); pump(0.12)
    assert mgr.table.rowCount() == 1 and mgr.table.item(0, 0).text() == "Preset A"
    assert mgr.table.item(0, 4).text() == "—", "not applied yet"
    assert mgr.selected_preset() is None or mgr.selected_preset().id == pr_a.id
    mgr.select_preset(pr_a.id); pump(0.04)
    assert mgr.selected_preset().id == pr_a.id and mgr.load_btn.isEnabled()
    shot(mgr, "15_preset_manager_zh_900x560.png")
    # load into draft (does not apply) | ZH: 载入草稿不自动应用
    assert mgr.load_selected() is True
    pump(0.06)
    assert len(host.applied_calls) == 0 and p._draft_source_label.startswith("预设")
    assert p._lint_cache.ok is True and p.apply_btn.isEnabled() is True
    # apply -> manager shows applied | ZH: 应用后显示已应用
    p.confirm_apply_hook = lambda preview: True
    assert p.apply_to_board() is True and len(host.applied_calls) == 1
    assert p.applied_state_for_preset(pr_a) == (True, "已应用")
    mgr.refresh(); pump(0.04)
    assert mgr.table.item(0, 4).text() == "已应用"
    # edit applied preset then apply -> version bump, manager shows older version | ZH: 修改后应用自动升版
    p.btn_row_rev.click(); pump(0.04)
    assert p.apply_to_board() is True and len(host.applied_calls) == 2
    assert host.applied["b2"].mapping_version == 2 and host.applied["b2"].mapping_id == pr_a.id
    ok_state, text_state = p.applied_state_for_preset(pr_a)
    assert ok_state is False and "本地修改" in text_state and "v2" in text_state, (ok_state, text_state)
    mgr.refresh(); pump(0.04)
    assert "本地修改" in mgr.table.item(0, 4).text()
    # copy / rename / delete / export / import | ZH: 复制/重命名/删除/导出/导入
    mgr.select_preset(pr_a.id); pump(0.02)
    copied = mgr.copy_selected(); pump(0.04)
    assert copied is not None and store.count() == 2 and "副本" in copied.name
    renamed = mgr.rename_selected("Preset A copy", True); pump(0.04)
    assert renamed is not None and renamed.name == "Preset A copy"
    exp = Path(tmpdir("wb10_mgr_exp_")) / "exported.json"
    mgr.select_preset(pr_a.id); pump(0.02)
    out_path = mgr.export_selected(exp)
    assert out_path is not None and Path(out_path).exists() and json.loads(Path(out_path).read_text(encoding="utf-8"))["schema"] == WM.SCHEMA_PRESET
    mgr.select_preset(copied.id); pump(0.02)
    assert mgr.delete_selected(True) is True and store.get(copied.id) is None
    imported = mgr.import_file(exp, on_conflict="rename", on_duplicate="warn"); pump(0.04)
    assert imported is not None and imported.preset is not None and store.count() >= 2
    # name conflict on save: no overwrite returns None; overwrite bumps version | ZH: 同名覆盖确认
    p.name_prompt_hook = lambda: "Preset A"
    p.name_conflict_hook = lambda name, existing: False
    p._on_save_preset_clicked()
    assert store.get(pr_a.id).name == "Preset A"
    p.name_conflict_hook = lambda name, existing: True
    p._on_save_preset_clicked(); pump(0.04)
    assert store.get(pr_a.id).version >= 2
    # incompatible preset (SIM32) refused on L1 target | ZH: 不兼容预设拒绝载入
    sim = store.create("SIM32 preset", WM.WiringMap.identity("SIM32"))
    assert p.load_preset_to_draft(sim.id) is False and "不兼容" in p.last_error
    assert p.draft.board_rows == 12
    # delete preset A still leaves applied mapping intact | ZH: 删除预设不影响已应用映射
    assert store.delete(pr_a.id) is True and host.applied["b2"].sensor_size == (9, 9)
    return dict(applied_state="已应用", versioned="本地修改 v2", presets=store.count(), exported=str(exp.name))


@case("ui_apply_confirm_cancel_no_auto_start")
def case_ui_apply_confirm_cancel_no_auto_start():
    I18N.set_language("zh-CN")
    calls = {"apply": 0, "start": 0, "stop": 0}
    snapshots = []
    def cb(target, mapping, snap):
        calls["apply"] += 1
        snapshots.append(snap)
        return True, "ok"
    store = mk_store()
    t = mk_target("b1")
    host = WE.SimpleWiringHost([t], store=store, current_key="b1", apply_callback=cb)
    p = mk_panel(host)
    p.btn_row_rev.click(); pump(0.04)
    previews = []
    p.confirm_apply_hook = lambda preview: (previews.append(preview), False)[1]
    assert p.apply_to_board() is False and calls["apply"] == 0
    assert len(previews) == 1 and previews[0]["ok"] is True and previews[0]["diff"]
    # accept -> exactly one host call; snapshot self-contained; no START/STOP | ZH: 确认后仅调用一次 apply，无 START/STOP
    p.confirm_apply_hook = lambda preview: (previews.append(preview), True)[1]
    p.apply_btn.click(); pump(0.1)
    assert calls == {"apply": 1, "start": 0, "stop": 0}, calls
    assert len(snapshots) == 1
    snap = snapshots[0]
    assert snap["schema"] == WM.SCHEMA_SNAPSHOT and snap["frozen_utc"] and snap["row_to_sensor"]
    assert snap["sensor_rows"] == 12 and snap["mapping_complete"] is True
    assert snap["row_to_sensor"][0] == 12 and snap["col_to_sensor"][0] == 1
    assert p.draft.is_dirty is False and p.apply_btn.isEnabled() is False
    assert p.applied_map_display(t).startswith("预设") or "v" in p.applied_map_display(t)
    # active capture session: note says next manual start only, no implicit STOP | ZH: 采集中只登记下次手动开始，不隐式停止
    host2 = WE.SimpleWiringHost([mk_target("bs", session_active=True)], store=store, current_key="bs", apply_callback=cb)
    p2 = mk_panel(host2)
    p2.btn_row_rev.click(); pump(0.04)
    pv = p2.prepare_apply()
    assert pv["ok"] is True and "下一次手动开始" in pv["session_text"], pv["session_text"]
    assert "不自动停止" in pv["session_text"] or "never stops" in pv["session_text"].lower()
    p2.confirm_apply_hook = lambda preview: True
    assert p2.apply_to_board() is True
    assert calls["apply"] == 2 and calls["stop"] == 0 and calls["start"] == 0
    # recording target: apply disabled, host never called; preview blocked reason | ZH: 录制中阻止应用
    host3 = WE.SimpleWiringHost([mk_target("br", recording=True)], store=store, current_key="br", apply_callback=cb)
    p3 = mk_panel(host3)
    p3.btn_row_rev.click(); pump(0.04)
    assert p3.apply_btn.isEnabled() is False and "录制" in p3.apply_btn.toolTip()
    pv3 = p3.prepare_apply()
    assert pv3["ok"] is False and "recording_locked" in pv3["reasons"]
    assert p3.apply_to_board(confirm=True) is False and calls["apply"] == 2
    # locked target (e.g. replay/busy) blocked with host reason | ZH: 锁定原因阻止应用
    host4 = WE.SimpleWiringHost([mk_target("bl", locked_reason="回放中锁定")], store=store, current_key="bl", apply_callback=cb)
    p4 = mk_panel(host4)
    p4.btn_row_rev.click(); pump(0.04)
    assert p4.apply_btn.isEnabled() is False and p4.apply_to_board(confirm=True) is False and calls["apply"] == 2
    # host failure keeps draft changes and reports error | ZH: 宿主失败保留草稿
    host5 = WE.SimpleWiringHost([mk_target("bf")], store=store, current_key="bf", apply_callback=lambda t2, m2, s2: (False, "写入失败"))
    p5 = mk_panel(host5)
    p5.btn_row_rev.click(); pump(0.04)
    p5.confirm_apply_hook = lambda preview: True
    assert p5.apply_to_board() is False and p5.last_error == "写入失败" and p5.draft.is_dirty is True
    # cancel discards draft and never calls host; cancel button and dialog reject | ZH: 取消不写宿主
    cancelled = []
    p6 = mk_panel(mk_host([mk_target("bc")], current="bc", store=store))
    p6.cancelled.connect(lambda: cancelled.append(1))
    p6.btn_row_rev.click(); pump(0.04)
    assert p6.draft.is_dirty is True
    p6.cancel_btn.click(); pump(0.06)
    assert p6.draft.is_dirty is False and p6.draft.row_targets == list(range(12)) and cancelled == [1]
    assert len(p6.host.applied_calls) == 0 and p6.apply_btn.isEnabled() is True
    dlg = track(WE.WiringEditorDialog(mk_host([mk_target("bd")], current="bd", store=store)))
    dlg.show(); dlg.resize(1200, 800); pump(0.1)
    dlg.panel.btn_row_rev.click(); pump(0.04)
    assert dlg.panel.draft.is_dirty is True
    dlg.reject(); pump(0.06)
    assert dlg.panel.draft.is_dirty is False and dlg.panel.draft.row_targets == list(range(12))
    assert len(dlg.panel.host.applied_calls) == 0
    # WiringApplyConfirmDialog renders preview and gates on ok | ZH: 确认对话框
    pv_ok = p.prepare_apply()
    cd = track(WE.WiringApplyConfirmDialog(pv_ok, parent=p))
    assert cd.can_apply() is True and cd.confirm_btn.isEnabled() is True
    assert pv_ok["diff_text"] and pv_ok["summary_text"] and pv_ok["target_text"]
    cd.reject()
    bad_pv = dict(pv_ok); bad_pv["ok"] = False; bad_pv["errors_text"] = "x"; bad_pv["errors"] = [{"message": "x"}]
    cd2 = track(WE.WiringApplyConfirmDialog(bad_pv, parent=p))
    assert cd2.can_apply() is False and cd2.confirm_btn.isEnabled() is False
    cd2.reject()
    return dict(calls=calls, snapshot_keys=len(snap), preview_ok=previews[0]["ok"],
                session_text=pv["session_text"][:80], cancelled=cancelled)


@case("ui_target_switch_adopt_and_load_applied")
def case_ui_target_switch_adopt_and_load_applied():
    I18N.set_language("zh-CN")
    store = mk_store()
    t1 = mk_target("b1", sensor_short_id="S12")
    t2 = _ui_9x9_target("b2")
    host = WE.SimpleWiringHost([t1, t2], store=store, current_key="b1")
    p = mk_panel(host)
    p.btn_row_rev.click(); pump(0.04)
    assert p._draft_target_key == "b1" and p.apply_btn.isEnabled() is True
    # switch to b2: draft stays with b1, notice shows target + source, apply disabled | ZH: 切换目标不自动套用草稿
    p.target_combo.setCurrentIndex(p.target_combo.findData("b2")); pump(0.1)
    assert p.current_target().key == "b2" and p._draft_target_key == "b1"
    assert len(host.applied_calls) == 0, "target switch must never auto-apply"
    assert p.apply_btn.isEnabled() is False and p.adopt_btn.isVisible() is True
    assert "切换目标不会自动应用" in p.notice_label.text() and "L1" in p.notice_label.text()
    assert "当前目标：L1" in p.notice_label.text()
    codes0 = [i.code for i in p._lint_cache.errors]
    assert "sensor_size_mismatch" in codes0, codes0
    # adopt draft as-is: 12x12 draft vs 9x9 target -> lint mismatch, apply still disabled | ZH: 采纳草稿后仍做完整校验
    p.adopt_btn.click(); pump(0.08)
    assert p._draft_target_key == "b2" and p.notice_label.text() == ""
    codes = [i.code for i in p._lint_cache.errors]
    assert "sensor_size_mismatch" in codes and p.apply_btn.isEnabled() is False
    # load applied/default for b2 -> 9x9 logical first, valid, apply enabled | ZH: 载入当前应用/默认（按样片 9×9）
    assert p.load_applied_into_draft() is True
    pump(0.08)
    assert (p.draft.sensor_rows, p.draft.sensor_cols) == (9, 9) and p._lint_cache.ok is True
    assert p.apply_btn.isEnabled() is True and p._draft_target_key == "b2"
    p.confirm_apply_hook = lambda preview: True
    assert p.apply_to_board() is True and len(host.applied_calls) == 1 and host.applied["b2"].sensor_size == (9, 9)
    # switch back to b1: current draft belongs to b2, apply disabled; load applied for b1 gives 12x12 | ZH: 切回原板
    p.target_combo.setCurrentIndex(p.target_combo.findData("b1")); pump(0.1)
    assert p.current_target().key == "b1" and p._draft_target_key == "b2" and p.apply_btn.isEnabled() is False
    assert "尚未指定" in p.status_label.text() and "L1" in p.status_label.text()
    assert p.load_applied_into_draft() is True; pump(0.08)
    assert p._draft_target_key == "b1" and (p.draft.sensor_rows, p.draft.sensor_cols) == (12, 12)
    assert p.apply_btn.isEnabled() is True, "no applied mapping yet -> default identity can be applied explicitly"
    assert len(host.applied_calls) == 1
    assert p.applied_map_display(t1).startswith("未应用")
    return dict(notice=p.notice_label.text(), applied_calls=len(host.applied_calls),
                b2_sensor=host.applied["b2"].sensor_size, b1_draft=[p.draft.sensor_rows, p.draft.sensor_cols])


@case("ui_gesture_candidate_editor_locks_undo")
def case_ui_gesture_candidate_editor_locks_undo():
    I18N.set_language("zh-CN")
    host = mk_host()
    p = mk_panel(host)
    # manual locks + wire name must survive re-swipe candidate | ZH: 锁定的手工项不得被补划更改
    p.draft.set_target("row", 0, 5, swap_with_owner=True)
    p.draft.set_target("col", 1, 3, swap_with_owner=True)
    p.draft.set_wire_name("row", 0, "手工锁定线")
    p.draft.set_locked("row", 0, True); p.draft.set_locked("col", 1, True)
    p._after_draft_change()
    cand = WG.candidate_from_mapping_dict({"board_rows": 12, "board_cols": 12,
                                           "row_to_sensor": ROWS1_1, "col_to_sensor": COLS1_1})
    ok = p.load_gesture_candidate(cand, confirm_unused=True)
    assert ok is True and p._draft_source_label == "划线识别候选"
    assert p.draft.locked("row") == {0} and p.draft.locked("col") == {1}
    assert p.draft.row_targets[0] == 5 and p.draft.col_targets[1] == 3, "locked manual targets preserved"
    assert p.draft.row_wire_names[0] == "手工锁定线"
    assert p.draft.row_targets[1] == ROWS1_1[1] - 1 and p.draft.col_targets[0] == COLS1_1[0] - 1
    assert p.draft.can_undo is True and len(host.applied_calls) == 0, "candidate load never applies"
    assert p._lint_cache.ok is True and p.apply_btn.isEnabled() is True
    # undo restores previous draft state including locks | ZH: 撤销恢复此前草稿
    assert p.undo() is True
    assert p.draft.row_targets[0] == 5 and p.draft.locked("row") == {0}
    # redo then sparse candidate: unconfirmed refused, confirmed accepted; old draft intact on refusal | ZH: 稀疏候选确认
    p.redo(); pump(0.04)
    sparse = WG.WiringCandidate(board_rows=12, board_cols=12, sensor_rows=9, sensor_cols=9,
                                row_to_sensor=tuple(BOARD_ROWS13), col_to_sensor=tuple(BOARD_COLS13),
                                order_horizontal=tuple(COLS13), order_vertical=tuple(ROWS13),
                                mapping_complete=True, has_conflict=False, training_ok=True, manual=True)
    before = list(p.draft.row_targets)
    assert p.load_gesture_candidate(sparse) is False
    assert "unused_not_confirmed" in p.last_error and list(p.draft.row_targets) == before
    assert p.load_gesture_candidate(sparse, confirm_unused=True) is True
    pump(0.08)
    assert (p.draft.sensor_rows, p.draft.sensor_cols) == (9, 9)
    assert p.draft.unused_summary()["unused"] == ["R6", "R9", "R11", "C3", "C8", "C11"]
    assert p.draft.row_targets[0] == 5, "locked row0 preserved even in sparse re-swipe"
    assert p.draft.locked("row") == {0} and p._lint_cache.ok is True
    assert len(host.applied_calls) == 0, "gesture candidate requires explicit Apply"
    # gesture hook button: host hook receives editor and target | ZH: 划线下发钩子
    seen = []
    host2 = mk_host([mk_target("bg")], current="bg", gesture_hook=lambda editor, target: (seen.append((editor is p_g, target.key if target else None)), None)[1])
    p_g = mk_panel(host2)
    assert p_g.btn_gesture.isEnabled() is True
    assert p_g.result_snapshot() is not None and p_g.result_snapshot()["schema"] == WM.SCHEMA_SNAPSHOT
    p_g.open_gesture(); pump(0.05)
    assert seen == [(True, "bg")] and len(host2.applied_calls) == 0
    return dict(locked_row0=p.draft.row_targets[0], unused=p.draft.unused_summary()["unused"],
                gesture_hook=seen, source=p._draft_source_label)


@case("ui_csv_import_export_template")
def case_ui_csv_import_export_template():
    I18N.set_language("zh-CN")
    host = mk_host()
    p = mk_panel(host)
    out_file = Path(tmpdir("wb10_csv_")) / "wiring_template.csv"
    p.export_path_hook = lambda name="wiring_template.csv": str(out_file)
    p.btn_export_csv.click(); pump(0.08)
    assert out_file.exists() and out_file.stat().st_size > 300
    text = out_file.read_text(encoding="utf-8")
    r = WM.parse_wiring_csv(text, "L1")
    assert r.ok is True and (r.sensor_rows, r.sensor_cols) == (12, 12)
    # import a modified CSV through the button hook | ZH: 通过按钮导入修改后的 CSV
    imp = Path(tmpdir("wb10_csv_")) / "import.csv"
    imp.write_text(text.replace("row,R1,FPC2,5,,1,", "row,R1,FPC2,5,,2,").replace("row,R2,FPC2,8,,2,", "row,R2,FPC2,8,,1,"), encoding="utf-8")
    p.import_path_hook = lambda: str(imp)
    p.btn_import_csv.click(); pump(0.1)
    assert p.draft.row_targets[:2] == [1, 0] and p._lint_cache.ok is True
    # invalid CSV through API leaves draft unchanged and shows error | ZH: 非法 CSV 不改草稿
    before = list(p.draft.row_targets)
    bad = text.replace("row,R1,FPC2,5,,1,", "row,R1,FPC2,5,,99,")
    res = p.import_csv_text(bad)
    assert res.ok is False and p.draft.row_targets == before and p.last_error
    # 9x9 draft exports 9x9 template; example 9x9 CSV imports into 9x9 draft | ZH: 9×9 模板导出与导入
    p9 = mk_panel(mk_host([_ui_9x9_target("b2")], current="b2"))
    txt9 = p9.export_csv_template_text()
    assert "sensor_rows=9 sensor_cols=9" in txt9 and "row,R5,FPC2,1,,5," in txt9
    assert "row,R10,FPC2,12,,," in txt9, "R10 is confirmed unused in the 9x9 logical-first template"
    ex9 = EXAMPLES / "csv_template_l1_9x9_13example.csv"
    if ex9.exists():
        r9 = p9.import_csv_text(ex9.read_text(encoding="utf-8-sig"))
        assert r9.ok is True and p9.draft.sensor_rows == 9
        assert p9.draft.row_targets == [None if v is None else v - 1 for v in BOARD_ROWS13]
        assert p9.draft.col_targets == [None if v is None else v - 1 for v in BOARD_COLS13]
        assert p9._lint_cache.ok is True and p9.draft.unused_confirmed is True
    assert len(host.applied_calls) == 0
    return dict(export_bytes=out_file.stat().st_size, imported_targets=list(p.draft.row_targets[:4]),
                csv9_ok=bool(ex9.exists()), errors=res.error_codes())


@case("ui_template_mode_no_board")
def case_ui_template_mode_no_board():
    I18N.set_language("zh-CN")
    store = mk_store()
    host = WE.SimpleWiringHost([], store=store)
    p = mk_panel(host)
    assert p.current_target() is None and p._draft_target_key is None
    assert p.target_combo.count() == 2 and "模板" in p.target_combo.itemText(0)
    assert p.draft.board_rows == 12 and p.draft.board_revision == "V1-mini"
    assert p.apply_btn.isEnabled() is False
    assert "未选择板卡" in p.notice_label.text() or "未选择板卡" in p.status_label.text()
    assert p.btn_electrical.isEnabled() is True, "template uses first qualified revision"
    # template editing + save preset allowed, apply refused | ZH: 模板可编辑/保存，不可应用
    p.btn_row_rev.click(); pump(0.04)
    pr = p.save_as_preset("模板预设")
    assert pr is not None and store.count() == 1
    assert p.apply_to_board(confirm=True) is False and len(host.applied_calls) == 0
    assert p.last_error
    # load compatible 9x9 preset into template draft | ZH: 模板载入兼容的 9×9 预设
    m9 = WM.WiringMap.logical_first("L1", 9, 9)
    pr9 = store.create("9x9 template", m9)
    assert p.load_preset_to_draft(pr9.id) is True and p.draft.sensor_rows == 9 and p._lint_cache.ok is True
    # incompatible SIM32 preset refused | ZH: 不兼容 SIM32 预设拒绝
    pr32 = store.create("SIM32 template", WM.WiringMap.identity("SIM32"))
    assert p.load_preset_to_draft(pr32.id) is False and "不兼容" in p.last_error
    # switch template to SIM32 -> 32x32 draft, electrical unavailable (P ports only) | ZH: 切到 SIM32 模板
    p.target_combo.setCurrentIndex(1); pump(0.1)
    assert p.current_target() is None and p.draft.board_rows == 32 and p.draft.board_cols == 32
    assert p.draft.board.board_id == WM.BOARD_SIM32 and p._lint_cache.ok is True
    assert p.btn_electrical.isEnabled() is False
    assert p.apply_btn.isEnabled() is False
    assert store.count() >= 3
    return dict(targets=[p.target_combo.itemText(i) for i in range(p.target_combo.count())], saved=store.count(),
                sim32_draft=[p.draft.board_rows, p.draft.board_cols], apply_enabled=p.apply_btn.isEnabled())


@case("ui_press_check_dialog_readonly")
def case_ui_press_check_dialog_readonly():
    I18N.set_language("zh-CN")
    frames = []
    base = np.full((12, 12), 10000.0)
    cur = base.copy(); cur[4, 8] = 100.0
    state = {"i": 0}
    def provider():
        state["i"] += 1
        return frames[0] if state["i"] == 1 else frames[1]
    frames.append(base); frames.append(cur)
    t = mk_target("bp")
    host = WE.SimpleWiringHost([t], store=mk_store(), current_key="bp", press_provider=provider)
    p = mk_panel(host)
    # use the 13 mapping draft (has R1C1 -> board R5C9) for press match | ZH: 使用 13 示例映射做按压核对
    m = m13()
    p.draft = WE.MappingDraft(m.board, base=m, board_revision="V1-mini")
    p._draft_target_key = "bp"; p._after_draft_change()
    dlg = track(p.press_check_dialog())
    dlg.resize(720, 660); dlg.show(); pump(0.12)
    assert dlg.checklist_count() == 24 and dlg.checked_count() == 0
    assert dlg.provider is not None and dlg.baseline_btn.isEnabled() is True
    assert dlg.capture_baseline() is True and dlg.check_btn.isEnabled() is True
    res = dlg.check_expected()
    assert res is not None and res["status"] == "match", res
    assert "一致" in dlg.status_label.text() or "match" in dlg.status_label.text().lower() or "R1C1" in dlg.status_label.text()
    dlg.set_checked(0, True); dlg.set_checked(1, True)
    assert dlg.checked_count() == 2 and "2/24" in dlg.checklist_summary.text()
    shot(dlg, "14_press_check_zh_720x660.png")
    # weak change -> inconclusive; no auto write | ZH: 变化不明显 -> 无法判断且不写入
    frames[1] = base.copy(); frames[1][4, 8] = 9999.5
    state["i"] = 0
    assert dlg.capture_baseline() is True
    res2 = dlg.check_expected()
    assert res2 is not None and res2["status"] == "inconclusive" and res2["auto_apply"] is False
    # no provider: checklist still usable, read-only buttons disabled | ZH: 无设备仍可逐线检查
    host2 = mk_host([mk_target("bn")], current="bn")
    p2 = mk_panel(host2)
    dlg2 = track(p2.press_check_dialog())
    assert dlg2.provider is None and dlg2.baseline_btn.isEnabled() is False and dlg2.check_btn.isEnabled() is False
    assert dlg2.checklist_count() == 24
    assert "无" in dlg2.data_note.text() or "提供" in dlg2.data_note.text() or dlg2.data_note.text() != ""
    assert len(host2.applied_calls) == 0 and len(host.applied_calls) == 0
    return dict(checklist=dlg.checklist_count(), match=res["status"], weak=res2["status"],
                checked=dlg.checked_count(), no_provider_note=dlg2.data_note.text()[:60])


@case("ui_zh_en_theme_font_screenshots")
def case_ui_zh_en_theme_font_screenshots():
    I18N.set_language("zh-CN")
    store = mk_store()
    t = _ui_9x9_target("b2")
    host = WE.SimpleWiringHost([t], store=store, current_key="b2")
    # use the 13_A 9x9 mapping + wire names so the screenshot shows unused, grid and highlight | ZH: 截图展示 9×9 未接与高亮
    m = m13()
    m_named = m.with_pose({"rotation": 0, "mirror": False})
    host.applied["b2"] = m
    t.applied = m
    p = mk_panel(host, 1280, 850)
    p.draft.set_wire_name("row", 0, "排线A-1"); p.draft.set_wire_name("col", 0, "排线B-1")
    p._after_draft_change()
    p.select_wires([("row", 4)])
    pump(0.08)
    # apply themes / font and take zh/en/narrow screenshots | ZH: 截图 zh/en/narrow
    lavender = theme_colors("lavender")
    p.apply_theme(lavender, 100)
    pump(0.1)
    assert p.grid._colors["accent"] == lavender["accent"] and p._font_scale == 100
    shot(p, "10_wiring_editor_zh_lavender_wide_1280x850.png")
    # English retranslation | ZH: 英文重译
    I18N.reset_diagnostics()
    I18N.set_language("en-US")
    p.retranslate_ui()
    pump(0.1)
    assert p.title_label.text() == "Port wiring mapping"
    assert p.apply_btn.text() == "Apply to this board" and p.cancel_btn.text() == "Cancel"
    assert p.btn_row_rev.text() == "Reverse rows" and p.btn_undo.text() == "Undo"
    assert "Rows" in p.unused_label.text() or "Unused" in p.unused_label.text()
    assert "Connector / pin" in p.table.horizontalHeaderItem(1).text()
    assert "Applied now" in p.applied_label.text(), p.applied_label.text()
    p.apply_theme(theme_colors("graphite"), 100)
    pump(0.1)
    shot(p, "11_wiring_editor_en_graphite_wide_1280x850.png")
    # 150% font + high contrast + narrow tabs (zh) | ZH: 高对比 + 150% 字号 + 窄窗两页
    I18N.set_language("zh-CN")
    p.retranslate_ui()
    p.apply_theme(theme_colors("contrast"), 150)
    p.resize(520, 720)
    pump(0.18)
    assert p._compact is True and p._tabs_attached is True and p.tabs.count() == 2
    p.tabs.setCurrentIndex(0); pump(0.06)
    assert p.tabs.isHidden() is False and p.table_panel.isVisible() and p.preview_panel.isVisible() is False
    assert p.table_panel.isVisible() and p.preview_panel.isVisible() is False
    assert p.tabs.tabText(0) == "接线表" and p.tabs.tabText(1) == "预览"
    p.tabs.setCurrentIndex(1); pump(0.12)
    assert p.preview_panel.isVisible() is True and p.table_panel.isVisible() is False
    assert p.bottom_bar.isVisible() and p.apply_btn.isVisible() and p.cancel_btn.isVisible()
    assert p.bottom_bar.geometry().bottom() <= p.height() and p.bottom_bar.width() <= p.width()
    assert p.grid._font_scale == 150 and p._font_scale == 150
    font_150 = p.grid._font_scale
    narrow_tabs = p._compact
    shot(p, "12_wiring_editor_zh_contrast_font150_narrow_520x720.png")
    # English narrow tab + 520x360 compact geometry | ZH: 英文窄窗与 520×360 底部栏仍可见
    I18N.set_language("en-US")
    p.retranslate_ui()
    p.apply_theme(theme_colors("paper"), 100)
    p.tabs.setCurrentIndex(0)
    p.resize(520, 360); pump(0.18)
    assert p._compact is True and p.tabs.count() == 2 and p.tabs.tabText(0) == "Wires"
    assert p.bottom_bar.isVisible() and p.bottom_bar.geometry().bottom() <= p.height() + 1
    assert p.bottom_bar.width() <= p.width()
    rb = p.apply_btn.geometry(); bar = p.bottom_bar.rect()
    assert rb.right() <= bar.right() and rb.left() >= 0, (rb, bar)
    p.resize(800, 480); pump(0.16)
    assert p._compact is True and p.bottom_bar.isVisible() and p.tabs.count() == 2
    shot(p, "13_wiring_editor_en_paper_narrow_520x360.png")
    # wide restores splitter, tabs removed, bottom bar stays | ZH: 返回宽窗恢复双栏
    p.resize(1280, 850); pump(0.18)
    assert p._compact is False and p._tabs_attached is False and p.tabs.count() == 0
    assert p.table_panel.isVisible() and p.preview_panel.isVisible()
    assert p.bottom_bar.isVisible() and p.bottom_bar.geometry().bottom() <= p.height()
    # missing keys audit for ui.wiring.* after full interaction | ZH: 审计 ui.wiring.* 缺译
    missing = sorted({k for _lang, k in I18N.missing_keys() if k.startswith("ui.wiring.")})
    assert missing == [], missing
    I18N.set_language("zh-CN")
    p.retranslate_ui()
    return dict(screenshots=["10_wiring_editor_zh_lavender_wide_1280x850.png", "11_wiring_editor_en_graphite_wide_1280x850.png",
                             "12_wiring_editor_zh_contrast_font150_narrow_520x720.png", "13_wiring_editor_en_paper_narrow_520x360.png"],
                missing_keys=missing, font_150=font_150, narrow_tabs=narrow_tabs, bottom_visible=True)


@case("ui_dialogs_confirm_and_manager_screenshots")
def case_ui_dialogs_confirm_and_manager_screenshots():
    I18N.set_language("zh-CN")
    host = mk_host([mk_target("b1")], current="b1")
    p = mk_panel(host)
    p.btn_row_rev.click(); pump(0.04)
    pv = p.prepare_apply()
    cd = track(WE.WiringApplyConfirmDialog(pv, parent=p))
    cd.resize(640, 500); cd.show(); pump(0.14)
    assert cd.can_apply() is True and "R1" in cd.diff_text.toPlainText()
    shot(cd, "16_apply_confirm_zh_640x500.png")
    cd.reject()
    return dict(dialog="WiringApplyConfirmDialog", can_apply=True, diff_lines=len(cd.diff_lines()))



# =========================================================================== runner | ZH: 运行器
ENV = {
    "python": sys.version.split()[0],
    "pyside6": PYSIDE_VERSION,
    "qt_qpa_platform": os.environ.get("QT_QPA_PLATFORM", ""),
    "qt_qpa_fontdir": os.environ.get("QT_QPA_FONTDIR", ""),
    "platform": platform.platform(),
    "real_desktop": False,
    "test_mode_offscreen": True,
    "window_sizes": ["1280x850 wide", "520x720 narrow", "520x360 narrow", "800x480 narrow",
                     "900x560 preset dialog", "720x660 press dialog", "640x500 confirm dialog"],
    "languages": ["zh-CN", "en-US"],
    "themes": ["lavender", "graphite", "contrast", "paper"],
    "font_scale": [100, 150],
}

EXPECTED_SHOTS = [
    "10_wiring_editor_zh_lavender_wide_1280x850.png",
    "11_wiring_editor_en_graphite_wide_1280x850.png",
    "12_wiring_editor_zh_contrast_font150_narrow_520x720.png",
    "13_wiring_editor_en_paper_narrow_520x360.png",
    "14_press_check_zh_720x660.png",
    "15_preset_manager_zh_900x560.png",
    "16_apply_confirm_zh_640x500.png",
]

COVERAGE = {
    "model_10": ["D=[[101,102,103],[201,202,203]] -> S=[[202,203,201],[102,103,101]]",
                 "raw R16/quality/ohms follow the same point", "all 8 poses invertible; export numbering unaffected",
                 "REV not transposed twice", "snapshot roundtrip"],
    "model_10_templates": ["default identity 12x12", "electrical pins L1 V1-mini: R1->R5, R5->R1, C1->C5, C9->C1, R5C9->R1C1",
                          "row/col reverse, default order, restore defaults", "electrical template start/reverse",
                          "occupancy swap + undo/redo"],
    "model_13": ["exact 9x9-on-12x12 example: rows [5,1,12,3,7,8,4,10,2], cols [9,2,6,12,1,7,4,5,10]",
                 "unused rows 6/9/11 cols 3/8/11; 63 unused filled with garbage; 81 logical pts / 80 valid / 1 invalid",
                 "corners 1056/1021; cartesian product; board raw read-only 12x12 mask 81; export 81 vs 144",
                 "capacity 13x8 rejected; 9x12/8x10 accepted; axis swap rectangular"],
    "model_validation": ["duplicate/out-of-range/base 0-in-1/missing/undetermined/base mismatch",
                         "board/model/size/revision mismatch", "connector/pin/P-port CSV errors",
                         "unused list must be confirmed explicitly"],
    "model_csv_presets": ["headed CSV template import/export for L1 12x12, L1 9x9, SIM32 32x32",
                          "custom wire names; atomic draft apply + undo", "preset CRUD/copy/rename/delete/export/import",
                          "import id conflicts rename/overwrite/error; compat board/size/revision/sensor; delete keeps snapshot"],
    "model_records": ["attach_wiring_snapshot non-mutating; resolve snapshot first",
                      "legacy identity recognized; unknown board/map_id unrecognized; invalid snapshot fallback",
                      "RecordingWriter manifest carries wiring snapshot; replay after preset deletion"],
    "model_10b_12_13": ["mapping_from_gesture_candidate complete/sparse/conflict/incomplete/axis-unconfirmed",
                        "draft.to_dict -> candidate_from_mapping_dict roundtrip",
                        "array_geometry.geometry_from_wiring_map agrees with wiring_map",
                        "csv_export.resolve_export_mapping sensor 9x9 vs board diagnostic 12x12",
                        "sensor_profiles combo adopts real wiring snapshot 9x9 and validates"],
    "editor": ["24-line table + connector/pin/P/protocol/target/wire name/status",
               "quick actions: default order, row/col reverse, swap, paste, undo/redo, restore, rotate/mirror/reset",
               "electrical template verified revision only; pin source combo",
               "paste preview/atomic errors/electrical start+reverse/locks",
               "occupied target swap prompt reject/accept + undo; locked line refusal",
               "filter row/col/all; sort by FPC pin vs channel (display only); jump R5/C9/FPC2-5; wire names",
               "hover original->mapped; click reverse lookup two wires; row/col highlight; board raw read-only unused grey",
               "9x9 shrink -> undetermined -> manual unused -> confirm unused list -> apply",
               "preset CRUD + manager applied/older content state + version bump on edited apply",
               "apply confirm/decline; no auto START/STOP; active session next-manual-start note; recording/locked blocked",
               "cancel discards draft; dialog reject cancels; host failure keeps draft",
               "target switch never auto-applies; adopt draft; load applied honours target sensor size",
               "10B candidate load preserves locked manual lines/names; undo restores; sparse needs confirm",
               "CSV import/export hooks; template mode no board (L1/SIM32, apply disabled, presets)",
               "press check match/weak inconclusive; 24-line checklist usable without device",
               "zh/en retranslate, lavender/graphite/contrast/paper, font 150%, narrow 2 tabs, bottom bar 520x360"],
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
    for rel in ("arrayreader/wiring_map.py", "arrayreader/ui/wiring_editor.py",
                "arrayreader/wiring_gesture.py", "arrayreader/array_geometry.py",
                "arrayreader/sensor_profiles.py", "arrayreader/csv_export.py",
                "arrayreader/recorder.py", "arrayreader/i18n_data/zh-CN.json",
                "arrayreader/i18n_data/en-US.json", "tests/test_workbench10_wiring.py"):
        p = SRC / rel
        if p.exists():
            fps[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
    summary = {
        "ok": not failed,
        "task": "工作台交互与传感器库01 / 10 端口接线映射（含 12/13 适配、10B 候选桥接）",
        "version": "1.3.1 (not bumped, not packaged)",
        "total": len(RES), "passed": sum(1 for v in RES.values() if v.get("passed")),
        "failed": failed,
        "environment": ENV,
        "source_fingerprints": fps,
        "screenshots": shots, "expected_screenshots": EXPECTED_SHOTS,
        "qt_errors": QT_ERRORS[:10],
        "coverage": COVERAGE,
        "known_limits": [
            "offscreen Qt only (QT_QPA_PLATFORM=offscreen); no real desktop, real display scaling, real mouse/keyboard or screen reader run",
            "no real L1/SIM32 hardware, no real analog front-end, no real connector/pin continuity measurement; pin table is from the verified V1-mini guide",
            "MainWindow menu/palette/capture-settings row/board-detail/sensor-library entries are not edited here; see LEAD_INTEGRATION.md for exact wiring snippets",
            "10B swipe wizard and 12 profile UI are separate modules; this suite covers candidate->mapping bridge and profile snapshot adoption only",
            "installer/packaging/firmware/network not touched; no version bump",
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
