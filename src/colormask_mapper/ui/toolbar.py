"""toolbar.py - the round icon buttons on the same line as the view tabs.

Icons are drawn with a few lines in code instead of image files, so they're
sharp at every size and always in the theme's colors. Each icon is described
in a 0..1 square (see ``_draw``), which the button scales to its size.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPaintEvent, QPen
from PySide6.QtWidgets import QAbstractButton, QHBoxLayout, QWidget

from . import theme
from . import widgets as W

# Tools change what clicking in a view does. PICK (no tool button on) is the
# normal behavior.
PICK, SIMILAR, BOX = "pick", "similar", "box"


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
        elif kind == "box":                      # a dashed selection rectangle
            pen.setDashPattern([2.0, 2.0])
            p.setPen(pen)
            p.drawRect(QRectF(.30, .32, .40, .36))
        elif kind == "similar":                  # a magic wand with sparkles
            line((.29, .71), (.54, .46))
            for x, y, r in ((.65, .35, .09), (.41, .32, .05), (.69, .60, .05)):
                line((x - r, y), (x + r, y))
                line((x, y - r), (x, y + r))


class ToolBar(QWidget):
    """Import, Export | Select similar, Box select | Undo, Redo, Fit."""

    toolChanged = Signal(str)                    # PICK, SIMILAR or BOX
    toleranceChanged = Signal(float)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.import_button = ToolButton("import", "Import an image (Ctrl+O)")
        self.export_button = ToolButton("export", "Export (Ctrl+E)")
        self.similar_button = ToolButton(
            "similar", "Select similar: click a pixel to select every color close to it.\n"
                       "Shift+click adds more.", checkable=True)
        self.box_button = ToolButton(
            "box", "Box select: drag a rectangle to select the colors inside it.\n"
                   "Shift+drag adds more.", checkable=True)
        self.undo_button = ToolButton("undo", "Undo (Ctrl+Z)")
        self.redo_button = ToolButton("redo", "Redo (Ctrl+Y)")
        self.fit_button = ToolButton("fit", "Fit the image to the view (F)")
        self.buttons = (self.import_button, self.export_button, self.similar_button,
                        self.box_button, self.undo_button, self.redo_button, self.fit_button)
        self.tolerance = W.LabeledSlider(
            "Similar:", 40, 1, 8, decimals=0,
            tooltip="How different a color may be and still be selected")
        self.tolerance.slider.setMinimumWidth(60)      # (can shrink in a narrow window)
        self.row = QHBoxLayout(self)
        self.row.setContentsMargins(0, 0, 0, 0)
        for b in self.buttons:
            if b in (self.similar_button, self.undo_button):
                self.row.addSpacing(10)          # a wider gap starts a new group
            self.row.addWidget(b)
        self.row.addWidget(self.tolerance)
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

    def apply_theme(self) -> None:
        m = theme.current()[1]
        self.row.setSpacing(m.px(6))
        self.tolerance.set_margins(m)
        for b in self.buttons:
            b.setFixedSize(b.sizeHint())


class HeadRow(QWidget):
    """The line above the views: toolbar on the left, tabs on the right.

    When both don't fit side by side, the toolbar gets a line of its own
    above the tabs. The tabs always touch the bottom edge, where the image
    area begins.
    """

    def __init__(self, toolbar: ToolBar, tabs: QWidget, parent: QWidget | None = None):
        super().__init__(parent)
        self.toolbar, self.tabs = toolbar, tabs
        toolbar.setParent(self)
        tabs.setParent(self)

    def arrange(self) -> None:
        gap = theme.current()[1].px(8)
        tool, tab = self.toolbar.sizeHint(), self.tabs.sizeHint()
        two_lines = tool.width() + 2 * gap + tab.width() > self.width()
        height = tab.height() + (tool.height() + gap if two_lines else 0)
        if height != self.height():
            self.setFixedHeight(height)
        self.tabs.setGeometry(self.width() - tab.width(), height - tab.height(),
                              tab.width(), tab.height())
        y = 0 if two_lines else (tab.height() - tool.height()) // 2
        self.toolbar.setGeometry(0, y, min(tool.width(), self.width()), tool.height())

    def minimumSizeHint(self) -> QSize:
        return QSize(self.tabs.sizeHint().width(), self.tabs.sizeHint().height())

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.arrange()

    def event(self, event: QEvent) -> bool:
        # A child wants another size (tolerance slider shown, new text size).
        if event.type() == QEvent.Type.LayoutRequest:
            self.arrange()
        return super().event(event)
