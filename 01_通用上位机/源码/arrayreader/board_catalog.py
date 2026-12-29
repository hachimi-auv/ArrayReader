"""ZH: 板卡中心与两款可仿真板卡的展示目录。展示描述与运行时 INFO 能力分开；SIM-32 仅作规划中的仿真描述，不写入正式硬件目录。
EN: Display catalogue for the board center and the two simulators. Presentation data stays separate from runtime INFO capabilities; SIM-32 is a planned simulation description and is never registered as released hardware.
"""
from __future__ import annotations

import json
from . import resources
from .i18n import tr as _tr

# Stable profile IDs used by the board center, help and context entries.
BOARD_L1 = "l1_v1_mini"
BOARD_SIM32 = "sim32_virtual"

BOARD_ORDER = (BOARD_L1, BOARD_SIM32)

BOARDS = {
    BOARD_L1: {
        "id": BOARD_L1,
        "kind": "l1",
        "model": 1,
        "rows": 12,
        "cols": 12,
        "title_key": "ui.board.l1.title",
        "short_key": "ui.board.l1.short",
        "status_key": "ui.board.l1.status",
        "intro_key": "ui.board.intro.l1",
        "try_key": "ui.board.try.l1",
        "limits_key": "ui.board.limits.l1",
        "status": "existing",
        "hardware_status": "existing",
        "config": "L1-12",
        "board_id": "L1",
        "revision": "V1-mini",
        "scheme": "ctia_adc",
        "directions": (1,),
        "modes": (2,),
        "connection_modes": (("usb1", "ui.board.conn.usb1"), ("usb2", "ui.board.conn.usb2"), ("dual", "ui.board.conn.dual")),
        "default_connection": "usb1",
        "param_keys": (("ui.board.params.array", "ui.board.params.l1.array"),
                       ("ui.board.params.scan", "ui.board.params.l1.scan"),
                       ("ui.board.params.readout", "ui.board.params.l1.readout"),
                       ("ui.board.params.conn", "ui.board.params.l1.conn"),
                       ("ui.board.params.measure", "ui.board.params.l1.measure"),
                       ("ui.board.params.temp", "ui.board.params.l1.temp")),
        "resources": ("03_板卡/L1/V1-mini/board.json", "05_配置组合/L1-12.json", "04_读出方案/ctia_adc.json"),
        "factory_uid_text": "L1-A",
        "help_id": "boards",
        "can_connect_real": True,
    },
    BOARD_SIM32: {
        "id": BOARD_SIM32,
        "kind": "sim32",
        "model": 0xFF01,
        "rows": 32,
        "cols": 32,
        "title_key": "ui.board.sim32.title",
        "short_key": "ui.board.sim32.short",
        "status_key": "ui.board.sim32.status",
        "intro_key": "ui.board.intro.sim32",
        "try_key": "ui.board.try.sim32",
        "limits_key": "ui.board.limits.sim32",
        "status": "planned",
        "hardware_status": "planned",
        "config": "SIM-32",
        "board_id": "SIM",
        "revision": "virtual",
        "scheme": "ctia_time",
        "directions": (1, 2),
        "modes": (2,),
        "connection_modes": (("virtual", "ui.board.conn.virtual"),),
        "default_connection": "virtual",
        "param_keys": (("ui.board.params.array", "ui.board.params.sim32.array"),
                       ("ui.board.params.scan", "ui.board.params.sim32.scan"),
                       ("ui.board.params.mapping", "ui.board.params.sim32.mapping"),
                       ("ui.board.params.profile", "ui.board.params.sim32.profile"),
                       ("ui.board.params.conn", "ui.board.params.sim32.conn"),
                       ("ui.board.params.measure", "ui.board.params.sim32.measure"),
                       ("ui.board.params.temp", "ui.board.params.sim32.temp"),
                       ("ui.board.params.scope", "ui.board.params.sim32.scope")),
        "resources": ("03_板卡/SIM/virtual.json", "05_配置组合/SIM-32.json", "04_读出方案/ctia_time.json",
                      "02_通信与协议/examples/profiles/32x32_interleaved.json"),
        "factory_uid_text": "SIM-32",
        "help_id": "boards",
        "can_connect_real": False,
    },
}


def profiles() -> tuple:
    "ZH: 按稳定顺序返回两款板卡的展示描述。 EN: Return both board presentation profiles in stable order."
    return tuple(BOARDS[pid] for pid in BOARD_ORDER)


def profile(pid: str):
    "ZH: 取板卡展示描述；未知 ID 返回 None。 EN: Get one board presentation profile; unknown IDs return None."
    return BOARDS.get(str(pid or ""))


def profile_for_kind(kind: str):
    "ZH: 按仿真种类取展示描述。 EN: Get the display profile for a simulator kind."
    return BOARD_L1 if kind == "l1" else (BOARD_SIM32 if kind == "sim32" else None)


def title(pid: str) -> str:
    "ZH: 当前语言的板卡标题。 EN: Board title in the current language."
    p = profile(pid) or {}
    return _tr(p.get("title_key", "")) if p else str(pid or "")


def resource_summary(pid: str) -> dict:
    "ZH: 读取随程序配置的只读摘要（仅浏览用途；不覆盖握手 INFO）。 EN: Read read-only summaries from bundled profiles (browse only; never overrides the INFO handshake)."
    p = profile(pid) or {}
    out = {"profile_id": p.get("id"), "config": p.get("config"), "resources": [], "board": {}, "profile": {}, "scheme": {}}
    try:
        base = resources.resource_base()
        for rel in p.get("resources", ()):
            fp = base / rel
            if not fp.is_file():
                continue
            doc = json.loads(fp.read_text(encoding="utf-8-sig"))
            out["resources"].append(rel)
            if rel.endswith("board.json"):
                out["board"] = doc
            elif rel.startswith("05_配置组合"):
                out["profile"] = doc
            elif rel.startswith("04_读出方案"):
                out["scheme"] = doc
    except Exception:
        pass
    return out


def kind_for_board(board) -> str:
    "ZH: 从运行时板卡记录识别板卡中心种类（仅模拟板参与；实板不冒充模拟）。 EN: Map a runtime board record to a board-center kind (simulators only; real boards never masquerade as simulators)."
    if board is None or getattr(board, "source", "") != "sim":
        return ""
    model = getattr(board, "model", None)
    rows = getattr(board, "rows", 0)
    cols = getattr(board, "cols", 0)
    if model == 1:
        return "l1"
    if model == 0xFF01 and rows == 32 and cols == 32:
        return "sim32"
    return ""


def matching_boards(engine, kind: str) -> list:
    "ZH: 当前连接中属于该仿真种类的实例（按内部稳定 key 排序去重）。 EN: Connected simulator instances of a kind (deduplicated and ordered by stable internal key)."
    try:
        boards = list(engine.boards.values())
    except Exception:
        return []
    out = []
    seen = set()
    for b in boards:
        if (kind_for_board(b) == kind and getattr(b, "key", None) not in seen
                and getattr(b, "state", "") not in ("disconnected", "lost") and bool(getattr(b, "ports", None))):
            seen.add(b.key)
            out.append(b)
    return out


def connection_label(board) -> str:
    "ZH: 依据实际端口角色给出当前接口文字。 EN: Current interface label derived from actual port roles."
    if board is None:
        return "—"
    try:
        info = board.info
        if info is not None and getattr(info, "bidir", None) is not None:
            return _tr("ui.board.iface.virtual")
        roles = sorted(int(r) for r in (board.ports or {}))
    except Exception:
        roles = []
    names = []
    for r in roles:
        names.append("USB1" if r == 1 else ("USB2" if r == 2 else f"role {r}"))
    return " + ".join(names) if names else "—"


def actual_capabilities(board) -> dict:
    "ZH: 本次连接的实际能力摘要，严格取握手 INFO；无 INFO 时返回空。 EN: Actual capability summary for this connection, strictly from the INFO handshake; empty without INFO."
    if board is None or getattr(board, "info", None) is None:
        return {}
    info = board.info
    modes = []
    dirs = []
    max_mhz = 0
    if getattr(info, "bidir", None) is not None:
        bd = info.bidir
        modes = sorted({m for m, d, mhz in bd.limits if mhz > 0})
        dirs = sorted({d for m, d, mhz in bd.limits if mhz > 0})
        max_mhz = max([mhz for m, d, mhz in bd.limits] or [0])
    else:
        modes = sorted({m for m, mhz in (info.mode_table or ()) if mhz > 0}) or [2]
        dirs = [1]
        max_mhz = int(info.max_port or 0)
    return {"uid": getattr(board, "uid_hex", ""), "rows": info.rows, "cols": info.cols,
            "map_id": info.map_id, "protocol": f"1.{info.minor}",
            "modes": modes, "directions": dirs, "max_port_mhz": max_mhz,
            "max_acq_mhz": int(info.max_acq or 0), "interface": connection_label(board),
            "temp_sources": len(getattr(info, "temp_sources", ()) or ()),
            "bidir_profile": (info.bidir.profile_id, info.bidir.profile_rev) if getattr(info, "bidir", None) is not None else None}
