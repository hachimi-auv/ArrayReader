"""ZH: 复修01 主题回归（第6项主题部分）：工作台预览内嵌提示仅在完整可读时绘制，顶部可换行 hint 与完整 tooltip/无障碍描述保留；主题选择器动态缩放/退出用独立 Python 子进程逐例验证，记录请求/实际 dialog 与宿主窗口宽度、真实最小尺寸、退出码与证据 JSON；覆盖中英、宽窗/紧凑/极窄最小宽度、悬停/试色/揭色定时器与对象清理。

EN: Rework 01 theme regression (item 6, theme scope): workbench-preview embedded hints paint only when fully readable while the wrapped top hint and complete tooltip/accessible description stay intact; theme-picker dynamic resize/exit is verified in one independent Python child process per case, recording requested/actual dialog and host widths, real minimum sizes, exit codes and evidence JSON; covers zh/en, wide/compact/extreme minimum widths, hover/try-on/reveal timers and object cleanup."""
from __future__ import annotations
import json
import os
import shiboken6
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QT_QPA_FONTDIR', r'C:\Windows\Fonts')
os.environ.setdefault('PYTHONIOENCODING', 'utf-8')

HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
OUT = ROOT / '08_验证' / '待复验' / '1.3.0实测反馈01' / '复修01' / 'themes' / 'evidence'
sys.path.insert(0, str(SRC))

from PySide6.QtCore import QCoreApplication, QEvent, QPointF, QRect, QSettings, QStandardPaths, Qt
from PySide6.QtGui import QColor, QFontMetrics, QImage, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from arrayreader import engine as E
from arrayreader import i18n
from arrayreader import resources as R
from arrayreader.ui import mainwindow as UI
from arrayreader.ui import theme as TH
from arrayreader.ui.theme_picker import ThemePicker, WorkbenchPreview

APP = None
COMPACT_WIDTH = 780
LANGUAGES = ('zh-CN', 'en-US')


def _pump(sec=0.10, engine=None):
    """ZH: 有界处理 Qt 事件并推进引擎。 EN: Bounded Qt event pumping with optional engine ticking."""
    end = time.time() + float(sec)
    while time.time() < end:
        if engine is not None:
            try:
                engine.tick()
            except Exception:
                pass
        APP.processEvents()
        time.sleep(0.002)
    if engine is not None:
        try:
            engine.tick()
        except Exception:
            pass
    APP.processEvents()


def _flush_deletes():
    """ZH: 无真实事件循环的离屏进程中显式处理 DeferredDelete，验证对象已删除。 EN: Process DeferredDelete explicitly in offscreen runs without a real event loop so object deletion can be verified."""
    try:
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    except Exception:
        pass
    try:
        APP.processEvents()
    except Exception:
        pass


def _child_env():
    """ZH: 子进程临时用户目录，避免触碰真实用户设置。 EN: Temporary user directories for child processes so real user settings are never touched."""
    tmp = tempfile.mkdtemp(prefix='rework01_themes_env_')
    for key in ('USERPROFILE', 'APPDATA', 'LOCALAPPDATA', 'HOME', 'XDG_CACHE_HOME', 'XDG_CONFIG_HOME', 'XDG_DATA_HOME'):
        if key == 'LOCALAPPDATA':
            sub = Path(tmp) / 'userprofile' / 'AppData' / 'Local'
        elif key == 'APPDATA':
            sub = Path(tmp) / 'userprofile' / 'AppData' / 'Roaming'
        else:
            sub = Path(tmp) / key.lower()
        sub.mkdir(parents=True, exist_ok=True)
        os.environ[key] = str(sub)
    return tmp


class _Host:
    """ZH: 临时设置/引擎/离屏主窗口夹具。 EN: Isolated settings/engine/offscreen MainWindow fixture."""

    def __init__(self, size=(1366, 768), lang='zh-CN', saved_theme='lavender'):
        self.td = tempfile.TemporaryDirectory(prefix='rework01_themes_host_')
        self.lang = lang
        self.qs = QSettings(str(Path(self.td.name) / 'settings.ini'), QSettings.IniFormat)
        self.qs.setValue('theme', saved_theme)
        self.qs.setValue('ui/language', lang)
        self.qs.sync()
        self.e = E.Engine()
        self.w = UI.MainWindow(self.qs, engine=self.e, auto_update_check=False, poll_update_close=False)
        self.w.resize(*size)
        self.w.show()
        _pump(0.12, self.e)
        self.e.stop()
        self.e.start = lambda: None
        self.w.set_language(lang, persist=False)
        _pump(0.10, self.e)

    def pump(self, sec=0.10):
        _pump(sec, self.e)

    def close(self):
        try:
            self.w._closed = True
            self.w.timer.stop()
            self.w.hide()
            self.e.shutdown()
        except Exception:
            pass
        _pump(0.06)
        try:
            self.w.deleteLater()
            _pump(0.10)
            _flush_deletes()
            _pump(0.04)
        except Exception:
            pass
        try:
            self.td.cleanup()
        except Exception:
            pass


class _BareHost(QWidget):
    """ZH: 不经过 MainWindow 的轻量 QWidget 宿主（主题+主题样式+_apply_theme），用于隔离 ThemePicker 自身与主窗口/QProxyStyle 退出问题。 EN: Lightweight QWidget host without MainWindow (themes + theme stylesheet + _apply_theme) to isolate ThemePicker itself from MainWindow/QProxyStyle teardown issues."""

    def __init__(self, lang='zh-CN', size=(1366, 768)):
        super().__init__()
        self.lang = lang
        self.td = tempfile.TemporaryDirectory(prefix='rework01_bare_host_')
        self.themes = R.load_themes()
        self.theme_id = 'lavender'
        self.calls = []
        self.w = self
        data = TH.resolve(self.theme_id, self.themes)
        colors = dict(data['colors'])
        colors['_kind'] = str(data.get('kind', ''))
        self.setObjectName('bareThemeHost')
        self.setStyleSheet(TH.stylesheet(colors))
        self.resize(*size)
        self.show()
        _pump(0.08)

    def pump(self, sec=0.10):
        _pump(sec)

    def _apply_theme(self, key, persist=True):
        self.calls.append((str(key), bool(persist)))
        self.theme_id = str(key)

    def close(self):
        try:
            self.hide()
            self.deleteLater()
            _pump(0.08)
            _flush_deletes()
        except Exception:
            pass
        try:
            self.td.cleanup()
        except Exception:
            pass


def _new_picker(host):
    """ZH: 显示一个新的主题选择器。 EN: Show a fresh theme picker."""
    p = ThemePicker(host.w, host.w.theme_id)
    p.show()
    host.pump(0.12)
    return p


def _dispose_picker(p):
    """ZH: 异常兜底清理选择器，避免半初始化/悬空对象影响进程退出。 EN: Fallback picker cleanup so a half-initialized or dangling object cannot affect process exit."""
    if p is None:
        return
    try:
        if p.isVisible():
            p.reject()
        _pump(0.06)
        if shiboken6.isValid(p):
            p.deleteLater()
            _pump(0.10)
            _flush_deletes()
    except Exception:
        pass


def _hint_fit(p):
    """ZH: 顶部可换行 hint 的文本/换行/高度完整性。 EN: Text/wrap/height completeness of the wrapped top hint."""
    lab = p.hint_label
    full = i18n.tr('ui.theme.picker.hint')
    fm = QFontMetrics(lab.font())
    br = fm.boundingRect(QRect(0, 0, max(1, lab.width()), 10000), int(Qt.TextWordWrap), lab.text())
    hfw = int(lab.heightForWidth(max(1, lab.width())))
    needed_h = max(int(br.height()), hfw)
    return {
        'text': lab.text(), 'expected': full, 'text_matches': bool(lab.text() == full),
        'word_wrap': bool(lab.wordWrap()), 'visible': bool(lab.isVisible()),
        'size': [int(lab.width()), int(lab.height())],
        'needed': [int(br.width()), int(needed_h)], 'font_height': int(fm.height()),
        'accessible_description': lab.accessibleDescription(),
        'fits': bool(lab.width() >= br.width() and lab.height() >= needed_h),
    }


def _preview_hint_state(p):
    """ZH: 预览标题与预览控件的完整 tooltip/无障碍描述。 EN: Complete tooltip/accessible description on preview title and preview widget."""
    full = i18n.tr('ui.theme.picker.hint')
    title = i18n.tr('ui.theme.preview.title')
    return {
        'expected_hint': full, 'expected_title': title,
        'hint_label_description': p.hint_label.accessibleDescription(),
        'preview_title': {
            'text': p.preview_title.text(), 'tooltip': p.preview_title.toolTip(),
            'accessible_description': p.preview_title.accessibleDescription(),
            'accessible_name': p.preview_title.accessibleName(),
        },
        'preview_pane': {
            'tooltip': p.preview_pane.toolTip(),
            'accessible_description': p.preview_pane.accessibleDescription(),
            'accessible_name': p.preview_pane.accessibleName(),
        },
    }


def _paint_snapshot(pane):
    """ZH: 读取最近一次绘制报告，验证所有已绘文本确实完整可读。 EN: Read the last paint report and check every painted text really fits."""
    pane.repaint()
    APP.processEvents()
    report = pane.paint_report()
    embedded = report.get('embedded_texts', [])
    truncated_drawn = [e['name'] for e in embedded if e['drawn'] and (e['needed_width'] > e['available_width'] or e['needed_height'] > e['available_height'])]
    return {
        'size': [int(pane.width()), int(pane.height())],
        'embedded_texts': embedded,
        'truncated_drawn': truncated_drawn,
        'tooltip_sample_drawn': bool(report.get('tooltip_sample_drawn')),
        'tooltip_sample_rect': list(report.get('tooltip_sample_rect', [])),
        'tooltip_rect': ([] if pane.tooltip_sample_rect().isEmpty() else list(pane.tooltip_sample_rect().getRect())),
        'tooltip_palette': pane.sample_tooltip_palette(),
        'minimum_size': [int(pane.minimumWidth()), int(pane.minimumHeight())],
    }


def _snapshot(host, p, requested=None, tag=''):
    """ZH: 记录一次选择器布局/提示/绘制状态。 EN: Record one picker layout/hint/paint snapshot."""
    snap = {
        'tag': tag,
        'requested': list(requested) if requested is not None else None,
        'dialog': [int(p.width()), int(p.height())],
        'host_window': [int(host.w.width()), int(host.w.height())],
        'compact': bool(p.is_compact()),
        'preview_card_visible': bool(p.preview_card.isVisible()),
        'preview_card_hidden': bool(p.preview_card.isHidden()),
        'preview_pane_size': [int(p.preview_pane.width()), int(p.preview_pane.height())],
        'minimum_size': [int(p.minimumWidth()), int(p.minimumHeight())],
        'compact_minimum': list(p.compact_minimum().toTuple()),
        'wide_layout_minimum': list(p.wide_layout_minimum().toTuple()),
        'minimum_size_hint': [int(p.minimumSizeHint().width()), int(p.minimumSizeHint().height())],
        'top_hint': _hint_fit(p),
        'hints': _preview_hint_state(p),
        'hover_timer_active': bool(p._hover_timer.isActive()),
    }
    if p.preview_card.isVisible():
        snap['paint'] = _paint_snapshot(p.preview_pane)
    return snap


def _assert_hint_state(snap):
    """ZH: 断言顶部 hint 完整显示且预览控件/标题携带完整 hint。 EN: Assert the top hint is complete and preview widget/title carry the full hint."""
    th = snap['top_hint']
    assert th['text_matches'], th
    assert th['word_wrap'], th
    assert th['visible'], th
    assert th['fits'], th
    hints = snap['hints']
    full = hints['expected_hint']
    title = hints['expected_title']
    assert hints['hint_label_description'] == full, hints
    pt = hints['preview_title']
    assert pt['text'] == title, pt
    assert pt['tooltip'] == full, pt
    assert pt['accessible_description'] == full, pt
    assert pt['accessible_name'] == title, pt
    pp = hints['preview_pane']
    assert pp['tooltip'] == full, pp
    assert pp['accessible_description'] == full, pp
    assert pp['accessible_name'] == title, pp


def _assert_paint_clean(snap):
    """ZH: 断言任意已绘嵌入文本都完整可读，不完整者一律未画。 EN: Assert every painted embedded text fits and every non-fitting one was skipped."""
    paint = snap['paint']
    assert paint['size'] == snap['preview_pane_size'], (paint['size'], snap['preview_pane_size'])
    assert paint['truncated_drawn'] == [], paint['truncated_drawn']
    for e in paint['embedded_texts']:
        fits = e['needed_width'] <= e['available_width'] and e['needed_height'] <= e['available_height']
        assert bool(e['drawn']) == bool(fits), e
    names = {e['name']: e for e in paint['embedded_texts']}
    for required in ('brand', 'badge', 'tab_title', 'status'):
        assert required in names, (required, sorted(names))
    return names


def _pane_image(pane):
    return pane.grab().toImage().convertToFormat(QImage.Format_ARGB32)


def _count_color(img, pane, rect, color_hex):
    """ZH: 统计取图矩形内与指定颜色相同的像素数（处理 DPR 缩放）。 EN: Count pixels matching a colour inside a widget rect (DPR-aware)."""
    sx = img.width() / max(1, pane.width())
    sy = img.height() / max(1, pane.height())
    target = QColor(color_hex).rgb() & 0xFFFFFF
    x0 = int(round((rect[0] + 2) * sx))
    x1 = int(round((rect[0] + rect[2] - 2) * sx)) - 1
    y0 = int(round((rect[1] + 2) * sy))
    y1 = int(round((rect[1] + rect[3] - 2) * sy)) - 1
    count = 0
    for y in range(max(0, y0), min(img.height(), y1 + 1)):
        for x in range(max(0, x0), min(img.width(), x1 + 1)):
            if (img.pixelColor(x, y).rgb() & 0xFFFFFF) == target:
                count += 1
    return count


def _count_not_color(img, pane, rect, color_hex, trim_bottom=3):
    """ZH: 统计取图矩形内与该背景色不同的像素数（用于确认被跳过文本区域没有残留字形）。 EN: Count pixels differing from a background colour inside a rect (proves skipped text left no glyph pixels)."""
    sx = img.width() / max(1, pane.width())
    sy = img.height() / max(1, pane.height())
    target = QColor(color_hex).rgb() & 0xFFFFFF
    x0 = int(round((rect[0] + 2) * sx))
    x1 = int(round((rect[0] + rect[2] - 2) * sx)) - 1
    y0 = int(round((rect[1] + 2) * sy))
    y1 = int(round((rect[1] + rect[3] - trim_bottom) * sy)) - 1
    count = 0
    for y in range(max(0, y0), min(img.height(), y1 + 1)):
        for x in range(max(0, x0), min(img.width(), x1 + 1)):
            if (img.pixelColor(x, y).rgb() & 0xFFFFFF) != target:
                count += 1
    return count


def _hint_pixel_check(pane, paint, top_hex, expect_drawn):
    entry = next((e for e in paint['embedded_texts'] if e['name'] == 'top_embedded_hint'), None)
    assert entry is not None, 'top_embedded_hint entry missing'
    img = _pane_image(pane)
    non_bg = _count_not_color(img, pane, entry['rect'], top_hex)
    if expect_drawn:
        assert entry['drawn'] and non_bg > 0, (entry, non_bg)
    else:
        assert not entry['drawn'] and non_bg == 0, (entry, non_bg)
    return {'entry': entry, 'non_background_pixels': int(non_bg)}


def _assert_badge_and_palette(host, p, paint):
    """ZH: 像素/控件断言：英文徽标完整绘制且提示样例配色保留。 EN: Pixel/widget asserts: English badge fully drawn and tooltip sample palette retained."""
    names = {e['name']: e for e in paint['embedded_texts']}
    badge = names.get('badge')
    assert badge is not None and badge['drawn'], badge
    data = TH.resolve(p.preview_pane.current_key(), host.w.themes)
    colors = data['colors']
    img = _pane_image(p.preview_pane)
    inner = [badge['rect'][0] + 4, badge['rect'][1] + 4, badge['rect'][2] - 8, badge['rect'][3] - 8]
    n_text = _count_not_color(img, p.preview_pane, inner, colors['accent'], trim_bottom=0)
    assert n_text > 0, (badge, n_text, colors['accent'])
    expected_tip = TH.tooltip_palette(colors, str(data.get('kind', '')))
    assert paint['tooltip_palette'] == expected_tip, (paint['tooltip_palette'], expected_tip)
    assert paint['tooltip_sample_drawn'] is True, paint
    rect = paint['tooltip_sample_rect']
    assert len(rect) == 4 and rect == paint['tooltip_rect'], (rect, paint['tooltip_rect'])
    bg = QColor(expected_tip['bg']).rgb() & 0xFFFFFF
    sx = img.width() / max(1, p.preview_pane.width())
    sy = img.height() / max(1, p.preview_pane.height())
    px = min(img.width() - 1, int(round((rect[0] + 3) * sx)))
    py = min(img.height() - 1, int(round((rect[1] + 3) * sy)))
    assert (img.pixelColor(px, py).rgb() & 0xFFFFFF) == bg, (rect, img.pixelColor(px, py).name(), expected_tip['bg'])
    return {'badge_text_pixels': int(n_text), 'tooltip_palette': expected_tip}


def _save_png(widget, rel):
    path = Path(OUT) / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    widget.grab().save(str(path))
    return rel


def _scenario_fixed(host, lang):
    steps = []
    p = None
    try:
        p = _new_picker(host)
        snap = _snapshot(host, p, tag='initial')
        assert snap['dialog'] == [940, 650], snap['dialog']
        assert snap['compact'] is False and snap['preview_card_visible'] is True, snap
        assert snap['compact_minimum'] == ([240, 232] if lang == 'zh-CN' else [325, 232]), snap['compact_minimum']
        assert snap['wide_layout_minimum'] == [769, 432], snap['wide_layout_minimum']
        assert snap['minimum_size_hint'] == [769, 432], snap['minimum_size_hint']
        _assert_hint_state(snap)
        names = _assert_paint_clean(snap)
        assert names['top_embedded_hint']['drawn'] is False and names['top_embedded_hint']['needed_width'] > names['top_embedded_hint']['available_width'], names['top_embedded_hint']
        assert names['top_embedded_hint']['text'] == i18n.tr('ui.theme.picker.hint')
        data = TH.resolve(p.preview_pane.current_key(), host.w.themes)
        top_hex = data['colors']['top']
        hx = _hint_pixel_check(p.preview_pane, snap['paint'], top_hex, expect_drawn=False)
        bz = _assert_badge_and_palette(host, p, snap['paint'])
        snap['hint_pixels'] = hx
        snap['badge_tooltip'] = bz
        snap['screenshot'] = _save_png(p, f'after/{lang}_fixed_1366_wide.png')
        snap['preview_screenshot'] = _save_png(p.preview_pane, f'after/{lang}_preview_wide.png')
        steps.append(snap)
        p.reject()
        host.pump(0.08)
        assert not p.isVisible() and p.choice is None and p.commit_count == 0
        assert p._hover_timer.isActive() is False
        pane_ref = p.preview_pane
        p.deleteLater()
        host.pump(0.12)
        _flush_deletes()
        host.pump(0.04)
        assert not shiboken6.isValid(p) and not shiboken6.isValid(pane_ref), 'picker/preview C++ object not deleted'
        p = None
        return {'scenario': 'fixed', 'lang': lang, 'steps': steps, 'cleanup': {'picker_deleted': True, 'preview_deleted': True, 'hover_timer_active': False}}
    finally:
        _dispose_picker(p)


def _expected_after_resize(lang, request, compact_min, wide_min):
    rw, rh = int(request[0]), int(request[1])
    compact = rw < COMPACT_WIDTH
    if compact:
        return compact, [max(rw, compact_min[0]), max(rh, compact_min[1])]
    return compact, [rw, max(rh, wide_min[1])]


def _scenario_dynamic(host, lang, args):
    rounds = max(1, int(args.get('rounds', 2)))
    sequence = [(800, 480), (780, 480), (620, 420), (520, 360), (300, 260), (240, 232), (1366, 768), (240, 232), (800, 300), (520, 360)]
    shots = {(800, 480), (780, 480), (620, 420), (520, 360), (1366, 768), (240, 232)}
    steps = []
    cleanup_paths = []
    expected_compact_min = [240, 232] if lang == 'zh-CN' else [325, 232]
    p = None
    try:
        for rnd in range(rounds):
            p = _new_picker(host)
            first = _snapshot(host, p, tag=f'round{rnd}_initial')
            assert first['dialog'] == [940, 650] and first['compact'] is False, first
            assert first['compact_minimum'] == expected_compact_min, first['compact_minimum']
            assert first['wide_layout_minimum'] == [769, 432], first['wide_layout_minimum']
            assert first['minimum_size_hint'] == [769, 432], first['minimum_size_hint']
            steps.append(first)
            prev_wide = True
            for (rw, rh) in sequence:
                p.resize(rw, rh)
                host.pump(0.10)
                snap = _snapshot(host, p, requested=(rw, rh), tag=f'round{rnd}_resize_{rw}x{rh}')
                expect_compact, expect_size = _expected_after_resize(lang, (rw, rh), snap['compact_minimum'], snap['wide_layout_minimum'])
                assert snap['dialog'] == expect_size, (lang, rw, rh, snap['dialog'], expect_size, snap['compact'])
                assert snap['compact'] is expect_compact, (lang, rw, rh, snap['compact'], expect_compact)
                assert snap['preview_card_visible'] is (not expect_compact), (lang, rw, rh, snap['preview_card_visible'])
                assert snap['minimum_size'] == snap['compact_minimum'], (snap['minimum_size'], snap['compact_minimum'])
                assert snap['host_window'] == [1366, 768], snap['host_window']
                assert snap['compact_minimum'] == expected_compact_min, snap['compact_minimum']
                assert snap['wide_layout_minimum'] == [769, 432], snap['wide_layout_minimum']
                assert snap['minimum_size_hint'] == (snap['compact_minimum'] if expect_compact else snap['wide_layout_minimum']), (snap['minimum_size_hint'], expect_compact, snap['compact_minimum'], snap['wide_layout_minimum'])
                _assert_hint_state(snap)
                if not expect_compact:
                    names = _assert_paint_clean(snap)
                    assert names['top_embedded_hint']['needed_width'] > names['top_embedded_hint']['available_width'], names['top_embedded_hint']
                    data = TH.resolve(p.preview_pane.current_key(), host.w.themes)
                    snap['hint_pixels'] = _hint_pixel_check(p.preview_pane, snap['paint'], data['colors']['top'], expect_drawn=False)
                    _assert_badge_and_palette(host, p, snap['paint'])
                snap['direct_from_wide'] = bool(prev_wide and expect_compact)
                if rnd == 0 and (rw, rh) in shots:
                    suffix = 'wide' if not expect_compact else 'compact'
                    snap['screenshot'] = _save_png(p, f'after/{lang}_dyn_{rw}x{rh}_{suffix}.png')
                    if not expect_compact:
                        snap['preview_screenshot'] = _save_png(p.preview_pane, f'after/{lang}_preview_{rw}x{rh}.png')
                steps.append(snap)
                prev_wide = not expect_compact
                if expect_compact and rw <= snap['compact_minimum'][0]:
                    snap['at_minimum_boundary'] = True
            if rnd % 2 == 0:
                p.reject()
                host.pump(0.10)
                assert not p.isVisible() and p.choice is None and not p._hover_timer.isActive()
                cleanup_paths.append('reject')
            else:
                QTest.mouseClick(p.update_btn, Qt.LeftButton)
                host.pump(0.12)
                assert not p.isVisible() and p.update_requested is True and p.choice is None
                assert not p._hover_timer.isActive()
                cleanup_paths.append('update_handoff')
            pane_ref = p.preview_pane
            p.deleteLater()
            host.pump(0.12)
            _flush_deletes()
            host.pump(0.04)
            assert not shiboken6.isValid(p) and not shiboken6.isValid(pane_ref), 'picker/preview C++ object not deleted'
            p = None
        return {'scenario': 'dynamic', 'lang': lang, 'rounds': rounds, 'steps': steps, 'cleanup_paths': cleanup_paths, 'cleanup': {'picker_deleted': True, 'preview_deleted': True}}
    finally:
        _dispose_picker(p)


def _scenario_bare_picker(lang, args):
    """ZH: 不经 MainWindow 的主题选择器独立子进程场景：只带主题/样式表的轻量宿主，覆盖动态缩放、最小宽度、试色/搜索还原与退出清理，隔离主窗口 QProxyStyle 退出问题。 EN: Standalone picker child scenario without MainWindow: lightweight themed host covers dynamic resize, minimum widths, try-on/search restore and exit cleanup, isolating picker issues from MainWindow QProxyStyle teardown."""
    rounds = max(1, int(args.get('rounds', 2)))
    sequence = [(800, 480), (780, 480), (620, 420), (520, 360), (240, 232), (1366, 768), (240, 232), (800, 300)]
    expected_compact_min = [240, 232] if lang == 'zh-CN' else [325, 232]
    steps = []
    i18n.set_language(lang)
    _pump(0.04)
    host = _BareHost(lang, (1366, 768))
    p = None
    try:
        for rnd in range(rounds):
            p = _new_picker(host)
            first = _snapshot(host, p, tag=f'bare_round{rnd}_initial')
            assert first['dialog'] == [940, 650] and first['compact'] is False, first
            assert first['compact_minimum'] == expected_compact_min, first['compact_minimum']
            assert first['wide_layout_minimum'] == [769, 432], first['wide_layout_minimum']
            assert first['minimum_size_hint'] == [769, 432], first['minimum_size_hint']
            steps.append(first)
            prev_wide = True
            for (rw, rh) in sequence:
                p.resize(rw, rh)
                host.pump(0.08)
                snap = _snapshot(host, p, requested=(rw, rh), tag=f'bare_round{rnd}_resize_{rw}x{rh}')
                expect_compact, expect_size = _expected_after_resize(lang, (rw, rh), snap['compact_minimum'], snap['wide_layout_minimum'])
                assert snap['dialog'] == expect_size, (lang, rw, rh, snap['dialog'], expect_size, snap['compact'])
                assert snap['compact'] is expect_compact, (lang, rw, rh, snap['compact'], expect_compact)
                assert snap['preview_card_visible'] is (not expect_compact), (lang, rw, rh, snap['preview_card_visible'])
                assert snap['minimum_size'] == snap['compact_minimum'], (snap['minimum_size'], snap['compact_minimum'])
                assert snap['host_window'] == [1366, 768], snap['host_window']
                assert snap['compact_minimum'] == expected_compact_min, snap['compact_minimum']
                assert snap['wide_layout_minimum'] == [769, 432], snap['wide_layout_minimum']
                assert snap['minimum_size_hint'] == (snap['compact_minimum'] if expect_compact else snap['wide_layout_minimum']), (snap['minimum_size_hint'], expect_compact)
                _assert_hint_state(snap)
                if not expect_compact:
                    names = _assert_paint_clean(snap)
                    assert names['top_embedded_hint']['drawn'] is False, names['top_embedded_hint']
                    data = TH.resolve(p.preview_pane.current_key(), host.themes)
                    snap['hint_pixels'] = _hint_pixel_check(p.preview_pane, snap['paint'], data['colors']['top'], expect_drawn=False)
                    _assert_badge_and_palette(host, p, snap['paint'])
                snap['direct_from_wide'] = bool(prev_wide and expect_compact)
                steps.append(snap)
                prev_wide = not expect_compact
            if rnd % 2 == 1:
                p.resize(1366, 768)
                host.pump(0.08)
                p.edit.setText('indigo')
                host.pump(0.06)
                assert p.preview_key() == 'indigo', p.preview_key()
                _item = p._preview_rows.get('indigo'); p.items.scrollToItem(_item); host.pump(0.08)
                _rect = p.items.visualItemRect(_item)
                QTest.mouseClick(p.items.viewport(), Qt.LeftButton, Qt.NoModifier, _rect.center())
                host.pump(0.08)
                assert host.calls == [('indigo', False)] and host.theme_id == 'indigo' and p.trial_key() == 'indigo', (host.calls, host.theme_id, p.trial_key())
                p.resize(520, 360)
                host.pump(0.08)
                assert [p.width(), p.height()] == [520, 360] and p.is_compact(), (p.width(), p.height(), p.is_compact())
                p.edit.setText('celadon')
                host.pump(0.08)
                assert p.preview_key() == 'celadon' and p.trial_key() is None and host.theme_id == 'lavender', (p.preview_key(), p.trial_key(), host.theme_id)
                assert host.calls == [('indigo', False), ('lavender', False)], host.calls
                steps.append({'tag': 'bare_try_on_restore', 'requested': [520, 360], 'dialog': [int(p.width()), int(p.height())], 'preview_key': p.preview_key(), 'trial_key': p.trial_key(), 'host_theme_id': host.theme_id, 'applied_calls': [list(x) for x in host.calls]})
            p.reject()
            host.pump(0.08)
            assert not p.isVisible() and p.choice is None and not p._hover_timer.isActive()
            pane_ref = p.preview_pane
            p.deleteLater()
            host.pump(0.10)
            _flush_deletes()
            host.pump(0.04)
            assert not shiboken6.isValid(p) and not shiboken6.isValid(pane_ref), 'bare picker/preview C++ object not deleted'
            p = None
        return {'scenario': 'bare_picker', 'lang': lang, 'rounds': rounds, 'steps': steps, 'bare_host': True, 'cleanup': {'picker_deleted': True, 'preview_deleted': True, 'hover_timer_active': False}}
    finally:
        _dispose_picker(p)
        host.close()


def _scenario_preview_widths(args):
    steps = []
    host = None
    try:
        themes = R.load_themes()
        data = TH.resolve('lavender', themes)
        for lang in LANGUAGES:
            i18n.set_language(lang)
            APP.processEvents()
            colors = dict(data['colors'])
            colors['_kind'] = str(data.get('kind', ''))
            host = QWidget()
            host.setObjectName('paneStyleHost')
            host.setStyleSheet(TH.stylesheet(colors))
            host.resize(1000, 520)
            host.show()
            _pump(0.06)
            pane = WorkbenchPreview(host)
            pane.move(10, 10)
            pane.set_theme('lavender', data, 'lavender')
            pane.show()
            _pump(0.06)
            assert pane.minimumWidth() == 200 and pane.minimumHeight() == 230, (pane.minimumWidth(), pane.minimumHeight())
            full = i18n.tr('ui.theme.picker.hint')
            title = i18n.tr('ui.theme.preview.title')
            for requested_w in (800, 422, 360, 300, 240, 200, 160):
                pane.resize(requested_w, 380)
                _pump(0.06)
                expected_w = max(requested_w, 200)
                assert pane.width() == expected_w, (lang, requested_w, pane.width(), expected_w)
                paint = _paint_snapshot(pane)
                assert paint['truncated_drawn'] == [], paint
                for e in paint['embedded_texts']:
                    fits = e['needed_width'] <= e['available_width'] and e['needed_height'] <= e['available_height']
                    assert bool(e['drawn']) == bool(fits), (lang, requested_w, e)
                names = {e['name']: e for e in paint['embedded_texts']}
                hint_entry = names.get('top_embedded_hint')
                assert hint_entry is not None, (lang, requested_w)
                expect_drawn = requested_w >= 700
                if expect_drawn:
                    assert hint_entry['drawn'] is True, (lang, requested_w, hint_entry)
                else:
                    assert hint_entry['drawn'] is False and hint_entry['needed_width'] > hint_entry['available_width'], (lang, requested_w, hint_entry)
                hx = _hint_pixel_check(pane, paint, data['colors']['top'], expect_drawn=expect_drawn)
                assert pane.toolTip() == full and pane.accessibleDescription() == full, (pane.toolTip(), pane.accessibleDescription(), full)
                assert pane.accessibleName() == title, pane.accessibleName()
                tip_entry = names.get('tooltip_sample')
                assert tip_entry is not None, (lang, requested_w)
                assert paint['tooltip_sample_drawn'] == bool(tip_entry['drawn']), (lang, requested_w, tip_entry, paint['tooltip_sample_drawn'])
                if tip_entry['drawn']:
                    assert len(paint['tooltip_sample_rect']) == 4 and paint['tooltip_sample_rect'] == paint['tooltip_rect'], (lang, requested_w, paint['tooltip_sample_rect'], paint['tooltip_rect'])
                else:
                    assert paint['tooltip_sample_rect'] == [] and paint['tooltip_rect'] == [], (lang, requested_w)
                if requested_w >= 240:
                    assert tip_entry['drawn'] is True, (lang, requested_w, tip_entry)
                expected_tip = TH.tooltip_palette(data['colors'], str(data.get('kind', '')))
                assert paint['tooltip_palette'] == expected_tip, (paint['tooltip_palette'], expected_tip)
                shot = _save_png(pane, f'after/pane_{lang}_{requested_w}.png') if requested_w in (800, 422, 300, 200) else None
                steps.append({
                    'lang': lang, 'requested_width': requested_w, 'actual_width': int(pane.width()), 'height': int(pane.height()),
                    'minimum_size': [int(pane.minimumWidth()), int(pane.minimumHeight())],
                    'paint': paint, 'hint_pixels': hx,
                    'tooltip': pane.toolTip(), 'accessible_description': pane.accessibleDescription(), 'accessible_name': pane.accessibleName(),
                    'screenshot': shot,
                })
            pane.hide()
            pane.deleteLater()
            _pump(0.06)
            _flush_deletes()
            host.hide()
            host.deleteLater()
            _pump(0.06)
            _flush_deletes()
            host = None
        i18n.set_language('zh-CN')
        return {'scenario': 'preview_widths', 'steps': steps, 'preview_min_width': 200}
    finally:
        try:
            if host is not None:
                host.deleteLater()
                _pump(0.05)
        except Exception:
            pass


def _scenario_lifecycle(lang, args):
    host = _Host((1366, 768), lang, 'lavender')
    steps = []
    p = p2 = p3 = None
    try:
        p = _new_picker(host)
        assert p.is_compact() is False and [p.width(), p.height()] == [940, 650]
        target = 'indigo'
        _it = p._preview_rows[target]; p.items.scrollToItem(_it); _pump(0.05, host.e)
        _r = p.items.visualItemRect(_it); _vp = p.items.viewport()
        _ev = QMouseEvent(QEvent.MouseMove, QPointF(_r.center()), QPointF(_vp.mapToGlobal(_r.center())), Qt.NoButton, Qt.NoButton, Qt.NoModifier)
        APP.sendEvent(_vp, _ev)
        assert p._hover_timer.isActive(), 'hover timer did not start'
        p.resize(520, 360)
        _pump(0.03, host.e)
        assert p.is_compact() and [p.width(), p.height()] == [520, 360], (p.width(), p.height(), p.is_compact())
        _pump(0.26, host.e)
        assert not p._hover_timer.isActive(), 'hover timer still active after firing'
        assert p.preview_key() == target, ('hover after compact resize', p.preview_key(), target)
        steps.append({'tag': 'hover_timer_compact_resize', 'requested': [520, 360], 'dialog': [int(p.width()), int(p.height())], 'preview_key': p.preview_key(), 'hover_timer_active': bool(p._hover_timer.isActive())})
        # 250 ms hover already revealed and previewed the candidate; no separate try-on switch exists.
        assert p.trial_key() == target and host.w.theme_id == target, (p.trial_key(), host.w.theme_id)
        assert host.w.settings.value('theme') == 'lavender', host.w.settings.value('theme')
        p.resize(620, 420)
        host.pump(0.10)
        assert [p.width(), p.height()] == [620, 420] and p.is_compact()
        p.edit.setText('青瓷')
        host.pump(0.08)
        assert p.preview_key() == 'celadon', p.preview_key()
        assert p.trial_key() is None and host.w.theme_id == 'lavender', (p.trial_key(), host.w.theme_id)
        steps.append({'tag': 'try_on_resize_preview_restore', 'requested': [620, 420], 'dialog': [int(p.width()), int(p.height())], 'preview_key': p.preview_key(), 'restored_theme': host.w.theme_id, 'settings_theme': str(host.w.settings.value('theme'))})
        p.edit.setText('')
        host.pump(0.06)
        p.resize(240, 232)
        host.pump(0.10)
        assert [p.width(), p.height()] == [240, 232] and p.is_compact(), (p.width(), p.height(), p.is_compact())
        snap = _snapshot(host, p, requested=(240, 232), tag='before_update_handoff')
        _assert_hint_state(snap)
        snap['screenshot'] = _save_png(p, f'after/{lang}_lifecycle_compact_240.png')
        steps.append(snap)
        QTest.mouseClick(p.update_btn, Qt.LeftButton)
        host.pump(0.12)
        assert not p.isVisible() and p.update_requested is True and p.choice is None, (p.isVisible(), p.update_requested, p.choice)
        assert not p._hover_timer.isActive(), 'hover timer active after update handoff'
        pane_ref = p.preview_pane
        p.deleteLater()
        host.pump(0.12)
        _flush_deletes()
        host.pump(0.04)
        assert not shiboken6.isValid(p) and not shiboken6.isValid(pane_ref), 'update handoff left dangling picker/preview'
        p = None
        steps.append({'tag': 'update_handoff_cleanup', 'timer_active': False, 'picker_deleted': True, 'preview_deleted': True})
        p2 = _new_picker(host)
        p2.resize(520, 360)
        host.pump(0.10)
        assert [p2.width(), p2.height()] == [520, 360] and p2.is_compact()
        p2.close()
        host.pump(0.12)
        assert not p2.isVisible() and p2.choice is None and not p2._hover_timer.isActive()
        p2.deleteLater()
        host.pump(0.12)
        _flush_deletes()
        host.pump(0.04)
        assert not shiboken6.isValid(p2), 'closeEvent path left dangling picker'
        p2 = None
        steps.append({'tag': 'close_event_cleanup', 'timer_active': False, 'picker_deleted': True})
        p3 = _new_picker(host)
        p3.edit.setText('indigo')
        host.pump(0.08)
        assert p3.preview_key() == 'indigo'
        assert p3.confirm() is True and p3.choice == 'indigo' and p3.commit_count == 1
        assert not p3._hover_timer.isActive()
        # Confirmation persisted through the window; start a distinct transition to test resize cleanup.
        host.w.theme_transition.apply('celadon', persist=True)
        animating_started = bool(host.w.theme_transition.is_animating())
        assert animating_started, 'reveal did not start'
        host.pump(0.05)
        host.w.resize(900, 600)
        host.pump(0.12)
        assert not host.w.theme_transition.is_animating(), 'reveal still animating after resize'
        assert host.w.theme_transition._overlay is None, 'reveal overlay not cleaned after resize'
        p3.deleteLater()
        host.pump(0.12)
        _flush_deletes()
        host.pump(0.04)
        assert not shiboken6.isValid(p3), 'confirm path left dangling picker'
        p3 = None
        steps.append({'tag': 'reveal_resize_cleanup', 'animating_started': True, 'animating_after_resize': False, 'overlay_none': True, 'timer_active': False})
        return {'scenario': 'lifecycle', 'lang': lang, 'steps': steps, 'cleanup': {'picker_deleted': True, 'preview_deleted': True, 'reveal_finished': True}}
    finally:
        _dispose_picker(p)
        _dispose_picker(p2)
        _dispose_picker(p3)
        host.close()


def _scenario_args(case):
    lang = 'en-US' if case.endswith('_en') else 'zh-CN'
    return lang


def _child_main(case, out_json, rounds=1):
    """ZH: 子进程入口：单用例独占进程，写 JSON 后以 0/1 退出。 EN: Child entry: one case per process, writes JSON and exits 0/1."""
    global APP
    payload = {
        'case': case, 'pid': os.getpid(), 'timestamp': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
        'python': sys.version.split()[0], 'qt': None, 'platform': os.environ.get('QT_QPA_PLATFORM'),
        'passed': False, 'error': '', 'trace': '',
    }
    host = None
    try:
        _child_env()
        QStandardPaths.setTestModeEnabled(True)
        APP = QApplication.instance() or QApplication([])
        APP.setStyle('Fusion')
        payload['qt'] = getattr(__import__('PySide6'), '__version__', '')
        args = {'rounds': int(rounds)}
        if case.startswith('fixed_') and case != 'fixed_':
            lang = _scenario_args(case)
            host = _Host((1366, 768), lang, 'lavender')
            payload.update(_scenario_fixed(host, lang))
        elif case.startswith('dynamic_'):
            lang = _scenario_args(case)
            host = _Host((1366, 768), lang, 'lavender')
            payload.update(_scenario_dynamic(host, lang, args))
        elif case.startswith('bare_picker_'):
            lang = _scenario_args(case)
            payload.update(_scenario_bare_picker(lang, args))
        elif case == 'preview_widths':
            payload.update(_scenario_preview_widths(args))
        elif case.startswith('lifecycle_'):
            lang = _scenario_args(case)
            payload.update(_scenario_lifecycle(lang, args))
        else:
            raise ValueError('unknown case: ' + case)
        payload['passed'] = True
        result = 0
    except Exception as exc:
        payload['error'] = type(exc).__name__ + ': ' + str(exc)
        payload['trace'] = traceback.format_exc()[-6000:]
        result = 1
    finally:
        try:
            if host is not None:
                host.close()
        except Exception:
            pass
        try:
            Path(out_json).parent.mkdir(parents=True, exist_ok=True)
            Path(out_json).write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding='utf-8')
        except Exception:
            pass
    print('CHILD_DONE', case, 'passed=' + str(payload.get('passed')), flush=True)
    return result


def _expected_case(lang, request, compact_min, wide_min):
    return _expected_after_resize(lang, request, compact_min, wide_min)


def _validate_child(case, payload, stderr_text):
    """ZH: 父进程独立校验子进程 JSON 中的真实宽度、最小尺寸与无截断提示。 EN: Parent independently validates real widths, minimum sizes and no-truncated hints in child JSON."""
    errs = []
    if not payload.get('passed'):
        errs.append('child reported failure: ' + str(payload.get('error')))
    steps = payload.get('steps', [])
    if case.startswith('fixed_'):
        if len(steps) != 1:
            errs.append('expected 1 step, got ' + str(len(steps)))
        else:
            s = steps[0]
            if s.get('dialog') != [940, 650]: errs.append('fixed dialog size ' + str(s.get('dialog')))
            if s.get('compact') is not False: errs.append('fixed unexpected compact')
            if s.get('top_hint', {}).get('fits') is not True: errs.append('top hint not fully visible')
            if s.get('wide_layout_minimum') != [769, 432]: errs.append('wide layout minimum ' + str(s.get('wide_layout_minimum')))
            if s.get('minimum_size_hint') != [769, 432]: errs.append('wide minimum size hint ' + str(s.get('minimum_size_hint')))
            if s.get('paint', {}).get('truncated_drawn'): errs.append('truncated drawn: ' + str(s['paint']['truncated_drawn']))
            names = {e['name']: e for e in s.get('paint', {}).get('embedded_texts', [])}
            if names.get('top_embedded_hint', {}).get('drawn') is not False: errs.append('embedded hint should be skipped at 422 width')
            if names.get('badge', {}).get('drawn') is not True: errs.append('badge should be fully drawn')
    elif case.startswith('dynamic_'):
        lang = 'en-US' if case.endswith('_en') else 'zh-CN'
        exp_min = [240, 232] if lang == 'zh-CN' else [325, 232]
        observed_widths = []
        direct = []
        for s in steps:
            if s.get('tag', '').endswith('initial'):
                if s.get('dialog') != [940, 650] or s.get('compact') is not False:
                    errs.append('initial step invalid: ' + str(s.get('dialog')))
                continue
            req = s.get('requested')
            if not req:
                errs.append('resize step missing requested')
                continue
            if s.get('compact_minimum') != exp_min:
                errs.append('compact minimum ' + str(s.get('compact_minimum')) + ' expected ' + str(exp_min))
            if s.get('wide_layout_minimum') != [769, 432]:
                errs.append('wide layout minimum ' + str(s.get('wide_layout_minimum')) + ' expected [769, 432]')
            exp_compact, exp_size = _expected_case(lang, req, s.get('compact_minimum', exp_min), s.get('wide_layout_minimum', [769, 432]))
            expect_hint = exp_min if exp_compact else [769, 432]
            if s.get('minimum_size_hint') != expect_hint:
                errs.append(f'requested {req} minimum size hint {s.get("minimum_size_hint")} expected {expect_hint}')
            if s.get('dialog') != exp_size:
                errs.append(f'requested {req} actual {s.get("dialog")} expected {exp_size}')
            if bool(s.get('compact')) is not bool(exp_compact):
                errs.append(f'requested {req} compact {s.get("compact")} expected {exp_compact}')
            if s.get('minimum_size') != exp_min:
                errs.append('minimum size ' + str(s.get('minimum_size')) + ' expected ' + str(exp_min))
            if s.get('host_window') != [1366, 768]:
                errs.append('host window width/height ' + str(s.get('host_window')))
            if not s.get('top_hint', {}).get('fits'):
                errs.append(f'requested {req} top hint not fully visible')
            if not exp_compact:
                if s.get('paint', {}).get('truncated_drawn'):
                    errs.append(f'requested {req} truncated drawn {s["paint"]["truncated_drawn"]}')
            if s.get('direct_from_wide') and exp_compact:
                direct.append({'requested': req, 'actual': s.get('dialog')})
            observed_widths.append(s.get('dialog', [0, 0])[0])
        for needed_w in (800, 780, 620, 520, 1366, exp_min[0]):
            if needed_w not in observed_widths:
                errs.append('expected observed width ' + str(needed_w) + ' missing from ' + str(sorted(set(observed_widths))))
        if not any(d['actual'][0] == exp_min[0] for d in direct):
            errs.append('no direct wide->minimum boundary step landing on ' + str(exp_min[0]))
        payload['observed_widths'] = sorted(set(observed_widths))
        payload['direct_from_wide'] = direct
    elif case.startswith('bare_picker_'):
        lang = 'en-US' if case.endswith('_en') else 'zh-CN'
        exp_min = [240, 232] if lang == 'zh-CN' else [325, 232]
        observed_widths = []
        direct = []
        try_step = None
        for s in steps:
            tag = s.get('tag', '')
            if tag.endswith('initial'):
                if s.get('dialog') != [940, 650] or s.get('compact') is not False:
                    errs.append('bare initial invalid: ' + str(s.get('dialog')))
                if s.get('compact_minimum') != exp_min or s.get('wide_layout_minimum') != [769, 432]:
                    errs.append('bare initial minimum ' + str(s.get('compact_minimum')) + ' / ' + str(s.get('wide_layout_minimum')))
                if s.get('minimum_size_hint') != [769, 432]:
                    errs.append('bare initial min hint ' + str(s.get('minimum_size_hint')))
                continue
            if tag == 'bare_try_on_restore':
                try_step = s
                if s.get('requested') != [520, 360] or s.get('dialog') != [520, 360]:
                    errs.append('bare try-on resize ' + str(s.get('requested')) + ' -> ' + str(s.get('dialog')))
                if s.get('preview_key') != 'celadon' or s.get('trial_key') is not None or s.get('host_theme_id') != 'lavender':
                    errs.append('bare try-on restore invalid: ' + str(s))
                if s.get('applied_calls') != [['indigo', False], ['lavender', False]]:
                    errs.append('bare try-on calls ' + str(s.get('applied_calls')))
                continue
            req = s.get('requested')
            if not req:
                errs.append('bare resize step missing requested')
                continue
            if s.get('compact_minimum') != exp_min:
                errs.append('bare compact minimum ' + str(s.get('compact_minimum')) + ' expected ' + str(exp_min))
            if s.get('wide_layout_minimum') != [769, 432]:
                errs.append('bare wide layout minimum ' + str(s.get('wide_layout_minimum')))
            exp_compact, exp_size = _expected_case(lang, req, s.get('compact_minimum', exp_min), s.get('wide_layout_minimum', [769, 432]))
            expect_hint = exp_min if exp_compact else [769, 432]
            if s.get('dialog') != exp_size:
                errs.append(f'bare requested {req} actual {s.get("dialog")} expected {exp_size}')
            if bool(s.get('compact')) is not bool(exp_compact):
                errs.append(f'bare requested {req} compact {s.get("compact")} expected {exp_compact}')
            if s.get('minimum_size') != exp_min:
                errs.append('bare minimum size ' + str(s.get('minimum_size')) + ' expected ' + str(exp_min))
            if s.get('minimum_size_hint') != expect_hint:
                errs.append(f'bare requested {req} min hint {s.get("minimum_size_hint")} expected {expect_hint}')
            if s.get('host_window') != [1366, 768]:
                errs.append('bare host window ' + str(s.get('host_window')))
            if not s.get('top_hint', {}).get('fits'):
                errs.append(f'bare requested {req} top hint not fully visible')
            if not exp_compact and s.get('paint', {}).get('truncated_drawn'):
                errs.append(f'bare requested {req} truncated drawn {s["paint"]["truncated_drawn"]}')
            if s.get('direct_from_wide') and exp_compact:
                direct.append({'requested': req, 'actual': s.get('dialog')})
            observed_widths.append(s.get('dialog', [0, 0])[0])
        if try_step is None:
            errs.append('bare try-on restore step missing')
        for needed_w in (800, 780, 620, 520, 1366, exp_min[0]):
            if needed_w not in observed_widths:
                errs.append('bare expected observed width ' + str(needed_w) + ' missing from ' + str(sorted(set(observed_widths))))
        if not any(d['actual'][0] == exp_min[0] for d in direct):
            errs.append('bare no direct wide->minimum step landing on ' + str(exp_min[0]))
        payload['observed_widths'] = sorted(set(observed_widths))
        payload['direct_from_wide'] = direct
    elif case == 'preview_widths':
        if not steps:
            errs.append('preview_widths has no steps')
        widths = sorted({int(s.get('actual_width', 0)) for s in steps})
        payload['observed_pane_widths'] = widths
        for s in steps:
            if s.get('minimum_size') != [200, 230]:
                errs.append('preview minimum ' + str(s.get('minimum_size')))
            if s.get('paint', {}).get('truncated_drawn'):
                errs.append('preview truncated drawn: ' + str(s['paint']['truncated_drawn']))
            if s.get('actual_width') != max(int(s.get('requested_width', 0)), 200):
                errs.append('preview width mismatch: ' + str(s))
            entry = {e['name']: e for e in s.get('paint', {}).get('embedded_texts', [])}.get('top_embedded_hint', {})
            if s.get('requested_width', 0) >= 700 and entry.get('drawn') is not True:
                errs.append('preview hint should be drawn at width ' + str(s.get('requested_width')))
            if s.get('requested_width', 0) <= 422 and entry.get('drawn') is not False:
                errs.append('preview hint should be skipped at width ' + str(s.get('requested_width')))
            if s.get('tooltip') != s.get('accessible_description') or not s.get('tooltip'):
                errs.append('preview accessible hint missing at width ' + str(s.get('requested_width')))
    elif case.startswith('lifecycle_'):
        tags = {s.get('tag') for s in steps}
        for needed in ('hover_timer_compact_resize', 'try_on_resize_preview_restore', 'update_handoff_cleanup', 'close_event_cleanup', 'reveal_resize_cleanup'):
            if needed not in tags:
                errs.append('lifecycle step missing: ' + needed)
        for s in steps:
            if s.get('tag') == 'update_handoff_cleanup' and not s.get('picker_deleted'):
                errs.append('update handoff picker not deleted')
            if s.get('tag') == 'close_event_cleanup' and not s.get('picker_deleted'):
                errs.append('closeEvent picker not deleted')
            if s.get('tag') == 'reveal_resize_cleanup' and not s.get('overlay_none'):
                errs.append('reveal overlay not cleaned')
    else:
        errs.append('unknown case ' + case)
    bad_stderr = []
    for line in str(stderr_text or '').splitlines():
        text = line.strip()
        if not text:
            continue
        if 'This plugin does not support propagateSizeHints()' in text:
            continue
        if 'Facebook' in text or 'CategoryInfo' in text or 'FullyQualifiedErrorId' in text or line.startswith('  ') or line.startswith('所在位置') or line.startswith('+ '):
            continue
        bad_stderr.append(text)
    if bad_stderr:
        errs.append('unexpected stderr: ' + ' | '.join(bad_stderr[:5]))
    return errs


def main(argv=None):
    """ZH: 父进程：按用例各起独立子进程，汇总并校验；任一退出码非0/宽度异常/截断提示即失败。 EN: Parent: run each case in an independent child process, aggregate and validate; any non-zero exit, wrong width or truncated hint fails."""
    args = list(sys.argv[1:] if argv is None else argv)
    if '--child' in args:
        idx = args.index('--child')
        case = args[idx + 1]
        out_json = args[idx + 2]
        rounds = int(args[idx + 3]) if len(args) > idx + 3 else 1
        return _child_main(case, out_json, rounds)
    out = Path(OUT)
    sub_dir = out / 'subprocess'
    after_dir = out / 'after'
    sub_dir.mkdir(parents=True, exist_ok=True)
    after_dir.mkdir(parents=True, exist_ok=True)
    plan = [
        ('fixed_zh', 1, 1), ('fixed_en', 1, 1),
        ('bare_picker_zh', 1, 2), ('bare_picker_en', 1, 2),
        ('dynamic_zh', 2, 2), ('dynamic_en', 2, 2),
        ('preview_widths', 1, 1), ('lifecycle_zh', 1, 1),
    ]
    env = dict(os.environ)
    env.update({'QT_QPA_PLATFORM': 'offscreen', 'QT_QPA_FONTDIR': r'C:\Windows\Fonts', 'PYTHONIOENCODING': 'utf-8'})
    result = {
        'suite': 'rework01-themes', 'timestamp': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
        'python': sys.version.split()[0], 'platform': env['QT_QPA_PLATFORM'],
        'source': str(SRC), 'cases': [], 'summary': {},
    }
    total = 0
    nonzero = 0
    failures = []
    for case, repeats, rounds in plan:
        for i in range(repeats):
            total += 1
            out_json = sub_dir / f'rework01_{case}_run{i}.json'
            cmd = [sys.executable, '-B', '-X', 'utf8', str(Path(__file__).resolve()), '--child', case, str(out_json), str(rounds)]
            t0 = time.time()
            proc = subprocess.run(cmd, cwd=str(SRC), env=env, capture_output=True, text=True, encoding='utf-8', errors='replace')
            rc = proc.returncode
            unsigned = rc & 0xFFFFFFFF
            if rc != 0:
                nonzero += 1
            payload = {}
            if out_json.exists():
                try:
                    payload = json.loads(out_json.read_text(encoding='utf-8'))
                except Exception as exc:
                    payload = {'passed': False, 'error': 'bad child json: ' + str(exc)}
            else:
                payload = {'passed': False, 'error': 'child json missing'}
            if isinstance(payload, dict):
                payload['exit_code'] = rc
                payload['exit_code_hex'] = f'0x{unsigned:08X}'
                payload['parent_verdict'] = 'pending'
                try:
                    out_json.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding='utf-8')
                except Exception:
                    pass
            errs = _validate_child(case, payload, proc.stderr)
            if isinstance(payload, dict):
                payload['parent_verdict'] = 'passed' if not errs and rc == 0 else 'failed'
                payload['parent_errors'] = errs
                try:
                    out_json.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding='utf-8')
                except Exception:
                    pass
            if rc != 0:
                errs.insert(0, f'exit code {rc} (0x{unsigned:08X})')
            record = {
                'case': case, 'run': i, 'rounds': rounds, 'exit_code': rc, 'exit_hex': f'0x{unsigned:08X}',
                'seconds': round(time.time() - t0, 2), 'json': str(out_json.relative_to(out)).replace('\\', '/'),
                'stdout_tail': proc.stdout.strip().splitlines()[-4:],
                'stderr_lines': [ln for ln in proc.stderr.splitlines() if ln.strip()][-8:],
                'child_passed': bool(payload.get('passed')), 'errors': errs,
                'observed_widths': payload.get('observed_widths'), 'observed_pane_widths': payload.get('observed_pane_widths'),
                'direct_from_wide': payload.get('direct_from_wide'),
            }
            result['cases'].append(record)
            if errs:
                failures.append({'case': case, 'run': i, 'errors': errs})
            print(case, i, 'exit', rc, f'0x{unsigned:08X}', 'errors', errs[:2], flush=True)
    result['summary'] = {
        'total_child_processes': total, 'nonzero_exit': nonzero, 'failures': failures,
        'passed': bool(total and nonzero == 0 and not failures),
        'expected_widths': {
            'zh-CN': {'compact_min': [240, 232], 'wide_initial': [940, 650], 'observed_requests': [1366, 800, 780, 620, 520, 300, 240] },
            'en-US': {'compact_min': [325, 232], 'wide_initial': [940, 650], 'observed_requests': [1366, 800, 780, 620, 520, 300, 240] },
        },
        'notes': [
            'Offscreen Qt (QT_QPA_PLATFORM=offscreen); native desktop/real display still requires candidate-machine verification.',
            'Integration cases use the real MainWindow host; bare_picker cases use a lightweight themed host without MainWindow to isolate ThemePicker layout/timers/exit from MainWindow/QProxyStyle teardown issues.',
            'Lead-confirmed root cause of the earlier MainWindow exit 0xC0000005 was an unparented _OverflowMenuBarStyle in mainwindow.py (fixed by parenting it to menu_bar); this theme patch does not modify mainwindow.py.',
            'The offscreen QPA emits "This plugin does not support propagateSizeHints()" on window size propagation; it is platform noise, not an app warning, and no other stderr is allowed.',
            'Child processes assert exit code 0 via the parent; the parent records every exit code and rejects any non-zero value.',
        ],
    }
    (out / 'rework01_themes_result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps({'passed': result['summary']['passed'], 'total': total, 'nonzero': nonzero, 'failures': failures}, ensure_ascii=False), flush=True)
    return 0 if result['summary']['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())