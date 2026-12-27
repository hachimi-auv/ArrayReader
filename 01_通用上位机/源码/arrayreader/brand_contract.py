"""ZH: 标识01 的纯规则：品牌文件清单与按实际背景选择的横标版本（不含 Qt）。
EN: Pure 标识01 rules: brand file list and the wordmark variant chosen from actual background (no Qt here).
"""
from __future__ import annotations

BRAND_SYMBOL = "smillogo.png"
BRAND_WORDMARK_FOR_LIGHT = "smillogo2-b.png"
BRAND_WORDMARK_FOR_DARK = "smillogo2-w.png"
BRAND_APP_ICON = "ArrayReader.ico"
REQUIRED_BRAND_FILES = (BRAND_SYMBOL, BRAND_WORDMARK_FOR_LIGHT, BRAND_WORDMARK_FOR_DARK, BRAND_APP_ICON)


def relative_luminance(color: str) -> float:
    """ZH: WCAG sRGB 相对亮度（输入 #RRGGBB）。 EN: WCAG sRGB relative luminance for #RRGGBB."""
    c = str(color).strip().lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    if len(c) != 6:
        return 1.0
    try:
        vals = [int(c[i:i + 2], 16) / 255.0 for i in (0, 2, 4)]
    except ValueError:
        return 1.0
    lin = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in vals]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def wordmark_for_background(color: str) -> str:
    """ZH: 浅实际背景返回 -b 深蓝字版；深实际背景返回 -w 浅色字版（不看主题名字）。
    EN: Light actual background -> -b dark-blue text; dark actual background -> -w light text (never theme names)."""
    return BRAND_WORDMARK_FOR_LIGHT if relative_luminance(color) >= 0.5 else BRAND_WORDMARK_FOR_DARK


def missing_brand_files(folder) -> list:
    """ZH: 返回缺少或为空的必需标识文件。 EN: Return required brand files that are missing or empty."""
    from pathlib import Path
    p = Path(folder)
    out = []
    for name in REQUIRED_BRAND_FILES:
        f = p / name
        try:
            if (not f.is_file()) or f.stat().st_size <= 0:
                out.append(name)
        except OSError:
            out.append(name)
    return out
