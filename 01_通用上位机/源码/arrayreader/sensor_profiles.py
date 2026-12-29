"""ZH: 12 传感器档案、换片与上电复用服务（纯逻辑，无 Qt 依赖）。
    在与 04 相同的 SensorLibrary 中扩展样片档案（无曲线仅电阻、R0、行列线阻、路径/补偿口径、
    多套使用组合），并负责：整套候选的原子校验与应用、上电/重连一次提示、固定安装授权与校验、
    换片停止与解绑、录制时冻结的自包含快照与回放/CSV 元数据。
    EN: 12 sensor profiles, sensor swap and power-on reuse service (pure logic, no Qt dependency).
    Extends the same 04 SensorLibrary with profile metadata (resistance-only, R0, line resistances,
    path/compensation basis, multiple usage combinations) and handles atomic candidate validation/apply,
    one power-on/reconnect prompt per effective connection, fixed-install authorization, swap/unbind,
    and self-contained frozen snapshots for recording/replay/CSV metadata.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import statistics
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Mapping

from . import calibration as calib
from . import sensor_library as SL
from .i18n import tr as _tr


def _t(key: str, /, **params) -> str:
    """ZH: 纯 str 返回，避免 _Translated 混入库数据/快照。 EN: Plain str so _Translated never leaks into library data/snapshots."""
    return str(_tr(key, **params))


PROFILE_SNAPSHOT_SCHEMA = "arrayreader.sensor_profile.snapshot.v1"
PROFILE_SNAPSHOT_VERSION = 1
CANDIDATE_SCHEMA = "arrayreader.sensor_profile.candidate.v1"
FIXED_AUTH_VERSION = 1
TARE_SCHEMA = "arrayreader.sensor_profile.tare.v1"
TARE_APPLIED_TO = "derived_pressure_only"


def _now() -> str:
    return SL.utc_now()


def _json_copy(value):
    """ZH: JSON 安全深拷贝（非 JSON 类型失败时抛 ValueError）。 EN: JSON-safe deep copy (raises ValueError for non-JSON values)."""
    try:
        return json.loads(json.dumps(value, ensure_ascii=False, allow_nan=False))
    except (TypeError, ValueError) as exc:
        raise ValueError("not JSON-safe: " + str(exc)) from exc


def _digest(value) -> str:
    text = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def _int_or_none(value):
    if value in (None, ""):
        return None
    if isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------------------- board context | ZH: 板卡上下文
@dataclass
class BoardContext:
    """ZH: 档案服务看到的板卡快照（由宿主适配器提供；不携带主键语义）。 EN: Board snapshot seen by the profile service (from the host adapter; carries no primary key)."""
    key: str = ""
    label: str = ""
    model: str = ""
    uid: str = ""
    short_uid: str = ""
    simulated: bool = False
    trusted: bool = True
    rows: int | None = None
    cols: int | None = None
    board_revision: str = ""
    mapping_id: str = ""
    mapping_version: Any = ""
    channel_defs: str = ""
    direction: str = ""
    boot: Any = ""
    token: str = ""
    connected: bool = True
    state: str = "idle"
    recording: bool = False
    locked_reason: str = ""
    active_calibration: dict | None = None
    active_wiring: dict | None = None
    active_path: dict | None = None
    active_compensation: dict | None = None
    active_geometry: dict | None = None
    ports: tuple = ()
    info_serial: int = 0
    session_key: str = ""

    def scope(self) -> str:
        return SL.board_scope(self.model, self.uid, simulated=self.simulated,
                              trusted=self.trusted, session_key=self.session_key or self.key)

    def persistent(self) -> bool:
        return not self.scope().startswith("session:")

    def connected_effective(self) -> bool:
        return bool(self.connected and self.state not in ("disconnected", "lost"))

    def has_active_config(self) -> bool:
        return any(x not in (None, {}, "") for x in (self.active_calibration, self.active_wiring,
                                                     self.active_path, self.active_compensation,
                                                     self.active_geometry))

    def board_identity(self) -> dict:
        "ZH: 固定安装校验用的板卡兼容身份（不含端口/会话语义）。 EN: Board compatibility identity for fixed-install validation (no port/session semantics)."
        return {
            "model": str(self.model or ""),
            "simulated": bool(self.simulated),
            "rows": _int_or_none(self.rows),
            "cols": _int_or_none(self.cols),
            "board_revision": str(self.board_revision or ""),
            "mapping_id": str(self.mapping_id or ""),
            "mapping_version": self.mapping_version if self.mapping_version not in (None, "") else "",
            "channel_defs": str(self.channel_defs or ""),
            "direction": str(self.direction or ""),
        }


def coerce_board(raw) -> BoardContext | None:
    "ZH: 接受 BoardContext、映射、或带同名属性的 BoardTarget/对象。 EN: Accept BoardContext, mapping, or BoardTarget/objects with matching attributes."
    if raw is None:
        return None
    if isinstance(raw, BoardContext):
        return copy.deepcopy(raw)
    if isinstance(raw, Mapping):
        get = raw.get
    else:
        def get(name, default=None):
            return getattr(raw, name, default)
    key = str(get("key") or get("board_key") or "").strip()
    if not key:
        return None
    rows = _int_or_none(get("rows", get("array_rows")))
    cols = _int_or_none(get("cols", get("array_cols")))
    model = get("model", get("board_model"))
    uid = get("uid", get("uid_hex")) or get("board_uid") or ""
    sim_flag = get("simulated")
    if sim_flag is None:
        sim_flag = (str(get("source", "")) == "sim") or (model in (0xFF01, "SIM", "sim"))
    trusted = get("trusted")
    if trusted is None:
        trusted = bool(uid) and not bool(sim_flag)
    boot = get("boot")
    active_cal = get("active_calibration", get("binding"))
    active_wiring = get("active_wiring")
    active_path = get("active_path")
    active_comp = get("active_compensation")
    active_geom = get("active_geometry", get("geometry"))
    recording = get("recording")
    if recording is None:
        recording = get("recorder") is not None
    state = str(get("state") or ("disconnected" if get("connected") is False else "idle"))
    ports = get("ports") or ()
    try:
        ports = tuple(ports)
    except TypeError:
        ports = ()
    return BoardContext(
        key=key,
        label=str(get("label") or key),
        model=str(model if model is not None else ""),
        uid=str(uid or "").upper(),
        short_uid=str(get("short_uid") or (str(uid or "")[-4:])),
        simulated=bool(sim_flag),
        trusted=bool(trusted),
        rows=rows, cols=cols,
        board_revision=str(get("board_revision") or get("revision") or ""),
        mapping_id=str(get("mapping_id") or ""),
        mapping_version=get("mapping_version") if get("mapping_version") is not None else "",
        channel_defs=str(get("channel_defs") or get("channel_source") or ""),
        direction=str(get("direction") or ""),
        boot=boot if boot is not None else "",
        token=str(get("token") or ""),
        connected=bool(get("connected", True)),
        state=state,
        recording=bool(recording),
        locked_reason=str(get("locked_reason") or ""),
        active_calibration=copy.deepcopy(active_cal) if isinstance(active_cal, Mapping) else None,
        active_wiring=copy.deepcopy(active_wiring) if isinstance(active_wiring, Mapping) else None,
        active_path=copy.deepcopy(active_path) if isinstance(active_path, Mapping) else None,
        active_compensation=copy.deepcopy(active_comp) if isinstance(active_comp, Mapping) else None,
        active_geometry=copy.deepcopy(active_geom) if isinstance(active_geom, Mapping) else None,
        ports=ports,
        info_serial=_int_or_none(get("info_serial")) or 0,
        session_key=str(get("session_key") or ""),
    )


# --------------------------------------------------------------------------- builders | ZH: 构造器
def build_path_params(*, cable_ohm=None, adapter_ohm=None, contact_ohm=None,
                      board_offset_ohm=None, equivalent_series_ohm=None,
                      coordinate_system: str = "sensor", source: str = "",
                      measured_utc: str = "", note: str = "", applicability=None) -> dict:
    """ZH: 构造路径参数：None=未知；数值（含 0.0）=实测；绝不因此启用补偿。 EN: Build path parameters: None=unknown; numeric (including 0.0)=measured; never enables compensation."""
    comps = {}
    for key, val in (("cable_ohm", cable_ohm), ("adapter_ohm", adapter_ohm),
                     ("contact_ohm", contact_ohm), ("board_offset_ohm", board_offset_ohm)):
        if val is None:
            comps[key] = {"state": "unknown", "value_ohm": None}
        else:
            comps[key] = {"state": "measured", "value_ohm": val}
    measured = any(c["state"] == "measured" for c in comps.values()) or equivalent_series_ohm is not None
    raw = {"coordinate_system": coordinate_system or "sensor",
           "status": "measured" if measured else "unknown",
           "components": comps, "equivalent_series_ohm": equivalent_series_ohm,
           "source": source, "measured_utc": measured_utc, "note": note,
           "applicability": applicability or {}}
    return SL._clean_path(raw)


def path_fingerprint(path: Mapping | None) -> str:
    doc = path if isinstance(path, Mapping) else {}
    core = {
        "coordinate_system": doc.get("coordinate_system", "sensor"),
        "status": doc.get("status", "unknown"),
        "components": {k: {"state": (doc.get("components") or {}).get(k, {}).get("state", "unknown"),
                           "value_ohm": (doc.get("components") or {}).get(k, {}).get("value_ohm")}
                       for k in SL.PATH_COMPONENT_KEYS},
        "equivalent_series_ohm": doc.get("equivalent_series_ohm"),
    }
    return _digest(core)


# --------------------------------------------------------------------------- 12 baseline / tare / metadata | ZH: 12 基线、临时调零与快照元数据
_META_UNSET = object()


def _point_key(row, col=None) -> str:
    "ZH: 传感器坐标(1 基) -> 稳定键 R1C1；也接受 (row,col) 或 'R1C1'。 EN: Sensor coordinate (1-based) -> stable key R1C1; also accepts (row,col) or 'R1C1'."
    if col is None and isinstance(row, (tuple, list)) and len(row) >= 2:
        row, col = row[0], row[1]
    if col is None and isinstance(row, str) and row.strip():
        return row.strip().upper()
    try:
        return f"R{int(row)}C{int(col)}"
    except (TypeError, ValueError):
        return ""


def _point_tuple(value):
    "ZH: 把 (row,col)、{'sensor_row','sensor_col'} 或 'R1C1' 规范为 (row,col)；无效返回 None。 EN: Normalise (row,col), {'sensor_row','sensor_col'} or 'R1C1' to (row,col); None when invalid."
    if isinstance(value, Mapping):
        row, col = value.get("sensor_row", value.get("row")), value.get("sensor_col", value.get("col"))
    elif isinstance(value, (tuple, list)) and len(value) >= 2:
        row, col = value[0], value[1]
    elif isinstance(value, str):
        text = value.strip().upper()
        if text.startswith("R") and "C" in text:
            a, b = text[1:].split("C", 1)
            row, col = a, b
        else:
            return None
    else:
        return None
    try:
        r, c = int(row), int(col)
    except (TypeError, ValueError):
        return None
    return (r, c) if r >= 1 and c >= 1 else None


def _iter_point_values(mapping):
    "ZH: 遍历 {(row,col)|'R1C1': value}；跳过无效键。 EN: Iterate {(row,col)|'R1C1': value}; skip invalid keys."
    if not isinstance(mapping, Mapping):
        return
    for key, value in mapping.items():
        pt = _point_tuple(key)
        if pt is not None:
            yield pt, value


def _finite_or_none(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def tare_inactive() -> dict:
    "ZH: 未启用临时调零的规范快照；绝不等于把 R0 当串联相减。 EN: Canonical snapshot for no temporary tare; never treats R0 as series subtraction."
    return {
        "schema": TARE_SCHEMA,
        "active": False,
        "scope": "board_session",
        "applied_to": TARE_APPLIED_TO,
        "raw_resistance_unmodified": True,
        "writes_device": False,
        "line_resistance_subtracted": False,
        "zero_load_touched": False,
        "explicit_no_pressure": True,
        "mode": "none",
        "source": "",
        "pressure_offset_kpa": None,
        "point_offsets_kpa": {},
        "baseline_ohm": {},
        "captured_utc": "",
        "label": "",
        "point_count": 0,
        "invalid_count": 0,
        "median_pressure_offset_kpa": None,
        "note": "",
    }


def normalize_tare(raw, *, now: str | None = None) -> dict:
    """ZH: 规范化临时调零文档。启用时必须显式确认无压力；只允许压力偏移（全局或逐点），不扣线阻、不写设备、不写 R0。 EN: Normalise the temporary tare document. Active tare requires explicit no-pressure confirmation; only pressure offsets (global or per point) are allowed; never subtracts line resistance, writes the device or R0."""
    base = tare_inactive()
    if not isinstance(raw, Mapping):
        return base
    if not bool(raw.get("active", False)):
        return base
    if not bool(raw.get("explicit_no_pressure", False)):
        raise ValueError(_t("sensor.profile.baseline.explicit_required"))
    if bool(raw.get("writes_device", False)) or bool(raw.get("line_resistance_subtracted", False)) or bool(raw.get("zero_load_touched", False)):
        raise ValueError(_t("sensor.profile.baseline.tare_policy_invalid"))
    if raw.get("raw_resistance_unmodified") is False or str(raw.get("applied_to") or TARE_APPLIED_TO) != TARE_APPLIED_TO:
        raise ValueError(_t("sensor.profile.baseline.tare_policy_invalid"))
    mode = str(raw.get("mode") or "manual").strip()
    if mode not in ("manual", "current_frame"):
        mode = "manual"
    offset_raw = raw.get("pressure_offset_kpa")
    offset = 0.0 if offset_raw is None else _finite_or_none(offset_raw)
    if offset is None:
        raise ValueError(_t("sensor.profile.number_invalid", _0="pressure_offset_kpa", _1=str(offset_raw)))
    pts_in = raw.get("point_offsets_kpa")
    if pts_in in (None, {}):
        pts_in = {}
    if not isinstance(pts_in, Mapping):
        raise ValueError(_t("sensor.profile.baseline.tare_invalid"))
    points = {}
    for key, value in pts_in.items():
        k = _point_key(str(key))
        if not k or not k.startswith("R") or "C" not in k:
            raise ValueError(_t("sensor.profile.baseline.tare_invalid"))
        num = _finite_or_none(value)
        if num is None:
            raise ValueError(_t("sensor.profile.baseline.tare_invalid"))
        points[k] = num
    base_in = raw.get("baseline_ohm")
    if base_in in (None, {}):
        base_in = {}
    if not isinstance(base_in, Mapping):
        raise ValueError(_t("sensor.profile.baseline.tare_invalid"))
    baseline = {}
    for key, value in base_in.items():
        k = _point_key(str(key))
        num = _finite_or_none(value)
        if not k or num is None or num < 0:
            raise ValueError(_t("sensor.profile.baseline.tare_invalid"))
        baseline[k] = num
    if mode == "current_frame" and not points:
        raise ValueError(_t("sensor.profile.baseline.tare_invalid"))
    median = None
    if points:
        median = float(statistics.median(list(points.values())))
    elif base.get("median_pressure_offset_kpa") is None:
        median = offset
    stamp = str(raw.get("captured_utc") or now or _now())
    out = {
        "schema": TARE_SCHEMA,
        "active": True,
        "scope": "board_session",
        "applied_to": TARE_APPLIED_TO,
        "raw_resistance_unmodified": True,
        "writes_device": False,
        "line_resistance_subtracted": False,
        "zero_load_touched": False,
        "explicit_no_pressure": True,
        "mode": mode,
        "source": str(raw.get("source") or ("current_frame_capture" if mode == "current_frame" else "manual_entry")),
        "pressure_offset_kpa": offset,
        "point_offsets_kpa": points,
        "baseline_ohm": baseline,
        "captured_utc": stamp,
        "label": str(raw.get("label") or ""),
        "point_count": len(points),
        "invalid_count": max(0, int(raw.get("invalid_count") or 0)),
        "median_pressure_offset_kpa": median,
        "note": str(raw.get("note") or ""),
    }
    return out


def _tare_problem(snapshot: Mapping) -> list[str]:
    "ZH: 校验冻结快照中的 tare 段；返回错误码列表。 EN: Validate the tare section of a frozen snapshot; returns error names."
    errs: list[str] = []
    if "tare" not in snapshot or snapshot.get("tare") is None:
        return errs
    tare = snapshot.get("tare")
    if not isinstance(tare, Mapping):
        return ["tare"]
    if not tare.get("active"):
        return errs
    if tare.get("explicit_no_pressure") is not True:
        errs.append("tare.explicit_no_pressure")
    if tare.get("raw_resistance_unmodified") is not True:
        errs.append("tare.raw_resistance_unmodified")
    if str(tare.get("applied_to") or "") != TARE_APPLIED_TO:
        errs.append("tare.applied_to")
    if bool(tare.get("writes_device", False)) or bool(tare.get("line_resistance_subtracted", False)) or bool(tare.get("zero_load_touched", False)):
        errs.append("tare.policy")
    if _finite_or_none(tare.get("pressure_offset_kpa", 0.0)) is None:
        errs.append("tare.offset")
    pts = tare.get("point_offsets_kpa") or {}
    if not isinstance(pts, Mapping):
        errs.append("tare.points")
    else:
        for value in pts.values():
            if _finite_or_none(value) is None:
                errs.append("tare.points")
                break
    base = tare.get("baseline_ohm") or {}
    if not isinstance(base, Mapping):
        errs.append("tare.baseline")
    else:
        for value in base.values():
            num = _finite_or_none(value)
            if num is None or num < 0:
                errs.append("tare.baseline")
                break
    return errs


def _tare_offset_for(snapshot: Mapping, point=None) -> float:
    tare = snapshot.get("tare") if isinstance(snapshot, Mapping) else None
    if not isinstance(tare, Mapping) or not tare.get("active"):
        return 0.0
    key = _point_key(point) if point is not None else ""
    offsets = tare.get("point_offsets_kpa") or {}
    if isinstance(offsets, Mapping) and key and key in offsets:
        num = _finite_or_none(offsets.get(key))
        return float(num) if num is not None else 0.0
    num = _finite_or_none(tare.get("pressure_offset_kpa"))
    return float(num) if num is not None else 0.0


def _tare_resistance_reference(tare: Mapping) -> float | None:
    base = tare.get("baseline_ohm") if isinstance(tare, Mapping) else None
    if not isinstance(base, Mapping) or not base:
        return None
    vals = [v for v in (_finite_or_none(x) for x in base.values()) if v is not None and v >= 0]
    return float(statistics.median(vals)) if vals else None


def _same_curve_binding(live, frozen) -> bool:
    "ZH: 比较宿主活动曲线与快照内嵌曲线是否同一绑定（用于录制开始冻结与外部替换检测）。 EN: Compare host live curve with the snapshot curve binding (for capture-start freeze and external replacement detection)."
    if not isinstance(live, Mapping) or not isinstance(frozen, Mapping):
        return False
    return (str(live.get("data_digest") or "") == str(frozen.get("data_digest") or "")
            and str(live.get("version") or live.get("display_version") or "") == str(frozen.get("version") or frozen.get("display_version") or "")
            and str(live.get("method") or "pchip") == str(frozen.get("method") or "pchip")
            and str(live.get("device_id") or "") == str(frozen.get("device_id") or ""))


def _refresh_calibration_metadata(cal, *, device=None, zero_load=_META_UNSET,
                                  line_resistances=_META_UNSET, tare=_META_UNSET) -> dict:
    "ZH: 同步曲线快照内嵌的档案元数据（旧读取方忽略新增键）；不改点值/方法/摘要。 EN: Sync embedded profile metadata inside the curve snapshot (old readers ignore extra keys); never changes points/method/digest."
    if not isinstance(cal, Mapping):
        return cal
    out = copy.deepcopy(dict(cal))
    if device is not None:
        out.update({
            "device_short_code": SL.device_short_code(device),
            "device_name": device.name,
            "profile_version": int(device.profile_version or 0),
            "sensor_rows": device.array_rows,
            "sensor_cols": device.array_cols,
            "sensor_model": device.model,
            "sensor_batch": device.batch,
            "zero_load": copy.deepcopy(device.zero_load or {}),
            "line_resistances": copy.deepcopy(device.line_resistances or {}),
        })
    if zero_load is not _META_UNSET:
        out["zero_load"] = copy.deepcopy(zero_load or {})
    if line_resistances is not _META_UNSET:
        out["line_resistances"] = copy.deepcopy(line_resistances or {})
    if tare is not _META_UNSET:
        out["tare"] = copy.deepcopy(tare if isinstance(tare, Mapping) else tare_inactive())
    return out


def refresh_snapshot_metadata(snapshot: Mapping, *, device=None, zero_load=_META_UNSET,
                              line_resistances=_META_UNSET, tare=_META_UNSET,
                              now: str | None = None) -> dict:
    """ZH: 在不改曲线点/接线/路径/补偿的前提下刷新冻结快照的档案元数据（R0/线阻/tare/档案版本），用于线阻编辑、基线另存/恢复、临时调零/撤销；录制冻结后仍以已冻结副本为准。 EN: Refresh profile metadata (R0/line R/tare/profile version) in a frozen snapshot without touching curve points/wiring/path/compensation, used for line R edits, baseline save/restore and tare/undo; an already-frozen recording copy is never altered."""
    snap = copy.deepcopy(dict(snapshot))
    if device is not None:
        prof = snap.setdefault("profile", {})
        prof.update({
            "device_id": device.device_id,
            "short_code": SL.device_short_code(device),
            "name": device.name,
            "rows": _int_or_none(device.array_rows),
            "cols": _int_or_none(device.array_cols),
            "model": device.model,
            "batch": device.batch,
            "serial": device.serial,
            "tags": list(device.tags),
            "adapter": device.adapter,
            "profile_version": int(device.profile_version or 0),
            "content_digest": SL.device_content_digest(device),
        })
        snap["sensor_rows"] = _int_or_none(device.array_rows)
        snap["sensor_cols"] = _int_or_none(device.array_cols)
        if zero_load is _META_UNSET:
            zero_load = device.zero_load or {}
        if line_resistances is _META_UNSET:
            line_resistances = device.line_resistances or {}
    if zero_load is not _META_UNSET:
        snap["zero_load"] = copy.deepcopy(zero_load or {})
    if line_resistances is not _META_UNSET:
        snap["line_resistances"] = copy.deepcopy(line_resistances or {})
    if tare is not _META_UNSET:
        tdoc = normalize_tare(tare, now=now)
        snap["tare"] = tdoc
        derived = snap.setdefault("derived", {})
        derived.update({
            "tare_active": bool(tdoc["active"]),
            "tare_pressure_offset_kpa": tdoc.get("pressure_offset_kpa") if tdoc["active"] else None,
            "tare_ohm": _tare_resistance_reference(tdoc) if tdoc["active"] else None,
            "tare_point_count": len(tdoc.get("point_offsets_kpa") or {}) if tdoc["active"] else 0,
            "tare_applied_to": TARE_APPLIED_TO,
            "tare_scope": "board_session",
        })
        semantics = snap.setdefault("semantics", {})
        semantics["tare"] = "temporary_zero_pressure_offset_applied_to_derived_pressure_only; raw_resistance_and_curve_unchanged; never_written_to_R0_or_device; csv_pressure_columns_remain_curve_only_and_are_annotated"
    if zero_load is not _META_UNSET or line_resistances is not _META_UNSET or device is not None:
        snap["calibration"] = _refresh_calibration_metadata(
            snap.get("calibration"), device=device,
            zero_load=(snap.get("zero_load") if zero_load is not _META_UNSET or device is not None else _META_UNSET),
            line_resistances=(snap.get("line_resistances") if line_resistances is not _META_UNSET or device is not None else _META_UNSET),
            tare=(snap.get("tare") if (tare is not _META_UNSET) else _META_UNSET),
        )
        if isinstance(snap.get("curve"), Mapping):
            snap["curve"] = _refresh_calibration_metadata(
                snap.get("curve"), device=device,
                zero_load=(snap.get("zero_load") if zero_load is not _META_UNSET or device is not None else _META_UNSET),
                line_resistances=(snap.get("line_resistances") if line_resistances is not _META_UNSET or device is not None else _META_UNSET),
                tare=(snap.get("tare") if (tare is not _META_UNSET) else _META_UNSET),
            )
    elif tare is not _META_UNSET:
        snap["calibration"] = _refresh_calibration_metadata(snap.get("calibration"), tare=snap.get("tare"))
        if isinstance(snap.get("curve"), Mapping):
            snap["curve"] = _refresh_calibration_metadata(snap.get("curve"), tare=snap.get("tare"))
    snap["updated_utc"] = str(now or _now())
    return snap


def build_compensation(*, enabled: bool = False, model_id: str = "", model_version: str = "",
                       params=None, basis: str = SL.BASIS_LEGACY, note: str = "") -> dict:
    """ZH: 构造补偿配置；未注册/未验证模型启用时抛 ValidationError。 EN: Build compensation config; enabling an unregistered/unvalidated model raises ValidationError."""
    raw = {"enabled": bool(enabled), "model_id": model_id, "model_version": model_version,
           "params": params or {}, "basis": (SL.BASIS_MODEL_PROCESSED if enabled else (basis or SL.BASIS_LEGACY)),
           "note": note}
    path_state = {"status": "compensation_enabled" if enabled else "unknown"}
    return SL._clean_compensation(raw, path=path_state, basis=(SL.BASIS_MODEL_PROCESSED if enabled else None))


def build_wiring_ref(snapshot=None, *, preset_id: str = "", preset_version=None, name: str = "",
                     source: str = "default", adapter: str = "", verified_utc: str = "",
                     confirmed=None, geometry=None, coordinate_system: str = "sensor",
                     note: str = "") -> dict:
    """ZH: 构造自包含接线引用（预设 ID/版本 + 冻结快照 + 可选几何）。 EN: Build a self-contained wiring reference (preset id/version + frozen snapshot + optional geometry)."""
    raw = {"preset_id": preset_id, "preset_version": preset_version, "name": name or "",
           "source": source, "adapter": adapter, "verified_utc": verified_utc,
           "coordinate_system": coordinate_system, "snapshot": snapshot, "geometry": geometry or {},
           "note": note}
    if confirmed is not None:
        raw["confirmed"] = bool(confirmed)
    return SL._clean_wiring_ref(raw)


def default_wiring_ref(*, name: str = "", source: str = "default") -> dict:
    return build_wiring_ref(None, name=name or _t("sensor.profile.wiring.default_name"),
                            source=source, confirmed=True)


def make_line_resistances(rows=None, cols=None, *, method: str = "", terminals: str = "",
                          source: str = "", note: str = "", measured_utc: str = "") -> dict:
    """ZH: 便捷构造行列线阻；rows/cols 可为 {线号: Ω}、[Ω,...] 或 [{line, ohm, method, terminals}]。仅记录。 EN: Convenience builder for line resistances; rows/cols may be {line: Ω}, [Ω,...] or [{line, ohm, ...}]. Record only."""
    def norm(items, group):
        out = []
        if items is None:
            return out
        if isinstance(items, Mapping):
            for line, ohm in items.items():
                out.append({"line": int(line), "ohm": ohm})
        elif isinstance(items, (list, tuple)):
            for idx, item in enumerate(items, start=1):
                if isinstance(item, Mapping):
                    out.append(dict(item))
                else:
                    out.append({"line": idx, "ohm": item})
        else:
            raise SL.ValidationError(_t("sensor.profile.line_r_invalid"))
        return out
    raw = {"rows": norm(rows, "rows"), "cols": norm(cols, "cols"), "method": method,
           "terminals": terminals, "source": source, "note": note, "measured_utc": measured_utc}
    return SL._clean_line_resistances(raw)


def make_zero_load_version(*, range_ohm=None, baseline=None, conditions=None, applicability: str = "",
                           source: str = "explicit_no_pressure_acquisition", label: str = "",
                           note: str = "", overrange: bool = False, explicit: bool = True,
                           acquired_utc: str = "", version_id: str = "") -> dict:
    """ZH: 构造 R₀ 版本；explicit=False 直接拒绝（不能在未确认无压力时采集/自动置零）。 EN: Build an R₀ version; explicit=False is rejected (no acquisition or auto-zero without confirmed no pressure)."""
    if not explicit:
        raise SL.ValidationError(_t("sensor.profile.zero_load_explicit_required"))
    stamp = acquired_utc or _now()
    raw = {"version_id": version_id or ("z-" + uuid.uuid4().hex), "label": label,
           "acquired_utc": stamp, "recorded_utc": stamp, "source": source, "explicit": True,
           "conditions": conditions or {}, "applicability": applicability, "note": note,
           "overrange": bool(overrange), "range_ohm": list(range_ohm) if range_ohm is not None else None,
           "baseline": list(baseline or [])}
    cleaned = SL._clean_zero_load({"versions": [raw], "active_version_id": raw["version_id"]})
    return cleaned["versions"][0]


def append_zero_load_version(lib: SL.SensorLibrary, device_id, *, range_ohm=None, baseline=None,
                             conditions=None, applicability: str = "",
                             source: str = "explicit_no_pressure_acquisition", label: str = "",
                             note: str = "", overrange: bool = False, activate: bool = True,
                             explicit: bool = True, etag: str | None = None) -> SL.Device:
    """ZH: 用户显式确认无压力后追加 R₀ 参考版本（保留旧版本）；不接受隐式自动采集。 EN: Append an R₀ reference version after the user explicitly confirms no pressure (keeps old versions); never implicit/auto."""
    if not explicit:
        raise SL.ValidationError(_t("sensor.profile.zero_load_explicit_required"))
    dev = lib._read_current_device(device_id) if hasattr(lib, "_read_current_device") else lib.get_device(device_id)
    if dev is None:
        raise SL.DeviceNotFoundError(_t("sensor.lib.device_not_found", _0=str(device_id)))
    current = copy.deepcopy(dev.zero_load or {})
    versions = list(current.get("versions") or [])
    version = make_zero_load_version(range_ohm=range_ohm, baseline=baseline, conditions=conditions,
                                     applicability=applicability, source=source, label=label,
                                     note=note, overrange=overrange, explicit=True)
    versions.append(version)
    active = version["version_id"] if activate else (current.get("active_version_id") or "")
    if not active:
        active = version["version_id"]
    return lib.set_zero_load(device_id, {"active_version_id": active, "versions": versions}, etag=etag)


def undo_zero_load_version(lib: SL.SensorLibrary, device_id, version_id: str,
                           *, etag: str | None = None) -> SL.Device:
    "ZH: 撤销一个临时/误采的 R₀ 版本；其余版本保留。 EN: Remove a temporary/mistaken R₀ version; other versions stay."
    dev = lib._read_current_device(device_id) if hasattr(lib, "_read_current_device") else lib.get_device(device_id)
    if dev is None:
        raise SL.DeviceNotFoundError(_t("sensor.lib.device_not_found", _0=str(device_id)))
    current = copy.deepcopy(dev.zero_load or {})
    versions = [v for v in (current.get("versions") or []) if v.get("version_id") != version_id]
    if not versions:
        return lib.set_zero_load(device_id, {}, etag=etag)
    active = current.get("active_version_id") or ""
    if active not in {v["version_id"] for v in versions}:
        active = versions[-1]["version_id"]
    return lib.set_zero_load(device_id, {"active_version_id": active, "versions": versions}, etag=etag)


def format_combination_label(dev: SL.Device, combo: Mapping | None, *, short: bool = True) -> str:
    "ZH: 面向用户的组合短标签：短号 · 组合名 · 接线。 EN: User-facing combination label: short code · combo name · wiring."
    code = SL.device_short_code(dev)
    c = combo or {}
    parts = [code]
    if c.get("name"):
        parts.append(str(c["name"]))
    w = c.get("wiring") or {}
    wname = str(w.get("name") or w.get("preset_id") or _t("sensor.profile.wiring.default_name"))
    parts.append(wname)
    return " · ".join(parts)


def curve_label(dev: SL.Device, revision_id: str) -> str:
    rev = dev.revision(revision_id) if revision_id else None
    if rev is None:
        return _t("ui.profile.curve.resistance_only")
    return _t("ui.profile.curve.version", _0=rev.display_version)


def wiring_label(wiring: Mapping | None) -> str:
    w = wiring or {}
    name = str(w.get("name") or "").strip()
    pid = str(w.get("preset_id") or "").strip()
    ver = w.get("preset_version")
    if name:
        # ZH: 折叠行/提示按用户给排线起的名字显示（如“排线 1”）；版本留在详情里。 EN: Show the user-given wiring name (e.g. “Wiring 1”) in rows/prompts; version stays in details.
        return name
    if pid:
        return pid + ((" v" + str(ver)) if ver not in (None, "") else "")
    return _t("sensor.profile.wiring.default_name")


# --------------------------------------------------------------------------- geometry / compatibility | ZH: 几何与兼容
def _geom_from_snapshot(snapshot) -> dict:
    "ZH: 从接线/几何快照提取统一几何字段（兼容 wiring_map 与 array_geometry 两种来源）。 EN: Extract unified geometry fields from wiring/geometry snapshots (supports both wiring_map and array_geometry sources)."""
    if not isinstance(snapshot, Mapping):
        return {}
    out = {}
    for key in ("sensor_rows", "sensor_cols", "axis_swap", "axis_swap_confirmed",
                "row_to_sensor", "col_to_sensor", "row_to_sensor_1based", "col_to_sensor_1based",
                "sensor_row_to_board", "sensor_col_to_board", "unused_rows", "unused_cols",
                "unused_board_rows", "unused_board_cols",
                "mapping_id", "mapping_version", "coordinate_system", "direction", "source",
                "schema", "fingerprint"):
        if key in snapshot and snapshot[key] is not None:
            out[key] = copy.deepcopy(snapshot[key])
    for key in ("board_rows", "board_cols"):
        if key in snapshot and snapshot[key] is not None:
            out[key] = snapshot[key]
    board = snapshot.get("board")
    if isinstance(board, Mapping):
        for src, dst in (("rows", "board_rows"), ("cols", "board_cols")):
            if src in board and board[src] is not None and dst not in out:
                out[dst] = board[src]
    if "row_to_sensor" not in out and "row_to_sensor_1based" in out:
        out["row_to_sensor"] = out["row_to_sensor_1based"]
    if "col_to_sensor" not in out and "col_to_sensor_1based" in out:
        out["col_to_sensor"] = out["col_to_sensor_1based"]
    if "unused_rows" not in out and "unused_board_rows" in out:
        out["unused_rows"] = out["unused_board_rows"]
    if "unused_cols" not in out and "unused_board_cols" in out:
        out["unused_cols"] = out["unused_board_cols"]
    return out


def combo_geometry(dev: SL.Device | None, combo: Mapping | None) -> dict:
    "ZH: 合并组合显式几何、接线快照内几何与接线 geometry；显式 geometry 优先。 EN: Merge explicit combo geometry, wiring snapshot geometry and wiring.geometry; explicit geometry wins."""
    combo = combo or {}
    wiring = combo.get("wiring") or {}
    merged = {}
    merged.update(_geom_from_snapshot(wiring.get("geometry")))
    merged.update(_geom_from_snapshot(wiring.get("snapshot")))
    merged.update(_geom_from_snapshot(combo.get("geometry")))
    merged.update(_geom_from_snapshot(combo))
    if dev is not None and dev.array_rows and dev.array_cols:
        merged.setdefault("sensor_rows", int(dev.array_rows))
        merged.setdefault("sensor_cols", int(dev.array_cols))
    return merged


def _mapping_pair(geom: Mapping):
    rows = geom.get("row_to_sensor")
    cols = geom.get("col_to_sensor")
    return (list(rows) if isinstance(rows, (list, tuple)) else None,
            list(cols) if isinstance(cols, (list, tuple)) else None)


def _norm_target_target(value):
    if value is None:
        return None
    if value in (None, "", -1, "-1", "undetermined", "UNUSED", "unused", "null"):
        return "undetermined" if value in (-1, "-1", "undetermined") else None
    if isinstance(value, bool):
        return "invalid"
    try:
        return int(value)
    except (TypeError, ValueError):
        return "invalid"


def _check_geometry(geom: Mapping, *, dev: SL.Device | None, target: BoardContext) -> list[dict]:
    "ZH: 结构校验板端→传感器映射（维度/一一对应/未接/轴互换确认/容量）。 EN: Structural validation of board→sensor mapping (dims/bijection/unused/axis-swap confirmation/capacity)."""
    issues: list[dict] = []
    def add(code, msg_key, *, severity="block", **params):
        issues.append({"code": code, "severity": severity, "message": _t(msg_key, **params)})
    b_rows = _int_or_none(geom.get("board_rows"))
    b_cols = _int_or_none(geom.get("board_cols"))
    s_rows = _int_or_none(geom.get("sensor_rows"))
    s_cols = _int_or_none(geom.get("sensor_cols"))
    dev_r = _int_or_none(dev.array_rows) if dev is not None else None
    dev_c = _int_or_none(dev.array_cols) if dev is not None else None
    t_r = _int_or_none(target.rows)
    t_c = _int_or_none(target.cols)
    if s_rows is not None and dev_r is not None and s_rows != dev_r:
        add("sensor_size_mismatch", "sensor.profile.compat.sensor_size_mismatch", _0=s_rows, _1=s_cols, _2=dev_r, _3=dev_c)
    if s_cols is not None and dev_c is not None and s_cols != dev_c:
        if not any(i["code"] == "sensor_size_mismatch" for i in issues):
            add("sensor_size_mismatch", "sensor.profile.compat.sensor_size_mismatch", _0=s_rows, _1=s_cols, _2=dev_r, _3=dev_c)
    if dev_r is not None and t_r is not None and dev_r > t_r:
        add("capacity_exceeded_rows", "sensor.profile.compat.capacity", _0="rows", _1=dev_r, _2=t_r)
    if dev_c is not None and t_c is not None and dev_c > t_c:
        add("capacity_exceeded_cols", "sensor.profile.compat.capacity", _0="cols", _1=dev_c, _2=t_c)
    if b_rows is not None and t_r is not None and b_rows != t_r:
        add("board_geometry_mismatch", "sensor.profile.compat.board_geometry", _0=b_rows, _1=b_cols, _2=t_r, _3=t_c)
    if b_cols is not None and t_c is not None and b_cols != t_c:
        if not any(i["code"] == "board_geometry_mismatch" for i in issues):
            add("board_geometry_mismatch", "sensor.profile.compat.board_geometry", _0=b_rows, _1=b_cols, _2=t_r, _3=t_c)
    rows_map, cols_map = _mapping_pair(geom)
    if rows_map is None or cols_map is None:
        # No explicit mapping: only identity dimensions are valid; legacy default logical wiring.
        if dev_r is not None and dev_c is not None and t_r is not None and t_c is not None:
            if (dev_r, dev_c) != (t_r, t_c):
                add("sensor_size_mismatch", "sensor.profile.compat.mapping_required", _0=dev_r, _1=dev_c, _2=t_r, _3=t_c)
        elif dev_r is not None and (t_r is None or t_c is None):
            add("board_geometry_unknown", "sensor.profile.compat.board_geometry_unknown", severity="review")
        return issues
    axis_swap = bool(geom.get("axis_swap", False))
    confirmed = geom.get("axis_swap_confirmed")
    mapping_complete = bool(geom.get("mapping_complete")) or str(geom.get("schema") or "") == "arrayreader.wiring.snapshot.v1"
    if axis_swap and confirmed is False:
        add("axis_swap_unconfirmed", "sensor.profile.compat.axis_swap_unconfirmed")
    elif axis_swap and confirmed is None and not mapping_complete:
        add("axis_swap_unconfirmed", "sensor.profile.compat.axis_swap_unconfirmed")
    exp_rows = s_cols if axis_swap else s_rows
    exp_cols = s_rows if axis_swap else s_cols
    exp_rows = exp_rows if exp_rows is not None else dev_r
    exp_cols = exp_cols if exp_cols is not None else dev_c
    if t_r is not None and len(rows_map) != t_r:
        add("invalid_mapping_length", "sensor.profile.compat.mapping_length", _0="rows", _1=len(rows_map), _2=t_r)
    if t_c is not None and len(cols_map) != t_c:
        add("invalid_mapping_length", "sensor.profile.compat.mapping_length", _0="cols", _1=len(cols_map), _2=t_c)
    if b_rows is not None and len(rows_map) != b_rows:
        add("invalid_mapping_length", "sensor.profile.compat.mapping_length", _0="rows", _1=len(rows_map), _2=b_rows)
    if b_cols is not None and len(cols_map) != b_cols:
        add("invalid_mapping_length", "sensor.profile.compat.mapping_length", _0="cols", _1=len(cols_map), _2=b_cols)
    for group, mapping, exp_n, limit, label in (("rows", rows_map, exp_rows, t_r, "rows"),
                                                ("cols", cols_map, exp_cols, t_c, "cols")):
        mapped = []
        for idx, raw in enumerate(mapping, start=1):
            val = _norm_target_target(raw)
            if val == "invalid":
                add("invalid_mapping_target", "sensor.profile.compat.mapping_target", _0=label, _1=idx)
                continue
            if val == "undetermined":
                add("undetermined_channel", "sensor.profile.compat.undetermined", _0=label, _1=idx)
                continue
            if val is None:
                continue
            if limit is not None and idx > limit:
                add("mapping_channel_out_of_range", "sensor.profile.compat.mapping_target", _0=label, _1=idx)
            if val < 1 or (exp_n is not None and val > exp_n):
                add("sensor_line_out_of_range", "sensor.profile.compat.line_out_of_range", _0=label, _1=idx, _2=val)
                continue
            mapped.append(val)
        if len(set(mapped)) != len(mapped):
            add("duplicate_sensor_line", "sensor.profile.compat.duplicate_line", _0=label)
        if exp_n is not None and len(mapped) != exp_n:
            add("missing_sensor_line", "sensor.profile.compat.missing_line", _0=label, _1=len(mapped), _2=exp_n)
    # capacity uses effective logical dims when axis swap is explicit
    eff_rows = exp_rows if axis_swap else dev_r
    eff_cols = exp_cols if axis_swap else dev_c
    if eff_rows is not None and t_r is not None and eff_rows > t_r:
        if not any(i["code"].startswith("capacity_exceeded") for i in issues):
            add("capacity_exceeded_rows", "sensor.profile.compat.capacity", _0="rows", _1=eff_rows, _2=t_r)
    if eff_cols is not None and t_c is not None and eff_cols > t_c:
        if not any(i["code"].startswith("capacity_exceeded") for i in issues):
            add("capacity_exceeded_cols", "sensor.profile.compat.capacity", _0="cols", _1=eff_cols, _2=t_c)
    return issues


def _check_explicit_compat(dev: SL.Device, combo: Mapping, target: BoardContext) -> list[dict]:
    "ZH: 检查组合/曲线声明的兼容条件（板型、尺寸、映射版本、方向、接线预设、路径指纹）。 EN: Check compatibility conditions declared by combo/curve (board model, size, mapping version, direction, wiring preset, path fingerprint)."""
    issues: list[dict] = []
    def add(code, key, *, severity="review", **params):
        issues.append({"code": code, "severity": severity, "message": _t(key, **params)})
    compat = combo.get("compatibility") or {}
    wiring = combo.get("wiring") or {}
    geom = combo_geometry(dev, combo)
    models = compat.get("board_models")
    if isinstance(models, (list, tuple)) and models and target.model and str(target.model) not in [str(x) for x in models]:
        add("board_model_mismatch", "sensor.profile.compat.board_model", severity="block", _0=target.model, _1=", ".join(str(x) for x in models))
    for key, actual in (("board_rows", target.rows), ("board_cols", target.cols)):
        want = _int_or_none(compat.get(key))
        got = _int_or_none(actual)
        if want is not None and got is not None and want != got:
            add("board_geometry_mismatch", "sensor.profile.compat.board_geometry", _0=compat.get("board_rows"), _1=compat.get("board_cols"), _2=target.rows, _3=target.cols)
    for key, actual in (("sensor_rows", dev.array_rows), ("sensor_cols", dev.array_cols)):
        want = _int_or_none(compat.get(key))
        got = _int_or_none(actual)
        if want is not None and got is not None and want != got:
            add("sensor_size_mismatch", "sensor.profile.compat.sensor_size_mismatch", severity="block", _0=dev.array_rows, _1=dev.array_cols, _2=compat.get("sensor_rows"), _3=compat.get("sensor_cols"))
    want_map_id = str(compat.get("mapping_id") or "")
    want_map_ver = compat.get("mapping_version")
    if want_map_id and target.mapping_id and want_map_id != str(target.mapping_id):
        add("mapping_id_mismatch", "sensor.profile.compat.mapping_id", _0=target.mapping_id, _1=want_map_id)
    if want_map_ver not in (None, "") and target.mapping_version not in (None, "") and str(want_map_ver) != str(target.mapping_version):
        add("mapping_version_mismatch", "sensor.profile.compat.mapping_version", _0=target.mapping_version, _1=want_map_ver)
    geom_map_ver = geom.get("mapping_version")
    if geom_map_ver not in (None, "") and target.mapping_version not in (None, "") and str(geom_map_ver) != str(target.mapping_version):
        add("mapping_version_mismatch", "sensor.profile.compat.mapping_version", _0=target.mapping_version, _1=geom_map_ver)
    want_dir = str(compat.get("direction") or "")
    if want_dir and target.direction and want_dir.upper() != str(target.direction).upper():
        add("direction_mismatch", "sensor.profile.compat.direction", _0=target.direction, _1=want_dir)
    want_preset = str(compat.get("wiring_preset_id") or "")
    want_pver = compat.get("wiring_preset_version")
    cur_preset = str(wiring.get("preset_id") or "")
    cur_pver = wiring.get("preset_version")
    if want_preset and cur_preset and want_preset != cur_preset:
        add("curve_wiring_changed", "sensor.profile.compat.curve_wiring_changed", _0=cur_preset, _1=want_preset)
    if want_pver not in (None, "") and cur_pver not in (None, "") and str(want_pver) != str(cur_pver):
        add("curve_wiring_changed", "sensor.profile.compat.curve_wiring_changed", _0=f"{cur_preset} v{cur_pver}", _1=f"{want_preset} v{want_pver}")
    # curve-level conditions
    rev = dev.revision(str(combo.get("revision_id") or "")) if combo.get("revision_id") else None
    if rev is not None:
        c = rev.compat or {}
        c_models = c.get("board_models")
        if isinstance(c_models, (list, tuple)) and c_models and target.model and str(target.model) not in [str(x) for x in c_models]:
            add("curve_board_mismatch", "sensor.profile.compat.curve_board_mismatch", _0=target.model)
        for key, got in (("board_rows", target.rows), ("board_cols", target.cols)):
            want = _int_or_none(c.get(key))
            if want is not None and _int_or_none(got) is not None and want != _int_or_none(got):
                add("curve_board_mismatch", "sensor.profile.compat.curve_board_mismatch", _0=target.model)
        for key, got in (("wiring_preset_id", cur_preset), ("wiring_preset_version", cur_pver)):
            want = c.get(key)
            if want not in (None, "") and got not in (None, "") and str(want) != str(got):
                add("curve_wiring_changed", "sensor.profile.compat.curve_wiring_changed", _0=got, _1=want)
        for key, got in (("mapping_id", target.mapping_id), ("mapping_version", target.mapping_version)):
            want = c.get(key)
            if want not in (None, "") and got not in (None, "") and str(want) != str(got):
                add("curve_mapping_changed", "sensor.profile.compat.curve_mapping_changed", _0=got, _1=want)
        c_dir = str(c.get("direction") or "")
        if c_dir and target.direction and c_dir.upper() != str(target.direction).upper():
            add("direction_mismatch", "sensor.profile.compat.direction", _0=target.direction, _1=c_dir)
        c_pf = c.get("path_fingerprint")
        if c_pf and str(c_pf) != path_fingerprint(combo.get("path")):
            add("path_changed", "sensor.profile.compat.path_changed")
        c_wiring_fp = c.get("wiring_fingerprint")
        if c_wiring_fp and str(c_wiring_fp) != _digest({"wiring": wiring.get("snapshot"), "geometry": geom}):
            add("curve_wiring_changed", "sensor.profile.compat.curve_wiring_changed", _0=wiring_label(wiring), _1=_t("sensor.profile.compat.original_wiring"))
    return issues


def validate_combo(dev: SL.Device, combo: Mapping, target: BoardContext) -> dict:
    """ZH: 校验一套组合能否应用到当前板卡：返回 ok/requires_review/issues/geometry/curve_basis 等；不写库不应用。 EN: Validate whether a combination may apply to this board: returns ok/requires_review/issues/geometry/curve_basis; writes/applies nothing."""
    issues: list[dict] = []
    def add(code, key, *, severity="block", **params):
        issues.append({"code": code, "severity": severity, "message": _t(key, **params)})
    if dev is None:
        add("profile_missing", "sensor.profile.compat.profile_missing")
        return {"ok": False, "requires_review": False, "issues": issues, "geometry": {}, "curve_basis": SL.BASIS_LEGACY, "resistance_only": True}
    if dev.archived:
        add("profile_archived", "sensor.profile.compat.profile_archived", _0=dev.name)
    if target.locked_reason:
        add("board_locked", "sensor.profile.compat.board_locked", _0=target.locked_reason)
    if not target.connected_effective():
        add("board_disconnected", "sensor.profile.compat.board_disconnected")
    rid = str(combo.get("revision_id") or "")
    rev = dev.revision(rid) if rid else None
    if rid and rev is None:
        add("curve_missing", "sensor.profile.compat.curve_missing", _0=rid)
    basis = str(combo.get("curve_basis") or (rev.resistance_basis if rev is not None else SL.BASIS_LEGACY))
    if rev is not None and basis != rev.resistance_basis:
        add("basis_mismatch", "sensor.profile.compat.basis_mismatch", _0=basis, _1=rev.resistance_basis)
    path = combo.get("path") or {}
    comp = combo.get("compensation") or {}
    if comp.get("enabled"):
        spec = SL.VALIDATED_COMPENSATION_MODELS.get(str(comp.get("model_id") or ""))
        if not spec:
            add("compensation_unvalidated", "sensor.profile.compensation_enabled_unvalidated", _0=str(comp.get("model_id") or "?"))
        elif path.get("status") != "compensation_enabled":
            add("path_state_invalid", "sensor.profile.path_state_invalid", _0="enabled")
        elif basis != SL.BASIS_MODEL_PROCESSED:
            add("compensation_basis_mismatch", "sensor.profile.compensation_double_adjust")
    if path.get("status") == "compensation_enabled" and not comp.get("enabled"):
        add("path_state_invalid", "sensor.profile.path_state_invalid", _0="compensation_enabled")
    if rev is not None:
        lm = rev.linked_model or {}
        if basis == SL.BASIS_MODEL_PROCESSED:
            if not comp.get("enabled"):
                add("model_required_missing", "sensor.profile.compat.model_required", _0=str(lm.get("model_id") or "?"))
            else:
                for key in ("model_id", "model_version"):
                    if lm.get(key) not in (None, "") and str(lm.get(key)) != str(comp.get(key) or ""):
                        add("model_mismatch", "sensor.profile.compat.model_mismatch", _0=str(lm.get(key)), _1=str(comp.get(key) or ""))
                if lm.get("params") and _digest(lm.get("params")) != _digest(comp.get("params") or {}):
                    add("model_params_mismatch", "sensor.profile.compat.model_params_mismatch")
        elif basis == SL.BASIS_RAW_COMBO_WITH_PATH:
            if comp.get("enabled"):
                add("compensation_double_adjust", "sensor.profile.compensation_double_adjust")
            if path.get("status") == "unknown":
                add("path_unknown_for_path_curve", "sensor.profile.compat.path_unknown_for_curve", severity="review")
            elif path.get("status") == "measured":
                c = rev.compat or {}
                if c.get("path_fingerprint") and str(c.get("path_fingerprint")) != path_fingerprint(path):
                    add("path_changed", "sensor.profile.compat.path_changed")
                if not c.get("path_fingerprint"):
                    add("path_unverified_for_path_curve", "sensor.profile.compat.path_unverified", severity="review")
        elif basis == SL.BASIS_ELEMENT_BODY:
            if path.get("status") == "measured":
                eq = path.get("equivalent_series_ohm")
                measured_any = any((path.get("components") or {}).get(k, {}).get("state") == "measured" for k in SL.PATH_COMPONENT_KEYS)
                if measured_any or (eq is not None and float(eq) > 0):
                    add("path_model_required", "sensor.profile.compat.path_model_required", severity="review")
            if comp.get("enabled") and not SL.VALIDATED_COMPENSATION_MODELS:
                add("compensation_unvalidated", "sensor.profile.compensation_enabled_unvalidated", _0=str(comp.get("model_id") or "?"))
        elif basis == SL.BASIS_LEGACY:
            if comp.get("enabled"):
                add("legacy_compensation", "sensor.profile.compensation_double_adjust")
    else:
        if comp.get("enabled"):
            add("compensation_without_curve", "sensor.profile.compat.compensation_without_curve")
    if dev.line_resistances:
        # record-only in this version; never auto-subtract; make the fact explicit in issues only when a model claims to use it.
        if comp.get("enabled") and not (SL.VALIDATED_COMPENSATION_MODELS.get(str(comp.get("model_id") or "")) or {}).get("uses_line_resistance"):
            add("line_r_not_in_model", "sensor.profile.compat.line_r_not_in_model")
    geom = combo_geometry(dev, combo)
    issues += _check_geometry(geom, dev=dev, target=target)
    issues += _check_explicit_compat(dev, combo, target)
    # generic legacy curve: no declared sensor size -> explicit review when board dims known
    if dev.array_rows is None and dev.array_cols is None and rev is not None:
        add("generic_curve", "sensor.profile.compat.generic_curve", severity="review")
    if rev is not None and dev.array_rows == dev.array_cols == None:
        pass
    # de-duplicate issues by (code, message)
    seen = set()
    uniq = []
    for item in issues:
        key = (item.get("code"), item.get("severity"), item.get("message"))
        if key in seen:
            continue
        seen.add(key)
        uniq.append(item)
    blocked = [i for i in uniq if i.get("severity") == "block"]
    review = [i for i in uniq if i.get("severity") == "review"]
    return {"ok": not blocked, "requires_review": bool(review) and not blocked,
            "issues": uniq, "blocked": blocked, "reviews": review,
            "geometry": geom, "curve_basis": basis,
            "resistance_only": rev is None, "curve_revision": rev}


# --------------------------------------------------------------------------- frozen snapshots | ZH: 冻结快照
def combo_digest(dev: SL.Device, combo: Mapping) -> str:
    "ZH: 组合完整内容摘要（含精确曲线数据摘要、接线/几何/路径/补偿/兼容条件；不含时间戳）。 EN: Full combination digest (exact curve data digest, wiring/geometry/path/compensation/compatibility; no timestamps)."
    rid = str(combo.get("revision_id") or "")
    rev = dev.revision(rid) if rid else None
    core = {
        "device_id": dev.device_id,
        "combo_id": combo.get("combo_id"),
        "name": combo.get("name"),
        "revision_id": rid,
        "revision": None if rev is None else {
            "data_digest": rev.data_digest, "display_version": rev.display_version,
            "method": rev.method, "direction_code": rev.direction_code,
            "resistance_basis": rev.resistance_basis, "compat": rev.compat or {},
            "linked_model": rev.linked_model or {},
        },
        "curve_basis": combo.get("curve_basis"),
        "wiring": {k: (combo.get("wiring") or {}).get(k) for k in
                   ("preset_id", "preset_version", "name", "source", "adapter", "verified_utc",
                    "coordinate_system", "snapshot", "geometry", "confirmed")},
        "geometry": _geom_from_snapshot(combo.get("geometry")),
        "path": path_fingerprint(combo.get("path")),
        "compensation": combo.get("compensation") or {},
        "compatibility": combo.get("compatibility") or {},
        "adapter": combo.get("adapter") or "",
    }
    return _digest(core)


def _curve_snapshot(dev: SL.Device, rev: SL.Revision, method: str | None = None) -> dict:
    snap = SL.make_snapshot(dev, rev, method=method)
    return isinstance(snap, dict) and snap or {}


def fixed_fingerprint(dev: SL.Device, combo: Mapping, target: BoardContext) -> dict:
    "ZH: 固定安装校验指纹：板卡身份 + 来源 + 完整档案版本 + 组合/曲线/接线/几何/路径/补偿；任何不一致都退回人工选择。 EN: Fixed-install validation fingerprint: board identity + source + full profile version + combo/curve/wiring/geometry/path/compensation; any mismatch falls back to manual choice."""
    wiring = combo.get("wiring") or {}
    geom = combo_geometry(dev, combo)
    rid = str(combo.get("revision_id") or "")
    rev = dev.revision(rid) if rid else None
    return {
        "auth_version": FIXED_AUTH_VERSION,
        "source": "sim" if target.simulated else "real",
        "board": target.board_identity(),
        "profile": {
            "device_id": dev.device_id,
            "device_digest": SL.device_content_digest(dev),
            "profile_version": int(dev.profile_version or 0),
            "combo_id": combo.get("combo_id"),
            "combo_digest": combo_digest(dev, combo),
            "sensor_rows": _int_or_none(dev.array_rows),
            "sensor_cols": _int_or_none(dev.array_cols),
            "revision_id": rid,
            "revision_data_digest": rev.data_digest if rev is not None else "",
            "curve_basis": combo.get("curve_basis"),
            "wiring_preset_id": str(wiring.get("preset_id") or ""),
            "wiring_preset_version": wiring.get("preset_version"),
            "wiring_source": str(wiring.get("source") or ""),
            "wiring_digest": _digest({"snapshot": wiring.get("snapshot"), "geometry": geom}),
            "geometry_fingerprint": str(geom.get("fingerprint") or _digest(geom)),
            "path_fingerprint": path_fingerprint(combo.get("path")),
            "compensation": {k: (combo.get("compensation") or {}).get(k)
                             for k in ("enabled", "model_id", "model_version", "basis")},
        },
    }


def _snapshot_curve(snapshot: Mapping) -> calib.Curve | None:
    snap = snapshot.get("curve") if isinstance(snapshot.get("curve"), Mapping) else snapshot.get("calibration")
    if not isinstance(snap, Mapping):
        return None
    try:
        pts = [(float(x[0]), float(x[1])) for x in snap.get("points") or []]
        if len(pts) < 2:
            return None
        return calib.Curve(str(snap.get("sensor_id") or "?"), str(snap.get("version") or "?"),
                           str(snap.get("source") or ""), str(snap.get("unit_r") or "Ω"),
                           str(snap.get("unit_p") or "kPa"), str(snap.get("direction") or ""),
                           pts, str(snap.get("created") or ""), str(snap.get("notes") or ""))
    except Exception:
        return None


def snapshot_pressure(snapshot: Mapping, resistance_ohm, *, point=None, apply_tare: bool = True) -> tuple[float | None, str]:
    """ZH: 仅用冻结快照计算压力：不读取当前库/板卡；默认不扣线阻或路径（无验证模型时补偿恒为关闭）。若快照含启用的临时调零（tare），仅从派生压力减去压力偏移（逐点优先/全局兜底），原始电阻与曲线不变；apply_tare=False 可取未调零的曲线压力。 EN: Pressure from the frozen snapshot only: never reads current library/board; by default subtracts neither line resistance nor path (compensation off without a validated model). If the snapshot carries an active temporary tare, only the derived pressure subtracts the pressure offset (per-point first, global fallback); raw resistance and curve stay untouched; apply_tare=False returns the un-tared curve pressure."""
    snap = snapshot if isinstance(snapshot, Mapping) else {}
    if snap.get("resistance_only") or not snap.get("curve"):
        return None, "resistance_only"
    curve = _snapshot_curve(snap)
    if curve is None:
        return None, "invalid_curve"
    method = str((snap.get("curve") or {}).get("method") or snap.get("method") or "pchip")
    try:
        pressure, reason = calib.pressure_for_resistance(curve, resistance_ohm, method)
    except Exception as exc:
        return None, type(exc).__name__
    if pressure is None:
        return None, reason
    if apply_tare:
        offset = _tare_offset_for(snap, point)
        if offset:
            return float(pressure) - float(offset), reason
    return pressure, reason


def snapshot_summary(snapshot: Mapping) -> dict:
    "ZH: CSV/记录元数据用的冻结档案摘要（不含本机路径）。 EN: Frozen profile summary for CSV/recording metadata (no local paths)."""
    snap = snapshot if isinstance(snapshot, Mapping) else {}
    profile = snap.get("profile") or {}
    curve = snap.get("curve") or {}
    wiring = snap.get("wiring") or {}
    geom = snap.get("geometry") or {}
    path = snap.get("path") or {}
    comp = snap.get("compensation") or {}
    derived = snap.get("derived") or {}
    zero_load = snap.get("zero_load") or {}
    zl_versions = zero_load.get("versions") if isinstance(zero_load.get("versions"), list) else []
    zl_active_id = str(zero_load.get("active_version_id") or "")
    zl_active = next((v for v in zl_versions if isinstance(v, Mapping) and v.get("version_id") == zl_active_id), None)
    line_r = snap.get("line_resistances") or {}
    if not isinstance(line_r, Mapping):
        line_r = {}
    tare_doc = normalize_tare(snap.get("tare")) if isinstance(snap.get("tare"), Mapping) else tare_inactive()
    return {
        "schema": PROFILE_SNAPSHOT_SCHEMA,
        "legacy": bool(snap.get("legacy")),
        "profile_id": profile.get("device_id"),
        "short_code": profile.get("short_code"),
        "name": profile.get("name"),
        "sensor_rows": profile.get("rows"),
        "sensor_cols": profile.get("cols"),
        "profile_version": profile.get("profile_version"),
        "content_digest": profile.get("content_digest"),
        "combo_id": (snap.get("combo") or {}).get("combo_id"),
        "combo_name": (snap.get("combo") or {}).get("name"),
        "curve": None if not curve else {
            "revision_id": curve.get("revision_id"), "version": curve.get("version") or curve.get("display_version"),
            "method": curve.get("method"), "points": len(curve.get("points") or []),
            "data_digest": curve.get("data_digest"), "direction_code": curve.get("direction_code"),
            "resistance_basis": curve.get("resistance_basis"),
        },
        "resistance_basis": snap.get("resistance_basis"),
        "wiring": {"preset_id": wiring.get("preset_id"), "preset_version": wiring.get("preset_version"),
                   "name": wiring.get("name"), "source": wiring.get("source"),
                   "adapter": wiring.get("adapter"), "coordinate_system": wiring.get("coordinate_system")},
        "geometry": {"mapping_id": geom.get("mapping_id"), "mapping_version": geom.get("mapping_version"),
                     "fingerprint": geom.get("fingerprint"), "row_to_sensor": geom.get("row_to_sensor"),
                     "col_to_sensor": geom.get("col_to_sensor"), "unused_rows": geom.get("unused_rows"),
                     "unused_cols": geom.get("unused_cols")},
        "zero_load": {"state": zero_load.get("state", "unknown"),
                      "active_version_id": zl_active_id,
                      "auto_subtract": False,
                      "version_count": len(zl_versions),
                      "active_label": (zl_active or {}).get("label", ""),
                      "active_source": (zl_active or {}).get("source", ""),
                      "active_acquired_utc": (zl_active or {}).get("acquired_utc", ""),
                      "active_applicability": (zl_active or {}).get("applicability", ""),
                      "range_ohm": (zl_active or {}).get("range_ohm"),
                      "baseline_points": len((zl_active or {}).get("baseline") or []),
                      "overrange": bool((zl_active or {}).get("overrange", False)),
                      "versions": [{"version_id": v.get("version_id"), "label": v.get("label", ""),
                                    "acquired_utc": v.get("acquired_utc", ""), "source": v.get("source", ""),
                                    "range_ohm": v.get("range_ohm"),
                                    "baseline_points": len(v.get("baseline") or []),
                                    "overrange": bool(v.get("overrange", False))}
                                   for v in zl_versions if isinstance(v, Mapping)]},
        "line_resistances": {"state": line_r.get("state", "unknown"),
                             "applied": False,
                             "unit": "Ω",
                             "method": line_r.get("method", ""),
                             "terminals": line_r.get("terminals", ""),
                             "row_count": len(line_r.get("rows") or []),
                             "col_count": len(line_r.get("cols") or []),
                             "rows": [{"line": e.get("line"), "ohm": e.get("ohm"),
                                       "method": e.get("method", ""), "terminals": e.get("terminals", "")}
                                      for e in (line_r.get("rows") or []) if isinstance(e, Mapping)],
                             "cols": [{"line": e.get("line"), "ohm": e.get("ohm"),
                                       "method": e.get("method", ""), "terminals": e.get("terminals", "")}
                                      for e in (line_r.get("cols") or []) if isinstance(e, Mapping)]},
        "tare": {"active": bool(tare_doc.get("active")), "mode": tare_doc.get("mode", "none"),
                 "scope": "board_session", "applied_to": TARE_APPLIED_TO,
                 "raw_resistance_unmodified": True, "writes_device": False,
                 "line_resistance_subtracted": False, "zero_load_touched": False,
                 "explicit_no_pressure": True,
                 "pressure_offset_kpa": tare_doc.get("pressure_offset_kpa"),
                 "point_offset_count": len(tare_doc.get("point_offsets_kpa") or {}),
                 "baseline_ohm_count": len(tare_doc.get("baseline_ohm") or {}),
                 "median_pressure_offset_kpa": tare_doc.get("median_pressure_offset_kpa"),
                 "captured_utc": tare_doc.get("captured_utc", ""), "label": tare_doc.get("label", ""),
                 "csv_pressure_columns": "curve_only_not_tare_adjusted",
                 "frozen_note": "tare is frozen at capture start; later tare changes or undo never alter a frozen snapshot"},
        "derived": {"pressure_available": bool(derived.get("pressure_available", bool(curve))),
                    "resistance_only": bool(derived.get("resistance_only", not curve)),
                    "tare_active": bool(tare_doc.get("active")),
                    "tare_pressure_offset_kpa": tare_doc.get("pressure_offset_kpa") if tare_doc.get("active") else None,
                    "tare_point_count": len(tare_doc.get("point_offsets_kpa") or {}) if tare_doc.get("active") else 0,
                    "tare_ohm": _tare_resistance_reference(tare_doc) if tare_doc.get("active") else None,
                    "zero_load_state": zero_load.get("state", "unknown"),
                    "line_resistance_state": line_r.get("state", "unknown")},
        "path": {"coordinate_system": path.get("coordinate_system"), "status": path.get("status"),
                 "fingerprint": path_fingerprint(path)},
        "compensation": {"enabled": False, "model_id": comp.get("model_id") or "",
                         "model_version": comp.get("model_version") or "",
                         "basis": comp.get("basis"), "reason": comp.get("reason") or ""},
        "source": snap.get("source"), "direction": snap.get("direction"),
        "coordinate_system": snap.get("coordinate_system"),
        "resistance_only": bool(snap.get("resistance_only", derived.get("resistance_only", not curve))),
        "pressure_available": bool(derived.get("pressure_available", bool(curve))),
        "frozen_utc": snap.get("frozen_utc"),
    }


def build_candidate(dev: SL.Device, combo: Mapping, target: BoardContext, *, method: str | None = None,
                    allow_review: bool = False, legacy: bool = False,
                    combo_id: str = "") -> "Candidate":
    """ZH: 构造完整候选（先校验版本/尺寸/来源/映射/路径/补偿，再一次性切换）；返回自包含冻结快照。 EN: Build the complete candidate (validate version/size/source/mapping/path/compensation first, then swap at once); returns a self-contained frozen snapshot."""
    target = coerce_board(target) or BoardContext()
    issues = validate_combo(dev, combo, target)
    base = {"ok": False, "requires_review": bool(issues.get("requires_review")),
            "issues": issues.get("issues", []), "code": "", "message": "", "snapshot": None,
            "legacy": bool(legacy), "geometry": issues.get("geometry", {}),
            "curve_basis": issues.get("curve_basis", SL.BASIS_LEGACY),
            "resistance_only": bool(issues.get("resistance_only", True))}
    if not issues.get("ok"):
        blocked = issues.get("blocked") or issues.get("issues") or []
        base["code"] = blocked[0]["code"] if blocked else "invalid"
        base["message"] = blocked[0]["message"] if blocked else _t("sensor.profile.compat.invalid")
        return Candidate(**base)
    if issues.get("requires_review") and not allow_review:
        base["code"] = "review_required"
        base["message"] = _t("sensor.profile.compat.review_required")
        base["requires_review"] = True
        return Candidate(**base)
    rid = str(combo.get("revision_id") or "")
    rev = dev.revision(rid) if rid else None
    curve_snap = _curve_snapshot(dev, rev, method=method) if rev is not None else None
    geom = copy.deepcopy(issues.get("geometry") or {})
    wiring = copy.deepcopy(combo.get("wiring") or {})
    path = copy.deepcopy(combo.get("path") or {})
    comp_in = combo.get("compensation") or {}
    comp = {"enabled": bool(comp_in.get("enabled", False)), "model_id": comp_in.get("model_id") or "",
            "model_version": comp_in.get("model_version") or "", "params": copy.deepcopy(comp_in.get("params") or {}),
            "basis": comp_in.get("basis") or SL.BASIS_LEGACY, "active": False,
            "reason": ""}
    if comp["enabled"]:
        comp["active"] = True
        comp["reason"] = "validated_model_enabled"
    elif path.get("status") == "unknown":
        comp["reason"] = "path_unknown"
    elif path.get("status") == "measured":
        comp["reason"] = "no_validated_model"
    else:
        comp["reason"] = "disabled"
    coordinate_system = str((wiring.get("coordinate_system") or path.get("coordinate_system") or "sensor"))
    if path.get("status") == "unknown" and coordinate_system == "sensor" and not geom:
        pass
    snapshot = {
        "schema": PROFILE_SNAPSHOT_SCHEMA,
        "schema_version": PROFILE_SNAPSHOT_VERSION,
        "candidate_schema": CANDIDATE_SCHEMA,
        "frozen_utc": _now(),
        "legacy": bool(legacy),
        "source": "sim" if target.simulated else "real",
        "board": {"key": target.key, "label": target.label, "model": target.model,
                  "rows": _int_or_none(target.rows), "cols": _int_or_none(target.cols),
                  "simulated": bool(target.simulated),
                  "board_revision": target.board_revision,
                  "mapping_id": target.mapping_id, "mapping_version": target.mapping_version,
                  "channel_defs": target.channel_defs, "direction": target.direction},
        "profile": {"device_id": dev.device_id, "short_code": SL.device_short_code(dev),
                    "name": dev.name, "rows": _int_or_none(dev.array_rows),
                    "cols": _int_or_none(dev.array_cols), "model": dev.model, "batch": dev.batch,
                    "serial": dev.serial, "tags": list(dev.tags), "adapter": dev.adapter,
                    "profile_version": int(dev.profile_version or 0),
                    "content_digest": SL.device_content_digest(dev)},
        "combo": {"combo_id": str(combo.get("combo_id") or combo_id or ""),
                  "name": str(combo.get("name") or ""), "adapter": str(combo.get("adapter") or ""),
                  "revision_id": rid, "curve_basis": str(combo.get("curve_basis") or (rev.resistance_basis if rev is not None else SL.BASIS_LEGACY)),
                  "compatibility": copy.deepcopy(combo.get("compatibility") or {}),
                  "note": str(combo.get("note") or "")},
        "curve": curve_snap,
        "calibration": curve_snap,
        "revision_id": rid,
        "resistance_basis": str(combo.get("curve_basis") or (rev.resistance_basis if rev is not None else SL.BASIS_LEGACY)),
        "wiring": wiring,
        "geometry": geom,
        "path": path,
        "compensation": comp,
        "zero_load": copy.deepcopy(dev.zero_load or {}),
        "line_resistances": copy.deepcopy(dev.line_resistances or {}),
        "tare": tare_inactive(),
        "compatibility": copy.deepcopy(combo.get("compatibility") or {}),
        "direction": str(target.direction or (rev.direction_code if rev is not None else "") or ""),
        "coordinate_system": coordinate_system,
        "sensor_rows": _int_or_none(dev.array_rows), "sensor_cols": _int_or_none(dev.array_cols),
        "resistance_only": rev is None,
        "pressure_available": rev is not None,
        "derived": {
            "pressure_available": rev is not None,
            "resistance_only": rev is None,
            "compensation_active": bool(comp["active"]),
            "compensation_reason": comp["reason"],
            "tare_ohm": None,
            "tare_active": False,
            "tare_pressure_offset_kpa": None,
            "tare_point_count": 0,
            "tare_applied_to": TARE_APPLIED_TO,
            "tare_scope": "board_session",
            "curve_version": rev.display_version if rev is not None else "",
            "short_code": SL.device_short_code(dev),
            "raw_frame_preserved": True,
            "line_resistance_applied": False,
            "zero_load_subtracted": False,
        },
        "semantics": {
            "raw_frames_untouched": True,
            "zero_load_used_for": "relative_change_and_health_only",
            "zero_load_auto_subtract": False,
            "line_resistance": "recorded_only_unless_validated_model",
            "path_compensation": "disabled_unless_validated_model_matches_basis",
            "tare": "temporary_zero_pressure_offset_applied_to_derived_pressure_only; raw_resistance_and_curve_unchanged; never_written_to_R0_or_device; csv_pressure_columns_remain_curve_only_and_are_annotated",
            "pressure_input": "recorded_raw_resistance_without_implicit_subtraction",
        },
    }
    base.update({"ok": True, "code": "", "message": "", "snapshot": snapshot,
                 "requires_review": False, "resistance_only": rev is None})
    return Candidate(**base)


@dataclass
class Candidate:
    ok: bool = False
    requires_review: bool = False
    issues: list = field(default_factory=list)
    code: str = ""
    message: str = ""
    snapshot: dict | None = None
    legacy: bool = False
    geometry: dict = field(default_factory=dict)
    curve_basis: str = SL.BASIS_LEGACY
    resistance_only: bool = True


def legacy_candidate(lib: SL.SensorLibrary, binding: SL.BindingRef | Mapping | None, target: BoardContext, *,
                     allow_review: bool = False) -> Candidate:
    """ZH: 旧版 last_used（仅曲线绑定）转成候选：默认逻辑接线、路径未知、线阻未知、口径未注明；不写组合、不迁移固定安装。 EN: Convert legacy last_used (curve binding only) into a candidate: default logical wiring, unknown path/line R, unspecified basis; writes no combo and never migrates to fixed install."""
    if binding is None:
        return Candidate(ok=False, code="no_binding", message=_t("sensor.profile.compat.profile_missing"))
    if isinstance(binding, Mapping):
        did = str(binding.get("device_id") or "")
        rid = str(binding.get("revision_id") or "")
    else:
        did, rid = str(binding.device_id or ""), str(binding.revision_id or "")
    dev = lib.get_device(did)
    if dev is None:
        return Candidate(ok=False, code="profile_missing", message=_t("sensor.profile.compat.profile_missing"))
    rev = dev.revision(rid) if rid else dev.default_revision()
    if rev is None:
        return Candidate(ok=False, code="curve_missing", message=_t("sensor.profile.compat.curve_missing", _0=rid))
    combo = {"combo_id": "", "name": _t("sensor.profile.legacy.combo_name"),
             "revision_id": rev.revision_id, "curve_basis": rev.resistance_basis,
             "wiring": default_wiring_ref(source="legacy_default"),
             "geometry": {}, "path": build_path_params(),
             "compensation": build_compensation(enabled=False),
             "compatibility": {"legacy": True}, "adapter": ""}
    cand = build_candidate(dev, combo, target, allow_review=allow_review, legacy=True)
    if cand.ok and cand.snapshot is not None:
        cand.snapshot["legacy"] = True
        cand.snapshot["combo"]["name"] = _t("sensor.profile.legacy.combo_name")
        cand.snapshot["legacy_binding"] = {"device_id": did, "revision_id": rev.revision_id}
    return cand


def validate_frozen_snapshot(snapshot) -> tuple[bool, list[str]]:
    "ZH: 校验冻结快照自包含且可复现（不访问库/盘）；返回 (ok, errors)。 EN: Validate that a frozen snapshot is self-contained and reproducible (no library/disk access); returns (ok, errors)."""
    errs: list[str] = []
    if not isinstance(snapshot, Mapping):
        return False, ["not a mapping"]
    if snapshot.get("schema") != PROFILE_SNAPSHOT_SCHEMA:
        errs.append("schema")
    prof = snapshot.get("profile")
    if not isinstance(prof, Mapping) or (not prof.get("device_id") and not snapshot.get("resistance_only") and not snapshot.get("legacy")):
        errs.append("profile")
    if not isinstance(snapshot.get("derived"), Mapping):
        errs.append("derived")
    curve = snapshot.get("curve")
    if curve is not None:
        if not isinstance(curve, Mapping):
            errs.append("curve")
        else:
            pts = curve.get("points")
            if not isinstance(pts, (list, tuple)) or len(pts) < 2:
                errs.append("curve.points")
            else:
                for pt in pts:
                    if not isinstance(pt, (list, tuple)) or len(pt) != 2:
                        errs.append("curve.point_shape")
                        break
                    try:
                        if not (math.isfinite(float(pt[0])) and math.isfinite(float(pt[1]))):
                            errs.append("curve.point_nonfinite")
                            break
                    except (TypeError, ValueError):
                        errs.append("curve.point_type")
                        break
            if str(curve.get("method") or "") not in ("pchip", "linear"):
                errs.append("curve.method")
            if curve.get("data_digest") and SL.points_digest([(float(p[0]), float(p[1])) for p in pts]) != curve.get("data_digest"):
                errs.append("curve.digest")
    if bool(snapshot.get("resistance_only", True)) != (curve is None):
        errs.append("resistance_only_flag")
    if not isinstance(snapshot.get("wiring"), Mapping):
        errs.append("wiring")
    if not isinstance(snapshot.get("path"), Mapping):
        errs.append("path")
    if not isinstance(snapshot.get("compensation"), Mapping):
        errs.append("compensation")
    if "zero_load" in snapshot and snapshot.get("zero_load") not in (None, {}) and not isinstance(snapshot.get("zero_load"), Mapping):
        errs.append("zero_load")
    if "line_resistances" in snapshot and snapshot.get("line_resistances") not in (None, {}) and not isinstance(snapshot.get("line_resistances"), Mapping):
        errs.append("line_resistances")
    errs.extend(_tare_problem(snapshot))
    return (not errs), errs


def snapshot_digest(snapshot: Mapping) -> str:
    "ZH: 快照内容摘要（忽略 frozen_utc/board.key/label）。 EN: Snapshot content digest (ignores frozen_utc/board.key/label)."""
    doc = copy.deepcopy(dict(snapshot))
    doc.pop("frozen_utc", None)
    if isinstance(doc.get("board"), Mapping):
        doc["board"].pop("key", None)
        doc["board"].pop("label", None)
    return _digest(doc)


# --------------------------------------------------------------------------- host protocol & reference memory host | ZH: 宿主协议与参考内存宿主
class ProfileHostBase:
    """ZH: 宿主适配器接口（与 MainWindow/Engine 解耦）；lead 在 sensor_library_host.py 中实现真实接线，测试/演示使用 MemoryProfileHost。 EN: Host adapter interface (decoupled from MainWindow/Engine); lead wires the real host in sensor_library_host.py; tests/demo use MemoryProfileHost."""

    def board_targets(self) -> list:
        return []

    def active_board_key(self):
        return None

    def apply_profile_candidate(self, board_key: str, snapshot: dict) -> tuple[bool, str]:
        "ZH: 原子应用整套候选（曲线+接线/几何+路径/补偿+映射），并清除旧派生压力/基线/缓存；失败时不得留下半套配置。 EN: Atomically apply the whole candidate (curve + wiring/geometry + path/compensation + mapping) and clear old derived pressure/baseline/caches; on failure leave no half configuration."""
        return False, _t("sensor.profile.host.not_wired")

    def clear_active_config(self, board_key: str, *, reason: str = "") -> tuple[bool, str]:
        "ZH: 只清该板活动曲线/映射/路径补偿/临时基线/派生缓存（仅电阻、板端坐标），不删除库、不发 START/STOP。 EN: Clear only this board's active curve/mapping/path compensation/temporary baseline/derived caches (resistance-only, board coordinates); never deletes library data and sends no START/STOP."""
        return False, _t("sensor.profile.host.not_wired")

    def stop_and_finalize(self, board_key: str, *, reason: str = "sensor_change", confirm: bool = True) -> tuple[bool, str]:
        "ZH: 仅停止目标板采集并在录制时按 07 收尾（形成草稿/保存选择）；其它板完全不触碰；用户取消返回 (False, ...)。 EN: Stop only the target board and finalize recording per 07 (draft/save choice) when recording; never touches other boards; return (False, ...) when the user cancels."""
        return False, _t("sensor.profile.host.not_wired")

    def can_change(self, board_key: str) -> tuple[bool, str]:
        return True, ""

    def current_wiring(self, board_key: str):
        "ZH: 返回当前活动接线（自包含引用/快照）供“保存当前接线为当前/新建样片”。 EN: Return the current active wiring (self-contained ref/snapshot) for “save current wiring as current/new sample”."""
        return None

    def wiring_presets(self) -> list:
        return []

    def open_wiring_editor(self, board_key: str, mode: str = "manual", *, sensor_rows=None, sensor_cols=None):
        "ZH: 可选：打开 10/10B 的接线编辑器或划线向导，返回自包含接线引用；无 UI 时返回 None。 EN: Optional: open 10/10B wiring editor or swipe wizard and return a self-contained wiring ref; None when no UI is available."""
        return None

    def apply_temporary_tare(self, board_key: str, baseline_ohm, *, reason: str = "") -> tuple[bool, str]:
        return True, ""

    def set_temporary_tare(self, board_key: str, tare, *, reason: str = "") -> tuple[bool, str]:
        """ZH: 写入完整临时调零文档（active/pressure_offset_kpa/point_offsets_kpa/...）；默认回退到 apply_temporary_tare(标量偏移) 以兼容未升级宿主。 EN: Persist a full temporary tare document; default falls back to apply_temporary_tare(scalar offset) for hosts not yet upgraded."""
        offset = None
        if isinstance(tare, Mapping) and tare.get("active"):
            offset = tare.get("pressure_offset_kpa")
            if offset is None:
                offset = 0.0
        return self.apply_temporary_tare(board_key, offset, reason=reason)

    def current_resistances(self, board_key: str):
        "ZH: 可选：返回当前帧各传感器坐标的原始电阻 {(row,col): ohm | None}，供“从当前帧另存 R0 基线/记录调零参考”。 EN: Optional: current raw resistance per sensor coordinate for “save R0 baseline from current frame / record tare reference”."""
        return None

    def current_pressures(self, board_key: str):
        "ZH: 可选：返回当前帧未调零的曲线压力 {(row,col): (pressure_kpa|None, ohm|None, reason)}，供捕获临时调零偏移；不读取/不修改 R0/线阻。 EN: Optional: current un-tared curve pressure per sensor coordinate for capturing tare offsets; never reads/modifies R0 or line resistance."""
        return None

    def notify(self, level: str, text: str) -> None:
        pass

    def confirm(self, title: str, text: str) -> bool:
        return True

    def select_board(self, board_key: str) -> None:
        pass

    def recording_wiring(self, board_key: str):
        return None


@dataclass
class MemoryBoard:
    """ZH: 测试/演示用板卡状态机（保留原码与原阻值，原子应用/清除配置，记录命令日志）。 EN: Test/demo board state machine (preserves raw codes/resistances, applies/clears config atomically, logs commands)."""
    key: str = "boardA"
    label: str = "A 板"
    model: str = "L1"
    uid: str = "A1B2"
    short_uid: str = "A1B2"
    simulated: bool = False
    trusted: bool = True
    rows: int = 12
    cols: int = 12
    board_revision: str = "V1-mini"
    mapping_id: str = "l1_v1_mini"
    mapping_version: Any = 1
    channel_defs: str = "L1-12x12"
    direction: str = "FWD"
    boot: Any = 1
    connected: bool = True
    state: str = "idle"
    recording: bool = False
    locked_reason: str = ""
    active_calibration: dict | None = None
    active_wiring: dict | None = None
    active_geometry: dict | None = None
    active_path: dict | None = None
    active_compensation: dict | None = None
    active_profile: dict | None = None
    active_combo: dict | None = None
    active_zero_load: dict | None = None
    active_line_r: dict | None = None
    active_snapshot: dict | None = None
    tare_ohm: float | None = None
    tare: dict = field(default_factory=tare_inactive)
    raw_frame: list | None = None
    raw_codes: list | None = None
    pressure_cache: dict = field(default_factory=dict)
    cache_stamp: int = 0
    apply_count: int = 0
    clear_count: int = 0
    stop_count: int = 0
    finalize_count: int = 0
    apply_history: list = field(default_factory=list)
    clear_history: list = field(default_factory=list)

    def __getattr__(self, name):
        # BoardTarget-style aliases for coerce_board
        if name == "active_compensation":
            return self.__dict__.get("active_compensation")
        raise AttributeError(name)


class MemoryProfileHost(ProfileHostBase):
    """ZH: 参考宿主：实现原子应用、清除、只停止目标板、保存当前接线；命令日志可断言 B 板无额外命令、无 START/写板/自动调零/录制。 EN: Reference host: atomic apply/clear, stops only the target board, save-current-wiring; command log proves no extra commands for board B and no START/board write/auto-zero/recording."""

    def __init__(self, boards: Iterable[MemoryBoard] | None = None):
        self.boards: dict[str, MemoryBoard] = {}
        for b in boards or []:
            self.boards[b.key] = b
        self.commands: list[dict] = []
        self.confirm_answer = True
        self.confirm_calls: list[tuple] = []
        self.fail_next_apply = False
        self.before_commit: Callable | None = None
        self.before_apply: Callable | None = None
        self.active_key: str | None = next(iter(self.boards), None)
        self.current_wiring_override: dict | None = None
        self.presets: list = []
        self.apply_attempts: int = 0
        self.log: list[str] = []

    # -- target view ---------------------------------------------------------
    def board_targets(self) -> list[BoardContext]:
        out = []
        for b in self.boards.values():
            out.append(BoardContext(
                key=b.key, label=b.label, model=b.model, uid=b.uid, short_uid=b.short_uid,
                simulated=b.simulated, trusted=b.trusted, rows=b.rows, cols=b.cols,
                board_revision=b.board_revision, mapping_id=b.mapping_id,
                mapping_version=b.mapping_version, channel_defs=b.channel_defs,
                direction=b.direction, boot=b.boot, token=f"{b.key}|{b.boot}",
                connected=b.connected, state=b.state, recording=b.recording,
                locked_reason=b.locked_reason,
                active_calibration=copy.deepcopy(b.active_calibration),
                active_wiring=copy.deepcopy(b.active_wiring),
                active_geometry=copy.deepcopy(b.active_geometry),
                active_path=copy.deepcopy(b.active_path),
                active_compensation=copy.deepcopy(b.active_compensation),
                ports=(1,) if b.connected else (),
            ))
        return out

    def active_board_key(self):
        return self.active_key

    def select_board(self, board_key: str) -> None:
        if board_key in self.boards:
            self.active_key = board_key

    def wiring_presets(self) -> list:
        return copy.deepcopy(self.presets)

    def open_wiring_editor(self, board_key: str, mode: str = "manual", *, sensor_rows=None, sensor_cols=None):
        cb = getattr(self, "wiring_editor_callback", None)
        if cb is not None:
            try:
                return cb(board_key, mode, sensor_rows=sensor_rows, sensor_cols=sensor_cols)
            except TypeError:
                return cb(board_key, mode)
        return None

    def current_wiring(self, board_key: str):
        if self.current_wiring_override is not None:
            return copy.deepcopy(self.current_wiring_override)
        b = self.boards.get(board_key)
        if b is None or not b.active_wiring:
            return None
        active = copy.deepcopy(b.active_wiring)
        geom = copy.deepcopy(b.active_geometry) if b.active_geometry else {}
        # stored wiring ref already has snapshot/geometry
        return active

    # -- commands ------------------------------------------------------------
    def start_capture(self, board_key: str) -> bool:
        b = self.boards.get(board_key)
        if b is None or b.state in ("starting", "stopping"):
            return False
        b.state = "capturing"
        self.commands.append({"cmd": "start_capture", "board": board_key})
        return True

    def start_record(self, board_key: str) -> bool:
        b = self.boards.get(board_key)
        if b is None:
            return False
        b.recording = True
        self.commands.append({"cmd": "start_recording", "board": board_key})
        return True

    def stop_and_finalize(self, board_key: str, *, reason: str = "sensor_change", confirm: bool = True) -> tuple[bool, str]:
        b = self.boards.get(board_key)
        if b is None:
            return False, "board_missing"
        self.confirm_calls.append((board_key, reason))
        if b.state in ("starting", "stopping", "stop_unconfirmed"):
            return False, _t("sensor.profile.host.board_busy")
        if confirm and not self.confirm_answer:
            return False, _t("sensor.profile.host.stop_cancelled")
        stopped = False
        finalized = False
        if b.recording:
            # 07: ending recording never sends STOP itself; finish draft first; board keeps/moves to idle below.
            b.recording = False
            self.commands.append({"cmd": "finalize_recording", "board": board_key, "reason": reason})
            b.finalize_count += 1
            finalized = True
        if b.state in ("capturing", "waiting_first"):
            self.commands.append({"cmd": "stop_capture", "board": board_key, "reason": reason})
            b.state = "idle"
            b.stop_count += 1
            stopped = True
        self.log.append(f"stop_and_finalize:{board_key}:{reason}:stopped={stopped}:finalized={finalized}")
        return True, ""

    # -- atomic config -------------------------------------------------------
    def apply_profile_candidate(self, board_key: str, snapshot: dict) -> tuple[bool, str]:
        self.apply_attempts += 1
        b = self.boards.get(board_key)
        if b is None:
            return False, "board_missing"
        if b.locked_reason:
            return False, b.locked_reason
        if b.state in ("starting", "stopping", "stop_unconfirmed"):
            return False, _t("sensor.profile.host.board_busy")
        if b.recording:
            return False, _t("sensor.profile.host.recording_locked")
        if self.fail_next_apply:
            self.fail_next_apply = False
            return False, "injected_apply_failure"
        ok, errs = validate_frozen_snapshot(snapshot)
        if not ok:
            return False, "invalid_snapshot:" + ",".join(errs)
        if self.before_apply is not None:
            try:
                self.before_apply(b, snapshot)
            except Exception as exc:
                return False, str(exc)
        # Build the complete candidate state off to the side; commit atomically after all checks.
        try:
            new_state = {
                "active_calibration": copy.deepcopy(snapshot.get("calibration")) if snapshot.get("curve") else None,
                "active_wiring": copy.deepcopy(snapshot.get("wiring") or {}),
                "active_geometry": copy.deepcopy(snapshot.get("geometry") or {}),
                "active_path": copy.deepcopy(snapshot.get("path") or {}),
                "active_compensation": copy.deepcopy(snapshot.get("compensation") or {}),
                "active_profile": copy.deepcopy(snapshot.get("profile") or {}),
                "active_combo": copy.deepcopy(snapshot.get("combo") or {}),
                "active_zero_load": copy.deepcopy(snapshot.get("zero_load") or {}),
                "active_line_r": copy.deepcopy(snapshot.get("line_resistances") or {}),
                "active_snapshot": copy.deepcopy(snapshot),
                "tare": copy.deepcopy(snapshot.get("tare") or tare_inactive()),
                "tare_ohm": (snapshot.get("derived") or {}).get("tare_ohm"),
            }
        except Exception as exc:
            return False, "candidate_copy_failed:" + str(exc)
        if self.before_commit is not None:
            try:
                self.before_commit(b, new_state)
            except Exception as exc:
                return False, str(exc)
        if b.locked_reason or b.recording or b.state in ("starting", "stopping", "stop_unconfirmed"):
            return False, _t("sensor.profile.host.board_busy")
        # commit: all fields together
        for key, val in new_state.items():
            setattr(b, key, val)
        b.pressure_cache = {}
        b.cache_stamp += 1
        b.apply_count += 1
        b.apply_history.append({"stamp": b.cache_stamp, "profile": (snapshot.get("profile") or {}).get("short_code"),
                                "combo_id": (snapshot.get("combo") or {}).get("combo_id"),
                                "revision_id": snapshot.get("revision_id"),
                                "resistance_only": bool(snapshot.get("resistance_only")),
                                "coordinate_system": snapshot.get("coordinate_system")})
        self.log.append(f"apply:{board_key}:{(snapshot.get('profile') or {}).get('short_code')}:{(snapshot.get('combo') or {}).get('combo_id')}")
        return True, ""

    def clear_active_config(self, board_key: str, *, reason: str = "") -> tuple[bool, str]:
        b = self.boards.get(board_key)
        if b is None:
            return False, "board_missing"
        if b.recording:
            return False, _t("sensor.profile.host.recording_locked")
        # no START/STOP/write; only clear active configuration and derived caches
        b.active_calibration = None
        b.active_wiring = None
        b.active_geometry = None
        b.active_path = None
        b.active_compensation = None
        b.active_profile = None
        b.active_combo = None
        b.active_zero_load = None
        b.active_line_r = None
        b.active_snapshot = None
        b.tare_ohm = None
        b.tare = tare_inactive()
        b.pressure_cache = {}
        b.cache_stamp += 1
        b.clear_count += 1
        b.clear_history.append(reason or "clear")
        self.log.append(f"clear:{board_key}:{reason}")
        return True, ""

    def apply_temporary_tare(self, board_key: str, baseline_ohm, *, reason: str = "") -> tuple[bool, str]:
        "ZH: 兼容旧数值型调用：按压力偏移(kPa)建立/清除临时调零，仅影响派生压力。 EN: Legacy numeric call: set/clear temporary tare as a pressure offset (kPa), affecting derived pressure only."
        b = self.boards.get(board_key)
        if b is None:
            return False, "board_missing"
        if baseline_ohm is None:
            tare = tare_inactive()
        else:
            tare = normalize_tare({"active": True, "explicit_no_pressure": True, "mode": "manual",
                                   "pressure_offset_kpa": float(baseline_ohm),
                                   "label": _t("sensor.profile.baseline.default_label")})
        return self.set_temporary_tare(board_key, tare, reason=reason)

    def set_temporary_tare(self, board_key: str, tare, *, reason: str = "") -> tuple[bool, str]:
        b = self.boards.get(board_key)
        if b is None:
            return False, "board_missing"
        try:
            doc = normalize_tare(tare) if tare else tare_inactive()
        except ValueError as exc:
            return False, str(exc)
        b.tare = copy.deepcopy(doc)
        b.tare_ohm = _tare_resistance_reference(doc) if doc.get("active") else None
        if isinstance(b.active_snapshot, Mapping):
            try:
                b.active_snapshot = refresh_snapshot_metadata(b.active_snapshot, tare=doc,
                                                               now=b.active_snapshot.get("updated_utc") or None)
            except Exception:
                pass
        b.pressure_cache = {}
        b.cache_stamp += 1
        return True, ""

    def current_resistances(self, board_key: str):
        b = self.boards.get(board_key)
        if b is None or b.raw_frame is None:
            return None
        return {pt: self.resistance_at(board_key, pt[0], pt[1]) for pt in self.sensor_coords(board_key)}

    def current_pressures(self, board_key: str):
        "ZH: 返回未调零的曲线压力（供临时调零捕获）；raw 电阻与曲线不变。 EN: Return un-tared curve pressures for tare capture; raw resistance and curve unchanged."
        b = self.boards.get(board_key)
        if b is None or b.active_calibration is None:
            return None
        snap = b.active_snapshot or {"curve": b.active_calibration, "resistance_only": False}
        out = {}
        for sr, sc in self.sensor_coords(board_key):
            ohm = self.resistance_at(board_key, sr, sc)
            p, reason = snapshot_pressure(snap, ohm, point=(sr, sc), apply_tare=False)
            out[(sr, sc)] = (p, ohm, reason)
        return out

    # -- raw frames / coords / pressure (raw R untouched) ---------------------
    def set_raw_frame(self, board_key: str, raw_frame: list, *, codes=None) -> None:
        b = self.boards[board_key]
        b.raw_frame = copy.deepcopy(raw_frame)
        if codes is not None:
            b.raw_codes = copy.deepcopy(codes)
        b.pressure_cache = {}
        b.cache_stamp += 1

    def sensor_coords(self, board_key: str) -> list[tuple[int, int]]:
        b = self.boards[board_key]
        geom = b.active_geometry or {}
        rows_map, cols_map = _mapping_pair(geom)
        prof = b.active_profile or {}
        sr_n = _int_or_none(prof.get("rows")) or _int_or_none(geom.get("sensor_rows")) or b.rows
        sc_n = _int_or_none(prof.get("cols")) or _int_or_none(geom.get("sensor_cols")) or b.cols
        if rows_map is None or cols_map is None:
            return [(r, c) for r in range(1, min(sr_n, b.rows) + 1) for c in range(1, min(sc_n, b.cols) + 1)]
        axis_swap = bool(geom.get("axis_swap", False))
        inv_rows = {}
        inv_cols = {}
        if axis_swap:
            # S[col_to_sensor[c]-1, row_to_sensor[r]-1] = D[r,c]
            for br, sv in enumerate(rows_map, start=1):
                if sv is not None:
                    inv_cols.setdefault(int(sv), br)
            for bc, sv in enumerate(cols_map, start=1):
                if sv is not None:
                    inv_rows.setdefault(int(sv), bc)
        else:
            for br, sv in enumerate(rows_map, start=1):
                if sv is not None:
                    inv_rows.setdefault(int(sv), br)
            for bc, sv in enumerate(cols_map, start=1):
                if sv is not None:
                    inv_cols.setdefault(int(sv), bc)
        out = []
        for sr in sorted(inv_rows):
            for sc in sorted(inv_cols):
                out.append((sr, sc))
        return out

    def board_coord_for_sensor(self, board_key: str, sr: int, sc: int):
        b = self.boards[board_key]
        geom = b.active_geometry or {}
        rows_map, cols_map = _mapping_pair(geom)
        if rows_map is None or cols_map is None:
            return (sr, sc) if sr <= b.rows and sc <= b.cols else None
        axis_swap = bool(geom.get("axis_swap", False))
        if axis_swap:
            inv_rows = {int(sv): bc for bc, sv in enumerate(cols_map, start=1) if sv is not None}
            inv_cols = {int(sv): br for br, sv in enumerate(rows_map, start=1) if sv is not None}
        else:
            inv_rows = {int(sv): br for br, sv in enumerate(rows_map, start=1) if sv is not None}
            inv_cols = {int(sv): bc for bc, sv in enumerate(cols_map, start=1) if sv is not None}
        br = inv_rows.get(sr)
        bc = inv_cols.get(sc)
        if br is None or bc is None:
            return None
        return (br, bc)

    def resistance_at(self, board_key: str, sr: int, sc: int):
        b = self.boards[board_key]
        bc = self.board_coord_for_sensor(board_key, sr, sc)
        if bc is None or b.raw_frame is None:
            return None
        br, col = bc
        try:
            return float(b.raw_frame[br - 1][col - 1])
        except (IndexError, TypeError, ValueError):
            return None

    def pressure_at(self, board_key: str, sr: int, sc: int):
        """ZH: 仅用该板当前冻结快照与原始阻值换算压力；无曲线/无效返回 None 与原因；绝不扣 20Ω 或路径。 EN: Pressure from the board's frozen snapshot and raw resistance only; None + reason when no curve/invalid; never subtracts 20 Ω or path."""
        b = self.boards[board_key]
        ohm = self.resistance_at(board_key, sr, sc)
        cal = b.active_calibration
        if cal is None:
            return None, ohm, "resistance_only"
        snap = b.active_snapshot or {"curve": cal, "resistance_only": False}
        p, reason = snapshot_pressure(snap, ohm, point=(sr, sc))
        return p, ohm, reason

    def refresh_derived(self, board_key: str) -> dict:
        b = self.boards[board_key]
        out = {}
        for sr, sc in self.sensor_coords(board_key):
            out[(sr, sc)] = self.pressure_at(board_key, sr, sc)
        b.pressure_cache = out
        return out

    def state_snapshot(self, board_key: str) -> dict:
        b = self.boards[board_key]
        return {k: copy.deepcopy(getattr(b, k)) for k in (
            "state", "recording", "active_calibration", "active_wiring", "active_geometry",
            "active_path", "active_compensation", "active_profile", "active_combo",
            "active_snapshot", "tare_ohm", "tare", "apply_count", "clear_count", "stop_count",
            "finalize_count", "pressure_cache", "cache_stamp", "raw_frame", "raw_codes")}


# --------------------------------------------------------------------------- prompt / status / results | ZH: 提示、状态与结果
@dataclass
class ProfilePrompt:
    board_key: str = ""
    kind: str = "restore"  # restore | fixed_fallback
    device_id: str = ""
    short_code: str = ""
    device_name: str = ""
    combo_id: str = ""
    combo_name: str = ""
    revision_id: str = ""
    revision_version: str = ""
    wiring_name: str = ""
    wiring_version: Any = None
    wiring_source: str = ""
    curve_text: str = ""
    requires_review: bool = False
    issues: list = field(default_factory=list)
    fallback_reason: str = ""
    fallback_text: str = ""
    fixed_available: bool = False
    fixed_checked: bool = False
    legacy: bool = False

    def headline(self) -> str:
        "ZH: 例如 “上次使用 S01 · 排线 1 · 曲线 v2”。 EN: e.g. “Last used S01 · Wiring 1 · Curve v2”."""
        wiring = self.wiring_name or _t("sensor.profile.wiring.default_name")
        curve = self.curve_text or _t("ui.profile.curve.resistance_only")
        return _t("ui.profile.prompt.headline", _0=self.short_code or "--", _1=wiring, _2=curve)

    def detail(self) -> str:
        parts = []
        if self.device_name:
            parts.append(self.device_name)
        if self.combo_name:
            parts.append(self.combo_name)
        if self.fallback_text:
            parts.append(self.fallback_text)
        if self.requires_review:
            parts.append(_t("ui.profile.prompt.review_hint"))
        return " · ".join(parts)

    def review_text(self) -> str:
        return "; ".join(str(i.get("message") or "") for i in self.issues if i.get("message"))

    def to_dict(self) -> dict:
        out = {k: copy.deepcopy(getattr(self, k)) for k in self.__dataclass_fields__}
        out["headline"] = self.headline()
        out["detail"] = self.detail()
        return out


@dataclass
class StatusInfo:
    board_key: str = ""
    mode: str = "manual"  # fixed_auto | confirmed | resistance_only | pending | unbound | manual | disconnected
    short_code: str = ""
    device_name: str = ""
    combo_id: str = ""
    revision_id: str = ""
    curve_version: str = ""
    wiring_label: str = ""
    auto: bool = False
    can_change: bool = True
    fallback_reason: str = ""

    def text(self) -> str:
        if self.mode == "fixed_auto":
            return _t("ui.profile.status.auto", _0=self.short_code or "--")
        if self.mode == "confirmed":
            curve = (_t("ui.profile.curve.version", _0=self.curve_version) if self.curve_version
                     else _t("ui.profile.curve.resistance_only"))
            return _t("ui.profile.status.confirmed", _0=self.short_code or "--",
                      _1=self.wiring_label or _t("sensor.profile.wiring.default_name"),
                      _2=curve)
        if self.mode == "resistance_only":
            return _t("ui.profile.status.resistance_only")
        if self.mode == "pending":
            return _t("ui.profile.status.pending", _0=self.short_code or "--")
        if self.mode == "unbound":
            return _t("ui.profile.status.unbound")
        if self.mode == "disconnected":
            return _t("ui.profile.status.disconnected")
        return _t("ui.profile.status.manual")

    def to_dict(self) -> dict:
        out = {k: copy.deepcopy(getattr(self, k)) for k in self.__dataclass_fields__}
        out["text"] = self.text()
        return out


@dataclass
class ApplyOutcome:
    ok: bool = False
    code: str = ""
    message: str = ""
    requires_review: bool = False
    issues: list = field(default_factory=list)
    candidate: Candidate | None = None
    snapshot: dict | None = None
    fixed_enabled: bool = False
    saved_profile: SL.Device | None = None
    saved_combo: dict | None = None
    applied: bool = False
    stopped: bool = False
    finalized: bool = False
    board_key: str = ""

    def summary(self) -> dict:
        return {"ok": self.ok, "code": self.code, "message": self.message,
                "requires_review": self.requires_review, "fixed_enabled": self.fixed_enabled,
                "applied": self.applied, "stopped": self.stopped, "finalized": self.finalized,
                "board_key": self.board_key,
                "short_code": (self.snapshot or {}).get("profile", {}).get("short_code") if self.snapshot else "",
                "saved_profile_id": self.saved_profile.device_id if self.saved_profile else ""}


@dataclass
class ChangeResult:
    ok: bool = False
    cancelled: bool = False
    code: str = ""
    message: str = ""
    board_key: str = ""
    stopped: bool = False
    finalized: bool = False


@dataclass
class _Conn:
    board_key: str = ""
    scope: str = ""
    identity: tuple = ()
    epoch: int = 1
    global_epoch: int = 1
    connected: bool = True
    prompt: ProfilePrompt | None = None
    confirmed: bool = False
    auto: bool = False
    active_mode: str = "unbound"
    active_device_id: str = ""
    active_combo_id: str = ""
    active_revision_id: str = ""
    active_short_code: str = ""
    active_device_name: str = ""
    active_curve_version: str = ""
    active_wiring_label: str = ""
    active_snapshot: dict | None = None
    fixed_enabled: bool = False
    change_ready: bool = False
    swap_declared: bool = False
    tare_ohm: float | None = None
    tare: dict = field(default_factory=tare_inactive)
    fallback_reason: str = ""
    fallback_text: str = ""
    legacy: bool = False
    last_target: BoardContext | None = None


# --------------------------------------------------------------------------- session manager | ZH: 会话管理
class ProfileSessionManager:
    """ZH: 连接级档案状态机：一次有效连接一次提示/一次固定自动沿用；切换前停止与录制收尾；按板隔离；
    未确认前旧配置不参与新帧；所有应用先完整校验再原子切换。
    EN: Connection-level profile state machine: one prompt / one fixed auto-restore per effective connection;
    stop + recording finalize before switching; per-board isolation; old config never applies to new frames before
    confirmation; every apply validates the whole candidate before an atomic swap."""

    def __init__(self, library: SL.SensorLibrary, host: ProfileHostBase | None = None, *,
                 now: Callable[[], str] | None = None):
        self.lib = library
        self.host = host or ProfileHostBase()
        self._now = now if callable(now) else SL.utc_now
        self._conns: dict[str, _Conn] = {}
        self._events: list[dict] = []
        self._listeners: list[Callable[[dict], None]] = []
        self._epoch = 0

    # -- events ---------------------------------------------------------------
    def add_listener(self, fn: Callable[[dict], None]) -> None:
        if callable(fn) and fn not in self._listeners:
            self._listeners.append(fn)

    def remove_listener(self, fn: Callable[[dict], None]) -> None:
        if fn in self._listeners:
            self._listeners.remove(fn)

    def _emit(self, event: dict) -> None:
        self._events.append(event)
        for fn in tuple(self._listeners):
            try:
                fn(event)
            except Exception:
                pass

    def drain_events(self) -> list[dict]:
        out = list(self._events)
        self._events.clear()
        return out

    # -- targets / helpers ----------------------------------------------------
    def _now_str(self) -> str:
        try:
            return str(self._now()) if self._now else SL.utc_now()
        except Exception:
            return SL.utc_now()

    def _targets(self, targets=None) -> list[BoardContext]:
        if targets is None:
            try:
                raw = self.host.board_targets() or []
            except Exception:
                raw = []
        else:
            raw = targets
        out = []
        for item in raw:
            t = coerce_board(item)
            if t is not None:
                out.append(t)
        return out

    def target(self, key: str):
        for t in self._targets():
            if t.key == key:
                return t
        return None

    def _notify(self, level: str, text: str) -> None:
        try:
            self.host.notify(level, text)
        except Exception:
            pass

    def _event_common(self, key: str, t: BoardContext | None = None) -> dict:
        return {"board_key": key, "target": copy.deepcopy(t) if t is not None else None,
                "status": self.status_for(key)}

    def _status_emit(self, key: str, t: BoardContext | None = None) -> None:
        ev = self._event_common(key, t)
        ev["type"] = "status"
        self._emit(ev)

    # -- status/prompt accessors ---------------------------------------------
    def prompt_for(self, key: str) -> ProfilePrompt | None:
        conn = self._conns.get(key)
        if conn is None or not conn.connected or conn.prompt is None:
            return None
        return copy.deepcopy(conn.prompt)

    def status_for(self, key: str) -> StatusInfo:
        conn = self._conns.get(key)
        if conn is None:
            return StatusInfo(board_key=key, mode="manual")
        if not conn.connected:
            return StatusInfo(board_key=key, mode="disconnected", short_code=conn.active_short_code)
        if conn.auto or conn.fixed_enabled:
            return StatusInfo(board_key=key, mode="fixed_auto", short_code=conn.active_short_code,
                              device_name=conn.active_device_name, combo_id=conn.active_combo_id,
                              revision_id=conn.active_revision_id,
                              curve_version=conn.active_curve_version,
                              wiring_label=conn.active_wiring_label, auto=True,
                              fallback_reason=conn.fallback_reason)
        if conn.active_mode == "combo":
            return StatusInfo(board_key=key, mode="confirmed", short_code=conn.active_short_code,
                              device_name=conn.active_device_name, combo_id=conn.active_combo_id,
                              revision_id=conn.active_revision_id, 
                              curve_version=conn.active_curve_version,
                              wiring_label=conn.active_wiring_label,
                              fallback_reason=conn.fallback_reason)
        if conn.active_mode == "legacy_combo":
            return StatusInfo(board_key=key, mode="confirmed", short_code=conn.active_short_code,
                              device_name=conn.active_device_name, combo_id="",
                              revision_id=conn.active_revision_id,
                              curve_version=conn.active_curve_version,
                              wiring_label=conn.active_wiring_label,
                              fallback_reason=conn.fallback_reason)
        if conn.active_mode == "resistance_only":
            return StatusInfo(board_key=key, mode="resistance_only", auto=False)
        if conn.prompt is not None:
            return StatusInfo(board_key=key, mode="pending", short_code=conn.prompt.short_code)
        if conn.active_mode == "unbound":
            return StatusInfo(board_key=key, mode="unbound")
        return StatusInfo(board_key=key, mode="manual")

    def connections(self) -> dict:
        "ZH: 调试/测试用连接状态摘要。 EN: Connection state summary for debugging/tests."""
        return {k: {"scope": c.scope, "epoch": c.epoch, "global_epoch": c.global_epoch,
                    "connected": c.connected, "confirmed": c.confirmed, "auto": c.auto,
                    "active_mode": c.active_mode, "active_combo_id": c.active_combo_id,
                    "active_revision_id": c.active_revision_id, "fixed_enabled": c.fixed_enabled,
                    "change_ready": c.change_ready, "swap_declared": c.swap_declared,
                    "has_prompt": c.prompt is not None, "fallback_reason": c.fallback_reason}
                for k, c in self._conns.items()}

    # -- connection sync ------------------------------------------------------
    def _set_active_from_snapshot(self, conn: _Conn, snapshot: dict, *, auto: bool = False,
                                  legacy: bool = False) -> None:
        prof = snapshot.get("profile") or {}
        combo = snapshot.get("combo") or {}
        wiring = snapshot.get("wiring") or {}
        conn.active_snapshot = copy.deepcopy(snapshot)
        conn.active_mode = "legacy_combo" if legacy else "combo"
        conn.active_device_id = str(prof.get("device_id") or "")
        conn.active_combo_id = str(combo.get("combo_id") or "")
        conn.active_revision_id = str(snapshot.get("revision_id") or "")
        conn.active_short_code = str(prof.get("short_code") or "")
        conn.active_device_name = str(prof.get("name") or "")
        conn.active_curve_version = str((snapshot.get("derived") or {}).get("curve_version") or "")
        conn.active_wiring_label = wiring_label(wiring)
        conn.auto = bool(auto)
        conn.confirmed = True
        conn.prompt = None
        conn.legacy = bool(legacy)
        conn.tare = copy.deepcopy(snapshot.get("tare") or tare_inactive())
        conn.tare_ohm = (snapshot.get("derived") or {}).get("tare_ohm")

    def _clear_active(self, conn: _Conn, *, mode: str = "resistance_only") -> None:
        conn.active_snapshot = None
        conn.active_device_id = ""
        conn.active_combo_id = ""
        conn.active_revision_id = ""
        conn.active_short_code = ""
        conn.active_device_name = ""
        conn.active_curve_version = ""
        conn.active_wiring_label = ""
        conn.active_mode = mode
        conn.auto = False
        conn.prompt = None
        conn.tare_ohm = None
        conn.tare = tare_inactive()

    def _clear_stale_for_new_connection(self, t: BoardContext) -> None:
        if t.recording or t.state in ("starting", "stopping"):
            return
        try:
            self.host.clear_active_config(t.key, reason="new_connection")
        except Exception:
            pass

    def _auto_fixed(self, t: BoardContext, conn: _Conn) -> bool:
        if not t.trusted or not t.persistent():
            return False
        fixed = self.lib.get_fixed(conn.scope)
        if not fixed:
            return False
        reason, message = self._fixed_problem(fixed, t, conn)
        if reason:
            conn.fallback_reason = reason
            conn.fallback_text = message
            return False
        dev = self.lib.get_device(fixed.get("device_id"))
        combo = dev.combo(fixed.get("combo_id")) if dev is not None else None
        cand = build_candidate(dev, combo, t, allow_review=False)
        if not cand.ok or cand.snapshot is None:
            conn.fallback_reason = cand.code or "candidate_failed"
            conn.fallback_text = cand.message or _t("sensor.profile.fixed.fallback")
            return False
        ok, msg = self.host.apply_profile_candidate(t.key, cand.snapshot)
        if not ok:
            conn.fallback_reason = "apply_failed"
            conn.fallback_text = str(msg or _t("sensor.profile.fixed.fallback"))
            return False
        self._set_active_from_snapshot(conn, cand.snapshot, auto=True)
        conn.fixed_enabled = True
        conn.fallback_reason = ""
        conn.fallback_text = ""
        try:
            self.lib.record_profile_usage(conn.scope, dev.device_id, combo["combo_id"],
                                          board_model=t.model, board_uid=t.uid, board_label=t.label,
                                          simulated=t.simulated, persistent=t.persistent())
        except Exception:
            pass
        ev = self._event_common(t.key, t)
        ev.update({"type": "auto_applied", "snapshot": copy.deepcopy(cand.snapshot),
                   "fixed": copy.deepcopy(fixed)})
        self._emit(ev)
        self._status_emit(t.key, t)
        return True

    def _fixed_problem(self, fixed: Mapping, t: BoardContext, conn: _Conn) -> tuple[str, str]:
        "ZH: 校验固定授权：返回 (原因代码, 可读说明)；空原因表示通过。 EN: Validate fixed authorization: returns (reason code, readable text); empty reason means valid."""
        if not t.trusted:
            return "unknown_identity", _t("sensor.profile.fixed.unknown_identity")
        if not t.persistent():
            return "unknown_identity", _t("sensor.profile.fixed.unknown_identity")
        dev = self.lib.get_device(fixed.get("device_id"))
        if dev is None:
            return "profile_missing", _t("sensor.profile.fixed.profile_missing")
        if dev.archived:
            return "profile_archived", _t("sensor.profile.fixed.profile_archived", _0=dev.name)
        combo = dev.combo(str(fixed.get("combo_id") or ""))
        if combo is None:
            return "combo_missing", _t("sensor.profile.fixed.combo_missing")
        actual = fixed_fingerprint(dev, combo, t)
        expected = fixed.get("fingerprint") or {}
        if expected != actual:
            # find the most useful reason
            if expected.get("source") != actual.get("source") or expected.get("board") != actual.get("board"):
                return "board_conflict", _t("sensor.profile.fixed.board_conflict")
            ep = expected.get("profile") or {}
            ap = actual.get("profile") or {}
            if ep.get("device_digest") != ap.get("device_digest") or ep.get("profile_version") != ap.get("profile_version"):
                return "profile_changed", _t("sensor.profile.fixed.profile_changed")
            if ep.get("combo_digest") != ap.get("combo_digest") or ep.get("revision_data_digest") != ap.get("revision_data_digest") or ep.get("revision_id") != ap.get("revision_id"):
                return "combo_changed", _t("sensor.profile.fixed.combo_changed")
            if ep.get("path_fingerprint") != ap.get("path_fingerprint"):
                return "path_changed", _t("sensor.profile.fixed.path_changed")
            if ep.get("wiring_digest") != ap.get("wiring_digest") or ep.get("wiring_preset_id") != ap.get("wiring_preset_id") or ep.get("wiring_preset_version") != ap.get("wiring_preset_version"):
                return "wiring_changed", _t("sensor.profile.fixed.wiring_changed")
            if ep.get("geometry_fingerprint") != ap.get("geometry_fingerprint"):
                return "mapping_changed", _t("sensor.profile.fixed.mapping_changed")
            return "fingerprint_mismatch", _t("sensor.profile.fixed.fallback")
        if fixed.get("device_digest") and str(fixed.get("device_digest")) != SL.device_content_digest(dev):
            return "profile_changed", _t("sensor.profile.fixed.profile_changed")
        if fixed.get("combo_digest") and str(fixed.get("combo_digest")) != combo_digest(dev, combo):
            return "combo_changed", _t("sensor.profile.fixed.combo_changed")
        cand = build_candidate(dev, combo, t, allow_review=False)
        if not cand.ok:
            return cand.code or "candidate_failed", cand.message or _t("sensor.profile.fixed.fallback")
        return "", ""

    def _prompt_from_candidate(self, t: BoardContext, conn: _Conn, cand: Candidate, dev: SL.Device,
                               combo: Mapping, *, legacy: bool = False) -> ProfilePrompt:
        rid = str(combo.get("revision_id") or "")
        rev = dev.revision(rid) if rid else None
        wiring = combo.get("wiring") or {}
        issues = list(cand.issues or [])
        return ProfilePrompt(
            board_key=t.key, kind=("fixed_fallback" if conn.fallback_reason else "restore"),
            device_id=dev.device_id, short_code=SL.device_short_code(dev), device_name=dev.name,
            combo_id=str(combo.get("combo_id") or ""), combo_name=str(combo.get("name") or ""),
            revision_id=rid, revision_version=(rev.display_version if rev is not None else ""),
            wiring_name=wiring_label(wiring), wiring_version=wiring.get("preset_version"),
            wiring_source=str(wiring.get("source") or ""),
            curve_text=(_t("ui.profile.curve.version", _0=rev.display_version) if rev is not None
                        else _t("ui.profile.curve.resistance_only")),
            requires_review=bool(cand.requires_review or any(i.get("severity") == "review" for i in issues)),
            issues=issues, fallback_reason=conn.fallback_reason, fallback_text=conn.fallback_text,
            fixed_available=bool(t.trusted and t.persistent()), fixed_checked=False, legacy=bool(legacy))

    def _make_prompt(self, t: BoardContext, conn: _Conn) -> ProfilePrompt | None:
        if not t.trusted:
            conn.active_mode = "unbound" if not conn.confirmed else conn.active_mode
            return None
        active = self.lib.get_profile_active(conn.scope)
        if active:
            mode = str(active.get("mode") or "combo")
            if mode == "resistance_only":
                conn.active_mode = "resistance_only"
                conn.confirmed = True
                conn.auto = False
                return None
            if mode == "combo":
                dev = self.lib.get_device(active.get("device_id"))
                combo = dev.combo(str(active.get("combo_id") or "")) if dev is not None else None
                if dev is not None and combo is not None and not dev.archived:
                    cand = build_candidate(dev, combo, t, allow_review=False)
                    if cand.ok and cand.snapshot is not None:
                        return self._prompt_from_candidate(t, conn, cand, dev, combo)
                    if cand.requires_review:
                        preview = build_candidate(dev, combo, t, allow_review=True)
                        base = preview if preview.ok else cand
                        return self._prompt_from_candidate(t, conn, base, dev, combo)
                    conn.fallback_reason = conn.fallback_reason or cand.code or "invalid"
                    conn.fallback_text = conn.fallback_text or cand.message or ""
        # legacy last_used only as a candidate (never auto; never fixed)
        try:
            binding = self.lib.last_used(conn.scope)
        except Exception:
            binding = None
        if binding is not None and binding.device_id:
            dev = self.lib.get_device(binding.device_id)
            if dev is not None and not dev.archived:
                rev = dev.revision(binding.revision_id) if binding.revision_id else dev.default_revision()
                if rev is not None:
                    cand = legacy_candidate(self.lib, binding, t, allow_review=False)
                    if cand.ok and cand.snapshot is not None:
                        combo = {"combo_id": "", "name": _t("sensor.profile.legacy.combo_name"),
                                 "revision_id": rev.revision_id, "curve_basis": rev.resistance_basis,
                                 "wiring": default_wiring_ref(source="legacy_default")}
                        return self._prompt_from_candidate(t, conn, cand, dev, combo, legacy=True)
                    if cand.requires_review:
                        preview = legacy_candidate(self.lib, binding, t, allow_review=True)
                        combo = {"combo_id": "", "name": _t("sensor.profile.legacy.combo_name"),
                                 "revision_id": rev.revision_id, "curve_basis": rev.resistance_basis,
                                 "wiring": default_wiring_ref(source="legacy_default")}
                        return self._prompt_from_candidate(t, conn, preview if preview.ok else cand, dev, combo, legacy=True)
        return None

    def sync_connections(self, targets=None) -> list[dict]:
        "ZH: 同步当前连接：识别新有效连接（清旧配置、固定自动沿用或一次提示）、掉线（清残留配置）；同一连接内停止/开始、切菜单、增减通信口不重复提示。 EN: Sync current connections: detect new effective connections (clear old config, fixed auto-restore or one prompt) and disconnects (clear stale config); stop/start, menu switches and port add/remove inside one connection never re-prompt."""
        ts = self._targets(targets)
        by_key = {t.key: t for t in ts}
        # disconnected / removed boards
        for key, conn in list(self._conns.items()):
            t = by_key.get(key)
            if t is not None and t.connected_effective():
                continue
            if conn.connected:
                conn.connected = False
                conn.prompt = None
                conn.confirmed = False
                conn.auto = False
                conn.fixed_enabled = False
                conn.change_ready = False
                conn.swap_declared = False
                conn.active_mode = "unbound"
                conn.active_snapshot = None
                conn.tare_ohm = None
                if t is not None:
                    self._clear_stale_for_new_connection(t)
                elif conn.last_target is not None:
                    try:
                        self.host.clear_active_config(key, reason="disconnected")
                    except Exception:
                        pass
                ev = self._event_common(key, t)
                ev["type"] = "disconnected"
                self._emit(ev)
                self._status_emit(key, t)
        # connected boards
        for key, t in by_key.items():
            if not t.connected_effective():
                continue
            scope = t.scope()
            identity = (scope, t.boot, t.model, t.simulated)
            conn = self._conns.get(key)
            if conn is None or not conn.connected or conn.identity != identity:
                self._epoch += 1
                epoch = (conn.epoch + 1) if conn is not None else 1
                conn = _Conn(board_key=key, scope=scope, identity=identity, epoch=epoch,
                             global_epoch=self._epoch, connected=True)
                self._conns[key] = conn
                conn.last_target = t
                # before confirmation, old values must not apply to new frames
                self._clear_stale_for_new_connection(t)
                if self._auto_fixed(t, conn):
                    continue
                prompt = self._make_prompt(t, conn)
                if prompt is not None:
                    conn.prompt = prompt
                    ev = self._event_common(key, t)
                    ev.update({"type": "prompt", "prompt": copy.deepcopy(prompt)})
                    self._emit(ev)
                    if conn.fallback_reason:
                        ev2 = self._event_common(key, t)
                        ev2.update({"type": "fixed_fallback", "reason": conn.fallback_reason,
                                    "text": conn.fallback_text})
                        self._emit(ev2)
                else:
                    if conn.fallback_reason:
                        ev = self._event_common(key, t)
                        ev.update({"type": "fixed_fallback", "reason": conn.fallback_reason,
                                   "text": conn.fallback_text})
                        self._emit(ev)
                    elif conn.active_mode not in ("resistance_only",):
                        ev = self._event_common(key, t)
                        ev["type"] = "manual_required"
                        self._emit(ev)
                self._status_emit(key, t)
            else:
                conn.connected = True
                conn.last_target = t
                conn.scope = scope
        return self.drain_events()

    # -- change readiness -----------------------------------------------------
    def _ensure_ready(self, t: BoardContext, conn: _Conn, *, confirm: bool = True) -> tuple[bool, str, bool, bool]:
        "ZH: 换片/换线/改配置前只停止目标板并在录制时按 07 收尾（由宿主确认/弹保存面板）；其它板不触碰。 EN: Before swap/rewire/config change, stop only the target board and finalize recording per 07 (host confirms/opens save panel); never touches other boards."""
        if conn.change_ready:
            return True, "", False, False
        if t.locked_reason:
            return False, t.locked_reason, False, False
        busy = bool(t.recording) or t.state in ("capturing", "waiting_first")
        if not busy:
            if t.state in ("starting", "stopping", "stop_unconfirmed"):
                return False, _t("sensor.profile.host.board_busy"), False, False
            return True, "", False, False
        try:
            ok, msg = self.host.stop_and_finalize(t.key, reason="sensor_change", confirm=confirm)
        except Exception as exc:
            return False, str(exc), False, False
        if not ok:
            return False, str(msg or _t("sensor.profile.host.stop_cancelled")), False, False
        # Re-read target to know what actually happened.
        fresh = self.target(t.key) or t
        conn.last_target = fresh
        return True, "", True, bool(t.recording)

    # -- public actions -------------------------------------------------------
    def use_prompt(self, key: str, *, fixed: bool = False, allow_review: bool = False) -> ApplyOutcome:
        "ZH: 一键沿用待确认候选（不弹多层确认，不采集/标定/写板）；可选固定安装授权。 EN: One-click use of the pending candidate (no multi-step confirm, no capture/calibration/board write); optional fixed-install authorization."""
        t = self.target(key)
        conn = self._conns.get(key)
        if t is None or conn is None or conn.prompt is None:
            return ApplyOutcome(ok=False, code="no_prompt", message=_t("sensor.profile.action.no_prompt"), board_key=key)
        prompt = conn.prompt
        if fixed and not (t.trusted and t.persistent()):
            return ApplyOutcome(ok=False, code="fixed_unavailable",
                                message=_t("sensor.profile.fixed.unknown_identity"), board_key=key)
        if fixed and prompt.legacy:
            return ApplyOutcome(ok=False, code="fixed_unavailable",
                                message=_t("sensor.profile.fixed.legacy_not_allowed"), board_key=key)
        if prompt.requires_review and not allow_review:
            return ApplyOutcome(ok=False, code="review_required", requires_review=True,
                                issues=copy.deepcopy(prompt.issues),
                                message=_t("sensor.profile.compat.review_required"), board_key=key)
        ready, why, stopped, finalized = self._ensure_ready(t, conn)
        if not ready:
            return ApplyOutcome(ok=False, code="not_ready", message=why, stopped=stopped,
                                finalized=finalized, board_key=key)
        if prompt.legacy:
            binding = self.lib.last_used(conn.scope)
            cand = legacy_candidate(self.lib, binding, t, allow_review=allow_review)
            if fixed:
                return ApplyOutcome(ok=False, code="fixed_unavailable",
                                    message=_t("sensor.profile.fixed.legacy_not_allowed"), board_key=key)
            dev = self.lib.get_device(binding.device_id) if binding is not None else None
            combo = None
        else:
            dev = self.lib.get_device(prompt.device_id)
            combo = dev.combo(prompt.combo_id) if dev is not None else None
            if dev is None or combo is None:
                return ApplyOutcome(ok=False, code="profile_missing", message=_t("sensor.profile.compat.profile_missing"), board_key=key)
            cand = build_candidate(dev, combo, t, allow_review=allow_review)
        if not cand.ok or cand.snapshot is None:
            out = ApplyOutcome(ok=False, code=cand.code or "invalid", message=cand.message,
                               requires_review=cand.requires_review, issues=copy.deepcopy(cand.issues),
                               candidate=cand, board_key=key)
            if cand.requires_review:
                out.message = _t("sensor.profile.compat.review_required")
            return out
        ok, msg = self.host.apply_profile_candidate(key, cand.snapshot)
        if not ok:
            return ApplyOutcome(ok=False, code="apply_failed", message=str(msg or _t("sensor.profile.action.apply_failed")),
                                candidate=cand, board_key=key, stopped=stopped, finalized=finalized)
        fixed_ok = False
        if prompt.legacy:
            binding = self.lib.last_used(conn.scope)
            if binding is not None:
                self.lib.record_binding(conn.scope, binding.device_id, binding.revision_id,
                                        board_model=t.model, board_uid=t.uid, board_label=t.label,
                                        simulated=t.simulated, persistent=t.persistent())
            self._set_active_from_snapshot(conn, cand.snapshot, auto=False, legacy=True)
        else:
            self.lib.record_profile_usage(conn.scope, dev.device_id, combo["combo_id"],
                                          board_model=t.model, board_uid=t.uid, board_label=t.label,
                                          simulated=t.simulated, persistent=t.persistent())
            if fixed:
                fp = fixed_fingerprint(dev, combo, t)
                self.lib.set_fixed(conn.scope, dev.device_id, combo["combo_id"], fp,
                                   device_digest=SL.device_content_digest(dev),
                                   combo_digest=combo_digest(dev, combo),
                                   board_model=t.model, board_uid=t.uid, board_label=t.label,
                                   simulated=t.simulated)
                conn.fixed_enabled = True
                fixed_ok = True
            else:
                if self.lib.get_fixed(conn.scope):
                    self.lib.revoke_fixed(conn.scope)
                conn.fixed_enabled = False
            self._set_active_from_snapshot(conn, cand.snapshot, auto=fixed_ok)
        conn.confirmed = True
        conn.change_ready = False
        conn.swap_declared = False
        conn.prompt = None
        conn.fallback_reason = ""
        conn.fallback_text = ""
        conn.tare_ohm = None
        ev = self._event_common(key, t)
        ev.update({"type": "applied", "source": "prompt", "snapshot": copy.deepcopy(cand.snapshot),
                   "fixed": fixed_ok})
        self._emit(ev)
        self._status_emit(key, t)
        return ApplyOutcome(ok=True, applied=True, candidate=cand, snapshot=cand.snapshot,
                            fixed_enabled=fixed_ok, board_key=key, stopped=stopped, finalized=finalized)

    def resistance_only(self, key: str) -> ApplyOutcome:
        "ZH: 显式仅电阻（板端坐标）：清除本板旧曲线/映射/补偿/临时基线，撤销固定授权，记录本次选择；不删除库。 EN: Explicit Resistance-only (board coordinates): clears this board's old curve/mapping/compensation/temp baseline, revokes fixed authorization and records the choice; library data stays."""
        t = self.target(key)
        conn = self._conns.get(key)
        if t is None or conn is None:
            return ApplyOutcome(ok=False, code="board_missing", message=_t("sensor.profile.compat.board_disconnected"), board_key=key)
        ready, why, stopped, finalized = self._ensure_ready(t, conn)
        if not ready:
            return ApplyOutcome(ok=False, code="not_ready", message=why, board_key=key)
        ok, msg = self.host.clear_active_config(key, reason="resistance_only")
        if not ok:
            return ApplyOutcome(ok=False, code="clear_failed", message=str(msg or _t("sensor.profile.action.apply_failed")), board_key=key)
        self.lib.record_profile_resistance_only(conn.scope, board_model=t.model, board_uid=t.uid,
                                                board_label=t.label, simulated=t.simulated,
                                                persistent=t.persistent(), revoke_fixed=True)
        self._clear_active(conn, mode="resistance_only")
        conn.confirmed = True
        conn.fixed_enabled = False
        conn.change_ready = False
        conn.swap_declared = False
        conn.fallback_reason = ""
        conn.fallback_text = ""
        ev = self._event_common(key, t)
        ev["type"] = "resistance_only"
        self._emit(ev)
        self._status_emit(key, t)
        return ApplyOutcome(ok=True, applied=True, code="resistance_only", board_key=key,
                            stopped=stopped, finalized=finalized, snapshot=None, fixed_enabled=False)

    def change_sensor(self, key: str, *, reason: str = "user") -> ChangeResult:
        "ZH: 打开更换传感器流程前只停止目标板并处理录制（07）；不立即解绑，用户取消时保留旧状态。 EN: Before the change-sensor flow, stop only the target board and handle recording (07); the old binding is not cleared yet, so cancelling keeps the old state."""
        t = self.target(key)
        conn = self._conns.get(key)
        if t is None or conn is None:
            return ChangeResult(ok=False, code="board_missing", message=_t("sensor.profile.compat.board_disconnected"), board_key=key)
        ok, why = self.host.can_change(key)
        if not ok:
            return ChangeResult(ok=False, code="not_changeable", message=str(why), board_key=key)
        ready, why, stopped, finalized = self._ensure_ready(t, conn)
        if not ready:
            return ChangeResult(ok=False, cancelled=("cancel" in str(why).lower() or "取消" in str(why)),
                                code="not_ready", message=why, board_key=key)
        conn.change_ready = True
        conn.prompt = None  # never re-prompt for this effective connection
        ev = self._event_common(key, t)
        ev.update({"type": "change_started", "stopped": stopped, "finalized": finalized})
        self._emit(ev)
        self._status_emit(key, t)
        return ChangeResult(ok=True, board_key=key, stopped=stopped, finalized=finalized)

    def cancel_change(self, key: str) -> dict:
        "ZH: 取消更换：若尚未声明换片/解绑，旧状态保留；已声明换片或解绑则不会重新激活旧值。 EN: Cancel change: old state stays only when no swap/unbind was declared; after a declared swap/unbind old values never reactivate."""
        conn = self._conns.get(key)
        if conn is None:
            return {"ok": False, "code": "board_missing"}
        conn.change_ready = False
        self._status_emit(key, self.target(key))
        return {"ok": True, "swap_declared": conn.swap_declared,
                "active_mode": conn.active_mode, "cleared": conn.swap_declared}

    def declare_swap(self, key: str, *, reason: str = "declared_swap") -> ApplyOutcome:
        "ZH: 用户确认已换片/已解绑：立即清空本板活动配置与固定授权并记为仅电阻；之后取消不会恢复旧值。 EN: User confirmed the swap/unbind: immediately clear this board's active config and fixed authorization and record resistance-only; cancelling afterwards never restores old values."""
        t = self.target(key)
        conn = self._conns.get(key)
        if t is None or conn is None:
            return ApplyOutcome(ok=False, code="board_missing", message=_t("sensor.profile.compat.board_disconnected"), board_key=key)
        ready, why, stopped, finalized = self._ensure_ready(t, conn)
        if not ready:
            return ApplyOutcome(ok=False, code="not_ready", message=why, board_key=key)
        ok, msg = self.host.clear_active_config(key, reason=reason)
        if not ok:
            return ApplyOutcome(ok=False, code="clear_failed", message=str(msg or _t("sensor.profile.action.apply_failed")), board_key=key)
        self.lib.clear_binding(conn.scope)
        self.lib.record_profile_resistance_only(conn.scope, board_model=t.model, board_uid=t.uid,
                                                board_label=t.label, simulated=t.simulated,
                                                persistent=t.persistent(), revoke_fixed=True)
        self._clear_active(conn, mode="resistance_only")
        conn.confirmed = True
        conn.fixed_enabled = False
        conn.swap_declared = True
        conn.change_ready = True
        conn.fallback_reason = ""
        conn.fallback_text = ""
        ev = self._event_common(key, t)
        ev["type"] = "swap_declared"
        self._emit(ev)
        self._status_emit(key, t)
        return ApplyOutcome(ok=True, applied=True, code="swap_declared", board_key=key,
                            stopped=stopped, finalized=finalized)

    def apply_combo(self, key: str, device_id, combo_id: str, *, set_fixed: bool = False,
                    allow_review: bool = False, source: str = "change") -> ApplyOutcome:
        "ZH: 应用一套已保存组合（先完整校验再原子切换）；目标板若在采集/录制先停止并按 07 收尾；用户更换撤销旧固定授权。 EN: Apply a saved combination (validate whole candidate then atomic swap); stop/finalize the target board per 07 when capturing/recording; a user change revokes the old fixed authorization."""
        t = self.target(key)
        conn = self._conns.get(key)
        if t is None or conn is None:
            return ApplyOutcome(ok=False, code="board_missing", message=_t("sensor.profile.compat.board_disconnected"), board_key=key)
        if set_fixed and not (t.trusted and t.persistent()):
            return ApplyOutcome(ok=False, code="fixed_unavailable", message=_t("sensor.profile.fixed.unknown_identity"), board_key=key)
        dev = self.lib.get_device(device_id)
        combo = dev.combo(combo_id) if dev is not None else None
        if dev is None or combo is None:
            return ApplyOutcome(ok=False, code="profile_missing", message=_t("sensor.profile.compat.profile_missing"), board_key=key)
        cand = build_candidate(dev, combo, t, allow_review=allow_review)
        if not cand.ok or cand.snapshot is None:
            out = ApplyOutcome(ok=False, code=cand.code or "invalid", message=cand.message,
                               requires_review=cand.requires_review, issues=copy.deepcopy(cand.issues),
                               candidate=cand, board_key=key)
            if cand.requires_review:
                out.message = _t("sensor.profile.compat.review_required")
            return out
        if set_fixed and any(i.get("severity") == "review" for i in cand.issues):
            return ApplyOutcome(ok=False, code="fixed_review_required",
                                message=_t("sensor.profile.fixed.review_not_allowed"), board_key=key)
        ready, why, stopped, finalized = self._ensure_ready(t, conn)
        if not ready:
            return ApplyOutcome(ok=False, code="not_ready", message=why, board_key=key)
        ok, msg = self.host.apply_profile_candidate(key, cand.snapshot)
        if not ok:
            return ApplyOutcome(ok=False, code="apply_failed", message=str(msg or _t("sensor.profile.action.apply_failed")),
                                candidate=cand, board_key=key, stopped=stopped, finalized=finalized)
        fixed_ok = False
        try:
            self.lib.record_profile_usage(conn.scope, dev.device_id, combo["combo_id"],
                                          board_model=t.model, board_uid=t.uid, board_label=t.label,
                                          simulated=t.simulated, persistent=t.persistent())
            if set_fixed:
                fp = fixed_fingerprint(dev, combo, t)
                self.lib.set_fixed(conn.scope, dev.device_id, combo["combo_id"], fp,
                                   device_digest=SL.device_content_digest(dev),
                                   combo_digest=combo_digest(dev, combo),
                                   board_model=t.model, board_uid=t.uid, board_label=t.label,
                                   simulated=t.simulated)
                fixed_ok = True
            elif self.lib.get_fixed(conn.scope):
                self.lib.revoke_fixed(conn.scope)
        except Exception as exc:
            # Configuration is applied and valid; local state failure is reported honestly.
            self._set_active_from_snapshot(conn, cand.snapshot, auto=False)
            conn.fixed_enabled = False
            conn.prompt = None
            conn.change_ready = False
            conn.swap_declared = False
            ev = self._event_common(key, t)
            ev.update({"type": "applied", "source": source, "snapshot": copy.deepcopy(cand.snapshot),
                       "fixed": False, "state_warning": str(exc)})
            self._emit(ev)
            self._status_emit(key, t)
            return ApplyOutcome(ok=True, applied=True, candidate=cand, snapshot=cand.snapshot,
                                fixed_enabled=False, board_key=key, stopped=stopped, finalized=finalized,
                                code="state_warning", message=str(exc))
        self._set_active_from_snapshot(conn, cand.snapshot, auto=fixed_ok)
        conn.fixed_enabled = fixed_ok
        conn.change_ready = False
        conn.swap_declared = False
        conn.fallback_reason = ""
        conn.fallback_text = ""
        conn.tare_ohm = None
        ev = self._event_common(key, t)
        ev.update({"type": "applied", "source": source, "snapshot": copy.deepcopy(cand.snapshot),
                   "fixed": fixed_ok})
        self._emit(ev)
        self._status_emit(key, t)
        return ApplyOutcome(ok=True, applied=True, candidate=cand, snapshot=cand.snapshot,
                            fixed_enabled=fixed_ok, board_key=key, stopped=stopped, finalized=finalized)

    def set_fixed(self, key: str, enabled: bool, *, warning_ack: bool = False) -> ApplyOutcome:
        "ZH: 勾选/取消“此板固定使用这套传感器，重连自动沿用”（默认关闭；无可靠 UID 拒绝）。 EN: Enable/disable “this board is fixed to this sensor; auto-restore on reconnect” (default off; refused without reliable UID)."""
        t = self.target(key)
        conn = self._conns.get(key)
        if t is None or conn is None:
            return ApplyOutcome(ok=False, code="board_missing", message=_t("sensor.profile.compat.board_disconnected"), board_key=key)
        if not enabled:
            had = self.lib.revoke_fixed(conn.scope)
            conn.fixed_enabled = False
            if conn.active_mode == "combo":
                conn.auto = False
            ev = self._event_common(key, t)
            ev.update({"type": "fixed_disabled", "had": bool(had)})
            self._emit(ev)
            self._status_emit(key, t)
            return ApplyOutcome(ok=True, fixed_enabled=False, board_key=key)
        if not (t.trusted and t.persistent()):
            return ApplyOutcome(ok=False, code="fixed_unavailable", message=_t("sensor.profile.fixed.unknown_identity"), board_key=key)
        if conn.active_mode != "combo" or not conn.active_device_id or conn.active_combo_id == "":
            return ApplyOutcome(ok=False, code="no_active_combo", message=_t("sensor.profile.fixed.requires_active"), board_key=key)
        dev = self.lib.get_device(conn.active_device_id)
        combo = dev.combo(conn.active_combo_id) if dev is not None else None
        if dev is None or combo is None:
            return ApplyOutcome(ok=False, code="profile_missing", message=_t("sensor.profile.compat.profile_missing"), board_key=key)
        cand = build_candidate(dev, combo, t, allow_review=False)
        if not cand.ok:
            return ApplyOutcome(ok=False, code=cand.code or "review_required", message=cand.message, board_key=key)
        fp = fixed_fingerprint(dev, combo, t)
        try:
            self.lib.set_fixed(conn.scope, dev.device_id, combo["combo_id"], fp,
                               device_digest=SL.device_content_digest(dev),
                               combo_digest=combo_digest(dev, combo),
                               board_model=t.model, board_uid=t.uid, board_label=t.label,
                               simulated=t.simulated)
        except Exception as exc:
            return ApplyOutcome(ok=False, code="fixed_failed", message=str(exc), board_key=key)
        conn.fixed_enabled = True
        conn.auto = True
        ev = self._event_common(key, t)
        ev.update({"type": "fixed_enabled", "warning_ack": bool(warning_ack),
                   "warn": _t("ui.profile.fixed.warning")})
        self._emit(ev)
        self._status_emit(key, t)
        return ApplyOutcome(ok=True, fixed_enabled=True, board_key=key)

    def unbind(self, key: str, *, confirm: bool = True) -> ApplyOutcome:
        "ZH: 解除本板绑定：停止/收尾后清空活动配置并撤销旧固定关联；不删除库。 EN: Unbind this board: after stop/finalize clear active config and revoke old fixed authorization; library stays intact."""
        t = self.target(key)
        conn = self._conns.get(key)
        if t is None or conn is None:
            return ApplyOutcome(ok=False, code="board_missing", message=_t("sensor.profile.compat.board_disconnected"), board_key=key)
        ready, why, stopped, finalized = self._ensure_ready(t, conn)
        if not ready:
            return ApplyOutcome(ok=False, code="not_ready", message=why, board_key=key)
        ok, msg = self.host.clear_active_config(key, reason="unbind")
        if not ok:
            return ApplyOutcome(ok=False, code="clear_failed", message=str(msg or _t("sensor.profile.action.apply_failed")), board_key=key)
        self.lib.clear_binding(conn.scope)
        self._clear_active(conn, mode="unbound")
        conn.confirmed = True
        conn.fixed_enabled = False
        conn.change_ready = False
        conn.swap_declared = False
        conn.fallback_reason = ""
        conn.fallback_text = ""
        ev = self._event_common(key, t)
        ev["type"] = "unbound"
        self._emit(ev)
        self._status_emit(key, t)
        return ApplyOutcome(ok=True, applied=True, code="unbound", board_key=key, stopped=stopped, finalized=finalized)

    # -- new / saved profiles -------------------------------------------------
    def _wiring_ref_from_current(self, raw) -> dict | None:
        if raw is None:
            return None
        if isinstance(raw, Mapping):
            if "snapshot" in raw or "geometry" in raw or "preset_id" in raw or "source" in raw:
                base = copy.deepcopy(dict(raw))
                base.setdefault("source", "manual")
                base.setdefault("name", _t("sensor.profile.wiring.current_name"))
                return SL._clean_wiring_ref(base)
            # a raw mapping snapshot from 10/10B
            geom = _geom_from_snapshot(raw)
            return build_wiring_ref(raw, name=_t("sensor.profile.wiring.current_name"),
                                    source="manual", geometry=geom, confirmed=True)
        return None

    def _compat_for(self, t: BoardContext, dev_rows, dev_cols, wiring: Mapping, path: Mapping,
                    revision=None) -> dict:
        geom = _geom_from_snapshot(wiring.get("snapshot")) or {}
        geom.update(_geom_from_snapshot(wiring.get("geometry")))
        compat = {
            "board_models": [t.model] if t.model else [],
            "board_rows": _int_or_none(t.rows), "board_cols": _int_or_none(t.cols),
            "sensor_rows": _int_or_none(dev_rows), "sensor_cols": _int_or_none(dev_cols),
            "direction": t.direction or "",
            "wiring_preset_id": wiring.get("preset_id") or "",
            "wiring_preset_version": wiring.get("preset_version"),
            "coordinate_system": wiring.get("coordinate_system") or "sensor",
        }
        if t.mapping_id:
            compat["mapping_id"] = t.mapping_id
        if t.mapping_version not in (None, ""):
            compat["mapping_version"] = t.mapping_version
        if geom.get("mapping_id"):
            compat.setdefault("mapping_id", geom.get("mapping_id"))
        if geom.get("mapping_version") not in (None, ""):
            compat.setdefault("mapping_version", geom.get("mapping_version"))
        compat["path_fingerprint"] = path_fingerprint(path)
        if revision is not None:
            if revision.compat:
                compat["curve_compat"] = copy.deepcopy(revision.compat)
        return compat

    def save_current_wiring(self, key: str, *, device_id: str | None = None, name: str = "",
                            new_name: str = "", rows=None, cols=None, apply: bool = True,
                            revision_id: str | None = None, path=None,
                            allow_review: bool = False, source: str = "manual") -> ApplyOutcome:
        "ZH: 存入当前样片（追加组合）或新建样片（无曲线）；仅使用宿主提供的当前接线，不重复录入。 EN: Store current wiring into the current sample (append combo) or a new sample (no curve); uses the host's current wiring, no re-entry."""
        t = self.target(key)
        conn = self._conns.get(key)
        if t is None or conn is None:
            return ApplyOutcome(ok=False, code="board_missing", message=_t("sensor.profile.compat.board_disconnected"), board_key=key)
        raw = self.host.current_wiring(key)
        wiring = self._wiring_ref_from_current(raw)
        if wiring is None:
            return ApplyOutcome(ok=False, code="no_current_wiring", message=_t("sensor.profile.action.no_current_wiring"), board_key=key)
        geom = _geom_from_snapshot(wiring.get("snapshot")) or {}
        geom.update(_geom_from_snapshot(wiring.get("geometry")))
        sensor_rows = _int_or_none(geom.get("sensor_rows")) or _int_or_none(rows) or _int_or_none(t.rows)
        sensor_cols = _int_or_none(geom.get("sensor_cols")) or _int_or_none(cols) or _int_or_none(t.cols)
        if not sensor_rows or not sensor_cols:
            return ApplyOutcome(ok=False, code="sensor_size_unknown", message=_t("sensor.profile.action.sensor_size_unknown"), board_key=key)
        ready, why, stopped, finalized = self._ensure_ready(t, conn)
        if not ready:
            return ApplyOutcome(ok=False, code="not_ready", message=why, board_key=key)
        path_doc = SL._clean_path(path) if path is not None else (copy.deepcopy(t.active_path) if t.active_path else build_path_params())
        saved_profile = None
        if device_id:
            dev = self.lib.get_device(device_id)
            if dev is None:
                return ApplyOutcome(ok=False, code="profile_missing", message=_t("sensor.profile.compat.profile_missing"), board_key=key)
            rid = revision_id if revision_id is not None else (conn.active_revision_id if conn.active_device_id == dev.device_id else "")
            rev = dev.revision(rid) if rid else None
            compat = self._compat_for(t, sensor_rows, sensor_cols, wiring, path_doc, rev)
            try:
                dev2, combo = self.lib.add_combo(
                    dev.device_id, name=name or _t("sensor.profile.combo.current_wiring_name"),
                    revision_id=rid or "", wiring=wiring, geometry=geom or None,
                    path=path_doc, compatibility=compat, adapter=wiring.get("adapter") or "",
                    note=_t("sensor.profile.combo.saved_from_current"))
            except Exception as exc:
                return ApplyOutcome(ok=False, code="save_failed", message=str(exc), board_key=key)
            saved_profile, saved_combo = dev2, combo
        else:
            if not (new_name or name):
                return ApplyOutcome(ok=False, code="name_required", message=_t("sensor.profile.action.name_required"), board_key=key)
            try:
                dev2 = self.lib.create_profile(new_name or name, rows=sensor_rows, cols=sensor_cols)
                compat = self._compat_for(t, sensor_rows, sensor_cols, wiring, path_doc)
                dev2, combo = self.lib.add_combo(
                    dev2.device_id, name=_t("sensor.profile.combo.current_wiring_name"),
                    revision_id="", wiring=wiring, geometry=geom or None, path=path_doc,
                    compatibility=compat, adapter=wiring.get("adapter") or "",
                    note=_t("sensor.profile.combo.saved_from_current"))
            except Exception as exc:
                return ApplyOutcome(ok=False, code="save_failed", message=str(exc), board_key=key)
            saved_profile, saved_combo = dev2, combo
        if not apply:
            return ApplyOutcome(ok=True, code="saved", saved_profile=saved_profile, saved_combo=saved_combo, board_key=key)
        # Apply the newly saved combo atomically; fixed authorization must be re-opted-in because profile content changed.
        dev_fresh = self.lib.get_device(saved_profile.device_id)
        combo_fresh = dev_fresh.combo(saved_combo["combo_id"]) if dev_fresh is not None else None
        if dev_fresh is None or combo_fresh is None:
            return ApplyOutcome(ok=False, code="profile_missing", message=_t("sensor.profile.compat.profile_missing"),
                                saved_profile=saved_profile, saved_combo=saved_combo, board_key=key)
        cand = build_candidate(dev_fresh, combo_fresh, t, allow_review=allow_review)
        if not cand.ok or cand.snapshot is None:
            out = ApplyOutcome(ok=False, code=cand.code or "invalid", message=cand.message,
                               requires_review=cand.requires_review, issues=copy.deepcopy(cand.issues),
                               saved_profile=saved_profile, saved_combo=saved_combo, board_key=key)
            if cand.requires_review:
                out.message = _t("sensor.profile.compat.review_required")
            return out
        ok, msg = self.host.apply_profile_candidate(key, cand.snapshot)
        if not ok:
            return ApplyOutcome(ok=False, code="apply_failed", message=str(msg or _t("sensor.profile.action.saved_not_applied")),
                                saved_profile=saved_profile, saved_combo=saved_combo, candidate=cand, board_key=key)
        self.lib.record_profile_usage(conn.scope, dev_fresh.device_id, combo_fresh["combo_id"],
                                      board_model=t.model, board_uid=t.uid, board_label=t.label,
                                      simulated=t.simulated, persistent=t.persistent())
        if self.lib.get_fixed(conn.scope):
            self.lib.revoke_fixed(conn.scope)
        conn.fixed_enabled = False
        self._set_active_from_snapshot(conn, cand.snapshot, auto=False)
        conn.change_ready = False
        conn.swap_declared = False
        conn.fallback_reason = ""
        conn.fallback_text = ""
        ev = self._event_common(key, t)
        ev.update({"type": "applied", "source": "save_current_wiring", "snapshot": copy.deepcopy(cand.snapshot), "fixed": False})
        self._emit(ev)
        self._status_emit(key, t)
        return ApplyOutcome(ok=True, applied=True, candidate=cand, snapshot=cand.snapshot,
                            saved_profile=saved_profile, saved_combo=saved_combo, board_key=key,
                            stopped=stopped, finalized=finalized)

    def new_profile_and_apply(self, key: str, *, name: str, rows=None, cols=None, short_code: str = "",
                              model: str = "", vendor: str = "", batch: str = "", serial: str = "",
                              tags=None, notes: str = "", adapter: str = "", wiring=None,
                              wiring_source: str = "default", revision=None, curve=None,
                              method: str = "pchip", resistance_basis: str = SL.BASIS_LEGACY,
                              basis_note: str = "", compat=None, linked_model=None, path=None,
                              compensation=None, compatibility=None, zero_load=None,
                              line_resistances=None, set_fixed: bool = False,
                              allow_review: bool = False, source: str = "new") -> ApplyOutcome:
        """ZH: 新建样片并保存+应用到本板（一次确认）：名称+尺寸；允许仅电阻；四条接线路线由 wiring 传入；可选曲线/R0/线阻；最终“保存并应用到本板”。 EN: Create a profile and save + apply to this board (one confirmation): name+size, resistance-only allowed, wiring from any of the four routes, optional curve/R0/line R; final “Save and apply to this board”."""
        t = self.target(key)
        conn = self._conns.get(key)
        if t is None or conn is None:
            return ApplyOutcome(ok=False, code="board_missing", message=_t("sensor.profile.compat.board_disconnected"), board_key=key)
        if set_fixed and not (t.trusted and t.persistent()):
            return ApplyOutcome(ok=False, code="fixed_unavailable", message=_t("sensor.profile.fixed.unknown_identity"), board_key=key)
        sensor_rows = _int_or_none(rows) or _int_or_none(t.rows)
        sensor_cols = _int_or_none(cols) or _int_or_none(t.cols)
        if not sensor_rows or not sensor_cols:
            return ApplyOutcome(ok=False, code="sensor_size_required", message=_t("sensor.profile.action.sensor_size_required"), board_key=key)
        wiring_ref = wiring if isinstance(wiring, Mapping) else None
        if wiring_ref is not None:
            # accept either a full ref or a raw snapshot
            if not ("snapshot" in wiring_ref or "geometry" in wiring_ref or "preset_id" in wiring_ref or "source" in wiring_ref):
                geom0 = _geom_from_snapshot(wiring_ref)
                wiring_ref = build_wiring_ref(wiring_ref, name=_t("sensor.profile.wiring.%s_name" % (wiring_source or "manual")),
                                              source=wiring_source or "manual", geometry=geom0, confirmed=(wiring_source != "swipe"))
            else:
                base = copy.deepcopy(dict(wiring_ref))
                base.setdefault("source", wiring_source or "manual")
                wiring_ref = SL._clean_wiring_ref(base)
        else:
            wiring_ref = default_wiring_ref(source=("default" if wiring_source == "default" else wiring_source))
        if wiring_ref.get("source") == "swipe" and not wiring_ref.get("confirmed", False):
            return ApplyOutcome(ok=False, code="candidate_unconfirmed",
                                message=_t("sensor.profile.action.swipe_unconfirmed"), board_key=key)
        geom = _geom_from_snapshot(wiring_ref.get("snapshot")) or {}
        geom.update(_geom_from_snapshot(wiring_ref.get("geometry")))
        if not geom and (sensor_rows != _int_or_none(t.rows) or sensor_cols != _int_or_none(t.cols)):
            return ApplyOutcome(ok=False, code="wiring_required",
                                message=_t("sensor.profile.compat.mapping_required", _0=sensor_rows, _1=sensor_cols,
                                           _2=t.rows, _3=t.cols), board_key=key)
        try:
            path_doc = SL._clean_path(path) if path is not None else build_path_params()
            comp_doc = SL._clean_compensation(compensation, path=path_doc, basis=resistance_basis) if compensation is not None else None
            if comp_doc is not None and compensation is not None and path is None:
                # validate against the actual path doc when compensation supplied
                comp_doc = SL._clean_compensation(compensation, path=path_doc, basis=resistance_basis)
        except Exception as exc:
            return ApplyOutcome(ok=False, code="invalid_params", message=str(exc), board_key=key)
        rev_index = None
        if revision is not None:
            rev_index = self.lib._coerce_revision(revision)
            if resistance_basis and resistance_basis != SL.BASIS_LEGACY and rev_index.resistance_basis == SL.BASIS_LEGACY:
                rev_index.resistance_basis = SL._clean_basis(resistance_basis)
        ready, why, stopped, finalized = self._ensure_ready(t, conn)
        if not ready:
            return ApplyOutcome(ok=False, code="not_ready", message=why, board_key=key)
        try:
            if curve is not None:
                dev = self.lib.create_profile(name, rows=sensor_rows, cols=sensor_cols, short_code=short_code,
                                              model=model, vendor=vendor, batch=batch, serial=serial,
                                              tags=tags, notes=notes, adapter=adapter, curve=curve,
                                              method=method, resistance_basis=resistance_basis,
                                              basis_note=basis_note, compat=compat, linked_model=linked_model,
                                              zero_load=zero_load, line_resistances=line_resistances)
            else:
                dev = self.lib.create_profile(name, rows=sensor_rows, cols=sensor_cols, short_code=short_code,
                                              model=model, vendor=vendor, batch=batch, serial=serial,
                                              tags=tags, notes=notes, adapter=adapter, revision=rev_index,
                                              resistance_basis=resistance_basis, basis_note=basis_note,
                                              compat=compat, linked_model=linked_model,
                                              zero_load=zero_load, line_resistances=line_resistances)
        except Exception as exc:
            return ApplyOutcome(ok=False, code="save_failed", message=str(exc), board_key=key)
        rid = dev.default_revision_id if dev.revisions else ""
        rev_obj = dev.revision(rid) if rid else None
        compat_doc = compatibility if compatibility is not None else self._compat_for(t, sensor_rows, sensor_cols, wiring_ref, path_doc, rev_obj)
        try:
            dev2, combo = self.lib.add_combo(
                dev.device_id, name=_t("sensor.profile.combo.first_name"), revision_id=rid,
                wiring=wiring_ref, geometry=geom or None, path=path_doc, compensation=comp_doc,
                compatibility=compat_doc, adapter=wiring_ref.get("adapter") or adapter,
                note=_t("sensor.profile.combo.created_with_profile"))
        except Exception as exc:
            return ApplyOutcome(ok=False, code="save_failed", message=_t("sensor.profile.action.saved_not_applied") + " " + str(exc),
                                saved_profile=dev, board_key=key)
        cand = build_candidate(dev2, combo, t, allow_review=allow_review)
        if not cand.ok or cand.snapshot is None:
            out = ApplyOutcome(ok=False, code=cand.code or "invalid", message=cand.message,
                               requires_review=cand.requires_review, issues=copy.deepcopy(cand.issues),
                               saved_profile=dev2, saved_combo=combo, candidate=cand, board_key=key)
            if cand.requires_review:
                out.message = _t("sensor.profile.compat.review_required")
            return out
        if set_fixed and any(i.get("severity") == "review" for i in cand.issues):
            return ApplyOutcome(ok=False, code="fixed_review_required", message=_t("sensor.profile.fixed.review_not_allowed"),
                                saved_profile=dev2, saved_combo=combo, board_key=key)
        ok, msg = self.host.apply_profile_candidate(key, cand.snapshot)
        if not ok:
            return ApplyOutcome(ok=False, code="apply_failed",
                                message=_t("sensor.profile.action.saved_not_applied") + " " + str(msg or ""),
                                saved_profile=dev2, saved_combo=combo, candidate=cand, board_key=key,
                                stopped=stopped, finalized=finalized)
        fixed_ok = False
        self.lib.record_profile_usage(conn.scope, dev2.device_id, combo["combo_id"],
                                      board_model=t.model, board_uid=t.uid, board_label=t.label,
                                      simulated=t.simulated, persistent=t.persistent())
        if set_fixed:
            fp = fixed_fingerprint(dev2, combo, t)
            self.lib.set_fixed(conn.scope, dev2.device_id, combo["combo_id"], fp,
                               device_digest=SL.device_content_digest(dev2),
                               combo_digest=combo_digest(dev2, combo),
                               board_model=t.model, board_uid=t.uid, board_label=t.label,
                               simulated=t.simulated)
            fixed_ok = True
        else:
            if self.lib.get_fixed(conn.scope):
                self.lib.revoke_fixed(conn.scope)
        self._set_active_from_snapshot(conn, cand.snapshot, auto=fixed_ok)
        conn.fixed_enabled = fixed_ok
        conn.change_ready = False
        conn.swap_declared = False
        conn.fallback_reason = ""
        conn.fallback_text = ""
        ev = self._event_common(key, t)
        ev.update({"type": "applied", "source": source, "snapshot": copy.deepcopy(cand.snapshot), "fixed": fixed_ok})
        self._emit(ev)
        self._status_emit(key, t)
        return ApplyOutcome(ok=True, applied=True, candidate=cand, snapshot=cand.snapshot,
                            fixed_enabled=fixed_ok, saved_profile=dev2, saved_combo=combo,
                            board_key=key, stopped=stopped, finalized=finalized)

    # -- line resistance / zero-load baseline / temporary tare (12 rework) | ZH: 12 复修：线阻、无载基线、临时调零
    def _baseline_context(self, key: str):
        "ZH: 线阻/R0/tare 编辑前的统一校验：仅目标板、未录制/未启停、已应用样片。 EN: Shared pre-check for line R/R0/tare edits: target board only, not recording/starting/stopping, with an applied sample."""
        t = self.target(key)
        conn = self._conns.get(key)
        if t is None or conn is None or not t.connected_effective():
            return None, None, None, ApplyOutcome(ok=False, code="board_missing", message=_t("sensor.profile.compat.board_disconnected"), board_key=key)
        if t.recording:
            return t, conn, None, ApplyOutcome(ok=False, code="recording_locked", message=_t("sensor.profile.baseline.recording_locked"), board_key=key)
        if t.state in ("starting", "stopping", "stop_unconfirmed"):
            return t, conn, None, ApplyOutcome(ok=False, code="board_busy", message=_t("sensor.profile.baseline.board_busy"), board_key=key)
        if t.locked_reason:
            return t, conn, None, ApplyOutcome(ok=False, code="board_locked", message=str(t.locked_reason), board_key=key)
        did = conn.active_device_id
        if not did and isinstance(conn.active_snapshot, Mapping):
            did = str((conn.active_snapshot.get("profile") or {}).get("device_id") or "")
        if conn.active_mode == "resistance_only" or not did:
            return t, conn, None, ApplyOutcome(ok=False, code="no_active_profile", message=_t("sensor.profile.baseline.no_active_profile"), board_key=key)
        dev = self.lib.get_device(did)
        if dev is None:
            return t, conn, None, ApplyOutcome(ok=False, code="profile_missing", message=_t("sensor.profile.compat.profile_missing"), board_key=key)
        if conn.active_snapshot is None:
            snap = self.frozen_snapshot_for(key, refresh_from_host=True)
            if not snap:
                return t, conn, None, ApplyOutcome(ok=False, code="no_active_snapshot", message=_t("sensor.profile.baseline.no_active_snapshot"), board_key=key)
            conn.active_snapshot = copy.deepcopy(snap)
            if not conn.active_device_id:
                conn.active_device_id = did
        return t, conn, dev, None

    def _host_set_tare(self, key: str, tare) -> tuple[bool, str]:
        doc = tare if isinstance(tare, Mapping) else tare_inactive()
        try:
            ok, msg = self.host.set_temporary_tare(key, doc, reason="temporary_tare")
        except AttributeError:
            offset = doc.get("pressure_offset_kpa") if doc.get("active") else None
            try:
                ok, msg = self.host.apply_temporary_tare(key, offset, reason="temporary_tare")
            except Exception as exc:
                return False, str(exc)
        except Exception as exc:
            return False, str(exc)
        return bool(ok), str(msg or "")

    def _metadata_snapshot(self, key: str, t: BoardContext, conn: _Conn, dev: SL.Device, *,
                           zero_load=_META_UNSET, line_resistances=_META_UNSET, tare=_META_UNSET) -> dict:
        old = conn.active_snapshot
        if conn.active_mode == "legacy_combo" or not conn.active_combo_id:
            binding = self.lib.last_used(conn.scope)
            cand = legacy_candidate(self.lib, binding, t, allow_review=True)
            base = cand.snapshot if (cand.ok and cand.snapshot) else None
            if base is None or str((base.get("profile") or {}).get("device_id") or "") != dev.device_id:
                base = copy.deepcopy(old) if isinstance(old, Mapping) else None
                if base is not None:
                    base["legacy"] = True
            if base is None:
                raise ValueError(_t("sensor.profile.baseline.no_active_snapshot"))
        else:
            if not isinstance(old, Mapping):
                raise ValueError(_t("sensor.profile.baseline.no_active_snapshot"))
            base = copy.deepcopy(old)
        if tare is _META_UNSET:
            old_tare = (old or {}).get("tare")
            tare = old_tare if isinstance(old_tare, Mapping) else tare_inactive()
        snap = refresh_snapshot_metadata(base, device=dev, zero_load=zero_load,
                                         line_resistances=line_resistances, tare=tare)
        ok, errs = validate_frozen_snapshot(snap)
        if not ok:
            raise ValueError("invalid_snapshot:" + ",".join(str(e) for e in errs))
        return snap

    def _refresh_fixed_after_edit(self, conn: _Conn, t: BoardContext, dev: SL.Device) -> None:
        "ZH: 线阻/R0 编辑改变完整档案版本；若本板已有固定授权，刷新其完整指纹（仍同板同样片），失败则撤销以免陈旧授权。 EN: Line R/R0 edits change the full profile version; if this board has a fixed authorization refresh its full fingerprint (same board/sample); on failure revoke it to avoid stale authorization."""
        if self.lib.get_fixed(conn.scope) is None:
            conn.fixed_enabled = False
            return
        combo = dev.combo(conn.active_combo_id) if conn.active_combo_id else None
        if combo is None or conn.active_mode != "combo":
            try:
                self.lib.revoke_fixed(conn.scope)
            except Exception:
                pass
            conn.fixed_enabled = False
            return
        try:
            fp = fixed_fingerprint(dev, combo, t)
            self.lib.set_fixed(conn.scope, dev.device_id, combo["combo_id"], fp,
                               device_digest=SL.device_content_digest(dev),
                               combo_digest=combo_digest(dev, combo),
                               board_model=t.model, board_uid=t.uid, board_label=t.label,
                               simulated=t.simulated)
            conn.fixed_enabled = True
        except Exception:
            try:
                self.lib.revoke_fixed(conn.scope)
            except Exception:
                pass
            conn.fixed_enabled = False

    def _commit_metadata_snapshot(self, key: str, t: BoardContext, conn: _Conn, new_snapshot: dict, *,
                                  rollback_cb=None, event_type: str = "", event_fields: Mapping | None = None,
                                  dev_for_fixed: SL.Device | None = None, old_snapshot: dict | None = None) -> ApplyOutcome:
        "ZH: 原子提交档案元数据更新：先 host.apply_profile_candidate（失败回滚库），再写 tare；失败则恢复旧快照/旧 tare/库。 EN: Atomically commit metadata updates: host.apply_profile_candidate first (library rollback on failure), then tare; on failure restore old snapshot/tare/library."""
        old = copy.deepcopy(old_snapshot) if old_snapshot is not None else copy.deepcopy(conn.active_snapshot or {})
        if not old:
            old = copy.deepcopy(new_snapshot)
        def _rollback_lib():
            if rollback_cb is not None:
                try:
                    rollback_cb()
                except Exception:
                    pass
        ok, msg = self.host.apply_profile_candidate(key, new_snapshot)
        if not ok:
            _rollback_lib()
            return ApplyOutcome(ok=False, code="apply_failed", message=str(msg or _t("sensor.profile.baseline.apply_failed")), board_key=key)
        tare = new_snapshot.get("tare") or tare_inactive()
        tok, tmsg = self._host_set_tare(key, tare)
        if not tok:
            try:
                self.host.apply_profile_candidate(key, old)
                old_tare = old.get("tare") or tare_inactive()
                self._host_set_tare(key, old_tare)
            except Exception:
                pass
            _rollback_lib()
            return ApplyOutcome(ok=False, code="tare_failed", message=str(tmsg or _t("sensor.profile.baseline.apply_failed")), board_key=key)
        was_fixed = bool(conn.fixed_enabled)
        legacy = bool(new_snapshot.get("legacy")) or conn.active_mode == "legacy_combo"
        self._set_active_from_snapshot(conn, new_snapshot, auto=False, legacy=legacy)
        conn.fixed_enabled = was_fixed
        if dev_for_fixed is not None:
            self._refresh_fixed_after_edit(conn, t, dev_for_fixed)
        conn.auto = bool(conn.fixed_enabled) and conn.active_mode == "combo"
        conn.tare = copy.deepcopy(tare if isinstance(tare, Mapping) else tare_inactive())
        conn.tare_ohm = (new_snapshot.get("derived") or {}).get("tare_ohm")
        ev = self._event_common(key, t)
        ev.update({"type": event_type or "metadata_updated", "snapshot": copy.deepcopy(new_snapshot)})
        if event_fields:
            ev.update(copy.deepcopy(dict(event_fields)))
        self._emit(ev)
        self._status_emit(key, t)
        return ApplyOutcome(ok=True, applied=True, snapshot=new_snapshot, fixed_enabled=conn.fixed_enabled, board_key=key)

    def update_line_resistances(self, key: str, *, rows=None, cols=None, method: str = "", terminals: str = "",
                                source: str = "", note: str = "", measured_utc: str = "",
                                clear: bool = False, etag: str | None = None) -> ApplyOutcome:
        """ZH: 逐行/逐列编辑并保存传感器内部线阻（端到端 Ω，可含逐线测法/引出端）。仅记录、未补偿：不参与压力计算、不扣 20Ω、不写设备；原子更新库、活动快照与宿主。 EN: Edit/save per-row/per-col internal line resistances (end-to-end Ω, optional per-line method/terminals). Record only, not compensated: never used in pressure, never subtract 20 Ω, no device writes; atomically updates library, active snapshot and host."""
        t, conn, dev, err = self._baseline_context(key)
        if err is not None:
            return err
        old_doc = copy.deepcopy(dev.line_resistances or {})
        if clear:
            doc = {}
        else:
            def _has_entries(value) -> bool:
                return (isinstance(value, Mapping) and len(value) > 0) or (isinstance(value, (list, tuple)) and len(value) > 0)
            if not _has_entries(rows) and not _has_entries(cols):
                return ApplyOutcome(ok=False, code="line_data_required", message=_t("sensor.profile.baseline.line_data_required"), board_key=key)
            try:
                doc = make_line_resistances(rows=rows, cols=cols, method=method, terminals=terminals,
                                            source=source, note=note, measured_utc=measured_utc)
                if doc:
                    doc = SL._clean_line_resistances(doc, rows=dev.array_rows, cols=dev.array_cols)
                if doc and not measured_utc:
                    doc["measured_utc"] = _now()
            except Exception as exc:
                return ApplyOutcome(ok=False, code="invalid_line_resistance", message=str(exc), board_key=key)
            if not doc:
                return ApplyOutcome(ok=False, code="line_data_required", message=_t("sensor.profile.baseline.line_data_required"), board_key=key)
        try:
            dev2 = self.lib.set_line_resistances(dev.device_id, doc, etag=(etag or dev.etag))
        except Exception as exc:
            return ApplyOutcome(ok=False, code="save_failed", message=str(exc), board_key=key)
        def _rollback():
            try:
                self.lib.set_line_resistances(dev.device_id, old_doc if old_doc else {}, etag=dev2.etag)
            except Exception:
                pass
        try:
            new_snap = self._metadata_snapshot(key, t, conn, dev2)
        except Exception as exc:
            _rollback()
            return ApplyOutcome(ok=False, code="invalid_snapshot", message=str(exc), board_key=key)
        out = self._commit_metadata_snapshot(key, t, conn, new_snap, rollback_cb=_rollback,
                                             event_type="line_resistances_updated",
                                             event_fields={"line_resistances": copy.deepcopy(doc)},
                                             dev_for_fixed=dev2)
        return out

    def clear_line_resistances(self, key: str, *, etag: str | None = None) -> ApplyOutcome:
        "ZH: 清除已记录的线阻（回到未知）；仅记录语义，不影响压力。 EN: Clear recorded line resistances back to unknown; record-only semantics, pressure unaffected."""
        return self.update_line_resistances(key, clear=True, etag=etag)

    def capture_zero_load_sample(self, key: str) -> dict:
        "ZH: 只读预览当前帧原始电阻（供 R0 基线另存）：返回逐点基线条目、范围与无效/超量程计数；不改库/快照。 EN: Read-only preview of current raw resistances for saving an R0 baseline: per-point baseline entries, range and invalid/overrange counts; mutates nothing."""
        t, conn, dev, err = self._baseline_context(key)
        if err is not None:
            return {"ok": False, "code": err.code, "message": err.message}
        readings = self.host.current_resistances(key)
        if not isinstance(readings, Mapping):
            return {"ok": False, "code": "no_current_data", "message": _t("sensor.profile.baseline.no_current_data")}
        entries = []
        invalid = 0
        total = 0
        vals = []
        for pt, value in _iter_point_values(readings):
            total += 1
            ohm = _finite_or_none(value)
            if ohm is None or ohm <= 0:
                invalid += 1
                continue
            entries.append({"sensor_row": pt[0], "sensor_col": pt[1], "r_ohm": ohm})
            vals.append(ohm)
        if not entries:
            return {"ok": False, "code": "no_current_data", "message": _t("sensor.profile.baseline.no_current_data")}
        entries.sort(key=lambda e: (e["sensor_row"], e["sensor_col"]))
        return {"ok": True, "count": total, "valid_count": len(entries), "invalid_count": invalid,
                "baseline": entries, "range_ohm": [min(vals), max(vals)], "overrange": invalid > 0,
                "device_id": dev.device_id}

    def save_zero_load_baseline(self, key: str, *, range_ohm=None, baseline=None, conditions=None,
                                applicability: str = "", source: str = "", label: str = "", note: str = "",
                                overrange: bool = False, explicit_no_pressure: bool = False,
                                activate: bool = True, from_current_frame: bool = False,
                                etag: str | None = None) -> ApplyOutcome:
        """ZH: 另存 R0/无载基线新版本（追加，不覆盖旧版本）并启用；支持手动范围/逐点或显式确认无压力后从当前帧读取逐点基线。R0 仅用于相对变化/健康检查，绝不当串联寄生从原始帧相减；不改变压力换算。 EN: Save a new R0/zero-load baseline version (append, never overwrite) and activate it; supports manual range/per-point or explicit no-pressure capture from current frame. R0 is for relative change/health only, never subtracted as series parasitics; pressure conversion is unchanged."""
        if not explicit_no_pressure:
            return ApplyOutcome(ok=False, code="explicit_required", message=_t("sensor.profile.zero_load_explicit_required"), board_key=key)
        t, conn, dev, err = self._baseline_context(key)
        if err is not None:
            return err
        old_zl = copy.deepcopy(dev.zero_load or {})
        old_versions = list(old_zl.get("versions") or [])
        cap = None
        if from_current_frame:
            cap = self.capture_zero_load_sample(key)
            if not cap.get("ok"):
                return ApplyOutcome(ok=False, code=cap.get("code", "no_current_data"), message=cap.get("message", ""), board_key=key)
            baseline = cap.get("baseline")
            range_ohm = cap.get("range_ohm")
            overrange = bool(overrange or cap.get("overrange"))
            source = source or "explicit_current_frame_baseline"
            label = label or _t("sensor.profile.baseline.default_zero_load_capture_label")
            note = note or _t("sensor.profile.baseline.capture_note", _0=cap.get("valid_count", 0), _1=cap.get("invalid_count", 0))
        if range_ohm is None and not baseline:
            return ApplyOutcome(ok=False, code="baseline_data_required", message=_t("sensor.profile.baseline.baseline_data_required"), board_key=key)
        try:
            version = make_zero_load_version(range_ohm=range_ohm, baseline=baseline, conditions=conditions,
                                             applicability=applicability, source=source or "explicit_no_pressure_acquisition",
                                             label=label or _t("sensor.profile.baseline.default_zero_load_label", _0=len(old_versions) + 1),
                                             note=note, overrange=overrange, explicit=True)
        except Exception as exc:
            return ApplyOutcome(ok=False, code="invalid_baseline", message=str(exc), board_key=key)
        versions = old_versions + [version]
        active = version["version_id"] if activate else (old_zl.get("active_version_id") or version["version_id"])
        new_zl = {"active_version_id": active, "versions": versions}
        if old_zl.get("note"):
            new_zl["note"] = old_zl["note"]
        try:
            dev2 = self.lib.set_zero_load(dev.device_id, new_zl, etag=(etag or dev.etag))
        except Exception as exc:
            return ApplyOutcome(ok=False, code="save_failed", message=str(exc), board_key=key)
        def _rollback():
            try:
                self.lib.set_zero_load(dev.device_id, old_zl if old_zl else {}, etag=dev2.etag)
            except Exception:
                pass
        try:
            new_snap = self._metadata_snapshot(key, t, conn, dev2)
        except Exception as exc:
            _rollback()
            return ApplyOutcome(ok=False, code="invalid_snapshot", message=str(exc), board_key=key)
        out = self._commit_metadata_snapshot(key, t, conn, new_snap, rollback_cb=_rollback,
                                             event_type="zero_load_baseline_saved",
                                             event_fields={"version_id": version["version_id"], "zero_load": copy.deepcopy(new_zl)},
                                             dev_for_fixed=dev2)
        if out.ok:
            out.message = _t("sensor.profile.baseline.saved_zero_load", _0=version.get("label") or version["version_id"])
        return out

    def restore_zero_load_baseline(self, key: str, version_id: str, *, etag: str | None = None) -> ApplyOutcome:
        "ZH: 恢复/启用已保存的 R0 基线版本（不删除其它版本、不改压力换算）。 EN: Restore/activate a saved R0 baseline version (keeps other versions; pressure conversion unchanged)."""
        t, conn, dev, err = self._baseline_context(key)
        if err is not None:
            return err
        old_zl = copy.deepcopy(dev.zero_load or {})
        versions = list(old_zl.get("versions") or [])
        version = next((v for v in versions if isinstance(v, Mapping) and v.get("version_id") == version_id), None)
        if version is None:
            return ApplyOutcome(ok=False, code="version_missing", message=_t("sensor.profile.baseline.version_missing", _0=str(version_id)), board_key=key)
        new_zl = {"active_version_id": version_id, "versions": versions}
        if old_zl.get("note"):
            new_zl["note"] = old_zl["note"]
        try:
            dev2 = self.lib.set_zero_load(dev.device_id, new_zl, etag=(etag or dev.etag))
        except Exception as exc:
            return ApplyOutcome(ok=False, code="save_failed", message=str(exc), board_key=key)
        def _rollback():
            try:
                self.lib.set_zero_load(dev.device_id, old_zl if old_zl else {}, etag=dev2.etag)
            except Exception:
                pass
        try:
            new_snap = self._metadata_snapshot(key, t, conn, dev2)
        except Exception as exc:
            _rollback()
            return ApplyOutcome(ok=False, code="invalid_snapshot", message=str(exc), board_key=key)
        out = self._commit_metadata_snapshot(key, t, conn, new_snap, rollback_cb=_rollback,
                                             event_type="zero_load_baseline_restored",
                                             event_fields={"version_id": version_id, "zero_load": copy.deepcopy(new_zl)},
                                             dev_for_fixed=dev2)
        if out.ok:
            out.message = _t("sensor.profile.baseline.restored_zero_load", _0=version.get("label") or version_id)
        return out

    def remove_zero_load_baseline(self, key: str, version_id: str, *, etag: str | None = None) -> ApplyOutcome:
        "ZH: 撤销/删除一个已保存的 R0 基线版本；若删除当前启用版本则启用剩余最新版本，全部删除后回到未记录。 EN: Remove one saved R0 baseline version; if the active version is removed activate the latest remaining, and return to unrecorded when none remain."""
        t, conn, dev, err = self._baseline_context(key)
        if err is not None:
            return err
        old_zl = copy.deepcopy(dev.zero_load or {})
        versions = list(old_zl.get("versions") or [])
        if not any(isinstance(v, Mapping) and v.get("version_id") == version_id for v in versions):
            return ApplyOutcome(ok=False, code="version_missing", message=_t("sensor.profile.baseline.version_missing", _0=str(version_id)), board_key=key)
        remaining = [v for v in versions if isinstance(v, Mapping) and v.get("version_id") != version_id]
        if not remaining:
            new_zl = {}
        else:
            active = old_zl.get("active_version_id") or ""
            if active == version_id or active not in {v.get("version_id") for v in remaining}:
                active = remaining[-1].get("version_id")
            new_zl = {"active_version_id": active, "versions": remaining}
            if old_zl.get("note"):
                new_zl["note"] = old_zl["note"]
        try:
            dev2 = self.lib.set_zero_load(dev.device_id, new_zl, etag=(etag or dev.etag))
        except Exception as exc:
            return ApplyOutcome(ok=False, code="save_failed", message=str(exc), board_key=key)
        def _rollback():
            try:
                self.lib.set_zero_load(dev.device_id, old_zl if old_zl else {}, etag=dev2.etag)
            except Exception:
                pass
        try:
            new_snap = self._metadata_snapshot(key, t, conn, dev2)
        except Exception as exc:
            _rollback()
            return ApplyOutcome(ok=False, code="invalid_snapshot", message=str(exc), board_key=key)
        out = self._commit_metadata_snapshot(key, t, conn, new_snap, rollback_cb=_rollback,
                                             event_type="zero_load_baseline_removed",
                                             event_fields={"version_id": version_id, "zero_load": copy.deepcopy(new_zl)},
                                             dev_for_fixed=dev2)
        if out.ok:
            out.message = _t("sensor.profile.baseline.removed_zero_load")
        return out

    def preview_temporary_tare(self, key: str) -> dict:
        "ZH: 只读预览当前帧未调零的曲线压力（供临时调零捕获）：返回逐点偏移候选、最小/最大/中位与无效点数；不改库/快照/设备。 EN: Read-only preview of current un-tared curve pressures for tare capture: candidate per-point offsets, min/max/median and invalid count; mutates nothing."""
        t, conn, dev, err = self._baseline_context(key)
        if err is not None:
            return {"ok": False, "code": err.code, "message": err.message}
        if not isinstance(conn.active_snapshot, Mapping) or not conn.active_snapshot.get("curve"):
            return {"ok": False, "code": "no_curve_for_tare", "message": _t("sensor.profile.baseline.no_curve_for_tare")}
        pressures = self.host.current_pressures(key)
        if not isinstance(pressures, Mapping):
            return {"ok": False, "code": "host_capture_unavailable", "message": _t("sensor.profile.baseline.host_capture_unavailable")}
        points = {}
        base_ohm = {}
        invalid = 0
        for pt, value in _iter_point_values(pressures):
            p = None
            ohm = None
            if isinstance(value, Mapping):
                p = value.get("pressure_kpa", value.get("pressure"))
                ohm = value.get("resistance_ohm", value.get("ohm"))
            elif isinstance(value, (tuple, list)) and len(value) >= 1:
                p = value[0]
                ohm = value[1] if len(value) > 1 else None
            else:
                p = value
            pnum = _finite_or_none(p)
            if pnum is None:
                invalid += 1
                continue
            points[_point_key(pt)] = pnum
            onum = _finite_or_none(ohm)
            if onum is not None and onum >= 0:
                base_ohm[_point_key(pt)] = onum
        if not points:
            return {"ok": False, "code": "no_pressure_data", "message": _t("sensor.profile.baseline.no_pressure_data")}
        vals = list(points.values())
        return {"ok": True, "point_offsets_kpa": points, "baseline_ohm": base_ohm,
                "valid_count": len(points), "invalid_count": invalid,
                "min": min(vals), "max": max(vals), "median": float(statistics.median(vals)),
                "sensor_rows": (conn.active_snapshot.get("profile") or {}).get("rows"),
                "sensor_cols": (conn.active_snapshot.get("profile") or {}).get("cols")}

    def apply_temporary_tare(self, key: str, *, explicit_no_pressure: bool = False, mode: str = "current",
                             pressure_offset_kpa=None, label: str = "", note: str = "") -> ApplyOutcome:
        """ZH: 临时调零（tare）：必须显式确认无压力；只影响派生压力（显示/回放），记录/CSV 快照冻结并标注；不写设备、不扣线阻、不写 R0、不改原始电阻/曲线。mode=current 从当前帧未调零压力逐点捕获偏移；mode=manual 用给定压力偏移(kPa)。 EN: Temporary tare: explicit no-pressure confirmation required; affects derived pressure only (display/replay), frozen and annotated in recording/CSV snapshots; never writes device, subtracts line R, writes R0 or changes raw resistance/curve. mode=current captures per-point offsets from current un-tared pressures; mode=manual uses the given pressure offset (kPa)."""
        if not explicit_no_pressure:
            return ApplyOutcome(ok=False, code="explicit_required", message=_t("sensor.profile.zero_load_explicit_required"), board_key=key)
        t, conn, dev, err = self._baseline_context(key)
        if err is not None:
            return err
        base_snapshot = conn.active_snapshot
        if not isinstance(base_snapshot, Mapping) or not base_snapshot.get("curve"):
            return ApplyOutcome(ok=False, code="no_curve_for_tare", message=_t("sensor.profile.baseline.no_curve_for_tare"), board_key=key)
        if mode == "manual":
            num = _finite_or_none(pressure_offset_kpa)
            if num is None:
                return ApplyOutcome(ok=False, code="invalid_offset", message=_t("sensor.profile.baseline.invalid_offset"), board_key=key)
            try:
                tare = normalize_tare({"active": True, "explicit_no_pressure": True, "mode": "manual",
                                       "pressure_offset_kpa": num, "label": label or _t("sensor.profile.baseline.default_label"),
                                       "source": "manual_entry", "note": note})
            except ValueError as exc:
                return ApplyOutcome(ok=False, code="invalid_offset", message=str(exc), board_key=key)
            capture_info = {"valid_count": 0, "invalid_count": 0, "median": num, "min": num, "max": num}
        elif mode == "current":
            preview = self.preview_temporary_tare(key)
            if not preview.get("ok"):
                return ApplyOutcome(ok=False, code=preview.get("code", "no_pressure_data"), message=preview.get("message", ""), board_key=key)
            try:
                tare = normalize_tare({"active": True, "explicit_no_pressure": True, "mode": "current_frame",
                                       "pressure_offset_kpa": 0.0,
                                       "point_offsets_kpa": preview["point_offsets_kpa"],
                                       "baseline_ohm": preview.get("baseline_ohm") or {},
                                       "invalid_count": preview.get("invalid_count", 0),
                                       "label": label or _t("sensor.profile.baseline.default_capture_label"),
                                       "source": "current_frame_capture", "note": note})
            except ValueError as exc:
                return ApplyOutcome(ok=False, code="invalid_offset", message=str(exc), board_key=key)
            capture_info = preview
        else:
            return ApplyOutcome(ok=False, code="invalid_mode", message=_t("sensor.profile.baseline.invalid_mode"), board_key=key)
        try:
            new_snapshot = refresh_snapshot_metadata(base_snapshot, tare=tare)
        except ValueError as exc:
            return ApplyOutcome(ok=False, code="invalid_tare", message=str(exc), board_key=key)
        out = self._commit_metadata_snapshot(key, t, conn, new_snapshot, event_type="temporary_tare",
                                             event_fields={"tare": copy.deepcopy(tare),
                                                           "capture": {k: capture_info.get(k) for k in
                                                                       ("valid_count", "invalid_count", "min", "max", "median")}},
                                             old_snapshot=base_snapshot)
        if out.ok:
            out.message = _t("sensor.profile.baseline.tare_applied")
        return out

    def undo_temporary_tare(self, key: str) -> ApplyOutcome:
        "ZH: 撤销临时调零：恢复未调零的派生压力（原始电阻/曲线从未改动）；不写库/设备；若当前无启用 tare 则幂等成功。 EN: Undo temporary tare: restore un-tared derived pressure (raw resistance/curve were never changed); no library/device writes; idempotent when no active tare."""
        t, conn, dev, err = self._baseline_context(key)
        if err is not None:
            return err
        old = copy.deepcopy(conn.active_snapshot or {})
        if not old:
            return ApplyOutcome(ok=False, code="no_active_snapshot", message=_t("sensor.profile.baseline.no_active_snapshot"), board_key=key)
        current_tare = old.get("tare") if isinstance(old.get("tare"), Mapping) else tare_inactive()
        if not current_tare.get("active"):
            ok, msg = self._host_set_tare(key, tare_inactive())
            conn.tare = tare_inactive()
            conn.tare_ohm = None
            return ApplyOutcome(ok=bool(ok), code="no_tare" if ok else "tare_failed", message=str(msg or ""), board_key=key, snapshot=old)
        try:
            new_snapshot = refresh_snapshot_metadata(old, tare=tare_inactive())
        except ValueError as exc:
            return ApplyOutcome(ok=False, code="invalid_tare", message=str(exc), board_key=key)
        out = self._commit_metadata_snapshot(key, t, conn, new_snapshot, event_type="temporary_tare_undone",
                                             event_fields={"tare": tare_inactive()}, old_snapshot=old)
        if out.ok:
            out.code = "tare_undone"
            out.message = _t("sensor.profile.baseline.tare_undone")
        return out

    def set_temporary_tare(self, key: str, baseline_ohm=None, *, explicit_no_pressure: bool = False,
                           reason: str = "temporary_tare", mode: str | None = None,
                           pressure_offset_kpa=None, label: str = "") -> ApplyOutcome:
        "ZH: 兼容入口：数值 baseline_ohm 在新版按压力偏移(kPa)人工调零处理；None 表示撤销调零。优先使用 apply_temporary_tare/undo_temporary_tare。 EN: Compatibility entry: numeric baseline_ohm is treated as a manual pressure offset (kPa) in this version; None means undo. Prefer apply_temporary_tare/undo_temporary_tare."""
        if baseline_ohm is None and pressure_offset_kpa is None and mode is None:
            if not explicit_no_pressure:
                return ApplyOutcome(ok=False, code="explicit_required", message=_t("sensor.profile.zero_load_explicit_required"), board_key=key)
            return self.undo_temporary_tare(key)
        val = pressure_offset_kpa if pressure_offset_kpa is not None else baseline_ohm
        return self.apply_temporary_tare(key, explicit_no_pressure=explicit_no_pressure, mode="manual",
                                         pressure_offset_kpa=val, label=label)

    # -- recording snapshot / CSV metadata -----------------------------------
    def frozen_snapshot_for(self, key: str, *, refresh_from_host: bool = False) -> dict | None:
        "ZH: 录制开始时冻结的自包含快照：优先使用已应用的完整冻结候选（含 R0/线阻/tare 且与 engine 曲线一致）；若宿主活动绑定被外部替换，才从宿主当前曲线构建 legacy 快照；仅电阻按板端坐标。 EN: Self-contained snapshot frozen at capture start: prefers the applied full frozen candidate (including R0/line R/tare and matching the engine curve); only when the host binding was replaced externally build a legacy snapshot from the host curve; resistance-only stays at board coordinates."
        conn = self._conns.get(key)
        t = self.target(key)
        if conn is not None and conn.active_snapshot:
            if not refresh_from_host:
                return copy.deepcopy(conn.active_snapshot)
            if t is None:
                return copy.deepcopy(conn.active_snapshot)
            cal = t.active_calibration
            snap_cal = conn.active_snapshot.get("calibration")
            if cal is None:
                if not conn.active_snapshot.get("curve"):
                    return copy.deepcopy(conn.active_snapshot)
            elif isinstance(snap_cal, Mapping) and _same_curve_binding(cal, snap_cal):
                return copy.deepcopy(conn.active_snapshot)
        if t is None:
            return None
        cal = t.active_calibration
        if cal is not None:
            return snapshot_from_calibration(cal, t, wiring=t.active_wiring, geometry=t.active_geometry,
                                              path=t.active_path, compensation=t.active_compensation)
        if conn is not None and conn.active_mode == "resistance_only":
            return resistance_only_snapshot(t)
        if t.active_wiring or t.active_geometry or t.active_path or t.active_compensation:
            return resistance_only_snapshot(t, wiring=t.active_wiring, geometry=t.active_geometry,
                                            path=t.active_path)
        return None

    def recording_snapshot_provider(self):
        """ZH: 供 engine/recorder 在采集开始时调用：返回 {"sensor_profile": 冻结快照}；lead 接入 _recording_context/Recorder/CSV。 EN: Called by engine/recorder at capture start: returns {"sensor_profile": frozen snapshot}; lead wires _recording_context/Recorder/CSV."""
        def provider(board_or_key):
            key = board_or_key if isinstance(board_or_key, str) else getattr(board_or_key, "key", "")
            snap = self.frozen_snapshot_for(key, refresh_from_host=True)
            return {"sensor_profile": snap} if snap is not None else {}
        return provider

    def recording_metadata(self, key: str) -> dict | None:
        snap = self.frozen_snapshot_for(key)
        return snapshot_summary(snap) if snap is not None else None


# --------------------------------------------------------------------------- legacy snapshot & migration helpers | ZH: 旧快照与迁移
def resistance_only_snapshot(target: BoardContext, *, wiring=None, geometry=None, path=None) -> dict:
    "ZH: 仅电阻（板端坐标）的自包含记录快照：无曲线、无样片、无补偿；保留板端原码语义。 EN: Self-contained recording snapshot for resistance-only (board coordinates): no curve/profile/compensation; raw board semantics preserved."""
    target = coerce_board(target) or BoardContext()
    now = _now()
    path_doc = SL._clean_path(path) if path is not None else build_path_params()
    wiring_ref = copy.deepcopy(wiring) if isinstance(wiring, Mapping) else default_wiring_ref(source="legacy_default")
    geom = copy.deepcopy(geometry) if isinstance(geometry, Mapping) else {}
    snap = {
        "schema": PROFILE_SNAPSHOT_SCHEMA, "schema_version": PROFILE_SNAPSHOT_VERSION,
        "candidate_schema": CANDIDATE_SCHEMA, "frozen_utc": now, "legacy": False,
        "source": "sim" if target.simulated else "real",
        "board": {"key": target.key, "label": target.label, "model": target.model,
                  "rows": _int_or_none(target.rows), "cols": _int_or_none(target.cols),
                  "simulated": bool(target.simulated), "board_revision": target.board_revision,
                  "mapping_id": target.mapping_id, "mapping_version": target.mapping_version,
                  "channel_defs": target.channel_defs, "direction": target.direction},
        "profile": {"device_id": "", "short_code": "--", "name": _t("sensor.profile.resistance_only.name"),
                    "rows": None, "cols": None, "model": "", "batch": "", "serial": "",
                    "tags": [], "adapter": "", "profile_version": 0, "content_digest": ""},
        "combo": {"combo_id": "", "name": _t("sensor.profile.resistance_only.name"), "adapter": "",
                  "revision_id": "", "curve_basis": SL.BASIS_LEGACY, "compatibility": {}, "note": ""},
        "curve": None, "calibration": None, "revision_id": "",
        "resistance_basis": SL.BASIS_LEGACY,
        "wiring": wiring_ref, "geometry": geom, "path": path_doc,
        "compensation": {"enabled": False, "model_id": "", "model_version": "", "params": {},
                         "basis": SL.BASIS_LEGACY, "active": False, "reason": "resistance_only"},
        "zero_load": {}, "line_resistances": {}, "compatibility": {},
        "tare": tare_inactive(),
        "direction": str(target.direction or ""),
        "coordinate_system": str((wiring_ref or {}).get("coordinate_system") or "board_channel"),
        "sensor_rows": None, "sensor_cols": None,
        "resistance_only": True, "pressure_available": False,
        "derived": {"pressure_available": False, "resistance_only": True, "compensation_active": False,
                    "compensation_reason": "resistance_only", "tare_ohm": None,
                    "tare_active": False, "tare_pressure_offset_kpa": None, "tare_point_count": 0,
                    "tare_applied_to": TARE_APPLIED_TO, "tare_scope": "board_session", "curve_version": "",
                    "short_code": "--", "raw_frame_preserved": True, "line_resistance_applied": False,
                    "zero_load_subtracted": False},
        "semantics": {"raw_frames_untouched": True, "zero_load_used_for": "relative_change_and_health_only",
                      "zero_load_auto_subtract": False, "line_resistance": "recorded_only_unless_validated_model",
                      "path_compensation": "disabled_unless_validated_model_matches_basis",
                      "tare": "temporary_zero_pressure_offset_applied_to_derived_pressure_only; raw_resistance_and_curve_unchanged; never_written_to_R0_or_device; csv_pressure_columns_remain_curve_only_and_are_annotated",
                      "pressure_input": "none_in_resistance_only"},
    }
    return snap


def snapshot_from_calibration(calibration: Mapping | None, target, *, wiring=None, geometry=None,
                              path=None, compensation=None) -> dict:
    "ZH: 由旧 04 绑定（仅曲线快照，无档案组合）生成最小自包含档案快照：旧口径未注明、默认逻辑接线、路径/线阻未知、补偿关闭。 EN: Build a minimal self-contained profile snapshot from a legacy 04 binding (curve snapshot only, no profile/combo): basis unspecified, default logical wiring, unknown path/line R, compensation off."""
    target = coerce_board(target) or BoardContext()
    now = _now()
    cal = copy.deepcopy(dict(calibration)) if isinstance(calibration, Mapping) else None
    if cal is not None and not cal.get("points"):
        cal = None
    path_doc = SL._clean_path(path) if path is not None else build_path_params()
    wiring_ref = copy.deepcopy(wiring) if isinstance(wiring, Mapping) else default_wiring_ref(source="legacy_default")
    geom = copy.deepcopy(geometry) if isinstance(geometry, Mapping) else {}
    basis = str((cal or {}).get("resistance_basis") or SL.BASIS_LEGACY)
    prof_rows = _int_or_none((cal or {}).get("sensor_rows"))
    prof_cols = _int_or_none((cal or {}).get("sensor_cols"))
    short = str((cal or {}).get("device_short_code") or "") or ("S-" + str((cal or {}).get("device_id") or "")[:4].upper())
    tare_raw = (cal or {}).get("tare") if isinstance((cal or {}).get("tare"), Mapping) else None
    try:
        tare_doc = normalize_tare(tare_raw) if tare_raw else tare_inactive()
    except ValueError:
        tare_doc = tare_inactive()
    snap = {
        "schema": PROFILE_SNAPSHOT_SCHEMA, "schema_version": PROFILE_SNAPSHOT_VERSION,
        "candidate_schema": CANDIDATE_SCHEMA, "frozen_utc": now, "legacy": True,
        "source": "sim" if target.simulated else "real",
        "board": {"key": target.key, "label": target.label, "model": target.model,
                  "rows": _int_or_none(target.rows), "cols": _int_or_none(target.cols),
                  "simulated": bool(target.simulated), "board_revision": target.board_revision,
                  "mapping_id": target.mapping_id, "mapping_version": target.mapping_version,
                  "channel_defs": target.channel_defs, "direction": target.direction},
        "profile": {"device_id": str((cal or {}).get("device_id") or ""),
                    "short_code": short, "name": str((cal or {}).get("device_name") or (cal or {}).get("sensor_id") or ""),
                    "rows": prof_rows, "cols": prof_cols, "model": str((cal or {}).get("sensor_model") or ""),
                    "batch": str((cal or {}).get("sensor_batch") or ""), "serial": "", "tags": [],
                    "adapter": "", "profile_version": int((cal or {}).get("profile_version") or 0),
                    "content_digest": ""},
        "combo": {"combo_id": "", "name": _t("sensor.profile.legacy.combo_name"), "adapter": "",
                  "revision_id": str((cal or {}).get("revision_id") or ""), "curve_basis": basis,
                  "compatibility": {"legacy": True}, "note": ""},
        "curve": cal, "calibration": cal,
        "revision_id": str((cal or {}).get("revision_id") or ""),
        "resistance_basis": basis,
        "wiring": wiring_ref, "geometry": geom, "path": path_doc,
        "compensation": {"enabled": False, "model_id": "", "model_version": "", "params": {},
                         "basis": SL.BASIS_LEGACY, "active": False, "reason": "legacy_disabled"},
        "zero_load": copy.deepcopy((cal or {}).get("zero_load") or {}),
        "line_resistances": copy.deepcopy((cal or {}).get("line_resistances") or {}),
        "tare": tare_doc,
        "compatibility": {"legacy": True},
        "direction": str(((cal or {}).get("direction_code") or target.direction or "")),
        "coordinate_system": str((wiring_ref or {}).get("coordinate_system") or "sensor"),
        "sensor_rows": prof_rows, "sensor_cols": prof_cols,
        "resistance_only": cal is None, "pressure_available": cal is not None,
        "derived": {"pressure_available": cal is not None, "resistance_only": cal is None,
                    "compensation_active": False, "compensation_reason": "legacy_disabled",
                    "tare_ohm": _tare_resistance_reference(tare_doc) if tare_doc.get("active") else None,
                    "tare_active": bool(tare_doc.get("active")),
                    "tare_pressure_offset_kpa": tare_doc.get("pressure_offset_kpa") if tare_doc.get("active") else None,
                    "tare_point_count": len(tare_doc.get("point_offsets_kpa") or {}) if tare_doc.get("active") else 0,
                    "tare_applied_to": TARE_APPLIED_TO, "tare_scope": "board_session",
                    "curve_version": str((cal or {}).get("version") or (cal or {}).get("display_version") or ""),
                    "short_code": short, "raw_frame_preserved": True,
                    "line_resistance_applied": False, "zero_load_subtracted": False},
        "semantics": {"raw_frames_untouched": True, "zero_load_used_for": "relative_change_and_health_only",
                      "zero_load_auto_subtract": False, "line_resistance": "recorded_only_unless_validated_model",
                      "path_compensation": "disabled_unless_validated_model_matches_basis",
                      "tare": "temporary_zero_pressure_offset_applied_to_derived_pressure_only; raw_resistance_and_curve_unchanged; never_written_to_R0_or_device; csv_pressure_columns_remain_curve_only_and_are_annotated",
                      "pressure_input": "legacy_snapshot_points_unchanged"},
    }
    return snap


def migration_report(lib: SL.SensorLibrary) -> dict:
    """ZH: 只读迁移审计：旧器件/旧 last_used 保留为候选；绝不写盘、绝不迁移成固定安装。 EN: Read-only migration audit: legacy devices/last_used stay candidates; writes nothing and never migrates to fixed install."""
    devices = lib.search_devices("", include_archived=True)
    legacy = [d for d in devices if int(d.profile_version or 0) < 1]
    profiled = [d for d in devices if int(d.profile_version or 0) >= 1]
    bindings = lib.list_bindings()
    fixed = lib.list_profile_fixed()
    active = lib.list_profile_active()
    return {
        "device_count": len(devices),
        "profile_devices": len(profiled),
        "legacy_devices": len(legacy),
        "legacy_device_ids": [d.device_id for d in legacy],
        "legacy_binding_count": len(bindings),
        "legacy_last_used_candidates": [b.to_dict() for b in bindings],
        "profile_active": copy.deepcopy(active),
        "fixed_authorizations": {k: {"device_id": v.get("device_id"), "combo_id": v.get("combo_id")}
                                 for k, v in fixed.items()},
        "fixed_created_by_migration": 0,
        "note": "read_only_no_writes; legacy last_used stays a confirm hint; fixed install is never inferred",
    }


def write_legacy_snapshot_metadata(calibration: Mapping | None, target, *, wiring=None, geometry=None,
                                   path=None) -> dict:
    "ZH: 为旧流程/外部调用提供 calibration 快照内嵌的档案元数据（兼容未接线的 04 流程）。 EN: Profile metadata embedded in a calibration snapshot for legacy/external flows (compatible with unwired 04 flow)."""
    return snapshot_summary(snapshot_from_calibration(calibration, target, wiring=wiring, geometry=geometry, path=path))
