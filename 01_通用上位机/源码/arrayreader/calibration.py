"""Resistance -> pressure calibration curves: CSV/XLSX import, validation,
piecewise-linear and monotone PCHIP interpolation.

Only raw R16 codes are measurements.  A pressure value is a derived result
with a curve version and must be labelled "未标定" outside the calibrated range.
"""
from __future__ import annotations

import csv
import io
import math
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import numpy as np


class CalibrationError(ValueError):
    pass


@dataclass
class Curve:
    sensor_id: str
    version: str
    source: str
    unit_r: str = "ohm"
    unit_p: str = "kPa"
    direction: str = "未标注"
    points: list = field(default_factory=list)   # [(resistance_ohm, pressure_kpa)]
    created: str = ""
    notes: str = ""

    def __post_init__(self):
        if not self.created:
            self.created = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    @property
    def n(self) -> int:
        return len(self.points)

    def resistance_range(self):
        rs = [p[0] for p in self.points]
        return (min(rs), max(rs)) if rs else (0.0, 0.0)

    def pressure_range(self):
        ps = [p[1] for p in self.points]
        return (min(ps), max(ps)) if ps else (0.0, 0.0)

    def summary(self) -> str:
        return (f"{self.sensor_id} / {self.version} · {self.n} 点 · "
                f"{self.unit_p} · {self.direction}")


def _unit_scale(text: str):
    """Infer resistance/pressure scale and canonical unit from header text."""
    low = text.lower().replace(" ", "")
    if "mω" in low or "mohm" in low or "m_ohm" in low or "兆欧" in low:
        return 1_000_000.0, "MΩ"
    if "kω" in low or "kohm" in low or "k_ohm" in low:
        return 1_000.0, "kΩ"
    if "ω" in low or "ohm" in low or "欧" in low:
        return 1.0, "Ω"
    return None, None


def _pressure_scale(text: str):
    low = text.lower().replace(" ", "")
    if "mpa" in low:
        return 1000.0, "kPa"
    if "kpa" in low:
        return 1.0, "kPa"
    if "pa" in low and "kpa" not in low:
        return 0.001, "kPa"
    if "bar" in low:
        return 100.0, "kPa"
    return None, None


def _normalise_direction(v: str) -> str:
    s = str(v or "").strip().lower()
    if s in ("load", "loading", "加载", "升压", "加压"):
        return "加载"
    if s in ("unload", "unloading", "卸载", "卸压", "降压"):
        return "卸载"
    if s in ("", "none", "n/a", "-", "—"):
        return "未标注"
    return str(v).strip()


@dataclass
class CalibrationImport:
    curve: Curve
    header: list
    rows: int
    warnings: list = field(default_factory=list)


def read_table(path) -> list:
    """Return rows as lists (strings or numbers) from CSV/XLSX."""
    path = Path(path)
    suf = path.suffix.lower()
    if suf in (".xlsx", ".xlsm"):
        try:
            import openpyxl
        except ImportError:
            raise CalibrationError("未安装 xlsx 读取组件 (openpyxl)")
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        ws = wb.active
        rows = [[c for c in row] for row in ws.iter_rows(values_only=True)]
        wb.close()
        return rows
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise CalibrationError("无法识别文本编码")
    # detect delimiter from first non-empty line
    first = next((l for l in text.splitlines() if l.strip()), "")
    if "\t" in first:
        delim = "\t"
    elif ";" in first and "," not in first:
        delim = ";"
    else:
        delim = ","
    return [row for row in csv.reader(io.StringIO(text), delimiter=delim)]


def parse_calibration(path, *, resistance_col=None, pressure_col=None,
                     direction=None, sensor_id: str | None = None,
                     version: str | None = None) -> CalibrationImport:
    """Parse CSV/XLSX.  Header must name the units; unknown units are rejected.

    direction: optionally select a loading/unloading subset by name.
    """
    path = Path(path)
    rows = read_table(path)
    if not rows:
        raise CalibrationError("表格为空")
    header = [str(c).strip() if c is not None else "" for c in rows[0]]
    lower = [h.lower() for h in header]
    ri = pressure_col_i = direction_i = None
    if resistance_col is not None:
        ri = resistance_col
    else:
        for i, h in enumerate(header):
            if "电阻" in h or "resistan" in lower[i] or "ohm" in lower[i] or "Ω" in h or "ω" in h:
                if "压力" not in h and "press" not in lower[i]:
                    ri = i
                    break
    if pressure_col is not None:
        pressure_col_i = pressure_col
    else:
        for i, h in enumerate(header):
            if "压力" in h or "压强" in h or "press" in lower[i] or "kpa" in lower[i]:
                if i != ri:
                    pressure_col_i = i
                    break
    for i, h in enumerate(header):
        if "方向" in h or "direc" in lower[i] or "load" in lower[i]:
            direction_i = i
            break
    if ri is None or pressure_col_i is None:
        raise CalibrationError("找不到电阻列和/或压力列；表头需含单位，如 resistance_ohm, pressure_kpa")
    r_head = header[ri]
    p_head = header[pressure_col_i]
    rs, ru = _unit_scale(r_head)
    ps, pu = _pressure_scale(p_head)
    if rs is None:
        raise CalibrationError(f"电阻单位不明确：{r_head!r}（需含 Ω/kΩ/MΩ）")
    if ps is None:
        raise CalibrationError(f"压力单位不明确：{p_head!r}（需含 Pa/kPa/MPa/bar）")
    pts = []
    seen = {}
    dups = 0
    for line_no, row in enumerate(rows[1:], start=2):
        if not row or all(c is None or str(c).strip() == "" for c in row):
            continue
        try:
            rv = float(str(row[ri]).replace("，", "").replace(" ", ""))
            pv = float(str(row[pressure_col_i]).replace("，", "").replace(" ", ""))
        except Exception:
            raise CalibrationError(f"第 {line_no} 行不是数值")
        if not (math.isfinite(rv) and math.isfinite(pv)) or rv <= 0:
            raise CalibrationError(f"第 {line_no} 行电阻/压力非法（电阻必须 > 0）")
        dirtext = "未标注"
        if direction_i is not None:
            dirtext = _normalise_direction(row[direction_i] if direction_i < len(row) else "")
        if direction is not None and dirtext != _normalise_direction(direction):
            continue
        r_ohm = rv * rs
        p_kpa = pv * ps
        key = round(r_ohm, 9)
        if key in seen and abs(seen[key] - p_kpa) > 1e-12:
            raise CalibrationError(f"重复电阻值对应不同压力：第 {line_no} 行 {r_ohm:g} Ω")
        if key in seen:
            dups += 1
            continue
        seen[key] = p_kpa
        pts.append((r_ohm, p_kpa))
    if len(pts) < 2:
        raise CalibrationError("有效数据不足（至少 2 个不同电阻点）")
    # order by conductance G=1/R ascending and verify pressure monotonic
    pts.sort(key=lambda x: 1.0 / x[0])
    gs = [1.0 / p[0] for p in pts]
    ps_ = [p[1] for p in pts]
    for i in range(1, len(ps_)):
        if ps_[i] == ps_[i - 1]:
            raise CalibrationError("压力值重复，无法构成单调曲线")
    inc = all(ps_[i] > ps_[i - 1] for i in range(1, len(ps_)))
    dec = all(ps_[i] < ps_[i - 1] for i in range(1, len(ps_)))
    if not (inc or dec):
        raise CalibrationError("压力随电导不单调，无法插值")
    if direction is None and direction_i is not None:
        ds = {_normalise_direction(r[direction_i]) for r in rows[1:]
              if direction_i < len(r) and len(r) > pressure_col_i and str(r[ri]).strip()}
        if len([d for d in ds if d != "未标注"]) > 1:
            raise CalibrationError("同一文件包含加载和卸载两个方向，请明确选择 direction 后重试")
    curves_direction = _normalise_direction(direction) if direction else "未标注"
    if direction is None and direction_i is not None:
        vals = {_normalise_direction(r[direction_i]) for r in rows[1:]
                if direction_i < len(r) and len(r) > pressure_col_i and str(r[ri]).strip()}
        vals.discard("未标注")
        if len(vals) == 1:
            curves_direction = next(iter(vals))
    curve = Curve(sensor_id=sensor_id or path.stem,
                  version=version or "imported",
                  source=str(path), unit_r=ru, unit_p=pu,
                  direction=curves_direction, points=pts)
    return CalibrationImport(curve, header, len(pts),
                             warnings=(["忽略重复点 %d 个" % dups] if dups else []))


def _pchip_slopes(x, y):
    n = len(x)
    h = np.diff(x)
    if np.any(h <= 0):
        raise CalibrationError("插值节点必须严格递增")
    d = np.diff(y) / h
    m = np.zeros(n)
    if n == 2:
        m[0] = m[1] = d[0]
        return m
    for i in range(1, n - 1):
        if d[i - 1] * d[i] <= 0:
            m[i] = 0.0
        else:
            w1 = 2 * h[i] + h[i - 1]
            w2 = h[i] + 2 * h[i - 1]
            m[i] = (w1 + w2) / (w1 / d[i - 1] + w2 / d[i])
    def end(h0, h1, d0, d1):
        mm = ((2 * h0 + h1) * d0 - h0 * d1) / (h0 + h1)
        if mm * d0 <= 0:
            return 0.0
        if (d0 * d1 <= 0) and (abs(mm) > 3 * abs(d0)):
            return 3 * d0
        return mm
    m[0] = end(h[0], h[1], d[0], d[1])
    m[-1] = end(h[-1], h[-2], d[-1], d[-2])
    return m


def pchip_value(xs, ys, q):
    """Scalar monotone cubic Hermite interpolation."""
    xs = np.asarray(xs, dtype=float)
    ys = np.asarray(ys, dtype=float)
    if q < xs[0] or q > xs[-1]:
        return None
    i = int(np.searchsorted(xs, q, side="right") - 1)
    i = max(0, min(i, len(xs) - 2))
    h = xs[i + 1] - xs[i]
    t = (q - xs[i]) / h
    m = _pchip_slopes(xs, ys)
    h00 = 2 * t**3 - 3 * t**2 + 1
    h10 = t**3 - 2 * t**2 + t
    h01 = -2 * t**3 + 3 * t**2
    h11 = t**3 - t**2
    return float(h00 * ys[i] + h10 * h * m[i] + h01 * ys[i + 1] + h11 * h * m[i + 1])


def linear_value(xs, ys, q):
    if q < xs[0] or q > xs[-1]:
        return None
    return float(np.interp(q, xs, ys))


def pressure_for_resistance(curve: Curve, r_ohm: float, method: str = "pchip"):
    """Return (kPa|None, reason).  Uses G=1/R versus P for monotone interpolation."""
    if r_ohm is None or not isinstance(r_ohm, (float, int)) or not math.isfinite(r_ohm) or r_ohm <= 0:
        return None, "电阻无效"
    g = 1.0 / r_ohm
    pts = sorted(curve.points, key=lambda p: 1.0 / p[0])
    xs = np.array([1.0 / p[0] for p in pts], dtype=float)
    ys = np.array([p[1] for p in pts], dtype=float)
    if g < xs[0] * (1 - 1e-12) or g > xs[-1] * (1 + 1e-12):
        return None, "未标定（超出曲线覆盖范围）"
    if method == "linear":
        v = linear_value(xs, ys, g)
    else:
        v = pchip_value(xs, ys, g)
    if v is None:
        return None, "未标定"
    return float(v), ""


def save_curve_csv(curve: Curve, path):
    path = Path(path)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["resistance_ohm", "pressure_kpa", "direction", "sensor_id", "curve_version"])
        for r, p in curve.points:
            w.writerow([f"{r:.6f}", f"{p:.6f}", curve.direction, curve.sensor_id, curve.version])
    return path


def curve_to_dict(curve: Curve) -> dict:
    return {"sensor_id": curve.sensor_id, "version": curve.version, "source": curve.source,
            "unit_r": curve.unit_r, "unit_p": curve.unit_p, "direction": curve.direction,
            "created": curve.created, "notes": curve.notes,
            "points": [[float(r), float(p)] for r, p in curve.points]}


def curve_from_dict(d: dict) -> Curve:
    return Curve(d["sensor_id"], d["version"], d.get("source", ""), d.get("unit_r", "ohm"),
                 d.get("unit_p", "kPa"), d.get("direction", "未标注"),
                 [(float(a), float(b)) for a, b in d.get("points", [])],
                 d.get("created", ""), d.get("notes", ""))
