"""macOS Tahoe Liquid Glass Big Picture Mode for Anti-Drift Studio."""

from __future__ import annotations

from .game_library import (
    BigPicturePrefs,
    GameEntry,
    discover_games,
    launch_game,
    load_big_picture_prefs,
    save_big_picture_prefs,
    suggest_profile_for_game,
)
from .window import BigPictureWindow

__all__ = [
    "BigPicturePrefs",
    "BigPictureWindow",
    "GameEntry",
    "discover_games",
    "launch_game",
    "load_big_picture_prefs",
    "save_big_picture_prefs",
    "suggest_profile_for_game",
]
