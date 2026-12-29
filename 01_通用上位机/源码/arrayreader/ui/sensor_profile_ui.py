"""ZH: 12 传感器档案与换片 UI 组件（独立可嵌入，不直接修改 MainWindow）：
    - ProfileController：封装 ProfileSessionManager 与宿主适配器，向组件发信号；
    - ProfilePromptBar：行内非阻塞“上次使用 S01 · 排线 1 · 曲线 v2 [沿用][更换][仅电阻]”与固定安装勾选/警告；
    - ProfileSelectorWidget：折叠行“传感器 样片 A · 排线 1 ▾ 详情”、搜索/短号直键、组合详情与高级折叠；
    - ChangeSensorDialog / NewSensorDialog / SensorProfilePanel：换片流程、新建样片流程与可嵌入面板。
    EN: 12 sensor profile & swap UI components (standalone/embeddable, never edits MainWindow directly):
    ProfileController wraps ProfileSessionManager + host adapter; inline non-blocking restore prompt with fixed-install opt-in;
    collapsible selector row with search/short-code entry, details and advanced fold; change/new sensor dialogs and panel.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any, Callable, Mapping

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog,
    QFormLayout, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QInputDialog,
    QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox,
    QPlainTextEdit, QPushButton, QRadioButton, QScrollArea, QSizePolicy,
    QSpinBox, QToolButton, QVBoxLayout, QWidget,
)

from arrayreader import calibration as calib
from arrayreader import sensor_library as SL
from arrayreader import sensor_profiles as SP
from arrayreader.i18n import tr as _i18n_tr


def _t(key: str, /, **params) -> str:
    return str(_i18n_tr(key, **params))


def _short(dev: SL.Device) -> str:
    return SL.device_short_code(dev)


def _dev_name(dev: SL.Device, *, duplicates: set[str] | None = None) -> str:
    "ZH: 重名时附加批次或短 ID，避免列表无法区分。 EN: Duplicate names carry batch or short ID so list entries stay distinguishable."""
    name = dev.name
    if duplicates and name.casefold() in duplicates:
        extra = dev.batch or _short(dev)
        return f"{name} · {extra}"
    return name


def _fmt_points(pts) -> str:
    s = f"{pts:.3f}".rstrip("0").rstrip(".")
    return s or "0"


def _basis_text(basis: str) -> str:
    return _t("ui.profile.value.basis." + (basis or SL.BASIS_LEGACY)) if (basis or SL.BASIS_LEGACY) in SL.BASIS_VALUES else str(basis)


# --------------------------------------------------------------------------- controller | ZH: 控制器
class ProfileController(QObject):
    """ZH: 把 ProfileSessionManager 适配为 Qt 信号/槽；所有业务状态在传感器库与本机状态中，UI 不直接改主窗口。 EN: Adapts ProfileSessionManager to Qt signals; state lives in the sensor library/local state, UI never edits the main window."""

    changed = Signal()
    promptChanged = Signal(str, object)
    statusChanged = Signal(str, str)
    message = Signal(str, str)
    applied = Signal(str, object)
    changeStarted = Signal(str, object)
    dialogRequested = Signal(str, object)

    def __init__(self, library: SL.SensorLibrary, host: SP.ProfileHostBase, parent=None):
        super().__init__(parent)
        self.library = library
        self.host = host
        self.manager = SP.ProfileSessionManager(library, host)
        self.manager.add_listener(self._on_event)
        self.last_message: tuple[str, str] = ("info", "")
        self._syncing = False

    # -- signals --------------------------------------------------------------
    def _on_event(self, ev: dict) -> None:
        key = str(ev.get("board_key") or "")
        etype = str(ev.get("type") or "")
        if etype == "prompt":
            self.promptChanged.emit(key, ev.get("prompt"))
        elif etype in ("applied", "auto_applied", "resistance_only", "unbound", "swap_declared", "status"):
            self.statusChanged.emit(key, self.manager.status_for(key).text())
        elif etype == "fixed_fallback":
            self._report("warn", str(ev.get("text") or ""))
        elif etype == "fixed_enabled":
            self._report("info", str(ev.get("warn") or ""))
        self.changed.emit()

    def _report(self, level: str, text: str) -> None:
        self.last_message = (level, text or "")
        if text:
            self.message.emit(level, text)
            try:
                self.host.notify(level, text)
            except Exception:
                pass

    # -- sync / target --------------------------------------------------------
    def sync(self) -> list[dict]:
        if self._syncing:
            return []
        self._syncing = True
        try:
            events = self.manager.sync_connections()
        finally:
            self._syncing = False
        key = self.active_key()
        if key:
            self.promptChanged.emit(key, self.manager.prompt_for(key))
            self.statusChanged.emit(key, self.manager.status_for(key).text())
        self.changed.emit()
        return events

    def active_key(self) -> str | None:
        try:
            key = self.host.active_board_key()
        except Exception:
            key = None
        if key:
            return str(key)
        targets = self.manager._targets()
        return targets[0].key if targets else None

    def active_target(self):
        key = self.active_key()
        return self.manager.target(key) if key else None

    def targets(self):
        return self.manager._targets()

    def prompt(self):
        key = self.active_key()
        return self.manager.prompt_for(key) if key else None

    def status(self):
        key = self.active_key()
        return self.manager.status_for(key) if key else SP.StatusInfo(mode="unbound")

    # -- profiles / search ----------------------------------------------------
    def duplicates(self) -> set[str]:
        counts: dict[str, int] = {}
        for dev in self.library.search_devices("", include_archived=False):
            key = dev.name.casefold()
            counts[key] = counts.get(key, 0) + 1
        return {k for k, v in counts.items() if v > 1}

    def profiles(self, query: str = "") -> list[SL.Device]:
        devs = self.library.search_devices(str(query or ""), include_archived=False)
        q = str(query or "").strip().casefold()
        if q:
            # direct short-code entry ranks first, even if it contains characters that split tokens
            devs.sort(key=lambda d: (0 if (_short(d).casefold() == q or d.short_code.casefold() == q) else 1,))
        return devs

    def resolve_short_code(self, text: str) -> SL.Device | None:
        return self.library.find_by_short_code(text)

    def combo_rows(self, query: str = "", target=None) -> list[dict]:
        "ZH: 搜索/短号入口的组合列表（含与当前板的兼容评估与重名消歧）。 EN: Combo rows for search/direct short-code entry (with current-board compatibility verdict and duplicate-name disambiguation)."""
        t = target if target is not None else self.active_target()
        dups = self.duplicates()
        rows = []
        for dev in self.profiles(query):
            combos = list(dev.combos)
            if not combos:
                combos = [None]
            for combo in combos:
                c = combo or {"combo_id": "", "name": "", "revision_id": "", "wiring": {}, "path": {},
                              "compensation": {}, "curve_basis": SL.BASIS_LEGACY}
                if t is not None:
                    verdict = SP.validate_combo(dev, c, t)
                else:
                    verdict = {"ok": False, "requires_review": False, "issues": [
                        {"code": "no_target", "severity": "block", "message": _t("ui.profile.no_target")}], "blocked": [], "reviews": []}
                rid = str(c.get("revision_id") or "")
                rev = dev.revision(rid) if rid else None
                rows.append({
                    "device": dev, "device_id": dev.device_id, "combo": c, "combo_id": str(c.get("combo_id") or ""),
                    "short_code": _short(dev), "name": dev.name,
                    "display_name": _dev_name(dev, duplicates=dups),
                    "combo_name": str(c.get("name") or ""),
                    "curve_version": rev.display_version if rev is not None else "",
                    "curve_label": (_t("ui.profile.curve.version", _0=rev.display_version) if rev is not None else _t("ui.profile.curve.resistance_only")),
                    "wiring": c.get("wiring") or {},
                    "wiring_label": SP.wiring_label(c.get("wiring") or {}),
                    "verdict": verdict, "ok": bool(verdict.get("ok")),
                    "requires_review": bool(verdict.get("requires_review")),
                    "has_combo": combo is not None,
                    "headline": self.row_headline(dev, c, duplicates=dups),
                })
        rows.sort(key=lambda r: (0 if (str(query or "").strip().casefold() in (r["short_code"].casefold(), r["device"].short_code.casefold())) else 1,
                                 0 if r["ok"] and not r["requires_review"] else (1 if r["ok"] else 2),
                                 r["short_code"], r["combo_name"]))
        return rows

    def row_headline(self, dev: SL.Device, combo: Mapping | None, *, duplicates: set[str] | None = None) -> str:
        c = combo or {}
        parts = [_short(dev), _dev_name(dev, duplicates=duplicates)]
        w = SP.wiring_label(c.get("wiring") or {})
        if w:
            parts.append(w)
        rid = str(c.get("revision_id") or "")
        rev = dev.revision(rid) if rid else None
        parts.append(rev.display_version if rev is not None else _t("ui.profile.curve.resistance_only"))
        return " · ".join(p for p in parts if p)

    def detail_lines(self, row: Mapping, target=None) -> list[str]:
        "ZH: 展开详情行：曲线版本、接线、补偿状态、上次核对；高级参数另折叠。 EN: Expanded detail lines: curve version, wiring, compensation status, last verified; advanced values stay folded."""
        dev: SL.Device = row["device"]
        c = row["combo"]
        verdict = row["verdict"]
        lines = []
        rev = dev.revision(str(c.get("revision_id") or "")) if c.get("revision_id") else None
        lines.append(_t("ui.profile.field.curve") + ": " + (
            _t("ui.profile.curve.version", _0=rev.display_version) + f" · {rev.n_points} pt · {rev.method.upper()}" if rev is not None
            else _t("ui.profile.value.curve_none")))
        lines.append(_t("ui.profile.field.wiring") + ": " + SP.wiring_label(c.get("wiring") or {}) +
                     " (" + self._source_text((c.get("wiring") or {}).get("source")) + ")")
        comp = c.get("compensation") or {}
        path = c.get("path") or {}
        if comp.get("enabled"):
            lines.append(_t("ui.profile.field.compensation") + ": " + _t("ui.profile.value.comp_enabled", _0=str(comp.get("model_id") or "?"), _1=str(comp.get("model_version") or "?")))
        else:
            lines.append(_t("ui.profile.field.compensation") + ": " + _t("ui.profile.value.comp_disabled"))
        lines.append(_t("ui.profile.field.path") + ": " + self._path_text(path))
        lines.append(_t("ui.profile.field.basis") + ": " + _basis_text(str(c.get("curve_basis") or SL.BASIS_LEGACY)))
        lines.append(_t("ui.profile.field.coordinate") + ": " + self._coord_text(str((c.get("wiring") or {}).get("coordinate_system") or "sensor")))
        verified = str((c.get("wiring") or {}).get("verified_utc") or "")
        lines.append(_t("ui.profile.detail.last_verified", _0=verified) if verified else _t("ui.profile.detail.not_verified"))
        if (c.get("wiring") or {}).get("adapter") or dev.adapter:
            lines.append(_t("ui.profile.field.adapter") + ": " + str((c.get("wiring") or {}).get("adapter") or dev.adapter))
        if row["combo_id"]:
            issues = verdict.get("issues") or []
            if issues:
                blocked = [i for i in issues if i.get("severity") == "block"]
                reviews = [i for i in issues if i.get("severity") == "review"]
                if blocked:
                    lines.append(_t("ui.profile.detail.blocked", _0="; ".join(str(i.get("message") or "") for i in blocked)))
                if reviews:
                    lines.append(_t("ui.profile.detail.issue", _0="; ".join(str(i.get("message") or "") for i in reviews)))
                if not blocked and not reviews:
                    lines.append(_t("ui.profile.detail.compatible"))
            else:
                lines.append(_t("ui.profile.detail.compatible"))
        return lines

    def advanced_lines(self, row: Mapping) -> list[str]:
        dev: SL.Device = row["device"]
        c = row["combo"]
        zl = dev.zero_load or {}
        lr = dev.line_resistances or {}
        path = c.get("path") or {}
        comps = path.get("components") or {}
        lines = []
        if zl.get("state") == "recorded":
            lines.append(_t("ui.profile.field.zero_load") + ": " + _t("ui.profile.value.zero_load_recorded", _0=len(zl.get("versions") or [])))
            for v in (zl.get("versions") or [])[-2:]:
                rng = v.get("range_ohm")
                rng_txt = (f"{_fmt_points(rng[0])}–{_fmt_points(rng[1])} Ω" if rng else "-")
                lines.append(f"  R₀ {v.get('label') or v.get('version_id')}: {rng_txt} · {v.get('applicability') or '-'}")
        else:
            lines.append(_t("ui.profile.field.zero_load") + ": " + _t("ui.profile.value.zero_load_unknown"))
        if lr.get("state") == "recorded":
            rows_txt = ", ".join(f"{e['line']}:{_fmt_points(e['ohm'])}Ω" for e in (lr.get("rows") or [])) or "-"
            cols_txt = ", ".join(f"{e['line']}:{_fmt_points(e['ohm'])}Ω" for e in (lr.get("cols") or [])) or "-"
            lines.append(_t("ui.profile.field.line_r") + ": " + _t("ui.profile.value.line_r_recorded"))
            lines.append(f"  R: {rows_txt}")
            lines.append(f"  C: {cols_txt}")
        else:
            lines.append(_t("ui.profile.field.line_r") + ": " + _t("ui.profile.value.line_r_unknown"))
        for key in ("cable_ohm", "adapter_ohm", "contact_ohm", "board_offset_ohm"):
            item = comps.get(key) or {}
            label = _t("ui.profile.path." + key)
            if item.get("state") == "measured":
                text = _t("ui.profile.value.measured_zero") if float(item.get("value_ohm") or 0) == 0 else _t("ui.profile.value.measured_path", _0=_fmt_points(item.get("value_ohm") or 0) + " Ω")
            else:
                text = _t("ui.profile.value.unknown_path")
            lines.append(f"  {label}: {text}")
        lines.append(_t("ui.profile.advanced.coordinate") + ": " + self._coord_text(str(path.get("coordinate_system") or "sensor")))
        return lines

    @staticmethod
    def _source_text(source) -> str:
        s = str(source or "default")
        if s in ("legacy_default",):
            return _t("ui.profile.value.source.legacy_default")
        if s == "preset":
            return _t("ui.profile.value.source.preset", _0="", _1="")
        if s == "manual":
            return _t("ui.profile.value.source.manual")
        if s == "swipe":
            return _t("ui.profile.value.source.swipe")
        return _t("ui.profile.value.source.default")

    @staticmethod
    def _coord_text(coord: str) -> str:
        return _t("ui.profile.value.coord." + (coord if coord in ("sensor", "board_channel") else "sensor"))

    @staticmethod
    def _path_text(path: Mapping) -> str:
        status = str(path.get("status") or "unknown")
        if status == "compensation_enabled":
            return _t("ui.profile.value.comp_enabled", _0="?", _1="?")
        if status == "measured":
            parts = []
            for key in ("cable_ohm", "adapter_ohm", "contact_ohm", "board_offset_ohm"):
                item = (path.get("components") or {}).get(key) or {}
                if item.get("state") == "measured":
                    parts.append(f"{_t('ui.profile.path.' + key)}={_fmt_points(item.get('value_ohm') or 0)}Ω")
            eq = path.get("equivalent_series_ohm")
            if eq is not None:
                parts.append(f"Σ={_fmt_points(eq)}Ω")
            return _t("ui.profile.value.measured_path", _0=", ".join(parts) or "0")
        return _t("ui.profile.value.unknown_path")

    # -- actions --------------------------------------------------------------
    def _confirm_review(self, outcome: SP.ApplyOutcome) -> bool:
        text = "\n".join(str(i.get("message") or "") for i in outcome.issues if i.get("message"))
        try:
            return bool(self.host.confirm(_t("ui.profile.prompt.review_title"), _t("ui.profile.prompt.review_body", _0=text)))
        except Exception:
            return False

    def use_prompt(self, *, fixed: bool = False, allow_review: bool = False) -> SP.ApplyOutcome:
        key = self.active_key()
        if not key:
            return SP.ApplyOutcome(ok=False, code="no_board", message=_t("ui.profile.action.no_board"))
        out = self.manager.use_prompt(key, fixed=fixed, allow_review=allow_review)
        if not out.ok and out.requires_review and not allow_review:
            if self._confirm_review(out):
                out = self.manager.use_prompt(key, fixed=fixed, allow_review=True)
        self._finish(out)
        return out

    def resistance_only(self) -> SP.ApplyOutcome:
        key = self.active_key()
        if not key:
            return SP.ApplyOutcome(ok=False, code="no_board", message=_t("ui.profile.action.no_board"))
        out = self.manager.resistance_only(key)
        self._finish(out)
        return out

    def change_sensor(self) -> SP.ChangeResult:
        key = self.active_key()
        if not key:
            return SP.ChangeResult(ok=False, code="no_board", message=_t("ui.profile.action.no_board"))
        res = self.manager.change_sensor(key)
        if not res.ok and res.message:
            self._report("warn", res.message)
        if res.ok:
            self.changeStarted.emit(key, res)
        self.changed.emit()
        return res

    def cancel_change(self) -> dict:
        key = self.active_key()
        return self.manager.cancel_change(key) if key else {"ok": False}

    def declare_swap(self) -> SP.ApplyOutcome:
        key = self.active_key()
        if not key:
            return SP.ApplyOutcome(ok=False, code="no_board", message=_t("ui.profile.action.no_board"))
        out = self.manager.declare_swap(key)
        self._finish(out)
        return out

    def apply_combo(self, device_id: str, combo_id: str, *, set_fixed: bool = False, allow_review: bool = False) -> SP.ApplyOutcome:
        key = self.active_key()
        if not key:
            return SP.ApplyOutcome(ok=False, code="no_board", message=_t("ui.profile.action.no_board"))
        out = self.manager.apply_combo(key, device_id, combo_id, set_fixed=set_fixed, allow_review=allow_review)
        if not out.ok and out.requires_review and not allow_review:
            if self._confirm_review(out):
                out = self.manager.apply_combo(key, device_id, combo_id, set_fixed=set_fixed, allow_review=True)
        self._finish(out)
        return out

    def unbind(self) -> SP.ApplyOutcome:
        key = self.active_key()
        if not key:
            return SP.ApplyOutcome(ok=False, code="no_board", message=_t("ui.profile.action.no_board"))
        out = self.manager.unbind(key)
        self._finish(out)
        return out

    def set_fixed(self, enabled: bool) -> SP.ApplyOutcome:
        key = self.active_key()
        if not key:
            return SP.ApplyOutcome(ok=False, code="no_board", message=_t("ui.profile.action.no_board"))
        out = self.manager.set_fixed(key, enabled)
        self._finish(out)
        return out

    def save_current_wiring(self, *, device_id: str | None = None, new_name: str = "", apply: bool = True) -> SP.ApplyOutcome:
        key = self.active_key()
        if not key:
            return SP.ApplyOutcome(ok=False, code="no_board", message=_t("ui.profile.action.no_board"))
        out = self.manager.save_current_wiring(key, device_id=device_id, new_name=new_name, apply=apply)
        self._finish(out)
        return out

    def new_profile_and_apply(self, **kwargs) -> SP.ApplyOutcome:
        key = self.active_key()
        if not key:
            return SP.ApplyOutcome(ok=False, code="no_board", message=_t("ui.profile.action.no_board"))
        out = self.manager.new_profile_and_apply(key, **kwargs)
        self._finish(out)
        return out

    def _finish(self, out) -> None:
        if out is None:
            return
        if getattr(out, "ok", False):
            self.applied.emit(getattr(out, "board_key", "") or self.active_key() or "", out)
        elif getattr(out, "message", ""):
            self._report("warn", out.message)
        self.changed.emit()

    def export_profile(self, device_id: str, path: str) -> Path | None:
        try:
            target = self.library.export_device(device_id, path)
            self._report("info", _t("ui.profile.action.export_ok", _0=str(target)))
            return target
        except Exception as exc:
            self._report("error", _t("ui.profile.action.failed", _0=str(exc)))
            return None

    def import_profile(self, path: str) -> dict:
        try:
            outcome = self.library.import_device_file(path, mode="new")
            dev = outcome.device
            self._report("info", _t("ui.profile.action.import_ok", _0=_short(dev) if dev is not None else ""))
            self.changed.emit()
            return {"ok": True, "status": outcome.status, "device_id": dev.device_id if dev is not None else "",
                    "message": _t("ui.profile.action.import_ok", _0=_short(dev) if dev is not None else "")}
        except Exception as exc:
            msg = _t("ui.profile.action.import_failed", _0=str(exc))
            self._report("error", msg)
            return {"ok": False, "status": "error", "message": msg}


# --------------------------------------------------------------------------- prompt bar | ZH: 行内沿用提示
class ProfilePromptBar(QFrame):
    """ZH: 行内、非阻塞的上电/重连提示：上次使用 S01 · 排线 1 · 曲线 v2 [沿用][更换][仅电阻]；固定安装默认不勾选并显示警告。 EN: Inline, non-blocking power-on/reconnect prompt; fixed install defaults off and shows its warning."""

    useRequested = Signal(bool)
    changeRequested = Signal()
    resistanceOnlyRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("profilePromptBar")
        self.setFrameShape(QFrame.StyledPanel)
        self.prompt = None
        self._build()
        self.clear()

    def _build(self):
        v = QVBoxLayout(self)
        v.setContentsMargins(8, 6, 8, 6)
        v.setSpacing(4)
        top = QHBoxLayout()
        self.headline = QLabel("")
        self.headline.setObjectName("summary")
        self.headline.setWordWrap(True)
        top.addWidget(self.headline, 1)
        self.use_btn = QPushButton("")
        self.use_btn.setObjectName("primary")
        self.use_btn.clicked.connect(lambda: self.useRequested.emit(self.fixed_check.isChecked()))
        self.change_btn = QPushButton("")
        self.change_btn.clicked.connect(self.changeRequested.emit)
        self.res_btn = QPushButton("")
        self.res_btn.clicked.connect(self.resistanceOnlyRequested.emit)
        top.addWidget(self.use_btn)
        top.addWidget(self.change_btn)
        top.addWidget(self.res_btn)
        v.addLayout(top)
        self.detail = QLabel("")
        self.detail.setObjectName("small")
        self.detail.setWordWrap(True)
        v.addWidget(self.detail)
        self.review_label = QLabel("")
        self.review_label.setObjectName("small")
        self.review_label.setWordWrap(True)
        self.review_label.setStyleSheet("color: #b45309;")
        v.addWidget(self.review_label)
        self.fixed_check = QCheckBox("")
        self.fixed_check.setObjectName("profileFixedCheck")
        self.fixed_check.toggled.connect(self._fixed_toggled)
        v.addWidget(self.fixed_check)
        self.fixed_warning = QLabel("")
        self.fixed_warning.setObjectName("small")
        self.fixed_warning.setWordWrap(True)
        self.fixed_warning.setStyleSheet("color: #b45309;")
        v.addWidget(self.fixed_warning)
        self._retranslate_static()

    def _retranslate_static(self):
        self.use_btn.setText(_t("ui.profile.prompt.use"))
        self.change_btn.setText(_t("ui.profile.prompt.change"))
        self.res_btn.setText(_t("ui.profile.prompt.resistance_only"))
        self.fixed_check.setText(_t("ui.profile.prompt.fixed_check"))
        if self.prompt is not None:
            self._apply_prompt(self.prompt)

    def _fixed_toggled(self, checked: bool):
        self.fixed_warning.setVisible(bool(checked) and self.fixed_check.isEnabled())

    def set_prompt(self, prompt: SP.ProfilePrompt | None):
        if prompt is None:
            self.prompt = None
            self.clear()
            return
        self.prompt = prompt
        self._apply_prompt(prompt)
        self.setVisible(True)

    def _apply_prompt(self, prompt: SP.ProfilePrompt):
        self.headline.setText(prompt.headline())
        self.detail.setText(prompt.detail())
        self.detail.setVisible(bool(prompt.detail()))
        review = prompt.review_text() if prompt.requires_review else ""
        self.review_label.setText((_t("ui.profile.prompt.review_hint") + ": " + review) if review else "")
        self.review_label.setVisible(bool(review) or prompt.requires_review)
        self.fixed_check.blockSignals(True)
        self.fixed_check.setChecked(False)
        self.fixed_check.setEnabled(bool(prompt.fixed_available and not prompt.legacy))
        self.fixed_check.setToolTip(_t("ui.profile.fixed.toggle_tip") if self.fixed_check.isEnabled()
                                    else (_t("ui.profile.prompt.fixed_legacy") if prompt.legacy else _t("ui.profile.prompt.fixed_unavailable")))
        self.fixed_check.blockSignals(False)
        self.fixed_warning.setText(_t("ui.profile.fixed.warning"))
        self.fixed_warning.setVisible(False)
        self.use_btn.setEnabled(bool(prompt.short_code))

    def clear(self):
        self.headline.setText("")
        self.detail.setText("")
        self.review_label.setText("")
        self.fixed_warning.setVisible(False)
        self.fixed_check.blockSignals(True)
        self.fixed_check.setChecked(False)
        self.fixed_check.blockSignals(False)
        self.setVisible(False)

    def retranslate_ui(self):
        self._retranslate_static()

    def fixed_checked(self) -> bool:
        return bool(self.fixed_check.isChecked())


# --------------------------------------------------------------------------- status chip | ZH: 状态栏指示
class ProfileStatusChip(QFrame):
    """ZH: 状态栏样片指示 + “更换”；固定自动沿用显示“S01 · 自动沿用 · 更换”。 EN: Status-bar sample indicator + “Change”; fixed auto shows “S01 · Auto · Change”."""

    changeRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("profileStatusChip")
        h = QHBoxLayout(self)
        h.setContentsMargins(6, 2, 6, 2)
        h.setSpacing(4)
        self.label = QLabel("")
        self.label.setObjectName("summary")
        self.change_btn = QPushButton("")
        self.change_btn.setObjectName("link")
        self.change_btn.setFlat(True)
        self.change_btn.clicked.connect(self.changeRequested.emit)
        h.addWidget(self.label)
        h.addWidget(self.change_btn)
        self.status = None
        self.retranslate_ui()

    def set_status(self, status: SP.StatusInfo | None):
        self.status = status
        if status is None:
            self.label.setText("")
            self.change_btn.setVisible(False)
            return
        text = status.text()
        self.label.setText(text)
        # For modes whose text already includes "· 更换", keep the whole text on the label and hide the link.
        show_link = status.mode in ("unbound", "manual")
        self.change_btn.setVisible(show_link)
        self.change_btn.setText(_t("ui.profile.prompt.change"))

    def text(self) -> str:
        return self.label.text() + (" " + self.change_btn.text() if self.change_btn.isVisible() else "")

    def retranslate_ui(self):
        self.change_btn.setText(_t("ui.profile.prompt.change"))
        if self.status is not None:
            self.set_status(self.status)


from pathlib import Path


# --------------------------------------------------------------------------- selector widget | ZH: 传感器选择器
class ProfileSelectorWidget(QWidget):
    """ZH: 折叠行“传感器 样片 A · 排线 1 ▾ 详情”+ 搜索/短号直键 + 组合详情（高级折叠）+ 新建/更换/存入当前接线/固定安装。 EN: Collapsible row “Sensor sample A · Wiring 1 ▾ Details” + search/direct short code + combo details with advanced fold + new/change/save-current-wiring/fixed install."""

    applied = Signal(object)
    message = Signal(str, str)
    changeRequested = Signal()

    def __init__(self, controller: ProfileController, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.expanded = False
        self._rows: list[dict] = []
        self._selected_index = -1
        self.change_dialog = None
        self._build()
        self.retranslate_ui()
        self.refresh()

    # -- construction ---------------------------------------------------------
    def _build(self):
        v = QVBoxLayout(self)
        v.setContentsMargins(4, 2, 4, 2)
        v.setSpacing(4)
        row = QHBoxLayout()
        self.title = QLabel("")
        self.title.setObjectName("heading")
        row.addWidget(self.title)
        self.summary_btn = QToolButton()
        self.summary_btn.setObjectName("profileSummaryButton")
        self.summary_btn.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.summary_btn.setPopupMode(QToolButton.DelayedPopup)
        self.summary_btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.summary_btn.setStyleSheet("QToolButton { border: none; text-align: left; }")
        self.summary_btn.clicked.connect(self.toggle_details)
        row.addWidget(self.summary_btn, 1)
        self.details_btn = QPushButton("")
        self.details_btn.setObjectName("link")
        self.details_btn.setFlat(True)
        self.details_btn.clicked.connect(self.toggle_details)
        row.addWidget(self.details_btn)
        self.change_btn = QPushButton("")
        self.change_btn.setObjectName("link")
        self.change_btn.setFlat(True)
        self.change_btn.clicked.connect(self.changeRequested.emit)
        row.addWidget(self.change_btn)
        # 12 baseline/tare entry is inserted into this header row by SensorProfilePanel so the sidebar
        # does not grow vertically (keeps the device tree usable at small window heights).
        self.header_row = row
        v.addLayout(row)
        tools = QHBoxLayout()
        self.new_btn = QPushButton("")
        self.new_btn.setObjectName("link")
        self.new_btn.setFlat(True)
        self.new_btn.clicked.connect(self.open_new_sensor)
        tools.addWidget(self.new_btn)
        self.save_current_btn = QPushButton("")
        self.save_current_btn.setObjectName("link")
        self.save_current_btn.setFlat(True)
        self.save_current_btn.clicked.connect(self.save_current_menu)
        tools.addWidget(self.save_current_btn)
        self.import_btn = QPushButton("")
        self.import_btn.setObjectName("link")
        self.import_btn.setFlat(True)
        self.import_btn.clicked.connect(self.import_profile_dialog)
        tools.addWidget(self.import_btn)
        self.export_btn = QPushButton("")
        self.export_btn.setObjectName("link")
        self.export_btn.setFlat(True)
        self.export_btn.clicked.connect(self.export_selected_dialog)
        tools.addWidget(self.export_btn)
        tools.addStretch(1)
        self.fixed_check = QCheckBox("")
        self.fixed_check.setObjectName("profileSelectorFixedCheck")
        self.fixed_check.clicked.connect(self._fixed_toggled)
        tools.addWidget(self.fixed_check)
        v.addLayout(tools)
        self.body = QWidget()
        bv = QVBoxLayout(self.body)
        bv.setContentsMargins(0, 0, 0, 0)
        bv.setSpacing(4)
        search_row = QHBoxLayout()
        self.search_edit = QLineEdit()
        self.search_edit.setObjectName("profileSearchEdit")
        self.search_edit.textChanged.connect(self._search_changed)
        self.search_edit.returnPressed.connect(self._search_enter)
        search_row.addWidget(self.search_edit, 1)
        self.search_btn = QPushButton("")
        self.search_btn.clicked.connect(self.run_search)
        search_row.addWidget(self.search_btn)
        bv.addLayout(search_row)
        self.result_list = QListWidget()
        self.result_list.setObjectName("profileResultList")
        self.result_list.setMaximumHeight(170)
        self.result_list.currentRowChanged.connect(self._row_selected)
        self.result_list.itemDoubleClicked.connect(lambda _item: self.apply_selected())
        bv.addWidget(self.result_list)
        self.empty_label = QLabel("")
        self.empty_label.setObjectName("small")
        bv.addWidget(self.empty_label)
        self.detail_title = QLabel("")
        self.detail_title.setObjectName("summary")
        self.detail_title.setWordWrap(True)
        bv.addWidget(self.detail_title)
        self.detail_label = QLabel("")
        self.detail_label.setObjectName("small")
        self.detail_label.setWordWrap(True)
        self.detail_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        bv.addWidget(self.detail_label)
        self.advanced_toggle = QToolButton()
        self.advanced_toggle.setObjectName("profileAdvancedToggle")
        self.advanced_toggle.setCheckable(True)
        self.advanced_toggle.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.advanced_toggle.setArrowType(Qt.RightArrow)
        self.advanced_toggle.toggled.connect(self._advanced_toggled)
        bv.addWidget(self.advanced_toggle)
        self.advanced_box = QWidget()
        av = QVBoxLayout(self.advanced_box)
        av.setContentsMargins(12, 0, 0, 0)
        self.advanced_label = QLabel("")
        self.advanced_label.setObjectName("small")
        self.advanced_label.setWordWrap(True)
        self.advanced_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        av.addWidget(self.advanced_label)
        self.advanced_notes = QLabel("")
        self.advanced_notes.setObjectName("small")
        self.advanced_notes.setWordWrap(True)
        av.addWidget(self.advanced_notes)
        self.advanced_box.setVisible(False)
        bv.addWidget(self.advanced_box)
        actions = QHBoxLayout()
        self.apply_btn = QPushButton("")
        self.apply_btn.setObjectName("primary")
        self.apply_btn.clicked.connect(self.apply_selected)
        actions.addWidget(self.apply_btn)
        self.unbind_btn = QPushButton("")
        self.unbind_btn.clicked.connect(self.unbind_active)
        actions.addWidget(self.unbind_btn)
        actions.addStretch(1)
        bv.addLayout(actions)
        self.message_label = QLabel("")
        self.message_label.setObjectName("small")
        self.message_label.setWordWrap(True)
        bv.addWidget(self.message_label)
        self.body.setVisible(False)
        v.addWidget(self.body)

    def _retranslate_static(self):
        self.title.setText(_t("ui.profile.title"))
        self.details_btn.setText(_t("ui.profile.details"))
        self.change_btn.setText(_t("ui.profile.change"))
        self.new_btn.setText(_t("ui.profile.new"))
        self.save_current_btn.setText(_t("ui.profile.save_current.menu"))
        self.save_current_btn.setToolTip(_t("ui.profile.save_current.tip"))
        self.import_btn.setText(_t("ui.profile.action.import"))
        self.export_btn.setText(_t("ui.profile.action.export"))
        self.fixed_check.setText(_t("ui.profile.fixed.toggle"))
        self.fixed_check.setToolTip(_t("ui.profile.fixed.toggle_tip"))
        self.search_edit.setPlaceholderText(_t("ui.profile.search.placeholder"))
        self.search_btn.setText(_t("ui.profile.search.button"))
        self.empty_label.setText(_t("ui.profile.search.empty"))
        self.advanced_toggle.setText(_t("ui.profile.advanced"))
        self.advanced_notes.setText(_t("ui.profile.advanced.r0_note") + "\n" + _t("ui.profile.advanced.line_note") + "\n" + _t("ui.profile.advanced.path_note") + "\n" + _t("ui.profile.advanced.basis_note"))
        self.apply_btn.setText(_t("ui.profile.apply"))
        self.unbind_btn.setText(_t("ui.profile.unbind"))

    def retranslate_ui(self):
        self._retranslate_static()
        self.refresh()

    # -- summary / fixed ------------------------------------------------------
    def _active_conn(self):
        key = self.controller.active_key()
        return self.controller.manager._conns.get(key) if key else None

    def refresh(self):
        target = self.controller.active_target()
        conn = self._active_conn()
        status = self.controller.status()
        if target is None:
            summary = _t("ui.profile.no_target")
        elif conn is not None and conn.active_short_code:
            summary = _t("ui.profile.row.summary", _0=conn.active_short_code,
                         _1=conn.active_short_code + (" " + conn.active_device_name if conn.active_device_name else ""),
                         _2=conn.active_wiring_label or _t("sensor.profile.wiring.default_name"))
            if conn.active_curve_version:
                summary += " · " + _t("ui.profile.curve.version", _0=conn.active_curve_version)
            else:
                summary += " · " + _t("ui.profile.curve.resistance_only")
        elif status.mode == "pending" and status.short_code:
            summary = _t("ui.profile.row.pending", _0=status.short_code)
        elif status.mode == "resistance_only":
            summary = _t("ui.profile.row.resistance_only")
        else:
            summary = _t("ui.profile.row.unbound")
        self.summary_btn.setText(summary + " ▾")
        self.summary_btn.setToolTip(_t("ui.profile.row.tip"))
        self.details_btn.setEnabled(True)
        self.change_btn.setEnabled(target is not None)
        self.new_btn.setEnabled(True)
        self.import_btn.setEnabled(True)
        self.fixed_check.blockSignals(True)
        self.fixed_check.setChecked(bool(conn is not None and conn.fixed_enabled))
        self.fixed_check.setEnabled(bool(target is not None and target.trusted and target.persistent()
                                         and conn is not None and conn.active_mode in ("combo", "legacy_combo")))
        self.fixed_check.blockSignals(False)
        can_save = bool(target is not None and conn is not None and (conn.active_wiring_label or target.active_wiring))
        self.save_current_btn.setEnabled(can_save)
        self.export_btn.setEnabled(bool(self._selected_row()))
        if self.expanded:
            self.refresh_rows()

    def _fixed_toggled(self, checked: bool):
        out = self.controller.set_fixed(bool(checked))
        if not out.ok:
            self.fixed_check.blockSignals(True)
            self.fixed_check.setChecked(not checked)
            self.fixed_check.blockSignals(False)
            self._set_message(str(out.message or ""), error=True)
        else:
            self._set_message(_t("ui.profile.fixed.warning") if checked else "", error=False)
        self.refresh()

    # -- expansion / search ---------------------------------------------------
    def toggle_details(self):
        self.expanded = not self.expanded
        self.body.setVisible(self.expanded)
        self.details_btn.setText(_t("ui.profile.collapse") if self.expanded else _t("ui.profile.details"))
        if self.expanded:
            self.refresh_rows()
        self.refresh()

    def _search_changed(self, _text: str):
        if self.expanded:
            self.refresh_rows()

    def _search_enter(self):
        self._search_enter_impl()

    def _search_enter_impl(self):
        text = self.search_edit.text().strip()
        if text and self.controller.resolve_short_code(text) is not None:
            self.select_short_code(text)
        elif self.expanded:
            self.run_search()

    def run_search(self):
        self.refresh_rows()
        if self._rows and self.result_list.currentRow() < 0:
            self.result_list.setCurrentRow(0)

    def select_short_code(self, code: str) -> dict | None:
        "ZH: 直接键入短号：定位到对应样片/组合并显示详情（不会绕过兼容校验自动应用）。 EN: Direct short-code entry: locates the profile/combo and shows details (never bypasses compatibility checks or auto-applies)."""
        self.search_edit.setText(code)
        self.refresh_rows()
        want = str(code or "").strip().casefold()
        for i, row in enumerate(self._rows):
            if row["short_code"].casefold() == want or row["device"].short_code.casefold() == want:
                self.result_list.setCurrentRow(i)
                return row
        return None

    def refresh_rows(self):
        target = self.controller.active_target()
        rows = self.controller.combo_rows(self.search_edit.text(), target)
        self._rows = rows
        self.result_list.blockSignals(True)
        self.result_list.clear()
        for row in rows:
            text = self._row_text(row)
            item = QListWidgetItem(text)
            item.setToolTip("\n".join(str(i.get("message") or "") for i in (row["verdict"].get("issues") or [])))
            self.result_list.addItem(item)
        self.result_list.blockSignals(False)
        self.empty_label.setVisible(not rows)
        if rows:
            keep = self._selected_index if 0 <= self._selected_index < len(rows) else 0
            if self._selected_row() is not None:
                cur = self._selected_row()
                for i, row in enumerate(rows):
                    if row["device_id"] == cur["device_id"] and row["combo_id"] == cur["combo_id"]:
                        keep = i
                        break
            self.result_list.setCurrentRow(keep)
            self._row_selected(keep)
        else:
            self._selected_index = -1
            self.detail_title.setText("")
            self.detail_label.setText("")
            self.advanced_label.setText("")
            self.apply_btn.setEnabled(False)
        self._update_action_buttons()

    def _row_text(self, row: Mapping) -> str:
        text = row["headline"]
        if not row["has_combo"]:
            return text + " — " + _t("ui.profile.list.no_combo")
        verdict = row["verdict"]
        if not verdict.get("ok"):
            msgs = [str(i.get("message") or "") for i in (verdict.get("issues") or []) if i.get("severity") == "block"]
            return text + " — " + _t("ui.profile.detail.incompatible") + (": " + msgs[0] if msgs else "")
        if verdict.get("requires_review"):
            return text + " — " + _t("ui.profile.prompt.review_hint")
        return text + " — " + _t("ui.profile.detail.compatible")

    def _selected_row(self) -> dict | None:
        row = self.result_list.currentRow()
        if 0 <= row < len(self._rows):
            return self._rows[row]
        return None

    def _row_selected(self, index: int):
        self._selected_index = index
        row = self._selected_row()
        if row is None:
            return
        target = self.controller.active_target()
        self.detail_title.setText(row["headline"])
        self.detail_label.setText("\n".join(self.controller.detail_lines(row, target)))
        self.advanced_label.setText("\n".join(self.controller.advanced_lines(row)))
        self._update_action_buttons()
        self.export_btn.setEnabled(True)

    def _advanced_toggled(self, checked: bool):
        self.advanced_box.setVisible(bool(checked))
        self.advanced_toggle.setArrowType(Qt.DownArrow if checked else Qt.RightArrow)

    def _update_action_buttons(self):
        row = self._selected_row()
        target = self.controller.active_target()
        self.apply_btn.setEnabled(bool(row is not None and target is not None and row["has_combo"]))
        self.unbind_btn.setEnabled(bool(target is not None))

    def _set_message(self, text: str, *, error: bool = False):
        self.message_label.setText(text or "")
        self.message_label.setStyleSheet("color: #b91c1c;" if error else "")
        self.message.emit("warn" if error else "info", text or "")

    # -- actions --------------------------------------------------------------
    def apply_selected(self):
        row = self._selected_row()
        if row is None:
            self._set_message(_t("ui.profile.list.empty"), error=True)
            return None
        if not row["has_combo"]:
            self._set_message(_t("ui.profile.list.no_combo"), error=True)
            return None
        out = self.controller.apply_combo(row["device_id"], row["combo_id"],
                                          set_fixed=self.fixed_check.isChecked())
        if out.ok:
            self._set_message(_t("ui.profile.action.applied", _0=row["short_code"]))
            self.applied.emit(out)
        else:
            self._set_message(str(out.message or ""), error=True)
        self.refresh()
        return out

    def unbind_active(self):
        target = self.controller.active_target()
        if target is None:
            self._set_message(_t("ui.profile.action.no_board"), error=True)
            return None
        if not self.controller.host.confirm(_t("ui.profile.unbind"), _t("ui.profile.unbind_confirm")):
            return None
        out = self.controller.unbind()
        self._set_message(str(out.message or ""), error=not out.ok)
        self.refresh()
        return out

    def save_current_to_active(self):
        conn = self._active_conn()
        if conn is None or not conn.active_device_id:
            self._set_message(_t("ui.profile.action.no_current_device"), error=True)
            return None
        out = self.controller.save_current_wiring(device_id=conn.active_device_id)
        self._set_message(str(out.message or "") or _t("ui.profile.save_current.saved"), error=not out.ok)
        self.refresh()
        return out

    def save_current_as_new(self, name: str):
        out = self.controller.save_current_wiring(device_id=None, new_name=name)
        self._set_message(str(out.message or "") or _t("ui.profile.save_current.saved"), error=not out.ok)
        self.refresh()
        return out

    def save_current_menu(self):
        menu = QMenu(self)
        act_cur = menu.addAction(_t("ui.profile.save_current.current"))
        act_new = menu.addAction(_t("ui.profile.save_current.new"))
        conn = self._active_conn()
        act_cur.setEnabled(bool(conn is not None and conn.active_device_id))
        chosen = menu.exec(self.save_current_btn.mapToGlobal(self.save_current_btn.rect().bottomLeft()))
        if chosen is act_cur:
            self.save_current_to_active()
        elif chosen is act_new:
            name, ok = QInputDialog.getText(self, _t("ui.profile.save_current.new_name_title"),
                                            _t("ui.profile.save_current.new_name_prompt"))
            if ok and name.strip():
                self.save_current_as_new(name.strip())

    def open_new_sensor(self, *, modal: bool = True):
        dlg = NewSensorDialog(self.controller, self)
        if modal:
            dlg.exec()
            self.refresh()
            return dlg
        dlg.show()
        self._new_dialog = dlg
        return dlg

    def start_change_flow(self, *, modal: bool = True):
        res = self.controller.change_sensor()
        if not res.ok:
            self._set_message(str(res.message or ""), error=True)
            self.refresh()
            return None
        dlg = ChangeSensorDialog(self.controller, self)
        if modal:
            dlg.exec()
            self.refresh()
            return dlg
        dlg.show()
        self.change_dialog = dlg
        self.refresh()
        return dlg

    def import_profile_dialog(self):
        path, _ = QFileDialog.getOpenFileName(self, _t("ui.profile.action.import"), "", "JSON (*.json)")
        if path:
            res = self.controller.import_profile(path)
            self._set_message(str(res.get("message") or ""), error=not res.get("ok"))
            self.refresh()

    def export_selected_dialog(self):
        row = self._selected_row()
        if row is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, _t("ui.profile.action.export"),
                                              f"{row['short_code']}_{row['name']}.json", "JSON (*.json)")
        if path:
            self.controller.export_profile(row["device_id"], path)


# --------------------------------------------------------------------------- change dialog | ZH: 更换传感器流程
class ChangeSensorDialog(QDialog):
    """ZH: 更换传感器流程：显示已停止/录制收尾提示；选择兼容组合并应用，或显式“仅电阻”，或声明已换片/解绑。取消在未声明/未应用时保留旧状态。 EN: Change-sensor flow: shows the stop/finalize note; applies a compatible combo, chooses Resistance only, or declares a swap/unbind. Cancel keeps old state only before any declaration/apply."""

    def __init__(self, controller: ProfileController, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.setObjectName("changeSensorDialog")
        self.setWindowTitle(_t("ui.profile.dialog.change.title"))
        self.resize(760, 600)
        self._rows: list[dict] = []
        self.outcome = None
        self.applied = False
        self.declared = False
        self._build()
        self.retranslate_ui()
        self.refresh_rows()

    def _build(self):
        v = QVBoxLayout(self)
        self.title = QLabel("")
        self.title.setObjectName("heading")
        v.addWidget(self.title)
        self.hint = QLabel("")
        self.hint.setObjectName("small")
        self.hint.setWordWrap(True)
        v.addWidget(self.hint)
        self.search_edit = QLineEdit()
        self.search_edit.textChanged.connect(self.refresh_rows)
        self.search_edit.returnPressed.connect(self._search_enter)
        v.addWidget(self.search_edit)
        self.list = QListWidget()
        self.list.setObjectName("changeSensorList")
        self.list.currentRowChanged.connect(self._row_selected)
        self.list.itemDoubleClicked.connect(lambda _item: self.apply_selected())
        v.addWidget(self.list, 1)
        self.empty_label = QLabel("")
        self.empty_label.setObjectName("small")
        v.addWidget(self.empty_label)
        self.detail_label = QLabel("")
        self.detail_label.setObjectName("small")
        self.detail_label.setWordWrap(True)
        v.addWidget(self.detail_label)
        self.message_label = QLabel("")
        self.message_label.setObjectName("small")
        self.message_label.setWordWrap(True)
        v.addWidget(self.message_label)
        btns = QHBoxLayout()
        self.apply_btn = QPushButton("")
        self.apply_btn.setObjectName("primary")
        self.apply_btn.clicked.connect(self.apply_selected)
        btns.addWidget(self.apply_btn)
        self.res_btn = QPushButton("")
        self.res_btn.clicked.connect(self.choose_resistance_only)
        btns.addWidget(self.res_btn)
        self.declare_btn = QPushButton("")
        self.declare_btn.clicked.connect(self.declare_swap)
        btns.addWidget(self.declare_btn)
        btns.addStretch(1)
        self.cancel_btn = QPushButton("")
        self.cancel_btn.clicked.connect(self.reject)
        btns.addWidget(self.cancel_btn)
        v.addLayout(btns)

    def retranslate_ui(self):
        self.setWindowTitle(_t("ui.profile.dialog.change.title"))
        self.title.setText(_t("ui.profile.dialog.change.title"))
        self.hint.setText(_t("ui.profile.dialog.change.hint"))
        self.search_edit.setPlaceholderText(_t("ui.profile.search.placeholder"))
        self.empty_label.setText(_t("ui.profile.search.empty"))
        self.apply_btn.setText(_t("ui.profile.dialog.change.apply"))
        self.res_btn.setText(_t("ui.profile.dialog.change.resistance_only"))
        self.declare_btn.setText(_t("ui.profile.dialog.change.declare"))
        self.cancel_btn.setText(_t("ui.profile.cancel"))

    def refresh_rows(self):
        target = self.controller.active_target()
        rows = self.controller.combo_rows(self.search_edit.text(), target)
        self._rows = rows
        self.list.blockSignals(True)
        self.list.clear()
        for row in rows:
            self.list.addItem(QListWidgetItem(self._row_text(row)))
        self.list.blockSignals(False)
        self.empty_label.setVisible(not rows)
        if rows:
            self.list.setCurrentRow(0)
            self._row_selected(0)
        else:
            self.detail_label.setText("")
            self.apply_btn.setEnabled(False)
        self._update_buttons()

    def _row_text(self, row: Mapping) -> str:
        text = row["headline"]
        if not row["has_combo"]:
            return text + " — " + _t("ui.profile.list.no_combo")
        v = row["verdict"]
        if not v.get("ok"):
            return text + " — " + _t("ui.profile.detail.incompatible")
        if v.get("requires_review"):
            return text + " — " + _t("ui.profile.prompt.review_hint")
        return text + " — " + _t("ui.profile.detail.compatible")

    def _selected_row(self):
        i = self.list.currentRow()
        return self._rows[i] if 0 <= i < len(self._rows) else None

    def _row_selected(self, index: int):
        row = self._selected_row()
        if row is None:
            return
        self.detail_label.setText("\n".join(self.controller.detail_lines(row, self.controller.active_target())))
        self._update_buttons()

    def _update_buttons(self):
        row = self._selected_row()
        self.apply_btn.setEnabled(bool(row is not None and row["has_combo"]))

    def _search_enter(self):
        text = self.search_edit.text().strip()
        if text and self.controller.resolve_short_code(text) is not None:
            self.select_short_code(text)

    def select_short_code(self, code: str):
        self.search_edit.setText(code)
        self.refresh_rows()
        want = str(code or "").strip().casefold()
        for i, row in enumerate(self._rows):
            if row["short_code"].casefold() == want:
                self.list.setCurrentRow(i)
                return row
        return None

    def _set_message(self, text: str, *, error: bool = False):
        self.message_label.setText(text or "")
        self.message_label.setStyleSheet("color: #b91c1c;" if error else "")

    def apply_selected(self):
        row = self._selected_row()
        if row is None:
            self._set_message(_t("ui.profile.search.empty"), error=True)
            return None
        if not row["has_combo"]:
            self._set_message(_t("ui.profile.list.no_combo"), error=True)
            return None
        out = self.controller.apply_combo(row["device_id"], row["combo_id"], set_fixed=False)
        self.outcome = out
        if out.ok:
            self.applied = True
            self._set_message(_t("ui.profile.action.applied", _0=row["short_code"]))
            self.accept()
        else:
            self._set_message(str(out.message or ""), error=True)
        return out

    def choose_resistance_only(self):
        out = self.controller.resistance_only()
        self.outcome = out
        if out.ok:
            self.applied = True
            self.accept()
        else:
            self._set_message(str(out.message or ""), error=True)
        return out

    def declare_swap(self):
        if not self.controller.host.confirm(_t("ui.profile.dialog.change.declare"),
                                            _t("ui.profile.dialog.change.declare_confirm")):
            return None
        out = self.controller.declare_swap()
        self.outcome = out
        if out.ok:
            self.declared = True
            self.accept()
        else:
            self._set_message(str(out.message or ""), error=True)
        return out

    def reject(self):
        if not self.applied and not self.declared:
            self.controller.cancel_change()
        super().reject()


# --------------------------------------------------------------------------- new sensor dialog | ZH: 新建样片流程
class NewSensorDialog(QDialog):
    """ZH: 新建传感器样片：仅名称+尺寸必填，尺寸从已选板预填；可仅电阻（跳过曲线与 R₀）；四条接线路线（默认/预设/手工/划线），最后“保存并应用到本板”一次确认。 EN: New sensor profile: only name+size required, size prefilled from the selected board; resistance-only allowed (skip curve/R0); four wiring routes (default/preset/manual/swipe); final “Save and apply to this board” is the single confirmation."""

    def __init__(self, controller: ProfileController, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.setObjectName("newSensorDialog")
        self.setWindowTitle(_t("ui.profile.dialog.new.title"))
        self.resize(760, 700)
        self._curve = None
        self._curve_path = ""
        self._wiring_ref = None
        self._wiring_route_done = ""
        self.outcome = None
        self._build()
        self.retranslate_ui()
        self._update_route_ui()
        self._target = self.controller.active_target()
        if self._target is not None:
            if self._target.rows:
                self.rows_spin.setValue(int(self._target.rows))
            if self._target.cols:
                self.cols_spin.setValue(int(self._target.cols))
            self._target_label.setText(_t("ui.profile.dialog.new.target", _0=self._target.label,
                                          _1=int(self._target.rows or 0), _2=int(self._target.cols or 0)))
        else:
            self._target_label.setText(_t("ui.profile.no_target"))

    def _build(self):
        outer = QVBoxLayout(self)
        self.title = QLabel("")
        self.title.setObjectName("heading")
        outer.addWidget(self.title)
        self.hint = QLabel("")
        self.hint.setObjectName("small")
        self.hint.setWordWrap(True)
        outer.addWidget(self.hint)
        self._target_label = QLabel("")
        self._target_label.setObjectName("small")
        outer.addWidget(self._target_label)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        form = QFormLayout(inner)
        form.setLabelAlignment(Qt.AlignRight)
        self.name_edit = QLineEdit()
        self.name_edit.textChanged.connect(self._update_buttons)
        form.addRow(_t("ui.profile.field.name") + " *", self.name_edit)
        size_row = QHBoxLayout()
        self.rows_spin = QSpinBox()
        self.rows_spin.setRange(1, 4096)
        self.rows_spin.setValue(12)
        self.cols_spin = QSpinBox()
        self.cols_spin.setRange(1, 4096)
        self.cols_spin.setValue(12)
        self.rows_spin.valueChanged.connect(self._dims_changed)
        self.cols_spin.valueChanged.connect(self._dims_changed)
        size_row.addWidget(self.rows_spin)
        size_row.addWidget(QLabel("×"))
        size_row.addWidget(self.cols_spin)
        size_row.addStretch(1)
        form.addRow(_t("ui.profile.field.rows") + " × " + _t("ui.profile.field.cols") + " *", size_row)
        self.short_edit = QLineEdit()
        self.short_edit.setPlaceholderText(_t("ui.profile.field.short_placeholder"))
        form.addRow(_t("ui.profile.field.short_code"), self.short_edit)
        self.model_edit = QLineEdit()
        form.addRow(_t("ui.profile.field.model"), self.model_edit)
        self.batch_edit = QLineEdit()
        form.addRow(_t("ui.profile.field.batch"), self.batch_edit)
        self.tags_edit = QLineEdit()
        form.addRow(_t("ui.profile.field.tags"), self.tags_edit)
        self.adapter_edit = QLineEdit()
        form.addRow(_t("ui.profile.field.adapter"), self.adapter_edit)
        self.notes_edit = QLineEdit()
        form.addRow(_t("ui.profile.field.notes"), self.notes_edit)
        # curve
        curve_row = QHBoxLayout()
        self.curve_skip_radio = QRadioButton("")
        self.curve_skip_radio.setChecked(True)
        self.curve_import_radio = QRadioButton("")
        self.curve_skip_radio.toggled.connect(self._update_buttons)
        curve_row.addWidget(self.curve_skip_radio)
        curve_row.addWidget(self.curve_import_radio)
        self.curve_import_btn = QPushButton("")
        self.curve_import_btn.clicked.connect(self.import_curve)
        curve_row.addWidget(self.curve_import_btn)
        curve_row.addStretch(1)
        form.addRow(_t("ui.profile.field.curve"), curve_row)
        self.curve_label = QLabel("")
        self.curve_label.setObjectName("small")
        self.curve_label.setWordWrap(True)
        form.addRow("", self.curve_label)
        # wiring route
        grp = QGroupBox("")
        self.wiring_group = grp
        gv = QVBoxLayout(grp)
        self.route_group = QButtonGroup(self)
        self.wi_default = QRadioButton("")
        self.wi_preset = QRadioButton("")
        self.wi_manual = QRadioButton("")
        self.wi_swipe = QRadioButton("")
        self.wi_default.setChecked(True)
        for i, rb in enumerate((self.wi_default, self.wi_preset, self.wi_manual, self.wi_swipe)):
            self.route_group.addButton(rb, i)
            rb.toggled.connect(self._update_route_ui)
            gv.addWidget(rb)
        preset_row = QHBoxLayout()
        preset_row.addSpacing(20)
        self.preset_combo = QComboBox()
        self.preset_combo.setMinimumWidth(240)
        preset_row.addWidget(self.preset_combo)
        preset_row.addStretch(1)
        gv.addLayout(preset_row)
        wiring_row = QHBoxLayout()
        wiring_row.addSpacing(20)
        self.wiring_btn = QPushButton("")
        self.wiring_btn.clicked.connect(self.open_wiring)
        wiring_row.addWidget(self.wiring_btn)
        self.wiring_status = QLabel("")
        self.wiring_status.setObjectName("small")
        self.wiring_status.setWordWrap(True)
        wiring_row.addWidget(self.wiring_status, 1)
        gv.addLayout(wiring_row)
        form.addRow(_t("ui.profile.field.wiring_route"), grp)
        # advanced (collapsed by default)
        self.advanced_toggle = QToolButton()
        self.advanced_toggle.setObjectName("newAdvancedToggle")
        self.advanced_toggle.setCheckable(True)
        self.advanced_toggle.setArrowType(Qt.RightArrow)
        self.advanced_toggle.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.advanced_toggle.toggled.connect(self._advanced_toggled)
        form.addRow("", self.advanced_toggle)
        self.advanced_box = QWidget()
        av = QVBoxLayout(self.advanced_box)
        av.setContentsMargins(20, 0, 0, 0)
        self.r0_check = QCheckBox("")
        self.r0_check.toggled.connect(self._update_buttons)
        av.addWidget(self.r0_check)
        r0_row = QHBoxLayout()
        self.r0_min = QDoubleSpinBox()
        self.r0_min.setRange(0.0, 1e9)
        self.r0_min.setDecimals(2)
        self.r0_min.setValue(0.0)
        self.r0_max = QDoubleSpinBox()
        self.r0_max.setRange(0.0, 1e9)
        self.r0_max.setDecimals(2)
        self.r0_max.setValue(0.0)
        r0_row.addWidget(QLabel("min"))
        r0_row.addWidget(self.r0_min)
        r0_row.addWidget(QLabel("max"))
        r0_row.addWidget(self.r0_max)
        r0_row.addStretch(1)
        av.addLayout(r0_row)
        self.adv_hint = QLabel("")
        self.adv_hint.setObjectName("small")
        self.adv_hint.setWordWrap(True)
        av.addWidget(self.adv_hint)
        self.advanced_box.setVisible(False)
        form.addRow("", self.advanced_box)
        scroll.setWidget(inner)
        outer.addWidget(scroll, 1)
        self.message_label = QLabel("")
        self.message_label.setObjectName("small")
        self.message_label.setWordWrap(True)
        outer.addWidget(self.message_label)
        btns = QHBoxLayout()
        btns.addStretch(1)
        self.cancel_btn = QPushButton("")
        self.cancel_btn.clicked.connect(self.reject)
        btns.addWidget(self.cancel_btn)
        self.save_btn = QPushButton("")
        self.save_btn.setObjectName("primary")
        self.save_btn.clicked.connect(self.save_and_apply)
        btns.addWidget(self.save_btn)
        outer.addLayout(btns)

    def retranslate_ui(self):
        self.setWindowTitle(_t("ui.profile.dialog.new.title"))
        self.title.setText(_t("ui.profile.dialog.new.title"))
        self.hint.setText(_t("ui.profile.dialog.new.hint"))
        self.curve_skip_radio.setText(_t("ui.profile.dialog.new.curve_skip"))
        self.curve_import_radio.setText(_t("ui.profile.dialog.new.curve_import"))
        self.curve_import_btn.setText(_t("ui.profile.dialog.new.choose_file"))
        self.wiring_group.setTitle(_t("ui.profile.dialog.new.wiring_group"))
        self.wi_default.setText(_t("ui.profile.dialog.new.wiring.default"))
        self.wi_preset.setText(_t("ui.profile.dialog.new.wiring.preset"))
        self.wi_manual.setText(_t("ui.profile.dialog.new.wiring.manual"))
        self.wi_swipe.setText(_t("ui.profile.dialog.new.wiring.swipe"))
        self.wiring_btn.setText(_t("ui.profile.dialog.new.wiring.pick"))
        self.advanced_toggle.setText(_t("ui.profile.dialog.new.advanced"))
        self.r0_check.setText(_t("ui.profile.dialog.new.r0_check"))
        self.adv_hint.setText(_t("ui.profile.advanced.r0_note"))
        self.save_btn.setText(_t("ui.profile.save_apply"))
        self.cancel_btn.setText(_t("ui.profile.cancel"))
        if self._curve is None:
            self.curve_label.setText(_t("ui.profile.dialog.new.curve_none"))
        self._refresh_presets()
        self._update_route_ui()

    def _refresh_presets(self):
        current = self.preset_combo.currentData()
        self.preset_combo.clear()
        try:
            presets = list(self.controller.host.wiring_presets() or [])
        except Exception:
            presets = []
        self._presets = presets
        for i, preset in enumerate(presets):
            if isinstance(preset, Mapping):
                label = str(preset.get("name") or preset.get("preset_id") or ("#" + str(i + 1)))
                ver = preset.get("version", preset.get("preset_version"))
                if ver not in (None, ""):
                    label += f" v{ver}"
                self.preset_combo.addItem(label, i)
        if self.preset_combo.count() == 0:
            self.preset_combo.addItem(_t("ui.profile.dialog.new.wiring.no_preset"), -1)
        if current not in (None, -1):
            idx = self.preset_combo.findData(current)
            if idx >= 0:
                self.preset_combo.setCurrentIndex(idx)

    def _advanced_toggled(self, checked: bool):
        self.advanced_box.setVisible(bool(checked))
        self.advanced_toggle.setArrowType(Qt.DownArrow if checked else Qt.RightArrow)

    def _dims_changed(self, *_a):
        # P1: 尺寸改变后旧接线引用若尺寸不符必须失效，避免取消重选后把上次 12×12 引用带进 9×9 新样片。
        # P1: when dimensions change, drop a wiring reference whose sensor size no longer matches so a cancelled re-pick can never carry an old 12×12 mapping into a 9×9 profile.
        try:
            if self._wiring_ref is not None:
                geom = SP.combo_geometry(None, {"wiring": self._wiring_ref, "geometry": self._wiring_ref.get("geometry") or {}})
                sr, sc = geom.get("sensor_rows"), geom.get("sensor_cols")
                if sr and sc and (int(sr) != int(self.rows_spin.value()) or int(sc) != int(self.cols_spin.value())):
                    self._wiring_ref = None
                    self._wiring_route_done = ""
        except Exception:
            pass
        self._update_route_ui()

    def _route(self) -> str:
        if self.wi_preset.isChecked():
            return "preset"
        if self.wi_manual.isChecked():
            return "manual"
        if self.wi_swipe.isChecked():
            return "swipe"
        return "default"

    def set_route(self, route: str):
        {"default": self.wi_default, "preset": self.wi_preset, "manual": self.wi_manual,
         "swipe": self.wi_swipe}.get(route, self.wi_default).setChecked(True)
        self._update_route_ui()

    def _update_route_ui(self):
        route = self._route()
        self.preset_combo.setEnabled(route == "preset")
        self.wiring_btn.setEnabled(route in ("manual", "swipe"))
        target = self._target if hasattr(self, "_target") else self.controller.active_target()
        rows = int(self.rows_spin.value())
        cols = int(self.cols_spin.value())
        if route == "default":
            if target is not None and (rows != int(target.rows or 0) or cols != int(target.cols or 0)):
                self.wiring_status.setText(_t("ui.profile.dialog.new.wiring.default_bad"))
            else:
                self.wiring_status.setText(_t("ui.profile.value.source.default"))
        elif route == "preset":
            if self.preset_combo.count() == 0 or self.preset_combo.currentData() in (None, -1):
                self.wiring_status.setText(_t("ui.profile.dialog.new.wiring.no_preset"))
            else:
                self.wiring_status.setText(self.preset_combo.currentText())
        else:
            if self._wiring_ref is not None and self._wiring_route_done == route:
                self.wiring_status.setText(self._wiring_status_text(route))
            else:
                self.wiring_status.setText(_t("ui.profile.dialog.new.wiring.not_done"))
        self._update_buttons()

    def _wiring_status_text(self, route: str) -> str:
        ref = self._wiring_ref or {}
        geom = SP.combo_geometry(None, {"wiring": ref, "geometry": ref.get("geometry") or {}})
        code = SP.wiring_label(ref)
        sr, sc = geom.get("sensor_rows"), geom.get("sensor_cols")
        extra = f" ({sr}×{sc})" if sr and sc else ""
        if route == "swipe":
            return _t("ui.profile.dialog.new.wiring.swipe_done", _0=code + extra)
        return _t("ui.profile.dialog.new.wiring.manual_done", _0=code + extra)

    def set_wiring_ref(self, ref: Mapping | None, *, route: str | None = None):
        "ZH: 供编辑器/测试注入已核对的接线引用；swipe 结果必须带 confirmed=true 才能生效。 EN: Inject a verified wiring ref (editor/tests); swipe results need confirmed=true before applying."""
        if ref is None:
            self._wiring_ref = None
            self._wiring_route_done = ""
            self._update_route_ui()
            return
        base = copy.deepcopy(dict(ref))
        mode = route or ("swipe" if ("confirmed" in base and not base.get("confirmed")) else "manual")
        if "snapshot" not in base and "source" not in base and "preset_id" not in base:
            geom = SP._geom_from_snapshot(base)
            base = SP.build_wiring_ref(base, name=SP.wiring_label({}), source=mode, geometry=geom,
                                       confirmed=(mode != "swipe"))
        else:
            base.setdefault("source", mode)
            base = SL._clean_wiring_ref(base)
        self._wiring_ref = base
        self._wiring_route_done = mode
        self.set_route(mode)
        self._update_route_ui()

    def open_wiring(self):
        route = self._route()
        if route not in ("manual", "swipe"):
            return None
        target = self.controller.active_target()
        key = self.controller.active_key()
        try:
            res = self.controller.host.open_wiring_editor(key or "", "swipe" if route == "swipe" else "manual",
                                                          sensor_rows=int(self.rows_spin.value()),
                                                          sensor_cols=int(self.cols_spin.value()))
        except Exception as exc:
            self._set_message(_t("ui.profile.action.failed", _0=str(exc)), error=True)
            return None
        if res is None:
            # P1: 取消/Esc/X/未点击“使用这份接线”/无已核对候选一律不产生新确认结果，也不改动本板活动配置。
            # P1: cancel/Esc/X/no explicit “Use this wiring”/no verified candidate yields no new confirmed result and never changes board configuration.
            self._set_message(_t("ui.profile.dialog.new.wiring.cancelled"), error=True)
            self._update_route_ui()
            return None
        self.set_wiring_ref(res, route=route)
        if route == "swipe" and self._wiring_ref and not self._wiring_ref.get("confirmed"):
            self._set_message(_t("ui.profile.dialog.new.wiring.swipe_need_confirm"), error=True)
        else:
            self._set_message("")
        return self._wiring_ref

    def import_curve(self):
        path, _ = QFileDialog.getOpenFileName(self, _t("ui.profile.dialog.new.curve_import"), "",
                                              "CSV/XLSX (*.csv *.xlsx *.xls)")
        if path:
            self.set_curve_file(path)

    def set_curve_file(self, path: str) -> bool:
        try:
            imp = calib.parse_calibration(path)
        except Exception as exc:
            self._set_message(_t("ui.profile.action.failed", _0=str(exc)), error=True)
            return False
        self._curve = imp.curve
        self._curve_path = str(path)
        self.curve_import_radio.setChecked(True)
        self.curve_label.setText(_t("ui.profile.dialog.new.curve_ok", _0=imp.curve.n))
        self._set_message("")
        self._update_buttons()
        return True

    def _wiring_ref_for_save(self):
        route = self._route()
        if route == "default":
            return SP.default_wiring_ref(source="default")
        if route == "preset":
            idx = self.preset_combo.currentData()
            presets = getattr(self, "_presets", [])
            if idx in (None, -1) or not isinstance(idx, int) or idx >= len(presets):
                return None
            preset = presets[idx]
            if not isinstance(preset, Mapping):
                return None
            snap = preset.get("mapping") or preset.get("snapshot") or preset.get("geometry") or {}
            geom = SP._geom_from_snapshot(snap)
            return SP.build_wiring_ref(snap, preset_id=str(preset.get("id") or preset.get("preset_id") or ""),
                                       preset_version=preset.get("version", preset.get("preset_version")),
                                       name=str(preset.get("name") or ""), source="preset",
                                       adapter=str(preset.get("adapter") or ""),
                                       verified_utc=str(preset.get("modified_utc") or ""),
                                       geometry=geom, confirmed=True)
        if self._wiring_ref is not None and self._wiring_route_done == route:
            return copy.deepcopy(self._wiring_ref)
        return None

    def _update_buttons(self, *_a):
        self.save_btn.setEnabled(bool(self.name_edit.text().strip()))

    def _set_message(self, text: str, *, error: bool = False):
        self.message_label.setText(text or "")
        self.message_label.setStyleSheet("color: #b91c1c;" if error else "")

    def values(self) -> dict:
        tags = [t.strip() for t in str(self.tags_edit.text() or "").replace("，", ",").split(",") if t.strip()]
        curve = self._curve if self.curve_import_radio.isChecked() else None
        if curve is None:
            curve = None
        zero_load = None
        if self.r0_check.isChecked():
            lo = float(self.r0_min.value())
            hi = float(self.r0_max.value())
            if hi < lo:
                lo, hi = hi, lo
            ver = SP.make_zero_load_version(range_ohm=[lo, hi], explicit=True,
                                            source="explicit_no_pressure_acquisition",
                                            applicability="user-confirmed no pressure in new-profile dialog")
            zero_load = {"versions": [ver], "active_version_id": ver["version_id"]}
        route = self._route()
        return {
            "name": self.name_edit.text().strip(),
            "rows": int(self.rows_spin.value()), "cols": int(self.cols_spin.value()),
            "short_code": self.short_edit.text().strip(), "model": self.model_edit.text().strip(),
            "batch": self.batch_edit.text().strip(), "tags": tags, "notes": self.notes_edit.text().strip(),
            "adapter": self.adapter_edit.text().strip(),
            "wiring": self._wiring_ref_for_save(), "wiring_source": route,
            "curve": curve, "zero_load": zero_load,
        }

    def save_and_apply(self):
        vals = self.values()
        if not vals["name"]:
            self._set_message(_t("ui.profile.dialog.new.name_required"), error=True)
            return None
        if self._route() in ("manual", "swipe") and vals["wiring"] is None:
            self._set_message(_t("ui.profile.dialog.new.wiring.not_done"), error=True)
            return None
        if self._route() == "preset" and vals["wiring"] is None:
            self._set_message(_t("ui.profile.dialog.new.wiring.no_preset"), error=True)
            return None
        if self._route() == "swipe" and (vals["wiring"] or {}).get("source") == "swipe" and not (vals["wiring"] or {}).get("confirmed"):
            self._set_message(_t("ui.profile.dialog.new.wiring.swipe_need_confirm"), error=True)
            return None
        out = self.controller.new_profile_and_apply(**vals)
        self.outcome = out
        if out.ok:
            self._set_message(_t("ui.profile.action.applied", _0=SP.SL.device_short_code(out.saved_profile) if out.saved_profile else ""))
            self.accept()
        elif out.saved_profile is not None:
            self._set_message(_t("ui.profile.dialog.new.saved_not_applied", _0=str(out.message or "")), error=True)
        else:
            self._set_message(str(out.message or _t("ui.profile.action.failed", _0=out.code)), error=True)
        return out


# --------------------------------------------------------------------------- embeddable panel | ZH: 可嵌入面板
class SensorProfilePanel(QWidget):
    """ZH: 可嵌入“采集设置/侧栏传感器行”的完整组件：折叠选择行 + 上电/重连行内提示 + 状态栏指示；宿主只提供 ProfileHostBase 实现。 EN: Complete embeddable component for capture settings/sidebar sensor row: selector row + inline power-on/reconnect prompt + status chip; host only implements ProfileHostBase."""

    applied = Signal(object)
    message = Signal(str, str)

    def __init__(self, library: SL.SensorLibrary, host: SP.ProfileHostBase, parent=None, *,
                 auto_sync: bool = True):
        super().__init__(parent)
        self.controller = ProfileController(library, host, self)
        self._build()
        self._timer = None
        if auto_sync:
            self._timer = QTimer(self)
            self._timer.setInterval(300)
            self._timer.timeout.connect(self.sync)
            self._timer.start()
        connect = self.controller
        connect.changed.connect(self._on_changed)
        connect.message.connect(self._on_message)
        self.prompt_bar.useRequested.connect(self._use_prompt)
        self.prompt_bar.changeRequested.connect(self.start_change_flow)
        self.prompt_bar.resistanceOnlyRequested.connect(self._resistance_only)
        self.selector.changeRequested.connect(self.start_change_flow)
        self.chip.changeRequested.connect(self.start_change_flow)
        self.selector.applied.connect(self.applied.emit)
        self.selector.message.connect(self._on_message)
        self.refresh()

    def _build(self):
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(4)
        self.selector = ProfileSelectorWidget(self.controller, self)
        v.addWidget(self.selector)
        self.prompt_bar = ProfilePromptBar(self)
        v.addWidget(self.prompt_bar)
        self.chip = ProfileStatusChip(self)
        v.addWidget(self.chip)
        self.status_label = self.chip.label
        # 12 用户入口：逐行/列线阻、R₀ 基线与临时调零（非模态；只改派生/记录，不写设备、不扣线阻）。
        # 12 user entry: per-row/col line resistance, R0 baseline and temporary tare (modeless; derived/record only, never writes the device or subtracts line R).
        self.baseline_btn = None
        try:
            from .profile_baseline_dialog import make_baseline_button
            self.baseline_btn = make_baseline_button(self.controller, self)
            # P1/12 layout: place the entry in the selector header row (width, not height) so the device tree
            # in the sidebar keeps its previous height and remains clickable with two boards.
            hr = getattr(self.selector, "header_row", None)
            if hr is not None:
                self.baseline_btn.setFlat(True)
                hr.addWidget(self.baseline_btn)
            else:
                v.addWidget(self.baseline_btn)
        except Exception:
            self.baseline_btn = None

    def _on_changed(self):
        self.refresh()

    def _on_message(self, level: str, text: str):
        self.message.emit(level, text)

    def sync(self):
        if not self.isVisible() and self._timer is not None:
            pass
        self.controller.sync()
        self.refresh()
        return self.controller

    def refresh(self):
        key = self.controller.active_key()
        prompt = self.controller.manager.prompt_for(key) if key else None
        self.prompt_bar.set_prompt(prompt)
        status = self.controller.status() if key else None
        self.chip.set_status(status)
        self.selector.refresh()

    def _use_prompt(self, fixed: bool):
        out = self.controller.use_prompt(fixed=bool(fixed))
        self.refresh()
        if out.ok:
            self.applied.emit(out)
        return out

    def _resistance_only(self):
        out = self.controller.resistance_only()
        self.refresh()
        if out.ok:
            self.applied.emit(out)
        return out

    def start_change_flow(self, *, modal: bool = True):
        return self.selector.start_change_flow(modal=modal)

    def open_new_sensor(self, *, modal: bool = True):
        return self.selector.open_new_sensor(modal=modal)

    def retranslate_ui(self):
        self.prompt_bar.retranslate_ui()
        self.chip.retranslate_ui()
        self.selector.retranslate_ui()
        btn = getattr(self, "baseline_btn", None)
        if btn is not None:
            try:
                btn.setText(_t("ui.profile.baseline.open_button"))
                btn.setToolTip(_t("ui.profile.baseline.open_tip"))
            except Exception:
                pass
            dlg = getattr(btn, "_baseline_dialog", None)
            if dlg is not None:
                try:
                    dlg.retranslate_ui()
                except Exception:
                    pass
        self.refresh()

    def fixed_check(self):
        return self.prompt_bar.fixed_check

