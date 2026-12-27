"""ZH: 双语03 构建路径纯函数：规范化、大小写/父子嵌套/联接冲突检查，先规划后写入。
EN: Bilingual03 pure build-path planning: canonicalize, reject case/parent-child/junction conflicts before any write.

This module never creates, deletes, writes or hashes user files. It only reads filesystem metadata.
"""
from __future__ import annotations
import argparse, json, os, re
from pathlib import Path

VERSION_RE = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$")


def version_format_ok(v: str) -> bool:
    # ZH: 空、前后空白、非法字符、非 semver 都拒绝。
    # EN: Reject empty/whitespace/non-semver values.
    return isinstance(v, str) and bool(v) and v == v.strip() and bool(VERSION_RE.fullmatch(v))


def _canon(p) -> Path:
    # ZH: realpath 跟随 symlink/junction（现有部分），不存在部分按绝对路径补全；不创建文件。
    # EN: realpath follows symlinks/junctions in existing parts and completes missing tails; never creates.
    return Path(os.path.realpath(os.path.abspath(os.path.expanduser(str(p)))))


def _key(p) -> str:
    return os.path.normcase(os.path.normpath(str(p))).rstrip("\\/")


def same_path(a, b) -> bool:
    return _key(a) == _key(b)


def inside(child, parent) -> bool:
    """ZH: child 是否等于或嵌套于 parent（大小写不敏感，按规范路径）。 EN: child equal/nested under parent, case-insensitive on canonical paths."""
    c, p = _key(child), _key(parent)
    return c == p or c.startswith(p + os.sep)


def overlaps(a, b) -> bool:
    return inside(a, b) or inside(b, a)


def _fail(errors, msg):
    errors.append(msg)


def plan_bundle(version, input_dir, output_dir, evidence_dir=None) -> dict:
    """ZH: 返回计划 JSON，不写文件。任何冲突或已有输出/候选/ZIP 都拒绝（默认不覆盖）。
    EN: Return a plan JSON without writing. Any conflict or already-existing output/stage/ZIP is refused (no overwrite default)."""
    errors = []
    inp = _canon(input_dir); out = _canon(output_dir)
    stage = out / ("ArrayReader-%s-win-x64" % version)
    zip_path = out / ("ArrayReader-%s-win-x64.zip" % version)
    manifest = stage / "版本清单.json"
    sums = out / "SHA256SUMS.txt"
    evidence = _canon(evidence_dir) if evidence_dir else (out / ".logs")
    if not version_format_ok(version): _fail(errors, "invalid version: %r" % (version,))
    if not inp.exists(): _fail(errors, "input does not exist: %s" % inp)
    elif not inp.is_dir(): _fail(errors, "input is not a directory: %s" % inp)
    if out.exists(): _fail(errors, "OutputDir already exists; refusing overwrite: %s" % out)
    for nm, p in (("stage", stage), ("zip", zip_path), ("manifest", manifest), ("checksums", sums)):
        if os.path.lexists(str(p)): _fail(errors, "existing %s refused: %s" % (nm, p))
    for label, p in (("output", out), ("stage", stage), ("zip", zip_path), ("evidence", evidence), ("manifest", manifest), ("checksums", sums)):
        if overlaps(inp, p): _fail(errors, "input overlaps %s: %s" % (label, p))
    for label, p in (("stage", stage), ("zip", zip_path), ("manifest", manifest), ("checksums", sums)):
        if overlaps(evidence, p): _fail(errors, "evidence overlaps %s: %s" % (label, p))
    if evidence.exists() and evidence.is_file(): _fail(errors, "evidence is a file: %s" % evidence)
    # ZH: 大小写伪装、联接与真实路径都用同一规范 key 判断；逐条记录供证据。
    return {"ok": not errors, "kind": "bundle", "version": version, "errors": errors,
            "input": str(inp), "output": str(out), "stage": str(stage), "zip": str(zip_path),
            "manifest": str(manifest), "checksums": str(sums), "evidence": str(evidence),
            "input_resolved": str(inp), "output_resolved": str(out)}


def plan_installer(version, input_dir, output_dir, evidence_dir=None) -> dict:
    """ZH: 安装器输出规划：拒绝已有输出目录或安装器文件。 EN: Installer output planning: refuses existing output/setup files."""
    errors = []
    inp = _canon(input_dir); out = _canon(output_dir)
    setup = out / ("ArrayReader-%s-win-x64-setup.exe" % version)
    evidence = _canon(evidence_dir) if evidence_dir else (out / ".logs")
    report = evidence / "installer_input_validation.json"
    if not version_format_ok(version): _fail(errors, "invalid version: %r" % (version,))
    if not inp.exists(): _fail(errors, "input does not exist: %s" % inp)
    elif not inp.is_dir(): _fail(errors, "input is not a directory: %s" % inp)
    if out.exists(): _fail(errors, "OutputDir already exists; refusing overwrite: %s" % out)
    if os.path.lexists(str(setup)): _fail(errors, "existing installer setup refused: %s" % setup)
    for label, p in (("output", out), ("setup", setup), ("evidence", evidence), ("report", report)):
        if overlaps(inp, p): _fail(errors, "input overlaps %s: %s" % (label, p))
    if overlaps(evidence, setup) or same_path(evidence, out): _fail(errors, "evidence overlaps setup output: %s" % evidence)
    if evidence.exists() and evidence.is_file(): _fail(errors, "evidence is a file: %s" % evidence)
    return {"ok": not errors, "kind": "installer", "version": version, "errors": errors,
            "input": str(inp), "output": str(out), "setup": str(setup), "evidence": str(evidence), "report": str(report)}


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="kind", required=True)
    for k in ("bundle", "installer"):
        p = sub.add_parser(k)
        p.add_argument("--version", required=True); p.add_argument("--input-dir", required=True)
        p.add_argument("--output-dir", required=True); p.add_argument("--evidence-dir", default="")
    a = ap.parse_args()
    fn = plan_bundle if a.kind == "bundle" else plan_installer
    out = fn(a.version, a.input_dir, a.output_dir, a.evidence_dir or None)
    print(json.dumps(out, ensure_ascii=False))
    raise SystemExit(0 if out["ok"] else 1)


if __name__ == "__main__":
    main()
