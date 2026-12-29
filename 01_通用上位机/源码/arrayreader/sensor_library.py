"""ZH: 传感器器件库服务：每器件一份带 schema_version 的 JSON，包含稳定 UUID、名称、可选元数据、
修订集合（原单位与规范化 Ω/kPa 点、方向、插值方法、范围与数据摘要）、默认修订、归档状态。
   保存实际点数据；来源文件移动/删除后仍可用；原子替换前做严格校验；多实例写入做乐观并发冲突检测；
   损坏单条跳过且不影响其他器件；归档/删除保护通过引用查询实现；单器件 JSON 导入导出不携带用户目录；
   保存器件与绑定板卡分离，默认不静默绑定，仅记录上次选择供用户明确确认沿用。
   不使用 pickle、不执行文件中的任何代码，只用严格 JSON。

EN: Sensor device library service: one schema_version JSON per device with a stable UUID, name,
optional metadata, revisions (original units and normalised Ω/kPa points, direction, interpolation
method, range and data digest), default revision and archive state.
   Actual point data is stored; source files may move or disappear. Strict validation precedes an
   atomic replace; writes use optimistic concurrency so two instances detect stale edits; a corrupt
   device file is skipped without hiding the rest; archive/delete protection uses reference queries;
   single-device JSON export/import never carries user directories. Saving a device and binding a
   board are separate actions: nothing is bound silently, only a last-used hint is recorded for the
   user to confirm explicitly. No pickle and no code from imported files; strict JSON only.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import re
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from .i18n import tr as _tr


def _t(key: str, /, **params) -> str:
    """ZH: 返回纯 str：库数据、快照、错误与提示不携带 i18n 的 _Translated 包装，便于 deepcopy/JSON 序列化。
    EN: Return a plain str: library data, snapshots, errors and hints never carry i18n's _Translated wrapper, keeping deepcopy/JSON serialization safe.
    """
    return str(_tr(key, **params))
from .calibration import (CalibrationError, Curve, UnitError, detect_unit,
                          parse_calibration, pressure_for_resistance, save_curve_csv)

DEVICE_SCHEMA_VERSION = 1
STATE_SCHEMA_VERSION = 1
DEVICE_KIND = "arrayreader.sensor.device"
EXPORT_ENVELOPE_KIND = "arrayreader.sensor.device_export"
STATE_KIND = "arrayreader.sensor.library_state"

UNIT_R = "Ω"
UNIT_P = "kPa"
METHODS = ("pchip", "linear")
DIRECTIONS = ("load", "unload", "unspecified", "other")

MAX_DEVICE_FILE_BYTES = 4 * 1024 * 1024
MAX_EXPORT_BYTES = MAX_DEVICE_FILE_BYTES + 128 * 1024
MAX_STATE_FILE_BYTES = 512 * 1024
MAX_REVISIONS = 200
MAX_POINTS_PER_REVISION = 20000
MAX_NAME_LENGTH = 200
MAX_LABEL_LENGTH = 120
MAX_TAGS = 32
MAX_TAG_LENGTH = 40
MAX_NOTES_LENGTH = 4000
MAX_ARRAY_SIDE = 4096
MAX_RECENT = 50
MAX_TEXT_FIELD = 200

_UNSET = object()

# --------------------------------------------------------------------------- 12 profile constants | ZH: 12 传感器档案常量
PROFILE_VERSION = 1
SHORT_CODE_MAX = 24
MAX_COMBOS = 64
BASIS_LEGACY = "legacy_unspecified"
BASIS_RAW_COMBO_WITH_PATH = "raw_combo_with_path"
BASIS_MODEL_PROCESSED = "model_processed"
BASIS_ELEMENT_BODY = "element_body"
BASIS_VALUES = (BASIS_LEGACY, BASIS_RAW_COMBO_WITH_PATH, BASIS_MODEL_PROCESSED, BASIS_ELEMENT_BODY)
PATH_COORDINATES = ("sensor", "board_channel")
PATH_STATUSES = ("unknown", "measured", "compensation_enabled")
PATH_COMPONENT_KEYS = ("cable_ohm", "adapter_ohm", "contact_ohm", "board_offset_ohm")
COMPONENT_STATES = ("unknown", "measured")
# ZH: 已实现并验证的等效串联补偿模型注册表；首版为空 = 任何“补偿已启用”都会被拒绝。
# EN: Registry of implemented and validated equivalent-series compensation models; empty in this version, so enabling compensation is always refused.
VALIDATED_COMPENSATION_MODELS: dict[str, dict] = {}


# --------------------------------------------------------------------------- errors | ZH: 异常
class SensorLibraryError(Exception):
    """ZH: 传感器库基础异常；所有可读消息已本地化。 EN: Base library error; messages are localised."""

    def __init__(self, message="", **details):
        super().__init__(str(message))
        self.message = str(message)
        for key, value in details.items():
            setattr(self, key, value)


class ValidationError(SensorLibraryError):
    """ZH: 数据校验失败。 EN: Data validation failure."""


class UnsupportedSchemaError(ValidationError):
    """ZH: 未知 schema/格式版本。 EN: Unknown schema/format version."""


class ImportFileError(SensorLibraryError):
    """ZH: 无法读取或解析导入文件。 EN: Import file cannot be read or parsed."""


class DeviceNotFoundError(SensorLibraryError):
    """ZH: 器件不存在。 EN: Device not found."""


class RevisionNotFoundError(SensorLibraryError):
    """ZH: 修订不存在。 EN: Revision not found."""


class DuplicateDeviceIdError(SensorLibraryError):
    """ZH: 重复 UUID 且内容不同，绝不静默覆盖。 EN: Duplicate UUID with different content; never overwritten silently."""


class NameConflictError(SensorLibraryError):
    """ZH: 同名不同数据；由调用方选择新建器件或另存版本。 EN: Same name with different data; caller must choose new device or new revision."""


class ImportResolutionError(SensorLibraryError):
    """ZH: 导入处置（复用/合并）无法执行。 EN: Import resolution (reuse/merge) cannot be performed."""


class DeviceConflictError(SensorLibraryError):
    """ZH: 多实例并发编辑冲突；磁盘已有更新版本。 EN: Concurrent-edit conflict; newer content exists on disk."""


class DeviceReferencedError(SensorLibraryError):
    """ZH: 器件/修订正在被板卡绑定引用，默认只允许归档或先手动解绑。 EN: Device/revision is referenced by a board binding; archive or unbind first."""


class RevisionReferencedError(DeviceReferencedError):
    """ZH: 修订正在被引用。 EN: Revision is referenced."""


class ConfirmationRequiredError(SensorLibraryError):
    """ZH: 破坏性操作需要显式确认。 EN: Destructive action requires explicit confirmation."""


class LibraryWriteError(SensorLibraryError):
    """ZH: 写入失败；原文件保持不变。 EN: Write failed; previous file remains intact."""


class _NonFiniteError(ValidationError):
    pass


# --------------------------------------------------------------------------- small helpers | ZH: 小工具
def utc_now() -> str:
    "ZH: 当前 UTC ISO 时间。 EN: Current UTC ISO timestamp."
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def new_device_id() -> str:
    "ZH: 生成稳定 UUID 主键。 EN: Generate a stable UUID primary key."
    return str(uuid.uuid4())


def new_revision_id() -> str:
    "ZH: 生成独立修订 ID。 EN: Generate an independent revision id."
    return "rev-" + uuid.uuid4().hex


def default_library_dir() -> Path:
    """ZH: Qt 用户数据目录（与设置、缓存分离）下的 sensor_library；测试可用参数或环境变量覆盖。
    EN: sensor_library under the Qt user data directory (separate from settings and cache); tests may override by argument or env.
    """
    env = os.environ.get("ARRAYREADER_SENSOR_LIBRARY", "").strip()
    if env:
        return Path(env)
    try:
        from PySide6.QtCore import QStandardPaths
        loc = QStandardPaths.writableLocation(QStandardPaths.AppDataLocation)
    except Exception:
        loc = ""
    if loc:
        return Path(loc) / "sensor_library"
    root = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or str(Path.home())
    return Path(root) / "ArrayReader" / "sensor_library"


def _basename(value) -> str:
    "ZH: 只保留文件名，剥离任何用户目录（Windows 与 POSIX 分隔符都处理）。 EN: Keep only the file name, stripping any user directory (Windows and POSIX separators)."
    text = "" if value is None else str(value).strip()
    if not text:
        return ""
    parts = text.replace("\\", "/").rstrip("/").rsplit("/", 1)
    return parts[-1].strip()


def _clean_text(value, *, max_len: int, field_name: str, allow_empty: bool = True) -> str:
    if value is None:
        if allow_empty:
            return ""
        raise ValidationError(_t("sensor.lib.field_required", _0=field_name))
    if not isinstance(value, str):
        raise ValidationError(_t("sensor.lib.field_not_string", _0=field_name))
    text = value.strip()
    if not text and not allow_empty:
        raise ValidationError(_t("sensor.lib.field_required", _0=field_name))
    if len(text) > max_len:
        raise ValidationError(_t("sensor.lib.field_too_long", _0=field_name, _1=max_len))
    return text


def _clean_tags(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (str, bytes)) or not isinstance(value, (list, tuple)):
        raise ValidationError(_t("sensor.lib.field_not_string", _0="tags"))
    out: list[str] = []
    for item in value:
        if not isinstance(item, str):
            raise ValidationError(_t("sensor.lib.field_not_string", _0="tags"))
        text = item.strip()
        if not text:
            continue
        if len(text) > MAX_TAG_LENGTH:
            raise ValidationError(_t("sensor.lib.field_too_long", _0="tags", _1=MAX_TAG_LENGTH))
        if text not in out:
            out.append(text)
    if len(out) > MAX_TAGS:
        raise ValidationError(_t("sensor.lib.too_many_tags", _0=MAX_TAGS))
    return out


# --------------------------------------------------------------------------- 12 profile field validators | ZH: 12 档案字段校验
_SHORT_CODE_BAD = " \t\r\n/\\:;*?\"<>|"


def _clean_short_code(value, *, allow_empty: bool = True) -> str:
    """ZH: 稳定短号（贴纸号 S01 等）：允许字母/数字/中文/._-，禁止空白与路径保留字符；不是主键。 EN: Stable short code (sticker code such as S01): letters/digits/CJK/._- only, no whitespace or path reserve chars; never a primary key."""
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise ValidationError(_t("sensor.profile.short_code_invalid", _0=str(value)))
    text = value.strip()
    if not text:
        if allow_empty:
            return ""
        raise ValidationError(_t("sensor.profile.short_code_invalid", _0=""))
    if len(text) > SHORT_CODE_MAX or any(ch in _SHORT_CODE_BAD or ord(ch) < 32 for ch in text):
        raise ValidationError(_t("sensor.profile.short_code_invalid", _0=text))
    return text


def _finite_num(value, field: str, *, allow_none: bool = False, min_value: float | None = 0.0) -> float | None:
    if value is None:
        if allow_none:
            return None
        raise ValidationError(_t("sensor.profile.number_required", _0=field))
    if not _is_number(value):
        raise ValidationError(_t("sensor.profile.number_invalid", _0=field, _1=str(value)))
    num = float(value)
    if not math.isfinite(num):
        raise ValidationError(_t("sensor.profile.number_invalid", _0=field, _1=str(value)))
    if min_value is not None and num < min_value:
        raise ValidationError(_t("sensor.profile.number_invalid", _0=field, _1=str(value)))
    return num


def _json_clean_dict(raw, *, field: str, max_bytes: int = 512 * 1024) -> dict:
    if raw is None:
        return {}
    if not isinstance(raw, Mapping):
        raise ValidationError(_t("sensor.profile.object_required", _0=field))
    try:
        text = json.dumps(raw, ensure_ascii=False, allow_nan=False, sort_keys=True)
    except (TypeError, ValueError) as exc:
        raise ValidationError(_t("sensor.profile.object_invalid", _0=field, _1=str(exc))) from exc
    if len(text.encode("utf-8")) > max_bytes:
        raise ValidationError(_t("sensor.profile.object_too_large", _0=field))
    try:
        return json.loads(text)
    except Exception as exc:
        raise ValidationError(_t("sensor.profile.object_invalid", _0=field, _1=str(exc))) from exc


def _clean_conditions(raw, field: str = "conditions") -> dict:
    doc = _json_clean_dict(raw, field=field, max_bytes=32 * 1024)
    if len(doc) > 48:
        raise ValidationError(_t("sensor.profile.object_too_large", _0=field))
    return doc


def _clean_zero_load(raw, *, rows=None, cols=None) -> dict:
    """ZH: R0 无载参考：记录范围/逐点基线、来源/日期/单位/适用条件；仅在显式无压力采集时记录，绝不自动从原始帧相减。 EN: R0 zero-load reference: ranges/per-point baseline, source/date/units/applicability; recorded only on explicit no-pressure acquisition and never auto-subtracted from raw frames."""
    if raw in (None, {}):
        return {}
    if not isinstance(raw, Mapping):
        raise ValidationError(_t("sensor.profile.zero_load_invalid"))
    allowed = {"state", "active_version_id", "versions", "note"}
    versions_in = raw.get("versions") or []
    if not isinstance(versions_in, (list, tuple)):
        raise ValidationError(_t("sensor.profile.zero_load_invalid"))
    if len(versions_in) > 64:
        raise ValidationError(_t("sensor.profile.object_too_large", _0="zero_load"))
    versions = []
    seen_ids = set()
    for idx, item in enumerate(versions_in, start=1):
        if not isinstance(item, Mapping):
            raise ValidationError(_t("sensor.profile.zero_load_invalid"))
        if not bool(item.get("explicit", False)):
            raise ValidationError(_t("sensor.profile.zero_load_explicit_required"))
        vid = _clean_text(item.get("version_id") or "", max_len=120, field_name="zero_load.version_id") or ("z-" + uuid.uuid4().hex)
        if vid in seen_ids:
            raise ValidationError(_t("sensor.profile.duplicate_id", _0=vid))
        seen_ids.add(vid)
        rng_raw = item.get("range_ohm")
        rng = None
        if rng_raw not in (None, [], ()):
            if not isinstance(rng_raw, (list, tuple)) or len(rng_raw) != 2:
                raise ValidationError(_t("sensor.profile.zero_load_invalid"))
            lo = _finite_num(rng_raw[0], "range_ohm.min", min_value=0.0)
            hi = _finite_num(rng_raw[1], "range_ohm.max", min_value=0.0)
            if lo > hi:
                raise ValidationError(_t("sensor.profile.zero_load_invalid"))
            rng = [lo, hi]
        base_in = item.get("baseline") or []
        if not isinstance(base_in, (list, tuple)):
            raise ValidationError(_t("sensor.profile.zero_load_invalid"))
        if len(base_in) > 4096:
            raise ValidationError(_t("sensor.profile.object_too_large", _0="zero_load.baseline"))
        baseline = []
        seen_pts = set()
        for pt in base_in:
            if not isinstance(pt, Mapping):
                raise ValidationError(_t("sensor.profile.zero_load_invalid"))
            sr = pt.get("sensor_row")
            sc = pt.get("sensor_col")
            if isinstance(sr, bool) or not isinstance(sr, int) or isinstance(sc, bool) or not isinstance(sc, int):
                raise ValidationError(_t("sensor.profile.zero_load_invalid"))
            if sr < 1 or sc < 1 or sr > MAX_ARRAY_SIDE or sc > MAX_ARRAY_SIDE:
                raise ValidationError(_t("sensor.profile.zero_load_invalid"))
            if (rows and sr > rows) or (cols and sc > cols):
                raise ValidationError(_t("sensor.profile.zero_load_invalid"))
            if (sr, sc) in seen_pts:
                raise ValidationError(_t("sensor.profile.duplicate_id", _0=f"R{sr}C{sc}"))
            seen_pts.add((sr, sc))
            entry = {"sensor_row": sr, "sensor_col": sc,
                     "r_ohm": _finite_num(pt.get("r_ohm"), "r_ohm", min_value=0.0),
                     "r_min": _finite_num(pt.get("r_min"), "r_min", allow_none=True, min_value=0.0),
                     "r_max": _finite_num(pt.get("r_max"), "r_max", allow_none=True, min_value=0.0)}
            if entry["r_min"] is not None and entry["r_max"] is not None and entry["r_min"] > entry["r_max"]:
                raise ValidationError(_t("sensor.profile.zero_load_invalid"))
            baseline.append(entry)
        entry = {
            "version_id": vid,
            "label": _clean_text(item.get("label") or "", max_len=MAX_LABEL_LENGTH, field_name="zero_load.label"),
            "acquired_utc": _clean_text(item.get("acquired_utc") or "", max_len=40, field_name="zero_load.acquired_utc"),
            "recorded_utc": _clean_text(item.get("recorded_utc") or "", max_len=40, field_name="zero_load.recorded_utc"),
            "source": _clean_text(item.get("source") or "explicit_no_pressure_acquisition", max_len=160, field_name="zero_load.source"),
            "explicit": True,
            "units": "Ω",
            "conditions": _clean_conditions(item.get("conditions"), "zero_load.conditions"),
            "applicability": _clean_text(item.get("applicability") or "", max_len=400, field_name="zero_load.applicability"),
            "note": _clean_text(item.get("note") or "", max_len=MAX_NOTES_LENGTH, field_name="zero_load.note"),
            "overrange": bool(item.get("overrange", False)),
            "range_ohm": rng,
            "baseline": baseline,
            "auto_subtract": False,
        }
        versions.append(entry)
    active = _clean_text(raw.get("active_version_id") or "", max_len=120, field_name="zero_load.active_version_id")
    if versions:
        state = "recorded"
        if active:
            if active not in seen_ids:
                raise ValidationError(_t("sensor.profile.zero_load_invalid"))
        else:
            active = versions[-1]["version_id"]
    else:
        state = "unknown"
        active = ""
    return {"state": state, "active_version_id": active, "versions": versions,
            "note": _clean_text(raw.get("note") or "", max_len=MAX_NOTES_LENGTH, field_name="zero_load.note")}


def _clean_line_resistances(raw, *, rows=None, cols=None) -> dict:
    """ZH: 传感器内部行列线阻（端到端 Ω/测法/引出端）：仅记录，首版无验证模型绝不自动补偿。 EN: Sensor internal row/col line resistances (end-to-end Ω/method/terminals): record only; no validated model in this version, never auto-compensated."""
    if raw in (None, {}):
        return {}
    if not isinstance(raw, Mapping):
        raise ValidationError(_t("sensor.profile.line_r_invalid"))
    out = {
        "unit": "Ω",
        "method": _clean_text(raw.get("method") or "", max_len=160, field_name="line_resistances.method"),
        "terminals": _clean_text(raw.get("terminals") or "", max_len=200, field_name="line_resistances.terminals"),
        "measured_utc": _clean_text(raw.get("measured_utc") or "", max_len=40, field_name="line_resistances.measured_utc"),
        "source": _basename(raw.get("source") or ""),
        "note": _clean_text(raw.get("note") or "", max_len=MAX_NOTES_LENGTH, field_name="line_resistances.note"),
    }
    any_entry = False
    for group, limit in (("rows", rows), ("cols", cols)):
        items_in = raw.get(group) or []
        if not isinstance(items_in, (list, tuple)):
            raise ValidationError(_t("sensor.profile.line_r_invalid"))
        if len(items_in) > MAX_ARRAY_SIDE:
            raise ValidationError(_t("sensor.profile.object_too_large", _0="line_resistances." + group))
        items = []
        seen = set()
        for item in items_in:
            if not isinstance(item, Mapping):
                raise ValidationError(_t("sensor.profile.line_r_invalid"))
            line = item.get("line")
            if isinstance(line, bool) or not isinstance(line, int) or line < 1 or line > MAX_ARRAY_SIDE:
                raise ValidationError(_t("sensor.profile.line_r_line_invalid"))
            if limit and line > limit:
                raise ValidationError(_t("sensor.profile.line_r_line_invalid"))
            if line in seen:
                raise ValidationError(_t("sensor.profile.duplicate_id", _0=f"{group}:{line}"))
            seen.add(line)
            any_entry = True
            items.append({
                "line": line,
                "ohm": _finite_num(item.get("ohm"), "line_resistances.ohm", min_value=0.0),
                "method": _clean_text(item.get("method") or out["method"], max_len=160, field_name="line_resistances.method"),
                "terminals": _clean_text(item.get("terminals") or out["terminals"], max_len=200, field_name="line_resistances.terminals"),
                "note": _clean_text(item.get("note") or "", max_len=400, field_name="line_resistances.note"),
            })
        items.sort(key=lambda e: e["line"])
        out[group] = items
    if not any_entry:
        return {}
    out["state"] = "recorded"
    return out


def _clean_basis(value, *, default: str = BASIS_LEGACY) -> str:
    text = str(value or default).strip()
    if text not in BASIS_VALUES:
        raise ValidationError(_t("sensor.profile.basis_invalid", _0=text))
    return text


def _clean_path(raw) -> dict:
    """ZH: 外部路径参数（线缆/转接/接触/板端偏置）：区分未知、实测（含 0 Ω）与补偿启用；坐标系明确。 EN: External path parameters (cable/adapter/contact/board offset): distinguishes unknown, measured (including 0 Ω) and compensation enabled; coordinate system is explicit."""
    if raw in (None, {}):
        return {"coordinate_system": "sensor", "status": "unknown",
                "components": {k: {"state": "unknown", "value_ohm": None, "source": "", "note": ""} for k in PATH_COMPONENT_KEYS},
                "equivalent_series_ohm": None, "source": "", "measured_utc": "", "note": "", "applicability": {}}
    if not isinstance(raw, Mapping):
        raise ValidationError(_t("sensor.profile.path_invalid"))
    coord = str(raw.get("coordinate_system") or "sensor").strip()
    if coord not in PATH_COORDINATES:
        raise ValidationError(_t("sensor.profile.path_coordinate_invalid", _0=coord))
    comps_in = raw.get("components") or {}
    if not isinstance(comps_in, Mapping):
        raise ValidationError(_t("sensor.profile.path_invalid"))
    unknown_keys = [k for k in comps_in if k not in PATH_COMPONENT_KEYS]
    if unknown_keys:
        raise ValidationError(_t("sensor.profile.path_component_invalid", _0=str(unknown_keys[0])))
    components = {}
    any_measured = False
    for key in PATH_COMPONENT_KEYS:
        item = comps_in.get(key) or {}
        if not isinstance(item, Mapping):
            raise ValidationError(_t("sensor.profile.path_component_invalid", _0=key))
        state = str(item.get("state") or "unknown").strip()
        if state not in COMPONENT_STATES:
            raise ValidationError(_t("sensor.profile.path_component_invalid", _0=key))
        val = item.get("value_ohm")
        if state == "measured":
            val = _finite_num(val, "path." + key, min_value=0.0)
            any_measured = True
        else:
            if val is not None:
                raise ValidationError(_t("sensor.profile.path_component_invalid", _0=key))
        components[key] = {"state": state, "value_ohm": val,
                           "source": _clean_text(item.get("source") or "", max_len=160, field_name="path.source"),
                           "note": _clean_text(item.get("note") or "", max_len=400, field_name="path.note")}
    eq = raw.get("equivalent_series_ohm")
    if eq is not None:
        eq = _finite_num(eq, "equivalent_series_ohm", min_value=0.0)
        any_measured = True
    status = str(raw.get("status") or ("measured" if any_measured else "unknown")).strip()
    if status not in PATH_STATUSES:
        raise ValidationError(_t("sensor.profile.path_state_invalid", _0=status))
    if status == "unknown" and any_measured:
        raise ValidationError(_t("sensor.profile.path_state_invalid", _0=status))
    if status == "measured" and not any_measured:
        raise ValidationError(_t("sensor.profile.path_state_invalid", _0=status))
    return {
        "coordinate_system": coord, "status": status, "components": components,
        "equivalent_series_ohm": eq,
        "source": _basename(raw.get("source") or ""),
        "measured_utc": _clean_text(raw.get("measured_utc") or "", max_len=40, field_name="path.measured_utc"),
        "note": _clean_text(raw.get("note") or "", max_len=MAX_NOTES_LENGTH, field_name="path.note"),
        "applicability": _clean_conditions(raw.get("applicability"), "path.applicability"),
    }


def _clean_compensation(raw, *, path: Mapping | None = None, basis: str | None = None) -> dict:
    """ZH: 补偿开关与模型；只有注册表内已实现并通过验证的模型才能启用，且必须匹配曲线口径；绝不双重扣减。 EN: Compensation switch/model; only implemented, validated registry models can be enabled and must match the curve basis; never double-adjust."""
    if raw in (None, {}):
        comp = {"enabled": False, "model_id": "", "model_version": "", "params": {},
                "basis": BASIS_LEGACY, "note": ""}
    else:
        if not isinstance(raw, Mapping):
            raise ValidationError(_t("sensor.profile.compensation_invalid"))
        enabled = bool(raw.get("enabled", False))
        model_id = _clean_text(raw.get("model_id") or "", max_len=120, field_name="compensation.model_id")
        model_version = _clean_text(raw.get("model_version") or "", max_len=60, field_name="compensation.model_version")
        params = _json_clean_dict(raw.get("params"), field="compensation.params", max_bytes=64 * 1024)
        comp = {"enabled": enabled, "model_id": model_id, "model_version": model_version,
                "params": params,
                "basis": _clean_basis(raw.get("basis") or BASIS_LEGACY),
                "note": _clean_text(raw.get("note") or "", max_len=MAX_NOTES_LENGTH, field_name="compensation.note")}
        if enabled:
            spec = VALIDATED_COMPENSATION_MODELS.get(model_id)
            if not model_id or not spec:
                raise ValidationError(_t("sensor.profile.compensation_enabled_unvalidated", _0=model_id or "?"))
            versions = tuple(spec.get("versions") or ())
            if versions and model_version not in versions:
                raise ValidationError(_t("sensor.profile.compensation_model_unvalidated", _0=model_id, _1=model_version or "?"))
            checker = spec.get("validate")
            if callable(checker):
                try:
                    ok = checker(params)
                except Exception:
                    ok = False
                if ok is False:
                    raise ValidationError(_t("sensor.profile.compensation_model_unvalidated", _0=model_id, _1=model_version or "?"))
    path_doc = path if isinstance(path, Mapping) else {}
    comp_enabled = bool(comp["enabled"])
    if path_doc.get("status") == "compensation_enabled" and not comp_enabled:
        raise ValidationError(_t("sensor.profile.path_state_invalid", _0="compensation_enabled"))
    if comp_enabled:
        if path_doc.get("status") != "compensation_enabled":
            raise ValidationError(_t("sensor.profile.path_state_invalid", _0="compensation_enabled"))
        if comp["basis"] != BASIS_MODEL_PROCESSED:
            raise ValidationError(_t("sensor.profile.compensation_model_unvalidated", _0=comp["model_id"], _1=comp["model_version"]))
        if basis is not None and basis != BASIS_MODEL_PROCESSED:
            raise ValidationError(_t("sensor.profile.compensation_double_adjust"))
    return comp


def _clean_wiring_ref(raw, *, device_id: str = "") -> dict:
    if raw in (None, {}):
        return {"preset_id": "", "preset_version": None, "name": "", "source": "default",
                "adapter": "", "verified_utc": "", "coordinate_system": "sensor",
                "snapshot": None, "confirmed": True, "note": "", "geometry": {}}
    if not isinstance(raw, Mapping):
        raise ValidationError(_t("sensor.profile.wiring_invalid"))
    source = str(raw.get("source") or "default").strip()
    if source not in ("default", "preset", "manual", "swipe", "legacy_default"):
        raise ValidationError(_t("sensor.profile.wiring_invalid"))
    pv = raw.get("preset_version")
    if pv in ("", None):
        pv = None
    elif isinstance(pv, bool):
        raise ValidationError(_t("sensor.profile.wiring_invalid"))
    else:
        try:
            pv = int(pv)
        except (TypeError, ValueError) as exc:
            raise ValidationError(_t("sensor.profile.wiring_invalid")) from exc
        if pv < 0:
            raise ValidationError(_t("sensor.profile.wiring_invalid"))
    snap = raw.get("snapshot")
    if snap is not None:
        snap = _json_clean_dict(snap, field="wiring.snapshot", max_bytes=768 * 1024)
        if not snap:
            snap = None
    geometry = _json_clean_dict(raw.get("geometry"), field="wiring.geometry", max_bytes=256 * 1024)
    coord = str(raw.get("coordinate_system") or "sensor").strip()
    if coord not in PATH_COORDINATES:
        raise ValidationError(_t("sensor.profile.wiring_invalid"))
    return {
        "preset_id": _clean_text(raw.get("preset_id") or "", max_len=120, field_name="wiring.preset_id"),
        "preset_version": pv,
        "name": _clean_text(raw.get("name") or "", max_len=MAX_NAME_LENGTH, field_name="wiring.name"),
        "source": source,
        "adapter": _clean_text(raw.get("adapter") or "", max_len=MAX_TEXT_FIELD, field_name="wiring.adapter"),
        "verified_utc": _clean_text(raw.get("verified_utc") or "", max_len=40, field_name="wiring.verified_utc"),
        "coordinate_system": coord,
        "snapshot": snap,
        "geometry": geometry,
        "confirmed": bool(raw.get("confirmed", source != "swipe")),
        "note": _clean_text(raw.get("note") or "", max_len=MAX_NOTES_LENGTH, field_name="wiring.note"),
    }


def _clean_geometry_ref(raw) -> dict:
    if raw in (None, {}):
        return {}
    doc = _json_clean_dict(raw, field="geometry", max_bytes=512 * 1024)
    for key in ("board_rows", "board_cols", "sensor_rows", "sensor_cols", "mapping_version"):
        if key in doc and doc[key] is not None:
            if isinstance(doc[key], bool) or not isinstance(doc[key], int) or doc[key] < 0:
                raise ValidationError(_t("sensor.profile.object_invalid", _0="geometry", _1=key))
    return doc


def _clean_combo(raw, *, revisions: Iterable[Revision], rows=None, cols=None,
                 now: str = "", combo_id: str = "") -> dict:
    if not isinstance(raw, Mapping):
        raise ValidationError(_t("sensor.profile.combo_invalid"))
    rev_map = {r.revision_id: r for r in revisions}
    rid = raw.get("revision_id")
    rid = "" if rid in (None, "") else str(rid).strip()
    if rid and rid not in rev_map:
        raise ValidationError(_t("sensor.profile.combo_revision_missing", _0=rid))
    rev = rev_map.get(rid)
    expected_basis = rev.resistance_basis if rev is not None else BASIS_LEGACY
    basis_in = raw.get("curve_basis")
    if basis_in in (None, ""):
        curve_basis = expected_basis
    else:
        curve_basis = _clean_basis(basis_in)
        if curve_basis != expected_basis:
            raise ValidationError(_t("sensor.profile.basis_invalid", _0=curve_basis))
    wiring = _clean_wiring_ref(raw.get("wiring"), device_id="")
    geometry = _clean_geometry_ref(raw.get("geometry"))
    path = _clean_path(raw.get("path"))
    compensation = _clean_compensation(raw.get("compensation"), path=path, basis=curve_basis)
    compatibility = _clean_conditions(raw.get("compatibility"), "combo.compatibility")
    cid = _clean_text(combo_id or raw.get("combo_id") or "", max_len=120, field_name="combo_id") or ("combo-" + uuid.uuid4().hex)
    stamp = now or utc_now()
    return {
        "combo_id": cid,
        "name": _clean_text(raw.get("name") or "", max_len=MAX_NAME_LENGTH, field_name="combo.name"),
        "revision_id": rid,
        "curve_basis": curve_basis,
        "wiring": wiring,
        "geometry": geometry,
        "path": path,
        "compensation": compensation,
        "compatibility": compatibility,
        "adapter": _clean_text(raw.get("adapter") or wiring.get("adapter") or "", max_len=MAX_TEXT_FIELD, field_name="combo.adapter"),
        "note": _clean_text(raw.get("note") or "", max_len=MAX_NOTES_LENGTH, field_name="combo.note"),
        "created_utc": _clean_text(raw.get("created_utc") or stamp, max_len=40, field_name="combo.created_utc"),
        "updated_utc": _clean_text(raw.get("updated_utc") or stamp, max_len=40, field_name="combo.updated_utc"),
        "last_used_utc": _clean_text(raw.get("last_used_utc") or "", max_len=40, field_name="combo.last_used_utc"),
    }


def _clean_combos(raw, *, revisions: Iterable[Revision], rows=None, cols=None, now: str = "") -> list[dict]:
    if raw in (None, []):
        return []
    if not isinstance(raw, (list, tuple)):
        raise ValidationError(_t("sensor.profile.combo_invalid"))
    if len(raw) > MAX_COMBOS:
        raise ValidationError(_t("sensor.profile.combo_limit", _0=MAX_COMBOS))
    out = []
    seen = set()
    for item in raw:
        combo = _clean_combo(item, revisions=revisions, rows=rows, cols=cols, now=now)
        if combo["combo_id"] in seen:
            raise ValidationError(_t("sensor.profile.combo_duplicate", _0=combo["combo_id"]))
        seen.add(combo["combo_id"])
        out.append(combo)
    return out


def _combo_signature(combo: Mapping) -> str:
    """ZH: 组合内容签名（忽略时间与 ID），用于导入去重。 EN: Combo content signature (ignores timestamps and ids) for import de-duplication."""
    doc = {k: copy.deepcopy(combo.get(k)) for k in ("name", "revision_id", "curve_basis", "wiring",
                                                    "geometry", "path", "compensation", "compatibility",
                                                    "adapter", "note")}
    return json.dumps(doc, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _clean_array_dim(value, field_name: str):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValidationError(_t("sensor.lib.invalid_array_dim", _0=field_name))
    if value < 1 or value > MAX_ARRAY_SIDE:
        raise ValidationError(_t("sensor.lib.invalid_array_dim", _0=field_name))
    return value


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _reject_constant(token):
    raise _NonFiniteError(_t("sensor.lib.non_finite", _0=str(token)))


def json_loads_strict(text: str):
    "ZH: 严格 JSON：拒绝 NaN/Infinity 常量。 EN: Strict JSON: rejects NaN/Infinity constants."
    try:
        return json.loads(text, parse_constant=_reject_constant)
    except _NonFiniteError:
        raise
    except json.JSONDecodeError:
        raise


def _error_text(exc) -> str:
    msg = str(exc) or type(exc).__name__
    return msg


def _canonical_uuid(value, *, field_name: str = "device_id") -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(_t("sensor.lib.invalid_uuid", _0=str(value)))
    try:
        parsed = uuid.UUID(value.strip())
    except (ValueError, AttributeError, TypeError) as exc:
        raise ValidationError(_t("sensor.lib.invalid_uuid", _0=str(value))) from exc
    return str(parsed)


def _try_canonical_uuid(value) -> str | None:
    try:
        return _canonical_uuid(value)
    except ValidationError:
        return None


def _now_str(now_fn=None) -> str:
    if now_fn is None:
        return utc_now()
    try:
        out = now_fn()
    except Exception:
        return utc_now()
    return str(out) if out else utc_now()


def _app_version() -> str:
    try:
        from .version import APP_VERSION
        return str(APP_VERSION)
    except Exception:
        return ""


# --------------------------------------------------------------------------- directions | ZH: 方向
def direction_code_from_text(value) -> str:
    """ZH: 兼容旧中英文方向文字与稳定枚举：load/unload/unspecified/other。
    EN: Accept legacy Chinese/English direction text and stable enums: load/unload/unspecified/other.
    """
    raw = "" if value is None else str(value).strip()
    low = raw.casefold()
    if low in ("load", "loading", "加载", "升压", "加压", "loading curve"):
        return "load"
    if low in ("unload", "unloading", "卸载", "卸压", "降压", "unloading curve"):
        return "unload"
    if low in ("", "none", "n/a", "na", "-", "—", "unspecified", "unknown", "未标注", "未指定", "无"):
        return "unspecified"
    return "other"


def normalize_direction(value, raw_text=None) -> tuple[str, str]:
    "ZH: 返回 (稳定枚举, 原始文字)；未知非空方向归为 other 并保留原文。 EN: Return (stable enum, raw text); unknown non-empty directions become other with raw text kept."
    text = "" if value is None else str(value).strip()
    if text in DIRECTIONS:
        code = text
    else:
        code = direction_code_from_text(text)
    raw = "" if raw_text is None else str(raw_text).strip()
    if code == "other":
        raw = raw or (text if text not in DIRECTIONS else "")
    else:
        raw = raw if raw and raw.casefold() not in ("load", "loading", "unload", "unloading") else ""
    if raw and len(raw) > MAX_LABEL_LENGTH:
        raise ValidationError(_t("sensor.lib.field_too_long", _0="direction", _1=MAX_LABEL_LENGTH))
    return code, raw


def direction_label(code: str, raw: str = "") -> str:
    "ZH: 供旧界面/记录显示的方向文字（复用既有翻译 key，不写入存储主键）。 EN: Display text for legacy UI/records (reuses existing keys; never used as a storage key)."
    if code == "load":
        return _t("msg.3363f3729bf0")
    if code == "unload":
        return _t("msg.200cf1550d76")
    if code == "other":
        return (raw or "").strip() or _t("sensor.lib.direction_other")
    return _t("msg.86f9195e25e4")


def _normalize_method(method) -> str:
    text = str(method or "pchip").strip().lower()
    if text not in METHODS:
        raise ValidationError(_t("sensor.lib.unknown_method", _0=str(method)))
    return text


def device_short_code(device: Device) -> str:
    """ZH: 显式短号优先；旧器件没有短号时给出稳定只读回退（不写盘、不作为主键）。 EN: Explicit short code first; legacy devices get a stable read-only fallback (never written, never a key)."""
    if device is None:
        return ""
    if device.short_code:
        return device.short_code
    return "S-" + (device.device_id or "").replace("-", "")[:4].upper()


# --------------------------------------------------------------------------- dataclasses | ZH: 数据模型
@dataclass
class Revision:
    revision_id: str = ""
    display_version: str = ""
    points: list = field(default_factory=list)  # [(r_ohm, p_kpa)] sorted by G=1/R ascending | ZH: 按 G 升序
    method: str = "pchip"
    direction_code: str = "unspecified"
    direction_raw: str = ""
    input_unit_r: str = "Ω"
    input_unit_p: str = "kPa"
    unit_r: str = UNIT_R
    unit_p: str = UNIT_P
    calibration_id: str = ""
    source_name: str = ""
    source_date: str = ""
    created_utc: str = ""
    notes: str = ""
    label: str = ""
    data_digest: str = ""
    usable_range: dict = field(default_factory=dict)
    # ZH: 12 曲线电阻口径与兼容条件；默认旧档案未注明，绝不重扣路径，也不改写原始点。 EN: 12 curve resistance basis and compatibility; default legacy unspecified, never re-deducts path or rewrites raw points.
    resistance_basis: str = BASIS_LEGACY
    basis_note: str = ""
    compat: dict = field(default_factory=dict)
    linked_model: dict = field(default_factory=dict)

    @property
    def n_points(self) -> int:
        return len(self.points)

    @property
    def n(self) -> int:
        return len(self.points)

    def resistance_range(self) -> tuple[float, float]:
        rs = [float(p[0]) for p in self.points]
        return (min(rs), max(rs)) if rs else (0.0, 0.0)

    def pressure_range(self) -> tuple[float, float]:
        ps = [float(p[1]) for p in self.points]
        return (min(ps), max(ps)) if ps else (0.0, 0.0)

    def coverage(self, nominal_kpa=(0.0, 1000.0)) -> dict:
        "ZH: 实测范围与 0–1000 kPa 标称范围下的覆盖/未覆盖区间；不补点、不外推。 EN: Measured range and covered/uncovered intervals within the nominal 0–1000 kPa; never fabricates points or extrapolates."
        return coverage_summary(self, nominal_kpa)

    def to_dict(self) -> dict:
        return _revision_to_dict(self)

    def copy(self) -> "Revision":
        return copy.deepcopy(self)


@dataclass
class Device:
    device_id: str = ""
    name: str = ""
    revisions: list = field(default_factory=list)
    default_revision_id: str = ""
    model: str = ""
    vendor: str = ""
    batch: str = ""
    serial: str = ""
    tags: list = field(default_factory=list)
    notes: str = ""
    array_rows: int | None = None
    array_cols: int | None = None
    created_utc: str = ""
    updated_utc: str = ""
    archived: bool = False
    archived_utc: str = ""
    schema_version: int = DEVICE_SCHEMA_VERSION
    # ZH: 12 传感器档案字段（旧器件保持默认空值，不写盘，不改变旧内容摘要）。 EN: 12 sensor profile fields (legacy devices keep defaults, are not written to disk and do not change legacy content digests).
    short_code: str = ""
    adapter: str = ""
    profile_version: int = 0
    zero_load: dict = field(default_factory=dict)
    line_resistances: dict = field(default_factory=dict)
    combos: list = field(default_factory=list)
    etag: str = field(default="", compare=False, repr=False)

    @property
    def n_revisions(self) -> int:
        return len(self.revisions)

    def default_revision(self):
        for rev in self.revisions:
            if rev.revision_id == self.default_revision_id:
                return rev
        return self.revisions[0] if self.revisions else None

    def revision(self, revision_id: str):
        for rev in self.revisions:
            if rev.revision_id == revision_id:
                return rev
        return None

    def revision_by_display(self, display_version: str):
        for rev in self.revisions:
            if rev.display_version == display_version:
                return rev
        return None

    def is_generic_curve(self) -> bool:
        return not self.array_rows or not self.array_cols

    def array_shape(self) -> tuple[int, int] | None:
        if self.array_rows and self.array_cols:
            return (int(self.array_rows), int(self.array_cols))
        return None

    def combo(self, combo_id: str):
        for item in self.combos:
            if item.get("combo_id") == combo_id:
                return item
        return None

    def short_label(self) -> str:
        return self.short_code or device_short_code(self)

    def to_dict(self) -> dict:
        return _device_to_dict(self)

    def copy(self) -> "Device":
        return copy.deepcopy(self)


@dataclass
class LoadProblem:
    path: str = ""
    file_name: str = ""
    error: str = ""
    reason: str = "corrupt"

    def to_dict(self) -> dict:
        return {"path": self.path, "file_name": self.file_name, "error": self.error, "reason": self.reason}


@dataclass
class BindingRef:
    scope: str = ""
    device_id: str = ""
    revision_id: str = ""
    board_model: str = ""
    board_uid: str = ""
    board_label: str = ""
    simulated: bool = False
    persistent: bool = True
    updated_utc: str = ""

    def to_dict(self, *, include_persistent: bool = True) -> dict:
        out = {"scope": self.scope, "device_id": self.device_id, "revision_id": self.revision_id,
               "board_model": self.board_model, "board_uid": self.board_uid,
               "board_label": self.board_label, "simulated": bool(self.simulated),
               "updated_utc": self.updated_utc}
        if include_persistent:
            out["persistent"] = bool(self.persistent)
        return out


@dataclass
class ImportPreview:
    ok: bool = False
    status: str = "invalid"  # new | identical | duplicate_id_diff | same_name_diff | same_name_same_data | invalid
    source_name: str = ""
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    device: Device | None = None
    existing_device_id: str = ""
    existing_device: Device | None = None
    existing_revision_ids: list = field(default_factory=list)
    same_name_devices: list = field(default_factory=list)
    matching_revisions: list = field(default_factory=list)


@dataclass
class ImportOutcome:
    status: str = "created"  # created | reused | merged
    device: Device | None = None
    added_revisions: list = field(default_factory=list)
    warnings: list = field(default_factory=list)


@dataclass
class CurveImportCheck:
    name: str = ""
    data_digest: str = ""
    status: str = "new"  # new | identical | name_conflict
    same_name_devices: list = field(default_factory=list)
    identical: list = field(default_factory=list)  # [{device_id, device_name, revision_id, display_version}]
    same_name_identical: list = field(default_factory=list)


# --------------------------------------------------------------------------- points & ranges | ZH: 数据点与范围
def _parse_points(raw, *, field_name: str = "points") -> list[tuple[float, float]]:
    if not isinstance(raw, (list, tuple)):
        raise ValidationError(_t("sensor.lib.points_not_list", _0=field_name))
    if len(raw) > MAX_POINTS_PER_REVISION:
        raise ValidationError(_t("sensor.lib.too_many_points", _0=len(raw), _1=MAX_POINTS_PER_REVISION))
    if len(raw) < 2:
        raise ValidationError(_t("sensor.lib.too_few_points", _0=len(raw)))
    pts: list[tuple[float, float]] = []
    for index, item in enumerate(raw, start=1):
        if not isinstance(item, (list, tuple)) or len(item) != 2:
            raise ValidationError(_t("sensor.lib.bad_point_row", _0=index))
        r_raw, p_raw = item[0], item[1]
        if not _is_number(r_raw) or not _is_number(p_raw):
            raise ValidationError(_t("sensor.lib.point_not_number", _0=index))
        r = float(r_raw)
        p = float(p_raw)
        if not (math.isfinite(r) and math.isfinite(p)):
            raise ValidationError(_t("sensor.lib.non_finite", _0=str(index)))
        if r <= 0:
            raise ValidationError(_t("sensor.lib.point_bad_resistance", _0=index, _1=r))
        if p == 0:
            p = 0.0
        pts.append((r, p))
    # ZH: 与 calibration 一致：按电导 G=1/R 升序（即 R 降序）排序后校验重复与单调。
    # EN: Same as calibration: sort by conductance G=1/R ascending (R descending), then check duplicates/monotonicity.
    pts.sort(key=lambda pair: 1.0 / pair[0])
    for i in range(1, len(pts)):
        if abs(pts[i][0] - pts[i - 1][0]) <= 1e-12 * max(1.0, abs(pts[i][0]), abs(pts[i - 1][0])):
            raise ValidationError(_t("sensor.lib.duplicate_resistance", _0=pts[i][0]))
    for i in range(1, len(pts)):
        if pts[i][1] == pts[i - 1][1]:
            raise ValidationError(_t("sensor.lib.pressure_repeated"))
    increasing = all(pts[i][1] > pts[i - 1][1] for i in range(1, len(pts)))
    decreasing = all(pts[i][1] < pts[i - 1][1] for i in range(1, len(pts)))
    if not (increasing or decreasing):
        raise ValidationError(_t("sensor.lib.pressure_not_monotonic"))
    return pts


def points_digest(points) -> str:
    "ZH: 规范化点数据的 SHA-256 摘要（与名称/时间/单位标签无关，只覆盖规范化点）。 EN: SHA-256 digest of normalised points (independent of name/time/unit labels)."
    pts = _parse_points(points)
    payload = json.dumps([[float(r), float(p)] for r, p in pts], ensure_ascii=True,
                         separators=(",", ":"), allow_nan=False)
    return "sha256:" + hashlib.sha256(("arrayreader.sensor.points.v1\n" + payload).encode("utf-8")).hexdigest()


def _usable_range_for(points) -> dict:
    rs = [float(p[0]) for p in points]
    ps = [float(p[1]) for p in points]
    return {"resistance_ohm": [min(rs), max(rs)], "pressure_kpa": [min(ps), max(ps)]}


def _ranges_equal(given, expected) -> bool:
    try:
        if not isinstance(given, dict):
            return False
        for section, key in (("resistance_ohm", "resistance_ohm"), ("pressure_kpa", "pressure_kpa")):
            a = given.get(section)
            b = expected.get(key)
            if not isinstance(a, (list, tuple)) or len(a) != 2 or not isinstance(b, (list, tuple)) or len(b) != 2:
                return False
            for x, y in zip(a, b):
                if not _is_number(x) or not _is_number(y):
                    return False
                x = float(x); y = float(y)
                if not (math.isfinite(x) and math.isfinite(y)):
                    return False
                if abs(x - y) > 1e-9 * max(1.0, abs(x), abs(y)):
                    return False
        return set(given.keys()) >= {"resistance_ohm", "pressure_kpa"}
    except Exception:
        return False


def coverage_summary(revision: Revision, nominal_kpa=(0.0, 1000.0)) -> dict:
    "ZH: 覆盖摘要：实测范围与标称 0–1000 kPa 的覆盖/未覆盖区间，不补造低压点或 1 MPa 固定阻值。 EN: Coverage summary: measured range plus covered/uncovered intervals within nominal 0–1000 kPa; never invents low-pressure points or a fixed 1 MPa resistance."
    try:
        lo_n, hi_n = float(nominal_kpa[0]), float(nominal_kpa[1])
    except Exception:
        lo_n, hi_n = 0.0, 1000.0
    pmin, pmax = revision.pressure_range()
    rmin, rmax = revision.resistance_range()
    covered = None
    c_lo, c_hi = max(lo_n, pmin), min(hi_n, pmax)
    if c_lo <= c_hi:
        covered = [c_lo, c_hi]
    uncovered = []
    if pmin > lo_n:
        uncovered.append([lo_n, min(pmin, hi_n)])
    if pmax < hi_n:
        uncovered.append([max(pmax, lo_n), hi_n])
    return {"measured_resistance_ohm": [rmin, rmax], "measured_pressure_kpa": [pmin, pmax],
            "nominal_pressure_kpa": [lo_n, hi_n], "covered_pressure_kpa": covered,
            "uncovered_pressure_kpa": uncovered}


# --------------------------------------------------------------------------- JSON shapes | ZH: JSON 结构
def _revision_to_dict(rev: Revision) -> dict:
    out = {
        "revision_id": rev.revision_id,
        "display_version": rev.display_version,
        "label": rev.label,
        "calibration_id": rev.calibration_id,
        "method": rev.method,
        "direction_code": rev.direction_code,
        "direction_raw": rev.direction_raw,
        "input_unit_r": rev.input_unit_r,
        "input_unit_p": rev.input_unit_p,
        "unit_r": rev.unit_r,
        "unit_p": rev.unit_p,
        "points": [[float(r), float(p)] for r, p in rev.points],
        "usable_range": copy.deepcopy(rev.usable_range),
        "data_digest": rev.data_digest,
        "source_name": rev.source_name,
        "source_date": rev.source_date,
        "created_utc": rev.created_utc,
        "notes": rev.notes,
    }
    # ZH: 旧修订默认不写新键，保持旧导出内容与摘要稳定。 EN: Legacy revisions omit new keys so old export content and digests stay stable.
    if rev.resistance_basis and rev.resistance_basis != BASIS_LEGACY:
        out["resistance_basis"] = rev.resistance_basis
    if rev.basis_note:
        out["basis_note"] = rev.basis_note
    if rev.compat:
        out["compat"] = copy.deepcopy(rev.compat)
    if rev.linked_model:
        out["linked_model"] = copy.deepcopy(rev.linked_model)
    return out


def _device_to_dict(dev: Device) -> dict:
    out = {
        "schema_version": DEVICE_SCHEMA_VERSION,
        "kind": DEVICE_KIND,
        "device_id": dev.device_id,
        "name": dev.name,
        "model": dev.model,
        "vendor": dev.vendor,
        "batch": dev.batch,
        "serial": dev.serial,
        "tags": list(dev.tags),
        "notes": dev.notes,
        "array_rows": dev.array_rows,
        "array_cols": dev.array_cols,
        "created_utc": dev.created_utc,
        "updated_utc": dev.updated_utc,
        "default_revision_id": dev.default_revision_id,
        "archived": bool(dev.archived),
        "archived_utc": dev.archived_utc,
        "revisions": [_revision_to_dict(r) for r in dev.revisions],
    }
    if dev.short_code:
        out["short_code"] = dev.short_code
    if dev.adapter:
        out["adapter"] = dev.adapter
    if dev.profile_version:
        out["profile_version"] = int(dev.profile_version)
    if dev.zero_load:
        out["zero_load"] = copy.deepcopy(dev.zero_load)
    if dev.line_resistances:
        out["line_resistances"] = copy.deepcopy(dev.line_resistances)
    if dev.combos:
        out["combos"] = copy.deepcopy(dev.combos)
    return out


def make_revision(points, *, method: str = "pchip", direction="unspecified", direction_raw=None,
                  input_unit_r: str = "Ω", input_unit_p: str = "kPa", calibration_id: str = "",
                  source_name: str = "", source_date: str = "", notes: str = "", label: str = "",
                  revision_id: str = "", display_version: str = "", created_utc: str = "",
                  resistance_basis: str = BASIS_LEGACY, basis_note: str = "",
                  compat=None, linked_model=None) -> Revision:
    """ZH: 校验并构造修订：规范化点 Ω/kPa、按 G 排序、计算范围与摘要；不写盘。
    EN: Validate and build a revision: normalise points to Ω/kPa, sort by G, compute range/digest; never writes disk.
    """
    pts = _parse_points(points)
    method_n = _normalize_method(method)
    code, raw_dir = normalize_direction(direction, direction_raw)
    rev = Revision(
        revision_id=_clean_text(revision_id, max_len=120, field_name="revision_id") or new_revision_id(),
        display_version=_clean_text(display_version, max_len=80, field_name="display_version"),
        points=pts,
        method=method_n,
        direction_code=code,
        direction_raw=raw_dir,
        input_unit_r=_clean_text(input_unit_r, max_len=40, field_name="input_unit_r") or "Ω",
        input_unit_p=_clean_text(input_unit_p, max_len=40, field_name="input_unit_p") or "kPa",
        unit_r=UNIT_R,
        unit_p=UNIT_P,
        calibration_id=_clean_text(calibration_id, max_len=160, field_name="calibration_id"),
        source_name=_basename(source_name),
        source_date=_clean_text(source_date, max_len=40, field_name="source_date"),
        created_utc=_clean_text(created_utc, max_len=40, field_name="created_utc") or utc_now(),
        notes=_clean_text(notes, max_len=MAX_NOTES_LENGTH, field_name="notes"),
        label=_clean_text(label, max_len=MAX_LABEL_LENGTH, field_name="label"),
        resistance_basis=_clean_basis(resistance_basis or BASIS_LEGACY),
        basis_note=_clean_text(basis_note or "", max_len=MAX_NOTES_LENGTH, field_name="basis_note"),
        compat=_json_clean_dict(compat, field="revision.compat", max_bytes=128 * 1024),
        linked_model=_json_clean_dict(linked_model, field="revision.linked_model", max_bytes=64 * 1024),
    )
    rev.data_digest = points_digest(pts)
    rev.usable_range = _usable_range_for(pts)
    return rev


def _revision_from_dict(raw, *, index: int = 0) -> Revision:
    if not isinstance(raw, Mapping):
        raise ValidationError(_t("sensor.lib.invalid_revision", _0=index + 1))
    if raw.get("unit_r") not in (None, "", "Ω", "ohm", "Ohm", "OHM"):
        raise ValidationError(_t("sensor.lib.storage_unit_r", _0=str(raw.get("unit_r"))))
    if raw.get("unit_p") not in (None, "", "kPa", "KPA", "kpa"):
        raise ValidationError(_t("sensor.lib.storage_unit_p", _0=str(raw.get("unit_p"))))
    if "points" not in raw:
        raise ValidationError(_t("sensor.lib.points_missing", _0=index + 1))
    direction_value = raw.get("direction_code")
    if direction_value in (None, ""):
        direction_value = raw.get("direction")
    if direction_value in (None, ""):
        direction_value = raw.get("direction_raw") or "unspecified"
    raw_dir = raw.get("direction_raw") if raw.get("direction_code") not in (None, "") else None
    rev = make_revision(
        raw.get("points"),
        method=raw.get("method", "pchip"),
        direction=direction_value,
        direction_raw=raw_dir,
        input_unit_r=raw.get("input_unit_r") or raw.get("resistance_unit") or "Ω",
        input_unit_p=raw.get("input_unit_p") or raw.get("pressure_unit") or "kPa",
        calibration_id=raw.get("calibration_id") or "",
        source_name=raw.get("source_name") or raw.get("source") or "",
        source_date=raw.get("source_date") or "",
        notes=raw.get("notes") or "",
        label=raw.get("label") or "",
        revision_id=raw.get("revision_id") or "",
        display_version=raw.get("display_version") or raw.get("version") or "",
        created_utc=raw.get("created_utc") or raw.get("created") or "",
        resistance_basis=raw.get("resistance_basis") or BASIS_LEGACY,
        basis_note=raw.get("basis_note") or "",
        compat=raw.get("compat") or raw.get("compatibility") or {},
        linked_model=raw.get("linked_model") or {},
    )
    stored_digest = raw.get("data_digest")
    if stored_digest not in (None, ""):
        if not isinstance(stored_digest, str) or stored_digest != rev.data_digest:
            raise ValidationError(_t("sensor.lib.digest_mismatch", _0=rev.display_version or rev.revision_id))
    stored_range = raw.get("usable_range")
    if stored_range not in (None, {}):
        if not _ranges_equal(stored_range, rev.usable_range):
            raise ValidationError(_t("sensor.lib.range_mismatch", _0=rev.display_version or rev.revision_id))
    return rev


def _next_display_version(used: Iterable[str]) -> str:
    used_set = set(used)
    n = len(used_set) + 1
    while ("v" + str(n)) in used_set:
        n += 1
    return "v" + str(n)


def _build_device(*, device_id: str, name: str, revisions: Iterable[Revision], default_revision_id: str = "",
                  model: str = "", vendor: str = "", batch: str = "", serial: str = "",
                  tags=None, notes: str = "", array_rows=None, array_cols=None,
                  created_utc: str = "", updated_utc: str = "", archived: bool = False,
                  archived_utc: str = "", short_code: str = "", adapter: str = "",
                  profile_version: int = 0, zero_load=None, line_resistances=None,
                  combos=None, allow_empty_revisions: bool = False) -> Device:
    cid = _canonical_uuid(device_id)
    clean_name = _clean_text(name, max_len=MAX_NAME_LENGTH, field_name="name", allow_empty=False)
    revs = list(revisions)
    if len(revs) > MAX_REVISIONS:
        raise ValidationError(_t("sensor.lib.too_many_revisions", _0=len(revs), _1=MAX_REVISIONS))
    ids = set()
    versions = set()
    # ZH: 旧器件（schema 未变且无 profile 标记）仍必须有修订；新传感器档案允许无曲线（仅电阻），绝不伪造修订。 EN: Legacy devices (schema unchanged, no profile marker) still require revisions; new sensor profiles may have no curve (resistance-only) and never fabricate one.
    pv = 0
    if profile_version not in (None, "", 0, "0"):
        try:
            pv = int(profile_version)
        except (TypeError, ValueError) as exc:
            raise ValidationError(_t("sensor.profile.object_invalid", _0="profile_version", _1=str(profile_version))) from exc
        if isinstance(profile_version, bool) or pv < 0 or pv > 100:
            raise ValidationError(_t("sensor.profile.object_invalid", _0="profile_version", _1=str(profile_version)))
    has_profile_fields = bool(short_code or adapter or zero_load or line_resistances or combos)
    if pv == 0 and has_profile_fields:
        pv = PROFILE_VERSION
    if not revs and pv < 1 and not allow_empty_revisions:
        raise ValidationError(_t("sensor.lib.revisions_required"))
    for index, rev in enumerate(revs, start=1):
        if not isinstance(rev, Revision):
            raise ValidationError(_t("sensor.lib.invalid_revision", _0=index))
        if not rev.revision_id:
            rev.revision_id = new_revision_id()
        if rev.revision_id in ids:
            raise ValidationError(_t("sensor.lib.duplicate_revision_id", _0=rev.revision_id))
        ids.add(rev.revision_id)
        if not rev.display_version:
            rev.display_version = _next_display_version(versions)
        if rev.display_version in versions:
            raise ValidationError(_t("sensor.lib.duplicate_display_version", _0=rev.display_version))
        versions.add(rev.display_version)
    default_id = (default_revision_id or "").strip()
    if not revs:
        if default_id:
            raise ValidationError(_t("sensor.lib.default_revision_missing", _0=default_id))
        default_id = ""
    if not default_id and revs:
        default_id = revs[0].revision_id
    if revs and default_id not in ids:
        raise ValidationError(_t("sensor.lib.default_revision_missing", _0=default_id))
    rows = _clean_array_dim(array_rows, "array_rows")
    cols = _clean_array_dim(array_cols, "array_cols")
    if (rows is None) != (cols is None):
        raise ValidationError(_t("sensor.lib.array_dims_pair"))
    now = utc_now()
    sc = _clean_short_code(short_code, allow_empty=True)
    zl = _clean_zero_load(zero_load, rows=rows, cols=cols)
    lr = _clean_line_resistances(line_resistances, rows=rows, cols=cols)
    cbs = _clean_combos(combos, revisions=revs, rows=rows, cols=cols, now=now)
    return Device(
        device_id=cid, name=clean_name, revisions=revs, default_revision_id=default_id,
        model=_clean_text(model, max_len=MAX_TEXT_FIELD, field_name="model"),
        vendor=_clean_text(vendor, max_len=MAX_TEXT_FIELD, field_name="vendor"),
        batch=_clean_text(batch, max_len=MAX_TEXT_FIELD, field_name="batch"),
        serial=_clean_text(serial, max_len=MAX_TEXT_FIELD, field_name="serial"),
        tags=_clean_tags(tags), notes=_clean_text(notes, max_len=MAX_NOTES_LENGTH, field_name="notes"),
        array_rows=rows, array_cols=cols,
        created_utc=_clean_text(created_utc, max_len=40, field_name="created_utc") or now,
        updated_utc=_clean_text(updated_utc, max_len=40, field_name="updated_utc") or now,
        archived=bool(archived),
        archived_utc=_clean_text(archived_utc, max_len=40, field_name="archived_utc"),
        short_code=sc,
        adapter=_clean_text(adapter or "", max_len=MAX_TEXT_FIELD, field_name="adapter"),
        profile_version=pv,
        zero_load=zl,
        line_resistances=lr,
        combos=cbs,
    )


def _device_from_dict(raw) -> Device:
    if not isinstance(raw, Mapping):
        raise ValidationError(_t("sensor.lib.device_not_object"))
    schema = raw.get("schema_version")
    if isinstance(schema, bool) or not isinstance(schema, int):
        raise ValidationError(_t("sensor.lib.schema_missing"))
    if schema != DEVICE_SCHEMA_VERSION:
        raise UnsupportedSchemaError(_t("sensor.lib.unsupported_schema", _0=str(schema), _1=DEVICE_SCHEMA_VERSION))
    kind = raw.get("kind")
    if kind != DEVICE_KIND:
        raise ValidationError(_t("sensor.lib.unknown_file_kind", _0=str(kind)))
    cid = _canonical_uuid(raw.get("device_id"))
    if "revisions" not in raw or not isinstance(raw.get("revisions"), list):
        raise ValidationError(_t("sensor.lib.revisions_required"))
    raw_revs = raw.get("revisions")
    if len(raw_revs) > MAX_REVISIONS:
        raise ValidationError(_t("sensor.lib.too_many_revisions", _0=len(raw_revs), _1=MAX_REVISIONS))
    pv_in = raw.get("profile_version", 0)
    # ZH: 旧测试/旧文件 revisions=[] 且无 profile 标记仍拒绝；新档案带 profile_version=1 才允许仅电阻。 EN: Legacy files with revisions=[] and no profile marker stay invalid; only new profiles carrying profile_version=1 may be resistance-only.
    if len(raw_revs) == 0:
        has_marker = pv_in not in (None, "", 0, "0") or bool(raw.get("short_code") or raw.get("zero_load") or raw.get("line_resistances") or raw.get("combos"))
        if not has_marker:
            raise ValidationError(_t("sensor.lib.revisions_required"))
    revs = [_revision_from_dict(item, index=i) for i, item in enumerate(raw_revs)]
    dev = _build_device(
        device_id=cid,
        name=raw.get("name"),
        revisions=revs,
        default_revision_id=raw.get("default_revision_id") or "",
        model=raw.get("model") or "", vendor=raw.get("vendor") or "",
        batch=raw.get("batch") or "", serial=raw.get("serial") or "",
        tags=raw.get("tags") or [], notes=raw.get("notes") or "",
        array_rows=raw.get("array_rows"), array_cols=raw.get("array_cols"),
        created_utc=raw.get("created_utc") or "", updated_utc=raw.get("updated_utc") or "",
        archived=raw.get("archived", False), archived_utc=raw.get("archived_utc") or "",
        short_code=raw.get("short_code") or "",
        adapter=raw.get("adapter") or "",
        profile_version=pv_in,
        zero_load=raw.get("zero_load"),
        line_resistances=raw.get("line_resistances"),
        combos=raw.get("combos"),
    )
    return dev


def _device_content_dict(dev: Device) -> dict:
    payload = _device_to_dict(dev)
    payload.pop("created_utc", None)
    payload.pop("updated_utc", None)
    payload.pop("archived", None)
    payload.pop("archived_utc", None)
    payload["revisions"] = [{k: v for k, v in rev.items() if k != "created_utc"} for rev in payload["revisions"]]
    return payload


def device_content_digest(dev: Device) -> str:
    "ZH: 忽略时间与归档状态的器件内容摘要，用于重复 UUID 内容比较。 EN: Device content digest ignoring timestamps and archive state, used for duplicate-UUID comparison."
    payload = json.dumps(_device_content_dict(dev), ensure_ascii=False, sort_keys=True,
                         separators=(",", ":"), allow_nan=False)
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------- file IO | ZH: 文件读写
def _read_json_file(path, *, max_bytes: int = MAX_DEVICE_FILE_BYTES):
    p = Path(path)
    try:
        size = p.stat().st_size
    except OSError as exc:
        raise ImportFileError(_t("sensor.lib.file_unreadable", _0=p.name, _1=str(exc))) from exc
    if size > max_bytes:
        raise ImportFileError(_t("sensor.lib.file_too_large", _0=p.name, _1=size, _2=max_bytes))
    try:
        raw = p.read_bytes()
    except OSError as exc:
        raise ImportFileError(_t("sensor.lib.file_unreadable", _0=p.name, _1=str(exc))) from exc
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValidationError(_t("sensor.lib.bad_encoding", _0=p.name)) from exc
    try:
        return json_loads_strict(text)
    except ValidationError:
        raise
    except json.JSONDecodeError as exc:
        raise ValidationError(_t("sensor.lib.invalid_json", _0=p.name, _1=exc.msg, _2=exc.lineno, _3=exc.colno)) from exc


def _unwrap_device_document(doc) -> Device:
    if not isinstance(doc, Mapping):
        raise ValidationError(_t("sensor.lib.device_not_object"))
    kind = doc.get("kind")
    if kind == EXPORT_ENVELOPE_KIND:
        schema = doc.get("schema_version")
        if isinstance(schema, bool) or not isinstance(schema, int):
            raise ValidationError(_t("sensor.lib.schema_missing"))
        if schema != DEVICE_SCHEMA_VERSION:
            raise UnsupportedSchemaError(_t("sensor.lib.unsupported_schema", _0=str(schema), _1=DEVICE_SCHEMA_VERSION))
        inner = doc.get("device")
        if not isinstance(inner, Mapping):
            raise ValidationError(_t("sensor.lib.missing_device"))
        return _device_from_dict(inner)
    if kind == DEVICE_KIND:
        return _device_from_dict(doc)
    raise ValidationError(_t("sensor.lib.unknown_file_kind", _0=str(kind)))


def read_device_file(path, *, max_bytes: int = MAX_EXPORT_BYTES) -> Device:
    "ZH: 只读解析便携器件 JSON（不写库，不执行内容）。 EN: Parse a portable device JSON read-only (no library write, no code execution)."
    return _unwrap_device_document(_read_json_file(path, max_bytes=max_bytes))


def _atomic_write_json(path, payload, *, validate=None, max_bytes: int | None = None) -> tuple[str, bytes]:
    """ZH: 序列化 → 写同目录临时文件 → 回读严格校验 → 原子替换；任一步失败都不破坏旧文件。
    EN: Serialise → write a same-directory temp file → read back and strictly validate → atomic replace; any failure keeps the old file.
    """
    p = Path(path)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise LibraryWriteError(_t("sensor.lib.write_failed", _0=p.name, _1=str(exc)), path=p) from exc
    try:
        text = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    except (TypeError, ValueError) as exc:
        raise ValidationError(_t("sensor.lib.serialize_failed", _0=str(exc))) from exc
    data = text.encode("utf-8")
    if max_bytes is not None and len(data) > max_bytes:
        raise ValidationError(_t("sensor.lib.file_too_large", _0=p.name, _1=len(data), _2=max_bytes))
    if validate is not None:
        validate(json_loads_strict(text))
    tmp = p.with_name("." + p.name + "." + str(os.getpid()) + "." + uuid.uuid4().hex[:10] + ".tmp")
    try:
        with open(tmp, "wb") as fh:
            fh.write(data)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass
        # ZH: 校验落盘后的临时文件，确认字节完整后再替换。 EN: Validate the temp file on disk before replacing.
        if validate is not None:
            validate(json_loads_strict(tmp.read_bytes().decode("utf-8")))
        os.replace(tmp, p)
    except Exception as exc:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        if isinstance(exc, SensorLibraryError):
            raise
        raise LibraryWriteError(_t("sensor.lib.write_failed", _0=p.name, _1=str(exc)), path=p) from exc
    return hashlib.sha256(data).hexdigest(), data


def _validate_device_payload(raw):
    _device_from_dict(raw)


def _validate_state_payload(raw):
    if not isinstance(raw, Mapping) or raw.get("kind") != STATE_KIND:
        raise ValidationError(_t("sensor.lib.state_invalid"))


# --------------------------------------------------------------------------- curve/snapshot bridges | ZH: 曲线/快照桥接
def suggest_device_name(curve: Curve | None = None) -> str:
    "ZH: 从曲线来源文件名（不含目录）或标定编号建议器件名称。 EN: Suggest a device name from the source file name (no directory) or calibration id."
    if curve is not None:
        base = _basename(getattr(curve, "source", ""))
        stem = Path(base).stem if base else ""
        stem = stem.strip()
        if stem:
            return stem[:MAX_NAME_LENGTH]
        sid = str(getattr(curve, "sensor_id", "") or "").strip()
        if sid:
            return _basename(sid)[:MAX_NAME_LENGTH]
    return _t("sensor.lib.untitled")


def suggest_export_filename(device: Device) -> str:
    "ZH: 导出建议文件名：只由名称生成并清理文件系统保留字符，不使用名称作为主键或路径。 EN: Suggested export filename derived from the name with reserved characters cleaned; never used as a key or path."
    raw = (device.name or "").strip() or "sensor"
    safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", raw).strip(" .")
    if not safe:
        safe = "sensor"
    return safe[:80] + ".sensor.json"


def revision_from_curve(curve: Curve, *, method: str = "pchip", label: str = "", notes=None,
                        source_date=None, revision_id: str = "", display_version: str = "",
                        input_unit_r: str | None = None, input_unit_p: str | None = None,
                        resistance_basis: str = BASIS_LEGACY, basis_note: str = "",
                        compat=None, linked_model=None) -> Revision:
    """ZH: 由 calibration.Curve（点已是 Ω/kPa）构造修订；unit_r/unit_p 仅作原始输入单位元数据保存，不再乘倍率。
    EN: Build a revision from calibration.Curve (points already Ω/kPa); unit_r/unit_p are stored only as original input-unit metadata and never rescale again.
    """
    pts = [(float(r), float(p)) for r, p in curve.points]
    created = str(getattr(curve, "created", "") or "") or utc_now()
    sdate = source_date
    if sdate is None:
        sdate = created[:10] if re.match(r"^\d{4}-\d{2}-\d{2}", created) else ""
    in_r = input_unit_r if input_unit_r is not None else str(getattr(curve, "unit_r", "") or "Ω")
    in_p = input_unit_p if input_unit_p is not None else str(getattr(curve, "unit_p", "") or "kPa")
    direction_text = str(getattr(curve, "direction", "") or "unspecified")
    code, raw_dir = normalize_direction(direction_text)
    return make_revision(
        pts, method=method, direction=code, direction_raw=raw_dir if code == "other" else "",
        input_unit_r=in_r, input_unit_p=in_p,
        calibration_id=str(getattr(curve, "sensor_id", "") or ""),
        source_name=_basename(getattr(curve, "source", "")),
        source_date=sdate,
        notes=(getattr(curve, "notes", "") if notes is None else notes),
        label=label, revision_id=revision_id, display_version=display_version, created_utc=created,
        resistance_basis=resistance_basis or BASIS_LEGACY, basis_note=basis_note,
        compat=compat, linked_model=linked_model,
    )


def revision_from_import(imp, *, method: str = "pchip", label: str = "", notes=None,
                         source_date=None, display_version: str = "") -> Revision:
    "ZH: 由 CalibrationImport 构造修订，保留原始输入单位（如 MPa/kΩ）和规范化点。 EN: Build a revision from CalibrationImport, keeping original input units (e.g. MPa/kΩ) and normalised points."
    curve = imp.curve
    in_r = getattr(imp, "input_unit_r", "") or getattr(curve, "unit_r", "") or "Ω"
    in_p = getattr(imp, "input_unit_p", "") or getattr(curve, "unit_p", "") or "kPa"
    return revision_from_curve(curve, method=method, label=label, notes=notes, source_date=source_date,
                               display_version=display_version, input_unit_r=in_r, input_unit_p=in_p)


def revision_from_snapshot(snapshot, *, method=None, display_version: str = "", revision_id: str = "",
                           created_utc: str = "", label: str = "",
                           resistance_basis: str | None = None) -> Revision:
    """ZH: 由已绑定曲线快照另存修订：旧快照点值已是 Ω/kPa，绝不再次乘倍率；保留原单位标签仅作元数据。
    EN: Save a bound-curve snapshot as a revision: old snapshot point values are already Ω/kPa and are never rescaled; unit labels are metadata only.
    """
    if not isinstance(snapshot, Mapping):
        raise ValidationError(_t("sensor.lib.invalid_snapshot"))
    if not snapshot.get("points"):
        raise ValidationError(_t("sensor.lib.invalid_snapshot"))
    method_n = _normalize_method(method or snapshot.get("method") or "pchip")
    in_r = str(snapshot.get("input_unit_r") or snapshot.get("unit_r") or "Ω")
    in_p = str(snapshot.get("input_unit_p") or snapshot.get("unit_p") or "kPa")
    direction_value = snapshot.get("direction_code") or snapshot.get("direction") or "unspecified"
    raw_dir = snapshot.get("direction_raw") or ""
    if snapshot.get("direction_code") in (None, "") and direction_value not in DIRECTIONS:
        raw_dir = raw_dir or str(direction_value)
    code, raw = normalize_direction(direction_value, raw_dir)
    created = created_utc or str(snapshot.get("created") or snapshot.get("created_utc") or "")
    sdate = created[:10] if re.match(r"^\d{4}-\d{2}-\d{2}", created) else ""
    return make_revision(
        snapshot.get("points"), method=method_n, direction=code,
        direction_raw=raw if code == "other" else "",
        input_unit_r=in_r, input_unit_p=in_p,
        calibration_id=str(snapshot.get("calibration_id") or snapshot.get("sensor_id") or ""),
        source_name=_basename(snapshot.get("source") or snapshot.get("source_name") or ""),
        source_date=sdate, notes=str(snapshot.get("notes") or ""),
        label=(label or str(snapshot.get("label") or "")), revision_id=revision_id,
        display_version=display_version, created_utc=created,
        resistance_basis=(resistance_basis or snapshot.get("resistance_basis") or BASIS_LEGACY),
        basis_note=str(snapshot.get("basis_note") or ""),
        compat=snapshot.get("curve_compat") or snapshot.get("compat") or {},
        linked_model=snapshot.get("linked_model") or {},
    )


def revision_to_curve(device: Device, revision: Revision, *, method=None) -> Curve:
    "ZH: 转为 calibration.Curve 供现有压力换算/CSV 导出复用；点为 Ω/kPa，unit 为规范存储单位。 EN: Convert to calibration.Curve for existing pressure conversion/CSV export; points are Ω/kPa and units are canonical storage units."
    rev = revision
    return Curve(
        sensor_id=rev.calibration_id or device.name,
        version=rev.display_version,
        source=rev.source_name,
        unit_r=UNIT_R,
        unit_p=UNIT_P,
        direction=direction_label(rev.direction_code, rev.direction_raw),
        points=[(float(r), float(p)) for r, p in rev.points],
        created=rev.created_utc,
        notes=rev.notes,
    )


def make_snapshot(device: Device, revision: Revision, *, method=None) -> dict:
    "ZH: 生成可复制进板卡状态的完整快照（深拷贝点值，附器件/修订 ID、默认/实际方法与规范化单位）。 EN: Build a complete snapshot for board state (deep-copied points with device/revision ids, effective method and normalised units)."
    method_n = _normalize_method(method or revision.method)
    snap = {
        "sensor_id": revision.calibration_id or device.name,
        "version": revision.display_version,
        "source": revision.source_name,
        "unit_r": UNIT_R,
        "unit_p": UNIT_P,
        "input_unit_r": revision.input_unit_r,
        "input_unit_p": revision.input_unit_p,
        "direction": direction_label(revision.direction_code, revision.direction_raw),
        "direction_code": revision.direction_code,
        "created": revision.created_utc,
        "notes": revision.notes,
        "method": method_n,
        "points": [[float(r), float(p)] for r, p in revision.points],
        "device_id": device.device_id,
        "device_name": device.name,
        "revision_id": revision.revision_id,
        "display_version": revision.display_version,
        "calibration_id": revision.calibration_id,
        "data_digest": revision.data_digest,
        "usable_range": copy.deepcopy(revision.usable_range),
        "ephemeral": False,
        "origin": "sensor_library",
    }
    # ZH: 12 档案/口径字段随曲线快照冻结（旧字段保持不变，旧读取方忽略新增键）。 EN: 12 profile/basis fields are frozen with the curve snapshot (legacy keys unchanged; old readers ignore extra keys).
    snap["device_short_code"] = device_short_code(device)
    snap["profile_version"] = int(device.profile_version or 0)
    snap["sensor_rows"] = device.array_rows
    snap["sensor_cols"] = device.array_cols
    snap["sensor_model"] = device.model
    snap["sensor_batch"] = device.batch
    snap["resistance_basis"] = revision.resistance_basis or BASIS_LEGACY
    if revision.basis_note:
        snap["basis_note"] = revision.basis_note
    if revision.compat:
        snap["curve_compat"] = copy.deepcopy(revision.compat)
    if revision.linked_model:
        snap["linked_model"] = copy.deepcopy(revision.linked_model)
    if device.zero_load:
        snap["zero_load"] = copy.deepcopy(device.zero_load)
    if device.line_resistances:
        snap["line_resistances"] = copy.deepcopy(device.line_resistances)
    return snap


def snapshot_from_curve(curve: Curve, *, method: str = "pchip", sensor_id: str | None = None,
                        version: str | None = None, source_name: str | None = None) -> dict:
    """ZH: 一次性应用（不入库）的兼容快照：保留旧流程字段；点已是 Ω/kPa，来源只留文件名。
    EN: One-off (not stored) compatibility snapshot: keeps legacy fields; points are already Ω/kPa and only the source file name is kept.
    """
    method_n = _normalize_method(method)
    src = _basename(curve.source if source_name is None else source_name)
    return {
        "sensor_id": str(sensor_id or curve.sensor_id),
        "version": str(version or curve.version),
        "source": src,
        "unit_r": curve.unit_r or UNIT_R,
        "unit_p": curve.unit_p or UNIT_P,
        "input_unit_r": curve.unit_r or UNIT_R,
        "input_unit_p": curve.unit_p or UNIT_P,
        "direction": str(curve.direction or ""),
        "direction_code": direction_code_from_text(curve.direction),
        "created": curve.created,
        "notes": curve.notes,
        "method": method_n,
        "points": [[float(r), float(p)] for r, p in curve.points],
        "device_id": None,
        "device_name": "",
        "revision_id": None,
        "display_version": version or curve.version,
        "calibration_id": curve.sensor_id,
        "data_digest": points_digest(curve.points),
        "ephemeral": True,
        "origin": "one_off",
    }


def estimate_pressure(device: Device, revision: Revision, resistance_ohm, *, method=None) -> tuple[float | None, str]:
    "ZH: 单电阻预估：与实时换算/图表共用 calibration.pressure_for_resistance（G=1/R 的 PCHIP/linear）；越界返回原因。 EN: Single-resistance estimate sharing calibration.pressure_for_resistance with live conversion/chart (G=1/R PCHIP/linear); out-of-range returns the reason."
    curve = revision_to_curve(device, revision)
    return pressure_for_resistance(curve, resistance_ohm, _normalize_method(method or revision.method))


# --------------------------------------------------------------------------- board scope | ZH: 板卡作用域
def _scope_token(value) -> str:
    return re.sub(r"[^a-z0-9._-]+", "-", str(value or "").strip().lower()).strip("-")


def board_scope(board_model: str = "", board_uid: str = "", *, simulated: bool = False,
                trusted: bool = True, session_key: str = "") -> str:
    """ZH: 生成“上次使用”作用域：只有可信稳定 UID 才持久化；模型/UID/模拟标识都参与，避免同名/换口/模拟与实板串用；
    无可信身份时返回 session: 前缀，仅本会话有效。
    EN: Build the last-used scope: only a trusted stable UID persists; model/UID/simulated flag all participate so equal names, COM changes and simulated/real boards never collide; without trusted identity a session: scope is returned and stays in memory only.
    """
    model = _scope_token(board_model) or "unknown"
    uid = _scope_token(board_uid)
    if trusted and uid:
        return ("sim" if simulated else "board") + ":" + model + ":" + uid
    key = _scope_token(session_key) or (model + ":" + (uid or "noserial"))
    return "session:" + key


# --------------------------------------------------------------------------- state helpers | ZH: 状态辅助
def _default_state() -> dict:
    return {"schema_version": STATE_SCHEMA_VERSION, "kind": STATE_KIND, "favorites": [],
            "recent": [], "bindings": {}, "profile": {"active": {}, "fixed": {}, "history": []},
            "updated_utc": ""}


def _sanitize_profile_state(raw) -> dict:
    """ZH: 本机档案使用状态（上次使用组合/固定安装授权/历史）；固定授权只在本机状态中，绝不进便携导出。 EN: Local profile usage state (last-used combos/fixed-install authorization/history); fixed authorization lives only in local state and is never exported."""
    out = {"active": {}, "fixed": {}, "history": []}
    if not isinstance(raw, Mapping):
        return out
    for section in ("active", "fixed"):
        src = raw.get(section)
        if not isinstance(src, Mapping):
            continue
        for scope, ent in src.items():
            if not isinstance(scope, str) or not scope.strip() or not isinstance(ent, Mapping):
                continue
            mode_in = str(ent.get("mode") or "combo")
            did_in = ent.get("device_id")
            if mode_in not in ("combo", "resistance_only", "legacy_combo", "unbound"):
                continue
            if not isinstance(did_in, str):
                continue
            if mode_in in ("combo", "legacy_combo") and (not did_in.strip() or not str(ent.get("combo_id") or "").strip()):
                continue
            if section == "fixed" and not isinstance(ent.get("fingerprint"), Mapping):
                continue
            rec = {
                "scope": scope.strip(),
                "mode": mode_in,
                "device_id": did_in,
                "combo_id": str(ent.get("combo_id") or ""),
                "revision_id": str(ent.get("revision_id") or ""),
                "short_code": str(ent.get("short_code") or ""),
                "board_model": str(ent.get("board_model") or ""),
                "board_uid": str(ent.get("board_uid") or ""),
                "board_label": str(ent.get("board_label") or ""),
                "simulated": bool(ent.get("simulated", False)),
                "at": str(ent.get("at") or ""),
            }
            if section == "fixed":
                fp = ent.get("fingerprint")
                rec["fingerprint"] = copy.deepcopy(dict(fp)) if isinstance(fp, Mapping) else {}
                rec["device_digest"] = str(ent.get("device_digest") or "")
                rec["combo_digest"] = str(ent.get("combo_digest") or "")
                rec["sensor_short_code"] = str(ent.get("sensor_short_code") or "")
                rec["enabled_utc"] = str(ent.get("enabled_utc") or ent.get("at") or "")
            out[section][rec["scope"]] = rec
    hist = raw.get("history")
    if isinstance(hist, (list, tuple)):
        for ent in hist:
            if not isinstance(ent, Mapping):
                continue
            did = str(ent.get("device_id") or "")
            if not did:
                continue
            out["history"].append({"device_id": did, "combo_id": str(ent.get("combo_id") or ""),
                                    "revision_id": str(ent.get("revision_id") or ""),
                                    "short_code": str(ent.get("short_code") or ""),
                                    "mode": str(ent.get("mode") or "combo"),
                                    "at": str(ent.get("at") or "")})
            if len(out["history"]) >= 100:
                break
    return out


def _sanitize_state(raw) -> dict:
    state = _default_state()
    if not isinstance(raw, Mapping):
        return state
    if raw.get("schema_version") != STATE_SCHEMA_VERSION:
        return state
    favs = []
    for item in raw.get("favorites") or []:
        if isinstance(item, str) and item.strip() and item not in favs:
            favs.append(item.strip())
    state["favorites"] = favs
    recent = []
    seen = set()
    for ent in raw.get("recent") or []:
        if not isinstance(ent, Mapping):
            continue
        did = ent.get("device_id")
        if not isinstance(did, str) or not did.strip() or did in seen:
            continue
        seen.add(did)
        recent.append({"device_id": did.strip(), "revision_id": str(ent.get("revision_id") or ""),
                       "at": str(ent.get("at") or "")})
        if len(recent) >= MAX_RECENT:
            break
    state["recent"] = recent
    bindings = {}
    raw_bindings = raw.get("bindings")
    if isinstance(raw_bindings, Mapping):
        for scope, ent in raw_bindings.items():
            if not isinstance(scope, str) or not scope.strip() or not isinstance(ent, Mapping):
                continue
            did = ent.get("device_id"); rid = ent.get("revision_id")
            if not isinstance(did, str) or not did.strip() or not isinstance(rid, str) or not rid.strip():
                continue
            bindings[scope.strip()] = {
                "scope": scope.strip(), "device_id": did.strip(), "revision_id": rid.strip(),
                "board_model": str(ent.get("board_model") or ""), "board_uid": str(ent.get("board_uid") or ""),
                "board_label": str(ent.get("board_label") or ""), "simulated": bool(ent.get("simulated", False)),
                "updated_utc": str(ent.get("updated_utc") or ""),
            }
    state["bindings"] = bindings
    state["profile"] = _sanitize_profile_state(raw.get("profile"))
    state["updated_utc"] = str(raw.get("updated_utc") or "")
    return state


def _touch_recent_in_state(state: dict, device_id: str, revision_id: str, stamp: str) -> None:
    entries = [ent for ent in state.get("recent", []) if ent.get("device_id") != device_id]
    entries.insert(0, {"device_id": device_id, "revision_id": revision_id or "", "at": stamp})
    state["recent"] = entries[:MAX_RECENT]


# --------------------------------------------------------------------------- library service | ZH: 库服务
class SensorLibrary:
    """ZH: 本地传感器器件库。设备文件在 root/devices/<uuid>.json，状态/缓存（收藏、最近、上次选择）在 root/library_state.json。
    EN: Local sensor device library. Device files live in root/devices/<uuid>.json; state/cache (favorites, recent, last used) in root/library_state.json.
    """

    def __init__(self, root=None, *, now: Callable[[], str] | None = None):
        env = os.environ.get("ARRAYREADER_SENSOR_LIBRARY", "").strip()
        self.root = Path(root) if root is not None else (Path(env) if env else default_library_dir())
        self.devices_dir = self.root / "devices"
        self.state_path = self.root / "library_state.json"
        self._now = now if callable(now) else utc_now
        self._lock = threading.RLock()
        self._devices: dict[str, Device] = {}
        self._problems: list[LoadProblem] = []
        self._state: dict | None = None
        self._state_problem = ""
        self._session_bindings: dict[str, BindingRef] = {}
        self._session_profile_active: dict[str, dict] = {}
        self._session_profile_fixed: dict[str, dict] = {}
        self._loaded = False
        self._generation = 0

    # ---------------------------------------------------------------- introspection
    @property
    def generation(self) -> int:
        "ZH: 数据变化计数，供 UI 搜索缓存失效。 EN: Data-change counter for UI search-cache invalidation."
        return self._generation

    @property
    def problems(self) -> list[LoadProblem]:
        return [copy.deepcopy(p) for p in self._problems]

    @property
    def state_problem(self) -> str:
        return self._state_problem

    def _bump(self) -> None:
        self._generation += 1

    def _device_path(self, device_id: str) -> Path:
        cid = _canonical_uuid(device_id)
        return self.devices_dir / (cid + ".json")

    # ---------------------------------------------------------------- loading | ZH: 加载
    def load_all(self, *, refresh: bool = True) -> dict[str, Device]:
        "ZH: 扫描器件文件；损坏/非法/重复 UUID 的单条跳过并记入 problems，其余仍可用。 EN: Scan device files; corrupt/invalid/duplicate-UUID entries are skipped and recorded in problems while the rest stay usable."
        with self._lock:
            devices: dict[str, Device] = {}
            problems: list[LoadProblem] = []
            try:
                paths = sorted(self.devices_dir.glob("*.json")) if self.devices_dir.is_dir() else []
            except OSError as exc:
                paths = []
                problems.append(LoadProblem(str(self.devices_dir), self.devices_dir.name,
                                             _t("sensor.lib.dir_unreadable", _0=str(exc)), "io"))
            for path in paths:
                if path.name.startswith("."):
                    continue
                try:
                    raw_bytes = path.read_bytes()
                    doc = _read_json_file(path)
                    dev = _device_from_dict(doc)
                    dev.etag = hashlib.sha256(raw_bytes).hexdigest()
                except Exception as exc:
                    problems.append(LoadProblem(str(path), path.name, _error_text(exc), "corrupt"))
                    continue
                if dev.device_id in devices:
                    problems.append(LoadProblem(
                        str(path), path.name,
                        _t("sensor.lib.duplicate_uuid_on_disk", _0=dev.device_id, _1=devices[dev.device_id].name),
                        "duplicate_id"))
                    continue
                devices[dev.device_id] = dev
            self._devices = devices
            self._problems = problems
            self._state = self._read_state_fresh()
            self._loaded = True
            self._bump()
            return {k: copy.deepcopy(v) for k, v in self._devices.items()}

    def reload(self) -> dict[str, Device]:
        return self.load_all()

    def _ensure_loaded(self) -> None:
        if not self._loaded:
            self.load_all()

    # ---------------------------------------------------------------- state | ZH: 状态
    def _read_state_fresh(self) -> dict:
        if not self.state_path.is_file():
            self._state_problem = ""
            return _default_state()
        try:
            doc = _read_json_file(self.state_path, max_bytes=MAX_STATE_FILE_BYTES)
            state = _sanitize_state(doc)
            if doc.get("kind") != STATE_KIND or doc.get("schema_version") != STATE_SCHEMA_VERSION:
                self._state_problem = _t("sensor.lib.state_invalid")
            else:
                self._state_problem = ""
            return state
        except Exception as exc:
            self._state_problem = _error_text(exc)
            return _default_state()

    def _update_state(self, mutator) -> dict:
        with self._lock:
            state = self._read_state_fresh()
            mutator(state)
            state["schema_version"] = STATE_SCHEMA_VERSION
            state["kind"] = STATE_KIND
            state["updated_utc"] = self._now()
            _atomic_write_json(self.state_path, state, validate=_validate_state_payload, max_bytes=MAX_STATE_FILE_BYTES)
            self._state = _sanitize_state(state)
            self._bump()
            return copy.deepcopy(self._state)

    def _state_or_load(self) -> dict:
        self._ensure_loaded()
        if self._state is None:
            self._state = self._read_state_fresh()
        return copy.deepcopy(self._state)

    # ---------------------------------------------------------------- reading | ZH: 读取
    def get_device(self, device_id) -> Device | None:
        "ZH: 按 UUID 读取（含归档）；也接受 Device 对象。 EN: Read by UUID (including archived); accepts a Device object too."
        self._ensure_loaded()
        if isinstance(device_id, Device):
            device_id = device_id.device_id
        cid = _try_canonical_uuid(device_id)
        if cid is None:
            return None
        dev = self._devices.get(cid)
        return copy.deepcopy(dev) if dev is not None else None

    def _fresh_device(self, device_id) -> tuple[Device | None, str]:
        cid = _canonical_uuid(device_id)
        path = self.devices_dir / (cid + ".json")
        if not path.is_file():
            return None, ""
        raw_bytes = path.read_bytes()
        doc = _read_json_file(path)
        dev = _device_from_dict(doc)
        return dev, hashlib.sha256(raw_bytes).hexdigest()

    def _read_current_device(self, device_id) -> Device:
        cid = _canonical_uuid(device_id)
        try:
            dev, etag = self._fresh_device(cid)
        except SensorLibraryError:
            raise
        except Exception as exc:
            raise SensorLibraryError(_t("sensor.lib.read_failed", _0=cid, _1=_error_text(exc))) from exc
        if dev is None:
            raise DeviceNotFoundError(_t("sensor.lib.device_not_found", _0=cid))
        dev.etag = etag
        return dev

    def list_devices(self, *, include_archived: bool = False) -> list[Device]:
        return self.search_devices("", include_archived=include_archived)

    def search_devices(self, query: str = "", *, include_archived: bool = False,
                       favorites_only: bool = False, recent_only: bool = False) -> list[Device]:
        """ZH: 按名称、型号、编号、标签、厂家、批次、标定编号检索（空格分词全部命中）；最近使用优先，其次名称。
        EN: Search name, model, serial, tags, vendor, batch and calibration id (all whitespace terms must hit); recent first, then name.
        """
        with self._lock:
            self._ensure_loaded()
            state = self._state or _default_state()
            favs = set(state.get("favorites", []))
            recent_rank: dict[str, int] = {}
            for i, ent in enumerate(state.get("recent", [])):
                did = ent.get("device_id")
                if did and did not in recent_rank:
                    recent_rank[did] = i
            tokens = [t for t in str(query or "").casefold().split() if t]
            out: list[Device] = []
            for dev in self._devices.values():
                if dev.archived and not include_archived:
                    continue
                if favorites_only and dev.device_id not in favs:
                    continue
                if recent_only and dev.device_id not in recent_rank:
                    continue
                if tokens:
                    cal_ids = [r.calibration_id for r in dev.revisions]
                    combo_words = []
                    for c in dev.combos:
                        combo_words += [str(c.get("name") or ""), str(c.get("adapter") or ""),
                                        str((c.get("wiring") or {}).get("name") or ""),
                                        str((c.get("wiring") or {}).get("adapter") or ""),
                                        str((c.get("path") or {}).get("note") or "")]
                    hay = " ".join([dev.name, dev.model, dev.serial, dev.vendor, dev.batch,
                                    dev.short_code, device_short_code(dev), dev.adapter,
                                    " ".join(dev.tags), " ".join(cal_ids),
                                    " ".join(combo_words)]).casefold()
                    if not all(t in hay for t in tokens):
                        continue
                out.append(dev)
            out.sort(key=lambda d: (recent_rank.get(d.device_id, 10 ** 9), d.name.casefold(), d.device_id))
            return [copy.deepcopy(d) for d in out]

    def find_same_name(self, name: str, *, exclude_device_id: str = "") -> list[Device]:
        self._ensure_loaded()
        norm = str(name or "").strip().casefold()
        skip = _try_canonical_uuid(exclude_device_id) if exclude_device_id else None
        return [copy.deepcopy(d) for d in self._devices.values()
                if d.name.casefold() == norm and d.device_id != skip]

    def find_identical_curve(self, points_or_curve) -> list[dict]:
        "ZH: 按规范化点摘要查找库中相同曲线。 EN: Find identical curves in the library by normalised-point digest."
        self._ensure_loaded()
        pts = points_or_curve.points if isinstance(points_or_curve, Curve) else points_or_curve
        digest = points_digest(pts)
        out = []
        for dev in self._devices.values():
            for rev in dev.revisions:
                if rev.data_digest == digest:
                    out.append({"device_id": dev.device_id, "device_name": dev.name,
                                "revision_id": rev.revision_id, "display_version": rev.display_version,
                                "archived": dev.archived})
        return out

    def favorites(self) -> list[str]:
        return list(self._state_or_load().get("favorites", []))

    def is_favorite(self, device_id) -> bool:
        cid = _try_canonical_uuid(device_id)
        return bool(cid and cid in self._state_or_load().get("favorites", []))

    def recent(self) -> list[dict]:
        return copy.deepcopy(self._state_or_load().get("recent", []))

    def set_favorite(self, device_id, favorite: bool = True) -> bool:
        with self._lock:
            self._ensure_loaded()
            cid = _canonical_uuid(device_id if not isinstance(device_id, Device) else device_id.device_id)
            if cid not in self._devices:
                raise DeviceNotFoundError(_t("sensor.lib.device_not_found", _0=cid))
            flag = bool(favorite)

            def _mut(st):
                favs = [x for x in st.get("favorites", []) if x != cid]
                if flag:
                    favs.append(cid)
                st["favorites"] = favs
            self._update_state(_mut)
            return flag

    def touch_recent(self, device_id, revision_id: str = "", *, at: str | None = None) -> dict:
        with self._lock:
            self._ensure_loaded()
            cid = _canonical_uuid(device_id if not isinstance(device_id, Device) else device_id.device_id)
            dev = self._devices.get(cid)
            if dev is None:
                raise DeviceNotFoundError(_t("sensor.lib.device_not_found", _0=cid))
            rid = revision_id or dev.default_revision_id
            if dev.revision(rid) is None:
                raise RevisionNotFoundError(_t("sensor.lib.revision_not_found", _0=rid))
            stamp = at or self._now()

            def _mut(st):
                _touch_recent_in_state(st, cid, rid, stamp)
            state = self._update_state(_mut)
            return copy.deepcopy(state["recent"][0])

    # ---------------------------------------------------------------- writing | ZH: 写入
    def _load_for_write(self, device_id, etag=None) -> tuple[Device, str]:
        """ZH: 乐观并发：以调用方 etag（缺省用本实例缓存 etag）为基线，与磁盘实际 etag 比较；不一致抛冲突且不写盘。
        EN: Optimistic concurrency: compare caller etag (default: this instance's cached etag) with the actual disk etag; mismatch raises a conflict and writes nothing.
        """
        self._ensure_loaded()
        cid = _canonical_uuid(device_id if not isinstance(device_id, Device) else device_id.device_id)
        cached = self._devices.get(cid)
        base = etag if etag not in (None, "") else (cached.etag if cached is not None else None)
        try:
            disk, actual = self._fresh_device(cid)
        except SensorLibraryError:
            raise
        except Exception as exc:
            raise SensorLibraryError(_t("sensor.lib.read_failed", _0=cid, _1=_error_text(exc))) from exc
        if disk is None:
            if cached is None and base is None:
                raise DeviceNotFoundError(_t("sensor.lib.device_not_found", _0=cid))
            raise DeviceConflictError(_t("sensor.lib.conflict_deleted"), device_id=cid,
                                      expected_etag=base or "", actual_etag="", current=None)
        disk.etag = actual
        if base is not None and actual != base:
            raise DeviceConflictError(_t("sensor.lib.conflict_changed"), device_id=cid,
                                      expected_etag=base, actual_etag=actual, current=copy.deepcopy(disk))
        return disk, actual

    def _commit_device(self, device: Device, *, expected_actual: str | None = None) -> Device:
        if expected_actual is not None:
            try:
                disk, actual = self._fresh_device(device.device_id)
            except SensorLibraryError:
                raise
            except Exception as exc:
                raise SensorLibraryError(_t("sensor.lib.read_failed", _0=device.device_id, _1=_error_text(exc))) from exc
            if disk is None or actual != expected_actual:
                raise DeviceConflictError(_t("sensor.lib.conflict_changed"), device_id=device.device_id,
                                          expected_etag=expected_actual, actual_etag=actual or "",
                                          current=copy.deepcopy(disk) if disk else None)
        payload = _device_to_dict(device)
        etag, _ = _atomic_write_json(self._device_path(device.device_id), payload,
                                     validate=_validate_device_payload, max_bytes=MAX_DEVICE_FILE_BYTES)
        device.etag = etag
        self._devices[device.device_id] = copy.deepcopy(device)
        self._bump()
        return copy.deepcopy(device)

    def _insert_new_device(self, device: Device) -> Device:
        self._ensure_loaded()
        path = self._device_path(device.device_id)
        if device.device_id in self._devices or path.exists():
            existing = self._devices.get(device.device_id)
            raise DuplicateDeviceIdError(_t("sensor.lib.duplicate_uuid", _0=device.device_id),
                                         existing=copy.deepcopy(existing) if existing else None,
                                         incoming=copy.deepcopy(device))
        return self._commit_device(device)

    @staticmethod
    def _coerce_revision(revision) -> Revision:
        if isinstance(revision, Revision):
            return make_revision(
                revision.points, method=revision.method, direction=revision.direction_code,
                direction_raw=revision.direction_raw, input_unit_r=revision.input_unit_r,
                input_unit_p=revision.input_unit_p, calibration_id=revision.calibration_id,
                source_name=revision.source_name, source_date=revision.source_date,
                notes=revision.notes, label=revision.label, revision_id=revision.revision_id,
                display_version=revision.display_version, created_utc=revision.created_utc,
                resistance_basis=revision.resistance_basis, basis_note=revision.basis_note,
                compat=revision.compat, linked_model=revision.linked_model)
        if isinstance(revision, Mapping):
            return _revision_from_dict(revision)
        raise ValidationError(_t("sensor.lib.invalid_revision", _0="?"))

    def _require_editable(self, device: Device) -> None:
        if device.archived:
            raise SensorLibraryError(_t("sensor.lib.archived_readonly"))

    def create_device(self, name: str, revisions=None, *, model: str = "", vendor: str = "",
                      batch: str = "", serial: str = "", tags=None, notes: str = "",
                      array_rows=None, array_cols=None, device_id: str | None = None,
                      default_revision_id: str = "", created_utc: str = "", updated_utc: str = "") -> Device:
        "ZH: 新建器件（至少一个有效修订）；名称不是主键，重复名称由调用方决定是否允许。 EN: Create a device (at least one valid revision); names are not keys and callers decide about duplicates."
        with self._lock:
            self._ensure_loaded()
            if revisions is None:
                revs_in = []
            elif isinstance(revisions, (list, tuple)):
                revs_in = list(revisions)
            else:
                revs_in = [revisions]
            if not revs_in:
                raise ValidationError(_t("sensor.lib.revisions_required"))
            coerced = [self._coerce_revision(r) for r in revs_in]
            cid = new_device_id() if not device_id else _canonical_uuid(device_id)
            dev = _build_device(
                device_id=cid, name=name, revisions=coerced,
                default_revision_id=default_revision_id, model=model, vendor=vendor,
                batch=batch, serial=serial, tags=tags, notes=notes,
                array_rows=array_rows, array_cols=array_cols,
                created_utc=created_utc or self._now(), updated_utc=updated_utc or self._now())
            return self._insert_new_device(dev)

    # ---------------------------------------------------------------- 12 sensor profiles | ZH: 12 传感器档案
    def next_short_code(self, *, exclude_device_id: str = "") -> str:
        "ZH: 生成下一个未被占用的短号 S01、S02…；短号不是主键，仅便于实体贴标与键入。 EN: Next unused short code S01, S02…; short codes are labels, never primary keys."
        with self._lock:
            self._ensure_loaded()
            used = {d.short_code.casefold() for d in self._devices.values()
                    if d.short_code and d.device_id != exclude_device_id}
            n = 1
            while ("s%02d" % n) in used:
                n += 1
            return "S%02d" % n

    def short_code_owner(self, short_code: str, *, exclude_device_id: str = "") -> Device | None:
        with self._lock:
            self._ensure_loaded()
            key = _clean_short_code(short_code, allow_empty=True).casefold()
            if not key:
                return None
            for dev in self._devices.values():
                if dev.device_id != exclude_device_id and dev.short_code.casefold() == key:
                    return copy.deepcopy(dev)
            return None

    def find_by_short_code(self, text: str) -> Device | None:
        "ZH: 直接键入短号查找（大小写不敏感）；旧器件也支持只读回退短号。 EN: Direct short-code lookup (case-insensitive); legacy devices resolve through the read-only fallback."
        key = _clean_short_code(text, allow_empty=True).casefold()
        if not key:
            return None
        with self._lock:
            self._ensure_loaded()
            for dev in self._devices.values():
                if dev.short_code and dev.short_code.casefold() == key:
                    return copy.deepcopy(dev)
            for dev in self._devices.values():
                if device_short_code(dev).casefold() == key:
                    return copy.deepcopy(dev)
            return None

    def create_profile(self, name: str, *, rows: int | None = None, cols: int | None = None,
                       short_code: str = "", model: str = "", vendor: str = "", batch: str = "",
                       serial: str = "", tags=None, notes: str = "", adapter: str = "",
                       curve: Curve | None = None, revision=None, method: str = "pchip",
                       resistance_basis: str = BASIS_LEGACY, basis_note: str = "",
                       compat=None, linked_model=None, label: str = "", display_version: str = "v1",
                       zero_load=None, line_resistances=None, combos=None,
                       device_id: str | None = None,
                       created_utc: str = "", updated_utc: str = "") -> Device:
        """ZH: 新建传感器样片档案（允许无曲线=仅电阻，绝不伪造修订或零线阻）；短号为空时自动分配。 EN: Create a sensor profile (may have no curve = resistance-only; never fabricates a revision or zero line resistance); empty short code is auto-assigned."""
        with self._lock:
            self._ensure_loaded()
            revs: list[Revision] = []
            if curve is not None and revision is not None:
                raise ValidationError(_t("sensor.profile.combo_invalid"))
            if curve is not None:
                revs = [revision_from_curve(curve, method=method, label=label, display_version=display_version,
                                            resistance_basis=resistance_basis, basis_note=basis_note,
                                            compat=compat, linked_model=linked_model)]
            elif revision is not None:
                revs = [self._coerce_revision(revision)]
            cid = new_device_id() if not device_id else _canonical_uuid(device_id)
            sc = _clean_short_code(short_code, allow_empty=True)
            if sc:
                owner = self.short_code_owner(sc)
                if owner is not None:
                    raise ValidationError(_t("sensor.profile.short_code_conflict", _0=sc, _1=owner.name))
            else:
                sc = self.next_short_code()
            dev = _build_device(
                device_id=cid, name=name, revisions=revs,
                default_revision_id=(revs[0].revision_id if revs else ""),
                model=model, vendor=vendor, batch=batch, serial=serial,
                tags=tags, notes=notes, array_rows=rows, array_cols=cols,
                created_utc=created_utc or self._now(), updated_utc=updated_utc or self._now(),
                short_code=sc, adapter=adapter, profile_version=PROFILE_VERSION,
                zero_load=zero_load, line_resistances=line_resistances, combos=combos,
                allow_empty_revisions=True)
            return self._insert_new_device(dev)

    def set_zero_load(self, device_id, zero_load, *, etag: str | None = None) -> Device:
        "ZH: 写入/清除 R0 无载参考（必须已带 explicit=True 的显式采集版本；绝不自动采集或相减）。 EN: Set/clear the R0 zero-load reference (versions must carry explicit=True; never auto-acquired or subtracted)."
        with self._lock:
            disk, actual = self._load_for_write(device_id, etag)
            self._require_editable(disk)
            payload = _device_to_dict(disk)
            payload["zero_load"] = zero_load
            payload["profile_version"] = max(int(disk.profile_version or 0), PROFILE_VERSION)
            payload["updated_utc"] = self._now()
            return self._commit_device(_device_from_dict(payload), expected_actual=actual)

    def set_line_resistances(self, device_id, line_resistances, *, etag: str | None = None) -> Device:
        "ZH: 写入/清除阵列内部行列线阻（仅记录，不启用补偿）。 EN: Set/clear internal line resistances (record only; compensation stays disabled)."
        with self._lock:
            disk, actual = self._load_for_write(device_id, etag)
            self._require_editable(disk)
            payload = _device_to_dict(disk)
            payload["line_resistances"] = line_resistances
            payload["profile_version"] = max(int(disk.profile_version or 0), PROFILE_VERSION)
            payload["updated_utc"] = self._now()
            return self._commit_device(_device_from_dict(payload), expected_actual=actual)

    def add_combo(self, device_id, combo: Mapping | None = None, *, name: str = "",
                  revision_id: str = "", wiring=None, geometry=None, path=None,
                  compensation=None, compatibility=None, adapter: str = "",
                  note: str = "", combo_id: str = "", etag: str | None = None) -> tuple[Device, dict]:
        "ZH: 为样片追加一套使用组合（保留其它组合与历史，不覆盖）。 EN: Append one usage combination to a profile (keeps all other combos/history; never overwrites)."
        with self._lock:
            disk, actual = self._load_for_write(device_id, etag)
            self._require_editable(disk)
            if len(disk.combos) >= MAX_COMBOS:
                raise ValidationError(_t("sensor.profile.combo_limit", _0=MAX_COMBOS))
            raw = dict(combo) if isinstance(combo, Mapping) else {}
            raw.setdefault("name", name)
            raw.setdefault("revision_id", revision_id)
            if wiring is not None:
                raw["wiring"] = wiring
            if geometry is not None:
                raw["geometry"] = geometry
            if path is not None:
                raw["path"] = path
            if compensation is not None:
                raw["compensation"] = compensation
            if compatibility is not None:
                raw["compatibility"] = compatibility
            if adapter:
                raw["adapter"] = adapter
            if note:
                raw["note"] = note
            cleaned = _clean_combo(raw, revisions=disk.revisions, rows=disk.array_rows,
                                   cols=disk.array_cols, now=self._now(), combo_id=combo_id)
            if any(c["combo_id"] == cleaned["combo_id"] for c in disk.combos):
                raise ValidationError(_t("sensor.profile.combo_duplicate", _0=cleaned["combo_id"]))
            disk.combos.append(cleaned)
            disk.profile_version = max(int(disk.profile_version or 0), PROFILE_VERSION)
            disk.updated_utc = self._now()
            saved = self._commit_device(disk, expected_actual=actual)
            return saved, copy.deepcopy(cleaned)

    def update_combo(self, device_id, combo_id: str, *, etag: str | None = None, **fields) -> tuple[Device, dict]:
        "ZH: 更新一套组合（保留 combo_id 与创建时间）；未给出的字段保持不变。 EN: Update one combination (keeps combo_id/created time); unspecified fields stay unchanged."
        with self._lock:
            disk, actual = self._load_for_write(device_id, etag)
            self._require_editable(disk)
            idx = next((i for i, c in enumerate(disk.combos) if c["combo_id"] == combo_id), None)
            if idx is None:
                raise SensorLibraryError(_t("sensor.profile.combo_missing", _0=str(combo_id)))
            merged = copy.deepcopy(disk.combos[idx])
            merged.update(fields)
            merged["combo_id"] = combo_id
            merged["created_utc"] = disk.combos[idx].get("created_utc", "")
            cleaned = _clean_combo(merged, revisions=disk.revisions, rows=disk.array_rows,
                                   cols=disk.array_cols, now=self._now(), combo_id=combo_id)
            disk.combos[idx] = cleaned
            disk.updated_utc = self._now()
            saved = self._commit_device(disk, expected_actual=actual)
            return saved, copy.deepcopy(cleaned)

    def remove_combo(self, device_id, combo_id: str, *, confirm: bool = False,
                     etag: str | None = None) -> Device:
        "ZH: 删除组合；若被本机上次使用/固定授权引用需显式确认并同时撤销授权。 EN: Remove a combination; if referenced by local last-used/fixed state, explicit confirmation is required and the local reference is revoked."
        with self._lock:
            disk, actual = self._load_for_write(device_id, etag)
            self._require_editable(disk)
            refs = self.profile_references(disk.device_id, combo_id=combo_id)
            if refs and not confirm:
                raise ConfirmationRequiredError(_t("sensor.profile.combo_referenced", _0=combo_id, _1=len(refs)))
            before = len(disk.combos)
            disk.combos = [c for c in disk.combos if c["combo_id"] != combo_id]
            if len(disk.combos) == before:
                raise SensorLibraryError(_t("sensor.profile.combo_missing", _0=str(combo_id)))
            disk.updated_utc = self._now()
            saved = self._commit_device(disk, expected_actual=actual)
            self._drop_profile_combo_refs(disk.device_id, combo_id)
            return saved

    def create_device_from_curve(self, curve: Curve, name: str | None = None, *, method: str = "pchip",
                                 model: str = "", vendor: str = "", batch: str = "", serial: str = "",
                                 tags=None, notes=None, array_rows=None, array_cols=None,
                                 label: str = "", display_version: str = "v1",
                                 device_id: str | None = None) -> Device:
        "ZH: 由已解析曲线建档（点已规范化；原始输入单位仅存元数据，不再换算）。 EN: Create a device from a parsed curve (normalised points; input units are metadata only, never rescaled)."
        rev = revision_from_curve(curve, method=method, label=label, notes=notes, display_version=display_version)
        return self.create_device(name if name is not None else suggest_device_name(curve), [rev],
                                  model=model, vendor=vendor, batch=batch, serial=serial, tags=tags,
                                  notes=(rev.notes if notes is None else notes),
                                  array_rows=array_rows, array_cols=array_cols, device_id=device_id)

    def create_device_from_import(self, imp, name: str | None = None, *, method: str = "pchip",
                                  model: str = "", vendor: str = "", batch: str = "", serial: str = "",
                                  tags=None, notes=None, array_rows=None, array_cols=None,
                                  label: str = "", display_version: str = "v1",
                                  device_id: str | None = None) -> Device:
        "ZH: 由 CalibrationImport 建档，保留原始输入单位（MPa/kΩ 等）。 EN: Create a device from CalibrationImport, keeping original input units (MPa/kΩ etc.)."
        rev = revision_from_import(imp, method=method, label=label, notes=notes, display_version=display_version)
        return self.create_device(name if name is not None else suggest_device_name(imp.curve), [rev],
                                  model=model, vendor=vendor, batch=batch, serial=serial, tags=tags,
                                  notes=(rev.notes if notes is None else notes),
                                  array_rows=array_rows, array_cols=array_cols, device_id=device_id)

    def create_device_from_snapshot(self, snapshot, name: str | None = None, *, method=None,
                                    model: str = "", vendor: str = "", batch: str = "", serial: str = "",
                                    tags=None, notes=None, array_rows=None, array_cols=None,
                                    label: str = "", display_version: str = "v1",
                                    device_id: str | None = None) -> Device:
        "ZH: 从已绑定曲线快照另存为新器件（旧点值已是 Ω/kPa，不再乘倍率）。 EN: Save a bound-curve snapshot as a new device (old points are already Ω/kPa and are never rescaled)."
        rev = revision_from_snapshot(snapshot, method=method or snapshot.get("method") if isinstance(snapshot, Mapping) else method,
                                     display_version=display_version, label=label)
        if notes is not None:
            rev.notes = _clean_text(notes, max_len=MAX_NOTES_LENGTH, field_name="notes")
        fallback = _t("sensor.lib.untitled")
        nm = name if name is not None else (str(snapshot.get("device_name") or "") if isinstance(snapshot, Mapping) else "")
        nm = (nm or rev.calibration_id or fallback).strip()[:MAX_NAME_LENGTH]
        return self.create_device(nm, [rev], model=model, vendor=vendor, batch=batch, serial=serial,
                                  tags=tags, notes=rev.notes, array_rows=array_rows,
                                  array_cols=array_cols, device_id=device_id)

    def add_revision(self, device_id, revision, *, set_default: bool = False,
                     display_version: str | None = None, revision_id: str | None = None,
                     etag: str | None = None) -> Device:
        "ZH: 追加修订并保留全部旧版本；默认不改默认修订、不改任何板卡绑定。 EN: Append a revision keeping all old versions; by default neither the default revision nor any board binding changes."
        with self._lock:
            disk, actual = self._load_for_write(device_id, etag)
            self._require_editable(disk)
            new_rev = self._coerce_revision(revision)
            if display_version not in (None, ""):
                new_rev.display_version = _clean_text(display_version, max_len=80, field_name="display_version")
            if revision_id not in (None, ""):
                new_rev.revision_id = _clean_text(revision_id, max_len=120, field_name="revision_id")
            if new_rev.revision_id in {r.revision_id for r in disk.revisions}:
                raise ValidationError(_t("sensor.lib.duplicate_revision_id", _0=new_rev.revision_id))
            used_versions = {r.display_version for r in disk.revisions}
            if not new_rev.display_version:
                new_rev.display_version = _next_display_version(used_versions)
            elif new_rev.display_version in used_versions:
                raise ValidationError(_t("sensor.lib.duplicate_display_version", _0=new_rev.display_version))
            disk.revisions.append(new_rev)
            if set_default:
                disk.default_revision_id = new_rev.revision_id
            disk.updated_utc = self._now()
            return self._commit_device(disk, expected_actual=actual)

    def add_revision_from_curve(self, device_id, curve: Curve, *, method: str = "pchip",
                                display_version: str | None = None, set_default: bool = False,
                                notes=None, label: str = "", etag: str | None = None) -> Device:
        rev = revision_from_curve(curve, method=method, label=label, notes=notes,
                                  display_version=display_version or "")
        return self.add_revision(device_id, rev, set_default=set_default, display_version=display_version,
                                 etag=etag)

    def add_revision_from_snapshot(self, device_id, snapshot, *, method=None,
                                   display_version: str | None = None, set_default: bool = False,
                                   notes=None, label: str = "", etag: str | None = None) -> Device:
        rev = revision_from_snapshot(snapshot, method=method, display_version=display_version or "", label=label)
        if notes is not None:
            rev.notes = _clean_text(notes, max_len=MAX_NOTES_LENGTH, field_name="notes")
        return self.add_revision(device_id, rev, set_default=set_default,
                                 display_version=display_version, etag=etag)

    def update_metadata(self, device_id, *, name=_UNSET, model=_UNSET, vendor=_UNSET, batch=_UNSET,
                        serial=_UNSET, tags=_UNSET, notes=_UNSET, array_rows=_UNSET,
                        array_cols=_UNSET, etag: str | None = None, short_code=_UNSET,
                        adapter=_UNSET, zero_load=_UNSET, line_resistances=_UNSET,
                        combos=_UNSET, profile_version=_UNSET) -> Device:
        "ZH: 编辑名称/元数据；器件 UUID 与修订 ID 不变，故已有绑定/记录不会失配。 EN: Edit name/metadata; device UUID and revision ids stay stable so existing bindings/records keep matching."
        with self._lock:
            disk, actual = self._load_for_write(device_id, etag)
            self._require_editable(disk)
            payload = _device_to_dict(disk)
            if name is not _UNSET:
                payload["name"] = name
            if model is not _UNSET:
                payload["model"] = model
            if vendor is not _UNSET:
                payload["vendor"] = vendor
            if batch is not _UNSET:
                payload["batch"] = batch
            if serial is not _UNSET:
                payload["serial"] = serial
            if tags is not _UNSET:
                payload["tags"] = tags
            if notes is not _UNSET:
                payload["notes"] = notes
            if array_rows is not _UNSET:
                payload["array_rows"] = array_rows
            if array_cols is not _UNSET:
                payload["array_cols"] = array_cols
            if short_code is not _UNSET:
                sc = _clean_short_code(short_code, allow_empty=True)
                if sc:
                    owner = self.short_code_owner(sc, exclude_device_id=disk.device_id)
                    if owner is not None:
                        raise ValidationError(_t("sensor.profile.short_code_conflict", _0=sc, _1=owner.name))
                payload["short_code"] = sc
            if adapter is not _UNSET:
                payload["adapter"] = adapter
            if zero_load is not _UNSET:
                payload["zero_load"] = zero_load
                payload["profile_version"] = max(int(disk.profile_version or 0), PROFILE_VERSION)
            if line_resistances is not _UNSET:
                payload["line_resistances"] = line_resistances
                payload["profile_version"] = max(int(disk.profile_version or 0), PROFILE_VERSION)
            if combos is not _UNSET:
                payload["combos"] = combos
                payload["profile_version"] = max(int(disk.profile_version or 0), PROFILE_VERSION)
            if profile_version is not _UNSET:
                payload["profile_version"] = profile_version
            payload["updated_utc"] = self._now()
            patched = _device_from_dict(payload)
            return self._commit_device(patched, expected_actual=actual)

    def rename_device(self, device_id, new_name: str, *, etag: str | None = None) -> Device:
        return self.update_metadata(device_id, name=new_name, etag=etag)

    def set_default_revision(self, device_id, revision_id: str, *, etag: str | None = None) -> Device:
        "ZH: 切换默认修订；不自动替换任何板卡正在使用的版本或快照。 EN: Change the default revision; never replaces any board's active version or snapshot."
        with self._lock:
            disk, actual = self._load_for_write(device_id, etag)
            self._require_editable(disk)
            rev = disk.revision(revision_id)
            if rev is None:
                raise RevisionNotFoundError(_t("sensor.lib.revision_not_found", _0=str(revision_id)))
            if disk.default_revision_id == rev.revision_id:
                return copy.deepcopy(disk)
            disk.default_revision_id = rev.revision_id
            disk.updated_utc = self._now()
            return self._commit_device(disk, expected_actual=actual)

    def duplicate_device(self, device_id, new_name: str | None = None, *, etag: str | None = None) -> Device:
        "ZH: 复制成新器件：新 UUID、新修订 ID，保留显示版本与数据；原器件不受影响。 EN: Copy as a new device: new UUID and new revision ids while keeping display versions and data; the original is untouched."
        with self._lock:
            disk, _actual = self._load_for_write(device_id, etag)
            mapping = {}
            revs = []
            for rev in disk.revisions:
                new_rid = new_revision_id()
                mapping[rev.revision_id] = new_rid
                revs.append(make_revision(
                    rev.points, method=rev.method, direction=rev.direction_code,
                    direction_raw=rev.direction_raw, input_unit_r=rev.input_unit_r,
                    input_unit_p=rev.input_unit_p, calibration_id=rev.calibration_id,
                    source_name=rev.source_name, source_date=rev.source_date,
                    notes=rev.notes, label=rev.label, revision_id=new_rid,
                    display_version=rev.display_version, created_utc=rev.created_utc,
                    resistance_basis=rev.resistance_basis, basis_note=rev.basis_note,
                    compat=rev.compat, linked_model=rev.linked_model))
            now = self._now()
            nm = new_name if new_name is not None else (disk.name + " (2)")
            dev = _build_device(
                device_id=new_device_id(), name=nm, revisions=revs,
                default_revision_id=mapping.get(disk.default_revision_id, revs[0].revision_id),
                model=disk.model, vendor=disk.vendor, batch=disk.batch, serial=disk.serial,
                tags=disk.tags, notes=disk.notes, array_rows=disk.array_rows,
                array_cols=disk.array_cols, created_utc=now, updated_utc=now)
            return self._insert_new_device(dev)

    def add_revision_from_snapshot_copy(self, device_id, snapshot, **kwargs):  # pragma: no cover - alias
        return self.add_revision_from_snapshot(device_id, snapshot, **kwargs)

    # ---------------------------------------------------------------- archive / delete | ZH: 归档/删除
    def archive_device(self, device_id, *, etag: str | None = None) -> Device:
        "ZH: 归档：保留全部修订与历史；归档后默认列表不显示，修改需先取消归档；不影响已有快照/记录。 EN: Archive: keep every revision and history; hidden from default lists and read-only until unarchived; existing snapshots/records are untouched."
        with self._lock:
            disk, actual = self._load_for_write(device_id, etag)
            if disk.archived:
                return copy.deepcopy(disk)
            disk.archived = True
            disk.archived_utc = self._now()
            disk.updated_utc = self._now()
            return self._commit_device(disk, expected_actual=actual)

    def unarchive_device(self, device_id, *, etag: str | None = None) -> Device:
        with self._lock:
            disk, actual = self._load_for_write(device_id, etag)
            if not disk.archived:
                return copy.deepcopy(disk)
            disk.archived = False
            disk.archived_utc = ""
            disk.updated_utc = self._now()
            return self._commit_device(disk, expected_actual=actual)

    def delete_impact(self, device_id) -> dict:
        "ZH: 删除前影响：修订数、引用绑定（含会话）、收藏/归档状态。 EN: Pre-delete impact: revision count, binding references (including session), favorite/archive state."
        with self._lock:
            self._ensure_loaded()
            cid = _canonical_uuid(device_id if not isinstance(device_id, Device) else device_id.device_id)
            dev = self._devices.get(cid)
            if dev is None:
                raise DeviceNotFoundError(_t("sensor.lib.device_not_found", _0=cid))
            refs = self.references(cid)
            state = self._state_or_load()
            return {"device_id": cid, "name": dev.name, "revision_count": len(dev.revisions),
                     "default_revision_id": dev.default_revision_id, "archived": dev.archived,
                     "favorite": cid in state.get("favorites", []),
                     "references": [ref.to_dict() for ref in refs],
                     "can_delete": not refs, "can_archive": not dev.archived,
                     "revision_ids": [r.revision_id for r in dev.revisions],
                     "short_code": device_short_code(dev),
                     "combo_count": len(dev.combos),
                     "combo_references": self.profile_references(cid),
                     "zero_load_state": (dev.zero_load or {}).get("state", "unknown"),
                     "line_resistance_state": (dev.line_resistances or {}).get("state", "unknown")}

    def delete_device(self, device_id, *, confirm: bool = False, force: bool = False,
                      etag: str | None = None) -> None:
        "ZH: 显式确认后删除；仍被引用时默认拒绝（force 仅用于明确解除全部引用后的受控清理），先展示影响。 EN: Delete after explicit confirmation; referenced devices are refused by default (force only for controlled cleanup after references are cleared); show impact first."
        with self._lock:
            if not confirm:
                raise ConfirmationRequiredError(_t("sensor.lib.confirm_delete_required"))
            disk, actual = self._load_for_write(device_id, etag)
            refs = self.references(disk.device_id)
            if refs and not force:
                raise DeviceReferencedError(_t("sensor.lib.device_referenced", _0=disk.name, _1=len(refs)),
                                            device_id=disk.device_id, references=[r.to_dict() for r in refs])
            # ZH: 再次核对 etag 后删除文件；删除失败不清理任何状态。 EN: Re-check etag, then remove the file; failed removal leaves state untouched.
            try:
                _disk, now_actual = self._fresh_device(disk.device_id)
            except Exception as exc:
                raise SensorLibraryError(_t("sensor.lib.read_failed", _0=disk.device_id, _1=_error_text(exc))) from exc
            if now_actual != actual:
                raise DeviceConflictError(_t("sensor.lib.conflict_changed"), device_id=disk.device_id,
                                          expected_etag=actual, actual_etag=now_actual, current=copy.deepcopy(_disk) if _disk else None)
            path = self._device_path(disk.device_id)
            try:
                os.remove(path)
            except FileNotFoundError:
                pass
            except OSError as exc:
                raise LibraryWriteError(_t("sensor.lib.write_failed", _0=path.name, _1=str(exc)), path=path) from exc
            self._devices.pop(disk.device_id, None)

            def _mut(st):
                st["favorites"] = [x for x in st.get("favorites", []) if x != disk.device_id]
                st["recent"] = [e for e in st.get("recent", []) if e.get("device_id") != disk.device_id]
                st["bindings"] = {k: v for k, v in st.get("bindings", {}).items() if v.get("device_id") != disk.device_id}
                prof = st.setdefault("profile", {"active": {}, "fixed": {}, "history": []})
                prof["active"] = {k: v for k, v in (prof.get("active") or {}).items() if v.get("device_id") != disk.device_id}
                prof["fixed"] = {k: v for k, v in (prof.get("fixed") or {}).items() if v.get("device_id") != disk.device_id}
                prof["history"] = [e for e in (prof.get("history") or []) if e.get("device_id") != disk.device_id]
            self._session_bindings = {k: v for k, v in self._session_bindings.items() if v.device_id != disk.device_id}
            self._session_profile_active = {k: v for k, v in self._session_profile_active.items() if v.get("device_id") != disk.device_id}
            self._session_profile_fixed = {k: v for k, v in self._session_profile_fixed.items() if v.get("device_id") != disk.device_id}
            try:
                self._update_state(_mut)
            except LibraryWriteError:
                # ZH: 器件文件已删除；状态清理失败不回滚删除，但把错误上抛。 EN: Device file is removed; a state cleanup failure does not roll back the deletion and is reported.
                raise
            self._bump()

    def delete_revision(self, device_id, revision_id: str, *, confirm: bool = False,
                        force: bool = False, etag: str | None = None) -> Device:
        "ZH: 删除非默认、未被引用的修订；默认修订或最后一条修订不可删，被引用时默认拒绝。 EN: Delete a non-default, unreferenced revision; default/last revisions and referenced ones are refused."
        with self._lock:
            if not confirm:
                raise ConfirmationRequiredError(_t("sensor.lib.confirm_delete_required"))
            disk, actual = self._load_for_write(device_id, etag)
            self._require_editable(disk)
            rev = disk.revision(revision_id)
            if rev is None:
                raise RevisionNotFoundError(_t("sensor.lib.revision_not_found", _0=str(revision_id)))
            if len(disk.revisions) <= 1:
                raise SensorLibraryError(_t("sensor.lib.last_revision"))
            if disk.default_revision_id == revision_id:
                raise SensorLibraryError(_t("sensor.lib.default_revision_delete"))
            refs = self.references(disk.device_id, revision_id)
            combo_refs = [{"combo_id": c["combo_id"], "name": c.get("name", "")}
                          for c in disk.combos if c.get("revision_id") == revision_id]
            if (refs or combo_refs) and not force:
                if combo_refs:
                    raise RevisionReferencedError(
                        _t("sensor.profile.revision_used_by_combo", _0=rev.display_version,
                           _1=len(combo_refs)),
                        device_id=disk.device_id, revision_id=revision_id,
                        references=[r.to_dict() for r in refs], combo_references=combo_refs)
                raise RevisionReferencedError(_t("sensor.lib.revision_referenced", _0=rev.display_version, _1=len(refs)),
                                              device_id=disk.device_id, revision_id=revision_id,
                                              references=[r.to_dict() for r in refs])
            disk.revisions = [r for r in disk.revisions if r.revision_id != revision_id]
            if force and combo_refs:
                disk.combos = [c for c in disk.combos if c.get("revision_id") != revision_id]
                """keep combos with no curve unchanged"""
            disk.updated_utc = self._now()
            updated = self._commit_device(disk, expected_actual=actual)

            def _mut(st):
                st["recent"] = [e for e in st.get("recent", [])
                                if not (e.get("device_id") == disk.device_id and e.get("revision_id") == revision_id)]
            try:
                self._update_state(_mut)
            except LibraryWriteError:
                pass
            return updated

    # ---------------------------------------------------------------- bindings | ZH: 引用/绑定
    def _binding_from_entry(self, scope: str, ent: dict, *, persistent: bool) -> BindingRef:
        return BindingRef(scope=scope, device_id=str(ent.get("device_id") or ""),
                          revision_id=str(ent.get("revision_id") or ""),
                          board_model=str(ent.get("board_model") or ""),
                          board_uid=str(ent.get("board_uid") or ""),
                          board_label=str(ent.get("board_label") or ""),
                          simulated=bool(ent.get("simulated", False)),
                          persistent=persistent, updated_utc=str(ent.get("updated_utc") or ""))

    def record_binding(self, scope: str, device_id, revision_id: str = "", *, board_model: str = "",
                       board_uid: str = "", board_label: str = "", simulated: bool = False,
                       persistent: bool | None = None) -> BindingRef:
        """ZH: 显式记录某板当前选择的器件/修订（引用查询与“上次使用”提示）；只由应用成功路径调用，不触发任何绑定。
        EN: Explicitly record a board's chosen device/revision (reference queries and last-used hint); called only by the successful apply path, never binds anything itself.
        """
        with self._lock:
            self._ensure_loaded()
            scope_clean = _clean_text(scope, max_len=MAX_TEXT_FIELD, field_name="scope", allow_empty=False)
            cid = _canonical_uuid(device_id if not isinstance(device_id, Device) else device_id.device_id)
            dev = self._devices.get(cid)
            if dev is None:
                raise DeviceNotFoundError(_t("sensor.lib.device_not_found", _0=cid))
            rev = dev.revision(revision_id) if revision_id else dev.default_revision()
            if rev is None:
                raise RevisionNotFoundError(_t("sensor.lib.revision_not_found", _0=str(revision_id)))
            is_persistent = (not scope_clean.startswith("session:")) if persistent is None else bool(persistent)
            ref = BindingRef(scope=scope_clean, device_id=cid, revision_id=rev.revision_id,
                             board_model=str(board_model or ""), board_uid=str(board_uid or ""),
                             board_label=str(board_label or ""), simulated=bool(simulated),
                             persistent=is_persistent, updated_utc=self._now())
            if is_persistent:
                def _mut(st):
                    st["bindings"][scope_clean] = ref.to_dict(include_persistent=False)
                    _touch_recent_in_state(st, cid, rev.revision_id, ref.updated_utc)
                self._update_state(_mut)
                self._session_bindings.pop(scope_clean, None)
            else:
                self._session_bindings[scope_clean] = copy.deepcopy(ref)
                def _mut(st):
                    _touch_recent_in_state(st, cid, rev.revision_id, ref.updated_utc)
                self._update_state(_mut)
            self._bump()
            return copy.deepcopy(ref)

    def clear_binding(self, scope: str) -> bool:
        "ZH: 清除某板引用记录（解绑成功后调用），同时撤销该板的上次档案使用与固定安装授权。 EN: Clear a board reference record (called after a successful unbind), also revoking that board's last profile usage and fixed-install authorization."
        with self._lock:
            self._ensure_loaded()
            scope_clean = str(scope or "").strip()
            if not scope_clean:
                return False
            had = scope_clean in self._session_bindings
            self._session_bindings.pop(scope_clean, None)
            if self._session_profile_active.pop(scope_clean, None) is not None:
                had = True
            if self._session_profile_fixed.pop(scope_clean, None) is not None:
                had = True
            state = self._read_state_fresh()
            prof = state.get("profile") or {}
            if (scope_clean in state.get("bindings", {})
                    or scope_clean in (prof.get("active") or {})
                    or scope_clean in (prof.get("fixed") or {})):
                def _mut(st):
                    st["bindings"].pop(scope_clean, None)
                    st["profile"]["active"].pop(scope_clean, None)
                    st["profile"]["fixed"].pop(scope_clean, None)
                self._update_state(_mut)
                had = True
            if had:
                self._bump()
            return had

    def last_used(self, scope: str) -> BindingRef | None:
        "ZH: 读取“上次使用”供界面提示确认沿用；绝不自动应用。 EN: Read the last-used choice for an explicit confirm hint in the UI; never applies automatically."
        with self._lock:
            self._ensure_loaded()
            scope_clean = str(scope or "").strip()
            if not scope_clean:
                return None
            if scope_clean in self._session_bindings:
                return copy.deepcopy(self._session_bindings[scope_clean])
            state = self._read_state_fresh()
            ent = state.get("bindings", {}).get(scope_clean)
            if not ent:
                return None
            return self._binding_from_entry(scope_clean, ent, persistent=True)

    def list_bindings(self) -> list[BindingRef]:
        "ZH: 列出全部引用（持久 + 会话）。 EN: List all references (persistent and session)."
        with self._lock:
            self._ensure_loaded()
            state = self._read_state_fresh()
            out = [self._binding_from_entry(scope, ent, persistent=True)
                   for scope, ent in state.get("bindings", {}).items()]
            out += [copy.deepcopy(ref) for ref in self._session_bindings.values()]
            out.sort(key=lambda b: (not b.persistent, b.scope))
            return out

    # ---------------------------------------------------------------- 12 local profile usage state | ZH: 12 本机档案使用状态
    def record_profile_usage(self, scope: str, device_id, combo_id: str, *,
                             revision_id: str = "", board_model: str = "",
                             board_uid: str = "", board_label: str = "",
                             simulated: bool = False, persistent: bool | None = None,
                             at: str | None = None, update_binding: bool = True) -> dict:
        """ZH: 记录某板最近一次实际应用的组合（仅本机提示，不自动应用；保留其它组合历史）；有曲线时同步旧绑定引用。 EN: Record a board's most recently applied combination (local hint only, never auto-applied; keeps other combo history); with a curve, syncs the legacy binding reference too."""
        with self._lock:
            self._ensure_loaded()
            scope_clean = _clean_text(scope, max_len=MAX_TEXT_FIELD, field_name="scope", allow_empty=False)
            cid = _canonical_uuid(device_id if not isinstance(device_id, Device) else device_id.device_id)
            dev = self._devices.get(cid)
            if dev is None:
                raise DeviceNotFoundError(_t("sensor.lib.device_not_found", _0=cid))
            combo = dev.combo(combo_id) if combo_id else None
            if combo_id and combo is None:
                raise SensorLibraryError(_t("sensor.profile.combo_missing", _0=str(combo_id)))
            rid = str(combo.get("revision_id") or "") if combo is not None else str(revision_id or "")
            if rid and dev.revision(rid) is None:
                raise RevisionNotFoundError(_t("sensor.lib.revision_not_found", _0=rid))
            stamp = str(at or self._now())
            is_persistent = (not scope_clean.startswith("session:")) if persistent is None else bool(persistent)
            entry = {"scope": scope_clean, "mode": "combo", "device_id": cid,
                     "combo_id": str(combo_id or ""), "revision_id": rid,
                     "short_code": device_short_code(dev),
                     "board_model": str(board_model or ""), "board_uid": str(board_uid or ""),
                     "board_label": str(board_label or ""), "simulated": bool(simulated),
                     "at": stamp}
            hist = {"device_id": cid, "combo_id": str(combo_id or ""), "revision_id": rid,
                    "short_code": device_short_code(dev), "mode": "combo", "at": stamp}
            if is_persistent:
                def _mut(st):
                    st["profile"]["active"][scope_clean] = copy.deepcopy(entry)
                    if rid and update_binding:
                        st["bindings"][scope_clean] = {
                            "scope": scope_clean, "device_id": cid, "revision_id": rid,
                            "board_model": entry["board_model"], "board_uid": entry["board_uid"],
                            "board_label": entry["board_label"], "simulated": entry["simulated"],
                            "updated_utc": stamp}
                    _touch_recent_in_state(st, cid, rid, stamp)
                    st["profile"]["history"].insert(0, copy.deepcopy(hist))
                    del st["profile"]["history"][100:]
                self._update_state(_mut)
                self._session_bindings.pop(scope_clean, None)
                self._session_profile_active.pop(scope_clean, None)
            else:
                self._session_profile_active[scope_clean] = copy.deepcopy(entry)
                if rid and update_binding:
                    self._session_bindings[scope_clean] = BindingRef(
                        scope=scope_clean, device_id=cid, revision_id=rid,
                        board_model=entry["board_model"], board_uid=entry["board_uid"],
                        board_label=entry["board_label"], simulated=entry["simulated"],
                        persistent=False, updated_utc=stamp)
                def _mut(st):
                    _touch_recent_in_state(st, cid, rid, stamp)
                    st["profile"]["history"].insert(0, copy.deepcopy(hist))
                    del st["profile"]["history"][100:]
                self._update_state(_mut)
            self._bump()
            return copy.deepcopy(entry)

    def record_profile_resistance_only(self, scope: str, *, board_model: str = "",
                                       board_uid: str = "", board_label: str = "",
                                       simulated: bool = False,
                                       persistent: bool | None = None,
                                       at: str | None = None,
                                       revoke_fixed: bool = True) -> dict:
        "ZH: 显式选择仅电阻（板端坐标）：清除该板旧曲线引用/固定授权并记录本次选择，不伪造样片组合。 EN: Explicit Resistance-only (board coordinates): clears the old curve reference/fixed authorization and records this choice without fabricating a profile combo."
        with self._lock:
            self._ensure_loaded()
            scope_clean = _clean_text(scope, max_len=MAX_TEXT_FIELD, field_name="scope", allow_empty=False)
            stamp = str(at or self._now())
            is_persistent = (not scope_clean.startswith("session:")) if persistent is None else bool(persistent)
            entry = {"scope": scope_clean, "mode": "resistance_only", "device_id": "",
                     "combo_id": "", "revision_id": "", "short_code": "",
                     "board_model": str(board_model or ""), "board_uid": str(board_uid or ""),
                     "board_label": str(board_label or ""), "simulated": bool(simulated),
                     "at": stamp}
            self._session_bindings.pop(scope_clean, None)
            if is_persistent:
                def _mut(st):
                    st["profile"]["active"][scope_clean] = copy.deepcopy(entry)
                    st["bindings"].pop(scope_clean, None)
                    if revoke_fixed:
                        st["profile"]["fixed"].pop(scope_clean, None)
                self._update_state(_mut)
                self._session_profile_active.pop(scope_clean, None)
                if revoke_fixed:
                    self._session_profile_fixed.pop(scope_clean, None)
            else:
                self._session_profile_active[scope_clean] = copy.deepcopy(entry)
                if revoke_fixed:
                    self._session_profile_fixed.pop(scope_clean, None)
                def _mut(st):
                    st["bindings"].pop(scope_clean, None)
                self._update_state(_mut)
            self._bump()
            return copy.deepcopy(entry)

    def get_profile_active(self, scope: str) -> dict | None:
        "ZH: 读取某板上次实际选择（组合或仅电阻）；会话优先。 EN: Read a board's last actual choice (combo or resistance-only); session entries take precedence."
        with self._lock:
            self._ensure_loaded()
            scope_clean = str(scope or "").strip()
            if not scope_clean:
                return None
            if scope_clean in self._session_profile_active:
                return copy.deepcopy(self._session_profile_active[scope_clean])
            ent = (self._read_state_fresh().get("profile") or {}).get("active", {}).get(scope_clean)
            return copy.deepcopy(ent) if ent else None

    def clear_profile_active(self, scope: str) -> bool:
        with self._lock:
            self._ensure_loaded()
            scope_clean = str(scope or "").strip()
            if not scope_clean:
                return False
            had = self._session_profile_active.pop(scope_clean, None) is not None
            state = self._read_state_fresh()
            if scope_clean in (state.get("profile") or {}).get("active", {}):
                def _mut(st):
                    st["profile"]["active"].pop(scope_clean, None)
                self._update_state(_mut)
                had = True
            if had:
                self._bump()
            return had

    def set_fixed(self, scope: str, device_id, combo_id: str, fingerprint: Mapping,
                  *, device_digest: str = "", combo_digest: str = "",
                  board_model: str = "", board_uid: str = "", board_label: str = "",
                  simulated: bool = False, at: str | None = None) -> dict:
        """ZH: 记录用户明确勾选的固定安装授权（仅本机状态；要求可信持久作用域、完整指纹与未归档的既有组合）；不触发任何采集/写板/调零。 EN: Store the user's explicit fixed-install authorization (local state only; requires trusted persistent scope, complete fingerprint and existing unarchived combo); triggers no capture/board-write/auto-zero."""
        with self._lock:
            self._ensure_loaded()
            scope_clean = _clean_text(scope, max_len=MAX_TEXT_FIELD, field_name="scope", allow_empty=False)
            if scope_clean.startswith("session:"):
                raise ValidationError(_t("sensor.profile.fixed_no_uid"))
            if not isinstance(fingerprint, Mapping) or not fingerprint:
                raise ValidationError(_t("sensor.profile.fixed_fingerprint_required"))
            cid = _canonical_uuid(device_id if not isinstance(device_id, Device) else device_id.device_id)
            dev = self._devices.get(cid)
            if dev is None:
                raise DeviceNotFoundError(_t("sensor.lib.device_not_found", _0=cid))
            if dev.archived:
                raise SensorLibraryError(_t("sensor.lib.archived_readonly"))
            combo = dev.combo(combo_id)
            if combo is None:
                raise SensorLibraryError(_t("sensor.profile.combo_missing", _0=str(combo_id)))
            stamp = str(at or self._now())
            fp = _json_clean_dict(fingerprint, field="fixed.fingerprint", max_bytes=128 * 1024)
            if not fp:
                raise ValidationError(_t("sensor.profile.fixed_fingerprint_required"))
            entry = {"scope": scope_clean, "mode": "combo", "device_id": cid,
                     "combo_id": combo["combo_id"], "revision_id": str(combo.get("revision_id") or ""),
                     "short_code": device_short_code(dev),
                     "sensor_short_code": device_short_code(dev),
                     "board_model": str(board_model or ""), "board_uid": str(board_uid or ""),
                     "board_label": str(board_label or ""), "simulated": bool(simulated),
                     "at": stamp, "enabled_utc": stamp,
                     "fingerprint": fp, "device_digest": str(device_digest or ""),
                     "combo_digest": str(combo_digest or "")}
            def _mut(st):
                st["profile"]["fixed"][scope_clean] = copy.deepcopy(entry)
            self._update_state(_mut)
            self._session_profile_fixed.pop(scope_clean, None)
            self._bump()
            return copy.deepcopy(entry)

    def revoke_fixed(self, scope: str) -> bool:
        "ZH: 撤销某板固定安装授权（用户更换/解绑后必须调用）；不删除库。 EN: Revoke a board's fixed-install authorization (must be called after user change/unbind); never deletes library data."
        with self._lock:
            self._ensure_loaded()
            scope_clean = str(scope or "").strip()
            if not scope_clean:
                return False
            had = self._session_profile_fixed.pop(scope_clean, None) is not None
            state = self._read_state_fresh()
            if scope_clean in (state.get("profile") or {}).get("fixed", {}):
                def _mut(st):
                    st["profile"]["fixed"].pop(scope_clean, None)
                self._update_state(_mut)
                had = True
            if had:
                self._bump()
            return had

    def get_fixed(self, scope: str) -> dict | None:
        "ZH: 读取固定授权（仅持久作用域）；不自动应用，须由档案服务验证指纹。 EN: Read fixed authorization (persistent scopes only); never auto-applies; the profile service validates the fingerprint."
        with self._lock:
            self._ensure_loaded()
            scope_clean = str(scope or "").strip()
            if not scope_clean or scope_clean.startswith("session:"):
                return None
            ent = (self._read_state_fresh().get("profile") or {}).get("fixed", {}).get(scope_clean)
            return copy.deepcopy(ent) if ent else None

    def list_profile_fixed(self) -> dict:
        with self._lock:
            self._ensure_loaded()
            out = copy.deepcopy(dict((self._read_state_fresh().get("profile") or {}).get("fixed", {})))
            out.update(copy.deepcopy(self._session_profile_fixed))
            return out

    def list_profile_active(self) -> dict:
        with self._lock:
            self._ensure_loaded()
            out = copy.deepcopy(dict((self._read_state_fresh().get("profile") or {}).get("active", {})))
            out.update(copy.deepcopy(self._session_profile_active))
            return out

    def profile_history(self) -> list[dict]:
        "ZH: 多组合使用历史（不覆盖其它组合档案）。 EN: Multi-combination usage history (never overwrites other combination records)."
        with self._lock:
            self._ensure_loaded()
            return copy.deepcopy(list((self._read_state_fresh().get("profile") or {}).get("history", [])))

    def profile_references(self, device_id, *, combo_id: str | None = None,
                           revision_id: str | None = None) -> list[dict]:
        "ZH: 本地状态中对某样片/组合/修订的引用（上次使用、固定授权）；用于删除保护和影响展示。 EN: Local-state references to a profile/combo/revision (last used, fixed authorization); used for delete protection and impact display."
        with self._lock:
            self._ensure_loaded()
            cid = _canonical_uuid(device_id if not isinstance(device_id, Device) else device_id.device_id)
            dev = self._devices.get(cid)
            refs = []
            merged = []
            state = self._read_state_fresh()
            prof = state.get("profile") or {}
            for section, persistent in (("active", True), ("fixed", True)):
                for scope, ent in (prof.get(section) or {}).items():
                    merged.append((section, scope, ent, persistent))
            for scope, ent in self._session_profile_active.items():
                merged.append(("active", scope, ent, False))
            for scope, ent in self._session_profile_fixed.items():
                merged.append(("fixed", scope, ent, False))
            for section, scope, ent, persistent in merged:
                if str(ent.get("device_id") or "") != cid:
                    continue
                ent_combo = str(ent.get("combo_id") or "")
                if combo_id is not None and ent_combo != combo_id:
                    continue
                eff_rev = str(ent.get("revision_id") or "")
                if not eff_rev and ent_combo and dev is not None:
                    c = dev.combo(ent_combo)
                    if c is not None:
                        eff_rev = str(c.get("revision_id") or "")
                if revision_id is not None and str(revision_id) not in ("", eff_rev):
                    continue
                refs.append({"scope": scope, "section": section, "persistent": persistent,
                             "device_id": cid, "combo_id": ent_combo, "revision_id": eff_rev,
                             "short_code": str(ent.get("short_code") or ""),
                             "mode": str(ent.get("mode") or "combo")})
            return refs

    def _drop_profile_combo_refs(self, device_id: str, combo_id: str) -> None:
        "ZH: 组合删除后清理本机引用并撤销相关固定授权/旧绑定，不删除库。 EN: After a combo is removed, clean local references and revoke related fixed/binding entries without deleting library data."
        with self._lock:
            affected_scopes = set()
            for scope, ent in list(self._session_profile_active.items()):
                if ent.get("device_id") == device_id and ent.get("combo_id") == combo_id:
                    self._session_profile_active.pop(scope, None)
                    affected_scopes.add(scope)
            for scope, ent in list(self._session_profile_fixed.items()):
                if ent.get("device_id") == device_id and ent.get("combo_id") == combo_id:
                    self._session_profile_fixed.pop(scope, None)
            state = self._read_state_fresh()
            prof = state.get("profile") or {}
            active_hit = [s for s, e in (prof.get("active") or {}).items()
                          if e.get("device_id") == device_id and e.get("combo_id") == combo_id]
            fixed_hit = [s for s, e in (prof.get("fixed") or {}).items()
                         if e.get("device_id") == device_id and e.get("combo_id") == combo_id]
            if active_hit or fixed_hit:
                affected_scopes.update(active_hit + fixed_hit)
                def _mut(st):
                    for s in active_hit:
                        st["profile"]["active"].pop(s, None)
                        st["bindings"].pop(s, None)
                    for s in fixed_hit:
                        st["profile"]["fixed"].pop(s, None)
                self._update_state(_mut)
                self._session_bindings = {k: v for k, v in self._session_bindings.items()
                                          if k not in set(active_hit)}
            if affected_scopes:
                self._bump()

    def references(self, device_id, revision_id: str | None = None) -> list[BindingRef]:
        "ZH: 引用查询：哪些板卡（含会话）的旧绑定或档案使用/固定授权引用了该器件/修订。 EN: Reference query: which boards (including session-only) reference this device/revision via legacy binding or profile usage/fixed authorization."
        with self._lock:
            self._ensure_loaded()
            cid = _canonical_uuid(device_id if not isinstance(device_id, Device) else device_id.device_id)
            base = [ref for ref in self.list_bindings()
                    if ref.device_id == cid and (revision_id is None or ref.revision_id == revision_id)]
            out = list(base)
            seen = {(r.scope, r.device_id, r.revision_id) for r in out}
            for pref in self.profile_references(cid, revision_id=revision_id):
                if pref["mode"] == "resistance_only":
                    continue
                key = (pref["scope"], cid, pref["revision_id"])
                if key in seen or any(r.scope == pref["scope"] and r.device_id == cid for r in out):
                    continue
                seen.add(key)
                out.append(BindingRef(scope=pref["scope"], device_id=cid,
                                      revision_id=pref["revision_id"],
                                      persistent=pref["persistent"]))
            return out

    def resolve_binding(self, ref: BindingRef) -> tuple[Device, Revision] | None:
        "ZH: 解析引用到当前器件/修订；不存在返回 None。 EN: Resolve a reference to the current device/revision; None when missing."
        with self._lock:
            self._ensure_loaded()
            dev = self._devices.get(ref.device_id)
            if dev is None:
                return None
            rev = dev.revision(ref.revision_id)
            if rev is None:
                return None
            return copy.deepcopy(dev), copy.deepcopy(rev)

    # ---------------------------------------------------------------- curve import checks | ZH: 曲线导入预检
    def check_curve_import(self, curve: Curve, name: str) -> CurveImportCheck:
        "ZH: 预检同名/同内容：同名不同数据需新建或另存版本；内容相同优先提示已有。 EN: Pre-check name/data conflicts: same name with different data needs new device or new revision; identical content points to the existing one."
        with self._lock:
            self._ensure_loaded()
            clean = str(name or "").strip()
            digest = points_digest(curve.points)
            same_name = [copy.deepcopy(d) for d in self._devices.values()
                         if d.name.casefold() == clean.casefold()]
            identical = []
            for dev in self._devices.values():
                for rev in dev.revisions:
                    if rev.data_digest == digest:
                        identical.append({"device_id": dev.device_id, "device_name": dev.name,
                                          "revision_id": rev.revision_id,
                                          "display_version": rev.display_version,
                                          "archived": dev.archived})
            same_ident = [m for m in identical
                          if any(d.device_id == m["device_id"] for d in same_name)]
            if same_ident:
                status = "identical"
            elif same_name:
                status = "name_conflict"
            else:
                status = "new"
            return CurveImportCheck(name=clean, data_digest=digest, status=status,
                                    same_name_devices=same_name, identical=identical,
                                    same_name_identical=same_ident)

    # ---------------------------------------------------------------- snapshot | ZH: 快照
    def snapshot_for(self, device_id, revision_id: str | None = None, *, method: str | None = None) -> dict:
        "ZH: 为应用生成完整快照（读取当前磁盘内容，深拷贝点值，附器件/修订 ID）。 EN: Build a complete snapshot for applying (reads current disk content, deep-copies points, attaches device/revision ids)."
        with self._lock:
            dev = self._read_current_device(device_id)
            rev = dev.revision(revision_id) if revision_id else dev.default_revision()
            if rev is None:
                raise RevisionNotFoundError(_t("sensor.lib.revision_not_found", _0=str(revision_id)))
            return make_snapshot(dev, rev, method=method)

    # ---------------------------------------------------------------- export | ZH: 导出
    def export_device(self, device_id, path, *, revision_ids: Iterable[str] | None = None) -> Path:
        "ZH: 导出自包含的单器件 JSON（元数据 + 修订 + 点，剥离用户目录/状态/设备密钥）；校验后原子写。 EN: Export a self-contained single-device JSON (metadata + revisions + points; strips user directories/state/device keys); validated atomic write."
        with self._lock:
            dev = self._read_current_device(device_id)
            if revision_ids is not None:
                wanted = [str(x) for x in revision_ids]
                missing = [x for x in wanted if dev.revision(x) is None]
                if missing:
                    raise RevisionNotFoundError(_t("sensor.lib.revision_not_found", _0=missing[0]))
                keep = set(wanted)
                dev.revisions = [r for r in dev.revisions if r.revision_id in keep]
                if not dev.revisions:
                    raise ValidationError(_t("sensor.lib.revisions_required"))
                if dev.default_revision_id not in keep:
                    dev.default_revision_id = dev.revisions[0].revision_id
                # ZH: 便携导出只保留其引用修订仍在导出集内的组合，避免悬空引用。 EN: Portable export keeps only combos whose referenced revision is in the export set, avoiding dangling references.
                dev.combos = [c for c in dev.combos
                              if not c.get("revision_id") or c.get("revision_id") in keep]
            payload_dev = _device_to_dict(dev)
            # ZH: 归档状态属于本机库状态，不随器件文件导出；来源文件名已去除目录。 EN: Archive state is local library state and is not exported; source is already a bare file name.
            payload_dev["archived"] = False
            payload_dev["archived_utc"] = ""
            envelope = {"schema_version": DEVICE_SCHEMA_VERSION, "kind": EXPORT_ENVELOPE_KIND,
                        "exported_utc": self._now(), "app_version": _app_version(), "device": payload_dev}
            target = Path(path)
            _atomic_write_json(target, envelope, validate=_validate_export_payload, max_bytes=MAX_EXPORT_BYTES)
            return target

    def export_curve_csv(self, device_id, revision_id: str, path, *, method: str | None = None) -> Path:
        "ZH: 单条曲线 CSV 导出（不保留整份器件预设）。 EN: Export one curve as CSV (does not preserve the whole device preset)."
        with self._lock:
            dev = self._read_current_device(device_id)
            rev = dev.revision(revision_id)
            if rev is None:
                raise RevisionNotFoundError(_t("sensor.lib.revision_not_found", _0=str(revision_id)))
            curve = revision_to_curve(dev, rev, method=method)
            return Path(save_curve_csv(curve, path))

    # ---------------------------------------------------------------- import | ZH: 导入
    def preview_import(self, path) -> ImportPreview:
        "ZH: 只读预览便携器件 JSON：识别新增/相同内容/重复 UUID 不同内容/同名等状态，不写库。 EN: Read-only preview of portable device JSON: new/identical/duplicate-UUID-different/same-name, no library write."
        with self._lock:
            self._ensure_loaded()
            source_name = _basename(path)
            try:
                incoming = read_device_file(path)
            except Exception as exc:
                return ImportPreview(ok=False, status="invalid", source_name=source_name,
                                     errors=[_error_text(exc)])
            existing = self._devices.get(incoming.device_id)
            if existing is not None:
                if device_content_digest(existing) == device_content_digest(incoming):
                    return ImportPreview(
                        ok=True, status="identical", source_name=source_name, device=incoming,
                        existing_device_id=existing.device_id, existing_device=copy.deepcopy(existing),
                        existing_revision_ids=[r.revision_id for r in existing.revisions])
                return ImportPreview(
                    ok=True, status="duplicate_id_diff", source_name=source_name, device=incoming,
                    existing_device_id=existing.device_id, existing_device=copy.deepcopy(existing),
                    existing_revision_ids=[r.revision_id for r in existing.revisions],
                    warnings=[_t("sensor.lib.duplicate_uuid_diff", _0=incoming.device_id, _1=existing.name)])
            same_name = [copy.deepcopy(d) for d in self._devices.values()
                         if d.name.casefold() == incoming.name.casefold()]
            sc_warn = []
            if incoming.short_code:
                owner = self.short_code_owner(incoming.short_code)
                if owner is not None and owner.device_id != incoming.device_id:
                    sc_warn = [_t("sensor.profile.import_short_code_conflict", _0=incoming.short_code,
                                  _1=self.next_short_code())]
            incoming_digests = {r.data_digest for r in incoming.revisions}
            matching = []
            for dev in self._devices.values():
                for rev in dev.revisions:
                    if rev.data_digest in incoming_digests:
                        matching.append({"device_id": dev.device_id, "device_name": dev.name,
                                         "revision_id": rev.revision_id,
                                         "display_version": rev.display_version,
                                         "archived": dev.archived})
            if same_name:
                same_ids = {d.device_id for d in same_name}
                same_match = [m for m in matching if m["device_id"] in same_ids]
                if same_match:
                    return ImportPreview(
                        ok=True, status="same_name_same_data", source_name=source_name, device=incoming,
                        existing_device_id=same_match[0]["device_id"],
                        existing_device=copy.deepcopy(self._devices.get(same_match[0]["device_id"])),
                        existing_revision_ids=[m["revision_id"] for m in same_match],
                        same_name_devices=same_name, matching_revisions=matching,
                        warnings=[_t("sensor.lib.same_name_same_data", _0=incoming.name)] + sc_warn)
                return ImportPreview(
                    ok=True, status="same_name_diff", source_name=source_name, device=incoming,
                    same_name_devices=same_name, matching_revisions=matching,
                    warnings=[_t("sensor.lib.same_name_diff", _0=incoming.name)] + sc_warn)
            return ImportPreview(
                ok=True, status="new", source_name=source_name, device=incoming,
                matching_revisions=matching,
                warnings=([_t("sensor.lib.identical_elsewhere", _0=str(len(matching)))] if matching else []) + sc_warn)

    def import_device_file(self, path, *, mode: str = "new", target_device_id: str | None = None,
                           new_name: str | None = None, allow_same_name: bool = False,
                           set_default: bool = False) -> ImportOutcome:
        """ZH: 导入便携器件 JSON。mode：
          new        — 新 UUID；已存在相同内容则复用，否则报重复 UUID；同名默认报冲突。
          reuse      — 仅复用相同内容（同 UUID 或同名含相同曲线），否则报错。
          new_id     — 换成新 UUID 新建（同名需 allow_same_name=True 或提供 new_name）。
          new_version/merge — 将导入修订追加到已有器件（新修订 ID，保留旧版本；默认不改默认修订）。
        绝不静默覆盖已有内容。
        EN: Import portable device JSON. mode: new / reuse / new_id / new_version|merge; never overwrites existing content silently.
        """
        with self._lock:
            if mode not in ("new", "reuse", "new_id", "new_version", "merge"):
                raise ValueError("unknown import mode: " + str(mode))
            preview = self.preview_import(path)
            if not preview.ok or preview.device is None:
                raise ImportFileError("; ".join(preview.errors) or _t("sensor.lib.import_failed", _0=preview.source_name))
            incoming = preview.device
            clean_name = _clean_text(new_name if new_name is not None else incoming.name,
                                     max_len=MAX_NAME_LENGTH, field_name="name", allow_empty=False)
            warnings: list[str] = list(preview.warnings)
            existing = self._devices.get(incoming.device_id)

            if mode == "reuse":
                if existing is not None and device_content_digest(existing) == device_content_digest(incoming):
                    return ImportOutcome("reused", copy.deepcopy(existing), warnings=warnings)
                same = [d for d in self._devices.values() if d.name.casefold() == clean_name.casefold()]
                incoming_digests = {r.data_digest for r in incoming.revisions}
                for dev in same:
                    if any(r.data_digest in incoming_digests for r in dev.revisions):
                        return ImportOutcome("reused", copy.deepcopy(dev), warnings=warnings)
                raise ImportResolutionError(_t("sensor.lib.nothing_to_reuse"))

            if mode in ("new_version", "merge"):
                target = None
                if target_device_id:
                    tid = _canonical_uuid(target_device_id)
                    target = self._devices.get(tid)
                    if target is None:
                        raise DeviceNotFoundError(_t("sensor.lib.device_not_found", _0=tid))
                elif existing is not None:
                    target = existing
                else:
                    same = sorted([d for d in self._devices.values() if d.name.casefold() == clean_name.casefold()],
                                  key=lambda d: d.device_id)
                    if same:
                        target = same[0]
                if target is None:
                    raise ImportResolutionError(_t("sensor.lib.no_target_for_merge", _0=clean_name))
                target, actual = self._load_for_write(target.device_id)
                self._require_editable(target)
                used_ids = {r.revision_id for r in target.revisions}
                used_versions = {r.display_version for r in target.revisions}
                added: list[str] = []
                rev_mapping: dict[str, str] = {}
                for src_rev in incoming.revisions:
                    new_rid = new_revision_id()
                    while new_rid in used_ids:
                        new_rid = new_revision_id()
                    new_version = src_rev.display_version
                    if not new_version or new_version in used_versions:
                        old_version = new_version or "?"
                        new_version = _next_display_version(used_versions)
                        warnings.append(_t("sensor.lib.version_renamed", _0=old_version, _1=new_version))
                    rev = make_revision(
                        src_rev.points, method=src_rev.method, direction=src_rev.direction_code,
                        direction_raw=src_rev.direction_raw, input_unit_r=src_rev.input_unit_r,
                        input_unit_p=src_rev.input_unit_p, calibration_id=src_rev.calibration_id,
                        source_name=src_rev.source_name, source_date=src_rev.source_date,
                        notes=src_rev.notes, label=src_rev.label, revision_id=new_rid,
                        display_version=new_version, created_utc=src_rev.created_utc,
                        resistance_basis=src_rev.resistance_basis, basis_note=src_rev.basis_note,
                        compat=src_rev.compat, linked_model=src_rev.linked_model)
                    target.revisions.append(rev)
                    used_ids.add(new_rid)
                    used_versions.add(new_version)
                    added.append(new_rid)
                    rev_mapping[src_rev.revision_id] = new_rid
                # ZH: 合并便携组合：修订 ID 重映射，组合 ID 冲突时换新，绝不覆盖既有组合。 EN: Merge portable combos: remap revision ids and renew conflicting combo ids; never overwrite existing combos.
                used_combo_ids = {c["combo_id"] for c in target.combos}
                for src_combo in incoming.combos:
                    c = copy.deepcopy(src_combo)
                    old_rid = str(c.get("revision_id") or "")
                    if old_rid:
                        if old_rid not in rev_mapping:
                            continue
                        c["revision_id"] = rev_mapping[old_rid]
                    if c.get("combo_id") in used_combo_ids:
                        c["combo_id"] = "combo-" + uuid.uuid4().hex
                    try:
                        cleaned = _clean_combo(c, revisions=target.revisions, rows=target.array_rows,
                                               cols=target.array_cols, now=self._now())
                    except ValidationError as exc:
                        warnings.append(str(exc))
                        continue
                    if any(_combo_signature(x) == _combo_signature(cleaned) for x in target.combos):
                        continue
                    target.combos.append(cleaned)
                    used_combo_ids.add(cleaned["combo_id"])
                if incoming.combos:
                    target.profile_version = max(int(target.profile_version or 0), PROFILE_VERSION)
                if set_default and added:
                    target.default_revision_id = added[-1]
                target.updated_utc = self._now()
                updated = self._commit_device(target, expected_actual=actual)
                return ImportOutcome("merged", updated, added_revisions=added, warnings=warnings)

            # new / new_id
            if mode == "new":
                if existing is not None:
                    if device_content_digest(existing) == device_content_digest(incoming):
                        return ImportOutcome("reused", copy.deepcopy(existing), warnings=warnings)
                    raise DuplicateDeviceIdError(
                        _t("sensor.lib.duplicate_uuid", _0=incoming.device_id),
                        device_id=incoming.device_id, existing=copy.deepcopy(existing),
                        incoming=copy.deepcopy(incoming))
                same = [d for d in self._devices.values() if d.name.casefold() == clean_name.casefold()]
                if same and not allow_same_name:
                    raise NameConflictError(_t("sensor.lib.name_conflict", _0=clean_name),
                                            name=clean_name, existing=[copy.deepcopy(d) for d in same],
                                            incoming=copy.deepcopy(incoming))
                dev = self._imported_new_device(incoming, name=clean_name, keep_id=True, keep_revision_ids=True)
                if incoming.short_code and self.short_code_owner(incoming.short_code) is not None:
                    new_sc = self.next_short_code()
                    warnings.append(_t("sensor.profile.import_short_code_conflict", _0=incoming.short_code, _1=new_sc))
                    dev = self._imported_new_device(incoming, name=clean_name, keep_id=True,
                                                    keep_revision_ids=True, short_code=new_sc)
                inserted = self._insert_new_device(dev)
                return ImportOutcome("created", inserted, warnings=warnings)
            # new_id
            same = [d for d in self._devices.values() if d.name.casefold() == clean_name.casefold()]
            if same and not allow_same_name:
                raise NameConflictError(_t("sensor.lib.name_conflict", _0=clean_name),
                                        name=clean_name, existing=[copy.deepcopy(d) for d in same],
                                        incoming=copy.deepcopy(incoming))
            new_sc = incoming.short_code
            if new_sc and self.short_code_owner(new_sc) is not None:
                assigned = self.next_short_code()
                warnings.append(_t("sensor.profile.import_short_code_conflict", _0=new_sc, _1=assigned))
                new_sc = assigned
            dev = self._imported_new_device(incoming, name=clean_name, keep_id=False,
                                            keep_revision_ids=False, short_code=new_sc)
            inserted = self._insert_new_device(dev)
            return ImportOutcome("created", inserted, warnings=warnings)

    def _imported_new_device(self, incoming: Device, *, name: str, keep_id: bool,
                             keep_revision_ids: bool, short_code: str | None = None) -> Device:
        now = self._now()
        mapping: dict[str, str] = {}
        reverse: dict[str, str] = {}
        revs: list[Revision] = []
        for src in incoming.revisions:
            rid = src.revision_id if keep_revision_ids else new_revision_id()
            mapping[src.revision_id] = rid
            reverse[rid] = src.revision_id
            revs.append(make_revision(
                src.points, method=src.method, direction=src.direction_code,
                direction_raw=src.direction_raw, input_unit_r=src.input_unit_r,
                input_unit_p=src.input_unit_p, calibration_id=src.calibration_id,
                source_name=src.source_name, source_date=src.source_date,
                notes=src.notes, label=src.label, revision_id=rid,
                display_version=src.display_version, created_utc=src.created_utc,
                resistance_basis=src.resistance_basis, basis_note=src.basis_note,
                compat=src.compat, linked_model=src.linked_model))
        if revs:
            if keep_revision_ids:
                default = incoming.default_revision_id if incoming.default_revision_id in {r.revision_id for r in revs} else revs[0].revision_id
            else:
                default = mapping.get(incoming.default_revision_id, revs[0].revision_id)
        else:
            default = ""
        combo_map: dict[str, str] = {}
        combos = []
        for src_combo in incoming.combos:
            c = copy.deepcopy(src_combo)
            old_rid = str(c.get("revision_id") or "")
            if old_rid:
                if old_rid not in mapping:
                    continue
                c["revision_id"] = mapping[old_rid]
            old_cid = str(c.get("combo_id") or "")
            new_cid = old_cid if (keep_revision_ids and old_cid) else ("combo-" + uuid.uuid4().hex)
            combo_map[old_cid] = new_cid
            c["combo_id"] = new_cid
            try:
                combos.append(_clean_combo(c, revisions=revs, rows=incoming.array_rows,
                                           cols=incoming.array_cols, now=now))
            except ValidationError:
                continue
        final_sc = short_code if short_code is not None else incoming.short_code
        final_sc = _clean_short_code(final_sc, allow_empty=True)
        return _build_device(
            device_id=incoming.device_id if keep_id else new_device_id(), name=name,
            revisions=revs, default_revision_id=default, model=incoming.model,
            vendor=incoming.vendor, batch=incoming.batch, serial=incoming.serial,
            tags=incoming.tags, notes=incoming.notes, array_rows=incoming.array_rows,
            array_cols=incoming.array_cols, created_utc=incoming.created_utc or now,
            updated_utc=now, archived=False, short_code=final_sc,
            adapter=incoming.adapter, profile_version=max(int(incoming.profile_version or 0),
                                                         PROFILE_VERSION if (combos or incoming.zero_load or incoming.line_resistances or final_sc) else 0),
            zero_load=copy.deepcopy(incoming.zero_load) if incoming.zero_load else None,
            line_resistances=copy.deepcopy(incoming.line_resistances) if incoming.line_resistances else None,
            combos=combos or None, allow_empty_revisions=bool(incoming.profile_version or final_sc or combos))


def _validate_export_payload(raw):
    if not isinstance(raw, Mapping) or raw.get("kind") != EXPORT_ENVELOPE_KIND or raw.get("schema_version") != DEVICE_SCHEMA_VERSION:
        raise ValidationError(_t("sensor.lib.unknown_file_kind", _0=str(raw.get("kind") if isinstance(raw, Mapping) else "")))
    inner = raw.get("device")
    if not isinstance(inner, Mapping):
        raise ValidationError(_t("sensor.lib.missing_device"))
    _device_from_dict(inner)


__all__ = [
    "DEVICE_SCHEMA_VERSION", "STATE_SCHEMA_VERSION", "DEVICE_KIND", "EXPORT_ENVELOPE_KIND",
    "STATE_KIND", "UNIT_R", "UNIT_P", "METHODS", "DIRECTIONS", "MAX_DEVICE_FILE_BYTES",
    "MAX_EXPORT_BYTES", "MAX_POINTS_PER_REVISION", "MAX_REVISIONS",
    "SensorLibraryError", "ValidationError", "UnsupportedSchemaError", "ImportFileError",
    "DeviceNotFoundError", "RevisionNotFoundError", "DuplicateDeviceIdError", "NameConflictError",
    "ImportResolutionError", "DeviceConflictError", "DeviceReferencedError", "RevisionReferencedError",
    "ConfirmationRequiredError", "LibraryWriteError",
    "Revision", "Device", "LoadProblem", "BindingRef", "ImportPreview", "ImportOutcome", "CurveImportCheck",
    "SensorLibrary", "default_library_dir", "utc_now", "new_device_id", "new_revision_id",
    "make_revision", "revision_from_curve", "revision_from_import", "revision_from_snapshot",
    "revision_to_curve", "make_snapshot", "snapshot_from_curve", "estimate_pressure",
    "points_digest", "coverage_summary", "direction_code_from_text", "direction_label",
    "normalize_direction", "board_scope", "suggest_device_name", "suggest_export_filename",
    "device_content_digest", "read_device_file", "parse_calibration", "Curve", "CalibrationError", "UnitError",
    "PROFILE_VERSION", "SHORT_CODE_MAX", "MAX_COMBOS", "BASIS_LEGACY", "BASIS_RAW_COMBO_WITH_PATH",
    "BASIS_MODEL_PROCESSED", "BASIS_ELEMENT_BODY", "BASIS_VALUES", "PATH_COORDINATES",
    "PATH_STATUSES", "PATH_COMPONENT_KEYS", "COMPONENT_STATES", "VALIDATED_COMPENSATION_MODELS",
    "device_short_code", "json_loads_strict",
]
