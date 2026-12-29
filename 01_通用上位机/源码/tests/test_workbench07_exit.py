"""ZH: 工作台07 · 退出四选一、崩溃草稿非打断恢复与正式记录另存为的主窗口集成测试。
EN: Workbench 07 · main-window integration for the four-way exit choice, non-intrusive crash-draft recovery and Save-as for formal records.
"""
from __future__ import annotations
import hashlib, json, os, sys, tempfile, time, traceback
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
OUT = ROOT / "08_验证" / "待复验" / "工作台交互与传感器库01" / "07_记录与保存"
SHOTS = OUT / "screenshots"
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(HERE))

from PySide6.QtCore import QSettings, QTimer, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from arrayreader import recorder as REC
from arrayreader import recording_store as RS
from arrayreader.engine import Engine
from arrayreader.i18n import tr
from arrayreader.ui import mainwindow as UI
from arrayreader.ui.recording_save import ExitDraftsDialog, SaveAsRecordDialog, SaveRecordingPanel, HistoryImportDialog
from arrayreader.ui import workbench_actions as WB

APP = QApplication.instance() or QApplication([])
RES = {}


def pump(sec=0.06):
    end = time.perf_counter() + float(sec)
    while time.perf_counter() < end:
        APP.processEvents()
        time.sleep(0.003)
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
        time.sleep(0.005)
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
        return detail
    except Exception as exc:
        RES[name] = {"passed": False, "seconds": round(time.perf_counter() - t0, 3),
                     "error": type(exc).__name__ + ": " + str(exc),
                     "trace": traceback.format_exc()[-6000:]}
        print("FAIL", name, RES[name]["error"], flush=True)
        return None


def tree_snapshot(root):
    out = {}
    for p in sorted(Path(root).rglob("*")):
        if p.is_file():
            out[str(p.relative_to(root))] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def formal_dirs(parent):
    if not Path(parent).exists():
        return []
    return [p for p in Path(parent).iterdir() if p.is_dir()]


class Case:
    def __init__(self, name, *, workspace, index, settings_path=None, size=(1280, 800)):
        self.td = None
        if settings_path is None:
            self.td = tempfile.TemporaryDirectory(prefix="wb07_exit_" + name + "_")
            settings_path = str(Path(self.td.name) / "settings.ini")
        self.settings_path = settings_path
        self.qs = QSettings(settings_path, QSettings.IniFormat)
        self.qs.setValue("theme", "lavender")
        self.qs.setValue("ui/language", "zh-CN")
        self.qs.sync()
        self.e = Engine()
        self.store = RS.RecordingStore(workspace_root=workspace, recent_index_path=index)
        self.w = UI.MainWindow(self.qs, engine=self.e, software_service=None, auto_update_check=False,
                               poll_update_close=False, recording_store=self.store)
        self.w.resize(*size)
        self.w.show()
        pump(0.25)

    def close(self, *, close_store=True):
        try:
            for p in list(getattr(self.w, "_save_panels", {}).values()):
                try:
                    p._closed_done = True
                    p.close()
                    p.deleteLater()
                except Exception:
                    pass
            for b in list(self.e.boards.values()):
                try:
                    if getattr(b, "recorder", None) is not None:
                        self.w._finalize_active_recording(b.key, show_panel=False)
                except Exception:
                    pass
            self.w._closed = True
            self.w.timer.stop()
            self.w.hide()
            self.e.shutdown()
        except Exception:
            pass
        try:
            self.w._close_recording_handle()
        except Exception:
            pass
        if close_store:
            try:
                self.store.close()
            except Exception:
                pass
        try:
            self.w.deleteLater()
            pump(0.06)
        except Exception:
            pass
        if self.td is not None:
            try:
                self.td.cleanup()
            except Exception:
                pass


def add_sim(c):
    before = set(c.e.boards)
    c.w._add_sim_preset("l1_usb1")
    assert wait_for(lambda: any(k not in before and c.e.boards[k].info is not None for k in c.e.boards), 6.0)
    key = next(k for k in c.e.boards if k not in before)
    b = c.e.boards[key]
    c.w._select_board(key)
    c.w._set_page(UI.PAGE_HEAT)
    c.w.refresh()
    pump(0.15)
    return b


def start_capture(c, b):
    w = c.w
    w._select_board(b.key)
    w._set_page(UI.PAGE_HEAT)
    w.refresh()
    pump(0.12)
    assert w.hm_sim_start_btn.isVisible() and w.hm_sim_start_btn.isEnabled()
    QTest.mouseClick(w.hm_sim_start_btn, Qt.LeftButton)
    assert wait_for(lambda: b.state == "capturing" and b.latest_codes is not None, 6.0), (b.state, b.last_error)


def wait_panel(w, timeout=6.0):
    def ok():
        return any(p.isVisible() for p in list(w._save_panels.values()))
    assert wait_for(ok, timeout), list(w._save_panels)
    return next(p for p in w._save_panels.values() if p.isVisible())


def ready_draft(c, b, seconds=0.4):
    w = c.w
    w._toggle_record()
    pump(0.12)
    assert b.recorder is not None
    pump(seconds)
    w._toggle_record()
    p = wait_panel(w)
    return p


def latest_ready_id(store):
    ds = [d for d in store.scan_drafts(include_saved=False) if d.state == RS.STATE_READY]
    assert ds, "no ready draft"
    return ds[0].draft_id


def case_exit_dialog_contract():
    d1 = RS.DraftInfo(draft_id="d1", state=RS.STATE_READY, source="sim", label="L1 V1-mini #1234", frames=12, data_bytes=2048)
    d2 = RS.DraftInfo(draft_id="d2", state=RS.STATE_INTERRUPTED, incomplete=True, source="real", label="L1 V1-mini #5678", frames=4, data_bytes=512)
    a1 = RS.DraftInfo(draft_id="a1", state=RS.STATE_RECORDING, source="sim", label="SIM-32 #ABCD", frames=3, data_bytes=128)
    dlg = ExitDraftsDialog(None, [d1, d2], [a1])
    try:
        dlg.show()
        pump(0.12)
        assert tr("ui.rec.exit.title") in dlg.windowTitle()
        txt = dlg.items_label.text()
        assert "d1" in txt or "L1 V1-mini #1234" in txt, txt
        assert tr("ui.rec.exit.state_interrupted") in txt and tr("ui.rec.exit.state_ready") in txt, txt
        assert dlg.active_note.isVisible() and "SIM-32 #ABCD" in dlg.active_note.text(), dlg.active_note.text()
        assert dlg.save_btn.isDefault()
        assert dlg.discard_btn.autoDefault() is False and dlg.discard_btn.isDefault() is False
        assert not dlg.discard_btn.isEnabled(), "discard must require explicit acknowledgement"
        dlg.discard_ack.setChecked(True)
        pump(0.06)
        assert dlg.discard_btn.isEnabled()
        QTest.mouseClick(dlg.keep_btn, Qt.LeftButton)
        pump(0.08)
        assert dlg.action == "keep" and dlg.result() == dlg.DialogCode.Accepted
    finally:
        dlg.deleteLater()
        pump(0.05)
    # cancel via Esc stays cancel; discard path through ack; save path
    for key, btn_name in (("save", "save_btn"), ("discard", "discard_btn"), ("keep", "keep_btn"), ("cancel", "cancel_btn")):
        d = ExitDraftsDialog(None, [d1], [])
        try:
            d.show()
            pump(0.06)
            if key == "discard":
                assert not d.discard_btn.isEnabled()
                d.discard_ack.setChecked(True)
                pump(0.04)
            QTest.mouseClick(getattr(d, btn_name), Qt.LeftButton)
            pump(0.05)
            assert d.action == key, (key, d.action)
        finally:
            d.deleteLater()
            pump(0.04)
    return {"buttons": ["save", "keep", "discard_ack", "cancel"], "discard_requires_ack": True,
            "active_note": True, "default_is_save": True}


def case_exit_cancel_keeps_capture_and_recording():
    root = tempfile.TemporaryDirectory(prefix="wb07_exit_cancel_")
    try:
        ws = str(Path(root.name) / "ws")
        idx = str(Path(root.name) / "recent.json")
        c = Case("cancel", workspace=ws, index=idx)
        try:
            w = c.w
            b = add_sim(c)
            start_capture(c, b)
            w._toggle_record()
            pump(0.15)
            assert b.recorder is not None
            sess = b.session
            seen = {}
            def fake_ask(pending, active):
                seen["pending"] = len(pending)
                seen["active"] = len(active)
                return "cancel"
            w._ask_exit_drafts = fake_ask
            w.close()
            pump(0.15)
            assert not w._closed, "_closed must stay false after cancel exit"
            assert b.recorder is not None and b.recorder.n >= 0, "cancel exit must not end recording"
            assert b.state == "capturing" and b.session is sess and sess.active, (b.state, b.session is sess)
            assert seen == {"pending": 0, "active": 1}, seen
            assert w.isVisible()
            # recording continues after cancelled exit
            n0 = b.recorder.n
            pump(0.3)
            assert b.recorder.n > n0
            # stop and dismiss save panel; then leave without prompting
            w._toggle_record()
            p = wait_panel(w)
            QTest.mouseClick(p.later_btn, Qt.LeftButton)
            pump(0.15)
            assert w.recording_store.scan_drafts(include_saved=False)[0].state == RS.STATE_READY
        finally:
            c.close()
        return {"cancel_keeps_capture": True, "cancel_keeps_recording": True, "seen": seen}
    finally:
        root.cleanup()


def case_exit_keep_then_restart_then_discard():
    root = tempfile.TemporaryDirectory(prefix="wb07_exit_keep_")
    try:
        ws, idx = str(Path(root.name) / "ws"), str(Path(root.name) / "recent.json")
        saved = Path(root.name) / "formal"
        saved.mkdir()
        settings_path = str(Path(root.name) / "settings.ini")
        c = Case("keep", workspace=ws, index=idx, settings_path=settings_path)
        draft_id = None
        try:
            w = c.w
            b = add_sim(c)
            start_capture(c, b)
            p = ready_draft(c, b)
            draft_id = p.draft_id
            QTest.mouseClick(p.later_btn, Qt.LeftButton)
            pump(0.15)
            w._ask_exit_drafts = lambda pending, active: "keep"
            w.close()
            pump(0.15)
            assert w._closed
            assert formal_dirs(saved) == []
            assert c.store.read_recent_index().entries == []
            assert c.store.load_draft(draft_id).state == RS.STATE_READY
        finally:
            c.close()
        # Restart with the same workspace/settings: pending draft is still listed; no formal/recent appeared.
        c2 = Case("keep2", workspace=ws, index=idx, settings_path=settings_path)
        try:
            w2 = c2.w
            p2, a2 = w2._exit_draft_summary()
            assert len(p2) == 1 and p2[0].draft_id == draft_id, (p2, a2)
            assert formal_dirs(saved) == [] and c2.store.read_recent_index().entries == []
            w2._set_page(UI.PAGE_REC)
            w2.refresh()
            pump(0.15)
            texts = [w2.rec_list.item(i).text() for i in range(w2.rec_list.count())]
            assert any("未保存" in t for t in texts), texts
            # explicit discard-and-exit removes only this own draft
            w2._ask_exit_drafts = lambda pending, active: "discard"
            w2.close()
            pump(0.15)
            assert w2._closed
            assert c2.store.scan_drafts(include_saved=False, include_empty=True) == []
            assert formal_dirs(saved) == [] and c2.store.read_recent_index().entries == []
        finally:
            c2.close()
        return {"draft_id": draft_id, "keep_finalized_ready": True, "restart_lists_pending": True, "discard_clean": True}
    finally:
        root.cleanup()


def case_exit_save_and_exit_modal_panel():
    root = tempfile.TemporaryDirectory(prefix="wb07_exit_save_")
    try:
        ws, idx = str(Path(root.name) / "ws"), str(Path(root.name) / "recent.json")
        saved = Path(root.name) / "formal"
        saved.mkdir()
        c = Case("save", workspace=ws, index=idx)
        try:
            w = c.w
            b = add_sim(c)
            start_capture(c, b)
            p = ready_draft(c, b, 0.45)
            did = p.draft_id
            QTest.mouseClick(p.later_btn, Qt.LeftButton)
            pump(0.15)
            w.settings.setValue("record/save_parent", str(saved))
            w.settings.setValue("record/remember_parent", "1")
            w.settings.sync()
            w._ask_exit_drafts = lambda pending, active: "save"
            clicks = {"n": 0}
            def auto_click():
                modal = APP.activeModalWidget()
                if isinstance(modal, SaveRecordingPanel) and modal.isVisible() and modal.save_btn.isEnabled():
                    clicks["n"] += 1
                    QTest.mouseClick(modal.save_btn, Qt.LeftButton)
            timer = QTimer(APP)
            timer.timeout.connect(auto_click)
            timer.start(40)
            try:
                w.close()
                pump(0.25)
            finally:
                timer.stop()
                timer.deleteLater()
            assert w._closed, "save-and-exit did not complete"
            assert clicks["n"] >= 1, "save panel was never clicked"
            d = c.store.load_draft(did)
            assert d.state == RS.STATE_SAVED and Path(d.saved_path).is_dir(), (d.state, d.saved_path)
            dirs = formal_dirs(saved)
            assert len(dirs) == 1, dirs
            rec = REC.Recording(dirs[0])
            assert rec.n > 0
            entries = c.store.read_recent_index().entries
            assert len(entries) == 1 and Path(entries[0]["path"]) == dirs[0], entries
        finally:
            c.close()
        return {"clicks": clicks, "formal": 1, "recent": 1, "explicit_save_only": True}
    finally:
        root.cleanup()


def case_crash_recovery_nonintrusive():
    root = tempfile.TemporaryDirectory(prefix="wb07_crash_")
    try:
        ws, idx = str(Path(root.name) / "ws"), str(Path(root.name) / "recent.json")
        saved = Path(root.name) / "formal"
        saved.mkdir()
        settings_path = str(Path(root.name) / "settings.ini")
        c = Case("crash", workspace=ws, index=idx, settings_path=settings_path)
        draft_id = None
        frames = 0
        try:
            w = c.w
            b = add_sim(c)
            start_capture(c, b)
            w._toggle_record()
            pump(0.12)
            assert b.recorder is not None
            pump(0.5)
            draft_id = next(did for did in w._active_recording_drafts)
            # Simulate a process crash: writer thread/files end without manifest completion; lease dropped.
            wr = b.recorder
            frames = int(getattr(wr, "n", 0) or 0)
            wr.closed = True
            try:
                wr._q.put(None)
            except Exception:
                pass
            try:
                wr._thread.join(timeout=10)
            except Exception:
                pass
            for fh in (getattr(wr, "_frames", None), getattr(wr, "_index", None), getattr(wr, "_temps", None)):
                try:
                    fh.flush()
                    fh.close()
                except Exception:
                    pass
            b.recorder = None
            w._closed = True
            w.timer.stop()
            w.hide()
            c.e.shutdown()
            c.store.close()
            w.deleteLater()
            pump(0.1)
            assert frames > 0
            assert not (Path(saved) / "formal").exists()
        finally:
            try:
                c.w.hide()
            except Exception:
                pass
            c.td.cleanup() if c.td is not None else None
        # Restart: startup recovery is non-intrusive, recovers only the dead draft and adds no formal/recent.
        c2 = Case("crash2", workspace=ws, index=idx, settings_path=settings_path)
        try:
            w2 = c2.w
            assert wait_for(lambda: bool(c2.store.scan_drafts(include_saved=False, include_empty=False)), 5.0)
            pump(0.6)
            res = getattr(w2, "_startup_recovery", None)
            assert res is not None and res.ok, getattr(res, "message", None)
            assert len(res.recovered) == 1, res.to_dict()
            rec = res.recovered[0]
            assert rec.ok and rec.original_preserved and rec.frames == frames, (rec.ok, rec.original_preserved, rec.frames, frames)
            assert rec.recovered_draft_id
            rinfo = c2.store.load_draft(rec.recovered_draft_id)
            assert rinfo.state == RS.STATE_INTERRUPTED and rinfo.incomplete is True, (rinfo.state, rinfo.incomplete)
            assert formal_dirs(saved) == []
            assert c2.store.read_recent_index().entries == []
            assert tr("ui.rec.crash.recovered", _0=1) in w2.rec_msg.text() or "恢复" in w2.rec_msg.text() or "Recovered" in w2.rec_msg.text(), w2.rec_msg.text()
            pids = [d.draft_id for d in w2._pending_draft_infos()]
            assert rec.recovered_draft_id in pids, pids
            w2._set_page(UI.PAGE_REC)
            w2.refresh()
            pump(0.2)
            texts = [w2.rec_list.item(i).text() for i in range(w2.rec_list.count())]
            assert any("待恢复" in t or "中断" in t or "不可" in t for t in texts), texts
            return {"recovered_frames": rec.frames, "frames_before": frames, "recovered_id": rec.recovered_draft_id,
                    "original_preserved": True, "interrupted": True, "formal": 0, "recent": 0, "non_intrusive": True}
        finally:
            c2.close()
    finally:
        root.cleanup()


def case_save_as_formal_record():
    root = tempfile.TemporaryDirectory(prefix="wb07_saveas_")
    try:
        ws, idx = str(Path(root.name) / "ws"), str(Path(root.name) / "recent.json")
        parent = Path(root.name) / "formal"
        parent.mkdir()
        copy_parent = Path(root.name) / "copies"
        copy_parent.mkdir()
        settings_path = str(Path(root.name) / "settings.ini")
        c = Case("saveas", workspace=ws, index=idx, settings_path=settings_path)
        try:
            w = c.w
            b = add_sim(c)
            start_capture(c, b)
            p = ready_draft(c, b, 0.4)
            did = p.draft_id
            QTest.mouseClick(p.later_btn, Qt.LeftButton)
            pump(0.12)
            res = c.store.save_draft(did, parent, "源记录")
            assert res.ok, res.message
            src = Path(res.target_path)
            src_before = tree_snapshot(src)
            assert w._load_recording(str(src))
            pump(0.2)
            assert w._can_save_as_record() and Path(w._resolve_save_as_source()) == src
            dlg = SaveAsRecordDialog(w, c.store, str(src))
            try:
                dlg.show()
                pump(0.12)
                dlg.parent_edit.setText(str(copy_parent))
                dlg.name_edit.setText("另存副本")
                pump(0.1)
                assert dlg.save_btn.isEnabled(), dlg.status.text()
                QTest.mouseClick(dlg.save_btn, Qt.LeftButton)
                pump(0.4)
                rr = dlg.result
                assert rr is not None and (rr.ok or rr.saved), (getattr(rr, "status", None), getattr(rr, "message", None))
                dst = Path(rr.target_path)
                assert dst.is_dir() and dst != src and dst.parent == copy_parent
                assert (dst / "manifest.json").is_file() and REC.Recording(dst).n > 0
                assert tree_snapshot(src) == src_before, "save-as must not alter the source record"
                entries = c.store.read_recent_index().entries
                assert len(entries) == 2 and {Path(e["path"]) for e in entries} == {src, dst}, entries
                assert any(e.get("origin") == "save_as" for e in entries), entries
                # recorded copy opens as a valid independent record
                assert w._load_recording(str(dst))
                pump(0.15)
                assert w.recording is not None and Path(w.recording.path) == dst
                assert w.recording.n > 0
            finally:
                dlg.deleteLater()
                pump(0.06)
            return {"source": str(src), "copy": str(dst), "source_unchanged": True, "recent": 2, "origin_save_as": True}
        finally:
            c.close()
    finally:
        root.cleanup()



def case_save_panel_async_busy_guard():
    root = tempfile.TemporaryDirectory(prefix="wb07_async_")
    try:
        ws, idx = str(Path(root.name) / "ws"), str(Path(root.name) / "recent.json")
        saved = Path(root.name) / "saved"
        saved.mkdir()
        c = Case("async", workspace=ws, index=idx)
        try:
            w = c.w
            b = add_sim(c)
            start_capture(c, b)
            p = ready_draft(c, b, 0.35)
            original = c.store.save_draft
            calls = {"n": 0}
            def slow(*a, **k):
                calls["n"] += 1
                time.sleep(0.55)
                return original(*a, **k)
            c.store.save_draft = slow
            p.parent_edit.setText(str(saved))
            p.name_edit.setText("异步保存")
            pump(0.08)
            QTest.mouseClick(p.save_btn, Qt.LeftButton)
            assert p._saving and not p.save_btn.isEnabled(), (p._saving, p.save_btn.isEnabled())
            assert not p.later_btn.isEnabled() and not p.discard_btn.isEnabled() and not p.name_edit.isEnabled()
            p.reject()
            pump(0.05)
            assert p.isVisible() and p._saving, "close/reject must be refused while saving"
            assert tr("ui.rec.save.busy_close") in p.status.text(), p.status.text()
            t0 = time.monotonic()
            pump(0.15)
            assert time.monotonic() - t0 < 0.45, "UI event loop was blocked by save"
            assert p.result is None, "save must not complete synchronously"
            assert wait_for(lambda: p.result is not None or not p.isVisible(), 10.0), "async save did not finish"
            res = getattr(p, "result", None)
            assert calls["n"] == 1 and res is not None and res.ok and res.saved, (calls, getattr(res, "status", None))
            assert res.target_path and Path(res.target_path).is_dir()
            pump(0.12)
            return {"async": True, "busy_close_refused": True, "saved": True, "call_count": calls["n"]}
        finally:
            c.close()
    finally:
        root.cleanup()


def case_history_import_async_scan_and_explicit_import():
    root = tempfile.TemporaryDirectory(prefix="wb07_history_")
    try:
        ws, idx = str(Path(root.name) / "ws"), str(Path(root.name) / "recent.json")
        legacy = Path(root.name) / "legacy"
        legacy.mkdir()
        import test_workbench07_recording_store as S07
        store = RS.RecordingStore(workspace_root=ws, recent_index_path=idx)
        try:
            ctx = S07.context()
            dirs = []
            for i in range(2):
                d = store.begin_draft(board=ctx["board"], session=ctx["session"])
                wr = REC.RecordingWriter(d.directory, ctx)
                store.bind_writer(d.draft_id, wr)
                S07.write_frames(wr, 4, offset=i * 10, data_len=int(ctx["info_by_role"]["1"]["data_len"]))
                wr.close("legacy-test")
                fr = store.finalize_draft(d.draft_id, writer=wr)
                assert fr.state == RS.STATE_READY, fr.state
                sr = store.save_draft(d.draft_id, legacy, f"历史记录_{i + 1}")
                assert sr.ok, sr.message
                dirs.append(Path(sr.target_path))
            store.clear_recent()
            assert store.read_recent_index().entries == []
            before = {str(d): tree_snapshot(d) for d in dirs}
            dlg = HistoryImportDialog(None, store, str(legacy))
            try:
                dlg.show()
                pump(0.1)
                assert wait_for(lambda: len(getattr(dlg, "_candidates", [])) == 2 and dlg.go_btn.isEnabled(), 6.0), (len(getattr(dlg, "_candidates", [])), dlg.status.text())
                assert dlg.list.count() == 2 and dlg.go_btn.isEnabled(), (dlg.list.count(), dlg.status.text())
                assert all(dlg.list.item(i).checkState() == Qt.Unchecked for i in range(2)), "no legacy record may be pre-checked"
                QTest.mouseClick(dlg.go_btn, Qt.LeftButton)
                pump(0.1)
                assert store.read_recent_index().entries == [] and dlg.result is None, "empty selection must import nothing"
                dlg.list.item(1).setCheckState(Qt.Checked)
                QTest.mouseClick(dlg.go_btn, Qt.LeftButton)
                pump(0.25)
                res = dlg.result
                assert res is not None and res.ok and len(res.imported) == 1, getattr(res, "to_dict", lambda: None)()
                entries = store.read_recent_index().entries
                assert len(entries) == 1 and Path(entries[0]["path"]) == dirs[1], entries
                assert entries[0].get("origin") == "imported", entries[0]
                assert all(tree_snapshot(d) == before[str(d)] for d in dirs), "legacy records must stay untouched"
            finally:
                dlg.deleteLater()
                pump(0.05)
            return {"scan_async": True, "candidates": 2, "imported": 1, "prechecked": 0, "legacy_untouched": True}
        finally:
            store.close()
    finally:
        root.cleanup()


def main():
    SHOTS.mkdir(parents=True, exist_ok=True)
    tests = [
        ("exit_dialog_contract", case_exit_dialog_contract),
        ("exit_cancel_keeps_capture_and_recording", case_exit_cancel_keeps_capture_and_recording),
        ("exit_keep_then_restart_then_discard", case_exit_keep_then_restart_then_discard),
        ("exit_save_and_exit_modal_panel", case_exit_save_and_exit_modal_panel),
        ("crash_recovery_nonintrusive", case_crash_recovery_nonintrusive),
        ("save_as_formal_record", case_save_as_formal_record),
        ("save_panel_async_busy_guard", case_save_panel_async_busy_guard),
        ("history_import_async_scan_and_explicit_import", case_history_import_async_scan_and_explicit_import),
    ]
    for name, fn in tests:
        note(name, fn)
    ok = all(v["passed"] for v in RES.values())
    out = {"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES), "results": RES}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "exit_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"],
                      "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
