"""ZH: 工作台交互与传感器库01 · 07 记录草稿存储、显式保存发布与最近记录索引纯服务测试。

覆盖：默认隔离与浏览零写入、名称/路径/重名/只读/空间校验、保存/取消/稍后/放弃/重启继续、
重名与同名并发、两实例并发、跨卷与磁盘满替身、零帧、完整性/中断/写线程未结束、索引 etag 冲突与
失败重试（不重复复制）、另存为、清空索引、历史发现与显式导入只读、崩溃前缀恢复/不完整保存/发布后去重、
放弃仅清自有草稿与链接/外部目录安全。全部在临时目录内运行，不依赖 Qt、不操作真实用户记录。

EN: Workbench 01 · 07 pure-service tests for draft storage, explicit save/publish and recent-record index.
All work happens in isolated temporary directories; no Qt and no real user records.
"""
from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
OUT = Path(os.environ.get("AR_WB07_OUT") or (ROOT / "08_验证" / "待复验" / "工作台交互与传感器库01" / "07_记录与保存"))
sys.path.insert(0, str(SRC))

from arrayreader import protocol as P
from arrayreader import recorder as R
from arrayreader import recording_store as RS

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

RES: dict = {}


# ---------------------------------------------------------------------------
# Harness helpers | ZH: 测试辅助
# ---------------------------------------------------------------------------
def note(name, fn):
    t0 = time.perf_counter()
    try:
        detail = fn() or {}
        RES[name] = {"passed": True, "seconds": round(time.perf_counter() - t0, 3), "detail": detail}
        print("PASS", name, RES[name]["seconds"], flush=True)
    except Exception as exc:
        RES[name] = {"passed": False, "seconds": round(time.perf_counter() - t0, 3),
                     "error": type(exc).__name__ + ": " + str(exc),
                     "trace": traceback.format_exc()[-7000:]}
        print("FAIL", name, RES[name]["error"], flush=True)
        print(RES[name]["trace"], flush=True)


def td(prefix="wb07_"):
    return tempfile.TemporaryDirectory(prefix=prefix, ignore_cleanup_errors=True)


def context(source="sim", board_id="L1", rows=4, cols=4):
    data_len = 2 * rows * cols
    model = 1 if board_id == "L1" else 0xFF01
    board = {"key": ("sim:L1:ABCD" if source == "sim" else "L1:ABCD"), "model": model,
             "uid_hex": "A1B2C3D4", "alias": ("模拟板" if source == "sim" else "实板"),
             "source": source, "board_id": board_id, "rows": rows, "cols": cols}
    session = {"sid": 7, "boot": 123, "mode": 2, "single": False, "mhz_req": 500000,
               "mhz_ack": 500000, "direction": "FWD", "direction_code": 1,
               "owner_port": "port1", "started_utc": "2026-12-29T07:00:00Z"}
    return {
        "app_version": "1.0.0-test",
        "board": board,
        "session": session,
        "info_by_role": {"1": {"rows": rows, "cols": cols, "data_len": data_len, "fmt": 0,
                              "model": model, "uid_hex": "A1B2C3D4"}},
        "calibration": {"sensor_id": "SENS-1", "version": 2, "units": "ohm", "method": "linear",
                        "direction": "FWD", "points": [[0, 100.0], [4095, 200.0]]},
        "components": {"available": True, "source": "builtin", "component_version": "1.0.0",
                       "board_id": board_id, "profile_id": "L1-12", "scheme_id": "ctia_adc", "map_id": 1},
    }


CTX = context()


def payload_for(k, data_len=32):
    return bytes([(k * 7 + 3) % 251]) * data_len


def write_frames(writer, n, *, offset=0, temps=0, data_len=32):
    for i in range(n):
        k = offset + i
        writer.add_frame(
            P.Frame(P.DATA, sid=7, seq=k, us=k * 10000, payload=payload_for(k, data_len)),
            1_000_000 + k * 10_000_000,
            1_700_000_000_000_000_000 + k * 10_000_000,
        )
    for j in range(temps):
        writer.add_temp_event({
            "recv_mono_ns": 1_000_000 + j * 1_000_000,
            "recv_unix_ns": 1_700_000_000_000_000_000 + j * 1_000_000,
            "frame_us": j * 10, "boot": 123,
            "entries": [{"source_id": 0, "kind": 0, "status": 0, "value_centi": 2500,
                         "sample_us": j * 10, "age_us": 0}],
        })


def new_draft_writer(store, n=8, *, close=True, bind=True, temps=0, ctx=None, board=None, session=None):
    ctx = ctx or CTX
    d = store.begin_draft(board=board or ctx["board"], session=session or ctx["session"])
    w = R.RecordingWriter(d.directory, ctx)
    if bind:
        store.bind_writer(d.draft_id, w)
    write_frames(w, n, temps=temps, data_len=int(ctx["info_by_role"]["1"]["data_len"]))
    if close:
        w.close("stopped")
    return d, w


def ready_draft(store, n=8, temps=0, **kw):
    d, w = new_draft_writer(store, n, close=True, temps=temps, **kw)
    fr = store.finalize_draft(d.draft_id, writer=w)
    assert fr.ok and fr.state == RS.STATE_READY, ("draft finalize not ready", fr.to_dict())
    return d, w, fr


def simulate_crash(writer):
    "ZH: 模拟进程崩溃：写线程退出、句柄关闭，但绝不写完成清单。 EN: Simulate crash: thread exits and handles close without finalizing the manifest."
    writer.closed = True
    try:
        writer._q.put(None)
    except Exception:
        pass
    writer._thread.join(timeout=10)
    for fh in (writer._frames, writer._index, writer._temps):
        try:
            fh.flush()
            fh.close()
        except Exception:
            pass


def close_writer(writer):
    try:
        if writer is not None and not getattr(writer, "closed", False):
            writer.close("test_cleanup")
    except Exception:
        pass


def tree_snapshot(root):
    root = Path(root)
    out = {}
    if not root.exists():
        return out
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        try:
            if p.is_symlink():
                out[rel] = ("link", 0, "")
            elif p.is_dir():
                out[rel] = ("dir", 0, "")
            elif p.is_file():
                st = p.stat()
                out[rel] = ("file", st.st_size, hashlib.sha256(p.read_bytes()).hexdigest())
            else:
                out[rel] = ("other", 0, "")
        except OSError as exc:
            out[rel] = ("error", 0, str(exc))
    return out


def tree_snapshot_mtime(root):
    root = Path(root)
    out = {}
    if not root.exists():
        return out
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        try:
            st = p.stat()
            out[rel] = (st.st_size, st.st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else "")
        except OSError as exc:
            out[rel] = (-1, -1, str(exc))
    return out


def make_legacy_record(path, n=6, seed=0, *, source="sim", board_id="L1"):
    ctx = context(source=source, board_id=board_id)
    w = R.RecordingWriter(Path(path), ctx)
    write_frames(w, n, offset=seed * 100, data_len=ctx["info_by_role"]["1"]["data_len"])
    w.close("legacy-test")
    return Path(path)


def target_files(path):
    return sorted(p.name for p in Path(path).iterdir())


def inspect_saved(path):
    rec = R.Recording(path)
    try:
        return {"n": rec.n, "rows": rec.rows, "cols": rec.cols, "status": rec.status,
                "incomplete": rec.incomplete, "duration_s": rec.duration_s(),
                "integrity": rec.check_integrity(), "temps": len(rec.temps),
                "manifest": rec.manifest}
    finally:
        rec.close()


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def staging_leftovers(parent):
    return [p.name for p in Path(parent).iterdir() if p.name.startswith(RS.STAGE_PREFIX)]


def within(path, root):
    try:
        p = os.path.normcase(os.path.realpath(os.path.abspath(str(path))))
        r = os.path.normcase(os.path.realpath(os.path.abspath(str(root))))
        return os.path.commonpath([p, r]) == r
    except (OSError, ValueError):
        return False


def copy_enospc_on(bad_name):
    def _copy(src, dst):
        dst = Path(dst)
        if dst.name == bad_name:
            dst.parent.mkdir(parents=True, exist_ok=True)
            with open(dst, "wb") as fh:
                fh.write(b"partial-before-disk-full")
            raise OSError(errno.ENOSPC, "No space left on device (stand-in)")
        with open(src, "rb") as fi, open(dst, "xb") as fo:
            shutil.copyfileobj(fi, fo)
    return _copy


def copy_fail_guard(src, dst):
    raise AssertionError(f"record files must not be copied during index retry: {src} -> {dst}")


# ---------------------------------------------------------------------------
# 1. Isolation & zero-write browsing | ZH: 默认隔离与浏览零写入
# ---------------------------------------------------------------------------
def test_defaults_and_zero_write_on_browse():
    sandbox = os.environ.get("AR_WB07_SANDBOX", "")
    assert RS.default_workspace_root().name == "recording_drafts", RS.default_workspace_root()
    assert RS.default_recent_index_path().name == "recent_records.json", RS.default_recent_index_path()
    assert not any(m == "PySide6" or m.startswith("PySide6.") for m in sys.modules), "pure service must not import Qt"
    if sandbox:
        sb = Path(sandbox).resolve()
        assert within(RS.default_data_root(), sb), (RS.default_data_root(), sb)
        assert within(RS.default_workspace_root(), sb), (RS.default_workspace_root(), sb)
        assert within(RS.default_recent_index_path(), sb), (RS.default_recent_index_path(), sb)
        assert within(Path.home(), sb), (Path.home(), sb)
        assert within(Path(tempfile.gettempdir()), sb), (tempfile.gettempdir(), sb)
    with td("wb07_iso_") as t:
        root = Path(t)
        ws = root / "appdata" / "recording_drafts"
        idx = root / "appdata" / "recent_records.json"
        before = tree_snapshot(root)
        s = RS.RecordingStore(ws, idx, instance_id="browse")
        assert not ws.exists() and not idx.exists(), "constructing the store must create nothing"
        snap = s.read_recent_index()
        assert not snap.exists and snap.entries == [] and snap.etag == ""
        assert s.scan_drafts() == []
        assert s.discover_history(root).candidates == []
        assert not s.open_record(root / "missing_record").ok
        assert not s.validate_target(root / "missing_parent", "x").ok
        s.close()
        assert tree_snapshot(root) == before, "browse/read/validate/close must not write anything"
        # First draft creates only this session's private dir + instance lease.
        s2 = RS.RecordingStore(ws, idx, instance_id="first")
        d = s2.begin_draft(board=CTX["board"], session=CTX["session"], rows=4, cols=4)
        assert (ws / "drafts" / d.draft_id).is_dir()
        assert (ws / "instances" / "first.json").is_file()
        assert d.state == RS.STATE_RECORDING and d.owner_live is True
        lease = read_json(ws / "instances" / "first.json")
        assert lease["instance_id"] == "first" and lease["state"] == "open"
        assert read_json(ws / "meta" / f"{d.draft_id}.json")["instance_id"] == "first"
        assert d.suggested_name.startswith("仿真"), d.suggested_name
        assert "4×4" in d.suggested_name and re.search(r"\d{8}_\d{6}", d.suggested_name), d.suggested_name
        after = tree_snapshot(root)
        assert set(after) - set(before), "begin_draft should create workspace entries"
        assert all(rel in ("appdata", "appdata/recording_drafts") or rel.startswith("appdata/recording_drafts/") for rel in after), sorted(after)
        if sandbox:
            assert not (Path.home() / "ArrayReader_记录").exists(), "legacy home record dir in sandbox must never be created"
        s2.close()
        # Dead owner with no frames is an empty draft, not a crash record; explicit discard cleans it.
        s3 = RS.RecordingStore(ws, idx, instance_id="cleaner")
        infos = s3.scan_drafts()
        assert len(infos) == 1 and infos[0].draft_id == d.draft_id and infos[0].state == RS.STATE_EMPTY, [(i.draft_id, i.state) for i in infos]
        assert infos[0].owner_live is False
        dr = s3.discard_draft(d.draft_id, confirm=True)
        assert dr.ok and not (ws / "drafts" / d.draft_id).exists()
        s3.close()
    return {"sandbox": sandbox, "home": str(Path.home()), "default_workspace": str(RS.default_workspace_root()),
            "browse_writes": 0, "first_draft_created_private_only": True}


# ---------------------------------------------------------------------------
# 2. Name / target validation | ZH: 名称与路径校验
# ---------------------------------------------------------------------------
def test_name_and_target_validation():
    with td("wb07_val_") as t:
        root = Path(t)
        parent = root / "records"
        parent.mkdir()
        (parent / "unrelated.txt").write_text("keep me", encoding="utf-8")
        store = RS.RecordingStore(root / "ws", root / "recent.json", instance_id="val")
        good = "样片A_12×12_仿真 记录_20261229_153012"
        assert store.validate_name(good)[0] == ""
        cases = [
            ("", "name_empty"), ("   ", "name_empty"), (" 前后空格 ", "name_whitespace"),
            (".", "name_invalid"), ("..", "name_invalid"), ("a/b", "name_path_separator"),
            ("a\\b", "name_path_separator"), ("a:b", "name_illegal_char"), ("a*b", "name_illegal_char"),
            ("a?b", "name_illegal_char"), ('a"b', "name_illegal_char"), ("a<b", "name_illegal_char"),
            ("a|b", "name_illegal_char"), ("a\x01b", "name_illegal_char"), ("bad.", "name_trailing_dot"),
            ("CON", "name_reserved"), ("con.txt", "name_reserved"), ("NUL", "name_reserved"),
            ("COM1.log", "name_reserved"), ("LPT9", "name_reserved"), ("a" * 256, "name_too_long"),
        ]
        for raw, expected in cases:
            code, _msg = store.validate_name(raw)
            assert code == expected, (raw, code, expected)
        for ok_name in ("实验 记录 1", "Sample_A-2026", "记录(1)", "12×12_样片A"):
            assert store.validate_name(ok_name)[0] == "", (ok_name, store.validate_name(ok_name))
        tv = store.validate_target(parent, good)
        assert tv.ok and tv.target == str(parent / good) and not (parent / good).exists()
        # Parent missing / file / empty / not writable
        assert store.validate_target(root / "no_such_parent", good).code == "parent_missing"
        assert store.validate_target(None, good).code == "parent_missing"
        assert store.validate_target("", good).code == "parent_missing"
        not_dir = root / "not_a_dir.txt"
        not_dir.write_text("x", encoding="utf-8")
        assert store.validate_target(not_dir, good).code == "parent_not_directory"
        store.hooks.writable = lambda p: False
        assert store.validate_target(parent, "只读测试").code == "parent_not_writable"
        store.hooks.writable = None
        # Existing target conflict + suggestion, nothing overwritten
        existing = parent / good
        existing.mkdir()
        (existing / "keep.txt").write_text("existing record", encoding="utf-8")
        before = tree_snapshot(parent)
        tv = store.validate_target(parent, good)
        assert not tv.ok and tv.code == "name_conflict" and tv.status == "conflict" and tv.suggested_name, tv.to_dict()
        assert tv.suggested_name != good and not (parent / tv.suggested_name).exists()
        assert tree_snapshot(parent) == before, "validation must not modify parent"
        sug = store.suggest_available_name(parent, good)
        assert sug == tv.suggested_name or sug
        assert store.validate_target(parent, sug).ok
        # Target inside private drafts rejected
        (root / "ws" / "drafts").mkdir(parents=True)
        assert store.validate_target(root / "ws" / "drafts", "sub").code == "target_in_drafts"
        (root / "ws" / "drafts" / "x").mkdir(parents=True, exist_ok=True)
        assert store.validate_target(root / "ws" / "drafts" / "x", "sub").code == "target_in_drafts"
        # Path/name length limits
        store_tiny = RS.RecordingStore(root / "ws", root / "recent.json", instance_id="tiny",
                                       max_path_chars=len(str(parent)) + 3)
        assert store_tiny.validate_target(parent, "abc").code == "target_too_long"
        store_tiny.close()
        deep = root
        while len(str(deep)) < 200:
            deep = deep / ("d" * 12)
        deep.mkdir(parents=True, exist_ok=True)
        long_parent = deep if len(str(deep)) + 64 > 260 else deep / ("e" * 12)
        long_parent.mkdir(parents=True, exist_ok=True)
        tv_long = store.validate_target(long_parent, "短名")
        assert not tv_long.ok and tv_long.code in ("path_too_long", "target_too_long"), tv_long.to_dict()
        # Unrelated file still intact
        assert (parent / "unrelated.txt").read_text(encoding="utf-8") == "keep me"
        store.close()
    return {"name_cases": len(cases), "conflict_suggestion": True, "unrelated_untouched": True}


# ---------------------------------------------------------------------------
# 3. Save / cancel / later / discard / restart / cleanup | ZH: 保存/取消/稍后/放弃/重启
# ---------------------------------------------------------------------------
def test_save_cancel_later_discard_and_restart():
    with td("wb07_flow_") as t:
        root = Path(t)
        ws, idx = root / "ws", root / "recent.json"
        parent = root / "阵列实验" / "样片A"
        parent.mkdir(parents=True)
        store = RS.RecordingStore(ws, idx, instance_id="flow1")
        dA, _, _ = ready_draft(store, 8, temps=2)
        nameA = "样片A_12×12_仿真_20261229_153012"
        # Cancel selection / invalid path: draft remains pending, no formal record, no recent entry.
        r0 = store.save_draft(dA.draft_id, "", nameA)
        assert not r0.ok and r0.status == "invalid_target" and r0.code == "parent_missing"
        r1 = store.save_draft(dA.draft_id, parent, "")
        assert not r1.ok and r1.code == "name_empty"
        assert store.load_draft(dA.draft_id).state == RS.STATE_READY
        assert list(parent.iterdir()) == []
        assert store.read_recent_index().entries == []
        assert any(i.draft_id == dA.draft_id for i in store.scan_drafts())
        # Explicit save succeeds; recent index updated; context preserved.
        sr = store.save_draft(dA.draft_id, parent, nameA)
        assert sr.ok and sr.status == "saved" and not sr.index_pending and sr.index_status == "synced", sr.to_dict()
        targetA = Path(sr.target_path)
        targetFiles = target_files(targetA)
        assert targetFiles == ["frames.bin", "index.jsonl", "manifest.json", "store.json", "temps.jsonl"], targetFiles
        info = inspect_saved(targetA)
        assert info["n"] == 8 and info["rows"] == 4 and info["cols"] == 4 and info["status"] == "complete"
        assert info["integrity"]["ok"] and info["temps"] == 2, info["integrity"]
        man = info["manifest"]
        assert man["board"]["source"] == "sim" and man["board"]["board_id"] == "L1"
        assert man["session"]["sid"] == 7 and man["calibration"]["sensor_id"] == "SENS-1"
        assert man["components"]["component_version"] == "1.0.0" and man["info_by_role"]["1"]["rows"] == 4
        prov = read_json(targetA / "store.json")
        assert prov["schema"] == RS.SCHEMA and prov["operation"] == "save" and prov["draft_id"] == dA.draft_id
        assert prov["recording_id"] == store.load_draft(dA.draft_id).recording_id and prov["incomplete"] is False
        snap = store.read_recent_index()
        assert len(snap.entries) == 1 and snap.entries[0]["path"] == str(targetA) and snap.entries[0]["origin"] == "saved"
        # "Later" + restart continue saving: a ready draft survives closing the instance.
        dB, _, _ = ready_draft(store, 6)
        assert store.load_draft(dB.draft_id).state == RS.STATE_READY
        store.close()
        store2 = RS.RecordingStore(ws, idx, instance_id="flow2")
        infos = {i.draft_id: i for i in store2.scan_drafts()}
        assert infos[dB.draft_id].state == RS.STATE_READY and infos[dB.draft_id].owner_live is False
        assert store2.read_recent_index().entries[0]["path"] == str(targetA)
        srB = store2.save_draft(dB.draft_id, parent, "重启后保存")
        assert srB.ok and srB.status == "saved", srB.to_dict()
        targetB = Path(srB.target_path)
        assert inspect_saved(targetB)["n"] == 6
        assert [e["name"] for e in store2.read_recent_index().entries] == ["重启后保存", nameA]
        # Discard: explicit confirmation; only this draft removed; saved targets/index unchanged.
        dC, _, _ = ready_draft(store2, 5)
        pv = store2.discard_preview(dC.draft_id)
        assert pv.can_discard and pv.irreversible and pv.frames == 5 and pv.data_bytes > 0
        assert ("模拟" in pv.label or "仿真" in pv.label) and pv.started_utc, pv.to_dict()
        before_targets = {p.name: tree_snapshot(p) for p in (targetA, targetB)}
        before_entries = store2.read_recent_index().entries
        no = store2.discard_draft(dC.draft_id)
        assert not no.ok and no.code == "confirmation_required" and (ws / "drafts" / dC.draft_id).exists()
        yes = store2.discard_draft(dC.draft_id, confirm=True)
        assert yes.ok and yes.removed and not (ws / "drafts" / dC.draft_id).exists()
        assert not (ws / "meta" / f"{dC.draft_id}.json").exists()
        assert {p.name: tree_snapshot(p) for p in (targetA, targetB)} == before_targets
        assert store2.read_recent_index().entries == before_entries
        # Save with cleanup_draft=True reclaims only that saved draft; saved target/index stay.
        dD, _, _ = ready_draft(store2, 4)
        srD = store2.save_draft(dD.draft_id, parent, "保存并回收草稿", cleanup_draft=True)
        assert srD.ok and srD.draft_cleaned and not (ws / "drafts" / dD.draft_id).exists()
        assert Path(srD.target_path).is_dir() and len(store2.read_recent_index().entries) == 3
        # Saved draft cannot be discarded as unsaved; cleanup_saved_drafts reclaims pending saved drafts only.
        dE, _, _ = ready_draft(store2, 4)
        srE = store2.save_draft(dE.draft_id, parent, "待清理已保存草稿")
        assert srE.ok
        bad = store2.discard_draft(dE.draft_id, confirm=True)
        assert not bad.ok and bad.code == "already_saved" and Path(srE.target_path).is_dir()
        cl = store2.cleanup_saved_drafts()
        assert cl.ok and dE.draft_id in cl.removed_drafts and dA.draft_id in cl.removed_drafts
        assert dA.draft_id in cl.removed_meta and dE.draft_id in cl.removed_meta
        assert not (ws / "drafts" / dE.draft_id).exists() and not (ws / "drafts" / dA.draft_id).exists()
        for p in (targetA, targetB, Path(srD.target_path), Path(srE.target_path)):
            assert p.is_dir()
        assert len(store2.read_recent_index().entries) == 4
        store2.close()
    return {"saved": nameA, "restart_continue": True, "cancel_later_no_formal": True,
            "discard_confirmation": True, "cleanup_saved_only": True}


# ---------------------------------------------------------------------------
# 4. Zero frames / active writer / abnormal integrity | ZH: 零帧、写线程未结束与完整性
# ---------------------------------------------------------------------------
def test_zero_frame_integrity_interrupted_and_open_writer():
    with td("wb07_int_") as t:
        root = Path(t)
        ws, idx = root / "ws", root / "recent.json"
        parent = root / "records"
        parent.mkdir()
        store = RS.RecordingStore(ws, idx, instance_id="integ")
        # Zero frames: explicit empty state, no empty formal record.
        d0, w0 = new_draft_writer(store, 0, close=True)
        fr0 = store.finalize_draft(d0.draft_id, writer=w0)
        assert not fr0.ok and fr0.state == RS.STATE_EMPTY and fr0.code == "zero_frames", fr0.to_dict()
        assert fr0.verification.frames == 0 and fr0.verification.empty_content is True
        sr0 = store.save_draft(d0.draft_id, parent, "不应存在的空记录")
        assert not sr0.ok and sr0.code == "zero_frames" and list(parent.iterdir()) == []
        assert store.read_recent_index().entries == []
        assert store.discard_preview(d0.draft_id).can_discard
        assert store.discard_draft(d0.draft_id, confirm=True).ok
        # Failed writer start: unstarted own draft can be aborted; a draft with data cannot be aborted silently.
        dfail = store.begin_draft(board=CTX["board"], session=CTX["session"], rows=4, cols=4)
        assert store.discard_preview(dfail.draft_id).can_discard
        assert store.abort_draft(dfail.draft_id).ok and not (ws / "drafts" / dfail.draft_id).exists()
        dkeep, wkeep = new_draft_writer(store, 2, close=False)
        wkeep.close("stopped")
        assert store.finalize_draft(dkeep.draft_id, writer=wkeep).ok
        assert not store.abort_draft(dkeep.draft_id).ok and (ws / "drafts" / dkeep.draft_id).exists()
        assert store.discard_draft(dkeep.draft_id, confirm=True).ok
        # Active writer is never declared ready by finalize.
        d1, w1 = new_draft_writer(store, 6, close=False)
        fa = store.finalize_draft(d1.draft_id, writer=w1)
        assert not fa.ok and fa.code == "writer_active" and fa.state == RS.STATE_RECORDING, fa.to_dict()
        assert store.load_draft(d1.draft_id).state == RS.STATE_RECORDING
        w1.close("stopped")
        fr1 = store.finalize_draft(d1.draft_id, writer=w1)
        assert fr1.ok and fr1.state == RS.STATE_READY, fr1.to_dict()
        assert fr1.verification.files_closed is True and fr1.verification.writer_closed is True
        assert fr1.verification.writer_thread_ended is True and fr1.verification.writer_files_closed is True
        assert all(fr1.verification.checks[k] for k in ("manifest_ok", "index_ok", "frames_ok", "crc_ok", "counts_ok", "temps_ok", "context_ok"))
        # Explicit abnormal/disconnect close: interrupted, never silently complete.
        ab = store.finalize_draft(d1.draft_id, writer=w1, abnormal=True, reason="disconnect")
        assert not ab.ok and ab.state == RS.STATE_INTERRUPTED and ab.recoverable_prefix, ab.to_dict()
        sr = store.save_draft(d1.draft_id, parent, "中断记录")
        assert not sr.ok and sr.status == "not_ready" and sr.code == "draft_interrupted"
        assert list(parent.iterdir()) == [] and store.read_recent_index().entries == []
        sr2 = store.save_draft(d1.draft_id, parent, "中断记录", allow_incomplete=True)
        assert sr2.ok and sr2.status == "saved" and sr2.frames == 6, sr2.to_dict()
        target = Path(sr2.target_path)
        man = read_json(target / "manifest.json")
        assert man["status"] == "incomplete" and man["recovery"]["incomplete"] is True
        assert man["integrity"]["prefix_only"] is True and man["counts"]["frames"] == 6
        prov = read_json(target / "store.json")
        assert prov["incomplete"] is True and prov["operation"] == "save"
        info = inspect_saved(target)
        assert info["incomplete"] is True and info["n"] == 6 and info["integrity"]["ok"]
        assert store.read_recent_index().entries[0]["incomplete"] is True
        # Corrupted CRC in a ready draft: verify catches it; save refuses; state becomes interrupted (not empty).
        dc, wc, _ = ready_draft(store, 4)
        cdir = ws / "drafts" / dc.draft_id
        raw = bytearray((cdir / "frames.bin").read_bytes())
        raw[0] ^= 0xFF
        (cdir / "frames.bin").write_bytes(bytes(raw))
        rep = store.verify_draft(dc.draft_id)
        assert not rep.ok and not rep.complete and rep.empty_content is False and rep.crc_ok is False
        assert any("frame_invalid" in e for e in rep.errors), rep.errors
        rc = store.save_draft(dc.draft_id, parent, "损坏记录")
        assert not rc.ok and rc.code == "draft_verify_failed" and not (parent / "损坏记录").exists()
        assert store.load_draft(dc.draft_id).state == RS.STATE_INTERRUPTED
        assert store.discard_draft(dc.draft_id, confirm=True).ok
        # Manifest count mismatch caught by verification.
        dm, wm, _ = ready_draft(store, 4)
        mpath = ws / "drafts" / dm.draft_id / "manifest.json"
        mm = read_json(mpath)
        mm["counts"]["frames"] = 99
        mpath.write_text(json.dumps(mm, ensure_ascii=False, indent=1), encoding="utf-8")
        repm = store.verify_draft(dm.draft_id)
        assert not repm.ok and repm.counts_ok is False, (repm.ok, repm.counts_ok, repm.errors)
        rcm = store.save_draft(dm.draft_id, parent, "计数不符")
        assert not rcm.ok and rcm.code == "draft_verify_failed"
        assert store.discard_draft(dm.draft_id, confirm=True).ok
        # Missing temp file is caught as incomplete.
        dt, wt, _ = ready_draft(store, 4)
        (ws / "drafts" / dt.draft_id / "temps.jsonl").unlink()
        rept = store.verify_draft(dt.draft_id)
        assert not rept.ok and rept.temps_ok is False and rept.checks["files_present"] is False
        rct = store.save_draft(dt.draft_id, parent, "缺温度文件")
        assert not rct.ok and rct.code == "draft_verify_failed"
        store.close()
    return {"zero_frames": True, "writer_active_blocked": True, "abnormal_incomplete": True,
            "crc_mismatch": True, "counts_mismatch": True, "missing_temps": True}


# ---------------------------------------------------------------------------
# 5. Duplicate / read-only / disk-full / copy failure retries | ZH: 重名/只读/磁盘满/失败重试
# ---------------------------------------------------------------------------
def test_duplicate_readonly_space_and_copy_failure_retry():
    with td("wb07_fail_") as t:
        root = Path(t)
        ws, idx = root / "ws", root / "recent.json"
        parent = root / "records"
        parent.mkdir()
        store = RS.RecordingStore(ws, idx, instance_id="fails")
        # Pre-existing target is never overwritten or merged.
        d1, _, _ = ready_draft(store, 5)
        sr1 = store.save_draft(d1.draft_id, parent, "实验记录")
        assert sr1.ok
        t1 = Path(sr1.target_path)
        before_t1 = tree_snapshot_mtime(t1)
        d2, _, _ = ready_draft(store, 6)
        cf = store.save_draft(d2.draft_id, parent, "实验记录")
        assert not cf.ok and cf.status == "conflict" and cf.code == "name_conflict" and cf.conflict
        assert cf.suggested_name and cf.suggested_name != "实验记录"
        assert tree_snapshot_mtime(t1) == before_t1
        assert store.load_draft(d2.draft_id).state == RS.STATE_READY
        assert staging_leftovers(parent) == []
        assert len(store.read_recent_index().entries) == 1
        sr2 = store.save_draft(d2.draft_id, parent, cf.suggested_name)
        assert sr2.ok and Path(sr2.target_path).is_dir() and len(store.read_recent_index().entries) == 2
        # Read-only parent stand-in.
        d3, _, _ = ready_draft(store, 4)
        store.hooks.writable = lambda p: False
        ro = store.save_draft(d3.draft_id, parent, "只读目标")
        assert not ro.ok and ro.status == "invalid_target" and ro.code == "parent_not_writable"
        assert not (parent / "只读目标").exists() and staging_leftovers(parent) == []
        assert store.load_draft(d3.draft_id).state == RS.STATE_READY
        store.hooks.writable = None
        assert store.save_draft(d3.draft_id, parent, "只读目标").ok
        # Missing parent (removable drive disconnected stand-in) keeps draft retryable.
        d4, _, _ = ready_draft(store, 3)
        mp = store.save_draft(d4.draft_id, root / "disconnected_drive", "断开目标")
        assert not mp.ok and mp.code == "parent_missing" and store.load_draft(d4.draft_id).state == RS.STATE_READY
        assert store.save_draft(d4.draft_id, parent, "断开目标").ok
        # Disk full preflight stand-in.
        d5, _, _ = ready_draft(store, 5)
        store.hooks.free_bytes = lambda p: 0
        sp = store.save_draft(d5.draft_id, parent, "空间不足")
        assert not sp.ok and sp.code == "insufficient_space" and sp.details.get("free_bytes") == 0
        assert not (parent / "空间不足").exists() and staging_leftovers(parent) == []
        assert store.load_draft(d5.draft_id).state == RS.STATE_READY
        store.hooks.free_bytes = None
        assert store.save_draft(d5.draft_id, parent, "空间不足").ok
        # Disk full during copy (partial file) -> failure keeps draft, cleans staging, retry succeeds.
        d6, _, _ = ready_draft(store, 5)
        store.hooks.copy_file = copy_enospc_on("frames.bin")
        sc = store.save_draft(d6.draft_id, parent, "复制中磁盘满")
        assert not sc.ok and sc.code == "insufficient_space", sc.to_dict()
        assert not (parent / "复制中磁盘满").exists() and staging_leftovers(parent) == []
        assert store.load_draft(d6.draft_id).state == RS.STATE_READY
        store.hooks.copy_file = None
        assert store.save_draft(d6.draft_id, parent, "复制中磁盘满").ok
        # Parent is a file; then retry to a valid directory.
        d7, _, _ = ready_draft(store, 3)
        nf = root / "plain_file.txt"
        nf.write_text("not a directory", encoding="utf-8")
        ns = store.save_draft(d7.draft_id, nf, "文件父目录")
        assert not ns.ok and ns.code == "parent_not_directory"
        assert store.save_draft(d7.draft_id, parent, "文件父目录").ok
        # A parent that already is a record is never treated as the new record; child added, parent intact.
        old_record = parent / "旧记录"
        old_record.mkdir()
        (old_record / "manifest.json").write_text('{"schema": "arrayreader.recording/1"}', encoding="utf-8")
        (old_record / "keep.txt").write_text("old data", encoding="utf-8")
        old_before = tree_snapshot(old_record)
        d8, _, _ = ready_draft(store, 3)
        sr8 = store.save_draft(d8.draft_id, old_record, "子记录")
        assert sr8.ok and Path(sr8.target_path).parent == old_record
        old_after = tree_snapshot(old_record)
        for rel, val in old_before.items():
            assert old_after[rel] == val, rel
        added = set(old_after) - set(old_before)
        assert added and all(rel == "子记录" or rel.startswith("子记录/") for rel in added), sorted(added)
        assert (old_record / "keep.txt").read_text(encoding="utf-8") == "old data"
        assert staging_leftovers(parent) == [] and staging_leftovers(old_record) == []
        store.close()
    return {"conflict": True, "readonly": True, "space_preflight": True, "copy_enospc": True,
            "parent_file": True, "parent_not_record": True}


# ---------------------------------------------------------------------------
# 6. Cross-volume stand-in | ZH: 跨卷替身
# ---------------------------------------------------------------------------
def test_cross_volume_standin_and_failure():
    with td("wb07_xvol_") as t:
        root = Path(t)
        ws = root / "volA" / "ws"
        parent = root / "volB" / "records"
        parent.mkdir(parents=True)
        idx = root / "recent.json"

        def volume_of(p):
            parts = Path(p).parts
            return "volB" if "volB" in parts else "volA"

        hooks = RS.StoreHooks(volume_of=volume_of)
        store = RS.RecordingStore(ws, idx, instance_id="xvol", hooks=hooks)
        d1, _, _ = ready_draft(store, 5)
        sr = store.save_draft(d1.draft_id, parent, "跨卷保存")
        assert sr.ok and sr.mode == "cross_volume", sr.to_dict()
        assert sr.details.get("volume", {}).get("source") == "volA" and sr.details.get("volume", {}).get("target") == "volB"
        target1 = Path(sr.target_path)
        info = inspect_saved(target1)
        assert info["n"] == 5 and info["integrity"]["ok"] and info["status"] == "complete"
        assert target_files(target1) == ["frames.bin", "index.jsonl", "manifest.json", "store.json", "temps.jsonl"]
        # Cross-volume copy fails midway: no formal target, staging cleaned, draft stays retryable.
        d2, _, _ = ready_draft(store, 6)
        hooks.copy_file = copy_enospc_on("index.jsonl")
        bad = store.save_draft(d2.draft_id, parent, "跨卷失败重试")
        assert not bad.ok and bad.code == "insufficient_space", bad.to_dict()
        assert not (parent / "跨卷失败重试").exists() and staging_leftovers(parent) == []
        assert store.load_draft(d2.draft_id).state == RS.STATE_READY
        hooks.copy_file = None
        ok = store.save_draft(d2.draft_id, parent, "跨卷失败重试")
        assert ok.ok and ok.mode == "cross_volume" and inspect_saved(ok.target_path)["n"] == 6
        # Auto-detected same-volume path for a normal local temp dir.
        plain = RS.RecordingStore(root / "ws", root / "recent2.json", instance_id="samevol")
        d3, _, _ = ready_draft(plain, 4)
        same = plain.save_draft(d3.draft_id, root, "同卷保存")
        assert same.ok and same.mode == "same_volume" and inspect_saved(same.target_path)["n"] == 4
        plain.close()
        store.close()
    return {"cross_volume_success": True, "cross_volume_failure_retry": True, "same_volume": True}


# ---------------------------------------------------------------------------
# 7. Two instances & same-name concurrency | ZH: 两实例并发与同名并发
# ---------------------------------------------------------------------------
def test_two_instances_and_same_name_concurrency():
    with td("wb07_conc_") as t:
        root = Path(t)
        # --- Part A: two live instances; running instance draft is never treated as crashed ---
        ws, idx = root / "wsA", root / "recentA.json"
        a = RS.RecordingStore(ws, idx, instance_id="inst-A")
        b = RS.RecordingStore(ws, idx, instance_id="inst-B")
        c = RS.RecordingStore(ws, idx, instance_id="inst-C")
        da, wa = new_draft_writer(a, 6, close=False)
        db, wb = new_draft_writer(b, 6, close=False)
        infos = {i.draft_id: i for i in c.scan_drafts()}
        assert infos[da.draft_id].state == RS.STATE_RECORDING and infos[da.draft_id].owner_live is True
        assert infos[db.draft_id].state == RS.STATE_RECORDING and infos[db.draft_id].owner_live is True
        rec_none = c.recover_crashed_drafts()
        assert rec_none.recovered == [] and len(rec_none.skipped) == 2, rec_none.to_dict()
        assert read_json(ws / "meta" / f"{da.draft_id}.json")["recovered_to"] == ""
        assert read_json(ws / "meta" / f"{db.draft_id}.json")["recovered_to"] == ""
        # Other live instance cannot discard/save another instance's draft.
        x = c.discard_draft(db.draft_id, confirm=True)
        assert not x.ok and x.code == "instance_alive"
        x2 = a.discard_draft(db.draft_id, confirm=True)
        assert not x2.ok and x2.code == "instance_alive"
        assert (ws / "drafts" / db.draft_id).exists() and (ws / "drafts" / da.draft_id).exists()
        # A finishes normally; B crashes (dead owner).
        wa.close("stopped")
        fa = a.finalize_draft(da.draft_id, writer=wa)
        assert fa.ok and fa.state == RS.STATE_READY
        snap_a_ready = tree_snapshot(ws / "drafts" / da.draft_id)
        simulate_crash(wb)
        b.close()
        infos2 = {i.draft_id: i for i in c.scan_drafts()}
        assert infos2[da.draft_id].state == RS.STATE_READY and infos2[da.draft_id].owner_live is True
        assert infos2[db.draft_id].state == RS.STATE_INTERRUPTED and infos2[db.draft_id].owner_live is False
        assert infos2[db.draft_id].recoverable_frames == 6
        # C still cannot discard A's live draft.
        x3 = c.discard_draft(da.draft_id, confirm=True)
        assert not x3.ok and x3.code == "instance_alive"
        rr = c.recover_crashed_drafts()
        recovered_ids = [r.draft_id for r in rr.recovered]
        assert recovered_ids == [db.draft_id], (recovered_ids, rr.to_dict())
        assert all(getattr(s, "draft_id", None) != da.draft_id for s in rr.recovered)
        assert tree_snapshot(ws / "drafts" / da.draft_id) == snap_a_ready, "live instance's ready draft must stay untouched"
        # A can clean its own draft.
        assert a.discard_draft(da.draft_id, confirm=True).ok
        c.close(); a.close()
        # --- Part B: same-name concurrent save ---
        ws2, idx2 = root / "wsB", root / "recentB.json"
        p1 = RS.RecordingStore(ws2, idx2, instance_id="race-A")
        p2 = RS.RecordingStore(ws2, idx2, instance_id="race-B")
        da2, _, _ = ready_draft(p1, 9)
        db2, _, _ = ready_draft(p2, 11)
        pdir = root / "same_name_parent"
        pdir.mkdir()
        barrier = threading.Barrier(2)
        results: dict = {}

        def worker(tag, store, draft):
            barrier.wait(timeout=10)
            results[tag] = store.save_draft(draft.draft_id, pdir, "同名并发记录")

        ta = threading.Thread(target=worker, args=("A", p1, da2))
        tb = threading.Thread(target=worker, args=("B", p2, db2))
        ta.start(); tb.start(); ta.join(timeout=30); tb.join(timeout=30)
        assert not ta.is_alive() and not tb.is_alive()
        assert set(results) == {"A", "B"}, results
        winners = [k for k, v in results.items() if v.ok]
        losers = [k for k, v in results.items() if not v.ok]
        assert len(winners) == 1 and len(losers) == 1, {k: v.to_dict() for k, v in results.items()}
        win, lose = winners[0], losers[0]
        assert results[win].status == "saved" and results[lose].status == "conflict" and results[lose].code == "name_conflict"
        target = pdir / "同名并发记录"
        assert [p.name for p in pdir.iterdir()] == ["同名并发记录"], [p.name for p in pdir.iterdir()]
        prov = read_json(target / "store.json")
        winner_draft = da2 if win == "A" else db2
        loser_draft = db2 if win == "A" else da2
        winner_store = p1 if win == "A" else p2
        loser_store = p2 if win == "A" else p1
        assert prov["draft_id"] == winner_draft.draft_id and prov["incomplete"] is False
        assert winner_store.load_draft(winner_draft.draft_id).state == RS.STATE_SAVED
        assert loser_store.load_draft(loser_draft.draft_id).state == RS.STATE_READY
        assert hashlib.sha256((target / "frames.bin").read_bytes()).hexdigest() == hashlib.sha256(
            (ws2 / "drafts" / winner_draft.draft_id / "frames.bin").read_bytes()).hexdigest()
        info = inspect_saved(target)
        assert info["n"] == (9 if win == "A" else 11) and info["integrity"]["ok"]
        entries = p1.read_recent_index().entries
        assert len(entries) == 1 and entries[0]["path"] == str(target), entries
        # Loser draft still intact (frames) and can be retried to a free name.
        assert (ws2 / "drafts" / loser_draft.draft_id / "frames.bin").is_file()
        retry = loser_store.save_draft(loser_draft.draft_id, pdir, "同名并发记录_败者重试")
        assert retry.ok and len(p1.read_recent_index().entries) == 2
        p1.close(); p2.close()
    return {"live_drafts_not_crashed": True, "cross_instance_discard_blocked": True,
            "same_name_single_winner": True, "loser_retry": True}


# ---------------------------------------------------------------------------
# 8. Index etag / clear / concurrency / failure retry | ZH: 索引冲突、清空、并发与失败重试
# ---------------------------------------------------------------------------
def test_index_etag_clear_concurrency_and_failure_retry():
    with td("wb07_idx_") as t:
        root = Path(t)
        ws, idx = root / "ws", root / "recent.json"
        store = RS.RecordingStore(ws, idx, instance_id="idx-main")
        legacy_dir = root / "legacy"
        legacy_dir.mkdir()
        rec0 = make_legacy_record(legacy_dir / "legacy_0", 3, 0)
        rec1 = make_legacy_record(legacy_dir / "legacy_1", 4, 1)
        parent = root / "records"
        parent.mkdir()
        d1, _, _ = ready_draft(store, 4)
        d2, _, _ = ready_draft(store, 5)
        r1 = store.save_draft(d1.draft_id, parent, "记录一")
        r2 = store.save_draft(d2.draft_id, parent, "记录二")
        assert r1.ok and r2.ok
        t1, t2 = Path(r1.target_path), Path(r2.target_path)
        snap0 = store.read_recent_index()
        assert len(snap0.entries) == 2 and snap0.etag.startswith("sha256:") and snap0.revision >= 2
        op = store.open_record(rec0)
        assert op.ok and op.added_to_recent and op.index_status == "synced"
        snap1 = store.read_recent_index()
        assert len(snap1.entries) == 3 and snap1.etag != snap0.etag
        # Stale etag conflict for add/remove/clear; nothing changes on conflict.
        stale_add = store.add_recent(rec1, expected_etag=snap0.etag)
        assert not stale_add.ok and stale_add.code == "etag_conflict" and stale_add.current_etag == snap1.etag
        stale_rm = store.remove_recent(rec0, expected_etag=snap0.etag)
        assert not stale_rm.ok and stale_rm.code == "etag_conflict"
        stale_clr = store.clear_recent(expected_etag=snap0.etag)
        assert not stale_clr.ok and stale_clr.code == "etag_conflict"
        assert len(store.read_recent_index().entries) == 3
        # Remove only affects the index; file stays.
        snap = store.read_recent_index()
        rm = store.remove_recent(rec0, expected_etag=snap.etag)
        assert rm.ok and len(rm.entries) == 2 and rec0.is_dir()
        # Concurrent opens through two index users: both entries land, valid JSON, no temp leftovers.
        sa = RS.RecordingStore(ws, idx, instance_id="idx-A")
        sb = RS.RecordingStore(ws, idx, instance_id="idx-B")
        rev_before = store.read_recent_index().revision
        barrier = threading.Barrier(2)
        outs = {}

        def opener(tag, s, path):
            barrier.wait(timeout=10)
            outs[tag] = s.open_record(path)

        ta = threading.Thread(target=opener, args=("A", sa, rec0))
        tb = threading.Thread(target=opener, args=("B", sb, rec1))
        ta.start(); tb.start(); ta.join(timeout=30); tb.join(timeout=30)
        assert outs["A"].ok and outs["A"].added_to_recent and outs["B"].ok and outs["B"].added_to_recent, {k: v.to_dict() for k, v in outs.items()}
        snap2 = store.read_recent_index()
        assert len(snap2.entries) == 4 and snap2.revision == rev_before + 2, (len(snap2.entries), snap2.revision, rev_before)
        assert {e["path"] for e in snap2.entries} == {str(t1), str(t2), str(rec0), str(rec1)}
        assert not [p.name for p in root.iterdir() if p.name.startswith(".recent.json.") and p.name.endswith(".tmp")]
        # Clear only clears the index; record directories and legacy files stay intact.
        rec_trees = {"t1": tree_snapshot(t1), "t2": tree_snapshot(t2), "legacy": tree_snapshot(legacy_dir)}
        clr = store.clear_recent(expected_etag=snap2.etag)
        assert clr.ok and clr.entries == [] and store.read_recent_index().entries == []
        assert idx.is_file() and read_json(idx)["entries"] == []
        assert tree_snapshot(t1) == rec_trees["t1"] and tree_snapshot(t2) == rec_trees["t2"] and tree_snapshot(legacy_dir) == rec_trees["legacy"]
        # After clear, explicit open re-adds only that entry.
        op2 = store.open_record(t2)
        assert op2.ok and op2.added_to_recent and len(store.read_recent_index().entries) == 1
        assert store.read_recent_index().entries[0]["path"] == str(t2)
        assert store.clear_recent().ok and store.read_recent_index().entries == []
        sa.close(); sb.close(); store.close()
        # --- Part B: index failure -> saved_index_pending -> retry without recopy ---
        wsB, idxB = root / "wsB", root / "recentB.json"
        parentB = root / "recordsB"
        parentB.mkdir()
        bad_index = root / "bad_index_dir"
        bad_index.mkdir()
        owner = RS.RecordingStore(wsB, bad_index, instance_id="idx-bad-owner")
        db1, _, _ = ready_draft(owner, 5)
        db2, _, _ = ready_draft(owner, 7)
        sb1 = owner.save_draft(db1.draft_id, parentB, "索引待重试一")
        sb2 = owner.save_draft(db2.draft_id, parentB, "索引待重试二")
        for res, did in ((sb1, db1.draft_id), (sb2, db2.draft_id)):
            assert res.ok and res.status == "saved_index_pending" and res.index_pending and res.index_status == "pending", res.to_dict()
            assert res.target_path and not res.index_error == ""
            assert Path(res.target_path).is_dir() and inspect_saved(res.target_path)["integrity"]["ok"]
            meta = read_json(wsB / "meta" / f"{did}.json")
            assert meta["state"] == "saved" and meta["index_state"] == "pending" and meta["saved_path"] == res.target_path
        owner.close()
        tgt1, tgt2 = Path(sb1.target_path), Path(sb2.target_path)
        t1_before, t2_before = tree_snapshot_mtime(tgt1), tree_snapshot_mtime(tgt2)
        good = RS.RecordingStore(wsB, idxB, instance_id="idx-good", hooks=RS.StoreHooks(copy_file=copy_fail_guard))
        rt1 = good.retry_recent_index(db1.draft_id)
        assert rt1.ok and db1.draft_id in rt1.synced and rt1.pending == [], rt1.to_dict()
        assert [e["name"] for e in good.read_recent_index().entries] == ["索引待重试一"]
        rt1b = good.retry_recent_index(db1.draft_id)
        assert rt1b.ok and rt1b.code == "already_synced" and len(good.read_recent_index().entries) == 1
        assert tree_snapshot_mtime(tgt1) == t1_before and tree_snapshot_mtime(tgt2) == t2_before
        # Cleanup before index retry: draft dir reclaimed, metadata retained for retry; target untouched.
        cl = good.cleanup_saved_drafts()
        assert cl.ok and db1.draft_id in cl.removed_drafts and db1.draft_id in cl.removed_meta
        assert db2.draft_id in cl.removed_drafts and db2.draft_id in cl.kept_meta_pending
        assert not (wsB / "drafts" / db1.draft_id).exists() and not (wsB / "drafts" / db2.draft_id).exists()
        assert (wsB / "meta" / f"{db2.draft_id}.json").is_file()
        assert tree_snapshot_mtime(tgt1) == t1_before and tree_snapshot_mtime(tgt2) == t2_before
        rt2 = good.retry_recent_index(db2.draft_id)
        assert rt2.ok and db2.draft_id in rt2.synced, rt2.to_dict()
        assert len(good.read_recent_index().entries) == 2 and tree_snapshot_mtime(tgt2) == t2_before
        assert not (wsB / "meta" / f"{db2.draft_id}.json").exists(), "cleaned draft metadata removed after index sync"
        rt_none = good.retry_recent_index()
        assert rt_none.ok and rt_none.code == "nothing_to_retry"
        good.close()
        # --- Part C: save-as index failure retried via pending ledger, no recopy ---
        wsC, parentC = root / "wsC", root / "recordsC"
        parentC.mkdir()
        badC = root / "bad_index_C"
        badC.mkdir()
        src_record = make_legacy_record(root / "legacy_for_saveas" / "source", 5, 4)
        src_before = tree_snapshot_mtime(src_record)
        sb = RS.RecordingStore(wsC, badC, instance_id="as-bad")
        sa = sb.save_as(src_record, parentC, "另存索引待重试")
        assert sa.ok and sa.status == "saved_index_pending" and sa.index_pending and Path(sa.target_path).is_dir()
        assert tree_snapshot_mtime(src_record) == src_before
        ledger = list((wsC / "pending_index").glob("*.json")) if (wsC / "pending_index").exists() else []
        assert len(ledger) == 1, ledger
        target_as = Path(sa.target_path)
        tas_before = tree_snapshot_mtime(target_as)
        sb.close()
        goodC = RS.RecordingStore(wsC, root / "recentC.json", instance_id="as-good", hooks=RS.StoreHooks(copy_file=copy_fail_guard))
        rt = goodC.retry_recent_index()
        assert rt.ok and rt.synced and rt.pending == [], rt.to_dict()
        assert [e["name"] for e in goodC.read_recent_index().entries] == ["另存索引待重试"]
        assert tree_snapshot_mtime(target_as) == tas_before and tree_snapshot_mtime(src_record) == src_before
        assert not list((wsC / "pending_index").glob("*.json"))
        rt2 = goodC.retry_recent_index()
        assert rt2.ok and rt2.code == "nothing_to_retry" and len(goodC.read_recent_index().entries) == 1
        goodC.close()
        # --- Part D: corrupt index -> pending; clear repairs index; open_record index failure stays readable ---
        wsD, parentD = root / "wsD", root / "recordsD"
        parentD.mkdir()
        corrupt = root / "recent_corrupt.json"
        corrupt.write_text("{broken json", encoding="utf-8")
        sCor = RS.RecordingStore(wsD, corrupt, instance_id="idx-corrupt")
        bad_snap = sCor.read_recent_index(strict=False)
        assert bad_snap.corrupt and bad_snap.entries == [] and bad_snap.error
        try:
            sCor.read_recent_index(strict=True)
            raise AssertionError("strict read should raise on corrupt index")
        except RS.IndexReadError:
            pass
        dcor, _, _ = ready_draft(sCor, 3)
        srcor = sCor.save_draft(dcor.draft_id, parentD, "损坏索引待重试")
        assert srcor.ok and srcor.status == "saved_index_pending" and srcor.index_pending, srcor.to_dict()
        tcor = Path(srcor.target_path)
        tcor_before = tree_snapshot_mtime(tcor)
        assert sCor.clear_recent().ok and sCor.read_recent_index().entries == []
        rtcor = sCor.retry_recent_index(dcor.draft_id)
        assert rtcor.ok and [e["name"] for e in sCor.read_recent_index().entries] == ["损坏索引待重试"], rtcor.to_dict()
        assert tree_snapshot_mtime(tcor) == tcor_before
        # open_record with an unwritable index path: record still opens read-only; index pending reported.
        bad_open_index = root / "bad_open_index"
        bad_open_index.mkdir()
        sOpen = RS.RecordingStore(root / "wsE", bad_open_index, instance_id="idx-open-bad")
        legacy_open = make_legacy_record(root / "legacy_open" / "rec", 4, 9)
        legacy_before = tree_snapshot_mtime(legacy_open)
        opr = sOpen.open_record(legacy_open)
        assert opr.ok and opr.read_only and opr.index_pending and not opr.added_to_recent and opr.index_error, opr.to_dict()
        assert opr.summary["frames"] == 4 and tree_snapshot_mtime(legacy_open) == legacy_before
        sOpen.close(); sCor.close()
    return {"etag_conflict": True, "index_concurrency": True, "clear_only_index": True,
            "index_pending_retry": True, "no_recopy": True, "saveas_ledger_retry": True}


# ---------------------------------------------------------------------------
# 9. Save-as | ZH: 另存为
# ---------------------------------------------------------------------------
def test_save_as_preserves_original():
    with td("wb07_as_") as t:
        root = Path(t)
        ws, idx = root / "ws", root / "recent.json"
        parent = root / "records"
        parent.mkdir()
        store = RS.RecordingStore(ws, idx, instance_id="as")
        d, _, _ = ready_draft(store, 7, temps=1)
        sr = store.save_draft(d.draft_id, parent, "原始记录")
        assert sr.ok
        original = Path(sr.target_path)
        orig_snap = tree_snapshot_mtime(original)
        orig_prov = read_json(original / "store.json")
        sa = store.save_as(original, parent, "原始记录_副本")
        assert sa.ok and sa.status == "saved" and sa.mode in ("same_volume", "cross_volume"), sa.to_dict()
        copy = Path(sa.target_path)
        assert tree_snapshot_mtime(original) == orig_snap, "save-as must not modify the original"
        for fname in ("manifest.json", "frames.bin", "index.jsonl", "temps.jsonl"):
            assert (original / fname).read_bytes() == (copy / fname).read_bytes(), fname
        prov = read_json(copy / "store.json")
        assert prov["operation"] == "save_as" and prov["source_path"] == str(original)
        assert prov["recording_id"] != orig_prov["recording_id"]
        assert prov["source_recording_id"] == orig_prov["recording_id"]
        assert inspect_saved(copy)["n"] == 7 and inspect_saved(copy)["integrity"]["ok"]
        entries = store.read_recent_index().entries
        assert {e["name"] for e in entries} == {"原始记录", "原始记录_副本"} and len(entries) == 2
        # Cannot overwrite original or any existing target.
        cf = store.save_as(original, parent, "原始记录")
        assert not cf.ok and cf.status == "conflict" and cf.code == "name_conflict"
        assert tree_snapshot_mtime(original) == orig_snap and len(store.read_recent_index().entries) == 2
        # Save-as directly from an unsaved ready draft becomes that draft's explicit save.
        dd, _, _ = ready_draft(store, 4)
        sd = store.save_as(dd.draft_id, parent, "草稿另存")
        assert sd.ok and store.load_draft(dd.draft_id).state == RS.STATE_SAVED
        target3 = Path(sd.target_path)
        assert store.load_draft(dd.draft_id).saved_path == str(target3)
        snap3 = tree_snapshot_mtime(target3)
        # Save-as from an already saved draft copies its saved record and leaves the draft path alone.
        sd2 = store.save_as(dd.draft_id, parent, "草稿再另存")
        assert sd2.ok and store.load_draft(dd.draft_id).saved_path == str(target3)
        assert tree_snapshot_mtime(target3) == snap3
        assert (Path(sd2.target_path) / "frames.bin").read_bytes() == (target3 / "frames.bin").read_bytes()
        assert len(store.read_recent_index().entries) == 4
        store.close()
    return {"original_untouched": True, "copy_verified": True, "no_overwrite": True,
            "draft_save_as": True, "saved_draft_save_as": True}


# ---------------------------------------------------------------------------
# 10. History discovery & explicit import (read-only) | ZH: 历史发现、显式导入与只读
# ---------------------------------------------------------------------------
def test_history_discovery_and_import_read_only():
    with td("wb07_hist_") as t:
        root = Path(t)
        ws, idx = root / "ws", root / "recent.json"
        old_root = root / "old_records"
        old_root.mkdir()
        paths = [make_legacy_record(old_root / f"rec_{i}", 4 + i, i) for i in range(7)]
        outside = root / "outside"
        outside.mkdir()
        (outside / "sentinel.txt").write_text("do not touch", encoding="utf-8")
        old_snap = tree_snapshot_mtime(old_root)
        outside_snap = tree_snapshot_mtime(outside)
        store = RS.RecordingStore(ws, idx, instance_id="hist")
        # Startup / scan / discovery never import or modify old directories.
        assert store.read_recent_index().entries == []
        assert store.scan_drafts() == []
        scan = store.discover_history(old_root)
        assert scan.candidates and len(scan.candidates) == 7, len(scan.candidates)
        assert all(c.valid and c.source == "sim" and c.frames == 4 + i for i, c in enumerate(scan.candidates)), [(c.name, c.valid, c.error) for c in scan.candidates]
        assert store.read_recent_index().entries == [], "discovery must not auto-import"
        assert tree_snapshot_mtime(old_root) == old_snap
        # Explicit open adds only that one record; source remains byte-identical.
        op = store.open_record(paths[0])
        assert op.ok and op.added_to_recent and op.read_only
        entries = store.read_recent_index().entries
        assert [e["path"] for e in entries] == [str(paths[0])] and entries[0]["origin"] == "opened"
        assert tree_snapshot_mtime(old_root) == old_snap
        op_again = store.open_record(paths[0])
        assert op_again.ok and len(store.read_recent_index().entries) == 1
        # Import only the explicitly selected items.
        imp = store.import_history([paths[1], paths[3], paths[5]])
        assert imp.ok and sorted(imp.imported) == sorted(str(paths[i]) for i in (1, 3, 5)), imp.to_dict()
        ent = store.read_recent_index().entries
        assert {Path(e["path"]).name for e in ent} == {"rec_0", "rec_1", "rec_3", "rec_5"}, [e["name"] for e in ent]
        assert all(e["origin"] in ("opened", "imported") for e in ent)
        assert tree_snapshot_mtime(old_root) == old_snap, "import must not modify old directories"
        # Invalid selection is skipped; nothing added.
        bad = store.import_history([root / "no_such_record"])
        assert not bad.ok and bad.code == "no_valid_records" and bad.imported == [] and bad.skipped
        assert len(store.read_recent_index().entries) == 4
        # Simulation legacy records are user data: not auto-cleaned; clear index leaves files.
        cl = store.clear_recent()
        assert cl.ok and store.read_recent_index().entries == []
        assert all(p.is_dir() and (p / "manifest.json").is_file() for p in paths)
        assert tree_snapshot_mtime(old_root) == old_snap
        assert tree_snapshot_mtime(outside) == outside_snap
        # After clearing, explicit open still works from the original location.
        op2 = store.open_record(paths[6])
        assert op2.ok and [e["path"] for e in store.read_recent_index().entries] == [str(paths[6])]
        # Draft workspace is not a legacy/formal source.
        bad_open = store.open_record(ws / "drafts")
        assert not bad_open.ok
        assert tree_snapshot_mtime(old_root) == old_snap
        store.close()
    return {"legacy_count": 7, "auto_imported": 0, "opened_one": True, "imported_selected": 3,
            "old_tree_unchanged": True, "clear_keeps_files": True}


# ---------------------------------------------------------------------------
# 11. Crash recovery / incomplete save / post-publish dedupe | ZH: 崩溃恢复、不完整保存与发布后去重
# ---------------------------------------------------------------------------
def test_crash_recovery_incomplete_and_dedupe():
    with td("wb07_crash_") as t:
        root = Path(t)
        ws, idx = root / "ws", root / "recent.json"
        parent = root / "records"
        parent.mkdir()
        stores = []
        live_w = None
        try:
            dead = RS.RecordingStore(ws, idx, instance_id="crash-dead", pid=999999)
            stores.append(dead)
            dd, wd = new_draft_writer(dead, 40, close=False)
            simulate_crash(wd)
            ddir = Path(dd.directory)
            # Append an unindexed partial frame tail and a partial index line (realistic crash residue).
            with open(ddir / "frames.bin", "ab") as fh:
                fh.write(b"\xa5\x5a\x00")
            with open(ddir / "index.jsonl", "a", encoding="utf-8") as fh:
                fh.write('{"i": 40, "offset":')
            raw_before = tree_snapshot(ddir)
            dead.close()
            live = RS.RecordingStore(ws, idx, instance_id="crash-live")
            stores.append(live)
            dl, live_w = new_draft_writer(live, 10, close=False)
            live_before = tree_snapshot(ws / "drafts" / dl.draft_id)
            scan = RS.RecordingStore(ws, idx, instance_id="crash-scan")
            stores.append(scan)
            infos = {i.draft_id: i for i in scan.scan_drafts()}
            dead_info = infos[dd.draft_id]
            live_info = infos[dl.draft_id]
            assert dead_info.state == RS.STATE_INTERRUPTED and dead_info.owner_live is False
            assert dead_info.frames == 40 and dead_info.recoverable_frames == 40 and dead_info.recoverable_prefix is True
            assert live_info.state == RS.STATE_RECORDING and live_info.owner_live is True
            assert tree_snapshot(ddir) == raw_before, "scan must be read-only"
            # Recovery scan recovers only the dead instance, never the live one.
            rec = scan.recover_crashed_drafts()
            assert rec.ok and [r.draft_id for r in rec.recovered] == [dd.draft_id], rec.to_dict()
            assert any(s.get("draft_id") == dl.draft_id and s.get("code") == "instance_alive" for s in rec.skipped), rec.skipped
            rr = rec.recovered[0]
            assert rr.ok and rr.code == "recovered" and rr.frames == 40 and rr.prefix_frames == 40 and rr.trailing_bytes == 3
            assert rr.original_preserved and rr.recovered_draft_id
            assert tree_snapshot(ddir) == raw_before, "original draft files must stay untouched after recovery"
            assert tree_snapshot(ws / "drafts" / dl.draft_id) == live_before, "live draft files must stay untouched"
            rid = rr.recovered_draft_id
            rdir = ws / "drafts" / rid
            rmeta = read_json(ws / "meta" / f"{rid}.json")
            assert rmeta["state"] == RS.STATE_INTERRUPTED and rmeta["incomplete"] is True and rmeta["recovered_from"] == dd.draft_id
            assert rmeta["frames"] == 40 and rmeta["recoverable_frames"] == 40
            rman = read_json(rdir / "manifest.json")
            assert rman["status"] == "incomplete" and rman["recovery"]["in_progress"] is False
            assert rman["recovery"]["incomplete"] is True and rman["counts"]["frames"] == 40
            assert (rdir / "frames.bin").stat().st_size == 40 * (16 + 32 + 2), (rdir / "frames.bin").stat().st_size
            assert len((rdir / "index.jsonl").read_text(encoding="utf-8").splitlines()) == 40
            rinfo = inspect_saved(rdir)
            assert rinfo["n"] == 40 and rinfo["incomplete"] is True and rinfo["integrity"]["ok"]
            # Idempotent recovery: same recovered id, no duplicate draft directories.
            dirs_before = sorted(p.name for p in (ws / "drafts").iterdir())
            rr2 = scan.recover_draft(dd.draft_id)
            assert rr2.ok and rr2.code == "already_recovered" and rr2.recovered_draft_id == rid
            assert sorted(p.name for p in (ws / "drafts").iterdir()) == dirs_before
            # Interrupted draft cannot be saved normally; explicit allow_incomplete publishes marked-incomplete data.
            bad = scan.save_draft(rid, parent, "崩溃恢复_不完整")
            assert not bad.ok and bad.code == "draft_interrupted" and not (parent / "崩溃恢复_不完整").exists()
            ok = scan.save_draft(rid, parent, "崩溃恢复_不完整", allow_incomplete=True)
            assert ok.ok and ok.status == "saved" and ok.frames == 40, ok.to_dict()
            target = Path(ok.target_path)
            tm = read_json(target / "manifest.json")
            tp = read_json(target / "store.json")
            assert tm["status"] == "incomplete" and tm["counts"]["frames"] == 40 and tm["recovery"]["recovered_from"] == dd.draft_id
            assert tp["incomplete"] is True and tp["recovered_from"] == dd.draft_id
            assert target_files(target) == ["frames.bin", "index.jsonl", "manifest.json", "store.json", "temps.jsonl"]
            tinfo = inspect_saved(target)
            assert tinfo["n"] == 40 and tinfo["incomplete"] is True and tinfo["integrity"]["ok"]
            assert scan.read_recent_index().entries[0]["incomplete"] is True
            # Save-as from an incomplete published record preserves the incomplete marker and original.
            t_before = tree_snapshot_mtime(target)
            sa = scan.save_as(target, parent, "崩溃恢复_不完整副本")
            assert sa.ok and Path(sa.target_path).is_dir() and tree_snapshot_mtime(target) == t_before
            assert read_json(Path(sa.target_path) / "manifest.json")["status"] == "incomplete"
            assert read_json(Path(sa.target_path) / "store.json")["incomplete"] is True
            assert inspect_saved(sa.target_path)["incomplete"] is True
            # Crash before any frame: zero content -> empty draft, no empty formal record; explicit discard works.
            zd = RS.RecordingStore(ws, idx, instance_id="crash-zero", pid=999999)
            stores.append(zd)
            dz, wz = new_draft_writer(zd, 0, close=False)
            simulate_crash(wz)
            zd.close()
            zinfo = next(i for i in scan.scan_drafts() if i.draft_id == dz.draft_id)
            assert zinfo.state == RS.STATE_EMPTY and zinfo.recoverable_frames == 0, zinfo.to_dict()
            zrec = scan.recover_draft(dz.draft_id)
            assert not zrec.ok and zrec.code == "no_recoverable_frames"
            assert scan.discard_draft(dz.draft_id, confirm=True).ok
            assert tree_snapshot(ws / "drafts" / dl.draft_id) == live_before
        finally:
            close_writer(live_w)
            for s in stores:
                try:
                    s.close()
                except Exception:
                    pass
        # --- Post-publish crash before sidecar metadata update: dedupe by recording_id, no recopy ---
        ws2, idx2 = root / "wsDedupe", root / "recentDedupe.json"
        parent2 = root / "recordsDedupe"
        parent2.mkdir()
        sA = RS.RecordingStore(ws2, idx2, instance_id="dedupe-A")
        dd, _, _ = ready_draft(sA, 6)
        sr = sA.save_draft(dd.draft_id, parent2, "发布后崩溃去重")
        assert sr.ok
        target = Path(sr.target_path)
        target_before = tree_snapshot_mtime(target)
        mpath = ws2 / "meta" / f"{dd.draft_id}.json"
        meta = read_json(mpath)
        rec_id = meta["recording_id"]
        assert rec_id == read_json(target / "store.json")["recording_id"]
        meta.update({"state": "saving", "saved_path": "", "saved_utc": "", "index_state": "",
                     "last_publish": {"state": "saving", "target": str(target), "operation": "save",
                                      "recording_id": rec_id, "incomplete": False}})
        mpath.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
        sA.clear_recent()
        sA.close()
        sB = RS.RecordingStore(ws2, idx2, instance_id="dedupe-B")
        assert sB.read_recent_index().entries == []
        assert all(i.draft_id != dd.draft_id for i in sB.scan_drafts()), "published crash must not reappear as pending draft"
        with_saved = {i.draft_id: i for i in sB.scan_drafts(include_saved=True)}
        assert with_saved[dd.draft_id].state == RS.STATE_SAVED
        assert with_saved[dd.draft_id].saved_path == str(target)
        assert with_saved[dd.draft_id].owner_live is False
        rec2 = sB.recover_crashed_drafts()
        assert rec2.recovered == [] and len(rec2.reconciled) == 1, rec2.to_dict()
        assert rec2.reconciled[0]["draft_id"] == dd.draft_id and rec2.reconciled[0]["deduped"] is True
        assert tree_snapshot_mtime(target) == target_before, "dedupe must not recopy or alter the published target"
        entries = sB.read_recent_index().entries
        assert len(entries) == 1 and entries[0]["path"] == str(target), entries
        assert len([p for p in parent2.iterdir() if p.name.startswith("发布后崩溃去重")]) == 1
        rec3 = sB.recover_crashed_drafts()
        assert rec3.reconciled == [] and rec3.recovered == [] and len(sB.read_recent_index().entries) == 1
        assert tree_snapshot_mtime(target) == target_before
        sB.close()
        # --- Crash during save BEFORE publish: draft files intact, restart reconciles to ready and retry succeeds ---
        wsC, idxC, parentC = root / "wsSaveCrash", root / "recentSaveCrash.json", root / "recordsSaveCrash"
        parentC.mkdir()
        sC = RS.RecordingStore(wsC, idxC, instance_id="savecrash-A")
        dc, _, _ = ready_draft(sC, 6)
        missing_target = parentC / "未发布目标"
        mc = read_json(wsC / "meta" / f"{dc.draft_id}.json")
        mc.update({"state": "saving", "saved_path": "", "saved_utc": "", "index_state": "",
                   "last_publish": {"state": "saving", "target": str(missing_target), "operation": "save",
                                    "recording_id": mc["recording_id"], "incomplete": False}})
        (wsC / "meta" / f"{dc.draft_id}.json").write_text(json.dumps(mc, ensure_ascii=False, indent=1), encoding="utf-8")
        sC.close()
        sD = RS.RecordingStore(wsC, idxC, instance_id="savecrash-B")
        info_c = next(i for i in sD.scan_drafts() if i.draft_id == dc.draft_id)
        assert info_c.state == RS.STATE_READY and info_c.owner_live is False and info_c.saved_path == ""
        assert not missing_target.exists()
        rec_c = sD.recover_crashed_drafts()
        assert rec_c.recovered == [] and any(x.get("draft_id") == dc.draft_id and x.get("state") == RS.STATE_READY for x in rec_c.reconciled), rec_c.to_dict()
        mc2 = read_json(wsC / "meta" / f"{dc.draft_id}.json")
        assert mc2["state"] == RS.STATE_READY and mc2["last_publish"]["state"] == "aborted_before_publish"
        retry_c = sD.save_draft(dc.draft_id, parentC, "崩溃保存重试")
        assert retry_c.ok and retry_c.status == "saved" and Path(retry_c.target_path).is_dir(), retry_c.to_dict()
        assert [e["name"] for e in sD.read_recent_index().entries] == ["崩溃保存重试"]
        assert inspect_saved(retry_c.target_path)["n"] == 6
        sD.close()
    return {"dead_recovered_prefix": 40, "trailing_dropped": 3, "live_instance_untouched": True,
            "idempotent_recovery": True, "incomplete_marked": True, "zero_crash_empty": True,
            "post_publish_dedupe": True}


# ---------------------------------------------------------------------------
# 12. Discard scope & link safety | ZH: 放弃只清对应草稿与链接安全
# ---------------------------------------------------------------------------
def test_discard_scope_and_link_safety():
    with td("wb07_scope_") as t:
        root = Path(t)
        ws, idx = root / "ws", root / "recent.json"
        parent = root / "records"
        parent.mkdir()
        store = RS.RecordingStore(ws, idx, instance_id="scope")
        dA, _, _ = ready_draft(store, 4)
        dB, _, _ = ready_draft(store, 5)
        dC, _, _ = ready_draft(store, 6)
        sr = store.save_draft(dC.draft_id, parent, "已保存记录")
        assert sr.ok
        target = Path(sr.target_path)
        target_before = tree_snapshot_mtime(target)
        # External decoy with a manifest-looking file must never be touched.
        decoy = root / "external_decoy"
        decoy.mkdir()
        (decoy / "manifest.json").write_text('{"schema": "arrayreader.recording/1", "sentinel": true}', encoding="utf-8")
        (decoy / "keep.bin").write_bytes(b"KEEP-EXTERNAL")
        decoy_before = tree_snapshot_mtime(decoy)
        outside = root / "outside"
        outside.mkdir()
        (outside / "keep.txt").write_text("outside", encoding="utf-8")
        outside_before = tree_snapshot_mtime(outside)
        # Unmanaged directory inside drafts/ (no sidecar) must not be touched by discard/cleanup.
        orphan = ws / "drafts" / "orphan_not_meta"
        orphan.mkdir()
        (orphan / "keep.txt").write_text("orphan keep", encoding="utf-8")
        orphan_before = tree_snapshot_mtime(orphan)
        # Link/junction inside the owned draft directory pointing at the external decoy.
        link_ok = False
        link_path = Path(dA.directory) / "external_link"
        try:
            proc = subprocess.run(["cmd", "/c", "mklink", "/J", str(link_path), str(decoy)],
                                  capture_output=True, timeout=15)
            link_ok = proc.returncode == 0 and link_path.exists()
        except Exception:
            link_ok = False
        if not link_ok:
            try:
                os.symlink(decoy, link_path, target_is_directory=True)
                link_ok = True
            except Exception:
                link_ok = False
        # Tamper the sidecar's informational directory field to point at the external decoy; deletion must
        # still be derived only from the validated draft id inside the owned drafts directory.
        mpath = ws / "meta" / f"{dA.draft_id}.json"
        meta = read_json(mpath)
        meta["directory"] = str(decoy)
        mpath.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
        dB_before = tree_snapshot_mtime(ws / "drafts" / dB.draft_id)
        # Preview + confirmation.
        pv = store.discard_preview(dA.draft_id)
        assert pv.can_discard and pv.irreversible and pv.frames == 4 and pv.data_bytes > 0
        assert ("模拟" in pv.label or "仿真" in pv.label) and pv.started_utc and pv.board.get("source") == "sim"
        noconf = store.discard_draft(dA.draft_id)
        assert not noconf.ok and noconf.code == "confirmation_required"
        assert (ws / "drafts" / dA.draft_id).exists()
        dr = store.discard_draft(dA.draft_id, confirm=True)
        assert dr.ok and dr.removed and dr.code == "discarded", dr.to_dict()
        assert not (ws / "drafts" / dA.draft_id).exists() and not (ws / "meta" / f"{dA.draft_id}.json").exists()
        # Only A's own draft went away; everything else is intact.
        assert tree_snapshot_mtime(decoy) == decoy_before, "external decoy must be byte-identical"
        assert decoy.is_dir() and (decoy / "keep.bin").read_bytes() == b"KEEP-EXTERNAL"
        assert tree_snapshot_mtime(outside) == outside_before
        assert tree_snapshot_mtime(orphan) == orphan_before
        assert tree_snapshot_mtime(target) == target_before
        assert tree_snapshot_mtime(ws / "drafts" / dB.draft_id) == dB_before
        assert (ws / "drafts" / dC.draft_id).exists()
        assert len(store.read_recent_index().entries) == 1 and store.read_recent_index().entries[0]["path"] == str(target)
        # Saved drafts cannot be discarded as unsaved; cleanup reclaims only saved draft dirs.
        saved_discard = store.discard_draft(dC.draft_id, confirm=True)
        assert not saved_discard.ok and saved_discard.code == "already_saved" and target.is_dir()
        assert store.open_record(ws / "drafts" / dB.draft_id).code == "draft_not_formal"
        cl = store.cleanup_saved_drafts()
        assert cl.ok and dC.draft_id in cl.removed_drafts and not (ws / "drafts" / dC.draft_id).exists()
        assert tree_snapshot_mtime(target) == target_before and tree_snapshot_mtime(decoy) == decoy_before
        assert tree_snapshot_mtime(orphan) == orphan_before and (ws / "drafts" / dB.draft_id).exists()
        assert tree_snapshot_mtime(ws / "drafts" / dB.draft_id) == dB_before
        assert store.discard_draft(dB.draft_id, confirm=True).ok
        assert tree_snapshot_mtime(decoy) == decoy_before and tree_snapshot_mtime(orphan) == orphan_before
        store.close()
    return {"discard_confirmed": True, "decoy_preserved": True, "orphan_untouched": True,
            "saved_target_preserved": True, "other_draft_preserved": True,
            "junction_or_symlink_tested": bool(link_ok)}


# ---------------------------------------------------------------------------
# Runner | ZH: 运行入口
# ---------------------------------------------------------------------------
TESTS = [
    ("defaults_and_zero_write_on_browse", test_defaults_and_zero_write_on_browse),
    ("name_and_target_validation", test_name_and_target_validation),
    ("save_cancel_later_discard_and_restart", test_save_cancel_later_discard_and_restart),
    ("zero_frame_integrity_interrupted_and_open_writer", test_zero_frame_integrity_interrupted_and_open_writer),
    ("duplicate_readonly_space_and_copy_failure_retry", test_duplicate_readonly_space_and_copy_failure_retry),
    ("cross_volume_standin_and_failure", test_cross_volume_standin_and_failure),
    ("two_instances_and_same_name_concurrency", test_two_instances_and_same_name_concurrency),
    ("index_etag_clear_concurrency_and_failure_retry", test_index_etag_clear_concurrency_and_failure_retry),
    ("save_as_preserves_original", test_save_as_preserves_original),
    ("history_discovery_and_import_read_only", test_history_discovery_and_import_read_only),
    ("crash_recovery_incomplete_and_dedupe", test_crash_recovery_incomplete_and_dedupe),
    ("discard_scope_and_link_safety", test_discard_scope_and_link_safety),
]


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()
    for name, fn in TESTS:
        note(name, fn)
    ok = all(v["passed"] for v in RES.values())
    sandbox = os.environ.get("AR_WB07_SANDBOX", "")
    isolation = {
        "sandbox": sandbox,
        "home": str(Path.home()),
        "tempdir": tempfile.gettempdir(),
        "localappdata": os.environ.get("LOCALAPPDATA", ""),
        "appdata": os.environ.get("APPDATA", ""),
        "default_data_root": str(RS.default_data_root()),
        "default_workspace_root": str(RS.default_workspace_root()),
        "default_recent_index_path": str(RS.default_recent_index_path()),
        "old_home_record_dir": str(Path.home() / "ArrayReader_记录"),
        "old_home_record_dir_exists": (Path.home() / "ArrayReader_记录").exists(),
        "all_defaults_inside_sandbox": bool(sandbox) and all(
            within(p, sandbox) for p in (RS.default_data_root(), RS.default_workspace_root(), RS.default_recent_index_path())
        ),
    }
    try:
        src_sha = hashlib.sha256((SRC / "arrayreader" / "recording_store.py").read_bytes()).hexdigest()
    except OSError:
        src_sha = ""
    out = {
        "ok": ok,
        "passed": sum(1 for v in RES.values() if v["passed"]),
        "total": len(RES),
        "module": "arrayreader/recording_store.py",
        "source_sha256": src_sha,
        "schema": RS.SCHEMA,
        "python": sys.version,
        "platform": sys.platform,
        "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "elapsed_s": round(time.perf_counter() - t0, 3),
        "isolation": isolation,
        "unmeasured": [
            "真实保存面板/文件选择框/确认对话框 UI 交互（由 lead 接入主窗口后验证）",
            "真实移动盘断开、真实多卷跨盘复制（本次用 volume_of/copy_file/free_bytes/writable 替身）",
            "真实磁盘满、真实 NTFS ACL 只读（本次用 ENOSPC/EACCES 注入与 writable 替身）",
            "真实操作系统进程被杀后的崩溃恢复（本次用写线程/句柄崩溃替身 + 租约失效模拟）",
            "真实用户旧目录与真实安装/真实记录（明确未触碰，仅隔离旧目录样本）",
            "超大录制目录保存/校验的界面非阻塞与吞吐（服务为同步文件操作，需 UI 后台线程）",
        ],
        "results": RES,
    }
    result_path = OUT / "record_store_result.json"
    tmp = OUT / ".record_store_result.json.tmp"
    tmp.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    os.replace(tmp, result_path)
    summary = {"ok": ok, "passed": out["passed"], "total": out["total"],
               "failed": [k for k, v in RES.items() if not v["passed"]],
               "result": str(result_path)}
    print(json.dumps(summary, ensure_ascii=False), flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
