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

from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from functools import lru_cache

import numpy as np
from PySide6.QtCore import (QEvent, QObject, QPoint, QPointF, QRect, QRectF, QSize, Qt,
                            Signal)
from PySide6.QtGui import (QColor, QGuiApplication, QEnterEvent, QFont, QFontMetrics, QIcon, QImage, QMouseEvent, QPainter, QPaintEvent,
                           QPainterPath, QPen, QPixmap, QResizeEvent)
from PySide6.QtWidgets import (QAbstractScrollArea, QCheckBox, QFrame, QGraphicsDropShadowEffect, QHBoxLayout, QLabel,
                               QLayout, QLayoutItem, QMenu, QPushButton, QScrollArea, QSizePolicy,
                               QSlider, QSplitter, QSplitterHandle, QToolButton, QVBoxLayout, QWidget)

from . import theme
from .theme import FONT_UI, Metrics


@contextmanager
def busy_cursor() -> Iterator[None]:
    """Show the busy cursor while the ``with`` block runs."""
    QGuiApplication.setOverrideCursor(Qt.CursorShape.BusyCursor)
    try:
        yield
    finally:
        QGuiApplication.restoreOverrideCursor()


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


def set_available(widget: QWidget, on: bool, why: str = "") -> None:
    """Turn a control on or off. While it's off, its tooltip also says why."""
    base = widget.property("tip")
    if base is None:                             # the first time: remember the real tooltip
        base = widget.toolTip()
        widget.setProperty("tip", base)
    widget.setEnabled(on)
    widget.setToolTip(base if on or not why else f"{base}\n({why})")


def pixels_text(n: int, total: int) -> str:
    """``93,412 pixels (8.91%)``"""
    return f"{n:,} pixel{'s' * (n != 1)} ({n / max(1, total):.2%})"


def alpha_text(average: int, low: int, high: int) -> str:
    """``Alpha 40% (12 to 100%)``, or "" for something solid."""
    if low == 255:
        return ""
    a, lo, hi = (f"{v / 255:.0%}" for v in (average, low, high))
    return f"Alpha {a}" if lo == hi else f"Alpha {a} ({lo[:-1]} to {hi})"


def paint_checks(p: QPainter, shape: QPainterPath, cell: float) -> None:
    """Fill ``shape`` with a light checkerboard, the sign for "see-through"."""
    p.fillPath(shape, QColor("#f2f2f2"))
    box, dark = shape.boundingRect(), QPainterPath()
    for row in range(int(box.height() / cell) + 1):
        for col in range(row % 2, int(box.width() / cell) + 1, 2):
            dark.addRect(QRectF(box.x() + col * cell, box.y() + row * cell, cell, cell))
    p.fillPath(shape.intersected(dark), QColor("#9a9a9a"))


def paint_swatch(p: QPainter, shape: QPainterPath, color: QColor, alpha: int = 255,
                 see_through: QRectF | None = None) -> None:
    """Fill ``shape`` with a color. If it isn't solid, one part (the right
    half, or the area ``see_through``) shows it over a checkerboard."""
    p.fillPath(shape, color)
    if alpha >= 255:
        return
    box = shape.boundingRect()
    part = QPainterPath()
    part.addRect(see_through or QRectF(box.center().x(), box.y(), box.width() / 2, box.height()))
    part = shape.intersected(part)
    paint_checks(p, part, max(3.0, min(box.width(), box.height()) / 8))
    faded = QColor(color)
    faded.setAlpha(alpha)
    p.fillPath(part, faded)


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
        self.line_gap: int | None = None         # between lines (None = like the spacing)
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
        """Everything on one line."""
        hints = [i.sizeHint() for i in self._items if not self._is_hidden(i)]
        return QSize(sum(h.width() for h in hints) + self.spacing() * max(0, len(hints) - 1),
                     max((h.height() for h in hints), default=0))

    @staticmethod
    def _is_hidden(item: QLayoutItem) -> bool:
        widget = item.widget()
        return widget is not None and widget.isHidden()

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        return size

    def _arrange(self, rect: QRect, move: bool) -> int:
        """Place the items (if ``move``); return the height they need."""
        x, y, line_h, gap = rect.x(), rect.y(), 0, self.spacing()
        line_gap = gap if self.line_gap is None else self.line_gap
        for item in self._items:
            if self._is_hidden(item):
                continue
            hint = item.sizeHint()
            if hint.width() > rect.width():      # too wide for any line: it must shrink or wrap
                hint.setWidth(rect.width())
                if item.hasHeightForWidth():
                    hint.setHeight(item.heightForWidth(rect.width()))
            if x + hint.width() > rect.right() + 1 and line_h > 0:
                x, y, line_h = rect.x(), y + line_h + line_gap, 0      # wrap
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


def add_shadow(widget: QWidget, metrics: Metrics, color: str = "#40000000",
               dx: float = 3, dy: float = 3) -> None:
    """The design's soft drop shadow: offset 5,5 blur 12 at design scale."""
    effect = QGraphicsDropShadowEffect(widget)
    effect.setBlurRadius(metrics.px(14))
    effect.setOffset(metrics.px(dx) if dx else 0, metrics.px(dy) if dy else 0)
    effect.setColor(QColor(color))
    widget.setGraphicsEffect(effect)


def card(kind: str = "dark") -> QFrame:
    """A frame styled by the stylesheet's ``card`` rules (see theme.py)."""
    f = QFrame()
    f.setProperty("card", kind)
    return f


LETTER_PULL = 0.5        # 0: center a letter by its outline box, 1: by its weight


def _letter_path(text: str, family: str, size: int) -> QPainterPath:
    f = QFont(family)
    f.setBold(True)
    f.setPixelSize(size)
    path = QPainterPath()
    path.setFillRule(Qt.FillRule.WindingFill)    # (the fonts' strokes overlap)
    path.addText(QPointF(0, 0), f, text)
    return path


@lru_cache(maxsize=64)                           # (remembers the answer for each letter)
def letter_lean(text: str, family: str) -> tuple[float, float]:
    """How far the "weight" of a letter (the average position of its ink) is
    from the middle of its outline box, as a fraction of the font size.

    The K has its thick stem on the left, so its weight is left of the middle.
    To measure that, the letter is drawn large and its pixels are averaged.
    """
    size = 200
    path = _letter_path(text, family, size)
    box = path.boundingRect()
    if box.isEmpty():
        return 0.0, 0.0
    img = QImage(int(box.width()) + 2, int(box.height()) + 2, QImage.Format.Format_Grayscale8)
    img.fill(0)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.fillPath(path.translated(-box.topLeft()), QColor("white"))
    p.end()
    ink = np.frombuffer(img.constBits(), np.uint8).reshape(img.height(), img.bytesPerLine())
    ink = ink[:, :img.width()].astype(np.float64)
    ys, xs = np.mgrid[:img.height(), :img.width()] + 0.5         # (the middle of each pixel)
    total = ink.sum()
    return (float((ink * xs).sum() / total - box.width() / 2) / size,
            float((ink * ys).sum() / total - box.height() / 2) / size)


def paint_letter(p: QPainter, box: QRectF, text: str, color: QColor, family: str,
                 edge: QColor | None = None) -> None:
    """Draw ``text`` so it looks centered in ``box``.

    ``drawText`` centers the *line*, which includes the room above and below
    letters and the gap beside them, and those differ per letter. So we take
    the letter's outline as a shape. Centering its outline box still looks
    off: a K seems too far left and a Y too high, because that's where most of
    their ink is. Centering the ink goes too far the other way. So the letter
    goes between the two (``LETTER_PULL``). ``edge`` draws an outline around it.
    """
    size = max(8, int(box.height() * 0.66))
    path = _letter_path(text, family, size)
    lean_x, lean_y = letter_lean(text, family)
    middle = path.boundingRect().center() + QPointF(lean_x, lean_y) * size * LETTER_PULL
    path.translate(box.center() - middle)
    if edge is not None:
        p.strokePath(path.simplified(), QPen(edge, size * 0.22, Qt.PenStyle.SolidLine,
                                             Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.fillPath(path, color)


def dot_icon(color: str | Sequence[str], text: str, text_color: str, family: str = FONT_UI) -> QIcon:
    """The round letter badge as an icon, e.g. for menu entries. Several
    colors are shown like the pieces of a pie."""
    d, ratio = theme.current()[1].px(22), 3      # drawn at 3x: sharp on every screen
    pix = QPixmap(d * ratio, d * ratio)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    box = QRectF(pix.rect()).adjusted(1, 1, -1, -1)
    p.setPen(Qt.PenStyle.NoPen)
    if isinstance(color, str):
        p.setBrush(QColor(color))
        p.drawEllipse(box)
        paint_letter(p, box, text, QColor(text_color), family)
    else:
        whole = 360 * 16                         # (Qt counts angles in 1/16 degree)
        for i, piece in enumerate(color):
            start = whole * i // len(color)
            p.setBrush(QColor(piece))
            p.drawPie(box, 90 * 16 - start, -(whole * (i + 1) // len(color) - start))
        # A thin ring, or a black piece on a dark menu would look like a gap.
        p.setPen(QPen(QColor("#a0a0a0"), ratio))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(box.adjusted(ratio / 2, ratio / 2, -ratio / 2, -ratio / 2))
        # A dark edge: the letter lies on light and dark pieces.
        paint_letter(p, box, text, QColor(text_color), family, edge=QColor("#141414"))
    p.end()
    pix.setDevicePixelRatio(ratio)
    return QIcon(pix)


class _HoverBar(QObject):
    """See :func:`show_bar_on_hover`."""

    def __init__(self, area: QAbstractScrollArea):
        super().__init__(area)
        self._area, self._bar = area, area.verticalScrollBar()
        self._bar.sliderReleased.connect(lambda: self._show(self._area.underMouse()))
        area.installEventFilter(self)
        self._show(False)

    def _show(self, on: bool) -> None:
        if self._bar.property("shown") != on:
            self._bar.setProperty("shown", on)
            restyle(self._bar)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Enter:
            self._show(True)
        elif event.type() == QEvent.Type.Leave and not self._bar.isSliderDown():
            self._show(False)                    # (while dragging it, the mouse may leave)
        return False


def show_bar_on_hover(area: QAbstractScrollArea) -> None:
    """Show the vertical scrollbar only while the mouse is over ``area``. It
    keeps its space, so nothing moves when it appears."""
    _HoverBar(area)


class RoundToolTips(QObject):
    """Gives every tooltip of the app really rounded corners.

    Qt shows all tooltips in one small window that it creates when needed
    (its class is called ``QTipLabel``, and it isn't part of the public API).
    For the corners to be round, that window has to be see-through, like
    :class:`RoundMenu`, and that must be set before it's first shown. So this
    object watches for new widgets: Qt sends every widget a ``Polish`` event
    once, before it appears. The look itself is in the stylesheet.

    Install it on the application with ``app.installEventFilter(...)``.
    """

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Polish and isinstance(obj, QWidget) and \
                obj.metaObject().className() == "QTipLabel":
            obj.setWindowFlags(obj.windowFlags() | Qt.WindowType.FramelessWindowHint |
                               Qt.WindowType.NoDropShadowWindowHint)
            obj.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        return False                             # not handled: Qt does the rest as always


class RoundMenu(QMenu):
    """A popup menu with really rounded corners.

    A menu is its own small window, and windows are rectangles: with only a
    ``border-radius`` in the stylesheet, the window's square corners would
    still show. So the window is made see-through and frameless, and the
    stylesheet paints the rounded shape onto it.
    """

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.FramelessWindowHint |
                            Qt.WindowType.NoDropShadowWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

    def show_below(self, anchor: QWidget) -> None:
        """Open under ``anchor`` and wait until something is picked."""
        self.exec(anchor.mapToGlobal(QPoint(0, anchor.height() + 4)))
        self.deleteLater()                       # made for this one use


class PillSelect(QPushButton):
    """A dropdown: a pill showing the current choice, opening a RoundMenu.

    Replaces ``QComboBox``, whose button and list can't both be fully
    rounded. It has the same basic methods, so it's used the same way.

    ``prefix`` is shown before the current choice ("Alpha: Data"). ``tips``
    are tooltips for single entries, ``icons`` their pictures.
    """

    currentTextChanged = Signal(str)

    def __init__(self, items: list[str], current: str = "", parent: QWidget | None = None,
                 tooltip: str = "", prefix: str = "", tips: dict[str, str] | None = None):
        super().__init__(parent)
        self.setToolTip(tooltip)
        self.setAutoDefault(False)               # Enter belongs to the window's OK button
        self._prefix, self._tips = prefix, tips or {}
        self._icons: dict[str, QIcon] = {}
        self.setProperty("pill", "dark")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)    # arrow after the text
        self._items = list(items)
        self._current = current if current in items else items[0]
        self.clicked.connect(self._open)
        self.refresh()

    def items(self) -> list[str]:
        return list(self._items)

    def set_items(self, items: list[str], current: str,
                  icons: dict[str, QIcon] | None = None) -> None:
        """Replace the choices, without a signal."""
        self._items, self._current, self._icons = list(items), current, icons or {}
        self.refresh()

    def show_text(self, text: str) -> None:
        """Like ``setCurrentText``, but without a signal."""
        self._current = text
        self.refresh()

    def currentText(self) -> str:
        return self._current

    def currentIndex(self) -> int:
        return self._items.index(self._current)

    def setCurrentText(self, text: str) -> None:
        if text in self._items and text != self._current:
            self._current = text
            self.refresh()
            self.currentTextChanged.emit(text)

    def refresh(self) -> None:
        """Show the current choice, in the current theme's colors."""
        pal, m = theme.current()
        self.setText(self._prefix + self._current)
        self.setIcon(chevron_icon(m.px(14), pal.button_text, pal.button, gap=m.px(7)))
        self.setIconSize(QSize(m.px(14) + m.px(7), m.px(14)))

    def _open(self) -> None:
        menu = RoundMenu(self)
        menu.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        menu.setMinimumWidth(self.width())
        menu.setToolTipsVisible(bool(self._tips))
        for text in self._items:
            if text in self._icons:              # (an icon takes the place of the check mark)
                act = menu.addAction(self._icons[text], text)
            else:
                act = menu.addAction(text)
                act.setCheckable(True)
                act.setChecked(text == self._current)
            act.setToolTip(self._tips.get(text, text))
            act.triggered.connect(lambda _c=False, t=text: self.setCurrentText(t))
        menu.show_below(self)


class Toggle(QCheckBox):
    """A check box drawn as a rounded on/off switch, with its text beside it."""

    def __init__(self, text: str = "", checked: bool = False, tooltip: str = "",
                 parent: QWidget | None = None):
        super().__init__(text, parent)
        self.setChecked(checked)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(tooltip)

    def _sizes(self) -> tuple[int, int, int]:
        m = theme.current()[1]
        return m.px(36), m.px(20), m.px(10)      # switch width, height, gap to the text

    def sizeHint(self) -> QSize:
        w, h, gap = self._sizes()
        fm = self.fontMetrics()
        return QSize(w + gap + fm.horizontalAdvance(self.text()) + 2, max(h, fm.height()) + 4)

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def hitButton(self, pos: QPoint) -> bool:
        return self.rect().contains(pos)         # the text toggles it too

    def paintEvent(self, event: QPaintEvent) -> None:
        pal, _m = theme.current()
        w, h, gap = self._sizes()
        on, enabled = self.isChecked(), self.isEnabled()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        top = (self.height() - h) / 2
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(pal.accent if on and enabled else pal.mid))
        p.drawRoundedRect(QRectF(0, top, w, h), h / 2, h / 2)
        d = h - 6
        p.setBrush(QColor("#ffffff") if enabled else QColor(pal.panel))
        p.drawEllipse(QRectF(w - d - 3 if on else 3, top + 3, d, d))
        p.setPen(QColor(pal.text if enabled else pal.muted))
        p.setFont(self.font())
        p.drawText(QRectF(w + gap, 0, self.width() - w - gap, self.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text())
        p.end()


class PillGroup(QFrame):
    """A pill holding a label and a control, e.g. ``Channels: - 8 +``.

    Like a button, it lights up while the mouse is over it. During a drag of
    its slider it stays lit, because Qt reports "left" only after the release.
    """

    def __init__(self, text: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self.setProperty("pill", "group")
        self.row = QHBoxLayout(self)
        self.row.setContentsMargins(14, 0, 14, 0)
        self.row.setSpacing(6)
        if text:
            self.row.addWidget(label(text))

    def set_hot(self, on: bool) -> None:
        if bool(self.property("hot")) == on:
            return
        self.setProperty("hot", on)
        for w in (self, *self.findChildren(QWidget)):
            restyle(w)

    def enterEvent(self, event: QEnterEvent) -> None:
        self.set_hot(self.isEnabled())
        super().enterEvent(event)

    def leaveEvent(self, event: QEvent) -> None:
        self.set_hot(False)
        super().leaveEvent(event)

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.EnabledChange:
            self.set_hot(self.isEnabled() and self.underMouse())

    def set_margins(self, metrics: Metrics) -> None:
        self.row.setContentsMargins(metrics.px(14), 0, metrics.px(14), 0)


class StatusBar(QFrame):
    """The bar along the window's bottom edge. It shows either a message, or
    one small pill per piece of information. Hovering a pill explains it.

    Pills that don't fit on one line wrap, and the bar grows.
    """

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setProperty("bar", "status")
        self.message = label("", "status")
        self.message.setWordWrap(True)
        self.pill_host = QWidget()
        self.flow = FlowLayout(self.pill_host)
        self.pills: list[QLabel] = []            # created once, then reused
        self.row = QVBoxLayout(self)
        self.row.addWidget(self.message)
        self.row.addWidget(self.pill_host)
        self.pill_host.hide()

    def apply_theme(self, m: Metrics) -> None:
        self.row.setContentsMargins(m.px(24), m.px(4), m.px(24), m.px(4))
        self.flow.setSpacing(m.px(6))
        space = (m.status_h - m.info_h) // 2 - m.px(4)       # one line of pills is centered
        self.pill_host.setContentsMargins(0, space, 0, space)
        self.setMinimumHeight(m.status_h)

    def show_message(self, text: str) -> None:
        self.message.setText(text)
        self.pill_host.hide()
        self.message.show()

    def show_pills(self, infos: list[tuple[str, str]]) -> None:
        """``infos``: the text and the tooltip ("" = none) of each pill."""
        while len(self.pills) < len(infos):
            pill_label = label()
            pill_label.setProperty("pill", "info")
            self.pills.append(pill_label)
            self.flow.addWidget(pill_label)
        for i, pill_label in enumerate(self.pills):
            pill_label.setVisible(i < len(infos))
            if i < len(infos):
                pill_label.setText(infos[i][0])
                pill_label.setToolTip(infos[i][1])
        self.message.hide()
        self.pill_host.show()

    def has_pills(self) -> bool:
        return not self.pill_host.isHidden()

    def text(self) -> str:
        """Everything the bar says right now."""
        if not self.has_pills():
            return self.message.text()
        return "   ".join(p.text() for p in self.pills if not p.isHidden())


class Stepper(PillGroup):
    """``Label: (-) value (+)`` inside a pill. Emits ``valueChanged``.

    ``step`` is how much one click changes; ``suffix`` is shown after the
    number (e.g. " %").
    """

    valueChanged = Signal(int)

    def __init__(self, text: str, minimum: int, maximum: int, value: int,
                 tooltip: str = "", parent: QWidget | None = None, step: int = 1,
                 suffix: str = ""):
        super().__init__(text, parent)
        self._min, self._max, self._value = minimum, maximum, value
        self._suffix = suffix
        self.minus = QToolButton()
        self.minus.setText("\u2212")          # a real minus sign, wider than "-"
        self.plus = QToolButton()
        self.plus.setText("+")
        self.value_label = label(str(value))
        self.value_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        for w in (self.minus, self.value_label, self.plus):
            self.row.addWidget(w)
        self.minus.clicked.connect(lambda: self.setValue(self._value - step, emit=True))
        self.plus.clicked.connect(lambda: self.setValue(self._value + step, emit=True))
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
        self.value_label.setText(f"{self._value}{self._suffix}")
        self.minus.setEnabled(self._value > self._min)
        self.plus.setEnabled(self._value < self._max)


class LabeledSlider(PillGroup):
    """``Label: ----o---- 1.0`` inside a pill.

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
                 tooltip: str = "", parent: QWidget | None = None, minimum: float = 0,
                 decimals: int = 1, suffix: str = ""):
        super().__init__(text, parent)
        self._steps_per_unit = round(1 / step)
        self._decimals, self._suffix = decimals, suffix
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(round(minimum * self._steps_per_unit),
                             round(maximum * self._steps_per_unit))
        self.slider.setPageStep(max(1, (self.slider.maximum() - self.slider.minimum()) // 10))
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
        self._show_value()

    def show_mixed(self) -> None:
        """The things this slider changes have different values. (Moving it
        shows the new value, which is then the same for all.)"""
        self.value_label.setText("mixed")

    def _show_value(self) -> None:
        self.value_label.setText(f"{self.value():.{self._decimals}f}{self._suffix}")

    def _on_change(self, _raw: int) -> None:
        self._show_value()
        self.moved.emit(self.value())
        if not self.slider.isSliderDown():   # click on the track / arrow keys
            self.committed.emit(self.value())


class ColorDot(QWidget):
    """A round color swatch (or the channel-letter badge, with ``text``).

    Emits ``clicked(modifiers)`` on a left click, so the receiver can tell a
    plain click from Shift+click, ``menuRequested`` on a right click, and
    ``hovered(bool)`` when the mouse enters or leaves (used for the enlarged
    swatch preview).
    """

    clicked = Signal(object)        # Qt.KeyboardModifier flags
    menuRequested = Signal()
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
        self._alpha = 255
        self.clip: Callable[[], QPainterPath] | None = None   # set by SwatchTray
        self.setFixedSize(size, size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_color(self, color: str | QColor) -> None:
        self._color = QColor(color)
        self.update()

    def color(self) -> QColor:
        return QColor(self._color)

    def set_alpha(self, alpha: int) -> None:
        """How solid the color is; below 255 half of the dot shows checks."""
        if alpha != self._alpha:
            self._alpha = alpha
            self.update()

    def alpha(self) -> int:
        return self._alpha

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
            r.adjust(0.5, 0.5, -0.5, -0.5)
        circle = QPainterPath()
        circle.addEllipse(r)
        if self.clip is not None:
            # Draw only the part inside the tray's rounded shape. Intersecting
            # the two shapes keeps smooth edges; QPainter's own clipping doesn't.
            circle = circle.intersected(self.clip())
        paint_swatch(p, circle, self._color, self._alpha)
        if self._outline is not None:
            p.setPen(QPen(self._outline, 3))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(circle)
        if self._text:
            paint_letter(p, QRectF(self.rect()).adjusted(1, 1, -1, -1), self._text,
                         self._text_color, self._font_family)
        p.end()

    # A widget that doesn't *accept* a mouse event passes it on to the widget
    # behind it. A dot keeps its clicks to itself; otherwise the channel card
    # behind it would be selected as well.
    def mousePressEvent(self, event: QMouseEvent) -> None:
        event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        event.accept()
        if not self.rect().contains(event.position().toPoint()):
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(event.modifiers())
        elif event.button() == Qt.MouseButton.RightButton:
            self.menuRequested.emit()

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
        self._color, self._alpha = QColor("#000000"), 255
        self._lines: list[str] = []
        self.apply_theme(metrics, card_color, text_color)

    def apply_theme(self, metrics: Metrics, card_color: str, text_color: str) -> None:
        self._m = metrics
        self._card = QColor(card_color)
        self._text = QColor(text_color)
        self.setFixedSize(metrics.px(120), metrics.px(150))

    def _font(self) -> QFont:
        f = QFont(FONT_UI)
        f.setBold(True)
        f.setPixelSize(self._m.pt(12))
        return f

    def show_for(self, anchor: QWidget, color: QColor, lines: list[str], alpha: int = 255) -> None:
        """Show above (or below, near the screen top) the ``anchor`` widget."""
        self._color, self._alpha = QColor(color), alpha
        self._lines = lines
        m, fm = self._m, QFontMetrics(self._font())
        self.setFixedSize(max([m.px(120)] + [fm.horizontalAdvance(t) + m.px(24) for t in lines]),
                          m.px(116) + max(m.px(17), fm.height()) * len(lines))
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
        circle = QPainterPath()
        circle.addEllipse(QRectF((self.width() - d) / 2, m.px(10), d, d))
        paint_swatch(p, circle, self._color, self._alpha)
        p.setFont(self._font())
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
    the bottom of the swatches, and shows only while the mouse is over the
    channel card and there is something to scroll.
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
        """The card tells us when it's hovered."""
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


def paint_inner_shadow(p: QPainter, shape: QPainterPath, offset: float, blur: float,
                       strength: int = 64) -> None:
    """A soft shadow along the inside of ``shape``'s top and left edges, as if
    the shape were cut into the surface.

    ``offset`` is how far the shadow reaches, ``blur`` how wide its soft end
    is, ``strength`` its darkness (64 of 255 = the design's 25% black). Many
    faint layers, each reaching a little further, add up to the blur.
    """
    layers = max(1, round(blur * 1.5))
    faint = QColor(0, 0, 0, max(1, round(strength / layers)))
    for i in range(layers):
        reach = offset - blur / 2 + (i + 0.5) * blur / layers
        if reach > 0:
            p.fillPath(shape.subtracted(shape.translated(reach, reach)), faint)


class InsetPanel(QFrame):
    """A rounded container that looks sunk into the window (inner shadow).

    The shadow is part of the background, so it's *behind* whatever the
    panel holds and never darkens it.
    """

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._cache: QPixmap | None = None

    def apply_theme(self) -> None:
        self._cache = None
        self.update()

    def resizeEvent(self, event: QResizeEvent) -> None:
        self._cache = None
        super().resizeEvent(event)

    def paintEvent(self, event: QPaintEvent) -> None:
        ratio = self.devicePixelRatioF()
        if self._cache is None or self._cache.devicePixelRatio() != ratio:
            pal, m = theme.current()
            pix = QPixmap(self.size() * ratio)
            pix.setDevicePixelRatio(ratio)
            pix.fill(Qt.GlobalColor.transparent)
            q = QPainter(pix)
            q.setRenderHint(QPainter.RenderHint.Antialiasing)
            shape = QPainterPath()
            shape.addRoundedRect(QRectF(self.rect()), m.card_radius, m.card_radius)
            q.fillPath(shape, QColor(pal.panel))
            paint_inner_shadow(q, shape, m.px(3), m.px(7))
            q.end()
            self._cache = pix
        p = QPainter(self)
        p.drawPixmap(0, 0, self._cache)
        p.end()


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
        self._color, self._radius = QColor("#000000"), 20
        self._offset, self._blur = 9, 7
        self._cache: QPixmap | None = None     # redrawn only when the size or look changes
        parent.installEventFilter(self)

    def set_look(self, color: str, metrics: Metrics) -> None:
        self._color = QColor(color)
        self._radius = metrics.card_radius
        self._offset, self._blur = metrics.px(9), metrics.px(7)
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
            paint_inner_shadow(p, shape, self._offset, self._blur)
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
