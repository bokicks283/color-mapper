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

from PySide6.QtCore import QPoint, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QEnterEvent, QFont, QMouseEvent, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import (QFrame, QGraphicsDropShadowEffect, QHBoxLayout, QLabel,
                               QPushButton, QScrollArea, QSizePolicy, QSlider, QToolButton,
                               QWidget)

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
    """A rounded frame: "dark" card, "inset" area, "selected" card, "viewport"."""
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
        p.drawEllipse(r)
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


class SwatchTray(QScrollArea):
    """A horizontal, scrollable row of :class:`ColorDot` swatches."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        inner = QWidget()
        self.row = QHBoxLayout(inner)
        self.row.setContentsMargins(6, 4, 6, 4)
        self.row.setSpacing(6)
        self.row.addStretch(1)
        self.setWidget(inner)

    def clear(self) -> None:
        while self.row.count() > 1:          # keep the final stretch
            item = self.row.takeAt(0)
            w = item.widget() if item else None
            if w is not None:
                w.deleteLater()

    def add(self, dot: ColorDot) -> None:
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
