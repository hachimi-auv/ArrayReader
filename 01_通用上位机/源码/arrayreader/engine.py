"ZH: 主机引擎：每端口字节流、协议状态机和会话。\n\n一个引擎拥有所有端口和板卡。  后台线程调用tick()几次\n每秒一百次； UI 在同一锁下读取状态且永不阻塞\n带有绘画或磁盘提示的协议循环。  录音被缓冲并且\n每帧刷新，因此停止或断开会留下可读的完整前缀。\n\nEN: Host engine: per-port byte streams, protocol state machines and sessions.\n\nOne Engine owns all ports and boards.  A background thread calls tick() a few\nhundred times per second; UI reads state under the same lock and never blocks\nthe protocol loop with painting or disk prompts.  Recording is buffered and\nflushed per frame so a stop or disconnect leaves a readable, complete prefix."
from __future__ import annotations
from .i18n import tr as _tr

import copy
import json
import os
import secrets
import threading
import time
from collections import deque
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Optional

import numpy as np

from . import protocol as P
from . import rate_config as RC
from .recorder import RecordingWriter, RecordingOverflow, info_to_dict
from .simulator import VirtualBoard
from .transport import SerialTransport, SimTransport
from .version import APP_VERSION


def _clone_snapshot(snapshot):
    """ZH: 录制/绑定用快照深拷贝；旧 i18n 包装对象无法 deepcopy 时以 JSON 往返降级。 EN: Deep-copy snapshots for recording/binding; fall back to a JSON round-trip when legacy i18n wrappers cannot be deep-copied."""
    if snapshot is None:
        return None
    try:
        return copy.deepcopy(snapshot)
    except Exception:
        try:
            return json.loads(json.dumps(snapshot, ensure_ascii=False, default=str))
        except Exception:
            return dict(snapshot) if isinstance(snapshot, dict) else snapshot


def _plain_value(value):
    "ZH: 深拷贝为普通 JSON 值（把 i18n 的 _Translated 字符串转成纯 str，避免 deepcopy 失败）。 EN: Deep-copy to plain JSON values (turns i18n _Translated strings into plain str so deepcopy never fails)."
    if isinstance(value, dict):
        return {str(k): _plain_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain_value(v) for v in value]
    if isinstance(value, str):
        return str(value)
    try:
        return copy.deepcopy(value)
    except Exception:
        return value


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
    # ZH: 时间轴分段与换速溯源（同板多次会话显式分段，不合并速率）。 EN: Timeline segment and rate-change lineage (explicit segments on the same board; rates never merged).
    segment_index: int = 0
    segment_kind: str = "initial"
    previous_sid: Optional[int] = None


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
        # ZH: 09 运行中换速状态与时间轴分段；终态保留供 UI 显示，不阻塞下一次开始/停止。
        # EN: 09 runtime rate-change state and timeline segments; final phases stay for UI and never block a new start/stop.
        self.rate_change: Optional[dict] = None
        self.rate_segments: list = []
        self.pending_start_mhz: Optional[int] = None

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
        self.rate_change = None
        self.rate_segments = []
        self.pending_start_mhz = None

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
        # ZH: 任务10B：原始帧监听器（异常隔离，不阻断采集/录制）；录制上下文附带接线快照。
        # EN: Task 10B: raw-frame listeners (exception-isolated, never break capture/recording); recording context carries the wiring snapshot.
        self.data_listeners: list = []
        # ZH: 09：帧率偏好（engine 在 START ACK 成功时只记请求值）；QSettings 持久化由主窗口通过回调完成。
        # EN: 09: rate preferences (engine records only the requested value on successful START ACK); the main window persists via callback.
        self.rate_preferences = RC.RatePreferences()
        self.rate_preference_callback = None
        self.recording_guard = None
        self._rate_change_seq = 0
        # ZH: 换速兜底期限（覆盖队列丢失/守卫失效）；常规 STOP/START 请求自身 0.3s×3 仍先触发。
        # EN: Fallback deadline for rate changes (covers dropped queue entries/invalidated guards); normal 0.3s x 3 STOP/START timeouts fire first.
        self._RATE_CHANGE_TIMEOUT = 4.0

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

    # ------------------------------------------------------------------ raw-frame listeners | ZH: 原始帧监听（任务10B）
    def add_data_listener(self, callback) -> bool:
        """ZH: 注册原始帧监听器；在最近帧/记录更新后、写入录制器前按快照调用，异常被隔离。

        回调签名：callback(board, session, codes, frame, now_monotonic, now_wall)。
        监听器应只读；list 为空时零开销。

        EN: Register a raw-frame listener; called on a snapshot after latest/recent updates and
        before the recorder write, with exceptions isolated. Callback signature:
        callback(board, session, codes, frame, now_monotonic, now_wall). Listeners are read-only;
        an empty list has zero overhead.
        """
        if not callable(callback):
            return False
        with self.lock:
            if callback not in self.data_listeners:
                self.data_listeners.append(callback)
        return True

    def remove_data_listener(self, callback) -> bool:
        """ZH: 移除原始帧监听器；未注册返回 False。 EN: Remove a raw-frame listener; False when not registered."""
        with self.lock:
            try:
                self.data_listeners.remove(callback)
                return True
            except ValueError:
                return False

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
                    board.rate_segments = []
                    board.pending_start_mhz = None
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
                    board.rate_segments = []
                    board.pending_start_mhz = None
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
            # ZH: 09：START 真正写入线路前，按同一板/接口代次/最新 INFO 再次校验能力与速率；变化时丢弃请求而不是发出旧配置。
            # EN: 09: immediately before START goes on the wire, revalidate capability and rate against the same board/port generation and latest INFO; drop the request on change instead of sending stale settings.
            if req.kind in (P.START, P.START_DIR):
                start_board = self.boards.get(port.board_key) if port.board_key else None
                why = self._revalidate_start_before_wire(start_board, port, req)
                if why:
                    self._abort_start_before_wire(start_board, port, req, why, now)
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
            if board is not None:
                board.pending_start_mhz = None
                rc = board.rate_change
                if rc is not None and rc.get("phase") == "starting":
                    if rc.get("cancel_requested"):
                        self._rate_change_final(board, "cancelled", error_code="cancelled",
                                                error_key="ui.rate.error.cancelled", now=now, old_stopped=True)
                    else:
                        self._set_rate_change_failed(board, "start_timeout", "ui.rate.error.start_timeout",
                                                     {}, now, old_stopped=True)
            self._log("WARN", _tr("msg.c3f8933d77a3"), _tr("msg.a6022535bd2a", _0=port.label))
        elif req.kind == P.STOP:
            if board is not None:
                board.state = "stop_unconfirmed"
                board.last_error = _tr("msg.accc53074b45")
                rc = board.rate_change
                if rc is not None and rc.get("phase") in ("stopping", "transition"):
                    self._set_rate_change_failed(board, "stop_timeout", "ui.rate.error.stop_timeout",
                                                 {}, now, old_stopped=False)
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
            rc = b.rate_change if req.tag == "rate_start" else None
            if req.tag == "rate_start" and (rc is None or rc.get("phase") != "starting"):
                # ZH: 已放弃/超时/被替换的换速 START 迟到 ACK：绝不创建会话或误启。 EN: Late ACK for an abandoned/timed-out/replaced rate-change START: never create a session or start capture.
                self._log("WARN", _tr("msg.c3f8933d77a3"), _tr("ui.rate.change.late_ack_ignored", _0=port.label))
                return
            cancel = bool(b.start_cancel) or bool(rc is not None and rc.get("cancel_requested"))
            b.start_cancel = False
            b.pending_start_mhz = None
            if result != 0:
                b.state = "idle"
                b.last_error = _tr("msg.93d177feebe3", _0=P.ACK_TEXT.get(result, result))
                if rc is not None and b.rate_change is rc:
                    if rc.get("cancel_requested"):
                        self._rate_change_final(b, "cancelled", error_code="cancelled",
                                                error_key="ui.rate.error.cancelled", now=now, old_stopped=True)
                    else:
                        self._set_rate_change_failed(b, "start_failed", "ui.rate.error.start_failed",
                                                     {"detail": b.last_error}, now, old_stopped=True)
                self._log("WARN", _tr("msg.c3f8933d77a3"), f"{self.board_display(b)} {b.last_error}")
                return
            if fr.sid == 0:
                b.state = "idle"
                b.last_error = _tr("msg.3b2ec05acd54")
                if rc is not None and b.rate_change is rc:
                    self._set_rate_change_failed(b, "start_failed", "ui.rate.error.start_failed",
                                                 {"detail": b.last_error}, now, old_stopped=True)
                return
            prev_sid = rc.get("old_sid") if rc is not None else (b.session.sid if b.session is not None else None)
            seg_kind = "rate_change" if rc is not None else ("restart" if b.rate_segments else "initial")
            seg_index = len(b.rate_segments)
            s = Session(sid=fr.sid, boot=b.boot or 0, mode=req.mode, single=req.single,
                        mhz_req=req.mhz, mhz_ack=ack["mhz"], direction=req.direction,
                        owner_port=port.id, started_at=now, started_wall=time.time(),
                        owner_generation=port.generation, segment_index=seg_index,
                        segment_kind=seg_kind, previous_sid=prev_sid)
            b.session = s
            if cancel:
                # STOP was pressed while START was awaiting its ACK: stop immediately. | ZH: 当 START 等待其 ACK 时按下 STOP：立即停止。
                if rc is not None and b.rate_change is rc:
                    rc.update({"new_sid": s.sid, "new_mhz_req": s.mhz_req, "new_mhz_ack": s.mhz_ack,
                               "old_stopped": True})
                    self._rate_change_final(b, "cancelled", error_code="cancelled",
                                            error_key="ui.rate.error.cancelled", now=now, old_stopped=True)
                b.state = "stopping"
                b.next_ping = None
                b.next_temp = now + 0.1
                b.last_data_at = now
                self._enqueue(port, Request(kind=P.STOP, sid=s.sid, timeout=0.3, retries=2,
                                            priority=0, tag="stop",
                                            guard=(b.key, port.generation, b.boot, port.role)))
                self._log("INFO", _tr("msg.c3f8933d77a3"), _tr("msg.6d714d01222c", _0=self.board_display(b), _1=s.sid))
                return
            # ZH: 仅正常保留的新会话写入时间轴分段；取消/立即停止的空会话不生成可见分段。
            # EN: Only a normally retained new session appends a timeline segment; cancelled/immediately stopped empty sessions add no visible segment.
            b.rate_segments.append({"index": seg_index, "sid": s.sid, "started_at": now,
                                    "started_wall": s.started_wall, "mhz_req": s.mhz_req,
                                    "mhz_ack": s.mhz_ack, "mode": s.mode, "single": s.single,
                                    "direction": s.direction, "kind": seg_kind,
                                    "previous_sid": prev_sid})
            b.state = "waiting_first"
            b.last_data_at = now
            b.next_ping = now + 0.5
            b.next_temp = now + 0.1
            b.last_error = ""
            b.last_stop_reason = ""
            # ZH: 只记成功 START 的请求值（不是 ACK 量化值）；失败/取消不会走到这里。
            # EN: Record only the requested value of a successful START (never the quantised ACK); failures/cancellations never reach here.
            self._remember_rate_success(b, port, s)
            if rc is not None and b.rate_change is rc:
                rc.update({"new_sid": s.sid, "new_mhz_req": s.mhz_req, "new_mhz_ack": s.mhz_ack,
                           "old_stopped": True, "new_stopped": False})
                self._rate_change_final(b, "done", now=now, old_stopped=True, new_stopped=False)
                self._log("INFO", _tr("msg.c3f8933d77a3"),
                          _tr("ui.rate.change.done_log", _0=self.board_display(b), _1=rc.get("old_sid"),
                              _2=s.sid, _3=RC.format_mhz(rc.get("old_mhz_ack", 0)),
                              _4=RC.format_mhz(s.mhz_req), _5=RC.format_mhz(s.mhz_ack)))
            self._log("INFO", _tr("msg.c3f8933d77a3"), _tr("msg.cf8fc6d5752b", _0=self.board_display(b), _1=s.sid, _2=_tr("msg.6fe4ab9915ff") if s.single else RC.format_mhz(s.mhz_ack) + ' Hz'))
        elif req.kind == P.STOP:
            if b is None:
                return
            if result == 0:
                ss = b.session
                if (ss is None or not ss.active or ss.owner_port != port.id
                        or ss.sid != fr.sid or ss.owner_generation != port.generation):
                    self._log("WARN", _tr("msg.c3f8933d77a3"), _tr("msg.70d9e3ccca23", _0=port.label, _1=fr.sid))
                    return
                rc = b.rate_change
                rate_stop = bool(rc is not None and rc.get("phase") == "stopping")
                if rate_stop:
                    rc["phase"] = "transition"
                    rc["updated_at"] = now
                self._finish_session(b, _tr("msg.54c8e5239b18"), now)
                if rate_stop and b.rate_change is rc:
                    self._after_rate_stop_ack(b, rc, port, now)
            else:
                b.state = "stop_unconfirmed"
                b.last_error = _tr("msg.bf743ad60ac3", _0=P.ACK_TEXT.get(result, result))
                rc = b.rate_change
                if rc is not None and rc.get("phase") in ("stopping", "transition"):
                    self._set_rate_change_failed(b, "stop_failed", "ui.rate.error.stop_failed",
                                                 {"detail": P.ACK_TEXT.get(result, result)}, now,
                                                 old_stopped=False)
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
        # ZH: 任务10B：按快照分发只读原始帧；监听异常绝不打断采集或录制，空列表零开销。
        # EN: Task 10B: dispatch the read-only raw frame to a snapshot of listeners; listener errors never break capture/recording and an empty list costs nothing.
        if self.data_listeners:
            for cb in tuple(self.data_listeners):
                try:
                    cb(b, s, codes, fr, now, time.time())
                except Exception as exc:
                    self._log("WARN", _tr("msg.c3f8933d77a3"),
                              f"data listener error: {type(exc).__name__}: {exc}")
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
        # ZH: 会话意外结束时如实收尾换速状态（STOP ACK 内部的 transition 阶段除外）。 EN: Finalize rate-change state on unexpected session end (except the internal transition phase inside STOP ACK handling).
        self._rate_change_on_session_end(b, reason, now)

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
            # ZH: 09 换速兜底期限：等待 STOP/START 的 ACK 超过期限仍未完成时失败，绝不自动启动新会话。
            # EN: 09 rate-change fallback deadline: if STOP/START ACK is still outstanding past the limit, fail without ever auto-starting.
            rc = b.rate_change
            if rc is not None and rc.get("phase") in ("stopping", "starting"):
                deadline = rc.get("deadline")
                if deadline is not None and now > deadline:
                    self._rate_change_watchdog_timeout(b, now)
            s = b.session
            if s is None or not s.active:
                continue
            # ZH: 慢速采集按 ACK 周期与抖动余量放宽数据等待；控制 ACK/PING/端口移除判据保持独立。
            # EN: Slow capture widens only data waits using ACK period and jitter margin; control ACK/PING/port-removal criteria stay independent.
            plan = RC.watchdog_plan(s.mhz_ack, s.mhz_req, single=s.single)
            if b.state == "waiting_first" and now - s.started_at > plan.first_frame_s:
                self._finish_session(b, _tr("msg.44bb153111db"), now, "lost")
            elif b.state == "capturing" and now - b.last_data_at > plan.inter_frame_s:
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

    # ------------------------------------------------------------------ 09 rate helpers | ZH: 帧率能力/校验/状态与换速
    def _pref_keys(self, b: BoardRecord, port: Optional[PortRuntime], mode: int, direction: int):
        "ZH: 返回 (稳定键, 会话键)；稳定键来自实际控制口 INFO（含来源/型号/UID/角色/模式/方向），绝不使用 COM。 EN: Return (stable_key, session_key); stable key comes from actual control-port INFO (source/model/UID/role/mode/direction) and never uses COM."
        info = getattr(port, "info", None) or b.info
        role = getattr(port, "role", None) if port is not None else None
        if role is None and info is not None:
            role = getattr(info, "role", None)
        stable = None
        try:
            if port is not None and info is not None and getattr(port, "role", None) in (None, getattr(info, "role", None)):
                stable = RC.preference_key_for_info(info, source=b.source, role=role,
                                                    mode=int(mode), direction=int(direction))
        except Exception:
            stable = None
        session = f"session|{b.key}|{int(role or 0)}|{int(mode)}|{int(direction)}"
        return stable, session

    def _evaluate_capability_for_port(self, b: Optional[BoardRecord], port: Optional[PortRuntime],
                                      mode: int, direction: int, single: bool = False,
                                      *, apply_policy: bool = False) -> RC.RateCapability:
        info = getattr(port, "info", None) if port is not None else None
        if b is not None and info is not None and apply_policy and self.component_resolver is not None:
            self._apply_board_policy(b, info)
        return RC.evaluate_capability(
            info=info,
            controllable=bool(getattr(b, "controllable", True)) if b is not None else True,
            conflict=str(getattr(b, "conflict", "") or "") if b is not None else "",
            readonly_reason=str(getattr(b, "readonly_reason", "") or "") if b is not None else "",
            mode=int(mode or 0), direction=int(direction or 0), single=bool(single),
            source=str(getattr(b, "source", "") or "") if b is not None else "",
            role=(getattr(port, "role", None) if port is not None else None),
            port_id=(port.id if port is not None else ""),
            info_serial=int(getattr(b, "info_serial", 0) or 0) if b is not None else 0,
            generation=int(getattr(port, "generation", 0) or 0) if port is not None else 0,
            boot=(getattr(b, "boot", None) if b is not None else None),
            board_present=(b is not None),
            external=bool(getattr(b, "component_external", False)) if b is not None else False,
        )

    def _rate_error_message(self, code: str, cap: RC.RateCapability, *, b=None, port=None,
                            requested_mhz: int = 0, limit_mhz: int = 0, params=None) -> str:
        "ZH: 把共享校验错误码映射为本机文案；超限沿用旧 msg.* 以保持既有日志与测试兼容。 EN: Map shared validation codes to localised text; over-limit reuses the legacy msg.* key to preserve existing logs/tests."
        params = dict(params or {})
        info = getattr(port, "info", None) if port is not None else None
        if code == "over_limit":
            # ZH: 旧消息模板使用 :g；传 Decimal 保持 0.001 Hz 精度且兼容既有测试文案。
            # EN: The legacy template uses :g; pass Decimal to preserve 0.001 Hz precision while keeping legacy wording.
            req_hz = Decimal(int(requested_mhz)) / Decimal(RC.MHZ_PER_HZ)
            cap_hz = Decimal(int(limit_mhz)) / Decimal(RC.MHZ_PER_HZ)
            return _tr("msg.89cc07a43ced", _0=req_hz, _1=cap_hz)
        if code == "zero":
            return _tr("msg.3387ac47a4bb")
        if code == "negative":
            return _tr("ui.rate.error.negative")
        if code == "not_int":
            return _tr("ui.rate.error.not_int")
        if code == "out_of_range":
            return _tr("ui.rate.error.out_of_range")
        if code == "single_unsupported":
            return _tr("msg.096ab8f0ad8c")
        if code == "continuous_disabled":
            return _tr("msg.18bafbc22233")
        if code == "zero_limit":
            src = cap.limit_source or "max_acq"
            label = _tr("ui.rate.limit." + src) if src in ("max_acq", "max_port", "mode", "bidir") else src
            return _tr("ui.rate.error.zero_limit", _0=label)
        if code == "mode_unsupported":
            if info is not None:
                if getattr(info, "bidir", None) is not None:
                    return _tr("msg.a6a9cc5de55f")
                if getattr(info, "mode_table", ()):
                    return _tr("msg.a6a9cc5de55f")
                if getattr(info, "model", None) == 1:
                    return _tr("msg.d8bd86becd50")
                return _tr("msg.e32f2cf62550")
            return _tr("ui.rate.reason.mode_unsupported")
        if code == "direction_unsupported":
            if info is not None and getattr(info, "bidir", None) is not None:
                return _tr("msg.67be4eafbb79")
            if int(cap.direction or 0) not in (1, 2):
                return _tr("msg.fef77f845ee9")
            return _tr("msg.e1cb3f32b89a")
        if code == "conflict":
            why = (getattr(b, "conflict", "") if b is not None else "") or _tr("ui.rate.reason.conflict")
            return _tr("msg.b738de16d1cc", _0=why)
        if code == "readonly":
            why = ((getattr(b, "readonly_reason", "") if b is not None else "")
                   or str(params.get("reason", "")) or _tr("ui.rate.reason.readonly"))
            return _tr("msg.b738de16d1cc", _0=why)
        if code == "not_controllable":
            return _tr("msg.b738de16d1cc", _0=_tr("ui.rate.reason.not_controllable"))
        if code == "no_handshake":
            return _tr("msg.10cbbed0e7e0")
        if code == "no_board":
            return _tr("msg.f0497da8adbe")
        key = (cap.reason_key or "ui.rate.reason.not_controllable")
        try:
            return _tr(key, **params)
        except Exception:
            try:
                return _tr(key)
            except Exception:
                return key

    def _rate_validation_message(self, res: RC.RateValidation, *, b=None, port=None) -> str:
        return self._rate_error_message(res.code, res.capability, b=b, port=port,
                                        requested_mhz=res.requested_mhz, limit_mhz=res.limit_mhz,
                                        params=res.params)

    def _capability_failure_message(self, b, port, cap: RC.RateCapability) -> str:
        return self._rate_error_message(cap.status, cap, b=b, port=port, limit_mhz=cap.limit_mhz,
                                        params=cap.params)

    def _control_cap(self, b: BoardRecord, info: P.Info, mode: int, direction: int):
        "ZH: 旧接口兼容：按实际控制口与最新 INFO 重新判定上限（含 0 上限禁止）。 EN: Legacy-compatible ceiling helper: re-evaluates from the actual control port and latest INFO (zero limit forbidden)."
        port = self._board_control_port(b)
        if port is None or port.info is None:
            return None, _tr("msg.10cbbed0e7e0")
        cap = self._evaluate_capability_for_port(b, port, mode, direction, single=False)
        if cap.continuous_ok:
            return cap.limit_mhz, ""
        return None, self._capability_failure_message(b, port, cap)

    def rate_capability(self, board_key: str, mode=None, direction=None, single: bool = False) -> RC.RateCapability:
        "ZH: UI/命令共用的能力快照（实际控制口 + 最新 INFO，不触发组件重解析）。 EN: Capability snapshot shared by UI/commands (actual control port + latest INFO; does not re-run component resolution)."
        with self.lock:
            b = self.boards.get(board_key)
            md = int(mode if mode is not None else P.MODE_P2)
            dr = int(direction if direction is not None else P.DIR_FWD)
            if dr == 0:
                dr = P.DIR_FWD
            if b is None:
                return RC.evaluate_capability(info=None, board_present=False, mode=md, direction=dr,
                                              single=bool(single), source="", role=None)
            port = self._board_control_port(b)
            return self._evaluate_capability_for_port(b, port, md, dr, single=bool(single))

    def validate_rate(self, board_key: str, mhz, mode=None, direction=None, single: bool = False) -> RC.RateValidation:
        "ZH: 用共享模型校验请求 mHz（含能力/上限/零上限/单次忽略）；开始与换速内部同样走此路径。 EN: Validate requested mHz with the shared model (capability/limit/zero/single ignored); start and rate-change use the same path."
        with self.lock:
            cap = self.rate_capability(board_key, mode=mode, direction=direction, single=bool(single))
            return RC.validate_rate_request(mhz, cap, single=bool(single))

    def validate_rate_text(self, board_key: str, text, *, lang: str = "zh-CN",
                           mode=None, direction=None, single: bool = False) -> dict:
        "ZH: 命令面板/文本入口：解析并校验文本，返回结构化结果与本地化消息。 EN: Command-palette/text entry: parse and validate text, returning structured result plus localised message."
        with self.lock:
            try:
                mhz = RC.parse_rate_text(text, lang=lang)
            except RC.RateInputError as exc:
                return {"ok": False, "mhz": None, "effective_mhz": 0, "code": exc.code,
                        "message_key": exc.key, "params": {},
                        "message": _tr(exc.key), "validation": None}
            b = self.boards.get(board_key)
            port = self._board_control_port(b) if b is not None else None
            cap = self.rate_capability(board_key, mode=mode, direction=direction, single=bool(single))
            res = RC.validate_rate_request(mhz, cap, single=bool(single))
            msg = "" if res.ok else self._rate_validation_message(res, b=b, port=port)
            return {"ok": res.ok, "mhz": mhz, "effective_mhz": res.effective_mhz, "code": res.code,
                    "message_key": res.message_key, "params": res.params, "message": msg,
                    "validation": res.as_dict()}

    def _remember_rate_success(self, b: BoardRecord, port: PortRuntime, s: Session) -> None:
        "ZH: START ACK 成功后只记请求值（ACK 量化值不写偏好）；稳定键持久化，无稳定身份仅会话内。 EN: After a successful START ACK record only the requested value (never the quantised ACK); stable keys persist, no stable identity stays session-only."
        if s.single or not (s.mhz_req > 0) or self.rate_preferences is None:
            return
        stable, session = self._pref_keys(b, port, s.mode, s.direction)
        self.rate_preferences.remember_success(stable, session, s.mhz_req, ack_mhz=s.mhz_ack)
        cb = self.rate_preference_callback
        if cb is not None:
            try:
                cb(self.rate_preferences.to_dict())
            except Exception:
                pass

    def rate_preference_context(self, board_key: str, mode=None, direction=None) -> dict:
        "ZH: 返回当前控制口/模式/方向的偏好键与已存值，供编辑器恢复。 EN: Return preference keys and stored value for the current control port/mode/direction so the editor can restore."
        with self.lock:
            b = self.boards.get(board_key)
            md = int(mode if mode is not None else P.MODE_P2)
            dr = int(direction if direction is not None else P.DIR_FWD)
            if dr == 0:
                dr = P.DIR_FWD
            if b is None:
                return {"stable_key": None, "session_key": "", "mhz": None}
            port = self._board_control_port(b)
            stable, session = self._pref_keys(b, port, md, dr)
            mhz = self.rate_preferences.lookup(stable, session) if self.rate_preferences is not None else None
            return {"stable_key": stable, "session_key": session, "mhz": mhz}

    def rate_timer_models(self, board_key: str, mode=None) -> dict:
        "ZH: 返回 {effective, l1_preview}：模拟默认直通；仅可靠证据时提供 L1 候选固件预览模型。 EN: Return {effective, l1_preview}: simulators default to passthrough; the L1 candidate-firmware preview appears only on reliable evidence."
        with self.lock:
            b = self.boards.get(board_key)
            if b is None:
                return {"effective": None, "l1_preview": None}
            port = self._board_control_port(b)
            info = port.info if port is not None else None
            md = int(mode if mode is not None else P.MODE_P2)
            effective = RC.detect_timer_model(info, source=b.source, mode=md)
            preview = (RC.detect_timer_model(info, source=b.source, mode=md, sim_preview=True)
                       if b.source == "sim" else None)
            return {"effective": effective, "l1_preview": preview}

    def rate_timer_model(self, board_key: str, mode=None, sim_preview: bool = False):
        with self.lock:
            b = self.boards.get(board_key)
            if b is None:
                return None
            port = self._board_control_port(b)
            return RC.detect_timer_model(port.info if port is not None else None, source=b.source,
                                         mode=int(mode if mode is not None else P.MODE_P2),
                                         sim_preview=bool(sim_preview))

    def rate_stats(self, board_key: str, now: Optional[float] = None) -> dict:
        "ZH: 基于主机单调时间的帧率统计（慢速：距上帧、跨周期估算、等待下一帧；不依赖设备回绕）。 EN: Host-monotonic rate statistics (slow: since last frame, multi-period estimate, waiting for next frame; independent of device rollover)."
        with self.lock:
            now = time.monotonic() if now is None else now
            b = self.boards.get(board_key)
            if b is None:
                return {}
            s = b.session
            if s is None:
                out = RC.slow_rate_stats(now=now).as_dict()
                out.update({"board_key": b.key, "session_present": False, "session_active": False,
                            "sid": None, "state": b.state, "single": False,
                            "mhz_req": 0, "mhz_ack": 0, "mhz_req_text": "—", "mhz_ack_text": "—"})
                return out
            active = bool(s.active and b.state in ("waiting_first", "capturing", "starting", "stopping"))
            end_at = None if active else s.end_at
            ref_now = now
            if end_at is not None:
                ref_now = max(float(end_at), float(s.started_at))
            stats = RC.slow_rate_stats(
                now=ref_now, started_at=s.started_at, first_frame_at=s.first_frame_at,
                last_frame_at=s.last_frame_at, frames=s.frames, mhz_ack=s.mhz_ack,
                mhz_req=s.mhz_req, recent_frames=len(b.rate_times), single=s.single,
                ended_at=end_at)
            out = stats.as_dict()
            out.update({"board_key": b.key, "session_present": True, "session_active": active,
                        "sid": s.sid, "state": b.state, "single": s.single,
                        "mhz_req": s.mhz_req, "mhz_ack": s.mhz_ack,
                        "mhz_req_text": RC.format_mhz(s.mhz_req),
                        "mhz_ack_text": RC.format_mhz(s.mhz_ack),
                        "segment_index": s.segment_index, "segment_kind": s.segment_kind})
            return out

    def _rate_change_public(self, b: BoardRecord) -> Optional[dict]:
        rc = getattr(b, "rate_change", None)
        if not rc:
            return None
        out = {k: _plain_value(rc.get(k)) for k in (
            "phase", "seq", "requested_mhz", "old_sid", "old_mhz_req", "old_mhz_ack",
            "mode", "direction", "target_port", "generation", "boot", "role",
            "cancel_requested", "error_code", "error_key", "error_params", "error_message",
            "new_sid", "new_mhz_req", "new_mhz_ack", "old_stopped", "new_stopped",
            "created_at", "updated_at", "completed_at", "deadline")}
        out["active"] = rc.get("phase") in RC.RATE_CHANGE_ACTIVE_PHASES
        out["requested_text"] = RC.format_mhz(rc.get("requested_mhz", 0))
        out["old_mhz_req_text"] = RC.format_mhz(rc.get("old_mhz_req", 0))
        out["old_mhz_ack_text"] = RC.format_mhz(rc.get("old_mhz_ack", 0))
        out["new_mhz_req_text"] = RC.format_mhz(rc.get("new_mhz_req", 0))
        out["new_mhz_ack_text"] = RC.format_mhz(rc.get("new_mhz_ack", 0))
        key = rc.get("error_key") or ""
        if key:
            try:
                out["error_message"] = _tr(key, **(rc.get("error_params") or {}))
            except Exception:
                try:
                    out["error_message"] = _tr(key)
                except Exception:
                    out["error_message"] = key
        else:
            out["error_message"] = ""
        return out

    def rate_change_status(self, board_key: str, now: Optional[float] = None) -> Optional[dict]:
        "ZH: 换速状态机公开快照（phase/old→new sid/停旧/错误）；不含内部键。 EN: Public rate-change state snapshot (phase/old→new sid/stopped/error); exposes no internal keys."
        with self.lock:
            b = self.boards.get(board_key)
            if b is None:
                return None
            out = self._rate_change_public(b)
            if out is None:
                return None
            if out is not None and out.get("phase") == "pending":
                out["can_confirm"] = True
                out["can_cancel"] = True
            elif out is not None and out.get("phase") in ("stopping", "starting", "transition"):
                out["can_confirm"] = False
                out["can_cancel"] = True
            else:
                out["can_confirm"] = False
                out["can_cancel"] = False
            return out

    def timeline_segments(self, board_key: str) -> list:
        "ZH: 当前连接内该板的时间轴分段（每次成功 START 一段，换速显式另起一段）。 EN: Timeline segments for this board within the current connection (one per successful START; rate change starts a new segment)."
        with self.lock:
            b = self.boards.get(board_key)
            if b is None:
                return []
            return [dict(seg) for seg in b.rate_segments]

    def rate_status(self, board_key: str, mode=None, direction=None,
                    now: Optional[float] = None) -> dict:
        "ZH: 供主窗口刷新使用的综合状态：请求/确认/等待、统计、能力、时间轴分段与换速状态。 EN: Aggregate status for main-window refresh: requested/confirmed/waiting, stats, capability, segments and rate-change state."
        with self.lock:
            now = time.monotonic() if now is None else now
            b = self.boards.get(board_key)
            if b is None:
                cap = RC.evaluate_capability(info=None, board_present=False,
                                             mode=int(mode if mode is not None else P.MODE_P2),
                                             direction=int(direction if direction is not None else P.DIR_FWD),
                                             single=False)
                return {"board_key": board_key, "present": False, "state": "disconnected",
                        "session_present": False, "session_active": False, "sid": None,
                        "single": False, "mhz_req": 0, "mhz_ack": 0,
                        "mhz_req_text": "—", "mhz_ack_text": "—", "waiting_ack": False,
                        "pending_mhz": None, "pending_mhz_text": "—",
                        "segments": [], "rate_change": None, "stats": {}, "capability": cap.as_dict(),
                        "mode": cap.mode, "direction": cap.direction, "role": None, "port_id": "",
                        "source": "", "uid_hex": ""}
            s = b.session
            md = int(mode if mode is not None else (s.mode if s is not None else P.MODE_P2))
            dr = int(direction if direction is not None else (s.direction if s is not None else P.DIR_FWD))
            if dr == 0:
                dr = P.DIR_FWD
            port = self._board_control_port(b)
            cap = self._evaluate_capability_for_port(b, port, md, dr, single=False)
            stats = self.rate_stats(board_key, now=now)
            waiting_ack = bool(b.state == "starting" and (s is None or not s.active))
            pending_mhz = b.pending_start_mhz if waiting_ack else None
            rc_public = self._rate_change_public(b)
            req_mhz = (pending_mhz if pending_mhz is not None else (s.mhz_req if s is not None else 0))
            ack_mhz = s.mhz_ack if (s is not None and not waiting_ack) else 0
            req_text = RC.format_mhz(req_mhz) if (req_mhz or waiting_ack) else "—"
            if s is not None and s.single and not waiting_ack:
                req_text = RC.format_mhz(s.mhz_req) if s.mhz_req else "0"
            ack_text = RC.format_mhz(ack_mhz) if (ack_mhz > 0 or (s is not None and s.single and not waiting_ack)) else "—"
            role = getattr(port, "role", None) if port is not None else None
            return {
                "board_key": b.key, "present": True, "state": b.state,
                "source": b.source, "uid_hex": b.uid_hex, "role": role,
                "port_id": port.id if port is not None else "",
                "mode": md, "direction": dr,
                "session_present": s is not None, "session_active": bool(s is not None and s.active),
                "sid": s.sid if s is not None else None,
                "single": bool(s.single) if s is not None else False,
                "mhz_req": req_mhz, "mhz_ack": ack_mhz,
                "mhz_req_text": req_text, "mhz_ack_text": ack_text,
                "waiting_ack": waiting_ack, "pending_mhz": pending_mhz,
                "pending_mhz_text": RC.format_mhz(pending_mhz) if pending_mhz is not None else "—",
                "segments": [dict(seg) for seg in b.rate_segments],
                "segment_index": s.segment_index if s is not None else None,
                "rate_change": rc_public, "stats": stats, "capability": cap.as_dict(),
            }

    # ---- runtime rate change state machine | ZH: 运行中换速状态机
    def _recording_block_reason(self, b: BoardRecord) -> str:
        if b.recorder is not None:
            return _tr("ui.rate.error.recording")
        guard = self.recording_guard
        if guard is not None:
            try:
                res = guard(b.key, b)
            except TypeError:
                try:
                    res = guard(b.key)
                except Exception:
                    return _tr("ui.rate.error.recording")
            except Exception:
                return _tr("ui.rate.error.recording")
            if res:
                return str(res) if isinstance(res, str) else _tr("ui.rate.error.recording")
        return ""

    def _rate_change_final(self, b: BoardRecord, phase: str, *, error_code: str = "",
                           error_key: str = "", error_params=None, now: Optional[float] = None,
                           old_stopped: Optional[bool] = None, new_stopped: Optional[bool] = None) -> None:
        rc = b.rate_change
        if not rc:
            return
        stamp = time.monotonic() if now is None else now
        rc["phase"] = phase
        rc["error_code"] = str(error_code or "")
        rc["error_key"] = str(error_key or "")
        rc["error_params"] = dict(error_params or {})
        rc["updated_at"] = stamp
        rc["deadline"] = None
        if old_stopped is not None:
            rc["old_stopped"] = bool(old_stopped)
        if new_stopped is not None:
            rc["new_stopped"] = bool(new_stopped)
        if phase in RC.RATE_CHANGE_FINAL_PHASES:
            rc["completed_at"] = stamp
        b.pending_start_mhz = None

    def _rate_change_error_text(self, rc: dict) -> str:
        key = rc.get("error_key") or ""
        if not key:
            return ""
        params = rc.get("error_params") or {}
        try:
            return _tr(key, **params)
        except Exception:
            try:
                return _tr(key)
            except Exception:
                return key

    def _set_rate_change_failed(self, b: BoardRecord, error_code: str, error_key: str,
                                params, now: float, *, old_stopped: Optional[bool] = None,
                                new_stopped: Optional[bool] = None, log: bool = True) -> None:
        rc = b.rate_change
        if not rc or rc.get("phase") in RC.RATE_CHANGE_FINAL_PHASES:
            return
        self._rate_change_final(b, "failed", error_code=error_code, error_key=error_key,
                                error_params=params, now=now, old_stopped=old_stopped,
                                new_stopped=new_stopped)
        if log:
            text = self._rate_change_error_text(rc)
            self._log("WARN", _tr("msg.c3f8933d77a3"),
                      _tr("ui.rate.change.failed_log", _0=self.board_display(b), _1=text))

    def _rate_change_on_session_end(self, b: BoardRecord, reason: str, now: float) -> None:
        rc = b.rate_change
        if not rc:
            return
        phase = rc.get("phase")
        if phase in RC.RATE_CHANGE_FINAL_PHASES or phase == "transition":
            return
        b.pending_start_mhz = None
        if phase == "pending":
            if rc.get("cancel_requested"):
                self._rate_change_final(b, "cancelled", error_code="cancelled",
                                        error_key="ui.rate.error.cancelled", now=now, old_stopped=True)
            else:
                self._rate_change_final(b, "failed", error_code="session_ended",
                                        error_key="ui.rate.error.session_ended", now=now, old_stopped=True)
        elif phase in ("stopping", "starting"):
            if rc.get("cancel_requested"):
                self._rate_change_final(b, "cancelled", error_code="cancelled",
                                        error_key="ui.rate.error.cancelled", now=now, old_stopped=True)
            else:
                self._rate_change_final(b, "failed", error_code="session_ended",
                                        error_key="ui.rate.error.session_ended", now=now, old_stopped=True)

    def _revalidate_start_before_wire(self, b: Optional[BoardRecord], port: PortRuntime, req: Request) -> str:
        "ZH: START 写入线路前的最终复核（同板/端口代次/最新声明/权限）。返回空串表示通过。 EN: Final check before START goes on the wire (same board/port generation/latest declaration/permissions); empty string means pass."
        if b is None:
            return _tr("msg.f0497da8adbe")
        info = getattr(port, "info", None)
        if info is None:
            return _tr("msg.10cbbed0e7e0")
        if port.closed or b.ports.get(port.role) != port.id:
            return _tr("ui.rate.error.precondition")
        if req.guard and not self._guard_ok(port, req.guard):
            return _tr("ui.rate.error.precondition")
        if self.component_resolver is not None:
            self._apply_board_policy(b, info)
        if b.conflict:
            return _tr("msg.b738de16d1cc", _0=b.conflict)
        if b.readonly_reason:
            return _tr("msg.b738de16d1cc", _0=b.readonly_reason)
        if info.bidir is not None and b.source != "sim":
            return _tr("msg.0c08ed3390ce")
        cap = self._evaluate_capability_for_port(b, port, req.mode, req.direction,
                                                single=bool(req.single), apply_policy=False)
        res = RC.validate_rate_request(req.mhz, cap, single=bool(req.single))
        if not res.ok:
            return self._rate_validation_message(res, b=b, port=port)
        return ""

    def _abort_start_before_wire(self, b: Optional[BoardRecord], port: PortRuntime, req: Request,
                                 why: str, now: float) -> None:
        self._log("WARN", _tr("msg.c3f8933d77a3"), why)
        if b is None:
            return
        b.last_error = why
        if req.guard and not self._guard_ok(port, req.guard):
            rc = b.rate_change
            if req.tag == "rate_start" and rc is not None and rc.get("phase") == "starting":
                self._set_rate_change_failed(b, "revalidate", "ui.rate.error.revalidate",
                                             {"detail": why}, now, old_stopped=True, log=False)
            return
        b.pending_start_mhz = None
        rc = b.rate_change
        if req.tag == "rate_start" and rc is not None and rc.get("phase") == "starting":
            self._set_rate_change_failed(b, "revalidate", "ui.rate.error.revalidate",
                                         {"detail": why}, now, old_stopped=True, log=False)
            if b.session is None or not b.session.active:
                if b.state == "starting":
                    b.state = "idle"
                    b.state_changed_at = time.monotonic()
            return
        if b.state == "starting" and (b.session is None or not b.session.active):
            b.state = "idle"
            b.state_changed_at = time.monotonic()

    def request_rate_change(self, board_key: str, mhz):
        "ZH: 换速第 1 步：校验前提并记录待确认请求；不发送任何命令（取消也不会发 STOP）。 EN: Rate-change step 1: validate preconditions and store a pending request; sends no command (cancelling sends no STOP either)."
        with self.lock:
            now = time.monotonic()
            b = self.boards.get(board_key)
            if b is None:
                return False, _tr("msg.f0497da8adbe")
            rc = b.rate_change
            if rc is not None and rc.get("phase") in ("stopping", "starting", "transition"):
                return False, _tr("ui.rate.error.change_busy")
            guard_msg = self._recording_block_reason(b)
            if guard_msg:
                return False, guard_msg
            s = b.session
            if s is not None and s.single:
                return False, _tr("ui.rate.error.single_no_change")
            if s is None or not s.active:
                return False, _tr("ui.rate.error.no_active")
            if b.state not in ("capturing", "waiting_first"):
                return False, _tr("ui.rate.error.not_capturing")
            port = self.ports.get(s.owner_port)
            if (port is None or port.closed or s.owner_generation != port.generation
                    or b.ports.get(port.role) != port.id):
                return False, _tr("ui.rate.error.precondition")
            if isinstance(mhz, bool) or not isinstance(mhz, int):
                return False, _tr("ui.rate.error.not_int")
            if self.component_resolver is not None:
                self._apply_board_policy(b, port.info)
            cap = self._evaluate_capability_for_port(b, port, s.mode, s.direction,
                                                    single=False, apply_policy=False)
            res = RC.validate_rate_request(mhz, cap, single=False)
            if not res.ok:
                return False, self._rate_validation_message(res, b=b, port=port)
            self._rate_change_seq += 1
            b.rate_change = {
                "phase": "pending", "seq": self._rate_change_seq,
                "requested_mhz": int(mhz), "old_sid": s.sid,
                "old_mhz_req": s.mhz_req, "old_mhz_ack": s.mhz_ack,
                "mode": s.mode, "direction": s.direction,
                "target_port": port.id, "generation": port.generation,
                "boot": b.boot, "role": port.role,
                "info_serial": int(b.info_serial or 0),
                "cancel_requested": False, "error_code": "", "error_key": "", "error_params": {},
                "new_sid": None, "new_mhz_req": 0, "new_mhz_ack": 0,
                "old_stopped": False, "new_stopped": False,
                "created_at": now, "updated_at": now, "completed_at": None,
                "deadline": None, "prev_state": b.state,
            }
            self._log("INFO", _tr("msg.c3f8933d77a3"),
                      _tr("ui.rate.change.requested_log", _0=self.board_display(b),
                          _1=RC.format_mhz(s.mhz_ack), _2=RC.format_mhz(mhz)))
            return True, ""

    def confirm_rate_change(self, board_key: str):
        "ZH: 换速第 2 步：复核成功后发送 STOP（仅当前板旧 sid）；STOP 成功 ACK 后才复核并发送新 START。 EN: Rate-change step 2: after revalidation send STOP (only the current board's old sid); only after STOP ACK revalidate and send the new START."
        with self.lock:
            now = time.monotonic()
            b = self.boards.get(board_key)
            if b is None:
                return False, _tr("msg.f0497da8adbe")
            rc = b.rate_change
            if rc is None or rc.get("phase") != "pending":
                return False, _tr("ui.rate.error.no_pending")
            s = b.session
            if (s is None or not s.active or s.sid != rc.get("old_sid")
                    or s.owner_port != rc.get("target_port")):
                self._set_rate_change_failed(b, "session_stopped", "ui.rate.error.session_stopped",
                                             {}, now, old_stopped=True)
                return False, _tr("ui.rate.error.session_stopped")
            if b.state not in ("capturing", "waiting_first"):
                self._set_rate_change_failed(b, "precondition", "ui.rate.error.precondition",
                                             {}, now)
                return False, _tr("ui.rate.error.precondition")
            guard_msg = self._recording_block_reason(b)
            if guard_msg:
                self._set_rate_change_failed(b, "recording", "ui.rate.error.recording", {}, now)
                return False, guard_msg
            port = self.ports.get(rc.get("target_port"))
            if (port is None or port.closed or b.ports.get(port.role) != port.id
                    or port.generation != rc.get("generation") or b.boot != rc.get("boot")
                    or s.owner_generation != port.generation):
                self._set_rate_change_failed(b, "precondition", "ui.rate.error.precondition",
                                             {}, now)
                return False, _tr("ui.rate.error.precondition")
            if self.component_resolver is not None:
                self._apply_board_policy(b, port.info)
            cap = self._evaluate_capability_for_port(b, port, rc["mode"], rc["direction"],
                                                    single=False, apply_policy=False)
            res = RC.validate_rate_request(rc["requested_mhz"], cap, single=False)
            if not res.ok:
                msg = self._rate_validation_message(res, b=b, port=port)
                self._set_rate_change_failed(b, res.code, "ui.rate.error.revalidate",
                                             {"detail": msg}, now)
                return False, msg
            rc["prev_state"] = b.state
            rc["phase"] = "stopping"
            rc["cancel_requested"] = False
            rc["updated_at"] = now
            rc["deadline"] = now + float(self._RATE_CHANGE_TIMEOUT)
            b.state = "stopping"
            b.state_changed_at = time.monotonic()
            b.last_error = ""
            if port.pending is not None and port.pending.req.tag == "temp":
                port.pending = None
            req = Request(kind=P.STOP, sid=s.sid, timeout=0.3, retries=2, priority=0,
                          tag="stop_rate",
                          guard=(b.key, port.generation, b.boot, port.role))
            if not self._enqueue(port, req):
                b.state = rc.get("prev_state", "capturing")
                self._set_rate_change_failed(b, "precondition", "ui.rate.error.precondition",
                                             {}, now)
                return False, _tr("ui.rate.error.precondition")
            self._log("INFO", _tr("msg.c3f8933d77a3"),
                      _tr("ui.rate.change.confirmed_log", _0=self.board_display(b),
                          _1=s.sid, _2=RC.format_mhz(rc["requested_mhz"])))
            return True, ""

    def cancel_rate_change(self, board_key: str):
        "ZH: 取消待确认或等待中的换速；确认前绝不发送 STOP。STOP 已在途时标记不再启动新会话；已发出 START 时立即停止新会话。 EN: Cancel a pending/waiting rate change; never sends STOP before confirmation. When STOP is in flight it only suppresses the new session; when START was already sent it stops the new session."
        with self.lock:
            now = time.monotonic()
            b = self.boards.get(board_key)
            if b is None:
                return False, _tr("msg.f0497da8adbe")
            rc = b.rate_change
            if rc is None or rc.get("phase") in RC.RATE_CHANGE_FINAL_PHASES:
                return True, ""
            phase = rc.get("phase")
            if phase == "pending":
                self._rate_change_final(b, "cancelled", error_code="cancelled",
                                        error_key="ui.rate.error.cancelled", now=now)
                self._log("INFO", _tr("msg.c3f8933d77a3"),
                          _tr("ui.rate.change.cancelled_log", _0=self.board_display(b)))
                return True, ""
            port = self.ports.get(rc.get("target_port"))
            if phase == "stopping":
                rc["cancel_requested"] = True
                rc["updated_at"] = now
                if port is not None and port.pending is not None and port.pending.req.tag == "stop_rate":
                    self._log("INFO", _tr("msg.c3f8933d77a3"),
                              _tr("ui.rate.change.cancel_inflight_log", _0=self.board_display(b)))
                    return True, _tr("ui.rate.change.cancel_inflight")
                if port is not None:
                    for req in list(port.queue):
                        if req.tag == "stop_rate":
                            port.queue.remove(req)
                prev = rc.get("prev_state") or "capturing"
                s = b.session
                if s is not None and s.active:
                    b.state = prev if prev in ("capturing", "waiting_first") else "capturing"
                    b.state_changed_at = time.monotonic()
                    b.last_error = ""
                self._rate_change_final(b, "cancelled", error_code="cancelled",
                                        error_key="ui.rate.error.cancelled", now=now)
                self._log("INFO", _tr("msg.c3f8933d77a3"),
                          _tr("ui.rate.change.cancelled_log", _0=self.board_display(b)))
                return True, ""
            if phase in ("starting", "transition"):
                rc["cancel_requested"] = True
                rc["updated_at"] = now
                if port is not None and port.pending is not None and port.pending.req.tag == "rate_start":
                    self._log("INFO", _tr("msg.c3f8933d77a3"),
                              _tr("ui.rate.change.cancel_inflight_log", _0=self.board_display(b)))
                    return True, _tr("ui.rate.change.cancel_inflight")
                if port is not None:
                    for req in list(port.queue):
                        if req.tag == "rate_start":
                            port.queue.remove(req)
                if b.session is None or not b.session.active:
                    if b.state in ("starting", "stopping"):
                        b.state = "idle"
                        b.state_changed_at = time.monotonic()
                self._rate_change_final(b, "cancelled", error_code="cancelled",
                                        error_key="ui.rate.error.cancelled", now=now,
                                        old_stopped=True)
                self._log("INFO", _tr("msg.c3f8933d77a3"),
                          _tr("ui.rate.change.cancelled_log", _0=self.board_display(b)))
                return True, ""
            return True, ""

    def _after_rate_stop_ack(self, b: BoardRecord, rc: dict, port: PortRuntime, now: float) -> None:
        "ZH: STOP 成功 ACK 后：如未取消则复核同一板/端口代次/最新 INFO，再发新 START；失败时保持已停止状态且绝不启动。 EN: After STOP ACK: if not cancelled, revalidate the same board/port generation/latest INFO and send the new START; on failure stay stopped and never start."
        if rc is None or b.rate_change is not rc or rc.get("phase") != "transition":
            return
        if rc.get("cancel_requested"):
            self._rate_change_final(b, "cancelled", error_code="cancelled",
                                    error_key="ui.rate.error.cancelled", now=now, old_stopped=True)
            self._log("INFO", _tr("msg.c3f8933d77a3"),
                      _tr("ui.rate.change.cancelled_log", _0=self.board_display(b)))
            return
        info = getattr(port, "info", None)
        valid = (self.boards.get(b.key) is b and self.ports.get(port.id) is port
                 and not port.closed and b.ports.get(port.role) == port.id
                 and port.generation == rc.get("generation") and b.boot == rc.get("boot")
                 and info is not None and info.boot == rc.get("boot") and port.role == rc.get("role"))
        if not valid:
            msg = _tr("ui.rate.error.revalidate")
            b.last_error = msg
            self._set_rate_change_failed(b, "revalidate", "ui.rate.error.revalidate",
                                         {"detail": msg}, now, old_stopped=True)
            return
        if info.bidir is not None and b.source != "sim":
            msg = _tr("msg.0c08ed3390ce")
            b.last_error = msg
            self._set_rate_change_failed(b, "revalidate", "ui.rate.error.revalidate",
                                         {"detail": msg}, now, old_stopped=True)
            return
        if self.component_resolver is not None:
            self._apply_board_policy(b, info)
        cap = self._evaluate_capability_for_port(b, port, rc["mode"], rc["direction"],
                                                single=False, apply_policy=False)
        res = RC.validate_rate_request(rc["requested_mhz"], cap, single=False)
        if not res.ok:
            msg = self._rate_validation_message(res, b=b, port=port)
            b.last_error = msg
            self._set_rate_change_failed(b, res.code, "ui.rate.error.revalidate",
                                         {"detail": msg}, now, old_stopped=True)
            return
        mhz = int(rc["requested_mhz"])
        mode = int(rc["mode"])
        direction = int(rc["direction"])
        if info.bidir is None:
            payload = P.START_STRUCT.pack(info.boot, mode, 0, info.fmt, mhz)
            kind = P.START
        else:
            bi = info.bidir
            payload = P.START_DIR_STRUCT.pack(info.boot, mode, 0, info.fmt, mhz,
                                              info.map_id, bi.profile_id, bi.profile_rev, direction)
            kind = P.START_DIR
        req = Request(kind=kind, payload=payload, timeout=0.3, retries=2, priority=1,
                      tag="rate_start", mode=mode, single=False, mhz=mhz, direction=direction,
                      guard=(b.key, port.generation, info.boot, port.role))
        if not self._enqueue(port, req):
            msg = _tr("ui.rate.error.revalidate")
            b.last_error = msg
            self._set_rate_change_failed(b, "enqueue", "ui.rate.error.revalidate",
                                         {"detail": msg}, now, old_stopped=True)
            return
        rc["phase"] = "starting"
        rc["deadline"] = now + float(self._RATE_CHANGE_TIMEOUT)
        rc["start_at"] = now
        rc["updated_at"] = now
        rc["cancel_requested"] = False
        rc["old_stopped"] = True
        b.state = "starting"
        b.state_changed_at = time.monotonic()
        b.last_error = ""
        b.pending_start_mhz = mhz
        self._log("INFO", _tr("msg.c3f8933d77a3"),
                  _tr("ui.rate.change.started_log", _0=self.board_display(b),
                      _1=RC.format_mhz(rc.get("old_mhz_ack", 0)), _2=RC.format_mhz(mhz)))

    def _rate_change_watchdog_timeout(self, b: BoardRecord, now: float) -> None:
        "ZH: 换速兜底超时：清除相关在途/排队请求，不发送任何新命令；停旧超时保留 stop_unconfirmed，起新超时保持 stopped/idle。 EN: Rate-change fallback timeout: clears related in-flight/queued requests and sends nothing new; stop timeout keeps stop_unconfirmed, start timeout stays stopped/idle."
        rc = b.rate_change
        if not rc or rc.get("phase") not in ("stopping", "starting"):
            return
        phase = rc.get("phase")
        target = self.ports.get(rc.get("target_port"))
        if target is not None:
            if target.pending is not None and target.pending.req.tag in ("stop_rate", "rate_start"):
                target.pending = None
            target.queue[:] = [r for r in target.queue if r.tag not in ("stop_rate", "rate_start")]
        if phase == "stopping":
            s = b.session
            old_active = bool(s is not None and s.active)
            if old_active:
                if b.state == "stopping":
                    b.state = "stop_unconfirmed"
                    b.state_changed_at = time.monotonic()
            elif b.state == "stopping" and (s is None or not s.active):
                b.state = "idle"
                b.state_changed_at = time.monotonic()
            b.last_error = _tr("ui.rate.error.stop_timeout")
            self._set_rate_change_failed(b, "stop_timeout", "ui.rate.error.stop_timeout",
                                         {}, now, old_stopped=not old_active)
        else:
            s = b.session
            old_active = bool(s is not None and s.active)
            if not old_active and b.state == "starting":
                b.state = "idle"
                b.state_changed_at = time.monotonic()
            b.last_error = _tr("ui.rate.error.start_timeout")
            self._set_rate_change_failed(b, "start_timeout", "ui.rate.error.start_timeout",
                                         {}, now, old_stopped=bool(rc.get("old_stopped", True)))

    # ------------------------------------------------------------------ wiring / profile configuration resolution (repair P0)
    @staticmethod
    def _snapshot_to_json(snap):
        "ZH: 将配置快照转为 JSON 安全深拷贝（防后续修改影响已生效会话）。 EN: JSON-safe deep copy of a config snapshot so later edits cannot affect an effective session."
        if not isinstance(snap, dict):
            return None
        try:
            return json.loads(json.dumps(copy.deepcopy(snap), ensure_ascii=False, default=str))
        except Exception:
            try:
                return copy.deepcopy(snap)
            except Exception:
                return None

    @staticmethod
    def _mapping_sensor_size(mapping):
        if isinstance(mapping, dict):
            r, c = mapping.get("sensor_rows"), mapping.get("sensor_cols")
            if r and c:
                try:
                    return int(r), int(c)
                except Exception:
                    return None
        return None

    @staticmethod
    def _profile_sensor_size(profile):
        if not isinstance(profile, dict) or not profile:
            return None
        prof = profile.get("profile") if isinstance(profile.get("profile"), dict) else {}
        for src in (prof, profile):
            for rk, ck in (("rows", "cols"), ("sensor_rows", "sensor_cols")):
                r, c = src.get(rk), src.get(ck)
                if r and c:
                    try:
                        return int(r), int(c)
                    except Exception:
                        pass
        m = Engine._profile_mapping(profile)
        return Engine._mapping_sensor_size(m) if m is not None else None

    @staticmethod
    def _profile_mapping(profile):
        "ZH: 从冻结档案快照提取接线映射（wiring.snapshot 优先，其次 geometry）；默认逻辑恒等返回 None。 EN: Extract the wiring mapping from a frozen profile snapshot (wiring.snapshot first, then geometry); default logical identity returns None."
        if not isinstance(profile, dict) or not profile:
            return None
        def _is_map(v):
            return isinstance(v, dict) and bool(v) and (v.get("row_to_sensor") is not None or v.get("sensor_row_to_board") is not None or v.get("row_to_sensor_1based") is not None or v.get("row_to_sensor0") is not None)
        wiring = profile.get("wiring")
        if isinstance(wiring, dict):
            snap = wiring.get("snapshot")
            if _is_map(snap):
                return copy.deepcopy(snap)
            geom = wiring.get("geometry")
            if _is_map(geom):
                return copy.deepcopy(geom)
        geom = profile.get("geometry")
        if _is_map(geom):
            return copy.deepcopy(geom)
        return None

    def _validate_mapping_snapshot(self, info, mapping, expected_sensor=None):
        "ZH: 用几何校验器核对板端尺寸、样片尺寸与实际通道表；失败返回明确原因。 EN: Validate board size, sensor size and actual channel table via the geometry validator; failures return an explicit reason."
        try:
            from . import array_geometry as AG
            geo = AG.geometry_for_board(info, mapping, expected_sensor=expected_sensor)
            return True, "", (int(geo.sensor_rows), int(geo.sensor_cols))
        except Exception as exc:
            return False, str(exc), None

    def _resolve_start_wiring(self, b, info):
        """ZH: 统一“本次 START 生效映射”的唯一来源：编辑应用覆盖 > 活动档案接线 > 身份待生效标记 > 旧格式 active。
        返回 (ok, snapshot|None, error, meta)。身份映射用 None 表示，START 时会真正替换旧会话的 wiring_active，避免旧映射残留。"""
        profile = getattr(b, "sensor_profile_snapshot", None)
        profile = profile if isinstance(profile, dict) and profile else None
        applied = None
        a_obj = getattr(b, "wiring_map_applied", None)
        if a_obj is not None and hasattr(a_obj, "snapshot"):
            try:
                applied = a_obj.snapshot()
            except Exception:
                applied = None
        if applied is None:
            a_snap = getattr(b, "wiring_applied_snapshot", None)
            if isinstance(a_snap, dict) and a_snap:
                applied = copy.deepcopy(a_snap)
        pending = getattr(b, "wiring_pending", None)
        active = getattr(b, "wiring_active", None)
        profile_size = self._profile_sensor_size(profile) if profile is not None else None
        profile_map = self._profile_mapping(profile) if profile is not None else None
        if profile is not None and profile_size is not None:
            if profile_map is not None:
                ms = self._mapping_sensor_size(profile_map)
                if ms is not None and tuple(ms) != tuple(profile_size):
                    return False, None, _tr("ui.wiring.error.start_sensor_mismatch", _0=profile_size[0], _1=profile_size[1], _2=ms[0], _3=ms[1]), {}
            elif info is not None and tuple(profile_size) != (int(info.rows), int(info.cols)):
                return False, None, _tr("ui.wiring.error.start_profile_missing_mapping", _0=profile_size[0], _1=profile_size[1]), {}
        if applied is not None:
            ms = self._mapping_sensor_size(applied)
            if profile_size is not None and ms is not None and tuple(ms) != tuple(profile_size):
                return False, None, _tr("ui.wiring.error.start_sensor_mismatch", _0=profile_size[0], _1=profile_size[1], _2=ms[0], _3=ms[1]), {}
            ok, err, got = self._validate_mapping_snapshot(info, applied, expected_sensor=(profile_size or ms))
            if not ok:
                return False, None, _tr("ui.wiring.error.start_invalid", _0=err), {}
            return True, self._snapshot_to_json(applied), "", {"source": "applied", "profile": profile is not None,
                                                              "profile_size": profile_size, "mapping_size": got}
        if profile is not None:
            if profile_map is not None:
                ok, err, got = self._validate_mapping_snapshot(info, profile_map, expected_sensor=profile_size)
                if not ok:
                    return False, None, _tr("ui.wiring.error.start_invalid", _0=err), {}
                return True, self._snapshot_to_json(profile_map), "", {"source": "profile", "profile": True,
                                                                      "profile_size": profile_size, "mapping_size": got}
            ok, err, got = self._validate_mapping_snapshot(info, None, expected_sensor=profile_size)
            if not ok:
                return False, None, _tr("ui.wiring.error.start_invalid", _0=err), {}
            return True, None, "", {"source": "profile", "profile": True, "profile_size": profile_size, "mapping_size": got}
        is_identity_pending = (isinstance(pending, dict) and pending and str(pending.get("kind") or "") == "identity"
                               and str(pending.get("schema") or "") == "arrayreader.wiring.pending/1")
        if is_identity_pending:
            return True, None, "", {"source": "identity_pending", "profile": False}
        if isinstance(pending, dict) and pending:
            ms = self._mapping_sensor_size(pending)
            ok, err, got = self._validate_mapping_snapshot(info, pending, expected_sensor=ms)
            if not ok:
                return False, None, _tr("ui.wiring.error.start_invalid", _0=err), {}
            return True, self._snapshot_to_json(pending), "", {"source": "pending", "profile": False, "mapping_size": got}
        if isinstance(active, dict) and active:
            ms = self._mapping_sensor_size(active)
            ok, err, got = self._validate_mapping_snapshot(info, active, expected_sensor=ms)
            if not ok:
                return False, None, _tr("ui.wiring.error.start_invalid", _0=err), {}
            return True, self._snapshot_to_json(active), "", {"source": "legacy_active", "profile": False, "mapping_size": got}
        return True, None, "", {"source": "identity", "profile": False}

    def _sync_profile_snapshot_mapping(self, b, resolved_snapshot):
        "ZH: 当编辑应用映射覆盖活动档案并在本次 START 生效时，把档案快照的 wiring/geometry 同步为同一映射，保证录制/CSV/回放元数据一致。 EN: When an editor-applied mapping overrides the active profile and takes effect at START, sync the profile snapshot wiring/geometry to the same mapping so recording/CSV/replay metadata stays consistent."
        profile = getattr(b, "sensor_profile_snapshot", None)
        if not isinstance(profile, dict) or not profile:
            return
        snap = copy.deepcopy(profile)
        old_ref = snap.get("wiring") if isinstance(snap.get("wiring"), dict) else {}
        ref = copy.deepcopy(old_ref)
        resolved = copy.deepcopy(resolved_snapshot) if isinstance(resolved_snapshot, dict) and resolved_snapshot else None
        ref["snapshot"] = resolved
        ref["geometry"] = resolved or {}
        if resolved is not None:
            ref["source"] = "manual"
            ref["confirmed"] = True
            if resolved.get("mapping_id"):
                ref["preset_id"] = str(resolved.get("mapping_id") or "")
            if resolved.get("mapping_version"):
                ref["preset_version"] = resolved.get("mapping_version")
            if resolved.get("name"):
                ref["name"] = str(resolved.get("name") or "")
        else:
            ref["source"] = "default"
            ref["confirmed"] = True
            ref.pop("preset_id", None)
            ref.pop("preset_version", None)
        ref.setdefault("coordinate_system", "sensor")
        snap["wiring"] = ref
        snap["geometry"] = resolved or {}
        b.sensor_profile_snapshot = snap
        b.sensor_wiring = copy.deepcopy(ref)
        b.sensor_geometry = resolved or {}
        b.wiring_geometry = resolved or {}

    def _validate_recording_config(self, b):
        "ZH: 录制前核对活动会话冻结映射与活动档案/板端一致；不一致返回明确错误而不是静默写入错误元数据。 EN: Before recording, verify the active session mapping matches the active profile/board; mismatches return an explicit error instead of silently writing wrong metadata."
        info = getattr(b, "info", None)
        if info is None:
            return False, _tr("ui.wiring.error.record_config_mismatch", _0="board info missing")
        active = b.wiring_active if isinstance(getattr(b, "wiring_active", None), dict) and b.wiring_active else None
        profile = getattr(b, "sensor_profile_snapshot", None)
        if isinstance(profile, dict) and profile:
            ps = self._profile_sensor_size(profile)
            if ps is not None:
                ms = self._mapping_sensor_size(active) if active is not None else (int(info.rows), int(info.cols))
                if tuple(ms or (int(info.rows), int(info.cols))) != tuple(ps):
                    return False, _tr("ui.wiring.error.record_config_mismatch",
                                      _0=_tr("ui.wiring.error.start_sensor_mismatch", _0=ps[0], _1=ps[1], _2=(ms or (info.rows, info.cols))[0], _3=(ms or (info.rows, info.cols))[1]))
                ok, err, _got = self._validate_mapping_snapshot(info, active, expected_sensor=ps)
                if not ok:
                    return False, _tr("ui.wiring.error.record_config_mismatch", _0=err)
                pm = self._profile_mapping(profile)
                try:
                    from . import array_geometry as AG
                    g_active = AG.geometry_for_board(info, active, expected_sensor=ps)
                    g_profile = AG.geometry_for_board(info, pm, expected_sensor=ps)
                    if getattr(g_active, "fingerprint", None) != getattr(g_profile, "fingerprint", None):
                        return False, _tr("ui.wiring.error.record_config_mismatch", _0=_tr("ui.wiring.error.start_invalid", _0="session mapping differs from active profile"))
                except Exception as exc:
                    return False, _tr("ui.wiring.error.record_config_mismatch", _0=str(exc))
                return True, ""
        # 快速路径：无档案且当前会话冻结的是与板端一致的恒等映射快照（典型无样片/仅电阻的 12×12）时，
        # 只核对尺寸/恒等表/无轴换/无未接即可；避免每次开录重建几何，缩小“零帧开录”的竞争窗口。
        # Fast path: without a profile and with a session-frozen identity snapshot matching the board, verifying
        # size/identity tables/no swap/no unused is sufficient; avoids rebuilding geometry on every record start.
        if active is not None:
            try:
                ar = int(active.get("sensor_rows") or 0) or int(info.rows)
                ac = int(active.get("sensor_cols") or 0) or int(info.cols)
                rows_ok = list(active.get("row_to_sensor") or []) == list(range(1, int(info.rows) + 1))
                cols_ok = list(active.get("col_to_sensor") or []) == list(range(1, int(info.cols) + 1))
                if ((ar, ac) == (int(info.rows), int(info.cols)) and rows_ok and cols_ok
                        and not bool(active.get("axis_swap"))
                        and not active.get("unused_board_rows") and not active.get("unused_board_cols")):
                    return True, ""
            except Exception:
                pass
        ms = self._mapping_sensor_size(active) if active is not None else None
        ok, err, _got = self._validate_mapping_snapshot(info, active, expected_sensor=ms)
        if not ok:
            return False, _tr("ui.wiring.error.record_config_mismatch", _0=err)
        return True, ""

    def start_capture(self, board_key: str, mode: int = 2, single: bool = False,
                      mhz: int = 500000, direction: int = 0):
        "ZH: 预验证并发送 START（或 START_DIR 仅适用于模拟双向板）；连续速率按共享能力模型校验，零上限禁止连续，单次忽略速率并传 0。\n\nEN: Pre-validate and send START (or START_DIR only for simulated bidirectional boards); continuous rates use the shared capability model, zero limits forbid continuous, and single ignores the rate and sends 0."
        with self.lock:
            b = self.boards.get(board_key)
            if b is None:
                return False, _tr("msg.f0497da8adbe")
            if b.state in ("starting", "waiting_first", "capturing", "stopping", "stop_unconfirmed"):
                return False, _tr("msg.2d24265c8b0a")
            rc_active = b.rate_change
            if rc_active is not None and rc_active.get("phase") in RC.RATE_CHANGE_ACTIVE_PHASES:
                return False, _tr("ui.rate.error.change_busy")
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
                if not info.cap_single:
                    return False, _tr("msg.096ab8f0ad8c")
                cap = self._evaluate_capability_for_port(b, port, mode, direction,
                                                        single=True, apply_policy=False)
                res = RC.validate_rate_request(0, cap, single=True)
                if not res.ok:
                    return False, self._rate_validation_message(res, b=b, port=port)
                mhz = 0
            else:
                if not info.cap_continuous:
                    return False, _tr("msg.18bafbc22233")
                if isinstance(mhz, bool) or not isinstance(mhz, int):
                    return False, _tr("ui.rate.error.not_int")
                if mhz <= 0:
                    return False, _tr("msg.3387ac47a4bb")
                cap = self._evaluate_capability_for_port(b, port, mode, direction,
                                                        single=False, apply_policy=False)
                res = RC.validate_rate_request(mhz, cap, single=False)
                if not res.ok:
                    return False, self._rate_validation_message(res, b=b, port=port)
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
            # ZH: 修复 P0：每次 START 按统一来源解析“本次生效映射”，并在失败时阻止 START；身份映射会显式清空旧的 wiring_active（不再让上一会话/上一片的映射残留）。
            # EN: P0 repair: every START resolves the effective mapping from one source and blocks START on failure; an identity mapping explicitly clears old wiring_active so no previous session/profile mapping can leak.
            try:
                _wok, _wsnap, _werr, _wmeta = self._resolve_start_wiring(b, info)
            except Exception as _wexc:
                _wok, _wsnap, _werr, _wmeta = False, None, _tr("ui.wiring.error.start_invalid", _0=str(_wexc)), {}
            if not _wok:
                self._log("WARN", _tr("ui.wiring.title"), _werr)
                return False, _werr
            try:
                if _wmeta.get("source") == "applied" and _wmeta.get("profile"):
                    self._sync_profile_snapshot_mapping(b, _wsnap)
                _active_snap = _wsnap
                if _active_snap is None:
                    # ZH: 恒等映射在会话开始时也冻结成显式 12×12/板端快照，manifest.wiring 与 CSV 元数据不再缺失或沿用旧片映射。
                    # EN: Identity mapping is frozen as an explicit board-size snapshot at session start so manifest.wiring/CSV metadata never stay absent or inherit the old profile mapping.
                    try:
                        from . import array_geometry as AG
                        _exp = _wmeta.get("profile_size") or _wmeta.get("mapping_size")
                        _geo = AG.geometry_for_board(info, None, expected_sensor=_exp)
                        _active_snap = self._snapshot_to_json(_geo.to_snapshot())
                    except Exception:
                        _active_snap = None
                b.wiring_active = copy.deepcopy(_active_snap) if _active_snap is not None else None
                # ZH: 只有“编辑应用覆盖”才把快照记为 wiring_applied_snapshot；档案/恒等/待生效会话的冻结快照只属于 wiring_active，
                # 不能再被下一次 START 误当成编辑应用覆盖（否则 SIM32 等板会沿用旧会话里简化的 board 事实）。
                # EN: Only an editor-applied override records wiring_applied_snapshot; profile/identity/pending session snapshots live
                # only in wiring_active and must not be mistaken for an editor override on the next START (which made SIM32 etc.
                # reuse the simplified board facts from an old session snapshot).
                if _wmeta.get("source") == "applied":
                    b.wiring_applied_snapshot = copy.deepcopy(b.wiring_active) if b.wiring_active is not None else None
                elif not getattr(b, "wiring_map_applied", None):
                    b.wiring_applied_snapshot = None
                b.wiring_pending = None
            except Exception as _wexc2:
                return False, _tr("ui.wiring.error.start_invalid", _0=str(_wexc2))
            req.guard = (b.key, port.generation, info.boot, port.role)
            if not self._enqueue(port, req):
                return False, _tr("msg.ae41392f2525")
            b.state = "starting"
            b.state_changed_at = time.monotonic()
            b.last_error = ""
            b.pending_start_mhz = 0 if single else int(mhz)
            if b.rate_change is not None and b.rate_change.get("phase") in RC.RATE_CHANGE_FINAL_PHASES:
                b.rate_change = None
            self._log("INFO", _tr("msg.c3f8933d77a3"), _tr("msg.6af850b0fce2", _0=self.board_display(b), _1=mode, _2=_tr("msg.6fe4ab9915ff") if single else RC.format_mhz(mhz) + ' Hz', _3=direction))
            return True, ""

    def stop_capture(self, board_key: str):
        with self.lock:
            b = self.boards.get(board_key)
            if b is None:
                return False, _tr("msg.f0497da8adbe")
            # ZH: 手动停止与换速交互：待确认直接取消；停止中/起新中标记取消，后续不再启动新会话，不重复发 STOP。
            # EN: Manual stop vs rate change: pending is cancelled outright; stopping/starting is marked cancelled so no new session starts and no duplicate STOP is sent.
            rc = b.rate_change
            if rc is not None:
                ph = rc.get("phase")
                if ph == "pending":
                    self._rate_change_final(b, "cancelled", error_code="cancelled",
                                            error_key="ui.rate.error.cancelled", now=time.monotonic())
                elif ph in ("stopping", "starting", "transition"):
                    rc["cancel_requested"] = True
                    rc["updated_at"] = time.monotonic()
            # START was sent but its ACK has not arrived yet: remember a cancel intent. | ZH: START 已发送，但 ACK 尚未到达：记住取消意图。
            if b.state == "starting" and (b.session is None or not b.session.active):
                for pid in list(b.ports.values()):
                    port = self.ports.get(pid)
                    if port is None:
                        continue
                    if port.pending is not None and port.pending.req.tag in ("start", "rate_start"):
                        b.start_cancel = True
                        b.state_changed_at = time.monotonic()
                        self._log("INFO", _tr("msg.c3f8933d77a3"), _tr("msg.9ba811c07f85", _0=self.board_display(b)))
                        return True, _tr("msg.765eb47c221b")
                    for req in list(port.queue):
                        if req.tag in ("start", "rate_start"):
                            port.queue.remove(req)
                            b.state = "idle"
                            b.start_cancel = False
                            rc = b.rate_change
                            if rc is not None and rc.get("phase") in ("starting", "transition"):
                                self._rate_change_final(b, "cancelled", error_code="cancelled",
                                                        error_key="ui.rate.error.cancelled",
                                                        now=time.monotonic(), old_stopped=True)
                            self._log("INFO", _tr("msg.c3f8933d77a3"), _tr("msg.1620d1e91c43", _0=self.board_display(b)))
                            return True, _tr("msg.8e73f7c89c6d")
                b.state = "idle"
                b.start_cancel = False
                rc = b.rate_change
                if rc is not None and rc.get("phase") in ("starting", "transition"):
                    self._rate_change_final(b, "cancelled", error_code="cancelled",
                                            error_key="ui.rate.error.cancelled",
                                            now=time.monotonic(), old_stopped=True)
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
        wiring = getattr(b, "wiring_active", None)
        if wiring is not None:
            try:
                wiring = json.loads(json.dumps(copy.deepcopy(wiring), ensure_ascii=False, default=str))
            except Exception:
                try:
                    wiring = copy.deepcopy(wiring)
                except Exception:
                    wiring = None
        else:
            wiring = None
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
                        # ZH: 精确回显字符串与分段信息；mhz_req/mhz_ack 整数字段保持不变。
                        # EN: Exact display strings and segment info; integer mhz_req/mhz_ack fields stay unchanged.
                        "mhz_req_hz": RC.format_mhz(s.mhz_req),
                        "mhz_ack_hz": RC.format_mhz(s.mhz_ack),
                        "segment_index": s.segment_index, "segment_kind": s.segment_kind,
                        "previous_sid": s.previous_sid,
                        "direction": "FWD" if s.direction in (0, 1) else "REV",
                        "direction_code": s.direction, "owner_port": s.owner_port,
                        "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(s.started_wall)),
                        "profile_id": info_main.bidir.profile_id if info_main and info_main.bidir else None,
                        "profile_rev": info_main.bidir.profile_rev if info_main and info_main.bidir else None,
                        "protocol_minor": info_main.minor if info_main else None},
            "info_by_role": {str(r): info_to_dict(i) for r, i in b.infos.items()},
            # A snapshot (points, units, method, version, direction) frozen at record start. | ZH: 在记录开始时冻结的快照（点、单位、方法、版本、方向）。
            "calibration": _clone_snapshot(self.calibrations.get(b.key)),
            # ZH: 任务10B：冻结开始时生效的接线映射快照（JSON 安全深拷贝）；后续修改不影响已开始录制。
            # EN: Task 10B: freeze the wiring mapping active at recording start (JSON-safe deep copy); later edits never affect an in-progress recording.
            "wiring": wiring,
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
        # ZH: 12/13：录制开始时冻结传感器档案/路径/补偿/曲线与几何上下文（供回放、CSV 元数据与换片后复现）。
        # EN: 12/13: freeze sensor profile/path/compensation/curve and geometry context at recording start (for replay, CSV metadata and reproducing after a sensor swap).
        try:
            sc_provider = getattr(self, "sensor_context_provider", None)
            if callable(sc_provider):
                sc = sc_provider(b)
                if isinstance(sc, dict) and sc:
                    ctx["sensor_context"] = sc
                    sp = sc.get("sensor_profile")
                    if isinstance(sp, dict) and sp:
                        ctx["sensor_profile"] = json.loads(json.dumps(sp, ensure_ascii=False, default=str))
        except Exception:
            pass
        return ctx

    def set_calibration(self, board_key: str, snapshot: dict | None):
        "ZH: 将校准快照绑定/取消绑定到一块板（通过 board_key）。\n\n        快照必须包含sensor_id、版本、单位、方法、方向\n        和曲线点； UI显示和录制都读取此绑定。\n\nEN: Bind/unbind a calibration snapshot to one board (by board_key).\n\n        The snapshot must contain sensor_id, version, units, method, direction\n        and the curve points; UI display and recording both read this binding."
        with self.lock:
            if snapshot is None:
                self.calibrations.pop(board_key, None)
            else:
                self.calibrations[board_key] = _clone_snapshot(snapshot)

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
                _vok, _verr = self._validate_recording_config(b)
            except Exception as _vexc:
                _vok, _verr = False, str(_vexc)
            if not _vok:
                self._log("WARN", _tr("msg.9058a1c2c59e"), _verr)
                return False, _verr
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
