"""Reusable b7software visual primitives, width-locked QScrollArea, and QVideoSink canvas."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QByteArray, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtMultimedia import QVideoFrame
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QFrame, QScrollArea, QSizePolicy, QWidget

from .. import theme

APP_LOGO_SVG_PATH = Path(__file__).resolve().parent.parent.parent / "assets" / "antidrift-studio.svg"

# Official b7. vector mark (based on b7software/b7/logos/b7.svg)
B7_MARK_SVG = b"""<svg version="1.2" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 800">
  <path fill="#F8FAFC" d="m220.8 620.3q-34.8 0-59.1-14-24.4-14.6-38.5-40.9l-1.8 47.6h-115.3v-433h118.4v151.3q14-25 38.4-39.7 24.4-15.2 57.9-15.2 40.9 0 70.7 21.3 30.5 21.4 47 60.4 16.5 38.4 16.5 90.2 0 51.9-16.5 90.9-16.5 38.4-47 59.8-29.8 21.3-70.7 21.3zm-40.2-84.7q23.1 0 37.8-22.6 15.2-22.6 15.2-64.7 0-42-14.6-64.6-14-22.6-38.4-22.6-17.7 0-30.5 10.4-12.8 9.8-19.5 29.3-6.1 19.5-6.1 47.5 0 27.5 6.1 47 6.7 19.5 19.5 29.9 12.8 10.4 30.5 10.4zm366.7 77.4h-120.8q0-67.1 15.9-126.8 16.4-60.4 45.1-112.9 28.7-53 65.9-97.5h-209.2v-95.8h328.1v89.7q-39.7 43.9-67.7 93.3-28.1 48.8-42.7 109.7-14.6 61-14.6 140.3z"/>
  <path fill="#059669" d="m794.17 492.34v121.96h-121.96v-121.96z"/>
</svg>"""


class GridRootWidget(QWidget):
    """Architectural carbon backdrop with subtle 36px engineering grid (b7software signature)."""

    def paintEvent(self, _event) -> None:
        t = theme.current()
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(t["win_bg"]))
        step = 36
        grid_col = QColor(t["border"])
        grid_col.setAlpha(75)
        p.setPen(QPen(grid_col, 1.0))
        w = self.width()
        h = self.height()
        for x in range(0, w, step):
            p.drawLine(x, 0, x, h)
        for y in range(0, h, step):
            p.drawLine(0, y, w, y)


class B7MarkWidget(QWidget):
    """Crisp DPI-independent b7software geometric logo badge."""

    def __init__(self, size: int = 38, parent=None) -> None:
        super().__init__(parent)
        self._renderer = QSvgRenderer(QByteArray(B7_MARK_SVG), self)
        self.setFixedSize(size, size)

    def paintEvent(self, _event) -> None:
        t = theme.current()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        p.setPen(QPen(QColor(t["border"]), 1.0))
        p.setBrush(QColor(t["inset_bg"]))
        p.drawRoundedRect(r, 7.0, 7.0)
        inner = r.adjusted(5.0, 5.0, -5.0, -5.0)
        self._renderer.render(p, inner)


def build_b7_badge_icon() -> QIcon:
    """Paint the crisp b7software geometric badge icon."""
    t = theme.current()
    pm = QPixmap(64, 64)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setPen(QPen(QColor(t["border"]), 2.0))
    p.setBrush(QColor(t["win_bg"]))
    p.drawRoundedRect(QRectF(4, 4, 56, 56), 11, 11)
    QSvgRenderer(QByteArray(B7_MARK_SVG)).render(p, QRectF(12, 12, 40, 40))
    p.end()
    return QIcon(pm)


def build_app_icon() -> QIcon:
    """Build a multi-size QIcon from assets/antidrift-studio.svg (fallback to b7 badge)."""
    if APP_LOGO_SVG_PATH.is_file():
        renderer = QSvgRenderer(str(APP_LOGO_SVG_PATH))
        if renderer.isValid():
            icon = QIcon()
            for sz in (16, 24, 32, 48, 64, 128, 256):
                pm = QPixmap(sz, sz)
                pm.fill(Qt.transparent)
                p = QPainter(pm)
                p.setRenderHint(QPainter.Antialiasing, True)
                renderer.render(p, QRectF(0, 0, sz, sz))
                p.end()
                icon.addPixmap(pm)
            return icon

    return build_b7_badge_icon()


class AppLogoWidget(QWidget):
    """Crisp DPI-independent Anti-Drift Studio official app icon widget."""

    def __init__(self, size: int = 34, parent=None) -> None:
        super().__init__(parent)
        self._has_official = False
        if APP_LOGO_SVG_PATH.is_file():
            self._renderer = QSvgRenderer(str(APP_LOGO_SVG_PATH), self)
            self._has_official = self._renderer.isValid()
        if not self._has_official:
            self._renderer = QSvgRenderer(QByteArray(B7_MARK_SVG), self)
        self.setFixedSize(size, size)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        if self._has_official:
            self._renderer.render(p, QRectF(0.0, 0.0, self.width(), self.height()))
            return
        t = theme.current()
        r = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        p.setPen(QPen(QColor(t["border"]), 1.0))
        p.setBrush(QColor(t["inset_bg"]))
        p.drawRoundedRect(r, 7.0, 7.0)
        self._renderer.render(p, r.adjusted(5.0, 5.0, -5.0, -5.0))


class FitWidthScrollArea(QScrollArea):
    """QScrollArea that strictly constrains inner widget width to viewport width."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setFrameShape(QFrame.NoFrame)

    def setWidget(self, widget: QWidget) -> None:  # type: ignore[override]
        super().setWidget(widget)
        widget.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        widget.setMinimumWidth(0)
        self._sync_inner_width()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._sync_inner_width()

    def _sync_inner_width(self) -> None:
        w = self.widget()
        if w is not None:
            vw = max(120, self.viewport().width())
            w.setMaximumWidth(vw)


class FrameVideoCanvas(QWidget):
    """Wayland-scroll-safe video viewport painting QVideoSink frames via QPainter."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._image: QImage | None = None
        self.setMinimumSize(180, 130)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def set_frame(self, frame: QVideoFrame) -> None:
        if frame.isValid():
            img = frame.toImage()
            if not img.isNull():
                self._image = img
                self.update()

    def clear(self) -> None:
        self._image = None
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(240, 150)

    def paintEvent(self, _event) -> None:
        t = theme.current()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)

        rect = QRectF(0.5, 0.5, max(1.0, self.width() - 1.0), max(1.0, self.height() - 1.0))
        clip = QPainterPath()
        clip.addRoundedRect(rect, 6.0, 6.0)
        p.setClipPath(clip)

        p.fillRect(rect, QColor(t["inset_bg"]))

        if self._image is not None and not self._image.isNull():
            scaled = self._image.scaled(
                self.size(),
                Qt.KeepAspectRatio,
                Qt.SmoothTransformation,
            )
            x = (self.width() - scaled.width()) * 0.5
            y = (self.height() - scaled.height()) * 0.5
            p.drawImage(int(x), int(y), scaled)
        else:
            p.setPen(QColor(t["muted"]))
            p.setFont(QFont("JetBrains Mono", 9, QFont.Medium))
            p.drawText(rect, Qt.AlignCenter, "VISTA PREVIA // CLIP")

        p.setClipping(False)
        p.setPen(QPen(QColor(t["border"]), 1.0))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(rect, 6.0, 6.0)
