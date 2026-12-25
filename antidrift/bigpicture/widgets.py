"""macOS Tahoe Liquid Glass custom widgets for Anti-Drift Big Picture mode."""

from __future__ import annotations

import math
from pathlib import Path

from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QPointF,
    QPropertyAnimation,
    QRectF,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetrics,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .. import theme
from .game_library import GameEntry


def _hex_qcolor(hex_str: str, alpha: int = 255) -> QColor:
    c = QColor(hex_str)
    c.setAlpha(max(0, min(255, alpha)))
    return c


class LiquidGlassBackdrop(QWidget):
    """Fullscreen animated macOS Tahoe Aurora + Liquid Glass canvas."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._transparent_mode = False
        self._phase = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(45)
        self._timer.timeout.connect(self._tick)

    def set_transparent_mode(self, transparent: bool) -> None:
        self._transparent_mode = bool(transparent)
        self.update()

    def start_ambient(self) -> None:
        if not self._timer.isActive():
            self._timer.start()

    def stop_ambient(self) -> None:
        self._timer.stop()

    def _tick(self) -> None:
        self._phase = (self._phase + 0.015) % (math.tau)
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w = float(self.width())
        h = float(self.height())
        if w <= 1 or h <= 1:
            return

        if self._transparent_mode:
            base = QLinearGradient(0, 0, w, h)
            base.setColorAt(0.0, QColor(12, 12, 14, 196))
            base.setColorAt(0.5, QColor(18, 18, 20, 182))
            base.setColorAt(1.0, QColor(10, 10, 12, 204))
            p.fillRect(self.rect(), base)
        else:
            base = QLinearGradient(0, 0, w, h)
            base.setColorAt(0.0, QColor(10, 10, 12, 255))
            base.setColorAt(0.48, QColor(17, 17, 19, 255))
            base.setColorAt(1.0, QColor(9, 9, 11, 255))
            p.fillRect(self.rect(), base)

        alpha_scale = 0.55 if self._transparent_mode else 1.0
        # Soft neutral specular light orbs (pure frosted obsidian/silver, zero blue tint)
        dx1 = math.cos(self._phase) * (w * 0.06)
        dy1 = math.sin(self._phase * 0.8) * (h * 0.05)
        g1 = QRadialGradient(w * 0.20 + dx1, h * 0.18 + dy1, max(w, h) * 0.52)
        g1.setColorAt(0.0, QColor(255, 255, 255, int(36 * alpha_scale)))
        g1.setColorAt(0.5, QColor(235, 235, 238, int(12 * alpha_scale)))
        g1.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.fillRect(self.rect(), g1)

        dx2 = math.sin(self._phase * 0.7) * (w * 0.07)
        dy2 = math.cos(self._phase * 0.9) * (h * 0.06)
        g2 = QRadialGradient(w * 0.82 + dx2, h * 0.26 + dy2, max(w, h) * 0.48)
        g2.setColorAt(0.0, QColor(228, 228, 232, int(26 * alpha_scale)))
        g2.setColorAt(0.5, QColor(212, 212, 216, int(9 * alpha_scale)))
        g2.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.fillRect(self.rect(), g2)

        g3 = QRadialGradient(w * 0.52 - dx1 * 0.5, h * 0.88 - dy2 * 0.5, max(w, h) * 0.45)
        g3.setColorAt(0.0, QColor(244, 244, 246, int(18 * alpha_scale)))
        g3.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.fillRect(self.rect(), g3)


class GlassSurface(QFrame):
    """macOS Tahoe Liquid Glass panel with specular top rim and frosted body."""

    def __init__(
        self,
        radius: int = 20,
        tint_alpha: int = 138,
        highlight: bool = False,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._radius = radius
        self._tint_alpha = tint_alpha
        self._highlight = highlight
        self.setAttribute(Qt.WA_TranslucentBackground, True)

    def set_highlight(self, on: bool) -> None:
        if self._highlight != on:
            self._highlight = on
            self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.75, 0.75, -0.75, -0.75)
        if rect.width() <= 2 or rect.height() <= 2:
            return

        path = QPainterPath()
        path.addRoundedRect(rect, self._radius, self._radius)

        bg = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        bg.setColorAt(0.0, QColor(32, 32, 35, min(230, self._tint_alpha + 24)))
        bg.setColorAt(0.45, QColor(22, 22, 24, self._tint_alpha))
        bg.setColorAt(1.0, QColor(14, 14, 16, min(235, self._tint_alpha + 14)))
        p.fillPath(path, bg)

        # Subtle upper frosted reflection sheen
        sheen = QLinearGradient(rect.topLeft(), QPointF(rect.left(), rect.top() + min(90.0, rect.height() * 0.45)))
        sheen.setColorAt(0.0, QColor(255, 255, 255, 26 if self._highlight else 16))
        sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.fillPath(path, sheen)

        rim = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        if self._highlight:
            rim.setColorAt(0.0, QColor(255, 255, 255, 138))
            rim.setColorAt(1.0, QColor(255, 255, 255, 52))
            pen_w = 1.5
        else:
            rim.setColorAt(0.0, QColor(255, 255, 255, 68))
            rim.setColorAt(0.5, QColor(255, 255, 255, 26))
            rim.setColorAt(1.0, QColor(255, 255, 255, 36))
            pen_w = 1.1
        p.setPen(QPen(QBrush(rim), pen_w))
        p.drawPath(path)


class TahoePillTabs(QFrame):
    """Floating Liquid Glass segmented pill bar with sliding active pill."""

    currentChanged = Signal(int)

    def __init__(self, labels: list[str], parent=None) -> None:
        super().__init__(parent)
        self._labels = list(labels)
        self._current = 0
        self._pill_x = 4.0
        self._pill_w = 96.0
        self._buttons: list[QPushButton] = []

        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setFixedHeight(42)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(2)

        for idx, text in enumerate(self._labels):
            btn = QPushButton(text)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setFlat(True)
            btn.setFixedHeight(34)
            btn.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Fixed)
            btn.setStyleSheet(
                "QPushButton { background: transparent; border: none; padding: 0 13px; "
                "font-size: 13px; font-weight: 600; color: rgba(255,255,255,0.72); }"
                "QPushButton:hover { color: rgba(255,255,255,0.96); }"
            )
            btn.clicked.connect(lambda _=False, i=idx: self.set_current_index(i))
            lay.addWidget(btn)
            self._buttons.append(btn)

        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.setMinimumWidth(self.sizeHint().width())

        self._anim_x = QPropertyAnimation(self, b"pill_x", self)
        self._anim_x.setDuration(240)
        self._anim_x.setEasingCurve(QEasingCurve.OutCubic)
        self._anim_w = QPropertyAnimation(self, b"pill_w", self)
        self._anim_w.setDuration(240)
        self._anim_w.setEasingCurve(QEasingCurve.OutCubic)

        QTimer.singleShot(0, self._snap_pill)

    def _get_pill_x(self) -> float:
        return self._pill_x

    def _set_pill_x(self, v: float) -> None:
        self._pill_x = v
        self.update()

    pill_x = Property(float, _get_pill_x, _set_pill_x)

    def _get_pill_w(self) -> float:
        return self._pill_w

    def _set_pill_w(self, v: float) -> None:
        self._pill_w = v
        self.update()

    pill_w = Property(float, _get_pill_w, _set_pill_w)

    def current_index(self) -> int:
        return self._current

    def set_current_index(self, idx: int, animate: bool = True) -> None:
        idx = max(0, min(len(self._buttons) - 1, idx))
        changed = idx != self._current
        self._current = idx
        self._refresh_text_colors()
        self._move_pill_to(idx, animate=animate)
        if changed:
            self.currentChanged.emit(idx)

    def _refresh_text_colors(self) -> None:
        for i, btn in enumerate(self._buttons):
            active = i == self._current
            btn.setStyleSheet(
                "QPushButton { background: transparent; border: none; padding: 0 13px; "
                f"font-size: 13px; font-weight: {'700' if active else '600'}; "
                f"color: {'#141416' if active else 'rgba(244,244,246,0.72)'}; }}"
                f"QPushButton:hover {{ color: {'#141416' if active else '#FFFFFF'}; }}"
            )

    def _snap_pill(self) -> None:
        self._refresh_text_colors()
        self._move_pill_to(self._current, animate=False)

    def _move_pill_to(self, idx: int, animate: bool) -> None:
        if not (0 <= idx < len(self._buttons)):
            return
        g = self._buttons[idx].geometry()
        if g.width() <= 0:
            return
        if not animate:
            self._pill_x = float(g.x())
            self._pill_w = float(g.width())
            self.update()
            return
        self._anim_x.stop()
        self._anim_x.setStartValue(self._pill_x)
        self._anim_x.setEndValue(float(g.x()))
        self._anim_x.start()

        self._anim_w.stop()
        self._anim_w.setStartValue(self._pill_w)
        self._anim_w.setEndValue(float(g.width()))
        self._anim_w.start()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        QTimer.singleShot(0, self._snap_pill)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.75, 0.75, -0.75, -0.75)
        outer_r = rect.height() * 0.5
        outer = QPainterPath()
        outer.addRoundedRect(rect, outer_r, outer_r)

        p.fillPath(outer, QColor(18, 18, 20, 178))
        p.setPen(QPen(QColor(255, 255, 255, 48), 1.0))
        p.drawPath(outer)

        pill_rect = QRectF(self._pill_x, 4.0, max(36.0, self._pill_w), rect.height() - 6.5)
        pill_r = pill_rect.height() * 0.5
        pill_path = QPainterPath()
        pill_path.addRoundedRect(pill_rect, pill_r, pill_r)

        grad = QLinearGradient(pill_rect.topLeft(), pill_rect.bottomLeft())
        grad.setColorAt(0.0, QColor(250, 250, 252, 240))
        grad.setColorAt(1.0, QColor(224, 224, 228, 228))
        p.fillPath(pill_path, grad)
        p.setPen(QPen(QColor(255, 255, 255, 190), 1.0))
        p.drawPath(pill_path)


class GlassGameCard(QFrame):
    """Console-grade Liquid Glass game poster tile with cover art & selection glow."""

    clicked = Signal(str)
    double_clicked = Signal(str)

    _PALETTE_PAIRS = (
        ("#27272A", "#141416"),
        ("#3F3F46", "#1C1C1F"),
        ("#581C87", "#2E1065"),
        ("#9A3412", "#431407"),
        ("#14532D", "#052E16"),
        ("#52525B", "#18181B"),
    )

    def __init__(self, entry: GameEntry, profile_label: str = "", parent=None) -> None:
        super().__init__(parent)
        self.entry = entry
        self.profile_label = profile_label
        self._selected = False
        self._hovered = False
        self._cover_pm: QPixmap | None = None

        if entry.cover_path and Path(entry.cover_path).exists():
            pm = QPixmap(entry.cover_path)
            if not pm.isNull():
                self._cover_pm = pm

        self.setFixedSize(192, 266)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_TranslucentBackground, True)

    def set_selected(self, selected: bool) -> None:
        if self._selected != selected:
            self._selected = selected
            self.update()

    def update_entry(self, entry: GameEntry, profile_label: str) -> None:
        self.entry = entry
        self.profile_label = profile_label
        self.update()

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self.entry.id)
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self.double_clicked.emit(self.entry.id)
        super().mouseDoubleClickEvent(event)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)

        margin = 3.0 if (self._selected or self._hovered) else 5.0
        rect = QRectF(self.rect()).adjusted(margin, margin, -margin, -margin)
        radius = 18.0
        clip_path = QPainterPath()
        clip_path.addRoundedRect(rect, radius, radius)

        p.save()
        p.setClipPath(clip_path)

        if self._cover_pm is not None:
            scaled = self._cover_pm.scaled(
                int(rect.width()),
                int(rect.height()),
                Qt.KeepAspectRatioByExpanding,
                Qt.SmoothTransformation,
            )
            sx = max(0, (scaled.width() - int(rect.width())) // 2)
            sy = max(0, (scaled.height() - int(rect.height())) // 2)
            p.drawPixmap(rect.toRect(), scaled, QRectF(sx, sy, rect.width(), rect.height()).toRect())
        else:
            c1, c2 = self._PALETTE_PAIRS[abs(hash(self.entry.title)) % len(self._PALETTE_PAIRS)]
            grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
            grad.setColorAt(0.0, QColor(c1))
            grad.setColorAt(1.0, QColor(c2))
            p.fillRect(rect, grad)

            # Big stylized initials in the middle
            words = [w for w in self.entry.title.replace("®", "").replace("™", "").split() if w]
            monogram = "".join(w[0].upper() for w in words[:2]) or "G"
            mf = QFont("SF Pro Display", 42, QFont.Bold)
            p.setFont(mf)
            p.setPen(QColor(255, 255, 255, 210))
            p.drawText(rect.adjusted(0, -18, 0, -34), Qt.AlignCenter, monogram)

        # Bottom frosted glass footer inside poster
        foot_h = 74.0
        foot_rect = QRectF(rect.left(), rect.bottom() - foot_h, rect.width(), foot_h)
        fade = QLinearGradient(
            QPointF(rect.left(), rect.bottom() - foot_h - 32.0),
            rect.bottomLeft(),
        )
        fade.setColorAt(0.0, QColor(10, 10, 12, 0))
        fade.setColorAt(0.42, QColor(12, 12, 14, 188))
        fade.setColorAt(1.0, QColor(10, 10, 12, 242))
        p.fillRect(QRectF(rect.left(), rect.bottom() - foot_h - 32.0, rect.width(), foot_h + 32.0), fade)

        # Platform pill (top left)
        pf = QFont("SF Pro Text", 9, QFont.DemiBold)
        p.setFont(pf)
        plat = self.entry.platform
        fm = QFontMetrics(pf)
        pw = fm.horizontalAdvance(plat) + 16
        plat_rect = QRectF(rect.left() + 10, rect.top() + 10, pw, 22)
        p.setBrush(QColor(16, 16, 18, 192))
        p.setPen(QPen(QColor(255, 255, 255, 68), 1.0))
        p.drawRoundedRect(plat_rect, 11, 11)
        p.setPen(QColor(244, 244, 246, 235))
        p.drawText(plat_rect, Qt.AlignCenter, plat)

        # Favorite star pill (top right)
        if self.entry.favorite:
            star_rect = QRectF(rect.right() - 34, rect.top() + 10, 24, 22)
            p.setBrush(QColor(250, 204, 21, 215))
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(star_rect, 11, 11)
            p.setPen(QColor(20, 18, 12))
            p.drawText(star_rect, Qt.AlignCenter, "★")

        # Title + linked profile badge in footer
        tf = QFont("SF Pro Text", 12, QFont.Bold)
        p.setFont(tf)
        p.setPen(QColor(255, 255, 255, 248))
        title_text = QFontMetrics(tf).elidedText(self.entry.title, Qt.ElideRight, int(rect.width() - 22))
        p.drawText(
            QRectF(foot_rect.left() + 11, foot_rect.top() + 16, rect.width() - 22, 24),
            Qt.AlignLeft | Qt.AlignVCenter,
            title_text,
        )

        sf = QFont("SF Pro Text", 10, QFont.Medium)
        p.setFont(sf)
        sub_parts = []
        if self.profile_label:
            sub_parts.append(self.profile_label)
        if self.entry.mangohud:
            sub_parts.append("HUD")
        sub_text = QFontMetrics(sf).elidedText(" · ".join(sub_parts) or "Estándar", Qt.ElideRight, int(rect.width() - 22))
        p.setPen(QColor(212, 212, 218, 215))
        p.drawText(
            QRectF(foot_rect.left() + 11, foot_rect.top() + 42, rect.width() - 22, 20),
            Qt.AlignLeft | Qt.AlignVCenter,
            sub_text,
        )

        p.restore()

        if self._selected:
            p.setPen(QPen(QColor(255, 255, 255, 238), 2.6))
        elif self._hovered:
            p.setPen(QPen(QColor(255, 255, 255, 155), 1.6))
        else:
            p.setPen(QPen(QColor(255, 255, 255, 48), 1.0))
        p.drawPath(clip_path)


class GlassControlTile(QPushButton):
    """macOS Tahoe Control Center style square/wide glass toggle tile."""

    def __init__(self, title: str, subtitle: str = "", icon_char: str = "✦", parent=None) -> None:
        super().__init__(parent)
        self._title = title
        self._subtitle = subtitle
        self._icon_char = icon_char
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(64)
        self.setMinimumWidth(148)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.toggled.connect(lambda _: self.update())

    def set_subtitle(self, sub: str) -> None:
        self._subtitle = sub
        self.update()

    def set_title_and_sub(self, title: str, sub: str) -> None:
        self._title = title
        self._subtitle = sub
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.75, 0.75, -0.75, -0.75)
        path = QPainterPath()
        path.addRoundedRect(rect, 18, 18)

        checked = self.isChecked()
        hovered = self.underMouse()

        if checked:
            fill = QLinearGradient(rect.topLeft(), rect.bottomRight())
            fill.setColorAt(0.0, QColor(248, 248, 250, 245 if hovered else 232))
            fill.setColorAt(1.0, QColor(222, 222, 226, 238 if hovered else 220))
            p.fillPath(path, fill)
            border_c = QColor(255, 255, 255, 210)
            circle_bg = QColor(20, 20, 24, 24)
            circle_fg = QColor(20, 20, 22, 245)
            fg_title = QColor(18, 18, 20, 255)
            fg_sub = QColor(63, 63, 70, 235)
        else:
            fill = QColor(28, 28, 31, 185 if hovered else 150)
            p.fillPath(path, fill)
            border_c = QColor(255, 255, 255, 72 if hovered else 40)
            circle_bg = QColor(255, 255, 255, 24)
            circle_fg = QColor(244, 244, 246, 225)
            fg_title = QColor(244, 244, 246, 242)
            fg_sub = QColor(161, 161, 170, 210)

        p.setPen(QPen(border_c, 1.1))
        p.drawPath(path)

        # Icon circle on left
        cr = QRectF(rect.left() + 12, rect.center().y() - 17, 34, 34)
        p.setBrush(circle_bg)
        p.setPen(Qt.NoPen)
        p.drawEllipse(cr)
        p.setPen(circle_fg)
        p.setFont(QFont("SF Pro Text", 14, QFont.Bold))
        p.drawText(cr, Qt.AlignCenter, self._icon_char)

        # Texts on right
        tx = cr.right() + 10
        tw = max(40.0, rect.right() - tx - 10)
        tf = QFont("SF Pro Text", 12, QFont.Bold)
        p.setFont(tf)
        p.setPen(fg_title)
        p.drawText(
            QRectF(tx, rect.top() + 13, tw, 20),
            Qt.AlignLeft | Qt.AlignVCenter,
            QFontMetrics(tf).elidedText(self._title, Qt.ElideRight, int(tw)),
        )
        sf = QFont("SF Pro Text", 10, QFont.Medium)
        p.setFont(sf)
        p.setPen(fg_sub)
        p.drawText(
            QRectF(tx, rect.top() + 34, tw, 18),
            Qt.AlignLeft | Qt.AlignVCenter,
            QFontMetrics(sf).elidedText(self._subtitle, Qt.ElideRight, int(tw)),
        )
