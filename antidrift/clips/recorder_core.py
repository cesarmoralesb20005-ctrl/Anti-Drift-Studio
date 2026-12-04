"""Universal GPU Screen Recorder supervisor and JSON-IPC replay client."""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import sys
from typing import Callable

from .clips_config import ClipsConfig

CACHE_DIR = Path.home() / ".cache" / "antidrift-studio"
GSR_SOCKET_PATH = CACHE_DIR / "gsr.sock"
PORTAL_TOKEN_PATH = CACHE_DIR / "portal_token"
FLATPAK_ID = "com.dec05eba.gpu_screen_recorder"


@dataclass
class GsrBackend:
    """Detected GPU Screen Recorder installation variant."""

    kind: str  # "native" | "flatpak_system" | "flatpak_user"
    base_cmd: list[str]
    is_user_flatpak: bool
    label: str


def detect_gsr_backend() -> GsrBackend | None:
    """Locate native or Flatpak (system/user) GPU Screen Recorder."""
    native = shutil.which("gpu-screen-recorder")
    if native:
        return GsrBackend(
            kind="native",
            base_cmd=[native],
            is_user_flatpak=False,
            label=f"Nativo ({native})",
        )

    if shutil.which("flatpak"):
        for scope, flag, is_user in (
            ("flatpak_system", "--system", False),
            ("flatpak_user", "--user", True),
        ):
            proc = subprocess.run(
                ["flatpak", "info", flag, FLATPAK_ID],
                capture_output=True,
                text=True,
                timeout=3.0,
                check=False,
            )
            if proc.returncode == 0:
                return GsrBackend(
                    kind=scope,
                    base_cmd=[
                        "flatpak",
                        "run",
                        flag,
                        "--command=gpu-screen-recorder",
                        FLATPAK_ID,
                    ],
                    is_user_flatpak=is_user,
                    label=f"Flatpak ({'usuario' if is_user else 'sistema'})",
                )
    return None


def install_gsr_flatpak_user() -> tuple[bool, str]:
    """Install GPU Screen Recorder from Flathub into user Flatpak without sudo."""
    if not shutil.which("flatpak"):
        return (
            False,
            "Flatpak no está instalado en este sistema. Instala 'flatpak' o 'gpu-screen-recorder' con tu gestor de paquetes.",
        )
    subprocess.run(
        [
            "flatpak",
            "remote-add",
            "--user",
            "--if-not-exists",
            "flathub",
            "https://dl.flathub.org/repo/flathub.flatpakrepo",
        ],
        capture_output=True,
        text=True,
        timeout=20.0,
        check=False,
    )
    proc = subprocess.run(
        ["flatpak", "install", "--user", "-y", "flathub", FLATPAK_ID],
        capture_output=True,
        text=True,
        timeout=180.0,
        check=False,
    )
    if proc.returncode == 0:
        return True, "GPU Screen Recorder instalado correctamente."
    return False, proc.stderr.strip() or proc.stdout.strip() or "Error al instalar Flatpak."


def is_wayland_session() -> bool:
    """Return True if the active graphical session uses Wayland."""
    session = os.environ.get("XDG_SESSION_TYPE", "").strip().lower()
    if session == "wayland":
        return True
    if session == "x11":
        return False
    return bool(os.environ.get("WAYLAND_DISPLAY"))


def _normalize_connector_name(name: str | None) -> str:
    low = (name or "").strip().lower()
    low = low.replace("displayport", "dp")
    low = re.sub(r"^hdmi-a-(\d+)$", r"hdmi\1", low)
    return re.sub(r"[^a-z0-9]", "", low)


def get_primary_x11_hint() -> tuple[str | None, str | None]:
    """Return (primary_monitor_name, primary_WxH) on X11 via xrandr or Qt."""
    if shutil.which("xrandr"):
        try:
            res = subprocess.run(
                ["xrandr", "--query"],
                capture_output=True,
                text=True,
                timeout=1.5,
                check=False,
            )
            if res.returncode == 0:
                for line in res.stdout.splitlines():
                    if " connected primary " in line:
                        parts = line.split()
                        mon_name = parts[0] if parts else None
                        m_res = re.search(r"(\d+x\d+)\+\d+\+\d+", line)
                        return mon_name, (m_res.group(1) if m_res else None)
        except (OSError, subprocess.TimeoutExpired):
            pass

    if "PySide6.QtGui" in sys.modules:
        from PySide6.QtGui import QGuiApplication

        app = QGuiApplication.instance()
        if app is not None:
            scr = app.primaryScreen()
            if scr is not None:
                sz = scr.size()
                return scr.name(), f"{sz.width()}x{sz.height()}"
    return None, None


def list_gsr_monitors(backend: GsrBackend | None) -> list[tuple[str, str]]:
    """Query monitor list from GPU Screen Recorder (--list-monitors)."""
    monitors: list[tuple[str, str]] = []
    if backend is None:
        return monitors
    try:
        res = subprocess.run(
            backend.base_cmd + ["--list-monitors"],
            capture_output=True,
            text=True,
            timeout=1.8,
            check=False,
        )
        if res.returncode == 0:
            for line in res.stdout.splitlines():
                if "|" in line:
                    name, dim = line.split("|", 1)
                    n, d = name.strip(), dim.strip()
                    if n:
                        monitors.append((n, d))
    except (OSError, subprocess.TimeoutExpired):
        pass
    return monitors


def match_primary_monitor(
    monitors: list[tuple[str, str]],
    primary_name: str | None,
    primary_res: str | None,
) -> str | None:
    """Match an X11 primary screen hint to the exact GSR monitor identifier."""
    if not monitors:
        return None
    if len(monitors) == 1:
        return monitors[0][0]

    norm_p = _normalize_connector_name(primary_name)
    if norm_p:
        for m_name, _dim in monitors:
            if _normalize_connector_name(m_name) == norm_p:
                return m_name

    if primary_res:
        res_matches = [m_name for m_name, m_dim in monitors if primary_res in m_dim]
        if len(res_matches) == 1:
            return res_matches[0]
    return None


def resolve_capture_target(
    cfg: ClipsConfig,
    backend: GsrBackend,
    gsr_monitors: list[tuple[str, str]] | None = None,
    primary_hint: tuple[str | None, str | None] | None = None,
) -> str:
    """Choose best capture source universally for Wayland/X11/native/Flatpak."""
    wayland = is_wayland_session()
    req = (cfg.capture_target or "auto").strip()

    if req not in ("auto", "portal"):
        return req
    if not wayland:
        # On X11, portal screencast is Wayland-only; auto picks the primary monitor cleanly.
        mons = list_gsr_monitors(backend) if gsr_monitors is None else gsr_monitors
        p_name, p_res = get_primary_x11_hint() if primary_hint is None else primary_hint
        primary_mon = match_primary_monitor(mons, p_name, p_res)
        return primary_mon or "screen"
    if req == "portal" or backend.is_user_flatpak:
        return "portal"
    return "screen"


def has_saved_portal_session() -> bool:
    """Return True if a reusable XDG Portal screen-share token exists on disk."""
    try:
        return PORTAL_TOKEN_PATH.exists() and PORTAL_TOKEN_PATH.stat().st_size > 0
    except OSError:
        return False


_VIRTUAL_AUDIO_MONITOR_HINTS = (
    "antidrift_eq",
    "easyeffects",
    "pulseeffects",
    "jamesdsp",
    "echo-cancel",
    "echo_cancel",
    "combine",
    "loopback",
    "virtual",
    "null",
    "remap",
    "ladspa",
    "rnnoise",
    "deepfilter",
    "filter-chain",
    "simultaneous",
    "dummy",
)


def is_virtual_audio_monitor(source_name: str) -> bool:
    """Return True if a .monitor source belongs to a virtual/DSP sink that causes echo."""
    low = (source_name or "").strip().lower()
    return any(hint in low for hint in _VIRTUAL_AUDIO_MONITOR_HINTS)


def list_desktop_audio_monitors(backend: GsrBackend | None = None) -> list[str]:
    """Return non-virtual PipeWire/PulseAudio monitor sources (avoids DSP/loopback echo)."""
    all_hw_monitors: list[str] = []
    active_hw_monitors: list[str] = []
    if shutil.which("pactl"):
        try:
            res = subprocess.run(
                ["pactl", "list", "short", "sources"],
                capture_output=True,
                text=True,
                timeout=1.5,
                check=False,
            )
            if res.returncode == 0:
                for line in res.stdout.splitlines():
                    cols = line.split("\t")
                    if len(cols) >= 2:
                        name = cols[1].strip()
                        state = cols[-1].strip().upper() if len(cols) >= 5 else ""
                        if (
                            name.endswith(".monitor")
                            and not is_virtual_audio_monitor(name)
                            and name not in all_hw_monitors
                        ):
                            all_hw_monitors.append(name)
                            if state == "RUNNING" and name not in active_hw_monitors:
                                active_hw_monitors.append(name)
                if active_hw_monitors:
                    return active_hw_monitors
                if all_hw_monitors:
                    return all_hw_monitors
        except (OSError, subprocess.TimeoutExpired):
            pass

    if backend is not None:
        try:
            res = subprocess.run(
                backend.base_cmd + ["--list-audio-devices"],
                capture_output=True,
                text=True,
                timeout=2.0,
                check=False,
            )
            if res.returncode == 0:
                for line in res.stdout.splitlines():
                    if "|" in line:
                        dev_id, _desc = line.split("|", 1)
                        dev_id = dev_id.strip()
                        if (
                            dev_id.endswith(".monitor")
                            and not is_virtual_audio_monitor(dev_id)
                            and dev_id not in all_hw_monitors
                        ):
                            all_hw_monitors.append(dev_id)
        except (OSError, subprocess.TimeoutExpired):
            pass
    return all_hw_monitors


def _format_audio_arg(source: str) -> str:
    if source in ("default_output", "default_input") or source.startswith(
        ("device:", "app:", "app-inverse:")
    ):
        return source
    return f"device:{source}"


def build_gsr_args(
    cfg: ClipsConfig,
    backend: GsrBackend,
    socket_path: Path = GSR_SOCKET_PATH,
    token_path: Path = PORTAL_TOKEN_PATH,
    desktop_monitors: list[str] | None = None,
) -> tuple[str, list[str]]:
    """Build GPU Screen Recorder CLI arguments for RAM instant-replay buffer."""
    clean = cfg.clamped()
    target = resolve_capture_target(clean, backend)

    args: list[str] = list(backend.base_cmd) + ["-w", target]
    if target == "portal":
        args.extend(
            [
                "-restore-portal-session",
                "yes",
                "-portal-session-token-filepath",
                str(token_path),
            ]
        )
    elif target == "focused":
        _, p_res = get_primary_x11_hint()
        args.extend(["-s", p_res or "1920x1080"])

    args.extend(
        [
            "-f",
            str(clean.fps),
            "-c",
            "mp4",
            "-k",
            clean.codec,
            "-q",
            clean.quality,
            "-ac",
            "aac",
            "-r",
            str(clean.replay_seconds),
            "-replay-storage",
            "ram",
            "-restart-replay-on-save",
            "no",
            "-o",
            clean.output_dir,
            "-ipc",
            str(socket_path),
        ]
    )

    audio_parts: list[str] = []
    if clean.record_desktop_audio:
        if clean.desktop_audio_source == "all_outputs":
            mons = (
                list_desktop_audio_monitors(backend)
                if desktop_monitors is None
                else desktop_monitors
            )
            if mons:
                for mon in mons:
                    formatted = _format_audio_arg(mon)
                    if formatted not in audio_parts:
                        audio_parts.append(formatted)
            else:
                audio_parts.append("default_output")
        else:
            audio_parts.append(_format_audio_arg(clean.desktop_audio_source))
    if clean.record_mic_audio:
        audio_parts.append(_format_audio_arg(clean.mic_audio_source))
    if audio_parts:
        args.extend(["-a", "|".join(audio_parts)])

    program = args[0]
    return program, args[1:]


def list_monitors_and_audio(
    backend: GsrBackend | None,
) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """Return (capture_targets, audio_sources) pairs of (value, label)."""
    wayland = is_wayland_session()
    if wayland:
        targets: list[tuple[str, str]] = [
            ("auto", "Automático (recomendado)"),
            ("portal", "Selector de pantalla Wayland (Portal)"),
            ("screen", "Pantalla principal directa (KMS)"),
        ]
    else:
        targets = [
            ("auto", "Automático (pantalla principal)"),
            ("focused", "Ventana / juego activo en primer plano (X11)"),
            ("screen", "Primer monitor detectado (X11/KMS)"),
        ]
    audio_sources: list[tuple[str, str]] = [
        ("default_output", "Salida predeterminada del PC (recomendado · sin eco)"),
        ("all_outputs", "Todas las salidas físicas (solo si usas 2 DACs)"),
    ]

    mons = list_gsr_monitors(backend)
    p_name, p_res = get_primary_x11_hint() if not wayland else (None, None)
    primary_mon = match_primary_monitor(mons, p_name, p_res) if not wayland else None
    for m_name, m_dim in mons:
        tag = " ★ Principal" if primary_mon == m_name else ""
        targets.append((m_name, f"Monitor {m_name} ({m_dim}){tag}"))

    if backend is not None:
        try:
            res = subprocess.run(
                backend.base_cmd + ["--list-audio-devices"],
                capture_output=True,
                text=True,
                timeout=2.0,
                check=False,
            )
            if res.returncode == 0:
                for line in res.stdout.splitlines():
                    if "|" not in line:
                        continue
                    dev_id, desc = line.split("|", 1)
                    dev_id = dev_id.strip()
                    if (
                        dev_id.endswith(".monitor")
                        and not is_virtual_audio_monitor(dev_id)
                    ):
                        clean_desc = desc.strip().removeprefix("Monitor of ")
                        audio_sources.append((dev_id, clean_desc))
                return targets, audio_sources
        except (OSError, subprocess.TimeoutExpired):
            pass

    for mon in list_desktop_audio_monitors(None):
        audio_sources.append((mon, mon))

    return targets, audio_sources


def ensure_notifications_not_inhibited() -> None:
    """Prevent KDE Plasma from auto-enabling Do Not Disturb during screen capture."""
    for read_cmd, write_cmd in (
        ("kreadconfig6", "kwriteconfig6"),
        ("kreadconfig5", "kwriteconfig5"),
    ):
        if shutil.which(write_cmd):
            try:
                cur = "true"
                if shutil.which(read_cmd):
                    res = subprocess.run(
                        [
                            read_cmd,
                            "--file",
                            "plasmanotifyrc",
                            "--group",
                            "DoNotDisturb",
                            "--key",
                            "WhenScreenSharing",
                            "--default",
                            "true",
                        ],
                        capture_output=True,
                        text=True,
                        timeout=1.0,
                        check=False,
                    )
                    cur = res.stdout.strip().lower()
                if cur != "false":
                    subprocess.run(
                        [
                            write_cmd,
                            "--file",
                            "plasmanotifyrc",
                            "--group",
                            "DoNotDisturb",
                            "--key",
                            "WhenScreenSharing",
                            "--type",
                            "bool",
                            "--notify",
                            "false",
                        ],
                        capture_output=True,
                        timeout=1.5,
                        check=False,
                    )
            except (OSError, subprocess.TimeoutExpired):
                pass
            break


def _cleanup_stale_gsr(backend: GsrBackend | None) -> None:
    """Terminate any orphaned GPU Screen Recorder instances bound to our socket/sandbox."""
    if GSR_SOCKET_PATH.exists():
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
                sock.settimeout(0.6)
                sock.connect(str(GSR_SOCKET_PATH))
                sock.sendall(b'{"id":9998,"name":"stop"}\n')
                sock.recv(1024)
        except OSError:
            pass

    if backend is not None and backend.kind.startswith("flatpak"):
        subprocess.run(
            ["flatpak", "kill", FLATPAK_ID],
            capture_output=True,
            timeout=2.0,
            check=False,
        )

    if shutil.which("pkill"):
        subprocess.run(
            ["pkill", "-f", f"gpu-screen-recorder.*{GSR_SOCKET_PATH}"],
            capture_output=True,
            timeout=1.5,
            check=False,
        )

    if GSR_SOCKET_PATH.exists():
        try:
            GSR_SOCKET_PATH.unlink()
        except OSError:
            pass




class HeadlessClipRecorder:
    """Pure-Python GPU Screen Recorder background supervisor and JSON-IPC client."""

    def __init__(
        self,
        config: ClipsConfig,
        on_status_changed: Callable[[str, str], None] | None = None,
        on_clip_saved: Callable[[str], None] | None = None,
        on_save_failed: Callable[[str], None] | None = None,
        on_log_line: Callable[[str], None] | None = None,
    ) -> None:
        self._lock = threading.Lock()
        self._config = config.copy()
        self._backend: GsrBackend | None = None
        self._proc: subprocess.Popen[bytes] | None = None
        self._reader_thread: threading.Thread | None = None
        self._poll_thread: threading.Thread | None = None
        self._restart_timer: threading.Timer | None = None
        self._force_kill_timer: threading.Timer | None = None

        self._on_status_changed = on_status_changed
        self._on_clip_saved = on_clip_saved
        self._on_save_failed = on_save_failed
        self._on_log_line = on_log_line

        self._active_buffer_seconds = config.replay_seconds
        self._active_target = "screen"
        self._stream_confirmed = False
        self._stop_requested = False
        self._pending_restart = False
        self._last_error_line = ""
        self._ipc_seq = 1
        self._started_at = 0.0
        self._gen = 0

    def _emit_status(self, state: str, msg: str) -> None:
        if self._on_status_changed is not None:
            self._on_status_changed(state, msg)

    def _emit_saved(self, path: str) -> None:
        if self._on_clip_saved is not None:
            self._on_clip_saved(path)

    def _emit_save_failed(self, msg: str) -> None:
        if self._on_save_failed is not None:
            self._on_save_failed(msg)

    def _emit_log(self, line: str) -> None:
        if self._on_log_line is not None:
            self._on_log_line(line)

    def is_running(self) -> bool:
        proc = self._proc
        return proc is not None and proc.poll() is None

    def is_recording_ready(self) -> bool:
        return self.is_running() and GSR_SOCKET_PATH.exists() and self._stream_confirmed

    def update_config(self, config: ClipsConfig, restart_if_running: bool = False) -> None:
        """Store updated config and debounce non-blocking restart if needed."""
        with self._lock:
            self._config = config.copy()
            should_restart = restart_if_running and (self.is_running() or self._pending_restart)
            if self._restart_timer is not None:
                self._restart_timer.cancel()
                self._restart_timer = None
            if should_restart:
                self._restart_timer = threading.Timer(0.45, self._execute_debounced_restart)
                self._restart_timer.daemon = True
                self._restart_timer.start()

    def _cancel_timers(self) -> None:
        with self._lock:
            if self._restart_timer is not None:
                self._restart_timer.cancel()
                self._restart_timer = None
            if self._force_kill_timer is not None:
                self._force_kill_timer.cancel()
                self._force_kill_timer = None

    def _execute_debounced_restart(self) -> None:
        if self.is_running():
            self._pending_restart = True
            self.stop_buffer(wait=False)
        else:
            self.start_buffer()

    def reset_portal_session(self, start_after: bool = True) -> None:
        """Clear saved portal token so KDE/Wayland re-opens the screen/window selector."""
        try:
            PORTAL_TOKEN_PATH.unlink(missing_ok=True)
        except OSError:
            pass
        self._cancel_timers()
        if self.is_running():
            self._pending_restart = start_after
            self.stop_buffer(wait=False)
        elif start_after:
            self.start_buffer()

    def start_buffer(self) -> None:
        """Start background instant-replay capture using GPU Screen Recorder."""
        self._cancel_timers()
        self._pending_restart = False
        if self.is_running():
            return
        backend = detect_gsr_backend()
        if backend is None:
            self._emit_status(
                "error",
                "Falta GPU Screen Recorder. Instálalo con el botón de abajo o ./install.sh.",
            )
            return

        with self._lock:
            cfg = self._config.copy()

        self._backend = backend
        ensure_notifications_not_inhibited()
        _cleanup_stale_gsr(backend)
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        Path(cfg.output_dir).mkdir(parents=True, exist_ok=True)

        program, args = build_gsr_args(cfg, backend)
        self._active_buffer_seconds = cfg.replay_seconds
        self._active_target = resolve_capture_target(cfg, backend)
        self._stream_confirmed = False
        self._stop_requested = False
        self._last_error_line = ""
        self._started_at = time.monotonic()

        self._emit_log(f"$ {program} {' '.join(args)}")
        if self._active_target == "portal" and not has_saved_portal_session():
            self._emit_status(
                "starting",
                "Elige la pantalla o ventana en el diálogo del sistema...",
            )
        else:
            self._emit_status("starting", "Iniciando búfer de clips...")

        try:
            proc = subprocess.Popen(
                [program] + args,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
            )
        except OSError as exc:
            self._emit_status("error", str(exc))
            return

        self._gen += 1
        gen = self._gen
        self._proc = proc
        self._reader_thread = threading.Thread(
            target=self._read_process_loop,
            args=(proc, gen),
            name="gsr-reader",
            daemon=True,
        )
        self._reader_thread.start()
        self._poll_thread = threading.Thread(
            target=self._poll_socket_loop,
            args=(proc, gen),
            name="gsr-sockpoll",
            daemon=True,
        )
        self._poll_thread.start()

    def stop_buffer(self, wait: bool = False) -> None:
        """Gracefully stop GPU Screen Recorder replay buffer."""
        self._cancel_timers()
        proc = self._proc
        if not self.is_running() or proc is None:
            if self._backend is not None:
                _cleanup_stale_gsr(self._backend)
            self._emit_status("stopped", "Grabación detenida")
            return

        self._stop_requested = True
        sent_ipc = False
        if GSR_SOCKET_PATH.exists():
            try:
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
                    sock.settimeout(0.8)
                    sock.connect(str(GSR_SOCKET_PATH))
                    sock.sendall(b'{"id":9999,"name":"stop"}\n')
                    sent_ipc = True
            except OSError:
                pass

        if not sent_ipc:
            if self._backend is not None and self._backend.kind.startswith("flatpak"):
                subprocess.Popen(
                    ["flatpak", "kill", FLATPAK_ID],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            else:
                try:
                    proc.terminate()
                except OSError:
                    pass

        if wait:
            try:
                proc.wait(timeout=1.8)
            except subprocess.TimeoutExpired:
                self._force_kill_process(proc)
                try:
                    proc.wait(timeout=0.8)
                except subprocess.TimeoutExpired:
                    pass
        else:
            with self._lock:
                self._force_kill_timer = threading.Timer(
                    1.5, lambda: self._force_kill_process(proc)
                )
                self._force_kill_timer.daemon = True
                self._force_kill_timer.start()

    def _force_kill_process(self, proc: subprocess.Popen[bytes] | None = None) -> None:
        target = proc or self._proc
        if target is None or target.poll() is not None:
            return
        if self._backend is not None and self._backend.kind.startswith("flatpak"):
            subprocess.Popen(
                ["flatpak", "kill", FLATPAK_ID],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        try:
            target.kill()
        except OSError:
            pass

    def save_replay(self, seconds: int | None = None) -> None:
        """Request instant replay save over Unix IPC without blocking caller."""
        if not self.is_running():
            self._emit_save_failed(
                "El Replay está apagado. Pulsa 'Activar Replay' arriba para empezar a grabar."
            )
            return
        if not GSR_SOCKET_PATH.exists():
            self._emit_save_failed(
                "El grabador sigue iniciando (o esperando que elijas pantalla)."
            )
            return
        with self._lock:
            out_dir = str(self._config.output_dir)
        if self._backend is not None and self._backend.is_user_flatpak and out_dir.startswith("/tmp"):
            self._emit_save_failed(
                "Flatpak no comparte /tmp con el sistema. Elige una carpeta dentro de tu /home (ej. Videos/AntiDrift-Clips)."
            )
            return

        req_sec = (
            min(self._active_buffer_seconds, max(2, int(seconds)))
            if seconds is not None
            else self._active_buffer_seconds
        )
        self._ipc_seq += 1
        req_id = self._ipc_seq
        payload = (
            json.dumps({"id": req_id, "name": "save-replay", "data": {"seconds": req_sec}}).encode(
                "utf-8"
            )
            + b"\n"
        )

        def _worker() -> None:
            try:
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
                    sock.settimeout(25.0)
                    sock.connect(str(GSR_SOCKET_PATH))
                    sock.sendall(payload)
                    chunks: list[bytes] = []
                    while True:
                        data = sock.recv(4096)
                        if not data:
                            break
                        chunks.append(data)
                        if b"\n" in data:
                            break
                    raw_reply = b"".join(chunks).decode("utf-8", errors="replace").strip()
                    if not raw_reply:
                        self._emit_save_failed(
                            "GPU Screen Recorder no devolvió respuesta al guardar."
                        )
                        return
                    reply = json.loads(raw_reply.splitlines()[0])
                    if reply.get("result") == "ok" and reply.get("data"):
                        saved_path = str(reply["data"])
                        if Path(saved_path).exists():
                            self._emit_saved(saved_path)
                        else:
                            self._emit_save_failed(
                                f"El grabador respondió ok, pero no aparece el archivo en disco: {saved_path}"
                            )
                    else:
                        self._emit_save_failed(
                            str(reply.get("data") or "No se pudo guardar el clip.")
                        )
            except (OSError, ValueError, json.JSONDecodeError) as exc:
                self._emit_save_failed(f"Error al comunicar con el grabador: {exc}")

        threading.Thread(target=_worker, name="gsr-save", daemon=True).start()

    def _poll_socket_loop(self, proc: subprocess.Popen[bytes], gen: int) -> None:
        while proc.poll() is None and self._gen == gen and not self._stream_confirmed:
            if GSR_SOCKET_PATH.exists():
                elapsed = time.monotonic() - self._started_at
                if self._stream_confirmed or (self._active_target != "portal" and elapsed >= 1.2):
                    self._stream_confirmed = True
                    self._emit_status(
                        "recording",
                        f"Grabando últimos {self._active_buffer_seconds} s en RAM",
                    )
                    return
            time.sleep(0.2)

    def _read_process_loop(self, proc: subprocess.Popen[bytes], gen: int) -> None:
        try:
            assert proc.stdout is not None
            while True:
                raw_line = proc.stdout.readline()
                if not raw_line:
                    if proc.poll() is not None:
                        break
                    continue
                clean = raw_line.decode("utf-8", errors="replace").strip()
                if not clean:
                    continue
                self._emit_log(clean)
                low = clean.lower()
                if "pipewire negotiation finished" in low or "update fps:" in low:
                    if not self._stream_confirmed:
                        self._stream_confirmed = True
                        self._emit_status(
                            "recording",
                            f"Grabando últimos {self._active_buffer_seconds} s en RAM",
                        )
                elif "selectsources" in low and not self._stream_confirmed:
                    self._emit_status(
                        "starting",
                        "Esperando selección de pantalla o ventana en el sistema...",
                    )
                elif (
                    "error" in low
                    or "failed" in low
                    or "canceled" in low
                    or "cancelled" in low
                ):
                    self._last_error_line = clean
        finally:
            if proc.stdout is not None:
                try:
                    proc.stdout.close()
                except OSError:
                    pass
            exit_code = proc.wait()

        if self._gen != gen:
            return
        self._cancel_timers()
        self._proc = None
        self._stream_confirmed = False
        if GSR_SOCKET_PATH.exists():
            try:
                GSR_SOCKET_PATH.unlink()
            except OSError:
                pass

        if self._pending_restart:
            self._pending_restart = False
            self.start_buffer()
            return

        if exit_code == 0 or self._stop_requested:
            self._stop_requested = False
            self._emit_status("stopped", "Grabación detenida")
            return

        err_low = self._last_error_line.lower()
        if "cancel" in err_low or ("portal" in err_low and not has_saved_portal_session()):
            msg = "Selección de pantalla cancelada. Pulsa 'Elegir pantalla...' o 'Activar Replay'."
        elif self._last_error_line:
            msg = f"Grabador se detuvo: {self._last_error_line}"
        else:
            msg = f"El grabador terminó (código {exit_code}). Prueba 'Elegir pantalla...' o revisa Opciones."
        self._emit_status("error", msg)
