"""Full-stage 2D Mouse Gunsmith studio HUD with strict compatibility detection."""

from __future__ import annotations

import os
from PySide6.QtCore import QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QRadioButton,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import theme
from ..widgets.fit_scroll import B7MarkWidget, FitWidthScrollArea
from .animations import (
    animate_fade_in,
    animate_panel_visibility,
    animate_popover_open,
    animate_widget_geometry,
    stop_panel_animation,
)
from .mouse_2d_widget import MOUSE_2D_PRESETS, Mouse2DWidget
from .registry import (
    CompatibleMouseMatch,
    MouseCompatibilityScan,
    MouseModelSpec,
    list_supported_mouse_models,
)
from .x8se import (
    MOUSE_BUTTON_ACTIONS,
    MOUSE_BUTTON_SLOTS,
    POLLING_RATES_HZ,
    X8SE_LIGHT_MODES,
    X8SEMouseConfig,
    button_triplet_to_action,
    clamp_dpi,
    dpi_to_slider,
    slider_to_dpi,
)

_MOUSE_SLOT_ANCHORS: dict[str, tuple[float, float]] = {
    "power_led": (0.14, 0.22),
    "polling": (0.14, 0.49),
    "sensor": (0.14, 0.76),
    "dpi": (0.86, 0.22),
    "buttons": (0.86, 0.49),
    "colors": (0.86, 0.76),
}

_MOUSE_SLOT_ORDER: tuple[tuple[str, str, str], ...] = (
    ("dpi", "DPI", "ETAPAS DPI"),
    ("buttons", "BTN", "BOTONES"),
    ("polling", "HZ", "SONDEO / DEB"),
    ("sensor", "SNS", "SENSOR"),
    ("power_led", "PWR", "BATERÍA / LED"),
    ("colors", "◈", "ASPECTO 2D"),
)


class _MousePinCard(QPushButton):
    """Floating 3D-linked callout card around the mouse model."""

    def __init__(self, slot_id: str, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.slot_id = slot_id
        self._title = title
        self._subtitle = ""
        self._selected = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(168, 52)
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


class MouseGunsmithStageWidget(QWidget):
    """Full-bleed 2D Gunsmith studio and compatibility selector for supported gaming mice."""

    switch_to_2d_requested = Signal()
    model_selected = Signal(str)
    rescan_requested = Signal()
    read_requested = Signal()
    apply_requested = Signal()
    battery_requested = Signal()
    reset_defaults_requested = Signal()
    install_udev_requested = Signal()
    telemetry_requested = Signal()
    profile_selected = Signal(str)
    profile_save_requested = Signal()
    profile_new_requested = Signal()
    profile_delete_requested = Signal()

    active_stage_changed = Signal(int)
    dpi_enable_changed = Signal(int, bool)
    dpi_value_changed = Signal(int, int)
    dpi_color_picked = Signal(int, tuple)
    polling_rate_selected = Signal(int)
    debounce_step_changed = Signal(int)
    sensor_flags_changed = Signal(bool, bool)
    sleep_minutes_changed = Signal(int)
    light_changed = Signal(int, int)
    light_color_picked = Signal(tuple)
    button_action_selected = Signal(int, str)
    palette_3d_changed = Signal(dict)

    def __init__(self, view2d: Mouse2DWidget, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.view2d = view2d
        self.view3d = view2d
        self._cfg = X8SEMouseConfig()
        self._active_spec: MouseModelSpec = list_supported_mouse_models()[0]
        self._scan = MouseCompatibilityScan(compatible=[], unsupported_mice=[])
        self._matched_device: CompatibleMouseMatch | None = None
        self._mouse_online = False
        self._busy = False
        self._battery_pct: int | None = None
        self._dirty = False
        self._selected_slot = ""
        self._syncing_ui = False
        self._compat_dismissed = False
        self._compat_force_open = False
        self._cm_filter_mode = "all"
        self._inspector_open = False
        self._compat_shown_state = False
        self._hud_entered = False
        self._intro_veil_active = False
        self._intro_veil_timer = QTimer(self)
        self._intro_veil_timer.setSingleShot(True)
        self._intro_veil_timer.timeout.connect(self._end_intro_veil)

        self._pin_cards: dict[str, _MousePinCard] = {}
        self._dynamic_pin_targets: dict[str, dict] = {}
        self._dock_btns: dict[str, QPushButton] = {}
        self._slot_page_idx: dict[str, int] = {}
        self._pill_buttons: list[QPushButton] = []
        self._accent_buttons: list[QPushButton] = []

        self.setMinimumSize(640, 460)
        self._build_ui()
        self._apply_theme(theme.current())
        theme.on_change(self._apply_theme)
        self.view2d.slot_targets_changed.connect(self._on_dynamic_pin_targets)
        self.view2d.slot_clicked.connect(self.select_slot)
        self.view2d.palette_changed.connect(self.palette_3d_changed.emit)

    def _reg_pill(self, btn: QPushButton) -> QPushButton:
        self._pill_buttons.append(btn)
        return btn

    def _reg_accent(self, btn: QPushButton) -> QPushButton:
        self._accent_buttons.append(btn)
        return btn

    def _build_ui(self) -> None:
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
        self._title_lbl = QLabel("MOUSE 2D")
        tb.addWidget(self._title_lbl)

        self._hw_badge = QLabel("Escaneando...")
        self._hw_badge.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        tb.addWidget(self._hw_badge)

        self._spec_pill = QLabel("1000 Hz · 1600 DPI")
        self._spec_pill.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        tb.addWidget(self._spec_pill)
        tb.addStretch(1)

        self._model_btn = self._reg_pill(QPushButton("Modelo: X8 SE ▾"))
        self._model_popover = self._build_model_popover()
        self._model_btn.clicked.connect(self._toggle_model_popover)
        self._rebuild_model_menu()
        tb.addWidget(self._model_btn)

        self._btn_rescan_top = self._reg_pill(QPushButton("Detectar USB"))
        self._btn_rescan_top.setToolTip("Reescanear dispositivos HID conectados")
        self._btn_rescan_top.clicked.connect(self.rescan_requested.emit)
        tb.addWidget(self._btn_rescan_top)

        self._btn_read = self._reg_pill(QPushButton("Leer del mouse"))
        self._btn_read.clicked.connect(self.read_requested.emit)
        tb.addWidget(self._btn_read)

        self._btn_apply = self._reg_accent(QPushButton("Aplicar al mouse"))
        self._btn_apply.clicked.connect(self.apply_requested.emit)
        tb.addWidget(self._btn_apply)

        # ── 2. Profiles, Tools & Status Strip ──
        self._cam_bar = QFrame(self)
        self._cam_bar.setObjectName("GunsmithCamBar")
        cb = QHBoxLayout(self._cam_bar)
        cb.setContentsMargins(10, 4, 10, 4)
        cb.setSpacing(6)

        self._model_big_lbl = QLabel("ATTACK SHARK X8 SE")
        cb.addWidget(self._model_big_lbl)

        self._prof_lbl = QLabel("Perfil:")
        cb.addWidget(self._prof_lbl)
        self._profile_combo = QComboBox()
        self._profile_combo.setMinimumWidth(160)
        self._profile_combo.setMaximumWidth(210)
        self._profile_combo.currentIndexChanged.connect(
            lambda _i: (not self._syncing_ui) and self.profile_selected.emit(str(self._profile_combo.currentData() or ""))
        )
        cb.addWidget(self._profile_combo)

        self._btn_prof_save = self._reg_pill(QPushButton("Guardar"))
        self._btn_prof_save.setToolTip("Guardar los ajustes actuales en el perfil seleccionado")
        self._btn_prof_save.clicked.connect(self.profile_save_requested.emit)
        cb.addWidget(self._btn_prof_save)

        self._btn_prof_new = self._reg_pill(QPushButton("+"))
        self._btn_prof_new.setFixedWidth(28)
        self._btn_prof_new.setToolTip("Crear nuevo perfil de mouse")
        self._btn_prof_new.clicked.connect(self.profile_new_requested.emit)
        cb.addWidget(self._btn_prof_new)

        self._btn_prof_del = self._reg_pill(QPushButton("Eliminar"))
        self._btn_prof_del.setToolTip("Eliminar perfil personalizado actual")
        self._btn_prof_del.clicked.connect(self.profile_delete_requested.emit)
        cb.addWidget(self._btn_prof_del)

        btn_col = self._reg_pill(QPushButton("Colores..."))
        btn_col.clicked.connect(self.view2d.open_color_customizer)
        cb.addWidget(btn_col)

        self._btn_bat = self._reg_pill(QPushButton("Batería"))
        self._btn_bat.clicked.connect(self.battery_requested.emit)
        cb.addWidget(self._btn_bat)

        self._btn_udev = self._reg_pill(QPushButton("Dar permisos udev"))
        self._btn_udev.setVisible(False)
        self._btn_udev.clicked.connect(self.install_udev_requested.emit)
        cb.addWidget(self._btn_udev)

        cb.addStretch(1)
        self._detail_lbl = QLabel("Verificando compatibilidad de hardware...")
        cb.addWidget(self._detail_lbl)

        # ── 3. Floating 3D-Linked Pin Cards ──
        for sid, _tag, title in _MOUSE_SLOT_ORDER:
            pin = _MousePinCard(sid, title, self)
            pin.clicked.connect(lambda _=False, s=sid: self.select_slot(s))
            self._pin_cards[sid] = pin

        # ── 4. Right Tactical Inspector Card ──
        self._inspector_card = QFrame(self)
        self._inspector_card.setObjectName("InspectorCard")
        self._inspector_card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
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
        ins_scroll.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; border: none; }")
        ins_scroll.setWidget(self._ins_stack)
        ins_lay.addWidget(ins_scroll, 1)

        # ── 5. Compatibility Model Selection Overlay (shown automatically when NO compatible mouse is detected) ──
        self._compat_card = QFrame(self)
        self._compat_card.setObjectName("CompatOverlayCard")
        self._compat_card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._compat_card.setVisible(False)
        cm_lay = QVBoxLayout(self._compat_card)
        cm_lay.setContentsMargins(20, 16, 20, 16)
        cm_lay.setSpacing(10)

        cm_hdr = QHBoxLayout()
        self._cm_title = QLabel("SELECCIONAR MODELO COMPATIBLE")
        self._cm_title.setWordWrap(True)
        cm_hdr.addWidget(self._cm_title, 1)
        self._btn_cm_rescan = self._reg_pill(QPushButton("Reescanear USB"))
        self._btn_cm_rescan.clicked.connect(self.rescan_requested.emit)
        cm_hdr.addWidget(self._btn_cm_rescan)
        self._btn_cm_telemetry = self._reg_pill(QPushButton("Enviar datos anónimos"))
        self._btn_cm_telemetry.setToolTip(
            "Opcional (desactivado por defecto): previsualizar o enviar huella HID anónima a GitHub."
        )
        self._btn_cm_telemetry.clicked.connect(self.telemetry_requested.emit)
        cm_hdr.addWidget(self._btn_cm_telemetry)
        self._btn_cm_close = self._reg_pill(QPushButton("Vista previa 2D ✕"))
        self._btn_cm_close.clicked.connect(self._dismiss_compat_selector)
        cm_hdr.addWidget(self._btn_cm_close)
        cm_lay.addLayout(cm_hdr)

        self._cm_safety_lbl = QLabel(
            "Bloqueo de seguridad activo: si no se detecta tu mouse o eliges un modelo incorrecto manualmente, "
            "Anti-Drift entra en Vista Previa / Solo Lectura y JAMÁS escribirá comandos a un dispositivo con "
            "distinto VID:PID, descriptor HID o driver no verificado."
        )
        self._cm_safety_lbl.setWordWrap(True)
        cm_lay.addWidget(self._cm_safety_lbl)

        self._cm_unsupported_lbl = QLabel("")
        self._cm_unsupported_lbl.setWordWrap(True)
        self._cm_unsupported_lbl.setVisible(False)
        cm_lay.addWidget(self._cm_unsupported_lbl)

        filter_row = QHBoxLayout()
        filter_row.setSpacing(6)
        self._cm_search = QLineEdit()
        self._cm_search.setPlaceholderText("Buscar modelo, marca, sensor o VID:PID (ej. X8 SE, R1, F1, A9, 373B)...")
        self._cm_search.setClearButtonEnabled(True)
        self._cm_search.textChanged.connect(lambda _t: self._rebuild_compat_list())
        filter_row.addWidget(self._cm_search, 1)

        self._cm_filter_btns: dict[str, QPushButton] = {}
        for fkey, flbl in (
            ("all", "Todos"),
            ("connected", "Detectados"),
            ("x8se", "Attack Shark"),
            ("compx", "ATK COMPX"),
            ("bitmouse", "ATK BITMOUSE"),
            ("pending", "Pendientes"),
        ):
            fb = self._reg_pill(QPushButton(flbl))
            fb.setCheckable(True)
            fb.setChecked(fkey == "all")
            fb.clicked.connect(lambda _c=False, mode=fkey: self._set_compat_filter(mode))
            self._cm_filter_btns[fkey] = fb
            filter_row.addWidget(fb)
        cm_lay.addLayout(filter_row)

        cm_scroll = FitWidthScrollArea()
        cm_scroll.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; border: none; }")
        self._cm_body = QWidget()
        self._cm_list_lay = QVBoxLayout(self._cm_body)
        self._cm_list_lay.setContentsMargins(0, 2, 0, 2)
        self._cm_list_lay.setSpacing(8)
        cm_scroll.setWidget(self._cm_body)
        cm_lay.addWidget(cm_scroll, 1)
        self._rebuild_compat_list()

        # ── 6. Bottom Loadout Dock ──
        self._bottom_dock = QFrame(self)
        self._bottom_dock.setObjectName("GunsmithHudBar")
        bd = QHBoxLayout(self._bottom_dock)
        bd.setContentsMargins(10, 6, 10, 6)
        bd.setSpacing(6)

        for sid, tag, title in _MOUSE_SLOT_ORDER:
            b = self._reg_pill(QPushButton(f"[{tag}] {title}"))
            b.setCheckable(True)
            b.clicked.connect(lambda _=False, s=sid: self.select_slot(s))
            self._dock_btns[sid] = b
            bd.addWidget(b)

        bd.addStretch(1)
        self._btn_telemetry = self._reg_pill(QPushButton("Telemetría: OFF"))
        self._btn_telemetry.setToolTip(
            "Diagnóstico anónimo opt-in hacia GitHub (desactivado por defecto). Clic para ver vista previa o activar."
        )
        self._btn_telemetry.clicked.connect(self.telemetry_requested.emit)
        bd.addWidget(self._btn_telemetry)

        self._dirty_lbl = QLabel("Guardado")
        bd.addWidget(self._dirty_lbl)

        self._btn_reset = self._reg_pill(QPushButton("Valores de fábrica"))
        self._btn_reset.clicked.connect(self.reset_defaults_requested.emit)
        bd.addWidget(self._btn_reset)

        self._sync_ui_from_config()

    def _set_compat_filter(self, mode: str) -> None:
        self._cm_filter_mode = mode if mode in self._cm_filter_btns else "all"
        for k, b in self._cm_filter_btns.items():
            b.blockSignals(True)
            b.setChecked(k == self._cm_filter_mode)
            b.blockSignals(False)
        self._rebuild_compat_list()

    def _build_model_popover(self) -> QFrame:
        pop = QFrame(self, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        pop.setObjectName("CompactModelPopover")
        pop.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        pop.setFixedSize(440, 460)

        lay = QVBoxLayout(pop)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(8)

        hdr = QHBoxLayout()
        hdr.setSpacing(6)
        self._mp_title = QLabel("SELECCIONAR MODELO DE MOUSE")
        hdr.addWidget(self._mp_title, 1)
        self._mp_count = QLabel("")
        hdr.addWidget(self._mp_count)
        lay.addLayout(hdr)

        self._mp_search = QLineEdit()
        self._mp_search.setPlaceholderText("Buscar (ej. X8 SE, F1, R1, A9, MAD R, 3950, 373B)...")
        self._mp_search.setClearButtonEnabled(True)
        self._mp_search.textChanged.connect(lambda _t: self._rebuild_model_menu())
        lay.addWidget(self._mp_search)

        frow = QHBoxLayout()
        frow.setSpacing(4)
        self._mp_filter_mode = "all"
        self._mp_filter_btns: dict[str, QPushButton] = {}
        for fkey, flbl in (
            ("all", "Todos"),
            ("connected", "Detectados"),
            ("x8se", "Attack Shark"),
            ("compx", "COMPX"),
            ("bitmouse", "BITMOUSE"),
        ):
            fb = QPushButton(flbl)
            fb.setCheckable(True)
            fb.setChecked(fkey == "all")
            fb.clicked.connect(lambda _c=False, mode=fkey: self._set_model_popover_filter(mode))
            self._mp_filter_btns[fkey] = fb
            frow.addWidget(fb)
        lay.addLayout(frow)

        self._mp_list = QListWidget()
        self._mp_list.setUniformItemSizes(True)
        self._mp_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._mp_list.itemClicked.connect(self._on_popover_item_clicked)
        self._mp_list.itemActivated.connect(self._on_popover_item_clicked)
        lay.addWidget(self._mp_list, 1)
        return pop

    def _set_model_popover_filter(self, mode: str) -> None:
        self._mp_filter_mode = mode if mode in self._mp_filter_btns else "all"
        for k, b in self._mp_filter_btns.items():
            b.blockSignals(True)
            b.setChecked(k == self._mp_filter_mode)
            b.blockSignals(False)
        self._rebuild_model_menu()

    def _toggle_model_popover(self) -> None:
        if self._model_popover.isVisible():
            self._model_popover.hide()
            return
        self._rebuild_model_menu()
        below_right = self._model_btn.mapToGlobal(QPoint(self._model_btn.width() - self._model_popover.width(), self._model_btn.height() + 4))
        below_left = self._model_btn.mapToGlobal(QPoint(0, self._model_btn.height() + 4))
        win_geo = self.window().geometry() if self.window() else None
        pos = below_right if (win_geo is None or below_right.x() >= win_geo.x() + 8) else below_left
        animate_popover_open(self._model_popover, pos)
        self._mp_search.setFocus()
        self._mp_search.selectAll()

    def _on_popover_item_clicked(self, item: QListWidgetItem) -> None:
        mid = item.data(Qt.ItemDataRole.UserRole)
        if mid:
            self._model_popover.hide()
            self._select_model(str(mid))

    def _filter_and_sort_models(self, query: str, mode: str) -> list[MouseModelSpec]:
        q = query.strip().lower()
        all_specs = list_supported_mouse_models()
        matched_map = {s.model_id: self._scan.primary_for_model(s.model_id) for s in all_specs}

        filtered: list[MouseModelSpec] = []
        for spec in all_specs:
            match = matched_map.get(spec.model_id)
            if mode == "connected" and match is None:
                continue
            elif mode == "x8se" and spec.driver_id != "x8se":
                continue
            elif mode == "compx" and spec.driver_id != "atk_compx":
                continue
            elif mode == "bitmouse" and spec.driver_id != "atk_bitmouse":
                continue
            elif mode == "pending" and spec.supports_native_control:
                continue
            elif mode == "native" and not spec.supports_native_control:
                continue
            elif mode == "atk" and not spec.driver_id.startswith("atk_"):
                continue

            if q:
                hay = " ".join(
                    [
                        spec.display_name,
                        spec.short_name,
                        spec.brand,
                        spec.driver_id,
                        " ".join(spec.sensors),
                        spec.tagline,
                        " ".join(spec.vid_pid_labels),
                    ]
                ).lower()
                if q not in hay:
                    continue
            filtered.append(spec)

        # Orden limpio: 1) conectado/detectado, 2) activo actual, 3) Attack Shark, 4) controlador nativo, 5) A-Z
        filtered.sort(
            key=lambda s: (
                matched_map.get(s.model_id) is None,
                s.model_id != self._active_spec.model_id,
                s.driver_id != "x8se",
                not s.supports_native_control,
                s.brand.lower(),
                s.display_name.lower(),
            )
        )
        return filtered

    def _rebuild_model_menu(self) -> None:
        if not hasattr(self, "_mp_list"):
            return
        self._mp_list.clear()
        query = self._mp_search.text() if hasattr(self, "_mp_search") else ""
        filtered = self._filter_and_sort_models(query, getattr(self, "_mp_filter_mode", "all"))
        total = len(list_supported_mouse_models())
        self._mp_count.setText(f"{len(filtered)} / {total}")

        for spec in filtered:
            match = self._scan.primary_for_model(spec.model_id)
            is_active = spec.model_id == self._active_spec.model_id
            sensor = "/".join(spec.sensors) if spec.sensors else "NearLink"
            proto = "X8 SE" if spec.driver_id == "x8se" else spec.driver_id.replace("atk_", "").upper()
            if match is not None and spec.supports_native_control:
                badge = f"● Conectado ({os.path.basename(match.hidraw_path)})"
            elif is_active:
                badge = "✓ Activo"
            elif spec.supports_native_control:
                badge = proto
            else:
                badge = f"{proto} · Solo lectura"
            line1 = f"{spec.display_name}   [{badge}]"
            line2 = f"{sensor} · {spec.max_dpi:,} DPI · {max(spec.polling_rates)} Hz".replace(",", " ")
            it = QListWidgetItem(f"{line1}\n{line2}")
            it.setData(Qt.ItemDataRole.UserRole, spec.model_id)
            it.setSizeHint(QSize(390, 40))
            self._mp_list.addItem(it)

    def _rebuild_compat_list(self) -> None:
        while self._cm_list_lay.count():
            item = self._cm_list_lay.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        pal = theme.current()
        query = self._cm_search.text() if hasattr(self, "_cm_search") else ""
        filtered = self._filter_and_sort_models(query, self._cm_filter_mode)

        max_render = 40
        shown = filtered[:max_render]
        for spec in shown:
            match = self._scan.primary_for_model(spec.model_id)
            is_active = spec.model_id == self._active_spec.model_id
            card = QFrame()
            border_c = pal["accent"] if is_active else (pal["ok"] if (match and spec.supports_native_control) else pal["border"])
            bg_c = theme.rgba(pal["accent_dim_bg"], 0.35) if is_active else theme.rgba(pal["inset_bg"], 0.85)
            card.setStyleSheet(
                f"QFrame {{ background-color: {bg_c}; border: 1px solid {border_c}; border-radius: 7px; }}"
                "QLabel { background: transparent; border: none; }"
            )
            hl = QHBoxLayout(card)
            hl.setContentsMargins(10, 6, 10, 6)
            hl.setSpacing(8)

            col = QVBoxLayout()
            col.setSpacing(2)
            if match is not None and spec.supports_native_control:
                state_txt = f"CONECTADO ({os.path.basename(match.hidraw_path)})"
            elif match is not None:
                state_txt = f"DETECTADO ({os.path.basename(match.hidraw_path)}) · Solo lectura"
            elif spec.supports_native_control:
                state_txt = "Driver nativo listo (vista previa 2D)"
            else:
                state_txt = "Driver pendiente (solo vista previa)"
            t = QLabel(f"{spec.display_name}  ·  {state_txt}")
            t.setWordWrap(True)
            t.setStyleSheet(f"color: {pal['text']}; font-weight: 700; font-size: 11.5px;")
            sensor = "/".join(spec.sensors) if spec.sensors else "NearLink"
            proto = "X8 SE" if spec.driver_id == "x8se" else spec.driver_id.replace("atk_", "").upper()
            d = QLabel(
                f"{sensor} · {spec.max_dpi:,} DPI · {max(spec.polling_rates)} Hz · {proto} · {', '.join(spec.vid_pid_labels)}".replace(",", " ")
            )
            d.setStyleSheet(f"color: {pal['muted']}; font-size: 10px;")
            d.setWordWrap(True)
            col.addWidget(t)
            col.addWidget(d)
            hl.addLayout(col, 1)

            btn_pick = QPushButton("Activo ✓" if is_active else "Elegir")
            btn_pick.setStyleSheet(
                f"QPushButton {{ background-color: {pal['accent'] if is_active else pal['btn_bg']}; "
                f"border: 1px solid {pal['accent'] if is_active else pal['border']}; border-radius: 6px; "
                f"padding: 4px 10px; color: {'#FFFFFF' if is_active else pal['text']}; font-size: 11px; font-weight: 700; }}"
            )
            btn_pick.clicked.connect(lambda _=False, mid=spec.model_id: self._pick_model_from_overlay(mid))
            hl.addWidget(btn_pick)
            card.setMinimumHeight(54)
            self._cm_list_lay.addWidget(card)

        if not shown:
            empty = QLabel("Ningún modelo coincide con tu búsqueda.")
            empty.setStyleSheet(f"color: {pal['muted']}; padding: 14px; font-size: 11.5px;")
            self._cm_list_lay.addWidget(empty)
        elif len(filtered) > max_render:
            more = QLabel(
                f"Mostrando {len(shown)} de {len(filtered)} modelos. Usa el buscador o los filtros para acotar."
            )
            more.setStyleSheet(f"color: {pal['muted']}; padding: 6px 4px; font-size: 11px;")
            self._cm_list_lay.addWidget(more)

        self._cm_list_lay.addStretch(1)
        if hasattr(self, "_cm_body"):
            self._cm_body.adjustSize()

    def _build_inspector_pages(self) -> None:
        # Page 0: DPI
        p_dpi = QWidget()
        dl = QVBoxLayout(p_dpi)
        dl.setContentsMargins(0, 2, 0, 2)
        dl.setSpacing(6)
        self._dpi_title_lbl = QLabel("Etapas DPI (50 – 25 000 DPI):")
        dl.addWidget(self._dpi_title_lbl)
        self._dpi_stage_group = QButtonGroup(self)
        self._dpi_radios: list[QRadioButton] = []
        self._dpi_enables: list[QCheckBox] = []
        self._dpi_spins: list[QSpinBox] = []
        self._dpi_color_btns: list[QPushButton] = []

        for idx in range(8):
            row_f = QFrame()
            rl = QHBoxLayout(row_f)
            rl.setContentsMargins(2, 2, 2, 2)
            rl.setSpacing(5)
            rb = QRadioButton(f"N{idx + 1}")
            self._dpi_stage_group.addButton(rb, idx + 1)
            rb.toggled.connect(lambda ch, s=idx + 1: (not self._syncing_ui) and ch and self.active_stage_changed.emit(s))
            self._dpi_radios.append(rb)
            rl.addWidget(rb)

            chk = QCheckBox()
            chk.setToolTip(f"Habilitar nivel {idx + 1}")
            chk.toggled.connect(lambda val, i=idx: (not self._syncing_ui) and self.dpi_enable_changed.emit(i, val))
            self._dpi_enables.append(chk)
            rl.addWidget(chk)

            sp = QSpinBox()
            sp.setRange(50, 25000)
            sp.setSingleStep(50)
            sp.setSuffix(" DPI")
            sp.valueChanged.connect(lambda dv, i=idx: (not self._syncing_ui) and self.dpi_value_changed.emit(i, dv))
            self._dpi_spins.append(sp)
            rl.addWidget(sp, 1)

            cbtn = QPushButton("")
            cbtn.setFixedSize(26, 22)
            cbtn.clicked.connect(lambda _c=False, i=idx: self._pick_dpi_color(i))
            self._dpi_color_btns.append(cbtn)
            rl.addWidget(cbtn)
            dl.addWidget(row_f)

        self._active_dpi_slider = QSlider(Qt.Orientation.Horizontal)
        self._active_dpi_slider.setRange(1, 350)
        self._active_dpi_slider.valueChanged.connect(self._on_active_dpi_slider)
        dl.addWidget(QLabel("Ajuste fino etapa activa:"))
        dl.addWidget(self._active_dpi_slider)
        dl.addStretch(1)
        self._slot_page_idx["dpi"] = self._ins_stack.addWidget(p_dpi)

        # Page 1: Buttons
        p_btn = QWidget()
        bl = QVBoxLayout(p_btn)
        bl.setContentsMargins(0, 2, 0, 2)
        bl.setSpacing(8)
        bl.addWidget(QLabel("Botones guardados en EEPROM del mouse (al menos 1 debe ser Clic izquierdo):"))
        self._btn_combos: dict[int, QComboBox] = {}
        for slot_idx, slot_label in MOUSE_BUTTON_SLOTS:
            bl.addWidget(QLabel(slot_label))
            combo = QComboBox()
            for act_key, _triplet, act_label in MOUSE_BUTTON_ACTIONS:
                combo.addItem(act_label, act_key)
            combo.addItem("Personalizado (Hardware)", "custom")
            combo.currentIndexChanged.connect(
                lambda _ci, s=slot_idx, cb=combo: (
                    (not self._syncing_ui) and self.button_action_selected.emit(s, str(cb.currentData() or ""))
                )
            )
            self._btn_combos[slot_idx] = combo
            bl.addWidget(combo)
        bl.addStretch(1)
        self._slot_page_idx["buttons"] = self._ins_stack.addWidget(p_btn)

        # Page 2: Polling & Debounce
        p_pol = QWidget()
        pl = QVBoxLayout(p_pol)
        pl.setContentsMargins(0, 2, 0, 2)
        pl.setSpacing(10)
        pl.addWidget(QLabel("Frecuencia de sondeo USB / 2.4 GHz:"))
        rate_grid = QGridLayout()
        rate_grid.setSpacing(5)
        self._rate_btns: dict[int, QPushButton] = {}
        all_rates = (125, 250, 500, 1000, 2000, 4000, 8000)
        for idx, hz in enumerate(all_rates):
            b = self._reg_pill(QPushButton(f"{hz} Hz"))
            b.setCheckable(True)
            b.clicked.connect(lambda _c=False, r=hz: (not self._syncing_ui) and self.polling_rate_selected.emit(r))
            b.setVisible(hz in POLLING_RATES_HZ)
            self._rate_btns[hz] = b
            rate_grid.addWidget(b, idx // 4, idx % 4)
        pl.addLayout(rate_grid)

        deb_row = QHBoxLayout()
        self._deb_title_lbl = QLabel("Debounce (4–50 ms):")
        deb_row.addWidget(self._deb_title_lbl)
        self._deb_lbl = QLabel("8 ms")
        deb_row.addStretch(1)
        deb_row.addWidget(self._deb_lbl)
        pl.addLayout(deb_row)

        self._deb_slider = QSlider(Qt.Orientation.Horizontal)
        self._deb_slider.setRange(2, 25)
        self._deb_slider.valueChanged.connect(
            lambda v: (not self._syncing_ui) and self.debounce_step_changed.emit(int(v))
        )
        pl.addWidget(self._deb_slider)
        pl.addStretch(1)
        self._slot_page_idx["polling"] = self._ins_stack.addWidget(p_pol)

        # Page 3: Sensor
        p_sns = QWidget()
        sl = QVBoxLayout(p_sns)
        sl.setContentsMargins(0, 2, 0, 2)
        sl.setSpacing(10)
        sns_lbl = QLabel("Sensor óptico y procesamiento:")
        sns_lbl.setWordWrap(True)
        sl.addWidget(sns_lbl)
        self._chk_angle = QCheckBox("Angle Snapping (Corrección lineal)")
        self._chk_angle.toggled.connect(self._on_sensor_toggled)
        sl.addWidget(self._chk_angle)
        self._chk_ripple = QCheckBox("Ripple Control (Suavizado DPI altos)")
        self._chk_ripple.toggled.connect(self._on_sensor_toggled)
        sl.addWidget(self._chk_ripple)
        sl.addStretch(1)
        self._slot_page_idx["sensor"] = self._ins_stack.addWidget(p_sns)

        # Page 4: Power & LED
        p_pwr = QWidget()
        pw = QVBoxLayout(p_pwr)
        pw.setContentsMargins(0, 2, 0, 2)
        pw.setSpacing(10)
        slp_h = QHBoxLayout()
        slp_h.addWidget(QLabel("Reposo automático:"))
        self._sleep_lbl = QLabel("10 min")
        slp_h.addStretch(1)
        slp_h.addWidget(self._sleep_lbl)
        pw.addLayout(slp_h)

        self._sleep_slider = QSlider(Qt.Orientation.Horizontal)
        self._sleep_slider.setRange(1, 60)
        self._sleep_slider.valueChanged.connect(
            lambda v: (not self._syncing_ui) and self.sleep_minutes_changed.emit(int(v))
        )
        pw.addWidget(self._sleep_slider)

        pw.addWidget(QLabel("Modo LED del mouse:"))
        self._light_combo = QComboBox()
        for mid, mname in X8SE_LIGHT_MODES:
            self._light_combo.addItem(mname, mid)
        self._light_combo.currentIndexChanged.connect(self._on_light_edited)
        pw.addWidget(self._light_combo)

        br_h = QHBoxLayout()
        br_h.addWidget(QLabel("Brillo LED:"))
        self._bright_lbl = QLabel("8/8")
        br_h.addStretch(1)
        br_h.addWidget(self._bright_lbl)
        pw.addLayout(br_h)

        self._bright_slider = QSlider(Qt.Orientation.Horizontal)
        self._bright_slider.setRange(1, 8)
        self._bright_slider.valueChanged.connect(self._on_light_edited)
        pw.addWidget(self._bright_slider)

        self._btn_led_col = self._reg_pill(QPushButton("Elegir color LED hardware..."))
        self._btn_led_col.clicked.connect(self._pick_light_color)
        pw.addWidget(self._btn_led_col)
        pw.addStretch(1)
        self._slot_page_idx["power_led"] = self._ins_stack.addWidget(p_pwr)

        # Page 5: 2D Aspect / Colors
        p_col = QWidget()
        cl = QVBoxLayout(p_col)
        cl.setContentsMargins(0, 2, 0, 2)
        cl.setSpacing(8)
        cl.addWidget(QLabel("Acabados de la silueta 2D:"))
        for pname in MOUSE_2D_PRESETS:
            b = self._reg_pill(QPushButton(pname))
            b.clicked.connect(lambda _c=False, n=pname: self.view2d.set_palette(MOUSE_2D_PRESETS[n], emit_signal=True))
            cl.addWidget(b)
        btn_cust = self._reg_accent(QPushButton("Personalizar cada pieza..."))
        btn_cust.clicked.connect(self.view2d.open_color_customizer)
        cl.addWidget(btn_cust)
        cl.addStretch(1)
        self._slot_page_idx["colors"] = self._ins_stack.addWidget(p_col)

    # ── Handlers ──

    def _on_active_dpi_slider(self, sv: int) -> None:
        if self._syncing_ui:
            return
        idx = max(0, min(7, self._cfg.active_dpi_stage - 1))
        self.dpi_value_changed.emit(idx, slider_to_dpi(sv))

    def _on_sensor_toggled(self) -> None:
        if self._syncing_ui:
            return
        self.sensor_flags_changed.emit(self._chk_angle.isChecked(), self._chk_ripple.isChecked())

    def _on_light_edited(self) -> None:
        if self._syncing_ui:
            return
        mode = int(self._light_combo.currentData() or 0)
        self.light_changed.emit(mode, int(self._bright_slider.value()))

    def _pick_dpi_color(self, idx: int) -> None:
        r, g, b = self._cfg.dpi_colors[idx]
        c = QColorDialog.getColor(QColor(r, g, b), self, f"Color LED etapa DPI {idx + 1}")
        if c.isValid():
            self.dpi_color_picked.emit(idx, (c.red(), c.green(), c.blue()))

    def _pick_light_color(self) -> None:
        r, g, b = self._cfg.light_color
        c = QColorDialog.getColor(QColor(r, g, b), self, "Color LED del ratón")
        if c.isValid():
            self.light_color_picked.emit((c.red(), c.green(), c.blue()))

    def _select_model(self, model_id: str) -> None:
        self.model_selected.emit(model_id)

    def _pick_model_from_overlay(self, model_id: str) -> None:
        self._compat_force_open = False
        self._compat_dismissed = True
        self.model_selected.emit(model_id)

    def open_compatibility_selector(self) -> None:
        self._compat_force_open = True
        self._compat_dismissed = False
        self._rebuild_compat_list()
        self._update_compat_overlay_visibility()
        if hasattr(self, "_cm_search"):
            self._cm_search.setFocus()

    def _dismiss_compat_selector(self) -> None:
        self._compat_force_open = False
        self._compat_dismissed = True
        self._update_compat_overlay_visibility()

    def select_slot(self, slot_id: str) -> None:
        target = "" if (slot_id == self._selected_slot and slot_id != "") else slot_id
        self._selected_slot = target
        for sid, pin in self._pin_cards.items():
            pin.set_selected(sid == target)
        for sid, b in self._dock_btns.items():
            b.blockSignals(True)
            b.setChecked(sid == target)
            b.blockSignals(False)
        w = max(640, self.width())
        h = max(460, self.height())
        if target and target in self._slot_page_idx:
            titles = dict((s, t) for s, _, t in _MOUSE_SLOT_ORDER)
            self._ins_title.setText(titles.get(target, target.upper()))
            self._ins_stack.setCurrentIndex(self._slot_page_idx[target])
            cur_page = self._ins_stack.currentWidget()
            if cur_page is not None:
                self._ins_stack.setFixedHeight(max(120, cur_page.sizeHint().height() + 12))
            ins_rect = self._compute_inspector_rect(w, h)
            was_open = self._inspector_open and self._inspector_card.isVisible()
            self._inspector_open = True
            live = self.isVisible()
            if not was_open:
                animate_panel_visibility(
                    self._inspector_card,
                    True,
                    target_rect=ins_rect,
                    slide_dx=28,
                    duration_ms=220 if live else 0,
                )
            else:
                if live:
                    animate_fade_in(self._ins_stack, duration_ms=160)
                    animate_widget_geometry(self._inspector_card, ins_rect, duration_ms=190)
                else:
                    self._inspector_card.setGeometry(ins_rect)
            self._inspector_card.raise_()
        else:
            self._inspector_open = False
            ins_rect = self._compute_inspector_rect(w, h)
            animate_panel_visibility(
                self._inspector_card,
                False,
                target_rect=ins_rect,
                slide_dx=24,
                duration_ms=180 if self.isVisible() else 0,
            )
        self.view3d.focus_slot(target)
        self._relayout_hud()

    def _on_camera_preset(self, preset: str) -> None:
        if self._selected_slot or self._inspector_open:
            self.select_slot("")
        self.view3d.set_camera_preset(preset)

    # ── Sync State from Parent ──

    def set_compatibility_state(
        self,
        *,
        spec: MouseModelSpec,
        scan: MouseCompatibilityScan,
        matched: CompatibleMouseMatch | None,
        mouse_online: bool,
        busy: bool,
        battery_pct: int | None,
        detail_text: str,
    ) -> None:
        self._active_spec = spec
        self._scan = scan
        self._matched_device = matched
        self._mouse_online = bool(mouse_online)
        self._busy = bool(busy)
        self._battery_pct = battery_pct

        self._model_btn.setText(f"Modelo: {spec.short_name} ▾")
        self._model_big_lbl.setText(spec.display_name.upper())
        self.view2d.set_model(spec.model_id, spec.display_name)
        if detail_text:
            self._detail_lbl.setText(detail_text)

        max_dpi_val = max(25000, int(spec.max_dpi or 25000))
        self._dpi_title_lbl.setText(f"Etapas DPI (50 – {max_dpi_val:,} DPI):".replace(",", " "))
        for sp in self._dpi_spins:
            sp.setRange(50, max_dpi_val)
        allowed_rates = tuple(spec.polling_rates or POLLING_RATES_HZ)
        for hz, btn in self._rate_btns.items():
            btn.setVisible(hz in allowed_rates)
        if spec.driver_id == "x8se":
            self._deb_slider.setRange(2, 25)
            self._deb_title_lbl.setText("Debounce (4–50 ms):")
        else:
            self._deb_slider.setRange(0, 25)
            self._deb_title_lbl.setText("Debounce (0–50 ms):")

        can_rw = bool(matched and matched.has_permission and matched.is_feature_interface and spec.supports_native_control)
        self._btn_read.setEnabled(can_rw and not busy)
        self._btn_apply.setEnabled(can_rw and not busy)
        self._btn_bat.setEnabled(can_rw and not busy)
        self._btn_udev.setVisible(bool(matched and not matched.has_permission))

        if matched is not None and not matched.has_permission:
            self._hw_badge.setText(f"Sin permiso · {spec.short_name}")
        elif matched is not None and not spec.supports_native_control:
            self._hw_badge.setText(f"Detectado (ATK solo lectura) · {spec.short_name}")
        elif matched is not None and mouse_online:
            self._hw_badge.setText(f"Conectado · {spec.short_name} · {os.path.basename(matched.hidraw_path)}")
        elif matched is not None:
            self._hw_badge.setText(f"Receptor listo · {spec.short_name}")
        elif scan.detected_dongles:
            d0 = scan.detected_dongles[0]
            self._hw_badge.setText(f"Receptor ATK · {d0.provider} ({d0.vid_pid})")
        elif scan.unsupported_mice:
            self._hw_badge.setText("Mouse no compatible (Bloqueado)")
        else:
            self._hw_badge.setText("Sin hardware · Vista previa 2D")

        notes: list[str] = []
        if scan.detected_dongles:
            d_names = ", ".join(f"{d.name} ({d.vid_pid} · {d.provider})" for d in scan.detected_dongles)
            notes.append(f"Receptor ATK detectado (verificación física CID/MID obligatoria antes de escribir): {d_names}")
        if scan.unsupported_mice:
            names = ", ".join(f"{u.name} ({u.vid_pid})" for u in scan.unsupported_mice)
            notes.append(f"Ratones detectados pero bloqueados por incompatibilidad: {names}")
        if notes:
            self._cm_unsupported_lbl.setText("\n".join(notes))
            self._cm_unsupported_lbl.setVisible(True)
        else:
            self._cm_unsupported_lbl.setVisible(False)

        if matched is not None:
            self._compat_force_open = False
        self._rebuild_model_menu()
        self._rebuild_compat_list()
        self._update_compat_overlay_visibility()
        self._apply_hw_badge_style(theme.current())
        self._sync_3d_state()
        self._refresh_hud_summaries()

    def set_telemetry_status(self, enabled: bool) -> None:
        """Update opt-in anonymous telemetry badge text (disabled by default)."""
        if hasattr(self, "_btn_telemetry"):
            self._btn_telemetry.setText("Telemetría: ON" if enabled else "Telemetría: OFF")

    def set_profiles(self, profiles: list[tuple[str, str, bool]], active_id: str) -> None:
        """Populate the software mouse profile dropdown and delete-button state."""
        if not hasattr(self, "_profile_combo"):
            return
        self._syncing_ui = True
        try:
            self._profile_combo.clear()
            can_delete = False
            for pid, name, builtin in profiles:
                self._profile_combo.addItem(name, pid)
                if pid == active_id:
                    can_delete = (not builtin) and len(profiles) > 1
            idx = self._profile_combo.findData(active_id)
            if idx >= 0:
                self._profile_combo.setCurrentIndex(idx)
            if hasattr(self, "_btn_prof_del"):
                self._btn_prof_del.setEnabled(can_delete)
        finally:
            self._syncing_ui = False

    def _update_compat_overlay_visibility(self) -> None:
        show = self._compat_force_open or (
            not self._scan.has_compatible and self._matched_device is None and not self._compat_dismissed
        )
        changed = show != self._compat_shown_state
        self._compat_shown_state = show
        live = self.isVisible()
        w = max(640, self.width())
        h = max(460, self.height())
        compat_rect = self._compute_compat_rect(w, h)
        if changed or (show and self._compat_card.isHidden()):
            animate_panel_visibility(
                self._compat_card,
                show,
                target_rect=compat_rect,
                slide_dy=18,
                duration_ms=(230 if show else 180) if live else 0,
            )
        elif not show and not self._compat_card.isHidden() and getattr(self._compat_card, "_ad_anim_group", None) is None:
            self._compat_card.setVisible(False)
        if show:
            self._compat_card.raise_()
            for pin in self._pin_cards.values():
                animate_panel_visibility(pin, False, slide_dy=8, duration_ms=140 if live else 0)
        elif not self._intro_veil_active:
            if live and (changed or any(p.isHidden() for p in self._pin_cards.values())):
                self._play_pin_entrance(stagger=changed)
                if changed:
                    self.view2d.replay_callout_animation()
            else:
                for pin in self._pin_cards.values():
                    pin.setVisible(True)
        self.view2d.set_callout_lines_visible(not show)

    def set_config(self, cfg: X8SEMouseConfig, *, dirty: bool = False) -> None:
        if self._active_spec.driver_id == "x8se":
            self._cfg = cfg.normalized()
        else:
            max_cap = max(800, int(self._active_spec.max_dpi or 26000))
            rates = tuple(self._active_spec.polling_rates or (125, 250, 500, 1000))
            base = cfg.normalized()
            base.dpi_stages = [max(50, min(max_cap, int(d))) for d in list(cfg.dpi_stages)[:8]]
            if int(cfg.polling_rate_hz) in rates:
                base.polling_rate_hz = int(cfg.polling_rate_hz)
            base.debounce_ms = max(0, min(50, int(cfg.debounce_ms)))
            self._cfg = base
        self._dirty = bool(dirty)
        self._sync_ui_from_config()
        self._sync_3d_state()

    def _sync_ui_from_config(self) -> None:
        self._syncing_ui = True
        try:
            cfg = self._cfg
            bdr = theme.color("border_hover")
            max_cap = 25000 if self._active_spec.driver_id == "x8se" else max(800, int(self._active_spec.max_dpi or 26000))
            for idx in range(8):
                self._dpi_radios[idx].setChecked(cfg.active_dpi_stage == idx + 1)
                self._dpi_enables[idx].setChecked(bool(cfg.dpi_enabled[idx]))
                dv = clamp_dpi(cfg.dpi_stages[idx]) if self._active_spec.driver_id == "x8se" else max(50, min(max_cap, int(cfg.dpi_stages[idx])))
                self._dpi_spins[idx].setValue(dv)
                r, g, b = cfg.dpi_colors[idx]
                self._dpi_color_btns[idx].setStyleSheet(
                    f"QPushButton {{ background: rgb({r},{g},{b}); border: 1px solid {bdr}; border-radius: 5px; }}"
                )
            act_dpi = cfg.dpi_stages[max(0, min(7, cfg.active_dpi_stage - 1))]
            self._active_dpi_slider.setValue(dpi_to_slider(min(25000, act_dpi)))

            for slot_idx, _label in MOUSE_BUTTON_SLOTS:
                act = button_triplet_to_action(cfg.buttons[slot_idx])
                combo = self._btn_combos[slot_idx]
                c_idx = combo.findData(act)
                combo.setCurrentIndex(c_idx if c_idx >= 0 else combo.count() - 1)

            for hz, btn in self._rate_btns.items():
                btn.setChecked(hz == cfg.polling_rate_hz)

            min_step = 2 if self._active_spec.driver_id == "x8se" else 0
            deb_step = max(min_step, min(25, cfg.debounce_ms // 2))
            self._deb_slider.setValue(deb_step)
            self._deb_lbl.setText(f"{cfg.debounce_ms} ms")

            self._chk_angle.setChecked(cfg.angle_snap)
            self._chk_ripple.setChecked(cfg.ripple_control)
            self._sleep_slider.setValue(cfg.sleep_minutes)
            self._sleep_lbl.setText(f"{cfg.sleep_minutes} min")

            l_idx = self._light_combo.findData(cfg.light_mode)
            if l_idx >= 0:
                self._light_combo.setCurrentIndex(l_idx)
            self._bright_slider.setValue(cfg.light_brightness)
            self._bright_lbl.setText(f"{cfg.light_brightness}/8")
        finally:
            self._syncing_ui = False
        self._refresh_hud_summaries()

    def _sync_3d_state(self) -> None:
        self.view3d.set_mouse_state(
            self._cfg,
            connected=self._mouse_online,
            compatible_verified=bool(self._matched_device and self._matched_device.is_feature_interface),
            battery_pct=self._battery_pct,
        )

    def _refresh_hud_summaries(self) -> None:
        cfg = self._cfg
        act_dpi = cfg.dpi_stages[max(0, min(7, cfg.active_dpi_stage - 1))]
        bat = f" · Bat {self._battery_pct}%" if self._battery_pct is not None else ""
        self._spec_pill.setText(f"{cfg.polling_rate_hz} Hz · {act_dpi} DPI{bat}")

        en_cnt = sum(1 for v in cfg.dpi_enabled[:6] if v)
        self._pin_cards["dpi"].set_subtitle(f"N{cfg.active_dpi_stage}: {act_dpi} DPI ({en_cnt} act.)")
        b4 = button_triplet_to_action(cfg.buttons[5])
        b5 = button_triplet_to_action(cfg.buttons[4])
        self._pin_cards["buttons"].set_subtitle(f"Lat4: {b4} · Lat5: {b5}")
        self._pin_cards["polling"].set_subtitle(f"{cfg.polling_rate_hz} Hz · Deb {cfg.debounce_ms} ms")
        self._pin_cards["sensor"].set_subtitle(
            f"Snap {'ON' if cfg.angle_snap else 'OFF'} · Ripl {'ON' if cfg.ripple_control else 'OFF'}"
        )
        m_name = dict(X8SE_LIGHT_MODES).get(cfg.light_mode, f"Modo {cfg.light_mode}")
        self._pin_cards["power_led"].set_subtitle(f"Reposo {cfg.sleep_minutes}m · {m_name}")
        self._pin_cards["colors"].set_subtitle(f"Acabado 2D · {self._active_spec.short_name}")

        self._dirty_lbl.setText("Cambios sin aplicar" if self._dirty else "Guardado")
        pal = theme.current()
        self._dirty_lbl.setStyleSheet(
            f"color: {pal['warn'] if self._dirty else pal['muted']}; "
            "font-size: 11px; font-weight: 700; background: transparent; border: none;"
        )

    # ── Theme & Layout ──

    def _apply_theme(self, pal: dict[str, str] | None = None) -> None:
        pal = pal or theme.current()
        hud_glass = (
            f"QFrame#GunsmithHudBar {{ background-color: {theme.rgba(pal['header_bg'], 0.88)}; "
            f"border: 1px solid {theme.rgba(pal['border_hover'], 0.72)}; border-radius: 9px; }}"
        )
        cam_glass = (
            f"QFrame#GunsmithCamBar {{ background-color: {theme.rgba(pal['panel_bg'], 0.80)}; "
            f"border: 1px solid {theme.rgba(pal['border_hover'], 0.55)}; border-radius: 8px; }}"
            "QLabel { background: transparent; border: none; }"
        )
        pill_qss = (
            f"QPushButton {{ background-color: {theme.rgba(pal['btn_bg'], 0.88)}; "
            f"border: 1px solid {pal['border']}; border-radius: 6px; padding: 4px 9px; "
            f"color: {pal['text_soft']}; font-size: 11px; font-weight: 600; }}"
            f"QPushButton:hover {{ background-color: {pal['btn_hover']}; border-color: {pal['accent']}; color: {pal['text']}; }}"
            f"QPushButton:checked {{ background-color: {pal['accent_dim_bg']}; border-color: {pal['accent']}; color: {pal['accent_dim_fg']}; }}"
            f"QPushButton:disabled {{ background-color: {pal['inset_bg']}; border-color: {pal['border']}; color: {pal['disabled']}; }}"
        )
        accent_qss = (
            f"QPushButton {{ background-color: {pal['accent']}; border: 1px solid {pal['accent_bright']}; "
            f"border-radius: 6px; padding: 5px 12px; color: #FFFFFF; font-size: 11.5px; font-weight: 700; }}"
            f"QPushButton:hover {{ background-color: {pal['accent_hover']}; }}"
            f"QPushButton:disabled {{ background-color: {pal['inset_bg']}; border-color: {pal['border']}; color: {pal['disabled']}; }}"
        )
        self._top_bar.setStyleSheet(hud_glass)
        self._bottom_dock.setStyleSheet(hud_glass)
        self._cam_bar.setStyleSheet(cam_glass)
        self._title_lbl.setStyleSheet(
            f"color: {pal['text']}; font-family: 'JetBrains Mono', monospace; font-size: 12px; font-weight: 800; letter-spacing: 1px; background: transparent; border: none;"
        )
        self._spec_pill.setStyleSheet(
            f"background-color: {pal['inset_bg']}; border: 1px solid {pal['border']}; border-radius: 5px; "
            f"padding: 3px 8px; color: {pal['accent_bright']}; font-family: 'JetBrains Mono', monospace; font-size: 11px; font-weight: 700;"
        )
        self._model_big_lbl.setStyleSheet(
            f"color: {pal['text']}; font-family: 'JetBrains Mono', monospace; font-size: 11.5px; font-weight: 800;"
        )
        if hasattr(self, "_prof_lbl"):
            self._prof_lbl.setStyleSheet(f"color: {pal['muted']}; font-size: 11px; font-weight: 700;")
        if hasattr(self, "_profile_combo"):
            self._profile_combo.setStyleSheet(
                f"QComboBox {{ background-color: {pal['inset_bg']}; border: 1px solid {pal['border']}; "
                f"border-radius: 6px; padding: 3px 8px; color: {pal['text']}; font-size: 11px; font-weight: 600; }}"
                f"QComboBox:hover {{ border-color: {pal['accent']}; }}"
                f"QComboBox QAbstractItemView {{ background-color: {pal['card_bg']}; color: {pal['text']}; "
                f"border: 1px solid {pal['accent']}; selection-background-color: {pal['accent_dim_bg']}; "
                f"selection-color: {pal['accent_dim_fg']}; }}"
            )
        self._detail_lbl.setStyleSheet(f"color: {pal['muted']}; font-size: 10.5px;")
        self._inspector_card.setStyleSheet(
            f"QFrame#InspectorCard {{ background-color: {theme.rgba(pal['card_bg'], 0.94)}; "
            f"border: 1px solid {pal['accent']}; border-radius: 10px; }}"
            f"QLabel {{ background: transparent; border: none; color: {pal['text']}; }}"
        )
        self._ins_title.setStyleSheet(
            f"color: {pal['accent_bright']}; font-family: 'JetBrains Mono', monospace; font-size: 12px; font-weight: 800;"
        )
        self._compat_card.setStyleSheet(
            f"QFrame#CompatOverlayCard {{ background-color: {theme.rgba(pal['card_bg'], 0.96)}; "
            f"border: 1.5px solid {pal['warn']}; border-radius: 12px; }}"
            f"QLabel {{ background: transparent; border: none; color: {pal['text']}; }}"
        )
        if hasattr(self, "_model_popover"):
            self._model_popover.setStyleSheet(
                f"QFrame#CompactModelPopover {{ background-color: {theme.rgba(pal['card_bg'], 0.97)}; "
                f"border: 1.5px solid {pal['accent']}; border-radius: 10px; }}"
                f"QLabel {{ background: transparent; border: none; color: {pal['text']}; }}"
                f"QLineEdit {{ background-color: {pal['inset_bg']}; border: 1px solid {pal['border']}; "
                f"border-radius: 6px; padding: 5px 8px; color: {pal['text']}; font-size: 11px; }}"
                f"QListWidget {{ background-color: {theme.rgba(pal['inset_bg'], 0.72)}; border: 1px solid {pal['border']}; "
                f"border-radius: 7px; color: {pal['text']}; font-size: 11px; outline: none; }}"
                f"QListWidget::item {{ padding: 4px 8px; border-bottom: 1px solid {theme.rgba(pal['border'], 0.35)}; }}"
                f"QListWidget::item:hover {{ background-color: {theme.rgba(pal['btn_hover'], 0.7)}; }}"
                f"QListWidget::item:selected {{ background-color: {pal['accent_dim_bg']}; color: {pal['accent_dim_fg']}; }}"
                f"QPushButton {{ background-color: {pal['btn_bg']}; border: 1px solid {pal['border']}; "
                f"border-radius: 5px; padding: 3px 7px; color: {pal['text_soft']}; font-size: 10px; font-weight: 600; }}"
                f"QPushButton:checked {{ background-color: {pal['accent_dim_bg']}; border-color: {pal['accent']}; color: {pal['accent_dim_fg']}; }}"
            )
            self._mp_title.setStyleSheet(
                f"color: {pal['accent_bright']}; font-family: 'JetBrains Mono', monospace; font-size: 11px; font-weight: 800;"
            )
            self._mp_count.setStyleSheet(f"color: {pal['muted']}; font-size: 10px; font-weight: 700;")
        self._cm_title.setStyleSheet(
            f"color: {pal['warn']}; font-family: 'JetBrains Mono', monospace; font-size: 12.5px; font-weight: 800;"
        )
        self._cm_safety_lbl.setStyleSheet(f"color: {pal['text_soft']}; font-size: 11px;")
        self._cm_unsupported_lbl.setStyleSheet(
            f"background-color: {theme.rgba(pal['err'], 0.14)}; border: 1px solid {pal['err']}; "
            f"border-radius: 6px; padding: 6px 10px; color: {pal['err']}; font-size: 11px; font-weight: 700;"
        )
        if hasattr(self, "_cm_search"):
            self._cm_search.setStyleSheet(
                f"QLineEdit {{ background-color: {pal['inset_bg']}; border: 1px solid {pal['border']}; "
                f"border-radius: 6px; padding: 5px 9px; color: {pal['text']}; font-size: 11.5px; }}"
                f"QLineEdit:focus {{ border-color: {pal['accent']}; }}"
            )
        for b in self._pill_buttons:
            b.setStyleSheet(pill_qss)
        for b in self._accent_buttons:
            b.setStyleSheet(accent_qss)
        self._apply_hw_badge_style(pal)

    def _apply_hw_badge_style(self, pal: dict[str, str] | None = None) -> None:
        pal = pal or theme.current()
        if self._mouse_online and self._matched_device is not None:
            fg, border, bg = pal["accent_dim_fg"], pal["ok"], pal["accent_dim_bg"]
        elif self._scan.unsupported_mice and not self._scan.has_compatible:
            fg, border, bg = pal["err"], pal["err"], pal["inset_bg"]
        elif self._matched_device is not None:
            fg, border, bg = pal["warn"], pal["warn"], pal["inset_bg"]
        else:
            fg, border, bg = pal["muted"], pal["border"], pal["inset_bg"]
        self._hw_badge.setStyleSheet(
            f"background-color: {bg}; border: 1px solid {border}; border-radius: 5px; "
            f"padding: 3px 8px; color: {fg}; font-size: 11px; font-weight: 700;"
        )

    @staticmethod
    def _is_animating(w: QWidget) -> bool:
        return (
            getattr(w, "_ad_anim_group", None) is not None
            or getattr(w, "_ad_delay_timer", None) is not None
            or getattr(w, "_ad_geom_anim", None) is not None
        )

    def _compute_inspector_rect(self, w: int, h: int) -> QRect:
        pad = 14
        ins_w = min(378, max(320, int(w * 0.30)))
        max_ins_h = min(560, h - 166)
        cur_page = self._ins_stack.currentWidget()
        page_h = (cur_page.sizeHint().height() + 78) if cur_page is not None else max_ins_h
        ins_h = max(210, min(max_ins_h, page_h))
        return QRect(w - ins_w - pad, 102, ins_w, ins_h)

    def _compute_compat_rect(self, w: int, h: int) -> QRect:
        pad = 14
        cw = min(650, w - 2 * pad - 20)
        ch = min(420, h - 170)
        return QRect((w - cw) // 2, max(106, (h - ch) // 2), cw, ch)

    def _pin_target_rect(
        self, sid: str, pin: QWidget, w: int, h: int, ins_w: int, pad: int, dock_h: int
    ) -> QRect:
        rx, ry = _MOUSE_SLOT_ANCHORS[sid]
        dyn = self._dynamic_pin_targets.get(sid)
        if isinstance(dyn, dict) and "x" in dyn and "y" in dyn:
            cx = int(round(float(dyn["x"]))) - pin.width() // 2
            cy = int(round(float(dyn["y"]))) - pin.height() // 2
        else:
            cx = int(round(rx * w)) - pin.width() // 2
            cy = int(round(ry * h)) - pin.height() // 2
        cx = max(pad + 6, min(w - pin.width() - pad - 6, cx))
        ins_active = bool(self._selected_slot and self._selected_slot in self._slot_page_idx)
        if ins_active and cx + pin.width() > w - ins_w - pad - 14:
            cx = max(pad + 6, w - ins_w - pad - pin.width() - 14)
        cy = max(100, min(h - dock_h - pin.height() - 16, cy))
        return QRect(cx, cy, pin.width(), pin.height())

    def _play_pin_entrance(self, *, stagger: bool = True, hide_first: bool = False) -> None:
        w = max(640, self.width())
        h = max(460, self.height())
        pad = 14
        dock_h = 44
        ins_w = min(378, max(320, int(w * 0.30)))
        for idx, sid in enumerate(_MOUSE_SLOT_ANCHORS):
            pin = self._pin_cards.get(sid)
            if not pin:
                continue
            rect = self._pin_target_rect(sid, pin, w, h, ins_w, pad, dock_h)
            if hide_first:
                pin.setVisible(False)
            delay = (45 + idx * 32) if stagger else 0
            animate_panel_visibility(
                pin, True, target_rect=rect, slide_dy=12, duration_ms=200, delay_ms=delay
            )
            pin.raise_()
        if self._inspector_card.isVisible():
            self._inspector_card.raise_()
        QTimer.singleShot(520, self._snap_settled_pins)

    def _snap_settled_pins(self) -> None:
        w = max(640, self.width())
        h = max(460, self.height())
        ins_w = min(378, max(320, int(w * 0.30)))
        self._apply_pin_positions(w, h, ins_w, 14, 44)

    def _play_hud_entrance(self) -> None:
        if os.environ.get("QT_QPA_PLATFORM", "").strip().lower() == "offscreen":
            return
        w = max(640, self.width())
        h = max(460, self.height())
        pad = 14
        dock_h = 44
        bars = (
            (self._top_bar, QRect(pad, 10, w - 2 * pad, 46), -14, 210, 0),
            (self._cam_bar, QRect(pad, 62, w - 2 * pad, 36), -10, 220, 35),
            (self._bottom_dock, QRect(pad, h - dock_h - 10, w - 2 * pad, dock_h), 16, 230, 55),
        )
        for bar, rect, dy, dur, delay in bars:
            bar.setVisible(False)
            animate_panel_visibility(
                bar, True, target_rect=rect, slide_dy=dy, duration_ms=dur, delay_ms=delay
            )
        if self._compat_shown_state:
            self._compat_card.setVisible(False)
            animate_panel_visibility(
                self._compat_card,
                True,
                target_rect=self._compute_compat_rect(w, h),
                slide_dy=18,
                duration_ms=230,
                delay_ms=45,
            )
            self._compat_card.raise_()
        elif not self._intro_veil_active:
            self._play_pin_entrance(stagger=True, hide_first=True)
            self.view2d.replay_callout_animation()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._relayout_hud()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._relayout_hud()
        if not self._hud_entered:
            self._hud_entered = True
            self._play_hud_entrance()

    def _relayout_hud(self) -> None:
        w = max(640, self.width())
        h = max(460, self.height())
        pad = 14
        if not self._is_animating(self._top_bar):
            self._top_bar.setGeometry(pad, 10, w - 2 * pad, 46)
        self._top_bar.raise_()
        if not self._is_animating(self._cam_bar):
            self._cam_bar.setGeometry(pad, 62, w - 2 * pad, 36)
        self._cam_bar.raise_()
        dock_h = 44
        if not self._is_animating(self._bottom_dock):
            self._bottom_dock.setGeometry(pad, h - dock_h - 10, w - 2 * pad, dock_h)
        self._bottom_dock.raise_()

        ins_rect = self._compute_inspector_rect(w, h)
        ins_w = ins_rect.width()
        if not self._is_animating(self._inspector_card):
            self._inspector_card.setGeometry(ins_rect)

        compat_rect = self._compute_compat_rect(w, h)
        if not self._is_animating(self._compat_card):
            self._compat_card.setGeometry(compat_rect)

        pin_w = 168.0
        half_pin = pin_w * 0.5
        min_cx = pad + half_pin + 6
        ins_active = bool(self._selected_slot and self._selected_slot in self._slot_page_idx)
        max_cx = (w - ins_w - pad - 14 - half_pin) if ins_active else (w - pad - half_pin - 6)
        if max_cx < min_cx + 40:
            min_cx = half_pin + 8
            max_cx = w - half_pin - 8
        self.view3d.set_hud_safe_bounds(
            min_cx / float(w),
            max_cx / float(w),
            128.0 / float(h),
            float(h - dock_h - 44) / float(h),
            pin_w,
        )
        self._apply_pin_positions(w, h, ins_w, pad, dock_h)
        if self._inspector_card.isVisible():
            self._inspector_card.raise_()
        if self._compat_card.isVisible():
            self._compat_card.raise_()

    def _on_dynamic_pin_targets(self, targets: dict) -> None:
        self._dynamic_pin_targets = dict(targets)
        w = max(640, self.width())
        h = max(460, self.height())
        ins_w = min(378, max(320, int(w * 0.30)))
        self._apply_pin_positions(w, h, ins_w, 14, 44)

    def _apply_pin_positions(self, w: int, h: int, ins_w: int, pad: int, dock_h: int) -> None:
        show_pins = (not self._compat_shown_state) and (not self._intro_veil_active)
        for sid in _MOUSE_SLOT_ANCHORS:
            pin = self._pin_cards.get(sid)
            if not pin:
                continue
            if not show_pins:
                if not self._is_animating(pin):
                    pin.setVisible(False)
                continue
            rect = self._pin_target_rect(sid, pin, w, h, ins_w, pad, dock_h)
            if self._is_animating(pin):
                continue
            pin.setVisible(True)
            pin.move(rect.topLeft())
            pin.raise_()
        if self._inspector_card.isVisible():
            self._inspector_card.raise_()
        if self._compat_card.isVisible():
            self._compat_card.raise_()

    def begin_intro_veil(self, duration_ms: int = 1050) -> None:
        self._intro_veil_active = True
        for pin in self._pin_cards.values():
            stop_panel_animation(pin)
            pin.setVisible(False)
        self._intro_veil_timer.start(max(300, duration_ms))

    def _end_intro_veil(self) -> None:
        self._intro_veil_active = False
        if self.isVisible() and not self._compat_shown_state:
            self._play_pin_entrance(stagger=True, hide_first=True)
            self.view2d.replay_callout_animation()
        else:
            self._relayout_hud()
