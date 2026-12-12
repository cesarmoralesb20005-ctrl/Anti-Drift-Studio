"""Full-stage Gunsmith 3D calibration HUD (Battlefield/MW attachment-inspired studio)."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import theme
from ..config import (
    AXIS_MAX,
    TRIGGER_MAX,
    AntiDriftConfig,
    compute_corrected_stick,
    compute_trigger_output,
    normalize_axis,
)
from ..evdev_reader import ControllerState
from .circularity_dialog import (
    CIRCULARITY_SECTORS,
    compute_circularity_metrics,
    record_circularity_sample,
)
from .controller_3d_widget import CONTROLLER_3D_PRESETS, Controller3DWidget, merge_3d_palette
from .fit_scroll import B7MarkWidget, FitWidthScrollArea
from .stick_plot_widget import StickPlotWidget


# Normalized canvas coordinates matching Controller3DScene.qml _slotCardNormalized
_SLOT_ANCHORS: dict[str, tuple[float, float]] = {
    "trigger_l": (0.22, 0.19),
    "core_lat": (0.50, 0.17),
    "trigger_r": (0.78, 0.19),
    "stick_l": (0.22, 0.80),
    "stick_r": (0.50, 0.82),
    "colors": (0.78, 0.80),
}

_SLOT_ORDER: tuple[tuple[str, str, str], ...] = (
    ("stick_l", "L3", "STICK IZQ."),
    ("stick_r", "R3", "STICK DER."),
    ("trigger_l", "LT", "GATILLO IZQ."),
    ("trigger_r", "RT", "GATILLO DER."),
    ("core_lat", "⚡", "MOTOR / LATENCIA"),
    ("colors", "◈", "ASPECTO 3D"),
)


class _GunsmithPinCard(QPushButton):
    """Floating attachment slot callout card anchored by a 3D leader line."""

    def __init__(self, slot_id: str, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.slot_id = slot_id
        self._title = title
        self._subtitle = ""
        self._selected = False
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(164, 52)
        self._apply_theme(theme.current())
        self._sync_text()
        theme.on_change(self._apply_theme)

    def set_subtitle(self, text: str) -> None:
        if text != self._subtitle:
            self._subtitle = text
            self._sync_text()

    def set_selected(self, selected: bool) -> None:
        if self._selected != selected:
            self._selected = selected
            self._sync_style()

    def _sync_text(self) -> None:
        self.setText(f"+  {self._title}\n{self._subtitle}")

    def _apply_theme(self, pal: dict[str, str] | None = None) -> None:
        self._sync_style(pal)

    def _sync_style(self, pal: dict[str, str] | None = None) -> None:
        pal = pal or theme.current()
        if self._selected:
            self.setStyleSheet(
                f"QPushButton {{ background-color: {theme.rgba(pal['accent_dim_bg'], 0.92)}; "
                f"border: 1.5px solid {pal['accent']}; border-radius: 7px; padding: 5px 9px; "
                f"color: {pal['accent_dim_fg']}; text-align: left; font-family: 'JetBrains Mono', monospace; "
                f"font-size: 10.5px; font-weight: 700; }}"
                f"QPushButton:hover {{ border-color: {pal['accent_bright']}; "
                f"background-color: {theme.rgba(pal['accent_dim_bg'], 0.98)}; }}"
            )
        else:
            self.setStyleSheet(
                f"QPushButton {{ background-color: {theme.rgba(pal['panel_bg'], 0.84)}; "
                f"border: 1px solid {theme.rgba(pal['border_hover'], 0.72)}; border-radius: 7px; padding: 5px 9px; "
                f"color: {pal['text']}; text-align: left; font-family: 'JetBrains Mono', monospace; "
                f"font-size: 10.5px; font-weight: 600; }}"
                f"QPushButton:hover {{ border-color: {pal['accent']}; "
                f"background-color: {theme.rgba(pal['btn_hover'], 0.92)}; }}"
            )


class _TriggerGaugeWidget(QWidget):
    """2D trigger bar + response curve visualizer matching StickPlotWidget's matte style."""

    def __init__(self, tag: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._tag = tag
        self._dz = 0.0
        self._max_out = 1.0
        self._curve = 1.0
        self._hair = False
        self._raw_val = 0
        self._out_val = 0
        self._connected = False
        self.setFixedHeight(112)
        theme.on_change(self._apply_theme)

    def _apply_theme(self, _pal: dict[str, str] | None = None) -> None:
        self.update()

    def set_params(self, dz: float, max_out: float, curve: float, hair_trigger: bool) -> None:
        self._dz = dz
        self._max_out = max_out
        self._curve = curve
        self._hair = bool(hair_trigger)
        self.update()

    def set_live_values(self, raw_val: int, out_val: int, connected: bool) -> None:
        self._raw_val = raw_val
        self._out_val = out_val
        self._connected = connected
        self.update()

    def paintEvent(self, _event) -> None:  # type: ignore[override]
        pal = theme.current()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)

        w = float(self.width())
        h = float(self.height())
        p.setPen(QPen(QColor(pal["border"]), 1.2))
        p.setBrush(QColor(pal["inset_bg"]))
        p.drawRoundedRect(QRectF(0.5, 0.5, w - 1.0, h - 1.0), 8.0, 8.0)

        # Left vertical bar (same rounded trigger bar style as 2D ControllerWidget)
        bar_rect = QRectF(12.0, 12.0, 44.0, h - 24.0)
        p.setPen(QPen(QColor(pal["border_hover"]), 1.2))
        p.setBrush(QColor(pal["panel_bg"]))
        p.drawRoundedRect(bar_rect, 6.0, 6.0)

        # Deadzone shade at bottom & Max-cap line inside bar
        if self._dz > 0.005:
            dz_h = bar_rect.height() * min(0.95, self._dz)
            dz_col = QColor(pal["err"])
            dz_col.setAlpha(42)
            p.setPen(Qt.NoPen)
            p.setBrush(dz_col)
            p.drawRect(QRectF(bar_rect.left() + 2, bar_rect.bottom() - dz_h, bar_rect.width() - 4, dz_h))

        cap_y = bar_rect.bottom() - bar_rect.height() * max(0.10, min(1.0, self._max_out))
        p.setPen(QPen(QColor(pal["accent3"]), 1.1, Qt.DashLine))
        p.drawLine(QPointF(bar_rect.left() + 2, cap_y), QPointF(bar_rect.right() - 2, cap_y))

        raw_frac = max(0.0, min(1.0, float(self._raw_val) / float(TRIGGER_MAX)))
        out_frac = max(0.0, min(1.0, float(self._out_val) / float(TRIGGER_MAX)))
        if out_frac > 0.01:
            fill_h = bar_rect.height() * out_frac
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(pal["accent"]))
            p.drawRoundedRect(
                QRectF(
                    bar_rect.left() + 2.5,
                    bar_rect.bottom() - fill_h + 2.0,
                    bar_rect.width() - 5.0,
                    max(4.0, fill_h - 4.0),
                ),
                4.0,
                4.0,
            )
        if raw_frac > 0.01:
            raw_y = bar_rect.bottom() - bar_rect.height() * raw_frac
            p.setPen(QPen(QColor(pal["err"]), 1.8))
            p.drawLine(QPointF(bar_rect.left() + 3, raw_y), QPointF(bar_rect.right() - 3, raw_y))

        p.setPen(QColor(pal["text"]))
        p.setFont(self.font())
        p.drawText(bar_rect, Qt.AlignCenter, f"{self._tag}\n{round(out_frac * 100)}%")

        # Right response curve plot X (raw 0..100%) -> Y (output 0..100%)
        g_rect = QRectF(bar_rect.right() + 14.0, 12.0, max(60.0, w - bar_rect.right() - 26.0), h - 24.0)
        p.setPen(QPen(QColor(pal["border"]), 1.0))
        p.setBrush(QColor(pal["panel_bg"]))
        p.drawRect(g_rect)

        # Diagonal reference
        ref_col = QColor(pal["muted"])
        ref_col.setAlpha(52)
        p.setPen(QPen(ref_col, 1.0, Qt.DashLine))
        p.drawLine(g_rect.bottomLeft(), g_rect.topRight())

        # Deadzone vertical zone
        if self._dz > 0.005:
            dz_w = g_rect.width() * min(0.95, self._dz)
            dz_zone = QColor(pal["err"])
            dz_zone.setAlpha(30)
            p.setPen(Qt.NoPen)
            p.setBrush(dz_zone)
            p.drawRect(QRectF(g_rect.left(), g_rect.top(), dz_w, g_rect.height()))

        # Response curve path using exact config math
        path = QPainterPath()
        steps = 40
        for i in range(steps + 1):
            t_raw = round((i / steps) * TRIGGER_MAX)
            t_out = compute_trigger_output(t_raw, self._dz, self._max_out, self._curve, self._hair)
            px = g_rect.left() + (i / steps) * g_rect.width()
            py = g_rect.bottom() - (t_out / float(TRIGGER_MAX)) * g_rect.height()
            if i == 0:
                path.moveTo(px, py)
            else:
                path.lineTo(px, py)
        p.setPen(QPen(QColor(pal["accent_bright"]), 2.0))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)

        # Live dot on curve: red (raw input X) + green/ok (output Y)
        dot_x = g_rect.left() + raw_frac * g_rect.width()
        dot_y = g_rect.bottom() - out_frac * g_rect.height()
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(pal["err"]))
        p.drawEllipse(QPointF(dot_x, g_rect.bottom() - raw_frac * g_rect.height()), 4.0, 4.0)
        p.setBrush(QColor(pal["ok"]))
        p.drawEllipse(QPointF(dot_x, dot_y), 4.8, 4.8)


class GunsmithStageWidget(QWidget):
    """Full-stage Gunsmith 3D calibration workspace spanning the entire Arreglar Drift view."""

    config_changed = Signal(object)  # AntiDriftConfig copy
    switch_to_2d_requested = Signal()
    auto_calibrate_requested = Signal()
    circularity_test_requested = Signal()
    capture_center_requested = Signal(str)
    toggle_simulator_requested = Signal(bool)
    reconnect_requested = Signal()
    apply_changes_requested = Signal()
    revert_changes_requested = Signal()
    reset_defaults_requested = Signal()
    family_selected = Signal(object)

    def __init__(self, view3d: Controller3DWidget, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.view3d = view3d
        self._config = AntiDriftConfig()
        self._state = ControllerState()
        self._family_override: str | None = None
        self._selected_slot: str = ""
        self._syncing_ui = False
        self._dirty = False
        self._edge_test_active = False
        self._edge_sectors_l: list[float] = [0.0] * CIRCULARITY_SECTORS
        self._edge_sectors_r: list[float] = [0.0] * CIRCULARITY_SECTORS
        self._intro_veil_active = False
        self._intro_veil_timer = QTimer(self)
        self._intro_veil_timer.setSingleShot(True)
        self._intro_veil_timer.timeout.connect(self._end_intro_veil)

        self._pin_cards: dict[str, _GunsmithPinCard] = {}
        self._dynamic_pin_targets: dict[str, dict] = {}
        self._dock_btns: dict[str, QPushButton] = {}
        self._slot_page_idx: dict[str, int] = {}
        self._pill_buttons: list[QPushButton] = []
        self._accent_buttons: list[QPushButton] = []
        self._hw_connected: bool = False
        self._stick_badge_state: dict[str, str] = {"L": "off", "R": "off"}

        self.setMinimumSize(640, 460)
        self._build_ui()
        self._apply_theme(theme.current())
        theme.on_change(self._apply_theme)
        self.view3d.slot_targets_changed.connect(self._on_dynamic_pin_targets)

    def _reg_pill(self, btn: QPushButton) -> QPushButton:
        self._pill_buttons.append(btn)
        return btn

    def _reg_accent(self, btn: QPushButton) -> QPushButton:
        self._accent_buttons.append(btn)
        return btn

    def _build_ui(self) -> None:
        # Full-bleed 3D canvas background
        base_lay = QGridLayout(self)
        base_lay.setContentsMargins(0, 0, 0, 0)
        base_lay.setSpacing(0)
        self.view3d.setParent(self)
        base_lay.addWidget(self.view3d, 0, 0)

        # ── 1. Top Tactical HUD Bar ──
        self._top_bar = QFrame(self)
        self._top_bar.setObjectName("GunsmithHudBar")
        tb = QHBoxLayout(self._top_bar)
        tb.setContentsMargins(10, 6, 10, 6)
        tb.setSpacing(6)

        tb.addWidget(B7MarkWidget(28))
        self._title_lbl = QLabel("GUNSMITH 3D")
        tb.addWidget(self._title_lbl)

        self._hw_badge = QLabel("Buscando mando...")
        tb.addWidget(self._hw_badge)

        self._hz_badge = QLabel("0 Hz")
        tb.addWidget(self._hz_badge)

        self._prof_pill = QLabel("Perfil: Estándar")
        tb.addWidget(self._prof_pill)
        tb.addStretch(1)

        self._family_btn = self._reg_pill(QPushButton("Auto: Xbox ▾"))
        fam_menu = QMenu(self._family_btn)
        for fk, fl in (
            (None, "Automático (según mando)"),
            ("xbox", "Xbox Series / One"),
            ("playstation", "PlayStation DualSense"),
            ("joycon", "Nintendo Joy-Con"),
        ):
            act = fam_menu.addAction(fl)
            act.triggered.connect(lambda _=False, fam=fk: self.family_selected.emit(fam))
        self._family_btn.setMenu(fam_menu)
        tb.addWidget(self._family_btn)

        self._btn_2d = self._reg_pill(QPushButton("Vista 2D"))
        self._btn_2d.setToolTip("Volver a la vista clásica 2D")
        self._btn_2d.clicked.connect(self.switch_to_2d_requested.emit)
        tb.addWidget(self._btn_2d)

        self._sim_btn = self._reg_pill(QPushButton("Probar"))
        self._sim_btn.setCheckable(True)
        self._sim_btn.toggled.connect(self.toggle_simulator_requested.emit)
        tb.addWidget(self._sim_btn)

        self._btn_edge_test = self._reg_pill(QPushButton("Test bordes"))
        self._btn_edge_test.setCheckable(True)
        self._btn_edge_test.clicked.connect(lambda: self.toggle_edge_test())
        tb.addWidget(self._btn_edge_test)

        self._btn_cal = self._reg_pill(QPushButton("Calibrar ahora"))
        self._btn_cal.clicked.connect(self.auto_calibrate_requested.emit)
        tb.addWidget(self._btn_cal)

        self._btn_apply = self._reg_accent(QPushButton("Aplicar cambios"))
        self._btn_apply.clicked.connect(self.apply_changes_requested.emit)
        tb.addWidget(self._btn_apply)

        # ── 2. Compact Camera & Live Telemetry Sub-Strip (leaves full left/center/right arena open) ──
        self._cam_bar = QFrame(self)
        self._cam_bar.setObjectName("GunsmithCamBar")
        cb_lay = QHBoxLayout(self._cam_bar)
        cb_lay.setContentsMargins(10, 4, 10, 4)
        cb_lay.setSpacing(6)

        self._fam_big_lbl = QLabel("XBOX SERIES")
        cb_lay.addWidget(self._fam_big_lbl)

        for preset, lbl in (
            ("front", "Frontal"),
            ("iso", "3/4"),
            ("triggers", "Gatillos"),
            ("rear", "Trasera"),
        ):
            cb = self._reg_pill(QPushButton(lbl))
            cb.clicked.connect(lambda _=False, p=preset: self._on_camera_preset(p))
            cb_lay.addWidget(cb)

        btn_colors = self._reg_pill(QPushButton("Colores 3D..."))
        btn_colors.clicked.connect(self.view3d.open_color_customizer)
        cb_lay.addWidget(btn_colors)

        cb_lay.addStretch(1)

        self._btn_readout = QLabel("Pulsa o mueve el mando")
        cb_lay.addWidget(self._btn_readout)

        self._spec_telem = QLabel("L 0% · R 0% · LT 0% · RT 0%")
        cb_lay.addWidget(self._spec_telem)

        # ── 3. Floating 3D-Linked Attachment Pin Cards ──
        for slot_id, _short, title in _SLOT_ORDER:
            pin = _GunsmithPinCard(slot_id, title, self)
            pin.clicked.connect(lambda _=False, sid=slot_id: self.select_slot(sid))
            self._pin_cards[slot_id] = pin

        # ── 4. Right Tactical Attachment Inspector Card (hidden until a slot is selected) ──
        self._inspector_card = QFrame(self)
        self._inspector_card.setObjectName("InspectorCard")
        self._inspector_card.setVisible(False)
        ins_lay = QVBoxLayout(self._inspector_card)
        ins_lay.setContentsMargins(14, 11, 14, 12)
        ins_lay.setSpacing(8)

        ins_hdr = QHBoxLayout()
        self._ins_title = QLabel("SLOT")
        ins_hdr.addWidget(self._ins_title)
        ins_hdr.addStretch(1)
        btn_close = self._reg_pill(QPushButton("✕"))
        btn_close.setFixedSize(24, 24)
        btn_close.clicked.connect(lambda: self.select_slot(""))
        ins_hdr.addWidget(btn_close)
        ins_lay.addLayout(ins_hdr)

        self._ins_stack = QStackedWidget()
        self._build_inspector_pages()
        ins_scroll = FitWidthScrollArea()
        ins_scroll.setStyleSheet("background: transparent; border: none;")
        ins_scroll.setWidget(self._ins_stack)
        ins_lay.addWidget(ins_scroll, 1)

        # ── 5. Bottom Gunsmith Loadout Strip ──
        self._bottom_dock = QFrame(self)
        self._bottom_dock.setObjectName("GunsmithHudBar")
        bd = QHBoxLayout(self._bottom_dock)
        bd.setContentsMargins(10, 6, 10, 6)
        bd.setSpacing(6)

        for slot_id, badge, title in _SLOT_ORDER:
            b = self._reg_pill(QPushButton(f"[{badge}] {title}"))
            b.setCheckable(True)
            b.clicked.connect(lambda _=False, sid=slot_id: self.select_slot(sid))
            self._dock_btns[slot_id] = b
            bd.addWidget(b)

        bd.addStretch(1)
        self._dirty_lbl = QLabel("Guardado")
        bd.addWidget(self._dirty_lbl)

        self._btn_revert = self._reg_pill(QPushButton("Deshacer"))
        self._btn_revert.clicked.connect(self.revert_changes_requested.emit)
        bd.addWidget(self._btn_revert)

        btn_reset = self._reg_pill(QPushButton("Restablecer"))
        btn_reset.clicked.connect(self.reset_defaults_requested.emit)
        bd.addWidget(btn_reset)

        self._sync_ui_from_config()

    def _build_inspector_pages(self) -> None:
        # Pages 0 & 1: Stick L / Stick R
        self._stick_ui: dict[str, dict] = {}
        for side, title_txt in (("L", "STICK IZQUIERDO (L3)"), ("R", "STICK DERECHO (R3)")):
            pg = QWidget()
            pl = QVBoxLayout(pg)
            pl.setContentsMargins(0, 2, 0, 2)
            pl.setSpacing(6)

            # Classic 2D Deadzone Circle + Red Raw & Green Clean Dots + Interactive Recenter
            plot_row = QHBoxLayout()
            plot_row.setSpacing(10)
            plot = StickPlotWidget(side)
            plot.setFixedSize(124, 124)
            plot.center_changed.connect(lambda cx, cy, s=side: self._on_plot_center_clicked(s, cx, cy))
            plot_row.addWidget(plot)

            plot_meta = QVBoxLayout()
            plot_meta.setSpacing(4)
            st_badge = QLabel("Sin señal")
            plot_meta.addWidget(st_badge)
            leg = QLabel()
            leg.setTextFormat(Qt.RichText)
            plot_meta.addWidget(leg)
            plot_meta.addStretch(1)
            plot_row.addLayout(plot_meta, 1)
            pl.addLayout(plot_row)

            # Deadzone row
            dz_hdr = QHBoxLayout()
            dz_hdr.addWidget(QLabel("Zona muerta:"))
            dz_val = QLabel("8%")
            dz_hdr.addStretch(1)
            dz_hdr.addWidget(dz_val)
            pl.addLayout(dz_hdr)

            dz_s = QSlider(Qt.Horizontal)
            dz_s.setRange(0, 45)
            dz_s.valueChanged.connect(lambda v, s=side: self._on_stick_dz_changed(s, v))
            pl.addWidget(dz_s)

            pre_row = QHBoxLayout()
            for lbl, pct in (("Fino 8%", 8), ("Normal 15%", 15), ("Fuerte 24%", 24)):
                pb = self._reg_pill(QPushButton(lbl))
                pb.clicked.connect(lambda _=False, p=pct, s=side: self._on_stick_dz_changed(s, p, sync_slider=True))
                pre_row.addWidget(pb)
            pl.addLayout(pre_row)

            # Shape selector
            sh_row = QHBoxLayout()
            sh_row.addWidget(QLabel("Forma:"))
            sh_btns = {}
            for mid, mtxt in (("axial", "Cruz"), ("radial", "Círculo"), ("hybrid", "Mixta")):
                sb = self._reg_pill(QPushButton(mtxt))
                sb.setCheckable(True)
                sb.clicked.connect(lambda _=False, m=mid: self._on_shape_selected(m))
                sh_btns[mid] = sb
                sh_row.addWidget(sb)
            pl.addLayout(sh_row)

            # Outer edge anti-slowturn
            out_hdr = QHBoxLayout()
            out_hdr.addWidget(QLabel("Compensar bordes (Anti-Slowturn):"))
            out_lbl = QLabel("0%")
            out_hdr.addStretch(1)
            out_hdr.addWidget(out_lbl)
            pl.addLayout(out_hdr)

            out_s = QSlider(Qt.Horizontal)
            out_s.setRange(0, 30)
            out_s.valueChanged.connect(lambda v, s=side: self._on_outer_changed(s, v))
            pl.addWidget(out_s)

            # Manual centers + Capture
            c_row = QHBoxLayout()
            c_row.addWidget(QLabel("Centro X/Y:"))
            cx_sp = QSpinBox(); cx_sp.setRange(-25000, 25000); cx_sp.setSingleStep(150)
            cy_sp = QSpinBox(); cy_sp.setRange(-25000, 25000); cy_sp.setSingleStep(150)
            cx_sp.valueChanged.connect(lambda _v, s=side: self._on_center_spin(s))
            cy_sp.valueChanged.connect(lambda _v, s=side: self._on_center_spin(s))
            c_row.addWidget(cx_sp)
            c_row.addWidget(cy_sp)
            cap_b = self._reg_pill(QPushButton("Capturar"))
            cap_b.clicked.connect(lambda _=False, s=side: self.capture_center_requested.emit(s))
            c_row.addWidget(cap_b)
            pl.addLayout(c_row)

            if side == "R":
                self._g_prec_chk = QCheckBox("Apuntado Preciso (LT → RS)")
                self._g_prec_chk.toggled.connect(self._on_prec_changed)
                pl.addWidget(self._g_prec_chk)
                p_row = QHBoxLayout()
                self._g_prec_slider = QSlider(Qt.Horizontal)
                self._g_prec_slider.setRange(15, 80)
                self._g_prec_slider.valueChanged.connect(self._on_prec_scale_changed)
                self._g_prec_lbl = QLabel("35%")
                p_row.addWidget(QLabel("Escala:"))
                p_row.addWidget(self._g_prec_slider, 1)
                p_row.addWidget(self._g_prec_lbl)
                pl.addLayout(p_row)

            act_row = QHBoxLayout()
            b_circ = self._reg_pill(QPushButton("Test de bordes"))
            b_circ.clicked.connect(lambda: self.set_edge_test_active(True))
            b_cal = self._reg_accent(QPushButton("Calibrar centro"))
            b_cal.clicked.connect(self.auto_calibrate_requested.emit)
            act_row.addWidget(b_circ)
            act_row.addWidget(b_cal)
            pl.addLayout(act_row)
            pl.addStretch(1)

            slot_key = "stick_l" if side == "L" else "stick_r"
            self._slot_page_idx[slot_key] = self._ins_stack.addWidget(pg)
            self._stick_ui[side] = {
                "plot": plot,
                "status_badge": st_badge,
                "legend": leg,
                "dz_s": dz_s,
                "dz_lbl": dz_val,
                "sh_btns": sh_btns,
                "out_s": out_s,
                "out_lbl": out_lbl,
                "cx": cx_sp,
                "cy": cy_sp,
            }

        # Pages 2 & 3: Triggers LT / RT (same clear 2D layout + live meter/curve graph)
        self._trig_ui: dict[str, dict] = {}
        for tkey, ttitle in (
            ("LT", "Gatillo Izquierdo (LT / Freno)"),
            ("RT", "Gatillo Derecho (RT / Gas)"),
        ):
            pg = QWidget()
            pl = QVBoxLayout(pg)
            pl.setContentsMargins(0, 2, 0, 2)
            pl.setSpacing(7)

            hdr_row = QHBoxLayout()
            t_lbl = QLabel(ttitle)
            hdr_row.addWidget(t_lbl)
            hdr_row.addStretch(1)
            max_badge = QLabel("Tope: 100%")
            hdr_row.addWidget(max_badge)
            pl.addLayout(hdr_row)

            m_pre = QHBoxLayout()
            for p_pct in (100, 75, 50, 35):
                mb = self._reg_pill(QPushButton(f"{p_pct}%"))
                m_pre.addWidget(mb)
            pl.addLayout(m_pre)

            gauge = _TriggerGaugeWidget(tkey)
            pl.addWidget(gauge)

            max_hdr = QHBoxLayout()
            max_hdr.addWidget(QLabel("Salida máxima:"))
            max_lbl = QLabel("100%")
            max_hdr.addStretch(1)
            max_hdr.addWidget(max_lbl)
            pl.addLayout(max_hdr)

            max_s = QSlider(Qt.Horizontal)
            max_s.setRange(10, 100)
            max_s.valueChanged.connect(lambda v, k=tkey: self._on_trig_changed(k))
            pl.addWidget(max_s)

            for bi in range(m_pre.count()):
                btn_item = m_pre.itemAt(bi).widget()
                if isinstance(btn_item, QPushButton):
                    pct_val = int(btn_item.text().rstrip("%"))
                    btn_item.clicked.connect(lambda _=False, v=pct_val, s=max_s: s.setValue(v))

            dz_hdr = QHBoxLayout()
            dz_hdr.addWidget(QLabel("Zona muerta:"))
            dz_lbl = QLabel("0%")
            dz_hdr.addStretch(1)
            dz_hdr.addWidget(dz_lbl)
            pl.addLayout(dz_hdr)
            dz_s = QSlider(Qt.Horizontal)
            dz_s.setRange(0, 35)
            dz_s.valueChanged.connect(lambda _v, k=tkey: self._on_trig_changed(k))
            pl.addWidget(dz_s)

            c_hdr = QHBoxLayout()
            c_hdr.addWidget(QLabel("Curva progreso:"))
            c_lbl = QLabel("1.00")
            c_hdr.addStretch(1)
            c_hdr.addWidget(c_lbl)
            pl.addLayout(c_hdr)
            c_s = QSlider(Qt.Horizontal)
            c_s.setRange(40, 250)
            c_s.valueChanged.connect(lambda _v, k=tkey: self._on_trig_changed(k))
            pl.addWidget(c_s)

            hair_chk = QCheckBox("Gatillos rápidos (Hair Trigger)")
            hair_chk.toggled.connect(self._on_hair_changed)
            pl.addWidget(hair_chk)
            pl.addStretch(1)

            slot_key = "trigger_l" if tkey == "LT" else "trigger_r"
            self._slot_page_idx[slot_key] = self._ins_stack.addWidget(pg)
            self._trig_ui[tkey] = {
                "title_lbl": t_lbl,
                "badge": max_badge,
                "gauge": gauge,
                "max_s": max_s,
                "max_lbl": max_lbl,
                "dz_s": dz_s,
                "dz_lbl": dz_lbl,
                "c_s": c_s,
                "c_lbl": c_lbl,
                "hair_chk": hair_chk,
            }

        # Page 4: Motor & Latencia
        pg_lat = QWidget()
        pl_l = QVBoxLayout(pg_lat)
        pl_l.setContentsMargins(0, 2, 0, 2)
        pl_l.setSpacing(8)
        pl_l.addWidget(QLabel("Curva de respuesta:"))
        r_row = QHBoxLayout()
        self._g_curve_btns: dict[float, QPushButton] = {}
        for lbl, cv in (("Normal", 1.00), ("Rápida", 0.78), ("Instantánea", 0.62)):
            cb = self._reg_pill(QPushButton(lbl))
            cb.setCheckable(True)
            cb.clicked.connect(lambda _=False, v=cv: self._on_curve_clicked(v))
            self._g_curve_btns[cv] = cb
            r_row.addWidget(cb)
        pl_l.addLayout(r_row)

        self._g_low_lat = QCheckBox("Modo Baja Latencia (fuzz=0 y lotes)")
        self._g_low_lat.toggled.connect(self._on_low_lat_toggled)
        pl_l.addWidget(self._g_low_lat)

        self._g_nintendo = QCheckBox("Layout Nintendo (A↔B, X↔Y)")
        self._g_nintendo.toggled.connect(self._on_nintendo_toggled)
        pl_l.addWidget(self._g_nintendo)

        deb_row = QHBoxLayout()
        deb_row.addWidget(QLabel("Anti-rebote:"))
        self._g_deb_lbl = QLabel("0 ms")
        deb_row.addStretch(1); deb_row.addWidget(self._g_deb_lbl)
        pl_l.addLayout(deb_row)
        self._g_deb_s = QSlider(Qt.Horizontal); self._g_deb_s.setRange(0, 45)
        self._g_deb_s.valueChanged.connect(self._on_deb_changed)
        pl_l.addWidget(self._g_deb_s)

        rum_row = QHBoxLayout()
        rum_row.addWidget(QLabel("Vibración (Rumble):"))
        self._g_rum_lbl = QLabel("100%")
        rum_row.addStretch(1); rum_row.addWidget(self._g_rum_lbl)
        pl_l.addLayout(rum_row)
        self._g_rum_s = QSlider(Qt.Horizontal); self._g_rum_s.setRange(0, 100)
        self._g_rum_s.valueChanged.connect(self._on_rum_changed)
        pl_l.addWidget(self._g_rum_s)
        pl_l.addStretch(1)
        self._slot_page_idx["core_lat"] = self._ins_stack.addWidget(pg_lat)

        # Page 5: Aspecto 3D rápido + selector por pieza
        pg_col = QWidget()
        pl_c = QVBoxLayout(pg_col)
        pl_c.setContentsMargins(0, 2, 0, 2)
        pl_c.setSpacing(8)
        pl_c.addWidget(QLabel("Temas rápidos de estudio:"))

        preset_grid = QGridLayout()
        preset_grid.setSpacing(6)
        for pi, pname in enumerate(CONTROLLER_3D_PRESETS.keys()):
            pb = self._reg_pill(QPushButton(pname))
            pb.clicked.connect(
                lambda _=False, pn=pname: self.view3d.set_palette(
                    CONTROLLER_3D_PRESETS[pn], emit_signal=True
                )
            )
            preset_grid.addWidget(pb, pi // 2, pi % 2)
        pl_c.addLayout(preset_grid)

        btn_full_col = self._reg_accent(QPushButton("Personalizar cada pieza del mando..."))
        btn_full_col.clicked.connect(self.view3d.open_color_customizer)
        pl_c.addWidget(btn_full_col)
        pl_c.addStretch(1)
        self._slot_page_idx["colors"] = self._ins_stack.addWidget(pg_col)

        # Page 6: Test de Bordes (Holograma 3D en vivo sobre L3 y R3)
        pg_edge = QWidget()
        pe = QVBoxLayout(pg_edge)
        pe.setContentsMargins(0, 2, 0, 2)
        pe.setSpacing(8)
        self._e_intro_lbl = QLabel(
            "Gira ambas palancas lentamente por todo el borde exterior.\n"
            "El holograma sobre los sticks dibuja el desgaste real (ámbar/verde) vs el círculo 100%."
        )
        self._e_intro_lbl.setWordWrap(True)
        pe.addWidget(self._e_intro_lbl)

        self._edge_l_lbl = QLabel("Stick L: esperando giro exterior...")
        self._edge_l_lbl.setWordWrap(True)
        pe.addWidget(self._edge_l_lbl)

        self._edge_r_lbl = QLabel("Stick R: esperando giro exterior...")
        self._edge_r_lbl.setWordWrap(True)
        pe.addWidget(self._edge_r_lbl)

        e_btns = QHBoxLayout()
        btn_e_reset = self._reg_pill(QPushButton("Reiniciar trazo"))
        btn_e_reset.clicked.connect(self.reset_edge_test)
        btn_e_close = self._reg_pill(QPushButton("Cerrar test"))
        btn_e_close.clicked.connect(lambda: self.set_edge_test_active(False))
        e_btns.addWidget(btn_e_reset)
        e_btns.addWidget(btn_e_close)
        pe.addLayout(e_btns)

        self._btn_edge_apply = self._reg_accent(QPushButton("Aplicar compensación Anti-Slowturn"))
        self._btn_edge_apply.clicked.connect(self._apply_edge_test_comp)
        pe.addWidget(self._btn_edge_apply)
        pe.addStretch(1)
        self._slot_page_idx["edge_test"] = self._ins_stack.addWidget(pg_edge)

    def _apply_theme(self, pal: dict[str, str] | None = None) -> None:
        pal = pal or theme.current()
        hud_glass = (
            f"QFrame#GunsmithHudBar {{ background-color: {theme.rgba(pal['header_bg'], 0.86)}; "
            f"border: 1px solid {theme.rgba(pal['border_hover'], 0.72)}; border-radius: 9px; }}"
        )
        cam_glass = (
            f"QFrame#GunsmithCamBar {{ background-color: {theme.rgba(pal['panel_bg'], 0.78)}; "
            f"border: 1px solid {theme.rgba(pal['border_hover'], 0.55)}; border-radius: 8px; }}"
            "QLabel { background: transparent; border: none; }"
        )
        pill_qss = (
            f"QPushButton {{ background-color: {theme.rgba(pal['btn_bg'], 0.88)}; "
            f"border: 1px solid {pal['border']}; border-radius: 6px; padding: 4px 9px; "
            f"color: {pal['text_soft']}; font-size: 11px; font-weight: 600; }}"
            f"QPushButton:hover {{ background-color: {pal['btn_hover']}; "
            f"border-color: {pal['accent']}; color: {pal['text']}; }}"
            f"QPushButton:checked {{ background-color: {pal['accent_dim_bg']}; "
            f"border-color: {pal['accent']}; color: {pal['accent_dim_fg']}; }}"
            f"QPushButton:disabled {{ background-color: {pal['inset_bg']}; "
            f"border-color: {pal['border']}; color: {pal['disabled']}; }}"
        )
        accent_qss = (
            f"QPushButton {{ background-color: {pal['accent']}; "
            f"border: 1px solid {pal['accent_bright']}; border-radius: 6px; "
            f"padding: 5px 12px; color: #FFFFFF; font-size: 11.5px; font-weight: 700; }}"
            f"QPushButton:hover {{ background-color: {pal['accent_hover']}; }}"
            f"QPushButton:disabled {{ background-color: {pal['inset_bg']}; "
            f"border-color: {pal['border']}; color: {pal['disabled']}; }}"
        )

        self._top_bar.setStyleSheet(hud_glass)
        self._bottom_dock.setStyleSheet(hud_glass)
        self._cam_bar.setStyleSheet(cam_glass)

        self._title_lbl.setStyleSheet(
            f"color: {pal['text']}; font-family: 'JetBrains Mono', monospace; "
            "font-size: 12px; font-weight: 800; letter-spacing: 1px; background: transparent; border: none;"
        )
        self._hz_badge.setStyleSheet(
            f"background-color: {pal['inset_bg']}; border: 1px solid {pal['border']}; border-radius: 5px; "
            f"padding: 3px 8px; color: {pal['accent_bright']}; font-family: 'JetBrains Mono', monospace; "
            "font-size: 11px; font-weight: 700;"
        )
        self._prof_pill.setStyleSheet(
            f"background-color: {theme.rgba(pal['accent_dim_bg'], 0.86)}; "
            f"border: 1px solid {theme.rgba(pal['accent'], 0.55)}; "
            f"border-radius: 5px; padding: 3px 9px; color: {pal['accent_dim_fg']}; "
            "font-size: 11px; font-weight: 700;"
        )
        self._fam_big_lbl.setStyleSheet(
            f"color: {pal['text']}; font-family: 'JetBrains Mono', monospace; "
            "font-size: 11.5px; font-weight: 800; letter-spacing: 0.8px;"
        )
        self._btn_readout.setStyleSheet(f"color: {pal['muted']}; font-size: 10.5px;")
        self._spec_telem.setStyleSheet(
            f"background-color: {theme.rgba(pal['inset_bg'], 0.85)}; "
            f"border: 1px solid {pal['border']}; border-radius: 5px; padding: 3px 8px; "
            f"color: {pal['accent_bright']}; font-family: 'JetBrains Mono', monospace; "
            "font-size: 10.5px; font-weight: 700;"
        )

        self._inspector_card.setStyleSheet(
            f"QFrame#InspectorCard {{ background-color: {theme.rgba(pal['card_bg'], 0.94)}; "
            f"border: 1px solid {pal['accent']}; border-radius: 10px; }}"
            f"QLabel {{ background: transparent; border: none; color: {pal['text']}; }}"
        )
        self._ins_title.setStyleSheet(
            f"color: {pal['accent_bright']}; font-family: 'JetBrains Mono', monospace; "
            "font-size: 12px; font-weight: 800; letter-spacing: 0.8px;"
        )

        for b in self._pill_buttons:
            b.setStyleSheet(pill_qss)
        for b in self._accent_buttons:
            b.setStyleSheet(accent_qss)

        for side, ui in self._stick_ui.items():
            ui["legend"].setText(
                f"<span style='color:{pal['err']};'>● Real (raw)</span><br/>"
                f"<span style='color:{pal['ok']};'>● Limpia</span><br/>"
                f"<span style='color:{pal['muted']}; font-size:10px;'>Clic/arrastra para centrar</span>"
            )
            ui["legend"].setStyleSheet(f"color: {pal['text_soft']}; font-size: 10.5px;")
            ui["dz_lbl"].setStyleSheet(f"color: {pal['accent_bright']}; font-weight: 700;")
            ui["out_lbl"].setStyleSheet(f"color: {pal['accent3']}; font-weight: 700;")
            self._apply_stick_badge_style(side, pal)

        for ui in self._trig_ui.values():
            ui["title_lbl"].setStyleSheet(f"font-weight: 700; font-size: 12px; color: {pal['text']};")
            ui["badge"].setStyleSheet(f"color: {pal['accent_bright']}; font-weight: 700; font-size: 11.5px;")
            ui["max_lbl"].setStyleSheet(f"color: {pal['accent_bright']}; font-weight: 700;")

        self._e_intro_lbl.setStyleSheet(f"color: {pal['muted']}; font-size: 11px;")
        edge_box_qss = (
            f"background-color: {pal['inset_bg']}; border: 1px solid {pal['border']}; "
            f"border-radius: 6px; padding: 8px; color: {pal['text']}; font-size: 11px;"
        )
        self._edge_l_lbl.setStyleSheet(edge_box_qss)
        self._edge_r_lbl.setStyleSheet(edge_box_qss)

        self._apply_hw_badge_style(pal)
        self._apply_dirty_style(pal)

    def _apply_hw_badge_style(self, pal: dict[str, str] | None = None) -> None:
        pal = pal or theme.current()
        if self._hw_connected:
            self._hw_badge.setStyleSheet(
                f"background-color: {pal['accent_dim_bg']}; border: 1px solid {pal['ok']}; "
                f"border-radius: 5px; padding: 3px 8px; color: {pal['accent_dim_fg']}; "
                "font-size: 11px; font-weight: 700;"
            )
        else:
            self._hw_badge.setStyleSheet(
                f"background-color: {pal['inset_bg']}; border: 1px solid {pal['border']}; "
                f"border-radius: 5px; padding: 3px 8px; color: {pal['muted']}; "
                "font-size: 11px; font-weight: 600;"
            )

    def _apply_dirty_style(self, pal: dict[str, str] | None = None) -> None:
        pal = pal or theme.current()
        col = pal["warn"] if self._dirty else pal["muted"]
        self._dirty_lbl.setStyleSheet(
            f"color: {col}; font-size: 11px; font-weight: 700; "
            "background: transparent; border: none;"
        )

    def _apply_stick_badge_style(self, side: str, pal: dict[str, str] | None = None) -> None:
        pal = pal or theme.current()
        ui = self._stick_ui.get(side)
        if not ui:
            return
        st = self._stick_badge_state.get(side, "off")
        if st == "ok":
            ui["status_badge"].setStyleSheet(f"color: {pal['ok']}; font-size: 11px; font-weight: 700;")
        elif st == "warn":
            ui["status_badge"].setStyleSheet(f"color: {pal['warn']}; font-size: 11px; font-weight: 700;")
        else:
            ui["status_badge"].setStyleSheet(f"color: {pal['muted']}; font-size: 11px; font-weight: 600;")

    # ── Selection & Camera Framing ──
    def toggle_edge_test(self) -> None:
        self.set_edge_test_active(not self._edge_test_active)

    def set_edge_test_active(self, active: bool) -> None:
        want = bool(active)
        self._edge_test_active = want
        self._btn_edge_test.blockSignals(True)
        self._btn_edge_test.setChecked(want)
        self._btn_edge_test.blockSignals(False)
        if want:
            self.reset_edge_test()
            self._selected_slot = "edge_test"
            for pin in self._pin_cards.values():
                pin.set_selected(False)
            for b in self._dock_btns.values():
                b.blockSignals(True); b.setChecked(False); b.blockSignals(False)
            self._ins_title.setText("TEST DE BORDES · HOLOGRAMA 3D")
            self._ins_stack.setCurrentIndex(self._slot_page_idx["edge_test"])
            self._inspector_card.setVisible(True)
            self._inspector_card.raise_()
            self.view3d.set_edge_test(True, self._edge_sectors_l, self._edge_sectors_r)
            self.view3d.focus_slot("edge_test")
        else:
            self.view3d.set_edge_test(False)
            if self._selected_slot == "edge_test":
                self._selected_slot = ""
                self._inspector_card.setVisible(False)
                self.view3d.focus_slot("")
        self._relayout_hud()

    def reset_edge_test(self) -> None:
        self._edge_sectors_l = [0.0] * CIRCULARITY_SECTORS
        self._edge_sectors_r = [0.0] * CIRCULARITY_SECTORS
        self._refresh_edge_test_labels()
        if self._edge_test_active:
            self.view3d.set_edge_test(True, self._edge_sectors_l, self._edge_sectors_r)

    def _refresh_edge_test_labels(self) -> None:
        for title, sectors, lbl in (
            ("Stick Izq (L)", self._edge_sectors_l, self._edge_l_lbl),
            ("Stick Der (R)", self._edge_sectors_r, self._edge_r_lbl),
        ):
            cov, err, min_r, sug = compute_circularity_metrics(sectors)
            if cov < 8:
                lbl.setText(f"{title}\nSectores: {cov}/36 (sigue girando el borde)")
            else:
                lbl.setText(
                    f"{title}\nError medio: {err:.1f}% · Borde mín: {min_r:.0f}%\n"
                    f"Compensación sugerida: {round(sug * 100)}%"
                )

    def _apply_edge_test_comp(self) -> None:
        _, _, _, sug_l = compute_circularity_metrics(self._edge_sectors_l)
        _, _, _, sug_r = compute_circularity_metrics(self._edge_sectors_r)
        self._config.outer_comp_l = round(sug_l, 2)
        self._config.outer_comp_r = round(sug_r, 2)
        self._sync_ui_from_config()
        self._emit_config()
        self.set_edge_test_active(False)

    def select_slot(self, slot_id: str) -> None:
        if self._edge_test_active and slot_id != "edge_test":
            self._edge_test_active = False
            self._btn_edge_test.blockSignals(True)
            self._btn_edge_test.setChecked(False)
            self._btn_edge_test.blockSignals(False)
            self.view3d.set_edge_test(False)
        # Clicking already-selected slot toggles closed
        target = "" if (slot_id == self._selected_slot and slot_id != "") else slot_id
        self._selected_slot = target
        for sid, pin in self._pin_cards.items():
            pin.set_selected(sid == target)
        for sid, b in self._dock_btns.items():
            b.blockSignals(True)
            b.setChecked(sid == target)
            b.blockSignals(False)

        if target and target in self._slot_page_idx:
            title_map = dict((s, t) for s, _, t in _SLOT_ORDER)
            self._ins_title.setText(title_map.get(target, target.upper()))
            self._ins_stack.setCurrentIndex(self._slot_page_idx[target])
            self._inspector_card.setVisible(True)
            self._inspector_card.raise_()
        else:
            self._inspector_card.setVisible(False)
        self.view3d.focus_slot(target)
        self._relayout_hud()

    def _on_camera_preset(self, preset: str) -> None:
        if self._edge_test_active:
            self._edge_test_active = False
            self._btn_edge_test.blockSignals(True)
            self._btn_edge_test.setChecked(False)
            self._btn_edge_test.blockSignals(False)
            self.view3d.set_edge_test(False)
        self._selected_slot = ""
        for pin in self._pin_cards.values():
            pin.set_selected(False)
        for b in self._dock_btns.values():
            b.blockSignals(True); b.setChecked(False); b.blockSignals(False)
        self._inspector_card.setVisible(False)
        self.view3d.set_camera_preset(preset)

    # ── Inspector Signal Handlers -> AntiDriftConfig ──
    def _emit_config(self) -> None:
        if self._syncing_ui:
            return
        self._refresh_hud_summaries()
        self._sync_stick_plots_params()
        self._sync_trigger_gauges_params()
        self.config_changed.emit(self._config.copy())

    def _sync_stick_plots_params(self) -> None:
        cfg = self._config
        for side, cx, cy, dz, oc in (
            ("L", cfg.center_lx, cfg.center_ly, cfg.dz_l, cfg.outer_comp_l),
            ("R", cfg.center_rx, cfg.center_ry, cfg.dz_r, cfg.outer_comp_r),
        ):
            ui = self._stick_ui.get(side)
            if ui and "plot" in ui:
                ui["plot"].set_params(cx, cy, dz, cfg.dz_mode, oc)

    def _sync_trigger_gauges_params(self) -> None:
        cfg = self._config
        for tkey, dz, mx, cu in (
            ("LT", cfg.lt_dz, cfg.lt_max, cfg.lt_curve),
            ("RT", cfg.rt_dz, cfg.rt_max, cfg.rt_curve),
        ):
            ui = self._trig_ui.get(tkey)
            if not ui:
                continue
            ui["badge"].setText(f"Tope: {round(mx * 100)}%")
            ui["gauge"].set_params(dz, mx, cu, cfg.hair_trigger)

    def _on_stick_dz_changed(self, side: str, pct: int, sync_slider: bool = False) -> None:
        if self._syncing_ui:
            return
        if sync_slider:
            self._syncing_ui = True
            self._stick_ui[side]["dz_s"].setValue(pct)
            self._syncing_ui = False
        self._stick_ui[side]["dz_lbl"].setText(f"{pct}%")
        val = round(pct / 100.0, 3)
        if side == "L":
            self._config.dz_l = val
        else:
            self._config.dz_r = val
        self._emit_config()

    def _on_shape_selected(self, mode_id: str) -> None:
        if self._syncing_ui:
            return
        self._config.dz_mode = mode_id
        for side in ("L", "R"):
            for m, b in self._stick_ui[side]["sh_btns"].items():
                b.blockSignals(True); b.setChecked(m == mode_id); b.blockSignals(False)
        self._emit_config()

    def _on_outer_changed(self, side: str, pct: int) -> None:
        if self._syncing_ui:
            return
        self._stick_ui[side]["out_lbl"].setText(f"{pct}%")
        if side == "L":
            self._config.outer_comp_l = round(pct / 100.0, 2)
        else:
            self._config.outer_comp_r = round(pct / 100.0, 2)
        self._emit_config()

    def _on_plot_center_clicked(self, side: str, cx: int, cy: int) -> None:
        if self._syncing_ui:
            return
        ui = self._stick_ui[side]
        self._syncing_ui = True
        try:
            ui["cx"].setValue(int(cx))
            ui["cy"].setValue(int(cy))
        finally:
            self._syncing_ui = False
        if side == "L":
            self._config.center_lx = int(cx)
            self._config.center_ly = int(cy)
        else:
            self._config.center_rx = int(cx)
            self._config.center_ry = int(cy)
        self._emit_config()

    def _on_center_spin(self, side: str) -> None:
        if self._syncing_ui:
            return
        ui = self._stick_ui[side]
        if side == "L":
            self._config.center_lx = int(ui["cx"].value())
            self._config.center_ly = int(ui["cy"].value())
        else:
            self._config.center_rx = int(ui["cx"].value())
            self._config.center_ry = int(ui["cy"].value())
        self._emit_config()

    def _on_prec_changed(self, checked: bool) -> None:
        if self._syncing_ui:
            return
        self._config.precision_aim = bool(checked)
        self._emit_config()

    def _on_prec_scale_changed(self, pct: int) -> None:
        self._g_prec_lbl.setText(f"{pct}%")
        if self._syncing_ui:
            return
        self._config.precision_aim_scale = round(pct / 100.0, 2)
        self._emit_config()

    def _on_trig_changed(self, tkey: str) -> None:
        ui = self._trig_ui[tkey]
        m_pct = int(ui["max_s"].value())
        d_pct = int(ui["dz_s"].value())
        c_val = int(ui["c_s"].value()) / 100.0
        ui["max_lbl"].setText(f"{m_pct}%")
        ui["dz_lbl"].setText(f"{d_pct}%")
        ui["c_lbl"].setText(f"{c_val:.2f}")
        if self._syncing_ui:
            return
        if tkey == "LT":
            self._config.lt_max = round(m_pct / 100.0, 2)
            self._config.lt_dz = round(d_pct / 100.0, 2)
            self._config.lt_curve = round(c_val, 2)
        else:
            self._config.rt_max = round(m_pct / 100.0, 2)
            self._config.rt_dz = round(d_pct / 100.0, 2)
            self._config.rt_curve = round(c_val, 2)
        self._emit_config()

    def _on_hair_changed(self, checked: bool) -> None:
        if self._syncing_ui:
            return
        self._config.hair_trigger = bool(checked)
        for k in ("LT", "RT"):
            chk = self._trig_ui[k]["hair_chk"]
            chk.blockSignals(True); chk.setChecked(checked); chk.blockSignals(False)
        self._emit_config()

    def _on_curve_clicked(self, curve_val: float) -> None:
        if self._syncing_ui:
            return
        self._config.response_curve = curve_val
        for v, b in self._g_curve_btns.items():
            b.blockSignals(True); b.setChecked(abs(v - curve_val) < 0.02); b.blockSignals(False)
        self._emit_config()

    def _on_low_lat_toggled(self, checked: bool) -> None:
        if self._syncing_ui:
            return
        self._config.low_latency = bool(checked)
        self._emit_config()

    def _on_nintendo_toggled(self, checked: bool) -> None:
        if self._syncing_ui:
            return
        self._config.swap_nintendo = bool(checked)
        self._emit_config()

    def _on_deb_changed(self, val: int) -> None:
        self._g_deb_lbl.setText(f"{val} ms")
        if self._syncing_ui:
            return
        self._config.debounce_ms = int(val)
        self._emit_config()

    def _on_rum_changed(self, val: int) -> None:
        self._g_rum_lbl.setText(f"{val}%")
        if self._syncing_ui:
            return
        self._config.rumble_gain = int(val)
        self._emit_config()

    # ── External State Sync from MainWindow ──
    def set_config(self, cfg: AntiDriftConfig) -> None:
        self._config = cfg.copy()
        self._sync_ui_from_config()

    def _sync_ui_from_config(self) -> None:
        self._syncing_ui = True
        cfg = self._config
        try:
            for side, dz, oc, cx, cy in (
                ("L", cfg.dz_l, cfg.outer_comp_l, cfg.center_lx, cfg.center_ly),
                ("R", cfg.dz_r, cfg.outer_comp_r, cfg.center_rx, cfg.center_ry),
            ):
                ui = self._stick_ui[side]
                ui["dz_s"].setValue(round(dz * 100))
                ui["dz_lbl"].setText(f"{round(dz * 100)}%")
                ui["out_s"].setValue(round(oc * 100))
                ui["out_lbl"].setText(f"{round(oc * 100)}%")
                ui["cx"].setValue(int(cx))
                ui["cy"].setValue(int(cy))
                ui["plot"].set_params(cx, cy, dz, cfg.dz_mode, oc)
                for m, b in ui["sh_btns"].items():
                    b.setChecked(m == cfg.dz_mode)

            self._g_prec_chk.setChecked(cfg.precision_aim)
            self._g_prec_slider.setValue(round(cfg.precision_aim_scale * 100))
            self._g_prec_lbl.setText(f"{round(cfg.precision_aim_scale * 100)}%")

            for k, mx, dz, cu in (
                ("LT", cfg.lt_max, cfg.lt_dz, cfg.lt_curve),
                ("RT", cfg.rt_max, cfg.rt_dz, cfg.rt_curve),
            ):
                ui = self._trig_ui[k]
                ui["badge"].setText(f"Tope: {round(mx * 100)}%")
                ui["max_s"].setValue(round(mx * 100))
                ui["max_lbl"].setText(f"{round(mx * 100)}%")
                ui["dz_s"].setValue(round(dz * 100))
                ui["dz_lbl"].setText(f"{round(dz * 100)}%")
                ui["c_s"].setValue(round(cu * 100))
                ui["c_lbl"].setText(f"{cu:.2f}")
                ui["hair_chk"].setChecked(cfg.hair_trigger)
                ui["gauge"].set_params(dz, mx, cu, cfg.hair_trigger)

            for v, b in self._g_curve_btns.items():
                b.setChecked(abs(v - cfg.response_curve) < 0.02)
            self._g_low_lat.setChecked(cfg.low_latency)
            self._g_nintendo.setChecked(cfg.swap_nintendo)
            self._g_deb_s.setValue(int(cfg.debounce_ms))
            self._g_deb_lbl.setText(f"{cfg.debounce_ms} ms")
            self._g_rum_s.setValue(int(cfg.rumble_gain))
            self._g_rum_lbl.setText(f"{cfg.rumble_gain}%")
        finally:
            self._syncing_ui = False
        self._refresh_hud_summaries()

    def _refresh_hud_summaries(self) -> None:
        cfg = self._config
        shape_name = {"axial": "CRUZ RL", "radial": "CÍRCULO", "hybrid": "MIXTA"}.get(cfg.dz_mode, "RADIAL")
        lat_tag = "FUZZ=0" if cfg.low_latency else "ESTÁNDAR"

        self._pin_cards["stick_l"].set_subtitle(f"DZ {round(cfg.dz_l*100)}% · {shape_name}")
        aim_sub = f"AIM {round(cfg.precision_aim_scale*100)}%" if cfg.precision_aim else shape_name
        self._pin_cards["stick_r"].set_subtitle(f"DZ {round(cfg.dz_r*100)}% · {aim_sub}")
        self._pin_cards["trigger_l"].set_subtitle(f"TOPE {round(cfg.lt_max*100)}% · DZ {round(cfg.lt_dz*100)}%")
        self._pin_cards["trigger_r"].set_subtitle(f"TOPE {round(cfg.rt_max*100)}% · C {cfg.rt_curve:.2f}")
        self._pin_cards["core_lat"].set_subtitle(f"C {cfg.response_curve:.2f} · {lat_tag}")
        front_hex = self.view3d._palette.get("shell_front", "#F7F8FA")
        self._pin_cards["colors"].set_subtitle(f"TEMA {front_hex}")

    def set_profile_title(self, name: str) -> None:
        self._prof_pill.setText(f"Perfil: {name}")

    def set_dirty_state(self, dirty: bool, saving_text: str = "Todo guardado") -> None:
        self._dirty = dirty
        self._dirty_lbl.setText("Cambios sin aplicar" if dirty else saving_text)
        self._apply_dirty_style()
        self._btn_revert.setEnabled(dirty)
        self._btn_apply.setEnabled(True)

    def set_simulator_checked(self, checked: bool) -> None:
        self._sim_btn.blockSignals(True)
        self._sim_btn.setChecked(checked)
        self._sim_btn.blockSignals(False)

    def set_family_override(self, family: str | None) -> None:
        self._family_override = family
        self._refresh_family_labels()

    def _refresh_family_labels(self) -> None:
        fam = self.view3d.active_family()
        big = {"xbox": "XBOX SERIES", "playstation": "DUALSENSE PS5", "joycon": "JOY-CON PAIR"}.get(
            fam, "CONTROLADOR 3D"
        )
        self._fam_big_lbl.setText(big)
        short = {"xbox": "Xbox", "playstation": "PS", "joycon": "Joy-Con"}.get(fam, "Xbox")
        prefix = "Auto: " if self._family_override is None else ""
        self._family_btn.setText(f"{prefix}{short} ▾")

    def set_controller_state(self, state: ControllerState, readout_text: str = "") -> None:
        self._state = state
        self._refresh_family_labels()
        hz_txt = f"{round(state.poll_hz)} Hz" if state.poll_hz > 0 else "0 Hz"
        self._hz_badge.setText(hz_txt)
        connected = state.mode != "disconnected"
        if not connected:
            self._hw_badge.setText("Sin mando físico")
        else:
            name = (state.physical_name or state.virtual_name or "Mando").strip()
            if len(name) > 26:
                name = name[:25] + "…"
            self._hw_badge.setText(f"● {name}")
        if connected != self._hw_connected:
            self._hw_connected = connected
            self._apply_hw_badge_style()

        cfg = self._config
        if state.mode in ("virtual", "simulated"):
            out_lx, out_ly = state.out_lx, state.out_ly
            out_rx, out_ry = state.out_rx, state.out_ry
        else:
            out_lx, out_ly = compute_corrected_stick(
                state.raw_lx, state.raw_ly, cfg.center_lx, cfg.center_ly, cfg.dz_l, cfg.response_curve, cfg.dz_mode, cfg.outer_comp_l
            )
            out_rx, out_ry = compute_corrected_stick(
                state.raw_rx, state.raw_ry, cfg.center_rx, cfg.center_ry, cfg.dz_r, cfg.response_curve, cfg.dz_mode, cfg.outer_comp_r
            )
        lx, ly = out_lx / float(AXIS_MAX), out_ly / float(AXIS_MAX)
        rx, ry = out_rx / float(AXIS_MAX), out_ry / float(AXIS_MAX)

        for side, rx_raw, ry_raw, ox, oy in (
            ("L", state.raw_lx, state.raw_ly, out_lx, out_ly),
            ("R", state.raw_rx, state.raw_ry, out_rx, out_ry),
        ):
            ui = self._stick_ui.get(side)
            if not ui:
                continue
            ui["plot"].set_live_values(rx_raw, ry_raw, ox, oy, connected)
            badge = ui["status_badge"]
            if not connected:
                badge.setText("Sin señal")
                new_st = "off"
            elif abs(ox) < 250 and abs(oy) < 250:
                badge.setText("✓ Estable en centro")
                new_st = "ok"
            else:
                badge.setText("↗ En movimiento")
                new_st = "warn"
            if new_st != self._stick_badge_state.get(side):
                self._stick_badge_state[side] = new_st
                self._apply_stick_badge_style(side)

        lt_raw = state.raw_lt if state.mode != "simulated" and state.physical_path else state.lt
        rt_raw = state.raw_rt if state.mode != "simulated" and state.physical_path else state.rt
        lt_out = (
            state.lt
            if state.mode in ("virtual", "simulated")
            else compute_trigger_output(lt_raw, cfg.lt_dz, cfg.lt_max, cfg.lt_curve, cfg.hair_trigger)
        )
        rt_out = (
            state.rt
            if state.mode in ("virtual", "simulated")
            else compute_trigger_output(rt_raw, cfg.rt_dz, cfg.rt_max, cfg.rt_curve, cfg.hair_trigger)
        )
        for tkey, r_v, o_v in (("LT", lt_raw, lt_out), ("RT", rt_raw, rt_out)):
            t_ui = self._trig_ui.get(tkey)
            if t_ui and "gauge" in t_ui:
                t_ui["gauge"].set_live_values(r_v, o_v, connected)

        if self._edge_test_active and connected:
            nlx = normalize_axis(state.raw_lx, cfg.center_lx) if state.mode != "simulated" else lx
            nly = normalize_axis(state.raw_ly, cfg.center_ly) if state.mode != "simulated" else ly
            nrx = normalize_axis(state.raw_rx, cfg.center_rx) if state.mode != "simulated" else rx
            nry = normalize_axis(state.raw_ry, cfg.center_ry) if state.mode != "simulated" else ry
            record_circularity_sample(self._edge_sectors_l, nlx, nly)
            record_circularity_sample(self._edge_sectors_r, nrx, nry)
            self._refresh_edge_test_labels()
            self.view3d.set_edge_test(True, self._edge_sectors_l, self._edge_sectors_r)

        lm = min(100, round((lx * lx + ly * ly) ** 0.5 * 100))
        rm = min(100, round((rx * rx + ry * ry) ** 0.5 * 100))
        ltp = round(max(0, min(TRIGGER_MAX, state.raw_lt if state.mode != "simulated" else state.lt)) * 100 / TRIGGER_MAX)
        rtp = round(max(0, min(TRIGGER_MAX, state.raw_rt if state.mode != "simulated" else state.rt)) * 100 / TRIGGER_MAX)
        self._spec_telem.setText(f"L {lm:3d}% · R {rm:3d}% · LT {ltp:3d}% · RT {rtp:3d}%")
        if readout_text:
            self._btn_readout.setText(readout_text)

    # ── Dynamic HUD Overlay Positioning ──
    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._relayout_hud()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._relayout_hud()

    def _relayout_hud(self) -> None:
        w = max(640, self.width())
        h = max(460, self.height())
        pad = 14

        self._top_bar.setGeometry(pad, 10, w - 2 * pad, 46)
        self._top_bar.raise_()

        cam_h = 34
        self._cam_bar.setGeometry(pad, 62, w - 2 * pad, cam_h)
        self._cam_bar.raise_()

        dock_h = 44
        self._bottom_dock.setGeometry(pad, h - dock_h - 10, w - 2 * pad, dock_h)
        self._bottom_dock.raise_()

        ins_w = min(352, max(292, int(w * 0.29)))
        ins_h = min(560, h - 166)
        self._inspector_card.setGeometry(w - ins_w - pad, 102, ins_w, ins_h)
        if self._inspector_card.isVisible():
            self._inspector_card.raise_()

        pin_w = 164.0
        half_pin = pin_w * 0.5
        min_center_x = pad + half_pin + 6
        max_center_x = (w - ins_w - pad - 12 - half_pin) if self._inspector_card.isVisible() else (w - pad - half_pin - 6)
        if max_center_x < min_center_x + 40:
            min_center_x = half_pin + 8
            max_center_x = w - half_pin - 8
        min_center_y = 128.0
        max_center_y = float(h - dock_h - 44)
        self.view3d.set_hud_safe_bounds(
            min_center_x / float(w),
            max_center_x / float(w),
            min_center_y / float(h),
            max_center_y / float(h),
            pin_w,
        )
        self._apply_pin_positions(w, h, ins_w, pad, dock_h)

    def _on_dynamic_pin_targets(self, targets: dict) -> None:
        self._dynamic_pin_targets = dict(targets)
        w = max(640, self.width())
        h = max(460, self.height())
        pad = 14
        dock_h = 44
        ins_w = min(352, max(292, int(w * 0.29)))
        self._apply_pin_positions(w, h, ins_w, pad, dock_h)

    def _apply_pin_positions(
        self, w: int, h: int, ins_w: int, pad: int, dock_h: int
    ) -> None:
        for sid, (rx, ry) in _SLOT_ANCHORS.items():
            pin = self._pin_cards.get(sid)
            if not pin:
                continue
            pin.setVisible(not self._intro_veil_active)
            dyn = self._dynamic_pin_targets.get(sid)
            if isinstance(dyn, dict) and "x" in dyn and "y" in dyn:
                cx = int(round(float(dyn["x"]))) - pin.width() // 2
                cy = int(round(float(dyn["y"]))) - pin.height() // 2
            else:
                cx = int(round(rx * w)) - pin.width() // 2
                cy = int(round(ry * h)) - pin.height() // 2
            cx = max(pad + 6, min(w - pin.width() - pad - 6, cx))
            if self._inspector_card.isVisible() and cx + pin.width() > w - ins_w - pad - 12:
                cx = max(pad + 6, w - ins_w - pad - pin.width() - 14)
            cy = max(100, min(h - dock_h - pin.height() - 16, cy))
            pin.move(cx, cy)
            pin.raise_()

    def begin_intro_veil(self, duration_ms: int = 1150) -> None:
        """Hide floating callout pins momentarily so the b7software logo sweep is unobstructed."""
        self._intro_veil_active = True
        for pin in self._pin_cards.values():
            pin.setVisible(False)
        self._intro_veil_timer.start(max(300, duration_ms))

    def _end_intro_veil(self) -> None:
        self._intro_veil_active = False
        self._relayout_hud()
