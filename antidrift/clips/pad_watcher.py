"""Pure-Python passive evdev controller shortcut watcher for antidrift-clips.service."""

from __future__ import annotations

import fcntl
import os
from pathlib import Path
import select
import struct
import threading
import time
from typing import Callable

from .clips_config import (
    _EXTRA_CODE_TO_TOKEN,
    controller_shortcut_matches,
    normalize_controller_shortcut,
)

INPUT_EVENT_STRUCT = struct.Struct("llHHi")
ABSINFO_STRUCT = struct.Struct("iiiiii")
EVIOCGNAME_256 = 0x81004506
EVIOCGBIT_KEY_96 = 0x80604521
EVIOCGBIT_ABS_64 = 0x80404523
EVIOCGABS_BASE = 0x80184540

# Standard Linux input event button codes -> ClipsConfig token names
_CODE_TO_TOKEN: dict[int, str] = {
    304: "A",
    305: "B",
    307: "X",
    308: "Y",
    310: "LB",
    311: "RB",
    312: "LT",
    313: "RT",
    314: "VIEW",
    315: "MENU",
    316: "GUIDE",
    317: "LS",
    318: "RS",
    544: "UP",
    545: "DOWN",
    546: "LEFT",
    547: "RIGHT",
}
_CODE_TO_TOKEN.update(_EXTRA_CODE_TO_TOKEN)

_BTN_GAMEPAD = 0x130  # 304 (BTN_SOUTH)


def _has_bit(mask: bytes, code: int) -> bool:
    idx = code // 8
    return idx < len(mask) and bool(mask[idx] & (1 << (code % 8)))


def _read_name(fd: int) -> str:
    try:
        buf = bytearray(256)
        n = fcntl.ioctl(fd, EVIOCGNAME_256, buf)
        raw = bytes(buf[:n] if n > 0 else buf).split(b"\x00", 1)[0]
        return raw.decode("utf-8", errors="replace").strip()
    except OSError:
        return ""


def _read_abs_max(fd: int, axis: int) -> tuple[int, int]:
    buf = bytearray(ABSINFO_STRUCT.size)
    try:
        fcntl.ioctl(fd, EVIOCGABS_BASE + axis, buf)
    except OSError:
        return 0, 255
    _val, amin, amax, *_ = ABSINFO_STRUCT.unpack(buf)
    return int(amin), max(int(amax), int(amin) + 1)


def _find_best_controller_node() -> str | None:
    """Find best readable gamepad event node (preferring virtual antidrift pad)."""
    candidates: list[tuple[int, str]] = []
    for ev_sys in sorted(Path("/sys/class/input").glob("event*")):
        node = f"/dev/input/{ev_sys.name}"
        if not os.access(node, os.R_OK):
            continue
        try:
            fd = os.open(node, os.O_RDONLY | os.O_NONBLOCK)
        except OSError:
            continue
        try:
            key_mask = bytearray(96)
            try:
                fcntl.ioctl(fd, EVIOCGBIT_KEY_96, key_mask)
            except OSError:
                continue
            is_pad = _has_bit(key_mask, _BTN_GAMEPAD) or _has_bit(key_mask, 167)
            if not is_pad:
                continue
            name = _read_name(fd).lower()
            phys_path = ev_sys / "device" / "phys"
            phys = phys_path.read_text(errors="replace").strip() if phys_path.exists() else ""
            if "antidrift" in name or phys.startswith("antidrift:"):
                score = 100
            else:
                score = 50
            candidates.append((score, node))
        finally:
            try:
                os.close(fd)
            except OSError:
                pass
    if not candidates:
        return None
    candidates.sort(key=lambda item: (-item[0], item[1]))
    return candidates[0][1]


class PadShortcutWatcher:
    """Passively monitors gamepad evdev buttons/triggers for saved clip shortcuts."""

    def __init__(
        self,
        shortcut: str = "none",
        on_triggered: Callable[[str], None] | None = None,
    ) -> None:
        self._lock = threading.Lock()
        self._shortcut = normalize_controller_shortcut(shortcut)
        self._paused = False
        self._on_triggered = on_triggered
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._active_node: str | None = None

    @property
    def active_node(self) -> str | None:
        return self._active_node

    def set_shortcut(self, shortcut: str) -> None:
        norm = normalize_controller_shortcut(shortcut)
        with self._lock:
            changed = norm != self._shortcut
            self._shortcut = norm
        if norm != "none":
            if not self.is_running():
                self.start()
        elif changed and self.is_running():
            self.stop()

    def set_paused(self, paused: bool) -> None:
        with self._lock:
            self._paused = bool(paused)

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        with self._lock:
            if self._shortcut == "none":
                return
        if self.is_running():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run, name="clip-pad-watch", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=1.5)
            self._thread = None
        self._active_node = None

    def _run(self) -> None:
        last_trigger = 0.0
        while not self._stop_event.is_set():
            with self._lock:
                shortcut = self._shortcut
            if shortcut == "none":
                return

            node = _find_best_controller_node()
            if node is None:
                self._active_node = None
                self._stop_event.wait(1.5)
                continue

            try:
                fd = os.open(node, os.O_RDONLY | os.O_NONBLOCK)
            except OSError:
                self._stop_event.wait(1.5)
                continue

            self._active_node = node
            lt_min, lt_max = _read_abs_max(fd, 2)
            rt_min, rt_max = _read_abs_max(fd, 5)
            pressed: set[str] = set()
            prev_match = False
            last_rescan = time.monotonic()

            try:
                while not self._stop_event.is_set():
                    with self._lock:
                        shortcut = self._shortcut
                        paused = self._paused
                    if shortcut == "none":
                        return

                    r, _, _ = select.select([fd], [], [], 0.35)
                    now = time.monotonic()
                    if not r:
                        if prev_match:
                            prev_match = False
                        if now - last_rescan >= 3.0:
                            last_rescan = now
                            best = _find_best_controller_node()
                            if best and best != node:
                                break
                        continue

                    try:
                        data = os.read(fd, INPUT_EVENT_STRUCT.size * 32)
                    except BlockingIOError:
                        continue
                    except OSError:
                        break
                    if not data:
                        break

                    for off in range(0, len(data), INPUT_EVENT_STRUCT.size):
                        chunk = data[off : off + INPUT_EVENT_STRUCT.size]
                        if len(chunk) < INPUT_EVENT_STRUCT.size:
                            break
                        _sec, _usec, ev_type, code, value = INPUT_EVENT_STRUCT.unpack(chunk)
                        if ev_type == 1:  # EV_KEY
                            tok = _CODE_TO_TOKEN.get(code)
                            if tok is None and code > 0:
                                tok = f"KEY_{code}"
                            if tok:
                                if value != 0:
                                    pressed.add(tok)
                                else:
                                    pressed.discard(tok)
                        elif ev_type == 3:  # EV_ABS
                            if code == 2:  # ABS_Z (LT)
                                frac = (value - lt_min) / max(1, lt_max - lt_min)
                                if frac >= 0.35:
                                    pressed.add("LT")
                                else:
                                    pressed.discard("LT")
                            elif code == 5:  # ABS_RZ (RT)
                                frac = (value - rt_min) / max(1, rt_max - rt_min)
                                if frac >= 0.35:
                                    pressed.add("RT")
                                else:
                                    pressed.discard("RT")
                            elif code == 16:  # ABS_HAT0X
                                pressed.discard("LEFT")
                                pressed.discard("RIGHT")
                                if value < 0:
                                    pressed.add("LEFT")
                                elif value > 0:
                                    pressed.add("RIGHT")
                            elif code == 17:  # ABS_HAT0Y
                                pressed.discard("UP")
                                pressed.discard("DOWN")
                                if value < 0:
                                    pressed.add("UP")
                                elif value > 0:
                                    pressed.add("DOWN")

                    if paused:
                        prev_match = False
                        continue

                    matched = controller_shortcut_matches(shortcut, pressed)
                    if matched and not prev_match and (now - last_trigger) >= 1.2:
                        last_trigger = now
                        if self._on_triggered is not None:
                            self._on_triggered(shortcut)
                    prev_match = matched
            finally:
                try:
                    os.close(fd)
                except OSError:
                    pass
                self._active_node = None
