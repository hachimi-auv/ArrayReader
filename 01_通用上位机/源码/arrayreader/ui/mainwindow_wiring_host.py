"""ZH: 主窗口的端口接线映射宿主适配器（任务 10/10B/13）：把 Engine/BoardRecord 的当前状态提供给
WiringEditor，并把“应用到本板”、预设保存、划线向导与按压核对回接到主窗口。编辑器只读；只有用户确认后
才调用本模块的 apply_mapping，且绝不隐式 START/STOP、不修改旧记录。

EN: Main-window host adapter for the port wiring editor (tasks 10/10B/13): exposes Engine/BoardRecord
state to WiringEditor and routes Apply-to-board, preset saving, the swipe wizard and press checks back to
the window. The editor is read-only; apply_mapping runs only after explicit user confirmation and never
implicitly START/STOPs or rewrites old records."""
from __future__ import annotations

from typing import Any

import numpy as np

from .. import array_geometry as AG
from .. import wiring_map as WM
from ..i18n import tr as _tr
from .wiring_editor import PreviewFrame, WiringEditorHost, WiringTarget


def _mapping_from_board(b) -> WM.WiringMap | None:
    """ZH: 当前“配置/下一次 START 生效”的已应用映射（P0 单一来源）：编辑应用覆盖 > 活动档案接线 > 待生效快照 > 旧格式 active；不返回上一会话残留的旧快照。 EN: Currently configured / next-START mapping (single source, P0 repair): editor override > active profile wiring > pending snapshot > legacy active; never returns a stale previous-session snapshot."""
    if b is None:
        return None
    def _try(cand, *, list_of_lists=False):
        if isinstance(cand, WM.WiringMap):
            return cand
        if isinstance(cand, dict) and cand:
            try:
                return WM.WiringMap.from_snapshot(cand)
            except Exception:
                return None
        return None
    # 1) editor-applied override (pending or just applied)
    obj = getattr(b, "wiring_map_applied", None)
    for cand in (obj, getattr(b, "wiring_applied_snapshot", None)):
        got = _try(cand)
        # ZH: 恒等映射无需作为“已配置覆盖”返回；让编辑器按当前板卡事实重建身份基线。
        # EN: An identity mapping need not be returned as a configured override; let the editor rebuild identity from current board facts.
        if got is not None and not bool(getattr(got, "is_identity", False)):
            return got
    # 2) active profile configured wiring (identity profile => None, do not fall through to old active frame)
    profile = getattr(b, "sensor_profile_snapshot", None)
    if isinstance(profile, dict) and profile:
        ref = profile.get("wiring") if isinstance(profile.get("wiring"), dict) else {}
        for cand in (ref.get("snapshot"), ref.get("mapping"), profile.get("geometry")):
            got = _try(cand)
            if got is not None:
                return got
        return None
    # 3) pending snapshot; identity pending marker explicitly means no mapping
    pending = getattr(b, "wiring_pending", None)
    if isinstance(pending, dict) and pending:
        if str(pending.get("schema") or "") == "arrayreader.wiring.pending/1" and str(pending.get("kind") or "") == "identity":
            return None
        got = _try(pending)
        if got is not None:
            return got
    # 4) legacy: boards/tests that set wiring_active directly without profile/applied/pending
    ref = getattr(b, "sensor_wiring", None)
    if isinstance(ref, dict):
        for cand in (ref.get("snapshot"), ref.get("mapping")):
            got = _try(cand)
            if got is not None:
                return got
    got = _try(getattr(b, "wiring_active", None))
    # ZH: P0 起恒等会话也会冻结显式快照；它只是旧帧的显示快照，不是“已配置映射”。恒等映射不返回，
    # 让编辑器按当前板卡事实重建身份基线（避免用旧会话快照里简化的 board 信息覆盖 SIM32 协议 profile）。
    # EN: Since P0 identity sessions also freeze explicit snapshots; that is only the old-frame display snapshot,
    # not a configured mapping. Return None for identity so the editor rebuilds its identity baseline from the
    # current board facts (never letting a simplified board dict from an old session snapshot override SIM32 profile).
    if got is not None and not bool(getattr(got, "is_identity", False)):
        return got
    return None


def _snapshot_dict(mapping: WM.WiringMap | None) -> dict | None:
    if mapping is None:
        return None
    try:
        return mapping.snapshot()
    except Exception:
        return None


class MainWindowWiringHost(WiringEditorHost):
    "ZH: 主窗口宿主实现；持有预设库、目标列表、预览帧、应用回调和 10B 划线入口。 EN: Main-window host implementation; owns preset store, targets, preview frames, apply callback and the 10B swipe entry."

    def __init__(self, win, store=None):
        super().__init__(store=store)
        self.win = win

    # -- boards / target ------------------------------------------------------
    def _target_for(self, key: str) -> WiringTarget | None:
        win = self.win
        b = None
        try:
            b = win.engine.boards.get(key)
        except Exception:
            b = None
        if b is None:
            return None
        info = getattr(b, "info", None)
        try:
            label = str(win.engine.board_display(b))
        except Exception:
            label = str(key)
        rows = int(getattr(b, "rows", 0) or (getattr(info, "rows", 0) if info is not None else 0) or 12)
        cols = int(getattr(b, "cols", 0) or (getattr(info, "cols", 0) if info is not None else 0) or 12)
        model = getattr(b, "model", None)
        board_id = "L1" if model == 1 else ("SIM32" if model == 0xFF01 else "custom")
        applied = _mapping_from_board(b)
        sensor = win._sensor_size_for_b(b)
        srows = scols = None
        if applied is not None:
            srows, scols = int(applied.sensor_rows), int(applied.sensor_cols)
        elif sensor is not None:
            srows, scols = int(sensor[0]), int(sensor[1])
        snap = getattr(b, "sensor_profile_snapshot", None)
        prof = (snap or {}).get("profile") or {}
        combo = (snap or {}).get("combo") or {}
        bidir = getattr(info, "bidir", None) if info is not None else None
        # ZH: 编辑器核对的是“板卡协议 profile”（L1 无；SIM32=32x32_interleaved/1），必须取板卡事实而非 INFO 原始数字或传感器 device_id。
        # EN: The editor checks the board protocol profile (L1 none; SIM32=32x32_interleaved/1), which comes from board facts, never from raw INFO numbers or the sensor device id.
        proto_profile_id = proto_profile_rev = proto_map_id = None
        try:
            _facts = WM.board_facts_for_target({"board_id": board_id, "model": model, "rows": rows, "cols": cols})
            proto_profile_id = _facts.profile_id
            proto_profile_rev = _facts.profile_rev
            proto_map_id = _facts.map_id
        except Exception:
            proto_profile_id = (str(getattr(bidir, "profile_id", "") or "") or None)
            proto_profile_rev = (int(getattr(bidir, "profile_rev", 0) or 0) or None)
            proto_map_id = (int(getattr(bidir, "map_id", 0) or 0) or None)
        try:
            short_id = str(prof.get("short_code") or getattr(b, "sensor_profile_short", "") or "")
        except Exception:
            short_id = ""
        t = WiringTarget(
            key=key, label=label, board_id=board_id, model=model, rows=rows, cols=cols,
            revision=(getattr(info, "hw_revision", None) if info is not None else None),
            interfaces=(),
            profile_id=proto_profile_id,
            profile_rev=proto_profile_rev,
            map_id=proto_map_id,
            sensor_rows=srows, sensor_cols=scols, sensor_short_id=short_id,
            source=str(getattr(b, "source", "real") or "real"),
            uid_hex=str(getattr(b, "uid_hex", "") or ""),
            session_key=key,
            session_active=bool(getattr(getattr(b, "session", None), "active", False)),
            recording=bool(getattr(b, "recorder", None) is not None or
                           key in getattr(win, "_active_recording_drafts", {})),
            locked_reason=win._wiring_lock_reason(b),
            applied=applied,
            applied_preset_id=(str(getattr(applied, "mapping_id", "") or "") if applied is not None else ""),
            applied_preset_version=(int(getattr(applied, "mapping_version", 0) or 0) if applied is not None else 0),
            recommendation=self.sensor_recommendation_for(b, snap, prof, combo),
        )
        # Dynamic identity facts for the apply-time check (connection generation / captured session).
        try:
            t.boot = getattr(info, "boot", None) if info is not None else None
            t.info_serial = int(getattr(b, "info_serial", 0) or 0)
            s = getattr(b, "session", None)
            t.session_sid = int(s.sid) if (s is not None and getattr(s, "active", False)) else None
            t.uid_hex = str(getattr(b, "uid_hex", "") or "")
        except Exception:
            pass
        return t

    def sensor_recommendation_for(self, b, snap, prof, combo) -> dict:
        out = {}
        if prof:
            out.update({
                "sensor_id": str(prof.get("device_id") or ""),
                "sensor_device_id": str(prof.get("device_id") or ""),
                "sensor_short_id": str(prof.get("short_code") or ""),
                "revision": prof.get("profile_version"),
                "short_code": str(prof.get("short_code") or ""),
                "name": str(prof.get("name") or ""),
                "rows": prof.get("rows"), "cols": prof.get("cols"),
                "model": str(prof.get("model") or ""), "batch": str(prof.get("batch") or ""),
            })
        if combo:
            out["combo_id"] = str(combo.get("combo_id") or "")
            out["combo_name"] = str(combo.get("name") or "")
        return {k: v for k, v in out.items() if v not in (None, "")}

    def boards(self) -> list:
        out = []
        try:
            keys = list(self.win.engine.boards.keys())
        except Exception:
            keys = []
        for key in keys:
            t = self._target_for(key)
            if t is not None:
                out.append(t)
        return out

    def current_target_key(self) -> str | None:
        key = getattr(self.win, "selected_key", None)
        try:
            if key in self.win.engine.boards:
                return key
        except Exception:
            pass
        return None

    def template_boards(self) -> list:
        return [WM.L1_FACTS, WM.SIM32_FACTS]

    def preset_store(self) -> WM.WiringPresetStore:
        store = getattr(self.win, "wiring_preset_store", None)
        if store is None:
            store = WM.WiringPresetStore()
            try:
                self.win.wiring_preset_store = store
            except Exception:
                pass
        self._store = store
        return store

    # -- data providers -------------------------------------------------------
    def preview_frame(self, target):
        t = target if target is not None else self._target_for(self.current_target_key() or "")
        if t is None:
            return None
        b = self.win.engine.boards.get(t.key)
        if b is None:
            return None
        raw = getattr(b, "latest_codes", None)
        if raw is None:
            view = self.win._replay_view() if hasattr(self.win, "_replay_view") else None
            if view is not None:
                raw = view.get("codes")
        if raw is None:
            return None
        try:
            arr = np.array(raw, copy=True)
        except Exception:
            return None
        live = bool(getattr(getattr(b, "session", None), "active", False))
        return PreviewFrame(codes=arr, source=("live" if live else "frozen"),
                            label=(t.label + (" · " + _tr("ui.wiring.preview.live") if live
                                              else " · " + _tr("ui.wiring.preview.frozen"))))

    def applied_map(self, target):
        if target is not None and getattr(target, "applied", None) is not None:
            return target.applied
        t = target if target is not None else self._target_for(self.current_target_key() or "")
        if t is None:
            return None
        b = self.win.engine.boards.get(t.key)
        return _mapping_from_board(b)

    def press_check_provider(self, target):
        t = target if target is not None else self._target_for(self.current_target_key() or "")
        if t is None:
            return None
        b = self.win.engine.boards.get(t.key)
        if b is None or getattr(b, "latest_codes", None) is None:
            return None

        def provider():
            raw = getattr(b, "latest_codes", None)
            if raw is None:
                raise RuntimeError(_tr("ui.wiring.press.no_frame"))
            return np.array(raw, copy=True)

        return provider

    def gesture_available(self) -> bool:
        return callable(getattr(self.win, "_open_gesture_wizard", None))

    def open_gesture_wizard(self, editor, target):
        try:
            return self.win._open_gesture_wizard(target=target, editor=editor)
        except Exception as exc:
            self.notify("error", str(exc))
            return None

    # -- apply ----------------------------------------------------------------
    def apply_mapping(self, target, mapping, snapshot):
        try:
            return self.win._apply_wiring_mapping(target, mapping, snapshot)
        except Exception as exc:
            self.notify("error", type(exc).__name__ + ": " + str(exc))
            return False, str(exc)

    def notify(self, level, text):
        try:
            self.win._log({"error": "ERROR", "warn": "WARN", "ok": "INFO"}.get(str(level), "INFO"),
                          _tr("ui.wiring.title"), str(text))
        except Exception:
            pass

    def sensor_recommendation(self, target):
        if target is None:
            return {}
        return dict(getattr(target, "recommendation", {}) or {})



class NestedProfileWiringHost(MainWindowWiringHost):
    """ZH: 12 新建样片流程的嵌套接线宿主（修复 P1）：以新样片的目标尺寸展示编辑器；绝不把“应用到本板”写入当前板；
    取消/关闭不会改活动配置；只有显式“使用这份接线”才把独立草稿返回给新建样片对话框。
    EN: Nested wiring host for the 12 new-profile flow (P1 repair): shows the editor with the new sample's target size;
    “Apply to board” can never modify the current board; cancel/close changes nothing; only the explicit “Use this wiring”
    action returns an independent draft to the new-profile dialog."""

    def __init__(self, win, *, sensor_rows=None, sensor_cols=None):
        super().__init__(win)
        try:
            self._pick_sensor = (int(sensor_rows), int(sensor_cols)) if sensor_rows and sensor_cols else None
        except Exception:
            self._pick_sensor = None

    def _target_for(self, key: str):
        t = super()._target_for(key)
        if t is not None:
            if self._pick_sensor is not None:
                t.sensor_rows, t.sensor_cols = int(self._pick_sensor[0]), int(self._pick_sensor[1])
                if t.sensor_short_id == "":
                    t.sensor_short_id = ""
            # Nested selection starts from the independent draft supplied by the profile dialog, never the board's applied map.
            t.applied = None
            t.applied_preset_id = ""
            t.applied_preset_version = 0
            # Editing here is independent of board runtime locks; nothing is written to the board.
            t.recording = False
            t.locked_reason = ""
        return t

    def applied_map(self, target):
        return None

    def apply_mapping(self, target, mapping, snapshot):
        return False, str(_tr("ui.wiring.host.profile_nested_no_apply"))


__all__ = ["MainWindowWiringHost", "NestedProfileWiringHost", "_mapping_from_board", "_snapshot_dict"]
