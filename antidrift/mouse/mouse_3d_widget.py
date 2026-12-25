"""Interactive QtQuick3D Mouse visualizer and per-component color customizer."""

from __future__ import annotations

import json
from pathlib import Path
import weakref

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QColor
from PySide6.QtQuick import QQuickWindow, QSGRendererInterface
from PySide6.QtQuickWidgets import QQuickWidget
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
from .x8se import X8SEMouseConfig

MOUSE_QML_SCENE_PATH = Path(__file__).resolve().parent.parent / "qml" / "Mouse3DScene.qml"

MOUSE_3D_ZONES: tuple[tuple[str, str], ...] = (
    ("shell_top", "Carcasa superior"),
    ("triggers", "Botones principales (L / R)"),
    ("base_shell", "Chasis inferior / Puente"),
    ("side_btns", "Botones laterales y DPI"),
    ("wheel_core", "Núcleo de la rueda"),
    ("wheel_rubber", "Goma de la rueda"),
    ("skates", "Patines PTFE inferiores"),
    ("accents", "Puerto USB-C / Interruptor / Lente"),
    ("led_glow", "LED DPI e iluminación"),
)

DEFAULT_MOUSE_3D_COLORS: dict[str, str] = {
    "shell_top": "#1E2126",
    "triggers": "#252930",
    "base_shell": "#111317",
    "side_btns": "#323741",
    "wheel_core": "#3E4450",
    "wheel_rubber": "#0D0F12",
    "skates": "#ECEFF4",
    "accents": "#434A57",
    "led_glow": "#10B981",
}

MOUSE_3D_PRESETS: dict[str, dict[str, str]] = {
    "Stealth Matte": dict(DEFAULT_MOUSE_3D_COLORS),
    "Arctic White": {
        **DEFAULT_MOUSE_3D_COLORS,
        "shell_top": "#F4F5F7",
        "triggers": "#ECEEF2",
        "base_shell": "#DFE3EA",
        "side_btns": "#262930",
        "wheel_core": "#D2D7E0",
        "wheel_rubber": "#1C1F24",
        "led_glow": "#10B981",
    },
    "Esmeralda Studio": {
        **DEFAULT_MOUSE_3D_COLORS,
        "shell_top": "#14171A",
        "triggers": "#1A1E24",
        "base_shell": "#0B0D10",
        "side_btns": "#10B981",
        "wheel_core": "#10B981",
        "led_glow": "#34D399",
    },
    "Crimson Track": {
        **DEFAULT_MOUSE_3D_COLORS,
        "shell_top": "#1B1C20",
        "triggers": "#DC2626",
        "base_shell": "#0F1013",
        "side_btns": "#DC2626",
        "wheel_core": "#B91C1C",
        "led_glow": "#F43F5E",
    },
    "Titanium Frost": {
        **DEFAULT_MOUSE_3D_COLORS,
        "shell_top": "#525866",
        "triggers": "#656D7E",
        "base_shell": "#1B1E24",
        "side_btns": "#D4D8E0",
        "wheel_core": "#A1A9B8",
        "led_glow": "#E5E7EB",
    },
}


def merge_mouse_3d_palette(custom: dict[str, str] | None = None) -> dict[str, str]:
    """Return full valid component color map merged over Stealth Matte defaults."""
    out = dict(DEFAULT_MOUSE_3D_COLORS)
    if custom:
        for k, v in custom.items():
            if k in out and isinstance(v, str) and QColor(v).isValid():
                out[k] = QColor(v).name(QColor.NameFormat.HexRgb).upper()
    return out


class MouseColorsDialog(QDialog):
    """Per-component color picker and finish presets dialog for the 3D mouse."""

    palette_changed = Signal(dict)

    def __init__(self, palette: dict[str, str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Personalizar colores del mouse 3D")
        self.resize(580, 480)
        self._palette = merge_mouse_3d_palette(palette)
        self._swatch_btns: dict[str, QPushButton] = {}
        self._build_ui()

    @property
    def palette(self) -> dict[str, str]:
        return dict(self._palette)

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setSpacing(10)

        hdr = QLabel("Elige un acabado rápido o personaliza cada componente del mouse 3D:")
        hdr.setWordWrap(True)
        lay.addWidget(hdr)

        preset_row = QHBoxLayout()
        preset_row.setSpacing(6)
        for name in MOUSE_3D_PRESETS:
            b = QPushButton(name)
            b.setObjectName("MiniPill")
            b.clicked.connect(lambda _=False, n=name: self._apply_preset(n))
            preset_row.addWidget(b)
        lay.addLayout(preset_row)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        grid = QGridLayout(content)
        grid.setSpacing(8)
        for i, (zone, label) in enumerate(MOUSE_3D_ZONES):
            row = i // 2
            col_off = (i % 2) * 2
            grid.addWidget(QLabel(label), row, col_off)
            btn = QPushButton(self._palette[zone])
            btn.setFixedWidth(120)
            btn.clicked.connect(lambda _=False, z=zone: self._pick_zone(z))
            self._swatch_btns[zone] = btn
            self._refresh_swatch(zone)
            grid.addWidget(btn, row, col_off + 1)
        scroll.setWidget(content)
        lay.addWidget(scroll, 1)

        foot = QHBoxLayout()
        foot.addStretch(1)
        btn_close = QPushButton("Listo")
        btn_close.setObjectName("AccentBtn")
        btn_close.clicked.connect(self.accept)
        foot.addWidget(btn_close)
        lay.addLayout(foot)

    def _refresh_swatch(self, zone: str) -> None:
        btn = self._swatch_btns.get(zone)
        if btn is None:
            return
        hex_c = self._palette[zone]
        col = QColor(hex_c)
        luma = 0.299 * col.red() + 0.587 * col.green() + 0.114 * col.blue()
        fg = "#111111" if luma > 140 else "#F5F5F7"
        btn.setText(hex_c)
        btn.setStyleSheet(
            f"QPushButton {{ background-color: {hex_c}; color: {fg}; "
            f"border: 1px solid {theme.color('border_hover')}; border-radius: 6px; padding: 5px 8px; font-weight: 700; }}"
        )

    def _apply_preset(self, preset_name: str) -> None:
        self._palette = merge_mouse_3d_palette(MOUSE_3D_PRESETS.get(preset_name))
        for z in self._swatch_btns:
            self._refresh_swatch(z)
        self.palette_changed.emit(dict(self._palette))

    def _pick_zone(self, zone: str) -> None:
        c = QColorDialog.getColor(QColor(self._palette[zone]), self, f"Color: {zone}")
        if c.isValid():
            self._palette[zone] = c.name(QColor.NameFormat.HexRgb).upper()
            self._refresh_swatch(zone)
            self.palette_changed.emit(dict(self._palette))


class Mouse3DWidget(QWidget):
    """QtQuick3D host widget rendering the active compatible mouse on the Gunsmith workbench."""

    slot_targets_changed = Signal(dict)
    palette_changed = Signal(dict)

    def __init__(self, parent: QWidget | None = None, *, gunsmith_mode: bool = True) -> None:
        super().__init__(parent)
        self._gunsmith_mode = bool(gunsmith_mode)
        self._mesh_qml = "x8se3d/X8_se.qml"
        self._model_display_name = "Attack Shark X8 SE"
        self._palette = merge_mouse_3d_palette()
        self._cfg = X8SEMouseConfig()
        self._connected = False
        self._compatible_verified = False
        self._battery_pct: int | None = None
        self._slot_sig_connected = False
        self._pending_intro = self._gunsmith_mode

        self._build_ui()
        self._apply_theme(theme.current())
        weak_self = weakref.ref(self)
        theme.on_change(lambda pal: weak_self() and weak_self()._apply_theme(pal))

    @staticmethod
    def ensure_graphics_api() -> None:
        try:
            QQuickWindow.setGraphicsApi(QSGRendererInterface.GraphicsApi.OpenGL)
        except Exception:
            pass

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        self.ensure_graphics_api()
        self._quick = QQuickWidget(self)
        self._quick.setResizeMode(QQuickWidget.ResizeMode.SizeRootObjectToView)
        self._quick.setMinimumHeight(240)
        self._quick.statusChanged.connect(self._on_qml_status)
        lay.addWidget(self._quick, 1)

        if MOUSE_QML_SCENE_PATH.exists():
            self._quick.setSource(QUrl.fromLocalFile(str(MOUSE_QML_SCENE_PATH)))

    def _on_qml_status(self, status: QQuickWidget.Status) -> None:
        if status == QQuickWidget.Status.Ready:
            root = self._quick.rootObject()
            if root is not None:
                root.setProperty("gunsmithMode", self._gunsmith_mode)
                root.setProperty("mouseModelQml", self._mesh_qml)
                root.setProperty("modelDisplayName", self._model_display_name)
                if not self._slot_sig_connected and hasattr(root, "slotTargetsUpdated"):
                    root.slotTargetsUpdated.connect(self._on_qml_slot_targets)
                    self._slot_sig_connected = True
            self._apply_theme(theme.current())
            self._push_palette_to_qml()
            self._push_state_to_qml()
            if self._pending_intro and root is not None:
                self._pending_intro = False
                root.playB7Intro()

    def _on_qml_slot_targets(self, payload: str) -> None:
        try:
            data = json.loads(payload)
            if isinstance(data, dict):
                self.slot_targets_changed.emit(data)
        except Exception:
            pass

    def _apply_theme(self, pal: dict[str, str] | None = None) -> None:
        pal = pal or theme.current()
        bg = pal.get("bg", "#0B0C0E")
        if QColor(bg).isValid() and hasattr(self, "_quick"):
            self._quick.setClearColor(QColor(bg))
        root = self._quick.rootObject() if hasattr(self, "_quick") else None
        if root is None:
            return
        for prop, key in (
            ("bgHex", "bg"),
            ("accentHex", "accent"),
            ("accentBrightHex", "accent_bright"),
            ("okHex", "ok"),
            ("warnHex", "warn"),
            ("errHex", "err"),
            ("textHex", "text"),
            ("mutedHex", "muted"),
            ("panelHex", "panel_bg"),
            ("borderHex", "border"),
        ):
            val = pal.get(key)
            if val and QColor(val).isValid():
                root.setProperty(prop, QColor(val).name(QColor.NameFormat.HexRgb))

    def set_model(self, mesh_qml: str, display_name: str) -> None:
        if mesh_qml == self._mesh_qml and display_name == self._model_display_name:
            return
        self._mesh_qml = mesh_qml
        self._model_display_name = display_name
        root = self._quick.rootObject() if hasattr(self, "_quick") else None
        if root is not None:
            root.setProperty("modelDisplayName", display_name)
            root.setProperty("mouseModelQml", mesh_qml)

    def set_hud_safe_bounds(
        self, min_rx: float, max_rx: float, top_ry: float, bot_ry: float, pin_w: float = 168.0
    ) -> None:
        root = self._quick.rootObject() if hasattr(self, "_quick") else None
        if root is not None and hasattr(root, "setHudSafeBounds"):
            root.setHudSafeBounds(min_rx, max_rx, top_ry, bot_ry, pin_w)

    def set_camera_preset(self, preset: str) -> None:
        root = self._quick.rootObject() if hasattr(self, "_quick") else None
        if root is not None:
            root.setCameraPreset(preset)

    def focus_slot(self, slot_id: str) -> None:
        root = self._quick.rootObject() if hasattr(self, "_quick") else None
        if root is not None:
            root.focusSlot(slot_id)

    def play_intro(self) -> None:
        root = self._quick.rootObject() if hasattr(self, "_quick") else None
        if root is not None and hasattr(root, "playB7Intro"):
            root.playB7Intro()
        else:
            self._pending_intro = True

    def set_palette(self, palette: dict[str, str], emit_signal: bool = False) -> None:
        self._palette = merge_mouse_3d_palette(palette)
        self._push_palette_to_qml()
        if emit_signal:
            self.palette_changed.emit(dict(self._palette))

    def _push_palette_to_qml(self) -> None:
        root = self._quick.rootObject() if hasattr(self, "_quick") else None
        if root is not None:
            root.applyPaletteJson(json.dumps(self._palette))

    def open_color_customizer(self) -> None:
        dlg = MouseColorsDialog(self._palette, self)
        dlg.palette_changed.connect(lambda p: self.set_palette(p, emit_signal=True))
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.set_palette(dlg.palette, emit_signal=True)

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
        self._push_state_to_qml()

    def _push_state_to_qml(self) -> None:
        root = self._quick.rootObject() if hasattr(self, "_quick") else None
        if root is None:
            return
        cfg = self._cfg
        idx = max(0, min(7, cfg.active_dpi_stage - 1))
        dpi_val = cfg.dpi_stages[idx]
        dr, dg, db = cfg.dpi_colors[idx]
        lr, lg, lb = cfg.light_color
        for prop, val in (
            ("connected", self._connected),
            ("compatibleVerified", self._compatible_verified),
            ("activeDpiStage", cfg.active_dpi_stage),
            ("activeDpiValue", dpi_val),
            ("pollingRateHz", cfg.polling_rate_hz),
            ("debounceMs", cfg.debounce_ms),
            ("lightMode", cfg.light_mode),
            ("batteryLevel", -1 if self._battery_pct is None else int(self._battery_pct)),
            ("dpiLedHex", QColor(dr, dg, db).name(QColor.NameFormat.HexRgb)),
            ("lightColorHex", QColor(lr, lg, lb).name(QColor.NameFormat.HexRgb)),
        ):
            root.setProperty(prop, val)
