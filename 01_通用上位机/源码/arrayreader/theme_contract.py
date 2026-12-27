"""ZH: 主题结构规则的单一来源：运行时加载与候选校验共用全部必需键、颜色类型和 #RRGGBB 格式。
EN: Single source for theme structure rules: runtime loading and candidate validation share all required keys, value types and #RRGGBB format."""
from __future__ import annotations
import re

COLOR_KEYS = "bg panel nav top border text weak accent onAccent selected ok warn error status onStatus".split()
REQUIRED_TOP = ("schema", "id", "name", "name_en", "kind", "colors")
HEX_COLOR = re.compile(r"^#[0-9A-Fa-f]{6}$")


def validate_theme(data, expected_id=None) -> list:
    """ZH: 返回错误列表（空=有效）。EN: Return a list of errors (empty = valid)."""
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
    return errs
