"""channel_panel.py - the scrolling list of channel cards on the left.

One row per channel (what the code calls a "group"), as in the Figma design::

    +-------------------------------------------+  +----------+
    | (R) Red              [Merge Channel v]    |  |          |
    | Coverage: 20.25%     [ Split Channel ]    |  |  B27F4D  |
    | ( o o o o o o o o o ... scrolls -> )      |  |          |
    +-------------------------------------------+  +----------+
           channel card                              hex card

- Click a card to select its channel (the viewport dims the others);
  Shift+click to select several.
- Click the letter badge to change which mask color (slot) it uses.
- Merge Channel opens a menu of the other channels; Split Channel halves it.
- The round swatches are the *original* colors in the channel, most-used
  first. Hover one for an enlarged preview, click it to highlight its pixels,
  right-click it to move it to another channel.
- A channel with many colors shows *shades* instead: each swatch stands for a
  bundle of near-identical colors (``core.shades``), and "See all" opens the
  full list (color_list.py).
- The hex card shows the color the channel will have in Unreal. Shift+click
  copies the hex; click opens a color picker; right-click resets it.

The panel never changes the project itself. It emits *request* signals
(``mergeRequested(src, dst)``...) and the main window performs them, so all
edits go through one place that also handles undo and refreshing.
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QEnterEvent, QIcon, QMouseEvent
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QMenu, QScrollArea, QSizePolicy, QVBoxLayout,
                               QWidget)

from .. import palette
from ..core import MAX_GROUPS, ColorMaskProject
from . import theme
from . import widgets as W
from .selection import Selection
from .theme import FONT_LETTER, Metrics, Palette

MAX_SHADES = 24        # swatches per tray; noisy images can have thousands of colors per channel

# Badge colors: a softened version of each mask corner color (as in the design).
BADGE = {"R": "#b24d4d", "G": "#5a9848", "B": "#486898", "C": "#4aa3ad",
         "M": "#a04c9a", "Y": "#c2ab3e", "W": "#d9d9d9", "K": "#0d0d0d"}


def slot_title(slot: str) -> str:
    return palette.SLOT_NAMES[slot]


def letter_color(slot: str) -> str:
    """The color of the letter on a channel's badge."""
    return "#8a8a8a" if slot == "W" else "#ececec"


def badge_icon(slot: str) -> QIcon:
    """A channel's round letter badge, the same as on its card."""
    return W.dot_icon(BADGE[slot], slot, letter_color(slot), FONT_LETTER)


def add_channel(menu: QMenu, slot: str, text: str = "") -> QAction:
    """Add a channel to a menu. Every menu that lists channels uses this, so
    they all show the colored badges."""
    return menu.addAction(badge_icon(slot), text or slot_title(slot))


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
        inner.setContentsMargins(0, 0, 0, 0)     # the code needs all of the width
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
        event.accept()


class ChannelCard(QFrame):
    """Name badge, coverage, Merge/Split buttons and the swatch tray."""

    clicked = Signal(object)          # keyboard modifiers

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
        tray_row.addWidget(self.tray, 1)
        self.see_all = W.pill("", kind="small")
        tray_row.addWidget(self.see_all)
        tray_row.addSpacing(m.px(6))
        self.see_all.hide()
        self.swatches: list[tuple[W.ColorDot, np.ndarray]] = []   # dot, its color indices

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
        self.tray.set_bar_wanted(self._hovered)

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

    def _color_chevron(self) -> None:
        """The round arrow on Merge Channel, in the card's current colors."""
        pal, m = theme.current()
        on = self.property("card") == "selected"
        circle, arrow = (pal.sel_text, pal.sel_pill) if on else (pal.card_text, pal.inset)
        self.merge.setIcon(W.chevron_icon(m.px(13), circle, arrow, gap=m.px(5)))

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and \
                self.rect().contains(event.position().toPoint()):
            self.clicked.emit(event.modifiers())
        event.accept()


class ChannelPanel(QScrollArea):
    """The vertical list of channel rows. Rebuilt by :meth:`show_project`."""

    channelClicked = Signal(int, object)     # channel, keyboard modifiers
    colorsClicked = Signal(object, object)   # color indices, keyboard modifiers
    slotRequested = Signal(int, str)         # channel, slot key
    mergeRequested = Signal(int, int)        # source channel, destination channel
    splitRequested = Signal(int)
    moveColorsRequested = Signal(object, int)    # color indices, destination channel (-1 = new)
    seeAllRequested = Signal(int)
    hexClicked = Signal(int, object)         # channel, keyboard modifiers
    resetColorRequested = Signal(int)

    def __init__(self, metrics: Metrics, pal: Palette, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFrameShape(QFrame.Shape.NoFrame)
        W.show_bar_on_hover(self)
        self.m, self.pal = metrics, pal
        self.inner = QWidget()
        self.column = QVBoxLayout(self.inner)
        self.column.addStretch(1)
        self.setWidget(self.inner)
        self.rows: list[tuple[ChannelCard, HexCard]] = []
        self.preview = W.SwatchPreview(metrics, pal.button, pal.button_text)
        self._project: ColorMaskProject | None = None
        self._selection = Selection()

    def needed_width(self) -> int:
        """The narrowest sidebar that fits a row, its margins and the scrollbar."""
        m = self.m
        return m.card_w + m.gap + m.hex_w + m.px(14) + m.px(6) + m.px(8) + m.px(8) + m.px(5)

    def apply_theme(self, metrics: Metrics, pal: Palette) -> None:
        self.m, self.pal = metrics, pal
        self.preview.apply_theme(metrics, pal.button, pal.button_text)
        if self._project is not None:
            self.show_project(self._project, self._selection)

    # -- building -----------------------------------------------------------

    def show_project(self, project: ColorMaskProject | None, selection: Selection) -> None:
        """Rebuild the rows from the project (cheap: a few dozen widgets)."""
        self._project = project
        self.preview.hide()
        scrolled = self.verticalScrollBar().value()
        while self.column.count() > 1:          # keep the final stretch
            item = self.column.takeAt(0)
            w = item.widget() if item else None
            if w is not None:
                w.hide()                     # (deleting happens a moment later)
                w.deleteLater()
        self.rows = []
        if project is None:
            return
        m = self.m
        self.column.setContentsMargins(m.px(14), m.px(14), m.px(8), m.px(14))
        self.column.setSpacing(m.px(4))
        for info in project.groups():
            self.column.insertWidget(self.column.count() - 1, self._make_row(project, info))
        self.set_selection(selection)
        # Stay where the user scrolled to. The new rows get their place only
        # after this function returns, so do it just after that.
        QTimer.singleShot(0, lambda: self.verticalScrollBar().setValue(scrolled))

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
        card.badge.set_color(BADGE[slot])
        card.badge.set_text(slot, letter_color(slot))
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

        card.clicked.connect(lambda mods, g=g: self.channelClicked.emit(g, mods))
        card.badge.clicked.connect(lambda _mods, g=g, b=card.badge: self._slot_menu(g, b))
        card.merge.clicked.connect(lambda _c=False, g=g, b=card.merge: self._merge_menu(g, b))
        card.split.clicked.connect(lambda _c=False, g=g: self.splitRequested.emit(g))

        for idx in project.shades(g, MAX_SHADES):
            dot = W.ColorDot("#" + palette.rgb_to_hex(project.colors[idx[0]]), m.swatch)
            dot.hovered.connect(lambda on, d=dot, idx=idx: self._preview(on, d, idx))
            dot.clicked.connect(lambda mods, idx=idx: self.colorsClicked.emit(idx, mods))
            dot.menuRequested.connect(lambda idx=idx, d=dot: self._swatch_menu(idx, d))
            card.tray.add(dot)
            card.swatches.append((dot, idx))
        if n > MAX_SHADES:
            card.see_all.setText(f"See all {n:,}")
            card.see_all.setToolTip("Each swatch here stands for a bundle of similar colors. "
                                    "This opens the full list.")
            card.see_all.show()
            card.see_all.clicked.connect(lambda _c=False, g=g: self.seeAllRequested.emit(g))

        hexcard.set_color(palette.rgb_to_hex(project.output_rgb(g)), project.is_color_edited(g))
        hexcard.clicked.connect(lambda mods, g=g: self.hexClicked.emit(g, mods))
        hexcard.resetRequested.connect(lambda g=g: self.resetColorRequested.emit(g))

        lay.addWidget(card, 1)               # the card takes any extra width
        lay.addWidget(hexcard)
        row.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.rows.append((card, hexcard))
        return row

    def show_output_color(self, g: int, rgb: palette.RGB, edited: bool) -> None:
        """Change one hex card without rebuilding the rows (live previews)."""
        if g < len(self.rows):
            self.rows[g][1].set_color(palette.rgb_to_hex(rgb), edited)

    def set_selection(self, selection: Selection, reveal: int | None = None) -> None:
        """Mark what's selected: whole cards, and single swatches with a ring
        (their channel's badge gets a ring too). ``reveal``: scroll to this
        channel's card."""
        self._selection = selection
        if self._project is None:
            return
        picked = np.zeros(len(self._project.colors), dtype=bool)
        picked[list(selection.colors)] = True
        accent = self.pal.accent
        for g, (card, hexcard) in enumerate(self.rows):
            card.set_selected(g in selection.channels)
            hexcard.set_selected(g in selection.channels)
            any_marked = False
            for dot, idx in card.swatches:
                marked = bool(picked[idx].any())
                dot.set_outline(accent if marked else None)
                any_marked |= marked
            card.badge.set_outline(accent if any_marked else None)
        if reveal is not None and 0 <= reveal < len(self.rows):
            card = self.rows[reveal][0]
            self.ensureWidgetVisible(card)
            for dot, idx in card.swatches:
                if picked[idx].any():
                    card.tray.ensureWidgetVisible(dot)
                    break

    # -- menus and preview ---------------------------------------------------

    def _preview(self, on: bool, dot: W.ColorDot, idx: np.ndarray) -> None:
        p = self._project
        if not on or p is None:
            self.preview.hide()
            return
        share = p.counts[idx].sum() / max(1, p.total_counted)
        first = f"#{palette.rgb_to_hex(p.colors[idx[0]])}" if len(idx) == 1 else f"{len(idx):,} colors"
        self.preview.show_for(dot, dot.color(), [first, f"{share * 100:.2f}% of pixels"])

    def _slot_menu(self, g: int, anchor: QWidget) -> None:
        p = self._project
        if p is None:
            return
        menu = W.RoundMenu(self)
        for slot in palette.SLOT_KEYS:
            text = slot_title(slot)
            if p.group_slot[g] == slot:
                text += "   (now)"
            elif slot in p.group_slot:
                text += "   (swap)"
            act = add_channel(menu, slot, text)
            act.triggered.connect(lambda _c=False, s=slot: self.slotRequested.emit(g, s))
        menu.show_below(anchor)

    def _merge_menu(self, g: int, anchor: QWidget) -> None:
        p = self._project
        if p is None:
            return
        menu = W.RoundMenu(self)
        for other in range(p.num_groups):
            if other != g:
                slot = p.group_slot[other]
                act = add_channel(menu, slot, f"Into {slot_title(slot)}")
                act.triggered.connect(lambda _c=False, o=other: self.mergeRequested.emit(g, o))
        menu.show_below(anchor)

    def _swatch_menu(self, idx: np.ndarray, anchor: QWidget) -> None:
        if self._project is not None:
            self.preview.hide()
            move_menu(self, self._project, idx,
                      lambda dst: self.moveColorsRequested.emit(idx, dst)).show_below(anchor)


def move_menu(parent: QWidget, project: ColorMaskProject, idx: np.ndarray,
              move: Callable[[int], None]) -> W.RoundMenu:
    """The "Move ... to:" menu for some colors. Calls ``move(channel)`` with
    the channel picked, or -1 for a new one."""
    menu = W.RoundMenu(parent)
    what = f"#{palette.rgb_to_hex(project.colors[idx[0]])}" if len(idx) == 1 else \
        f"{len(idx):,} colors"
    menu.addAction(f"Move {what} to:").setEnabled(False)
    here = np.unique(project.labels[idx])
    for g in range(project.num_groups):
        if len(here) > 1 or g != here[0]:        # moving to where they all are does nothing
            act = add_channel(menu, project.group_slot[g])
            act.triggered.connect(lambda _c=False, g=g: move(g))
    menu.addSeparator()
    plus = W.dot_icon("#6c6c6c", "+", "#ececec")
    menu.addAction(plus, "New channel").triggered.connect(lambda _c=False: move(-1))
    return menu
