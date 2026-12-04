"""Qt QThread wrappers for offline custom wake-phrase recognition and model download."""

from __future__ import annotations

from PySide6.QtCore import QThread, Signal

from .voice_core import *  # noqa: F401, F403
from .voice_core import (
    HeadlessModelDownloader,
    HeadlessVoiceRunner,
    ModelDownloadMixin,
    VoiceTriggerMixin,
)


class ModelDownloadThread(QThread, ModelDownloadMixin):
    """Downloads and extracts the compact offline Spanish Vosk model."""

    progress = Signal(int)
    finished_ok = Signal(str)
    failed = Signal(str)

    def run(self) -> None:
        ModelDownloadMixin.run(self)

    def _emit_progress(self, value: int) -> None:
        self.progress.emit(value)

    def _emit_finished_ok(self, path: str) -> None:
        self.finished_ok.emit(path)

    def _emit_failed(self, msg: str) -> None:
        self.failed.emit(msg)


class VoiceTriggerThread(QThread, VoiceTriggerMixin):
    """Continuously listens offline for custom wake phrase via PipeWire/PulseAudio."""

    phrase_detected = Signal(str)
    heard_text = Signal(str)
    audio_level = Signal(int)
    status_changed = Signal(str, str)  # state, detail

    def __init__(
        self,
        phrase: str,
        mic_source: str = "",
        cooldown_sec: float = 3.0,
        parent=None,
    ) -> None:
        QThread.__init__(self, parent)
        self._init_voice_state(phrase, mic_source, cooldown_sec)

    def run(self) -> None:
        VoiceTriggerMixin.run(self)

    def _emit_phrase_detected(self, phrase: str) -> None:
        self.phrase_detected.emit(phrase)

    def _emit_heard_text(self, text: str) -> None:
        self.heard_text.emit(text)

    def _emit_audio_level(self, level: int) -> None:
        self.audio_level.emit(level)

    def _emit_status_changed(self, state: str, detail: str) -> None:
        self.status_changed.emit(state, detail)

    def _wait_stop(self, timeout_ms: int) -> None:
        self.wait(timeout_ms)
