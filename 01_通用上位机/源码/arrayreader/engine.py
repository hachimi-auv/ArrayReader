"ZH: 主机引擎：每端口字节流、协议状态机和会话。\n\n一个引擎拥有所有端口和板卡。  后台线程调用tick()几次\n每秒一百次； UI 在同一锁下读取状态且永不阻塞\n带有绘画或磁盘提示的协议循环。  录音被缓冲并且\n每帧刷新，因此停止或断开会留下可读的完整前缀。\n\nEN: Host engine: per-port byte streams, protocol state machines and sessions.\n\nOne Engine owns all ports and boards.  A background thread calls tick() a few\nhundred times per second; UI reads state under the same lock and never blocks\nthe protocol loop with painting or disk prompts.  Recording is buffered and\nflushed per frame so a stop or disconnect leaves a readable, complete prefix."
from __future__ import annotations
from .i18n import tr as _tr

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
    guard: tuple = ()          # (board_key, connection_generation, boot, role) | ZH: （板密钥、连接生成、启动、角色）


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
    # ---- last valid sample cache: survives a current status of 6/invalid. | ZH: ---- 最后一个有效的样本缓存：在当前状态 6/无效的情况下仍然存在。
    # Kept separately from the "current" value so invalid data is never faked. | ZH: 与“当前”值分开保存，因此无效数据永远不会被伪造。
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
        "ZH: 当前有效样本的年龄（当前状态不为0时无）。\n\nEN: Age of the CURRENT valid sample (None when the current status is not 0)."
        if self.status != 0 or self.received_mono <= 0:
            return None
        return int(self.age_at_arrival_us + max(0.0, (now - self.received_mono) * 1_000_000.0))

    def last_valid_age_us(self, now: float) -> Optional[int]:
        "ZH: 最后有效样本的年龄，在当前状态变为 6 后保留。\n\n        年龄=有效样本到达时板端年龄+主机单调时间\n        自从那次到来之后。  重复读取相同的缓存样本不能\n        使它更年轻，因为last_valid_received_mono 没有刷新\n        无效/过期的回复。\n\nEN: Age of the LAST VALID sample, kept after the current status becomes 6.\n\n        Age = board-side age when the valid sample arrived + host monotonic time\n        since that arrival.  Repeated reads of the same cached sample cannot\n        make it younger because last_valid_received_mono is not refreshed for\n        invalid/expired replies."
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
        self.component_external = False
        self.component_reason = ""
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
        "ZH: 引导更改或重新连接后清除会话数据（保留身份）。\n\nEN: Clear session data after a boot change or reconnect (keeps identity)."
        if self.recorder is not None:
            self.recorder.close(_tr("msg.5f785d23e17e"))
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
    "ZH: 所有板 I/O、会话、心跳、温度轮询和记录。\n\nEN: All board I/O, sessions, heartbeats, temperature polling and recording."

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
        self.component_resolver = None
        self.component_snapshot_provider = None
        self.component_display_provider = None

    # ------------------------------------------------------------------ logging | ZH: ------------------------------------------------------------------ 日志记录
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

    # ------------------------------------------------------------------ thread | ZH:  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  线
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
                    self._log("ERROR", "engine", _tr("msg.d05283c538e7", _0=type(exc).__name__, _1=exc))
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
                        b.recorder.close(_tr("msg.bd13f3225ec3"))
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

    # ------------------------------------------------------------------ port installation | ZH: ------------------------------------------------------------------ 端口安装
    def _new_port(self, pid: str, kind: str, label: str, transport) -> PortRuntime:
        port = PortRuntime(pid, kind, label, transport)
        self._port_serial += 1
        port.generation = self._port_serial
        self.ports[pid] = port
        self._log("INFO", _tr("msg.6cbb7335b5b5"), _tr("msg.ae213007eb08", _0=label, _1=pid))
        self._enqueue(port, Request(kind=P.GET_INFO, timeout=0.3, retries=3, priority=5, tag="info"))
        return port

    def add_simulator(self, board: VirtualBoard, port_names=None):
        "ZH: 连接一个 VirtualBoard（它的所有角色）并通过真实字节探测它。\n\nEN: Attach a VirtualBoard (all its roles) and probe it via real bytes."
        with self.lock:
            self._sims.append(board)
            pids = {}
            for vp in board.ports:
                if port_names and vp.role in port_names:
                    pid = port_names[vp.role]
                else:
                    pid = f"sim:{board.uid.hex()[:8]}:{vp.role}"
                if pid in self.ports:
                    self._log("WARN", _tr("msg.6cbb7335b5b5"), _tr("msg.23f1199e8f33", _0=pid))
                    pid = pid + f"#{self._port_serial + 1}"
                tr = SimTransport(board, vp.index)
                label = _tr("msg.7fae2c0e787d") if vp.role == P.ROLE_USB else _tr("msg.92211cd06f45")
                self._new_port(pid, "sim", label, tr)
                pids[vp.role] = pid
            return pids

    def connect_serial(self, device: str, baudrate: int = 115200):
        "ZH: 准确打开用户选择的设备。  切勿自动探测所有 COM。\n\nEN: Open exactly the device the user selected.  Never auto-probes all COM."
        with self.lock:
            pid = f"serial:{device}"
            if pid in self.ports:
                return False, _tr("msg.049866d2fd66")
            try:
                tr = SerialTransport(device, baudrate).open()
            except Exception as exc:
                self._log("ERROR", _tr("msg.edd09e15daa5"), _tr("msg.3fd2354d849b", _0=device, _1=exc))
                return False, str(exc)
            self._new_port(pid, "serial", f"{device} · {baudrate}", tr)
            return True, pid

    def disconnect_port(self, pid: str, reason: str = _tr("msg.8fe3f45fc001")) -> bool:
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
                self._log("WARN", _tr("msg.01f2c16cda65"), f"{self.board_display(board)}：{reason}")
            return True

    def disconnect_board(self, board_key: str):
        with self.lock:
            b = self.boards.get(board_key)
            if not b:
                return
            for pid in list(b.ports.values()):
                self.disconnect_port(pid, _tr("msg.5d0e73e23ad4"))

    # ------------------------------------------------------------------ queue helpers | ZH: ------------------------------------------------------------------ 队列助手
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
            # A queued request is re-validated immediately before the wire write: | ZH: 排队的请求在写入之前立即重新验证：
            # target board, connection generation, boot and role must still match. | ZH: 目标板、连接生成、引导和角色仍然必须匹配。
            if req.guard and not self._guard_ok(port, req.guard):
                self._log("WARN", _tr("msg.6cbb7335b5b5"), _tr("msg.f3edaabb647b", _0=port.label, _1=P.TYPE_NAMES.get(req.kind, req.kind)))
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
                self._log("ERROR", _tr("msg.6cbb7335b5b5"), _tr("msg.37ad8fc1bf97", _0=port.label, _1=exc))
                self.disconnect_port(port.id, _tr("msg.37dfdd46f051", _0=exc))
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
                port.transport.write(pend.frame)  # identical seq and content | ZH: 相同的序列和内容
                port.tx_bytes += len(pend.frame)
                port.tx_frames += 1
            except Exception as exc:
                port.pending = None
                self.disconnect_port(port.id, _tr("msg.37dfdd46f051", _0=exc))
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
                board.last_error = _tr("msg.9ad2345df8a5")
            self._log("WARN", _tr("msg.c3f8933d77a3"), _tr("msg.a6022535bd2a", _0=port.label))
        elif req.kind == P.STOP:
            if board is not None:
                board.state = "stop_unconfirmed"
                board.last_error = _tr("msg.accc53074b45")
            self._log("WARN", _tr("msg.c3f8933d77a3"), _tr("msg.2da7096a30b3"))
        elif req.kind == P.PING:
            self._log("WARN", _tr("msg.94a9a3279543"), _tr("msg.2a20bcc9e8fc", _0=port.label))
        elif req.kind == P.GET_TEMP:
            if board is not None:
                board.temp_error = _tr("msg.19029cfe7216")
            self._log("WARN", _tr("msg.d3bea9efb1b9"), _tr("msg.393ed870c21a", _0=port.label))
        elif req.kind == P.GET_INFO:
            self._log("WARN", _tr("msg.6cbb7335b5b5"), _tr("msg.6cd41ce3cc05", _0=port.label))

    # ------------------------------------------------------------------ tick | ZH:  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  打钩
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
                    self._log("ERROR", _tr("msg.6cbb7335b5b5"), _tr("msg.ae3b8b1b824a", _0=port.label, _1=exc))
                    self.disconnect_port(port.id, _tr("msg.819eeb574611", _0=exc))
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
            self._log("ERROR", _tr("msg.af57b02c34e8"), _tr("msg.d107f21f33d9", _0=port.label, _1=exc))
            return
        port.rx_frames += len(frames)
        for fr in frames:
            try:
                self._on_frame(port, fr, now)
            except Exception as exc:
                self._log("ERROR", _tr("msg.b0c431675bce"), _tr("msg.ebc5727b2beb", _0=port.label, _1=fr.name(), _2=type(exc).__name__, _3=exc))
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
                    self._log("ERROR", _tr("msg.b0c431675bce"), _tr("msg.ae6f735d1c99", _0=port.label, _1=exc))
        port.partial_since = now if port.parser.pending_bytes() else 0.0
        self._log("WARN", _tr("msg.af57b02c34e8"), _tr("msg.9ef91ad007b0", _0=port.label, _1=port.parser.expired - before))

    def _on_frame(self, port: PortRuntime, fr: P.Frame, now: float):
        if fr.kind == P.DATA:
            self._on_data(port, fr, now)
            return
        pend = port.pending
        if pend is None or fr.seq != pend.seq:
            return  # late response from a timed-out request, or unsolicited | ZH: 超时请求或未经请求的延迟响应
        if fr.kind == P.ACK:
            try:
                ack = P.parse_ack(fr.payload)
            except P.ProtocolError:
                return
            if ack["original"] != pend.req.kind:
                return
            if ack["result"] == 0 and pend.req.kind in (P.STOP, P.PING):
                # STOP/PING ACK must carry the request's session id and come | ZH: STOP/PING ACK 必须携带请求的会话 ID 而来
                # from the port that owns the active session. | ZH: 来自拥有活动会话的端口。
                if fr.sid != pend.req.sid:
                    self._log("WARN", _tr("msg.b0c431675bce"), _tr("msg.8fc497c9f327", _0=port.label, _1=P.TYPE_NAMES.get(pend.req.kind, pend.req.kind), _2=fr.sid, _3=pend.req.sid))
                    return
                b = self.boards.get(port.board_key) if port.board_key else None
                ss = b.session if b is not None else None
                if (ss is None or not ss.active or ss.owner_port != port.id
                        or ss.sid != fr.sid or ss.owner_generation != port.generation):
                    self._log("WARN", _tr("msg.b0c431675bce"), _tr("msg.07bb3a687992", _0=port.label, _1=P.TYPE_NAMES.get(pend.req.kind, pend.req.kind)))
                    return
            if ack["result"] == 0 and pend.req.kind in (P.START, P.START_DIR) and fr.sid == 0:
                self._log("WARN", _tr("msg.b0c431675bce"), _tr("msg.b2d68e51f20c", _0=port.label))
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

    # ------------------------------------------------------------------ INFO merge | ZH: ------------------------------------------------------------------ 信息合并
    def board_display(self, b: BoardRecord) -> str:
        if b.alias:
            return b.alias
        provider = getattr(self, "component_display_provider", None)
        if provider is not None:
            try:
                text = provider(b)
                if text:
                    return text
            except Exception:
                pass
        if b.model == 1:
            return f"L1 V1-mini #{b.uid_hex[-4:]}"
        if b.model == 0xFF01:
            return f"SIM {b.rows}×{b.cols} #{b.uid_hex[-4:]}"
        return _tr("msg.edb69df0dd88", _0=b.model, _1=b.uid_hex[-4:])

    def _apply_board_policy(self, board: BoardRecord, info: P.Info):
        # ZH: 内置 L1/SIM 的硬规则不可被外部包改写；其余型号必须由唯一启用且验证通过的外部组件通过身份/修订/映射/几何/协议/固件范围校验。
        # EN: Hard built-in L1/SIM rules cannot be widened by external packages; other models need one enabled verified external component passing identity/revision/map/geometry/protocol/firmware checks.
        base = ""
        if info.model == 1:
            if info.rows != 12 or info.cols != 12 or info.map_id != 1 or info.fmt != 1:
                base = _tr("msg.e5331cf9d8a8")
        elif info.model == 0xFF01 and board.source == "sim":
            base = ""
        else:
            base = _tr("msg.af95f17fe634")
        board.component_external = False
        board.component_reason = ""
        if base and info.model != 1 and self.component_resolver is not None:
            try:
                ok, why = self.component_resolver(info, board.source)
            except Exception as exc:
                ok, why = False, type(exc).__name__
            board.component_reason = "" if ok else str(why or "")
            if ok:
                board.component_external = True
                base = ""
            elif board.component_reason and not board.component_reason.startswith("builtin_"):
                base = _tr("msg.af95f17fe634") + " (" + board.component_reason + ")"
        board.readonly_reason = base
        board.controllable = not board.conflict and not board.readonly_reason

    def recheck_component_permissions(self):
        """ZH: 组件变更后按现有 INFO 重算空闲板权限；不重建端口/会话、不改映射、不重发 START，活动会话与录盘保持锁定配置。
        EN: Recompute idle-board permissions from existing INFO after component changes; never rebuilds ports/sessions, changes mapping or resends START; active sessions and recordings keep their locked configuration."""
        with self.lock:
            for b in self.boards.values():
                info = b.info
                if info is None:
                    continue
                if b.session is not None and b.session.active:
                    continue
                if b.recorder is not None:
                    continue
                if b.state in ("capturing", "waiting_first", "starting", "stopping", "stop_unconfirmed"):
                    continue
                self._apply_board_policy(b, info)

    def _on_info(self, port: PortRuntime, frame: P.Frame, now: float):
        try:
            info = P.parse_info(frame)
        except P.ProtocolError as exc:
            self._log("WARN", _tr("msg.b0c431675bce"), _tr("msg.122dea710ea4", _0=port.label, _1=exc))
            return
        old_key = port.board_key
        old_role = port.role
        old_board = self.boards.get(old_key) if old_key else None
        skey = f"{port.kind}:{info.key}"

        # (1) same physical port now answers as a different board: unbind the old node. | ZH: (1) 相同的物理端口现在作为不同的板应答：解绑旧节点。
        if old_board is not None and old_key != skey:
            if old_board.session is not None and old_board.session.active and old_board.session.owner_port == port.id:
                self._finish_session(old_board, _tr("msg.c00f3d2f2a90"), now, "lost")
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
            # invalidate every old guard/pending/queued request on this connection | ZH: 使该连接上的每个旧防护/待处理/排队请求无效
            port.generation += 1
            port.pending = None
            port.queue.clear()
            port.info = None
            port.role = None
            port.board_key = None
            self._log("WARN", _tr("msg.6cbb7335b5b5"), _tr("msg.cfe67b663f7e", _0=port.label, _1=old_key))

        board = self.boards.get(skey)
        if board is None:
            board = BoardRecord(skey, info.model, info.uid, port.kind)
            board.boot = info.boot
            self.boards[skey] = board
            self._log("INFO", _tr("msg.01f2c16cda65"), _tr("msg.b12bde53db08", _0=self.board_display(board), _1=info.rows, _2=info.cols))
        elif board.boot is not None and board.boot != info.boot:
            # same UID rebooted: invalidate session, stale role info and other port bindings. | ZH: 相同的 UID 重新启动：会话无效、角色信息过时和其他端口绑定。
            self._log("INFO", _tr("msg.01f2c16cda65"), _tr("msg.d6d47e85c9e7", _0=self.board_display(board), _1=board.boot, _2=info.boot))
            if board.session is not None and board.session.active:
                self._finish_session(board, _tr("msg.cdd26e93836d"), now, "idle")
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

        # Same board, role changed (e.g. a port re-enumerated with the other role): drop old role. | ZH: 同一板，角色发生变化（例如，用另一个角色重新枚举端口）：删除旧角色。
        if old_board is board and old_role is not None and old_role != info.role:
            if board.ports.get(old_role) == port.id:
                board.ports.pop(old_role, None)
                board.infos.pop(old_role, None)

        port.info = info
        port.role = info.role
        port.parser.data_len = info.data_len

        # Recompute the conflict state from the currently active role info only. | ZH: 仅根据当前活动的角色信息重新计算冲突状态。
        board.conflict = ""
        other = None
        for r, i in board.infos.items():
            if r != info.role and r in board.ports:
                other = i
        if other is not None and other.signature() != info.signature():
            if other.app_version != info.app_version:
                board.conflict = _tr("msg.1fc670205dc5")
            elif other.hw_revision != info.hw_revision:
                board.conflict = _tr("msg.0c989f29fca9")
            elif other.boot != info.boot:
                board.conflict = _tr("msg.b0ec090f70d1")
            else:
                board.conflict = _tr("msg.c947c24fc6c6")
        prev_owner = board.ports.get(info.role)
        if prev_owner and prev_owner != port.id and prev_owner in self.ports:
            board.conflict = board.conflict or _tr("msg.f969f53c5140")
        board.infos[info.role] = info
        if not (prev_owner and prev_owner != port.id and prev_owner in self.ports):
            board.ports[info.role] = port.id
        port.board_key = board.key
        board.info_serial += 1
        self._apply_board_policy(board, info)
        for d in info.temp_sources:
            if d.source_id not in board.temps:
                board.temps[d.source_id] = TempState(d.source_id, d.kind, d.period_ms,
                                                     boot=info.boot, board_key=board.key)
        if board.next_temp is None:
            board.next_temp = now + 0.05
        if board.state in ("disconnected", "lost"):
            board.state = "idle"
        self._log("INFO", _tr("msg.01f2c16cda65"), _tr("msg.ef3025be7b1a", _0=self.board_display(board), _1=info.app_version or _tr("msg.d9c32a4c3dda"), _2=info.hw_revision or _tr("msg.89ba8f1a7c13"), _3=info.role))

    def _on_status(self, port: PortRuntime, st: dict, now: float):
        b = self.boards.get(port.board_key) if port.board_key else None
        if b is not None:
            b.status = dict(st, at=now)

    # ------------------------------------------------------------------ ACK handlers | ZH: ------------------------------------------------------------------ ACK 处理程序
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
                b.last_error = _tr("msg.93d177feebe3", _0=P.ACK_TEXT.get(result, result))
                self._log("WARN", _tr("msg.c3f8933d77a3"), f"{self.board_display(b)} {b.last_error}")
                return
            if fr.sid == 0:
                b.state = "idle"
                b.last_error = _tr("msg.3b2ec05acd54")
                return
            s = Session(sid=fr.sid, boot=b.boot or 0, mode=req.mode, single=req.single,
                        mhz_req=req.mhz, mhz_ack=ack["mhz"], direction=req.direction,
                        owner_port=port.id, started_at=now, started_wall=time.time(),
                        owner_generation=port.generation)
            b.session = s
            if cancel:
                # STOP was pressed while START was awaiting its ACK: stop immediately. | ZH: 当 START 等待其 ACK 时按下 STOP：立即停止。
                b.state = "stopping"
                b.next_ping = None
                b.next_temp = now + 0.1
                b.last_data_at = now
                self._enqueue(port, Request(kind=P.STOP, sid=s.sid, timeout=0.3, retries=2,
                                            priority=0, tag="stop",
                                            guard=(b.key, port.generation, b.boot, port.role)))
                self._log("INFO", _tr("msg.c3f8933d77a3"), _tr("msg.6d714d01222c", _0=self.board_display(b), _1=s.sid))
                return
            b.state = "waiting_first"
            b.last_data_at = now
            b.next_ping = now + 0.5
            b.next_temp = now + 0.1
            b.last_error = ""
            b.last_stop_reason = ""
            self._log("INFO", _tr("msg.c3f8933d77a3"), _tr("msg.cf8fc6d5752b", _0=self.board_display(b), _1=s.sid, _2=_tr("msg.6fe4ab9915ff") if s.single else str(round(s.mhz_ack / 1000, 1)) + ' Hz'))
        elif req.kind == P.STOP:
            if b is None:
                return
            if result == 0:
                ss = b.session
                if (ss is None or not ss.active or ss.owner_port != port.id
                        or ss.sid != fr.sid or ss.owner_generation != port.generation):
                    self._log("WARN", _tr("msg.c3f8933d77a3"), _tr("msg.70d9e3ccca23", _0=port.label, _1=fr.sid))
                    return
                self._finish_session(b, _tr("msg.54c8e5239b18"), now)
            else:
                b.state = "stop_unconfirmed"
                b.last_error = _tr("msg.bf743ad60ac3", _0=P.ACK_TEXT.get(result, result))
                self._log("WARN", _tr("msg.c3f8933d77a3"), b.last_error)
        elif req.kind == P.PING:
            if result == 0:
                ss = b.session if b is not None else None
                if (ss is not None and ss.active and ss.owner_port == port.id
                        and ss.sid == fr.sid and ss.owner_generation == port.generation):
                    b.last_ping_ack = now
                else:
                    self._log("WARN", _tr("msg.94a9a3279543"), _tr("msg.5d6ac6d4895c", _0=port.label))
            else:
                self._log("WARN", _tr("msg.94a9a3279543"), _tr("msg.3c222381996d", _0=port.label, _1=P.ACK_TEXT.get(result, result)))

    # ------------------------------------------------------------------ DATA path | ZH: ------------------------------------------------------------------ 数据路径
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
            self._log("WARN", _tr("msg.54b8a90b3ce6"), _tr("msg.3b4d2cb9eb16", _0=len(fr.payload), _1=b.info.data_len))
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
            self._log("INFO", _tr("msg.c3f8933d77a3"), _tr("msg.ea81f24c3ad2", _0=self.board_display(b)))
        if b.recorder is not None:
            try:
                # non-blocking: the writer thread owns all file I/O | ZH: 非阻塞：写入线程拥有所有文件 I/O
                b.recorder.add_frame(fr, time.monotonic_ns(), time.time_ns(), gaps=dgap)
            except RecordingOverflow as exc:
                rec = b.recorder
                b.recorder = None
                self._log("ERROR", _tr("msg.9058a1c2c59e"), _tr("msg.1566e0e5a4bc", _0=self.board_display(b), _1=exc))
                try:
                    rec.close(_tr("msg.69eab9c323ab"))
                except Exception:
                    pass
                self.stop_capture(b.key)
            except Exception as exc:
                rec = b.recorder
                b.recorder = None
                self._log("ERROR", _tr("msg.9058a1c2c59e"), _tr("msg.4a82ea71f153", _0=exc))
                try:
                    rec.close(_tr("msg.cf93dfc31e2b"))
                except Exception:
                    pass
        if s.single:
            self._finish_session(b, _tr("msg.3cef89bbbf29"), now)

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
            self._log("INFO", _tr("msg.c3f8933d77a3"), _tr("msg.bfc0872fa77f", _0=self.board_display(b), _1=reason))

    # ------------------------------------------------------------------ watchdog & schedule | ZH: ------------------------------------------------------------------ 看门狗和时间表
    def _watchdogs(self, now: float):
        for b in self.boards.values():
            r = b.recorder
            if r is not None and getattr(r, "error", None):
                b.recorder = None
                self._log("ERROR", _tr("msg.9058a1c2c59e"), _tr("msg.fe4660229b18", _0=self.board_display(b), _1=r.error))
                try:
                    r.close(_tr("msg.cf93dfc31e2b"))
                except Exception:
                    pass
            while b.rate_times and now - b.rate_times[0] > 1.0:
                b.rate_times.popleft()
            s = b.session
            if s is None or not s.active:
                continue
            if b.state == "waiting_first" and now - s.started_at > 1.5:
                self._finish_session(b, _tr("msg.44bb153111db"), now, "lost")
            elif b.state == "capturing" and now - b.last_data_at > 2.0:
                self._finish_session(b, _tr("msg.dba858337545"), now, "lost")

    def _schedule(self, now: float):
        for b in self.boards.values():
            info = b.info
            has_temp = bool(info and info.temp_sources)
            active = bool(b.session and b.session.active and b.state in ("waiting_first", "capturing"))
            if active:
                port = self.ports.get(b.session.owner_port)
                if port is None or port.closed:
                    self._finish_session(b, _tr("msg.570f6d331cce"), now, "lost")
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

    # ------------------------------------------------------------------ temperature | ZH:  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  温度
    def _on_temp(self, port: PortRuntime, seq: int, fr: P.Frame, now: float):
        info = port.info
        if info is None:
            return
        try:
            values = P.parse_temp(fr, info, seq, port.role, 0)
        except P.ProtocolError as exc:
            self._log("WARN", _tr("msg.d3bea9efb1b9"), _tr("msg.cdf53300af05", _0=port.label, _1=exc))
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
                    # The same sample that already expired came back after a | ZH: 已经过期的同一个样品在经过一段时间后又回来了
                    # 32-bit clock wrap with status 0: do not revive it.  A truly | ZH: 状态为 0 的 32 位时钟回绕：不恢复它。  一个真正的
                    # new sample has a different sample_us and is accepted below; | ZH: 新样本具有不同的sample_us，并在下面被接受；
                    # parse_temp uses delta32 for genuine wrap acceptance. | ZH: parse_temp 使用 delta32 进行真正的包装接受。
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
                    # Same sample read again: keep the FIRST-arrival anchor. | ZH: 再次读取相同的示例：保留先到锚点。
                    # Re-reading a cached sample cannot make its age younger. | ZH: 重新读取缓存的样本不能使其年龄更年轻。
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

    # ------------------------------------------------------------------ user actions | ZH: ------------------------------------------------------------------ 用户操作
    def _board_control_port(self, b: BoardRecord) -> Optional[PortRuntime]:
        for role in (1, 2):
            pid = b.ports.get(role)
            if pid and pid in self.ports:
                return self.ports[pid]
        return None

    def _control_cap(self, b: BoardRecord, info: P.Info, mode: int, direction: int):
        if b.controllable is False:
            return None, b.conflict or b.readonly_reason or _tr("msg.04aaedc59c59")
        if info.bidir is not None:
            lim = info.bidir.limit(mode, direction)
            if lim is None:
                return None, _tr("msg.b218bae1e76b")
            cap = min(info.max_acq, info.max_port, lim)
        else:
            if direction not in (0, 1):
                return None, _tr("msg.fef77f845ee9")
            if info.mode_table:
                mm = dict(info.mode_table).get(mode)
                if not mm:
                    return None, _tr("msg.a6a9cc5de55f")
                cap = min(info.max_acq, info.max_port, mm)
            elif info.model == 1 and mode == P.MODE_P2:
                cap = min(info.max_acq, info.max_port)
            elif info.model == 1:
                return None, _tr("msg.d8bd86becd50")
            elif getattr(b, "component_external", False) and mode == P.MODE_P2:
                # ZH: 外部新板只开放设备已报告的 P2 上限，不推断额外模式/速率。 EN: For new external boards only P2 within the device-reported limits is offered; no extra modes/rates are inferred.
                cap = min(info.max_acq, info.max_port)
            else:
                return None, _tr("msg.e32f2cf62550")
        return cap, ""

    def start_capture(self, board_key: str, mode: int = 2, single: bool = False,
                      mhz: int = 500000, direction: int = 0):
        "ZH: 预验证并发送 START（或 START_DIR 仅适用于模拟双向板）。\n\nEN: Pre-validate and send START (or START_DIR only for simulated bidirectional boards)."
        with self.lock:
            b = self.boards.get(board_key)
            if b is None:
                return False, _tr("msg.f0497da8adbe")
            if b.state in ("starting", "waiting_first", "capturing", "stopping", "stop_unconfirmed"):
                return False, _tr("msg.2d24265c8b0a")
            port = self._board_control_port(b)
            if port is None or port.info is None:
                return False, _tr("msg.10cbbed0e7e0")
            info = port.info
            # ZH: 发出 START 前由引擎层按当前组件状态再次确认资格，避免禁用/回退后沿用旧权限。
            # EN: Before START the engine re-confirms eligibility against current component state so disabled/rolled-back packages never reuse stale permission.
            if self.component_resolver is not None:
                self._apply_board_policy(b, info)
            if b.conflict:
                return False, _tr("msg.b738de16d1cc", _0=b.conflict)
            if b.readonly_reason:
                return False, _tr("msg.b738de16d1cc", _0=b.readonly_reason)
            if info.bidir is not None and b.source != "sim":
                return False, _tr("msg.0c08ed3390ce")
            if direction == 0:
                direction = 1
            if single:
                mhz = 0
                if not info.cap_single:
                    return False, _tr("msg.096ab8f0ad8c")
            else:
                if not info.cap_continuous:
                    return False, _tr("msg.18bafbc22233")
                if mhz <= 0:
                    return False, _tr("msg.3387ac47a4bb")
            cap, msg = self._control_cap(b, info, mode, direction)
            if cap is None:
                return False, msg
            if (not single) and mhz > cap:
                return False, _tr("msg.89cc07a43ced", _0=mhz / 1000, _1=cap / 1000)
            if info.bidir is None and direction == 2:
                return False, _tr("msg.e1cb3f32b89a")
            if info.bidir is not None and direction not in (1, 2):
                return False, _tr("msg.67be4eafbb79")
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
                return False, _tr("msg.ae41392f2525")
            b.state = "starting"
            b.state_changed_at = time.monotonic()
            b.last_error = ""
            self._log("INFO", _tr("msg.c3f8933d77a3"), _tr("msg.6af850b0fce2", _0=self.board_display(b), _1=mode, _2=_tr("msg.6fe4ab9915ff") if single else str(round(mhz / 1000, 1)) + ' Hz', _3=direction))
            return True, ""

    def stop_capture(self, board_key: str):
        with self.lock:
            b = self.boards.get(board_key)
            if b is None:
                return False, _tr("msg.f0497da8adbe")
            # START was sent but its ACK has not arrived yet: remember a cancel intent. | ZH: START 已发送，但 ACK 尚未到达：记住取消意图。
            if b.state == "starting" and (b.session is None or not b.session.active):
                for pid in list(b.ports.values()):
                    port = self.ports.get(pid)
                    if port is None:
                        continue
                    if port.pending is not None and port.pending.req.tag == "start":
                        b.start_cancel = True
                        b.state_changed_at = time.monotonic()
                        self._log("INFO", _tr("msg.c3f8933d77a3"), _tr("msg.9ba811c07f85", _0=self.board_display(b)))
                        return True, _tr("msg.765eb47c221b")
                    for req in list(port.queue):
                        if req.tag == "start":
                            port.queue.remove(req)
                            b.state = "idle"
                            b.start_cancel = False
                            self._log("INFO", _tr("msg.c3f8933d77a3"), _tr("msg.1620d1e91c43", _0=self.board_display(b)))
                            return True, _tr("msg.8e73f7c89c6d")
                b.state = "idle"
                b.start_cancel = False
                return True, _tr("msg.4480824bd76e")
            if b.session is None or not b.session.active:
                return False, _tr("msg.3de6b9d4a627")
            if b.state == "stopping":
                return True, _tr("msg.ec4d3600ef16")
            port = self.ports.get(b.session.owner_port)
            if port is None or port.closed:
                self._finish_session(b, _tr("msg.570f6d331cce"), time.monotonic(), "lost")
                return False, _tr("msg.9329096caafa")
            if b.session.owner_generation != port.generation:
                self._finish_session(b, _tr("msg.ec53300f99d5"), time.monotonic(), "lost")
                return False, _tr("msg.4496a9184f61")
            b.state = "stopping"
            b.state_changed_at = time.monotonic()
            if port.pending is not None and port.pending.req.tag == "temp":
                port.pending = None
            self._enqueue(port, Request(kind=P.STOP, sid=b.session.sid, timeout=0.3, retries=2,
                                        priority=0, tag="stop",
                                        guard=(b.key, port.generation, b.boot, port.role)))
            self._log("INFO", _tr("msg.c3f8933d77a3"), _tr("msg.c86d71827c0c", _0=self.board_display(b), _1=b.session.sid))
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

    # ------------------------------------------------------------------ recording | ZH:  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  记录
    def _recording_context(self, b: BoardRecord, s: Session) -> dict:
        info_main = b.info
        ctx = {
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
            # A snapshot (points, units, method, version, direction) frozen at record start. | ZH: 在记录开始时冻结的快照（点、单位、方法、版本、方向）。
            "calibration": self.calibrations.get(b.key),
        }
        # ZH: 采集时冻结实际使用的组件版本、方案、配置与映射快照；旧记录没有该字段仍可读。
        # EN: Freeze the actually used component versions, scheme, profile and mapping snapshot at capture time; older records without it stay readable.
        provider = getattr(self, "component_snapshot_provider", None)
        if provider is not None:
            try:
                snap = provider(b)
            except Exception:
                snap = None
            if isinstance(snap, dict) and snap:
                ctx["components"] = snap
                if snap.get("board_id"):
                    ctx["board"]["board_id"] = snap.get("board_id")
                if snap.get("revision"):
                    ctx["board"]["revision"] = snap.get("revision")
        return ctx

    def set_calibration(self, board_key: str, snapshot: dict | None):
        "ZH: 将校准快照绑定/取消绑定到一块板（通过 board_key）。\n\n        快照必须包含sensor_id、版本、单位、方法、方向\n        和曲线点； UI显示和录制都读取此绑定。\n\nEN: Bind/unbind a calibration snapshot to one board (by board_key).\n\n        The snapshot must contain sensor_id, version, units, method, direction\n        and the curve points; UI display and recording both read this binding."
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
                os.mkdir(cand)   # atomic claim; fails if another writer got the name | ZH: 原子声明；如果其他作家知道名字则失败
                return cand
            except FileExistsError:
                continue
        raise FileExistsError(_tr("msg.8f1d0be803d8"))

    def start_recording(self, board_key: str, directory=None):
        with self.lock:
            b = self.boards.get(board_key)
            if b is None:
                return False, _tr("msg.f0497da8adbe")
            if b.session is None or not b.session.active:
                return False, _tr("msg.9a50cde521bd")
            if b.recorder is not None:
                return False, _tr("msg.5a1069e64cd6")
            try:
                if directory is None:
                    directory = self._claim_record_dir(b)
                rw = RecordingWriter(directory, self._recording_context(b, b.session))
            except Exception as exc:
                self._log("ERROR", _tr("msg.9058a1c2c59e"), _tr("msg.67afe0be1a67", _0=exc))
                return False, str(exc)
            b.recorder = rw
            b.recording_dir = str(directory)
            self._log("INFO", _tr("msg.9058a1c2c59e"), _tr("msg.b43b2337f0de", _0=directory))
            return True, str(directory)

    def stop_recording(self, board_key: str):
        with self.lock:
            b = self.boards.get(board_key)
            if b is None or b.recorder is None:
                return False, _tr("msg.bcee6ee62d9c")
            path = b.recording_dir
            b.recorder.close(_tr("msg.c8bbdf43ddec"))
            b.recorder = None
            self._log("INFO", _tr("msg.9058a1c2c59e"), _tr("msg.a722ab0d6a09", _0=path))
            return True, path
