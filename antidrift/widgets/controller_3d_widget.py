"""Interactive QtQuick3D Xbox Series X|S controller visualizer and per-part color customizer."""

from __future__ import annotations

import json
import math
import weakref
from pathlib import Path

from PySide6.QtCore import QUrl, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtQuick import QSGRendererInterface, QQuickWindow
from PySide6.QtQuickWidgets import QQuickWidget
from PySide6.QtWidgets import (
    QColorDialog,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from .. import theme
from ..config import (
    AXIS_MAX,
    AntiDriftConfig,
    TRIGGER_MAX,
    compute_corrected_stick,
    compute_trigger_output,
)
from ..evdev_reader import ControllerState

QML_SCENE_PATH = Path(__file__).resolve().parent.parent / "qml" / "Controller3DScene.qml"

# Customizable component palette metadata (shared across Xbox Series, DualSense PS5 & Joy-Con Pair)
CONTROLLER_3D_ZONES: tuple[tuple[str, str], ...] = (
    ("shell_front", "Carcasa frontal / Joy-Con Izq."),
    ("shell_back", "Carcasa trasera / Joy-Con Der."),
    ("side_grips", "Empuñaduras laterales"),
    ("battery_cover", "Tapa batería / Touchpad PS"),
    ("bumpers", "Bumpers (LB / L1 / R1 / R)"),
    ("triggers", "Gatillos (LT / L2 / ZL / ZR)"),
    ("top_trim", "Panel central / Rieles / USB"),
    ("stick_caps", "Sticks (Cúpulas)"),
    ("stick_rings", "Aros de los Sticks"),
    ("dpad", "Cruceta (D-Pad)"),
    ("abxy_base", "Botones ABXY / △○×□"),
    ("center_btns", "View / Menu / Create / +/-"),
    ("guide_bezel", "Botón Xbox (Cuerpo)"),
    ("guide_led", "LED Xbox / Barra PS / Home"),
    ("accents", "Puertos / Tornillos / Mic"),
)

DEFAULT_ROBOT_WHITE_COLORS: dict[str, str] = {
    "shell_front": "#F7F8FA",
    "shell_back": "#EFF1F4",
    "side_grips": "#E5E8EE",
    "battery_cover": "#F1F3F6",
    "bumpers": "#F2F4F7",
    "triggers": "#EEF0F4",
    "top_trim": "#2C3038",
    "stick_caps": "#262A32",
    "stick_rings": "#D8DCE3",
    "dpad": "#262A32",
    "abxy_base": "#252930",
    "center_btns": "#E5E8EF",
    "guide_bezel": "#242830",
    "guide_led": "#FAFDFF",
    "accents": "#353B46",
}

CONTROLLER_3D_PRESETS: dict[str, dict[str, str]] = {
    "Robot White": dict(DEFAULT_ROBOT_WHITE_COLORS),
    "Carbon Black": {
        **DEFAULT_ROBOT_WHITE_COLORS,
        "shell_front": "#22252A",
        "shell_back": "#181A1E",
        "side_grips": "#14161A",
        "battery_cover": "#1D2026",
        "bumpers": "#1B1E23",
        "triggers": "#181B20",
        "stick_rings": "#2B2F37",
        "center_btns": "#262A30",
    },
    "Shock Blue": {
        **DEFAULT_ROBOT_WHITE_COLORS,
        "shell_front": "#1D63DC",
        "shell_back": "#F1F5F9",
        "side_grips": "#1D63DC",
        "battery_cover": "#F1F5F9",
        "bumpers": "#161A20",
        "triggers": "#161A20",
        "stick_rings": "#1D4ED8",
        "center_btns": "#1D63DC",
    },
    "Pulse Red": {
        **DEFAULT_ROBOT_WHITE_COLORS,
        "shell_front": "#DC2626",
        "shell_back": "#F1F5F9",
        "side_grips": "#DC2626",
        "battery_cover": "#F1F5F9",
        "bumpers": "#161A20",
        "triggers": "#161A20",
        "stick_rings": "#B91C1C",
        "center_btns": "#DC2626",
    },
    "Electric Volt": {
        **DEFAULT_ROBOT_WHITE_COLORS,
        "shell_front": "#D9F91B",
        "shell_back": "#F4F6F8",
        "side_grips": "#22262E",
        "battery_cover": "#F4F6F8",
        "bumpers": "#1A1D22",
        "triggers": "#1A1D22",
        "center_btns": "#D9F91B",
        "stick_rings": "#84CC16",
    },
    "Astral Purple": {
        **DEFAULT_ROBOT_WHITE_COLORS,
        "shell_front": "#6D28D9",
        "shell_back": "#1F1638",
        "side_grips": "#18112D",
        "battery_cover": "#2A1E4D",
        "bumpers": "#171422",
        "triggers": "#171422",
        "stick_rings": "#A78BFA",
        "guide_led": "#C4B5FD",
        "center_btns": "#6D28D9",
    },
    "Esmeralda Studio": {
        **DEFAULT_ROBOT_WHITE_COLORS,
        "shell_front": "#14181F",
        "shell_back": "#0D1117",
        "side_grips": "#0A0E14",
        "battery_cover": "#161B24",
        "bumpers": "#1B222D",
        "triggers": "#161C26",
        "stick_rings": "#10B981",
        "dpad": "#10B981",
        "guide_led": "#34D399",
        "center_btns": "#10B981",
    },
    "DualSense Classic": {
        **DEFAULT_ROBOT_WHITE_COLORS,
        "shell_front": "#F4F6FA",
        "shell_back": "#ECEFF5",
        "battery_cover": "#F3F5F9",
        "top_trim": "#161920",
        "bumpers": "#1A1D24",
        "triggers": "#181B22",
        "stick_caps": "#1A1D24",
        "stick_rings": "#252932",
        "dpad": "#EAECEF",
        "abxy_base": "#EFF2F7",
        "center_btns": "#EDF0F5",
        "guide_led": "#2563EB",
        "accents": "#F97316",
    },
    "Joy-Con Neon": {
        **DEFAULT_ROBOT_WHITE_COLORS,
        "shell_front": "#0AA5F5",
        "shell_back": "#EF3E36",
        "top_trim": "#1B1E24",
        "bumpers": "#20242C",
        "triggers": "#1D2129",
        "stick_caps": "#22262E",
        "stick_rings": "#2B303A",
        "dpad": "#242832",
        "abxy_base": "#242832",
        "center_btns": "#282D38",
        "guide_led": "#34D399",
        "accents": "#64748B",
    },
}


def merge_3d_palette(custom: dict[str, str] | None = None) -> dict[str, str]:
    """Return full valid component color map merged over Robot White defaults."""
    out = dict(DEFAULT_ROBOT_WHITE_COLORS)
    if custom:
        for k, v in custom.items():
            if k in out and isinstance(v, str) and QColor(v).isValid():
                out[k] = QColor(v).name(QColor.NameFormat.HexRgb).upper()
    return out


class ControllerColorsDialog(QDialog):
    """Per-component color picker and presets dialog for the 3D Xbox Series controller."""

    palette_changed = Signal(dict)

    def __init__(
        self,
        palette: dict[str, str],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Personalizar colores del mando 3D")
        self.resize(620, 560)
        self._palette = merge_3d_palette(palette)
        self._swatch_btns: dict[str, QPushButton] = {}
        self._build_ui()
        self._register_theme_listener()

    def _register_theme_listener(self) -> None:
        self_ref = weakref.ref(self)

        def _on_theme(_pal: dict[str, str]) -> None:
            dlg = self_ref()
            if dlg is not None:
                for z in dlg._swatch_btns:
                    dlg._refresh_swatch(z)

        self._theme_cb = _on_theme
        theme.on_change(_on_theme)

    @property
    def palette(self) -> dict[str, str]:
        return dict(self._palette)

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setSpacing(10)

        hdr = QLabel("Elige un acabado rápido o personaliza cada pieza del mando:")
        hdr.setWordWrap(True)
        lay.addWidget(hdr)

        preset_row = QHBoxLayout()
        preset_row.setSpacing(6)
        for name in CONTROLLER_3D_PRESETS:
            b = QPushButton(name)
            b.setObjectName("MiniPill")
            b.clicked.connect(lambda _=False, n=name: self._apply_preset(n))
            preset_row.addWidget(b)
        lay.addLayout(preset_row)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QFrame()
        grid = QGridLayout(inner)
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(8)

        for idx, (zone_key, zone_label) in enumerate(CONTROLLER_3D_ZONES):
            row = idx // 2
            col_off = (idx % 2) * 2
            lbl = QLabel(zone_label)
            btn = QPushButton()
            btn.setMinimumWidth(92)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, z=zone_key: self._pick_zone_color(z))
            self._swatch_btns[zone_key] = btn
            self._refresh_swatch(zone_key)
            grid.addWidget(lbl, row, col_off)
            grid.addWidget(btn, row, col_off + 1)

        scroll.setWidget(inner)
        lay.addWidget(scroll, 1)

        foot = QHBoxLayout()
        btn_reset = QPushButton("Restablecer Robot White")
        btn_reset.clicked.connect(lambda: self._apply_preset("Robot White"))
        foot.addWidget(btn_reset)
        foot.addStretch(1)
        btn_ok = QPushButton("Listo")
        btn_ok.setObjectName("PrimaryBtn")
        btn_ok.clicked.connect(self.accept)
        foot.addWidget(btn_ok)
        lay.addLayout(foot)

    def _refresh_swatch(self, zone: str) -> None:
        hex_c = self._palette.get(zone, "#FFFFFF")
        c = QColor(hex_c)
        pal = theme.current()
        fg = pal["inset_bg"] if c.lightnessF() > 0.56 else pal["text"]
        btn = self._swatch_btns[zone]
        btn.setText(hex_c.upper())
        btn.setStyleSheet(
            f"background-color: {hex_c}; color: {fg}; border: 1px solid {pal['border_hover']}; "
            "border-radius: 6px; padding: 5px 8px; font-weight: 700; font-size: 11px;"
        )

    def _apply_preset(self, preset_name: str) -> None:
        preset = CONTROLLER_3D_PRESETS.get(preset_name)
        if not preset:
            return
        self._palette = merge_3d_palette(preset)
        for z in self._swatch_btns:
            self._refresh_swatch(z)
        self.palette_changed.emit(self.palette)

    def _pick_zone_color(self, zone: str) -> None:
        cur = QColor(self._palette.get(zone, "#FFFFFF"))
        chosen = QColorDialog.getColor(cur, self, f"Color: {dict(CONTROLLER_3D_ZONES).get(zone, zone)}")
        if not chosen.isValid():
            return
        self._palette[zone] = chosen.name(QColor.NameFormat.HexRgb).upper()
        self._refresh_swatch(zone)
        self.palette_changed.emit(self.palette)


class Controller3DWidget(QWidget):
    """Real-time QtQuick3D 3D controller visualizer with per-part customizer."""

    palette_changed = Signal(dict)
    slot_targets_changed = Signal(dict)

    def __init__(
        self,
        palette: dict[str, str] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._config = AntiDriftConfig()
        self._state = ControllerState()
        self._macro_state: ControllerState | None = None
        self._family_override: str | None = None
        self._gunsmith_mode = False
        self._pending_intro = False
        self._slot_sig_connected = False
        self._custom_palette_active = bool(palette)
        self._palette = merge_3d_palette(palette)

        self.setMinimumSize(320, 250)
        self._build_ui()
        self._apply_theme(theme.current())
        self._register_theme_listener()

    def _register_theme_listener(self) -> None:
        self_ref = weakref.ref(self)

        def _on_theme(pal: dict[str, str]) -> None:
            widget = self_ref()
            if widget is not None:
                widget._apply_theme(pal)

        self._theme_cb = _on_theme
        theme.on_change(_on_theme)

    def _apply_theme(self, pal: dict[str, str] | None = None) -> None:
        t = pal or theme.current()
        if hasattr(self, "_quick"):
            self._quick.setClearColor(QColor(t["inset_bg"]))
        root = self._quick.rootObject() if hasattr(self, "_quick") else None
        if root is None:
            return
        for prop, role in (
            ("bgHex", "inset_bg"),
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
            val = t.get(role)
            if val and QColor(val).isValid():
                root.setProperty(prop, QColor(val).name(QColor.NameFormat.HexRgb))

    def set_gunsmith_mode(self, enabled: bool) -> None:
        """Enable full-stage Gunsmith leader-line projection & hide compact bottom chrome."""
        self._gunsmith_mode = bool(enabled)
        if hasattr(self, "_ctrl_row_widget"):
            self._ctrl_row_widget.setVisible(not self._gunsmith_mode)
        if hasattr(self, "_telemetry_lbl"):
            self._telemetry_lbl.setVisible(not self._gunsmith_mode)
        root = self._quick.rootObject() if hasattr(self, "_quick") else None
        if root is not None:
            root.setProperty("gunsmithMode", self._gunsmith_mode)

    def focus_slot(self, slot_id: str = "") -> None:
        """Smoothly frame a controller component ('stick_l', 'trigger_l', etc.) or reset hero view."""
        root = self._quick.rootObject() if hasattr(self, "_quick") else None
        if root is not None:
            root.focusSlot(slot_id)

    def set_edge_test(
        self,
        active: bool,
        sectors_l: list[float] | None = None,
        sectors_r: list[float] | None = None,
    ) -> None:
        """Toggle 3D stick circularity hologram and push 36-sector sweep buffers."""
        root = self._quick.rootObject() if hasattr(self, "_quick") else None
        if root is None:
            return
        root.setProperty("edgeTestActive", bool(active))
        if sectors_l is not None:
            root.setProperty("edgeSectorsL", list(sectors_l))
        if sectors_r is not None:
            root.setProperty("edgeSectorsR", list(sectors_r))

    def play_b7_intro(self) -> None:
        """Trigger the b7software kinetic 3D mode entrance animation."""
        root = self._quick.rootObject() if hasattr(self, "_quick") else None
        if root is not None and self._quick.status() == QQuickWidget.Status.Ready:
            self._pending_intro = False
            root.playB7Intro()
        else:
            self._pending_intro = True

    def active_family(self) -> str:
        """Return resolved 3D model key ('xbox' | 'playstation' | 'joycon')."""
        fam = self._family_override if self._family_override else self._state.controller_family
        if fam in ("playstation", "joycon"):
            return fam
        return "xbox"

    def set_family_override(self, family: str | None) -> None:
        """Force 3D preview model ('xbox'|'playstation'|'joycon'|...) or None for auto."""
        self._family_override = family
        self._sync_family_to_qml()

    def _sync_family_to_qml(self) -> None:
        fam = self.active_family()
        if not self._custom_palette_active:
            preset_key = {
                "playstation": "DualSense Classic",
                "joycon": "Joy-Con Neon",
            }.get(fam, "Robot White")
            self._palette = merge_3d_palette(CONTROLLER_3D_PRESETS.get(preset_key))
        root = self._quick.rootObject() if hasattr(self, "_quick") else None
        if root is not None:
            if root.property("controllerFamily") != fam:
                root.setProperty("controllerFamily", fam)
            self._push_palette_to_qml()

    @staticmethod
    def ensure_graphics_api() -> None:
        """Select OpenGL scene graph cleanly before QQuickWidget creation on Linux."""
        try:
            QQuickWindow.setGraphicsApi(QSGRendererInterface.GraphicsApi.OpenGL)
        except Exception:
            pass

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        self.ensure_graphics_api()
        self._quick = QQuickWidget(self)
        self._quick.setResizeMode(QQuickWidget.ResizeMode.SizeRootObjectToView)
        self._quick.setMinimumHeight(210)
        self._quick.statusChanged.connect(self._on_qml_status)
        lay.addWidget(self._quick, 1)

        ctrl_row_w = QWidget()
        ctrl_row = QHBoxLayout(ctrl_row_w)
        ctrl_row.setContentsMargins(0, 0, 0, 0)
        ctrl_row.setSpacing(5)
        for preset, label in (
            ("front", "Frontal"),
            ("iso", "Ángulo 3/4"),
            ("triggers", "Gatillos"),
            ("rear", "Trasera"),
        ):
            b = QPushButton(label)
            b.setObjectName("MiniPill")
            b.clicked.connect(lambda _=False, p=preset: self.set_camera_preset(p))
            ctrl_row.addWidget(b)

        ctrl_row.addStretch(1)
        self._btn_colors = QPushButton("Colores 3D...")
        self._btn_colors.setObjectName("AccentBtn")
        self._btn_colors.setToolTip("Personaliza el color de cada componente del mando 3D")
        self._btn_colors.clicked.connect(self.open_color_customizer)
        ctrl_row.addWidget(self._btn_colors)
        self._ctrl_row_widget = ctrl_row_w
        lay.addWidget(ctrl_row_w)

        self._telemetry_lbl = QLabel("Arrastra para rotar 360° · Doble clic para centrar · Rueda para zoom")
        self._telemetry_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._telemetry_lbl.setObjectName("MutedNote")
        lay.addWidget(self._telemetry_lbl)

        if QML_SCENE_PATH.exists():
            self._quick.setSource(QUrl.fromLocalFile(str(QML_SCENE_PATH)))

    def _on_qml_status(self, status: QQuickWidget.Status) -> None:
        if status == QQuickWidget.Status.Ready:
            root = self._quick.rootObject()
            if root is not None:
                root.setProperty("gunsmithMode", self._gunsmith_mode)
                if not self._slot_sig_connected and hasattr(root, "slotTargetsUpdated"):
                    root.slotTargetsUpdated.connect(self._on_qml_slot_targets)
                    self._slot_sig_connected = True
            self._apply_theme(theme.current())
            self._sync_family_to_qml()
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

    def set_hud_safe_bounds(
        self, min_rx: float, max_rx: float, top_ry: float, bot_ry: float, pin_w: float = 164.0
    ) -> None:
        root = self._quick.rootObject() if hasattr(self, "_quick") else None
        if root is not None and hasattr(root, "setHudSafeBounds"):
            root.setHudSafeBounds(min_rx, max_rx, top_ry, bot_ry, pin_w)

    def set_background_color(self, hex_color: str, accent_color: str | None = None) -> None:
        if QColor(hex_color).isValid() and hasattr(self, "_quick"):
            self._quick.setClearColor(QColor(hex_color))
        root = self._quick.rootObject() if hasattr(self, "_quick") else None
        if root is not None and QColor(hex_color).isValid():
            root.setProperty("bgHex", QColor(hex_color).name(QColor.NameFormat.HexRgb))
        if root is not None and accent_color and QColor(accent_color).isValid():
            root.setProperty("accentHex", QColor(accent_color).name(QColor.NameFormat.HexRgb))

    def set_camera_preset(self, preset: str) -> None:
        root = self._quick.rootObject()
        if root is not None:
            root.setCameraPreset(preset)

    def set_palette(self, palette: dict[str, str], emit_signal: bool = False) -> None:
        self._custom_palette_active = True
        self._palette = merge_3d_palette(palette)
        self._push_palette_to_qml()
        if emit_signal:
            self.palette_changed.emit(dict(self._palette))

    def _push_palette_to_qml(self) -> None:
        root = self._quick.rootObject()
        if root is not None:
            root.applyPaletteJson(json.dumps(self._palette))

    def open_color_customizer(self) -> None:
        dlg = ControllerColorsDialog(self._palette, self)
        dlg.palette_changed.connect(lambda p: self.set_palette(p, emit_signal=True))
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.set_palette(dlg.palette, emit_signal=True)

    def set_config_preview(self, cfg: AntiDriftConfig) -> None:
        self._config = cfg.copy()
        self._push_state_to_qml()

    def set_macro_preview_state(self, state: ControllerState | None) -> None:
        self._macro_state = state
        self._push_state_to_qml()

    def set_controller_state(self, state: ControllerState) -> None:
        prev_fam = self.active_family()
        self._state = state
        if self.active_family() != prev_fam:
            self._sync_family_to_qml()
        self._push_state_to_qml()

    def _push_state_to_qml(self) -> None:
        root = self._quick.rootObject()
        if root is None:
            return
        st = self._macro_state if self._macro_state is not None else self._state
        connected = st.mode != "disconnected" or self._macro_state is not None

        if st.mode in ("virtual", "simulated"):
            lx = max(-1.0, min(1.0, st.out_lx / float(AXIS_MAX)))
            ly = max(-1.0, min(1.0, st.out_ly / float(AXIS_MAX)))
            rx = max(-1.0, min(1.0, st.out_rx / float(AXIS_MAX)))
            ry = max(-1.0, min(1.0, st.out_ry / float(AXIS_MAX)))
            has_raw = st.mode != "simulated" and bool(st.physical_path)
            raw_lx = max(-1.0, min(1.0, (st.raw_lx if has_raw else st.out_lx) / float(AXIS_MAX)))
            raw_ly = max(-1.0, min(1.0, (st.raw_ly if has_raw else st.out_ly) / float(AXIS_MAX)))
            raw_rx = max(-1.0, min(1.0, (st.raw_rx if has_raw else st.out_rx) / float(AXIS_MAX)))
            raw_ry = max(-1.0, min(1.0, (st.raw_ry if has_raw else st.out_ry) / float(AXIS_MAX)))
            # Animate physical 1-100% finger travel when hardware raw_lt/raw_rt exists so Hair Trigger
            # never snaps the 3D trigger lever from 10% straight to 100%.
            raw_lt_val = st.raw_lt if has_raw else (st.lt if st.lt else st.raw_lt)
            raw_rt_val = st.raw_rt if has_raw else (st.rt if st.rt else st.raw_rt)
            lt = max(0.0, min(1.0, raw_lt_val / float(TRIGGER_MAX)))
            rt = max(0.0, min(1.0, raw_rt_val / float(TRIGGER_MAX)))
        else:
            cfg = self._config
            cx_l, cy_l = compute_corrected_stick(
                st.raw_lx,
                st.raw_ly,
                cfg.center_lx,
                cfg.center_ly,
                cfg.dz_l,
                curve=cfg.response_curve,
                dz_mode=cfg.dz_mode,
                outer_comp=cfg.outer_comp_l,
            )
            cx_r, cy_r = compute_corrected_stick(
                st.raw_rx,
                st.raw_ry,
                cfg.center_rx,
                cfg.center_ry,
                cfg.dz_r,
                curve=cfg.response_curve,
                dz_mode=cfg.dz_mode,
                outer_comp=cfg.outer_comp_r,
            )
            lx = max(-1.0, min(1.0, cx_l / float(AXIS_MAX)))
            ly = max(-1.0, min(1.0, cy_l / float(AXIS_MAX)))
            rx = max(-1.0, min(1.0, cx_r / float(AXIS_MAX)))
            ry = max(-1.0, min(1.0, cy_r / float(AXIS_MAX)))
            raw_lx = max(-1.0, min(1.0, st.raw_lx / float(AXIS_MAX)))
            raw_ly = max(-1.0, min(1.0, st.raw_ly / float(AXIS_MAX)))
            raw_rx = max(-1.0, min(1.0, st.raw_rx / float(AXIS_MAX)))
            raw_ry = max(-1.0, min(1.0, st.raw_ry / float(AXIS_MAX)))
            # Show smooth continuous 1..100% physical trigger travel in direct/raw preview too
            lt = max(0.0, min(1.0, float(st.raw_lt) / float(TRIGGER_MAX)))
            rt = max(0.0, min(1.0, float(st.raw_rt) / float(TRIGGER_MAX)))

        cfg = self._config
        lt_raw_i = round(lt * float(TRIGGER_MAX))
        rt_raw_i = round(rt * float(TRIGGER_MAX))
        out_lt = (
            max(0.0, min(1.0, st.lt / float(TRIGGER_MAX)))
            if st.mode in ("virtual", "simulated")
            else compute_trigger_output(lt_raw_i, cfg.lt_dz, cfg.lt_max, cfg.lt_curve, cfg.hair_trigger) / float(TRIGGER_MAX)
        )
        out_rt = (
            max(0.0, min(1.0, st.rt / float(TRIGGER_MAX)))
            if st.mode in ("virtual", "simulated")
            else compute_trigger_output(rt_raw_i, cfg.rt_dz, cfg.rt_max, cfg.rt_curve, cfg.hair_trigger) / float(TRIGGER_MAX)
        )
        btns = st.buttons or {}
        extra = st.extra_buttons or {}
        share_on = bool(extra.get(167, False) or btns.get("SHARE", False))
        for prop, val in (
            ("lx", lx),
            ("ly", ly),
            ("rx", rx),
            ("ry", ry),
            ("rawLx", raw_lx),
            ("rawLy", raw_ly),
            ("rawRx", raw_rx),
            ("rawRy", raw_ry),
            ("centerLx", max(-1.0, min(1.0, cfg.center_lx / float(AXIS_MAX)))),
            ("centerLy", max(-1.0, min(1.0, cfg.center_ly / float(AXIS_MAX)))),
            ("centerRx", max(-1.0, min(1.0, cfg.center_rx / float(AXIS_MAX)))),
            ("centerRy", max(-1.0, min(1.0, cfg.center_ry / float(AXIS_MAX)))),
            ("dzL", float(cfg.dz_l)),
            ("dzR", float(cfg.dz_r)),
            ("dzMode", str(cfg.dz_mode)),
            ("outerCompL", float(cfg.outer_comp_l)),
            ("outerCompR", float(cfg.outer_comp_r)),
            ("lt", lt),
            ("rt", rt),
            ("outLt", out_lt),
            ("outRt", out_rt),
            ("ltDz", float(cfg.lt_dz)),
            ("rtDz", float(cfg.rt_dz)),
            ("ltMax", float(cfg.lt_max)),
            ("rtMax", float(cfg.rt_max)),
            ("btnA", bool(btns.get("A", False))),
            ("btnB", bool(btns.get("B", False))),
            ("btnX", bool(btns.get("X", False))),
            ("btnY", bool(btns.get("Y", False))),
            ("btnLB", bool(btns.get("LB", False))),
            ("btnRB", bool(btns.get("RB", False))),
            ("btnView", bool(btns.get("VIEW", False))),
            ("btnMenu", bool(btns.get("MENU", False))),
            ("btnShare", share_on),
            ("btnGuide", bool(btns.get("GUIDE", False))),
            ("btnLS", bool(btns.get("LS", False))),
            ("btnRS", bool(btns.get("RS", False))),
            ("dpadUp", st.hat_y < 0),
            ("dpadDown", st.hat_y > 0),
            ("dpadLeft", st.hat_x < 0),
            ("dpadRight", st.hat_x > 0),
            ("connected", bool(connected)),
            ("batteryLevel", max(0, min(100, int(st.battery_level))) if st.battery_level is not None else -1),
            ("batteryCharging", bool(st.battery_charging)),
        ):
            root.setProperty(prop, val)

        l_mag = min(100, round(math.hypot(lx, ly) * 100))
        r_mag = min(100, round(math.hypot(rx, ry) * 100))
        self._telemetry_lbl.setText(
            f"L {l_mag}%  ·  R {r_mag}%  ·  LT {round(lt * 100)}%  ·  RT {round(rt * 100)}%   |   Arrastra: rotar 360°"
        )
