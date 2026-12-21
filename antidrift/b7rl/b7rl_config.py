"""B7RL Rocket League HUD configuration schema, presets, and JSON persistence (pure stdlib)."""

from __future__ import annotations

import copy
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

B7RL_CONFIG_DIR = Path.home() / ".config" / "b7rl"
B7RL_HUD_CONFIG_PATH = B7RL_CONFIG_DIR / "hud-config.json"
B7RL_PREFS_PATH = B7RL_CONFIG_DIR / "studio-prefs.json"

_HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")

HUD_LAYER_META: tuple[dict[str, Any], ...] = (
    {"id": "scorebug", "label": "Marcador Superior + Ticker", "short": "Marcador", "transient": False},
    {"id": "bluePanel", "label": "Barras Boost Azul", "short": "Boost Azul", "transient": False},
    {"id": "orangePanel", "label": "Barras Boost Naranja", "short": "Boost Naranja", "transient": False},
    {"id": "playerCard", "label": "Tarjeta de Jugador", "short": "Jugador", "transient": False},
    {"id": "boostGauge", "label": "Medidor de Boost", "short": "Boost", "transient": False},
    {"id": "kickoff", "label": "Contador Kickoff (3-2-1-GO)", "short": "Kickoff", "transient": True},
    {"id": "accolades", "label": "Avisos (Epic Save, Shot, Poste)", "short": "Avisos", "transient": True},
    {"id": "goalBanner", "label": "Aviso de Gol", "short": "Gol", "transient": True},
    {"id": "teamIntro", "label": "Presentación de Equipos VS", "short": "Intro VS", "transient": True},
    {"id": "scoreboard", "label": "Scoreboard (Tab / Cuadrado)", "short": "Scoreboard", "transient": True},
    {"id": "lobbyFeed", "label": "Killfeed Demos / Lobby", "short": "Killfeed / Demos", "transient": True},
)

HUD_LAYER_IDS: tuple[str, ...] = tuple(str(m["id"]) for m in HUD_LAYER_META)
TRANSIENT_LAYER_IDS: frozenset[str] = frozenset(
    str(m["id"]) for m in HUD_LAYER_META if m.get("transient")
)

SCOREBOARD_BTN_OPTIONS: tuple[tuple[str, str], ...] = (
    ("307", "Cuadrado / X (#307 · Defecto)"),
    ("308", "Triángulo / Y (#308)"),
    ("305", "Círculo / B (#305)"),
    ("304", "Cruz / A (#304)"),
    ("310", "LB / L1 (#310)"),
    ("311", "RB / R1 (#311)"),
    ("314", "Share / View (#314)"),
)


def _clamp(val: Any, lo: float, hi: float, fallback: float) -> float:
    try:
        n = float(val)
    except (TypeError, ValueError):
        return fallback
    if n != n:  # NaN check
        return fallback
    return max(lo, min(hi, n))


def _clean_hex(val: Any, fallback: str) -> str:
    if isinstance(val, str):
        s = val.strip()
        if _HEX_RE.match(s):
            return s
    return fallback


@dataclass
class B7rlLayerConfig:
    """Position, scale, visibility, and optional per-layer opacity for one HUD element."""

    x: int = 0
    y: int = 0
    scale: float = 1.0
    visible: bool = True
    opacity: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "x": int(self.x),
            "y": int(self.y),
            "scale": round(float(self.scale), 2),
            "visible": bool(self.visible),
            "opacity": None if self.opacity is None else round(float(self.opacity), 2),
        }

    def copy(self) -> B7rlLayerConfig:
        return B7rlLayerConfig(
            x=self.x,
            y=self.y,
            scale=self.scale,
            visible=self.visible,
            opacity=self.opacity,
        )


def default_layers() -> dict[str, B7rlLayerConfig]:
    """Return fresh default B7rlLayerConfig map for all 11 HUD layers."""
    return {lid: B7rlLayerConfig() for lid in HUD_LAYER_IDS}


@dataclass
class B7rlHudConfig:
    """Full Rocket League HUD customization config matching b7rl/hudConfig.ts."""

    color_mode: str = "auto"  # "auto" | "custom"
    blue_override: str = "#1873FF"
    orange_override: str = "#F97316"
    accent_color: str = "#10b981"
    panel_bg_color: str = "#0b0d0c"
    panel_opacity: float = 0.64
    scoreboard_opacity: float = 0.52
    glow_intensity: float = 1.0
    skew_angle: int = 10

    global_scale: float = 1.0
    safe_margin: int = 0
    boost_style: str = "ring"  # "ring" | "bar" | "compact"
    team_panels_position: str = "top"  # "top" | "below-chat" | "middle"

    layers: dict[str, B7rlLayerConfig] = field(default_factory=default_layers)

    show_ticker: bool = True
    show_replay_frame: bool = True
    show_replay_stinger: bool = True
    hide_in_training: bool = False
    streamer_mode: bool = False

    custom_blue_name: str = ""
    custom_blue_tag: str = ""
    custom_orange_name: str = ""
    custom_orange_tag: str = ""
    ticker_text: str = "B7RL • Powered by b7 software"
    goal_text_template: str = "{PLAYER} ¡ANOTÓ!"
    team_intro_duration_ms: int = 4200
    accolade_duration_ms: int = 1860
    animations_enabled: bool = True
    stinger_style: str = "3d-blender"  # "3d-blender" | "minimal" | "off"

    def copy(self) -> B7rlHudConfig:
        dup = copy.copy(self)
        dup.layers = {k: v.copy() for k, v in self.layers.items()}
        return dup

    def to_b7rl_dict(self) -> dict[str, Any]:
        """Serialize using exact camelCase JSON keys expected by b7rl-overlay."""
        return {
            "colorMode": self.color_mode,
            "blueOverride": self.blue_override,
            "orangeOverride": self.orange_override,
            "accentColor": self.accent_color,
            "panelBgColor": self.panel_bg_color,
            "panelOpacity": round(float(self.panel_opacity), 2),
            "scoreboardOpacity": round(float(self.scoreboard_opacity), 2),
            "glowIntensity": round(float(self.glow_intensity), 2),
            "skewAngle": int(self.skew_angle),
            "globalScale": round(float(self.global_scale), 2),
            "safeMargin": int(self.safe_margin),
            "boostStyle": self.boost_style,
            "teamPanelsPosition": self.team_panels_position,
            "layers": {
                lid: self.layers.get(lid, B7rlLayerConfig()).to_dict()
                for lid in HUD_LAYER_IDS
            },
            "showTicker": bool(self.show_ticker),
            "showReplayFrame": bool(self.show_replay_frame),
            "showReplayStinger": bool(self.show_replay_stinger),
            "hideInTraining": bool(self.hide_in_training),
            "streamerMode": bool(self.streamer_mode),
            "customBlueName": self.custom_blue_name,
            "customBlueTag": self.custom_blue_tag,
            "customOrangeName": self.custom_orange_name,
            "customOrangeTag": self.custom_orange_tag,
            "tickerText": self.ticker_text,
            "goalTextTemplate": self.goal_text_template,
            "teamIntroDurationMs": int(self.team_intro_duration_ms),
            "accoladeDurationMs": int(self.accolade_duration_ms),
            "animationsEnabled": bool(self.animations_enabled),
            "stingerStyle": self.stinger_style,
        }


def normalize_hud_config(raw: Any) -> B7rlHudConfig:
    """Validate and normalize raw JSON dict into a clamped B7rlHudConfig."""
    obj = raw if isinstance(raw, dict) else {}
    defaults = B7rlHudConfig()
    raw_layers = obj.get("layers") if isinstance(obj.get("layers"), dict) else {}

    layers = default_layers()
    for lid in HUD_LAYER_IDS:
        src = raw_layers.get(lid) if isinstance(raw_layers.get(lid), dict) else {}
        op_raw = src.get("opacity")
        layers[lid] = B7rlLayerConfig(
            x=int(round(_clamp(src.get("x"), -1600, 1600, 0))),
            y=int(round(_clamp(src.get("y"), -950, 950, 0))),
            scale=round(_clamp(src.get("scale"), 0.45, 2.2, 1.0), 2),
            visible=src["visible"] if isinstance(src.get("visible"), bool) else True,
            opacity=(
                None
                if op_raw is None
                else round(_clamp(op_raw, 0.1, 1.0, 0.7), 2)
            ),
        )

    ticker = obj.get("tickerText")
    ticker_val = (
        ticker[:90]
        if isinstance(ticker, str) and ticker.strip()
        else defaults.ticker_text
    )
    goal_tpl = obj.get("goalTextTemplate")
    goal_val = (
        goal_tpl[:48]
        if isinstance(goal_tpl, str) and goal_tpl.strip()
        else defaults.goal_text_template
    )

    return B7rlHudConfig(
        color_mode="custom" if obj.get("colorMode") == "custom" else "auto",
        blue_override=_clean_hex(obj.get("blueOverride"), defaults.blue_override),
        orange_override=_clean_hex(obj.get("orangeOverride"), defaults.orange_override),
        accent_color=_clean_hex(obj.get("accentColor"), defaults.accent_color),
        panel_bg_color=_clean_hex(obj.get("panelBgColor"), defaults.panel_bg_color),
        panel_opacity=round(_clamp(obj.get("panelOpacity"), 0.2, 0.95, defaults.panel_opacity), 2),
        scoreboard_opacity=round(
            _clamp(obj.get("scoreboardOpacity"), 0.2, 0.92, defaults.scoreboard_opacity), 2
        ),
        glow_intensity=round(_clamp(obj.get("glowIntensity"), 0.0, 1.5, defaults.glow_intensity), 2),
        skew_angle=int(round(_clamp(obj.get("skewAngle"), 0, 14, defaults.skew_angle))),
        global_scale=round(_clamp(obj.get("globalScale"), 0.65, 1.4, defaults.global_scale), 2),
        safe_margin=int(round(_clamp(obj.get("safeMargin"), 0, 48, defaults.safe_margin))),
        boost_style=(
            obj["boostStyle"] if obj.get("boostStyle") in ("bar", "compact") else "ring"
        ),
        team_panels_position=(
            obj["teamPanelsPosition"]
            if obj.get("teamPanelsPosition") in ("below-chat", "middle")
            else "top"
        ),
        layers=layers,
        show_ticker=(
            obj["showTicker"] if isinstance(obj.get("showTicker"), bool) else defaults.show_ticker
        ),
        show_replay_frame=(
            obj["showReplayFrame"]
            if isinstance(obj.get("showReplayFrame"), bool)
            else defaults.show_replay_frame
        ),
        show_replay_stinger=(
            obj["showReplayStinger"]
            if isinstance(obj.get("showReplayStinger"), bool)
            else defaults.show_replay_stinger
        ),
        hide_in_training=(
            obj["hideInTraining"]
            if isinstance(obj.get("hideInTraining"), bool)
            else defaults.hide_in_training
        ),
        streamer_mode=bool(obj.get("streamerMode", False)),
        custom_blue_name=(
            obj["customBlueName"][:32] if isinstance(obj.get("customBlueName"), str) else ""
        ),
        custom_blue_tag=(
            obj["customBlueTag"][:6] if isinstance(obj.get("customBlueTag"), str) else ""
        ),
        custom_orange_name=(
            obj["customOrangeName"][:32] if isinstance(obj.get("customOrangeName"), str) else ""
        ),
        custom_orange_tag=(
            obj["customOrangeTag"][:6] if isinstance(obj.get("customOrangeTag"), str) else ""
        ),
        ticker_text=ticker_val,
        goal_text_template=goal_val,
        team_intro_duration_ms=int(
            round(_clamp(obj.get("teamIntroDurationMs"), 2000, 7000, defaults.team_intro_duration_ms))
        ),
        accolade_duration_ms=int(
            round(_clamp(obj.get("accoladeDurationMs"), 1200, 3000, defaults.accolade_duration_ms))
        ),
        animations_enabled=(
            obj["animationsEnabled"]
            if isinstance(obj.get("animationsEnabled"), bool)
            else defaults.animations_enabled
        ),
        stinger_style=(
            obj["stingerStyle"]
            if obj.get("stingerStyle") in ("minimal", "off")
            else "3d-blender"
        ),
    )


HUD_PRESETS: tuple[dict[str, Any], ...] = (
    {
        "id": "b7rl-official",
        "name": "B7RL Oficial",
        "description": "Distribución clásica esports con colores dinámicos del partido y logo 3D Blender.",
        "patch": {},
    },
    {
        "id": "ranked-clean",
        "name": "Ranked Minimal",
        "description": "Oculta barras laterales y ticker; deja espacio para chat y oculta HUD en Training.",
        "patch": {
            "panelOpacity": 0.50,
            "scoreboardOpacity": 0.45,
            "showTicker": False,
            "teamPanelsPosition": "below-chat",
            "boostStyle": "compact",
            "hideInTraining": True,
            "layers": {
                "bluePanel": {"visible": False},
                "orangePanel": {"visible": False},
                "lobbyFeed": {"visible": False},
                "scorebug": {"scale": 0.90},
                "playerCard": {"scale": 0.88},
                "boostGauge": {"scale": 0.95},
            },
        },
    },
    {
        "id": "esports-broadcast",
        "name": "Broadcast OBS",
        "description": "Máxima visibilidad para stream: paneles sólidos, ticker, Intro VS y Stinger 3D.",
        "patch": {
            "panelOpacity": 0.82,
            "scoreboardOpacity": 0.72,
            "glowIntensity": 1.25,
            "showTicker": True,
            "showReplayFrame": True,
            "showReplayStinger": True,
            "stingerStyle": "3d-blender",
            "boostStyle": "ring",
            "layers": {
                "boostGauge": {"scale": 1.10},
                "scorebug": {"scale": 1.05},
            },
        },
    },
    {
        "id": "emerald-street",
        "name": "B7 Street Emerald",
        "description": "Paleta firma b7 software (esmeralda vs ámbar) con boost barra inclinada grande.",
        "patch": {
            "colorMode": "custom",
            "blueOverride": "#059669",
            "orangeOverride": "#f59e0b",
            "accentColor": "#10b981",
            "boostStyle": "bar",
            "skewAngle": 12,
            "glowIntensity": 1.15,
            "layers": {
                "boostGauge": {"scale": 1.15},
            },
        },
    },
)


def apply_hud_preset(preset_id: str, streamer_mode: bool = False) -> B7rlHudConfig:
    """Build a normalized B7rlHudConfig from a preset ID, preserving streamer_mode."""
    preset = next((p for p in HUD_PRESETS if p["id"] == preset_id), None)
    if preset is None:
        cfg = B7rlHudConfig()
        cfg.streamer_mode = bool(streamer_mode)
        return cfg

    raw = B7rlHudConfig().to_b7rl_dict()
    patch = preset.get("patch") or {}
    for k, v in patch.items():
        if k == "layers" and isinstance(v, dict):
            for lid, lpatch in v.items():
                if lid in raw["layers"] and isinstance(lpatch, dict):
                    raw["layers"][lid].update(lpatch)
        else:
            raw[k] = v
    raw["streamerMode"] = bool(streamer_mode)
    return normalize_hud_config(raw)


def _resolve_b7rl_dir(path: Path | None = None, filename: str = "hud-config.json") -> Path:
    if path is not None:
        return path
    xdg = os.environ.get("XDG_CONFIG_HOME", "").strip()
    base = Path(xdg) if xdg else (Path.home() / ".config")
    return base / "b7rl" / filename


def load_hud_config(path: Path | None = None) -> B7rlHudConfig:
    """Read ~/.config/b7rl/hud-config.json cleanly (defaults if missing/corrupt)."""
    target = _resolve_b7rl_dir(path, "hud-config.json")
    if not target.exists():
        return B7rlHudConfig()
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        return normalize_hud_config(data)
    except (OSError, ValueError, TypeError):
        return B7rlHudConfig()


def save_hud_config(cfg: B7rlHudConfig, path: Path | None = None) -> Path:
    """Atomically write ~/.config/b7rl/hud-config.json with pretty JSON."""
    target = _resolve_b7rl_dir(path, "hud-config.json")
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".json.tmp")
    tmp.write_text(
        json.dumps(cfg.to_b7rl_dict(), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    tmp.replace(target)
    return target


@dataclass
class B7rlOverlayPrefs:
    """Anti-Drift Studio wrapper preferences for launching b7rl-overlay."""

    scoreboard_btn: str = "307"
    ui_port: int = 49125
    repo_dir: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "scoreboard_btn": str(self.scoreboard_btn or "307"),
            "ui_port": int(self.ui_port or 49125),
            "repo_dir": str(self.repo_dir or ""),
        }


def load_b7rl_prefs(path: Path | None = None) -> B7rlOverlayPrefs:
    """Load wrapper preferences from ~/.config/b7rl/studio-prefs.json."""
    target = _resolve_b7rl_dir(path, "studio-prefs.json")
    if not target.exists():
        return B7rlOverlayPrefs()
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return B7rlOverlayPrefs()
        port = int(raw.get("ui_port", 49125) or 49125)
        if not (1024 <= port <= 65535):
            port = 49125
        return B7rlOverlayPrefs(
            scoreboard_btn=str(raw.get("scoreboard_btn") or "307").strip() or "307",
            ui_port=port,
            repo_dir=str(raw.get("repo_dir") or "").strip(),
        )
    except (OSError, ValueError, TypeError):
        return B7rlOverlayPrefs()


def save_b7rl_prefs(prefs: B7rlOverlayPrefs, path: Path | None = None) -> Path:
    """Persist wrapper preferences to ~/.config/b7rl/studio-prefs.json."""
    target = _resolve_b7rl_dir(path, "studio-prefs.json")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(prefs.to_dict(), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return target
