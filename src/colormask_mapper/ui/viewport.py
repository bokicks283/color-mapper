"""viewport.py - the image views: zoom, pan, split panes, per-view option pills.

Qt's Graphics View framework
----------------------------
A ``QGraphicsScene`` is an unbounded 2-D canvas holding *items* (here: one
``QGraphicsPixmapItem`` per image, plus a dimming overlay). A
``QGraphicsView`` is a window onto that scene with its own zoom and scroll
position. So zooming is just ``view.scale(...)``: Qt redraws only the part
that's visible, which is why panning around an 8k texture stays smooth.

Pixels stay crisp when zoomed in because the pixmap item uses
``FastTransformation`` (nearest neighbor: each texel becomes a sharp block)
and the view's ``SmoothPixmapTransform`` hint is off.

Split view
----------
Each toggle tab that's on gets a :class:`Pane` (rounded card + view +
option pills). Panes share zoom and position through :class:`ViewSync`:
when one view changes, the others copy its scale and centre point, so all
panes always show the same part of the texture.
"""

from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (QBrush, QColor, QImage, QMouseEvent, QPainter, QPaintEvent, QPen,
                           QPixmap, QTransform, QWheelEvent)
from PySide6.QtWidgets import (QFrame, QGraphicsPixmapItem, QGraphicsScene, QGraphicsView,
                               QHBoxLayout, QWidget)

from . import widgets as W
from .selection import SelectionBar
from .theme import Metrics, Palette

MIN_ZOOM, MAX_ZOOM = 0.02, 64.0


def array_to_qimage(rgba: np.ndarray) -> QImage:
    """(H, W, 4) uint8 RGBA numpy array -> QImage (a copy Qt owns).

    ``QImage(buffer, w, h, bytes_per_line, format)`` only *borrows* the numpy
    memory. ``.copy()`` makes Qt take its own copy, so the numpy array can be
    freed without leaving the QImage pointing at released memory.
    """
    rgba = np.ascontiguousarray(rgba)
    h, w = rgba.shape[:2]
    img = QImage(rgba.data, w, h, w * 4, QImage.Format.Format_RGBA8888)
    return img.copy()


def checker_brush(a: str, b: str, cell: int = 8) -> QBrush:
    """A brush that tiles a 2x2 checkerboard: the 'transparent' background."""
    tile = QPixmap(cell * 2, cell * 2)
    tile.fill(QColor(a))
    p = QPainter(tile)
    p.fillRect(0, 0, cell, cell, QColor(b))
    p.fillRect(cell, cell, cell, cell, QColor(b))
    p.end()
    return QBrush(tile)


class ImageView(QGraphicsView):
    """One zoomable, pannable image.

    - Mouse wheel: zoom around the cursor.
    - Middle-drag, or Shift + left-drag: pan.
    - Left click: ``pixelClicked(x, y, modifiers)`` with image coordinates,
      or ``emptyClicked(modifiers)`` beside the image.
    - With the box tool on, a left-drag draws a rectangle instead:
      ``boxSelected(x0, y0, x1, y1, modifiers)``.

    Clicks are reported when the button is *released*: only then is it clear
    whether it was a click or the start of a drag (more than ``DRAG_START``
    pixels of movement). That's how Shift+click can add to the selection
    while Shift+drag still pans.
    """

    DRAG_START = 4

    pixelClicked = Signal(int, int, object)
    emptyClicked = Signal(object)
    boxSelected = Signal(int, int, int, int, object)
    viewChanged = Signal()          # zoom or scroll position changed by the user

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setScene(QGraphicsScene(self))
        self.item = QGraphicsPixmapItem()
        self.item.setTransformationMode(Qt.TransformationMode.FastTransformation)
        self.overlay = QGraphicsPixmapItem()
        self.overlay.setTransformationMode(Qt.TransformationMode.FastTransformation)
        self.overlay.setZValue(1)
        self.scene().addItem(self.item)
        self.scene().addItem(self.overlay)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        # Zoom around the mouse, and keep the centre when the window resizes.
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setMouseTracking(True)
        self._pan_from: QPointF | None = None
        self._press: tuple[QPointF, Qt.KeyboardModifier] | None = None
        self._box_to: QPointF | None = None      # the box being dragged (its other corner)
        self._box_tool = False
        self._idle_cursor = Qt.CursorShape.ArrowCursor
        self._accent = QColor("#3ad0e0")
        self._image_size = (0, 0)
        self._checker = checker_brush("#3a3a3a", "#2e2e2e")
        self._bg = QColor("#2a2a2a")
        self.horizontalScrollBar().valueChanged.connect(lambda _v: self._emit_if_user())
        self.verticalScrollBar().valueChanged.connect(lambda _v: self._emit_if_user())
        self._syncing = False

    # -- content ------------------------------------------------------------

    def set_colors(self, palette: Palette) -> None:
        self._checker = checker_brush(palette.checker_a, palette.checker_b)
        self._bg = QColor(palette.viewport)
        self._accent = QColor(palette.accent)
        self.setBackgroundBrush(self._bg)
        self.viewport().update()

    def set_image(self, image: QImage | None) -> bool:
        """Show ``image`` (None clears). Returns False if Qt couldn't make a
        pixmap from it (extremely large images on some graphics drivers)."""
        if image is None:
            self.item.setPixmap(QPixmap())
            self.overlay.setPixmap(QPixmap())
            self._image_size = (0, 0)
            return True
        first = self._image_size == (0, 0)
        same_size = self._image_size == (image.width(), image.height())
        pix = QPixmap.fromImage(image)
        if pix.isNull():
            return False
        self.item.setPixmap(pix)
        self._image_size = (image.width(), image.height())
        # A little margin around the image, so it can be panned to the middle.
        w, h = self._image_size
        self.setSceneRect(QRectF(-w, -h, 3 * w, 3 * h))
        if first or not same_size:
            self.fit()
        return True

    def set_overlay(self, pixmap: QPixmap | None) -> None:
        """Lay ``pixmap`` over the image (None removes it). The views share
        one pixmap: Qt copies its pixels only if someone changes it."""
        self.overlay.setPixmap(pixmap if pixmap is not None else QPixmap())
        # Redraw the whole view ourselves. Qt would do it too, but a moment
        # later, and it forgets the overlay's old area if part of the view is
        # painted before that. Hiding the selection bar, which lies on top of
        # a view, causes exactly that: the darkening stayed on screen.
        self.viewport().update()

    def has_image(self) -> bool:
        return self._image_size != (0, 0)

    # -- zoom & pan ---------------------------------------------------------

    def zoom(self) -> float:
        return self.transform().m11()

    def fit(self) -> None:
        """Zoom so the whole image fits, centred."""
        if not self.has_image():
            return
        w, h = self._image_size
        self.fitInView(QRectF(0, 0, w, h), Qt.AspectRatioMode.KeepAspectRatio)
        self.viewChanged.emit()

    def set_zoom(self, factor: float) -> None:
        factor = max(MIN_ZOOM, min(MAX_ZOOM, factor))
        self.setTransform(QTransform.fromScale(factor, factor))

    def center_point(self) -> QPointF:
        """The scene point at the middle of the view."""
        return self.mapToScene(self.viewport().rect().center())

    def apply_view(self, zoom: float, center: QPointF) -> None:
        """Copy another view's zoom and centre (used by ViewSync)."""
        self._syncing = True
        try:
            self.set_zoom(zoom)
            self.centerOn(center)
        finally:
            self._syncing = False

    def _emit_if_user(self) -> None:
        if not self._syncing:
            self.viewChanged.emit()

    def wheelEvent(self, event: QWheelEvent) -> None:
        if not self.has_image():
            return
        steps = event.angleDelta().y() / 120          # one notch = 120
        factor = 1.25 ** steps
        new = max(MIN_ZOOM, min(MAX_ZOOM, self.zoom() * factor))
        self.scale(new / self.zoom(), new / self.zoom())
        self.viewChanged.emit()

    def set_tool(self, tool: str) -> None:
        """"pick", "similar" or "box" (see toolbar.py)."""
        self._box_tool = tool == "box"
        self._idle_cursor = (Qt.CursorShape.ArrowCursor if tool == "pick"
                             else Qt.CursorShape.CrossCursor)
        self.viewport().setCursor(self._idle_cursor)

    def _start_pan(self, pos: QPointF) -> None:
        self._pan_from = pos
        self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)

    def _pixel_at(self, pos: QPointF) -> tuple[int, int]:
        """The image pixel under a mouse position (may lie outside the image)."""
        p = self.item.mapFromScene(self.mapToScene(pos.toPoint()))
        return math.floor(p.x()), math.floor(p.y())

    def mousePressEvent(self, event: QMouseEvent) -> None:
        event.accept()
        if event.button() == Qt.MouseButton.MiddleButton:
            self._start_pan(event.position())
        elif event.button() == Qt.MouseButton.LeftButton:
            self._press = (event.position(), event.modifiers())

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._press is not None and self._pan_from is None:
            start, mods = self._press
            if (self._box_to is not None or
                    (event.position() - start).manhattanLength() >= self.DRAG_START):
                if self._box_tool:
                    self._box_to = event.position()
                    self.viewport().update()
                elif mods & Qt.KeyboardModifier.ShiftModifier:
                    self._start_pan(start)
        if self._pan_from is not None:
            delta = event.position() - self._pan_from
            self._pan_from = event.position()
            h, v = self.horizontalScrollBar(), self.verticalScrollBar()
            h.setValue(h.value() - round(delta.x()))
            v.setValue(v.value() - round(delta.y()))
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        event.accept()
        press, box_to, panned = self._press, self._box_to, self._pan_from is not None
        if event.button() == Qt.MouseButton.LeftButton:
            self._press = self._box_to = None
        if panned:
            self._pan_from = None
            self.viewport().setCursor(self._idle_cursor)
            return
        if event.button() != Qt.MouseButton.LeftButton or press is None or not self.has_image():
            return
        w, h = self._image_size
        x, y = self._pixel_at(press[0])
        if box_to is not None:
            self.viewport().update()             # remove the drawn rectangle
            x1, y1 = self._pixel_at(box_to)
            # Only if the rectangle touches the image at all.
            if max(x, x1) >= 0 and max(y, y1) >= 0 and min(x, x1) < w and min(y, y1) < h:
                self.boxSelected.emit(x, y, x1, y1, press[1])
        elif 0 <= x < w and 0 <= y < h:
            self.pixelClicked.emit(x, y, press[1])
        else:
            self.emptyClicked.emit(press[1])

    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)
        if self._box_to is not None and self._press is not None:
            p = QPainter(self.viewport())
            fill = QColor(self._accent)
            fill.setAlpha(45)
            p.setPen(QPen(self._accent, 1.5, Qt.PenStyle.DashLine))
            p.setBrush(fill)
            p.drawRect(QRectF(self._press[0], self._box_to).normalized())
            p.end()

    def drawBackground(self, painter: QPainter, rect: QRectF) -> None:
        """Flat background, plus a checkerboard behind the image area only,
        so transparent pixels show as checks."""
        painter.fillRect(rect, self._bg)
        if self.has_image():
            w, h = self._image_size
            area = rect.intersected(QRectF(0, 0, w, h))
            if not area.isEmpty():
                painter.save()
                painter.resetTransform()         # checks stay the same size at any zoom
                painter.fillRect(self.mapFromScene(area).boundingRect(), self._checker)
                painter.restore()


class ViewSync:
    """Keeps several ImageViews at the same zoom and position."""

    def __init__(self):
        self.views: list[ImageView] = []
        self._busy = False

    def add(self, view: ImageView) -> None:
        self.views.append(view)
        view.viewChanged.connect(lambda v=view: self._follow(v))

    def remove(self, view: ImageView) -> None:
        if view in self.views:
            self.views.remove(view)

    def _follow(self, leader: ImageView) -> None:
        if self._busy:
            return
        self._busy = True
        try:
            zoom, center = leader.zoom(), leader.center_point()
            for v in self.views:
                if v is not leader and v.isVisible() and v.has_image():
                    v.apply_view(zoom, center)
        finally:
            self._busy = False

    def match(self, follower: ImageView) -> None:
        """Bring a newly shown view to the others' zoom and position."""
        for v in self.views:
            if v is not follower and v.isVisible() and v.has_image():
                follower.apply_view(v.zoom(), v.center_point())
                return


class Pane(QFrame):
    """One view in the viewport: the image and, floating at its top-left, that
    view's option pills."""

    def __init__(self, name: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.name = name
        self.view = ImageView(self)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.view)
        # The options float over the view (a child placed by hand, not in
        # the layout), like the Figma design's pills over the image.
        self.options = QWidget(self)
        self.options_row = W.FlowLayout(self.options)     # wraps when the pane is narrow
        # Qt re-lays the options out on its own (shown, hidden, restyled) and
        # may shrink them to their minimum; re-place them after it does.
        self.options.installEventFilter(self)
        self._place_pending = False
        self.hint = W.label("", "hint")
        self.hint.setParent(self)
        self.hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._metrics = Metrics()

    def apply_metrics(self, m: Metrics, palette: Palette) -> None:
        self._metrics = m
        self.options_row.setSpacing(m.px(8))
        self.view.set_colors(palette)
        self._place()

    def add_option(self, widget: QWidget) -> None:
        self.options_row.addWidget(widget)
        self._place()

    def set_hint(self, text: str) -> None:
        self.hint.setText(text)
        self.hint.setVisible(bool(text))
        self._place()

    def _place(self) -> None:
        m = self._metrics.px(14)
        width = max(50, self.width() - 2 * m)
        self.options.setGeometry(m, m, width, self.options_row.heightForWidth(width))
        self.hint.setGeometry(0, 0, self.width(), self.height())
        self.hint.raise_()
        self.options.raise_()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._place()

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if obj is self.options and event.type() in (QEvent.Type.LayoutRequest,
                                                    QEvent.Type.Show, QEvent.Type.Resize):
            if not self._place_pending:
                self._place_pending = True
                QTimer.singleShot(0, self._deferred_place)
        return super().eventFilter(obj, event)

    def _deferred_place(self) -> None:
        self._place_pending = False
        self._place()


class ViewportArea(QFrame):
    """The image area: one rounded unit holding the panes of the toggle tabs
    that are on, side by side with equal widths.

    The divider lines are simply this frame's background, showing through a
    2-pixel gap between the panes.
    """

    def __init__(self, names: list[str], parent: QWidget | None = None):
        super().__init__(parent)
        self.setProperty("card", "views")
        self.sync = ViewSync()
        self.panes: dict[str, Pane] = {}
        self.row = QHBoxLayout(self)
        self.row.setContentsMargins(0, 0, 0, 0)
        for name in names:
            pane = Pane(name)
            self.panes[name] = pane
            self.sync.add(pane.view)
            self.row.addWidget(pane, 1)       # stretch 1 each = equal widths
            pane.hide()
        self.corners = W.CornerOverlay(self, square_top_right=True, inner_shadow=True)
        self.selection_bar = SelectionBar(self)
        self._margin = 14

    def apply_metrics(self, m: Metrics, palette: Palette) -> None:
        self.row.setSpacing(2)
        self.corners.set_look(palette.window, m)
        self.selection_bar.apply_metrics(m)
        self._margin = m.px(14)
        for pane in self.panes.values():
            pane.apply_metrics(m, palette)

    def set_visible_panes(self, names: list[str]) -> None:
        for name, pane in self.panes.items():
            pane.setVisible(name in names)
        self.corners.raise_()
        self.selection_bar.raise_()

    def show_selection(self, text: str, can_merge: bool = False) -> None:
        """Show the action bar with ``text`` ("" hides it)."""
        self.selection_bar.setVisible(bool(text))
        if text:
            self.selection_bar.show_text(text, can_merge)
            self.place_bar()

    def place_bar(self) -> None:
        self.selection_bar.place(self.width(), self.height(), self._margin)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.place_bar()

    def visible_names(self) -> list[str]:
        return [n for n, p in self.panes.items() if p.isVisibleTo(self)]
