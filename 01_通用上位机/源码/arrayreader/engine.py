"""Host engine: per-port byte streams, protocol state machines and sessions.

One Engine owns all ports and boards.  A background thread calls tick() a few
hundred times per second; UI reads state under the same lock and never blocks
the protocol loop with painting or disk prompts.  Recording is buffered and
flushed per frame so a stop or disconnect leaves a readable, complete prefix.
"""
from __future__ import annotations

import os
import secrets
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import numpy as np

from . import protocol as P
from .recorder import RecordingWriter, RecordingOverflow, info_to_dict
from .simulator import VirtualBoard
from .transport import SerialTransport, SimTransport
from .version import APP_VERSION


@dataclass
class LogEvent:
    no: int
    wall: float
    level: str
    source: str
    text: str


@dataclass
class Request:
    kind: int
    payload: bytes = b""
    sid: int = 0
    timeout: float = 0.3
    retries: int = 2
    priority: int = 5
    tag: str = ""
    order: int = 0
    mode: int = 0
    single: bool = False
    mhz: int = 0
    direction: int = 0
    guard: tuple = ()          # (board_key, connection_generation, boot, role)


@dataclass
class Pending:
    req: Request
    seq: int
    frame: bytes
    deadline: float
    retries_left: int
    sent_at: float


@dataclass
class Session:
    sid: int
    boot: int
    mode: int
    single: bool
    mhz_req: int
    mhz_ack: int
    direction: int
    owner_port: str
    started_at: float
    started_wall: float
    owner_generation: int = 0
    active: bool = True
    seq_last: Optional[int] = None
    frames: int = 0
    gaps: int = 0
    duplicates: int = 0
    old: int = 0
    first_us: Optional[int] = None
    first_frame_at: Optional[float] = None
    last_frame_at: Optional[float] = None
    last_us: Optional[int] = None
    stop_reason: str = ""
    end_at: Optional[float] = None


@dataclass
class TempState:
    source_id: int
    kind: int
    period_ms: int
    status: int = -1          # -1 尚未读取 / 0..6 protocol status
    value_centi: Optional[int] = None
    sample_us: Optional[int] = None
    frame_us: int = 0
    received_mono: float = 0.0
    age_at_arrival_us: int = 0
    ever_valid: bool = False
    last_update_wall: float = 0.0
    # ---- last valid sample cache: survives a current status of 6/invalid.
    # Kept separately from the "current" value so invalid data is never faked.
    last_valid_value_centi: Optional[int] = None
    last_valid_sample_us: Optional[int] = None
    last_valid_age_at_arrival_us: int = 0
    last_valid_received_mono: float = 0.0
    last_valid_frame_us: int = 0
    boot: int = 0
    board_key: str = ""

    @property
    def limit_us(self) -> int:
        return max(3_000_000, self.period_ms * 3000)

    def effective_status(self, now: float) -> int:
        if self.status != 0:
            return self.status
        if self.received_mono <= 0:
            return -1
        elapsed = max(0.0, (now - self.received_mono) * 1_000_000.0)
        if self.age_at_arrival_us + elapsed > self.limit_us:
            return 6
        return 0

    def age_us(self, now: float) -> Optional[int]:
        """Age of the CURRENT valid sample (None when the current status is not 0)."""
        if self.status != 0 or self.received_mono <= 0:
            return None
        return int(self.age_at_arrival_us + max(0.0, (now - self.received_mono) * 1_000_000.0))

    def last_valid_age_us(self, now: float) -> Optional[int]:
        """Age of the LAST VALID sample, kept after the current status becomes 6.

        Age = board-side age when the valid sample arrived + host monotonic time
        since that arrival.  Repeated reads of the same cached sample cannot
        make it younger because last_valid_received_mono is not refreshed for
        invalid/expired replies.
        """
        if not self.ever_valid or self.last_valid_value_centi is None:
            return None
        if self.last_valid_received_mono <= 0:
            return None
        return int(self.last_valid_age_at_arrival_us
                   + max(0.0, (now - self.last_valid_received_mono) * 1_000_000.0))


class PortRuntime:
    def __init__(self, pid: str, kind: str, label: str, transport):
        self.id = pid
        self.kind = kind
        self.label = label
        self.transport = transport
        self.parser = P.Stream()
        self.generation = 0
        self.info: Optional[P.Info] = None
        self.role: Optional[int] = None
        self.board_key: Optional[str] = None
        self.pending: Optional[Pending] = None
        self.queue: list[Request] = []
        self.next_seq = 1
        self.tx_bytes = 0
        self.rx_bytes = 0
        self.tx_frames = 0
        self.rx_frames = 0
        self.last_rx = 0.0
        self.closed = False
        self.failed = False
        self.cmd_counts: dict = {}
        self.partial_since: float = 0.0

    def queue_tag(self, tag: str) -> bool:
        if self.pending and self.pending.req.tag == tag:
            return True
        return any(r.tag == tag for r in self.queue)


class BoardRecord:
    def __init__(self, key: str, model: int, uid: bytes, source: str):
        self.key = key
        self.model = model
        self.uid = bytes(uid)
        self.uid_hex = uid.hex().upper()
        self.source = source
        self.infos: dict[int, P.Info] = {}
        self.ports: dict[int, str] = {}
        self.conflict = ""
        self.readonly_reason = ""
        self.state = "idle"
        self.session: Optional[Session] = None
        self.latest_codes: Optional[np.ndarray] = None
        self.latest_seq: Optional[int] = None
        self.latest_us: Optional[int] = None
        self.latest_host: float = 0.0
        self.latest_wall: float = 0.0
        self.frames_total = 0
        self.gaps_total = 0
        self.duplicates_total = 0
        self.old_total = 0
        self.rate_times: deque = deque(maxlen=2048)
        self.recent: deque = deque(maxlen=600)
        self.temps: dict[int, TempState] = {}
        self.temp_hist: dict[int, deque] = {}
        self.temp_error = ""
        self.last_temp_at = 0.0
        self.next_ping: Optional[float] = None
        self.next_temp: Optional[float] = None
        self.last_data_at = 0.0
        self.last_ping_ack = 0.0
        self.last_error = ""
        self.last_stop_reason = ""
        self.start_cancel = False
        self.recorder: Optional[RecordingWriter] = None
        self.recording_dir: Optional[str] = None
        self.alias = ""
        self.boot: Optional[int] = None
        self.status: dict = {}
        self.state_changed_at = time.monotonic()
        self.info_serial = 0
        self.controllable = True
        self.selected_index = 0
        self.frames_in_session = 0

    @property
    def info(self) -> Optional[P.Info]:
        return self.infos.get(1) or next(iter(self.infos.values()), None)

    @property
    def rows(self) -> int:
        i = self.info
        return i.rows if i else 0

    @property
    def cols(self) -> int:
        i = self.info
        return i.cols if i else 0

    @property
    def app_version(self):
        return self.info.app_version if self.info else None

    @property
    def hw_revision(self):
        return self.info.hw_revision if self.info else None

    def n_points(self) -> int:
        return self.rows * self.cols

    def reset_runtime(self):
        """Clear session data after a boot change or reconnect (keeps identity)."""
        if self.recorder is not None:
            self.recorder.close("设备重启或重新连接")
            self.recorder = None
        self.session = None
        self.latest_codes = None
        self.latest_seq = None
        self.latest_us = None
        self.latest_host = 0.0
        self.frames_total = self.gaps_total = self.duplicates_total = self.old_total = 0
        self.frames_in_session = 0
        self.rate_times.clear()
        self.recent.clear()
        self.temps = {}
        self.temp_hist = {}
        self.next_ping = None
        self.next_temp = None
        self.last_error = ""
        self.last_stop_reason = ""
        self.status = {}
        self.state = "idle"

    def record_counters(self) -> dict:
        return {"frames": self.frames_total, "gaps": self.gaps_total,
                "duplicates": self.duplicates_total, "stale": self.old_total,
                "recording_frames": self.recorder.n if self.recorder else 0}


class Engine:
    """All board I/O, sessions, heartbeats, temperature polling and recording."""

    def __init__(self, app_version: str = APP_VERSION, tick_interval: float = 0.003):
        self.lock = threading.RLock()
        self.ports: dict[str, PortRuntime] = {}
        self.boards: dict[str, BoardRecord] = {}
        self.events: deque = deque(maxlen=4000)
        self.event_seq = 0
        self._order = 0
        self._sims: list[VirtualBoard] = []
        self._tick_interval = tick_interval
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.app_version = app_version
        self._port_serial = 0
        self._last_tick = 0.0
        self.ui_draw_hz = 0.0
        self.calibrations: dict[str, dict] = {}

    # ------------------------------------------------------------------ logging
    def _log(self, level: str, source: str, text: str):
        self.event_seq += 1
        ev = LogEvent(self.event_seq, time.time(), level, source, text)
        self.events.append(ev)
        return ev

    def log(self, level: str, source: str, text: str):
        with self.lock:
            self._log(level, source, text)

    def events_since(self, no: int):
        with self.lock:
            if not self.events:
                return []
            if no < self.events[0].no - 1:
                return list(self.events)
            return [e for e in self.events if e.no > no]

    def _guard_ok(self, port: PortRuntime, guard: tuple) -> bool:
        if not guard:
            return True
        try:
            key, gen, boot, role = guard
        except Exception:
            return False
        if port.closed or port.generation != gen:
            return False
        if port.board_key != key or port.role != role:
            return False
        if port.info is None or port.info.boot != boot:
            return False
        b = self.boards.get(key)
        if b is None or b.boot != boot:
            return False
        if b.ports.get(role) != port.id:
            return False
        return True

    def _guard_for(self, b: BoardRecord, port: PortRuntime) -> tuple:
        info = port.info
        if b is None or info is None:
            return ()
        return (b.key, port.generation, info.boot, info.role)

    # ------------------------------------------------------------------ thread
    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="ArrayReaderEngine", daemon=True)
        self._thread.start()

    def _run(self):
        while not self._stop.is_set():
            t0 = time.monotonic()
            try:
                self.tick()
            except Exception as exc:
                with self.lock:
                    self._log("ERROR", "engine", f"内部异常: {type(exc).__name__}: {exc}")
            dt = self._tick_interval - (time.monotonic() - t0)
            if dt > 0:
                time.sleep(min(dt, self._tick_interval))

    def stop(self):
        self._stop.set()
        if self._thread and self._thread.is_alive() and threading.current_thread() is not self._thread:
            self._thread.join(timeout=2.0)
        self._thread = None

    def shutdown(self):
        self.stop()
        with self.lock:
            for b in self.boards.values():
                if b.recorder is not None:
                    try:
                        b.recorder.close("程序退出")
                    except Exception:
                        pass
                    b.recorder = None
            for port in list(self.ports.values()):
                try:
                    port.transport.close()
                except Exception:
                    pass
            self.ports.clear()
            self._sims.clear()

    # ------------------------------------------------------------------ port installation
    def _new_port(self, pid: str, kind: str, label: str, transport) -> PortRuntime:
        port = PortRuntime(pid, kind, label, transport)
        self._port_serial += 1
        port.generation = self._port_serial
        self.ports[pid] = port
        self._log("INFO", "端口", f"已安装{label} ({pid})，发送只读 GET_INFO")
        self._enqueue(port, Request(kind=P.GET_INFO, timeout=0.3, retries=3, priority=5, tag="info"))
        return port

    def add_simulator(self, board: VirtualBoard, port_names=None):
        """Attach a VirtualBoard (all its roles) and probe it via real bytes."""
        with self.lock:
            self._sims.append(board)
            pids = {}
            for vp in board.ports:
                if port_names and vp.role in port_names:
                    pid = port_names[vp.role]
                else:
                    pid = f"sim:{board.uid.hex()[:8]}:{vp.role}"
                if pid in self.ports:
                    self._log("WARN", "端口", f"端口标识 {pid} 已存在，改用新标识")
                    pid = pid + f"#{self._port_serial + 1}"
                tr = SimTransport(board, vp.index)
                label = "虚拟 USB1" if vp.role == P.ROLE_USB else "虚拟 USB2"
                self._new_port(pid, "sim", label, tr)
                pids[vp.role] = pid
            return pids

    def connect_serial(self, device: str, baudrate: int = 115200):
        """Open exactly the device the user selected.  Never auto-probes all COM."""
        with self.lock:
            pid = f"serial:{device}"
            if pid in self.ports:
                return False, "该串口已在会话中"
            try:
                tr = SerialTransport(device, baudrate).open()
            except Exception as exc:
                self._log("ERROR", "串口", f"无法打开 {device}: {exc}")
                return False, str(exc)
            self._new_port(pid, "serial", f"{device} · {baudrate}", tr)
            return True, pid

    def disconnect_port(self, pid: str, reason: str = "用户断开") -> bool:
        with self.lock:
            port = self.ports.get(pid)
            if port is None:
                return False
            board = self.boards.get(port.board_key) if port.board_key else None
            was_owner = bool(board and board.session and board.session.owner_port == pid
                             and board.state in ("starting", "waiting_first", "capturing", "stopping"))
            port.closed = True
            port.generation += 1
            port.pending = None
            port.queue.clear()
            port.partial_since = 0.0
            try:
                port.transport.close()
            except Exception:
                pass
            self.ports.pop(pid, None)
            if board is not None:
                if was_owner:
                    self._finish_session(board, reason, time.monotonic(), "lost")
                for role, pp in list(board.ports.items()):
                    if pp == pid:
                        del board.ports[role]
                board.start_cancel = False
                board.info_serial += 1
                if not board.ports:
                    board.state = "disconnected" if board.state != "lost" else "lost"
                    board.next_ping = None
                    board.next_temp = None
                    board.temps.clear()
                    board.temp_hist.clear()
                self._log("WARN", "设备", f"{self.board_display(board)}：{reason}")
            return True

    def disconnect_board(self, board_key: str):
        with self.lock:
            b = self.boards.get(board_key)
            if not b:
                return
            for pid in list(b.ports.values()):
                self.disconnect_port(pid, "用户断开设备")

    # ------------------------------------------------------------------ queue helpers
    def _enqueue(self, port: PortRuntime, req: Request, dedupe: bool = True) -> bool:
        if port.closed:
            return False
        if req.guard and not self._guard_ok(port, req.guard):
            return False
        if dedupe and req.tag and port.queue_tag(req.tag):
            return False
        self._order += 1
        req.order = self._order
        port.queue.append(req)
        return True

    def _pump(self, port: PortRuntime, now: float):
        if port.closed or port.pending is not None or not port.queue:
            return
        while port.queue:
            req = min(port.queue, key=lambda r: (r.priority, r.order))
            port.queue.remove(req)
            # A queued request is re-validated immediately before the wire write:
            # target board, connection generation, boot and role must still match.
            if req.guard and not self._guard_ok(port, req.guard):
                self._log("WARN", "端口", f"{port.label} 丢弃已过期的 {P.TYPE_NAMES.get(req.kind, req.kind)} 请求（目标代次已变化）")
                continue
            seq = port.next_seq
            port.next_seq = (seq + 1) & 0xFFFFFFFF
            if port.next_seq == 0:
                port.next_seq = 1
            frame = P.Frame(req.kind, req.sid, seq, 0, req.payload)
            blob = frame.pack()
            port.pending = Pending(req, seq, blob, now + req.timeout, req.retries, now)
            port.cmd_counts[req.kind] = port.cmd_counts.get(req.kind, 0) + 1
            try:
                port.transport.write(blob)
                port.tx_bytes += len(blob)
                port.tx_frames += 1
            except Exception as exc:
                port.pending = None
                self._log("ERROR", "端口", f"{port.label} 写失败: {exc}")
                self.disconnect_port(port.id, f"写入异常：{exc}")
            return

    def _check_timeout(self, port: PortRuntime, now: float):
        pend = port.pending
        if pend is None or now < pend.deadline:
            return
        if pend.req.guard and not self._guard_ok(port, pend.req.guard):
            port.pending = None
            return
        if pend.retries_left > 0:
            pend.retries_left -= 1
            try:
                port.transport.write(pend.frame)  # identical seq and content
                port.tx_bytes += len(pend.frame)
                port.tx_frames += 1
            except Exception as exc:
                port.pending = None
                self.disconnect_port(port.id, f"写入异常：{exc}")
                return
            pend.deadline = now + pend.req.timeout
            return
        port.pending = None
        self._on_request_timeout(port, pend.req, now)

    def _on_request_timeout(self, port: PortRuntime, req: Request, now: float):
        board = self.boards.get(port.board_key) if port.board_key else None
        if req.kind in (P.START, P.START_DIR):
            if board is not None and board.state == "starting":
                board.state = "idle"
                board.start_cancel = False
                board.last_error = "启动应答超时"
            self._log("WARN", "采集", f"{port.label} START 无应答（重试已用尽）")
        elif req.kind == P.STOP:
            if board is not None:
                board.state = "stop_unconfirmed"
                board.last_error = "停止无确认：等待设备超时或重新核实状态"
            self._log("WARN", "采集", "STOP 无确认，保留停止未确认状态")
        elif req.kind == P.PING:
            self._log("WARN", "心跳", f"{port.label} PING 无应答")
        elif req.kind == P.GET_TEMP:
            if board is not None:
                board.temp_error = "温度查询超时"
            self._log("WARN", "温度", f"{port.label} 温度查询超时（当次不重试）")
        elif req.kind == P.GET_INFO:
            self._log("WARN", "端口", f"{port.label} GET_INFO 无应答")

    # ------------------------------------------------------------------ tick
    def tick(self, now: Optional[float] = None):
        with self.lock:
            now = time.monotonic() if now is None else now
            self._last_tick = now
            for vb in list(self._sims):
                try:
                    vb.poll(vb.now())
                except Exception:
                    pass
            for port in list(self.ports.values()):
                if port.closed:
                    continue
                try:
                    data = port.transport.read()
                except Exception as exc:
                    self._log("ERROR", "端口", f"{port.label} 读取异常: {exc}")
                    self.disconnect_port(port.id, f"读取异常：{exc}")
                    continue
                if data:
                    self._feed_bytes(port, data, now)
            for port in list(self.ports.values()):
                if not port.closed:
                    self._check_partial(port, now)
            for port in list(self.ports.values()):
                if not port.closed:
                    self._check_timeout(port, now)
            self._schedule(now)
            for port in list(self.ports.values()):
                if not port.closed:
                    self._pump(port, now)
            self._watchdogs(now)

    def _feed_bytes(self, port: PortRuntime, data: bytes, now: float):
        port.last_rx = now
        port.rx_bytes += len(data)
        try:
            frames = port.parser.feed(data)
        except Exception as exc:
            self._log("ERROR", "解析", f"{port.label} 解析异常: {exc}")
            return
        port.rx_frames += len(frames)
        for fr in frames:
            try:
                self._on_frame(port, fr, now)
            except Exception as exc:
                self._log("ERROR", "协议", f"{port.label} {fr.name()} 处理异常: {type(exc).__name__}: {exc}")
        if port.parser.pending_bytes():
            if not port.partial_since:
                port.partial_since = now
        else:
            port.partial_since = 0.0

    def _check_partial(self, port: PortRuntime, now: float):
        if port.closed or not port.parser.pending_bytes():
            port.partial_since = 0.0
            return
        if not port.partial_since:
            port.partial_since = now
            return
        if now - port.partial_since <= 0.15:
            return
        before = port.parser.expired
        guard = 0
        while port.parser.pending_bytes() and guard < 100000 and not port.closed:
            out = port.parser.expire()
            guard += 1
            for fr in out:
                try:
                    self._on_frame(port, fr, now)
                except Exception as exc:
                    self._log("ERROR", "协议", f"{port.label} 半包恢复后处理异常: {exc}")
        port.partial_since = now if port.parser.pending_bytes() else 0.0
        self._log("WARN", "解析", f"{port.label} 半包超时：丢弃 {port.parser.expired - before} 字节并重新同步")

    def _on_frame(self, port: PortRuntime, fr: P.Frame, now: float):
        if fr.kind == P.DATA:
            self._on_data(port, fr, now)
            return
        pend = port.pending
        if pend is None or fr.seq != pend.seq:
            return  # late response from a timed-out request, or unsolicited
        if fr.kind == P.ACK:
            try:
                ack = P.parse_ack(fr.payload)
            except P.ProtocolError:
                return
            if ack["original"] != pend.req.kind:
                return
            if ack["result"] == 0 and pend.req.kind in (P.STOP, P.PING):
                # STOP/PING ACK must carry the request's session id and come
                # from the port that owns the active session.
                if fr.sid != pend.req.sid:
                    self._log("WARN", "协议", f"{port.label} {P.TYPE_NAMES.get(pend.req.kind, pend.req.kind)} ACK sid={fr.sid} 与请求 sid={pend.req.sid} 不符，忽略")
                    return
                b = self.boards.get(port.board_key) if port.board_key else None
                ss = b.session if b is not None else None
                if (ss is None or not ss.active or ss.owner_port != port.id
                        or ss.sid != fr.sid or ss.owner_generation != port.generation):
                    self._log("WARN", "协议", f"{port.label} 忽略不属于当前会话的 {P.TYPE_NAMES.get(pend.req.kind, pend.req.kind)} ACK")
                    return
            if ack["result"] == 0 and pend.req.kind in (P.START, P.START_DIR) and fr.sid == 0:
                self._log("WARN", "协议", f"{port.label} 成功 START ACK 的 sid=0，忽略")
                return
            port.pending = None
            self._on_ack(port, pend.req, fr, ack, now)
        elif fr.kind == P.INFO and pend.req.kind == P.GET_INFO:
            port.pending = None
            self._on_info(port, fr, now)
        elif fr.kind == P.STATUS and pend.req.kind == P.GET_STATUS:
            port.pending = None
            try:
                self._on_status(port, P.parse_status(fr.payload), now)
            except P.ProtocolError:
                pass
        elif fr.kind == P.TEMP and pend.req.kind == P.GET_TEMP:
            port.pending = None
            self._on_temp(port, pend.seq, fr, now)

    # ------------------------------------------------------------------ INFO merge
    def board_display(self, b: BoardRecord) -> str:
        if b.alias:
            return b.alias
        if b.model == 1:
            return f"L1 V1-mini #{b.uid_hex[-4:]}"
        if b.model == 0xFF01:
            return f"SIM {b.rows}×{b.cols} #{b.uid_hex[-4:]}"
        return f"未知 {b.model} #{b.uid_hex[-4:]}"

    def _on_info(self, port: PortRuntime, frame: P.Frame, now: float):
        try:
            info = P.parse_info(frame)
        except P.ProtocolError as exc:
            self._log("WARN", "协议", f"{port.label} INFO 校验失败: {exc}")
            return
        old_key = port.board_key
        old_role = port.role
        old_board = self.boards.get(old_key) if old_key else None
        skey = f"{port.kind}:{info.key}"

        # (1) same physical port now answers as a different board: unbind the old node.
        if old_board is not None and old_key != skey:
            if old_board.session is not None and old_board.session.active and old_board.session.owner_port == port.id:
                self._finish_session(old_board, "端口重新识别为新设备", now, "lost")
            for r, pidv in list(old_board.ports.items()):
                if pidv == port.id:
                    old_board.ports.pop(r, None)
                    old_board.infos.pop(r, None)
            old_board.info_serial += 1
            if not old_board.ports:
                old_board.state = "disconnected"
                old_board.next_ping = None
                old_board.next_temp = None
                old_board.temps.clear()
                old_board.temp_hist.clear()
                old_board.start_cancel = False
            old_board = None
            # invalidate every old guard/pending/queued request on this connection
            port.generation += 1
            port.pending = None
            port.queue.clear()
            port.info = None
            port.role = None
            port.board_key = None
            self._log("WARN", "端口", f"{port.label} 重新识别为新设备：旧绑定 {old_key} 已解除")

        board = self.boards.get(skey)
        if board is None:
            board = BoardRecord(skey, info.model, info.uid, port.kind)
            board.boot = info.boot
            self.boards[skey] = board
            self._log("INFO", "设备", f"识别到 {self.board_display(board)} ({info.rows}×{info.cols})")
        elif board.boot is not None and board.boot != info.boot:
            # same UID rebooted: invalidate session, stale role info and other port bindings.
            self._log("INFO", "设备", f"{self.board_display(board)} 启动标识改变 ({board.boot}→{info.boot})，清除旧会话和温度")
            if board.session is not None and board.session.active:
                self._finish_session(board, "设备重启", now, "idle")
            board.reset_runtime()
            for r, pidv in list(board.ports.items()):
                p2 = self.ports.get(pidv)
                if p2 is not None and p2 is not port and not p2.closed:
                    p2.generation += 1
                    p2.pending = None
                    p2.queue.clear()
                    p2.info = None
                    p2.role = None
                    p2.board_key = None
                    self._enqueue(p2, Request(kind=P.GET_INFO, timeout=0.3, retries=3,
                                              priority=5, tag="info"))
            board.ports.clear()
            board.infos.clear()
            board.conflict = ""
            board.boot = info.boot
            port.generation += 1
            port.pending = None
            port.queue.clear()
        else:
            board.boot = info.boot

        # Same board, role changed (e.g. a port re-enumerated with the other role): drop old role.
        if old_board is board and old_role is not None and old_role != info.role:
            if board.ports.get(old_role) == port.id:
                board.ports.pop(old_role, None)
                board.infos.pop(old_role, None)

        port.info = info
        port.role = info.role
        port.parser.data_len = info.data_len

        # Recompute the conflict state from the currently active role info only.
        board.conflict = ""
        other = None
        for r, i in board.infos.items():
            if r != info.role and r in board.ports:
                other = i
        if other is not None and other.signature() != info.signature():
            if other.app_version != info.app_version:
                board.conflict = "固件版本冲突 · 请核对"
            elif other.hw_revision != info.hw_revision:
                board.conflict = "硬件修订冲突 · 请核对"
            elif other.boot != info.boot:
                board.conflict = "启动标识冲突 · 请核对"
            else:
                board.conflict = "双口信息不一致 · 请核对"
        prev_owner = board.ports.get(info.role)
        if prev_owner and prev_owner != port.id and prev_owner in self.ports:
            board.conflict = board.conflict or "同一接口角色出现两个活动端口 · 只读"
        board.infos[info.role] = info
        if not (prev_owner and prev_owner != port.id and prev_owner in self.ports):
            board.ports[info.role] = port.id
        port.board_key = board.key
        board.info_serial += 1
        board.readonly_reason = ""
        if info.model == 1:
            if info.rows != 12 or info.cols != 12 or info.map_id != 1 or info.fmt != 1:
                board.readonly_reason = "未知的 L1 映射或尺寸 · 只读"
        elif info.model == 0xFF01 and port.kind == "sim":
            pass
        else:
            board.readonly_reason = "未登记的板型 · 只读"
        board.controllable = not board.conflict and not board.readonly_reason
        for d in info.temp_sources:
            if d.source_id not in board.temps:
                board.temps[d.source_id] = TempState(d.source_id, d.kind, d.period_ms,
                                                     boot=info.boot, board_key=board.key)
        if board.next_temp is None:
            board.next_temp = now + 0.05
        if board.state in ("disconnected", "lost"):
            board.state = "idle"
        self._log("INFO", "设备", f"{self.board_display(board)} 当前固件 {info.app_version or '未知'}"
                  f" / {info.hw_revision or '未知硬件版'} / role {info.role}")

    def _on_status(self, port: PortRuntime, st: dict, now: float):
        b = self.boards.get(port.board_key) if port.board_key else None
        if b is not None:
            b.status = dict(st, at=now)

    # ------------------------------------------------------------------ ACK handlers
    def _on_ack(self, port: PortRuntime, req: Request, fr: P.Frame, ack: dict, now: float):
        b = self.boards.get(port.board_key) if port.board_key else None
        result = ack["result"]
        if req.kind in (P.START, P.START_DIR):
            if b is None:
                return
            cancel = bool(b.start_cancel)
            b.start_cancel = False
            if result != 0:
                b.state = "idle"
                b.last_error = f"启动被拒绝：{P.ACK_TEXT.get(result, result)}"
                self._log("WARN", "采集", f"{self.board_display(b)} {b.last_error}")
                return
            if fr.sid == 0:
                b.state = "idle"
                b.last_error = "ACK 成功但 sid=0（协议异常）"
                return
            s = Session(sid=fr.sid, boot=b.boot or 0, mode=req.mode, single=req.single,
                        mhz_req=req.mhz, mhz_ack=ack["mhz"], direction=req.direction,
                        owner_port=port.id, started_at=now, started_wall=time.time(),
                        owner_generation=port.generation)
            b.session = s
            if cancel:
                # STOP was pressed while START was awaiting its ACK: stop immediately.
                b.state = "stopping"
                b.next_ping = None
                b.next_temp = now + 0.1
                b.last_data_at = now
                self._enqueue(port, Request(kind=P.STOP, sid=s.sid, timeout=0.3, retries=2,
                                            priority=0, tag="stop",
                                            guard=(b.key, port.generation, b.boot, port.role)))
                self._log("INFO", "采集", f"{self.board_display(b)} 启动 ACK 到达，已执行取消意图 → 立即 STOP (sid {s.sid})")
                return
            b.state = "waiting_first"
            b.last_data_at = now
            b.next_ping = now + 0.5
            b.next_temp = now + 0.1
            b.last_error = ""
            b.last_stop_reason = ""
            self._log("INFO", "采集", f"{self.board_display(b)} 已启动 sid={s.sid} "
                      f"{'单次' if s.single else str(round(s.mhz_ack / 1000, 1)) + ' Hz'}，等待首帧")
        elif req.kind == P.STOP:
            if b is None:
                return
            if result == 0:
                ss = b.session
                if (ss is None or not ss.active or ss.owner_port != port.id
                        or ss.sid != fr.sid or ss.owner_generation != port.generation):
                    self._log("WARN", "采集", f"{port.label} STOP ACK 不属于当前会话（sid {fr.sid}），忽略")
                    return
                self._finish_session(b, "用户停止", now)
            else:
                b.state = "stop_unconfirmed"
                b.last_error = f"停止未确认：{P.ACK_TEXT.get(result, result)}"
                self._log("WARN", "采集", b.last_error)
        elif req.kind == P.PING:
            if result == 0:
                ss = b.session if b is not None else None
                if (ss is not None and ss.active and ss.owner_port == port.id
                        and ss.sid == fr.sid and ss.owner_generation == port.generation):
                    b.last_ping_ack = now
                else:
                    self._log("WARN", "心跳", f"{port.label} PING ACK 不属于当前会话，忽略")
            else:
                self._log("WARN", "心跳", f"{port.label} PING 返回 {P.ACK_TEXT.get(result, result)}")

    # ------------------------------------------------------------------ DATA path
    def _on_data(self, port: PortRuntime, fr: P.Frame, now: float):
        b = self.boards.get(port.board_key) if port.board_key else None
        if b is None or b.session is None:
            return
        s = b.session
        if (not s.active or s.owner_port != port.id or fr.sid != s.sid
                or s.owner_generation != port.generation):
            b.old_total += 1
            return
        if len(fr.payload) != b.info.data_len:
            self._log("WARN", "数据", f"DATA 长度 {len(fr.payload)} != {b.info.data_len}，丢弃")
            return
        dgap = 0
        if s.seq_last is None:
            if fr.seq != 0 and fr.seq < 0x80000000:
                dgap = fr.seq
                s.gaps += dgap
                b.gaps_total += dgap
            s.seq_last = fr.seq
        else:
            d = P.delta32(fr.seq, s.seq_last)
            if d == 0:
                s.duplicates += 1
                b.duplicates_total += 1
                if b.recorder is not None:
                    b.recorder.note_stat(duplicates=1)
                return
            if d >= 0x80000000:
                s.old += 1
                b.old_total += 1
                if b.recorder is not None:
                    b.recorder.note_stat(stale=1)
                return
            if d > 1:
                dgap = d - 1
                s.gaps += dgap
                b.gaps_total += dgap
            s.seq_last = fr.seq
        codes = np.frombuffer(fr.payload, dtype="<u2").copy()
        s.frames += 1
        s.first_us = s.first_us if s.first_us is not None else fr.us
        if s.first_frame_at is None:
            s.first_frame_at = now
        s.last_frame_at = now
        s.last_us = fr.us
        b.frames_total += 1
        b.frames_in_session += 1
        b.latest_codes = codes
        b.latest_seq = fr.seq
        b.latest_us = fr.us
        b.latest_host = now
        b.latest_wall = time.time()
        b.last_data_at = now
        b.rate_times.append(now)
        b.recent.append((fr.us, fr.seq, codes))
        if b.state == "waiting_first":
            b.state = "capturing"
            self._log("INFO", "采集", f"{self.board_display(b)} 首帧已到达，采集中")
        if b.recorder is not None:
            try:
                # non-blocking: the writer thread owns all file I/O
                b.recorder.add_frame(fr, time.monotonic_ns(), time.time_ns(), gaps=dgap)
            except RecordingOverflow as exc:
                rec = b.recorder
                b.recorder = None
                self._log("ERROR", "记录", f"{self.board_display(b)} 记录队列满：主动停止该板（无损模式）: {exc}")
                try:
                    rec.close("写盘积压")
                except Exception:
                    pass
                self.stop_capture(b.key)
            except Exception as exc:
                rec = b.recorder
                b.recorder = None
                self._log("ERROR", "记录", f"写入失败，停止记录: {exc}")
                try:
                    rec.close("写盘失败")
                except Exception:
                    pass
        if s.single:
            self._finish_session(b, "单次完成", now)

    def _finish_session(self, b: BoardRecord, reason: str, now: float, new_state: str = "idle"):
        s = b.session
        if s is not None:
            s.active = False
            s.stop_reason = reason
            s.end_at = now
        if b.recorder is not None:
            try:
                b.recorder.close(reason)
            except Exception:
                pass
            b.recorder = None
        b.state = new_state
        b.last_stop_reason = reason
        b.start_cancel = False
        b.next_ping = None
        b.next_temp = time.monotonic() + 0.05
        if reason:
            self._log("INFO", "采集", f"{self.board_display(b)} 会话结束：{reason}")

    # ------------------------------------------------------------------ watchdog & schedule
    def _watchdogs(self, now: float):
        for b in self.boards.values():
            r = b.recorder
            if r is not None and getattr(r, "error", None):
                b.recorder = None
                self._log("ERROR", "记录", f"{self.board_display(b)} 写盘线程错误：{r.error}；停止记录，保留已写前缀")
                try:
                    r.close("写盘失败")
                except Exception:
                    pass
            while b.rate_times and now - b.rate_times[0] > 1.0:
                b.rate_times.popleft()
            s = b.session
            if s is None or not s.active:
                continue
            if b.state == "waiting_first" and now - s.started_at > 1.5:
                self._finish_session(b, "等待首帧超时", now, "lost")
            elif b.state == "capturing" and now - b.last_data_at > 2.0:
                self._finish_session(b, "数据流中断", now, "lost")

    def _schedule(self, now: float):
        for b in self.boards.values():
            info = b.info
            has_temp = bool(info and info.temp_sources)
            active = bool(b.session and b.session.active and b.state in ("waiting_first", "capturing"))
            if active:
                port = self.ports.get(b.session.owner_port)
                if port is None or port.closed:
                    self._finish_session(b, "连接已断开", now, "lost")
                    continue
                if b.next_ping is None:
                    b.next_ping = now + 0.5
                if now >= b.next_ping:
                    self._enqueue(port, Request(kind=P.PING, sid=b.session.sid, timeout=0.3,
                                                 retries=2, priority=1, tag="ping",
                                                 guard=(b.key, port.generation, b.session.boot, port.role)))
                    b.next_ping = now + 0.5
                if has_temp and b.next_temp is not None and now >= b.next_temp:
                    if b.next_ping - now < 0.12:
                        b.next_temp = b.next_ping + 0.04
                    elif self._enqueue(port, Request(kind=P.GET_TEMP, timeout=0.1, retries=0,
                                                       priority=3, tag="temp",
                                                       guard=(b.key, port.generation, b.session.boot, port.role))):
                        b.next_temp = now + 1.0
            elif has_temp and b.ports:
                if b.next_temp is None:
                    b.next_temp = now + 0.05
                if now >= b.next_temp:
                    pid = b.ports.get(1) or next(iter(b.ports.values()))
                    port = self.ports.get(pid)
                    if port is not None and not port.closed:
                        if port.pending is None and not port.queue:
                            self._enqueue(port, Request(kind=P.GET_TEMP, timeout=0.1, retries=0,
                                                       priority=3, tag="temp",
                                                       guard=(b.key, port.generation, b.boot, port.role)))
                            b.next_temp = now + 1.0
                        elif now >= b.next_temp + 0.5:
                            b.next_temp = now + 0.05

    # ------------------------------------------------------------------ temperature
    def _on_temp(self, port: PortRuntime, seq: int, fr: P.Frame, now: float):
        info = port.info
        if info is None:
            return
        try:
            values = P.parse_temp(fr, info, seq, port.role, 0)
        except P.ProtocolError as exc:
            self._log("WARN", "温度", f"{port.label} TEMP 校验失败: {exc}")
            return
        b = self.boards.get(port.board_key) if port.board_key else None
        if b is None:
            return
        entries = []
        for sid, tv in values.items():
            desc = info.temp_desc(sid)
            st = b.temps.get(sid)
            if st is None and desc is not None:
                st = TempState(sid, desc.kind, desc.period_ms, boot=info.boot, board_key=b.key)
                b.temps[sid] = st
            if st is None:
                continue
            if st.boot not in (0, info.boot):
                continue
            eff_status = tv.status
            eff_value = tv.value
            eff_sample = tv.sample_us
            eff_age = P.delta32(fr.us, tv.sample_us) if tv.sample_us is not None else 0
            repeated_valid = False
            if (eff_status == 0 and tv.sample_us is not None and st.ever_valid
                    and st.last_valid_sample_us == tv.sample_us):
                last_age = st.last_valid_age_at_arrival_us + max(
                    0.0, (now - st.last_valid_received_mono) * 1_000_000.0)
                if st.status == 6 or last_age > st.limit_us:
                    # The same sample that already expired came back after a
                    # 32-bit clock wrap with status 0: do not revive it.  A truly
                    # new sample has a different sample_us and is accepted below;
                    # parse_temp uses delta32 for genuine wrap acceptance.
                    eff_status, eff_value, eff_sample, eff_age = 6, None, None, 0
                else:
                    repeated_valid = True
            st.boot = info.boot
            st.board_key = b.key
            st.status = eff_status
            st.value_centi = eff_value
            st.sample_us = eff_sample
            st.frame_us = fr.us
            st.received_mono = now
            st.age_at_arrival_us = eff_age
            st.last_update_wall = time.time()
            if eff_status == 0:
                st.ever_valid = True
                if repeated_valid:
                    # Same sample read again: keep the FIRST-arrival anchor.
                    # Re-reading a cached sample cannot make its age younger.
                    st.received_mono = st.last_valid_received_mono
                    st.age_at_arrival_us = st.last_valid_age_at_arrival_us
                    st.last_valid_value_centi = eff_value
                    eff_age = st.age_at_arrival_us
                else:
                    st.last_valid_value_centi = eff_value
                    st.last_valid_sample_us = eff_sample
                    st.last_valid_age_at_arrival_us = eff_age
                    st.last_valid_received_mono = now
                    st.last_valid_frame_us = fr.us
            entries.append({"source_id": sid, "kind": st.kind, "status": eff_status,
                            "value_centi": eff_value, "sample_us": eff_sample,
                            "age_us": eff_age,
                            "last_valid_value_centi": st.last_valid_value_centi,
                            "last_valid_age_us": st.last_valid_age_us(now)})
        b.last_temp_at = now
        b.temp_error = ""
        for sid, tv in values.items():
            st = b.temps.get(sid)
            if st is None:
                continue
            h = b.temp_hist.setdefault(sid, deque(maxlen=1200))
            h.append((time.time(), st.value_centi if st.status == 0 else None, st.status))
        if b.recorder is not None:
            try:
                b.recorder.add_temp_event({"recv_mono_ns": time.monotonic_ns(),
                                           "recv_unix_ns": time.time_ns(), "frame_us": fr.us,
                                           "boot": info.boot, "entries": entries})
            except Exception:
                pass

    # ------------------------------------------------------------------ user actions
    def _board_control_port(self, b: BoardRecord) -> Optional[PortRuntime]:
        for role in (1, 2):
            pid = b.ports.get(role)
            if pid and pid in self.ports:
                return self.ports[pid]
        return None

    def _control_cap(self, b: BoardRecord, info: P.Info, mode: int, direction: int):
        if b.controllable is False:
            return None, b.conflict or b.readonly_reason or "设备只读"
        if info.bidir is not None:
            lim = info.bidir.limit(mode, direction)
            if lim is None:
                return None, "该方向或模式未开放"
            cap = min(info.max_acq, info.max_port, lim)
        else:
            if direction not in (0, 1):
                return None, "该板为固定行发列收，不支持反向"
            if info.mode_table:
                mm = dict(info.mode_table).get(mode)
                if not mm:
                    return None, "该模式未开放"
                cap = min(info.max_acq, info.max_port, mm)
            elif info.model == 1 and mode == P.MODE_P2:
                cap = min(info.max_acq, info.max_port)
            elif info.model == 1:
                return None, "L1 仅开放 P2"
            else:
                return None, "未开放该模式"
        return cap, ""

    def start_capture(self, board_key: str, mode: int = 2, single: bool = False,
                      mhz: int = 500000, direction: int = 0):
        """Pre-validate and send START (or START_DIR only for simulated bidirectional boards)."""
        with self.lock:
            b = self.boards.get(board_key)
            if b is None:
                return False, "未知设备"
            if b.state in ("starting", "waiting_first", "capturing", "stopping", "stop_unconfirmed"):
                return False, "设备已有活动会话或正在确认停止"
            port = self._board_control_port(b)
            if port is None or port.info is None:
                return False, "没有已握手的端口"
            info = port.info
            if b.conflict:
                return False, f"只读：{b.conflict}"
            if b.readonly_reason:
                return False, f"只读：{b.readonly_reason}"
            if info.bidir is not None and b.source != "sim":
                return False, "真实串口不得使用双向草案命令"
            if direction == 0:
                direction = 1
            if single:
                mhz = 0
                if not info.cap_single:
                    return False, "该接口未开放单次采样"
            else:
                if not info.cap_continuous:
                    return False, "该接口未开放连续采集"
                if mhz <= 0:
                    return False, "连续采集必须指定正速率"
            cap, msg = self._control_cap(b, info, mode, direction)
            if cap is None:
                return False, msg
            if (not single) and mhz > cap:
                return False, f"请求 {mhz / 1000:g} Hz 超过该端口当前声明上限 {cap / 1000:g} Hz"
            if info.bidir is None and direction == 2:
                return False, "固定板只允许 FWD"
            if info.bidir is not None and direction not in (1, 2):
                return False, "方向非法"
            if info.bidir is None:
                payload = P.START_STRUCT.pack(info.boot, mode, 1 if single else 0, info.fmt, mhz)
                req = Request(kind=P.START, payload=payload, timeout=0.3, retries=2, priority=1,
                              tag="start", mode=mode, single=single, mhz=mhz, direction=direction)
            else:
                bi = info.bidir
                payload = P.START_DIR_STRUCT.pack(info.boot, mode, 1 if single else 0, info.fmt, mhz,
                                                  info.map_id, bi.profile_id, bi.profile_rev, direction)
                req = Request(kind=P.START_DIR, payload=payload, timeout=0.3, retries=2, priority=1,
                              tag="start", mode=mode, single=single, mhz=mhz, direction=direction)
            req.guard = (b.key, port.generation, info.boot, port.role)
            if not self._enqueue(port, req):
                return False, "启动请求已过期或已有同类请求排队（连接代次或目标已变化）"
            b.state = "starting"
            b.state_changed_at = time.monotonic()
            b.last_error = ""
            self._log("INFO", "采集", f"请求启动 {self.board_display(b)} mode={mode} "
                      f"{'单次' if single else str(round(mhz / 1000, 1)) + ' Hz'} dir={direction}")
            return True, ""

    def stop_capture(self, board_key: str):
        with self.lock:
            b = self.boards.get(board_key)
            if b is None:
                return False, "未知设备"
            # START was sent but its ACK has not arrived yet: remember a cancel intent.
            if b.state == "starting" and (b.session is None or not b.session.active):
                for pid in list(b.ports.values()):
                    port = self.ports.get(pid)
                    if port is None:
                        continue
                    if port.pending is not None and port.pending.req.tag == "start":
                        b.start_cancel = True
                        b.state_changed_at = time.monotonic()
                        self._log("INFO", "采集", f"{self.board_display(b)} 已记录取消意图：启动 ACK 到达后立即 STOP")
                        return True, "已记录取消意图：收到成功 ACK 后立即停止"
                    for req in list(port.queue):
                        if req.tag == "start":
                            port.queue.remove(req)
                            b.state = "idle"
                            b.start_cancel = False
                            self._log("INFO", "采集", f"{self.board_display(b)} 已取消尚未发出的启动请求")
                            return True, "已取消未发出的启动请求"
                b.state = "idle"
                b.start_cancel = False
                return True, "已取消启动"
            if b.session is None or not b.session.active:
                return False, "没有可停止的会话"
            if b.state == "stopping":
                return True, "停止确认中"
            port = self.ports.get(b.session.owner_port)
            if port is None or port.closed:
                self._finish_session(b, "连接已断开", time.monotonic(), "lost")
                return False, "所属端口已断开"
            if b.session.owner_generation != port.generation:
                self._finish_session(b, "连接代次已变化", time.monotonic(), "lost")
                return False, "连接代次已变化，旧会话作废"
            b.state = "stopping"
            b.state_changed_at = time.monotonic()
            if port.pending is not None and port.pending.req.tag == "temp":
                port.pending = None
            self._enqueue(port, Request(kind=P.STOP, sid=b.session.sid, timeout=0.3, retries=2,
                                        priority=0, tag="stop",
                                        guard=(b.key, port.generation, b.boot, port.role)))
            self._log("INFO", "采集", f"请求停止 {self.board_display(b)} (sid {b.session.sid})")
            return True, ""

    def request_status(self, board_key: str):
        with self.lock:
            b = self.boards.get(board_key)
            if b is None:
                return False
            port = self._board_control_port(b)
            if port is None:
                return False
            return self._enqueue(port, Request(kind=P.GET_STATUS, timeout=0.3, retries=1, priority=4, tag="status",
                                               guard=self._guard_for(b, port)))

    def request_info(self, board_key: str):
        with self.lock:
            b = self.boards.get(board_key)
            if b is None:
                return False
            port = self._board_control_port(b)
            if port is None:
                return False
            return self._enqueue(port, Request(kind=P.GET_INFO, timeout=0.3, retries=1, priority=4, tag="info2",
                                               guard=self._guard_for(b, port)))

    # ------------------------------------------------------------------ recording
    def _recording_context(self, b: BoardRecord, s: Session) -> dict:
        info_main = b.info
        return {
            "app_version": self.app_version,
            "board": {"key": b.key, "model": b.model, "uid_hex": b.uid_hex,
                      "alias": b.alias, "source": b.source,
                      "app_version": info_main.app_version if info_main else None,
                      "hw_revision": info_main.hw_revision if info_main else None,
                      "board_id": "L1" if b.model == 1 else ("SIM" if b.model == 0xFF01 else None),
                      "revision": info_main.hw_revision if info_main else None},
            "session": {"sid": s.sid, "boot": s.boot, "mode": s.mode, "single": s.single,
                        "mhz_req": s.mhz_req, "mhz_ack": s.mhz_ack,
                        "direction": "FWD" if s.direction in (0, 1) else "REV",
                        "direction_code": s.direction, "owner_port": s.owner_port,
                        "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(s.started_wall)),
                        "profile_id": info_main.bidir.profile_id if info_main and info_main.bidir else None,
                        "profile_rev": info_main.bidir.profile_rev if info_main and info_main.bidir else None,
                        "protocol_minor": info_main.minor if info_main else None},
            "info_by_role": {str(r): info_to_dict(i) for r, i in b.infos.items()},
            # A snapshot (points, units, method, version, direction) frozen at record start.
            "calibration": self.calibrations.get(b.key),
        }

    def set_calibration(self, board_key: str, snapshot: dict | None):
        """Bind/unbind a calibration snapshot to one board (by board_key).

        The snapshot must contain sensor_id, version, units, method, direction
        and the curve points; UI display and recording both read this binding.
        """
        with self.lock:
            if snapshot is None:
                self.calibrations.pop(board_key, None)
            else:
                self.calibrations[board_key] = snapshot

    def _claim_record_dir(self, b: BoardRecord):
        base = Path.home() / "ArrayReader_记录"
        base.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S")
        uidtail = b.uid_hex[-4:].lower()
        sid = b.session.sid if b.session else 0
        for _ in range(100):
            tag = f"{time.time_ns() % 1_000_000_000:09d}_{secrets.token_hex(4)}"
            cand = base / f"rec_{stamp}_{uidtail}_s{sid}_{tag}"
            try:
                os.mkdir(cand)   # atomic claim; fails if another writer got the name
                return cand
            except FileExistsError:
                continue
        raise FileExistsError("无法分配唯一的记录目录")

    def start_recording(self, board_key: str, directory=None):
        with self.lock:
            b = self.boards.get(board_key)
            if b is None:
                return False, "未知设备"
            if b.session is None or not b.session.active:
                return False, "请先开始采集，再开始记录"
            if b.recorder is not None:
                return False, "已在记录中"
            try:
                if directory is None:
                    directory = self._claim_record_dir(b)
                rw = RecordingWriter(directory, self._recording_context(b, b.session))
            except Exception as exc:
                self._log("ERROR", "记录", f"无法创建记录目录: {exc}")
                return False, str(exc)
            b.recorder = rw
            b.recording_dir = str(directory)
            self._log("INFO", "记录", f"开始记录 → {directory}")
            return True, str(directory)

    def stop_recording(self, board_key: str):
        with self.lock:
            b = self.boards.get(board_key)
            if b is None or b.recorder is None:
                return False, "当前没有记录"
            path = b.recording_dir
            b.recorder.close("用户结束记录")
            b.recorder = None
            self._log("INFO", "记录", f"记录已保存：{path}")
            return True, path
