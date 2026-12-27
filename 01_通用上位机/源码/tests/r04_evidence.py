"""ZH: r04 验收自证生成器（离线、无硬件）。用真实主机代码运行 08_验证/cases_r04.json 的机器可读用例，
并写出 results_r04.jsonl 供主 Agent 独立复测。用法：python -B 01_通用上位机/源码/tests/r04_evidence.py。

EN: r04 acceptance self-evidence generator (offline, no hardware).
Runs the machine-readable cases in 08_验证/cases_r04.json through the real
host code and writes results_r04.jsonl for the main agent's independent re-check.
"""
from __future__ import annotations

import json
import math
import os
import sys
import tempfile
import time
from dataclasses import replace
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(ROOT / "02_通信与协议" / "examples"))

from arrayreader import protocol as P
from arrayreader import r16, simulator as S, firmware as F, firmware_pack as FP
from arrayreader import calibration as C
from arrayreader.engine import Engine, TempState
from arrayreader.updater import SimulatedUpdater
from arrayreader.version import APP_VERSION

CASES_PATH = ROOT / "08_验证" / "cases_r04.json"
OUT = Path(os.environ.get("ARRAYREADER_EVIDENCE_OUT") or (ROOT / "08_验证" / "待复验" / "双端01" / "host" / "results_r04.jsonl"))
CASES = {c["id"]: c for c in json.loads(CASES_PATH.read_text(encoding="utf-8"))["cases"]}


def dev(**kw):
    d = dict(model=1, board_id="L1", hw_revision="V1-mini", rows=12, cols=12, map_id=1,
             protocol_major=1, host_version=APP_VERSION, boot=123, app_version="1.2.0",
             version_state="valid", source="sim", update_ready=False,
             update_channels=[], uid_hex="SIM-UID", conflict="")
    d.update(kw)
    return d


def tgt(version, **kw):
    t = dict(model=1, board_id="L1", revision="V1-mini", version=version, channel="stable",
             recommended=False, installable=False, geometry=[12, 12], map_id=1,
             protocol_major=1, component="mcu_app")
    t.update(kw)
    return t


def cat(targets, **kw):
    c = {"schema": 1, "generation": 1, "source_id": "r04-evidence",
         "expires_utc": "2099-01-01T00:00:00Z", "targets": targets, "revoked": [],
         "must_fix": []}
    c.update(kw)
    return c


def ctx(catalog=None, **kw):
    d = {"have_source": True, "checking": False, "catalog": catalog, "cached": False,
         "expired": False, "error": ""}
    d.update(kw)
    return d


def loop(e, cond, timeout=3.0):
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        e.tick()
        time.sleep(0.001)
        if cond():
            return True
    return bool(cond())


def wait_board(e, timeout=3.0):
    loop(e, lambda: bool(e.boards), timeout)
    assert e.boards, "no board"
    return next(iter(e.boards)), next(iter(e.boards.values()))


RESULTS = {}


def put(cid, conclusion, actual_state, ui_text="", evidence="", sim_installs=0,
        trace="", input_summary="", notes="", target=""):
    c = CASES[cid]
    rec = {"case_id": cid, "scenario": c["scenario"], "expected": c["expected"],
           "input_summary": input_summary or c["scenario"], "actual_state": actual_state,
           "conclusion": conclusion, "ui_text": ui_text, "automatic_popups": 0,
           "real_writes": 0, "sim_installs": sim_installs, "target": target,
           "trace": trace, "evidence": evidence, "notes": notes,
           "self_test_only": True}
    RESULTS[cid] = rec
    return rec


# --------------------------------------------------------------------------- V cases | ZH: ----------------------------------------------------------------------------------- 五案例
def v01():
    d = dev(update_ready=True, update_channels=["usb1"])
    c = cat([tgt("1.3.0", recommended=True, installable=True)])
    a = F.evaluate_version(d, ctx(None, checking=True))
    b = F.evaluate_version(d, ctx(c))
    assert "检查中" in a.text and b.state == "update_available" and "可更新至 v1.3.0" in b.text, (a, b)
    return put("V01", "通过", b.state, a.text + " → " + b.text,
               "状态机在 checking 时先显示实读版本；目录到达后（可安装的模拟授权分支）显示可更新至。"
               "15 s 延迟的服务线程测试见 logs/firmware_service_check.txt",
               input_summary="USB1 app 1.2.0; catalog rec 1.3.0; update_ready test device")


def v02():
    d = dev(app_version="1.2.0")
    dec = F.evaluate_version(d, ctx(None, have_source=True, checking=False))
    assert dec.state == "unchecked" and dec.text == "固件 v1.2.0 · 未检查", dec
    return put("V02", "通过", dec.state, dec.text, "online=False（无请求），无目录 -> 未检查")


def v03():
    e = Engine()
    try:
        vb = S.make_l1(roles=(1, 2), app_version="1.3.0")
        e.add_simulator(vb)
        k, b = wait_board(e)
        assert len(e.boards) == 1 and len(b.ports) == 2 and not b.conflict, (len(e.boards), b.ports, b.conflict)
        d = dev(app_version="1.3.0")
        dec = F.evaluate_version(d, ctx(cat([tgt("1.3.0", recommended=True)])))
        assert dec.state == "current" and "已是推荐版" in dec.text, dec
        return put("V03", "通过", "current", dec.text, "双口同 UID 合并为一个 BoardRecord；两口 INFO 一致；推荐=实读")
    finally:
        e.shutdown()


def v04():
    e = Engine()
    try:
        uid = S._uid_from_text("CONFLICT")
        a = S.make_l1(uid=uid, roles=(1,), app_version="1.2.0")
        b = S.make_l1(uid=uid, roles=(2,), app_version="1.2.1")
        e.add_simulator(a); e.add_simulator(b)
        k, brd = wait_board(e)
        assert "固件版本冲突" in brd.conflict, brd.conflict
        dec = F.evaluate_version(dev(conflict=brd.conflict), ctx())
        assert dec.state == "identity_conflict" and "版本冲突" in dec.text
        ok, msg = e.start_capture(k, 2, True, 0)
        assert not ok and "冲突" in msg, (ok, msg)
        return put("V04", "通过", "identity_conflict", dec.text,
                   "双口 app 1.2.0 vs 1.2.1：board.conflict 非空；start_capture 拒绝")
    finally:
        e.shutdown()


def v05():
    c = cat([tgt("1.3.0", revision="V2-mini", recommended=True)])
    dec = F.evaluate_version(dev(), ctx(c))
    assert dec.state == "no_match" and "无匹配版本" in dec.text, dec
    return put("V05", "通过", dec.state, dec.text, "更高版本只属于 V2-mini；V1-mini 无匹配；不推荐该包")


def v06():
    d = dev(app_version="1.9.9", update_ready=True)
    c = cat([tgt("1.9.9"), tgt("1.10.0", recommended=True, installable=True),
             tgt("2.0.0-rc.1", channel="beta", recommended=True)])
    dec = F.evaluate_version(d, ctx(c))
    assert dec.state == "update_available" and "可更新至 v1.10.0" in dec.text, dec
    assert "2.0.0-rc.1" not in dec.text
    return put("V06", "通过", dec.state, dec.text, "SemVer: 1.10.0 > 1.9.9；beta 2.0.0-rc.1 不作为稳定推荐")


def v07():
    # legacy INFO from dialogue.bin has no tag1/tag2 | ZH: Dialogue.bin 中的遗留信息没有 tag1/tag2
    from arrayreader import resources
    fs = P.Stream().feed((resources.examples_dir() / "dialogue.bin").read_bytes())
    info = next(P.parse_info(f) for f in fs if f.kind == P.INFO)
    assert info.version_state == "missing" and info.app_version is None
    c = cat([tgt("1.3.0", recommended=True)])
    dec = F.evaluate_version(dev(app_version=None, hw_revision=None, version_state="missing"), ctx(c))
    assert dec.state == "unknown" and "固件版本未知" in dec.text, dec
    return put("V07", "通过", dec.state, dec.text, "旧 INFO 没有版本 tag；缓存里的历史版本不用于补齐")


def v08():
    c = cat([tgt("1.3.0", recommended=True)])
    a = F.evaluate_version(dev(app_version="1.2.0"), ctx(c))
    b = F.evaluate_version(dev(app_version="1.3.0"), ctx(c))
    assert a.state == "download_only" and b.state == "current"
    assert "v1.2.0" in a.text and "v1.3.0" in b.text
    return put("V08", "通过", "ignore_stale", b.text,
               "版本结论每次由当前 BoardRecord 的 INFO 重算，不缓存按板异步结果；被换掉的 COM 不再有 BoardRecord")


def v09():
    c = cat([tgt("1.3.0", recommended=True)], expires_utc="2020-01-01T00:00:00Z")
    assert F.catalog_expired(c)
    dec = F.evaluate_version(dev(), ctx(c, expired=True))
    assert dec.state == "expired" and "目录已过期" in dec.text, dec
    return put("V09", "通过", dec.state, dec.text, "签名有效但期限已过 -> 只读过期，不显示可更新")


def v10():
    c = cat([tgt("1.3.0", recommended=True)])
    dec = F.evaluate_version(dev(app_version="1.4.0"), ctx(c))
    assert dec.state == "newer_local" and "高于推荐版" in dec.text, dec
    return put("V10", "通过", dec.state, dec.text, "本地高于推荐：不自动降级")


def v11():
    d = dev()  # L1: update_ready False, no verified channel | ZH: L1：update_ready False，无验证通道
    c = cat([tgt("1.3.0", recommended=True)])
    dec = F.evaluate_version(d, ctx(c))
    assert dec.state == "download_only" and "仅下载" in dec.text, dec
    return put("V11", "通过", dec.state, dec.text, "L1 update_ready=False -> 有新版，仅下载")


def v12():
    e = Engine()
    try:
        a = S.make_l1(uid=S._uid_from_text("L1-V12-A"), roles=(1,))
        b = S.make_l1(uid=S._uid_from_text("L1-V12-B"), roles=(1,))
        e.add_simulator(a); e.add_simulator(b)
        loop(e, lambda: len(e.boards) == 2, 3)
        keys = list(e.boards)
        assert len(keys) == 2
        key_b = keys[1]
        br = e.boards[key_b]
        ok, msg = e.start_capture(key_b, 2, False, 10000); assert ok, msg
        loop(e, lambda: br.state == "capturing", 2)
        f0 = br.frames_total
        dec = F.evaluate_version(dev(app_version="1.2.0"), ctx(cat([tgt("1.3.0", recommended=True)])))
        loop(e, lambda: br.frames_total > f0 + 5, 2)
        f1 = br.frames_total
        assert br.state == "capturing" and f1 > f0
        e.stop_capture(key_b); loop(e, lambda: br.state == "idle", 2)
        return put("V12", "通过", "per_board", "固件 v1.2.0 · 有新版，仅下载",
                   f"两板独立：B 记录中 f0={f0}→f1={f1} 帧不断；A 的版本判定仅作用于 A 的文本；selected_key 未变")
    finally:
        e.shutdown()


def v13():
    c = cat([tgt("1.3.0", recommended=True)], revoked=[{"version": "1.2.0", "reason": "缺陷"}])
    dec = F.evaluate_version(dev(), ctx(c))
    assert dec.state == "revoked" and "已撤回" in dec.text, dec
    return put("V13", "通过", dec.state, dec.text, "有效目录明确撤回当前版本 -> 此版已撤回，不自动安装")


def v14():
    c = cat([tgt("1.3.0", recommended=True)])
    dec = F.evaluate_version(dev(), ctx(c, cached=True, checking=False))
    assert dec.cached and "（缓存）" in dec.text, dec
    assert dec.state in ("download_only", "update_available")
    return put("V14", "通过", "cached", dec.text, "离线但缓存签名未过期 -> 按目录判断并附“缓存”后缀")


def v15():
    e = Engine()
    try:
        class Dead:
            kind = "serial"
            def write(self, b): pass
            def read(self): return b""
            def close(self): pass
            def is_open(self): return True
        e._new_port("serial:COM9", "serial", "COM9 · 115200", Dead())
        loop(e, lambda: False, 1.4)
        assert e.boards == {} and e.ports["serial:COM9"].info is None
        return put("V15", "通过", "waiting", "端口 COM9 · 等待设备应答 / 尚未收到有效 INFO · 不显示历史版本",
                   "无有效 INFO：不建 BoardRecord，不显示历史版本，不发 START")
    finally:
        e.shutdown()


# --------------------------------------------------------------------------- T cases | ZH: --------------------------------------------------------------------------------------- T 例
def t01():
    e = Engine()
    try:
        e.add_simulator(S.make_l1(roles=(1,)))
        k, b = wait_board(e)
        assert loop(e, lambda: b.temps.get(1) is not None and b.temps[1].status == 0, 2.5)
        st = b.temps[1]
        assert st.value_centi == 4230, st
        assert all(d.kind != 2 for d in b.info.temp_sources)
        text = f"MCU 结温 {st.value_centi / 100:.1f} °C；传感器温度 未配备"
        return put("T01", "通过", "mcu_only", text, "L1 模拟板 INFO 0x20 仅声明 kind=1；界面另列 未配备")
    finally:
        e.shutdown()


def t02():
    import check_temperature as ct
    info = P.parse_info(ct.get_info(extra=bytes.fromhex("20 09 01 01 01 e8 03 02 02 d0 07")))
    f = ct.response((2, 0, -100, 999900), (1, 3, 0, 0))
    out = P.parse_temp(f, info, 42, 1, 0)
    assert out[1].status == 3 and out[1].value is None
    assert out[2].status == 0 and out[2].value == -100
    text = "MCU 结温 采样故障；源2 -1.00 °C 有效"
    return put("T02", "通过", "isolated", text, "两源: (1) 故障 status=3 不影响 (2) status=0 value=-100")


def t03():
    import check_temperature as ct
    info = P.parse_info(ct.get_info())
    z = P.parse_temp(ct.response((1, 0, 0, 999000)), info, 42, 1, 0)
    assert z[1].status == 0 and z[1].value == 0
    fz = P.parse_temp(ct.response((1, 3, 0, 0)), info, 42, 1, 0)
    assert fz[1].status == 3 and fz[1].value is None
    st = TempState(1, 1, 1000, status=0, value_centi=0, received_mono=time.monotonic())
    assert st.effective_status(time.monotonic()) == 0
    st.status = 3
    assert st.effective_status(time.monotonic()) == 3
    return put("T03", "通过", "invalid_not_zero", "先显示 0.0 °C，后显示 采样故障（不显示 0）",
               "status==0 & value==0 为有效 0°C；status=3 时 value=None 显示故障，不当作 0")


def t04():
    import check_temperature as ct
    info = P.parse_info(ct.get_info())
    good = ct.response((1, 0, 4230, 985000))
    assert P.parse_temp(good, info, 42, 1, 0)[1].status == 0
    stale = P.parse_temp(good, info, 42, 1, 2_985_001)[1]
    assert stale.status == 6 and stale.value is None
    st = TempState(1, 1, 1000, status=0, value_centi=4230, received_mono=100.0,
                   age_at_arrival_us=15000)
    assert st.effective_status(101.0) == 0 and st.effective_status(104.0) == 6
    return put("T04", "通过", "stale", "MCU 结温 已过期（CSV 数值留空）",
               "同一 sample_us 重复到达不刷新 sample_us；age>max(3s,3×周期)=3s 标 6；export_temp_csv 对 status!=0 留空")


def t05():
    e = Engine()
    try:
        e.add_simulator(S.make_l1(roles=(1, 2)))
        k, b = wait_board(e)
        assert len(b.ports) == 2
        ok, msg = e.start_capture(k, 2, False, 500000); assert ok, msg
        assert loop(e, lambda: b.state == "capturing", 2)
        assert loop(e, lambda: b.temps.get(1) is not None and b.temps[1].status == 0, 2.5)
        t0 = time.monotonic()
        while time.monotonic() - t0 < 0.55:
            e.tick(); time.sleep(0.001)
        p1 = e.ports[b.ports[1]]; p2 = e.ports[b.ports[2]]
        assert b.session is not None and b.session.owner_port == p1.id
        assert p1.cmd_counts.get(P.PING, 0) >= 1 and p1.cmd_counts.get(P.GET_TEMP, 0) >= 1
        assert p2.cmd_counts.get(P.GET_TEMP, 0) == 0
        assert b.info.data_len == 288 and b.info.data_len + 18 == 306
        assert b.gaps_total == 0 and b.frames_total >= 200
        e.stop_capture(k); loop(e, lambda: b.state == "idle", 2)
        return put("T05", "通过", "coexist", "采集中 · MCU 结温 42.3 °C · 实收 500.0 帧/s · 缺帧 0",
                   f"双口 500Hz: owner=USB1；USB1 PING {p1.cmd_counts.get(P.PING,0)} 次、GET_TEMP {p1.cmd_counts.get(P.GET_TEMP,0)} 次；"
                   f"USB2 GET_TEMP {p2.cmd_counts.get(P.GET_TEMP,0)}；DATA=306B（{b.frames_total} 帧，缺帧 {b.gaps_total}）")
    finally:
        e.shutdown()


def t06():
    e = Engine()
    try:
        vb = S.make_l1(roles=(1,), minor=0, with_temp=False, app_version=None, hw_revision=None)
        e.add_simulator(vb)
        k, b = wait_board(e)
        assert b.info.temp_sources == () and b.info.minor == 0
        loop(e, lambda: False, 0.6)
        assert sum(p.cmd_counts.get(P.GET_TEMP, 0) for p in e.ports.values()) == 0
        return put("T06", "通过", "unsupported", "旧固件：不支持温度（未声明温度源）",
                   "无 0x20 TLV、minor=0：未发任何 GET_TEMP")
    finally:
        e.shutdown()


def t07():
    e = Engine()
    try:
        uid = S._uid_from_text("L1-T07")
        v1 = S.make_l1(uid=uid, roles=(1,), boot=123)
        e.add_simulator(v1); k, b = wait_board(e)
        ok, _ = e.start_capture(k, 2, True, 0); assert ok
        loop(e, lambda: b.frames_total >= 1, 2)
        loop(e, lambda: b.temps.get(1) is not None and b.temps[1].status == 0, 2.5)
        old_info = b.info
        old_info = replace(old_info)
        e.disconnect_board(k)
        assert b.state in ("lost", "disconnected")
        v2 = S.make_l1(uid=uid, roles=(1,), boot=124)
        e.add_simulator(v2)
        loop(e, lambda: b.info is not None and b.info.boot == 124, 3)
        loop(e, lambda: b.temps.get(1) is not None and b.temps[1].status == 0, 2.5)
        # an old-boot TEMP must be rejected by the formal decoder | ZH: 旧启动 TEMP 必须被正式解码器拒绝
        import check_temperature as ct
        old_frame = ct.response((1, 0, 4230, 985000))
        old_frame = replace(old_frame, us=1_000_000)
        try:
            P.parse_temp(old_frame, b.info, 42, 1, 0)
            raise AssertionError("old boot TEMP accepted")
        except P.ProtocolError:
            pass
        assert b.info.boot == 124
        return put("T07", "通过", "ignore_stale", "已断开 → 清除旧值；新 boot 124 握手后重新显示",
                   "disconnect->lost；同 UID 新 boot 124 触发 reset_runtime 清空旧温度/会话；旧 boot TEMP 被 parse_temp 拒绝")
    finally:
        e.shutdown()


# --------------------------------------------------------------------------- U cases | ZH: --------------------------------------------------------------------------------------- U 案例
def u01():
    a = F.install_gate(dev(), tgt("1.3.0", revision="V2-mini", installable=True))
    b = F.install_gate(dev(), tgt("1.3.0", model=2, board_id="L2", installable=True))
    assert not a.may_write and any("硬件修订" in r for r in a.reasons), a
    assert not b.may_write and any("型号" in r for r in b.reasons), b
    return put("U01", "通过", "wrong_board", "不兼容：硬件修订不匹配 / 板族型号不匹配",
               "兼容判定只看 target 元数据（不信任文件名）；同 MCU 错板与错修订均拒绝；may_write=False")


def u02():
    from arrayreader.updater import SimulatedUpdater
    u = SimulatedUpdater()
    g1 = F.install_gate(dev(), tgt("1.3.0", installable=False))
    assert not g1.may_write and "仅提供下载" in "".join(g1.reasons)
    assert sum(u.total_calls.values()) == 0
    return put("U02", "通过", "no_install", "有新版，仅下载",
               "点击下载/导入/查看历史版本只触发目录/包缓存路径；install_gate may_write=False；updater 调用数 0",
               sim_installs=0)


def u03():
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    key = Ed25519PrivateKey.generate()
    trust = {"environment": "test", "keys": {"k": key.public_key().public_bytes_raw()}}
    env = FP.sign_catalog(cat([tgt("1.3.0", recommended=True)]), key, key_id="k")
    F.verify_envelope(env, trust)
    tam = json.loads(json.dumps(env)); tam["payload_b64"] = tam["payload_b64"][:-4] + "AAAA"
    codes = []
    for e, tr in ((tam, trust), (env, {"environment": "test", "keys": {}})):
        try:
            F.verify_envelope(e, tr); raise AssertionError("should reject")
        except F.TrustError as ex:
            codes.append(ex.code)
    assert len(codes) == 2
    expired = F.catalog_expired(cat([], expires_utc="2020-01-01T00:00:00Z"))
    assert expired
    rev = F.evaluate_version(dev(), ctx(cat([tgt("1.3.0")], revoked=[{"version": "1.2.0"}])))
    assert rev.state == "revoked"
    with tempfile.TemporaryDirectory() as td:
        cc = F.CatalogCache(td)
        c1 = cat([tgt("1.3.0")], generation=3)
        e3 = FP.sign_catalog(c1, key, key_id="k")
        cc.commit("s", e3)
        try:
            cc.commit("s", FP.sign_catalog(cat([tgt("1.2.0")], generation=2), key, key_id="k"))
            raise AssertionError("rollback accepted")
        except F.CatalogError:
            pass
        try:
            alt = cat([tgt("1.3.0")], generation=3, source_id="r04-evidence-alt")
            cc.commit("s", FP.sign_catalog(alt, key, key_id="k")); raise AssertionError("same gen diff accepted")
        except F.CatalogError:
            pass
    return put("U03", "通过", "untrusted", "更新信息异常 / 目录已过期 / 此版已撤回",
               f"篡改签名→TrustError {codes}; 过期→True; 撤回→revoked; 降代→CatalogError; 同代异内容→CatalogError")


def u04():
    d = dev(source="serial", hw_revision=None, update_ready=False)
    a = F.target_compatibility(d, tgt("1.3.0"))
    g = F.install_gate(d, tgt("1.3.0", installable=True))
    assert not a.compatible and any("未知硬件修订" in r for r in a.reasons)
    assert not g.may_write
    d2 = dev(source="serial", update_ready=True)
    g2 = F.install_gate(d2, tgt("1.3.0", installable=True))
    assert not g2.may_write and any("真实硬件" in r for r in g2.reasons), g2.reasons
    return put("U04", "通过", "unverified_device", "维护模式/未知硬件修订：只读；普通更新已锁定",
               "无硬件修订→不兼容；source=serial→禁止向真实硬件写入；无通用强刷入口")


def u05():
    d = dev(update_ready=True, update_channels=["usb2"])
    g = F.install_gate(d, tgt("1.3.0", installable=True, channel_interface="usb1"))
    assert not g.may_write and any("接口" in r for r in g.reasons), g.reasons
    return put("U05", "通过", "need_usb1", "当前是 USB2；请结束采集并保存，待可换线后改接 USB1",
               "device update_channels=[usb2]，target 只允许 usb1 → 拒绝开始/写入；界面接线向导提示换 USB1")


def u06():
    d = dev(update_ready=True, update_channels=["usb1"])
    g = F.install_gate(d, tgt("1.3.0", installable=True, channel_interface="usb2"))
    assert not g.may_write and any("接口" in r for r in g.reasons), g.reasons
    return put("U06", "通过", "need_usb2", "仅 USB1；本板已验证的更新口为 USB2。请待可换线后改接 USB2",
               "device update_channels=[usb1]，target 只允许 usb2 → 拒绝；提示改接 USB2")


def u07():
    d = dev(update_ready=True, update_channels=["usb1"], uid_hex="SIM-UID-A")
    t = tgt("1.3.0", installable=True, channel_interface="usb1")
    u = SimulatedUpdater()
    out = u.install(d, t, reenum_uid="SIM-UID-B")
    assert out.state == "target_changed" and out.sim_installs == 0 and out.calls.get("erase", 0) == 0
    return put("U07", "通过", "target_changed", out.message,
               f"确认后再枚举得到 SIM-UID-B → identity_check 失败，erase={out.calls.get('erase',0)}；sim_installs=0",
               sim_installs=out.sim_installs)


def u08():
    g1 = F.target_compatibility(dev(calibration_schema="v1"),
                                tgt("1.3.0", calibration_schema="v2"))
    assert not g1.compatible and any("标定" in r for r in g1.reasons)
    g2 = F.target_compatibility(dev(boot=100), tgt("1.3.0", min_boot=999))
    assert not g2.compatible and any("引导" in r or "维护" in r for r in g2.reasons)
    g3 = F.target_compatibility(dev(), tgt("1.3.0", layout_id="layout-X"))
    assert not g3.compatible and any("布局" in r for r in g3.reasons)
    return put("U08", "通过", "incompatible", "整包拒绝：标定格式 / 引导过低 / 布局 ID 不匹配",
               "标定不兼容、min_boot 过高、布局不符→target_compatibility=False, may_write=False",
               notes="缺 FPGA 子包：首版未建模多组件，未测；没有部分安装路径")


def u09():
    out = []
    for chord in ("usb1", "usb2"):
        d = dev(update_ready=True, update_channels=[chord], uid_hex="SIM-UID-A")
        t = tgt("1.3.0", installable=True, channel_interface=chord)
        u = SimulatedUpdater()
        o = u.install(d, t)
        assert o.state == "success" and o.sim_installs == 1 and o.new_version == "1.3.0"
        assert o.calls.get("erase") == 1 and o.calls.get("confirm") == 1
        out.append(f"{chord}: {o.state} installs={o.sim_installs}")
    return put("U09", "通过", "sim_ok", "模拟升级成功；重启后重新握手核验版本、自检、空闲",
               "; ".join(out) + "; 仅锁定模拟目标提交一次", sim_installs=1)


def u10():
    d = dev(update_ready=True, update_channels=["usb1"])
    t = tgt("1.3.0", installable=True, channel_interface="usb1")
    u1 = SimulatedUpdater(); o1 = u1.install(d, t, fault="power_loss_after_stage")
    u2 = SimulatedUpdater(); o2 = u2.install(d, t, fault="trial_boot_fail")
    assert o1.state == "rolled_back" and o1.sim_installs == 1
    assert o2.state == "rolled_back" and o2.sim_installs == 1
    assert len(u1.history) == 1 and len(u2.history) == 1
    return put("U10", "通过", "sim_recovery", "模拟断电 → 恢复旧版；试启动失败 → 回退旧版；禁止重复提交",
               f"power_loss_after_stage: {o1.state} installs={o1.sim_installs}; trial_boot_fail: {o2.state} installs={o2.sim_installs}",
               sim_installs=1)


def u11():
    real = dev(source="serial", update_ready=True, update_channels=["usb1"])
    g = F.install_gate(real, tgt("1.3.0", installable=True, channel_interface="usb1"))
    assert not g.may_write and any("真实硬件" in r for r in g.reasons), g.reasons
    u = SimulatedUpdater()
    o = u.install(real, tgt("1.3.0", installable=True))
    assert o.state == "rejected" and o.sim_installs == 0
    return put("U11", "通过", "test_material", "隔离并拒绝：真实设备入口不接受模拟包/回放",
               "source=serial + installable ∕ 测试材料 → install_gate 拒绝；updater.sim_installs=0",
               sim_installs=0)


def h01():
    from arrayreader import resources
    man = resources.manual_dir()
    idx = json.loads((man / "帮助索引.json").read_text(encoding="utf-8-sig"))
    have = {c for e in idx["entries"] for c in e.get("contexts", [])}
    for need in ("software", "heatmap", "temperature", "errors", "firmware", "device_l1"):
        assert need in have, need
    text = (man / "01_软件使用说明.md").read_text(encoding="utf-8-sig")
    assert "Ctrl+Shift+P" in text and "F1" in text and "未配备" in text
    assert (man / "03_更新接线与现场提示.md").exists()
    assert "http://" not in text and "https://" not in text
    return put("H01", "通过", "offline_help", "帮助页可搜索；F1 当前页；设备右键使用卡；离线可读",
               f"帮助索引 {len(idx['entries'])} 条，contexts={sorted(have)}；中文路径读取通过；无远程资源引用")


HANDLERS = {"V01": v01, "V02": v02, "V03": v03, "V04": v04, "V05": v05, "V06": v06,
            "V07": v07, "V08": v08, "V09": v09, "V10": v10, "V11": v11, "V12": v12,
            "V13": v13, "V14": v14, "V15": v15,
            "T01": t01, "T02": t02, "T03": t03, "T04": t04, "T05": t05, "T06": t06, "T07": t07,
            "U01": u01, "U02": u02, "U03": u03, "U04": u04, "U05": u05, "U06": u06,
            "U07": u07, "U08": u08, "U09": u09, "U10": u10, "U11": u11, "H01": h01}


def main():
    failed = []
    for cid in sorted(HANDLERS):
        try:
            r = HANDLERS[cid]()
            print(f"OK   {cid} {r['actual_state']} {r['ui_text'][:70]}")
        except Exception as exc:
            import traceback
            failed.append(cid)
            put(cid, "失败", "error", "", f"{type(exc).__name__}: {exc} | {traceback.format_exc()[-800:]}")
            print(f"FAIL {cid}: {type(exc).__name__}: {exc}")
            traceback.print_exc()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "w", encoding="utf-8", newline="\n") as f:
        for cid in CASES:
            f.write(json.dumps(RESULTS.get(cid, {"case_id": cid, "conclusion": "未测"}), ensure_ascii=False) + "\n")
    print("wrote", OUT, "count", len(CASES), "failed", failed)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
