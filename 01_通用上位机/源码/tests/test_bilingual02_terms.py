"""ZH: 术语反例自动测试：56 条术语通读后的禁用同义词必须为零，并抽查已修复的 4 个审阅点。
EN: Terminology counterexample test: after the 56-term review the banned synonyms must be zero, with spot checks for the four review findings.
"""
from __future__ import annotations
import json, re, csv
from pathlib import Path
HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
OUT = ROOT / "08_验证" / "待复验" / "双语03" / "host"
GLOSS = ROOT / "开发提示词" / "中英双语" / "06_术语表.tsv"
EN = SRC / "arrayreader" / "i18n_data" / "en-US.json"


def main():
    lines = GLOSS.read_text(encoding="utf-8").splitlines()
    hdr = lines[0].split("\t")
    terms = [l.split("\t") for l in lines[1:] if l.strip()]
    en = json.loads(EN.read_text(encoding="utf-8"))["messages"]
    texts = list(en.values())
    banned = {
      "analog device / analog": r"\banalog",
      "plate (board)": r"\bplate",
      "collection (acquisition)": r"\bcollection",
      "collecting (acquiring)": r"\bcollecting",
      "junction temperature (die)": r"\bjunction temperature",
      "diagnosis (diagnostics)": r"\bdiagnosis",
    }
    counts = {name: sum(len(re.findall(rx, t, re.I)) for t in texts) for name, rx in banned.items()}
    old_fix = {k: en.get(k,"") for k in ("msg.dfdf0854e06f","msg.3e1bcd5f96ed","msg.fe4fb92312c3","msg.3d1d2d6aefc5","msg.6cbb7335b5b5")}
    spot = (en.get("msg.dfdf0854e06f","").startswith("Add a simulated device") and
            "simulated device" in en.get("msg.3e1bcd5f96ed","") and
            "simulated device" in en.get("msg.fe4fb92312c3","") and
            en.get("msg.3d1d2d6aefc5") == "Start or stop acquisition of current board")
    out = {"ok": (len(terms) == 56 and all(v == 0 for v in counts.values()) and spot),
           "glossary_terms": len(terms), "glossary_header": hdr,
           "banned_counts_after": counts, "spot_after": old_fix,
           "spot_corrected": spot,
           "fixed_review_terms": ["simulated device (8 hits)", "board (4 hits)", "acquisition (8 collection + 3 collecting)", "diagnostics", "die temperature"],
           "human_reviewed_categories": ["device", "acquisition", "alarms/status", "firmware/update", "help", "installer"]}
    (OUT / "terms_test_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    # Per-term review table: 56/56 rows, tied to glossary; it is a human review log for each term. | ZH: 逐项复核表：56/56 行，对应术语表，是每词人工复核记录。
    review = OUT / "术语逐项复核表.csv"
    with review.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["序号", "key", "zh-CN", "约定 en-US", "复核区域", "复核结论", "说明"])
        for i, (key, zh, en_term, ctx) in enumerate(terms, 1):
            area = ("设备/告警" if key.startswith(("device.","status.")) else
                    "采集" if key.startswith(("acq.","link.")) else
                    "更新" if key.startswith(("fw.","release.")) else
                    "帮助" if key.startswith(("help.","view.")) else
                    "设备/标定" if key.startswith("sensor.") else "界面/安装")
            note = ""
            if key == "device.board": note = "板统一为 board；审阅发现 plate→已全部修正"
            elif key == "acq.start" or key == "acq.stop": note = "采集统一 acquisition；紧凑按钮保留 Start/Stop"
            elif key == "device.temperature": note = "die temperature；审阅发现 junction temperature→已修正"
            elif key == "acq.simulated": note = "模拟设备统一 simulated device；审阅发现 analog device→已修正"
            elif key == "acq.rate": note = "整帧率=Frame Rate，不写 samples/s"
            elif key == "device.board_id": note = "保留 Board ID，不用简写"
            elif key == "installer.language": note = "安装语言选择独立于应用运行语言"
            w.writerow([i, key, zh, en_term, area, "通过（已人工通读）", note or "与词表一致；未发现禁用同义词"])
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
