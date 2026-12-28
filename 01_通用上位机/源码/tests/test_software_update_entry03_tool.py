"""ZH: 软件更新入口03 维护者菜单回归：菜单 4 首次建源接受 y/yes/是，后续接受 n/no/否，空输入安全为否，无法识别时重新确认。
EN: Software update entry 03 maintainer menu regression: menu 4 first-source question accepts y/yes/是, later accepts n/no/否, empty safely means no, and unrecognized input re-confirms.
"""
from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import traceback
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
sys.path.insert(0, str(SRC)); sys.path.insert(0, str(HERE))
OUT = ROOT / "08_验证" / "待复验" / "软件更新入口03" / "host" / "evidence"

import test_software_update_entry01_tool as Z

T = Z.T
RES = {}


def note(name, fn):
    "ZH: 运行一个工具菜单用例并记录结果。\n\nEN: Run a tool menu case and record its result."
    try:
        RES[name] = {"passed": True, "detail": fn() or {}}
    except Exception as exc:
        RES[name] = {"passed": False, "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()}


def _menu_case(root, reply, label):
    "ZH: 用模拟输入走真实菜单 4，记录是否询问上份目录、提示次数和最终状态。\n\nEN: Drive the real menu 4 with simulated input and record whether it asked for a previous catalog, prompt count and final status."
    stage = Path(root) / label; stage.mkdir(parents=True, exist_ok=True)
    inst, port = Z._release_files(stage, "1.2.2")
    replies = list(reply) if isinstance(reply, (list, tuple)) else [reply]
    answers = [str(stage), "stable", "1.2.2", *replies, "1", str(inst), str(port), "中文测试", "English test", "180"]
    asked = []
    def fake_input(prompt):
        asked.append(prompt)
        if "上一份已签目录" in prompt or "Previous signed catalog" in prompt:
            return ""
        if "上一份目录使用的公钥" in prompt or "Trust file for previous" in prompt:
            return ""
        if "有效期" in prompt or "Validity days" in prompt:
            return "180"
        if "中文更新说明" in prompt or "Chinese notes" in prompt:
            return "中文测试"
        if "English notes" in prompt:
            return "English test"
        return answers.pop(0) if answers else ""
    buffer = io.StringIO()
    with patch("builtins.input", side_effect=fake_input), contextlib.redirect_stdout(buffer):
        try:
            T._menu_prepare()
            status = "ok"
        except Exception as exc:
            status = getattr(exc, "code", type(exc).__name__)
    prompt = "是否显式首次建源/发版"
    initial_prompts = sum(1 for item in asked if "是否显式首次建源/发版" in item or "Explicit first source initialization" in item)
    return {"status": status, "asked_previous": any("上一份已签目录" in item or "Previous signed catalog" in item for item in asked),
            "initial_prompt_count": initial_prompts, "draft_exists": (stage / "pending-stable-1.2.2.json").is_file(),
            "warning_seen": ("无法识别" in buffer.getvalue() or "Unrecognized" in buffer.getvalue())}


def test_menu4_yes_no_tokens_and_reconfirmation():
    "ZH: 正例与反例：y/yes/是 走首次，n/no/否 和空输入走后续并安全因缺上份被拒；无法识别则重问后才接受。\n\nEN: Positive and negative cases: y/yes/是 select first source; n/no/否 and empty select later and safely fail due to missing previous; unrecognized input re-asks before accepting."
    with tempfile.TemporaryDirectory(prefix="entry03_menu_") as tmp:
        results = {}
        for idx, token in enumerate(("y", "yes", "是", "Y", "YES")):
            r = _menu_case(tmp, token, "yes_%d" % idx)
            assert r["status"] == "ok" and r["asked_previous"] is False and r["initial_prompt_count"] == 1 and r["draft_exists"], (token, r)
            results["yes_" + token] = r
        for idx, token in enumerate(("n", "no", "否", "N", "NO", "")):
            r = _menu_case(tmp, token, "no_%d" % idx)
            assert r["status"] == "previous_required" and r["asked_previous"] is True and r["initial_prompt_count"] == 1 and not r["draft_exists"], (token, r)
            results["no_" + (token or "empty")] = r
        r = _menu_case(tmp, ["maybe", "是"], "invalid_then_yes")
        assert r["status"] == "ok" and r["asked_previous"] is False and r["initial_prompt_count"] == 2 and r["warning_seen"], r
        results["invalid_then_yes"] = r
        r = _menu_case(tmp, ["maybe", "否"], "invalid_then_no")
        assert r["status"] == "previous_required" and r["asked_previous"] is True and r["initial_prompt_count"] == 2 and r["warning_seen"], r
        results["invalid_then_no"] = r
        return {"cases": results, "accepted_yes": ["y", "yes", "是", "Y", "YES"], "accepted_no": ["n", "no", "否", "N", "NO", ""],
                "empty_defaults_to_no": True, "unrecognized_reasks": True}


def main():
    "ZH: 运行 03 菜单用例并写出结果。\n\nEN: Run entry03 menu cases and write the result."
    OUT.mkdir(parents=True, exist_ok=True)
    note("menu4_yes_no_tokens_and_reconfirmation", test_menu4_yes_no_tokens_and_reconfirmation)
    ok = all(v["passed"] for v in RES.values())
    out = {"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES), "results": RES}
    (OUT / "software_update_entry03_tool_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"], "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
