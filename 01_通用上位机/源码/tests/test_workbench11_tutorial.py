"""ZH: 工作台交互与传感器库01 · 11/12/13 使用教程：课程/浮层/入口/演示零副作用/双板不打断/窄窗与双语证据。

EN: Workbench 01 · 11/12/13 Tutorial: curriculum, overlay, entries, zero-side-effect demo, two-board non-interruption, narrow window and bilingual evidence.
"""
from __future__ import annotations
import hashlib
import json
import os
import sys
import tempfile
import time
import traceback
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
HERE = Path(__file__).resolve().parent; SRC = HERE.parent; ROOT = SRC.parents[1]
OUT = ROOT / "08_验证" / "待复验" / "工作台交互与传感器库01" / "11_使用教程"
sys.path.insert(0, str(SRC)); sys.path.insert(0, str(HERE))
from PySide6.QtCore import QSettings, QStandardPaths, Qt, QPoint, QEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (QApplication, QWidget, QPushButton, QLineEdit, QVBoxLayout, QHBoxLayout,
                               QGridLayout, QScrollArea, QLabel)

QStandardPaths.setTestModeEnabled(True)
APP = QApplication.instance() or QApplication([])
RES = {}

from arrayreader import i18n as I18N
from arrayreader import tutorial as T
from arrayreader import protocol as P
from arrayreader.engine import Engine
from arrayreader import recording_store as RS
from arrayreader.ui import font_scale as FS
from arrayreader.ui import mainwindow as UI
from arrayreader.ui import tutorial as U

APP_NAME = UI.APP_VERSION


def pump(sec=0.08):
    end = time.perf_counter() + float(sec)
    while time.perf_counter() < end:
        APP.processEvents(); time.sleep(0.003)
    APP.processEvents()


def wait_for(cond, timeout=7.0):
    end = time.perf_counter() + float(timeout)
    while time.perf_counter() < end:
        APP.processEvents()
        try:
            if cond():
                return True
        except Exception:
            pass
        time.sleep(0.004)
    try:
        return bool(cond())
    except Exception:
        return False


def note(name, fn):
    t0 = time.perf_counter()
    try:
        detail = fn() or {}
        RES[name] = {"passed": True, "seconds": round(time.perf_counter() - t0, 3), "detail": detail}
        print("PASS", name, RES[name]["seconds"], flush=True)
    except Exception as exc:
        RES[name] = {"passed": False, "seconds": round(time.perf_counter() - t0, 3),
                     "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()[-7000:]}
        print("FAIL", name, RES[name]["error"], flush=True)


def _tmp(name):
    return Path(tempfile.mkdtemp(prefix="wb11_" + name + "_"))


def _qs(root: Path, language="zh-CN", theme="lavender", font_scale=100):
    qs = QSettings(str(root / "settings.ini"), QSettings.IniFormat)
    qs.setValue("theme", theme); qs.setValue("ui/language", language); qs.setValue("ui/font_scale", font_scale)
    qs.sync()
    return qs


def _snapshot_files(roots):
    out = {}
    for root in roots:
        try:
            root = Path(root)
            if not root.exists():
                continue
            for p in sorted(root.rglob("*")):
                if p.is_file():
                    try:
                        out[str(p)] = (p.stat().st_size, hashlib.sha256(p.read_bytes()).hexdigest()[:16])
                    except Exception:
                        out[str(p)] = (-1, "")
        except Exception:
            pass
    return out


def _tree_files(root: Path):
    out = []
    root = Path(root)
    if root.exists():
        for p in sorted(root.rglob("*")):
            try:
                if p.is_file():
                    out.append((str(p.relative_to(root)).replace("\\", "/"), p.stat().st_size))
            except Exception:
                pass
    return out


def _cmd_counts(e, b, kinds=(P.START, P.START_DIR, P.STOP)):
    out = {k: 0 for k in kinds}
    for pid in list((getattr(b, "ports", {}) or {}).values()):
        p = e.ports.get(pid)
        if p is None:
            continue
        for k in kinds:
            out[k] += int(p.cmd_counts.get(k, 0))
    return out


# ---------------------------------------------------------------------------
# Synthetic hosts | ZH: 合成宿主（不读写真实设备/设置）
# ---------------------------------------------------------------------------
class FakeHost(QWidget):
    "ZH: 带全部稳定 objectName 的合成宿主，用于验证演示零副作用/高亮/回退/键盘，不连接任何设备。 EN: Synthetic host with all stable objectNames for demo zero-side-effects/highlight/fallback/keyboard; connects no devices."

    def __init__(self, name="fake", *, size=(1000, 700), missing=(), language="zh-CN"):
        super().__init__()
        self.root = _tmp(name)
        self.settings = _qs(self.root, language=language)
        self.resize(*size); self.setWindowTitle("Tutorial synthetic host")
        self.page = 0
        self.action_log: list[str] = []
        self.calls = {"page": 0, "locator": 0, "start": 0, "stop": 0, "record": 0, "save": 0, "write": 0}
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Synthetic workbench (tests only)"))
        self.editor = QLineEdit("7.5")
        self.editor.setObjectName("tutorialTestEditor")
        lay.addWidget(self.editor)
        grid = QGridLayout()
        self.targets = {}
        ids = [tid for tid in T.TARGET_IDS if tid not in set(missing)]
        for i, tid in enumerate(ids):
            sel = U.TARGET_SELECTORS[tid]
            btn = QPushButton(tid)
            btn.setObjectName(sel.object_names[0])
            btn.setFixedHeight(28)
            btn.clicked.connect(lambda checked=False, t=tid: self.action_log.append(t))
            grid.addWidget(btn, i // 3, i % 3)
            self.targets[tid] = btn
        lay.addLayout(grid)
        self.stop_all_btn = self.targets.get("device.stop_all")
        if self.stop_all_btn is None:
            self.stop_all_btn = QPushButton("stop all")
            self.stop_all_btn.setObjectName("tutorialStopAll")
            self.stop_all_btn.clicked.connect(lambda: self.action_log.append("stop_all"))
            lay.addWidget(self.stop_all_btn)
            self.targets["device.stop_all"] = self.stop_all_btn
        lay.addStretch(1)

    def _set_page(self, i):
        self.page = int(i)
        self.calls["page"] += 1

    def closeEvent(self, ev):
        super().closeEvent(ev)


class ScrollHost(QWidget):
    "ZH: 含滚动容器的合成宿主，用于验证目标滚出视口时的回退与“定位到这里”滚动。 EN: Synthetic host with a scroll area to verify offscreen fallback and Locate scrolling."

    def __init__(self):
        super().__init__()
        self.root = _tmp("scroll")
        self.settings = _qs(self.root)
        self.resize(900, 520)
        self.page = 0
        lay = QVBoxLayout(self)
        self.editor = QLineEdit("7.5")
        lay.addWidget(self.editor)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        inner = QWidget()
        il = QVBoxLayout(inner)
        il.addSpacing(700)
        self.target = QPushButton("deep rate input")
        self.target.setObjectName("tutorialRateInput")
        il.addWidget(self.target)
        il.addSpacing(700)
        self.scroll.setWidget(inner)
        lay.addWidget(self.scroll, 1)


class Case:
    "ZH: 真实 MainWindow 的隔离测试夹具：临时设置、临时草稿区/最近索引、不联网、不安装。 EN: Isolated real MainWindow fixture: temp settings, temp draft workspace/recent index, no network, no installation."

    def __init__(self, name, *, size=(1280, 800), language="zh-CN", theme="lavender", font_scale=100, with_store=True, root=None):
        self.name = name
        self.root = Path(root) if root is not None else _tmp("case_" + name)
        self.qs = _qs(self.root, language=language, theme=theme, font_scale=font_scale) if root is None else QSettings(str(self.root / "settings.ini"), QSettings.IniFormat)
        self.e = Engine()
        self.store = RS.RecordingStore(workspace_root=self.root / "ws", recent_index_path=self.root / "recent.json") if with_store else None
        self.w = UI.MainWindow(self.qs, engine=self.e, auto_update_check=False, poll_update_close=False,
                               software_service=None, recording_store=self.store)
        self.w.resize(*size); self.w.show(); pump(0.25)
        if language != "zh-CN":
            self.w.set_language(language, persist=False); pump(0.12)
        self.shots = OUT / "screenshots"; self.shots.mkdir(parents=True, exist_ok=True)
        self.hooks = None

    def snap(self, name):
        self.shots.mkdir(parents=True, exist_ok=True)
        f = self.shots / name
        self.w.grab().save(str(f))
        return str(f)

    def snap_widget(self, widget, name):
        self.shots.mkdir(parents=True, exist_ok=True)
        f = self.shots / name
        widget.grab().save(str(f))
        return str(f)

    def cleanup(self, *, close_window=False):
        w = self.w; e = self.e
        try:
            ctrl = getattr(w, "tutorial_controller", None)
            if ctrl is not None:
                ctrl.force_close("cleanup")
        except Exception:
            pass
        try:
            for p in list(getattr(w, "_save_panels", {}).values()):
                try:
                    p._closed_done = True; p.close(); p.deleteLater()
                except Exception:
                    pass
        except Exception:
            pass
        if close_window:
            try:
                w.close(); pump(0.15)
            except Exception:
                pass
            return
        try:
            for b in list(e.boards.values()):
                try:
                    if getattr(b, "recorder", None) is not None:
                        w._finalize_active_recording(b.key, show_panel=False)
                except Exception:
                    pass
            w._closed = True; w.timer.stop(); w.hide(); e.shutdown()
        except Exception:
            pass
        try:
            if self.store is not None:
                self.store.close()
        except Exception:
            pass
        try:
            w.deleteLater(); pump(0.06)
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Engine / curriculum / storage | ZH: 引擎、7 步课程、进度与策略
# ---------------------------------------------------------------------------
def test_engine_curriculum_storage_and_policy():
    assert T.TUTORIAL_VERSION == "1.3.1-2"
    topics = T.list_topics()
    assert [t.id for t in topics] == list(T.TOPIC_IDS), [t.id for t in topics]
    assert len(topics) == 8, len(topics)
    qs = T.get_topic("quick_start")
    assert qs.total == 7 and [s.id for s in qs.steps] == [
        "choose_board", "connect_sim", "configure_rate", "check_wiring", "view_data", "record_export", "finish"]
    # 2 个新增专题：12 传感器档案/上电复用、13 大板接小阵列（含仅电阻/换片）
    sp = T.get_topic("sensor_profile")
    assert "profile_poweron" in [s.id for s in sp.steps] and "profile_resistance_only" in [s.id for s in sp.steps]
    assert "profile_change" in [s.id for s in sp.steps] and "profile_fixed" in [s.id for s in sp.steps]
    sa = T.get_topic("small_array")
    assert "small_size" in [s.id for s in sa.steps] and "small_unused" in [s.id for s in sa.steps] and "small_apply" in [s.id for s in sa.steps]
    assert "sensor_resistance_only" in [s.id for s in T.get_topic("sensor_pressure").steps]
    assert "sensor_change" in [s.id for s in T.get_topic("sensor_pressure").steps]
    # 稳定目标/动作 ID 与选择器映射一一覆盖
    used_targets = {x for t in topics for s in t.steps for x in s.targets}
    used_actions = {s.action_id for t in topics for s in t.steps}
    assert used_targets == set(T.TARGET_IDS), (used_targets ^ set(T.TARGET_IDS))
    assert used_actions == set(T.ACTION_IDS), (used_actions ^ set(T.ACTION_IDS))
    assert set(U.TARGET_SELECTORS) == set(T.TARGET_IDS)
    assert all(s.targets and s.id and s.action_id and s.completion_signal for t in topics for s in t.steps)
    # 双语课程键齐全; 文案不含占位 [key]
    old = I18N.current_language()
    try:
        for lang in ("zh-CN", "en-US"):
            I18N.set_language(lang)
            for topic in topics:
                for key in (topic.title_key, topic.summary_key):
                    txt = I18N.tr(key)
                    assert txt and not txt.startswith("[") and key not in txt, (lang, key, txt)
                for step in topic.steps:
                    for key in (step.title_key, step.body_key, step.hint_key, step.done_key):
                        txt = I18N.tr(key)
                        assert txt and not txt.startswith("[") and key not in txt, (lang, key, txt)
            for target in T.TARGET_IDS:
                txt = I18N.tr("ui.tutorial.target.%s.label" % target)
                assert txt and not txt.startswith("["), (lang, target, txt)
        misses = [m for m in I18N.missing_keys() if str(m[1]).startswith("ui.tutorial.")]
        assert not misses, misses[:5]
    finally:
        I18N.set_language(old)
    # 进度存储：只写 version/topic/step；跳过标记分开且无端口/路径/设备身份
    raw = {}
    store = T.TutorialStorage(raw)
    assert T.entries_available(store) is True and len(store.resume_info() or ()) == 0
    prog = store.save_progress("quick_start", 2)
    assert prog.step == 2 and set(raw) == set(T.PROGRESS_KEYS), raw
    assert raw[T.KEY_VERSION] == T.TUTORIAL_VERSION and raw[T.KEY_TOPIC] == "quick_start" and raw[T.KEY_STEP] == 2
    flat = json.dumps(raw, ensure_ascii=False).lower()
    for bad in ("com", "port", "path", "device", "uid"):
        assert bad not in flat, (bad, flat)
    assert store.first_run_done() is False and store.first_run_hint_due() is True
    store.dismiss_first_run()
    assert store.first_run_done() is True and set(raw) == set(T.TUTORIAL_KEYS), raw
    assert raw[T.KEY_FIRST_RUN] == "1"
    # 会话：恢复/从头/新用户重播/完成/继续语义
    s = T.TutorialSession(store)
    st = s.start("quick_start")
    assert st.id == "configure_rate" and s.index == 2 and s.resumed is True, (s.index, s.resumed)
    assert s.next() and s.step.id == "check_wiring" and s.index == 3
    s2 = T.TutorialSession(store)
    s2.start("quick_start")
    assert s2.index == 3 and s2.resumed is True, "continue from saved step"
    s2.start("quick_start", from_start=True)
    assert s2.index == 0 and s2.resumed is False, "from start"
    s2.start("sensor_pressure")
    assert s2.index == 0 and s2.topic_id == "sensor_pressure"
    # 跳过本步只推进讲解；不执行动作
    s2.start("quick_start", from_start=True)
    assert s2.skip_step() and s2.index == 1 and s2.skip_count == 1
    # 第一次从头走到最后一步并完成；完成后继续不可用，入口仍可重播
    for _ in range(6):
        s2.next()
    assert s2.is_last and s2.step.id == "finish" and not s2.next()
    assert s2.finish() and s2.finished and store.load_progress().is_finished
    assert store.resume_info() is None, "finished progress is not resumable"
    assert T.entries_available(store) and [t.id for t in T.list_topics()] == list(T.TOPIC_IDS)
    s3 = T.TutorialSession(store)
    s3.start("quick_start")
    assert s3.index == 0 and s3.resumed is False and not s3.finished, "replay after completion starts at step 1"
    assert s3.entries() and len(s3.entries()) == 8
    # 新用户（空存储，同机新配置）：首次提示重新出现，入口一直可用
    fresh = T.TutorialStorage({})
    assert fresh.first_run_hint_due() is True and fresh.resume_info() is None
    fs = T.TutorialSession(fresh)
    assert fs.start("quick_start").id == "choose_board" and fs.index == 0 and len(fs.entries()) == 8
    assert T.MODE_DEMO == "demo" and T.TutorialSession(fresh).mode == "demo", "demo is default"
    # 版本不符/损坏进度：不套用旧步骤，不抛异常
    bad = {T.KEY_VERSION: "0.9", T.KEY_TOPIC: "quick_start", T.KEY_STEP: 5}
    assert T.TutorialStorage(bad).load_progress() is None
    bad2 = {T.KEY_VERSION: T.TUTORIAL_VERSION, T.KEY_TOPIC: "nope", T.KEY_STEP: 1}
    assert T.TutorialStorage(bad2).load_progress() is None
    bad3 = {T.KEY_VERSION: T.TUTORIAL_VERSION, T.KEY_TOPIC: "quick_start", T.KEY_STEP: 99}
    assert T.TutorialStorage(bad3).load_progress() is None
    # 只读/关闭策略：有实验或草稿 -> 只读；演示关闭不提醒；跟着操作且模拟运行 -> 提醒但不自动停止
    clean = T.TutorialEnvironment()
    assert T.follow_policy(clean).read_only is False
    exp = T.TutorialEnvironment(experiment_active=True, running_sim_boards=("sim:l1",), board_labels={"sim:l1": "L1 · 模拟"})
    pol = T.follow_policy(exp)
    assert pol.read_only and pol.reason_key == "ui.tutorial.follow.readonly_experiment", pol
    draft = T.TutorialEnvironment(drafts_pending=True)
    assert T.follow_policy(draft).read_only and T.follow_policy(draft).reason_key == "ui.tutorial.follow.readonly_drafts"
    both = T.TutorialEnvironment(experiment_active=True, drafts_pending=True)
    assert T.follow_policy(both).reason_key == "ui.tutorial.follow.readonly_both"
    assert T.close_plan(T.MODE_DEMO, exp).needs_warning is False, "demo never warns/stops"
    plan = T.close_plan(T.MODE_FOLLOW, exp)
    assert plan.needs_warning and plan.running_sim_boards == ("sim:l1",)
    assert T.close_plan(T.MODE_FOLLOW, clean).needs_warning is False
    # 完成判据：只读状态映射，未知/未满足为 False；步骤/完成 ID 稳定
    comp = T.evaluate_completion(qs.step(0), {"board_chosen": True})
    assert comp.satisfied and comp.signal == "board_chosen" and comp.label_key == "ui.tutorial.completion.board_chosen"
    assert T.evaluate_completion(qs.step(0), {}).satisfied is False
    assert T.evaluate_completion(qs.step(0), None).satisfied is False
    s3.start("quick_start")
    assert s3.completion({"board_chosen": True}).satisfied and "board_chosen" in s3.completed_signals
    # 完整步骤数：快速 7，其它专题均可独立启动
    assert all(t.total >= 5 for t in topics)
    # 默认存储仅在本机用户设置；QSettings 适配器同样只写教程键
    root = _tmp("engine_qs")
    qs_obj = QSettings(str(root / "s.ini"), QSettings.IniFormat)
    qs_obj.setValue("theme", "lavender"); qs_obj.sync()
    qstore = T.TutorialStorage(qs_obj)
    qstore.save_progress("small_array", 4); qstore.dismiss_first_run()
    keys = sorted(k for k in qs_obj.allKeys() if str(k).startswith("ui/tutorial/"))
    assert keys == sorted(T.TUTORIAL_KEYS), keys
    assert qstore.load_progress().topic == "small_array" and qstore.load_progress().step == 4
    assert qs_obj.value("theme") == "lavender", "non-tutorial settings untouched"
    return {"topics": 8, "quick_steps": 7, "sensor_profile_steps": sp.total, "small_array_steps": sa.total,
            "targets": len(T.TARGET_IDS), "actions": len(T.ACTION_IDS), "progress_keys": list(T.PROGRESS_KEYS),
            "storage_only_tutorial_keys": keys}


# ---------------------------------------------------------------------------
# Demo / follow / fallback / keyboard | ZH: 演示零副作用、跟随高亮、定位回退、键盘
# ---------------------------------------------------------------------------
def test_demo_mode_zero_side_effects_and_seven_steps():
    h = FakeHost("demo"); h.show(); pump(0.12)
    before_files = [p for p, _sz in _tree_files(h.root) if p != "settings.ini"]
    before_non_tutorial = {k: str(v) for k, v in _qs_all(h.settings).items() if not str(k).startswith("ui/tutorial/")}
    c = U.create_tutorial(h, storage=T.TutorialStorage(h.settings), timer_ms=80, env_poll_ms=200)
    c.start("quick_start", from_start=True, mode="demo"); pump(0.22)
    assert c.active and c.card.isVisible() and not c.spotlight.isVisible(), "demo uses card only, no spotlight"
    assert c.compact_bar.isHidden()
    assert c.card.demo.isVisible() and "教程演示" in c.card.demo.caption()
    assert c.card.badge.text() == I18N.tr("ui.tutorial.mode.demo_badge")
    assert "只看演示" in c.card.notice.text() or "Demo only" in c.card.notice.text()
    expected = ["choose_board", "connect_sim", "configure_rate", "check_wiring", "view_data", "record_export", "finish"]
    seen, titles, kinds = [], [], []
    for i in range(7):
        assert c.index == i and c.session.step.id == expected[i], (c.index, c.session.step.id)
        assert c.card.step_count.text() == "步骤 %d / 7" % (i + 1), c.card.step_count.text()
        assert c.card.title.text().strip() and not c.card.title.text().startswith("[")
        assert c.card.body.text().strip() and c.card.hint.text().strip()
        assert c.last_target is None and c.last_targets == [], "demo must not resolve/highlight real targets"
        assert c.card.demo.isVisible() and c.card.demo.kind() in U.DEMO_KINDS.values()
        seen.append(c.session.step.id); titles.append(c.card.title.text()); kinds.append(c.card.demo.kind())
        if i < 6:
            QTest.mouseClick(c.card.next_btn, Qt.LeftButton); pump(0.09)
    assert seen == expected and len(set(titles)) == 7, titles
    assert c.session.is_last and c.card.finish_btn.isVisible() and not c.card.next_btn.isVisible()
    assert c.card.again_btn.isVisible() and c.card.back_btn.isVisible() and not c.card.skip_btn.isVisible()
    QTest.mouseClick(c.card.finish_btn, Qt.LeftButton); pump(0.12)
    assert c.session.finished and c.card.title.text() == I18N.tr("ui.tutorial.completion.title")
    assert c.card.again_btn.isVisible() and c.card.back_btn.isVisible()
    c.snap_ok = True
    # “再学一项” opens the topic menu (all 8 topics), starts nothing by itself
    QTest.mouseClick(c.card.again_btn, Qt.LeftButton); pump(0.12)
    menu = c.entry_menu
    assert menu is not None and menu.isVisible()
    topic_actions = [a for a in menu.actions() if a.objectName().startswith("tutorialEntry_")]
    assert len(topic_actions) == 8, [a.objectName() for a in topic_actions]
    # entries stay available after completion; restart quick start from menu
    act = next(a for a in topic_actions if a.objectName() == "tutorialEntry_quick_start")
    assert act.text() == I18N.tr("ui.tutorial.entry.restart_topic", _0=I18N.tr("ui.tutorial.topic.quick_start.title")), act.text()
    if APP.activePopupWidget() is not None:
        APP.activePopupWidget().close(); pump(0.05)
    act.trigger(); pump(0.12)
    assert c.active and c.index == 0 and not c.session.finished and c.session.step.id == "choose_board"
    # no host action / page / locator call; no fake data; targets untouched
    assert h.action_log == [] and h.calls["page"] == 0 and h.calls["locator"] == 0
    assert all(w.isVisible() and w.isEnabled() for w in h.targets.values())
    # only tutorial keys changed; no file written under temp root except settings.ini content
    after_files = [p for p, _sz in _tree_files(h.root) if p != "settings.ini"]
    assert after_files == before_files, (before_files, after_files)
    after_non_tutorial = {k: str(v) for k, v in _qs_all(h.settings).items() if not str(k).startswith("ui/tutorial/")}
    assert after_non_tutorial == before_non_tutorial, "no non-tutorial setting changed"
    tut_keys = sorted(str(k) for k in h.settings.allKeys() if str(k).startswith("ui/tutorial/"))
    assert set(tut_keys) <= set(T.TUTORIAL_KEYS), tut_keys
    assert set(tut_keys) == set(T.TUTORIAL_KEYS), tut_keys
    assert str(h.settings.value(T.KEY_TOPIC)) == "quick_start" and str(h.settings.value(T.KEY_STEP)) == "0"
    assert c.last_error == ""
    c.force_close("test")
    return {"steps": seen, "titles": titles, "demo_kinds": kinds, "host_actions": 0, "page_calls": 0,
            "files_unchanged": True, "tutorial_keys": tut_keys}


def _qs_all(qs):
    "ZH: 读取 QSettings 全部键值（测试辅助）。 EN: Read all QSettings keys/values (test helper)."
    out = {}
    try:
        for k in qs.allKeys():
            out[str(k)] = qs.value(k)
    except Exception:
        pass
    return out


def test_follow_highlight_click_through_and_keyboard():
    h = FakeHost("follow"); h.show(); pump(0.12)
    h.editor.setFocus(); pump(0.05)
    c = U.create_tutorial(h, storage=T.TutorialStorage(h.settings), timer_ms=80, env_poll_ms=200)
    c.start("quick_start", from_start=True, mode="follow"); pump(0.22)
    assert c.last_target is not None and c.last_target.target_id == "welcome.select_board" and c.last_target.status == "ok"
    assert c.spotlight.isVisible() and c.card.isVisible() and c.spotlight.highlight_rect() == c.last_target.rect
    assert c.spotlight.geometry() == h.rect(), (c.spotlight.geometry(), h.rect())
    tr, cr = c.last_target.rect, c.card_rect
    assert cr.isValid() and not cr.intersects(tr.adjusted(-4, -4, 4, 4)), (cr, tr)
    stop_rect = UI_rect(h, h.stop_all_btn)
    assert not cr.intersects(stop_rect.adjusted(-4, -4, 4, 4)), (cr, stop_rect)
    # 真实命中：目标与停止按钮中心都属于原控件（浮层透明/不挡）
    assert h.childAt(tr.center()) is h.targets["welcome.select_board"], h.childAt(tr.center())
    assert h.childAt(stop_rect.center()) is h.stop_all_btn, h.childAt(stop_rect.center())
    QTest.mouseClick(h.targets["welcome.select_board"], Qt.LeftButton); pump(0.06)
    QTest.mouseClick(h.stop_all_btn, Qt.LeftButton); pump(0.06)
    assert h.action_log == ["welcome.select_board", "device.stop_all"]
    # Next/Prev 只推进讲解，不代替任何真实动作
    QTest.mouseClick(c.card.next_btn, Qt.LeftButton); pump(0.12)
    assert c.index == 1 and c.session.step.id == "connect_sim"
    assert h.action_log == ["welcome.select_board", "device.stop_all"]
    assert "device.stop_all" in h.action_log and h.calls["start"] == 0 and h.calls["stop"] == 0 and h.calls["record"] == 0
    # 焦点保留在正在编辑的输入框；点击卡片按钮（NoFocus）不抢焦点
    h.editor.setFocus(); pump(0.06)
    fw = APP.focusWidget()
    assert fw is h.editor
    QTest.mouseClick(c.card.prev_btn, Qt.LeftButton); pump(0.1)
    assert c.index == 0 and APP.focusWidget() is fw, (APP.focusWidget(), fw)
    # 编辑输入框时左右键不劫持；Alt+左右仍可切换
    h.editor.setText("7.5"); h.editor.setFocus(); pump(0.05)
    QTest.keyClick(h.editor, Qt.Key_Right); pump(0.06)
    assert c.index == 0, "plain Right in editor must move the cursor, not advance"
    QTest.keyClick(h.editor, Qt.Key_Right, Qt.AltModifier); pump(0.12)
    assert c.index == 1, c.index
    h.editor.clearFocus(); h.setFocus(); pump(0.06)
    QTest.keyClick(h, Qt.Key_Right); pump(0.1); assert c.index == 2
    QTest.keyClick(h, Qt.Key_Left); pump(0.1); assert c.index == 1
    # Esc 退出：不弹模态、不触发设备动作、不阻塞窗口关闭
    QTest.keyClick(h, Qt.Key_Escape); pump(0.14)
    assert c.active is False and not c.card.isVisible() and not c.spotlight.isVisible()
    assert h.action_log == ["welcome.select_board", "device.stop_all"]
    assert c.last_error == ""
    # 教程激活时关闭窗口不被阻挡
    h2 = FakeHost("close"); h2.show(); pump(0.1)
    c2 = U.create_tutorial(h2, storage=T.TutorialStorage(h2.settings), timer_ms=80)
    c2.start("quick_start", from_start=True, mode="follow"); pump(0.12)
    assert c2.active and c2.card.isVisible()
    h2.close(); pump(0.18)
    assert not h2.isVisible(), "window close must never be blocked by tutorial overlay"
    c2.force_close("test")
    return {"highlight_target": "welcome.select_board", "card_not_over_target_or_stop": True,
            "clicks_through": ["target", "stop_all"], "keyboard": ["Right_blocked_in_editor", "Alt+Right", "Left", "Esc"],
            "focus_preserved": True, "window_close": True}


def UI_rect(host, widget):
    from PySide6.QtCore import QRect
    return QRect(widget.mapTo(host, QPoint(0, 0)), widget.size())


def test_fallback_locate_readonly_and_close_warning():
    h = FakeHost("fallback"); h.show(); pump(0.12)
    env_holder = {"env": T.TutorialEnvironment()}
    located = []
    def locator(host, tid):
        located.append(tid)
        w = host.targets.get(tid)
        if w is not None:
            w.show(); w.setEnabled(True)
        return {"ok": w is not None, "target": tid, "actions": ["custom:show"]}
    c = U.create_tutorial(h, storage=T.TutorialStorage(h.settings), locator=locator,
                          environment_probe=lambda host: env_holder["env"], timer_ms=80, env_poll_ms=150)
    c.start("quick_start", from_start=True, mode="follow"); pump(0.14)
    c.next(); pump(0.14)
    assert c.session.step.id == "connect_sim"
    btn = h.targets["board_center.connect"]
    btn.hide(); pump(0.08); c.refresh(force=True); pump(0.1)
    assert c.last_target is not None and c.last_target.status == "hidden", c.last_target
    assert c.card.fallback.isVisible() and c.card.locate_btn.isVisible() and c.card.locate_btn.isEnabled()
    assert "隐藏" in c.card.fallback_reason.text() or "hidden" in c.card.fallback_reason.text(), c.card.fallback_reason.text()
    assert c.card.fallback_inline.text().strip()
    assert c.spotlight.isVisible() and c.spotlight.highlight_rect().isEmpty()
    QTest.mouseClick(c.card.locate_btn, Qt.LeftButton); pump(0.18)
    assert located == ["board_center.connect"], located
    assert c.last_target.status == "ok" and not c.card.fallback.isVisible()
    assert c.spotlight.highlight_rect() == c.last_target.rect
    # 禁用控件：说明原因与下一步，不显示定位按钮
    c.session.go_to(4); c.refresh(force=True); pump(0.1)
    for tid in ("heat.start", "heat.view"):
        h.targets[tid].setEnabled(False)
    pump(0.08); c.refresh(force=True); pump(0.1)
    assert c.session.step.id == "view_data" and c.last_target.status == "disabled", (c.last_target.status if c.last_target else None)
    assert c.card.fallback.isVisible() and not c.card.locate_btn.isVisible()
    assert "不可用" in c.card.fallback_reason.text() or "unavailable" in c.card.fallback_reason.text(), c.card.fallback_reason.text()
    assert c.card.fallback_inline.text().strip()
    for tid in ("heat.start", "heat.view"):
        h.targets[tid].setEnabled(True)
    # 只读：有实验/模拟运行中；隐藏目标 -> 回退 + 定位禁用 + 不调用定位/不切页
    env_holder["env"] = T.TutorialEnvironment(experiment_active=True, running_sim_boards=("sim:l1",),
                                              board_labels={"sim:l1": "L1 · 模拟"})
    c.refresh(force=True); pump(0.12)
    assert c.read_only and c.session.policy.reason_key == "ui.tutorial.follow.readonly_experiment"
    assert "只读" in c.card.notice.text() or "read-only" in c.card.notice.text(), c.card.notice.text()
    assert c.card.badge.text() == I18N.tr("ui.tutorial.mode.readonly_badge")
    for tid in ("heat.start", "heat.view"):
        h.targets[tid].hide()
    pump(0.08); c.refresh(force=True); pump(0.1)
    assert c.last_target.status == "hidden"
    assert c.card.locate_btn.isVisible() and not c.card.locate_btn.isEnabled()
    n = len(located)
    assert c.locate_current() is False and len(located) == n, "read-only locate must not call locator"
    assert c.last_locate.get("blocked") == "read-only", c.last_locate
    assert h.calls["page"] == 0, "read-only must not switch page"
    assert c.last_error == ""
    c.force_close("test1")
    for tid in ("heat.start", "heat.view"):
        h.targets[tid].show()
    # 演示模式：即使环境中有运行中的模拟板，关闭也不提醒/不停止
    c2 = U.create_tutorial(h, storage=T.TutorialStorage({}), environment_probe=lambda host: env_holder["env"], timer_ms=80)
    c2.start("quick_start", from_start=True, mode="demo"); pump(0.12)
    c2.request_close(); pump(0.1)
    assert c2.close_dialog is None and c2.active is False and h.action_log == []
    # 跟着操作 + 用户手动开始了模拟会话：关闭提醒，提供显式返回/退出不停止/取消；无自动 STOP
    returns = []
    def ret_cb(key):
        returns.append(key)
    c3 = U.create_tutorial(h, storage=T.TutorialStorage({}), environment_probe=lambda host: env_holder["env"],
                           return_to_board=ret_cb, timer_ms=80)
    c3.start("quick_start", from_start=True, mode="follow"); pump(0.12)
    assert c3.read_only is True
    r = c3.request_close(); pump(0.14)
    assert r == "warning" and c3.close_dialog is not None and c3.close_dialog.isVisible()
    assert c3.close_dialog.windowTitle() == I18N.tr("ui.tutorial.close.running_title")
    assert c3.active and len(c3.close_dialog.return_buttons) == 1
    assert any("L1 · 模拟" in l.text() for l in c3.close_dialog.findChildren(QLabel)), "warning names still-running simulator"
    QTest.mouseClick(c3.close_dialog.cancel_btn, Qt.LeftButton); pump(0.12)
    assert c3.active and c3.close_dialog is None, "cancel keeps tutorial open"
    c3.request_close(); pump(0.12)
    QTest.mouseClick(c3.close_dialog.exit_btn, Qt.LeftButton); pump(0.12)
    assert c3.active is False and returns == [] and h.action_log == [], "exit keeps running; no STOP"
    c3.start("quick_start", from_start=True, mode="follow"); pump(0.12)
    c3.request_close(); pump(0.12)
    QTest.mouseClick(c3.close_dialog.return_buttons[0], Qt.LeftButton); pump(0.14)
    assert returns == ["sim:l1"] and c3.active is False and h.action_log == [], "explicit return only selects board, never clicks/stops"
    assert c3.last_error == ""
    # 缺失目标：不抛异常；仍可按映射打开相关页面并提示未找到，下一步继续可用
    hm = FakeHost("missing", missing=("board_center.connect",)); hm.show(); pump(0.12)
    cm = U.create_tutorial(hm, storage=T.TutorialStorage(hm.settings), timer_ms=80)
    cm.start("quick_start", from_start=True, mode="follow"); pump(0.12)
    cm.next(); pump(0.14)
    assert cm.session.step.id == "connect_sim" and cm.last_target is not None and cm.last_target.status == "missing", (cm.last_target.status if cm.last_target else None)
    assert cm.card.fallback.isVisible() and cm.card.locate_btn.isVisible() and cm.card.locate_btn.isEnabled()
    assert "未找到" in cm.card.fallback_reason.text() or "not found" in cm.card.fallback_reason.text(), cm.card.fallback_reason.text()
    before_pages = hm.calls["page"]
    QTest.mouseClick(cm.card.locate_btn, Qt.LeftButton); pump(0.2)
    assert hm.calls["page"] == before_pages + 1 and cm.last_locate.get("target") == "board_center.connect"
    assert cm.last_target.status == "missing" and cm.card.fallback.isVisible()
    assert "已打开相关页面" in cm.card.fallback_reason.text() or "related page" in cm.card.fallback_reason.text(), cm.card.fallback_reason.text()
    cm.next(); pump(0.12)
    assert cm.session.step.id == "configure_rate" and cm.last_error == ""
    cm.force_close("test"); hm.close(); pump(0.08)
    # 滚出视口：offscreen 回退 + 定位滚动到目标
    sh = ScrollHost(); sh.show(); pump(0.12)
    sc = U.create_tutorial(sh, storage=T.TutorialStorage(sh.settings), timer_ms=80)
    sc.start("quick_start", from_start=True, mode="follow")
    sc.next(); sc.next(); pump(0.16)
    assert sc.session.step.id == "configure_rate"
    sh.scroll.verticalScrollBar().setValue(0); pump(0.1); sc.refresh(force=True); pump(0.1)
    assert sc.last_target is not None and sc.last_target.target_id == "side.rate" and sc.last_target.status == "offscreen", (sc.last_target.status if sc.last_target else None)
    assert sc.card.fallback.isVisible() and sc.card.locate_btn.isVisible() and sc.card.locate_btn.isEnabled()
    q = sc.locate_current(); pump(0.22)
    assert q is True and "scroll" in sc.last_locate.get("actions", []), sc.last_locate
    assert sc.last_target.status == "ok" and not sc.card.fallback.isVisible()
    assert sc.last_error == ""
    sc.force_close("test"); sh.close(); pump(0.08)
    return {"fallback_states": ["hidden", "disabled", "offscreen"], "locate_actions": ["custom:show", "scroll"],
            "read_only_blocks_locate": True, "close_warning": ["return", "exit_keep", "cancel"], "no_stop": True}


# ---------------------------------------------------------------------------
# Real MainWindow: entries, first run, restart/resume/replay | ZH: 真实窗口入口与首次进入
# ---------------------------------------------------------------------------
def test_real_entry_hooks_skip_restart_resume_replay_and_new_user():
    c = Case("entries", size=(1280, 800))
    w = c.w; e = c.e
    assert w.page == UI.PAGE_WELCOME and not e.boards and not e.ports
    focus_before = APP.focusWidget()
    hooks = U.install_entry_hooks(w); pump(0.35)
    ctrl = w.tutorial_controller
    assert hooks.controller is ctrl and getattr(w, "tutorial_hooks", None) is hooks
    wb = hooks.welcome_button
    assert wb is not None and wb.objectName() == "tutorialWelcomeBtn" and wb.isVisible()
    assert wb.text() == I18N.tr("ui.tutorial.entry.welcome")
    b0 = w.welcome_buttons[0]
    assert wb.parentWidget() is b0.parentWidget(), "Tutorial button shares the Select-board area"
    yb = wb.mapTo(w, QPoint(0, 0)).y(); y0 = b0.mapTo(w, QPoint(0, 0)).y()
    assert abs(yb - y0) <= 90, (yb, y0)
    # 首次非阻塞提示：非模态、不抢焦点、不遮停止键
    hint = hooks.hint
    assert hint is not None and hint.isVisible(), "first-run hint shows on first entry"
    assert APP.activeModalWidget() is None, "hint must not be modal"
    assert hint.text.text() == I18N.tr("ui.tutorial.first_run.welcome")
    hf = APP.focusWidget()
    assert hf is focus_before, "first-run hint must not steal focus: %r != %r" % (hf, focus_before)
    assert not hint.isAncestorOf(hf) if hf is not None else True
    hr = UI_rect(w, hint); assert w.rect().contains(hr), (hr, w.size())
    stop_rect = UI_rect(w, w.stop_all_btn) if w.stop_all_btn.isVisible() else None
    if stop_rect is not None:
        assert not hint.geometry().intersects(stop_rect), "hint must not cover stop control"
    c.snap("01_welcome_tutorial_entry_hint_zh.png")
    # 跳过：持久化；常驻入口仍在
    QTest.mouseClick(hint.skip_btn, Qt.LeftButton); pump(0.18)
    assert not hint.isVisible() and ctrl.storage.first_run_done(), "skip persists"
    assert wb.isVisible() and len(ctrl.entries()) == 8 and all(t.id in T.TOPIC_IDS for t in ctrl.entries())
    # 帮助菜单入口
    help_menu = w.menus["help"]
    acts = [a for a in help_menu.actions() if a.objectName() == "tutorialHelpAction"]
    assert len(acts) == 1 and acts[0] is hooks.help_action
    assert hooks.help_action.text() == I18N.tr("ui.tutorial.entry.help_action")
    # 欢迎页按钮 -> 专题菜单（8 项，无继续项）
    QTest.mouseClick(wb, Qt.LeftButton); pump(0.18)
    menu = ctrl.entry_menu
    assert menu is not None and menu.isVisible(), "welcome tutorial button opens topic menu"
    items = [a for a in menu.actions() if a.objectName().startswith("tutorialEntry_")]
    assert len(items) == 8, [a.objectName() for a in items]
    assert not any(a.objectName() == "tutorialEntryResume" for a in menu.actions())
    if APP.activePopupWidget() is not None:
        APP.activePopupWidget().close(); pump(0.08)
    # 命令面板条目
    cp = UI.CommandPalette(w); names = [n for n, _cb in cp.commands]; cp.deleteLater()
    assert any("快速上手" in n for n in names), names[-6:]
    assert any("选择专题" in n for n in names), names[-6:]
    # 帮助菜单动作 -> 同一专题菜单
    hooks.help_action.trigger(); pump(0.16)
    assert ctrl.entry_menu is not None and ctrl.entry_menu.isVisible()
    if APP.activePopupWidget() is not None:
        APP.activePopupWidget().close(); pump(0.08)
    # 帮助页入口按钮
    w._set_page(UI.PAGE_HELP); pump(0.25)
    hbp = hooks.help_page_button
    assert hbp is not None and hbp.objectName() == "tutorialHelpButton" and hbp.isVisible()
    assert hbp.text() == I18N.tr("ui.tutorial.entry.help_page")
    c.snap("16_help_page_entry_zh.png")
    QTest.mouseClick(hbp, Qt.LeftButton); pump(0.18)
    assert ctrl.entry_menu is not None and ctrl.entry_menu.isVisible()
    if APP.activePopupWidget() is not None:
        APP.activePopupWidget().close(); pump(0.08)
    # 从菜单启动快速上手，推进到第 2 步保存进度
    w._set_page(UI.PAGE_WELCOME); pump(0.2)
    ctrl.open_entry(anchor=wb); pump(0.18)
    menu = ctrl.entry_menu
    act = next(a for a in menu.actions() if a.objectName() == "tutorialEntry_quick_start")
    if APP.activePopupWidget() is not None:
        APP.activePopupWidget().close(); pump(0.08)
    act.trigger(); pump(0.3)
    assert ctrl.active and ctrl.index == 0 and ctrl.mode == "demo"
    assert ctrl.card.isVisible() and "教程演示" in ctrl.card.demo.caption()
    ctrl.next(); pump(0.14)
    assert ctrl.index == 1 and ctrl.session.step.id == "connect_sim"
    info = ctrl.storage.resume_info()
    assert info is not None and info.topic_id == "quick_start" and info.step == 1, info
    assert not e.boards and not e.ports, "tutorial and entry hooks create no device"
    ctrl.force_close("restart"); pump(0.12)
    root = c.root
    c.cleanup()
    # 重启同一配置：首次提示不再出现；入口仍在；继续上次可用
    c2 = Case("entries_restart", root=root, size=(1280, 800)); w2 = c2.w
    hooks2 = U.install_entry_hooks(w2); pump(0.4)
    ctrl2 = w2.tutorial_controller
    assert hooks2.hint is not None and not hooks2.hint.isVisible(), "skip survives restart"
    assert hooks2.welcome_button is not None and hooks2.welcome_button.isVisible()
    cp2 = UI.CommandPalette(w2); names2 = [n for n, _cb in cp2.commands]; cp2.deleteLater()
    assert any("继续上次" in n for n in names2), names2[-6:]
    m2 = ctrl2.build_entry_menu()
    resume = [a for a in m2.actions() if a.objectName() == "tutorialEntryResume"]
    assert len(resume) == 1 and "继续上次" in resume[0].text(), [a.text() for a in m2.actions()]
    resume[0].trigger(); pump(0.3)
    assert ctrl2.active and ctrl2.index == 1 and ctrl2.session.step.id == "connect_sim", ctrl2.index
    for _ in range(5):
        ctrl2.next()
    assert ctrl2.session.is_last and ctrl2.session.step.id == "finish"
    ctrl2.finish(); pump(0.15)
    assert ctrl2.session.finished and ctrl2.storage.resume_info() is None
    ctrl2.force_close("finish"); pump(0.12)
    c2.cleanup()
    # 同机完成后再打开（共享电脑/重播）：入口不隐藏；从头开始；无继续项
    c3 = Case("entries_replay", root=root, size=(1280, 800)); w3 = c3.w
    hooks3 = U.install_entry_hooks(w3); pump(0.4)
    ctrl3 = w3.tutorial_controller
    assert hooks3.hint is not None and not hooks3.hint.isVisible()
    assert hooks3.welcome_button is not None and hooks3.welcome_button.isVisible()
    m3 = ctrl3.build_entry_menu()
    assert len([a for a in m3.actions() if a.objectName().startswith("tutorialEntry_")]) == 8
    assert not any(a.objectName() == "tutorialEntryResume" for a in m3.actions())
    act3 = next(a for a in m3.actions() if a.objectName() == "tutorialEntry_quick_start")
    assert "重新开始" in act3.text(), act3.text()  # used before -> replayed from start
    act3.trigger(); pump(0.3)
    assert ctrl3.active and ctrl3.index == 0 and ctrl3.session.step.id == "choose_board"
    assert "教程演示" in ctrl3.card.demo.caption()
    ctrl3.force_close("replay"); c3.cleanup()
    # 同机新人（全新本机配置）：提示重新出现，入口始终在
    c4 = Case("entries_newuser", size=(1280, 800)); w4 = c4.w
    hooks4 = U.install_entry_hooks(w4); pump(0.4)
    assert hooks4.hint is not None and hooks4.hint.isVisible(), "fresh settings is a new user"
    assert hooks4.welcome_button is not None and hooks4.welcome_button.isVisible()
    assert len(w4.tutorial_controller.entries()) == 8
    c4.cleanup()
    return {"entries": ["welcome", "help_menu", "help_page", "palette"], "topics": 8,
            "first_run_hint": "shown_nonmodal_no_focus_steal", "skip_restart": True, "resume": True,
            "replay_after_finish": True, "new_user_hint": True, "devices_created": 0}


# ---------------------------------------------------------------------------
# Real MainWindow: follow highlight, locate to boards, language switch | ZH: 真实跟随/定位
# ---------------------------------------------------------------------------
def test_real_follow_locate_and_language_switch():
    c = Case("realfollow", size=(1280, 800)); w = c.w; e = c.e
    hooks = U.install_entry_hooks(w); pump(0.35)
    if hooks.hint is not None and hooks.hint.isVisible():
        QTest.mouseClick(hooks.hint.skip_btn, Qt.LeftButton); pump(0.12)
    ctrl = w.tutorial_controller
    ctrl.start("quick_start", from_start=True, mode="follow"); pump(0.3)
    assert ctrl.last_target is not None and ctrl.last_target.target_id == "welcome.select_board" and ctrl.last_target.status == "ok"
    assert ctrl.spotlight.isVisible() and ctrl.spotlight.highlight_rect() == ctrl.last_target.rect
    assert ctrl.spotlight.geometry() == w.rect(), (ctrl.spotlight.geometry(), w.rect())
    assert ctrl.card.isVisible() and ctrl.card.demo.isHidden()
    assert w.rect().contains(ctrl.card_rect) and not ctrl.card_rect.intersects(ctrl.last_target.rect.adjusted(-4, -4, 4, 4))
    c.snap("05_follow_quickstart_step1_zh.png")
    # 下一步不切页、不创建设备；目标隐藏 -> 回退 + 定位可用
    QTest.mouseClick(ctrl.card.next_btn, Qt.LeftButton); pump(0.28)
    assert ctrl.index == 1 and ctrl.session.step.id == "connect_sim"
    assert w.page == UI.PAGE_WELCOME, "Next must not navigate by itself"
    assert ctrl.last_target is not None and ctrl.last_target.status == "hidden", ctrl.last_target
    assert ctrl.card.fallback.isVisible() and ctrl.card.locate_btn.isVisible() and ctrl.card.locate_btn.isEnabled()
    c.snap("06_follow_fallback_locate_zh.png")
    # 定位到这里：只打开板卡中心，不创建设备/不连接/不发命令
    QTest.mouseClick(ctrl.card.locate_btn, Qt.LeftButton); pump(0.35)
    assert w.page == UI.PAGE_BOARDS, w.page
    assert not e.boards and not e.ports, "locate must never create/connect boards"
    assert ctrl.last_target is not None and ctrl.last_target.status == "ok", (ctrl.last_target.status if ctrl.last_target else None)
    assert not ctrl.card.fallback.isVisible() and ctrl.spotlight.highlight_rect() == ctrl.last_target.rect
    assert "page:boards" in ctrl.last_locate.get("actions", []), ctrl.last_locate
    c.snap("07_follow_board_center_connect_zh.png")
    # 下一步到帧率：仍在板卡页（不自动跳转），目标为现有 rate_combo 或新输入
    QTest.mouseClick(ctrl.card.next_btn, Qt.LeftButton); pump(0.28)
    assert ctrl.session.step.id == "configure_rate"
    assert w.page == UI.PAGE_BOARDS
    assert ctrl.last_target is not None and ctrl.last_target.target_id in ("side.rate", "side.mode") and ctrl.last_target.status in ("ok", "disabled"), (ctrl.last_target.status if ctrl.last_target else None, ctrl.last_target.target_id if ctrl.last_target else None)
    if ctrl.last_target.status == "disabled":
        assert ctrl.card.fallback.isVisible() and ctrl.card.locate_btn.isHidden(), "disabled rate without a board explains why"
        assert "不可用" in ctrl.card.fallback_reason.text() or "unavailable" in ctrl.card.fallback_reason.text().lower(), ctrl.card.fallback_reason.text()
    else:
        assert ctrl.spotlight.highlight_rect() == ctrl.last_target.rect
    assert w.rect().contains(ctrl.card_rect)
    # 切英文：标题/徽标/模式按钮跟随；不重建窗口、不发命令
    w.set_language("en-US", persist=False); pump(0.35); ctrl.refresh(force=True); pump(0.12)
    assert "rate" in ctrl.card.title.text().lower() or "continuous" in ctrl.card.title.text().lower(), ctrl.card.title.text()
    assert ctrl.card.badge.text() == I18N.tr("ui.tutorial.mode.follow_badge")
    assert ctrl.card.mode_demo.text() == I18N.tr("ui.tutorial.mode.demo")
    assert hooks.welcome_button is not None and hooks.welcome_button.text() == I18N.tr("ui.tutorial.entry.welcome")
    assert ctrl.last_error == ""
    w.set_language("zh-CN", persist=False); pump(0.35); ctrl.refresh(force=True); pump(0.12)
    assert ctrl.card.title.text() == I18N.tr("ui.tutorial.step.quick_start.configure_rate.title")
    assert not e.boards and not e.ports, "follow tutorial never creates devices"
    ctrl.force_close("test"); pump(0.1)
    c.cleanup()
    return {"follow_targets": ["welcome.select_board", "board_center.connect"], "locate_actions": ["page:boards"],
            "devices_created": 0, "page_after_next": "unchanged", "language_switch": True}


# ---------------------------------------------------------------------------
# Real MainWindow: language/font/theme/narrow/compact/window close | ZH: 真实视觉与自适应
# ---------------------------------------------------------------------------
def test_real_language_font_theme_narrow_and_close():
    c = Case("realvisual", size=(1280, 800)); w = c.w; e = c.e
    hooks = U.install_entry_hooks(w); pump(0.35)
    if hooks.hint is not None and hooks.hint.isVisible():
        QTest.mouseClick(hooks.hint.skip_btn, Qt.LeftButton); pump(0.12)
    ctrl = w.tutorial_controller
    ctrl.start("quick_start", from_start=True, mode="demo"); pump(0.3)
    assert ctrl.card.isVisible() and ctrl.card.demo.isVisible() and ctrl.last_error == ""
    # 英文：文案、徽标、入口按钮即时切换，不重建窗口、不发命令
    w.set_language("en-US", persist=False); pump(0.38); ctrl.refresh(force=True); pump(0.14)
    assert "Choose" in ctrl.card.title.text() or "simulator" in ctrl.card.title.text().lower(), ctrl.card.title.text()
    assert ctrl.card.badge.text() == I18N.tr("ui.tutorial.mode.demo_badge")
    assert hooks.welcome_button is not None and hooks.welcome_button.text() == I18N.tr("ui.tutorial.entry.welcome")
    assert ctrl.last_error == ""
    c.snap("08_demo_quickstart_en.png")
    # 中文 + 150% 字号：排版重算、卡片仍在窗口内、样式字号按 150% 缩放
    w.set_language("zh-CN", persist=False); pump(0.38); ctrl.refresh(force=True); pump(0.14)
    assert ctrl.card.title.text() == I18N.tr("ui.tutorial.step.quick_start.choose_board.title")
    w._set_font_scale(150, persist=False); pump(0.4); ctrl.refresh(force=True); pump(0.18)
    assert ctrl.last_error == ""
    assert ctrl.card.pct == 150 and ctrl.card.demo.pct == 150, (ctrl.card.pct, ctrl.card.demo.pct)
    assert "font-size:%dpx" % FS.scaled_px(17, 150) in ctrl.card.styleSheet(), "card uses scaled font-size"
    assert w.rect().contains(ctrl.card_rect), (ctrl.card_rect, w.size())
    assert ctrl.card.demo.isVisible(), "demo canvas shrinks instead of clipping"
    c.snap("10_font150_demo_zh.png")
    # 主题切换：浮层使用当前主题色（深色 graphite），不是写死浅色
    w._set_font_scale(100, persist=False); pump(0.35); ctrl.refresh(force=True); pump(0.12)
    w._apply_theme("graphite", persist=False); pump(0.38); ctrl.refresh(force=True); pump(0.15)
    assert ctrl.card.colors.get("bg") == w.colors.get("bg") and ctrl.card.colors.get("accent") == w.colors.get("accent"), (ctrl.card.colors.get("bg"), w.colors.get("bg"))
    assert ctrl.last_error == ""
    c.snap("11_dark_theme_demo_zh.png")
    w._apply_theme("lavender", persist=False); pump(0.35); ctrl.refresh(force=True); pump(0.12)
    # 窄窗 520×360：降为底部可收起步骤条，展开显示说明；键盘仍可用
    w.resize(520, 360); pump(0.38); ctrl.refresh(force=True); pump(0.18)
    assert ctrl.compact and ctrl.compact_bar.isVisible() and not ctrl.card.isVisible()
    br = ctrl.bar_rect
    assert br.width() <= 520 and br.bottom() <= 360 and br.left() >= 0 and br.top() >= 0, br
    assert ctrl.compact_bar.badge.text() == I18N.tr("ui.tutorial.mode.demo_badge")
    assert ctrl.last_error == ""
    c.snap("09_narrow_520x360_collapsed_zh.png")
    QTest.mouseClick(ctrl.compact_bar.expand_btn, Qt.LeftButton); pump(0.28)
    assert ctrl.compact_expanded and ctrl.compact_bar.body_wrap.isVisible()
    br2 = ctrl.bar_rect
    assert br2.height() > 80 and br2.bottom() <= 360, br2
    c.snap("15_narrow_520x360_expanded_zh.png")
    QTest.keyClick(w, Qt.Key_Right); pump(0.16)
    assert ctrl.index == 1, ctrl.index
    QTest.keyClick(w, Qt.Key_Escape); pump(0.16)
    assert not ctrl.active and not ctrl.compact_bar.isVisible()
    assert not e.boards and not e.ports
    # 教程激活时窗口关闭键不被拦截
    ctrl.start("quick_start", from_start=True, mode="demo"); pump(0.25)
    assert ctrl.active and ctrl.compact_bar.isVisible()
    w.close(); pump(0.3)
    assert not w.isVisible(), "tutorial overlay must not block window close"
    c.cleanup()
    # 默认工作区不在欢迎页：首次提示指向 帮助 → 使用教程，可一次关闭
    c2 = Case("nonwelcome_hint", size=(1024, 640)); w2 = c2.w
    w2._set_page(UI.PAGE_HELP); pump(0.3)
    hooks2 = U.install_entry_hooks(w2); pump(0.42)
    assert hooks2.hint is not None and hooks2.hint.isVisible()
    assert hooks2.hint.text.text() == I18N.tr("ui.tutorial.first_run.non_welcome")
    assert hooks2.hint.start_btn.text() == I18N.tr("ui.tutorial.first_run.open")
    assert hooks2.hint.skip_btn.text() == I18N.tr("ui.tutorial.first_run.dismiss")
    c2.snap("17_first_run_hint_help_page_zh.png")
    QTest.mouseClick(hooks2.hint.skip_btn, Qt.LeftButton); pump(0.15)
    assert not hooks2.hint.isVisible() and w2.tutorial_controller.storage.first_run_done()
    c2.cleanup()
    return {"languages": ["zh-CN", "en-US"], "font_150_stylesheet": True, "theme": "graphite+lavender",
            "narrow": [520, 360], "compact_collapsible": True, "esc": True, "window_close_not_blocked": True,
            "non_welcome_hint": True}


# ---------------------------------------------------------------------------
# Real MainWindow: demo zero side effects incl. file list | ZH: 真实演示零副作用与文件清单
# ---------------------------------------------------------------------------
def test_real_demo_zero_side_effects_and_file_list():
    c = Case("realdemo", size=(1280, 800)); w = c.w; e = c.e
    hooks = U.install_entry_hooks(w); pump(0.36)
    assert hooks.hint is not None and hooks.hint.isVisible()
    QTest.mouseClick(hooks.hint.skip_btn, Qt.LeftButton); pump(0.15)
    ctrl = w.tutorial_controller
    # 仅快照沙盒内目录与应用数据目录（若在临时区）；避免触碰真实用户目录
    temp_root = Path(tempfile.gettempdir()).resolve()
    roots = [c.root]
    for loc in (QStandardPaths.AppLocalDataLocation, QStandardPaths.AppConfigLocation, QStandardPaths.AppDataLocation):
        try:
            p = Path(QStandardPaths.writableLocation(loc)).resolve()
            if temp_root in p.parents or p == temp_root:
                roots.append(p)
        except Exception:
            pass
    files_before = _snapshot_files(roots)
    non_tut_before = {k: str(v) for k, v in _qs_all(c.qs).items() if not str(k).startswith("ui/tutorial/")}
    ws_before = _tree_files(c.root / "ws")
    recent_before = _snapshot_files([c.root / "recent.json"])
    # 完整 7 步演示 + 完成；再启动 9×9 大板接小阵列演示到未用线步骤
    ctrl.start("quick_start", from_start=True, mode="demo"); pump(0.28)
    c.snap("02_demo_quickstart_step1_zh.png")
    for _ in range(3):
        QTest.mouseClick(ctrl.card.next_btn, Qt.LeftButton); pump(0.12)
    assert ctrl.session.step.id == "check_wiring"
    c.snap("03_demo_quickstart_step4_wiring_zh.png")
    for _ in range(3):
        QTest.mouseClick(ctrl.card.next_btn, Qt.LeftButton); pump(0.12)
    assert ctrl.session.is_last and ctrl.session.step.id == "finish"
    c.snap("12_demo_quickstart_finish_zh.png")
    QTest.mouseClick(ctrl.card.finish_btn, Qt.LeftButton); pump(0.16)
    assert ctrl.session.finished
    c.snap("13_demo_completion_zh.png")
    ctrl.start("small_array", from_start=True, mode="demo"); pump(0.25)
    ctrl.session.go_to(2); ctrl.refresh(force=True); pump(0.16)
    assert ctrl.session.step.id == "small_unused"
    c.snap("04_demo_small_array_unused_zh.png")
    assert ctrl.last_error == "", ctrl.last_error
    assert ctrl.card.demo.step_id == "small_unused", (ctrl.card.demo.step_id, ctrl.last_view.get("step_id"))
    assert ctrl.card.demo.kind() == "k_unused", (ctrl.session.step.id, ctrl.last_view.get("step_id"), ctrl.card.demo.step_id, ctrl.card.demo.kind(), ctrl.last_view.get("demo_visible"))
    ctrl.start("sensor_profile", from_start=True, mode="demo"); pump(0.25)
    assert ctrl.session.step.id == "profile_choose"
    ctrl.force_close("test"); pump(0.12)
    # 无设备/端口/命令/草稿；文件清单只允许 settings.ini 内容变化（仅教程键）
    assert not e.boards and not e.ports, "demo creates no device or port"
    assert _tree_files(c.root / "ws") == ws_before, "workspace file tree unchanged"
    assert _snapshot_files([c.root / "recent.json"]) == recent_before, "recent index unchanged"
    files_after = _snapshot_files(roots)
    changed = sorted(k for k in set(files_before) | set(files_after) if files_before.get(k) != files_after.get(k))
    assert all(Path(k).name == "settings.ini" for k in changed), changed
    non_tut_after = {k: str(v) for k, v in _qs_all(c.qs).items() if not str(k).startswith("ui/tutorial/")}
    assert non_tut_after == non_tut_before, "no non-tutorial setting changed"
    tut_vals = {str(k): str(c.qs.value(k)) for k in c.qs.allKeys() if str(k).startswith("ui/tutorial/")}
    assert set(tut_vals) <= set(T.TUTORIAL_KEYS), tut_vals
    assert ctrl.last_error == ""
    c.cleanup()
    return {"run_steps": ["quick_start 7/7 + finish", "small_array step3 unused", "sensor_profile step1"],
            "device_commands": 0, "workspace_files_unchanged": True, "recent_unchanged": True,
            "changed_files": changed, "tutorial_settings": tut_vals, "snapshot_roots": [str(r) for r in roots]}


# ---------------------------------------------------------------------------
# Real MainWindow: two-board experiment + recording uninterrupted | ZH: 双板实验不打断
# ---------------------------------------------------------------------------
def test_real_two_board_experiment_and_recording_uninterrupted():
    c = Case("twoboard", size=(1280, 800)); w = c.w; e = c.e
    hooks = U.install_entry_hooks(w); pump(0.36)
    if hooks.hint is not None and hooks.hint.isVisible():
        QTest.mouseClick(hooks.hint.skip_btn, Qt.LeftButton); pump(0.12)
    ctrl = w.tutorial_controller
    # 两块模拟板：L1 12×12 与 32×32
    w._add_sim_preset("l1_usb1")
    assert wait_for(lambda: len(e.boards) == 1 and all(b.info for b in e.boards.values()), 8.0), "L1 sim handshake"
    b1 = next(iter(e.boards.values()))
    w._add_sim_preset("sim32")
    assert wait_for(lambda: len(e.boards) == 2 and all(b.info for b in e.boards.values()), 8.0), "32×32 sim handshake"
    b2 = next(b for k, b in e.boards.items() if k != b1.key)
    assert len({b1.key, b2.key}) == 2
    def start_board(b):
        w._select_board(b.key); w._set_page(UI.PAGE_HEAT); w.refresh(); pump(0.25)
        assert wait_for(lambda: w.hm_sim_start_btn.isVisible() and w.hm_sim_start_btn.isEnabled(), 4.0), (b.key, b.state)
        QTest.mouseClick(w.hm_sim_start_btn, Qt.LeftButton)
        assert wait_for(lambda: b.state == "capturing" and b.latest_codes is not None, 8.0), (b.key, b.state, b.last_error)
        pump(0.12)
    start_board(b1)
    start_board(b2)
    # 重新选中 L1 开始录制，然后选中 32×32 作为当前板（验证教程不改当前板、返回显式选中）
    w._select_board(b1.key); w._set_page(UI.PAGE_HEAT); w.refresh(); pump(0.22)
    w._toggle_record(); pump(0.2)
    assert wait_for(lambda: b1.recorder is not None, 5.0), "L1 recording did not start"
    rec_dir = Path(b1.recording_dir)
    pump(0.45)
    w._select_board(b2.key); w._set_page(UI.PAGE_HEAT); w.refresh(); pump(0.25)
    before_cmds = {b1.key: _cmd_counts(e, b1), b2.key: _cmd_counts(e, b2)}
    before_selected = w.selected_key
    before_ws = w._workspace_model.snapshot()
    before_page = w.page
    before_frames = int(b1.recorder.manifest["counts"]["frames"]) if b1.recorder is not None else 0
    assert before_selected == b2.key and before_page == UI.PAGE_HEAT
    # 演示：完整 7 步 + 完成 + 再学一项菜单；不应触碰任何板/记录/命令
    ctrl.start("quick_start", from_start=True, mode="demo"); pump(0.25)
    for _ in range(6):
        QTest.mouseClick(ctrl.card.next_btn, Qt.LeftButton); pump(0.08)
    QTest.mouseClick(ctrl.card.finish_btn, Qt.LeftButton); pump(0.14)
    assert ctrl.session.finished
    QTest.mouseClick(ctrl.card.again_btn, Qt.LeftButton); pump(0.14)
    assert ctrl.entry_menu is not None and ctrl.entry_menu.isVisible()
    if APP.activePopupWidget() is not None:
        APP.activePopupWidget().close(); pump(0.08)
    ctrl.force_close("demo-done"); pump(0.16)
    assert b1.state == "capturing" and b2.state == "capturing", (b1.state, b2.state)
    assert b1.recorder is not None, "recording must continue through tutorial"
    assert w.selected_key == b2.key and w.page == before_page, "tutorial demo does not change board/page"
    assert w._workspace_model.snapshot() == before_ws, "workspace unchanged by tutorial"
    assert _cmd_counts(e, b1) == before_cmds[b1.key] and _cmd_counts(e, b2) == before_cmds[b2.key], "no extra START/STOP"
    assert int(b1.recorder.manifest["counts"]["frames"]) > before_frames, "recording frames keep growing"
    # 跟着操作：自动只读讲解；下一步/定位不改页、不停止、不碰其他板；截图
    ctrl.start("quick_start", from_start=True, mode="follow"); pump(0.3)
    assert ctrl.read_only is True and ctrl.session.policy.read_only is True
    assert ctrl.session.policy.reason_key in ("ui.tutorial.follow.readonly_experiment", "ui.tutorial.follow.readonly_both", "ui.tutorial.follow.readonly_drafts"), ctrl.session.policy.reason_key
    assert ctrl.card.badge.text() == I18N.tr("ui.tutorial.mode.readonly_badge")
    assert "只读" in ctrl.card.notice.text() or "Read-only" in ctrl.card.notice.text()
    c.snap("14_two_board_readonly_follow_zh.png")
    page_before = w.page; selected_before = w.selected_key
    QTest.mouseClick(ctrl.card.next_btn, Qt.LeftButton); pump(0.16)
    assert ctrl.index == 1 and w.page == page_before and w.selected_key == selected_before
    assert ctrl.locate_current() is False and w.page == page_before, "read-only locate must be blocked"
    assert ctrl.last_locate.get("blocked") == "read-only", ctrl.last_locate
    assert b1.state == "capturing" and b2.state == "capturing" and b1.recorder is not None
    assert _cmd_counts(e, b1) == before_cmds[b1.key] and _cmd_counts(e, b2) == before_cmds[b2.key]
    # 关闭教程：提醒模拟会话仍在运行；明确返回该模拟板/退出不停止/取消；不自动 STOP 不碰其他板
    r = ctrl.request_close(); pump(0.24)
    assert r == "warning" and ctrl.close_dialog is not None and ctrl.close_dialog.isVisible()
    assert ctrl.close_dialog.windowTitle() == I18N.tr("ui.tutorial.close.running_title")
    assert len(ctrl.close_dialog.return_buttons) == 2, "both running simulators are offered explicitly"
    c.snap_widget(ctrl.close_dialog, "18_close_warning_running_sim_zh.png")
    assert b1.state == "capturing" and b2.state == "capturing" and b1.recorder is not None
    assert _cmd_counts(e, b1) == before_cmds[b1.key] and _cmd_counts(e, b2) == before_cmds[b2.key]
    # 返回第一块模拟板（L1，正在录制）：只选中并回数据页，绝不停止/触碰另一块
    QTest.mouseClick(ctrl.close_dialog.return_buttons[0], Qt.LeftButton); pump(0.32)
    assert not ctrl.active
    assert w.selected_key == b1.key, (w.selected_key, b1.key)
    assert b1.state == "capturing" and b2.state == "capturing" and b1.recorder is not None, "return never stops capture/recording"
    assert _cmd_counts(e, b1) == before_cmds[b1.key] and _cmd_counts(e, b2) == before_cmds[b2.key], "tutorial emitted no STOP/START"
    frames_after_return = int(b1.recorder.manifest["counts"]["frames"])
    assert frames_after_return > before_frames, "recording kept growing through return"
    # 演示下关闭不提醒；仍不停止录制/另一块板
    ctrl.start("quick_start", from_start=True, mode="demo"); pump(0.22)
    ctrl.request_close(); pump(0.14)
    assert ctrl.close_dialog is None and ctrl.active is False
    assert b1.state == "capturing" and b2.state == "capturing" and b1.recorder is not None
    assert _cmd_counts(e, b1) == before_cmds[b1.key] and _cmd_counts(e, b2) == before_cmds[b2.key]
    # 工作区/页面不变；当前板因显式返回而为 L1，仍为原数据页
    assert w.page == UI.PAGE_HEAT and w._workspace_model.snapshot() == before_ws, (w.page, w._workspace_model.snapshot())
    assert ctrl.last_error == ""
    result = {"boards": {"l1": b1.key, "sim32": b2.key}, "states": [b1.state, b2.state],
              "frames_before": before_frames, "frames_after_return": frames_after_return,
              "commands_before": before_cmds, "commands_after": {b1.key: _cmd_counts(e, b1), b2.key: _cmd_counts(e, b2)},
              "selected_before": before_selected, "selected_after_return": w.selected_key,
              "read_only_locate_blocked": True, "close_warning": True, "no_auto_stop": True,
              "workspace_unchanged": True}
    c.cleanup()
    return result


# ---------------------------------------------------------------------------
# Main | ZH: 结果汇总与证据 JSON
# ---------------------------------------------------------------------------
def main():
    OUT.mkdir(parents=True, exist_ok=True)
    only = {s.strip() for s in os.environ.get("WB11_ONLY", "").split(",") if s.strip()}
    for name, fn in (
        ("engine_curriculum_storage_and_policy", test_engine_curriculum_storage_and_policy),
        ("demo_mode_zero_side_effects_and_seven_steps", test_demo_mode_zero_side_effects_and_seven_steps),
        ("follow_highlight_click_through_and_keyboard", test_follow_highlight_click_through_and_keyboard),
        ("fallback_locate_readonly_and_close_warning", test_fallback_locate_readonly_and_close_warning),
        ("real_entry_hooks_skip_restart_resume_replay_and_new_user", test_real_entry_hooks_skip_restart_resume_replay_and_new_user),
        ("real_follow_locate_and_language_switch", test_real_follow_locate_and_language_switch),
        ("real_language_font_theme_narrow_and_close", test_real_language_font_theme_narrow_and_close),
        ("real_demo_zero_side_effects_and_file_list", test_real_demo_zero_side_effects_and_file_list),
        ("real_two_board_experiment_and_recording_uninterrupted", test_real_two_board_experiment_and_recording_uninterrupted),
    ):
        if only and name not in only:
            continue
        note(name, fn)
    ok = all(v["passed"] for v in RES.values())
    screens = sorted(p.name for p in (OUT / "screenshots").glob("*.png")) if (OUT / "screenshots").exists() else []
    out = {"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES),
           "app_version": APP_NAME, "tutorial_version": T.TUTORIAL_VERSION,
           "platform": os.environ.get("QT_QPA_PLATFORM", ""), "language": "zh-CN/en-US",
           "themes": ["lavender", "graphite"], "font_scale_percent": [100, 150],
           "window_logical": [[1280, 800], [1024, 640], [520, 360]],
           "topics": {t.id: {"steps": t.total, "title_zh": t.title_key} for t in T.list_topics()},
           "target_count": len(T.TARGET_IDS), "action_count": len(T.ACTION_IDS),
           "screenshots": screens, "results": RES}
    (OUT / "tutorial_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"],
                      "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())



