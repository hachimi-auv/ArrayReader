"""ZH: 从现有 SMIL 图形生成 ArrayReader 安装向导位图（多 DPI）。不烘焙文字、版本、路径或按钮。

EN: Generate ArrayReader installer wizard bitmaps (multi-DPI) from the existing SMIL artwork. No baked text, version, paths or buttons.
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
INSTALLER = HERE.parent
SRC = INSTALLER.parent
OUT = INSTALLER / "brand"
LOGO = SRC / "assets" / "brand" / "smillogo.png"
SS = 4

# ZH: 尺寸与 Inno Setup 6.7.3 帮助中按 DPI 的向导图区域对应；同时保留 164:314 / 正方形比例。
# EN: Sizes follow the per-DPI wizard image areas in the local Inno Setup 6.7.3 help, keeping 164:314 / square proportions.
SIDE_SIZES = [(100, 202, 386), (125, 269, 515), (150, 336, 643), (175, 403, 772), (200, 430, 824),
              (225, 498, 953), (250, 534, 1022)]
SMALL_SIZES = [(100, 58), (125, 77), (150, 97), (175, 116), (200, 124), (225, 143), (250, 159)]


def sha256_file(path: Path) -> str:
    "ZH: 返回文件 SHA-256。 EN: Return the file SHA-256."
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_logo() -> Image.Image:
    "ZH: 读取现有 SMIL 图形并按透明边界裁剪，保持纵横比。 EN: Load the existing SMIL artwork, trim transparent bounds and keep its aspect ratio."
    im = Image.open(LOGO).convert("RGBA")
    box = im.getchannel("A").getbbox()
    return im.crop(box) if box else im


def blend(a, b, t: float):
    "ZH: 线性混合两个 RGB 颜色。 EN: Linearly blend two RGB colours."
    t = max(0.0, min(1.0, float(t)))
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))


def paste_logo(canvas: Image.Image, logo: Image.Image, box) -> None:
    "ZH: 把 SMIL 图形按框等比缩放并透明叠加到白色画布。 EN: Scale the SMIL artwork proportionally into a box and alpha-composite it on the white canvas."
    x0, y0, x1, y1 = box
    bw, bh = int(x1 - x0), int(y1 - y0)
    lw, lh = logo.size
    scale = min(bw / lw, bh / lh)
    nw, nh = max(1, int(round(lw * scale))), max(1, int(round(lh * scale)))
    small = logo.resize((nw, nh), Image.LANCZOS)
    px = int(round(x0 + (bw - nw) / 2))
    py = int(round(y0 + (bh - nh) / 2))
    canvas.alpha_composite(small, (px, py))


def render_side(w: int, h: int, logo: Image.Image) -> Image.Image:
    "ZH: 生成侧图：上方 SMIL 图形，下方低对比阵列矩阵与少量亮点，纯白背景适配 modern 向导。 EN: Render the side image: SMIL artwork above, a low-contrast sensor-array matrix with a few highlights below, white background matching the modern wizard."
    W, H = w * SS, h * SS
    im = Image.new("RGBA", (W, H), (255, 255, 255, 255))
    d = ImageDraw.Draw(im, "RGBA")
    # ZH: SMIL 主体位于安全区内（左右 >= 14%），下方一条细蓝青强调线。
    # EN: SMIL sits inside the safe zone (at least 14% side margins) with a thin blue-cyan accent line below.
    paste_logo(im, logo, (W * 0.21, H * 0.100, W * 0.79, H * 0.505))
    line_y = int(H * 0.540)
    line_w = int(W * 0.34)
    lx0 = (W - line_w) // 2
    k = 16 * SS
    for i in range(k):
        t = i / max(1, k - 1)
        d.rectangle([lx0 + line_w * i // k, line_y, lx0 + line_w * (i + 1) // k + 1, line_y + max(1, SS)],
                    fill=blend((18, 117, 196), (43, 190, 216), t) + (255,))
    # ZH: 7×11 圆角方格表示传感器阵列；中央一簇逐级变亮，其余保持低对比。
    # EN: A 7×11 rounded-square grid represents the sensor array; a central cluster brightens gradually while the rest stays low contrast.
    left, right = W * 0.125, W * 0.875
    top, bottom = H * 0.585, H * 0.905
    cols, rows = 7, 11
    cw, ch = (right - left) / cols, (bottom - top) / rows
    cell = min(cw, ch) * 0.58
    radius = max(1, int(round(cell * 0.24)))
    blue, cyan, pale = (22, 122, 190), (42, 194, 216), (34, 134, 172)
    for j in range(rows):
        for i in range(cols):
            # ZH: 两个高斯峰模拟局部高响应，形成克制的亮区；边缘单元保留淡淡底纹。
            # EN: Two Gaussian peaks suggest a localised response while edge cells keep a faint baseline pattern.
            g1 = math.exp(-(((i - 3.0) ** 2) / (2 * 1.35 ** 2) + ((j - 5.4) ** 2) / (2 * 2.35 ** 2)))
            g2 = 0.48 * math.exp(-(((i - 4.8) ** 2) / (2 * 1.0 ** 2) + ((j - 7.6) ** 2) / (2 * 1.55 ** 2)))
            t = min(1.0, g1 + g2)
            alpha = int(24 + 200 * t)
            rgb = blend(blend(pale, blue, 0.25 + 0.35 * t), cyan, 0.45 * t)
            cx = left + cw * (i + 0.5)
            cy = top + ch * (j + 0.5)
            box = [cx - cell / 2, cy - cell / 2, cx + cell / 2, cy + cell / 2]
            d.rounded_rectangle(box, radius=radius, fill=rgb + (alpha,))
    # ZH: 两个小亮点贴近矩阵边缘，保持蓝青品牌点缀。
    # EN: Two small highlights near the matrix edge keep the blue-cyan brand accent.
    for fx, fy, rr in ((0.20, 0.548, 0.014), (0.80, 0.548, 0.014)):
        r = max(1.0, min(W, H) * rr)
        d.ellipse([W * fx - r, H * fy - r, W * fx + r, H * fy + r], fill=(42, 174, 214, 180))
    return im.resize((w, h), Image.LANCZOS).convert("RGB")


def render_small(side: int, logo: Image.Image) -> Image.Image:
    "ZH: 生成方形页头小图：白底、低对比点阵与居中的 SMIL 图形，无文字。 EN: Render the square header image: white background, low-contrast dot grid and centred SMIL artwork, no text."
    S = side * SS
    im = Image.new("RGBA", (S, S), (255, 255, 255, 255))
    d = ImageDraw.Draw(im, "RGBA")
    # ZH: 背景为 5×5 淡蓝点阵，中心留白由 SMIL 图形覆盖。
    # EN: The background is a 5×5 faint blue dot grid; the centre stays light beneath the SMIL artwork.
    n = 5
    cell = S / (n + 1.4)
    r = cell * 0.10
    for j in range(n):
        for i in range(n):
            cx = cell * (i + 1.2)
            cy = cell * (j + 1.2)
            t = min(1.0, abs(i - 2) + abs(j - 2))
            alpha = 46 if (i + j) % 3 else 70
            fill = (84 + int(20 * t), 152, 196, alpha)
            d.rounded_rectangle([cx - r, cy - r, cx + r, cy + r], radius=max(1, int(r * 0.5)), fill=fill)
    paste_logo(im, logo, (S * 0.235, S * 0.105, S * 0.765, S * 0.815))
    # ZH: 底部中央一条短蓝青细线作为统一强调。
    # EN: A short blue-cyan rule at bottom centre provides the shared accent.
    ly = int(S * 0.865); lw = int(S * 0.42); lh = max(1, int(round(S * 0.028)))
    x0 = (S - lw) // 2
    k = 10
    for i in range(k):
        t = i / max(1, k - 1)
        d.rectangle([x0 + lw * i // k, ly, x0 + lw * (i + 1) // k + 1, ly + lh], fill=blend((18, 117, 196), (43, 190, 216), t) + (255,))
    return im.resize((side, side), Image.LANCZOS).convert("RGB")


def main():
    "ZH: 生成全部尺寸、写入资源清单并校验尺寸与可读性。 EN: Generate every size, write the resource manifest and validate dimensions/readability."
    OUT.mkdir(parents=True, exist_ok=True)
    logo = load_logo()
    assets = []
    for pct, w, h in SIDE_SIZES:
        name = "wizard_side_%d.png" % pct
        path = OUT / name
        render_side(w, h, logo).save(path, "PNG", optimize=True)
        assets.append({"file": name, "role": "wizard_side", "dpi_percent": pct, "width": w, "height": h, "sha256": sha256_file(path)})
    for pct, side in SMALL_SIZES:
        name = "wizard_small_%d.png" % pct
        path = OUT / name
        render_small(side, logo).save(path, "PNG", optimize=True)
        assets.append({"file": name, "role": "wizard_small", "dpi_percent": pct, "width": side, "height": side, "sha256": sha256_file(path)})
    for a in assets:
        with Image.open(OUT / a["file"]) as check:
            check.verify()
        with Image.open(OUT / a["file"]) as check:
            assert check.format == "PNG" and check.size == (a["width"], a["height"]), (a["file"], check.format, check.size)
    manifest = {
        "schema": 1,
        "generator": "installer/tools/make_wizard_art.py",
        "generator_command": "python -B installer/tools/make_wizard_art.py",
        "source_assets": [{"path": "assets/brand/smillogo.png", "sha256": sha256_file(LOGO), "role": "existing SMIL symbol"}],
        "source_note": "由现有 SMIL 图形生成；脚本不绘制任何文字、版本号、安装路径或按钮；背景纯白，使用蓝青品牌色。",
        "source_note_en": "Generated from the existing SMIL artwork; the script draws no text, version, install path or buttons on a white background with blue-cyan brand accents.",
        "usage": {"wizard_side": "WizardImageFile (Welcome/Finished side image)", "wizard_small": "WizardSmallImageFile (header image on wizard pages)"},
        "assets": assets,
    }
    (OUT / "resources.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "generated": len(assets), "side_sizes": [(a["width"], a["height"]) for a in assets if a["role"] == "wizard_side"],
                      "small_sizes": [a["width"] for a in assets if a["role"] == "wizard_small"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
