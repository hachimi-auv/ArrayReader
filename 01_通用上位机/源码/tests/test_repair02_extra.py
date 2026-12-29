"ZH: 第 2 轮额外检查：半包过期、慢速磁盘写入线程、两块板\n心跳和演示/重播后台停止保护（仅源，无硬件）。\n\nEN: Round-2 extra checks: half-packet expiry, slow-disk writer thread, two-board\nheartbeat, and demo/replay background-stop guard (source only, no hardware)."
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", str(Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"))

HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
sys.path.insert(0, str(SRC))

from arrayreader import protocol as P, simulator as S, recorder as R
from arrayreader.engine import Engine


def loop(e, cond, timeout=3.0):
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        e.tick()
        time.sleep(0.001)
        if cond():
            return True
    return bool(cond())


def wait_board(e, n=1, timeout=4.0):
    loop(e, lambda: len(e.boards) >= n, timeout)
    assert len(e.boards) >= n
    return list(e.boards.values())


res = {}


def halfpkt():
    e = Engine()
    try:
        e.add_simulator(S.make_l1(roles=(1,)))
        wait_board(e)
        p = next(iter(e.ports.values()))
        now = time.monotonic()
        partial = P.Frame(P.INFO, 0, 555, 0, b"\x01" * 40).pack()[:24]
        e._feed_bytes(p, partial, now)
        assert p.parser.pending_bytes() > 0
        before = p.parser.expired
        e.tick(now + 0.5)   # stale partial must be expired by the engine scheduler | ZH: 过时的部分必须由引擎调度程序过期
        after = p.parser.expired
        assert after > before, (before, after)
        assert p.parser.pending_bytes() == 0
        rx = p.rx_frames
        good = P.Frame(0x7e, 0, 777, 0, b"abc").pack()   # unknown but CRC-valid frame | ZH: 未知但 CRC 有效的帧
        e._feed_bytes(p, good, now + 0.6)
        assert p.rx_frames == rx + 1
        res["halfpacket"] = {"passed": True, "expired_delta": after - before,
                             "recovered_frame_parsed": True}
    finally:
        e.shutdown()


def slowdisk():
    e = Engine()
    td = tempfile.TemporaryDirectory()
    try:
        e.add_simulator(S.make_l1(roles=(1,)))
        wait_board(e)
        k = next(iter(e.boards)); b = e.boards[k]
        ok, msg = e.start_capture(k, 2, False, 500000); assert ok, msg
        assert loop(e, lambda: b.state == "capturing", 2)
        recdir = Path(td.name) / "slowrec"
        ok, _ = e.start_recording(k, recdir); assert ok
        rw = b.recorder
        rw.write_delay_s = 0.02   # simulated slow disk: writer thread ~50 items/s | ZH: 模拟慢速磁盘：写入器线程 ~50 项/秒
        p = e.ports[b.ports[1]]
        ping0 = p.cmd_counts.get(P.PING, 0)
        t0 = time.monotonic()
        maxdt = 0.0
        while time.monotonic() - t0 < 0.6:
            a = time.monotonic(); e.tick(); dt = time.monotonic() - a
            if dt > maxdt: maxdt = dt
            time.sleep(0.001)
        backlog = rw.backlog
        assert backlog > 20, backlog
        assert b.state == "capturing" and b.frames_total > 250
        assert p.cmd_counts.get(P.PING, 0) > ping0, p.cmd_counts
        assert b.last_ping_ack >= t0, b.last_ping_ack
        wrote_while_slow = rw.n
        rw.write_delay_s = 0.0
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and rw.backlog > 0:
            e.tick(); time.sleep(0.002)
        assert rw.backlog == 0
        e.stop_capture(k)
        assert loop(e, lambda: b.state == "idle", 4), b.state
        rec = R.Recording(recdir)
        assert rec.n == rec.manifest["counts"]["frames"] == rec.manifest["counts"]["index_rows"] == rec.manifest["counts"]["data_frames"]
        assert rec.manifest["counts"]["gaps"] == 0
        res["slow_disk"] = {"passed": True, "max_tick_ms": round(maxdt * 1000, 2),
                            "backlog_frames_while_slow": backlog,
                            "frames_before_drain": wrote_while_slow,
                            "record_frames": rec.n, "ping_ack_still_happened": True,
                            "gaps": rec.manifest["counts"]["gaps"]}
    finally:
        e.shutdown(); td.cleanup()


def heartbeat():
    e = Engine()
    try:
        for i in (1, 2):
            e.add_simulator(S.make_l1(uid=bytes([i]) * 12, roles=(1, 2)))
        bs = wait_board(e, 2)
        for b in bs:
            assert e.start_capture(b.key, 2, False, 500000)[0]
        assert loop(e, lambda: all(b.state == "capturing" for b in bs), 3)
        t0 = time.monotonic()
        while time.monotonic() - t0 < 1.6:
            e.tick(); time.sleep(0.001)
        out = []
        for b in bs:
            assert b.state == "capturing"
            assert b.gaps_total == 0 and b.frames_total > 500
            owner = e.ports[b.ports[1]]
            assert owner.cmd_counts.get(P.PING, 0) >= 2, owner.cmd_counts
            assert b.last_ping_ack >= t0
            assert e.ports[b.ports[2]].cmd_counts.get(P.PING, 0) == 0
            out.append({"key": b.key, "frames": b.frames_total, "pings": owner.cmd_counts.get(P.PING, 0),
                        "gaps": b.gaps_total})
        assert len({o["key"] for o in out}) == 2
        for b in bs:
            e.stop_capture(b.key)
        assert loop(e, lambda: all(b.state == "idle" for b in bs), 4)
        res["two_board_heartbeat"] = {"passed": True, "boards": out}
    finally:
        e.shutdown()


def replay_background_stop():
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QSettings, QTemporaryDir
    from arrayreader.ui.mainwindow import MainWindow, PAGE_HEAT
    app = QApplication.instance() or QApplication([])
    td = QTemporaryDir()
    s = QSettings(td.path() + "/x.ini", QSettings.IniFormat)
    w = MainWindow(s); w.resize(1100, 700); w.show()

    def pump(sec):
        end = time.monotonic() + sec
        while time.monotonic() < end:
            app.processEvents(); time.sleep(0.004)

    try:
        w._add_sim_preset("l1_dual")
        pump(1.0)
        k = next(iter(w.engine.boards)); b = w.engine.boards[k]
        w._select_board(k)
        w.engine.start_capture(k, 2, False, 500000)
        pump(0.7)
        assert b.state == "capturing"
        port = w.engine.ports[b.ports[1]]
        starts0 = port.cmd_counts.get(P.START, 0)
        w.open_demo_named("sim_24x40_both.bin"); pump(0.15)
        stopped_btn = w.main_btn.text()
        assert "停止" in stopped_btn and "后台采集" in stopped_btn, stopped_btn
        assert not w.record_btn.isEnabled() and not w.rate_combo.isEnabled()
        w.main_btn.click(); pump(0.4)
        assert b.state in ("idle", "stopping"), b.state
        if b.state == "stopping":
            pump(0.8)
        assert b.state == "idle", b.state
        assert port.cmd_counts.get(P.START, 0) == starts0
        w.open_demo_named("sim_24x40_both.bin"); pump(0.12)
        t = w.main_btn.text()
        assert "只读" in t, t
        w.main_btn.click(); pump(0.15)
        assert port.cmd_counts.get(P.START, 0) == starts0  # no START from demo | ZH: 没有从演示开始
        res["replay_background_stop"] = {"passed": True, "background_button": stopped_btn,
                                          "after_demo_readonly_button": t,
                                          "new_starts": port.cmd_counts.get(P.START, 0) - starts0}
    finally:
        w.close()


def main():
    for fn in (halfpkt, slowdisk, heartbeat, replay_background_stop):
        try:
            fn()
        except Exception as exc:
            import traceback
            res[fn.__name__] = {"passed": False, "error": f"{type(exc).__name__}: {exc}",
                                "trace": traceback.format_exc()[-1200:]}
            traceback.print_exc()
    # 修复历史输出隔离：默认写入临时目录，绝不再默认覆盖历史证据；如需归档请显式设置 ARRAYREADER_REPAIR02_EXTRA_OUT。
    import tempfile as _tempfile
    out = Path(os.environ.get("ARRAYREADER_REPAIR02_EXTRA_OUT") or (Path(_tempfile.gettempdir()) / "arrayreader_repair02_extra_tests.json"))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print("repair02_out=" + str(out))
    print(json.dumps(res, ensure_ascii=False, indent=1))
    return 0 if all(v.get("passed") for v in res.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
