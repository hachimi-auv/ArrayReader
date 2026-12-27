"""ZH: 一次性主机自测：构建 -> 单元测试 -> trace 生成 -> 官方解析器验证。

用法:
  python -B tools/run_host_tests.py --cc <gcc.exe> [--evidence-dir <dir>]
不带 --evidence-dir 时只把输出打印到控制台。
EN: One-shot host self-test: build -> unit tests -> trace generation -> official validation.

Usage:
  python -B tools/run_host_tests.py --cc <gcc.exe> [--evidence-dir <dir>]
Without --evidence-dir the output is only printed to the console.
"""

from __future__ import annotations
import argparse, os, subprocess, sys

try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLATFORM = ROOT.parents[3]
EXAMPLES = PLATFORM / "02_通信与协议" / "examples"


def run(cmd, log, cwd=None):
    log.append("$ " + " ".join(str(c) for c in cmd))
    env = os.environ.copy(); env["PYTHONIOENCODING"] = "utf-8"; env["PYTHONUTF8"] = "1"
    r = subprocess.run([str(c) for c in cmd], cwd=str(cwd) if cwd else None, env=env,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                       encoding="utf-8", errors="replace")
    log.append(r.stdout)
    print(r.stdout[-3000:])
    if r.returncode != 0:
        raise SystemExit("step failed (%d): %s" % (r.returncode, " ".join(str(c) for c in cmd)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cc", default=None)
    ap.add_argument("--evidence-dir", default=None)
    args = ap.parse_args()
    ev = Path(args.evidence_dir) if args.evidence_dir else (ROOT / "build")
    ev.mkdir(parents=True, exist_ok=True)
    log = []
    bc = [sys.executable, "-B", ROOT / "tools" / "build_host.py"]
    if args.cc: bc += ["--cc", args.cc]
    run(bc, log, ROOT)
    run([ROOT / "build" / "test_core.exe", EXAMPLES], log, ROOT)
    run([ROOT / "build" / "test_scan_flow.exe"], log, ROOT)
    out = ev / "trace.jsonl"
    run([sys.executable, "-B", ROOT / "tests" / "make_trace.py",
         "--sim", ROOT / "build" / "sim_board.exe", "--out", out], log, ROOT)
    run([sys.executable, "-B", ROOT / "tests" / "verify_trace.py", "--trace", out], log, ROOT)
    (ev / "host_test.log").write_text("\n".join(log), encoding="utf-8")
    print("OK run_host_tests ->", ev)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())