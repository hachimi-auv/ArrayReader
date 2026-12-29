"""ZH: 工作台交互与传感器库01 · 08 CSV 导出与长记录测试（纯核心 + 独立向导 UI + 主窗口集成 + 13 小阵列映射导出）。

覆盖：旧导出兼容、宽表/长表/网格、范围/抽取/回绕/缺帧/相同时间戳、录制时标定压力、温度事件、
分卷与按键还原、多表列拆分、Excel 限制确认、500Hz×1h 合成计数、真实盘写基准/内存/取消延迟、
估算/磁盘空间/写失败/提交冲突/源被修改/草稿生命周期/目标校验、元数据与公式注入/无本机路径、
中英文/主题数值独立、12×12 板接 9×9 样片默认 86 列 vs 显式板端诊断 149 列与映射/上下文元数据、
独立导出向导（来源摘要、草稿/当前帧、范围抽取、位置/估算/预览、后台进度/取消/结果、打开文件夹）、
真实 MainWindow 集成（双板/录制中导出不 STOP、不发布草稿、不改最近记录）与中英/窄屏/150%/深色截图。
所有写入仅在系统/测试临时目录内；不操作真实用户记录、设置、串口、更新或安装器。

EN: Workbench 01 · 08 CSV export & long recordings tests (pure core + standalone wizard UI + MainWindow
integration + 13 small-sensor-on-12x12 mapping export). All writes stay in temporary directories;
no real user records/settings/serial ports/updater/installer are touched.
"""
from __future__ import annotations

import csv
import errno
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")

HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
OUT = Path(os.environ.get("AR_WB08_OUT") or (ROOT / "08_验证" / "待复验" / "工作台交互与传感器库01" / "08_CSV导出"))
SHOTS = OUT / "screenshots"
SAMPLES = OUT / "samples"
sys.path.insert(0, str(SRC))

from arrayreader import protocol as P
from arrayreader import recorder as R
from arrayreader import recording_store as RS
from arrayreader import calibration as CAL
from arrayreader import csv_export as C
from arrayreader import r16
from arrayreader import i18n as I18N
import numpy as np

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

RES: dict = {}

# 13_A example: 1-based board logical indices per sensor row/column | ZH: 13_A 示例非连续接线（一基板端逻辑编号）
MAP_ROW = [5, 1, 12, 3, 7, 8, 4, 10, 2]
MAP_COL = [9, 2, 6, 12, 1, 7, 4, 5, 10]
UNUSED_R = [6, 9, 11]
UNUSED_C = [3, 8, 11]
CAL_POINTS = [[1.0, 0.0], [1000.0, 100.0], [5000.0, 300.0], [20000.0, 700.0]]


# ---------------------------------------------------------------------------
# Harness helpers | ZH: 测试辅助
# ---------------------------------------------------------------------------
def note(name, fn):
    t0 = time.perf_counter()
    try:
        detail = fn() or {}
        RES[name] = {"passed": True, "seconds": round(time.perf_counter() - t0, 3), "detail": detail}
        print("PASS", name, RES[name]["seconds"], flush=True)
        return detail
    except Exception as exc:
        RES[name] = {"passed": False, "seconds": round(time.perf_counter() - t0, 3),
                     "error": type(exc).__name__ + ": " + str(exc),
                     "trace": traceback.format_exc()[-7000:]}
        print("FAIL", name, RES[name]["error"], flush=True)
        print(RES[name]["trace"], flush=True)
        return None


def td(prefix="wb08_"):
    return tempfile.TemporaryDirectory(prefix=prefix, ignore_cleanup_errors=True)


def mkroot(prefix="wb08_"):
    "ZH: 创建独立临时根目录（mkdtemp 不会被对象回收立即删除）。 EN: Create an isolated temp root (mkdtemp is not auto-removed on GC)."
    return Path(tempfile.mkdtemp(prefix=prefix))


def tree_hash(root):
    root = Path(root)
    out = {}
    if not root.exists():
        return out
    for p in sorted(root.rglob("*")):
        if p.is_file():
            st = p.stat()
            out[p.relative_to(root).as_posix()] = (st.st_size, hashlib.sha256(p.read_bytes()).hexdigest())
    return out


def read_csv(path):
    with open(path, "r", encoding="utf-8-sig", newline="") as fh:
        return list(csv.reader(fh))


def read_bytes(path):
    return Path(path).read_bytes()


def list_temp_leftovers(parent):
    return [p.name for p in Path(parent).iterdir() if p.name.startswith(C.TMP_PREFIX) or p.name == C.LOCK_NAME]


def read_manifest(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# Synthetic recordings | ZH: 合成记录
# ---------------------------------------------------------------------------
def codes_for(i, rows=12, cols=12):
    "ZH: 每帧确定性码矩阵：含 0Ω、0.125Ω、R03C08、饱和/超范围/保留/无效码与室内标定范围内外值。 EN: Deterministic per-frame codes: 0 ohm, 0.125 ohm, R03C08, saturated/over-range/reserved/invalid and in/out-of-calibration values."
    c = np.full(rows * cols, 10341 + (i % 7), dtype="<u2")
    c[0] = 0            # 0 ohm valid
    c[1] = 1            # 0.125 ohm valid
    c[2] = 10341        # 1292.625 ohm
    c[3] = 11579        # 1447.375 ohm
    c[4] = 32000        # 4000 ohm
    c[5] = 53000        # 25000 ohm (above 20000 calibration range -> pressure blank)
    c[6] = 65000        # 100000000 ohm (ohm valid, pressure blank)
    c[-1] = 0xFFFF      # invalid
    c[-2] = 0xFFFD      # saturated
    c[-3] = 0xFFFE      # over_range
    c[-4] = 65001       # reserved
    c[2 * cols + 7] = 12000 + (i % 100)  # R03C08 -> 1500.0..1512.375 ohm
    if rows * cols > 32:
        c[7] = 59600    # 1000000 ohm (pressure blank)
    return c


def mapped_board_codes(i, rows=12, cols=12):
    "ZH: 13_A 示例板端码矩阵 D 的原码 = 1000 + 12*r0 + c0；未接行列混填普通值/无效/超范围；已用位置 board(1,9) 留一个无效点（传感器 9×9 的 S[2,1]）。 EN: 13_A board code matrix D = 1000 + 12*r0 + c0; unused rows/cols carry normal/invalid/over-range junk; one used board cell (1,9) is invalid (sensor S[2,1])."
    c = np.zeros(rows * cols, dtype="<u2")
    for r in range(rows):
        for cc in range(cols):
            c[r * cols + cc] = 1000 + 12 * r + cc
    junk = [5000, 0xFFFF, 0xFFFE, 0x7FFF, 10341]
    for r in range(rows):
        for cc in range(cols):
            if (r + 1) in UNUSED_R or (cc + 1) in UNUSED_C:
                c[r * cols + cc] = junk[(r + cc + i) % len(junk)]
    c[(1 - 1) * cols + (9 - 1)] = 0xFFFF if rows >= 1 and cols >= 9 else c[(1 - 1) * cols + (9 - 1)]
    return c


def mapping_snapshot(mapping_override=None, incomplete=False):
    m = dict(mapping_override or {})
    if not m:
        m = {"schema": "arrayreader.array_geometry.v1", "mapping_version": "m3", "version": "m3", "source": "manual",
             "board_rows": 12, "board_cols": 12, "sensor_rows": 9, "sensor_cols": 9, "axis_swap": False,
             "mapping_complete": not incomplete, "sensor_row_to_board": list(MAP_ROW), "sensor_col_to_board": list(MAP_COL),
             "unused_board_rows": list(UNUSED_R), "unused_board_cols": list(UNUSED_C), "direction": "FWD"}
    return m


def sensor_context_payload(mapping_raw, *, comp_enabled=False, sensor=None, profile=None, wiring=None, path=None):
    return {"schema": "arrayreader.sensor_context/1", "mapping": mapping_raw,
            "sensor": sensor or {"id": "S09", "short_id": "S09", "label": "样片 9x9", "rows": 9, "cols": 9, "model": "M9", "batch": "B1"},
            "profile": profile or {"id": "PROF-9", "version": "1.0", "name": "9x9 CTIA", "board_id": "L1"},
            "wiring": wiring or {"preset_id": "W-9", "version": "2", "connector": "FPC-9", "adapter": "ADP-9"},
            "path": path or {"cable_ohm": 0.8, "adapter_ohm": 0.2, "contact_ohm": 0.05, "status": "recorded_not_compensated"},
            "compensation": {"enabled": bool(comp_enabled), "model": "series_equiv" if comp_enabled else None, "version": "1.0" if comp_enabled else None},
            "curve": {"sensor_id": "S09", "version": "v2"}}


def make_rec(path, rows=12, cols=12, n=64, *, direction="FWD", sim=True, times=None, seqs=None, us=None,
             frames=None, temps=0, cal="default", mapping=None, mapping_ctx=None, alias="测试板A",
             uid="A1B2C3D4", key=None, session_extra=None, board_extra=None, cal_source_path=None):
    "ZH: 用真实 RecordingWriter 写一条合成记录（可选未接/坏点/映射快照/时间/序号/设备回绕/温度）。 EN: Write a synthetic recording with the real RecordingWriter (optional mapping snapshot/times/seqs/device wrap/temps)."
    ctx = {"app_version": "1.0.0-test",
           "board": {"key": key or (("sim:L1:" if sim else "L1:") + uid[-4:]), "model": 0xFF01 if sim else 1,
                     "uid_hex": uid, "alias": alias, "source": "sim" if sim else "real", "board_id": "L1"},
           "session": {"sid": 7, "boot": 123, "mode": 2, "single": False, "mhz_req": 500000, "mhz_ack": 500000,
                       "direction": direction, "direction_code": 1 if direction == "FWD" else 2, "owner_port": "sim",
                       "started_utc": "2026-12-29T07:00:00Z"},
           "info_by_role": {"1": {"rows": rows, "cols": cols, "data_len": 2 * rows * cols, "fmt": 0, "model": 1}},
           "components": {}}
    if session_extra:
        ctx["session"].update(session_extra)
    if board_extra:
        ctx["board"].update(board_extra)
    if cal == "default":
        ctx["calibration"] = {"sensor_id": "S09", "version": "v2", "unit_p": "kPa", "method": "pchip", "direction": direction,
                              "points": [list(p) for p in CAL_POINTS], "source": cal_source_path or r"C:\Users\secret\cal.csv",
                              "notes": "secret-note"}
    elif isinstance(cal, dict):
        ctx["calibration"] = cal
    elif cal is None:
        pass
    if mapping is True or mapping_ctx is not None:
        if mapping_override_or_ctx := (mapping_ctx if mapping_ctx is not None else sensor_context_payload(mapping_snapshot())):
            ctx["components"] = {"sensor_context": mapping_override_or_ctx}
    w = R.RecordingWriter(Path(path), ctx)
    base_mono = 1_000_000_000
    for i in range(n):
        t = (i * 2_000_000) if times is None else int(times[i])
        sq = i if seqs is None else int(seqs[i])
        u = ((i * 2000) & 0xFFFFFFFF) if us is None else int(us[i])
        if frames is not None:
            payload = frames(i).astype("<u2").tobytes()
        elif rows == 12 and cols == 12 and mapping is True:
            payload = mapped_board_codes(i, rows, cols).tobytes()
        else:
            payload = codes_for(i, rows, cols).tobytes()
        while getattr(w, "backlog", 0) > 4000:
            time.sleep(0.002)
        w.add_frame(P.Frame(P.DATA, sid=7, seq=sq, us=u, payload=payload),
                    base_mono + t, 1_700_000_000_000_000_000 + t)
    for j in range(temps):
        w.add_temp_event({"recv_mono_ns": base_mono + j * 100_000_000,
                          "recv_unix_ns": 1_700_000_000_000_000_000 + j * 100_000_000,
                          "frame_us": j * 100, "boot": 123,
                          "entries": [{"source_id": 0, "kind": 0, "status": 0, "value_centi": 2500 + j, "sample_us": j * 100, "age_us": 10},
                                      {"source_id": 1, "kind": 1, "status": 6, "value_centi": None, "sample_us": 0, "age_us": 99}]})
    w.close("synthetic-test")
    return Path(path)


def rec_open(path, **kw):
    return C.open_record_source(path, **kw)


def export(src, sel, out_dir, name, **kw):
    return C.export_csv(src, sel, out_dir, name, **kw)


def expected_pressure(ohm, method="pchip"):
    curve = CAL.Curve("S", "v2", "", "ohm", "kPa", "FWD", [(float(r), float(p)) for r, p in CAL_POINTS])
    val, _ = CAL.pressure_for_resistance(curve, float(ohm), method)
    return val


# ---------------------------------------------------------------------------
# Core: legacy exports | ZH: 核心 · 旧导出兼容
# ---------------------------------------------------------------------------
def case_core_old_exports():
    root = mkroot("wb08_old_")
    try:
        r12 = make_rec(root / "rec12", 12, 12, 256, temps=3, cal="default")
        r32 = make_rec(root / "rec32", 32, 32, 256, temps=3, cal="default")
        before12, before32 = tree_hash(r12), tree_hash(r32)
        out = root / "out"; out.mkdir()
        rec = R.Recording(r12)
        pth = R.export_point_csv(rec, 2, 7, out / "old_point12.csv")
        rec.close()
        rows_p = read_csv(pth)
        assert len(rows_p) - 1 == 256 and rows_p[0][:11] == ["frame", "seq", "t_us", "host_utc", "host_rel_s", "row1", "col1", "code", "resistance_ohm", "resistance_kohm", "quality"]
        assert read_bytes(pth)[:3] == b"\xef\xbb\xbf"
        rec = R.Recording(r32)
        pth32 = R.export_matrix_csv(rec, 0, out / "old_matrix32.csv")
        rec.close()
        rows32 = read_csv(pth32)
        assert len(rows32) - 1 == 1024 and rows32[0] == ["row1", "col1", "code", "resistance_ohm", "quality"]
        rec = R.Recording(r12)
        pthm = R.export_matrix_csv(rec, 5, out / "old_matrix12.csv")
        rec.close()
        assert len(read_csv(pthm)) - 1 == 144
        rec = R.Recording(r12)
        ptht = R.export_temp_csv(rec, out / "old_temp.csv")
        rec.close()
        rows_t = read_csv(ptht)
        assert len(rows_t) - 1 == 6 and len(rows_t[0]) == 11
        assert read_bytes(ptht)[:3] == b"\xef\xbb\xbf"
        curve = CAL.Curve("S09", "v2", "", "ohm", "kPa", "FWD", [(float(a), float(b)) for a, b in CAL_POINTS])
        curve_path = CAL.save_curve_csv(curve, out / "old_curve.csv")
        rows_c = read_csv(curve_path)
        assert rows_c[0] == ["resistance_ohm", "pressure_kpa", "direction", "sensor_id", "curve_version"] and len(rows_c) - 1 == len(CAL_POINTS)
        assert tree_hash(r12) == before12 and tree_hash(r32) == before32, "old exports must not modify the source record"
        return {"old_point_rows": 256, "old_matrix_rows": [144, 1024], "old_temp_rows": 6, "curve_rows": len(rows_c) - 1, "source_unchanged": True}
    finally:
        shutil.rmtree(root, ignore_errors=True)


# ---------------------------------------------------------------------------
# Core: wide format & alignment | ZH: 核心 · 宽表字段与对齐
# ---------------------------------------------------------------------------
def case_core_wide_alignment():
    root = mkroot("wb08_wide_")
    try:
        r12 = make_rec(root / "rec12", 12, 12, 256)
        r32 = make_rec(root / "rec32", 32, 32, 256)
        out = root / "out"; out.mkdir()
        src12 = rec_open(r12)
        src32 = rec_open(r32)
        # default ohm-only wide | ZH: 默认 Ω 宽表
        for src, rows_n, cols_n, exp_cols in ((src12, 12, 12, 149), (src32, 32, 32, 1029)):
            plan = C.build_plan(src, C.Selection())
            assert plan.column_count == exp_cols and plan.data_rows == 256 and plan.output_frames == 256, (plan.column_count, plan.data_rows)
            res = export(src, C.Selection(), out, f"wide_{rows_n}")
            assert res.ok and res.frames_exported == 256
            raw = read_bytes(out / f"wide_{rows_n}.csv")
            assert raw[:3] == b"\xef\xbb\xbf" and raw.count(b"\r\n") == 257 and raw.endswith(b"\r\n"), "BOM + CRLF per row"
            rows = read_csv(out / f"wide_{rows_n}.csv")
            assert len(rows) - 1 == 256 and len(rows[0]) == exp_cols
            assert rows[0][:5] == ["frame_index", "seq", "device_us_raw", "host_rel_s", "host_utc"]
            assert rows[0][5] == "R01C01_ohm" and rows[0][-1] == f"R{rows_n}C{cols_n}_ohm"
            w = CX_W(cols_n)
            r03c08 = f"R03C08_ohm"
            assert r03c08 in rows[0]
            col_r03c08 = rows[0].index(r03c08)
            spot = [(0, 0), (0, cols_n - 1), (rows_n - 1, 0), (rows_n - 1, cols_n - 1), (2, 7)]
            for i in (0, 1, 127, 255):
                row = rows[i + 1]
                codes = codes_for(i, rows_n, cols_n)
                assert row[0] == str(i) and row[1] == str(i) and row[2] == str(i * 2000)
                assert row[3] == C.format_rel_seconds(i * 2_000_000) == f"{i * 0.002:.6f}"
                assert row[4] == C.format_iso_utc_ns(1_700_000_000_000_000_000 + i * 2_000_000)
                for rr, cc in spot:
                    exp = C.format_ohm(float(r16.R16_LUT[int(codes[rr * cols_n + cc])]))
                    got = row[5 + rr * cols_n + cc]
                    assert got == exp, (i, rr, cc, got, exp)
                assert row[col_r03c08] == C.format_ohm(float(r16.R16_LUT[int(codes[2 * cols_n + 7])]))
            # 0 ohm valid & 0.125 preserved; invalid/reserved/saturated/over-range blank | ZH: 0 有效，0.125 保留，无效留空
            first = rows[1]
            assert first[5] == "0" and first[6] == "0.125"
            assert first[5 + (rows_n * cols_n - 1)] == "" and first[5 + (rows_n * cols_n - 2)] == ""
            assert first[5 + (rows_n * cols_n - 3)] == "" and first[5 + (rows_n * cols_n - 4)] == ""
        # all measures + unwrapped + quality stable enum & pressure from recorded pchip snapshot | ZH: 全字段对齐
        sel = C.Selection(measures=("ohm", "code", "quality", "pressure"), include_unwrapped=True)
        plan = C.build_plan(src12, sel)
        assert plan.column_count == 6 + 144 * 4 == 582
        res = export(src12, sel, out, "wide_all12", plan=plan)
        rows = read_csv(out / "wide_all12.csv")
        hdr = rows[0]
        for i in (0, 1, 63, 255):
            row = rows[i + 1]
            codes = codes_for(i, 12, 12)
            assert row[5] == str(int(codes[0]) if False else i * 2000), "unwrapped column"
            for rr, cc in ((0, 0), (0, 1), (0, 2), (0, 3), (0, 4), (0, 5), (0, 6), (0, 7), (2, 7), (11, 11), (11, 10), (11, 9), (11, 8)):
                code = int(codes[rr * 12 + cc])
                base = 6 + (rr * 12 + cc) * 4
                ohm = float(r16.R16_LUT[code])
                exp_ohm = C.format_ohm(ohm)
                assert row[base] == exp_ohm, (i, rr, cc, row[base], exp_ohm)
                assert row[base + 1] == str(code)
                q = r16.quality_of(code)
                assert row[base + 2] == q and row[base + 2] in ("ok", "reserved", "saturated", "over_range", "invalid")
                if q == "ok":
                    pv = expected_pressure(ohm, "pchip")
                    if pv is None:
                        assert row[base + 3] == "", (i, rr, cc, row[base + 3], ohm)
                    else:
                        assert row[base + 3] == C.format_pressure(pv), (i, rr, cc, row[base + 3], pv)
                else:
                    assert row[base + 3] == "", "invalid code pressure must be blank"
        # REV record keeps engineering logical coordinates and does not transpose | ZH: REV 仍按逻辑坐标，不转置
        rrev = make_rec(root / "rec_rev", 12, 12, 16, direction="REV")
        src_rev = rec_open(rrev)
        plan_rev = C.build_plan(src_rev, C.Selection())
        assert plan_rev.rows == 12 and plan_rev.cols == 12 and plan_rev.column_count == 149
        assert plan_rev.source["direction"] == "REV"
        res_rev = export(src_rev, C.Selection(), out, "rev_wide", plan=plan_rev)
        rows_rev = read_csv(out / "rev_wide.csv")
        for i in (0, 7, 15):
            codes = codes_for(i, 12, 12)
            row = rows_rev[i + 1]
            for rr, cc in ((0, 0), (2, 7), (11, 11)):
                assert row[5 + rr * 12 + cc] == C.format_ohm(float(r16.R16_LUT[int(codes[rr * 12 + cc])])), (i, rr, cc)
        meta_rev = C.load_export_manifest(out / "rev_wide.metadata.json")
        assert meta_rev["record"]["direction"] == "REV" and meta_rev["record"]["mapping"]["coordinate_space"] == "sensor_identity"
        src12.close(); src32.close(); src_rev.close()
        return {"wide_cols": [149, 1029], "wide_all_cols": 582, "rows": 256, "bom_crlf": True, "rev_orientation": "logical", "pressure": "recording snapshot pchip"}
    finally:
        shutil.rmtree(root, ignore_errors=True)


def CX_W(cols):
    return max(2, len(str(cols)))

# ---------------------------------------------------------------------------
# Core: long & matrix | ZH: 核心 · 长表与网格
# ---------------------------------------------------------------------------
def case_core_long_matrix():
    root = mkroot("wb08_long_")
    try:
        r12 = make_rec(root / "rec12", 12, 12, 256)
        r32 = make_rec(root / "rec32", 32, 32, 256)
        out = root / "out"; out.mkdir()
        src12 = rec_open(r12); src32 = rec_open(r32)
        for src, rows_n, cols_n, exp_rows in ((src12, 12, 12, 256 * 144), (src32, 32, 32, 256 * 1024)):
            sel = C.Selection(layout="long")
            plan = C.build_plan(src, sel)
            assert plan.data_rows == exp_rows and plan.column_count == 8, (plan.data_rows, plan.column_count)
            assert plan.row_formula["kind"] == "long" and plan.row_formula["formula"].startswith("long: data_rows = frames x exported points")
            res = export(src, sel, out, f"long_{rows_n}", plan=plan)
            assert res.ok and res.data_rows == exp_rows and res.frames_exported == 256
            rows = list(C.iter_export_rows(out / f"long_{rows_n}.csv"))
            assert len(rows) == exp_rows
            hdr = read_csv(out / f"long_{rows_n}.csv")[0]
            assert hdr == ["frame_index", "seq", "device_us_raw", "host_rel_s", "host_utc", "row1", "col1", "resistance_ohm"]
            keys = {(r["frame_index"], r["row1"], r["col1"]) for r in rows}
            assert len(keys) == exp_rows, "long keys must be unique (frame x point)"
            # ordering frame-major row-major & spot values | ZH: 帧优先、行优先顺序与抽检值
            assert rows[0]["row1"] == "1" and rows[0]["col1"] == "1" and rows[1]["col1"] == "2"
            assert rows[cols_n - 1]["row1"] == "1" and rows[cols_n - 1]["col1"] == str(cols_n)
            assert rows[cols_n]["row1"] == "2" and rows[cols_n]["col1"] == "1"
            for i in (0, 1, 255):
                codes = codes_for(i, rows_n, cols_n)
                for rr, cc in ((0, 0), (0, 1), (2, 7), (rows_n - 1, cols_n - 1)):
                    rec_row = rows[i * rows_n * cols_n + rr * cols_n + cc]
                    assert rec_row["frame_index"] == str(i) and rec_row["row1"] == str(rr + 1) and rec_row["col1"] == str(cc + 1)
                    exp = C.format_ohm(float(r16.R16_LUT[int(codes[rr * cols_n + cc])]))
                    assert rec_row["resistance_ohm"] == exp, (i, rr, cc, rec_row["resistance_ohm"], exp)
        # matrix grid (current frame) | ZH: 当前帧行×列网格
        for src, rows_n, cols_n in ((src12, 12, 12), (src32, 32, 32)):
            sel = C.Selection(content="frame", layout="matrix", frame_index=5)
            plan = C.build_plan(src, sel)
            assert plan.rows == rows_n and plan.cols == cols_n and plan.data_rows == rows_n and plan.column_count == 5 + 1 + cols_n
            res = export(src, sel, out, f"grid_{rows_n}", plan=plan)
            g = read_csv(out / f"grid_{rows_n}.csv")
            assert len(g) - 1 == rows_n and len(g[0]) == 6 + cols_n
            assert g[0][:7] == ["frame_index", "seq", "device_us_raw", "host_rel_s", "host_utc", "row1", "C01_ohm"]
            codes = codes_for(5, rows_n, cols_n)
            for ri in (0, rows_n - 1):
                row = g[ri + 1]
                assert row[0] == "5" and row[1] == "5" and row[5] == f"R{ri + 1:02d}"
                for ci in (0, cols_n - 1):
                    exp = C.format_ohm(float(r16.R16_LUT[int(codes[ri * cols_n + ci])]))
                    assert row[6 + ci] == exp, (ri, ci, row[6 + ci], exp)
        src12.close(); src32.close()
        return {"long_rows": [36864, 262144], "long_columns": 8, "grid_rows": [12, 32], "grid_columns": [18, 38]}
    finally:
        shutil.rmtree(root, ignore_errors=True)


# ---------------------------------------------------------------------------
# Core: ranges | ZH: 核心 · 范围
# ---------------------------------------------------------------------------
def case_core_ranges():
    root = mkroot("wb08_ranges_")
    try:
        out = root / "out"; out.mkdir()
        r = make_rec(root / "rec", 12, 12, 256)
        src = rec_open(r)
        def n(sel):
            return C.build_plan(src, sel)
        # [start, end) vs inclusive / to end | ZH: [开始,结束) 与含末帧/到末尾
        p = n(C.Selection(range=C.RangeSpec(mode="time", start_s=0.1, end_s=0.2)))
        assert p.output_frames == 50 and p.range_resolved["first_frame_index"] == 50 and p.range_resolved["last_frame_index"] == 99
        assert abs(p.range_resolved["covered_duration_s"] - 0.098) < 1e-9
        p = n(C.Selection(range=C.RangeSpec(mode="time", start_s=0.1, end_s=0.2, end_inclusive=True)))
        assert p.output_frames == 51 and p.range_resolved["last_frame_index"] == 100
        p = n(C.Selection(range=C.RangeSpec(mode="time", start_s=0.1, end_s=None)))
        assert p.output_frames == 206 and p.range_resolved["last_frame_index"] == 255
        # both-inclusive frame indices + clamp | ZH: 帧号两端包含与越界截断
        p = n(C.Selection(range=C.RangeSpec(mode="frames", start_frame=10, end_frame=19)))
        assert p.output_frames == 10 and p.range_resolved["first_frame_index"] == 10 and p.range_resolved["last_frame_index"] == 19
        p = n(C.Selection(range=C.RangeSpec(mode="frames", start_frame=250, end_frame=999)))
        assert p.output_frames == 6 and p.range_resolved["resolved_end_frame"] == 255 and any(w["code"] == "frame_range_clamped" for w in p.warnings)
        for bad, code in [
            (C.Selection(range=C.RangeSpec(mode="frames", start_frame=300, end_frame=400)), "frame_out_of_range"),
            (C.Selection(content="frame", frame_index=300), "frame_out_of_range"),
            (C.Selection(range=C.RangeSpec(mode="time", start_s=5.0, end_s=6.0)), "empty_selection"),
            (C.Selection(range=C.RangeSpec(mode="frames", start_frame=5, end_frame=4)), "invalid_range"),
            (C.Selection(range=C.RangeSpec(mode="last", seconds=0)), "invalid_range"),
        ]:
            try:
                n(bad); raise AssertionError(f"expected {code} for {bad.range.to_dict()}")
            except C.CsvExportError as exc:
                assert exc.code == code, (exc.code, code, exc.message)
        # last 10/60/300s and custom duration on 100 frames @100 ms | ZH: 最后 10/60/300 秒与自定义时长
        times100 = [i * 100_000_000 for i in range(100)]
        r100 = make_rec(root / "rec100", 12, 12, 100, times=times100)
        s100 = rec_open(r100)
        assert C.build_plan(s100, C.Selection(range=C.RangeSpec(mode="last", seconds=10))).output_frames == 100
        assert C.build_plan(s100, C.Selection(range=C.RangeSpec(mode="last", seconds=60))).output_frames == 100
        assert C.build_plan(s100, C.Selection(range=C.RangeSpec(mode="last", seconds=300))).output_frames == 100
        p = C.build_plan(s100, C.Selection(range=C.RangeSpec(mode="last", seconds=0.25)))
        assert p.output_frames == 3 and p.range_resolved["first_frame_index"] == 97 and p.range_resolved["last_frame_index"] == 99
        p = C.build_plan(s100, C.Selection(range=C.RangeSpec(mode="duration", start_s=0.5, duration_s=0.5)))
        assert p.output_frames == 5 and p.range_resolved["first_frame_index"] == 5 and p.range_resolved["last_frame_index"] == 9
        p = C.build_plan(s100, C.Selection(range=C.RangeSpec(mode="duration", start_s=0.5, duration_s=0.5, end_inclusive=True)))
        assert p.output_frames == 6 and p.range_resolved["last_frame_index"] == 10
        # HH:MM:SS.ffffff > 24h | ZH: 超过 24 小时的时间文本
        assert abs(C.parse_time_text("25:01:02.500000") - 90062.5) < 1e-9
        assert abs(C.parse_time_text("00:00:01.250000") - 1.25) < 1e-9
        assert C.format_hms(90062.5) == "25:01:02.500000"
        try:
            C.build_plan(s100, C.Selection(range=C.RangeSpec(mode="time", start_s=C.parse_time_text("25:00:00"))))
            raise AssertionError("expected empty_selection")
        except C.CsvExportError as exc:
            assert exc.code == "empty_selection"
        # single/last frame export | ZH: 单帧与末帧
        p = n(C.Selection(content="frame", frame_index=5))
        assert p.output_frames == 1 and p.range_resolved["first_frame_index"] == 5 and p.data_rows == 1
        p = n(C.Selection(range=C.RangeSpec(mode="frames", start_frame=255, end_frame=255)))
        assert p.output_frames == 1 and p.range_resolved["first_frame_index"] == 255
        # export range slice & host_rel_s still relative to original first frame | ZH: 导出切片 host_rel_s 仍相对原首帧
        res = export(src, C.Selection(range=C.RangeSpec(mode="frames", start_frame=100, end_frame=109)), out, "slice")
        rows = read_csv(out / "slice.csv")
        assert len(rows) - 1 == 10 and rows[1][0] == "100" and rows[1][3] == "0.200000" and rows[1][1] == "100"
        meta = C.load_export_manifest(out / "slice.metadata.json")
        assert meta["export"]["range"]["first_frame_index"] == 100 and meta["export"]["range"]["last_frame_index"] == 109
        assert meta["export"]["range"]["experiment_duration_s"] == 0.51
        # zero-frame record -> empty_source | ZH: 零帧来源
        r0 = root / "rec0"
        make_rec(r0, 12, 12, 0)
        s0 = rec_open(r0)
        try:
            C.build_plan(s0, C.Selection()); raise AssertionError("expected empty_source")
        except C.CsvExportError as exc:
            assert exc.code == "empty_source"
        s0.close()
        # non-uniform timestamps: ranges use actual times | ZH: 非匀速按实际接收时间
        t_nu = [0, 50_000_000, 100_000_000, 500_000_000, 1_000_000_000, 1_000_000_000, 1_800_000_000, 2_500_000_000]
        rnu = make_rec(root / "rec_nu", 12, 12, 8, times=t_nu)
        snu = rec_open(rnu)
        p_full = C.build_plan(snu, C.Selection())
        assert any(w["code"] == "nonuniform_timestamps" for w in p_full.warnings) and p_full.range_resolved["nonuniform_timestamps"] is True
        p = C.build_plan(snu, C.Selection(range=C.RangeSpec(mode="time", start_s=0.05, end_s=0.5)))
        assert p.output_frames == 2 and p.range_resolved["first_frame_index"] == 1 and p.range_resolved["last_frame_index"] == 2
        p = C.build_plan(snu, C.Selection(range=C.RangeSpec(mode="last", seconds=0.6)))
        assert p.output_frames == 1 and p.range_resolved["first_frame_index"] == 7
        p = C.build_plan(snu, C.Selection(range=C.RangeSpec(mode="time", start_s=0.9, end_s=1.0, end_inclusive=True)))
        assert p.output_frames == 2 and p.range_resolved["first_frame_index"] == 4 and p.range_resolved["last_frame_index"] == 5
        assert p.range_resolved["identical_timestamps"] == 1
        try:
            C.build_plan(snu, C.Selection(range=C.RangeSpec(mode="time", start_s=0.9, end_s=1.0)))
            raise AssertionError("expected empty_selection (end exclusive, frames at 1.0s)")
        except C.CsvExportError as exc:
            assert exc.code == "empty_selection"
        p = C.build_plan(snu, C.Selection(range=C.RangeSpec(mode="duration", start_s=0.05, duration_s=0.05)))
        assert p.output_frames == 1 and p.range_resolved["first_frame_index"] == 1
        p = C.build_plan(snu, C.Selection(range=C.RangeSpec(mode="duration", start_s=0.05, duration_s=0.05, end_inclusive=True)))
        assert p.output_frames == 2 and p.range_resolved["last_frame_index"] == 2
        src.close(); s100.close(); snu.close()
        return {"time": [50, 51, 206], "frames": [10, 6], "last": [100, 100, 100, 3], "duration": [5, 6], "over_24h": "25:01:02.500000", "nonuniform": True, "zero_frame": "empty_source"}
    finally:
        shutil.rmtree(root, ignore_errors=True)


# ---------------------------------------------------------------------------
# Core: extraction & gap semantics | ZH: 核心 · 抽取与缺帧语义
# ---------------------------------------------------------------------------
def case_core_extraction_gaps():
    root = mkroot("wb08_extract_")
    try:
        out = root / "out"; out.mkdir()
        # seq gaps: drop seq 20,21 (i>=20 shifted by +2) | ZH: 第 20/21 帧序号缺失
        seqs = [i if i < 20 else i + 2 for i in range(256)]
        r = make_rec(root / "rec_gap", 12, 12, 256, seqs=seqs)
        src = rec_open(r)
        p = C.build_plan(src, C.Selection())
        rr = p.range_resolved
        assert rr["seq_gaps"] == 1 and rr["missing_frames_est"] == 2 and p.output_frames == 256
        assert any(w["code"] == "seq_gaps" for w in p.warnings)
        # extraction every_n: range stats stay pre-extraction -> extraction gap is not a drop | ZH: 抽取不算丢帧
        p = C.build_plan(src, C.Selection(extraction=C.ExtractionSpec("every_n", every_n=10)))
        assert p.output_frames == 26 and p.range_hit_frames == 256
        assert p.range_resolved["seq_gaps"] == 1 and p.range_resolved["missing_frames_est"] == 2
        assert p.extraction["label"] == "sampled, not averaged" and p.sampled is True
        res = export(src, C.Selection(extraction=C.ExtractionSpec("every_n", every_n=10)), out, "every_n", plan=p)
        rows = list(C.iter_export_rows(out / "every_n.csv"))
        assert len(rows) == 26 and [int(x["frame_index"]) for x in rows] == list(range(0, 256, 10))
        meta = C.load_export_manifest(out / "every_n.metadata.json")
        assert meta["export"]["sampling"]["sampled"] is True and meta["export"]["sampling"]["label"] == "sampled, not averaged"
        assert meta["export"]["extraction"]["mode"] == "every_n" and meta["export"]["missing_frames"]["seq_gaps"] == 1
        assert "not dropped frames" in meta["export"]["missing_frames"]["note"].lower()
        # every_dt picks the first actual sample per interval | ZH: 每 Δt 取首个实际样本
        p = C.build_plan(src, C.Selection(extraction=C.ExtractionSpec("every_dt", dt_s=0.01)))
        assert p.output_frames == 52, p.output_frames
        res = export(src, C.Selection(extraction=C.ExtractionSpec("every_dt", dt_s=0.01)), out, "every_dt", plan=p)
        rows = list(C.iter_export_rows(out / "every_dt.csv"))
        assert [int(x["frame_index"]) for x in rows][:6] == [0, 5, 10, 15, 20, 25] and len(rows) == 52
        # identical timestamps + every_dt: first frame of the bucket is kept, never both | ZH: 相同时间戳每桶只取首个
        times = [i * 2_000_000 for i in range(20)]
        times[6] = times[5]
        r_dup = make_rec(root / "rec_dup", 12, 12, 20, times=times)
        src_dup = rec_open(r_dup)
        p = C.build_plan(src_dup, C.Selection())
        assert p.range_resolved["identical_timestamps"] == 1 and p.output_frames == 20
        assert any(w["code"] == "identical_timestamps" for w in p.warnings)
        p = C.build_plan(src_dup, C.Selection(extraction=C.ExtractionSpec("every_dt", dt_s=0.004)))
        res = export(src_dup, C.Selection(extraction=C.ExtractionSpec("every_dt", dt_s=0.004)), out, "every_dt_dup", plan=p)
        rows = list(C.iter_export_rows(out / "every_dt_dup.csv"))
        picked = [int(x["frame_index"]) for x in rows]
        assert picked[:6] == [0, 2, 4, 7, 8, 10], picked
        assert 5 not in picked and 6 not in picked, "identical-timestamp pair must not both be sampled"
        assert p.range_resolved["identical_timestamps"] == 1 and p.range_resolved["seq_gaps"] == 0
        # invalid extraction | ZH: 无效抽取参数
        for ext in (C.ExtractionSpec("every_n", every_n=0), C.ExtractionSpec("every_dt", dt_s=0), C.ExtractionSpec("every_dt", dt_s=None)):
            try:
                C.build_plan(src, C.Selection(extraction=ext)); raise AssertionError("expected invalid_extraction")
            except C.CsvExportError as exc:
                assert exc.code == "invalid_extraction", (exc.code, ext)
        # frame-mode extraction: single frame ignores extraction (rejected explicitly) | ZH: 单帧不支持抽取
        try:
            C.build_plan(src, C.Selection(content="frame", extraction=C.ExtractionSpec("every_n", every_n=2)))
            raise AssertionError("expected invalid_extraction")
        except C.CsvExportError as exc:
            assert exc.code == "invalid_extraction"
        src.close(); src_dup.close()
        return {"seq_gaps": 1, "missing_est": 2, "every_n": 26, "every_dt": 52, "identical": 1, "first_per_bucket": [0, 2, 4, 7, 8, 10]}
    finally:
        shutil.rmtree(root, ignore_errors=True)


# ---------------------------------------------------------------------------
# Core: device wraparound | ZH: 核心 · 设备时钟回绕
# ---------------------------------------------------------------------------
def case_core_wraparound():
    root = mkroot("wb08_wrap_")
    try:
        out = root / "out"; out.mkdir()
        us = [((0xFFFFF000 + i * 1000) & 0xFFFFFFFF) for i in range(20)]
        times = [i * 2_000_000 for i in range(20)]
        times[5] = times[4]
        seqs = list(range(20))
        seqs = [s if s < 10 else s + 2 for s in seqs]
        r = make_rec(root / "rec_wrap", 12, 12, 20, times=times, seqs=seqs, us=us)
        src = rec_open(r)
        p = C.build_plan(src, C.Selection(include_unwrapped=True))
        rr = p.range_resolved
        assert rr["identical_timestamps"] == 1 and rr["seq_gaps"] == 1 and rr["missing_frames_est"] == 2
        res = export(src, C.Selection(include_unwrapped=True), out, "wrap", plan=p)
        rows = read_csv(out / "wrap.csv")
        assert rows[0][:6] == ["frame_index", "seq", "device_us_raw", "host_rel_s", "host_utc", "device_us_unwrapped"]
        raw_us = [int(x[2]) for x in rows[1:]]
        unwrapped = [int(x[5]) for x in rows[1:]]
        assert raw_us[5] < raw_us[4], "raw device counter wraps at frame 5"
        assert raw_us[0] == 0xFFFFF000 and raw_us[5] == 0xFFFFF000 + 5000 - 0x100000000
        assert unwrapped == [i * 1000 for i in range(20)], unwrapped
        # range starting after the wrap keeps unwrapped relative to original first frame | ZH: 回绕后选区解卷仍相对原首帧
        sel_slice = C.Selection(range=C.RangeSpec(mode="frames", start_frame=7, end_frame=12), include_unwrapped=True)
        res2 = export(src, sel_slice, out, "wrap_slice")
        rows2 = read_csv(out / "wrap_slice.csv")
        assert [int(x[5]) for x in rows2[1:]] == [7000, 8000, 9000, 10000, 11000, 12000]
        # last-N uses host receive time, not raw or unwrapped device time | ZH: last-N 使用主机接收时间
        p_last = C.build_plan(src, C.Selection(range=C.RangeSpec(mode="last", seconds=0.004), include_unwrapped=True))
        assert p_last.output_frames == 3 and p_last.range_resolved["first_frame_index"] == 17
        # default without unwrapped omits the column and still preserves raw 32-bit value | ZH: 默认不解卷仍保留原始 32 位值
        res3 = export(src, C.Selection(), out, "wrap_raw")
        rows3 = read_csv(out / "wrap_raw.csv")
        assert len(rows3[0]) == 5 + 144 and rows3[0][5] == "R01C01_ohm" and rows3[1][2] == str(raw_us[0]) and rows3[6][2] == str(raw_us[5])
        meta = C.load_export_manifest(out / "wrap.metadata.json")
        assert "raw 32-bit" in meta["export"]["time_definitions"]["device_us_raw"] and "unwrapped" in meta["export"]["time_definitions"]["device_us_unwrapped"]
        src.close()
        return {"raw_wrap_at_frame": 5, "unwrapped": "monotonic 0..19000", "range_after_wrap": [7000, 12000], "last_n_uses_host_time": True}
    finally:
        shutil.rmtree(root, ignore_errors=True)


# ---------------------------------------------------------------------------
# Core: calibration snapshot / pressure | ZH: 核心 · 录制时标定快照与压力
# ---------------------------------------------------------------------------
def case_core_calibration_pressure():
    root = mkroot("wb08_cal_")
    try:
        out = root / "out"; out.mkdir()
        r = make_rec(root / "rec", 12, 12, 16, cal="default")
        src = rec_open(r)
        sel = C.Selection(measures=("ohm", "quality", "pressure"))
        plan = C.build_plan(src, sel)
        assert plan.column_count == 5 + 144 * 3
        res = export(src, sel, out, "cal_pchip", plan=plan)
        assert res.ok
        hdr = read_csv(out / "cal_pchip.csv")[0]
        # index codes at row 0: 0,1,2,3,4,5,6,7; R03C08 -> 12000; tail invalid/reserved/sat/over
        sample_codes = {
            (0, 0): 0, (0, 1): 1, (0, 2): 10341, (0, 3): 11579, (0, 4): 32000, (0, 5): 53000, (0, 6): 65000, (0, 7): 59600,
            (2, 7): 12000, (11, 11): 0xFFFF, (11, 10): 0xFFFD, (11, 9): 0xFFFE, (11, 8): 65001,
        }
        rows = list(C.iter_export_rows(out / "cal_pchip.csv"))
        first = rows[0]
        for (rr, cc), code in sample_codes.items():
            ohm_col = f"R{rr + 1:02d}C{cc + 1:02d}_ohm"
            q_col = f"R{rr + 1:02d}C{cc + 1:02d}_quality"
            p_col = f"R{rr + 1:02d}C{cc + 1:02d}_kPa"
            assert first[q_col] == r16.quality_of(code), (rr, cc, first[q_col])
            assert first[ohm_col] == C.format_ohm(float(r16.R16_LUT[code]))
            if code <= 65000:
                pv = expected_pressure(float(r16.R16_LUT[code]), "pchip")
                if pv is None:
                    assert first[p_col] == "", (rr, cc, code, first[p_col])
                else:
                    assert first[p_col] == C.format_pressure(pv), (rr, cc, code, first[p_col], pv)
            else:
                assert first[p_col] == "" and first[ohm_col] == ""
        # 0.125 ohm is never rounded to 0; 0 ohm stays valid; pressure at 0 ohm blank | ZH: 0.125 不四舍五入为 0
        assert first["R01C01_ohm"] == "0" and first["R01C01_kPa"] == "" and first["R01C01_quality"] == "ok"
        assert first["R01C02_ohm"] == "0.125" and first["R01C02_quality"] == "ok"
        assert first["R01C03_ohm"] == C.format_ohm(float(r16.R16_LUT[10341])) and first["R01C03_kPa"] != ""
        assert first["R01C06_kPa"] == "" and first["R01C07_kPa"] == "" and first["R01C08_kPa"] == ""  # 25000/100000000/1000000 ohm out of cal range
        assert first["R01C06_ohm"] != ""  # ohm still valid outside pressure calibration
        # linear old-style snapshot ("units": "ohm", method linear) | ZH: 旧式线性快照
        old_cal = {"sensor_id": "OLD-CURVE", "version": 1, "units": "ohm", "method": "linear", "direction": "FWD",
                   "points": [[1.0, 0.0], [1000.0, 50.0], [30000.0, 500.0]]}
        rl = make_rec(root / "rec_linear", 12, 12, 4, cal=old_cal)
        sl = rec_open(rl)
        export(sl, C.Selection(measures=("ohm", "pressure")), out, "cal_linear")
        rowl = list(C.iter_export_rows(out / "cal_linear.csv"))[0]
        old_curve = CAL.Curve("OLD-CURVE", "1", "", "ohm", "kPa", "FWD", [(1.0, 0.0), (1000.0, 50.0), (30000.0, 500.0)])
        for cc, code in ((2, 10341), (3, 11579), (4, 32000)):
            ohm = float(r16.R16_LUT[code])
            pv, _ = CAL.pressure_for_resistance(old_curve, ohm, "linear")
            got = rowl[f"R01C{cc + 1:02d}_kPa"]
            assert (got == "" and pv is None) or got == C.format_pressure(pv), (cc, code, got, pv)
        meta_l = C.load_export_manifest(out / "cal_linear.metadata.json")
        assert meta_l["record"]["calibration"]["sensor_id"] == "OLD-CURVE" and meta_l["record"]["calibration"]["method"] == "linear"
        assert meta_l["export"]["pressure"]["method"] == "linear"
        # no calibration: all pressure blank, explicit metadata reason | ZH: 无标定留空并说明
        rn = make_rec(root / "rec_nocal", 12, 12, 4, cal=None)
        sn = rec_open(rn)
        export(sn, C.Selection(measures=("ohm", "pressure")), out, "cal_none")
        rows_n = list(C.iter_export_rows(out / "cal_none.csv"))
        assert all(r["R01C01_kPa"] == "" and r["R01C03_kPa"] == "" for r in rows_n)
        assert rows_n[0]["R01C01_ohm"] == "0" and rows_n[0]["R01C03_ohm"] != ""
        meta_n = C.load_export_manifest(out / "cal_none.metadata.json")
        assert meta_n["export"]["pressure"]["calibration_present"] is False and meta_n["export"]["pressure"]["reason"] == "no_calibration"
        assert meta_n["record"]["calibration"]["present"] is False
        # snapshot isolation: current library/other record calibration never changes this record | ZH: 录制时快照隔离
        r_other = make_rec(root / "rec_other", 12, 12, 4, cal={"sensor_id": "OTHER", "version": "9", "method": "linear", "points": [[0.125, 999.0], [1000.0, 1000.0], [2000.0, 1500.0]]})
        so = rec_open(r_other)
        export(so, C.Selection(measures=("pressure",)), out, "cal_other")
        row_other = list(C.iter_export_rows(out / "cal_other.csv"))[0]
        assert row_other["R01C02_kPa"] == "999", row_other["R01C02_kPa"]
        rows_again = list(C.iter_export_rows(out / "cal_pchip.csv"))
        assert rows_again[0] == first, "earlier record pressure must remain from its own snapshot"
        # no local calibration path/notes in CSV or metadata | ZH: 不导出本机标定路径/备注
        for pth in (out / "cal_pchip.csv", out / "cal_pchip.metadata.json"):
            raw = read_bytes(pth).decode("utf-8-sig")
            assert "secret" not in raw and "C:\\Users" not in raw and "notes" not in raw.lower()
        src.close(); sl.close(); sn.close(); so.close()
        return {"pchip_codes_checked": len(sample_codes), "linear_ok": True, "no_calibration_blank": True, "snapshot_isolated": True, "cal_path_excluded": True}
    finally:
        shutil.rmtree(root, ignore_errors=True)


# ---------------------------------------------------------------------------
# Core: temperature events | ZH: 核心 · 温度事件
# ---------------------------------------------------------------------------
def case_core_temperature():
    root = mkroot("wb08_temp_")
    try:
        out = root / "out"; out.mkdir()
        r = make_rec(root / "rec", 12, 12, 256, temps=3)
        src = rec_open(r)
        sel = C.Selection(content="temperature")
        plan = C.build_plan(src, sel)
        assert plan.content == "temperature" and plan.layout == "events" and plan.data_rows == 6 and plan.output_frames == 3
        assert plan.column_count == 11 and plan.tables[0]["columns"] == C.TEMP_COLUMNS
        res = export(src, sel, out, "temps", plan=plan)
        assert res.ok and res.data_rows == 6 and res.frames_exported == 3
        raw = read_bytes(out / "temps.csv")
        assert raw[:3] == b"\xef\xbb\xbf" and raw.count(b"\r\n") == 7
        rows = read_csv(out / "temps.csv")
        assert rows[0] == C.TEMP_COLUMNS and len(rows) - 1 == 6
        assert rows[1][0] == "2023-11-14T22:13:20.000000Z" and rows[1][1] == "0.000000" and rows[1][7] == "25.00" and rows[1][8] == "2500"
        assert rows[2][6] == "6" and rows[2][7] == "" and rows[2][8] == ""  # status != 0 blank value
        meta = C.load_export_manifest(out / "temps.metadata.json")
        assert meta["record"]["temperature_available"] is True and meta["export"]["content"] == "temperature"
        assert any(w["code"] == "temperature_event_stream" for w in meta["export"]["warnings"])
        assert "never repeated per pixel" in meta["export"]["warnings"][0]["detail"] or any("never repeated per pixel" in w.get("detail", "") for w in meta["export"]["warnings"])
        # time range on events | [0.05,0.2) -> event at 0.1 only (2 entries) | ZH: 温度时间范围
        p = C.build_plan(src, C.Selection(content="temperature", range=C.RangeSpec(mode="time", start_s=0.05, end_s=0.2)))
        assert p.data_rows == 2 and p.output_frames == 1 and p.range_resolved["hit_events"] == 1
        res_t = export(src, C.Selection(content="temperature", range=C.RangeSpec(mode="time", start_s=0.05, end_s=0.2)), out, "temps_time", plan=p)
        rows_t = list(C.iter_export_rows(out / "temps_time.csv"))
        assert len(rows_t) == 2 and rows_t[0]["host_rel_s"] == "0.100000"
        # duration range [0, 0.15) -> events at 0, 0.1s => 4 entries | ZH: 温度自定义时长
        p = C.build_plan(src, C.Selection(content="temperature", range=C.RangeSpec(mode="duration", start_s=0.0, duration_s=0.15)))
        assert p.data_rows == 4 and p.range_resolved["hit_events"] == 2
        # no events in last-N window -> empty_selection; no temp data -> no_temperature_data | ZH: 空范围/无温度数据
        try:
            C.build_plan(src, C.Selection(content="temperature", range=C.RangeSpec(mode="last", seconds=0.1)))
            raise AssertionError("expected empty_selection")
        except C.CsvExportError as exc:
            assert exc.code == "empty_selection", exc.code
        rnt = make_rec(root / "rec_notemp", 12, 12, 8)
        snt = rec_open(rnt)
        try:
            C.build_plan(snt, C.Selection(content="temperature")); raise AssertionError("expected no_temperature_data")
        except C.CsvExportError as exc:
            assert exc.code == "no_temperature_data"
        assert snt.temperature_available() is False and src.temperature_available() is True
        try:
            C.build_plan(src, C.Selection(content="temperature", range=C.RangeSpec(mode="frames", start_frame=0, end_frame=2)))
            raise AssertionError("expected invalid_range")
        except C.CsvExportError as exc:
            assert exc.code == "invalid_range"
        try:
            C.build_plan(src, C.Selection(content="temperature", extraction=C.ExtractionSpec("every_n", every_n=2)))
            raise AssertionError("expected invalid_extraction")
        except C.CsvExportError as exc:
            assert exc.code == "invalid_extraction"
        # legacy temp export still identical columns | ZH: 旧温度导出列保持
        old = read_csv(R.export_temp_csv(R.Recording(r), out / "old_temp.csv"))
        assert old[0] == C.TEMP_COLUMNS and len(old) - 1 == 6
        src.close(); snt.close()
        return {"temp_rows": 6, "events": 3, "columns": 11, "range_rows": 2, "no_data_code": "no_temperature_data"}
    finally:
        shutil.rmtree(root, ignore_errors=True)

# ---------------------------------------------------------------------------
# Core: points / range selection & errors | ZH: 核心 · 选点/范围与错误
# ---------------------------------------------------------------------------
def case_core_points_range_errors():
    root = mkroot("wb08_points_")
    try:
        out = root / "out"; out.mkdir()
        r = make_rec(root / "rec", 12, 12, 64)
        src = rec_open(r)
        assert C.parse_cell_refs("R03C08, R01C01;R03C08 r11c11", 12, 12) == [(2, 7), (0, 0), (10, 10)]
        assert C.format_cell_ref(2, 7, 12, 12) == "R03C08" and C.format_cell_ref(0, 0, 100, 100) == "R001C001"
        for bad, code in (("R13C01", "point_out_of_range"), ("X01C01", "invalid_point"), ("", "empty_selection")):
            try:
                C.parse_cell_refs(bad, 12, 12); raise AssertionError("expected " + code)
            except C.CsvExportError as exc:
                assert exc.code == code, (bad, exc.code, code)
        # content=points: dedupe, order preserved, multi-point time series | ZH: 多点时序按选择顺序去重
        sel = C.Selection(content="points", points=[(2, 7), (0, 0), (2, 7), (11, 11)])
        plan = C.build_plan(src, sel)
        assert plan.column_count == 5 + 3 and plan.data_rows == 64 and plan.points == [[2, 7], [0, 0], [11, 11]]
        res = export(src, sel, out, "points_wide", plan=plan)
        rows = read_csv(out / "points_wide.csv")
        assert rows[0] == ["frame_index", "seq", "device_us_raw", "host_rel_s", "host_utc", "R03C08_ohm", "R01C01_ohm", "R12C12_ohm"]
        for i in (0, 1, 63):
            codes = codes_for(i, 12, 12)
            row = rows[i + 1]
            assert row[5] == C.format_ohm(float(r16.R16_LUT[int(codes[2 * 12 + 7])]))
            assert row[6] == "0" and row[7] == ""  # R01C01=0 ohm valid; R12C12=invalid code blank
        sel_long = C.Selection(content="points", points=[(2, 7), (0, 0), (11, 11)], layout="long")
        plan = C.build_plan(src, sel_long)
        assert plan.data_rows == 64 * 3 and plan.column_count == 8
        export(src, sel_long, out, "points_long", plan=plan)
        lrows = list(C.iter_export_rows(out / "points_long.csv"))
        assert len(lrows) == 192 and lrows[0]["row1"] == "3" and lrows[0]["col1"] == "8" and lrows[1]["row1"] == "1" and lrows[1]["col1"] == "1"
        # content=range: rectangle row/col ranges | ZH: 行列范围
        sel_r = C.Selection(content="range", rows=(1, 3), cols=(2, 5))
        plan = C.build_plan(src, sel_r)
        assert len(plan.points) == 3 * 4 == 12 and plan.column_count == 5 + 12
        assert plan.points[0] == [1, 2] and plan.points[-1] == [3, 5]
        export(src, sel_r, out, "range_rc", plan=plan)
        rrows = read_csv(out / "range_rc.csv")
        assert rrows[0][5] == "R02C03_ohm" and rrows[0][-1] == "R04C06_ohm"
        # range + matrix grid subset | ZH: 范围 + 网格
        sel_m = C.Selection(content="range", rows=(1, 3), cols=(2, 5), layout="matrix", range=C.RangeSpec(mode="frames", start_frame=0, end_frame=0))
        plan = C.build_plan(src, sel_m)
        assert plan.matrix_rows == [1, 3] and plan.matrix_cols == [2, 5] and plan.data_rows == 3 and plan.column_count == 5 + 1 + 4
        export(src, sel_m, out, "range_grid", plan=plan)
        grow = read_csv(out / "range_grid.csv")
        assert len(grow) - 1 == 3 and grow[0][6:] == ["C03_ohm", "C04_ohm", "C05_ohm", "C06_ohm"]
        assert grow[1][5] == "R02" and grow[2][5] == "R03"
        # errors | ZH: 错误
        for bad, code in [
            (C.Selection(content="points", points=[]), "empty_selection"),
            (C.Selection(content="points", points=[(12, 0)]), "point_out_of_range"),
            (C.Selection(content="range", rows=(5, 2), cols=(0, 1)), "point_out_of_range"),
            (C.Selection(content="frame", frame_index=1, range=C.RangeSpec(mode="frames", start_frame=0, end_frame=2)), "invalid_range"),
            (C.Selection(content="points", points=[(0, 0)], layout="matrix"), "invalid_layout"),
        ]:
            try:
                C.build_plan(src, bad); raise AssertionError("expected " + code)
            except C.CsvExportError as exc:
                assert exc.code == code, (exc.code, code, exc.message)
        src.close()
        return {"points_wide_cols": 8, "points_long_rows": 192, "range_points": 12, "range_grid_cols": 10}
    finally:
        shutil.rmtree(root, ignore_errors=True)


# ---------------------------------------------------------------------------
# Core: frozen current frame | ZH: 核心 · 冻结当前帧
# ---------------------------------------------------------------------------
def case_core_current_frame():
    root = mkroot("wb08_cur_")
    try:
        out = root / "out"; out.mkdir()
        live = codes_for(3, 4, 4).copy()
        cal = {"sensor_id": "S09", "version": "v2", "method": "pchip", "direction": "REV", "points": [list(x) for x in CAL_POINTS]}
        snap = C.make_current_frame_source(live, rows=4, cols=4, seq=42, device_us=123456,
                                           recv_mono_ns=5_000_000_000, recv_unix_ns=1_700_000_000_000_000_000,
                                           frame_index=42, direction="REV",
                                           board={"key": "sim:L1:ABCD", "model": 0xFF01, "alias": "模拟板A", "source": "sim", "board_id": "L1"},
                                           calibration=cal, name="模拟板A_current", captured_utc="2026-12-29T15:00:00.000000Z")
        live[:] = 0  # mutate live array after freeze | ZH: 冻结后修改原数组
        sel = C.Selection(content="frame", layout="wide")
        plan = C.build_plan(snap, sel)
        assert plan.rows == 4 and plan.cols == 4 and plan.column_count == 5 + 16 and plan.data_rows == 1 and plan.coordinate_space == "sensor_identity"
        res = export(snap, sel, out, "frozen_wide", plan=plan)
        rows = read_csv(out / "frozen_wide.csv")
        assert len(rows) - 1 == 1 and rows[1][0] == "42" and rows[1][1] == "42" and rows[1][2] == "123456"
        assert rows[1][3] == "0.000000" and rows[1][4] == "2023-11-14T22:13:20.000000Z"
        codes = codes_for(3, 4, 4)
        assert rows[1][5] == C.format_ohm(float(r16.R16_LUT[int(codes[0])])) and rows[1][6] == C.format_ohm(float(r16.R16_LUT[int(codes[1])]))
        meta = C.load_export_manifest(out / "frozen_wide.metadata.json")
        assert meta["record"]["kind"] == "current_frame" and meta["record"]["mapping"]["identity"] is True
        assert meta["record"]["captured_utc"] == "2026-12-29T15:00:00.000000Z" and meta["record"]["direction"] == "REV"
        # full array on snapshot = its single frame | ZH: 快照全阵列只有一帧
        p2 = C.build_plan(snap, C.Selection())
        assert p2.output_frames == 1 and p2.data_rows == 1
        # grid layout | ZH: 网格
        p3 = C.build_plan(snap, C.Selection(content="frame", layout="matrix"))
        assert p3.rows == 4 and p3.data_rows == 4 and p3.column_count == 6 + 4
        export(snap, C.Selection(content="frame", layout="matrix"), out, "frozen_grid", plan=p3)
        grid = read_csv(out / "frozen_grid.csv")
        assert len(grid) - 1 == 4 and grid[1][5] == "R01" and grid[2][6] == C.format_ohm(float(r16.R16_LUT[int(codes_for(3, 4, 4)[4])]))
        # errors | ZH: 快照错误
        for bad, code in [
            (C.Selection(content="frame", frame_index=7), "frame_out_of_range"),
            (C.Selection(content="frame", range=C.RangeSpec(mode="frames", start_frame=42, end_frame=42)), "invalid_range"),
            (C.Selection(content="temperature"), "no_temperature_data"),
        ]:
            try:
                C.build_plan(snap, bad); raise AssertionError("expected " + code)
            except C.CsvExportError as exc:
                assert exc.code == code, (exc.code, code, exc.message)
        return {"frozen_corner": rows[1][5], "frame_index": 42, "grid_rows": 4, "live_mutation_ignored": True}
    finally:
        shutil.rmtree(root, ignore_errors=True)


# ---------------------------------------------------------------------------
# Core: chunking, column split, Excel limits | ZH: 核心 · 分卷/列拆分/Excel 限制
# ---------------------------------------------------------------------------
def case_core_chunks_and_excel():
    root = mkroot("wb08_chunks_")
    try:
        out = root / "out"; out.mkdir()
        r = make_rec(root / "rec", 12, 12, 64)
        src = rec_open(r)
        single = export(src, C.Selection(), out, "single_wide")
        assert single.ok and single.mode == "single_file" and single.csv_files == ["single_wide.csv"]
        single_rows = list(C.iter_export_rows(out / "single_wide.csv"))
        assert len(single_rows) == 64
        # custom frames: 16 -> 4 chunks, merged equals single, keys restore | ZH: 自定义帧数分卷与合并还原
        sel = C.Selection(chunks=C.ChunkPolicy(mode="custom", custom_frames=16))
        res = export(src, sel, out, "chunk_frames", plan=C.build_plan(src, sel))
        assert res.ok and res.mode == "directory" and res.csv_files == ["part_0001.csv", "part_0002.csv", "part_0003.csv", "part_0004.csv"]
        assert Path(res.manifest_path).name == "manifest.json"
        manifest = C.load_export_manifest(out / "chunk_frames")
        assert len(manifest["chunks"]) == 4 and manifest["chunks"][0]["frames"] == 16 and manifest["chunks"][-1]["frames"] == 16
        assert manifest["chunks"][0]["key_range"]["frame_index"] == [0, 15] and manifest["chunks"][1]["key_range"]["frame_index"] == [16, 31]
        assert manifest["export"]["row_count"]["data_rows"] == 64
        for rec_ch in manifest["chunks"]:
            raw = read_bytes(out / "chunk_frames" / rec_ch["file"])
            assert raw[:3] == b"\xef\xbb\xbf" and raw.startswith(b"\xef\xbb\xbf" + b"frame_index,seq,device_us_raw,host_rel_s,host_utc,R01C01_ohm")
            assert len(raw) == rec_ch["bytes"], "manifest bytes must match file size"
        merged = list(C.iter_export_rows(out / "chunk_frames"))
        assert merged == single_rows, "merged chunk rows must equal the single-file export"
        by_key = {r["frame_index"]: r for r in merged}
        assert len(by_key) == 64 and by_key["15"]["R03C08_ohm"] == single_rows[15]["R03C08_ohm"]
        # custom bytes: small chunks > 1, merged equal | ZH: 自定义字节分卷
        sel_b = C.Selection(chunks=C.ChunkPolicy(mode="custom", custom_bytes=4096))
        res_b = export(src, sel_b, out, "chunk_bytes", plan=C.build_plan(src, sel_b))
        assert res_b.ok and res_b.mode == "directory" and len(res_b.chunks) > 1
        assert list(C.iter_export_rows(out / "chunk_bytes")) == single_rows
        # auto with lowered byte / row limits | ZH: 降低自动阈值
        sel_a = C.Selection(chunks=C.ChunkPolicy(mode="auto", max_bytes=3000, max_data_rows=20))
        res_a = export(src, sel_a, out, "chunk_auto", plan=C.build_plan(src, sel_a))
        assert res_a.ok and len(res_a.chunks) > 1
        assert list(C.iter_export_rows(out / "chunk_auto")) == single_rows
        for ch in res_a.chunks:
            assert ch["data_rows"] <= 20
        # custom seconds: 0.02 s at 2 ms -> 10 frames per chunk (7 chunks) | ZH: 自定义按时间分卷
        sel_s = C.Selection(chunks=C.ChunkPolicy(mode="custom", custom_seconds=0.02))
        res_s = export(src, sel_s, out, "chunk_seconds", plan=C.build_plan(src, sel_s))
        assert res_s.ok and len(res_s.chunks) == 7
        assert [c["frames"] for c in res_s.chunks] == [10, 10, 10, 10, 10, 10, 4], [c["frames"] for c in res_s.chunks]
        assert list(C.iter_export_rows(out / "chunk_seconds")) == single_rows
        # long table chunks on frame boundaries | ZH: 长表整帧切卷
        sel_long = C.Selection(layout="long", chunks=C.ChunkPolicy(mode="custom", custom_frames=40))
        plan_l = C.build_plan(src, sel_long)
        res_l = export(src, sel_long, out, "chunk_long", plan=plan_l)
        assert res_l.ok and res_l.mode == "directory" and len(res_l.chunks) == 2
        assert [c["frames"] for c in res_l.chunks] == [40, 24] and [c["data_rows"] for c in res_l.chunks] == [40 * 144, 24 * 144]
        assert [c["first_frame_index"] for c in res_l.chunks] == [0, 40] and [c["last_frame_index"] for c in res_l.chunks] == [39, 63]
        merged_long = list(C.iter_export_rows(out / "chunk_long"))
        assert len(merged_long) == 64 * 144
        assert merged_long[39 * 144 + 143]["frame_index"] == "39" and merged_long[40 * 144]["frame_index"] == "40"
        # oversized single frame warnings | ZH: 单帧超过卷上限提示且不丢列
        r32 = make_rec(root / "rec32", 32, 32, 4)
        s32 = rec_open(r32)
        sel_o = C.Selection(layout="long", chunks=C.ChunkPolicy(mode="custom", custom_bytes=500))
        plan_o = C.build_plan(s32, sel_o)
        res_o = export(s32, sel_o, out, "oversize_bytes", plan=plan_o)
        assert res_o.ok and len(res_o.chunks) == 4 and [c["frames"] for c in res_o.chunks] == [1, 1, 1, 1]
        assert any(w["code"] == "oversized_frame_bytes" for w in res_o.warnings), res_o.warnings
        assert sum(c["data_rows"] for c in res_o.chunks) == 4 * 1024
        sel_o2 = C.Selection(layout="long", chunks=C.ChunkPolicy(mode="auto", max_bytes=256 * 1024 * 1024, max_data_rows=10))
        res_o2 = export(s32, sel_o2, out, "oversize_rows", plan=C.build_plan(s32, sel_o2))
        assert res_o2.ok and len(res_o2.chunks) == 4 and any(w["code"] == "oversized_frame_rows" for w in res_o2.warnings)
        assert all(c["data_rows"] == 1024 for c in res_o2.chunks)
        # multi-table column split keeps identical frame keys | ZH: 超宽表按测点拆表，保留相同帧键
        r8 = make_rec(root / "rec8", 12, 12, 8)
        s8 = rec_open(r8)
        sel_split = C.Selection(measures=("ohm", "code", "quality", "pressure"), split_columns=True, max_columns_per_table=40)
        plan_sp = C.build_plan(s8, sel_split)
        assert plan_sp.table_count == 18 and plan_sp.column_count == 37 and plan_sp.data_rows == 8 * 18, (plan_sp.table_count, plan_sp.column_count)
        assert any(w["code"] == "wide_columns_split" for w in plan_sp.warnings)
        res_sp = export(s8, sel_split, out, "wide_split", plan=plan_sp)
        assert res_sp.ok and res_sp.mode == "directory" and len(res_sp.csv_files) == 18
        assert res_sp.csv_files[0] == "table_0001_part_0001.csv"
        man_sp = C.load_export_manifest(out / "wide_split")
        assert man_sp["export"]["tables"][0]["frame_keys"] == ["frame_index", "seq", "device_us_raw", "host_rel_s", "host_utc"] and len(man_sp["export"]["tables"]) == 18
        seen_points = set(); seen_measures = set(); per_frame_cells = {}; frame0_named = {}
        for ti, fname in enumerate(res_sp.csv_files):
            tbl = man_sp["export"]["tables"][ti]
            rows_t = read_csv(out / "wide_split" / fname)
            assert rows_t[0][:5] == ["frame_index", "seq", "device_us_raw", "host_rel_s", "host_utc"]
            assert len(rows_t) - 1 == 8 and len(rows_t[0]) == 37
            for rc in tbl["points"]:
                key = tuple(rc)
                assert key not in seen_points, "point split across tables"
                seen_points.add(key)
            for c in tbl["columns"][5:]:
                seen_measures.add(c.split("_")[-1])
            for ri in range(8):
                per_frame_cells.setdefault(ri, []).extend(rows_t[ri + 1][5:])
                if ri == 0:
                    frame0_named.update(zip(tbl["columns"][5:], rows_t[ri + 1][5:]))
        assert len(seen_points) == 144 and seen_measures == {"ohm", "code", "quality", "kPa"}, (len(seen_points), seen_measures)
        assert all(len(v) == 144 * 4 for v in per_frame_cells.values())
        assert len(frame0_named) == 144 * 4 and len([k for k in frame0_named if k.startswith("R03C08_")]) == 4
        assert frame0_named["R03C08_ohm"] == C.format_ohm(float(r16.R16_LUT[int(codes_for(0, 12, 12)[2 * 12 + 7])]))
        # wide columns over 16,384 -> split by default; explicit confirm needed when unsplit | ZH: 超 16384 列拆分与确认
        rbig = make_rec(root / "rec100", 100, 100, 1)
        sbig = rec_open(rbig)
        sel_big = C.Selection(content="frame", layout="wide", measures=("ohm", "code", "quality", "pressure"))
        p_big = C.build_plan(sbig, sel_big)
        assert p_big.table_count == 3 and p_big.column_count <= 16384 and p_big.column_count_total == 3 * 5 + 40000
        assert p_big.excel["column_warning"] is False and p_big.excel["any_warning"] is False
        assert any(w["code"] == "wide_columns_split" for w in p_big.warnings)
        res_big = export(sbig, sel_big, out, "big_split", plan=p_big)
        assert res_big.ok and res_big.mode == "directory" and len(res_big.csv_files) == 3
        p_unsplit = C.build_plan(sbig, C.Selection(content="frame", layout="wide", measures=("ohm", "code", "quality", "pressure"), split_columns=False))
        assert p_unsplit.column_count == 40005 and p_unsplit.excel["column_warning"] is True and p_unsplit.excel["any_warning"] is True
        try:
            export(sbig, C.Selection(content="frame", layout="wide", measures=("ohm", "code", "quality", "pressure"), split_columns=False), out, "big_unsplit")
            raise AssertionError("expected excel_limit_ack_required")
        except C.CsvExportError as exc:
            assert exc.code == "excel_limit_ack_required"
        res_unsplit = export(sbig, C.Selection(content="frame", layout="wide", measures=("ohm", "code", "quality", "pressure"), split_columns=False, excel_ack=True), out, "big_unsplit")
        assert res_unsplit.ok and res_unsplit.mode == "single_file" and len(res_unsplit.csv_files) == 1
        big_rows = read_csv(out / "big_unsplit.csv")
        assert len(big_rows) - 1 == 1 and len(big_rows[0]) == 40005
        # Excel row limit warning on 500 Hz x 1 h single-file | ZH: 50 万行级 Excel 行上限警告
        syn = C.SyntheticFrameSource(rows=12, cols=12, frames=1_800_000, rate_hz=500.0)
        p_row = C.build_plan(syn, C.Selection(chunks=C.ChunkPolicy(mode="single")))
        assert p_row.excel["row_warning"] is True and p_row.excel["any_warning"] is True and p_row.data_rows == 1_800_000
        p_auto = C.build_plan(syn, C.Selection())
        assert p_auto.excel["row_warning"] is False and p_auto.excel["any_warning"] is False
        try:
            export(syn, C.Selection(chunks=C.ChunkPolicy(mode="single")), out, "syn_single", plan=p_row)
            raise AssertionError("expected excel_limit_ack_required")
        except C.CsvExportError as exc:
            assert exc.code == "excel_limit_ack_required"
        syn.close()
        src.close(); s32.close(); s8.close(); sbig.close()
        return {"chunks_frames": 4, "chunks_bytes": len(res_b.chunks), "chunks_seconds": 7, "long_chunks": [40, 24], "oversize": [4, 4], "column_split_tables": 18, "big_tables": 3, "unsplit_cols": 40005, "excel_row_warning": True}
    finally:
        shutil.rmtree(root, ignore_errors=True)

# ---------------------------------------------------------------------------
# Core: 13_A small sensor (9x9) on 12x12 board | ZH: 核心 · 13 大板接小阵列（9×9 on 12×12）
# ---------------------------------------------------------------------------
def case_core_mapping_sensor_9x9():
    root = mkroot("wb08_map_")
    try:
        out = root / "out"; out.mkdir()
        r = make_rec(root / "rec_map", 12, 12, 8, mapping=True, temps=2)
        src = rec_open(r)
        assert src.rows == 12 and src.cols == 12, "raw recording frames stay 12x12"
        # default = sensor coordinates 9x9 -> 81 points, 86 wide columns (5 common + 81), unused excluded | ZH: 默认传感器坐标 86 列
        sel = C.Selection()
        plan = C.build_plan(src, sel)
        assert plan.coordinate_space == "sensor" and plan.rows == 9 and plan.cols == 9 and plan.mapping_applied is True
        assert plan.column_count == 86 and plan.data_rows == 8 and plan.output_frames == 8, (plan.column_count, plan.data_rows)
        assert plan.source["geometry"] == {"rows": 12, "cols": 12}  # raw board size stays recorded | ZH: 原始板端尺寸仍记录
        assert plan.raw_rows == 12 and plan.raw_cols == 12 and plan.output_rows == 9 and plan.output_cols == 9
        res = export(src, sel, out, "sensor_wide", plan=plan)
        assert res.ok and res.frames_exported == 8
        rows = read_csv(out / "sensor_wide.csv")
        assert len(rows) - 1 == 8 and len(rows[0]) == 86 and rows[0][:5] == list(C.FRAME_KEYS)
        assert rows[0][5] == "R01C01_ohm" and rows[0][-1] == "R09C09_ohm"
        r0 = rows[1]
        assert r0[5] == C.format_ohm(float(r16.R16_LUT[1056])) == "132", r0[5]        # S[1,1] = D[5,9] -> 1000+12*4+8 = 1056
        assert r0[5 + 80] == C.format_ohm(float(r16.R16_LUT[1021])) == "127.625", r0[5 + 80]  # S[9,9] = D[2,10] -> 1021
        assert r0[5 + 1 * 9 + 0] == "", "S[2,1] = board(1,9) invalid code -> blank"
        assert r0[5 + 0 * 9 + 1] == C.format_ohm(float(r16.R16_LUT[1049])), "S[1,2] = board(5,2) -> 1000+12*4+1 = 1049"
        assert sum(1 for x in r0[5:86] if x != "") == 80, "81 sensor points: 80 valid + 1 invalid"
        # mapping metadata contract | ZH: 映射/上下文元数据契约
        meta = C.load_export_manifest(out / "sensor_wide.metadata.json")
        raw_meta = json.dumps(meta, ensure_ascii=False)
        recm = meta["record"]
        for key in ("board_raw_size", "output_size", "sensor_size", "coordinate_space", "mapping", "sensor", "profile", "curve", "wiring", "path", "compensation", "rate", "unused_vs_bad"):
            assert key in recm, key
        assert recm["board_raw_size"] == {"rows": 12, "cols": 12} and recm["output_size"] == {"rows": 9, "cols": 9}
        assert recm["coordinate_space"] == "sensor" and recm["mapping_applied"] is True
        mp = recm["mapping"]
        assert mp["present"] is True and mp["sensor_row_to_board_1based"] == MAP_ROW and mp["sensor_col_to_board_1based"] == MAP_COL
        assert mp["unused_board_rows_1based"] == UNUSED_R and mp["unused_board_cols_1based"] == UNUSED_C
        assert mp["axis_swap"] is False and mp["mapping_complete"] is True and mp["valid"] is True
        assert mp["sensor_context"]["rate"]["requested_hz"] == 500.0 and mp["sensor_context"]["rate"]["ack_hz"] == 500.0
        assert mp["sensor_context"]["rate"]["raw_frame"] == {"rows": 12, "cols": 12, "wire_bytes": 306, "note": "raw recorded frames remain at board size (e.g. 12x12 payload 288 B + header/CRC = 306 B); small-sensor output does not reduce scan/transfer rate"}
        assert recm["sensor"]["id"] == "S09" and recm["sensor"]["short_id"] == "S09" and recm["sensor"]["rows"] == 9
        assert recm["profile"]["id"] == "PROF-9" and recm["wiring"]["preset_id"] == "W-9" and recm["wiring"]["adapter"] == "ADP-9"
        assert recm["path"]["cable_ohm"] == 0.8 and recm["path"]["status"] == "recorded_not_compensated"
        assert recm["compensation"]["enabled"] is False and recm["compensation"]["applied"] is False
        assert recm["curve"]["version"] == "v2" and recm["resistance_compensation_applied"] is False
        assert recm["unused_vs_bad"]["unused_vs_bad"].startswith("unused board rows/cols") and "never marked as bad points" in recm["unused_vs_bad"]["unused_vs_bad"]
        assert meta["export"]["coordinate_space"] == "sensor" and meta["export"]["raw_geometry"] == {"rows": 12, "cols": 12} and meta["export"]["output_geometry"] == {"rows": 9, "cols": 9}
        assert "sensor-coordinate output 9x9" in meta["export"]["column_groups"]["coordinate_note"]
        assert "C:\\" not in raw_meta and "Users" not in raw_meta and "secret" not in raw_meta
        # measures: raw codes + quality move with the same index; pressure uses recorded curve; unused never appears | ZH: 原码/质量随索引搬运，未接不出现
        sel_q = C.Selection(measures=("code", "quality", "pressure"))
        pq = C.build_plan(src, sel_q)
        assert pq.column_count == 5 + 81 * 3 == 248
        export(src, sel_q, out, "sensor_quality", plan=pq)
        rq = read_csv(out / "sensor_quality.csv")
        hdr = rq[0]
        def cell(row, name):
            return row[hdr.index(name)]
        assert cell(rq[1], "R01C01_code") == "1056" and cell(rq[1], "R01C01_quality") == "ok" and cell(rq[1], "R01C01_kPa") != ""
        assert cell(rq[1], "R02C01_code") == "65535" and cell(rq[1], "R02C01_quality") == "invalid" and cell(rq[1], "R02C01_kPa") == ""
        assert not any(c.endswith("_ohm") for c in hdr), "ohm not selected in this export"
        assert len(hdr) == 5 + 81 * 3, "sensor output has exactly 81 mapped points; unused board channels are never added"
        assert cell(rq[1], "R06C04_code") == "1095", "R06C04 is sensor coordinate -> board(8,12) = 1000+84+11 = 1095, not unused board row 6 junk"
        # long & matrix in sensor coordinates | ZH: 传感器坐标长表与网格
        pl = C.build_plan(src, C.Selection(layout="long"))
        assert pl.data_rows == 8 * 81 and pl.column_count == 8
        export(src, C.Selection(layout="long"), out, "sensor_long", plan=pl)
        lr = list(C.iter_export_rows(out / "sensor_long.csv"))
        assert len(lr) == 8 * 81 and lr[0]["row1"] == "1" and lr[0]["col1"] == "1" and lr[0]["resistance_ohm"] == "132"
        assert lr[1]["col1"] == "2" and lr[1]["resistance_ohm"] == C.format_ohm(float(r16.R16_LUT[1049]))
        assert lr[9]["row1"] == "2" and lr[9]["col1"] == "1" and lr[9]["resistance_ohm"] == ""
        assert lr[80]["row1"] == "9" and lr[80]["col1"] == "9" and lr[80]["resistance_ohm"] == "127.625"
        pm = C.build_plan(src, C.Selection(content="frame", layout="matrix", frame_index=2))
        assert pm.data_rows == 9 and pm.column_count == 6 + 9
        export(src, C.Selection(content="frame", layout="matrix", frame_index=2), out, "sensor_grid", plan=pm)
        grid = read_csv(out / "sensor_grid.csv")
        assert len(grid) - 1 == 9 and grid[1][5] == "R01" and grid[1][6] == "132" and grid[2][6] == "" and grid[9][6 + 8] == "127.625"
        # estimate reflects output geometry & raw frame note | ZH: 估算按导出尺寸，并注明原始帧不变
        est = C.estimate_export(src, C.build_plan(src, sel), out)
        assert est["estimated_columns"] == 86 and est["output_geometry"] == {"rows": 9, "cols": 9} and est["raw_geometry"] == {"rows": 12, "cols": 12}
        assert est["raw_frame"]["wire_bytes"] == 306
        # default names distinguish sensor vs board diagnostic | ZH: 命名区分传感器/板端诊断
        info = src.summary()
        nm = C.default_export_name(info, "full_array", output_geometry={"rows": 9, "cols": 9}, coordinate_space="sensor", mapping_present=True)
        assert "_12x12to9x9_" in nm and "fullarray" in nm, nm
        nmb = C.default_export_name(info, "full_array", output_geometry={"rows": 12, "cols": 12}, coordinate_space="board_diagnostic", mapping_present=True)
        assert "boarddiag" in nmb, nmb
        # explicit board diagnostic export: raw 12x12 -> 144 points, 149 columns, includes unused raw readings | ZH: 显式板端诊断 149 列
        selb = C.Selection(coordinate_space="board")
        pb = C.build_plan(src, selb)
        assert pb.coordinate_space == "board_diagnostic" and pb.rows == 12 and pb.cols == 12 and pb.data_rows == 8
        assert pb.column_count == 149 and pb.mapping_applied is False
        assert any(w["code"] == "board_diagnostic_export" for w in pb.warnings)
        resb = export(src, selb, out, "board_diag", plan=pb)
        assert resb.ok and resb.frames_exported == 8
        rb = read_csv(out / "board_diag.csv")
        assert len(rb) - 1 == 8 and len(rb[0]) == 149
        assert rb[1][5 + 4 * 12 + 8] == C.format_ohm(float(r16.R16_LUT[1056]))  # board(5,9)
        assert rb[1][5 + 1 * 12 + 9] == C.format_ohm(float(r16.R16_LUT[1021]))  # board(2,10)
        assert rb[1][5 + 0 * 12 + 8] == "", "board(1,9) invalid code remains blank in board diagnostic"
        # unused cell board(6,4): row 6 unused -> junk[ (5+3+0)%5 = 3 ] = 0x7FFF; present only in board diagnostic | ZH: 未接通道原始读数仅在诊断导出出现
        assert rb[1][5 + 5 * 12 + 3] == C.format_ohm(float(r16.R16_LUT[0x7FFF])), rb[1][5 + 5 * 12 + 3]
        assert rb[1][5 + 5 * 12 + 3] == C.format_ohm(float(r16.R16_LUT[0x7FFF])), "unused board(6,4) raw junk reading only in board diagnostic"
        s_idx = rows[0].index("R06C04_ohm")
        assert rows[1][s_idx] == C.format_ohm(float(r16.R16_LUT[1095])), "sensor R06C04 maps to board(8,12), not board row 6 junk"
        metab = C.load_export_manifest(out / "board_diag.metadata.json")
        assert metab["record"]["coordinate_space"] == "board_diagnostic" and metab["record"]["output_size"] == {"rows": 12, "cols": 12}
        assert metab["record"]["mapping"]["unused_board_rows_1based"] == UNUSED_R
        assert any(w["code"] == "board_diagnostic_export" for w in metab["export"]["warnings"])
        # temperature stream on mapped source still records mapping snapshot | ZH: 温度流仍记录映射快照
        pt = C.build_plan(src, C.Selection(content="temperature"))
        assert pt.mapping["present"] is True and pt.mapping["sensor_row_to_board_1based"] == MAP_ROW
        rt = export(src, C.Selection(content="temperature"), out, "mapped_temps", plan=pt)
        mt = C.load_export_manifest(out / "mapped_temps.metadata.json")
        assert mt["record"]["mapping"]["present"] is True and mt["record"]["mapping"]["sensor_row_to_board_1based"] == MAP_ROW
        src.close()
        return {"sensor_columns": 86, "sensor_points": 81, "valid": 80, "invalid": 1, "board_columns": 149, "board_points": 144, "unused_rows": UNUSED_R, "unused_cols": UNUSED_C, "raw_frame_bytes": 306, "wire_frame_12x12": 306}
    finally:
        shutil.rmtree(root, ignore_errors=True)


# ---------------------------------------------------------------------------
# Core: mapping variants, injection & compensation | ZH: 核心 · 映射变体/注入/补偿
# ---------------------------------------------------------------------------
def case_core_mapping_variants():
    root = mkroot("wb08_mapv_")
    try:
        out = root / "out"; out.mkdir()
        old = make_rec(root / "rec_old", 12, 12, 8)
        src_old = rec_open(old)
        p_old = C.build_plan(src_old, C.Selection())
        assert p_old.coordinate_space == "sensor_identity" and p_old.rows == 12 and p_old.column_count == 149
        assert p_old.mapping["present"] is False and p_old.mapping["identity"] is True and "no mapping snapshot" in p_old.mapping["note"]
        res_old = export(src_old, C.Selection(), out, "old_identity")
        meta_old = C.load_export_manifest(out / "old_identity.metadata.json")
        assert meta_old["record"]["coordinate_space"] == "sensor_identity" and meta_old["record"]["output_size"] == {"rows": 12, "cols": 12}
        # injection via Selection.mapping (9x9 on old 12x12 record) | ZH: Selection.mapping 注入
        snap = mapping_snapshot()
        p_inj = C.build_plan(src_old, C.Selection(mapping=snap))
        assert p_inj.rows == 9 and p_inj.column_count == 86 and p_inj.mapping["injected"] is True and p_inj.mapping["source"] == "injected"
        res_inj = export(src_old, C.Selection(mapping=snap), out, "injected_sensor", plan=p_inj)
        assert res_inj.ok and len(read_csv(out / "injected_sensor.csv")[0]) == 86
        # injection via source.export_mapping attribute | ZH: 源适配器注入
        src_attr = rec_open(old)
        src_attr.export_mapping = snap
        p_attr = C.build_plan(src_attr, C.Selection())
        assert p_attr.rows == 9 and p_attr.column_count == 86 and p_attr.mapping["injected"] is True
        src_attr.close()
        # manifest["wiring"] flat snapshot & manifest["sensor_context"] top-level | ZH: manifest.wiring / sensor_context
        for key in ("wiring", "sensor_context"):
            r2 = make_rec(root / f"rec_{key}", 12, 12, 4, mapping=False)
            man = read_manifest(r2 / "manifest.json")
            if key == "wiring":
                man["wiring"] = snap
            else:
                man["sensor_context"] = sensor_context_payload(snap)
            (r2 / "manifest.json").write_text(json.dumps(man, ensure_ascii=False), encoding="utf-8")
            s2 = rec_open(r2)
            p2 = C.build_plan(s2, C.Selection())
            assert p2.rows == 9 and p2.column_count == 86 and p2.mapping["present"] is True, (key, p2.rows, p2.column_count, p2.mapping.get("present"))
            s2.close()
        # WiringCandidate row_to_sensor/col_to_sensor inverse | ZH: 划线候选逆映射
        cand = {"board_rows": 12, "board_cols": 12, "sensor_rows": 9, "sensor_cols": 9, "axis_swap": False, "mapping_complete": True,
                "row_to_sensor": [2, 9, 4, 7, 1, None, 5, 6, None, 8, None, 3],
                "col_to_sensor": [5, 2, None, 7, 8, 3, 6, None, 1, 9, None, 4]}
        p_cand = C.build_plan(src_old, C.Selection(mapping=cand))
        assert p_cand.mapping["sensor_row_to_board_1based"] == MAP_ROW and p_cand.mapping["sensor_col_to_board_1based"] == MAP_COL
        assert p_cand.mapping["unused_board_rows_1based"] == UNUSED_R and p_cand.mapping["unused_board_cols_1based"] == UNUSED_C
        # axis_swap semantics: S[sr,sc] = D[sc_to_b[sc], sr_to_b[sr]] | ZH: 整组轴交换语义
        swap = {"board_rows": 12, "board_cols": 12, "sensor_rows": 9, "sensor_cols": 9, "axis_swap": True, "mapping_complete": True,
                "sensor_row_to_board": list(range(1, 10)), "sensor_col_to_board": list(range(1, 10))}
        r_mapv = make_rec(root / "rec_mapv", 12, 12, 8, mapping=True)
        s_mapv = rec_open(r_mapv)
        p_swap = C.build_plan(s_mapv, C.Selection(mapping=swap))
        assert p_swap.rows == 9 and p_swap.column_count == 86 and p_swap.mapping["axis_swap"] is True
        export(s_mapv, C.Selection(mapping=swap), out, "axis_swap", plan=p_swap)
        s_mapv.close()
        sr = read_csv(out / "axis_swap.csv")
        assert sr[1][5] == C.format_ohm(float(r16.R16_LUT[1000]))          # S[1,1] = D[1,1]
        assert sr[1][6] == C.format_ohm(float(r16.R16_LUT[1012]))          # S[1,2] = D[2,1] -> 1012
        assert sr[1][5 + 9] == C.format_ohm(float(r16.R16_LUT[1001]))      # S[2,1] = D[1,2] -> 1001
        # incomplete mapping: sensor rejected, board diagnostic allowed & records undetermined | ZH: 未完成映射
        inc = {"board_rows": 12, "board_cols": 12, "sensor_rows": 9, "sensor_cols": 9, "axis_swap": False, "mapping_complete": False,
               "sensor_row_to_board": [5, 1, None, 3, 7, 8, 4, 10, 2], "sensor_col_to_board": list(MAP_COL),
               "undetermined_board_rows": [6, 9, 11], "unused_board_cols": list(UNUSED_C)}
        r_inc = make_rec(root / "rec_inc", 12, 12, 4, mapping=True, mapping_ctx=sensor_context_payload(inc))
        s_inc = rec_open(r_inc)
        try:
            C.build_plan(s_inc, C.Selection()); raise AssertionError("expected mapping_incomplete")
        except C.CsvExportError as exc:
            assert exc.code == "mapping_incomplete" and exc.details.get("undetermined_sensor_rows") == [3], exc.details
        p_inc_b = C.build_plan(s_inc, C.Selection(coordinate_space="board"))
        assert p_inc_b.rows == 12 and p_inc_b.column_count == 149
        codes_w = [w["code"] for w in p_inc_b.warnings]
        assert "board_diagnostic_export" in codes_w and "mapping_incomplete_board_diagnostic" in codes_w, codes_w
        res_inc = export(s_inc, C.Selection(coordinate_space="board"), out, "inc_board", plan=p_inc_b)
        assert res_inc.ok
        m_inc = C.load_export_manifest(out / "inc_board.metadata.json")
        mrec = m_inc["record"]["mapping"]
        assert mrec["mapping_complete"] is False and mrec["undetermined_sensor_rows_1based"] == [3] and mrec["valid"] is True
        assert 3 in mrec["undetermined_sensor_rows_1based"] and mrec["unused_board_cols_1based"] == UNUSED_C
        assert 6 in mrec["undetermined_board_rows_1based"]
        s_inc.close()
        # invalid mappings: duplicate / out-of-range / board dimension mismatch | ZH: 无效映射
        bad_cases = [
            ({"board_rows": 12, "board_cols": 12, "sensor_rows": 9, "sensor_cols": 9, "sensor_row_to_board": [5, 1, 12, 3, 7, 8, 4, 10, 5], "sensor_col_to_board": list(MAP_COL)}, "duplicate_channel"),
            ({"board_rows": 12, "board_cols": 12, "sensor_rows": 9, "sensor_cols": 9, "sensor_row_to_board": [5, 1, 13, 3, 7, 8, 4, 10, 2], "sensor_col_to_board": list(MAP_COL)}, "out_of_range"),
            ({"board_rows": 8, "board_cols": 8, "sensor_rows": 9, "sensor_cols": 9, "sensor_row_to_board": list(MAP_ROW), "sensor_col_to_board": list(MAP_COL)}, "board_dimension_mismatch"),
        ]
        for i, (badmap, reason) in enumerate(bad_cases):
            rb_ = make_rec(root / f"rec_bad{i}", 12, 12, 2, mapping=True, mapping_ctx=sensor_context_payload(badmap))
            sb_ = rec_open(rb_)
            try:
                C.build_plan(sb_, C.Selection()); raise AssertionError("expected invalid_mapping")
            except C.CsvExportError as exc:
                assert exc.code == "invalid_mapping" and exc.details.get("reason") == reason, (exc.code, exc.details, reason)
            pb_ = C.build_plan(sb_, C.Selection(coordinate_space="board"))
            assert pb_.rows == 12 and pb_.mapping["valid"] is False and pb_.mapping["reason"].startswith("invalid_mapping"), pb_.mapping.get("reason")
            assert pb_.mapping["mapping_complete"] is False
            sb_.close()
        # compensation snapshot recorded but NEVER subtracted from exported resistance | ZH: 补偿快照仅记录不扣减
        r_comp = make_rec(root / "rec_comp", 12, 12, 4, mapping=True, mapping_ctx=sensor_context_payload(mapping_snapshot(), comp_enabled=True))
        s_comp = rec_open(r_comp)
        p_comp = C.build_plan(s_comp, C.Selection())
        assert any(w["code"] == "compensation_snapshot_not_applied" for w in p_comp.warnings), [w["code"] for w in p_comp.warnings]
        res_comp = export(s_comp, C.Selection(), out, "comp_export", plan=p_comp)
        crow = read_csv(out / "comp_export.csv")[1]
        assert crow[5] == C.format_ohm(float(r16.R16_LUT[1056])) == "132", "path resistance must never be subtracted from raw resistance"
        m_comp = C.load_export_manifest(out / "comp_export.metadata.json")
        mrec = m_comp["record"]["mapping"]
        assert mrec["sensor_context"]["compensation"]["enabled"] is True and mrec["sensor_context"]["compensation"]["applied"] is False
        assert m_comp["record"]["resistance_compensation_applied"] is False and mrec["sensor_context"]["resistance_compensation_applied"] is False
        m_comp2 = m_comp["record"]["path"]
        assert m_comp2["cable_ohm"] == 0.8 and m_comp2["adapter_ohm"] == 0.2
        any_codes = [w["code"] for w in m_comp["export"]["warnings"]]
        assert "compensation_snapshot_not_applied" in any_codes
        s_comp.close()
        # rate snapshot from session (requested/ACK) | ZH: 速率快照
        r_rate = make_rec(root / "rec_rate", 12, 12, 2, mapping=True, session_extra={"mhz_req": 500000, "mhz_ack": 480000})
        s_rate = rec_open(r_rate)
        export(s_rate, C.Selection(), out, "rate_export")
        m_rate = C.load_export_manifest(out / "rate_export.metadata.json")
        rate = m_rate["record"]["mapping"]["sensor_context"]["rate"]
        assert rate["requested_hz"] == 500.0 and rate["ack_hz"] == 480.0 and rate["raw_frame"]["wire_bytes"] == 306
        s_rate.close()
        src_old.close()
        return {"injection": "selection+source_attr+manifest.wiring+manifest.sensor_context", "incomplete": "mapping_incomplete vs board diagnostic", "invalid_reasons": ["duplicate_channel", "out_of_range", "board_dimension_mismatch"], "axis_swap": True, "wiring_candidate_inverse": True, "compensation": "recorded not applied", "rate": [500.0, 480.0]}
    finally:
        shutil.rmtree(root, ignore_errors=True)

# ---------------------------------------------------------------------------
# Core: target validation & failure paths | ZH: 核心 · 目标校验与失败路径
# ---------------------------------------------------------------------------
def case_core_target_and_failures():
    root = mkroot("wb08_fail_")
    try:
        out = root / "out"; out.mkdir()
        r = make_rec(root / "rec", 12, 12, 64)
        src = rec_open(r)
        before_rec = tree_hash(r)
        # plan/estimate never write without an explicit export | ZH: 无显式导出不写任何文件
        C.estimate_export(src, C.build_plan(src, C.Selection()), out)
        assert list(out.iterdir()) == [], "planning/estimating must not write files"
        # Chinese folder & name | ZH: 中文目录与名称
        zh_dir = root / "中文 导出 目录"; zh_dir.mkdir()
        v = C.validate_target(zh_dir, "样片 A_全阵列")
        assert v["ok"] and v["target_csv"].endswith("样片 A_全阵列.csv")
        res_zh = export(src, C.Selection(), zh_dir, "样片 A_全阵列")
        assert res_zh.ok and (zh_dir / "样片 A_全阵列.csv").is_file() and (zh_dir / "样片 A_全阵列.metadata.json").is_file()
        # conflict: never overwrite; suggested name; meta/dir conflicts | ZH: 重名不覆盖并建议名称
        (out / "dup.csv").write_text("keep-existing", encoding="utf-8")
        v = C.validate_target(out, "dup")
        assert not v["ok"] and v["code"] == "target_exists" and v["suggested_name"] == "dup_2", v
        try:
            export(src, C.Selection(), out, "dup"); raise AssertionError("expected target_exists")
        except C.CsvExportError as exc:
            assert exc.code == "target_exists" and exc.details.get("suggested_name") == "dup_2"
        assert (out / "dup.csv").read_text(encoding="utf-8") == "keep-existing"
        res_sug = export(src, C.Selection(), out, v["suggested_name"])
        assert res_sug.ok and (out / "dup_2.csv").is_file() and (out / "dup.csv").read_text(encoding="utf-8") == "keep-existing"
        (out / "dupdir").mkdir()
        assert C.validate_target(out, "dupdir")["code"] == "target_exists" and C.validate_target(out, "dupdir")["suggested_name"] == "dupdir_2"
        (out / "dupmeta.metadata.json").write_text("{}", encoding="utf-8")
        assert C.validate_target(out, "dupmeta")["code"] == "target_exists"
        # invalid names | ZH: 非法名称
        for bad_name in ("", "CON", ".hidden", "a:b", "bad/name", "trail.", "x" * 130, "a*b"):
            v = C.validate_target(out, bad_name)
            assert v["code"] == "invalid_name", (bad_name, v["code"])
        # missing parent / parent is file / moving drive | ZH: 目录不存在/移动盘/父路径是文件
        v = C.validate_target(out / "missing_drive", "x")
        assert v["code"] == "parent_missing"
        f_parent = root / "afile.txt"; f_parent.write_text("x", encoding="utf-8")
        assert C.validate_target(f_parent, "x")["code"] == "parent_not_dir"
        # read-only hook | ZH: 只读注入
        assert C.validate_target(out, "ro", hooks=C.ExportHooks(writable=lambda p: False))["code"] == "parent_not_writable"
        # path too long | ZH: 路径过长
        deep = root
        while len(str(deep)) < 205:
            deep = deep / ("d" * 40)
        deep.mkdir(parents=True, exist_ok=True)
        v = C.validate_target(deep, "n" * 60)
        assert v["code"] == "path_too_long", (len(str(deep)), v["code"])
        # target inside source record / wrapping source | ZH: 禁止写入源记录目录
        assert C.validate_target(r, "rec", source=src)["code"] == "target_inside_source"
        assert C.validate_target(r.parent, r.name, source=src)["code"] == "target_inside_source"
        try:
            export(src, C.Selection(), r, "rec"); raise AssertionError("expected target_inside_source")
        except C.CsvExportError as exc:
            assert exc.code == "target_inside_source"
        assert tree_hash(r) == before_rec, "source record must not be modified by rejected exports"
        # write failures: disk full / permission / drive gone | ZH: 写入失败注入
        def fail_at(code, at=3):
            def _f(part, frames, nbytes):
                if frames >= at:
                    raise OSError(code, "injected failure")
            return _f
        for err_code, exp in ((errno.ENOSPC, "disk_full"), (errno.EACCES, "write_permission_denied"), (errno.ENOENT, "target_unavailable")):
            res = export(src, C.Selection(), out, f"fail_{exp}", hooks=C.ExportHooks(fail_write=fail_at(err_code)))
            assert not res.ok and res.code == exp, (res.ok, res.code, exp, res.message)
            assert not (out / f"fail_{exp}.csv").exists() and not [x for x in out.iterdir() if x.name.startswith(C.TMP_PREFIX)], list_temp_leftovers(out)
        # commit conflict after staging (another writer creates target before commit) | ZH: 提交前冲突
        def make_conflict(info):
            Path(info["target_csv"]).write_text("other-writer", encoding="utf-8")
        res_cc = export(src, C.Selection(), out, "commit_conflict", hooks=C.ExportHooks(before_commit=make_conflict))
        assert not res_cc.ok and res_cc.code == "target_exists"
        assert (out / "commit_conflict.csv").read_text(encoding="utf-8") == "other-writer"
        assert not [x for x in out.iterdir() if x.name.startswith(C.TMP_PREFIX)]
        # disk space preflight & runtime drop | ZH: 空间预检与运行中复查
        est_small = C.estimate_export(src, C.build_plan(src, C.Selection()), out, hooks=C.ExportHooks(free_bytes=lambda p: 100))
        assert est_small["sufficient"] is False and est_small["required_bytes"] == int(-(-est_small["estimated_bytes"] * 1.1 // 1))
        try:
            export(src, C.Selection(), out, "space_pre", hooks=C.ExportHooks(free_bytes=lambda p: 100)); raise AssertionError("expected insufficient_space")
        except C.CsvExportError as exc:
            assert exc.code == "insufficient_space"
        calls = {"n": 0}
        def free_seq(p):
            calls["n"] += 1
            return 100_000_000 if calls["n"] <= 1 else 100
        res_drop = export(src, C.Selection(), out, "space_drop", hooks=C.ExportHooks(free_bytes=free_seq))
        assert not res_drop.ok and res_drop.code == "insufficient_space" and calls["n"] >= 2, (res_drop.code, calls)
        assert not (out / "space_drop.csv").exists() and not [x for x in out.iterdir() if x.name.startswith(C.TMP_PREFIX)]
        # explicit cancel with cleanup | ZH: 取消清理
        ev = threading.Event()
        def on_frame(n, fi):
            if n >= 5:
                ev.set()
        res_c = export(src, C.Selection(), out, "cancel_x", cancel_event=ev, hooks=C.ExportHooks(after_frame=on_frame))
        assert not res_c.ok and res_c.code == "cancelled" and res_c.status == "cancelled" and res_c.cancelled is True and res_c.frames_exported == 5
        assert not (out / "cancel_x.csv").exists() and not [x for x in out.iterdir() if x.name.startswith(C.TMP_PREFIX)]
        assert tree_hash(r) == before_rec
        src.close()
        return {"chinese_dir": True, "conflict_suggest": "dup_2", "invalid_names": 8, "fail_codes": ["disk_full", "write_permission_denied", "target_unavailable"], "commit_conflict": "target_exists", "space_preflight": True, "runtime_space_drop": True, "cancel_cleaned": True}
    finally:
        shutil.rmtree(root, ignore_errors=True)


# ---------------------------------------------------------------------------
# Core: source mutation, recording-in-progress & drafts | ZH: 核心 · 源修改/录制中/草稿生命周期
# ---------------------------------------------------------------------------
def case_core_source_mutation_and_drafts():
    root = mkroot("wb08_draft_")
    try:
        out = root / "out"; out.mkdir()
        # formal record modified mid-export -> abort + cleanup | ZH: 导出期间源被修改
        r = make_rec(root / "rec_mod", 4, 4, 40)
        src = rec_open(r)
        def mutate(n, fi):
            if n == 10:
                with open(r / "frames.bin", "ab") as fh:
                    fh.write(b"x")
        res_m = export(src, C.Selection(), out, "src_modified", hooks=C.ExportHooks(after_frame=mutate))
        assert not res_m.ok and res_m.code == "source_modified" and not (out / "src_modified.csv").exists()
        assert not [x for x in out.iterdir() if x.name.startswith(C.TMP_PREFIX)]
        src.close()
        # incomplete saved record needs explicit ack; recording status rejected | ZH: 不完整记录需确认；录制中拒绝
        r_inc = make_rec(root / "rec_inc", 4, 4, 8)
        man = read_manifest(r_inc / "manifest.json")
        man["status"] = "incomplete"
        (r_inc / "manifest.json").write_text(json.dumps(man), encoding="utf-8")
        try:
            rec_open(r_inc); raise AssertionError("expected record_incomplete_ack_required")
        except C.CsvExportError as exc:
            assert exc.code == "record_incomplete_ack_required"
        s_inc = rec_open(r_inc, allow_incomplete=True)
        p_inc = C.build_plan(s_inc, C.Selection())
        assert any(w["code"] == "incomplete_source" for w in p_inc.warnings)
        res_inc = export(s_inc, C.Selection(), out, "incomplete_formal", plan=p_inc)
        m_inc = C.load_export_manifest(out / "incomplete_formal.metadata.json")
        assert res_inc.ok and m_inc["record"]["incomplete"] is True and m_inc["record"]["status"] == "incomplete"
        s_inc.close()
        r_rec = make_rec(root / "rec_recording", 4, 4, 8)
        man = read_manifest(r_rec / "manifest.json")
        man["status"] = "recording"
        man["recovery"] = {"in_progress": True}
        (r_rec / "manifest.json").write_text(json.dumps(man), encoding="utf-8")
        try:
            rec_open(r_rec); raise AssertionError("expected recording_in_progress")
        except C.CsvExportError as exc:
            assert exc.code == "recording_in_progress"
        # drafts via RecordingStore | ZH: 草稿生命周期
        ws = root / "ws"; idx = root / "recent.json"
        store = RS.RecordingStore(workspace_root=ws, recent_index_path=idx)
        board = {"key": "sim:L1:ABCD", "model": 0xFF01, "alias": "模拟板", "source": "sim", "board_id": "L1"}
        session = {"sid": 1, "boot": 1, "mode": 2, "single": False, "mhz_req": 500000, "mhz_ack": 500000, "direction": "FWD", "direction_code": 1, "started_utc": "2026-12-29T07:00:00Z"}
        ctx = {"app_version": "t", "board": board, "session": session, "info_by_role": {"1": {"rows": 4, "cols": 4, "data_len": 32}}, "calibration": None}
        d = store.begin_draft(board=board, session=session, rows=4, cols=4, name_hint="draft_ready")
        w = R.RecordingWriter(d.directory, ctx)
        store.bind_writer(d.draft_id, w)
        for i in range(12):
            w.add_frame(P.Frame(P.DATA, sid=1, seq=i, us=i * 2000, payload=codes_for(i, 4, 4)[:16].tobytes()), 1_000_000_000 + i * 2_000_000, 1_700_000_000_000_000_000 + i * 2_000_000)
        try:
            C.open_draft_source(store, d.draft_id); raise AssertionError("expected draft_in_progress")
        except C.CsvExportError as exc:
            assert exc.code == "draft_in_progress", exc.code
        w.close("stopped")
        fr = store.finalize_draft(d.draft_id, writer=w)
        assert fr.ok and fr.state == RS.STATE_READY, fr.to_dict()
        draft_dir = Path(d.directory)
        draft_before = tree_hash(draft_dir)
        dsrc = C.open_draft_source(store, d.draft_id)
        plan_d = C.build_plan(dsrc, C.Selection())
        assert plan_d.output_frames == 12
        res_d = export(dsrc, C.Selection(), out, "draft_export", plan=plan_d)
        assert res_d.ok and res_d.frames_exported == 12 and res_d.data_rows == 12
        assert len(store.read_recent_index().entries) == 0, "draft export must not add to Recent"
        assert store.load_draft(d.draft_id).state == RS.STATE_READY, "draft stays pending; never auto-published"
        assert tree_hash(draft_dir) == draft_before, "draft export must not modify the draft directory"
        dsrc.close()
        # interrupted draft requires ack | ZH: 中断草稿需确认
        d2 = store.begin_draft(board=board, session=session, rows=4, cols=4, name_hint="draft_intr")
        w2 = R.RecordingWriter(d2.directory, ctx)
        store.bind_writer(d2.draft_id, w2)
        for i in range(6):
            w2.add_frame(P.Frame(P.DATA, sid=1, seq=i, us=i * 2000, payload=codes_for(i, 4, 4)[:16].tobytes()), 1_000_000_000 + i * 2_000_000, 1_700_000_000_000_000_000 + i * 2_000_000)
        w2.close("lost")
        ir = store.mark_interrupted(d2.draft_id, writer=w2, reason="lost")
        assert ir.state == RS.STATE_INTERRUPTED, ir.to_dict()
        try:
            C.open_draft_source(store, d2.draft_id); raise AssertionError("expected draft_incomplete_ack_required")
        except C.CsvExportError as exc:
            assert exc.code == "draft_incomplete_ack_required"
        idsrc = C.open_draft_source(store, d2.draft_id, allow_incomplete=True)
        p_intr = C.build_plan(idsrc, C.Selection())
        assert any(w["code"] == "incomplete_source" for w in p_intr.warnings)
        res_i = export(idsrc, C.Selection(), out, "interrupted_draft", plan=p_intr)
        m_intr = C.load_export_manifest(out / "interrupted_draft.metadata.json")
        assert res_i.ok and m_intr["record"]["incomplete"] is True and m_intr["record"]["source_kind_label"] == "draft"
        assert store.load_draft(d2.draft_id).state == RS.STATE_INTERRUPTED and len(store.read_recent_index().entries) == 0
        idsrc.close()
        # draft metadata changed / draft disposed mid-export -> abort | ZH: 草稿被处置时中止
        d3 = store.begin_draft(board=board, session=session, rows=4, cols=4, name_hint="draft_busy")
        w3 = R.RecordingWriter(d3.directory, ctx)
        store.bind_writer(d3.draft_id, w3)
        for i in range(20):
            w3.add_frame(P.Frame(P.DATA, sid=1, seq=i, us=i * 2000, payload=codes_for(i, 4, 4)[:16].tobytes()), 1_000_000_000 + i * 2_000_000, 1_700_000_000_000_000_000 + i * 2_000_000)
        w3.close("stopped")
        assert store.finalize_draft(d3.draft_id, writer=w3).state == RS.STATE_READY
        d3src = C.open_draft_source(store, d3.draft_id)
        meta_path = Path(store.meta_dir) / f"{d3.draft_id}.json"
        def dispose(n, fi):
            if n == 4:
                mm = json.loads(meta_path.read_text(encoding="utf-8"))
                mm["state"] = "discarded"
                meta_path.write_text(json.dumps(mm), encoding="utf-8")
        res_dis = export(d3src, C.Selection(), out, "draft_disposed", hooks=C.ExportHooks(after_frame=dispose))
        assert not res_dis.ok and res_dis.code == "source_modified" and res_dis.details.get("reason") == "draft_meta_changed", (res_dis.code, res_dis.details)
        assert not (out / "draft_disposed.csv").exists() and not [x for x in out.iterdir() if x.name.startswith(C.TMP_PREFIX)]
        d3src.close()
        store.close()
        return {"formal_modified": "source_modified", "recording_in_progress": "recording_in_progress", "incomplete_ack": True, "draft_ready": "exported, not published, recent=0", "draft_interrupted_ack": True, "draft_disposed": "source_modified(draft_meta_changed)"}
    finally:
        shutil.rmtree(root, ignore_errors=True)


# ---------------------------------------------------------------------------
# Core: metadata, formula injection, no local paths | ZH: 核心 · 元数据/公式注入/无本机路径
# ---------------------------------------------------------------------------
def case_core_metadata_and_formula():
    root = mkroot("wb08_meta_")
    try:
        out = root / "out"; out.mkdir()
        rec_dir = root / "=cmd_record"
        cal = {"sensor_id": "=HYPERLINK(\"http://x\")", "version": "+v2", "unit_p": "kPa", "method": "pchip", "direction": "FWD",
               "points": [list(p) for p in CAL_POINTS], "source": r"C:\Users\secret\cal.csv", "notes": "secret-note"}
        r = make_rec(rec_dir, 12, 12, 16, alias="+SUM(A1)", sim=False, cal=cal)
        # provenance like a formally saved record | ZH: 模拟正式保存的 store.json 溯源
        (rec_dir / "store.json").write_text(json.dumps({"schema": "arrayreader.recording_store/1", "recording_id": "rec-test-123", "draft_id": "d1"}), encoding="utf-8")
        src = rec_open(r)
        sel = C.Selection(measures=("ohm", "quality", "pressure"))
        res = export(src, sel, out, "formula_case")
        assert res.ok
        meta = C.load_export_manifest(out / "formula_case.metadata.json")
        raw_meta = json.dumps(meta, ensure_ascii=False)
        raw_csv = read_bytes(out / "formula_case.csv").decode("utf-8-sig")
        assert meta["schema"] == C.SCHEMA and meta["export_id"] and meta["exported_utc"]
        assert meta["record"]["name"].startswith("'="), meta["record"]["name"]
        assert meta["record"]["board"]["alias"].startswith("'+"), meta["record"]["board"]["alias"]
        assert meta["record"]["calibration"]["sensor_id"].startswith("'="), meta["record"]["calibration"]["sensor_id"]
        assert meta["record"]["record_id"] == "rec-test-123" and meta["record"]["sim"] is False
        assert meta["record"]["geometry"] == {"rows": 12, "cols": 12} and meta["record"]["board_raw_size"] == {"rows": 12, "cols": 12}
        # no local user paths / notes anywhere | ZH: 不含本机用户路径/备注
        for needle in (str(root), str(rec_dir), "C:\\Users\\secret", "secret-note", "file:///", str(out)):
            assert needle not in raw_meta, f"metadata leaked local path/note: {needle}"
            assert needle not in raw_csv
        # CSV formula-injection surface: no cell starts with = + @ | ZH: CSV 单元格无公式前缀
        rows = read_csv(out / "formula_case.csv")
        for row in rows:
            for cell in row:
                assert not cell.startswith(("=", "+", "@")), (row[0], cell[:40])
        # metadata contract fields | ZH: 元数据字段契约
        ex = meta["export"]
        assert ex["format"]["encoding"] == "utf-8-sig" and ex["format"]["bom"] is True and ex["format"]["line_ending"] == "CRLF" and ex["format"]["delimiter"] == ","
        assert ex["row_count"]["data_rows"] == 16 and ex["row_count"]["frames"] == 16 and ex["row_count"]["formula"]["kind"] == "wide"
        assert ex["column_groups"]["frame_keys"] == list(C.FRAME_KEYS) and "R01C01_ohm" in ex["column_groups"]["measures"]["ohm"]["wide_suffix"] or ex["column_groups"]["measures"]["ohm"]["wide_suffix"] == "ohm"
        assert "ok" in ex["quality_definitions"] and "invalid" in ex["quality_definitions"]
        assert ex["time_definitions"]["host_rel_s"] and ex["time_definitions"]["device_us_raw"]
        assert meta["chunks"][0]["file"] == "formula_case.csv" and meta["chunks"][0]["data_rows"] == 16 and meta["chunks"][0]["sha256"]
        assert meta["chunks"][0]["key_range"]["frame_index"] == [0, 15]
        assert meta["actual"]["frames"] == 16 and meta["actual"]["data_rows"] == 16 and meta["actual"]["estimate_only"] is True
        assert meta["naming_time_zone"]["mode"] == "local" and meta["naming_time_zone"]["record_start_utc"]
        assert meta["output"]["mode"] == "single_file" and meta["output"]["csv_files"] == ["formula_case.csv"]
        assert meta["estimate"]["estimate_only"] is True and meta["estimate"]["method"] == "sampled_first_mid_last"
        src.close()
        return {"record_name": meta["record"]["name"], "alias": meta["record"]["board"]["alias"], "sensor_id": meta["record"]["calibration"]["sensor_id"], "record_id": "rec-test-123", "paths_absent": True, "formula_cells_starting_with_prefix": 0, "schema": C.SCHEMA}
    finally:
        shutil.rmtree(root, ignore_errors=True)


# ---------------------------------------------------------------------------
# Core: language independence | ZH: 核心 · 语言无关数值
# ---------------------------------------------------------------------------
def case_core_language_independence():
    root = mkroot("wb08_lang_")
    try:
        out_zh = root / "out_zh"; out_zh.mkdir(); out_en = root / "out_en"; out_en.mkdir()
        out = out_zh
        r = make_rec(root / "rec", 12, 12, 16, temps=2)
        src = rec_open(r)
        sel = C.Selection(measures=("ohm", "code", "quality", "pressure"))
        old = I18N.current_language()
        try:
            I18N.set_language("zh-CN")
            r_zh = export(src, sel, out_zh, "lang_case")
            r_t_zh = export(src, C.Selection(content="temperature"), out_zh, "lang_temp")
            I18N.set_language("en-US")
            r_en = export(src, sel, out_en, "lang_case")
            r_t_en = export(src, C.Selection(content="temperature"), out_en, "lang_temp")
        finally:
            I18N.set_language(old)
        assert r_zh.ok and r_en.ok and r_t_zh.ok and r_t_en.ok
        assert read_bytes(out_zh / "lang_case.csv") == read_bytes(out_en / "lang_case.csv"), "CSV bytes must not depend on UI language"
        assert read_bytes(out_zh / "lang_temp.csv") == read_bytes(out_en / "lang_temp.csv")
        mz = C.load_export_manifest(out_zh / "lang_case.metadata.json")
        me = C.load_export_manifest(out_en / "lang_case.metadata.json")
        for key in ("record", "export", "chunks"):
            assert mz[key] == me[key], key
        assert mz["actual"]["data_rows"] == me["actual"]["data_rows"] == 16
        assert mz["record"]["mapping"]["coordinate_space"] == "sensor_identity"
        src.close()
        return {"csv_identical_zh_en": True, "temperature_csv_identical": True, "metadata_record_export_chunks_identical": True}
    finally:
        shutil.rmtree(root, ignore_errors=True)

# ---------------------------------------------------------------------------
# Core: real-disk benchmark, ETA & cancel latency | ZH: 核心 · 实测吞吐/内存/取消延迟
# ---------------------------------------------------------------------------
def peak_working_set_mb():
    "ZH: 进程峰值工作集（Windows psapi；其他平台返回 None 并在结果中注明）。 EN: Process peak working set (Windows psapi; None elsewhere, noted in results)."
    try:
        import ctypes
        import ctypes.wintypes as wt
        class PMC(ctypes.Structure):
            _fields_ = [("cb", wt.DWORD), ("PageFaultCount", wt.DWORD), ("PeakWorkingSetSize", ctypes.c_size_t),
                        ("WorkingSetSize", ctypes.c_size_t), ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPagedPoolUsage", ctypes.c_size_t), ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaNonPagedPoolUsage", ctypes.c_size_t), ("PagefileUsage", ctypes.c_size_t),
                        ("PeakPagefileUsage", ctypes.c_size_t)]
        pmc = PMC()
        pmc.cb = ctypes.sizeof(PMC)
        k32 = ctypes.windll.kernel32
        psapi = ctypes.windll.psapi
        k32.GetCurrentProcess.restype = wt.HANDLE
        k32.GetCurrentProcess.argtypes = []
        psapi.GetProcessMemoryInfo.argtypes = [wt.HANDLE, ctypes.POINTER(PMC), wt.DWORD]
        psapi.GetProcessMemoryInfo.restype = wt.BOOL
        if psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb):
            return round(pmc.PeakWorkingSetSize / (1024 * 1024), 1)
    except Exception:
        pass
    return None


def case_core_benchmark_and_cancel():
    root = mkroot("wb08_bench_")
    try:
        out = root / "out"; out.mkdir()
        n = 30_000
        t_write = time.perf_counter()
        r = make_rec(root / "rec", 12, 12, n)
        write_s = time.perf_counter() - t_write
        src = rec_open(r)
        sel = C.Selection()
        plan = C.build_plan(src, sel)
        est = C.estimate_export(src, plan, out)
        peak_before = peak_working_set_mb()
        t0 = time.perf_counter()
        res = export(src, sel, out, "bench_wide", plan=plan, estimate=est)
        elapsed = time.perf_counter() - t0
        peak_after = peak_working_set_mb()
        assert res.ok and res.frames_exported == n and res.data_rows == n
        assert res.csv_files == ["bench_wide.csv"] and Path(res.csv_paths[0]).is_file()
        csv_bytes = Path(res.csv_paths[0]).stat().st_size
        assert csv_bytes == res.bytes_written and csv_bytes > 20_000_000, csv_bytes
        assert res.mode == "single_file" and res.total_bytes > res.bytes_written
        # first/last rows & throughput | ZH: 首末行与吞吐
        first_row = None; last_row = None; count = 0
        for row in C.iter_export_rows(out / "bench_wide.csv"):
            if count == 0:
                first_row = row
            last_row = row
            count += 1
        assert count == n and first_row["frame_index"] == "0" and last_row["frame_index"] == str(n - 1)
        assert last_row["host_rel_s"] == f"{(n - 1) * 0.002:.6f}" and last_row["R03C08_ohm"] == C.format_ohm(float(r16.R16_LUT[int(codes_for(n - 1, 12, 12)[2 * 12 + 7])]))
        est_err = abs(res.total_bytes - est["estimated_bytes"]) / est["estimated_bytes"]
        assert est_err < 0.25, (est_err, est["estimated_bytes"], res.total_bytes)
        throughput = n / elapsed if elapsed > 0 else 0
        mem_delta = (peak_after - peak_before) if (peak_after is not None and peak_before is not None) else None
        # background ExportJob: progress snapshot (ETA estimating -> measured) + cancel latency | ZH: 后台任务进度与取消延迟
        job = C.ExportJob(src, C.Selection(), str(out), "bench_cancel")
        job.start()
        snap = job.snapshot()
        deadline = time.perf_counter() + 20.0
        while time.perf_counter() < deadline and job.is_running():
            snap = job.snapshot()
            if snap.get("frames_total") and snap.get("frames_done", 0) >= 600 and snap.get("eta_s") is not None:
                break
            time.sleep(0.01)
        assert snap.get("frames_total") == n, snap
        assert snap.get("speed_frames_per_s") is not None and snap.get("eta_s") is not None, snap
        assert snap.get("bytes_total_estimate") == est["estimated_bytes"] and snap.get("chunks_total_estimate") == est["estimated_chunks"]
        t_cancel = time.perf_counter()
        job.cancel()
        res_c = job.wait(10.0)
        cancel_latency = time.perf_counter() - t_cancel
        assert res_c is not None and not res_c.ok and res_c.code == "cancelled" and res_c.cancelled is True
        assert cancel_latency < 2.0, cancel_latency
        assert not (out / "bench_cancel.csv").exists() and not [x for x in out.iterdir() if x.name.startswith(C.TMP_PREFIX)]
        assert job.snapshot().get("phase") == "cancelled"
        src.close()
        return {"frames": n, "source_write_s": round(write_s, 2), "export_elapsed_s": round(elapsed, 3), "throughput_rows_per_s": round(throughput, 1),
                "csv_bytes": csv_bytes, "total_bytes": res.total_bytes, "estimated_bytes": est["estimated_bytes"], "estimate_error": round(est_err, 4),
                "estimate_only": True, "peak_working_set_mb_before": peak_before, "peak_working_set_mb_after": peak_after, "peak_delta_mb": mem_delta,
                "memory_method": "Windows psapi PeakWorkingSetSize (process lifetime peak)", "cancel_latency_s": round(cancel_latency, 4),
                "eta_at_cancel_s": snap.get("eta_s"), "speed_at_cancel_rows_s": snap.get("speed_frames_per_s"), "chunks_total_estimate": snap.get("chunks_total_estimate")}
    finally:
        shutil.rmtree(root, ignore_errors=True)


# ---------------------------------------------------------------------------
# Core: synthetic 500 Hz x 1 h counted streaming | ZH: 核心 · 500Hz×1h 计数流式验证
# ---------------------------------------------------------------------------
def case_core_counted_500hz_1h():
    import tracemalloc
    detail = {}
    syn = C.SyntheticFrameSource(rows=12, cols=12, frames=1_800_000, rate_hz=500.0)
    try:
        # ---- long table: 1,800,000 frames x 144 points = 259,200,000 rows | ZH: 长表 2.592 亿数据行
        sel_l = C.Selection(layout="long")
        p_l = C.build_plan(syn, sel_l)
        assert p_l.output_frames == 1_800_000 and p_l.data_rows == 259_200_000 and p_l.column_count == 8
        assert abs(p_l.range_resolved["experiment_duration_s"] - 3599.998) < 1e-6, p_l.range_resolved["experiment_duration_s"]
        assert p_l.range_resolved["frames_total"] == 1_800_000
        est_l = C.estimate_export(syn, p_l, None)
        assert est_l["estimated_chunks"] == 260 and est_l["estimated_data_rows"] == 259_200_000, est_l["estimated_chunks"]
        peak_before_l = peak_working_set_mb()
        t0 = time.perf_counter()
        res_l = C.export_csv(syn, sel_l, None, None, plan=p_l, estimate=est_l, count_only=True)
        el_l = time.perf_counter() - t0
        peak_after_l = peak_working_set_mb()
        # bounded-memory probe under tracemalloc on 180,000 frames (same long-format loop) | ZH: 180k 帧 tracemalloc 峰值探针
        syn_small = C.SyntheticFrameSource(rows=12, cols=12, frames=180_000, rate_hz=500.0)
        try:
            p_small = C.build_plan(syn_small, C.Selection(layout='long'))
            tracemalloc.start()
            res_small = C.export_csv(syn_small, C.Selection(layout='long'), None, None, plan=p_small, count_only=True)
            _, peak_probe = tracemalloc.get_traced_memory()
            tracemalloc.stop()
            assert res_small.ok and res_small.data_rows == 180_000 * 144 and res_small.frames_exported == 180_000
            peak_probe_mb = round(peak_probe / (1024 * 1024), 2)
            assert peak_probe_mb < 64.0, peak_probe_mb
        finally:
            syn_small.close()
        assert res_l.ok and res_l.code == "counted" and res_l.dry_run is True and res_l.mode == "counted" and res_l.files_count == 0
        assert res_l.frames_exported == 1_800_000 and res_l.data_rows == 259_200_000
        chunks_l = res_l.chunks
        assert len(chunks_l) == 260, len(chunks_l)
        assert chunks_l[0]["frames"] == 6944 and chunks_l[0]["data_rows"] == 999_936
        assert chunks_l[-1]["frames"] == 1504 and chunks_l[-1]["data_rows"] == 216_576
        assert sum(c["frames"] for c in chunks_l) == 1_800_000 and sum(c["data_rows"] for c in chunks_l) == 259_200_000
        assert all(c["data_rows"] <= 1_000_000 and c["data_rows"] == c["frames"] * 144 for c in chunks_l)
        prev = -1
        for c in chunks_l:
            assert c["first_frame_index"] == prev + 1 and c["last_frame_index"] == c["first_frame_index"] + c["frames"] - 1, c
            prev = c["last_frame_index"]
        assert prev == 1_799_999
        assert all(c["key_range"]["frame_index"][0] == c["first_frame_index"] for c in chunks_l)
        bytes_ratio_l = abs(est_l["estimated_bytes"] - res_l.total_bytes) / res_l.total_bytes
        assert bytes_ratio_l < 0.25, (est_l["estimated_bytes"], res_l.total_bytes)
        detail["long"] = {"frames": res_l.frames_exported, "data_rows": res_l.data_rows, "chunks": len(chunks_l),
                          "tracemalloc_probe_180k_peak_mb": peak_probe_mb, "peak_working_set_mb_before": peak_before_l, "peak_working_set_mb_after": peak_after_l,
                          "first_chunk": [chunks_l[0]["frames"], chunks_l[0]["data_rows"], chunks_l[0]["bytes"]],
                          "last_chunk": [chunks_l[-1]["frames"], chunks_l[-1]["data_rows"], chunks_l[-1]["bytes"]],
                          "counted_csv_bytes": res_l.total_bytes, "estimated_bytes": est_l["estimated_bytes"], "estimate_error": round(bytes_ratio_l, 4),
                          "elapsed_s": round(el_l, 2), "memory_method": "tracemalloc probe on 180k frames + Windows psapi working set on 1.8M frames"}
        # ---- wide table: 1,800,000 rows, 256 MiB byte-chunk boundaries | ZH: 宽表 180 万行、256MiB 字节分卷
        p_w = C.build_plan(syn, C.Selection())
        assert p_w.data_rows == 1_800_000 and p_w.column_count == 149 and p_w.excel["row_warning"] is False
        est_w = C.estimate_export(syn, p_w, None)
        peak_before_w = peak_working_set_mb()
        t0 = time.perf_counter()
        res_w = C.export_csv(syn, C.Selection(), None, None, plan=p_w, estimate=est_w, count_only=True)
        el_w = time.perf_counter() - t0
        peak_after_w = peak_working_set_mb()
        assert res_w.ok and res_w.frames_exported == 1_800_000 and res_w.data_rows == 1_800_000
        chunks_w = res_w.chunks
        assert len(chunks_w) == est_w["estimated_chunks"], (len(chunks_w), est_w["estimated_chunks"])
        header_w = 3 + len(",".join(p_w.tables[0]["columns"]).encode("utf-8")) + 2
        frame_bytes = int(round(float(est_w["avg_frame_bytes"][0])))
        assert 800 < frame_bytes < 1600, frame_bytes
        limit = C.DEFAULT_MAX_CHUNK_BYTES
        assert all(c["bytes"] <= limit for c in chunks_w)
        assert chunks_w[-1]["frames"] == 1_800_000 - sum(c["frames"] for c in chunks_w[:-1])
        for c in chunks_w[:-1]:
            assert c["bytes"] + frame_bytes > limit, "non-last chunk must be filled until the next frame would exceed 256 MiB"
            assert c["bytes"] == header_w + c["frames"] * frame_bytes
        assert all(c["bytes"] == header_w + c["frames"] * frame_bytes for c in chunks_w)
        assert sum(c["frames"] for c in chunks_w) == 1_800_000 and all(c["frames"] == c["data_rows"] for c in chunks_w)
        prev = -1
        for c in chunks_w:
            assert c["first_frame_index"] == prev + 1
            prev = c["last_frame_index"]
        assert prev == 1_799_999
        bytes_ratio_w = abs(est_w["estimated_bytes"] - res_w.total_bytes) / res_w.total_bytes
        bytes_ratio_w = abs(est_w["estimated_bytes"] - res_w.total_bytes) / res_w.total_bytes
        assert bytes_ratio_w < 0.25, (est_w["estimated_bytes"], res_w.total_bytes)
        detail["wide"] = {"frames": res_w.frames_exported, "chunks": len(chunks_w), "first_chunk_frames": chunks_w[0]["frames"],
                          "peak_working_set_mb_before": peak_before_w, "peak_working_set_mb_after": peak_after_w,
                          "chunk_limit_bytes": limit, "frame_bytes": frame_bytes, "counted_csv_bytes": res_w.total_bytes,
                          "estimated_bytes": est_w["estimated_bytes"], "estimate_error": round(bytes_ratio_w, 4),
                          "elapsed_s": round(el_w, 2)}
        # ---- 32x32 current simulator profile 10 Hz x 1 h (36,000 frames) | ZH: 32×32 10Hz×1h 模拟档
        syn32 = C.SyntheticFrameSource(rows=32, cols=32, frames=36_000, rate_hz=10.0)
        try:
            p32 = C.build_plan(syn32, C.Selection())
            assert p32.column_count == 1029 and p32.data_rows == 36_000 and p32.output_frames == 36_000
            assert abs(p32.range_resolved["experiment_duration_s"] - 3599.9) < 1e-6
            assert p32.excel["row_warning"] is False
            est32 = C.estimate_export(syn32, p32, None)
            res32 = C.export_csv(syn32, C.Selection(), None, None, plan=p32, estimate=est32, count_only=True)
            assert res32.ok and res32.data_rows == 36_000 and len(res32.chunks) >= 1
            assert sum(c["frames"] for c in res32.chunks) == 36_000
            err32 = abs(est32["estimated_bytes"] - res32.total_bytes) / res32.total_bytes
            assert err32 < 0.25, (est32["estimated_bytes"], res32.total_bytes)
            detail["sim32_10hz_1h"] = {"frames": 36_000, "chunks": len(res32.chunks), "counted_csv_bytes": res32.total_bytes,
                                       "estimated_bytes": est32["estimated_bytes"], "estimate_error": round(err32, 4),
                                       "mb": round(res32.total_bytes / 1e6, 2), "reference_table_mb": 198}
        finally:
            syn32.close()
        # ---- 32x32 x 500 Hz storage capacity projection (synthetic assumption, NOT a board capability) | ZH: 32×32 500Hz 容量推算（非板卡能力）
        syn32f = C.SyntheticFrameSource(rows=32, cols=32, frames=18_000, rate_hz=500.0)
        try:
            p32f = C.build_plan(syn32f, C.Selection())
            assert p32f.column_count == 1029 and p32f.data_rows == 18_000
            est32f = C.estimate_export(syn32f, p32f, None)
            res32f = C.export_csv(syn32f, C.Selection(), None, None, plan=p32f, estimate=est32f, count_only=True)
            assert res32f.ok and res32f.frames_exported == 18_000 and sum(c["frames"] for c in res32f.chunks) == 18_000
            per_frame = res32f.total_bytes / 18_000.0
            projected_1h = per_frame * 1_800_000.0
            # 32x32 synthetic ohm value 1292.625 (8 chars) -> ~9.3 KB/frame; the 5,494 B/frame table row assumes shorter averaged values.
            assert 8_000 < per_frame < 11_000, per_frame
            assert abs(projected_1h - per_frame * 1_800_000.0) < 1.0 and 14_000_000_000 < projected_1h < 20_000_000_000, projected_1h
            detail["sim32_500hz_projection"] = {"counted_frames": 18_000, "bytes_per_frame": round(per_frame, 1),
                                                 "projected_1h_bytes": int(projected_1h), "projected_1h_gb": round(projected_1h / 1e9, 2),
                                                 "reference_table_bytes_per_frame": 5494, "reference_table_1h_gb": 9.89,
                                                 "note": "synthetic storage capacity projection only (value text width 1292.625 -> ~9.3 KB/frame vs table sample average 5,494 B/frame); not an expanded simulator/board INFO capability"}
        finally:
            syn32f.close()
        return detail
    finally:
        syn.close()


# ---------------------------------------------------------------------------
# Core: sanitized samples | ZH: 核心 · 脱敏小样例
# ---------------------------------------------------------------------------
def case_core_samples():
    root = mkroot("wb08_samples_")
    try:
        SAMPLES.mkdir(parents=True, exist_ok=True)
        for p in SAMPLES.iterdir():
            if p.is_file():
                p.unlink()
        r_map = make_rec(root / "map", 12, 12, 8, mapping=True, temps=2, alias="样片A", uid="0000A1B2")
        s_map = rec_open(r_map)
        specs = [
            ("sample_12x12_to_9x9_sensor_wide", C.Selection(), "sensor sensor-coordinate wide ohm (86 cols)"),
            ("sample_12x12_board_diagnostic_wide", C.Selection(coordinate_space="board"), "explicit board diagnostic wide ohm (149 cols)"),
            ("sample_12x12_to_9x9_sensor_long", C.Selection(layout="long"), "sensor-coordinate long table (648 rows)"),
            ("sample_temperature_events", C.Selection(content="temperature"), "independent temperature event stream"),
        ]
        out_files = []
        for name, sel, desc in specs:
            res = export(s_map, sel, SAMPLES, name)
            assert res.ok, (name, res.code, res.message)
            out_files.append(name + ".csv")
            out_files.append(name + ".metadata.json")
        s_map.close()
        r_old = make_rec(root / "legacy", 12, 12, 8, mapping=False, alias="样片A", uid="0000A1B2")
        s_old = rec_open(r_old)
        res_old = export(s_old, C.Selection(), SAMPLES, "sample_legacy_12x12_wide")
        assert res_old.ok
        out_files += ["sample_legacy_12x12_wide.csv", "sample_legacy_12x12_wide.metadata.json"]
        s_old.close()
        # validate samples | ZH: 校验样例内容与脱敏
        sw = read_csv(SAMPLES / "sample_12x12_to_9x9_sensor_wide.csv")
        bw = read_csv(SAMPLES / "sample_12x12_board_diagnostic_wide.csv")
        lw = list(C.iter_export_rows(SAMPLES / "sample_12x12_to_9x9_sensor_long.csv"))
        tw = read_csv(SAMPLES / "sample_temperature_events.csv")
        ow = read_csv(SAMPLES / "sample_legacy_12x12_wide.csv")
        assert len(sw[0]) == 86 and len(sw) - 1 == 8 and sw[0][5] == "R01C01_ohm"
        assert len(bw[0]) == 149 and len(bw) - 1 == 8
        assert len(lw) == 8 * 81 and len(tw) - 1 == 4 and len(ow[0]) == 149 and len(ow) - 1 == 8
        meta = C.load_export_manifest(SAMPLES / "sample_12x12_to_9x9_sensor_wide.metadata.json")
        assert meta["record"]["mapping"]["unused_board_rows_1based"] == UNUSED_R and meta["record"]["mapping"]["unused_board_cols_1based"] == UNUSED_C
        assert meta["record"]["sensor"]["short_id"] == "S09" and meta["record"]["sim"] is True
        total = 0
        for fname in out_files:
            fp = SAMPLES / fname
            assert fp.is_file()
            raw = fp.read_bytes()
            total += len(raw)
            text = raw.decode("utf-8-sig")
            for needle in (str(root), "C:\\Users", "secret", "Users\\23111"):
                assert needle not in text, (fname, needle)
            assert str(SAMPLES) not in text, fname
        assert total < 1_500_000, total
        files = []
        for fname in sorted(out_files):
            fp = SAMPLES / fname
            files.append({"file": fname, "bytes": fp.stat().st_size, "sha256": hashlib.sha256(fp.read_bytes()).hexdigest()[:16]})
        return {"sample_files": len(files), "total_bytes": total, "files": files}
    finally:
        shutil.rmtree(root, ignore_errors=True)

# ---------------------------------------------------------------------------
# UI helpers | ZH: 界面测试辅助
# ---------------------------------------------------------------------------
def qt_app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def ui_modules():
    import importlib
    UI = importlib.import_module("arrayreader.ui.csv_export_ui")
    TH = importlib.import_module("arrayreader.ui.theme")
    return UI, TH


def qt_pump(sec=0.06):
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    end = time.perf_counter() + float(sec)
    while time.perf_counter() < end:
        if app is not None:
            app.processEvents()
        time.sleep(0.004)
    if app is not None:
        app.processEvents()


def qt_wait(cond, timeout=10.0):
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    end = time.perf_counter() + float(timeout)
    while time.perf_counter() < end:
        if app is not None:
            app.processEvents()
        try:
            if cond():
                return True
        except Exception:
            pass
        time.sleep(0.006)
    try:
        return bool(cond())
    except Exception:
        return False


class HostStub:
    "ZH: 导出向导宿主替身（真实 QSettings/RecordingStore/Recording/Engine 替身；不启动主窗口）。 EN: Export wizard host stand-in (real QSettings/RecordingStore/Recording plus a stub engine; no MainWindow)."
    def __init__(self, root, *, recording=None, store=None, hooks=None, extra_sources=None, mapping=None, board=None,
                 replay_index=0, engine=None, heat=None):
        from PySide6.QtCore import QSettings
        self.root = Path(root)
        self.settings = QSettings(str(self.root / "settings.ini"), QSettings.IniFormat)
        self.recording_store = store if store is not None else RS.RecordingStore(workspace_root=str(self.root / "ws"), recent_index_path=str(self.root / "recent.json"))
        self.recording = recording
        self.replay_index = int(replay_index or 0)
        self.engine = engine
        self.heat = heat
        self.board = board
        self.csv_export_hooks = hooks or C.ExportHooks(documents_dir=lambda: str(self.root / "docs"))
        self.csv_export_extra_sources = list(extra_sources or [])
        if mapping is not None:
            self.csv_export_mapping = mapping
        self.exported = []
    def _current_board(self):
        return self.board
    def on_csv_exported(self, res):
        self.exported.append(res)


def make_store_draft(store, *, n=8, rows=4, cols=4, ready=True, interrupted=False, name="draft"):
    "ZH: 在隔离 RecordingStore 中创建草稿；ready/interrupted 会关闭写入并整理，active 保留写入器。 EN: Create a draft in an isolated store; ready/interrupted close+finalize; active keeps the writer."
    board = {"key": "sim:L1:ABCD", "model": 0xFF01, "alias": "模拟板A", "source": "sim", "board_id": "L1"}
    session = {"sid": 1, "boot": 1, "mode": 2, "single": False, "mhz_req": 500000, "mhz_ack": 500000, "direction": "FWD", "direction_code": 1, "started_utc": "2026-12-29T07:00:00Z"}
    ctx = {"app_version": "1.0.0-test", "board": board, "session": session, "info_by_role": {"1": {"rows": rows, "cols": cols, "data_len": 2 * rows * cols}}, "calibration": None}
    d = store.begin_draft(board=board, session=session, rows=rows, cols=cols, name_hint=name)
    w = R.RecordingWriter(d.directory, ctx)
    store.bind_writer(d.draft_id, w)
    for i in range(n):
        w.add_frame(P.Frame(P.DATA, sid=1, seq=i, us=i * 2000, payload=codes_for(i, rows, cols)[: rows * cols].tobytes()),
                    1_000_000_000 + i * 2_000_000, 1_700_000_000_000_000_000 + i * 2_000_000)
    if ready or interrupted:
        w.close("test")
        if interrupted:
            store.mark_interrupted(d.draft_id, writer=w, reason="lost")
        else:
            store.finalize_draft(d.draft_id, writer=w)
    return d, w


def close_active_draft(store, d, w):
    try:
        if w is not None and not getattr(w, "closed", False):
            w.close("cleanup")
        try:
            store.finalize_draft(d.draft_id, writer=w)
        except Exception:
            pass
        try:
            store.discard_draft(d.draft_id, confirm=True)
        except Exception:
            pass
    except Exception:
        pass


def live_board(codes, rows=12, cols=12, frames=10, key="sim:L1:ABCD", alias="模拟板A"):
    sess = SimpleNamespace(sid=7, boot=1, mode=2, single=False, mhz_req=500000, mhz_ack=500000, direction=1,
                           owner_port="sim", started_wall=time.time(), frames=frames)
    return SimpleNamespace(key=key, model=0xFF01, uid_hex="A1B2C3D4", alias=alias, source="sim", rows=rows, cols=cols,
                           info=SimpleNamespace(app_version="1.0.0-test", hw_revision=1),
                           latest_codes=codes, latest_seq=frames - 1, latest_us=(frames - 1) * 2000,
                           latest_host=time.monotonic(), latest_wall=time.time(), frames_in_session=frames,
                           session=sess, state="capturing", recorder=None)


def open_ui(root, host, *, prefill=None, sources=None, hooks=None, opener=None):
    UI, TH = ui_modules()
    qt_app()
    dlg = UI.CsvExportDialog(host, prefill=prefill, sources=sources, hooks=hooks, opener=opener)
    dlg.show()
    qt_pump(0.05)
    return dlg, UI, TH


def close_ui(dlg):
    try:
        if dlg.is_exporting():
            dlg.cancel_and_wait(5.0)
        dlg.close()
        dlg.deleteLater()
    except Exception:
        pass
    qt_pump(0.08)


# ---------------------------------------------------------------------------
# UI: sources, summary, drafts, frozen current frame & prefill | ZH: 向导来源/摘要/草稿/冻结当前帧/预填
# ---------------------------------------------------------------------------
def case_ui_sources_prefill_current_frame():
    root = mkroot("wb08_ui_src_")
    store = None
    active = []
    dialogs = []
    try:
        out = root / "out"; out.mkdir(); docs = root / "docs"; docs.mkdir()
        mapped_rec = make_rec(root / "mapped_rec", 12, 12, 8, mapping=True)
        plain_rec = make_rec(root / "plain_rec", 12, 12, 16)
        recent_rec = make_rec(root / "recent_rec", 12, 12, 6)
        store = RS.RecordingStore(workspace_root=str(root / "ws"), recent_index_path=str(root / "recent.json"))
        assert store.add_recent(recent_rec, origin="opened").ok
        d_ready, w_ready = make_store_draft(store, n=8, name="ready_draft")
        d_intr, w_intr = make_store_draft(store, n=6, interrupted=True, name="interrupted_draft")
        d_active, w_active = make_store_draft(store, n=5, ready=False, name="active_draft")
        active.append((store, d_active, w_active))
        live_codes = codes_for(3, 12, 12).copy()
        board = live_board(live_codes, 12, 12, frames=10)
        cal = {"sensor_id": "S09", "version": "v2", "method": "pchip", "direction": "FWD", "points": [list(x) for x in CAL_POINTS]}
        engine = SimpleNamespace(calibrations={board.key: cal})
        hooks = C.ExportHooks(documents_dir=lambda: str(docs), open_folder=lambda p: True)
        host = HostStub(root, recording=R.Recording(mapped_rec), store=store, hooks=hooks, board=board, engine=engine, replay_index=3)
        dlg, UI, TH = open_ui(root, host, hooks=hooks)
        dialogs.append(dlg)
        assert qt_wait(lambda: dlg.preview_ready(), 12.0), (dlg.plan_info_label.text(), dlg._last_error_text)
        # sources list | ZH: 来源列表
        choices = dlg.source_choices()
        kinds = [c.kind for c in choices]
        assert kinds[0] == "formal_record" and "draft" in kinds and "recent" in kinds and "current_frame" in kinds, kinds
        assert any(c.kind == "draft" and c.draft_id == d_intr.draft_id and c.interrupted and c.available for c in choices)
        active_choice = next(c for c in choices if c.kind == "draft" and c.draft_id == d_active.draft_id)
        assert active_choice.available is False and "结束录制" in active_choice.reason or "end recording" in active_choice.reason.lower(), active_choice.reason
        # default = opened record (mapped 9x9), summary fields | ZH: 默认来源为已打开映射记录
        assert dlg.source_choice().kind == "formal_record"
        txt = dlg.source_info_label.text()
        for needle in ("mapped_rec", "正式记录", "仿真", "测试板A", "12×12", "FWD", "sid 7", "有效帧数 8", "S09", "v2", "pchip"):
            assert needle in txt, (needle, txt)
        ml = dlg.mapping_label.text()
        assert "9×9" in ml and "81" in ml and "86" in ml and "未接行 [6,9,11]" in ml and "板端诊断 144 点" in ml, ml
        plan_txt = dlg.plan_info_label.text()
        assert "命中帧数 8" in plan_txt and "列 86" in plan_txt and "首/末原帧号 0 / 7" in plan_txt, plan_txt
        assert "仅估算" in dlg.estimate_label.text() and "10%" in dlg.estimate_label.text()
        assert dlg.export_btn.isEnabled() and not dlg.isModal()
        assert list(docs.iterdir()) == [] and list(out.iterdir()) == [], "opening the wizard must not write anything"
        # ready draft source | ZH: 已完成草稿
        assert dlg.select_source("draft:" + d_ready.draft_id)
        assert qt_wait(lambda: dlg.preview_ready(), 10.0), dlg._last_error_text
        stxt = dlg.source_info_label.text()
        assert "ready_draft" in stxt and "草稿" in stxt and "4×4" in stxt, stxt
        assert "命中帧数 8" in dlg.plan_info_label.text() and dlg.export_btn.isEnabled()
        # interrupted draft requires ack | ZH: 中断草稿需确认
        assert dlg.select_source("draft:" + d_intr.draft_id)
        qt_pump(0.25)
        assert dlg.ack_check.isVisible() and not dlg.ack_check.isChecked() and not dlg.export_btn.isEnabled()
        assert "中断" in dlg.source_reason_label.text() or "interrupted" in dlg.source_reason_label.text().lower(), dlg.source_reason_label.text()
        dlg.ack_check.setChecked(True)
        assert qt_wait(lambda: dlg.preview_ready(), 10.0), dlg._last_error_text
        assert dlg.export_btn.isEnabled() and "命中帧数 6" in dlg.plan_info_label.text()
        # active draft unavailable with explanation | ZH: 录制中草稿不可用并说明
        assert dlg.select_source("draft:" + d_active.draft_id)
        qt_pump(0.2)
        assert not dlg.export_btn.isEnabled()
        assert "结束录制" in dlg.source_reason_label.text() or "end recording" in dlg.source_reason_label.text().lower(), dlg.source_reason_label.text()
        # recent record source | ZH: 最近记录来源
        assert dlg.select_source("recent:" + str(recent_rec))
        assert qt_wait(lambda: dlg.preview_ready(), 10.0), dlg._last_error_text
        assert "recent_rec" in dlg.source_info_label.text() and "最近记录" in dlg.source_combo.currentText(), (dlg.source_info_label.text(), dlg.source_combo.currentText())
        assert "命中帧数 6" in dlg.plan_info_label.text()
        # current frame frozen at dialog open; mutating live codes afterwards must not change export | ZH: 当前帧冻结
        assert dlg.select_source("current_frame")
        assert qt_wait(lambda: dlg.preview_ready(), 10.0), dlg._last_error_text
        assert dlg.content_combo.currentData() == "frame"
        assert "冻结原帧号 9" in dlg.source_info_label.text() and "冻结" in dlg.source_info_label.text()
        live_codes[:] = 0  # mutate live after freeze
        dlg.parent_edit.setText(str(out))
        dlg.name_edit.setText("frozen_live")
        assert qt_wait(lambda: dlg.preview_ready(), 10.0), dlg._last_error_text
        assert dlg.export_btn.isEnabled()
        assert dlg._start_export()
        assert qt_wait(lambda: (not dlg.is_exporting()) and dlg.current_result() is not None, 15.0)
        res_live = dlg.current_result()
        assert res_live.ok and res_live.frames_exported == 1
        lrows = read_csv(out / "frozen_live.csv")
        assert len(lrows) - 1 == 1 and lrows[1][0] == "9" and lrows[1][6] == "0.125", lrows[1][:10]
        assert lrows[1][5] == "0"  # R01C01 = 0 ohm; R01C02 = 0.125 proves frozen (mutated live would be 0)
        assert host.exported and host.exported[-1].ok
        # prefill from heat/trend: points & frame | ZH: 热图/趋势预填
        dlg2 = UI.CsvExportDialog(host, prefill={"content": "points", "points": [(2, 7), (0, 0)], "frame_index": 3}, hooks=hooks)
        dialogs.append(dlg2)
        dlg2.show(); qt_pump(0.05)
        assert dlg2.content_combo.currentData() == "points" and dlg2.points_edit.text() == "R03C08,R01C01", dlg2.points_edit.text()
        assert qt_wait(lambda: dlg2.preview_ready(), 10.0), dlg2._last_error_text
        assert dlg2.current_plan().column_count == 5 + 2 and dlg2.current_plan().output_frames == 8
        dlg2.close(); dialogs.remove(dlg2)
        dlg3 = UI.CsvExportDialog(host, prefill={"content": "frame", "layout": "wide", "frame_index": 3}, hooks=hooks)
        dialogs.append(dlg3)
        dlg3.show(); qt_pump(0.05)
        assert dlg3.content_combo.currentData() == "frame" and dlg3.layout_combo.currentData() == "wide" and dlg3.frame_spin.value() == 3
        assert qt_wait(lambda: dlg3.preview_ready(), 10.0), dlg3._last_error_text
        p3 = dlg3.current_plan()
        assert p3.output_frames == 1 and p3.range_resolved["first_frame_index"] == 3 and p3.column_count == 86
        assert "命中帧数 1" in dlg3.plan_info_label.text() and "3 / 3" in dlg3.plan_info_label.text()
        dlg3.close(); dialogs.remove(dlg3)
        # open_csv_export_dialog reuse & availability helper | ZH: 入口复用与可用性
        avail, reason = UI.csv_export_available(host)
        assert avail is True and reason == ""
        dlg4 = UI.open_csv_export_dialog(host, prefill={"content": "full_array"}, hooks=hooks)
        dialogs.append(dlg4)
        qt_pump(0.1)
        dlg5 = UI.open_csv_export_dialog(host, prefill={"content": "full_array"}, hooks=hooks)
        assert dlg5 is dlg4, "open_csv_export_dialog should reuse the visible wizard"
        assert dlg4.isVisible() and not dlg4.isModal()
        assert host._csv_export_dialog is dlg4 or getattr(host, "_csv_export_dialog", None) is dlg4
        for d in list(dialogs):
            close_ui(d)
        dialogs.clear()
        return {"sources": sorted(set(kinds)), "opened_mapping": "9x9/86 cols", "draft_ready": True, "draft_interrupted_ack": True, "active_draft_unavailable": True, "recent_source": True, "frozen_live": lrows[1][:8], "prefill_points": "R03C08,R01C01", "prefill_frame": 3, "wizard_reused": True, "writes_on_open": 0}
    finally:
        for d in list(dialogs):
            close_ui(d)
        for st, dd, ww in active:
            close_active_draft(st, dd, ww)
        for d, w in ((locals().get("d_ready"), locals().get("w_ready")), (locals().get("d_intr"), locals().get("w_intr"))):
            pass
        try:
            if store is not None:
                store.close()
        except Exception:
            pass
        shutil.rmtree(root, ignore_errors=True)

# ---------------------------------------------------------------------------
# UI: ranges/extraction/estimate/location/conflict/space/Excel | ZH: 向导范围/抽取/位置/冲突/空间/Excel
# ---------------------------------------------------------------------------
def case_ui_ranges_location_excel():
    root = mkroot("wb08_ui_range_")
    dialogs = []
    try:
        out = root / "out"; out.mkdir(); docs = root / "docs"; docs.mkdir()
        rec = make_rec(root / "rec", 12, 12, 64)
        store = RS.RecordingStore(workspace_root=str(root / "ws"), recent_index_path=str(root / "recent.json"))
        hooks = C.ExportHooks(documents_dir=lambda: str(docs), open_folder=lambda p: True)
        host = HostStub(root, recording=R.Recording(rec), store=store, hooks=hooks, replay_index=5)
        dlg, UI, TH = open_ui(root, host, hooks=hooks)
        dialogs.append(dlg)
        assert qt_wait(lambda: dlg.preview_ready(), 10.0), dlg._last_error_text
        # default location = documents suggestion (first run) | ZH: 首次位置为系统文档建议目录
        assert dlg.parent_edit.text() == str(docs), dlg.parent_edit.text()
        dlg.parent_edit.setText(str(out)); dlg.name_edit.setText("ui_range")
        assert qt_wait(lambda: dlg.preview_ready(), 10.0), dlg._last_error_text
        assert str(out) in dlg.target_label.text() and dlg.export_btn.isEnabled()
        # time range [0.02, 0.06) -> frames 10..29 | ZH: 时间范围
        dlg.range_combo.setCurrentIndex(dlg.range_combo.findData("time"))
        dlg.time_start_edit.setText("00:00:00.020000"); dlg.time_end_edit.setText("00:00:00.060000")
        assert qt_wait(lambda: dlg.preview_ready(), 10.0), dlg._last_error_text
        p = dlg.current_plan()
        assert p.output_frames == 20 and p.range_resolved["first_frame_index"] == 10 and p.range_resolved["last_frame_index"] == 29, p.range_resolved
        ptext = dlg.plan_info_label.text()
        assert "命中帧数 20" in ptext and "10 / 29" in ptext and "实际覆盖 0.04 s" in ptext, ptext
        assert dlg.export_btn.isEnabled()
        # every N = 5 -> 4 output frames, labelled sampled not averaged | ZH: 每 5 帧取 1
        dlg.extract_combo.setCurrentIndex(dlg.extract_combo.findData("every_n")); dlg.extract_n_spin.setValue(5)
        assert qt_wait(lambda: dlg.preview_ready(), 10.0), dlg._last_error_text
        p = dlg.current_plan()
        assert p.output_frames == 4 and p.range_hit_frames == 20 and p.sampled is True
        assert "抽取后输出 4 帧（范围内 20 帧）" in dlg.plan_info_label.text() and "sampled, not averaged" in dlg.plan_info_label.text()
        assert "sampled, not averaged" in dlg.extract_note_label.text() and ("抽取，未平均" in dlg.warn_label.text() or "Sampled, not averaged" in dlg.warn_label.text()), dlg.warn_label.text()
        # every dt = 0.02 s over frames 0.02..0.058 -> frames 0.02 & 0.04 -> 2 output | ZH: 每 20ms 取首个
        dlg.extract_combo.setCurrentIndex(dlg.extract_combo.findData("every_dt")); dlg.extract_dt_edit.setText("00:00:00.020000")
        assert qt_wait(lambda: dlg.preview_ready(), 10.0), dlg._last_error_text
        assert dlg.current_plan().output_frames == 2, dlg.current_plan().output_frames
        # frame range 5..9, last 10s, custom duration | ZH: 帧区间/最后 N 秒/自定义时长
        dlg.extract_combo.setCurrentIndex(dlg.extract_combo.findData("none"))
        dlg.range_combo.setCurrentIndex(dlg.range_combo.findData("frames"))
        dlg.frame_start_spin.setValue(5); dlg.frame_end_spin.setValue(9)
        assert qt_wait(lambda: dlg.preview_ready(), 10.0), dlg._last_error_text
        assert dlg.current_plan().output_frames == 5 and dlg.current_plan().range_resolved["first_frame_index"] == 5
        dlg.range_combo.setCurrentIndex(dlg.range_combo.findData("last"))
        assert qt_wait(lambda: dlg.preview_ready(), 10.0), dlg._last_error_text
        assert dlg.current_plan().output_frames == 64, "last 10 s covers the whole 0.128 s record"
        dlg.range_combo.setCurrentIndex(dlg.range_combo.findData("duration"))
        dlg.dur_start_edit.setText("00:00:00.010000"); dlg.dur_len_edit.setText("00:00:00.020000")
        assert qt_wait(lambda: dlg.preview_ready(), 10.0), dlg._last_error_text
        assert dlg.current_plan().output_frames == 10 and dlg.current_plan().range_resolved["first_frame_index"] == 5
        dlg.range_combo.setCurrentIndex(dlg.range_combo.findData("all"))
        assert qt_wait(lambda: dlg.preview_ready(), 10.0), dlg._last_error_text
        # Chinese folder, custom name, remember only after success | ZH: 中文目录/重名/成功后记忆
        zh_out = root / "中文 导出"; zh_out.mkdir()
        dlg.parent_edit.setText(str(zh_out)); dlg.name_edit.setText("样片A_全阵列"); dlg.remember_check.setChecked(True)
        assert qt_wait(lambda: dlg.preview_ready(), 10.0), dlg._last_error_text
        assert dlg._start_export()
        assert qt_wait(lambda: (not dlg.is_exporting()) and dlg.current_result() is not None, 15.0)
        res = dlg.current_result()
        assert res.ok and (zh_out / "样片A_全阵列.csv").is_file() and res.data_rows == 64
        assert dlg.settings.value(UI.SETTINGS_REMEMBER) == "1" and str(dlg.settings.value(UI.SETTINGS_LAST_DIR)) == str(zh_out)
        assert dlg.open_folder_btn.isVisible() and "导出成功" in dlg.result_label.text() and "未加入最近记录" in dlg.result_label.text()
        assert len(store.read_recent_index().entries) == 0
        assert UI.resolve_start_dir(dlg.settings, hooks) == (str(zh_out), "last")
        dlg.settings.setValue(UI.SETTINGS_DEFAULT_DIR, str(docs)); dlg.settings.setValue(UI.SETTINGS_REMEMBER, "0"); dlg.settings.sync()
        assert UI.resolve_start_dir(dlg.settings, hooks) == (str(docs), "default")
        dlg.settings.remove(UI.SETTINGS_DEFAULT_DIR); dlg.settings.sync()
        assert UI.resolve_start_dir(dlg.settings, hooks) == (str(docs), "documents")
        # remember off -> success does not update last | ZH: 关闭记住不更新上次位置
        dlg.settings.remove(UI.SETTINGS_LAST_DIR); dlg.settings.sync()
        dlg.remember_check.setChecked(False); dlg.name_edit.setText("样片A_不记忆"); dlg.parent_edit.setText(str(zh_out))
        assert qt_wait(lambda: dlg.preview_ready(), 10.0), dlg._last_error_text
        assert dlg._start_export()
        assert qt_wait(lambda: (not dlg.is_exporting()) and (dlg.current_result() or {}).ok, 15.0)
        assert dlg.settings.value(UI.SETTINGS_REMEMBER) == "0" and not str(dlg.settings.value(UI.SETTINGS_LAST_DIR, "") or "")
        # conflict -> suggested name -> export keeps existing | ZH: 重名冲突与建议名称
        (out / "ui_conflict.csv").write_text("keep-ui", encoding="utf-8")
        dlg.parent_edit.setText(str(out)); dlg.name_edit.setText("ui_conflict")
        assert qt_wait(lambda: dlg.preview_ready(), 10.0)
        assert not dlg.export_btn.isEnabled() and dlg.suggest_btn.isVisible()
        assert "已存在" in dlg.target_status_label.text() or "already exists" in dlg.target_status_label.text().lower(), dlg.target_status_label.text()
        dlg.suggest_btn.click(); qt_pump(0.05)
        assert dlg.name_edit.text() == "ui_conflict_2", dlg.name_edit.text()
        assert qt_wait(lambda: dlg.preview_ready(), 10.0), dlg._last_error_text
        assert dlg.export_btn.isEnabled()
        assert dlg._start_export()
        assert qt_wait(lambda: (not dlg.is_exporting()) and (dlg.current_result() or {}).ok, 15.0)
        assert (out / "ui_conflict.csv").read_text(encoding="utf-8") == "keep-ui" and (out / "ui_conflict_2.csv").is_file()
        # missing folder / removed drive -> explained, export disabled | ZH: 目录不存在（移动盘断开）
        dlg.parent_edit.setText(str(root / "missing_drive")); dlg.name_edit.setText("ui_missing")
        assert qt_wait(lambda: dlg.preview_ready(), 10.0)
        assert not dlg.export_btn.isEnabled() and ("不存在" in dlg.target_status_label.text() or "does not exist" in dlg.target_status_label.text())
        # write failure (disk full) in background -> failed result, no target/temp | ZH: 后台写失败
        dlg2 = UI.CsvExportDialog(host, hooks=C.ExportHooks(documents_dir=lambda: str(docs), fail_write=lambda part, frames, nb: (_ for _ in ()).throw(OSError(errno.ENOSPC, "full")) if frames >= 2 else None))
        dialogs.append(dlg2); dlg2.show(); qt_pump(0.05)
        dlg2.parent_edit.setText(str(out)); dlg2.name_edit.setText("ui_disk_full")
        assert qt_wait(lambda: dlg2.preview_ready(), 10.0), dlg2._last_error_text
        assert dlg2._start_export()
        assert qt_wait(lambda: (not dlg2.is_exporting()) and dlg2.current_result() is not None, 15.0)
        rf = dlg2.current_result()
        assert not rf.ok and rf.code == "disk_full"
        assert "磁盘已满" in dlg2.result_label.text() or "Disk full" in dlg2.result_label.text(), dlg2.result_label.text()
        assert not (out / "ui_disk_full.csv").exists() and not [x for x in out.iterdir() if x.name.startswith(C.TMP_PREFIX)]
        dlg2.close(); dialogs.remove(dlg2)
        # insufficient space -> estimate warning & export disabled | ZH: 空间不足提示并禁用
        dlg3 = UI.CsvExportDialog(host, hooks=C.ExportHooks(documents_dir=lambda: str(docs), free_bytes=lambda p: 100))
        dialogs.append(dlg3); dlg3.show(); qt_pump(0.05)
        dlg3.parent_edit.setText(str(out)); dlg3.name_edit.setText("ui_no_space")
        assert qt_wait(lambda: dlg3.preview_ready(), 10.0), dlg3._last_error_text
        assert "空间不足" in dlg3.warn_label.text() or "Not enough space" in dlg3.warn_label.text(), dlg3.warn_label.text()
        assert not dlg3.export_btn.isEnabled() and dlg3._start_export() is False
        dlg3.close(); dialogs.remove(dlg3)
        # 100x100 wide + 4 measures: split by default; unsplit needs Excel confirmation | ZH: 超宽 Excel 列限制确认
        big_rec = make_rec(root / "big_rec", 100, 100, 1)
        out2 = root / "out2"; out2.mkdir()
        host2 = HostStub(root / "h2", recording=R.Recording(big_rec), hooks=hooks)
        dlg4, _, _ = open_ui(root, host2, hooks=hooks, prefill={"content": "frame", "layout": "wide", "measures": ["ohm", "code", "quality", "pressure"]})
        dialogs.append(dlg4)
        dlg4.parent_edit.setText(str(out2)); dlg4.name_edit.setText("ui_big")
        assert qt_wait(lambda: dlg4.preview_ready(), 15.0), dlg4._last_error_text
        assert dlg4.current_plan().table_count == 3 and "列 16381" in dlg4.plan_info_label.text(), dlg4.plan_info_label.text()
        assert not dlg4.excel_check.isVisible() and dlg4.export_btn.isEnabled()
        assert "宽表" not in dlg4.warn_label.text() or "拆" in dlg4.warn_label.text()
        dlg4.split_check.setChecked(False)
        assert qt_wait(lambda: dlg4.preview_ready(), 15.0), dlg4._last_error_text
        assert dlg4.current_plan().column_count == 40005 and dlg4.excel_check.isVisible() and not dlg4.excel_check.isChecked()
        assert not dlg4.export_btn.isEnabled() and ("列上限" in dlg4.excel_warn_label.text() or "column limit" in dlg4.excel_warn_label.text())
        dlg4.excel_check.setChecked(True)
        qt_pump(0.05)
        assert dlg4.export_btn.isEnabled()
        assert dlg4._start_export()
        assert qt_wait(lambda: (not dlg4.is_exporting()) and (dlg4.current_result() or {}).ok, 25.0)
        big_rows = read_csv(out2 / "ui_big.csv")
        assert len(big_rows) - 1 == 1 and len(big_rows[0]) == 40005
        assert host2.settings.value(UI.SETTINGS_REMEMBER, "0") == "0"
        for d in list(dialogs):
            close_ui(d)
        dialogs.clear()
        store.close()
        return {"time_range": [10, 29, 20], "every_n": 4, "every_dt": 2, "frames": 5, "last_10s": 64, "duration": 10, "chinese_dir": True, "remember": "last/default/documents", "conflict_suggested": "ui_conflict_2", "disk_full_ui": True, "space_ui": True, "excel_cols": 40005, "split_tables": 3}
    finally:
        for d in list(dialogs):
            close_ui(d)
        shutil.rmtree(root, ignore_errors=True)


# ---------------------------------------------------------------------------
# UI: background export progress, cancel, switch record, close block | ZH: 后台进度/取消/切换记录/关闭保护
# ---------------------------------------------------------------------------
def case_ui_background_cancel_switch_close():
    root = mkroot("wb08_ui_bg_")
    dialogs = []
    try:
        out = root / "out"; out.mkdir(); docs = root / "docs"; docs.mkdir()
        recA = make_rec(root / "recA", 12, 12, 200)
        recB = make_rec(root / "recB", 12, 12, 30)
        store = RS.RecordingStore(workspace_root=str(root / "ws"), recent_index_path=str(root / "recent.json"))
        state = {"host": None, "opened": []}
        def on_frame(n, fi):
            if n == 30 and state["host"] is not None:
                state["host"].recording = R.Recording(recB)
                state["host"].replay_index = 7
                state["opened"].append(n)
        hooks = C.ExportHooks(documents_dir=lambda: str(docs), open_folder=lambda p: state.__setitem__("folder", p) or True, after_frame=on_frame)
        host = HostStub(root, recording=R.Recording(recA), store=store, hooks=hooks, replay_index=2)
        state["host"] = host
        beforeA = tree_hash(recA)
        dlg, UI, TH = open_ui(root, host, hooks=hooks)
        dialogs.append(dlg)
        assert qt_wait(lambda: dlg.preview_ready(), 10.0), dlg._last_error_text
        dlg.parent_edit.setText(str(out)); dlg.name_edit.setText("switch_export"); dlg.remember_check.setChecked(True)
        assert qt_wait(lambda: dlg.preview_ready(), 10.0), dlg._last_error_text
        assert dlg.export_btn.isEnabled() and not dlg.is_modal() if hasattr(dlg, "is_modal") else not dlg.isModal()
        assert dlg._start_export()
        assert qt_wait(lambda: (not dlg.is_exporting()) and dlg.current_result() is not None, 20.0)
        res = dlg.current_result()
        assert res.ok and res.frames_exported == 200, (res.ok, res.code, res.frames_exported)
        assert state["opened"] == [30], "after_frame hook must have switched the host record mid-export"
        assert host.recording is not None and Path(host.recording.path).name == "recB" and host.replay_index == 7
        rows = read_csv(out / "switch_export.csv")
        assert len(rows) - 1 == 200 and rows[-1][0] == "199", "export must keep reading the originally selected record even if the host switches"
        assert tree_hash(recA) == beforeA and len(store.read_recent_index().entries) == 0
        assert dlg.settings.value(UI.SETTINGS_LAST_DIR) == str(out) and dlg.settings.value(UI.SETTINGS_REMEMBER) == "1"
        dlg.open_folder_btn.click(); qt_pump(0.05)
        assert state.get("folder") == str(out), state.get("folder")
        assert host.exported and host.exported[-1].ok
        dlg.close(); dialogs.remove(dlg); qt_pump(0.1)
        # cancel mid-export: progress metrics, cancel latency, cleanup | ZH: 中途取消延迟与清理
        host.recording = R.Recording(recA)
        slow_hooks = C.ExportHooks(documents_dir=lambda: str(docs), after_frame=lambda n, fi: time.sleep(0.004))
        dlg2, _, _ = open_ui(root, host, hooks=slow_hooks)
        dialogs.append(dlg2)
        dlg2.parent_edit.setText(str(out)); dlg2.name_edit.setText("cancel_ui")
        assert qt_wait(lambda: dlg2.preview_ready(), 10.0), dlg2._last_error_text
        assert dlg2._start_export()
        assert qt_wait(lambda: dlg2.is_exporting() and dlg2._job is not None and dlg2._job.snapshot().get("frames_done", 0) >= 20, 10.0)
        qt_pump(0.25)
        prog = dlg2.progress_label.text(); meta = dlg2.progress_meta_label.text()
        assert ("已处理" in prog or "Processed" in prog) and ("帧/秒" in meta or "frames/s" in meta), (prog, meta)
        assert ("已写" in prog or "written" in prog) and ("分卷" in prog or "chunk" in prog)
        t_cancel = time.perf_counter()
        assert dlg2.cancel_export() is True
        assert qt_wait(lambda: (not dlg2.is_exporting()) and dlg2.current_result() is not None, 8.0)
        cancel_latency = time.perf_counter() - t_cancel
        rc = dlg2.current_result()
        assert not rc.ok and rc.code == "cancelled" and cancel_latency < 2.0, (rc.code, cancel_latency)
        assert not (out / "cancel_ui.csv").exists() and not [x for x in out.iterdir() if x.name.startswith(C.TMP_PREFIX)]
        assert "已取消" in dlg2.progress_label.text() or "Cancelled" in dlg2.progress_label.text()
        assert "已取消" in dlg2.result_label.text() or "cancelled" in dlg2.result_label.text().lower()
        dlg2.close(); dialogs.remove(dlg2); qt_pump(0.1)
        # close blocked while exporting -> cancel_and_wait -> close | ZH: 导出中关闭被阻止，取消后关闭
        slow2 = C.ExportHooks(documents_dir=lambda: str(docs), after_frame=lambda n, fi: time.sleep(0.005))
        dlg3, _, _ = open_ui(root, host, hooks=slow2)
        dialogs.append(dlg3)
        dlg3.parent_edit.setText(str(out)); dlg3.name_edit.setText("close_blocked")
        assert qt_wait(lambda: dlg3.preview_ready(), 10.0), dlg3._last_error_text
        assert dlg3._start_export()
        assert qt_wait(lambda: dlg3.is_exporting() and dlg3._job is not None and dlg3._job.snapshot().get("frames_done", 0) >= 5, 10.0)
        assert UI.any_csv_export_running() is True
        dlg3.close(); qt_pump(0.1)
        assert dlg3.isVisible(), "close must be blocked while exporting"
        assert ("取消导出" in dlg3.status_label.text()) or ("Cancel export" in dlg3.status_label.text()), dlg3.status_label.text()
        res3 = dlg3.cancel_and_wait(5.0)
        assert res3 is not None and res3.code == "cancelled"
        qt_pump(0.1)
        assert UI.any_csv_export_running() is False
        dlg3.close(); dialogs.remove(dlg3); qt_pump(0.1)
        assert not dlg3.isVisible()
        assert not (out / "close_blocked.csv").exists() and not [x for x in out.iterdir() if x.name.startswith(C.TMP_PREFIX)]
        # write failure in UI background | ZH: 界面写失败
        fail_hooks = C.ExportHooks(documents_dir=lambda: str(docs), fail_write=lambda part, frames, nb: (_ for _ in ()).throw(OSError(errno.EACCES, "denied")) if frames >= 2 else None)
        dlg4, _, _ = open_ui(root, host, hooks=fail_hooks)
        dialogs.append(dlg4)
        dlg4.parent_edit.setText(str(out)); dlg4.name_edit.setText("ui_perm_fail")
        assert qt_wait(lambda: dlg4.preview_ready(), 10.0), dlg4._last_error_text
        assert dlg4._start_export()
        assert qt_wait(lambda: (not dlg4.is_exporting()) and dlg4.current_result() is not None, 15.0)
        r4 = dlg4.current_result()
        assert not r4.ok and r4.code == "write_permission_denied"
        assert ("权限不足" in dlg4.result_label.text()) or ("Permission denied" in dlg4.result_label.text()), dlg4.result_label.text()
        assert not (out / "ui_perm_fail.csv").exists() and not [x for x in out.iterdir() if x.name.startswith(C.TMP_PREFIX)]
        assert UI.cancel_all_csv_exports() == []
        for d in list(dialogs):
            close_ui(d)
        dialogs.clear()
        store.close()
        return {"switch_record_mid_export": "original record exported (200 rows), host switched to recB", "progress_metrics": {"label": prog, "meta": meta}, "cancel_latency_s": round(cancel_latency, 4), "close_blocked": True, "write_failure_ui": "write_permission_denied", "open_folder": state.get("folder")}
    finally:
        for d in list(dialogs):
            close_ui(d)
        shutil.rmtree(root, ignore_errors=True)


# ---------------------------------------------------------------------------
# UI: mapping sensor vs board diagnostic & incomplete mapping | ZH: 向导映射/板端诊断/未完成映射
# ---------------------------------------------------------------------------
def case_ui_mapping_and_board_diagnostic():
    root = mkroot("wb08_ui_map_")
    dialogs = []
    try:
        out = root / "out"; out.mkdir(); docs = root / "docs"; docs.mkdir()
        rec = make_rec(root / "mapped_rec", 12, 12, 8, mapping=True)
        store = RS.RecordingStore(workspace_root=str(root / "ws"), recent_index_path=str(root / "recent.json"))
        hooks = C.ExportHooks(documents_dir=lambda: str(docs), open_folder=lambda p: True)
        host = HostStub(root, recording=R.Recording(rec), store=store, hooks=hooks)
        before = tree_hash(rec)
        dlg, UI, TH = open_ui(root, host, hooks=hooks)
        dialogs.append(dlg)
        assert qt_wait(lambda: dlg.preview_ready(), 10.0), dlg._last_error_text
        assert "9×9" in dlg.mapping_label.text() and "86" in dlg.mapping_label.text()
        assert dlg.current_plan().column_count == 86 and dlg.current_plan().rows == 9
        dlg.parent_edit.setText(str(out)); dlg.name_edit.setText("mapped_sensor")
        assert qt_wait(lambda: dlg.preview_ready(), 10.0), dlg._last_error_text
        assert "12x12to9x9" in dlg.name_edit.text() or "12x12to9x9" in dlg._default_name
        assert dlg._start_export()
        assert qt_wait(lambda: (not dlg.is_exporting()) and (dlg.current_result() or {}).ok, 15.0)
        srows = read_csv(out / "mapped_sensor.csv")
        assert len(srows) - 1 == 8 and len(srows[0]) == 86 and srows[1][5] == "132"
        ms = C.load_export_manifest(out / "mapped_sensor.metadata.json")
        assert ms["record"]["coordinate_space"] == "sensor" and ms["record"]["mapping"]["sensor_row_to_board_1based"] == MAP_ROW
        # explicit board diagnostic via coordinate space combo | ZH: 切换板端诊断 149 列
        dlg.coord_combo.setCurrentIndex(dlg.coord_combo.findData("board"))
        assert qt_wait(lambda: dlg.preview_ready(), 10.0), dlg._last_error_text
        assert "板端诊断" in dlg.mapping_label.text() and "144" in dlg.mapping_label.text() and "149" in dlg.mapping_label.text(), dlg.mapping_label.text()
        assert dlg.current_plan().column_count == 149 and dlg.current_plan().rows == 12
        assert "列 149" in dlg.plan_info_label.text()
        dlg.name_edit.setText("mapped_board")
        assert qt_wait(lambda: dlg.preview_ready(), 10.0), dlg._last_error_text
        assert "boarddiag" in dlg.name_edit.text() or "boarddiag" in dlg._default_name, (dlg.name_edit.text(), dlg._default_name)
        assert dlg._start_export()
        assert qt_wait(lambda: (not dlg.is_exporting()) and (dlg.current_result() or {}).ok, 15.0)
        brows = read_csv(out / "mapped_board.csv")
        assert len(brows) - 1 == 8 and len(brows[0]) == 149
        mb = C.load_export_manifest(out / "mapped_board.metadata.json")
        assert mb["record"]["coordinate_space"] == "board_diagnostic" and mb["record"]["output_size"] == {"rows": 12, "cols": 12}
        assert any(w["code"] == "board_diagnostic_export" for w in mb["export"]["warnings"])
        assert tree_hash(rec) == before, "source record unchanged by both exports"
        dlg.close(); dialogs.remove(dlg); qt_pump(0.1)
        # incomplete mapping: sensor rejected in UI; board diagnostic explicit works | ZH: 未完成映射界面处理
        inc_map = {"board_rows": 12, "board_cols": 12, "sensor_rows": 9, "sensor_cols": 9, "axis_swap": False, "mapping_complete": False,
                   "sensor_row_to_board": [5, 1, None, 3, 7, 8, 4, 10, 2], "sensor_col_to_board": list(MAP_COL), "undetermined_board_rows": [6, 9, 11], "unused_board_cols": list(UNUSED_C)}
        rec_inc = make_rec(root / "inc_rec", 12, 12, 4, mapping=True, mapping_ctx=sensor_context_payload(inc_map))
        host2 = HostStub(root / "h2", recording=R.Recording(rec_inc), hooks=hooks)
        (root / "h2" / "docs").mkdir(parents=True, exist_ok=True)
        out2 = root / "out2"; out2.mkdir()
        dlg2, _, _ = open_ui(root, host2, hooks=hooks)
        dialogs.append(dlg2)
        assert qt_wait(lambda: (not dlg2.is_exporting()) and dlg2._last_error_text != "" and dlg2._plan is None, 10.0), dlg2._last_error_text
        assert ("映射未完成" in dlg2.plan_info_label.text()) or ("Mapping is incomplete" in dlg2.plan_info_label.text()), dlg2.plan_info_label.text()
        assert not dlg2.export_btn.isEnabled()
        assert ("映射未完成" in dlg2.mapping_label.text()) or ("Mapping is incomplete" in dlg2.mapping_label.text()), dlg2.mapping_label.text()
        dlg2.coord_combo.setCurrentIndex(dlg2.coord_combo.findData("board"))
        assert qt_wait(lambda: dlg2.preview_ready(), 10.0), dlg2._last_error_text
        assert "板端诊断" in dlg2.mapping_label.text() and "不完整" in dlg2.mapping_label.text(), dlg2.mapping_label.text()
        assert dlg2.current_plan().column_count == 149 and dlg2.export_btn.isEnabled()
        dlg2.parent_edit.setText(str(out2)); dlg2.name_edit.setText("inc_board_ui")
        assert qt_wait(lambda: dlg2.preview_ready(), 10.0), dlg2._last_error_text
        assert dlg2._start_export()
        assert qt_wait(lambda: (not dlg2.is_exporting()) and (dlg2.current_result() or {}).ok, 15.0)
        mui = C.load_export_manifest(out2 / "inc_board_ui.metadata.json")
        assert mui["record"]["mapping"]["mapping_complete"] is False and mui["record"]["mapping"]["undetermined_sensor_rows_1based"] == [3]
        assert len(read_csv(out2 / "inc_board_ui.csv")[0]) == 149
        # live current frame with board.wiring_active mapping (engine hook) -> sensor 9x9 frozen frame | ZH: 当前帧自动套用活动映射
        cal_live = {"sensor_id": "S09", "version": "v2", "method": "pchip", "direction": "FWD", "points": [list(x) for x in CAL_POINTS]}
        live_codes = mapped_board_codes(0, 12, 12).copy()
        board_live = live_board(live_codes, 12, 12, frames=3, key="sim:L1:ABCD", alias="模拟板B")
        board_live.wiring_active = mapping_snapshot()
        (root / "h3" / "docs").mkdir(parents=True, exist_ok=True)
        out3 = root / "out3"; out3.mkdir()
        host3 = HostStub(root / "h3", recording=None, hooks=hooks, board=board_live, engine=SimpleNamespace(calibrations={board_live.key: cal_live}))
        dlg3, _, _ = open_ui(root, host3, hooks=hooks, prefill={"content": "frame", "layout": "wide"})
        dialogs.append(dlg3)
        assert qt_wait(lambda: dlg3.preview_ready(), 10.0), dlg3._last_error_text
        assert dlg3.source_choice().kind == "current_frame" and "9×9" in dlg3.mapping_label.text() and "81" in dlg3.mapping_label.text(), dlg3.mapping_label.text()
        assert dlg3.current_plan().column_count == 86 and dlg3.current_plan().rows == 9 and dlg3.current_plan().output_frames == 1
        dlg3.parent_edit.setText(str(out3)); dlg3.name_edit.setText("live_mapped_frame")
        assert qt_wait(lambda: dlg3.preview_ready(), 10.0), dlg3._last_error_text
        assert dlg3._start_export()
        assert qt_wait(lambda: (not dlg3.is_exporting()) and (dlg3.current_result() or {}).ok, 15.0)
        lf = read_csv(out3 / "live_mapped_frame.csv")
        assert len(lf) - 1 == 1 and len(lf[0]) == 86 and lf[1][5] == "132" and lf[1][5 + 80] == "127.625", (len(lf[0]), lf[1][:8])
        ml = C.load_export_manifest(out3 / "live_mapped_frame.metadata.json")
        assert ml["record"]["kind"] == "current_frame" and ml["record"]["coordinate_space"] == "sensor" and ml["record"]["mapping"]["sensor_row_to_board_1based"] == MAP_ROW
        assert ml["record"]["mapping"]["source"] == "injected"
        qt_pump(0.1)
        for d in list(dialogs):
            close_ui(d)
        dialogs.clear()
        store.close()
        return {"sensor_ui": "86 cols / 9x9", "board_diag_ui": "149 cols / 12x12", "incomplete_sensor_error": True, "incomplete_board_export": "ok, undetermined recorded"}
    finally:
        for d in list(dialogs):
            close_ui(d)
        shutil.rmtree(root, ignore_errors=True)

# ---------------------------------------------------------------------------
# UI: screenshots zh/en/narrow-150%/dark + theme/language independence | ZH: 截图与主题/语言独立
# ---------------------------------------------------------------------------
def case_ui_screenshots_theme_language():
    root = mkroot("wb08_ui_shot_")
    dialogs = []
    saved = []
    try:
        SHOTS.mkdir(parents=True, exist_ok=True)
        out_zh = root / "out_zh"; out_zh.mkdir(); out_en = root / "out_en"; out_en.mkdir()
        docs = root / "docs"; docs.mkdir()
        rec = make_rec(root / "mapped_rec", 12, 12, 32, mapping=True, alias="样片A")
        plain = make_rec(root / "plain_rec", 12, 12, 16)
        store = RS.RecordingStore(workspace_root=str(root / "ws"), recent_index_path=str(root / "recent.json"))
        make_store_draft(store, n=8, name="样片A_待保存草稿")
        store.add_recent(plain, origin="opened")
        live = live_board(codes_for(3, 12, 12).copy(), 12, 12, frames=10)
        cal = {"sensor_id": "S09", "version": "v2", "method": "pchip", "direction": "FWD", "points": [list(x) for x in CAL_POINTS]}
        host = HostStub(root, recording=R.Recording(rec), store=store, board=live, engine=SimpleNamespace(calibrations={live.key: cal}), hooks=C.ExportHooks(documents_dir=lambda: str(docs), open_folder=lambda p: True))
        hooks = host.csv_export_hooks
        UI, TH = ui_modules(); qt_app()
        themes = TH.load_all()
        light = TH.resolve("lavender", themes).get("colors", {})
        dark = TH.resolve("graphite", themes).get("colors", {})
        dlg = UI.CsvExportDialog(host, hooks=hooks)
        dialogs.append(dlg); dlg.show(); dlg.resize(1140, 940); qt_pump(0.1)
        assert qt_wait(lambda: dlg.preview_ready(), 12.0), dlg._last_error_text
        old_lang = I18N.current_language()
        try:
            I18N.set_language("zh-CN")
            dlg.retranslate()
            TH.apply_stylesheet(dlg, light, 100)
            dlg.resize(1140, 940); qt_pump(0.25)
            p = SHOTS / "zh_export_dialog.png"; dlg.grab().save(str(p)); saved.append(p.name)
            # zh export (light) | ZH: 中文浅色导出
            dlg.parent_edit.setText(str(out_zh)); dlg.name_edit.setText("ui_lang")
            assert qt_wait(lambda: dlg.preview_ready(), 10.0), dlg._last_error_text
            assert dlg._start_export()
            assert qt_wait(lambda: (not dlg.is_exporting()) and (dlg.current_result() or {}).ok, 15.0)
            zh_csv = read_bytes(out_zh / "ui_lang.csv")
            zh_meta = C.load_export_manifest(out_zh / "ui_lang.metadata.json")
            # exported state in light zh | ZH: 导出完成中文状态
            qt_pump(0.15)
            p = SHOTS / "zh_exported_dialog.png"; dlg.grab().save(str(p)); saved.append(p.name)
            # en + dark | ZH: 英文深色
            I18N.set_language("en-US"); dlg.retranslate(); TH.apply_stylesheet(dlg, dark, 100)
            dlg.resize(1140, 940); qt_pump(0.25)
            p = SHOTS / "en_dark_exported_dialog.png"; dlg.grab().save(str(p)); saved.append(p.name)
            assert "Export CSV" in dlg.windowTitle() or "Export" in dlg.export_btn.text(), (dlg.windowTitle(), dlg.export_btn.text())
            assert "Mapping" in dlg.mapping_label.text() or "board" in dlg.mapping_label.text().lower(), dlg.mapping_label.text()
            dlg.parent_edit.setText(str(out_en)); dlg.name_edit.setText("ui_lang")
            assert qt_wait(lambda: dlg.preview_ready(), 10.0), dlg._last_error_text
            assert dlg._start_export()
            assert qt_wait(lambda: (not dlg.is_exporting()) and (dlg.current_result() or {}).ok, 15.0)
            en_csv = read_bytes(out_en / "ui_lang.csv")
            en_meta = C.load_export_manifest(out_en / "ui_lang.metadata.json")
            assert zh_csv == en_csv, "CSV values must be identical across UI languages/themes"
            assert zh_meta["record"] == en_meta["record"] and zh_meta["export"]["column_groups"] == en_meta["export"]["column_groups"]
            assert zh_meta["chunks"] == en_meta["chunks"]
            # dark zh + mapping board diagnostic screenshot | ZH: 中文深色与板端诊断截图
            I18N.set_language("zh-CN"); dlg.retranslate(); qt_pump(0.15)
            p = SHOTS / "zh_dark_exported_dialog.png"; dlg.grab().save(str(p)); saved.append(p.name)
            TH.apply_stylesheet(dlg, light, 100)
            dlg.coord_combo.setCurrentIndex(dlg.coord_combo.findData("board"))
            assert qt_wait(lambda: dlg.preview_ready(), 10.0), dlg._last_error_text
            dlg.name_edit.setText("ui_lang_board")
            assert qt_wait(lambda: dlg.preview_ready(), 10.0), dlg._last_error_text
            qt_pump(0.2)
            p = SHOTS / "zh_board_diagnostic_dialog.png"; dlg.grab().save(str(p)); saved.append(p.name)
            # current frame frozen source view | ZH: 当前帧来源截图
            dlg.coord_combo.setCurrentIndex(dlg.coord_combo.findData("sensor"))
            assert dlg.select_source("current_frame")
            assert qt_wait(lambda: dlg.preview_ready(), 10.0), dlg._last_error_text
            qt_pump(0.2)
            p = SHOTS / "zh_current_frame_dialog.png"; dlg.grab().save(str(p)); saved.append(p.name)
            # narrow 760x620 at 100% and 150% font scale | ZH: 窄屏 100% 与 150% 字号
            TH.apply_stylesheet(dlg, light, 100); dlg.resize(760, 620); qt_pump(0.25)
            p = SHOTS / "zh_narrow_760x620.png"; dlg.grab().save(str(p)); saved.append(p.name)
            TH.apply_stylesheet(dlg, light, 150)
            dlg.resize(760, 620); qt_pump(0.25)
            p = SHOTS / "zh_narrow_760x620_150pct.png"; dlg.grab().save(str(p)); saved.append(p.name)
            assert dlg.isVisible() and dlg.export_btn.isVisible() is not None
            assert dlg.windowTitle() and dlg.mapping_label.text(), "narrow layout keeps mapping text"
        finally:
            I18N.set_language(old_lang)
        close_ui(dlg); dialogs.remove(dlg)
        store.close()
        sizes = {name: (SHOTS / name).stat().st_size for name in saved}
        for name, sz in sizes.items():
            assert sz > 5000, (name, sz)
        return {"screenshots": sizes, "csv_identical_zh_en": True, "theme_independent": True, "viewports": ["1140x940", "760x620", "760x620@150%"]}
    finally:
        for d in list(dialogs):
            close_ui(d)
        shutil.rmtree(root, ignore_errors=True)


# ---------------------------------------------------------------------------
# UI: real MainWindow integration (recording board + export opened record) | ZH: 真实主窗口集成
# ---------------------------------------------------------------------------
def case_ui_mainwindow_integration():
    from PySide6.QtCore import QSettings, Qt
    from PySide6.QtTest import QTest
    UI, TH = ui_modules(); qt_app()
    tmp = tempfile.TemporaryDirectory(prefix="wb08_mw_", ignore_cleanup_errors=True)
    root = Path(tmp.name)
    w = None; e = None; store = None
    try:
        mapped_rec = make_rec(root / "mapped_rec", 12, 12, 8, mapping=True)
        out = root / "out"; out.mkdir(); docs = root / "docs"; docs.mkdir()
        qs = QSettings(str(root / "settings.ini"), QSettings.IniFormat)
        qs.setValue("theme", "lavender"); qs.setValue("ui/language", "zh-CN"); qs.sync()
        from arrayreader.engine import Engine
        from arrayreader.ui import mainwindow as UI_MW
        e = Engine()
        store = RS.RecordingStore(workspace_root=str(root / "ws"), recent_index_path=str(root / "recent.json"))
        w = UI_MW.MainWindow(qs, engine=e, software_service=None, auto_update_check=False, poll_update_close=False, recording_store=store)
        w.resize(1280, 800); w.show(); qt_pump(0.3)
        # add simulated board & start capture | ZH: 添加模拟板并开始采集
        before_boards = set(e.boards)
        w._add_sim_preset("l1_usb1")
        assert qt_wait(lambda: any(k not in before_boards and e.boards[k].info is not None for k in e.boards), 8.0), "sim board info missing"
        key = next(k for k in e.boards if k not in before_boards)
        b = e.boards[key]
        w._select_board(key); w._set_page(UI_MW.PAGE_HEAT); w.refresh(); qt_pump(0.15)
        if w.hm_sim_start_btn.isVisible() and w.hm_sim_start_btn.isEnabled():
            QTest.mouseClick(w.hm_sim_start_btn, Qt.LeftButton)
        else:
            w._wb_start_capture("sim")
        assert qt_wait(lambda: b.state == "capturing" and b.latest_codes is not None, 8.0), (b.state, b.last_error)
        # spy STOP commands | ZH: 监听 STOP 命令
        stops = []
        orig_enqueue = e._enqueue
        def spy_enqueue(port, req):
            try:
                if getattr(req, "kind", None) == P.STOP:
                    stops.append(getattr(req, "tag", "STOP"))
            except Exception:
                pass
            return orig_enqueue(port, req)
        e._enqueue = spy_enqueue
        # start recording on the live board (draft) | ZH: 开始录制（草稿）
        w._toggle_record(); qt_pump(0.2)
        assert b.recorder is not None, "recording did not start"
        qt_pump(0.25)
        active_drafts = [d for d in store.scan_drafts(include_saved=False) if d.state == RS.STATE_RECORDING]
        assert active_drafts and b.recorder is not None and int(b.recorder.n) > 0, [(d.draft_id, d.state, d.frames) for d in store.scan_drafts(include_saved=False)]
        active_draft_id = active_drafts[0].draft_id
        draft_dir = Path(store.draft_dir(active_draft_id))
        # open the mapped formal record read-only without Recent | ZH: 打开映射正式记录（不进最近）
        assert w._load_recording(str(mapped_rec), add_recent=False) is True
        w._set_replay_index(3); qt_pump(0.2)
        assert w.replay_index == 3 and Path(w.recording.path) == mapped_rec
        rec_before = tree_hash(mapped_rec)
        assert len(store.read_recent_index().entries) == 0
        hooks = C.ExportHooks(documents_dir=lambda: str(docs), open_folder=lambda p: True)
        dlg = UI.open_csv_export_dialog(w, parent=w, prefill={"content": "full_array"}, hooks=hooks)
        assert dlg is not None and dlg.isVisible() and not dlg.isModal(), "wizard should be a modeless dialog"
        assert qt_wait(lambda: dlg.preview_ready(), 12.0), dlg._last_error_text
        kinds = [c.kind for c in dlg.source_choices()]
        assert "formal_record" in kinds and "draft" in kinds and "current_frame" in kinds, kinds
        active_choice = next(c for c in dlg.source_choices() if c.kind == "draft" and c.draft_id == active_draft_id)
        assert active_choice.available is False, "actively recording draft must be listed as unavailable"
        assert dlg.source_choice().kind == "formal_record" and "9×9" in dlg.mapping_label.text() and "86" in dlg.mapping_label.text()
        assert dlg.current_plan().column_count == 86 and dlg.current_plan().output_frames == 8
        assert UI.csv_export_available(w)[0] is True and UI.any_csv_export_running() is False
        dlg.parent_edit.setText(str(out)); dlg.name_edit.setText("mw_export")
        assert qt_wait(lambda: dlg.preview_ready(), 10.0), dlg._last_error_text
        frames_before = int(b.recorder.n) if b.recorder is not None else -1
        assert dlg._start_export()
        # while exporting: board recording continues, no STOP | ZH: 导出期间另一个板录制继续、无 STOP
        max_frames_during = frames_before
        deadline = time.perf_counter() + 20.0
        saw_progress = False
        while time.perf_counter() < deadline and dlg.is_exporting():
            qt_pump(0.03)
            if b.recorder is not None:
                max_frames_during = max(max_frames_during, int(b.recorder.n))
            if dlg._job is not None and dlg._job.snapshot().get("frames_done", 0) > 0:
                saw_progress = True
        assert qt_wait(lambda: (not dlg.is_exporting()) and dlg.current_result() is not None, 10.0)
        res = dlg.current_result()
        assert res.ok and res.frames_exported == 8 and res.data_rows == 8, (res.ok, res.code, res.frames_exported)
        assert saw_progress, "background progress was not observed"
        assert stops == [], f"export must not send STOP to any board, got {stops}"
        assert b.recorder is not None and int(b.recorder.n) >= frames_before, "other board recording must keep running"
        assert max_frames_during >= frames_before, (max_frames_during, frames_before)
        assert len(store.read_recent_index().entries) == 0, "export must not add to Recent"
        still_active = [d for d in store.scan_drafts(include_saved=False) if d.draft_id == active_draft_id]
        assert still_active and still_active[0].state == RS.STATE_RECORDING, [(d.draft_id, d.state) for d in still_active]
        assert tree_hash(mapped_rec) == rec_before, "source record must remain unchanged"
        assert Path(w.recording.path) == mapped_rec and w.replay_index == 3, "playback position/record must not change"
        assert w._active_recording_drafts.get(key) is not None
        csv_path = out / "mw_export.csv"
        assert csv_path.is_file() and len(read_csv(csv_path)[0]) == 86 and len(read_csv(csv_path)) - 1 == 8
        meta = C.load_export_manifest(out / "mw_export.metadata.json")
        assert meta["record"]["coordinate_space"] == "sensor" and meta["record"]["mapping"]["sensor_row_to_board_1based"] == MAP_ROW
        # wizard reuse while visible, then close | ZH: 向导复用与关闭
        dlg_b = UI.open_csv_export_dialog(w, prefill={"content": "full_array"})
        assert dlg_b is dlg, "main window should reuse the visible wizard"
        dlg.close(); qt_pump(0.15)
        assert not dlg.isVisible()
        assert getattr(w, "_csv_export_dialog", None) is None, "main window dialog reference should be cleared on close"
        assert UI.any_csv_export_running() is False and UI.cancel_all_csv_exports() == []
        return {"mainwindow": True, "board_key": key, "active_draft_frames": int(b.recorder.n) if b.recorder is not None else -1, "export": {"frames": 8, "rows": 8, "columns": 86}, "stop_commands": len(stops), "other_board_recording_running": True, "recent_entries": 0, "draft_state": still_active[0].state, "playback_preserved": True, "source_unchanged": True, "wizard_reused": True}
    finally:
        try:
            if w is not None:
                for panel in list(getattr(w, "_save_panels", {}).values()):
                    try:
                        panel._closed_done = True; panel.close(); panel.deleteLater()
                    except Exception:
                        pass
                for bb in list(getattr(e, "boards", {}).values()) if e is not None else []:
                    try:
                        if getattr(bb, "recorder", None) is not None:
                            w._finalize_active_recording(bb.key, show_panel=False, reason="test_cleanup")
                    except Exception:
                        pass
                try:
                    w._closed = True; w.timer.stop(); w.hide()
                except Exception:
                    pass
                try:
                    e.shutdown()
                except Exception:
                    pass
                try:
                    w._close_recording_handle()
                except Exception:
                    pass
                try:
                    w.deleteLater(); qt_pump(0.1)
                except Exception:
                    pass
            if store is not None:
                try:
                    store.close()
                except Exception:
                    pass
        except Exception:
            pass
        try:
            tmp.cleanup()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Runner | ZH: 运行入口
# ---------------------------------------------------------------------------
CASES = [
    ("core_old_exports", case_core_old_exports),
    ("core_wide_alignment", case_core_wide_alignment),
    ("core_long_matrix", case_core_long_matrix),
    ("core_ranges", case_core_ranges),
    ("core_extraction_gaps", case_core_extraction_gaps),
    ("core_wraparound", case_core_wraparound),
    ("core_calibration_pressure", case_core_calibration_pressure),
    ("core_temperature", case_core_temperature),
    ("core_points_range_errors", case_core_points_range_errors),
    ("core_current_frame", case_core_current_frame),
    ("core_chunks_and_excel", case_core_chunks_and_excel),
    ("core_mapping_sensor_9x9", case_core_mapping_sensor_9x9),
    ("core_mapping_variants", case_core_mapping_variants),
    ("core_target_and_failures", case_core_target_and_failures),
    ("core_source_mutation_and_drafts", case_core_source_mutation_and_drafts),
    ("core_metadata_and_formula", case_core_metadata_and_formula),
    ("core_language_independence", case_core_language_independence),
    ("core_samples", case_core_samples),
    ("core_benchmark_and_cancel", case_core_benchmark_and_cancel),
    ("core_counted_500hz_1h", case_core_counted_500hz_1h),
    ("ui_sources_prefill_current_frame", case_ui_sources_prefill_current_frame),
    ("ui_ranges_location_excel", case_ui_ranges_location_excel),
    ("ui_background_cancel_switch_close", case_ui_background_cancel_switch_close),
    ("ui_mapping_and_board_diagnostic", case_ui_mapping_and_board_diagnostic),
    ("ui_mainwindow_integration", case_ui_mainwindow_integration),
    ("ui_screenshots_theme_language", case_ui_screenshots_theme_language),
]


def main():
    global OUT, SHOTS, SAMPLES
    OUT = Path(OUT); SHOTS = OUT / "screenshots"; SAMPLES = OUT / "samples"
    OUT.mkdir(parents=True, exist_ok=True)
    SHOTS.mkdir(parents=True, exist_ok=True)
    SAMPLES.mkdir(parents=True, exist_ok=True)
    for name, fn in CASES:
        note(name, fn)
    passed = sum(1 for v in RES.values() if v.get("passed"))
    total = len(RES)
    summary = {
        "schema": "arrayreader.wb08.test_result/1",
        "generated_utc": C._now_iso(),
        "python": sys.version.split()[0],
        "platform": sys.platform,
        "qt_qpa_platform": os.environ.get("QT_QPA_PLATFORM", ""),
        "total": total, "passed": passed, "failed": total - passed,
        "all_passed": passed == total,
        "results": RES,
    }
    (OUT / "result.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"SUMMARY passed {passed}/{total}", flush=True)
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
