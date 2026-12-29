"""ZH: 集成参考（非生产接线）：把传感器库组件接到现有 MainWindow/Engine 的宿主适配器示例。
   本文件不在 arrayreader 包内、不自动导入；复制/按需调整后由 lead 接入 mainwindow。
EN: Integration reference (not production wiring): a host adapter example connecting the sensor library
   components to the existing MainWindow/Engine. Not inside the arrayreader package and never auto-imported.
"""
from __future__ import annotations

import copy
import json
from collections.abc import Mapping

from arrayreader.i18n import tr as _tr
from arrayreader.ui.sensor_library_ui import BoardTarget, LibraryHost, SensorLibraryPanel
from arrayreader.sensor_library import SensorLibrary

_MODEL_NAMES = {1: "L1", 0xFF01: "SIM"}


def _plain_clone(snapshot):
    "ZH: 旧快照可能含 i18n 包装字符串；JSON 往返得到纯数据深拷贝。 EN: Older snapshots may carry i18n wrapper strings; JSON round-trip gives a plain deep copy."
    if not isinstance(snapshot, dict):
        return None
    try:
        return json.loads(json.dumps(snapshot, ensure_ascii=False))
    except Exception:
        return None


class MainWindowLibraryHost(LibraryHost):
    def __init__(self, win):
        super().__init__()
        self.win = win

    # -- board metadata ------------------------------------------------------
    def _model_name(self, b) -> str:
        if getattr(b, "source", "") == "sim" or getattr(b, "model", None) == 0xFF01:
            return "SIM"
        model = getattr(b, "model", None)
        return _MODEL_NAMES.get(model, "M%s" % model)

    def _rows_cols(self, b):
        rows = getattr(b, "rows", None)
        cols = getattr(b, "cols", None)
        if rows and cols:
            return int(rows), int(cols)
        # Board info / component display providers may expose rows/cols; adjust to the real attribute names.
        for attr in ("info", "infos"):
            value = getattr(b, attr, None)
            infos = value.values() if isinstance(value, dict) else ([value] if value is not None else [])
            for info in infos:
                r = getattr(info, "rows", None)
                c = getattr(info, "cols", None)
                if r and c:
                    return int(r), int(c)
        return None, None

    def _token(self, b) -> str:
        ports = ",".join(sorted(str(p) for p in (getattr(b, "ports", {}) or {}).values()))
        return "%s|%s|%s|%s" % (getattr(b, "key", ""), getattr(b, "uid_hex", ""), ports,
                                id(getattr(b, "session", None)) if getattr(b, "session", None) else 0)

    def _locked_reason(self, b) -> str:
        win = self.win
        if getattr(b, "recorder", None) is not None:
            return str(_tr("ui.sensor_lib.lock_recording"))
        if getattr(win, "demo", None) is not None:
            return str(_tr("ui.sensor_lib.lock_demo"))
        rec = getattr(win, "recording", None)
        if rec is not None:
            manifest = getattr(rec, "manifest", {}) or {}
            rec_key = (manifest.get("board") or {}).get("key")
            if rec_key == getattr(b, "key", None) or getattr(win, "selected_key", None) == getattr(b, "key", None):
                return str(_tr("ui.sensor_lib.lock_replay"))
        if getattr(b, "state", "idle") in ("starting", "stopping"):
            return str(_tr("ui.sensor_lib.lock_busy"))
        return ""

    def board_targets(self):
        win = self.win
        out = []
        try:
            boards = list(win.engine.boards.items())
        except Exception:
            return []
        for key, b in boards:
            simulated = (getattr(b, "source", "") == "sim") or getattr(b, "model", None) == 0xFF01
            rows, cols = self._rows_cols(b)
            try:
                label = str(win.engine.board_display(b))
            except Exception:
                label = str(key)
            out.append(BoardTarget(
                key=key,
                label=label,
                short_uid=(getattr(b, "uid_hex", "") or "")[-4:],
                model=self._model_name(b),
                uid=getattr(b, "uid_hex", "") or "",
                simulated=simulated,
                trusted=(not simulated) and bool(getattr(b, "uid_hex", "")),
                session_key=key,
                token=self._token(b),
                rows=rows, cols=cols,
                locked_reason=self._locked_reason(b),
                binding=_plain_clone(win.engine.calibrations.get(key)),
                connected=True,
            ))
        return out

    def active_board_key(self):
        return getattr(self.win, "selected_key", None)

    def _reject_if_locked(self, key):
        board = getattr(self.win.engine, "boards", {}).get(key)
        if board is None:
            return "target board is gone"
        reason = self._locked_reason(board)
        return reason or ""

    # -- apply / unbind ------------------------------------------------------
    def apply_snapshot(self, board_key, snapshot):
        reason = self._reject_if_locked(board_key)
        if reason:
            return False, str(reason)
        try:
            snap = _plain_clone(snapshot)
            if snap is None:
                return False, _tr("ui.sensor_lib.apply_unknown_error")
            self.win.engine.set_calibration(board_key, snap)
            try:
                self.win._refresh_calibration_view()
            except Exception:
                pass
            try:
                self.win.refresh()
            except Exception:
                pass
            try:
                self.win._log("INFO", _tr("ui.sensor_lib.apply_confirm_title"),
                              _tr("ui.sensor_lib.apply_ok", _0=str(board_key),
                                  _1=str(snap.get("device_name") or snap.get("sensor_id") or ""),
                                  _2=str(snap.get("version") or "")))
            except Exception:
                pass
            return True, ""
        except Exception as exc:
            return False, str(exc)

    def unbind_board(self, board_key):
        reason = self._reject_if_locked(board_key)
        if reason:
            return False, str(reason)
        try:
            self.win.engine.set_calibration(board_key, None)
            if getattr(self.win, "selected_key", None) == board_key:
                try:
                    self.win.curve = None
                except Exception:
                    pass
            try:
                self.win._refresh_calibration_view()
            except Exception:
                pass
            try:
                self.win.refresh()
            except Exception:
                pass
            return True, ""
        except Exception as exc:
            return False, str(exc)

    # -- optional guard / UI hooks ------------------------------------------
    def can_apply(self, board_key, device, revision):
        # Add mapping/geometry compatibility checks here when such a model exists.
        # Example: return False, _tr("...") for incompatible point mapping.
        return True, ""

    def notify(self, level, text):
        try:
            self.win._log({"error": "ERROR", "warn": "WARN", "ok": "INFO"}.get(level, "INFO"),
                          _tr("ui.sensor_lib.title"), str(text))
        except Exception:
            pass


# ---- Wiring sketch (do this inside MainWindow, not here) --------------------
def attach_sensor_library(win):
    "ZH: 返回可嵌入 `_build_calibration_page` 的面板；由 MainWindow 保存引用并在语言切换时调用 retranslate_ui()。"
    if not hasattr(win, "sensor_library"):
        win.sensor_library = SensorLibrary()
        win.sensor_library_host = MainWindowLibraryHost(win)
        win.sensor_library_panel = SensorLibraryPanel(win.sensor_library, win.sensor_library_host)
    return win.sensor_library_panel


# =========================================================================== 12 profile host | ZH: 12 档案宿主适配器
# ZH: 以下为 12 传感器档案的宿主适配器与接线说明；lead 只需在 MainWindow 中调用 attach_profile_components(win)
#     并在刷新/连接变化时调用 panel.sync()，同时在 engine/recorder/csv 接入 recording_snapshot_provider()。
# EN: Below is the 12 sensor-profile host adapter and wiring notes; lead only calls attach_profile_components(win)
#     in MainWindow, calls panel.sync() on refresh/connection changes, and wires recording_snapshot_provider()
#     into engine/recorder/csv.
from arrayreader import sensor_profiles as SP
from arrayreader.ui.sensor_profile_ui import ProfilePromptBar, ProfileSelectorWidget, SensorProfilePanel

_MISSING = object()

# ZH: 修复 P0：档案/映射相关的全部动态属性必须一起替换或清除，避免旧 wiring_map_applied / wiring_active 残留。
# EN: Repair P0: every profile/mapping dynamic attribute must be replaced or cleared together so old wiring_map_applied / wiring_active can never leak.
_PROFILE_ATTRS = (
    "sensor_profile_snapshot", "sensor_profile_active", "sensor_profile_id", "sensor_profile_short",
    "sensor_combo_id", "sensor_wiring", "sensor_geometry", "wiring_geometry", "wiring_active",
    "sensor_path", "sensor_compensation", "sensor_zero_load", "sensor_line_resistances", "temporary_tare",
)
_MAPPING_ATTRS = (
    "wiring_map_applied", "wiring_applied_snapshot", "wiring_applied_name", "wiring_applied_preset_id",
    "wiring_applied_preset_version", "wiring_pending", "wiring_active", "wiring_geometry", "sensor_geometry",
    "sensor_wiring", "sensor_size",
)


def _identity_pending_marker():
    return {"schema": "arrayreader.wiring.pending/1", "kind": "identity"}


def _snapshot_attrs(b, names):
    return {name: (copy.deepcopy(getattr(b, name)) if getattr(b, name, _MISSING) is not _MISSING else _MISSING)
            for name in names}


def _restore_attrs(b, prev):
    for name, value in prev.items():
        try:
            if value is _MISSING:
                if hasattr(b, name):
                    delattr(b, name)
            else:
                setattr(b, name, copy.deepcopy(value))
        except Exception:
            pass


def _validate_profile_mapping_host(b, snapshot):
    "ZH: 应用前核对档案尺寸与映射/板端尺寸；不一致直接拒绝。 EN: Verify profile size against mapping/board before apply; reject inconsistencies."
    try:
        from .. import array_geometry as AG
        info = getattr(b, "info", None)
        profile = snapshot.get("profile") if isinstance(snapshot, Mapping) else {}
        pr = profile.get("rows") if isinstance(profile, Mapping) else None
        pc = profile.get("cols") if isinstance(profile, Mapping) else None
        if not (pr and pc):
            pr, pc = snapshot.get("sensor_rows"), snapshot.get("sensor_cols")
        expected = (int(pr), int(pc)) if (pr and pc) else None
        ref = snapshot.get("wiring") if isinstance(snapshot, Mapping) else None
        mapping = ref.get("snapshot") if isinstance(ref, Mapping) else None
        if not isinstance(mapping, Mapping) or not mapping:
            mapping = snapshot.get("geometry") if isinstance(snapshot.get("geometry"), Mapping) else None
        if mapping is not None and expected is not None:
            ms = (mapping.get("sensor_rows"), mapping.get("sensor_cols"))
            if ms[0] and ms[1] and (int(ms[0]), int(ms[1])) != expected:
                return False, f"profile sensor {expected[0]}x{expected[1]} does not match mapping {ms[0]}x{ms[1]}"
        if info is not None:
            AG.geometry_for_board(info, mapping, expected_sensor=expected)
        return True, ""
    except Exception as exc:
        return False, str(exc)


class MainWindowProfileHost(SP.ProfileHostBase):
    """ZH: 将 ProfileSessionManager 接到现有 MainWindow/Engine（不修改主窗口源码）。
    原子应用：曲线快照写入 engine.calibrations，档案快照/接线/几何/路径/补偿写入板卡动态属性；
    清除时只清活动配置与派生缓存，不发 START/STOP/写板。
    EN: Connects ProfileSessionManager to the existing MainWindow/Engine without editing mainwindow.
    Atomic apply writes the curve snapshot into engine.calibrations and profile/wiring/geometry/path/
    compensation into dynamic board attributes; clearing only removes active config/derived caches and
    never sends START/STOP or writes the board."""

    def __init__(self, win, *, cache_clear_callback=None, meta_provider=None,
                 wiring_presets_provider=None, wiring_editor_callback=None):
        super().__init__()
        self.win = win
        self.cache_clear_callback = cache_clear_callback
        self.meta_provider = meta_provider
        self.wiring_presets_provider = wiring_presets_provider
        self.wiring_editor_callback = wiring_editor_callback
        self.last_error = ""
        self.apply_log: list[dict] = []

    # -- helpers -------------------------------------------------------------
    def _board(self, key):
        try:
            return self.win.engine.boards.get(key)
        except Exception:
            return None

    def _model_name(self, b) -> str:
        if getattr(b, "source", "") == "sim" or getattr(b, "model", None) == 0xFF01:
            return "SIM"
        if getattr(b, "model", None) == 1:
            return "L1"
        return "M%s" % getattr(b, "model", None)

    def _locked_reason(self, b) -> str:
        win = self.win
        if getattr(b, "recorder", None) is not None or getattr(win, "_active_recording_drafts", {}).get(getattr(b, "key", None)):
            return str(_tr("ui.sensor_lib.lock_recording"))
        if getattr(win, "demo", None) is not None:
            return str(_tr("ui.sensor_lib.lock_demo"))
        rec = getattr(win, "recording", None)
        if rec is not None:
            manifest = getattr(rec, "manifest", {}) or {}
            rec_key = (manifest.get("board") or {}).get("key")
            if rec_key == getattr(b, "key", None) or getattr(win, "selected_key", None) == getattr(b, "key", None):
                return str(_tr("ui.sensor_lib.lock_replay"))
        if getattr(b, "state", "idle") in ("starting", "stopping", "stop_unconfirmed"):
            return str(_tr("ui.sensor_lib.lock_busy"))
        return ""

    def _meta(self, key, b) -> dict:
        if self.meta_provider is not None:
            try:
                got = self.meta_provider(key, b) or {}
                if isinstance(got, Mapping):
                    return dict(got)
            except Exception:
                pass
        return {}

    def _clear_caches(self, key: str, reason: str) -> None:
        if self.cache_clear_callback is not None:
            try:
                self.cache_clear_callback(key, reason)
            except Exception:
                pass
        win = self.win
        # ZH: 尽力清理通用派生缓存，不改变采集/录制状态。 EN: Best-effort clearing of common derived caches; never touches capture/recording state.
        for name in ("_profile_pressure_cache", "_trend_cache", "_qcounts"):
            value = getattr(win, name, None)
            if isinstance(value, dict):
                value.clear()
        try:
            win._heat_key = None
        except Exception:
            pass

    def _refresh_window(self, key: str) -> None:
        win = self.win
        try:
            if getattr(win, "selected_key", None) == key:
                snap = win.engine.calibrations.get(key)
                win.curve = win._curve_from_snapshot(snap) if snap else None
        except Exception:
            pass
        try:
            win._refresh_calibration_view()
        except Exception:
            pass
        try:
            win.refresh()
        except Exception:
            pass

    def _log(self, level: str, text: str) -> None:
        try:
            self.win._log(level, _tr("ui.profile.title"), str(text))
        except Exception:
            pass

    # -- target view ---------------------------------------------------------
    def board_targets(self):
        win = self.win
        out = []
        try:
            items = list(win.engine.boards.items())
        except Exception:
            return []
        for key, b in items:
            info = getattr(b, "info", None)
            meta = self._meta(key, b)
            simulated = (getattr(b, "source", "") == "sim") or getattr(b, "model", None) == 0xFF01
            recording = getattr(b, "recorder", None) is not None or key in getattr(win, "_active_recording_drafts", {})
            wiring_ref = getattr(b, "sensor_wiring", None)
            raw_wiring = getattr(b, "wiring_active", None)
            active_wiring = wiring_ref if isinstance(wiring_ref, Mapping) else raw_wiring
            try:
                label = str(win.engine.board_display(b))
            except Exception:
                label = str(key)
            mapping_id = meta.get("mapping_id")
            if mapping_id is None:
                mapping_id = str(getattr(info, "map_id", "") or "")
            mapping_version = meta.get("mapping_version", "")
            out.append(SP.BoardContext(
                key=key, label=label, model=self._model_name(b),
                uid=str(getattr(b, "uid_hex", "") or "").upper(),
                short_uid=(str(getattr(b, "uid_hex", "") or ""))[-4:],
                simulated=simulated,
                trusted=(not simulated) and bool(getattr(b, "uid_hex", "")),
                rows=(int(b.rows) if getattr(b, "rows", 0) else None),
                cols=(int(b.cols) if getattr(b, "cols", 0) else None),
                board_revision=str(meta.get("board_revision", getattr(b, "hw_revision", None) or "")),
                mapping_id=str(mapping_id or ""), mapping_version=mapping_version,
                channel_defs=str(meta.get("channel_defs", "") or getattr(info, "map_id", "") or ""),
                direction=str(meta.get("direction", getattr(b, "direction", "") or "")),
                boot=(getattr(b, "boot", None) if getattr(b, "boot", None) is not None else ""),
                token="%s|%s|%s" % (key, getattr(b, "boot", ""),
                                   ",".join(sorted(str(p) for p in (getattr(b, "ports", {}) or {}).values()))),
                connected=bool(getattr(b, "ports", {})),
                state=str(getattr(b, "state", "idle") or "idle"),
                recording=recording,
                locked_reason=self._locked_reason(b),
                active_calibration=copy.deepcopy(win.engine.calibrations.get(key)),
                active_wiring=copy.deepcopy(active_wiring) if isinstance(active_wiring, Mapping) else None,
                active_geometry=copy.deepcopy(getattr(b, "sensor_geometry", None) or getattr(b, "wiring_geometry", None)) if (getattr(b, "sensor_geometry", None) or getattr(b, "wiring_geometry", None)) else None,
                active_path=copy.deepcopy(getattr(b, "sensor_path", None)) if isinstance(getattr(b, "sensor_path", None), Mapping) else None,
                active_compensation=copy.deepcopy(getattr(b, "sensor_compensation", None)) if isinstance(getattr(b, "sensor_compensation", None), Mapping) else None,
                ports=tuple(sorted(str(p) for p in (getattr(b, "ports", {}) or {}).values())),
                info_serial=int(getattr(b, "info_serial", 0) or 0), session_key=key,
            ))
        return out

    def active_board_key(self):
        return getattr(self.win, "selected_key", None)

    def select_board(self, board_key: str) -> None:
        try:
            if board_key in self.win.engine.boards:
                self.win._select_board(board_key)
        except Exception:
            pass

    def can_change(self, board_key: str) -> tuple[bool, str]:
        b = self._board(board_key)
        if b is None:
            return False, _tr("ui.profile.action.no_board")
        if getattr(b, "state", "idle") in ("starting", "stopping", "stop_unconfirmed"):
            return False, _tr("sensor.profile.host.board_busy")
        return True, ""

    def current_wiring(self, board_key: str):
        b = self._board(board_key)
        if b is None:
            return None
        ref = getattr(b, "sensor_wiring", None)
        if isinstance(ref, Mapping) and (ref.get("snapshot") or ref.get("source") or ref.get("geometry") or ref.get("preset_id")):
            return copy.deepcopy(dict(ref))
        raw = getattr(b, "wiring_active", None)
        if isinstance(raw, Mapping) and raw:
            geom = getattr(b, "sensor_geometry", None) or getattr(b, "wiring_geometry", None) or {}
            return SP.build_wiring_ref(raw, name="", source="manual", geometry=geom,
                                       confirmed=True, verified_utc="")
        return None

    def wiring_presets(self) -> list:
        if self.wiring_presets_provider is not None:
            try:
                return list(self.wiring_presets_provider() or [])
            except Exception:
                return []
        return []

    def open_wiring_editor(self, board_key: str, mode: str = "manual", *, sensor_rows=None, sensor_cols=None):
        if self.wiring_editor_callback is None:
            return None
        try:
            return self.wiring_editor_callback(board_key, mode, sensor_rows=sensor_rows, sensor_cols=sensor_cols)
        except TypeError:
            return self.wiring_editor_callback(board_key, mode)

    def recording_wiring(self, board_key: str):
        b = self._board(board_key)
        return copy.deepcopy(getattr(b, "wiring_active", None)) if b is not None else None

    # -- atomic config apply/clear -------------------------------------------
    def apply_profile_candidate(self, board_key: str, snapshot: dict) -> tuple[bool, str]:
        b = self._board(board_key)
        if b is None:
            return False, _tr("ui.profile.action.no_board")
        reason = self._locked_reason(b)
        if reason:
            return False, str(reason)
        if getattr(b, "recorder", None) is not None or board_key in getattr(self.win, "_active_recording_drafts", {}):
            return False, _tr("sensor.profile.host.recording_locked")
        if getattr(b, "state", "idle") in ("starting", "stopping", "stop_unconfirmed"):
            return False, _tr("sensor.profile.host.board_busy")
        ok, errs = SP.validate_frozen_snapshot(snapshot)
        if not ok:
            return False, "invalid_snapshot:" + ",".join(str(e) for e in errs)
        wiring_ref = copy.deepcopy(snapshot.get("wiring") or {})
        geometry = copy.deepcopy(snapshot.get("geometry") or {})
        # ZH: 若接线快照来自 wiring_map，则用其还原校验结构/双射/边界（不改写）。 EN: If the wiring snapshot comes from wiring_map, validate structure/bijection/range via its restore (read-only).
        raw_snapshot = wiring_ref.get("snapshot")
        if isinstance(raw_snapshot, Mapping) and raw_snapshot:
            try:
                from arrayreader import wiring_map as _WM
                _WM.WiringMap.from_snapshot(raw_snapshot)
            except Exception as exc:
                return False, "wiring_invalid:" + str(exc)
        # 修复 P0：档案尺寸必须与实际映射/板端尺寸一致，否则禁止写入。 EN: P0 repair: profile size must match the actual mapping/board before commit.
        _okm, _merr = _validate_profile_mapping_host(b, snapshot)
        if not _okm:
            return False, "invalid_snapshot:" + _merr
        new_cal = copy.deepcopy(snapshot.get("calibration")) if snapshot.get("curve") else None
        profile = snapshot.get("profile") or {}
        combo = snapshot.get("combo") or {}
        old_has_frame = getattr(b, "latest_codes", None) is not None
        old_active = copy.deepcopy(getattr(b, "wiring_active", None))
        new_mapping_snapshot = copy.deepcopy(raw_snapshot) if isinstance(raw_snapshot, Mapping) and raw_snapshot else None
        new_attrs = {
            "sensor_profile_snapshot": copy.deepcopy(snapshot),
            "sensor_profile_active": True,
            "sensor_profile_id": str(profile.get("device_id") or ""),
            "sensor_profile_short": str(profile.get("short_code") or ""),
            "sensor_combo_id": str(combo.get("combo_id") or ""),
            "sensor_wiring": wiring_ref,
            "sensor_geometry": geometry,
            "wiring_geometry": copy.deepcopy(geometry),
            # 修复 P0：一次替换/清空编辑应用与待生效状态；有旧帧时保留旧末帧快照，否则直接使用新档案接线（None=恒等）。
            "wiring_map_applied": None,
            "wiring_applied_snapshot": None,
            "wiring_applied_name": "",
            "wiring_applied_preset_id": "",
            "wiring_applied_preset_version": 0,
            "wiring_pending": None,
            "wiring_active": old_active if old_has_frame else new_mapping_snapshot,
            "sensor_size": None,
            "sensor_path": copy.deepcopy(snapshot.get("path") or {}),
            "sensor_compensation": copy.deepcopy(snapshot.get("compensation") or {}),
            "sensor_zero_load": copy.deepcopy(snapshot.get("zero_load") or {}),
            "sensor_line_resistances": copy.deepcopy(snapshot.get("line_resistances") or {}),
            "temporary_tare": copy.deepcopy(snapshot.get("tare")) if isinstance(snapshot.get("tare"), Mapping) else None,
        }
        engine = self.win.engine
        prev_cal = copy.deepcopy(engine.calibrations.get(board_key))
        prev_attrs = _snapshot_attrs(b, sorted(set(_PROFILE_ATTRS) | set(_MAPPING_ATTRS) | set(new_attrs)))
        try:
            engine.set_calibration(board_key, new_cal)
            # commit all profile-related attributes together
            for name, value in new_attrs.items():
                setattr(b, name, value)
            self._clear_caches(board_key, "profile_apply")
            self._refresh_window(board_key)
        except Exception as exc:
            # rollback to previous complete state; never leave new mapping with old curve or vice versa
            try:
                engine.set_calibration(board_key, prev_cal)
            except Exception:
                pass
            _restore_attrs(b, prev_attrs)
            try:
                self._refresh_window(board_key)
            except Exception:
                pass
            self.last_error = str(exc)
            return False, str(exc)
        self.apply_log.append({"board": board_key, "short": profile.get("short_code"),
                               "combo": combo.get("combo_id"), "revision": snapshot.get("revision_id")})
        self._log("INFO", _tr("ui.profile.action.applied", _0=str(profile.get("short_code") or "")))
        return True, ""

    def clear_active_config(self, board_key: str, *, reason: str = "") -> tuple[bool, str]:
        b = self._board(board_key)
        if b is None:
            return False, _tr("ui.profile.action.no_board")
        if getattr(b, "recorder", None) is not None or board_key in getattr(self.win, "_active_recording_drafts", {}):
            return False, _tr("sensor.profile.host.recording_locked")
        if getattr(b, "state", "idle") in ("starting", "stopping", "stop_unconfirmed"):
            return False, _tr("sensor.profile.host.board_busy")
        # 修复 P0：旧末帧保留其快照；下一次 START 以身份标记强制切回板端恒等；全部编辑应用/待生效状态一次清空，失败完整回滚。
        # P0 repair: keep the old last-frame snapshot; the next START is forced to board identity via a pending identity marker; all editor/pending state is cleared together and fully rolled back on failure.
        old_has_frame = getattr(b, "latest_codes", None) is not None
        old_active = copy.deepcopy(getattr(b, "wiring_active", None))
        cleared = {
            "sensor_profile_snapshot": None, "sensor_profile_active": False,
            "sensor_profile_id": "", "sensor_profile_short": "", "sensor_combo_id": "",
            "sensor_wiring": None, "sensor_geometry": None, "wiring_geometry": None,
            "sensor_path": {}, "sensor_compensation": {}, "sensor_zero_load": {},
            "sensor_line_resistances": {}, "temporary_tare": None,
            "wiring_map_applied": None, "wiring_applied_snapshot": None,
            "wiring_applied_name": "", "wiring_applied_preset_id": "", "wiring_applied_preset_version": 0,
            "wiring_pending": _identity_pending_marker() if old_has_frame else None,
            "wiring_active": old_active if old_has_frame else None,
            "sensor_size": None,
        }
        engine = self.win.engine
        prev_cal = copy.deepcopy(engine.calibrations.get(board_key))
        prev_attrs = _snapshot_attrs(b, sorted(set(_PROFILE_ATTRS) | set(_MAPPING_ATTRS) | set(cleared)))
        try:
            engine.set_calibration(board_key, None)
            for name, value in cleared.items():
                setattr(b, name, value)
            self._clear_caches(board_key, reason or "clear")
            self._refresh_window(board_key)
            self._log("INFO", _tr("ui.profile.row.resistance_only"))
            return True, ""
        except Exception as exc:
            try:
                engine.set_calibration(board_key, prev_cal)
            except Exception:
                pass
            _restore_attrs(b, prev_attrs)
            try:
                self._refresh_window(board_key)
            except Exception:
                pass
            self.last_error = str(exc)
            return False, str(exc)

    def stop_and_finalize(self, board_key: str, *, reason: str = "sensor_change", confirm: bool = True) -> tuple[bool, str]:
        b = self._board(board_key)
        if b is None:
            return False, _tr("ui.profile.action.no_board")
        if getattr(b, "state", "idle") in ("starting", "stopping", "stop_unconfirmed"):
            return False, _tr("sensor.profile.host.board_busy")
        recording = getattr(b, "recorder", None) is not None or board_key in getattr(self.win, "_active_recording_drafts", {})
        capturing = getattr(b, "state", "idle") in ("capturing", "waiting_first")
        if not recording and not capturing:
            return True, ""
        if confirm:
            try:
                from PySide6.QtWidgets import QMessageBox
                text = (_tr("ui.profile.change.stop_confirm_recording") if recording
                        else _tr("ui.profile.change.stop_confirm_capture"))
                ans = QMessageBox.question(self.win, _tr("ui.profile.dialog.change.title"), text,
                                           QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
                if ans != QMessageBox.Yes:
                    return False, _tr("sensor.profile.host.stop_cancelled")
            except Exception:
                pass
        try:
            # 07: ending a recording only creates a pending draft and opens the save panel; it does not publish or send STOP itself.
            if board_key in getattr(self.win, "_active_recording_drafts", {}):
                self.win._finalize_active_recording(board_key, show_panel=True, reason="sensor change")
            elif getattr(b, "recorder", None) is not None:
                self.win.engine.stop_recording(board_key)
            if getattr(b, "state", "idle") in ("capturing", "waiting_first"):
                ok, msg = self.win.engine.stop_capture(board_key)
                if not ok:
                    return False, str(msg or _tr("sensor.profile.host.board_busy"))
        except Exception as exc:
            self.last_error = str(exc)
            return False, str(exc)
        try:
            self.win.refresh()
        except Exception:
            pass
        return True, ""

    def apply_temporary_tare(self, board_key: str, baseline_ohm, *, reason: str = "") -> tuple[bool, str]:
        b = self._board(board_key)
        if b is None:
            return False, _tr("ui.profile.action.no_board")
        try:
            b.temporary_tare = None if baseline_ohm is None else float(baseline_ohm)
            self._clear_caches(board_key, reason or "temporary_tare")
            return True, ""
        except Exception as exc:
            return False, str(exc)

    def current_resistances(self, board_key: str):
        """ZH: 当前帧原始电阻（传感器坐标，未扣线阻/R₀/tare）；无效/未测点为 None（供 12 线阻/R₀/调零对话框读取当前帧）。 EN: Raw current-frame resistances in sensor coordinates (no line-R/R0/tare subtraction); invalid/unused points are None (used by the 12 line-R/R0/tare dialog)."""
        b = self._board(board_key)
        if b is None or getattr(b, "latest_codes", None) is None:
            return None
        try:
            import numpy as _np
            geo = self.win._geometry_for_b(b)
            if geo is None:
                return None
            raw = _np.asarray(getattr(b, "latest_codes"), dtype=_np.uint16)
            rows = int(getattr(b, "rows", 0) or 0)
            cols = int(getattr(b, "cols", 0) or 0)
            if rows and cols and raw.size == rows * cols:
                raw = raw.reshape(rows, cols)
            ohms = geo.sensor_ohms(raw)
            out = {}
            for rr in range(int(geo.sensor_rows)):
                for cc in range(int(geo.sensor_cols)):
                    v = float(ohms[rr, cc])
                    out[(rr + 1, cc + 1)] = v if _np.isfinite(v) else None
            return out
        except Exception:
            return None

    def current_pressures(self, board_key: str):
        """ZH: 当前帧未调零曲线压力（供“从当前帧捕获调零”）：{(r,c): (kPa|None, ohm|None, reason)}；使用冻结档案快照的曲线但不应用 tare。 EN: Current-frame un-tared curve pressures for tare capture: {(r,c): (kPa|None, ohm|None, reason)}; uses the frozen profile snapshot curve without applying tare."""
        b = self._board(board_key)
        if b is None:
            return None
        try:
            cal = self.win.engine.calibrations.get(board_key)
        except Exception:
            cal = None
        if not cal:
            return None
        ohms = self.current_resistances(board_key)
        if ohms is None:
            return None
        from arrayreader import sensor_profiles as SP
        snap = getattr(b, "sensor_profile_snapshot", None)
        if not isinstance(snap, dict) or not snap or not snap.get("curve"):
            snap = {"curve": copy.deepcopy(cal), "resistance_only": False}
        out = {}
        for pt, ohm in ohms.items():
            if ohm is None:
                out[pt] = (None, None, "invalid")
                continue
            p, reason = SP.snapshot_pressure(snap, ohm, point=pt, apply_tare=False)
            out[pt] = (p, ohm, reason)
        return out

    def set_temporary_tare(self, board_key: str, tare, *, reason: str = "") -> tuple[bool, str]:
        """ZH: 保存完整临时调零文档（逐点/全局）；只影响派生压力与快照，不写设备、不改原始电阻/曲线/R₀；清派生缓存。 EN: Store the complete temporary-tare document (per-point/global); affects only derived pressure and snapshot; never writes the device or changes raw resistance/curve/R0; clears derived caches."""
        b = self._board(board_key)
        if b is None:
            return False, _tr("ui.profile.action.no_board")
        try:
            from arrayreader import sensor_profiles as SP
            doc = SP.normalize_tare(tare) if tare else SP.tare_inactive()
            b.temporary_tare = copy.deepcopy(doc)
            snap = getattr(b, "sensor_profile_snapshot", None)
            if isinstance(snap, Mapping) and snap:
                try:
                    new_snap = SP.refresh_snapshot_metadata(snap, tare=doc)
                    if isinstance(new_snap, Mapping):
                        b.sensor_profile_snapshot = new_snap
                except Exception:
                    pass
            self._clear_caches(board_key, reason or "temporary_tare")
            try:
                self._refresh_window(board_key)
            except Exception:
                pass
            return True, ""
        except Exception as exc:
            return False, str(exc)

    def notify(self, level: str, text: str) -> None:
        self._log({"error": "ERROR", "warn": "WARN", "ok": "INFO"}.get(level, "INFO"), str(text))

    def confirm(self, title: str, text: str) -> bool:
        try:
            from PySide6.QtWidgets import QMessageBox
            ans = QMessageBox.question(self.win, str(title), str(text),
                                       QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            return ans == QMessageBox.Yes
        except Exception:
            return False


def attach_profile_components(win, *, cache_clear_callback=None, meta_provider=None,
                              wiring_presets_provider=None, wiring_editor_callback=None):
    """ZH: lead 在 MainWindow 初始化中调用：确保 04 库/宿主存在，创建 12 档案宿主与可嵌入面板，并暴露
    recording 快照提供器。不修改主窗口；不自动采集、不写板。语言切换时调用 panel.retranslate_ui()；
    刷新/连接变化时调用 panel.sync()；窗口关闭前停止面板定时器（panel._timer.stop()）。
    EN: Lead calls this during MainWindow init: ensures the 04 library/host exists, creates the 12 profile host +
    embeddable panel and exposes the recording snapshot provider. No mainwindow edits, no auto capture/board write."""
    if not hasattr(win, "sensor_library"):
        attach_sensor_library(win)
    if not hasattr(win, "sensor_profile_host"):
        win.sensor_profile_host = MainWindowProfileHost(
            win, cache_clear_callback=cache_clear_callback, meta_provider=meta_provider,
            wiring_presets_provider=wiring_presets_provider, wiring_editor_callback=wiring_editor_callback)
    if not hasattr(win, "sensor_profile_panel"):
        win.sensor_profile_panel = SensorProfilePanel(win.sensor_library, win.sensor_profile_host)
    try:
        win.sensor_profile_manager = win.sensor_profile_panel.controller.manager
        win.sensor_profile_recording_provider = win.sensor_profile_manager.recording_snapshot_provider()
    except Exception:
        pass
    return win.sensor_profile_panel

