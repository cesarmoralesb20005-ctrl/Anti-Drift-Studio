"""Shared smooth Qt animation helpers for Mouse Studio widgets and dialogs."""

from __future__ import annotations

import os
from typing import Callable

from PySide6.QtCore import QEasingCurve, QParallelAnimationGroup, QPoint, QPropertyAnimation, QRect, QTimer
from PySide6.QtWidgets import QDialog, QGraphicsOpacityEffect, QWidget


def _animations_disabled() -> bool:
    return os.environ.get("QT_QPA_PLATFORM", "").strip().lower() == "offscreen"


def _ensure_opacity_effect(widget: QWidget) -> QGraphicsOpacityEffect:
    eff = getattr(widget, "_ad_opacity_eff", None)
    if eff is None:
        eff = QGraphicsOpacityEffect(widget)
        eff.setOpacity(1.0)
        eff.setEnabled(False)
        widget.setGraphicsEffect(eff)
        setattr(widget, "_ad_opacity_eff", eff)
    return eff


def stop_panel_animation(widget: QWidget) -> None:
    """Stop any running panel transition cleanly without leaving dangling effects."""
    timer = getattr(widget, "_ad_delay_timer", None)
    if timer is not None:
        timer.stop()
        timer.deleteLater()
        setattr(widget, "_ad_delay_timer", None)
    grp = getattr(widget, "_ad_anim_group", None)
    if grp is not None:
        grp.stop()
        grp.deleteLater()
        setattr(widget, "_ad_anim_group", None)


def animate_panel_visibility(
    widget: QWidget,
    show: bool,
    *,
    target_rect: QRect | None = None,
    slide_dx: int = 0,
    slide_dy: int = 0,
    duration_ms: int = 220,
    delay_ms: int = 0,
    on_hidden: Callable[[], None] | None = None,
) -> None:
    """Smoothly fade + slide a child panel or floating card in or out."""
    setattr(widget, "_ad_target_visible", bool(show))
    stop_panel_animation(widget)

    eff = _ensure_opacity_effect(widget)
    rect = QRect(target_rect) if target_rect is not None else QRect(widget.geometry())

    if _animations_disabled() or duration_ms <= 0:
        eff.setEnabled(False)
        eff.setOpacity(1.0 if show else 0.0)
        if target_rect is not None:
            widget.setGeometry(rect)
        widget.setVisible(bool(show))
        if not show and on_hidden is not None:
            on_hidden()
        return

    def _start() -> None:
        setattr(widget, "_ad_delay_timer", None)
        if getattr(widget, "_ad_target_visible", None) is not bool(show):
            return
        already_vis = widget.isVisible()
        if show and not already_vis:
            start_rect = rect.translated(slide_dx, slide_dy)
            widget.setGeometry(start_rect)
            eff.setOpacity(0.0)
            widget.setVisible(True)
            cur_op = 0.0
        elif show:
            start_rect = widget.geometry()
            cur_op = eff.opacity() if eff.isEnabled() else 1.0
        else:
            if not already_vis:
                eff.setEnabled(False)
                if on_hidden is not None:
                    on_hidden()
                return
            start_rect = widget.geometry()
            cur_op = eff.opacity() if eff.isEnabled() else 1.0

        end_rect = rect if show else rect.translated(slide_dx, slide_dy)
        end_op = 1.0 if show else 0.0

        eff.setEnabled(True)
        group = QParallelAnimationGroup(widget)

        g_anim = QPropertyAnimation(widget, b"geometry", group)
        g_anim.setDuration(duration_ms if show else max(140, int(duration_ms * 0.78)))
        g_anim.setStartValue(start_rect)
        g_anim.setEndValue(end_rect)
        g_anim.setEasingCurve(QEasingCurve.Type.OutCubic if show else QEasingCurve.Type.InCubic)

        op_anim = QPropertyAnimation(eff, b"opacity", group)
        op_anim.setDuration(duration_ms if show else max(130, int(duration_ms * 0.75)))
        op_anim.setStartValue(cur_op)
        op_anim.setEndValue(end_op)
        op_anim.setEasingCurve(QEasingCurve.Type.OutCubic if show else QEasingCurve.Type.InCubic)

        group.addAnimation(g_anim)
        group.addAnimation(op_anim)
        setattr(widget, "_ad_anim_group", group)

        def _done() -> None:
            if getattr(widget, "_ad_anim_group", None) is not group:
                return
            setattr(widget, "_ad_anim_group", None)
            if not getattr(widget, "_ad_target_visible", False):
                widget.setVisible(False)
                eff.setEnabled(False)
                if target_rect is not None:
                    widget.setGeometry(rect)
                if on_hidden is not None:
                    on_hidden()
            else:
                if target_rect is not None:
                    widget.setGeometry(rect)
                eff.setOpacity(1.0)
                eff.setEnabled(False)

        group.finished.connect(_done)
        group.start()

    if delay_ms > 0 and show:
        if target_rect is not None:
            widget.setGeometry(rect.translated(slide_dx, slide_dy))
        eff.setOpacity(0.0)
        eff.setEnabled(True)
        widget.setVisible(False)
        t = QTimer(widget)
        t.setSingleShot(True)
        t.timeout.connect(_start)
        setattr(widget, "_ad_delay_timer", t)
        t.start(delay_ms)
    else:
        _start()


def animate_widget_geometry(widget: QWidget, target_rect: QRect, *, duration_ms: int = 190) -> None:
    """Smoothly morph a visible widget's geometry (e.g. inspector page height)."""
    if _animations_disabled() or not widget.isVisible():
        widget.setGeometry(target_rect)
        return
    if widget.geometry() == target_rect:
        return
    anim = getattr(widget, "_ad_geom_anim", None)
    if anim is not None:
        anim.stop()
        anim.deleteLater()
    a = QPropertyAnimation(widget, b"geometry", widget)
    a.setDuration(duration_ms)
    a.setStartValue(widget.geometry())
    a.setEndValue(target_rect)
    a.setEasingCurve(QEasingCurve.Type.OutCubic)
    setattr(widget, "_ad_geom_anim", a)
    a.finished.connect(lambda: setattr(widget, "_ad_geom_anim", None))
    a.start()


def animate_fade_in(widget: QWidget, *, duration_ms: int = 165) -> None:
    """Quick opacity fade-in for stack pages or refreshed views."""
    if _animations_disabled():
        return
    eff = _ensure_opacity_effect(widget)
    prev = getattr(widget, "_ad_fade_anim", None)
    if prev is not None:
        prev.stop()
        prev.deleteLater()
    eff.setOpacity(0.0)
    eff.setEnabled(True)
    a = QPropertyAnimation(eff, b"opacity", widget)
    a.setDuration(duration_ms)
    a.setStartValue(0.0)
    a.setEndValue(1.0)
    a.setEasingCurve(QEasingCurve.Type.OutCubic)
    setattr(widget, "_ad_fade_anim", a)

    def _done() -> None:
        if getattr(widget, "_ad_fade_anim", None) is a:
            setattr(widget, "_ad_fade_anim", None)
            eff.setOpacity(1.0)
            eff.setEnabled(False)

    a.finished.connect(_done)
    a.start()


def animate_popover_open(popover: QWidget, pos: QPoint, *, duration_ms: int = 180) -> None:
    """Show a popup frame with a smooth slide + opacity fade (safe under Wayland & X11)."""
    stop_panel_animation(popover)
    popover.move(pos)
    if _animations_disabled():
        popover.setWindowOpacity(1.0)
        popover.show()
        return

    popover.setWindowOpacity(0.0)
    eff = _ensure_opacity_effect(popover)
    eff.setOpacity(0.0)
    eff.setEnabled(True)
    popover.move(QPoint(pos.x(), pos.y() - 8))
    popover.show()

    group = QParallelAnimationGroup(popover)

    p_anim = QPropertyAnimation(popover, b"pos", group)
    p_anim.setDuration(duration_ms)
    p_anim.setStartValue(QPoint(pos.x(), pos.y() - 8))
    p_anim.setEndValue(pos)
    p_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    wop_anim = QPropertyAnimation(popover, b"windowOpacity", group)
    wop_anim.setDuration(duration_ms)
    wop_anim.setStartValue(0.0)
    wop_anim.setEndValue(1.0)
    wop_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    eop_anim = QPropertyAnimation(eff, b"opacity", group)
    eop_anim.setDuration(duration_ms)
    eop_anim.setStartValue(0.0)
    eop_anim.setEndValue(1.0)
    eop_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    group.addAnimation(p_anim)
    group.addAnimation(wop_anim)
    group.addAnimation(eop_anim)
    setattr(popover, "_ad_anim_group", group)

    def _done() -> None:
        if getattr(popover, "_ad_anim_group", None) is group:
            setattr(popover, "_ad_anim_group", None)
            popover.setWindowOpacity(1.0)
            eff.setOpacity(1.0)
            eff.setEnabled(False)

    group.finished.connect(_done)
    group.start()


def animate_dialog_entrance(dialog: QDialog, *, duration_ms: int = 200) -> None:
    """Smooth fade-in when opening modal dialogs (Telemetry / Mouse Colors)."""
    if _animations_disabled():
        return
    dialog.setWindowOpacity(0.0)
    eff = _ensure_opacity_effect(dialog)
    eff.setOpacity(0.0)
    eff.setEnabled(True)

    group = QParallelAnimationGroup(dialog)
    w_anim = QPropertyAnimation(dialog, b"windowOpacity", group)
    w_anim.setDuration(duration_ms)
    w_anim.setStartValue(0.0)
    w_anim.setEndValue(1.0)
    w_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    e_anim = QPropertyAnimation(eff, b"opacity", group)
    e_anim.setDuration(duration_ms)
    e_anim.setStartValue(0.0)
    e_anim.setEndValue(1.0)
    e_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    group.addAnimation(w_anim)
    group.addAnimation(e_anim)
    setattr(dialog, "_ad_dlg_anim", group)

    def _done() -> None:
        if getattr(dialog, "_ad_dlg_anim", None) is group:
            setattr(dialog, "_ad_dlg_anim", None)
            dialog.setWindowOpacity(1.0)
            eff.setOpacity(1.0)
            eff.setEnabled(False)

    group.finished.connect(_done)
    group.start()
