"""viewport.py - the image views: zoom, pan, split panes.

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
Each toggle tab that's on gets a :class:`Pane` (the view and its own tools).
:class:`ViewportArea` lays them out: two side by side or stacked, three with
the first one across the top, four as quadrants.

Panes share zoom and position through :class:`ViewSync`: when one view
changes, the others copy its scale and centre point, so all panes always
show the same part of the texture.
"""

from __future__ import annotations

import math
from collections.abc import Iterable

import numpy as np
from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (QBrush, QColor, QImage, QMouseEvent, QPainter, QPaintEvent, QPen,
                           QPixmap, QRegion, QTransform, QWheelEvent)
from PySide6.QtWidgets import (QFrame, QGraphicsPixmapItem, QGraphicsScene, QGraphicsView,
                               QGridLayout, QHBoxLayout, QWidget)

from . import widgets as W
from .selection import SelectionBar
from .theme import Metrics, Palette
from .toolbar import set_slider_size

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
    resized = Signal()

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
        pix = QPixmap.fromImage(image)
        if pix.isNull():
            return False
        self.item.setPixmap(pix)
        self._image_size = (image.width(), image.height())
        # A little margin around the image, so it can be panned to the middle.
        w, h = self._image_size
        self._syncing = True                # (this may scroll, but it's not the user)
        self.setSceneRect(QRectF(-w, -h, 3 * w, 3 * h))
        self._syncing = False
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

    def image_center(self) -> QPointF:
        return QPointF(self._image_size[0] / 2, self._image_size[1] / 2)

    def fit_zoom(self) -> float:
        """The largest zoom at which the whole image fits."""
        room, (w, h) = self.viewport().size(), self._image_size
        return max(1e-4, min((room.width() - 4) / w, (room.height() - 4) / h))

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
            # Not set_zoom: a huge image may need less than MIN_ZOOM to fit.
            self.setTransform(QTransform.fromScale(zoom, zoom))
            self.centerOn(center)
        finally:
            self._syncing = False

    def _emit_if_user(self) -> None:
        if not self._syncing:
            self.viewChanged.emit()

    def resizeEvent(self, event) -> None:
        self._syncing = True                # Qt scrolls to keep the centre: not the user
        super().resizeEvent(event)
        self._syncing = False
        self.resized.emit()

    def wheelEvent(self, event: QWheelEvent) -> None:
        if not self.has_image():
            return
        new = self._zoomed(event.angleDelta().y() / 120)     # one notch = 120
        self.scale(new / self.zoom(), new / self.zoom())
        self.viewChanged.emit()

    def _zoomed(self, steps: float) -> float:
        """The zoom after ``steps`` notches of the wheel, within the limits."""
        return max(min(MIN_ZOOM, self.zoom()), min(MAX_ZOOM, self.zoom() * 1.25 ** steps))

    def zoom_at(self, pos: QPointF, steps: float) -> None:
        """Zoom like the wheel does, but around ``pos`` instead of the mouse.
        (For the color dropper: Qt only zooms around the mouse if no other
        window is on top of the view.)"""
        if not self.has_image():
            return
        fixed = self._scene_point(pos)           # this spot stays where it is
        self._syncing = True                     # (report one change, at the end)
        zoom = self._zoomed(steps)
        self.setTransform(QTransform.fromScale(zoom, zoom))
        self.pan_by(pos - self.viewportTransform().map(fixed))
        self._syncing = False
        self.viewChanged.emit()

    def pan_by(self, delta: QPointF) -> None:
        """Move the image by ``delta`` screen pixels."""
        h, v = self.horizontalScrollBar(), self.verticalScrollBar()
        h.setValue(h.value() - round(delta.x()))
        v.setValue(v.value() - round(delta.y()))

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

    def image_pixel(self, pos: QPointF) -> tuple[int, int] | None:
        """The image pixel under a mouse position, or None beside the image."""
        (x, y), (w, h) = self._pixel_at(pos), self._image_size
        return (x, y) if 0 <= x < w and 0 <= y < h else None

    def _scene_point(self, pos: QPointF) -> QPointF:
        """Like ``mapToScene``, but without rounding to whole screen pixels."""
        inverse, _ok = self.viewportTransform().inverted()
        return inverse.map(pos)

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
            self.pan_by(event.position() - self._pan_from)
            self._pan_from = event.position()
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
    """Keeps several ImageViews at the same zoom and position.

    ``fitted`` is True until the user zooms or pans. As long as it is, the
    image is fitted again whenever the views change size.
    """

    def __init__(self):
        self.views: list[ImageView] = []
        self.fitted = True
        self._zoom, self._center = 1.0, QPointF()     # what the user chose, if not fitted
        self._busy = False

    def add(self, view: ImageView) -> None:
        self.views.append(view)
        view.viewChanged.connect(lambda v=view: self._follow(v))
        view.resized.connect(self.arrange)

    def _showing(self) -> list[ImageView]:
        return [v for v in self.views if v.isVisible() and v.has_image()]

    def _follow(self, leader: ImageView) -> None:
        if self._busy:
            return
        self._busy = True
        try:
            self.fitted = False
            self._zoom, self._center = leader.zoom(), leader.center_point()
            for v in self._showing():
                if v is not leader:
                    v.apply_view(self._zoom, self._center)
        finally:
            self._busy = False

    def fit(self) -> None:
        """Zoom so the whole image fits in every view, also the smallest."""
        self.fitted = True
        self.arrange()

    def arrange(self) -> None:
        """Bring all views to the shared zoom and position (after one was
        shown, resized or got a new image)."""
        views = self._showing()
        if not views:
            return
        zoom, center = self._zoom, self._center
        if self.fitted:
            zoom, center = min(v.fit_zoom() for v in views), views[0].image_center()
        for v in views:
            v.apply_view(zoom, center)


class Pane(QFrame):
    """One view in the viewport: the image, or a hint while there is none.
    The view's own tools float over it, at the top left."""

    def __init__(self, name: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.name = name
        self.view = ImageView(self)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.view)
        # A child placed by hand, not in the layout. The tools wrap when the
        # pane is narrow.
        self.tools = QWidget(self)
        self.tools_flow = W.FlowLayout(self.tools)
        self._tools: list[QWidget] = []
        self._small, self._widest = False, 0     # short sliders?; the widest tool
        self._margin, self._place_pending = 14, False
        # Qt lays the tools out on its own when one changes size. Place them
        # again after it does.
        self.tools.installEventFilter(self)
        self.hint = W.label("", "hint")
        self.hint.setParent(self)
        self.hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.hint.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def add_tools(self, widgets: Iterable[QWidget]) -> None:
        for w in widgets:
            self._tools.append(w)
            self.tools_flow.addWidget(w)

    def _sliders(self) -> list[W.LabeledSlider]:
        return [w for w in self._tools if isinstance(w, W.LabeledSlider)]

    def apply_metrics(self, m: Metrics, palette: Palette) -> None:
        self.view.set_colors(palette)
        self._margin = m.px(14)
        self.tools_flow.setSpacing(m.px(8))
        self._small = False
        set_slider_size(self._sliders(), False)
        for w in self._tools:
            if isinstance(w, W.PillGroup):
                w.set_margins(m)
            w.ensurePolished()                   # (the size depends on the stylesheet)
        self._widest = max((w.sizeHint().width() for w in self._tools), default=0)
        self.place_tools()

    def place_tools(self) -> None:
        width = max(50, self.width() - 2 * self._margin)
        small = width < self._widest
        if small != self._small:
            self._small = small
            set_slider_size(self._sliders(), small)
        self.tools_flow.invalidate()
        self.tools.setGeometry(self._margin, self._margin, width,
                               self.tools_flow.heightForWidth(width))
        self.tools_flow.activate()
        # Cut the widget down to the tools, so that the gaps between them let
        # the mouse through to the image.
        shape = QRegion()
        for w in self._tools:
            shape = shape.united(QRegion(w.geometry()))
        if self._tools:
            self.tools.setMask(shape)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if obj is self.tools and event.type() == QEvent.Type.LayoutRequest and \
                not self._place_pending:
            self._place_pending = True
            QTimer.singleShot(0, self, self._place_later)
        return super().eventFilter(obj, event)

    def _place_later(self) -> None:
        self._place_pending = False
        self.place_tools()

    def set_hint(self, text: str) -> None:
        self.hint.setText(text)
        self.hint.setVisible(bool(text))
        self.hint.raise_()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.hint.setGeometry(self.rect())       # over the view, not in the layout
        self.place_tools()


def places(count: int, stacked: bool) -> list[tuple[int, int, int, int]]:
    """Where ``count`` views go: the (row, column, rows, columns) of each."""
    if count == 2 and not stacked:
        return [(0, 0, 1, 1), (0, 1, 1, 1)]
    if count <= 2:
        return [(row, 0, 1, 1) for row in range(count)]
    quarters = [(0, 0, 1, 1), (0, 1, 1, 1), (1, 0, 1, 1), (1, 1, 1, 1)]
    return [(0, 0, 1, 2), *quarters[2:]] if count == 3 else quarters


class ViewportArea(QFrame):
    """The image area: one rounded unit holding the panes of the toggle tabs
    that are on, in a grid (see :func:`places`).

    The divider lines are simply this frame's background, showing through a
    2-pixel gap between the panes.
    """

    def __init__(self, names: list[str], parent: QWidget | None = None):
        super().__init__(parent)
        self.setProperty("card", "views")
        self.sync = ViewSync()
        self.panes: dict[str, Pane] = {}
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self._shown: list[str] = []
        for name in names:
            pane = Pane(name, self)
            self.panes[name] = pane
            self.sync.add(pane.view)
            pane.hide()
        self.corners = W.CornerOverlay(self, square_top_right=True, inner_shadow=True)
        self.selection_bar = SelectionBar(self)
        self._margin = 14

    def apply_metrics(self, m: Metrics, palette: Palette) -> None:
        self.grid.setSpacing(2)
        self.corners.set_look(palette.window, m)
        self.selection_bar.apply_metrics(m)
        self._margin = m.px(14)
        for pane in self.panes.values():
            pane.apply_metrics(m, palette)

    def set_layout(self, names: list[str], stacked: bool) -> None:
        """Show these views, in this order. ``stacked``: two of them go on
        top of each other instead of side by side."""
        self._shown = list(names)
        for pane in self.panes.values():
            self.grid.removeWidget(pane)
            pane.setVisible(pane.name in names)
        spots = places(len(names), stacked)
        for name, spot in zip(names, spots):
            self.grid.addWidget(self.panes[name], *spot)
        for i in range(2):                       # equal rows and columns; unused ones get nothing
            self.grid.setRowStretch(i, int(any(s[0] == i for s in spots)))
            self.grid.setColumnStretch(i, int(any(s[1] <= i < s[1] + s[3] for s in spots)))
        self.grid.activate()
        self.sync.arrange()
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

    def clear_images(self) -> None:
        """Empty the views. The next image is fitted."""
        for pane in self.panes.values():
            pane.view.set_image(None)
        self.sync.fitted = True

    def visible_names(self) -> list[str]:
        """The views that are on, in the order of their tabs."""
        return list(self._shown)
