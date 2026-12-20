"""dialogs.py - our own windows: the shared frame, messages and questions, Export.

Every window the app opens has the same look as the main one: rounded
corners, its own title bar with a round close button, and the theme's colors.
:class:`AppDialog` is that frame; the other dialogs only fill in ``body``
and ``footer``.

The one exception is the Open / Save file picker. That's Windows' own, so it
keeps Quick Access, recent folders, network drives and previews.

How a rounded window works: the dialog asks for a window without a system
frame (``FramelessWindowHint``) and with a see-through background
(``WA_TranslucentBackground``), then paints a soft shadow and a rounded
rectangle itself. The main window can't use this trick (it needs the real
Windows frame for snapping and maximizing, see titlebar.py), but dialogs
don't snap.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPoint, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QKeyEvent, QMouseEvent, QPainter, QPaintEvent
from PySide6.QtWidgets import (QDialog, QFileDialog, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QSizeGrip, QVBoxLayout, QWidget)

from ..core import IMAGE_FORMATS, ColorMaskProject
from . import theme
from . import widgets as W
from .titlebar import WindowButton


class DialogBar(QWidget):
    """Title and close button. Dragging it moves the window."""

    def __init__(self, dialog: AppDialog, title: str):
        super().__init__(dialog)
        self._dialog = dialog
        self._grab: QPoint | None = None
        self.row = QHBoxLayout(self)
        self.title = W.label(title, "dialog-title")
        self.close_button = WindowButton("close", "Close")
        self.close_button.clicked.connect(dialog.reject)
        self.row.addWidget(self.title, 1)
        self.row.addWidget(self.close_button)

    def set_icon(self, icon: QIcon) -> None:
        """Show a picture before the title."""
        size = theme.current()[1].px(28)
        picture = QLabel()
        picture.setPixmap(icon.pixmap(QSize(size, size), self.devicePixelRatioF()))
        self.row.insertWidget(0, picture)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        # Let Windows move the window (smooth, and right on mixed-DPI
        # monitors). Where that isn't possible, move it ourselves below.
        handle = self._dialog.windowHandle()
        if handle is None or not handle.startSystemMove():
            self._grab = event.globalPosition().toPoint() - self._dialog.pos()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._grab is not None:
            self._dialog.move(event.globalPosition().toPoint() - self._grab)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._grab = None


class AppDialog(QDialog):
    """A rounded window with our title bar.

    Subclasses add their content to ``self.body`` (a vertical layout) and
    their buttons to ``self.footer`` (a row along the bottom).
    """

    def __init__(self, title: str, parent: QWidget | None = None, resizable: bool = False):
        super().__init__(parent)
        self.setWindowTitle(title)               # still used by the taskbar and screen readers
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._outer = QVBoxLayout(self)
        self.bar = DialogBar(self, title)
        self.content = QWidget()
        self.body = QVBoxLayout(self.content)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.footer = QHBoxLayout()
        self._outer.addWidget(self.bar)
        self._outer.addWidget(self.content, 1)
        self._outer.addLayout(self.footer)
        self._grip = QSizeGrip(self) if resizable else None
        self.apply_theme()

    def apply_theme(self) -> None:
        """Take over the current colors and sizes (also while open)."""
        pal, m = theme.current()
        self._margin = m.px(14)                  # room around the window for its shadow
        pad = self._margin + m.px(20)
        self._outer.setContentsMargins(pad, self._margin + m.px(12), pad, self._margin + m.px(18))
        self._outer.setSpacing(m.px(14))
        self.bar.row.setContentsMargins(0, 0, 0, 0)
        self.bar.close_button.set_look(m, pal)
        self.body.setSpacing(m.px(12))
        self.footer.setSpacing(m.px(10))
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        pal, m = theme.current()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        box = QRectF(self.rect()).adjusted(self._margin, self._margin, -self._margin, -self._margin)
        radius = m.px(22)
        for i in range(self._margin, 0, -1):     # faint layers add up to a soft shadow
            p.setBrush(QColor(0, 0, 0, 5))
            p.drawRoundedRect(box.adjusted(-i, -i + 2, i, i + 2), radius + i, radius + i)
        p.setBrush(QColor(pal.window))
        p.drawRoundedRect(box, radius, radius)
        p.end()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._grip is not None:
            size = self._grip.sizeHint()
            edge = self._margin + 6
            self._grip.setGeometry(self.width() - edge - size.width(),
                                   self.height() - edge - size.height(), size.width(), size.height())
            self._grip.raise_()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Windows that stay open beside the main one pass Ctrl and +/- on to it."""
        size_key = getattr(self.parent(), "size_key", None)
        if self.isModal() or size_key is None or not size_key(event):
            super().keyPressEvent(event)

    def add_buttons(self, ok: str = "OK", cancel: str = "Cancel") -> QPushButton:
        """The usual pair at the bottom right; returns the OK button."""
        self.footer.addStretch(1)
        if cancel:
            c = W.pill(cancel)
            c.setAutoDefault(False)
            c.clicked.connect(self.reject)
            self.footer.addWidget(c)
        b = W.pill(ok)
        b.setDefault(True)                       # Enter presses it
        b.clicked.connect(self.accept)
        self.footer.addWidget(b)
        return b


# ---------------------------------------------------------------------------
# Messages and questions
# ---------------------------------------------------------------------------

class MessageDialog(AppDialog):
    """A text and one or more buttons. ``choice`` is the button picked, or ""
    when the window was closed another way."""

    def __init__(self, title: str, text: str, buttons: list[str], parent: QWidget | None = None):
        super().__init__(title, parent)
        self.choice = ""
        m = theme.current()[1]
        self.text = QLabel(text)
        self.text.setWordWrap(True)
        self.text.setMinimumWidth(m.px(380))
        self.text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.body.addWidget(self.text)
        self.footer.addStretch(1)
        for i, name in enumerate(buttons):
            b = W.pill(name)
            last = i == len(buttons) - 1
            b.setAutoDefault(last)
            b.setDefault(last)
            b.clicked.connect(lambda _c=False, n=name: self._pick(n))
            self.footer.addWidget(b)

    def _pick(self, name: str) -> None:
        self.choice = name
        self.accept()


def inform(parent: QWidget | None, title: str, text: str) -> None:
    """Show a message with an OK button."""
    MessageDialog(title, text, ["OK"], parent).exec()


def choose(parent: QWidget | None, title: str, text: str, buttons: list[str]) -> str:
    """Ask a question; return the text of the button picked ("" if closed).
    The last button is the one Enter presses."""
    dlg = MessageDialog(title, text, buttons, parent)
    dlg.exec()
    return dlg.choice


# ---------------------------------------------------------------------------
# Forms
# ---------------------------------------------------------------------------

def form_grid(rows: list[tuple[str, QWidget | QHBoxLayout]]) -> QGridLayout:
    """Labels on the left, their controls on the right, lined up."""
    m = theme.current()[1]
    grid = QGridLayout()
    grid.setHorizontalSpacing(m.px(18))
    grid.setVerticalSpacing(m.px(10))
    grid.setColumnStretch(1, 1)
    for r, (text, control) in enumerate(rows):
        grid.addWidget(W.label(text), r, 0)
        if isinstance(control, QHBoxLayout):
            grid.addLayout(control, r, 1)
        elif isinstance(control, QLineEdit):     # fields use the whole width
            grid.addWidget(control, r, 1)
        else:
            # ("absolute": left even for dropdowns, whose layout runs right to left)
            grid.addWidget(control, r, 1, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignAbsolute)
    return grid


# What can be exported: name -> (text, tooltip, the argument of ColorMaskProject.export).
EXPORT_FILES: dict[str, tuple[str, str, str]] = {
    "mask": ("Color map", "The mask to import into Unreal", "save_mask"),
    "reconstruction": ("Reconstruction", "A picture of the final look", "save_reconstruction"),
    "colors_txt": ("Color list", "The hex code of every channel, to read and paste",
                   "save_text"),
    "colors_json": ("Color data", "Everything about the channels, for scripts", "save_json"),
}


class ExportDialog(AppDialog):
    """Folder, file type, which files to write, and what to call them.

    ``names`` are the names the user chose before for this image (name ->
    file name without its ending); the others start with their default.
    """

    copyRequested = Signal()             # "Copy all color codes"

    def __init__(self, project: ColorMaskProject, folder: str, files: set[str],
                 names: dict[str, str] | None = None, parent: QWidget | None = None):
        super().__init__("Export", parent)
        m = theme.current()[1]
        self.project = project
        self.folder = QLineEdit(folder)
        self.folder.setToolTip("Where the files go")
        browse = W.pill("Browse...", tooltip="Choose the folder")
        browse.setAutoDefault(False)
        browse.clicked.connect(self._browse)
        row = QHBoxLayout()
        row.setSpacing(m.px(10))
        row.addWidget(self.folder, 1)
        row.addWidget(browse)
        self.toggles = {name: W.Toggle(text, name in files, tip)
                        for name, (text, tip, _arg) in EXPORT_FILES.items()}
        self.fmt = W.PillSelect([f.upper() for f in IMAGE_FORMATS],
                                project.settings.image_format.upper(),
                                tooltip="All types are lossless. JPG isn't offered: it blurs the hard "
                                        "edges between channels into colors the material reads wrong.")
        self.rle = W.Toggle("Compress TGA", tooltip="Smaller TGA files (RLE), still lossless")
        self.opacity = W.Toggle(
            "Write channel opacity into the mask",
            tooltip="Multiplies the mask's alpha by the opacity you gave each channel.\n"
                    "Careful: a material that uses both the mask's alpha and the A of the\n"
                    "color parameters then applies it twice.")

        # One line per file: its switch, its name, its ending.
        self.defaults = project.default_names()
        self.names: dict[str, QLineEdit] = {}
        self.endings: dict[str, QLabel] = {}
        for toggle in self.toggles.values():
            toggle.ensurePolished()              # (its real font, so its width is right)
        first = max(t.sizeHint().width() for t in self.toggles.values())
        rows: list[tuple[str, QWidget | QHBoxLayout]] = [("Folder", row)]
        for name, toggle in self.toggles.items():
            field = self.names[name] = QLineEdit((names or {}).get(name, self.defaults[name]))
            field.setToolTip("The file's name, without its ending")
            ending = self.endings[name] = W.label("")
            toggle.setFixedWidth(first)
            line = QHBoxLayout()
            line.setSpacing(m.px(10))
            line.addWidget(toggle)
            line.addWidget(field, 1)
            line.addWidget(ending)
            rows.append(("" if len(rows) > 1 else "Files", line))
        self.body.addLayout(form_grid([*rows, ("Image type", self.fmt), ("", self.rle),
                                       ("", self.opacity)]))
        self.problem = W.label("")               # why Export is off
        self.problem.setWordWrap(True)
        self.body.addWidget(self.problem)
        copy = W.pill("Copy all color codes", tooltip="Copies a list of every channel and its color")
        copy.setAutoDefault(False)
        copy.clicked.connect(self._copy)
        self._copy_button = copy
        self.footer.addWidget(copy)
        self.ok = self.add_buttons("Export")
        for signal in (*(t.toggled for t in self.toggles.values()), self.folder.textChanged,
                       *(f.textChanged for f in self.names.values()), self.fmt.currentTextChanged):
            signal.connect(lambda _v: self._sync())
        self._sync()
        self.ok.setToolTip("Write the files")
        self.resize(m.px(680), self.sizeHint().height())

    def _sync(self) -> None:
        """Only offer what makes sense for what's ticked."""
        files = self.files()
        images = bool(files & {"mask", "reconstruction"})
        W.set_available(self.fmt, images, "Only for images")
        W.set_available(self.rle, images and self.fmt.currentText() == "TGA", "Only for TGA")
        p = self.project
        W.set_available(
            self.opacity, "mask" in files and p.settings.alpha_mode == "transparency"
            and min(p.output_alpha, default=255) < 255,
            "Only with a color map" if "mask" not in files else
            "Only in Transparency mode" if p.settings.alpha_mode != "transparency" else
            "Every channel is solid. Click a channel's hex card to change its opacity")
        fmt = self.fmt.currentText().lower()
        image = IMAGE_FORMATS[fmt][0]
        for name, ending in self.endings.items():
            ending.setText({"colors_txt": ".txt", "colors_json": ".json"}.get(name, image))
            self.names[name].setEnabled(name in files)
        width = max(e.sizeHint().width() for e in self.endings.values())
        for ending in self.endings.values():     # (so the fields end at the same place)
            ending.setMinimumWidth(width)
        problem = ""
        if not files:
            problem = "Choose at least one file."
        elif not self.folder.text().strip():
            problem = "Choose a folder."
        else:
            try:
                self.paths()
            except ValueError as exc:
                problem = str(exc)
        self.problem.setText(problem)
        self.ok.setEnabled(not problem)

    def paths(self) -> dict[str, Path]:
        """The files that will be written. Raises ValueError for a bad name."""
        files = self.files()
        every = self.project.export_paths(self.folder.text().strip(), self.fmt.currentText().lower(),
                                          self.file_names(), files=files)
        return {name: path for name, path in every.items() if name in files}

    def file_names(self) -> dict[str, str]:
        return {name: field.text().strip() for name, field in self.names.items()}

    def accept(self) -> None:
        """Ask before replacing files under a name the user typed. (With the
        default names, exporting again is meant to replace the old files.)"""
        names = self.file_names()
        taken = [path.name for name, path in self.paths().items()
                 if names[name] != self.defaults[name] and path.exists()]
        if taken and choose(self, "Replace files?",
                            "Already in this folder:\n" + "\n".join(taken),
                            ["Cancel", "Replace"]) != "Replace":
            return
        super().accept()

    def _copy(self) -> None:
        self.copyRequested.emit()
        self._copy_button.setText("Copied")
        QTimer.singleShot(1500, self._copy_button, lambda: self._copy_button.setText("Copy all color codes"))

    def _browse(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Export to folder", self.folder.text())
        if path:
            self.folder.setText(path)

    def files(self) -> set[str]:
        return {name for name, t in self.toggles.items() if t.isChecked()}

    def options(self) -> dict:
        """As keyword arguments of ``ColorMaskProject.export``."""
        files = self.files()
        chosen = {arg: name in files for name, (_text, _tip, arg) in EXPORT_FILES.items()}
        return {"out_dir": self.folder.text().strip(),
                "image_format": self.fmt.currentText().lower(),
                "tga_rle": self.rle.isEnabled() and self.rle.isChecked(),
                "opacity_in_mask": self.opacity.isEnabled() and self.opacity.isChecked(),
                "names": self.file_names(), "save_project": False, **chosen}
