"""color_list.py - the window with every original color of the image, or of one channel.

A noisy texture can hold tens of thousands of colors. One widget
per color would take seconds to create, so :class:`ColorGrid` is a single
widget that *draws* the circles, and only the ones scrolled into view.

The window stays open next to the main one and shares its selection: what you
click here is highlighted in the views, and the other way round.
"""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (QColor, QHelpEvent, QMouseEvent, QPainter, QPainterPath, QPaintEvent,
                           QPen)
from PySide6.QtWidgets import QAbstractScrollArea, QFrame, QHBoxLayout, QLineEdit, QToolTip, QWidget

from ..core import ColorMapProject
from . import theme
from . import widgets as W
from .channel_panel import all_badge_icon, badge_icon, slot_title, swatch_info
from .dialogs import AppDialog
from .selection import Selection

SORTS = ["Most used", "Lightness", "Hue"]
ALL = -1                # "channel" number for all colors of the image
ALL_TEXT = "All channels"


def find_hex(colors: np.ndarray, text: str) -> np.ndarray:
    """Which of ``colors`` (N, 3) have ``text`` in their hex code?

    ``text`` may have a "#" and the two alpha digits of an 8-digit code; both
    are ignored. Done with numbers instead of texts, because an image can have
    millions of colors: a hex digit is 4 bits, so the digits at some place are
    the color as one number, shifted and cut off.
    """
    digits = text.strip().lstrip("#")[:6]
    if not digits or any(c not in "0123456789abcdefABCDEF" for c in digits):
        return np.zeros(len(colors), dtype=bool)
    n, want = len(digits), int(digits, 16)
    number = colors.astype(np.uint32) @ np.array([1 << 16, 1 << 8, 1], dtype=np.uint32)
    found = np.zeros(len(colors), dtype=bool)
    for place in range(7 - n):
        found |= (number >> (4 * place)) & ((1 << 4 * n) - 1) == want
    return found


def sort_colors(project: ColorMapProject, idx: np.ndarray, how: str) -> np.ndarray:
    """``idx`` (color indices) in the chosen order."""
    lab = project.colors_lab[idx]
    if how == "Lightness":
        return idx[np.argsort(lab[:, 0], kind="stable")]
    if how == "Hue":
        # In Lab, hue is the direction of (a, b) and "colorfulness" its length.
        # Greys have no real hue, so they come first, dark to light.
        grey = np.hypot(lab[:, 1], lab[:, 2]) < 5
        hue = np.arctan2(lab[:, 2], lab[:, 1]).round(1)
        return idx[np.lexsort((lab[:, 0], np.where(grey, -9, hue)))]
    return idx[np.argsort(-project.counts[idx], kind="stable")]


class ColorGrid(QAbstractScrollArea):
    """Color circles in rows; scrolls vertically."""

    clicked = Signal(int, object)        # color index, keyboard modifiers
    menuRequested = Signal(int, object)  # color index, global mouse position

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        # A scrollbar with its own track, always visible (see "track" in
        # theme.py): this is a list to scroll through, unlike the sidebar.
        self.verticalScrollBar().setProperty("track", "on")
        self.viewport().setAutoFillBackground(False)      # paintEvent draws a rounded one
        self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
        self._project: ColorMapProject | None = None
        self.shown = np.zeros(0, dtype=np.int64)     # color indices, in display order
        self._lit = np.zeros(0, dtype=bool)          # per color of the image: selected?

    def show_colors(self, project: ColorMapProject, shown: np.ndarray, lit: np.ndarray) -> None:
        self._project, self.shown, self._lit = project, shown, lit
        self._update_range()
        self.viewport().update()

    def cell(self) -> int:
        return theme.current()[1].px(38)

    def columns(self) -> int:
        return max(1, self.viewport().width() // self.cell())

    def _left(self) -> int:
        """Where the first column starts: the columns are centered."""
        return (self.viewport().width() - self.columns() * self.cell()) // 2

    def _update_range(self) -> None:
        rows = -(-len(self.shown) // self.columns())         # rounded up
        bar, page = self.verticalScrollBar(), self.viewport().height()
        bar.setRange(0, max(0, rows * self.cell() - page))
        bar.setPageStep(page)
        bar.setSingleStep(self.cell())

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._update_range()

    def color_at(self, pos: QPointF) -> int | None:
        """The color index under a mouse position, if any."""
        col = int((pos.x() - self._left()) // self.cell())
        row = int((pos.y() + self.verticalScrollBar().value()) // self.cell())
        i = row * self.columns() + col
        return int(self.shown[i]) if 0 <= col < self.columns() and 0 <= i < len(self.shown) else None

    def describe(self, ci: int) -> str:
        """What hovering a color says."""
        p = self._project
        assert p is not None
        n = int(p.counts[ci])
        code, alpha, _average = swatch_info(p, np.array([ci]))
        parts = [f"{code}   {n:,} pixels, {n / max(1, p.total_counted):.2%}",
                 f"{slot_title(p.group_slot[int(p.labels[ci])])} channel", alpha]
        return "\n".join(t for t in parts if t)

    def paintEvent(self, event: QPaintEvent) -> None:
        if self._project is None:
            return
        pal, m = theme.current()
        cell, cols, top = self.cell(), self.columns(), self.verticalScrollBar().value()
        p = QPainter(self.viewport())
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(pal.panel))
        p.drawRoundedRect(QRectF(self.viewport().rect()), m.px(16), m.px(16))
        first = top // cell * cols
        last = ((top + self.viewport().height()) // cell + 1) * cols
        left = self._left()
        ring = QPen(QColor(pal.accent), 3)
        p.setBrush(Qt.BrushStyle.NoBrush)
        alpha = self._project.color_alpha()[0] if self._project.color_alpha_is_quick else None
        for i, ci in enumerate(self.shown[first:last], start=first):
            row, col = divmod(i, cols)
            box = QRectF(left + col * cell + 4, row * cell - top + 4, cell - 8, cell - 8)
            circle = QPainterPath()
            circle.addEllipse(box)
            W.paint_swatch(p, circle, QColor(*(int(v) for v in self._project.colors[ci])),
                           255 if alpha is None else round(float(alpha[ci])))
            if self._lit[ci]:
                p.setPen(ring)
                p.drawEllipse(box)
        p.end()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        ci = self.color_at(event.position())
        if ci is None:
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(ci, event.modifiers())
        elif event.button() == Qt.MouseButton.RightButton:
            self.menuRequested.emit(ci, event.globalPosition().toPoint())

    def viewportEvent(self, event: QEvent) -> bool:
        if isinstance(event, QHelpEvent) and self._project is not None:      # hovering
            ci = self.color_at(QPointF(event.pos()))
            if ci is None:
                QToolTip.hideText()
            else:
                QToolTip.showText(event.globalPos(), self.describe(ci))
            return True
        return super().viewportEvent(event)


class ColorListDialog(AppDialog):
    """All colors of the image or of one channel: sort, find by hex, select, move."""

    colorsClicked = Signal(object, object)       # color indices, keyboard modifiers
    menuRequested = Signal(object, object)       # color indices, global mouse position
    moveRequested = Signal(object)               # the button to open the menu under
    clearRequested = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__("Colors", parent, resizable=True)
        self.project: ColorMapProject | None = None
        self.channel = 0
        self._members = np.zeros(0, dtype=np.int64)
        m = theme.current()[1]
        top = QHBoxLayout()
        top.setSpacing(m.px(10))
        self.which = W.PillSelect([ALL_TEXT], tooltip="Show every color of the image, or one channel's")
        self.sort = W.PillSelect(SORTS, tooltip="Sort the colors")
        self.search = QLineEdit()
        self.search.setPlaceholderText("Find a color code")
        self.search.setToolTip("Any part of a color code, with or without #")
        self.search.setClearButtonEnabled(True)
        top.addWidget(self.which)
        top.addWidget(self.sort)
        top.addWidget(self.search, 1)
        self.grid = ColorGrid()
        self.body.addLayout(top)
        self.body.addWidget(self.grid, 1)
        self.count = W.label("")
        self.select_button = W.pill("Select all shown", tooltip="Select every color in this list")
        self.move_button = W.pill("Move to...", tooltip="Move the selected colors to a channel")
        self.clear_button = W.pill("Clear", tooltip="Deselect everything")
        self.footer.addWidget(self.count, 1)
        for b in (self.select_button, self.move_button, self.clear_button):
            b.setAutoDefault(False)              # Enter in the search box presses nothing
            self.footer.addWidget(b)

        self.which.currentTextChanged.connect(lambda _t: self._pick_channel())
        self.sort.currentTextChanged.connect(lambda _t: self._arrange())
        self.search.textChanged.connect(lambda _t: self._arrange())
        self.grid.clicked.connect(
            lambda ci, mods: self.colorsClicked.emit(np.array([ci]), mods))
        self.grid.menuRequested.connect(
            lambda ci, pos: self.menuRequested.emit(np.array([ci]), pos))
        self.select_button.clicked.connect(lambda: self.colorsClicked.emit(
            self.grid.shown, Qt.KeyboardModifier.NoModifier))
        self.move_button.clicked.connect(lambda: self.moveRequested.emit(self.move_button))
        self.clear_button.clicked.connect(lambda: self.clearRequested.emit())
        self.resize(m.px(620), m.px(560))

    def apply_theme(self) -> None:
        super().apply_theme()
        for box in (getattr(self, "which", None), getattr(self, "sort", None)):
            if box is not None:                  # (None while the window is being built)
                box.refresh()

    def _pick_channel(self) -> None:
        """Another entry of the channel dropdown was picked."""
        if self.project is not None:
            i = self.which.currentIndex()
            self.channel = ALL if i == 0 else self.project.order[i - 1]
            self._show_channel()

    def show_channel(self, project: ColorMapProject, g: int, selection: Selection) -> None:
        """Show channel ``g``, or with ``ALL`` every color (also after an edit)."""
        self.project, self.channel = project, g
        self._lit = selection.lit(project.labels)
        slots = [project.group_slot[o] for o in project.order]
        self.which.set_items([ALL_TEXT, *(slot_title(s) for s in slots)],
                             ALL_TEXT if g == ALL else slot_title(project.group_slot[g]),
                             {ALL_TEXT: all_badge_icon(),
                              **{slot_title(s): badge_icon(s) for s in slots}})
        self._show_channel()

    def _show_channel(self) -> None:
        project, g = self.project, self.channel
        if project is None:
            return
        self._members = np.arange(len(project.colors)) if g == ALL else project.group_members(g)
        name = ALL_TEXT if g == ALL else slot_title(project.group_slot[g])
        title = f"{name}: {len(self._members):,} color{'s' * (len(self._members) != 1)}"
        self.bar.title.setText(title)
        self.setWindowTitle(title)
        self._arrange()

    def set_selection(self, selection: Selection) -> None:
        if self.project is not None:
            self._lit = selection.lit(self.project.labels)
            self.grid.show_colors(self.project, self.grid.shown, self._lit)
            self._show_count()

    def _arrange(self) -> None:
        """Filter and sort again."""
        p = self.project
        if p is None:
            return
        idx = self._members
        if self.search.text().strip().lstrip("#"):
            idx = idx[find_hex(p.colors[idx], self.search.text())]
        self.grid.show_colors(p, sort_colors(p, idx, self.sort.currentText()), self._lit)
        self._show_count()

    def _show_count(self) -> None:
        shown, picked = len(self.grid.shown), int(self._lit.sum())
        self.count.setText(f"{shown:,} shown, {picked:,} selected" if shown else "No such color here")
        self.select_button.setEnabled(shown > 0)
        self.move_button.setEnabled(picked > 0)
        self.clear_button.setEnabled(picked > 0)
