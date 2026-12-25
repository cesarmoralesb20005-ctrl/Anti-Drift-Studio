"""Privacy-first opt-in dialog to preview and send anonymous mouse HID diagnostics."""

from __future__ import annotations

import json
from datetime import datetime, timezone

from PySide6.QtCore import Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from .. import theme
from .animations import animate_dialog_entrance
from .telemetry import (
    MouseTelemetryConfig,
    _effective_relay_url,
    collect_anonymous_mouse_diagnostics,
    load_telemetry_config,
    save_telemetry_config,
    submit_report_hybrid,
)


class _ManualTelemetrySendThread(QThread):
    finished_send = Signal(object)

    def __init__(self, report: dict, cfg: MouseTelemetryConfig, parent=None) -> None:
        super().__init__(parent)
        self._report = report
        self._cfg = cfg

    def run(self) -> None:
        res = submit_report_hybrid(self._report, self._cfg, allow_issue_url_fallback=True, timeout_s=6.0)
        self.finished_send.emit(res)


class MouseTelemetryDialog(QDialog):
    """Modal dialog letting users inspect, toggle, and manually submit anonymous HID diagnostics."""

    config_changed = Signal(object)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Telemetría anónima de hardware (GitHub)")
        self.setMinimumSize(640, 520)
        self._cfg: MouseTelemetryConfig = load_telemetry_config()
        self._report: dict = {}
        self._send_thread: _ManualTelemetrySendThread | None = None
        self._build_ui()
        self._apply_theme()
        self._refresh_preview()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        animate_dialog_entrance(self)

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        hdr = QLabel("Ayuda anónima para soporte de nuevos ratones (Opt-In)")
        hdr.setObjectName("TelemetryTitle")
        lay.addWidget(hdr)

        privacy_box = QFrame()
        privacy_box.setObjectName("TelemetryCard")
        pb_lay = QVBoxLayout(privacy_box)
        pb_lay.setContentsMargins(12, 10, 12, 10)
        pb_lay.setSpacing(6)

        self._chk_optin = QCheckBox(
            "Activar envío automático en segundo plano para ratones no soportados (desactivado por defecto)"
        )
        self._chk_optin.setChecked(self._cfg.enabled)
        self._chk_optin.toggled.connect(self._on_optin_toggled)
        pb_lay.addWidget(self._chk_optin)

        note = QLabel(
            "Privacidad estricta: solo incluye VID:PID, nombre USB genérico, usagePage/usage y "
            "report_descriptor HID (+ lectura pasiva CID/MID y firmware en modelos ya verificados). "
            "Nunca lee ni envía números de serie, rutas locales, usuario, hostname ni IP."
        )
        note.setWordWrap(True)
        note.setObjectName("TelemetryMuted")
        pb_lay.addWidget(note)
        lay.addWidget(privacy_box)

        relay_row = QHBoxLayout()
        relay_row.setSpacing(8)
        relay_lbl = QLabel("Relay HTTPS (opcional):")
        relay_row.addWidget(relay_lbl)
        self._relay_edit = QLineEdit(self._cfg.relay_url)
        self._relay_edit.setPlaceholderText(
            "https://tu-worker.workers.dev (si se deja vacío, abre Issue pre-llenado en GitHub)"
        )
        self._relay_edit.editingFinished.connect(self._on_relay_edited)
        relay_row.addWidget(self._relay_edit, 1)
        lay.addLayout(relay_row)

        opts_row = QHBoxLayout()
        self._chk_include_supported = QCheckBox("Incluir también ratones compatibles en esta vista previa")
        self._chk_include_supported.setChecked(True)
        self._chk_include_supported.toggled.connect(lambda _v: self._refresh_preview())
        opts_row.addWidget(self._chk_include_supported, 1)

        btn_refresh = QPushButton("Reescanear ahora")
        btn_refresh.clicked.connect(self._refresh_preview)
        opts_row.addWidget(btn_refresh)
        lay.addLayout(opts_row)

        prev_lbl = QLabel("Vista previa exacta del JSON que se enviaría a GitHub:")
        prev_lbl.setObjectName("TelemetryMuted")
        lay.addWidget(prev_lbl)

        self._preview = QPlainTextEdit()
        self._preview.setReadOnly(True)
        self._preview.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        lay.addWidget(self._preview, 1)

        self._status_lbl = QLabel("")
        self._status_lbl.setWordWrap(True)
        self._status_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self._status_lbl)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self._btn_copy = QPushButton("Copiar JSON")
        self._btn_copy.clicked.connect(self._copy_json)
        btn_row.addWidget(self._btn_copy)

        self._btn_clear_cache = QPushButton("Limpiar historial enviado")
        self._btn_clear_cache.clicked.connect(self._clear_sent_cache)
        btn_row.addWidget(self._btn_clear_cache)

        btn_row.addStretch(1)

        self._btn_send = QPushButton("Enviar ahora a GitHub")
        self._btn_send.setObjectName("TelemetryAccent")
        self._btn_send.clicked.connect(self._send_now)
        btn_row.addWidget(self._btn_send)

        btn_close = QPushButton("Cerrar")
        btn_close.clicked.connect(self.accept)
        btn_row.addWidget(btn_close)
        lay.addLayout(btn_row)

    def _apply_theme(self) -> None:
        pal = theme.current()
        self.setStyleSheet(
            f"QDialog {{ background-color: {pal['win_bg']}; color: {pal['text']}; }}"
            f"QLabel {{ color: {pal['text']}; }}"
            f"QLabel#TelemetryTitle {{ font-size: 14px; font-weight: 800; color: {pal['accent_bright']}; }}"
            f"QLabel#TelemetryMuted {{ font-size: 11px; color: {pal['text_soft']}; }}"
            f"QFrame#TelemetryCard {{ background-color: {pal['panel_bg']}; border: 1px solid {pal['border']}; border-radius: 8px; }}"
            f"QCheckBox {{ color: {pal['text']}; font-size: 11.5px; font-weight: 600; spacing: 7px; }}"
            f"QLineEdit, QPlainTextEdit {{ background-color: {pal['inset_bg']}; border: 1px solid {pal['border']}; "
            f"border-radius: 6px; padding: 6px 8px; color: {pal['text']}; font-family: 'JetBrains Mono', monospace; font-size: 10.5px; }}"
            f"QPushButton {{ background-color: {pal['btn_bg']}; border: 1px solid {pal['border']}; border-radius: 6px; "
            f"padding: 6px 12px; color: {pal['text']}; font-size: 11.5px; font-weight: 700; }}"
            f"QPushButton:hover {{ border-color: {pal['accent']}; background-color: {pal['btn_hover']}; }}"
            f"QPushButton#TelemetryAccent {{ background-color: {pal['accent_dim_bg']}; border: 1.5px solid {pal['accent']}; "
            f"color: {pal['accent_dim_fg']}; }}"
        )

    def _persist_cfg(self) -> None:
        self._cfg = self._cfg.normalized()
        save_telemetry_config(self._cfg)
        self.config_changed.emit(self._cfg)

    def _on_optin_toggled(self, checked: bool) -> None:
        self._cfg.enabled = bool(checked)
        self._persist_cfg()
        self._update_status_line()

    def _on_relay_edited(self) -> None:
        self._cfg.relay_url = self._relay_edit.text().strip()
        self._persist_cfg()
        self._relay_edit.setText(self._cfg.relay_url)
        self._update_status_line()

    def _clear_sent_cache(self) -> None:
        self._cfg.sent_signatures = {}
        self._persist_cfg()
        self._update_status_line("Historial local de firmas enviadas limpiado.")

    def _refresh_preview(self) -> None:
        self._report = collect_anonymous_mouse_diagnostics(
            include_supported=self._chk_include_supported.isChecked(),
            allow_safe_hw_probe=True,
        )
        self._preview.setPlainText(json.dumps(self._report, indent=2, ensure_ascii=False))
        devs = self._report.get("devices", [])
        self._btn_send.setEnabled(bool(devs) and self._send_thread is None)
        self._update_status_line()

    def _update_status_line(self, custom_msg: str = "") -> None:
        if custom_msg:
            self._status_lbl.setText(custom_msg)
            return
        devs = self._report.get("devices", [])
        relay = _effective_relay_url(self._cfg.relay_url)
        mode_str = "Relay HTTPS directo" if relay else "Issue pre-llenado en GitHub (navegador)"
        sent_cnt = len(self._cfg.sent_signatures)
        self._status_lbl.setText(
            f"Dispositivos listos: {len(devs)} · Método activo: {mode_str} · Firmas enviadas en caché: {sent_cnt}"
        )

    def _copy_json(self) -> None:
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(self._preview.toPlainText())
            self._update_status_line("JSON anónimo copiado al portapapeles.")

    def _send_now(self) -> None:
        if self._send_thread is not None or not self._report.get("devices"):
            return
        self._on_relay_edited()
        self._btn_send.setEnabled(False)
        self._status_lbl.setText("Enviando diagnóstico anónimo...")
        t = _ManualTelemetrySendThread(self._report, self._cfg, self)
        t.finished_send.connect(self._on_send_finished)
        self._send_thread = t
        t.start()

    def _on_send_finished(self, res) -> None:
        self._send_thread = None
        self._btn_send.setEnabled(bool(self._report.get("devices")))
        if not res.ok:
            self._status_lbl.setText(f"No se pudo enviar: {res.message}")
            return
        ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        for sig in res.signatures_sent:
            self._cfg.sent_signatures[sig] = f"{res.method}@{ts}"
        self._persist_cfg()
        if res.method == "github_issue_url" and res.issue_url:
            QDesktopServices.openUrl(QUrl(res.issue_url))
            self._status_lbl.setText("Se abrió el formulario de Issue pre-llenado en GitHub en tu navegador.")
        elif res.issue_url:
            self._status_lbl.setText(f"{res.message} Issue: {res.issue_url}")
        else:
            self._status_lbl.setText(res.message)
