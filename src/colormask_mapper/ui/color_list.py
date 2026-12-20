"""color_list.py - the "See all" window: every original color of one channel.

A channel of a noisy texture can hold tens of thousands of colors. One widget
per color would take seconds to create, so :class:`ColorGrid` is a single
widget that *draws* the circles, and only the ones scrolled into view.

The window stays open next to the main one and shares its selection: what you
click here is highlighted in the views, and the other way round.
"""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QHelpEvent, QMouseEvent, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import QAbstractScrollArea, QFrame, QHBoxLayout, QLineEdit, QToolTip, QWidget

from .. import palette
from ..core import ColorMaskProject
from . import theme
from . import widgets as W
from .channel_panel import slot_title
from .dialogs import AppDialog
from .selection import Selection

SORTS = ["Most used", "Lightness", "Hue"]


def sort_colors(project: ColorMaskProject, idx: np.ndarray, how: str) -> np.ndarray:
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
        W.show_bar_on_hover(self)
        self.viewport().setAutoFillBackground(False)      # paintEvent draws a rounded one
        self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
        self._project: ColorMaskProject | None = None
        self.shown = np.zeros(0, dtype=np.int64)     # color indices, in display order
        self._lit = np.zeros(0, dtype=bool)          # per color of the image: selected?

    def show_colors(self, project: ColorMaskProject, shown: np.ndarray, lit: np.ndarray) -> None:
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
        for i, ci in enumerate(self.shown[first:last], start=first):
            row, col = divmod(i, cols)
            p.setPen(ring if self._lit[ci] else Qt.PenStyle.NoPen)
            p.setBrush(QColor(*(int(v) for v in self._project.colors[ci])))
            p.drawEllipse(QRectF(left + col * cell + 4, row * cell - top + 4, cell - 8, cell - 8))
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
                n = int(self._project.counts[ci])
                share = n / max(1, self._project.total_counted)
                QToolTip.showText(event.globalPos(),
                                  f"#{palette.rgb_to_hex(self._project.colors[ci])}   {n:,} pixels, "
                                  f"{share:.2%}")
            return True
        return super().viewportEvent(event)


class ColorListDialog(AppDialog):
    """All colors of one channel: sort, find by hex, select, move."""

    colorsClicked = Signal(object, object)       # color indices, keyboard modifiers
    menuRequested = Signal(object, object)       # color indices, global mouse position
    moveRequested = Signal(object)               # the button to open the menu under
    clearRequested = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__("Colors", parent, resizable=True)
        self.project: ColorMaskProject | None = None
        self.channel = 0
        self._hex: dict[int, str] = {}
        self._members = np.zeros(0, dtype=np.int64)
        m = theme.current()[1]
        top = QHBoxLayout()
        top.setSpacing(m.px(10))
        self.sort = W.PillSelect(SORTS)
        self.sort.setAutoDefault(False)
        self.sort.setToolTip("Sort the colors")
        self.search = QLineEdit()
        self.search.setPlaceholderText("Find a hex code")
        self.search.setClearButtonEnabled(True)
        top.addWidget(self.sort)
        top.addWidget(self.search, 1)
        self.grid = ColorGrid()
        self.body.addLayout(top)
        self.body.addWidget(self.grid, 1)
        self.count = W.label("")
        self.select_button = W.pill("Select all shown")
        self.move_button = W.pill("Move to...", tooltip="Move the selected colors to a channel")
        self.clear_button = W.pill("Clear", tooltip="Deselect everything")
        self.footer.addWidget(self.count, 1)
        for b in (self.select_button, self.move_button, self.clear_button):
            b.setAutoDefault(False)              # Enter in the search box presses nothing
            self.footer.addWidget(b)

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

    def show_channel(self, project: ColorMaskProject, g: int, selection: Selection) -> None:
        """Show channel ``g`` (also after an edit changed it)."""
        self.project, self.channel = project, g
        self._members = project.group_members(g)
        self._hex = {}
        self._lit = selection.lit(project.labels)
        title = f"{slot_title(project.group_slot[g])}: {len(self._members):,} colors"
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
        text = self.search.text().strip().lstrip("#").upper()
        if text:
            if not self._hex:
                self._hex = {int(i): palette.rgb_to_hex(p.colors[i]) for i in idx}
            idx = np.array([i for i, h in self._hex.items() if text in h], dtype=np.int64)
        self.grid.show_colors(p, sort_colors(p, idx, self.sort.currentText()), self._lit)
        self._show_count()

    def _show_count(self) -> None:
        shown, picked = len(self.grid.shown), int(self._lit.sum())
        self.count.setText(f"{shown:,} shown, {picked:,} selected" if shown else "No such color here")
        self.select_button.setEnabled(shown > 0)
        self.move_button.setEnabled(picked > 0)
        self.clear_button.setEnabled(picked > 0)
