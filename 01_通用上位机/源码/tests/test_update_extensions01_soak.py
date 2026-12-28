"""ZH: 更新扩展01 60秒双板soak：500 Hz+10 Hz 连续录盘，期间模拟软件更新检查、六主题与中英切换。
EN: Update/Extensions 01 60 s two-board soak: 500 Hz + 10 Hz continuous recording with simulated software update checks, six themes and zh/en switches.

运行：python -B tests/test_update_extensions01_soak.py（仅本地模拟与内存签名目录，不访问网络）。
"""
from __future__ import annotations
import hashlib, json, os, sys, time, tempfile, traceback
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
OUT = ROOT / "08_验证" / "待复验" / "更新扩展01" / "host" / "evidence"
sys.path.insert(0, str(SRC)); sys.path.insert(0, str(HERE))
from arrayreader import engine as E, simulator as S, protocol as P, recorder as R, i18n
from arrayreader import firmware as F
from arrayreader import software_update as SU
from arrayreader.ui import mainwindow as UI
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QSettings, QTemporaryDir
import test_update_extensions01_components as CT

app = QApplication.instance() or QApplication([])
app.setStyle("Fusion")


def wait(e, cond, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        e.tick(); app.processEvents()
        if cond():
            return True
        time.sleep(.001)
    return bool(cond())


def main():
    TD = QTemporaryDir(); qs = QSettings(TD.path() + "/s.ini", QSettings.IniFormat)
    calls = []
    pinfo = SU.default_platform_info()
    fn = "ArrayReader-1.4.0-win-x64.bin"
    data = b"simulated software bytes for soak only"
    asset = {"filename": fn, "url": "assets/" + fn, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
             "format": "simulated-bin", "os": pinfo["os"], "arch": pinfo["arch"], "install_form": pinfo["install_form"],
             "min_os": "1.0", "protocol_range": "1.0-1.0"}
    doc = {"schema": 1, "kind": "software", "channel": "stable", "sequence": 1,
           "issued_at": "2026-01-01T00:00:00Z", "expires_at": "2027-01-01T00:00:00Z",
           "items": [{"id": "software-soak", "version": "1.4.0", "channel": "stable", "status": "published",
                      "notes": {"zh-CN": "soak 模拟更新", "en-US": "Simulated soak update"}, "assets": [asset]}], "revoked": []}
    env = json.dumps(F.make_envelope("catalog", "test", "test-key-1", doc, CT.KEY)).encode("utf-8")

    def fetcher(url):
        calls.append(url)
        return env
    svc = SU.SoftwareUpdateService(qs, Path(TD.path()) / "swcache", trust=CT.TRUST, fetcher=fetcher, timeout=2.0)
    svc.configure(channel="stable", allow_network=True, source="https://updates.invalid/software/stable.json")
    e = E.Engine()
    w = UI.MainWindow(qs, engine=e, software_service=svc); w.resize(1366, 768); w.show()
    e.stop()
    e.start = lambda: None
    res = {"initial_language": i18n.current_language()}
    vb1 = S.make_l1(uid=bytes([91]) * 12, roles=(1, 2), temp_value=3420)
    vb2 = S.make_l1(uid=bytes([92]) * 12, roles=(1, 2), temp_value=4420)
    e.add_simulator(vb1); e.add_simulator(vb2)
    assert wait(e, lambda: len(e.boards) == 2 and all(b.info for b in e.boards.values()), 4)
    b1, b2 = list(e.boards.values())
    w._set_page(UI.PAGE_HEAT); w._select_board(b1.key)
    assert e.start_capture(b1.key, 2, False, 500000)[0]
    assert e.start_capture(b2.key, 2, False, 10000)[0]
    assert wait(e, lambda: b1.state == "capturing" and b2.state == "capturing", 4)
    assert wait(e, lambda: b1.session.frames > 5 and b2.session.frames > 1, 4)
    d1 = Path(TD.path()) / "rec1"; d2 = Path(TD.path()) / "rec2"
    assert e.start_recording(b1.key, d1)[0]; assert e.start_recording(b2.key, d2)[0]
    w.refresh()
    assert sum(1 for v in w._locked_boards.values() if v == "L1@V1-mini") == 2 and w.components.lock_state().get("L1@V1-mini", {}).get("count") == 2, (w._locked_boards, w.components.lock_state())
    w.heat.select(3, 4, emit=False)
    assert (w.heat.sel_r, w.heat.sel_c) == (3, 4)
    themes = ["paper", "graphite", "lavender", "ocean", "contrast", "contrast-light"]
    w._apply_theme(themes[0])
    sid1 = b1.session.sid; sid2 = b2.session.sid
    owner1 = b1.session.owner_port; owner2 = b2.session.owner_port
    pre_counts = {pid: dict(p.cmd_counts) for pid, p in e.ports.items()}
    switches = 0; failed = []; switch_log = []; update_log = []
    t0 = time.monotonic(); next_sw = t0 + 2.5
    lang = i18n.current_language(); theme_i = 0
    while time.monotonic() - t0 < 60.2:
        e.tick(); app.processEvents()
        now = time.monotonic()
        if now >= next_sw and switches < 12:
            before = {pid: dict(p.cmd_counts) for pid, p in e.ports.items()}
            st_before = (b1.state, b2.state, b1.session.sid, b2.session.sid, b1.session.owner_port,
                         b2.session.owner_port, w.heat.sel_r, w.heat.sel_c, w.theme_id, i18n.current_language(),
                         b1.recorder.n, b2.recorder.n)
            # ZH: 切主题（六主题轮转，不重建窗口、不发命令）。 EN: Switch theme (six-theme rotation, no window rebuild, no device command).
            theme_i = (theme_i + 1) % len(themes)
            w._apply_theme(themes[theme_i])
            app.processEvents()
            # ZH: 切语言（实时同窗口）。 EN: Switch language live in the same window.
            newlang = "en-US" if lang == "zh-CN" else "zh-CN"
            ok_lang = w.set_language(newlang)
            app.processEvents()
            # ZH: 后台模拟软件更新检查（手动绕过24h，仅内存签名目录）。 EN: Background simulated software update check (manual bypass of 24h, in-memory signed catalog only).
            started = svc.check_async(manual=True)
            finished = svc.wait_check(3.0)
            decision = svc.decision()
            app.processEvents()
            after = {pid: dict(p.cmd_counts) for pid, p in e.ports.items()}
            st_after = (b1.state, b2.state, b1.session.sid, b2.session.sid, b1.session.owner_port,
                        b2.session.owner_port, w.heat.sel_r, w.heat.sel_c, w.theme_id, i18n.current_language(),
                        b1.recorder.n, b2.recorder.n)
            extra = sum(sum(v for k, v in after[pid].items()) - sum(v for k, v in before[pid].items()) for pid in after)
            # ZH: 只有采集状态/会话/归属/选区必须不变；主题与语言按设计变化。 EN: Only capture state/session/owners/selection must stay; theme and language change by design.
            state_ok = (st_before[:8] == st_after[:8])
            good = (ok_lang and before == after and state_ok and w.theme_id == themes[theme_i]
                    and i18n.current_language() == newlang
                    and w.heat.sel_r == 3 and w.heat.sel_c == 4 and started and finished
                    and decision.get("state") == "update_available" and decision.get("target", {}).get("version") == "1.4.0"
                    and not w.sb_update.isHidden() and "1.4.0" in w.sb_update.text())
            entry = {"n": switches + 1, "lang": newlang, "theme": w.theme_id, "cmd_delta_sum": extra,
                     "state_unchanged": state_ok, "update_started": started, "update_finished": finished,
                     "update_state": decision.get("state"), "update_version": (decision.get("target") or {}).get("version"),
                     "chip": w.sb_update.text()}
            switch_log.append(entry)
            update_log.append({"n": switches + 1, "fetch_calls": len(calls), "last_success": svc.last_success,
                               "state": decision.get("state"), "target": (decision.get("target") or {}).get("version")})
            if not good:
                failed.append(dict(entry, before=str(before), after=str(after), st_before=str(st_before), st_after=str(st_after)))
            switches += 1; lang = newlang; next_sw = now + 4.6
        time.sleep(.001)
    elapsed = time.monotonic() - t0
    res.update({"switch_rounds": switches, "switch_failed": failed[:3], "switch_log": switch_log, "update_log": update_log,
                "still_capturing": b1.state == "capturing" and b2.state == "capturing",
                "sid_kept": b1.session.sid == sid1 and b2.session.sid == sid2,
                "owner_kept": b1.session.owner_port == owner1 and b2.session.owner_port == owner2,
                "elapsed_s": round(elapsed, 3), "pre_counts": pre_counts, "fetch_calls": len(calls),
                "locks_during": w.components.lock_state()})
    after_counts = {pid: dict(p.cmd_counts) for pid, p in e.ports.items()}
    res["post_counts"] = after_counts
    assert e.stop_recording(b1.key)[0]; assert e.stop_recording(b2.key)[0]
    assert e.stop_capture(b1.key)[0]; assert e.stop_capture(b2.key)[0]
    wait(e, lambda: b1.state == "idle" and b2.state == "idle", 5)
    w.refresh()
    res["locks_after"] = w.components.lock_state()
    rs = []
    for b, d in ((b1, d1), (b2, d2)):
        with R.open_recording(d) as rec:
            seqs = [z["seq"] for z in rec.index]
            badcrc = 0
            for i in range(rec.n):
                try:
                    P.unpack_frame(rec.raw_frame(i))
                except Exception:
                    badcrc += 1
            gaps = sum(y - x - 1 for x, y in zip(seqs, seqs[1:]))
            comp = (rec.manifest.get("components") or {})
            rs.append({"uid": b.uid_hex[-4:], "n": rec.n, "duration_s": rec.duration_s(),
                       "avg_hz": round(rec.n / max(rec.duration_s(), 1e-9), 2), "gaps": gaps, "bad_crc": badcrc,
                       "temp_events": len(rec.temps), "counts": rec.manifest.get("counts"),
                       "counts_match": rec.n == rec.manifest["counts"]["frames"] == rec.manifest["counts"]["index_rows"],
                       "components": {"available": comp.get("available"), "source": comp.get("source"),
                                      "board_id": comp.get("board_id"), "profile_id": comp.get("profile_id"),
                                      "scheme_id": comp.get("scheme_id"), "map_id": comp.get("map_id"),
                                      "digests": bool(comp.get("board_digest") and comp.get("profile_digest") and comp.get("scheme_digest"))}})
    res["records"] = rs
    res["passed"] = (switches == 12 and not failed and res["still_capturing"] and res["sid_kept"]
                     and res["owner_kept"] and len(calls) >= 12 and all(r["gaps"] == 0 and r["bad_crc"] == 0
                     and r["counts_match"] and r["temp_events"] >= 50 for r in rs)
                     and rs[0]["n"] > 25000 and rs[1]["n"] > 500
                     and all(r["components"]["available"] and r["components"]["source"] == "builtin"
                             and r["components"]["profile_id"] == "L1-12" and r["components"]["scheme_id"] == "ctia_adc"
                             and r["components"]["map_id"] == 1 and r["components"]["digests"] for r in rs)
                     and res["locks_during"].get("L1@V1-mini", {}).get("count") == 2
                     and not res["locks_after"])
    try:
        w._closed = True; w.timer.stop(); w.hide(); e.shutdown()
    except Exception:
        pass
    (OUT / "update_extensions_soak_result.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: res.get(k) for k in ("passed", "switch_rounds", "switch_failed", "update_log", "fetch_calls",
                                              "still_capturing", "sid_kept", "owner_kept", "elapsed_s", "records",
                                              "locks_during", "locks_after")}, ensure_ascii=False))
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        traceback.print_exc(); raise SystemExit(1)
