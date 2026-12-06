"""Central UI theme registry.

Every widget that paints custom colors or uses an inline stylesheet must read
its colors from here (``theme.color("role")`` / ``theme.current()``) and, if it
caches colors or inline QSS, subscribe via ``theme.on_change(callback)`` so it
re-applies itself when the user switches themes at runtime.

Pure-Python (no Qt import) so headless cores can import it safely.
"""

from __future__ import annotations

from typing import Callable

UI_THEME_OPTIONS: tuple[tuple[str, str], ...] = (
    ("solid_dark", "Oscuro Sólido (Antigravity)"),
    ("graphite_orange", "Grafito Industrial (Naranja)"),
    ("nord_slate", "Nord Polar"),
    ("crimson_oled", "Negro OLED (Carmesí)"),
    ("esmeralda", "Esmeralda Clásico"),
)

# Roles:
#   win_bg / card_bg / header_bg / inset_bg / panel_bg  -> surfaces (dark -> light)
#   btn_bg / btn_hover / border / border_hover          -> controls
#   text / text_soft / muted / disabled                 -> foregrounds
#   accent / accent_hover / accent_bright               -> primary accent
#   accent_dim_bg / accent_dim_fg                       -> tinted accent chips
#   accent2 / accent3                                   -> secondary harmonious accents (charts, knobs)
#   ok / warn / err                                     -> semantic status colors
#   status_bg                                           -> status bar
#   knob_cap_hi / knob_cap_lo                           -> custom painted knob gradients
UI_THEMES: dict[str, dict[str, str]] = {
    "solid_dark": {
        "win_bg": "#0B0B0C",
        "card_bg": "#131315",
        "header_bg": "#101012",
        "inset_bg": "#080809",
        "panel_bg": "#0E0E10",
        "btn_bg": "#1A1A1D",
        "btn_hover": "#242428",
        "border": "#252528",
        "border_hover": "#3A3A3F",
        "text": "#EDEDEF",
        "text_soft": "#D4D4D8",
        "muted": "#9A9AA0",
        "disabled": "#52525B",
        "accent": "#3B82F6",
        "accent_hover": "#2563EB",
        "accent_bright": "#60A5FA",
        "accent_dim_bg": "#1D1D21",
        "accent_dim_fg": "#F4F4F5",
        "accent2": "#A78BFA",
        "accent3": "#22D3EE",
        "ok": "#34D399",
        "warn": "#FBBF24",
        "err": "#F87171",
        "status_bg": "#080809",
        "knob_cap_hi": "#2A2A2F",
        "knob_cap_lo": "#141416",
    },
    "graphite_orange": {
        "win_bg": "#141416",
        "card_bg": "#1C1C20",
        "header_bg": "#18181B",
        "inset_bg": "#111113",
        "panel_bg": "#16161A",
        "btn_bg": "#232328",
        "btn_hover": "#2D2D34",
        "border": "#2D2D34",
        "border_hover": "#42424D",
        "text": "#F4F4F5",
        "text_soft": "#D4D4D8",
        "muted": "#A1A1AA",
        "disabled": "#52525B",
        "accent": "#EA580C",
        "accent_hover": "#C2410C",
        "accent_bright": "#FB923C",
        "accent_dim_bg": "#2B1810",
        "accent_dim_fg": "#FDBA74",
        "accent2": "#FACC15",
        "accent3": "#F87171",
        "ok": "#4ADE80",
        "warn": "#FBBF24",
        "err": "#F87171",
        "status_bg": "#111113",
        "knob_cap_hi": "#34343B",
        "knob_cap_lo": "#1A1A1E",
    },
    "nord_slate": {
        "win_bg": "#242933",
        "card_bg": "#2E3440",
        "header_bg": "#292E39",
        "inset_bg": "#1E222A",
        "panel_bg": "#272C36",
        "btn_bg": "#363D4B",
        "btn_hover": "#434C5E",
        "border": "#3B4252",
        "border_hover": "#4C566A",
        "text": "#ECEFF4",
        "text_soft": "#D8DEE9",
        "muted": "#9AA5B8",
        "disabled": "#4C566A",
        "accent": "#5E81AC",
        "accent_hover": "#4C6A92",
        "accent_bright": "#88C0D0",
        "accent_dim_bg": "#2A3646",
        "accent_dim_fg": "#88C0D0",
        "accent2": "#B48EAD",
        "accent3": "#8FBCBB",
        "ok": "#A3BE8C",
        "warn": "#EBCB8B",
        "err": "#BF616A",
        "status_bg": "#1E222A",
        "knob_cap_hi": "#434C5E",
        "knob_cap_lo": "#2E3440",
    },
    "crimson_oled": {
        "win_bg": "#09090B",
        "card_bg": "#121216",
        "header_bg": "#0E0E12",
        "inset_bg": "#070709",
        "panel_bg": "#0C0C0F",
        "btn_bg": "#18181E",
        "btn_hover": "#22222A",
        "border": "#27272A",
        "border_hover": "#3F3F46",
        "text": "#FAFAFA",
        "text_soft": "#D4D4D8",
        "muted": "#A1A1AA",
        "disabled": "#52525B",
        "accent": "#E11D48",
        "accent_hover": "#BE123C",
        "accent_bright": "#FB7185",
        "accent_dim_bg": "#2C1019",
        "accent_dim_fg": "#FDA4AF",
        "accent2": "#F472B6",
        "accent3": "#FB923C",
        "ok": "#34D399",
        "warn": "#FBBF24",
        "err": "#FB7185",
        "status_bg": "#070709",
        "knob_cap_hi": "#26262C",
        "knob_cap_lo": "#111114",
    },
    "esmeralda": {
        "win_bg": "#090B0E",
        "card_bg": "#0F1318",
        "header_bg": "#0C1014",
        "inset_bg": "#07090C",
        "panel_bg": "#0B0F13",
        "btn_bg": "#141920",
        "btn_hover": "#1B222C",
        "border": "#1E2630",
        "border_hover": "#3B495B",
        "text": "#F8FAFC",
        "text_soft": "#CBD5E1",
        "muted": "#94A3B8",
        "disabled": "#475569",
        "accent": "#059669",
        "accent_hover": "#047857",
        "accent_bright": "#10B981",
        "accent_dim_bg": "#0B261E",
        "accent_dim_fg": "#34D399",
        "accent2": "#2DD4BF",
        "accent3": "#38BDF8",
        "ok": "#34D399",
        "warn": "#FBBF24",
        "err": "#F87171",
        "status_bg": "#080A0D",
        "knob_cap_hi": "#1F2730",
        "knob_cap_lo": "#10151B",
    },
}

DEFAULT_THEME = "solid_dark"

_current_id: str = DEFAULT_THEME
_listeners: list[Callable[[dict[str, str]], None]] = []


def resolve(theme_id: str | None) -> dict[str, str]:
    return UI_THEMES.get((theme_id or "").strip().lower(), UI_THEMES[DEFAULT_THEME])


def current_id() -> str:
    return _current_id


def current() -> dict[str, str]:
    return resolve(_current_id)


def color(role: str) -> str:
    t = current()
    return t.get(role, t["text"])


def on_change(cb: Callable[[dict[str, str]], None]) -> None:
    """Register a callback fired with the new palette after every theme switch."""
    if cb not in _listeners:
        _listeners.append(cb)


def set_theme(theme_id: str) -> dict[str, str]:
    global _current_id
    key = (theme_id or "").strip().lower()
    _current_id = key if key in UI_THEMES else DEFAULT_THEME
    pal = current()
    for cb in list(_listeners):
        try:
            cb(pal)
        except RuntimeError:
            # Underlying C++ widget was deleted; drop the stale listener.
            try:
                _listeners.remove(cb)
            except ValueError:
                pass
    return pal


def rgba(hex_color: str, alpha: float) -> str:
    """'#RRGGBB' + alpha(0..1) -> 'rgba(r,g,b,a)' for QSS."""
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return f"rgba({r},{g},{b},{max(0.0, min(1.0, alpha)):.3f})"
