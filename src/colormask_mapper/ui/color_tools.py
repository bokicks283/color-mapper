"""color_tools.py - the windows that change colors and alpha.

- :class:`ColorPicker`: pick one color (a channel's output color, or the
  tint of Color Shift).
- :class:`ColorShiftDialog`: tint, hue, saturation and brightness for one,
  several or all channels at once. It stays open next to the main window.
- :class:`AlphaPanel`: the small panel under the "Alpha edits" pill.

None of them touches the project. They report what the user is trying out
(``changed``), the main window shows it as a preview, and only Apply / OK
makes it an edit, so Cancel simply drops the preview.
"""

from __future__ import annotations

import colorsys

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (QColor, QLinearGradient, QMouseEvent, QPainter, QPainterPath,
                           QPaintEvent, QPen)
from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QVBoxLayout, QWidget

from .. import palette
from ..core import ColorMaskProject, Settings
from ..palette import ColorShift
from . import theme
from . import widgets as W
from .channel_panel import BADGE, letter_color, slot_title
from .dialogs import AppDialog
from .theme import FONT_LETTER


def line_up(sliders: list[W.LabeledSlider]) -> None:
    """Make stacked sliders start and end at the same x."""
    for i in (0, 2):                             # the name, and the value
        items = [s.row.itemAt(i) for s in sliders]
        parts = [w for item in items if item and (w := item.widget())]
        width = max(w.sizeHint().width() for w in parts)
        for w in parts:
            w.setMinimumWidth(width + (10 if i else 0))     # ("-100" is wider than "0")


# ---------------------------------------------------------------------------
# Color picker
# ---------------------------------------------------------------------------

class _DragArea(QWidget):
    """Something to click and drag in. Reports the position as fractions 0..1."""

    dragged = Signal(float, float)

    def __init__(self, width: int, height: int):
        super().__init__()
        m = theme.current()[1]
        self.setMinimumWidth(m.px(width))
        self.setFixedHeight(m.px(height))
        self.setCursor(Qt.CursorShape.CrossCursor)

    def _report(self, event: QMouseEvent) -> None:
        pos = event.position()
        self.dragged.emit(max(0.0, min(1.0, pos.x() / self.width())),
                          max(0.0, min(1.0, pos.y() / self.height())))

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._report(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if event.buttons() & Qt.MouseButton.LeftButton:
            self._report(event)

    def _rounded(self, radius: float) -> QPainterPath:
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()), radius, radius)
        return path

    def _handle(self, p: QPainter, center: QPointF, color: QColor) -> None:
        """The ring that marks the current spot, visible on any color."""
        p.setBrush(color)
        p.setPen(QPen(QColor(0, 0, 0, 120), 4))
        p.drawEllipse(center, 8, 8)
        p.setPen(QPen(QColor("#ffffff"), 2))
        p.drawEllipse(center, 8, 8)


class ColorSquare(_DragArea):
    """Saturation from left to right, brightness from bottom to top."""

    def __init__(self):
        super().__init__(300, 200)
        self.hue, self.sat, self.val = 0.0, 0.0, 0.0

    def show_color(self, hue: float, sat: float, val: float) -> None:
        self.hue, self.sat, self.val = hue, sat, val
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        shape = self._rounded(theme.current()[1].px(14))
        # The pure hue, whitened towards the left, then darkened downwards.
        p.fillPath(shape, QColor.fromHsvF(self.hue, 1.0, 1.0))
        white = QLinearGradient(0, 0, self.width(), 0)
        white.setColorAt(0, QColor(255, 255, 255, 255))
        white.setColorAt(1, QColor(255, 255, 255, 0))
        p.fillPath(shape, white)
        black = QLinearGradient(0, 0, 0, self.height())
        black.setColorAt(0, QColor(0, 0, 0, 0))
        black.setColorAt(1, QColor(0, 0, 0, 255))
        p.fillPath(shape, black)
        self._handle(p, QPointF(self.sat * self.width(), (1 - self.val) * self.height()),
                     QColor.fromHsvF(self.hue, self.sat, self.val))
        p.end()


class HueBar(_DragArea):
    def __init__(self):
        super().__init__(300, 18)
        self.hue = 0.0

    def show_hue(self, hue: float) -> None:
        self.hue = hue
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rainbow = QLinearGradient(0, 0, self.width(), 0)
        for i in range(7):
            rainbow.setColorAt(i / 6, QColor.fromHsvF((i % 6) / 6, 1.0, 1.0))
        p.fillPath(self._rounded(self.height() / 2), rainbow)
        x = max(9.0, min(self.width() - 9.0, self.hue * self.width()))
        self._handle(p, QPointF(x, self.height() / 2), QColor.fromHsvF(self.hue, 1.0, 1.0))
        p.end()


class ColorPicker(AppDialog):
    """Pick a color. ``changed((r, g, b, alpha))`` fires while trying colors out.

    ``alpha`` (0-255) is how solid the color starts; None leaves out the
    opacity slider.
    """

    changed = Signal(object)

    def __init__(self, title: str, color: palette.RGB, original: palette.RGB | None = None,
                 parent: QWidget | None = None, alpha: int | None = None):
        super().__init__(title, parent)
        self.original = original
        self._rgb = color
        self._alpha = 255 if alpha is None else alpha
        self._hsv = colorsys.rgb_to_hsv(*(c / 255 for c in color))
        m = theme.current()[1]

        self.square, self.hue_bar = ColorSquare(), HueBar()
        self.square.dragged.connect(lambda x, y: self._set_hsv(self._hsv[0], x, 1 - y))
        self.hue_bar.dragged.connect(lambda x, _y: self._set_hsv(min(x, 0.9999), *self._hsv[1:]))
        self.hex_box = QLineEdit()
        self.hex_box.setMaxLength(9 if alpha is not None else 7)
        self.hex_box.setToolTip("Type or paste a color code, with or without #" + (
            ".\nTwo extra digits set the opacity, as in Unreal (FF = solid)" if alpha is not None else ""))
        self.square.setToolTip("Drag: saturation from left to right, brightness from bottom to top")
        self.hue_bar.setToolTip("Drag: the hue")
        self.opacity = W.LabeledSlider(
            "Opacity", 100, 1, 100, decimals=0, suffix="%",
            tooltip="How solid the channel's color is. It's the A of its color in Unreal, and the\n"
                    "last two digits of the color code. The mask stays as it is, unless you turn\n"
                    "on \"Write channel opacity into the mask\" when you export.")
        self.opacity.setVisible(alpha is not None)
        self.opacity.moved.connect(self._on_opacity)
        self.hex_box.textEdited.connect(self._on_hex)
        row = QHBoxLayout()
        row.setSpacing(m.px(8))
        size = m.px(34)
        if original is not None:
            self.original_dot = W.ColorDot(QColor(*original), size)
            self.original_dot.setToolTip("The original color. Click to go back to it")
            self.original_dot.clicked.connect(lambda _mods: self._use_original())
            row.addWidget(W.label("Original"))
            row.addWidget(self.original_dot)
            row.addSpacing(m.px(8))
        self.new_dot = W.ColorDot(QColor(*color), size)
        self.new_dot.setCursor(Qt.CursorShape.ArrowCursor)
        row.addWidget(W.label("New"))
        row.addWidget(self.new_dot)
        row.addSpacing(m.px(8))
        row.addWidget(self.hex_box, 1)
        self.body.addWidget(self.square)
        self.body.addWidget(self.hue_bar)
        self.body.addWidget(self.opacity)
        self.body.addLayout(row)
        self.add_buttons()
        self._show(update_hex=True)

    def color(self) -> palette.RGB:
        return self._rgb

    def alpha(self) -> int:
        return self._alpha

    def _report(self) -> None:
        self.changed.emit((*self._rgb, self._alpha))

    def _on_opacity(self, percent: float) -> None:
        self._alpha = round(percent * 2.55)
        self._show(update_hex=True)
        self._report()

    def _use_original(self) -> None:
        if self.original is not None:
            self._alpha = 255
            self.set_color(self.original)

    def set_color(self, rgb: palette.RGB) -> None:
        self._rgb = rgb
        h, s, v = colorsys.rgb_to_hsv(*(c / 255 for c in rgb))
        # Grey has no hue: keep the old one, so the square doesn't jump to red.
        self._hsv = (h if s > 0 else self._hsv[0], s, v)
        self._show(update_hex=True)
        self._report()

    def _set_hsv(self, h: float, s: float, v: float) -> None:
        self._hsv = (h, s, v)
        r, g, b = (round(c * 255) for c in colorsys.hsv_to_rgb(h, s, v))
        self._rgb = (r, g, b)
        self._show(update_hex=True)
        self._report()

    def _on_hex(self, text: str) -> None:
        try:
            r, g, b, alpha = palette.hex_to_rgba(text)
        except ValueError:
            return                               # still typing
        if len(text.strip().lstrip("#")) == 8 and not self.opacity.isHidden():
            self._alpha = alpha                  # (6 digits say nothing about the opacity)
        rgb = self._rgb = (r, g, b)
        h, s, v = colorsys.rgb_to_hsv(*(c / 255 for c in rgb))
        self._hsv = (h if s > 0 else self._hsv[0], s, v)
        self._show(update_hex=False)             # don't move the cursor while typing
        self._report()

    def _show(self, update_hex: bool) -> None:
        self.square.show_color(*self._hsv)
        self.hue_bar.show_hue(self._hsv[0])
        self.new_dot.set_color(QColor(*self._rgb))
        self.new_dot.set_alpha(self._alpha)
        if not self.opacity.slider.isSliderDown():
            self.opacity.setValue(self._alpha / 2.55)
        if update_hex:
            self.hex_box.setText(theme.code(self._rgb, self._alpha) if not self.opacity.isHidden()
                                 else palette.rgb_to_hex(self._rgb))


# ---------------------------------------------------------------------------
# Color Shift
# ---------------------------------------------------------------------------

class ColorShiftDialog(AppDialog):
    """Adjust several channels' colors together.

    The row of badges shows which channels are affected. It's the main
    window's own channel selection, so selecting cards or pixels there does
    the same as clicking here. Nothing selected means "all channels".
    """

    changed = Signal()                   # a slider or the tint moved
    channelToggled = Signal(int)
    allClicked = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__("Color Shift", parent)
        m = theme.current()[1]
        self.tint: palette.RGB = (255, 120, 40)

        self.badges = QHBoxLayout()
        self.badges.setSpacing(m.px(6))
        self.all_button = W.pill("All", checkable=True, tooltip="Shift every channel")
        self.all_button.setAutoDefault(False)
        self.all_button.clicked.connect(lambda: self.allClicked.emit())
        self._dots: list[W.ColorDot] = []

        tint_row = QHBoxLayout()
        tint_row.setSpacing(m.px(10))
        self.tint_dot = W.ColorDot(QColor(*self.tint), m.px(30))
        self.tint_dot.setToolTip("The color to mix in. Click to pick another")
        self.tint_dot.clicked.connect(lambda _mods: self._pick_tint())

        def slider(text: str, low: int, high: int, suffix: str, tip: str) -> W.LabeledSlider:
            s = W.LabeledSlider(text, high, 1, 0, tooltip=tip, minimum=low, decimals=0, suffix=suffix)
            s.moved.connect(lambda _v: self.changed.emit())
            return s
        self.strength = slider("Tint", 0, 100, "%", "How much of the tint color is mixed in")
        self.hue = slider("Hue", -180, 180, "\u00b0", "Turns every color around the color wheel")
        self.saturation = slider("Saturation", -100, 100, "", "-100 is grey")
        self.brightness = slider("Brightness", -100, 100, "", "-100 is black")
        self.sliders = [self.strength, self.hue, self.saturation, self.brightness]
        line_up(self.sliders)
        tint_row.addWidget(self.strength, 1)
        tint_row.addWidget(self.tint_dot)

        self.body.addWidget(W.label("Channels to shift"))
        self.body.addLayout(self.badges)
        self.body.addLayout(tint_row)
        for s in self.sliders[1:]:
            self.body.addWidget(s)
        zero = W.pill("Reset sliders", tooltip="All sliders back to 0")
        zero.setAutoDefault(False)
        zero.clicked.connect(self.reset)
        self.footer.addWidget(zero)
        self.add_buttons("Apply")
        self.setMinimumWidth(m.px(470))

    def shift(self) -> ColorShift:
        return ColorShift(self.tint, *(round(s.value()) for s in self.sliders))

    def reset(self) -> None:
        for s in self.sliders:
            s.setValue(0)
        self.changed.emit()

    def show_channels(self, project: ColorMaskProject, on: list[int]) -> None:
        """Show the badges, with the channels ``on`` lit. (Rebuilt each time:
        the channels can change while this window is open.)"""
        pal, m = theme.current()
        while self.badges.count():
            item = self.badges.takeAt(0)
            w = item.widget() if item else None
            if w is not None and w is not self.all_button:
                w.hide()
                w.deleteLater()
        self._dots = []
        for g in project.order:
            slot = project.group_slot[g]
            lit = g in on
            dot = W.ColorDot(BADGE[slot] if lit else pal.button_hi, m.px(34), slot,
                             letter_color(slot) if lit else pal.muted,
                             font_family=FONT_LETTER)
            dot.set_outline(pal.accent if lit else None)
            dot.setToolTip(f"{slot_title(slot)}: click to turn on or off")
            dot.clicked.connect(lambda _mods, g=g: self.channelToggled.emit(g))
            self._dots.append(dot)
            self.badges.addWidget(dot)
        self.badges.addStretch(1)
        self.badges.addWidget(self.all_button)
        self.all_button.setChecked(len(on) == project.num_groups)

    def _pick_tint(self) -> None:
        before = self.tint
        picker = ColorPicker("Tint color", before, parent=self)

        def use(color: tuple[int, ...]) -> None:
            rgb = self.tint = (color[0], color[1], color[2])
            self.tint_dot.set_color(QColor(*rgb))
            if round(self.strength.value()) == 0:    # else the new tint would show nothing
                self.strength.setValue(25)
            self.changed.emit()
        picker.changed.connect(use)
        if picker.exec() != ColorPicker.DialogCode.Accepted:
            use(before)
        picker.deleteLater()


# ---------------------------------------------------------------------------
# Alpha
# ---------------------------------------------------------------------------

class AlphaPanel(QWidget):
    """A small rounded panel that closes when you click elsewhere."""

    moved = Signal()             # a control moved: preview it
    committed = Signal()         # let go: make it an edit

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint |
                         Qt.WindowType.NoDropShadowWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.column = QVBoxLayout(self)
        self.strength = W.LabeledSlider("Strength", 200, 1, 100, decimals=0, suffix="%",
                                        tooltip="Multiplies the alpha: 0% is fully transparent")
        self.contrast = W.LabeledSlider("Contrast", 100, 1, 0, decimals=0, minimum=-100,
                                        tooltip="Pushes alpha towards fully solid and fully "
                                                "transparent, or (below 0) towards the middle")
        self.sliders = [self.strength, self.contrast]
        self.invert = W.Toggle("Invert", tooltip="Swap transparent and solid")
        self.reset_button = W.pill("Reset", tooltip="Back to the image's own transparency")
        self.reset_button.clicked.connect(self._reset)
        for s in self.sliders:
            self.column.addWidget(s)
            s.moved.connect(lambda _v: self.moved.emit())
            s.committed.connect(lambda _v: self.committed.emit())
        bottom = QHBoxLayout()
        bottom.addWidget(self.invert, 1)
        bottom.addWidget(self.reset_button)
        self.column.addLayout(bottom)
        self.invert.toggled.connect(lambda _on: self.committed.emit())
        self.apply_theme()

    def apply_theme(self) -> None:
        m = theme.current()[1]
        pad = m.px(16)
        self.column.setContentsMargins(pad, pad, pad, pad)
        self.column.setSpacing(m.px(10))
        for s in self.sliders:
            s.set_margins(m)
        line_up(self.sliders)
        self.setMinimumWidth(m.px(330))

    def values(self) -> dict:
        """As keyword arguments of ``ColorMaskProject.set_alpha_options``."""
        return {"strength": round(self.strength.value()), "contrast": round(self.contrast.value()),
                "invert": self.invert.isChecked()}

    def show_settings(self, s: Settings) -> None:
        self.strength.setValue(s.alpha_strength)
        self.contrast.setValue(s.alpha_contrast)
        self.invert.blockSignals(True)
        self.invert.setChecked(s.alpha_invert)
        self.invert.blockSignals(False)

    def _reset(self) -> None:
        self.show_settings(Settings())
        self.committed.emit()

    def paintEvent(self, event: QPaintEvent) -> None:
        pal, m = theme.current()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(pal.mid), 1))
        p.setBrush(QColor(pal.window))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), m.px(22), m.px(22))
        p.end()
