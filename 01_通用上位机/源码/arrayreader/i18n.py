# ZH: ArrayReader 运行时双语服务。所有界面中文/英文文本通过稳定消息 ID 查表，
# EN: ArrayReader runtime bilingual service. All zh-CN/en-US UI text is resolved
#     through stable message IDs.
#
# ZH: 该模块不做全局字符串替换，也不依赖网络；目录与文件路径只读。
# EN: This module never performs global string replacement and needs no network;
#     catalogs and paths are read-only.
from __future__ import annotations

import json
import os
import string
import threading
from pathlib import Path

LANG_ZH = "zh-CN"
LANG_EN = "en-US"
SUPPORTED_LANGS = (LANG_ZH, LANG_EN)
FALLBACK_LANG = LANG_EN
# ZH: 语言菜单固定显示这两项，不随当前语言翻译。
# EN: The language menu always shows these two fixed labels.
LANGUAGE_NAMES = {LANG_ZH: "简体中文", LANG_EN: "English"}

_current = LANG_ZH
_catalogs: dict[str, dict[str, str]] = {}
_missing: list[tuple[str, str]] = []
_lock = threading.RLock()
# ZH: 渲染缓存用于“同一窗口即时重译”：记录某个文案在哪一种语言下由哪个 ID 渲染而来。
# EN: Render cache supports in-place retranslation: it remembers which ID produced
#     a rendered text under each language.
_rendered: dict[str, dict[str, tuple[str, dict]]] = {LANG_ZH: {}, LANG_EN: {}}
_RENDER_LIMIT = 30000


class _Translated(str):
    __slots__ = ("msg_key", "msg_params")

    def __new__(cls, value, key, params):
        obj = str.__new__(cls, value)
        obj.msg_key = key
        obj.msg_params = params
        return obj


def _catalog_path(lang: str) -> Path:
    # ZH: 源码与打包后的目录位置不同，优先模块内目录，再退回 resources.i18n_dir()。
    # EN: Source and frozen layouts differ; try the package folder first, then resources.i18n_dir().
    p = Path(__file__).resolve().parent / "i18n_data" / (lang + ".json")
    if p.exists():
        return p
    try:
        from . import resources
        return resources.i18n_dir() / (lang + ".json")
    except Exception:
        return p


def _load(lang: str) -> dict[str, str]:
    if lang in _catalogs:
        return _catalogs[lang]
    path = _catalog_path(lang)
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        msgs = doc.get("messages", doc) if isinstance(doc, dict) else {}
        if not isinstance(msgs, dict):
            msgs = {}
        _catalogs[lang] = {str(k): str(v) for k, v in msgs.items() if isinstance(v, str)}
    except Exception:
        _catalogs[lang] = {}
    return _catalogs[lang]


def reset_diagnostics() -> None:
    """ZH: 清空诊断列表。 EN: Clear diagnostic lists."""
    with _lock:
        _missing.clear()


def missing_keys() -> list[tuple[str, str]]:
    """ZH: 返回（语言, 消息 ID）缺失记录。 EN: Return (language, message id) misses."""
    with _lock:
        return list(_missing)


def normalize_language(value) -> str | None:
    """ZH: 别名归一化：zh/zh_CN → zh-CN，en/en_US → en-US。
    EN: Normalize common aliases (zh/zh_CN → zh-CN, en/en_US → en-US)."""
    if not isinstance(value, str):
        return None
    s = value.strip().replace("_", "-").lower()
    if s in ("zh", "zh-cn", "cn", "chinese", "中文", "简体中文"):
        return LANG_ZH
    if s in ("en", "en-us", "english", "英文"):
        return LANG_EN
    return None


def current_language() -> str:
    """ZH: 当前界面语言。 EN: Current UI language."""
    return _current


def set_language(lang: str) -> bool:
    """ZH: 设置当前语言；非法值不变并返回 False。EN: Set active language; invalid input is ignored."""
    global _current
    norm = normalize_language(lang)
    if norm is None:
        return False
    with _lock:
        _load(norm)
        _current = norm
    return True


def language_from_system(system_name: str | None = None) -> str:
    """ZH: 系统文字 → 首选语言。任何中文区域先用简体；其他走英文兜底。
    EN: System locale → preferred language. Any Chinese region starts in zh-CN; otherwise English."""
    s = (system_name or "").replace("_", "-").lower()
    if not s:
        try:
            s = os.environ.get("LANG", "").replace("_", "-").lower()
        except Exception:
            s = ""
    if s.startswith("zh"):
        return LANG_ZH
    return LANG_EN


def choose_startup_language(*, saved: str | None = None, installer: str | None = None,
                            system: str | None = None, forced: str | None = None,
                            override: str | None = None) -> tuple[str, str]:
    """ZH: 返回 (语言, 来源)。优先级：--lang > 已保存偏好 > 安装初值 > 系统语言 > 英文。

    EN: Return (language, source). Priority: --lang > explicit installer upgrade override >
        saved preference > installer initial > system locale > English. Invalid values ignored.
    """
    if forced is not None:
        norm = normalize_language(forced)
        if norm:
            return norm, "forced"
    for value, source in ((override, "override"), (saved, "saved"), (installer, "installer")):
        norm = normalize_language(value)
        if norm:
            return norm, source
    return language_from_system(system), "system"


def parse_lang_argument(argv: list[str]) -> tuple[str | None, str | None]:
    """ZH: 从命令行取 --lang；返回 (值原文本, 是否给出)。非法值调用者不应持久化。
    EN: Read --lang from argv; return (raw value, was_given). Invalid input must not be persisted.
    """
    for i, a in enumerate(list(argv)):
        if a == "--lang":
            return (argv[i + 1] if i + 1 < len(argv) else ""), "given"
        if a.startswith("--lang="):
            return a.split("=", 1)[1], "given"
    return None, None


def tr(key: str, /, **params) -> str:
    """ZH: 按稳定消息 ID 取当前语言文案并填命名占位符。缺译回退并记录。

    EN: Resolve a stable message ID in the current language and format named
        placeholders. Missing translations fall back and are recorded.
    """
    with _lock:
        cur = _current
        template = _catalogs.get(cur, {}).get(key)
        if template is None:
            template = _catalogs.get(LANG_EN, {}).get(key)
            if template is not None:
                _missing.append((cur, key))
            else:
                template = _catalogs.get(LANG_ZH, {}).get(key)
                if template is not None:
                    _missing.append((cur, key))
        if template is None:
            _missing.append((cur, key))
            return "[" + key + "]"
        try:
            out = template.format(**params) if params else template
        except Exception:
            _missing.append((cur, key + ":format"))
            out = template
        if out not in _rendered[cur]:
            if len(_rendered[cur]) >= _RENDER_LIMIT:
                _rendered[cur].clear()
            _rendered[cur][out] = (key, dict(params))
        return _Translated(out, key, dict(params))


def lookup_rendered(lang: str, text: str):
    """ZH: 为即时重译查回 (消息 ID, 参数)；未命中返回 None。
    EN: Resolve a previously rendered text back to (message id, params) for live retranslation."""
    ent = _rendered.get(lang, {}).get(text)
    if ent is None:
        return None
    return ent


def translate_rendered(old_lang: str, text: str) -> str:
    """ZH: 按当前语言重新渲染已经在 old_lang 下显示的文本；未命中原样返回。
    EN: Re-render text shown in old_lang using the current language; miss → unchanged."""
    hit = lookup_rendered(old_lang, text)
    if not hit:
        # ZH: 渲染缓存被清空时，用 old_lang 词表反查纯文本（无参数）消息。
        # EN: If the render cache was cleared, reverse-look-up a plain (no-param) message in old_lang.
        for k, v in _catalogs.get(old_lang, {}).items():
            if v == text:
                hit = (k, {}); break
    if not hit:
        return text
    key, params = hit
    with _lock:
        cur = _current
        template = _catalogs.get(cur, {}).get(key)
        if template is None:
            template = _catalogs.get(FALLBACK_LANG, {}).get(key)
        if template is None:
            return text
        try:
            out = template.format(**params) if params else template
        except Exception:
            return text
        if out not in _rendered[cur]:
            if len(_rendered[cur]) >= _RENDER_LIMIT:
                _rendered[cur].clear()
            _rendered[cur][out] = (key, dict(params))
        return out


def placeholder_names(text: str) -> set[str]:
    """ZH: 命名占位符集合（供词表检查）。 EN: Named placeholder set, used by catalog validation."""
    try:
        return {f[1] for f in string.Formatter().parse(text) if f[1] is not None}
    except Exception:
        return set()


def set_catalogs_for_tests(zh: dict[str, str], en: dict[str, str], *, language: str | None = None) -> None:
    """ZH: 仅测试用：替换内存词表以验证缺译回退。 EN: Test-only in-memory catalog injection."""
    with _lock:
        _catalogs.clear()
        _catalogs[LANG_ZH] = dict(zh)
        _catalogs[LANG_EN] = dict(en)
        if language:
            set_language(language)
        _rendered[LANG_ZH].clear()
        _rendered[LANG_EN].clear()
        _missing.clear()


# ZH: 导入时同步预读两份词表，避免首次界面出现纯消息 ID。
# EN: Preload both catalogs on import so no message ID ever reaches the first paint.
_load(LANG_ZH)
_load(LANG_EN)


def reload_catalogs() -> None:
    """ZH: 丢弃词表缓存并从磁盘重新读取。 EN: Drop catalog cache and reload from disk."""
    with _lock:
        _catalogs.clear()
        for lang in SUPPORTED_LANGS:
            _load(lang)


def retranslate_module_globals(old_lang: str) -> None:
    """ZH: 将已导入的 arrayreader 模块级显示词表（如 STATE_CN、PAGE_TITLES）
    从 old_lang 渲染值切换到当前语言。只处理模块级 str/list/tuple/dict 值。
    EN: Retranslate imported arrayreader module-global display tables (STATE_CN,
    PAGE_TITLES...) from their old_lang rendering to the current language. Only
    plain module-level str/list/tuple/dict values are visited.
    """
    import sys

    def conv(v):
        if isinstance(v, str):
            return translate_rendered(old_lang, v)
        if isinstance(v, list):
            return [conv(x) for x in v]
        if isinstance(v, tuple):
            return tuple(conv(x) for x in v)
        if isinstance(v, dict):
            return {k: conv(x) for k, x in v.items()}
        return v

    # ZH: 只重译明确持有界面显示词表的模块，避免把主题颜色键/协议常量等非界面数据（如 "ok"）当文案翻译而破坏校验。
    # EN: Only retranslate modules that own UI display tables; never treat non-UI constants (theme colour keys, protocol codes such as "ok") as messages.
    allowed = {"arrayreader.protocol", "arrayreader.r16", "arrayreader.ui.mainwindow", "arrayreader.version"}
    for name, mod in list(sys.modules.items()):
        if name not in allowed and not getattr(mod, "__RETRANSLATE_GLOBALS__", False):
            continue
        if name == __name__:
            continue
        try:
            for k, v in list(vars(mod).items()):
                if k.startswith("__") or not isinstance(v, (str, list, tuple, dict)):
                    continue
                nv = conv(v)
                if nv is not v and nv != v:
                    setattr(mod, k, nv)
        except Exception:
            continue


def _binding_parts(lang: str, value: str):
    """ZH: 把已由 tr 渲染的文本（允许由换行组合多段）解析为可重放的 key+params。

    EN: Resolve a tr-rendered value (possibly several newline-joined pieces) back to key+params.
    """
    hit = lookup_rendered(lang, value)
    if hit is not None:
        return [(hit[0], hit[1])]
    if "\n" in value:
        out = []
        for part in value.split("\n"):
            if not part:
                out.append((None, part))
                continue
            hit = lookup_rendered(lang, part)
            if hit is None:
                return None
            out.append((hit[0], hit[1]))
        return out
    return None


def _render_parts(parts) -> str:
    # ZH: 重放一份绑定文本；None 键代表字面换行段。
    # EN: Replay a bound value; a None key means a literal piece.
    out = []
    for k, p in parts:
        out.append(p if k is None else tr(k, **p))
    return "\n".join(out)


_BINDING_SESSION = None
_BINDING_HOOKS_READY = False


def record_translated_binding(widget, kind: str, index, source) -> None:
    """ZH: 只有 tr() 返回的带消息 ID 的对象在此阶段才会被记为绑定（显式 ID，不按文字猜）。
    EN: Only a tr() object carrying a message ID can become a binding here (explicit ID, never text lookup)."""
    global _BINDING_SESSION
    if _BINDING_SESSION is None or not isinstance(source, _Translated):
        return
    _BINDING_SESSION[(id(widget), kind, index)] = {
        "obj": widget, "kind": kind, "index": index, "value": str(source),
        "parts": [(source.msg_key, dict(source.msg_params))],
    }


def record_composite_binding(widget, kind: str, index, *sources) -> None:
    """ZH: 为 f-string 组合按钮显式登记多个消息 ID（如标题+说明），仍不读取显示文字。
    EN: Explicitly register several message IDs for an f-string composite button (title+body), still no text lookup."""
    global _BINDING_SESSION
    if _BINDING_SESSION is None or not sources or not all(isinstance(x, _Translated) for x in sources):
        return
    _BINDING_SESSION[(id(widget), kind, index)] = {
        "obj": widget, "kind": kind, "index": index,
        "value": "\n".join(str(x) for x in sources),
        "parts": [(x.msg_key, dict(x.msg_params)) for x in sources],
    }


def _install_binding_hooks() -> None:
    global _BINDING_HOOKS_READY
    if _BINDING_HOOKS_READY:
        return
    from PySide6.QtWidgets import (QWidget, QLabel, QAbstractButton, QGroupBox, QLineEdit,
                                   QTextEdit, QPlainTextEdit, QComboBox, QTabWidget, QTableWidget)

    def simple(cls, name, kind):
        orig = getattr(cls, name)
        def wrapper(self, *args, **kwargs):
            result = orig(self, *args, **kwargs)
            source = next((a for a in list(args) + list(kwargs.values()) if isinstance(a, _Translated)), None)
            if source is not None:
                record_translated_binding(self, kind, None, source)
            return result
        wrapper.__name__ = name
        setattr(cls, name, wrapper)

    for cls, name, kind in ((QWidget, "setWindowTitle", "windowTitle"), (QWidget, "setToolTip", "toolTip"),
                            (QWidget, "setAccessibleName", "accessibleName"), (QLabel, "setText", "text"),
                            (QAbstractButton, "setText", "text"), (QGroupBox, "setTitle", "title"),
                            (QLineEdit, "setPlaceholderText", "placeholder"), (QTextEdit, "setPlaceholderText", "placeholder"),
                            (QPlainTextEdit, "setPlaceholderText", "placeholder")):
        simple(cls, name, kind)

    def hook_add_item():
        orig = QComboBox.addItem
        def wrapper(self, *args, **kwargs):
            result = orig(self, *args, **kwargs)
            source = next((a for a in list(args) + list(kwargs.values()) if isinstance(a, _Translated)), None)
            if source is not None:
                record_translated_binding(self, "combo", self.count() - 1, source)
            return result
        QComboBox.addItem = wrapper
    hook_add_item()

    orig_items = QComboBox.addItems
    def add_items(self, items):
        before = self.count()
        result = orig_items(self, items)
        for i, t in enumerate(list(items)):
            if isinstance(t, _Translated):
                record_translated_binding(self, "combo", before + i, t)
        return result
    QComboBox.addItems = add_items

    orig_insert_item = QComboBox.insertItem
    def insert_item(self, index, *args, **kwargs):
        result = orig_insert_item(self, index, *args, **kwargs)
        source = next((a for a in list(args) + list(kwargs.values()) if isinstance(a, _Translated)), None)
        if source is not None:
            record_translated_binding(self, "combo", index, source)
        return result
    QComboBox.insertItem = insert_item

    orig_set_item = QComboBox.setItemText
    def set_item_text(self, index, text):
        result = orig_set_item(self, index, text)
        if isinstance(text, _Translated):
            record_translated_binding(self, "combo", index, text)
        return result
    QComboBox.setItemText = set_item_text

    orig_header = QTableWidget.setHorizontalHeaderLabels
    def set_header(self, labels):
        result = orig_header(self, labels)
        for i, t in enumerate(list(labels)):
            if isinstance(t, _Translated):
                record_translated_binding(self, "tableH", i, t)
        return result
    QTableWidget.setHorizontalHeaderLabels = set_header

    orig_add_tab = QTabWidget.addTab
    def add_tab(self, *args, **kwargs):
        result = orig_add_tab(self, *args, **kwargs)
        source = next((a for a in list(args) + list(kwargs.values()) if isinstance(a, _Translated)), None)
        if source is not None:
            record_translated_binding(self, "tab", self.count() - 1, source)
        return result
    QTabWidget.addTab = add_tab

    _BINDING_HOOKS_READY = True


def begin_binding_capture() -> None:
    """ZH: 开始显式消息-ID 绑定捕获；只能在 UI 构建期间调用。
    EN: Start explicit message-ID binding capture; call only while UI is being constructed."""
    global _BINDING_SESSION
    _install_binding_hooks()
    _BINDING_SESSION = {}


def end_binding_capture() -> list:
    """ZH: 结束捕获并返回带 key/params 的绑定（不扫描当前文本）。
    EN: End capture and return key/params bindings (no scan of current widget text)."""
    global _BINDING_SESSION
    recs = list(_BINDING_SESSION.values()) if _BINDING_SESSION else []
    _BINDING_SESSION = None
    return recs


def capture_bindings(root=None) -> list:
    """ZH: 旧版“按显示文字猜绑定”已停用并永远返回空表；请使用 begin/end_binding_capture。
    EN: The old display-text guessing API is disabled and always returns []; use begin/end_binding_capture."""
    return []


def apply_bindings(bindings) -> int:
    """ZH: 只更新在 capture_bindings 快照中、且当前文本仍等于快照值的控件属性。
    EN: Update only properties present in a capture_bindings snapshot whose current text
    still equals the captured value. Dynamic/user data is therefore left untouched.
    """
    from PySide6.QtWidgets import QLabel, QAbstractButton, QGroupBox, QLineEdit, QComboBox
    changed = 0
    for rec in bindings:
        w = rec["obj"]; kind = rec["kind"]; idx = rec["index"]
        try:
            if kind == "windowTitle":
                cur = w.windowTitle(); setter = w.setWindowTitle
            elif kind == "toolTip":
                cur = w.toolTip(); setter = w.setToolTip
            elif kind == "accessibleName":
                cur = w.accessibleName(); setter = w.setAccessibleName
            elif kind == "text":
                cur = w.text(); setter = w.setText
            elif kind == "title":
                cur = w.title(); setter = w.setTitle
            elif kind == "placeholder":
                cur = w.placeholderText(); setter = w.setPlaceholderText
            elif kind == "combo":
                if idx >= w.count(): continue
                cur = w.itemText(idx); setter = (lambda text, w=w, idx=idx: w.setItemText(idx, text))
            elif kind == "tab":
                if idx >= w.count(): continue
                cur = w.tabText(idx); setter = (lambda text, w=w, idx=idx: w.setTabText(idx, text))
            elif kind in ("tableH", "tableV"):
                it = w.horizontalHeaderItem(idx) if kind == "tableH" else w.verticalHeaderItem(idx)
                if it is None: continue
                cur = it.text(); setter = it.setText
            elif kind == "tableItem":
                r, c = idx
                it = w.item(r, c)
                if it is None: continue
                cur = it.text(); setter = it.setText
            else:
                continue
            if cur != rec["value"]:
                continue
            new = _render_parts(rec["parts"])
            if new != cur:
                setter(new); rec["value"] = new; changed += 1
        except Exception:
            continue
    return changed


def retranslate_widget_tree(root, old_lang: str, bindings=None) -> int:
    """ZH: 兼容旧入口；只接受 capture_bindings 得到的明确绑定，否则不做任何全局文本替换。
    EN: Backwards-compatible entry: only applies explicit capture_bindings snapshots; with
    no bindings it performs no global text lookup or replacement at all.
    """
    if not bindings:
        return 0
    return apply_bindings(bindings)
