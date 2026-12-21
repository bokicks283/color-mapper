"""toolbar.py - the tools, the tabs, and the round icon buttons.

- :class:`ToolBar`: the tools that matter for all views. It shares the row
  above the views (:class:`HeadRow`) with the tabs (:class:`TabBar`).
- :class:`ViewTools`: the tools that belong to one view. They float over it
  (viewport.Pane places them).

Icons are drawn with a few lines in code instead of image files, so they're
sharp at every size and always in the theme's colors. Each icon is described
in a 0..1 square (see ``_draw``), which the button scales to its size.
"""

from __future__ import annotations

from collections.abc import Iterable

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (QColor, QKeyEvent, QMouseEvent, QPainter, QPainterPath, QPaintEvent,
                           QPen)
from PySide6.QtWidgets import (QAbstractButton, QApplication, QFrame, QHBoxLayout, QPushButton,
                               QWidget)

from . import theme
from . import widgets as W

# Tools change what clicking in a view does. PICK (no tool button on) is the
# normal behavior.
PICK, SIMILAR, BOX = "pick", "similar", "box"

# The names of the alpha modes (core.ALPHA_MODES) and what they do.
ALPHA_TIPS = {
    "Transparency": "How see-through a pixel is.\n"
                    "Pixels below the cutoff don't count; the mask keeps the alpha.",
    "Data": "Something else is stored in the alpha (roughness, height...).\n"
            "Every pixel counts and shows solid; the alpha goes into the mask unchanged.",
    "Ignore": "Pretend there is no alpha.\nEvery pixel counts, and the mask is fully solid.",
}


class ToolButton(QAbstractButton):
    """A round button with a drawn icon. ``checkable`` ones are tools that stay on."""

    def __init__(self, icon: str, tooltip: str, checkable: bool = False,
                 parent: QWidget | None = None):
        super().__init__(parent)
        self.icon_name = icon
        self.setToolTip(tooltip)
        self.setAccessibleName(tooltip.split(":")[0])
        self.setCheckable(checkable)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def sizeHint(self) -> QSize:
        d = theme.current()[1].px(34)
        return QSize(d, d)

    def enterEvent(self, event) -> None:
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event: QPaintEvent) -> None:
        pal, _m = theme.current()
        hot = self.isEnabled() and (self.underMouse() or self.isDown() or self.isChecked())
        back, ink = (pal.active, pal.active_text) if hot else (pal.button, pal.button_text)
        if not self.isEnabled():
            back, ink = pal.button_hi, pal.muted
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        d = min(self.width(), self.height())
        p.setPen(QPen(QColor(pal.accent), 2) if self.isChecked() else QPen(Qt.PenStyle.NoPen))
        p.setBrush(QColor(back))
        p.drawEllipse(QRectF(1, 1, d - 2, d - 2))
        p.scale(d, d)                            # from here on, 0..1 is the whole button
        pen = QPen(QColor(ink), 0.06)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        self._draw(p, pen)
        p.end()

    def _draw(self, p: QPainter, pen: QPen) -> None:
        def line(*pts: tuple[float, float]) -> None:
            p.drawPolyline([QPointF(x, y) for x, y in pts])
        kind = self.icon_name
        if kind in ("import", "export"):         # an arrow into / out of a tray
            line((.30, .58), (.30, .71), (.70, .71), (.70, .58))
            line((.50, .28), (.50, .56))
            if kind == "import":
                line((.39, .46), (.50, .57), (.61, .46))
            else:
                line((.39, .38), (.50, .27), (.61, .38))
        elif kind in ("undo", "redo"):           # a bent arrow
            if kind == "redo":                   # mirrored
                p.translate(1, 0)
                p.scale(-1, 1)
            line((.42, .29), (.31, .40), (.42, .51))
            path = QPainterPath(QPointF(.31, .40))
            path.lineTo(.56, .40)
            path.arcTo(QRectF(.43, .40, .27, .28), 90, -180)
            path.lineTo(.42, .68)
            p.drawPath(path)
        elif kind == "fit":                      # four corners
            for sx in (1, -1):
                for sy in (1, -1):
                    far_x, far_y = .5 - .20 * sx, .5 - .20 * sy
                    line((.5 - .08 * sx, far_y), (far_x, far_y), (far_x, .5 - .08 * sy))
        elif kind in ("columns", "rows"):        # two views, side by side or stacked
            p.drawRoundedRect(QRectF(.28, .31, .44, .38), .05, .05)
            if kind == "columns":
                line((.50, .31), (.50, .69))
            else:
                line((.28, .50), (.72, .50))
        elif kind == "box":                      # a dashed selection rectangle
            pen.setDashPattern([2.0, 2.0])
            p.setPen(pen)
            p.drawRect(QRectF(.30, .32, .40, .36))
        elif kind == "colors":                   # a palette of dots
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(pen.color())
            for row in range(3):
                for col in range(3):
                    p.drawEllipse(QPointF(.34 + .16 * col, .34 + .16 * row), .055, .055)
        elif kind == "dropper":                  # an eyedropper, its tip at the bottom left
            p.save()
            p.translate(.50, .50)
            p.rotate(45)                         # drawn upright, then tilted
            line((-.06, -.06), (-.06, .16), (0, .25), (.06, .16), (.06, -.06))      # the glass tube
            line((-.12, -.07), (.12, -.07))      # the collar
            p.setBrush(pen.color())              # the rubber bulb
            p.drawRoundedRect(QRectF(-.05, -.25, .10, .15), .05, .05)
            p.restore()
        elif kind == "similar":                  # a magic wand with sparkles
            line((.29, .71), (.54, .46))
            for x, y, r in ((.65, .35, .09), (.41, .32, .05), (.69, .60, .05)):
                line((x - r, y), (x + r, y))
                line((x, y - r), (x, y + r))


def set_slider_size(sliders: Iterable[W.LabeledSlider], small: bool) -> None:
    """Normal sliders, or short ones for where there's little room."""
    for s in sliders:
        s.slider.setMinimumWidth(55 if small else 110)


class ToolBar(QWidget):
    """The tools for all views, in groups: App | Select | Alpha.

    When they don't fit on one line, whole groups move to the next line. A
    group only breaks up if it's wider than the toolbar itself.
    """

    toolChanged = Signal(str)                    # PICK, SIMILAR or BOX
    toleranceChanged = Signal(float)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        # -- app
        self.import_button = ToolButton("import", "Open a texture or a project (Ctrl+O)")
        self.export_button = ToolButton("export", "Export (Ctrl+E)")
        self.undo_button = ToolButton("undo", "Undo (Ctrl+Z)")
        self.redo_button = ToolButton("redo", "Redo (Ctrl+Y)")
        # -- select
        self.similar_button = ToolButton(
            "similar", "Select similar: click a pixel to select every color close to it.\n"
                       "Shift+click adds more.", checkable=True)
        self.tolerance = W.LabeledSlider(
            "Similar:", 40, 1, 8, decimals=0,
            tooltip="How different a color may be and still be selected")
        self.box_button = ToolButton(
            "box", "Box select: drag a rectangle to select the colors inside it.\n"
                   "Shift+drag adds more.", checkable=True)
        self.colors_button = ToolButton("colors", "All colors: a window with every color of the image")
        self.fit_button = ToolButton("fit", "Fit the image to the view (F)")
        self.split_button = ToolButton("columns", "Split: show two views side by side, or one "
                                                  "above the other")
        # -- alpha
        self.alpha_mode = W.PillSelect(list(ALPHA_TIPS), prefix="Alpha: ", tips=ALPHA_TIPS,
                                       tooltip="What the image's alpha channel means")

        app = (self.import_button, self.export_button, self.undo_button, self.redo_button)
        self.icons = (*app, self.similar_button, self.box_button, self.colors_button,
                      self.fit_button, self.split_button)
        self.flow = W.FlowLayout(self)
        self.groups: list[W.FlowLayout] = []
        contents: tuple[tuple[QWidget, ...], ...] = (
            app,
            (self.similar_button, self.tolerance, self.box_button, self.colors_button, self.fit_button,
             self.split_button),
            (self.alpha_mode,))
        for widgets in contents:
            host = QWidget()
            group = W.FlowLayout(host)
            for w in widgets:
                group.addWidget(w)
            self.groups.append(group)
            self.flow.addWidget(host)
        self._small, self._widest = False, 0
        self.tolerance.hide()
        self.similar_button.toggled.connect(lambda on: self._toggled(self.similar_button, on))
        self.box_button.toggled.connect(lambda on: self._toggled(self.box_button, on))
        self.tolerance.moved.connect(self.toleranceChanged)

    def tool(self) -> str:
        return (SIMILAR if self.similar_button.isChecked() else
                BOX if self.box_button.isChecked() else PICK)

    def set_tool(self, tool: str) -> None:
        self.similar_button.setChecked(tool == SIMILAR)
        self.box_button.setChecked(tool == BOX)

    def _toggled(self, button: ToolButton, on: bool) -> None:
        if on:                                   # only one tool at a time
            other = self.box_button if button is self.similar_button else self.similar_button
            other.setChecked(False)
        self.tolerance.setVisible(self.similar_button.isChecked())
        self.updateGeometry()
        self.toolChanged.emit(self.tool())

    def shrink_sliders(self, width: int) -> None:
        """Use short sliders if a group wouldn't fit in ``width`` otherwise."""
        small = width < self._widest
        if small != self._small:
            self._small = small
            self._size_sliders()

    def _size_sliders(self) -> None:
        set_slider_size([self.tolerance], self._small)
        for group in self.groups:                # (Qt would notice the new sizes only later)
            group.invalidate()
            host = group.parentWidget()
            if host is not None:
                host.updateGeometry()
        self.flow.activate()

    def apply_theme(self) -> None:
        m = theme.current()[1]
        self.flow.setSpacing(m.px(20))           # between groups
        self.flow.line_gap = m.px(7)
        for group in self.groups:
            group.setSpacing(m.px(6))
            group.invalidate()
        self.tolerance.set_margins(m)
        self.alpha_mode.refresh()
        for b in self.icons:
            b.setFixedSize(m.pill_h, m.pill_h)   # as high as the pills beside them
        self._small = False
        self._size_sliders()
        self._widest = max(group.sizeHint().width() for group in self.groups)


class ViewTools:
    """Creates the tools that belong to one view. ``by_view`` says which is where."""

    def __init__(self):
        self.detail = W.LabeledSlider(
            "Detail:", 2.0, 0.1, 1.0,
            tooltip="Lower keeps more detail (grain, borders).\nHigher keeps channel colors "
                    "closer to the originals.\n1.0 balances both.")
        self.auto_button = W.pill("Auto Assign", tooltip="Sort all colors into channels again. "
                                                         "Replaces your edits (Ctrl+Z brings them back)")
        self.shift_button = W.pill("Color Shift", tooltip="Tint, hue, saturation and brightness for "
                                                          "one, several or all channels")
        self.reset_button = W.pill("Reset colors", tooltip="Back to the original colors, for the "
                                                           "selected channels or for all")
        self.cutoff = W.LabeledSlider(
            "Cutoff:", 255, 1, 8, decimals=0,
            tooltip="Pixels with less alpha than this are treated as empty: they don't count when\n"
                    "colors are sorted into channels or coverage is measured. They keep their\n"
                    "alpha in the exported mask. 0 counts every pixel.")
        self.alpha_button = W.pill("Alpha edits", tooltip="Strength, contrast and invert for the "
                                                          "image's transparency")
        self.by_view: dict[str, tuple[QWidget, ...]] = {
            "Color Map": (self.detail, self.auto_button),
            "Reconstruction": (self.shift_button, self.reset_button),
            "Alpha": (self.cutoff, self.alpha_button)}


class TabBar(QWidget):
    """The toggle tabs of the views. Any combination can be on.

    A click turns a view on or off. Dragging a tab moves it, which also moves
    its view. (The drag works like the one in channel_panel.py.)
    """

    toggled = Signal(str, bool)
    orderChanged = Signal(list)

    DRAG_START = 8                               # pixels before a press becomes a drag

    def __init__(self, tabs: dict[str, str], order: list[str], parent: QWidget | None = None):
        """``tabs``: name -> what the view shows. ``order`` may be incomplete
        or contain other names (it comes from the stored preferences)."""
        super().__init__(parent)
        known = list(dict.fromkeys(n for n in order if n in tabs))
        self.order = known + [n for n in tabs if n not in known]
        self._pressed = ""                       # the tab the mouse button went down on
        self._start = QPointF()
        self._active = self._cancelled = False   # it's a drag; it was ended with Esc
        self._place = 0                          # where the tab would land
        self.buttons: dict[str, QPushButton] = {}
        self.row = QHBoxLayout(self)
        self.row.setContentsMargins(14, 0, 0, 0)     # room for the first tab's shadow
        self.row.setSpacing(8)
        for name, what in tabs.items():
            b = QPushButton(name)
            b.setProperty("tab", True)
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setToolTip(f"{name}: {what}.\nClick to show or hide it. Several can be on at once."
                         "\nDrag to change the order of the tabs and the views.")
            b.toggled.connect(lambda on, n=name: self.toggled.emit(n, on))
            b.installEventFilter(self)
            self.buttons[name] = b
        self._fill()
        self.drop_line = QFrame(self)            # shows where a dragged tab would land
        self.drop_line.hide()

    def _fill(self) -> None:
        for name in self.order:
            self.row.removeWidget(self.buttons[name])
            self.row.addWidget(self.buttons[name])
            self.buttons[name].raise_()          # each lies on its left neighbor's shadow

    def on(self) -> list[str]:
        """The tabs that are on, from left to right."""
        return [n for n in self.order if self.buttons[n].isChecked()]

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        """Called with every event of a tab, before the tab gets it (and during
        a drag with every event of the app, to hear Esc). True means "done"."""
        kind = event.type()
        if self._active and isinstance(event, QKeyEvent) and event.key() == Qt.Key.Key_Escape:
            if kind == QEvent.Type.ShortcutOverride:
                event.accept()                   # "don't use it as the shortcut for Deselect"
            elif kind == QEvent.Type.KeyPress:
                self._stop()
                self._cancelled = True           # ignore the rest until the button is let go
            return True
        if not isinstance(event, QMouseEvent) or obj not in self.buttons.values():
            return False
        if kind == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            self._pressed = next(n for n, b in self.buttons.items() if b is obj)
            self._start, self._cancelled = event.globalPosition(), False
        elif kind == QEvent.Type.MouseMove and self._pressed:
            x = event.globalPosition().x()
            if not self._active and not self._cancelled and \
                    abs(x - self._start.x()) >= self.DRAG_START:
                self._begin()
            if self._active:
                self._show_drop(x - self.mapToGlobal(QPoint(0, 0)).x())
            return self._active or self._cancelled
        elif kind == QEvent.Type.MouseButtonRelease and self._pressed and \
                event.button() == Qt.MouseButton.LeftButton:
            name, self._pressed = self._pressed, ""
            if not self._active:
                return self._cancelled           # False: it was a click, the tab handles it
            self._stop()
            order = [n for n in self.order if n != name]
            order.insert(self._place, name)
            if order != self.order:
                self.order = order
                self._fill()
                self.orderChanged.emit(list(order))
            return True
        return False

    def _begin(self) -> None:
        self._active = True
        button = self.buttons[self._pressed]
        button.setDown(False)
        button.setCursor(Qt.CursorShape.ClosedHandCursor)
        pal, m = theme.current()
        self.drop_line.setStyleSheet(f"background: {pal.accent}; border-radius: {m.px(2)}px;")
        app = QApplication.instance()
        if app is not None:                      # to hear Esc, whatever has the focus
            app.installEventFilter(self)

    def _stop(self) -> None:
        self._active = False
        self.drop_line.hide()
        for b in self.buttons.values():
            b.setCursor(Qt.CursorShape.PointingHandCursor)
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self)

    def _show_drop(self, x: float) -> None:
        """Put the line between the two tabs the mouse is closest to."""
        others = [n for n in self.order if n != self._pressed]
        self._place = sum(self.buttons[n].geometry().center().x() < x for n in others)
        wide, gap = theme.current()[1].px(4), self.row.spacing()
        # Left of the tab that would follow (as long as the dragged one is
        # still at its old place), or at the very end.
        slot = self._place + (self._place > self.order.index(self._pressed))
        if slot < len(self.order):
            at = self.buttons[self.order[slot]].x() - (gap + wide) // 2
        else:
            at = self.width() - wide
        self.drop_line.setGeometry(at, 0, wide, self.height())
        self.drop_line.show()
        self.drop_line.raise_()


class HeadRow(QWidget):
    """The area above the views: the toolbar on the left, the tabs on the right.

    When both don't fit side by side, the toolbar gets lines of its own above
    the tabs. The tabs always touch the bottom edge, where the image area
    begins. If even they are too wide, they get smaller.
    """

    def __init__(self, toolbar: ToolBar, tabs: QWidget, parent: QWidget | None = None):
        super().__init__(parent)
        self.toolbar, self.tabs = toolbar, tabs
        toolbar.setParent(self)
        tabs.setParent(self)
        self._tab_widths = (0, 0)                # normal, narrow
        self._narrow = False

    def apply_theme(self) -> None:
        """Measure the tabs again (the text size may have changed)."""
        widths = []
        for narrow in (True, False):
            self._set_narrow(narrow)
            widths.append(self.tabs.sizeHint().width())
        self._tab_widths = (widths[1], widths[0])
        self.setMinimumWidth(widths[0])
        self.arrange()

    def _set_narrow(self, narrow: bool) -> None:
        self._narrow = narrow
        for b in self.tabs.findChildren(QPushButton):
            b.setProperty("narrow", narrow)
            W.restyle(b)
            b.updateGeometry()
        layout = self.tabs.layout()
        if layout is not None:
            layout.invalidate()

    def arrange(self) -> None:
        narrow = self._tab_widths[0] > self.width()
        if narrow != self._narrow:
            self._set_narrow(narrow)
        self.toolbar.shrink_sliders(self.width())
        gap = theme.current()[1].px(8)
        tool, tab = self.toolbar.sizeHint(), self.tabs.sizeHint()
        beside = tool.width() + 2 * gap + tab.width() <= self.width()
        tool_h = tool.height() if beside else self.toolbar.heightForWidth(self.width())
        height = tab.height() if beside else tool_h + gap + tab.height()
        if height != self.height():
            self.setFixedHeight(height)
        self.tabs.setGeometry(self.width() - tab.width(), height - tab.height(),
                              tab.width(), tab.height())
        self.toolbar.setGeometry(0, (tab.height() - tool_h) // 2 if beside else 0,
                                 tool.width() if beside else self.width(), tool_h)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.arrange()

    def event(self, event: QEvent) -> bool:
        # A child wants another size (tolerance slider shown, new text size).
        if event.type() == QEvent.Type.LayoutRequest:
            self.arrange()
        return super().event(event)
