"""Shared hardware I/O primitives and neutral config state for ATK hidraw drivers.

IMPORTANT ISOLATION RULE: This module MUST NEVER import from ``antidrift.mouse.x8se``.
All hardware safety validation goes through ``antidrift.mouse.registry.verify_write_target_safety``
with an explicit ``expected_driver_id`` and strict Vendor ID allowlists.
"""

from __future__ import annotations

import errno
import fcntl
import os
import select
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

ATK_VENDOR_ID = 0x373B
COMPX_VENDOR_IDS: frozenset[int] = frozenset({0x373B, 0x3554})
BITMOUSE_VENDOR_IDS: frozenset[int] = frozenset({0x373B})
FORBIDDEN_CROSSOVER_VIDS: frozenset[int] = frozenset({0x1D57})

DEFAULT_ATK_POLLING_RATES: tuple[int, ...] = (125, 250, 500, 1000, 2000, 4000, 8000)
DEFAULT_ATK_DPI_VALUES: tuple[int, ...] = (400, 800, 1600, 3200, 6400, 12800, 800, 800)
DEFAULT_ATK_DPI_COLORS: tuple[tuple[int, int, int], ...] = (
    (255, 0, 0),
    (0, 255, 0),
    (0, 0, 255),
    (255, 255, 0),
    (0, 255, 255),
    (255, 0, 255),
    (255, 64, 0),
    (255, 255, 255),
)
DEFAULT_ATK_BUTTON_ACTIONS: tuple[str, ...] = (
    "left_click",
    "right_click",
    "middle_click",
    "back",
    "forward",
    "dpi_loop",
)
SUPPORTED_ATK_ACTIONS: tuple[str, ...] = (
    "left_click",
    "right_click",
    "middle_click",
    "back",
    "forward",
    "dpi_loop",
    "dpi_up",
    "dpi_down",
    "disabled",
)

# Dedicated in-process mutex for ATK hidraw transfers (kept separate from X8SE I/O lock).
_ATK_HIDRAW_IO_LOCK = threading.Lock()


@dataclass(frozen=True)
class ATKDeviceInfo:
    """Verified Linux hidraw handle descriptor for an ATK COMPX/BITMOUSE device."""

    model_id: str
    driver_id: str
    hidraw_path: str
    vendor_id: int
    product_id: int
    name: str
    has_permission: bool


@dataclass(frozen=True)
class ATKInputEvent:
    """Protocol-neutral status event emitted by ATK drivers (battery, etc.)."""

    kind: str  # "battery"
    value: int
    status: int = 0
    raw: bytes = b""


@dataclass
class ATKMouseConfig:
    """Protocol-neutral configuration state for ATK COMPX and BITMOUSE hardware."""

    dpi_stages: list[int] = field(default_factory=lambda: list(DEFAULT_ATK_DPI_VALUES))
    dpi_enabled: list[bool] = field(default_factory=lambda: [True, True, True, True, True, True, False, False])
    dpi_colors: list[tuple[int, int, int]] = field(default_factory=lambda: list(DEFAULT_ATK_DPI_COLORS))
    active_dpi_stage: int = 2  # 1-based stage (1..8)
    polling_rate_hz: int = 1000
    debounce_ms: int = 4
    sleep_minutes: int = 5
    light_mode: int = 1
    light_brightness: int = 5
    light_color: tuple[int, int, int] = (0, 255, 0)
    angle_snap: bool = False
    ripple_control: bool = False
    motion_sync: bool = True
    # Slot order: 0=left, 1=right, 2=middle, 3=back(side1), 4=forward(side2), 5=bottom(dpi)
    button_actions: list[str] = field(default_factory=lambda: list(DEFAULT_ATK_BUTTON_ACTIONS))
    selected_mouse_model: str = ""
    mouse_3d_colors: dict[str, str] = field(default_factory=dict)

    def normalized(
        self,
        *,
        max_dpi: int = 42000,
        allowed_rates: tuple[int, ...] = DEFAULT_ATK_POLLING_RATES,
    ) -> "ATKMouseConfig":
        """Clamp all fields to safe ATK hardware boundaries."""
        dpi_cap = max(800, int(max_dpi or 26000))
        stages: list[int] = []
        for raw_d in (list(self.dpi_stages) + list(DEFAULT_ATK_DPI_VALUES))[:8]:
            d = max(50, min(dpi_cap, int(raw_d)))
            step = 50 if d <= 30000 else 100
            stages.append(max(50, min(dpi_cap, int(round(d / step) * step))))

        enabled = [bool(v) for v in (list(self.dpi_enabled) + [False] * 8)[:8]]
        if not any(enabled):
            enabled[0] = True

        colors = [
            (
                max(0, min(255, int(c[0]))),
                max(0, min(255, int(c[1]))),
                max(0, min(255, int(c[2]))),
            )
            for c in (list(self.dpi_colors) + list(DEFAULT_ATK_DPI_COLORS))[:8]
        ]
        active = max(1, min(8, int(self.active_dpi_stage)))
        valid_rates = tuple(int(r) for r in (allowed_rates or DEFAULT_ATK_POLLING_RATES))
        rate = int(self.polling_rate_hz) if int(self.polling_rate_hz) in valid_rates else (1000 if 1000 in valid_rates else valid_rates[-1])
        debounce = max(0, min(50, int(self.debounce_ms)))
        sleep_min = max(1, min(60, int(self.sleep_minutes)))
        l_mode = max(0, min(6, int(self.light_mode)))
        l_bright = max(1, min(8, int(self.light_brightness)))
        lc = (
            max(0, min(255, int(self.light_color[0]))),
            max(0, min(255, int(self.light_color[1]))),
            max(0, min(255, int(self.light_color[2]))),
        )
        raw_actions = (list(self.button_actions) + list(DEFAULT_ATK_BUTTON_ACTIONS)[len(self.button_actions) :])[:6]
        actions = [str(a) if a else "left_click" for a in raw_actions]
        if not has_left_click_action(actions):
            actions[0] = "left_click"

        clean_palette = {
            str(k): str(v)
            for k, v in (self.mouse_3d_colors or {}).items()
            if isinstance(k, str) and isinstance(v, str)
        }
        return ATKMouseConfig(
            dpi_stages=stages,
            dpi_enabled=enabled,
            dpi_colors=colors,
            active_dpi_stage=active,
            polling_rate_hz=rate,
            debounce_ms=debounce,
            sleep_minutes=sleep_min,
            light_mode=l_mode,
            light_brightness=l_bright,
            light_color=lc,
            angle_snap=bool(self.angle_snap),
            ripple_control=bool(self.ripple_control),
            motion_sync=bool(self.motion_sync),
            button_actions=actions,
            selected_mouse_model=str(self.selected_mouse_model or ""),
            mouse_3d_colors=clean_palette,
        )


def has_left_click_action(button_actions: list[str] | tuple[str, ...]) -> bool:
    """Ensure at least one physical slot retains left-click before writing."""
    return "left_click" in button_actions[:6]


def acquire_flock(fd: int) -> None:
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
    except OSError as exc:
        if exc.errno not in (errno.ENOTTY, errno.ENOSYS, errno.EBADF, errno.EINVAL):
            raise


def release_flock(fd: int) -> None:
    try:
        fcntl.flock(fd, fcntl.LOCK_UN)
    except OSError:
        pass


def drain_hidraw(fd: int, max_reads: int = 32) -> None:
    for _ in range(max_reads):
        ready, _, _ = select.select([fd], [], [], 0.005)
        if not ready:
            break
        try:
            chunk = os.read(fd, 128)
        except BlockingIOError:
            break
        if not chunk:
            break


def open_verified_atk_fd(
    model_id: str,
    hidraw_path: str | None,
    *,
    expected_driver_id: str,
    allowed_vids: frozenset[int],
    sysfs_root: Path | None = None,
) -> tuple[int, ATKDeviceInfo]:
    """Verify sysfs identity, driver isolation, VID allowlist, and descriptor before opening hidraw."""
    from ..registry import get_mouse_model_spec, scan_mouse_compatibility, verify_write_target_safety

    spec = get_mouse_model_spec(model_id)
    if spec.model_id != model_id:
        raise ValueError(f"BLOQUEO DE SEGURIDAD: modelo desconocido '{model_id}'.")
    if spec.driver_id != expected_driver_id:
        raise ValueError(
            f"BLOQUEO DE SEGURIDAD: '{spec.display_name}' usa '{spec.driver_id}', no '{expected_driver_id}'."
        )

    target_path = hidraw_path
    if not target_path:
        scan = scan_mouse_compatibility(sysfs_root=sysfs_root)
        match = scan.primary_for_model(model_id)
        if match is None:
            raise FileNotFoundError(f"No se detectó hardware compatible para {spec.display_name}.")
        target_path = match.hidraw_path

    verified = verify_write_target_safety(
        model_id,
        target_path,
        sysfs_root=sysfs_root,
        expected_driver_id=expected_driver_id,
    )
    if verified.vendor_id in FORBIDDEN_CROSSOVER_VIDS:
        raise ValueError(
            f"BLOQUEO DE SEGURIDAD: VID {verified.vendor_id:04X} pertenece a otra marca y está vetado en {expected_driver_id}."
        )
    if verified.vendor_id not in allowed_vids:
        raise ValueError(
            f"BLOQUEO DE SEGURIDAD: VID {verified.vendor_id:04X} no autorizado para driver {expected_driver_id}."
        )
    if not verified.has_permission:
        raise PermissionError(errno.EACCES, f"Sin permiso de lectura/escritura en {verified.hidraw_path}")

    fd = os.open(verified.hidraw_path, os.O_RDWR | os.O_NONBLOCK)
    info = ATKDeviceInfo(
        model_id=verified.spec.model_id,
        driver_id=expected_driver_id,
        hidraw_path=verified.hidraw_path,
        vendor_id=verified.vendor_id,
        product_id=verified.product_id,
        name=verified.name,
        has_permission=verified.has_permission,
    )
    return fd, info


def hidraw_exchange(
    fd: int,
    tx_frame: bytes,
    parse_fn: Callable[[bytes], bytes | None],
    *,
    read_size: int = 64,
    timeout_s: float = 0.65,
    retries: int = 2,
) -> bytes:
    """Write an HID output report to ``fd`` and wait for its matching response frame."""
    last_exc: Exception | None = None
    for attempt in range(max(1, int(retries))):
        try:
            drain_hidraw(fd)
            written = os.write(fd, tx_frame)
            if written != len(tx_frame):
                raise OSError(f"Escritura HID incompleta: {written}/{len(tx_frame)} bytes")
            deadline = time.monotonic() + max(0.15, float(timeout_s))
            while True:
                rem = deadline - time.monotonic()
                if rem <= 0:
                    break
                ready, _, _ = select.select([fd], [], [], min(0.08, rem))
                if not ready:
                    continue
                try:
                    raw = os.read(fd, read_size)
                except BlockingIOError:
                    continue
                if not raw:
                    continue
                parsed = parse_fn(raw)
                if parsed is not None:
                    return parsed
        except OSError as exc:
            last_exc = exc
        if attempt + 1 < retries:
            time.sleep(0.03)
    if last_exc is not None:
        raise last_exc
    raise TimeoutError("Tiempo de espera agotado esperando respuesta HID del ratón ATK.")
