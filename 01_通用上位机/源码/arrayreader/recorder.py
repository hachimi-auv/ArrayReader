"ZH: 版本化原始录制、时间索引重播和 CSV 导出。\n\n记录是一个目录：manifest.json（人类可读）、frames.bin（完整\n与收到的数据帧完全相同）、index.jsonl（偏移量/序列/时间）和\ntemps.jsonl。  该模块中没有任何内容与设备通信。\n\nEN: Versioned raw recording, time-indexed replay and CSV export.\n\nA recording is a directory: manifest.json (human-readable), frames.bin (complete\nwire DATA frames exactly as received), index.jsonl (offset/seq/time) and\ntemps.jsonl.  Nothing in this module talks to a device."
from __future__ import annotations
from .i18n import tr as _tr

import csv
import json
import math
import queue
import struct
import threading
import time
from bisect import bisect_right
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import numpy as np

from . import protocol as P
from . import r16

SCHEMA = "arrayreader.recording/1"


def _clone_calibration(value):
    """ZH: 录制清单中的标定快照独立深拷贝，避免后续改库/改板影响历史记录。 EN: Independent deep copy of the calibration snapshot in the recording manifest so later library/board changes never affect history."""
    if value is None:
        return None
    try:
        return copy.deepcopy(value)
    except Exception:
        try:
            return json.loads(json.dumps(value, ensure_ascii=False, default=str))
        except Exception:
            return dict(value) if isinstance(value, dict) else value


class RecordingError(ValueError):
    "ZH: 当记录帧未通过 CRC/长度验证时引发。\n\nEN: Raised when a recording frame fails CRC/length validation."


class RecordingOverflow(RuntimeError):
    "ZH: 当写入器积压超过其有界队列时引发。\n\nEN: Raised when the writer backlog exceeds its bounded queue."


def iso_utc(unix_s: float) -> str:
    return datetime.fromtimestamp(unix_s, timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def info_to_dict(info: P.Info) -> dict:
    return {
        "minor": info.minor, "role": info.role, "model": info.model,
        "uid_hex": info.uid_hex, "boot": info.boot, "rows": info.rows, "cols": info.cols,
        "fmt": info.fmt, "map_id": info.map_id, "max_acq": info.max_acq,
        "max_port": info.max_port, "caps": info.caps,
        "app_version": info.app_version, "hw_revision": info.hw_revision,
        "version_state": info.version_state, "version_problem": info.version_problem,
        "temp_sources": [{"id": d.source_id, "kind": d.kind, "period_ms": d.period_ms}
                         for d in info.temp_sources],
        "temp_problem": info.temp_problem,
        "bidir": None if info.bidir is None else {
            "ext_version": info.bidir.ext_version, "flags": info.bidir.flags,
            "port_count": info.bidir.port_count, "profile_id": info.bidir.profile_id,
            "profile_rev": info.bidir.profile_rev, "rows_pins": list(info.bidir.rows_pins),
            "cols_pins": list(info.bidir.cols_pins), "limits": list(info.bidir.limits)},
        "bidir_problem": info.bidir_problem, "tlvs_hex": [[t, v.hex()] for t, v in info.tlvs],
        "data_len": info.data_len,
    }


def _read_jsonl(path: Path):
    out = []
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            try:
                out.append(json.loads(line))
            except Exception:
                break  # a partially written trailing line after a crash is ignored | ZH: 崩溃后部分写入的尾行被忽略
    return out


class RecordingWriter:
    "ZH: 具有专用磁盘线程的流写入器。\n\n    add_frame() 仅入队：引擎线程永远不会阻塞文件 I/O。\n    文件以独占方式打开，并且非空目录永远不会被覆盖。\n    调用 close(reason) 来刷新队列并写入完成清单。\n\nEN: Streaming writer with a dedicated disk thread.\n\n    add_frame() only enqueues: the engine thread never blocks on file I/O.\n    Files are opened exclusively and a non-empty directory is never overwritten.\n    Call close(reason) to flush the queue and write the completion manifest."

    def __init__(self, directory, context: dict, write_delay_s: float = 0.0):
        self.dir = Path(directory)
        if self.dir.exists():
            try:
                nonempty = any(self.dir.iterdir())
            except OSError:
                nonempty = True
            if nonempty:
                raise FileExistsError(_tr("msg.c74491c5ffa5") + str(self.dir))
        else:
            self.dir.mkdir(parents=True, exist_ok=False)
        self.manifest_path = self.dir / "manifest.json"
        # exclusive creation (xb) -- never truncate an old recording | ZH: 独占创作 (xb)——绝不截断旧录音
        self._frames = open(self.dir / "frames.bin", "xb")
        self._index = open(self.dir / "index.jsonl", "x", encoding="utf-8", newline="\n")
        self._temps = open(self.dir / "temps.jsonl", "x", encoding="utf-8", newline="\n")
        self.manifest = {
            "schema": SCHEMA, "status": "recording", "created_utc": iso_utc(time.time()),
            "app_version": context.get("app_version"),
            "board": context.get("board", {}), "session": context.get("session", {}),
            "info_by_role": context.get("info_by_role", {}),
            "calibration": _clone_calibration(context.get("calibration")),
            # ZH: 任务10/12/13：采集会话开始时冻结的接线/阵列几何快照；旧记录无该字段仍按默认逻辑坐标读取。 EN: Wiring/array geometry snapshot frozen at session start (tasks 10/12/13); old records without it stay readable as default logical coordinates.
            "wiring": context.get("wiring"),
            # ZH: 任务10/12/13：传感器档案/路径/补偿/曲线与几何上下文（录制开始时冻结；旧记录无该字段仍可读）。 EN: Sensor profile/path/compensation/curve and geometry context frozen at recording start (older records without it stay readable).
            "sensor_context": context.get("sensor_context"),
            # ZH: 12：录制开始时冻结的传感器档案完整快照（自包含；旧记录无该字段时由 calibration 旧链路读取）。 EN: Complete sensor-profile snapshot frozen at recording start (self-contained; older records without it fall back to calibration).
            "sensor_profile": _clone_calibration(context.get("sensor_profile")),
            # ZH: 采集时实际使用的组件版本/方案/配置/映射快照；旧记录没有该字段仍可读。
            # EN: Component versions/scheme/profile/mapping snapshot actually used at capture time; old records without it stay readable.
            "components": context.get("components"),
            "time_base": {"host": "monotonic_ns", "device": "microseconds_u32_wrapping"},
            "counts": {"frames": 0, "gaps": 0, "duplicates": 0, "stale": 0,
                       "bad_crc": 0, "temp_events": 0, "index_rows": 0,
                       "data_frames": 0},
            "files": {"frames": "frames.bin", "index": "index.jsonl", "temps": "temps.jsonl"},
            "recovery": {"in_progress": True},
            "end_reason": None, "ended_utc": None,
        }
        self._write_manifest()
        self._offset = 0
        self.n = 0
        self.closed = False
        self.error: Optional[str] = None
        self.overflow = False
        self.write_delay_s = float(write_delay_s or 0.0)
        self._written = 0
        self._temp_written = 0
        self._flushes = 0
        self._q = queue.Queue(maxsize=20000)
        self._thread = threading.Thread(target=self._writer_loop, name="RecordingWriter", daemon=True)
        self._thread.start()

    @property
    def backlog(self) -> int:
        return self._q.qsize()

    def _write_manifest(self):
        tmp = self.manifest_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self.manifest, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.manifest_path)

    def _writer_loop(self):
        while True:
            item = self._q.get()
            if item is None:
                break
            try:
                if self.write_delay_s:
                    time.sleep(self.write_delay_s)
                if item[0] == "frame":
                    _, blob, rec = item
                    self._frames.write(blob)
                    self._index.write(json.dumps(rec, separators=(",", ":")) + "\n")
                    self._written += 1
                    if self._written % 32 == 0:
                        self._frames.flush()
                        self._index.flush()
                        self._flushes += 1
                elif item[0] == "temp":
                    self._temps.write(json.dumps(item[1], ensure_ascii=False,
                                                 separators=(",", ":")) + "\n")
                    self._temp_written += 1
            except Exception as exc:  # keep error for the engine to notice | ZH: 保留错误以便引擎注意到
                self.error = f"{type(exc).__name__}: {exc}"
                break
        for f in (self._frames, self._index, self._temps):
            try:
                f.flush()
            except Exception:
                pass

    def add_frame(self, frame: P.Frame, recv_mono_ns: int, recv_wall_ns: int,
                  gaps: int = 0, duplicates: int = 0, stale: int = 0):
        if self.closed:
            return
        blob = frame.pack()
        off = self._offset
        rec = {"i": self.n, "offset": off, "len": len(blob), "seq": frame.seq,
               "us": frame.us, "recv_mono_ns": recv_mono_ns, "recv_unix_ns": recv_wall_ns}
        self._offset += len(blob)
        self.n += 1
        c = self.manifest["counts"]
        c["frames"] = self.n
        c["data_frames"] = self.n
        c["gaps"] = c.get("gaps", 0) + int(gaps)
        c["duplicates"] = c.get("duplicates", 0) + int(duplicates)
        c["stale"] = c.get("stale", 0) + int(stale)
        try:
            self._q.put_nowait(("frame", blob, rec))
        except queue.Full:
            self.overflow = True
            raise RecordingOverflow(_tr("msg.9931e79f0a92"))

    def note_stat(self, *, gaps: int = 0, duplicates: int = 0, stale: int = 0):
        c = self.manifest["counts"]
        c["gaps"] = c.get("gaps", 0) + int(gaps)
        c["duplicates"] = c.get("duplicates", 0) + int(duplicates)
        c["stale"] = c.get("stale", 0) + int(stale)

    def add_temp_event(self, event: dict):
        if self.closed:
            return
        self.manifest["counts"]["temp_events"] = self.manifest["counts"].get("temp_events", 0) + 1
        try:
            self._q.put_nowait(("temp", event))
        except queue.Full:
            self.overflow = True

    def close(self, reason: str, counters: dict | None = None):
        if self.closed:
            return
        self.closed = True
        if self._thread.is_alive():
            try:
                self._q.put(None, timeout=10)
            except Exception:
                pass
            try:
                self._thread.join(timeout=30)
            except Exception:
                pass
        for f in (self._frames, self._index, self._temps):
            try:
                f.flush()
                f.close()
            except Exception:
                pass
        c = self.manifest["counts"]
        c["frames"] = self.n
        c["data_frames"] = self.n
        c["index_rows"] = self._written
        c["index_lines"] = self._written
        if counters:
            for k, v in counters.items():
                c.setdefault(k, v)
        self.manifest["integrity"] = {
            "index_matches": self._written == self.n,
            "ok": (self._written == self.n) and not self.error and not self.overflow,
            "frames": self.n, "index_rows": self._written,
            "crc_checked_on_read": True,
        }
        if self.error:
            self.manifest["writer_error"] = self.error
        if self.overflow:
            self.manifest["writer_error"] = "writer queue overflow"
        self.manifest["status"] = "complete"
        self.manifest["end_reason"] = reason
        self.manifest["ended_utc"] = iso_utc(time.time())
        self.manifest["recovery"] = {"in_progress": False, "recoverable_prefix": True}
        self._write_manifest()


class Recording:
    "ZH: 记录目录的只读视图（也在进程重新启动后）。\n\nEN: Read-only view of a recording directory (also after a process restart)."

    def __init__(self, path):
        self.path = Path(path)
        if self.path.is_file():
            self.path = self.path.parent
        mp = self.path / "manifest.json"
        self.manifest = json.loads(mp.read_text(encoding="utf-8"))
        self.schema = self.manifest.get("schema")
        self.status = self.manifest.get("status")
        self.incomplete = self.status != "complete"
        self.index = _read_jsonl(self.path / "index.jsonl")
        self.temps = _read_jsonl(self.path / "temps.jsonl")
        self.n = len(self.index)
        self._fh = None
        self._times_s = None
        self._unwrapped_us = None
        if self.index:
            base = self.index[0]["recv_mono_ns"]
            self._times_s = np.array([(x["recv_mono_ns"] - base) / 1e9 for x in self.index])
        self.info = self._pick_info()
        self.rows = int(self.info.get("rows", 0))
        self.cols = int(self.info.get("cols", 0))
        self.data_len = int(self.info.get("data_len", 0))

    def _pick_info(self):
        infos = self.manifest.get("info_by_role", {})
        for k in ("1", 1):
            if str(k) in infos:
                return infos[str(k)]
        for v in infos.values():
            return v
        return {}

    def _open(self):
        if self._fh is None:
            self._fh = open(self.path / "frames.bin", "rb")
        return self._fh

    def close(self):
        if self._fh is not None:
            self._fh.close()
            self._fh = None

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()

    def record(self, i: int) -> dict:
        return self.index[i]

    def raw_frame(self, i: int) -> bytes:
        "ZH: 读取并完全验证一个存储的帧（长度 + CRC + 数据类型）。\n\nEN: Read and fully validate one stored frame (length + CRC + DATA type)."
        rec = self.index[i]
        fh = self._open()
        fh.seek(rec["offset"])
        blob = fh.read(rec["len"])
        if len(blob) != rec["len"]:
            raise RecordingError(_tr("msg.e7882992f58d"))
        try:
            fr = P.unpack_frame(blob)
        except P.ProtocolError as exc:
            raise RecordingError(_tr("msg.a63e9572917b") + str(exc))
        if fr.kind != P.DATA:
            raise RecordingError(_tr("msg.44cf9f7e5459"))
        if self.data_len and len(fr.payload) != self.data_len:
            raise RecordingError(_tr("msg.ce68a2987cb8"))
        return blob

    def payload(self, i: int) -> bytes:
        blob = self.raw_frame(i)
        return blob[16:-2]

    def codes(self, i: int) -> np.ndarray:
        payload = self.payload(i)
        if len(payload) != self.data_len:
            raise RecordingError("frame payload length does not match matrix")
        return np.frombuffer(payload, dtype="<u2").copy()

    def check_integrity(self) -> dict:
        "ZH: 验证每个索引行/帧（由显式验证使用，而不是自动验证）。\n\nEN: Validate every index row/frame (used by explicit verification, not auto)."
        bad = []
        for i in range(self.n):
            rec = self.index[i]
            try:
                blob = self.raw_frame(i)
                if len(blob) != rec["len"]:
                    raise RecordingError("len")
            except Exception as exc:
                bad.append({"i": i, "error": str(exc)})
        return {"n": self.n, "bad": bad, "ok": not bad}

    def time_seconds(self) -> np.ndarray:
        return self._times_s if self._times_s is not None else np.zeros(0)

    def duration_s(self) -> float:
        return float(self._times_s[-1]) if self._times_s is not None and len(self._times_s) else 0.0

    def index_at_time(self, t_s: float) -> int:
        if not self.n:
            return -1
        return max(0, min(self.n - 1, int(bisect_right(self._times_s, t_s)) - 1))

    def temp_at(self, t_s: float):
        "ZH: 最新温度事件不在 t_s 之后（相对于第一帧时间）。\n\nEN: Latest temperature event not after t_s (relative to first frame time)."
        if not self.temps or not self.index:
            return None
        base = self.index[0]["recv_mono_ns"]
        best = None
        for ev in self.temps:
            tt = (ev.get("recv_mono_ns", 0) - base) / 1e9
            if tt <= t_s:
                best = ev
            else:
                break
        return best


def open_recording(path) -> Recording:
    return Recording(path)


def _hms(ns: int) -> str:
    try:
        return iso_utc(ns / 1e9)
    except Exception:
        return ""


def export_point_csv(rec: Recording, row: int, col: int, out_path):
    "ZH: 导出一个逻辑单元（从 0 开始）的原始代码 + 解码欧姆 + 质量。\n\nEN: Export raw code + decoded ohm + quality for one logical cell (0-based)."
    if not (0 <= row < rec.rows and 0 <= col < rec.cols):
        raise ValueError("cell out of range")
    out_path = Path(out_path)
    off = 2 * (row * rec.cols + col)
    with open(out_path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["frame", "seq", "t_us", "host_utc", "host_rel_s", "row1", "col1",
                    "code", "resistance_ohm", "resistance_kohm", "quality"])
        for i in range(rec.n):
            idx = rec.index[i]
            payload = rec.payload(i)
            code = struct.unpack_from("<H", payload, off)[0]
            ohm = r16.R16_LUT[code]
            q = r16.quality_of(code)
            w.writerow([i, idx["seq"], idx["us"], _hms(idx["recv_unix_ns"]),
                        f"{rec._times_s[i]:.6f}", row + 1, col + 1, code,
                        "" if math.isnan(ohm) else f"{ohm:.4f}",
                        "" if math.isnan(ohm) else f"{ohm / 1000:.6f}",
                        r16.QUALITY_LABEL[q]])
    rec.close()
    return out_path


def export_matrix_csv(rec: Recording, frame_index: int, out_path):
    "ZH: 逐行导出解码快照以及所有原始代码。\n\nEN: Export a decoded snapshot plus all raw codes, row by row."
    i = max(0, min(rec.n - 1, int(frame_index)))
    codes = rec.codes(i)
    out_path = Path(out_path)
    with open(out_path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["row1", "col1", "code", "resistance_ohm", "quality"])
        for r in range(rec.rows):
            for c in range(rec.cols):
                code = int(codes[r * rec.cols + c])
                ohm = r16.R16_LUT[code]
                w.writerow([r + 1, c + 1, code,
                            "" if math.isnan(ohm) else f"{ohm:.4f}",
                            r16.QUALITY_LABEL[r16.quality_of(code)]])
    rec.close()
    return out_path


def export_temp_csv(rec: Recording, out_path):
    "ZH: 导出挂钟和相对时间中的独立温度事件流。\n\nEN: Export the independent temperature event stream in wall-clock and relative time."
    out_path = Path(out_path)
    base = rec.index[0]["recv_mono_ns"] if rec.index else 0
    with open(out_path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["host_utc", "host_rel_s", "frame_us", "boot", "source_id", "kind",
                    "status", "value_c", "value_centi_c", "sample_us", "age_us"])
        for ev in rec.temps:
            for e in ev.get("entries", []):
                st = e.get("status")
                val = e.get("value_centi")
                w.writerow([_hms(ev.get("recv_unix_ns", 0)),
                            f"{(ev.get('recv_mono_ns', base) - base) / 1e9:.6f}",
                            ev.get("frame_us", 0), ev.get("boot", 0),
                            e.get("source_id"), e.get("kind"), st,
                            "" if st != 0 or val is None else f"{val / 100.0:.2f}",
                            "" if st != 0 or val is None else val,
                            e.get("sample_us", 0), e.get("age_us", 0)])
    return out_path


def recording_summary(path) -> dict:
    rec = Recording(path)
    try:
        return {"path": str(rec.path), "n": rec.n, "rows": rec.rows, "cols": rec.cols,
                "duration_s": rec.duration_s(), "board": rec.manifest.get("board", {}),
                "session": rec.manifest.get("session", {}),
                "status": rec.manifest.get("status"), "end_reason": rec.manifest.get("end_reason"),
                "created_utc": rec.manifest.get("created_utc"), "n_temps": len(rec.temps)}
    finally:
        rec.close()
