"""ZH: 电阻 → 压力标定曲线：CSV/XLSX 导入、校验、分段线性与单调 PCHIP 插值。
只有原始 R16 码是测量值。压力值是带曲线版本的派生结果；超出标定范围必须标注“未标定”。

EN: Resistance -> pressure calibration curves: CSV/XLSX import, validation,
piecewise-linear and monotone PCHIP interpolation.
Only raw R16 codes are measurements.  A pressure value is a derived result
with a curve version and must be labelled "未标定" outside the calibrated range.
"""
from __future__ import annotations
from .i18n import tr as _tr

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


class UnitError(CalibrationError):
    """ZH: 单位识别失败。歧义（如全小写 mω/mpa）与不支持的单位都被拒绝。
    EN: Unit detection failure. Ambiguous (e.g. all-lowercase mω/mpa) and unsupported units are rejected.
    """

    def __init__(self, message, *, kind="", ambiguous=False, header=""):
        super().__init__(message)
        self.kind = kind
        self.ambiguous = bool(ambiguous)
        self.header = header


@dataclass(frozen=True)
class UnitDetection:
    """ZH: 单位识别结果：scale 是换算到 Ω（电阻）或 kPa（压力）的倍率；unit 为存储/显示单位
    （电阻保留 Ω/kΩ/MΩ/mΩ，压力统一 kPa）；label 为原始输入单位（如 MPa/mPa/bar），用于和存储单位分开记录。
    problem 为 None 表示可用，ambiguous 表示大小写折叠后无法区分 M/m，unsupported 表示不支持。
    EN: Unit detection result: scale converts to Ω (resistance) or kPa (pressure); unit is the
    storage/display unit (resistance keeps Ω/kΩ/MΩ/mΩ, pressure is always kPa); label is the original
    input unit (e.g. MPa/mPa/bar), kept separate from storage units.
    problem is None when usable, ambiguous when M/m cannot be distinguished, unsupported otherwise.
    """

    kind: str
    raw: str
    scale: float | None = None
    unit: str | None = None
    label: str = ""
    problem: str | None = None


@dataclass
class Curve:
    sensor_id: str
    version: str
    source: str
    unit_r: str = "ohm"
    unit_p: str = "kPa"
    # ZH: 用纯 str，避免 i18n 的 _Translated 包装进入快照/录制清单后无法 deepcopy。
    # EN: Plain str so i18n's _Translated wrapper never enters snapshots/record manifests and breaks deepcopy.
    direction: str = field(default_factory=lambda: str(_tr("msg.86f9195e25e4")))
    points: list = field(default_factory=list)   # [(resistance_ohm, pressure_kpa)] | ZH: [（电阻_欧姆，压力_kpa）]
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
        return (_tr("msg.34af40e709eb", _0=self.sensor_id, _1=self.version, _2=self.n, _3=self.unit_p, _4=self.direction))


# ZH: 单位识别规则：M=兆、m=毫、k=千；前缀大小写必须明确。
# - MΩ / MOhm / 兆欧 -> 1e6 Ω；mΩ / mOhm / 毫欧 -> 1e-3 Ω（前缀 m 与 Ω/Ohm 的大小写可区分）
# - 全小写 mω / mohm / mpa / mbar 无法区分 M 与 m，按歧义拒绝（UnitError.ambiguous=True）
# - 不支持的前缀（G/T/µ/u/n/p 等）或未知单位明确拒绝，不静默按 Ω/Pa 处理
# - 压力原始输入单位记录到 label（MPa/kPa/Pa/bar/...），存储统一 kPa；电阻单位保留 Ω/kΩ/MΩ/mΩ
# EN: Unit rules: M=mega, m=milli, k=kilo; prefix case must be explicit.
# - MΩ / MOhm / 兆欧 -> 1e6 Ω; mΩ / mOhm / 毫欧 -> 1e-3 Ω (m prefix distinguishable from Ω/Ohm case)
# - All-lowercase mω / mohm / mpa / mbar cannot distinguish mega from milli and are rejected as ambiguous
# - Unsupported prefixes (G/T/µ/u/n/p ...) or unknown units are rejected, never silently treated as Ω/Pa
# - Original pressure input unit is kept in label (MPa/kPa/Pa/bar/...), storage is always kPa; resistance keeps Ω/kΩ/MΩ/mΩ
_R_UNIT_SYMBOL_RE = re.compile(r"(?<![A-Za-zµμ])(?P<pre>[A-Za-zµμ]{0,2})[\s_\-]*(?P<unit>Ω|ω|[Oo][Hh][Mm][Ss]?)")
_P_UNIT_SYMBOL_RE = re.compile(r"(?<![A-Za-zµμ])(?P<pre>[A-Za-zµμ]{0,2})[\s_\-]*(?P<unit>[Pp][Aa]|[Bb][Aa][Rr])")
_CN_R_PREFIXES = (
    ("千兆欧", None, None), ("兆欧", 1_000_000.0, "MΩ"), ("千欧", 1_000.0, "kΩ"), ("毫欧", 0.001, "mΩ"),
    ("吉欧", None, None), ("太欧", None, None), ("纳欧", None, None), ("微欧", None, None),
    ("皮欧", None, None), ("百欧", None, None), ("十欧", None, None),
)
_CN_P_PREFIXES = (
    ("千兆帕", None, None), ("兆帕", 1000.0, "kPa"), ("千帕", 1.0, "kPa"), ("百帕", 0.1, "kPa"),
    ("毫帕", 0.000001, "kPa"), ("吉帕", None, None), ("太帕", None, None), ("微帕", None, None),
    ("纳帕", None, None), ("皮帕", None, None),
    ("兆巴", 100000000.0, "kPa"), ("千巴", 100000.0, "kPa"), ("百巴", 10000.0, "kPa"),
    ("十巴", 1000.0, "kPa"), ("毫巴", 0.1, "kPa"), ("厘巴", 0.01, "kPa"),
    ("吉巴", None, None), ("太巴", None, None), ("微巴", None, None), ("纳巴", None, None), ("皮巴", None, None),
)
_CN_P_LABELS = {
    "千兆帕": "GPa", "兆帕": "MPa", "千帕": "kPa", "百帕": "hPa", "毫帕": "mPa", "帕": "Pa",
    "吉帕": "GPa", "太帕": "TPa", "微帕": "µPa", "纳帕": "nPa", "皮帕": "pPa",
    "兆巴": "Mbar", "千巴": "kbar", "百巴": "hbar", "十巴": "10bar", "毫巴": "mbar", "厘巴": "cbar", "巴": "bar",
    "吉巴": "Gbar", "太巴": "Tbar", "微巴": "µbar", "纳巴": "nbar", "皮巴": "pbar",
}
_EN_R_SPELLED_RE = re.compile(
    r"(?<![a-z])(megaohm|megohm|kiloohm|kilohm|milliohm|gigaohm|teraohm|microohm|nanoohm|picoohm)")
_EN_P_SPELLED_RE = re.compile(
    r"(?<![a-z])(megapascal|kilopascal|hectopascal|millipascal|decipascal|gigapascal|terapascal|"
    r"micropascal|nanopascal|picopascal|megabar|kilobar|hectobar|millibar|gigabar|bar|pascal)")
_R_SPELLED = {
    "megaohm": (1_000_000.0, "MΩ"), "megohm": (1_000_000.0, "MΩ"),
    "kiloohm": (1_000.0, "kΩ"), "kilohm": (1_000.0, "kΩ"),
    "milliohm": (0.001, "mΩ"),
    "gigaohm": (None, None), "teraohm": (None, None), "microohm": (None, None),
    "nanoohm": (None, None), "picoohm": (None, None),
}
_P_SPELLED = {
    "megapascal": (1000.0, "kPa"), "kilopascal": (1.0, "kPa"), "hectopascal": (0.1, "kPa"),
    "millipascal": (0.000001, "kPa"), "decipascal": (0.01, "kPa"), "pascal": (0.001, "kPa"),
    "gigapascal": (None, None), "terapascal": (None, None), "micropascal": (None, None),
    "nanopascal": (None, None), "picopascal": (None, None),
    "megabar": (100000000.0, "kPa"), "kilobar": (100000.0, "kPa"), "hectobar": (10000.0, "kPa"),
    "millibar": (0.1, "kPa"), "gigabar": (None, None), "bar": (100.0, "kPa"),
}
_P_SPELLED_LABELS = {
    "megapascal": "MPa", "kilopascal": "kPa", "hectopascal": "hPa", "millipascal": "mPa",
    "decipascal": "dPa", "pascal": "Pa", "gigapascal": "GPa", "terapascal": "TPa",
    "micropascal": "µPa", "nanopascal": "nPa", "picopascal": "pPa",
    "megabar": "Mbar", "kilobar": "kbar", "hectobar": "hbar", "millibar": "mbar",
    "gigabar": "Gbar", "bar": "bar",
}


def _unit_text(value) -> str:
    return "" if value is None else str(value).replace("\u2126", "Ω")


def _collect_candidates(raw: str, kind: str):
    """ZH: 收集所有可识别的单位写法（保留原始大小写），用于多单位/歧义判断。
    每项为 (scale|None, 存储单位|None, 原始输入单位标签|None, token, ambiguous)。
    EN: Collect every recognised unit spelling (preserving original case) for multi-unit/ambiguity checks.
    Each item is (scale|None, storage unit|None, input-unit label|None, token, ambiguous).
    """
    out = []
    compact = re.sub(r"[\s_\-]+", "", raw)
    low = compact.lower()
    if kind == "resistance":
        # ZH: 中文单位先匹配更长前缀；被前缀消耗的字符不再按裸“欧”计。
        rest = compact
        for token, scale, unit in _CN_R_PREFIXES:
            if token in rest:
                out.append((scale, unit, unit, token, False))
                rest = rest.replace(token, "")
        if "欧" in rest:
            out.append((1.0, "Ω", "Ω", "欧", False))
            rest = rest.replace("欧", "")
        if "欧" in rest:
            out.append((None, None, None, "欧", False))
        for m in _EN_R_SPELLED_RE.finditer(low):
            scale, unit = _R_SPELLED[m.group(1)]
            out.append((scale, unit, unit, m.group(1), False))
        for m in _R_UNIT_SYMBOL_RE.finditer(raw):
            pre, unit_text = m.group("pre"), m.group("unit")
            token = (pre + unit_text)
            if pre == "":
                out.append((1.0, "Ω", "Ω", token, False))
            elif pre in ("k", "K"):
                out.append((1000.0, "kΩ", "kΩ", token, False))
            elif pre == "M":
                out.append((1_000_000.0, "MΩ", "MΩ", token, False))
            elif pre == "m":
                # ZH: 全小写 mω/mohm 无法区分 MΩ 与 mΩ → 歧义；mΩ/mOhm 才表示毫欧。
                # EN: All-lowercase mω/mohm cannot distinguish MΩ from mΩ → ambiguous; only mΩ/mOhm means milli.
                if any(ch.isupper() for ch in unit_text):
                    out.append((0.001, "mΩ", "mΩ", token, False))
                else:
                    out.append((None, None, None, token, True))
            else:
                out.append((None, None, None, token, False))
    else:
        rest = compact
        for token, scale, unit in _CN_P_PREFIXES:
            if token in rest:
                out.append((scale, unit, _CN_P_LABELS.get(token, token) if scale is not None else None, token, False))
                rest = rest.replace(token, "")
        if "帕" in rest:
            out.append((0.001, "kPa", "Pa", "帕", False))
            rest = rest.replace("帕", "")
        if "巴" in rest:
            out.append((100.0, "kPa", "bar", "巴", False))
            rest = rest.replace("巴", "")
        for m in _EN_P_SPELLED_RE.finditer(low):
            scale, unit = _P_SPELLED[m.group(1)]
            label = _P_SPELLED_LABELS.get(m.group(1)) if scale is not None else None
            out.append((scale, unit, label, m.group(1), False))
        for m in _P_UNIT_SYMBOL_RE.finditer(raw):
            pre, unit_text = m.group("pre"), m.group("unit")
            token = (pre + unit_text)
            is_pa = unit_text.lower() == "pa"
            base = 0.001 if is_pa else 100.0
            base_label = "Pa" if is_pa else "bar"
            if pre == "":
                out.append((base, "kPa", base_label, token, False))
            elif pre in ("k", "K"):
                out.append((1000.0 * base, "kPa", "k" + base_label, token, False))
            elif pre in ("h", "H"):
                out.append((100.0 * base, "kPa", "h" + base_label, token, False))
            elif pre == "M":
                out.append((1_000_000.0 * base, "kPa", "M" + base_label, token, False))
            elif pre == "m":
                # EN: all-lowercase mpa/mbar cannot distinguish MPa/Mbar from mPa/mbar → ambiguous.
                if any(ch.isupper() for ch in unit_text):
                    out.append((0.001 * base, "kPa", "m" + base_label, token, False))
                else:
                    out.append((None, None, None, token, True))
            else:
                out.append((None, None, None, token, False))
    return out


def detect_unit(text, kind: str = "resistance") -> UnitDetection:
    """ZH: 识别电阻/压力单位，区分可用、歧义（全小写 m 前缀）与不支持。
    EN: Detect a resistance/pressure unit, distinguishing usable, ambiguous (all-lowercase m prefix) and unsupported.
    """
    raw = _unit_text(text)
    kind = "pressure" if kind == "pressure" else "resistance"
    cands = _collect_candidates(raw, kind)
    if not cands:
        return UnitDetection(kind, raw, problem="unsupported")
    if any(c[4] for c in cands):
        return UnitDetection(kind, raw, problem="ambiguous")
    valid = [c for c in cands if c[0] is not None]
    invalid = [c for c in cands if c[0] is None]
    if invalid:
        # ZH: 混入不支持前缀时同样拒绝；多写法时按歧义处理更安全。
        problem = "ambiguous" if len(cands) > 1 else "unsupported"
        return UnitDetection(kind, raw, problem=problem)
    scales = {round(c[0], 12) for c in valid}
    if len(scales) > 1:
        return UnitDetection(kind, raw, problem="ambiguous")
    scale, unit, label = valid[0][0], valid[0][1], valid[0][2]
    return UnitDetection(kind, raw, scale=scale, unit=unit, label=label)


def _unit_scale(text: str):
    "ZH: 从标题文本推断电阻刻度与显示单位（Ω/kΩ/MΩ/mΩ）；歧义或不支持返回 (None, None)。\n\nEN: Infer resistance scale/unit from header text; ambiguous or unsupported returns (None, None)."
    det = detect_unit(text, "resistance")
    if det.problem:
        return None, None
    return det.scale, det.unit


def _pressure_scale(text: str):
    "ZH: 从标题文本推断压力刻度（统一存储为 kPa）；歧义或不支持返回 (None, None)。\n\nEN: Infer pressure scale (stored as kPa); ambiguous or unsupported returns (None, None)."
    det = detect_unit(text, "pressure")
    if det.problem:
        return None, None
    return det.scale, det.unit


def _resolve_unit(header: str, kind: str, override=None):
    """ZH: 返回 (到 Ω/kPa 的倍率, 存储单位, 原始输入单位标签)；override 为用户明确确认的单位文本。
    EN: Return (scale to Ω/kPa, storage unit, original input unit label); override is an explicitly confirmed unit text.
    """
    text = override if override not in (None, "") else header
    det = detect_unit(text, kind)
    if det.problem == "ambiguous":
        key = "sensor.lib.unit_ambiguous_r" if kind == "resistance" else "sensor.lib.unit_ambiguous_p"
        raise UnitError(_tr(key, _0=str(text)), kind=kind, ambiguous=True, header=str(header))
    if det.problem:
        key = "msg.f097c7a8a71b" if kind == "resistance" else "msg.49ed68a3cd08"
        raise UnitError(_tr(key, _0=str(text)), kind=kind, ambiguous=False, header=str(header))
    return det.scale, det.unit, det.label

def _normalise_direction(v: str) -> str:
    s = str(v or "").strip().lower()
    if s in ("load", "loading", "加载", "升压", "加压"):
        return str(_tr("msg.3363f3729bf0"))
    if s in ("unload", "unloading", "卸载", "卸压", "降压"):
        return str(_tr("msg.200cf1550d76"))
    if s in ("", "none", "n/a", "na", "-", "—", "unspecified", "unknown", "未标注", "未指定", "无"):
        return str(_tr("msg.86f9195e25e4"))
    return str(v).strip()


def _is_unspecified_direction(value) -> bool:
    "ZH: 与界面语言无关地识别“未标注”方向。 EN: Recognise the unspecified direction independent of the UI language."
    text = str(value or "").strip()
    return (text in ("", "none", "n/a", "na", "-", "—", "unspecified", "unknown", "未标注", "未指定", "无")
            or text == str(_tr("msg.86f9195e25e4")))


@dataclass
class CalibrationImport:
    curve: Curve
    header: list
    rows: int
    warnings: list = field(default_factory=list)
    # ZH: 原始输入单位/表头与存储单位（Ω/kPa）分开保存；压力原始单位不会被 kPa 覆盖。
    # EN: Original input units/headers are kept apart from storage units (Ω/kPa); pressure input unit is not overwritten by kPa.
    resistance_header: str = ""
    pressure_header: str = ""
    input_unit_r: str = ""
    input_unit_p: str = ""
    resistance_scale: float = 1.0
    pressure_scale: float = 1.0


def read_table(path) -> list:
    "ZH: 从 CSV/XLSX 以列表（字符串或数字）形式返回行。\n\nEN: Return rows as lists (strings or numbers) from CSV/XLSX."
    path = Path(path)
    suf = path.suffix.lower()
    if suf in (".xlsx", ".xlsm"):
        try:
            import openpyxl
        except ImportError:
            raise CalibrationError(_tr("msg.33e573fa4acb"))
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
        raise CalibrationError(_tr("msg.fec04d112ee5"))
    # detect delimiter from first non-empty line | ZH: 从第一个非空行检测分隔符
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
                     version: str | None = None,
                     resistance_unit: str | None = None,
                     pressure_unit: str | None = None) -> CalibrationImport:
    "ZH: 解析 CSV/XLSX。表头必须命名单位；全小写 mω/mohm/mpa 等歧义写法与不支持单位被拒绝。\n\n    resistance_unit/pressure_unit：用户已明确确认的单位文本（如 \"MPa\"），\n    用于在预览中确认歧义或不支持的表头后重新识别。\n\n    方向：可选择按名称选择加载/卸载子集。\n\nEN: Parse CSV/XLSX. Header must name the units; ambiguous all-lowercase spellings such\n    as mω/mohm/mpa and unsupported units are rejected.\n\n    resistance_unit/pressure_unit: explicitly confirmed unit text (e.g. \"MPa\") used to\n    re-detect after the preview confirms an ambiguous or unsupported header.\n\n    direction: optionally select a loading/unloading subset by name."
    path = Path(path)
    rows = read_table(path)
    if not rows:
        raise CalibrationError(_tr("msg.c12fa40f90b1"))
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
        raise CalibrationError(_tr("msg.4ce797a5b2d4"))
    r_head = header[ri]
    p_head = header[pressure_col_i]
    rs, ru, input_ru = _resolve_unit(r_head, "resistance", resistance_unit)
    ps, pu, input_pu = _resolve_unit(p_head, "pressure", pressure_unit)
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
            raise CalibrationError(_tr("msg.74ae7ae01de6", _0=line_no))
        if not (math.isfinite(rv) and math.isfinite(pv)) or rv <= 0:
            raise CalibrationError(_tr("msg.168ad9a51a5a", _0=line_no))
        dirtext = str(_tr("msg.86f9195e25e4"))
        if direction_i is not None:
            dirtext = _normalise_direction(row[direction_i] if direction_i < len(row) else "")
        if direction is not None and dirtext != _normalise_direction(direction):
            continue
        r_ohm = rv * rs
        p_kpa = pv * ps
        key = round(r_ohm, 9)
        if key in seen and abs(seen[key] - p_kpa) > 1e-12:
            raise CalibrationError(_tr("msg.02c30c13ee2e", _0=line_no, _1=r_ohm))
        if key in seen:
            dups += 1
            continue
        seen[key] = p_kpa
        pts.append((r_ohm, p_kpa))
    if len(pts) < 2:
        raise CalibrationError(_tr("msg.abfbf24ef6a6"))
    # order by conductance G=1/R ascending and verify pressure monotonic | ZH: 按电导 G=1/R 升序排序并验证压力单调
    pts.sort(key=lambda x: 1.0 / x[0])
    gs = [1.0 / p[0] for p in pts]
    ps_ = [p[1] for p in pts]
    for i in range(1, len(ps_)):
        if ps_[i] == ps_[i - 1]:
            raise CalibrationError(_tr("msg.5e59f5a80456"))
    inc = all(ps_[i] > ps_[i - 1] for i in range(1, len(ps_)))
    dec = all(ps_[i] < ps_[i - 1] for i in range(1, len(ps_)))
    if not (inc or dec):
        raise CalibrationError(_tr("msg.8c9d960f42ad"))
    if direction is None and direction_i is not None:
        ds = {_normalise_direction(r[direction_i]) for r in rows[1:]
              if direction_i < len(r) and len(r) > pressure_col_i and str(r[ri]).strip()}
        if len([d for d in ds if not _is_unspecified_direction(d)]) > 1:
            raise CalibrationError(_tr("msg.f9fe5d540be2"))
    curves_direction = _normalise_direction(direction) if direction else str(_tr("msg.86f9195e25e4"))
    if direction is None and direction_i is not None:
        vals = {_normalise_direction(r[direction_i]) for r in rows[1:]
                if direction_i < len(r) and len(r) > pressure_col_i and str(r[ri]).strip()}
        vals = {d for d in vals if not _is_unspecified_direction(d)}
        if len(vals) == 1:
            curves_direction = next(iter(vals))
    curve = Curve(sensor_id=sensor_id or path.stem,
                  version=version or "imported",
                  source=str(path), unit_r=ru, unit_p=pu,
                  direction=curves_direction, points=pts)
    return CalibrationImport(curve, header, len(pts),
                             warnings=([_tr("msg.2c803e442b82") % dups] if dups else []),
                             resistance_header=r_head, pressure_header=p_head,
                             input_unit_r=input_ru, input_unit_p=input_pu,
                             resistance_scale=rs, pressure_scale=ps)


def _pchip_slopes(x, y):
    n = len(x)
    h = np.diff(x)
    if np.any(h <= 0):
        raise CalibrationError(_tr("msg.7a04c60e5b8d"))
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
    "ZH: 标量单调三次 Hermite 插值。\n\nEN: Scalar monotone cubic Hermite interpolation."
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
    "ZH: 返回（kPa|无，原因）。  使用 G=1/R 与 P 进行单调插值。\n\nEN: Return (kPa|None, reason).  Uses G=1/R versus P for monotone interpolation."
    if r_ohm is None or not isinstance(r_ohm, (float, int)) or not math.isfinite(r_ohm) or r_ohm <= 0:
        return None, _tr("msg.81542c18cf84")
    g = 1.0 / r_ohm
    pts = sorted(curve.points, key=lambda p: 1.0 / p[0])
    xs = np.array([1.0 / p[0] for p in pts], dtype=float)
    ys = np.array([p[1] for p in pts], dtype=float)
    if g < xs[0] * (1 - 1e-12) or g > xs[-1] * (1 + 1e-12):
        return None, _tr("msg.9c3491ef22d5")
    if method == "linear":
        v = linear_value(xs, ys, g)
    else:
        v = pchip_value(xs, ys, g)
    if v is None:
        return None, _tr("msg.24176352a2cb")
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
                 d.get("unit_p", "kPa"), d.get("direction", _tr("msg.86f9195e25e4")),
                 [(float(a), float(b)) for a, b in d.get("points", [])],
                 d.get("created", ""), d.get("notes", ""))
