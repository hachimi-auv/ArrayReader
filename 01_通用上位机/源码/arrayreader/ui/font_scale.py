"""ZH: 应用内界面字号的单一来源：预设比例、全局设置读写、从原始基准缩放像素/字体/尺寸与 QSS。

EN: Single source for in-app UI font scaling: presets, global setting read/write, base-value
pixel/font/size helpers and QSS scaling.

ZH: 本模块无状态：所有缩放都从调用者给出的原始基准值和比例重新计算，绝不从上次缩放结果再乘，
因此 100→150→90→100 与连续多次增减不会累计误差；缺失或非法比例一律回退 100%。
EN: This module is stateless: every result is recomputed from the original base value and percent,
so 100→150→90→100 and repeated steps never accumulate; missing/invalid values fall back to 100%.
"""
from __future__ import annotations

import math
import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

FONT_SCALE_PRESETS = (90, 100, 110, 120, 130, 140, 150)
DEFAULT_FONT_SCALE = 100
MIN_FONT_SCALE = FONT_SCALE_PRESETS[0]
MAX_FONT_SCALE = FONT_SCALE_PRESETS[-1]
SETTINGS_KEY = "ui/font_scale"
PROPERTY_FONT_SCALE = "fontScalePercent"
BASE_FONT_PX = 13

_FONT_SIZE_RE = re.compile(r"(font-size\s*:\s*)(\d+(?:\.\d+)?)(\s*px)", re.IGNORECASE)
_MIN_HEIGHT_RE = re.compile(r"(min-height\s*:\s*)(\d+(?:\.\d+)?)(\s*px)", re.IGNORECASE)


def parse_percent(value) -> int | None:
    """ZH: 解析预设比例；仅接受 90/100/110/120/130/140/150（整数、整数值浮点、带 % 文本）。非法返回 None。
    EN: Parse a preset percent; only 90/100/110/120/130/140/150 (ints, whole floats, optional % text) are accepted; invalid returns None."""
    if isinstance(value, bool) or value is None:
        return None
    number = None
    if isinstance(value, (int, float)):
        number = float(value)
    elif isinstance(value, str):
        text = value.strip()
        if text.endswith("%"):
            text = text[:-1].strip()
        if not text:
            return None
        try:
            number = float(text)
        except (TypeError, ValueError):
            return None
    else:
        return None
    if not math.isfinite(number) or abs(number - round(number)) > 1e-9:
        return None
    pct = int(round(number))
    return pct if pct in FONT_SCALE_PRESETS else None


def normalize_percent(value, default: int = DEFAULT_FONT_SCALE) -> int:
    """ZH: 归一化为合法预设；非法时回退 default（若 default 也非法则回退 100）。
    EN: Normalize to a valid preset; invalid falls back to default (or 100 when default is invalid too)."""
    parsed = parse_percent(value)
    if parsed is not None:
        return parsed
    fallback = parse_percent(default)
    return fallback if fallback is not None else DEFAULT_FONT_SCALE


def read_percent(settings, default: int = DEFAULT_FONT_SCALE) -> int:
    """ZH: 读取全局 ui/font_scale；缺失/非法/读取异常一律回退默认（100%），不修改设置。
    EN: Read global ui/font_scale; missing, invalid or unreadable values fall back to default (100%) without writing."""
    fallback = normalize_percent(default)
    if settings is None:
        return fallback
    try:
        raw = settings.value(SETTINGS_KEY, None)
    except Exception:
        return fallback
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return fallback
    parsed = parse_percent(raw)
    return parsed if parsed is not None else DEFAULT_FONT_SCALE


def write_percent(settings, value, sync: bool = True) -> int:
    """ZH: 写入全局 ui/font_scale（非法值规范为 100%）；返回实际写入的预设比例。
    EN: Write global ui/font_scale (invalid values normalize to 100%); return the preset actually stored."""
    pct = normalize_percent(value)
    if settings is not None:
        settings.setValue(SETTINGS_KEY, int(pct))
        if sync:
            settings.sync()
    return pct


def step_percent(current, delta: int) -> int:
    """ZH: 在预设序列中移动 delta 步（边界夹紧）；非法当前值先回退 100%。
    EN: Move delta steps within the preset sequence (clamped at bounds); invalid current falls back to 100% first."""
    pct = normalize_percent(current)
    try:
        steps = int(delta)
    except (TypeError, ValueError):
        steps = 0
    idx = FONT_SCALE_PRESETS.index(pct) + steps
    idx = max(0, min(len(FONT_SCALE_PRESETS) - 1, idx))
    return FONT_SCALE_PRESETS[idx]


def can_step(current, delta: int) -> bool:
    """ZH: 当前比例在 delta 方向是否还能继续增减（用于放大/缩小动作的启用态）。
    EN: Whether the current percent can step further in the delta direction (for zoom action enablement)."""
    pct = normalize_percent(current)
    try:
        steps = int(delta)
    except (TypeError, ValueError):
        steps = 0
    if steps == 0:
        return False
    return step_percent(pct, 1 if steps > 0 else -1) != pct


def scaled_px(base_px, percent=DEFAULT_FONT_SCALE) -> int:
    """ZH: 从原始基准像素按比例缩放（四舍五入到整数逻辑像素）；非法比例回退 100%，非法基准抛 ValueError。
    EN: Scale an original base pixel value by percent (round half up to whole logical px); invalid percent falls back to 100%; invalid base raises ValueError."""
    if isinstance(base_px, bool):
        raise ValueError("base_px must be a non-negative number")
    try:
        base = Decimal(str(base_px))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError("base_px must be a non-negative number")
    if not base.is_finite() or base < 0:
        raise ValueError("base_px must be a non-negative number")
    pct = normalize_percent(percent)
    value = (base * Decimal(pct) / Decimal(100)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return int(value)


def scaled_size(base, percent=DEFAULT_FONT_SCALE):
    """ZH: 从原始 QSize/QSizeF/(w,h) 基准缩放为 QSize；始终基于基准，不接收也不保存上次结果。
    EN: Scale an original QSize/QSizeF/(w,h) base into QSize; never consumes a previously scaled result."""
    from PySide6.QtCore import QSize
    if isinstance(base, (tuple, list)) and len(base) == 2:
        base_w, base_h = base[0], base[1]
    elif hasattr(base, "width") and hasattr(base, "height"):
        base_w, base_h = base.width(), base.height()
    else:
        raise ValueError("base must be QSize/QSizeF or a (width, height) pair")
    return QSize(scaled_px(base_w, percent), scaled_px(base_h, percent))


def scaled_font(base_px, percent=DEFAULT_FONT_SCALE, *, family=None, weight=None, bold: bool = False):
    """ZH: 构建逻辑像素字体（不使用 pt，避免系统 DPI 重复相乘）；基准字号来自原始设计值。
    EN: Build a logical-pixel QFont (never pt, so system DPI is not multiplied twice); base size is the original design value."""
    from PySide6.QtGui import QFont
    font = QFont()
    if family:
        if isinstance(family, (list, tuple)):
            font.setFamilies([str(x) for x in family])
        else:
            font.setFamily(str(family))
    font.setPixelSize(max(1, scaled_px(base_px, percent)))
    if weight is not None:
        try:
            font.setWeight(weight if isinstance(weight, QFont.Weight) else QFont.Weight(int(weight)))
        except Exception:
            pass
    if bold:
        font.setBold(True)
    return font


def font_from(widget, base_px, percent=DEFAULT_FONT_SCALE, *, weight=None):
    """ZH: 以控件当前字体家族/风格为底，仅把像素字号换成按原始基准缩放后的值（用于自绘控件）。
    EN: Derive a font from the widget's current family/style and replace only the pixel size with the base-scaled value (for custom-painted widgets)."""
    from PySide6.QtGui import QFont
    font = QFont(widget.font()) if widget is not None and hasattr(widget, "font") else QFont()
    font.setPixelSize(max(1, scaled_px(base_px, percent)))
    if weight is not None:
        try:
            font.setWeight(weight if isinstance(weight, QFont.Weight) else QFont.Weight(int(weight)))
        except Exception:
            pass
    return font


def set_widget_percent(widget, percent):
    """ZH: 记录控件当前比例（供下拉测量等辅助读取）；返回归一化比例。
    EN: Tag a widget with the active percent (for dropdown measurement helpers); returns the normalized percent."""
    pct = normalize_percent(percent)
    try:
        if widget is not None:
            widget.setProperty(PROPERTY_FONT_SCALE, int(pct))
    except Exception:
        pass
    return pct


def widget_percent(widget, default: int = DEFAULT_FONT_SCALE) -> int:
    """ZH: 读取控件记录的缩放比例；未设置/非法回退 default（默认 100%）。
    EN: Read a widget's recorded scale percent; unset/invalid falls back to default (100%)."""
    try:
        raw = widget.property(PROPERTY_FONT_SCALE) if widget is not None else None
    except Exception:
        raw = None
    parsed = parse_percent(raw)
    return parsed if parsed is not None else normalize_percent(default)


def scale_stylesheet(qss: str, percent=DEFAULT_FONT_SCALE) -> str:
    """ZH: 把生成的基准 QSS 中所有 font-size/min-height 的 px 值按原始基准缩放一次；min-height:0 保持不变。
    EN: Scale every font-size/min-height px value in a base QSS once from its original value; min-height:0 stays untouched."""
    text = str(qss or "")
    pct = normalize_percent(percent)
    if pct == DEFAULT_FONT_SCALE:
        return text

    def _font(match):
        prefix, number, unit = match.groups()
        return prefix + str(scaled_px(number, pct)) + unit

    def _height(match):
        prefix, number, unit = match.groups()
        try:
            base = Decimal(str(number))
        except Exception:
            return match.group(0)
        if base <= 0:
            return match.group(0)
        return prefix + str(scaled_px(number, pct)) + unit

    text = _FONT_SIZE_RE.sub(_font, text)
    text = _MIN_HEIGHT_RE.sub(_height, text)
    return text


# ZH: 便于调用方按语义使用的别名；全部指向同一无状态实现。
# EN: Semantic aliases for callers; all point at the same stateless implementation.
read_font_scale = read_percent
write_font_scale = write_percent
save_font_scale = write_percent
apply_stylesheet_scale = scale_stylesheet

__all__ = [
    "FONT_SCALE_PRESETS", "DEFAULT_FONT_SCALE", "MIN_FONT_SCALE", "MAX_FONT_SCALE",
    "SETTINGS_KEY", "PROPERTY_FONT_SCALE", "BASE_FONT_PX",
    "parse_percent", "normalize_percent", "read_percent", "write_percent",
    "read_font_scale", "write_font_scale", "save_font_scale", "step_percent", "can_step",
    "scaled_px", "scaled_size", "scaled_font", "font_from", "scale_stylesheet",
    "set_widget_percent", "widget_percent",
]
