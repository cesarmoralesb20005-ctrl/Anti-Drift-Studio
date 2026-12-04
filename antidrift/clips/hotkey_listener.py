"""Qt QThread wrapper for global hotkey and Unix IPC clip triggers."""

from __future__ import annotations

from PySide6.QtCore import QThread, Signal

from .clips_config import DEFAULT_SAFE_HOTKEY
from .hotkey_core import *  # noqa: F401, F403
from .hotkey_core import (
    HeadlessHotkeyRunner,
    HotkeyListenerMixin,
    _x11_keycode_pressed,
)


class GlobalHotkeyThread(QThread, HotkeyListenerMixin):
    """Unified background listener: Unix IPC trigger + Portal/evdev/X11 hotkeys."""

    hotkey_triggered = Signal(str, int)  # source_label, optional_seconds (0 = default)
    backend_status = Signal(str)

    def __init__(self, combo: str = DEFAULT_SAFE_HOTKEY, parent=None) -> None:
        QThread.__init__(self, parent)
        self._init_hotkey_state(combo)

    def run(self) -> None:
        HotkeyListenerMixin.run(self)

    def _emit_hotkey_triggered(self, source_label: str, seconds: int = 0) -> None:
        self.hotkey_triggered.emit(source_label, seconds)

    def _emit_backend_status(self, message: str) -> None:
        self.backend_status.emit(message)

    def _wait_stop(self, timeout_ms: int) -> None:
        self.wait(timeout_ms)
