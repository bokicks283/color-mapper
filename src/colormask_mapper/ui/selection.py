"""selection.py - what's selected (channels and single colors), and its action bar.

The selection holds two kinds of things at once: whole **channels** and
single original **colors**. What the views highlight is the union of both.

The click rules are the same everywhere (cards, swatches, pixels, tools):

- a plain click starts a new selection;
- a plain click on something that's already selected clears the selection;
- Shift+click adds, or removes what's already selected.

:class:`Selection` is plain data with no Qt in it, so these rules can be
tested directly.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from PySide6.QtCore import QEvent, QRect, QTimer, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QWidget

from . import widgets as W
from .theme import Metrics


@dataclass
class Selection:
    channels: list[int] = field(default_factory=list)    # in the order they were picked
    colors: set[int] = field(default_factory=set)        # color indices

    def __bool__(self) -> bool:
        return bool(self.channels or self.colors)

    def clear(self) -> None:
        self.channels, self.colors = [], set()

    def lit(self, labels: np.ndarray) -> np.ndarray:
        """For every color of the image: is it part of the selection?
        ``labels`` is the project's color -> channel array."""
        on = np.isin(labels, self.channels)
        on[list(self.colors)] = True
        return on

    # -- clicks -------------------------------------------------------------

    def click_channel(self, g: int, add: bool = False) -> None:
        if add:
            if g in self.channels:
                self.channels.remove(g)
            else:
                self.channels.append(g)
        elif g in self.channels:
            self.clear()
        else:
            self.channels, self.colors = [g], set()

    def click_colors(self, labels: np.ndarray, colors, add: bool = False,
                     only_add: bool = False, via_channel: bool = True) -> None:
        """Click on one color, or on several at once (a shade, a tool's result).

        Args:
            only_add: With ``add``: never remove (used by the tools, where
                Shift means "and this area too").
            via_channel: A plain click on a color whose whole *channel* is
                selected counts as "already selected". True for pixels;
                False for swatches, where the click clearly means that color.
        """
        array = np.asarray(colors, dtype=np.int64)
        idx = set(array.tolist())                # (can be millions: no Python loops here)
        if not idx:
            return
        by_channel = set(array[np.isin(labels[array], self.channels)].tolist())
        if add:
            if idx <= self.colors | by_channel and not only_add:
                # Removing a color from a selected channel: select the rest of
                # that channel's colors one by one instead.
                for g in {int(labels[c]) for c in by_channel}:
                    self.channels.remove(g)
                    self.colors |= {int(c) for c in np.flatnonzero(labels == g)}
                self.colors -= idx
            else:
                self.colors |= idx
        elif idx <= (self.colors | by_channel if via_channel else self.colors):
            self.clear()
        else:
            self.channels, self.colors = [], idx

    # -- following edits ----------------------------------------------------

    def follow(self, old: np.ndarray, new: np.ndarray) -> None:
        """Keep the same things selected after an edit changed the labels
        from ``old`` to ``new``. Channel numbers shift when channels are
        merged or removed, so each channel is found again by where most of
        its colors went."""
        channels: list[int] = []
        for g in self.channels:
            now = new[old == g]
            if len(now):
                target = int(np.bincount(now).argmax())
                if target not in channels:
                    channels.append(target)
        self.channels = channels

    def describe(self) -> str:
        parts = []
        for n, what in ((len(self.channels), "channel"), (len(self.colors), "color")):
            if n:
                parts.append(f"{n:,} {what}{'s' * (n != 1)}")
        return " + ".join(parts)


class SelectionBar(QWidget):
    """Floats at the bottom of the viewport while something is selected."""

    moveRequested = Signal(object)       # the button to open the channel menu under
    newChannelRequested = Signal()
    mergeRequested = Signal()
    clearRequested = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.flow = W.FlowLayout(self)
        self.info = QFrame()                     # light, to stand out from the buttons
        self.info.setProperty("pill", "group")
        self.info.setProperty("hot", True)
        self.info_row = QHBoxLayout(self.info)
        self.text = W.label("")
        self.info_row.addWidget(self.text)
        self.move_button = W.pill("Move to...", tooltip="Move the selected colors to a channel")
        self.new_button = W.pill("New channel",
                                 tooltip="Put the selected colors in a channel of their own")
        self.merge_button = W.pill("Merge channels",
                                   tooltip="Merge the selected channels into the one picked first")
        self.clear_button = W.pill("Clear", tooltip="Deselect everything (Esc)")
        for w in self._items():
            self.flow.addWidget(w)
        self.move_button.clicked.connect(lambda: self.moveRequested.emit(self.move_button))
        self.new_button.clicked.connect(lambda: self.newChannelRequested.emit())
        self.merge_button.clicked.connect(lambda: self.mergeRequested.emit())
        self.clear_button.clicked.connect(lambda: self.clearRequested.emit())
        self._place: tuple[int, int, int] | None = None
        self.hide()

    def event(self, event: QEvent) -> bool:
        # Qt announces that a button or the text needs another size only
        # later, after it was styled. Fit the bar again then.
        if event.type() == QEvent.Type.LayoutRequest and self._place is not None:
            place = self._place
            QTimer.singleShot(0, self, lambda: self.place(*place))
        return super().event(event)

    def _items(self) -> tuple[QWidget, ...]:
        return (self.info, self.move_button, self.new_button, self.merge_button, self.clear_button)

    def apply_metrics(self, m: Metrics) -> None:
        self.flow.setSpacing(m.px(8))
        self.info_row.setContentsMargins(m.px(14), 0, m.px(14), 0)

    def show_text(self, text: str, can_merge: bool) -> None:
        self.text.setText(text)
        self.merge_button.setVisible(can_merge)

    def place(self, width: int, bottom: int, margin: int) -> None:
        """Center along the bottom of an area ``width`` wide, in one line if
        it fits, else wrapped."""
        self._place = (width, bottom, margin)
        items = [w for w in self._items() if not w.isHidden()]
        one_line = (sum(w.sizeHint().width() for w in items)
                    + self.flow.spacing() * (len(items) - 1) + 2)
        w = max(50, min(one_line, width - 2 * margin))
        h = self.flow.heightForWidth(w)
        box = QRect((width - w) // 2, bottom - margin - h, w, h)
        if box != self.geometry():
            self.setGeometry(box)
            self.raise_()
