"""dropper.py - the color dropper: pick a color by clicking in the Original view.

Why a window of its own
-----------------------
While the color picker is open, the main window is *blocked*: it gets no
clicks at all, so that nobody can edit the project halfway through choosing a
color. That also blocks the views.

Qt lets windows that belong to the open dialog through. So the dropper is a
see-through window that belongs to the picker and lies exactly over the
Original view. It gets the mouse instead of the view, and passes zooming and
panning on to it. Everything else in the main window stays blocked.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QMouseEvent, QPainter, QPainterPath,
                           QPaintEvent, QRegion, QWheelEvent)
from PySide6.QtWidgets import QWidget

from ..palette import RGB
from . import theme
from . import widgets as W
from .viewport import ImageView

Sample = Callable[[int, int], "RGB | None"]


class ColorDropper(QWidget):
    """The layer over ``view``. ``sample(x, y)`` gives the color of an image
    pixel, or None where there's nothing to pick (a transparent pixel).

    Click: pick the color. Wheel: zoom. Middle-drag or Shift+drag: pan.
    """

    picked = Signal(object)                      # (r, g, b)

    def __init__(self, dialog: QWidget, view: ImageView, sample: Sample):
        super().__init__(dialog, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint |
                         Qt.WindowType.NoDropShadowWindowHint |
                         # The keyboard stays with the picker, so Esc and Enter work.
                         Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self._dialog, self._view, self._sample = dialog, view, sample
        self._mouse: QPointF | None = None       # where the mouse is, None = not over the view
        self._color: RGB | None = None           # the color under it
        self._pan_from: QPointF | None = None
        dialog.installEventFilter(self)          # follow both when they move
        view.viewport().installEventFilter(self)

    def view_area(self) -> QRect:
        """The view's place on the screen."""
        area = self._view.viewport()
        return QRect(area.mapToGlobal(QPoint(0, 0)), area.size())

    def start(self) -> None:
        self._mouse = self._color = self._pan_from = None
        self.place()
        self.show()
        self.raise_()

    def place(self) -> None:
        """Cover the view, except where the picker is. (Windows keeps this
        window above the picker, so without the hole the picker couldn't be
        clicked anymore.)"""
        self.setGeometry(self.view_area())
        hole = self._dialog.frameGeometry().translated(-self.pos())
        rest = QRegion(self.rect()).subtracted(QRegion(hole))
        # (Qt reads an empty mask as "no mask", so leave a single pixel.)
        self.setMask(rest if not rest.isEmpty() else QRegion(0, 0, 1, 1))

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if self.isVisible() and event.type() in (QEvent.Type.Move, QEvent.Type.Resize):
            self.place()
        return super().eventFilter(obj, event)

    # -- mouse --------------------------------------------------------------

    def _look(self, pos: QPointF | None) -> None:
        """Find the color at ``pos`` and show it beside the mouse."""
        old = self._card()
        pixel = self._view.image_pixel(pos) if pos is not None else None
        self._mouse, self._color = pos, self._sample(*pixel) if pixel is not None else None
        for box in (old, self._card()):          # redraw only where the card was and is
            if box is not None:
                self.update(box.toAlignedRect().adjusted(-2, -2, 2, 2))

    def mousePressEvent(self, event: QMouseEvent) -> None:
        shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        left = event.button() == Qt.MouseButton.LeftButton
        if event.button() == Qt.MouseButton.MiddleButton or (left and shift):
            self._pan_from = event.position()
            self._look(None)
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        elif left:
            self._look(event.position())
            if self._color is not None:
                self.picked.emit(self._color)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._pan_from is None:
            self._look(event.position())
        else:
            self._view.pan_by(event.position() - self._pan_from)
            self._pan_from = event.position()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._pan_from is not None and not event.buttons():
            self._pan_from = None
            self.setCursor(Qt.CursorShape.CrossCursor)
            self._look(event.position())

    def wheelEvent(self, event: QWheelEvent) -> None:
        self._view.zoom_at(event.position(), event.angleDelta().y() / 120)
        self._look(event.position())
        event.accept()

    def leaveEvent(self, event: QEvent) -> None:
        self._look(None)

    # -- drawing ------------------------------------------------------------

    def _font(self) -> QFont:
        f = QFont(theme.FONT_UI)
        f.setBold(True)
        f.setPixelSize(theme.current()[1].pt(12))
        return f

    def _text(self) -> str:
        return theme.code(self._color) if self._color is not None else ""

    def _card(self) -> QRectF | None:
        """Where the card with the color goes: beside the mouse, on the side
        with room for it."""
        if self._mouse is None or self._color is None:
            return None
        m, fm = theme.current()[1], QFontMetrics(self._font())
        w, h = fm.horizontalAdvance(self._text()) + m.px(52), m.px(38)
        gap, x, y = m.px(16), self._mouse.x(), self._mouse.y()
        left = x + gap if x + gap + w <= self.width() else x - gap - w
        top = y + gap if y + gap + h <= self.height() else y - gap - h
        return QRectF(left, top, w, h)

    def paintEvent(self, event: QPaintEvent) -> None:
        p = QPainter(self)
        # Not quite see-through: Windows sends clicks on fully see-through
        # parts of a window to whatever is behind it.
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        p.fillRect(event.rect(), QColor(0, 0, 0, 1))
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        card = self._card()
        if card is not None and self._color is not None:
            pal, m = theme.current()
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(QColor(pal.mid))
            p.setBrush(QColor(pal.window))
            p.drawRoundedRect(card.adjusted(.5, .5, -.5, -.5), card.height() / 2, card.height() / 2)
            d = card.height() - m.px(10)
            circle = QPainterPath()
            circle.addEllipse(QRectF(card.left() + m.px(5), card.top() + m.px(5), d, d))
            W.paint_swatch(p, circle, QColor(*self._color))
            p.setFont(self._font())
            p.setPen(QColor(pal.text))
            p.drawText(card.adjusted(d + m.px(12), 0, 0, 0),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self._text())
        p.end()
