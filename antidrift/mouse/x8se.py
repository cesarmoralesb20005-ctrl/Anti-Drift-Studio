"""Native Linux hidraw backend for the Attack Shark X8 SE wireless mouse (1d57:fa60)."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import errno
import fcntl
import json
import os
from pathlib import Path
import select
import threading
import time
from typing import Iterable

X8SE_VENDOR_ID = 0x1D57
X8SE_PRODUCT_IDS: tuple[int, ...] = (0xFA60, 0xFA65, 0x2120)
POLLING_RATES_HZ: tuple[int, ...] = (125, 250, 500, 1000)

# Strict Feature Report TX whitelist: only safe runtime settings/query reports, never firmware/DFU/reset/macros.
SAFE_TX_REPORT_LENGTHS: dict[int, int] = {
    0xA0: 8,
    0x04: 56,
    0x05: 15,
    0x06: 9,
    0x08: 59,
}
SAFE_A0_QUERY_REPORT_IDS: frozenset[int] = frozenset({0x04, 0x05, 0x06, 0x08, 0x0B})
LEFT_CLICK_TRIPLET: tuple[int, int, int] = (0x02, 0x00, 0x00)
_HIDRAW_IO_LOCK = threading.RLock()

DEFAULT_X8SE_CONFIG_PATH = Path.home() / ".config" / "xbox-antidrift-x8se.json"


def _default_config_path() -> Path:
    cfg_root = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config"))
    return cfg_root / "xbox-antidrift-x8se.json"
UDEV_RULE_PATH = Path("/etc/udev/rules.d/70-antidrift-mouse.rules")
UDEV_RULE_CONTENT = (
    "# Anti-Drift Studio: acceso de usuario a ratones Attack Shark X8 SE (hidraw)\n"
    'SUBSYSTEM=="hidraw", ATTRS{idVendor}=="1d57", MODE="0660", TAG+="uaccess"\n'
)

# Linux <linux/hidraw.h> Feature Report ioctl helpers:
#   HIDIOCSFEATURE(len) = _IOC(_IOC_WRITE|_IOC_READ, 'H', 0x06, len)
#   HIDIOCGFEATURE(len) = _IOC(_IOC_WRITE|_IOC_READ, 'H', 0x07, len)
_IOC_NRBITS = 8
_IOC_TYPEBITS = 8
_IOC_SIZEBITS = 14
_IOC_NRSHIFT = 0
_IOC_TYPESHIFT = _IOC_NRSHIFT + _IOC_NRBITS
_IOC_SIZESHIFT = _IOC_TYPESHIFT + _IOC_TYPEBITS
_IOC_DIRSHIFT = _IOC_SIZESHIFT + _IOC_SIZEBITS
_IOC_RW = 3


def _hid_ioc(nr: int, length: int) -> int:
    return (_IOC_RW << _IOC_DIRSHIFT) | (ord("H") << _IOC_TYPESHIFT) | (nr << _IOC_NRSHIFT) | (length << _IOC_SIZESHIFT)


def hidioc_sfeature(length: int) -> int:
    """Return the HIDIOCSFEATURE ioctl number for ``length`` bytes."""
    return _hid_ioc(0x06, length)


def hidioc_gfeature(length: int) -> int:
    """Return the HIDIOCGFEATURE ioctl number for ``length`` bytes."""
    return _hid_ioc(0x07, length)


# Exact 220-entry DPI register lookup table extracted from AttackShark.exe (.rdata @ 0x4e50a8).
_DPI_RAW_LUT: tuple[int, ...] = (
    1, 2, 3, 4, 5, 6, 8, 9, 10, 11, 12, 14, 15, 16, 17, 18, 19, 21, 22, 23,
    24, 25, 27, 28, 29, 30, 31, 32, 34, 35, 36, 37, 38, 39, 41, 42, 43, 44, 45, 47,
    48, 49, 50, 51, 52, 54, 55, 56, 57, 58, 59, 61, 62, 63, 64, 65, 67, 68, 69, 70,
    71, 72, 74, 75, 76, 77, 78, 79, 81, 82, 83, 84, 85, 87, 88, 89, 90, 91, 92, 94,
    95, 96, 97, 98, 99, 101, 102, 103, 104, 105, 107, 108, 109, 110, 111, 112, 114, 115, 116, 117,
    118, 119, 121, 122, 123, 124, 125, 127, 128, 129, 130, 131, 132, 134, 135, 136, 137, 138, 139, 141,
    142, 143, 144, 145, 147, 148, 149, 150, 151, 152, 154, 155, 156, 157, 158, 159, 161, 162, 163, 164,
    165, 167, 168, 169, 170, 171, 172, 174, 175, 176, 177, 178, 179, 181, 182, 183, 184, 185, 187, 188,
    189, 190, 191, 192, 194, 195, 196, 197, 198, 199, 201, 202, 203, 204, 205, 207, 208, 209, 210, 211,
    212, 214, 215, 216, 217, 218, 219, 221, 222, 223, 224, 225, 227, 228, 229, 230, 231, 232, 234, 235,
    118, 119, 121, 122, 123, 124, 125, 127, 128, 129, 130, 131, 132, 134, 135, 136, 137, 138, 139, 141,
)

DEFAULT_DPI_VALUES: tuple[int, ...] = (800, 1600, 2400, 3200, 8000, 25000, 800, 800)
DEFAULT_DPI_COLORS: tuple[tuple[int, int, int], ...] = (
    (255, 0, 0),
    (0, 255, 0),
    (0, 0, 255),
    (255, 255, 0),
    (0, 255, 255),
    (255, 0, 255),
    (255, 64, 0),
    (255, 255, 255),
)

X8SE_LIGHT_MODES: tuple[tuple[int, str], ...] = (
    (0, "Apagado"),
    (1, "Fijo"),
    (2, "Respiración"),
    (3, "Neón"),
    (4, "Onda"),
    (5, "Respiración monocromo"),
    (6, "Eco"),
)

# Report 0x08 slot order matches ms_11_page.xml & factory EEPROM:
#   0=Left, 1=Right, 2=Middle, 3=Bottom DPI button, 4=Back side ("5."), 5=Forward side ("4.")
#   slots 6..17 preserve reserved hardware/scroll-wheel binds intact.
MOUSE_BUTTON_SLOTS: tuple[tuple[int, str], ...] = (
    (0, "Botón 1 (Clic izquierdo)"),
    (1, "Botón 2 (Clic derecho)"),
    (2, "Botón 3 (Rueda / Central)"),
    (5, "Botón 4 (Lateral adelante)"),
    (4, "Botón 5 (Lateral atrás)"),
    (3, "Botón 6 (Botón DPI inferior)"),
)

# 3-byte HID button wire descriptors verified against AttackShark.exe (0x4e5d38 + 0x420a90) & factory 0x08.
MOUSE_BUTTON_ACTIONS: tuple[tuple[str, tuple[int, int, int], str], ...] = (
    ("left_click", (0x02, 0x00, 0x00), "Clic izquierdo"),
    ("right_click", (0x03, 0x00, 0x00), "Clic derecho"),
    ("middle_click", (0x04, 0x00, 0x00), "Clic central"),
    ("forward", (0x06, 0x00, 0x00), "Adelante (Navegador)"),
    ("back", (0x05, 0x00, 0x00), "Atrás (Navegador)"),
    ("double_click", (0x07, 0x00, 0x00), "Doble clic"),
    ("fire_key", (0x08, 0x00, 0x00), "Disparo rápido"),
    ("easy_aim", (0x10, 0x00, 0x03), "Apuntar fácil (Francotirador)"),
    ("dpi_loop", (0x0D, 0x00, 0x00), "Ciclo DPI"),
    ("dpi_up", (0x0E, 0x00, 0x00), "DPI +"),
    ("dpi_down", (0x0F, 0x00, 0x00), "DPI -"),
    ("scroll_up", (0x09, 0x00, 0x00), "Desplazar arriba"),
    ("scroll_down", (0x0A, 0x00, 0x00), "Desplazar abajo"),
    ("disabled", (0x01, 0x00, 0x00), "Deshabilitado"),
    ("play_pause", (0x18, 0x00, 0x00), "Reproducir / Pausar"),
    ("next_track", (0x17, 0x00, 0x00), "Pista siguiente"),
    ("prev_track", (0x16, 0x00, 0x00), "Pista anterior"),
    ("stop_media", (0x19, 0x00, 0x00), "Detener media"),
    ("mute", (0x1A, 0x00, 0x00), "Silenciar audio"),
    ("vol_up", (0x1B, 0x00, 0x00), "Subir volumen"),
    ("vol_down", (0x1C, 0x00, 0x00), "Bajar volumen"),
    ("media_player", (0x15, 0x00, 0x00), "Reproductor multimedia"),
    ("browser_home", (0x25, 0x00, 0x00), "Inicio del navegador"),
    ("calculator", (0x1D, 0x00, 0x00), "Calculadora"),
    ("ctrl_c", (0x11, 0x01, 0x06), "Ctrl + C (Copiar)"),
    ("ctrl_v", (0x11, 0x01, 0x19), "Ctrl + V (Pegar)"),
    ("ctrl_x", (0x11, 0x01, 0x1B), "Ctrl + X (Cortar)"),
    ("ctrl_z", (0x11, 0x01, 0x1D), "Ctrl + Z (Deshacer)"),
    ("ctrl_a", (0x11, 0x01, 0x04), "Ctrl + A (Seleccionar todo)"),
    ("alt_tab", (0x11, 0x04, 0x2B), "Alt + Tab"),
    ("alt_f4", (0x11, 0x04, 0x3D), "Alt + F4 (Cerrar ventana)"),
    ("win_d", (0x11, 0x08, 0x07), "Win + D (Escritorio)"),
    ("profile_cycle", (0x34, 0x00, 0x00), "Cambiar perfil"),
)

# Exact 18-slot factory EEPROM array observed on live X8 SE (Report 0x08).
DEFAULT_BUTTON_SLOTS_18: tuple[tuple[int, int, int], ...] = (
    (0x02, 0x00, 0x00),
    (0x03, 0x00, 0x00),
    (0x04, 0x00, 0x00),
    (0x0D, 0x00, 0x00),
    (0x05, 0x00, 0x00),
    (0x06, 0x00, 0x00),
    (0x3C, 0x00, 0x00),
    (0x00, 0x00, 0x00),
    (0x00, 0x00, 0x00),
    (0x00, 0x00, 0x00),
    (0x00, 0x00, 0x00),
    (0x00, 0x00, 0x00),
    (0x00, 0x00, 0x00),
    (0x00, 0x00, 0x00),
    (0x00, 0x00, 0x00),
    (0x00, 0x00, 0x00),
    (0x0A, 0x00, 0x00),
    (0x09, 0x00, 0x00),
)

_POLLING_TO_CODE = {125: 0x08, 250: 0x04, 500: 0x02, 1000: 0x01}
_CODE_TO_POLLING = {v: k for k, v in _POLLING_TO_CODE.items()}
_ACTION_BY_TRIPLET = {triplet: key for key, triplet, _ in MOUSE_BUTTON_ACTIONS}
_TRIPLET_BY_ACTION = {key: triplet for key, triplet, _ in MOUSE_BUTTON_ACTIONS}


@dataclass(frozen=True)
class X8SEDeviceInfo:
    """Discovered Linux hidraw endpoint for an Attack Shark X8 SE mouse/dongle."""

    hidraw_path: str
    vendor_id: int
    product_id: int
    name: str
    phys: str
    uniq: str
    has_permission: bool
    is_feature_interface: bool

    @property
    def vid_pid(self) -> str:
        return f"{self.vendor_id:04x}:{self.product_id:04x}"


@dataclass(frozen=True)
class X8SEInputEvent:
    """Parsed async/ACK status event from Vendor Input Report 0x03 or 0x07."""

    kind: str  # "battery" | "dpi_stage" | "sleep" | "light" | "unknown"
    value: int
    status: int = 0
    ack_report_id: int = 0
    raw: bytes = b""


@dataclass
class X8SEMouseConfig:
    """Full device configuration state for the Attack Shark X8 SE."""

    dpi_stages: list[int] = field(default_factory=lambda: list(DEFAULT_DPI_VALUES))
    dpi_enabled: list[bool] = field(default_factory=lambda: [True, True, True, True, True, True, False, False])
    dpi_colors: list[tuple[int, int, int]] = field(default_factory=lambda: list(DEFAULT_DPI_COLORS))
    active_dpi_stage: int = 2  # 1-based stage (1..8)
    polling_rate_hz: int = 1000
    debounce_ms: int = 8  # valid mouse multiples: 4..50 ms (ms_11_page.xml min=2 max=25 * 2ms)
    sleep_minutes: int = 10
    light_mode: int = 0
    light_brightness: int = 8
    light_breath_speed: int = 6
    light_color: tuple[int, int, int] = (0, 255, 0)
    light_off_seconds: int = 1  # wire raw units 1..60 (0.5 min increments per ms_11_page.xml)
    angle_snap: bool = False
    ripple_control: bool = True
    buttons: list[tuple[int, int, int]] = field(default_factory=lambda: list(DEFAULT_BUTTON_SLOTS_18))
    selected_mouse_model: str = "attack_shark_x8_se"
    mouse_3d_colors: dict[str, str] = field(default_factory=dict)

    def normalized(self) -> "X8SEMouseConfig":
        """Return a defensively clamped copy safe to serialize to mouse EEPROM."""
        stages = [clamp_dpi(v) for v in (list(self.dpi_stages) + list(DEFAULT_DPI_VALUES))[:8]]
        enabled = [bool(v) for v in (list(self.dpi_enabled) + [False] * 8)[:8]]
        if not any(enabled[:6]):
            enabled[0] = True
        colors = [
            (
                max(0, min(255, int(c[0]))),
                max(0, min(255, int(c[1]))),
                max(0, min(255, int(c[2]))),
            )
            for c in (list(self.dpi_colors) + list(DEFAULT_DPI_COLORS))[:8]
        ]
        active = max(1, min(8, int(self.active_dpi_stage)))
        polling = int(self.polling_rate_hz) if int(self.polling_rate_hz) in _POLLING_TO_CODE else 1000
        debounce = max(4, min(50, int(round(int(self.debounce_ms) / 2.0) * 2)))
        sleep_min = max(1, min(60, int(self.sleep_minutes)))
        l_mode = max(0, min(11, int(self.light_mode)))
        l_bright = max(1, min(8, int(self.light_brightness)))
        l_speed = max(1, min(8, int(self.light_breath_speed)))
        lc = (
            max(0, min(255, int(self.light_color[0]))),
            max(0, min(255, int(self.light_color[1]))),
            max(0, min(255, int(self.light_color[2]))),
        )
        l_off = max(1, min(60, int(self.light_off_seconds)))
        raw_btns = list(self.buttons) + list(DEFAULT_BUTTON_SLOTS_18)[len(self.buttons) :]
        btns = [
            (int(b[0]) & 0xFF, int(b[1]) & 0xFF, int(b[2]) & 0xFF)
            for b in raw_btns[:18]
        ]
        clean_palette = {
            str(k): str(v)
            for k, v in (self.mouse_3d_colors or {}).items()
            if isinstance(k, str) and isinstance(v, str)
        }
        return X8SEMouseConfig(
            dpi_stages=stages,
            dpi_enabled=enabled,
            dpi_colors=colors,
            active_dpi_stage=active,
            polling_rate_hz=polling,
            debounce_ms=debounce,
            sleep_minutes=sleep_min,
            light_mode=l_mode,
            light_brightness=l_bright,
            light_breath_speed=l_speed,
            light_color=lc,
            light_off_seconds=l_off,
            angle_snap=bool(self.angle_snap),
            ripple_control=bool(self.ripple_control),
            buttons=btns,
            selected_mouse_model=str(self.selected_mouse_model or "attack_shark_x8_se"),
            mouse_3d_colors=clean_palette,
        )


def compute_checksum(payload: Iterable[int]) -> tuple[int, int]:
    """Compute the 16-bit big-endian sum checksum used by Attack Shark MS_11 packets."""
    total = sum(int(b) & 0xFF for b in payload) & 0xFFFF
    return (total >> 8) & 0xFF, total & 0xFF


def clamp_dpi(dpi: int) -> int:
    """Snap and clamp DPI to valid X8 SE hardware steps (50..10000 step 50, 10100..25000 step 100)."""
    val = int(dpi)
    if val <= 50:
        return 50
    if val <= 10000:
        return max(50, min(10000, int(round(val / 50.0) * 50)))
    if val >= 25000:
        return 25000
    step = int(round(val / 100.0) * 100)
    return max(10100, min(25000, step))


def dpi_to_slider(dpi: int) -> int:
    """Convert real DPI into the AttackShark driver's internal slider index (1..350)."""
    d = clamp_dpi(dpi)
    if d <= 10000:
        return d // 50
    return (d // 100) + 100


def slider_to_dpi(slider: int) -> int:
    """Convert an AttackShark driver slider index (1..350) into real DPI."""
    s = max(1, min(350, int(slider)))
    if s <= 200:
        return s * 50
    return (s - 100) * 100


def dpi_to_raw(dpi: int) -> tuple[int, bool, bool]:
    """Encode DPI into ``(raw_byte, high_range_bit, gt220_flag)`` per MS_11 tables & live EEPROM."""
    d = clamp_dpi(dpi)
    if d >= 25000:
        # Exact factory representation seen on X8 SE for 25000 DPI: raw=0xc7 (199), high=0, gt220=1
        return 0xC7, False, True
    s = dpi_to_slider(d)
    if s <= 200:
        return _DPI_RAW_LUT[s - 1], False, False
    if s <= 220:
        return _DPI_RAW_LUT[s - 1], True, False
    # 12100..24900 DPI: match AttackShark.exe 0x42529e (lut_idx + 1) * 150 decode cleanly
    idx = max(0, min(199, int(round(d / 150.0)) - 1))
    return _DPI_RAW_LUT[idx], False, True


def dpi_from_raw(raw_byte: int, high_range: bool, gt220_flag: bool = False) -> int:
    """Decode ``(raw_byte, high_range_bit, gt220_flag)`` back into exact DPI."""
    rb = int(raw_byte) & 0xFF
    if rb == 0:
        return 800
    if gt220_flag:
        if high_range:
            sub_slice = _DPI_RAW_LUT[200:220]
            best_i = min(range(len(sub_slice)), key=lambda i: abs(sub_slice[i] - rb))
            return 20200 + best_i * 200
        # Matches AttackShark.exe @ 0x42529e: min(25000, (lut_idx + 1) * 150)
        sub_slice = _DPI_RAW_LUT[:200]
        best_i = min(range(len(sub_slice)), key=lambda i: abs(sub_slice[i] - rb))
        val = (best_i + 1) * 150
        return min(25000, int(round(val / 100.0) * 100))

    if high_range:
        sub_slice = _DPI_RAW_LUT[200:220]
        best_i = min(range(len(sub_slice)), key=lambda i: abs(sub_slice[i] - rb))
        return 10100 + best_i * 100

    sub_slice = _DPI_RAW_LUT[:200]
    best_i = min(range(len(sub_slice)), key=lambda i: abs(sub_slice[i] - rb))
    return (best_i + 1) * 50


def build_a0_query(report_id: int, length: int, flag: int = 1) -> bytes:
    """Build the 8-byte Report 0xA0 handshake / pre-read command."""
    return bytes((0xA0, report_id & 0xFF, length & 0xFF, 0x00, flag & 0xFF, 0x00, 0x00, 0x00))


def encode_report_06_polling_hz(hz: int) -> bytes:
    """Encode 9-byte Report 0x06 polling rate packet."""
    rate = int(hz)
    if rate not in _POLLING_TO_CODE:
        raise ValueError(f"Frecuencia de sondeo no soportada: {hz}")
    code = _POLLING_TO_CODE[rate]
    return bytes((0x06, 0x09, 0x01, code, (~code) & 0xFF, 0x00, 0x00, 0x00, 0x00))


def decode_report_06_polling_hz(buf: bytes) -> int:
    """Decode 9-byte Report 0x06 feature response into Hz (125..1000)."""
    if len(buf) < 5:
        raise ValueError("Report 0x06 demasiado corto")
    if (buf[0] & 0xFF) != 0x06:
        raise ValueError(f"Report ID inválido en 0x06: 0x{buf[0]:02x}")
    code = buf[3] & 0xFF
    if ((~code) & 0xFF) != (buf[4] & 0xFF):
        raise ValueError("Checksum inválido en Report 0x06")
    return _CODE_TO_POLLING.get(code, 1000)


def encode_report_05_misc(cfg: X8SEMouseConfig) -> bytes:
    """Encode 15-byte Report 0x05 (lighting, sleep, light_off, debounce_ms)."""
    norm = cfg.normalized()
    b3 = (norm.light_mode & 0x0F) << 4
    b4 = (norm.sleep_minutes & 0xF0) | ((9 - norm.light_breath_speed) & 0x0F)
    low_bright = norm.light_brightness & 0x0F if norm.light_mode in (1, 5) else 0x08
    b5 = ((norm.sleep_minutes & 0x0F) << 4) | low_bright
    r, g, b = norm.light_color
    l_off = norm.light_off_seconds & 0xFF
    deb_raw = max(2, min(25, norm.debounce_ms // 2))

    body = bytearray(
        (
            0x05,
            0x0F,
            0x01,
            b3,
            b4,
            b5,
            r & 0xFF,
            g & 0xFF,
            b & 0xFF,
            l_off,
            deb_raw,
            0x00,
            0x00,
            0x00,
            0x00,
        )
    )
    hi, lo = compute_checksum(body[3:11])
    body[11] = hi
    body[12] = lo
    return bytes(body)


def decode_report_05_misc(buf: bytes, target: X8SEMouseConfig | None = None) -> X8SEMouseConfig:
    """Decode 15-byte Report 0x05 response into ``X8SEMouseConfig``."""
    if len(buf) < 13:
        raise ValueError("Report 0x05 demasiado corto")
    if (buf[0] & 0xFF) != 0x05:
        raise ValueError(f"Report ID inválido en 0x05: 0x{buf[0]:02x}")
    hi, lo = compute_checksum(buf[3:11])
    if (buf[11] & 0xFF, buf[12] & 0xFF) != (hi, lo):
        raise ValueError("Checksum inválido en Report 0x05")
    out = target.normalized() if target is not None else X8SEMouseConfig()
    p = buf[3:11]
    out.light_mode = max(0, min(11, (p[0] >> 4) & 0x0F))
    inv_speed = p[1] & 0x0F
    out.light_breath_speed = max(1, min(8, 9 - inv_speed))
    bright = p[2] & 0x0F
    out.light_brightness = max(1, min(8, bright))
    sleep_min = (p[1] & 0xF0) | ((p[2] >> 4) & 0x0F)
    out.sleep_minutes = max(1, min(60, sleep_min if sleep_min > 0 else out.sleep_minutes))
    out.light_color = (p[3] & 0xFF, p[4] & 0xFF, p[5] & 0xFF)
    out.light_off_seconds = max(1, min(60, p[6] & 0xFF))
    deb_raw = max(2, min(25, p[7] & 0xFF))
    out.debounce_ms = deb_raw * 2
    return out


def encode_report_04_dpi(cfg: X8SEMouseConfig) -> bytes:
    """Encode 56-byte Report 0x04 (DPI stages, colors, angle_snap, ripple_control)."""
    norm = cfg.normalized()
    body = bytearray(56)
    body[0] = 0x04
    body[1] = 0x38
    body[2] = 0x01
    body[3] = 1 if norm.angle_snap else 0
    body[4] = 1 if norm.ripple_control else 0

    enabled_mask = 0
    gt220_mask = 0
    for idx in range(8):
        enabled = bool(norm.dpi_enabled[idx])
        if enabled:
            enabled_mask |= 1 << idx
        if not enabled and idx >= 6:
            raw_val, high_bit, gt220 = 0, False, False
        else:
            raw_val, high_bit, gt220 = dpi_to_raw(norm.dpi_stages[idx])
        if gt220:
            gt220_mask |= 1 << idx
        body[8 + idx] = raw_val & 0xFF
        body[16 + idx] = 1 if high_bit else 0
        c_idx = 25 + idx * 3
        r, g, b = norm.dpi_colors[idx]
        body[c_idx] = r & 0xFF
        body[c_idx + 1] = g & 0xFF
        body[c_idx + 2] = b & 0xFF

    body[5] = enabled_mask & 0xFF
    body[6] = 0x00
    body[7] = gt220_mask & 0xFF
    body[24] = norm.active_dpi_stage & 0xFF
    body[49] = 0x02

    hi, lo = compute_checksum(body[3:50])
    body[50] = hi
    body[51] = lo
    return bytes(body)


def decode_report_04_dpi(buf: bytes, target: X8SEMouseConfig | None = None) -> X8SEMouseConfig:
    """Decode 56-byte Report 0x04 response into ``X8SEMouseConfig``."""
    if len(buf) < 52:
        raise ValueError("Report 0x04 demasiado corto")
    if (buf[0] & 0xFF) != 0x04:
        raise ValueError(f"Report ID inválido en 0x04: 0x{buf[0]:02x}")
    hi, lo = compute_checksum(buf[3:50])
    if (buf[50] & 0xFF, buf[51] & 0xFF) != (hi, lo):
        raise ValueError("Checksum inválido en Report 0x04")
    out = target.normalized() if target is not None else X8SEMouseConfig()
    out.angle_snap = bool(buf[3])
    out.ripple_control = bool(buf[4])
    enabled_mask = buf[5] & 0xFF
    gt220_mask = (buf[6] | buf[7]) & 0xFF
    for idx in range(8):
        out.dpi_enabled[idx] = bool(enabled_mask & (1 << idx))
        raw_val = buf[8 + idx] & 0xFF
        high_bit = bool(buf[16 + idx])
        gt220 = bool(gt220_mask & (1 << idx))
        out.dpi_stages[idx] = dpi_from_raw(raw_val, high_bit, gt220)
        c_idx = 25 + idx * 3
        out.dpi_colors[idx] = (buf[c_idx] & 0xFF, buf[c_idx + 1] & 0xFF, buf[c_idx + 2] & 0xFF)
    active = buf[24] & 0xFF
    out.active_dpi_stage = max(1, min(8, active if active > 0 else 1))
    return out


def has_left_click(buttons: Iterable[tuple[int, int, int]]) -> bool:
    """Return True if at least one active slot (0..15) is bound to Left Click (0x02, 0x00, 0x00)."""
    for idx, triplet in enumerate(buttons):
        if idx >= 16:
            break
        if (int(triplet[0]) & 0xFF, int(triplet[1]) & 0xFF, int(triplet[2]) & 0xFF) == LEFT_CLICK_TRIPLET:
            return True
    return False


def encode_report_08_buttons(buttons: Iterable[tuple[int, int, int]]) -> bytes:
    """Encode 59-byte Report 0x08 (preserving all 18 button slots & Left-Click safety lock)."""
    btn_list = [(int(b[0]) & 0xFF, int(b[1]) & 0xFF, int(b[2]) & 0xFF) for b in buttons]
    padded = btn_list + list(DEFAULT_BUTTON_SLOTS_18)[len(btn_list) :]
    padded = padded[:18]
    if not has_left_click(padded):
        raise ValueError("Al menos un botón activo (1..16) debe mantenerse como Clic izquierdo")
    body = bytearray(59)
    body[0] = 0x08
    body[1] = 0x3B
    body[2] = 0x01
    for i, triplet in enumerate(padded):
        off = 3 + i * 3
        body[off] = triplet[0]
        body[off + 1] = triplet[1]
        body[off + 2] = triplet[2]
    hi, lo = compute_checksum(body[3:57])
    body[57] = hi
    body[58] = lo
    return bytes(body)


def validate_safe_feature_packet(payload: bytes) -> None:
    """Enforce strict Report ID, length, header, range, checksum, and Left-Click safety invariants."""
    if not isinstance(payload, (bytes, bytearray)) or not payload:
        raise ValueError("Paquete HID vacío o tipo inválido")
    rid = payload[0] & 0xFF
    expected_len = SAFE_TX_REPORT_LENGTHS.get(rid)
    if expected_len is None:
        raise ValueError(
            f"Report ID 0x{rid:02x} bloqueado por seguridad: solo se permiten {sorted(SAFE_TX_REPORT_LENGTHS)}"
        )
    if len(payload) != expected_len:
        raise ValueError(f"Longitud inválida para Report 0x{rid:02x}: {len(payload)} != {expected_len}")

    if rid == 0xA0:
        target_rid = payload[1] & 0xFF
        if target_rid not in SAFE_A0_QUERY_REPORT_IDS:
            raise ValueError(f"Consulta 0xA0 bloqueada para Report ID 0x{target_rid:02x}")
        expected_target_len = 8 if target_rid == 0x0B else SAFE_TX_REPORT_LENGTHS[target_rid]
        if (payload[2] & 0xFF) != expected_target_len or payload[3] != 0:
            raise ValueError(f"Encabezado 0xA0 inválido para Report 0x{target_rid:02x}")
        if (payload[4] & 0xFF) not in (0, 1) or bytes(payload[5:8]) != b"\x00\x00\x00":
            raise ValueError("Parámetros de consulta 0xA0 fuera de rango seguro")
        return

    if (payload[1] & 0xFF, payload[2] & 0xFF) != (expected_len, 0x01):
        raise ValueError(f"Encabezado inválido para Report 0x{rid:02x}: 0x{payload[1]:02x} 0x{payload[2]:02x}")

    if rid == 0x04:
        if (payload[3] & 0xFF) not in (0, 1) or (payload[4] & 0xFF) not in (0, 1):
            raise ValueError("Flags angle_snap/ripple_control inválidos en Report 0x04")
        if (payload[5] & 0x3F) == 0:
            raise ValueError("Report 0x04 debe mantener al menos una etapa DPI activa (1..6)")
        if not (1 <= (payload[24] & 0xFF) <= 8):
            raise ValueError(f"Etapa DPI activa fuera de rango en Report 0x04: {payload[24]}")
        hi, lo = compute_checksum(payload[3:50])
        if (payload[50] & 0xFF, payload[51] & 0xFF) != (hi, lo):
            raise ValueError("Checksum inválido en Report 0x04 saliente")
    elif rid == 0x05:
        if ((payload[3] >> 4) & 0x0F) > 11:
            raise ValueError("Modo de iluminación fuera de rango en Report 0x05")
        if not (1 <= (payload[9] & 0xFF) <= 60):
            raise ValueError(f"Temporizador LED/sueño profundo fuera de rango en Report 0x05: {payload[9]}")
        if not (2 <= (payload[10] & 0xFF) <= 25):
            raise ValueError(f"Debounce fuera de rango seguro (4..50 ms) en Report 0x05: raw={payload[10]}")
        hi, lo = compute_checksum(payload[3:11])
        if (payload[11] & 0xFF, payload[12] & 0xFF) != (hi, lo):
            raise ValueError("Checksum inválido en Report 0x05 saliente")
    elif rid == 0x06:
        code = payload[3] & 0xFF
        if code not in _CODE_TO_POLLING:
            raise ValueError(f"Código de polling inválido en Report 0x06: 0x{code:02x}")
        if (payload[4] & 0xFF) != ((~code) & 0xFF):
            raise ValueError("Checksum invertido inválido en Report 0x06 saliente")
    elif rid == 0x08:
        hi, lo = compute_checksum(payload[3:57])
        if (payload[57] & 0xFF, payload[58] & 0xFF) != (hi, lo):
            raise ValueError("Checksum inválido en Report 0x08 saliente")
        slots = [
            (payload[3 + i * 3] & 0xFF, payload[4 + i * 3] & 0xFF, payload[5 + i * 3] & 0xFF)
            for i in range(18)
        ]
        if not has_left_click(slots):
            raise ValueError("Report 0x08 rechazado: al menos un botón debe seguir como Clic izquierdo")


def diff_report_packets(
    cfg: X8SEMouseConfig,
    baseline: X8SEMouseConfig | None = None,
) -> list[tuple[int, bytes]]:
    """Return ordered ``(report_id, packet)`` pairs that differ from ``baseline`` (or all 4 if None)."""
    norm = cfg.normalized()
    target_pkts = (
        (0x04, encode_report_04_dpi(norm)),
        (0x05, encode_report_05_misc(norm)),
        (0x06, encode_report_06_polling_hz(norm.polling_rate_hz)),
        (0x08, encode_report_08_buttons(norm.buttons)),
    )
    if baseline is None:
        return list(target_pkts)
    base_norm = baseline.normalized()
    base_map = {
        0x04: encode_report_04_dpi(base_norm),
        0x05: encode_report_05_misc(base_norm),
        0x06: encode_report_06_polling_hz(base_norm.polling_rate_hz),
        0x08: encode_report_08_buttons(base_norm.buttons),
    }
    return [(rid, pkt) for rid, pkt in target_pkts if base_map.get(rid) != pkt]


def decode_report_08_buttons(buf: bytes) -> list[tuple[int, int, int]]:
    """Decode 59-byte Report 0x08 response into all 18 button 3-byte triplets."""
    if len(buf) < 59:
        raise ValueError("Report 0x08 demasiado corto")
    if (buf[0] & 0xFF) != 0x08:
        raise ValueError(f"Report ID inválido en 0x08: 0x{buf[0]:02x}")
    hi, lo = compute_checksum(buf[3:57])
    if (buf[57] & 0xFF, buf[58] & 0xFF) != (hi, lo):
        raise ValueError("Checksum inválido en Report 0x08")
    res: list[tuple[int, int, int]] = []
    for i in range(18):
        off = 3 + i * 3
        res.append((buf[off] & 0xFF, buf[off + 1] & 0xFF, buf[off + 2] & 0xFF))
    return res


def button_triplet_to_action(triplet: tuple[int, int, int]) -> str:
    """Return known action key for a 3-byte triplet, or ``'custom'``."""
    return _ACTION_BY_TRIPLET.get((triplet[0] & 0xFF, triplet[1] & 0xFF, triplet[2] & 0xFF), "custom")


def action_to_button_triplet(action_key: str, slot_index: int = 0) -> tuple[int, int, int]:
    """Resolve an action key back to its 3-byte HID descriptor."""
    if action_key in _TRIPLET_BY_ACTION:
        return _TRIPLET_BY_ACTION[action_key]
    idx = max(0, min(len(DEFAULT_BUTTON_SLOTS_18) - 1, slot_index))
    return DEFAULT_BUTTON_SLOTS_18[idx]


def parse_input_event(buf: bytes) -> X8SEInputEvent | None:
    """Parse async/ACK status, battery, and DPI interrupt packet (Report 0x03 or 0x07)."""
    if len(buf) < 3:
        return None
    rid = buf[0] & 0xFF
    if rid == 0x03 and len(buf) >= 5:
        status = buf[1] & 0xFF
        pct = max(0, min(100, buf[2] & 0xFF))
        ack_rid = buf[4] & 0xFF
        return X8SEInputEvent(kind="battery", value=pct, status=status, ack_report_id=ack_rid, raw=bytes(buf))
    if rid == 0x07:
        sub = buf[1] & 0xF0
        if sub == 0x10:
            return X8SEInputEvent(kind="dpi_stage", value=max(1, min(8, buf[2] & 0xFF)), raw=bytes(buf))
        if sub == 0x40:
            status = buf[2] & 0xFF
            pct = max(0, min(100, buf[3] & 0xFF)) if len(buf) > 3 else 0
            return X8SEInputEvent(kind="battery", value=pct, status=status, raw=bytes(buf))
        if sub == 0x50:
            return X8SEInputEvent(kind="sleep", value=0 if buf[2] == 0 else 1, status=buf[2] & 0xFF, raw=bytes(buf))
        if sub == 0x60:
            pct10 = max(1, min(10, buf[2] & 0xFF)) * 10
            return X8SEInputEvent(kind="battery", value=pct10, status=2, raw=bytes(buf))
        if sub == 0x70:
            return X8SEInputEvent(kind="light", value=(buf[2] >> 4) & 0x0F, status=buf[2] & 0xFF, raw=bytes(buf))
        return X8SEInputEvent(kind="unknown", value=buf[2] & 0xFF, status=buf[1] & 0xFF, raw=bytes(buf))
    return None


def _is_vendor_feature_rdesc(rdesc: bytes) -> bool:
    """Return True if a HID report descriptor advertises vendor feature reports 0x04/0x05/0xA0."""
    if not rdesc:
        return False
    return (b"\xb1" in rdesc) and ((b"\x85\xa0" in rdesc) or (b"\x85\x04" in rdesc))


def find_x8se_hidraw_devices(sysfs_root: Path | None = None) -> list[X8SEDeviceInfo]:
    """Enumerate connected Attack Shark X8 SE hidraw interfaces from sysfs."""
    root = sysfs_root or Path("/sys/class/hidraw")
    if not root.exists():
        return []

    found: list[X8SEDeviceInfo] = []
    for entry in sorted(root.iterdir(), key=lambda p: p.name):
        if not entry.name.startswith("hidraw"):
            continue
        uevent_path = entry / "device" / "uevent"
        if not uevent_path.exists():
            continue
        try:
            uevent = uevent_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue

        props: dict[str, str] = {}
        for line in uevent.splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                props[k.strip()] = v.strip()

        hid_id = props.get("HID_ID", "")
        parts = hid_id.split(":")
        if len(parts) != 3:
            continue
        try:
            vid = int(parts[1], 16)
            pid = int(parts[2], 16)
        except ValueError:
            continue
        if vid != X8SE_VENDOR_ID or pid not in X8SE_PRODUCT_IDS:
            continue

        rdesc = b""
        rdesc_path = entry / "device" / "report_descriptor"
        try:
            if rdesc_path.exists():
                rdesc = rdesc_path.read_bytes()
        except OSError:
            pass

        dev_path = f"/dev/{entry.name}"
        has_perm = os.access(dev_path, os.R_OK | os.W_OK)
        found.append(
            X8SEDeviceInfo(
                hidraw_path=dev_path,
                vendor_id=vid,
                product_id=pid,
                name=props.get("HID_NAME", "Attack Shark X8 SE"),
                phys=props.get("HID_PHYS", ""),
                uniq=props.get("HID_UNIQ", ""),
                has_permission=has_perm,
                is_feature_interface=_is_vendor_feature_rdesc(rdesc),
            )
        )

    found.sort(key=lambda d: (not d.is_feature_interface, not d.has_permission, d.hidraw_path))
    return found


def load_x8se_config(path: Path | None = None) -> X8SEMouseConfig:
    """Load saved Attack Shark X8 SE profile from JSON, falling back to defaults."""
    target = path or _default_config_path()
    if not target.exists():
        return X8SEMouseConfig()
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return X8SEMouseConfig()
    if not isinstance(raw, dict):
        return X8SEMouseConfig()

    def _as_int(v: object, default: int) -> int:
        if isinstance(v, bool):
            return default
        try:
            return int(v)  # type: ignore[arg-type]
        except (TypeError, ValueError, OverflowError):
            return default

    def _parse_rgb_list(items: object, fallback: tuple[tuple[int, int, int], ...]) -> list[tuple[int, int, int]]:
        if not isinstance(items, list):
            return list(fallback)
        out: list[tuple[int, int, int]] = []
        for idx, c in enumerate(items[:8]):
            fb = fallback[idx] if idx < len(fallback) else fallback[0]
            if isinstance(c, (list, tuple)) and len(c) >= 3:
                out.append((_as_int(c[0], fb[0]), _as_int(c[1], fb[1]), _as_int(c[2], fb[2])))
        return out or list(fallback)

    lc_raw = raw.get("light_color", [0, 255, 0])
    light_color = (
        (_as_int(lc_raw[0], 0), _as_int(lc_raw[1], 255), _as_int(lc_raw[2], 0))
        if isinstance(lc_raw, (list, tuple)) and len(lc_raw) >= 3
        else (0, 255, 0)
    )
    btns_raw = raw.get("buttons", list(DEFAULT_BUTTON_SLOTS_18))
    buttons: list[tuple[int, int, int]] = []
    if isinstance(btns_raw, list):
        for i in range(18):
            fb_b = DEFAULT_BUTTON_SLOTS_18[i]
            if i < len(btns_raw) and isinstance(btns_raw[i], (list, tuple)) and len(btns_raw[i]) >= 3:
                cand = (_as_int(btns_raw[i][0], fb_b[0]), _as_int(btns_raw[i][1], fb_b[1]), _as_int(btns_raw[i][2], fb_b[2]))
                buttons.append(cand if cand in _ACTION_BY_TRIPLET else fb_b)
            else:
                buttons.append(fb_b)
    if not has_left_click(buttons or DEFAULT_BUTTON_SLOTS_18):
        if buttons:
            buttons[0] = LEFT_CLICK_TRIPLET

    raw_stages = raw.get("dpi_stages", DEFAULT_DPI_VALUES)
    dpi_stages = (
        [_as_int(v, DEFAULT_DPI_VALUES[i] if i < len(DEFAULT_DPI_VALUES) else 800) for i, v in enumerate(raw_stages[:8])]
        if isinstance(raw_stages, list)
        else list(DEFAULT_DPI_VALUES)
    )
    raw_en = raw.get("dpi_enabled", [True] * 6 + [False, False])
    dpi_enabled = (
        [bool(v) if isinstance(v, bool) else (i < 6) for i, v in enumerate(raw_en[:8])]
        if isinstance(raw_en, list)
        else ([True] * 6 + [False, False])
    )

    cfg = X8SEMouseConfig(
        dpi_stages=dpi_stages,
        dpi_enabled=dpi_enabled,
        dpi_colors=_parse_rgb_list(raw.get("dpi_colors"), DEFAULT_DPI_COLORS),
        active_dpi_stage=_as_int(raw.get("active_dpi_stage", 2), 2),
        polling_rate_hz=_as_int(raw.get("polling_rate_hz", 1000), 1000),
        debounce_ms=_as_int(raw.get("debounce_ms", 8), 8),
        sleep_minutes=_as_int(raw.get("sleep_minutes", 10), 10),
        light_mode=_as_int(raw.get("light_mode", 0), 0),
        light_brightness=_as_int(raw.get("light_brightness", 8), 8),
        light_breath_speed=_as_int(raw.get("light_breath_speed", 5), 5),
        light_color=light_color,
        light_off_seconds=_as_int(raw.get("light_off_seconds", 1), 1),
        angle_snap=bool(raw.get("angle_snap", False)) if isinstance(raw.get("angle_snap", False), bool) else False,
        ripple_control=bool(raw.get("ripple_control", True)) if isinstance(raw.get("ripple_control", True), bool) else True,
        buttons=buttons or list(DEFAULT_BUTTON_SLOTS_18),
        selected_mouse_model=str(raw.get("selected_mouse_model", "attack_shark_x8_se") or "attack_shark_x8_se"),
        mouse_3d_colors=(
            dict(raw.get("mouse_3d_colors"))
            if isinstance(raw.get("mouse_3d_colors"), dict)
            else {}
        ),
    )
    return cfg.normalized()


def save_x8se_config(cfg: X8SEMouseConfig, path: Path | None = None) -> None:
    """Persist Attack Shark X8 SE settings cleanly to JSON."""
    target = path or _default_config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    data = asdict(cfg.normalized())
    target.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


class X8SEClient:
    """Blocking hidraw Feature-Report client for Attack Shark X8 SE."""

    def __init__(self, hidraw_path: str | None = None, *, sysfs_root: Path | None = None) -> None:
        self.hidraw_path = hidraw_path
        self.sysfs_root = sysfs_root

    def resolve_device(self) -> X8SEDeviceInfo | None:
        """Pick the matching feature interface hidraw device."""
        devs = find_x8se_hidraw_devices(sysfs_root=self.sysfs_root)
        if not devs:
            return None
        if self.hidraw_path:
            for d in devs:
                if d.hidraw_path == self.hidraw_path:
                    return d
            return None
        for d in devs:
            if d.is_feature_interface:
                return d
        return devs[0]

    def _open_fd(self) -> int:
        from .registry import verify_write_target_safety

        dev = self.resolve_device()
        if dev is None:
            raise FileNotFoundError("Attack Shark X8 SE compatible no detectado en /sys/class/hidraw")
        if dev.vendor_id != X8SE_VENDOR_ID or dev.product_id not in X8SE_PRODUCT_IDS:
            raise ValueError(
                f"BLOQUEO DE SEGURIDAD: {dev.hidraw_path} ({dev.vendor_id:04X}:{dev.product_id:04X}) "
                "no pertenece a Attack Shark X8 SE."
            )
        verify_write_target_safety(
            "attack_shark_x8_se",
            dev.hidraw_path,
            sysfs_root=self.sysfs_root,
            expected_driver_id="x8se",
        )
        if not dev.has_permission:
            raise PermissionError(errno.EACCES, "Sin permiso de lectura/escritura en " + dev.hidraw_path)
        return os.open(dev.hidraw_path, os.O_RDWR | os.O_NONBLOCK)

    @staticmethod
    def _acquire_flock(fd: int) -> None:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
        except OSError as exc:
            if exc.errno not in (errno.ENOTTY, errno.ENOSYS, errno.EBADF, errno.EINVAL):
                raise

    @staticmethod
    def _release_flock(fd: int) -> None:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass

    @staticmethod
    def _set_feature(fd: int, payload: bytes) -> None:
        raw = bytes(payload)
        validate_safe_feature_packet(raw)
        buf = bytearray(raw)
        fcntl.ioctl(fd, hidioc_sfeature(len(buf)), buf, True)

    @staticmethod
    def _get_feature(fd: int, report_id: int, length: int) -> bytes:
        buf = bytearray(length)
        buf[0] = report_id & 0xFF
        fcntl.ioctl(fd, hidioc_gfeature(length), buf, True)
        return bytes(buf)

    @staticmethod
    def _wait_irq_ack(fd: int, expected_rid: int | None = None, timeout_s: float = 0.55) -> X8SEInputEvent | None:
        """Wait briefly for Report 0x03 ACK/battery packet after a SetFeature write."""
        deadline = time.monotonic() + max(0.05, timeout_s)
        latest_battery: X8SEInputEvent | None = None
        while True:
            rem = deadline - time.monotonic()
            if rem <= 0:
                return latest_battery
            r, _, _ = select.select([fd], [], [], min(0.05, rem))
            if not r:
                continue
            try:
                pkt = os.read(fd, 64)
            except OSError:
                continue
            ev = parse_input_event(pkt)
            if ev is None:
                continue
            if ev.kind == "battery":
                latest_battery = ev
            if expected_rid is None or ev.ack_report_id == (expected_rid & 0xFF):
                return latest_battery

    def _cmd_a0(self, fd: int, report_id: int, length: int, flag: int = 1, retries: int = 6) -> bool:
        """Send Report 0xA0 command and wait until device ACKs buf[1] == 0x01."""
        cmd = build_a0_query(report_id, length, flag)
        for _ in range(max(1, retries)):
            try:
                self._set_feature(fd, cmd)
            except OSError:
                time.sleep(0.05)
                continue
            time.sleep(0.03)
            for _ in range(4):
                try:
                    resp = self._get_feature(fd, 0xA0, 8)
                    if len(resp) >= 2 and resp[1] == 0x01:
                        return True
                except OSError:
                    pass
                time.sleep(0.025)
        return False

    def read_from_mouse(self) -> tuple[X8SEMouseConfig, bool, X8SEInputEvent | None]:
        """Read current polling rate, DPI, sensor & light timers, and buttons from mouse.

        Returns ``(config, is_online, latest_input_event)``.
        """
        with _HIDRAW_IO_LOCK:
            fd = self._open_fd()
            self._acquire_flock(fd)
            try:
                if not self._cmd_a0(fd, 0x0B, 8, flag=0, retries=4):
                    return X8SEMouseConfig(), False, None
                b_resp = self._get_feature(fd, 0x0B, 8)
                word = ((b_resp[2] & 0xFF) << 8) | (b_resp[3] & 0xFF)
                if word == 0x0000:
                    return X8SEMouseConfig(), False, None

                cfg = X8SEMouseConfig()

                if self._cmd_a0(fd, 0x06, 9, flag=1, retries=4):
                    r06 = self._get_feature(fd, 0x06, 9)
                    cfg.polling_rate_hz = decode_report_06_polling_hz(r06)

                if self._cmd_a0(fd, 0x05, 15, flag=1, retries=4):
                    r05 = self._get_feature(fd, 0x05, 15)
                    cfg = decode_report_05_misc(r05, cfg)

                if self._cmd_a0(fd, 0x04, 56, flag=1, retries=4):
                    r04 = self._get_feature(fd, 0x04, 56)
                    cfg = decode_report_04_dpi(r04, cfg)

                if self._cmd_a0(fd, 0x08, 59, flag=1, retries=4):
                    r08 = self._get_feature(fd, 0x08, 59)
                    cfg.buttons = decode_report_08_buttons(r08)

                # Drain any pending Report 0x03/0x07 battery event
                ev = None
                while select.select([fd], [], [], 0.02)[0]:
                    try:
                        parsed = parse_input_event(os.read(fd, 64))
                        if parsed is not None:
                            ev = parsed
                    except OSError:
                        break

                return cfg.normalized(), True, ev
            finally:
                self._release_flock(fd)
                os.close(fd)

    def _verify_written_reports(self, fd: int, expected: X8SEMouseConfig, written_rids: list[int]) -> None:
        """Read back each written report via 0xA0 and confirm EEPROM persisted consistent values."""
        for rid in written_rids:
            size = SAFE_TX_REPORT_LENGTHS[rid]
            if not self._cmd_a0(fd, rid, size, flag=1, retries=4):
                raise RuntimeError(f"El ratón no respondió al verificar Report 0x{rid:02x}")
            raw = self._get_feature(fd, rid, size)
            if rid == 0x06:
                got_hz = decode_report_06_polling_hz(raw)
                if got_hz != expected.polling_rate_hz:
                    raise RuntimeError(
                        f"Verificación fallida en Report 0x06: esperado {expected.polling_rate_hz} Hz, leído {got_hz} Hz"
                    )
            elif rid == 0x05:
                got = decode_report_05_misc(raw)
                if (
                    got.debounce_ms != expected.debounce_ms
                    or got.sleep_minutes != expected.sleep_minutes
                    or got.light_mode != expected.light_mode
                    or got.light_off_seconds != expected.light_off_seconds
                    or got.light_color != expected.light_color
                ):
                    raise RuntimeError("Verificación de EEPROM falló en Report 0x05")
            elif rid == 0x04:
                got = decode_report_04_dpi(raw)
                if (
                    got.active_dpi_stage != expected.active_dpi_stage
                    or got.dpi_enabled != expected.dpi_enabled
                    or got.angle_snap != expected.angle_snap
                    or got.ripple_control != expected.ripple_control
                    or got.dpi_colors != expected.dpi_colors
                    or any(abs(a - b) > 150 for a, b in zip(got.dpi_stages, expected.dpi_stages))
                ):
                    raise RuntimeError("Verificación de EEPROM falló en Report 0x04")
            elif rid == 0x08:
                got_btns = decode_report_08_buttons(raw)
                if got_btns != expected.buttons:
                    raise RuntimeError("Verificación de EEPROM falló en Report 0x08 (botones)")

    def apply_to_mouse(
        self,
        cfg: X8SEMouseConfig,
        baseline: X8SEMouseConfig | None = None,
        *,
        force_all: bool = False,
        verify: bool = True,
    ) -> tuple[X8SEMouseConfig, X8SEInputEvent | None]:
        """Write modified configuration reports safely to mouse EEPROM and verify persistence."""
        norm = cfg.normalized()
        packets = diff_report_packets(norm, None if force_all else baseline)
        for _, pkt in packets:
            validate_safe_feature_packet(pkt)
        if not packets:
            return norm, None

        with _HIDRAW_IO_LOCK:
            fd = self._open_fd()
            self._acquire_flock(fd)
            latest_ev: X8SEInputEvent | None = None
            try:
                while select.select([fd], [], [], 0.01)[0]:
                    os.read(fd, 64)

                written_rids: list[int] = []
                for rid, pkt in packets:
                    self._set_feature(fd, pkt)
                    ev = self._wait_irq_ack(fd, expected_rid=rid, timeout_s=0.55)
                    if ev is not None:
                        latest_ev = ev
                    written_rids.append(rid)
                    time.sleep(0.04)

                if verify and written_rids:
                    time.sleep(0.03)
                    self._verify_written_reports(fd, norm, written_rids)

                return norm, latest_ev
            finally:
                self._release_flock(fd)
                os.close(fd)

    def query_battery_via_polling_sync(self, current_hz: int = 1000) -> X8SEInputEvent | None:
        """Re-write current polling rate (no-op) to elicit a live Report 0x03 battery reading."""
        with _HIDRAW_IO_LOCK:
            fd = self._open_fd()
            self._acquire_flock(fd)
            try:
                while select.select([fd], [], [], 0.01)[0]:
                    os.read(fd, 64)
                self._set_feature(fd, encode_report_06_polling_hz(current_hz if current_hz in _POLLING_TO_CODE else 1000))
                return self._wait_irq_ack(fd, expected_rid=0x06, timeout_s=0.55)
            finally:
                self._release_flock(fd)
                os.close(fd)
