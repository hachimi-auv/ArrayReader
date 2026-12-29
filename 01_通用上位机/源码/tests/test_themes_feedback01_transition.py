"""ZH: 1.3.0 实测反馈01 · 04 固定揭色动效隔离测试：340ms 曲线/方向、即时条件、中断与连续切换、真实主窗口连续帧与时间戳、实时活动仅静态区域。

EN: ArrayReader 1.3.0 feedback 01 · 04 fixed reveal transition tests: 340ms curve/direction, instant rules, interruption and rapid switching, real MainWindow frames with timestamps, live activity restricted to static regions.
"""
from __future__ import annotations
import json, os, sys, time, traceback
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_themes_feedback01 import (APP, Harness, OUT, SHOTS, FRAMES, tt_cleanup, apply_counter, contrast)
from test_themes_feedback01_visual import FakeHost, wait_until

from PySide6.QtCore import QEvent, QPoint, QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from arrayreader import i18n, resources as R
from arrayreader import theme_contract as TC
from arrayreader.ui import mainwindow as UI, theme as TH
from arrayreader.ui import theme_transition as TR

RES = {}


def case(name, fn):
    """ZH: 运行动效用例并记录结果。 EN: Run one motion case and record the result."""
    t0 = time.perf_counter()
    try:
        detail = fn() or {}
        RES[name] = {"passed": True, "seconds": round(time.perf_counter() - t0, 3), "detail": detail}
        print("PASS", name, RES[name]["seconds"], flush=True)
    except Exception as exc:
        RES[name] = {"passed": False, "seconds": round(time.perf_counter() - t0, 3),
                     "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()[-5000:]}
        print("FAIL", name, RES[name]["error"], flush=True)
    return RES[name]["passed"]


def diff_points(old_img, new_img, step=4):
    """ZH: 返回旧/新外观不同的采样像素。 EN: Return sampled pixels where old and new appearance differ."""
    pts = []
    for y in range(0, min(old_img.height(), new_img.height()), step):
        for x in range(0, min(old_img.width(), new_img.width()), step):
            if old_img.pixelColor(x, y) != new_img.pixelColor(x, y):
                pts.append((x, y))
    return pts


def overlay_children(host):
    """ZH: 宿主的临时揭色覆盖层子控件。 EN: Temporary reveal overlay children of the host."""
    return [c for c in host.findChildren(QWidget) if c.objectName() == "themeRevealOverlay"]


def test_easing_and_reveal_geometry():
    """ZH: 曲线端点/单调/中点、340ms、向右揭色边界、旧像素在右/新主题在左、覆盖层不抢焦点鼠标、截图帧。 EN: Easing endpoints/monotonic/midpoint, 340ms, left-to-right boundary, old pixels right/new left, overlay focus/mouse transparency and frames."""
    assert TR.REVEAL_BEZIER == (0.35, 0.0, 0.2, 1.0) and TR.REVEAL_DURATION_MS == 340
    vals = [TR.ease_reveal(x) for x in (0.0, 0.25, 0.5, 0.75, 1.0)]
    assert vals[0] == 0.0 and vals[-1] == 1.0 and all(vals[i] < vals[i + 1] for i in range(4)), vals
    assert abs(vals[2] - 0.7871) < 0.002 and abs(vals[1] - 0.2923) < 0.002, vals
    host = FakeHost(old="lavender")
    try:
        host.show(); APP.processEvents(); time.sleep(0.05); APP.processEvents()
        old_img = host.grab().toImage()
        tr = TR.ThemeRevealTransition(host, live_activity_provider=lambda: TR.default_live_activity(host))
        res = tr.apply("indigo", persist=True)
        assert res["animated"] is True and res["reason"] == "reveal" and res["duration_ms"] == 340, res
        assert host.calls == [("indigo", True)], host.calls
        overlay = tr._overlay
        assert overlay is not None and overlay.isVisible() and tr.is_animating()
        assert overlay.testAttribute(Qt.WA_TransparentForMouseEvents)
        assert overlay.focusPolicy() == Qt.NoFocus and overlay.parentWidget() is host
        host.setFocus(); APP.processEvents()
        assert APP.focusWidget() is not overlay
        raw_values = (0.0, 0.25, 0.5, 0.75, 1.0)
        cuts = []
        mismatch = []
        images = {}
        for raw in raw_values:
            eased = tr.seek(raw)
            img = host.grab().toImage()
            images[raw] = img
            cut = overlay.cut_x()
            assert abs(cut - round(host.width() * eased)) <= 1, (raw, cut, eased)
            cuts.append(cut)
        # ZH: 先取完整新图，再逐个原始进度验证左右两侧像素。 EN: Get the full new image first, then verify both sides at each raw progress.
        new_img = images[1.0]
        pts = diff_points(old_img, new_img, step=4)
        assert len(pts) > 50, len(pts)
        for raw, img in images.items():
            cut = round(host.width() * TR.ease_reveal(raw))
            bad = 0; checked = 0
            for x, y in pts:
                if abs(x - cut) <= 2:
                    continue
                want_new = x < cut
                got = img.pixelColor(x, y)
                exp = new_img.pixelColor(x, y) if want_new else old_img.pixelColor(x, y)
                checked += 1
                if got != exp:
                    bad += 1
            mismatch.append({"raw": raw, "cut": cut, "checked": checked, "bad": bad})
            assert bad == 0, mismatch[-1]
        assert cuts == sorted(cuts) and cuts[0] == 0 and cuts[-1] == host.width(), cuts
        # ZH: 保存 0/中点/结束三帧示意。 EN: Save start/mid/end illustrative frames.
        for raw, tag in ((0.0, "start"), (0.5, "mid"), (1.0, "end")):
            images[raw].save(str(FRAMES / ("mock_reveal_" + tag + ".png")))
        # ZH: 覆盖层不拦截鼠标：中点 cut 左侧仍能点击按钮。 EN: Overlay never blocks mouse: the button inside the revealed side is clickable at midpoint.
        tr.seek(0.5)
        QTest.mouseClick(host.btn, Qt.LeftButton); APP.processEvents()
        assert host.clicks == [1], host.clicks
        assert tr.is_animating()
        tr.finish(); APP.processEvents()
        assert not tr.is_animating() and tr._overlay is None and overlay_children(host) == []
        final_img = host.grab().toImage()
        assert final_img.pixelColor(host.width() - 20, 100) == new_img.pixelColor(host.width() - 20, 100)
        assert host.calls == [("indigo", True)]
        return {"duration_ms": TR.REVEAL_DURATION_MS, "easing": [round(v, 4) for v in vals], "cuts": cuts,
                "diff_pixels": len(pts), "mismatch": mismatch, "mouse_pass_through": True,
                "focus_on_overlay": False, "frames": ["mock_reveal_start.png", "mock_reveal_mid.png", "mock_reveal_end.png"]}
    finally:
        host.close_host()


def test_instant_rules_and_memory_budget():
    """ZH: 高对比切入/切出、减少动态、首启、恢复配置、同外观、显式即时、关闭动效、内存上限均即时且只应用一次；内存超限可降级静态区域。 EN: High-contrast enter/leave, reduced motion, first launch, restore, same appearance, explicit instant, disabled motion and memory cap are instant with one apply; over-budget full capture can fall back to static regions."""
    rows = []
    def check(tag, host, new_key, expected_reason, *, setup=None, **kwargs):
        tr = TR.ThemeRevealTransition(host, **(setup or {}))
        res = tr.apply(new_key, **kwargs)
        assert res["animated"] is False and res["reason"] == expected_reason, (tag, res)
        applied_calls = [(k, p) for k, p in host.calls if k == new_key]
        assert len(host.calls) == 1 and len(applied_calls) == 1, (tag, host.calls)
        assert not tr.is_animating() and overlay_children(host) == []
        rows.append({"case": tag, "reason": res["reason"], "calls": host.calls})
        return res
    hosts = []
    try:
        cases = [
            ("hc_old", "contrast", "paper", "instant:high-contrast", True, {}),
            ("hc_new", "paper", "contrast-light", "instant:high-contrast", True, {}),
            ("explicit_instant", "lavender", "indigo", "instant:requested", True, {"instant": True}),
            ("restore", "lavender", "indigo", "instant:restore", True, {"restore": True}),
            ("same_key", "lavender", "lavender", "instant:same-appearance", True, {}),
            ("system_to_resolved", "system", "paper", "instant:same-appearance", True, {}),
            ("first_launch", "lavender", "indigo", "instant:first-launch", False, {}),
        ]
        for tag, old, new, reason, saved, extra in cases:
            host = FakeHost(old=old, saved=saved); hosts.append(host); host.show(); APP.processEvents()
            check(tag, host, new, reason, **extra)
        # ZH: 系统减少动态（显式 provider 与环境变量）。 EN: Reduced motion via explicit provider and environment variable.
        host = FakeHost(old="lavender"); hosts.append(host); host.show(); APP.processEvents()
        check("reduced_provider", host, "indigo", "instant:reduced-motion", setup={"reduced_motion_provider": lambda: True})
        host2 = FakeHost(old="lavender"); hosts.append(host2); host2.show(); APP.processEvents()
        os.environ["ARRAYREADER_REDUCE_MOTION"] = "1"
        try:
            check("reduced_env", host2, "indigo", "instant:reduced-motion")
        finally:
            os.environ.pop("ARRAYREADER_REDUCE_MOTION", None)
        # ZH: 关闭动效与内存上限。 EN: Disabled motion and memory cap.
        host3 = FakeHost(old="lavender"); hosts.append(host3); host3.show(); APP.processEvents()
        check("disabled", host3, "indigo", "instant:disabled", setup={"enabled": False})
        host4 = FakeHost(old="lavender"); hosts.append(host4); host4.show(); APP.processEvents()
        res_mem = check("memory_cap", host4, "indigo", "instant:memory-cap", setup={"max_bytes": 1})
        # ZH: 整窗超限但静态区域可容纳时降级到静态区域继续动画。 EN: Over-budget full capture falls back to static regions and still animates when they fit.
        host5 = FakeHost(old="lavender", with_static=True); hosts.append(host5); host5.show(); APP.processEvents()
        tr5 = TR.ThemeRevealTransition(host5, max_bytes=250000)
        res5 = tr5.apply("indigo", persist=True)
        assert res5["animated"] is True and res5["mode"] == "memory-static", res5
        assert len(tr5._layers) == 3 and tr5._overlay is not None, (len(tr5._layers), tr5._overlay)
        tr5.finish(); APP.processEvents()
        rows.append({"case": "memory_static_fallback", "animated": True, "mode": res5["mode"], "regions": res5["regions"]})
        return {"rules": rows, "memory_cap_reason": res_mem["reason"]}
    finally:
        for host in hosts:
            try:
                host.close_host()
            except Exception:
                pass


def test_interruptions_and_rapid_switches():
    """ZH: 快速连续只保留最后一次；10 次连续切换；缩放/直接重套样式/隐藏结束动画并显示最终状态；无残留覆盖层。 EN: Rapid consecutive selects keep only the last; 10 consecutive switches; resize/direct restyle/hide finish the animation with correct final state; no leftover overlays."""
    host = FakeHost(old="lavender")
    try:
        host.show(); APP.processEvents()
        tr = TR.ThemeRevealTransition(host)
        r1 = tr.apply("indigo", persist=True)
        r2 = tr.apply("paper", persist=True, old_key="indigo")
        r3 = tr.apply("graphite", persist=True, old_key="paper")
        assert r1["animated"] and r2["animated"] and r3["animated"]
        assert host.theme_id == "graphite" and tr.is_animating()
        assert len(overlay_children(host)) == 1, len(overlay_children(host))
        assert host.calls == [("indigo", True), ("paper", True), ("graphite", True)], host.calls
        tr.finish(); APP.processEvents()
        assert not tr.is_animating() and overlay_children(host) == []
        # ZH: 10 次连续切换。 EN: Ten consecutive switches.
        cycle = ["lavender", "indigo", "paper", "graphite", "celadon", "dune", "glacier", "rosewood", "contrast", "contrast-light"]
        host.calls.clear()
        for tid in cycle:
            tr.apply(tid, persist=False, old_key=host.theme_id)
        assert host.theme_id == cycle[-1] and len(host.calls) == 10, (host.theme_id, host.calls)
        assert len(overlay_children(host)) <= 1
        tr.finish(); APP.processEvents()
        assert overlay_children(host) == [] and not tr.is_animating()
        # ZH: 窗口缩放中断。 EN: Resize interruption.
        tr.apply("dune", persist=False, old_key=cycle[-1], instant=True)
        assert host.theme_id == "dune"
        host.calls.clear()
        res = tr.apply("lavender", persist=True, old_key="dune")
        assert res["animated"] and tr.is_animating()
        host.resize(460, 240); APP.processEvents()
        assert not tr.is_animating() and tr._overlay is None and overlay_children(host) == []
        assert host.theme_id == "lavender" and host.width() == 460
        host.resize(420, 220); APP.processEvents()
        # ZH: 直接重套样式（如切语言路径）中断。 EN: Direct restyle interruption (e.g. language switch path).
        host.calls.clear()
        tr.apply("indigo", persist=True, old_key="lavender")
        assert tr.is_animating()
        host._apply_theme("paper", persist=False)
        APP.processEvents()
        assert not tr.is_animating() and tr._overlay is None and overlay_children(host) == []
        assert host.theme_id == "paper"
        # ZH: 隐藏/关闭中断。 EN: Hide/close interruption.
        host.calls.clear()
        tr.apply("pine", persist=True, old_key="paper")
        assert tr.is_animating()
        host.hide(); APP.processEvents()
        assert not tr.is_animating() and tr._overlay is None
        host.show(); APP.processEvents()
        assert host.theme_id == "pine"
        tr.finish()
        return {"rapid_final": "graphite", "ten_switches": 10, "resize_finish": True, "restyle_finish": True,
                "hide_finish": True, "leftover_overlays": len(overlay_children(host))}
    finally:
        host.close_host()


def test_real_window_frames_timestamps_and_interruptions():
    """ZH: 真实主窗口揭色：真实应用一次 persist=True、开始/中间/结束帧含时间戳与进度、方向左→右、耗时；以及缩放/切语言/隐藏中断。 EN: Real MainWindow reveal: single persist=True apply, start/mid/end frames with timestamps and progress, left-to-right direction, duration; resize/language/hide interruptions."""
    h = Harness(0, saved_theme="lavender")
    try:
        w = h.w
        w._apply_theme("lavender", persist=False); h.pump(0.12)
        w.settings.setValue("theme", "lavender"); w.settings.sync()
        calls, orig = apply_counter(w)
        tr = TR.ThemeRevealTransition(w, apply_theme=w._apply_theme)
        old_img = w.grab().toImage()
        res = tr.apply("indigo", persist=True)
        t0 = time.perf_counter()
        assert res["animated"] is True and res["old"] == "lavender" and res["new"] == "indigo", res
        assert calls == [("indigo", True)], calls
        assert w.theme_id == "indigo" and w.settings.value("theme") == "indigo"
        frames = []
        def snap(tag, img=None):
            im = img if img is not None else w.grab().toImage()
            el = (time.perf_counter() - t0) * 1000.0
            cut = tr._overlay.cut_x() if tr._overlay is not None else w.width()
            pg = tr.progress()
            path = FRAMES / ("reveal_%s_%04dms.png" % (tag, int(round(el))))
            im.save(str(path))
            item = {"tag": tag, "elapsed_ms": round(el, 1), "progress": round(pg, 3), "cut_x": int(cut),
                    "overlay": tr._overlay is not None, "animating": tr.is_animating(), "path": path.name}
            frames.append(item)
            return im
        start_img = snap("start")
        mid_img = None; mid_meta = None
        deadline = time.perf_counter() + 1.6
        while tr.is_animating() and time.perf_counter() < deadline:
            APP.processEvents(); time.sleep(0.004)
            if mid_img is None and tr.progress() >= 0.45:
                mid_meta = {"progress": tr.progress(), "cut_x": tr._overlay.cut_x() if tr._overlay is not None else w.width()}
                mid_img = snap("mid")
        for _ in range(4):
            APP.processEvents(); time.sleep(0.01)
        end_img = snap("end")
        frames_txt = json.dumps({"frames": frames, "mid_overlay": mid_meta, "summary": {k: res[k] for k in ("old", "new", "duration_ms", "mode")}}, ensure_ascii=False, indent=1)
        (FRAMES / "reveal_timing.json").write_text(frames_txt, encoding="utf-8")
        assert mid_img is not None, "no mid frame captured"
        assert not tr.is_animating() and tr._overlay is None and overlay_children(w) == []
        assert len(frames) >= 3, frames
        progs = [f["progress"] for f in frames]
        cuts = [f["cut_x"] for f in frames]
        assert progs == sorted(progs) and cuts == sorted(cuts), (progs, cuts)
        assert progs[-1] == 1.0 and cuts[-1] == w.width(), (progs[-1], cuts[-1])
        assert frames[-1]["elapsed_ms"] >= 200 and frames[-1]["elapsed_ms"] <= 1500, frames[-1]
        assert frames[0]["progress"] < 0.5, frames[0]
        # ZH: 中点方向：差异像素最左列应为新主题，最右列应为旧主题。 EN: Mid direction: leftmost differing pixel is new, rightmost is old.
        pts = diff_points(old_img, end_img, step=5)
        assert len(pts) > 200, len(pts)
        left_pts = [p for p in pts if p[0] <= w.width() * 0.15]
        right_pts = [p for p in pts if p[0] >= w.width() * 0.85]
        assert left_pts and right_pts, (len(left_pts), len(right_pts))
        left_new = sum(1 for x, y in left_pts if mid_img.pixelColor(x, y) == end_img.pixelColor(x, y))
        right_old = sum(1 for x, y in right_pts if mid_img.pixelColor(x, y) == old_img.pixelColor(x, y))
        assert left_new >= len(left_pts) * 0.9 and right_old >= len(right_pts) * 0.9, (left_new, len(left_pts), right_old, len(right_pts))
        # ZH: 缩放中断。 EN: Resize interruption.
        calls.clear()
        r_paper = tr.apply("paper", persist=True, old_key="indigo")
        assert r_paper["animated"] and tr.is_animating()
        w.resize(1200, 700); h.pump(0.10)
        assert not tr.is_animating() and tr._overlay is None and overlay_children(w) == []
        assert w.theme_id == "paper" and w.settings.value("theme") == "paper"
        w.resize(1366, 768); h.pump(0.10)
        # ZH: 切语言中断（重放主题样式）。 EN: Language-switch interruption (re-applies theme styles).
        calls.clear()
        tr.apply("graphite", persist=True, old_key="paper")
        assert tr.is_animating()
        w.set_language("en-US", persist=False); h.pump(0.15)
        assert not tr.is_animating() and tr._overlay is None and overlay_children(w) == []
        assert w.theme_id == "graphite" and i18n.current_language() == "en-US"
        w.set_language("zh-CN", persist=False); h.pump(0.10)
        # ZH: 隐藏/退出中断。 EN: Hide/exit interruption.
        tr.apply("lavender", persist=True, old_key="graphite")
        assert tr.is_animating()
        w.hide(); h.pump(0.08)
        assert not tr.is_animating() and tr._overlay is None and overlay_children(w) == []
        w.show(); h.pump(0.08)
        assert w.theme_id == "lavender"
        tr.finish(); w._apply_theme = orig
        return {"frames": frames, "diff_pixels": len(pts), "left_new": [left_new, len(left_pts)],
                "right_old": [right_old, len(right_pts)], "apply_calls": [["indigo", True]],
                "resize_finish": True, "language_finish": True, "hide_finish": True, "timing_file": "frames/reveal_timing.json"}
    finally:
        tt_cleanup(); h.close()


def test_live_activity_static_regions_only():
    """ZH: 采集/录制/回放时仅静态区域被旧外观覆盖，实时区立即显示新主题；空闲时整窗过渡；内存超限降级静态。 EN: While acquiring/recording/replaying only static regions are covered by old pixels and the live area shows the new theme at once; idle uses full window; memory cap falls back to static."""
    host = FakeHost(old="lavender", with_static=True)
    live = SimpleNamespace(state="capturing")
    host.engine = SimpleNamespace(boards={"sim": live})
    try:
        host.show(); APP.processEvents(); time.sleep(0.05); APP.processEvents()
        assert TR.default_live_activity(host) is True
        old_img = host.grab().toImage()
        tr = TR.ThemeRevealTransition(host, live_activity_provider=lambda: TR.default_live_activity(host))
        res = tr.apply("indigo", persist=True)
        assert res["animated"] is True and res["mode"] == "live-static", res
        rects = [tuple(r) for r in res["regions"]]
        expected = [(0, 0, 30, 220), (30, 0, 80, 220), (110, 0, 200, 24)]
        assert sorted(rects) == sorted(expected), (rects, expected)
        live_rect = QRect(110, 30, 290, 180)
        for rect in rects:
            assert not QRect(*rect).intersects(live_rect), (rect, live_rect.getRect())
        tr.seek(0.25); mid_img = host.grab().toImage()
        tr.seek(1.0); new_img = host.grab().toImage()
        # ZH: 实时区像素立即为新主题，页签条右侧 x=280 在 cut=122 之后仍为旧快照。 EN: Live-area pixels are new immediately; tab strip x=280 stays old snapshot after cut=122.
        live_pt = (200, 100)
        assert old_img.pixelColor(*live_pt) != new_img.pixelColor(*live_pt)
        assert mid_img.pixelColor(*live_pt) == new_img.pixelColor(*live_pt)
        strip_pt = (280, 10)
        assert mid_img.pixelColor(*strip_pt) == old_img.pixelColor(*strip_pt), "static strip should still show old snapshot right of cut"
        tr.seek(0.5)
        assert host.grab().toImage().pixelColor(*strip_pt) == new_img.pixelColor(*strip_pt)
        tr.finish(); APP.processEvents()
        # ZH: 回放与录制标志同样触发实时模式。 EN: Replay and recording flags also trigger live mode.
        live.state = "idle"
        host.replay_playing = True
        assert TR.default_live_activity(host) is True
        host.replay_playing = False
        host.recording = object()
        assert TR.default_live_activity(host) is True
        host.recording = None
        assert TR.default_live_activity(host) is False
        # ZH: 空闲时整窗过渡。 EN: Idle uses full-window transition.
        tr2 = TR.ThemeRevealTransition(host)
        res2 = tr2.apply("graphite", persist=True, old_key="indigo")
        assert res2["animated"] is True and res2["mode"] == "full" and len(res2["regions"]) == 1, res2
        tr2.finish(); APP.processEvents()
        # ZH: 整窗内存超限时降级静态区域。 EN: Memory cap falls back from full to static regions.
        tr3 = TR.ThemeRevealTransition(host, max_bytes=250000)
        res3 = tr3.apply("paper", persist=True, old_key="graphite")
        assert res3["animated"] is True and res3["mode"] == "memory-static" and len(res3["regions"]) == 3, res3
        tr3.finish(); APP.processEvents()
        return {"live_mode": res["mode"], "static_regions": rects, "live_pixel_new_at_mid": True,
                "strip_old_at_cut": True, "replay_live": True, "recording_live": True,
                "idle_mode": res2["mode"], "memory_static_mode": res3["mode"]}
    finally:
        host.close_host()


TESTS = [
    ("transition_easing_reveal_geometry", test_easing_and_reveal_geometry),
    ("transition_instant_rules_memory", test_instant_rules_and_memory_budget),
    ("transition_interruptions_rapid", test_interruptions_and_rapid_switches),
    ("transition_real_window_frames", test_real_window_frames_timestamps_and_interruptions),
    ("transition_live_static_regions", test_live_activity_static_regions_only),
]


def main():
    """ZH: 运行揭色用例并写结果 JSON。 EN: Run reveal cases and write the result JSON."""
    for name, fn in TESTS:
        case(name, fn)
    payload = {"suite": "themes-transition", "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
               "python": sys.version.split()[0], "results": RES,
               "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES)}
    (OUT / "themes_transition_result.json").write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v["passed"] for k, v in RES.items()}, ensure_ascii=False))
    return 0 if payload["total"] and payload["passed"] == payload["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
