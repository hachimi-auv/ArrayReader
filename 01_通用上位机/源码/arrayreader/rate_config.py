"""ZH: 09 自定义整帧率纯模型（无 Qt 依赖）：十进制文本解析/回显、能力判定、定时模型预览、
    每板/口/模式/方向偏好、慢速看门狗与统计，以及运行中换速的纯常量。

EN: 09 custom frame-rate pure model (no Qt dependency): decimal text parsing/formatting,
    capability evaluation, timer-model preview, per-board/port/mode/direction preferences,
    slow-rate watchdog/statistics and pure constants for runtime rate changes.

ZH: 设计约束：协议分辨率 0.001 Hz，内部一律用整数 mHz；禁止用 float 决定 ACK 量化值；
    上限为 0 必须禁止连续采集（绝不跳过零取其它正数）；ACK 量化值不是用户偏好。
EN: Design constraints: protocol resolution 0.001 Hz, integer mHz internally; never use float
    to decide ACK quantisation; a zero limit forbids continuous capture (never skip it for a
    positive value); a quantised ACK is never the user preference.
"""
from __future__ import annotations

import copy
import json
import math
import re
from dataclasses import asdict, dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from typing import Iterable, Optional

from . import protocol as P
from .semver import parse_semver

MHZ_PER_HZ = 1000
PROTOCOL_RESOLUTION_MHZ = 1          # ZH: 0.001 Hz 的协议表示精度。 EN: 0.001 Hz protocol representation.
PROTOCOL_MAX_MHZ = 0xFFFFFFFF        # ZH: START 的 u32 mHz 字段上限。 EN: u32 mHz field limit in START.
MIN_CONTINUOUS_MHZ = 1
DEFAULT_RATE_MHZ = 10000             # ZH: 06 首次使用的有效默认值 10 Hz（仍受 INFO 上限限制）。 EN: 06 effective first-use default 10 Hz (still capped by INFO).
MAX_RECENT = 8
PREF_VERSION = 1

# ZH: 下拉里的常用值（不是产品保证）；实际只显示 <= 当前上限的值。
# EN: Common values shown in the dropdown (not product guarantees); only values <= current cap are shown.
COMMON_RATE_MHZ = (100, 200, 500, 1000, 2000, 5000, 10000, 20000, 50000, 100000, 200000, 500000, 1000000)

# ZH: 界面支持 zh-CN / en-US 均以 . 为小数点；其它显式传入的逗号小数语言仅用于纯模型复用。
# EN: Supported UI languages zh-CN / en-US both use "."; other explicitly passed comma-decimal locales are for pure-model reuse only.
COMMA_DECIMAL_LANGS = frozenset({"de", "fr", "es", "it", "pt", "nl", "pl", "ru", "tr", "id", "vi", "da", "fi", "nb", "sv", "cs", "sk", "hu", "ro", "bg", "hr", "sl", "sr", "lt", "lv", "et", "el", "uk"})

# ZH: 解析错误码 -> 界面消息键。协议错误由调用方映射到既有 msg.* 以保留旧文案。
# EN: Parse error code -> UI message key. Protocol errors are mapped by callers to existing msg.* keys to preserve legacy wording.
RATE_ERROR_KEYS = {
    "empty": "ui.rate.error.empty",
    "negative": "ui.rate.error.negative",
    "zero": "ui.rate.error.zero",
    "nonfinite": "ui.rate.error.nonfinite",
    "exponent": "ui.rate.error.exponent",
    "ambiguous_thousands": "ui.rate.error.ambiguous_thousands",
    "over_precision": "ui.rate.error.over_precision",
    "out_of_range": "ui.rate.error.out_of_range",
    "format": "ui.rate.error.format",
    "not_int": "ui.rate.error.not_int",
    "over_limit": "ui.rate.error.over_limit",
}

# ZH: 运行中换速活动阶段；终态保留供 UI 显示，不阻塞下一次开始/停止。
# EN: Runtime rate-change active phases; final phases are kept for UI and never block a new start/stop.
RATE_CHANGE_ACTIVE_PHASES = ("pending", "stopping", "starting", "transition")
RATE_CHANGE_FINAL_PHASES = ("done", "failed", "cancelled")

_EXPONENT_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)[eE][+-]?\d+$")


class RateInputError(ValueError):
    """ZH: 带稳定错误码的帧率文本解析异常。 EN: Frame-rate text parse error carrying a stable code."""

    def __init__(self, code: str, text: str = ""):
        super().__init__(code)
        self.code = str(code)
        self.text = str(text)
        self.key = RATE_ERROR_KEYS.get(self.code, "ui.rate.error.format")


def _is_ascii_digits(value: str) -> bool:
    return bool(value) and all("0" <= ch <= "9" for ch in value)


def decimal_separator(lang: str = "zh-CN") -> str:
    """ZH: 按语言返回小数点字符；zh-CN/en-US 为 .，逗号小数语言为 ,。
    EN: Return the decimal separator for a language; "." for zh-CN/en-US, "," for comma-decimal locales."""
    base = str(lang or "zh-CN").replace("_", "-").strip().lower().split("-")[0]
    return "," if base in COMMA_DECIMAL_LANGS else "."


def parse_rate_text(text, *, lang: str = "zh-CN", allow_zero: bool = False) -> int:
    """ZH: 把用户输入/粘贴文本解析为整数 mHz（协议分辨率 0.001 Hz）。

    拒绝：空值、负数、零（连续模式）、NaN/Inf、指数写法、含糊千位分隔（逗号/空格/下划线/多个分隔符）、
    超过 3 位有效小数精度、超出 u32 mHz。允许 123.450（等价 123.45）；".5" 接受，"5." 拒绝。
    zh-CN/en-US 均以 . 为小数点，逗号一律视为含糊千位分隔而拒绝；显式逗号小数语言按语言解析。

    EN: Parse user-typed/pasted text to integer mHz (0.001 Hz protocol resolution).

    Rejects empty, negative, zero (continuous mode), NaN/Inf, exponent notation, ambiguous
    thousands separators (comma/space/underscore/apostrophe/multiple separators), more than 3
    significant fractional digits and values outside u32 mHz. 123.450 is accepted (same as 123.45);
    ".5" is accepted and "5." rejected. zh-CN/en-US use "." and always reject commas as ambiguous
    thousands; explicitly comma-decimal locales parse according to that locale.
    """
    if not isinstance(text, str):
        raise RateInputError("format", "" if text is None else str(text))
    raw = text.strip()
    if not raw:
        raise RateInputError("empty", text)
    low = raw.casefold()
    if low in {"nan", "+nan", "-nan", "inf", "+inf", "-inf", "infinity", "+infinity", "-infinity"}:
        raise RateInputError("nonfinite", text)
    if _EXPONENT_RE.match(raw):
        raise RateInputError("exponent", text)
    if any(ch.isalpha() for ch in raw):
        raise RateInputError("format", text)
    if raw[0] == "-":
        raise RateInputError("negative", text)
    if raw[0] == "+":
        raw = raw[1:]
        if not raw:
            raise RateInputError("format", text)
    # ZH: 空格/下划线/撇号/全角逗号都可能是千位分隔或误输入；不猜测。
    # EN: Spaces/underscores/apostrophes/full-width commas may be grouping or typos; never guess.
    if any(ch.isspace() or ch in "_" or ch == "'" or ch == "\u2019" for ch in raw) or "\uff0c" in raw:
        raise RateInputError("ambiguous_thousands", text)
    sep = decimal_separator(lang)
    if sep == ",":
        if "." in raw and "," in raw:
            raise RateInputError("ambiguous_thousands", text)
        if "." in raw:
            raise RateInputError("ambiguous_thousands", text)
        if raw.count(",") > 1:
            raise RateInputError("ambiguous_thousands", text)
        decimal_char = "," if "," in raw else None
    else:
        if "," in raw:
            raise RateInputError("ambiguous_thousands", text)
        if raw.count(".") > 1:
            raise RateInputError("ambiguous_thousands", text)
        decimal_char = "." if "." in raw else None
    if decimal_char is None:
        int_part, frac_part = raw, ""
    else:
        int_part, frac_part = raw.split(decimal_char, 1)
        if not frac_part:
            raise RateInputError("format", text)
        if not int_part:
            int_part = "0"
    if not _is_ascii_digits(int_part) or (frac_part and not _is_ascii_digits(frac_part)):
        raise RateInputError("format", text)
    if len(frac_part) > 3:
        if any(ch != "0" for ch in frac_part[3:]):
            raise RateInputError("over_precision", text)
        frac_part = frac_part[:3]
    frac_part = frac_part.ljust(3, "0")
    try:
        mhz = int(int_part, 10) * MHZ_PER_HZ + int(frac_part or "0", 10)
    except ValueError:
        raise RateInputError("format", text) from None
    if mhz > PROTOCOL_MAX_MHZ:
        raise RateInputError("out_of_range", text)
    if mhz == 0 and not allow_zero:
        raise RateInputError("zero", text)
    return mhz


def format_mhz(mhz) -> str:
    """ZH: 把整数 mHz 精确格式化为最少有效小数位字符串，绝不 float 四舍五入。

    例：1 -> "0.001"，10 -> "0.01"，100 -> "0.1"，333300 -> "333.3"，122549 -> "122.549"，
    500000 -> "500"。非整数/负值：负值保留符号，非法类型返回 "—"。

    EN: Format integer mHz with the minimum exact decimals and never float-round it.

    Examples: 1 -> "0.001", 10 -> "0.01", 100 -> "0.1", 333300 -> "333.3", 122549 -> "122.549",
    500000 -> "500". Negative values keep a sign; invalid types return "—".
    """
    if isinstance(mhz, bool) or not isinstance(mhz, int):
        return "—"
    if mhz < 0:
        return "-" + format_mhz(-mhz)
    whole, frac = divmod(mhz, MHZ_PER_HZ)
    if frac == 0:
        return str(whole)
    if frac % 100 == 0:
        return f"{whole}.{frac // 100}"
    if frac % 10 == 0:
        return f"{whole}.{frac // 10:02d}"
    return f"{whole}.{frac:03d}"


def format_hz(mhz, *, unit: str = "Hz") -> str:
    """ZH: 带单位的精确回显；无有效值时返回 "—"。 EN: Exact display with unit; "—" for no value."""
    text = format_mhz(mhz)
    return text if text == "—" else f"{text} {unit}"


def _decimal_trim(value: Decimal) -> str:
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def frame_period_seconds(mhz) -> Optional[float]:
    """ZH: 帧周期（秒）；非法/非正返回 None。 EN: Frame period in seconds; None for invalid/non-positive."""
    if isinstance(mhz, bool) or not isinstance(mhz, int) or mhz <= 0:
        return None
    return 1000.0 / float(mhz)


def format_frame_period(mhz) -> str:
    """ZH: 用十进制精确换算帧周期并给出 ms/s 文本（如 7.5 Hz -> "133.3 ms"，10 Hz -> "100 ms"）。
    EN: Exact decimal frame-period text in ms/s (e.g. 7.5 Hz -> "133.3 ms", 10 Hz -> "100 ms")."""
    if isinstance(mhz, bool) or not isinstance(mhz, int) or mhz <= 0:
        return "—"
    period_us = Decimal(1_000_000_000) / Decimal(mhz)
    if period_us >= Decimal(1_000_000):
        val = (period_us / Decimal(1_000_000)).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
        return _decimal_trim(val) + " s"
    val = (period_us / Decimal(1000)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    return _decimal_trim(val) + " ms"


@dataclass(frozen=True)
class RatePreset:
    """ZH: 下拉候选项：当前上限 / 最近使用 / 常用。 EN: Dropdown candidate: current cap / recent / common."""
    mhz: int
    kind: str


def build_presets(cap_mhz, recent: Iterable = ()) -> list:
    """ZH: 生成下拉列表：当前上限 + 最近使用 + 常用值，全部严格 <= 上限；0 上限返回空列表。
    EN: Build dropdown entries: current cap + recent + common, all strictly <= cap; zero cap yields no entries."""
    if isinstance(cap_mhz, bool) or not isinstance(cap_mhz, int) or cap_mhz <= 0:
        return []
    out = [RatePreset(cap_mhz, "cap")]
    seen = {cap_mhz}
    for v in recent or ():
        if isinstance(v, bool) or not isinstance(v, int) or v <= 0 or v > cap_mhz or v in seen:
            continue
        out.append(RatePreset(v, "recent"))
        seen.add(v)
    for v in COMMON_RATE_MHZ:
        if v <= cap_mhz and v not in seen:
            out.append(RatePreset(v, "common"))
            seen.add(v)
    return out


def clamp_rate_mhz(mhz, cap_mhz) -> int:
    """ZH: 将速率夹到 [0.001 Hz, 上限]；上限 <=0 时返回 0（禁止连续）。
    EN: Clamp a rate to [0.001 Hz, cap]; return 0 when cap <= 0 (continuous forbidden)."""
    if isinstance(cap_mhz, bool) or not isinstance(cap_mhz, int) or cap_mhz <= 0:
        return 0
    try:
        val = int(mhz)
    except Exception:
        val = cap_mhz
    return max(MIN_CONTINUOUS_MHZ, min(cap_mhz, val))


def step_rate_mhz(current_mhz, delta_mhz: int, cap_mhz) -> int:
    """ZH: 键盘步进后夹到能力范围；无有效上限返回 0。 EN: Keyboard step clamped to capability; 0 without a positive cap."""
    if isinstance(cap_mhz, bool) or not isinstance(cap_mhz, int) or cap_mhz <= 0:
        return 0
    if isinstance(current_mhz, bool) or not isinstance(current_mhz, int) or current_mhz <= 0:
        current_mhz = cap_mhz
    return clamp_rate_mhz(current_mhz + int(delta_mhz), cap_mhz)


# ---------------------------------------------------------------------------
# Capability | ZH: 能力判定（engine 与 UI 共用唯一实现）
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class RateCapability:
    """ZH: 当前实际控制口 + 最新 INFO 的连续/单次能力快照。engine 与 UI 共同使用。

    EN: Continuous/single capability snapshot from the actual control port and latest INFO,
    shared by engine and UI.
    """
    ok: bool
    continuous_ok: bool
    single_ok: bool
    rate_required: bool
    status: str
    reason_key: str = ""
    params: dict = field(default_factory=dict)
    limit_mhz: int = 0
    limit_source: str = ""
    mode: int = 2
    direction: int = 1
    single: bool = False
    role: Optional[int] = None
    source: str = ""
    port_id: str = ""
    info_serial: int = 0
    generation: int = 0
    boot: Optional[int] = None
    info_max_acq: int = 0
    info_max_port: int = 0
    mode_limit_mhz: int = 0
    bidir_limit_mhz: Optional[int] = None

    def as_dict(self) -> dict:
        return asdict(self)


def _reason_key_for_status(status: str) -> str:
    return {
        "no_board": "ui.rate.reason.no_board",
        "no_handshake": "ui.rate.reason.no_handshake",
        "conflict": "ui.rate.reason.conflict",
        "readonly": "ui.rate.reason.readonly",
        "not_controllable": "ui.rate.reason.not_controllable",
        "continuous_disabled": "ui.rate.reason.continuous_disabled",
        "single_unsupported": "ui.rate.reason.single_unsupported",
        "zero_limit": "ui.rate.reason.zero_limit",
        "mode_unsupported": "ui.rate.reason.mode_unsupported",
        "direction_unsupported": "ui.rate.reason.direction_unsupported",
    }.get(status, "ui.rate.reason.not_controllable")


_LIMIT_PRIORITY = ("bidir", "mode", "max_port", "max_acq")


def evaluate_capability(*, info, controllable: bool = True, conflict: str = "",
                        readonly_reason: str = "", mode: int = 2, direction: int = 1,
                        single: bool = False, source: str = "", role: Optional[int] = None,
                        port_id: str = "", info_serial: int = 0, generation: int = 0,
                        boot: Optional[int] = None, board_present: bool = True,
                        external: bool = False) -> RateCapability:
    """ZH: 依据实际控制口和最新 INFO 判定连续/单次能力；任何上限为 0 均禁止连续（不跳过 0）。

    规则：max_acq、max_port、mode_table、bidir 各方向限制共同约束；缺 mode_table 的旧 model=1
    仅开放 P2（协议兼容）；未握手/冲突/只读/未知模式方向不可开始；单次仅看 caps.bit0 与模式/方向
    声明，不要求连续上限非零，但同样受冲突/只读限制。

    EN: Evaluate continuous/single capability from the actual control port and latest INFO; any zero
    limit forbids continuous capture (never skipped). max_acq, max_port, mode_table and per-direction
    bidir limits all constrain; legacy model=1 without a mode table opens only P2; unhandshaken,
    conflicting, read-only or unknown mode/direction combinations cannot start; single checks caps.bit0
    plus mode/direction declaration (not a positive continuous limit), still blocked by conflict/read-only.
    """
    base = dict(mode=int(mode or 0), direction=int(direction or 0), single=bool(single),
                role=role, source=str(source or ""), port_id=str(port_id or ""),
                info_serial=int(info_serial or 0), generation=int(generation or 0), boot=boot)
    if not board_present:
        return RateCapability(ok=False, continuous_ok=False, single_ok=False, rate_required=not single,
                              status="no_board", reason_key=_reason_key_for_status("no_board"), **base)
    if info is None:
        return RateCapability(ok=False, continuous_ok=False, single_ok=False, rate_required=not single,
                              status="no_handshake", reason_key=_reason_key_for_status("no_handshake"), **base)
    role_eff = role if role is not None else getattr(info, "role", None)
    boot_eff = boot if boot is not None else getattr(info, "boot", None)
    base.update(role=role_eff, boot=boot_eff,
                info_max_acq=int(getattr(info, "max_acq", 0) or 0),
                info_max_port=int(getattr(info, "max_port", 0) or 0))
    if not controllable or conflict or readonly_reason:
        if conflict:
            status, key, params = "conflict", _reason_key_for_status("conflict"), {}
        elif readonly_reason:
            status, key, params = "readonly", _reason_key_for_status("readonly"), {"reason": str(readonly_reason)}
        else:
            status, key, params = "not_controllable", _reason_key_for_status("not_controllable"), {}
        return RateCapability(ok=False, continuous_ok=False, single_ok=False, rate_required=not single,
                              status=status, reason_key=key, params=params, **base)
    max_acq = int(getattr(info, "max_acq", 0) or 0)
    max_port = int(getattr(info, "max_port", 0) or 0)
    bidir = getattr(info, "bidir", None)
    mode_table = tuple(getattr(info, "mode_table", ()) or ())
    model = int(getattr(info, "model", 0) or 0)
    md = int(mode)
    dr = int(direction)
    declared = False
    single_declared = False
    status = "ok"
    reason_key = ""
    params: dict = {}
    mode_limit: Optional[int] = None
    bidir_limit: Optional[int] = None
    limits: list[tuple[str, int]] = []
    if bidir is not None:
        try:
            supports = bool(bidir.supports(dr))
        except Exception:
            supports = False
        lim = None
        if dr in (P.DIR_FWD, P.DIR_REV) and supports:
            try:
                lim = bidir.limit(md, dr)
            except Exception:
                lim = None
        if lim is None:
            if dr not in (P.DIR_FWD, P.DIR_REV) or not supports:
                status, reason_key = "direction_unsupported", _reason_key_for_status("direction_unsupported")
            else:
                status, reason_key = "mode_unsupported", _reason_key_for_status("mode_unsupported")
        else:
            declared = True
            single_declared = True
            bidir_limit = int(lim)
            mode_limit = int(lim)
            limits = [("max_acq", max_acq), ("max_port", max_port), ("bidir", int(lim))]
    elif dr != P.DIR_FWD:
        status, reason_key = "direction_unsupported", _reason_key_for_status("direction_unsupported")
    elif mode_table:
        lookup = {int(m): int(v) for m, v in mode_table}
        if md not in lookup:
            status, reason_key = "mode_unsupported", _reason_key_for_status("mode_unsupported")
        elif lookup[md] <= 0:
            declared = True
            mode_limit = int(lookup[md])
            limits = [("max_acq", max_acq), ("max_port", max_port), ("mode", int(lookup[md]))]
        else:
            declared = True
            single_declared = True
            mode_limit = int(lookup[md])
            limits = [("max_acq", max_acq), ("max_port", max_port), ("mode", int(lookup[md]))]
    elif model == 1 and md == P.MODE_P2:
        declared = True
        single_declared = True
        mode_limit = min(max_acq, max_port) if max_acq > 0 and max_port > 0 else 0
        limits = [("max_acq", max_acq), ("max_port", max_port)]
    elif model == 1:
        status, reason_key = "mode_unsupported", _reason_key_for_status("mode_unsupported")
    elif external and md == P.MODE_P2:
        declared = True
        single_declared = True
        mode_limit = min(max_acq, max_port) if max_acq > 0 and max_port > 0 else 0
        limits = [("max_acq", max_acq), ("max_port", max_port)]
    else:
        status, reason_key = "mode_unsupported", _reason_key_for_status("mode_unsupported")
    # ZH: 声明是否存在（模式/方向是否被通告）与连续上限分开，单次仅依赖前者 + caps.bit0。
    # EN: Declaration (mode/direction announced) is tracked separately from the continuous limit; single only needs the former + caps.bit0.
    can_single = bool(single_declared and bool(getattr(info, "cap_single", False)))
    cap_cont = getattr(info, "cap_continuous", None)
    if cap_cont is None:
        cap_cont = bool(int(getattr(info, "caps", 0) or 0) & P.CAP_CONTINUOUS)
    continuous_ok = False
    limit_mhz = 0
    limit_source = ""
    single_ok = bool(can_single)
    final_status = status
    final_reason = reason_key
    final_params = params
    if declared and status == "ok" and not cap_cont:
        final_status = "continuous_disabled"
        final_reason = _reason_key_for_status("continuous_disabled")
        final_params = {}
    elif declared and status == "ok":
        zero_names = [name for name, val in limits if int(val) <= 0]
        if zero_names:
            final_status = "zero_limit"
            final_reason = _reason_key_for_status("zero_limit")
            # ZH: 零上限来源取最具体者（mode/bidir 优先于通用字段）。 EN: Prefer specific mode/bidir source over generic fields.
            zero_source = "max_acq"
            for cand in _LIMIT_PRIORITY:
                if cand in zero_names:
                    zero_source = cand
                    break
            final_params = {"source": zero_source}
            limit_source = zero_source
        else:
            cap = min(int(val) for _, val in limits)
            continuous_ok = True
            limit_mhz = int(cap)
            for cand in _LIMIT_PRIORITY:
                if any(name == cand and int(val) == cap for name, val in limits):
                    limit_source = cand
                    break
            final_status, final_reason, final_params = "ok", "", {}
    if single:
        if not can_single:
            single_ok = False
            if final_status in ("ok", "zero_limit"):
                final_status = "single_unsupported"
                final_reason = _reason_key_for_status("single_unsupported")
                final_params = {}
        else:
            single_ok = True
            final_status, final_reason, final_params = "ok", "", {}
    else:
        if final_status == "ok" and not continuous_ok:
            final_status, final_reason = "continuous_disabled", _reason_key_for_status("continuous_disabled")
    ok = bool(single_ok if single else continuous_ok)
    cap_dc = {
        "ok": ok, "continuous_ok": continuous_ok, "single_ok": single_ok,
        "rate_required": not single, "status": final_status, "reason_key": final_reason,
        "params": final_params, "limit_mhz": limit_mhz, "limit_source": limit_source,
        "mode_limit_mhz": int(mode_limit) if mode_limit is not None else 0,
        "bidir_limit_mhz": bidir_limit,
    }
    cap_dc.update(base)
    return RateCapability(**cap_dc)


def validate_rate_request(mhz, capability: RateCapability, *, single: bool = False) -> "RateValidation":
    """ZH: 用同一能力快照校验请求值；engine 开始/换速与 UI 共用。单次忽略速率并返回 effective_mhz=0。

    EN: Validate a requested value against the shared capability snapshot; used by engine start/rate-change
    and UI. Single ignores the rate and returns effective_mhz=0.
    """
    cap = capability
    base = dict(requested_mhz=mhz if isinstance(mhz, int) and not isinstance(mhz, bool) else 0,
                limit_mhz=int(cap.limit_mhz), limit_source=cap.limit_source, capability=cap)
    if single:
        if cap.single_ok:
            return RateValidation(ok=True, code="single_ignored", message_key="", params={},
                                  effective_mhz=0, **base)
        code = cap.status if cap.status not in ("ok", "zero_limit", "continuous_disabled") else "single_unsupported"
        key = cap.reason_key or _reason_key_for_status("single_unsupported")
        if code == "single_unsupported":
            key = _reason_key_for_status("single_unsupported")
        return RateValidation(ok=False, code=code, message_key=key, params=dict(cap.params),
                              effective_mhz=0, **base)
    if not cap.continuous_ok:
        code = cap.status
        key = cap.reason_key or _reason_key_for_status(code)
        return RateValidation(ok=False, code=code, message_key=key, params=dict(cap.params),
                              effective_mhz=0, **base)
    if isinstance(mhz, bool) or not isinstance(mhz, int):
        return RateValidation(ok=False, code="not_int", message_key=RATE_ERROR_KEYS["not_int"],
                              params={}, effective_mhz=0, **base)
    if mhz < 0:
        return RateValidation(ok=False, code="negative", message_key=RATE_ERROR_KEYS["negative"],
                              params={}, effective_mhz=0, **base)
    if mhz == 0:
        return RateValidation(ok=False, code="zero", message_key=RATE_ERROR_KEYS["zero"],
                              params={}, effective_mhz=0, **base)
    if mhz > PROTOCOL_MAX_MHZ:
        return RateValidation(ok=False, code="out_of_range", message_key=RATE_ERROR_KEYS["out_of_range"],
                              params={}, effective_mhz=0, **base)
    if mhz > cap.limit_mhz:
        return RateValidation(ok=False, code="over_limit", message_key=RATE_ERROR_KEYS["over_limit"],
                              params={"requested": format_mhz(mhz), "cap": format_mhz(cap.limit_mhz),
                                      "requested_mhz": mhz, "cap_mhz": cap.limit_mhz},
                              effective_mhz=0, **base)
    return RateValidation(ok=True, code="ok", message_key="", params={}, effective_mhz=mhz, **base)


@dataclass(frozen=True)
class RateValidation:
    """ZH: 请求值校验结果（含能力快照与错误码/消息键）。 EN: Request validation result (with capability snapshot and error code/message key)."""
    ok: bool
    code: str
    message_key: str
    params: dict
    requested_mhz: int
    effective_mhz: int
    limit_mhz: int
    limit_source: str
    capability: RateCapability

    def as_dict(self) -> dict:
        out = asdict(self)
        out["capability"] = self.capability.as_dict()
        return out


# ---------------------------------------------------------------------------
# Timer model | ZH: 定时模型预览（只用于预览；真实速率始终以 ACK 为准）
# ---------------------------------------------------------------------------
L1_TIMER_TICKS_PER_FRAME = 24
L1_MODE_TICK_US = {P.MODE_B: 80, P.MODE_P2: 80, P.MODE_F: 41}  # ZH: 候选 L1 固件 fw_core.h。 EN: candidate L1 firmware fw_core.h.


def l1_compute_actual_mhz(mode: int, requested_mhz: int, *,
                          tick_us: Optional[int] = None,
                          ticks_per_frame: int = L1_TIMER_TICKS_PER_FRAME) -> tuple:
    """ZH: 与候选固件 fw_core.c::fw_core_compute_actual_mhz 相同的整数算法，返回 (actual_mhz, ticks)。

    仅用于 L1 V1-mini 80/41 µs tick 模型预览；绝不用于修改 ACK 或伪装板端调速。
    EN: Same integer algorithm as candidate firmware fw_core.c::fw_core_compute_actual_mhz,
    returning (actual_mhz, ticks). Preview only; never used to alter ACKs or fake board tuning.
    """
    tick = int(L1_MODE_TICK_US.get(int(mode), 0) if tick_us is None else tick_us)
    req = int(requested_mhz) if isinstance(requested_mhz, int) and not isinstance(requested_mhz, bool) else 0
    if tick <= 0 or req <= 0 or int(ticks_per_frame) <= 0:
        return 0, 0
    denom = req * tick
    if denom <= 0:
        return 0, 0
    n = 1_000_000_000 // denom
    if n < int(ticks_per_frame):
        n = int(ticks_per_frame)
    actual = 1_000_000_000 // (n * tick)
    if actual > req:
        n += 1
        actual = 1_000_000_000 // (n * tick)
    if actual <= 0:
        return 0, 0
    return int(actual), int(n)


@dataclass(frozen=True)
class TimerModel:
    """ZH: 已可靠识别的定时模型（或模拟直通）。EN: Reliably identified timer model (or simulator passthrough)."""
    kind: str                       # l1_v1mini | sim_passthrough
    tick_us: int = 0
    ticks_per_frame: int = 0
    mode: int = 0
    fw_version: str = ""
    hw_revision: str = ""
    source: str = ""                # real | sim | sim_preview
    model_label: str = ""

    @property
    def quantized(self) -> bool:
        return self.kind == "l1_v1mini" and self.tick_us > 0 and self.ticks_per_frame > 0

    def preview(self, mhz) -> Optional[dict]:
        """ZH: 返回请求 -> 预计 ACK 的结构化预览；未知/非法返回 None。 EN: Structured request -> expected-ACK preview; None if unknown/invalid."""
        if isinstance(mhz, bool) or not isinstance(mhz, int) or mhz <= 0:
            return None
        if self.kind == "sim_passthrough":
            return {"kind": self.kind, "requested_mhz": mhz, "expected_ack_mhz": mhz,
                    "quantized": False, "ticks": 0, "tick_us": 0,
                    "fw_version": self.fw_version, "hw_revision": self.hw_revision,
                    "mode": self.mode, "source": self.source}
        if self.kind == "l1_v1mini":
            actual, ticks = l1_compute_actual_mhz(self.mode, mhz, tick_us=self.tick_us,
                                                 ticks_per_frame=self.ticks_per_frame)
            if actual <= 0:
                return None
            return {"kind": self.kind, "requested_mhz": mhz, "expected_ack_mhz": actual,
                    "quantized": actual != mhz, "ticks": ticks, "tick_us": self.tick_us,
                    "fw_version": self.fw_version, "hw_revision": self.hw_revision,
                    "mode": self.mode, "source": self.source}
        return None

    def preview_ack(self, mhz) -> Optional[int]:
        """ZH: 预计 ACK 值（mHz）；未知模型返回 None。 EN: Expected ACK mHz; None for unknown models."""
        p = self.preview(mhz)
        return None if p is None else int(p["expected_ack_mhz"])

    def neighbors(self, mhz, span: int = 2) -> list:
        """ZH: 邻近可实现值（按当前模式定时模型，降序）；模拟直通/未知模型为空。
        EN: Nearby achievable values under the current mode timer model (descending); empty for simulator passthrough/unknown."""
        if not self.quantized or isinstance(mhz, bool) or not isinstance(mhz, int) or mhz <= 0:
            return []
        actual, ticks = l1_compute_actual_mhz(self.mode, mhz, tick_us=self.tick_us,
                                             ticks_per_frame=self.ticks_per_frame)
        if ticks <= 0:
            return []
        out = []
        seen = {actual}
        lo = max(int(self.ticks_per_frame), int(ticks) - max(0, int(span)))
        hi = int(ticks) + max(0, int(span))
        for n in range(lo, hi + 1):
            v = 1_000_000_000 // (n * self.tick_us)
            if v > 0 and v not in seen:
                out.append(int(v))
                seen.add(v)
        out.sort(reverse=True)
        return out

    def as_dict(self) -> dict:
        d = asdict(self)
        d["quantized"] = self.quantized
        return d


def detect_timer_model(info, *, source: str = "", mode: int = P.MODE_P2,
                       sim_preview: bool = False) -> Optional[TimerModel]:
    """ZH: 仅在证据可靠时识别 L1 V1-mini 候选固件定时模型；模拟板默认按请求值 ACK（直通）。

    可靠证据：model=1、12×12、fmt=1、map_id=1、硬件版本 V1-mini、合法 SemVer 应用版本、
    protocol minor>=1，且 mode 属于候选固件 tick 表（B/P2=80 µs，F=41 µs，24 tick/帧）。
    模拟来源默认返回 sim_passthrough；sim_preview=True 才额外返回同一 L1 模型供“模拟 L1 定时器”
    预览，模拟器实际仍按请求值 ACK。任何情况下预览都不替代板端 ACK，也不构成产品保证。

    EN: Identify the L1 V1-mini candidate-firmware timer model only on reliable evidence; simulators
    default to passthrough (ACK requested value). Evidence: model=1, 12x12, fmt=1, map_id=1,
    hw V1-mini, valid SemVer app version, protocol minor>=1 and mode in the candidate tick table
    (B/P2=80 us, F=41 us, 24 ticks/frame). For source=="sim" the default is sim_passthrough;
    sim_preview=True additionally returns the L1 model for an optional simulator preview while the
    simulator still ACKs the requested value. Preview never replaces board ACK or guarantees hardware.
    """
    src = str(source or "").strip().lower()
    if src == "sim" and not sim_preview:
        return TimerModel(kind="sim_passthrough", mode=int(mode or 0), source="sim",
                          fw_version=str(getattr(info, "app_version", "") or "") if info is not None else "",
                          hw_revision=str(getattr(info, "hw_revision", "") or "") if info is not None else "")
    if info is None:
        return None
    if src not in ("", "sim", "serial", "real"):
        return None
    try:
        if int(getattr(info, "model", 0) or 0) != 1:
            return None
        if int(getattr(info, "rows", 0) or 0) != 12 or int(getattr(info, "cols", 0) or 0) != 12:
            return None
        if int(getattr(info, "fmt", 0) or 0) != 1 or int(getattr(info, "map_id", 0) or 0) != 1:
            return None
        if int(getattr(info, "minor", 0) or 0) < 1:
            return None
        hw = str(getattr(info, "hw_revision", "") or "")
        app = str(getattr(info, "app_version", "") or "")
        sem = getattr(info, "app_semver", None) or parse_semver(app)
        if hw != "V1-mini" or not app or sem is None:
            return None
        tick = L1_MODE_TICK_US.get(int(mode))
        if not tick:
            return None
    except Exception:
        return None
    is_sim_preview = src == "sim"
    return TimerModel(kind="l1_v1mini", tick_us=int(tick), ticks_per_frame=L1_TIMER_TICKS_PER_FRAME,
                      mode=int(mode), fw_version=app, hw_revision=hw,
                      source="sim_preview" if is_sim_preview else "real",
                      model_label="L1 V1-mini candidate")


# ---------------------------------------------------------------------------
# Preferences | ZH: 偏好键与存储（稳定身份 + 接口 + 模式 + 方向；绝不含 COM）
# ---------------------------------------------------------------------------
_STABLE_SOURCES = ("sim", "serial")
_UID_RE = re.compile(r"^[0-9A-F]{24}$")


def is_valid_uid_hex(uid_hex: str) -> bool:
    """ZH: 12 字节 UID 的 24 位十六进制（拒绝全 0/全 FF）。 EN: 24-char hex of a 12-byte UID (rejects all-zero/all-FF)."""
    if not isinstance(uid_hex, str) or not _UID_RE.match(uid_hex):
        return False
    return uid_hex not in ("0" * 24, "F" * 24)


def preference_key(*, source: str, model: int, uid_hex: str, role: int, mode: int,
                   direction: int) -> Optional[str]:
    """ZH: 稳定偏好键：source|model|UIDHEX|role|mode|direction；信息不足/来源未知返回 None（仅本会话）。
    EN: Stable preference key: source|model|UIDHEX|role|mode|direction; None when identity is insufficient (session only)."""
    src = str(source or "").strip().lower()
    if src not in _STABLE_SOURCES:
        return None
    try:
        md = int(model)
        rl = int(role)
        mo = int(mode)
        dr = int(direction)
    except Exception:
        return None
    if md <= 0 or rl not in (P.ROLE_USB, P.ROLE_UART) or mo <= 0 or dr not in (P.DIR_FWD, P.DIR_REV):
        return None
    uid_hex = str(uid_hex or "").upper()
    if not is_valid_uid_hex(uid_hex):
        return None
    return f"{src}|{md}|{uid_hex}|{rl}|{mo}|{dr}"


def preference_key_for_info(info, *, source: str, role: Optional[int] = None,
                            mode: int = P.MODE_P2, direction: int = P.DIR_FWD) -> Optional[str]:
    """ZH: 由实际 INFO 构造稳定键；要求端口角色与 INFO.role 一致。绝不使用端口路径/COM。
    EN: Build a stable key from actual INFO; requires the port role to match INFO.role and never uses a port path/COM."""
    if info is None:
        return None
    rl = int(role if role is not None else getattr(info, "role", 0) or 0)
    if rl != int(getattr(info, "role", 0) or 0):
        return None
    uid_hex = str(getattr(info, "uid_hex", "") or "")
    if not uid_hex:
        try:
            uid_hex = bytes(getattr(info, "uid", b"")).hex().upper()
        except Exception:
            uid_hex = ""
    return preference_key(source=source, model=int(getattr(info, "model", 0) or 0),
                          uid_hex=uid_hex, role=rl, mode=mode, direction=direction)


def is_valid_preference_key(key) -> bool:
    """ZH: 校验持久化稳定键格式；含端口/COM 等无法解析的键一律拒绝。 EN: Validate a persisted stable key; keys with ports/COM or bad shape are rejected."""
    if not isinstance(key, str):
        return False
    parts = key.split("|")
    if len(parts) != 6:
        return False
    src, model, uid_hex, role, mode, direction = parts
    if src not in _STABLE_SOURCES:
        return False
    if not is_valid_uid_hex(uid_hex):
        return False
    try:
        md, rl, mo, dr = int(model), int(role), int(mode), int(direction)
    except Exception:
        return False
    return md > 0 and rl in (P.ROLE_USB, P.ROLE_UART) and mo > 0 and dr in (P.DIR_FWD, P.DIR_REV)


def _valid_mhz(value) -> Optional[int]:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return int(value) if MIN_CONTINUOUS_MHZ <= value <= PROTOCOL_MAX_MHZ else None


class RatePreferences:
    """ZH: 帧率偏好：稳定键持久化；无可靠身份只存会话内；最近成功请求单独排序，绝不存 ACK 量化值。

    只由 engine 在 START ACK 成功时写入请求值（mhz_req）；失败/取消/ACK 量化值都不会改写偏好。
    会话键（session_key）只进入内存字典，to_dict()/to_json() 永不输出。

    EN: Frame-rate preferences: stable keys persist; no reliable identity stays in-session; recent
    successful requests are ordered separately and a quantised ACK is never stored. Only the engine
    writes the requested value on a successful START ACK; failures, cancellations and quantised
    ACKs never modify preferences. Session keys live in memory only and are never serialised.
    """

    def __init__(self, persisted: Optional[dict] = None, recent: Iterable = (), *,
                 max_recent: int = MAX_RECENT):
        self._prefs: dict[str, int] = {}
        self._session: dict[str, int] = {}
        self._recent: list[int] = []
        self._session_recent: list[int] = []
        self._max_recent = max(1, int(max_recent or MAX_RECENT))
        for k, v in (persisted or {}).items():
            if is_valid_preference_key(k):
                mhz = _valid_mhz(v)
                if mhz is not None:
                    self._prefs[str(k)] = mhz
        for v in recent or ():
            mhz = _valid_mhz(v)
            if mhz is not None and mhz not in self._recent:
                self._recent.append(mhz)
        del self._recent[self._max_recent:]

    @classmethod
    def from_dict(cls, doc) -> "RatePreferences":
        """ZH: 从 JSON 兼容字典恢复；非法键/值/端口键被丢弃。 EN: Restore from a JSON-compatible dict; invalid/port keys and values are dropped."""
        if isinstance(doc, str):
            try:
                doc = json.loads(doc) if doc.strip() else {}
            except Exception:
                doc = {}
        if not isinstance(doc, dict):
            return cls()
        prefs = doc.get("preferences") if isinstance(doc.get("preferences"), dict) else {}
        recent = doc.get("recent") if isinstance(doc.get("recent"), list) else []
        return cls(prefs, recent)

    @classmethod
    def from_json(cls, text) -> "RatePreferences":
        return cls.from_dict(text)

    def to_dict(self) -> dict:
        """ZH: 仅输出稳定键与最近值；不包含任何会话键。 EN: Emit only stable keys and recent values; never session keys."""
        return {"version": PREF_VERSION, "preferences": dict(self._prefs),
                "recent": list(self._recent)}

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, sort_keys=True)

    def lookup(self, stable_key: Optional[str] = None, session_key: Optional[str] = None) -> Optional[int]:
        """ZH: 先查稳定键，再查会话键；无效键忽略。 EN: Look up stable key first, then session key; invalid keys ignored."""
        if stable_key and is_valid_preference_key(stable_key) and stable_key in self._prefs:
            return self._prefs[stable_key]
        if session_key and str(session_key) in self._session:
            return self._session[str(session_key)]
        return None

    def remember_success(self, stable_key: Optional[str], session_key: Optional[str], mhz,
                         *, ack_mhz: Optional[int] = None) -> None:
        """ZH: 记录一次成功 START 的请求值；与会话键/稳定键绑定。ack_mhz 仅作审计，不写入偏好。
        EN: Record one successful START requested value against the stable/session key. ack_mhz is audit-only and never stored."""
        req = _valid_mhz(mhz)
        if req is None:
            return
        if stable_key and is_valid_preference_key(stable_key):
            self._prefs[str(stable_key)] = req
            self._remember_recent(self._recent, req)
        elif session_key:
            key = str(session_key)
            if key:
                self._session[key] = req
                self._remember_recent(self._session_recent, req)

    def _remember_recent(self, target: list, mhz: int) -> None:
        if mhz in target:
            target.remove(mhz)
        target.insert(0, mhz)
        del target[self._max_recent:]

    def recent_values(self) -> list:
        """ZH: 最近成功值（会话新值在前，随后持久化值；去重）。 EN: Recent successful values (session values first, then persisted; deduplicated)."""
        out: list[int] = []
        for v in list(self._session_recent) + list(self._recent):
            if v not in out:
                out.append(v)
        return out[:self._max_recent]

    def persisted_keys(self) -> list:
        return list(self._prefs.keys())

    def session_keys(self) -> list:
        return list(self._session.keys())

    def __len__(self) -> int:
        return len(self._prefs)


# ---------------------------------------------------------------------------
# Watchdogs & statistics | ZH: 慢速看门狗与统计
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class WatchdogPlan:
    """ZH: 数据等待看门狗计划（控制 ACK/PING/移除判据不在此处，保持独立）。
    EN: Data-wait watchdog plan (control ACK/PING/removal criteria stay independent)."""
    period_s: float
    jitter_margin_s: float
    first_frame_s: float
    inter_frame_s: float
    derived_from_ack: bool

    def as_dict(self) -> dict:
        return asdict(self)


def watchdog_plan(mhz_ack, mhz_req=0, *, single: bool = False) -> WatchdogPlan:
    """ZH: 按 ACK 周期 T 与抖动余量计算数据等待：首帧 max(1.5s, 2T+margin)，帧间 max(2s, 3T+margin)。

    margin = max(0.5s, 0.2T)。ACK 缺失时退回请求值；单次/非正速率沿用 1.5s/2.0s。
    例：0.2 Hz（T=5s）-> 首帧 11s、帧间 16s；500 Hz -> 1.5s/2.0s。

    EN: Data waits from ACK period T and jitter margin: first max(1.5s, 2T+margin), inter-frame
    max(2s, 3T+margin), margin = max(0.5s, 0.2T). Falls back to requested rate without ACK; single /
    non-positive rates keep 1.5s/2.0s. Example: 0.2 Hz (T=5s) -> first 11s, inter 16s; 500 Hz -> 1.5s/2.0s.
    """
    def _rate(v):
        return int(v) if isinstance(v, int) and not isinstance(v, bool) and v > 0 else 0
    ack = _rate(mhz_ack)
    req = _rate(mhz_req)
    rate = ack or req
    if single or rate <= 0:
        return WatchdogPlan(0.0, 0.0, 1.5, 2.0, False)
    period = 1000.0 / float(rate)
    margin = max(0.5, 0.2 * period)
    return WatchdogPlan(period_s=period, jitter_margin_s=margin,
                        first_frame_s=max(1.5, 2.0 * period + margin),
                        inter_frame_s=max(2.0, 3.0 * period + margin),
                        derived_from_ack=bool(ack))


@dataclass(frozen=True)
class RateRuntimeStats:
    """ZH: 运行中/停止后的帧率统计。低于 1 Hz 用单调时钟计算距上帧与跨周期实收估算，样本不足标等待下一帧。
    EN: Rate statistics for running/stopped sessions. Below 1 Hz, monotonic time yields since-last-frame and multi-period estimates; insufficient samples report waiting for the next frame."""
    period_s: float
    low_rate: bool
    requested_mhz: int
    confirmed_mhz: int
    frames: int
    frames_last_1s: int
    elapsed_s: float
    since_last_frame_s: Optional[float]
    first_frame_at: Optional[float]
    last_frame_at: Optional[float]
    frame_intervals: int
    spans_observed: float
    estimated_hz: Optional[float]
    received_hz_1s: float
    waiting_next_frame: bool
    first_frame_limit_s: float
    inter_frame_limit_s: float
    long_gap: bool

    def as_dict(self) -> dict:
        return asdict(self)


def slow_rate_stats(*, now: float, started_at: float = 0.0, first_frame_at: Optional[float] = None,
                    last_frame_at: Optional[float] = None, frames: int = 0,
                    mhz_ack: int = 0, mhz_req: int = 0, recent_frames: int = 0,
                    single: bool = False, ended_at: Optional[float] = None) -> RateRuntimeStats:
    """ZH: 构造慢速/常规速率统计；只依赖主机单调时间，不依赖设备 t_us 是否回绕。
    EN: Build slow/normal rate statistics; uses host monotonic time only and never depends on device t_us rollover."""
    ref_now = float(now)
    if ended_at is not None and ended_at >= (last_frame_at or 0.0) and ref_now > ended_at:
        # ZH: 已结束且调用方传 now 更晚时，以 end_at 冻结年龄。 EN: Freeze age at end_at for ended sessions when now is later.
        ref_now = float(ended_at)
    ack = int(mhz_ack) if isinstance(mhz_ack, int) and not isinstance(mhz_ack, bool) and mhz_ack > 0 else 0
    req = int(mhz_req) if isinstance(mhz_req, int) and not isinstance(mhz_req, bool) and mhz_req > 0 else 0
    rate_ref = ack or req
    period = (1000.0 / float(rate_ref)) if (rate_ref > 0 and not single) else 0.0
    low_rate = bool(not single and rate_ref > 0 and rate_ref < MHZ_PER_HZ)
    frames_i = max(0, int(frames or 0))
    started = float(started_at or 0.0)
    elapsed = max(0.0, ref_now - started) if started > 0 else 0.0
    since_last = None
    if last_frame_at is not None:
        since_last = max(0.0, ref_now - float(last_frame_at))
    first_at = float(first_frame_at) if first_frame_at is not None else None
    last_at = float(last_frame_at) if last_frame_at is not None else None
    frame_intervals = 0
    spans = 0.0
    estimated = None
    if frames_i >= 2 and first_at is not None and last_at is not None and last_at > first_at:
        span = last_at - first_at
        estimated = float(frames_i - 1) / span
        frame_intervals = frames_i - 1
        spans = (span / period) if period > 0 else 0.0
    elif frames_i >= 2 and started > 0 and ref_now > started:
        # ZH: 帧时间不可用（旧记录/异常）时退回按会话时长估算。 EN: Fall back to session elapsed when frame timestamps are unavailable.
        estimated = float(frames_i - 1) / max(1e-9, elapsed)
        frame_intervals = frames_i - 1
    waiting = bool(frames_i == 0 or (low_rate and frames_i < 2))
    plan = watchdog_plan(ack, req, single=single)
    long_gap = bool(since_last is not None and plan.inter_frame_s > 0 and since_last > plan.inter_frame_s)
    return RateRuntimeStats(
        period_s=float(period), low_rate=low_rate, requested_mhz=req, confirmed_mhz=ack,
        frames=frames_i, frames_last_1s=max(0, int(recent_frames or 0)), elapsed_s=elapsed,
        since_last_frame_s=since_last, first_frame_at=first_at, last_frame_at=last_at,
        frame_intervals=frame_intervals, spans_observed=float(spans),
        estimated_hz=estimated, received_hz_1s=float(max(0, int(recent_frames or 0))),
        waiting_next_frame=waiting, first_frame_limit_s=float(plan.first_frame_s),
        inter_frame_limit_s=float(plan.inter_frame_s), long_gap=long_gap,
    )


def format_since(seconds: Optional[float]) -> str:
    """ZH: 距上帧时长的稳定短格式（不丢有效小数）：<1s 用 ms，否则 s。 EN: Stable short age format: ms under 1 s, seconds otherwise."""
    if seconds is None:
        return "—"
    try:
        val = max(0.0, float(seconds))
    except Exception:
        return "—"
    if val < 1.0:
        return f"{val * 1000.0:.0f} ms"
    return f"{val:.2f} s"


__all__ = [
    "MHZ_PER_HZ", "PROTOCOL_RESOLUTION_MHZ", "PROTOCOL_MAX_MHZ", "MIN_CONTINUOUS_MHZ",
    "DEFAULT_RATE_MHZ", "COMMON_RATE_MHZ", "RATE_ERROR_KEYS", "RateInputError",
    "decimal_separator", "parse_rate_text", "format_mhz", "format_hz",
    "frame_period_seconds", "format_frame_period", "RatePreset", "build_presets",
    "clamp_rate_mhz", "step_rate_mhz", "RateCapability", "evaluate_capability",
    "validate_rate_request", "RateValidation", "l1_compute_actual_mhz", "TimerModel",
    "detect_timer_model", "is_valid_uid_hex", "preference_key", "preference_key_for_info",
    "is_valid_preference_key", "RatePreferences", "WatchdogPlan", "watchdog_plan",
    "RateRuntimeStats", "slow_rate_stats", "format_since", "RATE_CHANGE_ACTIVE_PHASES",
    "RATE_CHANGE_FINAL_PHASES", "L1_TIMER_TICKS_PER_FRAME", "L1_MODE_TICK_US",
]
