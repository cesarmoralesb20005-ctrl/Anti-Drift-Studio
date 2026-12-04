"""IPC client and protocol helpers for communicating with antidrift-clips.service and the GUI."""

from __future__ import annotations

import json
import socket
from pathlib import Path
from typing import Any

CLIPS_DAEMON_SOCKET = Path.home() / ".cache" / "antidrift-studio" / "clips_daemon.sock"
GUI_CTL_SOCKET = Path.home() / ".cache" / "antidrift-studio" / "gui_ctl.sock"


def send_daemon_command(
    cmd: str,
    socket_path: Path = CLIPS_DAEMON_SOCKET,
    timeout: float = 1.0,
    **kwargs: Any,
) -> dict[str, Any] | None:
    """Send a single-line JSON command to clips_daemon.sock and parse the JSON reply."""
    if not socket_path.exists():
        return None
    payload: dict[str, Any] = {"cmd": cmd}
    payload.update(kwargs)
    try:
        raw = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout)
            sock.connect(str(socket_path))
            sock.sendall(raw)
            chunks: list[bytes] = []
            while True:
                data = sock.recv(65536)
                if not data:
                    break
                chunks.append(data)
                if b"\n" in data:
                    break
        reply_text = b"".join(chunks).decode("utf-8", errors="replace").strip()
        if not reply_text:
            return None
        return json.loads(reply_text.splitlines()[0])
    except (OSError, ValueError, json.JSONDecodeError):
        return None


def query_daemon_state(
    socket_path: Path = CLIPS_DAEMON_SOCKET,
    log_since: int = 0,
    timeout: float = 0.6,
) -> dict[str, Any] | None:
    """Query current live state from the background clips daemon."""
    reply = send_daemon_command(
        "get_state",
        socket_path=socket_path,
        timeout=timeout,
        log_since=int(log_since),
    )
    if reply and reply.get("ok"):
        return reply.get("state") or reply
    return None


def is_clips_daemon_reachable(
    socket_path: Path = CLIPS_DAEMON_SOCKET,
    timeout: float = 0.35,
) -> bool:
    """Return True if the clips daemon IPC socket responds to ping."""
    reply = send_daemon_command("ping", socket_path=socket_path, timeout=timeout)
    return bool(reply and reply.get("ok"))


def send_gui_open_clip(
    clip_path: str = "",
    activation_token: str = "",
    socket_path: Path = GUI_CTL_SOCKET,
    timeout: float = 0.8,
) -> bool:
    """Ask a running Anti-Drift Studio GUI window to focus Clips and select `clip_path`."""
    reply = send_daemon_command(
        "open_clip",
        socket_path=socket_path,
        timeout=timeout,
        clip_path=clip_path,
        activation_token=activation_token,
    )
    return bool(reply and reply.get("ok"))
