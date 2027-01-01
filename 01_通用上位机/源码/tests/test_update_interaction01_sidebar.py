'''ZH: 更新与交互修正01 · 桌面侧栏四格行为自动化回归。
EN: Update & interaction fix 01 · desktop sidebar four-state regression.

Rules under test (decision uses the actual active page and actual sidebar
visibility immediately before each click):
- expanded + current page icon  -> collapse only, page unchanged
- expanded + other valid page   -> navigate, stay expanded
- collapsed + current page icon -> expand only, page unchanged
- collapsed + other valid page  -> navigate, stay collapsed
Also: empty workspace first click keeps the prior state; More menu page entries
match the rail rule; disabled entries, settings popup and independent commands
never switch the sidebar; explicit sidebar buttons and Ctrl+B only toggle display;
layout reflow, narrow drawer, minimize/restore and multi-board switching never
silently expand the sidebar; a double click acts as two immediate clicks with no
timing window.
'''
from __future__ import annotations
import atexit, json, os, shutil, sys, tempfile, time, traceback
from pathlib import Path

_ISO = tempfile.mkdtemp(prefix='sidebar01_iso_')
_PATH = Path(_ISO)
(_PATH / 'Local').mkdir(parents=True, exist_ok=True)
(_PATH / 'Roaming').mkdir(parents=True, exist_ok=True)
os.environ['LOCALAPPDATA'] = str(_PATH / 'Local')
os.environ['APPDATA'] = str(_PATH / 'Roaming')
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QT_QPA_FONTDIR', r'C:\Windows\Fonts')
atexit.register(shutil.rmtree, _ISO, ignore_errors=True)

HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
OUT = Path(os.environ.get('SIDEBAR01_OUT') or (ROOT / '08_验证' / '待复验' / '更新与交互修正01' / 'A' / 'evidence' / 'sidebar' / 'results'))
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(HERE))
try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass

from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from arrayreader import i18n as I18N
from arrayreader import simulator as sim
from arrayreader.engine import Engine
from arrayreader.ui import mainwindow as UI
from arrayreader.ui import workbench_actions as WB
from arrayreader.ui.workspace import VIEW_ORDER

APP = QApplication.instance() or QApplication([])
RES = {}


def pump(sec=0.08):
    end = time.perf_counter() + float(sec)
    while time.perf_counter() < end:
        APP.processEvents()
        time.sleep(0.004)
    APP.processEvents()


def wait_for(cond, timeout=6.0):
    end = time.perf_counter() + float(timeout)
    while time.perf_counter() < end:
        APP.processEvents()
        try:
            if cond():
                return True
        except Exception:
            pass
        time.sleep(0.008)
    try:
        return bool(cond())
    except Exception:
        return False


def note(name, fn):
    t0 = time.perf_counter()
    try:
        detail = fn() or {}
        RES[name] = {'passed': True, 'seconds': round(time.perf_counter() - t0, 3), 'detail': detail}
        print('PASS', name, RES[name]['seconds'], flush=True)
    except Exception as exc:
        RES[name] = {'passed': False, 'seconds': round(time.perf_counter() - t0, 3),
                     'error': type(exc).__name__ + ': ' + str(exc),
                     'trace': traceback.format_exc()[-4000:]}
        print('FAIL', name, RES[name]['error'], flush=True)


class Case:
    def __init__(self, name, *, size=(1440, 850), boards=0):
        self.tmp = tempfile.TemporaryDirectory(prefix='sidebar01_' + name + '_')
        self.folder = Path(self.tmp.name)
        self.qs = QSettings(str(self.folder / 'settings.ini'), QSettings.IniFormat)
        self.qs.setValue('theme', 'lavender')
        self.qs.setValue('ui/language', 'zh-CN')
        self.qs.sync()
        self.e = Engine()
        self.w = UI.MainWindow(self.qs, engine=self.e, auto_update_check=False, poll_update_close=False)
        self.w.resize(*size)
        self.w.show()
        pump(0.28)
        self.boards = []
        for i in range(boards):
            uid = sim._uid_from_text('SB-%s-%d' % (name.upper()[:8], i))
            before = set(self.e.boards)
            self.e.add_simulator(sim.make_l1(uid=uid, roles=(1,)))
            assert wait_for(lambda: any(k not in before for k in self.e.boards), 6.0), 'sim board timeout'
            key = next(k for k in self.e.boards if k not in before)
            b = self.e.boards[key]
            assert wait_for(lambda: b.info is not None, 6.0), 'sim info timeout'
            self.boards.append(b)
        self.act = {'n': 0, 'pages': []}
        self._orig_activate = self.w._activate_page
        def counted(i, _a=self.act, _o=self._orig_activate):
            _a['n'] += 1
            _a['pages'].append(i)
            return _o(i)
        self.w._activate_page = counted

    def reset_act(self):
        self.act['n'] = 0
        self.act['pages'].clear()

    def close(self):
        try:
            self.w._closed = True
            self.w.close()
            self.w.deleteLater()
            pump(0.08)
            self.e.stop()
        except Exception:
            pass
        try:
            self.tmp.cleanup()
        except Exception:
            pass


def rail_entry(w, page):
    entries = list(w.rail_buttons) + [w.rail_extensions]
    return entries[page]


def checked_pages(w):
    out = [i for i, b in enumerate(w.rail_buttons) if b.isChecked()]
    if hasattr(w, 'rail_extensions') and w.rail_extensions.isChecked():
        out.append(len(w.rail_buttons))
    return sorted(out)


def click_rail(w, page, pump_sec=0.12):
    b = rail_entry(w, page)
    assert b.isVisible() and b.isEnabled(), ('rail button not actionable', page, b.isVisible(), b.isEnabled())
    QTest.mouseClick(b, Qt.LeftButton)
    pump(pump_sec)


def ensure_side(w, want, pump_sec=0.1):
    want = bool(want)
    for _ in range(3):
        if bool(w.side.isVisible()) == want:
            return
        w._toggle_side()
        pump(pump_sec)
    assert bool(w.side.isVisible()) == want, ('could not set sidebar visibility', want, w.side.isVisible())


def state(w):
    wm = w._workspace_model
    return {'page': w.page, 'side': bool(w.side.isVisible()), 'override': w._side_override,
            'open': list(wm.open_ids), 'mru': list(wm.mru), 'checked': checked_pages(w)}




def tab_click(w, vid, pump_sec=0.12):
    strip = w.workspace.strip
    model = w.workspace.model
    assert vid in model.open_ids, (vid, model.open_ids)
    strip.ensure_visible(vid)
    pump(0.06)
    strip._ensure_layout()
    pump(0.03)
    idx = model.open_ids.index(vid)
    rect = strip.visual_rect(idx)
    assert not rect.isNull() and rect.left() >= 0 and rect.right() < strip.width(), (vid, rect.getRect(), strip.width())
    QTest.mouseClick(strip, Qt.LeftButton, Qt.NoModifier, rect.center())
    pump(pump_sec)


def more_action(w, page):
    menu = w._build_rail_more_menu()
    titles = UI.PAGE_TITLES if page < len(UI.PAGE_TITLES) else UI.WORKSPACE_TITLES
    title = titles[page]
    act = next((a for a in menu.actions() if a.text() == title), None)
    assert act is not None, ('more menu missing page', page, title, [a.text() for a in menu.actions()])
    return menu, act


def trigger_more(w, page, pump_sec=0.18):
    menu, act = more_action(w, page)
    act.trigger()
    pump(pump_sec)
    menu.deleteLater()


def click_with_popup_close(button, wait=0.4):
    seen = {}
    attempts = {'n': 0}
    def _close():
        attempts['n'] += 1
        p = QApplication.activePopupWidget()
        if p is not None:
            seen['type'] = type(p).__name__
            seen['labels'] = [a.text() for a in p.actions()] if hasattr(p, 'actions') else []
            p.close()
            timer.stop()
        elif attempts['n'] > 100:
            timer.stop()
    timer = QTimer()
    timer.setInterval(25)
    timer.timeout.connect(_close)
    timer.start()
    try:
        QTest.mouseClick(button, Qt.LeftButton)
        pump(wait)
    finally:
        timer.stop()
    assert seen, 'popup menu did not open'
    pump(0.12)
    return seen


def open_preferences_with_close(w, wait=0.55):
    seen = {'attempts': 0}
    def _close():
        seen['attempts'] += 1
        dlg = QApplication.activeModalWidget()
        if dlg is not None:
            seen['type'] = type(dlg).__name__
            dlg.reject()
            timer.stop()
        elif seen['attempts'] > 120:
            timer.stop()
    timer = QTimer()
    timer.setInterval(25)
    timer.timeout.connect(_close)
    timer.start()
    try:
        w._open_preferences()
        pump(wait)
    finally:
        timer.stop()
    assert seen.get('type') == 'PreferencesDialog', seen
    pump(0.12)
    return seen


def real_double_click(button, pump_sec=0.24):
    # Qt delivers a real double click as press, release, double-click press, release.
    # QTest.mouseDClick alone only sends the double-click press on QPushButton, so send
    # the complete real sequence: first click (press/release) then dblclick press + release.
    QTest.mouseClick(button, Qt.LeftButton)
    QTest.mouseDClick(button, Qt.LeftButton)
    QTest.mouseRelease(button, Qt.LeftButton)
    pump(pump_sec)


def count_rail_clicks(w):
    hits = []
    for i, b in enumerate(list(w.rail_buttons) + [w.rail_extensions]):
        b.clicked.connect(lambda checked=False, i=i: hits.append(i))
    return hits


def close_all_views(w):
    for vid in list(w._workspace_model.open_ids):
        w.workspace.request_close(vid)
        pump(0.05)
    pump(0.15)
    assert w.page == -1, w.page
    assert checked_pages(w) == [], checked_pages(w)

def test_four_grid_all_rail_entries():
    c = Case('table')
    try:
        w = c.w
        wm = w._workspace_model
        rows = []
        for p in range(10):
            view = VIEW_ORDER[p]
            # expanded + other valid page -> navigate and stay expanded
            other = (p + 1) % 10
            ensure_side(w, True)
            w._set_page(other)
            pump(0.07)
            assert w.page == other and w.side.isVisible() is True, (p, 'setup expanded other', w.page, w.side.isVisible())
            ov_before = w._side_override
            click_rail(w, p)
            assert w.page == p, (p, 'expanded+other page', w.page)
            assert w.side.isVisible() is True, (p, 'expanded+other must stay expanded')
            assert w._side_override == ov_before, (p, 'expanded+other must preserve the prior override', ov_before, w._side_override)
            assert checked_pages(w) == [p], (p, 'checked', checked_pages(w))
            open_ids = list(wm.open_ids)
            assert len(open_ids) == len(set(open_ids)) and view in open_ids, (p, 'tabs', open_ids)
            # expanded + current page -> collapse only; page/tabs/MRU untouched
            act0 = c.act['n']
            open0 = list(wm.open_ids)
            mru0 = list(wm.mru)
            click_rail(w, p)
            assert w.page == p and w.side.isVisible() is False, (p, 'expanded+current', w.page, w.side.isVisible())
            assert c.act['n'] == act0, (p, 'current rail click must not reactivate page', c.act['pages'])
            assert list(wm.open_ids) == open0 and list(wm.mru) == mru0, (p, 'current rail click changed tabs/MRU')
            assert checked_pages(w) == [p], (p, 'checked after collapse', checked_pages(w))
            tip = rail_entry(w, p).toolTip()
            assert I18N.tr('ui.rail.current_expand') in tip, (p, 'expand hint', tip)
            # collapsed + other valid page -> navigate and stay collapsed
            other2 = (p + 2) % 10
            w._set_page(other2)
            pump(0.07)
            ensure_side(w, False)
            assert w.page == other2 and w.side.isVisible() is False, (p, 'setup collapsed other', w.page, w.side.isVisible())
            ov0 = w._side_override
            click_rail(w, p)
            assert w.page == p, (p, 'collapsed+other page', w.page)
            assert w.side.isVisible() is False, (p, 'collapsed+other must stay collapsed', w._side_override)
            assert w._side_override == ov0, (p, 'collapsed+other must not force an override', ov0, w._side_override)
            assert checked_pages(w) == [p], (p, 'checked after collapsed switch', checked_pages(w))
            open_ids = list(wm.open_ids)
            assert len(open_ids) == len(set(open_ids)) and view in open_ids, (p, 'tabs after collapsed switch', open_ids)
            tip = rail_entry(w, p).toolTip()
            assert I18N.tr('ui.rail.current_expand') in tip, (p, 'collapsed hint', tip)
            # collapsed + current page -> expand only; page/tabs/MRU untouched
            act1 = c.act['n']
            open1 = list(wm.open_ids)
            mru1 = list(wm.mru)
            click_rail(w, p)
            assert w.page == p and w.side.isVisible() is True, (p, 'collapsed+current', w.page, w.side.isVisible())
            assert c.act['n'] == act1, (p, 'expanding current page must not reactivate', c.act['pages'])
            assert list(wm.open_ids) == open1 and list(wm.mru) == mru1, (p, 'expanding current rail click changed tabs/MRU')
            assert checked_pages(w) == [p], (p, 'checked after expand', checked_pages(w))
            tip = rail_entry(w, p).toolTip()
            assert I18N.tr('ui.rail.current_collapse') in tip, (p, 'collapse hint', tip)
            rows.append({'page': p, 'view': view})
        return {'pages': len(rows), 'clicks': 4 * len(rows), 'views': [r['view'] for r in rows]}
    finally:
        c.close()


def test_tab_click_updates_decision():
    c = Case('tab')
    try:
        w = c.w
        wm = w._workspace_model
        for p in (UI.PAGE_HEAT, UI.PAGE_REC, UI.PAGE_TREND):
            w._set_page(p)
            pump(0.06)
        w._set_page(UI.PAGE_HEAT)
        pump(0.08)
        ensure_side(w, True)
        # collapse via current rail icon
        click_rail(w, UI.PAGE_HEAT)
        assert w.page == UI.PAGE_HEAT and w.side.isVisible() is False
        ov0 = w._side_override
        open0 = list(wm.open_ids)
        # clicking a tab changes the active page and must not touch the collapsed sidebar
        tab_click(w, 'records')
        assert w.page == UI.PAGE_REC and w.side.isVisible() is False, ('tab switch', w.page, w.side.isVisible())
        assert w._side_override == ov0 and list(wm.open_ids) == open0, ('tab switch changed tabs/override', ov0, w._side_override)
        # rail click on the tab-selected current page expands only, no reactivation
        act0 = c.act['n']
        mru0 = list(wm.mru)
        click_rail(w, UI.PAGE_REC)
        assert w.page == UI.PAGE_REC and w.side.isVisible() is True
        assert c.act['n'] == act0 and list(wm.mru) == mru0, ('tab-selected current click reactivated', c.act['pages'])
        assert checked_pages(w) == [UI.PAGE_REC]
        # tab switch while expanded keeps expanded; rail click on the new current page collapses
        tab_click(w, 'heatmap')
        assert w.page == UI.PAGE_HEAT and w.side.isVisible() is True
        act1 = c.act['n']
        open1 = list(wm.open_ids)
        mru1 = list(wm.mru)
        click_rail(w, UI.PAGE_HEAT)
        assert w.page == UI.PAGE_HEAT and w.side.isVisible() is False
        assert c.act['n'] == act1 and list(wm.open_ids) == open1 and list(wm.mru) == mru1, ('tab-selected expanded current click changed state')
        # tab switch while collapsed updates the decision: TREND becomes current and expands
        tab_click(w, 'trend')
        assert w.page == UI.PAGE_TREND and w.side.isVisible() is False
        click_rail(w, UI.PAGE_TREND)
        assert w.page == UI.PAGE_TREND and w.side.isVisible() is True and checked_pages(w) == [UI.PAGE_TREND]
        # and a rail click on another page after a tab switch stays collapsed
        click_rail(w, UI.PAGE_TREND)
        assert w.page == UI.PAGE_TREND and w.side.isVisible() is False
        tab_click(w, 'records')
        assert w.page == UI.PAGE_REC and w.side.isVisible() is False
        click_rail(w, UI.PAGE_HEAT)
        assert w.page == UI.PAGE_HEAT and w.side.isVisible() is False, ('other page after tab switch silently expanded', w.page, w.side.isVisible())
        assert checked_pages(w) == [UI.PAGE_HEAT]
        return {'tab_switch_decision': True, 'tab_switches': 4}
    finally:
        c.close()


def test_empty_workspace_keeps_state():
    c = Case('empty')
    try:
        w = c.w
        wm = w._workspace_model
        close_all_views(w)
        # empty workspace + collapsed: first click opens target and keeps collapsed
        ensure_side(w, False)
        assert w._side_override is False and w.page == -1
        act0 = c.act['n']
        click_rail(w, UI.PAGE_REC)
        assert w.page == UI.PAGE_REC, w.page
        assert w.side.isVisible() is False, ('empty+collapsed first click must stay collapsed', w.side.isVisible())
        assert w._side_override is False, w._side_override
        assert wm.active == 'records' and 'records' in wm.open_ids, (wm.active, wm.open_ids)
        assert checked_pages(w) == [UI.PAGE_REC]
        assert c.act['n'] == act0 + 1, ('empty first click must open target once', c.act['pages'])
        # clicking current page icon now expands, page unchanged
        act1 = c.act['n']
        click_rail(w, UI.PAGE_REC)
        assert w.page == UI.PAGE_REC and w.side.isVisible() is True
        assert c.act['n'] == act1 and wm.open_ids == ['records'], (c.act['pages'], wm.open_ids)
        # close everything again while expanded, then first click keeps expanded
        close_all_views(w)
        assert w.side.isVisible() is True and w._side_override is True, ('empty state changed sidebar', w.side.isVisible(), w._side_override)
        act2 = c.act['n']
        click_rail(w, UI.PAGE_EXTENSIONS)
        assert w.page == UI.PAGE_EXTENSIONS and w.side.isVisible() is True, (w.page, w.side.isVisible())
        assert w._side_override is True, w._side_override
        assert wm.active == 'extensions' and len(wm.open_ids) == len(set(wm.open_ids)) and 'extensions' in wm.open_ids
        assert checked_pages(w) == [UI.PAGE_EXTENSIONS]
        assert c.act['n'] == act2 + 1
        return {'empty_collapsed_kept': True, 'empty_expanded_kept': True}
    finally:
        c.close()

def test_more_menu_matches_rail_rule():
    c = Case('more', size=(1440, 370))
    try:
        w = c.w
        w._arrange_rail()
        pump(0.15)
        assert w.rail.isVisible() is True and w._rail_hidden, ('short window should overflow rail entries', w._rail_hidden)
        assert len(w._rail_hidden) >= 2, ('need at least two hidden entries for menu checks', w._rail_hidden)
        # adaptive default at short height: sidebar hidden with override None
        assert w.side.isVisible() is False and w._side_override is None, (w.side.isVisible(), w._side_override)
        ov0 = w._side_override
        hidden0 = list(w._rail_hidden)
        target1 = next(p for p in hidden0 if p != w.page)
        trigger_more(w, target1)
        assert w.page == target1, ('more entry page', target1, w.page)
        assert w.side.isVisible() is False, ('collapsed more entry must stay collapsed', w.side.isVisible())
        assert w._side_override == ov0, ('more entry must not force an override', ov0, w._side_override)
        assert checked_pages(w) == [target1], checked_pages(w)
        assert len(w._workspace_model.open_ids) == len(set(w._workspace_model.open_ids)) and VIEW_ORDER[target1] in w._workspace_model.open_ids
        # second hidden entry while still collapsed
        hidden1 = [p for p in w._rail_hidden if p != w.page]
        assert hidden1, ('expected another hidden entry after first switch', w._rail_hidden)
        target2 = hidden1[0]
        trigger_more(w, target2)
        assert w.page == target2 and w.side.isVisible() is False and w._side_override == ov0, (target2, w.page, w.side.isVisible(), w._side_override)
        assert checked_pages(w) == [target2], checked_pages(w)
        # expanded + hidden entry -> navigate and stay expanded
        ensure_side(w, True)
        ov1 = w._side_override
        assert w.side.isVisible() is True and ov1 is not None
        hidden2 = [p for p in w._rail_hidden if p != w.page]
        assert hidden2, ('expected a hidden entry while expanded', w._rail_hidden)
        target3 = hidden2[0]
        trigger_more(w, target3)
        assert w.page == target3 and w.side.isVisible() is True and w._side_override == ov1, (target3, w.page, w.side.isVisible(), w._side_override)
        assert checked_pages(w) == [target3], checked_pages(w)
        # More button itself only opens its popup menu
        s0 = state(w)
        seen = click_with_popup_close(w.rail_more)
        assert seen.get('labels'), seen
        assert state(w) == s0, ('More button changed page/sidebar state', s0, state(w))
        return {'hidden_initial': hidden0, 'targets': [target1, target2, target3], 'more_popup_type': seen.get('type')}
    finally:
        c.close()


def test_disabled_settings_and_independent_commands():
    c = Case('ctl')
    try:
        w = c.w
        wm = w._workspace_model
        for visible in (True, False):
            ensure_side(w, visible)
            w._set_page(UI.PAGE_HEAT)
            pump(0.06)
            btn = w.rail_buttons[UI.PAGE_TREND]
            btn.setEnabled(False)
            try:
                s0 = state(w)
                act0 = c.act['n']
                QTest.mouseClick(btn, Qt.LeftButton)
                pump(0.12)
                assert state(w) == s0, ('disabled rail click changed state', visible, s0, state(w))
                assert c.act['n'] == act0, ('disabled rail click activated a page', c.act['pages'])
                assert w._rail_activate_page(UI.PAGE_TREND) is False, 'disabled rail handler returned True'
                assert state(w) == s0 and c.act['n'] == act0, ('disabled direct rail call changed state', visible)
            finally:
                btn.setEnabled(True)
        # gear / settings popup only opens a menu; never switches page or sidebar
        for visible in (True, False):
            ensure_side(w, visible)
            w._set_page(UI.PAGE_HEAT)
            pump(0.06)
            s0 = state(w)
            act0 = c.act['n']
            seen = click_with_popup_close(w.rail_settings)
            assert seen.get('labels'), seen
            assert state(w) == s0, ('settings popup changed state', visible, s0, state(w))
            assert c.act['n'] == act0
        # Preferences dialog opens/closes without changing page, tabs or sidebar
        for visible in (True, False):
            ensure_side(w, visible)
            w._set_page(UI.PAGE_REC)
            pump(0.06)
            s0 = state(w)
            act0 = c.act['n']
            open_preferences_with_close(w)
            assert state(w) == s0, ('preferences dialog changed state', visible, s0, state(w))
            assert c.act['n'] == act0
        # independent commands only navigate; they never switch the sidebar
        ensure_side(w, False)
        w._set_page(UI.PAGE_HEAT)
        pump(0.06)
        for cmd_id, expected_page in (('view.trend', UI.PAGE_TREND), ('sim.choose_board', UI.PAGE_BOARDS)):
            s0 = state(w)
            cmd = WB.COMMANDS[cmd_id]
            assert callable(cmd.callback), cmd_id
            cmd.callback(w)
            pump(0.15)
            assert w.page == expected_page, (cmd_id, 'page', expected_page, w.page)
            assert w.side.isVisible() is False, (cmd_id, 'command expanded collapsed sidebar')
            assert w._side_override == s0['override'], (cmd_id, 'command changed override', s0['override'], w._side_override)
            assert list(wm.open_ids) == list(dict.fromkeys(wm.open_ids)), (cmd_id, 'duplicate tabs', wm.open_ids)
        ensure_side(w, True)
        w._set_page(UI.PAGE_REC)
        pump(0.06)
        ov0 = w._side_override
        WB.COMMANDS['view.heatmap'].callback(w)
        pump(0.15)
        assert w.page == UI.PAGE_HEAT and w.side.isVisible() is True and w._side_override == ov0
        w._wb_goto('calibration')
        pump(0.15)
        assert w.page == UI.PAGE_CAL and w.side.isVisible() is True and w._side_override == ov0
        log0 = w.logframe.isVisible()
        WB.COMMANDS['view.toggle_output'].callback(w)
        pump(0.15)
        assert w.logframe.isVisible() != log0, 'toggle output command did not toggle output'
        assert w.page == UI.PAGE_CAL and w.side.isVisible() is True and w._side_override == ov0, 'output toggle changed sidebar/page'
        WB.COMMANDS['view.toggle_output'].callback(w)
        pump(0.15)
        assert w.logframe.isVisible() == log0
        w._open_board_center()
        pump(0.15)
        assert w.page == UI.PAGE_BOARDS and w.side.isVisible() is True and w._side_override == ov0, ('board center command changed sidebar', w.page, w.side.isVisible(), w._side_override)
        return {'disabled': True, 'settings_popup': True, 'preferences': True, 'independent_commands': ['view.trend', 'sim.choose_board', 'view.heatmap', 'wb_goto', 'view.toggle_output', 'open_board_center']}
    finally:
        c.close()


def test_explicit_toggles_only_change_visibility():
    c = Case('toggle')
    try:
        w = c.w
        for p in (UI.PAGE_HEAT, UI.PAGE_REC, UI.PAGE_TREND):
            w._set_page(p)
            pump(0.06)
        w._set_page(UI.PAGE_HEAT)
        pump(0.08)
        ensure_side(w, True)
        def check_same(s0, act0, label):
            assert w.page == s0['page'], (label, 'page changed', s0['page'], w.page)
            assert list(w._workspace_model.open_ids) == s0['open'], (label, 'tabs changed', s0['open'], w._workspace_model.open_ids)
            assert list(w._workspace_model.mru) == s0['mru'], (label, 'MRU changed', s0['mru'], w._workspace_model.mru)
            assert checked_pages(w) == s0['checked'], (label, 'rail checks changed', s0['checked'], checked_pages(w))
            assert c.act['n'] == act0, (label, 'page reactivated', act0, c.act['pages'])
        # explicit top bar sidebar toggle button
        assert w.side_toggle_btn.isVisible() and w.side_toggle_btn.isEnabled(), 'side toggle button must be visible at 1440x850'
        s0 = state(w)
        act0 = c.act['n']
        QTest.mouseClick(w.side_toggle_btn, Qt.LeftButton)
        pump(0.16)
        assert w.side.isVisible() is False and w._side_override is False, (w.side.isVisible(), w._side_override)
        check_same(s0, act0, 'side_toggle collapse')
        QTest.mouseClick(w.side_toggle_btn, Qt.LeftButton)
        pump(0.16)
        assert w.side.isVisible() is True and w._side_override is True, (w.side.isVisible(), w._side_override)
        check_same(s0, act0, 'side_toggle expand')
        # restore button appears only when collapsed and expands without navigation
        QTest.mouseClick(w.side_toggle_btn, Qt.LeftButton)
        pump(0.16)
        assert w.side.isVisible() is False and w.side_restore_btn.isVisible() is True
        s1 = state(w)
        act1 = c.act['n']
        QTest.mouseClick(w.side_restore_btn, Qt.LeftButton)
        pump(0.16)
        assert w.side.isVisible() is True and w._side_override is True, (w.side.isVisible(), w._side_override)
        check_same(s0, act1, 'restore button')
        # Ctrl+B global shortcut only toggles display
        w.activateWindow()
        w.menu_bar.setFocus()
        QTest.qWait(150)
        assert w.isActiveWindow(), 'main window must be active for Ctrl+B'
        s2 = state(w)
        act2 = c.act['n']
        QTest.keyClick(w, Qt.Key_B, Qt.ControlModifier)
        pump(0.2)
        assert w.side.isVisible() is False and w._side_override is False, ('Ctrl+B collapse', w.side.isVisible(), w._side_override)
        check_same(s2, act2, 'Ctrl+B collapse')
        QTest.keyClick(w, Qt.Key_B, Qt.ControlModifier)
        pump(0.2)
        assert w.side.isVisible() is True and w._side_override is True, ('Ctrl+B expand', w.side.isVisible(), w._side_override)
        check_same(s2, act2, 'Ctrl+B expand')
        # explicit View menu command only toggles display
        menu = w.menus.get('view')
        assert menu is not None
        toggles = [a for a in menu.actions() if a.data() == 'view.toggle_side' or a.property('command_id') == 'view.toggle_side']
        assert toggles, ('view.toggle_side action missing', [a.text() for a in menu.actions()])
        s3 = state(w)
        act3 = c.act['n']
        toggles[0].trigger()
        pump(0.18)
        assert w.side.isVisible() is False and w._side_override is False
        check_same(s3, act3, 'view menu collapse')
        toggles[0].trigger()
        pump(0.18)
        assert w.side.isVisible() is True and w._side_override is True
        check_same(s3, act3, 'view menu expand')
        return {'side_toggle_btn': True, 'restore_btn': True, 'ctrl_b': True, 'view_menu': True}
    finally:
        c.close()

def test_reflow_minimize_no_silent_expand():
    c = Case('reflow')
    try:
        w = c.w
        w._set_page(UI.PAGE_HEAT)
        pump(0.08)
        ensure_side(w, True)
        click_rail(w, UI.PAGE_HEAT)  # current + expanded -> collapse (manual override False)
        assert w.page == UI.PAGE_HEAT and w.side.isVisible() is False and w._side_override is False
        reflow = []
        for size in ((1600, 900), (1366, 768), (1200, 800), (1050, 600), (1000, 700), (900, 500), (850, 480), (1440, 850)):
            w.resize(*size)
            pump(0.25)
            w._arrange()
            pump(0.1)
            w.refresh()
            pump(0.06)
            assert (w.width(), w.height()) == size, ('resize', size, w.width(), w.height())
            assert w.page == UI.PAGE_HEAT, ('reflow page', size, w.page)
            assert w.side.isVisible() is False, ('reflow must not expand collapsed sidebar', size, w.side.isVisible())
            assert w._side_override is False, ('reflow changed override', size, w._side_override)
            assert w._side_drawer_active is False, ('reflow opened drawer for collapsed sidebar', size, w._side_drawer_active)
            reflow.append({'size': list(size), 'rail': bool(w.rail.isVisible())})
        # language, theme and refresh keep the collapsed preference
        for lang in ('en-US', 'zh-CN'):
            w.set_language(lang, persist=False)
            pump(0.22)
            assert w.page == UI.PAGE_HEAT and w.side.isVisible() is False and w._side_override is False, ('language flipped sidebar', lang, w.page, w.side.isVisible(), w._side_override)
        for theme in ('graphite', 'lavender'):
            w._apply_theme(theme, persist=False)
            pump(0.22)
            assert w.page == UI.PAGE_HEAT and w.side.isVisible() is False and w._side_override is False, ('theme flipped sidebar', theme, w.page, w.side.isVisible())
        w.refresh()
        pump(0.1)
        assert w.page == UI.PAGE_HEAT and w.side.isVisible() is False
        # explicit expand then narrow/wide roundtrip stays visible; narrow uses the drawer
        click_rail(w, UI.PAGE_HEAT)
        assert w.side.isVisible() is True and w._side_override is True
        w.resize(800, 500)
        pump(0.32)
        w._arrange()
        pump(0.15)
        assert w.page == UI.PAGE_HEAT and w.side.isVisible() is True and w._side_drawer_active is True and w._side_override is True, ('narrow expanded', w.page, w.side.isVisible(), w._side_drawer_active, w._side_override)
        w.resize(1440, 850)
        pump(0.32)
        w._arrange()
        pump(0.15)
        assert w.page == UI.PAGE_HEAT and w.side.isVisible() is True and w._side_drawer_active is False and w._side_override is True, ('wide expanded', w.page, w.side.isVisible(), w._side_drawer_active, w._side_override)
        # minimize/restore with collapsed sidebar keeps it collapsed
        click_rail(w, UI.PAGE_HEAT)
        assert w.side.isVisible() is False and w._side_override is False
        w.showMinimized()
        pump(0.45)
        assert w.isMinimized() is True, 'window did not enter minimized state'
        w.showNormal()
        pump(0.5)
        w._arrange()
        pump(0.12)
        assert w.isMinimized() is False, 'window did not restore'
        assert (w.page, w.side.isVisible(), w._side_override) == (UI.PAGE_HEAT, False, False), ('restore expanded collapsed sidebar', w.page, w.side.isVisible(), w._side_override)
        # minimize/restore with expanded sidebar keeps it expanded
        click_rail(w, UI.PAGE_HEAT)
        assert w.side.isVisible() is True and w._side_override is True
        w.showMinimized()
        pump(0.45)
        w.showNormal()
        pump(0.5)
        w._arrange()
        pump(0.12)
        assert (w.page, w.side.isVisible(), w._side_override) == (UI.PAGE_HEAT, True, True), ('restore collapsed expanded sidebar', w.page, w.side.isVisible(), w._side_override)
        # minimize/restore while the narrow drawer is open keeps the drawer
        w.resize(800, 500)
        pump(0.32)
        w._arrange()
        pump(0.15)
        assert w.side.isVisible() is True and w._side_drawer_active is True
        w.showMinimized()
        pump(0.45)
        w.showNormal()
        pump(0.5)
        w._arrange()
        pump(0.15)
        assert (w.page, w.side.isVisible(), w._side_drawer_active, w._side_override) == (UI.PAGE_HEAT, True, True, True), ('restore narrow drawer', w.page, w.side.isVisible(), w._side_drawer_active, w._side_override)
        return {'reflow': reflow, 'minimize_restore': 'collapsed/expanded/drawer preserved'}
    finally:
        c.close()


def test_narrow_drawer_states():
    c = Case('drawer', size=(800, 500))
    try:
        w = c.w
        w._arrange()
        pump(0.15)
        w._arrange_rail()
        pump(0.1)
        assert w.rail.isVisible() is True
        vis = [i for i, b in enumerate(list(w.rail_buttons) + [w.rail_extensions]) if b.isVisible()]
        assert all(p in vis for p in (UI.PAGE_HEAT, UI.PAGE_REC, UI.PAGE_TREND)), ('priority entries should be visible', vis)
        assert w.side.isVisible() is False and w._side_drawer_active is False and w._side_override is None, ('narrow default', w.side.isVisible(), w._side_drawer_active, w._side_override)
        w._set_page(UI.PAGE_WELCOME)
        pump(0.08)
        assert w.page == UI.PAGE_WELCOME and w.side.isVisible() is False and w._side_override is None
        # collapsed + other page -> switch, stay collapsed, no drawer
        click_rail(w, UI.PAGE_REC)
        assert w.page == UI.PAGE_REC and w.side.isVisible() is False and w._side_drawer_active is False and w._side_override is None, ('narrow collapsed other', w.page, w.side.isVisible(), w._side_drawer_active, w._side_override)
        assert w.side.parent() is w.hsplit
        # collapsed + current -> open drawer only, page unchanged
        act0 = c.act['n']
        click_rail(w, UI.PAGE_REC)
        assert w.page == UI.PAGE_REC and w.side.isVisible() is True and w._side_drawer_active is True, ('narrow drawer open', w.page, w.side.isVisible(), w._side_drawer_active)
        assert w._side_override is True and w.side.parent() is w.split_host and w.side_drawer_close.isVisible() is True
        assert c.act['n'] == act0, ('drawer open reactivated current page', c.act['pages'])
        # expanded drawer + other page -> switch, drawer stays open
        click_rail(w, UI.PAGE_TREND)
        assert w.page == UI.PAGE_TREND and w.side.isVisible() is True and w._side_drawer_active is True and w._side_override is True, ('narrow drawer other', w.page, w.side.isVisible(), w._side_drawer_active, w._side_override)
        assert w.side.parent() is w.split_host and w.side_drawer_close.isVisible() is True
        # expanded drawer + current -> close drawer only
        act1 = c.act['n']
        open1 = list(w._workspace_model.open_ids)
        mru1 = list(w._workspace_model.mru)
        click_rail(w, UI.PAGE_TREND)
        assert w.page == UI.PAGE_TREND and w.side.isVisible() is False and w._side_drawer_active is False and w._side_override is False, ('narrow drawer collapse', w.page, w.side.isVisible(), w._side_drawer_active, w._side_override)
        assert w.side.parent() is w.hsplit and c.act['n'] == act1 and list(w._workspace_model.open_ids) == open1 and list(w._workspace_model.mru) == mru1
        # collapsed + other again -> switch without drawer
        click_rail(w, UI.PAGE_HEAT)
        assert w.page == UI.PAGE_HEAT and w.side.isVisible() is False and w._side_drawer_active is False and w._side_override is False, ('narrow collapsed other 2', w.page, w.side.isVisible(), w._side_drawer_active, w._side_override)
        # explicit Ctrl+B opens drawer; drawer close button only closes it
        w.activateWindow()
        w.menu_bar.setFocus()
        QTest.qWait(150)
        assert w.isActiveWindow(), 'main window must be active for Ctrl+B'
        QTest.keyClick(w, Qt.Key_B, Qt.ControlModifier)
        pump(0.22)
        assert w.page == UI.PAGE_HEAT and w.side.isVisible() is True and w._side_drawer_active is True and w._side_override is True, ('Ctrl+B narrow drawer', w.page, w.side.isVisible(), w._side_drawer_active)
        assert w.side.parent() is w.split_host and w.side_drawer_close.isVisible() is True
        act2 = c.act['n']
        QTest.mouseClick(w.side_drawer_close, Qt.LeftButton)
        pump(0.18)
        assert w.page == UI.PAGE_HEAT and w.side.isVisible() is False and w._side_drawer_active is False and w._side_override is None, ('drawer close', w.page, w.side.isVisible(), w._side_drawer_active, w._side_override)
        assert c.act['n'] == act2 and w.side.parent() is w.hsplit
        QTest.keyClick(w, Qt.Key_B, Qt.ControlModifier)
        pump(0.22)
        assert w.page == UI.PAGE_HEAT and w.side.isVisible() is True and w._side_drawer_active is True
        QTest.keyClick(w, Qt.Key_B, Qt.ControlModifier)
        pump(0.22)
        assert w.page == UI.PAGE_HEAT and w.side.isVisible() is False and w._side_drawer_active is False and w._side_override is False
        return {'narrow_visible_entries': vis, 'drawer_cycle': True}
    finally:
        c.close()


def test_multi_board_switch_no_silent_expand():
    c = Case('boards', boards=2)
    try:
        w = c.w
        e = c.e
        b1, b2 = c.boards
        assert b1.key != b2.key and b1.info is not None and b2.info is not None
        w._set_page(UI.PAGE_HEAT)
        pump(0.08)
        assert w._side_override is None and w.side.isVisible() is True, ('initial adaptive state', w._side_override, w.side.isVisible())
        # board switch under the adaptive default must not force an expand override
        w._boards_apply_target(b1.key)
        pump(0.25)
        assert w.page == UI.PAGE_HEAT and w.selected_key == b1.key, (w.page, w.selected_key, b1.key)
        assert w.side.isVisible() is True and w._side_override is None, ('board switch forced override', w.side.isVisible(), w._side_override)
        # collapse via current rail icon, then switch targets -> stays collapsed
        click_rail(w, UI.PAGE_HEAT)
        assert w.page == UI.PAGE_HEAT and w.side.isVisible() is False and w._side_override is False
        w._boards_apply_target(b2.key)
        pump(0.25)
        assert w.page == UI.PAGE_HEAT and w.selected_key == b2.key, (w.page, w.selected_key, b2.key)
        assert w.side.isVisible() is False and w._side_override is False, ('board switch silently expanded sidebar', w.side.isVisible(), w._side_override)
        # explicit choose-switch while collapsed -> stays collapsed
        w._boards_choose_switch(b1.key, True)
        pump(0.25)
        assert w.page == UI.PAGE_HEAT and w.selected_key == b1.key
        assert w.side.isVisible() is False and w._side_override is False, ('choose switch silently expanded sidebar', w.side.isVisible(), w._side_override)
        # keep choice changes nothing
        before = state(w)
        before = dict(before, selected=w.selected_key)
        w._boards_choose_switch(b2.key, False)
        pump(0.2)
        after = dict(state(w), selected=w.selected_key)
        assert after == before, ('keep choice changed state', before, after)
        # locate from center (no conflict) uses apply target and stays collapsed
        assert w._boards_locate_from_center('l1', b2.key) is True
        pump(0.25)
        assert w.selected_key == b2.key and w.page == UI.PAGE_HEAT
        assert w.side.isVisible() is False and w._side_override is False, ('locate silently expanded sidebar', w.side.isVisible(), w._side_override)
        # adding another simulator without explicitly switching does not expand the sidebar
        n0 = len(e.boards)
        w._add_sim_preset('sim24')
        assert wait_for(lambda: len(e.boards) == n0 + 1 and all(b.info is not None for b in e.boards.values()), 6.0), 'sim24 timeout'
        pump(0.2)
        assert w.page == UI.PAGE_HEAT and w.side.isVisible() is False and w._side_override is False, ('add sim expanded sidebar', w.page, w.side.isVisible(), w._side_override)
        # explicit expand -> switching keeps it expanded
        ensure_side(w, True)
        assert w._side_override is True
        w._boards_apply_target(b1.key)
        pump(0.25)
        assert w.selected_key == b1.key and w.page == UI.PAGE_HEAT
        assert w.side.isVisible() is True and w._side_override is True, ('board switch collapsed expanded sidebar', w.side.isVisible(), w._side_override)
        w._boards_choose_switch(b2.key, True)
        pump(0.25)
        assert w.selected_key == b2.key and w.side.isVisible() is True and w._side_override is True
        return {'boards': len(e.boards), 'switches': 5, 'sidebar_states_preserved': True}
    finally:
        c.close()

def test_keyboard_activation_matches_click():
    c = Case('keyboard')
    try:
        w = c.w
        wm = w._workspace_model
        for p in (UI.PAGE_HEAT, UI.PAGE_REC, UI.PAGE_TREND):
            w._set_page(p)
            pump(0.06)
        w._set_page(UI.PAGE_HEAT)
        pump(0.08)
        ensure_side(w, True)
        w.activateWindow()
        w.menu_bar.setFocus()
        QTest.qWait(150)
        assert w.isActiveWindow(), 'main window must be active for keyboard rail activation'
        # Space on another page while expanded -> switch and stay expanded
        rec = w.rail_buttons[UI.PAGE_REC]
        rec.setFocus()
        pump(0.08)
        act0 = c.act['n']
        QTest.keyClick(rec, Qt.Key_Space)
        pump(0.2)
        assert w.page == UI.PAGE_REC and w.side.isVisible() is True, ('Space other expanded', w.page, w.side.isVisible())
        assert c.act['n'] == act0 + 1 and c.act['pages'][-1] == UI.PAGE_REC, ('Space other activation', act0, c.act['pages'])
        assert checked_pages(w) == [UI.PAGE_REC]
        # Space on the current page while expanded -> collapse only
        act1 = c.act['n']
        open1 = list(wm.open_ids)
        mru1 = list(wm.mru)
        QTest.keyClick(rec, Qt.Key_Space)
        pump(0.2)
        assert w.page == UI.PAGE_REC and w.side.isVisible() is False, ('Space current expanded', w.page, w.side.isVisible())
        assert c.act['n'] == act1 and list(wm.open_ids) == open1 and list(wm.mru) == mru1, ('Space current reactivated', c.act['pages'])
        assert checked_pages(w) == [UI.PAGE_REC]
        # Enter on another page while collapsed -> switch and stay collapsed
        trend = w.rail_buttons[UI.PAGE_TREND]
        trend.setFocus()
        pump(0.08)
        act2 = c.act['n']
        QTest.keyClick(trend, Qt.Key_Return)
        pump(0.2)
        assert w.page == UI.PAGE_TREND and w.side.isVisible() is False, ('Enter other collapsed', w.page, w.side.isVisible())
        assert c.act['n'] == act2 + 1 and c.act['pages'][-1] == UI.PAGE_TREND
        assert checked_pages(w) == [UI.PAGE_TREND]
        # Enter on the current page while collapsed -> expand only
        act3 = c.act['n']
        open3 = list(wm.open_ids)
        mru3 = list(wm.mru)
        QTest.keyClick(trend, Qt.Key_Return)
        pump(0.2)
        assert w.page == UI.PAGE_TREND and w.side.isVisible() is True, ('Enter current collapsed', w.page, w.side.isVisible())
        assert c.act['n'] == act3 and list(wm.open_ids) == open3 and list(wm.mru) == mru3, ('Enter current reactivated', c.act['pages'])
        assert checked_pages(w) == [UI.PAGE_TREND]
        return {'space_enter_four_grid': True}
    finally:
        c.close()


def test_double_click_is_two_immediate_clicks():
    c = Case('dbl')
    try:
        w = c.w
        wm = w._workspace_model
        for p in (UI.PAGE_HEAT, UI.PAGE_REC, UI.PAGE_TREND):
            w._set_page(p)
            pump(0.06)
        hits = count_rail_clicks(w)
        # 1) expanded + current page: collapse then expand (two clicks); page/tabs/MRU unchanged
        w._set_page(UI.PAGE_HEAT)
        pump(0.08)
        ensure_side(w, True)
        act0 = c.act['n']
        open0 = list(wm.open_ids)
        mru0 = list(wm.mru)
        hits.clear()
        real_double_click(w.rail_buttons[UI.PAGE_HEAT])
        assert hits == [UI.PAGE_HEAT, UI.PAGE_HEAT], ('double click must emit two clicks', hits)
        assert w.page == UI.PAGE_HEAT and w.side.isVisible() is True, ('dbl expanded current', w.page, w.side.isVisible())
        assert c.act['n'] == act0 and list(wm.open_ids) == open0 and list(wm.mru) == mru0 and checked_pages(w) == [UI.PAGE_HEAT], ('dbl current changed page state', c.act['pages'])
        # 2) collapsed + current page: expand then collapse (two clicks); stays collapsed
        ensure_side(w, False)
        act1 = c.act['n']
        open1 = list(wm.open_ids)
        mru1 = list(wm.mru)
        hits.clear()
        real_double_click(w.rail_buttons[UI.PAGE_HEAT])
        assert hits == [UI.PAGE_HEAT, UI.PAGE_HEAT], hits
        assert w.page == UI.PAGE_HEAT and w.side.isVisible() is False, ('dbl collapsed current', w.page, w.side.isVisible())
        assert c.act['n'] == act1 and list(wm.open_ids) == open1 and list(wm.mru) == mru1 and checked_pages(w) == [UI.PAGE_HEAT], ('dbl collapsed current changed page state', c.act['pages'])
        # 3) collapsed + other page: first click switches and stays collapsed; second click (now current) expands
        act2 = c.act['n']
        open2 = list(wm.open_ids)
        hits.clear()
        real_double_click(w.rail_buttons[UI.PAGE_REC])
        assert hits == [UI.PAGE_REC, UI.PAGE_REC], hits
        assert w.page == UI.PAGE_REC and w.side.isVisible() is True, ('dbl collapsed other', w.page, w.side.isVisible())
        assert c.act['n'] == act2 + 1 and c.act['pages'][-1] == UI.PAGE_REC, ('dbl other activation', c.act['pages'])
        assert checked_pages(w) == [UI.PAGE_REC]
        assert list(wm.open_ids) == open2 and len(wm.open_ids) == len(set(wm.open_ids)) and 'records' in wm.open_ids
        # 4) expanded + other page: first click switches and stays expanded; second click (now current) collapses
        act3 = c.act['n']
        open3 = list(wm.open_ids)
        hits.clear()
        real_double_click(w.rail_buttons[UI.PAGE_TREND])
        assert hits == [UI.PAGE_TREND, UI.PAGE_TREND], hits
        assert w.page == UI.PAGE_TREND and w.side.isVisible() is False, ('dbl expanded other', w.page, w.side.isVisible())
        assert c.act['n'] == act3 + 1 and c.act['pages'][-1] == UI.PAGE_TREND, ('dbl expanded other activation', c.act['pages'])
        assert checked_pages(w) == [UI.PAGE_TREND]
        assert list(wm.open_ids) == open3 and len(wm.open_ids) == len(set(wm.open_ids)) and 'trend' in wm.open_ids
        # 5) two ordinary single clicks with a long pause: decision follows immediate state, no timing window
        w._set_page(UI.PAGE_HEAT)
        pump(0.08)
        ensure_side(w, True)
        click_rail(w, UI.PAGE_HEAT)  # current expanded -> collapse
        assert w.page == UI.PAGE_HEAT and w.side.isVisible() is False
        click_rail(w, UI.PAGE_REC)   # other collapsed -> switch, stay collapsed
        assert w.page == UI.PAGE_REC and w.side.isVisible() is False, ('first ordinary click', w.page, w.side.isVisible())
        QTest.qWait(650)
        click_rail(w, UI.PAGE_REC)   # current collapsed -> expand
        assert w.page == UI.PAGE_REC and w.side.isVisible() is True, ('second delayed ordinary click', w.page, w.side.isVisible())
        return {'double_click_clicks': 2, 'delayed_single_click_gap_ms': 650}
    finally:
        c.close()


TESTS = (
    ('four_grid_all_rail_entries', test_four_grid_all_rail_entries),
    ('tab_click_updates_decision', test_tab_click_updates_decision),
    ('empty_workspace_keeps_state', test_empty_workspace_keeps_state),
    ('more_menu_matches_rail_rule', test_more_menu_matches_rail_rule),
    ('disabled_settings_and_independent_commands', test_disabled_settings_and_independent_commands),
    ('explicit_toggles_only_change_visibility', test_explicit_toggles_only_change_visibility),
    ('reflow_minimize_no_silent_expand', test_reflow_minimize_no_silent_expand),
    ('narrow_drawer_states', test_narrow_drawer_states),
    ('multi_board_switch_no_silent_expand', test_multi_board_switch_no_silent_expand),
    ('keyboard_activation_matches_click', test_keyboard_activation_matches_click),
    ('double_click_is_two_immediate_clicks', test_double_click_is_two_immediate_clicks),
)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    only = [s for s in os.environ.get('SIDEBAR01_ONLY', '').split(',') if s]
    for name, fn in TESTS:
        if only and name not in only and not any(name.startswith(o) for o in only):
            continue
        note(name, fn)
    ok = bool(RES) and all(v['passed'] for v in RES.values())
    payload = {'ok': ok, 'passed': sum(1 for v in RES.values() if v['passed']), 'total': len(RES),
               'app_version': UI.APP_VERSION, 'platform': os.environ.get('QT_QPA_PLATFORM', ''),
               'isolated_localappdata': os.environ.get('LOCALAPPDATA', ''), 'results': RES}
    (OUT / 'sidebar_result.json').write_text(json.dumps(payload, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    print(json.dumps({'ok': ok, 'passed': payload['passed'], 'total': payload['total'],
                      'failed': [k for k, v in RES.items() if not v['passed']]}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
