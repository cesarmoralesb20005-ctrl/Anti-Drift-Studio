"""Backend for installing, configuring, and supervising B7RL Rocket League Overlay."""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from ..service_ctrl import get_service_status, get_systemd_user_dir, run_service_action
from .b7rl_config import (
    B7rlHudConfig,
    B7rlOverlayPrefs,
    load_b7rl_prefs,
    load_hud_config,
    normalize_hud_config,
    save_hud_config,
)

B7RL_SERVICE_NAME = "b7rl-overlay.service"
B7RL_REPO_URL = "https://github.com/cesarmoralesb20005-ctrl/b7rl.git"
B7RL_UI_DEFAULT_PORT = 49125

_DEMO_PROC: subprocess.Popen[bytes] | None = None


@dataclass
class B7rlStatus:
    """Live runtime and installation snapshot of the B7RL In-Game Overlay."""

    installed: bool
    binary_path: str
    repo_dir: str
    service_active: bool
    service_enabled: bool
    service_summary: str
    demo_running: bool
    http_reachable: bool
    stats_ini_paths: list[str] = field(default_factory=list)
    stats_ini_configured: bool = False


def find_b7rl_overlay_bin() -> Path | None:
    """Locate installed b7rl-overlay binary."""
    local_bin = Path.home() / ".local" / "bin" / "b7rl-overlay"
    if local_bin.is_file() and os.access(local_bin, os.X_OK):
        return local_bin
    which_bin = shutil.which("b7rl-overlay")
    return Path(which_bin) if which_bin else None


def find_b7rl_repo_dir(prefs: B7rlOverlayPrefs | None = None) -> Path | None:
    """Locate local B7RL source checkout if present."""
    p = prefs or load_b7rl_prefs()
    candidates: list[Path] = []
    if p.repo_dir:
        candidates.append(Path(p.repo_dir).expanduser())
    home = Path.home()
    candidates.extend(
        [
            home / ".local" / "share" / "b7rl",
            home / "Documentos" / "b7software" / "b7rl",
            home / "Documents" / "b7software" / "b7rl",
            home / "b7rl",
        ]
    )
    for cand in candidates:
        if (cand / "install.sh").is_file() and (cand / "overlay-app" / "Cargo.toml").is_file():
            return cand
    return None


def find_rocket_league_config_dirs(home: Path | None = None) -> list[Path]:
    """Discover Rocket League TAGame/Config folders across Steam, Epic, Heroic, and Wine."""
    root = home or Path.home()
    patterns = (
        ".local/share/com.epicgames.eglv2/compat/compatdata/*/pfx/drive_c/users/*/Documents/My Games/Rocket League/TAGame/Config",
        ".local/share/Steam/steamapps/compatdata/252950/pfx/drive_c/users/*/Documents/My Games/Rocket League/TAGame/Config",
        ".steam/steam/steamapps/compatdata/252950/pfx/drive_c/users/*/Documents/My Games/Rocket League/TAGame/Config",
        ".var/app/com.valvesoftware.Steam/.local/share/Steam/steamapps/compatdata/252950/pfx/drive_c/users/*/Documents/My Games/Rocket League/TAGame/Config",
        "Games/Heroic/Prefixes/*/pfx/drive_c/users/*/Documents/My Games/Rocket League/TAGame/Config",
        ".var/app/com.heroicgameslauncher.hgl/config/heroic/*/pfx/drive_c/users/*/Documents/My Games/Rocket League/TAGame/Config",
        "Games/*/drive_c/users/*/Documents/My Games/Rocket League/TAGame/Config",
        "Documents/My Games/Rocket League/TAGame/Config",
    )
    found: list[Path] = []
    seen: set[str] = set()
    for pat in patterns:
        for cand in sorted(root.glob(pat)):
            if cand.is_dir():
                resolved = str(cand.resolve())
                if resolved not in seen:
                    seen.add(resolved)
                    found.append(cand)
    return found


def _update_single_stats_ini(ini_path: Path) -> None:
    desired = (
        ("PacketSendRate", "30"),
        ("Port", "49123"),
        ("WebPort", "49124"),
    )
    section = "[TAGame.MatchStatsExporter_TA]"
    ini_path.parent.mkdir(parents=True, exist_ok=True)
    if not ini_path.exists():
        content = "\n".join([section, *(f"{k}={v}" for k, v in desired)]) + "\n"
        ini_path.write_text(content, encoding="utf-8")
        return

    lines = ini_path.read_text(encoding="utf-8", errors="replace").splitlines()
    sec_idx = next(
        (i for i, line in enumerate(lines) if line.strip().lower() == section.lower()),
        None,
    )
    if sec_idx is None:
        if lines and lines[-1].strip():
            lines.append("")
        lines.append(section)
        lines.extend(f"{k}={v}" for k, v in desired)
    else:
        end_idx = next(
            (j for j in range(sec_idx + 1, len(lines)) if lines[j].strip().startswith("[")),
            len(lines),
        )
        body = lines[sec_idx + 1 : end_idx]
        for k, v in desired:
            pat = re.compile(rf"^\s*{re.escape(k)}\s*=", re.IGNORECASE)
            replaced = False
            for idx, existing in enumerate(body):
                if pat.match(existing):
                    body[idx] = f"{k}={v}"
                    replaced = True
                    break
            if not replaced:
                body.append(f"{k}={v}")
        lines = lines[: sec_idx + 1] + body + lines[end_idx:]
    ini_path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def _stats_ini_is_valid(ini_path: Path) -> bool:
    if not ini_path.is_file():
        return False
    text = ini_path.read_text(encoding="utf-8", errors="replace")
    return (
        "[TAGame.MatchStatsExporter_TA]" in text
        and "Port=49123" in text
        and "PacketSendRate=" in text
    )


def check_stats_ini_status(home: Path | None = None) -> tuple[bool, list[str]]:
    """Return (any_configured, discovered_ini_paths)."""
    dirs = find_rocket_league_config_dirs(home=home)
    ini_paths = [str(d / "TAStatsAPI.ini") for d in dirs]
    configured = any(_stats_ini_is_valid(d / "TAStatsAPI.ini") for d in dirs)
    return configured, ini_paths


def configure_rocket_league_stats_ini(
    config_dirs: list[Path] | None = None,
    home: Path | None = None,
) -> tuple[bool, str, list[Path]]:
    """Write TAStatsAPI.ini telemetry settings in all detected Rocket League folders."""
    dirs = config_dirs if config_dirs is not None else find_rocket_league_config_dirs(home=home)
    if not dirs:
        return (
            False,
            "No se encontró 'My Games/Rocket League/TAGame/Config'. Abre Rocket League una vez o elige la carpeta manualmente.",
            [],
        )
    updated: list[Path] = []
    for cfg_dir in dirs:
        ini = cfg_dir / "TAStatsAPI.ini"
        _update_single_stats_ini(ini)
        updated.append(ini)
    return True, f"TAStatsAPI.ini configurado en {len(updated)} ruta(s).", updated


def configure_kde_kwin_for_overlay(config_dir: Path | None = None) -> tuple[bool, str]:
    """Ensure KDE KWin skips blur/glass on b7rl-overlay and keeps it above fullscreen."""
    cfg_root = config_dir or (
        Path(os.environ.get("XDG_CONFIG_HOME", "").strip())
        if os.environ.get("XDG_CONFIG_HOME", "").strip()
        else (Path.home() / ".config")
    )
    kwinrc = cfg_root / "kwinrc"
    kwinrulesrc = cfg_root / "kwinrulesrc"
    if not kwinrc.exists() and not kwinrulesrc.exists():
        return False, "No se detectó configuración KWin de KDE Plasma."

    overlay_classes = (
        "b7rl-overlay",
        "B7rl-overlay",
        "B7RL In-Game Overlay",
        "com.b7software.b7rl.overlay",
    )

    def _update_section_key(path: Path, section: str, key: str, updater: Callable[[str], str]) -> bool:
        if not path.exists():
            return False
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        sec_idx = next((i for i, l in enumerate(lines) if l.strip() == f"[{section}]"), None)
        if sec_idx is None:
            return False
        end_idx = next(
            (j for j in range(sec_idx + 1, len(lines)) if lines[j].strip().startswith("[")),
            len(lines),
        )
        body = lines[sec_idx + 1 : end_idx]
        key_idx = next((i for i, l in enumerate(body) if l.startswith(f"{key}=")), None)
        cur_val = body[key_idx].split("=", 1)[1] if key_idx is not None else ""
        new_val = updater(cur_val)
        if new_val == cur_val:
            return False
        if key_idx is not None:
            body[key_idx] = f"{key}={new_val}"
        else:
            body.append(f"{key}={new_val}")
        path.write_text(
            "\n".join(lines[: sec_idx + 1] + body + lines[end_idx:]).rstrip() + "\n",
            encoding="utf-8",
        )
        return True

    def _merge_classes(cur: str) -> str:
        items = [x for x in cur.split("\\n") if x]
        for cls in overlay_classes:
            if cls not in items:
                items.append(cls)
        return "\\n".join(items)

    changed = False
    for eff in ("Effect-glass", "Effect-blurplus"):
        if _update_section_key(kwinrc, eff, "WindowClasses", _merge_classes):
            changed = True

    if kwinrulesrc.parent.exists():
        text = kwinrulesrc.read_text(encoding="utf-8", errors="replace") if kwinrulesrc.exists() else ""
        lines = text.splitlines() if text else []
        rule_id = "b7rl-0001-overlay-rule"
        if not any(l.strip() == f"[{rule_id}]" for l in lines):
            if lines and lines[-1].strip():
                lines.append("")
            lines.extend(
                [
                    f"[{rule_id}]",
                    "Description=B7RL In-Game Overlay siempre al frente y sin efectos",
                    "above=true",
                    "aboverule=2",
                    "acceptfocus=false",
                    "acceptfocusrule=2",
                    "layer=overlay",
                    "layerrule=2",
                    "noborder=true",
                    "noborderrule=2",
                    "skippager=true",
                    "skippagerrule=2",
                    "skipswitcher=true",
                    "skipswitcherrule=2",
                    "skiptaskbar=true",
                    "skiptaskbarrule=2",
                    "wmclass=b7rl-overlay",
                    "wmclasscomplete=false",
                    "wmclassmatch=1",
                ]
            )
            kwinrulesrc.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
            changed = True

        lines = kwinrulesrc.read_text(encoding="utf-8", errors="replace").splitlines()
        gen_idx = next((i for i, l in enumerate(lines) if l.strip() == "[General]"), None)
        if gen_idx is None:
            if lines and lines[-1].strip():
                lines.append("")
            lines.extend(["[General]", "count=1", f"rules={rule_id}"])
            kwinrulesrc.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
            changed = True
        else:
            end_idx = next(
                (j for j in range(gen_idx + 1, len(lines)) if lines[j].strip().startswith("[")),
                len(lines),
            )
            body = lines[gen_idx + 1 : end_idx]
            rules_idx = next((i for i, l in enumerate(body) if l.startswith("rules=")), None)
            raw_rules = body[rules_idx].split("=", 1)[1] if rules_idx is not None else ""
            rules_list = [r for r in raw_rules.split(",") if r]
            if rule_id not in rules_list:
                rules_list.append(rule_id)
                if rules_idx is not None:
                    body[rules_idx] = "rules=" + ",".join(rules_list)
                else:
                    body.append("rules=" + ",".join(rules_list))
                count_idx = next((i for i, l in enumerate(body) if l.startswith("count=")), None)
                if count_idx is not None:
                    body[count_idx] = f"count={len(rules_list)}"
                else:
                    body.append(f"count={len(rules_list)}")
                kwinrulesrc.write_text(
                    "\n".join(lines[: gen_idx + 1] + body + lines[end_idx:]).rstrip() + "\n",
                    encoding="utf-8",
                )
                changed = True

    if changed and config_dir is None:
        for qdbus_bin in ("qdbus6", "qdbus"):
            if shutil.which(qdbus_bin):
                subprocess.run(
                    [qdbus_bin, "org.kde.KWin", "/KWin", "reconfigure"],
                    capture_output=True,
                    timeout=2.0,
                    check=False,
                )
                break
    return True, "Reglas KWin actualizadas para transparencia limpia."


def build_b7rl_service_unit(
    binary_path: Path | None = None,
    prefs: B7rlOverlayPrefs | None = None,
) -> str:
    """Return systemd --user unit text for b7rl-overlay.service."""
    bin_p = binary_path or find_b7rl_overlay_bin() or (Path.home() / ".local" / "bin" / "b7rl-overlay")
    p = prefs or load_b7rl_prefs()
    return (
        "[Unit]\n"
        "Description=B7RL Rocket League In-Game HUD Overlay\n"
        "After=graphical-session.target plasma-workspace.target\n"
        "PartOf=graphical-session.target\n"
        "\n"
        "[Service]\n"
        "Type=simple\n"
        f"Environment=B7RL_SCOREBOARD_BTN={shlex.quote(p.scoreboard_btn)}\n"
        f"Environment=B7RL_UI_PORT={int(p.ui_port)}\n"
        "Environment=PATH=%h/.local/bin:/usr/local/bin:/usr/bin\n"
        f"ExecStart={shlex.quote(str(bin_p))}\n"
        "Restart=on-failure\n"
        "RestartSec=2\n"
        "\n"
        "[Install]\n"
        "WantedBy=graphical-session.target default.target\n"
    )


def ensure_b7rl_systemd_unit(
    binary_path: Path | None = None,
    prefs: B7rlOverlayPrefs | None = None,
    unit_dir: Path | None = None,
    daemon_reload: bool = True,
) -> Path:
    """Write or update ~/.config/systemd/user/b7rl-overlay.service."""
    target_dir = unit_dir or get_systemd_user_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    unit_path = target_dir / B7RL_SERVICE_NAME
    content = build_b7rl_service_unit(binary_path=binary_path, prefs=prefs)
    changed = (not unit_path.exists()) or (
        unit_path.read_text(encoding="utf-8", errors="replace") != content
    )
    if changed:
        unit_path.write_text(content, encoding="utf-8")
        if daemon_reload and shutil.which("systemctl"):
            subprocess.run(
                ["systemctl", "--user", "daemon-reload"],
                capture_output=True,
                timeout=5.0,
                check=False,
            )
    return unit_path


def control_b7rl_service(action: str, prefs: B7rlOverlayPrefs | None = None) -> tuple[bool, str]:
    """Run start/stop/restart/enable/disable on b7rl-overlay.service."""
    bin_p = find_b7rl_overlay_bin()
    if action in {"start", "restart", "enable"}:
        if bin_p is None:
            return False, "Falta ~/.local/bin/b7rl-overlay. Pulsa 'Instalar / Compilar' primero."
        ensure_b7rl_systemd_unit(binary_path=bin_p, prefs=prefs, daemon_reload=True)
        keys = [
            k
            for k in ("DISPLAY", "WAYLAND_DISPLAY", "XDG_SESSION_TYPE", "XDG_CURRENT_DESKTOP")
            if os.environ.get(k)
        ]
        if keys and shutil.which("systemctl"):
            subprocess.run(
                ["systemctl", "--user", "import-environment", *keys],
                capture_output=True,
                timeout=3.0,
                check=False,
            )
    if action == "stop" and not (get_systemd_user_dir() / B7RL_SERVICE_NAME).exists():
        return True, "Servicio B7RL ya estaba detenido."
    return run_service_action(action, service_name=B7RL_SERVICE_NAME)


def is_b7rl_http_reachable(port: int = B7RL_UI_DEFAULT_PORT, timeout: float = 0.4) -> bool:
    """Return True if b7rl-overlay's embedded HTTP customizer server responds."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{int(port)}/api/health", timeout=timeout) as resp:
            return resp.status == 200
    except Exception:
        return False


def resolve_customizer_url(ui_port: int = B7RL_UI_DEFAULT_PORT) -> str | None:
    """Return active localhost customizer URL (b7rl-overlay or b7rl-backend), else None."""
    seen: list[int] = []
    for port in (int(ui_port or B7RL_UI_DEFAULT_PORT), B7RL_UI_DEFAULT_PORT, 3000):
        if port not in seen:
            seen.append(port)
            if is_b7rl_http_reachable(port, timeout=0.35):
                return f"http://127.0.0.1:{port}/personalizar"
    return None


def sync_hud_config_everywhere(
    cfg: B7rlHudConfig,
    ui_port: int = B7RL_UI_DEFAULT_PORT,
    config_path: Path | None = None,
) -> tuple[bool, str]:
    """Save ~/.config/b7rl/hud-config.json and push live over HTTP if b7rl-overlay is up."""
    save_hud_config(cfg, path=config_path)
    if config_path is not None:
        return True, "Guardado en hud-config.json"

    payload = json.dumps(cfg.to_b7rl_dict(), ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        f"http://127.0.0.1:{int(ui_port)}/api/overlay/customizer",
        data=payload,
        method="PUT",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=0.6) as resp:
            if 200 <= resp.status < 300:
                return True, "Sincronizado en vivo con b7rl-overlay"
    except Exception:
        pass
    return True, "Guardado en ~/.config/b7rl/hud-config.json"


def fetch_live_hud_config(
    ui_port: int = B7RL_UI_DEFAULT_PORT,
    config_path: Path | None = None,
) -> tuple[B7rlHudConfig, bool]:
    """Load HUD config from running b7rl-overlay HTTP API or fallback to hud-config.json."""
    if config_path is None:
        try:
            with urllib.request.urlopen(
                f"http://127.0.0.1:{int(ui_port)}/api/overlay/customizer",
                timeout=0.5,
            ) as resp:
                if resp.status == 200:
                    data = json.loads(resp.read().decode("utf-8", errors="replace"))
                    return normalize_hud_config(data), True
        except Exception:
            pass
    return load_hud_config(path=config_path), False


def is_b7rl_demo_running() -> bool:
    """Return True if our launched b7rl-overlay --demo process is currently alive."""
    global _DEMO_PROC
    if _DEMO_PROC is not None:
        if _DEMO_PROC.poll() is None:
            return True
        _DEMO_PROC = None
    return False


def launch_b7rl_demo(prefs: B7rlOverlayPrefs | None = None) -> tuple[bool, str]:
    """Launch b7rl-overlay --demo window for live visual inspection on desktop."""
    global _DEMO_PROC
    if is_b7rl_demo_running():
        return True, "Modo Demo de B7RL ya está abierto en pantalla."
    bin_p = find_b7rl_overlay_bin()
    if bin_p is None:
        return False, "No se encontró b7rl-overlay. Instálalo primero."
    p = prefs or load_b7rl_prefs()
    env = os.environ.copy()
    env["B7RL_SCOREBOARD_BTN"] = p.scoreboard_btn
    env["B7RL_UI_PORT"] = str(p.ui_port)
    try:
        _DEMO_PROC = subprocess.Popen(
            [str(bin_p), "--demo"],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return True, "Vista previa in-game (--demo) abierta en pantalla."
    except OSError as exc:
        return False, f"No se pudo abrir b7rl-overlay --demo: {exc}"


def stop_b7rl_demo() -> None:
    """Terminate the preview b7rl-overlay --demo process if running."""
    global _DEMO_PROC
    if _DEMO_PROC is not None and _DEMO_PROC.poll() is None:
        try:
            _DEMO_PROC.terminate()
            _DEMO_PROC.wait(timeout=2.0)
        except (OSError, subprocess.TimeoutExpired):
            try:
                _DEMO_PROC.kill()
            except OSError:
                pass
    _DEMO_PROC = None


def get_b7rl_status(prefs: B7rlOverlayPrefs | None = None) -> B7rlStatus:
    """Return full status snapshot of B7RL installation, systemd service, and TAStatsAPI.ini."""
    p = prefs or load_b7rl_prefs()
    bin_p = find_b7rl_overlay_bin()
    repo_p = find_b7rl_repo_dir(p)
    st = get_service_status(B7RL_SERVICE_NAME)
    ini_ok, ini_paths = check_stats_ini_status()
    return B7rlStatus(
        installed=bin_p is not None,
        binary_path=str(bin_p) if bin_p else "",
        repo_dir=str(repo_p) if repo_p else "",
        service_active=st.active,
        service_enabled=st.enabled,
        service_summary=st.summary,
        demo_running=is_b7rl_demo_running(),
        http_reachable=is_b7rl_http_reachable(p.ui_port) if (st.active or is_b7rl_demo_running()) else False,
        stats_ini_paths=ini_paths,
        stats_ini_configured=ini_ok,
    )


def install_or_update_b7rl_overlay(
    log_cb: Callable[[str], None] | None = None,
    prefs: B7rlOverlayPrefs | None = None,
) -> tuple[bool, str]:
    """Install or update b7rl-overlay from local checkout or GitHub."""
    log = log_cb or (lambda _m: None)
    p = prefs or load_b7rl_prefs()
    repo = find_b7rl_repo_dir(p)
    target_repo = repo or (Path.home() / ".local" / "share" / "b7rl")

    if not shutil.which("git") and repo is None:
        return False, "Se requiere 'git' para descargar B7RL."

    if repo is None:
        log(f"Clonando B7RL en {target_repo}...")
        target_repo.parent.mkdir(parents=True, exist_ok=True)
        res = subprocess.run(
            ["git", "clone", "--depth", "1", B7RL_REPO_URL, str(target_repo)],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        if res.returncode != 0:
            return False, f"Error clonando B7RL: {res.stderr.strip() or res.stdout.strip()}"
    elif (target_repo / ".git").is_dir() and shutil.which("git"):
        log(f"Actualizando repositorio B7RL en {target_repo}...")
        subprocess.run(
            ["git", "-C", str(target_repo), "pull", "--ff-only"],
            capture_output=True,
            text=True,
            timeout=45,
            check=False,
        )

    installer = target_repo / "install.sh"
    if not installer.is_file():
        return False, f"No se encontró {installer}"

    log("Compilando e instalando b7rl-overlay (--ingame -y --no-sudo)...")
    proc = subprocess.Popen(
        ["bash", str(installer), "--ingame", "-y", "--no-sudo"],
        cwd=str(target_repo),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
    )
    tail: list[str] = []
    assert proc.stdout is not None
    for raw_line in proc.stdout:
        clean = raw_line.rstrip()
        if clean:
            log(clean)
            tail.append(clean)
            if len(tail) > 15:
                tail.pop(0)
    rc = proc.wait()
    if rc != 0:
        return False, "Error instalando b7rl-overlay:\n" + "\n".join(tail[-6:])

    bin_p = find_b7rl_overlay_bin()
    if bin_p is None:
        return False, "El instalador terminó pero no generó ~/.local/bin/b7rl-overlay."

    ensure_b7rl_systemd_unit(binary_path=bin_p, prefs=p, daemon_reload=True)
    return True, f"b7rl-overlay listo en {bin_p}"
