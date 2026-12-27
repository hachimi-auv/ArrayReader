"""ZH: 双语切换在回放、固件页、断联、未保存输入、选区与重启场景的状态保留。
EN: State retention across language switch in replay, firmware, disconnect, unsaved input, selection, restart.
"""
from __future__ import annotations
import json, os, sys, time, traceback, tempfile
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
OUT = ROOT / "08_验证" / "待复验" / "双语03" / "host"
sys.path.insert(0, str(SRC))
from arrayreader import engine as E, simulator as S, protocol as P, recorder as R, i18n
from arrayreader.ui import mainwindow as UI
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QSettings, QTemporaryDir, QUrl

app = QApplication.instance() or QApplication([])
app.setStyle("Fusion")
res = {}


def note(k, passed, **kw):
    res[k] = {"passed": bool(passed), **kw}
    print(k, json.dumps(res[k], ensure_ascii=False)[:1000], flush=True)


def pump(sec):
    end = time.time() + sec
    while time.time() < end: app.processEvents(); time.sleep(.003)


def wait(e, cond, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        e.tick(); app.processEvents()
        if cond(): return True
        time.sleep(.001)
    return bool(cond())


def main():
    td = QTemporaryDir(); settings = QSettings(td.path() + "/s.ini", QSettings.IniFormat)
    e = E.Engine(); w = UI.MainWindow(settings, engine=e); w.resize(1366, 768); w.show()
    e.stop(); e.start = lambda: None
    e.add_simulator(S.make_l1(uid=bytes([93])*12, roles=(1,), temp_value=3420))
    assert wait(e, lambda: len(e.boards) == 1 and list(e.boards.values())[0].info)
    b = next(iter(e.boards.values()))
    w._select_board(b.key); w._set_page(UI.PAGE_HEAT)
    e.start_capture(b.key, 2, False, 10000); wait(e, lambda: b.state == "capturing", 3)
    wait(e, lambda: b.session.frames > 20, 3)
    recdir = Path(td.path()) / "recreplay"
    assert e.start_recording(b.key, recdir)[0]
    wait(e, lambda: b.recorder is not None and b.recorder.n > 3, 2)
    e.stop_recording(b.key); e.stop_capture(b.key); wait(e, lambda: b.state == "idle", 3)
    rec = R.Recording(recdir); nrec = rec.n
    w._load_recording(recdir); pump(.2)
    w._set_replay_index(min(3, nrec-1), from_slider=True); w._replay_speed = 2.0
    old_index = w.replay_index; old_t = w.replay_t
    w._set_page(UI.PAGE_HEAT); pump(.1)
    ok = w.set_language("en-US"); pump(.2)
    note("replay_state_kept", ok and w.recording is not None and w.replay_index == old_index and abs(w.replay_t-old_t) < 1e-9 and w._replay_speed == 2.0,
         before_index=old_index, after_index=w.replay_index, before_t=old_t, after_t=w.replay_t)

    # firmware page inputs + page | ZH: 固件页输入与当前页。
    w._exit_replay(); pump(.1)
    w._set_page(UI.PAGE_FW); pump(.15)
    w.fw_source.setText("https://example.invalid/my-custom-source.json")
    w.fw_online.setChecked(True); pump(.1)
    src_before = w.fw_source.text(); chk_before = w.fw_online.isChecked()
    cat_before = w.fw.catalog
    w.set_language("zh-CN"); pump(.2)
    note("firmware_page_unsaved_input_kept", w.page == UI.PAGE_FW and w.fw_source.text() == src_before and w.fw_online.isChecked() == chk_before and w.fw.catalog is cat_before,
         page=w.page, source=w.fw_source.text(), checked=w.fw_online.isChecked())

    # raw user input and selection | ZH: 用户原始输入与选点。
    w.help_search.setText("abc"); w._set_page(UI.PAGE_HELP); pump(.1)
    w.help_search.setText("abc"); w.set_language("en-US"); pump(.2)
    note("unsaved_search_text_kept", w.help_search.text() == "abc", text=w.help_search.text())
    w._set_page(UI.PAGE_HEAT); pump(.1)
    # produce live data for selection | ZH: 生成实时数据用于选点。
    w.set_language("zh-CN"); w._exit_replay(); pump(.05)
    e.start_capture(b.key, 2, False, 10000); wait(e, lambda: b.state=="capturing" and b.latest_codes is not None, 3)
    pump(.2); w.heat.select(2, 5, emit=False); pc = (w.heat.sel_r, w.heat.sel_c)
    w.set_language("en-US"); pump(.2)
    note("live_selection_kept", (w.heat.sel_r, w.heat.sel_c) == pc and pc == (2,5),
         before=pc, after=(w.heat.sel_r,w.heat.sel_c))
    e.stop_capture(b.key); wait(e, lambda: b.state=="idle", 3)

    # disconnect then switch | ZH: 断联后切换。
    e.disconnect_board(b.key); pump(.15)
    st = b.state; cnt = len(e.boards)
    w.set_language("zh-CN"); pump(.15)
    note("disconnect_state_kept_and_ui_responsive", b.state == st and len(e.boards) == cnt and w.page == UI.PAGE_HEAT,
         state=st, after=b.state, page=w.page)

    # second window restart uses saved ui/language | ZH: 第二窗口重启读取已保存的 ui/language。
    w.set_language("en-US"); pump(.1); w._closed=True; w.timer.stop(); w.hide(); e.shutdown()
    w2 = UI.MainWindow(settings); w2.resize(1366, 768); w2.show(); pump(.2)
    note("restart_keeps_saved_language", i18n.current_language() == "en-US" and w2.page_title.text().strip().lower() == "start",
         language=i18n.current_language(), page_title=w2.page_title.text())
    w2._closed=True; w2.timer.stop(); w2.hide(); w2.engine.shutdown()
    (OUT/"bilingual_state_result.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k:v.get("passed") for k,v in res.items()}, ensure_ascii=False))
    return 0 if all(v.get("passed") for v in res.values()) else 1


if __name__ == "__main__":
    try: raise SystemExit(main())
    except Exception:
        traceback.print_exc(); raise SystemExit(1)
