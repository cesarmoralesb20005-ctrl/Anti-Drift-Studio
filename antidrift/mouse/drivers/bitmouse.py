"""Isolated native Linux hidraw driver for ATK BITMOUSE mice (48 NearLink/8K models).

Protocol specification reverse-engineered directly from ATK HUB 3.2.38
(``filter-CgcTL5ku.js`` / ``keyboard.assets-Cvh0u-TG.js``).
Enforces strict isolation:
  - ``expected_driver_id == "atk_bitmouse"`` ONLY
  - Allowed VID: ``0x373B`` (ATK) ONLY — NEVER ``0x1D57`` or ``0x3554``
  - Required HID descriptor: ``usagePage == 0xFF05``, ``usage == 0x01``
  - Blocks non-mouse ``0xFF05`` displays/speakers (``_re``) and Bootloader/DFU PIDs
  - Default-deny command allowlist: hard-blocks Reset (19), SetAddressData (24),
    Pairing (130/131), OTA/FW, and MouseCidMid write (74 op=1).
  - Verifies hardware ``MouseCidMid`` against model ``cid_mids`` before writes.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

from .common import (
    _ATK_HIDRAW_IO_LOCK,
    BITMOUSE_VENDOR_IDS,
    ATKInputEvent,
    ATKMouseConfig,
    acquire_flock,
    has_left_click_action,
    hidraw_exchange,
    open_verified_atk_fd,
    release_flock,
)

BITMOUSE_DRIVER_ID = "atk_bitmouse"
BITMOUSE_REPORT_ID = 0x08
BITMOUSE_FRAME_SIZE = 63
BITMOUSE_WIRE_SIZE = 64
BITMOUSE_CMD_CODE = 0x72
BITMOUSE_NOTIFY_CODE = 0x73
BITMOUSE_USAGE_PAGE = 0xFF05
BITMOUSE_USAGE = 0x01

# Command IDs (re enum in filter-CgcTL5ku.js)
CMD_SET_REPORT_RATE = 1
CMD_SET_DPI = 2
CMD_SET_BUTTON_KEY = 5
CMD_GET_BATTERY_LEVEL = 7
CMD_GET_CURRENT_MOUSE_CONFIG = 9
CMD_SET_LINEAR_CORRECTION = 11
CMD_SET_RIPPLE_CONTROL = 12
CMD_SET_MOTION_SYNC = 13
CMD_GET_BATTERY_CHARGING = 15
CMD_RESET = 19  # FORBIDDEN
CMD_SET_LED_LIGHT_EFFECT = 20
CMD_SET_SENSOR_SLEEP_TIME = 21
CMD_SET_STABILIZATION_TIME = 22
CMD_GET_ADDRESS_DATA = 23
CMD_SET_ADDRESS_DATA = 24  # FORBIDDEN
CMD_GET_DEVICE_TYPE = 26
CMD_GET_MOUSE_ONLINE_STATUS = 35
CMD_MOUSE_CID_MID = 74
CMD_GET_DONGLE_CONNECT_STATUS = 129
CMD_SET_DONGLE_PAIR_MODE = 130  # FORBIDDEN
CMD_CLEAR_DONGLE_PAIR_INFO = 131  # FORBIDDEN

FORBIDDEN_BITMOUSE_OPCODES: frozenset[int] = frozenset(
    {
        CMD_RESET,
        CMD_SET_ADDRESS_DATA,
        CMD_SET_DONGLE_PAIR_MODE,
        CMD_CLEAR_DONGLE_PAIR_INFO,
        128,
        133,
        144,
        145,
        185,  # Hall calibration / switch
    }
)
SAFE_BITMOUSE_OPCODES: frozenset[int] = frozenset(
    {
        CMD_SET_REPORT_RATE,
        CMD_SET_DPI,
        CMD_SET_BUTTON_KEY,
        CMD_GET_BATTERY_LEVEL,
        CMD_GET_CURRENT_MOUSE_CONFIG,
        CMD_SET_LINEAR_CORRECTION,
        CMD_SET_RIPPLE_CONTROL,
        CMD_SET_MOTION_SYNC,
        CMD_GET_BATTERY_CHARGING,
        CMD_SET_LED_LIGHT_EFFECT,
        CMD_SET_SENSOR_SLEEP_TIME,
        CMD_SET_STABILIZATION_TIME,
        CMD_GET_ADDRESS_DATA,
        CMD_GET_DEVICE_TYPE,
        CMD_GET_MOUSE_ONLINE_STATUS,
        CMD_MOUSE_CID_MID,
        CMD_GET_DONGLE_CONNECT_STATUS,
    }
)

# BITMOUSE reportRateMap (ae enum in filter-CgcTL5ku.js) — differs completely from COMPX!
BITMOUSE_RATE_TO_CODE: dict[int, int] = {
    1000: 0,
    500: 1,
    250: 2,
    125: 3,
    8000: 4,
    4000: 5,
    2000: 6,
}
BITMOUSE_CODE_TO_RATE: dict[int, int] = {v: k for k, v in BITMOUSE_RATE_TO_CODE.items()}

# BITMOUSE button key 5-byte structs: [keyClass, modifierKeys, buttonKeyMouse, kc0, kc1]
BITMOUSE_ACTION_TO_5B: dict[str, tuple[int, int, int, int, int]] = {
    "left_click": (1, 0, 0, 0, 0),
    "right_click": (1, 0, 1, 0, 0),
    "middle_click": (1, 0, 2, 0, 0),
    "back": (1, 0, 3, 0, 0),
    "forward": (1, 0, 4, 0, 0),
    "dpi_loop": (10, 0, 0, 0, 0),
    "dpi_up": (11, 0, 0, 0, 0),
    "dpi_down": (12, 0, 0, 0, 0),
    "disabled": (0, 0, 0, 0, 0),
}
BITMOUSE_5B_TO_ACTION: dict[tuple[int, int, int, int, int], str] = {v: k for k, v in BITMOUSE_ACTION_TO_5B.items()}


def bitmouse_checksum(frame_63: bytes | bytearray) -> int:
    """Compute BITMOUSE frame[0] checksum: sum(frame[1:63]) & 0xFF."""
    return sum(int(b) & 0xFF for b in frame_63[1:BITMOUSE_FRAME_SIZE]) & 0xFF


def build_bitmouse_packet(
    cmd_id: int,
    *,
    param_len: int,
    cmd_len: int,
    data: bytes = b"",
    cmd_sn: int = 1,
) -> bytes:
    """Build a 64-byte BITMOUSE HID Output Report (`0x08` + 63-byte frame)."""
    if len(data) > BITMOUSE_FRAME_SIZE - 7:
        raise ValueError(f"Payload BITMOUSE demasiado largo: {len(data)}")
    frame = bytearray(BITMOUSE_FRAME_SIZE)
    frame[1] = BITMOUSE_CMD_CODE
    frame[2] = int(param_len) & 0xFF
    frame[3] = int(cmd_sn) & 0xFF
    frame[4] = 0
    frame[5] = int(cmd_id) & 0xFF
    frame[6] = int(cmd_len) & 0xFF
    frame[7 : 7 + len(data)] = data
    frame[0] = bitmouse_checksum(frame)
    pkt = bytes([BITMOUSE_REPORT_ID]) + bytes(frame)
    validate_safe_bitmouse_packet(pkt)
    return pkt


def validate_safe_bitmouse_packet(pkt: bytes) -> None:
    """Fail-closed validation of every outgoing ATK BITMOUSE packet before OS write."""
    if len(pkt) != BITMOUSE_WIRE_SIZE or pkt[0] != BITMOUSE_REPORT_ID:
        raise ValueError(f"Paquete BITMOUSE inválido: longitud {len(pkt)} / Report ID 0x{pkt[0]:02X}.")
    frame = pkt[1:]
    if frame[1] != BITMOUSE_CMD_CODE:
        raise ValueError(f"BLOQUEO BITMOUSE: cmdCode inválido 0x{frame[1]:02X}.")
    cmd = frame[5]
    if cmd in FORBIDDEN_BITMOUSE_OPCODES:
        raise ValueError(f"BLOQUEO BITMOUSE: opcode peligroso prohibido (cmd={cmd}).")
    if cmd not in SAFE_BITMOUSE_OPCODES:
        raise ValueError(f"BLOQUEO BITMOUSE: opcode fuera de lista segura (cmd={cmd}).")
    if cmd == CMD_MOUSE_CID_MID and frame[7] != 0:
        raise ValueError("BLOQUEO BITMOUSE: prohibido sobrescribir MouseCidMid.")
    exp = bitmouse_checksum(frame)
    if frame[0] != exp:
        raise ValueError(f"BLOQUEO BITMOUSE: checksum inválido (0x{frame[0]:02X} != 0x{exp:02X}).")


def _normalize_bitmouse_rx(raw: bytes, expected_cmd: int) -> bytes | None:
    """Mirror ATK HUB ``Zt.handleInputReport`` framing so ``view[7..]`` aligns at ``baseOffset=7``."""
    if len(raw) >= BITMOUSE_WIRE_SIZE and raw[0] == BITMOUSE_REPORT_ID:
        body = raw[1 : 1 + BITMOUSE_FRAME_SIZE]
    elif len(raw) >= BITMOUSE_FRAME_SIZE:
        body = raw[:BITMOUSE_FRAME_SIZE]
    else:
        return None
    if len(body) < 5:
        return None
    if body[1] == BITMOUSE_NOTIFY_CODE or body[1] == 2:
        return None
    if body[4] != expected_cmd:
        return None
    # Shift by +1 matching ATK HUB: s[0]=0, s[1:64]=body[:63] -> returnStatus at [2], cmdId at [5], data at [7..]
    return b"\x00" + body


class ATKBitMouseClient:
    """Strictly isolated Linux hidraw driver for ATK BITMOUSE hardware (0xFF05:1)."""

    def __init__(
        self,
        model_id: str,
        hidraw_path: str | None = None,
        sysfs_root: Path | None = None,
    ) -> None:
        self.model_id = str(model_id)
        self.hidraw_path = hidraw_path
        self.sysfs_root = sysfs_root
        self._sn = 0

    def _next_sn(self) -> int:
        self._sn = (self._sn % 255) + 1
        return self._sn

    def _open_fd(self):
        return open_verified_atk_fd(
            self.model_id,
            self.hidraw_path,
            expected_driver_id=BITMOUSE_DRIVER_ID,
            allowed_vids=BITMOUSE_VENDOR_IDS,
            sysfs_root=self.sysfs_root,
        )

    def _send_cmd(self, fd: int, cmd_id: int, *, param_len: int, cmd_len: int, data: bytes = b"") -> bytes:
        pkt = build_bitmouse_packet(cmd_id, param_len=param_len, cmd_len=cmd_len, data=data, cmd_sn=self._next_sn())
        view = hidraw_exchange(
            fd,
            pkt,
            lambda raw: _normalize_bitmouse_rx(raw, cmd_id),
            read_size=64,
            timeout_s=0.85,
            retries=2,
        )
        if view[2] == 0xFF:
            raise RuntimeError(f"El ratón BITMOUSE rechazó el comando {cmd_id} (status=0xFF).")
        return view

    def _check_online_and_cid_mid(self, fd: int, product_id: int) -> tuple[bool, str]:
        from ..registry import _DONGLES_BY_VIDPID, get_mouse_model_spec

        spec = get_mouse_model_spec(self.model_id)
        is_dongle = (0x373B, product_id) in _DONGLES_BY_VIDPID
        if is_dongle:
            v_dc = self._send_cmd(fd, CMD_GET_DONGLE_CONNECT_STATUS, param_len=3, cmd_len=1)
            if not v_dc[7]:
                return False, ""
            v_on = self._send_cmd(fd, CMD_GET_MOUSE_ONLINE_STATUS, param_len=3, cmd_len=1)
            if v_on[7] == 0:
                return False, ""

        v_id = self._send_cmd(fd, CMD_MOUSE_CID_MID, param_len=8, cmd_len=6, data=b"\x00")
        cid = int(v_id[8])
        mid = int.from_bytes(v_id[9:13], "little")
        cid_mid = f"{cid},{mid}"
        if (cid or mid) and spec.cid_mids and cid_mid not in spec.cid_mids:
            raise ValueError(
                f"BLOQUEO DE SEGURIDAD: el hardware BITMOUSE reportó CID,MID={cid_mid}, "
                f"que no coincide con {spec.display_name} ({'/'.join(spec.cid_mids)})."
            )
        return True, cid_mid

    def _read_config_snapshot(self, fd: int, max_dpi: int, allowed_rates: tuple[int, ...]) -> ATKMouseConfig:
        cfg = ATKMouseConfig(selected_mouse_model=self.model_id)
        vc = self._send_cmd(fd, CMD_GET_CURRENT_MOUSE_CONFIG, param_len=20, cmd_len=18)
        cfg.polling_rate_hz = BITMOUSE_CODE_TO_RATE.get(vc[9], 1000)
        cfg.motion_sync = bool(vc[13])
        cfg.angle_snap = bool(vc[14])
        cfg.ripple_control = bool(vc[15])
        sleep_s = int.from_bytes(vc[16:18], "little") or 300
        cfg.sleep_minutes = max(1, min(60, round(sleep_s / 60)))
        cfg.debounce_ms = max(0, min(50, int(vc[18])))

        # DPI block: addresses 1..61 (7 chunks of 10B) -> 66 bytes (Ye struct)
        dpi_bytes = bytearray()
        for chunk_i in range(7):
            addr = 10 * chunk_i + 1
            vd = self._send_cmd(
                fd,
                CMD_GET_ADDRESS_DATA,
                param_len=10,
                cmd_len=13,
                data=int.to_bytes(addr, 2, "little") + bytes([10]),
            )
            dpi_bytes.extend(vd[10:20])

        cur_idx = int(dpi_bytes[0])
        max_stages = max(1, min(8, int(dpi_bytes[1]) or 6))
        cfg.active_dpi_stage = max(1, min(8, cur_idx + 1))
        cfg.dpi_enabled = [i < max_stages for i in range(8)]
        stages: list[int] = []
        colors: list[tuple[int, int, int]] = []
        for s_i in range(8):
            off = 2 + 8 * s_i
            xv = int.from_bytes(dpi_bytes[off : off + 2], "little")
            # Ye stores BGR + reserved
            b, g, r = dpi_bytes[off + 4], dpi_bytes[off + 5], dpi_bytes[off + 6]
            stages.append(max(50, min(max_dpi, xv or 800)))
            colors.append((r, g, b))
        cfg.dpi_stages = stages
        cfg.dpi_colors = colors

        # Buttons block: addresses 82, 92, 102 (3 chunks of 10B = 30B for 6 buttons)
        btn_bytes = bytearray()
        for chunk_i in range(3):
            addr = 82 + 10 * chunk_i
            vb = self._send_cmd(
                fd,
                CMD_GET_ADDRESS_DATA,
                param_len=10,
                cmd_len=13,
                data=int.to_bytes(addr, 2, "little") + bytes([10]),
            )
            btn_bytes.extend(vb[10:20])

        defaults = ["left_click", "right_click", "middle_click", "back", "forward", "dpi_loop"]
        actions: list[str] = []
        for b_i in range(6):
            off = 5 * b_i
            k5 = tuple(int(x) for x in btn_bytes[off : off + 5])
            actions.append(BITMOUSE_5B_TO_ACTION.get(k5, defaults[b_i]))
        cfg.button_actions = actions
        return cfg.normalized(max_dpi=max_dpi, allowed_rates=allowed_rates)

    def read_from_mouse(self) -> tuple[ATKMouseConfig | None, bool, ATKInputEvent | None]:
        """Read BITMOUSE configuration and battery level."""
        from ..registry import get_mouse_model_spec

        spec = get_mouse_model_spec(self.model_id)
        with _ATK_HIDRAW_IO_LOCK:
            fd, info = self._open_fd()
            acquire_flock(fd)
            try:
                online, _cid_mid = self._check_online_and_cid_mid(fd, info.product_id)
                if not online:
                    return None, False, None
                cfg = self._read_config_snapshot(fd, spec.max_dpi, spec.polling_rates)
                vb = self._send_cmd(fd, CMD_GET_BATTERY_LEVEL, param_len=2, cmd_len=1)
                vc = self._send_cmd(fd, CMD_GET_BATTERY_CHARGING, param_len=2, cmd_len=1)
                ev = ATKInputEvent(kind="battery", value=max(0, min(100, int(vb[7]))), status=int(vc[7]), raw=bytes(vb))
                return cfg, True, ev
            finally:
                release_flock(fd)
                os.close(fd)

    def query_battery_sync(self) -> ATKInputEvent | None:
        """Query live BITMOUSE battery level."""
        with _ATK_HIDRAW_IO_LOCK:
            fd, info = self._open_fd()
            acquire_flock(fd)
            try:
                online, _cid_mid = self._check_online_and_cid_mid(fd, info.product_id)
                if not online:
                    return None
                vb = self._send_cmd(fd, CMD_GET_BATTERY_LEVEL, param_len=2, cmd_len=1)
                vc = self._send_cmd(fd, CMD_GET_BATTERY_CHARGING, param_len=2, cmd_len=1)
                return ATKInputEvent(kind="battery", value=max(0, min(100, int(vb[7]))), status=int(vc[7]), raw=bytes(vb))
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
        """Safely write modified BITMOUSE settings after CID/MID identity verification."""
        from ..registry import get_mouse_model_spec

        spec = get_mouse_model_spec(self.model_id)
        norm = cfg.normalized(max_dpi=spec.max_dpi, allowed_rates=spec.polling_rates)
        if not has_left_click_action(norm.button_actions):
            raise ValueError("BLOQUEO BITMOUSE: al menos un botón debe permanecer como 'Clic izquierdo'.")

        with _ATK_HIDRAW_IO_LOCK:
            fd, info = self._open_fd()
            acquire_flock(fd)
            try:
                online, _cid_mid = self._check_online_and_cid_mid(fd, info.product_id)
                if not online:
                    raise RuntimeError("El ratón BITMOUSE está en reposo o desconectado del receptor.")

                cur = self._read_config_snapshot(fd, spec.max_dpi, spec.polling_rates)
                ref = baseline.normalized(max_dpi=spec.max_dpi, allowed_rates=spec.polling_rates) if baseline else cur

                cmds: list[tuple[int, int, int, bytes]] = []

                if norm.polling_rate_hz != ref.polling_rate_hz or baseline is None:
                    code = BITMOUSE_RATE_TO_CODE.get(norm.polling_rate_hz, 0)
                    cmds.append((CMD_SET_REPORT_RATE, 3, 1, bytes([code])))

                if (
                    norm.dpi_stages != ref.dpi_stages
                    or norm.dpi_colors != ref.dpi_colors
                    or norm.active_dpi_stage != ref.active_dpi_stage
                    or norm.dpi_enabled != ref.dpi_enabled
                    or baseline is None
                ):
                    active_idx = max(0, min(7, norm.active_dpi_stage - 1))
                    for idx in range(8):
                        r, g, b = norm.dpi_colors[idx]
                        dpi_v = int(norm.dpi_stages[idx])
                        en = 1 if (idx == active_idx and norm.dpi_enabled[idx]) else 0
                        payload = (
                            bytes([idx])
                            + dpi_v.to_bytes(2, "little")
                            + dpi_v.to_bytes(2, "little")
                            + bytes([b, g, r, 0, en])
                        )
                        cmds.append((CMD_SET_DPI, 12, 10, payload))

                if norm.debounce_ms != ref.debounce_ms or baseline is None:
                    cmds.append((CMD_SET_STABILIZATION_TIME, 3, 1, bytes([max(0, min(50, norm.debounce_ms))])))
                if norm.angle_snap != ref.angle_snap or baseline is None:
                    cmds.append((CMD_SET_LINEAR_CORRECTION, 3, 1, bytes([1 if norm.angle_snap else 0])))
                if norm.ripple_control != ref.ripple_control or baseline is None:
                    cmds.append((CMD_SET_RIPPLE_CONTROL, 3, 1, bytes([1 if norm.ripple_control else 0])))
                if norm.motion_sync != ref.motion_sync or baseline is None:
                    cmds.append((CMD_SET_MOTION_SYNC, 3, 1, bytes([1 if norm.motion_sync else 0])))
                if norm.sleep_minutes != ref.sleep_minutes or baseline is None:
                    sleep_s = max(10, min(3600, norm.sleep_minutes * 60))
                    cmds.append((CMD_SET_SENSOR_SLEEP_TIME, 5, 2, sleep_s.to_bytes(2, "little")))

                if norm.button_actions != ref.button_actions or baseline is None:
                    for b_idx, act in enumerate(norm.button_actions[:6]):
                        if baseline is not None and act == ref.button_actions[b_idx]:
                            continue
                        k5 = BITMOUSE_ACTION_TO_5B.get(act, (1, 0, b_idx if b_idx < 5 else 0, 0, 0))
                        cmds.append((CMD_SET_BUTTON_KEY, 8, 5, bytes([b_idx, *k5])))

                for cmd_id, plen, clen, data in cmds:
                    self._send_cmd(fd, cmd_id, param_len=plen, cmd_len=clen, data=data)
                    time.sleep(0.02)

                if verify and cmds:
                    time.sleep(0.025)
                    got = self._read_config_snapshot(fd, spec.max_dpi, spec.polling_rates)
                    if got.polling_rate_hz != norm.polling_rate_hz:
                        raise RuntimeError(
                            f"Verificación BITMOUSE falló en polling rate: {got.polling_rate_hz} != {norm.polling_rate_hz}."
                        )

                vb = self._send_cmd(fd, CMD_GET_BATTERY_LEVEL, param_len=2, cmd_len=1)
                vc = self._send_cmd(fd, CMD_GET_BATTERY_CHARGING, param_len=2, cmd_len=1)
                ev = ATKInputEvent(kind="battery", value=max(0, min(100, int(vb[7]))), status=int(vc[7]), raw=bytes(vb))
                return norm, ev
            finally:
                release_flock(fd)
                os.close(fd)
