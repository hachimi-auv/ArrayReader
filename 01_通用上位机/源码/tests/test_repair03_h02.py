"""H02 host-side UI tests: mode list follows real INFO mode_table/per role and
statusbar distinguishes request / ACK / valid frames / UI draw; limit wording.
"""
from __future__ import annotations
import json, os, sys, time, traceback
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", str(Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"))
HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
sys.path.insert(0, str(SRC))
from arrayreader import engine as E, simulator as S, protocol as P
from arrayreader.ui import mainwindow as UI
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QSettings, QTemporaryDir

app = QApplication.instance() or QApplication([])
app.setStyle("Fusion")
res = {}


def note(case, passed, **kw):
    res[case] = {"passed": bool(passed), **kw}
    print(case, json.dumps(res[case], ensure_ascii=False)[:1500], flush=True)


class H:
    def __init__(self):
        self.e = E.Engine(); self.e.start = lambda: None
        self.td = QTemporaryDir()
        qs = QSettings(self.td.path() + "/s.ini", QSettings.IniFormat)
        self.w = UI.MainWindow(qs, engine=self.e)
        self.w.resize(1366, 768); self.w.show(); self.sync()

    def wait(self, pred, timeout=3.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.e.tick(); app.processEvents()
            if pred(): return True
            time.sleep(0.002)
        return bool(pred())

    def sync(self):
        app.processEvents(); self.w.refresh(); app.processEvents()

    def add(self, vb):
        old_keys = set(self.e.boards)
        self.e.add_simulator(vb)
        assert self.wait(lambda: len(self.e.boards) > len(old_keys)
                         and all(b.info for b in self.e.boards.values()), 3)
        newkeys = [k for k in self.e.boards if k not in old_keys]
        b = self.e.boards[newkeys[0]]
        self.w._select_board(b.key); self.sync()
        return b

    def close(self):
        try:
            self.w._closed = True; self.w.timer.stop(); self.w.hide(); app.processEvents()
        except Exception: pass
        self.e.shutdown()


def states(w):
    mc = w.mode_combo
    out = {}
    for i in range(mc.count()):
        it = mc.model().item(i)
        out[str(mc.itemText(i))] = {"data": mc.itemData(i), "enabled": bool(it.isEnabled()) if it else None}
    return out


def h02_capability_modes():
    h = H()
    try:
        vb = S.make_l1(uid=bytes([71]) * 12, roles=(1, 2))
        vb.mode_table = ((1, 500000), (2, 500000))   # same B/P2 advertisement as the C simulator
        b = h.add(vb)
        st = states(h.w)
        note("h02_c_like_L1_modes_follow_info",
             st["B"]["enabled"] and st["P2"]["enabled"] and not st["F"]["enabled"]
             and h.w._allowed_modes(b) == (1, 2),
             modes=st, allowed=h.w._allowed_modes(b))
        h.w.mode_combo.setCurrentIndex(h.w.mode_combo.findData(1)); h.sync()
        note("h02_idle_mode_follows_selection",
             "B" in h.w.sb_items["mode"].text() and "待采集" in h.w.sb_items["mode"].text(),
             mode_text=h.w.sb_items["mode"].text(), request=h.w.sb_items["request"].text())
        # explicit selection of a disabled item must not be possible via model flag
        idxf = h.w.mode_combo.findData(3)
        note("h02_F_disabled_in_combo",
             not h.w.mode_combo.model().item(idxf).isEnabled(),
             f_enabled=h.w.mode_combo.model().item(idxf).isEnabled())

        # switch device to legacy L1 (no mode_table -> only P2 per engine fallback)
        vb2 = S.make_l1(uid=bytes([72]) * 12, roles=(1,))
        b2 = h.add(vb2); st2 = states(h.w)
        note("h02_switch_device_legacy_only_P2",
             st2["P2"]["enabled"] and not st2["B"]["enabled"] and not st2["F"]["enabled"]
             and h.w._allowed_modes(b2) == (2,),
             modes=st2, allowed=h.w._allowed_modes(b2), current=h.w.mode_combo.currentData())
        # switch back: B & P2 enabled again; F disabled
        h.w._select_board(b.key); h.sync(); st3 = states(h.w)
        note("h02_switch_device_back",
             st3["B"]["enabled"] and st3["P2"]["enabled"] and not st3["F"]["enabled"],
             modes=st3, current=h.w.mode_combo.currentData())

        # remove USB1 of C-like board: control port falls back to role2; same mode declaration
        h.e.disconnect_port(b.ports[1]); h.sync()
        ps = h.e._board_control_port(b)
        note("h02_switch_port_after_disconnect",
             ps is not None and ps.role == 2 and h.w._allowed_modes(b) == (1, 2),
             control_role=getattr(ps, "role", None), allowed=h.w._allowed_modes(b),
             ports=list(b.ports))

        # reconnect the same simulated device: both ports/INFO again; UI option list must
        # survive the disconnect and be rebuilt from the new port generation.
        h.e.add_simulator(vb)
        assert h.wait(lambda: len(b.ports) == 2, 3), b.ports
        h.sync()
        p2 = h.e._board_control_port(b)
        note("h02_reconnect_restores_control_modes",
             p2 is not None and p2.role == 1 and h.w._allowed_modes(b) == (1, 2)
             and h.w.mode_combo.model().item(h.w.mode_combo.findData(1)).isEnabled()
             and h.w.mode_combo.currentData() in (1, 2),
             control_role=getattr(p2, "role", None), allowed=h.w._allowed_modes(b),
             current=h.w.mode_combo.currentData(), ports=list(b.ports))
    finally:
        h.close()


def h02_bidir_direction_modes():
    import dataclasses
    h = H()
    try:
        vb = S.make_bidir("2x3")
        b = h.add(vb)
        # the bidir draft announces only P2 for FWD and REV in its limits
        d1 = h.w._allowed_modes(b)
        h.w.dir_combo.setCurrentIndex(h.w.dir_combo.findData(2)); h.sync()
        d2 = h.w._allowed_modes(b)
        note("h02_bidir_uses_bidir_limits",
             d1 == (2,) and d2 == (2,) and h.w.mode_combo.findData(2) >= 0
             and h.w.mode_combo.model().item(h.w.mode_combo.findData(2)).isEnabled()
             and not h.w.mode_combo.model().item(h.w.mode_combo.findData(1)).isEnabled(),
             fwd=d1, rev=d2, current_dir=h.w.dir_combo.currentData())
        # simulated future capability: FWD allows B, REV allows P2 only.
        info = b.info
        newbi = dataclasses.replace(info.bidir, limits=((1, 1, 10000), (2, 2, 10000)))
        ni = dataclasses.replace(info, bidir=newbi)
        h.e._board_control_port(b).info = ni
        for role in list(b.infos):
            b.infos[role] = ni
        h.w._mode_sig = None
        h.w.dir_combo.setCurrentIndex(h.w.dir_combo.findData(1)); h.sync()
        fwd_enabled = (h.w.mode_combo.model().item(h.w.mode_combo.findData(1)).isEnabled(),
                       h.w.mode_combo.model().item(h.w.mode_combo.findData(2)).isEnabled())
        h.w.dir_combo.setCurrentIndex(h.w.dir_combo.findData(2)); h.sync()
        rev_enabled = (h.w.mode_combo.model().item(h.w.mode_combo.findData(1)).isEnabled(),
                       h.w.mode_combo.model().item(h.w.mode_combo.findData(2)).isEnabled())
        note("h02_bidir_direction_specific_modes_follow_limits",
             fwd_enabled == (True, False) and rev_enabled == (False, True),
             fwd_b_p2=fwd_enabled, rev_b_p2=rev_enabled,
             fwd_allowed=h.w._allowed_modes(b))
    finally:
        h.close()


def h02_status_fields_and_limit():
    h = H()
    try:
        vb = S.make_l1(uid=bytes([73]) * 12, roles=(2,))  # USB2 only: declared max 10 Hz
        b = h.add(vb)
        ok, msg = h.e.start_capture(b.key, mode=2, single=False, mhz=500000)
        note("h02_overlimit_says_declared_not_measured",
             (not ok) and "当前声明上限 10 Hz" in msg and "实测" not in msg,
             ok=ok, message=msg)
        ok2, msg2 = h.e.start_capture(b.key, mode=3, single=False, mhz=10000)
        note("h02_undeclared_mode_still_blocked", (not ok2) and bool(msg2), message=msg2)

        ok3, msg3 = h.e.start_capture(b.key, mode=2, single=False, mhz=10000)
        assert ok3, msg3
        assert h.wait(lambda: b.state == "capturing" and b.session is not None, 3)
        # allow a few DATA frames for the valid-frame field
        assert h.wait(lambda: len(b.rate_times) > 0, 2)
        h.sync()
        texts = {k: h.w.sb_items[k].text() for k in ("mode", "request", "rate", "recv", "draw")}
        note("h02_statusbar_distinguishes_request_ack_recv_draw",
             "请求 10 Hz" in texts["request"] and "ACK 确认 10 Hz" in texts["rate"]
             and texts["recv"].startswith("有效收帧") and texts["draw"].startswith("界面绘制")
             and texts["mode"].startswith("P2"),
             texts=texts)
        h.e.stop_capture(b.key); assert h.wait(lambda: b.state == "idle", 3)
        h.sync()
        idle = {k: h.w.sb_items[k].text() for k in ("mode", "request", "rate")}
        note("h02_after_stop_shows_requested_config_not_ack",
             "待采集" in idle["mode"] and "请求" in idle["request"] and "ACK 确认 —" in idle["rate"],
             texts=idle)
    finally:
        h.close()


def h02_source_wording():
    src = (SRC / "arrayreader" / "engine.py").read_text(encoding="utf-8")
    note("h02_no_measured_limit_wording",
         "实测上限" not in src and "该端口当前声明上限" in src,
         present=("该端口当前声明上限" in src), old_present=("实测上限" in src))


def main():
    for fn in (h02_capability_modes, h02_bidir_direction_modes, h02_status_fields_and_limit, h02_source_wording):
        try:
            fn()
        except Exception as exc:
            res[fn.__name__] = {"passed": False, "error": f"{type(exc).__name__}: {exc}",
                                "trace": traceback.format_exc()[-1500:]}
            traceback.print_exc()
    out = ROOT / "08_验证" / "待复验" / "双端01" / "host" / "修复03" / "h02_result.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v.get("passed") for k, v in res.items()}, ensure_ascii=False))
    return 0 if all(v.get("passed") for v in res.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
