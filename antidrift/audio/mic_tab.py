"""V8S-inspired Microphone Console UI with rotary knobs and live voice isolation."""

from __future__ import annotations

import math
import shutil
import struct
import subprocess
from dataclasses import asdict
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, QThread, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QConicalGradient,
    QFont,
    QPainter,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import theme
from ..service_ctrl import MIC_SERVICE_NAME, run_service_action
from ..widgets.fit_scroll import FitWidthScrollArea
from .eq_curve import DoubleClickResetSlider, EqCurveWidget, format_db_value
from .mic_backend import (
    MIC_SOURCE_NAME,
    MicBackendStatus,
    get_source_volume_pct,
    list_physical_sources,
    set_source_volume_pct,
    start_or_update_mic,
)
from .mic_config import (
    MIC_EQ_FREQS,
    MIC_EQ_LABELS,
    MIC_EQ_ROLES,
    MIC_PRESETS,
    MIC_VOCAL_EQ_PRESETS,
    MicConsoleConfig,
    apply_preset_to_config,
    clamp_mic_eq_bands,
    compute_mic_eq_curve_db,
    compute_mic_eq_headroom_db,
    effective_mic_hpf_hz,
    load_mic_config,
    macro_to_eq_bands,
    save_mic_config,
    sync_macros_from_eq_bands,
)


class RotaryKnobWidget(QWidget):
    """Tactile metallic rotary knob modeled after hardware studio/V8S consoles."""

    valueChanged = Signal(int)

    def __init__(
        self,
        title: str,
        minimum: int,
        maximum: int,
        default_val: int,
        *,
        scale: float = 1.0,
        unit: str = "%",
        bipolar: bool = False,
        accent: str | None = None,
        accent_role: str | None = None,
        diameter: int = 74,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._title = title
        self._min = int(minimum)
        self._max = int(maximum)
        self._default = max(self._min, min(self._max, int(default_val)))
        self._val = self._default
        self._scale = float(scale)
        self._unit = unit
        self._bipolar = bipolar
        if accent_role is not None:
            self._accent_role: str | None = accent_role
            self._accent: QColor | None = None
        elif accent is not None:
            self._accent_role = None
            self._accent = QColor(accent)
        else:
            self._accent_role = "accent_bright"
            self._accent = None
        self._diameter = int(diameter)
        self._dragging = False
        self._last_pos = QPointF(0.0, 0.0)
        self._drag_float_val = float(self._val)

        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip(
            f"{title}: gira en círculo (o rueda del ratón) para ajustar · doble clic para restablecer"
        )
        self.setFixedSize(max(94, diameter + 24), diameter + 46)

    def _dial_center(self) -> tuple[float, float]:
        return float(self.width()) * 0.5, 19.0 + self._diameter * 0.5

    def value(self) -> int:
        return self._val

    def setValue(self, val: int) -> None:
        clamped = max(self._min, min(self._max, int(val)))
        if clamped != self._val:
            self._val = clamped
            self.update()
            self.valueChanged.emit(self._val)

    def set_value_silent(self, val: int) -> None:
        clamped = max(self._min, min(self._max, int(val)))
        if clamped != self._val:
            self._val = clamped
            self.update()

    def scaled_value(self) -> float:
        return self._val * self._scale

    def set_scaled_silent(self, val: float) -> None:
        self.set_value_silent(round(float(val) / self._scale))

    def _formatted_text(self) -> str:
        num = self.scaled_value()
        if self._scale < 1.0:
            sign = "+" if (self._bipolar and num > 0.05) else ""
            return f"{sign}{num:.1f} {self._unit}".strip()
        ival = int(round(num))
        sign = "+" if (self._bipolar and ival > 0) else ""
        return f"{sign}{ival}{self._unit}" if self._unit == "%" else f"{sign}{ival} {self._unit}"

    def _ratio_for(self, val: int) -> float:
        span = max(1, self._max - self._min)
        return (val - self._min) / span

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._last_pos = event.position()
            self._drag_float_val = float(self._val)
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._dragging:
            pos = event.position()
            cx, cy = self._dial_center()
            vx1 = self._last_pos.x() - cx
            vy1 = self._last_pos.y() - cy
            vx2 = pos.x() - cx
            vy2 = pos.y() - cy
            r1 = math.hypot(vx1, vy1)
            r2 = math.hypot(vx2, vy2)
            span = max(1, self._max - self._min)

            if r1 >= 8.0 and r2 >= 8.0:
                # True circular 2D tracking around dial center (screen +x right, +y down):
                # clockwise motion yields positive angle delta matching the 270-deg arc.
                d_theta = math.atan2(vx1 * vy2 - vy1 * vx2, vx1 * vx2 + vy1 * vy2)
                delta_val = (d_theta / math.radians(270.0)) * span
            else:
                # Near dead center: smooth linear fallback (up/right = +, down/left = -)
                dy = self._last_pos.y() - pos.y()
                dx = pos.x() - self._last_pos.x()
                delta_val = ((dy + dx) / 140.0) * span

            self._drag_float_val = max(
                float(self._min), min(float(self._max), self._drag_float_val + delta_val)
            )
            self._last_pos = pos
            self.setValue(round(self._drag_float_val))
            event.accept()
            return
        super().mouseMoveEvent(event)

    def wheelEvent(self, event) -> None:
        delta = event.angleDelta().y() or event.angleDelta().x()
        if delta == 0:
            super().wheelEvent(event)
            return
        step = (
            1
            if (event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            else max(1, (self._max - self._min) // 30)
        )
        self.setValue(self._val + (step if delta > 0 else -step))
        event.accept()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.setValue(self._default)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event) -> None:
        step = max(1, (self._max - self._min) // 25)
        if event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Right):
            self.setValue(self._val + step)
            event.accept()
            return
        if event.key() in (Qt.Key.Key_Down, Qt.Key.Key_Left):
            self.setValue(self._val - step)
            event.accept()
            return
        super().keyPressEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pal = theme.current()
        enabled = self.isEnabled()

        w = float(self.width())
        cx, cy = self._dial_center()
        outer_r = self._diameter * 0.5
        cap_r = outer_r * 0.73

        # Top title
        title_font = QFont("Inter", 8, QFont.Weight.Bold)
        painter.setFont(title_font)
        painter.setPen(QColor(pal["text_soft"]) if enabled else QColor(pal["disabled"]))
        painter.drawText(QRectF(0, 0, w, 16), Qt.AlignmentFlag.AlignCenter, self._title.upper())

        # Sweeps: Qt angles are in 1/16 deg counter-clockwise from 3 o'clock.
        # Bottom-left start = 225 deg, sweep -270 deg clockwise to -45 deg.
        start_deg = 225.0
        full_sweep_deg = -270.0
        arc_rect = QRectF(cx - outer_r + 3.0, cy - outer_r + 3.0, (outer_r - 3.0) * 2.0, (outer_r - 3.0) * 2.0)

        # Base unlit ring track
        track_pen = QPen(QColor(pal["border"]), 4.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        painter.setPen(track_pen)
        painter.drawArc(arc_rect, round(start_deg * 16), round(full_sweep_deg * 16))

        # Tick marks around outer perimeter (V8S aesthetic)
        tick_pen = QPen(QColor(pal["border_hover"]) if enabled else QColor(pal["disabled"]), 1.4)
        painter.setPen(tick_pen)
        for i in range(11):
            t_deg = start_deg - (i / 10.0) * 270.0
            rad = math.radians(t_deg)
            p1 = QPointF(cx + math.cos(rad) * (outer_r + 0.5), cy - math.sin(rad) * (outer_r + 0.5))
            p2 = QPointF(cx + math.cos(rad) * (outer_r - 2.2), cy - math.sin(rad) * (outer_r - 2.2))
            painter.drawLine(p1, p2)

        # Active illuminated LED arc
        ratio = self._ratio_for(self._val)
        if self._accent_role is not None:
            base_accent = QColor(pal.get(self._accent_role, pal["accent_bright"]))
        elif self._accent is not None:
            base_accent = self._accent
        else:
            base_accent = QColor(pal["accent_bright"])
        accent_col = base_accent if enabled else QColor(pal["disabled"])
        arc_pen = QPen(accent_col, 4.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        painter.setPen(arc_pen)
        if self._bipolar:
            zero_ratio = self._ratio_for(0) if (self._min <= 0 <= self._max) else 0.5
            zero_deg = start_deg + full_sweep_deg * zero_ratio
            val_deg = start_deg + full_sweep_deg * ratio
            painter.drawArc(arc_rect, round(zero_deg * 16), round((val_deg - zero_deg) * 16))
        else:
            painter.drawArc(arc_rect, round(start_deg * 16), round(full_sweep_deg * ratio * 16))

        # Soft outer metallic shadow / rim
        cap_hi = QColor(pal["knob_cap_hi"])
        cap_lo = QColor(pal["knob_cap_lo"])
        cap_mid = QColor(
            (cap_hi.red() + cap_lo.red()) // 2,
            (cap_hi.green() + cap_lo.green()) // 2,
            (cap_hi.blue() + cap_lo.blue()) // 2,
        )
        rim_grad = QRadialGradient(cx, cy - cap_r * 0.25, cap_r * 1.15)
        rim_grad.setColorAt(0.0, cap_hi)
        rim_grad.setColorAt(0.85, cap_lo)
        rim_grad.setColorAt(1.0, QColor(pal["inset_bg"]))
        painter.setPen(QPen(QColor(pal["border_hover"]), 1.2))
        painter.setBrush(rim_grad)
        painter.drawEllipse(QPointF(cx, cy), cap_r + 2.0, cap_r + 2.0)

        # Brushed aluminum/dark V8S cap interior
        cap_grad = QConicalGradient(cx, cy, 45.0)
        cap_grad.setColorAt(0.0, cap_mid)
        cap_grad.setColorAt(0.25, cap_hi)
        cap_grad.setColorAt(0.5, cap_lo)
        cap_grad.setColorAt(0.75, cap_hi)
        cap_grad.setColorAt(1.0, cap_mid)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(cap_grad)
        painter.drawEllipse(QPointF(cx, cy), cap_r - 2.0, cap_r - 2.0)

        # Position pointer line + glowing tip dot
        cur_deg = start_deg + full_sweep_deg * ratio
        rad = math.radians(cur_deg)
        inner_pt = QPointF(cx + math.cos(rad) * (cap_r * 0.22), cy - math.sin(rad) * (cap_r * 0.22))
        outer_pt = QPointF(cx + math.cos(rad) * (cap_r * 0.80), cy - math.sin(rad) * (cap_r * 0.80))
        ptr_pen = QPen(accent_col if enabled else QColor(pal["disabled"]), 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        painter.setPen(ptr_pen)
        painter.drawLine(inner_pt, outer_pt)

        # Bottom readout value pill
        val_font = QFont("JetBrains Mono", 8, QFont.Weight.Bold)
        painter.setFont(val_font)
        painter.setPen(QColor(pal["text"]) if enabled else QColor(pal["disabled"]))
        painter.drawText(
            QRectF(0, cy + outer_r + 3.0, w, 18.0),
            Qt.AlignmentFlag.AlignCenter,
            self._formatted_text(),
        )


class _MicMeterBar(QWidget):
    """Segmented V8S LED audio level meter showing live voice vs noise-floor isolation."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._level = 0.0
        self._muted = False
        self.setFixedHeight(16)
        self.setMinimumWidth(160)

    def set_level(self, level: float, *, muted: bool = False) -> None:
        clamped = max(0.0, min(1.0, float(level)))
        if abs(clamped - self._level) > 0.01 or muted != self._muted:
            self._level = clamped
            self._muted = muted
            self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pal = theme.current()
        rect = QRectF(0.5, 2.0, self.width() - 1.0, self.height() - 4.0)
        painter.setPen(QPen(QColor(pal["border"]), 1.0))
        painter.setBrush(QColor(pal["inset_bg"]))
        painter.drawRoundedRect(rect, 5.0, 5.0)

        segments = 24
        pad = 4.0
        avail = rect.width() - pad * 2.0
        seg_w = (avail - (segments - 1) * 2.0) / segments
        lit_count = 0 if self._muted else round(self._level * segments)

        for i in range(segments):
            x = rect.left() + pad + i * (seg_w + 2.0)
            seg_rect = QRectF(x, rect.top() + 3.0, seg_w, rect.height() - 6.0)
            if i < lit_count:
                if i < int(segments * 0.62):
                    col = QColor(pal["ok"])
                elif i < int(segments * 0.85):
                    col = QColor(pal["warn"])
                else:
                    col = QColor(pal["err"])
            else:
                col = QColor(pal["btn_bg"])
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(col)
            painter.drawRoundedRect(seg_rect, 1.5, 1.5)


class _MicLevelThread(QThread):
    """Non-blocking background reader measuring live mic RMS energy via parec."""

    level_ready = Signal(float)

    def __init__(self, device_name: str, parent=None) -> None:
        super().__init__(parent)
        self._device_name = device_name
        self._stop = False
        self._proc: subprocess.Popen | None = None

    def set_device(self, device_name: str) -> None:
        if device_name != self._device_name:
            self._device_name = device_name
            self._kill_proc()

    def stop(self) -> None:
        self._stop = True
        self._kill_proc()
        self.wait(600)

    def _kill_proc(self) -> None:
        if self._proc is not None:
            try:
                self._proc.terminate()
            except OSError:
                pass

    def run(self) -> None:
        parec = shutil.which("parec")
        if not parec:
            return
        chunk_bytes = 1920  # ~60ms mono s16le @ 16kHz
        while not self._stop:
            dev = self._device_name
            if not dev:
                self.msleep(350)
                continue
            try:
                self._proc = subprocess.Popen(
                    [
                        parec,
                        f"--device={dev}",
                        "--rate=16000",
                        "--channels=1",
                        "--format=s16le",
                        "--latency-msec=60",
                    ],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                )
            except OSError:
                self.msleep(700)
                continue

            stdout = self._proc.stdout
            while not self._stop and stdout is not None and dev == self._device_name:
                raw = stdout.read(chunk_bytes)
                if not raw:
                    break
                n_samples = len(raw) // 2
                if n_samples <= 0:
                    continue
                samples = struct.unpack(f"<{n_samples}h", raw[: n_samples * 2])
                rms = math.sqrt(sum(s * s for s in samples) / n_samples) / 32768.0
                # Convert RMS to perceptual dBFS scale (-58 dB .. -4 dB -> 0..1)
                db = 20.0 * math.log10(max(1e-5, rms))
                norm = max(0.0, min(1.0, (db + 58.0) / 52.0))
                self.level_ready.emit(norm)

            self._kill_proc()
            if self._proc is not None:
                try:
                    self._proc.wait(timeout=0.4)
                except subprocess.TimeoutExpired:
                    self._proc.kill()
                self._proc = None
            if not self._stop:
                self.msleep(350)


class MicConsoleTabWidget(QWidget):
    """Complete V8S-style Microphone Console & Voice Isolation UI."""

    def __init__(self, *, start_background: bool = True, parent=None) -> None:
        super().__init__(parent)
        self._start_background = start_background
        self._config: MicConsoleConfig = load_mic_config()
        self._updating_ui = False
        self._meter_thread: _MicLevelThread | None = None
        self._ab_proc: subprocess.Popen | None = None
        self._ab_mode: str = ""  # "recording" | "playing" | ""
        self._ab_wav_path: Path = Path.home() / ".cache" / "antidrift-studio" / "mic_ab_test.wav"
        self._ab_countdown_ms: int = 0

        self._ab_timer = QTimer(self)
        self._ab_timer.setInterval(120)
        self._ab_timer.timeout.connect(self._on_ab_tick)

        self._live_timer = QTimer(self)
        self._live_timer.setSingleShot(True)
        self._live_timer.setInterval(45)
        self._live_timer.timeout.connect(self._flush_live_params)

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(300)
        self._save_timer.timeout.connect(self._save_only)

        self._build_ui()
        self._apply_config_to_ui()
        self._apply_theme_styles(theme.current())
        theme.on_change(self._apply_theme_styles)

        if start_background:
            QTimer.singleShot(300, self._initial_sync)

    def shutdown(self) -> None:
        """Stop live meter thread, A/B test subprocess, and flush pending config."""
        self._stop_ab_proc()
        if self._meter_thread is not None:
            self._meter_thread.stop()
            self._meter_thread = None
        if self._live_timer.isActive():
            self._live_timer.stop()
            self._flush_live_params()
        if self._save_timer.isActive():
            self._save_timer.stop()
            self._save_only()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self._start_background:
            self.refresh_sources()
            self._ensure_meter_running()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        if self._meter_thread is not None:
            self._meter_thread.stop()
            self._meter_thread = None

    def _initial_sync(self) -> None:
        self.refresh_sources()
        if self._config.enabled:
            self._apply_backend_full()
        self._ensure_meter_running()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(8)

        scroll = FitWidthScrollArea()
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(0, 0, 6, 0)
        lay.setSpacing(10)

        # ── Card 1: Console Power, Noise Reduction, Mute & Input Device ──
        top_card = QFrame()
        top_card.setObjectName("Card")
        top_lay = QVBoxLayout(top_card)
        top_lay.setSpacing(8)

        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        title = QLabel("Consola de Micrófono (V8S)")
        title.setObjectName("SectionTitle")
        hdr.addWidget(title)

        self._status_pill = QLabel("Apagado")
        self._status_pill.setObjectName("StatusPill")
        self._status_pill.setProperty("tone", "muted")
        self._status_pill.setStyleSheet("font-size:11px; font-weight:700;")
        hdr.addWidget(self._status_pill)
        self._btn_restart_mic_svc = QPushButton("↻ Servicio")
        self._btn_restart_mic_svc.setObjectName("MiniPill")
        self._btn_restart_mic_svc.setToolTip(
            "Reinicia solo el servicio del micrófono V8S (antidrift-mic.service)"
        )
        self._btn_restart_mic_svc.clicked.connect(self._on_restart_mic_service)
        hdr.addWidget(self._btn_restart_mic_svc)
        hdr.addStretch()

        self._nr_btn = QPushButton("Aislar Voz (Reducción de Ruido)")
        self._nr_btn.setObjectName("MiniPill")
        self._nr_btn.setCheckable(True)
        self._nr_btn.setToolTip(
            "Activa el reductor de ruido estilo OBS (RNNoise avanzado IA o Speex normal) "
            "+ filtro paso alto 115 Hz + Noise Gate."
        )
        self._nr_btn.toggled.connect(self._on_nr_toggled)
        hdr.addWidget(self._nr_btn)

        self._mute_btn = QPushButton("Silenciar (Mute)")
        self._mute_btn.setObjectName("DangerBtn")
        self._mute_btn.setCheckable(True)
        self._mute_btn.toggled.connect(self._on_mute_toggled)
        hdr.addWidget(self._mute_btn)

        self._enable_btn = QPushButton("Consola: APAGADA")
        self._enable_btn.setObjectName("ProtectToggleOff")
        self._enable_btn.setCheckable(True)
        self._enable_btn.clicked.connect(self._on_enable_toggled)
        hdr.addWidget(self._enable_btn)
        top_lay.addLayout(hdr)

        dev_row = QHBoxLayout()
        dev_row.setSpacing(8)
        dev_lbl = QLabel("Micrófono Físico:")
        dev_lbl.setStyleSheet("font-weight:700;")
        dev_row.addWidget(dev_lbl)

        self._source_combo = QComboBox()
        self._source_combo.setMinimumWidth(260)
        self._source_combo.currentIndexChanged.connect(self._on_source_changed)
        dev_row.addWidget(self._source_combo, 1)

        refresh_btn = QPushButton("Actualizar")
        refresh_btn.setObjectName("MiniPill")
        refresh_btn.clicked.connect(self.refresh_sources)
        dev_row.addWidget(refresh_btn)

        meter_lbl = QLabel("Nivel de Voz:")
        meter_lbl.setObjectName("MutedNote")
        dev_row.addWidget(meter_lbl)
        self._meter = _MicMeterBar()
        dev_row.addWidget(self._meter)
        top_lay.addLayout(dev_row)

        nr_row = QHBoxLayout()
        nr_row.setSpacing(6)
        nr_lbl = QLabel("Motor OBS Aislar Voz:")
        nr_lbl.setStyleSheet("font-weight:700;")
        nr_row.addWidget(nr_lbl)

        self._nr_rnnoise_btn = QPushButton("Avanzado · RNNoise (OBS IA)")
        self._nr_rnnoise_btn.setObjectName("MiniPill")
        self._nr_rnnoise_btn.setCheckable(True)
        self._nr_rnnoise_btn.setToolTip(
            "Red neuronal RNNoise (calidad estudio OBS) · Ideal contra teclado, ventiladores y ruido ambiente."
        )
        self._nr_rnnoise_btn.clicked.connect(lambda: self._on_nr_mode_selected("rnnoise"))
        nr_row.addWidget(self._nr_rnnoise_btn)

        self._nr_speex_btn = QPushButton("Normal · Speex (OBS CPU Bajo)")
        self._nr_speex_btn.setObjectName("MiniPill")
        self._nr_speex_btn.setCheckable(True)
        self._nr_speex_btn.setToolTip(
            "SpeexDSP clásico de OBS (mínimo CPU) · Ajustable de -60 dB a 0 dB (default -30 dB)."
        )
        self._nr_speex_btn.clicked.connect(lambda: self._on_nr_mode_selected("speex"))
        nr_row.addWidget(self._nr_speex_btn)

        nr_hint = QLabel("Cambia en vivo sin cortar tu audio")
        nr_hint.setObjectName("MutedNote")
        nr_row.addWidget(nr_hint)
        nr_row.addStretch(1)
        top_lay.addLayout(nr_row)

        hw_row = QHBoxLayout()
        hw_row.setSpacing(8)
        hw_lbl = QLabel("Sensibilidad Física Mic:")
        hw_lbl.setStyleSheet("font-weight:700;")
        hw_row.addWidget(hw_lbl)

        self._hw_vol_slider = QSlider(Qt.Orientation.Horizontal)
        self._hw_vol_slider.setRange(10, 120)
        self._hw_vol_slider.setValue(100)
        self._hw_vol_slider.setMaximumWidth(210)
        self._hw_vol_slider.setToolTip(
            "Volumen físico ALSA/PipeWire del micrófono elegido. "
            "Si tu headset tiene eco fuerte, bájalo a ~30-45%."
        )
        self._hw_vol_slider.valueChanged.connect(self._on_hw_vol_changed)
        hw_row.addWidget(self._hw_vol_slider)

        self._hw_vol_lbl = QLabel("100%")
        self._hw_vol_lbl.setStyleSheet("font-family:'JetBrains Mono'; font-weight:700; min-width:42px;")
        hw_row.addWidget(self._hw_vol_lbl)

        self._analog_echo_warn = QLabel("")
        self._analog_echo_warn.setProperty("tone", "warn")
        self._analog_echo_warn.setStyleSheet("font-size:11px;")
        hw_row.addWidget(self._analog_echo_warn, 1)
        top_lay.addLayout(hw_row)

        self._backend_note = QLabel(
            "Activa la consola para procesar Bass, Mid, Treble, Echo y Aislamiento de Voz en vivo "
            "hacia Discord, OBS y juegos (dispositivo virtual: 'Anti-Drift V8S Mic')."
        )
        self._backend_note.setObjectName("MutedNote")
        self._backend_note.setWordWrap(True)
        top_lay.addWidget(self._backend_note)
        lay.addWidget(top_card)

        # ── Card 2: V8S Knobs Mixer & Voice Modes ──
        mixer_card = QFrame()
        mixer_card.setObjectName("Card")
        mix_lay = QVBoxLayout(mixer_card)
        mix_lay.setSpacing(10)

        mix_hdr = QHBoxLayout()
        mix_title = QLabel("Mesa de Mezclas y Perillas V8S")
        mix_title.setObjectName("SectionTitle")
        mix_hdr.addWidget(mix_title)
        mix_hdr.addStretch()

        hint = QLabel("Gira cada perilla en círculo (o usa rueda del ratón) · Doble clic = restablecer")
        hint.setObjectName("MutedNote")
        mix_hdr.addWidget(hint)
        mix_lay.addLayout(mix_hdr)

        # Knobs layout: Left = 2 Large V8S primary knobs (MIC & ECHO), Right = 7 channel knobs
        knobs_row = QHBoxLayout()
        knobs_row.setSpacing(14)

        big_frame = QFrame()
        big_frame.setObjectName("InsetPanel")
        big_lay = QHBoxLayout(big_frame)
        big_lay.setContentsMargins(10, 10, 10, 10)
        big_lay.setSpacing(12)

        self._knob_mic = RotaryKnobWidget(
            "MIC", 0, 200, 100, scale=1.0, unit="%", accent_role="accent_bright", diameter=98
        )
        self._knob_echo = RotaryKnobWidget(
            "ECHO", 0, 100, 0, scale=1.0, unit="%", accent_role="accent2", diameter=98
        )
        big_lay.addWidget(self._knob_mic)
        big_lay.addWidget(self._knob_echo)
        knobs_row.addWidget(big_frame)

        strip_frame = QFrame()
        strip_frame.setObjectName("InsetPanel")
        strip_grid = QGridLayout(strip_frame)
        strip_grid.setContentsMargins(10, 10, 10, 10)
        strip_grid.setSpacing(10)

        self._knob_treble = RotaryKnobWidget(
            "TREBLE", -120, 120, 10, scale=0.1, unit="dB", bipolar=True, accent_role="accent3", diameter=72
        )
        self._knob_mid = RotaryKnobWidget(
            "MID", -120, 120, 10, scale=0.1, unit="dB", bipolar=True, accent_role="accent_bright", diameter=72
        )
        self._knob_bass = RotaryKnobWidget(
            "BASS", -120, 120, 0, scale=0.1, unit="dB", bipolar=True, accent_role="warn", diameter=72
        )
        self._knob_record = RotaryKnobWidget(
            "RECORD", 0, 150, 100, scale=1.0, unit="%", accent_role="accent", diameter=72
        )
        self._knob_monitor = RotaryKnobWidget(
            "MONITOR", 0, 100, 0, scale=1.0, unit="%", accent_role="accent2", diameter=72
        )
        self._knob_comp = RotaryKnobWidget(
            "COMP", 0, 100, 20, scale=1.0, unit="%", accent_role="ok", diameter=72
        )

        # Symmetrical slot holds the active OBS Noise Suppressor knob (RNNoise VAD vs Speex dB)
        self._knob_rnnoise_vad = RotaryKnobWidget(
            "RNNOISE VAD", 0, 95, 45, scale=1.0, unit="%", accent_role="ok", diameter=72
        )
        self._knob_speex = RotaryKnobWidget(
            "OBS SPEEX", -60, 0, -30, scale=1.0, unit="dB", accent_role="accent3", diameter=72
        )
        self._obs_nr_stack = QStackedWidget()
        self._obs_nr_stack.setFixedSize(self._knob_rnnoise_vad.size())
        self._obs_nr_stack.addWidget(self._knob_rnnoise_vad)  # index 0: rnnoise
        self._obs_nr_stack.addWidget(self._knob_speex)        # index 1: speex

        strip_knobs = [
            self._knob_treble,
            self._knob_mid,
            self._knob_bass,
            self._knob_record,
            self._knob_monitor,
            self._knob_comp,
        ]
        for idx, knob in enumerate(strip_knobs):
            strip_grid.addWidget(knob, idx // 4, idx % 4)
        strip_grid.addWidget(self._obs_nr_stack, 1, 2)
        knobs_row.addWidget(strip_frame, 1)
        mix_lay.addLayout(knobs_row)

        # Dedicated Puerta Antirruidos (OBS Hysteresis Noise Gate) knobs
        self._knob_gate_open = RotaryKnobWidget(
            "ABRIR", -80, 0, -30, scale=1.0, unit="dB", accent_role="ok", diameter=70
        )
        self._knob_gate_close = RotaryKnobWidget(
            "CERRAR", -85, -2, -38, scale=1.0, unit="dB", accent_role="accent3", diameter=70
        )
        self._knob_gate_attack = RotaryKnobWidget(
            "ATAQUE", 1, 250, 20, scale=1.0, unit="ms", accent_role="accent_bright", diameter=70
        )
        self._knob_gate_hold = RotaryKnobWidget(
            "RETENER", 0, 1000, 200, scale=1.0, unit="ms", accent_role="accent", diameter=70
        )
        self._knob_gate_release = RotaryKnobWidget(
            "LIBERAR", 5, 1000, 160, scale=1.0, unit="ms", accent_role="accent2", diameter=70
        )

        # Wire all knob signals
        self._all_knobs = [
            self._knob_mic,
            self._knob_echo,
            self._knob_treble,
            self._knob_mid,
            self._knob_bass,
            self._knob_record,
            self._knob_monitor,
            self._knob_comp,
            self._knob_rnnoise_vad,
            self._knob_speex,
            self._knob_gate_open,
            self._knob_gate_close,
            self._knob_gate_attack,
            self._knob_gate_hold,
            self._knob_gate_release,
        ]
        for knob in self._all_knobs:
            knob.valueChanged.connect(self._on_any_knob_changed)

        # V8S Voice Mode Buttons Row
        modes_row = QHBoxLayout()
        modes_row.setSpacing(6)
        modes_lbl = QLabel("Modos de Voz V8S:")
        modes_lbl.setStyleSheet("font-weight:700;")
        modes_row.addWidget(modes_lbl)

        self._mode_buttons: dict[str, QPushButton] = {}
        for mode_name in MIC_PRESETS:
            btn = QPushButton(mode_name)
            btn.setObjectName("MiniPill")
            btn.setCheckable(True)
            btn.clicked.connect(lambda _checked=False, m=mode_name: self._on_mode_clicked(m))
            modes_row.addWidget(btn)
            self._mode_buttons[mode_name] = btn

        modes_row.addStretch()
        reset_btn = QPushButton("Restablecer")
        reset_btn.setObjectName("MiniPill")
        reset_btn.clicked.connect(self._on_reset_clicked)
        modes_row.addWidget(reset_btn)
        mix_lay.addLayout(modes_row)

        sfx_note = QLabel(
            "Nota: Efectos de sonido (pads V8S) reservados para actualización posterior · "
            "Si tu micrófono físico no sonaba en Discord, esta consola quita automáticamente el mute físico."
        )
        sfx_note.setObjectName("MutedNote")
        sfx_note.setWordWrap(True)
        mix_lay.addWidget(sfx_note)
        lay.addWidget(mixer_card)

        # ── Card 3: 7-Band Vocal Parametric EQ + Gain Staging + A/B Voice Test ──
        eq_card = QFrame()
        eq_card.setObjectName("Card")
        eq_lay = QVBoxLayout(eq_card)
        eq_lay.setSpacing(10)

        eq_hdr = QHBoxLayout()
        eq_hdr.setSpacing(8)
        eq_title = QLabel("Ecualizador Vocal Pro (7 Bandas)")
        eq_title.setObjectName("SectionTitle")
        eq_hdr.addWidget(eq_title)

        self._eq_bypass_btn = QPushButton("Bypass EQ (A/B)")
        self._eq_bypass_btn.setObjectName("MiniPill")
        self._eq_bypass_btn.setCheckable(True)
        self._eq_bypass_btn.setToolTip(
            "Desactiva solo el EQ (mantiene reducción de ruido/compresor) para comparar A/B al instante."
        )
        self._eq_bypass_btn.toggled.connect(self._on_eq_bypass_toggled)
        eq_hdr.addWidget(self._eq_bypass_btn)

        self._auto_headroom_chk = QCheckBox("Auto-Headroom")
        self._auto_headroom_chk.setToolTip(
            "Compensa automáticamente la ganancia previa para que los realces de EQ no choquen contra el limitador."
        )
        self._auto_headroom_chk.toggled.connect(self._on_auto_headroom_toggled)
        eq_hdr.addWidget(self._auto_headroom_chk)

        eq_hdr.addStretch(1)

        self._ab_rec_btn = QPushButton("🎙 Probar 4s")
        self._ab_rec_btn.setObjectName("MiniPill")
        self._ab_rec_btn.setToolTip(
            "Graba 4 segundos del micrófono procesado para escuchar al instante tu cambio de EQ."
        )
        self._ab_rec_btn.clicked.connect(self._on_ab_record_clicked)
        eq_hdr.addWidget(self._ab_rec_btn)

        self._ab_play_btn = QPushButton("▶ Escuchar")
        self._ab_play_btn.setObjectName("MiniPill")
        self._ab_play_btn.setEnabled(False)
        self._ab_play_btn.clicked.connect(self._on_ab_play_clicked)
        eq_hdr.addWidget(self._ab_play_btn)

        eq_flat_btn = QPushButton("EQ Plano")
        eq_flat_btn.setObjectName("MiniPill")
        eq_flat_btn.clicked.connect(self._on_eq_flat_clicked)
        eq_hdr.addWidget(eq_flat_btn)
        eq_lay.addLayout(eq_hdr)

        eq_preset_row = QHBoxLayout()
        eq_preset_row.setSpacing(6)
        eq_preset_lbl = QLabel("Perfiles Vocales:")
        eq_preset_lbl.setStyleSheet("font-weight:700;")
        eq_preset_row.addWidget(eq_preset_lbl)
        self._vocal_eq_preset_btns: dict[str, QPushButton] = {}
        for pname, pinfo in MIC_VOCAL_EQ_PRESETS.items():
            pbtn = QPushButton(pname)
            pbtn.setObjectName("MiniPill")
            pbtn.setCheckable(True)
            pbtn.setToolTip(str(pinfo.get("desc", "")))
            pbtn.clicked.connect(lambda _c=False, name=pname: self._on_vocal_preset_clicked(name))
            eq_preset_row.addWidget(pbtn)
            self._vocal_eq_preset_btns[pname] = pbtn
        eq_preset_row.addStretch(1)
        self._ab_status_lbl = QLabel("")
        self._ab_status_lbl.setObjectName("MutedNote")
        eq_preset_row.addWidget(self._ab_status_lbl)
        eq_lay.addLayout(eq_preset_row)

        self._vocal_curve = EqCurveWidget(
            freqs=MIC_EQ_FREQS,
            labels=MIC_EQ_LABELS,
            f_min=40.0,
            f_max=20000.0,
            evaluate_fn=lambda bands, fs: compute_mic_eq_curve_db(
                bands,
                effective_mic_hpf_hz(self._config),
                False,
                freqs_hz=fs,
                bypass=False,
            ),
            headroom_fn=lambda bands, _p, auto, bypass: compute_mic_eq_headroom_db(
                bands, auto, bypass=bypass
            ),
            bypass_badge_text="BYPASS EQ ACTIVO · Voz sin ecualización",
        )
        self._vocal_curve.band_changed.connect(self._on_eq_band_changed)
        self._vocal_curve.band_reset.connect(self._on_eq_band_reset)
        eq_lay.addWidget(self._vocal_curve)

        sliders_frame = QFrame()
        sliders_frame.setObjectName("InsetPanel")
        sliders_lay = QHBoxLayout(sliders_frame)
        sliders_lay.setContentsMargins(10, 8, 10, 8)
        sliders_lay.setSpacing(6)

        # Dedicated HPF vertical slider on the left
        hpf_col = QVBoxLayout()
        hpf_col.setSpacing(2)
        self._hpf_val_lbl = QLabel("Auto")
        self._hpf_val_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._hpf_val_lbl.setStyleSheet("font-family:'JetBrains Mono'; font-size:10px; font-weight:700;")
        hpf_col.addWidget(self._hpf_val_lbl)

        self._hpf_slider = DoubleClickResetSlider(Qt.Orientation.Vertical)
        self._hpf_slider.setRange(0, 13)  # 0 = Auto, 1..13 -> 40..160 Hz step 10 Hz
        self._hpf_slider.setMinimumHeight(96)
        self._hpf_slider.setToolTip(
            "Filtro Paso Alto (HPF): limpia retumbo de escritorio y aire por debajo de esta frecuencia · Doble clic = Auto"
        )
        self._hpf_slider.valueChanged.connect(self._on_hpf_slider_changed)
        self._hpf_slider.reset_requested.connect(lambda: self._hpf_slider.setValue(0))
        hpf_col.addWidget(self._hpf_slider, 0, Qt.AlignmentFlag.AlignHCenter)

        hpf_name = QLabel("HPF\nCorte")
        hpf_name.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hpf_name.setObjectName("MutedNote")
        hpf_name.setStyleSheet("font-size:10px;")
        hpf_col.addWidget(hpf_name)
        sliders_lay.addLayout(hpf_col, 1)

        self._eq_band_sliders: list[DoubleClickResetSlider] = []
        self._eq_band_val_lbls: list[QLabel] = []
        for idx, (lbl_txt, role_txt) in enumerate(zip(MIC_EQ_LABELS, MIC_EQ_ROLES)):
            col = QVBoxLayout()
            col.setSpacing(2)
            v_lbl = QLabel("0.0")
            v_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            v_lbl.setStyleSheet("font-family:'JetBrains Mono'; font-size:10px; font-weight:700;")
            col.addWidget(v_lbl)

            sl = DoubleClickResetSlider(Qt.Orientation.Vertical)
            sl.setRange(-24, 24)  # -12.0 .. +12.0 dB in 0.5 dB steps
            sl.setMinimumHeight(96)
            sl.setToolTip(f"{lbl_txt} Hz ({role_txt}) · Doble clic = 0.0 dB")
            sl.valueChanged.connect(lambda raw_v, b_idx=idx: self._on_eq_slider_changed(b_idx, raw_v))
            sl.reset_requested.connect(lambda b_idx=idx: self._on_eq_band_reset(b_idx))
            col.addWidget(sl, 0, Qt.AlignmentFlag.AlignHCenter)

            n_lbl = QLabel(f"{lbl_txt}\n{role_txt}")
            n_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            n_lbl.setObjectName("MutedNote")
            n_lbl.setStyleSheet("font-size:10px;")
            col.addWidget(n_lbl)

            sliders_lay.addLayout(col, 1)
            self._eq_band_sliders.append(sl)
            self._eq_band_val_lbls.append(v_lbl)

        eq_lay.addWidget(sliders_frame)
        lay.addWidget(eq_card)

        # ── Card 4: Dedicated Puerta Antirruidos (OBS Noise Gate) ──
        gate_card = QFrame()
        gate_card.setObjectName("Card")
        gate_lay = QVBoxLayout(gate_card)
        gate_lay.setSpacing(10)

        gate_hdr = QHBoxLayout()
        gate_hdr.setSpacing(8)
        gate_title = QLabel("Puerta Antirruidos (Noise Gate estilo OBS)")
        gate_title.setObjectName("SectionTitle")
        gate_hdr.addWidget(gate_title)

        gate_sub = QLabel("Cierra a silencio total (-∞ dB) cuando no estás hablando")
        gate_sub.setObjectName("MutedNote")
        gate_hdr.addWidget(gate_sub)
        gate_hdr.addStretch(1)

        self._gate_btn = QPushButton("Puerta: ACTIVA")
        self._gate_btn.setObjectName("MiniPill")
        self._gate_btn.setCheckable(True)
        self._gate_btn.toggled.connect(self._on_gate_toggled)
        gate_hdr.addWidget(self._gate_btn)
        gate_lay.addLayout(gate_hdr)

        gate_strip = QFrame()
        gate_strip.setObjectName("InsetPanel")
        gate_grid = QHBoxLayout(gate_strip)
        gate_grid.setContentsMargins(10, 10, 10, 10)
        gate_grid.setSpacing(10)
        for g_knob in (
            self._knob_gate_open,
            self._knob_gate_close,
            self._knob_gate_attack,
            self._knob_gate_hold,
            self._knob_gate_release,
        ):
            gate_grid.addWidget(g_knob)
        gate_grid.addStretch(1)
        gate_lay.addWidget(gate_strip)
        lay.addWidget(gate_card)
        lay.addStretch(1)

        scroll.setWidget(inner)
        outer.addWidget(scroll, 1)

    def _apply_config_to_ui(self) -> None:
        self._updating_ui = True
        try:
            c = self._config.sanitized()
            self._enable_btn.setChecked(c.enabled)
            self._mute_btn.setChecked(c.muted)
            self._nr_btn.setChecked(c.noise_reduction)

            self._knob_mic.set_value_silent(c.mic_gain_pct)
            self._knob_echo.set_value_silent(c.echo_pct)
            self._knob_treble.set_scaled_silent(c.treble_db)
            self._knob_mid.set_scaled_silent(c.mid_db)
            self._knob_bass.set_scaled_silent(c.bass_db)
            self._knob_record.set_value_silent(c.record_pct)
            self._knob_monitor.set_value_silent(c.monitor_pct)
            self._knob_comp.set_value_silent(c.comp_pct)
            self._knob_rnnoise_vad.set_value_silent(c.rnnoise_vad_pct)
            self._knob_speex.set_value_silent(c.speex_level_db)
            self._obs_nr_stack.setEnabled(c.noise_reduction)
            self._obs_nr_stack.setCurrentIndex(1 if c.nr_mode == "speex" else 0)
            self._nr_rnnoise_btn.setChecked(c.nr_mode != "speex")
            self._nr_speex_btn.setChecked(c.nr_mode == "speex")

            self._gate_btn.setChecked(c.gate_enabled)
            self._knob_gate_open.set_value_silent(c.gate_open_db)
            self._knob_gate_close.set_value_silent(c.gate_close_db)
            self._knob_gate_attack.set_value_silent(c.gate_attack_ms)
            self._knob_gate_hold.set_value_silent(c.gate_hold_ms)
            self._knob_gate_release.set_value_silent(c.gate_release_ms)
            for g_k in (
                self._knob_gate_open,
                self._knob_gate_close,
                self._knob_gate_attack,
                self._knob_gate_hold,
                self._knob_gate_release,
            ):
                g_k.setEnabled(c.gate_enabled)

            for name, btn in self._mode_buttons.items():
                btn.setChecked(name == c.voice_mode)

            self._refresh_eq_widgets()
            self._refresh_button_styles()
        finally:
            self._updating_ui = False
        self._sync_hw_source_controls()

    def _refresh_eq_widgets(self) -> None:
        c = self._config
        bands = clamp_mic_eq_bands(c.eq_bands)
        self._eq_bypass_btn.blockSignals(True)
        self._auto_headroom_chk.blockSignals(True)
        self._hpf_slider.blockSignals(True)
        try:
            self._eq_bypass_btn.setChecked(c.eq_bypass)
            self._eq_bypass_btn.setText("Bypass EQ: ON" if c.eq_bypass else "Bypass EQ (A/B)")
            self._auto_headroom_chk.setChecked(c.auto_headroom)
            hpf_step = 0 if c.eq_hpf_hz <= 0 else max(1, min(13, round((c.eq_hpf_hz - 30) / 10)))
            self._hpf_slider.setValue(hpf_step)
            self._hpf_val_lbl.setText(
                f"Auto ({int(effective_mic_hpf_hz(c))})" if c.eq_hpf_hz <= 0 else f"{c.eq_hpf_hz} Hz"
            )
            for idx, (sl, lbl) in enumerate(zip(self._eq_band_sliders, self._eq_band_val_lbls)):
                val = bands[idx]
                sl.blockSignals(True)
                sl.setValue(round(val * 2.0))
                sl.blockSignals(False)
                lbl.setText(format_db_value(val))
            for pname, pinfo in MIC_VOCAL_EQ_PRESETS.items():
                p_bands = pinfo["bands"]
                p_hpf = int(pinfo.get("hpf_hz", 0))
                matched = (
                    all(abs(bands[i] - float(p_bands[i])) < 0.15 for i in range(len(bands)))
                    and int(c.eq_hpf_hz) == p_hpf
                )
                self._vocal_eq_preset_btns[pname].setChecked(matched)
        finally:
            self._eq_bypass_btn.blockSignals(False)
            self._auto_headroom_chk.blockSignals(False)
            self._hpf_slider.blockSignals(False)
        self._vocal_curve.set_response_state(
            bands,
            0.0,
            c.auto_headroom,
            c.enabled,
            c.eq_bypass,
        )

    def _refresh_button_styles(self) -> None:
        if self._config.enabled:
            self._enable_btn.setObjectName("ProtectToggleOn")
            self._enable_btn.setText("Consola: ACTIVA")
        else:
            self._enable_btn.setObjectName("ProtectToggleOff")
            self._enable_btn.setText("Consola: APAGADA")
        self._enable_btn.style().unpolish(self._enable_btn)
        self._enable_btn.style().polish(self._enable_btn)

        self._mute_btn.setText("MUTEADO" if self._config.muted else "Silenciar (Mute)")
        self._nr_btn.setText(
            "Aislar Voz: ACTIVO" if self._config.noise_reduction else "Aislar Voz: OFF"
        )
        self._gate_btn.setText(
            "Puerta: ACTIVA" if self._config.gate_enabled else "Puerta: APAGADA"
        )

    def _sync_hw_source_controls(self) -> None:
        src = self._config.target_source or str(self._source_combo.currentData() or "")
        vol = get_source_volume_pct(src) if (self._start_background and src) else 100
        self._hw_vol_slider.blockSignals(True)
        try:
            self._hw_vol_slider.setValue(max(10, min(120, vol)))
            self._hw_vol_lbl.setText(f"{vol}%")
        finally:
            self._hw_vol_slider.blockSignals(False)
        if "alsa_input.pci-" in src:
            self._analog_echo_warn.setText(
                "⚠ Jack analógico: si hay eco, baja Sensibilidad Física (~35%) o sube ABRIR"
            )
        else:
            self._analog_echo_warn.setText("")

    def refresh_sources(self) -> None:
        """Refresh physical microphone list in the combo box."""
        sources = list_physical_sources()
        self._updating_ui = True
        try:
            self._source_combo.clear()
            selected_idx = 0
            for idx, src in enumerate(sources):
                tag = (
                    " (V8S)"
                    if ("v8s" in src.name.lower() and "v8s" not in src.description.lower())
                    else ""
                )
                self._source_combo.addItem(f"{src.description}{tag}", userData=src.name)
                if src.name == self._config.target_source:
                    selected_idx = idx
                elif not self._config.target_source and "v8s" in src.name.lower():
                    selected_idx = idx
            if sources:
                self._source_combo.setCurrentIndex(selected_idx)
                if not self._config.target_source:
                    self._config.target_source = str(self._source_combo.currentData() or "")
            else:
                self._source_combo.addItem("Sin micrófonos físicos detectados", userData="")
        finally:
            self._updating_ui = False
        self._sync_hw_source_controls()

    def _ensure_meter_running(self) -> None:
        if not self._start_background or not self.isVisible():
            return
        target = MIC_SOURCE_NAME if self._config.enabled else (
            self._config.target_source or str(self._source_combo.currentData() or "")
        )
        if not target:
            return
        if self._meter_thread is None:
            self._meter_thread = _MicLevelThread(target, self)
            self._meter_thread.level_ready.connect(self._on_meter_level)
            self._meter_thread.start()
        else:
            self._meter_thread.set_device(target)

    def _on_meter_level(self, level: float) -> None:
        self._meter.set_level(level, muted=self._config.muted)

    def _sync_config_from_knobs(self, *, sender=None) -> bool:
        """Copy knob values into config; return True if Monitor crossed zero boundary."""
        prev_mon = self._config.monitor_pct
        self._config.mic_gain_pct = self._knob_mic.value()
        self._config.echo_pct = self._knob_echo.value()
        self._config.treble_db = round(self._knob_treble.scaled_value(), 1)
        self._config.mid_db = round(self._knob_mid.scaled_value(), 1)
        self._config.bass_db = round(self._knob_bass.scaled_value(), 1)
        if sender in (self._knob_bass, self._knob_mid, self._knob_treble):
            self._config.eq_bands = macro_to_eq_bands(
                self._config.bass_db,
                self._config.mid_db,
                self._config.treble_db,
            )
        self._config.record_pct = self._knob_record.value()
        self._config.monitor_pct = self._knob_monitor.value()
        self._config.comp_pct = self._knob_comp.value()
        self._config.rnnoise_vad_pct = self._knob_rnnoise_vad.value()
        self._config.speex_level_db = self._knob_speex.value()
        self._config.gate_open_db = self._knob_gate_open.value()
        self._config.gate_close_db = self._knob_gate_close.value()
        self._config.gate_attack_ms = self._knob_gate_attack.value()
        self._config.gate_hold_ms = self._knob_gate_hold.value()
        self._config.gate_release_ms = self._knob_gate_release.value()
        self._config.sanitized()
        return (prev_mon == 0) != (self._config.monitor_pct == 0)

    def _on_any_knob_changed(self, _val: int) -> None:
        if self._updating_ui:
            return
        sender = self.sender()
        mon_toggled = self._sync_config_from_knobs(sender=sender)
        gate_or_nr_knobs = (
            self._knob_rnnoise_vad,
            self._knob_speex,
            self._knob_gate_open,
            self._knob_gate_close,
            self._knob_gate_attack,
            self._knob_gate_hold,
            self._knob_gate_release,
        )
        if sender not in gate_or_nr_knobs:
            self._config.voice_mode = "Personalizado"
            for btn in self._mode_buttons.values():
                btn.setChecked(False)
        if sender in (self._knob_bass, self._knob_mid, self._knob_treble):
            self._refresh_eq_widgets()
        self._save_timer.start()
        if self._config.enabled:
            if mon_toggled:
                self._apply_backend_full()
            else:
                self._live_timer.start()

    def _sync_macro_knobs_from_eq(self) -> None:
        bass_db, mid_db, treble_db = sync_macros_from_eq_bands(self._config.eq_bands)
        self._config.bass_db = bass_db
        self._config.mid_db = mid_db
        self._config.treble_db = treble_db
        self._updating_ui = True
        try:
            self._knob_bass.set_scaled_silent(bass_db)
            self._knob_mid.set_scaled_silent(mid_db)
            self._knob_treble.set_scaled_silent(treble_db)
            self._config.voice_mode = "Personalizado"
            for btn in self._mode_buttons.values():
                btn.setChecked(False)
        finally:
            self._updating_ui = False

    def _on_eq_slider_changed(self, idx: int, raw_half_db: int) -> None:
        if self._updating_ui:
            return
        self._on_eq_band_changed(idx, raw_half_db / 2.0)

    def _on_eq_band_changed(self, idx: int, db: float) -> None:
        if not (0 <= idx < len(MIC_EQ_FREQS)):
            return
        bands = clamp_mic_eq_bands(self._config.eq_bands)
        bands[idx] = round(max(-12.0, min(12.0, float(db))), 1)
        self._config.eq_bands = bands
        self._sync_macro_knobs_from_eq()
        self._refresh_eq_widgets()
        self._save_timer.start()
        if self._config.enabled:
            self._live_timer.start()

    def _on_eq_band_reset(self, idx: int) -> None:
        self._on_eq_band_changed(idx, 0.0)

    def _on_hpf_slider_changed(self, step: int) -> None:
        if self._updating_ui:
            return
        self._config.eq_hpf_hz = 0 if step <= 0 else (30 + int(step) * 10)
        self._config.sanitized()
        self._refresh_eq_widgets()
        self._save_timer.start()
        if self._config.enabled:
            self._live_timer.start()

    def _on_eq_bypass_toggled(self, checked: bool) -> None:
        if self._updating_ui:
            return
        self._config.eq_bypass = bool(checked)
        self._refresh_eq_widgets()
        self._save_timer.start()
        if self._config.enabled:
            self._live_timer.start()

    def _on_auto_headroom_toggled(self, checked: bool) -> None:
        if self._updating_ui:
            return
        self._config.auto_headroom = bool(checked)
        self._refresh_eq_widgets()
        self._save_timer.start()
        if self._config.enabled:
            self._live_timer.start()

    def _on_vocal_preset_clicked(self, name: str) -> None:
        preset = MIC_VOCAL_EQ_PRESETS.get(name)
        if not preset or self._updating_ui:
            return
        self._config.eq_bands = clamp_mic_eq_bands(preset["bands"])
        self._config.eq_hpf_hz = int(preset.get("hpf_hz", 0))
        self._config.eq_bypass = False
        self._sync_macro_knobs_from_eq()
        self._refresh_eq_widgets()
        save_mic_config(self._config)
        if self._config.enabled:
            self._live_timer.start()

    def _on_eq_flat_clicked(self) -> None:
        self._on_vocal_preset_clicked("Plano")

    def _stop_ab_proc(self) -> None:
        self._ab_timer.stop()
        proc = self._ab_proc
        self._ab_proc = None
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=0.5)
            except (OSError, subprocess.TimeoutExpired):
                try:
                    proc.kill()
                except OSError:
                    pass
        self._ab_mode = ""
        self._ab_rec_btn.setText("🎙 Probar 4s")
        self._ab_play_btn.setText("▶ Escuchar")
        self._ab_play_btn.setEnabled(self._ab_wav_path.exists() and self._ab_wav_path.stat().st_size > 44)

    def _on_ab_record_clicked(self) -> None:
        if self._ab_mode == "recording":
            self._stop_ab_proc()
            self._ab_status_lbl.setText("Grabación lista · pulsa ▶ Escuchar")
            return
        self._stop_ab_proc()
        rec_bin = shutil.which("pw-record") or shutil.which("parecord")
        if not rec_bin:
            self._ab_status_lbl.setText("Falta pw-record/parecord")
            return
        src = MIC_SOURCE_NAME if self._config.enabled else (
            self._config.target_source or str(self._source_combo.currentData() or "")
        )
        if not src:
            self._ab_status_lbl.setText("Sin micrófono disponible")
            return
        self._ab_wav_path.parent.mkdir(parents=True, exist_ok=True)
        cmd = (
            [rec_bin, f"--target={src}", "--rate=48000", "--channels=1", str(self._ab_wav_path)]
            if rec_bin.endswith("pw-record")
            else [rec_bin, f"--device={src}", "--rate=48000", "--channels=1", "--file-format=wav", str(self._ab_wav_path)]
        )
        try:
            self._ab_proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            self._ab_status_lbl.setText("No se pudo iniciar grabación")
            return
        self._ab_mode = "recording"
        self._ab_countdown_ms = 4000
        self._ab_rec_btn.setText("⏹ Detener (4.0s)")
        self._ab_play_btn.setEnabled(False)
        self._ab_status_lbl.setText("Habla ahora para probar tu voz...")
        self._ab_timer.start()

    def _on_ab_play_clicked(self) -> None:
        if self._ab_mode == "playing":
            self._stop_ab_proc()
            self._ab_status_lbl.setText("Reproducción detenida")
            return
        if not self._ab_wav_path.exists():
            return
        self._stop_ab_proc()
        play_bin = shutil.which("pw-play") or shutil.which("paplay")
        if not play_bin:
            self._ab_status_lbl.setText("Falta pw-play/paplay")
            return
        try:
            self._ab_proc = subprocess.Popen(
                [play_bin, str(self._ab_wav_path)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError:
            self._ab_status_lbl.setText("No se pudo reproducir")
            return
        self._ab_mode = "playing"
        self._ab_play_btn.setText("⏹ Detener")
        self._ab_status_lbl.setText("Reproduciendo prueba A/B...")
        self._ab_timer.start()

    def _on_ab_tick(self) -> None:
        if self._ab_mode == "recording":
            self._ab_countdown_ms = max(0, self._ab_countdown_ms - 120)
            if self._ab_countdown_ms <= 0 or (self._ab_proc is not None and self._ab_proc.poll() is not None):
                self._stop_ab_proc()
                self._ab_status_lbl.setText(
                    "Grabación lista · pulsa ▶ Escuchar" if self._ab_play_btn.isEnabled() else "Sin audio"
                )
                return
            self._ab_rec_btn.setText(f"⏹ Detener ({self._ab_countdown_ms / 1000.0:.1f}s)")
        elif self._ab_mode == "playing":
            if self._ab_proc is None or self._ab_proc.poll() is not None:
                self._stop_ab_proc()
                self._ab_status_lbl.setText("Prueba finalizada")

    def _on_mode_clicked(self, mode_name: str) -> None:
        if self._updating_ui:
            return
        apply_preset_to_config(self._config, mode_name)
        self._apply_config_to_ui()
        save_mic_config(self._config)
        if self._config.enabled:
            self._apply_backend_full()

    def _on_reset_clicked(self) -> None:
        self._config.mic_gain_pct = 100
        self._config.record_pct = 100
        self._config.monitor_pct = 0
        self._config.muted = False
        self._config.noise_reduction = True
        self._config.nr_mode = "rnnoise"
        self._config.speex_level_db = -30
        self._config.rnnoise_vad_pct = 45
        self._config.gate_enabled = True
        self._config.gate_open_db = -30
        self._config.gate_close_db = -38
        self._config.gate_attack_ms = 20
        self._config.gate_hold_ms = 200
        self._config.gate_release_ms = 160
        apply_preset_to_config(self._config, "Primal Sound")
        self._apply_config_to_ui()
        save_mic_config(self._config)
        if self._config.enabled:
            self._apply_backend_full()

    def _on_nr_mode_selected(self, mode: str) -> None:
        if self._updating_ui:
            return
        self._config.nr_mode = "speex" if mode == "speex" else "rnnoise"
        self._config.noise_reduction = True
        self._apply_config_to_ui()
        save_mic_config(self._config)
        if self._config.enabled:
            self._apply_backend_full()

    def _on_nr_toggled(self, checked: bool) -> None:
        if self._updating_ui:
            return
        self._config.noise_reduction = bool(checked)
        self._obs_nr_stack.setEnabled(self._config.noise_reduction)
        self._refresh_button_styles()
        save_mic_config(self._config)
        if self._config.enabled:
            self._apply_backend_full()

    def _on_gate_toggled(self, checked: bool) -> None:
        if self._updating_ui:
            return
        self._config.gate_enabled = bool(checked)
        for g_k in (
            self._knob_gate_open,
            self._knob_gate_close,
            self._knob_gate_attack,
            self._knob_gate_hold,
            self._knob_gate_release,
        ):
            g_k.setEnabled(self._config.gate_enabled)
        self._refresh_button_styles()
        save_mic_config(self._config)
        if self._config.enabled:
            self._live_timer.start()

    def _on_hw_vol_changed(self, value: int) -> None:
        if self._updating_ui:
            return
        self._hw_vol_lbl.setText(f"{value}%")
        src = self._config.target_source or str(self._source_combo.currentData() or "")
        if self._start_background and src:
            set_source_volume_pct(src, value)

    def _on_mute_toggled(self, checked: bool) -> None:
        if self._updating_ui:
            return
        self._config.muted = bool(checked)
        self._refresh_button_styles()
        save_mic_config(self._config)
        if self._config.enabled:
            self._live_timer.start()
        self._meter.set_level(0.0, muted=self._config.muted)

    def _on_enable_toggled(self, checked: bool) -> None:
        if self._updating_ui:
            return
        self._config.enabled = bool(checked)
        self._refresh_button_styles()
        self._refresh_eq_widgets()
        save_mic_config(self._config)
        self._apply_backend_full()
        self._ensure_meter_running()

    def _on_restart_mic_service(self) -> None:
        self._backend_note.setText("Reiniciando servicio de micrófono V8S...")
        ok, msg = run_service_action("restart", MIC_SERVICE_NAME)
        self._backend_note.setText(
            "Servicio de micrófono reiniciado." if ok else msg
        )
        if ok:
            QTimer.singleShot(450, self.refresh_sources)

    def _on_source_changed(self, _index: int) -> None:
        if self._updating_ui:
            return
        data = str(self._source_combo.currentData() or "")
        if data:
            self._config.target_source = data
            self._sync_hw_source_controls()
            save_mic_config(self._config)
            if self._config.enabled:
                self._apply_backend_full()
            self._ensure_meter_running()

    def _flush_live_params(self) -> None:
        if not self._config.enabled:
            return
        from .mic_backend import apply_mic_live_params

        apply_mic_live_params(self._config)

    def _save_only(self) -> None:
        save_mic_config(self._config)

    def _apply_theme_styles(self, pal: dict[str, str] | None = None) -> None:
        p = pal or theme.current()
        self._analog_echo_warn.setStyleSheet(f"color:{p['warn']}; font-size:11px;")
        self._status_pill.style().unpolish(self._status_pill)
        self._status_pill.style().polish(self._status_pill)
        self._enable_btn.style().unpolish(self._enable_btn)
        self._enable_btn.style().polish(self._enable_btn)
        self._meter.update()
        self._vocal_curve.update()
        for knob in self._all_knobs:
            knob.update()

    def _apply_backend_full(self) -> None:
        status: MicBackendStatus = start_or_update_mic(self._config)
        save_mic_config(self._config)
        self._backend_note.setText(status.message)
        if status.active:
            self._status_pill.setText("V8S ACTIVO")
            self._status_pill.setProperty("tone", "ok")
        else:
            self._status_pill.setText("Apagado")
            self._status_pill.setProperty("tone", "muted")
        self._status_pill.style().unpolish(self._status_pill)
        self._status_pill.style().polish(self._status_pill)
