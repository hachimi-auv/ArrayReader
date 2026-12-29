"ZH: H01 主机端 UI/状态测试（仅源，内存模拟器，无硬件）。\n\n涵盖 0->6->6->0，正好 0 C，无历史记录，两个具有不同温度的板，\n停止并恢复、断开连接、重新启动清除、记录状态 6 真相，以及\n真正新样本的 32 位包装验收。\n\nEN: H01 host-side UI/state tests (source only, memory simulator, no hardware).\n\nCovers 0->6->6->0, exactly 0 C, no-history, two boards with different temps,\nstop-and-recover, disconnect, reboot clearing, recorded status 6 truth, and\n32-bit wrap acceptance for a truly new sample."
from __future__ import annotations
import json, os, sys, tempfile, time, traceback
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", str(Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"))

HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
sys.path.insert(0, str(SRC))
from arrayreader import engine as E, simulator as S, protocol as P, recorder as R
from arrayreader.ui import mainwindow as UI
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QSettings, QTemporaryDir

app = QApplication.instance() or QApplication([])
app.setStyle("Fusion")
res = {}


def note(case, passed, **kw):
    res[case] = {"passed": bool(passed), **kw}
    print(case, json.dumps(res[case], ensure_ascii=False)[:1800], flush=True)


class H:
    def __init__(self):
        self.e = E.Engine()
        self.e.start = lambda: None   # deterministic: test drives tick, UI timer paints | ZH: 确定性：测试驱动器滴答声，UI 计时器绘制
        self.td = QTemporaryDir()
        qs = QSettings(self.td.path() + "/s.ini", QSettings.IniFormat)
        self.w = UI.MainWindow(qs, engine=self.e)
        self.w.resize(1366, 768); self.w.show()
        self.sync()

    def tick(self, n=1):
        for _ in range(n): self.e.tick()
        app.processEvents()

    def wait(self, pred, timeout=3.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.e.tick(); app.processEvents()
            if pred(): return True
            time.sleep(0.002)
        return bool(pred())

    def sync(self):
        app.processEvents(); self.w.refresh(); app.processEvents()

    def close(self):
        try:
            self.w._closed = True; self.w.timer.stop(); self.w.hide(); app.processEvents()
        except Exception:
            pass
        self.e.shutdown()


def add_sim(h, uid_byte=1, roles=(1,), temp_value=4230, mode_table=None):
    vb = S.make_l1(uid=bytes([uid_byte]) * 12, roles=roles, temp_value=temp_value)
    if mode_table is not None:
        vb.mode_table = tuple(mode_table)
    h.e.add_simulator(vb)
    assert h.wait(lambda: len(h.e.boards) >= 1 and all(b.info for b in h.e.boards.values()), 3)
    b = max(h.e.boards.values(), key=lambda z: z.uid_hex)
    h.w._select_board(b.key)
    h.sync()
    return vb, b


def force_temp(h, b, vb, **kw):
    want = kw.get("status")
    lt = b.last_temp_at
    if kw:
        vb.set_temperature(1, **kw)
    b.next_temp = time.monotonic() - 1
    ok = h.wait(lambda: b.last_temp_at != lt and (want is None or
                                                  (b.temps.get(1) is not None and b.temps[1].status == want)), 3.0)
    assert ok, f"TEMP was not polled/status not reached: {want} now={b.temps.get(1).status if b.temps.get(1) else None}"
    h.sync()


def sequence_case():
    h = H()
    try:
        vb, b = add_sim(h, 81, (1,), 4230)
        h.w._set_page(UI.PAGE_HEALTH); h.sync()
        force_temp(h, b, vb)
        st = b.temps[1]
        assert st.status == 0 and st.value_centi == 4230
        ht = h.w.health_body.text()
        note("h01_0_valid", "42.3 °C" in ht and "有效" in ht and "未配备" in ht, text=ht[:160])

        # 0 -> 6
        force_temp(h, b, vb, status=6)
        assert st.status == 6 and st.value_centi is None
        note("h01_6_keeps_last_valid",
             st.ever_valid and st.last_valid_value_centi == 4230
             and st.last_valid_age_us(time.monotonic()) is not None,
             status=st.status, current_value=st.value_centi,
             last_valid=st.last_valid_value_centi,
             last_valid_age_us=st.last_valid_age_us(time.monotonic()))
        ht = h.w.health_body.text(); sb = h.w.sb_temp.text()
        note("h01_6_rendered_health_and_bottom",
             "MCU 结温已过期 · 上次 42.3 °C · " in ht and "秒前" in ht and "未配备" in ht
             and "已过期" in sb and "上次 42.3 °C" in sb and "秒前" in sb,
             health=ht[:200], sb_temp=sb)

        # 6 -> 6 (repeated stale reading must not get younger) | ZH: 6 -> 6（重复陈旧的阅读一定不会变年轻）
        age1 = st.last_valid_age_us(time.monotonic()); recv1 = st.last_valid_received_mono
        time.sleep(0.15)
        force_temp(h, b, vb, status=6)
        age2 = st.last_valid_age_us(time.monotonic())
        note("h01_6_repeat_age_grows",
             st.status == 6 and st.last_valid_received_mono == recv1 and age2 >= age1 + 100_000,
             before_us=age1, after_us=age2, same_received_mono=(st.last_valid_received_mono == recv1))

        # 6 -> 0 (exactly zero, not falsy) | ZH: 6 -> 0（正好为零，不是假）
        force_temp(h, b, vb, status=0, value=0, sample_us=vb.now())
        assert st.status == 0 and st.value_centi == 0 and st.last_valid_value_centi == 0
        ht = h.w.health_body.text(); sb = h.w.sb_temp.text()
        note("h01_0C_exact_recovery",
             "0.0 °C" in ht and "有效" in ht and "0.0 °C" in sb
             and "已过期" not in ht and "已过期" not in sb,
             value=st.value_centi, health=ht[:160], sb_temp=sb)

        # The same valid sample arrives again (duplicate frame, same frame.us). | ZH: 相同的有效样本再次到达（重复帧，相同的frame.us）。
        # Its age must remain anchored at the FIRST receipt, not get younger. | ZH: 它的年龄必须保持在第一张收据上，而不是变得更年轻。
        port = h.e.ports[b.ports[1]]; info = port.info
        anchor_age = st.last_valid_age_us(time.monotonic())
        anchor_recv = st.last_valid_received_mono
        art_sample = st.last_valid_sample_us
        art_value = st.last_valid_value_centi
        art_frame = st.frame_us
        time.sleep(0.2)
        payload = P.TEMP_HEAD.pack(info.boot, 1) + P.TEMP_ENTRY.pack(1, 0, art_value, art_sample)
        fr_dup = P.Frame(P.TEMP, 0, 4242, art_frame, payload)
        h.e._on_temp(port, 4242, fr_dup, time.monotonic())
        h.sync()
        age_after = st.last_valid_age_us(time.monotonic())
        note("h01_repeat_valid_same_sample_not_younger",
             st.status == 0 and st.last_valid_received_mono == anchor_recv
             and age_after >= anchor_age + 100_000,
             before_us=anchor_age, after_us=age_after,
             same_received_mono=(st.last_valid_received_mono == anchor_recv))
        return h, vb, b
    except Exception:
        h.close(); raise


def nohistory_two_boards_stop():
    h = H()
    try:
        # board A = valid 42.3; board B is forced to report status 6 before ever valid | ZH: 板A=有效42.3； B 板被迫在状态 6 生效之前报告
        vA, bA = add_sim(h, 82, (1,), 4230)
        vB = S.make_l1(uid=bytes([83]) * 12, roles=(1,), temp_value=4420)
        vB.set_temperature(1, status=6)
        h.e.add_simulator(vB)
        assert h.wait(lambda: len(h.e.boards) == 2 and all(b.info for b in h.e.boards.values()), 3)
        bB = next(b for b in h.e.boards.values() if b.key != bA.key)
        h.w._select_board(bA.key); h.w._set_page(UI.PAGE_HEALTH); h.sync()
        force_temp(h, bA, vA)   # A valid | ZH: 有效的
        force_temp(h, bB, vB)   # B status 6, no valid history | ZH: B 状态 6，无有效历史记录
        h.w._select_board(bB.key); h.sync()
        htB = h.w.health_body.text()
        stB = bB.temps.get(1)
        note("h01_no_history_no_invented_number",
             stB is not None and stB.status == 6 and not stB.ever_valid
             and stB.last_valid_value_centi is None and "已过期（无历史有效值）" in htB
             and "上次" not in htB,
             status=stB.status if stB else None, ever_valid=stB.ever_valid if stB else None,
             text=htB[:200])

        # B becomes valid 44.2, A remains 42.3 - switching shows each board's number | ZH: B 变为有效 44.2，A 保持 42.3 - 切换显示每块板的编号
        vB.set_temperature(1, status=0, value=4420, sample_us=vB.now())
        force_temp(h, bB, vB)
        htB2 = h.w.health_body.text()
        h.w._select_board(bA.key); h.sync()
        htA = h.w.health_body.text()
        note("h01_two_boards_different_temperature",
             "44.2 °C" in htB2 and "42.3 °C" in htA and "44.2" not in htA,
             a=htA[:120], b=htB2[:120])

        # stop capture then recover: force 6 while capturing, stop, then fresh 25.0 C | ZH: 停止捕获然后恢复：捕获时强制 6，停止，然后新鲜 25.0 C
        ok, _ = h.e.start_capture(bA.key, mode=2, single=False, mhz=10000)
        assert ok; assert h.wait(lambda: bA.state == "capturing", 2)
        force_temp(h, bA, vA, status=6)
        assert bA.temps[1].status == 6
        h.e.stop_capture(bA.key)
        assert h.wait(lambda: bA.state == "idle", 2)
        force_temp(h, bA, vA, status=0, value=2500, sample_us=vA.now())
        h.w._select_board(bA.key); h.sync()
        ht = h.w.health_body.text()
        note("h01_stop_then_recover",
             bA.state == "idle" and bA.temps[1].status == 0 and bA.temps[1].value_centi == 2500
             and "25.0 °C" in ht and "有效" in ht,
             state=bA.state, value=bA.temps[1].value_centi, text=ht[:160])

        # disconnect (single-role board gets cleared) -> offline text | ZH: 断开连接（单角色板被清除）-> 离线文本
        h.e.disconnect_board(bA.key); h.sync()
        ht = h.w.health_body.text(); sb = h.w.sb_temp.text()
        note("h01_disconnect_shows_offline",
             "离线" in ht and "离线" in sb,
             state=bA.state, ports=list(bA.ports), temps=len(bA.temps), text=ht[:160], sb_temp=sb)
    finally:
        h.close()


def reboot_clears_and_wrap():
    h = H()
    try:
        vb, b = add_sim(h, 84, (1,), 4230)
        h.w._set_page(UI.PAGE_HEALTH); h.sync()
        force_temp(h, b, vb)
        old_last = b.temps[1].last_valid_value_centi
        old_boot = b.info.boot
        # reboot the simulator: new boot, then the board re-handshakes via request_info | ZH: 重新启动模拟器：新启动，然后板通过 request_info 重新握手
        vb.reset(boot=4242)
        vb.set_temperature(1, status=0, value=1110, sample_us=vb.now())
        assert h.e.request_info(b.key)
        assert h.wait(lambda: b.info is not None and b.info.boot == 4242, 3)
        h.sync()
        fresh_state = b.temps.get(1)
        note("h01_reboot_clears_old_last_valid",
             b.info.boot == 4242 and (fresh_state is None or not fresh_state.ever_valid or
                                      fresh_state.last_valid_value_centi != old_last),
             old_boot=old_boot, new_boot=b.info.boot,
             state_after=(None if fresh_state is None else
                          {"status": fresh_state.status, "ever_valid": fresh_state.ever_valid,
                           "last_valid": fresh_state.last_valid_value_centi}))
        force_temp(h, b, vb)
        ht = h.w.health_body.text()
        note("h01_reboot_new_value", "11.1 °C" in ht and "有效" in ht, text=ht[:160])

        # ---- wrap semantics on the real engine state (synthetic TEMP frames) ---- | ZH: ---- 将语义包装在真实的引擎状态（合成 TEMP 帧）上 ----
        port = h.e._board_control_port(b); info = port.info; assert info is not None
        def frame(value, sample, frame_us, seq):
            payload = P.TEMP_HEAD.pack(info.boot, 1) + P.TEMP_ENTRY.pack(1, 0, value, sample)
            return P.Frame(P.TEMP, 0, seq, frame_us, payload)
        def deliver(fr, now):
            seq = fr.seq
            h.e._on_temp(port, seq, fr, now)
        now = time.monotonic()
        # new sample across 32-bit wrap: sample near max, frame.us just after wrap | ZH: 跨 32 位换行的新样本：样本接近最大值，换行后的frame.us
        s1, f1 = 0xFFFFF000, 0xFFFFF100
        deliver(frame(1234, s1, f1, 9001), now); h.sync()
        st = b.temps[1]
        note("h01_wrap_true_new_accepted", st.status == 0 and st.value_centi == 1234,
             status=st.status, value=st.value_centi, sample=st.last_valid_sample_us)
        # old same sample reappears with status 0 AFTER it was marked expired -> must stay 6 | ZH: 旧的相同样本在被标记为过期后重新出现，状态为 0 -> 必须保持 6
        st.status = 6; st.value_centi = None; st.sample_us = None
        deliver(frame(1234, s1, 0x00000200, 9002), now)
        note("h01_expired_same_sample_not_revived", st.status == 6 and st.value_centi is None,
             status=st.status, value=st.value_centi)
        # a genuinely new sample after wrap is accepted (sample differs) | ZH: 接受包装后的真正新样品（样品不同）
        s2, f2 = 0x00001100, 0x00001200
        deliver(frame(567, s2, f2, 9003), now); h.sync()
        note("h01_wrap_new_sample_after_reject", st.status == 0 and st.value_centi == 567,
             status=st.status, value=st.value_centi)
    finally:
        h.close()


def record_status6_truth():
    h = H()
    td = tempfile.TemporaryDirectory()
    try:
        vb, b = add_sim(h, 85, (1,), 4230)
        h.w._set_page(UI.PAGE_HEALTH); h.sync()
        force_temp(h, b, vb)
        ok, msg = h.e.start_capture(b.key, mode=2, single=False, mhz=10000); assert ok, msg
        assert h.wait(lambda: b.state == "capturing", 2), b.state
        assert h.wait(lambda: b.session.frames >= 4, 2), "capture produced no DATA"
        d = Path(td.name) / "h01rec"
        ok, msg = h.e.start_recording(b.key, d); assert ok, msg
        force_temp(h, b, vb, status=6)
        assert h.wait(lambda: b.recorder is not None and b.recorder.n >= 1, 1), "no recorded DATA"
        # temp_hist must contain a break (None, 6), not the stale 42.3 | ZH: temp_hist 必须包含中断 (None, 6)，而不是过时的 42.3
        hist = b.temp_hist.get(1)
        last_hist = hist[-1] if hist else None
        note("h01_hist_break_not_fake_valid",
             last_hist is not None and last_hist[1] is None and last_hist[2] == 6,
             last_hist=last_hist)
        h.e.stop_recording(b.key); h.sync()
        rec = R.Recording(d)
        ev = rec.temps[-1]["entries"][0]
        note("h01_record_keeps_status6_real_state",
             ev["status"] == 6 and ev.get("value_centi") is None
             and ev.get("last_valid_value_centi") == 4230,
             entry=ev)
        # replay at that time: must NOT show an invented valid value | ZH: 当时的重播：不得显示发明的有效值
        loaded = h.w._load_recording(d)
        h.sync()
        assert loaded, h.w.rec_msg.text()
        h.w.replay_t = 9999.0
        h.w._refresh_health_history()
        txt = h.w.health_body.text()
        note("h01_replay_expired_not_fake_valid",
             "已过期" in txt and "42.3 °C" not in txt,
             text=txt[:200])
    finally:
        try: rec.close()
        except Exception: pass
        try:
            if h.w.recording is not None:
                h.w.recording.close(); h.w.recording = None
        except Exception: pass
        h.close()
        td.cleanup()


def main():
    runners = [("sequence", sequence_case), ("no_history_two_boards_stop", nohistory_two_boards_stop),
               ("reboot_clears_and_wrap", reboot_clears_and_wrap), ("record_status6_truth", record_status6_truth)]
    for name, fn in runners:
        try:
            r = fn()
            if isinstance(r, tuple): r[0].close()
        except Exception as exc:
            res[name] = {"passed": False, "error": f"{type(exc).__name__}: {exc}",
                         "trace": traceback.format_exc()[-1500:]}
            traceback.print_exc()
    # 修复历史输出隔离：默认写入临时目录，绝不再默认覆盖历史证据；如需归档请显式设置 ARRAYREADER_H01_RESULT_OUT。
    import tempfile as _tempfile
    out = Path(os.environ.get("ARRAYREADER_H01_RESULT_OUT") or (Path(_tempfile.gettempdir()) / "arrayreader_repair03_h01_result.json"))
    out.parent.mkdir(parents=True, exist_ok=True)
    print("h01_result_out=" + str(out))
    out.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v.get("passed") for k, v in res.items()}, ensure_ascii=False))
    return 0 if all(v.get("passed") for v in res.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
