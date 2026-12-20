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
  copies the code; click opens a color picker; right-click resets it.
- Drag a card or hex card up or down to reorder the channels. That's only for
  display: nothing that's exported depends on it.

The panel never changes the project itself. It emits *request* signals
(``mergeRequested(src, dst)``...) and the main window performs them, so all
edits go through one place that also handles undo and refreshing.
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QAction, QColor, QEnterEvent, QFont, QFontMetrics, QIcon, QKeyEvent,
                           QMouseEvent, QPainter, QPainterPath, QPaintEvent)
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QMenu, QScrollArea, QSizePolicy,
                               QVBoxLayout, QWidget)

from .. import palette
from ..core import MAX_GROUPS, ColorMaskProject
from . import theme
from . import widgets as W
from .selection import Selection
from .theme import FONT_LETTER, FONT_UI, Metrics, Palette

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


def all_badge_icon() -> QIcon:
    """The badge for "all channels": an A on a pie of all the channel colors."""
    return W.dot_icon([BADGE[slot] for slot in "RYGCBMKW"], "A", "#ffffff", FONT_LETTER)


def add_channel(menu: QMenu, slot: str, text: str = "") -> QAction:
    """Add a channel to a menu. Every menu that lists channels uses this, so
    they all show the colored badges."""
    return menu.addAction(badge_icon(slot), text or slot_title(slot))


def readable_text(color: QColor) -> str:
    """Dark or light text, whichever reads better on ``color``."""
    lum = 0.299 * color.red() + 0.587 * color.green() + 0.114 * color.blue()
    return "#202020" if lum > 150 else "#ececec"


def swatch_info(p: ColorMaskProject, idx: np.ndarray) -> tuple[str, str, int]:
    """For one or more original colors: their code (or how many there are),
    their alpha as text ("" if solid), and the average alpha (0-255)."""
    alpha, text = 255, ""
    if p.color_alpha_is_quick:                   # (else it's being worked out)
        alpha, low, high = p.alpha_of(idx)
        text = W.alpha_text(alpha, low, high)
    code = theme.code(p.colors[idx[0]], alpha) if len(idx) == 1 else f"{len(idx):,} colors"
    return code, text, alpha


class HexSwatch(QFrame):
    """The colored area of a hex card. If the color isn't solid, a strip along
    the bottom shows it over a checkerboard."""

    def __init__(self, radius: int):
        super().__init__()
        self.setObjectName("HexSwatch")
        self._radius, self._color, self._alpha = radius, QColor("#000000"), 255

    def set_color(self, color: QColor, alpha: int) -> None:
        self._color, self._alpha = color, alpha
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        box, shape = QRectF(self.rect()), QPainterPath()
        shape.addRoundedRect(box, self._radius, self._radius)
        strip = box.height() * 0.27
        W.paint_swatch(p, shape, self._color, self._alpha,
                       QRectF(0, box.height() - strip, box.width(), strip))
        p.end()


class HexCard(QFrame):
    """The output color of a channel, big, with its hex code on it."""

    clicked = Signal(object)          # keyboard modifiers
    resetRequested = Signal()

    def __init__(self, metrics: Metrics, parent: QWidget | None = None):
        super().__init__(parent)
        self.setProperty("card", "dark")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._metrics = metrics
        self.swatch = HexSwatch(metrics.px(20))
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
        self.setToolTip("Click: pick a new color  ·  Shift+click: copy its code\n"
                        "Right-click: reset  ·  Drag: reorder the channels")

    def set_color(self, rgba: palette.RGBA, edited: bool = False) -> None:
        """Show a color and its code. ``edited`` adds a star."""
        color, m = QColor(*rgba[:3]), self._metrics
        text = theme.code(rgba[:3], rgba[3]) + ("*" if edited else "")
        self.text.setText(text)
        self.swatch.set_color(color, rgba[3])
        # Long codes get smaller text, so they fit.
        size, room = m.pt(20), m.hex_w - 2 * m.px(10) - m.px(6)
        font = QFont(FONT_UI)
        font.setBold(True)
        font.setPixelSize(size)
        width = QFontMetrics(font).horizontalAdvance(text)
        if width > room:
            size = max(7, int(size * room / width))
        self.swatch.setStyleSheet(f"#HexSwatch QLabel {{ color: {readable_text(color)}; "
                                  f"font-size: {size}px; }}")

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


class _Drag:
    """A press on a row that may become a drag."""

    def __init__(self, g: int, start: QPointF):
        self.g, self.start, self.pos = g, start, start       # (positions on the screen)
        self.active = False                      # moved far enough: it's a drag
        self.cancelled = False                   # with Esc, while the button is still down
        self.place = -1                          # where the channel would land


class _RowEvents(QObject):
    """Shows the panel the rows' events first. (The panel can't be the event
    filter itself: Qt's scroll areas already use theirs.)"""

    def __init__(self, panel: ChannelPanel):
        super().__init__(panel)
        self._panel = panel

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        return self._panel.row_event(obj, event)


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
    reorderRequested = Signal(int, int)      # channel, its new position in the list

    DRAG_START = 8                           # pixels before a press becomes a drag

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
        self.rows: list[tuple[ChannelCard, HexCard]] = []     # by channel number
        self._hosts: list[QWidget] = []                       # the same, as shown from the top
        self._drag: _Drag | None = None
        self._row_events = _RowEvents(self)
        self.drop_line = QFrame(self.inner)      # where a dragged channel would land
        self.drop_line.hide()
        self._scroll_timer = QTimer(self)
        self._scroll_timer.setInterval(25)
        self._scroll_timer.timeout.connect(self._auto_scroll)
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
        self._end_drag()
        self._project = project
        self.preview.hide()
        scrolled = self.verticalScrollBar().value()
        while self.column.count() > 1:          # keep the final stretch
            item = self.column.takeAt(0)
            w = item.widget() if item else None
            if w is not None:
                w.hide()                     # (deleting happens a moment later)
                w.deleteLater()
        self.rows, self._hosts = [], []
        if project is None:
            return
        m = self.m
        self.column.setContentsMargins(m.px(14), m.px(14), m.px(8), m.px(14))
        self.column.setSpacing(m.px(4))
        infos, rows = project.groups(), {}
        for g in project.order:
            row, rows[g] = self._make_row(project, infos[g])
            self._hosts.append(row)
            self.column.insertWidget(self.column.count() - 1, row)
        self.rows = [rows[g] for g in range(project.num_groups)]
        self.show_alpha()
        self.set_selection(selection)
        # Stay where the user scrolled to. The new rows get their place only
        # after this function returns, so do it just after that.
        QTimer.singleShot(0, lambda: self.verticalScrollBar().setValue(scrolled))

    def show_alpha(self) -> None:
        """Show how see-through the swatches are. On big images the main
        window calls this once the numbers are ready."""
        p = self._project
        if p is not None and p.color_alpha_is_quick:
            for card, _hexcard in self.rows:
                for dot, idx in card.swatches:
                    dot.set_alpha(p.alpha_of(idx)[0])

    def _make_row(self, project: ColorMaskProject, info) -> tuple[QWidget, tuple[ChannelCard, HexCard]]:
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
        W.set_available(card.merge, project.num_groups > 1, "There's only one channel")

        card.clicked.connect(lambda mods, g=g: self.channelClicked.emit(g, mods))
        card.badge.clicked.connect(lambda _mods, g=g, b=card.badge: self._slot_menu(g, b))
        card.merge.clicked.connect(lambda _c=False, g=g, b=card.merge: self._merge_menu(g, b))
        card.split.clicked.connect(lambda _c=False, g=g: self.splitRequested.emit(g))

        for idx in project.shades(g, MAX_SHADES):
            dot = W.ColorDot(QColor(*(int(v) for v in project.colors[idx[0]])), m.swatch)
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

        hexcard.set_color(project.output_rgba(g), project.is_output_edited(g))
        hexcard.clicked.connect(lambda mods, g=g: self.hexClicked.emit(g, mods))
        hexcard.resetRequested.connect(lambda g=g: self.resetColorRequested.emit(g))

        lay.addWidget(card, 1)               # the card takes any extra width
        lay.addWidget(hexcard)
        row.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        for part in (card, hexcard):
            part.setProperty("channel", g)
            part.installEventFilter(self._row_events)
        return row, (card, hexcard)

    def show_output_color(self, g: int, rgba: palette.RGBA, edited: bool) -> None:
        """Change one hex card without rebuilding the rows (live previews)."""
        if g < len(self.rows):
            self.rows[g][1].set_color(rgba, edited)

    # -- reordering by dragging ----------------------------------------------
    # Swatches, the letter badge and the buttons keep their mouse events, so
    # they never start a drag.

    def row_event(self, obj: QObject, event: QEvent) -> bool:
        """Called with every event of a card, before the card gets it. True
        means "done, the card shouldn't see it"."""
        kind, drag = event.type(), self._drag
        if drag is not None and drag.active and isinstance(event, QKeyEvent) and \
                event.key() == Qt.Key.Key_Escape:
            if kind == QEvent.Type.ShortcutOverride:
                event.accept()                   # "don't use it as the shortcut for Deselect"
            elif kind == QEvent.Type.KeyPress:
                self._end_drag(cancelled=True)
            return True
        if not isinstance(event, QMouseEvent) or not isinstance(obj, (ChannelCard, HexCard)):
            return False
        if kind == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            self._drag = _Drag(int(obj.property("channel")), event.globalPosition())
        elif kind == QEvent.Type.MouseMove and drag is not None and not drag.cancelled:
            drag.pos = event.globalPosition()
            if not drag.active and len(self.rows) > 1 and \
                    (drag.pos - drag.start).manhattanLength() >= self.DRAG_START:
                self._start_drag(drag)
            if drag.active:
                self._show_drop()
                return True
        elif kind == QEvent.Type.MouseButtonRelease and drag is not None and \
                event.button() == Qt.MouseButton.LeftButton:
            self._end_drag()
            if drag.active or drag.cancelled:    # it wasn't a click
                if drag.active and self._project is not None and \
                        drag.place != self._project.order.index(drag.g):
                    self.reorderRequested.emit(drag.g, drag.place)
                return True
        return False

    def _start_drag(self, drag: _Drag) -> None:
        drag.active = True
        self.preview.hide()
        for part in self.rows[drag.g]:
            part.setCursor(Qt.CursorShape.ClosedHandCursor)
        self.drop_line.setStyleSheet(f"background: {self.pal.accent}; border-radius: {self.m.px(2)}px;")
        self._scroll_timer.start()
        app = QApplication.instance()
        if app is not None:                      # to hear Esc, whatever has the focus
            app.installEventFilter(self._row_events)

    def _end_drag(self, cancelled: bool = False) -> None:
        drag, self._drag = self._drag, None
        self._scroll_timer.stop()
        self.drop_line.hide()
        app = QApplication.instance()
        if drag is None or not drag.active or app is None:
            return
        app.removeEventFilter(self._row_events)
        for part in self.rows[drag.g]:
            part.setCursor(Qt.CursorShape.PointingHandCursor)
        if cancelled:                            # the button is still down: ignore its release
            self._drag = drag
            drag.active, drag.cancelled = False, True

    def _show_drop(self) -> None:
        """Put the line between the two rows the mouse is closest to."""
        drag, p = self._drag, self._project
        if drag is None or p is None or not drag.active:
            return
        y = self.inner.mapFromGlobal(drag.pos).y()
        above = sum(y > host.geometry().center().y() for host in self._hosts)
        drag.place = above - (above > p.order.index(drag.g))     # (its own row moves away)
        thick, shadow, gap = self.m.px(4), self.m.px(6), self.column.spacing()
        # A row ends with a little room for its shadow: the line goes in the
        # middle of that and the gap to the next row.
        edge = self._hosts[above].y() if above < len(self._hosts) else \
            self._hosts[-1].geometry().bottom() + 1 + gap
        self.drop_line.setGeometry(self._hosts[0].x(), max(0, edge - (gap + shadow + thick) // 2),
                                   self._hosts[0].width() - shadow, thick)
        self.drop_line.show()
        self.drop_line.raise_()

    def _auto_scroll(self) -> None:
        """Scroll while a channel is held near the top or bottom of the list."""
        if self._drag is None:
            return
        y = self.viewport().mapFromGlobal(self._drag.pos).y()
        h, zone = self.viewport().height(), self.m.px(50)
        speed = min(0.0, y - zone) + max(0.0, y - (h - zone))
        if speed:
            bar = self.verticalScrollBar()
            bar.setValue(bar.value() + round(max(-zone, min(zone, speed)) / 3))
            self._show_drop()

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
        code, alpha_text, alpha = swatch_info(p, idx)
        lines = [code, f"{share * 100:.2f}% of pixels"] + [alpha_text] * bool(alpha_text)
        self.preview.show_for(dot, dot.color(), lines, alpha)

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
        for other in p.order:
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
    menu.addAction(f"Move {swatch_info(project, idx)[0]} to:").setEnabled(False)
    here = np.unique(project.labels[idx])
    for g in project.order:
        if len(here) > 1 or g != here[0]:        # moving to where they all are does nothing
            act = add_channel(menu, project.group_slot[g])
            act.triggered.connect(lambda _c=False, g=g: move(g))
    menu.addSeparator()
    plus = W.dot_icon("#6c6c6c", "+", "#ececec")
    menu.addAction(plus, "New channel").triggered.connect(lambda _c=False: move(-1))
    return menu
