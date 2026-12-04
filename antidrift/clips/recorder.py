"""Qt QObject adapter around the pure-Python GPU Screen Recorder supervisor."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from .clips_config import ClipsConfig
from .recorder_core import *  # noqa: F401, F403
from .recorder_core import HeadlessClipRecorder, _cleanup_stale_gsr


class ClipRecorderController(QObject):
    """Qt signal bridge around HeadlessClipRecorder for GUI/test callers."""

    status_changed = Signal(str, str)  # state ("stopped"|"starting"|"recording"|"error"), message
    clip_saved = Signal(str)
    save_failed = Signal(str)
    log_line = Signal(str)

    # Cross-thread internal relay signals ensure queued delivery to GUI thread
    _relay_status = Signal(str, str)
    _relay_saved = Signal(str)
    _relay_failed = Signal(str)
    _relay_log = Signal(str)

    def __init__(self, config: ClipsConfig, parent=None) -> None:
        super().__init__(parent)
        self._relay_status.connect(self.status_changed)
        self._relay_saved.connect(self.clip_saved)
        self._relay_failed.connect(self.save_failed)
        self._relay_log.connect(self.log_line)
        self._headless = HeadlessClipRecorder(
            config,
            on_status_changed=self._relay_status.emit,
            on_clip_saved=self._relay_saved.emit,
            on_save_failed=self._relay_failed.emit,
            on_log_line=self._relay_log.emit,
        )

    def is_running(self) -> bool:
        return self._headless.is_running()

    def is_recording_ready(self) -> bool:
        return self._headless.is_recording_ready()

    def update_config(self, config: ClipsConfig, restart_if_running: bool = False) -> None:
        self._headless.update_config(config, restart_if_running=restart_if_running)

    def reset_portal_session(self, start_after: bool = True) -> None:
        self._headless.reset_portal_session(start_after=start_after)

    def start_buffer(self) -> None:
        self._headless.start_buffer()

    def stop_buffer(self, wait: bool = False) -> None:
        self._headless.stop_buffer(wait=wait)

    def save_replay(self, seconds: int | None = None) -> None:
        self._headless.save_replay(seconds=seconds)
