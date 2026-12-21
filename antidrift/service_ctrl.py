"""Systemd user service and environment controls for xbox-antidrift."""

from __future__ import annotations

import os
import shlex
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from .config import ENV_CONFIG_PATH

SERVICE_NAME = "xbox-antidrift.service"
EQ_SERVICE_NAME = "antidrift-eq.service"
MIC_SERVICE_NAME = "antidrift-mic.service"
CLIPS_SERVICE_NAME = "antidrift-clips.service"
STUDIO_SERVICES: tuple[tuple[str, str], ...] = (
    (SERVICE_NAME, "Mando Anti-Drift"),
    (EQ_SERVICE_NAME, "Audio EQ / Surround"),
    (MIC_SERVICE_NAME, "Micrófono V8S"),
    (CLIPS_SERVICE_NAME, "Clips, Atajos y Voz"),
)
APP_AUTOSTART_DESKTOP_NAME = "xbox-antidrift-gui.desktop"
PROJECT_ROOT = Path(__file__).resolve().parent.parent


@dataclass
class ServiceStatus:
    """Snapshot of the xbox-antidrift systemd user unit."""

    active: bool
    state: str
    enabled: bool
    pid: int | None
    summary: str


def _run_cmd(args: list[str], timeout: float = 4.0) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, "", str(exc)


def get_service_status(service_name: str = SERVICE_NAME) -> ServiceStatus:
    """Query systemd --user for active state, enablement, and main PID."""
    rc, out, err = _run_cmd(
        [
            "systemctl",
            "--user",
            "show",
            service_name,
            "--property=ActiveState,SubState,UnitFileState,MainPID,LoadState",
        ]
    )
    if rc != 0:
        return ServiceStatus(
            active=False,
            state="error",
            enabled=False,
            pid=None,
            summary=err or "No se pudo consultar systemd --user",
        )

    props: dict[str, str] = {}
    for line in out.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            props[k.strip()] = v.strip()

    load_state = props.get("LoadState", "unknown")
    active_state = props.get("ActiveState", "unknown")
    sub_state = props.get("SubState", "")
    unit_file_state = props.get("UnitFileState", "disabled")
    pid_val = int(props.get("MainPID", "0") or 0)
    pid = pid_val if pid_val > 0 else None

    if load_state == "not-found":
        return ServiceStatus(
            active=False,
            state="not-found",
            enabled=False,
            pid=None,
            summary=f"{service_name} no encontrada",
        )

    active = active_state == "active"
    enabled = unit_file_state in {"enabled", "enabled-runtime", "static"}
    summary = f"{active_state} ({sub_state})" if sub_state else active_state
    return ServiceStatus(
        active=active,
        state=active_state,
        enabled=enabled,
        pid=pid,
        summary=summary,
    )


def run_service_action(
    action: str, service_name: str = SERVICE_NAME
) -> tuple[bool, str]:
    """Execute a lifecycle action against xbox-antidrift.service."""
    if service_name == SERVICE_NAME and action in {"start", "restart", "enable"}:
        daemon_bin = Path.home() / ".local" / "bin" / "xbox-antidrift"
        if daemon_bin.exists() and get_service_status(SERVICE_NAME).state == "not-found":
            ensure_antidrift_systemd_unit(daemon_bin=daemon_bin, daemon_reload=True, enable=True)

    if action in {"start", "stop", "restart", "enable", "disable"}:
        cmd = ["systemctl", "--user", action, service_name]
    elif action == "reload_hup":
        cmd = ["systemctl", "--user", "kill", "-s", "HUP", service_name]
    else:
        return False, f"Acción no soportada: {action}"

    rc, out, err = _run_cmd(cmd, timeout=8.0)
    if rc == 0:
        return True, out or f"Acción '{action}' ejecutada correctamente."
    return False, err or out or f"Error al ejecutar '{action}' (código {rc})."


def get_service_logs(lines: int = 35, service_name: str = SERVICE_NAME) -> str:
    """Return recent journald output for the anti-drift user unit."""
    rc, out, err = _run_cmd(
        [
            "journalctl",
            "--user",
            "-u",
            service_name,
            "-n",
            str(lines),
            "--no-pager",
            "-o",
            "short-iso",
        ]
    )
    if rc == 0 and out:
        return out
    return err or "Sin registros recientes en journalctl."


def _parse_env_vars(text: str) -> dict[str, list[str]]:
    parsed: dict[str, list[str]] = {}
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        parsed[k.strip()] = [t.strip() for t in v.split(",") if t.strip()]
    return parsed


def check_sdl_ignore_env(
    vid_pid: str | None = None,
    env_path: Path | None = None,
) -> tuple[bool, str]:
    """Check whether SDL_GAMECONTROLLER_IGNORE_DEVICES (and hidraw filter) hides the physical pad."""
    target = env_path or ENV_CONFIG_PATH
    if not target.exists():
        return (
            False,
            f"No configurado ({target}); algunos juegos podrían ver 2 o 3 mandos.",
        )
    content = target.read_text(encoding="utf-8", errors="replace").strip()
    vars_map = _parse_env_vars(content)
    sdl_tokens = {t.upper() for t in vars_map.get("SDL_GAMECONTROLLER_IGNORE_DEVICES", ())}
    hidraw_tokens = {t.upper() for t in vars_map.get("PROTON_DISABLE_HIDRAW", ())}
    if vid_pid and ":" in vid_pid:
        vid, pid = vid_pid.split(":", 1)
        token = f"0X{vid.upper()}/0X{pid.upper()}"
        if token not in sdl_tokens:
            return (
                False,
                f"Falta agregar tu mando actual ({token}) al filtro SDL.",
            )
        if token not in hidraw_tokens and "1" not in hidraw_tokens:
            return (
                False,
                f"Falta agregar {token} a PROTON_DISABLE_HIDRAW para evitar doble/triple mando en Proton.",
            )
        return True, content
    if sdl_tokens:
        return True, content
    return False, f"Archivo sin regla SDL: {content}"


def ensure_sdl_ignore_device(
    vid_pid: str | None,
    env_path: Path | None = None,
) -> tuple[bool, str]:
    """Add active controller VID:PID to SDL_GAMECONTROLLER_IGNORE_DEVICES and PROTON_DISABLE_HIDRAW."""
    if not vid_pid or ":" not in vid_pid:
        return False, "Conecta primero un mando físico para detectar su ID USB/Bluetooth."
    vid, pid = vid_pid.split(":", 1)
    token = f"0x{vid.upper()}/0x{pid.upper()}"

    target = env_path or ENV_CONFIG_PATH
    vars_map = (
        _parse_env_vars(target.read_text(encoding="utf-8", errors="replace"))
        if target.exists()
        else {}
    )
    sdl_tokens = list(vars_map.get("SDL_GAMECONTROLLER_IGNORE_DEVICES", ()))
    if token.upper() not in {t.upper() for t in sdl_tokens}:
        sdl_tokens.append(token)

    hidraw_tokens = list(vars_map.get("PROTON_DISABLE_HIDRAW", ()))
    for t in sdl_tokens:
        if t.upper() not in {h.upper() for h in hidraw_tokens}:
            hidraw_tokens.append(t)

    sdl_val = ",".join(sdl_tokens)
    hidraw_val = ",".join(hidraw_tokens)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        f"SDL_GAMECONTROLLER_IGNORE_DEVICES={sdl_val}\n"
        f"PROTON_DISABLE_HIDRAW={hidraw_val}\n",
        encoding="utf-8",
    )

    if env_path is None:
        # Refresh systemd user environment when modifying real user config so
        # newly launched games/launchers inherit both filters without full logout.
        try:
            subprocess.run(
                [
                    "systemctl",
                    "--user",
                    "set-environment",
                    f"SDL_GAMECONTROLLER_IGNORE_DEVICES={sdl_val}",
                    f"PROTON_DISABLE_HIDRAW={hidraw_val}",
                ],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
        except OSError:
            pass

    return (
        True,
        f"Filtro actualizado con {token} (SDL + PROTON_DISABLE_HIDRAW). Reinicia el juego/launcher si ya estaba abierto.",
    )


def check_uinput_access() -> tuple[bool, str]:
    """Check whether /dev/uinput exists and is writable by current user."""
    if not os.path.exists("/dev/uinput"):
        return False, "No existe /dev/uinput (falta cargar el módulo kernel uinput: sudo modprobe uinput)."
    if os.access("/dev/uinput", os.W_OK):
        return True, "Permiso correcto en /dev/uinput."
    return False, "Sin permiso de escritura en /dev/uinput (ejecuta install.sh para regla udev)."


def get_app_autostart_path() -> Path:
    """Return XDG autostart .desktop path for launching Anti-Drift Studio on login."""
    xdg_cfg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg_cfg) if xdg_cfg else (Path.home() / ".config")
    return base / "autostart" / APP_AUTOSTART_DESKTOP_NAME


def is_app_autostart_enabled(autostart_path: Path | None = None) -> bool:
    """Return True if Anti-Drift Studio desktop autostart entry exists and is enabled."""
    path = autostart_path or get_app_autostart_path()
    if not path.exists():
        return False
    try:
        lines = {
            line.strip().lower()
            for line in path.read_text(encoding="utf-8", errors="replace").splitlines()
        }
        if "hidden=true" in lines or "x-gnome-autostart-enabled=false" in lines:
            return False
        return True
    except OSError:
        return False


def set_app_autostart(
    enabled: bool,
    project_root: Path | None = None,
    autostart_path: Path | None = None,
    minimized: bool = False,
) -> tuple[bool, str]:
    """Enable or disable launching Anti-Drift Studio GUI automatically at PC login."""
    path = autostart_path or get_app_autostart_path()
    if not enabled:
        try:
            path.unlink(missing_ok=True)
            return True, "Inicio automático del programa desactivado."
        except OSError as exc:
            return False, f"No se pudo desactivar el inicio automático: {exc}"

    root = project_root or PROJECT_ROOT
    run_sh = root / "run.sh"
    if run_sh.exists():
        exec_cmd = shlex.quote(str(run_sh))
    else:
        exec_cmd = f"{shlex.quote(sys.executable)} {shlex.quote(str(root / 'app.py'))}"
    if minimized:
        exec_cmd = f"{exec_cmd} --minimized"

    desktop_content = (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Version=1.0\n"
        "Name=Anti-Drift Studio\n"
        "Comment=Calibración universal, macros, baja latencia y clips por voz\n"
        f"Exec={exec_cmd}\n"
        "Icon=antidrift-studio\n"
        "Terminal=false\n"
        "Categories=Utility;Game;Settings;\n"
        "X-GNOME-Autostart-enabled=true\n"
    )
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(desktop_content, encoding="utf-8")
        return True, "Anti-Drift Studio se abrirá automáticamente al encender el PC."
    except OSError as exc:
        return False, f"No se pudo guardar el inicio automático: {exc}"


def get_systemd_user_dir() -> Path:
    """Return user systemd unit directory (`~/.config/systemd/user`)."""
    xdg_cfg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg_cfg) if xdg_cfg else (Path.home() / ".config")
    return base / "systemd" / "user"


def import_gui_session_env_to_systemd() -> None:
    """Import active Wayland/X11/DBus display env vars into systemd --user if present."""
    keys = [
        k
        for k in (
            "DISPLAY",
            "WAYLAND_DISPLAY",
            "XDG_SESSION_TYPE",
            "XDG_CURRENT_DESKTOP",
            "XDG_RUNTIME_DIR",
            "DBUS_SESSION_BUS_ADDRESS",
        )
        if os.environ.get(k)
    ]
    if keys:
        _run_cmd(["systemctl", "--user", "import-environment", *keys], timeout=3.0)


def _ensure_systemd_unit(
    unit_name: str,
    content: str,
    unit_dir: Path | None = None,
    daemon_reload: bool = True,
    enable: bool = True,
) -> Path:
    target_dir = unit_dir or get_systemd_user_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    unit_path = target_dir / unit_name
    changed = (not unit_path.exists()) or (
        unit_path.read_text(encoding="utf-8", errors="replace") != content
    )
    if changed:
        unit_path.write_text(content, encoding="utf-8")
        if daemon_reload:
            _run_cmd(["systemctl", "--user", "daemon-reload"], timeout=5.0)
    if enable:
        st = get_service_status(unit_name)
        if not st.enabled:
            _run_cmd(["systemctl", "--user", "enable", unit_name], timeout=5.0)
    return unit_path


def build_antidrift_service_unit(daemon_bin: Path | None = None) -> str:
    """Return systemd --user unit text for xbox-antidrift.service."""
    bin_path = daemon_bin or (Path.home() / ".local" / "bin" / "xbox-antidrift")
    return (
        "[Unit]\n"
        "Description=Xbox One / Series X|S Universal Anti-Drift Virtual Controller\n"
        "After=default.target\n"
        "\n"
        "[Service]\n"
        "Type=simple\n"
        f"ExecStart={shlex.quote(str(bin_path))}\n"
        "Restart=always\n"
        "RestartSec=2\n"
        "\n"
        "[Install]\n"
        "WantedBy=default.target\n"
    )


def ensure_antidrift_systemd_unit(
    daemon_bin: Path | None = None,
    unit_dir: Path | None = None,
    daemon_reload: bool = True,
    enable: bool = True,
) -> Path:
    """Write xbox-antidrift.service unit file and optionally reload/enable systemd --user."""
    return _ensure_systemd_unit(
        SERVICE_NAME,
        build_antidrift_service_unit(daemon_bin=daemon_bin),
        unit_dir=unit_dir,
        daemon_reload=daemon_reload,
        enable=enable,
    )


def build_clips_service_unit(
    project_root: Path | None = None,
    python_bin: Path | None = None,
) -> str:
    """Return systemd --user unit text for antidrift-clips.service."""
    root = project_root or PROJECT_ROOT
    if python_bin is None:
        venv_py = root / ".venv" / "bin" / "python"
        python_bin = venv_py if venv_py.exists() else Path(sys.executable)
    return (
        "[Unit]\n"
        "Description=Anti-Drift Studio Clips, Hotkeys & Voice Daemon\n"
        "After=graphical-session.target plasma-workspace.target pipewire.service pipewire-pulse.service wireplumber.service\n"
        "PartOf=graphical-session.target\n"
        "\n"
        "[Service]\n"
        "Type=simple\n"
        "Environment=PATH=%h/.local/bin:/usr/local/bin:/usr/bin\n"
        f"WorkingDirectory={root}\n"
        f"ExecStart={shlex.quote(str(python_bin))} -m antidrift.clips.daemon\n"
        "Restart=on-failure\n"
        "RestartSec=2\n"
        "\n"
        "[Install]\n"
        "WantedBy=graphical-session.target default.target\n"
    )


def ensure_clips_systemd_unit(
    project_root: Path | None = None,
    unit_dir: Path | None = None,
    python_bin: Path | None = None,
    daemon_reload: bool = True,
    enable: bool = True,
) -> Path:
    """Write antidrift-clips.service unit file and optionally reload/enable systemd --user."""
    return _ensure_systemd_unit(
        CLIPS_SERVICE_NAME,
        build_clips_service_unit(project_root=project_root, python_bin=python_bin),
        unit_dir=unit_dir,
        daemon_reload=daemon_reload,
        enable=enable,
    )


def ensure_and_start_clips_service() -> tuple[bool, str]:
    """Ensure antidrift-clips.service exists, has display env, and is running."""
    import_gui_session_env_to_systemd()
    ensure_clips_systemd_unit(daemon_reload=True, enable=True)
    st = get_service_status(CLIPS_SERVICE_NAME)
    if st.active:
        return True, f"{CLIPS_SERVICE_NAME} activo (PID {st.pid or '?'})"
    return run_service_action("start", CLIPS_SERVICE_NAME)


def get_all_services_status() -> dict[str, ServiceStatus]:
    """Return status snapshot dict keyed by systemd unit name for all Studio services."""
    return {unit: get_service_status(unit) for unit, _label in STUDIO_SERVICES}

