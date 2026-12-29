"""ZH: 反馈修复01 回归：仿真压力按真实时间推进、左栏图标随主题重绘、控件尺寸与边框统一、安装器任务默认不勾选。
EN: Feedback-fix-01 regression: time-based simulated pressure, theme-recoloured rail icons, unified control sizing/borders, and installer tasks defaulting to unchecked.

Run: python -B tests/test_feedback01_ui_sim.py (offscreen Qt, local simulator only).
"""
from __future__ import annotations

import json
import os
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
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(HERE))
OUT = ROOT / "08_验证" / "待复验" / "反馈修复01" / "host" / "evidence"

import numpy as np
from PySide6.QtWidgets import QApplication, QPushButton
from arrayreader import protocol as P
from arrayreader import r16
from arrayreader import simulator as S
from arrayreader.ui import theme as TH

import test_update_extensions02_ui as U
import test_update_extensions01_integration as T

APP = U.APP
RES = {}
THEMES = ("paper", "graphite", "lavender", "ocean", "contrast", "contrast-light")


def note(name, fn):
    "ZH: 运行一个用例并记录结果。\n\nEN: Run one case and record its result."
    try:
        RES[name] = {"passed": True, "detail": fn() or {}}
    except Exception as exc:
        RES[name] = {"passed": False, "error": type(exc).__name__ + ": " + str(exc),
                     "trace": traceback.format_exc()}


def _wave_frames(rate_mhz, end_us=300_000, origin=5_000_000):
    "ZH: 启动单个虚拟板并返回指定时长内的 DATA 帧。\n\nEN: Start one virtual board and return DATA frames within the requested window."
    board = S.make_l1(uid=bytes([0xA1]) * 12, roles=(1,), pattern="wave", boot=123,
                      app_version="1.2.0", next_sid=8)
    stream = P.Stream()
    stream.data_len = 2 * board.rows * board.cols
    board.feed(0, P.encode_start(1, board.boot, 2, False, 1, rate_mhz).pack(), now_us=origin)
    acks = stream.feed(board.take_output(0))
    assert any(f.kind == P.ACK for f in acks), "start ACK missing"
    board.poll(origin + end_us)
    frames = stream.feed(board.take_output(0))
    assert stream.bad_crc == 0 and stream.bad_header == 0, (stream.bad_crc, stream.bad_header)
    data = [f for f in frames if f.kind == P.DATA]
    return board, {f.us - origin: f.payload for f in data}


def _ohms(payload):
    "ZH: 将一帧 DATA 负载解码为电阻矩阵。\n\nEN: Decode one DATA payload into a resistance matrix."
    codes = np.frombuffer(payload, dtype="<u2")
    return r16.R16_LUT[codes]


def test_wave_time_based():
    "ZH: 500 Hz 与 10 Hz 在同一绝对采样时刻相位相同；10 Hz 相邻帧压力差显著更大，速率跟随真实时间。\n\nEN: 500 Hz and 10 Hz share phase at equal absolute timestamps; 10 Hz adjacent frames change much more, so the rate follows real time."
    hi_board, hi = _wave_frames(500_000)
    lo_board, lo = _wave_frames(10_000)
    assert len(hi) == 150 and len(lo) == 3, (len(hi), len(lo))
    for stamp in (200_000, 300_000):
        assert stamp in hi and stamp in lo, (stamp, sorted(hi)[-3:], sorted(lo))
        assert hi[stamp] == lo[stamp], "same absolute time must produce the same pressure/phase"
    hi_delta = float(np.nanmean(np.abs(_ohms(hi[200_000]) - _ohms(hi[198_000]))))
    lo_delta = float(np.nanmean(np.abs(_ohms(lo[200_000]) - _ohms(lo[100_000]))))
    ratio = lo_delta / hi_delta if hi_delta > 0 else float("inf")
    assert hi_delta > 0 and ratio > 10.0, (hi_delta, lo_delta, ratio)
    assert hi_board.sample_index == 150 and lo_board.sample_index == 3
    return {"same_phase_at_us": [200000, 300000], "frames": [len(hi), len(lo)],
            "mean_abs_delta_ohm": [round(hi_delta, 3), round(lo_delta, 3)],
            "low_vs_high_delta_ratio": round(ratio, 2)}


def _icon_luma(button):
    "ZH: 计算按钮图标不透明像素的平均亮度。\n\nEN: Mean luminance of opaque pixels in a button icon."
    sizes = button.icon().availableSizes()
    size = sizes[-1] if sizes else None
    pm = button.icon().pixmap(size) if size is not None else button.icon().pixmap(21, 21)
    img = pm.toImage()
    vals = []
    for y in range(img.height()):
        for x in range(img.width()):
            c = img.pixelColor(x, y)
            if c.alpha() > 32:
                vals.append((c.red() + c.green() + c.blue()) / 3.0)
    assert vals, "icon rendered no opaque pixels"
    return sum(vals) / len(vals)


def _hex_luma(value):
    "ZH: 计算 #RGB/#RRGGBB 亮度。\n\nEN: Luminance of #RGB/#RRGGBB."
    s = str(value).lstrip("#")
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    return (int(s[0:2], 16) + int(s[2:4], 16) + int(s[4:6], 16)) / 3.0


def test_theme_icons_and_controls():
    "ZH: 六主题下左栏全部图标跟随 text 色重绘，顶部按钮高度一致，组合框高度一致。\n\nEN: In all six themes every rail icon follows the text colour, and top buttons plus combos share heights."
    with tempfile.TemporaryDirectory() as td:
        w, qs, svc, mgr = U.make_win(Path(td))
        try:
            rails = list(w.rail_buttons) + [w.rail_extensions, w.rail_settings]
            assert len(rails) == 11, len(rails)
            # ZH: 新工作台顶栏只保留品牌、搜索与布局/运行保护；旧主题/帮助/记录按钮不常驻。 EN: The new workbench top bar keeps brand, search and layout/runtime protection only; legacy Theme/Help/Record buttons never stay there.
            legacy = ["main_btn", "stop_all_btn", "record_btn", "theme_btn", "help_btn", "sb_theme"]
            names = ["logo_btn", "search_btn", "side_toggle_btn", "output_toggle_btn", "top_more_btn"]
            combos = ["mode_combo", "rate_combo", "dir_combo", "log_filter"]
            rows = {}
            for theme in THEMES:
                w._apply_theme(theme, persist=False)
                T.pump(timeout=0.12)
                text_color = w.colors.get("text", "#222222")
                expected = _hex_luma(text_color)
                for btn in rails:
                    assert btn.property("icon_name"), "rail button lacks icon_name: " + str(btn.objectName())
                lumas = [_icon_luma(btn) for btn in rails]
                for value in lumas:
                    assert abs(value - expected) <= 20.0, (theme, text_color, round(value, 1), round(expected, 1))
                if theme == "graphite":
                    assert min(lumas) > 170, lumas
                if theme == "paper":
                    assert max(lumas) < 90, lumas
                assert all(not getattr(w, n).isVisible() for n in legacy), (theme, {n: getattr(w, n).isVisible() for n in legacy})
                visible_names = [n for n in names if getattr(w, n).isVisible()]
                assert len(visible_names) >= 3, (theme, visible_names)
                heights = [getattr(w, n).height() for n in visible_names]
                assert max(heights) - min(heights) <= 1, (theme, dict(zip(visible_names, heights)))
                assert 24 <= min(heights) and max(heights) <= 34, (theme, heights)
                combo_heights = [getattr(w, n).height() for n in combos]
                assert max(combo_heights) - min(combo_heights) <= 1, (theme, dict(zip(combos, combo_heights)))
                border = TH._mix_hex(w.colors.get("border"), w.colors.get("weak"), 0.45)
                qss = TH.stylesheet(w.colors)
                assert "dashed" not in qss, theme
                assert "QTreeWidget:focus" not in qss, theme
                assert "QComboBox" in qss and ("border:1px solid " + border) in qss, (theme, border)
                assert border != w.colors.get("panel"), (theme, border)
                rows[theme] = {"rail_luma_min": round(min(lumas), 1), "rail_luma_max": round(max(lumas), 1),
                               "expected_text_luma": round(expected, 1), "top_heights": heights, "top_controls": visible_names,
                               "combo_heights": combo_heights, "input_border": border}
            return rows
        finally:
            T.close_window(w)


def test_installer_desktop_task_not_inherited():
    "ZH: 安装器不继承上次任务选择，桌面快捷方式/改语言任务均保持 unchecked 且不再用 Tasks Check（避免早期展开 {app}）；交互界面使用原生独立 TNewCheckBox 并隐藏 TasksList。\n\nEN: The installer does not inherit previous tasks; desktop-shortcut and change-language tasks stay unchecked without Tasks Check (no early {app} expansion); the interactive UI uses native independent TNewCheckBox controls and hides TasksList."
    iss = (SRC / "installer" / "ArrayReader.iss").read_text(encoding="utf-8")
    lines = iss.splitlines()
    code_nc = "\n".join(l for l in iss.split("[Code]", 1)[-1].splitlines() if not l.strip().startswith("//"))
    assert "UsePreviousTasks=no" in iss and "UsePreviousTasks=yes" not in iss
    desktop = [ln for ln in lines if ln.strip().startswith("Name: \"desktopicon\"")]
    assert len(desktop) == 1 and "Flags: unchecked" in desktop[0] and "Check:" not in desktop[0], desktop
    lang = [ln for ln in lines if ln.strip().startswith("Name: \"changelanguage\"")]
    assert len(lang) == 1 and "Flags: unchecked" in lang[0] and "Check:" not in lang[0], lang
    assert "ShouldSkipPage" not in code_nc and "IsUpgrade" not in code_nc and "Check: IsUpgrade" not in iss
    assert "WizardForm.TasksList.Visible := False" in iss and "WizardForm.TasksList.TabStop := False" in iss
    assert iss.count("TNewCheckBox.Create(WizardForm.SelectTasksPage)") == 2
    assert "DesktopCheck.OnClick := @DesktopCheckClick" in iss and "LanguageCheck.OnClick := @LanguageCheckClick" in iss
    assert "WizardIsTaskSelected('desktopicon')" in iss and "WizardIsTaskSelected('changelanguage')" in iss
    assert "not inherited from a previous installation" in (SRC / "installer" / "README.md").read_text(encoding="utf-8")
    return {"use_previous_tasks": "no", "desktopicon": "unchecked; no Check", "changelanguage": "unchecked; no Check; cleared on non-upgrade/cross-folder", "native_checkboxes": 2, "tasks_list_hidden": True}


def main():
    "ZH: 创建证据目录、运行用例并写出 JSON 结果。\n\nEN: Create the evidence directory, run cases and write a JSON result."
    OUT.mkdir(parents=True, exist_ok=True)
    for name, fn in (("wave_time_based_rate_independent", test_wave_time_based),
                     ("theme_icons_and_control_sizes", test_theme_icons_and_controls),
                     ("installer_desktop_task_not_inherited", test_installer_desktop_task_not_inherited)):
        note(name, fn)
    ok = all(v["passed"] for v in RES.values())
    out = {"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES), "results": RES}
    (OUT / "feedback01_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"],
                      "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
