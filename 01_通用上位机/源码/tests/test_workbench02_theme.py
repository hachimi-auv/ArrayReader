"""ZH: 工作台交互与传感器库01 · 02 主题：试色揭色、单击/方向键锁定、确认保存一次、取消反向揭色、筛选/失焦/更新/失败重试与像素方向证据。
EN: Workbench interaction and sensor library 01 · 02 themes: reveal preview, click/arrow lock, single-write commit, reverse cancel, filter/focus/update/failure retry and pixel-direction evidence.
"""
from __future__ import annotations
import json, os, sys, tempfile, time, traceback
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
HERE = Path(__file__).resolve().parent; SRC = HERE.parent; ROOT = SRC.parents[1]
OUT = ROOT / "08_验证" / "待复验" / "工作台交互与传感器库01" / "02_主题"
sys.path.insert(0, str(SRC)); sys.path.insert(0, str(HERE))
from PySide6.QtCore import QSettings, QPoint, QPointF, QEvent, Qt
from PySide6.QtGui import QGuiApplication, QInputMethodEvent, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton
from arrayreader.engine import Engine
from arrayreader.ui import mainwindow as UI
from arrayreader.ui import theme as TH
from arrayreader.ui.theme_picker import ThemePicker

APP = QApplication.instance() or QApplication([])
RES = {}


def pump(sec=0.06):
    end = time.perf_counter() + float(sec)
    while time.perf_counter() < end:
        APP.processEvents(); time.sleep(0.003)
    APP.processEvents()


def wait_for(cond, timeout=4.0):
    end = time.perf_counter() + float(timeout)
    while time.perf_counter() < end:
        APP.processEvents()
        try:
            if cond():
                return True
        except Exception:
            pass
        time.sleep(0.004)
    return bool(cond())


def note(name, fn):
    t0 = time.perf_counter()
    try:
        detail = fn() or {}
        RES[name] = {"passed": True, "seconds": round(time.perf_counter() - t0, 3), "detail": detail}
        print("PASS", name, RES[name]["seconds"], flush=True)
    except Exception as exc:
        RES[name] = {"passed": False, "seconds": round(time.perf_counter() - t0, 3),
                     "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()[-5000:]}
        print("FAIL", name, RES[name]["error"], flush=True)


class Case:
    def __init__(self, name, *, saved="lavender", size=(1280, 800), language="zh-CN", settings_path=None):
        self.td = tempfile.TemporaryDirectory(prefix="wb02_theme_" + name + "_")
        self.path = str(settings_path or (Path(self.td.name) / "settings.ini"))
        self.qs = QSettings(self.path, QSettings.IniFormat)
        if saved is not None:
            self.qs.setValue("theme", saved)
        self.qs.setValue("ui/language", language); self.qs.sync()
        self.e = Engine()
        self.w = UI.MainWindow(self.qs, engine=self.e, auto_update_check=False, poll_update_close=False)
        self.w.resize(*size); self.w.show(); pump(0.25)
        self.e.stop(); self.e.start = lambda: None
        if language != "zh-CN":
            self.w.set_language(language, persist=False); pump(0.1)
        self.orig_write = self.w._write_theme_setting
        self.fail_write = False
        self.orig_apply = self.w._apply_theme
        self.orig_preview = self.w._preview_theme_candidate
        self.writes = []; self.write_attempts = []; self.applies = []; self.previews = []
        def _write(key):
            self.write_attempts.append(str(key))
            if self.fail_write:
                return False, "disk full"
            ok, msg = self.orig_write(key)
            if ok:
                self.writes.append(str(key))
            return ok, msg
        def _apply(key, persist=True):
            self.applies.append((str(key), bool(persist))); return self.orig_apply(key, persist=persist)
        def _preview(key, origin_key=None):
            self.previews.append(str(key)); return self.orig_preview(key, origin_key=origin_key)
        self.w._write_theme_setting = _write
        self.w._apply_theme = _apply
        self.w._preview_theme_candidate = _preview
        self.pickers = []

    def picker(self):
        p = ThemePicker(self.w, self.w.theme_id); p.show(); pump(0.18)
        self.pickers.append(p)
        return p

    def close(self):
        for p in self.pickers:
            try:
                p._committed = True; p._closing = True; p.close(); p.deleteLater()
            except Exception:
                pass
        try:
            tr = getattr(self.w, "theme_transition", None)
            if tr is not None:
                tr.finish()
            self.w._closed = True; self.w.timer.stop(); self.w.hide(); self.e.shutdown()
        except Exception:
            pass
        try:
            self.w.deleteLater(); pump(0.05)
        except Exception:
            pass
        try:
            self.td.cleanup()
        except Exception:
            pass


def row_center(p, key):
    item = p._preview_rows[key]
    p.items.scrollToItem(item); pump(0.06)
    rect = p.items.visualItemRect(item)
    assert rect.isValid() and rect.height() > 0, (key, rect)
    return rect.center()


def send_move(p, pos):
    vp = p.items.viewport()
    ev = QMouseEvent(QEvent.MouseMove, QPointF(pos), QPointF(vp.mapToGlobal(pos)),
                     Qt.NoButton, Qt.NoButton, Qt.NoModifier)
    QApplication.sendEvent(vp, ev)


def hover_row(p, key):
    send_move(p, row_center(p, key))


def click_row(p, key, *, double=False):
    pos = row_center(p, key)
    if double:
        QTest.mouseDClick(p.items.viewport(), Qt.LeftButton, Qt.NoModifier, pos)
    else:
        QTest.mouseClick(p.items.viewport(), Qt.LeftButton, Qt.NoModifier, pos)
    pump(0.08)


def leave_list(p):
    QApplication.sendEvent(p.items.viewport(), QEvent(QEvent.Leave))
    pump(0.02)


def pixel(img, fx, fy):
    W, H = img.width(), img.height()
    x = max(0, min(W - 1, int(round(W * fx)))); y = max(0, min(H - 1, int(round(H * fy))))
    return img.pixelColor(x, y).name()


def count_apply_calls(w):
    return len(getattr(w, "_apply_theme_calls", []))


def test_picker_structure_hover_lock_and_apply():
    c = Case("hoverlock")
    try:
        w = c.w
        assert w.theme_id == "lavender"
        p = c.picker()
        visible_try = [b.text() for b in p.findChildren(QPushButton) if "全窗试色" in b.text() or "Try on window" in b.text()]
        assert visible_try == [], visible_try
        assert p.apply_btn.text() == "应用主题" and not p.apply_btn.isEnabled()
        assert p.preview_key() == "lavender" and p.trial_key() is None
        assert c.previews == []
        assert p.edit.hasFocus() or APP.focusWidget() is p.edit, (p.edit.hasFocus(), APP.focusWidget())
        # fast pass + leave: no reveal
        hover_row(p, "indigo"); pump(0.09)
        hover_row(p, "celadon"); pump(0.06)
        leave_list(p); pump(0.35)
        assert c.previews == [] and w.theme_id == "lavender" and not w.theme_transition.is_preview_active()
        # 250 ms dwell reveals indigo on the real window
        hover_row(p, "indigo"); pump(0.16)
        assert c.previews == [], ("dwell too early", c.previews)
        pump(0.16)
        assert c.previews == ["indigo"] and w.theme_id == "indigo", (c.previews, w.theme_id)
        assert w.theme_transition.is_preview_active() and p.trial_key() == "indigo"
        assert "浅紫" in p.status_label.text() and "靛夜" in p.status_label.text(), p.status_label.text()
        assert p.items.itemWidget(p._preview_rows["indigo"]).mark_label.text() == "预览中"
        wait_for(lambda: not w.theme_transition.is_animating(), 2.0)
        assert w.theme_id == "indigo" and p.apply_btn.isEnabled()
        # move to Apply: keep the last valid preview; passing another row without dwell does not steal it
        QTest.mouseMove(p.apply_btn, p.apply_btn.rect().center()); pump(0.35)
        assert w.theme_id == "indigo" and p.preview_key() == "indigo" and p.apply_btn.isEnabled()
        hover_row(p, "celadon"); pump(0.10); leave_list(p); pump(0.32)
        assert w.theme_id == "indigo" and p.preview_key() == "indigo"
        # click locks celadon; moving the mouse elsewhere never steals a locked row
        click_row(p, "celadon"); pump(0.45)
        assert w.theme_id == "celadon" and p.preview_key() == "celadon" and p._locked_key == "celadon"
        hover_row(p, "ember"); pump(0.38)
        assert w.theme_id == "celadon" and p.preview_key() == "celadon", (w.theme_id, p.preview_key())
        assert p.apply_btn.isEnabled()
        # Apply commits once, never replays, and writes the setting once
        c.writes.clear(); c.applies.clear()
        QTest.mouseClick(p.apply_btn, Qt.LeftButton); pump(0.25)
        assert not p.isVisible() and p.choice == "celadon" and p.commit_count == 1 and p.window_committed
        assert c.writes == ["celadon"] and c.write_attempts == ["celadon"], (c.writes, c.write_attempts)
        assert c.applies == [], ("commit must not replay apply_theme", c.applies)
        assert w.settings.value("theme") == "celadon" and w.theme_id == "celadon"
        assert not w.theme_transition.is_preview_active() and not w.theme_transition.is_animating()
        assert w.theme_transition._overlay is None
        assert p.confirm() is False and p.commit_count == 1
        # reopen starts from the saved theme, not any cancelled candidate
        p2 = c.picker()
        assert p2.preview_key() == "celadon" and not p2.apply_btn.isEnabled()
        assert p2.items.itemWidget(p2._preview_rows["celadon"]).mark_label.text() == "✓"
        p2.reject(); pump(0.15)
        return {"writes": c.writes, "applies": c.applies, "previews": c.previews, "saved": w.settings.value("theme")}
    finally:
        c.close()


def test_double_click_enter_ime_and_search():
    c = Case("keys")
    try:
        w = c.w
        p = c.picker()
        click_row(p, "indigo", double=True); pump(0.35)
        assert p.isVisible() and p.choice is None and p.commit_count == 0, (p.isVisible(), p.choice, p.commit_count)
        assert p.preview_key() == "indigo" and p._locked_key == "indigo" and w.theme_id == "indigo"
        assert w.settings.value("theme") == "lavender" and c.writes == []
        wait_for(lambda: not w.theme_transition.is_animating(), 2.0)
        applies_before_commit = list(c.applies)
        QTest.keyClick(p.edit, Qt.Key_Return); pump(0.2)
        assert not p.isVisible() and p.choice == "indigo" and p.commit_count == 1 and c.writes == ["indigo"], (p.choice, p.commit_count, c.writes)
        assert w.settings.value("theme") == "indigo" and c.applies == applies_before_commit, (c.applies, applies_before_commit)
        assert p.confirm() is False and p.confirm(p._preview_rows["indigo"]) is False and p.commit_count == 1
        # IME selection Enter must not commit; after the IME guard, a real Enter commits
        p2 = c.picker()
        click_row(p2, "graphite"); wait_for(lambda: not w.theme_transition.is_animating(), 2.0)
        p2.edit.setFocus(); pump(0.05)
        QApplication.sendEvent(p2.edit, QInputMethodEvent("", [])); pump(0.02)
        QTest.keyClick(p2.edit, Qt.Key_Return); pump(0.12)
        assert p2.isVisible() and p2.choice is None and p2.commit_count == 0 and w.settings.value("theme") == "indigo", (p2.isVisible(), p2.choice, p2.commit_count)
        pump(0.22)
        QTest.keyClick(p2.edit, Qt.Key_Return); pump(0.2)
        assert not p2.isVisible() and p2.choice == "graphite" and p2.commit_count == 1 and w.settings.value("theme") == "graphite"
        # search: no auto whole-window preview, empty match resets to original and disables Apply
        p3 = c.picker()
        p3.edit.setText("zzzz-no-such-theme"); pump(0.12)
        assert p3._no_match and p3.preview_key() == "graphite" and p3.status_label.text() == "没有匹配的主题"
        assert not p3.apply_btn.isEnabled() and w.theme_id == "graphite" and not w.theme_transition.is_preview_active()
        p3.edit.setText("青瓷"); pump(0.12)
        assert p3.preview_key() == "celadon" and w.theme_id == "graphite" and not w.theme_transition.is_preview_active()
        assert p3.apply_btn.isEnabled(), "displayed candidate differs from saved theme"
        QTest.keyClick(p3.edit, Qt.Key_Return); pump(0.25)
        assert not p3.isVisible() and p3.choice == "celadon" and w.settings.value("theme") == "celadon", (p3.choice, w.settings.value("theme"))
        # filtering while previewing cancels in reverse and never saves the hidden candidate
        p4 = c.picker()
        click_row(p4, "indigo"); pump(0.1)
        p4.edit.setText("高对比"); pump(0.08)
        assert w.theme_id == "celadon" and p4.preview_key() in ("contrast", "contrast-light")
        wait_for(lambda: not w.theme_transition.is_animating(), 2.0)
        assert w.settings.value("theme") == "celadon" and not w.theme_transition.is_preview_active()
        p4.edit.setText("zzzz"); pump(0.1)
        assert p4.preview_key() == "celadon" and not p4.apply_btn.isEnabled()
        p4.reject(); pump(0.2)
        return {"double_click_stayed_open": True, "ime_guard": True, "search_clear_apply": True}
    finally:
        c.close()


def test_arrow_coalesce_and_click_original():
    c = Case("arrows")
    try:
        w = c.w
        p = c.picker()
        # programmatic itemEntered without real mouse movement must not steal preview
        p.items.itemEntered.emit(p._preview_rows["indigo"]); pump(0.35)
        assert c.previews == [] and w.theme_id == "lavender", (c.previews, w.theme_id)
        p.edit.setFocus(); pump(0.05)
        for _ in range(4):
            QTest.keyClick(p.edit, Qt.Key_Down); pump(0.006)
        pump(0.35)
        assert len(c.previews) == 1, ("arrow repeats must coalesce to one reveal", c.previews)
        final_key = p._preview_key
        assert p._locked_key == final_key and final_key != "lavender"
        assert w.theme_id == final_key and w.theme_transition.is_preview_active()
        wait_for(lambda: not w.theme_transition.is_animating(), 2.0)
        # one more arrow: one more reveal
        QTest.keyClick(p.edit, Qt.Key_Down); pump(0.35)
        assert len(c.previews) == 2, c.previews
        assert p._locked_key == p._preview_key and w.theme_id == p._preview_key
        wait_for(lambda: not w.theme_transition.is_animating(), 2.0)
        # locked row ignores real mouse hover
        other = "ember" if p._preview_key != "ember" else "pine"
        hover_row(p, other); pump(0.36)
        assert p._preview_key == p._locked_key and w.theme_id == p._locked_key, (p._preview_key, p._locked_key, w.theme_id)
        leave_list(p)
        # choose the original row by click: reverse back, Apply disabled, no write
        writes_before = list(c.writes)
        click_row(p, w.theme_id if w.theme_id == "lavender" else "lavender")
        assert p.preview_key() == "lavender" and w.theme_id == "lavender"
        assert not p.apply_btn.isEnabled() and w.theme_transition.is_preview_active()
        wait_for(lambda: not w.theme_transition.is_animating(), 2.0)
        assert not w.theme_transition.is_preview_active() and c.writes == writes_before
        assert w.settings.value("theme") == "lavender"
        p.reject(); pump(0.2)
        return {"reveal_count_for_5_keys": 2, "coalesced": True, "original_click_disabled_apply": True}
    finally:
        c.close()


def test_reverse_frames_pixel_direction_and_direct_cancel():
    c = Case("frames")
    shots = OUT / "screenshots"; shots.mkdir(parents=True, exist_ok=True)
    detail = {}
    try:
        w = c.w; tr = w.theme_transition
        orig = w.grab().toImage(); orig.save(str(shots / "01_original_lavender.png"))
        p = c.picker(); p.grab().save(str(shots / "00_picker_initial.png"))
        hover_row(p, "indigo"); pump(0.16); pump(0.16)
        assert tr.is_preview_active() and w.theme_id == "indigo", (tr.is_preview_active(), w.theme_id)
        tr.seek(0.42)
        pump(0.04)
        cut = tr._overlay.cut_x() if tr._overlay is not None else -1
        fwd = w.grab().toImage(); fwd.save(str(shots / "02_forward_mid.png"))
        yf = 0.5
        left = max(2, cut - 36); right = min(fwd.width() - 3, cut + 36)
        fx_l, fx_r = left / max(1, fwd.width()), right / max(1, fwd.width())
        fwd_left, fwd_right = pixel(fwd, fx_l, yf), pixel(fwd, fx_r, yf)
        fwd_center = pixel(fwd, 0.5, yf)
        # complete the same forward transition, preview is fully visible on the real window
        tr.finish(); pump(0.12)
        assert w.theme_id == "indigo" and tr.is_preview_active() and not tr.is_animating()
        new_img = w.grab().toImage(); new_img.save(str(shots / "03_preview_complete.png"))
        p.grab().save(str(shots / "03b_picker_previewing.png"))
        orig_l, orig_r = pixel(orig, fx_l, yf), pixel(orig, fx_r, yf)
        new_l, new_r = pixel(new_img, fx_l, yf), pixel(new_img, fx_r, yf)
        assert orig_l != new_l or fwd_left == new_l, (orig_l, new_l, fwd_left)
        assert fwd_left != fwd_right, ("forward boundary should split old/new pixels", cut, fwd_left, fwd_right)
        assert fwd_left in (new_l, pixel(new_img, 0.12, yf)), ("left of cut should show candidate", fwd_left, new_l)
        assert fwd_right in (orig_r, pixel(orig, 0.88, yf)), ("right of cut should show old pixels", fwd_right, orig_r)
        # cancel: reverse from the current right edge to the left; capture a real reverse middle frame
        QTest.keyClick(p.edit, Qt.Key_Escape); pump(0.02)
        assert tr._reverse_mode and tr.is_preview_active(), (tr._reverse_mode, tr.is_preview_active())
        assert tr.last_summary().get("reason") == "reverse" and tr.last_summary().get("new") == "lavender"
        tr.seek(0.5); pump(0.03)
        cut_rev = tr._overlay.cut_x() if tr._overlay is not None else -1
        rev_mid = w.grab().toImage(); rev_mid.save(str(shots / "04_cancel_mid.png"))
        rl = max(2, cut_rev - 36); rr = min(rev_mid.width() - 3, cut_rev + 36)
        rev_left = pixel(rev_mid, rl / rev_mid.width(), yf); rev_right = pixel(rev_mid, rr / rev_mid.width(), yf)
        # boundary at 0.5W: left of it is candidate, right of it is restored original
        assert rev_left != rev_right, ("reverse boundary should split candidate/original", cut_rev, rev_left, rev_right)
        assert rev_left == pixel(new_img, rl / new_img.width(), yf), ("left of reverse cut must be candidate", rev_left)
        assert rev_right == pixel(orig, rr / orig.width(), yf), ("right of reverse cut must be original", rev_right)
        assert not p.isVisible() and p.choice is None and p.commit_count == 0
        tr.finish(); pump(0.12)
        assert w.theme_id == "lavender" and not tr.is_preview_active() and tr._overlay is None
        assert w.settings.value("theme") == "lavender" and c.writes == []
        restored = w.grab().toImage(); restored.save(str(shots / "05_restored_lavender.png"))
        assert pixel(restored, fx_l, yf) == orig_l and pixel(restored, fx_r, yf) == orig_r
        detail.update({"forward": {"progress": round(tr.progress(), 3) if False else None, "cut": cut,
                                  "left": fwd_left, "right": fwd_right, "orig_left": orig_l, "new_left": new_l},
                       "reverse": {"cut": cut_rev, "left": rev_left, "right": rev_right,
                                   "candidate_left": pixel(new_img, rl / new_img.width(), yf),
                                   "original_right": pixel(orig, rr / orig.width(), yf)},
                       "writes_after_cancel": list(c.writes)})
        # A -> B -> C -> cancel: direct reverse C -> A, never stepwise B
        p2 = c.picker()
        click_row(p2, "indigo"); pump(0.08)
        click_row(p2, "celadon"); pump(0.08)
        p2.reject(); pump(0.02)
        summ = tr.last_summary()
        assert summ.get("reason") == "reverse" and summ.get("old") == "celadon" and summ.get("new") == "lavender" and summ.get("origin") == "lavender", summ
        assert w.theme_id == "lavender"
        tr.seek(0.5); pump(0.03)
        direct_mid = w.grab().toImage(); direct_mid.save(str(shots / "06_direct_cancel_mid.png"))
        tr.finish(); pump(0.1)
        assert w.theme_id == "lavender" and not tr.is_preview_active() and w.settings.value("theme") == "lavender" and c.writes == []
        detail["abc_cancel"] = {"summary": summ, "final_theme": w.theme_id, "writes": c.writes}
        # same appearance, different saved mode (system -> paper): no animation but mode semantics persist
        p2.deleteLater(); p2 = None
        c2 = Case("systemmode", saved="system")
        try:
            w2 = c2.w; tr2 = w2.theme_transition
            assert w2.theme_id == "system"
            p3 = c2.picker()
            click_row(p3, "paper"); pump(0.12)
            assert w2.theme_id == "paper" and tr2.is_preview_active()
            assert not tr2.is_animating() and tr2.last_summary().get("reason") == "instant:same-appearance", tr2.last_summary()
            assert p3.apply_btn.isEnabled(), "mode differs even with same appearance"
            QTest.mouseClick(p3.apply_btn, Qt.LeftButton); pump(0.15)
            assert not p3.isVisible() and w2.settings.value("theme") == "paper" and c2.writes == ["paper"], (w2.settings.value("theme"), c2.writes)
            # reopen from paper, preview system (same appearance): cancel must restore paper instantly without writing
            p4 = c2.picker()
            click_row(p4, "system"); pump(0.1)
            assert w2.theme_id == "system" and tr2.is_preview_active()
            QTest.keyClick(p4.edit, Qt.Key_Escape); pump(0.1)
            assert w2.theme_id == "paper" and w2.settings.value("theme") == "paper" and c2.writes == ["paper"]
            detail["system_mode"] = {"preview_reason": "instant:same-appearance", "saved_mode": w2.settings.value("theme")}
        finally:
            c2.close()
        return detail
    finally:
        c.close()


def test_focus_close_update_and_save_failure_retry():
    c = Case("cancel_paths")
    try:
        w = c.w; tr = w.theme_transition
        # focus loss: panel stays open, reverse restores original selection and saved value
        p = c.picker()
        click_row(p, "indigo"); wait_for(lambda: not tr.is_animating(), 2.0)
        assert w.theme_id == "indigo" and tr.is_preview_active()
        APP.sendEvent(p, QEvent(QEvent.WindowDeactivate)); pump(0.08)
        assert p.isVisible() and w.theme_id == "lavender" and p.preview_key() == "lavender"
        assert p.choice is None and p.commit_count == 0 and c.writes == []
        wait_for(lambda: not tr.is_animating(), 2.0)
        assert not p.apply_btn.isEnabled() and not tr.is_preview_active() and w.settings.value("theme") == "lavender"
        # close button previews ember then cancels in reverse
        click_row(p, "ember"); wait_for(lambda: not tr.is_animating(), 2.0)
        QTest.mouseClick(p.close_btn, Qt.LeftButton); pump(0.05)
        assert not p.isVisible() and tr.last_summary().get("reason") == "reverse" and w.theme_id == "lavender"
        wait_for(lambda: not tr.is_animating(), 2.0)
        assert not tr.is_preview_active() and w.settings.value("theme") == "lavender" and c.writes == []
        # updates link: same cancel flow then sets update_requested
        p2 = c.picker()
        click_row(p2, "pine"); wait_for(lambda: not tr.is_animating(), 2.0)
        QTest.mouseClick(p2.update_btn, Qt.LeftButton); pump(0.05)
        assert not p2.isVisible() and p2.update_requested is True and p2.choice is None and p2.commit_count == 0
        assert tr.last_summary().get("reason") == "reverse" and w.theme_id == "lavender"
        wait_for(lambda: not tr.is_animating(), 2.0)
        assert not tr.is_preview_active() and w.settings.value("theme") == "lavender" and c.writes == []
        # failed write: stays open, applies retry, no false success
        p3 = c.picker()
        click_row(p3, "celadon"); wait_for(lambda: not tr.is_animating(), 2.0)
        c.fail_write = True
        QTest.mouseClick(p3.apply_btn, Qt.LeftButton); pump(0.15)
        assert p3.isVisible() and p3.choice is None and p3.commit_count == 0 and not p3.window_committed
        assert w.settings.value("theme") == "lavender" and w.theme_id == "celadon"
        assert "无法保存主题设置" in p3.status_label.text() and "disk full" in p3.status_label.text(), p3.status_label.text()
        assert p3.apply_btn.isEnabled() and tr.is_preview_active()
        c.fail_write = False
        QTest.mouseClick(p3.apply_btn, Qt.LeftButton); pump(0.2)
        assert not p3.isVisible() and p3.choice == "celadon" and p3.commit_count == 1
        assert w.settings.value("theme") == "celadon" and not tr.is_preview_active()
        assert c.writes == ["celadon"], c.writes
        # commit mid-animation finishes the same transition without replay
        p4 = c.picker()
        click_row(p4, "graphite"); pump(0.03)
        assert tr.is_animating() or tr.is_preview_active()
        c.writes.clear()
        c.applies.clear()
        QTest.mouseClick(p4.apply_btn, Qt.LeftButton); pump(0.2)
        assert not p4.isVisible() and p4.choice == "graphite" and c.writes == ["graphite"] and c.applies == []
        assert w.theme_id == "graphite" and tr._overlay is None and not tr.is_animating() and not tr.is_preview_active()
        assert w.settings.value("theme") == "graphite"
        return {"focus_loss_keeps_open_restores": True, "close_cancel": True, "updates_cancel": True,
                "failure_retry_writes": c.writes, "mid_animation_commit_no_replay": c.applies}
    finally:
        c.close()


def test_restart_persistence_and_language():
    shared = tempfile.TemporaryDirectory(prefix="wb02_restart_")
    detail = {}
    try:
        path = str(Path(shared.name) / "restart.ini")
        c = Case("restart1", saved="lavender", settings_path=path)
        try:
            p = c.picker()
            click_row(p, "indigo"); wait_for(lambda: not c.w.theme_transition.is_animating(), 2.0)
            QTest.mouseClick(p.apply_btn, Qt.LeftButton); pump(0.2)
            assert c.writes == ["indigo"] and c.w.settings.value("theme") == "indigo"
            detail["writes"] = list(c.writes)
            # reopen in English and verify names/status/apply; cancel goes back to saved indigo
            c.w.set_language("en-US", persist=False); pump(0.12)
            p2 = c.picker()
            assert p2.apply_btn.text() == "Apply theme" and "Current" in p2.status_label.text() and "Indigo" in p2.status_label.text(), p2.status_label.text()
            click_row(p2, "celadon"); wait_for(lambda: not c.w.theme_transition.is_animating(), 2.0)
            assert "Current" in p2.status_label.text() and "Preview" in p2.status_label.text(), p2.status_label.text()
            QTest.keyClick(p2.edit, Qt.Key_Escape); wait_for(lambda: not c.w.theme_transition.is_animating(), 2.0)
            assert c.w.theme_id == "indigo" and c.w.settings.value("theme") == "indigo" and c.writes == ["indigo"]
        finally:
            c.close()
        c2 = Case("restart2", saved=None, settings_path=path)
        try:
            assert c2.w.theme_id == "indigo" and c2.w.settings.value("theme") == "indigo"
            assert c2.w.colors["bg"] == c2.w.themes["indigo"]["colors"]["bg"]
            p = c2.picker()
            assert p.preview_key() == "indigo" and not p.apply_btn.isEnabled()
            p.reject(); pump(0.15)
            detail["restart_theme"] = c2.w.theme_id
            detail["restart_bg"] = c2.w.colors.get("bg")
        finally:
            c2.close()
        return detail
    finally:
        try:
            shared.cleanup()
        except Exception:
            pass


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for name, fn in (
        ("picker_structure_hover_lock_and_apply", test_picker_structure_hover_lock_and_apply),
        ("double_click_enter_ime_and_search", test_double_click_enter_ime_and_search),
        ("arrow_coalesce_and_click_original", test_arrow_coalesce_and_click_original),
        ("reverse_frames_pixel_direction_and_direct_cancel", test_reverse_frames_pixel_direction_and_direct_cancel),
        ("focus_close_update_and_save_failure_retry", test_focus_close_update_and_save_failure_retry),
        ("restart_persistence_and_language", test_restart_persistence_and_language),
    ):
        note(name, fn)
    ok = all(v["passed"] for v in RES.values())
    app = QGuiApplication.primaryScreen()
    out = {"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES),
           "app_version": UI.APP_VERSION, "platform": os.environ.get("QT_QPA_PLATFORM", ""),
           "language": "zh-CN/en-US", "themes": ["lavender", "indigo", "celadon", "graphite"],
           "dpi": {"logical_dpi": int(app.logicalDotsPerInch()) if app else None, "device_pixel_ratio": float(app.devicePixelRatio()) if app else None},
           "window_logical": [1280, 800], "font_scale_percent": 100,
           "screenshots": sorted(p.name for p in (OUT / "screenshots").glob("*.png")) if (OUT / "screenshots").exists() else [],
           "results": RES}
    (OUT / "theme_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"], "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
