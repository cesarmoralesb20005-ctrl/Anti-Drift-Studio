"""Entry point for Anti-Drift Studio (PySide6)."""

from __future__ import annotations

import argparse
import sys

from PySide6.QtWidgets import QApplication

from antidrift.clips.daemon_client import send_gui_open_clip
from antidrift.main_window import MainWindow
from antidrift.widgets.controller_3d_widget import Controller3DWidget


def main(argv: list[str] | None = None) -> int:
    """Launch the Anti-Drift Studio desktop application."""
    raw_argv = list(sys.argv if argv is None else argv)
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--minimized", action="store_true")
    parser.add_argument("--open-clip", default="")
    parser.add_argument("--big-picture", action="store_true")
    args, qt_args = parser.parse_known_args(raw_argv[1:])

    if args.open_clip:
        if send_gui_open_clip(clip_path=args.open_clip):
            return 0

    Controller3DWidget.ensure_graphics_api()
    app = QApplication([raw_argv[0], *qt_args])
    app.setApplicationName("Anti-Drift Studio")
    app.setOrganizationName("antidrift-studio")
    app.setDesktopFileName("xbox-antidrift-gui")
    app.setQuitOnLastWindowClosed(False)

    window = MainWindow(
        start_reader=True,
        enable_tray=True,
        initial_clip_path=args.open_clip,
    )
    app.setWindowIcon(window.windowIcon())
    if args.big_picture:
        window.open_big_picture()
    elif args.open_clip or not args.minimized:
        window.show()
    elif window._tray is None:
        window.show()

    def _on_last_closed() -> None:
        if not window._profile_store.minimize_to_tray or window._force_quit or window._tray is None:
            app.quit()

    app.lastWindowClosed.connect(_on_last_closed)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
