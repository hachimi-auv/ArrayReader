"""ZH: 工作台05 软件更新偏好策略与安装器更新页验收（纯隔离/离屏；不运行真实安装器、不联网、不操作真实账户/设置）。
EN: Workbench 05 update-preference policy and installer update-page acceptance (isolated/offscreen only; never runs the real installer, never uses the network or real accounts/settings).

覆盖：四档/联网独立/迁移/关闭总开关与降档撤销/令牌失效/退出自动能力与条件/一次性交接安全（损坏、未知版本、陈旧、重复、权限冲突、写失败、两进程竞争）/Qt QSettings 适配/安装器状态模型与页面布局/静态检查与隔离 ISCC 语法编译。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
OUT = ROOT / "08_验证" / "待复验" / "工作台交互与传感器库01" / "05_安装和软件更新" / "evidence"
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(SRC / "installer"))

from arrayreader import update_policy as U
from installer_state_model import InstallerFlow, UpdatePreferenceFlow, directory_has_installation
from PySide6.QtCore import QSettings

RES = {}
NOW = 1_800_000_000.0  # fixed UTC epoch for deterministic handoff timestamps
ISS = SRC / "installer" / "ArrayReader.iss"
README = SRC / "installer" / "README.md"
LANGS = SRC / "installer" / "languages.json"

OLD_CHECKER_CASES = (
    "language_dialog_before_welcome,two_languages_declared,language_files_match_script_and_readme,per_user_no_admin,"
    "no_hardcoded_version_or_legacy_dir,missing_build_defines_are_errors,install_form_marker_installed_only,"
    "launch_no_lang_argument,uninstall_standard_messages,full_source_tree_install,no_admin_other_user,"
    "build_wrapper_requires_three_params,brand_icon_sources,launch_remains_optional_and_silent,"
    "wizard_images_declared_and_relative,wizard_image_dpi_sizes,wizard_images_readable_and_manifest_matches,"
    "wizard_generator_and_source,brand_assets_not_in_payload,wizard_style_light_modern,minimum_toolchain_documented,"
    "welcome_always_and_no_skip_page,welcome_copy_valid_for_fresh_and_upgrade,tasks_no_early_check,"
    "task_names_unique_and_preserved,pure_directory_probe,wizard_dir_value_guarded,no_early_app_expansion,"
    "freeze_at_ssinstall_before_copy,uses_frozen_upgrade_not_recheck_in_post,post_guard_no_swallow,"
    "fresh_install_language_file,upgrade_task_override,write_failure_warns_not_throws,write_failure_messages_distinct,"
    "options_note_reuses_native_top_label,native_checkboxes_replace_list,checkbox_dpi_safe_layout,"
    "stale_language_task_cleared,task_checkbox_summary_consistency,ready_memo_only_known_facts,"
    "finished_copy_uses_frozen_mode,finished_override_normal_only,finished_layout_preserves_launch_checkbox,"
    "finished_desktop_shortcut_claimed_only_when_selected,close_policy_disabled_custom,restart_manager_target_only,"
    "close_protocol_contract,per_pid_ack_preference,waiting_and_bounded_wait,legacy_version_gate,ack_validation_strict,"
    "close_silent_and_legacy_policy,close_messages_bilingual_and_warnings,log_minimal_no_paths,no_new_blocking_prompts,"
    "custom_messages_used_and_bilingual,custom_message_placeholders_match,standard_overrides_paired_and_valid,"
    "welcome_copy_and_language_scope,options_copy_and_labels,launch_and_summary_labels,readme_feedback01_contract,"
    "readme_no_contradictory_skip_claim,source_boundary_no_release_writes,manifest_protocol_matches_script"
).split(",")
NEW_CHECKER_CASES = (
    "update_policy_custom_page_after_tasks_native", "update_policy_four_modes_and_manual_network",
    "update_policy_upgrade_keep_existing_gate", "update_policy_fresh_defaults_and_silent_no_write",
    "update_policy_exit_auto_default_disabled", "update_policy_handoff_post_only_atomic_whitelist",
    "update_policy_no_installer_network", "update_policy_layout_dpi_safe", "update_policy_messages_bilingual_and_used",
    "update_policy_readme_languages_contract", "update_policy_logs_minimal_and_no_paths",
    "update_policy_feedback01_contract_preserved",
)


def note(name, fn):
    """ZH: 运行一个用例并记录结果。 EN: Run one case and record its result."""
    try:
        RES[name] = {"passed": True, "detail": fn() or {}}
    except Exception as exc:
        RES[name] = {"passed": False, "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()[-2600:]}
    print(name, RES[name]["passed"], RES[name].get("error", ""), flush=True)


def _utc(ts):
    """ZH: UTC 秒级 Z 时间戳。 EN: UTC second-precision Z timestamp."""
    return datetime.fromtimestamp(float(ts), tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _src_rt(**kw):
    """ZH: 源码/开发运行上下文（不读真实注册表）。 EN: Source/development runtime context (never reads the real registry)."""
    d = dict(frozen=False, install_form="source", install_dir=r"C:\dev\ArrayReader", registered_install_dir="", process_kind="gui", offline=False, is_windows=True)
    d.update(kw)
    return U.RuntimeContext(**d)


def _installed_rt(**kw):
    """ZH: 正式安装版上下文：运行目录与注册 InstallLocation 一致。 EN: Installed runtime whose folder matches the registered InstallLocation."""
    d = dict(frozen=True, install_form="installer", install_dir=r"C:\Apps\ArrayReader", registered_install_dir=r"C:\Apps\ArrayReader", process_kind="gui", offline=False, is_windows=True)
    d.update(kw)
    return U.RuntimeContext(**d)


def _boot(initial=None, *, rt=None, data_dir=None, **kw):
    """ZH: 构造策略并 bootstrap；返回 (policy, backend, bootstrap_result)。 EN: Build a policy and bootstrap; returns (policy, backend, bootstrap_result)."""
    backend = U.MemorySettingsBackend(initial)
    policy = U.UpdatePolicy(backend, runtime=rt or _src_rt(), data_dir=data_dir, now_fn=lambda: NOW, **kw)
    return policy, backend, policy.bootstrap()


def _messages():
    """ZH: 从真实 .iss 读取双语 CustomMessages。 EN: Read bilingual CustomMessages from the real .iss."""
    out = {"zh": {}, "en": {}}
    section = None
    for ln in ISS.read_text(encoding="utf-8").splitlines():
        s = ln.strip()
        if s.startswith("[") and s.endswith("]"):
            section = s[1:-1]
            continue
        if section == "CustomMessages" and s and not s.startswith(";") and "=" in s:
            key, value = s.split("=", 1)
            for prefix, lang in (("chinesesimplified.", "zh"), ("english.", "en")):
                if key.startswith(prefix):
                    out[lang][key[len(prefix):]] = value
    return out


def _handoff_json(mode, allow, created, **over):
    doc = {"schema": 1, "kind": U.HANDOFF_KIND, "mode": mode, "allow_network": allow,
           "explicit": True, "one_shot": True, "created_utc": _utc(created)}
    doc.update(over)
    return doc


def _put_raw(data_dir, raw):
    path = U.handoff_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw if isinstance(raw, bytes) else raw.encode("utf-8"))
    return path


def _no_claims(data_dir):
    d = Path(data_dir)
    return (not any(d.glob(".update_preference_handoff.claim.*")) and not (d / U.BOOTSTRAP_LOCK_NAME).exists()
            and not any(d.glob("update_preference_bootstrap.lock.stale.*")))


def _fake_prod_backend():
    class ProdBackend:
        test_double = False
        validated_for_production = True
        launches_installer = False

        def __init__(self):
            self.calls = 0

        def would_install(self, *args, **kwargs):
            self.calls += 1
            raise AssertionError("policy module must never call the exit-auto backend itself")
    return ProdBackend()


def _plan(policy, version="1.5.0", purpose="install_prompt"):
    return policy.issue_plan({"version": version, "sha256": "a" * 64, "url": "https://example.invalid/setup.exe"},
                             purpose=purpose, version=version)


# ---------------------------------------------------------------------------
# Policy basics | ZH: 四档、联网独立、启动一次
# ---------------------------------------------------------------------------
def test_four_modes_fresh_default_and_startup_once():
    """ZH: 全新默认仅手动离线；自动档隐含联网；手动档可单独授权仅检查联网；每次冷启动至多一次启动检查且无后台任务。 EN: Fresh default is manual offline; automatic modes imply network; manual can consent only for Check now; at most one startup check per cold start and no background tasks."""
    with tempfile.TemporaryDirectory() as td:
        data = Path(td) / "data"
        p, b, r = _boot(data_dir=data)
        eff = r.effective
        assert eff.mode == "manual" and eff.allow_network is False and eff.reason_code == "manual_default_offline"
        assert eff.startup_check is False and eff.auto_download is False and eff.exit_auto_install is False
        assert eff.shows_manual_offline_badge is True and "仅手动 · 未授权联网" in p.summary().badge_zh
        assert eff.needs_confirmation is False and r.persisted is True and r.changed is True
        assert b.snapshot() == {
            "software_updates/allow_network": "0", "software_updates/mode": "manual",
            "software_updates/policy_schema": "1", "software_updates/policy_updated_utc": _utc(NOW)}
        d = p.claim_startup_check()
        assert d.allowed is False and d.should_check is False and d.reason_code == "manual_mode"
        d_again = p.claim_startup_check()
        assert d_again.allowed is False and d_again.already_checked_this_session is True
        assert p.begin_task("check", "auto") is None and p.begin_task("download", "auto") is None

        # Manual: allow network only for a manual click.
        c = p.set_network(True)
        assert c.ok and c.applied and c.mode == "manual" and c.allow_network is True
        eff = p.effective()
        assert eff.mode == "manual" and eff.allow_network and eff.startup_check is False and eff.auto_download is False
        plan = p.manual_check_plan(source="https://example.invalid/software-catalog.json")
        assert plan.allowed and plan.network_needed and plan.requires_network_consent is False
        assert p.claim_startup_check().reason_code == "already_checked_this_session"

        # A second cold start reads manual online, never auto.
        p2, b2, r2 = _boot(b.snapshot(), data_dir=data)
        assert r2.effective.mode == "manual" and r2.effective.allow_network is True and r2.handoff.status == "no_handoff"
        same = p2.claim_startup_check()
        assert same.allowed is False and same.reason_code == "manual_mode" and same.already_checked_this_session is False
        assert p2.begin_task("check", "auto") is None

        # check_startup: one startup check per cold start, no auto download or exit install.
        c = p2.set_mode("check_startup")
        assert c.ok and c.mode == "check_startup" and c.allow_network is True and c.revoked_tasks == 0
        p3, _, r3 = _boot(b2.snapshot(), data_dir=data)
        eff = r3.effective
        assert eff.mode == "check_startup" and eff.startup_check and not eff.auto_download and not eff.exit_auto_install
        assert r3.persisted and not r3.changed
        d = p3.claim_startup_check()
        assert d.allowed and d.should_check and d.generation == p3.generation()
        assert p3.claim_startup_check().already_checked_this_session is True
        assert p3.auto_download_plan().allowed is False
        assert p3.begin_task("check", "auto") is not None
        # Next cold start (new process/state) checks once again.
        p4, _, r4 = _boot(b2.snapshot(), data_dir=data)
        assert p4.claim_startup_check().allowed is True
        assert p4.claim_startup_check().allowed is False

        # download_ask: auto download allowed but never exit auto.
        c = p4.set_mode("download_ask")
        assert c.mode == "download_ask" and c.allow_network
        eff = p4.effective()
        assert eff.startup_check and eff.auto_download and not eff.exit_auto_install
        assert p4.auto_download_plan().allowed is True
        # Automatic modes ignore a contradictory allow_network=False.
        c = p4.apply_policy("check_startup", False)
        assert c.mode == "check_startup" and c.allow_network is True
        # Lowering to manual keeps manual-only network consent.
        c = p4.set_mode("manual")
        assert c.mode == "manual" and c.allow_network is True and p4.effective().startup_check is False
        return {"modes": ["manual", "check_startup", "download_ask", "update_on_exit"], "fresh": "manual offline", "startup_once": True}


def test_migration_legacy_and_conflicts():
    """ZH: 旧版仅 allow_network：true→check_startup，false→manual，非法/损坏/未知 schema fail-closed；不迁移自动下载/安装，其他设置保留。 EN: Legacy allow_network-only maps true→check_startup and false→manual; invalid/corrupt/unknown schema fail closed; never migrates auto download/install and keeps unrelated settings."""
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        # Legacy authorized -> check_startup only.
        initial = {"software_updates/allow_network": "1", "software_updates/channel": "stable",
                   "software_updates/source": r"C:\local-trusted", "software_updates/skipped": "{\"stable\":\"1.4.0\"}",
                   "theme": "dark", "workspace/zoom": "125"}
        p, b, r = _boot(initial, data_dir=td / "d1")
        eff = r.effective
        assert eff.mode == "check_startup" and eff.allow_network is True
        assert eff.startup_check and not eff.auto_download and not eff.exit_auto_install
        assert r.migration == "legacy_authorized" and eff.reason_code == "legacy_authorized_to_startup"
        snap = b.snapshot()
        assert snap["software_updates/mode"] == "check_startup" and snap["software_updates/allow_network"] == "1"
        assert snap["software_updates/policy_schema"] == "1" and snap["software_updates/policy_updated_utc"] == _utc(NOW)
        assert snap["software_updates/channel"] == "stable" and snap["software_updates/source"] == r"C:\local-trusted"
        assert snap["theme"] == "dark" and snap["workspace/zoom"] == "125"
        assert p.claim_startup_check().allowed is True
        assert p.begin_task("download", "auto") is None and p.auto_download_plan().allowed is False

        # Legacy unauthorized -> manual offline.
        p2, b2, r2 = _boot({"software_updates/allow_network": "0", "theme": "light"}, data_dir=td / "d2")
        assert r2.effective.mode == "manual" and r2.effective.allow_network is False
        assert r2.migration == "legacy_unauthorized" and r2.effective.reason_code == "legacy_unauthorized"
        assert b2.snapshot()["theme"] == "light"
        assert p2.claim_startup_check().allowed is False
        assert p2.manual_check_plan(source="https://example.invalid/c.json").requires_network_consent is True

        # Legacy invalid -> fail closed manual offline, needs confirmation.
        p3, b3, r3 = _boot({"software_updates/allow_network": "maybe"}, data_dir=td / "d3")
        assert r3.effective.mode == "manual" and r3.effective.allow_network is False
        assert r3.needs_confirmation and r3.persisted and b3.snapshot()["software_updates/mode"] == "manual"
        assert p3.claim_startup_check().allowed is False

        # Fresh with other legacy keys but neither mode nor allow_network -> manual offline, other keys kept.
        p4, b4, r4 = _boot({"software_updates/channel": "stable", "theme": "dark"}, data_dir=td / "d4")
        assert r4.effective.mode == "manual" and r4.effective.allow_network is False and r4.migration == "fresh_default"
        assert b4.snapshot()["theme"] == "dark" and b4.snapshot()["software_updates/channel"] == "stable"

        # Stored automatic mode + allow_network=0 -> demoted to manual offline and persisted.
        stored = {"software_updates/mode": "check_startup", "software_updates/allow_network": "0",
                  "software_updates/policy_schema": "1", "software_updates/policy_updated_utc": _utc(NOW - 100)}
        p5, b5, r5 = _boot(stored, data_dir=td / "d5")
        assert r5.effective.mode == "manual" and r5.effective.allow_network is False
        assert r5.migration == "network_off_demoted" and b5.read(U.SETTING_MODE) == "manual"
        assert b5.read(U.SETTING_ALLOW_NETWORK) == "0" and r5.suppress_auto_network is False
        assert p5.claim_startup_check().allowed is False

        # Unknown schema -> manual offline, only network consent lowered, unknown mode/schema preserved, auto paused.
        stored = {"software_updates/mode": "download_ask", "software_updates/allow_network": "1",
                  "software_updates/policy_schema": "2", "software_updates/policy_updated_utc": _utc(NOW - 100)}
        p6, b6, r6 = _boot(stored, data_dir=td / "d6")
        assert r6.effective.mode == "manual" and r6.effective.allow_network is False and r6.needs_confirmation
        assert r6.suppress_auto_network is True and r6.effective.reason_code == "saved_policy_unsupported_schema"
        assert b6.read(U.SETTING_MODE) == "download_ask" and b6.read(U.SETTING_POLICY_SCHEMA) == "2"
        assert b6.read(U.SETTING_ALLOW_NETWORK) == "0" and r6.persisted is False
        assert p6.claim_startup_check().allowed is False and p6.auto_download_plan().allowed is False

        # Missing schema / invalid mode / invalid bool -> fail closed corrupt and rewrite safe values.
        for label, stored in (
            ("missing_schema", {"software_updates/mode": "check_startup", "software_updates/allow_network": "1"}),
            ("invalid_mode", {"software_updates/mode": "turbo", "software_updates/allow_network": "1", "software_updates/policy_schema": "1"}),
            ("invalid_allow", {"software_updates/mode": "manual", "software_updates/allow_network": "wat", "software_updates/policy_schema": "1"}),
            ("partial_schema", {"software_updates/policy_schema": "1"}),
        ):
            pp, bb, rr = _boot(stored, data_dir=td / label)
            assert rr.effective.mode == "manual" and rr.effective.allow_network is False, label
            assert rr.needs_confirmation and rr.effective.reason_code == "saved_policy_corrupt", label
            assert bb.read(U.SETTING_MODE) == "manual" and bb.read(U.SETTING_ALLOW_NETWORK) == "0", label
            assert bb.read(U.SETTING_POLICY_SCHEMA) == "1", label
            assert pp.claim_startup_check().allowed is False, label

        # Manual + network persisted is a valid manual-online policy, never turned into auto.
        stored = {"software_updates/mode": "manual", "software_updates/allow_network": "1",
                  "software_updates/policy_schema": "1", "software_updates/policy_updated_utc": _utc(NOW - 100)}
        p7, b7, r7 = _boot(stored, data_dir=td / "d7")
        assert r7.effective.mode == "manual" and r7.effective.allow_network is True
        assert r7.effective.startup_check is False and r7.effective.reason_code == "manual_online_only"
        assert b7.write_count == 0 and p7.claim_startup_check().allowed is False
        return {"legacy_true": "check_startup", "legacy_false": "manual", "never_auto_download_install": True, "unknown_schema_preserved": True}


def test_network_switch_downgrade_revocation():
    """ZH: 关闭联网/降档撤销后台任务与待安装计划、递增 generation、旧令牌/旧计划失效；再打开只回到仅手动联网；降档保留手动联网。 EN: Revoking network or lowering the mode cancels background tasks, revokes the pending plan, bumps generation and invalidates old tokens/plans; re-enabling yields manual-online; lowering to manual keeps network consent."""
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        data = Path(td) / "data"
        p, b, r = _boot(data_dir=data)
        assert p.set_mode("download_ask").ok
        t_check = p.begin_task("check", "auto")
        t_down = p.begin_task("download", "auto")
        assert t_check is not None and t_down is not None and p.task_current(t_check) and p.task_current(t_down)
        ticket = _plan(p)
        assert ticket is not None and p.is_plan_current(ticket)
        g0 = p.generation()
        c = p.set_network(False)
        assert c.ok and c.applied and c.changed and c.mode == "manual" and c.allow_network is False
        assert c.revoked_tasks == 2 and c.revoked_plan is True and c.generation == g0 + 1
        assert p.generation() == g0 + 1 and not p.task_current(t_check) and not p.task_current(t_down)
        assert p.finish_task(t_check, ok=True) is False and p.finish_task(t_down, ok=True) is False
        assert p.is_plan_current(ticket) is False and p.current_plan() is None
        assert b.snapshot()["software_updates/mode"] == "manual" and b.snapshot()["software_updates/allow_network"] == "0"
        eff = p.effective()
        assert eff.mode == "manual" and eff.allow_network is False and eff.shows_manual_offline_badge
        assert eff.reason_code == "manual_offline" and "仅手动" in eff.reason_zh and "未授权" in eff.reason_zh
        assert p.claim_startup_check().allowed is False and p.auto_download_plan().allowed is False
        assert p.manual_check_plan(source="https://example.invalid/c.json").requires_network_consent is True

        # Re-enable: manual online only; automatic mode never silently returns.
        c = p.set_network(True)
        assert c.ok and c.mode == "manual" and c.allow_network is True and c.generation == g0 + 2
        assert p.effective().mode == "manual" and p.effective().startup_check is False
        assert p.manual_check_plan(source="https://example.invalid/c.json").requires_network_consent is False
        p2, _, r2 = _boot(b.snapshot(), data_dir=data)
        assert r2.effective.mode == "manual" and r2.effective.allow_network is True
        assert p2.claim_startup_check().allowed is False

        # Lowering check_startup -> manual keeps manual-only network.
        p3, b3, _ = _boot(data_dir=td / "d3")
        assert p3.set_mode("check_startup").ok
        t = p3.begin_task("check", "auto")
        ticket = _plan(p3)
        c = p3.set_mode("manual")
        assert c.ok and c.mode == "manual" and c.allow_network is True and c.revoked_tasks == 1 and c.revoked_plan is True
        assert not p3.task_current(t) and not p3.is_plan_current(ticket)
        assert p3.effective().mode == "manual" and p3.effective().allow_network is True
        assert b3.read(U.SETTING_MODE) == "manual" and b3.read(U.SETTING_ALLOW_NETWORK) == "1"

        # Lowering download_ask -> check_startup cancels auto download and revokes plan.
        p4, _, _ = _boot(data_dir=td / "d4")
        assert p4.set_mode("download_ask").ok
        t = p4.begin_task("download", "auto")
        ticket = _plan(p4)
        c = p4.set_mode("check_startup")
        assert c.ok and c.mode == "check_startup" and c.revoked_tasks == 1 and c.revoked_plan is True
        assert not p4.task_current(t) and not p4.is_plan_current(ticket)
        assert p4.auto_download_plan().allowed is False
        return {"network_off_demotes": True, "reenable_manual_only": True, "generation_bound": True}


def test_source_channel_skip_cache_defer_invalidation():
    """ZH: 换源/换通道（含 Beta 降级）、跳过版本、清缓存、稍后均使旧计划/旧下载失效；稍后不改变偏好；退出取消不被误触发。 EN: Source/channel changes (including Beta downgrade), skipping, clearing cache and Later invalidate old plans/downloads; Later keeps preferences; cancelled exit is not triggered."""
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        stub = U.ExitAutoTestDouble()
        p, b, r = _boot(data_dir=td / "d1", rt=_src_rt(), exit_auto_backend=stub, dev_override=True, app_version="1.3.1")
        assert p.set_mode("update_on_exit").ok and p.effective().exit_auto_install is True
        t = p.begin_task("download", "auto")
        ticket = _plan(p, purpose="exit_auto")
        assert t is not None and ticket is not None and ticket.exit_auto_eligible
        g0 = p.generation()
        d = p.note_user_deferred()
        assert d is True and p.current_plan() is None and not p.is_plan_current(ticket)
        assert p.generation() == g0 and p.effective().mode == "update_on_exit"
        assert p.task_current(t) is True  # Later cancels exit auto/plan, not the cached download task here.
        assert p.exit_auto_decision().allowed is False and p.exit_auto_decision().reason_code == "exit_plan_unavailable"

        ticket = _plan(p, purpose="exit_auto")
        v = p.note_version_skipped("1.5.0")
        assert v["revoked_tasks"] == 1 and v["revoked_plan"] is True and not p.task_current(t) and not p.is_plan_current(ticket)
        assert p.generation() == g0 + 1

        t = p.begin_task("download", "auto")
        ticket = _plan(p, purpose="exit_auto")
        c = p.note_cache_cleared()
        assert c["revoked_tasks"] == 1 and c["revoked_plan"] is True and not p.task_current(t) and not p.is_plan_current(ticket)

        t = p.begin_task("download", "auto")
        ticket = _plan(p, purpose="exit_auto")
        s = p.note_source_changed()
        assert s["revoked_tasks"] == 1 and s["revoked_plan"] is True and s["changed"] is False
        assert not p.task_current(t) and not p.is_plan_current(ticket)
        assert p.effective().mode == "update_on_exit"

        # Channel change to Beta downgrades update-on-exit to download_ask and persists, revoking old plan/task.
        t = p.begin_task("download", "auto")
        ticket = _plan(p, purpose="exit_auto")
        b.write_batch({"software_updates/channel": "beta"})
        ch = p.note_channel_changed()
        assert ch["changed"] is True and ch["downgraded_from"] == "update_on_exit"
        assert ch["revoked_tasks"] == 1 and ch["revoked_plan"] is True
        assert p.effective().mode == "download_ask" and p.effective().exit_auto_install is False
        assert b.read(U.SETTING_MODE) == "download_ask" and b.read(U.SETTING_ALLOW_NETWORK) == "1"
        assert not p.is_plan_current(ticket) and not p.task_current(t)
        assert p.issue_plan({"version": "1.5.0"}, purpose="exit_auto") is None

        # Cancelled/aborted exit never auto-installs; dedicated setting-change invalidation clears plan.
        p2, b2, _ = _boot(data_dir=td / "d2", exit_auto_backend=stub, dev_override=True, app_version="1.3.1")
        assert p2.set_mode("update_on_exit").ok
        ticket = _plan(p2, purpose="exit_auto")
        p2.note_exit_cancelled()
        d = p2.exit_auto_decision(U.ExitConditions(exit_cancelled=True))
        assert d.allowed is False and d.reason_code == "exit_cancelled" and p2.is_plan_current(ticket)
        n = p2.note_setting_changed()
        assert n["revoked_plan"] is True and not p2.is_plan_current(ticket) and p2.current_plan() is None
        return {"skip_clears": True, "later_clears_exit_auto": True, "beta_downgrades": True}


# ---------------------------------------------------------------------------
# Exit auto capability/conditions | ZH: 退出自动能力与条件
# ---------------------------------------------------------------------------
def test_exit_auto_capability_matrix():
    """ZH: 退出自动生产默认禁用：需正式安装版、稳定官方通道、GUI、在线、验证版本白名单与已验证生产后端；开发仅允许源码 + 显式开关 + 无安装行为替身，frozen 构建忽略替身。 EN: Update-on-exit is production-disabled by default: requires installed build, official stable, GUI, online, validated version allowlist and validated production backend; dev only allows source + explicit switch + non-installing double; frozen builds ignore the double."""
    installed = _installed_rt()
    prod = _fake_prod_backend()
    stub = U.ExitAutoTestDouble()
    # Default production: no validated versions and no backend.
    c = U.resolve_exit_auto_capability(installed, backend=None, app_version="1.3.1", validated_versions=())
    assert c.available is False and c.reason_code == "no_backend"
    c = U.resolve_exit_auto_capability(installed, backend=prod, app_version="1.3.1", validated_versions=())
    assert c.available is False and c.reason_code == "build_not_validated" and c.enabled_by == ""
    c = U.resolve_exit_auto_capability(installed, backend=prod, app_version="1.3.1", validated_versions={"1.4.0"})
    assert c.available is False and c.reason_code == "build_not_validated"
    c = U.resolve_exit_auto_capability(installed, backend=prod, app_version="1.3.1", validated_versions={"1.3.1"})
    assert c.available is True and c.reason_code == "validated_build" and c.enabled_by == "validated_build" and c.test_double is False
    # Backend not validated -> no production enable.
    bad = _fake_prod_backend(); bad.validated_for_production = False
    c = U.resolve_exit_auto_capability(installed, backend=bad, app_version="1.3.1", validated_versions={"1.3.1"})
    assert c.available is False and c.reason_code == "backend_not_validated"
    # Test double cannot enable frozen/production build even with override/validated version.
    c = U.resolve_exit_auto_capability(installed, backend=stub, app_version="1.3.1", validated_versions={"1.3.1"}, dev_override=True)
    assert c.available is False and c.reason_code == "dev_override_ignored_frozen" and c.test_double is True
    c = U.resolve_exit_auto_capability(installed, backend=stub, app_version="1.3.1", validated_versions={"1.3.1"}, dev_override=False)
    assert c.available is False and c.reason_code == "test_double_not_allowed"
    # Dev test double: only unfrozen source/development runtime + explicit override.
    src = _src_rt()
    c = U.resolve_exit_auto_capability(src, backend=stub, app_version="1.3.1", dev_override=True)
    assert c.available is True and c.reason_code == "dev_test_double" and c.enabled_by == "dev_test_double" and c.test_double is True
    c = U.resolve_exit_auto_capability(src, backend=stub, app_version="1.3.1", dev_override=False)
    assert c.available is False and c.reason_code == "not_frozen_build"
    c = U.resolve_exit_auto_capability(src, backend=prod, app_version="1.3.1", dev_override=True)
    assert c.available is False and c.reason_code == "not_frozen_build"
    # Environment gates.
    for label, rt, code, kwargs in (
        ("windows", _installed_rt(is_windows=False), "unsupported_platform", {}),
        ("cli", _installed_rt(process_kind="cli"), "not_gui_process", {}),
        ("offline", _installed_rt(offline=True), "offline_mode", {}),
        ("source", _src_rt(), "not_frozen_build", {}),
        ("portable", _installed_rt(install_form="portable"), "portable_build", {}),
        ("beta", installed, "beta_channel_not_supported", {"channel": "beta"}),
        ("custom", installed, "custom_source_not_supported", {"source_mode": "custom"}),
    ):
        cc = U.resolve_exit_auto_capability(rt, backend=prod, app_version="1.3.1", validated_versions={"1.3.1"}, **kwargs)
        assert cc.available is False and cc.reason_code == code, (label, cc.reason_code)
    # Double never installs or launches anything.
    assert stub.launches_installer is False and stub.test_double is True and stub.validated_for_production is False
    assert stub.would_install("x") is False and stub.calls and stub.describe()["launches_installer"] is False
    assert prod.calls == 0
    # Policy picks up channel/source from settings each time.
    b = U.MemorySettingsBackend({"software_updates/channel": "beta"})
    p = U.UpdatePolicy(b, runtime=installed, data_dir=r"C:\none", exit_auto_backend=prod, validated_versions={"1.3.1"}, app_version="1.3.1", now_fn=lambda: NOW)
    assert p.exit_auto_capability().reason_code == "beta_channel_not_supported"
    return {"production_default_disabled": True, "validated_build_requires": ["frozen installer", "stable official", "gui online", "validated version", "validated backend"], "dev_double_only": True}


def test_exit_auto_mode_fallback_and_handoff_downgrade():
    """ZH: 能力不足时选择/交接 update_on_exit 一律存为 download_ask 并报告回退；能力可用时仅开发替身；交接中的第四档在正式版降级，不伪装可用。 EN: Selecting/handing off update_on_exit stores download_ask with a fallback reason when unavailable; only the dev double enables it; a mode-4 handoff downgrades in production and never pretends to be available."""
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        p, b, r = _boot(data_dir=td / "d1")
        c = p.set_mode("update_on_exit")
        assert c.ok and c.applied and c.requested_mode == "update_on_exit" and c.mode == "download_ask"
        assert c.allow_network is True and c.downgraded_from == "update_on_exit"
        assert b.read(U.SETTING_MODE) == "download_ask" and b.read(U.SETTING_ALLOW_NETWORK) == "1"
        eff = p.effective()
        assert eff.mode == "download_ask" and eff.exit_auto_requested is False and eff.exit_auto_install is False
        assert eff.exit_auto_capability.available is False and eff.exit_auto_capability.test_double is False
        assert p.issue_plan({"version": "1.5.0"}, purpose="exit_auto") is None
        sumry = p.summary()
        assert sumry.exit_auto_available is False and sumry.exit_auto_reason_code in ("no_backend", "not_frozen_build")
        p2, _, _ = _boot(b.snapshot(), data_dir=td / "d2")
        assert p2.effective().mode == "download_ask"

        # Dev double policy: update_on_exit actually available, but policy never calls the backend itself.
        stub = U.ExitAutoTestDouble()
        pd, bd, rd = _boot(data_dir=td / "dd", rt=_src_rt(), exit_auto_backend=stub, dev_override=True, app_version="1.3.1")
        c = pd.set_mode("update_on_exit")
        assert c.ok and c.mode == "update_on_exit" and c.downgraded_from == "" and c.allow_network
        eff = pd.effective()
        assert eff.exit_auto_install is True and eff.exit_auto_capability.available and eff.exit_auto_capability.enabled_by == "dev_test_double"
        assert pd.issue_plan({"version": "1.5.0"}, purpose="exit_auto") is not None
        assert stub.calls == []

        # Handoff update_on_exit in production installed runtime (no validation) -> stored download_ask.
        data = td / "handoff"
        U.write_update_preference_handoff(data, "update_on_exit", True, created_utc=_utc(NOW - 10))
        ph, bh, rh = _boot(data_dir=data, rt=_installed_rt())
        assert rh.handoff.status == "applied" and rh.handoff.applied is True
        assert rh.handoff.requested_mode == "update_on_exit" and rh.handoff.mode == "download_ask" and rh.handoff.downgraded is True
        assert bh.read(U.SETTING_MODE) == "download_ask" and bh.read(U.SETTING_ALLOW_NETWORK) == "1"
        assert rh.effective.mode == "download_ask" and rh.effective.exit_auto_install is False
        assert rh.handoff.needs_user_confirmation is False and rh.suppress_auto_network is False
        assert not U.handoff_path(data).exists() and _no_claims(data)

        # Same handoff with dev double policy -> applied as update_on_exit.
        # A source/dev runtime is not eligible to consume the installed handoff and leaves it untouched.
        U.write_update_preference_handoff(data, "update_on_exit", True, created_utc=_utc(NOW - 10))
        psrc, _, rsrc = _boot(data_dir=data, rt=_src_rt(), exit_auto_backend=stub, dev_override=True, app_version="1.3.1")
        assert rsrc.handoff.status == "source_build" and rsrc.handoff.applied is False and U.handoff_path(data).exists()
        # A validated installed build with a validated production backend enables mode 4 and consumes it as update_on_exit.
        prod = _fake_prod_backend()
        pd2, bd2, rd2 = _boot(data_dir=data, rt=_installed_rt(), exit_auto_backend=prod, validated_versions={"1.3.1"}, app_version="1.3.1")
        assert rd2.handoff.status == "applied" and rd2.handoff.mode == "update_on_exit" and rd2.handoff.downgraded is False
        assert rd2.effective.exit_auto_install is True and bd2.read(U.SETTING_MODE) == "update_on_exit"
        assert rd2.effective.exit_auto_capability.enabled_by == "validated_build" and prod.calls == 0
        return {"unavailable_to_download_ask": True, "dev_double_only": True, "handoff_downgraded": True}


def test_exit_auto_decision_conditions_and_old_tickets():
    """ZH: 退出自动仅在正常主动退出且计划有效/条件满足时放行一次；忙/不明/设置变化/新实例撤销本次计划；未看到提示/取消退出保留计划；旧确认不能覆盖新计划。 EN: Update-on-exit allows exactly one execution on a normal exit with a valid plan and clear conditions; busy/unknown/settings/new-instance revoke this plan; prompt-not-seen/cancelled exit keep it; old confirmations cannot override a new plan."""
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        stub = U.ExitAutoTestDouble()
        p, b, r = _boot(data_dir=td / "d1", rt=_src_rt(), exit_auto_backend=stub, dev_override=True, app_version="1.3.1")
        assert p.set_mode("update_on_exit").ok
        ticket = _plan(p, purpose="exit_auto")
        assert ticket is not None and p.current_plan()["ticket"].token_id == ticket.token_id
        # Happy path: once, then refused.
        d = p.exit_auto_decision()
        assert d.allowed is True and d.reason_code == "exit_auto_allowed" and d.version == "1.5.0"
        assert d.ticket is not None and d.identity["version"] == "1.5.0" and d.exit_auto_claimed is True
        assert p.exit_auto_started(d) is True and p.exit_auto_started(d) is False
        assert stub.calls == [] and stub.launches_installer is False
        again = p.exit_auto_decision()
        assert again.allowed is False and again.reason_code == "exit_auto_already_consumed"

        def fresh_plan():
            return _plan(p, purpose="exit_auto")

        # Blocking conditions revoke this exit plan.
        for label, cond, code in (
            ("recording", U.ExitConditions(recording=True), "exit_busy_or_unknown"),
            ("acquisition", U.ExitConditions(acquisition_active=True), "exit_busy_or_unknown"),
            ("firmware", U.ExitConditions(firmware_busy=True), "exit_busy_or_unknown"),
            ("save", U.ExitConditions(save_pending=True), "exit_busy_or_unknown"),
            ("unconfirmed_stop", U.ExitConditions(unconfirmed_stop=True), "exit_busy_or_unknown"),
            ("unsaved", U.ExitConditions(unsaved_work=True), "exit_busy_or_unknown"),
            ("instances", U.ExitConditions(other_instances=1), "exit_busy_or_unknown"),
            ("unknown_state", U.ExitConditions(instance_state_known=False), "exit_busy_or_unknown"),
            ("settings", U.ExitConditions(setting_changed=True), "exit_busy_or_unknown"),
            ("verify", U.ExitConditions(plan_validation_failed=True), "exit_busy_or_unknown"),
            ("skip", U.ExitConditions(skip_this_time=True), "exit_auto_skipped_this_time"),
        ):
            assert fresh_plan() is not None, label
            d = p.exit_auto_decision(cond)
            assert d.allowed is False and d.reason_code == code and d.revoked_plan is True, (label, d.reason_code, d.revoked_plan)
            assert p.current_plan() is None, label
            assert p.exit_auto_decision().reason_code == "exit_plan_unavailable", label

        # Non-triggering conditions keep the pending plan for a later normal exit.
        for label, cond, code in (
            ("prompt_not_seen", U.ExitConditions(prompt_not_seen=True), "exit_prompt_not_seen"),
            ("exit_cancelled", U.ExitConditions(exit_cancelled=True), "exit_cancelled"),
            ("system_shutdown", U.ExitConditions(system_shutdown=True), "not_normal_user_exit"),
            ("external_close", U.ExitConditions(external_close_request=True), "not_normal_user_exit"),
            ("upgrade_handoff", U.ExitConditions(upgrade_handoff=True), "not_normal_user_exit"),
            ("logoff", U.ExitConditions(logoff=True), "not_normal_user_exit"),
            ("hidden", U.ExitConditions(hidden_background=True), "not_normal_user_exit"),
            ("test_exit", U.ExitConditions(test_exit=True), "not_normal_user_exit"),
            ("not_user", U.ExitConditions(user_initiated_normal_exit=False), "not_normal_user_exit"),
        ):
            assert fresh_plan() is not None, label
            d = p.exit_auto_decision(cond)
            assert d.allowed is False and d.reason_code == code and d.revoked_plan is False, (label, d.reason_code, d.revoked_plan)
            assert p.current_plan() is not None, label
            # A later normal exit can still execute the kept plan once.
            d2 = p.exit_auto_decision()
            assert d2.allowed is True, label
            assert p.exit_auto_decision().allowed is False, label

        # Old decision/confirmation cannot override a newer plan or generation.
        assert fresh_plan() is not None
        old = p.exit_auto_decision()
        assert old.allowed is True
        p.note_setting_changed()
        new_ticket = fresh_plan()
        assert new_ticket is not None
        assert p.exit_auto_started(old) is False
        # A new plan resets the one-shot claim; an old ticket stays invalid.
        assert p.current_plan()["ticket"].token_id == new_ticket.token_id
        d_new = p.exit_auto_decision()
        assert d_new.allowed is True and d_new.ticket.token_id == new_ticket.token_id

        # Capability unavailability / network revocation revokes plan.
        p2, b2, _ = _boot(data_dir=td / "d2", rt=_src_rt(), exit_auto_backend=stub, dev_override=True, app_version="1.3.1")
        assert p2.set_mode("update_on_exit").ok and fresh_plan_ok(p2)
        c = p2.set_network(False)
        assert c.mode == "manual" and c.allow_network is False
        assert p2.exit_auto_decision().allowed is False and p2.current_plan() is None
        # No STOP / capture handling in policy module.
        src = (SRC / "arrayreader" / "update_policy.py").read_text(encoding="utf-8")
        assert "from .engine" not in src and "mainwindow" not in src and "STOP" not in src and stub.calls == []
        return {"blocking_revokes": 11, "non_triggering_keeps": 9, "single_execution": True, "old_ticket_rejected": True}


def fresh_plan_ok(policy):
    """ZH: 为测试快速登记退出自动计划。 EN: Quickly register an exit-auto plan for tests."""
    return policy.issue_plan({"version": "1.5.0"}, purpose="exit_auto") is not None


def test_manual_check_plan_and_offline_runtime():
    """ZH: 手动检查：远程未授权先征得同意；已授权不追问；本地受信任目录离线可用；HTTP 拒绝；完全离线模式不访问远程。 EN: Manual check: unauthorised remote asks first; authorised remote does not; local trusted folder works offline; HTTP is refused; full offline mode blocks remote."""
    with tempfile.TemporaryDirectory() as td:
        p, b, _ = _boot(data_dir=Path(td) / "d1")
        plan = p.manual_check_plan(source="https://example.invalid/catalog.json")
        assert plan.allowed and plan.network_needed and plan.requires_network_consent and plan.reason_code == "manual_check_consent_required"
        plan = p.manual_check_plan(source=r"C:\trusted-local\catalog.json")
        assert plan.allowed and plan.network_needed is False and plan.requires_network_consent is False and plan.reason_code == "manual_check_local"
        plan = p.manual_check_plan(source="http://example.invalid/catalog.json")
        assert plan.allowed is False and plan.reason_code == "insecure_source"
        p.set_network(True)
        plan = p.manual_check_plan(source="https://example.invalid/catalog.json")
        assert plan.allowed and plan.network_needed and plan.requires_network_consent is False and plan.reason_code == "manual_check_authorized"
        assert U.is_remote_source("https://x") and U.is_remote_source("HTTP://x") and not U.is_remote_source(r"C:\x") and not U.is_remote_source("")

        # Authorised auto mode never needs a manual consent prompt.
        p.set_mode("check_startup")
        assert p.manual_check_plan(source="https://example.invalid/c.json").requires_network_consent is False

        # Offline runtime: no remote manual check, local folder still works; auto mode never loads network.
        data = Path(td) / "offline"
        U.write_update_preference_handoff(data, "download_ask", True, created_utc=_utc(NOW - 10))
        po, bo, ro = _boot(data_dir=data, rt=_installed_rt(offline=True))
        assert ro.handoff.status == "applied" and ro.effective.mode == "download_ask" and ro.effective.allow_network is True
        assert ro.effective.network_available_now is False and ro.suppress_auto_network is False
        d_off = po.claim_startup_check()
        assert d_off.allowed is False and d_off.reason_code == "offline_mode"
        assert po.auto_download_plan().allowed is False and po.auto_download_plan().reason_code == "offline_mode"
        plan = po.manual_check_plan(source="https://example.invalid/c.json")
        assert plan.allowed is False and plan.reason_code == "offline_mode"
        plan = po.manual_check_plan(source=r"C:\trusted-local\c.json")
        assert plan.allowed and plan.requires_network_consent is False
        assert po.begin_task("check", "auto") is None
        return {"manual_consent": True, "local_offline": True, "offline_blocks_remote": True}


def test_auto_download_defer_busy_and_recovery():
    """ZH: 录制或高负载采集只推迟自动下载，不停止采集；恢复后继续；轻采集/固件忙不推迟；手动/检查启动档不自动下载。 EN: Recording or high-load acquisition only defers auto-download and never stops capture; recovery resumes; light acquisition/firmware busy do not defer; manual/check-startup never auto-download."""
    with tempfile.TemporaryDirectory() as td:
        p, b, _ = _boot(data_dir=Path(td) / "d1")
        assert p.auto_download_plan().allowed is False
        assert p.set_mode("check_startup").ok and p.auto_download_plan().allowed is False
        assert p.set_mode("download_ask").ok
        busy = U.CaptureBusyState(recording=True, acquisition_active=True)
        plan = p.auto_download_plan(busy)
        assert plan.allowed is False and plan.deferred is True and plan.reason_code == "deferred_recording"
        assert busy.recording is True and busy.acquisition_active is True  # policy never mutates capture state
        plan = p.auto_download_plan(U.CaptureBusyState(high_load_acquisition=True, acquisition_active=True))
        assert plan.allowed is False and plan.deferred is True and plan.reason_code == "deferred_high_load"
        assert p.begin_task("download", "auto", busy=busy) is None
        assert p.auto_download_plan(U.CaptureBusyState(acquisition_active=True)).allowed is True
        assert p.auto_download_plan(U.CaptureBusyState(firmware_busy=True)).allowed is True
        t = p.begin_task("download", "auto", busy=U.CaptureBusyState())
        assert t is not None and p.task_current(t)
        assert p.auto_download_plan().allowed is True
        src = (SRC / "arrayreader" / "update_policy.py").read_text(encoding="utf-8")
        assert ".engine" not in src and "stop_capture" not in src and "STOP" not in src
        return {"deferred_recording": True, "deferred_high_load": True, "recovery_allowed": True, "capture_untouched": True}


# ---------------------------------------------------------------------------
# Handoff security | ZH: 一次性交接安全
# ---------------------------------------------------------------------------
def test_handoff_apply_and_one_shot():
    """ZH: 正式安装版 GUI 原子消费白名单交接：应用四档、移除源文件/claim、只消费一次；保留字段与创建时间；二进/全新默认不写。 EN: Installed GUI atomically consumes a whitelisted handoff: applies modes, removes source/claim, consumes once, keeps fields/created_utc; fresh default never writes."""
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        for mode, allow in (("manual", False), ("manual", True), ("check_startup", True), ("download_ask", True)):
            data = td / ("h_" + mode + ("_on" if allow else "_off"))
            U.write_update_preference_handoff(data, mode, allow, created_utc=_utc(NOW - 30))
            p, b, r = _boot(data_dir=data, rt=_installed_rt())
            assert r.handoff.status == "applied" and r.handoff.applied and r.handoff.claimed, mode
            assert r.handoff.mode == mode and r.handoff.allow_network is allow and r.handoff.downgraded is False
            assert r.handoff.created_utc == _utc(NOW - 30) and r.persisted and r.changed
            assert r.effective.mode == mode and r.effective.allow_network is allow
            assert b.read(U.SETTING_MODE) == mode and b.read(U.SETTING_ALLOW_NETWORK) == ("1" if allow else "0")
            assert b.read(U.SETTING_POLICY_UPDATED) == _utc(NOW - 30)
            assert r.effective.startup_check is (mode in U.AUTO_CHECK_MODES and allow)
            assert r.effective.auto_download is (mode in U.AUTO_DOWNLOAD_MODES and allow)
            assert r.effective.exit_auto_install is False
            assert not U.handoff_path(data).exists() and _no_claims(data)
            # Second launch: no handoff, no change, no duplicate apply.
            p2, b2, r2 = _boot(b.snapshot(), data_dir=data, rt=_installed_rt())
            assert r2.handoff.status == "no_handoff" and r2.handoff.applied is False and r2.changed is False and r2.persisted
            assert r2.effective.mode == mode and r2.effective.allow_network is allow and b2.write_count == 0
            # Startup permission follows the mode; download_ask allows auto download, check_startup does not.
            d = p2.claim_startup_check()
            assert d.allowed is (mode in U.AUTO_CHECK_MODES)
            if mode == "download_ask":
                assert p2.auto_download_plan().allowed is True
                t = p2.begin_task("download", "auto")
                assert t is not None
        # Handoff file must contain exactly the seven whitelist fields in canonical order.
        data = td / "exact"
        U.write_update_preference_handoff(data, "check_startup", True, created_utc=_utc(NOW - 1))
        raw = U.handoff_path(data).read_text(encoding="utf-8")
        doc = json.loads(raw)
        assert list(doc.keys()) == list(U.HANDOFF_KEYS)
        assert set(doc) == {"schema", "kind", "mode", "allow_network", "explicit", "one_shot", "created_utc"}
        assert doc["schema"] == 1 and doc["kind"] == U.HANDOFF_KIND and doc["explicit"] is True and doc["one_shot"] is True
        assert not raw.startswith("\ufeff") and "\n" not in raw
        # Fresh install never writes a handoff; reader/helper is read-only.
        p3, b3, r3 = _boot(data_dir=td / "fresh", rt=_installed_rt())
        assert r3.handoff.status == "no_handoff" and not U.handoff_path(td / "fresh").exists()
        U.write_update_preference_handoff(td / "peek", "manual", True, created_utc=_utc(NOW - 1))
        peek, status, _ = U.read_update_preference_handoff(td / "peek")
        assert status == "" and peek["mode"] == "manual" and U.handoff_path(td / "peek").exists()
        # Orphan claim from a crashed process (source absent) is recovered under the bootstrap lock and consumed safely.
        orphan = td / "orphan_claim"
        orphan.mkdir(parents=True, exist_ok=True)
        orphan_doc = _handoff_json("download_ask", True, NOW - 5)
        (orphan / (U.CLAIM_PREFIX + "12345.orphan" + U.CLAIM_SUFFIX)).write_text(json.dumps(orphan_doc), encoding="utf-8")
        po, bo, ro = _boot(data_dir=orphan, rt=_installed_rt())
        assert ro.handoff.status == "applied" and ro.effective.mode == "download_ask"
        assert bo.read(U.SETTING_MODE) == "download_ask" and not U.handoff_path(orphan).exists() and _no_claims(orphan)
        # ARRAYREADER_APP_DATA_DIR override resolves the same path.
        with mock.patch.dict(os.environ, {U.APP_DATA_DIR_ENV: str(td / "envdata")}):
            assert U.default_app_data_dir() == td / "envdata" and U.handoff_path() == td / "envdata" / U.HANDOFF_NAME
        return {"applied_modes": 4, "one_shot": True, "exact_fields": list(U.HANDOFF_KEYS)}


def test_handoff_rejections_fail_closed():
    """ZH: 损坏/额外字段/未知版本/未知 kind/mode/非显式/非一次性/未来/陈旧/超大交接全部拒绝：不提高授权、不写偏好、不自动联网、移除文件；旧偏好晚于交接时保留旧偏好且不暂停。 EN: Corrupt/extra/unknown-version/kind/mode/non-explicit/non-one-shot/future/stale/oversized handoffs are all rejected: no raised auth, no preference write, no automatic network, file removed; a handoff older than saved prefs is rejected without suspending them."""
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        good = _handoff_json("check_startup", True, NOW - 5)
        malformed = "{not json"
        duplicate = ('{"schema":1,"schema":1,"kind":"arrayreader.update.preference_handoff","mode":"check_startup",'
                     '"allow_network":true,"explicit":true,"one_shot":true,"created_utc":"' + _utc(NOW - 5) + '"}')
        cases = [
            ("malformed", malformed, "corrupt"),
            ("empty", "", "corrupt"),
            ("root_array", "[]", "corrupt"),
            ("duplicate_keys", duplicate, "corrupt"),
            ("extra_url", json.dumps(_handoff_json("check_startup", True, NOW - 5, url="https://evil.invalid/x")), "unexpected_fields"),
            ("extra_source", json.dumps(_handoff_json("check_startup", True, NOW - 5, source="https://evil.invalid/src")), "unexpected_fields"),
            ("extra_command", json.dumps(_handoff_json("check_startup", True, NOW - 5, command="calc.exe")), "unexpected_fields"),
            ("extra_secret", json.dumps(_handoff_json("check_startup", True, NOW - 5, secret="evil-token")), "unexpected_fields"),
            ("unknown_schema", json.dumps(_handoff_json("check_startup", True, NOW - 5, schema=2)), "unknown_schema"),
            ("unknown_kind", json.dumps(_handoff_json("check_startup", True, NOW - 5, kind="arrayreader.update.close")), "unknown_kind"),
            ("unknown_mode", json.dumps(_handoff_json("turbo", True, NOW - 5)), "unknown_mode"),
            ("schema_string", json.dumps(_handoff_json("check_startup", True, NOW - 5, schema="1")), "bad_schema"),
            ("allow_string", json.dumps(_handoff_json("check_startup", True, NOW - 5, allow_network="true")), "bad_types"),
            ("explicit_false", json.dumps(_handoff_json("check_startup", True, NOW - 5, explicit=False)), "explicit_required"),
            ("one_shot_false", json.dumps(_handoff_json("check_startup", True, NOW - 5, one_shot=False)), "one_shot_required"),
            ("missing_field", json.dumps({k: v for k, v in good.items() if k != "created_utc"}), "incomplete"),
            ("bad_created", json.dumps(_handoff_json("check_startup", True, NOW - 5, created_utc="2026-01-01 00:00:00")), "bad_created_utc"),
            ("auto_without_network", json.dumps(_handoff_json("check_startup", False, NOW - 5)), "invalid_invariants"),
            ("future_dated", json.dumps(_handoff_json("check_startup", True, NOW + 3600)), "future_dated"),
            ("stale", json.dumps(_handoff_json("check_startup", True, NOW - U.HANDOFF_TTL_SECONDS - 60)), "stale"),
            ("oversized", " " * (U.HANDOFF_MAX_BYTES + 64), "corrupt"),
        ]
        rows = []
        for label, raw, expected in cases:
            data = td / label
            _put_raw(data, raw)
            p, b, r = _boot(data_dir=data, rt=_installed_rt())
            assert r.handoff.status == expected, (label, r.handoff.status, r.handoff.detail)
            assert r.handoff.applied is False and r.handoff.claimed is True, label
            assert r.suppress_auto_network is True and r.needs_confirmation is True, (label, r.suppress_auto_network, r.needs_confirmation)
            assert r.effective.mode == "manual" and r.effective.allow_network is False, label
            assert b.read(U.SETTING_MODE) == "manual" and b.read(U.SETTING_ALLOW_NETWORK) == "0", label
            assert r.persisted is True, label
            assert not U.handoff_path(data).exists() and _no_claims(data), label
            serial = json.dumps(b.snapshot())
            assert "evil" not in serial and "calc.exe" not in serial and "secret" not in serial, label
            assert p.claim_startup_check().allowed is False, label
            assert p.auto_download_plan().allowed is False, label
            assert p.manual_check_plan(source="https://example.invalid/c.json").requires_network_consent is True, label
            rows.append({"case": label, "status": r.handoff.status})
            # Next launch without the bad file looks normal (fresh default / no pause).
            p2, _, r2 = _boot(data_dir=data, rt=_installed_rt())
            assert r2.handoff.status == "no_handoff" and r2.suppress_auto_network is False, label

        # Corrupt handoff does not raise auth even when a prior stored check_startup exists; it pauses auto for this launch only.
        data = td / "existing_auto"
        saved = {"software_updates/mode": "check_startup", "software_updates/allow_network": "1",
                 "software_updates/policy_schema": "1", "software_updates/policy_updated_utc": _utc(NOW - 500)}
        _put_raw(data, "{broken")
        p3, b3, r3 = _boot(saved, data_dir=data, rt=_installed_rt())
        assert r3.handoff.status == "corrupt" and r3.suppress_auto_network is True and r3.needs_confirmation is True
        assert r3.effective.mode == "check_startup" and r3.effective.allow_network is True
        assert b3.read(U.SETTING_MODE) == "check_startup" and b3.read(U.SETTING_ALLOW_NETWORK) == "1"
        assert p3.claim_startup_check().allowed is False and p3.auto_download_plan().allowed is False
        p4, _, r4 = _boot(b3.snapshot(), data_dir=data, rt=_installed_rt())
        assert r4.handoff.status == "no_handoff" and r4.suppress_auto_network is False
        assert p4.claim_startup_check().allowed is True

        # Handoff older than saved preferences is discarded without touching or pausing the newer saved policy.
        data = td / "older_than_saved"
        saved = {"software_updates/mode": "check_startup", "software_updates/allow_network": "1",
                 "software_updates/policy_schema": "1", "software_updates/policy_updated_utc": _utc(NOW - 100)}
        U.write_update_preference_handoff(data, "download_ask", True, created_utc=_utc(NOW - 500))
        p5, b5, r5 = _boot(saved, data_dir=data, rt=_installed_rt())
        assert r5.handoff.status == "older_than_saved_preferences" and r5.handoff.applied is False
        assert r5.suppress_auto_network is False and r5.needs_confirmation is False
        assert r5.effective.mode == "check_startup" and b5.read(U.SETTING_MODE) == "check_startup"
        assert not U.handoff_path(data).exists() and _no_claims(data)
        p5b, _, _ = _boot(b5.snapshot(), data_dir=data, rt=_installed_rt())
        # The first bootstrap above did not consume the saved state; a new process still allows startup check.
        assert p5b.claim_startup_check().allowed is True
        return {"rejected": len(cases), "rows": rows, "older_than_saved_kept": True, "saved_auto_paused_once": True}


def test_handoff_write_failure_permission_and_qt_backend():
    """ZH: 交接设置写入失败/claim 权限冲突不应用、不移交授权、暂停本轮自动联网；策略写失败不扩大授权；Qt QSettings 适配 sync/status/回读/回滚；真实 QSettings 往返。 EN: Handoff persistence failure / claim permission conflict apply nothing and pause auto network; policy write failure never expands authorisation; Qt QSettings adapter checks sync/status/read-back/rollback; real QSettings round-trip."""
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        # Handoff persist failure from fresh default.
        data = td / "d1"
        U.write_update_preference_handoff(data, "check_startup", True, created_utc=_utc(NOW - 10))
        b = U.MemorySettingsBackend(fail_writes=True)
        p = U.UpdatePolicy(b, runtime=_installed_rt(), data_dir=data, now_fn=lambda: NOW)
        r = p.bootstrap()
        assert r.handoff.status == "settings_write_failed" and r.handoff.applied is False and r.handoff.claimed is True
        assert r.persisted is False and r.persist_error and r.suppress_auto_network is True and r.needs_confirmation is True
        assert r.effective.mode == "manual" and r.effective.allow_network is False
        assert b.read(U.SETTING_MODE, "") == "" and not U.handoff_path(data).exists() and _no_claims(data)
        assert p.claim_startup_check().allowed is False and p.auto_download_plan().allowed is False
        b.fail_writes = False
        p2, b2, r2 = _boot(data_dir=data, rt=_installed_rt())
        assert r2.handoff.status == "no_handoff" and r2.effective.mode == "manual" and r2.suppress_auto_network is False
        assert b2.read(U.SETTING_MODE) == "manual"

        # Handoff persist failure over an existing auto policy: old policy stays, but auto pauses for this launch only.
        data = td / "d2"
        U.write_update_preference_handoff(data, "download_ask", True, created_utc=_utc(NOW - 10))
        initial = {"software_updates/mode": "check_startup", "software_updates/allow_network": "1",
                   "software_updates/policy_schema": "1", "software_updates/policy_updated_utc": _utc(NOW - 100)}
        b = U.MemorySettingsBackend(initial, fail_writes=True)
        p = U.UpdatePolicy(b, runtime=_installed_rt(), data_dir=data, now_fn=lambda: NOW)
        r = p.bootstrap()
        assert r.handoff.status == "settings_write_failed" and r.suppress_auto_network is True
        assert r.effective.mode == "check_startup" and r.effective.allow_network is True and r.effective.network_available_now is False
        assert r.effective.reason_code == "handoff_rejected"
        assert p.claim_startup_check().allowed is False
        assert b.read(U.SETTING_MODE) == "check_startup" and b.read(U.SETTING_ALLOW_NETWORK) == "1"
        assert not U.handoff_path(data).exists()
        p_ok, _, r_ok = _boot(initial, data_dir=data, rt=_installed_rt())
        assert r_ok.handoff.status == "no_handoff" and r_ok.suppress_auto_network is False
        assert p_ok.claim_startup_check().allowed is True

        # claim permission conflict: file stays, no consumption, auto paused and confirmation requested.
        data = td / "perm"
        U.write_update_preference_handoff(data, "check_startup", True, created_utc=_utc(NOW - 10))
        p3, b3, _ = _boot(data_dir=td / "d3")
        with mock.patch.object(U.os, "rename", side_effect=PermissionError("denied")):
            p3 = U.UpdatePolicy(b3, runtime=_installed_rt(), data_dir=data, now_fn=lambda: NOW)
            r3 = p3.bootstrap()
        assert r3.handoff.status == "claim_denied" and r3.handoff.applied is False and r3.suppress_auto_network is True
        assert r3.needs_confirmation is True and U.handoff_path(data).exists()
        assert r3.effective.mode == "manual" and r3.effective.allow_network is False
        assert b3.read(U.SETTING_MODE) == "manual" and p3.claim_startup_check().allowed is False
        # User confirms in Preferences -> saved prefs newer than the leftover handoff; next launch discards it safely.
        p3.set_network(True)
        p4, b4, r4 = _boot(b3.snapshot(), data_dir=data, rt=_installed_rt())
        assert r4.handoff.status == "older_than_saved_preferences" and r4.handoff.applied is False
        assert r4.suppress_auto_network is False and r4.effective.mode == "manual" and r4.effective.allow_network is True
        assert r4.needs_confirmation is False and not U.handoff_path(data).exists()

        # Policy change write failure: expansion never applies; restrictive target applies only in-session.
        p5, b5, _ = _boot(data_dir=td / "d5")
        b5.fail_writes = True
        c = p5.apply_policy("check_startup", False)
        assert c.ok is False and c.applied is False and c.changed is False and c.persist_error
        assert c.mode == "manual" and c.allow_network is False and c.generation > 0
        assert b5.read(U.SETTING_MODE) == "manual" and b5.read(U.SETTING_ALLOW_NETWORK) == "0"
        assert p5.effective().mode == "manual" and p5.effective().allow_network is False and p5.effective().network_available_now is False
        assert p5.needs_confirmation() is True
        c = p5.set_network(True)
        assert c.ok is False and c.applied is False and c.allow_network is False  # never expands on failed persist
        assert p5.effective().allow_network is False

        # Restrictive failure (network off) applies safer manual-offline for this session; retry after disk recovers persists.
        b5.fail_writes = False
        assert p5.set_mode("check_startup").ok and p5.effective().allow_network is True
        b5.fail_writes = True
        c = p5.set_network(False)
        assert c.ok is False and c.applied is True and c.changed is True and c.mode == "manual" and c.allow_network is False
        assert p5.effective().mode == "manual" and p5.effective().allow_network is False and p5.effective().startup_check is False
        assert b5.read(U.SETTING_MODE) == "check_startup" and b5.read(U.SETTING_ALLOW_NETWORK) == "1"  # old persisted state remains (documented risk)
        b5.fail_writes = False
        c = p5.set_network(False)  # same safer target retried; snapshot needs_confirmation so it persists now
        assert c.ok is True and c.applied is True and c.mode == "manual" and c.allow_network is False
        assert b5.read(U.SETTING_MODE) == "manual" and b5.read(U.SETTING_ALLOW_NETWORK) == "0"
        assert p5.needs_confirmation() is False and p5.effective().network_available_now is False

        # Real QSettings round-trip in an isolated INI.
        ini = td / "settings.ini"
        qs = QSettings(str(ini), QSettings.IniFormat)
        qb = U.QtSettingsBackend(qs)
        pq = U.UpdatePolicy(qb, runtime=_installed_rt(), data_dir=td / "dq", now_fn=lambda: NOW)
        rq = pq.bootstrap()
        assert rq.persisted and qb.read(U.SETTING_MODE) == "manual" and qb.read(U.SETTING_ALLOW_NETWORK) == "0"
        cq = pq.set_mode("download_ask")
        assert cq.ok and qb.read(U.SETTING_MODE) == "download_ask" and qb.read(U.SETTING_ALLOW_NETWORK) == "1"
        assert qs.status() == QSettings.NoError
        qs.sync()
        qs2 = QSettings(str(ini), QSettings.IniFormat)
        assert str(qs2.value(U.SETTING_MODE)) == "download_ask" and str(qs2.value(U.SETTING_POLICY_SCHEMA)) == "1"
        # Qt adapter rollback on failing sync.
        class FailingQSettings:
            NoError = 0
            def __init__(self):
                self.data = {U.SETTING_MODE: "manual", U.SETTING_ALLOW_NETWORK: "0"}
            def value(self, key, default=""):
                return self.data.get(key, default)
            def contains(self, key):
                return key in self.data
            def setValue(self, key, value):
                self.data[key] = value
            def remove(self, key):
                self.data.pop(key, None)
            def sync(self):
                raise RuntimeError("disk full")
            def status(self):
                return 0
        fq = FailingQSettings()
        fb = U.QtSettingsBackend(fq)
        ok, err = fb.write_batch({U.SETTING_MODE: "check_startup", U.SETTING_ALLOW_NETWORK: "1"})
        assert ok is False and "qsettings" in err and fb.write_count == 0
        assert fq.data.get(U.SETTING_MODE) == "manual" and fq.data.get(U.SETTING_ALLOW_NETWORK) == "0"
        # Invalid QSettings path (a directory) must fail, not silently succeed.
        bad_dir = td / "bad_dir"
        bad_dir.mkdir()
        bad_qs = QSettings(str(bad_dir), QSettings.IniFormat)
        ok_bad, err_bad = U.QtSettingsBackend(bad_qs).write_batch({U.SETTING_MODE: "check_startup", U.SETTING_ALLOW_NETWORK: "1"})
        assert ok_bad is False and err_bad
        return {"handoff_write_failure": "fail_closed", "permission_claim": "left_for_owner", "qt_roundtrip": True, "qt_rollback": True}


def test_handoff_runtime_eligibility_and_other_instances():
    """ZH: 源码/便携/CLI/自检/辅助/其他安装实例/身份不明/非 Windows 不消费也不删除交接；离线 GUI 可消费但绝不自动联网。 EN: Source/portable/CLI/self-check/helper/other-install/unknown-identity/non-Windows never consume or delete the handoff; offline GUI may consume preferences but never auto-networks."""
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        cases = [
            ("source", _src_rt(), "source_build"),
            ("portable", _installed_rt(install_form="portable"), "portable_build"),
            ("cli", _installed_rt(process_kind="cli"), "not_gui_process"),
            ("self_check", _installed_rt(process_kind="self_check"), "not_gui_process"),
            ("helper", _installed_rt(process_kind="helper"), "not_gui_process"),
            ("other_install", _installed_rt(install_dir=r"C:\Apps\Other", registered_install_dir=r"C:\Apps\Main"), "other_install_instance"),
            ("identity_unknown", _installed_rt(registered_install_dir=""), "install_identity_unavailable"),
            ("non_windows", _installed_rt(is_windows=False), "unsupported_platform"),
        ]
        for label, rt, expected in cases:
            data = td / label
            U.write_update_preference_handoff(data, "check_startup", True, created_utc=_utc(NOW - 10))
            p, b, r = _boot(data_dir=data, rt=rt)
            assert r.handoff.status == expected, (label, r.handoff.status)
            assert r.handoff.applied is False and r.handoff.claimed is False, label
            assert U.handoff_path(data).exists() and U.handoff_path(data).read_text(encoding="utf-8"), label
            assert _no_claims(data) and r.suppress_auto_network is False, label
            assert r.effective.mode == "manual" and r.effective.allow_network is False, label
            assert not b.contains(U.SETTING_MODE) and not b.contains(U.SETTING_ALLOW_NETWORK), label
            assert r.persisted is False and p.claim_startup_check().allowed is False, label
        # After the intended installed instance starts, the untouched handoff is consumed once.
        data = td / "source"
        p2, b2, r2 = _boot(data_dir=data, rt=_installed_rt())
        assert r2.handoff.status == "applied" and r2.handoff.mode == "check_startup" and not U.handoff_path(data).exists()
        # A second installed instance with a different registered folder is refused.
        U.write_update_preference_handoff(data, "download_ask", True, created_utc=_utc(NOW - 10))
        p3, _, r3 = _boot(data_dir=data, rt=_installed_rt(install_dir=r"C:\Apps\Other", registered_install_dir=r"C:\Apps\Main"))
        assert r3.handoff.status == "other_install_instance" and U.handoff_path(data).exists()
        # Compatibility note: source/portable never remove the handoff even when they would be otherwise eligible-like.
        assert _no_claims(data)
        return {"left_untouched": [c[0] for c in cases], "intended_installed_consumes": True}


def test_two_process_handoff_race_and_exit_lease():
    """ZH: 两个真实进程竞争同一交接：仅一个 applied，另一个 no_handoff；偏好只写一次；退出自动租约同样只允许一个持有者，他人 nonce 不能释放。 EN: Two real processes racing for one handoff: exactly one applied and one no_handoff; preferences written once; the exit-auto lease allows one holder and another nonce cannot release it."""
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        child = td / "race_child.py"
        child.write_text(r'''
import json, os, sys, time
sys.path.insert(0, sys.argv[1])
from arrayreader import update_policy as U
mode = sys.argv[2]
mode = sys.argv[3]
start_at = float(sys.argv[2])
if mode == "handoff":
    settings, install, data = sys.argv[4], sys.argv[5], sys.argv[6]
    while time.time() < start_at:
        time.sleep(0.001)
    rt = U.RuntimeContext(frozen=True, install_form="installer", install_dir=install, registered_install_dir=install, process_kind="gui", is_windows=True)
    p = U.UpdatePolicy(U.JsonSettingsBackend(settings), runtime=rt, data_dir=data, now_fn=time.time)
    r = p.bootstrap()
    print("RESULT:" + json.dumps({"status": r.handoff.status, "applied": r.handoff.applied, "mode": r.effective.mode, "allow": r.effective.allow_network}))
else:
    data = sys.argv[4]
    while time.time() < start_at:
        time.sleep(0.001)
    lease = U.ExitAutoLease(data, ttl=120, now_fn=time.time)
    res = lease.acquire(pid=os.getpid())
    print("RESULT:" + json.dumps({"acquired": res.acquired, "reason": res.reason_code, "nonce": res.holder_nonce}))
    time.sleep(0.35)
    if res.acquired:
        lease.release(res.holder_nonce)
''', encoding="utf-8")
        env = dict(os.environ)
        env["PYTHONUTF8"] = "1"
        env.pop("ARRAYREADER_OFFLINE", None)

        def run_pair(args):
            start_at = time.time() + 0.6
            procs = [subprocess.Popen([sys.executable, "-B", str(child), str(SRC), str(start_at)] + [str(a) for a in args],
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", env=env)
                     for _ in range(2)]
            out = []
            for proc in procs:
                so, se = proc.communicate(timeout=30)
                vals = [ln.split("RESULT:", 1)[1] for ln in so.splitlines() if ln.startswith("RESULT:")]
                assert vals, (proc.returncode, so[-500:], se[-800:])
                out.append(json.loads(vals[-1]))
            return out

        rounds = []
        for i in range(4):
            data = td / ("handoff_race_%d" % i)
            install = r"C:\Apps\ArrayReader"
            U.write_update_preference_handoff(data, "download_ask", True, created_utc=_utc(time.time() - 5))
            settings = td / ("settings_%d.json" % i)
            results = run_pair(["handoff", settings, install, data])
            applied = [x for x in results if x["applied"]]
            assert len(applied) == 1, results
            assert sorted(x["status"] for x in results if not x["applied"]) == ["no_handoff"], results
            saved = json.loads(settings.read_text(encoding="utf-8"))
            assert saved[U.SETTING_MODE] == "download_ask" and saved[U.SETTING_ALLOW_NETWORK] == "1"
            assert not U.handoff_path(data).exists() and _no_claims(data)
            rounds.append(results)

        # Exit-auto lease: only one process acquires; second is held; nonce-owned release only.
        lease_dir = td / "lease"
        lr = run_pair(["lease", lease_dir])
        got = [x for x in lr if x["acquired"]]
        held = [x for x in lr if not x["acquired"]]
        assert len(got) == 1 and len(held) == 1 and held[0]["reason"] == "lease_held", lr
        assert not (lease_dir / U.ExitAutoLease.LEASE_NAME).exists()  # winner released its own lease
        lease = U.ExitAutoLease(lease_dir, ttl=120, now_fn=lambda: NOW)
        a = lease.acquire(pid=1, nonce="nonce-A")
        assert a.acquired and lease.status()["nonce"] == "nonce-A"
        b = lease.acquire(pid=2, nonce="nonce-B")
        assert b.acquired is False and b.reason_code == "lease_held" and b.holder_nonce == "nonce-A"
        assert lease.release("nonce-B") is False and lease.status()["nonce"] == "nonce-A"  # other client cannot release
        assert lease.release("nonce-A") is True and lease.status() is None
        # Stale lease can be reclaimed after TTL; fresh lease blocks.
        old = {"schema": 1, "kind": U.ExitAutoLease.LEASE_KIND, "pid": 9, "nonce": "old", "created_utc": _utc(NOW - 500)}
        (lease_dir / U.ExitAutoLease.LEASE_NAME).write_text(json.dumps(old), encoding="utf-8")
        re = lease.acquire(pid=3, nonce="nonce-C")
        assert re.acquired and lease.status()["nonce"] == "nonce-C"
        assert lease.release("nonce-C") is True
        return {"handoff_rounds": len(rounds), "exactly_one_applied": True, "lease_single_holder": True}


def test_reinstall_without_launch_and_rollback_protection():
    """ZH: 安装后未启动又重新安装：新交接覆盖旧交接，只应用一次；已保存偏好比旧交接新时拒绝回滚；重新安装保留旧设置时旧交接仍可被首次启动消费一次。 EN: Reinstalling before first launch: a newer handoff replaces the old and applies once; a handoff older than saved preferences never rolls them back; keeping settings across reinstall lets the old handoff be consumed once on first launch."""
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        # H1 then H2 before launch (H2 overwrites the same handoff file).
        data = td / "h1h2"
        U.write_update_preference_handoff(data, "check_startup", True, created_utc=_utc(NOW - 600))
        U.write_update_preference_handoff(data, "download_ask", True, created_utc=_utc(NOW - 60))
        p, b, r = _boot(data_dir=data, rt=_installed_rt())
        assert r.handoff.status == "applied" and r.handoff.mode == "download_ask"
        assert b.read(U.SETTING_MODE) == "download_ask" and b.read(U.SETTING_POLICY_UPDATED) == _utc(NOW - 60)
        assert not U.handoff_path(data).exists()
        # A stale replay of H0 (older than saved) cannot roll back.
        U.write_update_preference_handoff(data, "manual", False, created_utc=_utc(NOW - 700))
        p2, b2, r2 = _boot(b.snapshot(), data_dir=data, rt=_installed_rt())
        assert r2.handoff.status == "older_than_saved_preferences" and r2.handoff.applied is False
        assert b2.read(U.SETTING_MODE) == "download_ask" and b2.read(U.SETTING_ALLOW_NETWORK) == "1"
        assert r2.suppress_auto_network is False and not U.handoff_path(data).exists()

        # Reinstall that keeps existing settings (no new handoff): old H1 remains and is consumed once on first launch.
        data = td / "keep_reinstall"
        U.write_update_preference_handoff(data, "check_startup", True, created_utc=_utc(NOW - 120))
        p3, b3, r3 = _boot(data_dir=data, rt=_installed_rt())
        assert r3.handoff.status == "applied" and r3.handoff.mode == "check_startup"
        p4, b4, r4 = _boot(b3.snapshot(), data_dir=data, rt=_installed_rt())
        assert r4.handoff.status == "no_handoff" and r4.effective.mode == "check_startup" and b4.write_count == 0

        # Explicit newer installer override after saved preferences wins only when newer.
        data = td / "override"
        p5, b5, _ = _boot({"software_updates/allow_network": "1"}, data_dir=data, rt=_installed_rt())
        assert p5.effective().mode == "check_startup" and b5.read(U.SETTING_POLICY_UPDATED) == _utc(NOW)
        U.write_update_preference_handoff(data, "manual", True, created_utc=_utc(NOW + 60))
        # A handoff newer than saved is applied (simulate next install launched later using same NOW; created must not be future).
        p6, b6, r6 = _boot(b5.snapshot(), data_dir=data, rt=_installed_rt())
        assert r6.handoff.status == "applied" and r6.handoff.applied is True and r6.effective.mode == "manual"
        # A handoff beyond the allowed future skew is rejected as anomalous.
        U.write_update_preference_handoff(data, "check_startup", True, created_utc=_utc(NOW + 180))
        pf, bf, rf = _boot(b6.snapshot(), data_dir=data, rt=_installed_rt())
        assert rf.handoff.status == "future_dated" and rf.handoff.applied is False and rf.suppress_auto_network is True
        assert bf.read(U.SETTING_MODE) == "manual" and U.handoff_path(data).exists() is False
        # A newer valid handoff applies against saved manual prefs; saved timestamp follows the handoff's created time.
        U.write_update_preference_handoff(data, "download_ask", True, created_utc=_utc(NOW + 70))
        later = NOW + 90
        b7 = U.MemorySettingsBackend(bf.snapshot())
        p7 = U.UpdatePolicy(b7, runtime=_installed_rt(), data_dir=data, now_fn=lambda: later)
        r7 = p7.bootstrap()
        assert r7.handoff.status == "applied" and r7.effective.mode == "download_ask" and r7.effective.allow_network is True
        assert b7.read(U.SETTING_POLICY_UPDATED) == _utc(NOW + 70)
        return {"newer_handoff_wins": True, "old_cannot_rollback": True, "keep_reinstall_consumes_once": True}


# ---------------------------------------------------------------------------
# Installer state model | ZH: 安装器状态模型
# ---------------------------------------------------------------------------
def test_installer_model_page_upgrade_and_handoff():
    """ZH: 镜像安装器更新页/摘要/冻结/交接：新装默认不写，显式选择写白名单交接并被 app 消费；升级默认沿用、勾选更改才覆盖；目录/身份切换重置；第四档仅测试构建可选。 EN: Mirror installer update page/summary/freeze/handoff: fresh default writes nothing; explicit choices write a whitelisted handoff consumed by the app; upgrades keep existing unless opted in; destination/class changes reset; mode 4 is selectable only in test builds."""
    msgs = _messages()
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        # Fresh default: no write, manual offline.
        d = td / "fresh_default"
        f = UpdatePreferenceFlow(d, existing=False, now_fn=lambda: NOW)
        snap = f.enter_page(r"C:\Apps\Fresh", existing=False)
        assert snap["mode"] == "manual" and snap["allow_network"] is False and snap["group_enabled"] is True
        assert snap["summary_key"] == "manual_offline" and snap["summary_message_key"] == "SummaryUpdateManualOffline"
        assert snap["keep_note_visible"] is False and snap["manual_net_visible"] is True and snap["mode4_enabled"] is False
        assert f.freeze()["write"] is False and f.post_install() is None
        assert f.writes == [] and f.warnings == [] and f.settings_writes == [] and not U.handoff_path(d).exists()
        assert f.handoff_doc is None

        # Fresh explicit auto modes + manual network: write handoff, app consumes and applies.
        for mode, net, expect_mode, expect_allow, expect_key in (
            ("check_startup", False, "check_startup", True, "SummaryUpdateCheckStartup"),
            ("download_ask", False, "download_ask", True, "SummaryUpdateDownloadAsk"),
            ("manual", True, "manual_online", True, "SummaryUpdateManualOnline"),
        ):
            d = td / ("fresh_" + mode + ("_net" if net else ""))
            f = UpdatePreferenceFlow(d, existing=False, now_fn=lambda: NOW)
            f.enter_page(r"C:\Apps\Fresh", existing=False)
            if mode == "manual":
                f.set_manual_net(net)
            else:
                f.select_mode(mode)
            snap = f.page_snapshot()
            assert snap["summary_key"] == expect_mode and snap["summary_message_key"] == expect_key
            assert snap["allow_network"] == expect_allow and snap["manual_net_visible"] is (mode == "manual")
            fr = f.freeze()
            assert fr["write"] is True and fr["explicit"] is True and fr["mode"] == mode and fr["allow_network"] is expect_allow
            doc = f.post_install()
            assert doc is not None and f.writes == [U.HANDOFF_NAME] and f.handoff_doc["mode"] == mode
            raw = U.handoff_path(d).read_text(encoding="utf-8")
            assert not raw.startswith("\ufeff") and raw.count("\n") == 0
            assert list(json.loads(raw).keys()) == list(U.HANDOFF_KEYS)
            assert no_disallowed_handoff_content(raw)
            assert f.settings_writes == [] and not any(p.name == "settings.ini" for p in d.rglob("*"))
            parsed, err, detail = U.validate_handoff_doc(raw)
            assert err == "" and parsed["mode"] == mode, (err, detail)
            # App side consumes the exact installer document.
            p, b, r = _boot(data_dir=d, rt=_installed_rt())
            assert r.handoff.status == "applied" and r.effective.mode == mode and r.effective.allow_network is expect_allow
            assert b.read(U.SETTING_MODE) == mode and not U.handoff_path(d).exists() and _no_claims(d)

        # Mode 4 unavailable: radio disabled / selection refused; forced fallback is download_ask.
        d = td / "mode4_off"
        f = UpdatePreferenceFlow(d, existing=False, exit_auto_available=False, now_fn=lambda: NOW)
        f.enter_page(r"C:\Apps\Fresh", existing=False)
        assert f.page_snapshot()["mode4_enabled"] is False
        raised = False
        try:
            f.select_mode("update_on_exit")
        except ValueError:
            raised = True
        assert raised
        f.mode = "update_on_exit"  # simulate the defensive fallback path in the .iss
        assert f.summary_key() == "download_ask" and f.summary_message_key() == "SummaryUpdateDownloadAsk"
        fr = f.freeze()
        assert fr["mode"] == "download_ask" and fr["allow_network"] is True and fr["write"] is True and fr["explicit"] is True
        doc = f.post_install()
        assert doc["mode"] == "download_ask"

        # Mode 4 enabled (isolated test build): writes update_on_exit; app production downgrades, dev double keeps.
        d = td / "mode4_on"
        f = UpdatePreferenceFlow(d, existing=False, exit_auto_available=True, now_fn=lambda: NOW)
        f.enter_page(r"C:\Apps\Fresh", existing=False)
        assert f.page_snapshot()["mode4_enabled"] is True
        f.select_mode("update_on_exit")
        assert f.summary_key() == "update_on_exit" and f.summary_message_key() == "SummaryUpdateUpdateOnExit"
        fr = f.freeze()
        assert fr["mode"] == "update_on_exit" and fr["allow_network"] is True and fr["write"] is True
        doc = f.post_install()
        assert doc["mode"] == "update_on_exit" and doc["allow_network"] is True
        p, b, r = _boot(data_dir=d, rt=_installed_rt())
        assert r.handoff.status == "applied" and r.handoff.downgraded is True
        assert r.effective.mode == "download_ask" and r.effective.exit_auto_install is False and b.read(U.SETTING_MODE) == "download_ask"
        d2 = td / "mode4_on_dev"
        f2 = UpdatePreferenceFlow(d2, existing=False, exit_auto_available=True, now_fn=lambda: NOW)
        f2.enter_page(r"C:\Apps\Fresh", existing=False)
        f2.select_mode("update_on_exit")
        f2.freeze(); f2.post_install()
        stub = U.ExitAutoTestDouble()
        # A source/dev double cannot consume an installed handoff; a validated installed build with a validated backend can.
        p_src, _, r_src = _boot(data_dir=d2, rt=_src_rt(), exit_auto_backend=stub, dev_override=True, app_version="1.3.1")
        assert r_src.handoff.status == "source_build" and r_src.handoff.applied is False and U.handoff_path(d2).exists()
        prod = _fake_prod_backend()
        p2, b2, r2 = _boot(data_dir=d2, rt=_installed_rt(), exit_auto_backend=prod, validated_versions={"1.3.1"}, app_version="1.3.1")
        assert r2.handoff.status == "applied" and r2.handoff.downgraded is False and r2.handoff.mode == "update_on_exit"
        assert r2.effective.mode == "update_on_exit" and r2.effective.exit_auto_install is True and b2.read(U.SETTING_MODE) == "update_on_exit"
        assert prod.calls == 0

        # Upgrade default: keep existing, group disabled, no write, summary Keep; saved prefs survive.
        d = td / "upgrade_keep"
        saved = {"software_updates/mode": "download_ask", "software_updates/allow_network": "1",
                 "software_updates/policy_schema": "1", "software_updates/policy_updated_utc": _utc(NOW - 100)}
        f = UpdatePreferenceFlow(d, existing=True, now_fn=lambda: NOW)
        snap = f.enter_page(r"C:\Apps\Existing", existing=True)
        assert snap["existing"] is True and snap["change_choice"] is False and snap["group_enabled"] is False
        assert snap["summary_key"] == "keep" and snap["summary_message_key"] == "SummaryUpdateKeep"
        assert snap["keep_note_visible"] is True and snap["manual_net_visible"] is False and snap["hint_visible"] is False
        raised = False
        try:
            f.select_mode("check_startup")
        except RuntimeError:
            raised = True
        assert raised
        assert f.freeze()["write"] is False and f.post_install() is None and f.writes == [] and not U.handoff_path(d).exists()
        p, b, r = _boot(saved, data_dir=d, rt=_installed_rt())
        assert r.handoff.status == "no_handoff" and r.effective.mode == "download_ask" and b.read(U.SETTING_MODE) == "download_ask"

        # Upgrade with opt-in: default manual, explicit choices override saved prefs.
        d = td / "upgrade_change"
        f = UpdatePreferenceFlow(d, existing=True, now_fn=lambda: NOW)
        f.enter_page(r"C:\Apps\Existing", existing=True)
        snap = f.set_change_choice(True)
        assert snap["group_enabled"] is True and snap["change_choice"] is True and snap["summary_key"] == "manual_offline"
        assert snap["keep_note_visible"] is False and snap["hint_visible"] is True
        f.select_mode("check_startup")
        fr = f.freeze()
        assert fr["write"] is True and fr["explicit"] is True and fr["mode"] == "check_startup" and fr["allow_network"] is True
        doc = f.post_install()
        assert doc["mode"] == "check_startup"
        p, b, r = _boot(saved, data_dir=d, rt=_installed_rt())
        assert r.handoff.status == "applied" and r.effective.mode == "check_startup" and b.read(U.SETTING_MODE) == "check_startup"

        # Destination/class changes reset the page; returning to the same destination preserves the selection.
        f2 = UpdatePreferenceFlow(td / "reset", existing=False, now_fn=lambda: NOW)
        f2.enter_page(td / "fresh_dir", existing=False)
        f2.select_mode("download_ask")
        keep = f2.enter_page(td / "fresh_dir", existing=False)
        assert keep["mode"] == "download_ask" and keep["group_enabled"] is True
        changed = f2.enter_page(td / "existing_dir", existing=True)
        assert changed["existing"] is True and changed["change_choice"] is False and changed["mode"] == "manual"
        assert changed["summary_key"] == "keep" and f2.freeze()["write"] is False
        changed2 = f2.enter_page(td / "fresh_dir", existing=False)
        assert changed2["existing"] is False and changed2["mode"] == "manual" and changed2["change_choice"] is False
        assert changed2["summary_key"] == "manual_offline"
        return {"fresh_default_no_write": True, "fresh_explicit_writes": True, "upgrade_keep_no_write": True, "upgrade_optin_overrides": True, "mode4_dev_only": True}


def no_disallowed_handoff_content(raw):
    """ZH: 交接文本不得包含源/URL/命令/密钥/任意参数。 EN: Handoff text must not contain sources/URLs/commands/secrets/arbitrary parameters."""
    low = raw.lower()
    return not any(tok in low for tok in ("http://", "https://", "source", "url", "command", "cmd", "secret", "token", "password", "key", "powershell", "calc", ".exe"))


def test_installer_model_silent_cancel_failure_and_atomicity():
    """ZH: 静默不写不改偏好；取消/复制失败不写；写失败/权限冲突只警告、不留半写/临时文件；成功后无临时残留且交接仅白名单字段。 EN: Silent never writes or changes prefs; cancel/copy-failure never write; write failure/permission conflict only warns without partial/temp files; success leaves no temp residue and only whitelisted fields."""
    msgs = _messages()
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        # Silent: no pages, no freeze write, no handoff even if pre-set to auto state, no settings writes.
        for existing in (False, True):
            d = td / ("silent_" + str(existing))
            f = UpdatePreferenceFlow(d, existing=existing, silent=True, exit_auto_available=True, now_fn=lambda: NOW)
            assert f.visible_pages() == []
            f.mode = "download_ask"; f.manual_net = True; f.change_choice = True
            fr = f.freeze()
            assert fr["write"] is False and fr["mode"] == "download_ask" and fr["silent"] is True
            assert f.post_install() is None
            assert f.writes == [] and not U.handoff_path(d).exists() and f.settings_writes == []
            raised = False
            try:
                f.enter_page(r"C:\Apps\Anything")
            except RuntimeError:
                raised = True
            assert raised

        # Cancel / copy failure before ssPostInstall: no handoff.
        for label, kwargs in (("cancel", {"cancelled": True, "copied": False}), ("copy_failed", {"cancelled": False, "copied": False})):
            d = td / label
            f = UpdatePreferenceFlow(d, existing=False, now_fn=lambda: NOW)
            f.enter_page(r"C:\Apps\Fresh", existing=False)
            f.select_mode("check_startup")
            assert f.freeze()["write"] is True
            assert f.post_install(**kwargs) is None
            assert f.writes == [] and not U.handoff_path(d).exists() and f.completed is False
            assert not list(d.glob("*.tmp*")) if d.exists() else True

        # Injected write failure: warning only, no file/temp, no exception.
        d = td / "write_fail"
        f = UpdatePreferenceFlow(d, existing=False, now_fn=lambda: NOW)
        f.enter_page(r"C:\Apps\Fresh", existing=False)
        f.select_mode("download_ask")
        f.freeze()
        assert f.post_install(write_fail=True) is None
        assert f.warnings and f.writes == [] and f.completed is True
        assert not U.handoff_path(d).exists() and not list(d.glob("*.tmp*"))

        # Permission conflict: data_dir is a file, so creating the handoff fails without crash/partial.
        blocker = td / "not_a_dir"
        blocker.write_text("x", encoding="utf-8")
        f = UpdatePreferenceFlow(blocker, existing=False, now_fn=lambda: NOW)
        f.enter_page(r"C:\Apps\Fresh", existing=False)
        f.select_mode("check_startup")
        f.freeze()
        assert f.post_install() is None
        assert f.warnings and f.writes == [] and blocker.is_file() and blocker.read_text(encoding="utf-8") == "x"

        # Success: no temp, valid durable JSON; readback; all keys whitelist; no settings file.
        d = td / "atomic"
        f = UpdatePreferenceFlow(d, existing=False, now_fn=lambda: NOW)
        f.enter_page(r"C:\Apps\Fresh", existing=False)
        f.select_mode("download_ask")
        f.freeze()
        doc = f.post_install()
        assert doc is not None and f.completed and f.writes == [U.HANDOFF_NAME]
        assert not list(d.glob("*.tmp*")) and len([p for p in d.iterdir() if p.is_file()]) == 1
        raw = U.handoff_path(d).read_bytes()
        assert raw[:1] != b"\xef" and b"\r" not in raw and raw.count(b"\n") == 0
        parsed = json.loads(raw.decode("ascii"))
        assert list(parsed.keys()) == list(U.HANDOFF_KEYS) and parsed["schema"] == 1 and parsed["explicit"] is True and parsed["one_shot"] is True
        assert parsed["created_utc"] == _utc(NOW) and parsed["kind"] == U.HANDOFF_KIND and parsed["mode"] == "download_ask"
        assert no_disallowed_handoff_content(raw.decode("ascii"))
        # Overwrite an old handoff with a newer explicit choice atomically.
        old_doc = f.build_handoff_doc(created_utc=_utc(NOW - 600))
        U.write_update_preference_handoff(d, old_doc["mode"], old_doc["allow_network"], created_utc=old_doc["created_utc"])
        d2 = td / "atomic2"
        f2 = UpdatePreferenceFlow(d2, existing=False, now_fn=lambda: NOW)
        f2.enter_page(r"C:\Apps\Fresh", existing=False)
        f2.set_manual_net(True)
        f2.freeze(); f2.post_install()
        first = U.handoff_path(d2).read_text(encoding="utf-8")
        f3 = UpdatePreferenceFlow(d2, existing=False, exit_auto_available=True, now_fn=lambda: NOW + 10)
        f3.enter_page(r"C:\Apps\Fresh", existing=False)
        f3.select_mode("check_startup")
        f3.freeze(); f3.post_install()
        second = json.loads(U.handoff_path(d2).read_text(encoding="utf-8"))
        assert first != json.dumps(second) and second["mode"] == "check_startup" and second["created_utc"] == _utc(NOW + 10)
        assert not list(d2.glob("*.tmp*"))
        return {"silent_no_write": True, "cancel_failure_no_write": True, "write_failure_warns": True, "permission_no_partial": True, "atomic_overwrite": True}


def test_installer_model_layout_dpi_safety():
    """ZH: 更新页 417×237 模型在 100–250% 缩放、中英、新装/升级、四档、能力开关下无重叠/越界，左右安全边距相等且 >0，单选/复选标题单行完整。 EN: The 417×237 update-page model has no overlap/overflow at 100–250% scaling for zh/en, fresh/upgrade, four modes and capability toggles, with equal >0 side margins and single-line radio/checkbox captions."""
    msgs = _messages()
    rows = 0
    with tempfile.TemporaryDirectory() as td:
        for lang in ("zh", "en"):
            for existing in (False, True):
                for avail in (False, True):
                    for mode in ("manual", "check_startup", "download_ask", "update_on_exit"):
                        for net in (False, True):
                            for change in ((False, True) if existing else (True,)):
                                for scale in (1.0, 1.25, 1.5, 1.75, 2.0, 2.25, 2.5):
                                    f = UpdatePreferenceFlow(td, existing=existing, exit_auto_available=avail, now_fn=lambda: NOW)
                                    f.enter_page(r"C:\Apps\AR", existing=existing)
                                    if existing and change:
                                        f.set_change_choice(True)
                                    if mode == "update_on_exit" and not avail:
                                        f.mode = "update_on_exit"
                                    else:
                                        f.mode = mode
                                    f.manual_net = bool(net and mode == "manual")
                                    lay = f.update_page_layout(msgs[lang], font_scale=scale)
                                    rows += 1
                                    assert lay["parent_width"] == round(417 * scale) and lay["parent_height"] == round(237 * scale)
                                    assert lay["left_margin"] == lay["right_margin"] == max(1, round(4 * scale))
                                    assert lay["overflow"] is False, (lang, existing, avail, mode, net, change, scale, lay["bottom_margin"])
                                    assert lay["captions_fit_single_line"] is True, (lang, lay["caption_lines"])
                                    assert lay["checkbox_height"] == round(17 * scale)
                                    assert lay["bottom_margin"] >= round(8 * scale), (lang, existing, mode, scale, lay["bottom_margin"])
                                    for name, rect in lay["rects"].items():
                                        assert rect["w"] == lay["parent_width"] - 2 * lay["left_margin"], (name, rect)
                                        assert rect["h"] > 0 and rect["y"] >= 0 and rect["y"] + rect["h"] <= lay["parent_height"], (name, rect)
                                        assert rect["x"] == lay["left_margin"]
                                    # Each visible group's hint is meaningful and never empty.
                                    if lay["hint_key"]:
                                        assert msgs[lang][lay["hint_key"]], (lang, lay["hint_key"])
    assert rows == 672, rows
    return {"rows": rows, "scales": [1.0, 1.25, 1.5, 1.75, 2.0, 2.25, 2.5], "no_overlap": True, "single_line_captions": True}


# ---------------------------------------------------------------------------
# Static / syntax / contract | ZH: 静态检查与隔离 ISCC
# ---------------------------------------------------------------------------
def _find_iscc():
    """ZH: 定位本机 ISCC；优先 ARRAYREADER_ISCC，便于隔离包装器下不读取重定向后的用户目录。 EN: Locate local ISCC; prefers ARRAYREADER_ISCC so the isolated wrapper's redirected user profile does not hide it."""
    env = os.environ.get("ARRAYREADER_ISCC", "").strip()
    if env and Path(env).is_file():
        return env
    found = shutil.which("ISCC.exe") or shutil.which("iscc")
    if found:
        return found
    for cand in (Path(r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"), Path(r"C:\Program Files\Inno Setup 6\ISCC.exe")):
        if cand.is_file():
            return str(cand)
    return ""


def test_installer_static_checker_keeps_old_66_and_adds_new():
    """ZH: 运行扩展后的 check_installer_source：旧 66 项全部保留且通过，新 12 项通过；直接核对源码 token 与页面顺序、白名单、无联网、旧契约 token。 EN: Run the extended check_installer_source: all old 66 cases kept and passing, 12 new cases passing; directly verify source tokens, page order, whitelist, no network and legacy contract tokens."""
    p = subprocess.run([sys.executable, "-B", str(SRC / "tools" / "check_installer_source.py")], cwd=str(SRC),
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    assert p.returncode == 0, (p.stdout[-1000:], p.stderr[-1000:])
    data = json.loads(p.stdout)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "check_installer_source_result.json").write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    cases = data["cases"]
    assert data["ok"] is True and not [k for k, v in cases.items() if not v]
    missing_old = [k for k in OLD_CHECKER_CASES if k not in cases]
    missing_new = [k for k in NEW_CHECKER_CASES if k not in cases]
    assert not missing_old and not missing_new, (missing_old, missing_new)
    assert len(OLD_CHECKER_CASES) == 66 and all(cases[k] is True for k in OLD_CHECKER_CASES)
    assert all(cases[k] is True for k in NEW_CHECKER_CASES)
    assert len(cases) >= 78
    src = ISS.read_text(encoding="utf-8")
    code = src.split("[Code]", 1)[1]
    code_nc = "\n".join(l for l in code.splitlines() if not l.strip().startswith("//"))
    post = code_nc.split("if CurStep <> ssPostInstall then Exit;")[-1]
    assert "UpdatePage := CreateCustomPage(wpSelectTasks, CustomMessage('UpdatePolicyPageCaption'), CustomMessage('UpdatePolicyPageDesc'));" in code_nc
    assert code_nc.count("TNewRadioButton.Create(UpdatePage)") == 4 and code_nc.count("TNewCheckBox.Create(UpdatePage)") == 2
    assert "TNewCheckListBox" not in code_nc
    assert "UpdateModeUpdateOnExitUnavailable" in src and "暂未启用" in src and "仅下载后确认" in src
    assert code_nc.count("ExpandConstant('{app}')") == 2 and code_nc.count("WizardDirValue") == 1
    assert code_nc.count("TNewCheckBox.Create(WizardForm.SelectTasksPage)") == 2
    assert "ShouldSkipPage" not in code_nc and "function IsUpgrade" not in code_nc
    assert "WriteUpdatePreferenceHandoff" in post and code_nc.count("WriteUpdatePreferenceHandoff(DataDir, FrozenUpdateMode, FrozenUpdateAllowNetwork)") == 1
    assert "WriteUpdatePreferenceHandoff(DataDir" not in code_nc.split("function PrepareToInstall", 1)[0] and "WriteUpdatePreferenceHandoff(DataDir" not in code_nc.split("function PrepareToInstall", 1)[-1].split("procedure CurStepChanged", 1)[0]
    assert "settings.ini" not in code_nc and "DownloadTemporaryFile" not in code_nc and "http" not in code_nc.lower()
    assert "if FrozenUpdateWrite then" in post and "FrozenUpdateWrite" in code_nc
    assert "AR: update_preference_handoff written=" in code_nc and "AR: update_layout overflow=1" in code_nc
    # Page order: custom page after select_tasks; model default legacy list kept, opt-in shows the new page.
    assert 'CreateCustomPage(wpSelectTasks' in code_nc and "if CurPageID = UpdatePage.ID then\n    RefreshUpdatePage;" in code_nc
    flow = InstallerFlow(r"C:\Apps\ArrayReader", r"C:\Data")
    assert flow.visible_pages() == ["language", "welcome", "select_dir", "select_tasks", "ready", "installing", "finished"]
    assert flow.visible_pages(include_update_page=True) == ["language", "welcome", "select_dir", "select_tasks", "update_policy", "ready", "installing", "finished"]
    assert UpdatePreferenceFlow(r"C:\Data").visible_pages() == flow.visible_pages(include_update_page=True)
    # Old feedback01 tokens kept in README and script.
    readme = README.read_text(encoding="utf-8")
    for token in ("1.3.0实测反馈01", "复修01", "CloseApplications=no", "RestartApplications=no", "TNewCheckBox", "WizardDirValue",
                  "WizardInitialized", "DirectoryHasInstallation", "ssInstall", "update_close_request.json", "update_close_ack.json",
                  "update_close_ack.<pid>.json", "arrayreader.update.close.ack", "Restart Manager", "RmForceShutdown", "waiting",
                  "exiting", "declined", "per-PID", "UNCONFIRMED", "confirmed legacy", "1.3.0", "GetVersionComponents", "8 秒",
                  "45 秒", "20 秒", "250ms", "update_handoff.py", "未运行安装器", "未测项.md", "is-6_7_3", "ChineseSimplified.isl",
                  "compiler:Default.isl", "make_wizard_art.py", "not inherited from a previous installation", "工作台05",
                  "update_preference_handoff.json", "ARRAYREADER_ENABLE_EXIT_AUTO", "update_policy.py", "bootstrap()", "仅手动",
                  "退出时自动更新", "TNewRadioButton", "24 小时"):
        assert token in readme, token
    assert "升级时跳过 Welcome" not in readme and "不运行 ISCC" not in readme
    langs = json.loads(LANGS.read_text(encoding="utf-8"))
    up = langs["update_preference"]
    assert up["handoff_file"] == "update_preference_handoff.json" and up["kind"] == U.HANDOFF_KIND and up["schema"] == 1
    assert up["fields"] == list(U.HANDOFF_KEYS) and up["modes"] == list(U.MODES)
    assert up["default_mode"] == U.MODE_MANUAL and up["default_allow_network"] is False
    return {"old_cases": len(OLD_CHECKER_CASES), "new_cases": len(NEW_CHECKER_CASES), "total": len(cases), "verified_tokens": True}


def test_installer_isolated_iscc_syntax_both_variants():
    """ZH: 仅用临时目录和 dummy 输入做隔离 ISCC 语法编译（默认构建与 /DARRAYREADER_ENABLE_EXIT_AUTO=1 各一次）；记录体积/哈希/日志后删除产物，不运行安装器、不写发布目录。 EN: Isolated ISCC syntax compile with temp dir and dummy input (default and /DARRAYREADER_ENABLE_EXIT_AUTO=1); record size/hash/log then delete artifacts; never run the installer or write release folders."""
    iscc = _find_iscc()
    if not iscc:
        return {"skipped": True, "reason": "ISCC.exe not found (set ARRAYREADER_ISCC for isolated compile evidence)"}
    OUT.mkdir(parents=True, exist_ok=True)
    rows = []
    with tempfile.TemporaryDirectory(prefix="ar_wb05_iscc_") as td:
        td = Path(td)
        inp = td / "input"; inp.mkdir()
        (inp / "ArrayReader.exe").write_bytes(b"MZ dummy syntax-check fixture for workbench05; never run this installer")
        for label, extra in (("default", []), ("enable_exit_auto", ["/DARRAYREADER_ENABLE_EXIT_AUTO=1"])):
            outdir = td / ("out_" + label); outdir.mkdir()
            version = "0.0.0-syntaxcheck-wb05"
            cmd = [iscc, "/DARRAYREADER_VERSION=" + version, "/DARRAYREADER_INPUT_DIR=" + str(inp),
                   "/DARRAYREADER_OUTPUT_DIR=" + str(outdir)] + extra + [str(ISS)]
            p = subprocess.run(cmd, cwd=str(ISS.parent), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=240)
            log_text = "COMMAND: " + " ".join(cmd) + "\nEXIT: " + str(p.returncode) + "\n--- STDOUT ---\n" + p.stdout + "\n--- STDERR ---\n" + p.stderr
            (OUT / ("iscc_compile_%s.log" % label)).write_text(log_text, encoding="utf-8")
            assert p.returncode == 0, (label, log_text[-1500:])
            assert "Successful compile" in p.stdout and "Inno Setup 6.7.3" in p.stdout, label
            setup = outdir / ("ArrayReader-" + version + "-win-x64-setup.exe")
            assert setup.is_file(), label
            data = setup.read_bytes()
            assert data[:2] == b"MZ" and len(data) > 100000, label
            size = len(data); sha = hashlib.sha256(data).hexdigest()
            rel = str(setup.relative_to(OUT)) if str(setup).startswith(str(OUT)) else setup.name
            assert "09_发布" not in str(setup) and "08_验证" not in str(setup), label
            rows.append({"variant": label, "exit": 0, "bytes": size, "sha256": sha, "artifact_deleted": True,
                         "not_for_release": True, "command": cmd, "engine": "Inno Setup 6.7.3"})
            setup.unlink()
            assert not setup.exists()
        (inp / "ArrayReader.exe").unlink()
    (OUT / "iscc_syntax_check_result.json").write_text(json.dumps({"ok": True, "rows": rows, "installer_run": False,
        "note": "Isolated ISCC syntax compile only; temp dir removed; no installer executed and no release output written."}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return {"variants": [r["variant"] for r in rows], "installer_run": False, "artifacts_deleted": True}


def test_update_policy_source_hygiene_and_summary_localization():
    """ZH: 策略模块不导入界面/引擎、不自动联网/安装；摘要中英文与原因完整；current_runtime_context 识别 CLI/自检/辅助/离线；交接能力/默认值自检。 EN: Policy module imports no UI/engine and never auto-networks/installs; summary zh/en reasons are complete; current_runtime_context detects CLI/self-check/helper/offline; capability/default self-checks."""
    src = (SRC / "arrayreader" / "update_policy.py").read_text(encoding="utf-8")
    assert "PySide6" not in src.split("class QtSettingsBackend", 1)[0] and "QSettings" in src
    for forbidden in ("from .ui", "from . import update_handoff", "import update_handoff", "mainwindow", ".engine", "update_launcher", "urllib.request", "socket", "subprocess", "webbrowser"):
        assert forbidden not in src, forbidden
    assert "EXIT_AUTO_VALIDATED_VERSIONS = frozenset()" in src
    assert U.EXIT_AUTO_VALIDATED_VERSIONS == frozenset()
    assert "def bootstrap(self)" in src and "def set_network(self" in src and "def exit_auto_decision(" in src
    with tempfile.TemporaryDirectory() as td:
        # Summary localization across states.
        p, b, _ = _boot(data_dir=Path(td) / "s1")
        s = p.summary()
        assert s.mode_zh and s.mode_en and s.reason_zh and s.reason_en and s.badge_zh == "仅手动 · 未授权联网" and s.badge_en
        assert s.requested_mode == "manual" and not s.exit_auto_available
        p.set_mode("download_ask")
        s = p.summary()
        assert s.mode_zh == "自动下载，安装前询问" and s.mode_en.startswith("Download automatically") and s.badge_zh == ""
        assert s.reason_zh and s.reason_en
        p.set_network(False)
        s = p.summary()
        assert s.mode == "manual" and s.allow_network is False and s.badge_zh == "仅手动 · 未授权联网"
        # Corrupt saved preferences: every reason string is non-empty and manual-offline badge is shown.
        pc, _, rc = _boot({"software_updates/mode": "turbo", "software_updates/allow_network": "1", "software_updates/policy_schema": "1"}, data_dir=Path(td) / "s2")
        sc = pc.summary()
        assert sc.needs_confirmation and sc.reason_zh and sc.reason_en and sc.badge_zh == "仅手动 · 未授权联网"
        # Process kinds and offline detection.
        rt = U.current_runtime_context(argv=["--self-check"], environ={}, frozen=False, install_dir=Path(td), registered_install_dir="")
        assert rt.process_kind == "cli" and rt.install_form == "source" and rt.offline is False
        rt = U.current_runtime_context(argv=["--update-close-helper"], environ={}, frozen=False, install_dir=Path(td), registered_install_dir="")
        assert rt.process_kind == "helper"
        rt = U.current_runtime_context(argv=[], environ={U.OFFLINE_ENV: "1"}, frozen=False, install_dir=Path(td), registered_install_dir="")
        assert rt.offline is True and rt.process_kind == "gui"
        rt = U.current_runtime_context(argv=["--version"], environ={}, frozen=True, install_dir=r"C:\Apps\AR", install_form="installer", registered_install_dir=r"C:\Apps\AR")
        assert rt.process_kind == "cli" and rt.frozen and rt.handoff_eligibility()[0] is False
        # Handoff eligibility requires all gates.
        assert _installed_rt().handoff_eligibility() == (True, "")
        assert _src_rt().handoff_eligibility() == (False, "source_build")
        assert _installed_rt(install_dir=r"C:\A", registered_install_dir=r"C:\B").handoff_eligibility() == (False, "other_install_instance")
        # Helpers export/version guard.
        for name in ("UpdatePolicy", "QtSettingsBackend", "MemorySettingsBackend", "JsonSettingsBackend", "RuntimeContext",
                     "ExitAutoTestDouble", "ExitAutoLease", "write_update_preference_handoff", "validate_handoff_doc",
                     "resolve_exit_auto_capability", "HANDOFF_KEYS", "MODES", "MANUAL_OFFLINE_BADGE_ZH"):
            assert hasattr(U, name), name
        for bad in (("turbo", True), ("check_startup", False), ("manual", "yes")):
            raised = False
            try:
                U.build_handoff_doc(*bad)
            except U.UpdatePolicyError:
                raised = True
            assert raised, bad
    return {"no_ui_engine_imports": True, "summary_bilingual": True, "runtime_detection": True, "handoff_defaults": True}


def main():
    """ZH: 运行全部工作台05用例并写结果 JSON。 EN: Run all workbench05 cases and write the result JSON."""
    OUT.mkdir(parents=True, exist_ok=True)
    cases = (
        ("four_modes_fresh_default_and_startup_once", test_four_modes_fresh_default_and_startup_once),
        ("migration_legacy_and_conflicts", test_migration_legacy_and_conflicts),
        ("network_switch_downgrade_revocation", test_network_switch_downgrade_revocation),
        ("source_channel_skip_cache_defer_invalidation", test_source_channel_skip_cache_defer_invalidation),
        ("exit_auto_capability_matrix", test_exit_auto_capability_matrix),
        ("exit_auto_mode_fallback_and_handoff_downgrade", test_exit_auto_mode_fallback_and_handoff_downgrade),
        ("exit_auto_decision_conditions_and_old_tickets", test_exit_auto_decision_conditions_and_old_tickets),
        ("manual_check_plan_and_offline_runtime", test_manual_check_plan_and_offline_runtime),
        ("auto_download_defer_busy_and_recovery", test_auto_download_defer_busy_and_recovery),
        ("handoff_apply_and_one_shot", test_handoff_apply_and_one_shot),
        ("handoff_rejections_fail_closed", test_handoff_rejections_fail_closed),
        ("handoff_write_failure_permission_and_qt_backend", test_handoff_write_failure_permission_and_qt_backend),
        ("handoff_runtime_eligibility_and_other_instances", test_handoff_runtime_eligibility_and_other_instances),
        ("two_process_handoff_race_and_exit_lease", test_two_process_handoff_race_and_exit_lease),
        ("reinstall_without_launch_and_rollback_protection", test_reinstall_without_launch_and_rollback_protection),
        ("installer_model_page_upgrade_and_handoff", test_installer_model_page_upgrade_and_handoff),
        ("installer_model_silent_cancel_failure_and_atomicity", test_installer_model_silent_cancel_failure_and_atomicity),
        ("installer_model_layout_dpi_safety", test_installer_model_layout_dpi_safety),
        ("installer_static_checker_keeps_old_66_and_adds_new", test_installer_static_checker_keeps_old_66_and_adds_new),
        ("installer_isolated_iscc_syntax_both_variants", test_installer_isolated_iscc_syntax_both_variants),
        ("update_policy_source_hygiene_and_summary_localization", test_update_policy_source_hygiene_and_summary_localization),
    )
    for name, fn in cases:
        note(name, fn)
    ok = all(v["passed"] for v in RES.values())
    out = {"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES), "results": RES,
           "note": "隔离/离屏 Qt + 状态模型 + 静态检查 + 隔离 ISCC 语法编译；未运行真实安装器、未联网、未操作真实设置；真实安装/在线更新/退出自动安装未测。"}
    (OUT / "test_workbench05_update_policy_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"], "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
