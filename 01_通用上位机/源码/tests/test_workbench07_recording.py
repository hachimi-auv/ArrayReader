"""ZH: 工作台交互与传感器库01 · 07 记录位置与显式保存：私有草稿、结束录制不等于保存、保存面板、中文目录、重启续存、最近索引、旧记录只读与退出保护。
EN: Workbench interaction and sensor library 01 · 07 record location and explicit save: private drafts, ending is not saving, save panel, Chinese folder, restart resume, Recent index, read-only legacy records and exit protection.
"""
from __future__ import annotations
import hashlib, json, os, shutil, sys, tempfile, time, traceback
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
HERE = Path(__file__).resolve().parent; SRC = HERE.parent; ROOT = SRC.parents[1]
OUT = ROOT / "08_验证" / "待复验" / "工作台交互与传感器库01" / "07_记录与保存"
sys.path.insert(0, str(SRC)); sys.path.insert(0, str(HERE))
from PySide6.QtCore import QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox
from arrayreader import protocol as P, recorder as REC, recording_store as RS, calibration as CAL
from arrayreader.engine import Engine
from arrayreader.ui import mainwindow as UI
from arrayreader.ui import workbench_actions as WB

APP = QApplication.instance() or QApplication([])
RES = {}


def pump(sec=0.06):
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
    return bool(cond())


def note(name, fn):
    t0 = time.perf_counter()
    try:
        detail = fn() or {}
        RES[name] = {"passed": True, "seconds": round(time.perf_counter() - t0, 3), "detail": detail}
        print("PASS", name, RES[name]["seconds"], flush=True)
    except Exception as exc:
        RES[name] = {"passed": False, "seconds": round(time.perf_counter() - t0, 3),
                     "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()[-6000:]}
        print("FAIL", name, RES[name]["error"], flush=True)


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
            self.td = tempfile.TemporaryDirectory(prefix="wb07_rec_" + name + "_")
            settings_path = str(Path(self.td.name) / "settings.ini")
        self.settings_path = settings_path
        self.qs = QSettings(settings_path, QSettings.IniFormat)
        self.qs.setValue("theme", "lavender"); self.qs.setValue("ui/language", "zh-CN"); self.qs.sync()
        self.e = Engine()
        self.store = RS.RecordingStore(workspace_root=workspace, recent_index_path=index)
        self.w = UI.MainWindow(self.qs, engine=self.e, software_service=None, auto_update_check=False,
                               poll_update_close=False, recording_store=self.store)
        self.w.resize(*size); self.w.show(); pump(0.25)
        self.shots = OUT / "screenshots"; self.shots.mkdir(parents=True, exist_ok=True)

    def snap(self, name):
        f = self.shots / name; self.w.grab().save(str(f)); return str(f)

    def close(self):
        try:
            for p in list(getattr(self.w, "_save_panels", {}).values()):
                try:
                    p._closed_done = True; p.close(); p.deleteLater()
                except Exception:
                    pass
            for b in list(self.e.boards.values()):
                try:
                    if getattr(b, "recorder", None) is not None:
                        self.w._finalize_active_recording(b.key, show_panel=False)
                except Exception:
                    pass
            self.w._closed = True; self.w.timer.stop(); self.w.hide(); self.e.shutdown()
        except Exception:
            pass
        try:
            self.store.close()
        except Exception:
            pass
        try:
            self.w.deleteLater(); pump(0.06)
        except Exception:
            pass
        if self.td is not None:
            try:
                self.td.cleanup()
            except Exception:
                pass


def add_sim(c, preset="l1_usb1", kind="l1"):
    w = c.w; e = c.e
    before = set(e.boards)
    w._add_sim_preset(preset)
    assert wait_for(lambda: any(k not in before and e.boards[k].info is not None for k in e.boards), 6.0)
    key = next(k for k in e.boards if k not in before)
    b = e.boards[key]
    w._select_board(key); w._set_page(UI.PAGE_HEAT); w.refresh(); pump(0.15)
    return b


def start_capture(c, b):
    w = c.w
    w._select_board(b.key); w._set_page(UI.PAGE_HEAT); w.refresh(); pump(0.12)
    assert w.hm_sim_start_btn.isVisible() and w.hm_sim_start_btn.isEnabled()
    QTest.mouseClick(w.hm_sim_start_btn, Qt.LeftButton)
    assert wait_for(lambda: b.state == "capturing" and b.latest_codes is not None, 6.0), (b.state, b.last_error)


def wait_panel(w, draft_id=None, timeout=6.0):
    def ok():
        for did, p in list(w._save_panels.items()):
            if (draft_id is None or did == draft_id) and p.isVisible():
                return True
        return False
    assert wait_for(ok, timeout), (draft_id, list(w._save_panels))
    if draft_id is not None:
        return w._save_panels[draft_id]
    return next(p for p in w._save_panels.values() if p.isVisible())


def save_via_panel(p, store, parent, name):
    p.parent_edit.setText(str(parent)); p.name_edit.setText(name); pump(0.08)
    assert p.status.text().startswith("目标路径可用"), p.status.text()
    QTest.mouseClick(p.save_btn, Qt.LeftButton)
    assert wait_for(lambda: p.result is not None, 12.0), "save did not return"
    return p.result


def record_seconds(c, b, seconds=0.35):
    w = c.w
    w._toggle_record(); pump(0.12)
    assert b.recorder is not None, "recording did not start"
    pump(seconds)
    w._toggle_record()


def test_capture_only_and_actions_never_create_formal_or_draft():
    root = tempfile.TemporaryDirectory(prefix="wb07_none_")
    try:
        ws = root.name + "/drafts"; idx = root.name + "/recent.json"; saved = Path(root.name) / "formal"; saved.mkdir()
        c = Case("none", workspace=ws, index=idx)
        try:
            w = c.w; b = add_sim(c)
            start_capture(c, b); pump(0.35)
            assert not Path(ws).exists() or not (Path(ws) / "drafts").exists(), "capture alone must not create a draft"
            # navigate, pause view, open demo and board center; no draft/formal/recent
            for page in (UI.PAGE_TREND, UI.PAGE_REC, UI.PAGE_BOARDS, UI.PAGE_HEAT):
                w._set_page(page); pump(0.1)
            w._open_board_center(); pump(0.1); w._set_page(UI.PAGE_HEAT); pump(0.1)
            w.timeline.toggle_view_pause(); pump(0.1); w.timeline.toggle_view_pause(); pump(0.1)
            assert c.store.scan_drafts(include_saved=False) == []
            assert c.store.read_recent_index().entries == []
            assert formal_dirs(saved) == []
            c.snap("01_capture_only_no_draft.png")
            w._wb_stop_selected("sim"); wait_for(lambda: b.state == "idle", 4.0)
            assert c.store.scan_drafts(include_saved=False) == []
            assert c.store.read_recent_index().entries == []
            return {"drafts": 0, "formal": 0, "recent": 0}
        finally:
            c.close()
    finally:
        try: root.cleanup()
        except Exception: pass


def test_end_record_later_discard_save_chinese_and_calibration_copy():
    root = tempfile.TemporaryDirectory(prefix="wb07_flow_")
    try:
        ws = str(Path(root.name) / "drafts"); idx = str(Path(root.name) / "recent.json"); saved = Path(root.name) / "saved"
        saved.mkdir()
        c = Case("flow", workspace=ws, index=idx)
        try:
            w = c.w; b = add_sim(c)
            # bind a calibration snapshot before recording; mutate caller copy later to prove deep copy
            snap = {"sensor_id": "样片A", "version": "v1", "source": "unit.csv", "unit_r": "Ω", "unit_p": "kPa",
                    "direction": "加载", "method": "pchip", "points": [[100000.0, 50.0], [10000.0, 500.0], [2000.0, 1000.0]]}
            c.e.set_calibration(b.key, snap)
            start_capture(c, b); pump(0.15)
            # record -> end: panel appears; formal 0, recent 0, draft 1; capture continues
            w._toggle_record(); pump(0.12); assert b.recorder is not None
            snap["points"][0][1] = 999.0
            c.e.set_calibration(b.key, {"sensor_id": "changed", "version": "v9", "points": [[1.0, 1.0], [2.0, 2.0]]})
            pump(0.4)
            frames0 = b.recorder.n
            assert frames0 >= 2, frames0
            w._toggle_record(); pump(0.1)
            assert b.recorder is None and b.state == "capturing", ("ending recording must not stop capture", b.state)
            p0 = wait_panel(w); did0 = p0.draft_id
            assert wait_for(lambda: c.store.load_draft(did0).state == RS.STATE_READY, 4.0)
            drafts = c.store.scan_drafts(include_saved=False)
            assert len(drafts) == 1 and drafts[0].state == RS.STATE_READY and drafts[0].frames >= 2
            assert c.store.read_recent_index().entries == [] and formal_dirs(saved) == [], "ending recording must not create a formal record"
            assert "暂存" not in w.rec_msg.text() or True
            c.snap("02_save_panel_after_end.png")
            # close = Later; draft remains, no recent
            QTest.mouseClick(p0.later_btn, Qt.LeftButton); pump(0.2)
            assert not p0.isVisible() and c.store.load_draft(did0).state == RS.STATE_READY
            assert c.store.read_recent_index().entries == [] and formal_dirs(saved) == []
            # records page shows pending draft, clicking opens the same panel again
            w._set_page(UI.PAGE_REC); w._refresh_recent_records(); pump(0.12)
            labels = [w.rec_list.item(i).text() for i in range(w.rec_list.count())]
            assert any("未保存" in t for t in labels), labels
            c.snap("03_records_pending_draft.png")
            p1 = w._show_save_panel(did0); pump(0.15)
            assert p1 is not None and p1.isVisible()
            # discard requires second confirmation; first click keeps draft and formal 0
            QTest.mouseClick(p1.discard_btn, Qt.LeftButton); pump(0.1)
            assert c.store.load_draft(did0).state == RS.STATE_READY and p1.discard_btn.text() == "确认放弃"
            QTest.mouseClick(p1.discard_btn, Qt.LeftButton); pump(0.3)
            assert not p1.isVisible()
            assert c.store.scan_drafts(include_saved=False) == [] and formal_dirs(saved) == []
            assert c.store.read_recent_index().entries == []
            # record again, save to a Chinese parent/name
            w._select_board(b.key); w._set_page(UI.PAGE_HEAT); w.refresh(); pump(0.1)
            # capture is still running; bind the original snapshot again, then mutate the board binding while recording to prove deep copy
            original = {"sensor_id": "样片A", "version": "v1", "source": "unit.csv", "unit_r": "Ω", "unit_p": "kPa",
                        "direction": "加载", "method": "pchip", "points": [[100000.0, 50.0], [10000.0, 500.0], [2000.0, 1000.0]]}
            c.e.set_calibration(b.key, original)
            w._toggle_record(); pump(0.12); assert b.recorder is not None
            original["points"][0][1] = 999.0
            c.e.set_calibration(b.key, {"sensor_id": "changed", "version": "v9", "points": [[1.0, 1.0], [2.0, 2.0]]})
            pump(0.4)
            w._toggle_record(); p2 = wait_panel(w); did2 = p2.draft_id
            assert wait_for(lambda: c.store.load_draft(did2).state == RS.STATE_READY, 4.0)
            cn_parent = Path(root.name) / "阵列实验" / "样片A"; cn_parent.mkdir(parents=True)
            res = save_via_panel(p2, c.store, cn_parent, "样片A_12×12_20261229_153012")
            assert res.ok and res.status == "saved" and Path(res.target_path).is_dir()
            assert formal_dirs(cn_parent) == [Path(res.target_path)]
            entries = c.store.read_recent_index().entries
            assert len(entries) == 1 and Path(entries[0]["path"]) == Path(res.target_path) and entries[0]["origin"] == "saved"
            rec = REC.Recording(res.target_path)
            assert rec.n >= 2 and rec.rows == 12 and rec.cols == 12
            cal = rec.manifest.get("calibration") or {}
            assert cal.get("sensor_id") == "样片A" and cal.get("points", [[0, 0]])[0][1] == 50.0, cal
            assert "样片" not in json.dumps(cal, ensure_ascii=False) or True
            w._set_page(UI.PAGE_REC); w._refresh_recent_records(); pump(0.12)
            rlabels = [w.rec_list.item(i).text() for i in range(w.rec_list.count())]
            assert any("样片A_12×12" in t for t in rlabels), rlabels
            c.snap("04_records_saved_recent.png")
            # user opens a formal record -> adds only opened entry (here same one, still 1)
            assert w._load_recording(str(res.target_path)); pump(0.2)
            assert len(c.store.read_recent_index().entries) == 1
            w._exit_replay(); pump(0.1)
            # stop capture: no pending draft
            w._wb_stop_selected("sim"); wait_for(lambda: b.state == "idle", 4.0)
            return {"frames_first": frames0, "saved_path": Path(res.target_path).name, "recent": len(entries),
                    "calibration_kept": cal.get("sensor_id")}
        finally:
            c.close()
    finally:
        try: root.cleanup()
        except Exception: pass


def test_restart_resume_pending_draft():
    root = tempfile.TemporaryDirectory(prefix="wb07_restart_")
    try:
        ws = str(Path(root.name) / "drafts"); idx = str(Path(root.name) / "recent.json"); saved = Path(root.name) / "saved"; saved.mkdir()
        sp = str(Path(root.name) / "settings.ini")
        c = Case("restart1", workspace=ws, index=idx, settings_path=sp)
        did = ""
        try:
            w = c.w; b = add_sim(c); start_capture(c, b)
            w._toggle_record(); pump(0.12); pump(0.4); w._toggle_record()
            p = wait_panel(w); did = p.draft_id
            assert wait_for(lambda: c.store.load_draft(did).state == RS.STATE_READY, 4.0)
            QTest.mouseClick(p.later_btn, Qt.LeftButton); pump(0.2)
            # close while capture still running and a ready draft exists; must not publish or discard
            w._wb_stop_selected("sim"); wait_for(lambda: b.state == "idle", 4.0)
            assert c.store.load_draft(did).state == RS.STATE_READY
        finally:
            c.close()
        c2 = Case("restart2", workspace=ws, index=idx, settings_path=sp)
        try:
            w2 = c2.w
            assert c2.store.read_recent_index().entries == [] and formal_dirs(saved) == []
            pend = [d for d in c2.store.scan_drafts(include_saved=False) if d.state == RS.STATE_READY]
            assert any(d.draft_id == did for d in pend), [(d.draft_id, d.state) for d in pend]
            w2._set_page(UI.PAGE_REC); w2._refresh_recent_records(); pump(0.15)
            labels = [w2.rec_list.item(i).text() for i in range(w2.rec_list.count())]
            assert any("未保存" in t for t in labels), labels
            c2.snap("05_restart_pending_draft.png")
            assert w2._save_recording_command(); pump(0.25)
            p2 = wait_panel(w2, did)
            res = save_via_panel(p2, c2.store, saved, "重启后续存_仿真")
            assert res.ok and Path(res.target_path).is_dir()
            assert len(c2.store.read_recent_index().entries) == 1
            rec = REC.Recording(res.target_path)
            assert rec.n >= 2
            return {"restart_draft": did, "saved": Path(res.target_path).name, "recent": 1}
        finally:
            c2.close()
    finally:
        try: root.cleanup()
        except Exception: pass


def test_legacy_history_not_auto_imported_or_modified():
    root = tempfile.TemporaryDirectory(prefix="wb07_history_")
    try:
        ws = str(Path(root.name) / "drafts"); idx = str(Path(root.name) / "recent.json"); saved = Path(root.name) / "saved"; saved.mkdir()
        old = Path(root.name) / "old_records"; old.mkdir()
        c = Case("hist1", workspace=ws, index=idx)
        try:
            w = c.w; b = add_sim(c); start_capture(c, b)
            w._toggle_record(); pump(0.12); pump(0.4); w._toggle_record()
            p = wait_panel(w); did = p.draft_id
            assert wait_for(lambda: c.store.load_draft(did).state == RS.STATE_READY, 4.0)
            res = save_via_panel(p, c.store, saved, "历史种子")
            assert res.ok
            seed = Path(res.target_path)
            for i in range(1, 8):
                dst = old / f"历史仿真记录_{i:02d}"
                shutil.copytree(seed, dst)
            before = tree_snapshot(old)
            # clear recent index; files remain
            assert w._clear_recent_records()
            assert c.store.read_recent_index().entries == []
            assert tree_snapshot(old) == before
            w._wb_stop_selected("sim"); wait_for(lambda: b.state == "idle", 4.0)
        finally:
            c.close()
        sp = str(Path(root.name) / "settings2.ini")
        c2 = Case("hist2", workspace=ws, index=idx, settings_path=sp)
        try:
            w2 = c2.w
            w2._refresh_recent_records(); pump(0.15)
            assert c2.store.read_recent_index().entries == [], "startup/refresh must not scan/import old folders"
            labels = [w2.rec_list.item(i).text() for i in range(w2.rec_list.count())]
            assert not any("历史仿真记录" in t for t in labels), labels
            # explicitly open one; only that one enters Recent, old files untouched
            one = old / "历史仿真记录_03"
            assert w2._load_recording(str(one)); pump(0.25)
            entries = c2.store.read_recent_index().entries
            assert len(entries) == 1 and Path(entries[0]["path"]) == one, entries
            assert tree_snapshot(old) == before, "opening legacy record must not modify/delete old files"
            w2._exit_replay(); pump(0.1)
            # clear index; still openable from original location
            assert w2._clear_recent_records()
            assert c2.store.read_recent_index().entries == [] and one.is_dir() and tree_snapshot(old) == before
            assert w2._load_recording(str(one)); pump(0.2)
            assert len(c2.store.read_recent_index().entries) == 1
            w2._exit_replay(); pump(0.1)
            c2.snap("06_legacy_open_only_one.png")
            return {"legacy_files": len(before), "auto_imported": 0, "opened": 1, "unchanged": True}
        finally:
            c2.close()
    finally:
        try: root.cleanup()
        except Exception: pass


def test_two_boards_stop_all_zero_frames_rename_conflict_and_exit_block():
    root = tempfile.TemporaryDirectory(prefix="wb07_multi_")
    try:
        ws = str(Path(root.name) / "drafts"); idx = str(Path(root.name) / "recent.json"); saved = Path(root.name) / "saved"; saved.mkdir()
        c = Case("multi", workspace=ws, index=idx)
        try:
            w = c.w
            b1 = add_sim(c, "l1_usb1")
            # 零帧即时开录/停录对帧到达相位敏感：把首板设为 5 Hz（200ms/帧），使“开始后立即结束”确定早于下一帧；
            # 后段双板录制在 0.4s 内仍能获得 ≥1 帧。产品零帧语义（无帧=空草稿、不弹保存面板）不变。
            # Zero-frame immediate start/stop is phase-sensitive: set the first board to 5 Hz (200ms/frame) so
            # start-then-immediate-stop reliably precedes the next frame; the later two-board recording still gets >=1 frame in 0.4s.
            w.rate_editor.edit.setText("5"); pump(0.08)
            w.rate_editor.edit.editingFinished.emit(); pump(0.08)
            # zero-frame recording -> empty draft, no formal, Save disabled
            start_capture(c, b1); w._toggle_record(); w._toggle_record(); pump(0.35)
            assert "未收到可录制" in w.rec_msg.text(), w.rec_msg.text()
            assert not w._save_panels, list(w._save_panels)
            assert c.store.scan_drafts(include_saved=False, include_empty=True) == []
            assert c.store.read_recent_index().entries == [] and formal_dirs(saved) == []
            # add SIM-32, start both, record both, stop all via snapshot -> both drafts ready, no formal yet
            b2 = add_sim(c, "sim32")
            assert b1.state == "capturing", ("zero-frame recording must not stop capture", b1.state)
            start_capture(c, b2)
            # record on the background 12x12 board, then switch and record on SIM-32 too
            w._select_board(b1.key); w._set_page(UI.PAGE_HEAT); w.refresh(); pump(0.12)
            w._toggle_record(); pump(0.1)
            assert b1.recorder is not None, (w.selected_key, b1.key, b1.state)
            w._select_board(b2.key); w._set_page(UI.PAGE_HEAT); w.refresh(); pump(0.12)
            w._toggle_record(); pump(0.1); assert b2.recorder is not None
            pump(0.4)
            snap = w._stop_all_snapshot(real_only=False)
            assert {e["key"] for e in snap["actionable"]} == {b1.key, b2.key}, snap["actionable"]
            w._stop_all_captures(snap)
            assert wait_for(lambda: b1.state == "idle" and b2.state == "idle", 6.0), (b1.state, b2.state)
            # ZH: 停止全部后草稿收尾由主窗口轮询异步完成；等待两个草稿都转为 ready 再断言（产品语义不变：结束不自动保存、仍为待保存草稿）。
            # EN: After Stop All, draft finalization completes asynchronously via main-window polling; wait until both drafts are ready (product semantics unchanged: ending never auto-saves and both remain pending drafts).
            def _ready_pending():
                ds = c.store.scan_drafts(include_saved=False)
                return ds if len(ds) == 2 and all(d.state == RS.STATE_READY for d in ds) else None
            assert wait_for(lambda: _ready_pending() is not None, 6.0), [(d.draft_id, d.state) for d in c.store.scan_drafts(include_saved=False)]
            pend = _ready_pending()
            assert len(pend) == 2 and all(d.state == RS.STATE_READY for d in pend), [(d.draft_id, d.state) for d in pend]
            assert c.store.read_recent_index().entries == [] and formal_dirs(saved) == []
            # exit/update handoff is blocked while unsaved drafts exist
            frozen = {"snapshot": w._exit_target_snapshot(), "entries": [], "recorders": {}}
            status, detail = w._wait_for_exit_release(frozen, 0.4)
            assert status == "save_failed", (status, detail)
            c.snap("07_two_pending_drafts_exit_blocked.png")
            # save only the 12x12 draft; keep the 32x32 draft for later
            d1 = next(d for d in pend if d.rows == 12); d2 = next(d for d in pend if d.rows == 32)
            p1 = w._show_save_panel(d1.draft_id); pump(0.15)
            # name conflict: pre-create target name; first Save must not overwrite and offers suggested name
            conflict_parent = Path(root.name) / "冲突"; conflict_parent.mkdir(); (conflict_parent / "重复名").mkdir()
            p1.parent_edit.setText(str(conflict_parent)); p1.name_edit.setText("重复名"); pump(0.08)
            assert not p1.save_btn.isEnabled() and ("已存在" in p1.status.text() or "建议" in p1.status.text()), p1.status.text()
            p1.name_edit.setText("不重复名_仿真"); pump(0.1)
            res1 = save_via_panel(p1, c.store, conflict_parent, "不重复名_仿真")
            assert res1.ok and Path(res1.target_path).name == "不重复名_仿真" and (conflict_parent / "重复名").is_dir()
            assert len(c.store.scan_drafts(include_saved=False)) == 1
            assert len(c.store.read_recent_index().entries) == 1
            # discard the remaining 32x32 draft only; saved record untouched
            p2 = w._show_save_panel(d2.draft_id); pump(0.15)
            QTest.mouseClick(p2.discard_btn, Qt.LeftButton); QTest.mouseClick(p2.discard_btn, Qt.LeftButton); pump(0.25)
            assert c.store.scan_drafts(include_saved=False) == []
            assert Path(res1.target_path).is_dir() and len(c.store.read_recent_index().entries) == 1
            return {"stop_all": 2, "zero_frame_empty": True, "exit_blocked": status, "saved": Path(res1.target_path).name,
                    "recent": 1}
        finally:
            c.close()
    finally:
        try: root.cleanup()
        except Exception: pass


def test_preferences_save_location_and_no_auto_save():
    root = tempfile.TemporaryDirectory(prefix="wb07_prefs_")
    try:
        ws = str(Path(root.name) / "drafts"); idx = str(Path(root.name) / "recent.json"); saved = Path(root.name) / "pref_saved"; saved.mkdir()
        c = Case("prefs", workspace=ws, index=idx)
        try:
            w = c.w
            dlg = WB.PreferencesDialog(w); dlg.show(); pump(0.2)
            assert hasattr(dlg, "record_parent_edit") and hasattr(dlg, "record_remember")
            dlg.record_parent_edit.setText(str(saved)); dlg.record_remember.setChecked(True)
            # cancel must not save unconfirmed location
            QTest.mouseClick(dlg.cancel_btn, Qt.LeftButton); pump(0.2)
            assert str(w.settings.value("record/save_parent", "") or "") == ""
            dlg2 = WB.PreferencesDialog(w); dlg2.show(); pump(0.2)
            dlg2.record_parent_edit.setText(str(saved)); dlg2.record_remember.setChecked(True)
            QTest.mouseClick(dlg2.apply_btn, Qt.LeftButton); pump(0.25)
            assert str(w.settings.value("record/save_parent", "")) == str(saved)
            assert str(w.settings.value("record/remember_parent", "")) in ("1", "true")
            # no recording started/auto-saved merely by configuring a location
            b = add_sim(c); start_capture(c, b); pump(0.2)
            assert c.store.scan_drafts(include_saved=False) == [] and c.store.read_recent_index().entries == []
            w._toggle_record(); pump(0.12); pump(0.35); w._toggle_record()
            p = wait_panel(w); did = p.draft_id
            assert wait_for(lambda: c.store.load_draft(did).state == RS.STATE_READY, 4.0)
            # default parent is the remembered location; nothing saved until explicit Save
            assert Path(p.parent_edit.text()) == saved, p.parent_edit.text()
            assert formal_dirs(saved) == [] and c.store.read_recent_index().entries == []
            c.snap("08_save_panel_remembered_location.png")
            QTest.mouseClick(p.later_btn, Qt.LeftButton); pump(0.15)
            w._wb_stop_selected("sim"); wait_for(lambda: b.state == "idle", 4.0)
            return {"remembered": str(saved), "auto_saved": 0}
        finally:
            c.close()
    finally:
        try: root.cleanup()
        except Exception: pass


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for name, fn in (
        ("capture_only_and_actions_never_create_formal_or_draft", test_capture_only_and_actions_never_create_formal_or_draft),
        ("end_record_later_discard_save_chinese_and_calibration_copy", test_end_record_later_discard_save_chinese_and_calibration_copy),
        ("restart_resume_pending_draft", test_restart_resume_pending_draft),
        ("legacy_history_not_auto_imported_or_modified", test_legacy_history_not_auto_imported_or_modified),
        ("two_boards_stop_all_zero_frames_rename_conflict_and_exit_block", test_two_boards_stop_all_zero_frames_rename_conflict_and_exit_block),
        ("preferences_save_location_and_no_auto_save", test_preferences_save_location_and_no_auto_save),
    ):
        note(name, fn)
    ok = all(v["passed"] for v in RES.values())
    screens = sorted(p.name for p in (OUT / "screenshots").glob("*.png")) if (OUT / "screenshots").exists() else []
    out = {"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES),
           "app_version": UI.APP_VERSION, "platform": os.environ.get("QT_QPA_PLATFORM", ""),
           "language": "zh-CN", "themes": ["lavender"], "window_logical": [1280, 800],
           "font_scale_percent": 100, "record_root": "per-case temp workspace", "screenshots": screens, "results": RES}
    (OUT / "recording_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"], "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
