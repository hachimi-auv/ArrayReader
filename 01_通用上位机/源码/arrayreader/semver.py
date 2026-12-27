"ZH: SemVer 2.0.0 固件版本字符串比较（无外部依赖）。\n\nEN: SemVer 2.0.0 comparison for firmware version strings (no external deps)."
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import total_ordering

_RE = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-((?:0|[1-9]\d*|\d*[A-Za-z-][0-9A-Za-z-]*)(?:\.(?:0|[1-9]\d*|\d*[A-Za-z-][0-9A-Za-z-]*))*))?"
    r"(?:\+([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$"
)


@total_ordering
@dataclass(frozen=True)
class SemVer:
    major: int
    minor: int
    patch: int
    prerelease: tuple = ()
    build: str = ""

    @property
    def is_prerelease(self) -> bool:
        return bool(self.prerelease)

    def _key(self, ident):
        return (0, int(ident)) if ident.isdigit() else (1, ident)

    def _pre_key(self):
        if not self.prerelease:
            return (1,)
        return (0, tuple(self._key(x) for x in self.prerelease))

    def __lt__(self, other):
        if not isinstance(other, SemVer):
            return NotImplemented
        a = (self.major, self.minor, self.patch)
        b = (other.major, other.minor, other.patch)
        if a != b:
            return a < b
        if self.prerelease == other.prerelease:
            return False
        if not self.prerelease:
            return False
        if not other.prerelease:
            return True
        for x, y in zip(self.prerelease, other.prerelease):
            if x == y:
                continue
            kx, ky = self._key(x), self._key(y)
            if kx[0] != ky[0]:
                return kx[0] < ky[0]   # numeric identifiers always precede alphanumeric | ZH: 数字标识符始终位于字母数字之前
            return kx[1] < ky[1]
        return len(self.prerelease) < len(other.prerelease)

    def __str__(self):
        s = f"{self.major}.{self.minor}.{self.patch}"
        if self.prerelease:
            s += "-" + ".".join(self.prerelease)
        if self.build:
            s += "+" + self.build
        return s


def parse_semver(text) -> SemVer | None:
    "ZH: 返回 SemVer 或 None。排序时会忽略构建元数据。\n\nEN: Return a SemVer or None. Build metadata is ignored for ordering."
    if not isinstance(text, str) or not 1 <= len(text) <= 64:
        return None
    m = _RE.match(text)
    if not m:
        return None
    pre = tuple(m.group(4).split(".")) if m.group(4) else ()
    return SemVer(int(m.group(1)), int(m.group(2)), int(m.group(3)), pre, m.group(5) or "")


def same_priority(a: SemVer, b: SemVer) -> bool:
    "ZH: SemVer 优先级相等（构建元数据不参与）。\n\nEN: SemVer precedence equality (build metadata does not participate)."
    return not (a < b) and not (b < a)


def compare(a, b) -> int | None:
    "ZH: -1/0/1，或 None（当任一侧都不可解析时）。\n\nEN: -1/0/1, or None when either side is not parseable."
    pa = parse_semver(a) if isinstance(a, str) else a
    pb = parse_semver(b) if isinstance(b, str) else b
    if pa is None or pb is None:
        return None
    return -1 if pa < pb else (1 if pb < pa else 0)
