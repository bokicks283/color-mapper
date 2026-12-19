"""channel_panel.py - the scrolling list of channel cards on the left.

One row per channel (what the code calls a "group"), as in the Figma design::

    +-------------------------------------------+  +----------+
    | (R) Red              [Merge Channel v]    |  |          |
    | Coverage: 20.25%     [ Split Channel ]    |  |  B27F4D  |
    | ( o o o o o o o o o ... scrolls -> )      |  |          |
    +-------------------------------------------+  +----------+
           channel card                              hex card

- Click a card to select its channel (the viewport dims the others).
- Click the letter badge to change which mask color (slot) it uses.
- Merge Channel opens a menu of the other channels; Split Channel halves it.
- The round swatches are the *original* colors in the channel, most-used
  first. Hover one for an enlarged preview; click it to move that color to
  another channel.
- The hex card shows the color the channel will have in Unreal. Shift+click
  copies the hex; click opens a color picker; right-click resets it.

The panel never changes the project itself. It emits *request* signals
(``mergeRequested(src, dst)``...) and the main window performs them, so all
edits go through one place that also handles undo and refreshing.
"""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor, QEnterEvent, QMouseEvent
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QScrollArea, QSizePolicy, QVBoxLayout,
                               QWidget)

from .. import palette
from ..core import MAX_GROUPS, ColorMaskProject
from . import theme
from . import widgets as W
from .theme import FONT_LETTER, Metrics, Palette

MAX_SWATCHES = 150     # per tray; noisy images can have thousands of colors per channel

# Badge colors: a softened version of each mask corner color (as in the design).
BADGE = {"R": "#b24d4d", "G": "#5a9848", "B": "#486898", "C": "#4aa3ad",
         "M": "#a04c9a", "Y": "#c2ab3e", "W": "#d9d9d9", "K": "#0d0d0d"}


def slot_title(slot: str) -> str:
    return palette.SLOT_NAMES[slot]


def readable_text(color: QColor) -> str:
    """Dark or light text, whichever reads better on ``color``."""
    lum = 0.299 * color.red() + 0.587 * color.green() + 0.114 * color.blue()
    return "#202020" if lum > 150 else "#ececec"


class HexCard(QFrame):
    """The output color of a channel, big, with its hex code on it."""

    clicked = Signal(object)          # keyboard modifiers
    resetRequested = Signal()

    def __init__(self, metrics: Metrics, parent: QWidget | None = None):
        super().__init__(parent)
        self.setProperty("card", "dark")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.swatch = QFrame()
        self.swatch.setObjectName("HexSwatch")
        self.text = W.label("", "hex")
        self.text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        inner = QVBoxLayout(self.swatch)
        inner.addWidget(self.text)
        lay = QVBoxLayout(self)
        m = metrics.px(10)
        lay.setContentsMargins(m, m, m, m)
        lay.addWidget(self.swatch)
        self.setFixedSize(metrics.hex_w, metrics.card_h)
        self._radius = metrics.px(20)
        self.setToolTip("Click: pick a new color  ·  Shift+click: copy hex  ·  Right-click: reset")

    def set_color(self, hex_code: str, edited: bool = False) -> None:
        color = QColor("#" + hex_code)
        self.text.setText(hex_code + ("*" if edited else ""))
        self.swatch.setStyleSheet(
            f"#HexSwatch {{ background: #{hex_code}; border-radius: {self._radius}px; }}"
            f"#HexSwatch QLabel {{ color: {readable_text(color)}; }}")

    def set_selected(self, on: bool) -> None:
        self.setProperty("card", "selected" if on else "dark")
        W.restyle(self)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(event.modifiers())
        elif event.button() == Qt.MouseButton.RightButton:
            self.resetRequested.emit()
        super().mouseReleaseEvent(event)


class ChannelCard(QFrame):
    """Name badge, coverage, Merge/Split buttons and the swatch tray."""

    selected = Signal()

    def __init__(self, metrics: Metrics, parent: QWidget | None = None):
        super().__init__(parent)
        self.setProperty("card", "dark")
        # The width may grow with the sidebar (more swatches fit); the height
        # is exactly what the parts need.
        self.setMinimumWidth(metrics.card_w)
        self.setFixedHeight(metrics.card_h)
        m = metrics
        # Two independent columns above the tray, as in the design:
        #   name pill       Merge Channel
        #   coverage pill   Split Channel
        # (In a grid the rows would have to line up, which wastes height.)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(m.card_pad, m.card_pad, m.card_pad, m.card_pad)
        outer.setSpacing(m.card_gap)
        columns = QHBoxLayout()
        columns.setSpacing(m.px(8))
        left, right = QVBoxLayout(), QVBoxLayout()
        for col in (left, right):
            col.setSpacing(m.card_gap)
            col.setContentsMargins(0, 0, 0, 0)

        # Name pill: round letter badge + channel name.
        self.name_box = W.card("name")
        self.name_box.setFixedHeight(m.name_h)
        name_row = QHBoxLayout(self.name_box)
        name_row.setContentsMargins(m.px(5), 0, m.px(10), 0)
        name_row.setSpacing(m.px(8))
        self.badge = W.ColorDot("#888888", m.badge, "R", font_family=FONT_LETTER)
        self.badge.setToolTip("Change which mask color this channel uses")
        self.name = W.label("", "title")
        name_row.addWidget(self.badge)
        name_row.addWidget(self.name, 1)

        self.coverage = W.label("", "small")
        self.coverage_box = W.card("coverage")
        self.coverage_box.setFixedHeight(m.coverage_h)
        cov_row = QHBoxLayout(self.coverage_box)
        cov_row.setContentsMargins(m.px(10), 0, m.px(10), 0)
        cov_row.addWidget(self.coverage)

        self.merge = W.pill("Merge Channel", kind="small")
        self.merge.setLayoutDirection(Qt.LayoutDirection.RightToLeft)   # icon after the text
        self.merge.setIconSize(QSize(m.px(13) + m.px(5), m.px(13)))
        self.split = W.pill("Split Channel", kind="small")
        self.merge.setToolTip("Combine this channel with another one")
        self.split.setToolTip("Break this channel into two")

        self.tray_box = W.card("tray")
        self.tray_box.setFixedHeight(m.tray_h)
        tray_row = QHBoxLayout(self.tray_box)
        tray_row.setContentsMargins(0, 0, 0, 0)
        self.tray = W.SwatchTray(m)
        tray_row.addWidget(self.tray)

        left.addWidget(self.name_box)
        left.addWidget(self.coverage_box)
        left.addStretch(1)
        right.addWidget(self.merge)
        right.addWidget(self.split)
        right.addStretch(1)
        columns.addLayout(left, 1)
        columns.addLayout(right)
        outer.addLayout(columns)
        outer.addWidget(self.tray_box)
        self._hovered = False
        self._color_chevron()
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def _update_tray_bar(self) -> None:
        self.tray.set_bar_wanted(self._hovered or self.property("card") == "selected")

    def enterEvent(self, event: QEnterEvent) -> None:
        self._hovered = True
        self._update_tray_bar()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self._update_tray_bar()
        super().leaveEvent(event)

    def set_selected(self, on: bool) -> None:
        kind = "selected" if on else "dark"
        if self.property("card") != kind:
            self.setProperty("card", kind)
            W.restyle(self)
            for child in self.findChildren(QWidget):
                W.restyle(child)
            self._color_chevron()
        self._update_tray_bar()

    def _color_chevron(self) -> None:
        """The round arrow on Merge Channel, in the card's current colors."""
        pal, m = theme.current()
        on = self.property("card") == "selected"
        circle, arrow = (pal.sel_text, pal.sel_pill) if on else (pal.card_text, pal.inset)
        self.merge.setIcon(W.chevron_icon(m.px(13), circle, arrow, gap=m.px(5)))

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.selected.emit()
        super().mouseReleaseEvent(event)


class ChannelPanel(QScrollArea):
    """The vertical list of channel rows. Rebuilt by :meth:`show_project`."""

    selectRequested = Signal(int)            # channel
    slotRequested = Signal(int, str)         # channel, slot key
    mergeRequested = Signal(int, int)        # source channel, destination channel
    splitRequested = Signal(int)
    moveColorRequested = Signal(int, int)    # color index, destination channel (-1 = new)
    hexClicked = Signal(int, object)         # channel, keyboard modifiers
    resetColorRequested = Signal(int)

    def __init__(self, metrics: Metrics, pal: Palette, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.m, self.pal = metrics, pal
        self.inner = QWidget()
        self.column = QVBoxLayout(self.inner)
        self.column.addStretch(1)
        self.setWidget(self.inner)
        self.rows: list[tuple[ChannelCard, HexCard]] = []
        self.preview = W.SwatchPreview(metrics, pal.button, pal.button_text)
        self._project: ColorMaskProject | None = None
        self._selected: int | None = None

    def needed_width(self) -> int:
        """The narrowest sidebar that fits a row, its margins and the scrollbar."""
        m = self.m
        return m.card_w + m.gap + m.hex_w + m.px(14) + m.px(6) + m.px(8) + m.px(8) + m.px(5)

    def apply_theme(self, metrics: Metrics, pal: Palette) -> None:
        self.m, self.pal = metrics, pal
        self.preview.apply_theme(metrics, pal.button, pal.button_text)
        if self._project is not None:
            self.show_project(self._project, self._selected, force=True)

    # -- building -----------------------------------------------------------

    def show_project(self, project: ColorMaskProject | None, selected: int | None,
                     force: bool = False) -> None:
        """Rebuild the rows from the project (cheap: a few dozen widgets)."""
        self._project, self._selected = project, selected
        self.preview.hide()
        while self.column.count() > 1:          # keep the final stretch
            item = self.column.takeAt(0)
            w = item.widget() if item else None
            if w is not None:
                w.deleteLater()
        self.rows = []
        if project is None:
            return
        m = self.m
        self.column.setContentsMargins(m.px(14), m.px(14), m.px(8), m.px(14))
        self.column.setSpacing(m.px(4))
        for info in project.groups():
            self.column.insertWidget(self.column.count() - 1, self._make_row(project, info))
        self.set_selected(selected)

    def _make_row(self, project: ColorMaskProject, info) -> QWidget:
        m, g = self.m, info.index
        row = QWidget()
        lay = QHBoxLayout(row)
        # Cards cast a shadow to the right and below. A widget can't draw
        # outside its parent, so the row keeps a little room there.
        lay.setContentsMargins(0, 0, m.px(6), m.px(6))
        lay.setSpacing(m.gap)
        card, hexcard = ChannelCard(m), HexCard(m)
        W.add_shadow(card, m, self.pal.shadow)
        W.add_shadow(hexcard, m, self.pal.shadow)

        slot = info.slot
        letter_color = "#8a8a8a" if slot == "W" else "#ececec"
        card.badge.set_color(BADGE[slot])
        card.badge.set_text(slot, letter_color)
        card.name.setText(slot_title(slot))
        n = len(info.member_idx)
        card.coverage.setText(f"Coverage: {info.coverage * 100:.2f}%")
        card.coverage_box.setToolTip(f"{info.pixel_count:,} pixels, {n} original color"
                                     f"{'s' * (n != 1)}")
        card.split.setEnabled(project.num_groups < MAX_GROUPS and n > 1)
        if project.num_groups >= MAX_GROUPS:
            card.split.setToolTip("All 8 channels are in use: merge two first")
        elif n < 2:
            card.split.setToolTip("This channel has only one color")
        card.merge.setEnabled(project.num_groups > 1)

        card.selected.connect(lambda g=g: self.selectRequested.emit(g))
        card.badge.clicked.connect(lambda _mods, g=g, b=card.badge: self._slot_menu(g, b))
        card.merge.clicked.connect(lambda _c=False, g=g, b=card.merge: self._merge_menu(g, b))
        card.split.clicked.connect(lambda _c=False, g=g: self.splitRequested.emit(g))

        total = max(1, project.total_counted)
        for ci in info.member_idx[:MAX_SWATCHES]:
            ci = int(ci)
            hex_code = palette.rgb_to_hex(project.colors[ci])
            dot = W.ColorDot("#" + hex_code, m.swatch)
            share = project.counts[ci] / total
            dot.hovered.connect(lambda on, d=dot, h=hex_code, s=share: self._preview(on, d, h, s))
            dot.clicked.connect(lambda _mods, ci=ci, g=g, d=dot: self._swatch_menu(ci, g, d))
            card.tray.add(dot)
        if n > MAX_SWATCHES:
            more = W.label(f"+{n - MAX_SWATCHES}", "small")
            more.setToolTip("The least-used colors aren't shown here; "
                            "they're all listed in the exported _colors.json")
            card.tray.row.insertWidget(card.tray.row.count() - 1, more)

        hex_code, edited = self._output_hex(project, g)
        hexcard.set_color(hex_code, edited)
        hexcard.clicked.connect(lambda mods, g=g: self.hexClicked.emit(g, mods))
        hexcard.resetRequested.connect(lambda g=g: self.resetColorRequested.emit(g))

        lay.addWidget(card, 1)               # the card takes any extra width
        lay.addWidget(hexcard)
        row.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.rows.append((card, hexcard))
        return row

    @staticmethod
    def _output_hex(project: ColorMaskProject, g: int) -> tuple[str, bool]:
        """The channel's final color, and whether the user edited it."""
        out = getattr(project, "output_rgb", None)
        if callable(out):
            edited = bool(getattr(project, "is_color_edited", lambda _g: False)(g))
            return palette.rgb_to_hex(out(g)), edited
        return palette.rgb_to_hex(project.representative_rgb(g)), False

    def set_selected(self, selected: int | None) -> None:
        self._selected = selected
        for i, (card, hexcard) in enumerate(self.rows):
            card.set_selected(i == selected)
            hexcard.set_selected(i == selected)
        if selected is not None and 0 <= selected < len(self.rows):
            self.ensureWidgetVisible(self.rows[selected][0])

    # -- menus and preview ---------------------------------------------------

    def _preview(self, on: bool, dot: W.ColorDot, hex_code: str, share: float) -> None:
        if on:
            self.preview.show_for(dot, dot.color(), [f"#{hex_code}", f"{share * 100:.2f}% of pixels"])
        else:
            self.preview.hide()

    def _channel_label(self, g: int) -> str:
        assert self._project is not None
        slot = self._project.group_slot[g]
        return f"{slot}   {slot_title(slot)}"

    def _slot_menu(self, g: int, anchor: QWidget) -> None:
        p = self._project
        if p is None:
            return
        menu = W.RoundMenu(self)
        for slot in palette.SLOT_KEYS:
            text = f"{slot}   {slot_title(slot)}"
            if slot in p.group_slot and p.group_slot[g] != slot:
                text += "   (swap)"
            act = menu.addAction(text)
            act.setCheckable(True)
            act.setChecked(p.group_slot[g] == slot)
            act.triggered.connect(lambda _c=False, s=slot: self.slotRequested.emit(g, s))
        menu.show_below(anchor)

    def _merge_menu(self, g: int, anchor: QWidget) -> None:
        p = self._project
        if p is None:
            return
        menu = W.RoundMenu(self)
        for other in range(p.num_groups):
            if other != g:
                act = menu.addAction(f"Into {self._channel_label(other)}")
                act.triggered.connect(lambda _c=False, o=other: self.mergeRequested.emit(g, o))
        menu.show_below(anchor)

    def _swatch_menu(self, color_index: int, g: int, anchor: QWidget) -> None:
        p = self._project
        if p is None:
            return
        self.preview.hide()
        menu = W.RoundMenu(self)
        title = menu.addAction(f"Move #{palette.rgb_to_hex(p.colors[color_index])} to:")
        title.setEnabled(False)
        for other in range(p.num_groups):
            if other != g:
                act = menu.addAction(self._channel_label(other))
                act.triggered.connect(
                    lambda _c=False, o=other: self.moveColorRequested.emit(color_index, o))
        menu.addSeparator()
        new = menu.addAction("New channel")
        new.setEnabled(p.num_groups < MAX_GROUPS)
        new.triggered.connect(lambda _c=False: self.moveColorRequested.emit(color_index, -1))
        menu.show_below(anchor)
