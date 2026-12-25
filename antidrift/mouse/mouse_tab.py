"""Native Mouse Studio tab for Attack Shark X8 SE (1d57:fa60)."""

from __future__ import annotations

import os
import subprocess
import weakref
from datetime import datetime, timezone

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QButtonGroup,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import theme
from ..widgets.fit_scroll import FitWidthScrollArea
from .drivers import (
    ATKBitMouseClient,
    ATKCompxClient,
    ATKMouseConfig,
)
from .mouse_2d_widget import Mouse2DWidget
from .mouse_gunsmith_stage import MouseGunsmithStageWidget
from .profiles import (
    MouseProfileStore,
    load_mouse_profile_store,
    save_mouse_profile_store,
)
from .telemetry import (
    MouseTelemetryConfig,
    _effective_relay_url,
    collect_anonymous_mouse_diagnostics,
    load_telemetry_config,
    save_telemetry_config,
    submit_report_hybrid,
    unseen_auto_telemetry_devices,
)
from .telemetry_dialog import MouseTelemetryDialog
from .registry import (
    CompatibleMouseMatch,
    MouseCompatibilityScan,
    MouseModelSpec,
    get_mouse_model_spec,
    scan_mouse_compatibility,
)
from .x8se import (
    DEFAULT_BUTTON_SLOTS_18,
    MOUSE_BUTTON_ACTIONS,
    MOUSE_BUTTON_SLOTS,
    POLLING_RATES_HZ,
    UDEV_RULE_CONTENT,
    UDEV_RULE_PATH,
    X8SE_LIGHT_MODES,
    X8SEClient,
    X8SEDeviceInfo,
    X8SEInputEvent,
    X8SEMouseConfig,
    action_to_button_triplet,
    button_triplet_to_action,
    clamp_dpi,
    diff_report_packets,
    dpi_to_slider,
    find_x8se_hidraw_devices,
    has_left_click,
    load_x8se_config,
    save_x8se_config,
    slider_to_dpi,
)

# Slot mapping between X8 SE 18-slot UI layout and ATK 6-button wire layout:
#   ATK [0=left, 1=right, 2=center, 3=back(side1), 4=forward(side2), 5=bottom]
#   UI  [0=left, 1=right, 2=center, 4=back,        5=forward,        3=bottom]
_ATK_TO_X8_UI_SLOT: tuple[int, ...] = (0, 1, 2, 4, 5, 3)


def _cfg_to_atk_config(cfg: X8SEMouseConfig, spec: MouseModelSpec) -> ATKMouseConfig:
    """Convert UI config state into protocol-neutral ATK config using ONLY semantic action names."""
    actions = [
        button_triplet_to_action(cfg.buttons[ui_slot]) if ui_slot < len(cfg.buttons) else "left_click"
        for ui_slot in _ATK_TO_X8_UI_SLOT
    ]
    return ATKMouseConfig(
        dpi_stages=list(cfg.dpi_stages[:8]),
        dpi_enabled=list(cfg.dpi_enabled[:8]),
        dpi_colors=list(cfg.dpi_colors[:8]),
        active_dpi_stage=cfg.active_dpi_stage,
        polling_rate_hz=cfg.polling_rate_hz,
        debounce_ms=cfg.debounce_ms,
        sleep_minutes=cfg.sleep_minutes,
        light_mode=cfg.light_mode,
        light_brightness=cfg.light_brightness,
        light_color=cfg.light_color,
        angle_snap=cfg.angle_snap,
        ripple_control=cfg.ripple_control,
        button_actions=actions,
        selected_mouse_model=spec.model_id,
        mouse_3d_colors=dict(cfg.mouse_3d_colors or {}),
    ).normalized(max_dpi=spec.max_dpi, allowed_rates=spec.polling_rates)


def _atk_config_to_ui_cfg(
    atk_cfg: ATKMouseConfig,
    spec: MouseModelSpec,
    prev_palette: dict[str, str] | None = None,
) -> X8SEMouseConfig:
    """Populate UI form container from an ATK config without mutating high DPI/polling rates."""
    btns = list(DEFAULT_BUTTON_SLOTS_18)
    for atk_i, ui_slot in enumerate(_ATK_TO_X8_UI_SLOT):
        act = atk_cfg.button_actions[atk_i] if atk_i < len(atk_cfg.button_actions) else "left_click"
        btns[ui_slot] = action_to_button_triplet(act, ui_slot)
    return X8SEMouseConfig(
        dpi_stages=list(atk_cfg.dpi_stages[:8]),
        dpi_enabled=list(atk_cfg.dpi_enabled[:8]),
        dpi_colors=list(atk_cfg.dpi_colors[:8]),
        active_dpi_stage=atk_cfg.active_dpi_stage,
        polling_rate_hz=atk_cfg.polling_rate_hz,
        debounce_ms=atk_cfg.debounce_ms,
        sleep_minutes=atk_cfg.sleep_minutes,
        light_mode=atk_cfg.light_mode,
        light_brightness=atk_cfg.light_brightness,
        light_color=atk_cfg.light_color,
        angle_snap=atk_cfg.angle_snap,
        ripple_control=atk_cfg.ripple_control,
        buttons=btns,
        selected_mouse_model=spec.model_id,
        mouse_3d_colors=dict(prev_palette if prev_palette is not None else atk_cfg.mouse_3d_colors),
    )


def _normalize_cfg_for_spec(cfg: X8SEMouseConfig, spec: MouseModelSpec) -> X8SEMouseConfig:
    """Normalize config respecting X8 SE strict EEPROM rules vs ATK high-DPI/8K capabilities."""
    if spec.driver_id == "x8se":
        return cfg.normalized()
    norm_atk = _cfg_to_atk_config(cfg, spec)
    out = _atk_config_to_ui_cfg(norm_atk, spec, prev_palette=cfg.mouse_3d_colors)
    out.buttons = list((list(cfg.buttons) + list(DEFAULT_BUTTON_SLOTS_18)[len(cfg.buttons) :])[:18])
    return out


class _MouseReadThread(QThread):
    """Background worker to read mouse EEPROM via its strictly isolated protocol driver."""

    finished_read = Signal(object, bool, object, str)  # cfg, online, event, err

    def __init__(self, hidraw_path: str | None = None, parent=None, *, model_id: str = "attack_shark_x8_se") -> None:
        super().__init__(parent)
        self._hidraw_path = hidraw_path
        self._model_id = model_id

    def run(self) -> None:
        try:
            spec = get_mouse_model_spec(self._model_id)
            if spec.model_id != self._model_id:
                raise ValueError(f"BLOQUEO DE SEGURIDAD: modelo '{self._model_id}' no reconocido.")
            if spec.driver_id == "x8se":
                if self._model_id != "attack_shark_x8_se":
                    raise ValueError(f"BLOQUEO DE SEGURIDAD: el driver X8 SE rechaza modelo '{self._model_id}'.")
                cli = X8SEClient(self._hidraw_path)
                cfg, online, ev = cli.read_from_mouse()
                if online and ev is None:
                    try:
                        ev = cli.query_battery_via_polling_sync(cfg.polling_rate_hz)
                    except Exception:
                        pass
                self.finished_read.emit(cfg, online, ev, "")
            elif spec.driver_id == "atk_compx":
                atk_cli = ATKCompxClient(spec.model_id, self._hidraw_path)
                atk_cfg, online, ev = atk_cli.read_from_mouse()
                self.finished_read.emit(atk_cfg, online, ev, "")
            elif spec.driver_id == "atk_bitmouse":
                atk_cli = ATKBitMouseClient(spec.model_id, self._hidraw_path)
                atk_cfg, online, ev = atk_cli.read_from_mouse()
                self.finished_read.emit(atk_cfg, online, ev, "")
            else:
                raise ValueError(
                    f"BLOQUEO DE SEGURIDAD: el modelo '{self._model_id}' ({spec.driver_id}) no tiene controlador activo."
                )
        except Exception as exc:
            self.finished_read.emit(None, False, None, str(exc))


class _MouseWriteThread(QThread):
    """Background worker to write mouse settings via the model's strictly isolated protocol driver."""

    finished_write = Signal(object, object, str)  # normalized_cfg, event, err

    def __init__(
        self,
        cfg: X8SEMouseConfig,
        baseline: X8SEMouseConfig | None = None,
        hidraw_path: str | None = None,
        parent=None,
        *,
        model_id: str = "attack_shark_x8_se",
    ) -> None:
        super().__init__(parent)
        self._cfg = cfg
        self._baseline = baseline
        self._hidraw_path = hidraw_path
        self._model_id = model_id

    def run(self) -> None:
        try:
            spec = get_mouse_model_spec(self._model_id)
            if spec.model_id != self._model_id:
                raise ValueError(f"BLOQUEO DE SEGURIDAD: escritura bloqueada para modelo '{self._model_id}'.")
            if spec.driver_id == "x8se":
                if self._model_id != "attack_shark_x8_se":
                    raise ValueError(f"BLOQUEO DE SEGURIDAD: escritura bloqueada para modelo '{self._model_id}'.")
                cli = X8SEClient(self._hidraw_path)
                norm, ev = cli.apply_to_mouse(self._cfg, baseline=self._baseline, verify=True)
                self.finished_write.emit(norm, ev, "")
            elif spec.driver_id == "atk_compx":
                atk_cli = ATKCompxClient(spec.model_id, self._hidraw_path)
                atk_cfg = _cfg_to_atk_config(self._cfg, spec)
                atk_base = _cfg_to_atk_config(self._baseline, spec) if self._baseline is not None else None
                norm_atk, ev = atk_cli.apply_to_mouse(atk_cfg, baseline=atk_base, verify=True)
                self.finished_write.emit(norm_atk, ev, "")
            elif spec.driver_id == "atk_bitmouse":
                atk_cli = ATKBitMouseClient(spec.model_id, self._hidraw_path)
                atk_cfg = _cfg_to_atk_config(self._cfg, spec)
                atk_base = _cfg_to_atk_config(self._baseline, spec) if self._baseline is not None else None
                norm_atk, ev = atk_cli.apply_to_mouse(atk_cfg, baseline=atk_base, verify=True)
                self.finished_write.emit(norm_atk, ev, "")
            else:
                raise ValueError(f"BLOQUEO DE SEGURIDAD: escritura bloqueada para modelo '{self._model_id}'.")
        except Exception as exc:
            self.finished_write.emit(None, None, str(exc))


class _MouseBatteryPingThread(QThread):
    """Background worker that reads current battery via the model's isolated protocol driver."""

    finished_ping = Signal(object, str)  # X8SEInputEvent | ATKInputEvent | None, err

    def __init__(
        self, current_hz: int, hidraw_path: str | None = None, parent=None, *, model_id: str = "attack_shark_x8_se"
    ) -> None:
        super().__init__(parent)
        self._hz = current_hz
        self._hidraw_path = hidraw_path
        self._model_id = model_id

    def run(self) -> None:
        try:
            spec = get_mouse_model_spec(self._model_id)
            if spec.model_id != self._model_id:
                raise ValueError(f"BLOQUEO DE SEGURIDAD: lectura de batería bloqueada para '{self._model_id}'.")
            if spec.driver_id == "x8se":
                if self._model_id != "attack_shark_x8_se":
                    raise ValueError(f"BLOQUEO DE SEGURIDAD: lectura de batería bloqueada para '{self._model_id}'.")
                cli = X8SEClient(self._hidraw_path)
                ev = cli.query_battery_via_polling_sync(self._hz)
                self.finished_ping.emit(ev, "")
            elif spec.driver_id == "atk_compx":
                ev = ATKCompxClient(spec.model_id, self._hidraw_path).query_battery_sync()
                self.finished_ping.emit(ev, "")
            elif spec.driver_id == "atk_bitmouse":
                ev = ATKBitMouseClient(spec.model_id, self._hidraw_path).query_battery_sync()
                self.finished_ping.emit(ev, "")
            else:
                raise ValueError(f"BLOQUEO DE SEGURIDAD: lectura de batería bloqueada para '{self._model_id}'.")
        except Exception as exc:
            self.finished_ping.emit(None, str(exc))


class _MouseTelemetryAutoWorker(QThread):
    """Quiet background worker sending unseen unsupported mouse diagnostics only when opted-in."""

    finished_auto = Signal(object)

    def __init__(self, cfg: MouseTelemetryConfig, parent=None) -> None:
        super().__init__(parent)
        self._cfg = cfg

    def run(self) -> None:
        if not self._cfg.enabled or not _effective_relay_url(self._cfg.relay_url):
            self.finished_auto.emit(None)
            return
        report = collect_anonymous_mouse_diagnostics(include_supported=False, allow_safe_hw_probe=True)
        pending = unseen_auto_telemetry_devices(report, self._cfg)
        if not pending:
            self.finished_auto.emit(None)
            return
        trimmed = dict(report, devices=pending)
        res = submit_report_hybrid(trimmed, self._cfg, allow_issue_url_fallback=False, timeout_s=6.0)
        self.finished_auto.emit(res)


class MouseTabWidget(QWidget):
    """Attack Shark X8 SE configuration studio integrated inside Anti-Drift Studio."""

    def __init__(self, parent=None, *, start_background: bool = True) -> None:
        super().__init__(parent)
        self._start_background = bool(start_background)
        self._cfg: X8SEMouseConfig = load_x8se_config()
        self._hw_baseline: X8SEMouseConfig | None = None
        self._loading_ui = False
        self._worker: QThread | None = None
        self._telemetry_cfg: MouseTelemetryConfig = load_telemetry_config()
        self._telemetry_worker: QThread | None = None
        self._auto_telemetry_attempted: set[tuple[int, int]] = set()
        self._profile_store: MouseProfileStore = load_mouse_profile_store()
        self._active_model_id: str = self._cfg.selected_mouse_model
        self._active_model_spec = get_mouse_model_spec(self._active_model_id)
        self._compat_scan = MouseCompatibilityScan(compatible=[], unsupported_mice=[])
        self._matched_compat: CompatibleMouseMatch | None = None
        self._device_info: X8SEDeviceInfo | None = None
        self._mouse_online = False
        self._battery_pct: int | None = None
        self._battery_status: int = 0

        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(3000)
        self._poll_timer.timeout.connect(self.refresh_device_presence)

        self._build_ui()
        if self._cfg.mouse_3d_colors:
            self._mouse_2d.set_palette(self._cfg.mouse_3d_colors, emit_signal=False)
        self._apply_cfg_to_widgets()
        self.refresh_device_presence()

        weak_self = weakref.ref(self)
        theme.on_change(lambda _pal=None: weak_self() and weak_self()._apply_theme_colors())

        if self._start_background:
            self._poll_timer.start()
            QTimer.singleShot(350, self._auto_initial_sync)

    def shutdown(self) -> None:
        """Stop background polling and wait cleanly for any active HID worker."""
        self._poll_timer.stop()
        if self._worker is not None and self._worker.isRunning():
            self._worker.wait(1500)
        if self._telemetry_worker is not None and self._telemetry_worker.isRunning():
            self._telemetry_worker.wait(1500)

    def _build_ui(self) -> None:
        root_lay = QVBoxLayout(self)
        root_lay.setContentsMargins(0, 0, 0, 0)
        root_lay.setSpacing(0)

        self._view_stack = QStackedWidget(self)
        root_lay.addWidget(self._view_stack, 1)

        # Page 0: Full-Stage 2D Mouse Gunsmith Studio (default)
        self._mouse_2d = Mouse2DWidget(self, gunsmith_mode=True)
        self._mouse_3d = self._mouse_2d
        self._gunsmith = MouseGunsmithStageWidget(self._mouse_2d, self)
        self._gunsmith.switch_to_2d_requested.connect(lambda: self._set_view_mode("2d"))
        self._gunsmith.model_selected.connect(self._on_model_selected)
        self._gunsmith.rescan_requested.connect(self.refresh_device_presence)
        self._gunsmith.read_requested.connect(self._on_read_mouse)
        self._gunsmith.apply_requested.connect(self._on_apply_mouse)
        self._gunsmith.battery_requested.connect(self._on_query_battery)
        self._gunsmith.reset_defaults_requested.connect(self._on_reset_defaults)
        self._gunsmith.install_udev_requested.connect(self._on_install_udev_rule)
        self._gunsmith.telemetry_requested.connect(self._open_telemetry_dialog)
        self._gunsmith.set_telemetry_status(self._telemetry_cfg.enabled)
        self._gunsmith.profile_selected.connect(self._on_profile_selected)
        self._gunsmith.profile_save_requested.connect(self._on_profile_save)
        self._gunsmith.profile_new_requested.connect(self._on_profile_new)
        self._gunsmith.profile_delete_requested.connect(self._on_profile_delete)
        self._sync_profiles_ui()

        self._gunsmith.active_stage_changed.connect(self._on_gs_active_stage)
        self._gunsmith.dpi_enable_changed.connect(self._on_gs_dpi_enable)
        self._gunsmith.dpi_value_changed.connect(self._on_gs_dpi_value)
        self._gunsmith.dpi_color_picked.connect(self._on_gs_dpi_color)
        self._gunsmith.polling_rate_selected.connect(self._on_polling_clicked)
        self._gunsmith.debounce_step_changed.connect(self._on_gs_debounce_step)
        self._gunsmith.sensor_flags_changed.connect(self._on_gs_sensor_flags)
        self._gunsmith.sleep_minutes_changed.connect(self._on_sleep_changed)
        self._gunsmith.light_changed.connect(self._on_gs_light_changed)
        self._gunsmith.light_color_picked.connect(self._on_gs_light_color)
        self._gunsmith.button_action_selected.connect(self._on_gs_button_action)
        self._gunsmith.palette_3d_changed.connect(self._on_3d_palette_changed)
        self._view_stack.addWidget(self._gunsmith)

        # Page 1: Classic 2D Mouse Form View
        scroll = FitWidthScrollArea()
        self._view_stack.addWidget(scroll)
        self._view_stack.setCurrentWidget(self._gunsmith)

        page = QWidget()
        scroll.setWidget(page)

        lay = QVBoxLayout(page)
        lay.setContentsMargins(16, 12, 16, 18)
        lay.setSpacing(12)

        # ================= 1. HEADER & STATUS CARD =================
        top_card = QFrame()
        top_card.setObjectName("Card")
        tc_lay = QVBoxLayout(top_card)
        tc_lay.setContentsMargins(16, 14, 16, 14)
        tc_lay.setSpacing(10)

        head_row = QHBoxLayout()
        head_row.setSpacing(10)
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title = QLabel("Mouse Studio · Vista Clásica 2D")
        title.setObjectName("SectionTitle")
        sub = QLabel(
            "Driver nativo Linux por hidraw (solo dispositivos verificados compatibles; bloquea ratones no soportados)."
        )
        sub.setObjectName("MutedNote")
        sub.setWordWrap(True)
        title_col.addWidget(title)
        title_col.addWidget(sub)
        head_row.addLayout(title_col, 1)

        self._btn_to_3d = QPushButton("Vista Gunsmith 2D")
        self._btn_to_3d.setObjectName("MiniPill")
        self._btn_to_3d.clicked.connect(lambda: self._set_view_mode("gunsmith"))
        head_row.addWidget(self._btn_to_3d)

        self._btn_compat_2d = QPushButton("Modelos compatibles")
        self._btn_compat_2d.setObjectName("MiniPill")
        self._btn_compat_2d.clicked.connect(self._open_compat_selector_from_2d)
        head_row.addWidget(self._btn_compat_2d)

        self._status_badge = QLabel("Buscando dongle...")
        self._status_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        head_row.addWidget(self._status_badge)

        self._bat_badge = QLabel("Batería: --")
        self._bat_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        head_row.addWidget(self._bat_badge)
        tc_lay.addLayout(head_row)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self._btn_read = QPushButton("Leer del mouse")
        self._btn_read.setObjectName("MiniPill")
        self._btn_read.clicked.connect(self._on_read_mouse)
        btn_row.addWidget(self._btn_read)

        self._btn_bat = QPushButton("Consultar batería")
        self._btn_bat.setObjectName("MiniPill")
        self._btn_bat.setToolTip("Envía una sincronización rápida para leer el porcentaje exacto de batería.")
        self._btn_bat.clicked.connect(self._on_query_battery)
        btn_row.addWidget(self._btn_bat)

        self._btn_reset = QPushButton("Valores de fábrica")
        self._btn_reset.setObjectName("MiniPill")
        self._btn_reset.clicked.connect(self._on_reset_defaults)
        btn_row.addWidget(self._btn_reset)

        self._btn_udev = QPushButton("Dar permisos udev")
        self._btn_udev.setObjectName("MiniPill")
        self._btn_udev.clicked.connect(self._on_install_udev_rule)
        self._btn_udev.setVisible(False)
        btn_row.addWidget(self._btn_udev)

        self._btn_telemetry_2d = QPushButton("Telemetría: OFF")
        self._btn_telemetry_2d.setObjectName("MiniPill")
        self._btn_telemetry_2d.setToolTip(
            "Diagnóstico anónimo opt-in hacia GitHub (desactivado por defecto)."
        )
        self._btn_telemetry_2d.setText("Telemetría: ON" if self._telemetry_cfg.enabled else "Telemetría: OFF")
        self._btn_telemetry_2d.clicked.connect(self._open_telemetry_dialog)
        btn_row.addWidget(self._btn_telemetry_2d)

        btn_row.addStretch(1)

        self._btn_apply = QPushButton("Aplicar al mouse")
        self._btn_apply.setObjectName("AccentBtn")
        self._btn_apply.clicked.connect(self._on_apply_mouse)
        btn_row.addWidget(self._btn_apply)
        tc_lay.addLayout(btn_row)

        self._detail_lbl = QLabel("")
        self._detail_lbl.setObjectName("MutedNote")
        self._detail_lbl.setWordWrap(True)
        tc_lay.addWidget(self._detail_lbl)
        lay.addWidget(top_card)

        # ================= 2. DPI STAGES CARD =================
        dpi_card = QFrame()
        dpi_card.setObjectName("Card")
        dc_lay = QVBoxLayout(dpi_card)
        dc_lay.setContentsMargins(16, 14, 16, 14)
        dc_lay.setSpacing(10)

        dpi_head = QHBoxLayout()
        d_title = QLabel("Etapas DPI (50 – 25 000 DPI)")
        d_title.setObjectName("SectionTitle")
        dpi_head.addWidget(d_title)
        dpi_head.addStretch(1)
        d_hint = QLabel("50–10 000 en pasos de 50 · 10 100–25 000 en pasos de 100")
        d_hint.setObjectName("MutedNote")
        dpi_head.addWidget(d_hint)
        dc_lay.addLayout(dpi_head)

        self._dpi_stage_group = QButtonGroup(self)
        self._dpi_radios: list[QRadioButton] = []
        self._dpi_enables: list[QCheckBox] = []
        self._dpi_sliders: list[QSlider] = []
        self._dpi_spins: list[QSpinBox] = []
        self._dpi_color_btns: list[QPushButton] = []

        dpi_grid = QGridLayout()
        dpi_grid.setHorizontalSpacing(10)
        dpi_grid.setVerticalSpacing(6)
        dpi_grid.setColumnStretch(2, 1)

        for idx in range(8):
            rb = QRadioButton(f"Nivel {idx + 1}")
            rb.setToolTip(f"Marcar Nivel {idx + 1} como DPI activo actual")
            self._dpi_stage_group.addButton(rb, idx + 1)
            rb.toggled.connect(lambda checked, s=idx + 1: checked and self._on_active_stage_changed(s))
            self._dpi_radios.append(rb)
            dpi_grid.addWidget(rb, idx, 0)

            chk = QCheckBox("Activa")
            chk.toggled.connect(lambda val, i=idx: self._on_dpi_enable_changed(i, val))
            self._dpi_enables.append(chk)
            dpi_grid.addWidget(chk, idx, 1)

            sl = QSlider(Qt.Orientation.Horizontal)
            sl.setRange(1, 350)
            sl.valueChanged.connect(lambda sv, i=idx: self._on_dpi_slider_changed(i, sv))
            self._dpi_sliders.append(sl)
            dpi_grid.addWidget(sl, idx, 2)

            sp = QSpinBox()
            sp.setRange(50, 25000)
            sp.setSingleStep(50)
            sp.setSuffix(" DPI")
            sp.setFixedWidth(122)
            sp.valueChanged.connect(lambda dv, i=idx: self._on_dpi_spin_changed(i, dv))
            self._dpi_spins.append(sp)
            dpi_grid.addWidget(sp, idx, 3)

            cbtn = QPushButton("")
            cbtn.setFixedSize(28, 24)
            cbtn.setToolTip("Cambiar color LED indicador de esta etapa DPI")
            cbtn.clicked.connect(lambda _c=False, i=idx: self._on_pick_dpi_color(i))
            self._dpi_color_btns.append(cbtn)
            dpi_grid.addWidget(cbtn, idx, 4)

        dc_lay.addLayout(dpi_grid)
        lay.addWidget(dpi_card)

        # ================= 3. SENSOR, POLLING & POWER ROW =================
        mid_row = QHBoxLayout()
        mid_row.setSpacing(12)

        # --- Left: Polling + Sensor ---
        perf_card = QFrame()
        perf_card.setObjectName("Card")
        pf_lay = QVBoxLayout(perf_card)
        pf_lay.setContentsMargins(16, 14, 16, 14)
        pf_lay.setSpacing(10)

        p_title = QLabel("Rendimiento y Sensor")
        p_title.setObjectName("SectionTitle")
        pf_lay.addWidget(p_title)

        rate_lbl = QLabel("Frecuencia de sondeo (Polling Rate)")
        rate_lbl.setObjectName("MutedNote")
        pf_lay.addWidget(rate_lbl)

        rate_row = QHBoxLayout()
        rate_row.setSpacing(6)
        self._rate_btns: dict[int, QPushButton] = {}
        for hz in (125, 250, 500, 1000, 2000, 4000, 8000):
            b = QPushButton(f"{hz} Hz")
            b.setObjectName("MiniPill")
            b.setVisible(hz in POLLING_RATES_HZ)
            b.clicked.connect(lambda _c=False, rate=hz: self._on_polling_clicked(rate))
            self._rate_btns[hz] = b
            rate_row.addWidget(b)
        pf_lay.addLayout(rate_row)

        deb_row = QHBoxLayout()
        deb_row.addWidget(QLabel("Rebote de clic (Debounce):"))
        self._deb_val_lbl = QLabel("8 ms")
        self._deb_val_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        deb_row.addWidget(self._deb_val_lbl, 1)
        pf_lay.addLayout(deb_row)

        self._deb_slider = QSlider(Qt.Orientation.Horizontal)
        self._deb_slider.setRange(2, 25)  # * 2 => 4..50 ms (ms_11_page.xml min=2 max=25)
        self._deb_slider.valueChanged.connect(self._on_debounce_changed)
        pf_lay.addWidget(self._deb_slider)

        self._chk_angle_snap = QCheckBox("Angle Snapping (Corrección de línea recta)")
        self._chk_angle_snap.toggled.connect(self._on_sensor_flags_changed)
        pf_lay.addWidget(self._chk_angle_snap)

        self._chk_ripple = QCheckBox("Ripple Control (Suavizado en DPI altos)")
        self._chk_ripple.toggled.connect(self._on_sensor_flags_changed)
        pf_lay.addWidget(self._chk_ripple)
        pf_lay.addStretch(1)
        mid_row.addWidget(perf_card, 1)

        # --- Right: Sleep & Light ---
        pwr_card = QFrame()
        pwr_card.setObjectName("Card")
        pw_lay = QVBoxLayout(pwr_card)
        pw_lay.setContentsMargins(16, 14, 16, 14)
        pw_lay.setSpacing(10)

        w_title = QLabel("Energía e Iluminación")
        w_title.setObjectName("SectionTitle")
        pw_lay.addWidget(w_title)

        slp_row = QHBoxLayout()
        slp_row.addWidget(QLabel("Reposo automático:"))
        self._sleep_lbl = QLabel("10 min")
        self._sleep_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        slp_row.addWidget(self._sleep_lbl, 1)
        pw_lay.addLayout(slp_row)

        self._sleep_slider = QSlider(Qt.Orientation.Horizontal)
        self._sleep_slider.setRange(1, 60)
        self._sleep_slider.valueChanged.connect(self._on_sleep_changed)
        pw_lay.addWidget(self._sleep_slider)

        lmode_row = QHBoxLayout()
        lmode_row.addWidget(QLabel("Modo LED:"))
        self._light_mode_combo = QComboBox()
        for mode_id, mode_name in X8SE_LIGHT_MODES:
            self._light_mode_combo.addItem(mode_name, mode_id)
        self._light_mode_combo.currentIndexChanged.connect(self._on_light_changed)
        lmode_row.addWidget(self._light_mode_combo, 1)

        self._btn_light_color = QPushButton("")
        self._btn_light_color.setFixedSize(32, 26)
        self._btn_light_color.setToolTip("Color del LED del ratón / base")
        self._btn_light_color.clicked.connect(self._on_pick_light_color)
        lmode_row.addWidget(self._btn_light_color)
        pw_lay.addLayout(lmode_row)

        br_row = QHBoxLayout()
        br_row.addWidget(QLabel("Brillo LED:"))
        self._bright_lbl = QLabel("8/8")
        br_row.addStretch(1)
        br_row.addWidget(self._bright_lbl)
        pw_lay.addLayout(br_row)

        self._bright_slider = QSlider(Qt.Orientation.Horizontal)
        self._bright_slider.setRange(1, 8)
        self._bright_slider.valueChanged.connect(self._on_light_changed)
        pw_lay.addWidget(self._bright_slider)

        pw_lay.addStretch(1)
        mid_row.addWidget(pwr_card, 1)
        lay.addLayout(mid_row)

        # ================= 4. BUTTON REMAP CARD =================
        btn_card = QFrame()
        btn_card.setObjectName("Card")
        bc_lay = QVBoxLayout(btn_card)
        bc_lay.setContentsMargins(16, 14, 16, 14)
        bc_lay.setSpacing(8)

        b_title = QLabel("Asignación de Botones (Memoria interna)")
        b_title.setObjectName("SectionTitle")
        bc_lay.addWidget(b_title)

        b_note = QLabel(
            "Los cambios se guardan directamente en la memoria EEPROM del X8 SE y funcionan en cualquier sistema o juego sin procesos en segundo plano."
        )
        b_note.setObjectName("MutedNote")
        b_note.setWordWrap(True)
        bc_lay.addWidget(b_note)

        btn_grid = QGridLayout()
        btn_grid.setHorizontalSpacing(12)
        btn_grid.setVerticalSpacing(6)
        btn_grid.setColumnStretch(1, 1)

        self._btn_combos: dict[int, QComboBox] = {}
        for row_idx, (slot_idx, slot_label) in enumerate(MOUSE_BUTTON_SLOTS):
            lbl = QLabel(slot_label)
            btn_grid.addWidget(lbl, row_idx, 0)

            combo = QComboBox()
            for act_key, _triplet, act_label in MOUSE_BUTTON_ACTIONS:
                combo.addItem(act_label, act_key)
            combo.addItem("Personalizado (Hardware)", "custom")
            combo.currentIndexChanged.connect(lambda _ci, s=slot_idx: self._on_button_combo_changed(s))
            self._btn_combos[slot_idx] = combo
            btn_grid.addWidget(combo, row_idx, 1)

        bc_lay.addLayout(btn_grid)
        lay.addWidget(btn_card)
        lay.addStretch(1)

        self._apply_theme_colors()

    def _apply_theme_colors(self) -> None:
        self._update_status_badges()
        self._update_polling_buttons()
        self._update_color_swatches()

    def _update_status_badges(self) -> None:
        dev = self._device_info
        if dev is None:
            bg, fg, border = theme.color("panel_bg"), theme.color("muted"), theme.color("border")
            txt = f"Sin hardware ({self._active_model_spec.short_name})"
        elif not self._active_model_spec.supports_native_control:
            bg, fg, border = theme.color("panel_bg"), theme.color("warn"), theme.color("warn")
            txt = f"Detectado (ATK solo lectura) · {os.path.basename(dev.hidraw_path)}"
        elif not dev.has_permission:
            bg, fg, border = theme.color("panel_bg"), theme.color("err"), theme.color("err")
            txt = "Sin permiso hidraw"
        elif self._mouse_online:
            bg, fg, border = theme.color("panel_bg"), theme.color("ok"), theme.color("ok")
            txt = f"Conectado · {os.path.basename(dev.hidraw_path)}"
        else:
            bg, fg, border = theme.color("panel_bg"), theme.color("warn"), theme.color("warn")
            txt = f"Dongle listo · En reposo ({os.path.basename(dev.hidraw_path)})"

        pill_qss = (
            f"QLabel {{ background: {bg}; color: {fg}; border: 1px solid {border}; "
            "border-radius: 11px; padding: 4px 10px; font-size: 11px; font-weight: 700; }"
        )
        self._status_badge.setText(txt)
        self._status_badge.setStyleSheet(pill_qss)

        if self._battery_pct is None:
            b_txt = "Batería: --"
            b_col = theme.color("muted")
        else:
            chg = " (Cargando)" if self._battery_status == 3 else ""
            b_txt = f"Batería: {self._battery_pct}%{chg}"
            if self._battery_pct <= 20:
                b_col = theme.color("err")
            elif self._battery_pct <= 45:
                b_col = theme.color("warn")
            else:
                b_col = theme.color("ok")
        self._bat_badge.setText(b_txt)
        self._bat_badge.setStyleSheet(
            f"QLabel {{ background: {theme.color('panel_bg')}; color: {b_col}; "
            f"border: 1px solid {theme.color('border')}; border-radius: 11px; "
            "padding: 4px 10px; font-size: 11px; font-weight: 700; }"
        )

    def _update_polling_buttons(self) -> None:
        cur = self._cfg.polling_rate_hz
        for hz, btn in self._rate_btns.items():
            btn.setObjectName("AccentBtn" if hz == cur else "MiniPill")
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _update_color_swatches(self) -> None:
        bdr = theme.color("border_hover")
        for idx, btn in enumerate(self._dpi_color_btns):
            r, g, b = self._cfg.dpi_colors[idx]
            btn.setStyleSheet(
                f"QPushButton {{ background: rgb({r},{g},{b}); border: 1px solid {bdr}; border-radius: 6px; padding: 0px; }}"
            )
        lr, lg, lb = self._cfg.light_color
        self._btn_light_color.setStyleSheet(
            f"QPushButton {{ background: rgb({lr},{lg},{lb}); border: 1px solid {bdr}; border-radius: 6px; padding: 0px; }}"
        )

    def _apply_cfg_to_widgets(self) -> None:
        self._loading_ui = True
        try:
            self._cfg = _normalize_cfg_for_spec(self._cfg, self._active_model_spec)
            max_cap = 25000 if self._active_model_spec.driver_id == "x8se" else max(800, int(self._active_model_spec.max_dpi or 26000))
            for idx in range(8):
                dpi = self._cfg.dpi_stages[idx]
                self._dpi_spins[idx].setRange(50, max_cap)
                self._dpi_enables[idx].setChecked(bool(self._cfg.dpi_enabled[idx]))
                self._dpi_sliders[idx].setValue(dpi_to_slider(min(25000, dpi)))
                self._dpi_spins[idx].setValue(dpi)
                self._dpi_radios[idx].setChecked(self._cfg.active_dpi_stage == idx + 1)

            allowed = tuple(self._active_model_spec.polling_rates or POLLING_RATES_HZ)
            for hz, btn in self._rate_btns.items():
                btn.setVisible(hz in allowed)
            min_step = 2 if self._active_model_spec.driver_id == "x8se" else 0
            self._deb_slider.setRange(min_step, 25)
            self._deb_slider.setValue(max(min_step, min(25, self._cfg.debounce_ms // 2)))
            self._deb_val_lbl.setText(f"{self._cfg.debounce_ms} ms")
            self._chk_angle_snap.setChecked(self._cfg.angle_snap)
            self._chk_ripple.setChecked(self._cfg.ripple_control)

            self._sleep_slider.setValue(self._cfg.sleep_minutes)
            self._sleep_lbl.setText(f"{self._cfg.sleep_minutes} min")

            m_idx = self._light_mode_combo.findData(self._cfg.light_mode)
            if m_idx >= 0:
                self._light_mode_combo.setCurrentIndex(m_idx)
            self._bright_slider.setValue(self._cfg.light_brightness)
            self._bright_lbl.setText(f"{self._cfg.light_brightness}/8")

            for slot_idx, _label in MOUSE_BUTTON_SLOTS:
                act = button_triplet_to_action(self._cfg.buttons[slot_idx])
                combo = self._btn_combos[slot_idx]
                c_idx = combo.findData(act)
                combo.setCurrentIndex(c_idx if c_idx >= 0 else combo.count() - 1)

            self._update_polling_buttons()
            self._update_color_swatches()
            if hasattr(self, "_gunsmith"):
                self._gunsmith.set_config(self._cfg, dirty=self._is_dirty())
        finally:
            self._loading_ui = False

    def _is_dirty(self) -> bool:
        if self._hw_baseline is None:
            return False
        if self._active_model_spec.driver_id == "x8se":
            return bool(diff_report_packets(self._cfg, self._hw_baseline))
        return _cfg_to_atk_config(self._cfg, self._active_model_spec) != _cfg_to_atk_config(
            self._hw_baseline, self._active_model_spec
        )

    def _can_control_hardware(self) -> bool:
        spec = self._active_model_spec
        m = self._matched_compat
        return bool(
            spec.supports_native_control
            and m is not None
            and m.spec.model_id == spec.model_id
            and m.has_permission
            and m.is_feature_interface
        )

    def _set_view_mode(self, mode: str) -> None:
        if str(mode).lower() == "2d":
            self._view_stack.setCurrentIndex(1)
        else:
            self._view_stack.setCurrentWidget(self._gunsmith)

    def _open_compat_selector_from_2d(self) -> None:
        self._set_view_mode("3d")
        self._gunsmith.open_compatibility_selector()

    def _on_model_selected(self, model_id: str) -> None:
        spec = get_mouse_model_spec(model_id)
        if spec.model_id != self._active_model_id:
            self._active_model_id = spec.model_id
            self._active_model_spec = spec
            self._cfg.selected_mouse_model = spec.model_id
            self._hw_baseline = None
            self._mouse_online = False
            self._battery_pct = None
            save_x8se_config(self._cfg)
            self.refresh_device_presence()
            self._apply_cfg_to_widgets()

    def refresh_device_presence(self) -> None:
        """Scan sysfs for strictly compatible mice, isolating any incompatible hardware."""
        x8_devs = find_x8se_hidraw_devices()
        scan = scan_mouse_compatibility()
        if not x8_devs:
            scan = MouseCompatibilityScan(
                compatible=[m for m in scan.compatible if m.spec.model_id != "attack_shark_x8_se"],
                unsupported_mice=scan.unsupported_mice,
                detected_dongles=scan.detected_dongles,
            )
        self._compat_scan = scan

        # Auto-select verified compatible connected model when active model is offline
        # (preferring models with native control verified first).
        matched = scan.primary_for_model(self._active_model_id)
        if matched is None and scan.has_compatible:
            native_first = next((m for m in scan.compatible if m.spec.supports_native_control), None)
            picked = native_first or scan.compatible[0]
            self._active_model_id = picked.spec.model_id
            self._cfg.selected_mouse_model = self._active_model_id
            matched = scan.primary_for_model(self._active_model_id)

        self._active_model_spec = get_mouse_model_spec(self._active_model_id)
        self._matched_compat = matched

        if matched is not None:
            feat = next((d for d in x8_devs if d.hidraw_path == matched.hidraw_path), None)
            if feat is None:
                feat = X8SEDeviceInfo(
                    hidraw_path=matched.hidraw_path,
                    vendor_id=matched.vendor_id,
                    product_id=matched.product_id,
                    name=matched.name,
                    phys=matched.phys,
                    uniq=matched.uniq,
                    has_permission=matched.has_permission,
                    is_feature_interface=matched.is_feature_interface,
                )
        else:
            feat = None
        self._device_info = feat

        has_dev = feat is not None
        can_rw = self._can_control_hardware()
        self._btn_udev.setVisible(has_dev and not bool(feat and feat.has_permission))
        busy = self._worker is not None and self._worker.isRunning()
        self._btn_read.setEnabled(can_rw and not busy)
        self._btn_apply.setEnabled(can_rw and not busy)
        self._btn_bat.setEnabled(can_rw and not busy)

        if feat is None:
            self._mouse_online = False
            self._hw_baseline = None
            if scan.detected_dongles:
                d_lbl = ", ".join(f"{d.name} ({d.vid_pid} · {d.provider})" for d in scan.detected_dongles)
                detail_msg = (
                    f"Receptor ATK detectado: {d_lbl}. "
                    "Selecciona tu modelo ATK exacto en la lista; antes de grabar se verificará la firma física CID/MID."
                )
            elif scan.unsupported_mice:
                blocked = ", ".join(f"{u.name} ({u.vid_pid})" for u in scan.unsupported_mice)
                detail_msg = (
                    f"Mouse incompatible detectado y bloqueado por seguridad: {blocked}. "
                    "Selecciona un modelo compatible solo para vista previa 2D."
                )
            else:
                detail_msg = (
                    "Sin ratón compatible conectado. Selecciona un modelo compatible para vista previa 2D "
                    "(escritura bloqueada por seguridad)."
                )
        elif not self._active_model_spec.supports_native_control:
            self._mouse_online = False
            self._hw_baseline = None
            proto = self._active_model_spec.driver_id.replace("atk_", "").upper()
            detail_msg = (
                f"Detectado {self._active_model_spec.display_name} en {feat.hidraw_path} "
                f"(protocolo {proto} pendiente — escritura bloqueada por seguridad)."
            )
        elif not feat.has_permission:
            self._mouse_online = False
            detail_msg = (
                f"{self._active_model_spec.display_name} detectado en {feat.hidraw_path}, sin permiso de usuario. "
                "Pulsa 'Dar permisos udev'."
            )
        elif not self._mouse_online:
            detail_msg = (
                f"Receptor compatible listo ({self._active_model_spec.display_name} · {feat.hidraw_path}). "
                "Mueve el mouse o pulsa 'Leer del mouse'."
            )
        else:
            detail_msg = ""

        if detail_msg:
            self._detail_lbl.setText(detail_msg)
        self._update_status_badges()
        if hasattr(self, "_gunsmith"):
            self._gunsmith.set_compatibility_state(
                spec=self._active_model_spec,
                scan=scan,
                matched=matched,
                mouse_online=self._mouse_online,
                busy=busy,
                battery_pct=self._battery_pct,
                detail_text=detail_msg or self._detail_lbl.text(),
            )
        self._maybe_auto_send_telemetry(scan)

    def _auto_initial_sync(self) -> None:
        if self._can_control_hardware():
            self._on_read_mouse()

    def _set_busy(self, busy: bool, msg: str = "") -> None:
        can_rw = self._can_control_hardware()
        self._btn_read.setEnabled(can_rw and not busy)
        self._btn_apply.setEnabled(can_rw and not busy)
        self._btn_bat.setEnabled(can_rw and not busy)
        if msg:
            self._detail_lbl.setText(msg)
        if hasattr(self, "_gunsmith"):
            self._gunsmith.set_compatibility_state(
                spec=self._active_model_spec,
                scan=self._compat_scan,
                matched=self._matched_compat,
                mouse_online=self._mouse_online,
                busy=busy,
                battery_pct=self._battery_pct,
                detail_text=msg or self._detail_lbl.text(),
            )

    def _consume_event(self, ev: X8SEInputEvent | None) -> None:
        if ev is None:
            return
        if ev.kind == "battery":
            self._battery_pct = ev.value
            self._battery_status = ev.status
        elif ev.kind == "dpi_stage":
            self._cfg.active_dpi_stage = ev.value
            self._apply_cfg_to_widgets()
        self._update_status_badges()

    # ---------------------- Worker Actions ----------------------

    def _on_read_mouse(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        self.refresh_device_presence()
        if not self._can_control_hardware() or self._matched_compat is None:
            self._detail_lbl.setText("Lectura bloqueada: no hay hardware compatible verificado conectado.")
            return
        self._set_busy(True, f"Leyendo configuración actual desde {self._active_model_spec.display_name}...")
        w = _MouseReadThread(self._matched_compat.hidraw_path, self, model_id=self._active_model_id)
        w.finished_read.connect(self._on_read_done)
        self._worker = w
        w.start()

    def _on_read_done(self, cfg_obj, online: bool, ev_obj, err: str) -> None:
        self._mouse_online = bool(online)
        if err:
            self._set_busy(False, f"Error leyendo el mouse: {err}")
        elif not online or cfg_obj is None:
            self._set_busy(
                False,
                "El receptor respondió, pero el ratón está en reposo inalámbrico. "
                "Mueve el ratón y pulsa 'Leer del mouse'.",
            )
        else:
            prev_model = self._active_model_id
            prev_palette = dict(self._cfg.mouse_3d_colors)
            if isinstance(cfg_obj, ATKMouseConfig):
                self._cfg = _atk_config_to_ui_cfg(cfg_obj, self._active_model_spec, prev_palette)
                self._hw_baseline = _atk_config_to_ui_cfg(cfg_obj, self._active_model_spec, prev_palette)
            else:
                self._cfg = cfg_obj.normalized()
                self._cfg.selected_mouse_model = prev_model
                self._cfg.mouse_3d_colors = prev_palette
                self._hw_baseline = self._cfg.normalized()
            save_x8se_config(self._cfg)
            self._apply_cfg_to_widgets()
            self._consume_event(ev_obj)
            self._set_busy(
                False,
                f"Sincronizado desde {self._active_model_spec.short_name} · Etapa DPI {self._cfg.active_dpi_stage} "
                f"({self._cfg.dpi_stages[self._cfg.active_dpi_stage - 1]} DPI) · {self._cfg.polling_rate_hz} Hz.",
            )
        self._update_status_badges()

    def _on_apply_mouse(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        self.refresh_device_presence()
        if not has_left_click(self._cfg.buttons):
            QMessageBox.warning(
                self,
                "Seguridad de botones (X8 SE)",
                "Al menos un botón del ratón debe mantenerse asignado a \"Clic izquierdo\".",
            )
            return
        if not self._can_control_hardware():
            save_x8se_config(self._cfg)
            msg = "Escritura bloqueada por seguridad: sin ratón compatible verificado conectado."
            self._detail_lbl.setText(msg)
            QMessageBox.warning(self, "Bloqueo de compatibilidad", msg)
            return
        if self._hw_baseline is None:
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Question)
            box.setWindowTitle("Sincronizar antes de grabar")
            box.setText(f"Aún no se ha leído la memoria actual de {self._active_model_spec.display_name}.")
            box.setInformativeText(
                "Para evitar sobrescribir ajustes que tenías en el ratón con valores locales previos, "
                "se recomienda leer primero la configuración desde la EEPROM."
            )
            btn_sync = box.addButton("Leer del mouse primero", QMessageBox.ButtonRole.AcceptRole)
            btn_force = box.addButton("Aplicar igualmente", QMessageBox.ButtonRole.DestructiveRole)
            box.addButton("Cancelar", QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(btn_sync)
            box.exec()
            clicked = box.clickedButton()
            if clicked is btn_sync:
                self._on_read_mouse()
                return
            if clicked is not btn_force:
                return

        is_x8 = self._active_model_spec.driver_id == "x8se"
        if is_x8:
            changed = diff_report_packets(self._cfg, self._hw_baseline)
            has_changes = bool(changed)
            n_blocks = len(changed)
        else:
            has_changes = self._hw_baseline is None or self._is_dirty()
            n_blocks = 1

        if self._hw_baseline is not None and not has_changes:
            save_x8se_config(self._cfg)
            self._detail_lbl.setText("Sin cambios pendientes respecto a la EEPROM del ratón (0 escrituras).")
            return

        save_x8se_config(self._cfg)
        self._set_busy(
            True,
            f"Grabando configuración verificada y verificando EEPROM de {self._active_model_spec.short_name}"
            + (f" ({n_blocks} bloque(s))..." if is_x8 else "..."),
        )
        target_path = self._matched_compat.hidraw_path if self._matched_compat is not None else self._device_info.hidraw_path
        w = _MouseWriteThread(self._cfg, self._hw_baseline, target_path, self, model_id=self._active_model_id)
        w.finished_write.connect(self._on_write_done)
        self._worker = w
        w.start()

    def _on_write_done(self, norm_obj, ev_obj, err: str) -> None:
        if err:
            self._set_busy(False, f"Error grabando configuración: {err}")
        else:
            if norm_obj is not None:
                prev_palette = dict(self._cfg.mouse_3d_colors)
                if isinstance(norm_obj, ATKMouseConfig):
                    self._cfg = _atk_config_to_ui_cfg(norm_obj, self._active_model_spec, prev_palette)
                    self._hw_baseline = _atk_config_to_ui_cfg(norm_obj, self._active_model_spec, prev_palette)
                else:
                    self._cfg = norm_obj
                    self._hw_baseline = norm_obj.normalized()
                save_x8se_config(self._cfg)
            self._mouse_online = True if self._hw_baseline is not None else (ev_obj is not None or self._mouse_online)
            self._consume_event(ev_obj)
            if ev_obj is not None:
                self._set_busy(
                    False,
                    f"Configuración aplicada, verificada y confirmada ({self._cfg.polling_rate_hz} Hz · Debounce {self._cfg.debounce_ms} ms).",
                )
            else:
                self._set_busy(
                    False,
                    f"Cambios aplicados y verificados en EEPROM ({self._cfg.polling_rate_hz} Hz · Debounce {self._cfg.debounce_ms} ms).",
                )
        self._update_status_badges()

    def _on_query_battery(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        self.refresh_device_presence()
        if not self._can_control_hardware() or self._matched_compat is None:
            return
        self._set_busy(True, "Consultando nivel de batería al Attack Shark X8 SE...")
        w = _MouseBatteryPingThread(
            self._cfg.polling_rate_hz, self._matched_compat.hidraw_path, self, model_id=self._active_model_id
        )
        w.finished_ping.connect(self._on_battery_done)
        self._worker = w
        w.start()

    def _on_battery_done(self, ev_obj, err: str) -> None:
        if err:
            self._set_busy(False, f"No se pudo consultar batería: {err}")
        elif ev_obj is None:
            self._mouse_online = False
            self._set_busy(False, "Sin respuesta del mouse (probablemente en reposo — muévelo primero).")
        else:
            self._mouse_online = True
            self._consume_event(ev_obj)
            self._set_busy(False, f"Batería confirmada por el mouse: {ev_obj.value}%.")
        self._update_status_badges()

    def _commit_cfg_change(self) -> None:
        self._cfg = _normalize_cfg_for_spec(self._cfg, self._active_model_spec)
        save_x8se_config(self._cfg)
        if hasattr(self, "_gunsmith"):
            self._gunsmith.set_config(self._cfg, dirty=self._is_dirty())

    def _on_reset_defaults(self) -> None:
        prev_model = self._active_model_id
        prev_palette = dict(self._cfg.mouse_3d_colors)
        self._cfg = X8SEMouseConfig(selected_mouse_model=prev_model, mouse_3d_colors=prev_palette)
        save_x8se_config(self._cfg)
        self._apply_cfg_to_widgets()
        self._detail_lbl.setText("Valores de fábrica cargados. Pulsa 'Aplicar al mouse' para grabarlos.")

    def _on_install_udev_rule(self) -> None:
        full_udev = (
            UDEV_RULE_CONTENT.rstrip()
            + "\n# Anti-Drift Studio: acceso de usuario a ratones ATK COMPX/BITMOUSE (hidraw)\n"
            + 'SUBSYSTEM=="hidraw", ATTRS{idVendor}=="373b", MODE="0660", TAG+="uaccess"\n'
            + 'SUBSYSTEM=="hidraw", ATTRS{idVendor}=="3554", MODE="0660", TAG+="uaccess"\n'
        )
        cmd = [
            "pkexec",
            "bash",
            "-c",
            (
                f"cat > {UDEV_RULE_PATH} <<'EOF'\n{full_udev}EOF\n"
                f"chmod 0644 {UDEV_RULE_PATH} && udevadm control --reload-rules && udevadm trigger --subsystem-match=hidraw"
            ),
        ]
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=False)
            if res.returncode == 0:
                self.refresh_device_presence()
                if self._device_info and self._device_info.has_permission:
                    self._on_read_mouse()
            else:
                QMessageBox.warning(
                    self,
                    "Permisos udev",
                    f"No se pudo instalar la regla udev ({res.returncode}): {res.stderr.strip()}",
                )
        except Exception as exc:
            QMessageBox.warning(self, "Permisos udev", f"Error ejecutando pkexec: {exc}")

    def _sync_telemetry_ui(self) -> None:
        enabled = bool(self._telemetry_cfg.enabled)
        if hasattr(self, "_btn_telemetry_2d"):
            self._btn_telemetry_2d.setText("Telemetría: ON" if enabled else "Telemetría: OFF")
        if hasattr(self, "_gunsmith"):
            self._gunsmith.set_telemetry_status(enabled)

    def _open_telemetry_dialog(self) -> None:
        dlg = MouseTelemetryDialog(self)
        dlg.config_changed.connect(self._on_telemetry_cfg_changed)
        dlg.exec()
        self._telemetry_cfg = load_telemetry_config()
        self._sync_telemetry_ui()

    def _on_telemetry_cfg_changed(self, cfg_obj) -> None:
        if isinstance(cfg_obj, MouseTelemetryConfig):
            self._telemetry_cfg = cfg_obj
            self._sync_telemetry_ui()
            if cfg_obj.enabled:
                self._maybe_auto_send_telemetry(self._compat_scan)

    def _maybe_auto_send_telemetry(self, scan: MouseCompatibilityScan) -> None:
        if not self._start_background or not self._telemetry_cfg.enabled:
            return
        if not _effective_relay_url(self._telemetry_cfg.relay_url):
            return
        if self._telemetry_worker is not None and self._telemetry_worker.isRunning():
            return
        candidates = [
            (u.vendor_id, u.product_id) for u in scan.unsupported_mice
        ] + [
            (m.vendor_id, m.product_id)
            for m in scan.compatible
            if m.spec.driver_id not in ("x8se", "atk_compx", "atk_bitmouse")
        ]
        if not candidates or all(vp in self._auto_telemetry_attempted for vp in candidates):
            return
        self._auto_telemetry_attempted.update(candidates)
        tw = _MouseTelemetryAutoWorker(self._telemetry_cfg, self)
        tw.finished_auto.connect(self._on_auto_telemetry_done)
        self._telemetry_worker = tw
        tw.start()

    def _on_auto_telemetry_done(self, res) -> None:
        self._telemetry_worker = None
        if res is not None and getattr(res, "ok", False) and res.signatures_sent:
            ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            for sig in res.signatures_sent:
                self._telemetry_cfg.sent_signatures[sig] = f"{res.method}@{ts}"
            save_telemetry_config(self._telemetry_cfg)

    # ---------------------- Software Mouse Profiles ----------------------

    def _sync_profiles_ui(self) -> None:
        if hasattr(self, "_gunsmith"):
            rows = [(p.id, p.name, p.builtin) for p in self._profile_store.profiles]
            self._gunsmith.set_profiles(rows, self._profile_store.active_id)

    def _on_profile_selected(self, profile_id: str) -> None:
        if not profile_id:
            return
        match = next((p for p in self._profile_store.profiles if p.id == profile_id), None)
        if match is None:
            return
        self._profile_store.active_id = match.id
        save_mouse_profile_store(self._profile_store)
        self._cfg = match.to_x8se_config(self._active_model_spec, self._cfg)
        save_x8se_config(self._cfg)
        self._apply_cfg_to_widgets()
        self._sync_profiles_ui()
        note = (
            f"Perfil '{match.name}' cargado. Pulsa 'Aplicar al mouse' para grabarlo en el ratón."
            if self._can_control_hardware()
            else f"Perfil '{match.name}' cargado en vista previa."
        )
        self._detail_lbl.setText(note)
        if hasattr(self, "_gunsmith"):
            self._gunsmith.set_compatibility_state(
                spec=self._active_model_spec,
                scan=self._compat_scan,
                matched=self._matched_compat,
                mouse_online=self._mouse_online,
                busy=False,
                battery_pct=self._battery_pct,
                detail_text=note,
            )

    def _on_profile_save(self) -> None:
        cur = self._profile_store.active_profile()
        updated = self._profile_store.update_profile_from_config(cur.id, self._cfg)
        if updated is not None:
            save_mouse_profile_store(self._profile_store)
            self._sync_profiles_ui()
            msg = f"Perfil '{updated.name}' guardado."
            self._detail_lbl.setText(msg)
            if hasattr(self, "_gunsmith"):
                self._gunsmith._detail_lbl.setText(msg)

    def _on_profile_new(self) -> None:
        name, ok = QInputDialog.getText(
            self,
            "Nuevo perfil de mouse",
            "Nombre del perfil (ej. Valorant, CS2, Edición):",
        )
        if not ok or not name.strip():
            return
        prof = self._profile_store.create_from_config(name.strip(), self._cfg)
        save_mouse_profile_store(self._profile_store)
        self._sync_profiles_ui()
        msg = f"Perfil '{prof.name}' creado y activado."
        self._detail_lbl.setText(msg)
        if hasattr(self, "_gunsmith"):
            self._gunsmith._detail_lbl.setText(msg)

    def _on_profile_delete(self) -> None:
        cur = self._profile_store.active_profile()
        if cur.builtin:
            return
        if self._profile_store.delete_profile(cur.id):
            save_mouse_profile_store(self._profile_store)
            self._sync_profiles_ui()
            self._on_profile_selected(self._profile_store.active_id)

    # ---------------------- 3D Gunsmith Handlers ----------------------

    def _on_gs_active_stage(self, stage: int) -> None:
        self._cfg.active_dpi_stage = max(1, min(8, int(stage)))
        self._commit_cfg_change()
        self._apply_cfg_to_widgets()

    def _on_gs_dpi_enable(self, idx: int, enabled: bool) -> None:
        self._cfg.dpi_enabled[idx] = bool(enabled)
        if not any(self._cfg.dpi_enabled[:6]):
            self._cfg.dpi_enabled[idx] = True
        self._commit_cfg_change()
        self._apply_cfg_to_widgets()

    def _on_gs_dpi_value(self, idx: int, dv: int) -> None:
        if self._active_model_spec.driver_id == "x8se":
            self._cfg.dpi_stages[idx] = clamp_dpi(dv)
        else:
            cap = max(800, int(self._active_model_spec.max_dpi or 26000))
            self._cfg.dpi_stages[idx] = max(50, min(cap, int(dv)))
        self._commit_cfg_change()
        self._apply_cfg_to_widgets()

    def _on_gs_dpi_color(self, idx: int, rgb: tuple) -> None:
        self._cfg.dpi_colors[idx] = (int(rgb[0]), int(rgb[1]), int(rgb[2]))
        self._commit_cfg_change()
        self._apply_cfg_to_widgets()

    def _on_gs_debounce_step(self, raw_step: int) -> None:
        min_ms = 4 if self._active_model_spec.driver_id == "x8se" else 0
        self._cfg.debounce_ms = max(min_ms, min(50, int(raw_step) * 2))
        self._commit_cfg_change()
        self._apply_cfg_to_widgets()

    def _on_gs_sensor_flags(self, angle_snap: bool, ripple_control: bool) -> None:
        self._cfg.angle_snap = bool(angle_snap)
        self._cfg.ripple_control = bool(ripple_control)
        self._commit_cfg_change()
        self._apply_cfg_to_widgets()

    def _on_gs_light_changed(self, light_mode: int, brightness: int) -> None:
        self._cfg.light_mode = int(light_mode)
        self._cfg.light_brightness = int(brightness)
        self._commit_cfg_change()
        self._apply_cfg_to_widgets()

    def _on_gs_light_color(self, rgb: tuple) -> None:
        self._cfg.light_color = (int(rgb[0]), int(rgb[1]), int(rgb[2]))
        self._commit_cfg_change()
        self._apply_cfg_to_widgets()

    def _on_gs_button_action(self, slot_idx: int, act: str) -> None:
        if not act or act == "custom":
            return
        triplet = action_to_button_triplet(act, slot_idx)
        cand = list(self._cfg.buttons)
        cand[slot_idx] = triplet
        if not has_left_click(cand):
            self._apply_cfg_to_widgets()
            QMessageBox.warning(
                self,
                "Seguridad de botones (X8 SE)",
                "Al menos un botón del ratón debe mantenerse asignado a \"Clic izquierdo\".",
            )
            return
        self._cfg.buttons[slot_idx] = triplet
        self._commit_cfg_change()
        self._apply_cfg_to_widgets()

    def _on_3d_palette_changed(self, palette: dict) -> None:
        self._cfg.mouse_3d_colors = {str(k): str(v) for k, v in palette.items()}
        self._commit_cfg_change()

    # ---------------------- Control Handlers ----------------------

    def _on_active_stage_changed(self, stage: int) -> None:
        if self._loading_ui:
            return
        self._cfg.active_dpi_stage = max(1, min(8, stage))
        self._commit_cfg_change()

    def _on_dpi_enable_changed(self, idx: int, enabled: bool) -> None:
        if self._loading_ui:
            return
        self._cfg.dpi_enabled[idx] = bool(enabled)
        if not any(self._cfg.dpi_enabled[:6]):
            self._cfg.dpi_enabled[idx] = True
            self._loading_ui = True
            self._dpi_enables[idx].setChecked(True)
            self._loading_ui = False
        self._commit_cfg_change()

    def _on_dpi_slider_changed(self, idx: int, sv: int) -> None:
        if self._loading_ui:
            return
        dpi = slider_to_dpi(sv)
        self._cfg.dpi_stages[idx] = dpi
        self._loading_ui = True
        self._dpi_spins[idx].setValue(dpi)
        self._loading_ui = False
        self._commit_cfg_change()

    def _on_dpi_spin_changed(self, idx: int, dv: int) -> None:
        if self._loading_ui:
            return
        if self._active_model_spec.driver_id == "x8se":
            dpi = clamp_dpi(dv)
        else:
            cap = max(800, int(self._active_model_spec.max_dpi or 26000))
            dpi = max(50, min(cap, int(dv)))
        self._cfg.dpi_stages[idx] = dpi
        self._loading_ui = True
        self._dpi_sliders[idx].setValue(dpi_to_slider(min(25000, dpi)))
        self._loading_ui = False
        self._commit_cfg_change()

    def _on_pick_dpi_color(self, idx: int) -> None:
        r, g, b = self._cfg.dpi_colors[idx]
        col = QColorDialog.getColor(QColor(r, g, b), self, f"Color LED etapa DPI {idx + 1}")
        if not col.isValid():
            return
        self._cfg.dpi_colors[idx] = (col.red(), col.green(), col.blue())
        self._update_color_swatches()
        self._commit_cfg_change()

    def _on_polling_clicked(self, rate_hz: int) -> None:
        if self._loading_ui:
            return
        self._cfg.polling_rate_hz = rate_hz
        self._update_polling_buttons()
        self._commit_cfg_change()
        if hasattr(self, "_gunsmith"):
            self._gunsmith.set_config(self._cfg, dirty=self._is_dirty())

    def _on_debounce_changed(self, raw_step: int) -> None:
        if self._loading_ui:
            return
        min_ms = 4 if self._active_model_spec.driver_id == "x8se" else 0
        self._cfg.debounce_ms = max(min_ms, min(50, int(raw_step) * 2))
        self._deb_val_lbl.setText(f"{self._cfg.debounce_ms} ms")
        self._commit_cfg_change()

    def _on_sensor_flags_changed(self) -> None:
        if self._loading_ui:
            return
        self._cfg.angle_snap = self._chk_angle_snap.isChecked()
        self._cfg.ripple_control = self._chk_ripple.isChecked()
        self._commit_cfg_change()

    def _on_sleep_changed(self, minutes: int) -> None:
        if self._loading_ui:
            return
        self._cfg.sleep_minutes = max(1, min(60, int(minutes)))
        self._sleep_lbl.setText(f"{self._cfg.sleep_minutes} min")
        self._commit_cfg_change()
        if hasattr(self, "_gunsmith"):
            self._gunsmith.set_config(self._cfg, dirty=self._is_dirty())

    def _on_light_changed(self) -> None:
        if self._loading_ui:
            return
        data = self._light_mode_combo.currentData()
        if data is not None:
            self._cfg.light_mode = int(data)
        self._cfg.light_brightness = self._bright_slider.value()
        self._bright_lbl.setText(f"{self._cfg.light_brightness}/8")
        self._commit_cfg_change()

    def _on_pick_light_color(self) -> None:
        r, g, b = self._cfg.light_color
        col = QColorDialog.getColor(QColor(r, g, b), self, "Color LED principal del ratón")
        if not col.isValid():
            return
        self._cfg.light_color = (col.red(), col.green(), col.blue())
        self._update_color_swatches()
        self._commit_cfg_change()

    def _on_button_combo_changed(self, slot_idx: int) -> None:
        if self._loading_ui:
            return
        act = str(self._btn_combos[slot_idx].currentData() or "")
        if not act or act == "custom":
            return
        triplet = action_to_button_triplet(act, slot_idx)
        cand_buttons = list(self._cfg.buttons)
        cand_buttons[slot_idx] = triplet
        if not has_left_click(cand_buttons):
            prev_act = button_triplet_to_action(self._cfg.buttons[slot_idx])
            combo = self._btn_combos[slot_idx]
            self._loading_ui = True
            try:
                p_idx = combo.findData(prev_act)
                combo.setCurrentIndex(p_idx if p_idx >= 0 else combo.count() - 1)
            finally:
                self._loading_ui = False
            self._detail_lbl.setText("Bloqueado por seguridad: al menos un botón debe permanecer como Clic izquierdo.")
            QMessageBox.warning(
                self,
                "Seguridad de botones (X8 SE)",
                "Al menos un botón del ratón debe mantenerse asignado a \"Clic izquierdo\".",
            )
            return
        self._cfg.buttons[slot_idx] = triplet
        self._commit_cfg_change()
