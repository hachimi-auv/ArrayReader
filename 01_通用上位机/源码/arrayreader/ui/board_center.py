"""ZH: 板卡中心工作区页：两款可仿真板卡列表、独立介绍、连接方式与本次连接能力；只浏览不创建设备。
EN: Boards workspace page: list of the two simulators, per-board introduction, connection choice and actual connection capabilities; browsing never creates a device.
"""
from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QListWidget,
                               QListWidgetItem, QMenu, QPushButton, QScrollArea, QSizePolicy,
                               QToolButton, QVBoxLayout, QWidget)

from .. import board_catalog as BC
from ..i18n import tr as _tr


def _schematic_paint(painter: QPainter, rect: QRect, profile: dict, colors: dict, *, compact: bool = False) -> None:
    """ZH: 绘制按真实行列数生成的简洁阵列示意（非 PCB 照片）；标注原理示意与驱动/接收方向。 EN: Paint a simple array schematic using the real row/column counts (never a PCB photo), labelled as schematic with drive/sense directions."""
    c = colors or {}
    panel = QColor(c.get("panel", "#FFFFFF")); text = QColor(c.get("text", "#222222")); weak = QColor(c.get("weak", "#777777"))
    accent = QColor(c.get("accent", "#0067B5")); border = QColor(c.get("border", "#CFCFCF"))
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.fillRect(rect, panel)
    painter.setPen(QPen(border, 1)); painter.drawRoundedRect(QRectF(rect).adjusted(0.5, 0.5, -0.5, -0.5), 6, 6)
    rows, cols = int(profile.get("rows", 12)), int(profile.get("cols", 12))
    margin = 8 if compact else 16
    top = 24 if compact else 34
    side = 34 if compact else 46
    grid_side = max(24, min(rect.width() - side * 2, rect.height() - top - 18))
    gx = rect.x() + (rect.width() - grid_side) // 2
    gy = rect.y() + top
    painter.setPen(QPen(border, 1))
    for i in range(rows + 1):
        y = gy + int(round(i * grid_side / max(1, rows)))
        painter.drawLine(gx, y, gx + grid_side, y)
    for j in range(cols + 1):
        x = gx + int(round(j * grid_side / max(1, cols)))
        painter.drawLine(x, gy, x, gy + grid_side)
    painter.setPen(QPen(accent, 2))
    # ZH: 顶部箭头表示列接收/行驱动方向，左侧箭头表示行选通；REV 用双向箭头提示可交换。 EN: Top arrow shows the scan direction and left arrow the row selection; REV uses a two-way top arrow.
    ay = gy - 10
    painter.drawLine(gx, ay, gx + grid_side, ay)
    painter.drawLine(gx + grid_side, ay, gx + grid_side - 7, ay - 4)
    painter.drawLine(gx + grid_side, ay, gx + grid_side - 7, ay + 4)
    if 2 in tuple(profile.get("directions", ())):
        painter.drawLine(gx, ay, gx + 7, ay - 4); painter.drawLine(gx, ay, gx + 7, ay + 4)
    ax = gx - 10
    painter.drawLine(ax, gy, ax, gy + grid_side)
    painter.drawLine(ax, gy + grid_side, ax - 4, gy + grid_side - 7); painter.drawLine(ax, gy + grid_side, ax + 4, gy + grid_side - 7)
    if not compact:
        painter.setPen(text); painter.setFont(QFont(painter.font().family(), 9, QFont.DemiBold))
        painter.drawText(QRect(rect.x() + 10, rect.y() + 6, rect.width() - 20, 18), Qt.AlignLeft | Qt.AlignVCenter, _tr("ui.board.schematic"))
        painter.setPen(weak); painter.setFont(QFont(painter.font().family(), 8))
        painter.drawText(QRect(rect.x() + 10, rect.bottom() - 20, rect.width() - 20, 16), Qt.AlignRight | Qt.AlignVCenter, f"{rows} x {cols}")
    painter.restore()


class BoardSchematic(QWidget):
    def __init__(self, profile: dict, colors: dict | None = None, parent=None):
        super().__init__(parent)
        self.profile = dict(profile or {})
        self.colors = dict(colors or {})
        self.setMinimumHeight(150)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setAccessibleName(_tr("ui.board.schematic") + " " + _tr(self.profile.get("title_key", "")))

    def set_profile(self, profile: dict, colors: dict | None = None) -> None:
        self.profile = dict(profile or {})
        if colors is not None:
            self.colors = dict(colors or {})
        self.setAccessibleName(_tr("ui.board.schematic") + " " + _tr(self.profile.get("title_key", "")))
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        _schematic_paint(p, self.rect(), self.profile, self.colors, compact=self.height() < 120)
        p.end()


def schematic_pixmap(profile: dict, colors: dict, size=(104, 64)) -> QPixmap:
    pm = QPixmap(int(size[0]), int(size[1])); pm.fill(Qt.transparent)
    p = QPainter(pm)
    _schematic_paint(p, QRect(0, 0, int(size[0]), int(size[1])), profile, colors, compact=True)
    p.end()
    return pm


class BoardCenterPage(QWidget):
    """ZH: 板卡中心页；所有设备创建/切换通过主窗口回调，页面自身不访问串口、不启动采集、不切换目标。 EN: Boards page; device creation/switching goes through window callbacks; the page itself never opens a serial port, starts capture or changes the target."""

    def __init__(self, win, parent=None):
        super().__init__(parent)
        self.win = win
        self.current_id = BC.BOARD_L1
        self._narrow_detail = False
        self._pending = False
        self._choice_key = None
        self._last_error = ""
        self.colors = dict(getattr(win, "colors", {}) or {})
        self._build_ui()
        self.retranslate()
        self.refresh_state()

    # ------------------------------------------------------------------ UI
    def _label(self, text="", name=""):
        lab = QLabel(text)
        if name:
            lab.setObjectName(name)
        return lab

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 8, 12, 8)
        root.setSpacing(6)
        head = QHBoxLayout(); head.setSpacing(8)
        self.title_label = self._label("", "heading")
        head.addWidget(self.title_label)
        self.source_badge = self._label("", "badgeWarn")
        head.addWidget(self.source_badge)
        head.addStretch(1)
        self.help_btn = QPushButton("")
        self.help_btn.setObjectName("link")
        self.help_btn.clicked.connect(self._open_help)
        head.addWidget(self.help_btn)
        root.addLayout(head)
        self.subtitle = self._label("", "small"); self.subtitle.setWordWrap(True)
        root.addWidget(self.subtitle)
        self.switch_bar = QFrame(); self.switch_bar.setObjectName("card")
        sbl = QHBoxLayout(self.switch_bar); sbl.setContentsMargins(8, 5, 8, 5); sbl.setSpacing(8)
        self.switch_label = self._label("", "small"); self.switch_label.setWordWrap(True)
        sbl.addWidget(self.switch_label, 1)
        self.btn_switch_new = QPushButton(""); self.btn_switch_new.setObjectName("primary")
        self.btn_switch_new.clicked.connect(lambda: self._choose_switch(True))
        sbl.addWidget(self.btn_switch_new)
        self.btn_keep_view = QPushButton(""); self.btn_keep_view.setObjectName("paletteButton")
        self.btn_keep_view.clicked.connect(lambda: self._choose_switch(False))
        sbl.addWidget(self.btn_keep_view)
        self.switch_bar.setVisible(False)
        root.addWidget(self.switch_bar)
        body = QHBoxLayout(); body.setSpacing(10)
        self.list_panel = QWidget()
        lp = QVBoxLayout(self.list_panel); lp.setContentsMargins(0, 0, 0, 0); lp.setSpacing(5)
        self.list_title = self._label("", "section")
        lp.addWidget(self.list_title)
        self.board_list = QListWidget()
        self.board_list.setObjectName("boardList")
        self.board_list.setWordWrap(True)
        self.board_list.setIconSize(QSize(104, 64))
        self.board_list.setSpacing(4)
        self.board_list.setMinimumWidth(270); self.board_list.setMaximumWidth(360)
        self.board_list.itemClicked.connect(self._item_clicked)
        self.board_list.setAccessibleName(_tr("ui.board.list_title"))
        for pid in BC.BOARD_ORDER:
            it = QListWidgetItem()
            it.setData(Qt.UserRole, pid)
            it.setSizeHint(QSize(250, 120))
            self.board_list.addItem(it)
        lp.addWidget(self.board_list, 1)
        self.adv_btn = QToolButton()
        self.adv_btn.setObjectName("demoMenu")
        self.adv_btn.setPopupMode(QToolButton.InstantPopup)
        self.adv_btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.adv_btn.setMenu(self._build_advanced_menu())
        lp.addWidget(self.adv_btn, 0, Qt.AlignLeft)
        body.addWidget(self.list_panel, 0)
        self.detail_panel = QWidget()
        dp = QVBoxLayout(self.detail_panel); dp.setContentsMargins(0, 0, 0, 0); dp.setSpacing(4)
        self.back_btn = QPushButton(""); self.back_btn.setObjectName("link")
        self.back_btn.clicked.connect(self._go_back)
        dp.addWidget(self.back_btn, 0, Qt.AlignLeft)
        self.detail_scroll = QScrollArea()
        self.detail_scroll.setObjectName("detailsScroll")
        self.detail_scroll.setWidgetResizable(True)
        self.detail_scroll.setFrameShape(QFrame.NoFrame)
        self.detail_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.detail_content = QWidget()
        dc = QVBoxLayout(self.detail_content); dc.setContentsMargins(2, 2, 8, 8); dc.setSpacing(6)
        top = QHBoxLayout(); top.setSpacing(8)
        self.detail_title = self._label("", "heading"); self.detail_title.setWordWrap(True)
        top.addWidget(self.detail_title, 1)
        self.detail_status = self._label("", "badge")
        top.addWidget(self.detail_status, 0, Qt.AlignTop)
        self.detail_connected = self._label("", "badgeOk"); self.detail_connected.setVisible(False)
        top.addWidget(self.detail_connected, 0, Qt.AlignTop)
        dc.addLayout(top)
        self.schematic = BoardSchematic({}, self.colors)
        dc.addWidget(self.schematic)
        self.intro = self._label("", ""); self.intro.setWordWrap(True)
        dc.addWidget(self.intro)
        self.param_title = self._label("", "section")
        dc.addWidget(self.param_title)
        self.param_grid = QGridLayout(); self.param_grid.setHorizontalSpacing(10); self.param_grid.setVerticalSpacing(3)
        self.param_labels = []
        for r in range(8):
            k = self._label("", "small"); v = self._label("", "")
            k.setWordWrap(True); v.setWordWrap(True); v.setTextInteractionFlags(Qt.TextSelectableByMouse)
            self.param_grid.addWidget(k, r, 0, Qt.AlignTop); self.param_grid.addWidget(v, r, 1)
            self.param_labels.append((k, v))
        self.param_grid.setColumnStretch(1, 1)
        dc.addLayout(self.param_grid)
        self.preset_note = self._label("", "tiny"); self.preset_note.setWordWrap(True)
        dc.addWidget(self.preset_note)
        self.conn_title = self._label("", "section")
        dc.addWidget(self.conn_title)
        self.conn_row = QHBoxLayout(); self.conn_row.setSpacing(6)
        self.conn_label = self._label("", "small")
        self.conn_row.addWidget(self.conn_label)
        self.mode_combo = QComboBox()
        self.mode_combo.setMinimumWidth(190)
        self.conn_row.addWidget(self.mode_combo, 1)
        dc.addLayout(self.conn_row)
        act = QHBoxLayout(); act.setSpacing(6)
        self.connect_btn = QPushButton(""); self.connect_btn.setObjectName("primary")
        self.connect_btn.clicked.connect(self._connect_clicked)
        act.addWidget(self.connect_btn)
        self.new_instance_btn = QPushButton(""); self.new_instance_btn.setObjectName("paletteButton")
        self.new_instance_btn.clicked.connect(self._new_instance_clicked)
        act.addWidget(self.new_instance_btn)
        self.disconnect_btn = QPushButton(""); self.disconnect_btn.setObjectName("paletteButton")
        self.disconnect_btn.clicked.connect(self._disconnect_clicked)
        act.addWidget(self.disconnect_btn)
        self.cancel_btn = QPushButton(""); self.cancel_btn.setObjectName("paletteButton")
        self.cancel_btn.clicked.connect(self._cancel_clicked)
        act.addWidget(self.cancel_btn)
        act.addStretch(1)
        dc.addLayout(act)
        self.status_label = self._label("", "small"); self.status_label.setWordWrap(True)
        dc.addWidget(self.status_label)
        self.this_title = self._label("", "section")
        dc.addWidget(self.this_title)
        self.this_body = self._label("", "small"); self.this_body.setWordWrap(True); self.this_body.setTextInteractionFlags(Qt.TextSelectableByMouse)
        dc.addWidget(self.this_body)
        self.try_title = self._label("", "section")
        dc.addWidget(self.try_title)
        self.try_body = self._label("", ""); self.try_body.setWordWrap(True)
        dc.addWidget(self.try_body)
        self.limits_title = self._label("", "section")
        dc.addWidget(self.limits_title)
        self.limits_body = self._label("", ""); self.limits_body.setWordWrap(True)
        dc.addWidget(self.limits_body)
        dc.addStretch(1)
        self.detail_scroll.setWidget(self.detail_content)
        dp.addWidget(self.detail_scroll, 1)
        body.addWidget(self.detail_panel, 1)
        root.addLayout(body, 1)

    def _build_advanced_menu(self):
        menu = QMenu(self)
        for key, preset in (("msg.521946ca0df8", "l1_usb1"), ("msg.081b0b0c8487", "l1_usb2"),
                            ("msg.3cab369e23b0", "l1_dual"), ("msg.506ed6298441", "l1_b"),
                            ("msg.cf53ca709702", "sim23"), ("msg.7a3cd59d7ef4", "sim24"),
                            ("msg.693fd3baafc9", "sim32"), ("ui.menu.sim.preset.sim100", "sim100"),
                            ("msg.929e3ef0b559", "l1_old")):
            act = menu.addAction(_tr(key))
            act.triggered.connect(lambda checked=False, p=preset: self._advanced(p))
        return menu

    def _advanced(self, preset):
        try:
            self.win._add_sim_preset(preset)
        except Exception:
            pass
        self.refresh_state()

    # ------------------------------------------------------------------ text / theme
    def _badge(self, label, name: str) -> None:
        try:
            if label.objectName() != name:
                label.setObjectName(name); label.style().unpolish(label); label.style().polish(label); label.update()
        except Exception:
            pass

    def retranslate(self) -> None:
        p = BC.profile(self.current_id) or BC.profile(BC.BOARD_L1)
        self.title_label.setText(_tr("ui.board.title"))
        self.source_badge.setText(_tr("ui.board.source_badge"))
        self.subtitle.setText(_tr("ui.board.subtitle"))
        self.help_btn.setText(_tr("ui.board.help_btn")); self.help_btn.setToolTip(_tr("ui.board.help_btn"))
        self.list_title.setText(_tr("ui.board.list_title"))
        self.adv_btn.setText(_tr("ui.board.adv")); self.adv_btn.setToolTip(_tr("ui.board.adv_menu.tip"))
        self.switch_label.setText(_tr("ui.board.switch.prompt"))
        self.btn_switch_new.setText(_tr("ui.board.switch.to_new"))
        self.btn_keep_view.setText(_tr("ui.board.switch.keep"))
        self.back_btn.setText(_tr("ui.board.back"))
        self.disconnect_btn.setText(_tr("ui.board.disconnect"))
        self.disconnect_btn.setToolTip(_tr("ui.board.disconnect"))
        self.param_title.setText(_tr("ui.board.param.title"))
        self.preset_note.setText(_tr("ui.board.preset_caps"))
        self.conn_title.setText(_tr("ui.board.param.title") + " · " + _tr("ui.board.conn.mode") if False else _tr("ui.board.conn.mode"))
        self.conn_label.setText(_tr("ui.board.conn.mode"))
        self.this_title.setText(_tr("ui.board.this_connection"))
        self.try_title.setText(_tr("ui.board.try")); self.try_body.setText(_tr(p.get("try_key", "")))
        self.limits_title.setText(_tr("ui.board.limits")); self.limits_body.setText(_tr(p.get("limits_key", "")))
        self.detail_title.setText(_tr(p.get("title_key", "")))
        self.detail_status.setText(_tr(p.get("status_key", "")))
        self.schematic.set_profile(p, self.colors)
        self.intro.setText(_tr(p.get("intro_key", "")))
        for (k, v), (kk, vk) in zip(self.param_labels, p.get("param_keys", ())):
            k.setText(_tr(kk)); v.setText(_tr(vk))
        for r in range(len(p.get("param_keys", ())), len(self.param_labels)):
            self.param_labels[r][0].setVisible(False); self.param_labels[r][1].setVisible(False)
        # Connection choices are static per profile; rebuild while preserving the current choice.
        cur = self.mode_combo.currentData()
        self.mode_combo.blockSignals(True); self.mode_combo.clear()
        for data, key in p.get("connection_modes", ()):
            self.mode_combo.addItem(_tr(key), data)
        if cur is not None:
            idx = self.mode_combo.findData(cur)
            if idx >= 0:
                self.mode_combo.setCurrentIndex(idx)
        self.mode_combo.blockSignals(False)
        for i in range(self.board_list.count()):
            it = self.board_list.item(i); pid = it.data(Qt.UserRole); pr = BC.profile(pid) or {}
            it.setText(f"{_tr(pr.get('title_key', ''))}\n{_tr(pr.get('short_key', ''))}\n{_tr(pr.get('status_key', ''))}")
            it.setIcon(schematic_pixmap(pr, self.colors))
            it.setToolTip(_tr(pr.get("title_key", "")) + " · " + _tr(pr.get("status_key", "")))
        self._apply_responsive()
        self.refresh_state()

    def apply_theme(self, colors: dict) -> None:
        self.colors = dict(colors or {})
        self.schematic.set_profile(BC.profile(self.current_id) or {}, self.colors)
        for i in range(self.board_list.count()):
            it = self.board_list.item(i); pr = BC.profile(it.data(Qt.UserRole)) or {}
            it.setIcon(schematic_pixmap(pr, self.colors))

    # ------------------------------------------------------------------ selection
    def select_profile(self, pid: str | None = None, *, show_detail: bool = True) -> None:
        pid = pid if pid in BC.BOARDS else self.current_id
        self.current_id = pid
        if show_detail:
            self._narrow_detail = True
        for i in range(self.board_list.count()):
            if self.board_list.item(i).data(Qt.UserRole) == pid:
                self.board_list.blockSignals(True); self.board_list.setCurrentRow(i); self.board_list.blockSignals(False)
                break
        self.retranslate()

    def _item_clicked(self, item) -> None:
        if item is None:
            return
        pid = item.data(Qt.UserRole)
        if pid in BC.BOARDS and pid != self.current_id:
            self.current_id = pid
            self.retranslate()
        self._narrow_detail = True
        self._apply_responsive()

    def _go_back(self) -> None:
        self._narrow_detail = False
        self._apply_responsive()

    def _apply_responsive(self) -> None:
        narrow = self.width() < 760
        if narrow:
            self.list_panel.setVisible(not self._narrow_detail)
            self.detail_panel.setVisible(bool(self._narrow_detail))
            self.back_btn.setVisible(bool(self._narrow_detail))
        else:
            self.list_panel.setVisible(True)
            self.detail_panel.setVisible(True)
            self.back_btn.setVisible(False)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        try:
            self._apply_responsive()
        except Exception:
            pass

    # ------------------------------------------------------------------ state
    def _matching(self, kind: str) -> list:
        return BC.matching_boards(self.win.engine, kind)

    def refresh_state(self) -> None:
        p = BC.profile(self.current_id) or BC.profile(BC.BOARD_L1)
        existing = self._matching(p.get("kind", ""))
        first = existing[0] if existing else None
        for i in range(self.board_list.count()):
            it = self.board_list.item(i); pid = it.data(Qt.UserRole); pr = BC.profile(pid) or {}
            n = len(self._matching(pr.get("kind", "")))
            extra = f" · {_tr('ui.board.tree.connected')} {n}" if n else ""
            it.setText(f"{_tr(pr.get('title_key', ''))}\n{_tr(pr.get('short_key', ''))}\n{_tr(pr.get('status_key', ''))}{extra}")
            it.setIcon(schematic_pixmap(pr, self.colors))
        self.detail_connected.setVisible(bool(existing))
        if existing:
            self.detail_connected.setText(_tr("ui.board.tree.connected") + (f" · {len(existing)}" if len(existing) > 1 else ""))
            self._badge(self.detail_connected, "badgeOk")
        mode = p.get("default_connection", "")
        cur = self.mode_combo.currentData()
        if cur in [d for d, _k in p.get("connection_modes", ())]:
            mode = cur
        self.mode_combo.setEnabled((not self._pending) and len(p.get("connection_modes", ())) > 1)
        # Actual capability text from the first matching connected instance only.
        if first is not None:
            cap = BC.actual_capabilities(first)
            modes = ", ".join(_tr("msg." + "") if False else str(m) for m in cap.get("modes", []))
            mode_names = ", ".join(__import__("arrayreader.protocol", fromlist=["MODE_NAMES"]).MODE_NAMES.get(m, str(m)) for m in cap.get("modes", []))
            dirs = ", ".join(("FWD" if d == 1 else "REV") for d in cap.get("directions", []))
            rate = (f"{cap.get('max_port_mhz', 0) / 1000:g} Hz") if cap.get("max_port_mhz") else "—"
            temp = (_tr("ui.board.temp_mcu") if cap.get("temp_sources") else _tr("ui.board.params.sim32.temp"))
            self._badge(self.detail_status, "badgeOk")
            self.this_body.setText("\n".join([
                _tr("ui.board.this_uid", _0=cap.get("uid", "—")),
                _tr("ui.board.this_ports", _0=cap.get("interface", "—")),
                _tr("ui.board.this_modes", _0=mode_names or "—"),
                _tr("ui.board.this_dirs", _0=dirs or "—"),
                _tr("ui.board.this_rates", _0=rate),
                _tr("ui.board.this_temp", _0=temp),
                f"INFO: {cap.get('rows', 0)}x{cap.get('cols', 0)} · map {cap.get('map_id', '—')} · protocol {cap.get('protocol', '—')}",
            ]))
            self.this_title.setVisible(True); self.this_body.setVisible(True)
        else:
            self._badge(self.detail_status, "badge" if p.get("status") == "existing" else "badgeWarn")
            self.this_body.setText("")
            self.this_title.setVisible(False); self.this_body.setVisible(False)
        # Buttons and status
        if self._pending:
            self.connect_btn.setText(_tr("ui.board.connecting"))
            self.connect_btn.setEnabled(False)
            self.new_instance_btn.setVisible(False)
            self.cancel_btn.setVisible(True)
            self.disconnect_btn.setVisible(False)
            self.status_label.setText(_tr("ui.board.connecting"))
        elif self._last_error:
            self.connect_btn.setText(_tr("ui.board.connect"))
            self.connect_btn.setEnabled(True)
            self.new_instance_btn.setVisible(bool(existing))
            self.cancel_btn.setVisible(False)
            self.disconnect_btn.setVisible(bool(existing))
            self.status_label.setText(self._last_error)
        elif existing:
            self.connect_btn.setText(_tr("ui.board.locate_existing"))
            self.connect_btn.setEnabled(True)
            self.new_instance_btn.setVisible(True)
            self.new_instance_btn.setText(_tr("ui.board.new_instance"))
            self.cancel_btn.setVisible(False)
            self.disconnect_btn.setVisible(True)
            self.disconnect_btn.setEnabled(getattr(first, "state", "idle") in ("idle", ""))
            state = getattr(first, "state", "idle")
            state_txt = _tr("ui.board.connected_idle") if state in ("idle", "") else state
            self.status_label.setText(f"{state_txt} · {self.win.engine.board_display(first)}")
        else:
            self.connect_btn.setText(_tr("ui.board.connect"))
            self.connect_btn.setEnabled(True)
            self.new_instance_btn.setVisible(False)
            self.cancel_btn.setVisible(False)
            self.disconnect_btn.setVisible(False)
            self.status_label.setText(_tr("ui.board.tip.browse"))
        if self._choice_key is not None:
            self.switch_bar.setVisible(True)
        self._apply_responsive()

    # ------------------------------------------------------------------ actions
    def set_connecting(self, pending: bool) -> None:
        self._pending = bool(pending)
        if pending:
            self._last_error = ""
        self.refresh_state()

    def set_error(self, message: str) -> None:
        self._pending = False
        self._last_error = str(message or "")
        self.refresh_state()

    def show_switch_choice(self, board_key: str) -> None:
        self._choice_key = str(board_key or "")
        self._pending = False
        self._last_error = ""
        self.switch_bar.setVisible(True)
        self.refresh_state()

    def _choose_switch(self, switch: bool) -> None:
        key = self._choice_key or ""
        self._choice_key = None
        self.switch_bar.setVisible(False)
        try:
            self.win._boards_choose_switch(key, bool(switch))
        except Exception:
            pass
        self.refresh_state()

    def _connect_clicked(self) -> None:
        if self._pending:
            return
        p = BC.profile(self.current_id) or BC.profile(BC.BOARD_L1)
        existing = self._matching(p.get("kind", ""))
        if existing:
            self._last_error = ""
            try:
                self.win._boards_locate_from_center(p.get("kind", ""), existing[0].key)
            except Exception as exc:
                self.set_error(str(exc))
            return
        self._start_connect(force_new=False)

    def _new_instance_clicked(self) -> None:
        if self._pending:
            return
        self._start_connect(force_new=True)

    def _start_connect(self, *, force_new: bool) -> None:
        p = BC.profile(self.current_id) or BC.profile(BC.BOARD_L1)
        mode = self.mode_combo.currentData() or p.get("default_connection", "")
        self._last_error = ""
        self.set_connecting(True)
        try:
            self.win._boards_connect_from_center(p.get("kind", ""), str(mode), force_new=bool(force_new))
        except Exception as exc:
            self.set_error(type(exc).__name__ + ": " + str(exc))

    def _cancel_clicked(self) -> None:
        if not self._pending:
            return
        try:
            self.win._boards_cancel_connect()
        except Exception:
            pass
        self._pending = False
        self._last_error = ""
        self.refresh_state()

    def _disconnect_clicked(self) -> None:
        p = BC.profile(self.current_id) or {}
        existing = self._matching(p.get("kind", ""))
        if not existing:
            return
        try:
            ok = self.win._boards_disconnect(existing[0].key)
        except Exception:
            ok = False
        if not ok:
            self._last_error = _tr("ui.capture.stop_all_tip")
        else:
            self._last_error = ""
        self.refresh_state()

    def _open_help(self) -> None:
        try:
            self.win.open_help_context(page=getattr(self.win, "PAGE_BOARDS", 10))
        except Exception:
            pass
