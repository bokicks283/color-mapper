"""main_window.py - the editor window: menu pills, channel panel, viewport, status bar.

Layout (a 2-column grid, following the Figma design)::

    [File] [Edit] [Help] [Update]           [Original][Color Map][Reconstruction]
    +-------------------------+  +-------------------------------------------+
    | channel cards (scroll)  |  | (option pills)                            |
    |                         |  |                 viewport                  |
    +-------------------------+  +-------------------------------------------+
    status text

The window holds no copy of the image data. Every action calls a method of
the open :class:`~colormask_mapper.core.ColorMaskProject` and then
:meth:`MainWindow.refresh` redraws from the project, the same rule the old
tkinter editor followed: there's never a second copy that could get out of
sync.
"""

from __future__ import annotations

import threading
import webbrowser
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QCloseEvent, QKeySequence
from PySide6.QtWidgets import (QApplication, QFileDialog, QGridLayout, QHBoxLayout, QMainWindow,
                               QMenu, QMessageBox, QPushButton, QToolButton, QVBoxLayout, QWidget)

from .. import APP_NAME, __version__, updater
from ..core import ColorMaskProject, Settings
from . import widgets as W
from .preferences import Prefs, PreferencesDialog
from .theme import build_stylesheet

IMAGE_FILTER = "Images (*.png *.tga *.jpg *.jpeg *.bmp *.tif *.tiff *.webp);;All files (*.*)"
TABS = ("Original", "Color Map", "Reconstruction")


class _UpdateSignals(QObject):
    """Carries the background update check's result back to the GUI thread.

    Qt widgets may only be touched from the main (GUI) thread. A signal
    emitted from another thread is *queued*: Qt delivers it on the main
    thread, so the connected slot can safely update the window.
    """
    found = Signal(object)     # updater.UpdateInfo or None
    failed = Signal(str)


class MainWindow(QMainWindow):
    def __init__(self, prefs: Prefs | None = None, check_updates: bool = True):
        super().__init__()
        self.prefs = prefs or Prefs()
        self.project: ColorMaskProject | None = None
        self.update_info: updater.UpdateInfo | None = None
        self.setWindowTitle(f"{APP_NAME} {__version__}")
        self.resize(1440, 880)
        self.setMinimumSize(1000, 640)

        central = QWidget()
        central.setObjectName("CentralWidget")
        self.setCentralWidget(central)
        self.grid = QGridLayout(central)

        self._build_menu_pills()
        self._build_tabs()
        self._build_channel_area()
        self._build_viewport_area()
        self.status = W.label("Import an image to start (File > Import, or Ctrl+O).", "status")
        self.status.setWordWrap(True)
        self.grid.addWidget(self.status, 2, 0, 1, 2)
        self.grid.setColumnStretch(1, 1)
        self.grid.setRowStretch(1, 1)

        self.apply_preferences()

        self._update_signals = _UpdateSignals()
        self._update_signals.found.connect(self._on_update_result)
        if check_updates:
            QTimer.singleShot(1500, lambda: self.check_updates(quiet=True))

    # ------------------------------------------------------------ building --

    def _menu_pill(self, text: str, menu: QMenu | None = None) -> QToolButton | QPushButton:
        """A top-bar pill. With a menu it opens the menu on click."""
        if menu is None:
            return W.pill(text)
        b = QToolButton()
        b.setText(text)
        b.setProperty("pill", "dark")
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setMenu(menu)
        b.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        return b

    def _action(self, menu: QMenu, text: str, slot, shortcut: str | None = None) -> QAction:
        act = QAction(text, self)
        if shortcut:
            act.setShortcut(QKeySequence(shortcut))
            # Shortcuts of a QMenu only work while the menu is open; adding the
            # action to the window too makes Ctrl+O etc. work everywhere.
            self.addAction(act)
        act.triggered.connect(slot)
        menu.addAction(act)
        return act

    def _build_menu_pills(self) -> None:
        file_menu, edit_menu, help_menu = QMenu(self), QMenu(self), QMenu(self)
        self.act_open = self._action(file_menu, "Import image...", self.open_image_dialog, "Ctrl+O")
        self.act_load = self._action(file_menu, "Load project...", self.load_project_dialog)
        self.act_export = self._action(file_menu, "Export...", self.export_dialog, "Ctrl+S")
        file_menu.addSeparator()
        self._action(file_menu, "Preferences...", self.preferences_dialog, "Ctrl+,")
        file_menu.addSeparator()
        self._action(file_menu, "Exit", self.close)

        self.act_undo = self._action(edit_menu, "Undo", self.undo, "Ctrl+Z")
        self.act_auto = self._action(edit_menu, "Auto Assign", self.auto_assign)

        self._action(help_menu, "How to use", self.show_help, "F1")
        self._action(help_menu, "Check for updates", lambda: self.check_updates(quiet=False))
        self._action(help_menu, f"About {APP_NAME}", self.show_about)

        self.file_pill = self._menu_pill("File", file_menu)
        self.edit_pill = self._menu_pill("Edit", edit_menu)
        self.help_pill = self._menu_pill("Help", help_menu)
        self.update_pill = W.pill("Update", tooltip="Check for a newer version")
        self.update_pill.clicked.connect(self.on_update_clicked)
        self.menu_row = QHBoxLayout()
        for b in (self.file_pill, self.edit_pill, self.help_pill, self.update_pill):
            self.menu_row.addWidget(b)
        self.menu_row.addStretch(1)
        self.grid.addLayout(self.menu_row, 0, 0, Qt.AlignmentFlag.AlignTop)

    def _build_tabs(self) -> None:
        """Toggle tabs: any combination can be on (at least one); the
        viewport splits evenly between the ones that are on."""
        self.tab_buttons: dict[str, QPushButton] = {}
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addStretch(1)
        for name in TABS:
            b = QPushButton(name)
            b.setProperty("tab", True)
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.toggled.connect(lambda on, n=name: self._on_tab_toggled(n, on))
            self.tab_buttons[name] = b
            row.addWidget(b)
        row.addSpacing(24)
        self.tab_buttons["Original"].setChecked(True)
        self.grid.addLayout(row, 0, 1, Qt.AlignmentFlag.AlignBottom)

    def _build_channel_area(self) -> None:
        self.channel_area = QWidget()
        lay = QVBoxLayout(self.channel_area)
        lay.setContentsMargins(0, 0, 0, 0)
        self.channel_hint = W.label("Channels appear here once an image is open.", "hint")
        self.channel_hint.setWordWrap(True)
        self.channel_hint.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
        lay.addWidget(self.channel_hint, 1)
        self.grid.addWidget(self.channel_area, 1, 0)

    def _build_viewport_area(self) -> None:
        self.viewport_card = W.card("viewport")
        lay = QVBoxLayout(self.viewport_card)
        self.viewport_hint = W.label("Import an image to start.", "hint")
        self.viewport_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.viewport_hint, 1)
        self.grid.addWidget(self.viewport_card, 1, 1)

    # --------------------------------------------------------- preferences --

    def apply_preferences(self) -> None:
        """(Re)build the stylesheet from the preferences and resize things."""
        pal, m = self.prefs.palette(), self.prefs.metrics()
        self.setProperty("theme", self.prefs.theme)
        app = QApplication.instance()
        if isinstance(app, QApplication):
            app.setStyleSheet(build_stylesheet(pal, m))
        gap = m.px(24)
        self.grid.setContentsMargins(gap, m.px(18), gap, m.px(12))
        self.grid.setHorizontalSpacing(gap)
        self.grid.setVerticalSpacing(0)
        self.menu_row.setSpacing(m.px(10))
        self.channel_area.setFixedWidth(m.card_w + m.hex_w + m.gap * 3)
        W.add_shadow(self.viewport_card, m, pal.shadow)
        for b in (self.file_pill, self.edit_pill, self.help_pill, self.update_pill):
            W.add_shadow(b, m, pal.shadow)
        W.restyle(self)

    def preferences_dialog(self) -> None:
        dlg = PreferencesDialog(self.prefs, self.apply_preferences, self)
        dlg.setProperty("theme", self.prefs.theme)
        dlg.exec()

    # ------------------------------------------------------------ actions --

    def set_status(self, text: str) -> None:
        self.status.setText(text)

    def _start_dir(self) -> str:
        if self.project and self.project.source_path:
            return str(self.project.source_path.parent)
        return self.prefs.last_dir

    def open_image_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import image", self._start_dir(), IMAGE_FILTER)
        if path:
            self.open_image(path)

    def open_image(self, path: str | Path) -> None:
        try:
            project = ColorMaskProject.from_file(
                path, Settings(image_format=self.prefs.export_format))
            project.auto_group()
        except Exception as exc:   # unreadable file, unsupported format...
            QMessageBox.critical(self, APP_NAME, f"Could not open {path}:\n{exc}")
            return
        self.project = project
        self.prefs.last_dir = str(Path(path).parent)
        self.refresh()

    def load_project_dialog(self) -> None:
        if not self.project:
            QMessageBox.information(self, APP_NAME, "Import the image first, then load its project.")
            return
        path, _ = QFileDialog.getOpenFileName(self, "Load project", self._start_dir(),
                                              "ColorMask projects (*.cmproj.json);;All files (*.*)")
        if not path:
            return
        try:
            missing = self.project.apply_project(path)
        except Exception as exc:
            QMessageBox.critical(self, APP_NAME, f"Could not load the project:\n{exc}")
            return
        self.refresh()
        self.set_status(f"Project applied. {missing} colors not in the project were "
                        "matched to the nearest channel.")

    def export_dialog(self) -> None:
        if not self.project:
            return
        out = QFileDialog.getExistingDirectory(self, "Export to folder", self._start_dir())
        if not out:
            return
        try:
            paths = self.project.export(out, save_project=True, save_reconstruction=True)
        except (ValueError, OSError) as exc:
            QMessageBox.critical(self, APP_NAME, f"Export failed:\n{exc}")
            return
        self.set_status(f"Exported {len(paths)} files to {out}")

    def undo(self) -> None:
        pass

    def auto_assign(self) -> None:
        if self.project:
            self.project.auto_group()
            self.refresh()

    def refresh(self) -> None:
        """Redraw everything from the project."""
        p = self.project
        if p is None:
            return
        name = p.source_path.name if p.source_path else "image"
        self.set_status(f"{name}  {p.width}x{p.height}, {len(p.colors)} colors, "
                        f"{p.num_groups} channels.  {p.fidelity_text()}")

    def _on_tab_toggled(self, name: str, on: bool) -> None:
        if not on and not any(b.isChecked() for b in self.tab_buttons.values()):
            # At least one view stays on: undo the click that turned off the last one.
            b = self.tab_buttons[name]
            b.blockSignals(True)
            b.setChecked(True)
            b.blockSignals(False)

    # ------------------------------------------------------------- help ----

    def show_help(self) -> None:
        QMessageBox.information(self, "How to use", HELP_TEXT)

    def show_about(self) -> None:
        QMessageBox.about(self, f"About {APP_NAME}",
                          f"{APP_NAME} {__version__}\n\nConverts textures into 8-color RGBCMYWK "
                          "material-ID masks for Unreal Engine.\n\nFonts: Roboto and Reem Kufi "
                          "(SIL Open Font License). GUI: Qt for Python (LGPL).")

    # ----------------------------------------------------------- updates ---

    def check_updates(self, quiet: bool) -> None:
        """Ask GitHub for a newer release on a background thread.

        ``quiet``: the automatic check at startup only highlights the Update
        pill; a check the user asked for also reports "up to date" or errors.
        """
        def work():
            try:
                self._update_signals.found.emit((updater.check_for_update(), quiet))
            except Exception as exc:
                if not quiet:
                    self._update_signals.found.emit((exc, quiet))
        threading.Thread(target=work, daemon=True).start()

    def _on_update_result(self, payload) -> None:
        info, quiet = payload
        if isinstance(info, Exception):
            QMessageBox.warning(self, APP_NAME, f"Could not check for updates:\n{info}")
            return
        self.update_info = info
        self.update_pill.setProperty("attention", info is not None)
        W.restyle(self.update_pill)
        if info is not None:
            self.update_pill.setToolTip(f"Version {info.latest_version} is available")
            if not quiet:
                self.on_update_clicked()
        elif not quiet:
            QMessageBox.information(self, APP_NAME, f"You're up to date ({__version__}).")

    def on_update_clicked(self) -> None:
        if self.update_info is None:
            self.check_updates(quiet=False)
            return
        answer = QMessageBox.question(
            self, APP_NAME, f"Version {self.update_info.latest_version} is available "
                            f"(you have {__version__}).\n\nOpen the download page?")
        if answer == QMessageBox.StandardButton.Yes:
            webbrowser.open(self.update_info.url)

    def closeEvent(self, event: QCloseEvent) -> None:
        super().closeEvent(event)


HELP_TEXT = """\
1. File > Import an image (PNG, TGA, JPG, BMP, TIFF...).
   Its colors are sorted into up to 8 channels automatically.

2. Adjust the channels on the left:
   - Merge Channel / Split Channel
   - Click a color swatch to move that color to another channel.
   - Click a channel's letter badge to change which mask color it uses.

3. File > Export (Ctrl+S). Import the _mask image into Unreal and paste
   each hex from _colors.txt into its material parameter.

Viewport: mouse wheel zooms, middle-drag or Shift+drag pans.
Ctrl+Z undoes."""
