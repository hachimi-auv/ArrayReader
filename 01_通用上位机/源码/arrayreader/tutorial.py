"""ZH: 工作台教程引擎：双语课程、稳定动作/目标 ID、演示/跟着操作策略与最小化进度存储。

EN: Workbench tutorial engine: bilingual curriculum, stable action/target IDs, demo/follow policy and minimal progress storage.

ZH: 本模块不导入 Qt 也不访问设备、文件、串口或网络；UI 层位于 arrayreader.ui.tutorial。
EN: This module imports no Qt and touches no device, file, serial port or network; UI lives in arrayreader.ui.tutorial.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, MutableMapping, Sequence

# ZH: 教程课程版本（不是软件版本）；版本变化时旧进度自动失效，避免把旧步骤号套到新课程。
# EN: Tutorial curriculum version (not the app version); old progress is invalidated when it changes so old step numbers never map onto a new curriculum.
TUTORIAL_VERSION = "1.3.1-2"

# ZH: 进度只保存版本、课程 ID、步骤序号；首次提示的跳过标记单独保存，仍不含端口/路径/设备身份。
# EN: Progress stores only version, topic ID and step index; the first-run skip flag is stored separately and still carries no port/path/device identity.
KEY_VERSION = "ui/tutorial/version"
KEY_TOPIC = "ui/tutorial/topic"
KEY_STEP = "ui/tutorial/step"
KEY_FIRST_RUN = "ui/tutorial/first_run"
PROGRESS_KEYS = (KEY_VERSION, KEY_TOPIC, KEY_STEP)
TUTORIAL_KEYS = PROGRESS_KEYS + (KEY_FIRST_RUN,)
STORAGE_PREFIX = "ui/tutorial/"

MODE_DEMO = "demo"
MODE_FOLLOW = "follow"
MODES = (MODE_DEMO, MODE_FOLLOW)
DEFAULT_MODE = MODE_DEMO

QUICK_START_ID = "quick_start"
TOPIC_IDS = ("quick_start", "connect_real", "frame_rate", "wiring_check", "records_csv",
             "sensor_pressure", "sensor_profile", "small_array")

# ZH: 稳定目标 ID（控件映射表在 arrayreader/ui/tutorial.py 的 TARGET_SELECTORS，集成说明见证据目录）。
# EN: Stable target IDs (the widget map lives in TARGET_SELECTORS in arrayreader/ui/tutorial.py; see the evidence directory for integration).
TARGET_IDS = (
    "welcome.select_board", "board_center.list", "board_center.connect",
    "side.rate", "side.mode", "side.wiring", "side.devices",
    "wiring.panel", "wiring.batch", "wiring.preview", "wiring.gesture", "wiring.apply",
    "heat.start", "heat.view", "timeline.record", "timeline.export", "records.records",
    "device.stop_all", "device.connect_serial", "device.status", "status.rate", "help.help",
    "sensor.panel", "sensor.curve", "sensor.list", "sensor.apply",
    "sensor.selector", "sensor.binding_card", "sensor.profile_hint", "sensor.fixed_toggle",
    "sensor.resistance_only", "sensor.change", "wiring.unused",
)

# ZH: 稳定动作 ID；讲解的下一步/跳过/定位都不会调用这些真实动作，只用于说明与完成判据关联。
# EN: Stable action IDs; tutorial next/skip/locate never invokes them, they only describe actions and link completion criteria.
ACTION_IDS = (
    "sim.choose_board", "board.connect_sim", "capture.configure", "wiring.open", "wiring.inspect",
    "wiring.paste", "wiring.preview", "wiring.gesture", "wiring.apply", "sim.start",
    "wiring.small_template", "wiring.unused_confirm", "wiring.gesture_small", "view.small_array",
    "recording.record", "recording.end", "recording.save", "export.csv", "export.estimate",
    "device.identify", "device.connect", "device.status", "device.troubleshoot",
    "capture.rate_limits", "capture.start", "sensor.open", "sensor.inspect", "sensor.save",
    "sensor.apply", "tutorial.finish",
    "sensor.choose_profile", "sensor.poweron_resume", "sensor.fixed_mount", "sensor.resistance_only",
    "sensor.change", "sensor.reuse_path", "sensor.choose_size",
)


@dataclass(frozen=True)
class TutorialStep:
    "ZH: 单个教程步骤：一条动作、一个主要目标（可带备用目标）、短说明、提示与完成信号。 EN: One tutorial step: one action, a primary target (with optional alternates), short copy, hint and completion signal."
    id: str
    action_id: str
    targets: tuple[str, ...]
    completion_signal: str
    title_key: str
    body_key: str
    hint_key: str

    @property
    def done_key(self) -> str:
        "ZH: 完成判据文案键。 EN: Completion-criteria copy key."
        return "ui.tutorial.completion." + self.completion_signal


@dataclass(frozen=True)
class TutorialTopic:
    "ZH: 独立教程专题。 EN: Standalone tutorial topic."
    id: str
    title_key: str
    summary_key: str
    steps: tuple[TutorialStep, ...]

    @property
    def total(self) -> int:
        return len(self.steps)

    def step(self, index: int) -> TutorialStep:
        return self.steps[max(0, min(len(self.steps) - 1, int(index)))]


def _step(topic: str, sid: str, action: str, targets: Sequence[str], signal: str) -> TutorialStep:
    "ZH: 由课程/步骤 ID 生成稳定的 i18n 键，避免 UI 按中文文案匹配。 EN: Derive stable i18n keys from topic/step IDs; the UI never matches Chinese display text."
    return TutorialStep(
        id=sid, action_id=action, targets=tuple(targets), completion_signal=signal,
        title_key="ui.tutorial.step.%s.%s.title" % (topic, sid),
        body_key="ui.tutorial.step.%s.%s.body" % (topic, sid),
        hint_key="ui.tutorial.step.%s.%s.hint" % (topic, sid),
    )


def _topic(tid: str, steps: Sequence[TutorialStep]) -> TutorialTopic:
    return TutorialTopic(id=tid, title_key="ui.tutorial.topic.%s.title" % tid,
                         summary_key="ui.tutorial.topic.%s.summary" % tid, steps=tuple(steps))


def _build_topics() -> tuple[TutorialTopic, ...]:
    qs = "quick_start"
    cr = "connect_real"
    fr = "frame_rate"
    wc = "wiring_check"
    rc = "records_csv"
    sp = "sensor_pressure"
    sf = "sensor_profile"
    sa = "small_array"
    return (
        # ZH: 快速上手 · 模拟板：先选板、连接、配置、接线、看数据、记录导出、结束（7 步完整成功体验）。
        # EN: Quick start · simulated board: choose, connect, configure, wiring, view data, record/export, finish (7-step success path).
        _topic(qs, (
            _step(qs, "choose_board", "sim.choose_board", ("welcome.select_board", "board_center.list"), "board_chosen"),
            _step(qs, "connect_sim", "board.connect_sim", ("board_center.connect",), "sim_connected"),
            _step(qs, "configure_rate", "capture.configure", ("side.rate", "side.mode"), "rate_configured"),
            _step(qs, "check_wiring", "wiring.open", ("side.wiring", "wiring.panel"), "wiring_reviewed"),
            _step(qs, "view_data", "sim.start", ("heat.start", "heat.view"), "data_visible"),
            _step(qs, "record_export", "recording.record", ("timeline.record", "records.records"), "recording_understood"),
            _step(qs, "finish", "tutorial.finish", ("device.stop_all", "side.devices"), "finished"),
        )),
        # ZH: 连接实板：只讲解识别、接口、控制权与排查；演示绝不主动探测串口。
        # EN: Connect a real board: identify, interface, ownership and troubleshooting; the demo never probes serial ports.
        _topic(cr, (
            _step(cr, "real_capabilities", "device.identify", ("board_center.list", "device.connect_serial"), "board_chosen"),
            _step(cr, "real_connect", "device.connect", ("device.connect_serial",), "real_connected"),
            _step(cr, "real_status", "device.status", ("device.status", "side.devices"), "real_status_checked"),
            _step(cr, "real_troubleshoot", "device.troubleshoot", ("help.help", "side.devices"), "troubleshoot_understood"),
            _step(cr, "real_finish", "tutorial.finish", ("device.stop_all", "device.connect_serial"), "finished"),
        )),
        # ZH: 调整帧率：先选板，再输入整帧率，理解能力上限、量化与请求/确认/实收。
        # EN: Frame rate: choose a board first, enter whole Hz, understand caps, quantisation and request/ack/received.
        _topic(fr, (
            _step(fr, "rate_select", "sim.choose_board", ("board_center.list", "side.rate"), "board_chosen"),
            _step(fr, "rate_input", "capture.configure", ("side.rate", "side.mode"), "rate_configured"),
            _step(fr, "rate_limits", "capture.rate_limits", ("side.rate",), "rate_limits_understood"),
            _step(fr, "rate_ack", "capture.start", ("status.rate", "heat.start"), "rate_acknowledged"),
            _step(fr, "rate_finish", "tutorial.finish", ("side.rate", "heat.view"), "finished"),
        )),
        # ZH: 核对排线：脚号、通道、行列三者关系；反序预览、划线识别与明确应用；镜像不修复电气混接。
        # EN: Wiring: FPC pin, channel and row/column; reverse preview, stroke recognition and explicit apply; mirroring never fixes miswiring.
        _topic(wc, (
            _step(wc, "wiring_open", "wiring.open", ("side.wiring", "wiring.panel"), "wiring_opened"),
            _step(wc, "wiring_pins", "wiring.inspect", ("wiring.panel",), "wiring_pins_understood"),
            _step(wc, "wiring_paste", "wiring.paste", ("wiring.batch", "wiring.panel"), "wiring_paste_understood"),
            _step(wc, "wiring_preview", "wiring.preview", ("wiring.preview", "wiring.panel"), "wiring_preview_checked"),
            _step(wc, "wiring_draw", "wiring.gesture", ("wiring.gesture", "wiring.panel"), "wiring_gesture_understood"),
            _step(wc, "wiring_finish", "wiring.apply", ("wiring.apply", "wiring.panel"), "finished"),
        )),
        # ZH: 记录与 CSV：采集≠录制，结束形成草稿，保存选位置，导出独立选范围/目录/分卷。
        # EN: Records and CSV: capture is not recording, ending makes a draft, saving picks a location, export is independent with range/folder/volumes.
        _topic(rc, (
            _step(rc, "rec_capture", "recording.record", ("timeline.record", "heat.view"), "recording_understood"),
            _step(rc, "rec_draft", "recording.end", ("timeline.record", "records.records"), "draft_understood"),
            _step(rc, "rec_save", "recording.save", ("records.records",), "save_understood"),
            _step(rc, "rec_export", "export.csv", ("timeline.export", "records.records"), "export_understood"),
            _step(rc, "rec_estimate", "export.estimate", ("timeline.export", "records.records"), "estimate_understood"),
            _step(rc, "rec_finish", "tutorial.finish", ("records.records", "timeline.record"), "finished"),
        )),
        # ZH: 器件和压力曲线：板端只发电阻与状态，压力在上位机换算；器件库跨板复用、版本化且不改历史。
        # EN: Sensors and pressure curves: boards send resistance/status only, pressure converts on the PC; library reuses across boards with versions and immutable history.
        _topic(sp, (
            _step(sp, "sensor_open", "sensor.open", ("sensor.panel",), "sensor_library_opened"),
            _step(sp, "sensor_curve", "sensor.inspect", ("sensor.curve", "sensor.panel"), "curve_understood"),
            _step(sp, "sensor_save", "sensor.save", ("sensor.list", "sensor.panel"), "sensor_saved_understood"),
            _step(sp, "sensor_apply", "sensor.apply", ("sensor.apply", "sensor.panel"), "sensor_apply_understood"),
            _step(sp, "sensor_resistance_only", "sensor.resistance_only", ("sensor.resistance_only", "sensor.binding_card"), "resistance_only_understood"),
            _step(sp, "sensor_change", "sensor.change", ("sensor.change", "sensor.binding_card"), "sensor_change_understood"),
            _step(sp, "sensor_finish", "tutorial.finish", ("sensor.panel",), "finished"),
        )),
        # ZH: 12 传感器档案与上电复用：一次选择整套兼容组合，沿用/更换/仅电阻；换片先停本板，不自动调零或采集。
        # EN: 12 Sensor profiles and power-on reuse: pick one compatible combo, resume/replace/resistance-only; stop the board before changing, never auto-zero or auto-start.
        _topic(sf, (
            _step(sf, "profile_choose", "sensor.choose_profile", ("sensor.selector", "sensor.panel"), "profile_selected"),
            _step(sf, "profile_poweron", "sensor.poweron_resume", ("sensor.profile_hint", "sensor.selector"), "poweron_resume_understood"),
            _step(sf, "profile_fixed", "sensor.fixed_mount", ("sensor.fixed_toggle", "sensor.profile_hint"), "fixed_mount_understood"),
            _step(sf, "profile_resistance_only", "sensor.resistance_only", ("sensor.resistance_only", "sensor.binding_card"), "resistance_only_understood"),
            _step(sf, "profile_change", "sensor.change", ("sensor.change", "sensor.selector"), "sensor_change_understood"),
            _step(sf, "profile_reuse", "sensor.reuse_path", ("sensor.selector", "sensor.panel"), "reuse_path_understood"),
            _step(sf, "profile_finish", "tutorial.finish", ("sensor.selector", "sensor.panel"), "finished"),
        )),
        # ZH: 13 大板接小阵列：12×12 板选 9×9 样片，核对未用线并一次确认，应用后只显示 81 点，板端仍按 12×12 扫描。
        # EN: 13 Small array on a large board: pick a 9×9 sensor on the 12×12 board, confirm unused lines once, show 81 points while the board still scans 12×12.
        _topic(sa, (
            _step(sa, "small_size", "sensor.choose_size", ("sensor.selector", "sensor.panel"), "small_size_understood"),
            _step(sa, "small_template", "wiring.small_template", ("wiring.batch", "wiring.panel"), "small_template_understood"),
            _step(sa, "small_unused", "wiring.unused_confirm", ("wiring.unused", "wiring.panel"), "small_unused_understood"),
            _step(sa, "small_draw", "wiring.gesture_small", ("wiring.gesture", "wiring.panel"), "small_gesture_understood"),
            _step(sa, "small_apply", "wiring.apply", ("wiring.apply", "wiring.panel"), "small_apply_understood"),
            _step(sa, "small_view", "view.small_array", ("heat.view", "records.records"), "small_view_understood"),
            _step(sa, "small_finish", "tutorial.finish", ("heat.view", "heat.start"), "finished"),
        )),
    )


TOPICS: tuple[TutorialTopic, ...] = _build_topics()
TOPICS_BY_ID: dict[str, TutorialTopic] = {t.id: t for t in TOPICS}
COMPLETION_SIGNALS = tuple(sorted({s.completion_signal for t in TOPICS for s in t.steps}))


def get_topic(topic_id: str) -> TutorialTopic:
    "ZH: 取指定专题；未知 ID 回退快速上手，保证入口不会因旧进度崩溃。 EN: Resolve a topic; unknown IDs fall back to Quick start so old progress never crashes an entry."
    return TOPICS_BY_ID.get(str(topic_id or ""), TOPICS_BY_ID[QUICK_START_ID])


def list_topics() -> tuple[TutorialTopic, ...]:
    "ZH: 永久列出全部专题——与是否完成或跳过无关。 EN: Always list every topic; independent of completion or skip state."
    return TOPICS


def entries_available(storage: TutorialStorage | None = None) -> bool:
    "ZH: 欢迎页/帮助/命令面板入口永远可用；共享电脑上上一人完成或跳过不会隐藏入口。 EN: Welcome/Help/palette entries are always available; a previous user finishing or skipping never hides them on a shared PC."
    return True


# ---------------------------------------------------------------------------
# Bilingual curriculum constants are resolved by the UI through i18n keys. | ZH: 课程文案由 UI 通过 i18n 键解析。
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class TutorialProgress:
    "ZH: 可持久化的最小进度（只有版本/课程/步骤）。 EN: Minimal persistable progress (version/topic/step only)."
    version: str = TUTORIAL_VERSION
    topic: str = QUICK_START_ID
    step: int = 0

    def topic_obj(self) -> TutorialTopic:
        return get_topic(self.topic)

    @property
    def total(self) -> int:
        return self.topic_obj().total

    @property
    def step_obj(self) -> TutorialStep:
        return self.topic_obj().step(self.step)

    @property
    def is_finished(self) -> bool:
        "ZH: 保存步骤停在本课程最后一步即视为完成；入口仍可重播。 EN: A saved step at the topic's last step counts as finished; entries still allow replay."
        return self.step >= max(0, self.total - 1)

    @property
    def resumable(self) -> bool:
        "ZH: 只有未完成且有效版本/课程的进度才提供“继续上次”。 EN: Only incomplete progress with valid version/topic offers Resume."
        return self.version == TUTORIAL_VERSION and self.topic in TOPICS_BY_ID and not self.is_finished

    def as_dict(self) -> dict:
        return {"version": self.version, "topic": self.topic, "step": int(self.step)}


@dataclass(frozen=True)
class ResumeInfo:
    topic_id: str
    step: int
    total: int
    title_key: str
    @property
    def resume_key(self) -> str:
        return "ui.tutorial.entry.resume_item"


@dataclass(frozen=True)
class TutorialEnvironment:
    "ZH: 只读运行快照：是否有运行中的实验/录制、未保存草稿及各板卡键。 EN: Read-only runtime snapshot: active experiment/recording, unsaved drafts and board keys."
    experiment_active: bool = False
    drafts_pending: bool = False
    running_sim_boards: tuple[str, ...] = ()
    running_real_boards: tuple[str, ...] = ()
    board_labels: Mapping[str, str] = field(default_factory=dict)

    @property
    def has_running(self) -> bool:
        return bool(self.running_sim_boards or self.running_real_boards)

    @property
    def has_activity(self) -> bool:
        return bool(self.experiment_active or self.has_running)

    @property
    def read_only(self) -> bool:
        return self.has_activity or bool(self.drafts_pending)

    def label(self, key: str) -> str:
        "ZH: 板卡显示名仅用于提示，不参与匹配或存储。 EN: Board display label is for prompts only; never used for matching or storage."
        try:
            return str(self.board_labels.get(key) or key)
        except Exception:
            return str(key)


@dataclass(frozen=True)
class FollowPolicy:
    "ZH: 跟着操作时的只读策略与原因。 EN: Follow-mode read-only policy and reason."
    read_only: bool = False
    reason_key: str = ""
    running_boards: tuple[str, ...] = ()


def follow_policy(env: TutorialEnvironment | None) -> FollowPolicy:
    "ZH: 有运行中的实验/录制或未保存草稿时，跟着操作默认只读讲解；不切换页面、不改配置/记录。 EN: With an active experiment/recording or unsaved drafts, Follow defaults to read-only explanation; never switches pages or edits configuration/records."
    env = env or TutorialEnvironment()
    running = tuple(env.running_sim_boards) + tuple(env.running_real_boards)
    if env.has_activity and env.drafts_pending:
        return FollowPolicy(True, "ui.tutorial.follow.readonly_both", running)
    if env.has_activity:
        return FollowPolicy(True, "ui.tutorial.follow.readonly_experiment", running)
    if env.drafts_pending:
        return FollowPolicy(True, "ui.tutorial.follow.readonly_drafts", running)
    return FollowPolicy(False, "", running)


@dataclass(frozen=True)
class ClosePlan:
    "ZH: 关闭教程前的决定：若用户手动开始了模拟会话，仅提醒并提供显式返回；绝不自动 STOP。 EN: Pre-close decision: if the user started a simulated session, warn and offer explicit return only; never auto-STOP."
    needs_warning: bool = False
    running_sim_boards: tuple[str, ...] = ()
    message_key: str = ""


def close_plan(mode: str, env: TutorialEnvironment | None) -> ClosePlan:
    env = env or TutorialEnvironment()
    if mode == MODE_FOLLOW and env.running_sim_boards:
        return ClosePlan(True, tuple(env.running_sim_boards), "ui.tutorial.close.running_body")
    return ClosePlan(False, (), "")


@dataclass(frozen=True)
class StepCompletion:
    "ZH: 完成判据核查结果。 EN: Completion-criteria check result."
    signal: str
    satisfied: bool
    label_key: str
    done_key: str


def evaluate_completion(step_or_signal: TutorialStep | str, state: Mapping[str, Any] | None) -> StepCompletion:
    "ZH: 根据宿主真实状态判断本步是否完成；未知状态视为未完成，不猜测、不触发动作。 EN: Check completion from real host state; unknown state means not done, never guess or trigger actions."
    if isinstance(step_or_signal, TutorialStep):
        signal = step_or_signal.completion_signal
    else:
        signal = str(step_or_signal or "")
    satisfied = False
    if state:
        try:
            satisfied = bool(state.get(signal))
        except Exception:
            satisfied = False
    return StepCompletion(signal=signal, satisfied=satisfied,
                          label_key="ui.tutorial.completion." + signal,
                          done_key="ui.tutorial.completion." + signal)


class TutorialStorage:
    "ZH: 可注入的存储适配器：接受 QSettings 或 dict；只读写 ui/tutorial/* 键，进度只写版本/课程/步骤。 EN: Injectable storage adapter: accepts QSettings or dict; reads/writes only ui/tutorial/* keys, progress writes only version/topic/step."

    def __init__(self, backend: Any = None):
        self._backend = backend if backend is not None else {}

    @property
    def backend(self) -> Any:
        return self._backend

    def _get(self, key: str, default: Any = None) -> Any:
        b = self._backend
        try:
            if hasattr(b, "value"):
                return b.value(key, default)
            if isinstance(b, Mapping) or hasattr(b, "get"):
                return b.get(key, default)
            return b[key]
        except Exception:
            return default

    def _set(self, key: str, value: Any) -> None:
        b = self._backend
        if hasattr(b, "setValue"):
            b.setValue(key, value)
            sync = getattr(b, "sync", None)
            if callable(sync):
                try:
                    sync()
                except Exception:
                    pass
        else:
            b[key] = value

    def _remove(self, key: str) -> None:
        b = self._backend
        if hasattr(b, "remove"):
            try:
                b.remove(key)
                sync = getattr(b, "sync", None)
                if callable(sync):
                    sync()
                return
            except Exception:
                pass
        if hasattr(b, "setValue"):
            try:
                b.setValue(key, None)
                return
            except Exception:
                pass
        try:
            b.pop(key, None)
        except Exception:
            pass

    def load_progress(self) -> TutorialProgress | None:
        "ZH: 读取并校验进度；版本不符、课程未知或步骤越界都返回 None，不修改存储。 EN: Read and validate progress; version mismatch, unknown topic or out-of-range step returns None without mutating storage."
        version = str(self._get(KEY_VERSION, "") or "")
        topic = str(self._get(KEY_TOPIC, "") or "")
        if version != TUTORIAL_VERSION or topic not in TOPICS_BY_ID:
            return None
        raw = self._get(KEY_STEP, None)
        if raw is None or isinstance(raw, bool):
            return None
        try:
            step = int(raw)
        except (TypeError, ValueError):
            return None
        total = len(TOPICS_BY_ID[topic].steps)
        if step < 0 or step >= total:
            return None
        return TutorialProgress(version=TUTORIAL_VERSION, topic=topic, step=step)

    def save_progress(self, topic: str, step: int) -> TutorialProgress:
        "ZH: 规范并写入三条进度键；只接受已知课程和合法步骤。 EN: Normalise and write the three progress keys; only known topics and valid steps are accepted."
        if topic not in TOPICS_BY_ID:
            topic = QUICK_START_ID
        total = len(TOPICS_BY_ID[topic].steps)
        try:
            idx = int(step)
        except (TypeError, ValueError):
            idx = 0
        idx = max(0, min(total - 1, idx))
        self._set(KEY_VERSION, TUTORIAL_VERSION)
        self._set(KEY_TOPIC, topic)
        self._set(KEY_STEP, int(idx))
        return TutorialProgress(version=TUTORIAL_VERSION, topic=topic, step=idx)

    def clear_progress(self) -> None:
        "ZH: 清除进度三键；入口和首次提示不受影响。 EN: Clear the three progress keys; entries and the first-run flag are unaffected."
        for key in PROGRESS_KEYS:
            self._remove(key)

    def first_run_done(self) -> bool:
        "ZH: 是否已跳过/开始过首次引导；只保存一个标记，不保存原因或用户信息。 EN: Whether the first-run guide was skipped/started; stores one flag, no reason or user info."
        raw = self._get(KEY_FIRST_RUN, "")
        return str(raw or "").strip().lower() in ("1", "true", "yes", "done", "skipped", "started")

    def dismiss_first_run(self) -> None:
        "ZH: 持久化“不再打扰”，常驻入口仍保留。 EN: Persist “do not nag again”; permanent entries remain."
        self._set(KEY_FIRST_RUN, "1")

    def reset_all(self) -> None:
        "ZH: 仅测试/显式重置使用：清除教程自身全部键。 EN: For tests/explicit reset only: remove all tutorial-owned keys."
        for key in TUTORIAL_KEYS:
            self._remove(key)

    def progress_snapshot(self) -> dict[str, Any]:
        "ZH: 进度三键快照（供测试与集成检查）。 EN: Snapshot of the three progress keys (for tests/integration checks)."
        return {k: self._get(k, None) for k in PROGRESS_KEYS}

    def snapshot(self) -> dict[str, Any]:
        "ZH: 教程自有键快照：只含进度三键与首次提示标记。 EN: Tutorial-owned key snapshot: progress triple plus the first-run flag only."
        out = {k: self._get(k, None) for k in TUTORIAL_KEYS}
        out["progress_keys"] = list(PROGRESS_KEYS)
        return out

    def resume_info(self) -> ResumeInfo | None:
        "ZH: 可继续的进度信息；已完成或无效进度返回 None，入口仍可从头开始。 EN: Resumable progress info; finished/invalid progress returns None while entries still allow from-start."
        prog = self.load_progress()
        if prog is None or not prog.resumable:
            return None
        return ResumeInfo(prog.topic, prog.step, prog.total, prog.topic_obj().title_key)

    def first_run_hint_due(self) -> bool:
        return not self.first_run_done()


def make_storage(backend: Any = None) -> TutorialStorage:
    if isinstance(backend, TutorialStorage):
        return backend
    return TutorialStorage(backend)


class TutorialSession:
    "ZH: 一次教程会话：当前课程/步骤/模式、最小进度持久化、完成判据与只读/关闭策略；不操作宿主控件。 EN: One tutorial session: topic/step/mode, minimal progress persistence, completion checks and read-only/close policy; never operates host widgets."

    def __init__(self, storage: TutorialStorage | Any = None):
        self.storage: TutorialStorage = storage if isinstance(storage, TutorialStorage) else TutorialStorage(storage)
        self.topic_id: str = QUICK_START_ID
        self.index: int = 0
        self.mode: str = DEFAULT_MODE
        self.finished: bool = False
        self.started: bool = False
        self.resumed: bool = False
        self.skip_count: int = 0
        self.environment: TutorialEnvironment = TutorialEnvironment()
        self.policy: FollowPolicy = FollowPolicy()
        self.completed_signals: set[str] = set()

    # -- read-only properties -------------------------------------------------
    @property
    def topic(self) -> TutorialTopic:
        return get_topic(self.topic_id)

    @property
    def step(self) -> TutorialStep:
        return self.topic.step(self.index)

    @property
    def total(self) -> int:
        return self.topic.total

    @property
    def is_last(self) -> bool:
        return self.index >= self.total - 1

    @property
    def read_only(self) -> bool:
        "ZH: 只有跟着操作且宿主有实验/草稿时只读；只看演示永远不接触宿主。 EN: Only Follow with an active experiment/drafts is read-only; Demo never touches the host."
        return self.mode == MODE_FOLLOW and self.policy.read_only

    @property
    def progress(self) -> TutorialProgress:
        return TutorialProgress(version=TUTORIAL_VERSION, topic=self.topic_id, step=self.index)

    def as_dict(self) -> dict:
        return {"topic": self.topic_id, "step": self.index, "total": self.total, "mode": self.mode,
                "finished": self.finished, "started": self.started, "resumed": self.resumed,
                "read_only": self.read_only, "reason_key": self.policy.reason_key,
                "skip_count": self.skip_count, "action_id": self.step.action_id,
                "targets": list(self.step.targets), "completion_signal": self.step.completion_signal}

    # -- lifecycle ------------------------------------------------------------
    def start(self, topic_id: str = QUICK_START_ID, *, from_start: bool = False, mode: str | None = None) -> TutorialStep:
        "ZH: 开始/恢复课程并立即写入最小进度；from_start=True 强制从第 1 步重播。 EN: Start/resume a topic and persist minimal progress immediately; from_start=True forces replay from step 1."
        if topic_id not in TOPICS_BY_ID:
            topic_id = QUICK_START_ID
        if mode in MODES:
            self.mode = mode
        if self.mode not in MODES:
            self.mode = DEFAULT_MODE
        saved = self.storage.load_progress()
        self.started = True
        self.finished = False
        self.skip_count = 0
        self.completed_signals = set()
        if (not from_start) and saved is not None and saved.topic == topic_id and saved.resumable:
            self.topic_id = saved.topic
            self.index = saved.step
            self.resumed = True
        else:
            self.topic_id = topic_id
            self.index = 0
            self.resumed = False
        self.storage.save_progress(self.topic_id, self.index)
        self.apply_environment(self.environment)
        return self.step

    def resume_or_start(self, mode: str | None = None) -> TutorialStep:
        "ZH: 优先继续未完成进度，否则从快速上手第 1 步开始。 EN: Resume incomplete progress first, otherwise start Quick start at step 1."
        if mode in MODES:
            self.mode = mode
        saved = self.storage.load_progress()
        topic = saved.topic if (saved is not None and saved.resumable) else QUICK_START_ID
        return self.start(topic, from_start=saved is None or not saved.resumable, mode=self.mode)

    def restart(self) -> TutorialStep:
        "ZH: 从头开始当前课程（已完成/已使用过也可重播）。 EN: Restart the current topic from step 1 (works after completion too)."
        return self.start(self.topic_id, from_start=True, mode=self.mode)

    def set_mode(self, mode: str) -> str:
        "ZH: 仅在内存切换演示/跟着操作，不写存储。 EN: Toggle demo/follow in memory only; never persisted."
        if mode in MODES:
            self.mode = mode
        return self.mode

    def apply_environment(self, env: TutorialEnvironment | None) -> FollowPolicy:
        "ZH: 每次进入/恢复/周期刷新时重查实验与草稿条件，更新只读策略。 EN: Re-check experiment/draft conditions on entry, resume and periodic refresh; updates the read-only policy."
        self.environment = env or TutorialEnvironment()
        self.policy = follow_policy(self.environment)
        return self.policy

    # -- navigation -----------------------------------------------------------
    def _persist(self) -> None:
        self.storage.save_progress(self.topic_id, self.index)

    def next(self) -> bool:
        "ZH: 前进到下一步并保存步骤；在最后一步返回 False（由完成按钮结束）。 EN: Advance and save; at the last step returns False (Finish closes it)."
        if self.finished:
            return False
        if self.index >= self.total - 1:
            return False
        self.index += 1
        self._persist()
        return True

    def prev(self) -> bool:
        if self.index <= 0:
            return False
        self.index -= 1
        self.finished = False
        self._persist()
        return True

    def skip_step(self) -> bool:
        "ZH: 跳过本步只推进讲解并记录已跳过；不会执行本步动作。 EN: Skipping only advances the explanation and counts a skip; it never performs the step's action."
        if self.finished:
            return False
        if self.is_last:
            return self.finish()
        self.index += 1
        self.skip_count += 1
        self._persist()
        return True

    def finish(self) -> bool:
        "ZH: 完成课程：保留最后一步进度并标记完成；入口/重播不受影响。 EN: Finish the topic: keep the last-step progress and mark finished; entries/replay are unaffected."
        if not self.started:
            return False
        self.finished = True
        self._persist()
        return True

    def go_to(self, index: int) -> bool:
        "ZH: 仅供宿主/测试定位到合法步骤；不触发真实动作。 EN: Host/test navigation to a valid step only; never triggers real actions."
        if self.finished:
            return False
        try:
            idx = max(0, min(self.total - 1, int(index)))
        except (TypeError, ValueError):
            return False
        if idx == self.index:
            return False
        self.index = idx
        self._persist()
        return True

    # -- completion / close ---------------------------------------------------
    def completion(self, state: Mapping[str, Any] | None = None) -> StepCompletion:
        result = evaluate_completion(self.step, state)
        if result.satisfied:
            self.completed_signals.add(result.signal)
        return result

    def note_completion(self, signal: str, satisfied: bool = True) -> None:
        if satisfied:
            self.completed_signals.add(str(signal))

    def close_plan(self, env: TutorialEnvironment | None = None) -> ClosePlan:
        return close_plan(self.mode, self.environment if env is None else env)

    def resume_info(self) -> ResumeInfo | None:
        return self.storage.resume_info()

    def entries(self) -> tuple[TutorialTopic, ...]:
        "ZH: 所有入口/专题独立于完成状态。 EN: Every entry/topic is independent of completion state."
        return list_topics()


__all__ = [
    "TUTORIAL_VERSION", "KEY_VERSION", "KEY_TOPIC", "KEY_STEP", "KEY_FIRST_RUN", "PROGRESS_KEYS",
    "TUTORIAL_KEYS", "STORAGE_PREFIX", "MODE_DEMO", "MODE_FOLLOW", "MODES", "DEFAULT_MODE",
    "QUICK_START_ID", "TOPIC_IDS", "TARGET_IDS", "ACTION_IDS", "COMPLETION_SIGNALS",
    "TutorialStep", "TutorialTopic", "TutorialProgress", "ResumeInfo", "TutorialEnvironment",
    "FollowPolicy", "ClosePlan", "StepCompletion", "TutorialStorage", "TutorialSession",
    "TOPICS", "TOPICS_BY_ID", "get_topic", "list_topics", "entries_available", "follow_policy",
    "close_plan", "evaluate_completion", "make_storage",
]
