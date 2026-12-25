"""Game library discovery, profile linking, and launching for Big Picture mode."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ..mangohud.mh_backend import launch_command_with_mangohud
from ..mangohud.mh_config import MangoHudConfig, sanitize_process_name
from ..profiles import GameProfile

_STEAM_TOOL_APPIDS = {
    "228980",   # Steamworks Common Redistributables
    "1070560",  # Steam Linux Runtime 1.0 (scout)
    "1391110",  # Steam Linux Runtime 2.0 (soldier)
    "1628350",  # Steam Linux Runtime 3.0 (sniper)
    "1493710",  # Proton Experimental
    "1887720",  # Proton 7.0
    "2348590",  # Proton 8.0
    "2805730",  # Proton 9.0
    "1420170",  # Proton 5.13
    "1580130",  # Proton 6.3
    "1113280",  # Proton 4.11
    "1245040",  # Proton 5.0
    "1054830",  # Proton 4.2
}

_TOOL_NAME_RE = re.compile(
    r"^(proton|steam linux runtime|steamworks common|easyanticheat|battleye)",
    re.IGNORECASE,
)

_LAUNCHER_SKIP_RE = re.compile(
    r"^(steam|heroic( games launcher)?|epic games launcher|lutris|portproton|anti-drift studio|b7rl in-game overlay)$",
    re.IGNORECASE,
)


def default_games_prefs_path() -> Path:
    """Return path to Big Picture games/library preferences JSON."""
    cfg_root = os.environ.get("XDG_CONFIG_HOME", "").strip()
    base = Path(cfg_root) if cfg_root else (Path.home() / ".config")
    return base / "xbox-antidrift-games.json"


@dataclass
class GameEntry:
    """Unified launchable game entry discovered from Steam, Heroic, Desktop or custom."""

    id: str
    title: str
    platform: str  # "Steam" | "Heroic" | "Desktop" | "Custom"
    launch_cmd: str
    exec_path: str = ""
    process_hint: str = ""
    cover_path: str = ""
    hero_path: str = ""
    icon_path: str = ""
    profile_id: str = ""
    mangohud: bool = False
    favorite: bool = False
    last_played: int = 0
    install_dir: str = ""
    custom: bool = False


@dataclass
class BigPicturePrefs:
    """User preferences, favorites, custom games and per-game profile links."""

    favorites: list[str] = field(default_factory=list)
    game_profiles: dict[str, str] = field(default_factory=dict)
    game_mangohud: dict[str, bool] = field(default_factory=dict)
    last_played_ts: dict[str, int] = field(default_factory=dict)
    custom_games: list[dict[str, str]] = field(default_factory=list)
    glass_mode: str = "aurora"  # "aurora" | "transparent"
    launch_minimizes: bool = False
    auto_activate_protection: bool = True


def load_big_picture_prefs(path: Path | None = None) -> BigPicturePrefs:
    """Load saved Big Picture library preferences cleanly."""
    target = path if path is not None else default_games_prefs_path()
    if not target.exists():
        return BigPicturePrefs()
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return BigPicturePrefs()
        glass_mode = str(raw.get("glass_mode", "aurora") or "aurora").strip().lower()
        if glass_mode not in ("aurora", "transparent"):
            glass_mode = "aurora"
        return BigPicturePrefs(
            favorites=[str(x) for x in (raw.get("favorites") or []) if isinstance(x, str)],
            game_profiles={
                str(k): str(v)
                for k, v in (raw.get("game_profiles") or {}).items()
                if isinstance(k, str) and isinstance(v, str)
            },
            game_mangohud={
                str(k): bool(v)
                for k, v in (raw.get("game_mangohud") or {}).items()
                if isinstance(k, str)
            },
            last_played_ts={
                str(k): int(v)
                for k, v in (raw.get("last_played_ts") or {}).items()
                if isinstance(k, str) and isinstance(v, (int, float))
            },
            custom_games=[
                {str(k): str(v) for k, v in item.items() if isinstance(k, str)}
                for item in (raw.get("custom_games") or [])
                if isinstance(item, dict) and item.get("title") and item.get("launch_cmd")
            ],
            glass_mode=glass_mode,
            launch_minimizes=bool(raw.get("launch_minimizes", False)),
            auto_activate_protection=bool(raw.get("auto_activate_protection", True)),
        )
    except (OSError, ValueError, TypeError):
        return BigPicturePrefs()


def save_big_picture_prefs(prefs: BigPicturePrefs, path: Path | None = None) -> None:
    """Persist Big Picture library preferences atomically."""
    target = path if path is not None else default_games_prefs_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(prefs), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(target)


def _is_tool_entry(appid: str, name: str) -> bool:
    if appid in _STEAM_TOOL_APPIDS:
        return True
    if _TOOL_NAME_RE.match((name or "").strip()):
        return True
    return False


def _steam_roots() -> list[Path]:
    cands = [
        Path.home() / ".steam" / "steam",
        Path.home() / ".steam" / "debian-installation",
        Path.home() / ".local" / "share" / "Steam",
        Path.home() / ".var" / "app" / "com.valvesoftware.Steam" / ".local" / "share" / "Steam",
    ]
    seen: set[Path] = set()
    out: list[Path] = []
    for p in cands:
        try:
            rp = p.resolve()
        except OSError:
            continue
        if rp.exists() and rp not in seen:
            seen.add(rp)
            out.append(rp)
    return out


def _steam_library_dirs(roots: list[Path]) -> list[Path]:
    libs: list[Path] = []
    seen: set[Path] = set()
    for root in roots:
        sa = root / "steamapps"
        if sa.exists() and sa not in seen:
            seen.add(sa)
            libs.append(sa)
        vdf = sa / "libraryfolders.vdf"
        if not vdf.exists():
            continue
        try:
            txt = vdf.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for match in re.finditer(r'"path"\s+"([^"]+)"', txt):
            lib_path = Path(match.group(1).replace("\\\\", "\\")) / "steamapps"
            try:
                rp = lib_path.resolve()
            except OSError:
                continue
            if rp.exists() and rp not in seen:
                seen.add(rp)
                libs.append(rp)
    return libs


def _find_steam_art(roots: list[Path], appid: str) -> tuple[str, str]:
    """Return (cover_path, hero_path) from Steam appcache/librarycache."""
    cover = ""
    hero = ""
    for root in roots:
        cache = root / "appcache" / "librarycache"
        if not cache.exists():
            continue
        app_dir = cache / appid
        if app_dir.is_dir():
            for cand in (
                "library_600x900.jpg",
                "library_600x900.png",
                "library_capsule.jpg",
                "library_header.jpg",
                "header.jpg",
            ):
                p = app_dir / cand
                if p.exists() and not cover:
                    cover = str(p)
                    break
            for cand in ("library_hero.jpg", "library_hero.png", "library_header.jpg"):
                p = app_dir / cand
                if p.exists() and not hero:
                    hero = str(p)
                    break
        for suffix in ("_library_600x900.jpg", "_library_capsule.jpg", "_header.jpg"):
            p = cache / f"{appid}{suffix}"
            if p.exists() and not cover:
                cover = str(p)
                break
        for suffix in ("_library_hero.jpg", "_header.jpg"):
            p = cache / f"{appid}{suffix}"
            if p.exists() and not hero:
                hero = str(p)
                break
        if cover and hero:
            break
    if cover and not hero:
        hero = cover
    if hero and not cover:
        cover = hero
    return cover, hero


def _parse_acf_kv(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        m = re.match(r'^\s*"([^"]+)"\s+"([^"]*)"\s*$', line)
        if m:
            out[m.group(1)] = m.group(2)
    return out


def _scan_steam_games(steam_roots: list[Path] | None = None) -> tuple[list[GameEntry], set[str]]:
    roots = _steam_roots() if steam_roots is None else steam_roots
    libs = _steam_library_dirs(roots)
    games: list[GameEntry] = []
    seen_appids: set[str] = set()
    for lib in libs:
        for acf in sorted(lib.glob("appmanifest_*.acf")):
            try:
                kv = _parse_acf_kv(acf.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                continue
            appid = kv.get("appid", "").strip()
            name = kv.get("name", "").strip()
            if (
                not appid
                or not name
                or appid in seen_appids
                or _is_tool_entry(appid, name)
                or "dedicated server" in name.lower()
            ):
                continue
            seen_appids.add(appid)
            installdir = kv.get("installdir", "").strip()
            try:
                last_played = int(kv.get("LastPlayed", "0") or "0")
            except ValueError:
                last_played = 0
            cover, hero = _find_steam_art(roots, appid)
            games.append(
                GameEntry(
                    id=f"steam:{appid}",
                    title=name,
                    platform="Steam",
                    launch_cmd=f"steam steam://rungameid/{appid}",
                    process_hint=installdir or name,
                    cover_path=cover,
                    hero_path=hero,
                    last_played=last_played,
                    install_dir=str(lib / "common" / installdir) if installdir else "",
                )
            )
    return games, seen_appids


def _heroic_roots() -> list[Path]:
    cands = [
        Path.home() / ".config" / "heroic",
        Path.home() / ".var" / "app" / "com.heroicgameslauncher.hgl" / "config" / "heroic",
    ]
    return [p for p in cands if p.exists()]


def _heroic_cached_art(root: Path, urls: list[str]) -> str:
    cache = root / "images-cache"
    if not cache.exists():
        return ""
    for url in urls:
        u = (url or "").strip()
        if not u or u.startswith("file://"):
            continue
        digest = hashlib.sha256(u.encode("utf-8")).hexdigest()
        cand = cache / digest
        if cand.exists():
            return str(cand)
        for ext in (".jpg", ".png", ".webp"):
            p = cache / f"{digest}{ext}"
            if p.exists():
                return str(p)
    return ""


def _heroic_launch_prefix(root: Path) -> str:
    if ".var/app/com.heroicgameslauncher.hgl" in str(root):
        return "flatpak run com.heroicgameslauncher.hgl --no-gui"
    if shutil.which("heroic"):
        return "heroic --no-gui"
    return "xdg-open"


def _scan_heroic_games(heroic_roots: list[Path] | None = None) -> list[GameEntry]:
    roots = _heroic_roots() if heroic_roots is None else heroic_roots
    games: list[GameEntry] = []
    seen_ids: set[str] = set()
    for root in roots:
        launch_prefix = _heroic_launch_prefix(root)
        # 1. Epic Games via Legendary
        leg_file = root / "legendaryConfig" / "legendary" / "installed.json"
        if leg_file.exists():
            try:
                data = json.loads(leg_file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                data = {}
            if isinstance(data, dict):
                for app_name, item in data.items():
                    if not isinstance(item, dict):
                        continue
                    title = str(item.get("title") or app_name).strip()
                    if not title or item.get("is_dlc"):
                        continue
                    gid = f"heroic:legendary:{app_name}"
                    if gid in seen_ids:
                        continue
                    seen_ids.add(gid)
                    exe = str(item.get("executable") or "")
                    ip = str(item.get("install_path") or "")
                    art_urls: list[str] = []
                    meta_file = root / "legendaryConfig" / "legendary" / "metadata" / f"{app_name}.json"
                    if meta_file.exists():
                        try:
                            meta = json.loads(meta_file.read_text(encoding="utf-8"))
                            for img in (meta.get("metadata") or {}).get("keyImages") or []:
                                if isinstance(img, dict) and img.get("url"):
                                    art_urls.append(str(img["url"]))
                        except (OSError, ValueError, TypeError):
                            pass
                    cover = _heroic_cached_art(root, art_urls)
                    proc_hint = sanitize_process_name(Path(exe).name) if exe else title
                    games.append(
                        GameEntry(
                            id=gid,
                            title=title,
                            platform="Heroic · Epic",
                            launch_cmd=f"{launch_prefix} heroic://launch/legendary/{app_name}",
                            exec_path=str(Path(ip) / exe) if ip and exe else exe,
                            process_hint=proc_hint,
                            cover_path=cover,
                            hero_path=cover,
                            install_dir=ip,
                        )
                    )
        # 2. Sideloaded Heroic apps
        side_file = root / "sideload_apps" / "library.json"
        if side_file.exists():
            try:
                sdata = json.loads(side_file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                sdata = {}
            for item in (sdata.get("games") or []) if isinstance(sdata, dict) else []:
                if not isinstance(item, dict) or not item.get("is_installed", True):
                    continue
                app_name = str(item.get("app_name") or "").strip()
                title = str(item.get("title") or "").strip()
                if not app_name or not title:
                    continue
                gid = f"heroic:sideload:{app_name}"
                if gid in seen_ids:
                    continue
                seen_ids.add(gid)
                inst = item.get("install") or {}
                exe = str(inst.get("executable") or "")
                urls = [str(item.get("art_cover") or ""), str(item.get("art_square") or "")]
                cover = _heroic_cached_art(root, urls)
                proc_hint = sanitize_process_name(Path(exe).name) if exe else title
                games.append(
                    GameEntry(
                        id=gid,
                        title=title,
                        platform="Heroic",
                        launch_cmd=f"{launch_prefix} heroic://launch/sideload/{app_name}",
                        exec_path=exe,
                        process_hint=proc_hint,
                        cover_path=cover,
                        hero_path=cover,
                        install_dir=str(item.get("folder_name") or ""),
                    )
                )
    return games


def _scan_desktop_games(
    steam_appids: set[str],
    desktop_dirs: list[Path] | None = None,
) -> list[GameEntry]:
    dirs = (
        [
            Path.home() / ".local" / "share" / "applications",
            Path("/usr/local/share/applications"),
            Path("/usr/share/applications"),
        ]
        if desktop_dirs is None
        else desktop_dirs
    )
    games: list[GameEntry] = []
    seen_titles: set[str] = set()
    for d in dirs:
        if not d.exists():
            continue
        for f in sorted(d.glob("*.desktop")):
            try:
                txt = f.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            name = ""
            exec_line = ""
            icon = ""
            cats = ""
            no_disp = False
            in_entry = False
            for line in txt.splitlines():
                s = line.strip()
                if s.startswith("["):
                    in_entry = s == "[Desktop Entry]"
                    continue
                if not in_entry or "=" not in s:
                    continue
                k, v = s.split("=", 1)
                if k == "Name" and not name:
                    name = v.strip()
                elif k == "Exec" and not exec_line:
                    exec_line = v.strip()
                elif k == "Icon" and not icon:
                    icon = v.strip()
                elif k == "Categories" and not cats:
                    cats = v.strip()
                elif k in ("NoDisplay", "Hidden") and v.strip().lower() == "true":
                    no_disp = True
            if no_disp or not name or not exec_line:
                continue
            if _LAUNCHER_SKIP_RE.match(name.strip()):
                continue
            if "dedicated server" in name.lower():
                continue
            cat_tokens = {c.strip().lower() for c in cats.split(";") if c.strip()}
            if "game" not in cat_tokens:
                continue
            m_steam = re.search(r"steam://rungameid/(\d+)", exec_line)
            if m_steam and m_steam.group(1) in steam_appids:
                # Already covered with richer cover art by Steam scanner
                continue
            clean_exec = re.sub(r"\s+%[fFuUdDnNickvm]", "", exec_line).strip()
            tkey = re.sub(r"[®™©\s]+", "", name.lower())
            if tkey in seen_titles:
                continue
            seen_titles.add(tkey)
            cover = icon if icon and Path(icon).exists() else ""
            games.append(
                GameEntry(
                    id=f"desktop:{f.stem}",
                    title=name,
                    platform="Steam" if m_steam else "Desktop",
                    launch_cmd=clean_exec,
                    exec_path=clean_exec,
                    process_hint=name,
                    cover_path=cover,
                    hero_path=cover,
                    icon_path=icon,
                )
            )
    return games


def suggest_profile_for_game(
    title: str, process_hint: str, profiles: list[GameProfile]
) -> str:
    """Heuristically pick the best matching Anti-Drift profile id for a game."""
    hay = f"{title} {process_hint}".lower()
    available = {p.id: p for p in profiles}

    for p in profiles:
        proc = (p.auto_process or "").strip().lower()
        if proc and (proc in hay or proc in hay.replace(" ", "")):
            return p.id

    if "rocket" in hay and "league" in hay and "rocket_league" in available:
        return "rocket_league"
    if "geometry" in hay and "dash" in hay and "geometry_dash" in available:
        return "geometry_dash"
    if any(k in hay for k in ("forza", "encore", "assetto", "f1 ", "dirt", "rally", "racing", "need for speed")):
        if "racing_gamepad" in available:
            return "racing_gamepad"
    if any(k in hay for k in ("overwatch", "fortnite", "call of duty", "warzone", "mw3", "valorant", "counter-strike", "apex")):
        if "fps_shooters" in available:
            return "fps_shooters"
    return "default" if "default" in available else (profiles[0].id if profiles else "default")


def discover_games(
    profiles: list[GameProfile] | None = None,
    prefs: BigPicturePrefs | None = None,
    steam_roots: list[Path] | None = None,
    heroic_roots: list[Path] | None = None,
    desktop_dirs: list[Path] | None = None,
) -> list[GameEntry]:
    """Scan Steam, Heroic, desktop game shortcuts and custom user games."""
    prefs = load_big_picture_prefs() if prefs is None else prefs
    profiles = profiles or []

    steam_games, steam_appids = _scan_steam_games(steam_roots=steam_roots)
    heroic_games = _scan_heroic_games(heroic_roots=heroic_roots)
    desktop_games = _scan_desktop_games(steam_appids, desktop_dirs=desktop_dirs)

    combined: list[GameEntry] = []
    seen_ids: set[str] = set()
    for g in [*steam_games, *heroic_games, *desktop_games]:
        if g.id in seen_ids:
            continue
        seen_ids.add(g.id)
        combined.append(g)

    for idx, cg in enumerate(prefs.custom_games):
        gid = cg.get("id") or f"custom:{idx}_{abs(hash(cg.get('title', ''))) % 99999}"
        if gid in seen_ids:
            continue
        seen_ids.add(gid)
        combined.append(
            GameEntry(
                id=gid,
                title=cg.get("title", "Juego personalizado"),
                platform=cg.get("platform") or "Custom",
                launch_cmd=cg.get("launch_cmd", ""),
                exec_path=cg.get("launch_cmd", ""),
                process_hint=cg.get("process_hint") or cg.get("title", ""),
                cover_path=cg.get("cover_path", ""),
                hero_path=cg.get("cover_path", ""),
                icon_path=cg.get("icon_path", ""),
                custom=True,
            )
        )

    favs = set(prefs.favorites)
    for g in combined:
        g.favorite = g.id in favs
        g.profile_id = prefs.game_profiles.get(g.id) or suggest_profile_for_game(
            g.title, g.process_hint, profiles
        )
        g.mangohud = bool(prefs.game_mangohud.get(g.id, False))
        if g.id in prefs.last_played_ts:
            g.last_played = max(g.last_played, int(prefs.last_played_ts[g.id]))

    combined.sort(key=lambda g: (0 if g.favorite else 1, -g.last_played, g.title.lower()))
    return combined


def launch_game(
    entry: GameEntry,
    mh_cfg: MangoHudConfig | None = None,
    wrap_mangohud: bool = False,
) -> tuple[bool, str]:
    """Launch a game command cleanly, optionally wrapping native binaries with MangoHud."""
    cmd = (entry.launch_cmd or "").strip()
    if not cmd:
        return False, "Este juego no tiene comando de lanzamiento."

    if wrap_mangohud and mh_cfg is not None and "://" not in cmd and not cmd.startswith("steam "):
        ok, msg = launch_command_with_mangohud(cmd, mh_cfg)
        if ok:
            return True, f"Iniciando {entry.title} con MangoHud"
        # Fall back to normal launch if MangoHud isn't installed
        if "no está instalado" not in msg.lower():
            return False, msg

    try:
        parts = shlex.split(cmd)
    except ValueError:
        parts = cmd.split()
    if not parts:
        return False, "Comando vacío."

    env = os.environ.copy()
    if wrap_mangohud:
        env["MANGOHUD"] = "1"

    try:
        subprocess.Popen(
            parts,
            cwd=entry.install_dir if entry.install_dir and Path(entry.install_dir).is_dir() else None,
            env=env,
            start_new_session=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return True, f"Iniciando {entry.title}..."
    except OSError as exc:
        return False, f"No se pudo abrir {entry.title}: {exc}"


def record_game_launched(prefs: BigPicturePrefs, game_id: str) -> None:
    """Update last-played timestamp in preferences."""
    prefs.last_played_ts[game_id] = int(time.time())
    save_big_picture_prefs(prefs)
