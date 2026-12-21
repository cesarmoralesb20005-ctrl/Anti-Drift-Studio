"""Independent headless daemon for Clips, Global Hotkeys, Voice & Pad Shortcuts.

Runs as `antidrift-clips.service` (systemd --user) completely independent of the
PySide6 GUI (`app.py`), keeping ~280 MB of GUI RAM unnecessary when running in
the background while preserving GPU Screen Recorder replay buffering, global
hotkeys, CLI `antidrift-save-clip` IPC, offline Vosk voice triggers, controller
shortcuts, sound chimes, and clickable desktop notifications.
"""

from __future__ import annotations

import argparse
from collections import deque
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from typing import Any

from .clips_config import (
    DEFAULT_CLIPS_CONFIG_PATH,
    ClipsConfig,
    format_controller_shortcut_label,
    load_clips_config,
)
from .daemon_client import CLIPS_DAEMON_SOCKET, GUI_CTL_SOCKET, send_gui_open_clip
from .hotkey_core import CLIP_TRIGGER_SOCKET, HeadlessHotkeyRunner
from .notifier_core import HeadlessDesktopNotifier
from .pad_watcher import PadShortcutWatcher
from .recorder_core import GSR_SOCKET_PATH, HeadlessClipRecorder
from .sound_fx import (
    get_sound_profile,
    play_clip_saved_chime,
    play_voice_cue,
    set_sound_profile,
)
from .voice_core import (
    HeadlessModelDownloader,
    HeadlessVoiceRunner,
    find_vosk_model_dir,
)

DEFAULT_PROFILES_PATH = Path.home() / ".config" / "xbox-antidrift-profiles.json"
PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _read_sound_profile(profiles_path: Path = DEFAULT_PROFILES_PATH) -> str:
    env_cfg = os.environ.get("XDG_CONFIG_HOME")
    if profiles_path == DEFAULT_PROFILES_PATH and env_cfg:
        profiles_path = Path(env_cfg) / "xbox-antidrift-profiles.json"
    if profiles_path.exists():
        try:
            data = json.loads(profiles_path.read_text(encoding="utf-8"))
            prof = str(data.get("sound_profile", "")).strip().lower()
            if prof:
                return prof
        except (OSError, ValueError, TypeError):
            pass
    return get_sound_profile()


class ClipsDaemon:
    """Headless coordinator for replay buffer, hotkeys, Vosk voice, pad & IPC control."""

    def __init__(
        self,
        config_path: Path = DEFAULT_CLIPS_CONFIG_PATH,
        socket_path: Path = CLIPS_DAEMON_SOCKET,
        trigger_socket_path: Path = CLIP_TRIGGER_SOCKET,
        gui_socket_path: Path = GUI_CTL_SOCKET,
        enable_notifier: bool = True,
    ) -> None:
        self._config_path = Path(config_path)
        self._socket_path = Path(socket_path)
        self._trigger_socket_path = Path(trigger_socket_path)
        self._gui_socket_path = Path(gui_socket_path)
        self._enable_notifier = enable_notifier

        self._config: ClipsConfig = load_clips_config(self._config_path)
        set_sound_profile(_read_sound_profile())

        self._state_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._ctl_ready = threading.Event()
        self._sock: socket.socket | None = None
        self._ctl_thread: threading.Thread | None = None

        self._rec_state = "stopped"
        self._rec_msg = "Grabación detenida"
        self._hk_status = "Iniciando atajo global..."
        self._voice_state = "stopped"
        self._voice_msg = "Voz desactivada"
        self._mic_level = 0
        self._last_heard = ""

        self._dl_state = "idle"
        self._dl_progress = 0
        self._dl_msg = ""

        self._last_clip_path = ""
        self._clip_seq = 0
        self._last_error = ""
        self._error_seq = 0
        self._notify_seq = 0
        self._notify_title = ""
        self._notify_msg = ""
        self._notify_clip_path = ""

        self._log_seq = 0
        self._logs: deque[tuple[int, str]] = deque(maxlen=300)

        self._last_save_source = ""
        self._last_hotkey_save_ts = 0.0

        self._recorder = HeadlessClipRecorder(
            self._config,
            on_status_changed=self._on_recorder_status,
            on_clip_saved=self._on_clip_saved,
            on_save_failed=self._on_save_failed,
            on_log_line=self._on_recorder_log,
        )
        self._hotkey = HeadlessHotkeyRunner(
            combo=self._config.hotkey_combo,
            trigger_socket_path=self._trigger_socket_path,
            on_triggered=self._on_hotkey_triggered,
            on_status=self._on_hotkey_status,
        )
        self._pad_watcher = PadShortcutWatcher(
            shortcut=self._config.controller_shortcut,
            on_triggered=self._on_pad_triggered,
        )
        self._voice: HeadlessVoiceRunner | None = None
        self._voice_mic_active = self._config.voice_mic_source
        self._downloader: HeadlessModelDownloader | None = None

        self._notifier: HeadlessDesktopNotifier | None = (
            HeadlessDesktopNotifier(on_open_clip=self._on_notification_clicked)
            if self._enable_notifier
            else None
        )

    def _append_log(self, line: str) -> None:
        clean = (line or "").strip()
        if not clean:
            return
        with self._state_lock:
            self._log_seq += 1
            self._logs.append((self._log_seq, clean))

    def _on_recorder_status(self, state: str, msg: str) -> None:
        with self._state_lock:
            self._rec_state = state
            self._rec_msg = msg
        self._append_log(f"[{state.upper()}] {msg}")

    def _on_recorder_log(self, line: str) -> None:
        self._append_log(line)

    def _emit_notification(self, title: str, body: str, clip_path: str = "") -> None:
        with self._state_lock:
            self._notify_seq += 1
            self._notify_title = title
            self._notify_msg = body
            self._notify_clip_path = clip_path
        if self._notifier is not None:
            self._notifier.notify(title, body, clip_path, timeout_ms=5000)

    def _on_clip_saved(self, path: str) -> None:
        set_sound_profile(_read_sound_profile())
        if self._config.sound_feedback:
            play_clip_saved_chime()
        name = Path(path).name
        src_hint = f" · vía {self._last_save_source}" if self._last_save_source else ""
        with self._state_lock:
            self._last_clip_path = path
            self._clip_seq += 1
        self._append_log(f"Clip guardado: {path}{src_hint}")
        self._emit_notification(
            "Clip guardado",
            f"Se guardó {name}{src_hint}",
            clip_path=path,
        )

    def _on_save_failed(self, msg: str) -> None:
        with self._state_lock:
            self._last_error = msg
            self._error_seq += 1
        self._append_log(f"Error al guardar: {msg}")
        self._emit_notification("No se pudo guardar el clip", msg, clip_path="")

    def _on_hotkey_status(self, status_text: str) -> None:
        with self._state_lock:
            self._hk_status = status_text

    def _on_hotkey_triggered(self, source_label: str, override_sec: int = 0) -> None:
        now = time.monotonic()
        if override_sec == 0 and (now - self._last_hotkey_save_ts) < 0.75:
            return
        self._last_hotkey_save_ts = now
        self._trigger_save(source_label, override_sec if override_sec > 0 else None)

    def _on_pad_triggered(self, shortcut: str) -> None:
        label = format_controller_shortcut_label(shortcut)
        self._trigger_save(f"Mando ({label})", None)

    def _trigger_save(self, source: str, seconds: int | None = None) -> None:
        self._last_save_source = source
        if not self._recorder.is_running():
            self._on_save_failed(
                f"Disparado por {source}, pero el Replay está apagado. Pulsa 'Activar Replay'."
            )
            return
        set_sound_profile(_read_sound_profile())
        if self._config.sound_feedback:
            play_voice_cue()
        self._append_log(f"Guardando clip ({source})...")
        self._recorder.save_replay(seconds)

    def _on_voice_phrase(self, matched: str) -> None:
        self._append_log(f"Voz detectada: «{matched}»")
        self._trigger_save(f"Voz («{matched}»)", None)

    def _on_voice_heard(self, text: str) -> None:
        with self._state_lock:
            self._last_heard = text

    def _on_voice_level(self, level: int) -> None:
        with self._state_lock:
            self._mic_level = int(level)

    def _on_voice_status(self, state: str, detail: str) -> None:
        with self._state_lock:
            self._voice_state = state
            self._voice_msg = detail
            if state in ("stopped", "error", "missing_model"):
                self._mic_level = 0
        self._append_log(f"[Voz] {detail}")

    def _on_notification_clicked(self, clip_path: str, activation_token: str) -> None:
        if send_gui_open_clip(
            clip_path=clip_path,
            activation_token=activation_token,
            socket_path=self._gui_socket_path,
        ):
            return
        env = os.environ.copy()
        if activation_token:
            env["XDG_ACTIVATION_TOKEN"] = activation_token
        run_sh = PROJECT_ROOT / "run.sh"
        cmd = (
            [str(run_sh), "--open-clip", clip_path]
            if run_sh.exists()
            else [sys.executable, str(PROJECT_ROOT / "app.py"), "--open-clip", clip_path]
        )
        try:
            subprocess.Popen(
                cmd,
                cwd=str(PROJECT_ROOT),
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except OSError as exc:
            self._append_log(f"No se pudo abrir Anti-Drift Studio: {exc}")

    def _sync_voice_worker(self) -> None:
        cfg = self._config
        if not cfg.voice_enabled:
            self._stop_voice_worker()
            with self._state_lock:
                self._voice_state = "stopped"
                self._voice_msg = "Voz desactivada"
                self._mic_level = 0
            return

        need_restart = (
            self._voice is not None
            and self._voice.is_running()
            and self._voice_mic_active != cfg.voice_mic_source
        )
        if need_restart:
            self._stop_voice_worker()

        if self._voice is not None and self._voice.is_running():
            self._voice.set_phrase(cfg.voice_phrase)
            self._voice.set_cooldown(cfg.voice_cooldown_sec)
            return

        self._voice_mic_active = cfg.voice_mic_source
        self._voice = HeadlessVoiceRunner(
            phrase=cfg.voice_phrase,
            mic_source=cfg.voice_mic_source,
            cooldown_sec=cfg.voice_cooldown_sec,
            on_phrase_detected=self._on_voice_phrase,
            on_heard_text=self._on_voice_heard,
            on_audio_level=self._on_voice_level,
            on_status_changed=self._on_voice_status,
        )
        self._voice.start()

    def _stop_voice_worker(self) -> None:
        if self._voice is not None:
            self._voice.stop()
            self._voice = None

    def _start_model_download(self) -> tuple[bool, str]:
        if self._downloader is not None and self._downloader.is_running():
            return True, "Descarga ya en curso"

        def _on_prog(pct: int) -> None:
            with self._state_lock:
                self._dl_state = "downloading"
                self._dl_progress = int(pct)
                self._dl_msg = f"Descargando modelo... {pct}%"

        def _on_ok(path: str) -> None:
            with self._state_lock:
                self._dl_state = "done"
                self._dl_progress = 100
                self._dl_msg = f"Modelo listo en {path}"
            if self._config.voice_enabled:
                self._stop_voice_worker()
                self._sync_voice_worker()

        def _on_err(err: str) -> None:
            with self._state_lock:
                self._dl_state = "error"
                self._dl_msg = err

        with self._state_lock:
            self._dl_state = "downloading"
            self._dl_progress = 0
            self._dl_msg = "Descargando modelo de voz (~38 MB)..."
        self._downloader = HeadlessModelDownloader(
            on_progress=_on_prog,
            on_finished_ok=_on_ok,
            on_failed=_on_err,
        )
        self._downloader.start()
        return True, "Descarga iniciada"

    def reload_config(
        self,
        restart_buffer: bool = False,
        bind_portal: bool = False,
    ) -> None:
        """Reload ClipsConfig from disk and apply changes live."""
        cfg = load_clips_config(self._config_path)
        self._config = cfg
        set_sound_profile(_read_sound_profile())
        self._recorder.update_config(cfg, restart_if_running=restart_buffer)
        self._hotkey.set_combo(cfg.hotkey_combo, bind_portal=bind_portal)
        self._pad_watcher.set_shortcut(cfg.controller_shortcut)
        self._sync_voice_worker()

    def snapshot_state(self, log_since: int = 0) -> dict[str, Any]:
        with self._state_lock:
            new_logs = [line for seq, line in self._logs if seq > log_since]
            return {
                "pid": os.getpid(),
                "rec_state": self._rec_state,
                "rec_msg": self._rec_msg,
                "buffer_running": self._recorder.is_running(),
                "stream_confirmed": self._recorder.is_recording_ready(),
                "gsr_socket_ready": GSR_SOCKET_PATH.exists(),
                "hk_status": self._hk_status,
                "voice_state": self._voice_state,
                "voice_msg": self._voice_msg,
                "mic_level": self._mic_level,
                "last_heard": self._last_heard,
                "model_present": find_vosk_model_dir() is not None,
                "dl_state": self._dl_state,
                "dl_progress": self._dl_progress,
                "dl_msg": self._dl_msg,
                "last_clip_path": self._last_clip_path,
                "clip_seq": self._clip_seq,
                "last_error": self._last_error,
                "error_seq": self._error_seq,
                "notify_seq": self._notify_seq,
                "notify_title": self._notify_title,
                "notify_msg": self._notify_msg,
                "notify_clip_path": self._notify_clip_path,
                "log_seq": self._log_seq,
                "log_tail": new_logs,
                "pad_active": self._pad_watcher.active_node is not None,
            }

    def handle_command(self, req: dict[str, Any]) -> dict[str, Any]:
        cmd = str(req.get("cmd", "")).strip()
        if cmd == "ping":
            return {"ok": True, "pid": os.getpid()}
        if cmd == "get_state":
            log_since = int(req.get("log_since", 0) or 0)
            return {"ok": True, "state": self.snapshot_state(log_since=log_since)}
        if cmd == "reload_config":
            self.reload_config(
                restart_buffer=bool(req.get("restart_buffer", False)),
                bind_portal=bool(req.get("bind_portal", False)),
            )
            return {"ok": True}
        if cmd == "start_buffer":
            self.reload_config(restart_buffer=False)
            self._recorder.start_buffer()
            return {"ok": True}
        if cmd == "stop_buffer":
            self._recorder.stop_buffer(wait=False)
            return {"ok": True}
        if cmd == "save_clip":
            src = str(req.get("source") or "Botón Guardar")
            secs_raw = req.get("seconds")
            secs = int(secs_raw) if secs_raw is not None else None
            self._trigger_save(src, secs)
            return {"ok": True}
        if cmd == "reset_portal":
            self.reload_config(restart_buffer=False)
            self._recorder.reset_portal_session(start_after=bool(req.get("start_after", True)))
            return {"ok": True}
        if cmd == "bind_portal":
            self._hotkey.request_portal_bind()
            return {"ok": True}
        if cmd == "download_model":
            ok, msg = self._start_model_download()
            return {"ok": ok, "message": msg}
        if cmd == "set_pad_capture":
            self._pad_watcher.set_paused(bool(req.get("capturing", False)))
            return {"ok": True}
        if cmd == "shutdown":
            self._stop_event.set()
            return {"ok": True}
        return {"ok": False, "error": f"unknown command: {cmd}"}

    def _serve_control_socket(self) -> None:
        self._socket_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self._socket_path.unlink(missing_ok=True)
        except OSError:
            pass

        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(str(self._socket_path))
        os.chmod(self._socket_path, 0o600)
        srv.listen(8)
        srv.settimeout(0.4)
        self._sock = srv
        self._ctl_ready.set()
        try:
            while not self._stop_event.is_set():
                try:
                    conn, _ = srv.accept()
                except socket.timeout:
                    continue
                except OSError:
                    break
                with conn:
                    conn.settimeout(1.5)
                    try:
                        chunks: list[bytes] = []
                        while True:
                            data = conn.recv(8192)
                            if not data:
                                break
                            chunks.append(data)
                            if b"\n" in data:
                                break
                        raw = b"".join(chunks).decode("utf-8", errors="replace").strip()
                        req = json.loads(raw.splitlines()[0]) if raw else {}
                        resp = self.handle_command(req if isinstance(req, dict) else {})
                    except Exception as exc:
                        resp = {"ok": False, "error": str(exc)}
                    try:
                        conn.sendall(
                            (json.dumps(resp, ensure_ascii=False) + "\n").encode("utf-8")
                        )
                    except OSError:
                        pass
        finally:
            try:
                srv.close()
            except OSError:
                pass
            self._sock = None
            try:
                self._socket_path.unlink(missing_ok=True)
            except OSError:
                pass

    def start(self) -> None:
        self._stop_event.clear()
        self._ctl_ready.clear()
        if self._notifier is not None:
            self._notifier.start()
        self._hotkey.start()
        if self._config.controller_shortcut != "none":
            self._pad_watcher.start()
        self._ctl_thread = threading.Thread(
            target=self._serve_control_socket, name="clips-daemon-ctl", daemon=True
        )
        self._ctl_thread.start()
        self._ctl_ready.wait(timeout=1.5)
        if self._config.buffer_enabled:
            self._recorder.start_buffer()
        if self._config.voice_enabled:
            self._sync_voice_worker()

    def stop(self) -> None:
        self._stop_event.set()
        self._pad_watcher.stop()
        self._hotkey.stop()
        self._stop_voice_worker()
        self._recorder.stop_buffer(wait=True)
        if self._notifier is not None:
            self._notifier.stop()
        if self._ctl_thread is not None:
            self._ctl_thread.join(timeout=1.5)
            self._ctl_thread = None

    def run_forever(self) -> int:
        self.start()
        try:
            while not self._stop_event.wait(0.5):
                pass
        finally:
            self.stop()
        return 0


def _sync_systemd_user_display_env() -> bool:
    """Import active session display env vars from systemd --user into os.environ."""
    local_bin = str(Path.home() / ".local" / "bin")
    cur_path = os.environ.get("PATH", "")
    if local_bin and local_bin not in cur_path.split(":"):
        os.environ["PATH"] = f"{local_bin}:{cur_path}" if cur_path else local_bin

    if not shutil.which("systemctl"):
        return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
    try:
        proc = subprocess.run(
            ["systemctl", "--user", "show-environment"],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
        if proc.returncode == 0:
            wanted = {
                "DISPLAY",
                "WAYLAND_DISPLAY",
                "XDG_SESSION_TYPE",
                "XDG_CURRENT_DESKTOP",
                "XAUTHORITY",
                "XDG_RUNTIME_DIR",
                "DBUS_SESSION_BUS_ADDRESS",
            }
            for line in proc.stdout.splitlines():
                if "=" not in line:
                    continue
                k, v = line.split("=", 1)
                if k in wanted and v and not os.environ.get(k):
                    os.environ[k] = v.strip().strip("'\"")
    except (OSError, subprocess.TimeoutExpired):
        pass
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def _kde_kglobalaccel_owned() -> bool:
    try:
        from jeepney import DBusAddress, new_method_call
        from jeepney.io.blocking import open_dbus_connection

        conn = open_dbus_connection(bus="SESSION")
        try:
            addr = DBusAddress(
                "/org/freedesktop/DBus",
                bus_name="org.freedesktop.DBus",
                interface="org.freedesktop.DBus",
            )
            rep = conn.send_and_get_reply(
                new_method_call(addr, "NameHasOwner", "s", ("org.kde.kglobalaccel",))
            )
            return bool(rep.body and rep.body[0])
        finally:
            conn.close()
    except Exception:
        return False


def _wait_for_graphical_session_env(
    stop_event: threading.Event,
    timeout_sec: float = 15.0,
) -> None:
    """Wait briefly on boot until systemd --user has display vars & KDE KGlobalAccel."""
    deadline = time.monotonic() + max(0.0, timeout_sec)
    while not stop_event.is_set():
        if _sync_systemd_user_display_env():
            break
        if time.monotonic() >= deadline:
            return
        if stop_event.wait(0.5):
            return

    if "kde" in os.environ.get("XDG_CURRENT_DESKTOP", "").lower():
        kde_deadline = min(deadline, time.monotonic() + 6.0)
        while not stop_event.is_set() and not _kde_kglobalaccel_owned():
            if time.monotonic() >= kde_deadline:
                break
            if stop_event.wait(0.4):
                break


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Anti-Drift Studio Clips & Voice Daemon")
    parser.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CLIPS_CONFIG_PATH,
        help="Path to clips config JSON",
    )
    parser.add_argument(
        "--socket",
        type=Path,
        default=CLIPS_DAEMON_SOCKET,
        help="Path to daemon control Unix socket",
    )
    parser.add_argument(
        "--trigger-socket",
        type=Path,
        default=CLIP_TRIGGER_SOCKET,
        help="Path to clip trigger Unix socket (used by antidrift-save-clip)",
    )
    args = parser.parse_args(argv)

    daemon = ClipsDaemon(
        config_path=args.config,
        socket_path=args.socket,
        trigger_socket_path=args.trigger_socket,
    )

    def _on_stop(_signum, _frame) -> None:
        daemon._stop_event.set()

    def _on_hup(_signum, _frame) -> None:
        daemon.reload_config(restart_buffer=False)

    signal.signal(signal.SIGTERM, _on_stop)
    signal.signal(signal.SIGINT, _on_stop)
    if hasattr(signal, "SIGHUP"):
        signal.signal(signal.SIGHUP, _on_hup)

    _wait_for_graphical_session_env(daemon._stop_event)
    if daemon._stop_event.is_set():
        return 0
    return daemon.run_forever()


if __name__ == "__main__":
    raise SystemExit(main())
