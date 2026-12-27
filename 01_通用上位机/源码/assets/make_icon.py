"""ZH: 从本地素材生成固定的多尺寸 ArrayReader 应用图标。
EN: Build the fixed multi-size ArrayReader application icon from the local source assets.

ZH: 16/32 用 smillogo.png 的无字图形（避免小尺寸文字粘连）；48+ 用选定的 arrsim.ico
    源帧（源文件复制为 smillogo-wordmark-base.ico）。不改源文件，不依赖旧工程路径。
EN: 16/32 use the no-text symbol from smillogo.png (no small-text clutter); 48+ use the selected
    arrsim.ico source frames (copied as smillogo-wordmark-base.ico). Sources stay unchanged and no
    legacy project path is referenced. Run: python -B assets/make_icon.py
"""
from __future__ import annotations
from pathlib import Path
from PIL import Image

HERE = Path(__file__).resolve().parent
BRAND = HERE / "brand"
SYMBOL = BRAND / "smillogo.png"
BASE = BRAND / "smillogo-wordmark-base.ico"
OUT = BRAND / "ArrayReader.ico"
SMALL = (16, 32)
LARGE = (48, 64, 128, 256)


def make_small_layer(symbol: Image.Image, size: int) -> Image.Image:
    # ZH: 仅用可见像素的 bbox，按比例居中放入方形透明画布；颜色与 alpha 保持原样。
    # EN: Crop only the visible alpha bbox, center it proportionally in a transparent square; keep colours/alpha.
    bbox = symbol.getchannel("A").getbbox()
    if not bbox:
        raise ValueError("empty SMIL symbol")
    cropped = symbol.crop(bbox)
    side = max(cropped.size)
    square = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    square.alpha_composite(cropped, ((side - cropped.width) // 2, (side - cropped.height) // 2))
    return square.resize((size, size), Image.Resampling.LANCZOS)


def build():
    sym = Image.open(SYMBOL).convert("RGBA")
    base = Image.open(BASE)
    frames = {s: make_small_layer(sym, s) for s in SMALL}
    for s in LARGE:
        frames[s] = base.ico.getimage((s, s)).convert("RGBA")
    # ZH: ICO 由 256 帧基图像保存；sizes 指定写入的六个帧。 EN: Save from the 256 frame with the six required ICO sizes.
    frames[256].save(OUT, format="ICO", sizes=[(s, s) for s in sorted(frames)],
                     append_images=[frames[s] for s in sorted(frames) if s != 256])
    print("icon", OUT, OUT.stat().st_size)


if __name__ == "__main__":
    build()
