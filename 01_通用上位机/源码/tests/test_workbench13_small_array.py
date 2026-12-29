"""ZH: 工作台交互与传感器库01 · 13 大板接小阵列：几何适配/校验/快照、未接/坏点/裁剪区分、精确 9x9 验收例、
轴交换/容量/重复/未确定/角色变化、只读板端诊断 UI、CSV/趋势/选点/热图坐标一致与 306 B 原始帧证据。

EN: Workbench interaction and sensor library 01 · 13 large board driving small arrays: geometry adapter/validation/snapshot,
unused vs bad vs crop semantics, exact 9x9 acceptance example, axis swap/capacity/duplicates/undetermined/role changes,
read-only board diagnostic UI, CSV/trend/selection/heatmap coordinate consistency and 306 B raw-frame evidence.
"""
from __future__ import annotations

import csv
import json
import math
import os
import random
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
OUT = ROOT / "08_验证" / "待复验" / "工作台交互与传感器库01" / "13_小阵列适配"
SHOTS = OUT / "screenshots"
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(HERE))

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QVBoxLayout, QWidget

from arrayreader import array_geometry as G
from arrayreader import csv_export as CSV
from arrayreader import protocol as P
from arrayreader import r16
from arrayreader import recorder as REC
from arrayreader import simulator as S
from arrayreader.engine import Engine
from arrayreader.i18n import current_language, set_language, tr as _tr
from arrayreader.ui import theme as TH
from arrayreader.ui.board_raw_dialog import (BoardRawDiagnosticWidget, BoardRawDialog, BoardRawMatrixWidget,
                                               COLORMAP, open_board_raw_dialog)

APP = QApplication.instance() or QApplication([])
try:
    APP.setStyle("Fusion")
except Exception:
    pass

RES = {}
EX_ROWS = [5, 1, 12, 3, 7, 8, 4, 10, 2]
EX_COLS = [9, 2, 6, 12, 1, 7, 4, 5, 10]


def pump(sec=0.06):
    """ZH: 处理 Qt 事件若干秒（离屏）。 EN: Process Qt events for a short period (offscreen)."""
    end = time.perf_counter() + float(sec)
    while time.perf_counter() < end:
        APP.processEvents()
        time.sleep(0.002)
    APP.processEvents()


def note(name, fn):
    """ZH: 运行一个测试用例并记录结果。 EN: Run one test case and record its result."""
    t0 = time.perf_counter()
    try:
        detail = fn() or {}
        RES[name] = {"passed": True, "seconds": round(time.perf_counter() - t0, 3), "detail": detail}
        print("PASS", name, RES[name]["seconds"], flush=True)
    except Exception as exc:
        RES[name] = {"passed": False, "seconds": round(time.perf_counter() - t0, 3),
                     "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()[-6000:]}
        print("FAIL", name, RES[name]["error"], flush=True)


def example_geo() -> G.ArrayGeometry:
    """ZH: 需求 13_A 的精确验收例：按传感器顺序的板端行/列 [5,1,12,3,7,8,4,10,2] 与 [9,2,6,12,1,7,4,5,10]。 EN: Exact acceptance example from 13_A: sensor-order board rows/cols [5,1,12,3,7,8,4,10,2] and [9,2,6,12,1,7,4,5,10]."""
    return G.validate_geometry_spec(G.build_sensor_order_spec(12, 12, EX_ROWS, EX_COLS, name="acceptance_example"))


def example_codes(unused_mode="mixed", invalid_at=(4, 4)) -> np.ndarray:
    """ZH: 生成验收用原始码矩阵 D[r0,c0]=1000+12*r0+c0；63 个未用位置按模式填垃圾值，81 个已用位置内再留一个无效点。 EN: Build the acceptance raw code matrix D[r0,c0]=1000+12*r0+c0; fill the 63 unused cells with garbage per mode and one invalid point inside the 81 used cells."""
    geo = example_geo()
    D = np.array([[1000 + 12 * r + c for c in range(12)] for r in range(12)], dtype=np.uint16)
    cycle = [0, 150, 4000, r16.SATURATED, r16.OVER_RANGE, r16.INVALID]
    for idx, (br, bc) in enumerate(geo.unused_cells()):
        if unused_mode == "mixed":
            D[br - 1, bc - 1] = cycle[idx % len(cycle)]
        elif unused_mode == "invalid":
            D[br - 1, bc - 1] = r16.INVALID
        elif unused_mode == "valid":
            D[br - 1, bc - 1] = 900 + idx
        elif unused_mode == "over":
            D[br - 1, bc - 1] = r16.OVER_RANGE
        elif unused_mode == "base":
            D[br - 1, bc - 1] = 1000 + 12 * (br - 1) + (bc - 1)
    if invalid_at is not None:
        br, bc = geo.sensor_to_board(invalid_at[0] + 1, invalid_at[1] + 1)
        D[br - 1, bc - 1] = r16.INVALID
    return D


def expect_geometry_error(spec, code, **kwargs):
    """ZH: 断言规格被拒绝且主错误码为 code（返回异常以便检查 issues）。 EN: Assert the spec is rejected with primary code; return the exception for issue inspection."""
    try:
        G.validate_geometry_spec(spec, **kwargs)
    except G.GeometryError as exc:
        assert exc.code == code, (exc.code, code, exc.issues)
        assert exc.issues, "error must carry issues"
        return exc
    raise AssertionError(f"expected GeometryError {code} but validation passed")


def fake_info(*, rows=12, cols=12, model=1, map_id=1, bidir=None, uid_hex="A1" * 12,
              hw_revision="V1-mini", role=1):
    """ZH: 轻量 INFO 替身（只含校验使用的字段）。 EN: Lightweight INFO stand-in (only fields used by validation)."""
    return SimpleNamespace(rows=rows, cols=cols, model=model, map_id=map_id, bidir=bidir,
                           uid_hex=uid_hex, uid=bytes.fromhex(uid_hex), hw_revision=hw_revision, role=role)


def loop_engine(e, cond, timeout=6.0):
    """ZH: 手动推进引擎 tick 直到条件成立。 EN: Advance engine ticks manually until the condition holds."""
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        e.tick()
        time.sleep(0.002)
        if cond():
            return True
    return bool(cond())


def make_board_engine(factory, *, expected_boards=1, timeout=8.0):
    """ZH: 创建引擎并接入模拟板，等待真实字节握手完成。 EN: Create an engine, attach simulated board(s) and wait for the real-byte handshake."""
    e = Engine()
    for _ in range(expected_boards):
        e.add_simulator(factory())
    ok = loop_engine(e, lambda: len(e.boards) == expected_boards and all(b.info is not None for b in e.boards.values()), timeout)
    if not ok:
        try:
            e.shutdown()
        except Exception:
            pass
        raise AssertionError(f"board handshake timeout: boards={len(e.boards)}")
    boards = list(e.boards.values())
    return e, boards


def start_board(e, b, *, mhz=100000, timeout=8.0):
    """ZH: 开始真实模拟会话并等到收到完整帧。 EN: Start a simulated session and wait until complete frames arrive."""
    ok, msg = e.start_capture(b.key, 2, False, mhz)
    assert ok, msg
    assert loop_engine(e, lambda: b.state == "capturing" and b.latest_codes is not None, timeout), (b.state, b.last_error)


def stop_board(e, b, *, timeout=8.0):
    """ZH: 停止会话并等到回到空闲。 EN: Stop the session and wait for idle."""
    ok, msg = e.stop_capture(b.key)
    assert ok, msg
    assert loop_engine(e, lambda: b.state == "idle" and (b.session is None or not b.session.active), timeout), b.state


def record_some(e, b, rec_dir, *, frames=4, timeout=8.0) -> REC.Recording:
    """ZH: 录制至少若干帧并安全关闭写入器，返回只读录制。 EN: Record at least N frames, close the writer safely and return the read-only recording."""
    ok, msg = e.start_recording(b.key, str(rec_dir))
    assert ok, msg
    assert loop_engine(e, lambda: b.recorder is not None and b.recorder.n >= frames, timeout), "recording did not reach frame target"
    ok, path = e.stop_recording(b.key)
    assert ok, path
    return REC.Recording(path)


def cmd_count(e, b, kinds=(P.START, P.START_DIR, P.STOP)):
    """ZH: 统计本板端口累计命令数（确认几何/诊断不改采集）。 EN: Count cumulative commands on the board ports (confirms geometry/diagnostics do not alter capture)."""
    out = {k: 0 for k in kinds}
    for pid in list((b.ports or {}).values()):
        port = e.ports.get(pid)
        if port is not None:
            for k in kinds:
                out[k] += int(port.cmd_counts.get(k, 0))
    return out


# --------------------------------------------------------------------------- geometry tests | ZH: 几何测试
def test_exact_acceptance_example():
    """ZH: 精确例子：双射/未接/两角原码 1056 与 1021、81 点 80 有效 1 无效、未接永不污染统计/色标/报警、板端只读诊断。 EN: Exact example: bijection, unused channels, corner codes 1056 and 1021, 81 points/80 valid/1 invalid, unused never contaminating stats/colour scale/alarms, and read-only board diagnostics."""
    geo = example_geo()
    assert geo.board_rows == 12 and geo.board_cols == 12 and geo.sensor_rows == 9 and geo.sensor_cols == 9
    assert geo.row_to_sensor == (2, 9, 4, 7, 1, None, 5, 6, None, 8, None, 3)
    assert geo.col_to_sensor == (5, 2, None, 7, 8, 3, 6, None, 1, 9, None, 4)
    assert geo.unused_rows == (6, 9, 11) and geo.unused_cols == (3, 8, 11)
    assert geo.used_board_rows() == [1, 2, 3, 4, 5, 7, 8, 10, 12]
    assert geo.used_board_cols() == [1, 2, 4, 5, 6, 7, 9, 10, 12]
    assert geo.unused_points == 63 and geo.sensor_points == 81 and geo.board_points == 144
    assert geo.sensor_row_to_board == tuple(EX_ROWS) and geo.sensor_col_to_board == tuple(EX_COLS)
    assert geo.sensor_to_board(1, 1) == (5, 9) and geo.sensor_to_board(9, 9) == (2, 10)
    assert geo.board_to_sensor(5, 9) == (1, 1) and geo.board_to_sensor(2, 10) == (9, 9)
    for br in geo.unused_rows:
        for bc in range(1, 13):
            assert geo.board_to_sensor(br, bc) is None
    for bc in geo.unused_cols:
        for br in range(1, 13):
            assert geo.board_to_sensor(br, bc) is None
    D = example_codes("mixed", invalid_at=(4, 4))
    S = geo.to_sensor(D)
    assert S.shape == (9, 9)
    assert int(S[0, 0]) == 1056 and int(S[8, 8]) == 1021
    for sr in range(1, 10):
        for sc in range(1, 10):
            br, bc = geo.sensor_to_board(sr, sc)
            assert int(S[sr - 1, sc - 1]) == int(D[br - 1, bc - 1]), (sr, sc, br, bc)
    stats = geo.logical_stats(D)
    assert stats["total_points"] == 81 and stats["valid"] == 80 and stats["bad"] == 1
    assert stats["quality_by_name"] == {"ok": 80, "reserved": 0, "saturated": 0, "over_range": 0, "invalid": 1}
    assert geo.logical_quality_counts(D) == [80, 0, 0, 0, 1]
    assert int(S[4, 4]) == int(r16.INVALID)
    # unused fill invariance | ZH: 未接垃圾值不污染逻辑观测
    obs = geo.analyse(D)
    variants = {}
    for mode in ("base", "invalid", "valid", "over"):
        X = example_codes(mode, invalid_at=(4, 4))
        ox = geo.analyse(X)
        assert np.array_equal(ox.sensor_codes, obs.sensor_codes)
        assert ox.quality_counts == obs.quality_counts
        assert ox.stats == obs.stats
        assert ox.colormap_range == obs.colormap_range
        assert ox.mean_ohms() == obs.mean_ohms()
        assert np.array_equal(ox.logical_flat(), obs.logical_flat())
        assert np.array_equal(ox.alarm_mask(lo=130.0, hi=140.0), obs.alarm_mask(lo=130.0, hi=140.0))
        variants[mode] = {"sensor_digest": ox.logical_flat().tobytes().hex()[:32], "stats": ox.stats,
                          "colormap_range": [float(ox.colormap_range[0]), float(ox.colormap_range[1])]}
    # unused activity | ZH: 未接异常读数仅建议复查，不自动重新绑定
    act_mixed = geo.unused_activity(D)
    assert act_mixed["review_suggested"] is True and act_mixed["unused_ok_count"] > 0 and act_mixed["auto_rebind"] is False
    assert len(act_mixed["active_unused_cells"]) == act_mixed["unused_ok_count"]
    act_invalid = geo.unused_activity(example_codes("invalid", invalid_at=(4, 4)))
    assert act_invalid["review_suggested"] is False and act_invalid["unused_ok_count"] == 0
    # board diagnostic | ZH: 板端 12x12 只读诊断保留 144 原始格
    diag = geo.board_diagnostic(D)
    assert diag.row_count == 12 and diag.col_count == 12 and len(diag.cells()) == 144
    summ = diag.summary()
    assert summ["used_cells"] == 81 and summ["unused_cells"] == 63 and summ["logical_points"] == 81
    assert summ["logical_ok"] == 80 and summ["logical_bad"] == 1 and summ["read_only"] is True
    assert summ["used_cells"] + summ["unused_cells"] == summ["board_points"] == 144
    status = diag.status_matrix()
    assert sum(row.count("used_ok") for row in status) == 80
    assert sum(row.count("used_bad") for row in status) == 1
    assert sum(row.count("unused") + row.count("unused_active") for row in status) == 63
    assert status[5][2] in ("unused", "unused_active") and status[4][8] == "used_ok"
    c_unused = diag.cell(6, 3)
    assert c_unused["unused"] is True and c_unused["bad"] is False and c_unused["sensor_row"] is None
    assert c_unused["code"] == int(D[5, 2])
    c_corner = diag.cell(5, 9)
    assert c_corner["used"] is True and c_corner["bad"] is False and c_corner["code"] == 1056
    assert c_corner["sensor_label"] == "R1/C1" and c_corner["sensor_row"] == 1 and c_corner["sensor_col"] == 1
    assert np.array_equal(diag.board_codes, D.astype(np.uint16))
    assert np.array_equal(geo.board_unused_mask(), ~geo.board_used_mask())
    assert int(geo.board_unused_mask().sum()) == 63 and int(geo.board_used_mask().sum()) == 81
    # precomputed index arrays / never negative indexing | ZH: 预计算索引，未接不使用 -1 索引
    fwd = geo.forward_flat_indices()
    rev = geo.reverse_flat_indices()
    assert len(fwd) == 81 and fwd.min() >= 0 and fwd.max() < 144
    assert np.array_equal(np.sort(fwd), geo.used_flat_indices())
    assert int((rev >= 0).sum()) == 81 and int((rev == -1).sum()) == 63
    assert np.array_equal(rev[geo.forward_flat_indices()], np.arange(81))
    assert np.array_equal(fwd[rev[geo.used_flat_indices()]], geo.used_flat_indices())
    for i in range(81):
        assert geo.sensor_flat_to_board_flat(i) == int(fwd[i])
        assert geo.board_flat_to_sensor_flat(int(fwd[i])) == i
    for u in geo.unused_flat_indices():
        assert geo.board_flat_to_sensor_flat(int(u)) is None
    # reverse fill | ZH: 反向回填未接使用显式填充值
    B = geo.to_board(geo.to_sensor_flat(D), fill=r16.INVALID)
    assert B.shape == (12, 12)
    for br in range(1, 13):
        for bc in range(1, 13):
            if geo.board_to_sensor(br, bc) is None:
                assert int(B[br - 1, bc - 1]) == int(r16.INVALID)
            else:
                assert int(B[br - 1, bc - 1]) == int(D[br - 1, bc - 1])
    # bad line hint never shrinks/changes geometry | ZH: 坏线只提示，不缩尺寸/不改未接
    D_bad = example_codes("mixed", invalid_at=None)
    for sc in range(1, 10):
        br, bc = geo.sensor_to_board(1, sc)
        D_bad[br - 1, bc - 1] = r16.INVALID
    ls = geo.line_quality_summary(D_bad)
    assert 1 in ls["bad_sensor_rows"] and ls["bad_sensor_rows"] == [1]
    assert ls["sensor_rows"][0]["all_bad"] is True and ls["sensor_rows"][0]["bad"] == 9
    assert ls["note"].startswith("bad lines remain")
    assert geo.sensor_rows == 9 and geo.sensor_cols == 9 and geo.unused_points == 63
    st_bad = geo.logical_stats(D_bad)
    assert st_bad["total_points"] == 81 and st_bad["bad"] == 9 and st_bad["valid"] == 72
    assert geo.sensor_to_board(1, 1) == (5, 9)
    return {"corners": [1056, 1021], "logical_points": 81, "valid": 80, "bad": 1, "unused": 63,
            "quality_counts": geo.logical_quality_counts(D), "unused_fill_invariance": variants,
            "diagnostic": {"used": summ["used_cells"], "unused": summ["unused_cells"], "logical_bad": summ["logical_bad"]},
            "bad_line_rows": ls["bad_sensor_rows"], "review_suggested": act_mixed["review_suggested"],
            "unused_ok_count": act_mixed["unused_ok_count"]}


def test_templates_first9_pin_reverse_nonsquare_random():
    """ZH: 模板验收：前 9 路、电气脚号连续、反序、9x12/8x10 不等边、随机稀疏；均验证笛卡尔积与未接清单。 EN: Template acceptance: first-9, electrical-pin-continuous, reversed, 9x12/8x10 non-square and random sparse; verify Cartesian product and unused lists."""
    g1 = G.validate_geometry_spec(G.build_sensor_order_spec(12, 12, list(range(1, 10)), list(range(1, 10)), name="first9"))
    assert g1.unused_rows == (10, 11, 12) and g1.unused_cols == (10, 11, 12)
    assert g1.sensor_to_board(1, 1) == (1, 1) and g1.sensor_to_board(9, 9) == (9, 9)
    pin_rows = G.pin_continuous_sensor_to_board("row", 9)
    pin_cols = G.pin_continuous_sensor_to_board("col", 9)
    assert pin_rows == [5, 8, 6, 7, 1, 4, 3, 2, 12], pin_rows
    assert pin_cols == [9, 12, 10, 11, 1, 4, 3, 2, 8], pin_cols
    gp = G.validate_geometry_spec(G.build_sensor_order_spec(12, 12, pin_rows, pin_cols, name="pin_continuous"))
    assert gp.unused_rows == (9, 10, 11) and gp.unused_cols == (5, 6, 7)
    assert gp.sensor_to_board(1, 1) == (5, 9) and gp.sensor_to_board(9, 9) == (12, 8)
    gr = G.validate_geometry_spec(G.build_sensor_order_spec(12, 12, list(range(9, 0, -1)), list(range(9, 0, -1)), name="reversed"))
    assert gr.unused_rows == (10, 11, 12) and gr.unused_cols == (10, 11, 12)
    assert gr.sensor_to_board(1, 1) == (9, 9) and gr.sensor_to_board(9, 9) == (1, 1)
    g912 = G.validate_geometry_spec(G.build_sensor_order_spec(12, 12, EX_ROWS, list(range(12, 0, -1)), name="9x12"))
    assert (g912.sensor_rows, g912.sensor_cols) == (9, 12) and g912.sensor_points == 108
    assert g912.unused_points == 144 - 108 and g912.unused_rows == (6, 9, 11) and g912.unused_cols == ()
    assert g912.sensor_to_board(9, 12) == (2, 1)
    r8 = [1, 3, 5, 7, 9, 11, 2, 4]
    c10 = [12, 10, 8, 6, 4, 2, 1, 3, 5, 7]
    g810 = G.validate_geometry_spec(G.build_sensor_order_spec(12, 12, r8, c10, name="8x10"))
    assert (g810.sensor_rows, g810.sensor_cols) == (8, 10) and g810.sensor_points == 80 and g810.unused_points == 64
    assert g810.unused_rows == (6, 8, 10, 12) and g810.unused_cols == (9, 11)
    assert g810.sensor_to_board(8, 10) == (4, 7)
    rng = random.Random(1301)
    trials = []
    for _trial in range(6):
        nr = rng.randint(4, 12)
        nc = rng.randint(4, 12)
        rr = rng.sample(range(1, 13), nr)
        cc = rng.sample(range(1, 13), nc)
        g = G.validate_geometry_spec(G.build_sensor_order_spec(12, 12, rr, cc, name=f"random_{nr}x{nc}"))
        assert (g.sensor_rows, g.sensor_cols) == (nr, nc) and g.sensor_points == nr * nc
        assert len(g.unused_rows) == 12 - nr and len(g.unused_cols) == 12 - nc
        assert g.unused_points == 144 - nr * nc
        D = np.arange(144, dtype=np.uint16).reshape(12, 12) + 1000
        S = g.to_sensor(D)
        for sr in range(1, nr + 1):
            for sc in range(1, nc + 1):
                br, bc = g.sensor_to_board(sr, sc)
                assert int(S[sr - 1, sc - 1]) == int(D[br - 1, bc - 1])
        assert g.board_to_sensor(rr[0], cc[0]) == (1, 1)
        assert g.board_to_sensor(rr[-1], cc[-1]) == (nr, nc)
        trials.append({"sensor": [nr, nc], "unused_points": g.unused_points})
    # legacy/full-size defaults | ZH: 旧模板/全尺寸默认恒等
    ident = G.ArrayGeometry.identity(12, 12)
    assert ident.row_to_sensor == tuple(range(1, 13)) and ident.col_to_sensor == tuple(range(1, 13))
    assert ident.unused_points == 0 and ident.sensor_points == 144 and ident.unused_rows == () and ident.unused_cols == ()
    assert G.validate_geometry_spec({}).fingerprint == ident.fingerprint
    assert G.validate_geometry_spec(None).fingerprint == ident.fingerprint
    old = G.validate_geometry_spec({"row_to_sensor": list(range(1, 13)), "col_to_sensor": list(range(1, 13))})
    assert old.fingerprint == ident.fingerprint and old.sensor_points == 144
    return {"first9": g1.unused_rows, "pin_rows": pin_rows, "pin_cols": pin_cols, "pin_unused": [gp.unused_rows, gp.unused_cols],
            "reversed": gr.sensor_to_board(1, 1), "9x12": [g912.sensor_rows, g912.sensor_cols, g912.unused_points],
            "8x10": [g810.sensor_rows, g810.sensor_cols, g810.unused_points], "random_trials": trials}


def test_axis_swap_rectangular_and_capacity():
    """ZH: 整组轴交换（含矩形 9x8/16x12 板）与按轴容量拒绝（13x8 即使总引线数 21<=24 也被拒绝）；未确认轴交换被拒绝、预览可放宽。 EN: Whole-axis swap (including rectangular 9x8/16x12 cases) and per-axis capacity rejection (13x8 rejected though 21<=24 lines); unconfirmed swap rejected while preview can relax it."""
    sr2b = [3, 9, 1, 12, 5, 7, 2, 10, 4]
    sc2b = [8, 2, 11, 1, 6, 12, 4, 10]
    spec = G.build_sensor_order_spec(12, 12, sr2b, sc2b, axis_swap=True, sensor_rows=9, sensor_cols=8, name="swapped_9x8")
    g = G.validate_geometry_spec(spec)
    assert g.axis_swap is True and g.axis_swap_confirmed is True
    assert (g.sensor_rows, g.sensor_cols) == (9, 8) and g.sensor_points == 72 and g.unused_points == 72
    assert g.sensor_row_board_axis == "col" and g.sensor_col_board_axis == "row"
    assert g.sensor_row_to_board == tuple(sr2b) and g.sensor_col_to_board == tuple(sc2b)
    assert g.unused_cols == (6, 8, 11) and g.unused_rows == (3, 5, 7, 9)
    assert g.board_rows == 12 and g.board_cols == 12
    D = np.array([[1000 + 12 * r + c for c in range(12)] for r in range(12)], dtype=np.uint16)
    S = g.to_sensor(D)
    assert S.shape == (9, 8)
    for r in range(1, 10):
        for c in range(1, 9):
            br = sc2b[c - 1]
            bc = sr2b[r - 1]
            assert int(S[r - 1, c - 1]) == int(D[br - 1, bc - 1]), (r, c, br, bc)
    assert g.sensor_to_board(1, 1) == (sc2b[0], sr2b[0]) == (8, 3)
    assert g.sensor_to_board(9, 8) == (sc2b[7], sr2b[8]) == (10, 4)
    assert g.board_to_sensor(8, 3) == (1, 1) and g.board_to_sensor(10, 4) == (9, 8)
    assert g.board_to_sensor(3, 1) is None and g.board_to_sensor(1, 6) is None
    B = g.to_board(g.to_sensor_flat(D), fill=0xFFFF)
    for br in range(1, 13):
        for bc in range(1, 13):
            if g.board_to_sensor(br, bc) is None:
                assert int(B[br - 1, bc - 1]) == 0xFFFF
            else:
                assert int(B[br - 1, bc - 1]) == int(D[br - 1, bc - 1])
    spec_unconfirmed = dict(spec)
    spec_unconfirmed.pop("axis_swap_confirmed")
    exc = expect_geometry_error(spec_unconfirmed, "axis_swap_unconfirmed")
    assert any(it["code"] == "axis_swap_unconfirmed" for it in exc.issues)
    preview = G.validate_geometry_spec(spec_unconfirmed, require_axis_swap_confirmed=False)
    assert preview.axis_swap is True and preview.axis_swap_confirmed is False
    c = G.check_geometry_compatibility(spec_unconfirmed, board_rows=12, board_cols=12)
    assert c["ok"] is False and "axis_swap_unconfirmed" in c["reasons"]
    g2 = G.validate_geometry_spec(g.to_snapshot())
    assert g2.fingerprint == g.fingerprint and g2.axis_swap is True and (g2.sensor_rows, g2.sensor_cols) == (9, 8)
    # rectangular board 16x12 -> swapped sensor 10x8 | ZH: 矩形板 16x12 轴交换为 10x8
    gbx = G.validate_geometry_spec(G.build_sensor_order_spec(16, 12, [12, 11, 10, 9, 8, 7, 6, 5, 4, 3],
                                                              [16, 15, 14, 13, 12, 11, 10, 9], axis_swap=True,
                                                              sensor_rows=10, sensor_cols=8, name="rect_16x12_swapped"))
    assert (gbx.board_rows, gbx.board_cols, gbx.sensor_rows, gbx.sensor_cols) == (16, 12, 10, 8)
    assert gbx.unused_cols == (1, 2) and gbx.unused_rows == (1, 2, 3, 4, 5, 6, 7, 8)
    Dx = np.arange(192, dtype=np.uint16).reshape(16, 12) + 1000
    Sx = gbx.to_sensor(Dx)
    assert Sx.shape == (10, 8)
    assert int(Sx[0, 0]) == int(Dx[15, 11]) and int(Sx[9, 7]) == int(Dx[8, 2])
    assert gbx.sensor_row_board_axis == "col" and gbx.sensor_col_board_axis == "row"
    # per-axis capacity | ZH: 按轴容量拒绝
    spec13 = G.build_sensor_order_spec(12, 12, list(range(1, 14)), list(range(1, 9)), sensor_rows=13, sensor_cols=8, name="13x8")
    e13 = expect_geometry_error(spec13, "capacity_exceeded_rows")
    assert any(it["code"] == "capacity_exceeded_rows" for it in e13.issues)
    assert any(it.get("details", {}).get("capacity") == 12 for it in e13.issues if it["code"] == "capacity_exceeded_rows")
    spec8x13 = G.build_sensor_order_spec(12, 12, list(range(1, 9)), list(range(1, 14)), sensor_rows=8, sensor_cols=13, name="8x13")
    e8x13 = expect_geometry_error(spec8x13, "capacity_exceeded_cols")
    assert any(it["code"] == "capacity_exceeded_cols" for it in e8x13.issues)
    role_map = {"board_rows": 12, "board_cols": 12, "sensor_rows": 13, "sensor_cols": 8,
                "row_to_sensor": list(range(1, 13)), "col_to_sensor": list(range(1, 9))}
    an = G.analyze_geometry_spec(role_map)
    assert an["ok"] is False and "capacity_exceeded_rows" in an["codes"]
    # swapped capacity: sensor rows draw from board cols | ZH: 轴交换后的容量按对应板端轴计算
    expect_geometry_error(G.build_sensor_order_spec(16, 12, list(range(1, 14)), [1, 2], axis_swap=True,
                                                     sensor_rows=13, sensor_cols=2), "capacity_exceeded_rows")
    expect_geometry_error(G.build_sensor_order_spec(16, 12, list(range(1, 13)), list(range(1, 18)), axis_swap=True,
                                                     sensor_rows=12, sensor_cols=17), "capacity_exceeded_cols")
    # 13x8 rejected against real shape even though 13+8=21 <= 24 | ZH: 总引线数 21<=24 仍按轴拒绝
    assert 13 + 8 <= 24
    return {"swapped_9x8": g.describe(), "swapped_corners": [[int(S[0, 0]), int(S[8, 7])], [int(D[7, 2]), int(D[9, 3])]],
            "rect_16x12": gbx.describe(), "capacity_13x8": e13.code, "capacity_8x13": e8x13.code,
            "unconfirmed_swap": c["reasons"]}


def test_board_info_role_and_bidir():
    """ZH: INFO 校验：几何/模型/map_id/UID/修订/角色变化被拒；双向板只在 INFO 声明的行列集合内做子集选择（真实 SIM 24x40 INFO）。 EN: INFO validation: geometry/model/map_id/UID/revision/role changes rejected; bidirectional boards allow subsets only within INFO-declared row/col sets (real SIM 24x40 INFO)."""
    info12 = fake_info(rows=12, cols=12, model=1, map_id=1, uid_hex="A1" * 12, hw_revision="V1-mini")
    geo = example_geo()
    g_ok = G.validate_geometry_spec(geo.to_snapshot(), info=info12)
    assert g_ok.sensor_points == 81 and g_ok.sensor_row_to_board == geo.sensor_row_to_board
    assert g_ok.fingerprint != geo.fingerprint
    assert g_ok.fingerprint == G.validate_geometry_spec(geo.to_snapshot(), info=info12).fingerprint
    compat = G.check_geometry_compatibility(geo.to_snapshot(), info=info12)
    assert compat["ok"] is True and compat["checks"]["board_geometry_matches"] and compat["checks"]["board_role_matches"]
    assert compat["geometry_snapshot"]["fingerprint"] == g_ok.fingerprint
    g_board = G.geometry_for_board(info12, geo.to_snapshot())
    assert g_board.fingerprint == g_ok.fingerprint
    assert G.geometry_for_board(info12, None).sensor_points == 144
    # geometry mismatch: 12x12 mapping on 32x32 INFO | ZH: 几何不符
    info32 = fake_info(rows=32, cols=32, model=0xFF01, map_id=9, uid_hex="B2" * 12)
    c_geom = G.check_geometry_compatibility(geo.to_snapshot(), info=info32)
    assert c_geom["ok"] is False and "board_geometry_mismatch" in c_geom["reasons"]
    assert c_geom["checks"]["board_geometry_matches"] is False
    # role changes: model / map_id / uid / hw revision / board_id | ZH: 板型/映射/UID/修订/板卡族变化
    snap = geo.to_snapshot()
    snap["board"] = {"model": 1, "map_id": 1, "rows": 12, "cols": 12, "uid_hex": "A1" * 12, "hw_revision": "V1-mini"}
    for bad_info, label in ((fake_info(model=0xFF01), "model"), (fake_info(map_id=2), "map_id"),
                            (fake_info(uid_hex="C3" * 12), "uid"), (fake_info(hw_revision="V2"), "hw"),
                            (fake_info(rows=12, cols=12, model=0xFF01), "model2")):
        c = G.check_geometry_compatibility(snap, info=bad_info)
        assert c["ok"] is False and "board_role_mismatch" in c["reasons"], (label, c["reasons"])
    # fixed-role L1: single mixed channel (row -> column-count index) rejected | ZH: 单根混接改变角色被拒
    mixed = {"board_rows": 12, "board_cols": 12, "sensor_rows": 9, "sensor_cols": 12,
             "row_to_sensor": [10, 2, 3, 4, 5, 6, 7, 8, 9, None, None, None],
             "col_to_sensor": list(range(1, 13))}
    e_role = expect_geometry_error(mixed, "board_role_change")
    assert any(it["code"] == "board_role_change" for it in e_role.issues)
    assert any(it["code"] == "missing_sensor_line" for it in e_role.issues)
    # real bidirectional SIM 24x40 INFO | ZH: 真实双向 SIM 24x40 的 INFO 声明集合
    e, boards = make_board_engine(lambda: S.make_bidir("24x40"), expected_boards=1)
    try:
        b = boards[0]
        info_b = b.info
        assert info_b.rows == 24 and info_b.cols == 40 and info_b.bidir is not None
        declared_rows = info_b.rows
        declared_cols = info_b.cols
        sub_rows = [1, 3, 5, 7, 9, 11, 13, 15, 17]
        sub_cols = [2, 4, 6, 8, 10, 12, 14, 16, 18]
        sub = G.build_sensor_order_spec(declared_rows, declared_cols, sub_rows, sub_cols, source="bidir_subset")
        gb = G.validate_geometry_spec(sub, info=info_b)
        assert gb.sensor_points == 81 and gb.unused_points == declared_rows * declared_cols - 81
        assert gb.unused_rows == tuple(i for i in range(1, 25) if i not in sub_rows)
        assert gb.unused_cols == tuple(i for i in range(1, 41) if i not in sub_cols)
        c_sub = G.check_geometry_compatibility(sub, info=info_b)
        assert c_sub["ok"] is True
        # declared rows_pins mismatch | ZH: 声明的行脚集合不一致
        bad_pins = dict(sub)
        bad_pins["board"] = {"model": info_b.model, "map_id": info_b.map_id, "rows": 24, "cols": 40,
                             "profile_id": info_b.bidir.profile_id, "profile_rev": info_b.bidir.profile_rev,
                             "rows_pins": [int(x) + 1 for x in info_b.bidir.rows_pins]}
        c_pins = G.check_geometry_compatibility(bad_pins, info=info_b)
        assert c_pins["ok"] is False and "board_role_mismatch" in c_pins["reasons"]
        bad_profile = dict(sub)
        bad_profile["board"] = {"profile_id": 999, "profile_rev": 1}
        c_prof = G.check_geometry_compatibility(bad_profile, info=info_b)
        assert c_prof["ok"] is False and "board_role_mismatch" in c_prof["reasons"]
        # capacity beyond declared row/col sets | ZH: 超出声明行列数的容量拒绝
        beyond = G.build_sensor_order_spec(24, 40, list(range(1, 26)), list(range(1, 10)), sensor_rows=25, sensor_cols=9)
        c_beyond = G.check_geometry_compatibility(beyond, info=info_b)
        assert c_beyond["ok"] is False and "capacity_exceeded_rows" in c_beyond["reasons"]
        beyond_cols = G.build_sensor_order_spec(24, 40, list(range(1, 10)), list(range(1, 42)), sensor_rows=9, sensor_cols=41)
        c_beyond_c = G.check_geometry_compatibility(beyond_cols, info=info_b)
        assert c_beyond_c["ok"] is False and "capacity_exceeded_cols" in c_beyond_c["reasons"]
        return {"info12_ok": True, "board_mismatch": c_geom["reasons"], "role_change": e_role.code,
                "bidir_board": [info_b.rows, info_b.cols, info_b.bidir.profile_id, info_b.bidir.profile_rev],
                "bidir_subset_points": gb.sensor_points, "bidir_unused": gb.unused_points,
                "declared_pins_mismatch": c_pins["reasons"], "profile_mismatch": c_prof["reasons"],
                "beyond_rows": c_beyond["reasons"], "beyond_cols": c_beyond_c["reasons"]}
    finally:
        e.shutdown()


def test_rejections_duplicates_undetermined_role():
    """ZH: 重复、越界、角色改变、未确定/未接冲突、缺失线、未知 schema、长度错误均被明确拒绝并给出纠正；分析/兼容入口不抛数据异常。 EN: Duplicates, out-of-range, role change, undetermined/unused conflicts, missing lines, unknown schema and bad lengths are rejected with corrections; analysis/compat entries never raise for data errors."""
    base_cols = list(range(1, 10)) + [None, None, None]
    # duplicate board->sensor | ZH: 重复传感器线
    dup = {"board_rows": 12, "board_cols": 12, "sensor_rows": 9, "sensor_cols": 9,
           "row_to_sensor": [1, 1, 2, 3, 4, 5, 6, 7, 8, None, None, None], "col_to_sensor": base_cols}
    e_dup = expect_geometry_error(dup, "duplicate_sensor_line")
    assert any(it["code"] == "duplicate_sensor_line" for it in e_dup.issues)
    dup2 = G.build_sensor_order_spec(12, 12, [5, 5, 12, 3, 7, 8, 4, 10, 2], EX_COLS)
    e_dup2 = expect_geometry_error(dup2, "duplicate_sensor_line")
    assert any(it["code"] == "duplicate_sensor_line" for it in e_dup2.issues)
    # out of range | ZH: 越界
    oor = {"board_rows": 12, "board_cols": 12, "sensor_rows": 9, "sensor_cols": 9,
           "row_to_sensor": [1, 2, 3, 4, 5, 6, 7, 8, 9, None, None, 10], "col_to_sensor": base_cols}
    e_oor = expect_geometry_error(oor, "sensor_line_out_of_range")
    assert any(it["code"] == "sensor_line_out_of_range" for it in e_oor.issues)
    zeroval = {"board_rows": 12, "board_cols": 12, "sensor_rows": 9, "sensor_cols": 9,
               "row_to_sensor": [0, 2, 3, 4, 5, 6, 7, 8, 9, None, None, None], "col_to_sensor": base_cols}
    expect_geometry_error(zeroval, "sensor_line_out_of_range")
    bad_channel = G.build_sensor_order_spec(12, 12, [13, 1, 12, 3, 7, 8, 4, 10, 2], EX_COLS)
    e_ch = expect_geometry_error(bad_channel, "board_channel_out_of_range")
    assert any(it["code"] == "board_channel_out_of_range" for it in e_ch.issues)
    # undetermined markers / missing | ZH: 未确定与缺失
    undet = {"board_rows": 12, "board_cols": 12, "sensor_rows": 9, "sensor_cols": 9,
             "row_to_sensor": [1, 2, 3, 4, 5, 6, 7, 8, 9, None, None, -1], "col_to_sensor": base_cols}
    e_undet = expect_geometry_error(undet, "undetermined_channel")
    assert any(it["code"] == "undetermined_channel" for it in e_undet.issues)
    undet_text = dict(undet)
    undet_text["row_to_sensor"] = [1, 2, 3, 4, 5, 6, 7, 8, 9, None, None, "undetermined"]
    expect_geometry_error(undet_text, "undetermined_channel")
    claim_incomplete = {"board_rows": 12, "board_cols": 12, "sensor_rows": 9, "sensor_cols": 9,
                        "row_to_sensor": [2, 9, 4, 7, 1, 8, 5, 6, None, None, None, None],
                        "col_to_sensor": [5, 2, None, 7, 8, 3, 6, None, 1, None, None, 4], "mapping_complete": False}
    e_inc = expect_geometry_error(claim_incomplete, "undetermined_channel")
    assert any(it["code"] == "missing_sensor_line" for it in e_inc.issues)
    explicit_undet = {"board_rows": 12, "board_cols": 12, "sensor_rows": 9, "sensor_cols": 9,
                      "row_to_sensor": [1, 2, 3, 4, 5, 6, 7, 8, 9, None, None, None], "col_to_sensor": base_cols,
                      "unused_board_rows": [10, 11], "undetermined_board_rows": [12]}
    e_exp = expect_geometry_error(explicit_undet, "undetermined_channel")
    assert any(it["code"] == "undetermined_channel" for it in e_exp.issues)
    missing_only = {"board_rows": 12, "board_cols": 12, "sensor_rows": 9, "sensor_cols": 9,
                    "row_to_sensor": [1, 2, 3, 4, 5, 6, 7, 8, None, None, None, None], "col_to_sensor": base_cols,
                    "unused_board_rows": [9, 10, 11, 12]}
    e_missing = expect_geometry_error(missing_only, "missing_sensor_line")
    assert any(it["code"] == "missing_sensor_line" for it in e_missing.issues)
    # unused channel mapped | ZH: 已接与未接冲突
    conflict_unused = {"board_rows": 12, "board_cols": 12, "sensor_rows": 9, "sensor_cols": 9,
                       "row_to_sensor": [2, 9, 4, 7, 1, None, 5, 6, None, 8, None, 3],
                       "col_to_sensor": [5, 2, None, 7, 8, 3, 6, None, 1, 9, None, 4],
                       "unused_board_rows": [5, 6, 9, 11]}
    e_ucm = expect_geometry_error(conflict_unused, "unused_channel_mapped")
    assert any(it["code"] == "unused_channel_mapped" for it in e_ucm.issues)
    both = dict(explicit_undet)
    both["undetermined_board_rows"] = [11, 12]
    e_both = expect_geometry_error(both, "undetermined_channel")
    assert any(it["code"] == "state_conflict" for it in e_both.issues)
    # bad length / unknown schema | ZH: 长度与未知 schema
    bad_len = {"board_rows": 12, "board_cols": 12, "sensor_rows": 9, "sensor_cols": 9,
               "row_to_sensor": [1, 2, 3], "col_to_sensor": base_cols}
    expect_geometry_error(bad_len, "invalid_mapping_length")
    unknown_schema = {"schema": "unknown.schema/9", "board_rows": 12, "board_cols": 12,
                      "sensor_rows": 9, "sensor_cols": 9, "row_to_sensor": [1, 2, 3, 4, 5, 6, 7, 8, 9, None, None, None],
                      "col_to_sensor": base_cols}
    expect_geometry_error(unknown_schema, "invalid_schema")
    # analysis / compatibility never raise | ZH: 分析/兼容入口不抛异常
    an = G.analyze_geometry_spec(dup)
    assert an["ok"] is False and an["primary_code"] == "duplicate_sensor_line" and an["issues"]
    c = G.check_geometry_compatibility(dup, board_rows=12, board_cols=12)
    assert c["ok"] is False and "duplicate_sensor_line" in c["reasons"] and c["geometry"] is None
    assert c["checks"]["bijection_ok"] is False
    # fingerprint tamper detected on restore | ZH: 指纹被改动时恢复失败
    snap = example_geo().to_snapshot()
    snap["row_to_sensor"] = [1, 2, 3, 4, 5, 6, 7, 8, 9, None, None, None]
    try:
        G.validate_geometry_spec(snap)
    except G.GeometryError as exc:
        assert exc.code in ("fingerprint_mismatch", "unused_list_mismatch", "mapping_direction_conflict"), exc.code
    else:
        raise AssertionError("tampered snapshot should fail")
    return {"duplicate": e_dup.code, "duplicate_inverse": e_dup2.code, "out_of_range": e_oor.code,
            "board_channel": e_ch.code, "undetermined": e_undet.code, "incomplete": e_inc.code,
            "explicit_undetermined": e_exp.code, "missing": e_missing.code, "unused_mapped": e_ucm.code,
            "state_conflict": e_both.codes if hasattr(e_both, "codes") else [it["code"] for it in e_both.issues],
            "analysis_codes": an["codes"], "compat_reasons": c["reasons"]}


def test_crop_vs_unused_vs_bad():
    """ZH: 裁剪 vs 未接 vs 坏点语义：12x12 上隐藏 9x9 仍是 144 点网络（未接 0、隐藏线不是未接）；9x9 接 12x12 有 63 未接；坏点/坏线不自动裁剪。 EN: Crop vs unused vs bad: hiding 9x9 on 12x12 keeps a 144-point network (0 unused; hidden lines are not unused); 9x9 on 12x12 has 63 unused; bad points/lines are never auto-cropped."""
    ident = G.ArrayGeometry.identity(12, 12)
    view = ident.sensor_view((1, 9), (1, 9), label="local 9x9 view")
    assert view.visible_rows == tuple(range(1, 10)) and view.visible_cols == tuple(range(1, 10))
    assert view.hidden_rows == (10, 11, 12) and view.hidden_cols == (10, 11, 12)
    assert view.hidden_lines_are_unused is False
    assert view.network_points == 144 and view.visible_points == 81
    assert ident.unused_points == 0 and ident.unused_rows == () and ident.unused_cols == ()
    assert view.sensor_status(10, 1) == "hidden" and view.sensor_status(1, 1) == "visible"
    assert view.sensor_status(10, 10) == "hidden"
    D = np.array([[1000 + 12 * r + c for c in range(12)] for r in range(12)], dtype=np.uint16)
    crop_s = view.to_sensor(D)
    assert crop_s.shape == (9, 9) and np.array_equal(crop_s, D[:9, :9])
    assert np.array_equal(view.to_sensor_full(D), D)
    assert ident.board_to_sensor(10, 1) == (10, 1) and ident.board_to_sensor(12, 12) == (12, 12)
    vsnap = view.to_snapshot()
    assert vsnap["hidden_lines_are_unused"] is False and vsnap["unused_points"] == 0
    assert vsnap["hidden_rows_1based"] == [10, 11, 12] and vsnap["hidden_cols_1based"] == [10, 11, 12]
    assert vsnap["network_points"] == 144 and vsnap["visible_points"] == 81
    assert vsnap["kind"] == "view_crop"
    # sparse 9x9 on 12x12: hidden view lines still not unused | ZH: 接 9x9 后的裁剪；隐藏线仍不是未接
    geo = example_geo()
    sub = geo.sensor_view((1, 6), (1, 6))
    assert sub.hidden_rows == (7, 8, 9) and sub.hidden_cols == (7, 8, 9)
    assert sub.network_points == 81 and sub.visible_points == 36
    assert sub.hidden_lines_are_unused is False
    assert sub.sensor_status(7, 1) == "hidden" and sub.sensor_status(1, 1) == "visible"
    assert geo.unused_rows == (6, 9, 11) and geo.unused_cols == (3, 8, 11) and geo.unused_points == 63
    assert sub.to_snapshot()["unused_points"] == 63
    assert sub.to_snapshot()["unused_board_rows"] == [6, 9, 11]
    # semantics difference: same raw frame, crop shows board-used 9x9 including hidden network; sparse excludes 63 | ZH: 同一原始帧两种语义不同
    D_ex = example_codes("mixed", invalid_at=(5, 5))
    sparse_s = geo.to_sensor(D_ex)
    assert sparse_s.shape == (9, 9)
    assert int(sparse_s[5, 5]) == int(r16.INVALID)
    assert geo.unused_points == 63
    assert ident.unused_points == 0 and view.network_points == 144
    assert int(geo.to_sensor(D_ex)[0, 0]) == int(D_ex[4, 8])
    assert int(view.to_sensor(D_ex)[0, 0]) == int(D_ex[0, 0])
    # bad point stays visible in view; no automatic cropping/shrinking | ZH: 坏点不自动裁剪
    assert int(sub.to_sensor(D_ex)[5, 5]) == int(r16.INVALID) if (5, 5) in [(r, c) for r in range(6) for c in range(6)] else True
    assert sub.hidden_rows == (7, 8, 9) and geo.sensor_rows == 9 and geo.unused_points == 63
    # out-of-range view rejected | ZH: 越界视图被拒
    for bad in (((1, 10), (1, 9)), ((1, 9), (1, 10)), ((0, 9), (1, 9))):
        try:
            geo.sensor_view(*bad)
        except ValueError:
            pass
        else:
            raise AssertionError(f"bad view range accepted: {bad}")
    return {"crop": view.describe(), "sparse": geo.describe(), "subview": sub.describe(),
            "crop_unused_points": ident.unused_points, "sparse_unused_points": geo.unused_points}


def test_wiring_candidate_and_map_adapters():
    """ZH: 接线适配：WiringCandidate/to_dict、未确认轴交换拒绝、channels 通道表、WiringMap snapshot()/0 基属性、manifest 恢复与损坏回退。 EN: Wiring adapters: WiringCandidate/to_dict, unconfirmed axis swap rejection, channels table, WiringMap snapshot()/0-based attributes, manifest restore and corrupt fallback."""
    from arrayreader import wiring_gesture as WG
    geo = example_geo()
    cand = WG.WiringCandidate(board_rows=12, board_cols=12, sensor_rows=9, sensor_cols=9,
                              row_to_sensor=tuple(geo.row_to_sensor), col_to_sensor=tuple(geo.col_to_sensor),
                              mapping_complete=True, axis_swap_confirmed=False)
    gc = G.geometry_from_wiring_candidate(cand)
    assert gc.row_to_sensor == geo.row_to_sensor and gc.col_to_sensor == geo.col_to_sensor
    assert gc.sensor_row_to_board == geo.sensor_row_to_board and gc.fingerprint == geo.fingerprint
    assert gc.source == "wiring_gesture"
    gc2 = G.geometry_from_wiring_candidate(cand.to_dict())
    assert gc2.fingerprint == geo.fingerprint
    # swapped candidate unconfirmed then confirmed | ZH: 轴交换候选：未确认拒绝、确认后通过
    sr2b = [3, 9, 1, 12, 5, 7, 2, 10, 4]
    sc2b = [8, 2, 11, 1, 6, 12, 4, 10]
    r2s_sw = [4, 2, None, 7, None, 5, None, 1, None, 8, 3, 6]
    c2s_sw = [3, 7, 1, 9, 5, None, 6, None, 2, 8, None, 4]
    cand_sw = WG.WiringCandidate(board_rows=12, board_cols=12, sensor_rows=9, sensor_cols=8,
                                 axis_swap=True, axis_swap_confirmed=False,
                                 row_to_sensor=tuple(r2s_sw), col_to_sensor=tuple(c2s_sw), mapping_complete=True)
    try:
        G.geometry_from_wiring_candidate(cand_sw)
    except G.GeometryError as exc:
        assert exc.code == "axis_swap_unconfirmed", exc.code
    else:
        raise AssertionError("unconfirmed swapped candidate must be rejected")
    prev = G.geometry_from_wiring_candidate(cand_sw, require_axis_swap_confirmed=False)
    assert prev.axis_swap is True and prev.axis_swap_confirmed is False and (prev.sensor_rows, prev.sensor_cols) == (9, 8)
    assert prev.sensor_row_to_board == tuple(sr2b) and prev.sensor_col_to_board == tuple(sc2b)
    cand_sw_ok = WG.WiringCandidate(board_rows=12, board_cols=12, sensor_rows=9, sensor_cols=8,
                                    axis_swap=True, axis_swap_confirmed=True,
                                    row_to_sensor=tuple(r2s_sw), col_to_sensor=tuple(c2s_sw), mapping_complete=True)
    gsw = G.geometry_from_wiring_candidate(cand_sw_ok)
    assert gsw.fingerprint == prev.fingerprint
    # channels-only input | ZH: 仅通道表输入
    channels = []
    for i, v in enumerate(geo.row_to_sensor, 1):
        channels.append({"group": "row", "board": i, "target": v, "state": "mapped" if v is not None else "unused"})
    for i, v in enumerate(geo.col_to_sensor, 1):
        channels.append({"group": "col", "board": i, "target": v, "state": "mapped" if v is not None else "unused"})
    gch = G.validate_geometry_spec({"board_rows": 12, "board_cols": 12, "sensor_rows": 9, "sensor_cols": 9, "channels": channels})
    assert gch.row_to_sensor == geo.row_to_sensor and gch.col_to_sensor == geo.col_to_sensor
    assert gch.fingerprint == geo.fingerprint
    bad_channels = [dict(c) for c in channels]
    bad_channels[0] = {"group": "row", "board": 1, "target": None, "state": "undetermined"}
    try:
        G.validate_geometry_spec({"board_rows": 12, "board_cols": 12, "sensor_rows": 9, "sensor_cols": 9, "channels": bad_channels})
    except G.GeometryError as exc:
        assert exc.code == "undetermined_channel", exc.code
    else:
        raise AssertionError("undetermined channel table must be rejected")
    # WiringMap-like objects: snapshot(), dict, 0-based attributes | ZH: WiringMap 适配
    class FakeSnap:
        def snapshot(self):
            return geo.to_snapshot()
    class FakeZeroAttrs:
        board_rows = 12
        board_cols = 12
        sensor_rows = 9
        sensor_cols = 9
        axis_swap = False
        mapping_version = 1
        mapping_id = "m1"
        name = "zero-based-map"
        direction = "FWD"
        row_to_sensor = [v - 1 if v is not None else -1 for v in geo.row_to_sensor]
        col_to_sensor = [v - 1 if v is not None else -1 for v in geo.col_to_sensor]
        unused_rows = [5, 8, 10]
        unused_cols = [2, 7, 10]
    gm1 = G.geometry_from_wiring_map(FakeSnap())
    assert gm1.fingerprint == geo.fingerprint and gm1.source == "wiring_map"
    gm2 = G.geometry_from_wiring_map(FakeZeroAttrs())
    assert gm2.row_to_sensor == geo.row_to_sensor and gm2.col_to_sensor == geo.col_to_sensor
    assert gm2.unused_rows == (6, 9, 11) and gm2.unused_cols == (3, 8, 11) and gm2.mapping_id == "m1"
    gm3 = G.geometry_from_wiring_map(geo.to_snapshot())
    assert gm3.fingerprint == geo.fingerprint
    # manifest restore | ZH: manifest 恢复与旧档恒等
    manifest = {"info_by_role": {"1": {"rows": 12, "cols": 12, "data_len": 288}},
                "board": {"model": 1, "board_id": "L1"}, "wiring": geo.to_snapshot()}
    gm = G.geometry_from_manifest(manifest)
    assert (gm.sensor_rows, gm.sensor_cols) == (9, 9) and gm.unused_points == 63
    legacy = {"info_by_role": {"1": {"rows": 12, "cols": 12}}, "board": {"model": 1, "board_id": "L1"}}
    gl = G.geometry_from_manifest(legacy)
    assert gl.sensor_points == 144 and gl.source == "legacy_identity"
    corrupt = dict(manifest)
    corrupt["wiring"] = {"board_rows": 12, "board_cols": 12, "sensor_rows": 9, "sensor_cols": 9,
                         "row_to_sensor": [1, 1, 2, 3, 4, 5, 6, 7, 8, None, None, None]}
    try:
        G.geometry_from_manifest(corrupt)
    except G.GeometryError as exc:
        assert exc.code == "duplicate_sensor_line", exc.code
    else:
        raise AssertionError("corrupt wiring snapshot must fail restore")
    fallback = G.geometry_from_manifest(corrupt, allow_invalid_fallback=True)
    assert fallback.sensor_points == 144 and fallback.source == "legacy_identity_fallback"
    assert G.geometry_for_sensor(fake_info(), 9, 9, geo.to_snapshot()).sensor_points == 81
    try:
        G.geometry_for_sensor(fake_info(), 9, 9, None)
    except G.GeometryError as exc:
        assert exc.code == "missing_sensor_line", exc.code
    else:
        raise AssertionError("9x9 without mapping must be rejected")
    return {"candidate": gc.describe(), "swapped_preview": prev.describe(), "channels_only": gch.describe(),
            "wiring_map_snapshot": gm1.fingerprint, "wiring_map_zero_attrs": gm2.describe(),
            "manifest_restore": [gm.sensor_rows, gm.sensor_cols, gm.source],
            "legacy_identity": gl.sensor_points, "corrupt_fallback": [fallback.sensor_points, fallback.source]}


def test_gesture_timing_uses_actual_crossed_lines():
    """ZH: 手势时长按实际跨过的传感器线数（9x9 → 9 根，不是 12）：100/10/5 Hz 目标；轴交换后按传感器物理线数；帧率与原始帧不变。 EN: Gesture timing uses actually crossed sensor lines (9x9 -> 9, not 12): 100/10/5 Hz targets; axis swap still counts sensor physical lines; rate and raw frames unchanged."""
    from arrayreader import wiring_gesture as WG
    geo = example_geo()
    ident = G.ArrayGeometry.identity(12, 12)
    ident32 = G.ArrayGeometry.identity(32, 32)
    g912 = G.validate_geometry_spec(G.build_sensor_order_spec(12, 12, EX_ROWS, list(range(12, 0, -1))))
    g810 = G.validate_geometry_spec(G.build_sensor_order_spec(12, 12, [1, 3, 5, 7, 9, 11, 2, 4], [12, 10, 8, 6, 4, 2, 1, 3, 5, 7]))
    gsw = G.validate_geometry_spec(G.build_sensor_order_spec(12, 12, [3, 9, 1, 12, 5, 7, 2, 10, 4],
                                                              [8, 2, 11, 1, 6, 12, 4, 10], axis_swap=True,
                                                              sensor_rows=9, sensor_cols=8))
    assert G.gesture_crossed_lines(geo, "horizontal") == 9 and G.gesture_crossed_lines(geo, "vertical") == 9
    assert G.gesture_crossed_lines(ident, "horizontal") == 12 and G.gesture_crossed_lines(ident, "vertical") == 12
    assert G.gesture_crossed_lines(g912, "horizontal") == 12 and G.gesture_crossed_lines(g912, "vertical") == 9
    assert G.gesture_crossed_lines(g810, "horizontal") == 10 and G.gesture_crossed_lines(g810, "vertical") == 8
    assert G.gesture_crossed_lines(gsw, "horizontal") == 8 and G.gesture_crossed_lines(gsw, "vertical") == 9
    targets = {
        "9x9@100": G.gesture_target_seconds(geo, "horizontal", 100.0),
        "9x9@10": G.gesture_target_seconds(geo, "horizontal", 10.0),
        "9x9@5": G.gesture_target_seconds(geo, "horizontal", 5.0),
        "12x12@100": G.gesture_target_seconds(ident, "horizontal", 100.0),
        "12x12@10": G.gesture_target_seconds(ident, "horizontal", 10.0),
        "32x32@10": G.gesture_target_seconds(ident32, "horizontal", 10.0),
        "9x12_h@10": G.gesture_target_seconds(g912, "horizontal", 10.0),
        "9x12_v@10": G.gesture_target_seconds(g912, "vertical", 10.0),
        "8x10_h@10": G.gesture_target_seconds(g810, "horizontal", 10.0),
        "8x10_v@10": G.gesture_target_seconds(g810, "vertical", 10.0),
        "swap_h@10": G.gesture_target_seconds(gsw, "horizontal", 10.0),
        "swap_v@10": G.gesture_target_seconds(gsw, "vertical", 10.0),
    }
    assert targets["9x9@100"] == 2 and targets["9x9@10"] == 4 and targets["9x9@5"] == 8, targets
    assert targets["12x12@100"] == 2 and targets["12x12@10"] == 5 and targets["32x32@10"] == 13, targets
    assert targets["9x12_h@10"] == 5 and targets["9x12_v@10"] == 4, targets
    assert targets["8x10_h@10"] == 4 and targets["8x10_v@10"] == 4, targets
    assert targets["swap_h@10"] == 4 and targets["swap_v@10"] == 4, targets
    assert WG.recommended_swipe_seconds(9, 10.0) == 4
    assert G.gesture_target_seconds(geo, "horizontal", 0) is None and G.gesture_target_seconds(geo, "horizontal", -5) is None
    hch = G.gesture_axis_channels(geo, "horizontal")
    vch = G.gesture_axis_channels(geo, "vertical")
    assert [x["board_channel"] for x in hch] == EX_COLS and [x["board_channel"] for x in vch] == EX_ROWS
    assert hch[0]["board_axis"] == "col" and vch[0]["board_axis"] == "row"
    hsw = G.gesture_axis_channels(gsw, "horizontal")
    vsw = G.gesture_axis_channels(gsw, "vertical")
    assert [x["board_channel"] for x in hsw] == [8, 2, 11, 1, 6, 12, 4, 10] and hsw[0]["board_axis"] == "row"
    assert [x["board_channel"] for x in vsw] == [3, 9, 1, 12, 5, 7, 2, 10, 4] and vsw[0]["board_axis"] == "col"
    guidance = G.gesture_guidance(geo, 10.0)
    assert guidance["horizontal"]["target_seconds"] == 4 and guidance["vertical"]["target_seconds"] == 4
    assert guidance["horizontal"]["crossed_lines"] == 9 and guidance["vertical"]["crossed_lines"] == 9
    assert guidance["check_target_seconds"] == WG.recommended_check_seconds(9, 9, 10.0) == 8
    assert guidance["rate_changed"] is False
    assert "306" in guidance["note"] and "12x12" in guidance["note"]
    return {"targets": targets, "horizontal_channels": [x["board_channel"] for x in hch],
            "vertical_channels": [x["board_channel"] for x in vch],
            "swap_h_axis": hsw[0]["board_axis"], "swap_v_axis": vsw[0]["board_axis"],
            "check_seconds": guidance["check_target_seconds"], "rate_changed": guidance["rate_changed"]}


def test_engine_raw_306_rate_and_wiring_snapshot():
    """ZH: 真实模拟会话：INFO/载荷/帧长保持 12x12（288 B 载荷、306 B 帧），100 Hz 速率不变；几何/诊断不改变命令与速率；306 B 记录帧 + manifest wiring 快照 + 旧档无 wiring 恒等。 EN: Real simulated session: INFO/payload/frame stay 12x12 (288 B payload, 306 B frame), 100 Hz rate unchanged; geometry/diagnostics change no commands or rate; 306 B recorded frames + manifest wiring snapshot + legacy no-wiring identity."""
    td = tempfile.TemporaryDirectory(prefix="wb13_engine_")
    e = None
    try:
        e, boards = make_board_engine(lambda: S.make_l1(uid=bytes([0x71]) * 12, roles=(1,)), expected_boards=1)
        b = boards[0]
        geo = example_geo()
        info = b.info
        assert info.rows == 12 and info.cols == 12 and info.data_len == 288
        assert P.INFO_STRUCT.size == 40 and P.HEADER.size == 16 and P.CRC.size == 2
        wire = P.Frame(P.DATA, 8, 0, 0, bytes(288)).pack()
        assert len(wire) == 306 and len(wire) - P.HEADER.size - P.CRC.size == 288
        assert len(P.Frame(P.INFO, 0, 0, 0, bytes(40)).pack()) == 40 + P.HEADER.size + P.CRC.size
        b.wiring_active = geo.to_snapshot()
        start_board(e, b, mhz=100000)
        assert b.session.mhz_req == 100000 and b.session.mhz_ack == 100000
        assert loop_engine(e, lambda: b.frames_total >= 2, 5.0)
        cmds_before = cmd_count(e, b)
        # pure geometry/diagnostic operations | ZH: 纯几何/诊断不触碰采集
        obs = geo.analyse(b.latest_codes)
        diag = geo.board_diagnostic(b.latest_codes)
        _ = G.gesture_guidance(geo, 10.0)
        _ = G.csv_column_plan(geo, "sensor")
        _ = geo.sensor_view((1, 6), (1, 6)).to_sensor(b.latest_codes)
        assert obs.total_points == 81 and diag.row_count == 12 and diag.col_count == 12
        assert cmd_count(e, b) == cmds_before
        assert b.session.mhz_req == 100000 and b.session.mhz_ack == 100000 and b.state == "capturing"
        # engine keeps the 288 B payload check | ZH: 引擎仍拒绝 286 B 载荷
        port = e.ports[b.session.owner_port]
        frames_before = b.session.frames
        total_before = b.frames_total
        latest_before = b.latest_codes.copy()
        with e.lock:
            e._on_data(port, P.Frame(P.DATA, b.session.sid, (b.session.seq_last + 1) & 0xFFFFFFFF, b.latest_us, bytes(286)), time.monotonic())
        assert b.session.frames == frames_before and b.frames_total == total_before
        assert np.array_equal(b.latest_codes, latest_before)
        assert loop_engine(e, lambda: b.frames_total >= frames_before + 2, 5.0)
        rec = record_some(e, b, Path(td.name) / "rec_sparse", frames=4)
        cmds_rec = cmd_count(e, b)
        assert cmds_rec[P.START] == cmds_before[P.START] == 1 and cmds_rec[P.STOP] == 0
        assert rec.n >= 4 and rec.rows == 12 and rec.cols == 12 and rec.data_len == 288
        assert int((rec.manifest.get("counts") or {}).get("frames") or 0) == rec.n
        ctx = e._recording_context(b, b.session)
        assert isinstance(ctx.get("wiring"), dict) and ctx["wiring"].get("fingerprint") == geo.fingerprint
        raw_wiring = ctx["wiring"]
        assert raw_wiring.get("sensor_rows") == 9 and raw_wiring.get("sensor_cols") == 9
        assert raw_wiring.get("unused_board_rows") == [6, 9, 11] and raw_wiring.get("unused_board_cols") == [3, 8, 11]
        writer_present = "wiring" in rec.manifest
        if writer_present:
            wiring = rec.manifest.get("wiring")
            assert isinstance(wiring, dict) and wiring.get("fingerprint") == geo.fingerprint
            replay_rec = rec
        else:
            # ZH: 当前 recorder.py 未持久化 context['wiring']（由 lead 一行补丁修复）；测试在副本 manifest 中补入 engine 已冻结的快照以验证回放/CSV 链路。
            # EN: Current recorder.py does not persist context['wiring'] (lead one-line patch pending); the test injects the engine-frozen snapshot into a copy manifest to exercise replay/CSV.
            patched_dir = Path(td.name) / "rec_sparse_replay_copy"
            shutil.copytree(rec.path, patched_dir)
            mp = patched_dir / "manifest.json"
            man = json.loads(mp.read_text(encoding="utf-8"))
            man["wiring"] = raw_wiring
            mp.write_text(json.dumps(man, ensure_ascii=False, indent=1), encoding="utf-8")
            replay_rec = REC.Recording(patched_dir)
            wiring = replay_rec.manifest.get("wiring")
            assert isinstance(wiring, dict) and wiring.get("fingerprint") == geo.fingerprint
        for i in range(rec.n):
            blob = rec.raw_frame(i)
            assert len(blob) == 306
            fr = P.unpack_frame(blob)
            assert fr.kind == P.DATA and len(fr.payload) == 288
            assert rec.index[i]["len"] == 306
            assert len(rec.codes(i)) == 144
        rec_geo = G.geometry_for_record(replay_rec)
        assert (rec_geo.sensor_rows, rec_geo.sensor_cols) == (9, 9) and rec_geo.unused_points == 63
        assert rec_geo.sensor_row_to_board == geo.sensor_row_to_board and rec_geo.sensor_col_to_board == geo.sensor_col_to_board
        assert rec_geo.unused_rows == (6, 9, 11) and rec_geo.unused_cols == (3, 8, 11)
        assert rec_geo.source == "template"
        # legacy recording without wiring | ZH: 无 wiring 的旧档按 12x12 恒等
        b.wiring_active = None
        rec_old = record_some(e, b, Path(td.name) / "rec_legacy", frames=3)
        assert rec_old.manifest.get("wiring") in (None, {})
        old_geo = G.geometry_for_record(rec_old)
        assert old_geo.sensor_points == 144 and old_geo.unused_points == 0
        assert old_geo.board_to_sensor(12, 12) == (12, 12) and old_geo.source == "legacy_identity"
        for i in range(rec_old.n):
            assert len(rec_old.raw_frame(i)) == 306 and len(rec_old.codes(i)) == 144
        stop_board(e, b)
        cmds_end = cmd_count(e, b)
        assert cmds_end[P.START] == 1 and cmds_end[P.STOP] == 1
        return {"info": [info.rows, info.cols, info.data_len], "wire_frame_bytes": len(wire),
                "recorded_frames": rec.n, "recorded_frame_len": [len(rec.raw_frame(i)) for i in range(rec.n)],
                "rate_mhz": [b.session.mhz_req, b.session.mhz_ack] if b.session else [100000, 100000],
                "commands": {"before": cmds_before, "after_record": cmds_rec, "end": cmds_end},
                "manifest_wiring_fingerprint": wiring.get("fingerprint"),
                "recorder_wiring_field_present": writer_present,
                "engine_context_wiring_present": True,
                "legacy": {"sensor_points": old_geo.sensor_points, "source": old_geo.source},
                "bad_payload_286_rejected": True}
    finally:
        for _handle in (locals().get("rec"), locals().get("rec_old"), locals().get("replay_rec")):
            try:
                if _handle is not None:
                    _handle.close()
            except Exception:
                pass
        if e is not None:
            e.shutdown()
        td.cleanup()


def test_two_boards_independent():
    """ZH: 两块板同时运行：各自接线/几何/尺寸/速率独立，一块停止不影响另一块；几何与诊断不产生额外命令。 EN: Two boards run simultaneously: mappings/geometry/sizes/rates stay independent; stopping one leaves the other running; geometry/diagnostics emit no extra commands."""
    e = Engine()
    try:
        e.add_simulator(S.make_l1(uid=bytes([0x81]) * 12, roles=(1,)))
        e.add_simulator(S.make_l1(uid=bytes([0x82]) * 12, roles=(1,)))
        assert loop_engine(e, lambda: len(e.boards) == 2 and all(b.info is not None for b in e.boards.values()), 8.0)
        boards = sorted(e.boards.values(), key=lambda x: x.uid_hex)
        b_a, b_b = boards[0], boards[1]
        assert b_a.key != b_b.key and b_a.session is None and b_b.session is None
        geo_a = example_geo()
        geo_b = G.validate_geometry_spec(G.build_sensor_order_spec(12, 12, [1, 3, 5, 7, 9, 11, 2, 4],
                                                                    [12, 10, 8, 6, 4, 2, 1, 3, 5, 7], name="board_b_8x10"))
        b_a.wiring_active = geo_a.to_snapshot()
        b_b.wiring_active = geo_b.to_snapshot()
        start_board(e, b_a, mhz=100000)
        start_board(e, b_b, mhz=50000)
        assert b_a.session.mhz_ack == 100000 and b_b.session.mhz_ack == 50000
        assert b_a.session.owner_port != b_b.session.owner_port
        assert loop_engine(e, lambda: b_a.frames_total >= 3 and b_b.frames_total >= 3, 8.0)
        for b, geo, dims, unused in ((b_a, geo_a, (9, 9), 63), (b_b, geo_b, (8, 10), 64)):
            out = geo.to_sensor(b.latest_codes)
            assert out.shape == dims and out.size == dims[0] * dims[1]
            assert geo.unused_points == unused and len(b.latest_codes) == 144
            st = geo.logical_stats(b.latest_codes)
            assert st["total_points"] == dims[0] * dims[1]
        # different mappings produce different logical output from raw codes | ZH: 映射互不影响
        assert geo_a.sensor_to_board(1, 1) == (5, 9)
        assert geo_b.sensor_to_board(1, 1) == (1, 12)
        sa = geo_a.to_sensor(b_a.latest_codes)
        sb = geo_b.to_sensor(b_b.latest_codes)
        assert sa.shape != sb.shape
        # stop A only, B keeps capturing | ZH: 停 A 不影响 B
        stop_board(e, b_a)
        seq_b_before = b_b.latest_seq
        frames_b_before = b_b.frames_total
        assert b_b.state == "capturing"
        assert loop_engine(e, lambda: b_b.frames_total >= frames_b_before + 3, 5.0)
        assert b_b.state == "capturing" and b_b.latest_seq != seq_b_before
        assert len((e.boards[b_a.key].ports or {})) >= 1
        sa_after = geo_a.to_sensor(b_a.latest_codes)
        assert sa_after.shape == (9, 9)
        stop_board(e, b_b)
        # recording/geometry for B only references B | ZH: 各自录制上下文独立
        cmds_a, cmds_b = cmd_count(e, b_a), cmd_count(e, b_b)
        assert cmds_a[P.START] == 1 and cmds_a[P.STOP] == 1
        assert cmds_b[P.START] == 1 and cmds_b[P.STOP] == 1
        return {"boards": [b_a.uid_hex[-4:], b_b.uid_hex[-4:]], "rates_ack": [b_a.session.mhz_ack if b_a.session else 100000, b_b.session.mhz_ack if b_b.session else 50000],
                "shapes": [[9, 9], [8, 10]], "unused": [geo_a.unused_points, geo_b.unused_points],
                "stopped_a_kept_b_running": True, "commands": {"a": cmds_a, "b": cmds_b}}
    finally:
        e.shutdown()


def _read_wide_csv(path):
    """ZH: 读取宽表 CSV（utf-8-sig / CRLF）返回 (表头, 数据行)。 EN: Read a wide CSV (utf-8-sig / CRLF) and return (header, data rows)."""
    with open(path, "r", encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.reader(fh))
    return rows[0], rows[1:]


def test_csv_replay_trend_selection_and_old_records():
    """ZH: CSV/回放/趋势/选点/热图坐标一致：9x9 默认导出 86 列（81 点+5 公共），板端诊断 149 列（144+5）；旧 12x12 无映射记录默认 149 列恒等；空选/未确定/只读。 EN: CSV/replay/trend/selection/heatmap coordinate consistency: 9x9 default export 86 columns (81 points + 5 common), board diagnostic 149 (144 + 5); old 12x12 record without mapping defaults to 149 identity columns; incomplete/undetermined handling and read-only behavior."""
    td = tempfile.TemporaryDirectory(prefix="wb13_csv_")
    e = None
    rec = rec_old = None
    source = source_old = None
    try:
        e, boards = make_board_engine(lambda: S.make_l1(uid=bytes([0x72]) * 12, roles=(1,)), expected_boards=1)
        b = boards[0]
        geo = example_geo()
        assert G.COMMON_EXPORT_COLUMNS == tuple(CSV.FRAME_KEYS)
        b.wiring_active = geo.to_snapshot()
        start_board(e, b, mhz=100000)
        assert loop_engine(e, lambda: b.frames_total >= 3, 5.0)
        rec = record_some(e, b, Path(td.name) / "rec_sparse", frames=5)
        b.wiring_active = None
        rec_old = record_some(e, b, Path(td.name) / "rec_legacy", frames=3)
        stop_board(e, b)
        e.shutdown()
        e = None
        assert isinstance(rec.manifest.get("wiring"), dict), "lead recorder patch must persist wiring"
        rec_geo = G.geometry_for_record(rec)
        assert (rec_geo.sensor_rows, rec_geo.sensor_cols) == (9, 9)
        export_dir = Path(td.name) / "exports"
        export_dir.mkdir()
        source = CSV.open_record_source(rec.path)
        # --- default sensor export: 9x9 = 81 points + 5 common = 86 columns | ZH: 默认 86 列
        sel_sensor = CSV.Selection(content="full_array", layout="wide", measures=("ohm",), coordinate_space="sensor")
        plan = CSV.build_plan(source, sel_sensor)
        expected_cols = G.csv_expected_columns(geo)
        assert len(expected_cols) == 86 and G.csv_column_plan(geo)["total_columns"] == 86
        assert plan.rows == 9 and plan.cols == 9 and plan.points and len(plan.points) == 81
        assert plan.tables[0]["column_count"] == 86 and plan.column_count == 86
        assert plan.tables[0]["columns"] == expected_cols
        assert plan.coordinate_space == "sensor" and plan.mapping_applied is True
        assert plan.output_frames == rec.n and plan.data_rows == rec.n
        res_sensor = CSV.export_csv(source, sel_sensor, str(export_dir), "sensor_default")
        assert res_sensor.ok, (res_sensor.code, res_sensor.message)
        header, rows = _read_wide_csv(res_sensor.csv_paths[0])
        assert header == expected_cols and len(header) == 86 and len(rows) == rec.n
        col_idx = {name: i for i, name in enumerate(header)}
        point_cols = G.csv_point_columns(geo)
        assert len(point_cols) == 81 and point_cols[0] == "R01C01_ohm" and point_cols[-1] == "R09C09_ohm"
        for i, row in enumerate(rows):
            sens = geo.to_sensor(rec.codes(i))
            assert int(row[0]) == i
            for (r0, c0) in ((0, 0), (8, 8), (4, 4), (8, 0), (0, 8)):
                code = int(sens[r0, c0])
                assert row[col_idx[point_cols[r0 * 9 + c0]]] == CSV.format_ohm(r16.decode_ohms(code)), (i, r0, c0)
        # metadata | ZH: 元数据记录坐标系/映射/未接/指纹
        meta = CSV.load_export_manifest(res_sensor.csv_paths[0])
        assert meta is not None and meta["schema"] == CSV.SCHEMA
        rm = meta["record"]
        assert rm["coordinate_space"] == "sensor" and rm["mapping_applied"] is True
        assert rm["board_raw_size"] == {"rows": 12, "cols": 12}
        assert rm["output_size"] == {"rows": 9, "cols": 9} and rm["sensor_size"] == {"rows": 9, "cols": 9}
        assert rm["mapping"]["valid"] is True and rm["mapping"]["present"] is True
        assert rm["mapping"]["sensor_row_to_board_1based"] == EX_ROWS
        assert rm["mapping"]["sensor_col_to_board_1based"] == EX_COLS
        assert rm["mapping"]["unused_board_rows_1based"] == [6, 9, 11]
        assert rm["mapping"]["unused_board_cols_1based"] == [3, 8, 11]
        assert rm["mapping"]["raw_mapping_snapshot"]["fingerprint"] == geo.fingerprint
        assert rm["unused_vs_bad"]["unused_channels_excluded_from_sensor_output"] is True
        assert meta["export"]["raw_geometry"] == {"rows": 12, "cols": 12}
        assert meta["export"]["output_geometry"] == {"rows": 9, "cols": 9}
        # --- replay/trend/selection/hotmap consistency via the adapter | ZH: 回放/趋势/选点/热图一致
        flat_frame = rec.codes(rec.n - 1)
        hot = geo.to_sensor(flat_frame)
        for (sr, sc) in ((1, 1), (5, 5), (9, 9), (2, 8)):
            br, bc = geo.sensor_to_board(sr, sc)
            flat = geo.board_flat_index(sr, sc)
            assert flat == G.csv_point_board_flat(geo, sr - 1, sc - 1, "sensor")
            assert geo.board_to_sensor(br, bc) == (sr, sc)
            assert int(flat_frame[flat]) == int(hot[sr - 1, sc - 1])
            trend_raw = [int(rec.codes(j)[flat]) for j in range(rec.n)]
            trend_logical = [int(geo.to_sensor(rec.codes(j))[sr - 1, sc - 1]) for j in range(rec.n)]
            assert trend_raw == trend_logical
            col = point_cols[(sr - 1) * 9 + (sc - 1)]
            for i, row in enumerate(rows):
                assert row[col_idx[col]] == CSV.format_ohm(r16.decode_ohms(trend_raw[i]))
        # selection: 2 points, long layout | ZH: 选点导出与逻辑值一致
        sel_points = CSV.Selection(content="points", layout="long", points=[(0, 0), (8, 8)],
                                   measures=("ohm",), coordinate_space="sensor")
        plan_pts = CSV.build_plan(source, sel_points)
        assert plan_pts.output_frames == rec.n and plan_pts.data_rows == rec.n * 2
        assert plan_pts.column_count == 8  # 5 frame keys + row1 + col1 + resistance_ohm | ZH: 5 公共 + 行列 + 电阻
        res_pts = CSV.export_csv(source, sel_points, str(export_dir), "points_two")
        assert res_pts.ok, (res_pts.code, res_pts.message)
        header_pts, rows_pts = _read_wide_csv(res_pts.csv_paths[0])
        assert len(rows_pts) == rec.n * 2
        assert header_pts[5:] == ["row1", "col1", "resistance_ohm"]
        for i in range(rec.n):
            sens = geo.to_sensor(rec.codes(i))
            assert rows_pts[2 * i][5:7] == ["1", "1"]
            assert rows_pts[2 * i][7] == CSV.format_ohm(r16.decode_ohms(int(sens[0, 0])))
            assert rows_pts[2 * i + 1][5:7] == ["9", "9"]
            assert rows_pts[2 * i + 1][7] == CSV.format_ohm(r16.decode_ohms(int(sens[8, 8])))
        # --- board diagnostic export: 12x12 = 144 + 5 = 149 columns | ZH: 板端诊断 149 列
        sel_board_ohm = CSV.Selection(content="full_array", layout="wide", measures=("ohm",), coordinate_space="board")
        plan_board = CSV.build_plan(source, sel_board_ohm)
        assert plan_board.rows == 12 and plan_board.cols == 12
        assert plan_board.column_count == 149 and plan_board.tables[0]["column_count"] == 149
        assert plan_board.coordinate_space == "board_diagnostic" and plan_board.mapping_applied is False
        board_cols = G.csv_expected_columns(geo, "board")
        assert len(board_cols) == 149 and plan_board.tables[0]["columns"] == board_cols
        assert G.csv_column_plan(geo, "board")["total_columns"] == 149
        sel_board_code = CSV.Selection(content="full_array", layout="wide", measures=("code",), coordinate_space="board")
        res_board = CSV.export_csv(source, sel_board_code, str(export_dir), "board_diag")
        assert res_board.ok, (res_board.code, res_board.message)
        header_b, rows_b = _read_wide_csv(res_board.csv_paths[0])
        assert len(header_b) == 149 and header_b[0] == "frame_index" and header_b[5] == "R01C01_code" and header_b[-1] == "R12C12_code"
        assert len(rows_b) == rec.n
        unused_flats = [(br - 1) * 12 + (bc - 1) for br, bc in geo.unused_cells()[:6]]
        for i, row in enumerate(rows_b):
            raw = rec.codes(i)
            for flat in (0, 143) + tuple(unused_flats):
                assert int(row[5 + flat]) == int(raw[flat]), (i, flat)
        meta_b = CSV.load_export_manifest(res_board.csv_paths[0])
        assert meta_b is not None
        rmb = meta_b["record"]
        assert rmb["coordinate_space"] == "board_diagnostic" and rmb["mapping_applied"] is False
        assert rmb["mapping"]["sensor_row_to_board_1based"] == EX_ROWS
        assert rmb["mapping"]["unused_board_rows_1based"] == [6, 9, 11]
        assert rmb["unused_vs_bad"]["unused_channels_excluded_from_sensor_output"] is False
        wcodes = [w.get("code") for w in meta_b["export"]["warnings"]]
        assert "board_diagnostic_export" in wcodes
        # --- exact example frame: 86 vs 149 with corners 1056/1021 and raw unused | ZH: 精确帧角值与未接原码
        D_ex = example_codes("mixed", invalid_at=(4, 4))
        cfs = CSV.make_current_frame_source(D_ex.reshape(-1), rows=12, cols=12, seq=7, device_us=1234,
                                            frame_index=0, name="exact_example")
        sel_f = CSV.Selection(content="frame", layout="wide", measures=("ohm",), coordinate_space="sensor",
                              mapping=geo.to_snapshot())
        res_f = CSV.export_csv(cfs, sel_f, str(export_dir), "exact_frame_sensor")
        assert res_f.ok, (res_f.code, res_f.message)
        header_f, rows_f = _read_wide_csv(res_f.csv_paths[0])
        assert len(header_f) == 86 and len(rows_f) == 1
        row_f = rows_f[0]
        cmap_f = {name: i for i, name in enumerate(header_f)}
        assert row_f[cmap_f["R01C01_ohm"]] == CSV.format_ohm(r16.decode_ohms(1056))
        assert row_f[cmap_f["R09C09_ohm"]] == CSV.format_ohm(r16.decode_ohms(1021))
        assert row_f[cmap_f["R05C05_ohm"]] == ""
        sel_fb = CSV.Selection(content="frame", layout="wide", measures=("code",), coordinate_space="board",
                               mapping=geo.to_snapshot())
        res_fb = CSV.export_csv(cfs, sel_fb, str(export_dir), "exact_frame_board")
        assert res_fb.ok, (res_fb.code, res_fb.message)
        header_fb, rows_fb = _read_wide_csv(res_fb.csv_paths[0])
        assert len(header_fb) == 149 and len(rows_fb) == 1
        row_fb = rows_fb[0]
        cmap_b = {name: i for i, name in enumerate(header_fb)}
        assert int(row_fb[cmap_b["R05C09_code"]]) == 1056 and int(row_fb[cmap_b["R02C10_code"]]) == 1021
        assert int(row_fb[cmap_b["R06C03_code"]]) == int(D_ex[5, 2])
        assert int(row_fb[cmap_b["R01C01_code"]]) == int(D_ex[0, 0])
        # --- incomplete snapshot: sensor export refused, board diagnostic still works | ZH: 未确定快照
        inc_snap = {"board_rows": 12, "board_cols": 12, "sensor_rows": 9, "sensor_cols": 9,
                    "row_to_sensor": [2, 9, 4, 7, 1, None, 5, 8, None, None, None, None],
                    "col_to_sensor": [5, 2, None, 7, 8, 3, 6, None, 1, 9, None, 4],
                    "unused_board_rows": [6, 9], "undetermined_board_rows": [10, 11, 12],
                    "unused_board_cols": [3, 8, 11]}
        try:
            CSV.build_plan(cfs, CSV.Selection(content="full_array", layout="wide", measures=("ohm",),
                                              coordinate_space="sensor", mapping=inc_snap))
        except CSV.CsvExportError as exc:
            assert exc.code == "mapping_incomplete", exc.code
        else:
            raise AssertionError("incomplete mapping must not export in sensor coordinates")
        sel_inc_board = CSV.Selection(content="full_array", layout="wide", measures=("ohm",), coordinate_space="board",
                                      mapping=inc_snap)
        plan_inc = CSV.build_plan(cfs, sel_inc_board)
        assert plan_inc.rows == 12 and plan_inc.tables[0]["column_count"] == 149
        assert any(w.get("code") == "mapping_incomplete_board_diagnostic" for w in plan_inc.warnings)
        res_inc = CSV.export_csv(cfs, sel_inc_board, str(export_dir), "incomplete_board")
        assert res_inc.ok, (res_inc.code, res_inc.message)
        meta_inc = CSV.load_export_manifest(res_inc.csv_paths[0])
        assert meta_inc["record"]["mapping"]["undetermined_board_rows_1based"] == [10, 11, 12]
        assert meta_inc["record"]["mapping"]["unused_board_rows_1based"] == [6, 9]
        # --- old record without wiring: full 12x12 identity, default export 149 columns | ZH: 旧记录恒等 149 列
        source_old = CSV.open_record_source(rec_old.path)
        sel_old = CSV.Selection(content="full_array", layout="wide", measures=("ohm",), coordinate_space="sensor")
        plan_old = CSV.build_plan(source_old, sel_old)
        assert plan_old.rows == 12 and plan_old.cols == 12 and plan_old.column_count == 149
        assert plan_old.coordinate_space == "sensor_identity" and plan_old.mapping_applied is False
        res_old = CSV.export_csv(source_old, sel_old, str(export_dir), "legacy_identity")
        assert res_old.ok, (res_old.code, res_old.message)
        header_old, rows_old = _read_wide_csv(res_old.csv_paths[0])
        assert len(header_old) == 149 and len(rows_old) == rec_old.n
        assert header_old[5] == "R01C01_ohm" and header_old[-1] == "R12C12_ohm"
        for i, row in enumerate(rows_old):
            raw = rec_old.codes(i)
            for flat in (0, 63, 143):
                assert row[5 + flat] == CSV.format_ohm(r16.decode_ohms(int(raw[flat]))), (i, flat)
        meta_old = CSV.load_export_manifest(res_old.csv_paths[0])
        rmo = meta_old["record"]
        assert rmo["coordinate_space"] == "sensor_identity" and rmo["mapping_applied"] is False
        assert rmo["mapping"]["present"] is False and "no mapping snapshot recorded" in str(rmo["mapping"].get("note", ""))
        assert rmo["output_size"] == {"rows": 12, "cols": 12}
        # temporary reinterpretation on old record via injected mapping | ZH: 旧档副本临时注入映射
        sel_inj = CSV.Selection(content="full_array", layout="wide", measures=("ohm",), coordinate_space="sensor",
                                mapping=geo.to_snapshot())
        plan_inj = CSV.build_plan(source_old, sel_inj)
        assert plan_inj.rows == 9 and plan_inj.cols == 9 and plan_inj.column_count == 86
        assert plan_inj.mapping_applied is True
        # helper consistency | ZH: 辅助函数一致性
        assert G.csv_selection_kwargs(geo, "sensor") == {"coordinate_space": "sensor", "mapping": geo.to_snapshot()}
        assert G.csv_selection_kwargs(geo, "board") == {"coordinate_space": "board", "mapping": geo.to_snapshot()}
        em = G.csv_export_metadata(geo, "sensor")
        assert em["point_columns"] == 81 and em["total_columns"] == 86 and em["raw_frame"]["wire_bytes"] == 306
        assert em["unused_board_rows_1based"] == [6, 9, 11] and em["mapping_fingerprint"] == geo.fingerprint
        fake_source = SimpleNamespace()
        assert G.attach_export_mapping(fake_source, geo) is fake_source
        assert fake_source.export_mapping["fingerprint"] == geo.fingerprint
        assert G.csv_export_metadata(geo, "board")["total_columns"] == 149
        return {"sensor_columns": 86, "board_columns": 149, "frames": rec.n, "legacy_frames": rec_old.n,
                "sensor_export": res_sensor.csv_paths[0].split("\\")[-1],
                "metadata_coordinate_space": rm["coordinate_space"],
                "metadata_unused_rows": rm["mapping"]["unused_board_rows_1based"],
                "metadata_unused_cols": rm["mapping"]["unused_board_cols_1based"],
                "corners_csv": [row_f[cmap_f["R01C01_ohm"]], row_f[cmap_f["R09C09_ohm"]]],
                "unused_raw_preserved_in_diagnostic": True,
                "legacy_default_columns": len(header_old),
                "incomplete_sensor_refused": "mapping_incomplete",
                "incomplete_board_columns": 149,
                "old_record_injected_columns": 86}
    finally:
        for _src in (source, source_old):
            try:
                if _src is not None:
                    _src.close()
            except Exception:
                pass
        for _handle in (rec, rec_old):
            try:
                if _handle is not None:
                    _handle.close()
            except Exception:
                pass
        if e is not None:
            e.shutdown()
        td.cleanup()


def _spread(color) -> int:
    """ZH: RGB 最大通道差（判断灰显程度）。 EN: Max RGB channel spread (for greyness checks)."""
    return max(color.red(), color.green(), color.blue()) - min(color.red(), color.green(), color.blue())


def test_board_raw_ui_readonly_diagnostic():
    """ZH: 只读板端诊断 UI：中英/浅紫/石墨 12x12 矩阵、未接灰显、原码/质量、选中格详情、坏点/未接读数/轴交换提示、无采集按钮与命令、截图。 EN: Read-only board diagnostic UI: zh/en + lavender/graphite 12x12 matrix, grey unused cells, raw code/quality, selected-cell details, bad/unused-reading/axis-swap notes, no acquisition buttons/commands, screenshots."""
    import arrayreader.ui.board_raw_dialog as BRD
    module_src = Path(BRD.__file__).read_text(encoding="utf-8")
    assert "from ..engine" not in module_src and "start_capture" not in module_src and "stop_capture" not in module_src
    assert "from .. import protocol" not in module_src and "RecordingWriter" not in module_src
    SHOTS.mkdir(parents=True, exist_ok=True)
    geo = example_geo()
    D = example_codes("mixed", invalid_at=(4, 4))
    diag = geo.board_diagnostic(D)
    status = diag.status_matrix()
    bad_cells = [(r, c) for r in range(12) for c in range(12) if status[r][c] == "used_bad"]
    unused_active = [(r, c) for r in range(12) for c in range(12) if status[r][c] == "unused_active"]
    assert len(bad_cells) == 1 and bad_cells[0] == (geo.sensor_to_board(5, 5)[0] - 1, geo.sensor_to_board(5, 5)[1] - 1)
    assert len(unused_active) == 33 and (0, 2) in unused_active
    ua_r, ua_c = unused_active[0]
    themes = TH.load_all()
    assert "lavender" in themes and "graphite" in themes
    shots = []
    try:
        for lang, tid in (("zh-CN", "lavender"), ("en-US", "graphite")):
            set_language(lang)
            colors = dict(themes[tid]["colors"])
            dlg = BoardRawDialog(None, geometry=geo, raw_codes=D, board_label="L1", sensor_label="S09",
                                 theme_colors=colors)
            dlg.resize(1120, 780)
            dlg.show()
            dlg.retranslate()
            pump(0.15)
            assert dlg.read_only is True and dlg.view.read_only is True
            assert dlg.command_names() == () and dlg.view.command_names() == ()
            assert not hasattr(dlg, "engine") and not hasattr(dlg.view, "engine")
            buttons = [b.text() for b in dlg.findChildren(QPushButton)]
            assert buttons == [str(_tr("ui.board_raw.close"))], buttons
            for text in buttons:
                assert "START" not in text.upper() and "STOP" not in text.upper() and "开始" not in text and "停止" not in text
            assert dlg.windowTitle() == str(_tr("ui.board_raw.title"))
            title = dlg.view.title_label.text()
            badge = dlg.view.badge_label.text()
            subtitle = dlg.view.subtitle_label.text()
            assert title == str(_tr("ui.board_raw.title"))
            assert "START/STOP" in badge and ("只读" in badge or "Read-only" in badge)
            assert "12×12" in subtitle and "9×9" in subtitle and "81" in subtitle and "S09" in subtitle, subtitle
            assert dlg.matrix.diag is not None and dlg.matrix.diag.row_count == 12
            assert dlg.matrix.geometry is not None and (dlg.matrix.geometry.sensor_rows, dlg.matrix.geometry.sensor_cols) == (9, 9)
            # grey unused cells | ZH: 未接格灰显
            unused_fill = dlg.matrix.cell_fill(ua_r, ua_c)
            used_fill = dlg.matrix.cell_fill(4, 8)
            assert _spread(unused_fill) <= 30, (lang, tid, unused_fill.name())
            assert unused_fill.name() != used_fill.name()
            for (r, c) in [(ua_r, ua_c), (5, 2), (8, 7), (10, 10), (8, 4)]:
                assert dlg.matrix.cell_status(r, c) in ("unused", "unused_active")
                assert _spread(dlg.matrix.cell_fill(r, c)) <= 30
            assert dlg.matrix.cell_status(4, 8) == "used_ok"
            assert dlg.matrix.cell_status(bad_cells[0][0], bad_cells[0][1]) == "used_bad"
            assert "12×12" in dlg.view.matrix_title.text()
            # click used corner R5/C9 -> sensor R1/C1, raw 1056 | ZH: 点击已接角落
            rect = dlg.matrix.cell_rect(4, 8)
            QTest.mouseClick(dlg.matrix, Qt.LeftButton, Qt.NoModifier, rect.center().toPoint())
            pump(0.08)
            cell = dlg.matrix.selected_cell()
            assert (cell["board_row"], cell["board_col"]) == (5, 9) and cell["code"] == 1056
            assert (cell["sensor_row"], cell["sensor_col"]) == (1, 1)
            assert dlg.view.detail_board.text() == str(_tr("ui.board_raw.cell_board", row=5, col=9))
            assert dlg.view.detail_mapping.text() == str(_tr("ui.board_raw.cell_sensor", row=1, col=1))
            assert "1056" in dlg.view.detail_code.text() and "132" in dlg.view.detail_ohm.text()
            assert dlg.view.detail_note.text() == str(_tr("ui.board_raw.cell_ok"))
            assert not dlg.view.detail_review.isVisible()
            # click unused with valid reading R6/C3 | ZH: 点击有读数的未接格
            QTest.mouseClick(dlg.matrix, Qt.LeftButton, Qt.NoModifier, dlg.matrix.cell_rect(ua_r, ua_c).center().toPoint())
            pump(0.08)
            cell_u = dlg.matrix.selected_cell()
            assert cell_u["unused"] is True and cell_u["status"] == "unused_active" and cell_u["review_suggested"] is True
            assert cell_u["bad"] is False and cell_u["sensor_row"] is None
            assert dlg.view.detail_mapping.text() == str(_tr("ui.board_raw.cell_unused"))
            assert dlg.view.detail_note.text() == str(_tr("ui.board_raw.cell_unused_active"))
            assert dlg.view.detail_review.isVisible() and dlg.view.detail_review.text() == str(_tr("ui.board_raw.cell_review"))
            assert dlg.view.review_label.isVisible()
            n_ok = diag.summary()["unused_ok_count"]
            assert str(n_ok) in dlg.view.review_label.text() and n_ok == 33, (n_ok, dlg.view.review_label.text())
            # click bad logical point | ZH: 点击逻辑坏点
            br, bc = bad_cells[0]
            QTest.mouseClick(dlg.matrix, Qt.LeftButton, Qt.NoModifier, dlg.matrix.cell_rect(br, bc).center().toPoint())
            pump(0.08)
            cell_b = dlg.matrix.selected_cell()
            assert cell_b["bad"] is True and cell_b["used"] is True and cell_b["status"] == "used_bad"
            assert cell_b["sensor_row"] is not None and cell_b["sensor_col"] is not None
            assert dlg.view.detail_note.text() == str(_tr("ui.board_raw.cell_bad"))
            assert dlg.view.detail_note.objectName() == "brError"
            assert dlg.view.detail_ohm.text() == "" and dlg.view.detail_ohm.isHidden()
            assert dlg.view.summary_label.text().count("81") >= 1
            # keyboard navigation | ZH: 方向键只读选点
            dlg.matrix.select(0, 0)
            dlg.matrix.setFocus()
            QTest.keyClick(dlg.matrix, Qt.Key_Right)
            QTest.keyClick(dlg.matrix, Qt.Key_Down)
            pump(0.06)
            assert (dlg.matrix.sel_r, dlg.matrix.sel_c) == (1, 1)
            # rendered pixels: unused cell grey-ish, used corner different | ZH: 渲染像素检查
            image = dlg.matrix.grab().toImage()
            upos = dlg.matrix.cell_rect(ua_r, ua_c).center().toPoint()
            cpos = dlg.matrix.cell_rect(4, 8).center().toPoint()
            px_u = image.pixelColor(upos)
            px_c = image.pixelColor(cpos)
            assert _spread(px_u) <= 40, (lang, tid, px_u.name())
            assert px_u.name() != px_c.name()
            # screenshots: selected unused reading cell (clear notes) | ZH: 截图
            QTest.mouseClick(dlg.matrix, Qt.LeftButton, Qt.NoModifier, dlg.matrix.cell_rect(ua_r, ua_c).center().toPoint())
            pump(0.1)
            shot = SHOTS / f"13_board_raw_{lang}_{tid}.png"
            assert dlg.grab().save(str(shot))
            shots.append(shot.name)
            if lang == "zh-CN":
                dlg.resize(820, 580)
                pump(0.12)
                shot_n = SHOTS / "13_board_raw_zh-CN_lavender_narrow.png"
                assert dlg.grab().save(str(shot_n))
                shots.append(shot_n.name)
                dlg.resize(1120, 780)
                pump(0.08)
                # live language switch | ZH: 语言切换重译
                set_language("en-US")
                dlg.retranslate()
                pump(0.08)
                assert dlg.view.title_label.text() == str(_tr("ui.board_raw.title"))
                assert "Raw board matrix" in dlg.view.title_label.text()
                assert dlg.view.detail_review.isVisible()
                set_language("zh-CN")
                dlg.retranslate()
                pump(0.08)
                assert "板端原始阵列" in dlg.view.title_label.text()
                # theme switch | ZH: 主题切换后未接仍灰显
                dlg.set_theme_colors(themes["graphite"]["colors"])
                pump(0.1)
                dark_unused = dlg.matrix.cell_fill(ua_r, ua_c)
                assert _spread(dark_unused) <= 30 and dark_unused.name() != unused_fill.name()
                shot_t = SHOTS / "13_board_raw_zh-CN_theme_switch_graphite.png"
                assert dlg.grab().save(str(shot_t))
                shots.append(shot_t.name)
                dlg.set_theme_colors(colors)
                pump(0.08)
            dlg.close()
            dlg.deleteLater()
            pump(0.08)
        # axis-swap note and labels | ZH: 轴交换提示
        set_language("zh-CN")
        gsw = G.validate_geometry_spec(G.build_sensor_order_spec(12, 12, [3, 9, 1, 12, 5, 7, 2, 10, 4],
                                                                  [8, 2, 11, 1, 6, 12, 4, 10], axis_swap=True,
                                                                  sensor_rows=9, sensor_cols=8, name="swap_ui"))
        dsw = gsw.board_diagnostic(D)
        assert dsw.row_labels[0]["sensor_axis"] == "col" and dsw.row_labels[0]["sensor_label"].startswith("C")
        assert dsw.col_labels[0]["sensor_axis"] == "row" and dsw.col_labels[0]["sensor_label"].startswith("R")
        dlg_sw = BoardRawDialog(None, geometry=gsw, raw_codes=D, board_label="L1", sensor_label="S09",
                                theme_colors=dict(themes["lavender"]["colors"]))
        dlg_sw.resize(1120, 780)
        dlg_sw.show()
        dlg_sw.retranslate()
        pump(0.12)
        assert not dlg_sw.view.axis_note.isHidden() and "轴交换" in dlg_sw.view.axis_note.text()
        assert "9×8" in dlg_sw.view.subtitle_label.text()
        shot_sw = SHOTS / "13_board_raw_swapped_9x8_zh-CN_lavender.png"
        assert dlg_sw.grab().save(str(shot_sw))
        shots.append(shot_sw.name)
        # embeddable panel inside a plain host widget (no dialog chrome) | ZH: 可嵌入组件
        from PySide6.QtWidgets import QVBoxLayout
        host = QWidget()
        hl = QVBoxLayout(host)
        panel = BoardRawDiagnosticWidget(host, geometry=geo, raw_codes=D, board_label="L1", sensor_label="S09",
                                         theme_colors=dict(themes["lavender"]["colors"]))
        hl.addWidget(panel)
        host.resize(1000, 700)
        host.show()
        pump(0.12)
        assert panel.read_only and panel.command_names() == ()
        assert panel.matrix.diag is not None and panel.matrix.diag.summary()["unused_cells"] == 63
        shot_host = SHOTS / "13_board_raw_embedded_widget_zh-CN_lavender.png"
        assert host.grab().save(str(shot_host))
        shots.append(shot_host.name)
        host.close()
        host.deleteLater()
        # empty state | ZH: 空态
        empty = BoardRawDiagnosticWidget(None, theme_colors=dict(themes["lavender"]["colors"]))
        empty.set_data(None)
        pump(0.05)
        assert empty.matrix.diag is None and empty.matrix.empty_text == str(_tr("ui.board_raw.empty"))
        empty.deleteLater()
        dlg_sw.close()
        dlg_sw.deleteLater()
        pump(0.08)
        return {"shots": shots, "unused_ok_count": 33, "colors": {"lavender_unused": unused_fill.name()},
                "buttons": ["close only"], "axis_swap_note": True, "read_only": True,
                "detail_checks": ["corner 1056 -> sensor R1/C1", "unused R6/C3 review only", "bad point stays logical"]}
    finally:
        set_language("zh-CN")


def test_board_raw_i18n_keys():
    """ZH: 新 i18n 键：模块引用的 ui.board_raw.* 与 keys JSON 在中英词表齐全、占位符一致。 EN: New i18n keys: every ui.board_raw.* key referenced by the module and keys JSON exists in zh/en catalogs with matching placeholders."""
    import re
    from arrayreader import i18n as I18N
    keys_path = ROOT / "08_验证" / "待复验" / "工作台交互与传感器库01" / "13_小阵列适配" / "i18n_keys_added.json"
    keys_doc = json.loads(keys_path.read_text(encoding="utf-8"))
    zh = json.loads((SRC / "arrayreader" / "i18n_data" / "zh-CN.json").read_text(encoding="utf-8"))["messages"]
    en = json.loads((SRC / "arrayreader" / "i18n_data" / "en-US.json").read_text(encoding="utf-8"))["messages"]
    missing_zh = sorted(k for k in keys_doc if k not in zh)
    missing_en = sorted(k for k in keys_doc if k not in en)
    assert not missing_zh and not missing_en, (missing_zh, missing_en)
    module_src = (SRC / "arrayreader" / "ui" / "board_raw_dialog.py").read_text(encoding="utf-8")
    referenced = sorted(set(re.findall(r"ui\.board_raw\.[a-z0-9_]+", module_src)))
    assert referenced, "no ui.board_raw keys referenced"
    assert all(k in zh and k in en for k in referenced), [k for k in referenced if k not in zh or k not in en]
    assert all(k in keys_doc for k in referenced), [k for k in referenced if k not in keys_doc]
    placeholders = {}
    for key, pair in keys_doc.items():
        pz = I18N.placeholder_names(pair["zh"])
        pe = I18N.placeholder_names(pair["en"])
        assert pz == pe, (key, pz, pe)
        placeholders[key] = sorted(pz)
        assert zh[key] == pair["zh"] and en[key] == pair["en"]
        assert str(zh[key]).strip() and str(en[key]).strip()
    assert len(keys_doc) >= 37
    set_language("en-US")
    en_title = str(_tr("ui.board_raw.title"))
    en_badge = str(_tr("ui.board_raw.badge"))
    set_language("zh-CN")
    zh_title = str(_tr("ui.board_raw.title"))
    zh_badge = str(_tr("ui.board_raw.badge"))
    assert en_title != zh_title and en_badge != zh_badge
    return {"keys": len(keys_doc), "referenced": len(referenced), "missing_zh": missing_zh, "missing_en": missing_en,
            "placeholders_match": True, "sample": {"title_zh": zh_title, "title_en": en_title}}


def test_real_wiring_map_and_gesture_candidate_adapter():
    """ZH: 与真实 wiring_map 联调：WiringMap/WiringSnapshot 正常映射、L1 INFO 兼容、方形轴交换、gesture→WiringMap→几何、manifest→CSV 86 列；记录矩形轴交换兼容性。 EN: Integration with the real wiring_map: WiringMap/WiringSnapshot normal mapping, L1 INFO compatibility, square axis swap, gesture->WiringMap->geometry, manifest->CSV 86 columns; records rectangular-swap compatibility."""
    try:
        from arrayreader import wiring_map as WM
        from arrayreader import wiring_gesture as WG
    except Exception as exc:
        return {"skipped": "wiring_map/wiring_gesture unavailable: " + str(exc)}
    geo = example_geo()
    td = tempfile.TemporaryDirectory(prefix="wb13_wm_")
    e = None
    rec = None
    source = None
    try:
        m = WM.WiringMap.from_1based(list(geo.row_to_sensor), list(geo.col_to_sensor), board="L1", sensor_rows=9, sensor_cols=9)
        snap = m.snapshot()
        gm = G.geometry_from_wiring_map(m)
        gs = G.geometry_from_wiring_map(snap)
        assert gm.sensor_row_to_board == geo.sensor_row_to_board and gm.sensor_col_to_board == geo.sensor_col_to_board
        assert gm.unused_rows == geo.unused_rows and gm.unused_cols == geo.unused_cols
        assert gm.fingerprint == gs.fingerprint and gm.source == "wiring_map"
        # our own snapshot is also accepted by wiring_map.WiringMap round-trip | ZH: 几何快照可被 wiring_map 还原
        back = WM.WiringMap.from_snapshot(geo.to_snapshot())
        assert back.sensor_rows == 9 and back.sensor_cols == 9 and list(back.unused_rows) == [5, 8, 10]
        assert [None if v is None else int(v) + 1 for v in back.row_to_sensor] == list(geo.row_to_sensor)
        assert [None if v is None else int(v) + 1 for v in back.col_to_sensor] == list(geo.col_to_sensor)
        snap["schema"] == "arrayreader.wiring.snapshot.v1"
        assert len(snap.get("channels") or []) == 24
        e, boards = make_board_engine(lambda: S.make_l1(uid=bytes([0x93]) * 12, roles=(1,)), expected_boards=1)
        b = boards[0]
        info = b.info
        gi = G.geometry_from_wiring_map(m, info=info)
        assert gi.sensor_points == 81 and gi.unused_rows == geo.unused_rows and gi.board.get("uid_hex") == info.uid_hex
        compat = G.check_geometry_compatibility(snap, info=info)
        assert compat["ok"] is True, compat["reasons"]
        assert compat["checks"]["board_geometry_matches"] and compat["checks"]["board_role_matches"]
        # real snapshot flows through b.wiring_active -> manifest -> replay -> CSV/geometry | ZH: 真实快照走录制与 CSV
        b.wiring_active = snap
        start_board(e, b, mhz=100000)
        assert loop_engine(e, lambda: b.frames_total >= 2, 5.0)
        rec = record_some(e, b, Path(td.name) / "rec_wm", frames=3)
        stop_board(e, b)
        assert rec.manifest["wiring"]["schema"] == "arrayreader.wiring.snapshot.v1"
        assert rec.manifest["wiring"].get("mapping_id") == snap.get("mapping_id")
        rec_geo = G.geometry_for_record(rec)
        assert rec_geo.sensor_row_to_board == geo.sensor_row_to_board and rec_geo.unused_rows == (6, 9, 11)
        assert rec_geo.sensor_points == 81 and rec_geo.source == "manual"
        source = CSV.open_record_source(rec.path)
        plan = CSV.build_plan(source, CSV.Selection(content="full_array", layout="wide", measures=("ohm",), coordinate_space="sensor"))
        assert plan.rows == 9 and plan.cols == 9 and plan.column_count == 86 and plan.mapping_applied is True
        expected_cols = G.csv_expected_columns(geo)
        assert plan.tables[0]["columns"] == expected_cols
        # square swapped WiringMap | ZH: 方形轴交换
        sw = G.validate_geometry_spec(G.build_sensor_order_spec(12, 12, [1, 2, 3, 4, 5, 6, 7, 8, 9],
                                                                 [12, 11, 10, 9, 8, 7, 6, 5, 4], axis_swap=True,
                                                                 sensor_rows=9, sensor_cols=9))
        msw = WM.WiringMap.from_1based(list(sw.row_to_sensor), list(sw.col_to_sensor), board="L1",
                                       sensor_rows=9, sensor_cols=9, axis_swap=True)
        gsw = G.geometry_from_wiring_map(msw)
        assert gsw.axis_swap is True and (gsw.sensor_rows, gsw.sensor_cols) == (9, 9)
        assert gsw.sensor_row_to_board == sw.sensor_row_to_board and gsw.sensor_col_to_board == sw.sensor_col_to_board
        # gesture candidate -> WiringMap -> geometry | ZH: 划线候选链路
        cand = WG.WiringCandidate(board_rows=12, board_cols=12, sensor_rows=9, sensor_cols=9,
                                  row_to_sensor=tuple(geo.row_to_sensor), col_to_sensor=tuple(geo.col_to_sensor),
                                  mapping_complete=True)
        mg = WM.mapping_from_gesture_candidate(cand, board="L1", confirm_unused=True)
        gg = G.geometry_from_wiring_map(mg)
        assert gg.sensor_row_to_board == geo.sensor_row_to_board and gg.unused_rows == (6, 9, 11)
        # rectangular swap: our adapter accepts; wiring_map currently rejects (reported) | ZH: 矩形轴交换
        rect = G.validate_geometry_spec(G.build_sensor_order_spec(12, 12, [3, 9, 1, 12, 5, 7, 2, 10, 4],
                                                                    [8, 2, 11, 1, 6, 12, 4, 10], axis_swap=True,
                                                                    sensor_rows=9, sensor_cols=8))
        rect_wm_ok = True
        rect_wm_err = ""
        try:
            mrect = WM.WiringMap.from_1based(list(rect.row_to_sensor), list(rect.col_to_sensor), board="L1",
                                             sensor_rows=9, sensor_cols=8, axis_swap=True)
            grect = G.geometry_from_wiring_map(mrect)
            assert grect.sensor_row_to_board == rect.sensor_row_to_board and grect.sensor_col_to_board == rect.sensor_col_to_board
        except Exception as exc:
            rect_wm_ok = False
            rect_wm_err = f"{type(exc).__name__}: {str(exc)[:180]}"
        return {"wiring_map": True, "snapshot_schema": snap["schema"], "board_id": snap.get("board_id"),
                "channels": len(snap.get("channels") or []), "l1_info_compatible": True,
                "manifest_wiring_mapping_id": rec.manifest["wiring"].get("mapping_id"),
                "geometry_fingerprint": gm.fingerprint,
                "manifest_plan_columns": 86, "square_swap_ok": True, "gesture_candidate_ok": True,
                "rect_swap_wiring_map_accepted": rect_wm_ok, "rect_swap_wiring_map_error": rect_wm_err}
    finally:
        for _h in (source, rec):
            try:
                if _h is not None:
                    _h.close()
            except Exception:
                pass
        if e is not None:
            e.shutdown()
        td.cleanup()


def main():
    """ZH: 运行全部 13 小阵列用例，写出结果 JSON 与截图清单。 EN: Run all task-13 cases and write the result JSON and screenshot list."""
    global SHOTS
    OUT.mkdir(parents=True, exist_ok=True)
    SHOTS = OUT / "screenshots"
    SHOTS.mkdir(parents=True, exist_ok=True)
    from arrayreader.version import APP_VERSION
    cases = (
        ("exact_acceptance_example", test_exact_acceptance_example),
        ("templates_first9_pin_reverse_nonsquare_random", test_templates_first9_pin_reverse_nonsquare_random),
        ("axis_swap_rectangular_and_capacity", test_axis_swap_rectangular_and_capacity),
        ("board_info_role_and_bidir", test_board_info_role_and_bidir),
        ("rejections_duplicates_undetermined_role", test_rejections_duplicates_undetermined_role),
        ("crop_vs_unused_vs_bad", test_crop_vs_unused_vs_bad),
        ("wiring_candidate_and_map_adapters", test_wiring_candidate_and_map_adapters),
        ("gesture_timing_uses_actual_crossed_lines", test_gesture_timing_uses_actual_crossed_lines),
        ("engine_raw_306_rate_and_wiring_snapshot", test_engine_raw_306_rate_and_wiring_snapshot),
        ("two_boards_independent", test_two_boards_independent),
        ("csv_replay_trend_selection_and_old_records", test_csv_replay_trend_selection_and_old_records),
        ("real_wiring_map_and_gesture_candidate_adapter", test_real_wiring_map_and_gesture_candidate_adapter),
        ("board_raw_ui_readonly_diagnostic", test_board_raw_ui_readonly_diagnostic),
        ("board_raw_i18n_keys", test_board_raw_i18n_keys),
    )
    for name, fn in cases:
        note(name, fn)
    ok = all(v["passed"] for v in RES.values())
    screens = sorted(p.name for p in SHOTS.glob("*.png"))
    out = {
        "ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES),
        "app_version": APP_VERSION, "platform": os.environ.get("QT_QPA_PLATFORM", "offscreen"),
        "qt": "offscreen", "language": "zh-CN/en-US", "themes": ["lavender", "graphite"],
        "window_logical": [[1120, 780], [820, 580], [1000, 700]], "font_scale_percent": 100,
        "screenshots": screens, "results": RES,
        "feature": "13 large board (12x12) driving small array (9x9 etc.)",
        "recorder_wiring_field_present": (RES.get("engine_raw_306_rate_and_wiring_snapshot", {}).get("detail") or {}).get("recorder_wiring_field_present"),
    }
    (OUT / "small_array_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"],
                      "failed": [k for k, v in RES.items() if not v["passed"]], "screenshots": screens}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

