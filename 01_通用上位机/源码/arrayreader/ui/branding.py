"""ZH: SMIL 标识素材的读取、按逻辑尺寸与 DPR 的平滑缩放、资源/尺寸/主题/DPR 缓存和失败诊断。
EN: SMIL brand artwork loading, smooth logical-size/DPR scaling, asset/size/theme/DPR caching and failure diagnostics.

This module never touches the network or the legacy project path; it reads only resources.brand_dir().
"""
from __future__ import annotations
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QImage, QPixmap
from .. import resources
from ..brand_contract import BRAND_APP_ICON


class BrandImageCache:
    """ZH: 每次窗口一个缓存；首次读 QImage，缩放结果按 (资源,宽,高,主题,DPR) 复用。
    EN: One cache per window; decode QImage once and reuse scaled QPixmap by (asset,width,height,theme,DPR).
    """
    def __init__(self, base_dir=None):
        self._base_dir = Path(base_dir) if base_dir is not None else None
        self._images = {}
        self.failures = []
        self._failure_seen = set()
        self._scaled = {}
        self.load_count = 0
        self.scale_count = 0

    @property
    def base_dir(self):
        # ZH: 每次查找都经 resources，便于源码/冻结目录及测试替身统一。 EN: Resolve through resources each time so source/frozen/test locations share one path.
        return self._base_dir if self._base_dir is not None else resources.brand_dir()

    def _note(self, text: str):
        if text not in self._failure_seen:
            self._failure_seen.add(text)
            self.failures.append(text)

    def _image(self, name: str):
        if name in self._images:
            return self._images[name]
        self.load_count += 1
        path = self.base_dir / name
        try:
            if not path.is_file():
                self._note(name + " (missing)")
                self._images[name] = None
                return None
            img = QImage(str(path))
            if img.isNull():
                self._note(name + " (unreadable)")
                self._images[name] = None
                return None
            self._images[name] = img
            return img
        except Exception as exc:
            self._note(name + " (" + type(exc).__name__ + ")")
            self._images[name] = None
            return None

    def pixmap(self, name: str, width=None, height=None, dpr=1.0, theme_key=""):
        """ZH: 等比平滑缩放到逻辑 width/height，返回设置 DPR 的 QPixmap；缺失/损坏返回 None。
        EN: Smooth aspect-preserving scale to logical width/height, returning a DPR-aware QPixmap; None if missing/corrupt."""
        img = self._image(name)
        if img is None:
            return None
        try:
            dpr = float(dpr) if dpr and float(dpr) > 0 else 1.0
        except Exception:
            dpr = 1.0
        if width is None and height is None:
            width, height = img.width(), img.height()
        elif width is None:
            width = max(1, round(int(height) * img.width() / max(1, img.height())))
        elif height is None:
            height = max(1, round(int(width) * img.height() / max(1, img.width())))
        width, height = max(1, int(width)), max(1, int(height))
        key = (name, width, height, str(theme_key), round(dpr, 3))
        if key in self._scaled:
            return self._scaled[key]
        self.scale_count += 1
        try:
            scaled = img.scaled(max(1, round(width * dpr)), max(1, round(height * dpr)),
                                Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            pix = QPixmap.fromImage(scaled)
            if pix.isNull():
                raise ValueError("null pixmap")
            pix.setDevicePixelRatio(dpr)
            self._scaled[key] = pix
            return pix
        except Exception as exc:
            self._note(name + " (scale " + type(exc).__name__ + ")")
            self._scaled[key] = None
            return None


def application_icon() -> QIcon:
    """ZH: 固定多尺寸应用图标（同一个文件用于浅/深主题）。 EN: Fixed multi-size app icon (same file for light/dark themes)."""
    path = resources.brand_file(BRAND_APP_ICON)
    try:
        return QIcon(str(path)) if path.is_file() else QIcon()
    except Exception:
        return QIcon()


def set_application_icon(app) -> bool:
    """ZH: 首个窗口创建前设置 QApplication 图标，成功返回 True。 EN: Set QApplication icon before the first window; True on success."""
    ic = application_icon()
    try:
        if ic.isNull():
            return False
        app.setWindowIcon(ic)
        return True
    except Exception:
        return False
