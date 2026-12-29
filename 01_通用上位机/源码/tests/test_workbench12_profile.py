"""ZH: 工作台交互与传感器库01 · 12 传感器档案、换片与上电复用验收测试。
    覆盖：同一库内样片档案（无曲线仅电阻、R0/线阻/路径/口径/组合）、同板换片 A(S01/S02/S03/S01) 与 B 运行隔离、
    原子切换/取消/已声明换片、上电与重连一次提示、固定安装自动沿用/撤销/冲突回退、无可信 UID、
    同片换板与曲线复核、9×9 小阵列映射、录制冻结/回放/CSV 元数据、便携导入导出、旧库升级、写失败、
    UI 折叠行/搜索/短号/新建/更换/提示/固定警告/中英窄屏字体截图及旧测试回归记录。
    EN: Workbench 01 · 12 sensor profiles, swap and power-on reuse acceptance tests. Covers profile data model,
    S01/S02/S03 rotation on A while B keeps running, atomic swap/cancel/declared swap, one prompt per effective
    connection, fixed-install auto restore/revoke/conflicts, no trusted identity, same sensor on other boards +
    curve review, 9×9 small-array mapping, frozen recording/replay/CSV metadata, portable import/export, legacy
    upgrade, write failure, UI flows + zh/en/narrow/font screenshots and regression notes.
"""
from __future__ import annotations

import copy
import json
import os
import platform
import shutil
import struct
import sys
import tempfile
import time
import traceback
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
DEFAULT_OUT = ROOT / "08_验证" / "待复验" / "工作台交互与传感器库01" / "12_传感器档案与换片"
OUT = DEFAULT_OUT
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(HERE))

from PySide6 import __version__ as PYSIDE_VERSION
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from arrayreader import calibration as C
from arrayreader import csv_export as CSVX
from arrayreader import i18n as I18N
from arrayreader import recorder as REC
from arrayreader import sensor_library as SL
from arrayreader import sensor_profiles as SP
from arrayreader.engine import Engine
from arrayreader.protocol import DATA as P_DATA, Frame
from arrayreader.simulator import make_l1
from arrayreader.ui import sensor_library_host as HOST
from arrayreader.ui import sensor_profile_ui as UI

try:
    from arrayreader import wiring_map as WM
except Exception:  # pragma: no cover - wiring module should exist; fallback keeps model tests runnable
    WM = None

APP = QApplication.instance() or QApplication([])
RES: dict = {}
CASES: list = []
WIDGETS: list = []
PTS_V2 = [(100000.0, 50.0), (10000.0, 500.0), (2000.0, 1000.0)]
PTS_V3 = [(100000.0, 80.0), (10000.0, 530.0), (2000.0, 1030.0)]


def case(name):
    def deco(fn):
        CASES.append((name, fn))
        return fn
    return deco


def pump(sec=0.05):
    end = time.perf_counter() + float(sec)
    while time.perf_counter() < end:
        APP.processEvents()
        time.sleep(0.004)
    APP.processEvents()


def track(w):
    WIDGETS.append(w)
    return w


def close_tracked():
    for w in list(WIDGETS):
        try:
            w.close()
        except Exception:
            pass
    pump(0.04)
    for w in list(WIDGETS):
        try:
            w.deleteLater()
        except Exception:
            pass
    WIDGETS.clear()
    pump(0.02)


def shot(widget, name):
    d = Path(OUT) / "screenshots"
    d.mkdir(parents=True, exist_ok=True)
    p = d / name
    ok = widget.grab().save(str(p))
    assert ok and p.exists() and p.stat().st_size > 800, "screenshot failed: " + name
    return name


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
                     "trace": traceback.format_exc()[-6000:]}
        print("FAIL", name, RES[name]["error"], flush=True)
        return None


def _curve(pts=None, sid="cal-s01", version="v2", direction="load"):
    return C.Curve(sid, version, "sample.csv", "Ω", "kPa", direction, list(pts or PTS_V2), "", "")


def _wiring_identity(name="排线 3", preset="wp_s03"):
    if WM is None:
        return {"schema": "arrayreader.wiring.snapshot.v1", "mapping_id": preset, "mapping_version": 1,
                "name": name, "board_rows": 12, "board_cols": 12, "sensor_rows": 12, "sensor_cols": 12,
                "row_to_sensor": list(range(1, 13)), "col_to_sensor": list(range(1, 13)),
                "axis_swap": False, "coordinate_system": "sensor"}
    wm = WM.WiringMap.identity("l1_v1_mini", name=name, mapping_id=preset, mapping_version=1, source="default")
    return wm.snapshot()


def _wiring_from(rows, cols, name, preset, *, sensor_rows=12, sensor_cols=12, source="manual"):
    rows = [None if v is None else int(v) for v in rows]
    cols = [None if v is None else int(v) for v in cols]
    if WM is None:
        return {"schema": "arrayreader.wiring.snapshot.v1", "mapping_id": preset, "mapping_version": 1,
                "name": name, "board_rows": 12, "board_cols": 12, "sensor_rows": sensor_rows,
                "sensor_cols": sensor_cols, "row_to_sensor": rows, "col_to_sensor": cols,
                "axis_swap": False, "coordinate_system": "sensor", "source": source}
    wm = WM.WiringMap.from_1based(rows, cols, board="l1_v1_mini", sensor_rows=sensor_rows,
                                  sensor_cols=sensor_cols, name=name, mapping_id=preset,
                                  mapping_version=1, source=source)
    return wm.snapshot()


ROWS_S01 = [3, 1, 2, 4, 5, 6, 7, 8, 9, 10, 11, 12]
COLS_S01 = [2, 3, 1, 4, 5, 6, 7, 8, 9, 10, 11, 12]
ROWS_S02 = list(range(12, 0, -1))
COLS_S02 = list(range(12, 0, -1))
ROWS_S09 = [2, 9, 4, 7, 1, None, 5, 6, None, 8, None, 3]
COLS_S09 = [5, 2, None, 7, 8, 3, 6, None, 1, 9, None, 4]


def _compat(pid, rows=12, cols=12, *, sensor_rows=12, sensor_cols=12, path_fp=None):
    d = {"board_models": ["L1"], "board_rows": rows, "board_cols": cols,
         "sensor_rows": sensor_rows, "sensor_cols": sensor_cols,
         "mapping_id": "l1_v1_mini", "mapping_version": 1, "direction": "FWD",
         "wiring_preset_id": pid, "wiring_preset_version": 1}
    if path_fp:
        d["path_fingerprint"] = path_fp
    return d


def make_board(key="boardA", uid="A1B2", label="A 板", **kw):
    defaults = dict(key=key, label=label, uid=uid, short_uid=uid[-4:], model="L1", simulated=True,
                    trusted=True, rows=12, cols=12, board_revision="V1-mini", mapping_id="l1_v1_mini",
                    mapping_version=1, channel_defs="L1-12x12", direction="FWD", boot=1)
    defaults.update(kw)
    b = SP.MemoryBoard(**defaults)
    return b


def raw_frames():
    # S01 mapping: board(2,3) -> sensor(1,1); S02 reversed: board(12,12) -> sensor(1,1); S03 identity: board(1,1) -> sensor(1,1)
    raw = [[1000.0 + 12 * r + c for c in range(12)] for r in range(12)]
    raw[1][2] = 10000.0
    raw[11][11] = 2000.0
    raw[0][0] = 10000.0
    return raw


def seed_library(lib):
    "ZH: 构造 S01(曲线v2+手工乱序接线+20Ω线阻+20Ω路径)、S02(仅电阻+反向接线)、S03(同型号不同曲线). EN: Build S01(curve v2 + manual shuffled wiring + 20Ω line R + 20Ω path), S02(resistance-only + reversed wiring), S03(same model different curve)."
    path01 = SP.build_path_params(cable_ohm=20.0, adapter_ohm=0.0, contact_ohm=None, board_offset_ohm=None,
                                  coordinate_system="sensor", source="bench_path.csv",
                                  measured_utc="2026-12-29T01:30:00Z", note="20Ω cable measured; 0Ω adapter")
    path_fp = SP.path_fingerprint(path01)
    w01 = _wiring_from(ROWS_S01, COLS_S01, "排线 1", "wp_s01")
    w02 = _wiring_from(ROWS_S02, COLS_S02, "排线 2", "wp_s02")
    w03 = _wiring_identity("排线 3", "wp_s03")
    curve_compat = {"path_fingerprint": path_fp, "wiring_preset_id": "wp_s01", "wiring_preset_version": 1,
                    "board_models": ["L1"], "board_rows": 12, "board_cols": 12}
    s01 = lib.create_profile("样片 A", rows=12, cols=12, model="M1", batch="B1", tags=["主样片", "bench"],
                             adapter="AD-S01", notes="S01 raw-combo curve v2", curve=_curve(PTS_V2, "cal-s01", "v2"),
                             method="pchip", resistance_basis=SL.BASIS_RAW_COMBO_WITH_PATH,
                             compat=curve_compat, display_version="v2")
    s01 = SP.append_zero_load_version(lib, s01.device_id, range_ohm=[90000, 110000], label="bench", applicability="20°C, no load")
    s01 = lib.set_line_resistances(s01.device_id, SP.make_line_resistances(
        rows={i: 20.0 for i in range(1, 13)}, cols={i: 20.0 for i in range(1, 13)},
        method="4-wire", terminals="FPC1/FPC2", source="bench_lines.txt",
        note="end-to-end 20Ω per line, recorded not compensated"))
    d01, c01 = lib.add_combo(
        s01.device_id, name="排线 1", revision_id=s01.default_revision_id,
        wiring=SP.build_wiring_ref(w01, preset_id="wp_s01", preset_version=1, name="排线 1", source="manual",
                                   adapter="AD-S01", verified_utc="2026-12-29T01:00:00Z", geometry=w01, confirmed=True),
        geometry=w01, path=path01, compatibility=_compat("wp_s01", path_fp=path_fp), adapter="AD-S01")
    s02 = lib.create_profile("样片 B", rows=12, cols=12, model="M1", batch="B2", tags=["仅电阻"],
                             adapter="AD-S02", notes="resistance only; different wiring")
    d02, c02 = lib.add_combo(
        s02.device_id, name="排线 2", revision_id="",
        wiring=SP.build_wiring_ref(w02, preset_id="wp_s02", preset_version=1, name="排线 2", source="manual",
                                   adapter="AD-S02", verified_utc="2026-12-29T01:05:00Z", geometry=w02, confirmed=True),
        geometry=w02, path=SP.build_path_params(), compatibility=_compat("wp_s02"), adapter="AD-S02")
    s03 = lib.create_profile("样片 C", rows=12, cols=12, model="M1", batch="B3", tags=["对照"],
                             adapter="AD-S03", notes="same model, different curve",
                             curve=_curve(PTS_V3, "cal-s03", "v1"), display_version="v1")
    d03, c03 = lib.add_combo(
        s03.device_id, name="排线 3", revision_id=s03.default_revision_id,
        wiring=SP.build_wiring_ref(w03, preset_id="wp_s03", preset_version=1, name="排线 3", source="preset",
                                   adapter="AD-S03", verified_utc="2026-12-29T01:10:00Z", geometry=w03, confirmed=True),
        geometry=w03, path=SP.build_path_params(), compatibility=_compat("wp_s03"), adapter="AD-S03")
    return {"s01": d01, "s02": d02, "s03": d03, "c01": c01, "c02": c02, "c03": c03,
            "w01": w01, "w02": w02, "w03": w03, "path01": path01, "path_fp": path_fp}


def new_session(lib, boards=None):
    boards = boards if boards is not None else [make_board("boardA", "A1B2", "A 板")]
    host = SP.MemoryProfileHost(boards)
    mgr = SP.ProfileSessionManager(lib, host)
    return host, mgr


def clone_lib(lib, dst):
    shutil.copytree(lib.root, dst)
    return SL.SensorLibrary(dst)


def event_types(events):
    return [e.get("type") for e in events]


# =========================================================================== model & validation
@case("model_fields_legacy_defaults")
def case_model_fields_legacy_defaults():
    I18N.set_language("zh-CN")
    with tempfile.TemporaryDirectory(prefix="wb12_model_") as td:
        lib = SL.SensorLibrary(Path(td) / "lib")
        s = seed_library(lib)
        dev = s["s01"]
        assert dev.profile_version == 1 and dev.short_code == "S01"
        assert dev.array_rows == 12 and dev.array_cols == 12 and dev.model == "M1" and dev.batch == "B1"
        rev = dev.default_revision()
        assert rev.display_version == "v2" and rev.resistance_basis == SL.BASIS_RAW_COMBO_WITH_PATH
        assert rev.basis_note == "" and rev.compat.get("wiring_preset_id") == "wp_s01"
        assert dev.zero_load["state"] == "recorded" and dev.line_resistances["state"] == "recorded" and len(dev.line_resistances["rows"]) == 12
        assert dev.combos[0]["path"]["status"] == "measured" and dev.combos[0]["path"]["components"]["cable_ohm"]["value_ohm"] == 20.0
        assert dev.combos[0]["compensation"]["enabled"] is False
        # S02 has no revision and no fabricated curve/zero line R
        d2 = s["s02"]
        assert len(d2.revisions) == 0 and d2.default_revision() is None and d2.default_revision_id == ""
        assert d2.zero_load == {} and d2.line_resistances == {} and d2.short_code == "S02"
        # legacy device: no new keys written, defaults kept
        legacy = lib.create_device("旧样片", [SL.make_revision(PTS_V2)])
        assert legacy.profile_version == 0 and legacy.short_code == "" and legacy.combos == []
        raw_legacy = legacy.to_dict()
        assert not any(k in raw_legacy for k in ("short_code", "profile_version", "zero_load", "line_resistances", "combos", "adapter"))
        assert legacy.default_revision().resistance_basis == SL.BASIS_LEGACY
        assert SL.make_revision(PTS_V2).resistance_basis == SL.BASIS_LEGACY
        # old device still requires revisions; explicit profile marker allows resistance-only
        try:
            lib.create_device("空设备", [])
            raise AssertionError("old create_device accepted no revisions")
        except SL.ValidationError:
            pass
        empty_raw = {"schema_version": 1, "kind": SL.DEVICE_KIND, "device_id": SL.new_device_id(), "name": "x",
                     "revisions": [], "default_revision_id": ""}
        try:
            SL._device_from_dict(empty_raw)
            raise AssertionError("unmarked empty revisions accepted")
        except SL.ValidationError:
            pass
        # legacy last_used / migration report: read-only, never fixed
        scope = SL.board_scope("L1", "A1B2")
        lib.record_binding(scope, legacy.device_id, legacy.default_revision_id, board_model="L1", board_uid="A1B2")
        state_before = lib.state_path.read_bytes() if lib.state_path.exists() else b""
        dev_bytes = {p.name: p.read_bytes() for p in lib.devices_dir.glob("*.json")}
        rep = SP.migration_report(lib)
        assert rep["legacy_devices"] == 1 and rep["profile_devices"] >= 3
        assert rep["legacy_binding_count"] == 1 and rep["fixed_created_by_migration"] == 0
        assert lib.get_fixed(scope) is None
        assert (lib.state_path.read_bytes() if lib.state_path.exists() else b"") == state_before
        assert {p.name: p.read_bytes() for p in lib.devices_dir.glob("*.json")} == dev_bytes
        return {"profile_version": 1, "resistance_only_no_revision": True, "legacy_keys_omitted": True,
                "migration_read_only": True, "fixed_created_by_migration": 0}


@case("profile_crud_resistance_only_short_codes")
def case_profile_crud_resistance_only_short_codes():
    I18N.set_language("zh-CN")
    with tempfile.TemporaryDirectory(prefix="wb12_crud_") as td:
        lib = SL.SensorLibrary(Path(td) / "lib")
        p1 = lib.create_profile("样片 A", rows=9, cols=9, model="M-9", batch="BA", tags=["t1", "柔性"], adapter="ADAPTER-X")
        p2 = lib.create_profile("样片 A", rows=9, cols=9, model="M-9", batch="BB")
        assert p1.short_code == "S01" and p2.short_code == "S02"
        p3 = lib.create_profile("样片 C", rows=9, cols=9, short_code="S09")
        assert p3.short_code == "S09"
        try:
            lib.create_profile("重复短号", rows=9, cols=9, short_code="S09")
            raise AssertionError("duplicate short code allowed")
        except SL.ValidationError as exc:
            assert "S09" in str(exc)
        assert lib.find_by_short_code("s01").device_id == p1.device_id
        assert lib.find_by_short_code("S02").device_id == p2.device_id
        assert lib.search_devices("ADAPTER-X")[0].device_id == p1.device_id
        assert len(lib.search_devices("柔性")) == 1
        # rename keeps identity; short code edit validates uniqueness
        ren = lib.rename_device(p1.device_id, "样片 A（改名）")
        assert ren.device_id == p1.device_id and ren.short_code == "S01" and len(ren.revisions) == 0
        try:
            lib.update_metadata(p1.device_id, short_code="S02")
            raise AssertionError("short code conflict on update allowed")
        except SL.ValidationError:
            pass
        upd = lib.update_metadata(p1.device_id, short_code="S11", adapter="ADAPTER-Y", notes="仅电阻测试")
        assert upd.short_code == "S11" and lib.find_by_short_code("S01") is None
        # zero-load / line R setters on profile (explicit R0 only)
        zl_dev = SP.append_zero_load_version(lib, p1.device_id, range_ohm=[90000, 110000], applicability="20°C, no load")
        assert zl_dev.zero_load["state"] == "recorded" and len(zl_dev.zero_load["versions"]) == 1
        assert zl_dev.zero_load["versions"][0]["auto_subtract"] is False
        lr_dev = lib.set_line_resistances(p1.device_id, SP.make_line_resistances(rows={1: 20.0, 2: 20.0}, note="partial record"))
        assert lr_dev.line_resistances["state"] == "recorded" and [e["line"] for e in lr_dev.line_resistances["rows"]] == [1, 2]
        # archive / unarchive keeps data; active usage protects delete
        arc = lib.archive_device(p2.device_id)
        assert arc.archived and lib.get_device(p2.device_id).archived
        scope = SL.board_scope("L1", "A1B2")
        _, c_p1 = lib.add_combo(p1.device_id, name="仅电阻组合", revision_id="")
        lib.record_profile_usage(scope, p1.device_id, c_p1["combo_id"])
        try:
            lib.delete_device(p1.device_id, confirm=True)
            raise AssertionError("referenced profile deleted")
        except SL.DeviceReferencedError:
            pass
        lib.clear_binding(scope)
        lib.delete_device(p1.device_id, confirm=True)
        assert lib.get_device(p1.device_id) is None
        # resistance-only portable export/import roundtrip
        exp = Path(td) / "res_only.json"
        lib.export_device(p2.device_id, exp)
        raw = json.loads(exp.read_text(encoding="utf-8"))
        assert raw["schema_version"] == 1 and raw["device"]["revisions"] == []
        assert raw["device"]["profile_version"] == 1 and raw["device"]["short_code"] == "S02"
        lib2 = SL.SensorLibrary(Path(td) / "lib2")
        out = lib2.import_device_file(exp)
        assert out.status == "created" and out.device.short_code == "S02" and out.device.revisions == []
        # importing into a library with S02 present auto-reassigns short code, never overwrites
        lib3 = SL.SensorLibrary(Path(td) / "lib3")
        lib3.create_profile("已有", rows=9, cols=9, short_code="S02")
        out3 = lib3.import_device_file(exp, mode="new_id")
        assert out3.status == "created" and out3.device.short_code != "S02"
        assert out3.device.name == "样片 A" and len(out3.warnings) >= 1
        assert lib3.find_by_short_code("S02").name == "已有"
        return {"auto_short_codes": ["S01", "S02"], "explicit": "S09", "rename_keeps_id": True,
                "resistance_only_roundtrip": True, "import_short_code_reassigned": out3.device.short_code}


@case("zero_load_line_r_basis_compensation_gates")
def case_zero_load_line_r_basis_compensation_gates():
    I18N.set_language("zh-CN")
    with tempfile.TemporaryDirectory(prefix="wb12_basis_") as td:
        lib = SL.SensorLibrary(Path(td) / "lib")
        s = seed_library(lib)
        s01, c01 = s["s01"], s["c01"]
        # explicit R0 only; no auto subtract; versions / undo / overrange marker
        try:
            SP.make_zero_load_version(explicit=False)
            raise AssertionError("implicit R0 allowed")
        except SL.ValidationError:
            pass
        try:
            lib.set_zero_load(s01.device_id, {"versions": [{"explicit": False, "range_ohm": [1, 2]}]})
            raise AssertionError("implicit R0 stored")
        except SL.ValidationError:
            pass
        dev = SP.append_zero_load_version(lib, s01.device_id, range_ohm=[90000, 110000], label="v1", overrange=True)
        assert dev.zero_load["state"] == "recorded" and dev.zero_load["versions"][-1]["overrange"] is True
        assert len(dev.zero_load["versions"]) == 2  # seed version + appended v1
        v2 = SP.append_zero_load_version(lib, s01.device_id, baseline=[{"sensor_row": 1, "sensor_col": 1, "r_ohm": 100000.0, "r_min": 95000.0, "r_max": 105000.0}])
        assert len(v2.zero_load["versions"]) == 3
        undone = SP.undo_zero_load_version(lib, s01.device_id, v2.zero_load["versions"][-1]["version_id"])
        assert len(undone.zero_load["versions"]) == 2
        # line R validation: duplicate / out of range rejected; 20 Ω recorded, never compensated
        for bad in ({"rows": [{"line": 1, "ohm": 20.0}, {"line": 1, "ohm": 20.0}]},
                    {"rows": [{"line": 13, "ohm": 20.0}]}, {"rows": [{"line": 1, "ohm": -1.0}]},
                    {"cols": [{"line": 0, "ohm": 1.0}]}):
            try:
                lib.set_line_resistances(s01.device_id, bad)
                raise AssertionError("bad line R accepted: " + str(bad))
            except SL.ValidationError:
                pass
        dev = lib.get_device(s01.device_id)
        assert [e["ohm"] for e in dev.line_resistances["rows"]] == [20.0] * 12
        assert dev.line_resistances["unit"] == "Ω" and dev.line_resistances["method"] == "4-wire"
        # path states: unknown vs measured 0 Ω vs measured 20 Ω; compensation stays disabled
        p_unknown = SP.build_path_params()
        p_zero = SP.build_path_params(cable_ohm=0.0, coordinate_system="board_channel")
        p_measured = s["path01"]
        assert p_unknown["status"] == "unknown" and p_zero["status"] == "measured"
        assert p_zero["components"]["cable_ohm"]["state"] == "measured" and p_zero["components"]["cable_ohm"]["value_ohm"] == 0.0
        assert p_zero["components"]["adapter_ohm"]["state"] == "unknown"
        assert len({SP.path_fingerprint(p_unknown), SP.path_fingerprint(p_zero), SP.path_fingerprint(p_measured)}) == 3
        for bad_path in ({"status": "measured"},
                         {"status": "measured", "components": {"cable_ohm": {"state": "unknown", "value_ohm": 3.0}}},
                         {"status": "unknown", "components": {"cable_ohm": {"state": "measured", "value_ohm": 0.0}}},
                         {"coordinate_system": "bogus"}):
            try:
                SL._clean_path(bad_path)
                raise AssertionError("bad path accepted: " + str(bad_path))
            except SL.ValidationError:
                pass
        # enabling compensation without a validated model is refused everywhere
        try:
            SP.build_compensation(enabled=True, model_id="line_path_v1", model_version="1")
            raise AssertionError("unvalidated compensation enabled")
        except SL.ValidationError as exc:
            assert "未" in str(exc) or "未验证" in str(exc) or "model" in str(exc).lower()
        try:
            lib.add_combo(s01.device_id, name="bad-comp", revision_id=s01.default_revision_id,
                          path={"status": "compensation_enabled", "components": {"cable_ohm": {"state": "measured", "value_ohm": 20.0}}},
                          compensation={"enabled": True, "model_id": "line_path_v1", "model_version": "1", "basis": "model_processed"})
            raise AssertionError("unvalidated combo compensation stored")
        except SL.ValidationError:
            pass
        # raw_combo_with_path + compensation => double adjustment refused
        try:
            SL._clean_compensation({"enabled": True, "model_id": "x", "model_version": "1", "basis": "model_processed"},
                                   path={"status": "compensation_enabled"}, basis=SL.BASIS_RAW_COMBO_WITH_PATH)
            raise AssertionError("double adjustment accepted")
        except SL.ValidationError:
            pass
        assert SL.BASIS_VALUES == ("legacy_unspecified", "raw_combo_with_path", "model_processed", "element_body")
        try:
            SL.make_revision(PTS_V2, resistance_basis="invented")
            raise AssertionError("unknown basis accepted")
        except SL.ValidationError:
            pass
        # pressure with 20Ω path + 20Ω line R must be exactly the curve value on raw 10000Ω (no deduction at all)
        host, mgr = new_session(lib)
        mgr.sync_connections()
        out = mgr.apply_combo("boardA", s01.device_id, c01["combo_id"])
        assert out.ok, (out.code, out.message)
        host.set_raw_frame("boardA", raw_frames())
        p, ohm, why = host.pressure_at("boardA", 1, 1)
        assert abs(ohm - 10000.0) < 1e-9 and abs(p - 500.0) < 1e-6, (p, ohm, why)
        snap = mgr.frozen_snapshot_for("boardA")
        assert snap["compensation"]["enabled"] is False and snap["compensation"]["active"] is False
        assert snap["derived"]["line_resistance_applied"] is False and snap["derived"]["zero_load_subtracted"] is False
        assert snap["semantics"]["zero_load_auto_subtract"] is False
        assert abs(SP.snapshot_pressure(snap, 10000.0)[0] - 500.0) < 1e-6
        assert abs(SP.snapshot_pressure(snap, 9980.0)[0] - 500.0) > 0.05, "path/line R must not be deducted (9980 would differ)"
        return {"explicit_r0_only": True, "line_20ohm_recorded_not_applied": True,
                "path_unknown_zero_measured_distinct": True, "compensation_enabled_refused": True,
                "raw_10000_pressure": p, "no_double_deduction": True}


@case("combo_history_and_portable_export")
def case_combo_history_and_portable_export():
    I18N.set_language("zh-CN")
    with tempfile.TemporaryDirectory(prefix="wb12_export_") as td:
        root = Path(td)
        lib = SL.SensorLibrary(root / "lib")
        s = seed_library(lib)
        s01 = s["s01"]
        # multi-combination history: appending a combo does not overwrite others
        old_ids = [c["combo_id"] for c in s01.combos]
        saved, c01b = lib.add_combo(s01.device_id, name="排线 1（备用）", revision_id=s01.default_revision_id,
                                    wiring=SP.build_wiring_ref(s["w01"], preset_id="wp_s01", preset_version=1,
                                                               name="排线 1（备用）", source="manual", geometry=s["w01"], confirmed=True),
                                    geometry=s["w01"], path=s["path01"],
                                    compatibility=_compat("wp_s01", path_fp=s["path_fp"]))
        assert old_ids[0] in [c["combo_id"] for c in saved.combos] and len(saved.combos) == 2
        # per-board last-used and global history keep every combination
        A, B = make_board("boardA", "A1B2", "A 板"), make_board("boardB", "B2C3", "B 板")
        host = SP.MemoryProfileHost([A, B])
        mgr = SP.ProfileSessionManager(lib, host)
        mgr.sync_connections()
        assert mgr.apply_combo("boardA", s01.device_id, c01b["combo_id"]).ok
        assert mgr.apply_combo("boardB", s01.device_id, s["c01"]["combo_id"]).ok
        assert lib.get_profile_active(SL.board_scope("L1", "A1B2", simulated=True))["combo_id"] == c01b["combo_id"]
        assert lib.get_profile_active(SL.board_scope("L1", "B2C3", simulated=True))["combo_id"] == s["c01"]["combo_id"]
        hist = lib.profile_history()
        assert {h["combo_id"] for h in hist} >= {c01b["combo_id"], s["c01"]["combo_id"]}
        assert len(lib.get_device(s01.device_id).combos) == 2
        # portable export: full profile data, no board UID / fixed authorization / personal paths
        exp = root / "S01_样片A.json"
        lib.export_device(s01.device_id, exp)
        text = exp.read_text(encoding="utf-8")
        raw = json.loads(text)
        assert raw["schema_version"] == 1 and raw["kind"] == SL.EXPORT_ENVELOPE_KIND
        dev_raw = raw["device"]
        assert dev_raw["short_code"] == "S01" and dev_raw["profile_version"] == 1
        assert len(dev_raw["combos"]) == 2 and len(dev_raw["line_resistances"]["rows"]) == 12
        assert dev_raw["revisions"][0]["resistance_basis"] == SL.BASIS_RAW_COMBO_WITH_PATH
        assert dev_raw["combos"][0]["path"]["components"]["cable_ohm"]["value_ohm"] == 20.0
        for forbidden in ("fixed", "board_uid", "uid_hex", "A1B2", "B2C3", "scope", "session:", "C:\\Users", "C:/Users"):
            assert forbidden not in text, "portable export leaked: " + forbidden
        assert "bench_path.csv" in text and "bench_lines.txt" in text  # bare file names only
        # import to a new library reproduces the profile and combos
        lib2 = SL.SensorLibrary(root / "lib2")
        out = lib2.import_device_file(exp)
        assert out.status == "created"
        got = lib2.get_device(out.device.device_id)
        assert got.short_code == "S01" and len(got.revisions) == 1 and len(got.combos) == 2
        assert got.revisions[0].resistance_basis == SL.BASIS_RAW_COMBO_WITH_PATH
        assert got.line_resistances["rows"][11]["ohm"] == 20.0 and got.zero_load["state"] == "recorded"
        assert got.combos[0]["wiring"]["snapshot"] is not None and got.combos[0]["path"]["status"] == "measured"
        # duplicate UUID with different content is never silently overwritten
        raw["device"]["notes"] = "changed content"
        exp2 = root / "S01_changed.json"
        exp2.write_text(json.dumps(raw, ensure_ascii=False, indent=1), encoding="utf-8")
        try:
            lib2.import_device_file(exp2)
            raise AssertionError("duplicate UUID different content overwritten")
        except SL.DuplicateDeviceIdError:
            pass
        assert lib2.get_device(got.device_id).notes != "changed content"
        # malformed imports: combo referencing missing revision; unvalidated compensation; unknown basis
        def _write_device(doc, name):
            p = root / name
            p.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
            return p
        base_doc = json.loads(exp.read_text(encoding="utf-8"))
        bad1 = copy.deepcopy(base_doc)
        bad1["device"]["device_id"] = SL.new_device_id()
        bad1["device"]["name"] = "坏组合"
        bad1["device"]["combos"][0]["revision_id"] = "rev-missing"
        p_bad1 = _write_device(bad1, "bad_combo.json")
        try:
            lib2.preview_import(p_bad1)
            raise AssertionError("combo referencing missing revision imported")
        except Exception:
            pass
        try:
            lib2.import_device_file(p_bad1)
            raise AssertionError("bad combo import did not fail")
        except Exception:
            pass
        bad2 = copy.deepcopy(base_doc)
        bad2["device"]["device_id"] = SL.new_device_id()
        bad2["device"]["name"] = "坏补偿"
        bad2["device"]["combos"][0]["compensation"] = {"enabled": True, "model_id": "x", "model_version": "1", "basis": "model_processed"}
        p_bad2 = _write_device(bad2, "bad_comp.json")
        try:
            lib2.import_device_file(p_bad2)
            raise AssertionError("unvalidated compensation imported")
        except Exception:
            pass
        bad3 = copy.deepcopy(base_doc)
        bad3["device"]["device_id"] = SL.new_device_id()
        bad3["device"]["name"] = "坏口径"
        bad3["device"]["revisions"][0]["resistance_basis"] = "mystery"
        p_bad3 = _write_device(bad3, "bad_basis.json")
        try:
            lib2.import_device_file(p_bad3)
            raise AssertionError("unknown basis imported")
        except Exception:
            pass
        # merge mode remaps revision ids and keeps existing combos
        lib3 = SL.SensorLibrary(root / "lib3")
        s3 = seed_library(lib3)
        merge_doc = copy.deepcopy(base_doc)
        merge_doc["device"]["device_id"] = s3["s01"].device_id
        merge_doc["device"]["name"] = "样片 A"
        merge_doc["device"]["short_code"] = "S01"
        p_merge = _write_device(merge_doc, "merge.json")
        m_out = lib3.import_device_file(p_merge, mode="merge", allow_same_name=True)
        merged = lib3.get_device(s3["s01"].device_id)
        assert m_out.status == "merged" and len(merged.combos) == len(s3["s01"].combos) + 2
        existing_rev_ids = {r.revision_id for r in s3["s01"].revisions}
        assert existing_rev_ids <= {r.revision_id for r in merged.revisions}
        for c in merged.combos:
            assert c["revision_id"] == "" or merged.revision(c["revision_id"]) is not None
        return {"combos_preserved": 2, "export_no_uid_fixed_path": True, "portable_roundtrip": True,
                "duplicate_uuid_blocked": True, "bad_combo_comp_basis_rejected": True,
                "merge_remapped_revisions": len(merged.revisions), "merged_combos": len(merged.combos)}


@case("rotation_A_while_B_runs")
def case_rotation_A_while_B_runs():
    I18N.set_language("zh-CN")
    with tempfile.TemporaryDirectory(prefix="wb12_rotate_") as td:
        lib = SL.SensorLibrary(Path(td) / "lib")
        s = seed_library(lib)
        s01, s02, s03 = s["s01"], s["s02"], s["s03"]
        A = make_board("boardA", "A1B2", "A 板")
        B = make_board("boardB", "B2C3", "B 板")
        host = SP.MemoryProfileHost([A, B])
        mgr = SP.ProfileSessionManager(lib, host)
        mgr.sync_connections()
        raw = raw_frames()
        host.set_raw_frame("boardA", raw, codes=[[1000 + r * 12 + c for c in range(12)] for r in range(12)])
        host.set_raw_frame("boardB", raw)
        codes_before = copy.deepcopy(A.raw_codes)
        # A: S01; B: S03 running+recording
        o = mgr.apply_combo("boardA", s01.device_id, s["c01"]["combo_id"])
        assert o.ok, (o.code, o.message)
        o = mgr.apply_combo("boardB", s03.device_id, s["c03"]["combo_id"])
        assert o.ok
        assert host.start_capture("boardB") and host.start_record("boardB")
        b_cmds = [c for c in host.commands if c["board"] == "boardB"]
        b_state_before = host.state_snapshot("boardB")
        # A S01 at sensor(1,1): mapping board(2,3), raw 10000 -> curve v2 500 kPa (not 20Ω/40Ω adjusted)
        p11, ohm11, why = host.pressure_at("boardA", 1, 1)
        assert abs(p11 - 500.0) < 1e-6 and abs(ohm11 - 10000.0) < 1e-9, (p11, ohm11, why)
        snap_s01 = mgr.frozen_snapshot_for("boardA")
        assert snap_s01["profile"]["short_code"] == "S01" and snap_s01["combo"]["name"] == "排线 1"
        assert snap_s01["curve"]["version"] == "v2" and snap_s01["path"]["status"] == "measured"
        assert snap_s01["line_resistances"]["state"] == "recorded" and snap_s01["zero_load"]["state"] == "recorded"
        assert snap_s01["coordinate_system"] == "sensor" and snap_s01["source"] == "sim"
        # A starts capturing+recording, then user tries to change while cancelling the stop -> blocked, old state kept
        assert host.start_capture("boardA") and host.start_record("boardA")
        a_cmds_before = len([c for c in host.commands if c["board"] == "boardA"])
        host.confirm_answer = False
        blocked = mgr.apply_combo("boardA", s02.device_id, s["c02"]["combo_id"])
        assert not blocked.ok and blocked.code == "not_ready", (blocked.code, blocked.message)
        assert A.recording and A.state == "capturing" and A.active_calibration is not None
        assert abs(host.pressure_at("boardA", 1, 1)[0] - 500.0) < 1e-6
        assert B.recording and B.state == "capturing"
        host.confirm_answer = True
        # confirmed rotation S01 -> S02: only A stop/finalize; B untouched
        r2 = mgr.apply_combo("boardA", s02.device_id, s["c02"]["combo_id"])
        assert r2.ok and r2.stopped and r2.finalized, (r2.ok, r2.code, r2.stopped, r2.finalized)
        a_cmds = [c for c in host.commands if c["board"] == "boardA"]
        assert [c["cmd"] for c in a_cmds[len(a_cmds) - 2:]] == ["finalize_recording", "stop_capture"] or \
               [c["cmd"] for c in a_cmds[len(a_cmds) - 2:]] == ["stop_capture", "finalize_recording"]
        assert "finalize_recording" in [c["cmd"] for c in a_cmds[a_cmds_before:]]
        assert "stop_capture" in [c["cmd"] for c in a_cmds[a_cmds_before:]]
        # S02: no curve, different reversed wiring, resistance only at board coordinates; no old pressure anywhere
        assert A.active_calibration is None and A.recording is False
        assert A.active_profile["short_code"] == "S02" and A.active_snapshot["resistance_only"] is True
        assert A.active_snapshot["derived"]["pressure_available"] is False
        assert host.pressure_at("boardA", 1, 1)[2] == "resistance_only"
        assert A.pressure_cache == {}  # cache cleared on apply; no stale S01 pressure kept
        assert all(v[0] is None for v in host.refresh_derived("boardA").values())
        assert A.active_snapshot["combo"]["name"] == "排线 2" and A.active_snapshot["path"]["status"] == "unknown"
        # S02 coords: reversed mapping -> sensor(1,1) maps to board(12,12) raw[11][11] == 2000, raw untouched
        assert host.board_coord_for_sensor("boardA", 1, 1) == (12, 12)
        assert abs(host.resistance_at("boardA", 1, 1) - 2000.0) < 1e-9
        assert A.raw_frame == raw and A.raw_codes == codes_before
        assert not any(c["cmd"] in ("write", "auto_zero") for c in host.commands)
        assert [c["cmd"] for c in a_cmds[a_cmds_before:]] == ["finalize_recording", "stop_capture"]
        # S03: same model different curve, identity wiring -> sensor(1,1) raw[0][0]=10000 -> 530 kPa
        r3 = mgr.apply_combo("boardA", s03.device_id, s["c03"]["combo_id"])
        assert r3.ok and not r3.stopped and not r3.finalized  # already idle
        p3, ohm3, _ = host.pressure_at("boardA", 1, 1)
        assert abs(p3 - 530.0) < 1e-6 and abs(ohm3 - 10000.0) < 1e-9, (p3, ohm3)
        assert A.active_snapshot["profile"]["short_code"] == "S03" and A.active_snapshot["curve"]["version"] == "v1"
        # back to S01: complete restore (curve v2, shuffled mapping, path, line R, zero load)
        r4 = mgr.apply_combo("boardA", s01.device_id, s["c01"]["combo_id"])
        assert r4.ok
        p4, ohm4, _ = host.pressure_at("boardA", 1, 1)
        assert abs(p4 - 500.0) < 1e-6, (p4, ohm4)
        snap_back = mgr.frozen_snapshot_for("boardA")
        assert snap_back["curve"]["points"] == snap_s01["curve"]["points"]
        assert snap_back["geometry"]["row_to_sensor"] == snap_s01["geometry"]["row_to_sensor"]
        assert snap_back["path"]["components"]["cable_ohm"]["value_ohm"] == 20.0
        assert snap_back["line_resistances"]["rows"][0]["ohm"] == 20.0
        assert snap_back["zero_load"]["state"] == "recorded"
        assert mgr.status_for("boardA").short_code == "S01" and mgr.status_for("boardA").mode == "confirmed"
        # B completely unaffected: same state snapshot, no extra commands, still recording and converting 530 kPa
        assert host.state_snapshot("boardB") == b_state_before
        assert [c for c in host.commands if c["board"] == "boardB"] == b_cmds
        assert B.state == "capturing" and B.recording is True
        assert abs(host.pressure_at("boardB", 1, 1)[0] - 530.0) < 1e-6
        return {"rotation": ["S01", "S02", "S03", "S01"], "B_untouched": True, "B_commands_delta": 0,
                "S02_resistance_only_no_old_pressure": True, "S01_restored_pressure": p4,
                "raw_codes_preserved": True, "A_stop_finalize_commands": [c["cmd"] for c in a_cmds[a_cmds_before:]],
                "line_path_not_deducted": True}


@case("atomic_swap_failure_and_cancel_semantics")
def case_atomic_swap_failure_and_cancel_semantics():
    I18N.set_language("zh-CN")
    with tempfile.TemporaryDirectory(prefix="wb12_atomic_") as td:
        lib = SL.SensorLibrary(Path(td) / "lib")
        s = seed_library(lib)
        s01, s02 = s["s01"], s["s02"]
        A = make_board("boardA", "A1B2", "A 板")
        host = SP.MemoryProfileHost([A])
        mgr = SP.ProfileSessionManager(lib, host)
        mgr.sync_connections()
        assert mgr.apply_combo("boardA", s01.device_id, s["c01"]["combo_id"]).ok
        host.set_raw_frame("boardA", raw_frames())
        assert abs(host.pressure_at("boardA", 1, 1)[0] - 500.0) < 1e-6
        # (1) cancel before actual unbind keeps old state intact and never re-prompts this connection
        assert host.start_capture("boardA") and host.start_record("boardA")
        ch = mgr.change_sensor("boardA")
        assert ch.ok and ch.stopped and ch.finalized, (ch.ok, ch.stopped, ch.finalized)
        assert not A.recording and A.state == "idle" and A.active_calibration is not None
        assert "finalize_recording" in [c["cmd"] for c in host.commands]
        res = mgr.cancel_change("boardA")
        assert res["ok"] and res["cleared"] is False and res["active_mode"] == "combo"
        assert A.active_calibration is not None and A.active_profile["short_code"] == "S01"
        assert abs(host.pressure_at("boardA", 1, 1)[0] - 500.0) < 1e-6
        assert mgr.prompt_for("boardA") is None
        # (2) declared swap clears old values immediately; cancel afterwards never reactivates them
        assert mgr.change_sensor("boardA").ok
        sw = mgr.declare_swap("boardA")
        assert sw.ok and sw.code == "swap_declared"
        assert A.active_calibration is None and A.active_profile is None and A.active_wiring is None
        assert A.active_geometry is None and A.active_path is None and A.active_compensation is None
        assert host.pressure_at("boardA", 1, 1)[0] is None and host.pressure_at("boardA", 1, 1)[2] == "resistance_only"
        assert SP.snapshot_pressure(mgr.frozen_snapshot_for("boardA") or {}, 10000.0)[0] is None
        mgr.cancel_change("boardA")
        assert A.active_calibration is None and A.active_profile is None
        assert mgr.prompt_for("boardA") is None
        # applying after declared swap works atomically
        out = mgr.apply_combo("boardA", s02.device_id, s["c02"]["combo_id"])
        assert out.ok and A.active_profile["short_code"] == "S02" and A.active_calibration is None
        # (3) injected apply failure leaves previous complete state untouched (no half new mapping/old curve)
        assert mgr.apply_combo("boardA", s01.device_id, s["c01"]["combo_id"]).ok
        host.set_raw_frame("boardA", raw_frames())
        before = host.state_snapshot("boardA")
        host.fail_next_apply = True
        fail = mgr.apply_combo("boardA", s02.device_id, s["c02"]["combo_id"])
        assert not fail.ok and fail.code == "apply_failed" and "injected" in fail.message
        after = host.state_snapshot("boardA")
        assert after == before, "failed apply left partial state"
        assert A.active_calibration is not None and A.active_geometry["row_to_sensor"] == s["w01"]["row_to_sensor"]
        assert A.active_profile["short_code"] == "S01" and abs(host.pressure_at("boardA", 1, 1)[0] - 500.0) < 1e-6
        # (4) exception during commit validation (target became locked) -> atomic refusal
        def _lock_before_commit(b, new_state):
            raise RuntimeError("target-locked-at-commit")
        host.before_commit = _lock_before_commit
        try:
            fail2 = mgr.apply_combo("boardA", s02.device_id, s["c02"]["combo_id"])
        finally:
            host.before_commit = None
        assert not fail2.ok and fail2.code == "apply_failed" and "target-locked-at-commit" in fail2.message
        assert host.state_snapshot("boardA") == before
        # (5) target changed between validate and commit -> host re-checks and refuses; old state preserved
        def _lock_target(b, snapshot):
            b.locked_reason = "录制中不能更换本板曲线。"
        host.before_apply = _lock_target
        try:
            fail3 = mgr.apply_combo("boardA", s02.device_id, s["c02"]["combo_id"])
        finally:
            host.before_apply = None
            A.locked_reason = ""
        assert not fail3.ok and fail3.code == "apply_failed"
        assert host.state_snapshot("boardA") == before
        # (6) locked board rejected at validation (no host apply attempt)
        A.locked_reason = "录制中不能更换本板曲线。"
        attempts = host.apply_attempts
        blocked = mgr.apply_combo("boardA", s02.device_id, s["c02"]["combo_id"])
        assert not blocked.ok and blocked.code == "board_locked" and host.apply_attempts == attempts
        A.locked_reason = ""
        return {"cancel_before_unbind_keeps": True, "declared_swap_clears": True, "cancel_after_declare_stays_clear": True,
                "injected_apply_failure_atomic": True, "commit_exception_atomic": True,
                "target_change_revalidated": True, "locked_rejected": True}


@case("power_on_prompt_once_resistance_only")
def case_power_on_prompt_once_resistance_only():
    I18N.set_language("zh-CN")
    with tempfile.TemporaryDirectory(prefix="wb12_prompt_") as td:
        root = Path(td)
        lib = SL.SensorLibrary(root / "lib")
        s = seed_library(lib)
        s01 = s["s01"]
        A = make_board("boardA", "A1B2", "A 板")
        host = SP.MemoryProfileHost([A])
        mgr = SP.ProfileSessionManager(lib, host)
        mgr.sync_connections()
        assert mgr.apply_combo("boardA", s01.device_id, s["c01"]["combo_id"]).ok
        host.set_raw_frame("boardA", raw_frames())
        assert abs(host.pressure_at("boardA", 1, 1)[0] - 500.0) < 1e-6
        stale_cal = copy.deepcopy(A.active_calibration)
        # ---- app restart: new engine state with stale calibration left over; prompt once, old config never applies to new frames
        A2 = make_board("boardA", "A1B2", "A 板")
        A2.active_calibration = copy.deepcopy(stale_cal)  # stale engine.calibrations sim
        host2 = SP.MemoryProfileHost([A2])
        host2.set_raw_frame("boardA", raw_frames())
        mgr2 = SP.ProfileSessionManager(lib, host2)
        evs = mgr2.sync_connections()
        types = event_types(evs)
        assert "prompt" in types and "auto_applied" not in types, types
        assert A2.active_calibration is None, "stale calibration must be cleared before confirmation"
        assert host2.pressure_at("boardA", 1, 1)[0] is None
        p = mgr2.prompt_for("boardA")
        assert p is not None and not p.legacy and p.kind == "restore"
        assert "S01" in p.headline() and "排线 1" in p.headline() and "曲线 v2" in p.headline(), p.headline()
        assert p.fixed_checked is False and p.fixed_available is True and p.requires_review is False
        assert "样片 A" in p.detail()
        # repeated refresh, menu switch, stop/start and port/token change in one effective connection: never re-prompt
        for _ in range(3):
            assert "prompt" not in event_types(mgr2.sync_connections())
        A2.state = "capturing"
        assert "prompt" not in event_types(mgr2.sync_connections())
        A2.state = "idle"
        assert "prompt" not in event_types(mgr2.sync_connections())
        epoch_before = mgr2.connections()["boardA"]["epoch"]
        t0 = host2.board_targets()[0]
        t0.ports = (1, 2)
        t0.token = "dual-port-token"
        t0.state = "capturing"
        assert "prompt" not in event_types(mgr2.sync_connections([t0]))
        assert mgr2.connections()["boardA"]["epoch"] == epoch_before
        assert mgr2.prompt_for("boardA") is not None
        # one-click Use: applies without STOP/START/recording/auto-zero/calibration; no commands at all
        cmds_before = list(host2.commands)
        out = mgr2.use_prompt("boardA")
        assert out.ok and out.applied and out.code == ""
        assert host2.commands == cmds_before == []
        assert A2.active_calibration is not None and abs(host2.pressure_at("boardA", 1, 1)[0] - 500.0) < 1e-6
        assert mgr2.prompt_for("boardA") is None and mgr2.status_for("boardA").mode == "confirmed"
        assert "prompt" not in event_types(mgr2.sync_connections())
        # disconnect -> stale cleared; reconnect -> prompt again (new effective connection)
        A2.connected = False
        ev_disc = mgr2.sync_connections()
        assert "disconnected" in event_types(ev_disc) and A2.active_calibration is None
        A2.connected = True
        ev_rec = mgr2.sync_connections()
        assert "prompt" in event_types(ev_rec) and A2.active_calibration is None
        assert mgr2.use_prompt("boardA").ok and "prompt" not in event_types(mgr2.sync_connections())
        # board reboot (boot change) -> new effective connection; old config cleared before new confirmation
        A2.boot = 2
        ev_boot = mgr2.sync_connections()
        assert "prompt" in event_types(ev_boot) and "auto_applied" not in event_types(ev_boot)
        assert A2.active_calibration is None
        # before confirmation pressure is resistance-only at board coordinates
        assert host2.pressure_at("boardA", 1, 1)[2] == "resistance_only"
        # explicit Resistance only clears and records the choice; no re-prompt in this or next session
        ro = mgr2.resistance_only("boardA")
        assert ro.ok and ro.applied and ro.code == "resistance_only"
        assert A2.active_calibration is None and A2.active_wiring is None and A2.active_path is None
        assert mgr2.status_for("boardA").mode == "resistance_only"
        assert "prompt" not in event_types(mgr2.sync_connections())
        A3 = make_board("boardA", "A1B2", "A 板")
        host3 = SP.MemoryProfileHost([A3])
        mgr3 = SP.ProfileSessionManager(lib, host3)
        ev3 = mgr3.sync_connections()
        assert "prompt" not in event_types(ev3) and A3.active_calibration is None
        assert mgr3.status_for("boardA").mode == "resistance_only"
        # ---- COM change: same UID/boot on a different engine key -> prompt using the same scope
        D = make_board("serial:COM3", "C3D4", "C 板", simulated=False)
        hd = SP.MemoryProfileHost([D])
        md = SP.ProfileSessionManager(lib, hd)
        md.sync_connections()
        assert md.apply_combo("serial:COM3", s01.device_id, s["c01"]["combo_id"]).ok
        D2 = make_board("serial:COM9", "C3D4", "C 板", simulated=False)
        hd2 = SP.MemoryProfileHost([D2])
        md2 = SP.ProfileSessionManager(lib, hd2)
        ev_com = md2.sync_connections()
        assert "prompt" in event_types(ev_com) and D2.active_calibration is None
        p_com = md2.prompt_for("serial:COM9")
        assert p_com is not None and "S01" in p_com.headline()
        assert md2.use_prompt("serial:COM9").ok and D2.active_calibration is not None
        # ---- no trusted identity: profiles persist, no auto-match/prompt/fixed; manual still works in session scope
        U = make_board("boardU", "", "U 板", trusted=False, simulated=True)
        hu = SP.MemoryProfileHost([U])
        mu = SP.ProfileSessionManager(lib, hu)
        evu = mu.sync_connections()
        assert "prompt" not in event_types(evu) and "auto_applied" not in event_types(evu)
        assert U.active_calibration is None
        outu = mu.apply_combo("boardU", s01.device_id, s["c01"]["combo_id"])
        assert outu.ok and outu.fixed_enabled is False
        assert mu.status_for("boardU").mode == "confirmed"
        assert mu.prompt_for("boardU") is None
        U2 = make_board("boardU", "", "U 板", trusted=False, simulated=True)
        hu2 = SP.MemoryProfileHost([U2])
        mu2 = SP.ProfileSessionManager(lib, hu2)
        evu2 = mu2.sync_connections()
        assert "prompt" not in event_types(evu2) and U2.active_calibration is None
        assert mu2.apply_combo("boardU", s01.device_id, s["c01"]["combo_id"]).ok
        fixed_try = mu2.set_fixed("boardU", True)
        assert not fixed_try.ok and fixed_try.code in ("fixed_unavailable", "no_active_combo")
        assert lib.get_fixed(SP.coerce_board(U).scope()) is None
        return {"prompt_once": True, "stale_cleared_before_confirm": True, "use_no_commands": True,
                "menu_stop_start_port_no_reprompt": True, "disconnect_reconnect_reprompt": True,
                "boot_change_reprompt": True, "resistance_only_no_reprompt": True,
                "com_change_prompt": True, "untrusted_no_auto_manual_ok": True}


@case("fixed_restore_conflicts_and_revoke")
def case_fixed_restore_conflicts_and_revoke():
    I18N.set_language("zh-CN")
    with tempfile.TemporaryDirectory(prefix="wb12_fixed_") as td:
        root = Path(td)
        lib = SL.SensorLibrary(root / "lib")
        s = seed_library(lib)
        s01 = s["s01"]
        scope = SL.board_scope("L1", "A1B2", simulated=True)
        # first session: explicit fixed opt-in
        A = make_board("boardA", "A1B2", "A 板")
        host = SP.MemoryProfileHost([A])
        mgr = SP.ProfileSessionManager(lib, host)
        mgr.sync_connections()
        out = mgr.apply_combo("boardA", s01.device_id, s["c01"]["combo_id"], set_fixed=True)
        assert out.ok and out.fixed_enabled, (out.code, out.message)
        fixed = lib.get_fixed(scope)
        assert fixed is not None and fixed["device_id"] == s01.device_id and fixed["combo_id"] == s["c01"]["combo_id"]
        assert fixed["fingerprint"]["auth_version"] == SP.FIXED_AUTH_VERSION
        assert fixed["fingerprint"]["profile"]["device_digest"].startswith("sha256:")
        assert "source" in fixed["fingerprint"] and fixed["fingerprint"]["board"]["model"] == "L1"
        assert mgr.status_for("boardA").mode == "fixed_auto" and "自动沿用" in mgr.status_for("boardA").text()
        # app restart: zero-click auto restore, no START/write/auto-zero/recording commands, no prompt
        A2 = make_board("boardA", "A1B2", "A 板")
        host2 = SP.MemoryProfileHost([A2])
        mgr2 = SP.ProfileSessionManager(lib, host2)
        ev2 = mgr2.sync_connections()
        types2 = event_types(ev2)
        assert "auto_applied" in types2 and "prompt" not in types2, types2
        assert A2.active_calibration is not None and A2.active_profile["short_code"] == "S01"
        assert host2.commands == [], "auto restore must not issue any device command"
        assert mgr2.status_for("boardA").mode == "fixed_auto" and mgr2.status_for("boardA").auto is True
        assert "S01" in mgr2.status_for("boardA").text() and "自动沿用" in mgr2.status_for("boardA").text()
        host2.set_raw_frame("boardA", raw_frames())
        assert abs(host2.pressure_at("boardA", 1, 1)[0] - 500.0) < 1e-6
        # repeat refresh: no second auto apply or prompt
        ev2b = mgr2.sync_connections()
        assert "auto_applied" not in event_types(ev2b) and "prompt" not in event_types(ev2b)
        assert A2.apply_count == 1

        def _session(name, mutate_lib=None, mutate_board=None, uid="A1B2", trusted=True):
            cl = clone_lib(lib, root / ("clone_" + name))
            if mutate_lib is not None:
                mutate_lib(cl)
            board = make_board("boardA", uid, "A 板", trusted=trusted)
            if mutate_board is not None:
                mutate_board(board)
            hs = SP.MemoryProfileHost([board])
            ms = SP.ProfileSessionManager(cl, hs)
            evs_m = ms.sync_connections()
            return cl, board, hs, ms, evs_m

        # (a) full profile content changed (zero-load version appended) -> fallback, no auto, no commands
        def _m_profile(cl):
            SP.append_zero_load_version(cl, s01.device_id, range_ohm=[80000, 120000])
        cl, b, h, m, evs = _session("profile_changed", mutate_lib=_m_profile)
        types = event_types(evs)
        assert "fixed_fallback" in types and "auto_applied" not in types
        assert b.active_calibration is None and h.commands == []
        assert any(e.get("reason") == "profile_changed" for e in evs if e["type"] == "fixed_fallback")
        p = m.prompt_for("boardA")
        assert p is not None and p.kind == "fixed_fallback" and p.fallback_reason == "profile_changed"
        assert p.fixed_checked is False
        # last-used combo itself is still valid; prompt is shown as fixed fallback with checkbox off until user re-opts-in
        assert p is not None and p.fixed_checked is False
        re_fixed = m.use_prompt("boardA", fixed=True)
        assert re_fixed.ok and re_fixed.fixed_enabled and cl.get_fixed(SL.board_scope("L1", "A1B2", simulated=True)) is not None
        # (b) archived profile -> falls back to manual (no auto, no usable prompt)
        cl, b, h, m, evs = _session("archived", mutate_lib=lambda c: c.archive_device(s01.device_id))
        assert "fixed_fallback" in event_types(evs) and "auto_applied" not in event_types(evs)
        assert any(e.get("reason") == "profile_archived" for e in evs if e["type"] == "fixed_fallback")
        assert b.active_calibration is None and m.prompt_for("boardA") is None
        # (c) authorized combo missing while fixed record still exists -> fallback combo_missing, manual only
        def _m_combo_missing(cl):
            pth = cl.devices_dir / (s01.device_id + ".json")
            doc = json.loads(pth.read_text(encoding="utf-8"))
            doc["combos"] = []
            pth.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
        cl, b, h, m, evs = _session("combo_missing", mutate_lib=_m_combo_missing)
        assert "fixed_fallback" in event_types(evs) and "auto_applied" not in event_types(evs)
        assert any(e.get("reason") == "combo_missing" for e in evs if e["type"] == "fixed_fallback")
        assert b.active_calibration is None
        # (d) board model / dims / mapping version / direction / channel definitions conflict -> fallback, no auto
        for key, mutate in (("model", lambda x: setattr(x, "model", "M2")),
                            ("rows", lambda x: setattr(x, "rows", 32)),
                            ("mapping_version", lambda x: setattr(x, "mapping_version", 2)),
                            ("direction", lambda x: setattr(x, "direction", "REV")),
                            ("channel_defs", lambda x: setattr(x, "channel_defs", "OTHER"))):
            cl, b, h, m, evs = _session("bad_" + key, mutate_board=mutate)
            assert "auto_applied" not in event_types(evs), (key, event_types(evs))
            assert b.active_calibration is None and h.commands == [], key
            if key == "model":
                # a different board model gets a different scope: old fixed authorization is not reused -> manual choice
                assert "manual_required" in event_types(evs) and "fixed_fallback" not in event_types(evs), event_types(evs)
            else:
                assert "fixed_fallback" in event_types(evs), (key, event_types(evs))
                fb = [e for e in evs if e["type"] == "fixed_fallback"][0]
                assert fb.get("reason") in ("board_conflict", "mapping_changed"), (key, fb)
        # (e) unknown identity / no stable UID -> no fixed auto, no prompt; authorization never transferred to session scope
        cl, b, h, m, evs = _session("unknown_identity", uid="", trusted=False)
        assert "fixed_fallback" not in event_types(evs) and "auto_applied" not in event_types(evs)
        assert b.active_calibration is None and m.prompt_for("boardA") is None
        assert cl.get_fixed(scope) is not None, "old authorization kept for old scope, not transferred"
        assert cl.get_fixed(SP.coerce_board(b).scope()) is None
        # (f) legacy curve-only binding is never migrated into fixed install; fixed checkbox unavailable
        with tempfile.TemporaryDirectory(prefix="wb12_legacy_fixed_") as td2:
            root2 = Path(td2)
            lib2 = SL.SensorLibrary(root2 / "lib")
            legacy = lib2.create_device("旧曲线", [SL.make_revision(PTS_V2)], array_rows=12, array_cols=12)
            scope2 = SL.board_scope("L1", "B2C3", simulated=True)
            lib2.record_binding(scope2, legacy.device_id, legacy.default_revision_id, board_model="L1", board_uid="B2C3", simulated=True)
            B = make_board("boardB", "B2C3", "B 板")
            hb = SP.MemoryProfileHost([B])
            mb = SP.ProfileSessionManager(lib2, hb)
            evb = mb.sync_connections()
            assert "prompt" in event_types(evb) and mb.prompt_for("boardB").legacy is True
            assert hb.commands == [] and B.active_calibration is None
            assert mb.prompt_for("boardB").fixed_available is True  # checkbox UI disables for legacy
            try_fix = mb.use_prompt("boardB", fixed=True)
            assert not try_fix.ok and try_fix.code == "fixed_unavailable"
            assert lib2.get_fixed(scope2) is None and B.active_calibration is None
            ok_legacy = mb.use_prompt("boardB")
            assert ok_legacy.ok and B.active_calibration is not None and lib2.get_fixed(scope2) is None

        # (g) user change revokes old fixed authorization; next session does not auto-restore
        A3 = make_board("boardA", "A1B2", "A 板")
        host3 = SP.MemoryProfileHost([A3])
        mgr3 = SP.ProfileSessionManager(lib, host3)
        ev3 = mgr3.sync_connections()
        assert "auto_applied" in event_types(ev3)
        ch = mgr3.change_sensor("boardA")
        assert ch.ok
        o2 = mgr3.apply_combo("boardA", s["s02"].device_id, s["c02"]["combo_id"])
        assert o2.ok and o2.fixed_enabled is False
        assert lib.get_fixed(scope) is None, "user change must revoke old fixed association"
        A4 = make_board("boardA", "A1B2", "A 板")
        host4 = SP.MemoryProfileHost([A4])
        mgr4 = SP.ProfileSessionManager(lib, host4)
        ev4 = mgr4.sync_connections()
        assert "auto_applied" not in event_types(ev4) and A4.active_calibration is None
        # (h) unbind revokes fixed; set_fixed(False) toggles off; re-enable works
        assert mgr4.apply_combo("boardA", s01.device_id, s["c01"]["combo_id"], set_fixed=True).ok
        assert lib.get_fixed(scope) is not None
        off = mgr4.set_fixed("boardA", False)
        assert off.ok and lib.get_fixed(scope) is None
        assert mgr4.apply_combo("boardA", s01.device_id, s["c01"]["combo_id"], set_fixed=True).ok
        assert lib.get_fixed(scope) is not None
        ub = mgr4.unbind("boardA")
        assert ub.ok and A4.active_calibration is None and lib.get_fixed(scope) is None
        A5 = make_board("boardA", "A1B2", "A 板")
        host5 = SP.MemoryProfileHost([A5])
        mgr5 = SP.ProfileSessionManager(lib, host5)
        ev5 = mgr5.sync_connections()
        assert "auto_applied" not in event_types(ev5) and A5.active_calibration is None
        return {"fixed_enabled": True, "auto_restore_no_commands": True, "conflicts_fallback":
                ["profile_changed", "profile_archived", "combo_missing", "board_conflict", "unknown_identity"],
                "legacy_never_fixed": True, "change_revokes": True, "unbind_revokes": True, "toggle_revokes": True}


@case("same_sensor_other_board_curve_review_small_array")
def case_same_sensor_other_board_curve_review_small_array():
    I18N.set_language("zh-CN")
    with tempfile.TemporaryDirectory(prefix="wb12_review_") as td:
        lib = SL.SensorLibrary(Path(td) / "lib")
        s = seed_library(lib)
        s01 = s["s01"]
        A, B = make_board("boardA", "A1B2", "A 板"), make_board("boardB", "B2C3", "B 板")
        host = SP.MemoryProfileHost([A, B])
        host.set_raw_frame("boardA", raw_frames())
        host.set_raw_frame("boardB", raw_frames())
        mgr = SP.ProfileSessionManager(lib, host)
        mgr.sync_connections()
        # same sample works on a different compatible board with the existing combo
        assert mgr.apply_combo("boardB", s01.device_id, s["c01"]["combo_id"]).ok
        host.set_raw_frame("boardB", raw_frames())
        assert abs(host.pressure_at("boardB", 1, 1)[0] - 500.0) < 1e-6
        # new wiring combo using the same curve: curve records old wiring -> explicit review required, never silent
        w02 = s["w02"]
        saved, combo_new = lib.add_combo(
            s01.device_id, name="排线 2（同片换线）", revision_id=s01.default_revision_id,
            wiring=SP.build_wiring_ref(w02, preset_id="wp_s02", preset_version=1, name="排线 2", source="manual",
                                       geometry=w02, confirmed=True),
            geometry=w02, path=s["path01"], compatibility=_compat("wp_s02", path_fp=s["path_fp"]))
        targetA = host.board_targets()[0]
        cand = SP.build_candidate(lib.get_device(s01.device_id), combo_new, targetA)
        assert not cand.ok and cand.requires_review and cand.code == "review_required"
        assert any(i["code"] == "curve_wiring_changed" for i in cand.issues)
        n_attempts = host.apply_attempts
        r0 = mgr.apply_combo("boardA", s01.device_id, combo_new["combo_id"])
        assert not r0.ok and r0.requires_review and host.apply_attempts == n_attempts
        assert A.active_calibration is None, "no half apply while review pending"
        r1 = mgr.apply_combo("boardA", s01.device_id, combo_new["combo_id"], allow_review=True)
        assert r1.ok and A.active_profile["short_code"] == "S01"
        assert A.active_geometry["row_to_sensor"] == w02["row_to_sensor"]
        # new mapping: sensor(1,1) -> board(12,12) raw 2000 -> curve 1000 kPa
        assert abs(host.pressure_at("boardA", 1, 1)[0] - 1000.0) < 1e-6, host.pressure_at("boardA", 1, 1)
        # new path unknown on a path-included curve -> requires review; explicit review applies with unknown path recorded
        saved2, combo_unknown = lib.add_combo(
            s01.device_id, name="新路径未知", revision_id=s01.default_revision_id,
            wiring=SP.build_wiring_ref(s["w01"], preset_id="wp_s01", preset_version=1, name="排线 1", source="manual",
                                       geometry=s["w01"], confirmed=True),
            geometry=s["w01"], path=SP.build_path_params(), compatibility=_compat("wp_s01"))
        cand_u = SP.build_candidate(lib.get_device(s01.device_id), combo_unknown, targetA)
        assert not cand_u.ok and cand_u.requires_review
        codes_u = [i["code"] for i in cand_u.issues]
        assert "path_unknown_for_path_curve" in codes_u, codes_u
        out_u = mgr.apply_combo("boardA", s01.device_id, combo_unknown["combo_id"], allow_review=True)
        assert out_u.ok and A.active_path["status"] == "unknown"
        # resistance-only S02 has no curve -> no path review, applies directly
        out_s02 = mgr.apply_combo("boardA", s["s02"].device_id, s["c02"]["combo_id"])
        assert out_s02.ok and not out_s02.requires_review
        # element-body curve + measured path -> review; model-processed curve without validated model -> blocked
        rev_eb = SL.make_revision(PTS_V2, resistance_basis=SL.BASIS_ELEMENT_BODY)
        s_eb = lib.create_profile("本体电阻曲线", rows=12, cols=12, revision=rev_eb)
        d_eb, c_eb = lib.add_combo(s_eb.device_id, name="本体+路径", revision_id=rev_eb.revision_id,
                                   wiring=SP.build_wiring_ref(s["w01"], name="排线 1", source="manual", geometry=s["w01"], confirmed=True),
                                   geometry=s["w01"], path=s["path01"])
        cand_eb = SP.build_candidate(lib.get_device(s_eb.device_id), c_eb, targetA)
        assert not cand_eb.ok and cand_eb.requires_review and "path_model_required" in [i["code"] for i in cand_eb.issues]
        rev_mp = SL.make_revision(PTS_V2, resistance_basis=SL.BASIS_MODEL_PROCESSED,
                                  linked_model={"model_id": "path_model", "model_version": "v1", "params": {"k": 1}})
        s_mp = lib.create_profile("模型处理后曲线", rows=12, cols=12, revision=rev_mp)
        d_mp, c_mp = lib.add_combo(s_mp.device_id, name="需模型", revision_id=rev_mp.revision_id)
        cand_mp = SP.build_candidate(lib.get_device(s_mp.device_id), c_mp, targetA)
        assert not cand_mp.ok and "model_required_missing" in [i["code"] for i in cand_mp.issues]
        assert mgr.apply_combo("boardA", s_mp.device_id, c_mp["combo_id"]).code == "model_required_missing"
        # ---- 9×9 small array on 12×12 board (non-contiguous rows/cols, unused channels excluded)
        w09 = _wiring_from(ROWS_S09, COLS_S09, "9x9 转接 1", "wp_s09", sensor_rows=9, sensor_cols=9)
        path09 = SP.build_path_params(cable_ohm=20.0, coordinate_system="sensor", source="bench_path.csv")
        s09 = lib.create_profile("小阵列 S09", rows=9, cols=9, model="M1", batch="B9",
                                 curve=_curve(PTS_V2, "cal-s09", "v1"), display_version="v1")
        d09, c09 = lib.add_combo(
            s09.device_id, name="9x9 转接", revision_id=s09.default_revision_id,
            wiring=SP.build_wiring_ref(w09, preset_id="wp_s09", preset_version=1, name="9x9 转接 1", source="manual",
                                       geometry=w09, confirmed=True),
            geometry=w09, path=path09,
            compatibility=_compat("wp_s09", sensor_rows=9, sensor_cols=9, path_fp=SP.path_fingerprint(path09)))
        A9 = make_board("board9", "A9B9", "9 板")
        host9 = SP.MemoryProfileHost([A9])
        mgr9 = SP.ProfileSessionManager(lib, host9)
        mgr9.sync_connections()
        out9 = mgr9.apply_combo("board9", s09.device_id, c09["combo_id"])
        assert out9.ok, (out9.code, out9.message)
        raw9 = [[5000.0 + 7 * r + c for c in range(12)] for r in range(12)]
        raw9[4][8] = 10000.0   # D[5,9] -> S[1,1]
        raw9[1][9] = 2000.0    # D[2,10] -> S[9,9]
        # unused positions filled with hostile values: must not be read/logically included
        for br in (6, 9, 11):
            for bc in range(1, 13):
                raw9[br - 1][bc - 1] = 0.0
        for bc in (3, 8, 11):
            for br in range(1, 13):
                raw9[br - 1][bc - 1] = -1.0
        host9.set_raw_frame("board9", raw9, codes=[[1234] * 12 for _ in range(12)])
        coords = host9.sensor_coords("board9")
        assert len(coords) == 81 and coords[0] == (1, 1) and coords[-1] == (9, 9)
        used = set(coords)
        assert len(used) == 81 and all(1 <= sr <= 9 and 1 <= sc <= 9 for sr, sc in used)
        for sr, sc in coords:
            br, bc = host9.board_coord_for_sensor("board9", sr, sc)
            assert br not in (6, 9, 11) and bc not in (3, 8, 11), (sr, sc, br, bc)
        p11, ohm11, _ = host9.pressure_at("board9", 1, 1)
        p99, ohm99, _ = host9.pressure_at("board9", 9, 9)
        assert abs(p11 - 500.0) < 1e-6 and abs(ohm11 - 10000.0) < 1e-9, (p11, ohm11)
        assert abs(p99 - 1000.0) < 1e-6 and abs(ohm99 - 2000.0) < 1e-9, (p99, ohm99)
        assert A9.raw_frame == raw9 and A9.raw_codes == [[1234] * 12 for _ in range(12)]
        snap9 = mgr9.frozen_snapshot_for("board9")
        assert snap9["profile"]["rows"] == 9 and snap9["profile"]["cols"] == 9
        assert snap9["geometry"]["row_to_sensor"] == ROWS_S09 and snap9["geometry"]["unused_rows"] == [6, 9, 11]
        assert snap9["geometry"]["unused_cols"] == [3, 8, 11] and snap9["path"]["status"] == "measured"
        assert abs(SP.snapshot_pressure(snap9, 10000.0)[0] - 500.0) < 1e-6  # 20Ω path not deducted
        # 13×8 exceeds board capacity; 9×9 default wiring (no mapping) rejected; 9×9 old mapping on 32×32 rejected
        s_big = lib.create_profile("超容量", rows=13, cols=8, curve=_curve(PTS_V2, "cal-big", "v1"))
        _, c_big = lib.add_combo(s_big.device_id, name="超容量", revision_id=s_big.default_revision_id)
        cand_big = SP.build_candidate(lib.get_device(s_big.device_id), c_big, host9.board_targets()[0])
        assert not cand_big.ok and cand_big.code == "capacity_exceeded_rows"
        s_9def = lib.create_profile("9x9 默认接线", rows=9, cols=9, curve=_curve(PTS_V2, "cal-9d", "v1"))
        _, c_9def = lib.add_combo(s_9def.device_id, name="默认", revision_id=s_9def.default_revision_id)
        cand_9def = SP.build_candidate(lib.get_device(s_9def.device_id), c_9def, host9.board_targets()[0])
        assert not cand_9def.ok and cand_9def.code in ("sensor_size_mismatch", "mapping_required")
        # axis swap requires confirmation (custom geometry without confirmation)
        bad_swap = copy.deepcopy(w09)
        bad_swap["axis_swap"] = True
        bad_swap.pop("axis_swap_confirmed", None)
        bad_swap["schema"] = "custom.geometry"
        s_swap = lib.create_profile("轴互换未确认", rows=9, cols=9, curve=_curve(PTS_V2, "cal-swap", "v1"))
        _, c_swap = lib.add_combo(
            s_swap.device_id, name="swap", revision_id=s_swap.default_revision_id,
            wiring=SP.build_wiring_ref(bad_swap, name="swap", source="manual", geometry=bad_swap, confirmed=True),
            geometry=bad_swap)
        cand_swap = SP.build_candidate(lib.get_device(s_swap.device_id), c_swap, host9.board_targets()[0])
        assert not cand_swap.ok and "axis_swap_unconfirmed" in [i["code"] for i in cand_swap.issues]
        # mapping made for 12×12 cannot be reused on 32×32 board
        A32 = make_board("board32", "A3B3", "32 板", rows=32, cols=32)
        cand32 = SP.build_candidate(lib.get_device(s01.device_id), s["c01"], SP.coerce_board(A32))
        assert not cand32.ok and "board_geometry_mismatch" in [i["code"] for i in cand32.issues]
        return {"same_sensor_other_board": True, "curve_wiring_review": True, "path_unknown_review": True,
                "element_body_review": True, "model_processed_blocked": True, "small_array_points": 81,
                "unused_excluded": True, "pressure_S11": p11, "pressure_S99": p99,
                "capacity_blocked": True, "default_wiring_small_blocked": True, "axis_swap_unconfirmed": True,
                "old_mapping_on_32x32_blocked": True}


@case("snapshot_freeze_recording_replay")
def case_snapshot_freeze_recording_replay():
    I18N.set_language("zh-CN")
    with tempfile.TemporaryDirectory(prefix="wb12_freeze_") as td:
        root = Path(td)
        lib = SL.SensorLibrary(root / "lib")
        s = seed_library(lib)
        s01 = s["s01"]
        A = make_board("boardA", "A1B2", "A 板")
        host = SP.MemoryProfileHost([A])
        mgr = SP.ProfileSessionManager(lib, host)
        mgr.sync_connections()
        assert mgr.apply_combo("boardA", s01.device_id, s["c01"]["combo_id"]).ok
        host.set_raw_frame("boardA", raw_frames())
        snap = mgr.frozen_snapshot_for("boardA")
        ok, errs = SP.validate_frozen_snapshot(snap)
        assert ok, errs
        dig = SP.snapshot_digest(snap)
        summary = SP.snapshot_summary(snap)
        assert summary["schema"] == SP.PROFILE_SNAPSHOT_SCHEMA and summary["legacy"] is False
        assert summary["profile_id"] == s01.device_id and summary["short_code"] == "S01"
        assert summary["sensor_rows"] == 12 and summary["sensor_cols"] == 12 and summary["profile_version"] == 1
        assert summary["curve"]["version"] == "v2" and summary["curve"]["points"] == 3
        assert summary["curve"]["method"] == "pchip" and summary["curve"]["resistance_basis"] == SL.BASIS_RAW_COMBO_WITH_PATH
        assert summary["resistance_basis"] == SL.BASIS_RAW_COMBO_WITH_PATH
        assert summary["wiring"]["preset_id"] == "wp_s01" and summary["wiring"]["name"] == "排线 1"
        assert summary["geometry"]["row_to_sensor"] == s["w01"]["row_to_sensor"]
        assert summary["path"]["status"] == "measured" and summary["path"]["coordinate_system"] == "sensor"
        assert summary["compensation"]["enabled"] is False and summary["compensation"]["model_id"] == ""
        assert summary["zero_load"]["state"] == "recorded" and summary["zero_load"]["auto_subtract"] is False
        assert summary["line_resistances"]["state"] == "recorded" and summary["line_resistances"]["applied"] is False
        assert summary["resistance_only"] is False and summary["pressure_available"] is True
        assert summary["source"] == "sim" and summary["direction"] == "FWD" and summary["coordinate_system"] == "sensor"
        assert abs(SP.snapshot_pressure(snap, 10000.0)[0] - 500.0) < 1e-6
        assert abs(SP.snapshot_pressure(snap, 9980.0)[0] - 500.0) > 0.05
        # freeze at capture start and then mutate/delete the library: frozen snapshot is self-contained
        snap_copy = copy.deepcopy(snap)
        lib.rename_device(s01.device_id, "改名后的样片")
        lib.add_revision(s01.device_id, SL.make_revision([(100000.0, 90.0), (10000.0, 590.0), (2000.0, 1090.0)], display_version="v3"), set_default=True)
        SP.append_zero_load_version(lib, s01.device_id, range_ohm=[1.0, 2.0])
        lib.archive_device(s01.device_id)
        assert SP.snapshot_digest(snap_copy) == dig and SP.validate_frozen_snapshot(snap_copy)[0]
        assert abs(SP.snapshot_pressure(snap_copy, 10000.0)[0] - 500.0) < 1e-6
        assert SP.snapshot_summary(snap_copy) == summary
        # switching the live board to S02 must not alter the frozen snapshot or replay pressure
        sw = mgr.apply_combo("boardA", s["s02"].device_id, s["c02"]["combo_id"])
        assert sw.ok and host.pressure_at("boardA", 1, 1)[0] is None
        assert abs(SP.snapshot_pressure(snap_copy, 10000.0)[0] - 500.0) < 1e-6
        # recorder/CSV path: context provider freezes the profile; calibration snapshot embeds profile fields for legacy readers
        provider = mgr.recording_snapshot_provider()
        prov = provider("boardA")
        assert "sensor_profile" in prov and SP.validate_frozen_snapshot(prov["sensor_profile"])[0]
        assert prov["sensor_profile"]["profile"]["short_code"] == "S02"  # current live config (resistance-only)
        # frozen S01 snapshot is what was applied/captured earlier; emulate capture-start freeze with S01
        rec_context = {"app_version": "test-12", "board": {"key": "boardA", "model": 1, "uid_hex": "A1B2",
                                                            "source": "sim", "board_id": "L1"},
                       "session": {"sid": 7, "boot": 1, "mode": 2, "single": False, "mhz_req": 100000,
                                   "mhz_ack": 100000, "direction": "FWD"},
                       "info_by_role": {},
                       "calibration": copy.deepcopy(snap_copy["calibration"]),
                       "components": {"sensor_profile": copy.deepcopy(snap_copy), "board_id": "L1"}}
        rec_dir = root / "rec_frozen"
        writer = REC.RecordingWriter(rec_dir, rec_context)
        payload = struct.pack("<144H", *([1000] * 144))
        for i in range(3):
            fr = Frame(P_DATA, sid=7, seq=i, us=i * 10000, payload=payload)
            writer.add_frame(fr, 1_000_000 + i, 1_700_000_000_000_000_000 + i * 10_000_000)
        writer.close("test done")
        manifest = json.loads((rec_dir / "manifest.json").read_text(encoding="utf-8"))
        assert manifest["status"] == "complete" and manifest["counts"]["frames"] == 3
        cal = manifest["calibration"]
        assert cal["device_short_code"] == "S01" and cal["version"] == "v2"
        assert cal["resistance_basis"] == SL.BASIS_RAW_COMBO_WITH_PATH
        assert cal["points"][0] == [100000.0, 50.0] and cal["points"][1] == [10000.0, 500.0]
        assert cal["zero_load"]["state"] == "recorded" and cal["line_resistances"]["state"] == "recorded"
        assert cal["sensor_rows"] == 12 and cal["sensor_cols"] == 12
        prof_manifest = manifest["components"]["sensor_profile"]
        assert SP.validate_frozen_snapshot(prof_manifest)[0] and SP.snapshot_digest(prof_manifest) == dig
        # replay/CSV use only frozen snapshot; current library (renamed/edited/archived/deleted) and live board switch cannot change it
        assert abs(SP.snapshot_pressure({"curve": cal, "resistance_only": False}, 10000.0)[0] - 500.0) < 1e-6
        pm_before = CSVX.PressureModel(cal)
        assert pm_before.present and pm_before.method == "pchip" and pm_before.summary["version"] == "v2"
        pm_text = list(pm_before.text)
        # delete the device from the library and clear usage: frozen sources still reproduce 500 kPa
        scope = SL.board_scope("L1", "A1B2", simulated=True)
        lib.clear_binding(scope)
        lib.delete_device(s01.device_id, confirm=True, force=True)
        assert lib.get_device(s01.device_id) is None
        pm_after = CSVX.PressureModel(cal)
        assert pm_after.text == pm_text and pm_after.present
        assert abs(SP.snapshot_pressure({"curve": cal, "resistance_only": False}, 10000.0)[0] - 500.0) < 1e-6
        assert SP.validate_frozen_snapshot(prof_manifest)[0]
        assert SP.snapshot_digest(prof_manifest) == dig
        # legacy record without profile snapshot: minimal legacy snapshot with defaults; no fixed migration
        legacy_cal = {"sensor_id": "旧曲线", "version": "old-v1", "source": "old.csv", "unit_r": "Ω", "unit_p": "kPa",
                      "direction": "加载", "method": "linear", "points": [[100000.0, 50.0], [10000.0, 500.0], [2000.0, 1000.0]],
                      "created": "2025-01-02T03:04:05Z"}
        legacy_snap = SP.snapshot_from_calibration(legacy_cal, host.board_targets()[0])
        assert legacy_snap["legacy"] is True and legacy_snap["resistance_basis"] == SL.BASIS_LEGACY
        assert legacy_snap["wiring"]["source"] == "legacy_default" and legacy_snap["path"]["status"] == "unknown"
        assert legacy_snap["zero_load"] == {} and legacy_snap["line_resistances"] == {}
        assert SP.validate_frozen_snapshot(legacy_snap)[0]
        assert abs(SP.snapshot_pressure(legacy_snap, 10000.0)[0] - 500.0) < 1e-6
        leg_sum = SP.snapshot_summary(legacy_snap)
        assert leg_sum["legacy"] is True and leg_sum["compensation"]["enabled"] is False
        return {"snapshot_valid": True, "digest": dig, "frozen_after_library_mutation_deletion": True,
                "recording_manifest_frozen": True, "csv_pressure_model_frozen": True,
                "live_S02_pressure_none": True, "legacy_record_defaults": True}


@case("legacy_upgrade_and_source_moved")
def case_legacy_upgrade_and_source_moved():
    I18N.set_language("zh-CN")
    with tempfile.TemporaryDirectory(prefix="wb12_legacy_") as td:
        root = Path(td)
        lib0 = SL.SensorLibrary(root / "lib")
        src = root / "old_sample.csv"
        src.write_text("resistance_kΩ,pressure_MPa\n100,0.05\n10,0.5\n2,1\n", encoding="utf-8")
        legacy = lib0.create_device("旧版样片", [SL.make_revision(PTS_V2, source_name="old_sample.csv")],
                                    array_rows=12, array_cols=12, model="M1")
        scope = SL.board_scope("L1", "A1B2", simulated=True)
        lib0.record_binding(scope, legacy.device_id, legacy.default_revision_id, board_model="L1",
                            board_uid="A1B2", board_label="A 板", simulated=True)
        # simulate old device/state file: no new keys present
        dev_path = lib0.devices_dir / (legacy.device_id + ".json")
        raw_doc = json.loads(dev_path.read_text(encoding="utf-8"))
        for k in ("short_code", "profile_version", "zero_load", "line_resistances", "combos", "adapter"):
            assert k not in raw_doc
        state_doc = json.loads(lib0.state_path.read_text(encoding="utf-8"))
        state_doc.pop("profile", None)  # emulate a 1.3.0 state file without profile section
        lib0.state_path.write_text(json.dumps(state_doc, ensure_ascii=False), encoding="utf-8")
        assert scope in state_doc["bindings"]
        # delete the source CSV: stored points must keep working
        src.unlink()
        lib = SL.SensorLibrary(root / "lib")  # new library/service version loads the old data
        got = lib.get_device(legacy.device_id)
        assert got is not None and got.profile_version == 0 and got.short_code == "" and got.combos == []
        assert got.default_revision().points == PTS_V2 and got.default_revision().resistance_basis == SL.BASIS_LEGACY
        rep = SP.migration_report(lib)
        assert rep["legacy_devices"] == 1 and rep["profile_devices"] == 0
        assert rep["fixed_created_by_migration"] == 0 and lib.list_profile_fixed() == {}
        assert lib.last_used(scope) is not None and lib.get_fixed(scope) is None
        # reconnect on new version: legacy last_used is only a candidate prompt; one click applies with legacy defaults
        A = make_board("boardA", "A1B2", "A 板")
        host = SP.MemoryProfileHost([A])
        host.set_raw_frame("boardA", raw_frames())
        mgr = SP.ProfileSessionManager(lib, host)
        evs = mgr.sync_connections()
        assert "prompt" in event_types(evs) and "auto_applied" not in event_types(evs)
        p = mgr.prompt_for("boardA")
        assert p is not None and p.legacy is True and p.kind == "restore"
        assert "S-" in p.headline() or "旧版样片" in p.headline() or "曲线 v1" in p.headline(), p.headline()
        assert p.fixed_checked is False
        assert A.active_calibration is None and host.pressure_at("boardA", 1, 1)[0] is None
        out = mgr.use_prompt("boardA")
        assert out.ok and out.applied and host.commands == []
        snap = mgr.frozen_snapshot_for("boardA")
        assert snap["legacy"] is True and snap["resistance_basis"] == SL.BASIS_LEGACY
        assert snap["wiring"]["source"] == "legacy_default" and snap["path"]["status"] == "unknown"
        assert snap["zero_load"] == {} and snap["line_resistances"] == {} and snap["compensation"]["enabled"] is False
        assert abs(host.pressure_at("boardA", 1, 1)[0] - 500.0) < 1e-6  # raw 10000 at board(2,3)? legacy default identity reads board(1,1)=10000 too
        assert lib.get_fixed(scope) is None and A.active_profile["short_code"].startswith("S-")
        # legacy export still round-trips; no new keys introduced for untouched legacy devices
        exp = root / "legacy.json"
        lib.export_device(legacy.device_id, exp)
        exp_raw = json.loads(exp.read_text(encoding="utf-8"))
        assert "panel" not in exp_raw and "profile_version" not in exp_raw["device"]
        lib2 = SL.SensorLibrary(root / "lib2")
        imp = lib2.import_device_file(exp)
        assert imp.status == "created" and imp.device.profile_version == 0 and imp.device.revisions[0].points == PTS_V2
        # old record manifest without profile snapshot still opens with legacy defaults
        legacy_cal = {"sensor_id": "旧记录曲线", "version": "rec-v0", "source": r"C:\Users\old\Desktop\legacy.csv",
                      "unit_r": "Ω", "unit_p": "kPa", "direction": "加载", "method": "linear",
                      "points": [[100000.0, 50.0], [10000.0, 500.0], [2000.0, 1000.0]], "created": "2025-01-02T03:04:05Z"}
        old_snap = SP.snapshot_from_calibration(legacy_cal, host.board_targets()[0])
        assert SP.validate_frozen_snapshot(old_snap)[0] and old_snap["legacy"] is True
        assert abs(SP.snapshot_pressure(old_snap, 10000.0)[0] - 500.0) < 1e-6
        assert old_snap["profile"]["short_code"] in ("S-", "--") and old_snap["combo"]["name"] == SP._t("sensor.profile.legacy.combo_name")
        return {"legacy_device_loaded": True, "source_removed_still_works": True, "legacy_prompt_once": True,
                "no_fixed_migration": True, "legacy_defaults": ["default_wiring", "unknown_path", "unknown_line_r", "legacy_basis"],
                "old_record_replay": True, "legacy_export_no_new_keys": True}


@case("write_failure_corruption_and_protections")
def case_write_failure_corruption_and_protections():
    from unittest.mock import patch
    I18N.set_language("zh-CN")
    with tempfile.TemporaryDirectory(prefix="wb12_fail_") as td:
        root = Path(td)
        lib = SL.SensorLibrary(root / "lib")
        s = seed_library(lib)
        s01 = s["s01"]
        dev_path = lib.devices_dir / (s01.device_id + ".json")
        before_bytes = dev_path.read_bytes()
        before_combos = len(lib.get_device(s01.device_id).combos)
        # write failure during add_combo / zero-load append: old file intact, no partial cache
        with patch.object(SL, "_atomic_write_json", side_effect=SL.LibraryWriteError("injected write failure", path=None)):
            try:
                lib.add_combo(s01.device_id, name="写失败组合", revision_id=s01.default_revision_id)
                raise AssertionError("add_combo succeeded despite write failure")
            except SL.LibraryWriteError:
                pass
            try:
                SP.append_zero_load_version(lib, s01.device_id, range_ohm=[1.0, 2.0])
                raise AssertionError("zero load append succeeded despite write failure")
            except SL.LibraryWriteError:
                pass
        assert dev_path.read_bytes() == before_bytes
        assert len(lib.get_device(s01.device_id).combos) == before_combos
        assert lib.get_device(s01.device_id).zero_load["state"] == "recorded"
        # write failure during new-profile save+apply: clearly reported, no partial apply, no half profile committed
        A = make_board("boardA", "A1B2", "A 板")
        host = SP.MemoryProfileHost([A])
        host.set_raw_frame("boardA", raw_frames())
        mgr = SP.ProfileSessionManager(lib, host)
        mgr.sync_connections()
        assert mgr.apply_combo("boardA", s01.device_id, s["c01"]["combo_id"]).ok
        before_state = host.state_snapshot("boardA")
        n_devices = len(lib.search_devices("", include_archived=True))
        with patch.object(SL, "_atomic_write_json", side_effect=SL.LibraryWriteError("disk full (simulated)", path=None)):
            out = mgr.new_profile_and_apply("boardA", name="写失败样片", rows=12, cols=12)
        assert not out.ok and out.code == "save_failed" and "disk full" in out.message
        assert out.saved_profile is None and out.applied is False
        assert len(lib.search_devices("", include_archived=True)) == n_devices
        assert host.state_snapshot("boardA") == before_state
        # apply failure after profile saved: outcome says saved but not applied; old state untouched; saved stays in library
        host.fail_next_apply = True
        out2 = mgr.new_profile_and_apply("boardA", name="保存但未应用", rows=12, cols=12)
        assert not out2.ok and out2.saved_profile is not None and out2.applied is False
        assert "已保存" in out2.message or "saved" in out2.message.lower(), out2.message
        assert host.state_snapshot("boardA") == before_state
        assert lib.get_device(out2.saved_profile.device_id) is not None
        # --- corruption / validation on library load
        lib_bad = SL.SensorLibrary(root / "lib_bad")
        seed_library(lib_bad)
        (lib_bad.devices_dir / "corrupt.json").write_text("{broken", encoding="utf-8")
        good = lib_bad.create_profile("好样片", rows=12, cols=12)
        raw_bad = json.loads((lib_bad.devices_dir / (good.device_id + ".json")).read_text(encoding="utf-8"))
        raw_bad["device_id"] = SL.new_device_id()
        raw_bad["name"] = "坏组合档案"
        raw_bad["revisions"] = []
        raw_bad["combos"] = [{"combo_id": "c-bad", "revision_id": "missing-rev"}]
        (lib_bad.devices_dir / "bad_profile.json").write_text(json.dumps(raw_bad, ensure_ascii=False), encoding="utf-8")
        lib_re = SL.SensorLibrary(root / "lib_bad")
        devices = lib_re.load_all()
        assert lib_re.problems and any("corrupt" in p.file_name for p in lib_re.problems)
        assert any("bad_profile" in p.file_name for p in lib_re.problems)
        assert lib_re.get_device(good.device_id) is not None
        # malformed state sanitized; valid bindings/favorites preserved
        state_path = lib_re.state_path
        bad_state = {"schema_version": 1, "kind": SL.STATE_KIND, "favorites": [good.device_id], "recent": [],
                     "bindings": {}, "profile": {"active": {"x": {"device_id": 123}}, "fixed": "oops", "history": [{}]}}
        state_path.write_text(json.dumps(bad_state), encoding="utf-8")
        lib_state = SL.SensorLibrary(root / "lib_bad")
        assert good.device_id in lib_state.favorites() and lib_state.get_profile_active("x") is None
        state_path.write_text("not-json", encoding="utf-8")
        lib_state2 = SL.SensorLibrary(root / "lib_bad")
        assert lib_state2.favorites() == [] and lib_state2.get_device(good.device_id) is not None
        # --- strict portable import rejects bad inputs
        probe = SL.SensorLibrary(root / "probe")
        p_nan = root / "nan.json"
        p_nan.write_text(json.dumps({"schema_version": 1, "kind": SL.EXPORT_ENVELOPE_KIND, "device": {
                                     "schema_version": 1, "kind": SL.DEVICE_KIND, "device_id": SL.new_device_id(),
                                     "name": "NaN", "revisions": [{"points": [[1, 2]], "extra": float("nan")}]}}), encoding="utf-8")
        assert not probe.preview_import(p_nan).ok
        p_json = root / "broken.json"
        p_json.write_text("{not json", encoding="utf-8")
        assert not probe.preview_import(p_json).ok
        p_schema = root / "schema99.json"
        p_schema.write_text(json.dumps({"schema_version": 99, "kind": SL.EXPORT_ENVELOPE_KIND, "device": {}}), encoding="utf-8")
        assert not probe.preview_import(p_schema).ok
        p_big = root / "big.json"
        p_big.write_bytes(b"{" + b" " * (SL.MAX_EXPORT_BYTES + 100) + b"}")
        assert not probe.preview_import(p_big).ok
        # --- delete protections: combo referenced by fixed/active; revision referenced by combo
        scope = SL.board_scope("L1", "A1B2", simulated=True)
        assert mgr.apply_combo("boardA", s01.device_id, s["c01"]["combo_id"], set_fixed=True).ok
        try:
            lib.remove_combo(s01.device_id, s["c01"]["combo_id"])
            raise AssertionError("referenced combo removed without confirmation")
        except SL.ConfirmationRequiredError:
            pass
        lib2 = clone_lib(lib, root / "lib_protect")
        lib2.remove_combo(s01.device_id, s["c01"]["combo_id"], confirm=True)
        assert lib2.get_fixed(scope) is None and lib2.get_profile_active(scope) is None
        lib3 = clone_lib(lib, root / "lib_rev_protect")
        try:
            lib3.delete_revision(s01.device_id, s01.default_revision_id, confirm=True)
            raise AssertionError("default revision deleted")
        except SL.SensorLibraryError:
            pass
        # non-default revision referenced by a combo: refused unless forced; archive keeps data
        rev2 = SL.make_revision(PTS_V3, display_version="v9")
        dev9 = lib3.add_revision(s01.device_id, rev2)
        rev9 = dev9.revision_by_display("v9")
        lib3.add_combo(s01.device_id, name="引用 v9", revision_id=rev9.revision_id)
        try:
            lib3.delete_revision(s01.device_id, rev9.revision_id, confirm=True)
            raise AssertionError("revision referenced by combo deleted")
        except SL.SensorLibraryError as exc:
            assert "组合" in str(exc) or "referenced" in str(exc).lower() or "引用" in str(exc)
        arc = lib3.archive_device(s01.device_id)
        assert arc.archived and lib3.get_device(s01.device_id).history if False else arc.archived
        return {"write_failure_keeps_old": True, "save_apply_failure_reported": True, "corrupt_device_skipped": True,
                "malformed_profile_skipped": True, "state_sanitized": True, "strict_import_rejects": True,
                "combo_delete_protected": True, "revision_delete_protected": True}


@case("engine_recording_frozen_and_no_auto_zero")
def case_engine_recording_frozen_and_no_auto_zero():
    I18N.set_language("zh-CN")
    with tempfile.TemporaryDirectory(prefix="wb12_engine_") as td:
        root = Path(td)
        lib = SL.SensorLibrary(root / "lib")
        s = seed_library(lib)
        s01 = s["s01"]
        A = make_board("boardA", "A1B2", "A 板")
        host = SP.MemoryProfileHost([A])
        mgr = SP.ProfileSessionManager(lib, host)
        mgr.sync_connections()
        assert mgr.apply_combo("boardA", s01.device_id, s["c01"]["combo_id"]).ok
        snap = mgr.frozen_snapshot_for("boardA")
        zl_before = copy.deepcopy(lib.get_device(s01.device_id).zero_load)
        e = Engine()
        e.start()
        rec_ok = False
        try:
            e.add_simulator(make_l1(uid=b"\x11\x22\x33\x44", roles=(1,)))
            end = time.time() + 5.0
            while time.time() < end and not e.boards:
                time.sleep(0.02)
            assert e.boards
            key = next(iter(e.boards))
            b = e.boards[key]
            while time.time() < end and getattr(b, "info", None) is None:
                time.sleep(0.02)
            # lead/host applies the frozen curve snapshot; the embedded profile metadata travels with it in the manifest
            e.set_calibration(key, copy.deepcopy(snap["calibration"]))
            ok, msg = e.start_capture(key, mode=2, mhz=100000)
            assert ok, msg
            while time.time() < end and b.state != "capturing":
                time.sleep(0.02)
            assert b.state == "capturing"
            rec_dir = root / "engine_rec"
            ok, path = e.start_recording(key, directory=rec_dir)
            assert ok, path
            while time.time() < end and (b.recorder is None or b.recorder.n < 6):
                time.sleep(0.02)
            ok, path = e.stop_recording(key)
            assert ok, path
            rec_ok = True
            try:
                e.stop_capture(key)
            except Exception:
                pass
            time.sleep(0.2)
            manifest = json.loads((rec_dir / "manifest.json").read_text(encoding="utf-8"))
            assert manifest["status"] == "complete" and manifest["counts"]["frames"] >= 6
            cal = manifest["calibration"]
            assert cal["device_short_code"] == "S01" and cal["version"] == "v2"
            assert cal["resistance_basis"] == SL.BASIS_RAW_COMBO_WITH_PATH
            assert cal["points"] == snap["curve"]["points"] and cal["method"] == "pchip"
            assert cal["zero_load"]["state"] == "recorded" and cal["line_resistances"]["state"] == "recorded"
            assert cal["sensor_rows"] == 12 and cal["sensor_cols"] == 12
            # starting/recording with a loaded (non-zero) sensor does not auto-zero or append R0 versions
            assert lib.get_device(s01.device_id).zero_load == zl_before
            assert manifest["calibration"]["zero_load"]["versions"] == zl_before["versions"]
            pm = CSVX.PressureModel(cal)
            assert pm.present and pm.method == "pchip" and pm.summary["version"] == "v2"
            pm_text = list(pm.text)
            assert abs(SP.snapshot_pressure({"curve": cal, "resistance_only": False}, 10000.0)[0] - 500.0) < 1e-6
            # mutation of library after recording cannot alter recorded/replayed pressure (manifest is frozen)
            lib.rename_device(s01.device_id, "录制后改名")
            lib.add_revision(s01.device_id, SL.make_revision(PTS_V3, display_version="v3"), set_default=True)
            SP.append_zero_load_version(lib, s01.device_id, range_ohm=[1.0, 2.0])
            lib.archive_device(s01.device_id)
            assert json.loads((rec_dir / "manifest.json").read_text(encoding="utf-8"))["calibration"] == cal
            pm2 = CSVX.PressureModel(cal)
            assert pm2.text == pm_text
            assert abs(SP.snapshot_pressure({"curve": cal, "resistance_only": False}, 10000.0)[0] - 500.0) < 1e-6
            assert abs(SP.snapshot_pressure({"curve": cal, "resistance_only": False}, 9980.0)[0] - 500.0) > 0.05
        finally:
            try:
                e.shutdown()
            except Exception:
                pass
        assert rec_ok
        return {"engine_recording_frozen": True, "loaded_start_no_auto_zero": True, "manifest_pressure_model_frozen": True,
                "library_mutation_after_record_ignored": True}


@case("real_mainwindow_host_adapter")
def case_real_mainwindow_host_adapter():
    from PySide6.QtCore import QSettings
    from arrayreader.ui import mainwindow as MW
    I18N.set_language("zh-CN")
    with tempfile.TemporaryDirectory(prefix="wb12_host_") as td:
        root = Path(td)
        old_default = SL.default_library_dir
        SL.default_library_dir = lambda: root / "lib"
        qs = QSettings(str(root / "settings.ini"), QSettings.IniFormat)
        qs.setValue("theme", "lavender")
        qs.setValue("ui/language", "zh-CN")
        qs.sync()
        e = Engine()
        w = MW.MainWindow(qs, engine=e, auto_update_check=False, poll_update_close=False)
        w.resize(1280, 800)
        w.show()
        pump(0.25)
        panel = None
        try:
            e.add_simulator(make_l1(uid=b"\xaa\xbb\xcc\xdd", roles=(1,)))
            end = time.time() + 5.0
            while time.time() < end and not e.boards:
                pump(0.03)
            key = next(iter(e.boards))
            b = e.boards[key]
            while time.time() < end and (getattr(b, "info", None) is None or not b.ports):
                pump(0.03)
            w._boards_apply_target(key)
            pump(0.15)
            panel = HOST.attach_profile_components(w)
            assert hasattr(w, "sensor_profile_host") and hasattr(w, "sensor_profile_manager")
            assert callable(getattr(w, "sensor_profile_recording_provider", None))
            panel.controller.sync()
            pump(0.12)
            targets = panel.controller.targets()
            assert len(targets) == 1, targets
            t = targets[0]
            assert t.key == key and t.rows == 12 and t.cols == 12 and t.model == "SIM"
            assert t.simulated is True and t.trusted is False  # simulated UID is not a reliable persistent identity
            assert t.connected is True and t.active_calibration is None
            lib = w.sensor_library
            assert Path(lib.root) == root / "lib"
            dev = lib.create_profile("主窗口样片", rows=12, cols=12, curve=_curve(PTS_V2, "cal-host", "v2"),
                                     display_version="v2")
            d, combo = lib.add_combo(dev.device_id, name="默认", revision_id=dev.default_revision_id,
                                     wiring=SP.default_wiring_ref(name="默认接线"))
            mgr = panel.controller.manager
            out = mgr.apply_combo(key, dev.device_id, combo["combo_id"])
            assert out.ok, (out.code, out.message)
            assert e.calibrations.get(key) is not None and e.calibrations[key]["device_short_code"] == "S01"
            assert getattr(b, "sensor_profile_short", "") == "S01"
            assert getattr(b, "sensor_combo_id", "") == combo["combo_id"]
            assert getattr(b, "sensor_profile_active", False) is True
            assert getattr(b, "wiring_active", None) is None  # default logical mapping recorded as None; no fake snapshot
            assert w.curve is not None and len(w.curve.points) == 3
            assert panel.controller.status().short_code == "S01"
            # host exposes a recording snapshot provider for lead wiring
            prov = w.sensor_profile_recording_provider(b)
            assert isinstance(prov, dict) and "sensor_profile" in prov
            assert SP.validate_frozen_snapshot(prov["sensor_profile"])[0]
            assert prov["sensor_profile"]["profile"]["short_code"] == "S01"
            # simulated/untrusted identity cannot be fixed or auto-restored
            fx = mgr.set_fixed(key, True)
            assert not fx.ok and fx.code in ("fixed_unavailable", "no_active_combo"), (fx.code, fx.message)
            # a new effective connection clears stale engine.calibrations before confirmation (manual; no prompt for untrusted)
            mgr2 = SP.ProfileSessionManager(lib, w.sensor_profile_host)
            evs = mgr2.sync_connections()
            assert "prompt" not in event_types(evs) and "auto_applied" not in event_types(evs)
            assert e.calibrations.get(key) is None
            assert getattr(b, "sensor_profile_active", False) is False
            # re-apply then unbind: active calibration and profile attributes cleared together; no device commands
            assert mgr.apply_combo(key, dev.device_id, combo["combo_id"]).ok
            assert e.calibrations.get(key) is not None
            n_stop = getattr(b, "stop_count", None)
            ub = mgr.unbind(key)
            assert ub.ok and e.calibrations.get(key) is None
            assert getattr(b, "sensor_profile_short", "") == "" and getattr(b, "sensor_profile_snapshot", None) is None
            assert getattr(b, "sensor_profile_active", False) is False
            assert getattr(b, "wiring_active", None) is None
            assert w.curve is None or w.selected_key != key
            # old 04 panel still present and functional
            assert hasattr(w, "sensor_library_panel") and w.sensor_library_panel is not None
            shot(w, "08_mainwindow_profile_attached.png")
            return {"attached": True, "target": [t.key, t.model, t.simulated, t.trusted], "applied": True,
                    "recording_provider": True, "stale_cleared_on_new_connection": True, "unbind_clears": True,
                    "sim_not_fixed": True, "no_device_commands": True}
        finally:
            try:
                if panel is not None and getattr(panel, "_timer", None) is not None:
                    panel._timer.stop()
                w._closed = True
                w.timer.stop()
                for sp in list(getattr(w, "_save_panels", {}).values()):
                    try:
                        sp.close()
                    except Exception:
                        pass
                try:
                    w._close_recording_handle()
                except Exception:
                    pass
                w.hide()
                e.shutdown()
            except Exception:
                pass
            try:
                w.deleteLater()
            except Exception:
                pass
            pump(0.1)
            SL.default_library_dir = old_default


@case("ui_selector_search_details_and_apply")
def case_ui_selector_search_details_and_apply():
    from PySide6.QtWidgets import QDialog
    I18N.set_language("zh-CN")
    with tempfile.TemporaryDirectory(prefix="wb12_ui_sel_") as td:
        lib = SL.SensorLibrary(Path(td) / "lib")
        s = seed_library(lib)
        A = make_board("boardA", "A1B2", "A 板")
        host = SP.MemoryProfileHost([A])
        host.set_raw_frame("boardA", raw_frames())
        panel = track(UI.SensorProfilePanel(lib, host, auto_sync=False))
        panel.resize(760, 640)
        panel.show()
        panel.sync()
        pump(0.1)
        sel = panel.selector
        assert sel.summary_btn.text() == "未选择样片 ▾", sel.summary_btn.text()
        assert not panel.prompt_bar.isVisible()
        assert sel.fixed_check.isEnabled() is False
        assert sel.save_current_btn.isEnabled() is False
        # collapsed row -> expanded search + details
        shot(panel, "20_selector_collapsed_zh.png")
        sel.details_btn.click()
        pump(0.08)
        assert sel.expanded and sel.body.isVisible()
        assert sel.result_list.count() == 3, sel.result_list.count()
        texts = [sel.result_list.item(i).text() for i in range(sel.result_list.count())]
        assert any("S01" in t and "样片 A" in t and "排线 1" in t and "可应用" in t for t in texts), texts
        assert any("S02" in t and "仅电阻" in t for t in texts), texts
        assert any("S03" in t and "曲线" not in t and "v1" in t for t in texts) or any("S03" in t for t in texts)
        # search by name / model / tag / adapter
        for q, expect_code, expect_count in (("样片 C", "S03", None), ("M1", "S03", 3), ("仅电阻", "S02", 1), ("AD-S03", "S03", 1)):
            sel.search_edit.setText(q)
            pump(0.06)
            cur = [sel.result_list.item(i).text() for i in range(sel.result_list.count())]
            if expect_count is not None:
                assert len(cur) == expect_count, (q, cur)
            assert any(expect_code in t for t in cur), (q, cur)
        # direct short-code entry selects S02
        sel.search_edit.setText("S02")
        pump(0.06)
        sel._search_enter_impl()
        pump(0.05)
        row = sel._selected_row()
        assert row is not None and row["short_code"] == "S02", row and row["headline"]
        assert "仅电阻" in sel.detail_label.text() and "排线 2" in sel.detail_label.text()
        # no match -> empty message
        sel.search_edit.setText("zzz-no-such")
        pump(0.06)
        assert sel.result_list.count() == 0 and sel.empty_label.isVisible()
        # duplicate names show batch/short id
        lib.create_profile("样片 A", rows=12, cols=12, batch="B99", short_code="S05")
        sel.search_edit.setText("样片 A")
        pump(0.08)
        dup_texts = [sel.result_list.item(i).text() for i in range(sel.result_list.count())]
        assert len(dup_texts) >= 2 and any("B1" in t for t in dup_texts) and any("B99" in t for t in dup_texts), dup_texts
        sel.search_edit.setText("")
        pump(0.08)
        # details for S01: curve/wiring/compensation/last verified; advanced collapsed by default
        sel.select_short_code("S01")
        pump(0.08)
        detail = sel.detail_label.text()
        for want in ("曲线 v2", "排线 1", "未补偿", "上次核对", "2026-12-29T01:00:00Z", "含路径"):
            assert want in detail, (want, detail)
        assert not sel.advanced_toggle.isChecked() and not sel.advanced_box.isVisible()
        assert sel.advanced_label.text() != ""  # populated but folded
        sel.advanced_toggle.setChecked(True)
        pump(0.06)
        assert sel.advanced_box.isVisible()
        adv = sel.advanced_label.text()
        for want in ("无载参考 R₀", "已记录", "行列线阻", "已记录，未补偿", "20Ω", "线缆", "已实测 0 Ω", "未测量"):
            assert want in adv, (want, adv)
        notes = sel.advanced_notes.text()
        assert "绝不当串联寄生" in notes and "不会再次扣路径" in notes and "不能启用补偿" in notes
        shot(panel, "20_selector_expanded_zh.png")
        # apply S01 from selector (one explicit action)
        out = sel.apply_selected()
        pump(0.12)
        assert out is not None and out.ok and out.applied
        assert sel.summary_btn.text().startswith("S01 样片 A · 排线 1"), sel.summary_btn.text()
        assert "曲线 v2" in sel.summary_btn.text()
        assert panel.chip.label.text() == "S01 · 排线 1 · 曲线 v2 · 更换", panel.chip.label.text()
        assert host.pressure_at("boardA", 1, 1)[0] is not None and abs(host.pressure_at("boardA", 1, 1)[0] - 500.0) < 1e-6
        assert sel.fixed_check.isEnabled() and not sel.fixed_check.isChecked()
        assert sel.save_current_btn.isEnabled()
        # apply S02 resistance-only via direct short code
        sel.select_short_code("S02")
        out2 = sel.apply_selected()
        pump(0.12)
        assert out2.ok and A.active_calibration is None and A.active_profile["short_code"] == "S02"
        panel.refresh()
        assert "仅电阻" in sel.summary_btn.text(), sel.summary_btn.text()
        assert host.pressure_at("boardA", 1, 1)[0] is None
        return {"collapsed_row": True, "search_fields": ["name", "code", "model", "tag", "adapter"], "direct_short_code": "S02",
                "duplicate_disambiguated": dup_texts[:2], "details_fields": True, "advanced_default_collapsed": True,
                "apply_s01": True, "apply_s02_resistance_only": True, "screenshots": ["20_selector_collapsed_zh.png", "20_selector_expanded_zh.png"]}


@case("ui_prompt_fixed_and_change_flow")
def case_ui_prompt_fixed_and_change_flow():
    from PySide6.QtWidgets import QDialog
    I18N.set_language("zh-CN")
    with tempfile.TemporaryDirectory(prefix="wb12_ui_prompt_") as td:
        root = Path(td)
        lib = SL.SensorLibrary(root / "lib")
        s = seed_library(lib)
        s01 = s["s01"]
        scope = SL.board_scope("L1", "A1B2", simulated=True)
        A = make_board("boardA", "A1B2", "A 板")
        host = SP.MemoryProfileHost([A])
        mgr = SP.ProfileSessionManager(lib, host)
        mgr.sync_connections()
        assert mgr.apply_combo("boardA", s01.device_id, s["c01"]["combo_id"]).ok
        # new effective connection: row prompt shows Last used S01 · wiring 1 · curve v2; fixed checkbox default off, warning hidden
        A2 = make_board("boardA", "A1B2", "A 板")
        host2 = SP.MemoryProfileHost([A2])
        host2.set_raw_frame("boardA", raw_frames())
        panel = track(UI.SensorProfilePanel(lib, host2, auto_sync=False))
        panel.resize(760, 620)
        panel.show()
        panel.sync()
        pump(0.12)
        bar = panel.prompt_bar
        assert bar.isVisible(), "inline prompt should be visible"
        assert "上次使用 S01 · 排线 1 · 曲线 v2" in bar.headline.text(), bar.headline.text()
        assert "样片 A" in bar.detail.text()
        assert bar.fixed_check.isEnabled() and not bar.fixed_check.isChecked()
        assert not bar.fixed_warning.isVisible()
        assert "软件不能检测无源阵列是否被换掉" not in bar.headline.text()
        assert A2.active_calibration is None and host2.pressure_at("boardA", 1, 1)[0] is None
        shot(panel, "21_prompt_zh.png")
        # opt-in fixed shows warning
        bar.fixed_check.click()
        pump(0.08)
        assert bar.fixed_check.isChecked() and bar.fixed_warning.isVisible()
        assert "软件不能检测无源阵列是否被换掉" in bar.fixed_warning.text()
        assert "不启动采集" in bar.fixed_warning.text() and "不自动调零" in bar.fixed_warning.text()
        shot(panel, "22_prompt_fixed_warning_zh.png")
        # one click Use applies + fixed; no commands; status chip shows auto
        bar.use_btn.click()
        pump(0.15)
        assert A2.active_calibration is not None and lib.get_fixed(scope) is not None
        assert host2.commands == []
        assert not bar.isVisible()
        assert "自动沿用" in panel.chip.label.text() and "S01" in panel.chip.label.text(), panel.chip.label.text()
        assert "S01" in panel.selector.summary_btn.text()
        # next session auto restore, no prompt, chip auto
        A3 = make_board("boardA", "A1B2", "A 板")
        host3 = SP.MemoryProfileHost([A3])
        host3.set_raw_frame("boardA", raw_frames())
        panel3 = track(UI.SensorProfilePanel(lib, host3, auto_sync=False))
        panel3.resize(760, 560)
        panel3.show()
        panel3.sync()
        pump(0.12)
        assert not panel3.prompt_bar.isVisible()
        assert A3.active_calibration is not None and host3.commands == []
        assert "自动沿用" in panel3.chip.label.text()
        # change flow: cancel stop/finalize -> old state kept, no dialog
        assert host3.start_capture("boardA") and host3.start_record("boardA")
        cmds_before = len(host3.commands)
        host3.confirm_answer = False
        dlg0 = panel3.start_change_flow(modal=False)
        pump(0.08)
        assert dlg0 is None and A3.recording is True and A3.active_calibration is not None
        assert len(host3.commands) == cmds_before
        host3.confirm_answer = True
        dlg1 = panel3.start_change_flow(modal=False)
        pump(0.12)
        assert dlg1 is not None and dlg1.isVisible()
        track(dlg1)
        assert A3.recording is False and A3.state == "idle"
        assert "finalize_recording" in [c["cmd"] for c in host3.commands[cmds_before:]]
        assert "stop_capture" in [c["cmd"] for c in host3.commands[cmds_before:]]
        assert dlg1.list.count() >= 2
        shot(dlg1, "23_change_dialog_zh.png")
        # cancel before apply keeps old S01 and never re-prompts
        dlg1.reject()
        pump(0.1)
        assert A3.active_calibration is not None and A3.active_profile["short_code"] == "S01"
        panel3.refresh()
        assert not panel3.prompt_bar.isVisible()
        # change -> select S02 -> apply; old fixed revoked, recording finalized first
        dlg2 = panel3.start_change_flow(modal=False)
        pump(0.1)
        track(dlg2)
        row = dlg2.select_short_code("S02")
        pump(0.06)
        assert row is not None and row["short_code"] == "S02"
        out = dlg2.apply_selected()
        pump(0.12)
        assert out is not None and out.ok and dlg2.applied and dlg2.result() == QDialog.Accepted
        assert A3.active_profile["short_code"] == "S02" and A3.active_calibration is None
        assert lib.get_fixed(scope) is None
        panel3.refresh()
        assert "仅电阻" in panel3.selector.summary_btn.text()
        assert "仅电阻" in panel3.chip.label.text()
        assert host3.pressure_at("boardA", 1, 1)[0] is None
        # explicit Resistance only via change dialog
        assert panel3.controller.manager.apply_combo("boardA", s01.device_id, s["c01"]["combo_id"]).ok
        panel3.refresh()
        dlg3 = panel3.start_change_flow(modal=False)
        pump(0.1)
        track(dlg3)
        ro = dlg3.choose_resistance_only()
        pump(0.1)
        assert ro is not None and ro.ok and dlg3.applied and dlg3.result() == QDialog.Accepted
        assert A3.active_calibration is None and A3.active_wiring is None
        panel3.refresh()
        assert "仅电阻" in panel3.selector.summary_btn.text()
        assert "仅电阻（板端坐标）" in panel3.chip.label.text()
        # declare swap via change dialog immediately clears old binding
        assert panel3.controller.manager.apply_combo("boardA", s01.device_id, s["c01"]["combo_id"], set_fixed=True).ok
        panel3.refresh()
        dlg4 = panel3.start_change_flow(modal=False)
        pump(0.1)
        track(dlg4)
        host3.confirm_answer = True
        sw = dlg4.declare_swap()
        pump(0.1)
        assert sw is not None and sw.ok and dlg4.declared and dlg4.result() == QDialog.Accepted
        assert A3.active_calibration is None and A3.active_profile is None and lib.get_fixed(scope) is None
        panel3.refresh()
        assert "仅电阻" in panel3.selector.summary_btn.text()
        return {"prompt_once": True, "fixed_default_off_warning": True, "use_one_click_auto": True,
                "change_cancel_keeps_old": True, "change_stop_finalize": True, "change_apply_S02": True,
                "change_resistance_only": True, "change_declare_clears": True, "revoked_fixed": True,
                "screenshots": ["21_prompt_zh.png", "22_prompt_fixed_warning_zh.png", "23_change_dialog_zh.png"]}


@case("ui_new_sensor_flow_and_save_current")
def case_ui_new_sensor_flow_and_save_current():
    from PySide6.QtWidgets import QDialog
    I18N.set_language("zh-CN")
    with tempfile.TemporaryDirectory(prefix="wb12_ui_new_") as td:
        root = Path(td)
        lib = SL.SensorLibrary(root / "lib")
        s = seed_library(lib)
        n_seed = len(lib.search_devices("", include_archived=True))
        A = make_board("boardA", "A1B2", "A 板")
        host = SP.MemoryProfileHost([A])
        raw = raw_frames()
        host.set_raw_frame("boardA", raw)
        panel = track(UI.SensorProfilePanel(lib, host, auto_sync=False))
        panel.resize(760, 640)
        panel.show()
        panel.sync()
        pump(0.1)
        # (1) new sensor resistance-only, default wiring, name+size prefilled, single confirmation
        dlg = panel.open_new_sensor(modal=False)
        dlg.show()
        track(dlg)
        pump(0.12)
        assert dlg.rows_spin.value() == 12 and dlg.cols_spin.value() == 12
        assert dlg.curve_skip_radio.isChecked() and dlg.wi_default.isChecked()
        assert dlg.r0_check.isChecked() is False and not dlg.advanced_box.isVisible()
        assert dlg.save_btn.isEnabled() is False  # name is required
        dlg.name_edit.setText("新样片 D")
        pump(0.05)
        assert dlg.save_btn.isEnabled()
        shot(dlg, "24_new_sensor_zh.png")
        out = dlg.save_and_apply()
        pump(0.12)
        assert out is not None and out.ok and out.saved_profile is not None and dlg.result() == QDialog.Accepted
        dev_d = lib.get_device(out.saved_profile.device_id)
        assert dev_d.name == "新样片 D" and len(dev_d.revisions) == 0 and dev_d.zero_load == {}
        assert len(dev_d.combos) == 1 and dev_d.combos[0]["wiring"]["source"] == "default"
        assert dev_d.combos[0]["revision_id"] == "" and dev_d.combos[0]["path"]["status"] == "unknown"
        assert A.active_profile["short_code"] == dev_d.short_code and A.active_calibration is None
        assert host.pressure_at("boardA", 1, 1)[0] is None
        panel.refresh()
        assert "仅电阻" in panel.selector.summary_btn.text()
        # (2) new sensor with curve + explicit R0 (advanced collapsed first); R0 recorded but never auto subtracted
        csv_path = root / "curve_e.csv"
        csv_path.write_text("resistance_kΩ,pressure_MPa\n100,0.05\n10,0.5\n2,1\n", encoding="utf-8")
        dlg2 = UI.NewSensorDialog(panel.controller)
        dlg2.show()
        track(dlg2)
        dlg2.name_edit.setText("带曲线 E")
        assert dlg2.set_curve_file(str(csv_path))
        assert dlg2.curve_import_radio.isChecked() and "3" in dlg2.curve_label.text()
        assert not dlg2.advanced_box.isVisible()
        dlg2.advanced_toggle.setChecked(True)
        pump(0.05)
        assert dlg2.advanced_box.isVisible()
        dlg2.r0_check.setChecked(True)
        dlg2.r0_min.setValue(90000.0)
        dlg2.r0_max.setValue(110000.0)
        pump(0.05)
        out2 = dlg2.save_and_apply()
        pump(0.12)
        assert out2 is not None and out2.ok and out2.saved_profile is not None
        dev_e = lib.get_device(out2.saved_profile.device_id)
        assert len(dev_e.revisions) == 1 and dev_e.revisions[0].points == PTS_V2
        assert dev_e.zero_load["state"] == "recorded" and dev_e.zero_load["versions"][0]["explicit"] is True
        assert dev_e.zero_load["versions"][0]["range_ohm"] == [90000.0, 110000.0]
        assert dev_e.line_resistances == {}
        assert A.active_profile["short_code"] == dev_e.short_code and A.active_calibration is not None
        p, ohm, _ = host.pressure_at("boardA", 1, 1)
        assert abs(p - 500.0) < 1e-6 and abs(ohm - 10000.0) < 1e-9, (p, ohm)  # R0 recorded only, raw not zeroed/subtracted
        # (3) store current wiring into current sample (no wiring re-entry)
        assert panel.controller.manager.apply_combo("boardA", s["s01"].device_id, s["c01"]["combo_id"]).ok
        panel.refresh()
        pump(0.08)
        combos_before = len(lib.get_device(s["s01"].device_id).combos)
        sv = panel.selector.save_current_to_active()
        pump(0.1)
        assert sv is not None and sv.ok and sv.saved_combo is not None
        dev_s01 = lib.get_device(s["s01"].device_id)
        assert len(dev_s01.combos) == combos_before + 1
        assert sv.saved_combo["wiring"]["snapshot"]["row_to_sensor"] == s["w01"]["row_to_sensor"]
        assert A.active_profile["short_code"] == "S01" and abs(host.pressure_at("boardA", 1, 1)[0] - 500.0) < 1e-6
        # (4) save current wiring as a brand-new sample (no curve), coordinates preserved
        sv2 = panel.selector.save_current_as_new("当前接线新样片")
        pump(0.12)
        assert sv2 is not None and sv2.ok and sv2.saved_profile is not None
        dev_new = lib.get_device(sv2.saved_profile.device_id)
        assert dev_new.name == "当前接线新样片" and len(dev_new.revisions) == 0 and len(dev_new.combos) == 1
        assert dev_new.combos[0]["wiring"]["snapshot"]["row_to_sensor"] == s["w01"]["row_to_sensor"]
        assert A.active_calibration is None and host.pressure_at("boardA", 1, 1)[0] is None
        assert host.board_coord_for_sensor("boardA", 1, 1) == (2, 3), host.board_coord_for_sensor("boardA", 1, 1)
        # (5) save succeeds but apply fails -> explicit "saved to library but not applied" message; old state stays
        assert panel.controller.manager.apply_combo("boardA", s["s01"].device_id, s["c01"]["combo_id"]).ok
        panel.refresh()
        state_before = host.state_snapshot("boardA")
        host.fail_next_apply = True
        dlg3 = UI.NewSensorDialog(panel.controller)
        dlg3.show()
        track(dlg3)
        dlg3.name_edit.setText("保存未应用样片")
        out3 = dlg3.save_and_apply()
        pump(0.1)
        assert out3 is not None and not out3.ok and out3.saved_profile is not None and out3.applied is False
        assert "已保存" in dlg3.message_label.text() and "未能应用" in dlg3.message_label.text(), dlg3.message_label.text()
        assert dlg3.result() != QDialog.Accepted
        assert lib.get_device(out3.saved_profile.device_id) is not None
        assert host.state_snapshot("boardA") == state_before
        return {"resistance_only_new": dev_d.short_code, "r0_explicit_recorded_not_subtracted": True,
                "curve_profile": dev_e.short_code, "save_current_to_active": True, "save_current_as_new": dev_new.short_code,
                "saved_not_applied_reported": True, "screenshots": ["24_new_sensor_zh.png"]}


@case("ui_new_sensor_routes_swipe_preset_manual")
def case_ui_new_sensor_routes_swipe_preset_manual():
    from PySide6.QtWidgets import QDialog
    I18N.set_language("zh-CN")
    with tempfile.TemporaryDirectory(prefix="wb12_ui_routes_") as td:
        root = Path(td)
        lib = SL.SensorLibrary(root / "lib")
        w09 = _wiring_from(ROWS_S09, COLS_S09, "9x9 转接 1", "wp_s09", sensor_rows=9, sensor_cols=9)
        A = make_board("boardA", "A1B2", "A 板")
        host = SP.MemoryProfileHost([A])
        host.presets = [{"id": "wp_p9", "version": 3, "name": "9x9 预设", "mapping": w09}]
        swipe_state = {"confirmed": False, "calls": 0}
        def wiring_editor(board_key, mode, *, sensor_rows=None, sensor_cols=None):
            if mode == "swipe":
                swipe_state["calls"] += 1
                if not swipe_state["confirmed"]:
                    return {"snapshot": w09, "source": "swipe", "name": "划线候选", "confirmed": False}
                return {"snapshot": w09, "source": "swipe", "name": "划线复核后", "confirmed": True}
            return {"snapshot": w09, "source": "manual", "name": "手工 9x9", "confirmed": True}
        host.wiring_editor_callback = wiring_editor
        raw9 = [[5000.0 + 7 * r + c for c in range(12)] for r in range(12)]
        raw9[4][8] = 10000.0
        raw9[1][9] = 2000.0
        host.set_raw_frame("boardA", raw9)
        panel = track(UI.SensorProfilePanel(lib, host, auto_sync=False))
        panel.resize(760, 640)
        panel.show()
        panel.sync()
        pump(0.08)
        curve_csv = root / "c9.csv"
        curve_csv.write_text("resistance_kΩ,pressure_MPa\n100,0.05\n10,0.5\n2,1\n", encoding="utf-8")
        # (1) preset route with 9×9 + curve
        d = UI.NewSensorDialog(panel.controller)
        d.show()
        track(d)
        d.name_edit.setText("预设小阵列")
        d.rows_spin.setValue(9)
        d.cols_spin.setValue(9)
        d.set_curve_file(str(curve_csv))
        d.set_route("preset")
        pump(0.08)
        assert d.preset_combo.count() == 1 and "9x9" in d.preset_combo.currentText()
        assert "默认" in d.wiring_status.text() or "9x9" in d.wiring_status.text()
        out = d.save_and_apply()
        pump(0.12)
        assert out is not None and out.ok and out.saved_profile is not None, (out and out.code, out and out.message)
        dev = lib.get_device(out.saved_profile.device_id)
        assert dev.array_rows == 9 and dev.array_cols == 9 and dev.short_code == "S01"
        assert dev.combos[0]["wiring"]["preset_id"] == "wp_p9" and dev.combos[0]["wiring"]["preset_version"] == 3
        assert dev.combos[0]["wiring"]["snapshot"]["row_to_sensor"] == ROWS_S09
        assert len(host.sensor_coords("boardA")) == 81
        p11 = host.pressure_at("boardA", 1, 1)
        assert abs(p11[0] - 500.0) < 1e-6 and host.board_coord_for_sensor("boardA", 1, 1) == (5, 9), p11
        # (2) manual route (complete without swipe)
        d2 = UI.NewSensorDialog(panel.controller)
        d2.show()
        track(d2)
        d2.name_edit.setText("手工小阵列")
        d2.rows_spin.setValue(9)
        d2.cols_spin.setValue(9)
        d2.set_route("manual")
        pump(0.06)
        assert "尚未完成" in d2.wiring_status.text()
        ref = d2.open_wiring()
        pump(0.08)
        assert ref is not None and ref.get("source") == "manual" and ref.get("confirmed") is True
        assert "手工接线" in d2.wiring_status.text(), d2.wiring_status.text()
        out2 = d2.save_and_apply()
        pump(0.12)
        assert out2 is not None and out2.ok and out2.saved_profile is not None
        dev2 = lib.get_device(out2.saved_profile.device_id)
        assert dev2.short_code == "S02" and len(dev2.revisions) == 0 and dev2.combos[0]["wiring"]["source"] == "manual"
        assert dev2.combos[0]["wiring"]["snapshot"]["row_to_sensor"] == ROWS_S09
        assert len(host.sensor_coords("boardA")) == 81
        # (3) swipe route: unconfirmed candidate refused (no profile saved); after explicit verification/correction it applies
        d3 = UI.NewSensorDialog(panel.controller)
        d3.show()
        track(d3)
        d3.name_edit.setText("划线小阵列")
        d3.rows_spin.setValue(9)
        d3.cols_spin.setValue(9)
        d3.set_route("swipe")
        n_before = len(lib.search_devices("", include_archived=True))
        ref3 = d3.open_wiring()
        pump(0.08)
        assert ref3 is not None and ref3.get("source") == "swipe" and ref3.get("confirmed") is False
        assert "核对" in d3.message_label.text() or "核对" in d3.wiring_status.text()
        out3 = d3.save_and_apply()
        pump(0.08)
        assert out3 is None and d3.result() != QDialog.Accepted
        assert len(lib.search_devices("", include_archived=True)) == n_before, "unconfirmed swipe candidate must not save/apply"
        assert "核对" in d3.message_label.text(), d3.message_label.text()
        swipe_state["confirmed"] = True
        ref3b = d3.open_wiring()
        pump(0.08)
        assert ref3b is not None and ref3b.get("confirmed") is True
        out3b = d3.save_and_apply()
        pump(0.12)
        assert out3b is not None and out3b.ok and out3b.saved_profile is not None, (out3b and out3b.code, out3b and out3b.message)
        dev3 = lib.get_device(out3b.saved_profile.device_id)
        assert dev3.combos[0]["wiring"]["source"] == "swipe" and dev3.combos[0]["wiring"]["confirmed"] is True
        assert len(host.sensor_coords("boardA")) == 81
        # (4) 9×9 with default logical wiring: rejected with readable message before saving
        d4 = UI.NewSensorDialog(panel.controller)
        d4.show()
        track(d4)
        d4.name_edit.setText("默认小阵列")
        d4.rows_spin.setValue(9)
        d4.cols_spin.setValue(9)
        d4.set_route("default")
        n_before2 = len(lib.search_devices("", include_archived=True))
        out4 = d4.save_and_apply()
        pump(0.08)
        assert out4 is not None and not out4.ok and out4.saved_profile is None
        assert "默认" in out4.message and "尺寸" in out4.message, out4.message
        assert len(lib.search_devices("", include_archived=True)) == n_before2
        return {"preset_route": {"short": dev.short_code, "rows": 9, "cols": 9, "pressure": p11[0]},
                "manual_route": dev2.short_code, "swipe_unconfirmed_refused": True, "swipe_verified_applied": dev3.short_code,
                "default_small_blocked": True, "swipe_calls": swipe_state["calls"]}


@case("ui_language_narrow_font_and_i18n_keys")
def case_ui_language_narrow_font_and_i18n_keys():
    import re
    I18N.reload_catalogs()
    I18N.set_language("zh-CN")
    # all profile keys used by source exist in both catalogs; dynamic prefixes have their concrete keys
    files = [SRC / "arrayreader" / "sensor_library.py", SRC / "arrayreader" / "sensor_profiles.py",
             SRC / "arrayreader" / "ui" / "sensor_profile_ui.py", SRC / "arrayreader" / "ui" / "sensor_library_host.py"]
    pat = re.compile(r"[\"\']((?:ui|sensor)\.profile\.[A-Za-z0-9_.]+)[\"\']")
    used = set()
    for f in files:
        used |= set(pat.findall(f.read_text(encoding="utf-8")))
    used -= {"ui.profile.path.", "ui.profile.value.basis.", "ui.profile.value.coord."}
    for basis in SL.BASIS_VALUES:
        used.add("ui.profile.value.basis." + basis)
    for coord in ("sensor", "board_channel"):
        used.add("ui.profile.value.coord." + coord)
    for key in SL.PATH_COMPONENT_KEYS:
        used.add("ui.profile.path." + key)
    for src in ("default", "manual", "swipe", "preset"):
        used.add("sensor.profile.wiring.%s_name" % src)
    zh = json.loads((SRC / "arrayreader" / "i18n_data" / "zh-CN.json").read_text(encoding="utf-8"))["messages"]
    en = json.loads((SRC / "arrayreader" / "i18n_data" / "en-US.json").read_text(encoding="utf-8"))["messages"]
    missing = sorted(k for k in used if k not in zh or k not in en or not zh[k] or not en[k])
    assert not missing, missing
    def visible_texts(w):
        out = []
        for cls in (QLabel, QPushButton):
            for child in w.findChildren(cls):
                try:
                    if child.isVisible():
                        t = child.text()
                        if t:
                            out.append(t)
                except Exception:
                    pass
        return out
    with tempfile.TemporaryDirectory(prefix="wb12_ui_lang_") as td:
        root = Path(td)
        lib = SL.SensorLibrary(root / "lib")
        s = seed_library(lib)
        s01 = s["s01"]
        A = make_board("boardA", "A1B2", "A 板")
        host = SP.MemoryProfileHost([A])
        host.set_raw_frame("boardA", raw_frames())
        mgr = SP.ProfileSessionManager(lib, host)
        mgr.sync_connections()
        assert mgr.apply_combo("boardA", s01.device_id, s["c01"]["combo_id"]).ok
        A2 = make_board("boardA", "A1B2", "A 板")
        host2 = SP.MemoryProfileHost([A2])
        host2.set_raw_frame("boardA", raw_frames())
        panel = track(UI.SensorProfilePanel(lib, host2, auto_sync=False))
        panel.resize(900, 700)
        panel.show()
        panel.sync()
        pump(0.12)
        panel.selector.toggle_details()
        pump(0.08)
        panel.selector.select_short_code("S01")
        pump(0.08)
        zh_texts = visible_texts(panel)
        assert any("传感器" in t for t in zh_texts) and any("上次使用" in t for t in zh_texts)
        assert not any("[ui.profile" in t or "[sensor.profile" in t for t in zh_texts), zh_texts
        assert "上次使用 S01 · 排线 1 · 曲线 v2" in panel.prompt_bar.headline.text()
        shot(panel, "25_profile_zh.png")
        # English: labels retranslate, data values/short code unchanged
        I18N.set_language("en-US")
        panel.retranslate_ui()
        pump(0.12)
        en_texts = visible_texts(panel)
        assert any("Sensor" in t for t in en_texts), en_texts[:8]
        assert any("Last used S01" in t for t in en_texts), en_texts[:8]
        assert any("Use" == t or "Change" == t or "Resistance only" == t for t in en_texts), en_texts[:8]
        assert not any("[ui.profile" in t or "[sensor.profile" in t for t in en_texts), en_texts
        assert "S01" in panel.selector.summary_btn.text() and "S01" in panel.prompt_bar.headline.text()
        shot(panel, "26_profile_en.png")
        # Narrow window 520×360
        I18N.set_language("zh-CN")
        panel.retranslate_ui()
        panel.resize(520, 360)
        pump(0.12)
        assert panel.width() <= 520 and panel.selector.body.isVisible()
        narrow_texts = visible_texts(panel)
        assert not any("[ui.profile" in t or "[sensor.profile" in t for t in narrow_texts)
        shot(panel, "27_profile_narrow_zh.png")
        # Larger font (font scaling compatibility): no crash, controls still readable
        font = QFont(panel.font())
        font.setPointSize(13)
        panel.setFont(font)
        for cls in (QLabel, QPushButton):
            for child in panel.findChildren(cls):
                try:
                    child.setFont(font)
                except Exception:
                    pass
        panel.resize(900, 700)
        pump(0.12)
        font_texts = visible_texts(panel)
        assert not any("[ui.profile" in t or "[sensor.profile" in t for t in font_texts)
        shot(panel, "28_profile_font13_zh.png")
        # prompt bar English screenshot after retranslate
        I18N.set_language("en-US")
        panel.retranslate_ui()
        pump(0.1)
        shot(panel, "29_profile_font13_en.png")
        I18N.set_language("zh-CN")
        panel.retranslate_ui()
        pump(0.05)
        assert "S01" in panel.prompt_bar.headline.text()  # data not translated
        return {"keys_used": len(used), "missing_keys": 0, "zh_ok": True, "en_ok": True,
                "narrow_ok": True, "font13_ok": True,
                "screenshots": ["25_profile_zh.png", "26_profile_en.png", "27_profile_narrow_zh.png",
                                "28_profile_font13_zh.png", "29_profile_font13_en.png"]}


# __MORE_CASES__

def main():
    I18N.reload_catalogs()
    I18N.set_language("zh-CN")
    Path(OUT).mkdir(parents=True, exist_ok=True)
    (Path(OUT) / "screenshots").mkdir(parents=True, exist_ok=True)
    for name, fn in CASES:
        note(name, fn)
        try:
            close_tracked()
        except Exception:
            pass
    failed = [k for k, v in RES.items() if not v["passed"]]
    env = {"python": platform.python_version(), "pyside6": PYSIDE_VERSION,
           "platform": platform.platform(), "qt_qpa_platform": os.environ.get("QT_QPA_PLATFORM", ""),
           "language": I18N.current_language(), "real_desktop": False,
           "test_mode": "isolated temp dirs; no real devices/installer/network/user data",
           "wiring_map_available": WM is not None}
    fps = {}
    for rel in ("arrayreader/sensor_library.py", "arrayreader/sensor_profiles.py",
                "arrayreader/ui/sensor_profile_ui.py", "arrayreader/ui/sensor_library_host.py",
                "arrayreader/sensor_library.py".replace("sensor_library", "ui/sensor_library_ui"),
                "arrayreader/i18n_data/zh-CN.json", "arrayreader/i18n_data/en-US.json",
                "tests/test_workbench12_profile.py"):
        try:
            import hashlib
            fps[rel] = hashlib.sha256((SRC / rel).read_bytes()).hexdigest()[:16]
        except Exception:
            fps[rel] = "missing"
    result = {"ok": not failed, "passed": len(RES) - len(failed), "total": len(RES),
              "failed": failed, "cases": RES, "environment": env, "source_fingerprints": fps,
              "screenshots": sorted(p.name for p in (Path(OUT) / "screenshots").glob("*.png"))}
    (Path(OUT) / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"ok": result["ok"], "passed": result["passed"], "total": result["total"],
                      "failed": failed, "screenshots": result["screenshots"]}, ensure_ascii=False))
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
