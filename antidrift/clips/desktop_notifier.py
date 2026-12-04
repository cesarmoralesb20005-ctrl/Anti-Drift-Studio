"""Qt wrapper for persistent clickable freedesktop desktop notifications."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from .notifier_core import HeadlessDesktopNotifier

__all__ = ["DesktopClipNotifier", "HeadlessDesktopNotifier"]


class DesktopClipNotifier(QObject, HeadlessDesktopNotifier):
    """Persistent freedesktop notification sender + Qt signal bridge."""

    open_clip_requested = Signal(str, str)  # clip_path, xdg_activation_token

    def __init__(self, parent: QObject | None = None) -> None:
        QObject.__init__(self, parent)
        HeadlessDesktopNotifier.__init__(self)

    def _emit_open_clip(self, clip_path: str, token: str) -> None:
        self.open_clip_requested.emit(clip_path, token)
