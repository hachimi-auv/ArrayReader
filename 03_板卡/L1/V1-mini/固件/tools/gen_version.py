"""ZH: 从单一版本源 version.json 生成 C 头及发布清单、构建记录中的版本字段。

用法:
  python -B tools/gen_version.py            # 仅校验/重生成 src/core/fw_version.h
  python -B tools/gen_version.py --check    # 头文件与 version.json 不一致时退出 1
EN: Generate the C header (and the version fields used by release manifests/build records)
from the single version source version.json.

Usage:
  python -B tools/gen_version.py            # verify/regenerate src/core/fw_version.h only
  python -B tools/gen_version.py --check    # exit 1 when the header differs from version.json
"""

from __future__ import annotations
import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VERSION_FILE = ROOT / "version.json"
HEADER = ROOT / "src" / "core" / "fw_version.h"


def load_version():
    v = json.loads(VERSION_FILE.read_text(encoding="utf-8"))
    needed = ("app_version", "hardware_revision", "protocol_major", "protocol_minor")
    for k in needed:
        if k not in v:
            raise SystemExit("version.json missing " + k)
    if not re.fullmatch(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?", v["app_version"]):
        raise SystemExit("app_version is not SemVer 2.0")
    for key in ("app_version", "hardware_revision"):
        s = v[key].encode("utf-8")
        if not 1 <= len(s) <= 64 or any(ord(c) < 0x20 or ord(c) == 127 for c in v[key]):
            raise SystemExit(key + " must be 1..64 printable UTF-8 bytes")
    return v


def render_header(v):
    app = v["app_version"].replace("\\", "\\\\").replace('"', '\\"')
    hw = v["hardware_revision"].replace("\\", "\\\\").replace('"', '\\"')
    lines = [
        "/* ZH: 自动生成；请改 version.json 后运行 python -B tools/gen_version.py。 EN: Auto-generated; edit version.json then run python -B tools/gen_version.py. */",
        "#ifndef L1_FW_VERSION_H",
        "#define L1_FW_VERSION_H",
        "",
        '#define FW_APP_VERSION_STRING "' + app + '"',
        '#define FW_HW_REVISION_STRING "' + hw + '"',
        "#define FW_PROTOCOL_MAJOR " + str(v["protocol_major"]),
        "#define FW_PROTOCOL_MINOR " + str(v["protocol_minor"]),
        '#define FW_BUILD_ID "' + str(v.get("build_id", "")).replace('"', '\\"') + '"',
        "",
        "#endif /* L1_FW_VERSION_H */",
        "",
    ]
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    v = load_version()
    text = render_header(v)
    if args.check:
        old = HEADER.read_text(encoding="utf-8") if HEADER.exists() else ""
        if old != text:
            print("fw_version.h differs from version.json", file=sys.stderr)
            raise SystemExit(1)
        print("OK fw_version.h matches version.json:", v["app_version"], v["hardware_revision"])
        return 0
    HEADER.write_text(text, encoding="utf-8", newline="\n")
    print("wrote", HEADER.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
