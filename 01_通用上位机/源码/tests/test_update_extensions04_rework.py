"""ZH: 更新扩展04 返修回归：Q1 条目级撤回进入可信撤回库并覆盖全入口，Q2 firmware_max 缺省/null 统一判定，Q3 解锁后暂存文案与状态栏同步。
EN: Update/Extensions 04 rework regression: Q1 item-level revocations enter the trusted store and cover every activation entry, Q2 unified optional firmware_max handling, Q3 staged wording and status bar sync after unlock.

Run: python -B tests/test_update_extensions04_rework.py (offscreen Qt, local simulated fixtures only).
"""
from __future__ import annotations

import copy, hashlib, json, sys, tempfile, threading, traceback, uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
sys.path.insert(0, str(SRC)); sys.path.insert(0, str(HERE))
OUT = ROOT / "08_验证" / "待复验" / "更新扩展04" / "host" / "evidence"

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from PySide6.QtCore import QStandardPaths, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QFileDialog

from arrayreader import components as C
from arrayreader import firmware as F
from arrayreader import software_update as S
from arrayreader.i18n import tr
from arrayreader.ui import mainwindow as UI
import test_update_extensions01_components as CT
import test_update_extensions01_integration as T
import test_update_extensions02_ui as U

APP = T.APP
FIX = U.FIX
C_TRUST = U.C_TRUST
RES = {}
KEEP = object()
MISSING = object()


def note(name, fn):
    try:
        RES[name] = {"passed": True, "detail": fn() or ""}
    except Exception as exc:
        RES[name] = {"passed": False, "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()}


def add_board(w, uid=73, revision="V1", rows=4, cols=4, model=4242, app_version="1.2.0", map_id=77):
    e = w.engine
    vb = T.simmod.VirtualBoard(model=model, uid=bytes([uid]) * 12, rows=rows, cols=cols, minor=1, fmt=1,
                              map_id=map_id, app_version=app_version, hw_revision=revision, roles=(1,),
                              max_acq=10000, max_port=10000, caps=7)
    n = len(e.boards)
    e.add_simulator(vb)
    assert T.pump(lambda: len(e.boards) > n and all(b.info for b in e.boards.values()), 4.0)
    b = next(b for b in e.boards.values() if b.info.hw_revision == revision and b.info.rows == rows)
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


def write_json(name, data):
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / name).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def item_catalog_env(root, item, *, seq=1, revoked=None):
    return U.write_catalog(Path(root), [item], doc_extra={"sequence": seq, "revoked": list(revoked or [])})


def signed_pair(root, *, seq=1, version="1.2.0", package_id="TST-ext", compat=None, item_set=None, item_drop=()):
    # ZH: 构造固件/主机范围可分别控制的签名包与目录项，供本轮边界与不一致反例使用。 EN: Build a signed package and catalog item with independently controlled firmware/host bounds for boundary and mismatch cases.
    root = Path(root); root.mkdir(parents=True, exist_ok=True)
    board = CT.default_board()
    pack = {"host_min": "1.0.0", "host_max": "1.99.0", "protocol_range": ["1.0", "1.0"],
            "firmware_min": "1.0.0", "firmware_max": "1.99.0"}
    pack.update(compat or {})
    pack = {k: v for k, v in pack.items() if v is not MISSING}
    archive = CT.build_arboard(board=board, profiles=[CT.default_profile(board)], package_id=package_id,
                               version=version, compatibility=pack)
    pkg = root / ("%s-%s.arboard" % (package_id, version))
    pkg.write_bytes(archive)
    seed_compat = {"host_min": pack.get("host_min", "1.0.0"), "host_max": pack.get("host_max", "1.99.0"),
                   "firmware_min": pack.get("firmware_min", "1.0.0"), "firmware_max": pack.get("firmware_max", "1.99.0")}
    with patch.dict(U.COMPAT, seed_compat):
        item, _seed_pkg = U.make_package(root / ("seed_" + uuid.uuid4().hex[:6]), board, version, package_id=package_id)
    item["assets"][0].update({"filename": pkg.name, "url": pkg.name, "bytes": len(archive),
                              "sha256": hashlib.sha256(archive).hexdigest()})
    item.update(item_set or {})
    for key in item_drop:
        item.pop(key, None)
    cat, doc, env = U.write_catalog(root, [item], doc_extra={"sequence": seq})
    return item, pkg, cat, doc, env


def click_ext_row(w, identity):
    # ZH: 真实点击扩展树行，不调用刷新辅助函数。 EN: Click the real Extensions tree row without calling any refresh helper.
    idx = next(i for i, r in enumerate(w._ext_entries) if r.get("kind") == "external" and r.get("identity") == identity)
    it = w.ext_tree.topLevelItem(idx)
    w.ext_tree.scrollToItem(it)
    T.pump(timeout=0.05)
    QTest.mouseClick(w.ext_tree.viewport(), Qt.LeftButton, Qt.NoModifier, w.ext_tree.visualItemRect(it).center())
    T.pump(timeout=0.1)
    assert w._ext_current is not None and w._ext_current.get("identity") == identity, w._ext_current
    return w._ext_current


def click_import(w, pkg):
    with patch.object(UI.QFileDialog, "getOpenFileName", return_value=(str(pkg), "*.arboard")):
        QTest.mouseClick(w.ext_import_btn, Qt.LeftButton)
    T.pump(timeout=0.2)


def test_q1_item_store_scope_dedup_withdrawn_and_reopen():
    out = {}
    board = CT.default_board()
    with tempfile.TemporaryDirectory(prefix="upd04_q1a_") as td:
        root = Path(td)
        item, pkg = U.make_package(root / "pkg", board, "1.2.0")
        cat, doc, env = item_catalog_env(root / "cat", item, seq=1)
        item["status"] = "revoked"
        cat, doc, env = item_catalog_env(root / "cat", item, seq=2)
        cache = C.ComponentCatalogCache(root / "cache", trust=CT.TRUST)
        cache.save("https://offline.invalid/catalog.json", env)
        cached = cache.load("https://offline.invalid/catalog.json")
        assert cached["state"] == "valid" and cached["envelope"] is not None
        mgr = C.ComponentManager(root / "data", trust=CT.TRUST)
        mgr.absorb_component_catalog("cached-source", cached["envelope"])
        assert mgr.is_package_revoked("TST-ext", "1.2.0", "stable")
        rev = mgr.revocation_for_package("TST-ext", "1.2.0", "stable")
        assert rev and rev.get("origin") == "item" and rev.get("channel") == "stable", rev
        before = state_json(mgr)
        revoked_call(lambda: mgr.install_archive(pkg))
        assert state_json(mgr) == before and mgr.registry["components"] == {}
        mgr_r = C.ComponentManager(root / "data", trust=CT.TRUST)
        assert mgr_r.is_package_revoked("TST-ext", "1.2.0", "stable")
        assert mgr_r.registry["components"] == {} and not mgr_r.active_contexts()
        assert C.component_catalog_item_state(doc, item) == "revoked"
        assert not C.component_catalog_effective_items(doc)
        out["cache_absorb_reopen"] = {"revoked": True, "registry": "unchanged", "origin": "item", "active": 0}
    with tempfile.TemporaryDirectory(prefix="upd04_q1b_") as td:
        root = Path(td)
        item12, p12 = U.make_package(root / "pkg", board, "1.2.0", package_id="TST-ext")
        item13, p13 = U.make_package(root / "pkg", board, "1.3.0", package_id="TST-ext")
        item_other, p_other = U.make_package(root / "pkg", board, "1.2.0", package_id="TST-other")
        item_beta, p_beta = U.make_package(root / "beta", board, "1.2.0", package_id="TST-ext", channel="beta")
        board_v2 = CT.default_board(revision="V2")
        item_v2, p_v2 = U.make_package(root / "v2", board_v2, "1.2.0", package_id="TST-v2")
        rev_item = copy.deepcopy(item12); rev_item["status"] = "revoked"
        cat, doc, env = item_catalog_env(root / "cat", rev_item, seq=1)
        mgr = C.ComponentManager(root / "data", trust=CT.TRUST)
        mgr.absorb_component_catalog("item-rev", env)
        assert mgr.is_package_revoked("TST-ext", "1.2.0", "stable")
        assert not mgr.is_package_revoked("TST-ext", "1.2.0", "beta")
        assert not mgr.is_package_revoked("TST-ext", "1.3.0", "stable")
        assert not mgr.is_package_revoked("TST-other", "1.2.0", "stable")
        assert not mgr.is_package_revoked("TST-v2", "1.2.0", "stable")
        revs = [r for r in mgr._revocations if r["id"] == "TST-ext" and r["version"] == "1.2.0"]
        assert len(revs) == 1 and revs[0]["channel"] == "stable" and revs[0]["origin"] == "item", revs
        before = state_json(mgr)
        revoked_call(lambda: mgr.install_archive(p12))
        assert state_json(mgr) == before and mgr.registry["components"] == {}
        mgr_scope = C.ComponentManager(root / "data_scope", trust=CT.TRUST)
        mgr_scope.absorb_component_catalog("item-rev", env)
        assert mgr_scope.install_archive(p13)["version"] == "1.3.0"
        assert mgr_scope.install_archive(p_beta, allow_beta=True)["version"] == "1.2.0"
        assert mgr_scope.install_archive(p_other)["package_id"] == "TST-other"
        assert mgr_scope.install_archive(p_v2)["version"] == "1.2.0"
        # ZH: 顶层无通道撤回覆盖所有通道，并与同身份的条目级撤回去重为一个全通道条目。 EN: An unchanneled top-level revocation covers all channels and deduplicates with the same-identity item revocation into one all-channel entry.
        item_all, p_all = U.make_package(root / "all", board, "1.2.0", package_id="TST-ext")
        cat_all, doc_all, env_all = item_catalog_env(root / "cat_all", item_all, seq=2,
                                                    revoked=[{"id": "TST-ext", "version": "1.2.0"}])
        mgr.absorb_component_catalog("top-all", env_all)
        assert mgr.is_package_revoked("TST-ext", "1.2.0", "stable") and mgr.is_package_revoked("TST-ext", "1.2.0", "beta")
        revs = [r for r in mgr._revocations if r["id"] == "TST-ext" and r["version"] == "1.2.0"]
        assert len(revs) == 1 and revs[0]["channel"] is None and revs[0]["origin"] == "top", revs
        mgr.absorb_component_catalog("item-rev-copy", env)
        revs = [r for r in mgr._revocations if r["id"] == "TST-ext" and r["version"] == "1.2.0"]
        assert len(revs) == 1 and revs[0]["channel"] is None, revs
        mgr_r = C.ComponentManager(root / "data", trust=CT.TRUST)
        assert mgr_r.is_package_revoked("TST-ext", "1.2.0", "stable") and mgr_r.is_package_revoked("TST-ext", "1.2.0", "beta")
        assert len([r for r in mgr_r._revocations if r["id"] == "TST-ext" and r["version"] == "1.2.0"]) == 1
        out["scope_dedup"] = {"other_version": True, "other_id": True, "other_channel": True, "other_revision": True,
                              "unchanneled_all": True, "dedup_one": True, "registry_unchanged": True}
    with tempfile.TemporaryDirectory(prefix="upd04_q1c_") as td:
        root = Path(td)
        cat, doc, env = item_catalog_env(root / "chan", U.make_package(root / "pkgb", board, "1.2.0", package_id="CHAN-ext")[0],
                                        seq=1, revoked=[{"id": "CHAN-ext", "version": "1.2.0", "channel": "beta"}])
        mgr = C.ComponentManager(root / "data", trust=CT.TRUST)
        mgr.absorb_component_catalog("top-beta", env)
        assert mgr.is_package_revoked("CHAN-ext", "1.2.0", "beta")
        assert not mgr.is_package_revoked("CHAN-ext", "1.2.0", "stable")
        out["top_channel_scope"] = {"beta_only": True, "stable_allowed": True}
    with tempfile.TemporaryDirectory(prefix="upd04_q1d_") as td:
        root = Path(td)
        items = []; packages = {}
        for status, pid in (("withdrawn", "WD-ext"), ("draft", "DRAFT-ext"), ("archived", "ARCH-ext"), ("internal", "INT-ext")):
            it, p = U.make_package(root / status, board, "1.2.0", package_id=pid)
            it["status"] = status; items.append(it); packages[status] = p
        cat, doc, env = U.write_catalog(root / "cat", items, doc_extra={"sequence": 1, "revoked": []})
        assert [C.component_catalog_item_state(doc, it) for it in items] == ["withdrawn", "draft", "archived", "internal"]
        assert not C.component_catalog_effective_items(doc)
        mgr = C.ComponentManager(root / "data", trust=CT.TRUST)
        mgr.absorb_component_catalog("non-published", env)
        assert mgr._revocations == [], mgr._revocations
        for it in items:
            assert not mgr.is_package_revoked(it["id"], it["version"], it["channel"])
        assert mgr.install_archive(packages["withdrawn"])["installed"] is True
        assert "TST@V1" in mgr.active_contexts()
        out["withdrawn_observe"] = {"not_recommended": True, "not_revoked": True, "offline_install": True,
                                    "other_states_not_revoked": True}
    with tempfile.TemporaryDirectory(prefix="upd04_q1e_") as td:
        root = Path(td)
        _trust_item, _trust_pkg = U.make_package(root / "pkg", board, "1.2.0", package_id="TRUST-ext")
        _cat, _doc, env = item_catalog_env(root / "rev", _trust_item, seq=1,
                                          revoked=[{"id": "TRUST-ext", "version": "1.2.0"}])
        mgr = C.ComponentManager(root / "data", trust=CT.TRUST)
        mgr.absorb_component_catalog("rev", env)
        assert mgr.is_package_revoked("TRUST-ext", "1.2.0", "stable")
        key_b = Ed25519PrivateKey.generate()
        pub_b = key_b.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        mgr_b = C.ComponentManager(root / "data", trust={"environment": "test", "keys": {"own-key": pub_b}})
        assert not mgr_b.is_package_revoked("TRUST-ext", "1.2.0", "stable"), mgr_b.recovered
        archive = CT.build_arboard(board=board, profiles=[CT.default_profile(board)], package_id="TRUST-ext",
                                   version="1.2.0", sign_key=key_b, key_id="own-key")
        bp = root / "own-signed.arboard"; bp.write_bytes(archive)
        assert mgr_b.install_archive(bp)["installed"] is True
        store = root / "data/extensions/revocations.json"
        doc = json.loads(store.read_text(encoding="utf-8"))
        tampered = copy.deepcopy(doc); tampered["catalogs"][0]["envelope"]["payload_b64"] = "AAAA"
        (root / "data_tampered/extensions").mkdir(parents=True, exist_ok=True)
        (root / "data_tampered/extensions/revocations.json").write_text(json.dumps(tampered, ensure_ascii=False), encoding="utf-8")
        mgr_d = C.ComponentManager(root / "data_tampered", trust=CT.TRUST)
        assert not mgr_d.is_package_revoked("TRUST-ext", "1.2.0", "stable")
        mgr_off = C.ComponentManager(root / "offline", trust=CT.TRUST)
        assert not mgr_off.is_package_revoked("TRUST-ext", "1.2.0", "stable")
        assert any(c.get("source") == "builtin" for c in mgr_off.list_components())
        out["trust_and_offline"] = {"other_trust_ignored": True, "tampered_ignored": True, "builtin_offline": True}
    return out


def test_q1_item_revocation_all_entries_download_and_active_session():
    out = {}
    board = CT.default_board()
    with tempfile.TemporaryDirectory(prefix="upd04_q1f_") as td:
        root = Path(td)
        _i12, p12 = U.make_package(root / "pkg", board, "1.2.0", package_id="TST-ext")
        _i13, p13 = U.make_package(root / "pkg", board, "1.3.0", package_id="TST-ext")
        item13 = copy.deepcopy(_i13); item13["status"] = "revoked"
        _cat, _doc, env13 = item_catalog_env(root / "cat", item13, seq=2)
        mgr = C.ComponentManager(root / "data", trust=CT.TRUST)
        mgr.install_archive(p12); mgr.acquire_lock("TST@V1", "session")
        assert mgr.install_archive(p13)["staged"] is True
        mgr.absorb_component_catalog("item-13", env13)
        revoked_call(lambda: mgr.commit_pending("TST", "V1"), "component_locked")
        mgr.release_lock("TST@V1", "session")
        before = state_json(mgr)
        revoked_call(lambda: mgr.commit_pending("TST", "V1"))
        assert state_json(mgr) == before
        mgr_r = C.ComponentManager(root / "data", trust=CT.TRUST)
        assert mgr_r.registry["components"]["TST@V1"]["current"]["version"] == "1.2.0"
        assert mgr_r.registry["components"]["TST@V1"]["pending"]["version"] == "1.3.0"
        revoked_call(lambda: mgr_r.commit_pending("TST", "V1"))
        out["pending_commit"] = {"refused": True, "not_auto_promoted": True, "registry_unchanged": True}
    with tempfile.TemporaryDirectory(prefix="upd04_q1g_") as td:
        root = Path(td)
        _i12, p12 = U.make_package(root / "pkg", board, "1.2.0", package_id="TST-ext")
        _i13, p13 = U.make_package(root / "pkg", board, "1.3.0", package_id="TST-ext")
        item12 = copy.deepcopy(_i12); item12["status"] = "revoked"
        _cat, _doc, env12 = item_catalog_env(root / "cat", item12, seq=2)
        mgr = C.ComponentManager(root / "data", trust=CT.TRUST)
        mgr.install_archive(p12); mgr.install_archive(p13)
        assert mgr.registry["components"]["TST@V1"]["previous"]["version"] == "1.2.0"
        mgr.absorb_component_catalog("item-12", env12)
        before = state_json(mgr)
        revoked_call(lambda: mgr.rollback("TST", "V1"))
        assert state_json(mgr) == before
        out["rollback"] = {"refused": True, "current": "1.3.0", "previous": "1.2.0"}
    with tempfile.TemporaryDirectory(prefix="upd04_q1h_") as td:
        root = Path(td)
        _i12, p12 = U.make_package(root / "pkg", board, "1.2.0", package_id="TST-ext")
        item12 = copy.deepcopy(_i12); item12["status"] = "revoked"
        _cat, _doc, env12 = item_catalog_env(root / "cat", item12, seq=2)
        mgr = C.ComponentManager(root / "data", trust=CT.TRUST)
        mgr.install_archive(p12); mgr.disable("TST", "V1")
        mgr.absorb_component_catalog("item-12", env12)
        before = state_json(mgr)
        revoked_call(lambda: mgr.enable("TST", "V1"))
        assert state_json(mgr) == before and mgr.registry["components"]["TST@V1"]["enabled"] is False
        out["enable"] = {"refused": True, "registry_unchanged": True}
    with tempfile.TemporaryDirectory(prefix="upd04_q1i_") as td:
        root = Path(td)
        item, pkg = U.make_package(root / "pkg", board, "1.2.0", package_id="DL-ext")
        rev = copy.deepcopy(item); rev["status"] = "revoked"
        cat, doc, env = item_catalog_env(root / "cat", item, seq=1)
        w, qs, svc, mgr = U.make_win(root, trust=CT.TRUST)
        real_dl = UI.download_verified_asset
        entered, release = threading.Event(), threading.Event()
        held = []
        def slow_download(asset, target_dir, **kw):
            target_dir = Path(target_dir); target_dir.mkdir(parents=True, exist_ok=True)
            pth = target_dir / ("held-" + uuid.uuid4().hex + ".arboard")
            pth.write_bytes(pkg.read_bytes())
            held.append(pth); entered.set(); release.wait(5.0)
            return pth
        UI.download_verified_asset = slow_download
        try:
            U.goto_extensions(w)
            w.ext_source_edit.setText(str(cat)); items = U.click_catalog_check(w, timeout=5.0)
            assert len(items) == 1
            U.select_ext_row(w, lambda r: r["kind"] == "catalog" and r.get("package_id") == "DL-ext")
            assert w.ext_action_install.isEnabled()
            QTest.mouseClick(w.ext_action_install, Qt.LeftButton)
            assert entered.wait(4.0), "download did not start"
            item_catalog_env(root / "cat", rev, seq=2)
            QTest.mouseClick(w.ext_check_btn, Qt.LeftButton)
            assert T.pump(lambda: mgr.is_package_revoked("DL-ext", "1.2.0", "stable"), 4.0)
            assert w._ext_install_state.get("running") is True, "download must not be pre-cancelled before final check"
            release.set(); U.wait_install(w)
            assert w._ext_install_state.get("error_code") == "revoked", w._ext_install_state
            assert mgr.registry.get("components") == {} and held
            out["download_end"] = {"final_code": "revoked", "registry_unchanged": True, "download_started": True}
        finally:
            UI.download_verified_asset = real_dl; release.set(); T.pump(timeout=0.1); T.close_window(w)
    with tempfile.TemporaryDirectory(prefix="upd04_q1j_") as td:
        root = Path(td)
        item, pkg = U.make_package(root / "pkg", board, "1.2.0", package_id="ACT-ext")
        rev = copy.deepcopy(item); rev["status"] = "revoked"
        cat, doc, env = item_catalog_env(root / "cat", item, seq=1)
        w, qs, svc, mgr = U.make_win(root, trust=CT.TRUST)
        try:
            U.goto_extensions(w)
            w.ext_source_edit.setText(str(cat)); U.click_catalog_check(w, timeout=5.0)
            assert w._import_component_path(pkg) is True
            T.pump(timeout=0.15); w.refresh(); T.pump(timeout=0.1)
            b = add_board(w, 74)
            assert b.component_external and b.controllable
            QTest.mouseClick(w.main_btn, Qt.LeftButton)
            assert T.pump(lambda: b.session is not None and b.session.active, 4.0), (b.state, b.last_error)
            assert T.pump(lambda: b.session.frames > 3, 2.0)
            sess = b.session
            item_catalog_env(root / "cat", rev, seq=2)
            QTest.mouseClick(w.ext_check_btn, Qt.LeftButton)
            assert T.pump(lambda: mgr.is_package_revoked("ACT-ext", "1.2.0", "stable"), 4.0)
            assert b.session is sess and sess.active and mgr.is_locked("TST@V1"), (b.state, b.last_error)
            frames0 = sess.frames; assert T.pump(lambda: sess.frames > frames0, 2.0)
            out["active_session"] = {"still_active": True, "lock_kept": True, "frames_advanced": True}
            QTest.mouseClick(w.main_btn, Qt.LeftButton)
            assert T.pump(lambda: not (b.session and b.session.active), 4.0)
            assert T.pump(lambda: not b.component_external and not b.controllable, 4.0), (b.component_external, b.controllable, b.readonly_reason)
            assert w.engine.start_capture(b.key, mode=2, mhz=10000)[0] is False
            out["idle_after_unlock"] = {"external": False, "controllable": False, "engine_start": False}
        finally:
            T.close_window(w)
    return out


def test_q2_optional_firmware_ui_match_and_boundaries():
    out = {}
    modes = {
        "bounded": dict(compat={"firmware_min": "1.0.0", "firmware_max": "1.99.0"}),
        "null_max": dict(compat={"firmware_min": "1.0.0", "firmware_max": None},
                         item_set={"firmware_min": "1.0.0", "firmware_max": None}),
        "missing_max": dict(compat={"firmware_min": "1.0.0", "firmware_max": MISSING}, item_drop=("firmware_max",)),
        "above_limit": dict(compat={"firmware_min": "1.0.0", "firmware_max": "1.1.0"}),
        "below_limit": dict(compat={"firmware_min": "1.3.0", "firmware_max": None},
                            item_set={"firmware_min": "1.3.0", "firmware_max": None}),
    }
    good_modes = {"bounded", "null_max", "missing_max"}
    for name, kw in modes.items():
        with tempfile.TemporaryDirectory(prefix="upd04_q2_" + name + "_") as td:
            root = Path(td)
            item, pkg, cat, doc, env = signed_pair(root / "dist", **kw)
            w, qs, svc, mgr = U.make_win(root, trust=CT.TRUST)
            try:
                U.goto_extensions(w)
                w.ext_source_edit.setText(str(cat)); items = U.click_catalog_check(w, timeout=5.0)
                assert len(items) == 1 and w._ext_catalog_error == "", (name, w._ext_catalog_error, items)
                ctx = C.validate_component_archive_bytes(pkg.read_bytes(), trust=mgr.trust, host_version=mgr.host_version,
                                                         host_protocol=mgr.host_protocol, builtin_schemes=mgr._builtin_schemes)
                matches = C.package_matches_catalog_item(ctx, item)
                host = w._component_compatible_with_host(item)
                w._ext_select_catalog_item(item); QTest.qWait(95)
                btn = {"enabled": w.ext_action_install.isEnabled(), "tip": w.ext_action_install.toolTip(),
                       "visible": w.ext_action_install.isVisible()}
                b = add_board(w, 75)
                level, why = w._catalog_device_fit(item, b)
                assert matches == (True, []), (name, matches)
                assert host == (True, ""), (name, host)
                assert btn["enabled"] is True, (name, btn)
                if name in good_modes:
                    assert level != "incompatible" and why != "firmware_incompatible", (name, level, why)
                else:
                    assert level == "incompatible" and why == "firmware_incompatible", (name, level, why)
                assert w._import_component_path(pkg) is True
                T.pump(timeout=0.15); w.refresh(); T.pump(timeout=0.1)
                res = mgr.resolve_board(4242, "V1", source="sim", map_id=77, rows=4, cols=4, protocol_minor=1, app_version="1.2.0")
                if name in good_modes:
                    assert res["ok"] is True, (name, res)
                    assert w._catalog_device_fit(item, b)[0] == "confirmed", (name, w._catalog_device_fit(item, b))
                else:
                    assert res["ok"] is False and res.get("reason") == "firmware_incompatible", (name, res)
                if name in ("null_max", "missing_max"):
                    upper = mgr.resolve_board(4242, "V1", source="sim", map_id=77, rows=4, cols=4, protocol_minor=1, app_version="9.9.9")
                    assert upper["ok"] is True, (name, upper)
                if name == "bounded":
                    upper = mgr.resolve_board(4242, "V1", source="sim", map_id=77, rows=4, cols=4, protocol_minor=1, app_version="9.9.9")
                    assert upper["ok"] is False and upper.get("reason") == "firmware_incompatible"
                lower = mgr.resolve_board(4242, "V1", source="sim", map_id=77, rows=4, cols=4, protocol_minor=1, app_version="0.9.0")
                assert lower["ok"] is False and lower.get("reason") == "firmware_incompatible", (name, lower)
                out[name] = {"matches": matches, "host": host, "install_button": btn, "device": [level, why],
                             "offline_install": True, "resolve_1_2_0": res.get("ok")}
            finally:
                T.close_window(w)
    # ZH: 上下边界包含、未知固件、host_max 缺省/null/边界/非法。 EN: Inclusive endpoints, unknown firmware, and host_max absent/null/boundary/invalid.
    with tempfile.TemporaryDirectory(prefix="upd04_q2_edges_") as td:
        root = Path(td)
        w, qs, svc, mgr = U.make_win(root, trust=CT.TRUST)
        try:
            w._ext_catalog_doc = None
            dt = dict(CT.default_board())
            fake = SimpleNamespace(info=SimpleNamespace(app_version="1.2.0", hw_revision="V1", map_id=77, rows=4, cols=4, caps=7),
                                   model=4242, source="sim")
            fake_unknown = SimpleNamespace(info=SimpleNamespace(app_version=None, hw_revision="V1", map_id=77, rows=4, cols=4, caps=7),
                                           model=4242, source="sim")
            for label, fmin, fmax in (("min_eq", "1.2.0", None), ("max_eq", "1.0.0", "1.2.0"),
                                      ("below_min", "1.2.1", None), ("above_max", "1.0.0", "1.1.9")):
                item, pkg, _cat, _doc, _env = signed_pair(root / label, compat={"firmware_min": fmin, "firmware_max": fmax},
                                                         item_set={"firmware_min": fmin, "firmware_max": fmax})
                assert w._component_compatible_with_host(item) == (True, ""), label
                lvl, why = w._catalog_device_fit(item, fake)
                if label in ("min_eq", "max_eq"):
                    assert lvl != "incompatible" and why != "firmware_incompatible", (label, lvl, why)
                else:
                    assert lvl == "incompatible" and why == "firmware_incompatible", (label, lvl, why)
                if label == "min_eq":
                    lvl_u, why_u = w._catalog_device_fit(item, fake_unknown)
                    assert lvl_u == "incompatible" and why_u == "firmware_incompatible", (lvl_u, why_u)
            hv = w.software.host_version
            for label, comp, iset, expect in (
                    ("host_max_eq", {"host_max": hv}, {"host_max": hv}, (True, "")),
                    ("host_max_null", {"host_max": None}, {"host_max": None}, (True, "")),
                    ("host_max_missing", {"host_max": MISSING}, None, (True, "")),
                    ("host_max_low", {"host_max": "1.0.0"}, {"host_max": "1.0.0"}, (False, "host_incompatible"))):
                kw = {"compat": dict(comp)}
                if iset is not None:
                    kw["item_set"] = dict(iset)
                else:
                    kw["item_drop"] = ("host_max",)
                item, pkg, _cat, _doc, _env = signed_pair(root / label, **kw)
                got = w._component_compatible_with_host(item)
                assert got == expect, (label, got, expect)
                if label != "host_max_low":
                    assert pkg.is_file()
            # ZH: 非法字符串和倒置范围在目录、包、界面与匹配层都被拒绝。 EN: Invalid strings and inverted ranges are rejected at catalog, package, UI and matching layers.
            for label, compat, iset, drop in (
                    ("bad_fw_string", {"firmware_max": "not-semver"}, {"firmware_max": "not-semver"}, ()),
                    ("bad_fw_order", {"firmware_min": "1.99.0", "firmware_max": "1.0.0"},
                     {"firmware_min": "1.99.0", "firmware_max": "1.0.0"}, ()),
                    ("bad_host_order", {"host_min": "2.0.0", "host_max": "1.0.0"},
                     {"host_min": "2.0.0", "host_max": "1.0.0"}, ()),
                    ("missing_fw_min_item", {}, {"firmware_min": None}, ()),
            ):
                item, pkg, _cat, doc, _env = signed_pair(root / label, compat=compat, item_set=iset, item_drop=drop)
                try:
                    C.validate_component_catalog(doc); cat_ok = True
                except C.ComponentError as exc:
                    cat_ok = False; cat_code = exc.code
                try:
                    C.validate_component_archive_bytes(pkg.read_bytes(), trust=CT.TRUST, host_version=hv, host_protocol="1.0",
                                                       builtin_schemes=mgr._builtin_schemes); pkg_ok = True
                except C.ComponentError as exc:
                    pkg_ok = False; pkg_code = exc.code
                ui = w._component_compatible_with_host(item)
                if label == "missing_fw_min_item":
                    assert cat_ok and pkg_ok, (label, cat_ok, pkg_ok)
                    assert ui == (False, "metadata_missing"), ui
                else:
                    assert not cat_ok and cat_code == "bad_item", (label, cat_ok)
                    if label == "bad_host_order":
                        # ZH: 包校验按主机不兼容拒绝倒置范围；目录与界面也分别拒绝。 EN: Package validation rejects the inverted host range as host-incompatible; catalog and UI also reject it.
                        assert not pkg_ok and pkg_code in ("host_incompatible", "bad_compatibility"), (label, pkg_ok, pkg_code)
                    else:
                        assert not pkg_ok and pkg_code == "bad_compatibility", (label, pkg_ok, pkg_code)
                    assert ui == (False, "metadata_missing"), (label, ui)
            # ZH: 目录缺失/null 上限与签名包一致时可匹配；目录值或包值不一致必须拒绝。 EN: Missing/null catalog max matches a package with the same absence; either side declaring a different upper bound is rejected.
            base_item, base_pkg, _cat, _doc, _env = signed_pair(root / "cons_base", compat={"firmware_min": "1.0.0", "firmware_max": "1.5.0"})
            base_ctx = C.validate_component_archive_bytes(base_pkg.read_bytes(), trust=CT.TRUST, host_version=hv, host_protocol="1.0",
                                                          builtin_schemes=mgr._builtin_schemes)
            assert C.package_matches_catalog_item(base_ctx, base_item) == (True, [])
            for label, item_changes, drop in (("catalog_missing_vs_pkg_explicit", {}, ("firmware_max",)),
                                              ("catalog_null_vs_pkg_explicit", {"firmware_max": None}, ())):
                bad = copy.deepcopy(base_item); bad.update(item_changes)
                for k in drop: bad.pop(k, None)
                ok, why = C.package_matches_catalog_item(base_ctx, bad)
                assert not ok and "firmware_range" in why, (label, ok, why)
            for label, compat, drop, iset in (
                    ("pkg_null_item_missing", {"firmware_max": None}, ("firmware_max",), None),
                    ("pkg_missing_item_null", {"firmware_max": MISSING}, (), {"firmware_max": None}),
                    ("pkg_missing_item_missing", {"firmware_max": MISSING}, ("firmware_max",), None)):
                it, pk, _cat, _doc, _env = signed_pair(root / ("cons_" + label), compat=compat, item_drop=drop,
                                                      item_set=iset)
                ctx = C.validate_component_archive_bytes(pk.read_bytes(), trust=CT.TRUST, host_version=hv, host_protocol="1.0",
                                                         builtin_schemes=mgr._builtin_schemes)
                assert C.package_matches_catalog_item(ctx, it) == (True, []), label
                assert w._component_compatible_with_host(it) == (True, ""), label
            it, pk, _cat, _doc, _env = signed_pair(root / "cons_item_explicit", compat={"firmware_max": None},
                                                  item_set={"firmware_max": "1.5.0"})
            ctx = C.validate_component_archive_bytes(pk.read_bytes(), trust=CT.TRUST, host_version=hv, host_protocol="1.0",
                                                     builtin_schemes=mgr._builtin_schemes)
            ok, why = C.package_matches_catalog_item(ctx, it)
            assert not ok and "firmware_range" in why, (ok, why)
            out["edges"] = {"inclusive_min": True, "inclusive_max": True, "below_min": True, "above_max": True,
                            "unknown_device_fw": True, "host_max_optional": True, "host_max_inclusive": True,
                            "host_max_low": True, "bad_strings": True, "inverted": True, "consistency": True}
        finally:
            T.close_window(w)
    return out


def test_q3_staged_wording_unlock_status_selection_and_english():
    out = {}
    for lang, locked_phrase, ready_phrase in (
            ("zh-CN", "待会话结束确认", "已暂存，可确认启用"),
            ("en-US", "confirm after the session ends", "Staged; ready to enable")):
        with tempfile.TemporaryDirectory(prefix="upd04_q3_" + lang + "_") as td:
            root = Path(td)
            w, qs, svc, mgr = U.make_win(root, trust=CT.TRUST)
            try:
                assert w.set_language(lang, persist=False)
                U.goto_extensions(w)
                pkg12 = root / "simtest-1.2.0.arboard"; pkg12.write_bytes(U.simtest_archive("1.2.0"))
                pkg13 = root / "simtest-1.3.0.arboard"; pkg13.write_bytes(U.simtest_archive("1.3.0"))
                click_import(w, pkg12)
                assert mgr.registry["components"]["SIMTEST@V1"]["current"]["version"] == "1.2.0"
                b = U.add_4242(w, uid=(81 if lang == "zh-CN" else 82))
                U.goto_extensions(w); T.pump(timeout=0.2)
                row = click_ext_row(w, "SIMTEST@V1")
                QTest.mouseClick(w.main_btn, Qt.LeftButton)
                assert T.pump(lambda: b.session is not None and b.session.active, 4.0), (b.state, b.last_error)
                assert T.pump(lambda: b.session.frames > 3, 2.0)
                click_import(w, pkg13)
                assert T.pump(lambda: (mgr.registry["components"]["SIMTEST@V1"].get("pending") or {}).get("version") == "1.3.0", 3.0)
                QTest.qWait(220)
                selected = click_ext_row(w, "SIMTEST@V1")
                w.ext_tree.setFocus(Qt.OtherFocusReason); T.pump(timeout=0.05)
                assert selected.get("locked") is True and selected.get("pending_version") == "1.3.0", selected
                assert locked_phrase in selected.get("status", ""), selected.get("status")
                assert ready_phrase not in selected.get("status", ""), selected.get("status")
                assert locked_phrase in w.ext_detail_meta.text(), w.ext_detail_meta.text()
                assert "1.3.0" in w.ext_status_label.text() and not w.ext_action_commit.isEnabled()
                assert w.ext_tree.hasFocus()
                T.pump(timeout=0.35)
                assert w.ext_tree.hasFocus(), "periodic locked sync must not steal focus"
                assert (w._ext_current or {}).get("identity") == "SIMTEST@V1"
                # ZH: 真实点击停止后不手动刷新，等待周期同步把列表/详情/状态栏改成可确认启用。 EN: Stop via the real button and wait for periodic sync (no manual refresh) to change list/detail/status bar to ready.
                QTest.mouseClick(w.main_btn, Qt.LeftButton)
                assert T.pump(lambda: not (b.session and b.session.active), 4.0)
                assert T.pump(lambda: ready_phrase in (w._ext_current or {}).get("status", "")
                              and w.ext_status_label.text() == ready_phrase, 4.0), (w._ext_current, w.ext_status_label.text())
                assert mgr.registry["components"]["SIMTEST@V1"]["current"]["version"] == "1.2.0"
                assert mgr.registry["components"]["SIMTEST@V1"]["pending"]["version"] == "1.3.0"
                assert locked_phrase not in (w._ext_current or {}).get("status", "")
                assert locked_phrase not in w.ext_detail_meta.text()
                assert (w._ext_current or {}).get("identity") == "SIMTEST@V1"
                assert w.ext_action_commit.isEnabled()
                # ZH: 原页真实点击确认暂存版本。 EN: Confirm the staged version via a real click on the same page.
                QTest.mouseClick(w.ext_action_commit, Qt.LeftButton)
                assert T.pump(lambda: mgr.registry["components"]["SIMTEST@V1"]["current"]["version"] == "1.3.0"
                              and mgr.registry["components"]["SIMTEST@V1"].get("pending") is None, 4.0)
                assert (w._ext_current or {}).get("identity") == "SIMTEST@V1"
                assert ready_phrase not in (w._ext_current or {}).get("status", "")
                out[lang] = {"locked_text": True, "ready_text": True, "status_bar": True, "no_auto_upgrade": True,
                             "selection_preserved": True, "focus_preserved_locked_sync": True, "commit_clicked": True}
            finally:
                T.close_window(w)
    return out


def main():
    note("q1_item_store_scope_dedup_withdrawn_and_reopen", test_q1_item_store_scope_dedup_withdrawn_and_reopen)
    note("q1_item_revocation_all_entries_download_and_active_session", test_q1_item_revocation_all_entries_download_and_active_session)
    note("q2_optional_firmware_ui_match_and_boundaries", test_q2_optional_firmware_ui_match_and_boundaries)
    note("q3_staged_wording_unlock_status_selection_and_english", test_q3_staged_wording_unlock_status_selection_and_english)
    result = {"ok": all(v.get("passed") for v in RES.values()), "passed": sum(1 for v in RES.values() if v.get("passed")),
              "total": len(RES), "failed": [k for k, v in RES.items() if not v.get("passed")], "results": RES}
    write_json("rework04_test_result.json", result)
    print(json.dumps(result, ensure_ascii=False)[:2000])
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
