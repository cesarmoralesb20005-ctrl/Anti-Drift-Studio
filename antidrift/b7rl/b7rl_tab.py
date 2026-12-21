"""Embedded localhost QWebEngineView visor + service controls for B7RL Rocket League HUD."""

from __future__ import annotations

import os
import weakref
from pathlib import Path

from PySide6.QtCore import Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import theme
from .b7rl_backend import (
    B7rlStatus,
    configure_kde_kwin_for_overlay,
    configure_rocket_league_stats_ini,
    control_b7rl_service,
    get_b7rl_status,
    install_or_update_b7rl_overlay,
    launch_b7rl_demo,
    resolve_customizer_url,
    stop_b7rl_demo,
)
from .b7rl_config import (
    SCOREBOARD_BTN_OPTIONS,
    B7rlOverlayPrefs,
    load_b7rl_prefs,
    save_b7rl_prefs,
)

try:
    from PySide6.QtWebEngineCore import QWebEnginePage
    from PySide6.QtWebEngineWidgets import QWebEngineView

    _WEBENGINE_AVAILABLE = True
except Exception:
    QWebEnginePage = None  # type: ignore[assignment,misc]
    QWebEngineView = None  # type: ignore[assignment,misc]
    _WEBENGINE_AVAILABLE = False

_ZOOM_OPTIONS: tuple[tuple[float, str], ...] = (
    (0.80, "80%"),
    (0.90, "90%"),
    (1.00, "100%"),
    (1.10, "110%"),
)


class _B7rlInstallThread(QThread):
    """Background installer/compiler thread for b7rl-overlay."""

    log_line = Signal(str)
    finished_ok = Signal(bool, str)

    def __init__(self, prefs: B7rlOverlayPrefs, parent=None) -> None:
        super().__init__(parent)
        self._prefs = prefs

    def run(self) -> None:
        ok, msg = install_or_update_b7rl_overlay(
            log_cb=self.log_line.emit,
            prefs=self._prefs,
        )
        self.finished_ok.emit(ok, msg)


class B7rlTabWidget(QWidget):
    """Rocket League In-Game HUD (B7RL) daemon controls + embedded localhost visor."""

    def __init__(self, parent=None, *, enable_webview: bool = True) -> None:
        super().__init__(parent)
        self._prefs = load_b7rl_prefs()
        self._enable_webview = bool(enable_webview) and _WEBENGINE_AVAILABLE
        self._loading_ui = False
        self._install_thread: _B7rlInstallThread | None = None
        self._webview = None
        self._loaded_url: str = ""
        self._dl_connected = False

        self._wait_timer = QTimer(self)
        self._wait_timer.setInterval(300)
        self._wait_timer.timeout.connect(self._poll_customizer_ready)
        self._wait_attempts = 0

        self._build_ui()
        self._apply_prefs_to_widgets()
        self.refresh_status()

        self_ref = weakref.ref(self)
        theme.on_change(lambda _t: self_ref() and self_ref()._on_theme_changed())

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 6, 0, 0)
        lay.setSpacing(8)

        # ── Top Control Card ──
        svc_card = QFrame()
        svc_card.setObjectName("Card")
        svc_lay = QVBoxLayout(svc_card)
        svc_lay.setContentsMargins(12, 9, 12, 9)
        svc_lay.setSpacing(7)

        top_row = QHBoxLayout()
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        h_lbl = QLabel("Rocket League HUD In-Game (B7RL)")
        h_lbl.setObjectName("SectionTitle")
        sub_lbl = QLabel(
            "Overlay transparente sin BakkesMod ni inyección DLL (TAStatsAPI.ini) · "
            "Visor integrado directo del personalizador localhost."
        )
        sub_lbl.setObjectName("MutedNote")
        sub_lbl.setWordWrap(True)
        title_col.addWidget(h_lbl)
        title_col.addWidget(sub_lbl)
        top_row.addLayout(title_col, 1)

        self._conn_pill = QLabel("Sin conexión")
        self._conn_pill.setAlignment(Qt.AlignCenter)
        self._conn_pill.setFixedHeight(24)
        top_row.addWidget(self._conn_pill)
        svc_lay.addLayout(top_row)

        info_row = QHBoxLayout()
        info_row.setSpacing(12)
        self._bin_status_lbl = QLabel("Binario: comprobando...")
        self._bin_status_lbl.setObjectName("MutedNote")
        self._svc_status_lbl = QLabel("Servicio: comprobando...")
        self._svc_status_lbl.setObjectName("MutedNote")
        self._ini_status_lbl = QLabel("TAStatsAPI.ini: comprobando...")
        self._ini_status_lbl.setObjectName("MutedNote")
        info_row.addWidget(self._bin_status_lbl)
        info_row.addWidget(self._svc_status_lbl)
        info_row.addWidget(self._ini_status_lbl, 1)
        svc_lay.addLayout(info_row)

        ctrl_row = QHBoxLayout()
        ctrl_row.setSpacing(6)
        self._btn_toggle_svc = QPushButton("Iniciar Overlay")
        self._btn_toggle_svc.setObjectName("AccentBtn")
        self._btn_toggle_svc.clicked.connect(self._on_toggle_service)
        ctrl_row.addWidget(self._btn_toggle_svc)

        self._chk_autostart = QCheckBox("Auto-iniciar PC")
        self._chk_autostart.toggled.connect(self._on_toggle_autostart)
        ctrl_row.addWidget(self._chk_autostart)

        self._btn_demo = QPushButton("Probar Demo (--demo)")
        self._btn_demo.clicked.connect(self._on_toggle_demo)
        ctrl_row.addWidget(self._btn_demo)

        self._btn_config_ini = QPushButton("Configurar RL + KWin")
        self._btn_config_ini.clicked.connect(self._on_configure_rl_ini)
        ctrl_row.addWidget(self._btn_config_ini)

        self._btn_install = QPushButton("Instalar / Actualizar B7RL")
        self._btn_install.clicked.connect(self._on_install_b7rl)
        ctrl_row.addWidget(self._btn_install)
        ctrl_row.addStretch(1)
        svc_lay.addLayout(ctrl_row)

        visor_bar = QHBoxLayout()
        visor_bar.setSpacing(6)
        visor_bar.addWidget(QLabel("Scoreboard mando:"))
        self._sb_btn_combo = QComboBox()
        for val, text in SCOREBOARD_BTN_OPTIONS:
            self._sb_btn_combo.addItem(text, val)
        self._sb_btn_combo.currentIndexChanged.connect(self._on_scoreboard_btn_changed)
        visor_bar.addWidget(self._sb_btn_combo)

        visor_bar.addStretch(1)

        visor_bar.addWidget(QLabel("Zoom:"))
        self._zoom_combo = QComboBox()
        for z, label in _ZOOM_OPTIONS:
            self._zoom_combo.addItem(label, z)
        self._zoom_combo.setCurrentIndex(1)  # 90% fits 3 columns comfortably
        self._zoom_combo.currentIndexChanged.connect(self._on_zoom_changed)
        visor_bar.addWidget(self._zoom_combo)

        self._btn_reload = QPushButton("Recargar visor")
        self._btn_reload.clicked.connect(self._on_reload_visor)
        visor_bar.addWidget(self._btn_reload)

        self._btn_open_ext = QPushButton("Abrir en navegador")
        self._btn_open_ext.clicked.connect(self._on_open_external)
        visor_bar.addWidget(self._btn_open_ext)
        svc_lay.addLayout(visor_bar)

        self._install_log_lbl = QLabel("")
        self._install_log_lbl.setObjectName("MutedNote")
        self._install_log_lbl.setWordWrap(True)
        self._install_log_lbl.setVisible(False)
        svc_lay.addWidget(self._install_log_lbl)

        lay.addWidget(svc_card)

        # ── Main Visor Stack (Localhost WebView OR Standby Action Card) ──
        visor_frame = QFrame()
        visor_frame.setObjectName("Card")
        vf_lay = QVBoxLayout(visor_frame)
        vf_lay.setContentsMargins(4, 4, 4, 4)
        vf_lay.setSpacing(0)

        self._stack = QStackedWidget()
        self._stack.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

        # Page 0: Container for lazy-created QWebEngineView
        self._web_container = QWidget()
        self._web_lay = QVBoxLayout(self._web_container)
        self._web_lay.setContentsMargins(0, 0, 0, 0)
        self._web_lay.setSpacing(0)
        self._stack.addWidget(self._web_container)

        # Page 1: Standby / Launcher Card when localhost isn't up (or WebEngine unavailable)
        self._standby_page = QWidget()
        sb_lay = QVBoxLayout(self._standby_page)
        sb_lay.setContentsMargins(24, 24, 24, 24)
        sb_lay.setSpacing(12)
        sb_lay.addStretch(1)

        self._standby_title = QLabel("Personalizador Web B7RL en espera")
        self._standby_title.setAlignment(Qt.AlignCenter)
        self._standby_title.setObjectName("SectionTitle")
        sb_lay.addWidget(self._standby_title)

        self._standby_desc = QLabel(
            f"El editor completo de B7RL corre en http://127.0.0.1:{self._prefs.ui_port}/personalizar "
            "cuando b7rl-overlay está activo (aunque el HUD esté oculto hasta entrar a partida)."
        )
        self._standby_desc.setAlignment(Qt.AlignCenter)
        self._standby_desc.setWordWrap(True)
        self._standby_desc.setObjectName("MutedNote")
        sb_lay.addWidget(self._standby_desc)

        sb_btns = QHBoxLayout()
        sb_btns.addStretch(1)
        self._btn_start_and_load = QPushButton("Iniciar Overlay y cargar personalizador aquí")
        self._btn_start_and_load.setObjectName("AccentBtn")
        self._btn_start_and_load.clicked.connect(self._on_start_and_load_visor)
        sb_btns.addWidget(self._btn_start_and_load)

        self._btn_demo_and_load = QPushButton("Abrir con Modo Demo (--demo)")
        self._btn_demo_and_load.clicked.connect(self._on_demo_and_load_visor)
        sb_btns.addWidget(self._btn_demo_and_load)
        sb_btns.addStretch(1)
        sb_lay.addLayout(sb_btns)
        sb_lay.addStretch(1)

        self._stack.addWidget(self._standby_page)
        self._stack.setCurrentWidget(self._standby_page)

        vf_lay.addWidget(self._stack, 1)
        lay.addWidget(visor_frame, 1)
        self._on_theme_changed()

    def _on_theme_changed(self) -> None:
        self._set_conn_pill(getattr(self, "_conn_state", "idle"), self._conn_pill.text())

    def _set_conn_pill(self, state: str, text: str) -> None:
        self._conn_state = state
        t = theme.current()
        if state == "ok":
            fg, bd = t["ok"], t["ok"]
        elif state == "wait":
            fg, bd = t["warn"], t["warn"]
        else:
            fg, bd = t["muted"], t["border"]
        self._conn_pill.setText(text)
        self._conn_pill.setStyleSheet(
            f"padding: 2px 10px; border-radius: 10px; border: 1px solid {bd}; "
            f"color: {fg}; font-size: 11px; font-weight: bold;"
        )

    def _apply_prefs_to_widgets(self) -> None:
        self._loading_ui = True
        try:
            for idx in range(self._sb_btn_combo.count()):
                if str(self._sb_btn_combo.itemData(idx)) == self._prefs.scoreboard_btn:
                    self._sb_btn_combo.setCurrentIndex(idx)
                    break
        finally:
            self._loading_ui = False

    def _ensure_webview(self):
        if self._webview is not None:
            return self._webview
        if not self._enable_webview or QWebEngineView is None:
            return None
        # Avoid instantiating Chromium subprocesses inside offscreen unit test environments unless loaded
        if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
            return None

        view = QWebEngineView(self._web_container)
        zoom = float(self._zoom_combo.currentData() or 0.90)
        view.setZoomFactor(zoom)
        profile = view.page().profile()
        if not self._dl_connected:
            profile.downloadRequested.connect(self._on_web_download_requested)
            self._dl_connected = True
        self._web_lay.addWidget(view)
        self._webview = view
        return view

    def _on_web_download_requested(self, download) -> None:
        suggested = download.downloadFileName() or "b7rl-hud-config.json"
        dest, _ = QFileDialog.getSaveFileName(
            self,
            "Exportar configuración B7RL",
            str(Path.home() / suggested),
            "JSON (*.json);;Todos (*)",
        )
        if not dest:
            download.cancel()
            return
        dest_p = Path(dest)
        download.setDownloadDirectory(str(dest_p.parent))
        download.setDownloadFileName(dest_p.name)
        download.accept()

    def _load_visor_url(self, url: str, *, force_reload: bool = False) -> None:
        view = self._ensure_webview()
        if view is None:
            self._standby_title.setText(f"Personalizador activo en {url}")
            if not _WEBENGINE_AVAILABLE:
                self._standby_desc.setText(
                    "QtWebEngine no está disponible en este entorno; usa 'Abrir en navegador'."
                )
            self._stack.setCurrentWidget(self._standby_page)
            return

        if force_reload or self._loaded_url != url:
            self._loaded_url = url
            view.setUrl(QUrl(url))
        self._stack.setCurrentWidget(self._web_container)

    def refresh_status(self) -> None:
        """Refresh B7RL service, binary, TAStatsAPI.ini, and localhost visor state."""
        st: B7rlStatus = get_b7rl_status(self._prefs)
        self._bin_status_lbl.setText(
            f"Binario: Instalado ({st.binary_path})" if st.installed else "Binario: No instalado"
        )
        self._svc_status_lbl.setText(
            f"Servicio: {'Activo' if st.service_active else 'Detenido'} ({st.service_summary})"
        )
        self._ini_status_lbl.setText(
            f"TAStatsAPI.ini: OK ({len(st.stats_ini_paths)} ruta(s))"
            if st.stats_ini_configured
            else "TAStatsAPI.ini: Pendiente"
        )
        self._btn_toggle_svc.setText("Detener Overlay" if st.service_active else "Iniciar Overlay")
        self._btn_toggle_svc.setEnabled(st.installed)
        self._chk_autostart.blockSignals(True)
        self._chk_autostart.setChecked(st.service_enabled)
        self._chk_autostart.setEnabled(st.installed)
        self._chk_autostart.blockSignals(False)
        self._btn_demo.setText("Cerrar Demo" if st.demo_running else "Probar Demo (--demo)")
        self._btn_demo.setEnabled(st.installed)
        self._btn_install.setText("Actualizar B7RL" if st.installed else "Instalar B7RL Overlay")
        self._btn_start_and_load.setEnabled(st.installed)
        self._btn_demo_and_load.setEnabled(st.installed)

        active_url = resolve_customizer_url(self._prefs.ui_port)
        if active_url:
            self._wait_timer.stop()
            self._set_conn_pill("ok", f"Conectado ({active_url.replace('http://', '').split('/')[0]})")
            self._load_visor_url(active_url, force_reload=False)
        else:
            self._set_conn_pill("idle", "Visor en espera")
            if not st.installed:
                self._standby_title.setText("B7RL Overlay aún no está instalado")
                self._standby_desc.setText(
                    "Pulsa 'Instalar / Actualizar B7RL' arriba para compilar e instalar b7rl-overlay automáticamente."
                )
            else:
                self._standby_title.setText("Personalizador Web B7RL en espera")
                self._standby_desc.setText(
                    f"Inicia el Overlay (o Modo Demo) para cargar http://127.0.0.1:{self._prefs.ui_port}/personalizar "
                    "directamente dentro de esta pestaña."
                )
            self._stack.setCurrentWidget(self._standby_page)

    def _begin_waiting_for_localhost(self) -> None:
        self._wait_attempts = 0
        self._set_conn_pill("wait", "Esperando localhost...")
        if not self._wait_timer.isActive():
            self._wait_timer.start()

    def _poll_customizer_ready(self) -> None:
        self._wait_attempts += 1
        url = resolve_customizer_url(self._prefs.ui_port)
        if url:
            self._wait_timer.stop()
            self.refresh_status()
            return
        if self._wait_attempts >= 20:
            self._wait_timer.stop()
            self.refresh_status()

    def _on_start_and_load_visor(self) -> None:
        ok, msg = control_b7rl_service("start", prefs=self._prefs)
        if not ok:
            QMessageBox.warning(self, "Servicio B7RL", msg)
            self.refresh_status()
            return
        self._begin_waiting_for_localhost()
        self.refresh_status()

    def _on_demo_and_load_visor(self) -> None:
        ok, msg = launch_b7rl_demo(self._prefs)
        if not ok:
            QMessageBox.warning(self, "Demo B7RL", msg)
            self.refresh_status()
            return
        self._begin_waiting_for_localhost()
        self.refresh_status()

    def _on_toggle_service(self) -> None:
        st = get_b7rl_status(self._prefs)
        action = "stop" if st.service_active else "start"
        ok, msg = control_b7rl_service(action, prefs=self._prefs)
        if not ok:
            QMessageBox.warning(self, "Servicio B7RL", msg)
        elif action == "start":
            self._begin_waiting_for_localhost()
        self.refresh_status()

    def _on_toggle_autostart(self, checked: bool) -> None:
        ok, msg = control_b7rl_service("enable" if checked else "disable", prefs=self._prefs)
        if not ok:
            QMessageBox.warning(self, "Auto-inicio B7RL", msg)
        self.refresh_status()

    def _on_toggle_demo(self) -> None:
        st = get_b7rl_status(self._prefs)
        if st.demo_running:
            stop_b7rl_demo()
        else:
            ok, msg = launch_b7rl_demo(self._prefs)
            if not ok:
                QMessageBox.warning(self, "Demo B7RL", msg)
            else:
                self._begin_waiting_for_localhost()
        self.refresh_status()

    def _on_configure_rl_ini(self) -> None:
        ok_ini, msg_ini, _paths = configure_rocket_league_stats_ini()
        ok_kwin, msg_kwin = configure_kde_kwin_for_overlay()
        summary = f"{msg_ini}\n{msg_kwin}" if ok_kwin else msg_ini
        if ok_ini:
            QMessageBox.information(self, "Rocket League & KWin", summary)
        else:
            QMessageBox.warning(self, "Rocket League TAStatsAPI.ini", summary)
        self.refresh_status()

    def _on_scoreboard_btn_changed(self) -> None:
        if self._loading_ui:
            return
        self._prefs.scoreboard_btn = str(self._sb_btn_combo.currentData() or "307")
        save_b7rl_prefs(self._prefs)
        st = get_b7rl_status(self._prefs)
        if st.service_active:
            control_b7rl_service("restart", prefs=self._prefs)
            self._begin_waiting_for_localhost()
        self.refresh_status()

    def _on_zoom_changed(self) -> None:
        if self._webview is not None:
            self._webview.setZoomFactor(float(self._zoom_combo.currentData() or 0.90))

    def _on_reload_visor(self) -> None:
        url = resolve_customizer_url(self._prefs.ui_port)
        if url:
            self._load_visor_url(url, force_reload=True)
        else:
            self.refresh_status()

    def _on_open_external(self) -> None:
        url = resolve_customizer_url(self._prefs.ui_port)
        if url:
            QDesktopServices.openUrl(QUrl(url))
            return
        st = get_b7rl_status(self._prefs)
        if not st.installed:
            QMessageBox.information(
                self,
                "B7RL Overlay",
                "Instala primero b7rl-overlay para abrir el personalizador web.",
            )
            return
        ok, msg = launch_b7rl_demo(self._prefs)
        if not ok:
            QMessageBox.warning(self, "Demo B7RL", msg)
            return
        self._begin_waiting_for_localhost()
        QTimer.singleShot(
            700,
            lambda: QDesktopServices.openUrl(
                QUrl(f"http://127.0.0.1:{self._prefs.ui_port}/personalizar")
            ),
        )

    def _on_install_b7rl(self) -> None:
        if self._install_thread is not None and self._install_thread.isRunning():
            return
        self._btn_install.setEnabled(False)
        self._install_log_lbl.setVisible(True)
        self._install_log_lbl.setText("Preparando instalación/actualización de B7RL...")
        th = _B7rlInstallThread(self._prefs, self)
        th.log_line.connect(self._install_log_lbl.setText)
        th.finished_ok.connect(self._on_install_finished)
        self._install_thread = th
        th.start()

    def _on_install_finished(self, ok: bool, msg: str) -> None:
        self._btn_install.setEnabled(True)
        self._install_log_lbl.setText(msg)
        self.refresh_status()
        if not ok:
            QMessageBox.warning(self, "Instalación B7RL", msg)

    def shutdown(self) -> None:
        """Stop timers, webview, background installer, and demo preview cleanly on exit."""
        self._wait_timer.stop()
        if self._webview is not None:
            try:
                self._webview.setUrl(QUrl("about:blank"))
            except Exception:
                pass
        if self._install_thread is not None and self._install_thread.isRunning():
            self._install_thread.wait(1500)
        stop_b7rl_demo()
