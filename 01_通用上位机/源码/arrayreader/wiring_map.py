"""ZH: 端口接线映射模型与服务（10 + 13 小阵列适配）。纯 Python/NumPy，不依赖 Qt。
本模块区分四层：板卡事实（板型、原始尺寸、连接器与脚位/端口资料）→ 协议 DATA 坐标（板端逻辑矩阵 D，
固定 12x12/32x32 原始帧绝不改写）→ 传感器逻辑坐标（S；可小于板端，未接线不参与索引）→ 显示姿态
（仅视觉旋转/镜像，含逆变换，绝不影响导出编号）。映射服务被编辑器、10B 划线识别、回放、CSV 导出共用。

EN: Port wiring mapping model and services (10 + 13 small-array support). Pure Python/NumPy, no Qt.
Four layers are kept distinct: board facts (model, raw size, connector/pin/port data) -> protocol DATA
coordinates (board logical matrix D; raw 12x12/32x32 frames are never rewritten) -> sensor logical
coordinates (S; may be smaller than the board, unused lines are never indexed) -> display pose (visual
rotate/mirror only with inverse mapping; export numbering never changes). Shared by the editor, 10B
swipe recognition, replay and CSV export.

坐标约定 / Coordinate conventions
- 内部数组 row_to_sensor / col_to_sensor 全部零基；板端逻辑行 i -> 传感器行 row_to_sensor[i]。
- 轴互换（axis_swap=True）时传感器尺寸交换为 (used_cols, used_rows)：row_to_sensor 的值是传感器列号，
  col_to_sensor 的值是传感器行号（与 wiring_gesture.WiringCandidate 语义一致）。
- 公式：axis_swap=False 时 S[r2s[i], c2s[j]] = D[i, j]；axis_swap=True 时
  S[c2s[j], r2s[i]] = D[i, j]。未接（None）不参与任何索引，绝不使用 -1 索引。
- 序列化（快照/预设/CSV）一基；coordinate_base 字段显式声明；同时给出一基与零基派生数组并交叉校验。
"""
from __future__ import annotations

import copy
import csv
import io
import json
import math
import os
import re
import secrets
import sys
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import numpy as np

from .i18n import tr as _tr
from . import r16

# ---------------------------------------------------------------------------
# Stable schema / sentinel constants | ZH: 稳定 schema 与哨兵常量
# ---------------------------------------------------------------------------
SCHEMA_PRESET = "arrayreader.wiring.preset.v1"
SCHEMA_SNAPSHOT = "arrayreader.wiring.snapshot.v1"
SCHEMA_DRAFT = "arrayreader.wiring.draft.v1"
SCHEMA_CSV = "arrayreader.wiring.csv.v1"
SCHEMA_EXPORT = "arrayreader.wiring.export.v1"
COORDINATE_BASE_UI = 1
COORDINATE_BASE_INTERNAL = 0

UNDETERMINED = "undetermined"
LINE_MAPPED = "mapped"
LINE_UNUSED = "unused"
LINE_UNDETERMINED = "undetermined"

PIN_SOURCE_LOGICAL = "logical"
PIN_SOURCE_ELECTRICAL = "electrical_pin_order"
PIN_SOURCE_CUSTOM = "custom"
CHANNEL_SOURCE_LOGICAL = "board_logical"
CHANNEL_SOURCE_ELECTRICAL = "electrical_pin"

BOARD_L1 = "l1_v1_mini"
BOARD_SIM32 = "sim32_virtual"
BOARD_CUSTOM = "custom"

MAX_PRESETS = 500
MAX_PRESET_BYTES = 1_048_576
MAX_NAME_LEN = 120
MAX_NOTE_LEN = 4000
MAX_TAGS = 24
MAX_TAG_LEN = 40
MAX_WIRE_NAME_LEN = 64
MAX_LINES = 127
MAX_PASTE_CHARS = 20000

# ---------------------------------------------------------------------------
# Board facts | ZH: 板卡事实（协议端口/脚位资料只对核对的版本有效）
# ---------------------------------------------------------------------------
ROW_PINS_L1 = (5, 8, 7, 6, 1, 3, 4, 2, 10, 12, 11, 9)
COL_PINS_L1 = (5, 8, 7, 6, 11, 12, 10, 9, 1, 3, 4, 2)
P_ROWS_SIM32 = tuple(range(0, 64, 2))
P_COLS_SIM32 = tuple(range(1, 64, 2))
L1_REVISIONS = ("V1-mini",)
SIM32_REVISIONS = ("virtual",)
L1_PIN_SOURCE = (
    "03_板卡/L1/V1-mini/02_固件编写指南.md L32-45 (V1-mini): "
    "FPC2 row pins 5 8 7 6 1 3 4 2 10 12 11 9; "
    "FPC1 col pins 5 8 7 6 11 12 10 9 1 3 4 2; P numbers not declared -> blank"
)
SIM32_PIN_SOURCE = (
    "02_通信与协议/examples/profiles/32x32_interleaved.json + 05 §4: "
    "even P ports (0..62) are rows, odd P ports (1..63) are cols (0-based protocol ports)"
)


@dataclass(frozen=True)
class ConnectorFacts:
    """ZH: 一组板端通道的连接器资料；pins 为按板端逻辑 R1..Rn/C1..Cn 排列的电气脚号（一基），
    未核实时为空；p_ports 为协议 P 编号（零基），未声明时为 None，绝不猜测。
    EN: Connector facts for one board channel group; pins are 1-based electrical pin numbers ordered by
    board logical R1..Rn/C1..Cn (empty when unverified); p_ports are 0-based protocol P numbers or None
    when not declared (never guessed)."""
    name: str = ""
    role: str = "row"
    pins: tuple = ()
    p_ports: tuple = ()
    pin_known: bool = False
    p_known: bool = False
    qualified_revisions: tuple = ()
    source: str = ""

    def to_dict(self) -> dict:
        return {"name": self.name, "role": self.role, "pins": [int(v) for v in self.pins],
                "p_ports": [None if v is None else int(v) for v in self.p_ports],
                "pin_known": bool(self.pin_known), "p_known": bool(self.p_known),
                "qualified_revisions": list(self.qualified_revisions), "source": self.source}

    @classmethod
    def from_dict(cls, doc: Mapping) -> "ConnectorFacts":
        d = doc or {}
        pins = tuple(int(v) for v in (d.get("pins") or []))
        p_ports = tuple(None if v is None else int(v) for v in (d.get("p_ports") or []))
        return cls(name=str(d.get("name") or ""), role=str(d.get("role") or "row"),
                   pins=pins, p_ports=p_ports,
                   pin_known=bool(d.get("pin_known", bool(pins))),
                   p_known=bool(d.get("p_known", any(v is not None for v in p_ports))),
                   qualified_revisions=tuple(str(v) for v in (d.get("qualified_revisions") or [])),
                   source=str(d.get("source") or ""))


@dataclass(frozen=True)
class BoardFacts:
    """ZH: 板卡事实：板型、原始尺寸、接口定义与核对过的版本。原始帧始终是 rows x cols。
    EN: Board facts: model, raw size, interface definitions and verified revisions. Raw frames always
    have rows x cols points."""
    board_id: str = BOARD_CUSTOM
    label: str = "Custom"
    model: int | None = None
    rows: int = 0
    cols: int = 0
    interfaces: tuple = ()
    row_connector: ConnectorFacts = field(default_factory=lambda: ConnectorFacts(role="row"))
    col_connector: ConnectorFacts = field(default_factory=lambda: ConnectorFacts(role="col"))
    map_id: int | None = None
    profile_id: str | None = None
    profile_rev: int | None = None
    qualified_revisions: tuple = ()
    pin_source: str = ""
    bidirectional: bool = False
    can_apply_roles: bool = False
    notes: str = ""

    def to_dict(self) -> dict:
        return {
            "board_id": self.board_id, "label": self.label, "model": self.model,
            "rows": int(self.rows), "cols": int(self.cols), "interfaces": list(self.interfaces),
            "row_connector": self.row_connector.to_dict(), "col_connector": self.col_connector.to_dict(),
            "map_id": self.map_id, "profile_id": self.profile_id, "profile_rev": self.profile_rev,
            "qualified_revisions": list(self.qualified_revisions), "pin_source": self.pin_source,
            "bidirectional": bool(self.bidirectional), "can_apply_roles": bool(self.can_apply_roles),
            "notes": self.notes,
        }

    @classmethod
    def from_dict(cls, doc: Mapping) -> "BoardFacts":
        d = doc or {}
        return cls(
            board_id=str(d.get("board_id") or BOARD_CUSTOM), label=str(d.get("label") or "Custom"),
            model=None if d.get("model") is None else int(d.get("model")),
            rows=int(d.get("rows") or 0), cols=int(d.get("cols") or 0),
            interfaces=tuple(str(v) for v in (d.get("interfaces") or [])),
            row_connector=ConnectorFacts.from_dict(d.get("row_connector") or {"role": "row"}),
            col_connector=ConnectorFacts.from_dict(d.get("col_connector") or {"role": "col"}),
            map_id=None if d.get("map_id") is None else int(d.get("map_id")),
            profile_id=(str(d.get("profile_id")) if d.get("profile_id") is not None else None),
            profile_rev=None if d.get("profile_rev") is None else int(d.get("profile_rev")),
            qualified_revisions=tuple(str(v) for v in (d.get("qualified_revisions") or [])),
            pin_source=str(d.get("pin_source") or ""),
            bidirectional=bool(d.get("bidirectional", False)),
            can_apply_roles=bool(d.get("can_apply_roles", False)),
            notes=str(d.get("notes") or ""),
        )

    def connector(self, group: str) -> ConnectorFacts:
        return self.row_connector if group == "row" else self.col_connector

    def dim(self, group: str) -> int:
        return int(self.rows if group == "row" else self.cols)

    @property
    def has_full_pin_facts(self) -> bool:
        return (self.row_connector.pin_known and self.col_connector.pin_known
                and len(self.row_connector.pins) == self.rows and len(self.col_connector.pins) == self.cols
                and sorted(self.row_connector.pins) == list(range(1, self.rows + 1))
                and sorted(self.col_connector.pins) == list(range(1, self.cols + 1)))

    def revision_qualified(self, revision: str | None) -> bool:
        if not revision:
            return False
        return str(revision) in self.qualified_revisions


def _make_l1_facts() -> BoardFacts:
    row_conn = ConnectorFacts(
        name="FPC2", role="row", pins=ROW_PINS_L1, p_ports=tuple([None] * 12), pin_known=True,
        p_known=False, qualified_revisions=L1_REVISIONS, source=L1_PIN_SOURCE)
    col_conn = ConnectorFacts(
        name="FPC1", role="col", pins=COL_PINS_L1, p_ports=tuple([None] * 12), pin_known=True,
        p_known=False, qualified_revisions=L1_REVISIONS, source=L1_PIN_SOURCE)
    return BoardFacts(
        board_id=BOARD_L1, label="L1 V1-mini", model=1, rows=12, cols=12,
        interfaces=("FPC1", "FPC2"), row_connector=row_conn, col_connector=col_conn,
        map_id=1, profile_id=None, profile_rev=None, qualified_revisions=L1_REVISIONS,
        pin_source=L1_PIN_SOURCE, bidirectional=False, can_apply_roles=False,
        notes=("ZH: 固定 12 驱动 / 12 接收，行脚在 FPC2、列脚在 FPC1；P 编号未声明，保持空白。"
               "EN: Fixed 12 drivers / 12 receivers; row pins on FPC2, column pins on FPC1; "
               "P numbers are not declared and stay blank."))


def _make_sim32_facts() -> BoardFacts:
    row_conn = ConnectorFacts(
        name="P", role="row", pins=(), p_ports=P_ROWS_SIM32, pin_known=False, p_known=True,
        qualified_revisions=SIM32_REVISIONS, source=SIM32_PIN_SOURCE)
    col_conn = ConnectorFacts(
        name="P", role="col", pins=(), p_ports=P_COLS_SIM32, pin_known=False, p_known=True,
        qualified_revisions=SIM32_REVISIONS, source=SIM32_PIN_SOURCE)
    return BoardFacts(
        board_id=BOARD_SIM32, label="SIM-32 virtual", model=0xFF01, rows=32, cols=32,
        interfaces=("P0-P63",), row_connector=row_conn, col_connector=col_conn,
        map_id=1, profile_id="32x32_interleaved", profile_rev=1, qualified_revisions=SIM32_REVISIONS,
        pin_source=SIM32_PIN_SOURCE, bidirectional=True, can_apply_roles=False,
        notes=("ZH: 模拟 32x32：偶数 P 为行、奇数 P 为列（协议零基）；FWD/REV DATA 已按协议归位。"
               "EN: Simulated 32x32: even P are rows, odd P are columns (0-based protocol ports); "
               "FWD/REV DATA is already normalized by the protocol."))


L1_FACTS = _make_l1_facts()
SIM32_FACTS = _make_sim32_facts()
BOARD_REGISTRY: dict[str, BoardFacts] = {BOARD_L1: L1_FACTS, BOARD_SIM32: SIM32_FACTS}
BOARD_ALIASES = {
    "l1": BOARD_L1, "l1_v1_mini": BOARD_L1, "l1-12": BOARD_L1, "v1-mini": BOARD_L1, "l1v1mini": BOARD_L1,
    "sim32": BOARD_SIM32, "sim32_virtual": BOARD_SIM32, "sim-32": BOARD_SIM32, "sim32virtual": BOARD_SIM32,
}


def custom_board(rows: int, cols: int, *, board_id: str = BOARD_CUSTOM, label: str = "Custom",
                 interfaces: tuple = (), row_pins: Sequence | None = None,
                 col_pins: Sequence | None = None, row_p_ports: Sequence | None = None,
                 col_p_ports: Sequence | None = None, qualified_revisions: tuple = (),
                 pin_source: str = "", profile_id: str | None = None, profile_rev: int | None = None,
                 model: int | None = None, map_id: int | None = 1) -> BoardFacts:
    "ZH: 构造自定义板卡事实（测试/未来板型）；未提供的脚位/P 端口保持未知，不猜测。 EN: Build custom board facts (tests/future boards); missing pin/P data stays unknown, never guessed."
    rows, cols = int(rows), int(cols)
    if not (1 <= rows <= MAX_LINES and 1 <= cols <= MAX_LINES):
        raise WiringError("capacity_exceeded", f"board size must be 1..{MAX_LINES}")
    rp = tuple(int(v) for v in (row_pins or ()))
    cp = tuple(int(v) for v in (col_pins or ()))
    rpp = tuple(None if v is None else int(v) for v in (row_p_ports or ()))
    cpp = tuple(None if v is None else int(v) for v in (col_p_ports or ()))
    rc = ConnectorFacts(name="FPC2" if rp else "P", role="row", pins=rp, p_ports=rpp,
                        pin_known=bool(rp), p_known=any(v is not None for v in rpp),
                        qualified_revisions=tuple(qualified_revisions), source=pin_source)
    cc = ConnectorFacts(name="FPC1" if cp else "P", role="col", pins=cp, p_ports=cpp,
                        pin_known=bool(cp), p_known=any(v is not None for v in cpp),
                        qualified_revisions=tuple(qualified_revisions), source=pin_source)
    return BoardFacts(board_id=str(board_id), label=str(label), model=model, rows=rows, cols=cols,
                      interfaces=tuple(interfaces), row_connector=rc, col_connector=cc, map_id=map_id,
                      profile_id=profile_id, profile_rev=profile_rev,
                      qualified_revisions=tuple(qualified_revisions), pin_source=pin_source)


def resolve_board_facts(board: Any, *, rows: int | None = None, cols: int | None = None) -> BoardFacts:
    "ZH: 将 ID/别名/字典/对象解析为 BoardFacts；无法识别的板型按显式尺寸构造未知脚位事实。 EN: Resolve an id/alias/dict/object to BoardFacts; unknown boards use explicit dimensions with unknown pins."
    if isinstance(board, BoardFacts):
        return board
    if isinstance(board, str):
        key = board.strip()
        bid = BOARD_ALIASES.get(key.lower(), key)
        if bid in BOARD_REGISTRY:
            return BOARD_REGISTRY[bid]
        if rows and cols:
            return custom_board(rows, cols, board_id=bid)
        raise WiringError("unknown_board", f"unknown board facts: {board}")
    if isinstance(board, Mapping):
        d = board
        bid = str(d.get("board_id") or d.get("id") or "")
        if bid in BOARD_REGISTRY and not d.get("row_connector"):
            base = BOARD_REGISTRY[bid]
            r = int(d.get("rows") or base.rows)
            c = int(d.get("cols") or base.cols)
            if (r, c) == (base.rows, base.cols):
                return base
            return custom_board(r, c, board_id=bid, label=base.label, model=base.model,
                                interfaces=base.interfaces, qualified_revisions=base.qualified_revisions,
                                pin_source=base.pin_source, profile_id=base.profile_id,
                                profile_rev=base.profile_rev, map_id=base.map_id)
        if d.get("row_connector") and d.get("col_connector"):
            return BoardFacts.from_dict(d)
        r = int(d.get("rows") or d.get("board_rows") or rows or 0)
        c = int(d.get("cols") or d.get("board_cols") or cols or 0)
        if r and c:
            return custom_board(r, c, board_id=bid or BOARD_CUSTOM,
                                label=str(d.get("label") or "Custom"),
                                model=None if d.get("model") is None else int(d.get("model")),
                                interfaces=tuple(d.get("interfaces") or ()),
                                profile_id=d.get("profile_id"),
                                profile_rev=None if d.get("profile_rev") is None else int(d["profile_rev"]),
                                qualified_revisions=tuple(d.get("qualified_revisions") or ()),
                                pin_source=str(d.get("pin_source") or ""),
                                map_id=None if d.get("map_id") is None else int(d["map_id"]))
        raise WiringError("unknown_board", f"cannot resolve board facts: {d!r}")
    if board is None:
        raise WiringError("unknown_board", "board facts are required")
    for attr in ("board_id", "rows", "cols", "model", "row_connector", "col_connector"):
        if hasattr(board, attr):
            return resolve_board_facts({k: getattr(board, k) for k in
                                        ("board_id", "rows", "cols", "model", "row_connector", "col_connector",
                                         "interfaces", "map_id", "profile_id", "profile_rev",
                                         "qualified_revisions", "pin_source") if hasattr(board, k)})
    raise WiringError("unknown_board", f"cannot resolve board facts: {board!r}")


def board_facts_for_target(target: Any, *, rows: int | None = None, cols: int | None = None) -> BoardFacts:
    "ZH: 从宿主板卡目标（engine BoardRecord / 目标字典）解析板卡事实；按板型、尺寸与修订核对。 EN: Resolve board facts from a host target (engine BoardRecord / target dict), checking board model, size and revision."
    if isinstance(target, BoardFacts):
        return target
    if target is None:
        raise WiringError("unknown_board", "no target board")
    if isinstance(target, Mapping):
        d = dict(target)
        bid = d.get("board_id")
        model = d.get("model")
        r = int(d.get("rows") or rows or 0)
        c = int(d.get("cols") or cols or 0)
        if not bid:
            if model == 1:
                bid = BOARD_L1
            elif model == 0xFF01:
                bid = BOARD_SIM32
        base = BOARD_REGISTRY.get(BOARD_ALIASES.get(str(bid).lower(), str(bid or "")))
        if base is not None and (not r or (r, c) == (base.rows, base.cols)):
            facts = base
        elif base is not None:
            facts = custom_board(r, c, board_id=base.board_id, label=base.label, model=base.model,
                                 interfaces=base.interfaces, qualified_revisions=base.qualified_revisions,
                                 pin_source=base.pin_source, profile_id=base.profile_id,
                                 profile_rev=base.profile_rev, map_id=base.map_id)
        elif r and c:
            facts = custom_board(r, c, board_id=str(bid or BOARD_CUSTOM), label=str(d.get("label") or "Custom"),
                                 model=None if model is None else int(model),
                                 interfaces=tuple(d.get("interfaces") or ()),
                                 profile_id=d.get("profile_id"),
                                 profile_rev=None if d.get("profile_rev") is None else int(d["profile_rev"]),
                                 qualified_revisions=tuple(d.get("qualified_revisions") or ()),
                                 pin_source=str(d.get("pin_source") or ""))
        else:
            raise WiringError("unknown_board", "target lacks board id and dimensions")
        return replace(facts, interfaces=tuple(d.get("interfaces") or facts.interfaces) or facts.interfaces)
    # Engine BoardRecord-like object | ZH: 类 engine BoardRecord 对象
    d = {}
    for attr in ("board_id", "model", "rows", "cols", "interfaces", "profile_id", "profile_rev",
                 "qualified_revisions", "pin_source", "label"):
        if hasattr(target, attr):
            val = getattr(target, attr)
            if not callable(val):
                d[attr] = val
    if not d.get("board_id"):
        model = d.get("model")
        source = str(getattr(target, "source", "") or "")
        if model == 1:
            d["board_id"] = BOARD_L1
        elif model == 0xFF01 or source == "sim":
            d["board_id"] = BOARD_SIM32
    if not d.get("rows") or not d.get("cols"):
        info = getattr(target, "info", None)
        if info is None:
            infos = getattr(target, "infos", None) or {}
            if isinstance(infos, Mapping) and infos:
                info = next(iter(infos.values()))
        if info is not None:
            d.setdefault("rows", getattr(info, "rows", None))
            d.setdefault("cols", getattr(info, "cols", None))
            d.setdefault("hw_revision", getattr(info, "hw_revision", None))
            d.setdefault("map_id", getattr(info, "map_id", None))
            d.setdefault("model", getattr(info, "model", None))
    if d.get("hw_revision") and "revision" not in d:
        d["revision"] = d.get("hw_revision")
    d["rows"] = d.get("rows") or rows
    d["cols"] = d.get("cols") or cols
    try:
        return board_facts_for_target(d)
    except WiringError:
        return resolve_board_facts(d)


# ---------------------------------------------------------------------------
# Errors, lint issues, pose | ZH: 错误、校验问题与显示姿态
# ---------------------------------------------------------------------------
class WiringError(ValueError):
    "ZH: 接线/预设/导入错误，带稳定错误码与可选 LintIssue 列表。 EN: Wiring/preset/import error with a stable code and optional lint issues."
    def __init__(self, code: str, message: str = "", *, issues: Sequence["LintIssue"] | None = None,
                 detail: Mapping | None = None):
        self.code = str(code or "wiring_error")
        self.issues = list(issues or [])
        self.detail = dict(detail or {})
        super().__init__(message or self.code)

    def __str__(self):
        msg = super().__str__()
        if self.issues and msg == self.code:
            return self.code + ": " + "; ".join(i.text() for i in self.issues[:6])
        return msg


class PresetError(WiringError):
    pass


class PresetConflictError(PresetError):
    def __init__(self, code: str, message: str, *, existing_id: str = "", existing_name: str = ""):
        super().__init__(code, message)
        self.existing_id = existing_id
        self.existing_name = existing_name


class TargetOccupied(WiringError):
    "ZH: 单个目标已被原占用端口占用；编辑者可询问是否互换。 EN: A target is owned by another line; the editor may offer swapping with the original owner."
    def __init__(self, group: str, line: int, target: int, owner: int):
        super().__init__("target_occupied", f"target {target} is already owned by board {group} line {owner}")
        self.group, self.line, self.target, self.owner = group, int(line), int(target), int(owner)


class LineLocked(WiringError):
    def __init__(self, group: str, line: int):
        super().__init__("line_locked", f"board {group} line {line} is locked")
        self.group, self.line = group, int(line)


@dataclass
class LintIssue:
    """ZH: 一条校验问题（可定位到板端线/目标/字段），附纠正提示键。 EN: One validation issue (locatable to a board line/target/field) with a fix hint key."""
    code: str
    severity: str = "error"
    group: str = ""
    line: int | None = None
    where: str = ""
    params: dict = field(default_factory=dict)
    hint: str = ""

    def to_dict(self) -> dict:
        out = {"code": self.code, "severity": self.severity, "group": self.group,
               "line": self.line, "where": self.where, "params": dict(self.params), "hint": self.hint}
        return out

    def text(self) -> str:
        key = "ui.wiring.issue." + self.code
        p = {k: v for k, v in self.params.items() if isinstance(v, (str, int, float))}
        if self.where and "where" not in p:
            p["where"] = self.where
        out = _tr(key, **p)
        if str(out).startswith("[" + key):
            out = self.code
            if self.params:
                out += " (" + ", ".join(f"{k}={v}" for k, v in self.params.items()) + ")"
        return str(out)


@dataclass
class LintReport:
    "ZH: 校验报告；只有无 error 时 can_apply 才为真。 EN: Lint report; can_apply is true only when no error exists."
    issues: list = field(default_factory=list)

    def add(self, code: str, *, severity: str = "error", group: str = "", line: int | None = None,
            where: str = "", params: Mapping | None = None, hint: str = "") -> LintIssue:
        issue = LintIssue(code=code, severity=severity, group=group, line=line, where=where,
                          params=dict(params or {}), hint=hint)
        self.issues.append(issue)
        return issue

    def extend(self, other: "LintReport | Iterable[LintIssue]"):
        if isinstance(other, LintReport):
            self.issues.extend(other.issues)
        else:
            self.issues.extend(list(other))

    @property
    def errors(self) -> list:
        return [i for i in self.issues if i.severity == "error"]

    @property
    def warnings(self) -> list:
        return [i for i in self.issues if i.severity != "error"]

    @property
    def ok(self) -> bool:
        return not self.errors

    @property
    def can_apply(self) -> bool:
        return self.ok

    @property
    def codes(self) -> list:
        return [i.code for i in self.issues]

    def error_codes(self) -> list:
        return [i.code for i in self.errors]

    def first_error(self) -> "LintIssue | None":
        return self.errors[0] if self.errors else None

    def to_dict(self) -> dict:
        return {"ok": self.ok, "can_apply": self.can_apply, "error_count": len(self.errors),
                "warning_count": len(self.warnings),
                "issues": [i.to_dict() | {"message": i.text()} for i in self.issues]}

    def summary(self) -> str:
        if self.ok:
            return _tr("ui.wiring.lint.ok") if not self.warnings else _tr("ui.wiring.lint.ok_warn", n=len(self.warnings))
        first = self.first_error()
        return _tr("ui.wiring.lint.errors", n=len(self.errors), detail=first.text() if first else "")


@dataclass(frozen=True)
class DisplayPose:
    """ZH: 显示姿态：先水平镜像（若 mirror），再顺时针旋转 rotation 度；仅视觉，点击用逆变换。
    EN: Display pose: horizontal mirror first (if mirror), then clockwise rotation by rotation degrees;
    visual only, clicks use the inverse mapping."""
    rotation: int = 0
    mirror: bool = False

    def normalized(self) -> "DisplayPose":
        r = int(self.rotation or 0) % 360
        if r not in (0, 90, 180, 270):
            raise WiringError("invalid_pose", f"rotation must be 0/90/180/270, got {self.rotation!r}")
        return DisplayPose(rotation=r, mirror=bool(self.mirror))

    def to_dict(self) -> dict:
        return {"rotation": int(self.rotation or 0), "mirror": bool(self.mirror)}

    @classmethod
    def from_dict(cls, value: Any) -> "DisplayPose":
        if value is None:
            return cls()
        if isinstance(value, DisplayPose):
            return value.normalized()
        if isinstance(value, Mapping):
            return cls(rotation=int(value.get("rotation", value.get("rotate", 0)) or 0),
                       mirror=bool(value.get("mirror", value.get("mirrored", False)))).normalized()
        if isinstance(value, (int, float)):
            return cls(rotation=int(value), mirror=False).normalized()
        if isinstance(value, str):
            return cls(rotation=int(value), mirror=False).normalized()
        raise WiringError("invalid_pose", f"unsupported pose: {value!r}")

    def rotate_cw(self) -> "DisplayPose":
        return DisplayPose(rotation=(self.rotation + 90) % 360, mirror=self.mirror)

    def toggle_mirror(self) -> "DisplayPose":
        return DisplayPose(rotation=self.rotation, mirror=not self.mirror)

    @property
    def is_identity(self) -> bool:
        return self.rotation % 360 == 0 and not self.mirror


# ---------------------------------------------------------------------------
# Small helpers | ZH: 通用小工具
# ---------------------------------------------------------------------------
def now_utc() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _is_int(v: Any) -> bool:
    return isinstance(v, (int, np.integer)) and not isinstance(v, bool)


def _coerce_int(v: Any, *, code: str = "invalid_value") -> int:
    if _is_int(v):
        return int(v)
    if isinstance(v, float) and v.is_integer():
        return int(v)
    if isinstance(v, str):
        s = v.strip()
        if re.fullmatch(r"[+-]?\d+", s):
            return int(s)
    raise WiringError(code, f"not an integer: {v!r}")


def _clean_name(text: Any, *, max_len: int = MAX_NAME_LEN, default: str = "") -> str:
    s = str(text if text is not None else "").strip()
    s = re.sub(r"[\x00-\x1f\x7f]", " ", s)
    s = re.sub(r"\s+", " ", s)
    if len(s) > max_len:
        s = s[:max_len].rstrip()
    return s or default


def _clean_wire_name(text: Any) -> str:
    return _clean_name(text, max_len=MAX_WIRE_NAME_LEN)


def _clean_tags(tags: Any) -> tuple:
    if tags is None:
        return ()
    if isinstance(tags, str):
        tags = [t for t in re.split(r"[,，;；\s]+", tags) if t]
    out = []
    for t in list(tags)[:MAX_TAGS]:
        c = _clean_name(t, max_len=MAX_TAG_LEN)
        if c and c not in out:
            out.append(c)
    return tuple(out)


def _json_safe(value: Any) -> Any:
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, Mapping):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(v) for v in value]
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, np.ndarray):
        return value.tolist()
    return str(value)


def _default_presets_root() -> Path:
    env = os.environ.get("ARRAYREADER_WIRING_PRESETS", "").strip()
    if env:
        return Path(env).expanduser()
    try:
        from .recording_store import default_data_root
        return default_data_root() / "wiring_presets"
    except Exception:
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
        return (Path(base) if base else Path.home()) / "ArrayReader" / "wiring_presets"



# ---------------------------------------------------------------------------
# Target/order helpers | ZH: 目标与顺序辅助
# ---------------------------------------------------------------------------
def line_label(group: str, index: int) -> str:
    "ZH: 板端通道标签（一基 UI）：row 0 -> R1，col 0 -> C1。 EN: Board channel label (1-based UI): row 0 -> R1, col 0 -> C1."
    prefix = "R" if group == "row" else "C"
    return f"{prefix}{int(index) + 1}"


def sensor_line_label(group: str, target: int | None, axis_swap: bool = False) -> str:
    "ZH: 目标传感器线标签；轴互换时行组目标是传感器列、列组目标是传感器行。 EN: Target sensor line label; under axis swap the row group targets sensor columns and the col group targets sensor rows."
    if target is None:
        return "—"
    swapped = (group == "row") != bool(axis_swap)
    prefix = "R" if swapped else "C"
    return f"{prefix}{int(target) + 1}"


def _normalize_state_value(value: Any) -> Any:
    "ZH: 归一化单根目标：int（零基）、None（确认未接）或 UNDETERMINED。 EN: Normalize one target: 0-based int, None (confirmed unused) or UNDETERMINED."
    if value is None:
        return None
    if isinstance(value, str):
        s = value.strip().lower()
        if s in ("", "undetermined", "?", "unknown", "未定", "尚未确定", "待定"):
            return UNDETERMINED
        if s in ("unused", "none", "null", "未接", "确认未接"):
            return None
        raise WiringError("invalid_value", f"unsupported target string: {value!r}")
    if _is_int(value):
        return int(value)
    if isinstance(value, float) and value.is_integer():
        return int(value)
    raise WiringError("invalid_value", f"unsupported target value: {value!r}")


def _normalize_target_list(values: Any, n: int, group: str = "row") -> list:
    if values is None:
        return [UNDETERMINED] * n
    vals = list(values)
    out = []
    for i in range(n):
        if i < len(vals):
            try:
                out.append(_normalize_state_value(vals[i]))
            except WiringError:
                out.append(UNDETERMINED)
        else:
            out.append(UNDETERMINED)
    return out


def logical_first_targets(dim: int, count: int) -> list:
    "ZH: 前 count 路板端逻辑通道依次接传感器第 1..count 根，其余确认未接。 EN: First count board logical channels map to sensor lines 1..count; the rest are confirmed unused."
    dim, count = int(dim), int(count)
    if not (0 <= count <= dim):
        raise WiringError("capacity_exceeded", f"count {count} exceeds board dimension {dim}")
    return [k if k < count else None for k in range(dim)]


def electrical_pin_targets(board: BoardFacts, group: str, count: int | None = None, *,
                           start_pin: int = 1, descending: bool = False) -> list:
    """ZH: 按连接器电气脚号连续接入：传感器第 1..count 根依次接到电气脚 start, start±1, ...；
    返回按板端逻辑通道排列的目标（零基，未接为 None）。仅脚位资料完整且已核对时可用，否则报错，
    绝不从 GPIO/ADC rank 猜测。EN: Connector electrical-pin continuous access: sensor lines 1..count
    connect to electrical pins start, start±1, ...; returns targets ordered by board logical channels
    (0-based, None = unused). Only valid with complete verified pin facts; never guessed from GPIO/ADC."""
    board = resolve_board_facts(board)
    group = "row" if str(group).startswith("r") else "col"
    conn = board.connector(group)
    dim = board.dim(group)
    if not conn.pin_known or len(conn.pins) != dim or sorted(conn.pins) != list(range(1, dim + 1)):
        raise WiringError("pin_facts_unavailable", f"electrical pin facts unavailable for {group} connector")
    n = dim if count is None else int(count)
    if not (1 <= n <= dim):
        raise WiringError("capacity_exceeded", f"pin sequence length {n} invalid for dimension {dim}")
    start_pin = int(start_pin)
    if descending:
        seq = [start_pin - k for k in range(n)]
    else:
        seq = [start_pin + k for k in range(n)]
    if any(not (1 <= p <= dim) for p in seq) or len(set(seq)) != n:
        raise WiringError("pin_range_invalid", f"electrical pin sequence {seq} outside 1..{dim}")
    targets = [None] * dim
    pin_to_line = {int(p): i for i, p in enumerate(conn.pins)}
    for k, pin in enumerate(seq):
        if pin not in pin_to_line:
            raise WiringError("pin_mismatch", f"electrical pin {pin} not on connector {conn.name}")
        targets[pin_to_line[pin]] = k
    return targets


def _sensor_dims_for_counts(used_rows: int, used_cols: int, axis_swap: bool) -> tuple:
    return (int(used_cols), int(used_rows)) if axis_swap else (int(used_rows), int(used_cols))


def _expected_used_for_group(group: str, sensor_rows: int, sensor_cols: int, axis_swap: bool) -> int:
    "ZH: 一组板端线需要的已接数量：普通轴行=传感器行数、列=传感器列数；轴互换时相反。 EN: Number of mapped lines needed for a group: normal row=sensor rows, col=sensor cols; reversed under axis swap."
    if group == "row":
        return int(sensor_cols if axis_swap else sensor_rows)
    return int(sensor_rows if axis_swap else sensor_cols)


# ---------------------------------------------------------------------------
# Lint / validation | ZH: 校验与定位
# ---------------------------------------------------------------------------
def _base_mismatch_pattern(values: Sequence, limit: int) -> bool:
    "ZH: 检测明显的“一基误当零基”数组：全部 >=1、含 limit、且正好是 1..limit。 EN: Detect an obvious one-based array used as zero-based: all >=1, contains limit, and is exactly 1..limit."
    ints = [v for v in values if _is_int(v)]
    if len(ints) != len(values) or not ints or limit <= 0:
        return False
    return min(ints) >= 1 and sorted(ints) == list(range(1, limit + 1))


def _lint_targets_into(report: LintReport, group: str, raw: Any, board_dim: int,
                       explicit_sensor: int | None, axis_swap: bool,
                       default_count: int | None) -> tuple:
    """ZH: 校验一组板端线；返回 (归一化目标列表, 已映射数, 限制值)。 EN: Validate one board group;
    returns (normalized targets, mapped count, limit value)."""
    group_name = "row" if group == "row" else "col"
    label = "行" if group_name == "row" else "列"
    vals: list = []
    if raw is None:
        report.add("missing_lines", group=group_name, where=group_name,
                   params={"where": label, "expected": board_dim, "actual": 0})
        return [UNDETERMINED] * board_dim, 0, 0
    try:
        seq = list(raw)
    except TypeError:
        report.add("invalid_value", group=group_name, where=group_name,
                   params={"where": label, "target": repr(raw)})
        return [UNDETERMINED] * board_dim, 0, 0
    if len(seq) < board_dim:
        report.add("missing_lines", group=group_name, where=group_name,
                   params={"where": label, "expected": board_dim, "actual": len(seq)})
    elif len(seq) > board_dim:
        report.add("too_many_lines", group=group_name, where=group_name,
                   params={"where": label, "expected": board_dim, "actual": len(seq)})
    for i in range(board_dim):
        if i >= len(seq):
            vals.append(UNDETERMINED)
            continue
        v = seq[i]
        where = line_label(group_name, i)
        if v is None:
            vals.append(None)
        elif isinstance(v, str):
            try:
                vals.append(_normalize_state_value(v))
            except WiringError:
                report.add("invalid_value", group=group_name, line=i, where=where,
                           params={"where": where, "target": repr(v)})
                vals.append(UNDETERMINED)
        elif _is_int(v):
            vals.append(int(v))
        elif isinstance(v, float) and v.is_integer():
            vals.append(int(v))
        else:
            report.add("invalid_value", group=group_name, line=i, where=where,
                       params={"where": where, "target": repr(v)})
            vals.append(UNDETERMINED)
    undetermined = [(i, v) for i, v in enumerate(vals) if v == UNDETERMINED]
    for i, _v in undetermined:
        report.add("undetermined_lines", group=group_name, line=i, where=line_label(group_name, i),
                   params={"where": line_label(group_name, i)},
                   hint="ui.wiring.hint.map_or_mark_unused")
    ints = [v for v in vals if _is_int(v)]
    mapped_count = len(ints)
    if explicit_sensor is not None:
        limit = int(explicit_sensor)
    else:
        limit = mapped_count if default_count is None else int(default_count)
    if limit < 0:
        limit = 0
    # Obvious one-based input passed as zero-based | ZH: 一基数组误传为零基
    if ints and _base_mismatch_pattern(ints, limit):
        report.add("base_one_in_zero_based", group=group_name, where=group_name,
                   params={"where": label, "expected": f"0..{limit - 1}", "actual": f"1..{limit}"},
                   hint="ui.wiring.hint.use_explicit_base")
        return vals, mapped_count, limit
    bad = []
    for i, v in enumerate(vals):
        if not _is_int(v):
            continue
        where = line_label(group_name, i)
        if v < 0 or v >= limit:
            bad.append((i, v))
            report.add("target_out_of_range", group=group_name, line=i, where=where,
                       params={"where": where, "target": v + 1, "expected": f"1..{limit}"},
                       hint="ui.wiring.hint.target_range")
    if bad:
        return vals, mapped_count, limit
    owners: dict[int, int] = {}
    for i, v in enumerate(vals):
        if not _is_int(v):
            continue
        if v in owners:
            owner = owners[v]
            where = line_label(group_name, i)
            report.add("duplicate_target", group=group_name, line=i, where=where,
                       params={"where": where, "target": v + 1, "owner": line_label(group_name, owner)},
                       hint="ui.wiring.hint.swap_or_choose")
        else:
            owners[v] = i
    return vals, mapped_count, limit


def _lint_revision(report: LintReport, board: BoardFacts, *, pin_dependent: bool,
                   declared_revision: str | None, target_revision: str | None,
                   target_profile_id: str | None, target_profile_rev: int | None,
                   target_map_id: int | None, declared_profile_id: str | None,
                   declared_profile_rev: int | None, declared_map_id: int | None,
                   declared_board_model: int | None, target_model: int | None) -> None:
    target_rev = target_revision if target_revision is not None else declared_revision
    declared_rev = declared_revision
    if pin_dependent:
        if not board.has_full_pin_facts:
            report.add("pin_facts_unavailable", group="board", where="pin_facts",
                       params={"where": board.label or board.board_id},
                       hint="ui.wiring.hint.pin_facts_unavailable")
        if target_rev is None or (declared_rev is None and target_rev is None):
            report.add("revision_unverified", group="board", where="revision",
                       params={"where": board.label or board.board_id, "actual": "—"},
                       hint="ui.wiring.hint.verify_revision")
        elif board.qualified_revisions and target_rev not in board.qualified_revisions:
            report.add("revision_mismatch", group="board", where="revision",
                       params={"where": "board", "expected": "/".join(board.qualified_revisions),
                               "actual": target_rev},
                       hint="ui.wiring.hint.verify_revision")
        if declared_rev is not None and target_rev is not None and declared_rev != target_rev:
            report.add("revision_mismatch", group="board", where="revision",
                       params={"where": "preset", "expected": target_rev, "actual": declared_rev},
                       hint="ui.wiring.hint.verify_revision")
        if declared_rev is not None and board.qualified_revisions and declared_rev not in board.qualified_revisions:
            report.add("revision_mismatch", group="board", where="revision",
                       params={"where": "preset", "expected": "/".join(board.qualified_revisions),
                               "actual": declared_rev},
                       hint="ui.wiring.hint.verify_revision")
    else:
        if declared_rev is not None and target_rev is not None and declared_rev != target_rev:
            report.add("revision_mismatch", group="board", where="revision", severity="warning",
                       params={"where": "preset", "expected": target_rev, "actual": declared_rev},
                       hint="ui.wiring.hint.review_revision")
        if target_rev is not None and board.qualified_revisions and target_rev not in board.qualified_revisions:
            report.add("revision_mismatch", group="board", where="revision", severity="warning",
                       params={"where": "board", "expected": "/".join(board.qualified_revisions),
                               "actual": target_rev}, hint="ui.wiring.hint.review_revision")
    # Profile / map_id / model compatibility | ZH: 方案号、映射号与板型兼容
    exp_profile = board.profile_id
    decl_profile = declared_profile_id if declared_profile_id is not None else target_profile_id
    if decl_profile is not None:
        if exp_profile is None or str(decl_profile) != str(exp_profile):
            report.add("profile_mismatch", group="board", where="profile",
                       params={"where": "profile", "expected": str(exp_profile or "—"), "actual": str(decl_profile)},
                       hint="ui.wiring.hint.board_profile")
    if target_profile_id is not None and exp_profile is not None and str(target_profile_id) != str(exp_profile):
        report.add("profile_mismatch", group="board", where="profile",
                   params={"where": "target", "expected": str(exp_profile), "actual": str(target_profile_id)},
                   hint="ui.wiring.hint.board_profile")
    p_revs = [p for p in (declared_profile_rev, target_profile_rev) if p is not None]
    if exp_profile is not None and board.profile_rev is not None:
        for pr in p_revs:
            if int(pr) != int(board.profile_rev):
                report.add("profile_mismatch", group="board", where="profile",
                           params={"where": "profile_rev", "expected": str(board.profile_rev), "actual": str(pr)},
                           hint="ui.wiring.hint.board_profile")
    exp_map = board.map_id
    for m in (declared_map_id, target_map_id):
        if m is not None and exp_map is not None and int(m) != int(exp_map):
            report.add("map_id_mismatch", group="board", where="map_id",
                       params={"where": "map_id", "expected": str(exp_map), "actual": str(m)},
                       hint="ui.wiring.hint.board_profile")
    for m in (declared_board_model, target_model):
        if m is not None and board.model is not None and int(m) != int(board.model):
            report.add("board_model_mismatch", group="board", where="model",
                       params={"where": "model", "expected": str(board.model), "actual": str(m)},
                       hint="ui.wiring.hint.board_model")
            break


def _lint_common(report: LintReport, *, board: BoardFacts, row_to_sensor, col_to_sensor,
                 axis_swap: bool, sensor_rows: int | None, sensor_cols: int | None,
                 pose: Any, pin_source: str, channel_source: str,
                 declared_board_id: str | None, declared_rows: int | None, declared_cols: int | None,
                 declared_model: int | None, declared_interfaces: Sequence[str] | None,
                 declared_profile_id: str | None, declared_profile_rev: int | None,
                 declared_map_id: int | None, declared_revision: str | None,
                 target_revision: str | None, target_profile_id: str | None,
                 target_profile_rev: int | None, target_map_id: int | None,
                 target_model: int | None,
                 row_wire_names: Sequence[str] | None, col_wire_names: Sequence[str] | None,
                 revision_required: bool = True, check_compat: bool = True) -> dict:
    # Board identity / size / interface checks | ZH: 板型、尺寸、接口核对
    if check_compat and declared_board_id and board.board_id and str(declared_board_id) != str(board.board_id):
        report.add("board_mismatch", group="board", where="board",
                   params={"where": "board", "expected": board.board_id, "actual": str(declared_board_id)},
                   hint="ui.wiring.hint.board_model")
    if check_compat and declared_rows is not None and declared_cols is not None:
        if int(declared_rows) != board.rows or int(declared_cols) != board.cols:
            report.add("size_mismatch", group="board", where="size",
                       params={"where": "board", "expected": f"{board.rows}x{board.cols}",
                               "actual": f"{declared_rows}x{declared_cols}"},
                       hint="ui.wiring.hint.board_model")
    if check_compat and declared_model is not None and board.model is not None and int(declared_model) != int(board.model):
        report.add("board_model_mismatch", group="board", where="model",
                   params={"where": "board", "expected": str(board.model), "actual": str(declared_model)},
                   hint="ui.wiring.hint.board_model")
    if check_compat and declared_interfaces and board.interfaces:
        if set(str(v) for v in declared_interfaces) != set(str(v) for v in board.interfaces):
            report.add("interface_mismatch", group="board", where="interfaces",
                       params={"where": "interfaces", "expected": ", ".join(board.interfaces),
                               "actual": ", ".join(str(v) for v in declared_interfaces)},
                       hint="ui.wiring.hint.board_model")
    pin_dependent = (pin_source == PIN_SOURCE_ELECTRICAL or channel_source == CHANNEL_SOURCE_ELECTRICAL)
    if check_compat:
        _lint_revision(report, board, pin_dependent=pin_dependent,
                   declared_revision=declared_revision, target_revision=target_revision,
                   target_profile_id=target_profile_id, target_profile_rev=target_profile_rev,
                   target_map_id=target_map_id, declared_profile_id=declared_profile_id,
                   declared_profile_rev=declared_profile_rev, declared_map_id=declared_map_id,
                   declared_board_model=declared_model, target_model=target_model)
    # Pose | ZH: 姿态
    try:
        pose_obj = DisplayPose.from_dict(pose)
    except WiringError as exc:
        report.add("invalid_pose", group="pose", where="pose",
                   params={"where": "pose", "actual": str(pose)}, hint="ui.wiring.hint.pose")
        pose_obj = DisplayPose()
    # Sensor size & capacity | ZH: 传感器尺寸与容量
    explicit = sensor_rows is not None or sensor_cols is not None
    if (sensor_rows is None) != (sensor_cols is None):
        report.add("sensor_size_mismatch", group="board", where="sensor_size",
                   params={"where": "sensor", "expected": "rows+cols",
                           "actual": f"{sensor_rows}x{sensor_cols}"},
                   hint="ui.wiring.hint.sensor_size")
        explicit = False
    sr = int(sensor_rows) if explicit else None
    sc = int(sensor_cols) if explicit else None
    if explicit:
        if sr is None or sc is None or sr <= 0 or sc <= 0 or sr > MAX_LINES or sc > MAX_LINES:
            report.add("capacity_exceeded", group="board", where="sensor_size",
                       params={"where": "sensor", "expected": f"1..{MAX_LINES}",
                               "actual": f"{sensor_rows}x{sensor_cols}"},
                       hint="ui.wiring.hint.sensor_size")
            explicit = False
        else:
            cap_rows = board.cols if axis_swap else board.rows
            cap_cols = board.rows if axis_swap else board.cols
            if sr > cap_rows or sc > cap_cols:
                report.add("capacity_exceeded", group="board", where="sensor_size",
                           params={"where": "sensor", "expected": f"{'swap ' if axis_swap else ''}{cap_rows}x{cap_cols}",
                                   "actual": f"{sr}x{sc}"},
                           hint="ui.wiring.hint.sensor_size")
    # ZH: 轴互换时行组目标的是传感器列（上限 sc）、列组目标的是传感器行（上限 sr）；
    # 之前分别传 sr/sc 会把矩形阵列（如 9x8、9x12）误判为目标越界。
    # EN: Under whole-axis swap the row group targets sensor columns (limit sc) and the
    # column group targets sensor rows (limit sr); passing sr/sc respectively rejected
    # rectangular arrays (e.g. 9x8, 9x12) as out of range.
    if explicit:
        row_limit, col_limit = (sc, sr) if axis_swap else (sr, sc)
    else:
        row_limit = col_limit = None
    row_vals, used_r, limit_r = _lint_targets_into(
        report, "row", row_to_sensor, board.rows, row_limit, axis_swap, None)
    col_vals, used_c, limit_c = _lint_targets_into(
        report, "col", col_to_sensor, board.cols, col_limit, axis_swap, None)
    # Explicit size must match used counts (after excluding undetermined); capacity check again using counts.
    derived_sr, derived_sc = _sensor_dims_for_counts(used_r, used_c, axis_swap)
    if explicit:
        exp_row_used = _expected_used_for_group("row", sr, sc, axis_swap)
        exp_col_used = _expected_used_for_group("col", sr, sc, axis_swap)
        undet_r = sum(1 for v in row_vals if v == UNDETERMINED)
        undet_c = sum(1 for v in col_vals if v == UNDETERMINED)
        if used_r != exp_row_used and (used_r + undet_r) != exp_row_used:
            report.add("sensor_size_mismatch", group="row", where="sensor_size",
                       params={"where": "row", "expected": f"{exp_row_used} mapped",
                               "actual": f"{used_r} mapped"},
                       hint="ui.wiring.hint.sensor_size")
        if used_c != exp_col_used and (used_c + undet_c) != exp_col_used:
            report.add("sensor_size_mismatch", group="col", where="sensor_size",
                       params={"where": "col", "expected": f"{exp_col_used} mapped",
                               "actual": f"{used_c} mapped"},
                       hint="ui.wiring.hint.sensor_size")
    else:
        sr, sc = derived_sr, derived_sc
        cap_rows = board.cols if axis_swap else board.rows
        cap_cols = board.rows if axis_swap else board.cols
        if sr > cap_rows or sc > cap_cols:
            report.add("capacity_exceeded", group="board", where="sensor_size",
                       params={"where": "sensor", "expected": f"{cap_rows}x{cap_cols}", "actual": f"{sr}x{sc}"},
                       hint="ui.wiring.hint.sensor_size")
    # Wire name lengths | ZH: 自定义线名长度
    for group, names, dim in (("row", row_wire_names, board.rows), ("col", col_wire_names, board.cols)):
        if names is None:
            continue
        if len(names) > dim:
            report.add("too_many_lines", group=group, where=group,
                       params={"where": group, "expected": dim, "actual": len(names)})
        for i, nm in enumerate(list(names)[:dim]):
            if nm is not None and len(str(nm)) > MAX_WIRE_NAME_LEN:
                report.add("wire_name_too_long", group=group, line=i, where=line_label(group, i),
                           params={"where": line_label(group, i), "target": MAX_WIRE_NAME_LEN},
                           hint="ui.wiring.hint.wire_name")
    row_used = [i for i, v in enumerate(row_vals) if _is_int(v)]
    col_used = [j for j, v in enumerate(col_vals) if _is_int(v)]
    unused_rows = [i for i, v in enumerate(row_vals) if v is None]
    unused_cols = [j for j, v in enumerate(col_vals) if v is None]
    return {"row_vals": row_vals, "col_vals": col_vals, "used_rows": row_used, "used_cols": col_used,
            "unused_rows": unused_rows, "unused_cols": unused_cols,
            "sensor_rows": int(sr) if sr is not None else derived_sr,
            "sensor_cols": int(sc) if sc is not None else derived_sc,
            "pose": pose_obj, "pin_dependent": pin_dependent}


def lint_mapping(*, board: Any, row_to_sensor: Any, col_to_sensor: Any, axis_swap: bool = False,
                 sensor_rows: int | None = None, sensor_cols: int | None = None,
                 pose: Any = None, pin_source: str = PIN_SOURCE_LOGICAL,
                 channel_source: str = CHANNEL_SOURCE_LOGICAL,
                 declared_board_id: str | None = None, declared_rows: int | None = None,
                 declared_cols: int | None = None, declared_model: int | None = None,
                 declared_interfaces: Sequence[str] | None = None,
                 declared_profile_id: str | None = None, declared_profile_rev: int | None = None,
                 declared_map_id: int | None = None, declared_revision: str | None = None,
                 target_revision: str | None = None, target_profile_id: str | None = None,
                 target_profile_rev: int | None = None, target_map_id: int | None = None,
                 target_model: int | None = None,
                 row_wire_names: Sequence[str] | None = None,
                 col_wire_names: Sequence[str] | None = None,
                 revision_required: bool = True, check_compat: bool = True) -> LintReport:
    """ZH: 校验映射：缺失/越界/重复/未定/容量/尺寸/板型/版本/方案/脚位/一基零基混淆/混合电气角色。
    返回带定位与纠正提示的报告；仅无 error 才可应用。EN: Validate a mapping: missing/out of
    range/duplicate/undetermined/capacity/size/board/revision/profile/pin facts/0-vs-1 base/
    mixed electrical roles. Returns a located report with fixes; usable only with no errors."""
    report = LintReport()
    facts = resolve_board_facts(board)
    if facts.rows <= 0 or facts.cols <= 0:
        report.add("size_mismatch", group="board", where="board",
                   params={"where": "board", "expected": ">0", "actual": f"{facts.rows}x{facts.cols}"})
        return report
    try:
        _lint_common(report, board=facts, row_to_sensor=row_to_sensor, col_to_sensor=col_to_sensor,
                     axis_swap=bool(axis_swap), sensor_rows=sensor_rows, sensor_cols=sensor_cols, pose=pose,
                     pin_source=pin_source, channel_source=channel_source,
                     declared_board_id=declared_board_id, declared_rows=declared_rows,
                     declared_cols=declared_cols, declared_model=declared_model,
                     declared_interfaces=declared_interfaces, declared_profile_id=declared_profile_id,
                     declared_profile_rev=declared_profile_rev, declared_map_id=declared_map_id,
                     declared_revision=declared_revision, target_revision=target_revision,
                     target_profile_id=target_profile_id, target_profile_rev=target_profile_rev,
                     target_map_id=target_map_id, target_model=target_model,
                     row_wire_names=row_wire_names, col_wire_names=col_wire_names,
                     revision_required=revision_required, check_compat=check_compat)
    except Exception as exc:  # pragma: no cover - defensive
        report.add("mapping_invalid", group="board", where="mapping",
                   params={"where": "mapping", "actual": type(exc).__name__ + ": " + str(exc)})
    return report


# ---------------------------------------------------------------------------
# Document parsing (base-aware) | ZH: 带基准检查的映射文档解析
# ---------------------------------------------------------------------------
def _parse_targets_from_doc(doc: Mapping, report: LintReport, *, dim: int, group: str) -> list:
    "ZH: 从映射文档解析一组零基目标（含一基/零基交叉校验与 0/1 混淆定位）。 EN: Parse one zero-based target group from a mapping document (cross-checks base variants and locates 0-vs-1 confusion)."
    where = "row" if group == "row" else "col"
    key1 = f"{where}_to_sensor"
    key0 = f"{where}_to_sensor0"
    has1 = key1 in doc and doc.get(key1) is not None
    has0 = key0 in doc and doc.get(key0) is not None
    if not has1 and not has0:
        report.add("missing_lines", group=where, where=where,
                   params={"where": where, "expected": dim, "actual": 0})
        return [UNDETERMINED] * dim
    base_raw = doc.get("coordinate_base", None)
    base = 1
    if base_raw is not None:
        try:
            base = int(base_raw)
        except Exception:
            base = 99
        if base not in (0, 1):
            report.add("invalid_coordinate_base", group="board", where="coordinate_base",
                       params={"where": "coordinate_base", "actual": repr(base_raw)},
                       hint="ui.wiring.hint.use_explicit_base")
            base = 1
    vals1 = list(doc.get(key1)) if has1 else None
    vals0 = list(doc.get(key0)) if has0 else None
    # Validate explicit 1-based array against coordinate_base | ZH: 校验显式一基数组
    converted = None
    if vals1 is not None:
        is_one = base == 1
        conv = []
        for i, v in enumerate(vals1):
            if v is None:
                conv.append(None)
            elif _is_int(v):
                iv = int(v)
                if is_one and iv == 0:
                    report.add("base_zero_in_one_based", group=where, line=i,
                               where=line_label(where, i),
                               params={"where": line_label(where, i), "target": 0},
                               hint="ui.wiring.hint.use_explicit_base")
                    conv.append(0)
                else:
                    conv.append(iv - 1 if is_one else iv)
            else:
                report.add("invalid_value", group=where, line=i, where=line_label(where, i),
                           params={"where": line_label(where, i), "target": repr(v)})
                conv.append(UNDETERMINED)
        converted = conv
    if vals0 is not None:
        conv0 = []
        for i, v in enumerate(vals0):
            if v is None:
                conv0.append(None)
            elif _is_int(v):
                conv0.append(int(v))
            else:
                report.add("invalid_value", group=where, line=i, where=line_label(where, i),
                           params={"where": line_label(where, i), "target": repr(v)})
                conv0.append(UNDETERMINED)
        # Cross-check when both present | ZH: 同时存在时交叉校验
        if vals1 is not None and converted is not None:
            n = max(len(converted), len(conv0))
            for i in range(n):
                a = converted[i] if i < len(converted) else None
                b = conv0[i] if i < len(conv0) else None
                if a != b and not (a == UNDETERMINED or b == UNDETERMINED):
                    report.add("coordinate_base_mismatch", group=where, line=i,
                               where=line_label(where, i),
                               params={"where": line_label(where, i), "expected": str(b),
                                       "actual": str(a)},
                               hint="ui.wiring.hint.use_explicit_base")
                    break
        return conv0
    return converted if converted is not None else [UNDETERMINED] * dim


def _parse_mapping_doc(doc: Any, *, board: Any = None, require_schema: bool = False) -> tuple:
    """ZH: 解析快照/预设/映射字典 -> (ParsedMapping 字段字典, LintReport)。自动解包 preset.mapping。
    EN: Parse snapshot/preset/mapping dict -> (field dict, LintReport). Unwraps preset.mapping."""
    report = LintReport()
    if not isinstance(doc, Mapping):
        raise WiringError("snapshot_invalid", "mapping document must be an object")
    d = dict(doc)
    if d.get("schema") == SCHEMA_PRESET or ("mapping" in d and isinstance(d.get("mapping"), Mapping)):
        inner = dict(d.get("mapping") or {})
        if not inner:
            raise WiringError("preset_corrupt", "preset has no mapping body")
        d = inner
    schema = d.get("schema")
    if schema is not None and schema not in (SCHEMA_SNAPSHOT, SCHEMA_DRAFT, SCHEMA_EXPORT):
        if require_schema:
            raise WiringError("snapshot_schema_unsupported", f"unsupported mapping schema: {schema}")
    # Unwrap nested board facts | ZH: 解包板卡事实
    bdoc = d.get("board") if isinstance(d.get("board"), Mapping) else {}
    pin_facts = d.get("pin_facts") if isinstance(d.get("pin_facts"), Mapping) else {}
    facts = None
    if board is not None:
        try:
            facts = resolve_board_facts(board)
        except WiringError:
            facts = None
    if facts is None:
        bid = str(d.get("board_id") or bdoc.get("board_id") or pin_facts.get("board_id") or "")
        rows = d.get("board_rows", d.get("rows", bdoc.get("rows")))
        cols = d.get("board_cols", d.get("cols", bdoc.get("cols")))
        revs = tuple(d.get("qualified_revisions") or pin_facts.get("qualified_revisions") or ())
        if bid in BOARD_REGISTRY and (rows is None and cols is None):
            facts = BOARD_REGISTRY[bid]
        elif bid in BOARD_REGISTRY and int(rows or 0) == BOARD_REGISTRY[bid].rows and int(cols or 0) == BOARD_REGISTRY[bid].cols:
            facts = BOARD_REGISTRY[bid]
        elif pin_facts.get("row_connector") or d.get("row_connector"):
            facts = BoardFacts.from_dict({
                "board_id": bid or BOARD_CUSTOM, "label": str(d.get("label") or bdoc.get("label") or "Custom"),
                "model": d.get("board_model", bdoc.get("model")),
                "rows": int(rows or 0), "cols": int(cols or 0),
                "interfaces": d.get("interfaces") or bdoc.get("interfaces") or [],
                "row_connector": d.get("row_connector") or pin_facts.get("row_connector") or {"role": "row"},
                "col_connector": d.get("col_connector") or pin_facts.get("col_connector") or {"role": "col"},
                "map_id": d.get("map_id", bdoc.get("map_id")),
                "profile_id": d.get("profile_id", bdoc.get("profile_id")),
                "profile_rev": d.get("profile_rev", bdoc.get("profile_rev")),
                "qualified_revisions": list(revs),
                "pin_source": d.get("pin_source", ""),
                "bidirectional": bool(d.get("bidirectional", False)),
            })
        else:
            r = int(rows or 0)
            c = int(cols or 0)
            if r <= 0 or c <= 0:
                raise WiringError("snapshot_invalid", "mapping document lacks board dimensions")
            if bid in BOARD_REGISTRY:
                facts = BOARD_REGISTRY[bid]
            else:
                facts = custom_board(r, c, board_id=bid or BOARD_CUSTOM,
                                     label=str(d.get("label") or bdoc.get("label") or "Custom"),
                                     interfaces=tuple(d.get("interfaces") or bdoc.get("interfaces") or ()),
                                     qualified_revisions=revs, pin_source=str(d.get("pin_source") or ""),
                                     model=None if d.get("board_model", bdoc.get("model")) is None else int(d.get("board_model", bdoc.get("model"))),
                                     profile_id=d.get("profile_id", bdoc.get("profile_id")),
                                     profile_rev=None if d.get("profile_rev", bdoc.get("profile_rev")) is None else int(d.get("profile_rev", bdoc.get("profile_rev"))))
    axis_swap = bool(d.get("axis_swap", False))
    target_rows = _parse_targets_from_doc(d, report, dim=facts.rows, group="row")
    target_cols = _parse_targets_from_doc(d, report, dim=facts.cols, group="col")
    # Optional states (draft import) | ZH: 可选逐线状态（草稿导入）
    for group, key in (("row", "row_states"), ("col", "col_states")):
        states = d.get(key)
        if isinstance(states, (list, tuple)):
            arr = target_rows if group == "row" else target_cols
            for i in range(min(len(arr), len(states))):
                s = str(states[i] or "").lower()
                if s == LINE_UNDETERMINED:
                    arr[i] = UNDETERMINED
                elif s == LINE_UNUSED:
                    arr[i] = None
                elif s == LINE_MAPPED:
                    pass
    sr = d.get("sensor_rows", d.get("sensor_row_count"))
    sc = d.get("sensor_cols", d.get("sensor_col_count"))
    unused_r = d.get("unused_rows0", d.get("unused_rows"))
    unused_c = d.get("unused_cols0", d.get("unused_cols"))
    # Only treat unused lists as 0-based canonical; they are informational (derived from None targets)
    pose_raw = d.get("pose", d.get("display_pose"))
    try:
        pose = DisplayPose.from_dict(pose_raw) if pose_raw is not None else DisplayPose()
    except WiringError:
        report.add("invalid_pose", group="pose", where="pose",
                   params={"where": "pose", "actual": str(pose_raw)})
        pose = DisplayPose()
    fields = {
        "board": facts, "row_targets": target_rows, "col_targets": target_cols,
        "axis_swap": axis_swap,
        "sensor_rows": None if sr is None else int(sr), "sensor_cols": None if sc is None else int(sc),
        "pose": pose,
        "pin_source": str(d.get("pin_source") or PIN_SOURCE_LOGICAL),
        "channel_source": str(d.get("channel_source") or CHANNEL_SOURCE_LOGICAL),
        "board_revision": d.get("board_revision", d.get("revision")),
        "profile_id": d.get("profile_id", bdoc.get("profile_id", facts.profile_id)),
        "profile_rev": d.get("profile_rev", bdoc.get("profile_rev", facts.profile_rev)),
        "interfaces": tuple(d.get("interfaces") or bdoc.get("interfaces") or facts.interfaces),
        "board_model": d.get("board_model", bdoc.get("model", facts.model)),
        "map_id": d.get("map_id", bdoc.get("map_id", facts.map_id)),
        "declared_board_id": str(d.get("board_id") or bdoc.get("board_id") or facts.board_id),
        "row_wire_names": list(d.get("row_wire_names") or [""] * facts.rows),
        "col_wire_names": list(d.get("col_wire_names") or [""] * facts.cols),
        "mapping_id": str(d.get("mapping_id") or d.get("id") or ""),
        "mapping_version": int(d.get("mapping_version") or d.get("version") or 1),
        "name": str(d.get("name") or ""),
        "tags": tuple(d.get("tags") or ()),
        "notes": str(d.get("notes") or ""),
        "recommendation": dict(d.get("recommendation") or {}),
        "source": str(d.get("source") or ""),
        "created_utc": str(d.get("created_utc") or ""),
        "modified_utc": str(d.get("modified_utc") or d.get("frozen_utc") or ""),
        "unused_confirmed": bool(d.get("unused_confirmed", True)),
        "active_channels_known": bool(d.get("active_channels_known", True)),
    }
    # Unused list consistency check (informational lists must match None positions) | ZH: 未接清单与 None 一致性
    row_none = [i for i, v in enumerate(target_rows) if v is None]
    col_none = [j for j, v in enumerate(target_cols) if v is None]
    if isinstance(unused_r, (list, tuple)):
        try:
            ur = [int(v) for v in unused_r]
            if len(ur) != len(row_none) or sorted(ur) != sorted(row_none):
                report.add("unused_list_mismatch", group="row", where="unused_rows",
                           params={"where": "row", "expected": str(row_none), "actual": str(ur)},
                           hint="ui.wiring.hint.unused_list")
        except Exception:
            report.add("invalid_value", group="row", where="unused_rows",
                       params={"where": "unused_rows", "target": repr(unused_r)})
    if isinstance(unused_c, (list, tuple)):
        try:
            uc = [int(v) for v in unused_c]
            if len(uc) != len(col_none) or sorted(uc) != sorted(col_none):
                report.add("unused_list_mismatch", group="col", where="unused_cols",
                           params={"where": "col", "expected": str(col_none), "actual": str(uc)},
                           hint="ui.wiring.hint.unused_list")
        except Exception:
            report.add("invalid_value", group="col", where="unused_cols",
                       params={"where": "unused_cols", "target": repr(unused_c)})
    return fields, report



# ---------------------------------------------------------------------------
# Paste parsing & results | ZH: 整排粘贴解析与结果
# ---------------------------------------------------------------------------
@dataclass
class PasteResult:
    "ZH: 整排粘贴预览结果；ok=False 时不部分提交。 EN: Whole-row/column paste preview; ok=False never partially commits."
    ok: bool = False
    group: str = "row"
    input_mode: str = "electrical_pin"
    base: int = 1
    expected: int = 0
    values0: list = field(default_factory=list)
    targets: list = field(default_factory=list)
    changes: list = field(default_factory=list)
    issues: list = field(default_factory=list)
    applied: bool = False
    message: str = ""

    def error_codes(self) -> list:
        return [i.code for i in self.issues if i.severity == "error"]

    def to_dict(self) -> dict:
        return {"ok": self.ok, "group": self.group, "input_mode": self.input_mode,
                "base": self.base, "expected": self.expected, "values0": list(self.values0),
                "targets": list(self.targets), "changes": list(self.changes),
                "issues": [i.to_dict() | {"message": i.text()} for i in self.issues],
                "applied": self.applied, "message": self.message}


def _parse_paste_tokens(text: Any) -> tuple:
    "ZH: 拆分逗号/空格/换行/Excel 制表符；返回 (tokens, error_code)。 EN: Split on comma/space/newline/Excel tabs; returns (tokens, error_code)."
    s = str(text if text is not None else "").replace("\ufeff", "").strip()
    if not s:
        return [], "empty"
    if len(s) > MAX_PASTE_CHARS:
        return [], "too_long"
    parts = re.split(r"[\s,，;；、|]+", s)
    tokens = []
    for p in parts:
        t = p.strip().strip('"').strip("'").strip()
        if t:
            tokens.append(t)
    if not tokens:
        return [], "empty"
    return tokens, ""


def parse_paste_values(text: Any, *, expected: int, base: int = 1) -> tuple:
    """ZH: 解析一行数值为传感器目标（零基），严格校验数量/基准/范围/重复；返回 (values0|None, issues)。
    EN: Parse one pasted row into 0-based sensor targets, strictly checking count/base/range/duplicates;
    returns (values0 or None, issues)."""
    issues: list = []
    report = LintReport()
    expected = int(expected)

    def add(code, **kw):
        report.add(code, **kw)
        issues.append(report.issues[-1])

    if base not in (0, 1):
        add("invalid_coordinate_base", group="board", where="base",
            params={"where": "base", "actual": repr(base)}, hint="ui.wiring.hint.use_explicit_base")
        return None, issues
    tokens, err = _parse_paste_tokens(text)
    if err == "empty":
        add("paste_syntax", group="board", where="paste", params={"where": "paste", "target": "empty"},
            hint="ui.wiring.hint.paste")
        return None, issues
    if err == "too_long":
        add("paste_syntax", group="board", where="paste",
            params={"where": "paste", "target": f">{MAX_PASTE_CHARS} chars"}, hint="ui.wiring.hint.paste")
        return None, issues
    nums: list = []
    for k, tok in enumerate(tokens):
        raw = tok
        t = tok.strip()
        if re.fullmatch(r"[RrCc]\s*[+-]?\d+", t):
            t = t[1:].strip()
        if not re.fullmatch(r"[+-]?\d+", t):
            add("invalid_value", group="board", where=f"#{k + 1}",
                params={"where": f"#{k + 1}", "target": repr(raw)}, hint="ui.wiring.hint.paste")
            nums.append(None)
        else:
            nums.append(int(t))
    if len(tokens) != expected:
        add("paste_count_mismatch", group="board", where="paste",
            params={"where": "paste", "expected": str(expected), "actual": str(len(tokens))},
            hint="ui.wiring.hint.paste_count")
    ints = [v for v in nums if v is not None]
    if base == 0 and ints and 0 not in ints and sorted(ints) == list(range(1, expected + 1)):
        add("base_one_in_zero_based", group="board", where="base",
            params={"where": "base", "expected": f"0..{expected - 1}", "actual": f"1..{expected}"},
            hint="ui.wiring.hint.use_explicit_base")
        return None, issues
    values = []
    owners: dict = {}
    for k, v in enumerate(nums):
        if v is None:
            values.append(None)
            continue
        where = f"#{k + 1}"
        if base == 1:
            if v == 0:
                add("base_zero_in_one_based", group="board", where=where,
                    params={"where": where, "target": 0}, hint="ui.wiring.hint.use_explicit_base")
                values.append(None)
                continue
            val = v - 1
        else:
            val = v
        if val < 0 or val >= expected:
            add("target_out_of_range", group="board", where=where,
                params={"where": where, "target": v, "expected": f"1..{expected}"},
                hint="ui.wiring.hint.paste_range")
            values.append(None)
            continue
        if val in owners:
            add("duplicate_target", group="board", where=where,
                params={"where": where, "target": v, "owner": f"#{owners[val] + 1}"},
                hint="ui.wiring.hint.paste_dup")
            values.append(None)
            continue
        owners[val] = k
        values.append(val)
    if any(i.severity == "error" for i in issues):
        return None, issues
    return values, issues


# ---------------------------------------------------------------------------
# MappingDraft: editable draft with undo/redo, paste/templates, lint, build | ZH: 可编辑草稿
# ---------------------------------------------------------------------------
class MappingDraft:
    """ZH: 编辑器/10B 共用的映射草稿：完整保留板端全部线（已映射/确认未接/尚未确定），
    支持撤销/重做、模板、整排粘贴、单根改目标（占用时与原占用端口互换）、校验与构建不可变 WiringMap。
    草稿只是草稿：绝不修改已应用映射或原始记录。
    EN: Mapping draft shared by editor and 10B: keeps all board lines (mapped / confirmed unused /
    undetermined), supports undo/redo, templates, whole-row/column paste, single target edits
    (swap with original owner on conflict), lint and building an immutable WiringMap. A draft never
    modifies the applied mapping or raw records."""

    UNDO_LIMIT = 100

    def __init__(self, board: Any, base: "WiringMap | None" = None, *,
                 board_revision: str | None = None,
                 sensor_rows: int | None = None, sensor_cols: int | None = None,
                 row_targets: Any = None, col_targets: Any = None, axis_swap: bool = False,
                 pose: Any = None, pin_source: str = PIN_SOURCE_LOGICAL,
                 channel_source: str = CHANNEL_SOURCE_LOGICAL,
                 row_wire_names: Any = None, col_wire_names: Any = None,
                 mapping_id: str = "", mapping_version: int = 1, name: str = "",
                 tags: Any = (), notes: str = "", recommendation: Mapping | None = None,
                 profile_id: str | None = None, profile_rev: int | None = None,
                 interfaces: Sequence[str] | None = None, board_model: int | None = None,
                 source: str = "", created_utc: str = "", modified_utc: str = "",
                 record_source: str = "", active_channels_known: bool = True,
                 unused_confirmed: bool = True, locked_rows: Iterable[int] = (),
                 locked_cols: Iterable[int] = ()):
        self.board = resolve_board_facts(board)
        self._undo: list = []
        self._redo: list = []
        if base is not None:
            if not isinstance(base, WiringMap):
                base = WiringMap.from_mapping_dict(base, board=self.board)
            if (base.board.rows, base.board.cols) != (self.board.rows, self.board.cols):
                raise WiringError("size_mismatch", "base mapping board size differs from draft board")
            self.board = base.board
            self.board_revision = board_revision if board_revision is not None else base.board_revision
            self.sensor_rows = int(base.sensor_rows)
            self.sensor_cols = int(base.sensor_cols)
            self.row_targets = list(base.row_to_sensor)
            self.col_targets = list(base.col_to_sensor)
            self.axis_swap = bool(base.axis_swap)
            self.pose = DisplayPose.from_dict(base.pose)
            self.pin_source = base.pin_source
            self.channel_source = base.channel_source
            self.row_wire_names = list(base.row_wire_names)
            self.col_wire_names = list(base.col_wire_names)
            self.mapping_id = base.mapping_id
            self.mapping_version = int(base.mapping_version)
            self.name = base.name
            self.tags = tuple(base.tags)
            self.notes = base.notes
            self.recommendation = dict(base.recommendation)
            self.profile_id = base.profile_id
            self.profile_rev = base.profile_rev
            self.interfaces = tuple(base.interfaces)
            self.board_model = base.board_model
            self.source = base.source
            self.created_utc = base.created_utc
            self.modified_utc = base.modified_utc
            self.record_source = base.record_source
            self.active_channels_known = bool(base.active_channels_known)
            self.unused_confirmed = bool(base.unused_confirmed)
            self.locked_rows = {int(v) for v in (locked_rows or ())}
            self.locked_cols = {int(v) for v in (locked_cols or ())}
        else:
            br, bc = self.board.rows, self.board.cols
            self.board_revision = board_revision
            self.sensor_rows = int(sensor_rows) if sensor_rows is not None else br
            self.sensor_cols = int(sensor_cols) if sensor_cols is not None else bc
            self.row_targets = _normalize_target_list(
                row_targets if row_targets is not None else list(range(br)), br, "row")
            self.col_targets = _normalize_target_list(
                col_targets if col_targets is not None else list(range(bc)), bc, "col")
            self.axis_swap = bool(axis_swap)
            self.pose = DisplayPose.from_dict(pose)
            self.pin_source = str(pin_source or PIN_SOURCE_LOGICAL)
            self.channel_source = str(channel_source or CHANNEL_SOURCE_LOGICAL)
            self.row_wire_names = self._norm_wire_names(row_wire_names, br)
            self.col_wire_names = self._norm_wire_names(col_wire_names, bc)
            self.mapping_id = str(mapping_id or "")
            self.mapping_version = int(mapping_version or 1)
            self.name = str(name or "")
            self.tags = _clean_tags(tags)
            self.notes = _clean_name(notes, max_len=MAX_NOTE_LEN)
            self.recommendation = dict(recommendation or {})
            self.profile_id = profile_id if profile_id is not None else self.board.profile_id
            self.profile_rev = profile_rev if profile_rev is not None else self.board.profile_rev
            self.interfaces = tuple(interfaces) if interfaces is not None else tuple(self.board.interfaces)
            self.board_model = board_model if board_model is not None else self.board.model
            self.source = str(source or "")
            self.created_utc = str(created_utc or "")
            self.modified_utc = str(modified_utc or "")
            self.record_source = str(record_source or "")
            self.active_channels_known = bool(active_channels_known)
            self.unused_confirmed = bool(unused_confirmed)
            self.locked_rows = {int(v) for v in (locked_rows or ()) if 0 <= int(v) < br}
            self.locked_cols = {int(v) for v in (locked_cols or ()) if 0 <= int(v) < bc}
        self._saved_key = self._state_key()

    # ---- basic properties | ZH: 基本属性
    @staticmethod
    def _norm_wire_names(names: Any, dim: int) -> list:
        arr = list(names or [])
        out = []
        for i in range(dim):
            out.append(_clean_wire_name(arr[i]) if i < len(arr) else "")
        return out

    @property
    def board_rows(self) -> int:
        return int(self.board.rows)

    @property
    def board_cols(self) -> int:
        return int(self.board.cols)

    def dim(self, group: str) -> int:
        return self.board_rows if group == "row" else self.board_cols

    def targets(self, group: str) -> list:
        return self.row_targets if group == "row" else self.col_targets

    def _set_targets(self, group: str, values: list):
        if group == "row":
            self.row_targets = list(values)
        else:
            self.col_targets = list(values)

    def locked(self, group: str) -> set:
        return self.locked_rows if group == "row" else self.locked_cols

    def line_state(self, group: str, index: int) -> str:
        v = self.targets(group)[index]
        if v == UNDETERMINED:
            return LINE_UNDETERMINED
        if v is None:
            return LINE_UNUSED
        return LINE_MAPPED

    def sensor_capacity(self, group: str) -> int:
        "ZH: 该组可映射的传感器目标数量（受轴互换影响）。 EN: Number of sensor targets available to this group (affected by axis swap)."
        if group == "row":
            return int(self.sensor_cols if self.axis_swap else self.sensor_rows)
        return int(self.sensor_rows if self.axis_swap else self.sensor_cols)

    def used_counts(self) -> dict:
        return {"row_used": sum(1 for v in self.row_targets if _is_int(v)),
                "col_used": sum(1 for v in self.col_targets if _is_int(v)),
                "row_unused": sum(1 for v in self.row_targets if v is None),
                "col_unused": sum(1 for v in self.col_targets if v is None),
                "row_undetermined": sum(1 for v in self.row_targets if v == UNDETERMINED),
                "col_undetermined": sum(1 for v in self.col_targets if v == UNDETERMINED)}

    def unused_labels(self) -> dict:
        "ZH: 已确认未接的板端通道标签与未定通道标签。 EN: Confirmed-unused and undetermined board channel labels."
        return {
            "rows_unused": [line_label("row", i) for i, v in enumerate(self.row_targets) if v is None],
            "cols_unused": [line_label("col", j) for j, v in enumerate(self.col_targets) if v is None],
            "rows_undetermined": [line_label("row", i) for i, v in enumerate(self.row_targets) if v == UNDETERMINED],
            "cols_undetermined": [line_label("col", j) for j, v in enumerate(self.col_targets) if v == UNDETERMINED],
        }

    def unused_summary(self) -> dict:
        u = self.used_counts()
        labels = self.unused_labels()
        total_unused = u["row_unused"] + u["col_unused"]
        total_undetermined = u["row_undetermined"] + u["col_undetermined"]
        return {"used_rows": u["row_used"], "used_cols": u["col_used"],
                "expected_rows": _expected_used_for_group("row", self.sensor_rows, self.sensor_cols, self.axis_swap),
                "expected_cols": _expected_used_for_group("col", self.sensor_rows, self.sensor_cols, self.axis_swap),
                "unused_count": total_unused, "unused": labels["rows_unused"] + labels["cols_unused"],
                "undetermined_count": total_undetermined,
                "undetermined": labels["rows_undetermined"] + labels["cols_undetermined"],
                "rows_unused": labels["rows_unused"], "cols_unused": labels["cols_unused"],
                "sensor_rows": int(self.sensor_rows), "sensor_cols": int(self.sensor_cols),
                "board_rows": self.board_rows, "board_cols": self.board_cols}

    def describe_target(self, group: str, value: Any) -> str:
        if value == UNDETERMINED:
            return _tr("ui.wiring.state.undetermined")
        if value is None:
            return _tr("ui.wiring.state.unused")
        if _is_int(value):
            return sensor_line_label(group, int(value), self.axis_swap)
        return "—"

    def line_descriptions(self) -> list:
        "ZH: 全部板端线的展示行（连接器+脚号、P 端口、协议通道、传感器目标、线名、状态）。 EN: Display rows for all board lines (connector+pin, P port, protocol channel, sensor target, wire name, state)."
        out = []
        for group in ("row", "col"):
            dim = self.dim(group)
            conn = self.board.connector(group)
            names = self.row_wire_names if group == "row" else self.col_wire_names
            for i in range(dim):
                v = self.targets(group)[i]
                state = self.line_state(group, i)
                out.append({
                    "group": group, "index": i, "channel": line_label(group, i),
                    "connector": conn.name,
                    "pin": int(conn.pins[i]) if (conn.pin_known and len(conn.pins) == dim) else None,
                    "p_port": (None if not conn.p_known or len(conn.p_ports) != dim or conn.p_ports[i] is None
                               else int(conn.p_ports[i])),
                    "sensor_target": None if not _is_int(v) else int(v),
                    "sensor_label": None if not _is_int(v) else sensor_line_label(group, int(v), self.axis_swap),
                    "sensor_index": None if not _is_int(v) else int(v) + 1,
                    "wire_name": names[i] if i < len(names) else "",
                    "state": state, "locked": i in self.locked(group),
                })
        return out

    # ---- undo/redo | ZH: 撤销/重做
    def _undo_fields(self) -> tuple:
        return ("row_targets", "col_targets", "axis_swap", "sensor_rows", "sensor_cols", "pose",
                "pin_source", "channel_source", "row_wire_names", "col_wire_names", "mapping_id",
                "mapping_version", "name", "tags", "notes", "recommendation", "profile_id",
                "profile_rev", "interfaces", "board_model", "source", "created_utc", "modified_utc",
                "record_source", "active_channels_known", "unused_confirmed", "locked_rows", "locked_cols")

    def _state_key(self) -> tuple:
        return (tuple(self.row_targets), tuple(self.col_targets), bool(self.axis_swap),
                int(self.sensor_rows), int(self.sensor_cols), self.pose.to_dict(),
                self.pin_source, self.channel_source, tuple(self.row_wire_names),
                tuple(self.col_wire_names), tuple(sorted(self.locked_rows)), tuple(sorted(self.locked_cols)),
                self.mapping_id, int(self.mapping_version), self.name, tuple(self.tags), self.notes,
                tuple(sorted(self.recommendation.items(), key=lambda kv: str(kv[0]))),
                self.profile_id, self.profile_rev, tuple(self.interfaces), self.board_model,
                self.board_revision, self.source, self.created_utc, self.modified_utc)

    def _capture(self) -> dict:
        snap = {}
        for f in self._undo_fields():
            v = getattr(self, f)
            if isinstance(v, list):
                v = list(v)
            elif isinstance(v, set):
                v = set(v)
            elif isinstance(v, dict):
                v = copy.deepcopy(v)
            snap[f] = v
        snap["pose"] = self.pose.to_dict()
        return snap

    def _restore(self, snap: dict):
        for f in self._undo_fields():
            if f not in snap:
                continue
            v = snap[f]
            if f == "pose":
                v = DisplayPose.from_dict(v)
            elif isinstance(v, list):
                v = list(v)
            elif isinstance(v, set):
                v = set(v)
            elif isinstance(v, dict):
                v = copy.deepcopy(v)
            setattr(self, f, v)

    def _push_undo(self):
        self._undo.append(self._capture())
        if len(self._undo) > self.UNDO_LIMIT:
            self._undo = self._undo[-self.UNDO_LIMIT:]
        self._redo.clear()

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    def undo(self) -> bool:
        if not self._undo:
            return False
        cur = self._capture()
        self._restore(self._undo.pop())
        self._redo.append(cur)
        return True

    def redo(self) -> bool:
        if not self._redo:
            return False
        cur = self._capture()
        self._restore(self._redo.pop())
        self._undo.append(cur)
        return True

    @property
    def is_dirty(self) -> bool:
        return self._state_key() != self._saved_key

    def mark_clean(self):
        self._saved_key = self._state_key()

    # ---- metadata / locks | ZH: 元数据与锁定
    def set_metadata(self, **kw):
        for key in ("name", "mapping_id", "mapping_version", "created_utc", "modified_utc",
                    "source", "record_source", "profile_id", "profile_rev"):
            if key in kw and kw[key] is not None:
                setattr(self, key, int(kw[key]) if key == "mapping_version" else str(kw[key]))
        if "tags" in kw and kw["tags"] is not None:
            self.tags = _clean_tags(kw["tags"])
        if "notes" in kw and kw["notes"] is not None:
            self.notes = _clean_name(kw["notes"], max_len=MAX_NOTE_LEN)
        if "recommendation" in kw and kw["recommendation"] is not None:
            self.recommendation = dict(kw["recommendation"] or {})
        if "interfaces" in kw and kw["interfaces"] is not None:
            self.interfaces = tuple(kw["interfaces"])
        if "board_model" in kw and kw["board_model"] is not None:
            self.board_model = int(kw["board_model"])
        if "board_revision" in kw:
            self.board_revision = kw["board_revision"]
        if "active_channels_known" in kw:
            self.active_channels_known = bool(kw["active_channels_known"])
        if "unused_confirmed" in kw:
            self.unused_confirmed = bool(kw["unused_confirmed"])

    def set_locked(self, group: str, index: int, locked: bool = True):
        idx = int(index)
        if not (0 <= idx < self.dim(group)):
            raise WiringError("target_out_of_range", f"line index {index} out of range")
        target = self.locked_rows if group == "row" else self.locked_cols
        if locked:
            target.add(idx)
        else:
            target.discard(idx)

    def clear_locks(self):
        self.locked_rows.clear()
        self.locked_cols.clear()

    # ---- edits | ZH: 编辑动作
    def set_sensor_size(self, sensor_rows: int, sensor_cols: int) -> dict:
        "ZH: 修改样片尺寸；超出新范围的原目标变为“尚未确定”，绝不静默截断或映射到 -1。 EN: Change sensor size; targets outside the new range become undetermined, never silently truncated or mapped to -1."
        sr, sc = int(sensor_rows), int(sensor_cols)
        cap_r = self.board_cols if self.axis_swap else self.board_rows
        cap_c = self.board_rows if self.axis_swap else self.board_cols
        if not (1 <= sr <= cap_r and 1 <= sc <= cap_c):
            report = LintReport()
            report.add("capacity_exceeded", group="board", where="sensor_size",
                       params={"where": "sensor", "expected": f"{'swap ' if self.axis_swap else ''}{cap_r}x{cap_c}",
                               "actual": f"{sr}x{sc}"}, hint="ui.wiring.hint.sensor_size")
            raise WiringError("capacity_exceeded", issues=report.issues)
        if (sr, sc) == (self.sensor_rows, self.sensor_cols):
            return {"changed": False, "invalidated": 0}
        old = self._capture()
        invalidated = 0
        new_row = []
        for v in self.row_targets:
            if _is_int(v) and int(v) >= (sc if self.axis_swap else sr):
                new_row.append(UNDETERMINED)
                invalidated += 1
            else:
                new_row.append(v)
        new_col = []
        for v in self.col_targets:
            if _is_int(v) and int(v) >= (sr if self.axis_swap else sc):
                new_col.append(UNDETERMINED)
                invalidated += 1
            else:
                new_col.append(v)
        self._undo.append(old)
        self._redo.clear()
        self.sensor_rows, self.sensor_cols = sr, sc
        self.row_targets, self.col_targets = new_row, new_col
        return {"changed": True, "invalidated": invalidated}

    def _validate_target(self, group: str, value: Any) -> Any:
        v = _normalize_state_value(value) if not isinstance(value, str) or value.strip().lower() not in ("unused",) else None
        if _is_int(v):
            cap = self.sensor_capacity(group)
            if v < 0 or v >= cap:
                report = LintReport()
                report.add("target_out_of_range", group=group, where=line_label(group, 0),
                           params={"where": group, "target": int(v) + 1, "expected": f"1..{cap}"},
                           hint="ui.wiring.hint.target_range")
                raise WiringError("target_out_of_range", issues=report.issues)
        return v

    def set_target(self, group: str, index: int, value: Any, *, swap_with_owner: bool = True,
                   respect_lock: bool = True) -> dict:
        """ZH: 修改单根目标；目标已被占用且 swap_with_owner=True 时与原占用端口互换；否则抛 TargetOccupied。
        EN: Change one target; when the target is occupied and swap_with_owner=True the original owner
        is swapped; otherwise TargetOccupied is raised."""
        group = "row" if str(group).startswith("r") else "col"
        idx = int(index)
        if not (0 <= idx < self.dim(group)):
            raise WiringError("target_out_of_range", f"line index {index} out of range")
        if respect_lock and idx in self.locked(group):
            raise LineLocked(group, idx)
        v = self._validate_target(group, value)
        arr = list(self.targets(group))
        old = arr[idx]
        if old == v:
            return {"changed": False, "owner": None, "swapped": False, "group": group, "line": idx}
        owner = None
        if _is_int(v):
            for k, cur in enumerate(arr):
                if k != idx and _is_int(cur) and int(cur) == int(v):
                    owner = k
                    break
        if owner is not None:
            if not swap_with_owner:
                raise TargetOccupied(group, idx, int(v), owner)
            if respect_lock and owner in self.locked(group):
                raise LineLocked(group, owner)
            self._push_undo()
            arr[idx], arr[owner] = v, old
            self._set_targets(group, arr)
            if old is None or v is None:
                self.unused_confirmed = False
            return {"changed": True, "owner": owner, "swapped": True, "group": group, "line": idx}
        self._push_undo()
        arr[idx] = v
        self._set_targets(group, arr)
        if v is None or old is None:
            self.unused_confirmed = False
        return {"changed": True, "owner": None, "swapped": False, "group": group, "line": idx}

    def swap_board_targets(self, group: str, a: int, b: int) -> dict:
        group = "row" if str(group).startswith("r") else "col"
        a, b = int(a), int(b)
        dim = self.dim(group)
        if not (0 <= a < dim and 0 <= b < dim):
            raise WiringError("target_out_of_range", "swap line index out of range")
        if a == b:
            return {"changed": False}
        if a in self.locked(group) or b in self.locked(group):
            raise LineLocked(group, a if a in self.locked(group) else b)
        arr = list(self.targets(group))
        if arr[a] == arr[b]:
            return {"changed": False}
        self._push_undo()
        arr[a], arr[b] = arr[b], arr[a]
        self._set_targets(group, arr)
        if arr[a] is None or arr[b] is None:
            self.unused_confirmed = False
        return {"changed": True, "a": a, "b": b}

    def swap_sensor_targets(self, group: str, target_a: int, target_b: int) -> dict:
        "ZH: 按传感器目标号互换两根线的目标（零基）。 EN: Swap the targets of two lines by sensor target index (0-based)."
        group = "row" if str(group).startswith("r") else "col"
        a, b = int(target_a), int(target_b)
        arr = list(self.targets(group))
        ia = next((i for i, v in enumerate(arr) if _is_int(v) and int(v) == a), None)
        ib = next((i for i, v in enumerate(arr) if _is_int(v) and int(v) == b), None)
        if ia is None or ib is None or ia == ib:
            return {"changed": False, "a": ia, "b": ib}
        if ia in self.locked(group) or ib in self.locked(group):
            raise LineLocked(group, ia if ia in self.locked(group) else ib)
        self._push_undo()
        arr[ia], arr[ib] = b, a
        self._set_targets(group, arr)
        return {"changed": True, "a": ia, "b": ib}

    def reverse_group(self, group: str) -> bool:
        "ZH: 组反序：该组已映射目标在 0..used-1 内取反（不改变已用板端通道），锁定线保持不动。 EN: Reverse a group: mapped targets invert within 0..used-1 (used board channels unchanged); locked lines stay."
        group = "row" if str(group).startswith("r") else "col"
        arr = list(self.targets(group))
        used = [int(v) for v in arr if _is_int(v)]
        n = len(used)
        if n <= 1:
            return False
        locked = self.locked(group)
        new = []
        changed = False
        for i, v in enumerate(arr):
            if _is_int(v) and i not in locked:
                nv = n - 1 - int(v)
                new.append(nv)
                if nv != v:
                    changed = True
            else:
                new.append(v)
        if not changed:
            return False
        self._push_undo()
        self._set_targets(group, new)
        return True

    def reverse_rows(self) -> bool:
        return self.reverse_group("row")

    def reverse_cols(self) -> bool:
        return self.reverse_group("col")

    def set_axis_swap(self, enabled: bool) -> bool:
        "ZH: 整组轴互换：交换逻辑尺寸与行列标签；已映射目标不变，语义按整组重新解释（不改变驱动电路）。 EN: Whole-axis swap: exchanges logical size and row/col labels; mapped targets stay, semantics are reinterpreted per whole group (driver circuit unchanged)."
        enabled = bool(enabled)
        if enabled == self.axis_swap:
            return False
        self._push_undo()
        old_sr, old_sc = self.sensor_rows, self.sensor_cols
        self.axis_swap = enabled
        self.sensor_rows, self.sensor_cols = old_sc, old_sr
        return True

    def set_pose(self, pose: Any) -> bool:
        p = DisplayPose.from_dict(pose)
        if p == self.pose:
            return False
        self._push_undo()
        self.pose = p
        return True

    def rotate_cw(self) -> bool:
        return self.set_pose(self.pose.rotate_cw())

    def mirror_horizontal(self) -> bool:
        return self.set_pose(self.pose.toggle_mirror())

    def reset_pose(self) -> bool:
        return self.set_pose(DisplayPose())

    def _electrical_basis_issues(self) -> list:
        "ZH: 电气脚位基准是否可用：脚位资料完整且目标修订已核对。 EN: Whether the electrical pin basis is usable: complete pin facts and a verified target revision."
        report = LintReport()
        if not self.board.has_full_pin_facts:
            report.add("pin_facts_unavailable", group="board", where="pin_facts",
                       params={"where": self.board.label or self.board.board_id},
                       hint="ui.wiring.hint.pin_facts_unavailable")
            return report.issues
        if self.board.qualified_revisions:
            if not self.board_revision:
                report.add("revision_unverified", group="board", where="revision",
                           params={"where": self.board.label or self.board.board_id, "actual": "—"},
                           hint="ui.wiring.hint.verify_revision")
            elif self.board_revision not in self.board.qualified_revisions:
                report.add("revision_mismatch", group="board", where="revision",
                           params={"where": self.board.label or self.board.board_id,
                                   "expected": "/".join(self.board.qualified_revisions),
                                   "actual": self.board_revision},
                           hint="ui.wiring.hint.verify_revision")
        return report.issues

    def electrical_pin_available(self) -> tuple:
        "ZH: (是否可用, 原因)；供 UI 禁用不可靠的电气脚模板。 EN: (available, reason); lets UI disable unverified electrical-pin templates."
        issues = self._electrical_basis_issues()
        if issues:
            return False, issues[0].code
        return True, ""

    def apply_template(self, kind: str = "logical_first", *, sensor_rows: int | None = None,
                       sensor_cols: int | None = None, start_pin: int = 1,
                       descending: bool = False, row_start_pin: int | None = None,
                       col_start_pin: int | None = None, row_descending: bool | None = None,
                       col_descending: bool | None = None, keep_locked: bool = True) -> dict:
        """ZH: 快速模板：logical_first（按板端逻辑前 N 路）或 electrical_pin_continuous（按连接器电气脚号连续接入，
        可选起始脚与反序，仅脚位资料完整且修订已核对）。先算整体结果；锁定线保持原值（若冲突由校验报告定位）。
        EN: Quick templates: logical_first (first N board logical channels) or electrical_pin_continuous
        (connector electrical pins continuous, with start pin and reverse; only with complete verified
        pin facts). Whole result is computed first; locked lines keep their values (conflicts are located
        by lint)."""
        kind = str(kind or "logical_first")
        if kind not in ("logical_first", "electrical_pin_continuous", "identity"):
            raise WiringError("invalid_value", f"unknown template: {kind}")
        if kind == "identity":
            kind = "logical_first"
            sensor_rows, sensor_cols = self.board_rows, self.board_cols
        sr = int(self.sensor_rows if sensor_rows is None else sensor_rows)
        sc = int(self.sensor_cols if sensor_cols is None else sensor_cols)
        cap_r = self.board_cols if self.axis_swap else self.board_rows
        cap_c = self.board_rows if self.axis_swap else self.board_cols
        if not (1 <= sr <= cap_r and 1 <= sc <= cap_c):
            report = LintReport()
            report.add("capacity_exceeded", group="board", where="sensor_size",
                       params={"where": "sensor", "expected": f"{'swap ' if self.axis_swap else ''}{cap_r}x{cap_c}",
                               "actual": f"{sr}x{sc}"}, hint="ui.wiring.hint.sensor_size")
            raise WiringError("capacity_exceeded", issues=report.issues)
        n_row_used = _expected_used_for_group("row", sr, sc, self.axis_swap)
        n_col_used = _expected_used_for_group("col", sr, sc, self.axis_swap)
        if kind == "logical_first":
            new_row = logical_first_targets(self.board_rows, n_row_used)
            new_col = logical_first_targets(self.board_cols, n_col_used)
            new_pin_source, new_channel_source = PIN_SOURCE_LOGICAL, CHANNEL_SOURCE_LOGICAL
        else:
            issues = self._electrical_basis_issues()
            if issues:
                raise WiringError(issues[0].code, issues=issues)
            r_start = start_pin if row_start_pin is None else row_start_pin
            c_start = start_pin if col_start_pin is None else col_start_pin
            r_desc = descending if row_descending is None else row_descending
            c_desc = descending if col_descending is None else col_descending
            try:
                new_row = electrical_pin_targets(self.board, "row", n_row_used, start_pin=r_start, descending=r_desc)
                new_col = electrical_pin_targets(self.board, "col", n_col_used, start_pin=c_start, descending=c_desc)
            except WiringError as exc:
                raise exc
            new_pin_source, new_channel_source = PIN_SOURCE_ELECTRICAL, CHANNEL_SOURCE_ELECTRICAL
        if keep_locked:
            for i in self.locked_rows:
                if i < len(new_row):
                    new_row[i] = self.row_targets[i]
            for j in self.locked_cols:
                if j < len(new_col):
                    new_col[j] = self.col_targets[j]
        before = (list(self.row_targets), list(self.col_targets), self.sensor_rows, self.sensor_cols,
                  self.pin_source, self.channel_source)
        after = (new_row, new_col, sr, sc, new_pin_source, new_channel_source)
        if before == after:
            return {"changed": False, "kind": kind, "sensor_rows": sr, "sensor_cols": sc,
                    "unused_rows": [i for i, v in enumerate(new_row) if v is None],
                    "unused_cols": [j for j, v in enumerate(new_col) if v is None]}
        self._push_undo()
        self.row_targets, self.col_targets = list(new_row), list(new_col)
        self.sensor_rows, self.sensor_cols = sr, sc
        self.pin_source, self.channel_source = new_pin_source, new_channel_source
        self.unused_confirmed = True
        return {"changed": True, "kind": kind, "sensor_rows": sr, "sensor_cols": sc,
                "unused_rows": [i for i, v in enumerate(new_row) if v is None],
                "unused_cols": [j for j, v in enumerate(new_col) if v is None]}

    def reset_default(self) -> bool:
        "ZH: 恢复默认：全尺寸逻辑恒等、正常轴、零姿态、逻辑脚号基准、清空线名与锁定。 EN: Restore default: full-size logical identity, normal axes, zero pose, logical pin basis, clear wire names and locks."
        old = self._capture()
        new_row = list(range(self.board_rows))
        new_col = list(range(self.board_cols))
        new_state = (new_row, new_col, False, self.board_rows, self.board_cols, DisplayPose(),
                     PIN_SOURCE_LOGICAL, CHANNEL_SOURCE_LOGICAL)
        cur_state = (list(self.row_targets), list(self.col_targets), bool(self.axis_swap),
                     self.sensor_rows, self.sensor_cols, self.pose, self.pin_source, self.channel_source)
        if new_state == cur_state and not any(self.row_wire_names) and not any(self.col_wire_names) \
                and not self.locked_rows and not self.locked_cols:
            return False
        self._undo.append(old)
        self._redo.clear()
        self.row_targets, self.col_targets = new_row, new_col
        self.axis_swap = False
        self.sensor_rows, self.sensor_cols = self.board_rows, self.board_cols
        self.pose = DisplayPose()
        self.pin_source, self.channel_source = PIN_SOURCE_LOGICAL, CHANNEL_SOURCE_LOGICAL
        self.row_wire_names = [""] * self.board_rows
        self.col_wire_names = [""] * self.board_cols
        self.locked_rows.clear()
        self.locked_cols.clear()
        self.unused_confirmed = True
        return True

    def reset_identity(self) -> dict:
        "ZH: 默认顺序：保留当前样片尺寸与姿态/轴，将当前样片尺寸下逻辑前 N 路恢复为默认顺序。 EN: Default order: keep current sensor size/pose/axes and restore logical first-N for the current sensor size."
        return self.apply_template("logical_first", keep_locked=False)

    def set_wire_name(self, group: str, index: int, name: str) -> bool:
        group = "row" if str(group).startswith("r") else "col"
        idx = int(index)
        if not (0 <= idx < self.dim(group)):
            raise WiringError("target_out_of_range", f"line index {index} out of range")
        names = self.row_wire_names if group == "row" else self.col_wire_names
        new = _clean_wire_name(name)
        if names[idx] == new:
            return False
        self._push_undo()
        names[idx] = new
        return True

    # ---- lint / diff / build | ZH: 校验、差异与构建
    def _lint_with(self, row_targets: list, col_targets: list, *, target_board: Any = None,
                   target_revision: str | None = None, target_profile_id: str | None = None,
                   target_profile_rev: int | None = None, target_map_id: int | None = None,
                   target_model: int | None = None, target_sensor_rows: int | None = None,
                   target_sensor_cols: int | None = None,
                   unused_confirmed_override: bool | None = None) -> LintReport:
        board = resolve_board_facts(target_board) if target_board is not None else self.board
        report = LintReport()
        _lint_common(report, board=board, row_to_sensor=list(row_targets), col_to_sensor=list(col_targets),
                     axis_swap=self.axis_swap, sensor_rows=self.sensor_rows, sensor_cols=self.sensor_cols,
                     pose=self.pose, pin_source=self.pin_source, channel_source=self.channel_source,
                     declared_board_id=self.board.board_id, declared_rows=self.board.rows,
                     declared_cols=self.board.cols, declared_model=self.board.model,
                     declared_interfaces=self.board.interfaces,
                     declared_profile_id=(self.profile_id if self.profile_id is not None else self.board.profile_id),
                     declared_profile_rev=(self.profile_rev if self.profile_rev is not None else self.board.profile_rev),
                     declared_map_id=self.board.map_id, declared_revision=self.board_revision,
                     target_revision=target_revision, target_profile_id=target_profile_id,
                     target_profile_rev=target_profile_rev, target_map_id=target_map_id,
                     target_model=target_model, row_wire_names=self.row_wire_names,
                     col_wire_names=self.col_wire_names)
        pin_dependent = (self.pin_source == PIN_SOURCE_ELECTRICAL or self.channel_source == CHANNEL_SOURCE_ELECTRICAL)
        if target_board is not None and target_revision is None and pin_dependent:
            report.add("revision_unverified", group="board", where="revision",
                       params={"where": "target", "actual": "—"},
                       hint="ui.wiring.hint.verify_revision")
        eff_unused = self.unused_confirmed if unused_confirmed_override is None else bool(unused_confirmed_override)
        if (any(v is None for v in row_targets) or any(v is None for v in col_targets)) and not eff_unused:
            report.add("unused_not_confirmed", group="board", where="unused",
                       params={"where": "unused", "expected": "confirmed unused list", "actual": "unconfirmed"},
                       hint="ui.wiring.hint.unused_not_confirmed")
        if target_sensor_rows is not None and target_sensor_cols is not None:
            if int(target_sensor_rows) != int(self.sensor_rows) or int(target_sensor_cols) != int(self.sensor_cols):
                report.add("sensor_size_mismatch", group="board", where="target_sensor",
                           params={"where": "target sensor", "expected": f"{self.sensor_rows}x{self.sensor_cols}",
                                   "actual": f"{target_sensor_rows}x{target_sensor_cols}"},
                           hint="ui.wiring.hint.sensor_size")
        return report

    def lint(self, target_board: Any = None, *, target_revision: str | None = None,
             target_profile_id: str | None = None, target_profile_rev: int | None = None,
             target_map_id: int | None = None, target_model: int | None = None,
             target_sensor_rows: int | None = None, target_sensor_cols: int | None = None) -> LintReport:
        "ZH: 当前草稿校验；传入 target_board 时同时核对板型/尺寸/版本/方案/接口/脚位。 EN: Lint the draft; with target_board also checks board model/size/revision/profile/interfaces/pin facts."
        return self._lint_with(self.row_targets, self.col_targets, target_board=target_board,
                               target_revision=target_revision, target_profile_id=target_profile_id,
                               target_profile_rev=target_profile_rev, target_map_id=target_map_id,
                               target_model=target_model, target_sensor_rows=target_sensor_rows,
                               target_sensor_cols=target_sensor_cols)

    def diff(self, from_map: Any = None, *, from_draft: "MappingDraft | None" = None) -> list:
        """ZH: 与已应用映射/草稿比较，返回逐项差异（用于提交前预览）；不修改任何状态。
        EN: Diff against an applied mapping/draft for pre-commit preview; never mutates state."""
        old_axis = False
        old_sr, old_sc = self.board_rows, self.board_cols
        old_row = list(range(self.board_rows))
        old_col = list(range(self.board_cols))
        old_pose = DisplayPose()
        old_pin_source = PIN_SOURCE_LOGICAL
        old_names_row = [""] * self.board_rows
        old_names_col = [""] * self.board_cols
        old_board_dims = None
        if isinstance(from_map, WiringMap):
            old_board_dims = (from_map.board.rows, from_map.board.cols)
            old_axis = bool(from_map.axis_swap)
            old_sr, old_sc = from_map.sensor_rows, from_map.sensor_cols
            old_row = list(from_map.row_to_sensor)
            old_col = list(from_map.col_to_sensor)
            old_pose = DisplayPose.from_dict(from_map.pose)
            old_pin_source = from_map.pin_source
            old_names_row = list(from_map.row_wire_names)
            old_names_col = list(from_map.col_wire_names)
        elif isinstance(from_draft, MappingDraft):
            old_board_dims = (from_draft.board_rows, from_draft.board_cols)
            old_axis = bool(from_draft.axis_swap)
            old_sr, old_sc = from_draft.sensor_rows, from_draft.sensor_cols
            old_row = list(from_draft.row_targets)
            old_col = list(from_draft.col_targets)
            old_pose = from_draft.pose
            old_pin_source = from_draft.pin_source
            old_names_row = list(from_draft.row_wire_names)
            old_names_col = list(from_draft.col_wire_names)
        out = []
        if old_board_dims and old_board_dims != (self.board_rows, self.board_cols):
            out.append({"kind": "board", "where": _tr("ui.wiring.field.board"),
                        "old": f"{old_board_dims[0]}×{old_board_dims[1]}",
                        "new": f"{self.board_rows}×{self.board_cols}"})
            return out
        if (old_sr, old_sc) != (self.sensor_rows, self.sensor_cols):
            out.append({"kind": "sensor_size", "where": _tr("ui.wiring.field.sensor_size"),
                        "old": f"{old_sr}×{old_sc}", "new": f"{self.sensor_rows}×{self.sensor_cols}"})
        if old_axis != self.axis_swap:
            out.append({"kind": "axis_swap", "where": _tr("ui.wiring.field.axis_swap"),
                        "old": _tr("ui.wiring.axis.swapped") if old_axis else _tr("ui.wiring.axis.normal"),
                        "new": _tr("ui.wiring.axis.swapped") if self.axis_swap else _tr("ui.wiring.axis.normal")})
        if old_pose != self.pose:
            out.append({"kind": "pose", "where": _tr("ui.wiring.field.pose"),
                        "old": _pose_text(old_pose), "new": _pose_text(self.pose)})
        if old_pin_source != self.pin_source:
            out.append({"kind": "pin_source", "where": _tr("ui.wiring.field.pin_source"),
                        "old": _pin_source_text(old_pin_source), "new": _pin_source_text(self.pin_source)})
        for group, old_arr, new_arr, old_ax, old_names, new_names in (
                ("row", old_row, self.row_targets, old_axis, old_names_row, self.row_wire_names),
                ("col", old_col, self.col_targets, old_axis, old_names_col, self.col_wire_names)):
            for i in range(self.dim(group)):
                a = old_arr[i] if i < len(old_arr) else UNDETERMINED
                b = new_arr[i]
                if a != b:
                    out.append({"kind": "target", "group": group, "line": i,
                                "where": line_label(group, i),
                                "old": _display_target(group, a, old_ax),
                                "new": _display_target(group, b, self.axis_swap),
                                "old_value": a, "new_value": b})
                an = old_names[i] if i < len(old_names) else ""
                bn = new_names[i] if i < len(new_names) else ""
                if an != bn:
                    out.append({"kind": "wire_name", "group": group, "line": i,
                                "where": line_label(group, i), "old": an or "—", "new": bn or "—"})
        return out

    def build_map(self, *, mapping_id: str | None = None, mapping_version: int | None = None,
                  name: str | None = None, tags: Any = None, notes: str | None = None,
                  recommendation: Mapping | None = None, frozen_utc: str | None = None,
                  source: str | None = None) -> "WiringMap":
        "ZH: 校验通过后构建不可变映射；任何 error 都抛出 WiringError，绝不部分提交。 EN: Build an immutable mapping after lint passes; any error raises WiringError and nothing is partially committed."
        report = self.lint()
        if not report.ok:
            raise WiringError("mapping_invalid", issues=report.errors,
                              detail={"issues": [i.to_dict() for i in report.errors]})
        if any(v == UNDETERMINED for v in self.row_targets + self.col_targets):
            raise WiringError("mapping_invalid", "undetermined lines remain")
        return WiringMap._construct(
            board=self.board, row_to_sensor=self.row_targets, col_to_sensor=self.col_targets,
            axis_swap=self.axis_swap, sensor_rows=self.sensor_rows, sensor_cols=self.sensor_cols,
            pose=self.pose, pin_source=self.pin_source, channel_source=self.channel_source,
            board_revision=self.board_revision, profile_id=self.profile_id, profile_rev=self.profile_rev,
            interfaces=self.interfaces, board_model=self.board_model,
            row_wire_names=self.row_wire_names, col_wire_names=self.col_wire_names,
            mapping_id=(mapping_id if mapping_id is not None else (self.mapping_id or "")),
            mapping_version=(mapping_version if mapping_version is not None else (self.mapping_version or 1)),
            name=(name if name is not None else self.name), tags=(self.tags if tags is None else tags),
            notes=(self.notes if notes is None else notes),
            recommendation=(self.recommendation if recommendation is None else recommendation),
            source=(source if source is not None else (self.source or "editor")),
            created_utc=self.created_utc or now_utc(), modified_utc=now_utc(),
            record_source=self.record_source, active_channels_known=self.active_channels_known,
            unused_confirmed=self.unused_confirmed, frozen_utc=frozen_utc)

    # ---- paste | ZH: 整排粘贴
    def preview_paste(self, group: str, text: Any, *, input_mode: str = "electrical_pin",
                      base: int = 1, start_pin: int = 1, descending: bool = False,
                      confirm_unused: bool = True, keep_locked: bool = True) -> PasteResult:
        "ZH: 预览整排粘贴（不修改草稿）：校验数量/基准/范围/重复/脚位/锁定冲突，给出逐线差异与错误位置。 EN: Preview a whole-row/column paste without mutating the draft: checks count/base/range/duplicates/pins/locks and reports per-line diff and error locations."
        group = "row" if str(group).startswith("r") else "col"
        mode = str(input_mode or "electrical_pin")
        if mode in ("pin", "electrical", "electrical_pin", "electrical_pin_order"):
            mode = "electrical_pin"
        elif mode in ("logical", "board_logical", "channel", "logical_channel"):
            mode = "board_logical"
        else:
            report = LintReport()
            report.add("invalid_value", group=group, where="input_mode",
                       params={"where": "input_mode", "target": repr(input_mode)})
            return PasteResult(ok=False, group=group, input_mode=str(input_mode), base=base,
                               issues=report.issues, message=report.issues[0].text())
        expected = _expected_used_for_group(group, self.sensor_rows, self.sensor_cols, self.axis_swap)
        report = LintReport()
        values, issues = parse_paste_values(text, expected=expected, base=base)
        report.extend(issues)
        proposed = list(self.targets(group))
        if values is not None:
            dim = self.dim(group)
            conn = self.board.connector(group)
            assign = {}
            if mode == "board_logical":
                for k in range(expected):
                    if k < dim:
                        assign[k] = values[k]
            else:
                basis_issues = self._electrical_basis_issues()
                if basis_issues:
                    report.extend(basis_issues)
                elif conn.pin_known and len(conn.pins) == dim:
                    seq = [int(start_pin) - k for k in range(expected)] if descending \
                        else [int(start_pin) + k for k in range(expected)]
                    if any(p < 1 or p > dim for p in seq) or len(set(seq)) != expected:
                        report.add("pin_range_invalid", group=group, where="pin",
                                   params={"where": "pin", "target": f"{seq[0] if seq else '—'}..{seq[-1] if seq else '—'}",
                                           "expected": f"1..{dim}"}, hint="ui.wiring.hint.paste")
                    else:
                        for k, pin in enumerate(seq):
                            try:
                                idx = list(conn.pins).index(pin)
                            except ValueError:
                                report.add("pin_mismatch", group=group, where="pin",
                                           params={"where": f"pin {pin}", "target": pin,
                                                   "expected": conn.name}, hint="ui.wiring.hint.paste")
                                continue
                            assign[idx] = values[k]
                else:
                    report.add("pin_facts_unavailable", group=group, where="pin",
                               params={"where": group}, hint="ui.wiring.hint.pin_facts_unavailable")
            if not report.errors:
                new_targets = [None] * dim if confirm_unused else list(self.targets(group))
                for idx, val in assign.items():
                    new_targets[idx] = val
                if keep_locked:
                    for idx in self.locked(group):
                        new_targets[idx] = self.targets(group)[idx]
                row_prop = new_targets if group == "row" else list(self.row_targets)
                col_prop = new_targets if group == "col" else list(self.col_targets)
                changes = []
                for i in range(dim):
                    old_v = self.targets(group)[i]
                    new_v = new_targets[i]
                    if old_v != new_v:
                        changes.append({"group": group, "line": i, "where": line_label(group, i),
                                        "old": self.describe_target(group, old_v),
                                        "new": _display_target(group, new_v, self.axis_swap),
                                        "old_value": old_v, "new_value": new_v})
                lint_rep = self._lint_with(row_prop, col_prop,
                                           unused_confirmed_override=(True if confirm_unused else None))
                report.extend(lint_rep.issues)
                if not report.errors:
                    return PasteResult(ok=True, group=group, input_mode=mode, base=int(base),
                                       expected=expected, values0=list(values), targets=new_targets,
                                       changes=changes, issues=report.issues,
                                       message=_tr("ui.wiring.paste.ready", n=len(changes)))
                return PasteResult(ok=False, group=group, input_mode=mode, base=int(base),
                                   expected=expected, values0=list(values), targets=[],
                                   changes=changes, issues=report.issues,
                                   message=report.first_error().text() if report.first_error() else "")
        return PasteResult(ok=False, group=group, input_mode=mode, base=int(base), expected=expected,
                           values0=[], targets=[], changes=[], issues=report.issues,
                           message=report.first_error().text() if report.first_error() else "")

    def apply_paste(self, group: str, text: Any, *, input_mode: str = "electrical_pin",
                    base: int = 1, start_pin: int = 1, descending: bool = False,
                    confirm_unused: bool = True, keep_locked: bool = True) -> PasteResult:
        "ZH: 整排粘贴：仅当预览完全无错误时一次性提交（单步撤销）；否则不修改草稿。 EN: Whole-row/column paste: commits atomically only when the preview has no errors (single undo step); otherwise leaves the draft untouched."
        res = self.preview_paste(group, text, input_mode=input_mode, base=base, start_pin=start_pin,
                                 descending=descending, confirm_unused=confirm_unused, keep_locked=keep_locked)
        if not res.ok:
            return res
        group = res.group
        self._push_undo()
        self._set_targets(group, res.targets)
        self.sensor_rows = int(self.sensor_rows)
        self.sensor_cols = int(self.sensor_cols)
        if confirm_unused:
            self.unused_confirmed = True
        elif any(v is None for v in self.row_targets + self.col_targets):
            self.unused_confirmed = False
        if res.input_mode == "electrical_pin":
            self.pin_source, self.channel_source = PIN_SOURCE_ELECTRICAL, CHANNEL_SOURCE_ELECTRICAL
        else:
            self.pin_source = PIN_SOURCE_LOGICAL if self.pin_source != PIN_SOURCE_CUSTOM else self.pin_source
            self.channel_source = CHANNEL_SOURCE_LOGICAL
        res.applied = True
        return res

    # ---- loading / serialization | ZH: 载入与序列化
    def load_map(self, mapping: "WiringMap", *, reset_undo: bool = True) -> "MappingDraft":
        if not isinstance(mapping, WiringMap):
            mapping = WiringMap.from_mapping_dict(mapping)
        self.board = mapping.board
        self.board_revision = mapping.board_revision
        self.sensor_rows = int(mapping.sensor_rows)
        self.sensor_cols = int(mapping.sensor_cols)
        self.row_targets = list(mapping.row_to_sensor)
        self.col_targets = list(mapping.col_to_sensor)
        self.axis_swap = bool(mapping.axis_swap)
        self.pose = DisplayPose.from_dict(mapping.pose)
        self.pin_source = mapping.pin_source
        self.channel_source = mapping.channel_source
        self.row_wire_names = list(mapping.row_wire_names)
        self.col_wire_names = list(mapping.col_wire_names)
        self.mapping_id = mapping.mapping_id
        self.mapping_version = int(mapping.mapping_version)
        self.name = mapping.name
        self.tags = tuple(mapping.tags)
        self.notes = mapping.notes
        self.recommendation = dict(mapping.recommendation)
        self.profile_id = mapping.profile_id
        self.profile_rev = mapping.profile_rev
        self.interfaces = tuple(mapping.interfaces)
        self.board_model = mapping.board_model
        self.source = mapping.source
        self.created_utc = mapping.created_utc
        self.modified_utc = mapping.modified_utc
        self.record_source = mapping.record_source
        self.active_channels_known = bool(mapping.active_channels_known)
        self.unused_confirmed = bool(mapping.unused_confirmed)
        self.locked_rows.clear()
        self.locked_cols.clear()
        if reset_undo:
            self._undo.clear()
            self._redo.clear()
        self._saved_key = self._state_key()
        return self

    def to_dict(self) -> dict:
        "ZH: 草稿自包含字典（含逐线状态、未接/未定清单、板端原始尺寸、传感器尺寸、脚位事实、基准）。 EN: Self-contained draft dict (line states, unused/undetermined lists, board raw size, sensor size, pin facts, coordinate base)."
        def arr1(vals):
            return [None if not _is_int(v) else int(v) + 1 for v in vals]
        def arr0(vals):
            return [int(v) if _is_int(v) else None for v in vals]
        def states(vals):
            return [self.line_state("row" if vals is self.row_targets else "col", i) if False else
                    (LINE_MAPPED if _is_int(v) else (LINE_UNUSED if v is None else LINE_UNDETERMINED))
                    for i, v in enumerate(vals)]
        b = self.board
        return {
            "schema": SCHEMA_DRAFT,
            "board": b.to_dict(), "board_id": b.board_id, "board_rows": b.rows, "board_cols": b.cols,
            "board_model": b.model, "board_revision": self.board_revision,
            "interfaces": list(self.interfaces), "profile_id": self.profile_id,
            "profile_rev": self.profile_rev, "map_id": b.map_id,
            "sensor_rows": int(self.sensor_rows), "sensor_cols": int(self.sensor_cols),
            "axis_swap": bool(self.axis_swap), "pose": self.pose.to_dict(),
            "coordinate_base": 1,
            "row_to_sensor": arr1(self.row_targets), "col_to_sensor": arr1(self.col_targets),
            "row_to_sensor0": arr0(self.row_targets), "col_to_sensor0": arr0(self.col_targets),
            "row_states": [LINE_MAPPED if _is_int(v) else (LINE_UNUSED if v is None else LINE_UNDETERMINED) for v in self.row_targets],
            "col_states": [LINE_MAPPED if _is_int(v) else (LINE_UNUSED if v is None else LINE_UNDETERMINED) for v in self.col_targets],
            "unused_rows0": [i for i, v in enumerate(self.row_targets) if v is None],
            "unused_cols0": [j for j, v in enumerate(self.col_targets) if v is None],
            "unused_rows1": [i + 1 for i, v in enumerate(self.row_targets) if v is None],
            "unused_cols1": [j + 1 for j, v in enumerate(self.col_targets) if v is None],
            "undetermined_rows0": [i for i, v in enumerate(self.row_targets) if v == UNDETERMINED],
            "undetermined_cols0": [j for j, v in enumerate(self.col_targets) if v == UNDETERMINED],
            "pin_facts": {"row_connector": b.row_connector.to_dict(), "col_connector": b.col_connector.to_dict(),
                          "qualified_revisions": list(b.qualified_revisions), "pin_source": b.pin_source},
            "pin_source": self.pin_source, "channel_source": self.channel_source,
            "row_wire_names": list(self.row_wire_names), "col_wire_names": list(self.col_wire_names),
            "mapping_id": self.mapping_id, "mapping_version": int(self.mapping_version),
            "name": self.name, "tags": list(self.tags), "notes": self.notes,
            "recommendation": dict(self.recommendation),
            "source": self.source, "created_utc": self.created_utc, "modified_utc": self.modified_utc,
            "record_source": self.record_source, "active_channels_known": bool(self.active_channels_known),
            "unused_confirmed": bool(self.unused_confirmed),
            "locked_rows": sorted(self.locked_rows), "locked_cols": sorted(self.locked_cols),
            "unused_confirmed_list": True,
        }

    @classmethod
    def from_dict(cls, doc: Mapping, *, board: Any = None) -> "MappingDraft":
        "ZH: 从草稿/快照/预设/映射字典重建草稿；不完整映射（含未定）也可载入。 EN: Rebuild a draft from draft/snapshot/preset/mapping dict; incomplete mappings (with undetermined lines) are allowed."
        fields, report = _parse_mapping_doc(doc, board=board)
        if board is not None:
            # Loaded into an explicit target board: keep target board dims, declared source from doc.
            target = resolve_board_facts(board)
            if (target.rows, target.cols) != (fields["board"].rows, fields["board"].cols):
                raise WiringError("size_mismatch", "mapping document board size differs from target",
                                  issues=report.errors)
        else:
            target = fields["board"]
        draft = cls(target, board_revision=fields["board_revision"],
                    sensor_rows=fields["sensor_rows"], sensor_cols=fields["sensor_cols"],
                    row_targets=fields["row_targets"], col_targets=fields["col_targets"],
                    axis_swap=fields["axis_swap"], pose=fields["pose"],
                    pin_source=fields["pin_source"], channel_source=fields["channel_source"],
                    row_wire_names=fields["row_wire_names"], col_wire_names=fields["col_wire_names"],
                    mapping_id=fields["mapping_id"], mapping_version=fields["mapping_version"],
                    name=fields["name"], tags=fields["tags"], notes=fields["notes"],
                    recommendation=fields["recommendation"], profile_id=fields["profile_id"],
                    profile_rev=fields["profile_rev"], interfaces=fields["interfaces"],
                    board_model=fields["board_model"], source=fields["source"],
                    created_utc=fields["created_utc"], modified_utc=fields["modified_utc"],
                    active_channels_known=fields["active_channels_known"],
                    unused_confirmed=fields["unused_confirmed"])
        draft.locked_rows = {int(v) for v in (doc.get("locked_rows") or []) if 0 <= int(v) < draft.board_rows}
        draft.locked_cols = {int(v) for v in (doc.get("locked_cols") or []) if 0 <= int(v) < draft.board_cols}
        draft._saved_key = draft._state_key()
        return draft


def _pose_text(pose: DisplayPose) -> str:
    rot = int(pose.rotation or 0) % 360
    if pose.mirror and rot == 0:
        return _tr("ui.wiring.pose.mirror")
    parts = []
    if rot:
        parts.append(_tr("ui.wiring.pose.rot", deg=rot))
    if pose.mirror:
        parts.append(_tr("ui.wiring.pose.mirror"))
    return " + ".join(parts) if parts else _tr("ui.wiring.pose.none")


def _pin_source_text(src: str) -> str:
    return {
        PIN_SOURCE_LOGICAL: _tr("ui.wiring.pin_source.logical"),
        PIN_SOURCE_ELECTRICAL: _tr("ui.wiring.pin_source.electrical"),
        PIN_SOURCE_CUSTOM: _tr("ui.wiring.pin_source.custom"),
    }.get(src, str(src))


def _display_target(group: str, value: Any, axis_swap: bool = False) -> str:
    if value == UNDETERMINED:
        return _tr("ui.wiring.state.undetermined")
    if value is None:
        return _tr("ui.wiring.state.unused")
    if _is_int(value):
        return sensor_line_label(group, int(value), axis_swap)
    return "—"



# ---------------------------------------------------------------------------
# Display pose helpers (vectorized) | ZH: 显示姿态辅助（向量化）
# ---------------------------------------------------------------------------
import hashlib  # noqa: E402  (kept next to the mapping object that fingerprints with it)


def _pose_vec(sr_arr, sc_arr, sr: int, sc: int, pose: DisplayPose):
    "ZH: 传感器坐标 -> 显示坐标（先水平镜像、再顺时针旋转）；返回 (dr, dc) 数组。 EN: Sensor -> display coordinates (mirror first, then clockwise rotation); returns (dr, dc) arrays."
    cc = (sc - 1 - sc_arr) if pose.mirror else sc_arr
    rr = sr_arr
    rot = int(pose.rotation or 0) % 360
    if rot == 0:
        return rr, cc
    if rot == 90:
        return cc, sr - 1 - rr
    if rot == 180:
        return sr - 1 - rr, sc - 1 - cc
    return sc - 1 - cc, rr


def _pose_inv(dr: int, dc: int, sr: int, sc: int, pose: DisplayPose) -> tuple:
    "ZH: 显示坐标 -> 传感器坐标（点击逆变换）。 EN: Display -> sensor coordinates (inverse for clicks)."
    rot = int(pose.rotation or 0) % 360
    if rot == 0:
        rr, cc = dr, dc
    elif rot == 90:
        rr, cc = sr - 1 - dc, dr
    elif rot == 180:
        rr, cc = sr - 1 - dr, sc - 1 - dc
    else:
        rr, cc = dc, sc - 1 - dr
    scc = (sc - 1 - cc) if pose.mirror else cc
    return int(rr), int(scc)


# ---------------------------------------------------------------------------
# WiringMap: immutable applied mapping with precomputed indices | ZH: 不可变已应用映射
# ---------------------------------------------------------------------------
class WiringMap:
    """ZH: 校验通过的不可变映射。原始帧始终为 (board_rows, board_cols)；apply_codes 返回传感器逻辑矩阵
    (sensor_rows, sensor_cols)，apply_display 返回显示姿态矩阵。未接板端线不参与任何索引；绝不使用 -1。
    所有变换使用预计算的一维索引，适用于逐帧整阵列变换（无 Python 双重循环）。
    EN: Validated immutable mapping. Raw frames are always (board_rows, board_cols); apply_codes returns
    the sensor logical matrix (sensor_rows, sensor_cols); apply_display returns the posed display matrix.
    Unused board lines are never indexed and -1 is never used. All transforms use precomputed 1-D
    indices suitable for whole-array per-frame transforms (no Python double loops)."""

    def __init__(self, board: Any, row_to_sensor: Any, col_to_sensor: Any, *,
                 axis_swap: bool = False, sensor_rows: int | None = None, sensor_cols: int | None = None,
                 pose: Any = None, pin_source: str = PIN_SOURCE_LOGICAL,
                 channel_source: str = CHANNEL_SOURCE_LOGICAL, board_revision: str | None = None,
                 profile_id: str | None = None, profile_rev: int | None = None,
                 interfaces: Sequence[str] | None = None, board_model: int | None = None,
                 row_wire_names: Any = None, col_wire_names: Any = None,
                 mapping_id: str = "", mapping_version: int = 1, name: str = "", tags: Any = (),
                 notes: str = "", recommendation: Mapping | None = None, source: str = "manual",
                 created_utc: str = "", modified_utc: str = "", record_source: str = "",
                 active_channels_known: bool = True, unused_confirmed: bool = True,
                 frozen_utc: str = "", _skip_validation: bool = False):
        facts = resolve_board_facts(board)
        r2s = _normalize_target_list(row_to_sensor, facts.rows, "row") if not _skip_validation else list(row_to_sensor)
        c2s = _normalize_target_list(col_to_sensor, facts.cols, "col") if not _skip_validation else list(col_to_sensor)
        if not _skip_validation:
            report = lint_mapping(
                board=facts, row_to_sensor=r2s, col_to_sensor=c2s, axis_swap=bool(axis_swap),
                sensor_rows=sensor_rows, sensor_cols=sensor_cols, pose=pose,
                pin_source=pin_source, channel_source=channel_source,
                declared_board_id=facts.board_id, declared_rows=facts.rows, declared_cols=facts.cols,
                declared_model=board_model if board_model is not None else facts.model,
                declared_interfaces=interfaces if interfaces is not None else facts.interfaces,
                declared_profile_id=profile_id if profile_id is not None else facts.profile_id,
                declared_profile_rev=profile_rev if profile_rev is not None else facts.profile_rev,
                declared_map_id=facts.map_id, declared_revision=board_revision,
                row_wire_names=row_wire_names, col_wire_names=col_wire_names)
            if not report.ok:
                raise WiringError("mapping_invalid", issues=report.errors,
                                  detail={"issues": [i.to_dict() for i in report.errors]})
        self._setup(board=facts, row_to_sensor=r2s, col_to_sensor=c2s, axis_swap=bool(axis_swap),
                    sensor_rows=sensor_rows, sensor_cols=sensor_cols, pose=pose,
                    pin_source=pin_source, channel_source=channel_source, board_revision=board_revision,
                    profile_id=profile_id, profile_rev=profile_rev, interfaces=interfaces,
                    board_model=board_model, row_wire_names=row_wire_names,
                    col_wire_names=col_wire_names, mapping_id=mapping_id,
                    mapping_version=mapping_version, name=name, tags=tags, notes=notes,
                    recommendation=recommendation, source=source, created_utc=created_utc,
                    modified_utc=modified_utc, record_source=record_source,
                    active_channels_known=active_channels_known, unused_confirmed=unused_confirmed,
                    frozen_utc=frozen_utc)

    @classmethod
    def _construct(cls, **kw) -> "WiringMap":
        obj = object.__new__(cls)
        obj._setup(**kw)
        return obj

    # -- setup --------------------------------------------------------------
    def _setup(self, *, board: BoardFacts, row_to_sensor, col_to_sensor, axis_swap, sensor_rows,
               sensor_cols, pose, pin_source, channel_source, board_revision, profile_id,
               profile_rev, interfaces, board_model, row_wire_names, col_wire_names,
               mapping_id, mapping_version, name, tags, notes, recommendation, source,
               created_utc, modified_utc, record_source, active_channels_known, unused_confirmed,
               frozen_utc):
        facts = resolve_board_facts(board)
        r2s = []
        for v in list(row_to_sensor):
            nv = _normalize_state_value(v)
            if nv == UNDETERMINED:
                raise WiringError("mapping_invalid", "applied mapping cannot contain undetermined lines")
            r2s.append(nv)
        c2s = []
        for v in list(col_to_sensor):
            nv = _normalize_state_value(v)
            if nv == UNDETERMINED:
                raise WiringError("mapping_invalid", "applied mapping cannot contain undetermined lines")
            c2s.append(nv)
        if len(r2s) != facts.rows or len(c2s) != facts.cols:
            raise WiringError("size_mismatch", "mapping array length differs from board dimensions")
        used_rows = tuple(i for i, v in enumerate(r2s) if _is_int(v))
        used_cols = tuple(j for j, v in enumerate(c2s) if _is_int(v))
        ur, uc = len(used_rows), len(used_cols)
        derived_sr, derived_sc = _sensor_dims_for_counts(ur, uc, bool(axis_swap))
        if sensor_rows is None or sensor_cols is None:
            sr, sc = derived_sr, derived_sc
        else:
            sr, sc = int(sensor_rows), int(sensor_cols)
            if (sr, sc) != (derived_sr, derived_sc):
                raise WiringError("sensor_size_mismatch",
                                  f"sensor size {sr}x{sc} does not match mapped counts ({derived_sr}x{derived_sc})")
        self.board = facts
        self.board_id = facts.board_id
        self.board_label = facts.label
        self.board_rows = int(facts.rows)
        self.board_cols = int(facts.cols)
        self.board_model = facts.model if board_model is None else int(board_model)
        self.board_revision = board_revision
        self.interfaces = tuple(facts.interfaces if interfaces is None else interfaces)
        self.profile_id = facts.profile_id if profile_id is None else (None if profile_id == "" else str(profile_id))
        self.profile_rev = facts.profile_rev if profile_rev is None else profile_rev
        self.map_id = facts.map_id
        self.axis_swap = bool(axis_swap)
        self.sensor_rows = int(sr)
        self.sensor_cols = int(sc)
        self.row_to_sensor = tuple(r2s)
        self.col_to_sensor = tuple(c2s)
        self.used_rows = used_rows
        self.used_cols = used_cols
        self.unused_rows = tuple(i for i, v in enumerate(r2s) if v is None)
        self.unused_cols = tuple(j for j, v in enumerate(c2s) if v is None)
        self.pose = DisplayPose.from_dict(pose)
        self.pin_source = str(pin_source or PIN_SOURCE_LOGICAL)
        self.channel_source = str(channel_source or CHANNEL_SOURCE_LOGICAL)
        self.row_wire_names = tuple(MappingDraft._norm_wire_names(row_wire_names, facts.rows))
        self.col_wire_names = tuple(MappingDraft._norm_wire_names(col_wire_names, facts.cols))
        self.tags = _clean_tags(tags)
        self.notes = _clean_name(notes, max_len=MAX_NOTE_LEN)
        self.recommendation = dict(recommendation or {})
        self.source = str(source or "")
        self.mapping_version = int(mapping_version or 1)
        self.record_source = str(record_source or "")
        self.active_channels_known = bool(active_channels_known)
        self.unused_confirmed = bool(unused_confirmed)
        self.frozen_utc = str(frozen_utc or "")
        self.modified_utc = str(modified_utc or created_utc or now_utc())
        self.created_utc = str(created_utc or self.modified_utc)
        self.display_rows, self.display_cols = (
            (self.sensor_cols, self.sensor_rows) if self.pose.rotation in (90, 270)
            else (self.sensor_rows, self.sensor_cols))
        self._build_indices()
        self._fingerprint = self._calc_fingerprint()
        self.mapping_id = str(mapping_id or ("map_" + self._fingerprint[:12]))
        self.name = str(name or "")
        self._unused_summary = self._make_unused_summary()

    def _calc_fingerprint(self) -> str:
        payload = {
            "board": [self.board_rows, self.board_cols, self.board_id],
            "sensor": [self.sensor_rows, self.sensor_cols],
            "axis_swap": bool(self.axis_swap),
            "row": [None if v is None else int(v) + 1 for v in self.row_to_sensor],
            "col": [None if v is None else int(v) + 1 for v in self.col_to_sensor],
            "pin_source": self.pin_source, "channel_source": self.channel_source,
        }
        return hashlib.sha1(json.dumps(payload, sort_keys=True, ensure_ascii=True).encode("utf-8")).hexdigest()

    def fingerprint(self) -> str:
        "ZH: 映射内容指纹（不含名称/时间/线名/姿态，用于“是否已应用”与去重）。 EN: Content fingerprint (excludes name/time/wire names/pose; used for applied state and dedupe)."
        return self._fingerprint

    def _build_indices(self):
        "ZH: 预计算全部一维索引（板端原始平面 -> 传感器平面 / 显示平面，以及反查），不保留 -1 索引。 EN: Precompute all 1-D indices (board raw flat -> sensor flat / display flat and inverse); no -1 indexing."
        br, bc, sr, sc = self.board_rows, self.board_cols, self.sensor_rows, self.sensor_cols
        ur, uc = len(self.used_rows), len(self.used_cols)
        rows_arr = np.asarray(self.used_rows, dtype=np.intp)
        cols_arr = np.asarray(self.used_cols, dtype=np.intp)
        r_vals = np.asarray([self.row_to_sensor[i] for i in self.used_rows], dtype=np.intp)
        c_vals = np.asarray([self.col_to_sensor[j] for j in self.used_cols], dtype=np.intp)
        src_flat = (rows_arr[:, None] * bc + cols_arr[None, :]).reshape(-1)
        if not self.axis_swap:
            dst_flat = (r_vals[:, None] * sc + c_vals[None, :]).reshape(-1)
            src_sr = np.repeat(r_vals, uc)
            src_sc = np.tile(c_vals, ur)
        else:
            dst_flat = (r_vals[:, None] + c_vals[None, :] * sc).reshape(-1)
            src_sr = np.tile(c_vals, ur)
            src_sc = np.repeat(r_vals, uc)
        self._src_flat = src_flat.astype(np.intp, copy=False)
        self._dst_flat = dst_flat.astype(np.intp, copy=False)
        inv = np.empty(sr * sc, dtype=np.intp)
        inv[dst_flat] = src_flat
        self._inv_flat = inv
        # pose-only flat arrays over sensor plane | ZH: 仅姿态的传感器平面索引
        gr, gc = np.indices((sr, sc))
        gr = gr.reshape(-1).astype(np.intp)
        gc = gc.reshape(-1).astype(np.intp)
        pdr, pdc = _pose_vec(gr, gc, sr, sc, self.pose)
        self._pose_src_flat = np.arange(sr * sc, dtype=np.intp)
        self._pose_dst_flat = (pdr * self.display_cols + pdc).astype(np.intp)
        # board -> display flat | ZH: 板端 -> 显示平面
        ddr, ddc = _pose_vec(src_sr, src_sc, sr, sc, self.pose)
        self._disp_src_flat = self._src_flat
        self._disp_dst_flat = (ddr * self.display_cols + ddc).astype(np.intp)
        # inverse lookups: sensor line -> board logical index | ZH: 传感器线 -> 板端逻辑通道
        if not self.axis_swap:
            sr2b = np.empty(sr, dtype=np.intp)
            sc2b = np.empty(sc, dtype=np.intp)
            sr2b[r_vals] = rows_arr
            sc2b[c_vals] = cols_arr
        else:
            sr2b = np.empty(sr, dtype=np.intp)
            sc2b = np.empty(sc, dtype=np.intp)
            sr2b[c_vals] = cols_arr
            sc2b[r_vals] = rows_arr
        self.sensor_row_to_board = tuple(int(v) for v in sr2b)
        self.sensor_col_to_board = tuple(int(v) for v in sc2b)

    def _make_unused_summary(self) -> dict:
        return {
            "used_rows": list(self.used_rows), "used_cols": list(self.used_cols),
            "unused_rows": list(self.unused_rows), "unused_cols": list(self.unused_cols),
            "rows_unused": [line_label("row", i) for i in self.unused_rows],
            "cols_unused": [line_label("col", j) for j in self.unused_cols],
            "unused_channels": ([line_label("row", i) for i in self.unused_rows]
                                + [line_label("col", j) for j in self.unused_cols]),
            "unused_count": len(self.unused_rows) + len(self.unused_cols),
            "undetermined_count": 0,
            "sensor_rows": self.sensor_rows, "sensor_cols": self.sensor_cols,
            "board_rows": self.board_rows, "board_cols": self.board_cols,
        }

    # -- basic info | ZH: 基本信息
    @property
    def rows(self) -> int:
        return self.board_rows

    @property
    def cols(self) -> int:
        return self.board_cols

    @property
    def sensor_size(self) -> tuple:
        return (self.sensor_rows, self.sensor_cols)

    @property
    def board_size(self) -> tuple:
        return (self.board_rows, self.board_cols)

    @property
    def is_identity(self) -> bool:
        return (not self.axis_swap and self.pose.is_identity and not self.unused_rows
                and not self.unused_cols and self.row_to_sensor == tuple(range(self.board_rows))
                and self.col_to_sensor == tuple(range(self.board_cols)))

    @property
    def has_unused(self) -> bool:
        return bool(self.unused_rows or self.unused_cols)

    def __repr__(self):
        return (f"WiringMap(id={self.mapping_id!r}, board={self.board_rows}x{self.board_cols}, "
                f"sensor={self.sensor_rows}x{self.sensor_cols}, swap={self.axis_swap}, "
                f"pose={self.pose.to_dict()}, unused={len(self.unused_rows)}+{len(self.unused_cols)})")

    def line_state(self, group: str, index: int) -> str:
        v = self.row_to_sensor[index] if group == "row" else self.col_to_sensor[index]
        return LINE_UNUSED if v is None else LINE_MAPPED

    def target(self, group: str, index: int):
        return self.row_to_sensor[index] if group == "row" else self.col_to_sensor[index]

    def unused_summary(self) -> dict:
        return dict(self._unused_summary)

    def unused_labels(self) -> dict:
        return {"rows_unused": [line_label("row", i) for i in self.unused_rows],
                "cols_unused": [line_label("col", j) for j in self.unused_cols],
                "rows_undetermined": [], "cols_undetermined": []}

    def describe_target(self, group: str, value: Any) -> str:
        if value is None:
            return _tr("ui.wiring.state.unused")
        return sensor_line_label(group, int(value), self.axis_swap)

    def describe_lines(self) -> list:
        out = []
        for group in ("row", "col"):
            dim = self.board_rows if group == "row" else self.board_cols
            conn = self.board.connector(group)
            names = self.row_wire_names if group == "row" else self.col_wire_names
            for i in range(dim):
                v = self.target(group, i)
                out.append({
                    "group": group, "index": i, "channel": line_label(group, i),
                    "connector": conn.name,
                    "pin": int(conn.pins[i]) if (conn.pin_known and len(conn.pins) == dim) else None,
                    "p_port": (None if not conn.p_known or len(conn.p_ports) != dim or conn.p_ports[i] is None
                               else int(conn.p_ports[i])),
                    "sensor_target": None if v is None else int(v),
                    "sensor_label": None if v is None else sensor_line_label(group, int(v), self.axis_swap),
                    "sensor_index": None if v is None else int(v) + 1,
                    "wire_name": names[i] if i < len(names) else "",
                    "state": "unused" if v is None else "mapped",
                })
        return out

    # -- coordinate lookups | ZH: 坐标正查/反查（零基；另有 _ui 一基包装）
    def board_to_sensor(self, board_row: int, board_col: int):
        "ZH: 板端 (0基) -> 传感器 (0基)；未接/越界返回 None。 EN: Board (0-based) -> sensor (0-based); None when unused/out of range."
        if not (0 <= int(board_row) < self.board_rows and 0 <= int(board_col) < self.board_cols):
            return None
        r = self.row_to_sensor[int(board_row)]
        c = self.col_to_sensor[int(board_col)]
        if r is None or c is None:
            return None
        if not self.axis_swap:
            return (int(r), int(c))
        return (int(c), int(r))

    def sensor_to_board(self, sensor_row: int, sensor_col: int):
        "ZH: 传感器 (0基) -> 板端 (0基)；越界返回 None。 EN: Sensor (0-based) -> board (0-based); None when out of range."
        sr, sc = int(sensor_row), int(sensor_col)
        if not (0 <= sr < self.sensor_rows and 0 <= sc < self.sensor_cols):
            return None
        if not self.axis_swap:
            return (int(self.sensor_row_to_board[sr]), int(self.sensor_col_to_board[sc]))
        return (int(self.sensor_col_to_board[sc]), int(self.sensor_row_to_board[sr]))

    def board_to_sensor_ui(self, board_row1: int, board_col1: int):
        "ZH: 一基 UI 包装：板端 (R,C) -> 传感器 (R,C)；未接返回 None。 EN: 1-based UI wrapper: board -> sensor; None when unused."
        p = self.board_to_sensor(int(board_row1) - 1, int(board_col1) - 1)
        return None if p is None else (p[0] + 1, p[1] + 1)

    def sensor_to_board_ui(self, sensor_row1: int, sensor_col1: int):
        p = self.sensor_to_board(int(sensor_row1) - 1, int(sensor_col1) - 1)
        return None if p is None else (p[0] + 1, p[1] + 1)

    def sensor_to_display(self, sensor_row: int, sensor_col: int):
        "ZH: 传感器 (0基) -> 显示 (0基)；仅视觉姿态。 EN: Sensor (0-based) -> display (0-based); visual pose only."
        sr, sc = int(sensor_row), int(sensor_col)
        if not (0 <= sr < self.sensor_rows and 0 <= sc < self.sensor_cols):
            return None
        dr, dc = _pose_inv_dummy = _pose_vec(np.asarray([sr], dtype=np.intp), np.asarray([sc], dtype=np.intp),
                                             self.sensor_rows, self.sensor_cols, self.pose)
        return (int(dr[0]), int(dc[0]))

    def display_to_sensor(self, display_row: int, display_col: int):
        "ZH: 显示 (0基) -> 传感器 (0基)（点击逆变换）。 EN: Display (0-based) -> sensor (0-based) inverse for clicks."
        dr, dc = int(display_row), int(display_col)
        if not (0 <= dr < self.display_rows and 0 <= dc < self.display_cols):
            return None
        return _pose_inv(dr, dc, self.sensor_rows, self.sensor_cols, self.pose)

    def sensor_to_display_ui(self, sensor_row1: int, sensor_col1: int):
        p = self.sensor_to_display(int(sensor_row1) - 1, int(sensor_col1) - 1)
        return None if p is None else (p[0] + 1, p[1] + 1)

    def display_to_sensor_ui(self, display_row1: int, display_col1: int):
        p = self.display_to_sensor(int(display_row1) - 1, int(display_col1) - 1)
        return None if p is None else (p[0] + 1, p[1] + 1)

    def board_to_display(self, board_row: int, board_col: int):
        p = self.board_to_sensor(board_row, board_col)
        return None if p is None else self.sensor_to_display(p[0], p[1])

    def display_to_board(self, display_row: int, display_col: int):
        p = self.display_to_sensor(display_row, display_col)
        return None if p is None else self.sensor_to_board(p[0], p[1])

    def board_to_display_ui(self, board_row1: int, board_col1: int):
        p = self.board_to_display(int(board_row1) - 1, int(board_col1) - 1)
        return None if p is None else (p[0] + 1, p[1] + 1)

    def display_to_board_ui(self, display_row1: int, display_col1: int):
        p = self.display_to_board(int(display_row1) - 1, int(display_col1) - 1)
        return None if p is None else (p[0] + 1, p[1] + 1)

    def raw_index_for_sensor(self, sensor_row: int, sensor_col: int):
        "ZH: 传感器点对应的板端原始扁平索引 (i*board_cols+j)；越界 None。用于趋势/选点直接读原始帧。 EN: Flat board raw index (i*board_cols+j) for a sensor point; None when out of range. Used by trend/selection to read raw frames."
        p = self.sensor_to_board(sensor_row, sensor_col)
        return None if p is None else int(p[0]) * self.board_cols + int(p[1])

    def raw_rc_for_sensor(self, sensor_row: int, sensor_col: int):
        return self.sensor_to_board(sensor_row, sensor_col)

    def raw_index_for_display(self, display_row: int, display_col: int):
        p = self.display_to_sensor(display_row, display_col)
        if p is None:
            return None
        return self.raw_index_for_sensor(p[0], p[1])

    def raw_indices_for_sensor_points(self, points: Iterable[Sequence[int]]) -> list:
        "ZH: 批量把传感器 0 基点转成原始扁平索引（选点/趋势/告警共用）。 EN: Batch-convert 0-based sensor points to raw flat indices (shared by selection/trend/alarm)."
        return [self.raw_index_for_sensor(int(p[0]), int(p[1])) for p in points]

    def map_points(self, points: Iterable[Sequence[int]], *, src: str = "board", dst: str = "sensor") -> list:
        """ZH: 通用点映射（0基），src/dst ∈ board|sensor|display；板端未接点映射为 None。
        EN: Generic 0-based point mapping, src/dst in board|sensor|display; unused board points map to None."""
        src = {"raw": "board", "board_raw": "board", "board_logical": "board"}.get(str(src), str(src))
        dst = {"raw": "board", "board_raw": "board", "board_logical": "board"}.get(str(dst), str(dst))
        if src not in ("board", "sensor", "display") or dst not in ("board", "sensor", "display"):
            raise WiringError("invalid_value", f"unsupported coordinate space: {src} -> {dst}")
        out = []
        for pt in points:
            a, b = int(pt[0]), int(pt[1])
            # normalize to sensor first | ZH: 先归一到传感器坐标
            if src == "board":
                p = self.board_to_sensor(a, b)
            elif src == "sensor":
                p = (a, b) if (0 <= a < self.sensor_rows and 0 <= b < self.sensor_cols) else None
            else:
                p = self.display_to_sensor(a, b)
            if p is None:
                out.append(None)
                continue
            if dst == "sensor":
                out.append((int(p[0]), int(p[1])))
            elif dst == "board":
                q = self.sensor_to_board(p[0], p[1])
                out.append(None if q is None else (int(q[0]), int(q[1])))
            else:
                q = self.sensor_to_display(p[0], p[1])
                out.append(None if q is None else (int(q[0]), int(q[1])))
        return out

    def transform_selection(self, cells: Iterable[Sequence[int]], *, src: str = "sensor",
                            dst: str = "board") -> dict:
        "ZH: 选区/反查辅助：返回转换后的点、原始扁平索引与未映射列表。 EN: Selection/back-lookup helper: converted points, raw flat indices and unmapped list."
        pts = list(cells)
        mapped = self.map_points(pts, src=src, dst=dst)
        raw = []
        for p in mapped:
            if p is None:
                raw.append(None)
            elif dst == "board":
                raw.append(int(p[0]) * self.board_cols + int(p[1]))
            else:
                b = self.sensor_to_board(p[0], p[1])
                raw.append(None if b is None else int(b[0]) * self.board_cols + int(b[1]))
        return {"src": src, "dst": dst, "points": mapped, "raw_indices": raw,
                "unmapped": [list(pts[i]) for i, p in enumerate(mapped) if p is None]}

    # -- frame transforms (vectorized, precomputed) | ZH: 帧级变换（预计算、向量化）
    @staticmethod
    def _flat_apply(codes, src_flat, dst_flat, in_shape, out_shape, *, dtype=None):
        arr = np.asarray(codes)
        in_n = int(in_shape[0] * in_shape[1])
        out_n = int(out_shape[0] * out_shape[1])
        if arr.ndim == 1:
            if arr.size != in_n:
                raise ValueError(f"expected {in_n} values, got {arr.size}")
            flat = arr.reshape(1, in_n)
            squeeze = True
        elif arr.ndim >= 2 and tuple(arr.shape[-2:]) == tuple(in_shape):
            flat = arr.reshape(-1, in_n)
            squeeze = False
        else:
            raise ValueError(f"expected shape (..., {in_shape[0]}, {in_shape[1]}), got {arr.shape}")
        out_dtype = dtype if dtype is not None else arr.dtype
        out = np.empty((flat.shape[0], out_n), dtype=out_dtype)
        out[:, dst_flat] = flat[:, src_flat]
        if squeeze:
            return out.reshape(out_shape)
        return out.reshape(tuple(arr.shape[:-2]) + tuple(out_shape))

    def apply_codes(self, codes):
        """ZH: 原始板端码/矩阵 (..., BR, BC) -> 传感器坐标 (..., SR, SC)；仅取已用行/列，未接位置不参与索引。
        质量码、无效原因与 R16 原码随同一点移动。EN: Raw board codes/matrix -> sensor coordinates;
        only used rows/cols are indexed, unused cells never participate. Quality/invalid reasons and raw
        R16 codes travel with the same point."""
        return self._flat_apply(codes, self._src_flat, self._dst_flat,
                                (self.board_rows, self.board_cols), (self.sensor_rows, self.sensor_cols))

    def apply_r16(self, codes):
        "ZH: R16 原码变换（同 apply_codes，语义别名）。 EN: Raw R16 code transform (alias of apply_codes)."
        return self.apply_codes(codes)

    def apply_quality_ids(self, quality_ids):
        "ZH: 已计算的质量码 ID (..., BR, BC) 按同一点变换。 EN: Transform precomputed quality IDs with the same point mapping."
        return self.apply_codes(quality_ids)

    def apply_quality(self, codes):
        "ZH: 从原始板端码计算质量/无效原因并变换到传感器坐标（uint8：0 正常、1 保留、2 饱和、3 超量程、4 无效）。 EN: Compute quality/invalid reasons from raw board codes and transform to sensor coords (uint8: 0 ok, 1 reserved, 2 saturated, 3 over-range, 4 invalid)."
        return self.apply_codes(r16.quality_codes(codes))

    def apply_ohms(self, codes):
        "ZH: 解码 R16 为欧姆并按传感器坐标重排（无效点为 NaN）。 EN: Decode R16 to ohm and reorder to sensor coordinates (invalid points are NaN)."
        return self.apply_codes(r16.decode_codes(codes))

    def apply_pose(self, sensor_matrix):
        "ZH: 传感器逻辑矩阵 -> 显示姿态矩阵（仅视觉，可选）。 EN: Sensor logical matrix -> posed display matrix (visual only, optional)."
        return self._flat_apply(sensor_matrix, self._pose_src_flat, self._pose_dst_flat,
                                (self.sensor_rows, self.sensor_cols), (self.display_rows, self.display_cols))

    def restore_pose(self, display_matrix):
        "ZH: 显示姿态矩阵 -> 传感器逻辑矩阵（逆变换）。 EN: Posed display matrix -> sensor logical matrix (inverse)."
        return self._flat_apply(display_matrix, self._pose_dst_flat, self._pose_src_flat,
                                (self.display_rows, self.display_cols), (self.sensor_rows, self.sensor_cols))

    def apply_display(self, codes, *, include_pose: bool = True):
        """ZH: 一步板端原始帧 -> 显示矩阵（含姿态）；include_pose=False 时仅映射不旋转。导出编号绝不受姿态影响。
        EN: One-step board raw frame -> display matrix (with pose); include_pose=False maps without pose.
        Export numbering is never affected by pose."""
        if not include_pose:
            return self.apply_codes(codes)
        return self._flat_apply(codes, self._disp_src_flat, self._disp_dst_flat,
                                (self.board_rows, self.board_cols), (self.display_rows, self.display_cols))

    def restore_codes(self, sensor_codes, *, fill=0xFFFF, dtype=None):
        "ZH: 传感器坐标矩阵还原到板端原始矩阵（未接位置填 fill，仅供测试/只读诊断；不用于重写记录）。 EN: Restore sensor-coordinate matrix back to the board raw matrix (unused filled with fill; tests/read-only diagnostics only, never used to rewrite records)."
        arr = np.asarray(sensor_codes)
        if arr.ndim != 2 or tuple(arr.shape) != (self.sensor_rows, self.sensor_cols):
            raise ValueError(f"expected ({self.sensor_rows}, {self.sensor_cols}) matrix, got {arr.shape}")
        out = np.full((self.board_rows, self.board_cols), fill, dtype=(dtype or arr.dtype))
        out.reshape(-1)[self._src_flat] = arr.reshape(-1)[self._dst_flat]
        return out

    def board_diagnostic(self, codes, *, fill_unused=0xFFFF):
        "ZH: 只读板端原始视图：保留原始帧；未接交叉点以 fill_unused 灰显标记（不改变输入）。 EN: Read-only board raw view: preserves the raw frame; unused crossings are filled with fill_unused for greying out (input unchanged)."
        arr = np.asarray(codes)
        if tuple(arr.shape) != (self.board_rows, self.board_cols):
            raise ValueError(f"expected ({self.board_rows}, {self.board_cols}) board frame")
        out = arr.copy()
        mask = self.diagnostic_mask()
        out[~mask] = fill_unused
        return out

    def diagnostic_mask(self) -> np.ndarray:
        "ZH: 布尔掩码 (BR, BC)：True=已用交叉点，False=未接。无 -1 索引。 EN: Boolean mask (BR, BC): True=used crossing, False=unused. No -1 indexing."
        mask = np.zeros((self.board_rows, self.board_cols), dtype=bool)
        mask[np.ix_(np.asarray(self.used_rows, dtype=np.intp), np.asarray(self.used_cols, dtype=np.intp))] = True
        return mask

    def apply_for_export(self, codes, coordinate_system: str = "sensor"):
        "ZH: 08 CSV/导出入口：sensor 默认按传感器坐标；board_raw 保留板端原始坐标。屏幕姿态从不改变导出编号。 EN: 08 CSV/export entry: sensor (default) exports sensor coords; board_raw keeps raw board coords. Screen pose never changes export numbering."
        cs = _norm_coordinate_system(coordinate_system)
        if cs == "sensor":
            return self.apply_codes(codes)
        arr = np.asarray(codes)
        if arr.ndim == 1:
            if arr.size != self.board_rows * self.board_cols:
                raise ValueError("board frame size mismatch")
            return arr.reshape(self.board_rows, self.board_cols).copy()
        if arr.ndim >= 2 and tuple(arr.shape[-2:]) == (self.board_rows, self.board_cols):
            return arr.copy()
        raise ValueError(f"expected board frame (..., {self.board_rows}, {self.board_cols}), got {arr.shape}")

    def export_point_count(self, coordinate_system: str = "sensor") -> int:
        cs = _norm_coordinate_system(coordinate_system)
        return self.sensor_rows * self.sensor_cols if cs == "sensor" else self.board_rows * self.board_cols

    # -- serialization / snapshot | ZH: 序列化与自包含快照
    def _channels(self) -> list:
        out = []
        for group in ("row", "col"):
            dim = self.board_rows if group == "row" else self.board_cols
            names = self.row_wire_names if group == "row" else self.col_wire_names
            for i in range(dim):
                v = self.target(group, i)
                out.append({"group": group, "board": i + 1,
                            "target": None if v is None else int(v) + 1,
                            "state": "unused" if v is None else "mapped",
                            "channel": line_label(group, i),
                            "wire_name": names[i] if i < len(names) else ""})
        return out

    def snapshot(self, frozen_utc: str | None = None) -> dict:
        """ZH: 自包含快照（一基数组 + 零基派生 + 反查 + 未接清单 + 脚位事实 + 姿态 + 坐标系）；
        可独立还原，不依赖预设库或当前设备。EN: Self-contained snapshot (1-based arrays + 0-based
        derivatives + inverse + unused lists + pin facts + pose + coordinate system); restorable
        independently of the preset store or current device."""
        b = self.board
        r1 = [None if v is None else int(v) + 1 for v in self.row_to_sensor]
        c1 = [None if v is None else int(v) + 1 for v in self.col_to_sensor]
        r0 = [None if v is None else int(v) for v in self.row_to_sensor]
        c0 = [None if v is None else int(v) for v in self.col_to_sensor]
        inv_r1 = [int(v) + 1 for v in self.sensor_row_to_board]
        inv_c1 = [int(v) + 1 for v in self.sensor_col_to_board]
        return {
            "schema": SCHEMA_SNAPSHOT,
            "kind": "wiring_snapshot",
            "mapping_id": self.mapping_id, "mapping_version": int(self.mapping_version),
            "version": int(self.mapping_version),
            "name": self.name, "tags": list(self.tags), "notes": self.notes,
            "source": self.source, "record_source": self.record_source,
            "created_utc": self.created_utc, "modified_utc": self.modified_utc,
            "frozen_utc": str(frozen_utc or self.frozen_utc or now_utc()),
            "board_id": b.board_id, "board_label": b.label, "board_model": self.board_model,
            "board_rows": self.board_rows, "board_cols": self.board_cols,
            "board_revision": self.board_revision,
            "interfaces": list(self.interfaces), "profile_id": self.profile_id,
            "profile_rev": self.profile_rev, "map_id": self.map_id,
            "board": {"board_id": b.board_id, "label": b.label, "model": b.model,
                      "rows": b.rows, "cols": b.cols, "revision": self.board_revision,
                      "interfaces": list(b.interfaces), "map_id": b.map_id,
                      "profile_id": b.profile_id, "profile_rev": b.profile_rev,
                      "pin_source": b.pin_source, "qualified_revisions": list(b.qualified_revisions),
                      "bidirectional": bool(b.bidirectional), "can_apply_roles": bool(b.can_apply_roles)},
            "pin_facts": {"board_id": b.board_id, "row_connector": b.row_connector.to_dict(),
                          "col_connector": b.col_connector.to_dict(),
                          "qualified_revisions": list(b.qualified_revisions),
                          "pin_source": b.pin_source},
            "row_connector": b.row_connector.to_dict(), "col_connector": b.col_connector.to_dict(),
            "qualified_revisions": list(b.qualified_revisions),
            "pin_source": self.pin_source, "channel_source": self.channel_source,
            "coordinate_base": 1, "coordinate_system": "sensor", "board_coordinate_system": "board_raw",
            "sensor_rows": self.sensor_rows, "sensor_cols": self.sensor_cols,
            "sensor_size": [self.sensor_rows, self.sensor_cols],
            "board_size": [self.board_rows, self.board_cols],
            "axis_swap": bool(self.axis_swap),
            "pose": self.pose.to_dict(),
            "display_rows": self.display_rows, "display_cols": self.display_cols,
            "row_to_sensor": r1, "col_to_sensor": c1,
            "row_to_sensor0": r0, "col_to_sensor0": c0,
            "sensor_row_to_board": inv_r1, "sensor_col_to_board": inv_c1,
            "sensor_row_to_board0": [int(v) for v in self.sensor_row_to_board],
            "sensor_col_to_board0": [int(v) for v in self.sensor_col_to_board],
            "unused_rows0": list(self.unused_rows), "unused_cols0": list(self.unused_cols),
            "unused_board_rows": [int(i) + 1 for i in self.unused_rows],
            "unused_board_cols": [int(j) + 1 for j in self.unused_cols],
            "undetermined_rows0": [], "undetermined_cols0": [],
            "undetermined_board_rows": [], "undetermined_board_cols": [],
            "unused_confirmed": bool(self.unused_confirmed),
            "active_channels_known": bool(self.active_channels_known),
            "mapping_complete": True,
            "row_wire_names": list(self.row_wire_names), "col_wire_names": list(self.col_wire_names),
            "channels": self._channels(),
            "recommendation": dict(self.recommendation),
            "direction_note": "FWD/REV DATA is already normalized by the protocol; mapping never transposes for REV",
            "rotation_does_not_change_export": True,
            "absolute_pins_inferred": False,
            "unused_note": "unused board lines are not indexed; they are excluded from logical points, stats, alarms and pressure conversion",
        }

    def to_dict(self) -> dict:
        return self.snapshot()

    def mapping_dict(self) -> dict:
        return self.snapshot()

    def export_metadata(self, coordinate_system: str = "sensor") -> dict:
        "ZH: 供 08 CSV 元数据使用的映射描述（坐标系、完整对应表、版本、方向、未接与坏点说明）。 EN: Mapping metadata for 08 CSV export (coordinate system, full correspondence table, version, direction, unused/bad-point notes)."
        cs = _norm_coordinate_system(coordinate_system)
        snap = self.snapshot()
        extra = {
            "schema": SCHEMA_EXPORT,
            "coordinate_system": cs,
            "coordinate_system_label": ("sensor" if cs == "sensor" else "board_raw"),
            "export_rows": self.sensor_rows if cs == "sensor" else self.board_rows,
            "export_cols": self.sensor_cols if cs == "sensor" else self.board_cols,
            "export_point_count": self.export_point_count(cs),
            "board_point_count": self.board_rows * self.board_cols,
            "unused_excluded_from_export": (cs == "sensor" and self.has_unused),
            "bad_points_stay_at_their_coordinates": True,
            "pose_does_not_change_export": True,
            "mapping_table": self.export_mapping_table(),
        }
        out = dict(snap)
        out.update(extra)
        return out

    def export_mapping_table(self) -> list:
        "ZH: 导出对应表：传感器坐标(1基) -> 板端 R/C、连接器/脚、P 端口；未接行/列单独列出。 EN: Export mapping table: sensor coords (1-based) -> board R/C, connector/pin, P port; unused rows/cols listed separately."
        rows = []
        for sr in range(self.sensor_rows):
            for sc in range(self.sensor_cols):
                b = self.sensor_to_board(sr, sc)
                if b is None:
                    continue
                i, j = b
                rc = self.board.row_connector
                cc = self.board.col_connector
                rows.append({
                    "sensor_row": sr + 1, "sensor_col": sc + 1,
                    "board_row": int(i) + 1, "board_col": int(j) + 1,
                    "board_row_channel": line_label("row", int(i)),
                    "board_col_channel": line_label("col", int(j)),
                    "row_connector": rc.name,
                    "row_pin": (int(rc.pins[i]) if rc.pin_known and len(rc.pins) == self.board_rows else None),
                    "row_p_port": (None if not rc.p_known or len(rc.p_ports) != self.board_rows or rc.p_ports[i] is None else int(rc.p_ports[i])),
                    "col_connector": cc.name,
                    "col_pin": (int(cc.pins[j]) if cc.pin_known and len(cc.pins) == self.board_cols else None),
                    "col_p_port": (None if not cc.p_known or len(cc.p_ports) != self.board_cols or cc.p_ports[j] is None else int(cc.p_ports[j])),
                })
        return rows

    # -- friendly constructors | ZH: 友好构造入口
    @classmethod
    def _build_simple(cls, facts: BoardFacts, row_targets, col_targets, sensor_rows, sensor_cols, *,
                      axis_swap: bool = False, pose: Any = None, pin_source: str = PIN_SOURCE_LOGICAL,
                      channel_source: str = CHANNEL_SOURCE_LOGICAL, board_revision: str | None = None,
                      **kw) -> "WiringMap":
        report = lint_mapping(board=facts, row_to_sensor=row_targets, col_to_sensor=col_targets,
                              axis_swap=axis_swap, sensor_rows=sensor_rows, sensor_cols=sensor_cols,
                              pose=pose, pin_source=pin_source, channel_source=channel_source,
                              declared_board_id=facts.board_id, declared_rows=facts.rows,
                              declared_cols=facts.cols, declared_model=facts.model,
                              declared_interfaces=facts.interfaces, declared_profile_id=facts.profile_id,
                              declared_profile_rev=facts.profile_rev, declared_map_id=facts.map_id,
                              declared_revision=board_revision,
                              row_wire_names=kw.get("row_wire_names"), col_wire_names=kw.get("col_wire_names"))
        if not report.ok:
            raise WiringError("mapping_invalid", issues=report.errors,
                              detail={"issues": [i.to_dict() for i in report.errors]})
        return cls._construct(
            board=facts, row_to_sensor=list(row_targets), col_to_sensor=list(col_targets),
            axis_swap=bool(axis_swap), sensor_rows=sensor_rows, sensor_cols=sensor_cols, pose=pose,
            pin_source=pin_source, channel_source=channel_source, board_revision=board_revision,
            profile_id=kw.get("profile_id"), profile_rev=kw.get("profile_rev"),
            interfaces=kw.get("interfaces"), board_model=kw.get("board_model"),
            row_wire_names=kw.get("row_wire_names"), col_wire_names=kw.get("col_wire_names"),
            mapping_id=kw.get("mapping_id", ""), mapping_version=kw.get("mapping_version", 1),
            name=kw.get("name", ""), tags=kw.get("tags", ()), notes=kw.get("notes", ""),
            recommendation=kw.get("recommendation"), source=kw.get("source", "manual"),
            created_utc=kw.get("created_utc", ""), modified_utc=kw.get("modified_utc", ""),
            record_source=kw.get("record_source", ""),
            active_channels_known=kw.get("active_channels_known", True),
            unused_confirmed=kw.get("unused_confirmed", True), frozen_utc=kw.get("frozen_utc", ""))

    @classmethod
    def identity(cls, rows_or_board: Any = None, cols: int | None = None, *, board: Any = None,
                 sensor_rows: int | None = None, sensor_cols: int | None = None, **kw) -> "WiringMap":
        "ZH: 默认逻辑恒等映射（全尺寸）；也接受自定义 rows, cols。 EN: Default logical identity mapping (full size); also accepts explicit rows, cols."
        if board is not None:
            facts = resolve_board_facts(board)
        elif isinstance(rows_or_board, (BoardFacts, str, Mapping)):
            facts = resolve_board_facts(rows_or_board)
        else:
            r = int(rows_or_board or 0)
            c = int(cols or 0)
            facts = custom_board(r, c)
        sr = facts.rows if sensor_rows is None else int(sensor_rows)
        sc = facts.cols if sensor_cols is None else int(sensor_cols)
        row_t = logical_first_targets(facts.rows, sr)
        col_t = logical_first_targets(facts.cols, sc)
        return cls._build_simple(facts, row_t, col_t, sr, sc, **kw)

    @classmethod
    def logical_first(cls, board: Any, sensor_rows: int, sensor_cols: int, **kw) -> "WiringMap":
        "ZH: 逻辑前 N 路模板映射（其余确认未接）。 EN: Logical first-N template mapping (rest confirmed unused)."
        facts = resolve_board_facts(board)
        return cls._build_simple(facts, logical_first_targets(facts.rows, sensor_rows),
                                 logical_first_targets(facts.cols, sensor_cols),
                                 sensor_rows, sensor_cols, **kw)

    @classmethod
    def electrical_pin_order(cls, board: Any, sensor_rows: int | None = None, sensor_cols: int | None = None, *,
                             start_pin: int = 1, descending: bool = False, board_revision: str | None = None,
                             **kw) -> "WiringMap":
        "ZH: 按连接器电气脚号连续接入的映射（仅在已核对脚位资料与硬件版本时可用）。 EN: Mapping for connector electrical-pin continuous access (only with verified pin facts and hardware revision)."
        facts = resolve_board_facts(board)
        sr = facts.rows if sensor_rows is None else int(sensor_rows)
        sc = facts.cols if sensor_cols is None else int(sensor_cols)
        n_row = _expected_used_for_group("row", sr, sc, False)
        n_col = _expected_used_for_group("col", sr, sc, False)
        row_t = electrical_pin_targets(facts, "row", n_row, start_pin=start_pin, descending=descending)
        col_t = electrical_pin_targets(facts, "col", n_col, start_pin=start_pin, descending=descending)
        return cls._build_simple(facts, row_t, col_t, sr, sc, pin_source=PIN_SOURCE_ELECTRICAL,
                                 channel_source=CHANNEL_SOURCE_ELECTRICAL,
                                 board_revision=board_revision, **kw)

    @classmethod
    def from_1based(cls, row_to_sensor: Sequence, col_to_sensor: Sequence, *, board: Any = None,
                    rows: int | None = None, cols: int | None = None, **kw) -> "WiringMap":
        "ZH: 从一基目标数组（None=未接）构建；0 视为无效。 EN: Build from 1-based target arrays (None=unused); 0 is invalid."
        facts = resolve_board_facts(board) if board is not None else custom_board(int(rows or 0), int(cols or 0))
        report = LintReport()
        r = _parse_targets_from_doc({"row_to_sensor": list(row_to_sensor), "coordinate_base": 1},
                                    report, dim=facts.rows, group="row")
        c = _parse_targets_from_doc({"col_to_sensor": list(col_to_sensor), "coordinate_base": 1},
                                    report, dim=facts.cols, group="col")
        if report.errors:
            raise WiringError("mapping_invalid", issues=report.errors)
        sr = kw.pop("sensor_rows", None)
        sc = kw.pop("sensor_cols", None)
        return cls._build_simple(facts, r, c, sr, sc, **kw)

    @classmethod
    def from_0based(cls, row_to_sensor: Sequence, col_to_sensor: Sequence, *, board: Any = None,
                    rows: int | None = None, cols: int | None = None, **kw) -> "WiringMap":
        "ZH: 从零基目标数组（None=未接）构建。 EN: Build from 0-based target arrays (None=unused)."
        facts = resolve_board_facts(board) if board is not None else custom_board(int(rows or 0), int(cols or 0))
        sr = kw.get("sensor_rows")
        sc = kw.get("sensor_cols")
        return cls._build_simple(facts, list(row_to_sensor), list(col_to_sensor), sr, sc, **kw)

    @classmethod
    def from_mapping_dict(cls, doc: Any, *, board: Any = None, check_compat: bool = True,
                          frozen_utc: str | None = None) -> "WiringMap":
        "ZH: 从映射/快照/预设字典构建（显式基准、完整校验、拒绝部分/未定数据）。 EN: Build from mapping/snapshot/preset dict (explicit base, full validation, rejects partial/undetermined data)."
        fields, report = _parse_mapping_doc(doc, board=board)
        if report.errors:
            raise WiringError("mapping_invalid", issues=report.errors,
                              detail={"issues": [i.to_dict() for i in report.errors]})
        return _build_from_fields(fields, check_compat=check_compat, frozen_utc=frozen_utc)

    @classmethod
    def from_snapshot(cls, doc: Any) -> "WiringMap":
        "ZH: 自包含快照还原（回放/删除预设后仍可还原；跳过版本兼容检查但保留结构/双射/边界校验）。 EN: Restore from a self-contained snapshot (replay survives preset deletion; skips revision compatibility but keeps structure/bijection/range checks)."
        if not isinstance(doc, Mapping):
            raise WiringError("snapshot_invalid", "snapshot must be an object")
        if doc.get("schema") == SCHEMA_PRESET or ("mapping" in doc and isinstance(doc.get("mapping"), Mapping)):
            return cls.from_preset(doc)
        fields, report = _parse_mapping_doc(doc, board=None)
        if report.errors:
            raise WiringError("snapshot_invalid", issues=report.errors,
                              detail={"issues": [i.to_dict() for i in report.errors]})
        return _build_from_fields(fields, check_compat=False, frozen_utc=doc.get("frozen_utc") if isinstance(doc, Mapping) else None)

    @classmethod
    def from_preset(cls, preset: Any) -> "WiringMap":
        "ZH: 从 WiringPreset 或预设字典构建（保留预设 ID/版本/名称/标签/备注/推荐搭配）。 EN: Build from a WiringPreset or preset dict (keeps id/version/name/tags/notes/recommendation)."
        if isinstance(preset, WiringPreset):
            preset = preset.to_dict()
        if not isinstance(preset, Mapping) or not isinstance(preset.get("mapping"), Mapping):
            raise WiringError("preset_corrupt", "preset document must contain mapping")
        merged = dict(preset.get("mapping") or {})
        merged.update({
            "schema": SCHEMA_SNAPSHOT,
            "mapping_id": str(preset.get("id") or merged.get("mapping_id") or ""),
            "mapping_version": int(preset.get("version") or merged.get("mapping_version") or 1),
            "name": str(preset.get("name") or merged.get("name") or ""),
            "tags": list(preset.get("tags") or merged.get("tags") or []),
            "notes": str(preset.get("notes") or merged.get("notes") or ""),
            "created_utc": preset.get("created_utc") or merged.get("created_utc") or "",
            "modified_utc": preset.get("modified_utc") or merged.get("modified_utc") or "",
            "recommendation": dict(preset.get("recommendation") or merged.get("recommendation") or {}),
            "source": "preset",
        })
        fields, report = _parse_mapping_doc(merged, board=None)
        if report.errors:
            raise WiringError("preset_corrupt", issues=report.errors)
        return _build_from_fields(fields, check_compat=False)

    @classmethod
    def legacy_identity(cls, rows: int, cols: int, *, board_id: str = "legacy",
                        reason: str = "legacy_record_no_mapping", **kw) -> "WiringMap":
        "ZH: 旧记录缺少用户映射时按旧规则恒等（保留原始尺寸；未知板型由调用方标未识别）。 EN: Legacy identity fallback for old records without user mapping (raw size kept; caller marks unknown boards unrecognized)."
        r, c = int(rows), int(cols)
        facts = custom_board(r, c, board_id=board_id, label=board_id or "legacy", map_id=1,
                             interfaces=(), qualified_revisions=())
        return cls._build_simple(facts, list(range(r)), list(range(c)), r, c,
                                 source="legacy_identity", mapping_id=f"legacy_{r}x{c}",
                                 mapping_version=1, notes=reason, **kw)

    def with_pose(self, pose: Any) -> "WiringMap":
        "ZH: 返回仅改变显示姿态的新映射（不改变映射/导出）；返回新对象。 EN: Return a new map with display pose changed only (mapping/export unchanged)."
        new_pose = DisplayPose.from_dict(pose)
        if new_pose == self.pose:
            return self
        return WiringMap._construct(
            board=self.board, row_to_sensor=list(self.row_to_sensor), col_to_sensor=list(self.col_to_sensor),
            axis_swap=self.axis_swap, sensor_rows=self.sensor_rows, sensor_cols=self.sensor_cols,
            pose=new_pose, pin_source=self.pin_source, channel_source=self.channel_source,
            board_revision=self.board_revision, profile_id=self.profile_id, profile_rev=self.profile_rev,
            interfaces=self.interfaces, board_model=self.board_model,
            row_wire_names=self.row_wire_names, col_wire_names=self.col_wire_names,
            mapping_id=self.mapping_id, mapping_version=self.mapping_version, name=self.name,
            tags=self.tags, notes=self.notes, recommendation=self.recommendation,
            source=self.source, created_utc=self.created_utc, modified_utc=self.modified_utc,
            record_source=self.record_source, active_channels_known=self.active_channels_known,
            unused_confirmed=self.unused_confirmed, frozen_utc=self.frozen_utc)

    def with_axis_swap(self, enabled: bool | None = None) -> "WiringMap":
        "ZH: 返回整组轴互换后的新映射：交换传感器尺寸与行列标签，目标与未接位置不变（驱动电路不变）。 EN: Return a new map with whole-axis swap toggled: sensor dims/labels swap, targets and unused lines stay (driver circuit unchanged)."
        enabled = (not self.axis_swap) if enabled is None else bool(enabled)
        if enabled == self.axis_swap:
            return self
        return WiringMap._construct(
            board=self.board, row_to_sensor=list(self.row_to_sensor), col_to_sensor=list(self.col_to_sensor),
            axis_swap=enabled, sensor_rows=self.sensor_cols, sensor_cols=self.sensor_rows,
            pose=self.pose, pin_source=self.pin_source, channel_source=self.channel_source,
            board_revision=self.board_revision, profile_id=self.profile_id, profile_rev=self.profile_rev,
            interfaces=self.interfaces, board_model=self.board_model,
            row_wire_names=self.row_wire_names, col_wire_names=self.col_wire_names,
            mapping_id="", mapping_version=self.mapping_version, name=self.name, tags=self.tags,
            notes=self.notes, recommendation=self.recommendation, source=self.source,
            created_utc=self.created_utc, modified_utc=now_utc(),
            record_source=self.record_source, active_channels_known=self.active_channels_known,
            unused_confirmed=self.unused_confirmed, frozen_utc=self.frozen_utc)

    def with_unused_confirmed(self, channel: str | None = None) -> "WiringMap":
        "ZH: 标记未接清单已核对；仅更新标记（未接位置本身已在映射中）。 EN: Mark unused list confirmed; only flips the flag (unused positions already live in the mapping)."
        return WiringMap._construct(
            board=self.board, row_to_sensor=list(self.row_to_sensor), col_to_sensor=list(self.col_to_sensor),
            axis_swap=self.axis_swap, sensor_rows=self.sensor_rows, sensor_cols=self.sensor_cols,
            pose=self.pose, pin_source=self.pin_source, channel_source=self.channel_source,
            board_revision=self.board_revision, profile_id=self.profile_id, profile_rev=self.profile_rev,
            interfaces=self.interfaces, board_model=self.board_model,
            row_wire_names=self.row_wire_names, col_wire_names=self.col_wire_names,
            mapping_id=self.mapping_id, mapping_version=self.mapping_version, name=self.name,
            tags=self.tags, notes=self.notes, recommendation=self.recommendation, source=self.source,
            created_utc=self.created_utc, modified_utc=self.modified_utc,
            record_source=self.record_source, active_channels_known=self.active_channels_known,
            unused_confirmed=True, frozen_utc=self.frozen_utc)


def _build_from_fields(fields: Mapping, *, check_compat: bool = True,
                       frozen_utc: str | None = None) -> WiringMap:
    facts: BoardFacts = fields["board"]
    report = lint_mapping(
        board=facts, row_to_sensor=fields["row_targets"], col_to_sensor=fields["col_targets"],
        axis_swap=bool(fields["axis_swap"]), sensor_rows=fields["sensor_rows"],
        sensor_cols=fields["sensor_cols"], pose=fields["pose"],
        pin_source=fields["pin_source"], channel_source=fields["channel_source"],
        declared_board_id=fields["declared_board_id"], declared_rows=facts.rows, declared_cols=facts.cols,
        declared_model=fields["board_model"], declared_interfaces=fields["interfaces"],
        declared_profile_id=fields["profile_id"], declared_profile_rev=fields["profile_rev"],
        declared_map_id=fields["map_id"], declared_revision=fields["board_revision"],
        row_wire_names=fields["row_wire_names"], col_wire_names=fields["col_wire_names"],
        check_compat=check_compat)
    if not report.ok:
        raise WiringError("mapping_invalid", issues=report.errors,
                          detail={"issues": [i.to_dict() for i in report.errors]})
    return WiringMap._construct(
        board=facts, row_to_sensor=list(fields["row_targets"]), col_to_sensor=list(fields["col_targets"]),
        axis_swap=bool(fields["axis_swap"]), sensor_rows=fields["sensor_rows"],
        sensor_cols=fields["sensor_cols"], pose=fields["pose"], pin_source=fields["pin_source"],
        channel_source=fields["channel_source"], board_revision=fields["board_revision"],
        profile_id=fields["profile_id"], profile_rev=fields["profile_rev"],
        interfaces=fields["interfaces"], board_model=fields["board_model"],
        row_wire_names=fields["row_wire_names"], col_wire_names=fields["col_wire_names"],
        mapping_id=fields["mapping_id"], mapping_version=fields["mapping_version"],
        name=fields["name"], tags=fields["tags"], notes=fields["notes"],
        recommendation=fields["recommendation"], source=fields["source"],
        created_utc=fields["created_utc"], modified_utc=fields["modified_utc"],
        record_source=fields.get("record_source", ""),
        active_channels_known=fields["active_channels_known"],
        unused_confirmed=fields["unused_confirmed"], frozen_utc=frozen_utc or "")


def _norm_coordinate_system(value: Any) -> str:
    s = str(value or "sensor").strip().lower()
    if s in ("sensor", "sensor_coords", "logical", "sensor_logical"):
        return "sensor"
    if s in ("board", "board_raw", "raw", "board_logical", "board_coords"):
        return "board_raw"
    raise WiringError("export_coordinate_invalid", f"unsupported export coordinate system: {value!r}")



# ---------------------------------------------------------------------------
# Passing orders / 10B gesture candidate integration | ZH: 划线识别候选与通过顺序
# ---------------------------------------------------------------------------
def _mapping_for_order(order: Sequence, dim: int) -> list:
    "ZH: 由通过顺序求逆映射（零基）：位置 p 的板端通道 -> 传感器位置 p；未出现通道为 None。 EN: Invert a passing order into a 0-based mapping: board channel at position p -> sensor position p; absent channels are None."
    out = [None] * int(dim)
    for pos, ch in enumerate(order):
        b = int(ch) - 1
        if 0 <= b < dim:
            out[b] = pos
    return out


def passing_orders_from_mapping(mapping: WiringMap) -> dict:
    """ZH: 由映射求正/反向通过顺序（一基板端通道号，按传感器第 1..N 根排列）。
    正常轴：水平=板端列、垂直=板端行；轴互换：水平=板端行、垂直=板端列（与 wiring_gesture 一致）。
    EN: Derive passing orders (1-based board channels ordered by sensor line 1..N). Normal axes:
    horizontal=board cols, vertical=board rows; swapped: horizontal=board rows, vertical=board cols."""
    m = mapping
    out = {}
    if not m.axis_swap:
        inv_c = [0] * m.sensor_cols
        for j, v in enumerate(m.col_to_sensor):
            if v is not None:
                inv_c[int(v)] = j + 1
        inv_r = [0] * m.sensor_rows
        for i, v in enumerate(m.row_to_sensor):
            if v is not None:
                inv_r[int(v)] = i + 1
        out = {"horizontal": inv_c, "vertical": inv_r, "horizontal_group": "col", "vertical_group": "row"}
    else:
        inv_r = [0] * m.sensor_cols
        for i, v in enumerate(m.row_to_sensor):
            if v is not None:
                inv_r[int(v)] = i + 1
        inv_c = [0] * m.sensor_rows
        for j, v in enumerate(m.col_to_sensor):
            if v is not None:
                inv_c[int(v)] = j + 1
        out = {"horizontal": inv_r, "vertical": inv_c, "horizontal_group": "row", "vertical_group": "col"}
    out["sensor_rows"] = m.sensor_rows
    out["sensor_cols"] = m.sensor_cols
    out["axis_swap"] = bool(m.axis_swap)
    return out


def mapping_from_passing_orders(order_horizontal: Sequence, order_vertical: Sequence, board: Any, *,
                                axis_swap: bool = False, sensor_rows: int | None = None,
                                sensor_cols: int | None = None, confirm_unused: bool = False,
                                board_revision: str | None = None, name: str = "",
                                tags: Any = (), notes: str = "", source: str = "orders",
                                mapping_id: str = "", mapping_version: int = 1,
                                active_channels_known: bool | None = None,
                                unused_confirmed: bool | None = None, **kw) -> WiringMap:
    """ZH: 由横/竖通过顺序构建候选映射（一基板端通道号，按传感器顺序排列）。
    - 正常轴：水平顺序遍历板端列（长度=传感器列数），垂直顺序遍历板端行（长度=传感器行数）；
    - 轴互换：水平顺序遍历板端行（长度=传感器列数），垂直顺序遍历板端列（长度=传感器行数）。
    若顺序未覆盖全部板端通道（小阵列），必须 confirm_unused=True（或候选标记 unused_confirmed），
    否则拒绝——绝不静默把未出现的通道定为未接或挑“最强的 N 根”。多检/少检/重复/越界即拒绝。
    EN: Build a candidate mapping from horizontal/vertical passing orders (1-based board channels in
    sensor order). Normal: horizontal traverses board cols (len=sensor cols), vertical traverses board
    rows (len=sensor rows); swapped: horizontal traverses board rows (len=sensor cols), vertical
    traverses board cols (len=sensor rows). When orders do not cover all board channels (small array),
    confirm_unused=True (or candidate unused_confirmed) is required; channels absent from orders are
    never silently treated as unused and 'strongest N' is never picked. Duplicates/out-of-range
    (over-detection) are rejected."""
    facts = resolve_board_facts(board)
    report = LintReport()
    oh = [int(v) for v in order_horizontal]
    ov = [int(v) for v in order_vertical]
    h_dim = facts.rows if axis_swap else facts.cols
    v_dim = facts.cols if axis_swap else facts.rows
    for group, order, dim, label in (("row", oh, h_dim, "horizontal"), ("col", ov, v_dim, "vertical")):
        if len(order) != len(set(order)):
            report.add("duplicate_line", group="board", where=label,
                       params={"where": label, "expected": "unique board channels", "actual": str(order)},
                       hint="ui.wiring.hint.gesture")
        for k, ch in enumerate(order):
            if not (1 <= ch <= dim):
                report.add("target_out_of_range", group="board", where=f"{label} #{k + 1}",
                           params={"where": f"{label} #{k + 1}", "target": ch, "expected": f"1..{dim}"},
                           hint="ui.wiring.hint.gesture")
    if report.errors:
        raise WiringError("mapping_invalid", issues=report.errors,
                          detail={"issues": [i.to_dict() for i in report.errors]})
    derived_sr, derived_sc = len(ov), len(oh)
    sr = derived_sr if sensor_rows is None else int(sensor_rows)
    sc = derived_sc if sensor_cols is None else int(sensor_cols)
    if (sr, sc) != (derived_sr, derived_sc):
        report.add("sensor_size_mismatch", group="board", where="sensor_size",
                   params={"where": "sensor", "expected": f"{sr}x{sc}", "actual": f"{derived_sr}x{derived_sc}"},
                   hint="ui.wiring.hint.sensor_size")
        raise WiringError("mapping_invalid", issues=report.errors)
    cap_r = facts.cols if axis_swap else facts.rows
    cap_c = facts.rows if axis_swap else facts.cols
    if sr > cap_r or sc > cap_c:
        report.add("capacity_exceeded", group="board", where="sensor_size",
                   params={"where": "sensor", "expected": f"{cap_r}x{cap_c}", "actual": f"{sr}x{sc}"},
                   hint="ui.wiring.hint.sensor_size")
        raise WiringError("mapping_invalid", issues=report.errors)
    covered = (len(set(oh)) == h_dim and len(set(ov)) == v_dim)
    confirmed = bool(unused_confirmed) if unused_confirmed is not None else bool(confirm_unused)
    if not covered and not confirmed:
        report.add("unused_not_confirmed", group="board", where="unused",
                   params={"where": "unused", "expected": "confirm unused list", "actual": "unconfirmed"},
                   hint="ui.wiring.hint.unused_not_confirmed")
        raise WiringError("unused_not_confirmed", issues=report.errors,
                          detail={"issues": [i.to_dict() for i in report.errors]})
    if axis_swap:
        row_t = _mapping_for_order(oh, facts.rows)
        col_t = _mapping_for_order(ov, facts.cols)
    else:
        row_t = _mapping_for_order(ov, facts.rows)
        col_t = _mapping_for_order(oh, facts.cols)
    active_known = True if active_channels_known is None else bool(active_channels_known)
    if not covered and active_channels_known is False:
        report.add("active_channels_unknown", group="board", where="unused",
                   params={"where": "unused", "expected": "confirmed active set", "actual": "unknown"},
                   hint="ui.wiring.hint.unused_not_confirmed")
        raise WiringError("active_channels_unknown", issues=report.errors)
    return WiringMap._build_simple(
        facts, row_t, col_t, sr, sc, axis_swap=axis_swap, pin_source=PIN_SOURCE_LOGICAL,
        channel_source=CHANNEL_SOURCE_LOGICAL, board_revision=board_revision,
        name=name, tags=tags, notes=notes, source=source, mapping_id=mapping_id,
        mapping_version=mapping_version, active_channels_known=active_known,
        unused_confirmed=bool(confirmed or covered), **kw)


def mapping_from_gesture_candidate(candidate: Any, board: Any = None, *, confirm_unused: bool | None = None,
                                   name: str = "", source: str = "gesture", **kw) -> WiringMap:
    """ZH: 从 10B WiringCandidate（对象或 to_dict()/mapping_dict() 字典）构建可应用映射。
    候选必须完整；含 None 的小阵列候选只有在候选标记 unused_confirmed/inactive_confirmed 或调用方
    显式 confirm_unused=True 时才接受，否则拒绝（禁止静默把未检出的通道定为未接）。冲突/不完整/
    轴互换未确认候选一律拒绝，必须由用户核对后显式确认。
    EN: Build an applicable mapping from a 10B WiringCandidate (object or to_dict()/mapping_dict()
    dict). The candidate must be complete; small-array candidates with None entries are accepted only
    when flagged unused_confirmed/inactive_confirmed or the caller explicitly passes
    confirm_unused=True (never silently mark undetected channels unused). Conflicting/incomplete/
    unconfirmed-axis candidates are rejected until the user reviews and confirms."""
    if isinstance(candidate, WiringMap):
        return candidate
    if hasattr(candidate, "to_dict") and callable(candidate.to_dict):
        d = dict(candidate.to_dict())
    elif isinstance(candidate, Mapping):
        d = dict(candidate)
    else:
        raise WiringError("candidate_incomplete", "unsupported gesture candidate")
    report = LintReport()
    if d.get("has_conflict"):
        report.add("candidate_conflict", group="board", where="candidate",
                   params={"where": "candidate", "actual": "conflict"}, hint="ui.wiring.hint.gesture")
    if d.get("mapping_complete") is False:
        report.add("candidate_incomplete", group="board", where="candidate",
                   params={"where": "candidate", "actual": "incomplete"}, hint="ui.wiring.hint.gesture")
    if d.get("axis_swap") and d.get("axis_swap_confirmed") is False:
        report.add("axis_swap_unconfirmed", group="board", where="candidate",
                   params={"where": "candidate", "actual": "unconfirmed"}, hint="ui.wiring.hint.gesture")
    if report.errors:
        raise WiringError(report.errors[0].code, issues=report.errors,
                          detail={"issues": [i.to_dict() for i in report.errors]})
    row_map = d.get("row_to_sensor")
    col_map = d.get("col_to_sensor")
    if row_map is None and d.get("row_to_sensor0") is not None:
        row_map = [None if v is None else int(v) + 1 for v in d["row_to_sensor0"]]
    if col_map is None and d.get("col_to_sensor0") is not None:
        col_map = [None if v is None else int(v) + 1 for v in d["col_to_sensor0"]]
    if not isinstance(row_map, (list, tuple)) or not isinstance(col_map, (list, tuple)):
        raise WiringError("candidate_incomplete", "candidate lacks row_to_sensor/col_to_sensor")
    has_unused = any(v is None for v in row_map) or any(v is None for v in col_map)
    cand_confirmed = bool(d.get("unused_confirmed", d.get("inactive_confirmed", False)))
    if has_unused and confirm_unused is None:
        if not cand_confirmed:
            rep = LintReport()
            rep.add("unused_not_confirmed", group="board", where="unused",
                    params={"where": "unused", "expected": "confirm unused list", "actual": "unconfirmed"},
                    hint="ui.wiring.hint.unused_not_confirmed")
            raise WiringError("unused_not_confirmed", issues=rep.issues)
    elif has_unused and confirm_unused is False and not cand_confirmed:
        rep = LintReport()
        rep.add("unused_not_confirmed", group="board", where="unused",
                params={"where": "unused", "expected": "confirm unused list", "actual": "unconfirmed"},
                hint="ui.wiring.hint.unused_not_confirmed")
        raise WiringError("unused_not_confirmed", issues=rep.issues)
    merged = dict(d)
    merged["row_to_sensor"] = list(row_map)
    merged["col_to_sensor"] = list(col_map)
    merged["coordinate_base"] = int(d.get("coordinate_base", 1) or 1)
    merged.pop("row_to_sensor0", None)
    merged.pop("col_to_sensor0", None)
    merged["schema"] = SCHEMA_SNAPSHOT
    merged["source"] = source
    merged["name"] = name or d.get("name") or ""
    if has_unused:
        merged["unused_confirmed"] = True
        merged["active_channels_known"] = bool(d.get("active_channels_known", True))
    merged.pop("gesture", None)
    # 10B candidates list unused board channels 1-based (unused_rows/unused_cols); the mapping
    # document parser expects 0-based unused_rows0/unused_cols0. Convert explicitly instead of
    # letting a 1-based list be misread as 0-based (which caused unused_list_mismatch on sparse
    # small-array candidates). | ZH: 划线候选的未接清单是一基板端通道，映射文档解析器要求零基
    # unused_rows0/unused_cols0；此处显式换算，避免小阵列稀疏候选被误判为未接清单不一致。
    for _group in ("row", "col"):
        _key1 = f"unused_{_group}s"
        _key0 = f"unused_{_group}s0"
        if _key1 in merged and merged.get(_key1) is not None:
            try:
                merged[_key0] = [int(v) - 1 for v in merged[_key1]]
            except Exception:
                merged[_key0] = merged[_key1]
            merged.pop(_key1, None)
    fields, parse_report = _parse_mapping_doc(merged, board=board)
    if parse_report.errors:
        raise WiringError("mapping_invalid", issues=parse_report.errors,
                          detail={"issues": [i.to_dict() for i in parse_report.errors]})
    return _build_from_fields(fields, check_compat=True, frozen_utc=None)


# Attach convenience classmethods (kept as module-level functions for clarity) | ZH: 绑定便捷类方法
WiringMap.from_passing_orders = classmethod(lambda cls, order_horizontal, order_vertical, board, **kw: mapping_from_passing_orders(order_horizontal, order_vertical, board, **kw))
WiringMap.from_gesture_candidate = classmethod(lambda cls, candidate, board=None, **kw: mapping_from_gesture_candidate(candidate, board, **kw))


# ---------------------------------------------------------------------------
# Record replay resolution | ZH: 录制/回放映射解析
# ---------------------------------------------------------------------------
@dataclass
class RecordMappingResolution:
    "ZH: 记录映射解析结果：快照优先；旧记录缺映射按恒等；未知板型/映射号标未识别。 EN: Record mapping resolution: snapshot first; legacy records fall back to identity; unknown board/map_id stay unrecognized."
    mapping: WiringMap | None = None
    source: str = "legacy_identity"
    recognized: bool = True
    reason: str = ""
    snapshot_present: bool = False
    board_id: str = ""
    rows: int = 0
    cols: int = 0
    issues: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"mapping": self.mapping.snapshot() if self.mapping is not None else None,
                "source": self.source, "recognized": bool(self.recognized), "reason": self.reason,
                "snapshot_present": bool(self.snapshot_present), "board_id": self.board_id,
                "rows": self.rows, "cols": self.cols,
                "issues": [i.to_dict() if isinstance(i, LintIssue) else i for i in self.issues],
                "mapping_id": getattr(self.mapping, "mapping_id", ""),
                "mapping_version": getattr(self.mapping, "mapping_version", 0)}


def _looks_like_snapshot(doc: Mapping) -> bool:
    return (doc.get("schema") == SCHEMA_SNAPSHOT
            or (("row_to_sensor" in doc or "row_to_sensor0" in doc)
                and ("sensor_rows" in doc or "sensor_cols" in doc)
                and "info_by_role" not in doc and "board" not in doc))


def wire_snapshot_in_manifest(manifest: Mapping) -> Any:
    "ZH: 按约定顺序从录制清单取映射快照：wiring → mapping → components.wiring / mapping / wiring_snapshot。 EN: Fetch the mapping snapshot from a recording manifest in order: wiring -> mapping -> components.wiring/mapping/wiring_snapshot."
    if not isinstance(manifest, Mapping):
        return None
    for key in ("wiring", "wiring_snapshot", "mapping"):
        v = manifest.get(key)
        if isinstance(v, Mapping) and (v.get("schema") == SCHEMA_SNAPSHOT or "row_to_sensor" in v or "row_to_sensor0" in v):
            return v
    comp = manifest.get("components")
    if isinstance(comp, Mapping):
        for key in ("wiring", "wiring_snapshot", "mapping"):
            v = comp.get(key)
            if isinstance(v, Mapping) and (v.get("schema") == SCHEMA_SNAPSHOT or "row_to_sensor" in v or "row_to_sensor0" in v):
                return v
    return None


def attach_wiring_snapshot(manifest: Mapping, mapping: WiringMap | Mapping, *, key: str = "wiring",
                           frozen_utc: str | None = None) -> dict:
    "ZH: 返回带冻结映射快照的清单副本（不修改原清单/原文件）。 EN: Return a copy of a manifest with a frozen mapping snapshot attached (never mutates the source manifest/file)."
    out = copy.deepcopy(dict(manifest or {}))
    snap = mapping.snapshot(frozen_utc=frozen_utc) if isinstance(mapping, WiringMap) else dict(mapping)
    out[key] = snap
    return out


def _manifest_info(manifest: Mapping) -> dict:
    "ZH: 从清单的 info_by_role / board 提取尺寸、板型与 map_id。 EN: Extract dimensions, board model and map_id from manifest info_by_role/board."
    info_by_role = manifest.get("info_by_role") or {}
    info = {}
    if isinstance(info_by_role, Mapping):
        for v in info_by_role.values():
            if isinstance(v, Mapping):
                info = dict(v)
                break
    board = manifest.get("board") if isinstance(manifest.get("board"), Mapping) else {}
    return {"info": info, "board": dict(board)}


def resolve_record_mapping(manifest: Any, *, rows: int | None = None, cols: int | None = None) -> RecordMappingResolution:
    """ZH: 解析录制/回放使用的映射：录制时快照优先（自包含，删除预设/换板仍可还原）；旧记录缺用户映射
    按旧规则恒等；未知板型或 map_id 仍标未识别（返回恒等回退用于只读显示，不用于控制/标定）。
    EN: Resolve the mapping for recording/replay: the frozen snapshot wins (self-contained; survives
    preset deletion/board changes); old records without a user mapping fall back to identity; unknown
    board/map_id stay unrecognized (identity fallback only for read-only display, not control/calib)."""
    if isinstance(manifest, Mapping) and _looks_like_snapshot(manifest):
        try:
            m = WiringMap.from_snapshot(manifest)
            return RecordMappingResolution(mapping=m, source="snapshot", recognized=True, reason="",
                                           snapshot_present=True, board_id=m.board_id,
                                           rows=m.board_rows, cols=m.board_cols)
        except WiringError as exc:
            fallback = _legacy_fallback(rows, cols, board_id="", reason="snapshot_invalid")
            return RecordMappingResolution(mapping=fallback, source="legacy_identity", recognized=False,
                                           reason="snapshot_invalid", snapshot_present=True,
                                           board_id="", rows=int(rows or 0), cols=int(cols or 0),
                                           issues=exc.issues)
    if not isinstance(manifest, Mapping):
        fallback = _legacy_fallback(rows, cols, board_id="", reason="manifest_invalid")
        return RecordMappingResolution(mapping=fallback, source="legacy_identity", recognized=False,
                                       reason="manifest_invalid", rows=int(rows or 0), cols=int(cols or 0))
    snap = wire_snapshot_in_manifest(manifest)
    if snap is not None:
        try:
            m = WiringMap.from_snapshot(snap)
            return RecordMappingResolution(mapping=m, source="snapshot", recognized=True, reason="",
                                           snapshot_present=True, board_id=m.board_id,
                                           rows=m.board_rows, cols=m.board_cols)
        except WiringError as exc:
            meta = _manifest_info(manifest)
            board = meta["board"]
            r = int(rows or board.get("rows") or meta["info"].get("rows") or 0)
            c = int(cols or board.get("cols") or meta["info"].get("cols") or 0)
            fallback = _legacy_fallback(r, c, board_id=str(board.get("board_id") or ""), reason="snapshot_invalid")
            return RecordMappingResolution(mapping=fallback, source="legacy_identity", recognized=False,
                                           reason="snapshot_invalid", snapshot_present=True,
                                           board_id=str(board.get("board_id") or ""), rows=r, cols=c,
                                           issues=exc.issues)
    meta = _manifest_info(manifest)
    info, board = meta["info"], meta["board"]
    r = int(rows or meta["info"].get("rows") or board.get("rows") or manifest.get("rows") or 0)
    c = int(cols or meta["info"].get("cols") or board.get("cols") or manifest.get("cols") or 0)
    model = board.get("model", info.get("model"))
    board_id = str(board.get("board_id") or "")
    if board_id:
        board_id = BOARD_ALIASES.get(board_id.strip().lower(), board_id.strip())
    if not board_id:
        if model == 1:
            board_id = BOARD_L1
        elif model == 0xFF01 or str(board.get("source") or "") == "sim":
            board_id = BOARD_SIM32
    map_id = info.get("map_id", board.get("map_id"))
    known = board_id in BOARD_REGISTRY
    if r <= 0 or c <= 0:
        return RecordMappingResolution(mapping=None, source="legacy_identity", recognized=False,
                                       reason="dimensions_unknown", board_id=board_id, rows=r, cols=c)
    if not known:
        fallback = _legacy_fallback(r, c, board_id=board_id or "legacy", reason="unknown_board_mapping")
        return RecordMappingResolution(mapping=fallback, source="legacy_identity", recognized=False,
                                       reason="unknown_board_mapping", board_id=board_id, rows=r, cols=c)
    if map_id not in (None, 1):
        fallback = _legacy_fallback(r, c, board_id=board_id, reason="unknown_map_id")
        return RecordMappingResolution(mapping=fallback, source="legacy_identity", recognized=False,
                                       reason="unknown_map_id", board_id=board_id, rows=r, cols=c)
    facts = BOARD_REGISTRY[board_id]
    if (facts.rows, facts.cols) != (r, c):
        fallback = _legacy_fallback(r, c, board_id=board_id, reason="size_mismatch")
        return RecordMappingResolution(mapping=fallback, source="legacy_identity", recognized=False,
                                       reason="size_mismatch", board_id=board_id, rows=r, cols=c)
    try:
        m = WiringMap.identity(board=facts, source="legacy_identity", mapping_id=f"legacy_{board_id}",
                               notes="legacy_record_no_mapping")
        return RecordMappingResolution(mapping=m, source="legacy_identity", recognized=True,
                                       reason="legacy_record_no_mapping", snapshot_present=False,
                                       board_id=board_id, rows=r, cols=c)
    except WiringError as exc:
        return RecordMappingResolution(mapping=None, source="legacy_identity", recognized=False,
                                       reason="legacy_identity_failed", board_id=board_id, rows=r, cols=c,
                                       issues=exc.issues)


def _legacy_fallback(rows, cols, *, board_id: str = "", reason: str = "") -> WiringMap | None:
    try:
        r, c = int(rows or 0), int(cols or 0)
        if r <= 0 or c <= 0:
            return None
        return WiringMap.legacy_identity(r, c, board_id=board_id or "legacy", reason=reason)
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Press check (optional, read-only) | ZH: 按压核对辅助（只读，不自动启动/写入）
# ---------------------------------------------------------------------------
def evaluate_press_check(baseline_codes: Any, current_codes: Any, mapping: WiringMap,
                         expected_sensor_rc: Sequence[int], *, min_conductance_delta: float = 5e-5,
                         crosstalk_ratio: float = 0.72) -> dict:
    """ZH: 按压核对：比较基线与当前原始板端帧，按候选映射计算各测点电导变化，核对“变化最大点”是否
    与预计传感器位置一致。多点串扰/变化不明显/无效码 -> inconclusive，绝不凭三四个角推断任意乱序，
    更不自动发启动命令或写映射。expected_sensor_rc 为零基 (row, col)。
    EN: Press check: compare baseline/current raw board frames, compute conductance change at each
    point through the candidate mapping, and verify the largest-change point matches the expected
    sensor position. Crosstalk/weak change/invalid codes -> inconclusive; never infers arbitrary order
    from three or four corners and never starts capture or writes the mapping. expected_sensor_rc is
    0-based (row, col)."""
    m = mapping
    exp_r, exp_c = int(expected_sensor_rc[0]), int(expected_sensor_rc[1])
    out = {"status": "inconclusive", "reason": "", "expected_sensor": [exp_r, exp_c],
           "expected_board": None, "best_sensor": None, "best_board": None,
           "best_delta": None, "second_sensor": None, "second_delta": None,
           "min_delta": float(min_conductance_delta), "crosstalk_ratio": float(crosstalk_ratio),
           "candidate_only": True, "auto_apply": False}
    if not (0 <= exp_r < m.sensor_rows and 0 <= exp_c < m.sensor_cols):
        out["reason"] = "expected_out_of_range"
        return out
    eb = m.sensor_to_board(exp_r, exp_c)
    out["expected_board"] = None if eb is None else [int(eb[0]), int(eb[1])]
    try:
        base = np.asarray(baseline_codes)
        cur = np.asarray(current_codes)
    except Exception:
        out["reason"] = "invalid_frame"
        return out
    if tuple(base.shape) != (m.board_rows, m.board_cols) or tuple(cur.shape) != (m.board_rows, m.board_cols):
        out["reason"] = "frame_shape_mismatch"
        return out
    try:
        sb = m.apply_codes(base)
        sc = m.apply_codes(cur)
        ob = r16.decode_codes(sb)
        oc = r16.decode_codes(sc)
    except Exception:
        out["reason"] = "invalid_frame"
        return out
    gb = np.where(np.isfinite(ob) & (ob > 0), 1.0 / np.where(ob > 0, ob, 1.0), np.nan)
    gc = np.where(np.isfinite(oc) & (oc > 0), 1.0 / np.where(oc > 0, oc, 1.0), np.nan)
    delta = gc - gb
    if not np.isfinite(delta).any():
        out["reason"] = "invalid_codes"
        return out
    # rank cells | ZH: 按电导增量排序
    flat = delta.reshape(-1)
    order = np.argsort(np.where(np.isfinite(flat), flat, -np.inf))[::-1]
    finite_idx = [int(k) for k in order if np.isfinite(flat[k])]
    if not finite_idx:
        out["reason"] = "invalid_codes"
        return out
    best = finite_idx[0]
    second = finite_idx[1] if len(finite_idx) > 1 else None
    def rc(k):
        return [int(k // m.sensor_cols), int(k % m.sensor_cols)]
    best_rc = rc(best)
    out["best_sensor"] = best_rc
    out["best_board"] = [None if m.sensor_to_board(best_rc[0], best_rc[1]) is None
                         else int(m.sensor_to_board(best_rc[0], best_rc[1])[kk]) for kk in (0, 1)]
    out["best_delta"] = float(flat[best])
    if second is not None:
        out["second_sensor"] = rc(second)
        out["second_delta"] = float(flat[second])
    exp_idx = exp_r * m.sensor_cols + exp_c
    exp_delta = float(flat[exp_idx]) if np.isfinite(flat[exp_idx]) else None
    out["expected_delta"] = exp_delta
    best_delta = float(flat[best])
    second_delta = float(flat[second]) if second is not None else 0.0
    if best_delta < float(min_conductance_delta):
        out["status"] = "inconclusive"
        out["reason"] = "weak_change"
        return out
    if best != exp_idx and np.isfinite(flat[exp_idx]) and float(flat[exp_idx]) >= float(crosstalk_ratio) * best_delta:
        out["status"] = "inconclusive"
        out["reason"] = "ambiguous"
        return out
    if best_delta > 0 and second_delta >= float(crosstalk_ratio) * best_delta:
        out["status"] = "inconclusive"
        out["reason"] = "crosstalk"
        return out
    if best == exp_idx:
        out["status"] = "match"
        out["reason"] = "expected_point_is_largest_change"
    else:
        out["status"] = "mismatch"
        out["reason"] = "largest_change_elsewhere"
    return out


# ---------------------------------------------------------------------------
# CSV template import / export | ZH: CSV 模板导入导出
# ---------------------------------------------------------------------------
CSV_COLUMNS = ("group", "channel", "connector", "electrical_pin", "p_port", "sensor_index", "wire_name")


@dataclass
class CsvImportResult:
    ok: bool = False
    row_targets: list = field(default_factory=list)
    col_targets: list = field(default_factory=list)
    sensor_rows: int = 0
    sensor_cols: int = 0
    axis_swap: bool = False
    row_wire_names: list = field(default_factory=list)
    col_wire_names: list = field(default_factory=list)
    pin_source: str = PIN_SOURCE_LOGICAL
    channel_source: str = CHANNEL_SOURCE_LOGICAL
    issues: list = field(default_factory=list)
    message: str = ""
    applied: bool = False
    meta: dict = field(default_factory=dict)

    def error_codes(self) -> list:
        return [i.code for i in self.issues if i.severity == "error"]

    def to_dict(self) -> dict:
        return {"ok": self.ok, "sensor_rows": self.sensor_rows, "sensor_cols": self.sensor_cols,
                "axis_swap": self.axis_swap, "row_targets0": [v for v in self.row_targets],
                "col_targets0": [v for v in self.col_targets],
                "row_wire_names": list(self.row_wire_names), "col_wire_names": list(self.col_wire_names),
                "pin_source": self.pin_source, "channel_source": self.channel_source,
                "issues": [i.to_dict() | {"message": i.text()} for i in self.issues],
                "message": self.message, "applied": self.applied, "meta": dict(self.meta)}


def csv_template_text(board: Any, mapping: WiringMap | None = None) -> str:
    """ZH: 生成带表头 CSV 模板（含 schema/基准/尺寸注释；行=行组、列=列组全部板端线；未接行 sensor_index 留空，
    电气脚号仅在已核实脚位资料存在时填写，P 端口仅在协议声明时填写）。EN: Build a headed CSV template
    (schema/base/size comment; every board line; unused lines leave sensor_index blank; electrical pins only
    when verified pin facts exist; P ports only when declared by protocol)."""
    facts = resolve_board_facts(board)
    if mapping is not None:
        r_t = list(mapping.row_to_sensor)
        c_t = list(mapping.col_to_sensor)
        sr, sc = mapping.sensor_rows, mapping.sensor_cols
        axis = bool(mapping.axis_swap)
        r_names, c_names = list(mapping.row_wire_names), list(mapping.col_wire_names)
    else:
        r_t = list(range(facts.rows))
        c_t = list(range(facts.cols))
        sr, sc = facts.rows, facts.cols
        axis = False
        r_names = [""] * facts.rows
        c_names = [""] * facts.cols
    lines = [
        f"# {SCHEMA_CSV} coordinate_base=1 board_id={facts.board_id} board_rows={facts.rows} "
        f"board_cols={facts.cols} sensor_rows={sr} sensor_cols={sc} axis_swap={1 if axis else 0}",
        "# rows: 1 = R1.. outer sensor row, 2 = C1.. outer sensor col (pasted as Excel/CSV cells); "
        "blank sensor_index = confirmed unused; see 10_A/13_A docs",
    ]
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(CSV_COLUMNS)
    for group, dim, conn, targets, names, sensor_axis in (
            ("row", facts.rows, facts.row_connector, r_t, r_names,
             "sensor_cols" if axis else "sensor_rows"),
            ("col", facts.cols, facts.col_connector, c_t, c_names,
             "sensor_rows" if axis else "sensor_cols")):
        for i in range(dim):
            pin = int(conn.pins[i]) if (conn.pin_known and len(conn.pins) == dim) else ""
            p_port = (int(conn.p_ports[i]) if (conn.p_known and len(conn.p_ports) == dim and conn.p_ports[i] is not None)
                      else "")
            tgt = targets[i] if i < len(targets) else None
            writer.writerow([group, line_label(group, i), conn.name, pin, p_port,
                             "" if tgt is None else int(tgt) + 1, names[i] if i < len(names) else ""])
    return "\n".join(lines) + "\n" + buf.getvalue()


def parse_wiring_csv(text: str, board: Any, *, base: int | None = None,
                     sensor_rows: int | None = None, sensor_cols: int | None = None,
                     axis_swap: bool | None = None) -> CsvImportResult:
    """ZH: 解析带表头 CSV 模板为候选映射；校验 schema/尺寸/连接器/脚号/P 端口/一基零基/重复/越界；
    任何错误整体拒绝，不部分导入。EN: Parse a headed CSV template into a candidate mapping; checks
    schema/size/connector/pin/P-port/base/duplicates/range; any error rejects the whole import (no
    partial import)."""
    facts = resolve_board_facts(board)
    report = LintReport()
    raw = str(text or "").replace("\ufeff", "").strip()
    if not raw:
        report.add("csv_header_invalid", group="board", where="csv", params={"where": "csv", "actual": "empty"})
        return CsvImportResult(issues=report.issues, message=report.issues[0].text())
    if len(raw) > 400_000:
        report.add("csv_row_invalid", group="board", where="csv", params={"where": "csv", "actual": "too large"})
        return CsvImportResult(issues=report.issues, message=report.issues[0].text())
    meta: dict = {}
    data_lines: list = []
    for ln in raw.splitlines():
        s = ln.strip()
        if not s:
            continue
        if s.startswith("#"):
            body = s.lstrip("#").strip()
            if body.startswith(SCHEMA_CSV):
                meta["schema"] = SCHEMA_CSV
                for tok in body[len(SCHEMA_CSV):].split():
                    if "=" in tok:
                        k, v = tok.split("=", 1)
                        meta[k.strip()] = v.strip()
            elif body.startswith("arrayreader.wiring."):
                meta["schema"] = body.split()[0]
            continue
        data_lines.append(ln)
    if not data_lines:
        report.add("csv_header_invalid", group="board", where="csv", params={"where": "csv", "actual": "no header"})
        return CsvImportResult(issues=report.issues, message=report.issues[0].text())
    if meta.get("schema") not in (None, SCHEMA_CSV):
        report.add("csv_schema_unsupported", group="board", where="schema",
                   params={"where": "schema", "actual": str(meta.get("schema"))})
        return CsvImportResult(issues=report.issues, message=report.issues[0].text())
    # Board metadata checks | ZH: 板卡元数据核对
    if meta.get("board_id") and str(meta["board_id"]) != facts.board_id:
        report.add("board_mismatch", group="board", where="board",
                   params={"where": "csv board", "expected": facts.board_id, "actual": str(meta["board_id"])})
    for key, expected in (("board_rows", facts.rows), ("board_cols", facts.cols)):
        if meta.get(key) is not None:
            try:
                if int(meta[key]) != expected:
                    report.add("size_mismatch", group="board", where=key,
                               params={"where": key, "expected": str(expected), "actual": str(meta[key])})
            except Exception:
                report.add("csv_row_invalid", group="board", where=key,
                           params={"where": key, "actual": repr(meta[key])})
    if base is None:
        try:
            b = int(meta.get("coordinate_base", meta.get("base", 1)))
        except Exception:
            b = 99
    else:
        b = int(base)
    if b not in (0, 1):
        report.add("invalid_coordinate_base", group="board", where="coordinate_base",
                   params={"where": "coordinate_base", "actual": str(b)})
        b = 1
    ax = bool(axis_swap) if axis_swap is not None else str(meta.get("axis_swap", "0")).strip().lower() in ("1", "true", "yes")
    meta_sr = meta.get("sensor_rows")
    meta_sc = meta.get("sensor_cols")
    try:
        m_sr = int(meta_sr) if meta_sr is not None else None
        m_sc = int(meta_sc) if meta_sc is not None else None
    except Exception:
        m_sr = m_sc = None
        report.add("csv_row_invalid", group="board", where="sensor_size",
                   params={"where": "sensor_size", "actual": "invalid"})
    if sensor_rows is not None and m_sr is not None and int(sensor_rows) != m_sr:
        report.add("sensor_size_mismatch", group="board", where="sensor_size",
                   params={"where": "sensor_size", "expected": f"{m_sr}x{m_sc}", "actual": f"{sensor_rows}x{sensor_cols}"})
    if sensor_cols is not None and m_sc is not None and int(sensor_cols) != m_sc:
        report.add("sensor_size_mismatch", group="board", where="sensor_size",
                   params={"where": "sensor_size", "expected": f"{m_sr}x{m_sc}", "actual": f"{sensor_rows}x{sensor_cols}"})
    req_sr = int(sensor_rows) if sensor_rows is not None else m_sr
    req_sc = int(sensor_cols) if sensor_cols is not None else m_sc
    try:
        rows_csv = list(csv.reader(io.StringIO("\n".join(data_lines))))
    except Exception as exc:
        report.add("csv_row_invalid", group="board", where="csv", params={"where": "csv", "actual": str(exc)})
        return CsvImportResult(issues=report.issues, message=report.issues[0].text())
    if not rows_csv:
        report.add("csv_header_invalid", group="board", where="csv", params={"where": "csv", "actual": "no header"})
        return CsvImportResult(issues=report.issues, message=report.issues[0].text())
    header = [str(h or "").strip().lower() for h in rows_csv[0]]
    missing_cols = [c for c in ("group", "channel", "sensor_index") if c not in header]
    if missing_cols:
        report.add("csv_header_invalid", group="board", where="header",
                   params={"where": "header", "expected": "group,channel,sensor_index", "actual": ", ".join(missing_cols)})
        return CsvImportResult(issues=report.issues, message=report.issues[0].text())

    def col(row, name):
        if name not in header:
            return ""
        k = header.index(name)
        return str(row[k]).strip() if k < len(row) else ""

    row_targets = [UNDETERMINED] * facts.rows
    col_targets = [UNDETERMINED] * facts.cols
    row_names = [""] * facts.rows
    col_names = [""] * facts.cols
    seen_rows: set = set()
    seen_cols: set = set()
    any_pins = False
    if len(rows_csv) - 1 > facts.rows + facts.cols + 4:
        report.add("csv_row_invalid", group="board", where="row_count",
                   params={"where": "row_count", "actual": str(len(rows_csv) - 1)})
    for ridx, row in enumerate(rows_csv[1:], start=2):
        while row and str(row[-1]).strip() == "":
            row = row[:-1]
        if not any(str(c or "").strip() for c in row):
            continue
        grp_raw = col(row, "group").lower()
        if grp_raw in ("row", "r", "行"):
            group = "row"
        elif grp_raw in ("col", "c", "column", "列"):
            group = "col"
        else:
            report.add("group_invalid", group="board", where=f"line {ridx}",
                       params={"where": f"line {ridx}", "actual": repr(col(row, "group"))})
            continue
        dim = facts.rows if group == "row" else facts.cols
        ch_raw = col(row, "channel").upper().replace(" ", "")
        ch_idx = None
        m = re.fullmatch(r"([RC])0*(\d+)", ch_raw)
        if m:
            if m.group(1) != ("R" if group == "row" else "C"):
                report.add("channel_mismatch", group=group, where=ch_raw,
                           params={"where": f"line {ridx}", "expected": line_label(group, 0)[0], "actual": ch_raw})
                continue
            ch_idx = int(m.group(2)) - 1
        elif re.fullmatch(r"\d+", ch_raw):
            ch_idx = int(ch_raw) - 1
        if ch_idx is None or not (0 <= ch_idx < dim):
            report.add("target_out_of_range", group=group, where=f"line {ridx}",
                       params={"where": f"line {ridx}", "target": ch_raw or "—", "expected": f"{line_label(group, 0)}..{line_label(group, dim - 1)}"},
                       hint="ui.wiring.hint.csv")
            continue
        seen = seen_rows if group == "row" else seen_cols
        if ch_idx in seen:
            report.add("duplicate_line", group=group, line=ch_idx, where=line_label(group, ch_idx),
                       params={"where": line_label(group, ch_idx), "expected": "unique board channel",
                               "actual": f"line {ridx}"})
            continue
        seen.add(ch_idx)
        where = line_label(group, ch_idx)
        conn = facts.connector(group)
        opp = facts.connector("col" if group == "row" else "row")
        conn_name = col(row, "connector")
        if conn_name:
            if conn.name and conn_name.upper() != conn.name.upper():
                if opp.name and conn_name.upper() == opp.name.upper():
                    report.add("mixed_electrical_roles", group=group, line=ch_idx, where=where,
                               params={"where": where, "expected": conn.name, "actual": conn_name},
                               hint="ui.wiring.hint.mixed_roles")
                report.add("connector_mismatch", group=group, line=ch_idx, where=where,
                           params={"where": where, "expected": conn.name, "actual": conn_name},
                           hint="ui.wiring.hint.connector")
        pin_raw = col(row, "electrical_pin")
        if pin_raw != "":
            any_pins = True
            try:
                pin = int(pin_raw)
            except Exception:
                report.add("pin_mismatch", group=group, line=ch_idx, where=where,
                           params={"where": where, "expected": "integer pin", "actual": pin_raw})
                pin = None
            if pin is not None:
                if not conn.pin_known or len(conn.pins) != dim:
                    report.add("pin_facts_unavailable", group=group, line=ch_idx, where=where,
                               params={"where": where, "actual": pin_raw}, hint="ui.wiring.hint.pin_facts_unavailable")
                elif pin != int(conn.pins[ch_idx]):
                    if opp.pin_known and pin in opp.pins:
                        report.add("mixed_electrical_roles", group=group, line=ch_idx, where=where,
                                   params={"where": where, "expected": int(conn.pins[ch_idx]), "actual": pin},
                                   hint="ui.wiring.hint.mixed_roles")
                    report.add("pin_mismatch", group=group, line=ch_idx, where=where,
                               params={"where": where, "expected": int(conn.pins[ch_idx]), "actual": pin},
                               hint="ui.wiring.hint.connector")
        pport_raw = col(row, "p_port")
        if pport_raw != "":
            try:
                pp = int(pport_raw)
            except Exception:
                report.add("p_port_mismatch", group=group, line=ch_idx, where=where,
                           params={"where": where, "expected": "integer P or blank", "actual": pport_raw})
                pp = None
            if pp is not None:
                if not conn.p_known or len(conn.p_ports) != dim or conn.p_ports[ch_idx] is None:
                    report.add("p_port_mismatch", group=group, line=ch_idx, where=where,
                               params={"where": where, "expected": "blank (P numbers not declared)",
                                       "actual": pport_raw}, hint="ui.wiring.hint.p_port")
                elif pp != int(conn.p_ports[ch_idx]):
                    if pp < 0 or pp >= facts.rows + facts.cols:
                        report.add("unknown_port", group=group, line=ch_idx, where=where,
                                   params={"where": where, "actual": pp}, hint="ui.wiring.hint.p_port")
                    report.add("p_port_mismatch", group=group, line=ch_idx, where=where,
                               params={"where": where, "expected": int(conn.p_ports[ch_idx]), "actual": pp},
                               hint="ui.wiring.hint.p_port")
        tgt_raw = col(row, "sensor_index")
        tgt = None
        if tgt_raw != "":
            try:
                tv = int(tgt_raw)
            except Exception:
                report.add("invalid_value", group=group, line=ch_idx, where=where,
                           params={"where": where, "target": repr(tgt_raw)})
                tv = None
            if tv is not None:
                if b == 1:
                    if tv == 0:
                        report.add("base_zero_in_one_based", group=group, line=ch_idx, where=where,
                                   params={"where": where, "target": 0}, hint="ui.wiring.hint.use_explicit_base")
                        tgt = None
                    else:
                        tgt = tv - 1
                else:
                    tgt = tv
        if group == "row":
            row_targets[ch_idx] = tgt
            row_names[ch_idx] = _clean_wire_name(col(row, "wire_name"))
        else:
            col_targets[ch_idx] = tgt
            col_names[ch_idx] = _clean_wire_name(col(row, "wire_name"))
    if any(v == UNDETERMINED for v in row_targets):
        miss = [line_label("row", i) for i, v in enumerate(row_targets) if v == UNDETERMINED]
        report.add("missing_lines", group="row", where="row",
                   params={"where": "row", "expected": f"{facts.rows} lines", "actual": ", ".join(miss) or "missing"})
    if any(v == UNDETERMINED for v in col_targets):
        miss = [line_label("col", j) for j, v in enumerate(col_targets) if v == UNDETERMINED]
        report.add("missing_lines", group="col", where="col",
                   params={"where": "col", "expected": f"{facts.cols} lines", "actual": ", ".join(miss) or "missing"})
    # Determine sensor dims and lint | ZH: 确定传感器尺寸并校验
    used_r = sum(1 for v in row_targets if _is_int(v))
    used_c = sum(1 for v in col_targets if _is_int(v))
    d_sr, d_sc = _sensor_dims_for_counts(used_r, used_c, ax)
    exp_sr = req_sr if req_sr is not None else d_sr
    exp_sc = req_sc if req_sc is not None else d_sc
    pin_source = PIN_SOURCE_CUSTOM if any_pins else PIN_SOURCE_LOGICAL
    channel_source = CHANNEL_SOURCE_LOGICAL
    lint_rep = lint_mapping(board=facts, row_to_sensor=row_targets, col_to_sensor=col_targets,
                            axis_swap=ax, sensor_rows=exp_sr, sensor_cols=exp_sc,
                            pin_source=pin_source, channel_source=channel_source,
                            declared_board_id=facts.board_id, declared_rows=facts.rows,
                            declared_cols=facts.cols, declared_model=facts.model,
                            declared_interfaces=facts.interfaces, declared_profile_id=facts.profile_id,
                            declared_profile_rev=facts.profile_rev, declared_map_id=facts.map_id,
                            declared_revision=None, row_wire_names=row_names, col_wire_names=col_names)
    report.extend(lint_rep.issues)
    ok = not report.errors
    result = CsvImportResult(
        ok=ok, row_targets=row_targets if ok else [], col_targets=col_targets if ok else [],
        sensor_rows=exp_sr, sensor_cols=exp_sc, axis_swap=ax,
        row_wire_names=row_names, col_wire_names=col_names,
        pin_source=pin_source, channel_source=channel_source, issues=report.issues,
        message=(_tr("ui.wiring.csv.ok", rows=exp_sr, cols=exp_sc) if ok
                 else (report.first_error().text() if report.first_error() else "")),
        meta=dict(meta))
    return result


def _draft_preview_csv(self, text: str, *, base: int | None = None, sensor_rows: int | None = None,
                       sensor_cols: int | None = None) -> CsvImportResult:
    "ZH: 预览 CSV 模板导入（不修改草稿）；模板中的 board_id/尺寸/脚位/端口均按草稿板卡事实核对。 EN: Preview CSV template import without mutating the draft; board id/size/pins/ports are checked against the draft board facts."
    res = parse_wiring_csv(text, self.board, base=base, sensor_rows=sensor_rows, sensor_cols=sensor_cols)
    # Optional declared board id check is already done in CSV meta; include pin facts revision note if needed.
    return res


def _draft_apply_csv(self, text: str, *, base: int | None = None, sensor_rows: int | None = None,
                     sensor_cols: int | None = None) -> CsvImportResult:
    "ZH: 应用 CSV 模板：仅当解析与校验完全通过时一次性提交（单步撤销）；否则不修改草稿。 EN: Apply a CSV template atomically only when parsing/validation fully passes (single undo step); otherwise leaves the draft untouched."
    res = _draft_preview_csv(self, text, base=base, sensor_rows=sensor_rows, sensor_cols=sensor_cols)
    if not res.ok:
        return res
    old = self._capture()
    self._undo.append(old)
    self._redo.clear()
    self.row_targets = list(res.row_targets)
    self.col_targets = list(res.col_targets)
    self.sensor_rows, self.sensor_cols = int(res.sensor_rows), int(res.sensor_cols)
    self.axis_swap = bool(res.axis_swap)
    self.row_wire_names = list(res.row_wire_names)
    self.col_wire_names = list(res.col_wire_names)
    self.pin_source = res.pin_source
    self.channel_source = res.channel_source
    self.unused_confirmed = True
    res.applied = True
    return res


def _draft_import_mapping_doc(self, doc: Any, *, board: Any = None) -> WiringMap:
    "ZH: 导入完整 JSON 映射/预设/快照为草稿（校验失败抛错且不修改草稿）。 EN: Import a full JSON mapping/preset/snapshot into the draft (raises on validation failure without mutating the draft)."
    m = WiringMap.from_mapping_dict(doc, board=board)
    self.load_map(m)
    return m


def _draft_load_preset_doc(self, doc: Any) -> WiringMap:
    "ZH: 从完整 JSON 预设字典载入草稿（保留预设 ID/版本）。 EN: Load a full JSON preset dict into the draft (keeps preset id/version)."
    m = WiringMap.from_preset(doc)
    self.load_map(m)
    return m


MappingDraft.preview_csv = _draft_preview_csv
MappingDraft.apply_csv = _draft_apply_csv
MappingDraft.import_mapping_doc = _draft_import_mapping_doc
MappingDraft.load_preset_doc = _draft_load_preset_doc


# ---------------------------------------------------------------------------
# Presets & local store | ZH: 预设与本地存储
# ---------------------------------------------------------------------------
def _compat_from_map(m: WiringMap) -> dict:
    return {
        "board_id": m.board_id, "board_model": m.board_model,
        "board_rows": m.board_rows, "board_cols": m.board_cols,
        "board_revision": m.board_revision, "interfaces": list(m.interfaces),
        "profile_id": m.profile_id, "profile_rev": m.profile_rev, "map_id": m.map_id,
        "pin_source": m.pin_source, "channel_source": m.channel_source,
        "requires_pin_facts": bool(m.pin_source == PIN_SOURCE_ELECTRICAL or m.channel_source == CHANNEL_SOURCE_ELECTRICAL),
        "sensor_rows": m.sensor_rows, "sensor_cols": m.sensor_cols,
        "unused_board_rows": [int(i) + 1 for i in m.unused_rows],
        "unused_board_cols": [int(j) + 1 for j in m.unused_cols],
    }


@dataclass
class WiringPreset:
    "ZH: 命名接线预设：稳定 ID/版本、名称、标签、备注、兼容条件、自包含映射体与独立推荐搭配。 EN: Named wiring preset: stable id/version, name, tags, notes, compatibility, self-contained mapping body and separate recommendation pairing."
    id: str = ""
    version: int = 1
    name: str = ""
    tags: tuple = ()
    notes: str = ""
    created_utc: str = ""
    modified_utc: str = ""
    compat: dict = field(default_factory=dict)
    mapping: dict = field(default_factory=dict)
    recommendation: dict = field(default_factory=dict)
    schema: str = SCHEMA_PRESET

    def to_dict(self) -> dict:
        snap = dict(self.mapping or {})
        snap["mapping_id"] = self.id
        snap["mapping_version"] = int(self.version)
        snap["name"] = self.name
        snap["tags"] = list(self.tags)
        snap["notes"] = self.notes
        snap["recommendation"] = dict(self.recommendation or {})
        snap["created_utc"] = self.created_utc
        snap["modified_utc"] = self.modified_utc
        out = dict(snap)
        out.update({
            "schema": SCHEMA_PRESET, "id": self.id, "version": int(self.version),
            "name": self.name, "tags": list(self.tags), "notes": self.notes,
            "created_utc": self.created_utc, "modified_utc": self.modified_utc,
            "compat": dict(self.compat or {}), "mapping": snap,
            "recommendation": dict(self.recommendation or {}),
        })
        return out

    @classmethod
    def from_map(cls, mapping: WiringMap, *, name: str, preset_id: str | None = None,
                 version: int = 1, tags: Any = (), notes: str = "", recommendation: Mapping | None = None,
                 created_utc: str | None = None, modified_utc: str | None = None) -> "WiringPreset":
        if not isinstance(mapping, WiringMap):
            mapping = WiringMap.from_snapshot(mapping)
        now = now_utc()
        pid = str(preset_id or ("wp_" + secrets.token_hex(6)))
        snap = mapping.snapshot()
        rec = _clean_recommendation(recommendation)
        snap["mapping_id"] = pid
        snap["mapping_version"] = int(version)
        snap["name"] = _clean_name(name, default=_tr("ui.wiring.preset.default_name"))
        snap["tags"] = list(_clean_tags(tags))
        snap["notes"] = _clean_name(notes, max_len=MAX_NOTE_LEN)
        snap["recommendation"] = rec
        snap["source"] = mapping.source or "preset"
        return cls(id=pid, version=int(version), name=snap["name"], tags=tuple(snap["tags"]),
                   notes=snap["notes"], created_utc=str(created_utc or now),
                   modified_utc=str(modified_utc or now), compat=_compat_from_map(mapping),
                   mapping=snap, recommendation=rec)

    @classmethod
    def from_dict(cls, doc: Mapping, *, now: str | None = None) -> "WiringPreset":
        "ZH: 严格解析预设字典（有界 schema/字段/尺寸；映射必须完整且为合法双射或带未接清单的小阵列映射）。 EN: Strictly parse a preset dict (bounded schema/fields/sizes; mapping must be complete and valid)."
        if not isinstance(doc, Mapping):
            raise PresetError("preset_corrupt", "preset must be an object")
        schema = doc.get("schema")
        if schema != SCHEMA_PRESET:
            raise PresetError("preset_schema_unsupported", f"unsupported preset schema: {schema!r}")
        raw_mapping = doc.get("mapping")
        if not isinstance(raw_mapping, Mapping):
            raise PresetError("preset_corrupt", "preset lacks mapping object")
        try:
            m = WiringMap.from_snapshot(raw_mapping)
        except WiringError as exc:
            raise PresetError("preset_corrupt", "preset mapping invalid: " + str(exc), issues=exc.issues)
        if any(v == UNDETERMINED for v in m.row_to_sensor + m.col_to_sensor):  # pragma: no cover
            raise PresetError("preset_corrupt", "preset mapping has undetermined lines")
        pid = str(doc.get("id") or "")
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", pid):
            pid = "wp_" + secrets.token_hex(6)
        name = _clean_name(doc.get("name"), default=_tr("ui.wiring.preset.default_name"))
        tags = _clean_tags(doc.get("tags"))
        notes = _clean_name(doc.get("notes"), max_len=MAX_NOTE_LEN)
        now_s = str(now or now_utc())
        try:
            version = max(1, int(doc.get("version", 1)))
        except Exception:
            version = 1
        created = str(doc.get("created_utc") or now_s)
        modified = str(doc.get("modified_utc") or created)
        rec = _clean_recommendation(doc.get("recommendation") or raw_mapping.get("recommendation"))
        compat = _compat_from_map(m)
        if isinstance(doc.get("compat"), Mapping):
            for k in ("board_id", "board_revision", "profile_id", "pin_source", "channel_source"):
                if doc["compat"].get(k) is not None and str(doc["compat"][k]) != str(compat.get(k) or ""):
                    if k in ("board_id", "pin_source", "channel_source"):
                        raise PresetError("preset_corrupt", f"preset compat {k} conflicts with mapping body")
        out = cls(id=pid, version=version, name=name, tags=tags, notes=notes, created_utc=created,
                  modified_utc=modified, compat=compat, mapping=raw_mapping, recommendation=rec)
        # normalize stored mapping metadata | ZH: 规范映射元数据
        m2 = m.with_pose(m.pose)
        snap = m2.snapshot()
        snap["mapping_id"] = pid
        snap["mapping_version"] = version
        snap["name"] = name
        snap["tags"] = list(tags)
        snap["notes"] = notes
        snap["recommendation"] = rec
        snap["created_utc"] = created
        snap["modified_utc"] = modified
        out.mapping = snap
        return out

    def to_map(self) -> WiringMap:
        "ZH: 从预设还原不可变映射（保留预设 ID/版本）。 EN: Restore the immutable mapping from the preset (keeps preset id/version)."
        return WiringMap.from_preset(self)

    def compat_issues(self, target: Any) -> LintReport:
        return preset_compat(self, target)

    def compatible_with(self, target: Any) -> bool:
        return self.compat_issues(target).ok


def _clean_recommendation(rec: Any) -> dict:
    "ZH: 推荐搭配（与阻压曲线分开存储）：仅保存稳定样片 ID/修订/短号与备注。 EN: Recommendation pairing (separate from pressure curves): only stable sample id/revision/short id and note."
    if not isinstance(rec, Mapping):
        return {}
    return {
        "sensor_device_id": _clean_name(rec.get("sensor_device_id") or rec.get("device_id"), max_len=120),
        "sensor_revision": _clean_name(rec.get("sensor_revision") or rec.get("revision"), max_len=80),
        "sensor_short_id": _clean_name(rec.get("sensor_short_id") or rec.get("short_id"), max_len=40),
        "note": _clean_name(rec.get("note"), max_len=400),
    }


def _compat_target_fields(target: Any) -> dict:
    "ZH: 归一化兼容性检查的目标字段（板卡事实、目标字典或宿主对象）。 EN: Normalize target fields for compatibility checks (board facts, target dict or host object)."
    if isinstance(target, BoardFacts):
        return {"board_id": target.board_id, "model": target.model, "rows": target.rows, "cols": target.cols,
                "revision": None, "interfaces": list(target.interfaces), "profile_id": target.profile_id,
                "profile_rev": target.profile_rev, "map_id": target.map_id,
                "sensor_rows": None, "sensor_cols": None, "facts": target}
    d: dict = {}
    if isinstance(target, Mapping):
        d = dict(target)
    else:
        for attr in ("board_id", "model", "rows", "cols", "revision", "hw_revision", "interfaces",
                     "profile_id", "profile_rev", "map_id", "sensor_rows", "sensor_cols",
                     "source", "label", "uid_hex", "key"):
            if hasattr(target, attr):
                val = getattr(target, attr)
                if not callable(val):
                    d[attr] = val
        info = getattr(target, "info", None)
        if info is not None:
            d.setdefault("rows", getattr(info, "rows", None))
            d.setdefault("cols", getattr(info, "cols", None))
            d.setdefault("model", getattr(info, "model", None))
            d.setdefault("revision", getattr(info, "hw_revision", None))
            d.setdefault("map_id", getattr(info, "map_id", None))
    out = {
        "board_id": str(d.get("board_id") or ""), "model": d.get("model"),
        "rows": d.get("rows", d.get("board_rows")), "cols": d.get("cols", d.get("board_cols")),
        "revision": d.get("revision", d.get("hw_revision")),
        "interfaces": list(d.get("interfaces") or []) if d.get("interfaces") is not None else None,
        "profile_id": d.get("profile_id"), "profile_rev": d.get("profile_rev"),
        "map_id": d.get("map_id"), "sensor_rows": d.get("sensor_rows"),
        "sensor_cols": d.get("sensor_cols"), "facts": None,
    }
    if not out["board_id"]:
        if out["model"] == 1:
            out["board_id"] = BOARD_L1
        elif out["model"] == 0xFF01 or d.get("source") == "sim":
            out["board_id"] = BOARD_SIM32
    if out["board_id"] in BOARD_REGISTRY:
        out["facts"] = BOARD_REGISTRY[out["board_id"]]
    return out


def preset_compat(preset_or_map: Any, target: Any) -> LintReport:
    """ZH: 预设/映射与目标板卡的兼容性：板型、型号、原始尺寸、接口、硬件修订、方案号、映射号、脚位表、
    传感器尺寸与未接清单；电气脚位映射要求修订已核对。返回可定位报告（error 阻止应用，warning 提示复核）。
    EN: Preset/mapping compatibility with a target board: model, raw size, interfaces, hardware revision,
    profile, map id, pin facts, sensor size and unused list; electrical-pin mappings require a verified
    revision. Located report: errors block apply, warnings request review."""
    report = LintReport()
    if isinstance(preset_or_map, WiringPreset):
        m = preset_or_map.to_map()
        preset_rev = preset_or_map.compat.get("board_revision")
        requires_pins = bool(preset_or_map.compat.get("requires_pin_facts")) or bool(
            m.pin_source == PIN_SOURCE_ELECTRICAL or m.channel_source == CHANNEL_SOURCE_ELECTRICAL)
        preset_interfaces = list(preset_or_map.compat.get("interfaces") or m.interfaces)
        preset_profile_id = preset_or_map.compat.get("profile_id", m.profile_id)
        preset_profile_rev = preset_or_map.compat.get("profile_rev", m.profile_rev)
        preset_map_id = preset_or_map.compat.get("map_id", m.map_id)
        preset_layout = {
            "board_id": preset_or_map.compat.get("board_id") or m.board_id,
            "model": preset_or_map.compat.get("board_model", m.board_model),
            "rows": preset_or_map.compat.get("board_rows", m.board_rows),
            "cols": preset_or_map.compat.get("board_cols", m.board_cols),
        }
        preset_rows, preset_cols = m.board_rows, m.board_cols
        pin_facts = {"row_connector": m.board.row_connector.to_dict(), "col_connector": m.board.col_connector.to_dict()}
        unused_r = [int(i) + 1 for i in m.unused_rows]
        unused_c = [int(j) + 1 for j in m.unused_cols]
    elif isinstance(preset_or_map, WiringMap):
        m = preset_or_map
        preset_rev = m.board_revision
        requires_pins = bool(m.pin_source == PIN_SOURCE_ELECTRICAL or m.channel_source == CHANNEL_SOURCE_ELECTRICAL)
        preset_interfaces = list(m.interfaces)
        preset_profile_id, preset_profile_rev, preset_map_id = m.profile_id, m.profile_rev, m.map_id
        preset_layout = {"board_id": m.board_id, "model": m.board_model, "rows": m.board_rows, "cols": m.board_cols}
        preset_rows, preset_cols = m.board_rows, m.board_cols
        pin_facts = {"row_connector": m.board.row_connector.to_dict(), "col_connector": m.board.col_connector.to_dict()}
        unused_r = [int(i) + 1 for i in m.unused_rows]
        unused_c = [int(j) + 1 for j in m.unused_cols]
    else:
        p = WiringPreset.from_dict(preset_or_map)
        return preset_compat(p, target)
    t = _compat_target_fields(target)
    facts: BoardFacts | None = t.get("facts")
    target_board_id = t.get("board_id") or ""
    if preset_layout["board_id"] and target_board_id and str(preset_layout["board_id"]) != str(target_board_id):
        report.add("board_mismatch", group="board", where="board",
                   params={"where": "target", "expected": str(preset_layout["board_id"]), "actual": str(target_board_id)},
                   hint="ui.wiring.hint.board_model")
    if preset_layout["model"] is not None and t.get("model") is not None and int(preset_layout["model"]) != int(t["model"]):
        report.add("board_model_mismatch", group="board", where="model",
                   params={"where": "target", "expected": str(preset_layout["model"]), "actual": str(t["model"])},
                   hint="ui.wiring.hint.board_model")
    if t.get("rows") is not None and t.get("cols") is not None and (int(t["rows"]), int(t["cols"])) != (preset_rows, preset_cols):
        report.add("size_mismatch", group="board", where="size",
                   params={"where": "target", "expected": f"{preset_rows}x{preset_cols}",
                           "actual": f"{t['rows']}x{t['cols']}"}, hint="ui.wiring.hint.board_model")
    if preset_interfaces and t.get("interfaces"):
        if set(str(v) for v in preset_interfaces) != set(str(v) for v in t["interfaces"]):
            report.add("interface_mismatch", group="board", where="interfaces",
                       params={"where": "target", "expected": ", ".join(str(v) for v in preset_interfaces),
                               "actual": ", ".join(str(v) for v in t["interfaces"])},
                       hint="ui.wiring.hint.board_model")
    target_rev = t.get("revision")
    if requires_pins:
        if facts is not None and not facts.has_full_pin_facts:
            report.add("pin_facts_unavailable", group="board", where="pin_facts",
                       params={"where": target_board_id or "target"}, hint="ui.wiring.hint.pin_facts_unavailable")
        if not target_rev:
            report.add("revision_unverified", group="board", where="revision",
                       params={"where": target_board_id or "target", "actual": "—"},
                       hint="ui.wiring.hint.verify_revision")
        else:
            if facts is not None and facts.qualified_revisions and target_rev not in facts.qualified_revisions:
                report.add("revision_mismatch", group="board", where="revision",
                           params={"where": "target", "expected": "/".join(facts.qualified_revisions),
                                   "actual": str(target_rev)}, hint="ui.wiring.hint.verify_revision")
            if m.board_revision and str(target_rev) != str(m.board_revision):
                report.add("revision_mismatch", group="board", where="revision",
                           params={"where": "preset", "expected": str(m.board_revision), "actual": str(target_rev)},
                           hint="ui.wiring.hint.verify_revision")
        if facts is not None and facts.has_full_pin_facts:
            if pin_facts["row_connector"].get("pins") != list(facts.row_connector.pins) or \
                    pin_facts["col_connector"].get("pins") != list(facts.col_connector.pins):
                report.add("pin_facts_mismatch", group="board", where="pin_facts",
                           params={"where": target_board_id or "target", "expected": "verified pin table",
                                   "actual": "mismatch"}, hint="ui.wiring.hint.pin_facts_unavailable")
    else:
        if target_rev and preset_rev and str(target_rev) != str(preset_rev):
            report.add("revision_mismatch", group="board", where="revision", severity="warning",
                       params={"where": "target", "expected": str(preset_rev), "actual": str(target_rev)},
                       hint="ui.wiring.hint.review_revision")
        if facts is not None and target_rev and facts.qualified_revisions and target_rev not in facts.qualified_revisions:
            report.add("revision_mismatch", group="board", where="revision", severity="warning",
                       params={"where": "target", "expected": "/".join(facts.qualified_revisions),
                               "actual": str(target_rev)}, hint="ui.wiring.hint.review_revision")
    # Profile / map id | ZH: 方案号/映射号
    cand_profile = t.get("profile_id") if t.get("profile_id") is not None else (facts.profile_id if facts else None)
    if preset_profile_id is not None and cand_profile is not None and str(preset_profile_id) != str(cand_profile):
        report.add("profile_mismatch", group="board", where="profile",
                   params={"where": "target", "expected": str(preset_profile_id), "actual": str(cand_profile)},
                   hint="ui.wiring.hint.board_profile")
    if preset_profile_rev is not None and t.get("profile_rev") is not None and int(preset_profile_rev) != int(t["profile_rev"]):
        report.add("profile_mismatch", group="board", where="profile",
                   params={"where": "target", "expected": str(preset_profile_rev), "actual": str(t["profile_rev"])},
                   hint="ui.wiring.hint.board_profile")
    cand_map = t.get("map_id") if t.get("map_id") is not None else (facts.map_id if facts else None)
    if preset_map_id is not None and cand_map is not None and int(preset_map_id) != int(cand_map):
        report.add("map_id_mismatch", group="board", where="map_id",
                   params={"where": "target", "expected": str(preset_map_id), "actual": str(cand_map)},
                   hint="ui.wiring.hint.board_profile")
    # Target-declared sensor size | ZH: 目标声明样片尺寸
    if t.get("sensor_rows") is not None and t.get("sensor_cols") is not None:
        if (int(t["sensor_rows"]), int(t["sensor_cols"])) != (m.sensor_rows, m.sensor_cols):
            report.add("sensor_size_mismatch", group="board", where="sensor_size",
                       params={"where": "target sensor", "expected": f"{m.sensor_rows}x{m.sensor_cols}",
                               "actual": f"{t['sensor_rows']}x{t['sensor_cols']}"},
                       hint="ui.wiring.hint.sensor_size")
    # Unused confirmation for small arrays | ZH: 小阵列未接清单
    if (unused_r or unused_c) and not bool(m.unused_confirmed):
        report.add("unused_not_confirmed", group="board", where="unused",
                   params={"where": "unused", "expected": "confirmed unused list", "actual": "unconfirmed"},
                   hint="ui.wiring.hint.unused_not_confirmed")
    return report


@dataclass
class ImportOutcome:
    "ZH: 预设导入结果（动作、冲突处置、重复项警告）。 EN: Preset import outcome (action, conflict resolution, duplicate warnings)."
    preset: WiringPreset | None = None
    action: str = "created"
    duplicate_of: list = field(default_factory=list)
    resolved_conflict: str = ""
    warnings: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"preset": self.preset.to_dict() if self.preset else None, "action": self.action,
                "duplicate_of": list(self.duplicate_of), "resolved_conflict": self.resolved_conflict,
                "warnings": list(self.warnings)}


class WiringPresetStore:
    """ZH: 本地接线预设库（一预设一 JSON 文件；root 可注入；导入有界 schema；冲突/重复明确处置；
    删除预设绝不影响已冻结的录制快照）。EN: Local wiring preset store (one JSON file per preset;
    injectable root; bounded import schema; explicit conflict/duplicate handling; deleting a preset
    never affects frozen recording snapshots)."""

    def __init__(self, root: Any = None, *, now: Any = None, max_presets: int = MAX_PRESETS):
        self.root = Path(root) if root is not None else _default_presets_root()
        self._now = now or now_utc
        self.max_presets = int(max_presets)
        self.last_errors: list = []

    def _ensure_root(self):
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, pid: str) -> Path:
        pid = str(pid)
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", pid) or pid in (".", ".."):
            raise PresetError("preset_id_invalid", f"invalid preset id: {pid!r}")
        return self.root / f"{pid}.json"

    def _write(self, preset: WiringPreset):
        self._ensure_root()
        path = self._path(preset.id)
        data = preset.to_dict()
        text = json.dumps(data, ensure_ascii=False, indent=2)
        if len(text.encode("utf-8")) > MAX_PRESET_BYTES:
            raise PresetError("preset_too_large", "preset exceeds bounded size")
        tmp = path.with_name(path.name + f".{os.getpid()}.{secrets.token_hex(2)}.tmp")
        try:
            tmp.write_text(text + "\n", encoding="utf-8")
            os.replace(tmp, path)
        finally:
            try:
                if tmp.exists():
                    tmp.unlink()
            except Exception:
                pass

    def _load_file(self, path: Path) -> WiringPreset | None:
        try:
            if path.stat().st_size > MAX_PRESET_BYTES:
                raise PresetError("preset_too_large", "preset file too large")
            doc = json.loads(path.read_text(encoding="utf-8"))
            return WiringPreset.from_dict(doc, now=self._now())
        except Exception as exc:
            self.last_errors.append({"file": path.name, "error": type(exc).__name__ + ": " + str(exc)})
            return None

    def list(self) -> list:
        "ZH: 列出全部有效预设（修改时间倒序；损坏文件跳过并记入 last_errors）。 EN: List valid presets (modified desc; corrupt files are skipped and recorded in last_errors)."
        self.last_errors = []
        if not self.root.exists():
            return []
        out = []
        for p in sorted(self.root.glob("*.json")):
            pr = self._load_file(p)
            if pr is not None:
                out.append(pr)
        out.sort(key=lambda x: (x.modified_utc or "", x.name or ""), reverse=True)
        return out

    def count(self) -> int:
        return len(self.list())

    def get(self, pid: str) -> WiringPreset | None:
        try:
            path = self._path(pid)
        except PresetError:
            return None
        if not path.exists():
            return None
        self.last_errors = []
        return self._load_file(path)

    def _names(self, exclude_id: str | None = None) -> list:
        return [p.name.lower() for p in self.list() if p.id != exclude_id]

    def _unique_name(self, base: str, exclude_id: str | None = None) -> str:
        base = _clean_name(base, default=_tr("ui.wiring.preset.default_name"))
        existing = set(self._names(exclude_id))
        if base.lower() not in existing:
            return base
        for k in range(2, 999):
            cand = _clean_name(f"{base} ({k})", default=base)
            if cand.lower() not in existing:
                return cand
        return base

    def _check_name(self, name: str, exclude_id: str | None = None, unique: bool = False) -> str:
        nm = _clean_name(name, default=_tr("ui.wiring.preset.default_name"))
        existing = self._names(exclude_id)
        if nm.lower() in existing:
            if unique:
                return self._unique_name(nm, exclude_id)
            other = next((p for p in self.list() if p.name.lower() == nm.lower() and p.id != exclude_id), None)
            raise PresetConflictError("preset_name_conflict", f"preset name already exists: {nm}",
                                      existing_id=other.id if other else "", existing_name=nm)
        return nm

    @staticmethod
    def _coerce_map(mapping: Any) -> WiringMap:
        if isinstance(mapping, WiringMap):
            return mapping
        if isinstance(mapping, Mapping):
            try:
                return WiringMap.from_snapshot(mapping)
            except WiringError:
                return WiringMap.from_mapping_dict(mapping)
        raise PresetError("preset_corrupt", "mapping must be a WiringMap or mapping dict")

    def _new_id(self) -> str:
        for _ in range(20):
            pid = "wp_" + secrets.token_hex(6)
            if not self._path(pid).exists():
                return pid
        return "wp_" + secrets.token_hex(10)

    def create(self, name: str, mapping: Any, *, tags: Any = (), notes: str = "",
               recommendation: Mapping | None = None, preset_id: str | None = None,
               unique_name: bool = False, created_utc: str | None = None) -> WiringPreset:
        "ZH: 新建命名预设（默认要求名称唯一；unique_name=True 自动加序号）。 EN: Create a named preset (unique names by default; unique_name=True auto-suffixes)."
        if len(self.list()) >= self.max_presets and preset_id is None:
            raise PresetError("preset_limit_exceeded", f"preset limit {self.max_presets} reached")
        m = self._coerce_map(mapping)
        nm = self._check_name(name, None, unique=unique_name)
        now = self._now()
        pid = self._new_id()
        if preset_id:
            if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", str(preset_id)):
                raise PresetError("preset_id_invalid", "invalid preset id")
            if self._path(preset_id).exists():
                raise PresetConflictError("preset_id_conflict", "preset id already exists", existing_id=str(preset_id))
            pid = str(preset_id)
        preset = WiringPreset.from_map(m, name=nm, preset_id=pid, version=1, tags=tags, notes=notes,
                                       recommendation=recommendation, created_utc=created_utc or now,
                                       modified_utc=now)
        self._write(preset)
        return preset

    def update(self, pid: str, *, name: str | None = None, mapping: Any = None, tags: Any = None,
               notes: str | None = None, recommendation: Mapping | None = None,
               unique_name: bool = False, bump_version: bool = True) -> WiringPreset:
        "ZH: 更新预设（版本号+1，保留创建时间；名称冲突需显式 unique_name 或改名）。 EN: Update a preset (bumps version, keeps created time; name conflicts need unique_name or another name)."
        existing = self.get(pid)
        if existing is None:
            raise PresetError("preset_not_found", f"preset not found: {pid}")
        nm = existing.name
        if name is not None:
            nm = self._check_name(name, exclude_id=pid, unique=unique_name)
        m = existing.to_map() if mapping is None else self._coerce_map(mapping)
        new_tags = existing.tags if tags is None else _clean_tags(tags)
        new_notes = existing.notes if notes is None else _clean_name(notes, max_len=MAX_NOTE_LEN)
        new_rec = existing.recommendation if recommendation is None else _clean_recommendation(recommendation)
        ver = int(existing.version) + 1 if bump_version else int(existing.version)
        now = self._now()
        preset = WiringPreset.from_map(m, name=nm, preset_id=pid, version=ver, tags=new_tags,
                                       notes=new_notes, recommendation=new_rec,
                                       created_utc=existing.created_utc, modified_utc=now)
        self._write(preset)
        return preset

    def rename(self, pid: str, new_name: str, *, unique_name: bool = False) -> WiringPreset:
        return self.update(pid, name=new_name, unique_name=unique_name)

    def copy(self, pid: str, new_name: str | None = None) -> WiringPreset:
        "ZH: 复制预设（新 ID、版本 1、自动唯一名称；复制时保留推荐搭配）。 EN: Copy a preset (new id, version 1, auto-unique name; keeps recommendation)."
        existing = self.get(pid)
        if existing is None:
            raise PresetError("preset_not_found", f"preset not found: {pid}")
        if len(self.list()) >= self.max_presets:
            raise PresetError("preset_limit_exceeded", f"preset limit {self.max_presets} reached")
        base = new_name or _tr("ui.wiring.preset.copy_name", name=existing.name)
        nm = self._unique_name(base)
        now = self._now()
        preset = WiringPreset.from_map(existing.to_map(), name=nm, preset_id=self._new_id(), version=1,
                                       tags=existing.tags, notes=existing.notes,
                                       recommendation=existing.recommendation, created_utc=now,
                                       modified_utc=now)
        self._write(preset)
        return preset

    def delete(self, pid: str) -> bool:
        "ZH: 删除预设文件；已保存的录制快照/历史回放不受影响。 EN: Delete the preset file; frozen recording snapshots and replay are unaffected."
        try:
            path = self._path(pid)
        except PresetError:
            return False
        if not path.exists():
            return False
        try:
            path.unlink()
            return True
        except OSError:
            return False

    def find_duplicate(self, mapping: Any) -> list:
        "ZH: 找出与给定映射内容相同的预设（按内容指纹）。 EN: Find presets with the same mapping content (content fingerprint)."
        try:
            m = self._coerce_map(mapping)
        except Exception:
            return []
        fp = m.fingerprint()
        out = []
        for pr in self.list():
            try:
                if pr.to_map().fingerprint() == fp:
                    out.append(pr)
            except Exception:
                continue
        return out

    def import_doc(self, doc: Any, *, on_conflict: str = "error", on_duplicate: str = "warn",
                   new_name: str | None = None) -> ImportOutcome:
        """ZH: 导入完整预设/快照 JSON（有界）；id 冲突处置：error / rename / overwrite / skip；
        重复内容处置：warn / skip / error；同名自动加序号不覆盖他人。EN: Import a full preset/snapshot
        JSON (bounded); id conflict policy: error/rename/overwrite/skip; duplicate content policy:
        warn/skip/error; name collisions auto-suffix and never overwrite another preset."""
        if not isinstance(doc, Mapping):
            raise PresetError("preset_corrupt", "preset JSON must be an object")
        on_conflict = str(on_conflict or "error").lower()
        on_duplicate = str(on_duplicate or "warn").lower()
        if on_conflict not in ("error", "rename", "overwrite", "skip"):
            raise PresetError("preset_corrupt", f"unknown conflict policy: {on_conflict}")
        if on_duplicate not in ("warn", "skip", "error"):
            raise PresetError("preset_corrupt", f"unknown duplicate policy: {on_duplicate}")
        schema = doc.get("schema")
        if schema == SCHEMA_SNAPSHOT:
            try:
                m = WiringMap.from_snapshot(doc)
            except WiringError as exc:
                raise PresetError("preset_corrupt", "snapshot cannot be imported: " + str(exc), issues=exc.issues)
            name = _clean_name(new_name or doc.get("name") or _tr("ui.wiring.preset.default_name"))
            now = self._now()
            cand = WiringPreset.from_map(m, name=name, preset_id=None, version=int(doc.get("mapping_version") or 1),
                                         tags=doc.get("tags") or (), notes=doc.get("notes") or "",
                                         recommendation=doc.get("recommendation"),
                                         created_utc=now, modified_utc=now)
            raw_id = ""
        elif schema == SCHEMA_PRESET:
            cand = WiringPreset.from_dict(doc, now=self._now())
            raw_id = cand.id
            if new_name is not None:
                cand.name = _clean_name(new_name, default=cand.name)
        else:
            raise PresetError("preset_schema_unsupported", f"unsupported schema: {schema!r}")
        # Bound check | ZH: 大小边界
        try:
            if len(json.dumps(cand.to_dict(), ensure_ascii=False).encode("utf-8")) > MAX_PRESET_BYTES:
                raise PresetError("preset_too_large", "preset exceeds bounded size")
        except PresetError:
            raise
        except Exception:
            pass
        existing = self.get(raw_id) if raw_id else None
        warnings: list = []
        dup = self.find_duplicate(cand.to_map())
        dup_ids = [p.id for p in dup if p.id != raw_id]
        if dup_ids and on_duplicate == "error":
            raise PresetConflictError("preset_duplicate", "duplicate preset content", existing_id=dup_ids[0])
        if dup_ids and on_duplicate == "skip" and existing is None:
            return ImportOutcome(preset=next(p for p in dup if p.id == dup_ids[0]), action="skipped_duplicate",
                                 duplicate_of=dup_ids, warnings=["duplicate_content"])
        if dup_ids:
            warnings.append("duplicate_content:" + ",".join(dup_ids))
        now = self._now()
        if existing is not None:
            if on_conflict == "error":
                raise PresetConflictError("preset_id_conflict", "preset id already exists",
                                          existing_id=existing.id, existing_name=existing.name)
            if on_conflict == "skip":
                return ImportOutcome(preset=existing, action="skipped", duplicate_of=dup_ids,
                                     resolved_conflict="skip", warnings=warnings)
            if on_conflict == "overwrite":
                nm = cand.name
                if nm.lower() != existing.name.lower() and nm.lower() in set(self._names(existing.id)):
                    nm = self._unique_name(nm, existing.id)
                preset = WiringPreset.from_map(cand.to_map(), name=nm, preset_id=existing.id,
                                               version=int(existing.version) + 1, tags=cand.tags,
                                               notes=cand.notes, recommendation=cand.recommendation,
                                               created_utc=existing.created_utc, modified_utc=now)
                self._write(preset)
                return ImportOutcome(preset=preset, action="overwritten", duplicate_of=dup_ids,
                                     resolved_conflict="overwrite", warnings=warnings)
            # rename -> new id | ZH: 重命名新建
            if len(self.list()) >= self.max_presets:
                raise PresetError("preset_limit_exceeded", f"preset limit {self.max_presets} reached")
            nm = self._unique_name(cand.name, None)
            preset = WiringPreset.from_map(cand.to_map(), name=nm, preset_id=self._new_id(), version=1,
                                           tags=cand.tags, notes=cand.notes,
                                           recommendation=cand.recommendation, created_utc=now, modified_utc=now)
            self._write(preset)
            return ImportOutcome(preset=preset, action="renamed", duplicate_of=dup_ids,
                                 resolved_conflict="rename", warnings=warnings)
        if len(self.list()) >= self.max_presets:
            raise PresetError("preset_limit_exceeded", f"preset limit {self.max_presets} reached")
        nm = self._unique_name(cand.name, None)
        preset = WiringPreset.from_map(cand.to_map(), name=nm, preset_id=(raw_id if raw_id and not self._path(raw_id).exists() else self._new_id()),
                                       version=(cand.version if raw_id else 1), tags=cand.tags,
                                       notes=cand.notes, recommendation=cand.recommendation,
                                       created_utc=cand.created_utc or now, modified_utc=now)
        self._write(preset)
        return ImportOutcome(preset=preset, action="created", duplicate_of=dup_ids, warnings=warnings)

    def import_text(self, text: str, **kw) -> ImportOutcome:
        raw = str(text or "").replace("\ufeff", "")
        if len(raw.encode("utf-8")) > MAX_PRESET_BYTES:
            raise PresetError("preset_too_large", "preset exceeds bounded size")
        try:
            doc = json.loads(raw)
        except Exception as exc:
            raise PresetError("preset_corrupt", "invalid JSON: " + str(exc))
        return self.import_doc(doc, **kw)

    def import_file(self, path: Any, **kw) -> ImportOutcome:
        p = Path(path)
        if not p.exists():
            raise PresetError("preset_not_found", f"file not found: {p}")
        if p.stat().st_size > MAX_PRESET_BYTES:
            raise PresetError("preset_too_large", f"file exceeds {MAX_PRESET_BYTES} bytes")
        return self.import_text(p.read_text(encoding="utf-8"), **kw)

    def export_doc(self, pid: str) -> dict:
        pr = self.get(pid)
        if pr is None:
            raise PresetError("preset_not_found", f"preset not found: {pid}")
        return pr.to_dict()

    def export_text(self, pid: str, *, indent: int = 2) -> str:
        return json.dumps(self.export_doc(pid), ensure_ascii=False, indent=indent) + "\n"

    def export_file(self, pid: str, path: Any):
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        text = self.export_text(pid)
        tmp = p.with_name(p.name + f".{os.getpid()}.tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, p)
        return p


__all__ = [
    "WiringError", "PresetError", "PresetConflictError", "TargetOccupied", "LineLocked",
    "LintIssue", "LintReport", "DisplayPose", "BoardFacts", "ConnectorFacts",
    "L1_FACTS", "SIM32_FACTS", "BOARD_REGISTRY", "BOARD_L1", "BOARD_SIM32", "BOARD_CUSTOM",
    "ROW_PINS_L1", "COL_PINS_L1", "P_ROWS_SIM32", "P_COLS_SIM32", "L1_PIN_SOURCE", "SIM32_PIN_SOURCE",
    "resolve_board_facts", "board_facts_for_target", "custom_board", "line_label", "sensor_line_label",
    "logical_first_targets", "electrical_pin_targets", "parse_paste_values",
    "lint_mapping", "mapping_from_passing_orders", "mapping_from_gesture_candidate",
    "passing_orders_from_mapping", "evaluate_press_check",
    "resolve_record_mapping", "attach_wiring_snapshot", "wire_snapshot_in_manifest",
    "RecordMappingResolution", "WiringMap", "MappingDraft", "PasteResult",
    "WiringPreset", "WiringPresetStore", "ImportOutcome", "preset_compat",
    "csv_template_text", "parse_wiring_csv", "CsvImportResult", "CSV_COLUMNS",
    "UNDETERMINED", "LINE_MAPPED", "LINE_UNUSED", "LINE_UNDETERMINED",
    "PIN_SOURCE_LOGICAL", "PIN_SOURCE_ELECTRICAL", "PIN_SOURCE_CUSTOM",
    "CHANNEL_SOURCE_LOGICAL", "CHANNEL_SOURCE_ELECTRICAL",
    "SCHEMA_PRESET", "SCHEMA_SNAPSHOT", "SCHEMA_DRAFT", "SCHEMA_CSV", "SCHEMA_EXPORT",
    "COORDINATE_BASE_UI", "now_utc", "default_presets_root",
]


def default_presets_root() -> Path:
    return _default_presets_root()
