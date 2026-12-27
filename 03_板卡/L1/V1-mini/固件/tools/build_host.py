"""ZH: 用 C11 主机编译器构建主机侧固件测试和 sim_board。

用法:
  python -B tools/build_host.py --cc <gcc.exe>     # 例如 w64devkit gcc 16.2.0
不带参数时从 PATH/HOST_CC 找 gcc/clang。
EN: Build the host-side firmware tests and sim_board with a C11 host compiler.

Usage:
  python -B tools/build_host.py --cc <gcc.exe>     # e.g. w64devkit gcc 16.2.0
Without arguments, find gcc/clang on PATH or HOST_CC.
"""

from __future__ import annotations
import argparse, os, shutil, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cc", default=None)
    args = ap.parse_args()
    cand = [args.cc, os.environ.get("HOST_CC"), shutil.which("gcc"), shutil.which("clang")]
    cc = next((c for c in cand if c and Path(c).exists() or c and shutil.which(c)), None)
    if not cc:
        raise SystemExit("host C compiler not found (pass --cc <gcc.exe> or set HOST_CC)")
    cc = str(Path(cc)) if Path(cc).exists() else cc
    build = ROOT / "build"; build.mkdir(exist_ok=True)
    tmp = build / "tmp"; tmp.mkdir(exist_ok=True)
    env = os.environ.copy(); env["TEMP"] = str(tmp); env["TMP"] = str(tmp)
    common = ["-std=c11", "-O2", "-Wall", "-Wextra", "-Wno-unused-parameter",
              "-Wno-unused-variable", "-Wno-unused-but-set-variable",
              "-Wno-missing-field-initializers", "-I", str(ROOT / "src" / "core")]
    srcs = [str(ROOT / "src" / "core" / x) for x in ("proto.c", "r16.c", "temp_cal.c", "fw_core.c")]
    outputs = []
    for name, extra in (("test_core.exe", [str(ROOT / "tests" / "test_core.c")]),
                        ("sim_board.exe", [str(ROOT / "tests" / "sim_board.c")])):
        out = build / name
        cmd = [cc] + common + ["-I", str(ROOT / "tests")] + extra + srcs + ["-o", str(out), "-lm"]
        print("$", " ".join(cmd))
        r = subprocess.run(cmd, env=env)
        if r.returncode != 0:
            raise SystemExit("build failed: " + name)
        outputs.append(out)
    # ZH: F01-F04：用主机 HAL 寄存器 stub 编译真实 scan.c/temp_service.c。
    # EN: F01-F04: real scan.c/temp_service.c against the host HAL register stub.
    scan_out = build / "test_scan_flow.exe"
    cmd = ([cc] + common + ["-I", str(ROOT / "tests" / "host_scan"),
           "-I", str(ROOT / "src" / "target"), "-I", str(ROOT / "tests"),
           str(ROOT / "tests" / "test_scan_flow.c"),
           str(ROOT / "tests" / "host_scan" / "hal_stub.c"),
           str(ROOT / "src" / "target" / "scan.c"),
           str(ROOT / "src" / "target" / "temp_service.c")] + srcs +
           ["-o", str(scan_out), "-lm"])
    print("$", " ".join(cmd))
    r = subprocess.run(cmd, env=env)
    if r.returncode != 0:
        raise SystemExit("build failed: test_scan_flow.exe")
    outputs.append(scan_out)
    print("OK build_host:", ", ".join(str(x) for x in outputs))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())