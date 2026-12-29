"""ZH: 主题结构与内置清单的单一来源：运行时加载、选择器分组与候选校验共用全部必需键、颜色类型、#RRGGBB 格式以及 14 套内置主题的 ID/分组/顺序。

EN: Single source for theme structure and the built-in list: runtime loading, picker grouping and candidate validation share all required keys, value types, #RRGGBB format and the ID/group/order of the 14 built-in themes."""
from __future__ import annotations
import re

COLOR_KEYS = "bg panel nav top border text weak accent onAccent selected ok warn error status onStatus".split()
# ZH: 可选提示色键；旧 schema=1 主题没有这些键时由 ui.theme 从 panel/text/border 派生。
# EN: Optional tooltip colour keys; legacy schema=1 themes without them derive values from panel/text/border in ui.theme.
OPTIONAL_COLOR_KEYS = ("tooltipBg", "tooltipFg", "tooltipBorder")
REQUIRED_TOP = ("schema", "id", "name", "name_en", "kind", "colors")
HEX_COLOR = re.compile(r"^#[0-9A-Fa-f]{6}$")

# ZH: 内置主题的权威清单：分组与顺序独立于主题目录枚举，缺一套即构建检查失败；调整主题只改这里。
# EN: Authoritative built-in list: groups/order are independent of directory enumeration and a missing theme fails the build check; edit themes only here.
SYSTEM_THEME_ID = "system"
THEME_GROUPS = (
    ("system", ()),
    ("light", ("paper", "lavender", "celadon", "dune", "glacier", "rosewood")),
    ("dark", ("graphite", "ocean", "indigo", "pine", "ember", "polar")),
    ("hc", ("contrast", "contrast-light")),
)
# ZH: 1.3.0 已有六套继续兼容 schema=1 与既有配置；仅用于兼容性声明与回归说明。
# EN: The six themes shipped in 1.3.0 keep schema=1 and saved-config compatibility; kept for compatibility notes and regressions.
LEGACY_THEME_IDS = ("graphite", "paper", "lavender", "ocean", "contrast", "contrast-light")
# ZH: 除“跟随系统”外的 14 套内置主题按分组展开后的顺序。
# EN: The 14 built-in themes in grouped display order, excluding the synthetic "follow system" entry.
BUILTIN_THEME_GROUPS = tuple((group, tuple(ids)) for group, ids in THEME_GROUPS if group != "system")
BUILTIN_THEME_IDS = tuple(tid for _group, ids in BUILTIN_THEME_GROUPS for tid in ids)
BUILTIN_THEME_COUNT = len(BUILTIN_THEME_IDS)
THEME_GROUP_OF = {tid: group for group, ids in BUILTIN_THEME_GROUPS for tid in ids}
ALLOWED_KINDS = ("light", "dark", "hc-light", "hc-dark")


def is_high_contrast_kind(kind) -> bool:
    """ZH: 高对比类别判定（hc / hc-light / hc-dark）。 EN: High-contrast kind test (hc / hc-light / hc-dark)."""
    return str(kind or "").startswith("hc")


def group_for(theme_id, kind="") -> str:
    """ZH: 返回主题所属分组；内置主题按清单，额外主题按 kind 归入 light/dark/hc。 EN: Return the group for a theme; built-ins follow the list, extra themes fall back by kind."""
    tid = str(theme_id or "")
    if tid == SYSTEM_THEME_ID:
        return "system"
    if tid in THEME_GROUP_OF:
        return THEME_GROUP_OF[tid]
    if is_high_contrast_kind(kind):
        return "hc"
    return "dark" if str(kind or "") == "dark" else "light"


def missing_builtin_ids(available_ids) -> tuple:
    """ZH: 按内置顺序返回缺失的主题 ID；已加载集合可包含额外主题。 EN: Return missing built-in theme IDs in list order; the loaded set may contain extra themes."""
    have = {str(x) for x in (available_ids or ())}
    return tuple(tid for tid in BUILTIN_THEME_IDS if tid not in have)


def unknown_theme_ids(available_ids) -> tuple:
    """ZH: 返回不在内置清单中的额外有效主题 ID（排序稳定）。 EN: Return extra valid theme IDs outside the built-in list in stable order."""
    known = set(BUILTIN_THEME_IDS)
    return tuple(sorted({str(x) for x in (available_ids or ())} - known))


def validate_theme(data, expected_id=None) -> list:
    """ZH: 返回错误列表（空=有效）；旧六套无提示色键仍有效，可选提示色必须为 #RRGGBB。

    EN: Return a list of errors (empty = valid); legacy six themes without tooltip keys remain valid and optional tooltip colours must be #RRGGBB."""
    errs = []
    if not isinstance(data, dict):
        return ["theme must be a JSON object"]
    for k in REQUIRED_TOP:
        if k not in data: errs.append("missing key: " + k)
    if "schema" in data and data.get("schema") != 1: errs.append("schema must be 1")
    for k in ("id", "name", "name_en", "kind"):
        if k in data and (not isinstance(data[k], str) or not data[k].strip()): errs.append(k + " must be non-empty string")
    if expected_id is not None and data.get("id") != expected_id: errs.append("id must equal file stem: " + str(expected_id))
    if data.get("id") == "system": errs.append("system is reserved, not a theme id")
    colors = data.get("colors")
    if not isinstance(colors, dict):
        if "colors" in data: errs.append("colors must be an object")
        return errs
    for k in COLOR_KEYS:
        if k not in colors: errs.append("colors missing key: " + k)
    for k, v in colors.items():
        if not isinstance(v, str) or not HEX_COLOR.fullmatch(v):
            errs.append("invalid color %s: %r" % (k, v))
    # ZH: 可选提示键只校验格式；未知扩展键沿用旧行为不拒绝，保证旧 schema=1 与新可选键并存。
    # EN: Optional tooltip keys are format-checked only; unknown extension keys stay accepted as before so legacy schema=1 and new optional keys coexist.
    for k in OPTIONAL_COLOR_KEYS:
        if k in colors and (not isinstance(colors[k], str) or not HEX_COLOR.fullmatch(colors[k])):
            errs.append("invalid optional color %s: %r" % (k, colors[k]))
    return errs
