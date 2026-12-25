"""Strict-validated software mouse profiles persisted safely in JSON.

All values loaded from disk pass strict per-field type checks, range clamping,
and semantic action allowlisting before ever touching ``MouseTabWidget`` or
any hardware driver. Invalid manual edits to JSON fall back safely per field.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
import math
import os
from pathlib import Path
import re
from typing import Any

from .drivers.common import DEFAULT_ATK_BUTTON_ACTIONS, SUPPORTED_ATK_ACTIONS
from .registry import MouseModelSpec
from .x8se import (
    DEFAULT_BUTTON_SLOTS_18,
    DEFAULT_DPI_COLORS,
    DEFAULT_DPI_VALUES,
    MOUSE_BUTTON_ACTIONS,
    X8SEMouseConfig,
    action_to_button_triplet,
    button_triplet_to_action,
    clamp_dpi,
)

# Order matches ATK 6 hardware slots: 0=left, 1=right, 2=middle, 3=back, 4=forward, 5=dpi_bottom
_PROFILE_UI_SLOTS: tuple[int, ...] = (0, 1, 2, 4, 5, 3)

_ALLOWED_PROFILE_ACTIONS: frozenset[str] = frozenset(
    {k for k, _tr, _lbl in MOUSE_BUTTON_ACTIONS} | set(SUPPORTED_ATK_ACTIONS)
)


def default_mouse_profiles_path() -> Path:
    """Return mouse profiles JSON path, honoring ``XDG_CONFIG_HOME``."""
    cfg_root = str(os.environ.get("XDG_CONFIG_HOME", "") or "").strip()
    base = Path(cfg_root) if cfg_root else (Path.home() / ".config")
    return base / "xbox-antidrift-mouse-profiles.json"


def _safe_int(val: Any, default: int, lo: int, hi: int) -> int:
    if isinstance(val, bool):
        return default
    try:
        if isinstance(val, float) and not math.isfinite(val):
            return default
        iv = int(round(float(val))) if isinstance(val, (int, float)) else int(val)
    except (TypeError, ValueError, OverflowError):
        return default
    return max(lo, min(hi, iv))


def _safe_bool(val: Any, default: bool) -> bool:
    return val if isinstance(val, bool) else default


def _safe_rgb(val: Any, default: tuple[int, int, int]) -> tuple[int, int, int]:
    if not isinstance(val, (list, tuple)) or len(val) < 3:
        return default
    return (
        _safe_int(val[0], default[0], 0, 255),
        _safe_int(val[1], default[1], 0, 255),
        _safe_int(val[2], default[2], 0, 255),
    )


def _slugify_id(name: str, existing_ids: set[str]) -> str:
    base = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "perfil"
    base = base[:32]
    cand = base
    n = 2
    while cand in existing_ids:
        cand = f"{base[:27]}_{n}"
        n += 1
    return cand


@dataclass
class MouseProfile:
    """Named software mouse configuration preset with strict clamping."""

    id: str
    name: str
    builtin: bool = False
    dpi_stages: list[int] = field(default_factory=lambda: list(DEFAULT_DPI_VALUES))
    dpi_enabled: list[bool] = field(default_factory=lambda: [True, True, True, True, True, True, False, False])
    dpi_colors: list[tuple[int, int, int]] = field(default_factory=lambda: list(DEFAULT_DPI_COLORS))
    active_dpi_stage: int = 2
    polling_rate_hz: int = 1000
    debounce_ms: int = 8
    sleep_minutes: int = 10
    light_mode: int = 0
    light_brightness: int = 8
    light_breath_speed: int = 6
    light_color: tuple[int, int, int] = (0, 255, 0)
    light_off_seconds: int = 1
    angle_snap: bool = False
    ripple_control: bool = False
    # 6 semantic actions in slot order [left, right, middle, back, forward, dpi]
    button_actions: list[str] = field(default_factory=lambda: list(DEFAULT_ATK_BUTTON_ACTIONS))

    def sanitized(self, *, max_dpi: int = 60000, allowed_rates: tuple[int, ...] = (125, 250, 500, 1000, 2000, 4000, 8000)) -> "MouseProfile":
        """Return a strictly clamped copy safe for UI and hardware drivers."""
        pid = str(self.id or "default").strip()[:40] or "default"
        pname = re.sub(r"\s+", " ", str(self.name or "Perfil")).strip()[:48] or "Perfil"
        dpi_cap = max(800, min(60000, int(max_dpi or 60000)))

        raw_stages = list(self.dpi_stages) if isinstance(self.dpi_stages, (list, tuple)) else []
        stages: list[int] = []
        for idx in range(8):
            fallback = DEFAULT_DPI_VALUES[idx]
            val = _safe_int(raw_stages[idx] if idx < len(raw_stages) else fallback, fallback, 50, dpi_cap)
            step = 10 if val <= 10000 else (50 if val <= 30000 else 100)
            stages.append(max(50, min(dpi_cap, int(round(val / step) * step))))

        raw_en = list(self.dpi_enabled) if isinstance(self.dpi_enabled, (list, tuple)) else []
        default_en = [True, True, True, True, True, True, False, False]
        enabled = [_safe_bool(raw_en[i] if i < len(raw_en) else default_en[i], default_en[i]) for i in range(8)]
        if not any(enabled[:6]):
            enabled[0] = True

        raw_cols = list(self.dpi_colors) if isinstance(self.dpi_colors, (list, tuple)) else []
        colors = [_safe_rgb(raw_cols[i] if i < len(raw_cols) else DEFAULT_DPI_COLORS[i], DEFAULT_DPI_COLORS[i]) for i in range(8)]

        active = _safe_int(self.active_dpi_stage, 2, 1, 8)
        rates = tuple(int(r) for r in (allowed_rates or (125, 250, 500, 1000)))
        raw_rate = _safe_int(self.polling_rate_hz, 1000, 1, 1000000)
        rate = raw_rate if raw_rate in rates else (1000 if 1000 in rates else rates[-1])

        deb = _safe_int(self.debounce_ms, 8, 0, 50)
        deb = max(0, min(50, int(round(deb / 2.0) * 2)))
        sleep_m = _safe_int(self.sleep_minutes, 10, 1, 60)
        l_mode = _safe_int(self.light_mode, 0, 0, 11)
        l_bright = _safe_int(self.light_brightness, 8, 1, 8)
        l_speed = _safe_int(self.light_breath_speed, 6, 1, 8)
        l_col = _safe_rgb(self.light_color, (0, 255, 0))
        l_off = _safe_int(self.light_off_seconds, 1, 1, 60)

        raw_acts = list(self.button_actions) if isinstance(self.button_actions, (list, tuple)) else []
        actions: list[str] = []
        for i in range(6):
            cand = str(raw_acts[i]).strip() if i < len(raw_acts) else DEFAULT_ATK_BUTTON_ACTIONS[i]
            actions.append(cand if cand in _ALLOWED_PROFILE_ACTIONS else DEFAULT_ATK_BUTTON_ACTIONS[i])
        if "left_click" not in actions:
            actions[0] = "left_click"

        return MouseProfile(
            id=pid,
            name=pname,
            builtin=bool(self.builtin),
            dpi_stages=stages,
            dpi_enabled=enabled,
            dpi_colors=colors,
            active_dpi_stage=active,
            polling_rate_hz=rate,
            debounce_ms=deb,
            sleep_minutes=sleep_m,
            light_mode=l_mode,
            light_brightness=l_bright,
            light_breath_speed=l_speed,
            light_color=l_col,
            light_off_seconds=l_off,
            angle_snap=_safe_bool(self.angle_snap, False),
            ripple_control=_safe_bool(self.ripple_control, False),
            button_actions=actions,
        )

    @classmethod
    def from_x8se_config(
        cls,
        profile_id: str,
        name: str,
        cfg: X8SEMouseConfig,
        *,
        builtin: bool = False,
    ) -> "MouseProfile":
        actions = [
            button_triplet_to_action(cfg.buttons[ui_slot]) if ui_slot < len(cfg.buttons) else DEFAULT_ATK_BUTTON_ACTIONS[i]
            for i, ui_slot in enumerate(_PROFILE_UI_SLOTS)
        ]
        # Convert any unrecognized/custom triplet safely to semantic default
        safe_actions = [
            act if act in _ALLOWED_PROFILE_ACTIONS else DEFAULT_ATK_BUTTON_ACTIONS[i]
            for i, act in enumerate(actions)
        ]
        if "left_click" not in safe_actions:
            safe_actions[0] = "left_click"
        return cls(
            id=profile_id,
            name=name,
            builtin=builtin,
            dpi_stages=list(cfg.dpi_stages[:8]),
            dpi_enabled=list(cfg.dpi_enabled[:8]),
            dpi_colors=list(cfg.dpi_colors[:8]),
            active_dpi_stage=int(cfg.active_dpi_stage),
            polling_rate_hz=int(cfg.polling_rate_hz),
            debounce_ms=int(cfg.debounce_ms),
            sleep_minutes=int(cfg.sleep_minutes),
            light_mode=int(cfg.light_mode),
            light_brightness=int(cfg.light_brightness),
            light_breath_speed=int(cfg.light_breath_speed),
            light_color=tuple(cfg.light_color),
            light_off_seconds=int(cfg.light_off_seconds),
            angle_snap=bool(cfg.angle_snap),
            ripple_control=bool(cfg.ripple_control),
            button_actions=safe_actions,
        ).sanitized()

    def to_x8se_config(self, spec: MouseModelSpec, base_cfg: X8SEMouseConfig) -> X8SEMouseConfig:
        """Apply profile safely onto ``base_cfg``, clamped to ``spec`` limits."""
        clean = self.sanitized(max_dpi=spec.max_dpi, allowed_rates=spec.polling_rates)
        btns = list(base_cfg.buttons or DEFAULT_BUTTON_SLOTS_18)
        if len(btns) < 18:
            btns = (btns + list(DEFAULT_BUTTON_SLOTS_18))[:18]
        for i, ui_slot in enumerate(_PROFILE_UI_SLOTS):
            btns[ui_slot] = action_to_button_triplet(clean.button_actions[i], ui_slot)

        stages = list(clean.dpi_stages)
        if spec.driver_id == "x8se":
            stages = [clamp_dpi(v) for v in stages]
            debounce = max(4, min(50, clean.debounce_ms))
        else:
            debounce = max(0, min(50, clean.debounce_ms))

        out = X8SEMouseConfig(
            dpi_stages=stages,
            dpi_enabled=list(clean.dpi_enabled),
            dpi_colors=list(clean.dpi_colors),
            active_dpi_stage=clean.active_dpi_stage,
            polling_rate_hz=clean.polling_rate_hz,
            debounce_ms=debounce,
            sleep_minutes=clean.sleep_minutes,
            light_mode=clean.light_mode,
            light_brightness=clean.light_brightness,
            light_breath_speed=clean.light_breath_speed,
            light_color=clean.light_color,
            light_off_seconds=clean.light_off_seconds,
            angle_snap=clean.angle_snap,
            ripple_control=clean.ripple_control,
            buttons=btns,
            selected_mouse_model=spec.model_id,
            mouse_3d_colors=dict(base_cfg.mouse_3d_colors or {}),
        )
        return out.normalized() if spec.driver_id == "x8se" else out


def default_mouse_profiles() -> list[MouseProfile]:
    """Built-in starter mouse profiles."""
    return [
        MouseProfile(
            id="default",
            name="Estándar / Escritorio",
            builtin=True,
            dpi_stages=[800, 1600, 2400, 3200, 6400, 12800, 800, 800],
            active_dpi_stage=2,
            polling_rate_hz=1000,
            debounce_ms=8,
            sleep_minutes=10,
            light_mode=0,
            angle_snap=False,
            ripple_control=False,
        ).sanitized(),
        MouseProfile(
            id="fps_esports",
            name="Shooter Competitivo",
            builtin=True,
            dpi_stages=[400, 800, 1600, 3200, 800, 800, 800, 800],
            dpi_enabled=[True, True, True, False, False, False, False, False],
            active_dpi_stage=2,
            polling_rate_hz=8000,  # Clamped automatically to 1000 Hz on 1K models like X8 SE
            debounce_ms=4,
            sleep_minutes=15,
            light_mode=0,
            angle_snap=False,
            ripple_control=False,
        ).sanitized(),
        MouseProfile(
            id="battery_saver",
            name="Ahorro / Oficina",
            builtin=True,
            dpi_stages=[800, 1600, 2400, 800, 800, 800, 800, 800],
            dpi_enabled=[True, True, True, False, False, False, False, False],
            active_dpi_stage=2,
            polling_rate_hz=250,
            debounce_ms=10,
            sleep_minutes=3,
            light_mode=0,
            angle_snap=False,
            ripple_control=True,
        ).sanitized(),
    ]


@dataclass
class MouseProfileStore:
    """Collection of validated software mouse profiles and current active ID."""

    active_id: str = "default"
    profiles: list[MouseProfile] = field(default_factory=default_mouse_profiles)

    def active_profile(self) -> MouseProfile:
        for p in self.profiles:
            if p.id == self.active_id:
                return p
        return self.profiles[0]

    def create_from_config(self, name: str, cfg: X8SEMouseConfig) -> MouseProfile:
        existing = {p.id for p in self.profiles}
        pid = _slugify_id(name, existing)
        prof = MouseProfile.from_x8se_config(pid, name, cfg, builtin=False)
        self.profiles.append(prof)
        self.active_id = prof.id
        return prof

    def update_profile_from_config(self, profile_id: str, cfg: X8SEMouseConfig) -> MouseProfile | None:
        for idx, cur in enumerate(self.profiles):
            if cur.id == profile_id:
                updated = MouseProfile.from_x8se_config(cur.id, cur.name, cfg, builtin=cur.builtin)
                self.profiles[idx] = updated
                return updated
        return None

    def delete_profile(self, profile_id: str) -> bool:
        if len(self.profiles) <= 1:
            return False
        for idx, p in enumerate(self.profiles):
            if p.id == profile_id and not p.builtin:
                del self.profiles[idx]
                if self.active_id == profile_id:
                    self.active_id = self.profiles[0].id
                return True
        return False


def sanitize_mouse_profile_dict(raw: Any) -> MouseProfile | None:
    """Validate and clamp one raw JSON dict into a safe ``MouseProfile``."""
    if not isinstance(raw, dict):
        return None
    pid = str(raw.get("id", "") or "").strip()
    name = str(raw.get("name", "") or "").strip()
    if not pid or not name:
        return None
    return MouseProfile(
        id=pid,
        name=name,
        builtin=bool(raw.get("builtin", False)) if isinstance(raw.get("builtin", False), bool) else False,
        dpi_stages=raw.get("dpi_stages", list(DEFAULT_DPI_VALUES)),
        dpi_enabled=raw.get("dpi_enabled", [True] * 6 + [False, False]),
        dpi_colors=raw.get("dpi_colors", list(DEFAULT_DPI_COLORS)),
        active_dpi_stage=raw.get("active_dpi_stage", 2),
        polling_rate_hz=raw.get("polling_rate_hz", 1000),
        debounce_ms=raw.get("debounce_ms", 8),
        sleep_minutes=raw.get("sleep_minutes", 10),
        light_mode=raw.get("light_mode", 0),
        light_brightness=raw.get("light_brightness", 8),
        light_breath_speed=raw.get("light_breath_speed", 6),
        light_color=raw.get("light_color", [0, 255, 0]),
        light_off_seconds=raw.get("light_off_seconds", 1),
        angle_snap=raw.get("angle_snap", False),
        ripple_control=raw.get("ripple_control", False),
        button_actions=raw.get("button_actions", list(DEFAULT_ATK_BUTTON_ACTIONS)),
    ).sanitized()


def load_mouse_profile_store(path: Path | None = None) -> MouseProfileStore:
    """Load mouse profiles JSON with strict sanitization, falling back safely if malformed."""
    target = path or default_mouse_profiles_path()
    defaults = default_mouse_profiles()
    if not target.exists():
        return MouseProfileStore(active_id=defaults[0].id, profiles=defaults)
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return MouseProfileStore(active_id=defaults[0].id, profiles=defaults)
    if not isinstance(raw, dict):
        return MouseProfileStore(active_id=defaults[0].id, profiles=defaults)

    loaded: list[MouseProfile] = []
    seen_ids: set[str] = set()
    raw_list = raw.get("profiles", [])
    if isinstance(raw_list, list):
        for item in raw_list[:32]:
            p = sanitize_mouse_profile_dict(item)
            if p is not None and p.id not in seen_ids:
                seen_ids.add(p.id)
                loaded.append(p)
    if not loaded:
        loaded = defaults

    active_id = str(raw.get("active_id", "") or loaded[0].id)
    if active_id not in {p.id for p in loaded}:
        active_id = loaded[0].id
    return MouseProfileStore(active_id=active_id, profiles=loaded)


def save_mouse_profile_store(store: MouseProfileStore, path: Path | None = None) -> None:
    """Persist sanitized mouse profile store atomically."""
    target = path or default_mouse_profiles_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    clean_profiles = [p.sanitized() for p in store.profiles[:32]] or default_mouse_profiles()
    active_id = store.active_id if store.active_id in {p.id for p in clean_profiles} else clean_profiles[0].id
    payload = {
        "active_id": active_id,
        "profiles": [asdict(p) for p in clean_profiles],
    }
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(target)
