"ZH: 离线自检（--self-check）：无串行枚举，无硬件I/O。\n\n将 UTF-8 JSON 报告写入 AppLocalDataLocation，并且仅当所有内容都返回 0\n检查通过。  无头运行（QT_QPA_PLATFORM =屏幕外）。\n\nEN: Offline self-check (--self-check): no serial enumeration, no hardware I/O.\n\nWrites a UTF-8 JSON report to AppLocalDataLocation and returns 0 only when all\nchecks pass.  Runs headless (QT_QPA_PLATFORM=offscreen)."
from __future__ import annotations
from .i18n import tr as _tr

import json
import os
import platform
import sys
import tempfile
import time
from pathlib import Path

from .version import APP_NAME, APP_VERSION, PROTOCOL_VERSION


def _report_path():
    p = os.environ.get("ARRAYREADER_SELFCHECK_REPORT")
    if p:
        return Path(p)
    base = os.environ.get("LOCALAPPDATA")
    if not base:
        base = str(Path.home() / "AppData" / "Local")
    return Path(base) / "ArrayLab" / "ArrayReader" / "selfcheck_report.json"


def run_selfcheck(report_path=None) -> int:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    os.environ.setdefault("QT_QPA_FONTDIR", str(Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"))
    out = Path(report_path) if report_path else _report_path()
    out.parent.mkdir(parents=True, exist_ok=True)
    report = {"app": APP_NAME, "version": APP_VERSION, "protocol": PROTOCOL_VERSION,
              "python": platform.python_version(), "platform": platform.platform(),
              "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
              "tests": [], "ok": False}
    checks = []

    def add(name, fn):
        t0 = time.time()
        try:
            detail = fn()
            checks.append({"name": name, "ok": True, "detail": detail if detail is not None else "",
                           "seconds": round(time.time() - t0, 3)})
        except Exception as exc:
            import traceback
            checks.append({"name": name, "ok": False, "detail": f"{type(exc).__name__}: {exc}",
                           "trace": traceback.format_exc()[-2000:],
                           "seconds": round(time.time() - t0, 3)})

    try:
        from PySide6 import __version__ as pyside_version
        from PySide6.QtCore import qVersion
        report["pyside"] = pyside_version
        report["qt"] = qVersion()
    except Exception:
        pass

    try:
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance() or QApplication([])
        app.setOrganizationName("ArrayLab")
        app.setApplicationName("ArrayReader")
        report["qt_platform"] = app.platformName()
    except Exception as exc:
        report["fatal"] = f"Qt init failed: {exc}"
        out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
        return 1

    # ---- resources | ZH:  -  -  资源
    def c_resources():
        from . import resources
        from .theme_contract import BUILTIN_THEME_COUNT, BUILTIN_THEME_IDS
        from .ui.theme import tooltip_palette
        themes = resources.load_themes()
        missing = [tid for tid in BUILTIN_THEME_IDS if tid not in themes]
        assert not missing, f"built-in themes missing: {missing}"
        assert not resources.THEME_LOAD_ERRORS, f"theme load errors: {resources.THEME_LOAD_ERRORS[:3]}"
        # ZH: 校验 14 套内置主题的提示配色对比度（普通 ≥4.5，高对比 ≥7）且颜色为不透明 #RRGGBB。 
        # EN: Verify tooltip palette contrast for all 14 built-in themes (normal >=4.5, high contrast >=7) and opaque #RRGGBB colours.
        min_ratio = 99.0
        hc_min = 99.0
        for tid in BUILTIN_THEME_IDS:
            data = themes[tid]
            pal = tooltip_palette(data.get("colors", {}), data.get("kind", ""))
            target = 7.0 if pal["high_contrast"] else 4.5
            assert pal["contrast"] >= target, (tid, pal["contrast"], target)
            assert len(pal["bg"]) == 7 and len(pal["fg"]) == 7 and len(pal["border"]) == 7, (tid, pal)
            min_ratio = min(min_ratio, pal["contrast"])
            if pal["high_contrast"]:
                hc_min = min(hc_min, pal["contrast"])
        for n in ("dialogue.bin", "sim_2x3_both.bin", "sim_24x40_both.bin", "matrix_306.bin"):
            assert (resources.examples_dir() / n).exists(), n
        man = list(resources.manual_dir().glob("*.md"))
        assert len(man) >= 3, len(man)
        return {"themes": sorted(themes), "theme_count": len(themes), "expected_themes": BUILTIN_THEME_COUNT,
                "manual_md": len(man), "tooltip_min_contrast": round(min_ratio, 2),
                "tooltip_hc_min_contrast": round(hc_min, 2)}
    add("resources & themes", c_resources)

    # ---- R16 codec | ZH: ---- R16 编解码器
    def c_r16():
        from . import r16
        assert r16.encode_ohms(5_000_000) == 61200
        assert r16.encode_ohms(10_000_000) == 63200
        assert r16.encode_ohms(100_000_000) == 65000
        assert r16.encode_ohms(100_000_001) == r16.OVER_RANGE
        assert r16.encode_ohms(-1) == r16.INVALID
        assert r16.decode_ohms(0) == 0.0
        assert abs(r16.decode_ohms(65000) - 100_000_000) < 1e-6
        import math
        assert math.isnan(r16.decode_ohms(0xFFFD))
        assert len(r16.R16_LUT) == 65536
        assert r16.quality_of(0xFFFE) == "over_range" and r16.quality_of(0xFFFF) == "invalid"
        return "65001 valid codes, boundary & quality checks"
    add("R16 codec", c_r16)

    # ---- protocol vectors | ZH: ---- 协议向量
    def c_protocol():
        from . import protocol as P
        assert P.crc16(b"123456789") == 0x29B1
        assert len(P.encode_get_info(1).pack()) == 18
        assert P.encode_get_info(1).pack().hex().upper() == "A55A0101000000000100000000000000577B"
        assert len(P.encode_start(2, 123, 2, False, 1, 500000).pack()) == 30
        assert P.encode_get_temp(42).pack().hex().upper() == "A55A0107000000002A00000000000000FB59"
        from . import resources
        d = P.Stream().feed((resources.examples_dir() / "dialogue.bin").read_bytes())
        infos = [P.parse_info(f) for f in d if f.kind == P.INFO]
        assert infos and infos[0].rows == 12 and infos[0].cols == 12
        return f"{len(d)} frames decoded from dialogue.bin"
    add("protocol & shared vectors", c_protocol)

    # ---- semver | ZH: ---- 塞弗
    def c_semver():
        from .semver import compare, parse_semver
        assert compare("1.10.0", "1.9.9") == 1
        assert compare("1.3.0", "1.3.0-rc.1") == 1
        assert compare("1.2.0+build7", "1.2.0") == 0
        assert parse_semver("01.2.3") is None
        return "SemVer precedence"
    add("semver", c_semver)

    # ---- demos and bidirectional mapping | ZH: ---- 演示和双向映射
    def c_demo():
        from . import demo
        d = demo.load_demo(demo.demo_paths()[2])
        info = demo.check_demo(d)
        assert abs(info["r1c1"] - 4000) < 1e-6 and abs(info["r24c37"] - 9736) < 1e-6
        assert info["last3_quality"] == ["saturated", "over_range", "invalid"]
        assert info["direction_equal"] and info["sessions"] == 2
        return info
    add("bidirectional demo mapping", c_demo)

    # ---- calibration | ZH:  -  -  校准
    def c_calibration():
        from . import calibration as C
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "curve.csv"
            p.write_text("resistance_ohm,pressure_kpa\n1000,10\n2000,30\n4000,80\n8000,180\n", encoding="utf-8-sig")
            imp = C.parse_calibration(p)
            assert imp.curve.n == 4
            v, why = C.pressure_for_resistance(imp.curve, 2000.0, "pchip")
            assert v is not None and abs(v - 30) < 1e-6
            v2, why2 = C.pressure_for_resistance(imp.curve, 900.0, "pchip")
            assert v2 is None and bool(why2)
            bad = Path(td) / "bad.csv"
            bad.write_text("resistance_ohm,pressure_kpa\n1000,10\n2000,8\n4000,80\n", encoding="utf-8")
            try:
                C.parse_calibration(bad)
                raise AssertionError("non-monotonic curve accepted")
            except C.CalibrationError:
                pass
        return _tr("msg.7616062e1741")
    add("calibration", c_calibration)

    # ---- simulator -> engine -> record -> replay -> exports | ZH: ---- 模拟器 -> 引擎 -> 记录 -> 重放 -> 导出
    def c_engine():
        from . import recorder as R, simulator as S
        from .engine import Engine
        td = tempfile.TemporaryDirectory()
        e = Engine()
        try:
            vb = S.make_l1(roles=(1, 2))
            e.add_simulator(vb)
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline and not e.boards:
                e.tick(); time.sleep(0.002)
            assert len(e.boards) == 1, "simulator handshake"
            key = next(iter(e.boards))
            b = e.boards[key]
            assert b.app_version == "1.2.0" and b.hw_revision == "V1-mini"
            assert len(b.ports) == 2, b.ports
            assert b.temps and next(iter(b.temps.values())).status in (0, -1)
            ok, msg = e.start_capture(key, 2, True, 0)
            assert ok, msg
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline and b.frames_total < 1:
                e.tick(); time.sleep(0.002)
            assert b.latest_codes is not None and b.latest_codes.size == 144
            assert b.state == "idle", "single frame should auto stop"
            recdir = Path(td.name) / "rec1"
            ok, msg = e.start_capture(key, 2, False, 500000); assert ok, msg
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline and b.state != "capturing":
                e.tick(); time.sleep(0.002)
            assert b.state == "capturing"
            ok, path = e.start_recording(key, recdir); assert ok, path
            t1 = time.monotonic() + 0.4
            while time.monotonic() < t1:
                e.tick(); time.sleep(0.002)
            ok, _ = e.stop_capture(key); assert ok
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline and b.state != "idle":
                e.tick(); time.sleep(0.002)
            assert b.state == "idle", b.state
            rec = R.Recording(recdir)
            assert rec.n >= 50, rec.n
            assert rec.rows == 12 and rec.cols == 12
            assert rec.manifest["counts"]["gaps"] == 0
            csvp = Path(td.name) / "p.csv"
            R.export_point_csv(rec, 0, 0, csvp)
            assert csvp.stat().st_size > 100
            mat = Path(td.name) / "m.csv"
            R.export_matrix_csv(rec, 0, mat)
            assert mat.stat().st_size > 100
            return {"frames": rec.n, "single_ok": True,
                    "state_after_stop": b.state, "gaps": rec.manifest["counts"]["gaps"]}
        finally:
            e.shutdown()
            td.cleanup()
    add("sim handshake -> START -> DATA -> record -> replay/export", c_engine)

    # ---- heatmap widget paints without GL | ZH: ---- 热图小部件无需 GL 进行绘制
    def c_heatmap():
        from PySide6.QtWidgets import QApplication
        from .ui.widgets import HeatmapWidget
        from .ui.theme import load_all
        import numpy as np
        h = HeatmapWidget()
        h.resize(520, 360)
        h.set_theme(load_all()["graphite"]["colors"])
        h.set_data(np.arange(144, dtype=np.uint16) * 100 + 32000, 12, 12)
        h.show(); QApplication.processEvents()
        img = h.grab().toImage()
        assert img.width() > 200 and img.height() > 100
        assert not img.isNull()
        h.select(3, 4); assert (h.sel_r, h.sel_c) == (3, 4)
        assert h.selected_code() == (3 * 12 + 4) * 100 + 32000
        h.close()
        return {"size": [img.width(), img.height()]}
    add("heatmap widget (CPU paint)", c_heatmap)

    # ---- signed catalog & compatibility decision (ephemeral test key) | ZH: ---- 签署的目录和兼容性决定（临时测试密钥）
    def c_firmware():
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from . import firmware as F, firmware_pack as FP
        key = Ed25519PrivateKey.generate()
        pub = key.public_key().public_bytes_raw()
        trust = {"environment": "test", "keys": {"selftest": pub}}
        t = FP.build_target(model=1, board_id="L1", revision="V1-mini", version="1.3.0",
                            channel="stable", recommended=True, installable=False, geometry=[12, 12])
        payload = {"schema": 1, "generation": 1, "source_id": "selfcheck-test",
                   "expires_utc": "2099-01-01T00:00:00Z", "targets": [t], "revoked": []}
        env = FP.sign_catalog(payload, key, key_id="selftest", environment="test")
        _, obj = F.verify_envelope(env, trust)
        assert obj["targets"][0]["version"] == "1.3.0"
        dev = {"model": 1, "board_id": "L1", "hw_revision": "V1-mini", "rows": 12, "cols": 12,
               "map_id": 1, "protocol_major": 1, "host_version": APP_VERSION, "boot": 123,
               "app_version": "1.2.0", "version_state": "valid", "source": "sim"}
        dec = F.evaluate_version(dev, {"have_source": True, "checking": False, "catalog": obj})
        assert dec.state == "download_only" and bool(dec.text), dec
        tampered = json.loads(json.dumps(env))
        tampered["payload_b64"] = tampered["payload_b64"][:-4] + "AAAA"
        try:
            F.verify_envelope(tampered, trust); raise AssertionError("tampered envelope accepted")
        except F.TrustError:
            pass
        return dec.text
    add("firmware trust + version decision", c_firmware)

    # ---- UI smoke: build window, theme cycle, no hardware | ZH: ---- UI 烟雾：构建窗口、主题循环、无硬件
    def c_window():
        from PySide6.QtCore import QSettings, QTemporaryDir
        from PySide6.QtWidgets import QApplication
        from .ui.mainwindow import MainWindow
        from .theme_contract import BUILTIN_THEME_IDS
        td = QTemporaryDir()
        s = QSettings(td.path() + "/ui.ini", QSettings.IniFormat)
        w = MainWindow(s, auto_update_check=False, poll_update_close=False)
        w.resize(1280, 780)
        w.show()
        for i in range(3):
            QApplication.processEvents()
        for th in tuple(BUILTIN_THEME_IDS) + ("system",):
            w._apply_theme(th, persist=False)
            QApplication.processEvents()
            assert not w.grab().isNull()
        w.open_demo_named("sim_24x40_both.bin")
        QApplication.processEvents()
        w.heat.select(0, 0); w.refresh()
        assert "4.000" in w.hm_value.text()
        w.heat.select(23, 36); w.refresh()
        assert "9.736" in w.hm_value.text()
        w.close()
        return "window builds; 14 themes + system; demo values"
    add("window / theme cycle", c_window)

    report["tests"] = checks
    report["ok"] = all(c["ok"] for c in checks)
    report["finished_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    try:
        print(f"self-check {'PASS' if report['ok'] else 'FAIL'} -> {out}")
        for c in checks:
            print(("  OK  " if c["ok"] else " FAIL ") + c["name"] + ("" if c["ok"] else ": " + c["detail"]))
    except Exception:
        pass
    return 0 if report["ok"] else 1
