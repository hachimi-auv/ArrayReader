"""ZH: 更新扩展03 返修回归：R1 可信撤回与全入口、R2 锁/灰态/实时同步与回放、R3 组件发现准确性与设备命名、R4 目录源草稿/已提交/请求身份。
EN: Update/Extensions 03 rework regression: R1 trusted revocations at every activation entry, R2 lock/grey states/live sync/replay, R3 accurate discovery and device naming, R4 catalog source draft/committed/request identity.

Run: python -B tests/test_update_extensions03_rework.py (offscreen Qt, local fixtures only).
"""
from __future__ import annotations

import copy, json, shutil, sys, tempfile, threading, traceback, uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
sys.path.insert(0, str(SRC)); sys.path.insert(0, str(HERE))
OUT = ROOT / "08_验证" / "待复验" / "更新扩展03" / "host" / "evidence"

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from PySide6.QtCore import QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QFileDialog

from arrayreader import components as C
from arrayreader import firmware as F
from arrayreader import software_update as S
from arrayreader import simulator as simmod
from arrayreader.i18n import tr
from arrayreader.ui import mainwindow as UI
import test_update_extensions01_components as CT
import test_update_extensions01_integration as T
import test_update_extensions02_ui as U

APP = T.APP
FIX = U.FIX
C_TRUST = U.C_TRUST
RES = {}


def note(name, fn):
    try:
        RES[name] = {"passed": True, "detail": fn() or ""}
    except Exception as exc:
        RES[name] = {"passed": False, "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()}


def read_env(rel):
    return json.loads((FIX / rel).read_text(encoding="utf-8"))


def own_revocation_env(root, revoked, *, name="revocation.json", channel="stable"):
    # ZH: 进程内测试密钥签名的撤回归档，仅用于本地回归。 EN: In-process signed revocation catalog for local regression only.
    root = Path(root); root.mkdir(parents=True, exist_ok=True)
    doc = {"schema": 1, "kind": "board_catalog", "channel": channel, "sequence": 1,
           "issued_at": "2026-01-01T00:00:00Z", "expires_at": "2027-01-01T00:00:00Z",
           "items": [], "revoked": revoked}
    env = F.make_envelope("catalog", "test", "test-key-1", doc, CT.KEY)
    path = root / name; path.write_text(json.dumps(env, ensure_ascii=False), encoding="utf-8")
    return env, path


def add_board(w, uid, revision="V1", rows=4, cols=4, model=4242, app_version="1.2.0", map_id=77, caps=7):
    e = w.engine
    before = set(e.boards)
    vb = simmod.VirtualBoard(model=model, uid=bytes([uid]) * 12, rows=rows, cols=cols, minor=1, fmt=1,
                             map_id=map_id, app_version=app_version, hw_revision=revision, roles=(1,),
                             max_acq=10000, max_port=10000, caps=caps)
    e.add_simulator(vb)
    assert T.pump(lambda: any(k not in before for k in e.boards) and all(b.info for k, b in e.boards.items() if k not in before), 4.0)
    b = next(b for k, b in e.boards.items() if k not in before)
    w._select_board(b.key); w.refresh(); T.pump(timeout=0.12)
    return b


def revoked_call(fn, code="revoked"):
    try:
        fn()
    except C.ComponentError as exc:
        assert exc.code == code, (exc.code, str(exc))
        return True
    raise AssertionError("expected ComponentError " + code)


def state_json(mgr):
    return json.dumps(mgr.registry, sort_keys=True, ensure_ascii=False)


PKG_V1 = FIX / "distribution/assets/boards/SIMTEST-V1-support-1.2.0.arboard"
PKG_V1_BETA = FIX / "distribution/assets/boards/SIMTEST-V1-beta-support.arboard"
PKG_V2 = FIX / "distribution/assets/boards/SIMTEST-V2-support-1.2.0.arboard"
CAT31 = FIX / "distribution/boards/catalog.json"
CAT32 = FIX / "scenarios/boards_revoked.json"


def test_r1_revocation_scope_and_persistence():
    env31 = read_env("distribution/boards/catalog.json")
    env32 = read_env("scenarios/boards_revoked.json")
    out = {}
    with tempfile.TemporaryDirectory(prefix="upd03_r1a_") as td:
        root = Path(td)
        mgr = C.ComponentManager(root / "data", trust=C_TRUST)
        mgr.absorb_component_catalog("source31", env31)
        mgr.absorb_component_catalog("source32", env32)
        assert mgr.is_package_revoked("simtest-v1-support", "1.2.0", "stable")
        assert not mgr.is_package_revoked("simtest-v2-support", "1.2.0", "stable")
        before = state_json(mgr)
        revoked_call(lambda: mgr.install_archive(PKG_V1))
        assert state_json(mgr) == before and mgr.registry["components"] == {}
        mgr.install_archive(PKG_V2)
        assert "SIMTEST@V2" in mgr.registry["components"]
        mgr.install_archive(PKG_V1_BETA, allow_beta=True)
        assert mgr.registry["components"]["SIMTEST@V1"]["current"]["version"] == "1.3.0-beta.1"
        # ZH: 篡改的目录不能成为撤回来源。 EN: A tampered catalog can never become a revocation source.
        bad = copy.deepcopy(env32)
        bad["sig_b64"] = ("A" if bad["sig_b64"][0] != "A" else "B") + bad["sig_b64"][1:]
        try:
            mgr.absorb_component_catalog("tampered", bad); raise AssertionError("tampered revocation catalog accepted")
        except Exception as exc:
            assert not isinstance(exc, AssertionError), exc
        mgr2 = C.ComponentManager(root / "data", trust=C_TRUST)
        assert mgr2.is_package_revoked("simtest-v1-support", "1.2.0", "stable")
        assert "SIMTEST@V2" in mgr2.active_contexts()
        before2 = state_json(mgr2)
        revoked_call(lambda: mgr2.install_archive(PKG_V1))
        assert state_json(mgr2) == before2
        out["c_fixture_revocation"] = {"blocked": "simtest-v1-support 1.2.0", "v2_untouched": True,
                                       "same_revision_other_version_allowed": "1.3.0-beta.1", "restart_persisted": True}
    with tempfile.TemporaryDirectory(prefix="upd03_r1b_") as td:
        root = Path(td)
        # ZH: 通道范围：带通道的撤回只作用于该通道；无通道撤回作用于所有通道。 EN: Channel scope: a channeled revocation applies only to that channel; unchanneled applies to all channels.
        env, _p = own_revocation_env(root, [{"id": "TST-ext", "version": "1.3.0", "channel": "beta"}], name="rev_beta.json")
        mgr = C.ComponentManager(root / "data", trust=CT.TRUST)
        mgr.absorb_component_catalog("rev-beta", env)
        assert not mgr.is_package_revoked("TST-ext", "1.3.0", "stable")
        assert mgr.is_package_revoked("TST-ext", "1.3.0", "beta")
        board = CT.default_board()
        _is, stable_path = U.make_package(root / "stable", board, "1.3.0", package_id="TST-ext")
        _ib, beta_path = U.make_package(root / "beta", board, "1.3.0", package_id="TST-ext", channel="beta")
        mgr.install_archive(stable_path)
        before = state_json(mgr)
        revoked_call(lambda: mgr.install_archive(beta_path, allow_beta=True))
        assert state_json(mgr) == before and mgr.registry["components"]["TST@V1"]["current"]["channel"] == "stable"
        env_all, _p2 = own_revocation_env(root, [{"id": "TST-ext", "version": "1.3.0"}], name="rev_all.json")
        mgr_all = C.ComponentManager(root / "data2", trust=CT.TRUST)
        mgr_all.absorb_component_catalog("rev-all", env_all)
        assert mgr_all.is_package_revoked("TST-ext", "1.3.0", "stable") and mgr_all.is_package_revoked("TST-ext", "1.3.0", "beta")
        out["channel_scope"] = {"beta_only_blocks_beta": True, "stable_installed": True, "no_channel_blocks_both": True}
    with tempfile.TemporaryDirectory(prefix="upd03_r1c_") as td:
        root = Path(td)
        # ZH: 信任用途隔离：测试密钥的撤回不约束另一信任配置下的包；篡改的撤回库被忽略。 EN: Trust-purpose isolation: test-key revocations never constrain another trust configuration; tampered store is ignored.
        env, _p = own_revocation_env(root, [{"id": "TST-ext", "version": "1.3.0"}])
        mgr_a = C.ComponentManager(root / "data", trust=CT.TRUST)
        mgr_a.absorb_component_catalog("rev-a", env)
        assert mgr_a.is_package_revoked("TST-ext", "1.3.0", "stable")
        key_b = Ed25519PrivateKey.generate()
        pub_b = key_b.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        trust_b = {"environment": "test", "keys": {"own-key": pub_b}}
        mgr_b = C.ComponentManager(root / "data", trust=trust_b)
        assert not mgr_b.is_package_revoked("TST-ext", "1.3.0", "stable"), mgr_b.recovered
        archive = CT.build_arboard(board=CT.default_board(), profiles=[CT.default_profile(CT.default_board())],
                                   package_id="TST-ext", version="1.3.0", sign_key=key_b, key_id="own-key")
        bp = root / "own-signed.arboard"; bp.write_bytes(archive)
        mgr_b.install_archive(bp)
        assert "TST@V1" in mgr_b.registry["components"]
        store = root / "data/extensions/revocations.json"
        doc = json.loads(store.read_text(encoding="utf-8"))
        env0 = doc["catalogs"][0]["envelope"]
        env0["sig_b64"] = ("A" if env0["sig_b64"][0] != "A" else "B") + env0["sig_b64"][1:]
        store.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        # ZH: 直接把签名破坏的库放到干净数据目录验证拒绝。 EN: Put a tampered store under a clean data dir to verify rejection.
        tampered = copy.deepcopy(doc); tampered["catalogs"][0]["envelope"]["payload_b64"] = "AAAA"
        (root / "data3/extensions").mkdir(parents=True, exist_ok=True)
        (root / "data3/extensions/revocations.json").write_text(json.dumps(tampered, ensure_ascii=False), encoding="utf-8")
        mgr_d = C.ComponentManager(root / "data3", trust=CT.TRUST)
        assert not mgr_d.is_package_revoked("TST-ext", "1.3.0", "stable")
        out["trust_scope"] = {"other_trust_ignored": True, "other_trust_package_installed": True, "tampered_store_ignored": True}
    with tempfile.TemporaryDirectory(prefix="upd03_r1d_") as td:
        root = Path(td)
        # ZH: 已有有效缓存后离线重启：在真实默认缓存位置写入并通过默认 MainWindow 启动吸收撤回，无需打开扩展页或联网。 EN: Offline restart after a valid cache: write at the real default cache location and start a default MainWindow to absorb revocations without opening Extensions or networking.
        from PySide6.QtCore import QStandardPaths
        from arrayreader.firmware_service import FirmwareService
        cache_root = Path(QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation)) / "component_catalog"
        cache = C.ComponentCatalogCache(cache_root, trust=C_TRUST)
        saved_cache = cache.save("https://offline.invalid/boards/catalog.json", env32)
        qs = QSettings(str(root / "settings.ini"), QSettings.IniFormat)
        mgr = C.ComponentManager(root / "components", trust=C_TRUST)
        svc = S.SoftwareUpdateService(qs, root / "swcache", trust=C_TRUST)
        fw = FirmwareService(root / "fwcache")
        w = UI.MainWindow(qs, firmware_service=fw, software_service=svc, components_manager=mgr)
        try:
            assert mgr.is_package_revoked("simtest-v1-support", "1.2.0", "stable")
            before = state_json(mgr)
            assert w._import_component_path(str(PKG_V1)) is False
            assert state_json(mgr) == before and mgr.registry["components"] == {}
            assert tr("ui.extensions.revoked_error") in w.ext_status_label.text(), w.ext_status_label.text()
        finally:
            T.close_window(w)
            try:
                Path(saved_cache).unlink(missing_ok=True)
            except OSError:
                pass
        out["offline_cache_restart"] = {"startup_absorbed": True, "offline_import_blocked": True, "registry": "unchanged"}
    with tempfile.TemporaryDirectory(prefix="upd03_r1e_") as td:
        # ZH: 无任何目录/缓存的首次离线使用仍可安装。 EN: First offline use with no catalog/cache can still install.
        mgr = C.ComponentManager(Path(td) / "data", trust=C_TRUST)
        mgr.install_archive(PKG_V1)
        assert "SIMTEST@V1" in mgr.active_contexts()
        out["no_catalog_offline"] = True
    return out


def test_r1_activation_entrances_and_restart():
    board = CT.default_board()
    out = {}
    with tempfile.TemporaryDirectory(prefix="upd03_r1f_") as td:
        root = Path(td)
        _i12, p12 = U.make_package(root / "dist", board, "1.2.0", package_id="TST-ext")
        _i13, p13 = U.make_package(root / "dist", board, "1.3.0", package_id="TST-ext")
        env, _p = own_revocation_env(root, [{"id": "TST-ext", "version": "1.3.0"}])
        mgr = C.ComponentManager(root / "data", trust=CT.TRUST)
        mgr.install_archive(p12)
        mgr.acquire_lock("TST@V1", "session")
        assert mgr.install_archive(p13)["staged"] is True
        mgr.absorb_component_catalog("rev", env)
        revoked_call(lambda: mgr.commit_pending("TST", "V1"), "component_locked")
        mgr.release_lock("TST@V1", "session")
        before = state_json(mgr)
        revoked_call(lambda: mgr.commit_pending("TST", "V1"))
        assert state_json(mgr) == before, "rejected commit must not mutate registry"
        out["pending_then_revoked"] = {"commit_refused": True, "registry_unchanged": True,
                                       "pending": "1.3.0", "current": "1.2.0"}
        # ZH: 重启后暂存撤回版本不自动提升，仍可拒绝确认。 EN: After restart a revoked pending version is not promoted and confirmation is still refused.
        mgr_r = C.ComponentManager(root / "data", trust=CT.TRUST)
        assert mgr_r.registry["components"]["TST@V1"]["current"]["version"] == "1.2.0"
        assert mgr_r.registry["components"]["TST@V1"]["pending"]["version"] == "1.3.0"
        before_r = state_json(mgr_r)
        revoked_call(lambda: mgr_r.commit_pending("TST", "V1"))
        assert state_json(mgr_r) == before_r
        out["pending_restart"] = {"not_auto_promoted": True, "commit_refused": True}
    with tempfile.TemporaryDirectory(prefix="upd03_r1g_") as td:
        root = Path(td)
        _i12, p12 = U.make_package(root / "dist", board, "1.2.0", package_id="TST-ext")
        _i13, p13 = U.make_package(root / "dist", board, "1.3.0", package_id="TST-ext")
        env12, _p = own_revocation_env(root, [{"id": "TST-ext", "version": "1.2.0"}])
        mgr = C.ComponentManager(root / "data", trust=CT.TRUST)
        mgr.install_archive(p12); mgr.install_archive(p13)
        assert mgr.registry["components"]["TST@V1"]["previous"]["version"] == "1.2.0"
        mgr.absorb_component_catalog("rev12", env12)
        before = state_json(mgr)
        revoked_call(lambda: mgr.rollback("TST", "V1"))
        assert state_json(mgr) == before
        out["rollback_to_revoked"] = {"refused": True, "current_still": "1.3.0", "previous_still": "1.2.0"}
    with tempfile.TemporaryDirectory(prefix="upd03_r1h_") as td:
        root = Path(td)
        _i12, p12 = U.make_package(root / "dist", board, "1.2.0", package_id="TST-ext")
        env12, _p = own_revocation_env(root, [{"id": "TST-ext", "version": "1.2.0"}])
        mgr = C.ComponentManager(root / "data", trust=CT.TRUST)
        mgr.install_archive(p12); mgr.disable("TST", "V1")
        mgr.absorb_component_catalog("rev12", env12)
        before = state_json(mgr)
        revoked_call(lambda: mgr.enable("TST", "V1"))
        assert state_json(mgr) == before and mgr.registry["components"]["TST@V1"]["enabled"] is False
        out["enable_revoked"] = {"refused": True, "registry_unchanged": True}
    with tempfile.TemporaryDirectory(prefix="upd03_r1i_") as td:
        root = Path(td)
        _i12, p12 = U.make_package(root / "dist", board, "1.2.0", package_id="TST-ext")
        env12, _p = own_revocation_env(root, [{"id": "TST-ext", "version": "1.2.0"}])
        mgr = C.ComponentManager(root / "data", trust=CT.TRUST)
        mgr.install_archive(p12)
        mgr.absorb_component_catalog("rev12", env12)
        # ZH: 运行中会话持有锁时不被撤回打断，解锁并重启后不再可用。 EN: A locked running session is not interrupted; after unlock and restart it is no longer usable.
        mgr.acquire_lock("TST@V1", "session")
        assert "TST@V1" in mgr.active_contexts()
        mgr.release_lock("TST@V1", "session")
        assert "TST@V1" not in mgr.active_contexts()
        mgr_r = C.ComponentManager(root / "data", trust=CT.TRUST)
        assert "TST@V1" not in mgr_r.active_contexts()
        res = mgr_r.resolve_board(4242, "V1", source="sim", map_id=77, rows=4, cols=4, protocol_minor=1, app_version="1.2.0")
        assert res["ok"] is False
        assert mgr_r.registry["components"]["TST@V1"]["current"]["version"] == "1.2.0"
        assert next(c for c in mgr_r.list_components() if c.get("identity") == "TST@V1")["revoked"] is True
        out["restart_recovery"] = {"running_locked_session_kept": True, "unlocked_restart_not_active": True,
                                   "current_files_preserved": True}
    return out


def test_r1_ui_revocation_online_and_active_session():
    out = {}
    with tempfile.TemporaryDirectory(prefix="upd03_r1j_") as td:
        root = Path(td)
        w, qs, svc, mgr = U.make_win(root, trust=C_TRUST)
        try:
            assert w.set_language("zh-CN", persist=False)
            local = root / "catalog.json"; shutil.copyfile(CAT31, local)
            U.goto_extensions(w)
            w.ext_source_edit.setText(str(local)); items = U.click_catalog_check(w, timeout=5.0)
            assert len(items) == 5 and w._ext_catalog_doc["sequence"] == 31
            assert w._import_component_path(str(PKG_V1))
            T.pump(timeout=0.15); w.refresh(); T.pump(timeout=0.1)
            b = add_board(w, 71)
            assert b.component_external and b.controllable
            ok, msg = w.engine.start_capture(b.key, mode=2, mhz=10000)
            assert ok, msg
            assert T.pump(lambda: b.session is not None and b.session.active, 4.0)
            assert T.pump(lambda: w._locked_boards.get(b.key) == "SIMTEST@V1", 3.0)
            sess = b.session
            shutil.copyfile(CAT32, local)
            QTest.mouseClick(w.ext_check_btn, Qt.LeftButton)
            assert T.pump(lambda: not w._ext_catalog_loading and (w._ext_catalog_doc or {}).get("sequence") == 32, 4.0)
            T.pump(timeout=0.2)
            assert mgr.is_package_revoked("simtest-v1-support", "1.2.0", "stable")
            assert not any(i.get("id") == "simtest-v1-support" and i.get("version") == "1.2.0" for i in w._ext_catalog_items)
            # ZH: 运行中会话仍在采集，撤回知识不触发停止/重连。 EN: The running session keeps capturing; revocation knowledge does not stop or reconnect it.
            assert b.session is sess and sess.active and b.state == "capturing", (b.state, b.last_error)
            assert mgr.is_locked("SIMTEST@V1")
            frames0 = sess.frames; assert T.pump(lambda: sess.frames > frames0, 2.0)
            out["active_session_after_revocation"] = {"still_active": True, "lock_kept": True, "frames_advanced": True}
            # ZH: 用户主动停止后才释放锁并立即变为只读。 EN: Only after the user stops does the lock release and the board become read-only.
            QTest.mouseClick(w.main_btn, Qt.LeftButton)
            assert T.pump(lambda: not (b.session and b.session.active), 4.0)
            assert T.pump(lambda: b.key not in w._locked_boards and not b.component_external, 3.0), (w._locked_boards, b.component_external)
            w.refresh(); T.pump(timeout=0.1)
            assert not b.controllable and b.readonly_reason
            assert w.main_btn.isEnabled() is False
            assert w.engine.start_capture(b.key, mode=2, mhz=10000)[0] is False
            out["stop_then_readonly"] = True
        finally:
            T.close_window(w)
    with tempfile.TemporaryDirectory(prefix="upd03_r1j2_") as td:
        root = Path(td)
        w, qs, svc, mgr = U.make_win(root, trust=C_TRUST)
        try:
            local = root / "catalog.json"; shutil.copyfile(CAT31, local)
            U.goto_extensions(w)
            w.ext_source_edit.setText(str(local)); U.click_catalog_check(w, timeout=5.0)
            assert w._import_component_path(str(PKG_V1))
            T.pump(timeout=0.15); w.refresh(); T.pump(timeout=0.1)
            idle = add_board(w, 72)
            assert idle.component_external and idle.controllable
            # ZH: 空闲板在目录吸收新撤回后的下一次刷新即重算为只读（活动会话场景见上一段）。 EN: An idle board is recomputed read-only on the next refresh after new revocations are absorbed (the active-session case is above).
            shutil.copyfile(CAT32, local)
            QTest.mouseClick(w.ext_check_btn, Qt.LeftButton)
            assert T.pump(lambda: not idle.component_external and not idle.controllable, 4.0), (idle.component_external, idle.controllable, idle.readonly_reason)
            assert w.engine.start_capture(idle.key, mode=2, mhz=10000)[0] is False
            out["idle_board_after_revocation"] = {"external": idle.component_external, "controllable": idle.controllable, "engine_start": False}
        finally:
            T.close_window(w)
    with tempfile.TemporaryDirectory(prefix="upd03_r1k_") as td:
        root = Path(td)
        w, qs, svc, mgr = U.make_win(root, trust=C_TRUST)
        real_dl = UI.download_verified_asset
        entered, release = threading.Event(), threading.Event()
        held = []
        def slow_download(asset, target_dir, **kw):
            target_dir = Path(target_dir); target_dir.mkdir(parents=True, exist_ok=True)
            p = target_dir / ("held-" + uuid.uuid4().hex + ".arboard")
            p.write_bytes(PKG_V1.read_bytes())
            held.append(p)
            entered.set(); release.wait(5.0)
            return p
        UI.download_verified_asset = slow_download
        try:
            local = root / "catalog.json"; shutil.copyfile(CAT31, local)
            U.goto_extensions(w)
            w.ext_source_edit.setText(str(local)); items = U.click_catalog_check(w, timeout=5.0)
            assert len(items) == 5
            U.select_ext_row(w, lambda r: r["kind"] == "catalog" and r["board_id"] == "SIMTEST" and r["revision"] == "V1"
                             and r.get("board_channels") == "stable")
            assert w.ext_action_install.isEnabled()
            QTest.mouseClick(w.ext_action_install, Qt.LeftButton)
            assert entered.wait(4.0), "download did not start"
            shutil.copyfile(CAT32, local)
            QTest.mouseClick(w.ext_check_btn, Qt.LeftButton)
            assert T.pump(lambda: mgr.is_package_revoked("simtest-v1-support", "1.2.0", "stable"), 4.0)
            assert w._ext_install_state.get("running") is True, "catalog refresh must not cancel the download before the final trust check"
            release.set(); U.wait_install(w)
            assert w._ext_install_state.get("error_code") == "revoked", w._ext_install_state
            assert mgr.registry.get("components") == {}
            assert held  # ZH: 下载确实开始；注册表必须为空。 EN: The download did start; registry must stay empty.
            out["revocation_during_download"] = {"final_code": "revoked", "registry": "unchanged", "download_not_precancelled": True}
        finally:
            UI.download_verified_asset = real_dl; release.set(); T.pump(timeout=0.1); T.close_window(w)
    return out


def test_r2_live_sync_view_replay_and_english():
    out = {}
    with tempfile.TemporaryDirectory(prefix="upd03_r2a_") as td:
        root = Path(td)
        w, qs, svc, mgr = U.make_win(root, trust=C_TRUST)
        try:
            assert w.set_language("zh-CN", persist=False)
            U.goto_extensions(w)
            w.ext_source_edit.setText(str(CAT31)); U.click_catalog_check(w, timeout=5.0)
            assert w._import_component_path(str(PKG_V1)) and w._import_component_path(str(PKG_V2))
            T.pump(timeout=0.15)
            b1 = add_board(w, 61, "V1"); b2 = add_board(w, 62, "V2")
            w.ext_search.setText("SIM")
            idx = w.ext_filter.findData("compatible"); assert idx >= 0
            w.ext_filter.setCurrentIndex(idx)
            T.pump(timeout=0.12)
            w.ext_tree.setFixedHeight(120); T.pump(timeout=0.12)
            row = U.select_ext_row(w, lambda r: r["kind"] == "external" and r["board_id"] == "SIMTEST" and r["revision"] == "V1")
            bar = w.ext_tree.verticalScrollBar(); assert bar.maximum() > 0, (bar.maximum(), w.ext_tree.height())
            bar.setValue(max(1, bar.maximum() // 2)); scroll0 = bar.value()
            w.ext_tree.setFocus(); T.pump(timeout=0.06)
            assert w.ext_tree.hasFocus()
            assert w.engine.start_capture(b1.key, mode=2, mhz=10000)[0] is True
            assert T.pump(lambda: b1.session is not None and b1.session.active, 4.0)
            assert T.pump(lambda: (w._ext_current or {}).get("locked") is True, 3.0)
            cur = w._ext_current
            assert cur.get("identity") == "SIMTEST@V1" and cur.get("locked") is True
            assert w.ext_search.text() == "SIM" and w.ext_filter.currentData() == "compatible"
            assert w.ext_tree.currentItem() is not None
            assert w.ext_tree.verticalScrollBar().value() == scroll0, (bar.value(), scroll0)
            assert w.ext_tree.hasFocus(), "extension tree focus was lost on lock sync"
            for attr in ("ext_action_toggle", "ext_action_uninstall", "ext_action_rollback", "ext_action_restore", "ext_action_commit"):
                btn = getattr(w, attr)
                if btn.isVisible():
                    assert not btn.isEnabled(), attr
                    if attr != "ext_action_commit":  # ZH: 确认启用尚无暂存版本，因此提示以“无暂存版本”为准。 EN: Commit has no pending version, so the no-pending reason takes precedence.
                        assert btn.toolTip() == tr("ui.extensions.tip.locked"), (attr, btn.toolTip())
            assert not w.ext_action_commit.isEnabled() and w.ext_action_commit.toolTip() == tr("ui.extensions.tip.no_pending")
            out["focus_search_filter_selection_scroll"] = True
            # ZH: 锁定期间暂存升级后仍选中 V1，不切到内置 L1。 EN: Staging under lock keeps V1 selected instead of jumping to built-in L1.
            # ZH: 使用 C 已签名的 V1 beta 1.3.0-beta.1 作为暂存升级，保持真实包身份 SIMTEST@V1。 EN: Use C's signed V1 beta 1.3.0-beta.1 as the staged upgrade, keeping the real SIMTEST@V1 package identity.
            if not w.ext_allow_test.isChecked():
                QTest.mouseClick(w.ext_allow_test, Qt.LeftButton); T.pump(timeout=0.1)
            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(PKG_V1_BETA), "*.arboard")):
                QTest.mouseClick(w.ext_import_btn, Qt.LeftButton)
            assert T.pump(lambda: (w._ext_current or {}).get("pending_version") == "1.3.0-beta.1", 2.0), w._ext_current
            assert w._ext_current.get("identity") == "SIMTEST@V1" and w._ext_current.get("locked") is True
            assert w.ext_action_commit.isEnabled() is False and w.ext_action_commit.toolTip() == tr("ui.extensions.tip.locked")
            # ZH: 英文切换后锁定原因与列表状态同步。 EN: After switching to English the locked reasons and row status follow.
            w.set_language("en-US", persist=False); T.pump(timeout=0.15)
            assert w.ext_action_commit.toolTip() == tr("ui.extensions.tip.locked")
            assert w.ext_search.text() == "SIM" and w.ext_filter.currentData() == "compatible"
            assert (w._ext_current or {}).get("identity") == "SIMTEST@V1"
            assert "In use" in w._ext_current.get("status", "") or "locked" in w._ext_current.get("status", "").lower(), w._ext_current.get("status")
            w.set_language("zh-CN", persist=False); T.pump(timeout=0.15)
            # ZH: 录盘通过真实工具栏按钮进入/退出，锁保持且当前行仍为同一组件。 EN: Recording starts/stops via the real toolbar button; the lock and selected row remain on the same component.
            w._select_board(b1.key); w.refresh(); T.pump(timeout=0.1)
            QTest.mouseClick(w.record_btn, Qt.LeftButton)
            assert T.pump(lambda: b1.recorder is not None, 3.0)
            T.pump(timeout=0.25)
            rec_dir = b1.recording_dir
            assert (w._ext_current or {}).get("identity") == "SIMTEST@V1" and w._ext_current.get("locked") is True
            QTest.mouseClick(w.record_btn, Qt.LeftButton)
            assert T.pump(lambda: b1.recorder is None, 3.0)
            T.pump(timeout=0.15)
            # 任务07：结束录制只生成待保存草稿，不自动保存；关闭非模态保存面板（稍后处理）后继续检查扩展页焦点/滚动保持。
            for _p in list(getattr(w, "_save_panels", {}).values()):
                try:
                    _p.later_btn.click()
                except Exception:
                    pass
            T.pump(timeout=0.1)
            assert w._ext_current.get("locked") is True
            # ZH: 用引擎停止制造锁状态变化（真实按钮停采另见 02 生命周期用例），检查原页仍保留选中/搜索/过滤/滚动/焦点。 EN: Engine stop creates a lock-state change (real stop click is in the 02 lifecycle test) to check preserved selection/search/filter/scroll/focus on the same page.
            w.ext_tree.setFocus(); T.pump(timeout=0.06)
            scroll1 = w.ext_tree.verticalScrollBar().value()
            w.engine.stop_capture(b1.key)
            assert T.pump(lambda: not (b1.session and b1.session.active), 4.0)
            assert T.pump(lambda: (w._ext_current or {}).get("locked") is False, 3.0)
            assert w._ext_current.get("identity") == "SIMTEST@V1"
            assert w.ext_search.text() == "SIM" and w.ext_filter.currentData() == "compatible"
            assert w.ext_tree.verticalScrollBar().value() == scroll1
            # 任务07：关闭非模态保存面板后，离屏平台不会自动激活主窗口；焦点控件仍是扩展树即保持焦点（真实桌面由窗口管理器激活恢复）。
            assert w.focusWidget() is w.ext_tree
            w.refresh(); T.pump(timeout=0.1)
            # ZH: 回放锁：从录制目录进入回放，回到扩展页可见 V1 被锁；退出回放后释放。 EN: Replay lock: enter replay from the recording directory, V1 is locked on Extensions, and exiting replay releases it.
            assert rec_dir and (Path(rec_dir) / "manifest.json").is_file()
            # ZH: 通过欢迎页真实“打开记录”按钮进入回放（仅文件选择器返回临时录制目录）。 EN: Enter replay through the real welcome-page Open recording button (the file dialog merely returns the temporary recording directory).
            QTest.mouseClick(w.rail_buttons[0], Qt.LeftButton); T.pump(timeout=0.1)
            with patch.object(QFileDialog, "getExistingDirectory", return_value=str(rec_dir)):
                QTest.mouseClick(w.btn_open_record, Qt.LeftButton)
            T.pump(timeout=0.15)
            assert w.recording is not None and w.recording.n > 0
            assert T.pump(lambda: w._locked_boards.get("replay") == "SIMTEST@V1", 3.0), w._locked_boards
            QTest.mouseClick(w.rail_extensions, Qt.LeftButton); T.pump(timeout=0.12)
            assert T.pump(lambda: (w._ext_current or {}).get("identity") == "SIMTEST@V1" and w._ext_current.get("locked") is True, 3.0), w._ext_current
            assert w.ext_action_toggle.isEnabled() is False and w.ext_action_toggle.toolTip() == tr("ui.extensions.tip.locked")
            QTest.mouseClick(w.rail_buttons[1], Qt.LeftButton); T.pump(timeout=0.1)
            assert w.hm_exit_btn.isEnabled(), "replay exit button must stay available"
            QTest.mouseClick(w.hm_exit_btn, Qt.LeftButton); T.pump(timeout=0.15)
            QTest.mouseClick(w.rail_extensions, Qt.LeftButton)
            assert T.pump(lambda: "replay" not in w._locked_boards and (w._ext_current or {}).get("locked") is False, 3.0), (w._locked_boards, w._ext_current)
            assert w.ext_action_toggle.isEnabled()
            assert mgr.lock_state() == {}, mgr.lock_state()
            out["replay_lock"] = {"entered_locked": True, "exit_button_enabled": True, "released": True}
            out["staging_keeps_identity"] = True
            # ZH: 清理该合成暂存包，避免它影响文件末尾的锁断言。 EN: Remove the synthetic staged package so it does not affect final lock assertions.
            mgr.uninstall("SIMTEST", "V1"); mgr.uninstall("SIMTEST", "V2"); w.refresh(); T.pump(timeout=0.1)
            return out
        finally:
            T.close_window(w)


def test_r2_control_gating_and_disabled_style():
    out = {}
    old_style = APP.style().objectName()
    APP.setStyle("Fusion")
    try:
        with tempfile.TemporaryDirectory(prefix="upd03_r2b_") as td:
            root = Path(td)
            w, qs, svc, mgr = U.make_win(root)
            try:
                assert w.set_language("zh-CN", persist=False); w.refresh(); T.pump(timeout=0.1)
                assert not w.main_btn.isEnabled() and w.main_btn.toolTip() == tr("ui.controls.start.disabled.no_board")
                assert not w.main_btn.isEnabled()
                assert not w.rate_editor.state_snapshot().get("input_enabled", True) and not w.mode_combo.isEnabled()
                vb = simmod.make_l1(roles=(1,))
                w.engine.add_simulator(vb)
                assert T.pump(lambda: bool(w.engine.boards) and all(b.info for b in w.engine.boards.values()), 4.0)
                b = list(w.engine.boards.values())[0]
                w._select_board(b.key); w.refresh(); T.pump(timeout=0.1)
                assert w.main_btn.isEnabled() and w.rate_editor.is_valid() and w.mode_combo.isEnabled()
                assert not w.dir_combo.isEnabled() and w.dir_combo.toolTip() == tr("ui.controls.dir.disabled.unidirectional")
                QTest.mouseClick(w.main_btn, Qt.LeftButton)
                assert T.pump(lambda: b.session is not None and b.session.active, 4.0), (b.state, b.last_error)
                w.refresh(); T.pump(timeout=0.1)
                assert w.main_btn.isEnabled() and "停止" in w.main_btn.text()
                # 09: while capturing, mode/direction stay locked but the rate editor stays editable to prepare "调整帧率…".
                assert w.rate_editor.state_snapshot().get("input_enabled") is True and not w.mode_combo.isEnabled()
                assert w.mode_combo.toolTip() == tr("ui.controls.settings.disabled.capturing")
                assert w.dir_combo.toolTip() == tr("ui.controls.dir.disabled.capturing")
                assert w.record_btn.isEnabled()
                QTest.mouseClick(w.main_btn, Qt.LeftButton)
                assert T.pump(lambda: not (b.session and b.session.active), 4.0)
                w.refresh(); T.pump(timeout=0.12)
                assert w.main_btn.isEnabled() and w.rate_editor.is_valid() and w.mode_combo.isEnabled()
                unknown = add_board(w, 81, "V1")
                assert not unknown.component_external
                assert not w.main_btn.isEnabled()
                assert "未登记的板型" in w.main_btn.toolTip(), w.main_btn.toolTip()
                assert not w.rate_editor.state_snapshot().get("input_enabled", True)
                assert tr("ui.controls.settings.disabled.readonly", _0=unknown.readonly_reason) == w.mode_combo.toolTip()
                assert unknown.readonly_reason in w.rate_editor.state_snapshot().get("state_text", "")
                assert not w.record_btn.isEnabled()
                assert w.engine.start_capture(unknown.key, mode=2, mhz=10000)[0] is False
                # ZH: 六主题下 same control enabled/disabled 渲染必须不同。 EN: In all six themes the same control must render differently when enabled versus disabled.
                themes = []
                compare = {}
                for th in ("graphite", "paper", "lavender", "ocean", "contrast", "contrast-light"):
                    w._apply_theme(th, persist=False); T.pump(timeout=0.12)
                    def different(btn):
                        old = btn.isEnabled()
                        def snap(en):
                            btn.setEnabled(en); APP.processEvents(); return btn.grab().toImage()
                        on, off = snap(True), snap(False)
                        btn.setEnabled(old); APP.processEvents()
                        return on != off
                    rec_diff, dir_diff = different(w.record_btn), different(w.dir_combo)
                    assert rec_diff and dir_diff, (th, rec_diff, dir_diff)
                    compare[th] = [rec_diff, dir_diff]; themes.append(th)
                w._apply_theme("graphite", persist=False); T.pump(timeout=0.1)
                out.update({"controls": "no-board/read-only disabled, capture stop enabled, settings locked while capturing",
                            "themes_compared": compare, "count": len(themes) * 2})
                return out
            finally:
                T.close_window(w)
    finally:
        APP.setStyle(old_style)


def test_r3_discovery_names_and_other_board_management():
    out = {}
    with tempfile.TemporaryDirectory(prefix="upd03_r3a_") as td:
        root = Path(td)
        w, qs, svc, mgr = U.make_win(root, trust=C_TRUST)
        try:
            assert w.set_language("zh-CN", persist=False)
            U.goto_extensions(w)
            w.ext_source_edit.setText(str(CAT31)); U.click_catalog_check(w, timeout=5.0)
            b = add_board(w, 75, "V1", rows=6, cols=4)
            assert T.pump(lambda: len(w._ext_catalog_items) >= 5, 3.0)
            w.refresh(); T.pump(timeout=0.15)
            st = {x["board"].key: x for x in w._device_catalog_status()}[b.key]
            assert st["state"] == "candidate" and st["matches"] == [] and st["candidates"], st
            assert w._device_catalog_match() == [] and w._device_catalog_offers()
            assert not w.ext_discovery.isHidden() and w.ext_discovery.text() == tr("ui.extensions.discovery.candidate")
            assert w.engine.start_capture(b.key, mode=2, mhz=10000)[0] is False
            # ZH: 导入 4x4 包后，同一 6x4 板得到已知 geometry_mismatch，不重复推荐。 EN: After a 4x4-only package is installed, the 6x4 board gets known geometry_mismatch and no repeated recommendation.
            assert w._import_component_path(str(PKG_V1))
            T.pump(timeout=0.15); w.refresh(); T.pump(timeout=0.15)
            assert not b.component_external and w._resolve_device(b).get("reason") == "geometry_mismatch", w._resolve_device(b)
            st = {x["board"].key: x for x in w._device_catalog_status()}[b.key]
            assert st["state"] == "incompatible" and "geometry_mismatch" in st["reasons"], st
            assert w.ext_discovery.isHidden() and tr("ui.update.reason.geometry_mismatch") in w.ext_discovery_note.text(), w.ext_discovery_note.text()
            assert not any(item.get("id") == "simtest-v1-support" and item.get("version") == "1.2.0" for _bb, item, _k in w._device_catalog_offers())
            # ZH: 用户仍可为其他板管理离线包：为 V2 安装目录包，当前 V1 板的错配不影响。 EN: Users can still manage packages for other boards: install the V2 catalog package while the current V1 board remains mismatched.
            U.select_ext_row(w, lambda r: r["kind"] == "catalog" and r["board_id"] == "SIMTEST" and r["revision"] == "V2")
            assert w.ext_action_install.isEnabled(), w.ext_action_install.toolTip()
            QTest.mouseClick(w.ext_action_install, Qt.LeftButton); U.wait_install(w)
            assert "SIMTEST@V2" in mgr.registry["components"]
            out["geometry_candidate_to_incompatible"] = {"candidate_before_install": True, "geometry_mismatch_after": True,
                                                         "not_repeated": True, "other_board_package_installable": True}
            # ZH: 已验证外部板的显示：板型、修订、短号、模拟标记；别名优先。 EN: Verified external board display includes type, revision, short id and simulated marker; alias wins.
            bv1 = add_board(w, 76, "V1", rows=4, cols=4)
            bv2 = add_board(w, 77, "V2", rows=4, cols=4)
            w.refresh(); T.pump(timeout=0.2)
            t1, t2 = w.engine.board_display(bv1), w.engine.board_display(bv2)
            assert "SIMTEST V1 #" + bv1.uid_hex[-4:] in t1 and tr("msg.b63d8b5e42b9") in t1, t1
            assert "SIMTEST V2 #" + bv2.uid_hex[-4:] in t2 and tr("msg.b63d8b5e42b9") in t2, t2
            assert "未知 4242" not in t1 + t2
            bv1.alias = "我的板"; w.refresh(); T.pump(timeout=0.1)
            assert w.engine.board_display(bv1) == "我的板"
            # ZH: SIM 包不能确认支持串口实物板。 EN: A simulation-only package can never confirm a serial physical board.
            fake = SimpleNamespace(key="fake:SERIAL", model=4242, source="serial", info_serial=1, uid_hex="A1B2C3D4",
                                   alias="", component_external=False, controllable=False, readonly_reason="",
                                   info=SimpleNamespace(model=4242, hw_revision="V1", rows=4, cols=4, map_id=77,
                                                        minor=1, app_version="1.2.0", caps=7))
            w.engine.boards[fake.key] = fake
            try:
                assert w._resolve_device(fake).get("reason") == "simulation_only"
                w._refresh_discovery_link(); T.pump(timeout=0.1)
                stf = {x["board"].key: x for x in w._device_catalog_status()}[fake.key]
                assert stf["state"] == "incompatible" and "simulation_only" in stf["reasons"], stf
            finally:
                w.engine.boards.pop(fake.key, None)
            out["names"] = {"v1": t1, "v2": t2, "alias_preserved": True, "serial_sim_only_rejected": True}
            return out
        finally:
            T.close_window(w)


def test_r3_parallel_lifecycle_and_display_refresh():
    with tempfile.TemporaryDirectory(prefix="upd03_r3b_") as td:
        root = Path(td)
        w, qs, svc, mgr = U.make_win(root, trust=C_TRUST)
        try:
            assert w.set_language("zh-CN", persist=False)
            assert w._import_component_path(str(PKG_V1)) and w._import_component_path(str(PKG_V2))
            T.pump(timeout=0.15)
            b1 = add_board(w, 91, "V1"); b2 = add_board(w, 92, "V2")
            assert "SIMTEST V1" in w.engine.board_display(b1) and "SIMTEST V2" in w.engine.board_display(b2)
            assert "SIMTEST V2" in w.engine.board_display(b2)
            ok1, msg1 = w.engine.start_capture(b1.key, mode=2, mhz=10000)
            ok2, msg2 = w.engine.start_capture(b2.key, mode=2, mhz=10000)
            assert ok1 and ok2, (msg1, msg2)
            assert T.pump(lambda: b1.session and b2.session and b1.session.active and b2.session.active, 4.0)
            w.refresh(); T.pump(lambda: set(mgr.lock_state()) == {"SIMTEST@V1", "SIMTEST@V2"}, 3.0)
            assert set(mgr.lock_state()) == {"SIMTEST@V1", "SIMTEST@V2"}, mgr.lock_state()
            w.engine.stop_capture(b1.key)
            assert T.pump(lambda: not (b1.session and b1.session.active), 3.0)
            assert T.pump(lambda: set(mgr.lock_state()) == {"SIMTEST@V2"}, 3.0), mgr.lock_state()
            assert b2.session.active
            # ZH: 空闲禁用 V1 后立即只读，V2 继续运行；解锁再刷新显示。 EN: Disabling idle V1 makes it read-only immediately while V2 keeps running; refresh reflects names after disable.
            mgr.disable("SIMTEST", "V1"); w.refresh(); T.pump(timeout=0.15)
            assert not b1.component_external and not b1.controllable
            assert "SIMTEST V2" in w.engine.board_display(b2) and b2.session.active and b2.component_external
            assert "SIMTEST V1" not in w.engine.board_display(b1)
            w.engine.stop_capture(b2.key)
            assert T.pump(lambda: not (b2.session and b2.session.active), 3.0)
            w.refresh(); T.pump(lambda: not mgr.lock_state(), 3.0)
            assert not mgr.lock_state()
            # ZH: 启用、回退、卸载后的名称/外部状态刷新（C 的 beta 1.3.0-beta.1 作为 V1 更新）。 EN: Refresh display/external state after enable, rollback and uninstall (C beta 1.3.0-beta.1 as V1 update).
            mgr.enable("SIMTEST", "V1"); w.refresh(); T.pump(timeout=0.15)
            assert "SIMTEST V1" in w.engine.board_display(b1) and b1.component_external
            mgr.install_archive(PKG_V1_BETA, allow_beta=True); w.refresh(); T.pump(timeout=0.2)
            assert "SIMTEST V1" in w.engine.board_display(b1)
            row = next(r for r in w._ext_rows() if r["kind"] == "external" and r.get("identity") == "SIMTEST@V1")
            assert row["version"] == "1.3.0-beta.1", row
            mgr.rollback("SIMTEST", "V1"); w.refresh(); T.pump(timeout=0.15)
            row = next(r for r in w._ext_rows() if r["kind"] == "external" and r.get("identity") == "SIMTEST@V1")
            assert row["version"] == "1.2.0" and "SIMTEST V1" in w.engine.board_display(b1)
            mgr.uninstall("SIMTEST", "V1"); w.refresh(); T.pump(timeout=0.15)
            assert "SIMTEST V1" not in w.engine.board_display(b1) and not b1.component_external
            assert "SIMTEST V2" in w.engine.board_display(b2) and b2.component_external
            return {"parallel": True, "locks": ["SIMTEST@V1", "SIMTEST@V2"], "v2_kept_running": True,
                    "refresh_after": ["disable", "enable", "update", "rollback", "uninstall"]}
        finally:
            T.close_window(w)


def test_r4_source_draft_commit_restart_and_requests():
    out = {}
    with tempfile.TemporaryDirectory(prefix="upd03_r4a_") as td:
        root = Path(td)
        # ZH: 临时目录中预置软件源，用于验证组件源清空后不会重启推导旧默认源。 EN: Seed a software source in the temp dir to prove a cleared component source never restarts a derived default.
        sw_dir = root / "software"; sw_dir.mkdir()
        stable_env = T.sw_env("stable", [T.sw_item("1.2.0", "stable")])
        (sw_dir / "stable.json").write_text(json.dumps(stable_env, ensure_ascii=False), encoding="utf-8")
        w, qs, svc, mgr = U.make_win(root)
        local_item, local_path = U.make_package(root / "catalog", CT.default_board(), "1.3.0")
        local_cat, _doc, _env = U.write_catalog(root / "catalog", [local_item])
        fetched = C.fetch_component_catalog(str(local_cat), trust=CT.TRUST, return_envelope=True)
        calls = []
        def fake(src, **kw):
            calls.append(src)
            return fetched
        real_fetch = UI.fetch_component_catalog
        UI.fetch_component_catalog = fake
        try:
            assert w.set_language("zh-CN", persist=False)
            add_board(w, 88, "V1")
            U.goto_extensions(w)
            QTest.mouseClick(w.ext_allow_network, Qt.LeftButton); T.pump(timeout=0.12)
            assert w.ext_allow_network.isChecked()
            assert calls == [], calls
            # ZH: 逐字输入、粘贴、停顿均只改草稿，不发请求、不落盘。 EN: Typing, pasting and pauses only edit the draft: no request and no persistence.
            w.ext_source_edit.setFocus(); w.ext_source_edit.selectAll()
            QTest.keyClicks(w.ext_source_edit, "https://test.invalid/part")
            T.pump(timeout=0.7)
            assert calls == [] and not str(qs.value("extensions/catalog_source", "") or "")
            w.ext_source_edit.insert("2.json"); T.pump(timeout=0.7)
            assert calls == [] and not str(qs.value("extensions/catalog_source", "") or "")
            url1 = "https://test.invalid/part2.json"
            assert w.ext_source_edit.text() == url1 and w._ext_source_dirty()
            assert "未提交" in w.ext_source_note.text()
            w.ext_source_edit.selectAll(); w.ext_source_edit.insert(url1)  # ZH: 整段粘贴同样只改草稿。 EN: Whole-text paste also edits only the draft.
            T.pump(timeout=0.7); assert calls == []
            QTest.keyClick(w.ext_source_edit, Qt.Key_Return)  # ZH: 回车提交并检查一次。 EN: Enter commits and checks once.
            assert T.pump(lambda: len(calls) == 1 and not w._ext_catalog_loading, 3.0), calls
            assert calls == [url1] and str(qs.value("extensions/catalog_source", "")) == url1
            assert len(w._ext_catalog_items) == 1 and not w._ext_source_dirty()
            before_sw = U.save_settings(qs)
            # ZH: 清空只改草稿，不请求、不写设置、不静默回落旧地址。 EN: Clearing only edits the draft: no request, no persistence, no silent old-address fallback.
            w.ext_source_edit.clear(); T.pump(timeout=0.5)
            assert calls == [url1] and str(qs.value("extensions/catalog_source", "")) == url1
            assert w._ext_catalog_source_edit() == "" and w._ext_source_dirty()
            assert "不会自动使用旧地址" in w.ext_source_note.text()
            QTest.keyClick(w.ext_source_edit, Qt.Key_Return)
            assert T.pump(lambda: w._ext_catalog_error == "no_source" and not w._ext_catalog_loading, 2.0)
            assert calls == [url1], calls
            assert str(qs.value("extensions/catalog_source", "")) == "" and str(qs.value("extensions/catalog_source_cleared")) == "1"
            assert w._ext_catalog_items == []
            assert U.changed(before_sw, U.save_settings(qs), "software_updates/") == {}
            # ZH: 清空确认后重启：即使软件源可推导默认目录地址，组件源仍保持为空且不发请求。 EN: Restart after explicit clear: even though the software source could derive a default catalog, the component source stays empty with zero requests.
            old_sw = str(svc.source)
            svc.configure(source=str(sw_dir / "stable.json"), channel="stable", allow_network=False)
            calls.clear()
            w2, qs2, svc2, mgr2 = U.make_win(root, settings=qs)
            try:
                add_board(w2, 89, "V1"); T.pump(timeout=0.3)
                assert calls == [] and w2.ext_source_edit.text() == "" and not w2._ext_source_dirty()
                assert w2._ext_committed_source() == "" and w2._catalog_source() == ""
                out["restart_after_clear"] = {"field": "", "requests": 0, "derived_default_suppressed": True}
            finally:
                T.close_window(w2)
            out["typing_paste_clear"] = {"typing_calls": 0, "paste_calls": 0, "paused_calls": 0, "clear_calls": 0,
                                          "enter_requests": [url1], "clear_keeps_committed_until_enter": True}
            out["settings_isolation"] = True
        finally:
            UI.fetch_component_catalog = real_fetch
            T.close_window(w)
    with tempfile.TemporaryDirectory(prefix="upd03_r4b_") as td:
        root = Path(td)
        local_item, _p = U.make_package(root / "catalog", CT.default_board(), "1.3.0")
        local_cat, _doc, _env = U.write_catalog(root / "catalog", [local_item])
        fetched = C.fetch_component_catalog(str(local_cat), trust=CT.TRUST, return_envelope=True)
        calls = []
        entered, release = threading.Event(), threading.Event()
        def slow(src, **kw):
            calls.append(src); entered.set(); release.wait(5.0); return fetched
        real_fetch = UI.fetch_component_catalog
        UI.fetch_component_catalog = slow
        w, qs, svc, mgr = U.make_win(root)
        try:
            add_board(w, 88, "V1"); U.goto_extensions(w)
            QTest.mouseClick(w.ext_allow_network, Qt.LeftButton); T.pump(timeout=0.1)
            url1, url2 = "https://test.invalid/a.json", "https://test.invalid/b.json"
            w.ext_source_edit.setText(url1)
            QTest.keyClick(w.ext_source_edit, Qt.Key_Return)
            assert entered.wait(3.0), "first source request did not start"
            # ZH: 同一已提交来源重复检查合并为一次请求。 EN: Repeated checks of the same committed source coalesce into one request.
            QTest.mouseClick(w.ext_check_btn, Qt.LeftButton); T.pump(timeout=0.15)
            assert calls == [url1], calls
            # ZH: 修改草稿不取消已提交来源在途请求，也不发半截地址。 EN: Editing a draft neither cancels committed-source work nor requests the partial address.
            w.ext_source_edit.setText(url2); T.pump(timeout=0.4)
            assert calls == [url1] and w._ext_catalog_loading
            # ZH: 撤销联网立即作废在途请求，迟到结果不得回写。 EN: Revoking network consent invalidates the in-flight request; the late result cannot write state.
            QTest.mouseClick(w.ext_allow_network, Qt.LeftButton); T.pump(timeout=0.12)
            assert not w.ext_allow_network.isChecked()
            release.set(); T.pump(timeout=0.5)
            assert w._ext_catalog_error == "no_network" and w._ext_catalog_items == []
            assert calls == [url1], calls and len(calls)
            # ZH: 切源需要提交，撤销授权后重新授权，再提交新源：只对新源发一次请求。 EN: Switching requires commit; after re-granting consent and committing the new source, exactly one request goes to the new source.
            QTest.mouseClick(w.ext_allow_network, Qt.LeftButton); T.pump(timeout=0.1)
            assert w.ext_allow_network.isChecked()
            QTest.mouseClick(w.ext_check_btn, Qt.LeftButton)  # ZH: 此时草稿仍是 url2 与 committed url1 不同，提交并检查新源。 EN: Draft url2 still differs from committed url1, so Check commits and checks the new source.
            assert T.pump(lambda: len(calls) >= 2 and not w._ext_catalog_loading, 3.0), calls
            assert calls == [url1, url2], calls
            assert str(qs.value("extensions/catalog_source", "")) == url2
            assert len(w._ext_catalog_items) == 1 and not w._ext_source_dirty()
            # ZH: 未提交的草稿在重启后丢失，已提交来源保留。 EN: An uncommitted draft is discarded on restart; the committed source remains.
            w.ext_source_edit.setText("https://test.invalid/unsaved.json"); T.pump(timeout=0.2)
            w3, qs3, svc3, mgr3 = U.make_win(root, settings=qs)
            try:
                assert w3.ext_source_edit.text() == url2 and w3._ext_committed_source() == url2 and not w3._ext_source_dirty()
            finally:
                T.close_window(w3)
            out["revoke_switch_late"] = {"merged_same_source": 1, "requests": [url1, url2],
                                         "revoke_late_items": 0, "restart_discards_draft": True}
        finally:
            release.set(); UI.fetch_component_catalog = real_fetch; T.pump(timeout=0.1); T.close_window(w)
    return out


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    tests = [
        ("r1_revocation_scope_and_persistence", test_r1_revocation_scope_and_persistence),
        ("r1_activation_entrances_and_restart", test_r1_activation_entrances_and_restart),
        ("r1_ui_revocation_online_and_active_session", test_r1_ui_revocation_online_and_active_session),
        ("r2_live_sync_view_replay_and_english", test_r2_live_sync_view_replay_and_english),
        ("r2_control_gating_and_disabled_style", test_r2_control_gating_and_disabled_style),
        ("r3_discovery_names_and_other_board_management", test_r3_discovery_names_and_other_board_management),
        ("r3_parallel_lifecycle_and_display_refresh", test_r3_parallel_lifecycle_and_display_refresh),
        ("r4_source_draft_commit_restart_and_requests", test_r4_source_draft_commit_restart_and_requests),
    ]
    for name, fn in tests:
        note(name, fn)
    ok = all(v["passed"] for v in RES.values())
    out = {"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES), "results": RES}
    (OUT / "rework03_test_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"],
                      "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
