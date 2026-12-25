"""High-precision 2D vector mouse visualizer (matching ControllerWidget aesthetics)."""

from __future__ import annotations

import math
import os
from pathlib import Path
import re
from typing import Callable

from PySide6.QtCore import Property, QByteArray, QEasingCurve, QPointF, QPropertyAnimation, QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QColorDialog,
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from .. import theme
from .animations import animate_dialog_entrance
from .x8se import X8SEMouseConfig

MOUSE_2D_ZONES: tuple[tuple[str, str], ...] = (
    ("shell_top", "Carcasa principal"),
    ("triggers", "Botones principales (L / R)"),
    ("base_shell", "Chasis inferior"),
    ("side_btns", "Botones laterales y DPI"),
    ("wheel_core", "Aros de la rueda"),
    ("wheel_rubber", "Goma estriada de la rueda"),
    ("skates", "Patines PTFE inferiores"),
    ("accents", "Puerto USB-C / Interruptor / Lente"),
    ("led_glow", "LED frontal e iluminación"),
)

DEFAULT_MOUSE_2D_COLORS: dict[str, str] = {
    "shell_top": "#ECEDF0",
    "triggers": "#F4F5F7",
    "base_shell": "#1B1D22",
    "side_btns": "#181A1F",
    "wheel_core": "#E6E8EC",
    "wheel_rubber": "#15171B",
    "skates": "#F1F5F9",
    "accents": "#323741",
    "led_glow": "#22D3EE",
}

MOUSE_2D_PRESETS: dict[str, dict[str, str]] = {
    "X8 SE Blanco": dict(DEFAULT_MOUSE_2D_COLORS),
    "Stealth Matte": {
        "shell_top": "#1E2126",
        "triggers": "#262A31",
        "base_shell": "#111317",
        "side_btns": "#343944",
        "wheel_core": "#3D434F",
        "wheel_rubber": "#0D0F12",
        "skates": "#ECEFF4",
        "accents": "#464D5B",
        "led_glow": "#10B981",
    },
    "Esmeralda Studio": {
        **DEFAULT_MOUSE_2D_COLORS,
        "shell_top": "#15181C",
        "triggers": "#1C2026",
        "base_shell": "#0B0D10",
        "side_btns": "#10B981",
        "wheel_core": "#10B981",
        "led_glow": "#34D399",
    },
    "Crimson Track": {
        **DEFAULT_MOUSE_2D_COLORS,
        "shell_top": "#1C1D22",
        "triggers": "#DC2626",
        "base_shell": "#101115",
        "side_btns": "#DC2626",
        "wheel_core": "#B91C1C",
        "led_glow": "#F43F5E",
    },
    "B7 Amber": {
        **DEFAULT_MOUSE_2D_COLORS,
        "shell_top": "#1C1D21",
        "triggers": "#26282E",
        "base_shell": "#101114",
        "side_btns": "#F59E0B",
        "wheel_core": "#D97706",
        "led_glow": "#FBBF24",
    },
}


def _mix_color(hex_a: str, hex_b: str, t: float) -> QColor:
    ca, cb = QColor(hex_a), QColor(hex_b)
    u = max(0.0, min(1.0, t))
    return QColor(
        round(ca.red() + (cb.red() - ca.red()) * u),
        round(ca.green() + (cb.green() - ca.green()) * u),
        round(ca.blue() + (cb.blue() - ca.blue()) * u),
    )


def _with_alpha(c: QColor, alpha: int) -> QColor:
    out = QColor(c)
    out.setAlpha(max(0, min(255, alpha)))
    return out


class MouseColorsDialog(QDialog):
    """Per-component color picker and preset selector for the 2D mouse silhouette."""

    def __init__(
        self,
        initial_palette: dict[str, str],
        on_live_change: Callable[[dict[str, str]], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Colores del Mouse 2D")
        self.setMinimumSize(460, 520)
        self._palette = dict(DEFAULT_MOUSE_2D_COLORS)
        self._palette.update({k: v for k, v in (initial_palette or {}).items() if v})
        self._orig = dict(self._palette)
        self._cb = on_live_change
        self._swatches: dict[str, QPushButton] = {}
        self._build_ui()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        animate_dialog_entrance(self)

    def _build_ui(self) -> None:
        t = theme.current()
        self.setStyleSheet(
            f"QDialog {{ background: {t['win_bg']}; color: {t['text']}; }}"
            f"QLabel {{ color: {t['text']}; }}"
            f"QPushButton {{ background: {t['btn_bg']}; border: 1px solid {t['border']}; "
            f"border-radius: 6px; padding: 6px 12px; color: {t['text']}; font-weight: 600; }}"
            f"QPushButton:hover {{ border-color: {t['accent']}; background: {t['btn_hover']}; }}"
        )
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 14)
        root.setSpacing(12)

        hdr = QLabel("Personalizar acabados de la silueta 2D")
        hdr.setStyleSheet(f"font-size: 14px; font-weight: 700; color: {t['text']};")
        root.addWidget(hdr)

        preset_row = QHBoxLayout()
        preset_row.setSpacing(6)
        for name in MOUSE_2D_PRESETS:
            b = QPushButton(name)
            b.clicked.connect(lambda _c=False, n=name: self._apply_preset(n))
            preset_row.addWidget(b)
        root.addLayout(preset_row)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        body = QWidget()
        grid = QGridLayout(body)
        grid.setContentsMargins(2, 4, 2, 4)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(8)
        for idx, (zone_id, label) in enumerate(MOUSE_2D_ZONES):
            lbl = QLabel(label)
            btn = QPushButton(self._palette.get(zone_id, "#1E2126").upper())
            btn.setMinimumWidth(112)
            btn.clicked.connect(lambda _c=False, z=zone_id: self._pick_zone(z))
            self._swatches[zone_id] = btn
            grid.addWidget(lbl, idx, 0)
            grid.addWidget(btn, idx, 1)
        scroll.setWidget(body)
        root.addWidget(scroll, 1)
        self._refresh_swatches()

        foot = QHBoxLayout()
        foot.addStretch(1)
        b_cancel = QPushButton("Cancelar")
        b_cancel.clicked.connect(self._on_cancel)
        b_ok = QPushButton("Guardar acabado")
        b_ok.setStyleSheet(
            f"QPushButton {{ background: {t['accent']}; border: 1px solid {t['accent_bright']}; "
            "color: #FFFFFF; font-weight: 700; border-radius: 6px; padding: 6px 14px; }}"
        )
        b_ok.clicked.connect(self.accept)
        foot.addWidget(b_cancel)
        foot.addWidget(b_ok)
        root.addLayout(foot)

    def _refresh_swatches(self) -> None:
        bdr = theme.color("border_hover")
        for zone_id, btn in self._swatches.items():
            hx = self._palette.get(zone_id, "#1E2126")
            c = QColor(hx)
            lum = 0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()
            fg = "#111317" if lum > 145 else "#F4F4F5"
            btn.setText(hx.upper())
            btn.setStyleSheet(
                f"QPushButton {{ background: {hx}; color: {fg}; border: 1px solid {bdr}; "
                "border-radius: 6px; padding: 5px 10px; font-family: 'JetBrains Mono', monospace; font-weight: 700; }}"
            )

    def _apply_preset(self, name: str) -> None:
        self._palette = dict(MOUSE_2D_PRESETS[name])
        self._refresh_swatches()
        if self._cb:
            self._cb(dict(self._palette))

    def _pick_zone(self, zone_id: str) -> None:
        col = QColorDialog.getColor(QColor(self._palette.get(zone_id, "#1E2126")), self, f"Color: {zone_id}")
        if col.isValid():
            self._palette[zone_id] = col.name()
            self._refresh_swatches()
            if self._cb:
                self._cb(dict(self._palette))

    def _on_cancel(self) -> None:
        if self._cb:
            self._cb(dict(self._orig))
        self.reject()

    def palette_dict(self) -> dict[str, str]:
        return dict(self._palette)


class Mouse2DWidget(QWidget):
    """Studio 2D vector mouse visualizer faithfully modeled after reference photos."""

    palette_changed = Signal(dict)
    slot_clicked = Signal(str)
    slot_targets_changed = Signal(dict)

    LOGICAL_W = 1000.0
    LOGICAL_H = 620.0

    def __init__(self, parent: QWidget | None = None, *, gunsmith_mode: bool = True) -> None:
        super().__init__(parent)
        self.setMinimumSize(460, 320)
        self.setMouseTracking(True)
        self._gunsmith_mode = bool(gunsmith_mode)
        self._model_id: str = "attack_shark_x8_se"
        self._model_display_name: str = "Attack Shark X8 SE"
        self._view_preset: str = "studio"  # "studio" | "top" | "side" | "bottom" | "front"
        self._selected_slot: str = ""
        self._cfg = X8SEMouseConfig()
        self._palette: dict[str, str] = dict(DEFAULT_MOUSE_2D_COLORS)
        self._connected: bool = False
        self._compatible_verified: bool = False
        self._battery_pct: int | None = None
        self._show_callout_lines: bool = True
        self._hud_safe_bounds: tuple[float, float, float, float, float] = (0.14, 0.86, 0.18, 0.82, 168.0)

        self._hit_regions: list[tuple[str, QPainterPath]] = []
        self._last_targets: dict[str, dict[str, float]] = {}
        self._anchor_pts_widget: dict[str, QPointF] = {}
        self._svg_raw_text: str | None = None
        self._svg_cache_key: tuple[str, str, str] | None = None
        self._svg_renderer: QSvgRenderer | None = None

        self._shift_factor: float = 0.0
        self._callout_progress: float = 1.0
        self._shift_anim: QPropertyAnimation | None = None
        self._callout_anim: QPropertyAnimation | None = None

    def _get_shift_factor(self) -> float:
        return self._shift_factor

    def _set_shift_factor(self, val: float) -> None:
        clamped = max(0.0, min(1.0, float(val)))
        if abs(clamped - self._shift_factor) > 1e-4:
            self._shift_factor = clamped
            self.update()

    shiftFactor = Property(float, _get_shift_factor, _set_shift_factor)

    def _get_callout_progress(self) -> float:
        return self._callout_progress

    def _set_callout_progress(self, val: float) -> None:
        clamped = max(0.0, min(1.0, float(val)))
        if abs(clamped - self._callout_progress) > 1e-4:
            self._callout_progress = clamped
            self.update()

    calloutProgress = Property(float, _get_callout_progress, _set_callout_progress)

    def replay_callout_animation(self, duration_ms: int = 340) -> None:
        """Smoothly animate leader lines drawing outward from mouse anchors."""
        if self._callout_anim is not None:
            self._callout_anim.stop()
            self._callout_anim.deleteLater()
            self._callout_anim = None
        if os.environ.get("QT_QPA_PLATFORM", "").strip().lower() == "offscreen":
            self._callout_progress = 1.0
            self.update()
            return
        self._callout_progress = 0.0
        anim = QPropertyAnimation(self, b"calloutProgress", self)
        anim.setDuration(duration_ms)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._callout_anim = anim
        anim.finished.connect(lambda: setattr(self, "_callout_anim", None))
        anim.start()

    def set_model(self, model_id: str, display_name: str) -> None:
        self._model_id = str(model_id or "attack_shark_x8_se")
        self._model_display_name = str(display_name or "Attack Shark X8 SE")
        self.update()

    def set_palette(self, palette: dict[str, str], emit_signal: bool = False) -> None:
        merged = dict(DEFAULT_MOUSE_2D_COLORS)
        for k, v in (palette or {}).items():
            if k in merged and isinstance(v, str) and v:
                merged[k] = v
        self._palette = merged
        self.update()
        if emit_signal:
            self.palette_changed.emit(dict(self._palette))

    def current_palette(self) -> dict[str, str]:
        return dict(self._palette)

    def open_color_customizer(self) -> None:
        dlg = MouseColorsDialog(
            self._palette,
            on_live_change=lambda p: self.set_palette(p, emit_signal=False),
            parent=self,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.set_palette(dlg.palette_dict(), emit_signal=True)

    def set_view_preset(self, preset: str) -> None:
        valid = {"studio", "top", "side", "bottom", "front"}
        self._view_preset = preset if preset in valid else "studio"
        self.update()

    def set_camera_preset(self, preset: str) -> None:
        """Alias compatible with Gunsmith preset bar ('iso' -> 'studio')."""
        mapped = "studio" if preset in ("iso", "studio", "") else preset
        self.set_view_preset(mapped)

    def focus_slot(self, slot_id: str) -> None:
        self._selected_slot = str(slot_id or "")
        # Always stay in crisp dual-view studio layout (never jump to legacy procedural views)
        self._view_preset = "studio"
        target_shift = 1.0 if self._selected_slot else 0.0
        if self._shift_anim is not None:
            self._shift_anim.stop()
            self._shift_anim.deleteLater()
            self._shift_anim = None
        if os.environ.get("QT_QPA_PLATFORM", "").strip().lower() == "offscreen":
            self._shift_factor = target_shift
            self.update()
            return
        anim = QPropertyAnimation(self, b"shiftFactor", self)
        anim.setDuration(230)
        anim.setStartValue(self._shift_factor)
        anim.setEndValue(target_shift)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._shift_anim = anim
        anim.finished.connect(lambda: setattr(self, "_shift_anim", None))
        anim.start()
        self.update()

    def set_mouse_state(
        self,
        cfg: X8SEMouseConfig,
        *,
        connected: bool,
        compatible_verified: bool,
        battery_pct: int | None = None,
    ) -> None:
        self._cfg = cfg.normalized()
        self._connected = bool(connected)
        self._compatible_verified = bool(compatible_verified)
        self._battery_pct = battery_pct
        self.update()

    def set_callout_lines_visible(self, visible: bool) -> None:
        was_vis = self._show_callout_lines
        self._show_callout_lines = bool(visible)
        if not self._show_callout_lines:
            if self._callout_anim is not None:
                self._callout_anim.stop()
                self._callout_anim.deleteLater()
                self._callout_anim = None
            self._callout_progress = 0.0
            self.update()
        elif not was_vis:
            self.replay_callout_animation()
        else:
            self.update()

    def set_hud_safe_bounds(
        self, min_rx: float, max_rx: float, top_ry: float, bot_ry: float, pin_w: float
    ) -> None:
        self._hud_safe_bounds = (min_rx, max_rx, top_ry, bot_ry, pin_w)
        self.update()

    # ── Geometry Helpers ──

    def _transform_params(self) -> tuple[float, float, float]:
        w = max(1.0, float(self.width()))
        h = max(1.0, float(self.height()))
        # Reserve top 105px & bottom 58px for HUD bars when gunsmith_mode is True
        pad_t = 92.0 if self._gunsmith_mode else 16.0
        pad_b = 54.0 if self._gunsmith_mode else 16.0
        usable_h = max(120.0, h - pad_t - pad_b)
        scale = min((w - 32.0) / self.LOGICAL_W, usable_h / self.LOGICAL_H)
        ox = (w - self.LOGICAL_W * scale) * 0.5
        oy = pad_t + (usable_h - self.LOGICAL_H * scale) * 0.5
        return scale, ox, oy

    def _l2w(self, lx: float, ly: float, scale: float, ox: float, oy: float) -> QPointF:
        return QPointF(ox + lx * scale, oy + ly * scale)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position()
            for slot_id, path in self._hit_regions:
                if path.contains(pos):
                    self.slot_clicked.emit(slot_id)
                    return
        super().mousePressEvent(event)

    def paintEvent(self, _event) -> None:
        t = theme.current()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        w, h = float(self.width()), float(self.height())
        self._draw_studio_backdrop(p, w, h, t)

        scale, ox, oy = self._transform_params()
        p.save()
        p.translate(ox, oy)
        p.scale(scale, scale)

        self._draw_esd_calibration_mat(p, t)
        self._hit_regions.clear()
        anchors_logical: dict[str, QPointF] = {}

        if self._view_preset == "bottom":
            anchors_logical = self._draw_x8se_bottom_view(p, QPointF(500.0, 310.0), 470.0)
        elif self._view_preset == "front":
            anchors_logical = self._draw_x8se_front_view(p, QPointF(500.0, 325.0), 460.0)
        elif self._view_preset in ("top", "side", "studio"):
            anchors_logical = self._draw_x8se_svg_view(p, self._view_preset)
        else:
            anchors_logical = self._draw_x8se_svg_view(p, "studio")

        p.restore()

        # Convert hit regions & anchors to widget pixel space
        self._hit_regions = [
            (sid, QPainterPath(path)) for sid, path in self._hit_regions
        ]
        # Transform hit regions from logical -> widget space cleanly
        from PySide6.QtGui import QTransform
        xform = QTransform()
        xform.translate(ox, oy)
        xform.scale(scale, scale)
        self._hit_regions = [(sid, xform.map(path)) for sid, path in self._hit_regions]

        self._anchor_pts_widget = {
            sid: QPointF(ox + pt.x() * scale, oy + pt.y() * scale)
            for sid, pt in anchors_logical.items()
        }

        if self._gunsmith_mode and self._anchor_pts_widget:
            targets = self._recompute_pin_targets(w, h, t)
            if self._show_callout_lines:
                self._draw_callout_lines(p, targets, t)
            if targets != self._last_targets:
                self._last_targets = targets
                self.slot_targets_changed.emit(targets)

    # ── Studio Backdrop & ESD Mat (Neutral carbon, zero blueish wash) ──

    def _draw_studio_backdrop(self, p: QPainter, w: float, h: float, t: dict[str, str]) -> None:
        bg = QColor(t["bg"] if "bg" in t else t["win_bg"])
        grad = QLinearGradient(0, 0, 0, h)
        grad.setColorAt(0.0, bg.lighter(118))
        grad.setColorAt(0.6, bg.lighter(106))
        grad.setColorAt(1.0, bg)
        p.fillRect(QRectF(0, 0, w, h), grad)

        rad = QRadialGradient(w * 0.5, h * 0.48, max(w, h) * 0.58)
        rad.setColorAt(0.0, _with_alpha(bg.lighter(142), 145))
        rad.setColorAt(0.55, _with_alpha(bg.lighter(115), 55))
        rad.setColorAt(1.0, _with_alpha(bg, 0))
        p.fillRect(QRectF(0, 0, w, h), rad)

    def _draw_esd_calibration_mat(self, p: QPainter, t: dict[str, str]) -> None:
        mat_rect = QRectF(55.0, 28.0, 890.0, 564.0)
        p.setPen(QPen(_with_alpha(QColor(t["border_hover"]), 130), 1.4))
        p.setBrush(_with_alpha(QColor(t["panel_bg"]), 155))
        p.drawRoundedRect(mat_rect, 18.0, 18.0)

        # Fine ESD grid
        grid_c = _with_alpha(QColor(t["muted"]), 24)
        p.setPen(QPen(grid_c, 1.0))
        gx = 95.0
        while gx < 915.0:
            p.drawLine(QPointF(gx, 46.0), QPointF(gx, 574.0))
            gx += 40.0
        gy = 56.0
        while gy < 570.0:
            p.drawLine(QPointF(72.0, gy), QPointF(928.0, gy))
            gy += 40.0

        # Subtle center reticle rings
        p.setPen(QPen(_with_alpha(QColor(t["muted"]), 36), 1.2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QPointF(500.0, 310.0), 165.0, 165.0)
        p.drawEllipse(QPointF(500.0, 310.0), 245.0, 245.0)

        # Live DPI / Hz technical watermark on bottom-right corner of mat
        act_dpi = self._cfg.dpi_stages[max(0, min(7, self._cfg.active_dpi_stage - 1))]
        p.setPen(_with_alpha(QColor(t["muted"]), 155))
        p.setFont(QFont("JetBrains Mono", 11, QFont.Weight.Bold))
        p.drawText(
            QRectF(620.0, 548.0, 305.0, 32.0),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            f"{self._model_display_name.upper()} · {act_dpi} DPI · {self._cfg.polling_rate_hz} Hz",
        )

    # ── User Vectorized X8 SE SVG + Real Traced Contour Curves ──

    _X8SE_SVG_PATH = Path(__file__).resolve().parent.parent.parent / "assets" / "x8 SE.svg"

    # Normalized half-width (hw / L) traced directly from X8 SE orthographic reference
    _X8SE_TOP_CONTOUR: tuple[tuple[float, float], ...] = (
        (-1.000, 0.055),
        (-0.970, 0.106),
        (-0.940, 0.138),
        (-0.910, 0.165),
        (-0.880, 0.186),
        (-0.850, 0.206),
        (-0.820, 0.220),
        (-0.790, 0.228),
        (-0.760, 0.233),
        (-0.700, 0.241),
        (-0.610, 0.246),
        (-0.500, 0.245),
        (-0.350, 0.247),
        (-0.200, 0.245),
        (0.000, 0.242),
        (0.200, 0.241),
        (0.350, 0.246),
        (0.450, 0.249),
        (0.550, 0.245),
        (0.650, 0.237),
        (0.700, 0.229),
        (0.750, 0.217),
        (0.800, 0.200),
        (0.850, 0.180),
        (0.900, 0.149),
        (0.950, 0.110),
        (1.000, 0.025),
    )

    def _get_x8se_svg_renderer(self, vb: QRectF) -> QSvgRenderer | None:
        if not self._X8SE_SVG_PATH.exists():
            return None
        if self._svg_raw_text is None:
            raw = self._X8SE_SVG_PATH.read_text(encoding="utf-8", errors="replace")
            raw = re.sub(r'<path id="Path 8"[^>]*/>', "", raw)
            self._svg_raw_text = raw

        led_hex = self._effective_led_color().name().lower()
        shell_hex = QColor(self._palette["shell_top"]).name().lower()
        vb_str = f"{vb.left():.0f} {vb.top():.0f} {vb.width():.0f} {vb.height():.0f}"
        key = (shell_hex, led_hex, vb_str)
        if self._svg_cache_key == key and self._svg_renderer is not None:
            return self._svg_renderer

        c_shell = QColor(shell_hex)
        default_white = shell_hex == "#ecedf0" or shell_hex in ("#ffffff", "#f4f5f7")

        def patch_style(m: re.Match[str]) -> str:
            cls, body = m.group(1), m.group(2)
            fm = re.search(r"fill:\s*(#[0-9a-fA-F]{6})", body)
            if not fm:
                return m.group(0)
            hx = fm.group(1).lower()
            idx = int(cls[1:])
            if cls in ("s21", "s22", "s29"):
                hx = led_hex
                return f".{cls} {{ fill: {hx}; stroke: none; }}"
            if not default_white and (idx >= 23 or cls == "s3"):
                # Multiply light shading tones cleanly with custom shell tint
                orig = QColor(hx)
                tinted = QColor(
                    round(c_shell.red() * (orig.red() / 255.0)),
                    round(c_shell.green() * (orig.green() / 255.0)),
                    round(c_shell.blue() * (orig.blue() / 255.0)),
                )
                hx = tinted.name().lower()
            if idx >= 26 or cls == "s3":
                # Bridge subpixel Photopea band gaps on shell only; keep dark/mid anti-alias paths unstroked
                return f".{cls} {{ fill: {hx}; stroke: {hx}; stroke-width: 1.85px; stroke-linejoin: round; }}"
            return f".{cls} {{ fill: {hx}; stroke: none; }}"

        patched = re.sub(r"\.(s\d+)\s*\{([^}]*)\}", patch_style, self._svg_raw_text)
        patched = re.sub(r'viewBox="[^"]+"', f'viewBox="{vb_str}"', patched, count=1)
        patched = re.sub(r'width="[^"]+"', f'width="{vb.width():.0f}"', patched, count=1)
        patched = re.sub(r'height="[^"]+"', f'height="{vb.height():.0f}"', patched, count=1)
        ren = QSvgRenderer(QByteArray(patched.encode("utf-8")))
        if not ren.isValid():
            return None
        self._svg_renderer = ren
        self._svg_cache_key = key
        return ren

    def _draw_x8se_svg_view(self, p: QPainter, mode: str) -> dict[str, QPointF]:
        """Render the user's vectorized Photopea SVG with dynamic LED & non-overlapping callouts."""
        sf = self._shift_factor
        if mode == "top":
            vb = QRectF(250.0, 205.0, 560.0, 1090.0)
            shift_x = -80.0 * sf
            tgt = QRectF(500.0 + shift_x - 138.0, 42.0, 276.0, 536.0)
        elif mode == "side":
            vb = QRectF(835.0, 205.0, 415.0, 1090.0)
            shift_x = -80.0 * sf
            tgt = QRectF(500.0 + shift_x - 102.0, 42.0, 204.0, 536.0)
        else:
            vb = QRectF(250.0, 205.0, 1005.0, 1090.0)
            shift_x = -72.0 * sf
            tgt = QRectF(500.0 + shift_x - 246.0, 42.0, 492.0, 534.0)

        ren = self._get_x8se_svg_renderer(vb)
        if ren is None:
            return self._draw_x8se_top_view(p, QPointF(500.0, 310.0), 475.0)

        def map_svg(sx: float, sy: float) -> QPointF:
            return QPointF(
                tgt.left() + ((sx - vb.left()) / vb.width()) * tgt.width(),
                tgt.top() + ((sy - vb.top()) / vb.height()) * tgt.height(),
            )

        p.save()
        p.setClipRect(tgt)
        ren.render(p, tgt)
        p.restore()

        # Subtle live LED glow on the front indicator bar (SVG coords 533, 281)
        if mode in ("studio", "top"):
            led_pt = map_svg(533.0, 281.0)
            c_led = self._effective_led_color()
            glow = QRadialGradient(led_pt, 20.0)
            glow.setColorAt(0.0, _with_alpha(c_led, 130))
            glow.setColorAt(1.0, _with_alpha(c_led, 0))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(glow)
            p.drawEllipse(led_pt, 20.0, 12.0)

        # Register intuitive clickable hit zones over the rendered SVG
        if mode == "side":
            for sid, r_svg in (
                ("buttons", QRectF(955.0, 520.0, 95.0, 320.0)),
                ("dpi", QRectF(1070.0, 330.0, 120.0, 175.0)),
                ("polling", QRectF(920.0, 220.0, 260.0, 310.0)),
                ("colors", QRectF(900.0, 840.0, 320.0, 420.0)),
                ("sensor", QRectF(860.0, 340.0, 65.0, 850.0)),
            ):
                tl = map_svg(r_svg.left(), r_svg.top())
                br = map_svg(r_svg.right(), r_svg.bottom())
                hp = QPainterPath()
                hp.addRect(QRectF(tl, br))
                self._hit_regions.append((sid, hp))
            return {
                "power_led": map_svg(950.0, 310.0),
                "dpi": map_svg(1125.0, 415.0),
                "polling": map_svg(1065.0, 515.0),
                "buttons": map_svg(1002.0, 610.0),
                "sensor": map_svg(885.0, 860.0),
                "colors": map_svg(1080.0, 960.0),
            }

        if mode == "top":
            zones = (
                ("power_led", QRectF(495.0, 250.0, 76.0, 60.0)),
                ("dpi", QRectF(490.0, 330.0, 86.0, 195.0)),
                ("polling", QRectF(565.0, 250.0, 215.0, 390.0)),
                ("buttons", QRectF(260.0, 520.0, 45.0, 310.0)),
                ("colors", QRectF(285.0, 650.0, 490.0, 600.0)),
            )
            for sid, r_svg in zones:
                tl = map_svg(r_svg.left(), r_svg.top())
                br = map_svg(r_svg.right(), r_svg.bottom())
                hp = QPainterPath()
                hp.addRect(QRectF(tl, br))
                self._hit_regions.append((sid, hp))
            return {
                "power_led": map_svg(533.0, 281.0),
                "dpi": map_svg(533.0, 425.0),
                "polling": map_svg(660.0, 465.0),
                "buttons": map_svg(276.0, 605.0),
                "sensor": map_svg(505.0, 770.0),
                "colors": map_svg(570.0, 880.0),
            }

        # Studio split view:
        #   Left mouse (Top view):  power_led (top), polling (mid), sensor (bottom)
        #   Right mouse (Side view): dpi (top), buttons (mid), colors (bottom)
        zones = (
            ("power_led", QRectF(495.0, 250.0, 76.0, 60.0)),
            ("polling", QRectF(315.0, 320.0, 200.0, 250.0)),
            ("sensor", QRectF(320.0, 620.0, 420.0, 480.0)),
            ("dpi", QRectF(940.0, 255.0, 210.0, 215.0)),
            ("buttons", QRectF(945.0, 470.0, 115.0, 210.0)),
            ("colors", QRectF(920.0, 720.0, 260.0, 480.0)),
        )
        for sid, r_svg in zones:
            tl = map_svg(r_svg.left(), r_svg.top())
            br = map_svg(r_svg.right(), r_svg.bottom())
            hp = QPainterPath()
            hp.addRect(QRectF(tl, br))
            self._hit_regions.append((sid, hp))

        return {
            "power_led": map_svg(533.0, 281.0),
            "polling": map_svg(415.0, 445.0),
            "sensor": map_svg(485.0, 770.0),
            "dpi": map_svg(1045.0, 375.0),
            "buttons": map_svg(985.0, 585.0),
            "colors": map_svg(1070.0, 960.0),
        }

    @classmethod
    def _x8se_half_width(cls, u: float) -> float:
        """Linear interpolation over exact photo-traced X8 SE contour (normalized to half_w_max=1.0)."""
        uc = max(-1.0, min(1.0, u))
        pts = cls._X8SE_TOP_CONTOUR
        val = pts[-1][1]
        for k in range(len(pts) - 1):
            u0, w0 = pts[k]
            u1, w1 = pts[k + 1]
            if u0 <= uc <= u1:
                t = (uc - u0) / (u1 - u0) if u1 != u0 else 0.0
                val = w0 + (w1 - w0) * t
                break
        # Normalize relative to 0.249 max so existing callers scaling by length * 0.249 match 1:1
        return max(0.0, min(1.0, val / 0.249))

    def _x8se_outline_path(self, center: QPointF, length: float, scale_x: float = 1.0) -> QPainterPath:
        """Exact symmetric X8 SE top/bottom silhouette (W = 0.494 * L)."""
        half_l = length * 0.5
        max_hw = length * 0.247 * scale_x
        pts_l: list[QPointF] = []
        pts_r: list[QPointF] = []
        steps = 80
        for i in range(steps + 1):
            # Cosine sampling concentrates points seamlessly around rounded nose/tail tips
            th = (i / steps) * math.pi
            u = -math.cos(th)  # -1 nose -> +1 tail
            hw = max_hw * self._x8se_half_width(u)
            y = center.y() + u * half_l
            pts_l.append(QPointF(center.x() - hw, y))
            pts_r.append(QPointF(center.x() + hw, y))

        path = QPainterPath()
        path.moveTo(pts_l[0])
        for pt in pts_r:
            path.lineTo(pt)
        for pt in reversed(pts_l):
            path.lineTo(pt)
        path.closeSubpath()
        return path

    def _draw_x8se_top_view(self, p: QPainter, center: QPointF, length: float) -> dict[str, QPointF]:
        """Faithful 2D Top View matching media_1798162340921_31263f0a.jpg & 312b87c4.jpg."""
        c_shell = QColor(self._palette["shell_top"])
        c_trig = QColor(self._palette["triggers"])
        c_base = QColor(self._palette["base_shell"])
        c_side = QColor(self._palette["side_btns"])
        c_wcore = QColor(self._palette["wheel_core"])
        c_wrub = QColor(self._palette["wheel_rubber"])
        c_led = self._effective_led_color()

        half_l = length * 0.5
        max_hw = length * 0.247
        shell_path = self._x8se_outline_path(center, length)

        # Drop shadow under mouse
        p.save()
        p.translate(4.0, 9.0)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 105))
        p.drawPath(shell_path)
        p.restore()

        # Side buttons peeking subtly out on LEFT edge (u in [-0.19..+0.02] & [+0.05..+0.27], like 312b87c4.jpg!)
        for slot_tag, u0, u1 in (("fwd", -0.22, -0.02), ("back", 0.04, 0.25)):
            um = 0.5 * (u0 + u1)
            hw_m = max_hw * self._x8se_half_width(um)
            btn_h = (u1 - u0) * half_l
            bx = center.x() - hw_m - 6.5
            by = center.y() + u0 * half_l
            b_rect = QRectF(bx, by, 10.5, btn_h)
            bp = QPainterPath()
            bp.addRoundedRect(b_rect, 4.5, 4.5)
            p.setPen(QPen(c_side.darker(155), 1.2))
            p.setBrush(c_side)
            p.drawPath(bp)
            self._hit_regions.append(("buttons", bp))

        # Main Mouse Body Shading (subtle 3D-like matte curvature gradient from spine out)
        body_grad = QLinearGradient(center.x() - max_hw, center.y(), center.x() + max_hw, center.y())
        body_grad.setColorAt(0.0, c_shell.darker(114))
        body_grad.setColorAt(0.24, c_shell)
        body_grad.setColorAt(0.50, c_shell.lighter(105))
        body_grad.setColorAt(0.76, c_shell)
        body_grad.setColorAt(1.0, c_shell.darker(114))
        p.setPen(QPen(c_base.darker(120), 2.0))
        p.setBrush(body_grad)
        p.drawPath(shell_path)

        # Triggers shading overlay clipped smoothly to top half above the broad U-shaped seam
        split_y_center = center.y() - half_l * 0.21
        split_y_side = center.y() - half_l * 0.30

        # Draw L & R trigger clip regions inside outline
        p.save()
        p.setClipPath(shell_path)
        trig_grad = QLinearGradient(center.x(), center.y() - half_l, center.x(), split_y_center)
        trig_grad.setColorAt(0.0, c_trig.darker(106))
        trig_grad.setColorAt(0.45, c_trig.lighter(103))
        trig_grad.setColorAt(1.0, c_trig)
        trig_area = QPainterPath()
        trig_area.moveTo(center.x() - max_hw - 10, center.y() - half_l - 10)
        trig_area.lineTo(center.x() + max_hw + 10, center.y() - half_l - 10)
        trig_area.lineTo(center.x() + max_hw + 10, split_y_side)
        trig_area.cubicTo(
            center.x() + max_hw * 0.60, split_y_center + 4.0,
            center.x() + max_hw * 0.22, split_y_center,
            center.x(), split_y_center,
        )
        trig_area.cubicTo(
            center.x() - max_hw * 0.22, split_y_center,
            center.x() - max_hw * 0.60, split_y_center + 4.0,
            center.x() - max_hw - 10, split_y_side,
        )
        trig_area.closeSubpath()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(trig_grad)
        p.drawPath(trig_area)

        # Characteristic wide U-shaped split seam
        seam_pen = QPen(QColor(22, 24, 28, 170), 1.8)
        p.setPen(seam_pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        seam = QPainterPath()
        seam.moveTo(center.x() - max_hw - 4, split_y_side)
        seam.cubicTo(
            center.x() - max_hw * 0.58, split_y_center + 5.0,
            center.x() - max_hw * 0.22, split_y_center,
            center.x(), split_y_center,
        )
        seam.cubicTo(
            center.x() + max_hw * 0.22, split_y_center,
            center.x() + max_hw * 0.58, split_y_center + 5.0,
            center.x() + max_hw + 4, split_y_side,
        )
        p.drawPath(seam)

        # Center Wheel Bridge parallel groove lines (same shell color!)
        bridge_hw = max_hw * 0.145
        p.setPen(QPen(QColor(22, 24, 28, 155), 1.5))
        p.drawLine(QPointF(center.x() - bridge_hw, center.y() - half_l), QPointF(center.x() - bridge_hw, split_y_center))
        p.drawLine(QPointF(center.x() + bridge_hw, center.y() - half_l), QPointF(center.x() + bridge_hw, split_y_center))

        # Re-stroke clean perimeter highlight
        p.setPen(QPen(_with_alpha(c_base, 185), 2.0))
        p.drawPath(shell_path)
        p.restore()

        # Register hit areas for RMB (polling/clicks), LMB (dpi/colors), and Rear Hump (colors)
        r_click_path = QPainterPath()
        r_click_path.addRect(QRectF(center.x() + bridge_hw, center.y() - half_l, max_hw - bridge_hw, half_l * 0.78))
        self._hit_regions.append(("polling", r_click_path))
        hump_path = QPainterPath()
        hump_path.addRect(QRectF(center.x() - max_hw, split_y_center, max_hw * 2.0, half_l))
        self._hit_regions.append(("colors", hump_path))

        # Scroll wheel well & wheel (centered around u = -0.50 -> center.y() - half_l * 0.50)
        wy = center.y() - half_l * 0.50
        well_rect = QRectF(center.x() - bridge_hw * 0.86, wy - length * 0.088, bridge_hw * 1.72, length * 0.176)
        p.setPen(QPen(QColor(15, 16, 20, 220), 1.2))
        p.setBrush(QColor(16, 18, 22))
        p.drawRoundedRect(well_rect, 7.0, 7.0)

        # Wheel white side rims + knurled rubber tread + glow
        rim_rect = well_rect.adjusted(2.5, 4.0, -2.5, -4.0)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c_wcore)
        p.drawRoundedRect(rim_rect, 5.0, 5.0)

        rub_rect = rim_rect.adjusted(3.5, 1.5, -3.5, -1.5)
        p.setBrush(c_wrub)
        p.drawRoundedRect(rub_rect, 3.0, 3.0)

        # Knurled horizontal ridges across rubber tire
        p.setPen(QPen(_with_alpha(c_wcore.darker(150), 115), 1.2))
        ry = rub_rect.top() + 3.0
        while ry < rub_rect.bottom() - 2.0:
            p.drawLine(QPointF(rub_rect.left() + 1.5, ry), QPointF(rub_rect.right() - 1.5, ry))
            ry += 4.0

        wheel_path = QPainterPath()
        wheel_path.addRoundedRect(well_rect.adjusted(-4, -4, 4, 4), 8.0, 8.0)
        self._hit_regions.append(("dpi", wheel_path))

        # Signature horizontal front LED bar AHEAD of wheel (u = -0.80)
        led_y = center.y() - half_l * 0.80
        led_rect = QRectF(center.x() - bridge_hw * 0.56, led_y - 3.6, bridge_hw * 1.12, 7.2)
        glow_r = QRadialGradient(led_rect.center(), 24.0)
        glow_r.setColorAt(0.0, _with_alpha(c_led, 130))
        glow_r.setColorAt(1.0, _with_alpha(c_led, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(glow_r)
        p.drawEllipse(led_rect.center(), 24.0, 14.0)

        p.setBrush(c_led)
        p.setPen(QPen(c_led.lighter(135), 0.9))
        p.drawRoundedRect(led_rect, 3.2, 3.2)

        led_hit = QPainterPath()
        led_hit.addRoundedRect(led_rect.adjusted(-10, -10, 10, 10), 8.0, 8.0)
        self._hit_regions.append(("power_led", led_hit))

        return {
            "power_led": led_rect.center(),
            "dpi": well_rect.center(),
            "polling": QPointF(center.x() + max_hw * 0.56, center.y() - half_l * 0.52),
            "colors": QPointF(center.x() + max_hw * 0.16, center.y() + half_l * 0.25),
            "buttons": QPointF(center.x() - max_hw - 2.0, center.y() - half_l * 0.08),
            "sensor": QPointF(center.x() - max_hw * 0.10, center.y() + half_l * 0.04),
        }

    def _draw_x8se_side_view(
        self, p: QPainter, center: QPointF, length: float, *, vertical: bool = False
    ) -> dict[str, QPointF]:
        """Faithful Side Profile matching ref_ortho.jpg right side & physical photo 6fcc4fea.jpg."""
        c_shell = QColor(self._palette["shell_top"])
        c_trig = QColor(self._palette["triggers"])
        c_base = QColor(self._palette["base_shell"])
        c_side = QColor(self._palette["side_btns"])
        c_wcore = QColor(self._palette["wheel_core"])
        c_wrub = QColor(self._palette["wheel_rubber"])
        c_led = self._effective_led_color()

        half_l = length * 0.5
        height = length * 0.331  # Exact measured H/L = 0.331!

        p.save()
        if vertical:
            # Rotate +90 deg CW so nose faces UP and white spine faces RIGHT (exact ortho reference pose!)
            p.translate(center)
            p.rotate(90.0)
            local_c = QPointF(0.0, 0.0)
        else:
            local_c = center

        # Coordinates in horizontal left-profile space:
        # Left edge = front nose (u = -1), Right edge = rear tail (u = +1), bottom = baseline y0
        base_y = local_c.y() + height * 0.44
        x_nose = local_c.x() - half_l
        x_tail = local_c.x() + half_l

        # Build accurate spine & dark bottom skirt paths
        top_pts: list[QPointF] = []
        skirt_pts: list[QPointF] = []
        n = 64
        for i in range(n + 1):
            u = -1.0 + 2.0 * (i / n)  # -1 nose -> +1 tail
            x = local_c.x() + u * half_l
            if u <= 0.04:
                uf = (0.04 - u) / 1.04
                h_norm = 0.28 + 0.72 * ((1.0 - uf ** 1.72) ** 0.74)
            else:
                uf = (u - 0.04) / 0.96
                h_norm = 0.08 + 0.92 * math.sqrt(max(0.0, 1.0 - uf ** 2.05))
            top_y = base_y - h_norm * height
            # Bottom dark base skirt lifts cleanly at nose & tail corners
            sk_lift = 0.0
            if abs(u) > 0.78:
                t_tip = (abs(u) - 0.78) / 0.22
                sk_lift = (t_tip ** 2) * (height * 0.14)
            top_pts.append(QPointF(x, top_y))
            skirt_pts.append(QPointF(x, base_y - sk_lift))

        # Full shell outline (white body above dark lip)
        full_prof = QPainterPath()
        full_prof.moveTo(skirt_pts[0])
        for pt in top_pts:
            full_prof.lineTo(pt)
        for pt in reversed(skirt_pts):
            full_prof.lineTo(pt)
        full_prof.closeSubpath()

        # Scroll wheel peeking above front curve (u ~ -0.50 -> i = 16)
        wu = -0.49
        wx = local_c.x() + wu * half_l
        wy = base_y - (0.28 + 0.72 * ((1.0 - ((0.04 - wu) / 1.04) ** 1.72) ** 0.74)) * height + 10.0
        wr = height * 0.205
        p.setPen(QPen(c_wrub.darker(140), 1.4))
        p.setBrush(c_wrub)
        p.drawEllipse(QPointF(wx, wy), wr, wr)
        p.setPen(QPen(c_wcore, 3.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QPointF(wx, wy), wr * 0.76, wr * 0.76)

        # Draw dark lower base lip
        lip_h = height * 0.095
        base_lip = QPainterPath()
        base_lip.moveTo(QPointF(skirt_pts[0].x(), skirt_pts[0].y() - lip_h * 0.5))
        for pt in skirt_pts:
            base_lip.lineTo(QPointF(pt.x(), pt.y() - lip_h))
        for pt in reversed(skirt_pts):
            base_lip.lineTo(pt)
        base_lip.closeSubpath()

        # Matte gradient on white profile body
        prof_grad = QLinearGradient(local_c.x(), base_y - height, local_c.x(), base_y)
        prof_grad.setColorAt(0.0, c_shell.lighter(105))
        prof_grad.setColorAt(0.55, c_shell)
        prof_grad.setColorAt(1.0, c_shell.darker(112))
        p.setPen(QPen(c_base, 1.8))
        p.setBrush(prof_grad)
        p.drawPath(full_prof)

        # Clipped dark base rim
        p.save()
        p.setClipPath(full_prof)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c_base)
        p.drawPath(base_lip)

        # Trigger U-seam diving diagonally forward cleanly + horizontal front trigger lip slit
        seam_pen = QPen(QColor(24, 26, 30, 175), 1.6)
        p.setPen(seam_pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        seam_s = QPainterPath()
        # Starts top around u=-0.18, sweeps gently down/forward to u=-0.42 then forward to nose slit!
        sx_top = local_c.x() - half_l * 0.175
        sy_top = base_y - height * 0.96
        sx_mid = local_c.x() - half_l * 0.25
        sy_mid = base_y - height * 0.45
        sx_nose = x_nose + half_l * 0.01
        sy_nose = base_y - height * 0.22
        seam_s.moveTo(sx_top, sy_top)
        seam_s.cubicTo(sx_top - half_l * 0.04, sy_top + height * 0.28, sx_mid + half_l * 0.02, sy_mid + 2, sx_mid - half_l * 0.08, sy_mid + height * 0.06)
        seam_s.cubicTo(sx_mid - half_l * 0.22, sy_mid + height * 0.12, sx_nose + half_l * 0.14, sy_nose, sx_nose, sy_nose)
        p.drawPath(seam_s)
        p.restore()

        # Re-stroke clean perimeter
        p.setPen(QPen(c_base.darker(115), 1.8))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(full_prof)

        # Two sleek dark side pill buttons behind the split (u in [-0.20..-0.01] and [+0.02..+0.23])
        btn_h = height * 0.145
        for bu0, bu1 in ((-0.20, -0.01), (0.02, 0.23)):
            bx0 = local_c.x() + bu0 * half_l
            bw = (bu1 - bu0) * half_l
            by = base_y - height * 0.56
            br = QRectF(bx0, by, bw, btn_h)
            p.setPen(QPen(c_side.darker(160), 1.3))
            p.setBrush(c_side)
            p.drawRoundedRect(br, btn_h * 0.46, btn_h * 0.46)
            if not vertical:
                bp = QPainterPath()
                bp.addRoundedRect(br.adjusted(-3, -3, 3, 3), 6.0, 6.0)
                self._hit_regions.append(("buttons", bp))

        # Crisp Attack Shark fin + wordmark ahead of side buttons near nose flank
        ink_brand = _with_alpha(c_side.lighter(145), 205)
        fx = local_c.x() - half_l * 0.78
        fy = base_y - height * 0.14
        fsz = max(8.0, height * 0.105)
        fin_p = QPainterPath()
        fin_p.moveTo(fx, fy)
        fin_p.cubicTo(fx + fsz * 0.20, fy - fsz * 0.65, fx + fsz * 0.55, fy - fsz * 0.95, fx + fsz * 1.0, fy - fsz * 1.05)
        fin_p.cubicTo(fx + fsz * 0.85, fy - fsz * 0.60, fx + fsz * 0.90, fy - fsz * 0.25, fx + fsz * 1.12, fy)
        fin_p.lineTo(fx + fsz * 0.65, fy)
        fin_p.cubicTo(fx + fsz * 0.60, fy - fsz * 0.35, fx + fsz * 0.42, fy - fsz * 0.45, fx + fsz * 0.28, fy)
        fin_p.closeSubpath()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(ink_brand)
        p.drawPath(fin_p)

        p.setPen(ink_brand)
        p.setFont(QFont("DejaVu Sans", max(6, round(length * 0.019)), QFont.Weight.Black))
        brand_rect = QRectF(fx + fsz * 1.25, base_y - height * 0.27, half_l * 0.44, height * 0.15)
        p.drawText(brand_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "ATTACK SHARK")

        p.restore()

        if vertical:
            return {
                "buttons": QPointF(center.x() + height * 0.05, center.y() - half_l * 0.06),
            }
        return {
            "buttons": QPointF(center.x() - half_l * 0.04, base_y - height * 0.49),
            "dpi": QPointF(wx, wy - wr * 0.45),
            "polling": QPointF(center.x() - half_l * 0.52, base_y - height * 0.68),
            "power_led": QPointF(center.x() - half_l * 0.82, base_y - height * 0.36),
            "colors": QPointF(center.x() + half_l * 0.36, base_y - height * 0.64),
            "sensor": QPointF(center.x(), base_y - lip_h * 0.5),
        }

    def _draw_x8se_bottom_view(self, p: QPainter, center: QPointF, length: float) -> dict[str, QPointF]:
        """Exact Underside matching media_1798162965941_020860a9.jpg:
        - Wide front PTFE skate (top)
        - MODEL X8 SE / CE FC
        - Left DPI button + LED dot | Center oval PTFE ring + optical sensor | Right 2.4G/OFF/BT switch
        - SN sticker + USB dongle bay door
        - Wide U-shaped rear PTFE skate (bottom)
        """
        c_shell = QColor(self._palette["shell_top"])
        c_base = QColor(self._palette["base_shell"])
        c_skates = QColor(self._palette["skates"])
        c_side = QColor(self._palette["side_btns"])
        c_acc = QColor(self._palette["accents"])
        c_led = self._effective_led_color()

        half_l = length * 0.5
        max_hw = length * 0.247
        outer = self._x8se_outline_path(center, length)
        inner = self._x8se_outline_path(center, length * 0.94, scale_x=0.925)

        # Outer rim in white shell color hugging the dark underside plate
        p.setPen(QPen(c_base.darker(130), 2.0))
        p.setBrush(c_shell.darker(108))
        p.drawPath(outer)

        # Dark charcoal underside chassis
        p.setPen(QPen(c_base.darker(145), 1.4))
        p.setBrush(c_base)
        p.drawPath(inner)

        # USB-C bottom notch edge at top
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c_acc.darker(135))
        p.drawRoundedRect(QRectF(center.x() - 18.0, center.y() - half_l + 1.0, 36.0, 14.0), 4.0, 4.0)

        # 1) Wide Front PTFE Skate (rounded rectangle near nose top)
        fs_rect = QRectF(center.x() - max_hw * 0.62, center.y() - half_l * 0.84, max_hw * 1.24, length * 0.135)
        p.setPen(QPen(c_skates.darker(120), 1.4))
        p.setBrush(c_skates)
        p.drawRoundedRect(fs_rect, 18.0, 18.0)
        fsp = QPainterPath()
        fsp.addRoundedRect(fs_rect, 18.0, 18.0)
        self._hit_regions.append(("sensor", fsp))

        # 2) U-shaped Rear PTFE Skate wrapping tail bottom
        u_path = QPainterPath()
        u_outer = QRectF(center.x() - max_hw * 0.72, center.y() + half_l * 0.36, max_hw * 1.44, length * 0.27)
        # Draw crisp U horseshoe arc with rounded thick stroke
        u_arc = QPainterPath()
        arc_r_rect = QRectF(center.x() - max_hw * 0.56, center.y() + half_l * 0.42, max_hw * 1.12, length * 0.22)
        u_arc.arcMoveTo(arc_r_rect, 195.0)
        u_arc.arcTo(arc_r_rect, 195.0, 150.0)
        p.save()
        p.setPen(QPen(c_skates, max_hw * 0.26, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(u_arc)
        p.restore()

        # 3) Markings: MODEL X8 SE + CE FC
        mark_c = _with_alpha(c_skates, 165)
        p.setPen(mark_c)
        p.setFont(QFont("DejaVu Sans", 11, QFont.Weight.Bold))
        p.drawText(QRectF(center.x() - 95, center.y() - half_l * 0.50, 190, 22), Qt.AlignmentFlag.AlignCenter, "MODEL X8 SE")
        p.setFont(QFont("DejaVu Sans", 8, QFont.Weight.Bold))
        p.drawText(QRectF(center.x() - 95, center.y() - half_l * 0.41, 190, 18), Qt.AlignmentFlag.AlignCenter, "CE   FC   ANATEL   RoHS")

        # 4) Center Optical Sensor + oval PTFE ring
        sy = center.y() - half_l * 0.04
        oval_rect = QRectF(center.x() - 26.0, sy - 42.0, 52.0, 84.0)
        p.setPen(QPen(c_skates.darker(122), 1.3))
        p.setBrush(c_skates)
        p.drawRoundedRect(oval_rect, 26.0, 26.0)

        lens_win = QRectF(center.x() - 15.0, sy - 27.0, 30.0, 54.0)
        p.setPen(QPen(c_acc, 1.3))
        p.setBrush(c_base.darker(130))
        p.drawRoundedRect(lens_win, 14.0, 14.0)

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c_led)
        p.drawEllipse(QPointF(center.x(), sy), 7.5, 7.5)
        sp_path = QPainterPath()
        sp_path.addRoundedRect(oval_rect.adjusted(-6, -6, 6, 6), 28.0, 28.0)
        self._hit_regions.append(("sensor", sp_path))

        # 5) Left DPI oval button + LED dot (-X side)
        dpi_rect = QRectF(center.x() - max_hw * 0.54 - 11.0, sy - 19.0, 22.0, 38.0)
        p.setPen(QPen(c_acc, 1.3))
        p.setBrush(c_side)
        p.drawRoundedRect(dpi_rect, 11.0, 11.0)
        p.setPen(mark_c)
        p.setFont(QFont("DejaVu Sans", 8, QFont.Weight.Bold))
        p.drawText(QRectF(dpi_rect.left() - 14, dpi_rect.top() - 18, 50, 16), Qt.AlignmentFlag.AlignCenter, "DPI")
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c_led)
        p.drawEllipse(QPointF(dpi_rect.center().x(), dpi_rect.bottom() + 9.0), 3.2, 3.2)
        dp_path = QPainterPath()
        dp_path.addRoundedRect(dpi_rect.adjusted(-6, -6, 6, 6), 12.0, 12.0)
        self._hit_regions.append(("dpi", dp_path))

        # 6) Right 3-way Switch 2.4G / OFF / BT (+X side)
        sw_rect = QRectF(center.x() + max_hw * 0.54 - 11.0, sy - 22.0, 22.0, 44.0)
        p.setPen(QPen(c_acc, 1.3))
        p.setBrush(c_base.darker(135))
        p.drawRoundedRect(sw_rect, 11.0, 11.0)
        knob_rect = QRectF(sw_rect.left() + 3.0, sw_rect.top() + 4.0, 16.0, 14.0)
        p.setBrush(c_side.lighter(130))
        p.drawRoundedRect(knob_rect, 4.0, 4.0)
        p.setPen(mark_c)
        p.setFont(QFont("DejaVu Sans", 7, QFont.Weight.Bold))
        for idx, lbl in enumerate(("2.4G", "OFF", "BT")):
            p.drawText(QRectF(sw_rect.right() + 4.0, sw_rect.top() + idx * 14.0, 32, 14), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, lbl)

        # 7) Serial sticker & USB Dongle Bay door below sensor
        sn_rect = QRectF(center.x() - max_hw * 0.58, center.y() + half_l * 0.20, max_hw * 1.16, 22.0)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(_with_alpha(c_skates, 215))
        p.drawRoundedRect(sn_rect, 3.0, 3.0)
        p.setPen(QColor(24, 26, 30))
        p.setFont(QFont("JetBrains Mono", 7, QFont.Weight.Bold))
        p.drawText(sn_rect, Qt.AlignmentFlag.AlignCenter, "SN: G1SX8SE260402517")

        bay_rect = QRectF(center.x() - 32.0, center.y() + half_l * 0.34, 64.0, 62.0)
        p.setPen(QPen(_with_alpha(c_skates, 95), 1.4))
        p.setBrush(_with_alpha(c_base.darker(115), 180))
        p.drawRoundedRect(bay_rect, 6.0, 6.0)
        p.drawText(bay_rect, Qt.AlignmentFlag.AlignCenter, "USB\n▼")

        return {
            "sensor": oval_rect.center(),
            "power_led": dpi_rect.center(),
            "buttons": QPointF(center.x() - max_hw * 0.85, sy + 18.0),
            "dpi": sw_rect.center(),
            "polling": QPointF(center.x() + max_hw * 0.40, center.y() - half_l * 0.55),
            "colors": bay_rect.center(),
        }

    def _draw_x8se_front_view(self, p: QPainter, center: QPointF, width: float) -> dict[str, QPointF]:
        """Faithful Front View matching real USB-C front photo 5c886c91.jpg."""
        c_shell = QColor(self._palette["shell_top"])
        c_trig = QColor(self._palette["triggers"])
        c_base = QColor(self._palette["base_shell"])
        c_wcore = QColor(self._palette["wheel_core"])
        c_wrub = QColor(self._palette["wheel_rubber"])
        c_acc = QColor(self._palette["accents"])
        c_led = self._effective_led_color()

        hw = width * 0.5
        h_total = width * 0.67  # 39.5 / 64 ≈ 0.62..0.67 with camera perspective
        base_y = center.y() + h_total * 0.44
        top_y = base_y - h_total

        # Lower front dome below triggers
        lower = QPainterPath()
        lower.moveTo(center.x() - hw * 0.84, base_y)
        lower.cubicTo(center.x() - hw, base_y - h_total * 0.14, center.x() - hw * 0.99, base_y - h_total * 0.34, center.x() - hw * 0.94, base_y - h_total * 0.36)
        lower.lineTo(center.x() + hw * 0.94, base_y - h_total * 0.36)
        lower.cubicTo(center.x() + hw * 0.99, base_y - h_total * 0.34, center.x() + hw, base_y - h_total * 0.14, center.x() + hw * 0.84, base_y)
        lower.closeSubpath()

        # Dark trigger slit behind triggers
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(24, 26, 30))
        p.drawRoundedRect(QRectF(center.x() - hw * 0.94, base_y - h_total * 0.43, width * 0.94, h_total * 0.12), 6.0, 6.0)

        p.setPen(QPen(c_base, 1.8))
        p.setBrush(c_shell.darker(106))
        p.drawPath(lower)

        # Left & Right Click arched dome caps with horizontal overhanging front edge
        bridge_w = width * 0.135
        for side in (-1.0, 1.0):
            cap = QPainterPath()
            x_in = center.x() + side * (bridge_w * 0.56)
            x_out = center.x() + side * hw
            y_lip = base_y - h_total * 0.44
            cap.moveTo(x_in, y_lip)
            cap.lineTo(x_out, y_lip)
            cap.cubicTo(center.x() + side * hw * 0.96, top_y + h_total * 0.10, center.x() + side * (bridge_w * 1.15), top_y + h_total * 0.01, x_in, top_y + h_total * 0.02)
            cap.closeSubpath()
            p.setPen(QPen(c_base, 1.6))
            p.setBrush(c_trig)
            p.drawPath(cap)

        # Scroll wheel center silhouette rising above center bridge
        w_rect = QRectF(center.x() - bridge_w * 0.34, top_y - 4.0, bridge_w * 0.68, h_total * 0.42)
        p.setPen(QPen(c_base, 1.2))
        p.setBrush(c_wcore)
        p.drawRoundedRect(w_rect, 4.0, 4.0)
        p.setBrush(c_wrub)
        p.drawRoundedRect(w_rect.adjusted(5.0, 1.0, -5.0, -1.0), 3.0, 3.0)
        p.setPen(QPen(_with_alpha(c_wcore.darker(150), 120), 1.3))
        for ry in range(int(w_rect.top() + 5), int(w_rect.bottom() - 3), 5):
            p.drawLine(QPointF(w_rect.left() + 6.0, ry), QPointF(w_rect.right() - 6.0, ry))

        # Continuous center bridge + Front LED bar ending cleanly flush at trigger lip
        br_rect = QRectF(center.x() - bridge_w * 0.50, base_y - h_total * 0.72, bridge_w, h_total * 0.36)
        p.setPen(QPen(c_base, 1.5))
        p.setBrush(c_shell)
        p.drawRoundedRect(br_rect, 4.0, 4.0)

        led_rect = QRectF(center.x() - 12.0, base_y - h_total * 0.60, 24.0, 6.5)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c_led)
        p.drawRoundedRect(led_rect, 3.0, 3.0)

        # Recessed Front USB-C Connector centered at bottom lip
        usb_outer = QRectF(center.x() - 32.0, base_y - 38.0, 64.0, 34.0)
        p.setPen(QPen(c_base.darker(130), 1.5))
        p.setBrush(QColor(22, 24, 28))
        p.drawRoundedRect(usb_outer, 9.0, 9.0)

        usb_metal = usb_outer.adjusted(10.0, 7.0, -10.0, -7.0)
        p.setPen(QPen(c_acc.lighter(150), 2.2))
        p.setBrush(QColor(16, 17, 20))
        p.drawRoundedRect(usb_metal, 7.0, 7.0)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c_acc)
        p.drawRoundedRect(usb_metal.adjusted(6.0, 8.0, -6.0, -8.0), 2.0, 2.0)

        return {
            "dpi": w_rect.center(),
            "power_led": led_rect.center(),
            "polling": QPointF(center.x() + hw * 0.55, base_y - h_total * 0.65),
            "sensor": usb_outer.center(),
            "buttons": QPointF(center.x() - hw * 0.85, base_y - h_total * 0.35),
            "colors": QPointF(center.x() - hw * 0.55, base_y - h_total * 0.65),
        }

    def _effective_led_color(self) -> QColor:
        if self._cfg.light_mode == 0:
            return QColor(self._palette["led_glow"])
        st_idx = max(0, min(7, self._cfg.active_dpi_stage - 1))
        r, g, b = self._cfg.dpi_colors[st_idx]
        return QColor(r, g, b)

    # ── Non-overlapping Pin Targets & Callout Lines ──

    def _recompute_pin_targets(self, w: float, h: float, _t: dict[str, str]) -> dict[str, dict[str, float]]:
        min_rx, max_rx, top_ry, bot_ry, pin_w = self._hud_safe_bounds
        half_pin_w = pin_w * 0.5
        half_pin_h = 26.0
        min_c = max(half_pin_w + 10.0, min_rx * w)
        max_c = min(w - half_pin_w - 10.0, max_rx * w)
        if max_c < min_c + 40.0:
            min_c, max_c = half_pin_w + 8.0, w - half_pin_w - 8.0
        min_y = max(half_pin_h + 6.0, top_ry * h)
        max_y = min(h - half_pin_h - 6.0, bot_ry * h)

        # Left column points to Left mouse (top view); Right column points to Right mouse (side view) -> zero crossings
        prefs: dict[str, tuple[float, float]] = {
            "power_led": (0.12 * w, 0.22 * h),
            "polling": (0.11 * w, 0.49 * h),
            "sensor": (0.12 * w, 0.76 * h),
            "dpi": (0.88 * w, 0.22 * h),
            "buttons": (0.89 * w, 0.49 * h),
            "colors": (0.88 * w, 0.76 * h),
        }
        nodes = []
        for sid, (rx_p, ry_p) in prefs.items():
            tx = max(min_c, min(max_c, rx_p))
            ty = max(min_y, min(max_y, ry_p))
            nodes.append({"sid": sid, "x": tx, "y": ty})

        # Separate vertically if inspector shrunk right column
        min_gap_x = pin_w + 14.0
        min_gap_y = 62.0
        for _ in range(6):
            for a in range(len(nodes)):
                for b in range(a + 1, len(nodes)):
                    ox = nodes[b]["x"] - nodes[a]["x"]
                    oy = nodes[b]["y"] - nodes[a]["y"]
                    if abs(ox) < min_gap_x and abs(oy) < min_gap_y:
                        sy = 0.5 if oy >= 0 else -0.5
                        pen_y = min_gap_y - abs(oy)
                        nodes[a]["y"] -= sy * pen_y
                        nodes[b]["y"] += sy * pen_y
            for n in nodes:
                n["x"] = max(min_c, min(max_c, n["x"]))
                n["y"] = max(min_y, min(max_y, n["y"]))

        return {
            n["sid"]: {"x": round(n["x"]), "y": round(n["y"]), "rx": n["x"] / max(1.0, w)}
            for n in nodes
        }

    def _draw_callout_lines(
        self, p: QPainter, targets: dict[str, dict[str, float]], t: dict[str, str]
    ) -> None:
        prog = max(0.0, min(1.0, float(self._callout_progress)))
        if prog <= 0.01:
            return
        ac = QColor(t["accent"])
        ac_bright = QColor(t["accent_bright"])
        txt_c = QColor(t["text"])
        alpha_mul = min(1.0, prog / 0.30)

        for sid, tgt in targets.items():
            anchor = self._anchor_pts_widget.get(sid)
            if anchor is None:
                continue
            cx, cy = float(tgt["x"]), float(tgt["y"])
            is_sel = sid == self._selected_slot
            # Connect cleanly to the inner vertical border of the 168px pin card
            edge_x = cx + (84.0 if anchor.x() >= cx else -84.0)
            mid_x = anchor.x() + (edge_x - anchor.x()) * 0.42

            p1 = QPointF(mid_x, cy)
            p2 = QPointF(edge_x, cy)
            seg1_len = ((p1.x() - anchor.x()) ** 2 + (p1.y() - anchor.y()) ** 2) ** 0.5
            seg2_len = abs(p2.x() - p1.x())
            total_len = max(1e-4, seg1_len + seg2_len)
            draw_len = total_len * prog

            path = QPainterPath()
            path.moveTo(anchor)
            if draw_len <= seg1_len and seg1_len > 1e-4:
                f = draw_len / seg1_len
                path.lineTo(
                    QPointF(
                        anchor.x() + (p1.x() - anchor.x()) * f,
                        anchor.y() + (p1.y() - anchor.y()) * f,
                    )
                )
            else:
                path.lineTo(p1)
                if seg2_len > 1e-4:
                    f = min(1.0, (draw_len - seg1_len) / seg2_len)
                    path.lineTo(QPointF(p1.x() + (p2.x() - p1.x()) * f, cy))
                else:
                    path.lineTo(p2)

            p.setBrush(Qt.BrushStyle.NoBrush)
            if is_sel:
                p.setPen(QPen(_with_alpha(ac, int(96 * alpha_mul)), 4.6))
                p.drawPath(path)
                p.setPen(QPen(_with_alpha(ac_bright, int(255 * alpha_mul)), 1.9))
                p.drawPath(path)
            else:
                # Subtle dark halo keeps leader line legible across both dark ESD mat & bright white shell
                p.setPen(QPen(QColor(12, 14, 18, int(175 * alpha_mul)), 3.4))
                p.drawPath(path)
                p.setPen(QPen(_with_alpha(txt_c, int(155 * alpha_mul)), 1.25))
                p.drawPath(path)

            p.setPen(
                QPen(
                    _with_alpha(ac_bright, int(255 * alpha_mul))
                    if is_sel
                    else QColor(14, 16, 20, int(210 * alpha_mul)),
                    1.6,
                )
            )
            p.setBrush(
                _with_alpha(ac, int(75 * alpha_mul))
                if is_sel
                else _with_alpha(txt_c, int(220 * alpha_mul))
            )
            r_outer = (8.0 if is_sel else 5.2) * (0.65 + 0.35 * alpha_mul)
            p.drawEllipse(anchor, r_outer, r_outer)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(
                _with_alpha(ac_bright, int(255 * alpha_mul))
                if is_sel
                else QColor(18, 20, 24, int(255 * alpha_mul))
            )
            r_inner = (3.6 if is_sel else 2.2) * (0.65 + 0.35 * alpha_mul)
            p.drawEllipse(anchor, r_inner, r_inner)
