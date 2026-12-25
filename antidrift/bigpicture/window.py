"""Fullscreen macOS Tahoe Liquid Glass Big Picture Mode for Anti-Drift Studio."""

from __future__ import annotations

import os
import subprocess
import time
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import (
    QEasingCurve,
    QPoint,
    QPropertyAnimation,
    QSize,
    Qt,
    QTimer,
    QUrl,
    Signal,
)
from PySide6.QtGui import QColor, QDesktopServices, QFont, QIcon, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import theme
from ..audio.eq_backend import (
    get_active_sink_info,
    set_sink_mute,
    set_sink_volume_and_balance,
)
from ..b7rl.b7rl_backend import get_b7rl_status
from ..clips.sound_fx import SOUND_PROFILES, set_sound_profile
from ..evdev_reader import ControllerState
from ..mangohud.mh_config import MANGOHUD_PRESETS
from ..widgets.controller_widget import ControllerWidget
from .game_library import (
    BigPicturePrefs,
    GameEntry,
    discover_games,
    launch_game,
    load_big_picture_prefs,
    record_game_launched,
    save_big_picture_prefs,
)
from .widgets import (
    GlassControlTile,
    GlassGameCard,
    GlassSurface,
    LiquidGlassBackdrop,
    TahoePillTabs,
)

try:
    from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
    from PySide6.QtMultimediaWidgets import QVideoWidget

    _MULTIMEDIA_AVAILABLE = True
except Exception:
    QAudioOutput = None  # type: ignore[assignment,misc]
    QMediaPlayer = None  # type: ignore[assignment,misc]
    QVideoWidget = None  # type: ignore[assignment,misc]
    _MULTIMEDIA_AVAILABLE = False


class _AddGameDialog(QDialog):
    """Compact Liquid Glass modal to register a custom game or script."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Agregar juego a Big Picture")
        self.setMinimumWidth(460)
        self.setStyleSheet(
            "QDialog { background: #141416; color: #F4F4F6; }"
            "QLabel { color: #E4E4E7; font-size: 13px; }"
            "QLineEdit { background: rgba(255,255,255,0.08); border: 1px solid rgba(255,255,255,0.20); "
            "border-radius: 10px; padding: 8px 10px; color: #FFFFFF; }"
            "QPushButton { background: rgba(255,255,255,0.10); border: 1px solid rgba(255,255,255,0.20); "
            "border-radius: 10px; padding: 7px 14px; color: #F4F4F6; font-weight: 600; }"
            "QPushButton:hover { background: rgba(255,255,255,0.18); }"
        )
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)

        lay.addWidget(QLabel("Nombre del juego:"))
        self.title_edit = QLineEdit()
        self.title_edit.setPlaceholderText("Ej. Rocket League, Forza Horizon, Emulador...")
        lay.addWidget(self.title_edit)

        lay.addWidget(QLabel("Ejecutable o comando de lanzamiento:"))
        cmd_row = QHBoxLayout()
        self.cmd_edit = QLineEdit()
        self.cmd_edit.setPlaceholderText("Ej. /ruta/al/juego.sh o steam steam://rungameid/...")
        cmd_row.addWidget(self.cmd_edit, 1)
        btn_browse_cmd = QPushButton("Buscar...")
        btn_browse_cmd.clicked.connect(self._browse_exec)
        cmd_row.addWidget(btn_browse_cmd)
        lay.addLayout(cmd_row)

        lay.addWidget(QLabel("Portada / Imagen (opcional):"))
        cov_row = QHBoxLayout()
        self.cover_edit = QLineEdit()
        self.cover_edit.setPlaceholderText("PNG/JPG opcional para la tarjeta")
        cov_row.addWidget(self.cover_edit, 1)
        btn_browse_cov = QPushButton("Imagen...")
        btn_browse_cov.clicked.connect(self._browse_cover)
        cov_row.addWidget(btn_browse_cov)
        lay.addLayout(cov_row)

        btns = QHBoxLayout()
        btns.addStretch(1)
        btn_cancel = QPushButton("Cancelar")
        btn_cancel.clicked.connect(self.reject)
        btns.addWidget(btn_cancel)
        btn_ok = QPushButton("Agregar juego")
        btn_ok.setStyleSheet(
            "QPushButton { background: #F4F4F6; border: 1px solid rgba(255,255,255,0.65); "
            "border-radius: 10px; padding: 7px 16px; color: #141416; font-weight: 700; }"
            "QPushButton:hover { background: #FFFFFF; }"
        )
        btn_ok.clicked.connect(self._accept_if_valid)
        btns.addWidget(btn_ok)
        lay.addLayout(btns)

    def _browse_exec(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Seleccionar ejecutable o script", str(Path.home())
        )
        if path:
            self.cmd_edit.setText(f'"{path}"' if " " in path else path)
            if not self.title_edit.text().strip():
                self.title_edit.setText(Path(path).stem.replace("_", " ").title())

    def _browse_cover(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Seleccionar portada", str(Path.home()), "Imágenes (*.png *.jpg *.jpeg *.webp)"
        )
        if path:
            self.cover_edit.setText(path)

    def _accept_if_valid(self) -> None:
        if not self.title_edit.text().strip() or not self.cmd_edit.text().strip():
            QMessageBox.warning(self, "Datos incompletos", "Escribe el nombre y comando del juego.")
            return
        self.accept()


class BigPictureWindow(QWidget):
    """Fullscreen Liquid Glass Big Picture Console UI integrated with MainWindow."""

    closed = Signal()

    _TAB_NAMES = ["Juegos", "Mando y Drift", "Clips", "Audio y HUD", "Ajustes"]
    _EQ_QUICK = [
        ("Plano (Neutro)", "Plano"),
        ("Gaming / Pasos FPS", "Pasos FPS"),
        ("Motores / Racing", "Motores"),
        ("Graves Potentes", "Graves+"),
        ("Voces y Discord", "Voces"),
        ("Música (V-Shape)", "Música"),
        ("Modo Nocturno", "Nocturno"),
    ]

    def __init__(self, main_window, parent=None) -> None:
        super().__init__(parent)
        self._main = main_window
        self._prefs: BigPicturePrefs = load_big_picture_prefs()
        self._games: list[GameEntry] = []
        self._filtered_games: list[GameEntry] = []
        self._cards: dict[str, GlassGameCard] = {}
        self._selected_game_id: str = ""
        self._active_filter: str = "all"
        self._grid_cols: int = 5
        self._drawer_open: bool = False
        self._syncing: bool = False
        self._toast_timer = QTimer(self)
        self._toast_timer.setSingleShot(True)
        self._toast_timer.timeout.connect(self._hide_toast)

        # Edge-triggered gamepad state for smooth in-UI console navigation (ONLY when visible)
        self._prev_pad_buttons: set[str] = set()
        self._prev_pad_dir: tuple[int, int] = (0, 0)
        self._last_nav_ts: float = 0.0

        self.setWindowTitle("Anti-Drift Studio · Big Picture")
        self.setWindowFlags(Qt.Window | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setMinimumSize(1024, 640)

        self._backdrop = LiquidGlassBackdrop(self)
        self._backdrop.set_transparent_mode(self._prefs.glass_mode == "transparent")

        self._build_ui()
        self._build_control_center_drawer()
        self._apply_qss()
        theme.on_change(lambda _pal: self._apply_qss())

        self._clock_timer = QTimer(self)
        self._clock_timer.setInterval(15000)
        self._clock_timer.timeout.connect(self._update_clock)

        self._sync_timer = QTimer(self)
        self._sync_timer.setInterval(1500)
        self._sync_timer.timeout.connect(self._sync_live_statuses)

        # Keyboard shortcuts for fast desk navigation
        QShortcut(QKeySequence(Qt.Key_Escape), self, activated=self._on_escape_pressed)
        QShortcut(QKeySequence(Qt.Key_Return), self, activated=self._on_activate_selected)
        QShortcut(QKeySequence(Qt.Key_Left), self, activated=lambda: self._move_grid_selection(-1, 0))
        QShortcut(QKeySequence(Qt.Key_Right), self, activated=lambda: self._move_grid_selection(1, 0))
        QShortcut(QKeySequence(Qt.Key_Up), self, activated=lambda: self._move_grid_selection(0, -1))
        QShortcut(QKeySequence(Qt.Key_Down), self, activated=lambda: self._move_grid_selection(0, 1))

        self._opacity_anim = QPropertyAnimation(self, b"windowOpacity", self)
        self._opacity_anim.setDuration(220)
        self._opacity_anim.setEasingCurve(QEasingCurve.OutCubic)

    # ------------------------------------------------------------------ UI Build
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 18, 24, 16)
        root.setSpacing(14)

        # Top Floating Tahoe Bar
        top_bar = GlassSurface(radius=22, tint_alpha=156)
        top_bar.setFixedHeight(62)
        tb_lay = QHBoxLayout(top_bar)
        tb_lay.setContentsMargins(14, 8, 14, 8)
        tb_lay.setSpacing(8)

        brand = QLabel("✦ Big Picture")
        brand.setStyleSheet("font-size: 15px; font-weight: 800; color: #FFFFFF; letter-spacing: 0.2px;")
        tb_lay.addWidget(brand)

        self._bp_protect_btn = QPushButton("🛡 ...")
        self._bp_protect_btn.setObjectName("GlassPill")
        self._bp_protect_btn.setCursor(Qt.PointingHandCursor)
        self._bp_protect_btn.clicked.connect(self._on_toggle_protection_clicked)
        tb_lay.addWidget(self._bp_protect_btn)

        tb_lay.addStretch(1)

        self._tabs = TahoePillTabs(self._TAB_NAMES)
        self._tabs.currentChanged.connect(self._on_tab_changed)
        tb_lay.addWidget(self._tabs)

        tb_lay.addStretch(1)

        self._pad_pill = QLabel("Sin mando")
        self._pad_pill.setObjectName("StatusChip")
        self._pad_pill.setStyleSheet("font-size: 12px; color: rgba(228,228,231,0.85); padding: 0 4px;")
        tb_lay.addWidget(self._pad_pill)

        self._clock_lbl = QLabel("")
        self._clock_lbl.setStyleSheet("font-size: 13px; font-weight: 700; color: rgba(255,255,255,0.88);")
        tb_lay.addWidget(self._clock_lbl)

        self._cc_btn = QPushButton("Centro")
        self._cc_btn.setObjectName("GlassPill")
        self._cc_btn.setToolTip("Abrir Centro de Control rápido")
        self._cc_btn.setCursor(Qt.PointingHandCursor)
        self._cc_btn.clicked.connect(self.toggle_control_center)
        tb_lay.addWidget(self._cc_btn)

        self._exit_btn = QPushButton("Salir")
        self._exit_btn.setObjectName("DangerGlassPill")
        self._exit_btn.setCursor(Qt.PointingHandCursor)
        self._exit_btn.clicked.connect(self.close_big_picture)
        tb_lay.addWidget(self._exit_btn)

        root.addWidget(top_bar)

        # Main Pages
        self._stack = QStackedWidget()
        self._stack.addWidget(self._build_games_page())
        self._stack.addWidget(self._build_controller_page())
        self._stack.addWidget(self._build_clips_page())
        self._stack.addWidget(self._build_audio_hud_page())
        self._stack.addWidget(self._build_settings_page())
        root.addWidget(self._stack, 1)

        # Bottom Console Hints Bar
        hints = GlassSurface(radius=16, tint_alpha=120)
        hints.setFixedHeight(36)
        h_lay = QHBoxLayout(hints)
        h_lay.setContentsMargins(14, 4, 14, 4)
        h_lay.setSpacing(12)
        self._hint_lbl = QLabel(
            "D-Pad: Navegar  ·  A / Enter: Jugar  ·  LB / RB: Pestañas  ·  MENU: Centro  ·  B / Esc: Salir"
        )
        self._hint_lbl.setStyleSheet("font-size: 12px; color: rgba(212,212,216,0.78); font-weight: 500;")
        self._hint_lbl.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        h_lay.addWidget(self._hint_lbl, 1)
        self._active_prof_hint = QLabel("Perfil: Estándar")
        self._active_prof_hint.setStyleSheet("font-size: 12px; color: #F4F4F6; font-weight: 700;")
        h_lay.addWidget(self._active_prof_hint)
        root.addWidget(hints)

        # Floating Toast inside Big Picture
        self._toast = GlassSurface(radius=18, tint_alpha=215, highlight=True, parent=self)
        t_lay = QHBoxLayout(self._toast)
        t_lay.setContentsMargins(18, 10, 18, 10)
        self._toast_lbl = QLabel("")
        self._toast_lbl.setStyleSheet("font-size: 13px; font-weight: 700; color: #FFFFFF;")
        t_lay.addWidget(self._toast_lbl)
        self._toast.hide()

    # -------------------------------------------------------------- Tab 0: Games
    def _build_games_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        # Hero Card
        hero = GlassSurface(radius=24, tint_alpha=145, highlight=True)
        hero.setFixedHeight(196)
        h_lay = QHBoxLayout(hero)
        h_lay.setContentsMargins(20, 16, 20, 16)
        h_lay.setSpacing(20)

        self._hero_art = QLabel("🎮")
        self._hero_art.setFixedSize(260, 160)
        self._hero_art.setAlignment(Qt.AlignCenter)
        self._hero_art.setStyleSheet(
            "background: rgba(255,255,255,0.07); border: 1px solid rgba(255,255,255,0.18); "
            "border-radius: 16px; font-size: 46px;"
        )
        h_lay.addWidget(self._hero_art)

        info_col = QVBoxLayout()
        info_col.setSpacing(6)
        self._hero_badge = QLabel("BIBLIOTECA GAMING")
        self._hero_badge.setStyleSheet("font-size: 11px; font-weight: 800; color: rgba(244,244,246,0.72); letter-spacing: 1px;")
        info_col.addWidget(self._hero_badge)

        self._hero_title = QLabel("Selecciona un juego")
        self._hero_title.setStyleSheet("font-size: 26px; font-weight: 800; color: #FFFFFF;")
        info_col.addWidget(self._hero_title)

        self._hero_meta = QLabel("Aplica automáticamente su perfil Anti-Drift y lanza al instante.")
        self._hero_meta.setStyleSheet("font-size: 13px; color: rgba(228,228,231,0.78);")
        self._hero_meta.setWordWrap(True)
        info_col.addWidget(self._hero_meta)
        info_col.addStretch(1)

        ctrl_row = QHBoxLayout()
        ctrl_row.setSpacing(8)
        prof_lbl = QLabel("Perfil:")
        prof_lbl.setStyleSheet("font-size: 13px; font-weight: 600; color: rgba(228,228,231,0.9);")
        ctrl_row.addWidget(prof_lbl)
        self._hero_prof_combo = QComboBox()
        self._hero_prof_combo.setMinimumWidth(145)
        self._hero_prof_combo.setMaximumWidth(210)
        self._hero_prof_combo.currentIndexChanged.connect(self._on_game_profile_changed)
        ctrl_row.addWidget(self._hero_prof_combo)

        self._hero_mh_btn = QPushButton("HUD: OFF")
        self._hero_mh_btn.setObjectName("GlassPill")
        self._hero_mh_btn.setCheckable(True)
        self._hero_mh_btn.toggled.connect(self._on_game_mangohud_toggled)
        ctrl_row.addWidget(self._hero_mh_btn)

        self._hero_fav_btn = QPushButton("☆ Fav")
        self._hero_fav_btn.setObjectName("GlassPill")
        self._hero_fav_btn.setCheckable(True)
        self._hero_fav_btn.clicked.connect(self._on_toggle_selected_favorite)
        ctrl_row.addWidget(self._hero_fav_btn)

        self._hero_remove_btn = QPushButton("Quitar")
        self._hero_remove_btn.setObjectName("GlassPill")
        self._hero_remove_btn.setVisible(False)
        self._hero_remove_btn.clicked.connect(self._on_remove_custom_game)
        ctrl_row.addWidget(self._hero_remove_btn)
        ctrl_row.addStretch(1)
        info_col.addLayout(ctrl_row)
        h_lay.addLayout(info_col, 1)

        play_col = QVBoxLayout()
        play_col.addStretch(1)
        self._hero_play_btn = QPushButton("▶  JUGAR AHORA")
        self._hero_play_btn.setObjectName("PrimaryGlassBtn")
        self._hero_play_btn.setMinimumSize(176, 52)
        self._hero_play_btn.setCursor(Qt.PointingHandCursor)
        self._hero_play_btn.clicked.connect(self._on_launch_selected_game)
        play_col.addWidget(self._hero_play_btn)
        play_col.addStretch(1)
        h_lay.addLayout(play_col)

        lay.addWidget(hero)

        # Filter + Search Strip
        filt_bar = GlassSurface(radius=16, tint_alpha=125)
        filt_bar.setFixedHeight(50)
        fl = QHBoxLayout(filt_bar)
        fl.setContentsMargins(12, 6, 12, 6)
        fl.setSpacing(6)

        self._filter_btns: dict[str, QPushButton] = {}
        for fkey, flbl in (
            ("all", "Todos"),
            ("fav", "★ Favs"),
            ("steam", "Steam"),
            ("heroic", "Heroic"),
            ("other", "Otros"),
        ):
            b = QPushButton(flbl)
            b.setObjectName("FilterPill")
            b.setCheckable(True)
            b.setChecked(fkey == "all")
            b.clicked.connect(lambda _=False, k=fkey: self._set_game_filter(k))
            fl.addWidget(b)
            self._filter_btns[fkey] = b

        fl.addStretch(1)

        self._search_edit = QLineEdit()
        self._search_edit.setPlaceholderText("Buscar juego...")
        self._search_edit.setMinimumWidth(130)
        self._search_edit.setMaximumWidth(210)
        self._search_edit.textChanged.connect(self._rebuild_game_grid)
        fl.addWidget(self._search_edit)

        btn_add = QPushButton("+ Juego")
        btn_add.setObjectName("GlassPill")
        btn_add.clicked.connect(self._on_add_custom_game)
        fl.addWidget(btn_add)

        btn_rescan = QPushButton("↻")
        btn_rescan.setObjectName("GlassPill")
        btn_rescan.setToolTip("Re-escanear juegos instalados")
        btn_rescan.clicked.connect(self._refresh_games_library)
        fl.addWidget(btn_rescan)

        lay.addWidget(filt_bar)

        # Scrollable Games Grid
        self._games_scroll = QScrollArea()
        self._games_scroll.setWidgetResizable(True)
        self._games_scroll.setFrameShape(QFrame.NoFrame)
        self._games_scroll.setAttribute(Qt.WA_TranslucentBackground, True)
        self._games_scroll.viewport().setAttribute(Qt.WA_TranslucentBackground, True)

        self._games_grid_host = QWidget()
        self._games_grid_host.setAttribute(Qt.WA_TranslucentBackground, True)
        self._games_grid = QGridLayout(self._games_grid_host)
        self._games_grid.setContentsMargins(4, 4, 4, 12)
        self._games_grid.setSpacing(14)
        self._games_grid.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self._games_scroll.setWidget(self._games_grid_host)
        lay.addWidget(self._games_scroll, 1)
        return page

    # ------------------------------------------------------- Tab 1: Controller
    def _build_controller_page(self) -> QWidget:
        page = QWidget()
        lay = QHBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)

        # Left Live Controller Visual
        left = GlassSurface(radius=22, tint_alpha=145)
        l_lay = QVBoxLayout(left)
        l_lay.setContentsMargins(18, 16, 18, 16)
        l_lay.setSpacing(10)

        top_r = QHBoxLayout()
        lbl = QLabel("Mando en tiempo real")
        lbl.setStyleSheet("font-size: 16px; font-weight: 800; color: #FFFFFF;")
        top_r.addWidget(lbl)
        top_r.addStretch(1)
        self._bp_sim_btn = QPushButton("Probar (Simulador)")
        self._bp_sim_btn.setObjectName("GlassPill")
        self._bp_sim_btn.setCheckable(True)
        self._bp_sim_btn.toggled.connect(self._on_bp_sim_toggled)
        top_r.addWidget(self._bp_sim_btn)
        l_lay.addLayout(top_r)

        self._bp_ctrl_widget = ControllerWidget()
        self._bp_ctrl_widget.simulated_state_changed.connect(self._on_bp_sim_state)
        l_lay.addWidget(self._bp_ctrl_widget, 1)

        self._bp_pad_stats = QLabel("Mueve los sticks o pulsa botones para probar la respuesta.")
        self._bp_pad_stats.setAlignment(Qt.AlignCenter)
        self._bp_pad_stats.setStyleSheet("font-size: 12px; color: rgba(228,228,231,0.80);")
        l_lay.addWidget(self._bp_pad_stats)

        act_r = QHBoxLayout()
        btn_cal = QPushButton("Calibrar Centro")
        btn_cal.setObjectName("GlassPill")
        btn_cal.clicked.connect(self._on_bp_calibrate)
        act_r.addWidget(btn_cal)

        btn_circ = QPushButton("Test Circularidad")
        btn_circ.setObjectName("GlassPill")
        btn_circ.clicked.connect(self._main._on_open_circularity_test)
        act_r.addWidget(btn_circ)
        l_lay.addLayout(act_r)

        lay.addWidget(left, 5)

        # Right Quick Profiles + Drift Tuning
        right = GlassSurface(radius=22, tint_alpha=145)
        r_lay = QVBoxLayout(right)
        r_lay.setContentsMargins(20, 18, 20, 18)
        r_lay.setSpacing(12)

        r_lay.addWidget(self._section_label("Perfiles rápidos"))
        self._bp_prof_wrap = QWidget()
        self._bp_prof_grid = QGridLayout(self._bp_prof_wrap)
        self._bp_prof_grid.setContentsMargins(0, 0, 0, 0)
        self._bp_prof_grid.setSpacing(8)
        r_lay.addWidget(self._bp_prof_wrap)

        r_lay.addWidget(self._section_label("Ajuste fino en vivo"))

        self._dz_l_slider, self._dz_l_val = self._add_slider_row(
            r_lay, "Deadzone Stick Izq.", 0, 45, 12, self._on_bp_tuning_changed, suffix="%"
        )
        self._dz_r_slider, self._dz_r_val = self._add_slider_row(
            r_lay, "Deadzone Stick Der.", 0, 45, 12, self._on_bp_tuning_changed, suffix="%"
        )
        self._curve_slider, self._curve_val = self._add_slider_row(
            r_lay, "Curva de respuesta", 50, 180, 100, self._on_bp_tuning_changed, scale=0.01
        )
        self._rumble_slider, self._rumble_val = self._add_slider_row(
            r_lay, "Fuerza vibración", 0, 100, 100, self._on_bp_tuning_changed, suffix="%"
        )

        tiles_grid = QGridLayout()
        tiles_grid.setSpacing(10)
        self._tile_low_lat = GlassControlTile("Baja Latencia", "200 Hz", "⚡")
        self._tile_low_lat.toggled.connect(self._on_bp_tuning_changed)
        tiles_grid.addWidget(self._tile_low_lat, 0, 0)

        self._tile_hair = GlassControlTile("Hair Trigger", "Gatillos 0ms", "🎯")
        self._tile_hair.toggled.connect(self._on_bp_tuning_changed)
        tiles_grid.addWidget(self._tile_hair, 0, 1)

        self._tile_nintendo = GlassControlTile("Swap Nintendo", "A↔B / X↔Y", "🎮")
        self._tile_nintendo.toggled.connect(self._on_bp_tuning_changed)
        tiles_grid.addWidget(self._tile_nintendo, 1, 0)
        r_lay.addLayout(tiles_grid)

        r_lay.addStretch(1)

        btn_apply = QPushButton("✓  Guardar y Aplicar al Mando")
        btn_apply.setObjectName("PrimaryGlassBtn")
        btn_apply.setMinimumHeight(46)
        btn_apply.clicked.connect(self._on_bp_save_controller)
        r_lay.addWidget(btn_apply)

        lay.addWidget(right, 6)
        return page

    # ------------------------------------------------------------ Tab 2: Clips
    def _build_clips_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        top = GlassSurface(radius=20, tint_alpha=145)
        top.setFixedHeight(78)
        tl = QHBoxLayout(top)
        tl.setContentsMargins(18, 12, 18, 12)
        tl.setSpacing(12)

        self._bp_clips_status = QLabel("Clips & Momentos · Cargando...")
        self._bp_clips_status.setStyleSheet("font-size: 15px; font-weight: 800; color: #FFFFFF;")
        tl.addWidget(self._bp_clips_status)
        tl.addStretch(1)

        btn_save = QPushButton("🎬  Guardar Clip Ahora")
        btn_save.setObjectName("PrimaryGlassBtn")
        btn_save.setMinimumHeight(44)
        btn_save.clicked.connect(self._on_bp_save_clip)
        tl.addWidget(btn_save)

        self._bp_clips_toggle_btn = QPushButton("Activar / Pausar Buffer")
        self._bp_clips_toggle_btn.setObjectName("GlassPill")
        self._bp_clips_toggle_btn.clicked.connect(self._on_bp_toggle_clips_buffer)
        tl.addWidget(self._bp_clips_toggle_btn)

        btn_folder = QPushButton("Abrir carpeta")
        btn_folder.setObjectName("GlassPill")
        btn_folder.clicked.connect(self._main._clips_tab._on_open_clips_dir)
        tl.addWidget(btn_folder)

        btn_refresh = QPushButton("↻")
        btn_refresh.setObjectName("GlassPill")
        btn_refresh.clicked.connect(self._refresh_clips_list)
        tl.addWidget(btn_refresh)
        lay.addWidget(top)

        body = QHBoxLayout()
        body.setSpacing(14)

        left = GlassSurface(radius=20, tint_alpha=140)
        ll = QVBoxLayout(left)
        ll.setContentsMargins(14, 14, 14, 14)
        ll.addWidget(self._section_label("Clips grabados recientes"))
        self._clips_list = QListWidget()
        self._clips_list.setStyleSheet(
            "QListWidget { background: transparent; border: none; color: #F4F4F6; font-size: 13px; }"
            "QListWidget::item { padding: 10px; border-radius: 10px; margin: 2px 0; }"
            "QListWidget::item:selected { background: rgba(255,255,255,0.20); border: 1px solid rgba(255,255,255,0.42); color: #FFFFFF; }"
            "QListWidget::item:hover { background: rgba(255,255,255,0.08); }"
        )
        self._clips_list.currentItemChanged.connect(self._on_bp_clip_selected)
        ll.addWidget(self._clips_list, 1)
        body.addWidget(left, 4)

        right = GlassSurface(radius=20, tint_alpha=140)
        rl = QVBoxLayout(right)
        rl.setContentsMargins(14, 14, 14, 14)
        rl.setSpacing(10)
        self._clip_title_lbl = QLabel("Selecciona un clip para reproducir")
        self._clip_title_lbl.setStyleSheet("font-size: 14px; font-weight: 700; color: #FFFFFF;")
        rl.addWidget(self._clip_title_lbl)

        self._bp_player = None
        self._bp_audio_out = None
        if _MULTIMEDIA_AVAILABLE and QVideoWidget is not None:
            self._bp_video = QVideoWidget()
            self._bp_video.setMinimumHeight(280)
            self._bp_audio_out = QAudioOutput(self)
            self._bp_audio_out.setVolume(0.85)
            self._bp_player = QMediaPlayer(self)
            self._bp_player.setAudioOutput(self._bp_audio_out)
            self._bp_player.setVideoOutput(self._bp_video)
            rl.addWidget(self._bp_video, 1)

            p_row = QHBoxLayout()
            self._bp_play_clip_btn = QPushButton("▶ Reproducir / Pausa")
            self._bp_play_clip_btn.setObjectName("GlassPill")
            self._bp_play_clip_btn.clicked.connect(self._on_bp_toggle_clip_play)
            p_row.addWidget(self._bp_play_clip_btn)

            btn_open_ext = QPushButton("Abrir en reproductor del sistema")
            btn_open_ext.setObjectName("GlassPill")
            btn_open_ext.clicked.connect(self._on_bp_open_clip_external)
            p_row.addWidget(btn_open_ext)
            p_row.addStretch(1)
            rl.addLayout(p_row)
        else:
            fallback = QLabel("Vista previa de video no disponible en este entorno.\nUsa 'Abrir carpeta' para ver tus clips.")
            fallback.setAlignment(Qt.AlignCenter)
            rl.addWidget(fallback, 1)

        body.addWidget(right, 6)
        lay.addLayout(body, 1)
        return page

    # ------------------------------------------------------- Tab 3: Audio/HUD
    def _build_audio_hud_page(self) -> QWidget:
        page = QWidget()
        lay = QHBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)

        # Left: Audio & Gaming EQ
        eq_card = GlassSurface(radius=22, tint_alpha=145)
        el = QVBoxLayout(eq_card)
        el.setContentsMargins(20, 18, 20, 18)
        el.setSpacing(12)
        el.addWidget(self._section_label("Audio del Sistema & Ecualizador Gaming"))

        self._bp_vol_slider, self._bp_vol_lbl = self._add_slider_row(
            el, "Volumen Maestro", 0, 150, 80, self._on_bp_volume_changed, suffix="%"
        )
        mute_row = QHBoxLayout()
        self._bp_mute_btn = QPushButton("Silenciar Audio")
        self._bp_mute_btn.setObjectName("GlassPill")
        self._bp_mute_btn.setCheckable(True)
        self._bp_mute_btn.clicked.connect(self._on_bp_mute_toggled)
        mute_row.addWidget(self._bp_mute_btn)

        self._bp_eq_active_lbl = QLabel("Preset actual: ...")
        self._bp_eq_active_lbl.setStyleSheet("color: #F4F4F6; font-weight: 700;")
        mute_row.addStretch(1)
        mute_row.addWidget(self._bp_eq_active_lbl)
        el.addLayout(mute_row)

        el.addWidget(self._section_label("Presets de Ecualizador (1 clic)"))
        preset_grid = QGridLayout()
        preset_grid.setSpacing(8)
        self._eq_preset_btns: dict[str, QPushButton] = {}
        for idx, (pname, short) in enumerate(self._EQ_QUICK):
            btn = QPushButton(short)
            btn.setObjectName("GlassPill")
            btn.setMinimumHeight(42)
            btn.clicked.connect(lambda _=False, n=pname: self._on_bp_eq_preset(n))
            preset_grid.addWidget(btn, idx // 2, idx % 2)
            self._eq_preset_btns[pname] = btn
        el.addLayout(preset_grid)
        el.addStretch(1)
        lay.addWidget(eq_card, 1)

        # Right: MangoHud + B7RL Rocket League HUD
        hud_col = QVBoxLayout()
        hud_col.setSpacing(14)

        mh_card = GlassSurface(radius=22, tint_alpha=145)
        ml = QVBoxLayout(mh_card)
        ml.setContentsMargins(20, 18, 20, 18)
        ml.setSpacing(10)
        ml.addWidget(self._section_label("MangoHud (Overlay FPS y Temperaturas)"))

        self._tile_mh_global = GlassControlTile("MangoHud Global", "Aplicar a tus juegos", "📊")
        self._tile_mh_global.toggled.connect(self._on_bp_mh_global_toggled)
        ml.addWidget(self._tile_mh_global)

        mh_presets = QHBoxLayout()
        mh_presets.setSpacing(8)
        for pkey in list(MANGOHUD_PRESETS.keys())[:4]:
            b = QPushButton(pkey)
            b.setObjectName("GlassPill")
            b.clicked.connect(lambda _=False, k=pkey: self._on_bp_mh_preset(k))
            mh_presets.addWidget(b)
        ml.addLayout(mh_presets)

        btn_mh_demo = QPushButton("Probar Demo MangoHud en ventana")
        btn_mh_demo.setObjectName("GlassPill")
        btn_mh_demo.clicked.connect(self._main._mangohud_tab._on_launch_demo)
        ml.addWidget(btn_mh_demo)
        hud_col.addWidget(mh_card)

        b7_card = GlassSurface(radius=22, tint_alpha=145)
        bl = QVBoxLayout(b7_card)
        bl.setContentsMargins(20, 18, 20, 18)
        bl.setSpacing(10)
        bl.addWidget(self._section_label("Rocket League In-Game HUD (B7RL)"))

        self._bp_b7_status = QLabel("Estado: Verificando...")
        self._bp_b7_status.setStyleSheet("font-size: 13px; color: rgba(228,228,231,0.88);")
        bl.addWidget(self._bp_b7_status)

        b7_row = QHBoxLayout()
        b7_row.setSpacing(10)
        self._bp_b7_toggle_btn = QPushButton("Iniciar / Detener Overlay")
        self._bp_b7_toggle_btn.setObjectName("PrimaryGlassBtn")
        self._bp_b7_toggle_btn.clicked.connect(self._on_bp_b7_toggle)
        b7_row.addWidget(self._bp_b7_toggle_btn)

        btn_b7_demo = QPushButton("Demo Scoreboard")
        btn_b7_demo.setObjectName("GlassPill")
        btn_b7_demo.clicked.connect(self._main._b7rl_tab._on_toggle_demo)
        b7_row.addWidget(btn_b7_demo)

        btn_b7_custom = QPushButton("Personalizador Localhost")
        btn_b7_custom.setObjectName("GlassPill")
        btn_b7_custom.clicked.connect(self._on_bp_open_b7_visor)
        b7_row.addWidget(btn_b7_custom)
        bl.addLayout(b7_row)
        hud_col.addWidget(b7_card)

        lay.addLayout(hud_col, 1)
        return page

    # --------------------------------------------------------- Tab 4: Settings
    def _build_settings_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)

        card = GlassSurface(radius=22, tint_alpha=145)
        cl = QVBoxLayout(card)
        cl.setContentsMargins(24, 20, 24, 20)
        cl.setSpacing(14)
        cl.addWidget(self._section_label("Preferencias de Big Picture y Estética Liquid Glass"))

        grid = QGridLayout()
        grid.setSpacing(12)

        self._tile_glass_mode = GlassControlTile(
            "Fondo Glass Transparente",
            "Deja ver tu escritorio detrás del Big Picture",
            "🪟",
        )
        self._tile_glass_mode.setChecked(self._prefs.glass_mode == "transparent")
        self._tile_glass_mode.toggled.connect(self._on_bp_glass_mode_toggled)
        grid.addWidget(self._tile_glass_mode, 0, 0)

        self._tile_auto_prot = GlassControlTile(
            "Auto-Activar Protección",
            "Activa Anti-Drift al pulsar Jugar",
            "🛡",
        )
        self._tile_auto_prot.setChecked(self._prefs.auto_activate_protection)
        self._tile_auto_prot.toggled.connect(self._on_bp_auto_prot_toggled)
        grid.addWidget(self._tile_auto_prot, 0, 1)

        self._tile_launch_min = GlassControlTile(
            "Minimizar al abrir juego",
            "Oculta Big Picture al lanzar un título",
            "🗕",
        )
        self._tile_launch_min.setChecked(self._prefs.launch_minimizes)
        self._tile_launch_min.toggled.connect(self._on_bp_launch_min_toggled)
        grid.addWidget(self._tile_launch_min, 1, 0)

        cl.addLayout(grid)

        row_theme = QHBoxLayout()
        row_theme.addWidget(QLabel("Paleta de color:"))
        self._bp_theme_combo = QComboBox()
        for tid, tlbl in theme.UI_THEME_OPTIONS:
            self._bp_theme_combo.addItem(tlbl, tid)
        cur_tidx = max(0, self._bp_theme_combo.findData(theme.current_id()))
        self._bp_theme_combo.setCurrentIndex(cur_tidx)
        self._bp_theme_combo.currentIndexChanged.connect(self._on_bp_theme_changed)
        row_theme.addWidget(self._bp_theme_combo, 1)

        row_theme.addSpacing(20)
        row_theme.addWidget(QLabel("Sonidos de sistema:"))
        self._bp_sound_combo = QComboBox()
        for sid, slbl in SOUND_PROFILES:
            self._bp_sound_combo.addItem(slbl, sid)
        cur_sidx = max(0, self._bp_sound_combo.findData(self._main._profile_store.sound_profile))
        self._bp_sound_combo.setCurrentIndex(cur_sidx)
        self._bp_sound_combo.currentIndexChanged.connect(self._on_bp_sound_changed)
        row_theme.addWidget(self._bp_sound_combo, 1)
        cl.addLayout(row_theme)

        note = GlassSurface(radius=14, tint_alpha=110)
        nl = QHBoxLayout(note)
        nl.setContentsMargins(14, 10, 14, 10)
        lbl_note = QLabel(
            "Activación configurada por botones de interfaz y bandeja del sistema. "
            "El botón Xbox / Guide del mando no abre Big Picture todavía (reservado para activación futura)."
        )
        lbl_note.setWordWrap(True)
        lbl_note.setStyleSheet("color: rgba(228,228,231,0.88); font-size: 13px;")
        nl.addWidget(lbl_note)
        cl.addWidget(note)

        cl.addStretch(1)

        bottom = QHBoxLayout()
        bottom.addStretch(1)
        btn_back = QPushButton("Volver al modo ventana clásico de Anti-Drift")
        btn_back.setObjectName("PrimaryGlassBtn")
        btn_back.setMinimumHeight(44)
        btn_back.clicked.connect(self.close_big_picture)
        bottom.addWidget(btn_back)
        cl.addLayout(bottom)

        lay.addWidget(card, 1)
        return page

    # ---------------------------------------------- Control Center Slide-Over
    def _build_control_center_drawer(self) -> None:
        self._drawer = GlassSurface(radius=24, tint_alpha=236, highlight=True, parent=self)
        self._drawer.setFixedWidth(360)
        dl = QVBoxLayout(self._drawer)
        dl.setContentsMargins(18, 18, 18, 18)
        dl.setSpacing(12)

        hdr = QHBoxLayout()
        t = QLabel("Centro de Control")
        t.setStyleSheet("font-size: 17px; font-weight: 800; color: #FFFFFF;")
        hdr.addWidget(t)
        hdr.addStretch(1)
        btn_x = QPushButton("✕")
        btn_x.setObjectName("GlassPill")
        btn_x.setFixedSize(34, 34)
        btn_x.clicked.connect(lambda: self.toggle_control_center(force=False))
        hdr.addWidget(btn_x)
        dl.addLayout(hdr)

        grid = QGridLayout()
        grid.setSpacing(10)
        self._cc_tile_prot = GlassControlTile("Protección", "Anti-Drift", "🛡")
        self._cc_tile_prot.clicked.connect(self._on_toggle_protection_clicked)
        grid.addWidget(self._cc_tile_prot, 0, 0)

        self._cc_tile_ll = GlassControlTile("200 Hz", "Baja latencia", "⚡")
        self._cc_tile_ll.toggled.connect(lambda on: self._tile_low_lat.setChecked(on))
        grid.addWidget(self._cc_tile_ll, 0, 1)

        self._cc_tile_mh = GlassControlTile("MangoHud", "HUD global", "📊")
        self._cc_tile_mh.toggled.connect(self._on_bp_mh_global_toggled)
        grid.addWidget(self._cc_tile_mh, 1, 0)

        self._cc_tile_glass = GlassControlTile("Glass", "Transparente", "🪟")
        self._cc_tile_glass.setChecked(self._prefs.glass_mode == "transparent")
        self._cc_tile_glass.toggled.connect(self._on_bp_glass_mode_toggled)
        grid.addWidget(self._cc_tile_glass, 1, 1)
        dl.addLayout(grid)

        self._cc_vol_slider, self._cc_vol_val = self._add_slider_row(
            dl, "Volumen", 0, 150, 80, self._on_bp_volume_changed, suffix="%"
        )

        dl.addWidget(self._section_label("Cambiar perfil al vuelo"))
        self._cc_prof_combo = QComboBox()
        self._cc_prof_combo.currentIndexChanged.connect(self._on_cc_profile_selected)
        dl.addWidget(self._cc_prof_combo)

        btn_clip = QPushButton("🎬  Guardar Clip Rápido")
        btn_clip.setObjectName("PrimaryGlassBtn")
        btn_clip.setMinimumHeight(42)
        btn_clip.clicked.connect(self._on_bp_save_clip)
        dl.addWidget(btn_clip)

        dl.addStretch(1)

        btn_exit = QPushButton("Salir de Big Picture")
        btn_exit.setObjectName("DangerGlassPill")
        btn_exit.setMinimumHeight(40)
        btn_exit.clicked.connect(self.close_big_picture)
        dl.addWidget(btn_exit)

        self._drawer.hide()
        self._drawer_anim = QPropertyAnimation(self._drawer, b"pos", self)
        self._drawer_anim.setDuration(240)
        self._drawer_anim.setEasingCurve(QEasingCurve.OutCubic)
        self._drawer_anim.finished.connect(self._on_drawer_anim_finished)

    # ------------------------------------------------------------- Open / Close
    def open_big_picture(self, tab_index: int = 0) -> None:
        """Show Big Picture Mode smoothly and sync state from MainWindow."""
        self._refresh_games_library()
        self._sync_from_main()
        self._update_clock()
        self._tabs.set_current_index(tab_index, animate=False)
        self._stack.setCurrentIndex(tab_index)
        self._backdrop.start_ambient()
        self._clock_timer.start()
        self._sync_timer.start()
        self.setWindowOpacity(0.0)
        self.showFullScreen()
        self.raise_()
        self.activateWindow()
        self._opacity_anim.stop()
        self._opacity_anim.setStartValue(0.0)
        self._opacity_anim.setEndValue(1.0)
        self._opacity_anim.start()
        QTimer.singleShot(50, self._recompute_grid_columns)

    def close_big_picture(self) -> None:
        """Close Big Picture cleanly and return focus to the desktop MainWindow."""
        self._backdrop.stop_ambient()
        self._clock_timer.stop()
        self._sync_timer.stop()
        if self._bp_player is not None:
            self._bp_player.stop()
        self.toggle_control_center(force=False)
        self.hide()
        self.closed.emit()

    def toggle_control_center(self, force: bool | None = None, animate: bool = True) -> None:
        want = (not self._drawer_open) if force is None else bool(force)
        if want == self._drawer_open and self._drawer.isVisible() == want:
            return
        self._drawer_open = want
        dh = max(420, self.height() - 148)
        self._drawer.setFixedHeight(dh)
        y = 92
        x_shown = self.width() - self._drawer.width() - 24
        x_hidden = self.width() + 18
        if want:
            self._drawer.show()
            self._drawer.raise_()
            self._drawer_anim.stop()
            if not animate:
                self._drawer.move(x_shown, y)
                return
            self._drawer.move(x_hidden, y)
            self._drawer_anim.setStartValue(QPoint(x_hidden, y))
            self._drawer_anim.setEndValue(QPoint(x_shown, y))
            self._drawer_anim.start()
        else:
            self._drawer_anim.stop()
            if not animate:
                self._drawer.move(x_hidden, y)
                self._drawer.hide()
                return
            self._drawer_anim.setStartValue(self._drawer.pos())
            self._drawer_anim.setEndValue(QPoint(x_hidden, y))
            self._drawer_anim.start()

    def _on_drawer_anim_finished(self) -> None:
        if not self._drawer_open:
            self._drawer.hide()

    # ------------------------------------------------------------ Data & Sync
    def _sync_from_main(self) -> None:
        self._syncing = True
        try:
            cfg = self._main._config
            # Protection pill
            prot_on = "Activo" in self._main._protect_btn.text() or self._main._protect_btn.objectName() == "ProtectToggleOn"
            self._bp_protect_btn.setText("🛡 ON" if prot_on else "🛡 OFF")
            self._bp_protect_btn.setProperty("activeState", prot_on)
            self._bp_protect_btn.style().unpolish(self._bp_protect_btn)
            self._bp_protect_btn.style().polish(self._bp_protect_btn)
            self._cc_tile_prot.setChecked(prot_on)
            self._cc_tile_prot.set_subtitle("Activa" if prot_on else "Pausada")

            # Profile selectors
            profs = list(self._main._profile_store.profiles)
            active_id = self._main._profile_store.active_id
            for combo in (self._hero_prof_combo, self._cc_prof_combo):
                combo.blockSignals(True)
                combo.clear()
                for p in profs:
                    combo.addItem(p.name, p.id)
                combo.blockSignals(False)

            cidx = self._cc_prof_combo.findData(active_id)
            if cidx >= 0:
                self._cc_prof_combo.blockSignals(True)
                self._cc_prof_combo.setCurrentIndex(cidx)
                self._cc_prof_combo.blockSignals(False)

            cur_prof = self._main._current_profile()
            self._active_prof_hint.setText(
                f"Perfil activo: {cur_prof.name if cur_prof else 'Estándar'}"
            )

            # Profile pills on Controller page
            while self._bp_prof_grid.count():
                it = self._bp_prof_grid.takeAt(0)
                if it.widget():
                    it.widget().deleteLater()
            for idx, p in enumerate(profs):
                b = QPushButton(p.name)
                b.setObjectName("PrimaryGlassBtn" if p.id == active_id else "GlassPill")
                b.setMinimumHeight(38)
                b.clicked.connect(lambda _=False, pid=p.id: self._on_bp_select_profile(pid))
                self._bp_prof_grid.addWidget(b, idx // 2, idx % 2)

            # Drift sliders
            self._dz_l_slider.setValue(round(cfg.dz_l * 100))
            self._dz_l_val.setText(f"{round(cfg.dz_l * 100)}%")
            self._dz_r_slider.setValue(round(cfg.dz_r * 100))
            self._dz_r_val.setText(f"{round(cfg.dz_r * 100)}%")
            self._curve_slider.setValue(round(cfg.response_curve * 100))
            self._curve_val.setText(f"{cfg.response_curve:.2f}")
            self._rumble_slider.setValue(int(cfg.rumble_gain))
            self._rumble_val.setText(f"{int(cfg.rumble_gain)}%")
            self._tile_low_lat.setChecked(cfg.low_latency)
            self._cc_tile_ll.setChecked(cfg.low_latency)
            self._tile_hair.setChecked(cfg.hair_trigger)
            self._tile_nintendo.setChecked(cfg.swap_nintendo)

            # Hero game refresh
            self._update_hero_card()
            self._sync_live_statuses()
        finally:
            self._syncing = False

    def _sync_live_statuses(self) -> None:
        if not self.isVisible():
            return
        # Audio volume
        try:
            sink = get_active_sink_info()
            if sink is not None and not self._bp_vol_slider.isSliderDown() and not self._cc_vol_slider.isSliderDown():
                self._syncing = True
                try:
                    self._bp_vol_slider.setValue(sink.volume_pct)
                    self._bp_vol_lbl.setText(f"{sink.volume_pct}%")
                    self._cc_vol_slider.setValue(sink.volume_pct)
                    self._cc_vol_val.setText(f"{sink.volume_pct}%")
                    self._bp_mute_btn.setChecked(sink.muted)
                    self._bp_mute_btn.setText("Audio Silenciado" if sink.muted else "Silenciar Audio")
                finally:
                    self._syncing = False
        except Exception:
            pass

        # EQ preset label
        try:
            eq_cfg = self._main._eq_tab._config
            self._bp_eq_active_lbl.setText(f"Preset actual: {eq_cfg.active_preset}")
        except Exception:
            pass

        # MangoHud global state
        try:
            mh_on = self._main._mangohud_tab._config.session_mode == "global"
            self._syncing = True
            self._tile_mh_global.setChecked(mh_on)
            self._cc_tile_mh.setChecked(mh_on)
            self._syncing = False
        except Exception:
            pass

        # B7RL status
        try:
            st = get_b7rl_status()
            txt = f"Overlay {'activo en localhost' if st.service_active else 'detenido'}"
            if st.binary_exists:
                txt += " · Binario instalado"
            else:
                txt += " · Requiere instalación en pestaña RL HUD"
            self._bp_b7_status.setText(txt)
        except Exception:
            pass

        # Clips status
        try:
            c_cfg = self._main._clips_tab._config
            self._bp_clips_status.setText(
                f"Clips & Momentos · Buffer {c_cfg.buffer_seconds}s · {c_cfg.fps} FPS"
            )
        except Exception:
            pass

    def _refresh_games_library(self) -> None:
        self._prefs = load_big_picture_prefs()
        profs = list(self._main._profile_store.profiles)
        self._games = discover_games(profiles=profs, prefs=self._prefs)
        if not self._selected_game_id and self._games:
            self._selected_game_id = self._games[0].id
        elif self._selected_game_id and not any(g.id == self._selected_game_id for g in self._games):
            self._selected_game_id = self._games[0].id if self._games else ""
        self._rebuild_game_grid()
        self._update_hero_card()

    def _set_game_filter(self, key: str) -> None:
        self._active_filter = key
        for k, b in self._filter_btns.items():
            b.setChecked(k == key)
        self._rebuild_game_grid()

    def _rebuild_game_grid(self) -> None:
        q = self._search_edit.text().strip().lower()
        filtered: list[GameEntry] = []
        for g in self._games:
            if q and q not in g.title.lower() and q not in g.platform.lower():
                continue
            if self._active_filter == "fav" and not g.favorite:
                continue
            if self._active_filter == "steam" and "steam" not in g.platform.lower():
                continue
            if self._active_filter == "heroic" and "heroic" not in g.platform.lower():
                continue
            if self._active_filter == "other" and ("steam" in g.platform.lower() or "heroic" in g.platform.lower()):
                continue
            filtered.append(g)

        self._filtered_games = filtered
        while self._games_grid.count():
            it = self._games_grid.takeAt(0)
            w = it.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        self._cards.clear()

        if not filtered:
            empty = QLabel("No se encontraron juegos con este filtro.\nUsa '+ Agregar juego' o '↻ Re-escanear'.")
            empty.setAlignment(Qt.AlignCenter)
            empty.setStyleSheet("color: rgba(228,228,231,0.75); font-size: 15px; padding: 40px;")
            self._games_grid.addWidget(empty, 0, 0)
            return

        if not any(g.id == self._selected_game_id for g in filtered):
            self._selected_game_id = filtered[0].id

        prof_names = {p.id: p.name for p in self._main._profile_store.profiles}
        cols = max(3, self._grid_cols)
        for idx, g in enumerate(filtered):
            card = GlassGameCard(g, profile_label=prof_names.get(g.profile_id, "Estándar"))
            card.set_selected(g.id == self._selected_game_id)
            card.clicked.connect(self._on_select_game)
            card.double_clicked.connect(self._on_double_click_game)
            self._games_grid.addWidget(card, idx // cols, idx % cols, Qt.AlignTop | Qt.AlignLeft)
            self._cards[g.id] = card

        self._games_grid_host.adjustSize()
        self._update_hero_card()

    def _selected_game(self) -> GameEntry | None:
        for g in self._games:
            if g.id == self._selected_game_id:
                return g
        return self._filtered_games[0] if self._filtered_games else None

    def _on_select_game(self, game_id: str) -> None:
        self._selected_game_id = game_id
        for gid, card in self._cards.items():
            card.set_selected(gid == game_id)
        self._update_hero_card()

    def _on_double_click_game(self, game_id: str) -> None:
        self._on_select_game(game_id)
        self._on_launch_selected_game()

    def _update_hero_card(self) -> None:
        g = self._selected_game()
        if g is None:
            self._hero_title.setText("Sin juegos detectados")
            self._hero_meta.setText("Agrega cualquier juego o launcher con '+ Agregar juego'.")
            self._hero_play_btn.setEnabled(False)
            self._hero_remove_btn.setVisible(False)
            return

        self._hero_play_btn.setEnabled(True)
        self._hero_badge.setText(f"{g.platform.upper()}  ·  {'FAVORITO ★' if g.favorite else 'LISTO PARA JUGAR'}")
        self._hero_title.setText(g.title)
        played_str = "Nunca jugado desde Studio"
        if g.last_played > 0:
            played_str = "Última sesión: " + datetime.fromtimestamp(g.last_played).strftime("%d/%m/%Y %H:%M")
        self._hero_meta.setText(f"{played_str}  ·  Comando: {g.launch_cmd}")

        art = g.hero_path or g.cover_path
        if art and Path(art).exists():
            pm = QPixmap(art)
            if not pm.isNull():
                scaled = pm.scaled(260, 160, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
                self._hero_art.setPixmap(scaled)
                self._hero_art.setText("")
            else:
                self._hero_art.setPixmap(QPixmap())
                self._hero_art.setText("🎮")
        else:
            self._hero_art.setPixmap(QPixmap())
            self._hero_art.setText("🎮")

        self._syncing = True
        try:
            idx = self._hero_prof_combo.findData(g.profile_id)
            if idx >= 0:
                self._hero_prof_combo.setCurrentIndex(idx)
            self._hero_mh_btn.setChecked(g.mangohud)
            self._hero_mh_btn.setText("HUD: ON" if g.mangohud else "HUD: OFF")
            self._hero_fav_btn.setChecked(g.favorite)
            self._hero_fav_btn.setText("★ Fav" if g.favorite else "☆ Fav")
            self._hero_remove_btn.setVisible(g.custom)
        finally:
            self._syncing = False

    # ------------------------------------------------------------ Game Actions
    def _on_game_profile_changed(self, _idx: int) -> None:
        if self._syncing:
            return
        g = self._selected_game()
        pid = str(self._hero_prof_combo.currentData() or "")
        if g is None or not pid:
            return
        g.profile_id = pid
        self._prefs.game_profiles[g.id] = pid
        save_big_picture_prefs(self._prefs)
        prof_names = {p.id: p.name for p in self._main._profile_store.profiles}
        if g.id in self._cards:
            self._cards[g.id].update_entry(g, prof_names.get(pid, "Estándar"))

    def _on_game_mangohud_toggled(self, checked: bool) -> None:
        if self._syncing:
            return
        g = self._selected_game()
        if g is None:
            return
        g.mangohud = bool(checked)
        self._hero_mh_btn.setText("HUD: ON" if checked else "HUD: OFF")
        self._prefs.game_mangohud[g.id] = bool(checked)
        save_big_picture_prefs(self._prefs)
        prof_names = {p.id: p.name for p in self._main._profile_store.profiles}
        if g.id in self._cards:
            self._cards[g.id].update_entry(g, prof_names.get(g.profile_id, "Estándar"))

    def _on_toggle_selected_favorite(self) -> None:
        g = self._selected_game()
        if g is None:
            return
        if g.id in self._prefs.favorites:
            self._prefs.favorites.remove(g.id)
            g.favorite = False
        else:
            self._prefs.favorites.append(g.id)
            g.favorite = True
        save_big_picture_prefs(self._prefs)
        self._refresh_games_library()

    def _on_add_custom_game(self) -> None:
        dlg = _AddGameDialog(self)
        if dlg.exec() != QDialog.Accepted:
            return
        title = dlg.title_edit.text().strip()
        cmd = dlg.cmd_edit.text().strip()
        cover = dlg.cover_edit.text().strip()
        gid = f"custom:{int(time.time())}_{abs(hash(title)) % 9999}"
        self._prefs.custom_games.append(
            {
                "id": gid,
                "title": title,
                "launch_cmd": cmd,
                "cover_path": cover,
                "platform": "Custom",
            }
        )
        save_big_picture_prefs(self._prefs)
        self._selected_game_id = gid
        self._refresh_games_library()
        self.show_toast(f"Agregado '{title}' a tu biblioteca")

    def _on_remove_custom_game(self) -> None:
        g = self._selected_game()
        if g is None or not g.custom:
            return
        self._prefs.custom_games = [
            cg for cg in self._prefs.custom_games if cg.get("id") != g.id
        ]
        save_big_picture_prefs(self._prefs)
        self._selected_game_id = ""
        self._refresh_games_library()
        self.show_toast(f"Eliminado '{g.title}'")

    def _on_launch_selected_game(self) -> None:
        g = self._selected_game()
        if g is None:
            return
        # 1. Switch active Anti-Drift profile for this game
        if g.profile_id:
            self._main._activate_profile_by_id(g.profile_id, apply_live=True)
            self._sync_from_main()
        # 2. Ensure protection ON if requested
        if self._prefs.auto_activate_protection:
            prot_on = self._main._protect_btn.objectName() == "ProtectToggleOn"
            if not prot_on:
                self._main._on_toggle_protection()
                self._sync_from_main()
        # 3. Launch game with optional MangoHud
        mh_cfg = getattr(self._main, "_mangohud_tab", None)
        ok, msg = launch_game(
            g,
            mh_cfg=mh_cfg._config if mh_cfg is not None else None,
            wrap_mangohud=g.mangohud,
        )
        if ok:
            record_game_launched(self._prefs, g.id)
            self.show_toast(msg)
            self._update_hero_card()
            if self._prefs.launch_minimizes:
                QTimer.singleShot(450, self.showMinimized)
        else:
            self.show_toast(msg)

    # ---------------------------------------------------- Controller Actions
    def feed_controller_state(self, state: ControllerState) -> None:
        """Update Big Picture live controller view and handle optional gamepad UI navigation."""
        if not self.isVisible():
            return

        if not self._bp_sim_btn.isChecked():
            self._bp_ctrl_widget.set_controller_state(state)

        # Update top-bar pad pill
        if state.mode in ("virtual", "direct"):
            name = state.physical_name or "Mando"
            if len(name) > 20:
                name = name[:17] + "..."
            bat = f" · {state.battery_pct}%" if state.battery_pct >= 0 else ""
            self._pad_pill.setText(f"🎮 {name}{bat} · {round(state.poll_hz)} Hz")
            self._bp_pad_stats.setText(
                f"Stick I ({state.raw_lx}, {state.raw_ly}) · Stick D ({state.raw_rx}, {state.raw_ry}) · {round(state.poll_hz)} Hz"
            )
        else:
            self._pad_pill.setText("Sin mando conectado")
            self._bp_pad_stats.setText("Conecta un mando o activa 'Probar (Simulador)'.")

        # In-UI navigation (only when Big Picture itself is open & active)
        if not self.isActiveWindow():
            return

        pressed = {k for k, v in (state.buttons or {}).items() if v}
        just_pressed = pressed - self._prev_pad_buttons
        self._prev_pad_buttons = pressed

        if "LB" in just_pressed:
            self._tabs.set_current_index((self._tabs.current_index() - 1) % len(self._TAB_NAMES))
        elif "RB" in just_pressed:
            self._tabs.set_current_index((self._tabs.current_index() + 1) % len(self._TAB_NAMES))
        elif "MENU" in just_pressed:
            self.toggle_control_center()
        elif "Y" in just_pressed and self._tabs.current_index() == 0:
            self._on_toggle_selected_favorite()
        elif "A" in just_pressed and self._tabs.current_index() == 0 and not self._drawer_open:
            self._on_launch_selected_game()
        elif "B" in just_pressed:
            if self._drawer_open:
                self.toggle_control_center(force=False)
            else:
                self.close_big_picture()

        # D-Pad or left stick grid navigation on Games tab
        dx = (-1 if state.dpad_x < 0 else (1 if state.dpad_x > 0 else 0))
        dy = (-1 if state.dpad_y < 0 else (1 if state.dpad_y > 0 else 0))
        if dx == 0 and dy == 0:
            if state.raw_lx < -18000:
                dx = -1
            elif state.raw_lx > 18000:
                dx = 1
            if state.raw_ly < -18000:
                dy = -1
            elif state.raw_ly > 18000:
                dy = 1

        now = time.monotonic()
        if (dx != 0 or dy != 0) and ((dx, dy) != self._prev_pad_dir or (now - self._last_nav_ts) > 0.22):
            self._last_nav_ts = now
            if self._tabs.current_index() == 0:
                self._move_grid_selection(dx, dy)
        self._prev_pad_dir = (dx, dy)

    def _on_bp_sim_toggled(self, enabled: bool) -> None:
        self._main._sim_btn.setChecked(enabled)
        self._bp_ctrl_widget.set_interactive(enabled)

    def _on_bp_sim_state(self, state: ControllerState) -> None:
        if self._bp_sim_btn.isChecked():
            self._bp_ctrl_widget.set_controller_state(state)

    def _on_bp_calibrate(self) -> None:
        self._main._on_start_auto_calibration()
        self.show_toast("Calibración de centro ejecutada")

    def _on_bp_select_profile(self, profile_id: str) -> None:
        self._main._activate_profile_by_id(profile_id, apply_live=True)
        self._sync_from_main()
        self.show_toast("Perfil aplicado en vivo")

    def _on_cc_profile_selected(self, _idx: int) -> None:
        if self._syncing:
            return
        pid = str(self._cc_prof_combo.currentData() or "")
        if pid:
            self._on_bp_select_profile(pid)

    def _on_bp_tuning_changed(self, *_args) -> None:
        if self._syncing:
            return
        self._dz_l_val.setText(f"{self._dz_l_slider.value()}%")
        self._dz_r_val.setText(f"{self._dz_r_slider.value()}%")
        self._curve_val.setText(f"{self._curve_slider.value() / 100.0:.2f}")
        self._rumble_val.setText(f"{self._rumble_slider.value()}%")

        cfg = replace(
            self._main._config,
            dz_l=self._dz_l_slider.value() / 100.0,
            dz_r=self._dz_r_slider.value() / 100.0,
            response_curve=self._curve_slider.value() / 100.0,
            rumble_gain=self._rumble_slider.value(),
            low_latency=self._tile_low_lat.isChecked(),
            hair_trigger=self._tile_hair.isChecked(),
            swap_nintendo=self._tile_nintendo.isChecked(),
        ).clamped()
        self._main._config = cfg
        self._main._apply_config_to_widgets(cfg)
        self._syncing = True
        self._cc_tile_ll.setChecked(cfg.low_latency)
        self._syncing = False

    def _on_bp_save_controller(self) -> None:
        self._main._on_save_and_apply()
        self.show_toast("Ajustes de mando guardados y aplicados")

    # ------------------------------------------------------- Clips / EQ / HUD
    def _refresh_clips_list(self) -> None:
        self._clips_list.clear()
        clips_dir = Path(self._main._clips_tab._config.output_dir).expanduser()
        if not clips_dir.exists():
            return
        files = sorted(
            [p for p in clips_dir.iterdir() if p.is_file() and p.suffix.lower() in (".mp4", ".mkv", ".webm")],
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        for f in files[:60]:
            mb = f.stat().st_size / (1024 * 1024)
            dt = datetime.fromtimestamp(f.stat().st_mtime).strftime("%d/%m %H:%M")
            it = QListWidgetItem(f"{f.name}\n{mb:.1f} MB · {dt}")
            it.setData(Qt.UserRole, str(f))
            self._clips_list.addItem(it)

    def _on_bp_clip_selected(self, current: QListWidgetItem | None, _prev) -> None:
        if current is None:
            return
        path = str(current.data(Qt.UserRole) or "")
        self._clip_title_lbl.setText(Path(path).name)
        if self._bp_player is not None and path and Path(path).exists():
            self._bp_player.setSource(QUrl.fromLocalFile(path))
            self._bp_player.play()

    def _on_bp_toggle_clip_play(self) -> None:
        if self._bp_player is None:
            return
        if self._bp_player.playbackState() == QMediaPlayer.PlayingState:
            self._bp_player.pause()
        else:
            self._bp_player.play()

    def _on_bp_open_clip_external(self) -> None:
        cur = self._clips_list.currentItem()
        if cur:
            p = str(cur.data(Qt.UserRole) or "")
            if p:
                QDesktopServices.openUrl(QUrl.fromLocalFile(p))

    def _on_bp_save_clip(self) -> None:
        self._main._clips_tab._trigger_save_clip("Big Picture")
        self.show_toast("Solicitud de guardar clip enviada")
        QTimer.singleShot(1400, self._refresh_clips_list)

    def _on_bp_toggle_clips_buffer(self) -> None:
        self._main._clips_tab._on_toggle_buffer()
        self.show_toast("Estado del buffer de clips actualizado")

    def _on_bp_volume_changed(self, val: int) -> None:
        if self._syncing:
            return
        self._syncing = True
        try:
            self._bp_vol_slider.setValue(val)
            self._cc_vol_slider.setValue(val)
            self._bp_vol_lbl.setText(f"{val}%")
            self._cc_vol_val.setText(f"{val}%")
        finally:
            self._syncing = False
        set_sink_volume_and_balance(val, 0.0)

    def _on_bp_mute_toggled(self, checked: bool) -> None:
        set_sink_mute(checked)
        self._bp_mute_btn.setText("Audio Silenciado" if checked else "Silenciar Audio")

    def _on_bp_eq_preset(self, preset_name: str) -> None:
        self._main._eq_tab._apply_preset_by_name(preset_name)
        self._bp_eq_active_lbl.setText(f"Preset actual: {preset_name}")
        self.show_toast(f"EQ: {preset_name}")

    def _on_bp_mh_global_toggled(self, checked: bool) -> None:
        if self._syncing:
            return
        self._main._mangohud_tab._on_master_toggled(checked)
        self._syncing = True
        self._tile_mh_global.setChecked(checked)
        self._cc_tile_mh.setChecked(checked)
        self._syncing = False
        self.show_toast("MangoHud Global: ON" if checked else "MangoHud Global: OFF")

    def _on_bp_mh_preset(self, preset_name: str) -> None:
        self._main._mangohud_tab._on_preset_clicked(preset_name)
        self.show_toast(f"MangoHud preset: {preset_name}")

    def _on_bp_b7_toggle(self) -> None:
        self._main._b7rl_tab._on_toggle_service()
        QTimer.singleShot(500, self._sync_live_statuses)
        self.show_toast("Overlay B7RL actualizado")

    def _on_bp_open_b7_visor(self) -> None:
        self.close_big_picture()
        self._main._main_tabs.setCurrentWidget(self._main._b7rl_tab)
        self._main.showNormal()
        self._main.raise_()

    # -------------------------------------------------------------- Settings
    def _on_bp_glass_mode_toggled(self, transparent: bool) -> None:
        if self._syncing:
            return
        self._prefs.glass_mode = "transparent" if transparent else "aurora"
        save_big_picture_prefs(self._prefs)
        self._backdrop.set_transparent_mode(transparent)
        self._syncing = True
        self._tile_glass_mode.setChecked(transparent)
        self._cc_tile_glass.setChecked(transparent)
        self._syncing = False

    def _on_bp_auto_prot_toggled(self, on: bool) -> None:
        self._prefs.auto_activate_protection = bool(on)
        save_big_picture_prefs(self._prefs)

    def _on_bp_launch_min_toggled(self, on: bool) -> None:
        self._prefs.launch_minimizes = bool(on)
        save_big_picture_prefs(self._prefs)

    def _on_bp_theme_changed(self, _idx: int) -> None:
        tid = str(self._bp_theme_combo.currentData() or "solid_dark")
        self._main._profile_store.ui_theme = tid
        theme.set_theme(tid)
        self._backdrop.update()

    def _on_bp_sound_changed(self, _idx: int) -> None:
        sid = str(self._bp_sound_combo.currentData() or "frutiger")
        self._main._profile_store.sound_profile = sid
        set_sound_profile(sid)

    def _on_toggle_protection_clicked(self) -> None:
        self._main._on_toggle_protection()
        self._sync_from_main()

    # ------------------------------------------------------------ Navigation
    def _on_tab_changed(self, idx: int) -> None:
        self._stack.setCurrentIndex(idx)
        if idx == 2:
            self._refresh_clips_list()
        elif idx in (1, 3):
            self._sync_live_statuses()

    def _on_escape_pressed(self) -> None:
        if self._drawer_open:
            self.toggle_control_center(force=False)
        else:
            self.close_big_picture()

    def _on_activate_selected(self) -> None:
        if self._tabs.current_index() == 0 and not self._search_edit.hasFocus():
            self._on_launch_selected_game()

    def _move_grid_selection(self, dx: int, dy: int) -> None:
        if self._tabs.current_index() != 0 or not self._filtered_games:
            return
        if self._search_edit.hasFocus():
            return
        ids = [g.id for g in self._filtered_games]
        try:
            cur = ids.index(self._selected_game_id)
        except ValueError:
            cur = 0
        cols = max(1, self._grid_cols)
        nxt = max(0, min(len(ids) - 1, cur + dx + dy * cols))
        if nxt != cur:
            self._on_select_game(ids[nxt])
            card = self._cards.get(ids[nxt])
            if card is not None:
                self._games_scroll.ensureWidgetVisible(card, 30, 30)

    # --------------------------------------------------------------- Helpers
    def _section_label(self, text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setStyleSheet("font-size: 14px; font-weight: 800; color: rgba(255,255,255,0.92);")
        return lbl

    def _add_slider_row(
        self,
        parent_lay: QVBoxLayout,
        label: str,
        lo: int,
        hi: int,
        val: int,
        slot,
        suffix: str = "",
        scale: float = 1.0,
    ) -> tuple[QSlider, QLabel]:
        row = QHBoxLayout()
        row.setSpacing(10)
        lbl = QLabel(label)
        lbl.setMinimumWidth(145)
        lbl.setStyleSheet("font-size: 13px; font-weight: 600; color: #E4E4E7;")
        row.addWidget(lbl)

        sl = QSlider(Qt.Horizontal)
        sl.setRange(lo, hi)
        sl.setValue(val)
        sl.valueChanged.connect(slot)
        row.addWidget(sl, 1)

        val_txt = f"{val * scale:.2f}" if scale != 1.0 else f"{val}{suffix}"
        v_lbl = QLabel(val_txt)
        v_lbl.setMinimumWidth(48)
        v_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        v_lbl.setStyleSheet("font-size: 13px; font-weight: 800; color: #F4F4F6;")
        row.addWidget(v_lbl)
        parent_lay.addLayout(row)
        return sl, v_lbl

    def _update_clock(self) -> None:
        self._clock_lbl.setText(datetime.now().strftime("%H:%M"))

    def show_toast(self, message: str, duration_ms: int = 2400) -> None:
        self._toast_lbl.setText(message)
        self._toast.adjustSize()
        tx = (self.width() - self._toast.width()) // 2
        self._toast.move(max(20, tx), 96)
        self._toast.show()
        self._toast.raise_()
        self._toast_timer.start(duration_ms)

    def _hide_toast(self) -> None:
        self._toast.hide()

    def _recompute_grid_columns(self) -> None:
        vw = max(400, self._games_scroll.viewport().width())
        new_cols = max(3, vw // 208)
        if new_cols != self._grid_cols:
            self._grid_cols = new_cols
            if self._games:
                self._rebuild_game_grid()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._backdrop.setGeometry(self.rect())
        if self._drawer_open:
            dh = max(420, self.height() - 148)
            self._drawer.setFixedHeight(dh)
            self._drawer.move(self.width() - self._drawer.width() - 24, 92)
        self._recompute_grid_columns()

    def _apply_qss(self) -> None:
        self.setStyleSheet(
            """
            QWidget {
                color: #F4F4F6;
                font-family: "SF Pro Text", "Inter", "Noto Sans", sans-serif;
            }
            QPushButton#GlassPill, QPushButton#FilterPill {
                background: rgba(255, 255, 255, 0.09);
                border: 1px solid rgba(255, 255, 255, 0.18);
                border-radius: 15px;
                padding: 7px 14px;
                font-size: 13px;
                font-weight: 600;
                color: #F4F4F6;
            }
            QPushButton#GlassPill:hover, QPushButton#FilterPill:hover {
                background: rgba(255, 255, 255, 0.17);
                border-color: rgba(255, 255, 255, 0.34);
            }
            QPushButton#GlassPill:checked, QPushButton#FilterPill:checked,
            QPushButton#GlassPill[activeState="true"] {
                background: #F4F4F6;
                border-color: rgba(255, 255, 255, 0.72);
                color: #141416;
                font-weight: 700;
            }
            QPushButton#PrimaryGlassBtn {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #FFFFFF, stop:1 #DFDFE4);
                border: 1px solid rgba(255, 255, 255, 0.75);
                border-radius: 18px;
                padding: 8px 18px;
                font-size: 14px;
                font-weight: 800;
                color: #141416;
            }
            QPushButton#PrimaryGlassBtn:hover {
                background: #FFFFFF;
                border-color: #FFFFFF;
            }
            QPushButton#DangerGlassPill {
                background: rgba(239, 68, 68, 0.24);
                border: 1px solid rgba(248, 113, 113, 0.50);
                border-radius: 15px;
                padding: 7px 14px;
                font-size: 13px;
                font-weight: 700;
                color: #FEE2E2;
            }
            QPushButton#DangerGlassPill:hover {
                background: rgba(239, 68, 68, 0.42);
            }
            QComboBox, QLineEdit {
                background: rgba(255, 255, 255, 0.08);
                border: 1px solid rgba(255, 255, 255, 0.20);
                border-radius: 12px;
                padding: 6px 12px;
                color: #F4F4F6;
                font-size: 13px;
                font-weight: 600;
            }
            QComboBox QAbstractItemView {
                background: #18181B;
                color: #F4F4F6;
                selection-background-color: rgba(255, 255, 255, 0.22);
                selection-color: #FFFFFF;
                border: 1px solid rgba(255, 255, 255, 0.18);
            }
            QSlider::groove:horizontal {
                height: 6px;
                border-radius: 3px;
                background: rgba(255, 255, 255, 0.16);
            }
            QSlider::sub-page:horizontal {
                background: #F4F4F6;
                border-radius: 3px;
            }
            QSlider::handle:horizontal {
                background: #FFFFFF;
                width: 16px;
                height: 16px;
                margin: -5px 0;
                border-radius: 8px;
                border: 1px solid rgba(0, 0, 0, 0.28);
            }
            QScrollBar:vertical {
                background: transparent;
                width: 8px;
            }
            QScrollBar::handle:vertical {
                background: rgba(255, 255, 255, 0.24);
                border-radius: 4px;
            }
            """
        )
