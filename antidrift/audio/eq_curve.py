"""Reusable interactive logarithmic equalizer response curve & resettable slider."""

from __future__ import annotations

import math
from typing import Callable

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
)
from PySide6.QtWidgets import QSlider, QWidget

from .. import theme
from .eq_config import (
    EQ_BAND_FREQS,
    EQ_BAND_LABELS,
    EQ_MAX_DB,
    EQ_MIN_DB,
    compute_eq_curve_db,
    effective_preamp_db,
)


def format_db_value(val: float) -> str:
    """Format dB readout cleanly with explicit sign."""
    if abs(val) < 0.05:
        return "0.0"
    return f"{val:+.1f}"


class DoubleClickResetSlider(QSlider):
    """QSlider that emits reset_requested on double-click for instant 0 dB / center reset."""

    reset_requested = Signal()

    def mouseDoubleClickEvent(self, event) -> None:
        self.reset_requested.emit()
        event.accept()


class EqCurveWidget(QWidget):
    """Interactive logarithmic equalizer response curve canvas."""

    band_changed = Signal(int, float)
    band_reset = Signal(int)

    _DB_RANGE = 15.0

    def __init__(
        self,
        *,
        freqs: tuple[int, ...] = EQ_BAND_FREQS,
        labels: tuple[str, ...] = EQ_BAND_LABELS,
        f_min: float = 20.0,
        f_max: float = 20000.0,
        evaluate_fn: Callable[[list[float], list[float]], list[float]] | None = None,
        headroom_fn: Callable[[list[float], float, bool, bool], float] | None = None,
        bypass_badge_text: str = "BYPASS A/B ACTIVO · Audio sin EQ/Estéreo",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._freqs = tuple(freqs)
        self._labels = tuple(labels)
        self._f_min = float(f_min)
        self._f_max = float(f_max)
        self._evaluate_fn = evaluate_fn
        self._headroom_fn = headroom_fn
        self._bypass_badge_text = bypass_badge_text

        self.setMinimumHeight(148)
        self.setMaximumHeight(185)
        self.setMouseTracking(True)
        self._bands: list[float] = [0.0] * len(self._freqs)
        self._preamp_db: float = 0.0
        self._auto_preamp: bool = True
        self._active: bool = False
        self._bypass: bool = False
        self._drag_idx: int = -1
        self._hover_idx: int = -1

    def set_response_state(
        self,
        band_gains: list[float],
        preamp_db: float,
        auto_preamp: bool,
        active: bool,
        bypass: bool,
    ) -> None:
        self._bands = [float(v) for v in band_gains[: len(self._freqs)]]
        while len(self._bands) < len(self._freqs):
            self._bands.append(0.0)
        self._preamp_db = float(preamp_db)
        self._auto_preamp = bool(auto_preamp)
        self._active = bool(active)
        self._bypass = bool(bypass)
        self.update()

    def _plot_rect(self) -> QRectF:
        return QRectF(36.0, 14.0, max(60.0, self.width() - 50.0), max(40.0, self.height() - 36.0))

    def _freq_to_x(self, freq_hz: float, pr: QRectF) -> float:
        lo = math.log10(self._f_min)
        hi = math.log10(self._f_max)
        t = (math.log10(max(self._f_min, min(self._f_max, freq_hz))) - lo) / max(1e-6, hi - lo)
        return pr.left() + t * pr.width()

    def _db_to_y(self, db: float, pr: QRectF) -> float:
        clamped = max(-self._DB_RANGE, min(self._DB_RANGE, db))
        t = (self._DB_RANGE - clamped) / (2.0 * self._DB_RANGE)
        return pr.top() + t * pr.height()

    def _y_to_db(self, y: float, pr: QRectF) -> float:
        t = (y - pr.top()) / max(1.0, pr.height())
        db = self._DB_RANGE - t * (2.0 * self._DB_RANGE)
        return round(max(EQ_MIN_DB, min(EQ_MAX_DB, db)) * 2.0) / 2.0

    def _handle_points(self, pr: QRectF) -> list[QPointF]:
        return [
            QPointF(self._freq_to_x(float(f), pr), self._db_to_y(g, pr))
            for f, g in zip(self._freqs, self._bands)
        ]

    def _closest_handle(self, pos: QPointF, max_dist: float = 18.0) -> int:
        pr = self._plot_rect()
        pts = self._handle_points(pr)
        best_i = -1
        best_d = max_dist
        for i, pt in enumerate(pts):
            d = math.hypot(pos.x() - pt.x(), pos.y() - pt.y())
            if d <= best_d:
                best_d = d
                best_i = i
        return best_i

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            idx = self._closest_handle(event.position(), max_dist=22.0)
            if idx < 0:
                pr = self._plot_rect()
                if pr.contains(event.position()):
                    pts = self._handle_points(pr)
                    idx = min(range(len(pts)), key=lambda i: abs(pts[i].x() - event.position().x()))
            if idx >= 0:
                self._drag_idx = idx
                self._hover_idx = idx
                db = self._y_to_db(event.position().y(), self._plot_rect())
                self.band_changed.emit(idx, db)
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        pr = self._plot_rect()
        if self._drag_idx >= 0:
            db = self._y_to_db(event.position().y(), pr)
            self.band_changed.emit(self._drag_idx, db)
            event.accept()
            return
        hov = self._closest_handle(event.position(), max_dist=18.0)
        if hov != self._hover_idx:
            self._hover_idx = hov
            self.update()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._drag_idx >= 0:
            self._drag_idx = -1
            self.update()
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        idx = self._closest_handle(event.position(), max_dist=20.0)
        if idx >= 0:
            self.band_reset.emit(idx)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def leaveEvent(self, event) -> None:
        if self._hover_idx != -1:
            self._hover_idx = -1
            self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        pal = theme.current()

        outer = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        p.setPen(QPen(QColor(pal["border"]), 1.0))
        p.setBrush(QColor(pal["inset_bg"]))
        p.drawRoundedRect(outer, 8, 8)

        pr = self._plot_rect()
        grid_col = QColor(pal["border"])
        grid_col.setAlpha(175)
        zero_col = QColor(pal["border_hover"])
        muted_col = QColor(pal["muted"])

        p.setFont(QFont("JetBrains Mono", 8))
        for db in (12, 6, 0, -6, -12):
            y = self._db_to_y(float(db), pr)
            p.setPen(QPen(zero_col, 1.2) if db == 0 else QPen(grid_col, 1.0, Qt.DashLine))
            p.drawLine(QPointF(pr.left(), y), QPointF(pr.right(), y))
            p.setPen(muted_col)
            lbl = f"{db:+d}" if db != 0 else "0"
            p.drawText(QRectF(4.0, y - 8.0, 28.0, 16.0), Qt.AlignRight | Qt.AlignVCenter, lbl)

        for freq, lbl in zip(self._freqs, self._labels):
            x = self._freq_to_x(float(freq), pr)
            p.setPen(QPen(grid_col, 1.0))
            p.drawLine(QPointF(x, pr.top()), QPointF(x, pr.bottom()))
            p.setPen(muted_col)
            p.drawText(QRectF(x - 18.0, pr.bottom() + 4.0, 36.0, 14.0), Qt.AlignCenter, lbl)

        if self._headroom_fn is not None:
            eff_pre = self._headroom_fn(self._bands, self._preamp_db, self._auto_preamp, self._bypass)
        else:
            eff_pre = effective_preamp_db(self._bands, self._preamp_db, self._auto_preamp, bypass=self._bypass)

        if abs(eff_pre) >= 0.1:
            py = self._db_to_y(eff_pre, pr)
            pre_col = QColor(pal["accent3"])
            pre_col.setAlpha(155)
            p.setPen(QPen(pre_col, 1.0, Qt.DotLine))
            p.drawLine(QPointF(pr.left(), py), QPointF(pr.right(), py))

        n_pts = 110
        freqs = [self._f_min * ((self._f_max / self._f_min) ** (i / (n_pts - 1))) for i in range(n_pts)]
        if self._evaluate_fn is not None:
            dbs = self._evaluate_fn(self._bands, freqs)
        else:
            dbs = compute_eq_curve_db(self._bands, 0.0, False, freqs_hz=freqs, bypass=False)

        curve_pts = [QPointF(self._freq_to_x(f, pr), self._db_to_y(db, pr)) for f, db in zip(freqs, dbs)]
        curve_path = QPainterPath()
        curve_path.moveTo(curve_pts[0])
        for pt in curve_pts[1:]:
            curve_path.lineTo(pt)

        y0 = self._db_to_y(0.0, pr)
        fill_path = QPainterPath(curve_path)
        fill_path.lineTo(curve_pts[-1].x(), y0)
        fill_path.lineTo(curve_pts[0].x(), y0)
        fill_path.closeSubpath()

        live_color = (
            QColor(pal["warn"])
            if self._bypass
            else (QColor(pal["accent_bright"]) if self._active else muted_col)
        )
        grad = QLinearGradient(0, pr.top(), 0, pr.bottom())
        grad.setColorAt(0.0, QColor(live_color.red(), live_color.green(), live_color.blue(), 85))
        grad.setColorAt(0.5, QColor(live_color.red(), live_color.green(), live_color.blue(), 18))
        grad.setColorAt(1.0, QColor(live_color.red(), live_color.green(), live_color.blue(), 65))
        p.setPen(Qt.NoPen)
        p.setBrush(grad)
        p.drawPath(fill_path)

        p.setPen(QPen(live_color, 2.2, Qt.SolidLine if not self._bypass else Qt.DashLine))
        p.setBrush(Qt.NoBrush)
        p.drawPath(curve_path)

        if self._bypass:
            badge = QRectF(pr.left() + 6.0, pr.top() + 4.0, min(276.0, pr.width() - 12.0), 20.0)
            warn_col = QColor(pal["warn"])
            warn_tint = QColor(warn_col.red(), warn_col.green(), warn_col.blue(), 38)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(pal["inset_bg"]))
            p.drawRoundedRect(badge, 5.0, 5.0)
            p.setPen(QPen(warn_col, 1.0))
            p.setBrush(warn_tint)
            p.drawRoundedRect(badge, 5.0, 5.0)
            p.setFont(QFont("Inter", 8, QFont.Bold))
            p.setPen(warn_col)
            p.drawText(badge, Qt.AlignCenter, self._bypass_badge_text)

        pts = self._handle_points(pr)
        glow_col = QColor(live_color.red(), live_color.green(), live_color.blue(), 70)
        dot_active_col = QColor(pal["warn"]) if self._bypass else QColor(pal["accent"])
        dot_idle_col = QColor(pal["panel_bg"])
        hot_ring_col = QColor(pal["text"])
        for i, pt in enumerate(pts):
            is_hot = i in (self._hover_idx, self._drag_idx)
            r = 5.5 if is_hot else 4.0
            if is_hot:
                p.setPen(Qt.NoPen)
                p.setBrush(glow_col)
                p.drawEllipse(pt, 9.5, 9.5)
            p.setPen(QPen(hot_ring_col if is_hot else live_color, 1.5))
            p.setBrush(dot_active_col if (is_hot or abs(self._bands[i]) >= 0.1) else dot_idle_col)
            p.drawEllipse(pt, r, r)

        hot = self._drag_idx if self._drag_idx >= 0 else self._hover_idx
        if 0 <= hot < len(self._freqs):
            pt = pts[hot]
            tag = f"{self._labels[hot]} Hz: {format_db_value(self._bands[hot])} dB"
            p.setFont(QFont("JetBrains Mono", 8.5, QFont.Bold))
            bw = 114.0
            bx = max(pr.left(), min(pr.right() - bw, pt.x() - bw * 0.5))
            by = max(pr.top(), pt.y() - 28.0) if pt.y() > pr.top() + 30.0 else pt.y() + 12.0
            pill = QRectF(bx, by, bw, 19.0)
            p.setPen(QPen(QColor(pal["accent_bright"]), 1.0))
            p.setBrush(QColor(pal["card_bg"]))
            p.drawRoundedRect(pill, 4, 4)
            p.setPen(QColor(pal["text"]))
            p.drawText(pill, Qt.AlignCenter, tag)
