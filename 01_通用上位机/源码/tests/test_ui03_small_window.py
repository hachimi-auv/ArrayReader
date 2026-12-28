"""ZH: UI优化03 附加小窗修整回归：后台采集与演示/记录回放并存的停止按钮长短标签、真实 STOP 命令，以及 520×360/480 热图底部按高度重排、色标单位与详情说明。

EN: UI optimization 03 small-window addendum regression: long/short Stop labels and real STOP commands while background capture coexists with demo/record playback, plus height-based heatmap footer reflow, colour units and detail note at 520x360/480.
"""
from __future__ import annotations
import json, os, sys, time, traceback
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
OUT = ROOT / "08_验证" / "待复验" / "UI优化03" / "small_host" / "evidence"
sys.path.insert(0, str(SRC)); sys.path.insert(0, str(HERE))
from PySide6.QtCore import Qt, QPoint
from PySide6.QtGui import QFont, QFontMetrics
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton
import test_ui01_workspace as T
from test_ui03_rework import _top_state, _stop_counts, _stop_delta
from arrayreader.ui import mainwindow as UI
from arrayreader import demo, i18n, resources
APP = QApplication.instance() or QApplication([])
RES = {}


def note(name, fn):
    "ZH: 运行一个 UI03 小窗修整用例并记录结果。 EN: Run one UI03 small-window addendum case and record its result."
    try:
        RES[name] = {"passed": True, "detail": fn() or {}}
    except Exception as exc:
        RES[name] = {"passed": False, "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()[-2600:]}
    print(name, RES[name]["passed"], (RES[name].get("error") or ""), flush=True)


def _rw(w, wd):
    "ZH: 返回控件在窗口坐标中的矩形 [x, y, w, h]。 EN: Return a widget rectangle [x, y, w, h] in window coordinates."
    p = wd.mapTo(w, QPoint(0, 0))
    g = wd.geometry()
    return [p.x(), p.y(), g.width(), g.height()]


def _overlap(a, b, tol=0):
    "ZH: 两个 [x, y, w, h] 矩形是否相交（可按容差缩小）。 EN: Whether two [x, y, w, h] rectangles intersect (optionally shrunk by tolerance)."
    return (a[0] < b[0] + b[2] - tol and b[0] < a[0] + a[2] - tol and
            a[1] < b[1] + b[3] - tol and b[1] < a[1] + a[3] - tol)


def _inside(r, outer, tol=1):
    "ZH: 判断矩形是否位于外框内（允许指定像素容差）。 EN: Whether a rectangle lies inside an outer rectangle (within the given pixel tolerance)."
    return (r[0] >= outer[0] - tol and r[1] >= outer[1] - tol and
            r[0] + r[2] <= outer[0] + outer[2] + tol and r[1] + r[3] <= outer[1] + outer[3] + tol)


def _top_problems(t):
    "ZH: 汇总顶栏重叠、越界和文字裁切问题。 EN: Collect top-bar overlap, out-of-bounds and clipped-text issues."
    return list(t["overlaps"]) + list(t["outside"]) + [i["name"] for i in t["items"] if i["clipped"]]


def _layout(h, width, height, lang, side=False, log=None, inspect=None):
    "ZH: 设置语言、窗口尺寸与侧栏/日志/详情状态并等待布局和刷新完成。 EN: Set language, window size and sidebar/log/details state, then wait for layout and refresh."
    w = h.w
    w.set_language(lang, persist=False)
    w.resize(width, height)
    w._side_override = side; w._log_override = log; w._inspect_override = inspect
    w._arrange(); h.pump(0.14); w.refresh(); h.pump(0.1)


def _demo_fixture(h):
    "ZH: 准备浅紫双板采集、选中第一块板并打开离线演示。 EN: Prepare lavender dual-board capture, select the first board and open the offline demo."
    w = h.w
    w._apply_theme("lavender", persist=False)
    for b in h.boards:
        T.start_capture(h, b)
    w._select_board(h.boards[0].key); w._set_page(UI.PAGE_HEAT)
    w._load_demo(demo.load_demo(resources.examples_dir() / "dialogue.bin")); h.pump(0.16)


def _click_log(h, expand):
    "ZH: 用真实鼠标点击展开或收起日志面板并等待布局完成。 EN: Expand or collapse the log panel with a real mouse click and wait for layout."
    w = h.w
    if expand:
        assert w.logbar.isVisible() and not w.logframe.isVisible(), "log bar must be collapsed before expanding"
        QTest.mouseClick(w.log_show_btn, Qt.LeftButton, Qt.NoModifier, w.log_show_btn.rect().center())
    else:
        assert w.logframe.isVisible() and not w.logbar.isVisible(), "log panel must be expanded before collapsing"
        collapse = next((b for b in w.logframe.findChildren(QPushButton)
                         if b.accessibleName() == i18n.tr("ui.log.collapse_panel")), None)
        assert collapse is not None, "collapse log button missing"
        QTest.mouseClick(collapse, Qt.LeftButton, Qt.NoModifier, collapse.rect().center())
    h.pump(0.18); w.refresh(); h.pump(0.08)


def _click_details(h):
    "ZH: 用真实鼠标点击热图摘要行“详情”按钮并等待布局完成。 EN: Click the heatmap summary-row Details button with a real mouse event and wait for layout."
    w = h.w; btn = w.hm_inspect_toggle
    QTest.mouseClick(btn, Qt.LeftButton, Qt.NoModifier, btn.rect().center())
    h.pump(0.18); w.refresh(); h.pump(0.08)


def _set_scale(h, data):
    "ZH: 切换热图色标到指定数据值并等待刷新。 EN: Switch the heatmap colour scale to the given data value and wait for refresh."
    w = h.w
    idx = w.hm_scale.findData(data)
    assert idx >= 0, ("scale missing", data)
    w.hm_scale.setCurrentIndex(idx)
    h.pump(0.14); w.refresh(); h.pump(0.06)


def _paint_metrics(w):
    "ZH: 返回热图内 8pt 绘制文字所需的字体度量。 EN: Return font metrics for the 8pt text painted inside the heatmap."
    f = QFont(w.heat.font()); f.setPointSize(8)
    return QFontMetrics(f)


def _assert_painted_footer(w, expected_scale, compact):
    "ZH: 核对色标、单位、范围与坏点绘制矩形均在热图控件内，文字宽度不越出控件且各绘制块不相交。 EN: Verify colour bar, unit, range and bad-pixel draw rectangles stay inside the heat widget, text widths stay within the widget and painted blocks do not intersect."
    heat = w.heat; hw, hh = heat.width(), heat.height()
    fm = heat.footer_metrics()
    assert fm["bad_in_footer"] is compact, (fm["bad_in_footer"], compact)
    assert fm["bottom"] == (20 if compact else 34), fm["bottom"]
    expected_unit = "Ω" if expected_scale == "linear" else "Ω · log"
    assert fm["unit"]["text"] == expected_unit, (fm["unit"]["text"], expected_unit)
    paint_fm = _paint_metrics(w)
    boxes = [("bar", fm["bar"]), ("unit", fm["unit"]["rect"]), ("hi", fm["hi"]["rect"]), ("lo", fm["lo"]["rect"])]
    texts = {"unit": fm["unit"], "hi": fm["hi"], "lo": fm["lo"]}
    if compact:
        assert fm["bad"] is None, fm["bad"]
    else:
        assert fm["bad"] is not None, "regular mode must paint bad-pixel count inside the widget"
        boxes.append(("bad", fm["bad"]["rect"])); texts["bad"] = fm["bad"]
    for name, (x, y, bw, bh) in boxes:
        assert x >= -0.6 and y >= -0.6 and x + bw <= hw + 0.6 and y + bh <= hh + 0.6, (name, (x, y, bw, bh), (hw, hh))
    for name, item in texts.items():
        txt = item["text"]
        assert txt, (name, txt)
        if name != "bad":
            assert "Ω" in txt, (name, txt)
        x, y, bw, bh = item["rect"]
        adv = paint_fm.horizontalAdvance(txt)
        assert x + adv <= hw + 1, (name, txt, adv, x, hw)
        assert adv <= bw + 1, (name, txt, adv, bw)
    names = [n for n, _ in boxes]
    for i in range(len(boxes)):
        for j in range(i + 1, len(boxes)):
            a = boxes[i][1]; b = boxes[j][1]
            if names[i] == "bar" or names[j] == "bar":
                continue
            assert not _overlap(a, b), (names[i], names[j], a, b)
    return {"boxes": {n: list(r) for n, r in boxes}, "texts": {n: dict(t) for n, t in texts.items()},
            "advances": {n: paint_fm.horizontalAdvance(t["text"]) for n, t in texts.items()},
            "widget": [hw, hh], "bottom": fm["bottom"], "bad_in_footer": fm["bad_in_footer"]}


def _check_footer_state(h, lang, tag, compact, log_on, inspect_on, expected_scale):
    "ZH: 核对一个 520×360/480 热图底部状态的布局、坏点区域、日志/详情、色标单位与矩阵说明。 EN: Verify layout, bad-pixel area, logs/details, colour units and matrix note for one 520x360/480 heatmap footer state."
    w = h.w; en = lang == "en-US"
    expected_cap = "12×12 · Logical row first · Simulated" if en else "12×12 · 逻辑行优先 · 模拟"
    expected_bad = "Bad pixels 3" if en else "坏点 3"
    if compact:
        assert 0 < w.heat.height() < UI.HEAT_FOOTER_COMPACT_BELOW, (tag, w.heat.height())
    else:
        assert w.heat.height() >= UI.HEAT_FOOTER_COMPACT_BELOW, (tag, w.heat.height())
    assert bool(w.logframe.isVisible()) is log_on and bool(w.logbar.isVisible()) is (not log_on), (tag, w.logframe.isVisible(), w.logbar.isVisible())
    assert bool(w.hm_inspect_scroll.isVisible()) is inspect_on, (tag, w.hm_inspect_scroll.isVisible())
    assert w.heat.scale == expected_scale, (tag, w.heat.scale, expected_scale)
    assert w.hm_scale.currentData() == expected_scale, (tag, w.hm_scale.currentData())
    assert "Ω" in w.hm_scale.currentText(), (tag, w.hm_scale.currentText())
    top = _top_state(w); probs = _top_problems(top)
    assert not probs, (tag, probs)
    pg = w.stack.currentWidget(); page = _rw(w, pg); heat_r = _rw(w, w.heat)
    assert _inside(heat_r, page, 1), (tag, "heat outside page", heat_r, page)
    controls = [("scale", _rw(w, w.hm_scale)), ("lock", _rw(w, w.hm_lock))]
    if w.hm_bad.isVisible(): controls.append(("bad", _rw(w, w.hm_bad)))
    if w.hm_caption.isVisible(): controls.append(("caption", _rw(w, w.hm_caption)))
    for name, r in controls:
        assert _inside(r, page, 1), (tag, name, "outside page", r, page)
    for i in range(len(controls)):
        for j in range(i + 1, len(controls)):
            assert not _overlap(controls[i][1], controls[j][1]), (tag, controls[i], controls[j])
    controls_top = min(r[1] for _, r in controls)
    assert heat_r[1] + heat_r[3] <= controls_top, (tag, "heat overlaps controls", heat_r, controls)
    painted = _assert_painted_footer(w, expected_scale, compact)
    if inspect_on:
        insp_r = _rw(w, w.hm_inspect_scroll)
        assert _inside(insp_r, page, 1), (tag, "inspector outside page", insp_r, page)
        assert not _overlap(insp_r, heat_r), (tag, "inspector overlaps heat", insp_r, heat_r)
    else:
        insp_r = None
    assert getattr(w, "_heat_compact", None) is compact, (tag, getattr(w, "_heat_compact", None), compact)
    assert w.hm_caption.text() == expected_cap, (tag, w.hm_caption.text(), expected_cap)
    assert w.hm_caption.toolTip() == expected_cap, (tag, w.hm_caption.toolTip())
    if compact:
        assert w.hm_bad.isVisible() and not w.hm_caption.isVisible(), (tag, w.hm_bad.isVisible(), w.hm_caption.isVisible())
        assert w.hm_bad.text() == expected_bad, (tag, w.hm_bad.text(), expected_bad)
        assert w.hm_bad.accessibleName() == expected_bad, (tag, w.hm_bad.accessibleName())
        bad_adv = w.hm_bad.fontMetrics().horizontalAdvance(expected_bad)
        assert bad_adv <= w.hm_bad.width() + 1, (tag, "bad label clipped", bad_adv, w.hm_bad.width())
        assert w.hm_matrix_note.text() == expected_cap, (tag, w.hm_matrix_note.text())
        assert expected_cap in w.hm_inspect_toggle.toolTip(), (tag, w.hm_inspect_toggle.toolTip())
        if inspect_on:
            assert w.hm_matrix_note.isVisible(), (tag, "matrix note must be visible in details")
            note_r = _rw(w, w.hm_matrix_note)
            assert _inside(note_r, insp_r, 1), (tag, "matrix note outside details viewport", note_r, insp_r)
            note_adv = w.hm_matrix_note.fontMetrics().horizontalAdvance(expected_cap)
            assert note_adv <= w.hm_matrix_note.width() + 1, (tag, "matrix note clipped", note_adv, w.hm_matrix_note.width())
        else:
            assert not w.hm_matrix_note.isVisible(), (tag, "matrix note should hide with closed details")
            note_r = None
        bad_area = {"kind": "footer_label", "rect": _rw(w, w.hm_bad), "text": w.hm_bad.text(),
                    "advance": bad_adv, "width": w.hm_bad.width()}
        assert "bad" not in painted["boxes"], painted["boxes"]
    else:
        assert not w.hm_bad.isVisible() and w.hm_caption.isVisible(), (tag, w.hm_bad.isVisible(), w.hm_caption.isVisible())
        assert "bad" in painted["boxes"], painted["boxes"]
        assert not w.hm_matrix_note.isVisible(), (tag, "matrix note should only show in compact mode")
        assert w.hm_inspect_toggle.toolTip() == i18n.tr("ui.heat.details_tip"), (tag, w.hm_inspect_toggle.toolTip())
        br = w.heat.footer_metrics()["bad"]["rect"]
        bwin = [heat_r[0] + br[0], heat_r[1] + br[1], br[2], br[3]]
        assert _inside(bwin, heat_r, 1), (tag, "painted bad rect outside heat", bwin, heat_r)
        for name, r in controls:
            assert not _overlap(bwin, r), (tag, "painted bad rect overlaps " + name, bwin, r)
        paint_fm = _paint_metrics(w)
        bad_area = {"kind": "painted", "rect": bwin, "text": expected_bad,
                    "advance": paint_fm.horizontalAdvance(expected_bad), "width": br[2]}
        note_r = None
    return {"tag": tag, "lang": lang, "window": [w.width(), w.height()], "log": log_on, "inspect": inspect_on,
            "scale": expected_scale, "compact": compact, "heat_rect": heat_r, "page": page, "logframe": _rw(w, w.logframe) if log_on else None,
            "logbar": _rw(w, w.logbar) if not log_on else None, "inspect_rect": insp_r, "controls": controls,
            "bad_area": bad_area, "caption_visible": w.hm_caption.isVisible(), "caption_rect": _rw(w, w.hm_caption) if w.hm_caption.isVisible() else None,
            "caption_tooltip": w.hm_caption.toolTip(), "details_tooltip": w.hm_inspect_toggle.toolTip(),
            "matrix_note": {"text": w.hm_matrix_note.text(), "visible": w.hm_matrix_note.isVisible(), "rect": note_r},
            "painted": painted, "top_issues": probs}


def test_background_capture_demo_stop_labels_and_widths():
    "ZH: 在浅紫英文/中文、双板后台采集与离线演示并存、侧栏收起时检查 520/540/560/580/600/800 宽度：长短标签按实测宽度切换、无裁切/重叠/越界，来源为目标尾号与停止清楚，提示与无障碍名保留完整后台采集含义；点击短标签只停当前板且不退出演示；退出演示后普通停止标签恢复。 EN: Across 520/540/560/580/600/800 with lavender zh/en, dual background captures plus offline demo and hidden sidebar, verify measured long/short labels match width with no clipping/overlap/outside, source, target tail and Stop stay clear, tooltip/accessibility keep the full background-acquisition meaning; clicking the short label stops only the current board without exiting demo, and the ordinary Stop label returns after leaving demo."
    h = T.Harness(2); w = h.w
    try:
        _demo_fixture(h)
        b1, b2 = h.boards
        widths = (520, 540, 560, 580, 600, 800)
        rows = []
        for lang in ("en-US", "zh-CN"):
            for width in widths:
                _layout(h, width, 480, lang, side=False)
                t = _top_state(w); probs = _top_problems(t)
                assert not probs, (lang, width, probs)
                m = next(i for i in t["items"] if i["name"] == "main_btn")
                text = w.main_btn.text()
                assert "#9191" in text and ("Stop" in text or "停止" in text), (lang, width, text)
                if lang == "en-US":
                    if width <= 580:
                        assert text == "Stop #9191 (BG)", (width, text)
                    elif width < 700:
                        assert text == "Stop · #9191(Background acquisition)", (width, text)
                    else:
                        assert text == "Stop · L1 #9191(Background acquisition)", (width, text)
                else:
                    assert text.startswith("停止") and "后台采集" in text, (width, text)
                target_text = next(i for i in t["items"] if i["name"] == "cur_label")["text"]
                assert "#9191" in target_text and (("Target" in target_text) if lang == "en-US" else ("目标" in target_text)), (lang, width, target_text)
                assert w.badge.text() in ("Demo", "演示"), (lang, width, w.badge.text())
                assert "stop_all_btn" in {i["name"] for i in t["items"]}, (lang, width, "Stop All missing")
                assert m["enabled"] and w.main_btn.isEnabled(), (lang, width, "background Stop disabled")
                assert m["width"] >= m["size_hint_width"], (lang, width, "main under width", m["width"], m["size_hint_width"])
                adv = w.main_btn.fontMetrics().horizontalAdvance(text)
                assert adv <= m["width"], (lang, width, "main text advance exceeds width", adv, m["width"])
                for label, value in (("tooltip", w.main_btn.toolTip()), ("accessible", w.main_btn.accessibleName())):
                    if lang == "en-US":
                        assert "Background acquisition" in value, (lang, width, label, value)
                    else:
                        assert "后台采集" in value, (lang, width, label, value)
                    assert "#9191" in value and "L1 V1-mini" in value, (lang, width, label, value)
                rows.append({"lang": lang, "width": width, "text": text, "rect": m["window_rect"], "width_px": m["width"],
                             "required": m["required_width"], "size_hint": m["size_hint_width"], "text_advance": adv,
                             "target": next(i for i in t["items"] if i["name"] == "cur_label")["text"],
                             "badge": w.badge.text(), "hidden": t["hidden"], "top_more": t["top_more_menu"],
                             "tooltip": w.main_btn.toolTip(), "accessible_name": w.main_btn.accessibleName()})
        # ZH: 520 宽度下的“更多”仍可发现所有被收起的常规动作。 EN: More at 520 still exposes every hidden regular action.
        _layout(h, 520, 480, "en-US", side=False)
        top = _top_state(w)
        menu = w._build_top_more_menu()
        labels = [a.text() for a in menu.actions()]
        enabled_labels = [a.text() for a in menu.actions() if a.isEnabled()]
        assert {"Start", "Record", "Theme"} <= set(labels) and any("Help" in s for s in labels), labels
        assert "Record" not in enabled_labels, "Recording must stay unavailable while a replay/demo is open"
        assert "help" in top["hidden"] and w.help_btn.isVisible() is False, top["hidden"]
        # ZH: 热切换语言后短标签/完整提示同步更新，再次切回英文仍不裁切。 EN: Hot language switch updates the short label/tooltip, and switching back keeps it unclipped.
        w.set_language("zh-CN", persist=False); h.pump(0.14); w.refresh(); h.pump(0.08)
        assert w.main_btn.text().startswith("停止") and "后台采集" in w.main_btn.toolTip() and not _top_problems(_top_state(w)), w.main_btn.text()
        w.set_language("en-US", persist=False); h.pump(0.14); w.refresh(); h.pump(0.08)
        assert w.main_btn.text() == "Stop #9191 (BG)" and not _top_problems(_top_state(w)), w.main_btn.text()
        # ZH: 侧栏展开状态也需按同一实测规则不裁切。 EN: The expanded-sidebar state must also pass the same measured no-clipping rule.
        _layout(h, 520, 480, "en-US", side=True)
        assert not _top_problems(_top_state(w)), _top_problems(_top_state(w))
        # ZH: 点击当前短标签：只向当前板 owner 端口发一次 STOP，另一板继续采集，演示保持打开且仍显示演示徽标。 EN: Clicking the current short label sends one STOP only to the current owner port, the other board keeps capturing, and demo stays open with the Demo badge.
        _layout(h, 520, 480, "en-US", side=False)
        assert w.main_btn.text() == "Stop #9191 (BG)", w.main_btn.text()
        owner1 = b1.session.owner_port; before = _stop_counts(h)
        QTest.mouseClick(w.main_btn, Qt.LeftButton, Qt.NoModifier, w.main_btn.rect().center())
        assert h.wait(lambda: b1.state not in ("capturing", "waiting_first", "starting", "stopping", "stop_unconfirmed"), 4.0), (b1.state, b1.last_error)
        delta = _stop_delta(before, _stop_counts(h))
        assert delta == {owner1: 1}, (delta, owner1)
        assert b2.state == "capturing" and w.demo is not None and w.recording is None, (b2.state, w.demo is not None, w.recording)
        h.pump(0.2); w.refresh(); h.pump(0.1)
        assert w.badge.text() == "Demo" and w.demo is not None, (w.badge.text(), w.demo is not None)
        assert getattr(w, "_main_bg_variants", None) is None, "background label variants must clear after background capture stops"
        # ZH: 重启后台采集并退出演示，普通停止标签恢复且不再带后台文案。 EN: Restart background capture, leave demo, and the ordinary Stop label returns without background copy.
        assert h.e.start_capture(b1.key, 2, False, 10000)[0]
        assert h.wait(lambda: b1.state == "capturing" and b1.session is not None, 4.0), (b1.state, b1.last_error)
        h.pump(0.15)
        w._exit_replay(); h.pump(0.16); w.refresh(); h.pump(0.1)
        t = _top_state(w); m = next(i for i in t["items"] if i["name"] == "main_btn")
        assert not _top_problems(t), _top_problems(t)
        assert m["text"] == "Stop · #9191", (m["text"], m["width"], m["required_width"])
        return {"rows": rows, "more_labels_520": labels, "click_stop_delta": delta, "after_stop_states": [b1.state, b2.state],
                "demo_kept": True, "normal_label_after_exit": m["text"], "normal_main_rect": m["window_rect"]}
    finally:
        h.close()


def test_recording_playback_background_capture_small_widths():
    "ZH: 记录回放期间后台采集在 520 与 800 宽度同样切换短/长标签并保留完整提示；用完整长标签真实点击只停当前板、保留回放，不把回放误标成演示。 EN: With background capture during record playback at 520/800, the label switches short/long with the full tooltip; a real click on the full label stops only the current board, keeps playback open, and does not mislabel the replay as demo."
    h = T.Harness(2); w = h.w
    try:
        w._apply_theme("lavender", persist=False)
        b1, b2 = h.boards
        for b in h.boards: T.start_capture(h, b)
        w._select_board(b1.key); w._set_page(UI.PAGE_HEAT)
        recdir = Path(h.td.name) / "small_recording"
        assert h.e.start_recording(b1.key, recdir)[0], "start_recording failed"
        assert h.wait(lambda: b1.recorder is not None and b1.recorder.n > 8, 5.0), "recording produced too few frames"
        assert h.e.stop_recording(b1.key)[0], "stop_recording failed"
        h.pump(0.12)
        assert b1.recorder is None and b1.state == "capturing" and b2.state == "capturing", (b1.recorder, b1.state, b2.state)
        assert w._load_recording(recdir), "load recording failed"
        h.pump(0.2)
        assert w.recording is not None and w.demo is None and b1.state == "capturing" and b2.state == "capturing"
        rows = []
        for lang in ("en-US", "zh-CN"):
            for width in (520, 800):
                _layout(h, width, 480, lang, side=False)
                t = _top_state(w); probs = _top_problems(t)
                assert not probs, (lang, width, probs)
                m = next(i for i in t["items"] if i["name"] == "main_btn")
                text = w.main_btn.text()
                assert "#9191" in text and ("Stop" in text or "停止" in text), (lang, width, text)
                if width <= 580:
                    assert ("BG" in text or "后台" in text), (lang, width, text)
                else:
                    assert ("Background acquisition" in text or "后台采集" in text), (lang, width, text)
                assert w.badge.text() in (("Playback", "Replay") if lang == "en-US" else ("回放",)), (lang, width, w.badge.text())
                for value in (w.main_btn.toolTip(), w.main_btn.accessibleName()):
                    assert "演示或回放" in value if lang == "zh-CN" else "demo or playback" in value, (lang, width, value)
                    assert "#9191" in value and "L1 V1-mini" in value, (lang, width, value)
                assert m["width"] >= m["size_hint_width"], (lang, width, m["width"], m["size_hint_width"])
                rows.append({"lang": lang, "width": width, "text": text, "rect": m["window_rect"], "width_px": m["width"],
                             "required": m["required_width"], "badge": w.badge.text(), "tooltip": w.main_btn.toolTip()})
        # ZH: 在 800 宽用完整长标签点击，验证 STOP 仍只作用于当前板且回放保持打开。 EN: Click the full label at 800 and verify STOP still targets only the current board while playback remains open.
        _layout(h, 800, 480, "en-US", side=False)
        assert w.main_btn.text() == "Stop · L1 #9191(Background acquisition)", w.main_btn.text()
        owner1 = b1.session.owner_port; before = _stop_counts(h)
        QTest.mouseClick(w.main_btn, Qt.LeftButton, Qt.NoModifier, w.main_btn.rect().center())
        assert h.wait(lambda: b1.state not in ("capturing", "waiting_first", "starting", "stopping", "stop_unconfirmed"), 4.0), (b1.state, b1.last_error)
        delta = _stop_delta(before, _stop_counts(h))
        assert delta == {owner1: 1}, (delta, owner1)
        assert b2.state == "capturing" and w.recording is not None and w.demo is None, (b2.state, w.recording is not None)
        h.pump(0.2); w.refresh(); h.pump(0.1)
        assert w.badge.text() == "Playback" and w.recording is not None, (w.badge.text(), w.recording is not None)
        return {"rows": rows, "click_width": 800, "click_label": "Stop · L1 #9191(Background acquisition)",
                "click_stop_delta": delta, "states_after": [b1.state, b2.state], "recording_kept": True, "demo": False}
    finally:
        try:
            # ZH: 显式关闭回放文件句柄，避免 Windows 临时目录清理时被占用。 EN: Explicitly close the replay file handle so Windows temp cleanup is not blocked.
            rec = getattr(w, "recording", None)
            if rec is not None:
                w._exit_replay(); h.pump(0.06); rec.close()
        except Exception:
            pass
        h.close()


def test_small_height_heat_footer_bilingual_logs_scales_details():
    "ZH: 520×360 与 520×480 演示热图在中英文、日志收起/展开、详情开合及对数/线性色标下：控件行不压热图，坏点统计有独立页脚区域，矩阵说明在紧凑模式进入详情与提示，色标/单位/范围文字宽度不越界。 EN: At 520x360 and 520x480 demo heatmaps in zh/en, collapsed/expanded logs, open/closed details and log/linear scales: the control row never overlaps the heatmap, bad-pixel stats get a dedicated footer area, the matrix note moves into details/tooltips in compact mode, and colour bar/unit/range text widths stay in bounds."
    h = T.Harness(2); w = h.w
    try:
        _demo_fixture(h)
        rows = []
        for lang in ("en-US", "zh-CN"):
            _layout(h, 520, 360, lang, side=False, log=None, inspect=None)
            assert w.logbar.isVisible() and not w.logframe.isVisible(), "360 height should start with collapsed logs"
            rows.append(_check_footer_state(h, lang, lang + "_520x360_log_collapsed", True, False, False, "log"))
            _click_log(h, True)
            assert w.logframe.isVisible() and not w.logbar.isVisible()
            rows.append(_check_footer_state(h, lang, lang + "_520x360_log_expanded", True, True, False, "log"))
            _click_details(h)
            _set_scale(h, "linear")
            assert w.hm_inspect_scroll.isVisible() and w.hm_inspect_toggle.isChecked()
            rows.append(_check_footer_state(h, lang, lang + "_520x360_log_expanded_details_linear", True, True, True, "linear"))
            _click_log(h, False)
            rows.append(_check_footer_state(h, lang, lang + "_520x360_log_collapsed_details_linear", True, False, True, "linear"))
            _click_details(h)
            _set_scale(h, "log")
            assert not w.hm_inspect_scroll.isVisible() and not w.logframe.isVisible()
            w.resize(520, 480); w._side_override = False; w._log_override = False; w._inspect_override = False
            w._arrange(); h.pump(0.16); w.refresh(); h.pump(0.1)
            assert w.logbar.isVisible() and not w.logframe.isVisible()
            rows.append(_check_footer_state(h, lang, lang + "_520x480_log_collapsed", False, False, False, "log"))
            _click_log(h, True)
            rows.append(_check_footer_state(h, lang, lang + "_520x480_log_expanded", False, True, False, "log"))
            _click_log(h, False)
            w._log_override = None; w._inspect_override = None; w._side_override = False
        return {"states": rows, "state_count": len(rows)}
    finally:
        h.close()


def main():
    "ZH: 运行全部 UI优化03 小窗修整回归并写入结果 JSON。 EN: Run every UI optimization 03 small-window addendum regression and write the result JSON."
    OUT.mkdir(parents=True, exist_ok=True)
    tests = (("background_capture_demo_stop_labels_and_widths", test_background_capture_demo_stop_labels_and_widths),
             ("recording_playback_background_capture_small_widths", test_recording_playback_background_capture_small_widths),
             ("small_height_heat_footer_bilingual_logs_scales_details", test_small_height_heat_footer_bilingual_logs_scales_details))
    for name, fn in tests:
        note(name, fn)
    ok = all(v["passed"] for v in RES.values())
    out = {"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES),
           "app_version": UI.APP_VERSION, "results": RES}
    (OUT / "ui03_small_window_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"],
                      "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False))
    return 0 if ok else 1

if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        traceback.print_exc(); raise SystemExit(1)
