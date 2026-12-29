"""ZH: 工作台交互与传感器库01 · 04 传感器库：纯数据必交样例、单位大小写修复、库服务（schema/UUID/修订/
原子写/冲突/归档/引用/导入导出）与可嵌入 UI（当前绑定卡片/库管理页/导入预览/版本/预估/窄屏）。
EN: Workbench interaction and sensor library 01 · 04 sensor library: required data samples, unit case fix,
library service (schema/UUID/revisions/atomic write/conflicts/archive/references/import-export) and embeddable
UI (binding card/library page/import preview/versions/estimate/narrow layout).
"""
from __future__ import annotations
import copy
import hashlib
import json
import math
import os
import platform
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
OUT = ROOT / "08_验证" / "待复验" / "工作台交互与传感器库01" / "04_传感器库"
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(HERE))

from PySide6 import __version__ as PYSIDE_VERSION
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QPushButton

from arrayreader import sensor_library as SL
from arrayreader import calibration as C
from arrayreader import i18n as I18N
from arrayreader.engine import Engine
from arrayreader.ui import sensor_library_ui as UI

APP = QApplication.instance() or QApplication([])
RES: dict = {}
WIDGETS: list = []
REQUIRED_ROWS = [(100, 0.05), (10, 0.5), (2, 1)]
REQUIRED_POINTS = [(100000.0, 50.0), (10000.0, 500.0), (2000.0, 1000.0)]


# --------------------------------------------------------------------------- harness helpers
def pump(sec=0.06):
    end = time.perf_counter() + float(sec)
    while time.perf_counter() < end:
        APP.processEvents()
        time.sleep(0.004)
    APP.processEvents()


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
                     "trace": traceback.format_exc()[-5000:]}
        print("FAIL", name, RES[name]["error"], flush=True)
        return None


def track(w):
    WIDGETS.append(w)
    return w


def close_tracked():
    for w in list(WIDGETS):
        try:
            w.close()
        except Exception:
            pass
    pump(0.05)
    for w in list(WIDGETS):
        try:
            w.deleteLater()
        except Exception:
            pass
    WIDGETS.clear()
    pump(0.03)


def shot(widget, name):
    d = OUT / "screenshots"
    d.mkdir(parents=True, exist_ok=True)
    p = d / name
    ok = widget.grab().save(str(p))
    assert ok and p.exists() and p.stat().st_size > 1000, "screenshot failed: " + name
    return str(p.relative_to(OUT))


def write_csv(path, rows=None, r_head="resistance_kΩ", p_head="pressure_MPa"):
    rows = rows or REQUIRED_ROWS
    lines = [f"{r_head},{p_head}"] + [f"{r},{p}" for r, p in rows]
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return Path(path)


def seed_device(lib, name="样片 A", *, points=None, method="pchip", model="", serial="",
                tags=None, notes="", rows=None, cols=None, input_r="kΩ", input_p="MPa",
                source=r"C:\Users\tester\Desktop\sample.csv"):
    curve = C.Curve("cal-" + name, "imported", source, input_r, input_p, "未标注",
                    list(points or REQUIRED_POINTS), "", notes)
    rev = SL.revision_from_curve(curve, method=method, input_unit_r=input_r, input_unit_p=input_p)
    return lib.create_device(name, [rev], model=model, serial=serial, tags=list(tags or []),
                             notes=notes, array_rows=rows, array_cols=cols)


def make_rev(points=None, *, method="pchip", display_version="v1", direction="load",
             input_r="kΩ", input_p="MPa", revision_id="", source="sample.csv"):
    return SL.make_revision(list(points or REQUIRED_POINTS), method=method, direction=direction,
                            input_unit_r=input_r, input_unit_p=input_p, source_name=source,
                            display_version=display_version, revision_id=revision_id)


def make_target(key="boardA", label="A 板", short_uid="A1B2", **kw):
    defaults = dict(key=key, label=label, short_uid=short_uid, model="L1", uid=short_uid,
                    token="tok-" + key, rows=12, cols=12)
    defaults.update(kw)
    return UI.BoardTarget(**defaults)


class FakeHost(UI.LibraryHost):
    "ZH: 测试用宿主：记录应用/解绑/确认/冲突选择，不接触真实设备。 EN: Test host recording apply/unbind/confirm/conflict choices without touching real devices."

    def __init__(self, targets=None, active=None):
        super().__init__()
        self.targets = [UI.BoardTarget(**{k: getattr(t, k) for k in UI.BoardTarget.__dataclass_fields__})
                        for t in (targets or [])]
        self.active = active if active is not None else (self.targets[0].key if self.targets else None)
        self.confirm_return = True
        self.confirm_calls = []
        self.apply_result = (True, "")
        self.unbind_result = (True, "")
        self.apply_calls = []
        self.unbind_calls = []
        self.notifications = []
        self.conflict_value = "cancel"
        self.conflict_calls = []

    def board_targets(self):
        return [UI.BoardTarget(**{k: getattr(t, k) for k in UI.BoardTarget.__dataclass_fields__})
                for t in self.targets]

    def active_board_key(self):
        return self.active

    def _target(self, key):
        for t in self.targets:
            if t.key == key:
                return t
        return None

    def apply_snapshot(self, key, snapshot):
        self.apply_calls.append((key, copy.deepcopy(snapshot)))
        t = self._target(key)
        if t is None:
            return False, "missing board"
        ok, msg = self.apply_result(key, snapshot) if callable(self.apply_result) else self.apply_result
        if ok:
            t.binding = copy.deepcopy(snapshot)
        return bool(ok), str(msg)

    def unbind_board(self, key):
        self.unbind_calls.append(key)
        t = self._target(key)
        if t is None:
            return False, "missing board"
        ok, msg = self.unbind_result(key) if callable(self.unbind_result) else self.unbind_result
        if ok:
            t.binding = None
        return bool(ok), str(msg)

    def confirm(self, title, text):
        self.confirm_calls.append((title, text))
        if callable(self.confirm_return):
            return bool(self.confirm_return(title, text))
        return bool(self.confirm_return)

    def notify(self, level, text):
        self.notifications.append((level, text))

    def conflict_choice(self, exc, *, can_save_as=False):
        self.conflict_calls.append((getattr(exc, "expected_etag", ""), bool(can_save_as)))
        return self.conflict_value


def make_host(targets=None, active=None):
    return FakeHost(targets=targets, active=active)


def target_binding(host, key="boardA"):
    for t in host.targets:
        if t.key == key:
            return t.binding
    return None


def set_locked(host, key, reason):
    for t in host.targets:
        if t.key == key:
            t.locked_reason = reason


def set_token(host, key, token):
    for t in host.targets:
        if t.key == key:
            t.token = token


def new_view(lib, host, size=(1200, 800)):
    ctl = UI.LibraryController(lib, host)
    view = UI.SensorLibraryView(ctl)
    track(view)
    view.resize(*size)
    view.show()
    pump(0.15)
    return ctl, view


def new_card(ctl, size=(900, 220)):
    card = UI.CurrentBindingCard(ctl)
    track(card)
    card.resize(*size)
    card.show()
    pump(0.1)
    return card


def snapshot_curve(snap):
    return C.Curve(str(snap.get("sensor_id") or "snap"), str(snap.get("version") or "v"),
                   str(snap.get("source") or ""), "Ω", "kPa", str(snap.get("direction") or "未标注"),
                   [(float(r), float(p)) for r, p in snap.get("points", [])])


# --------------------------------------------------------------------------- 1. pure required data
def case_pure_required_data():
    I18N.set_language("zh-CN")
    with tempfile.TemporaryDirectory(prefix="wb04_pure_") as td:
        root = Path(td)
        csvp = write_csv(root / "required.csv", REQUIRED_ROWS)
        imp = C.parse_calibration(csvp)
        assert imp.curve.unit_r == "kΩ" and imp.curve.unit_p == "kPa"
        assert imp.input_unit_r == "kΩ" and imp.input_unit_p == "MPa"
        internals = [(float(r), float(p)) for r, p in imp.curve.points]
        assert internals == REQUIRED_POINTS, internals
        lib = SL.SensorLibrary(root / "lib")
        dev = lib.create_device_from_import(imp, "测试曲线（非内置）")
        rev = dev.default_revision()
        assert [(float(r), float(p)) for r, p in rev.points] == REQUIRED_POINTS
        assert rev.input_unit_r == "kΩ" and rev.input_unit_p == "MPa"
        assert rev.unit_r == "Ω" and rev.unit_p == "kPa"
        # 10 kΩ -> 500 kPa
        v, reason = SL.estimate_pressure(dev, rev, 10000.0)
        assert abs(v - 500.0) < 1e-9 and reason == "", (v, reason)
        # linear G: 3333.333 Ω ≈ 750 kPa
        lin = lib.add_revision(dev.device_id, SL.make_revision(REQUIRED_POINTS, method="linear", direction="load"), display_version="v2")
        lin_rev = lin.revision_by_display("v2")
        v_lin, r_lin = SL.estimate_pressure(dev, lin_rev, 3333.3333333333, method="linear")
        assert v_lin is not None and abs(v_lin - 750.0) <= 0.05 and r_lin == "", (v_lin, r_lin)
        # 1 kΩ and 200 kΩ out of range with the unchanged reason
        out_reason = I18N.tr("msg.9c3491ef22d5")
        for r in (1000.0, 200000.0):
            vv, rr = SL.estimate_pressure(dev, rev, r, method="linear")
            assert vv is None and rr == out_reason, (vv, rr)
        # PCHIP nodes, range and monotonicity (G=1/R ascending as R decreases)
        for r, expected in zip((100000.0, 10000.0, 2000.0), (50.0, 500.0, 1000.0)):
            vv, rr = SL.estimate_pressure(dev, rev, r, method="pchip")
            assert vv is not None and abs(vv - expected) < 1e-6 and rr == "", (r, vv, rr)
        prev = None
        for k in range(0, 241):
            r = 100000.0 * (2000.0 / 100000.0) ** (k / 240.0)
            vv, rr = SL.estimate_pressure(dev, rev, r, method="pchip")
            assert vv is not None and 50.0 - 1e-9 <= vv <= 1000.0 + 1e-9, (r, vv)
            if prev is not None:
                assert vv >= prev - 1e-9, ("not monotone", r, vv, prev)
            prev = vv
        for r in (1999.0, 1000.0, 200000.0, 100001.0):
            vv, rr = SL.estimate_pressure(dev, rev, r, method="pchip")
            assert vv is None and rr == out_reason, (r, vv, rr)
        # four-point PCHIP: nodes, monotonic, range
        extra_pts = [(120000, 10), (60000, 120), (15000, 430), (3000, 890)]
        dev2 = lib.create_device("四点 PCHIP 校验", [SL.make_revision(extra_pts, method="pchip")])
        rev2 = dev2.default_revision()
        vals = []
        for k in range(0, 301):
            r = 120000.0 * (3000.0 / 120000.0) ** (k / 300.0)
            vv, rr = SL.estimate_pressure(dev2, rev2, r)
            assert vv is not None and 10.0 - 1e-9 <= vv <= 890.0 + 1e-9, (r, vv)
            vals.append(vv)
        assert all(b >= a - 1e-9 for a, b in zip(vals, vals[1:])), "PCHIP not monotone"
        for r, expected in zip((120000, 60000, 15000, 3000), (10, 120, 430, 890)):
            vv, _ = SL.estimate_pressure(dev2, rev2, float(r))
            assert abs(vv - expected) < 1e-6, (r, vv)
        # not a built-in real calibration: fresh default library is empty and example points differ
        fresh = SL.SensorLibrary(root / "fresh")
        assert fresh.load_all() == {}
        default_lib = SL.SensorLibrary()
        assert default_lib.search_devices("", include_archived=True) == []
        assert [tuple(p) for p in UI.EXAMPLE_POINTS] != REQUIRED_POINTS
        assert "not saved to the sensor library" in I18N.tr("ui.sensor_lib.example_banner") or "非实测" in I18N.tr("ui.sensor_lib.example_banner")
        return {"points": REQUIRED_POINTS, "p10k": v, "linear_3333_333": round(v_lin, 4),
                "out_reason": out_reason, "pchip_nodes": True, "pchip_monotone_samples": 241,
                "four_point_pchip": True, "example_points": UI.EXAMPLE_POINTS}


# --------------------------------------------------------------------------- 2. unit case folding
def case_unit_case_folding():
    I18N.set_language("zh-CN")
    R, P = C._unit_scale, C._pressure_scale
    r_cases = {
        "Resistance (Ω)": (1.0, "Ω"), "resistance_ohm": (1.0, "Ω"),
        "R/kΩ": (1000.0, "kΩ"), "R (kohm)": (1000.0, "kΩ"),
        "Resistance [MΩ]": (1000000.0, "MΩ"), "R (MOhm)": (1000000.0, "MΩ"), "R (M_ohm)": (1000000.0, "MΩ"),
        "R (mΩ)": (0.001, "mΩ"), "R (mOhm)": (0.001, "mΩ"),
        "电阻(兆欧)": (1000000.0, "MΩ"), "电阻(千欧)": (1000.0, "kΩ"), "电阻(毫欧)": (0.001, "mΩ"),
        "R (mω)": (None, None), "R (mohm)": (None, None), "R (m_ohm)": (None, None),
        "R (GΩ)": (None, None), "R (uΩ)": (None, None), "R (kΩ/MΩ)": (None, None), "R (电阻)": (None, None),
    }
    for text, expected in r_cases.items():
        got = R(text)
        assert got == expected, ("resistance unit", text, got, expected)
    p_cases = {
        "Pressure (MPa)": (1000.0, "kPa"), "pressure_kpa": (1.0, "kPa"), "Pressure (kPa)": (1.0, "kPa"),
        "Pressure (Pa)": (0.001, "kPa"), "Pressure (mPa)": (0.000001, "kPa"),
        "Pressure (hPa)": (0.1, "kPa"), "Pressure (bar)": (100.0, "kPa"), "Pressure (mBar)": (0.1, "kPa"),
        "pressure_mpa": (None, None), "Pressure (mpa)": (None, None), "Pressure (mbar)": (None, None),
        "Pressure (GPa)": (None, None), "Pressure (psi)": (None, None), "Pressure (mmHg)": (None, None),
        "Pressure (N)": (None, None), "pressure (MPa/mPa)": (None, None),
        "压力(兆帕)": (1000.0, "kPa"), "压力(千帕)": (1.0, "kPa"), "压力(帕)": (0.001, "kPa"),
    }
    for text, expected in p_cases.items():
        got = P(text)
        assert got == expected, ("pressure unit", text, got, expected)
    assert C.detect_unit("R (mω)", "resistance").problem == "ambiguous"
    assert C.detect_unit("R (mohm)", "resistance").problem == "ambiguous"
    assert C.detect_unit("Pressure (mpa)", "pressure").problem == "ambiguous"
    assert C.detect_unit("R (GΩ)", "resistance").problem == "unsupported"
    assert C.detect_unit("Pressure (psi)", "pressure").problem == "unsupported"
    assert C.detect_unit("R (mΩ)", "resistance").scale == 0.001
    assert C.detect_unit("Pressure (mPa)", "pressure").scale == 0.000001
    assert C.detect_unit("Pressure (MPa)", "pressure").label == "MPa"
    with tempfile.TemporaryDirectory(prefix="wb04_units_") as td:
        root = Path(td)
        p = root / "a.csv"
        # all-lowercase mpa: ambiguous → rejected, explicit override accepted
        p.write_text("resistance_kΩ,pressure_mpa\n100,0.05\n10,0.5\n2,1\n", encoding="utf-8")
        try:
            C.parse_calibration(p)
            raise AssertionError("ambiguous mpa was accepted")
        except C.UnitError as exc:
            assert exc.ambiguous and exc.kind == "pressure" and "歧义" in str(exc), str(exc)
        imp = C.parse_calibration(p, pressure_unit="MPa")
        assert [(float(r), float(q)) for r, q in imp.curve.points] == REQUIRED_POINTS
        assert imp.input_unit_p == "MPa"
        # all-lowercase mohm: ambiguous → rejected
        p.write_text("resistance_mohm,pressure_MPa\n100,0.05\n10,0.5\n2,1\n", encoding="utf-8")
        try:
            C.parse_calibration(p)
            raise AssertionError("ambiguous mohm was accepted")
        except C.UnitError as exc:
            assert exc.ambiguous and exc.kind == "resistance" and "歧义" in str(exc), str(exc)
        # explicit mΩ parses as milli (100000000 mΩ = 100000 Ω) — no MΩ conflation
        p.write_text("resistance_mΩ,pressure_MPa\n100000000,0.05\n10000000,0.5\n2000000,1\n", encoding="utf-8")
        imp = C.parse_calibration(p)
        assert imp.curve.unit_r == "mΩ" and imp.input_unit_r == "mΩ"
        assert [(float(r), float(q)) for r, q in imp.curve.points] == REQUIRED_POINTS
        # explicit mPa parses as milli-pascal (5e7 mPa = 50 kPa)
        p.write_text("resistance_kΩ,pressure_mPa\n100,50000000\n10,500000000\n2,1000000000\n", encoding="utf-8")
        imp = C.parse_calibration(p)
        assert imp.input_unit_p == "mPa"
        for got, expected in zip(imp.curve.points, REQUIRED_POINTS):
            assert abs(got[0] - expected[0]) < 1e-6 and abs(got[1] - expected[1]) < 1e-6, (got, expected)
        # MΩ still means mega (0.1 MΩ = 100000 Ω)
        p.write_text("resistance_MΩ,pressure_MPa\n0.1,0.05\n0.01,0.5\n0.002,1\n", encoding="utf-8")
        imp = C.parse_calibration(p)
        for got, expected in zip(imp.curve.points, REQUIRED_POINTS):
            assert abs(got[0] - expected[0]) < 1e-6 and abs(got[1] - expected[1]) < 1e-6, (got, expected)
        # unsupported units are rejected with readable errors
        for header, kind in (("resistance_GΩ", "resistance"), ("pressure_psi", "pressure")):
            other = "pressure_MPa" if kind == "resistance" else "resistance_kΩ"
            p.write_text(f"{header},{other}\n" + ("100,0.05\n10,0.5\n2,1\n" if kind == "resistance" else "100,0.05\n10,0.5\n2,1\n"), encoding="utf-8")
            try:
                C.parse_calibration(p)
                raise AssertionError("unsupported unit accepted: " + header)
            except C.UnitError as exc:
                assert not exc.ambiguous and exc.kind == kind and "不明确" in str(exc), str(exc)
        # existing valid behavior: Ω/kPa headers unchanged
        p.write_text("resistance_ohm,pressure_kpa\n100000,50\n10000,500\n2000,1000\n", encoding="utf-8")
        imp = C.parse_calibration(p)
        assert [(float(r), float(q)) for r, q in imp.curve.points] == REQUIRED_POINTS
        assert imp.input_unit_r == "Ω" and imp.input_unit_p == "kPa"
        assert imp.curve.unit_r == "Ω" and imp.curve.unit_p == "kPa"
        # direction: stable in both languages; stored Curve.direction is a plain str (no i18n wrapper)
        p2 = root / "directions.csv"
        for lang, load, unload, unspec in (("zh-CN", "加载", "卸载", "未标注"),
                                           ("en-US", "Loading", "Unloading", "Unspecified")):
            assert I18N.set_language(lang)
            p2.write_text("resistance_kΩ,pressure_MPa,direction\n100,0.05,%s\n10,0.5,%s\n2,1,%s\n" % (load, load, load), encoding="utf-8")
            d_imp = C.parse_calibration(p2)
            assert d_imp.curve.direction == load and type(d_imp.curve.direction) is str, (lang, d_imp.curve.direction)
            p2.write_text("resistance_kΩ,pressure_MPa,direction\n100,0.05,%s\n10,0.5,%s\n2,1,%s\n" % (unspec, unspec, unspec), encoding="utf-8")
            d_imp = C.parse_calibration(p2)
            assert d_imp.curve.direction == unspec and type(d_imp.curve.direction) is str
            p2.write_text("resistance_kΩ,pressure_MPa,direction\n100,0.05,%s\n10,0.5,%s\n2,1,%s\n" % (load, unload, load), encoding="utf-8")
            try:
                C.parse_calibration(p2)
                raise AssertionError("mixed direction accepted")
            except C.CalibrationError as exc:
                assert ("方向" in str(exc)) or ("direction" in str(exc).lower()), str(exc)
            d_imp = C.parse_calibration(p2, direction=load if lang == "zh-CN" else "loading")
            assert d_imp.curve.n == 2
        I18N.set_language("zh-CN")
        # snapshots built from a parsed Curve are plain-data and deep-copyable
        c_imp = C.parse_calibration(write_csv(root / "snap.csv"))
        snap = SL.snapshot_from_curve(c_imp.curve)
        assert type(snap["direction"]) is str and copy.deepcopy(snap)["direction_code"] == "unspecified"
    return {"resistance_cases": len(r_cases), "pressure_cases": len(p_cases), "ambiguous": ["mω", "mohm", "mpa", "mbar"],
            "unsupported": ["GΩ", "uΩ", "GPa", "psi", "mmHg", "N"], "explicit_milli": ["mΩ", "mPa"]}


# --------------------------------------------------------------------------- 3. CRUD / persistence / source
def case_service_crud_persistence_source():
    I18N.set_language("zh-CN")
    with tempfile.TemporaryDirectory(prefix="wb04_crud_") as td:
        root = Path(td)
        lib = SL.SensorLibrary(root / "lib")
        csvp = write_csv(root / "sample.csv")
        imp = C.parse_calibration(csvp)
        dev = lib.create_device_from_import(imp, "薄膜阵列 12×12 · 样片 A", model="薄膜阵列", vendor="厂商",
                                            batch="B01", serial="S-001", tags=["样片", "12x12"],
                                            notes="离线建档", array_rows=12, array_cols=12)
        did = dev.device_id
        assert len(did) == 36 and did.count("-") == 4
        assert dev.name == "薄膜阵列 12×12 · 样片 A" and dev.model == "薄膜阵列" and dev.serial == "S-001"
        assert dev.tags == ["样片", "12x12"] and dev.array_shape() == (12, 12)
        rev1 = dev.default_revision()
        rid1 = rev1.revision_id
        assert rev1.display_version == "v1" and rev1.input_unit_r == "kΩ" and rev1.input_unit_p == "MPa"
        assert rev1.unit_r == "Ω" and rev1.unit_p == "kPa" and rev1.source_name == "sample.csv"
        assert [(float(r), float(p)) for r, p in rev1.points] == REQUIRED_POINTS
        assert rev1.data_digest.startswith("sha256:") and len(rev1.data_digest) == 71
        assert rev1.usable_range["resistance_ohm"] == [2000.0, 100000.0]
        assert rev1.usable_range["pressure_kpa"] == [50.0, 1000.0]
        assert rev1.source_date == rev1.created_utc[:10]
        # minimal device: only name + valid data required
        minimal = lib.create_device("最简器件", [make_rev(display_version="v1")])
        assert minimal.model == "" and minimal.vendor == "" and minimal.serial == "" and minimal.tags == []
        assert minimal.array_shape() is None and minimal.default_revision().n_points == 3
        # rename does not change identity or revisions
        renamed = lib.rename_device(did, "样片 A（改名）")
        assert renamed.device_id == did and renamed.name == "样片 A（改名）"
        assert renamed.default_revision().revision_id == rid1 and renamed.revisions == len(renamed.revisions) * [renamed.revisions[0]] or len(renamed.revisions) == 1
        assert renamed.etag != dev.etag
        # metadata edit
        edited = lib.update_metadata(did, serial="S-002", tags=["样片", "已编辑"], notes="更新备注")
        assert edited.serial == "S-002" and edited.tags == ["样片", "已编辑"] and edited.name == "样片 A（改名）"
        # add revision keeps old version and default
        v2_pts = [(100000, 60), (10000, 510), (2000, 1010)]
        updated = lib.add_revision(did, make_rev(v2_pts, method="linear", display_version="v2"))
        assert [r.display_version for r in updated.revisions] == ["v1", "v2"]
        rev2 = updated.revision_by_display("v2")
        assert rev2.revision_id != rid1 and rev2.method == "linear" and rev2.points[0] == (100000.0, 60.0)
        assert updated.default_revision_id == rid1
        assert updated.revision(rid1).points == [(100000.0, 50.0), (10000.0, 500.0), (2000.0, 1000.0)]
        # source file deleted → still usable after reload
        csvp.unlink()
        lib2 = SL.SensorLibrary(root / "lib")
        loaded = lib2.load_all()
        got = loaded[did]
        assert got.name == "样片 A（改名）" and len(got.revisions) == 2
        assert got.revision(rid1).points == [(100000.0, 50.0), (10000.0, 500.0), (2000.0, 1000.0)]
        assert got.revision(rid1).input_unit_r == "kΩ" and got.revision(rid1).unit_r == "Ω"
        # reading never multiplies again
        assert SL.estimate_pressure(got, got.revision(rid1), 10000.0)[0] == 500.0
        assert SL.estimate_pressure(got, got.revision_by_display("v2"), 3333.3333333333)[0] is not None
        # set default revision; snapshots are explicit
        d2 = lib2.set_default_revision(did, rev2.revision_id)
        assert d2.default_revision_id == rev2.revision_id
        assert lib2.snapshot_for(did)["version"] == "v2"
        assert lib2.snapshot_for(did, rid1)["version"] == "v1"
        s1 = lib2.snapshot_for(did, rid1)
        assert s1["points"] == [[100000.0, 50.0], [10000.0, 500.0], [2000.0, 1000.0]]
        assert s1["unit_r"] == "Ω" and s1["unit_p"] == "kPa"
        assert s1["input_unit_r"] == "kΩ" and s1["input_unit_p"] == "MPa"
        assert s1["device_id"] == did and s1["revision_id"] == rid1 and s1["method"] == "pchip"
        assert s1["source"] == "sample.csv"
        # duplicate device: new UUID, new revision ids, independent data
        dup = lib2.duplicate_device(did, "样片 A 副本")
        assert dup.device_id != did and dup.name == "样片 A 副本"
        assert {r.revision_id for r in dup.revisions}.isdisjoint({r.revision_id for r in got.revisions})
        assert [r.display_version for r in dup.revisions] == ["v1", "v2"]
        assert dup.default_revision().display_version == "v2"
        assert lib2.get_device(did).name == "样片 A（改名）"
        # export → fresh library import: units, versions, ids, points identical; no user dirs
        exp = lib2.export_device(did, root / "export.sensor.json")
        text = exp.read_text(encoding="utf-8")
        assert str(root) not in text and "Users" not in text and "tester" not in text and "etag" not in text.lower()
        raw = json.loads(text)
        assert raw["schema_version"] == 1 and raw["kind"] == SL.EXPORT_ENVELOPE_KIND
        assert raw["device"]["revisions"][0]["source_name"] == "sample.csv"
        assert raw["device"]["archived"] is False
        lib3 = SL.SensorLibrary(root / "lib3")
        prev = lib3.preview_import(exp)
        assert prev.ok and prev.status == "new"
        out = lib3.import_device_file(exp)
        assert out.status == "created" and out.device.device_id == did
        roundtrip = lib3.get_device(did)
        assert roundtrip.name == "样片 A（改名）" and roundtrip.default_revision_id == rev2.revision_id
        assert [r.revision_id for r in roundtrip.revisions] == [r.revision_id for r in got.revisions]
        assert [r.display_version for r in roundtrip.revisions] == ["v1", "v2"]
        assert [r.input_unit_r for r in roundtrip.revisions] == ["kΩ", "kΩ"]
        assert [r.points for r in roundtrip.revisions] == [r.points for r in got.revisions]
        assert SL.estimate_pressure(roundtrip, roundtrip.revision(rid1), 10000.0)[0] == 500.0
        # delete requires explicit confirmation
        try:
            lib3.delete_device(did)
            raise AssertionError("delete without confirmation")
        except SL.ConfirmationRequiredError:
            pass
        lib3.delete_device(did, confirm=True)
        assert lib3.get_device(did) is None and not (lib3.devices_dir / (did + ".json")).exists()
        return {"device_id": did, "rename_keeps_id": True, "revisions": ["v1", "v2"],
                "source_after_file_deleted": "sample.csv", "roundtrip": True, "not_rescaled": True}


# --------------------------------------------------------------------------- 4. validation / atomic write
def case_service_validation_atomic_write():
    I18N.set_language("zh-CN")
    with tempfile.TemporaryDirectory(prefix="wb04_valid_") as td:
        root = Path(td)
        lib = SL.SensorLibrary(root / "lib")
        dev = seed_device(lib, "校验样片")
        did = dev.device_id
        path = lib.devices_dir / (did + ".json")
        raw_text = path.read_text(encoding="utf-8")
        raw = json.loads(raw_text)
        errors = {}

        def expect_invalid(name, mutate, exc_type=SL.ValidationError):
            doc = copy.deepcopy(raw)
            mutate(doc)
            p = root / ("bad_" + name + ".json")
            p.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
            try:
                SL.read_device_file(p)
                raise AssertionError("variant accepted: " + name)
            except exc_type as exc:
                errors[name] = str(exc)[:100]
            except Exception as exc:
                if not isinstance(exc, exc_type):
                    raise AssertionError(f"{name}: wrong exception {type(exc).__name__}: {exc}")

        expect_invalid("schema99", lambda d: d.__setitem__("schema_version", 99), SL.UnsupportedSchemaError)
        expect_invalid("schema_bool", lambda d: d.__setitem__("schema_version", True))
        expect_invalid("kind", lambda d: d.__setitem__("kind", "other.kind"))
        expect_invalid("uuid", lambda d: d.__setitem__("device_id", "not-a-uuid"))
        expect_invalid("name_empty", lambda d: d.__setitem__("name", "   "))
        expect_invalid("no_revisions", lambda d: d.__setitem__("revisions", []))
        expect_invalid("bad_default", lambda d: d.__setitem__("default_revision_id", "rev-missing"))
        expect_invalid("one_dim", lambda d: d.__setitem__("array_rows", 12))
        expect_invalid("bad_dim", lambda d: (d.__setitem__("array_rows", 0), d.__setitem__("array_cols", 3)))
        expect_invalid("digest", lambda d: d["revisions"][0].__setitem__("data_digest", "sha256:" + "0" * 64))
        expect_invalid("range", lambda d: d["revisions"][0].__setitem__("usable_range", {"resistance_ohm": [1, 2], "pressure_kpa": [3, 4]}))
        expect_invalid("storage_unit", lambda d: d["revisions"][0].__setitem__("unit_r", "kΩ"))
        expect_invalid("storage_unit_p", lambda d: d["revisions"][0].__setitem__("unit_p", "MPa"))
        expect_invalid("revision_id_dup", lambda d: d["revisions"].append(copy.deepcopy(d["revisions"][0])))
        expect_invalid("display_dup", lambda d: (d["revisions"].append(copy.deepcopy(d["revisions"][0])),
                                                d["revisions"][1].__setitem__("revision_id", "rev-second")))
        # point-level validation through make_revision
        point_errors = {}
        for label, pts in {
            "one_point": [(100000, 50)],
            "duplicate_r": [(100000, 50), (100000, 60), (2000, 1000)],
            "non_monotonic": [(100000, 50), (10000, 600), (2000, 500)],
            "repeated_p": [(100000, 50), (10000, 50), (2000, 1000)],
            "negative_r": [(100000, 50), (-10, 500), (2000, 1000)],
            "zero_r": [(100000, 50), (0, 500), (2000, 1000)],
            "nan": [(100000, 50), (10000, float("nan")), (2000, 1000)],
            "inf": [(100000, 50), (10000, float("inf")), (2000, 1000)],
            "too_many": [(100000 - i, 50 + i * 0.01) for i in range(SL.MAX_POINTS_PER_REVISION + 1)],
        }.items():
            try:
                SL.make_revision(pts)
                raise AssertionError("invalid points accepted: " + label)
            except SL.ValidationError as exc:
                point_errors[label] = str(exc)[:90]
        # non-finite literal in JSON is rejected (no silent NaN)
        bad_nan = root / "nan.sensor.json"
        bad_nan.write_text(raw_text.replace("100000.0", "NaN", 1), encoding="utf-8")
        try:
            SL.read_device_file(bad_nan)
            raise AssertionError("NaN literal accepted")
        except SL.ValidationError as exc:
            errors["nan_literal"] = str(exc)[:100]
            assert "非有限" in str(exc)
        # oversized file
        big = root / "big.sensor.json"
        big.write_text("x" * (SL.MAX_EXPORT_BYTES + 4096), encoding="utf-8")
        try:
            SL.read_device_file(big)
            raise AssertionError("oversized file accepted")
        except SL.ImportFileError as exc:
            errors["oversized"] = str(exc)[:100]
            assert "过大" in str(exc)
        # name is data, not a path: separators are allowed and the file stays under devices/<uuid>.json
        weird = lib.create_device("../evil/名称", [make_rev(display_version="v1")])
        assert weird.name == "../evil/名称"
        assert (lib.devices_dir / (weird.device_id + ".json")).exists()
        assert not (root / "evil").exists()
        # write failure preserves the previous file byte-for-byte and leaves no temp files
        before = path.read_bytes()
        old_count = len(lib.get_device(did).revisions)
        orig_replace = SL.os.replace

        def boom(src_path, dst_path):
            raise OSError("simulated disk full")

        SL.os.replace = boom
        try:
            try:
                lib.add_revision(did, make_rev([(100000, 70), (10000, 520), (2000, 1020)], display_version="v2"))
                raise AssertionError("write failure was not raised")
            except SL.LibraryWriteError as exc:
                errors["write_failure"] = str(exc)[:100]
        finally:
            SL.os.replace = orig_replace
        assert path.read_bytes() == before, "previous file changed after failed write"
        assert len(lib.get_device(did).revisions) == old_count
        leftovers = [p.name for p in lib.devices_dir.iterdir() if p.name.endswith(".tmp")]
        assert leftovers == [], leftovers
        lib.reload()
        assert len(lib.get_device(did).revisions) == old_count
        fixed = lib.add_revision(did, make_rev([(100000, 70), (10000, 520), (2000, 1020)], display_version="v2"))
        assert len(fixed.revisions) == old_count + 1
        # state file corruption is isolated from devices
        lib.state_path.write_text("{broken", encoding="utf-8")
        lib2 = SL.SensorLibrary(root / "lib")
        loaded = lib2.load_all()
        assert did in loaded and len(loaded) >= 2 and lib2.state_problem
        assert lib2.favorites() == []
        return {"invalid_variants": sorted(errors.keys()), "point_errors": sorted(point_errors.keys()),
                "write_failure_keeps_old": True, "no_temp_leftovers": True, "state_corruption_isolated": True}


# --------------------------------------------------------------------------- 5. corrupt files / duplicate UUID on disk
def case_service_corrupt_and_duplicate_on_disk():
    I18N.set_language("zh-CN")
    with tempfile.TemporaryDirectory(prefix="wb04_corrupt_") as td:
        root = Path(td)
        lib = SL.SensorLibrary(root / "lib")
        good = seed_device(lib, "可用器件")
        ddir = lib.devices_dir
        (ddir / "bad_json.json").write_text("{not json", encoding="utf-8")
        (ddir / "bad_schema.json").write_text(json.dumps({"schema_version": 99, "kind": SL.DEVICE_KIND,
                                                         "device_id": "11111111-1111-4111-8111-111111111111",
                                                         "name": "未来版本", "revisions": []}), encoding="utf-8")
        dup_doc = json.loads((ddir / (good.device_id + ".json")).read_text(encoding="utf-8"))
        dup_doc["name"] = "重复 UUID 文件"
        (ddir / "zzz_dup.json").write_text(json.dumps(dup_doc, ensure_ascii=False), encoding="utf-8")
        (ddir / ".temp.json.tmp").write_text("ignored", encoding="utf-8")
        (ddir / "readme.txt").write_text("ignored", encoding="utf-8")
        lib2 = SL.SensorLibrary(root / "lib")
        loaded = lib2.load_all()
        assert list(loaded.keys()) == [good.device_id], list(loaded.keys())
        assert loaded[good.device_id].name == "可用器件"
        probs = lib2.problems
        names = {p.file_name: p.reason for p in probs}
        assert names.get("bad_json.json") == "corrupt" and names.get("bad_schema.json") == "corrupt"
        assert names.get("zzz_dup.json") == "duplicate_id", names
        assert all(p.error for p in probs)
        assert (ddir / "bad_json.json").exists() and (ddir / "bad_schema.json").exists()
        # other devices remain usable: edit, search, create
        lib2.add_revision(good.device_id, make_rev(display_version="v2"))
        assert len(lib2.get_device(good.device_id).revisions) == 2
        new_dev = lib2.create_device("损坏文件旁新建的器件", [make_rev(display_version="v1")])
        assert len(lib2.search_devices()) == 2
        assert {d.device_id for d in lib2.search_devices()} == {good.device_id, new_dev.device_id}
        # the skipped files remain untouched for inspection
        assert (ddir / "bad_json.json").read_text(encoding="utf-8") == "{not json"
        return {"loaded": 1, "problems": names, "usable_new_device": new_dev.name}


# --------------------------------------------------------------------------- 6. two-instance conflicts
def case_service_two_instance_conflicts():
    I18N.set_language("zh-CN")
    with tempfile.TemporaryDirectory(prefix="wb04_conflict_") as td:
        root = Path(td) / "lib"
        a = SL.SensorLibrary(root)
        dev = seed_device(a, "冲突样片")
        did = dev.device_id
        b = SL.SensorLibrary(root)
        b.load_all()
        a.load_all()
        # B edits first (rename + revision)
        b.rename_device(did, "B 改名")
        b.add_revision(did, make_rev([(100000, 60), (10000, 510), (2000, 1010)], display_version="v2"))
        # A still holds the old etag
        try:
            a.add_revision(did, make_rev([(100000, 70), (10000, 520), (2000, 1020)], display_version="v2"))
            raise AssertionError("stale A write succeeded")
        except SL.DeviceConflictError as exc:
            assert exc.current is not None and exc.current.name == "B 改名"
            assert exc.expected_etag == dev.etag and exc.actual_etag and exc.actual_etag != exc.expected_etag
        disk = SL.SensorLibrary(root)
        disk.load_all()
        assert disk.get_device(did).name == "B 改名" and len(disk.get_device(did).revisions) == 2
        # stale archive also conflicts
        try:
            a.archive_device(did)
            raise AssertionError("stale archive succeeded")
        except SL.DeviceConflictError:
            pass
        assert not disk.get_device(did).archived
        # reload then retry keeps B's change
        a.reload()
        updated = a.add_revision(did, make_rev([(100000, 70), (10000, 520), (2000, 1020)], display_version="v3"))
        assert [r.display_version for r in updated.revisions] == ["v1", "v2", "v3"]
        assert updated.name == "B 改名"
        verify = SL.SensorLibrary(root)
        verify.load_all()
        assert [r.display_version for r in verify.get_device(did).revisions] == ["v1", "v2", "v3"]
        # the other side is now stale and must reload
        try:
            b.rename_device(did, "B 再改")
            raise AssertionError("stale B rename succeeded")
        except SL.DeviceConflictError:
            pass
        b.reload()
        assert b.rename_device(did, "B 再改").name == "B 再改"
        assert len(b.get_device(did).revisions) == 3
        # save-as (duplicate) resolves a conflict without overwriting: duplicate first conflicts, reload then copies
        a.reload()
        b.reload()
        b.add_revision(did, make_rev([(100000, 80), (10000, 530), (2000, 1030)], display_version="v4"))
        try:
            a.duplicate_device(did, "冲突副本")
            raise AssertionError("stale duplicate succeeded")
        except SL.DeviceConflictError:
            pass
        a.reload()
        copied = a.duplicate_device(did, "冲突副本")
        assert copied.device_id != did and len(copied.revisions) == 4
        assert copied.name == "冲突副本" and len(a.get_device(did).revisions) == 4
        assert a.get_device(did).name == "B 再改"
        return {"stale_rejected": True, "reload_retry_ok": True, "save_as_copy": copied.name, "revisions": 4}


# --------------------------------------------------------------------------- 7. references / archive / delete protection
def case_service_references_archive_delete():
    I18N.set_language("zh-CN")
    with tempfile.TemporaryDirectory(prefix="wb04_refs_") as td:
        root = Path(td)
        lib = SL.SensorLibrary(root / "lib")
        dev = seed_device(lib, "引用样片")
        did = dev.device_id
        v1 = dev.default_revision_id
        d2 = lib.add_revision(did, make_rev([(100000, 60), (10000, 510), (2000, 1010)], display_version="v2"))
        v2 = d2.revision_by_display("v2").revision_id
        # scopes: model/uid/simulated/trusted all participate
        scope_a = SL.board_scope("L1", "A1B2")
        scope_b = SL.board_scope("L1", "B2C3")
        scope_sim = SL.board_scope("L1", "A1B2", simulated=True)
        scope_session = SL.board_scope("L1", "", trusted=False, session_key="COM3")
        assert scope_a == "board:l1:a1b2" and scope_b != scope_a and scope_sim != scope_a
        assert scope_session.startswith("session:") and scope_session != scope_a
        assert SL.board_scope("L2", "A1B2") != scope_a
        # creating/renaming/default never binds silently
        assert lib.references(did) == [] and lib.last_used(scope_a) is None
        # explicit recording of references/last-used only
        lib.record_binding(scope_a, did, v1, board_model="L1", board_uid="A1B2", board_label="A 板 / A1B2")
        lib.record_binding(scope_b, did, v2, board_model="L1", board_uid="B2C3", board_label="B 板 / B2C3")
        lib.record_binding(scope_sim, did, v1, board_model="L1", board_uid="A1B2", board_label="模拟 A", simulated=True)
        lib.record_binding(scope_session, did, v1, board_model="L1", board_uid="", board_label="COM3 临时板")
        refs = lib.references(did)
        assert len(refs) == 4, [(r.scope, r.revision_id) for r in refs]
        assert {r.scope for r in refs} == {scope_a, scope_b, scope_sim, scope_session}
        assert len(lib.references(did, v1)) == 3 and len(lib.references(did, v2)) == 1
        # last used hint; session-only not persisted across instances
        assert lib.last_used(scope_a).revision_id == v1
        assert lib.last_used(scope_a).device_id == did
        assert lib.last_used(scope_b).revision_id == v2
        other = SL.SensorLibrary(root / "lib")
        other.reload()
        assert other.last_used(scope_a) is not None and other.last_used(scope_a).revision_id == v1
        assert other.last_used(scope_session) is None, "untrusted session scope must not persist"
        assert len(other.references(did)) == 3
        assert len(other.references(did, v1)) == 2
        # history/reference queries also cover recently touched
        assert lib.recent()[0]["device_id"] == did
        # delete protected while referenced; archive allowed and keeps snapshots/history
        snap_before = lib.snapshot_for(did, v1)
        try:
            lib.delete_device(did, confirm=True)
            raise AssertionError("referenced device deleted")
        except SL.DeviceReferencedError as exc:
            assert exc.references and len(exc.references) == 4
        assert (lib.devices_dir / (did + ".json")).exists()
        impact = lib.delete_impact(did)
        assert impact["revision_count"] == 2 and impact["can_delete"] is False
        assert len(impact["references"]) == 4 and impact["can_archive"] is True
        archived = lib.archive_device(did)
        assert archived.archived and archived.archived_utc
        assert all(d.device_id != did for d in lib.search_devices())
        assert any(d.device_id == did for d in lib.search_devices(include_archived=True))
        assert lib.last_used(scope_a) is not None  # archiving does not rewrite references
        assert lib.snapshot_for(did, v1)["points"] == snap_before["points"]
        # archived is read-only until unarchived
        for op in (lambda: lib.add_revision(did, make_rev(display_version="v3")),
                   lambda: lib.rename_device(did, "归档改名"),
                   lambda: lib.set_default_revision(did, v2)):
            try:
                op()
                raise AssertionError("archived device edited")
            except SL.SensorLibraryError as exc:
                assert not isinstance(exc, (SL.DeviceConflictError, SL.DeviceNotFoundError)), type(exc)
        assert lib.get_device(did).name == "引用样片" and len(lib.get_device(did).revisions) == 2
        lib.unarchive_device(did)
        assert not lib.get_device(did).archived
        # revision deletion protection
        try:
            lib.delete_revision(did, v1, confirm=True)
            raise AssertionError("default revision deleted")
        except SL.SensorLibraryError:
            pass
        try:
            lib.delete_revision(did, v2, confirm=True)
            raise AssertionError("referenced revision deleted")
        except SL.RevisionReferencedError as exc:
            assert len(exc.references) == 1
        # unbind A and B; v2 becomes deletable, v1 stays default-protected
        lib.clear_binding(scope_a)
        lib.clear_binding(scope_b)
        assert len(lib.references(did, v2)) == 0 and len(lib.references(did, v1)) == 2
        reduced = lib.delete_revision(did, v2, confirm=True)
        assert [r.revision_id for r in reduced.revisions] == [v1]
        try:
            lib.delete_revision(did, v1, confirm=True)
            raise AssertionError("last revision deleted")
        except SL.SensorLibraryError:
            pass
        # still referenced by sim + session; clear and delete after confirmation
        lib.clear_binding(scope_sim)
        lib.clear_binding(scope_session)
        assert lib.references(did) == []
        try:
            lib.delete_device(did, confirm=False)
            raise AssertionError("delete without confirm")
        except SL.ConfirmationRequiredError:
            pass
        lib.set_favorite(did, True)
        lib.delete_device(did, confirm=True)
        assert lib.get_device(did) is None and lib.references(did) == []
        assert did not in lib.favorites() and all(e["device_id"] != did for e in lib.recent())
        return {"scopes": [scope_a, scope_b, scope_sim, scope_session], "session_not_persisted": True,
                "referenced_blocked": True, "archive_keeps_snapshot": True, "revision_protection": True}


# --------------------------------------------------------------------------- 8. import conflicts / same-name
def case_service_import_conflicts():
    I18N.set_language("zh-CN")
    with tempfile.TemporaryDirectory(prefix="wb04_import_") as td:
        root = Path(td)
        lib = SL.SensorLibrary(root / "lib")
        dev = seed_device(lib, "同名样片", model="M1", serial="SN-1")
        did = dev.device_id
        exp = lib.export_device(did, root / "orig.sensor.json")
        # roundtrip to a new library
        lib2 = SL.SensorLibrary(root / "lib2")
        p = lib2.preview_import(exp)
        assert p.ok and p.status == "new" and p.device is not None and p.device.device_id == did
        out = lib2.import_device_file(exp)
        assert out.status == "created" and out.device.device_id == did
        assert [r.revision_id for r in out.device.revisions] == [r.revision_id for r in dev.revisions]
        assert out.device.revisions[0].input_unit_r == "kΩ" and out.device.revisions[0].input_unit_p == "MPa"
        # identical re-import → reuse, no write
        before_path = lib2.devices_dir / (did + ".json")
        before_bytes = before_path.read_bytes()
        p2 = lib2.preview_import(exp)
        assert p2.status == "identical" and p2.existing_device_id == did
        out2 = lib2.import_device_file(exp)
        assert out2.status == "reused" and before_path.read_bytes() == before_bytes
        # duplicate UUID different content: never overwrite
        mod_curve = C.Curve("cal-mod", "imported", "modified.csv", "kΩ", "MPa", "未标注",
                            [(100000.0, 60.0), (10000.0, 510.0), (2000.0, 1010.0)])
        libx = SL.SensorLibrary(root / "libx")
        devx = libx.create_device("同名样片", [SL.revision_from_curve(mod_curve)], device_id=did)
        expx = libx.export_device(devx.device_id, root / "dup_uuid_diff.sensor.json")
        px = lib2.preview_import(expx)
        assert px.ok and px.status == "duplicate_id_diff" and px.existing_device_id == did, px.status
        assert px.warnings and "UUID" in px.warnings[0]
        try:
            lib2.import_device_file(expx, mode="new")
            raise AssertionError("duplicate UUID overwritten")
        except SL.DuplicateDeviceIdError as exc:
            assert exc.existing is not None and exc.incoming is not None
        assert lib2.get_device(did).default_revision().points[0] == (100000.0, 50.0)
        assert before_path.read_bytes() == before_bytes
        outx = lib2.import_device_file(expx, mode="new_id", allow_same_name=True)
        assert outx.status == "created" and outx.device.device_id != did
        assert outx.device.name == "同名样片" and outx.device.revision_by_display("v1").points[0] == (100000.0, 60.0)
        assert lib2.get_device(did).default_revision().points[0] == (100000.0, 50.0)
        lib2.delete_device(outx.device.device_id, confirm=True)
        # same name, different data, different UUID: error by default; new_id or new_version explicitly
        liby = SL.SensorLibrary(root / "liby")
        mod2 = C.Curve("cal-mod2", "imported", "modified2.csv", "kΩ", "MPa", "未标注",
                       [(100000.0, 70.0), (10000.0, 520.0), (2000.0, 1020.0)])
        devy = liby.create_device("同名样片", [SL.revision_from_curve(mod2)])
        expy = liby.export_device(devy.device_id, root / "same_name_diff.sensor.json")
        py = lib2.preview_import(expy)
        assert py.ok and py.status == "same_name_diff" and py.same_name_devices
        try:
            lib2.import_device_file(expy, mode="new")
            raise AssertionError("same-name new accepted without choice")
        except SL.NameConflictError as exc:
            assert exc.existing
        try:
            lib2.import_device_file(expy, mode="new_id")
            raise AssertionError("same-name new_id accepted without allow_same_name")
        except SL.NameConflictError:
            pass
        outy = lib2.import_device_file(expy, mode="new_id", allow_same_name=True)
        assert outy.status == "created" and outy.device.device_id != did and outy.device.name == "同名样片"
        lib2.delete_device(outy.device.device_id, confirm=True)
        # merge as a new revision (version collision renamed; old versions kept; default unchanged)
        outm = lib2.import_device_file(expy, mode="new_version", target_device_id=did)
        assert outm.status == "merged" and outm.device.device_id == did
        assert len(outm.added_revisions) == 1
        merged = lib2.get_device(did)
        assert [r.display_version for r in merged.revisions] == ["v1", "v2"]
        assert merged.default_revision_id == dev.default_revision_id
        assert any("v1" in w and "v2" in w for w in outm.warnings), outm.warnings
        assert merged.revision_by_display("v2").points[0] == (100000.0, 70.0)
        assert merged.default_revision().points[0] == (100000.0, 50.0)
        # same name + same data (different UUID): reuse existing
        libz = SL.SensorLibrary(root / "libz")
        devz = libz.create_device("同名样片", [SL.revision_from_curve(C.Curve("cal-same", "imported", "same.csv", "kΩ", "MPa", "未标注", list(REQUIRED_POINTS)))])
        expz = libz.export_device(devz.device_id, root / "same_name_same.sensor.json")
        pz = lib2.preview_import(expz)
        assert pz.status == "same_name_same_data" and pz.existing_device_id == did, pz.status
        outz = lib2.import_device_file(expz, mode="reuse")
        assert outz.status == "reused" and outz.device.device_id == did
        assert len([d for d in lib2.search_devices() if d.name == "同名样片"]) == 1
        # check_curve_import statuses
        chk_ident = lib2.check_curve_import(C.Curve("c", "i", "x.csv", "kΩ", "MPa", "未标注", list(REQUIRED_POINTS)), "同名样片")
        chk_new = lib2.check_curve_import(C.Curve("c", "i", "x.csv", "kΩ", "MPa", "未标注", list(REQUIRED_POINTS)), "全新名称")
        chk_conf = lib2.check_curve_import(C.Curve("c", "i", "x.csv", "kΩ", "MPa", "未标注", [(100000.0, 80.0), (10000.0, 530.0), (2000.0, 1030.0)]), "同名样片")
        assert (chk_ident.status, chk_new.status, chk_conf.status) == ("identical", "new", "name_conflict")
        return {"roundtrip_preserves_ids": True, "duplicate_uuid_blocked": True, "new_id": True,
                "same_name_new_version": ["v1", "v2"], "same_name_reuse": True, "check_statuses": ["identical", "new", "name_conflict"]}


# --------------------------------------------------------------------------- 9. snapshots / independent boards / old records
def case_service_snapshots_board_independence():
    I18N.set_language("zh-CN")
    with tempfile.TemporaryDirectory(prefix="wb04_snap_") as td:
        root = Path(td)
        lib = SL.SensorLibrary(root / "lib")
        dev = seed_device(lib, "双板样片", method="pchip")
        did = dev.device_id
        v1 = dev.default_revision_id
        snap_v1 = lib.snapshot_for(did, v1)
        v2_dev = lib.add_revision(did, make_rev([(100000, 60), (10000, 510), (2000, 1010)], method="linear", display_version="v2"))
        v2 = v2_dev.revision_by_display("v2").revision_id
        snap_v2 = lib.snapshot_for(did, v2)
        assert snap_v1["method"] == "pchip" and snap_v2["method"] == "linear"
        assert snap_v1["points"][0] == [100000.0, 50.0] and snap_v2["points"][0] == [100000.0, 60.0]
        assert snap_v1["device_id"] == did and snap_v1["revision_id"] == v1 and snap_v2["revision_id"] == v2
        # board-like engine state: A v1, B v2 independent
        engine = Engine()
        engine.set_calibration("boardA", copy.deepcopy(snap_v1))
        engine.set_calibration("boardB", copy.deepcopy(snap_v2))
        lib.record_binding(SL.board_scope("L1", "A1B2"), did, v1, board_model="L1", board_uid="A1B2", board_label="A 板")
        lib.record_binding(SL.board_scope("L1", "B2C3"), did, v2, board_model="L1", board_uid="B2C3", board_label="B 板")
        # mutating a returned snapshot never touches the library, the other board or engine state
        snap_v1_copy = lib.snapshot_for(did, v1)
        snap_v1_copy["points"][0][1] = 999.0
        assert lib.snapshot_for(did, v1)["points"][0][1] == 50.0
        assert engine.calibrations["boardA"]["points"][0][1] == 50.0
        assert engine.calibrations["boardB"]["points"][0][1] == 60.0
        # library updates/default changes/rename/archive never rewrite applied snapshots
        v3_dev = lib.add_revision(did, make_rev([(100000, 80), (10000, 530), (2000, 1030)], method="pchip", display_version="v3"))
        v3 = v3_dev.revision_by_display("v3").revision_id
        lib.set_default_revision(did, v3)
        lib.rename_device(did, "双板样片（改名）")
        lib.archive_device(did)
        assert engine.calibrations["boardA"]["version"] == "v1"
        assert engine.calibrations["boardB"]["version"] == "v2"
        assert engine.calibrations["boardA"]["points"][0] == [100000.0, 50.0]
        assert engine.calibrations["boardB"]["points"][0] == [100000.0, 60.0]
        assert engine.calibrations["boardA"]["device_id"] == did and engine.calibrations["boardA"]["revision_id"] == v1
        # applied snapshots remain self-contained for legacy computation after archive/default change
        curve_a = snapshot_curve(engine.calibrations["boardA"])
        assert C.pressure_for_resistance(curve_a, 10000.0, "pchip")[0] == 500.0
        curve_b = snapshot_curve(engine.calibrations["boardB"])
        assert abs(C.pressure_for_resistance(curve_b, 3333.3333333333, "linear")[0] - 760.0) < 0.05
        # recording-like deep copy: record snapshot keeps v1 even after clearing bindings and deleting device
        recorded = copy.deepcopy(engine.calibrations["boardA"])
        lib.unarchive_device(did)
        lib.clear_binding(SL.board_scope("L1", "A1B2"))
        lib.clear_binding(SL.board_scope("L1", "B2C3"))
        assert lib.references(did) == []
        lib.delete_device(did, confirm=True)
        assert C.pressure_for_resistance(snapshot_curve(recorded), 10000.0, "pchip")[0] == 500.0
        assert engine.calibrations["boardA"]["version"] == "v1" and engine.calibrations["boardB"]["version"] == "v2"
        # one-off (not stored) snapshot and save-from-bound snapshot: no rescale
        imp = C.parse_calibration(write_csv(root / "legacy.csv"))
        eph = SL.snapshot_from_curve(imp.curve, method="linear")
        assert eph["device_id"] is None and eph["revision_id"] is None and eph["ephemeral"] is True
        assert eph["points"] == [[100000.0, 50.0], [10000.0, 500.0], [2000.0, 1000.0]]
        assert eph["source"] == "legacy.csv" and eph["origin"] == "one_off"
        assert len(lib.search_devices("", include_archived=True)) == 0
        old_snap = {"sensor_id": "旧记录曲线", "version": "legacy", "source": r"C:\Users\x\Desktop\old.csv",
                    "unit_r": "kΩ", "unit_p": "MPa", "direction": "加载", "method": "linear",
                    "points": [[100000.0, 50.0], [10000.0, 500.0], [2000.0, 1000.0]], "created": "2025-01-02T03:04:05Z"}
        saved = lib.create_device_from_snapshot(old_snap, "旧记录另存")
        srev = saved.default_revision()
        assert srev.points == [(100000.0, 50.0), (10000.0, 500.0), (2000.0, 1000.0)], "old snapshot points must never be rescaled"
        assert srev.input_unit_r == "kΩ" and srev.input_unit_p == "MPa" and srev.unit_r == "Ω"
        assert srev.source_name == "old.csv" and srev.method == "linear" and srev.direction_code == "load"
        assert abs(SL.estimate_pressure(saved, srev, 3333.3333333333)[0] - 750.0) < 0.05
        return {"v1_v2_independent": True, "library_updates_do_not_replace": True,
                "old_snapshot_no_rescale": srev.points, "ephemeral_not_stored": True}


# --------------------------------------------------------------------------- 10. UI: empty / example / import preview
def case_ui_empty_example_import():
    I18N.set_language("zh-CN")
    with tempfile.TemporaryDirectory(prefix="wb04_ui_import_") as td:
        root = Path(td)
        lib = SL.SensorLibrary(root / "lib")
        # one corrupt file is skipped and explained; the empty library still opens
        lib.devices_dir.mkdir(parents=True, exist_ok=True)
        (lib.devices_dir / "corrupt.json").write_text("{broken", encoding="utf-8")
        host = make_host([make_target()])
        ctl, view = new_view(lib, host)
        assert view.outer_stack.currentWidget() is view.empty_page
        assert "已跳过 1 个损坏或非法的器件文件" in view.message_text(), view.message_text()
        assert "corrupt.json" in view.message_label.toolTip()
        assert view.empty_import_btn.text() == I18N.tr("ui.sensor_lib.import_curve")
        assert view.example_btn.isVisible() and view.empty_device_btn.isVisible()
        shots = [shot(view, "00_empty_state.png")]
        # View example: explicitly labelled not measured; never saved/bound
        ex = view.example_dialog()
        track(ex)
        ex.show()
        pump(0.1)
        labels = [l.text() for l in ex.findChildren(QLabel)]
        assert "非实测" in ex.windowTitle()
        assert any("示例数据（非实测）" in t for t in labels) and any("不会保存到传感器库" in t for t in labels)
        assert ex.chart.curve() is not None and ex.chart.curve().n == len(UI.EXAMPLE_POINTS)
        shots.append(shot(ex, "03_example_dialog.png"))
        assert lib.search_devices("", include_archived=True) == [] and host.apply_calls == []
        ex.close()
        view.refresh(False)
        assert view.outer_stack.currentWidget() is view.empty_page
        # Import preview
        csvp = write_csv(root / "sample.csv")
        dlg = view.import_curve_dialog(csvp)
        track(dlg)
        dlg.show()
        pump(0.12)
        assert dlg.curve is not None and dlg.imp is not None
        assert dlg.name_edit.text() == "sample"
        summary = dlg.summary_label.text()
        assert "kΩ" in summary and "MPa" in summary and "Ω" in summary and "kPa" in summary, summary
        assert dlg.points_table.rowCount() == 3
        assert dlg.chart.curve() is not None and dlg.chart.curve().n == 3
        assert dlg.save_btn.isEnabled() and dlg.save_apply_btn.isEnabled() and dlg.ephemeral_btn.isEnabled()
        assert "A 板" in dlg.save_apply_btn.text() and "A1B2" in dlg.save_apply_btn.text()
        # naming + optional metadata + array dims filled in the preview, no library write before save
        dlg.name_edit.setText("薄膜阵列 12×12 · 样片 A")
        dlg.model_edit.setText("薄膜阵列")
        dlg.serial_edit.setText("S-001")
        dlg.tags_edit.setText("样片, 12x12")
        dlg.notes_edit.setText("离线建档")
        dlg.array_edit.setText("12×12")
        shots.append(shot(dlg, "02_import_preview.png"))
        assert lib.search_devices("", include_archived=True) == [], "preview must not write the library"
        res = dlg.save(apply=False, conflict_choice="new")
        assert res.ok and res.status == "created" and res.device is not None and res.revision is not None
        assert dlg.result() == QDialog.Accepted
        assert dlg.message_label.text().startswith("已保存到库")
        dlg.close()
        view.refresh(False)
        pump(0.08)
        assert view.outer_stack.currentWidget() is view.content_page and view.list_widget.count() == 1
        dev = res.device
        assert dev.name == "薄膜阵列 12×12 · 样片 A" and dev.model == "薄膜阵列" and dev.serial == "S-001"
        assert dev.tags == ["样片", "12x12"] and dev.notes == "离线建档" and dev.array_shape() == (12, 12)
        rev = dev.default_revision()
        assert rev.input_unit_r == "kΩ" and rev.input_unit_p == "MPa"
        assert rev.source_name == "sample.csv" and rev.source_date
        assert rev.points[0] == (100000.0, 50.0) and rev.data_digest.startswith("sha256:")
        assert host.apply_calls == [] and lib.references(dev.device_id) == [], "saving must not bind silently"
        # cancel import: no library/binding side effects
        csvp2 = write_csv(root / "cancel.csv", [(100000, 60), (10000, 510), (2000, 1010)],
                          r_head="resistance_ohm", p_head="pressure_kPa")
        dlg2 = view.import_curve_dialog(csvp2)
        track(dlg2)
        dlg2.show()
        pump(0.08)
        dlg2.name_edit.setText("取消的器件")
        dlg2.reject()
        dlg2.close()
        view.refresh(False)
        assert len(lib.search_devices("", include_archived=True)) == 1
        assert lib.find_same_name("取消的器件") == [] and host.apply_calls == []
        # ambiguous unit spelling: explicit confirmation + re-detect before saving
        amb = root / "ambiguous.csv"
        amb.write_text("resistance_kΩ,pressure_mpa\n100,0.05\n10,0.5\n2,1\n", encoding="utf-8")
        dlg3 = view.import_curve_dialog(amb)
        track(dlg3)
        dlg3.show()
        pump(0.1)
        assert dlg3.curve is None and not dlg3.save_btn.isEnabled()
        assert "歧义" in dlg3.error_label.text() and dlg3.unit_frame.isVisible()
        dlg3.unit_p_combo.setCurrentIndex(dlg3.unit_p_combo.findData("MPa"))
        dlg3._reparse()
        pump(0.08)
        assert dlg3.curve is not None and not dlg3.unit_frame.isVisible() and dlg3.save_btn.isEnabled()
        assert "MPa" in dlg3.summary_label.text()
        dlg3.name_edit.setText("歧义确认后的器件")
        r3 = dlg3.save(apply=False, conflict_choice="new")
        assert r3.ok and r3.revision.input_unit_p == "MPa" and r3.revision.points[1] == (10000.0, 500.0)
        dlg3.close()
        # unsupported unit rejected, override remains explicit
        bad = root / "psi.csv"
        bad.write_text("resistance_kΩ,pressure_psi\n100,0.05\n10,0.5\n2,1\n", encoding="utf-8")
        dlg4 = view.import_curve_dialog(bad)
        track(dlg4)
        dlg4.show()
        pump(0.08)
        assert dlg4.curve is None and dlg4.unit_frame.isVisible() and "pressure_psi" in dlg4.error_label.text()
        assert not dlg4.save_btn.isEnabled()
        dlg4.close()
        # missing columns / bad data readable errors
        for name, text in (("missing.csv", "foo,bar\n1,2\n"),
                           ("badnum.csv", "resistance_kΩ,pressure_MPa\n100,0.05\nx,0.5\n2,1\n"),
                           ("one.csv", "resistance_kΩ,pressure_MPa\n100,0.05\n")):
            p = root / name
            p.write_text(text, encoding="utf-8")
            d5 = view.import_curve_dialog(p)
            track(d5)
            d5.show()
            pump(0.05)
            assert d5.curve is None and d5.error_label.text() and not d5.save_btn.isEnabled(), name
            d5.close()
        return {"screenshots": shots, "preview_no_write": True, "cancel_no_side_effect": True,
                "ambiguous_unit_override": "MPa", "unsupported_rejected": "pressure_psi"}


# --------------------------------------------------------------------------- 11. UI: save + apply / saved-but-apply-failed
def case_ui_save_apply_and_failure():
    I18N.set_language("zh-CN")
    with tempfile.TemporaryDirectory(prefix="wb04_ui_apply_") as td:
        root = Path(td)
        lib = SL.SensorLibrary(root / "lib")
        host = make_host([make_target()])
        ctl, view = new_view(lib, host)
        csv1 = write_csv(root / "apply_ok.csv")
        dlg = view.import_curve_dialog(csv1)
        track(dlg)
        dlg.show()
        pump(0.1)
        dlg.name_edit.setText("保存并应用 A")
        r = dlg.save(apply=True, conflict_choice="new")
        pump(0.1)
        assert r.ok and r.status == "created" and r.apply is not None and r.apply.ok and r.apply.applied
        assert dlg.result() == QDialog.Accepted
        snap = target_binding(host)
        assert snap is not None
        assert snap["device_id"] == r.device.device_id and snap["revision_id"] == r.revision.revision_id
        assert snap["version"] == "v1" and snap["device_name"] == "保存并应用 A"
        assert snap["points"] == [[100000.0, 50.0], [10000.0, 500.0], [2000.0, 1000.0]]
        assert snap["unit_r"] == "Ω" and snap["unit_p"] == "kPa" and snap["method"] == "pchip"
        assert snap["source"] == "apply_ok.csv" and snap["ephemeral"] is False and snap["origin"] == "sensor_library"
        assert any("A 板" in text and "保存并应用 A" in text for _title, text in host.confirm_calls)
        assert any("通用单曲线" in text for _title, text in host.confirm_calls)
        refs = lib.references(r.device.device_id)
        assert len(refs) == 1 and refs[0].scope == SL.board_scope("L1", "A1B2") and refs[0].revision_id == r.revision.revision_id
        assert lib.recent()[0]["device_id"] == r.device.device_id
        saved_msg = dlg.message_label.text()
        assert "已保存到库并应用" in saved_msg and "A 板" in saved_msg
        dlg.close()
        # saved successfully, apply fails → explicit message, device in library, binding unchanged, no reference
        host.apply_result = (False, "端口被占用")
        csv2 = write_csv(root / "apply_fail.csv", [(100000, 60), (10000, 510), (2000, 1010)],
                         r_head="resistance_ohm", p_head="pressure_kPa")
        dlg2 = view.import_curve_dialog(csv2)
        track(dlg2)
        dlg2.show()
        pump(0.1)
        dlg2.name_edit.setText("保存后应用失败")
        r2 = dlg2.save(apply=True, conflict_choice="new")
        pump(0.1)
        assert not r2.ok and r2.status == "saved_apply_failed"
        assert "已保存在库中" in r2.message and "端口被占用" in r2.message
        assert "应用失败：应用失败" not in r2.message
        assert dlg2.result() != QDialog.Accepted and dlg2.message_label.text() == r2.message
        failed_devs = lib.find_same_name("保存后应用失败")
        assert len(failed_devs) == 1 and failed_devs[0].default_revision().points[0] == (100000.0, 60.0)
        assert target_binding(host)["device_name"] == "保存并应用 A", "old binding must stay intact on failed apply"
        assert lib.references(failed_devs[0].device_id) == []
        assert any("已保存在库中" in text for _lvl, text in host.notifications)
        dlg2.close()
        # target switches/reconnects/locks while import wizard is open → revalidate target, still saved
        host.apply_result = (True, "")
        csv3 = write_csv(root / "token_change.csv", [(100000, 70), (10000, 520), (2000, 1020)],
                         r_head="resistance_ohm", p_head="pressure_kPa")
        dlg3 = view.import_curve_dialog(csv3)
        track(dlg3)
        dlg3.show()
        pump(0.1)
        dlg3.name_edit.setText("目标变化")
        set_token(host, "boardA", "tok-reconnected")
        r3 = dlg3.save(apply=True, conflict_choice="new")
        pump(0.1)
        assert not r3.ok and r3.status == "saved_apply_failed" and "重新确认" in r3.message
        assert len(lib.find_same_name("目标变化")) == 1
        assert target_binding(host)["device_name"] == "保存并应用 A"
        assert lib.references(lib.find_same_name("目标变化")[0].device_id) == []
        dlg3.close()
        # same-name different-data choices through the preview dialog
        host.apply_result = (True, "")
        dlg4 = view.import_curve_dialog(csv1)
        track(dlg4)
        dlg4.show()
        pump(0.08)
        dlg4.name_edit.setText("同名导入")
        r4 = dlg4.save(apply=False, conflict_choice="new")
        assert r4.ok and r4.status == "created"
        dlg4.close()
        csv5 = write_csv(root / "same_name_diff.csv", [(100000, 75), (10000, 525), (2000, 1025)],
                         r_head="resistance_ohm", p_head="pressure_kPa")
        dlg5 = view.import_curve_dialog(csv5)
        track(dlg5)
        dlg5.show()
        pump(0.08)
        dlg5.name_edit.setText("同名导入")
        r5 = dlg5.save(apply=False, conflict_choice="new_version")
        pump(0.08)
        assert r5.ok and r5.status == "new_revision"
        assert r5.device.device_id == r4.device.device_id
        assert [x.display_version for x in r5.device.revisions] == ["v1", "v2"]
        assert r5.device.default_revision().display_version == "v1"
        dlg5.close()
        # identical content → reuse (no duplicate)
        count_before = len(lib.search_devices("", include_archived=True))
        dlg6 = view.import_curve_dialog(csv1)
        track(dlg6)
        dlg6.show()
        pump(0.08)
        dlg6.name_edit.setText("同名导入")
        r6 = dlg6.save(apply=False, conflict_choice="reuse")
        assert r6.ok and r6.status == "existing" and "相同内容" in r6.message
        assert len(lib.search_devices("", include_archived=True)) == count_before
        dlg6.close()
        # same name + new device explicit; cancel keeps library unchanged
        dlg7 = view.import_curve_dialog(csv5)
        track(dlg7)
        dlg7.show()
        pump(0.08)
        dlg7.name_edit.setText("同名导入")
        r7 = dlg7.save(apply=False, conflict_choice="new")
        assert r7.ok and r7.status == "created" and r7.device.name == "同名导入"
        dlg7.close()
        count_after = len(lib.search_devices("", include_archived=True))
        dlg8 = view.import_curve_dialog(csv5)
        track(dlg8)
        dlg8.show()
        pump(0.08)
        dlg8.name_edit.setText("同名导入")
        r8 = dlg8.save(apply=False, conflict_choice="cancel")
        assert not r8.ok and r8.status == "cancelled"
        assert len(lib.search_devices("", include_archived=True)) == count_after
        dlg8.close()
        # controller default "auto" never silently duplicates on same-name conflict
        csv9 = write_csv(root / "auto_conflict.csv", [(100000, 85), (10000, 535), (2000, 1035)],
                         r_head="resistance_ohm", p_head="pressure_kPa")
        auto = ctl.save_curve(C.parse_calibration(csv9).curve, "同名导入", notify=False)
        assert not auto.ok and auto.status == "name_conflict"
        assert len(lib.search_devices("", include_archived=True)) == count_after
        return {"saved_and_applied": True, "apply_failure_message": r2.message,
                "token_revalidated": True, "same_name_new_version": True, "identical_reuse": True,
                "no_silent_duplicate": True}


# --------------------------------------------------------------------------- 12. UI: lock rules / idle board
def case_ui_locked_and_idle_board():
    I18N.set_language("zh-CN")
    with tempfile.TemporaryDirectory(prefix="wb04_ui_lock_") as td:
        root = Path(td)
        lib = SL.SensorLibrary(root / "lib")
        host = make_host([make_target("boardA", "A 板", "A1B2"), make_target("boardB", "B 板", "B2C3")], active="boardA")
        dev = seed_device(lib, "锁定样片")
        ctl, view = new_view(lib, host)
        view.select_device(dev.device_id)
        pump(0.08)
        # bind v1 to A first, then lock A (recording-like)
        ar = view.apply_selected("boardA")
        assert ar.ok and target_binding(host, "boardA")["device_id"] == dev.device_id
        snap_a = copy.deepcopy(target_binding(host, "boardA"))
        reason = "录制中不能更换本板曲线、算法、版本或解绑。"
        set_locked(host, "boardA", reason)
        view.refresh(False)
        pump(0.08)
        # active A is locked, idle B remains editable and is preferred for applying
        assert view.target_combo.currentData() == "boardB", "idle board should be preferred over locked active board"
        assert view.apply_btn.isEnabled() and not view.lock_hint.isVisible()
        ar_b = view.apply_selected()
        assert ar_b.ok and target_binding(host, "boardB")["device_id"] == dev.device_id
        assert target_binding(host, "boardA") == snap_a, "locked board must stay unchanged"
        # explicit attempt on locked A is refused with the reason
        ar_a = view.apply_selected("boardA")
        assert not ar_a.ok and reason in ar_a.message
        assert target_binding(host, "boardA") == snap_a
        # selecting locked A in combo disables apply and shows the lock reason
        view.target_combo.setCurrentIndex(view.target_combo.findData("boardA"))
        view._apply_target_changed()
        pump(0.05)
        assert not view.apply_btn.isEnabled() and view.lock_hint.isVisible() and reason in view.lock_hint.text()
        # current-binding card for locked A: unbind disabled, lock reason visible, save-current still allowed
        card = new_card(ctl)
        assert card.lock_label.isVisible() and reason in card.lock_label.text()
        assert not card.unbind_btn.isEnabled() and card.save_btn.isEnabled()
        saved_during_lock = card.save_binding(name="录制中另存", conflict_choice="new")
        assert saved_during_lock is not None and saved_during_lock.ok
        assert target_binding(host, "boardA") == snap_a, "saving to library must never change the binding"
        # active B: unbind allowed; A stays bound
        host.active = "boardB"
        card.refresh()
        pump(0.05)
        assert card.unbind_btn.isEnabled()
        res = card.unbind_active()
        assert res.get("ok") and target_binding(host, "boardB") is None
        assert target_binding(host, "boardA") == snap_a
        assert len(lib.references(dev.device_id)) == 1
        # save-and-apply while target is locked: no editable target → button disabled, save-only still works
        view.target_combo.setCurrentIndex(view.target_combo.findData("boardA"))
        view._apply_target_changed()
        assert not view.apply_btn.isEnabled()
        csvp = write_csv(root / "locked.csv")
        dlg = view.import_curve_dialog(csvp)
        track(dlg)
        dlg.show()
        pump(0.08)
        assert dlg.save_btn.isEnabled() and dlg.save_apply_btn.isEnabled() and dlg.ephemeral_btn.isEnabled()
        assert dlg.target_combo.isEnabled() is True
        dlg_targets = [dlg.target_combo.itemText(i) for i in range(dlg.target_combo.count())]
        assert len(dlg_targets) == 1 and "B 板" in dlg_targets[0] and "A 板" not in dlg_targets[0], dlg_targets
        dlg.name_edit.setText("锁定期间保存到空闲板")
        r = dlg.save(apply=True, conflict_choice="new")
        pump(0.1)
        assert r.ok and r.apply is not None and r.apply.ok
        assert target_binding(host, "boardB")["device_name"] == "锁定期间保存到空闲板"
        assert target_binding(host, "boardA") == snap_a
        assert len(lib.references(r.device.device_id)) == 1
        dlg.close()
        return {"locked_reason": reason, "idle_board_applied": True, "locked_refused": True,
                "save_during_lock": True, "card_unbind": True}


# --------------------------------------------------------------------------- 13. UI: estimate / log / versions / revisions / rename / duplicate / archive
def case_ui_estimation_versions():
    I18N.set_language("zh-CN")
    with tempfile.TemporaryDirectory(prefix="wb04_ui_est_") as td:
        root = Path(td)
        lib = SL.SensorLibrary(root / "lib")
        host = make_host([make_target()])
        dev = seed_device(lib, "版本样片")
        did = dev.device_id
        ctl, view = new_view(lib, host)
        view.select_device(did)
        pump(0.1)
        shots = []
        # estimate: 10 kΩ → 500 kPa; default UI value
        assert view.estimate_spin.value() == 10000.0
        assert view.estimate(10000.0) == (500.0, "")
        view._update_estimate()
        assert "500.00" in view.estimate_result.text() and "≈" in view.estimate_result.text()
        # 1 kΩ / 200 kΩ out of range with reason and measured range; result keeps resistance
        for r in (1000.0, 200000.0):
            v, reason = view.estimate(r)
            assert v is None and "未标定" in reason
            view.estimate_spin.setValue(r)
            view._update_estimate()
            text = view.estimate_result.text()
            assert "超出标定范围" in text and "50.0" in text and "1000.0" in text and "kPa" in text, text
        # log display never changes the calculation
        view.estimate_spin.setValue(10000.0)
        view._update_estimate()
        value_before = view.estimate(10000.0)
        label_before = view.estimate_result.text()
        view.set_log_display(True)
        pump(0.08)
        assert view.chart.log_x is True
        assert view.estimate(10000.0) == value_before and view.estimate_result.text() == label_before
        shots.append(shot(view, "04_wide_detail_log.png"))
        view.set_log_display(False)
        pump(0.05)
        assert view.chart.log_x is False
        # new revision v2 (linear), old version retained, nothing applied automatically
        res = view.commit_new_revision(display_version="v2", method="linear",
                                       points=[(100000, 50), (10000, 500), (2000, 1000)])
        pump(0.1)
        assert res["ok"] and res["status"] == "added" and res["revision"].display_version == "v2"
        assert view._selected_revision_id == res["revision"].revision_id
        updated = lib.get_device(did)
        assert [r.display_version for r in updated.revisions] == ["v1", "v2"]
        assert updated.default_revision().display_version == "v1"
        assert updated.revision_by_display("v2").method == "linear"
        assert updated.revision_by_display("v1").points == [(100000.0, 50.0), (10000.0, 500.0), (2000.0, 1000.0)]
        assert target_binding(host) is None, "new revision must not auto-apply"
        # linear G estimate 3333.333 Ω ≈ 750 kPa; log toggle still does not change value
        v_lin = view.estimate(3333.3333333333)
        assert v_lin[0] is not None and abs(v_lin[0] - 750.0) <= 0.1, v_lin
        view.estimate_spin.setValue(3333.333)
        view._update_estimate()
        assert "≈ 750" in view.estimate_result.text(), view.estimate_result.text()
        v_before = view.estimate(3333.333)
        lab_before = view.estimate_result.text()
        view.set_log_display(True)
        pump(0.05)
        assert view.estimate(3333.333) == v_before and view.estimate_result.text() == lab_before
        view.set_log_display(False)
        # new revision dialog: edit points + method; old version and applied board unchanged
        view.select_device(did, updated.revision_by_display("v2").revision_id)
        dlg = view.new_revision_dialog()
        track(dlg)
        dlg.show()
        pump(0.08)
        assert dlg.points_edit.toPlainText().startswith("100000")
        dlg.version_edit.setText("v3")
        dlg.method_combo.setCurrentIndex(dlg.method_combo.findData("pchip"))
        dlg.points_edit.setPlainText("120000, 10\n60000, 120\n15000, 430\n3000, 890")
        dlg.notes_edit.setText("修改点")
        before_rev_ids = {r.revision_id for r in updated.revisions}
        res3 = dlg.commit()
        pump(0.1)
        assert res3["ok"] and dlg.result() == QDialog.Accepted
        after = lib.get_device(did)
        r3 = after.revision_by_display("v3")
        assert r3 is not None and r3.revision_id not in before_rev_ids
        assert r3.points == [(120000.0, 10.0), (60000.0, 120.0), (15000.0, 430.0), (3000.0, 890.0)]
        assert r3.method == "pchip" and r3.notes == "修改点"
        assert after.default_revision().display_version == "v1"
        assert after.revision_by_display("v1").points[0] == (100000.0, 50.0)
        assert after.revision_by_display("v2").method == "linear"
        assert target_binding(host) is None
        dlg.close()
        # invalid points are rejected in the dialog with a readable error
        dlg_bad = view.new_revision_dialog()
        track(dlg_bad)
        dlg_bad.show()
        pump(0.05)
        dlg_bad.points_edit.setPlainText("100000, 50\nnot-a-point")
        bad_res = dlg_bad.commit()
        assert bad_res is None and dlg_bad.message_label.text() and dlg_bad.result() != QDialog.Accepted
        dlg_bad.close()
        # default revision switch does not change bindings
        v2_id = after.revision_by_display("v2").revision_id
        view.select_device(did, v2_id)
        view.set_default_selected()
        pump(0.08)
        assert lib.get_device(did).default_revision_id == v2_id
        assert target_binding(host) is None
        # apply v1 explicitly, then switching versions only previews
        v1_id = after.revision_by_display("v1").revision_id
        view.select_device(did, v1_id)
        ar = view.apply_selected()
        pump(0.1)
        assert ar.ok
        snap_v1 = copy.deepcopy(target_binding(host))
        assert snap_v1["version"] == "v1" and snap_v1["revision_id"] == v1_id
        view.revision_combo.setCurrentIndex(view.revision_combo.findData(v2_id))
        pump(0.08)
        assert view._selected_revision_id == v2_id
        assert target_binding(host) == snap_v1, "version selection must never auto-apply"
        # rename keeps identity + applied snapshot
        ren = view.rename_selected("改名后的器件")
        pump(0.08)
        assert ren.get("ok") and lib.get_device(did).name == "改名后的器件"
        assert lib.get_device(did).device_id == did
        assert {r.revision_id for r in lib.get_device(did).revisions} == {v1_id, v2_id, r3.revision_id}
        assert target_binding(host) == snap_v1
        # duplicate as new device: new UUID + new revision ids, original untouched
        dup = view.duplicate_selected("副本器件")
        pump(0.08)
        assert dup.get("ok")
        new_dev = dup["device"]
        assert new_dev.device_id != did and new_dev.name == "副本器件"
        assert {r.revision_id for r in new_dev.revisions}.isdisjoint({v1_id, v2_id, r3.revision_id})
        assert [r.display_version for r in new_dev.revisions] == ["v1", "v2", "v3"]
        assert lib.get_device(did).name == "改名后的器件"
        shots.append(shot(view, "05_wide_detail.png"))
        # archive: hidden from default list, read-only, old snapshots still work
        view.set_filter("all")
        view.select_device(did)
        pump(0.08)
        arc = view.archive_selected(confirm=True)
        pump(0.08)
        assert arc.get("ok") and lib.get_device(did).archived
        assert view._selected_device_id != did, "archived device must not stay selected"
        assert all(d.device_id != did for d in lib.search_devices())
        assert any(d.device_id == did for d in lib.search_devices(include_archived=True))
        assert target_binding(host) == snap_v1
        old_curve = snapshot_curve(snap_v1)
        assert C.pressure_for_resistance(old_curve, 10000.0, "pchip")[0] == 500.0
        view.set_show_archived(True)
        view.select_device(did)
        pump(0.08)
        assert not view.rename_btn.isEnabled() and not view.new_revision_btn.isEnabled()
        assert not view.set_default_btn.isEnabled()
        view.unarchive_selected(confirm=False)
        pump(0.08)
        assert not lib.get_device(did).archived
        assert view.rename_btn.isEnabled()
        return {"10k": 500.0, "linear_3333_333": round(v_lin[0], 3), "out_of_range": True,
                "log_does_not_change_calc": True, "revisions": ["v1", "v2", "v3"],
                "version_select_previews_only": True, "rename_keeps_identity": True,
                "duplicate_new_ids": True, "archive_hides_and_freezes": True,
                "screenshots": shots}


# --------------------------------------------------------------------------- 14. UI: search / favorites / recent / cache
def case_ui_search_favorites_recent_cache():
    I18N.set_language("zh-CN")
    with tempfile.TemporaryDirectory(prefix="wb04_ui_search_") as td:
        root = Path(td)
        lib = SL.SensorLibrary(root / "lib")
        ids = []
        defs = [
            ("薄膜样片 A", "MX", "SN-001", ["样片", "柔性"]),
            ("薄膜样片 B", "MX", "SN-002", ["样片"]),
            ("压力样片", "MY", "SN-003", ["样片", "高压"]),
            ("高温样片", "MZ", "SN-004", ["样片"]),
            ("通用器件", "MY", "SN-005", ["通用"]),
            ("测试器件", "MW", "SN-006", ["测试"]),
        ]
        for name, model, serial, tags in defs:
            d = seed_device(lib, name, model=model, serial=serial, tags=tags)
            ids.append(d.device_id)
        lib.set_favorite(ids[0], True); lib.set_favorite(ids[2], True)
        lib.touch_recent(ids[3]); lib.touch_recent(ids[1])  # recent order: 1, 3
        host = make_host([make_target()])
        ctl, view = new_view(lib, host)
        assert view.list_widget.count() == 6
        def ids_in_list():
            return [view.list_widget.item(i).data(Qt.UserRole) for i in range(view.list_widget.count())]
        def search_ids(q):
            view.search(q)
            pump(0.04)
            return ids_in_list()
        assert set(search_ids("样片")) == set(ids[:4])
        assert search_ids("MY") == [ids[2], ids[4]]
        assert search_ids("SN-003") == [ids[2]]
        assert search_ids("柔性") == [ids[0]]
        assert search_ids("MX SN-001") == [ids[0]]
        assert search_ids("不存在") == [] and view.list_empty_label.isVisible()
        view.search("")
        pump(0.04)
        assert len(ids_in_list()) == 6
        # favorites filter
        view.set_filter("favorites")
        pump(0.05)
        assert set(ids_in_list()) == {ids[0], ids[2]}
        # recent filter follows touch order
        view.set_filter("recent")
        pump(0.05)
        assert ids_in_list() == [ids[1], ids[3]], ids_in_list()
        view.set_filter("all")
        pump(0.05)
        assert len(ids_in_list()) == 6
        # search cache: repeated identical queries hit; a data change invalidates via generation
        stats0 = view.search_cache_stats()
        view.refresh_list()
        view.refresh_list()
        stats1 = view.search_cache_stats()
        assert stats1["hits"] >= stats0["hits"] + 2, (stats0, stats1)
        before_miss = stats1["misses"]
        view.search("MY")
        view.search("MY")
        pump(0.04)
        stats2 = view.search_cache_stats()
        assert stats2["hits"] >= stats1["hits"] + 1
        view.search("")
        pump(0.04)
        view.select_device(ids[5])
        pump(0.05)
        assert view.toggle_favorite() is True
        pump(0.05)
        stats3 = view.search_cache_stats()
        assert stats3["misses"] > before_miss, "generation change must invalidate cache"
        assert lib.is_favorite(ids[5])
        view.set_filter("favorites")
        pump(0.05)
        assert set(ids_in_list()) == {ids[0], ids[2], ids[5]}
        view.select_device(ids[5])
        pump(0.05)
        assert view.toggle_favorite() is False
        assert not lib.is_favorite(ids[5])
        view.set_filter("all")
        pump(0.05)
        # search list shows names, archived/favorite marks
        view.search("SN-001")
        pump(0.04)
        item_text = view.list_widget.item(0).text()
        assert "★" in item_text and "薄膜样片 A" in item_text and "1 个修订" in item_text, item_text
        view.search("")
        pump(0.04)
        return {"search_terms": ["样片", "MY", "SN-003", "柔性"], "favorites": 2,
                "recent_order": [defs[1][0], defs[3][0]], "cache": view.search_cache_stats()}


# --------------------------------------------------------------------------- 15. UI: narrow flow / scroll / filter memory / screenshots
def case_ui_narrow_scroll_screenshots():
    I18N.set_language("zh-CN")
    with tempfile.TemporaryDirectory(prefix="wb04_ui_narrow_") as td:
        root = Path(td)
        lib = SL.SensorLibrary(root / "lib")
        ids = []
        for i in range(45):
            d = seed_device(lib, f"器件 {i:02d}", model=f"型号{i % 3}", serial=f"SN-{i:03d}",
                            tags=["演示", f"组{i % 2}"])
            ids.append(d.device_id)
        lib.set_favorite(ids[0], True); lib.set_favorite(ids[1], True)
        lib.touch_recent(ids[18]); lib.touch_recent(ids[19])
        host = make_host([make_target()])
        ctl, view = new_view(lib, host, size=(1200, 800))
        assert not view.is_narrow()
        assert view.left_pane.isVisible() and view.detail_pane.isVisible() and not view.back_btn.isVisible()
        view.select_device(ids[0])
        pump(0.08)
        shots = [shot(view, "05_wide_list.png")]
        # narrow: list -> detail -> back
        view.resize(600, 700)
        pump(0.2)
        assert view.is_narrow()
        assert view.left_pane.isVisible() and not view.detail_pane.isVisible() and not view.back_btn.isVisible()
        shots.append(shot(view, "06_narrow_list.png"))
        view.set_filter("all")
        pump(0.08)
        bar = view.list_widget.verticalScrollBar()
        # ZH: QListWidget 默认按项滚动；45 项在 600×700 窄窗内可滚动。
        # EN: QListWidget scrolls per item by default; 45 items overflow the 600×700 narrow window.
        bar.setValue(10)
        pump(0.08)
        before = bar.value()
        assert before == 10 and bar.maximum() >= 20, ("scrollbar not scrollable", before, bar.maximum())
        row = 12
        view.list_widget.setCurrentRow(row)
        pump(0.12)
        assert view._detail_open and view.detail_pane.isVisible() and view.back_btn.isVisible() and not view.left_pane.isVisible()
        fkey = view._filter_key()
        stored = view._scroll_positions.get(fkey)
        assert stored is not None and stored == before, (stored, before)
        shots.append(shot(view, "07_narrow_detail.png"))
        view.back_to_list()
        pump(0.15)
        assert view.left_pane.isVisible() and not view.detail_pane.isVisible()
        assert abs(view.list_widget.verticalScrollBar().value() - before) <= 1
        # filter + search remembered across narrow detail -> back
        view.set_filter("favorites")
        pump(0.08)
        view.search("器件")
        pump(0.08)
        assert view.list_widget.count() == 2
        # 窄屏点击当前已选中行也必须进入详情（真实点击路径 itemClicked）。
        view.list_widget.itemClicked.emit(view.list_widget.item(0))
        pump(0.12)
        assert view.detail_pane.isVisible() and view.back_btn.isVisible()
        view.back_to_list()
        pump(0.12)
        assert view.filter_combo.currentData() == "favorites" and view.search_edit.text() == "器件"
        assert view.list_widget.count() == 2
        # empty search in list
        view.set_filter("all")
        view.search("无匹配项")
        pump(0.08)
        assert view.list_widget.count() == 0 and view.list_empty_label.isVisible()
        view.search("")
        pump(0.08)
        assert view.list_widget.count() == 45
        # wide again: both panes visible, back hidden
        view.resize(1200, 800)
        pump(0.2)
        assert not view.is_narrow() and view.left_pane.isVisible() and view.detail_pane.isVisible() and not view.back_btn.isVisible()
        return {"narrow_breakpoint": UI.NARROW_BREAKPOINT, "scroll_before": before,
                "scroll_restored": view.list_widget.verticalScrollBar().value(),
                "filter_memory": {"filter": "favorites", "query": "器件"}, "screenshots": shots}


# --------------------------------------------------------------------------- 16. UI: archive/delete with references + card
def case_ui_archive_delete_card():
    I18N.set_language("zh-CN")
    with tempfile.TemporaryDirectory(prefix="wb04_ui_del_") as td:
        root = Path(td)
        lib = SL.SensorLibrary(root / "lib")
        host = make_host([make_target("boardA", "A 板", "A1B2"), make_target("boardB", "B 板", "B2C3")], active="boardA")
        dev = seed_device(lib, "删除保护样片")
        did = dev.device_id
        d2 = lib.add_revision(did, make_rev([(100000, 60), (10000, 510), (2000, 1010)], display_version="v2"))
        v1 = dev.default_revision_id
        v2 = d2.revision_by_display("v2").revision_id
        ctl, view = new_view(lib, host)
        view.select_device(did, v1)
        pump(0.08)
        assert view.apply_selected("boardA").ok
        view.select_device(did, v2)
        pump(0.05)
        assert view.apply_selected("boardB").ok
        assert target_binding(host, "boardA")["version"] == "v1" and target_binding(host, "boardB")["version"] == "v2"
        assert len(lib.references(did)) == 2
        # delete while referenced → blocked, no confirmation dialog, device remains
        view.select_device(did, v1)
        pump(0.05)
        confirms_before = len(host.confirm_calls)
        res = view.delete_selected(confirm=True)
        assert not res.get("ok") and res.get("status") == "referenced"
        assert "引用" in res["message"] and "归档" in res["message"] and "解绑" in res["message"]
        assert len(host.confirm_calls) == confirms_before
        assert lib.get_device(did) is not None and len(lib.references(did)) == 2
        # archive allowed while referenced; snapshot & references unchanged
        arc = view.archive_selected(confirm=True)
        pump(0.08)
        assert arc.get("ok") and lib.get_device(did).archived
        assert view._selected_device_id is None
        assert all(d.device_id != did for d in lib.search_devices())
        assert target_binding(host, "boardA")["version"] == "v1" and target_binding(host, "boardB")["version"] == "v2"
        assert len(lib.references(did)) == 2
        # card for active A: shows library ref + archived suffix; unbind works and clears reference
        card = new_card(ctl)
        assert "库中器件" in card.binding_label.text() and "删除保护样片" in card.binding_label.text()
        assert "已归档" in card.binding_label.text()
        assert card.unbind_btn.isEnabled()
        ub_a = card.unbind_active()
        pump(0.08)
        assert ub_a.get("ok") and target_binding(host, "boardA") is None
        assert len(lib.references(did)) == 1
        assert target_binding(host, "boardB")["version"] == "v2"
        # still referenced by B → blocked (archived device shown explicitly)
        view.set_show_archived(True)
        view.select_device(did)
        pump(0.08)
        res2 = view.delete_selected(confirm=True)
        assert not res2.get("ok") and res2.get("status") == "referenced"
        # active B unbind → delete possible
        host.active = "boardB"
        card.refresh()
        pump(0.05)
        assert card.unbind_btn.isEnabled()
        ub_b = card.unbind_active()
        pump(0.08)
        assert ub_b.get("ok") and target_binding(host, "boardB") is None
        assert lib.references(did) == []
        view.set_show_archived(True)
        view.select_device(did)
        pump(0.08)
        del_res = view.delete_selected(confirm=True)
        pump(0.1)
        assert del_res.get("ok") and lib.get_device(did) is None
        assert view.list_widget.count() == 0 and view.outer_stack.currentWidget() is view.empty_page
        # delete cancellation leaves the device; confirmation body lists revisions
        view.set_show_archived(False)
        second = seed_device(lib, "取消删除样片")
        ctl.reload_library()
        pump(0.08)
        view.select_device(second.device_id)
        pump(0.05)
        host.confirm_return = False
        cancelled = view.delete_selected(confirm=True)
        assert not cancelled.get("ok") and cancelled.get("status") == "cancelled"
        assert lib.get_device(second.device_id) is not None
        body = [t for title, t in host.confirm_calls if "删除" in title][-1]
        assert "取消删除样片" in body and "1 个修订" in body and "不可撤销" in body
        host.confirm_return = True
        final = view.delete_selected(confirm=True)
        pump(0.08)
        assert final.get("ok") and lib.get_device(second.device_id) is None
        return {"referenced_blocked": True, "archive_allowed": True, "unbind_clears_refs": True,
                "delete_confirmed": True, "confirm_body": body[:120]}


# --------------------------------------------------------------------------- 17. UI: two-instance conflict resolution
def case_ui_conflict_resolution():
    I18N.set_language("zh-CN")
    with tempfile.TemporaryDirectory(prefix="wb04_ui_conflict_") as td:
        root = Path(td)
        lib = SL.SensorLibrary(root / "lib")
        host = make_host([make_target()])
        dev = seed_device(lib, "冲突样片")
        did = dev.device_id
        ctl, view = new_view(lib, host)
        view.select_device(did)
        pump(0.08)
        # external instance edits → view's stale etag conflicts; choose reload & retry
        other = SL.SensorLibrary(root / "lib")
        other.reload()
        other.add_revision(did, make_rev([(100000, 60), (10000, 510), (2000, 1010)], display_version="v2"))
        host.conflict_value = "reload"
        r = view.commit_new_revision(display_version="v3", method="pchip",
                                     points=[(100000, 70), (10000, 520), (2000, 1020)])
        pump(0.1)
        assert r["ok"] and r["status"] == "added_after_reload"
        cur = lib.get_device(did)
        assert [x.display_version for x in cur.revisions] == ["v1", "v2", "v3"]
        assert cur.revision_by_display("v2").points[0] == (100000.0, 60.0)
        assert any(can_save_as for _e, can_save_as in host.conflict_calls)
        # external rename → choose save-as; pending revision becomes a new device, original untouched
        other2 = SL.SensorLibrary(root / "lib")
        other2.reload()
        other2.rename_device(did, "外部改名")
        host.conflict_value = "save_as"
        r2 = view.commit_new_revision(display_version="v4", method="linear",
                                      points=[(100000, 80), (10000, 530), (2000, 1030)])
        pump(0.1)
        assert r2["ok"] and r2["status"] == "saved_as"
        assert "另存" in r2["message"]
        names = [d.name for d in lib.search_devices()]
        assert "外部改名" in names and "外部改名（副本）" in names, names
        fresh = SL.SensorLibrary(root / "lib")
        fresh.load_all()
        orig = fresh.get_device(did)
        assert orig.name == "外部改名" and [x.display_version for x in orig.revisions] == ["v1", "v2", "v3"]
        copy_dev = fresh.find_same_name("外部改名（副本）")[0]
        assert copy_dev.revisions[0].points == [(100000.0, 80.0), (10000.0, 530.0), (2000.0, 1030.0)]
        assert copy_dev.revisions[0].method == "linear" and copy_dev.revisions[0].display_version == "v4"
        # external edit + rename conflict → reload only (no overwrite), message asks to re-edit
        other3 = SL.SensorLibrary(root / "lib")
        other3.reload()
        other3.add_revision(did, make_rev([(100000, 90), (10000, 540), (2000, 1040)], display_version="v5"))
        view.select_device(did)
        pump(0.05)
        host.conflict_value = "reload"
        rr = view.rename_selected("不应覆盖")
        pump(0.1)
        assert not rr.get("ok") and rr.get("status") == "reloaded"
        assert "重新加载" in rr.get("message", "")
        check = SL.SensorLibrary(root / "lib")
        check.load_all()
        assert check.get_device(did).name == "外部改名"
        assert [x.display_version for x in check.get_device(did).revisions] == ["v1", "v2", "v3", "v5"]
        assert any(not can_save_as for _e, can_save_as in host.conflict_calls)
        # external edit + cancel → nothing changes, external revision preserved
        other4 = SL.SensorLibrary(root / "lib")
        other4.reload()
        other4.add_revision(did, make_rev([(100000, 95), (10000, 545), (2000, 1045)], display_version="v6"))
        host.conflict_value = "cancel"
        rc = view.commit_new_revision(display_version="vX", method="pchip",
                                      points=[(100000, 99), (10000, 549), (2000, 1049)])
        pump(0.08)
        assert not rc["ok"] and rc["status"] == "cancelled"
        final = SL.SensorLibrary(root / "lib")
        final.load_all()
        assert [x.display_version for x in final.get_device(did).revisions] == ["v1", "v2", "v3", "v5", "v6"]
        assert final.get_device(did).revision_by_display("vX") is None
        assert len(final.search_devices()) == 2
        return {"reload_retry": True, "save_as_device": "外部改名（副本）", "rename_conflict_reloaded": True,
                "cancel_preserves_external": True, "conflict_calls": len(host.conflict_calls)}


# --------------------------------------------------------------------------- 18. UI: JSON export/import conflicts + CSV
def case_ui_json_import_export():
    I18N.set_language("zh-CN")
    with tempfile.TemporaryDirectory(prefix="wb04_ui_json_") as td:
        root = Path(td)
        lib = SL.SensorLibrary(root / "lib")
        dev = seed_device(lib, "导出样片", model="M1", serial="SN-1", tags=["样片"], notes="导出备注")
        did = dev.device_id
        host = make_host([make_target()])
        ctl, view = new_view(lib, host)
        view.select_device(did)
        pump(0.08)
        exp = view.export_selected(root / "exported.sensor.json")
        assert exp is not None and exp.exists()
        text = exp.read_text(encoding="utf-8")
        assert str(root) not in text and "Users" not in text and "tester" not in text
        assert "etag" not in text.lower() and "favorites" not in text
        raw = json.loads(text)
        assert raw["device"]["revisions"][0]["source_name"] == "sample.csv"
        assert raw["device"]["revisions"][0]["input_unit_r"] == "kΩ" and raw["device"]["revisions"][0]["input_unit_p"] == "MPa"
        assert raw["device"]["archived"] is False
        csv_out = view.export_csv_selected(root / "exported.csv")
        assert csv_out is not None and csv_out.exists()
        cimp = C.parse_calibration(csv_out)
        assert [(float(r), float(p)) for r, p in cimp.curve.points] == REQUIRED_POINTS
        assert cimp.curve.unit_r == "Ω" and cimp.curve.unit_p == "kPa"
        # fresh user/library: import JSON restores identity, units, versions, points
        lib2 = SL.SensorLibrary(root / "lib2")
        host2 = make_host([make_target()])
        ctl2, view2 = new_view(lib2, host2)
        d_imp = view2.import_device_json(exp, action="new")
        pump(0.1)
        assert d_imp is not None and d_imp.outcome is not None and d_imp.outcome.status == "created"
        assert view2.current_device() is not None and view2.current_device().device_id == did
        assert view2.list_widget.count() == 1
        got = lib2.get_device(did)
        assert got.name == "导出样片" and got.model == "M1" and got.serial == "SN-1" and got.tags == ["样片"]
        assert got.default_revision().points == REQUIRED_POINTS
        assert got.default_revision().input_unit_r == "kΩ" and got.default_revision().input_unit_p == "MPa"
        d_imp.close()
        # identical import → reuse without write
        d_reuse = view2.import_device_json(exp, action="reuse")
        pump(0.08)
        assert d_reuse is not None and d_reuse.outcome is not None and d_reuse.outcome.status == "reused"
        assert view2.list_widget.count() == 1
        d_reuse.close()
        # identical dialog offers reuse + save-as-new
        dlg = view2.import_device_dialog(exp)
        track(dlg)
        dlg.show()
        pump(0.08)
        assert dlg.preview.status == "identical"
        assert dlg.reuse_btn.isVisible() and dlg.save_btn.isVisible() and not dlg.new_version_btn.isVisible()
        assert dlg.save_btn.text() == I18N.tr("ui.sensor_lib.json_import_new")
        dlg.close()
        # duplicate UUID different content: never overwrite; explicit save-as-new
        mod_curve = C.Curve("cal-mod", "imported", "modified.csv", "kΩ", "MPa", "未标注",
                            [(100000.0, 60.0), (10000.0, 510.0), (2000.0, 1010.0)])
        libx = SL.SensorLibrary(root / "libx")
        devx = libx.create_device("导出样片", [SL.revision_from_curve(mod_curve)], device_id=did)
        expx = libx.export_device(devx.device_id, root / "dup_uuid_diff.sensor.json")
        dlg2 = view2.import_device_dialog(expx)
        track(dlg2)
        dlg2.show()
        pump(0.08)
        assert dlg2.preview.status == "duplicate_id_diff"
        assert not dlg2.reuse_btn.isVisible() and dlg2.save_btn.isVisible() and not dlg2.new_version_btn.isVisible()
        assert "UUID" in dlg2.info_label.text() and "不会静默覆盖" in dlg2.info_label.text()
        o2 = dlg2.act("new")
        pump(0.1)
        assert o2 is not None and o2.status == "created" and o2.device.device_id != did
        assert lib2.get_device(did).default_revision().points[0] == (100000.0, 50.0)
        dlg2.close()
        lib2.delete_device(o2.device.device_id, confirm=True)
        ctl2.reload_library()
        pump(0.08)
        # same name different data: explicit new revision, or explicit new device
        liby = SL.SensorLibrary(root / "liby")
        mod2 = C.Curve("cal-mod2", "imported", "modified2.csv", "kΩ", "MPa", "未标注",
                       [(100000.0, 70.0), (10000.0, 520.0), (2000.0, 1020.0)])
        devy = liby.create_device("导出样片", [SL.revision_from_curve(mod2)])
        expy = liby.export_device(devy.device_id, root / "same_name_diff.sensor.json")
        dlg3 = view2.import_device_dialog(expy)
        track(dlg3)
        dlg3.show()
        pump(0.08)
        assert dlg3.preview.status == "same_name_diff"
        assert dlg3.save_btn.isVisible() and dlg3.new_version_btn.isVisible() and not dlg3.reuse_btn.isVisible()
        o3 = dlg3.act("new_version")
        pump(0.1)
        assert o3 is not None and o3.status == "merged" and o3.device.device_id == did
        merged = lib2.get_device(did)
        assert [r.display_version for r in merged.revisions] == ["v1", "v2"]
        assert merged.revision_by_display("v2").points[0] == (100000.0, 70.0)
        assert merged.default_revision_id == dev.default_revision_id
        dlg3.close()
        dlg4 = view2.import_device_dialog(expy)
        track(dlg4)
        dlg4.show()
        pump(0.08)
        o4 = dlg4.act("new")
        pump(0.1)
        assert o4 is not None and o4.status == "created" and o4.device.device_id != did
        assert len([d for d in lib2.search_devices() if d.name == "导出样片"]) == 2
        dlg4.close()
        lib2.delete_device(o4.device.device_id, confirm=True)
        ctl2.reload_library()
        pump(0.08)
        # same name + same data: reuse existing
        libz = SL.SensorLibrary(root / "libz")
        devz = libz.create_device("导出样片", [make_rev(display_version="v1")])
        expz = libz.export_device(devz.device_id, root / "same_name_same.sensor.json")
        dlg5 = view2.import_device_dialog(expz)
        track(dlg5)
        dlg5.show()
        pump(0.08)
        assert dlg5.preview.status == "same_name_same_data"
        assert dlg5.reuse_btn.isVisible() and dlg5.new_version_btn.isVisible()
        o5 = dlg5.act("reuse")
        pump(0.08)
        assert o5 is not None and o5.status == "reused" and o5.device.device_id == did
        assert len([d for d in lib2.search_devices() if d.name == "导出样片"]) == 1
        dlg5.close()
        # invalid JSON: readable error, no write
        bad = root / "bad.sensor.json"
        bad.write_text("{broken", encoding="utf-8")
        dlg6 = view2.import_device_dialog(bad)
        track(dlg6)
        dlg6.show()
        pump(0.08)
        assert not dlg6.preview.ok and dlg6.info_label.text()
        assert not dlg6.save_btn.isVisible() and not dlg6.reuse_btn.isVisible()
        assert dlg6.act("new") is None
        assert len(lib2.search_devices()) == 1
        dlg6.close()
        return {"export_no_user_dir": True, "json_roundtrip": True, "reuse_identical": True,
                "duplicate_uuid_no_overwrite": True, "same_name_new_version": True,
                "same_name_new_device": True, "same_name_reuse": True, "bad_json_no_write": True}


# --------------------------------------------------------------------------- 19. UI: binding card + last used + legacy snapshot save
def case_ui_binding_card_last_used():
    I18N.set_language("zh-CN")
    with tempfile.TemporaryDirectory(prefix="wb04_ui_card_") as td:
        root = Path(td)
        lib = SL.SensorLibrary(root / "lib")
        host = make_host([make_target()])
        dev = seed_device(lib, "上次用过样片")
        did = dev.device_id
        v1 = dev.default_revision_id
        scope = SL.board_scope("L1", "A1B2")
        lib.record_binding(scope, did, v1, board_model="L1", board_uid="A1B2", board_label="A 板 / A1B2")
        ctl = UI.LibraryController(lib, host)
        card = new_card(ctl)
        assert target_binding(host) is None
        assert card.last_used_label.isVisible() and "上次使用" in card.last_used_label.text()
        assert "上次用过样片" in card.last_used_label.text() and "/ v1" in card.last_used_label.text()
        assert "不会自动应用" in card.last_used_label.text()
        assert card.follow_btn.isVisible() and card.follow_btn.isEnabled()
        assert host.apply_calls == [] and target_binding(host) is None, "last-used hint must not auto-apply"
        shots = [shot(card, "08_binding_card_last_used.png")]
        # explicit confirmation applies the last-used choice
        res = card.follow_last_used()
        pump(0.1)
        assert res is not None and res.ok
        assert target_binding(host)["device_id"] == did and target_binding(host)["version"] == "v1"
        assert len(host.confirm_calls) == 1 and "上次用过样片" in host.confirm_calls[0][1]
        assert "库中器件" in card.binding_label.text() and "上次用过样片" in card.binding_label.text()
        # save the bound curve back: identical content reuses the existing device
        count = len(lib.search_devices("", include_archived=True))
        sb = card.save_binding(name="上次用过样片", conflict_choice=None)
        pump(0.08)
        assert sb is not None and sb.ok and sb.status == "existing"
        assert "相同内容" in sb.message and len(lib.search_devices("", include_archived=True)) == count
        assert target_binding(host)["version"] == "v1"
        # save bound curve under a new name: a new device, points not rescaled, binding unchanged
        sb2 = card.save_binding(name="绑定曲线副本", conflict_choice="new")
        pump(0.08)
        assert sb2 is not None and sb2.ok and sb2.status == "created"
        assert sb2.device.name == "绑定曲线副本" and len(lib.search_devices("", include_archived=True)) == count + 1
        srev = sb2.revision
        assert srev.points == [(100000.0, 50.0), (10000.0, 500.0), (2000.0, 1000.0)]
        assert srev.input_unit_r == "kΩ" and srev.input_unit_p == "MPa"
        assert target_binding(host)["version"] == "v1" and sb2.apply is None
        assert len(lib.references(sb2.device.device_id)) == 0
        # playback-locked board with a legacy snapshot (no device_id): can only save to the library
        legacy = {"sensor_id": "旧记录曲线", "version": "legacy", "source": r"C:\Users\someone\Desktop\old.csv",
                  "unit_r": "kΩ", "unit_p": "MPa", "direction": "加载", "method": "linear",
                  "created": "2025-01-02T03:04:05Z",
                  "points": [[100000.0, 50.0], [10000.0, 500.0], [2000.0, 1000.0]]}
        for t in host.targets:
            t.binding = copy.deepcopy(legacy)
            t.locked_reason = "回放固定使用录制快照，只能另存到库中。"
        card.refresh()
        pump(0.08)
        assert card.lock_label.isVisible() and "回放固定使用录制快照" in card.lock_label.text()
        assert "一次性应用（未入库" in card.binding_label.text() and "旧记录曲线" in card.binding_label.text()
        assert not card.unbind_btn.isEnabled() and card.save_btn.isEnabled()
        assert not card.follow_btn.isVisible()
        shots.append(shot(card, "09_binding_card_locked_replay.png"))
        sb3 = card.save_binding(name="回放存档", conflict_choice="new")
        pump(0.08)
        assert sb3 is not None and sb3.ok and sb3.status == "created"
        assert sb3.device.name == "回放存档"
        old_rev = sb3.revision
        assert old_rev.points == [(100000.0, 50.0), (10000.0, 500.0), (2000.0, 1000.0)], "old snapshot must not be rescaled"
        assert old_rev.input_unit_r == "kΩ" and old_rev.input_unit_p == "MPa"
        assert old_rev.source_name == "old.csv" and old_rev.method == "linear"
        assert target_binding(host) == legacy, "saving during replay must not change the binding"
        count2 = len(lib.search_devices("", include_archived=True))
        sb4 = card.save_binding(name="回放存档", conflict_choice=None)
        pump(0.08)
        assert sb4 is not None and sb4.ok and sb4.status == "existing"
        assert len(lib.search_devices("", include_archived=True)) == count2, "identical replay archive reused"
        # follow while locked: no binding created
        for t in host.targets:
            t.binding = None
            t.locked_reason = "录制中不能更换本板曲线、算法、版本或解绑。"
        lib.record_binding(scope, did, v1, board_model="L1", board_uid="A1B2", board_label="A 板 / A1B2")
        card.refresh()
        pump(0.08)
        assert card.follow_btn.isVisible() and not card.follow_btn.isEnabled()
        fr = card.follow_last_used()
        assert fr is not None and not fr.ok and "锁定" in fr.message
        assert target_binding(host) is None
        # no board at all: empty states, no apply/save
        host_none = make_host([])
        ctl_none = UI.LibraryController(lib, host_none)
        card_none = new_card(ctl_none)
        assert card_none.board_label.text() == I18N.tr("ui.sensor_lib.binding_no_board")
        assert not card_none.unbind_btn.isEnabled() and not card_none.save_btn.isEnabled()
        assert not card_none.follow_btn.isVisible()
        view_none = UI.SensorLibraryView(ctl_none)
        track(view_none)
        view_none.resize(1000, 700)
        view_none.show()
        pump(0.12)
        view_none.select_device(did)
        pump(0.08)
        assert view_none.target_combo.currentData() is None
        assert not view_none.apply_btn.isEnabled() and view_none.lock_hint.isVisible()
        assert "没有可用" in view_none.lock_hint.text()
        # last-used target missing from the library
        root_bad = Path(td) / "missing"
        lib_bad = SL.SensorLibrary(root_bad / "lib")
        bad_scope = SL.board_scope("L1", "A1B2")
        state = {"schema_version": 1, "kind": SL.STATE_KIND, "favorites": [], "recent": [],
                 "bindings": {bad_scope: {"scope": bad_scope, "device_id": "11111111-1111-4111-8111-111111111111",
                                          "revision_id": "rev-gone", "board_model": "L1", "board_uid": "A1B2",
                                          "board_label": "A 板", "simulated": False, "updated_utc": ""}},
                 "updated_utc": ""}
        lib_bad.root.mkdir(parents=True, exist_ok=True)
        lib_bad.state_path.write_text(json.dumps(state), encoding="utf-8")
        host_bad = make_host([make_target()])
        card_bad = new_card(UI.LibraryController(lib_bad, host_bad))
        assert card_bad.last_used_label.isVisible() and "已不在库中" in card_bad.last_used_label.text()
        assert not card_bad.follow_btn.isVisible()
        return {"last_used_not_silent": True, "follow_applied": True, "reuse_identical": True,
                "new_copy_no_rescale": True, "replay_save_only": True, "no_board_empty": True,
                "screenshots": shots}


# --------------------------------------------------------------------------- 20. UI: one-off apply (not stored)
def case_ui_ephemeral_once():
    I18N.set_language("zh-CN")
    with tempfile.TemporaryDirectory(prefix="wb04_ui_once_") as td:
        root = Path(td)
        lib = SL.SensorLibrary(root / "lib")
        host = make_host([make_target()])
        bound = seed_device(lib, "已入库绑定样片")
        ctl, view = new_view(lib, host)
        view.select_device(bound.device_id)
        pump(0.08)
        assert view.apply_selected().ok
        assert len(lib.references(bound.device_id)) == 1
        recent_before = lib.recent()
        count_before = len(lib.search_devices("", include_archived=True))
        csvp = write_csv(root / "one_off.csv", [(100000, 55), (10000, 505), (2000, 1005)],
                         r_head="resistance_ohm", p_head="pressure_kPa")
        dlg = view.import_curve_dialog(csvp)
        track(dlg)
        dlg.show()
        pump(0.1)
        dlg.name_edit.setText("一次性曲线")
        dlg.method_combo.setCurrentIndex(dlg.method_combo.findData("linear"))
        dlg.ephemeral_btn.click()
        pump(0.12)
        assert dlg.apply_result is not None and dlg.apply_result.ok and dlg.apply_result.applied
        assert dlg.result() == QDialog.Accepted
        assert "已一次性应用" in dlg.message_label.text() and "未入库" in dlg.message_label.text()
        snap = target_binding(host)
        assert snap is not None and snap["ephemeral"] is True and snap["origin"] == "one_off"
        assert snap["device_id"] is None and snap["revision_id"] is None
        assert snap["points"] == [[100000.0, 55.0], [10000.0, 505.0], [2000.0, 1005.0]]
        assert snap["method"] == "linear" and snap["unit_r"] == "Ω" and snap["unit_p"] == "kPa"
        assert snap["source"] == "one_off.csv"
        assert len(lib.search_devices("", include_archived=True)) == count_before
        assert lib.search_devices() and all(d.name != "一次性曲线" for d in lib.search_devices())
        assert lib.references(bound.device_id) == [], "one-off apply clears the board's old library reference"
        assert lib.list_bindings() == []
        assert lib.recent() == recent_before
        assert any("一次性曲线" in text and "不保存到传感器库" in text for _title, text in host.confirm_calls)
        dlg.close()
        # one-off apply to a locked board is refused, binding unchanged
        set_locked(host, "boardA", "录制中不能更换本板曲线、算法、版本或解绑。")
        view.refresh(False)
        pump(0.06)
        dlg2 = view.import_curve_dialog(write_csv(root / "one_off2.csv", [(100000, 66), (10000, 566), (2000, 1066)],
                                                  r_head="resistance_ohm", p_head="pressure_kPa"))
        track(dlg2)
        dlg2.show()
        pump(0.08)
        assert not dlg2.ephemeral_btn.isEnabled()
        dlg2.close()
        assert target_binding(host)["sensor_id"] == "one_off" or target_binding(host)["points"][0] == [100000.0, 55.0]
        assert len(lib.search_devices("", include_archived=True)) == count_before
        return {"ephemeral_snapshot": {"device_id": None, "revision_id": None, "ephemeral": True},
                "library_count_unchanged": count_before, "old_reference_cleared": True,
                "locked_refused": True}


# --------------------------------------------------------------------------- 21. UI: language switch + catalog checks
def case_ui_language_catalogs():
    with tempfile.TemporaryDirectory(prefix="wb04_ui_lang_") as td:
        root = Path(td)
        lib = SL.SensorLibrary(root / "lib")
        host = make_host([make_target()])
        dev = seed_device(lib, "语言样片")
        I18N.set_language("zh-CN")
        ctl, view = new_view(lib, host)
        view.select_device(dev.device_id)
        pump(0.08)
        zh_estimate = view.estimate(10000.0)
        zh_points = list(lib.get_device(dev.device_id).default_revision().points)
        assert view.title_label.text() == "传感器库"
        I18N.reset_diagnostics()
        assert I18N.set_language("en-US")
        view.retranslate_ui()
        pump(0.1)
        assert view.title_label.text() == "Sensor Library"
        assert view.filter_combo.currentData() == "all"
        assert view.filter_combo.itemText(0) == "All"
        item_text = view.list_widget.item(0).text()
        assert "revision(s)" in item_text and "语言样片" in item_text, item_text
        en_estimate = view.estimate(10000.0)
        assert en_estimate == zh_estimate == (500.0, "")
        assert "≈ 500.00 kPa" in view.estimate_result.text()
        assert list(lib.get_device(dev.device_id).default_revision().points) == zh_points
        assert I18N.missing_keys() == [], I18N.missing_keys()[:10]
        card = new_card(ctl)
        assert card.title_label.text() == "Current binding"
        I18N.set_language("zh-CN")
        view.retranslate_ui()
        card.retranslate_ui()
        pump(0.08)
        assert view.title_label.text() == "传感器库" and card.title_label.text() == "当前绑定"
        assert view.estimate(10000.0) == zh_estimate
        assert I18N.missing_keys() == []
        # catalogs: our keys exist on both sides, placeholders match, no CJK in en, no banned terms
        z = json.loads((SRC / "arrayreader/i18n_data/zh-CN.json").read_text(encoding="utf-8"))["messages"]
        e = json.loads((SRC / "arrayreader/i18n_data/en-US.json").read_text(encoding="utf-8"))["messages"]
        our = sorted(k for k in z if k.startswith(("sensor.lib.", "ui.sensor_lib.")))
        assert len(our) >= 311, len(our)
        assert all(k in e for k in our) and len([k for k in e if k.startswith(("sensor.lib.", "ui.sensor_lib."))]) == len(our)
        bad_ph = [k for k in our if I18N.placeholder_names(z[k]) != I18N.placeholder_names(e[k])]
        assert bad_ph == [], bad_ph
        cjk = [k for k in our if any("\u4e00" <= ch <= "\u9fff" for ch in e[k])]
        assert cjk == [], cjk
        banned = {"analog": r"\banalog", "plate": r"\bplate", "collection": r"\bcollection",
                  "collecting": r"\bcollecting", "junction temperature": r"\bjunction temperature",
                  "diagnosis": r"\bdiagnosis"}
        import re
        hits = [(name, k) for k in our for name, rx in banned.items() if re.search(rx, e[k], re.I)]
        assert hits == [], hits[:5]
        assert any(k == "ui.sensor_lib.title" for k in our)
        return {"language_switch_keeps_numbers": True, "missing_keys": 0, "our_catalog_keys": len(our),
                "placeholders_ok": True, "english_no_cjk": True, "banned_terms_zero": True}


# --------------------------------------------------------------------------- 22. coverage / no fabricated points
def case_coverage_no_fabrication():
    I18N.set_language("zh-CN")
    with tempfile.TemporaryDirectory(prefix="wb04_ui_cov_") as td:
        root = Path(td)
        lib = SL.SensorLibrary(root / "lib")
        # measured 100–800 kPa (does not cover 0–100 or 800–1000)
        rev = make_rev([(200000, 100), (50000, 400), (10000, 800)], display_version="v1")
        cov = rev.coverage((0.0, 1000.0))
        assert cov["measured_pressure_kpa"] == [100.0, 800.0], cov
        assert cov["covered_pressure_kpa"] == [100.0, 800.0], cov
        assert cov["uncovered_pressure_kpa"] == [[0.0, 100.0], [800.0, 1000.0]], cov
        assert cov["measured_resistance_ohm"] == [10000.0, 200000.0]
        # never fabricate low-pressure points or a fixed 1 MPa resistance
        assert len(rev.points) == 3 and all(p >= 100.0 for _r, p in rev.points)
        assert rev.pressure_range() == (100.0, 800.0)
        dev = lib.create_device("覆盖范围样片", [rev], array_rows=12, array_cols=12)
        cov2 = make_rev([(50000, 1200), (20000, 1600), (10000, 2000)], display_version="v1").coverage()
        assert cov2["covered_pressure_kpa"] is None
        assert cov2["uncovered_pressure_kpa"] == [[0.0, 1000.0]], cov2
        host = make_host([make_target()])
        ctl, view = new_view(lib, host)
        view.select_device(dev.device_id)
        pump(0.08)
        info = view.revision_info.text()
        assert "100.0–800.0 kPa" in info, info
        assert "实测" in info and "覆盖" in info and "未覆盖" in info
        assert "未覆盖 [0–100], [800–1000]" in info, info
        # estimate outside measured range is refused with the measured range, not extrapolated
        v_lo, reason_lo = view.estimate(500000.0)  # R above 200kΩ → below 100 kPa
        v_hi, reason_hi = view.estimate(5000.0)    # R below 10kΩ → above 800 kPa
        assert v_lo is None and v_hi is None and "未标定" in reason_lo and "未标定" in reason_hi
        view.estimate_spin.setValue(500000.0)
        view._update_estimate()
        text = view.estimate_result.text()
        assert "超出标定范围" in text and "100.0–800.0 kPa" in text, text
        # mean resistance values inside range still use the same algorithm (no clamping)
        v_mid, r_mid = view.estimate(50000.0)
        assert abs(v_mid - 400.0) < 1e-6 and r_mid == ""
        return {"measured_kpa": [100.0, 800.0], "uncovered_kpa": [[0.0, 100.0], [800.0, 1000.0]],
                "outside_nominal": {"covered": None, "uncovered": [[0.0, 1000.0]]},
                "no_fabricated_points": True, "estimate_outside_refused": True}


# --------------------------------------------------------------------------- 23. size / mapping / lock-during-confirm guards
def case_ui_size_and_mapping_guards():
    I18N.set_language("zh-CN")
    class GuardHost(FakeHost):
        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            self.can_apply_result = (True, "")
            self.lock_on_confirm = False
            self.lock_key = "boardA"

        def can_apply(self, key, device, revision):
            return self.can_apply_result

        def confirm(self, title, text):
            ok = super().confirm(title, text)
            if self.lock_on_confirm and ok:
                set_locked(self, self.lock_key, "录制中不能更换本板曲线、算法、版本或解绑。")
            return ok

    with tempfile.TemporaryDirectory(prefix="wb04_ui_guard_") as td:
        root = Path(td)
        lib = SL.SensorLibrary(root / "lib")
        arr12 = seed_device(lib, "阵列 12×12 样片", rows=12, cols=12)
        generic = seed_device(lib, "通用单曲线样片", rows=None, cols=None)
        arr32 = seed_device(lib, "阵列 32×32 样片", rows=32, cols=32)
        host = GuardHost([make_target("boardA", "A 板", "A1B2", rows=12, cols=12),
                          make_target("boardB", "B 板", "B2C3", rows=32, cols=32)], active="boardA")
        ctl, view = new_view(lib, host)
        def apply_to(device_id, board_key):
            view.select_device(device_id)
            pump(0.06)
            view.target_combo.setCurrentIndex(view.target_combo.findData(board_key))
            view._apply_target_changed()
            return view.apply_selected(board_key)
        # optional size mismatch is warned before applying (12×12 device on 32×32 board)
        res_mismatch = apply_to(arr12.device_id, "boardB")
        pump(0.08)
        warn_text = host.confirm_calls[-1][1]
        assert "尺寸不匹配" in warn_text and "12 × 12" in warn_text and "32 × 32" in warn_text, warn_text
        assert res_mismatch.ok and target_binding(host, "boardB")["device_id"] == arr12.device_id
        # generic single curve (no array dims) is allowed with an explicit note, not blocked
        res_generic = apply_to(generic.device_id, "boardA")
        pump(0.08)
        generic_text = host.confirm_calls[-1][1]
        assert "通用单曲线" in generic_text and "尺寸不匹配" not in generic_text, generic_text
        assert res_generic.ok and target_binding(host, "boardA")["device_id"] == generic.device_id
        # matching 32×32 stays quiet (array sizes are not hardcoded to 12×12)
        res_match = apply_to(arr32.device_id, "boardB")
        pump(0.08)
        match_text = host.confirm_calls[-1][1]
        assert "尺寸不匹配" not in match_text and "32 × 32" not in match_text
        assert res_match.ok and target_binding(host, "boardB")["device_id"] == arr32.device_id
        # host-declared mapping incompatibility blocks applying outright (no confirm, no binding, no reference)
        host.can_apply_result = (False, "点位映射不兼容：该板映射为 32×32，不能直接套用。")
        before_b = copy.deepcopy(target_binding(host, "boardB"))
        confirms_before = len(host.confirm_calls)
        res_block = apply_to(arr12.device_id, "boardB")
        assert not res_block.ok and "点位映射不兼容" in res_block.message
        assert target_binding(host, "boardB") == before_b
        assert len(host.confirm_calls) == confirms_before
        assert lib.references(arr12.device_id) == []
        host.can_apply_result = (True, "")
        # target becomes locked while the confirmation dialog is open → revalidated, nothing applied
        host.lock_on_confirm = True
        before_a = copy.deepcopy(target_binding(host, "boardA"))
        res_race = apply_to(generic.device_id, "boardA")
        assert not res_race.ok and "锁定" in res_race.message and "录制中" in res_race.message
        assert target_binding(host, "boardA") == before_a
        host.lock_on_confirm = False
        assert len(lib.references(generic.device_id)) == 1, "old A reference stays; failed re-apply adds none"
        return {"size_mismatch_warned": True, "generic_allowed": True, "matching_32x32_quiet": True,
                "mapping_blocked": True, "lock_during_confirm_revalidated": True}


# --------------------------------------------------------------------------- main
def main():
    I18N.reload_catalogs()
    I18N.set_language("zh-CN")
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "screenshots").mkdir(parents=True, exist_ok=True)
    cases = [
        ("pure_required_data", case_pure_required_data),
        ("unit_case_folding", case_unit_case_folding),
        ("service_crud_persistence_source", case_service_crud_persistence_source),
        ("service_validation_atomic_write", case_service_validation_atomic_write),
        ("service_corrupt_and_duplicate_on_disk", case_service_corrupt_and_duplicate_on_disk),
        ("service_two_instance_conflicts", case_service_two_instance_conflicts),
        ("service_references_archive_delete", case_service_references_archive_delete),
        ("service_import_conflicts", case_service_import_conflicts),
        ("service_snapshots_board_independence", case_service_snapshots_board_independence),
        ("ui_empty_example_import", case_ui_empty_example_import),
        ("ui_save_apply_and_failure", case_ui_save_apply_and_failure),
        ("ui_locked_and_idle_board", case_ui_locked_and_idle_board),
        ("ui_estimation_versions", case_ui_estimation_versions),
        ("ui_search_favorites_recent_cache", case_ui_search_favorites_recent_cache),
        ("ui_narrow_scroll_screenshots", case_ui_narrow_scroll_screenshots),
        ("ui_archive_delete_card", case_ui_archive_delete_card),
        ("ui_conflict_resolution", case_ui_conflict_resolution),
        ("ui_json_import_export", case_ui_json_import_export),
        ("ui_binding_card_last_used", case_ui_binding_card_last_used),
        ("ui_ephemeral_once", case_ui_ephemeral_once),
        ("ui_language_catalogs", case_ui_language_catalogs),
        ("coverage_no_fabrication", case_coverage_no_fabrication),
        ("ui_size_and_mapping_guards", case_ui_size_and_mapping_guards),
    ]
    for name, fn in cases:
        note(name, fn)
        try:
            close_tracked()
        except Exception:
            pass
    failed = [k for k, v in RES.items() if not v["passed"]]
    env = {
        "python": platform.python_version(),
        "pyside6": PYSIDE_VERSION,
        "platform": platform.platform(),
        "qt_qpa_platform": os.environ.get("QT_QPA_PLATFORM", ""),
        "qt_qpa_fontdir": os.environ.get("QT_QPA_FONTDIR", ""),
        "language": I18N.current_language(),
        "window_sizes": ["1200x800 (wide)", "600x700 (narrow)", "880x650 (import dialog)"],
        "test_mode_qstandardpaths": True,
        "real_desktop": False,
    }
    fps = {}
    for rel in ("arrayreader/sensor_library.py", "arrayreader/calibration.py",
                "arrayreader/ui/sensor_library_ui.py", "arrayreader/i18n_data/zh-CN.json",
                "arrayreader/i18n_data/en-US.json"):
        fps[rel] = hashlib.sha256((SRC / rel).read_bytes()).hexdigest()
    shots = sorted(p.name for p in (OUT / "screenshots").glob("*.png"))
    summary = {
        "ok": not failed, "total": len(RES), "passed": len(RES) - len(failed), "failed": failed,
        "task": "工作台交互与传感器库01 / 04 传感器库",
        "version": "1.3.1 (not bumped, not packaged)",
        "environment": env, "source_fingerprints": fps,
        "screenshots": shots, "cases": RES,
        "coverage": {
            "pure_data": ["(100000,50)", "(10000,500)", "(2000,1000)", "10kΩ→500kPa",
                          "linear G 3333.333Ω≈750kPa", "1kΩ/200kΩ out of range", "PCHIP nodes/monotonic/range"],
            "service": ["schema_version", "stable UUID", "revisions/default", "normalized Ω/kPa",
                        "atomic write + validation", "write failure keeps old", "corrupt single skip",
                        "duplicate UUID on disk", "two-instance conflict", "archive/delete protection",
                        "references/query", "last-used hint", "portable JSON export/import",
                        "same name/data choices", "one-off snapshot", "no silent binding"],
            "ui": ["empty state/example not saved", "import preview/naming/save", "ambiguous unit confirm",
                   "save+apply", "saved-but-apply-failed message", "target token revalidation",
                   "lock rules/recording/replay", "idle board", "version select previews only",
                   "new revision points/method", "single resistance estimate", "log display no calc change",
                   "favorites/recent/search cache", "narrow list→detail→back + scroll/filter memory",
                   "archive/delete confirm & reference block", "conflict reload/save-as/cancel",
                   "binding card/last-used explicit follow", "save bound curve/replay save only",
                   "one-off apply not stored", "language switch keeps values"],
        },
    }
    (OUT / "result.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"ok": summary["ok"], "passed": summary["passed"], "total": summary["total"],
                      "failed": failed, "screenshots": shots}, ensure_ascii=False), flush=True)
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
