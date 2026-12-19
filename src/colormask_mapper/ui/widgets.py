"""widgets.py - the small reusable pieces the editor is built from.

Most look comes from the stylesheet (theme.py). The helpers here create
standard Qt widgets with the right *dynamic properties* (``pill``, ``card``,
``role``) so the stylesheet can find them, and add the few things a
stylesheet can't do: drop shadows, and perfectly round color dots.

Qt basics used throughout
-------------------------
- **Widgets** are the visible pieces (buttons, labels, frames). A widget
  inside another is its *child*; deleting a parent deletes its children.
- **Layouts** (``QHBoxLayout``, ``QVBoxLayout``, ``QGridLayout``) position
  children automatically and resize them with the window.
- **Signals and slots**: a widget *emits* a signal when something happens
  (``button.clicked``), and any function connected to it
  (``button.clicked.connect(self.save)``) is called. Our own widgets declare
  signals as class attributes: ``clicked = Signal(object)``.
- **Painting**: a custom widget overrides ``paintEvent`` and draws with a
  ``QPainter``. Qt calls it whenever the widget needs redrawing; we ask for
  that with ``self.update()``.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import (QEvent, QObject, QPoint, QPointF, QRect, QRectF, QSize, Qt,
                            Signal)
from PySide6.QtGui import (QColor, QEnterEvent, QFont, QIcon, QMouseEvent, QPainter, QPaintEvent,
                           QPainterPath, QPen, QPixmap, QResizeEvent)
from PySide6.QtWidgets import (QFrame, QGraphicsDropShadowEffect, QHBoxLayout, QLabel, QLayout,
                               QLayoutItem, QPushButton, QScrollArea, QSizePolicy, QSlider,
                               QSplitter, QSplitterHandle, QToolButton, QWidget)

from .theme import FONT_UI, Metrics


def restyle(widget: QWidget) -> None:
    """Re-apply the stylesheet after changing a dynamic property.

    Qt matches ``[prop="value"]`` selectors when a widget is first styled
    ("polished"). Changing the property later needs an unpolish + polish so
    the new value is picked up.
    """
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


def pill(text: str, checkable: bool = False, tooltip: str = "", kind: str = "dark") -> QPushButton:
    """A rounded button. ``kind``: "dark" (normal pill) or "small" (in cards)."""
    b = QPushButton(text)
    b.setProperty("pill", kind)
    b.setCheckable(checkable)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    if tooltip:
        b.setToolTip(tooltip)
    return b


def chevron_icon(size: int, circle: str, arrow: str, gap: int = 0) -> QIcon:
    """The design's little round "v" badge (used on Merge Channel).

    Drawn with QPainter rather than typed as a character, because the
    bundled fonts have no down-arrow glyph. ``gap`` adds empty space on the
    left, because Qt has no setting for the space between text and icon.
    """
    ratio = 2                                   # draw at 2x for sharp edges on HiDPI
    pix = QPixmap((size + gap) * ratio, size * ratio)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.translate(gap * ratio, 0)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(circle))
    s = size * ratio
    p.drawEllipse(QRectF(0, 0, s, s))
    pen = QPen(QColor(arrow), s * 0.13)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.drawPolyline([QPointF(s * 0.30, s * 0.42), QPointF(s * 0.50, s * 0.62),
                    QPointF(s * 0.70, s * 0.42)])
    p.end()
    pix.setDevicePixelRatio(ratio)
    return QIcon(pix)


class FlowLayout(QLayout):
    """Lays widgets out in a row and wraps to the next line when the row is
    full, like words in a paragraph. (Qt has no built-in one; this is the
    classic "flow layout" from Qt's examples, trimmed down.)"""

    def __init__(self, parent: QWidget | None = None, spacing: int = 8):
        super().__init__(parent)
        self._items: list[QLayoutItem] = []
        self.setSpacing(spacing)
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item: QLayoutItem) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self) -> Qt.Orientation:
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._arrange(QRect(0, 0, width, 0), move=False)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._arrange(rect, move=True)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        return size

    def _arrange(self, rect: QRect, move: bool) -> int:
        """Place the items (if ``move``); return the height they need."""
        x, y, line_h, gap = rect.x(), rect.y(), 0, self.spacing()
        for item in self._items:
            widget = item.widget()
            if widget is not None and widget.isHidden():
                continue
            hint = item.sizeHint()
            if x + hint.width() > rect.right() + 1 and line_h > 0:
                x, y, line_h = rect.x(), y + line_h + gap, 0      # wrap
            if move:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x += hint.width() + gap
            line_h = max(line_h, hint.height())
        return y + line_h - rect.y()


def label(text: str = "", role: str = "") -> QLabel:
    lab = QLabel(text)
    if role:
        lab.setProperty("role", role)
    return lab


def add_shadow(widget: QWidget, metrics: Metrics, color: str = "#40000000") -> None:
    """The design's soft drop shadow: offset 5,5 blur 12 at design scale."""
    effect = QGraphicsDropShadowEffect(widget)
    effect.setBlurRadius(metrics.px(14))
    effect.setOffset(metrics.px(3), metrics.px(3))
    effect.setColor(QColor(color))
    widget.setGraphicsEffect(effect)


def card(kind: str = "dark") -> QFrame:
    """A frame styled by the stylesheet's ``card`` rules (see theme.py)."""
    f = QFrame()
    f.setProperty("card", kind)
    return f


class PillGroup(QFrame):
    """A light pill holding a label and a control, e.g. ``Channels: - 8 +``."""

    def __init__(self, text: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self.setProperty("pill", "group")
        self.row = QHBoxLayout(self)
        self.row.setContentsMargins(14, 0, 14, 0)
        self.row.setSpacing(6)
        if text:
            self.row.addWidget(label(text))

    def set_margins(self, metrics: Metrics) -> None:
        self.row.setContentsMargins(metrics.px(14), 0, metrics.px(14), 0)


class Stepper(PillGroup):
    """``Label: (-) value (+)`` inside a light pill. Emits ``valueChanged``."""

    valueChanged = Signal(int)

    def __init__(self, text: str, minimum: int, maximum: int, value: int,
                 tooltip: str = "", parent: QWidget | None = None):
        super().__init__(text, parent)
        self._min, self._max, self._value = minimum, maximum, value
        self.minus = QToolButton()
        self.minus.setText("\u2212")          # a real minus sign, wider than "-"
        self.plus = QToolButton()
        self.plus.setText("+")
        self.value_label = label(str(value))
        self.value_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        for w in (self.minus, self.value_label, self.plus):
            self.row.addWidget(w)
        self.minus.clicked.connect(lambda: self.setValue(self._value - 1, emit=True))
        self.plus.clicked.connect(lambda: self.setValue(self._value + 1, emit=True))
        if tooltip:
            self.setToolTip(tooltip)
        self._sync()

    def value(self) -> int:
        return self._value

    def setValue(self, value: int, emit: bool = False) -> None:
        value = max(self._min, min(self._max, int(value)))
        changed = value != self._value
        self._value = value
        self._sync()
        if changed and emit:
            self.valueChanged.emit(value)

    def _sync(self) -> None:
        self.value_label.setText(str(self._value))
        self.minus.setEnabled(self._value > self._min)
        self.plus.setEnabled(self._value < self._max)


class LabeledSlider(PillGroup):
    """``Label: ----o---- 1.0`` inside a light pill.

    Qt sliders work in whole numbers, so the slider runs over
    ``0 .. (maximum / step)`` and we divide by ``1 / step``. Emits
    ``committed(float)`` once when the user lets go (or clicks the track,
    or uses the keyboard), not on every pixel of a drag: re-grouping a big
    image on every pixel would make dragging stutter. ``moved(float)``
    fires while dragging, for live text.
    """

    committed = Signal(float)
    moved = Signal(float)

    def __init__(self, text: str, maximum: float, step: float, value: float,
                 tooltip: str = "", parent: QWidget | None = None):
        super().__init__(text, parent)
        self._steps_per_unit = round(1 / step)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, round(maximum * self._steps_per_unit))
        self.slider.setPageStep(max(1, self._steps_per_unit // 2))
        self.slider.setMinimumWidth(110)
        self.value_label = label()
        self.value_label.setMinimumWidth(28)
        self.row.addWidget(self.slider, 1)
        self.row.addWidget(self.value_label)
        self.setValue(value)
        self.slider.valueChanged.connect(self._on_change)
        self.slider.sliderReleased.connect(lambda: self.committed.emit(self.value()))
        if tooltip:
            self.setToolTip(tooltip)

    def value(self) -> float:
        return self.slider.value() / self._steps_per_unit

    def setValue(self, value: float) -> None:
        self.slider.blockSignals(True)       # a programmatic change isn't a user edit
        self.slider.setValue(round(value * self._steps_per_unit))
        self.slider.blockSignals(False)
        self.value_label.setText(f"{self.value():.1f}")

    def _on_change(self, _raw: int) -> None:
        self.value_label.setText(f"{self.value():.1f}")
        self.moved.emit(self.value())
        if not self.slider.isSliderDown():   # click on the track / arrow keys
            self.committed.emit(self.value())


class ColorDot(QWidget):
    """A round color swatch (or the channel-letter badge, with ``text``).

    Emits ``clicked(modifiers)`` on a left click, so the receiver can tell a
    plain click from Shift+click, and ``hovered(bool)`` when the mouse enters
    or leaves (used for the enlarged swatch preview).
    """

    clicked = Signal(object)        # Qt.KeyboardModifier flags
    hovered = Signal(bool)

    def __init__(self, color: str | QColor, size: int, text: str = "",
                 text_color: str = "#d9d9d9", font_family: str = FONT_UI,
                 parent: QWidget | None = None):
        super().__init__(parent)
        self._color = QColor(color)
        self._text = text
        self._text_color = QColor(text_color)
        self._font_family = font_family
        self._outline: QColor | None = None
        self.clip: Callable[[], QPainterPath] | None = None   # set by SwatchTray
        self.setFixedSize(size, size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_color(self, color: str | QColor) -> None:
        self._color = QColor(color)
        self.update()

    def color(self) -> QColor:
        return QColor(self._color)

    def set_outline(self, color: str | None) -> None:
        self._outline = QColor(color) if color else None
        self.update()

    def set_text(self, text: str, text_color: str | None = None) -> None:
        self._text = text
        if text_color:
            self._text_color = QColor(text_color)
        self.update()

    def sizeHint(self) -> QSize:
        return self.size()

    def paintEvent(self, event: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)   # smooth circle edges
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        if self._outline is not None:
            p.setPen(QPen(self._outline, 2))
        else:
            p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self._color)
        if self.clip is None:
            p.drawEllipse(r)
        else:
            # Draw only the part inside the tray's rounded shape. Intersecting
            # the two shapes keeps smooth edges; QPainter's own clipping doesn't.
            circle = QPainterPath()
            circle.addEllipse(r)
            p.drawPath(circle.intersected(self.clip()))
        if self._text:
            f = QFont(self._font_family)
            f.setBold(True)
            f.setPixelSize(max(8, int(self.height() * 0.62)))
            p.setFont(f)
            p.setPen(self._text_color)
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, self._text)
        p.end()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit(event.modifiers())
        super().mouseReleaseEvent(event)

    def enterEvent(self, event: QEnterEvent) -> None:
        self.hovered.emit(True)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self.hovered.emit(False)
        super().leaveEvent(event)


class SwatchPreview(QWidget):
    """The enlarged swatch that pops up while hovering a small one.

    Near-identical colors are hard to tell apart at swatch size, so this
    shows the color as a big circle with its hex and pixel share. It's a
    separate top-level window (``Qt.ToolTip`` flags: no frame, always on
    top, never takes focus) that follows the hovered swatch.
    """

    def __init__(self, metrics: Metrics, card_color: str, text_color: str):
        super().__init__(None, Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self._color = QColor("#000000")
        self._lines: list[str] = []
        self.apply_theme(metrics, card_color, text_color)

    def apply_theme(self, metrics: Metrics, card_color: str, text_color: str) -> None:
        self._m = metrics
        self._card = QColor(card_color)
        self._text = QColor(text_color)
        self.setFixedSize(metrics.px(120), metrics.px(150))

    def show_for(self, anchor: QWidget, color: QColor, lines: list[str]) -> None:
        """Show above (or below, near the screen top) the ``anchor`` widget."""
        self._color = QColor(color)
        self._lines = lines
        top_left = anchor.mapToGlobal(QPoint(0, 0))
        x = top_left.x() + anchor.width() // 2 - self.width() // 2
        y = top_left.y() - self.height() - self._m.px(6)
        screen = anchor.screen().availableGeometry()
        if y < screen.top():
            y = top_left.y() + anchor.height() + self._m.px(6)
        x = max(screen.left(), min(x, screen.right() - self.width()))
        self.move(x, y)
        self.show()
        self.raise_()
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        m = self._m
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self._card)
        p.drawRoundedRect(QRectF(self.rect()), m.px(18), m.px(18))
        d = m.px(96)
        p.setBrush(self._color)
        p.drawEllipse(QRectF((self.width() - d) / 2, m.px(10), d, d))
        f = QFont(FONT_UI)
        f.setBold(True)
        f.setPixelSize(m.pt(12))
        p.setFont(f)
        p.setPen(self._text)
        y = m.px(10) + d + m.px(4)
        line_h = (self.height() - y - m.px(6)) // max(1, len(self._lines))
        for line in self._lines:
            p.drawText(QRectF(0, y, self.width(), line_h), Qt.AlignmentFlag.AlignCenter, line)
            y += line_h
        p.end()


class OverlayBar(QWidget):
    """A thin scrollbar drawn on top of a :class:`SwatchTray`.

    A normal Qt scrollbar takes space from the content. This one floats over
    the bottom of the swatches, and shows only while the channel card is
    hovered or selected and there is something to scroll.
    """

    def __init__(self, tray: SwatchTray):
        super().__init__(tray)
        self._tray = tray
        self._grab: float | None = None
        self.hide()

    def _handle(self) -> QRectF:
        bar = self._tray.horizontalScrollBar()
        total = bar.maximum() + bar.pageStep()
        w = max(24.0, self.width() * bar.pageStep() / max(1, total))
        x = (self.width() - w) * bar.value() / max(1, bar.maximum())
        return QRectF(x, 0, w, self.height())

    def paintEvent(self, event: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(201, 201, 201, 191))
        p.drawRoundedRect(self._handle(), self.height() / 2, self.height() / 2)
        p.end()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self._grab = event.position().x() - self._handle().x()
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._grab is not None:
            bar = self._tray.horizontalScrollBar()
            free = max(1.0, self.width() - self._handle().width())
            bar.setValue(round((event.position().x() - self._grab) / free * bar.maximum()))

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._grab = None
        event.accept()


class SwatchTray(QScrollArea):
    """A horizontal, scrollable row of :class:`ColorDot` swatches, cut off at
    its own rounded (pill) shape."""

    def __init__(self, metrics: Metrics | None = None, parent: QWidget | None = None):
        super().__init__(parent)
        self._m = m = metrics or Metrics()
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(m.tray_h)
        inner = QWidget()
        self.row = QHBoxLayout(inner)
        self.row.setContentsMargins(m.px(4), 0, m.px(4), 0)
        self.row.setSpacing(m.px(4))
        self.row.addStretch(1)
        self.setWidget(inner)
        self._bar_wanted = False
        self.bar = OverlayBar(self)
        self.horizontalScrollBar().valueChanged.connect(lambda _v: self._scrolled())
        self.horizontalScrollBar().rangeChanged.connect(lambda _a, _b: self._update_bar())

    def set_bar_wanted(self, on: bool) -> None:
        """The card tells us when it's hovered or selected."""
        self._bar_wanted = on
        self._update_bar()

    def _update_bar(self) -> None:
        self.bar.setVisible(self._bar_wanted and self.horizontalScrollBar().maximum() > 0)
        self.bar.raise_()
        self.bar.update()

    def _scrolled(self) -> None:
        # Qt moves the already-drawn pixels when scrolling. The dots at the
        # ends are cut to the pill shape, so they must be drawn again.
        for dot in self.findChildren(ColorDot):
            dot.update()
        self.bar.update()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        inset, h = self._m.px(18), self._m.px(5)
        self.bar.setGeometry(inset, self.height() - h - self._m.px(3),
                             max(1, self.width() - 2 * inset), h)
        self._scrolled()

    def _clip_for(self, dot: ColorDot) -> QPainterPath:
        """The tray's pill shape, in ``dot``'s own coordinates."""
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()), self.height() / 2, self.height() / 2)
        return path.translated(QPointF(dot.mapFrom(self, QPoint(0, 0))))

    def clear(self) -> None:
        while self.row.count() > 1:          # keep the final stretch
            item = self.row.takeAt(0)
            w = item.widget() if item else None
            if w is not None:
                w.deleteLater()

    def add(self, dot: ColorDot) -> None:
        dot.clip = lambda: self._clip_for(dot)
        self.row.insertWidget(self.row.count() - 1, dot)

    def wheelEvent(self, event) -> None:
        """Scroll sideways with the ordinary mouse wheel (it has no vertical scroll)."""
        bar = self.horizontalScrollBar()
        if bar.maximum() > 0:
            delta = event.angleDelta().y() or event.angleDelta().x()
            bar.setValue(bar.value() - delta)
            event.accept()
        else:
            event.ignore()                   # let the channel list scroll instead


class CornerOverlay(QWidget):
    """Gives a container smooth rounded corners, on top of whatever is in it.

    A widget's contents are always clipped to a rectangle, and ``setMask``
    can only cut whole pixels (jagged corners). So this transparent widget
    lies over its parent and paints the area *outside* the rounded shape in
    the background color. Mouse events pass through it.

    ``square_top_right`` keeps that corner square (a tab joins it there).
    ``inner_shadow`` draws the design's soft shadow along the top and left.
    """

    def __init__(self, parent: QWidget, square_top_right: bool = False, inner_shadow: bool = False):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._parent = parent
        self._square, self._shadow = square_top_right, inner_shadow
        self._color, self._radius, self._depth = QColor("#000000"), 20, 12
        self._cache: QPixmap | None = None     # redrawn only when the size or look changes
        parent.installEventFilter(self)

    def set_look(self, color: str, metrics: Metrics) -> None:
        self._color = QColor(color)
        self._radius, self._depth = metrics.card_radius, metrics.px(13)
        self._cache = None
        self.update()

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if obj is self._parent and event.type() == QEvent.Type.Resize:
            self.setGeometry(self._parent.rect())
            self.raise_()
        return super().eventFilter(obj, event)

    def resizeEvent(self, event: QResizeEvent) -> None:
        self._cache = None
        super().resizeEvent(event)

    def _shape(self) -> QPainterPath:
        r = QRectF(self.rect())
        path = QPainterPath()
        path.addRoundedRect(r, self._radius, self._radius)
        if self._square:
            corner = QPainterPath()
            corner.addRect(r.right() - self._radius, 0, self._radius, self._radius)
            path = path.united(corner)
        return path

    def _render(self) -> QPixmap:
        ratio = self.devicePixelRatioF()
        pix = QPixmap(self.size() * ratio)
        pix.setDevicePixelRatio(ratio)
        pix.fill(Qt.GlobalColor.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        shape = self._shape()
        if self._shadow:
            # Many faint layers, each shifted a little further, add up to a blur.
            faint = QColor(0, 0, 0, max(1, 64 // self._depth))
            for k in range(1, self._depth + 1):
                p.fillPath(shape.subtracted(shape.translated(k, k)), faint)
        outside = QPainterPath()
        outside.addRect(QRectF(self.rect()))
        p.fillPath(outside.subtracted(shape), self._color)
        p.end()
        return pix

    def paintEvent(self, event: QPaintEvent) -> None:
        if self._cache is None or self._cache.devicePixelRatio() != self.devicePixelRatioF():
            self._cache = self._render()
        p = QPainter(self)
        p.drawPixmap(0, 0, self._cache)
        p.end()


class Grip(QSplitterHandle):
    """The draggable gap between two areas: a short bar shows while hovered."""

    def __init__(self, orientation: Qt.Orientation, splitter: QSplitter):
        super().__init__(orientation, splitter)
        self.setToolTip("Drag to resize")
        self._hover = False

    def enterEvent(self, event: QEnterEvent) -> None:
        self._hover = True
        self.update()

    def leaveEvent(self, event) -> None:
        self._hover = False
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        if not self._hover:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(128, 128, 128))
        c = QPointF(self.rect().center())
        p.drawRoundedRect(QRectF(c.x() - 2, c.y() - 30, 5, 60), 2.5, 2.5)
        p.end()


class GripSplitter(QSplitter):
    """A horizontal ``QSplitter`` with a :class:`Grip` between its parts."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.setChildrenCollapsible(False)

    def createHandle(self) -> QSplitterHandle:
        return Grip(self.orientation(), self)
