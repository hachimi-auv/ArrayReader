"""ZH: 1.3.0 实测反馈01 · 04 主题/悬浮提示/固定揭色隔离回归与取证：14 套主题、可搜索选择器、显式试色还原、单次确认、原生与自绘提示像素对比度、揭色帧与实时负载。

EN: ArrayReader 1.3.0 feedback 01 · 04 isolated regression and evidence for themes/tooltips/fixed reveal: 14 themes, searchable picker, explicit try-on restore, single commit, native and painted tooltip pixel contrast, reveal frames and live-load behaviour.
"""
from __future__ import annotations
import hashlib, json, os, shutil, sys, tempfile, time, traceback
from collections import Counter
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
_ROOT_FOR_ENV = Path(__file__).resolve().parents[3]
_TMP_ENV = tempfile.TemporaryDirectory(prefix="themes01_env_")
for _k in ("USERPROFILE", "APPDATA", "LOCALAPPDATA", "HOME", "XDG_CACHE_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME"):
    os.environ[_k] = _TMP_ENV.name

HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
# ZH: 复修01 证据重定向：可用环境变量把截图/帧目录指向本轮复验目录，避免覆盖旧轮 themes/evidence；默认路径保持不变。
# EN: Rework 01 evidence redirect: an env var can point screenshots/frames at this round's verification directory so the previous themes/evidence is not overwritten; the default path stays unchanged.
_EVIDENCE_OUT = os.environ.get("REWORK01_THEMES_EVIDENCE_OUT", "").strip()
OUT = Path(_EVIDENCE_OUT) if _EVIDENCE_OUT else ROOT / "08_验证" / "待复验" / "1.3.0实测反馈01" / "themes" / "evidence"
SHOTS = OUT / "screenshots"
FRAMES = OUT / "frames"
for _d in (OUT, SHOTS, FRAMES):
    _d.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(SRC))

from PySide6.QtCore import QEvent, QPoint, QPointF, QSettings, QStandardPaths, QTimer, Qt
from PySide6.QtGui import QColor, QFont, QHelpEvent, QImage, QMouseEvent, QPainter, QPixmap
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QMenu, QPushButton, QToolTip, QWidget

QStandardPaths.setTestModeEnabled(True)
APP = QApplication.instance() or QApplication([])
APP.setStyle("Fusion")

from arrayreader import i18n, resources as R
from arrayreader import protocol as P, simulator as S
from arrayreader import engine as E
from arrayreader import theme_contract as TC
from arrayreader.ui import mainwindow as UI, theme as TH
from arrayreader.ui import tooltip as TT, theme_transition as TR
from arrayreader.ui.theme_picker import ThemePicker, WorkbenchPreview
from arrayreader.ui.widgets import ElidedLabel

RES = {}


def case(name, fn):
    """ZH: 运行一个用例并记录通过状态/耗时/详情。 EN: Run one case and record its pass state, duration and detail."""
    t0 = time.perf_counter()
    try:
        detail = fn() or {}
        RES[name] = {"passed": True, "seconds": round(time.perf_counter() - t0, 3), "detail": detail}
        print("PASS", name, RES[name]["seconds"], flush=True)
    except Exception as exc:
        RES[name] = {"passed": False, "seconds": round(time.perf_counter() - t0, 3),
                     "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()[-4000:]}
        print("FAIL", name, RES[name]["error"], flush=True)
    return RES[name]["passed"]


class Harness:
    """ZH: 临时设置/引擎/离屏主窗口夹具，可指定已保存主题、语言与设置文件路径。 EN: Isolated settings/engine/offscreen MainWindow fixture with saved theme, language and settings path."""

    def __init__(self, boards=0, size=(1366, 768), saved_theme=None, language="zh-CN", settings_path=None):
        self.td = tempfile.TemporaryDirectory(prefix="themes01_")
        path = settings_path or str(Path(self.td.name) / "settings.ini")
        self.qs = QSettings(path, QSettings.IniFormat)
        if saved_theme is not None:
            self.qs.setValue("theme", saved_theme)
        self.qs.setValue("ui/language", language)
        self.qs.sync()
        self.e = E.Engine()
        self.w = UI.MainWindow(self.qs, engine=self.e)
        self.w.resize(*size); self.w.show(); APP.processEvents()
        self.e.stop(); self.e.start = lambda: None
        for i in range(int(boards)):
            self.e.add_simulator(S.make_l1(uid=bytes([0x91 + i]) * 12, roles=(1, 2), temp_value=3420 + 1000 * i))
        if boards:
            assert self.wait(lambda: len(self.e.boards) == boards and all(b.info for b in self.e.boards.values()), 6.0), "sim boards info timeout"
        self.boards = list(self.e.boards.values())
        self.w.set_language(language, persist=False)
        self.pump(0.12)

    def pump(self, sec=0.05):
        """ZH: 推进引擎并处理 Qt 事件。 EN: Advance the engine and process Qt events."""
        end = time.time() + float(sec)
        while time.time() < end:
            self.e.tick(); APP.processEvents(); time.sleep(0.002)
        APP.processEvents()

    def wait(self, cond, timeout=5.0):
        """ZH: 有界等待条件成立。 EN: Bounded wait for a condition."""
        end = time.time() + float(timeout)
        while time.time() < end:
            self.e.tick(); APP.processEvents()
            if cond():
                return True
            time.sleep(0.002)
        return bool(cond())

    def close(self):
        """ZH: 关闭窗口与引擎并清理临时设置。 EN: Close window/engine and clean temporary settings."""
        try:
            self.w._closed = True; self.w.timer.stop(); self.w.hide(); self.e.shutdown()
        except Exception:
            pass
        self.w.deleteLater(); APP.processEvents()
        self.td.cleanup()


def tt_cleanup():
    """ZH: 关闭已安装提示控制器并清理残留提示。 EN: Tear down any installed tooltip controller and clear leftover tips."""
    ctrl = TT.active_controller()
    if ctrl is not None:
        ctrl.teardown()
    try:
        QToolTip.hideText()
    except Exception:
        pass
    APP.processEvents()


def _move_over(picker, key):
    """ZH: 向列表视口发送真实鼠标移动，触发现有悬停逻辑。 EN: Send a real mouse move to the list viewport to exercise hover."""
    item = picker._preview_rows[key]; picker.items.scrollToItem(item); APP.processEvents(); picker.show(); APP.processEvents()
    rect = picker.items.visualItemRect(item); vp = picker.items.viewport()
    ev = QMouseEvent(QEvent.MouseMove, QPointF(rect.center()), QPointF(vp.mapToGlobal(rect.center())), Qt.NoButton, Qt.NoButton, Qt.NoModifier)
    APP.sendEvent(vp, ev)


def _click_row(picker, key):
    """ZH: 点击候选行，触发锁定试色。 EN: Click a candidate row to lock and preview."""
    item = picker._preview_rows[key]; picker.items.scrollToItem(item); APP.processEvents()
    rect = picker.items.visualItemRect(item)
    QTest.mouseClick(picker.items.viewport(), Qt.LeftButton, Qt.NoModifier, rect.center())


def selectable_keys(picker):
    """ZH: 返回当前筛选后可选主题键顺序。 EN: Return selectable theme keys in filtered order."""
    out = []
    for i in range(picker.items.count()):
        it = picker.items.item(i)
        key = it.data(Qt.UserRole)
        if key:
            out.append(key)
    return out


def group_headers(picker):
    """ZH: 返回当前筛选后分组标题文本。 EN: Return filtered group header labels."""
    out = []
    for i in range(picker.items.count()):
        it = picker.items.item(i)
        if it.data(Qt.UserRole):
            continue
        wdg = picker.items.itemWidget(it)
        out.append(wdg.text() if hasattr(wdg, "text") else "")
    return out


def swatch_hash(row):
    """ZH: 缩略图内容哈希（用于证明各主题缩略图不同）。 EN: Thumbnail content hash (proves theme thumbnails differ)."""
    im = row.swatch.grab().toImage().convertToFormat(QImage.Format_ARGB32)
    return hashlib.sha1(bytes(im.constBits())).hexdigest()[:12]


def contrast(fg, bg):
    """ZH: WCAG 对比度。 EN: WCAG contrast ratio."""
    return TH.contrast_ratio(fg, bg)


def tooltip_pixels(im, bg_hex, fg_hex, border_hex):
    """ZH: 统计提示位图：透明像素数、主体分布、边界像素、最深字形对比度（单像素上限，用于验收声明与实绘）。 EN: Measure a tooltip bitmap: transparent pixels, body distribution, border pixels and strongest glyph contrast (both declared and rendered)."""
    counts = Counter()
    transparent = 0
    for y in range(im.height()):
        for x in range(im.width()):
            c = im.pixelColor(x, y)
            if c.alpha() < 255:
                transparent += 1
            counts[c.name()] += 1
    top = counts.most_common(4)
    non_bg = [(contrast(name, bg_hex), name, n) for name, n in counts.items() if name.lower() not in (str(bg_hex).lower(), str(border_hex).lower())]
    non_bg.sort(reverse=True)
    return {"size": [im.width(), im.height()], "transparent_pixels": transparent, "top": top,
            "dominant": top[0][0] if top else "", "declared_contrast": round(contrast(fg_hex, bg_hex), 2),
            "glyph_max_contrast": round(non_bg[0][0], 2) if non_bg else 0.0,
            "border_pixels": counts.get(str(border_hex).lower(), 0) + counts.get(str(border_hex).upper(), 0)}


def composite_window_tip(win, bubble, path):
    """ZH: 把主窗口与顶层提示合成一张取证图（仅本地证据，不进发行包）。 EN: Composite the window and top-level tip into one evidence image (local only, never shipped)."""
    base = win.grab().toImage().convertToFormat(QImage.Format_ARGB32)
    tip = bubble.grab().toImage().convertToFormat(QImage.Format_ARGB32)
    painter = QPainter(base)
    rel = bubble.pos() - win.pos()
    painter.drawImage(int(rel.x()), int(rel.y()), tip)
    painter.end()
    base.save(str(path))
    return [int(rel.x()), int(rel.y()), tip.width(), tip.height()]


def apply_counter(win):
    """ZH: 包装主窗口 _apply_theme 记录 (key, persist) 调用。 EN: Wrap MainWindow._apply_theme to record (key, persist) calls."""
    calls = []
    orig = win._apply_theme
    def wrapped(key, persist=True):
        calls.append((str(key), bool(persist)))
        return orig(key, persist)
    win._apply_theme = wrapped
    return calls, orig


# ZH: 选择器用例。 EN: Picker tests.
def test_picker_structure_search_and_panel_preview():
    """ZH: 14 套+system 分组、缩略图、双语名称、搜索、方向键/悬停只更新面板预览。 EN: 14+system grouping, thumbnails, bilingual names, search and arrows/hover updating only the panel preview."""
    h = Harness(0, saved_theme="lavender")
    try:
        w = h.w
        calls, orig = apply_counter(w)
        p = ThemePicker(w, w.theme_id)
        p.show(); h.pump(0.12)
        keys = selectable_keys(p)
        assert keys == [TC.SYSTEM_THEME_ID] + list(TC.BUILTIN_THEME_IDS), keys
        assert len(p.names) == 15, len(p.names)
        assert group_headers(p) == [i18n.tr("ui.theme.group.system"), i18n.tr("ui.theme.group.light"), i18n.tr("ui.theme.group.dark"), i18n.tr("ui.theme.group.hc")], group_headers(p)
        # ZH: 分组块首项与数量。 EN: Group heads and counts.
        counts = []
        cur = None
        for i in range(p.items.count()):
            it = p.items.item(i)
            k = it.data(Qt.UserRole)
            if k is None:
                cur = 0; counts.append(0)
            else:
                counts[-1] += 1
        assert counts == [1, 6, 6, 2], counts
        # ZH: 中英双语名称与已应用勾选。 EN: Bilingual names and applied check.
        cel = p.items.itemWidget(p._preview_rows["celadon"])
        assert cel.title_label.text() == "浅色 · 青瓷" and cel.en_label.text() == "Light · Celadon", (cel.title_label.text(), cel.en_label.text())
        lav = p.items.itemWidget(p._preview_rows["lavender"])
        assert lav.mark_label.text() == "✓", lav.mark_label.text()
        assert p.preview_key() == "lavender" and p.preview_pane.current_key() == "lavender"
        assert not p.try_btn.isEnabled()
        assert calls == [], calls
        # ZH: 14 套缩略图彼此不同（system 行左右拼色也独立）。 EN: All 14 thumbnails differ (system split swatch also distinct).
        hashes = {k: swatch_hash(p.items.itemWidget(p._preview_rows[k])) for k in keys}
        assert len(set(hashes[k] for k in keys if k != "system")) == 14, hashes
        # ZH: 搜索中英名称/ID/分组，只更新面板预览与焦点。 EN: Search by zh/en name/ID/group updates only panel preview/focus.
        p.edit.setText("青瓷"); h.pump(0.08)
        assert selectable_keys(p) == ["celadon"] and p.preview_key() == "celadon" and calls == []
        p.edit.setText("Celadon"); h.pump(0.08)
        assert selectable_keys(p) == ["celadon"] and p.preview_key() == "celadon"
        p.edit.setText("高对比"); h.pump(0.08)
        assert selectable_keys(p) == ["contrast", "contrast-light"], selectable_keys(p)
        p.edit.setText("zzzz-no-such-theme"); h.pump(0.08)
        assert selectable_keys(p) == [] and p.status_label.text() == i18n.tr("ui.theme.no_match")
        assert calls == []
        p.edit.setText(""); h.pump(0.08)
        assert selectable_keys(p) == keys and p.preview_key() in keys
        # ZH: 方向键短暂合并后锁定并揭色；Esc 走反向取消，不保存。 EN: Arrows coalesce and lock a reveal; Esc cancels in reverse without saving.
        p.edit.setFocus()
        selected_before = p.preview_key()
        QTest.keyClick(p.edit, Qt.Key_Down); h.pump(0.14)
        arrow_key = p.preview_key()
        assert arrow_key != selected_before, (selected_before, arrow_key)
        assert calls and calls[-1] == (arrow_key, False) and w.theme_id == arrow_key, (calls, w.theme_id, arrow_key)
        QTest.keyClick(p.edit, Qt.Key_Escape); h.pump(0.60)
        assert not p.isVisible() and p.choice is None and calls[-1] == ("lavender", False) and w.theme_id == "lavender", (calls, w.theme_id)
        p.deleteLater(); h.pump(0.05)
        # ZH: 新的选择器：真实鼠标停留 250 ms 才试色；锁定/已应用标记和目标文字清楚。 EN: Fresh picker: real hover dwell reveals after 250 ms; lock/applied markers and target text are explicit.
        calls.clear()
        p = ThemePicker(w, w.theme_id); p.show(); h.pump(0.10)
        p.edit.setText(""); h.pump(0.05)
        target = "indigo"
        row_item = p._preview_rows[target]
        _move_over(p, target); h.pump(0.16)
        assert p.preview_key() == "lavender" and calls == [], (p.preview_key(), calls)
        h.pump(0.20)
        assert p.preview_key() == target and calls == [(target, False)] and w.theme_id == target, (p.preview_key(), calls, w.theme_id)
        assert p.preview_pane.current_key() == target
        assert p.items.itemWidget(row_item).mark_label.text() == "预览中"
        assert p.items.itemWidget(p._preview_rows["lavender"]).mark_label.text() == "✓"
        assert p.apply_btn.isEnabled() and p._display_for(target) in p.status_label.text(), (p.apply_btn.isEnabled(), p.status_label.text())
        real_hover = {"dwell_ms": 250, "previewed_after_dwell": p.preview_key() == target and calls == [(target, False)],
                      "apply_enabled": p.apply_btn.isEnabled()}
        # ZH: 选回原主题触发反向揭示并禁用应用；取消后不保存。 EN: Choosing the original row reverse-restores and disables Apply; cancel never saves.
        _click_row(p, "lavender"); h.pump(0.60)
        assert p.preview_key() == "lavender" and w.theme_id == "lavender" and calls[-1] == ("lavender", False), (p.preview_key(), w.theme_id, calls)
        assert not p.apply_btn.isEnabled() and w.settings.value("theme") == "lavender"
        p.reject(); h.pump(0.12)
        assert not p.isVisible() and p.choice is None
        p.deleteLater(); h.pump(0.05)
        # ZH: 窄屏紧凑列表：用初始即窄的宿主构造选择器；离屏下对已显示对话框动态缩放到紧凑后退出会触发 Qt 访问冲突，已记录待实机复核。 
        # EN: Narrow compact list: build the picker from an initially narrow host; dynamically resizing an already-shown dialog into compact mode crashes Qt at exit under offscreen and is recorded for real-machine review.
        hc = Harness(0, size=(560, 460), saved_theme="lavender")
        try:
            pc = ThemePicker(hc.w, hc.w.theme_id); pc.show(); hc.pump(0.12)
            assert pc._compact and not pc.preview_card.isVisible(), (pc.width(), pc._compact)
            assert pc.status_label.isVisible() and pc.status_label.text().strip()
            assert selectable_keys(pc) == [TC.SYSTEM_THEME_ID] + list(TC.BUILTIN_THEME_IDS)
            pc.reject(); hc.pump(0.06); pc.deleteLater(); hc.pump(0.04)
        finally:
            tt_cleanup(); hc.close()
        w._apply_theme = orig
        return {"rows": len(keys), "groups": counts, "thumbnails_distinct": len(set(hashes.values())),
                "real_hover": real_hover, "calls": calls}
    finally:
        tt_cleanup(); h.close()


def test_picker_try_on_restore_all_modes():
    """ZH: 试色反向取消：含 system 模式、Esc、失焦、关闭、转更新都反向恢复原主题且不写设置；确认只保存一次不重播。 EN: Preview reverse cancel: system mode, Esc, focus loss, close and update all reverse-restore without writing settings; confirmation saves once with no replay."""
    h = Harness(0, saved_theme="system")
    try:
        w = h.w
        calls, orig = apply_counter(w)
        def new_picker():
            p = ThemePicker(w, w.theme_id); p.show(); h.pump(0.10); return p
        # ZH: Esc 取消：反向恢复 system，不确认、不写设置。 EN: Esc cancels: reverse-restores system without confirming or writing settings.
        p = new_picker()
        _click_row(p, "indigo"); h.pump(0.50)
        assert calls == [("indigo", False)] and w.theme_id == "indigo" and p.trial_key() == "indigo", (calls, w.theme_id, p.trial_key())
        assert w.settings.value("theme") == "system"
        QTest.keyClick(p.edit, Qt.Key_Escape); h.pump(0.65)
        assert not p.isVisible() and p.choice is None and p.commit_count == 0
        assert calls == [("indigo", False), ("system", False)] and w.theme_id == "system" and w.settings.value("theme") == "system", (calls, w.theme_id)
        p.deleteLater(); h.pump(0.05)
        # ZH: 失焦取消：反向还原并重置选择，面板保持打开。 EN: Focus loss: reverse-restore and reset selection while the panel stays open.
        calls.clear(); p = new_picker()
        _click_row(p, "ember"); h.pump(0.50)
        assert calls == [("ember", False)] and w.theme_id == "ember"
        APP.sendEvent(p, QEvent(QEvent.WindowDeactivate)); h.pump(0.65)
        assert p.isVisible() and calls[-1] == ("system", False) and w.theme_id == "system" and p.trial_key() is None and p.preview_key() == "system", (calls, w.theme_id, p.preview_key())
        assert "当前" in p.status_label.text() and not p.apply_btn.isEnabled()
        p.reject(); h.pump(0.15); p.deleteLater(); h.pump(0.05)
        # ZH: 关闭按钮取消。 EN: Close button cancels.
        calls.clear(); p = new_picker()
        _click_row(p, "polar"); h.pump(0.50)
        QTest.mouseClick(p.close_btn, Qt.LeftButton); h.pump(0.65)
        assert not p.isVisible() and p.choice is None and calls == [("polar", False), ("system", False)] and w.theme_id == "system" and w.settings.value("theme") == "system", (calls, w.theme_id)
        p.deleteLater(); h.pump(0.05)
        # ZH: 转到软件更新：反向取消并请求同一个更新流程。 EN: Opening software updates cancels in reverse and requests the shared update flow.
        calls.clear(); p = new_picker()
        _click_row(p, "pine"); h.pump(0.50)
        QTest.mouseClick(p.update_btn, Qt.LeftButton); h.pump(0.65)
        assert not p.isVisible() and p.update_requested is True and p.choice is None
        assert calls[-1] == ("system", False) and w.theme_id == "system" and w.settings.value("theme") == "system", (calls, w.theme_id)
        p.deleteLater(); h.pump(0.05)
        # ZH: 试色后确认：一次写入、不重播、不闪回。 EN: Confirming a preview: one persist, no replay, no flash back.
        calls.clear(); p = new_picker()
        _click_row(p, "indigo"); h.pump(0.50)
        QTest.mouseClick(p.apply_btn, Qt.LeftButton); h.pump(0.25)
        assert not p.isVisible() and p.choice == "indigo" and p.commit_count == 1
        assert calls == [("indigo", False)], ("flash-back or replay", calls)
        assert w.theme_id == "indigo" and w.settings.value("theme") == "indigo"
        p.deleteLater(); h.pump(0.05)
        w._apply_theme = orig
        return {"calls": calls, "restored_theme": w.theme_id, "settings_theme": w.settings.value("theme")}
    finally:
        tt_cleanup(); h.close()


def test_picker_single_commit_and_same_theme_no_flash():
    """ZH: 单击只锁定试色，双击也不提交；应用/Enter 只保存一次；试色到位后确认不重播、不闪回。 EN: Single click only locks a preview and double-click never commits; Apply/Enter saves once; confirming a preview never replays or flashes back."""
    h = Harness(0, saved_theme="lavender")
    try:
        w = h.w
        calls, orig = apply_counter(w)
        def new_picker():
            p = ThemePicker(w, w.theme_id); p.show(); h.pump(0.10); return p
        # ZH: 单击只预览并锁定，不提交；点击“应用主题”才保存一次。 EN: A single click previews and locks only; Apply persists once.
        p = new_picker()
        _click_row(p, "celadon"); h.pump(0.50)
        assert p.isVisible() and p.choice is None and p.commit_count == 0 and p._locked_key == "celadon"
        assert calls == [("celadon", False)] and w.theme_id == "celadon" and w.settings.value("theme") == "lavender", (calls, w.theme_id, w.settings.value("theme"))
        QTest.mouseClick(p.apply_btn, Qt.LeftButton); h.pump(0.25)
        assert not p.isVisible() and p.choice == "celadon" and p.commit_count == 1
        assert calls == [("celadon", False)], ("confirmation must not replay apply_theme", calls)
        assert w.theme_id == "celadon" and w.settings.value("theme") == "celadon"
        assert p.confirm() is False and p.confirm(p._preview_rows["celadon"]) is False and p.commit_count == 1
        p.deleteLater(); h.pump(0.05)
        # ZH: 双击只锁定，不绕过确认；随后 Enter 才提交一次。 EN: Double-click only locks and never bypasses confirmation; Enter then commits once.
        p = new_picker()
        item = p._preview_rows["indigo"]; p.items.scrollToItem(item); h.pump(0.06); rect = p.items.visualItemRect(item)
        QTest.mouseDClick(p.items.viewport(), Qt.LeftButton, Qt.NoModifier, rect.center()); h.pump(0.50)
        assert p.isVisible() and p.choice is None and p.commit_count == 0, (p.isVisible(), p.choice, p.commit_count)
        assert p.preview_key() == "indigo" and p._locked_key == "indigo" and w.theme_id == "indigo" and w.settings.value("theme") == "celadon"
        QTest.keyClick(p.edit, Qt.Key_Return); h.pump(0.25)
        assert not p.isVisible() and p.choice == "indigo" and p.commit_count == 1 and w.settings.value("theme") == "indigo", (p.choice, p.commit_count, w.settings.value("theme"))
        p.deleteLater(); h.pump(0.05)
        # ZH: 搜索框 Enter 只提交界面显示的候选。 EN: Search Enter commits only the displayed candidate.
        calls.clear(); p = new_picker(); p.edit.setText("pine"); h.pump(0.08)
        assert p.preview_key() == "pine" and w.theme_id == "indigo"
        QTest.keyClick(p.edit, Qt.Key_Return); h.pump(0.25)
        assert not p.isVisible() and p.choice == "pine" and p.commit_count == 1 and w.settings.value("theme") == "pine", (p.choice, p.commit_count, w.settings.value("theme"))
        assert calls and calls[-1][0] == "pine" and w.theme_id == "pine", calls
        p.deleteLater(); h.pump(0.05)
        # ZH: 列表 Enter 同样只提交显示候选。 EN: List Enter commits the displayed candidate too.
        calls.clear(); p = new_picker(); p.items.setCurrentItem(p._preview_rows["ember"]); h.pump(0.06); p.items.setFocus()
        QTest.keyClick(p.items, Qt.Key_Return); h.pump(0.25)
        assert not p.isVisible() and p.choice == "ember" and p.commit_count == 1 and w.settings.value("theme") == "ember", (p.choice, p.commit_count, w.settings.value("theme"))
        p.deleteLater(); h.pump(0.05)
        # ZH: 试色已到位后确认同一主题：不先还原、不重播，仅保存一次。 EN: Confirming the tried-on theme does not restore or replay; it only persists once.
        w._apply_theme("lavender", persist=True); h.pump(0.10)
        calls.clear(); p = new_picker()
        _click_row(p, "graphite"); h.pump(0.50)
        assert calls == [("graphite", False)] and w.settings.value("theme") == "lavender", (calls, w.settings.value("theme"))
        QTest.mouseClick(p.apply_btn, Qt.LeftButton); h.pump(0.25)
        assert not p.isVisible() and p.choice == "graphite" and p.commit_count == 1
        assert calls == [("graphite", False)], ("flash-back restore or replay", calls)
        assert w.theme_id == "graphite" and w.settings.value("theme") == "graphite"
        p.deleteLater(); h.pump(0.05)
        w._apply_theme = orig
        return {"single_click_only_previews": True, "double_click_only_locks": True, "enter": ["pine", "ember"],
                "trial_same_no_flash": True, "final_calls": calls}
    finally:
        tt_cleanup(); h.close()


def test_picker_all14_apply_search_restart_and_fallback():
    """ZH: 14 套逐一搜索/预览/确认/应用/持久化、重启保持、system 保存、缺一套与全损坏回退。 EN: Apply all 14 via search/preview/confirm/persist, verify restart persistence, system saving, one-missing and all-corrupt fallback."""
    shared = tempfile.TemporaryDirectory(prefix="themes01_restart_")
    try:
        settings_path = str(Path(shared.name) / "restart.ini")
        h = Harness(0, saved_theme="lavender", settings_path=settings_path)
        try:
            w = h.w
            applied = []
            for tid in TC.BUILTIN_THEME_IDS:
                name = w.themes[tid]["name"]
                p = ThemePicker(w, w.theme_id); p.show(); h.pump(0.08)
                p.edit.setText(name); h.pump(0.06)
                # ZH: system 行的搜索文本包含其解析后的主题名，搜索“纸白”会同时命中 system 与 paper；显式选中具体目标再确认。 
                # EN: The system row's search blob includes its resolved theme names, so searching "paper" matches system and paper; explicitly select the concrete target before confirming.
                hits = selectable_keys(p)
                resolved_system = TH.resolve("system", w.themes).get("id")
                expected_hits = ["system", tid] if tid == resolved_system else [tid]
                assert hits == expected_hits, (tid, hits, expected_hits)
                if hits != [tid]:
                    p.items.setCurrentItem(p._preview_rows[tid]); h.pump(0.04)
                assert p.preview_key() == tid and p.preview_pane.current_key() == tid, (tid, p.preview_key())
                QTest.keyClick(p.edit, Qt.Key_Return); h.pump(0.08)
                assert not p.isVisible() and p.choice == tid and p.commit_count == 1, (tid, p.choice, p.commit_count)
                w._apply_theme(p.choice); h.pump(0.04)
                assert w.theme_id == tid and w.settings.value("theme") == tid, (tid, w.theme_id, w.settings.value("theme"))
                assert w.colors["bg"] == w.themes[tid]["colors"]["bg"] and w.colors["top"] == w.themes[tid]["colors"]["top"]
                applied.append(tid)
                p.deleteLater(); h.pump(0.03)
            assert len(applied) == 14
            # ZH: 英文搜索（当前语言 en-US）。 EN: English search (current language en-US).
            w.set_language("en-US", persist=False); h.pump(0.08)
            p = ThemePicker(w, w.theme_id); p.show(); h.pump(0.08)
            p.edit.setText("Light · Celadon"); h.pump(0.06)
            assert selectable_keys(p) == ["celadon"] and p.preview_key() == "celadon"
            assert p.items.itemWidget(p._preview_rows["celadon"]).title_label.text() == "Light · Celadon"
            p.reject(); h.pump(0.05); p.deleteLater()
            w.set_language("zh-CN", persist=False); h.pump(0.08)
            last = applied[-1]
        finally:
            h.close()
        # ZH: 重启持久化：新窗口读取同一设置，主题与颜色保持。 EN: Restart persistence: a new window reading the same settings keeps theme and colours.
        h2 = Harness(0, settings_path=settings_path)
        try:
            w2 = h2.w
            assert w2.theme_id == last and w2.settings.value("theme") == last, (w2.theme_id, last)
            assert w2.colors["bg"] == w2.themes[last]["colors"]["bg"]
            p = ThemePicker(w2, w2.theme_id); p.show(); h2.pump(0.10)
            assert p._preview_rows[last] is not None
            assert p.items.itemWidget(p._preview_rows[last]).mark_label.text() == "✓"
            # ZH: 保存 system 并再次重启。 EN: Save system and restart again.
            p.edit.setText(i18n.tr("msg.2d270c77e6ef")); h2.pump(0.08)
            assert "system" in selectable_keys(p)
            QTest.keyClick(p.edit, Qt.Key_Return); h2.pump(0.08)
            assert p.choice == "system" and p.commit_count == 1
            w2._apply_theme(p.choice); h2.pump(0.05)
            assert w2.theme_id == "system" and w2.settings.value("theme") == "system"
            p.deleteLater(); h2.pump(0.03)
        finally:
            h2.close()
        h3 = Harness(0, settings_path=settings_path)
        try:
            assert h3.w.theme_id == "system"
            assert h3.w.colors == TH.resolve("system", h3.w.themes)["colors"] or h3.w.colors["bg"] in ("#FFFFFF", "#F3F3F3", "#1F1F1F", "#181818")
        finally:
            h3.close()
        # ZH: 缺一套新主题（ember）回退：13+system 仍可选且告警；全损坏回退 paper/graphite 最小主题。 EN: Missing new theme (ember) fallback: 13+system still selectable with warning; all corrupt falls back to paper/graphite minimal.
        orig_dir = R.themes_dir
        src_themes = R.themes_dir()
        with tempfile.TemporaryDirectory() as td0:
            td = Path(td0)
            partial = td / "partial"; partial.mkdir()
            for fp in src_themes.glob("*.json"):
                if fp.stem != "ember":
                    shutil.copyfile(fp, partial / fp.name)
            R.themes_dir = lambda: partial
            try:
                hp = Harness(0, saved_theme="indigo")
                try:
                    wp = hp.w
                    assert len(wp.themes) == 13 and wp.themes and wp._theme_resource_warning != ""
                    pp = ThemePicker(wp, wp.theme_id); pp.show(); hp.pump(0.10)
                    assert len(selectable_keys(pp)) == 14 and "ember" not in selectable_keys(pp) and "system" in selectable_keys(pp)
                    pp.reject(); pp.deleteLater(); hp.pump(0.04)
                    partial_rows = 14
                finally:
                    hp.close()
            finally:
                R.themes_dir = orig_dir
            bad = td / "allbad"; bad.mkdir()
            for fp in src_themes.glob("*.json"):
                (bad / fp.name).write_text("{\"schema\":1,\"id\":\"" + fp.stem + "\"}", encoding="utf-8")
            R.themes_dir = lambda: bad
            try:
                hb = Harness(0)
                try:
                    wb = hb.w
                    assert len(wb.themes) == 2 and wb._theme_resource_warning != "" and set(wb.themes) == {"paper", "graphite"}
                    pb = ThemePicker(wb, wb.theme_id); pb.show(); hb.pump(0.10)
                    assert selectable_keys(pb) == ["system", "paper", "graphite"]
                    assert pb.preview_key() == "system" and pb.preview_pane.current_key() == "system"
                    pb.reject(); pb.deleteLater(); hb.pump(0.04)
                finally:
                    hb.close()
            finally:
                R.themes_dir = orig_dir
        return {"applied": applied, "restart_theme": last, "system_saved": True, "partial_rows": partial_rows, "minimal_rows": 3}
    finally:
        shared.cleanup()


TESTS = [
    ("picker_structure_search_panel_preview", test_picker_structure_search_and_panel_preview),
    ("picker_try_on_restore_all_modes", test_picker_try_on_restore_all_modes),
    ("picker_single_commit_no_flash", test_picker_single_commit_and_same_theme_no_flash),
    ("picker_all14_restart_fallback", test_picker_all14_apply_search_restart_and_fallback),
]


def main():
    """ZH: 运行取证用例并写结果 JSON。 EN: Run evidence cases and write the result JSON."""
    for name, fn in TESTS:
        case(name, fn)
    payload = {"suite": "themes-picker", "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
               "python": sys.version.split()[0], "results": RES,
               "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES)}
    (OUT / "themes_picker_result.json").write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v["passed"] for k, v in RES.items()}, ensure_ascii=False))
    return 0 if payload["total"] and payload["passed"] == payload["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
