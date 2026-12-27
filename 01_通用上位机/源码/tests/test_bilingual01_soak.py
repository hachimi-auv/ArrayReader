"""ZH: 双语切换 20 次 + 双模拟板 500 Hz / 10 Hz 同时记录 60 秒（无硬件）。
EN: 20 live language round-trips during a 60 s simultaneous 500 Hz + 10 Hz two-board recording.
The engine is ticked manually so command counters just before/after each switch are exact.
"""
from __future__ import annotations
import json, os, sys, time, tempfile, traceback
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
OUT = ROOT / "08_验证" / "待复验" / "双语03" / "host"
sys.path.insert(0, str(SRC))
from arrayreader import engine as E, simulator as S, protocol as P, recorder as R
from arrayreader import i18n
from arrayreader.ui import mainwindow as UI
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QSettings, QTemporaryDir

app = QApplication.instance() or QApplication([])
app.setStyle("Fusion")
res = {}


def tick(e):
    e.tick()


def wait(e, cond, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        e.tick(); app.processEvents()
        if cond(): return True
        time.sleep(.001)
    return bool(cond())


def main():
    td = QTemporaryDir(); qs = QSettings(td.path()+"/s.ini", QSettings.IniFormat)
    e = E.Engine()
    w = UI.MainWindow(qs, engine=e); w.resize(1366, 768); w.show()
    e.stop()  # manual deterministic tick; UI QTimer still runs from processEvents | ZH: 手动确定性 tick；UI QTimer 仍由 processEvents 驱动。
    e.start = lambda: None
    res["initial_language"] = i18n.current_language()
    vb1 = S.make_l1(uid=bytes([91])*12, roles=(1, 2), temp_value=3420)
    vb2 = S.make_l1(uid=bytes([92])*12, roles=(1, 2), temp_value=4420)
    e.add_simulator(vb1); e.add_simulator(vb2)
    assert wait(e, lambda: len(e.boards) == 2 and all(b.info for b in e.boards.values()), 4)
    bs = list(e.boards.values()); b1, b2 = bs
    w._set_page(UI.PAGE_HEAT); w._select_board(b1.key)
    assert e.start_capture(b1.key, 2, False, 500000)[0]
    assert e.start_capture(b2.key, 2, False, 10000)[0]
    assert wait(e, lambda: b1.state=="capturing" and b2.state=="capturing", 4)
    assert wait(e, lambda: b1.session.frames > 5 and b2.session.frames > 1, 4)
    d1 = Path(td.path())/"rec1"; d2 = Path(td.path())/"rec2"
    assert e.start_recording(b1.key, d1)[0]; assert e.start_recording(b2.key, d2)[0]
    w.heat.select(3, 4, emit=False)   # after data exists so rows>0 | ZH: 数据已存在后再选点（rows>0）。
    assert (w.heat.sel_r, w.heat.sel_c) == (3, 4)
    w._apply_theme("lavender"); theme_before = w.theme_id
    sid1 = b1.session.sid; sid2 = b2.session.sid
    owner1 = b1.session.owner_port; owner2 = b2.session.owner_port
    pre_counts = {pid: dict(p.cmd_counts) for pid, p in e.ports.items()}
    switches = 0; failed = []; switch_log = []
    t0 = time.monotonic(); next_sw = t0 + 1.0
    lang = i18n.current_language()
    while time.monotonic() - t0 < 60.0:
        e.tick(); app.processEvents()
        now = time.monotonic()
        if now >= next_sw and switches < 20:
            newlang = "en-US" if lang == "zh-CN" else "zh-CN"
            before = {pid: dict(p.cmd_counts) for pid, p in e.ports.items()}
            st_before = (b1.state, b2.state, b1.session.sid, b2.session.sid,
                         b1.session.owner_port, b2.session.owner_port,
                         w.heat.sel_r, w.heat.sel_c, w.theme_id)
            ok = w.set_language(newlang)
            app.processEvents()
            after = {pid: dict(p.cmd_counts) for pid, p in e.ports.items()}
            st_after = (b1.state, b2.state, b1.session.sid, b2.session.sid,
                        b1.session.owner_port, b2.session.owner_port,
                        w.heat.sel_r, w.heat.sel_c, w.theme_id)
            extra = sum(sum(v for k,v in after[pid].items()) - sum(v for k,v in before[pid].items()) for pid in after)
            good = ok and before == after and st_before == st_after and w.theme_id == theme_before \
                   and w.heat.sel_r == 3 and w.heat.sel_c == 4
            if not good: failed.append({"n": switches, "before": str(before), "after": str(after), "state": str(st_before), "afterstate": str(st_after)})
            switch_log.append({"n": switches+1, "to": newlang, "cmd_delta_sum": extra,
                               "state_unchanged": st_before == st_after, "theme": w.theme_id})
            switches += 1; lang = newlang
            next_sw = now + 2.6
        time.sleep(.001)
    elapsed = time.monotonic() - t0
    res["switch_rounds"] = switches; res["switch_failed"] = failed[:3]; res["switch_log"] = switch_log
    res["still_capturing"] = (b1.state == "capturing" and b2.state == "capturing")
    res["sid_kept"] = (b1.session.sid == sid1 and b2.session.sid == sid2)
    res["owner_kept"] = (b1.session.owner_port == owner1 and b2.session.owner_port == owner2)
    res["elapsed_s"] = round(elapsed, 3)
    res["pre_counts"] = pre_counts
    after_counts = {pid: dict(p.cmd_counts) for pid, p in e.ports.items()}
    res["post_counts"] = after_counts
    assert e.stop_recording(b1.key)[0]; assert e.stop_recording(b2.key)[0]
    assert e.stop_capture(b1.key)[0]; assert e.stop_capture(b2.key)[0]
    wait(e, lambda: b1.state=="idle" and b2.state=="idle", 5)
    rs = []
    for b, d in ((b1, d1), (b2, d2)):
        with R.open_recording(d) as rec:
            seqs = [z["seq"] for z in rec.index]
            badcrc = 0
            for i in range(rec.n):
                try: P.unpack_frame(rec.raw_frame(i))
                except Exception: badcrc += 1
            gaps = sum(y - x - 1 for x, y in zip(seqs, seqs[1:]))
            rs.append({"uid": b.uid_hex[-4:], "n": rec.n, "duration_s": rec.duration_s(),
                       "avg_hz": round(rec.n / max(rec.duration_s(), 1e-9), 2),
                       "gaps": gaps, "bad_crc": badcrc,
                       "temp_events": len(rec.temps), "counts": rec.manifest.get("counts"),
                       "counts_match": rec.n == rec.manifest["counts"]["frames"] == rec.manifest["counts"]["index_rows"]})
    res["records"] = rs
    res["passed"] = (switches == 20 and not failed and res["still_capturing"] and res["sid_kept"]
                     and res["owner_kept"] and all(r["gaps"]==0 and r["bad_crc"]==0 and r["counts_match"]
                     and r["temp_events"] >= 50 for r in rs)
                     and rs[0]["n"] > 25000 and rs[1]["n"] > 500)
    try: w._closed=True; w.timer.stop(); w.hide(); e.shutdown()
    except Exception: pass
    (OUT/"bilingual_soak_result.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k:res.get(k) for k in ("passed","switch_rounds","switch_failed","still_capturing","sid_kept","owner_kept","elapsed_s","records")}, ensure_ascii=False))
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    try: raise SystemExit(main())
    except Exception:
        traceback.print_exc(); raise SystemExit(1)
