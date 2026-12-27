"ZH: 主机 <-> 板跟踪 JSONL（双向）的独立解码报告。\n\n用法： python -m arrayreader.interop TRACE.jsonl [--out report.json]\n\n这是主机端的正式解析器路径：CRC/framing -> INFO/TLV/semver ->\nACK/授权/速率 -> TEMP 语义 -> R16 矩阵/质量。\n\nEN: Independent decode report for a host<->board trace JSONL (both directions).\n\nUsage: python -m arrayreader.interop TRACE.jsonl [--out report.json]\n\nThis is the host side's formal parser path: CRC/framing -> INFO/TLV/semver ->\nACK/authorization/rate -> TEMP semantics -> R16 matrix/quality."
from __future__ import annotations

import json
import sys
from pathlib import Path

from . import protocol as P
from . import r16


def _summarise_info(info: P.Info):
    return {"model": info.model, "role": info.role, "uid_hex": info.uid_hex,
            "boot": info.boot, "rows": info.rows, "cols": info.cols, "map_id": info.map_id,
            "minor": info.minor, "max_acq": info.max_acq, "max_port": info.max_port,
            "caps": info.caps, "app_version": info.app_version,
            "hw_revision": info.hw_revision, "version_state": info.version_state,
            "temp_sources": [{"id": d.source_id, "kind": d.kind, "period_ms": d.period_ms}
                             for d in info.temp_sources],
            "bidir": None if info.bidir is None else {
                "flags": info.bidir.flags, "port_count": info.bidir.port_count,
                "profile_id": info.bidir.profile_id, "profile_rev": info.bidir.profile_rev,
                "n_rows_pins": len(info.bidir.rows_pins),
                "n_cols_pins": len(info.bidir.cols_pins), "limits": list(info.bidir.limits)},
            "data_len": info.data_len}


def analyse(path):
    "ZH: 解码每一行并生成证据级报告（无硬件）。\n\nEN: Decode every line and produce an evidence-grade report (no hardware)."
    lines = []
    for i, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        d = json.loads(line)
        blob = bytes.fromhex(d["hex"].replace(" ", ""))
        try:
            fr = P.unpack_frame(blob)
        except Exception as exc:
            lines.append({"line": i, "case": d.get("case"), "error": str(exc)})
            continue
        rec = {"line": i, "case": d.get("case"), "role": d.get("role"),
               "direction": d.get("direction"), "kind": fr.name(), "sid": fr.sid,
               "seq": fr.seq, "us": fr.us, "len": len(fr.payload), "crc_ok": True}
        if fr.kind == P.INFO:
            try:
                info = P.parse_info(fr)
                rec["info"] = _summarise_info(info)
            except Exception as e:
                rec["error"] = str(e)
        elif fr.kind == P.ACK:
            a = P.parse_ack(fr.payload)
            rec["ack"] = {"original": P.TYPE_NAMES.get(a["original"], a["original"]),
                          "result": a["result"], "result_text": P.ACK_TEXT.get(a["result"], ""),
                          "mhz": a["mhz"]}
        elif fr.kind == P.STATUS:
            rec["status"] = P.parse_status(fr.payload)
        elif fr.kind == P.TEMP:
            rec["temp_head"] = {"boot": int.from_bytes(fr.payload[:4], "little"),
                                "count": fr.payload[4] if len(fr.payload) > 4 else None}
            ents = []
            if len(fr.payload) >= 5:
                for i in range(5, len(fr.payload) - 7, 8):
                    sid, st, val, smp = P.TEMP_ENTRY.unpack_from(fr.payload, i)
                    ents.append({"source_id": sid, "status": st, "value_centi": val,
                                 "value_c": None if st else round(val / 100.0, 2),
                                 "sample_us": smp})
            rec["temps"] = ents
        elif fr.kind == P.DATA:
            n = len(fr.payload) // 2
            codes = [int(x) for x in __import__("struct").unpack("<%dH" % n, fr.payload)]
            bad = [c for c in codes if c > r16.MAX_CODE]
            rec["points"] = n
            rec["quality_counts"] = {q: sum(1 for c in codes if r16.quality_of(c) == q)
                                     for q in ("ok", "saturated", "over_range", "invalid", "reserved")}
            rec["first6_codes"] = codes[:6]
            rec["last3_codes"] = codes[-3:]
            rec["last3_quality"] = [r16.quality_of(c) for c in codes[-3:]]
            rec["first_ohm"] = r16.R16_LUT[codes[0]] if codes else None
            if n == 144:
                rec["r1c1_ohm"] = r16.R16_LUT[codes[0]]
            if n == 960:
                rec["r1c1_ohm"] = r16.R16_LUT[codes[0]]
                rec["r24c37_ohm"] = r16.R16_LUT[codes[23 * 40 + 36]]
        lines.append(rec)

    summary = {"lines": len(lines), "errors": [x for x in lines if "error" in x],
               "info": [x["info"] for x in lines if "info" in x],
               "ack": [x["ack"] for x in lines if "ack" in x],
               "temps": [x for x in lines if "temps" in x],
               "data": [x for x in lines if "points" in x]}
    # semantic flags used for acceptance evidence | ZH: 用于接受证据的语义标志
    flags = {"rate_limit_observed": any(
        x.get("ack", {}).get("result") == P.ACK_RATE_LIMIT for x in lines),
        "ack_ok_observed": any(x.get("ack", {}).get("result") == 0 for x in lines),
        "has_144_points": any(x.get("points") == 144 for x in lines),
        "has_temp_value": any(t.get("status") == 0 and t.get("value_centi") == 4230
                              for x in lines for t in x.get("temps", [])),
        "all_ack_roles_have_info": all(
            any(i["role"] == x.get("role") for i in summary["info"])
            for x in lines if "ack" in x),
    }
    return {"trace": str(path), "summary": summary, "flags": flags, "frames": lines}


def main(argv=None):
    argv = argv or sys.argv[1:]
    if not argv:
        print("usage: python -m arrayreader.interop TRACE.jsonl [--out report.json]")
        return 2
    path = argv[0]
    out = None
    if "--out" in argv:
        out = argv[argv.index("--out") + 1]
    rep = analyse(path)
    txt = json.dumps(rep, ensure_ascii=False, indent=1, default=str)
    if out:
        Path(out).write_text(txt, encoding="utf-8")
    print(json.dumps(rep["flags"], ensure_ascii=False))
    print("lines:", rep["summary"]["lines"], "errors:", len(rep["summary"]["errors"]))
    for x in rep["summary"]["info"]:
        print("INFO", x["model"], x["role"], x["rows"], x["cols"], x.get("app_version"),
              x.get("hw_revision"), x.get("temp_sources"), "bidir" if x.get("bidir") else "")
    for x in rep["summary"]["temps"]:
        print("TEMP", x.get("case"), x["temps"])
    return 0 if not rep["summary"]["errors"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
