"""ZH: 并行任务安全合并界面文案键：读取 {key: {"zh": "...", "en": "..."}} 的 JSON，在文件锁下原子写入 zh-CN/en-US 词条。
EN: Merge UI message keys safely across parallel tasks: read a JSON of {key: {"zh": "...", "en": "..."}} and atomically add them to zh-CN/en-US under a file lock."""
from __future__ import annotations
import json, os, sys, tempfile, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE.parent / "arrayreader" / "i18n_data"
LOCK = DATA / ".wb_i18n_merge.lock"

def main():
    if len(sys.argv) != 2:
        print("usage: python tools/wb_i18n_add.py keys.json"); return 2
    src = Path(sys.argv[1])
    doc = json.loads(src.read_text(encoding="utf-8"))
    if not isinstance(doc, dict):
        print("keys file must be an object"); return 2
    pairs = {}
    for k, v in doc.items():
        if not isinstance(v, dict):
            print(f"bad entry {k}: expected object with zh/en"); return 2
        zh = v.get("zh", v.get("zh-CN")); en = v.get("en", v.get("en-US"))
        if not isinstance(zh, str) or not isinstance(en, str):
            print(f"bad entry {k}: need string zh and en"); return 2
        pairs[str(k)] = (zh, en)
    # cross-process lock (exclusive create, stale after 30s)
    deadline = time.time() + 15.0
    fd = None
    while time.time() < deadline:
        try:
            fd = os.open(str(LOCK), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode()); break
        except FileExistsError:
            try:
                if time.time() - LOCK.stat().st_mtime > 30.0:
                    LOCK.unlink(missing_ok=True); continue
            except Exception:
                pass
            time.sleep(0.05)
    if fd is None:
        print("could not acquire i18n merge lock"); return 3
    try:
        for fn, idx in (("zh-CN.json", 0), ("en-US.json", 1)):
            path = DATA / fn
            data = json.loads(path.read_text(encoding="utf-8"))
            msgs = data.setdefault("messages", {})
            for k, pair in pairs.items():
                msgs[k] = pair[idx]
            tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + chr(10), encoding="utf-8")
            os.replace(tmp, path)
        print(f"merged {len(pairs)} keys")
        return 0
    finally:
        try:
            os.close(fd)
        except Exception:
            pass
        try:
            LOCK.unlink(missing_ok=True)
        except Exception:
            pass

if __name__ == "__main__":
    raise SystemExit(main())
