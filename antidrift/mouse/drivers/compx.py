"""Isolated native Linux hidraw driver for ATK COMPX mice (126 models).

Protocol specification reverse-engineered directly from ATK HUB 3.2.38
(``filter-Bz5CiMmb.js`` / ``mouse-skins-Bif9M5QU.js``).
Enforces strict isolation:
  - ``expected_driver_id == "atk_compx"`` ONLY
  - Allowed VIDs: ``0x373B`` (ATK) and ``0x3554`` (Compx 8K) — NEVER ``0x1D57``
  - Required HID descriptor: ``usagePage == 0xFF04``, ``usage == 0x02``
  - Hard-blocks OTA/Bootloader/FactoryReset/Pairing/LCD opcodes and unverified EEPROM addresses
  - Verifies hardware ``GetMouseCIDMID`` against model ``cid_mids`` before any write.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

from .common import (
    _ATK_HIDRAW_IO_LOCK,
    COMPX_VENDOR_IDS,
    DEFAULT_ATK_BUTTON_ACTIONS,
    ATKInputEvent,
    ATKMouseConfig,
    acquire_flock,
    has_left_click_action,
    hidraw_exchange,
    open_verified_atk_fd,
    release_flock,
)

COMPX_DRIVER_ID = "atk_compx"
COMPX_REPORT_ID = 0x08
COMPX_FRAME_SIZE = 16
COMPX_WIRE_SIZE = 17
COMPX_USAGE_PAGE = 0xFF04
COMPX_USAGE = 0x02

# Allowed command IDs (Pe enum)
CMD_GET_MOUSE_ONLINE = 3
CMD_GET_BATTERY = 4
CMD_SET_EEPROM = 7
CMD_GET_EEPROM = 8
CMD_GET_CID_MID = 16
CMD_GET_VERSION = 18
CMD_GET_DONGLE_VERSION = 29

# Permanently forbidden opcodes (bootloader / pairing / reset / firmware download)
FORBIDDEN_COMPX_OPCODES: frozenset[int] = frozenset({1, 2, 5, 9, 13, 19})
SAFE_COMPX_OPCODES: frozenset[int] = frozenset({3, 4, 6, 7, 8, 14, 15, 16, 18, 22, 23, 24, 25, 29})

# Safe EEPROM write addresses mapped to max validLen
SAFE_COMPX_WRITE_ADDRS: dict[int, int] = {
    0: 10,    # reportRate, maxDpi, currentDpi, bhop, buttonOperationMode
    10: 2,    # silentHeight
    12: 8,    # dpi1..dpi2
    20: 8,    # dpi3..dpi4
    28: 8,    # dpi5..dpi6
    36: 8,    # dpi7..dpi8
    44: 8,    # dpi1Color..dpi2Color
    52: 8,    # dpi3Color..dpi4Color
    60: 8,    # dpi5Color..dpi6Color
    68: 8,    # dpi7Color..dpi8Color
    76: 8,    # dpiRGBEffects, brightness, speed, enable
    96: 8,    # key0..key1
    100: 4,   # key1
    104: 8,   # key2..key3
    108: 4,   # key3
    112: 8,   # key4..key5
    116: 4,   # key5
    169: 10,  # stabilizationTime, motionSync, closeLedTime, linearCorrection, rippleControl
    181: 6,   # sensorEnable, sensorTime, sensorMode
    6912: 6,  # PAW3955MASTER dpi1..dpi8
    6918: 6,
    6924: 6,
    6930: 6,
    6936: 6,
    6942: 6,
    6948: 6,
    6954: 6,
}

COMPX_RATE_TO_CODE: dict[int, int] = {
    1000: 1,
    500: 2,
    250: 4,
    125: 8,
    2000: 16,
    4000: 32,
    8000: 64,
}
COMPX_CODE_TO_RATE: dict[int, int] = {v: k for k, v in COMPX_RATE_TO_CODE.items()}

# ATK COMPX button key descriptors [keyClass, keyValue1, keyValue2] (rr.buttonKeysValue)
COMPX_ACTION_TO_TRIPLET: dict[str, tuple[int, int, int]] = {
    "left_click": (1, 1, 0),
    "right_click": (1, 2, 0),
    "middle_click": (1, 4, 0),
    "back": (1, 8, 0),
    "forward": (1, 16, 0),
    "dpi_loop": (2, 1, 0),
    "dpi_up": (2, 2, 0),
    "dpi_down": (2, 3, 0),
    "disabled": (0, 0, 0),
}
COMPX_TRIPLET_TO_ACTION: dict[tuple[int, int, int], str] = {v: k for k, v in COMPX_ACTION_TO_TRIPLET.items()}

# Exact 200-entry LUTs extracted from filter-Bz5CiMmb.js (fe for PAW3315, pe for PAW3395SE/PAW3311/default)
_FE_HEX: tuple[int, ...] = (
    1, 2, 3, 4, 5, 6, 8, 9, 10, 11, 12, 14, 15, 16, 17, 19, 20, 21, 22, 23, 25, 26, 27, 28, 29,
    30, 32, 33, 34, 35, 36, 38, 39, 40, 41, 42, 44, 45, 46, 47, 48, 50, 51, 52, 53, 54, 55, 57,
    58, 59, 60, 61, 63, 64, 65, 66, 67, 69, 70, 71, 72, 73, 75, 76, 77, 78, 79, 80, 82, 83, 84,
    85, 86, 88, 89, 90, 91, 92, 94, 95, 96, 97, 98, 100, 101, 102, 103, 104, 105, 107, 108, 109,
    110, 111, 113, 114, 115, 116, 117, 119, 120, 121, 122, 123, 125, 126, 127, 128, 129, 131,
    132, 133, 134, 135, 136, 138, 139, 140, 141, 142, 144, 145, 146, 147, 148, 150, 151, 152,
    153, 154, 156, 157, 158, 159, 160, 161, 163, 164, 165, 166, 167, 169, 170, 171, 172, 173,
    175, 176, 177, 178, 179, 181, 182, 183, 184, 185, 186, 188, 189, 190, 191, 192, 194, 195,
    196, 197, 198, 200, 201, 202, 203, 204, 206, 207, 208, 209, 210, 211, 213, 214, 215, 216,
    217, 219, 220, 221, 222, 223, 225, 226, 227, 228, 229, 231, 232, 233, 234, 235, 237, 238,
)
_PE_HEX: tuple[int, ...] = (
    1, 2, 3, 4, 5, 6, 8, 9, 10, 11, 12, 14, 15, 16, 17, 18, 19, 21, 22, 23, 24, 25, 27, 28, 29,
    30, 31, 32, 34, 35, 36, 37, 38, 39, 41, 42, 43, 44, 45, 47, 48, 49, 50, 51, 52, 54, 55, 56,
    57, 58, 59, 61, 62, 63, 64, 65, 67, 68, 69, 70, 71, 72, 74, 75, 76, 77, 78, 79, 81, 82, 83,
    84, 85, 87, 88, 89, 90, 91, 92, 94, 95, 96, 97, 98, 99, 101, 102, 103, 104, 105, 107, 108,
    109, 110, 111, 112, 114, 115, 116, 117, 118, 119, 121, 122, 123, 124, 125, 127, 128, 129,
    130, 131, 132, 134, 135, 136, 137, 138, 139, 141, 142, 143, 144, 145, 147, 148, 149, 150,
    151, 152, 154, 155, 156, 157, 158, 159, 161, 162, 163, 164, 165, 167, 168, 169, 170, 171,
    172, 174, 175, 176, 177, 178, 179, 181, 182, 183, 184, 185, 187, 188, 189, 190, 191, 192,
    194, 195, 196, 197, 198, 199, 201, 202, 203, 204, 205, 207, 208, 209, 210, 211, 212, 214,
    215, 216, 217, 218, 219, 221, 222, 223, 224, 225, 227, 228, 229, 230, 231, 232, 234, 235,
)


def _lut_entries(hex_tuple: tuple[int, ...]) -> tuple[dict[int, tuple[int, int]], dict[int, int]]:
    hex_to_pair: dict[int, tuple[int, int]] = {}
    dpi_to_hex: dict[int, int] = {}
    for idx, hx in enumerate(hex_tuple):
        targ = (idx + 1) * 50
        dbl = targ * 2 if 5050 <= targ <= 9000 else 0
        hex_to_pair[hx] = (targ, dbl)
        dpi_to_hex[targ] = hx
        if dbl:
            dpi_to_hex[dbl] = hx
    return hex_to_pair, dpi_to_hex


_FE_BY_HEX, _FE_BY_DPI = _lut_entries(_FE_HEX)
_PE_BY_HEX, _PE_BY_DPI = _lut_entries(_PE_HEX)


def clamp_compx_dpi(dpi: int, sensor: str = "PAW3950Ultra", max_dpi: int = 42000) -> int:
    """Snap DPI cleanly to valid COMPX sensor steps."""
    cap = max(800, int(max_dpi or 26000))
    val = max(50, min(cap, int(dpi)))
    if sensor == "PAW3950Ultra":
        step = 10 if val <= 10000 else (50 if val <= 30000 else 100)
        return max(50, min(cap, int(round(val / step) * step)))
    if sensor in ("PAW3950", "PAW3950DM", "PAW3395Ultra", "PAW3395"):
        step = 50 if val <= 30000 else 100
        return max(50, min(cap, int(round(val / step) * step)))
    if sensor in ("PAW3395SE", "PAW3315", "PAW3311"):
        val = max(50, min(18000, int(round(val / 50) * 50)))
        if val > 10000 and (val % 100) != 0:
            val = min(18000, val + 50)
        return val
    step = 50
    return max(50, min(cap, int(round(val / step) * step)))


def encode_compx_dpi(x_dpi: int, y_dpi: int | None = None, sensor: str = "PAW3950Ultra") -> tuple[int, int, int]:
    """Encode logical X/Y DPI into COMPX `(xDpi, yDpi, dpiEx)` bytes."""
    x = clamp_compx_dpi(x_dpi, sensor=sensor, max_dpi=50000)
    y = clamp_compx_dpi(y_dpi if y_dpi is not None else x, sensor=sensor, max_dpi=50000)

    if sensor == "PAW3950Ultra":
        def _enc_3950u(v: int) -> tuple[int, int]:
            high_flag = v > 10000
            if not high_flag:
                raw = v // 10 - 1
                bits = 0
            elif v <= 30000:
                raw = (v - 10050) // 50
                bits = 2
            else:
                raw = (v // 2 - 10050) // 50
                bits = 3
            return raw, bits

        rx, bx = _enc_3950u(x)
        ry, by = _enc_3950u(y)
        dpi_ex = ((ry >> 8) & 3) << 6 | ((rx >> 8) & 3) << 2 | bx | (by << 4)
        return rx & 0xFF, ry & 0xFF, dpi_ex & 0xFF

    if sensor == "CORE26K":
        rx = x // 50 - 1
        ry = y // 50 - 1
        dpi_ex = ((ry >> 8) & 3) << 6 | ((rx >> 8) & 3) << 2
        return rx & 0xFF, ry & 0xFF, dpi_ex & 0xFF

    if sensor in ("PAW3950", "PAW3950DM", "PAW3395Ultra", "PAW3395"):
        flags = (1 if x > 30000 else 0) | (16 if y > 30000 else 0)
        rx = x // (50 if x <= 30000 else 100) - 1
        ry = y // (50 if y <= 30000 else 100) - 1
        dpi_ex = ((ry >> 8) & 3) << 6 | ((rx >> 8) & 3) << 2 | flags
        return rx & 0xFF, ry & 0xFF, dpi_ex & 0xFF

    if sensor == "PAW3320":
        return max(1, min(255, round(x / 39))), max(1, min(255, round(y / 38))), 0

    lut = _FE_BY_DPI if sensor == "PAW3315" else _PE_BY_DPI
    hx = lut.get(x, lut[1600])
    hy = lut.get(y, lut[1600])
    dpi_ex = (0x20 if y > 10000 else 0) | (0x02 if x > 10000 else 0)
    return hx & 0xFF, hy & 0xFF, dpi_ex & 0xFF


def decode_compx_dpi(x_byte: int, y_byte: int, dpi_ex: int, sensor: str = "PAW3950Ultra") -> tuple[int, int]:
    """Decode COMPX `(xDpi, yDpi, dpiEx)` bytes into logical `(x_dpi, y_dpi)`."""
    if sensor == "PAW3950Ultra":
        sx = x_byte | (((dpi_ex & 12) >> 2) << 8)
        sy = y_byte | (((dpi_ex & 192) >> 6) << 8)
        vx = (50 * sx + 10050) if (dpi_ex & 2) else (10 * (sx + 1))
        vy = (50 * sy + 10050) if (dpi_ex & 32) else (10 * (sy + 1))
        if dpi_ex & 1:
            vx *= 2
        if dpi_ex & 16:
            vy *= 2
        return vx, vy

    if sensor == "CORE26K":
        sx = x_byte | (((dpi_ex & 12) >> 2) << 8)
        sy = y_byte | (((dpi_ex & 192) >> 6) << 8)
        vx = (1 + sx) * (100 if (dpi_ex & 2) else 50) * (2 if (dpi_ex & 1) else 1)
        vy = (1 + sy) * (100 if (dpi_ex & 32) else 50) * (2 if (dpi_ex & 16) else 1)
        return vx, vy

    if sensor in ("PAW3950", "PAW3950DM", "PAW3395Ultra", "PAW3395"):
        vx = 50 * (1 + (x_byte | (((dpi_ex & 12) >> 2) << 8)))
        vy = 50 * (1 + (y_byte | (((dpi_ex & 192) >> 6) << 8)))
        if dpi_ex & 1:
            vx *= 2
        if dpi_ex & 16:
            vy *= 2
        return vx, vy

    if sensor == "PAW3320":
        return 200 * round(39 * x_byte / 200), 200 * round(38 * y_byte / 200)

    lut = _FE_BY_HEX if sensor == "PAW3315" else _PE_BY_HEX
    px = lut.get(x_byte)
    py = lut.get(y_byte)
    vx = (px[1] if (dpi_ex & 0x02 and px[1]) else px[0]) if px else 1600
    vy = (py[1] if (dpi_ex & 0x20 and py[1]) else py[0]) if py else 1600
    return vx, vy


def compx_checksum(payload_15: bytes | bytearray) -> int:
    """Compute COMPX frame byte 15 checksum: `(0x55 - ((8 + sum(payload[:15])) & 0xFF)) & 0xFF`."""
    return (0x55 - ((COMPX_REPORT_ID + sum(int(b) & 0xFF for b in payload_15[:15])) & 0xFF)) & 0xFF


def build_compx_packet(cmd_id: int, eeprom_addr: int = 0, valid_len: int = 0, data: bytes = b"") -> bytes:
    """Build a 17-byte COMPX HID Output Report (`0x08` + 16-byte frame)."""
    if len(data) > 10:
        raise ValueError(f"Payload COMPX excede 10 bytes ({len(data)}).")
    frame = bytearray(COMPX_FRAME_SIZE)
    frame[0] = int(cmd_id) & 0xFF
    frame[1] = 0
    frame[2] = (int(eeprom_addr) >> 8) & 0xFF
    frame[3] = int(eeprom_addr) & 0xFF
    frame[4] = int(valid_len) & 0xFF
    frame[5 : 5 + len(data)] = data
    frame[15] = compx_checksum(frame[:15])
    pkt = bytes([COMPX_REPORT_ID]) + bytes(frame)
    validate_safe_compx_packet(pkt)
    return pkt


def validate_safe_compx_packet(pkt: bytes) -> None:
    """Fail-closed validation of every outgoing ATK COMPX packet before OS write."""
    if len(pkt) != COMPX_WIRE_SIZE or pkt[0] != COMPX_REPORT_ID:
        raise ValueError(f"Paquete COMPX inválido: longitud {len(pkt)} / Report ID 0x{pkt[0]:02X}.")
    frame = pkt[1:]
    cmd = frame[0]
    if cmd in FORBIDDEN_COMPX_OPCODES:
        raise ValueError(f"BLOQUEO COMPX: opcode peligroso prohibido (cmd={cmd}).")
    if cmd not in SAFE_COMPX_OPCODES:
        raise ValueError(f"BLOQUEO COMPX: opcode fuera de lista segura (cmd={cmd}).")
    exp_sum = compx_checksum(frame[:15])
    if frame[15] != exp_sum:
        raise ValueError(f"BLOQUEO COMPX: checksum inválido (0x{frame[15]:02X} != 0x{exp_sum:02X}).")
    if cmd == CMD_SET_EEPROM:
        addr = (frame[2] << 8) | frame[3]
        vlen = frame[4]
        max_len = SAFE_COMPX_WRITE_ADDRS.get(addr)
        if max_len is None:
            raise ValueError(f"BLOQUEO COMPX: dirección EEPROM no autorizada (0x{addr:04X}).")
        if vlen <= 0 or vlen > max_len:
            raise ValueError(f"BLOQUEO COMPX: validLen {vlen} fuera de rango para EEPROM {addr}.")


class ATKCompxClient:
    """Strictly isolated Linux hidraw driver for ATK COMPX mice (0xFF04:2)."""

    def __init__(
        self,
        model_id: str,
        hidraw_path: str | None = None,
        sysfs_root: Path | None = None,
    ) -> None:
        self.model_id = str(model_id)
        self.hidraw_path = hidraw_path
        self.sysfs_root = sysfs_root

    def _open_fd(self):
        return open_verified_atk_fd(
            self.model_id,
            self.hidraw_path,
            expected_driver_id=COMPX_DRIVER_ID,
            allowed_vids=COMPX_VENDOR_IDS,
            sysfs_root=self.sysfs_root,
        )

    @staticmethod
    def _parse_rx(expected_cmd: int, expected_addr: int | None = None):
        def _matcher(raw: bytes) -> bytes | None:
            if len(raw) >= COMPX_WIRE_SIZE and raw[0] == COMPX_REPORT_ID:
                frame = raw[1 : 1 + COMPX_FRAME_SIZE]
            elif len(raw) == COMPX_FRAME_SIZE:
                frame = raw
            else:
                return None
            if frame[0] != expected_cmd:
                return None
            if expected_addr is not None and ((frame[2] << 8) | frame[3]) != expected_addr:
                return None
            return frame

        return _matcher

    def _send_cmd(self, fd: int, cmd_id: int, eeprom_addr: int = 0, valid_len: int = 0, data: bytes = b"") -> bytes:
        pkt = build_compx_packet(cmd_id, eeprom_addr=eeprom_addr, valid_len=valid_len, data=data)
        rx = hidraw_exchange(
            fd,
            pkt,
            self._parse_rx(cmd_id, eeprom_addr if cmd_id in (CMD_GET_EEPROM, CMD_SET_EEPROM) else None),
            read_size=64,
            timeout_s=0.75,
            retries=2,
        )
        if rx[1] not in (0, 255):
            raise RuntimeError(f"El ratón COMPX reportó error en comando {cmd_id} (status={rx[1]}).")
        return rx

    def _check_online_and_cid_mid(self, fd: int) -> tuple[bool, str, str]:
        from ..registry import get_mouse_model_spec

        spec = get_mouse_model_spec(self.model_id)
        rx_on = self._send_cmd(fd, CMD_GET_MOUSE_ONLINE)
        online = rx_on[5] == 1
        if not online:
            return False, "", spec.sensors[0] if spec.sensors else "PAW3950Ultra"

        rx_id = self._send_cmd(fd, CMD_GET_CID_MID)
        cid, mid = int(rx_id[5]), int(rx_id[6])
        cid_mid = f"{cid},{mid}"
        if (cid or mid) and spec.cid_mids and cid_mid not in spec.cid_mids:
            raise ValueError(
                f"BLOQUEO DE SEGURIDAD: el hardware reportó CID,MID={cid_mid}, "
                f"que no corresponde a {spec.display_name} ({'/'.join(spec.cid_mids)})."
            )
        sensor = spec.sensors[0] if spec.sensors else "PAW3950Ultra"
        return True, cid_mid, sensor

    def _read_eeprom_snapshot(self, fd: int, sensor: str, max_dpi: int, allowed_rates: tuple[int, ...]) -> tuple[ATKMouseConfig, dict]:
        cfg = ATKMouseConfig(selected_mouse_model=self.model_id)
        raw_meta: dict[str, bytes] = {}

        # 0x0000: reportRate, maxDpi, currentDpi, bhop, buttonOperationMode (10B)
        r0 = self._send_cmd(fd, CMD_GET_EEPROM, 0, 10)
        raw_meta["addr0"] = bytes(r0[5:15])
        cfg.polling_rate_hz = COMPX_CODE_TO_RATE.get(r0[5], 1000)
        max_stages = max(1, min(8, int(r0[7]) or 6))
        cfg.active_dpi_stage = max(1, min(8, int(r0[9]) + 1))
        cfg.dpi_enabled = [i < max_stages for i in range(8)]

        # DPI stages
        stages: list[int] = []
        if sensor == "PAW3955MASTER":
            for addr in (6912, 6918, 6924, 6930, 6936, 6942, 6948, 6954):
                rd = self._send_cmd(fd, CMD_GET_EEPROM, addr, 6)
                x = ((rd[5] | (rd[6] << 8)) + 1) * (2 if (rd[9] & 1) else 1)
                stages.append(x)
        else:
            for addr in (12, 20, 28, 36):
                rd = self._send_cmd(fd, CMD_GET_EEPROM, addr, 8)
                for off in (5, 9):
                    vx, _vy = decode_compx_dpi(rd[off], rd[off + 1], rd[off + 2], sensor=sensor)
                    stages.append(vx)
        cfg.dpi_stages = stages[:8]

        # DPI colors
        colors: list[tuple[int, int, int]] = []
        for addr in (44, 52, 60, 68):
            rc = self._send_cmd(fd, CMD_GET_EEPROM, addr, 8)
            for off in (5, 9):
                colors.append((int(rc[off]), int(rc[off + 1]), int(rc[off + 2])))
        cfg.dpi_colors = colors[:8]

        # Function settings (addr 169, len 10)
        r169 = self._send_cmd(fd, CMD_GET_EEPROM, 169, 10)
        raw_meta["addr169"] = bytes(r169[5:15])
        cfg.debounce_ms = max(0, min(50, int(r169[5])))
        cfg.motion_sync = bool(r169[7])
        led_s = max(60, int(r169[9]) * 10) if r169[9] else 300
        cfg.sleep_minutes = max(1, min(60, round(led_s / 60)))
        cfg.angle_snap = bool(r169[11])
        cfg.ripple_control = bool(r169[13])

        # Light settings (addr 76, len 8)
        r76 = self._send_cmd(fd, CMD_GET_EEPROM, 76, 8)
        raw_meta["addr76"] = bytes(r76[5:13])
        cfg.light_mode = int(r76[5]) if r76[11] else 0
        cfg.light_brightness = max(1, min(8, int(r76[7]) or 5))

        # Sensor sleep/perf (addr 181, len 6)
        r181 = self._send_cmd(fd, CMD_GET_EEPROM, 181, 6)
        raw_meta["addr181"] = bytes(r181[5:11])

        # Buttons (addr 96, 104, 112 -> 6 buttons)
        actions: list[str] = []
        for idx, addr in enumerate((96, 104, 112)):
            rb = self._send_cmd(fd, CMD_GET_EEPROM, addr, 8)
            for off in (5, 9):
                t = (int(rb[off]), int(rb[off + 1]), int(rb[off + 2]))
                actions.append(COMPX_TRIPLET_TO_ACTION.get(t, DEFAULT_ATK_BUTTON_ACTIONS[len(actions)]))
        cfg.button_actions = actions[:6]
        return cfg.normalized(max_dpi=max_dpi, allowed_rates=allowed_rates), raw_meta

    def read_from_mouse(self) -> tuple[ATKMouseConfig | None, bool, ATKInputEvent | None]:
        """Read complete COMPX configuration and battery status from mouse EEPROM."""
        from ..registry import get_mouse_model_spec

        spec = get_mouse_model_spec(self.model_id)
        with _ATK_HIDRAW_IO_LOCK:
            fd, _ = self._open_fd()
            acquire_flock(fd)
            try:
                online, _cid_mid, sensor = self._check_online_and_cid_mid(fd)
                if not online:
                    return None, False, None
                cfg, _ = self._read_eeprom_snapshot(fd, sensor, spec.max_dpi, spec.polling_rates)
                rx_bat = self._send_cmd(fd, CMD_GET_BATTERY)
                ev = ATKInputEvent(kind="battery", value=max(0, min(100, int(rx_bat[5]))), status=int(rx_bat[6]), raw=bytes(rx_bat))
                return cfg, True, ev
            finally:
                release_flock(fd)
                os.close(fd)

    def query_battery_sync(self) -> ATKInputEvent | None:
        """Query live COMPX battery level (returns None if mouse is asleep on dongle)."""
        with _ATK_HIDRAW_IO_LOCK:
            fd, _ = self._open_fd()
            acquire_flock(fd)
            try:
                rx_on = self._send_cmd(fd, CMD_GET_MOUSE_ONLINE)
                if rx_on[5] != 1:
                    return None
                rx_bat = self._send_cmd(fd, CMD_GET_BATTERY)
                return ATKInputEvent(kind="battery", value=max(0, min(100, int(rx_bat[5]))), status=int(rx_bat[6]), raw=bytes(rx_bat))
            finally:
                release_flock(fd)
                os.close(fd)

    def apply_to_mouse(
        self,
        cfg: ATKMouseConfig,
        baseline: ATKMouseConfig | None = None,
        *,
        verify: bool = True,
    ) -> tuple[ATKMouseConfig, ATKInputEvent | None]:
        """Safely write modified COMPX settings to mouse EEPROM after CID/MID identity lock."""
        from ..registry import get_mouse_model_spec

        spec = get_mouse_model_spec(self.model_id)
        norm = cfg.normalized(max_dpi=spec.max_dpi, allowed_rates=spec.polling_rates)
        if not has_left_click_action(norm.button_actions):
            raise ValueError("BLOQUEO COMPX: al menos un botón debe permanecer como 'Clic izquierdo'.")

        with _ATK_HIDRAW_IO_LOCK:
            fd, _ = self._open_fd()
            acquire_flock(fd)
            try:
                online, _cid_mid, sensor = self._check_online_and_cid_mid(fd)
                if not online:
                    raise RuntimeError("El ratón ATK está en reposo o desconectado del receptor.")

                # Always inspect current EEPROM header bytes so unrelated flags (bhop/motionSync) stay intact.
                cur_cfg, raw_meta = self._read_eeprom_snapshot(fd, sensor, spec.max_dpi, spec.polling_rates)
                ref = baseline.normalized(max_dpi=spec.max_dpi, allowed_rates=spec.polling_rates) if baseline else cur_cfg

                packets: list[bytes] = []

                # 1. Polling rate + active stage + enabled stage count (addr 0, len 10)
                max_stages = max(1, sum(1 for v in norm.dpi_enabled[:8] if v))
                cur_idx = max(0, min(7, norm.active_dpi_stage - 1))
                rate_code = COMPX_RATE_TO_CODE.get(norm.polling_rate_hz, 1)
                a0 = bytearray(raw_meta["addr0"])
                if (
                    norm.polling_rate_hz != ref.polling_rate_hz
                    or norm.active_dpi_stage != ref.active_dpi_stage
                    or norm.dpi_enabled != ref.dpi_enabled
                    or baseline is None
                ):
                    a0[0], a0[1] = rate_code, (0x55 - rate_code) & 0xFF
                    a0[2], a0[3] = max_stages, (0x55 - max_stages) & 0xFF
                    a0[4], a0[5] = cur_idx, (0x55 - cur_idx) & 0xFF
                    packets.append(build_compx_packet(CMD_SET_EEPROM, 0, 10, bytes(a0)))

                # 2. DPI values
                if norm.dpi_stages != ref.dpi_stages or baseline is None:
                    if sensor == "PAW3955MASTER":
                        addrs_3955 = (6912, 6918, 6924, 6930, 6936, 6942, 6948, 6954)
                        for idx, addr in enumerate(addrs_3955):
                            v = norm.dpi_stages[idx]
                            mult = v >= 40000
                            base_v = min((v // 2 if mult else v) - 1, 65535)
                            flag = (1 if mult else 0) | (16 if mult else 0)
                            u, d = base_v & 0xFF, (base_v >> 8) & 0xFF
                            crc = (0x55 - ((u + d + u + d + flag) & 0xFF)) & 0xFF
                            packets.append(build_compx_packet(CMD_SET_EEPROM, addr, 6, bytes([u, d, u, d, flag, crc])))
                    else:
                        for pair_i, addr in enumerate((12, 20, 28, 36)):
                            i0, i1 = pair_i * 2, pair_i * 2 + 1
                            x0, y0, ex0 = encode_compx_dpi(norm.dpi_stages[i0], norm.dpi_stages[i0], sensor=sensor)
                            x1, y1, ex1 = encode_compx_dpi(norm.dpi_stages[i1], norm.dpi_stages[i1], sensor=sensor)
                            c0 = (0x55 - (x0 + y0 + ex0)) & 0xFF
                            c1 = (0x55 - (x1 + y1 + ex1)) & 0xFF
                            packets.append(build_compx_packet(CMD_SET_EEPROM, addr, 8, bytes([x0, y0, ex0, c0, x1, y1, ex1, c1])))

                # 3. DPI Colors
                if norm.dpi_colors != ref.dpi_colors or baseline is None:
                    for pair_i, addr in enumerate((44, 52, 60, 68)):
                        r0, g0, b0 = norm.dpi_colors[pair_i * 2]
                        r1, g1, b1 = norm.dpi_colors[pair_i * 2 + 1]
                        c0 = (0x55 - (r0 + g0 + b0)) & 0xFF
                        c1 = (0x55 - (r1 + g1 + b1)) & 0xFF
                        packets.append(build_compx_packet(CMD_SET_EEPROM, addr, 8, bytes([r0, g0, b0, c0, r1, g1, b1, c1])))

                # 4. Debounce / AngleSnap / Ripple / LED Sleep (addr 169, len 10)
                if (
                    norm.debounce_ms != ref.debounce_ms
                    or norm.angle_snap != ref.angle_snap
                    or norm.ripple_control != ref.ripple_control
                    or norm.sleep_minutes != ref.sleep_minutes
                    or norm.motion_sync != ref.motion_sync
                    or baseline is None
                ):
                    a169 = bytearray(raw_meta["addr169"])
                    deb = max(0, min(50, norm.debounce_ms))
                    ms_v = 1 if norm.motion_sync else 0
                    sleep_raw = max(1, min(255, round(norm.sleep_minutes * 60 / 10)))
                    lin = 1 if norm.angle_snap else 0
                    rip = 1 if norm.ripple_control else 0
                    a169[0], a169[1] = deb, (0x55 - deb) & 0xFF
                    a169[2], a169[3] = ms_v, (0x55 - ms_v) & 0xFF
                    a169[4], a169[5] = sleep_raw, (0x55 - sleep_raw) & 0xFF
                    a169[6], a169[7] = lin, (0x55 - lin) & 0xFF
                    a169[8], a169[9] = rip, (0x55 - rip) & 0xFF
                    packets.append(build_compx_packet(CMD_SET_EEPROM, 169, 10, bytes(a169)))

                # 5. Buttons (addr 96, 104, 112 -> pair each)
                if norm.button_actions != ref.button_actions or baseline is None:
                    for pair_i, addr in enumerate((96, 104, 112)):
                        a0_str = norm.button_actions[pair_i * 2]
                        a1_str = norm.button_actions[pair_i * 2 + 1]
                        t0 = COMPX_ACTION_TO_TRIPLET.get(a0_str, COMPX_ACTION_TO_TRIPLET[DEFAULT_ATK_BUTTON_ACTIONS[pair_i * 2]])
                        t1 = COMPX_ACTION_TO_TRIPLET.get(a1_str, COMPX_ACTION_TO_TRIPLET[DEFAULT_ATK_BUTTON_ACTIONS[pair_i * 2 + 1]])
                        k0_crc = (0x55 - sum(t0)) & 0xFF
                        k1_crc = (0x55 - sum(t1)) & 0xFF
                        packets.append(build_compx_packet(CMD_SET_EEPROM, addr, 8, bytes([*t0, k0_crc, *t1, k1_crc])))

                for pkt in packets:
                    validate_safe_compx_packet(pkt)
                    cmd = pkt[1]
                    addr = (pkt[3] << 8) | pkt[4]
                    rx = hidraw_exchange(fd, pkt, self._parse_rx(cmd, addr), read_size=64, timeout_s=0.75, retries=2)
                    if rx[1] not in (0, 255):
                        raise RuntimeError(f"El ratón COMPX rechazó escritura EEPROM 0x{addr:04X} (status={rx[1]}).")
                    time.sleep(0.02)

                if verify and packets:
                    time.sleep(0.025)
                    got, _ = self._read_eeprom_snapshot(fd, sensor, spec.max_dpi, spec.polling_rates)
                    if got.polling_rate_hz != norm.polling_rate_hz:
                        raise RuntimeError(
                            f"Verificación COMPX falló en polling rate: {got.polling_rate_hz} != {norm.polling_rate_hz}."
                        )

                rx_bat = self._send_cmd(fd, CMD_GET_BATTERY)
                ev = ATKInputEvent(kind="battery", value=max(0, min(100, int(rx_bat[5]))), status=int(rx_bat[6]), raw=bytes(rx_bat))
                return norm, ev
            finally:
                release_flock(fd)
                os.close(fd)
