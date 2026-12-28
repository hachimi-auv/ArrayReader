"""ZH: 软件更新入口03 UI 回归：长/短双语更新说明阅读时，3 个刷新周期内滚动、选区、焦点与警告文本不变；换目标更新内容，切未开通通道清旧信息。
EN: Software update entry 03 UI regression: during 3 refresh cycles in long/short bilingual release notes, scroll, selection, focus and warning text stay unchanged; a target change updates content and an unopened-channel switch clears old information.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import traceback
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
sys.path.insert(0, str(SRC)); sys.path.insert(0, str(HERE))
OUT = ROOT / "08_验证" / "待复验" / "软件更新入口03" / "host" / "evidence"
SCREEN = OUT.parent / "screenshots"

from PySide6.QtGui import QTextCursor

import test_software_update_entry01_ui as U

RES = {}


def note(name, fn):
    "ZH: 运行一个 UI 用例并记录结果。\n\nEN: Run one UI case and record its result."
    try:
        RES[name] = {"passed": True, "detail": fn() or {}}
    except Exception as exc:
        RES[name] = {"passed": False, "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()}


def _served_envelope(version, sequence, zh_lines, en_lines, component_id):
    "ZH: 构造带长说明与组件提醒的测试签名目录。\n\nEN: Build a test signed catalog with long notes and a component warning."
    doc = U._catalog_doc(version); doc["sequence"] = int(sequence)
    doc["items"][0]["notes"] = {"zh-CN": "\n".join(zh_lines), "en-US": "\n".join(en_lines)}
    doc["items"][0]["requires_components"] = [{"id": component_id, "min_version": "99.0.0"}]
    env = U.F.make_envelope("software", "test", U.KEY_ID, doc, U.KEY)
    return json.dumps(env, ensure_ascii=False).encode("utf-8")


def test_reading_position_and_selection_survive_refresh():
    "ZH: 8 组（中英×800×480/1366×768×1/16 行）均等待 620ms（>3 个 200ms 周期），内部/外部滚动条、中英说明选区、详情选区、焦点、警告文本保持不变；随后换目标显示新内容，切未开通 Beta 清除旧信息。\n\nEN: All 8 cases (zh/en x 800x480/1366x768 x 1/16 lines) wait 620ms (>3 x 200ms cycles): inner/outer scrollbars, notes selection, detail selection, focus and warning text stay unchanged; a target change then shows new content and switching to unopened Beta clears old information."
    with tempfile.TemporaryDirectory(prefix="entry03_notes_") as tmp:
        root = Path(tmp)
        official = {"stable": {"url": "https://example.invalid/software/stable.json", "launched": True},
                    "beta": {"url": "", "launched": False}}
        cases = {}
        for size in ((800, 480), (1366, 768)):
            for lang in ("zh-CN", "en-US"):
                for length in (1, 16):
                    name = "%s_%d_%d" % (lang, size[0], length)
                    loc = root / name; loc.mkdir(parents=True, exist_ok=True)
                    zh_lines = ["第%d项变更说明，供离屏阅读测试。" % i for i in range(1, length + 1)]
                    en_lines = ["Change number %d for the local reading test." % i for i in range(1, length + 1)]
                    served = {"bytes": _served_envelope("1.3.0", 5, zh_lines, en_lines, "entry03-warning-old")}
                    def fetch(url):
                        return served["bytes"]
                    qs, svc = U._service(loc, trust=U.TRUST, official_sources=official, fetcher=fetch)
                    w = U._window(loc, qs, svc, suppress_auto=True, width=size[0], height=size[1])
                    try:
                        w.set_language(lang, persist=False); w._apply_theme("graphite", persist=False)
                        svc.configure(allow_network=True); svc.check_async(manual=True); svc.wait_check(3.0)
                        dlg = U.UI.SoftwareUpdatesDialog(w); dlg.show(); U.T.pump(timeout=0.26); dlg._refresh_state(); U.T.pump(timeout=0.08)
                        assert dlg._dec.get("state") == "update_available" and dlg._dec["target"]["version"] == "1.3.0", dlg._dec
                        assert dlg.warnings.text().strip(), "warning text must be exercised"
                        outer = dlg._detail_scroll.verticalScrollBar(); inner = dlg.notes.verticalScrollBar()
                        outer.setValue(outer.maximum())
                        cursor = dlg.notes.textCursor(); cursor.movePosition(QTextCursor.End); cursor.movePosition(QTextCursor.Left, QTextCursor.KeepAnchor, 6); dlg.notes.setTextCursor(cursor)
                        inner.setValue(inner.maximum())
                        dlg.detail.setSelection(0, min(8, len(dlg.detail.text())))
                        dlg.activateWindow(); dlg.notes.setFocus(); U.T.pump(timeout=0.05)
                        outer.setValue(outer.maximum()); inner.setValue(inner.maximum())
                        def snapshot():
                            return {"outer": outer.value(), "outer_limit": outer.maximum(), "inner": inner.value(), "inner_limit": inner.maximum(),
                                    "notes_selected": dlg.notes.textCursor().hasSelection(),
                                    "notes_selected_text": dlg.notes.textCursor().selectedText(),
                                    "detail_selected": dlg.detail.hasSelectedText(), "detail_selected_text": dlg.detail.selectedText(),
                                    "focus_notes": bool(dlg.notes.hasFocus()), "warnings": dlg.warnings.text(),
                                    "notes_chars": len(dlg.notes.toPlainText()), "detail_chars": len(dlg.detail.text())}
                        before = snapshot()
                        if name in ("zh-CN_1366_16", "en-US_800_1"):
                            dlg.grab().save(str(SCREEN / ("notes_before_" + name + ".png")))
                        U.T.pump(timeout=0.62)
                        after = snapshot()
                        if name in ("zh-CN_1366_16", "en-US_800_1"):
                            dlg.grab().save(str(SCREEN / ("notes_after_" + name + ".png")))
                        assert before == after, (name, before, after)
                        assert before["notes_selected"] and before["notes_selected_text"], (name, before)
                        assert before["detail_selected"] and before["detail_selected_text"], (name, before)
                        assert before["focus_notes"] is True, (name, before)
                        assert before["warnings"].strip(), name
                        row = {"before": before, "after": after}
                        # ZH: 在一个组合上换目标，再切未开通通道，验证真正变化会替换并清空旧内容。
                        # EN: On one combination change the target, then switch to an unopened channel, proving real changes replace/clear old content.
                        if name == "zh-CN_1366_16":
                            new_zh = ["新目标 1.4.0 的第一条说明。", "新目标第二条说明。"] * 8
                            new_en = ["New target 1.4.0 note one.", "New target note two."] * 8
                            served["bytes"] = _served_envelope("1.4.0", 6, new_zh, new_en, "entry03-warning-new")
                            svc.check_async(manual=True); svc.wait_check(3.0); U.T.pump(timeout=0.3); dlg._refresh_state(); U.T.pump(timeout=0.1)
                            assert "1.4.0" in dlg.detail.text() and "新目标 1.4.0" in dlg.notes.toPlainText(), dlg.notes.toPlainText()[:200]
                            assert "1.3.0" not in dlg.detail.text() and "第1项变更说明" not in dlg.notes.toPlainText()
                            assert "entry03-warning-new" in dlg.warnings.text() and "entry03-warning-old" not in dlg.warnings.text()
                            dlg.grab().save(str(SCREEN / "notes_new_target_zh-CN_1366.png"))
                            row["target_changed"] = {"detail_has_1.4.0": True, "notes_have_new_text": True, "old_text_removed": True, "warning_updated": True}
                            dlg.channel.setCurrentIndex(1); U.T.pump(timeout=0.3); dlg._refresh_state(); U.T.pump(timeout=0.1)
                            assert dlg._dec.get("state") == "no_source" and dlg._dec.get("target") is None
                            assert dlg.detail.text() == "" and dlg.notes.toPlainText() == "" and dlg.warnings.text() == ""
                            dlg.grab().save(str(SCREEN / "notes_channel_beta_cleared.png"))
                            row["channel_changed"] = {"state": "no_source", "detail_cleared": True, "notes_cleared": True, "warnings_cleared": True}
                        cases[name] = row
                        dlg.accept(); dlg.deleteLater(); U.T.pump(timeout=0.08)
                    finally:
                        U.T.close_window(w)
        return {"cases": cases, "case_count": len(cases), "refresh_cycles_waited": "620ms (~3.1 x 200ms)",
                "scroll_selection_focus_preserved": True, "target_change_replaces_content": True, "channel_change_clears_old_content": True}


def main():
    "ZH: 运行 03 阅读用例并写出结果与截图。\n\nEN: Run entry03 reading cases and write results and screenshots."
    global SCREEN
    SCREEN = OUT.parent / "screenshots"
    OUT.mkdir(parents=True, exist_ok=True); SCREEN.mkdir(parents=True, exist_ok=True)
    note("reading_position_and_selection_survive_refresh", test_reading_position_and_selection_survive_refresh)
    ok = all(v["passed"] for v in RES.values())
    out = {"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES), "results": RES}
    (OUT / "software_update_entry03_ui_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"], "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
