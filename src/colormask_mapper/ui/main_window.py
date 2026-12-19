"""main_window.py - the editor window: menu pills, channel panel, viewport, status bar.

Layout, top to bottom (following the Figma design)::

    File  Edit  Help  Update                     (title bar)        (-) (o) (x)
    +- sidebar ---------------+  +- viewport container ----------------------+
    | channel cards (scroll)  |  |     [Original][Color Map][Reconstruction] |
    |                         |<>| +---------------------------------------+ |
    |                         |  | | (option pills)   image(s)             | |
    +-------------------------+  +-------------------------------------------+
    status bar

The ``<>`` is a splitter: dragging it resizes the sidebar.

The window holds no copy of the image data. Every action calls a method of
the open :class:`~colormask_mapper.core.ColorMaskProject` and then
:meth:`MainWindow.refresh` redraws from the project, the same rule the old
tkinter editor followed: there's never a second copy that could get out of
sync. (In the code a channel is still called a "group": that's the name the
project files use, so old projects keep loading.)

Threads
-------
Slow work runs on worker threads (workers.py):

- ``self.jobs``: opening, Auto Assign and export. These change or read the
  whole project, so the controls are disabled while one runs.
- ``self.renders``: turning the project into the viewport images. A render
  only gets *copies* of the small arrays it needs (labels, colors), never
  the project itself, so the user can keep editing while it runs; if
  something changed meanwhile, it simply renders again.
"""

from __future__ import annotations

import threading
import webbrowser
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtGui import (QAction, QCloseEvent, QGuiApplication, QKeySequence, QResizeEvent,
                           QShowEvent)
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QFileDialog, QFormLayout, QFrame, QHBoxLayout, QLineEdit,
                               QMainWindow, QMenu, QMessageBox, QPushButton, QSpinBox, QToolButton,
                               QVBoxLayout, QWidget)

from .. import APP_NAME, __version__, palette, updater
from ..core import IMAGE_FORMATS, MAX_GROUPS, ColorMaskProject, Settings
from . import widgets as W
from .channel_panel import ChannelPanel
from .preferences import Prefs, PreferencesDialog
from .theme import build_stylesheet
from .titlebar import TitleBar, native_frame_for
from .viewport import ViewportArea, array_to_qimage
from .workers import JobRunner

IMAGE_FILTER = "Images (*.png *.tga *.jpg *.jpeg *.bmp *.tif *.tiff *.webp);;All files (*.*)"
TABS = ("Original", "Color Map", "Reconstruction")
UNDO_LIMIT = 50


# ---------------------------------------------------------------------------
# Rendering (runs on a worker thread)
# ---------------------------------------------------------------------------

@dataclass
class RenderInput:
    """Everything a render needs, copied so the project can change meanwhile."""
    rgba: np.ndarray            # the original pixels (never modified by the project)
    inverse: np.ndarray         # pixel -> color index (never modified either)
    labels: np.ndarray          # color -> channel (a copy)
    mask_lut: np.ndarray        # channel -> mask corner color
    recon_lut: np.ndarray       # channel -> output color
    ignore_alpha: bool
    selected: int | None
    views: tuple[str, ...]
    generation: int


def render_views(r: RenderInput) -> dict:
    """Build a QImage for each requested view (+ the selection dimming overlay).

    QImage (unlike QPixmap) may be created on any thread, so all the heavy
    per-pixel work happens here, off the GUI thread.
    """
    h, w = r.rgba.shape[:2]
    alpha = np.full((h, w), 255, np.uint8) if r.ignore_alpha else r.rgba[..., 3]
    out: dict = {"generation": r.generation}

    def recolor(lut: np.ndarray) -> np.ndarray:
        img = np.empty((h, w, 4), dtype=np.uint8)
        img[..., :3] = lut[r.labels][r.inverse].reshape(h, w, 3)
        img[..., 3] = alpha
        return img

    if "Original" in r.views:
        if r.ignore_alpha:
            img = r.rgba.copy()
            img[..., 3] = 255
            out["Original"] = array_to_qimage(img)
        else:
            out["Original"] = array_to_qimage(r.rgba)
    if "Color Map" in r.views:
        out["Color Map"] = array_to_qimage(recolor(r.mask_lut))
    if "Reconstruction" in r.views:
        out["Reconstruction"] = array_to_qimage(recolor(r.recon_lut))
    if r.selected is not None:
        others = (r.labels[r.inverse] != r.selected).reshape(h, w)
        dim = np.zeros((h, w, 4), dtype=np.uint8)
        dim[..., 3] = np.where(others, 170, 0)        # darken everything else
        out["overlay"] = array_to_qimage(dim)
    return out


# ---------------------------------------------------------------------------
# Small dialogs
# ---------------------------------------------------------------------------

class ExportDialog(QDialog):
    """Folder, file type, and the optional extras for File > Export."""

    def __init__(self, folder: str, fmt: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("Export")
        self.folder = QLineEdit(folder)
        browse = W.pill("Browse...")
        browse.clicked.connect(self._browse)
        folder_row = QHBoxLayout()
        folder_row.addWidget(self.folder, 1)
        folder_row.addWidget(browse)
        self.fmt = QComboBox()
        self.fmt.addItems([f.upper() for f in IMAGE_FORMATS])
        self.fmt.setCurrentText(fmt.upper())
        self.fmt.setToolTip("All types are lossless. JPG isn't offered: it blurs the hard "
                            "edges between channels into colors the material reads wrong.")
        self.rle = QCheckBox("Compress TGA (RLE, still lossless)")
        self.recon = QCheckBox("Also save the reconstruction preview")
        self.recon.setChecked(True)
        self.fmt.currentTextChanged.connect(lambda t: self.rle.setEnabled(t == "TGA"))
        self.rle.setEnabled(fmt == "tga")
        form = QFormLayout()
        form.addRow("Folder", folder_row)
        form.addRow("Image type", self.fmt)
        form.addRow("", self.rle)
        form.addRow("", self.recon)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok |
                                   QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Export")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(buttons)
        self.resize(560, self.sizeHint().height())

    def _browse(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Export to folder", self.folder.text())
        if path:
            self.folder.setText(path)

    def values(self) -> tuple[str, str, bool, bool]:
        return (self.folder.text().strip(), self.fmt.currentText().lower(),
                self.rle.isChecked(), self.recon.isChecked())


class _UpdateSignals(QObject):
    """Carries the background update check's result back to the GUI thread.

    Qt widgets may only be touched from the main (GUI) thread. A signal
    emitted from another thread is *queued*: Qt delivers it on the main
    thread, so the connected slot can safely update the window.
    """
    found = Signal(object)     # (updater.UpdateInfo | None | Exception, quiet)


# ---------------------------------------------------------------------------
# The window
# ---------------------------------------------------------------------------

class MainWindow(QMainWindow):
    def __init__(self, prefs: Prefs | None = None, check_updates: bool = True):
        super().__init__()
        self.prefs = prefs or Prefs()
        self.project: ColorMaskProject | None = None
        self.selected: int | None = None
        self.undo_stack: list = []
        self.update_info: updater.UpdateInfo | None = None
        self.jobs = JobRunner(self)
        self.renders = JobRunner(self)
        self._generation = 0           # bumped on every change; stale renders are dropped
        self._render_again = False
        self.jobs.busyChanged.connect(self._on_busy)

        self.setWindowTitle(f"{APP_NAME} {__version__}")
        self.resize(1440, 880)
        self.setMinimumSize(1000, 640)
        central = QWidget()
        central.setObjectName("CentralWidget")
        self.setCentralWidget(central)
        self.root = QVBoxLayout(central)
        self.root.setContentsMargins(0, 0, 0, 0)
        self.root.setSpacing(0)

        pal, m = self.prefs.palette(), self.prefs.metrics()
        self._build_menu_pills()
        self.channels = ChannelPanel(m, pal)
        self._build_body()
        self._build_pane_options()
        self._build_status_bar()
        self._connect_channel_panel()

        self.native_frame = native_frame_for(self, self.title_bar)
        self.apply_preferences()
        self._apply_tabs()
        self.refresh()

        self._update_signals = _UpdateSignals()
        self._update_signals.found.connect(self._on_update_result)
        if check_updates:
            QTimer.singleShot(1500, lambda: self.check_updates(quiet=True))

    # ------------------------------------------------------------ building --

    def _menu_pill(self, text: str, menu: QMenu) -> QToolButton:
        """A top-bar pill that opens ``menu`` on click."""
        b = QToolButton()
        b.setText(text)
        b.setProperty("pill", "flat")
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
        self.act_auto = self._action(edit_menu, "Auto Assign", lambda: self.auto_assign())
        edit_menu.addSeparator()
        self.act_fit = self._action(edit_menu, "Fit image to view", self.fit_views, "F")

        self._action(help_menu, "How to use", self.show_help, "F1")
        self._action(help_menu, "Check for updates", lambda: self.check_updates(quiet=False))
        self._action(help_menu, f"About {APP_NAME}", self.show_about)

        self.file_pill = self._menu_pill("File", file_menu)
        self.edit_pill = self._menu_pill("Edit", edit_menu)
        self.help_pill = self._menu_pill("Help", help_menu)
        self.update_pill = W.pill("Update", tooltip="Check for a newer version", kind="flat")
        self.update_pill.clicked.connect(self.on_update_clicked)
        self.title_bar = TitleBar(self, [self.file_pill, self.edit_pill, self.help_pill,
                                         self.update_pill])
        self.root.addWidget(self.title_bar)

    def _build_body(self) -> None:
        """The sidebar and the viewport container, with a splitter between."""
        self.sidebar = W.card("panel")
        self.side_col = QVBoxLayout(self.sidebar)
        self.side_col.addWidget(self.channels)
        self.sidebar_corners = W.CornerOverlay(self.sidebar)

        self.view_card = W.card("panel")
        self.view_col = QVBoxLayout(self.view_card)
        self.view_col.setSpacing(0)
        self.view_col.addLayout(self._build_tabs())
        self.viewport = ViewportArea(list(TABS))
        self.view_col.addWidget(self.viewport, 1)

        self.splitter = W.GripSplitter()
        self.splitter.addWidget(self.sidebar)
        self.splitter.addWidget(self.view_card)
        self.splitter.setStretchFactor(0, 0)     # a bigger window grows the viewport,
        self.splitter.setStretchFactor(1, 1)     # not the sidebar
        self.splitter.splitterMoved.connect(self._on_sidebar_dragged)
        self.body = QVBoxLayout()
        self.body.addWidget(self.splitter)
        self.root.addLayout(self.body, 1)

    def _build_status_bar(self) -> None:
        """A bar along the window's bottom edge. The text is centered
        vertically, and the bar grows if a long message wraps."""
        self.status_bar = QFrame()
        self.status_bar.setProperty("bar", "status")
        self.status_row = QHBoxLayout(self.status_bar)
        self.status = W.label("", "status")
        self.status.setWordWrap(True)
        self.status_row.addWidget(self.status)
        self.root.addWidget(self.status_bar)

    def _on_sidebar_dragged(self, _pos: int, _index: int) -> None:
        self.prefs.sidebar_width = self.sidebar.width()

    def _limit_sidebar(self) -> None:
        """Between "a row just fits" and about half the window."""
        least = self.channels.needed_width()
        self.sidebar.setMinimumWidth(least)
        self.sidebar.setMaximumWidth(max(least, self.width() // 2))

    def _restore_sidebar(self) -> None:
        self._limit_sidebar()
        want = max(self.sidebar.minimumWidth(),
                   min(self.sidebar.maximumWidth(), self.prefs.sidebar_width))
        self.splitter.setSizes([want, max(1, self.splitter.width() - want)])

    def nativeEvent(self, eventType, message):
        """Windows messages; the custom title bar answers a few (titlebar.py)."""
        frame = getattr(self, "native_frame", None)      # None while still being built
        answer = frame.handle(int(message)) if frame is not None else None
        return answer if answer is not None else (False, 0)

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            self.title_bar.sync_state()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._limit_sidebar()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self._restore_sidebar()             # only now is the real window width known

    def _build_tabs(self) -> QHBoxLayout:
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
            b.setToolTip(f"Show or hide the {name} view (several can be on: the view splits)")
            b.toggled.connect(lambda on, n=name: self._on_tab_toggled(n, on))
            self.tab_buttons[name] = b
            row.addWidget(b)
        self.tab_buttons["Original"].setChecked(True)
        return row

    def _build_pane_options(self) -> None:
        """The option pills floating at the top-left of each view."""
        panes = self.viewport.panes
        self.ignore_alpha_buttons: list[QPushButton] = []

        def ignore_alpha_pill() -> QPushButton:
            b = W.pill("Ignore Alpha", checkable=True,
                       tooltip="Treat every pixel as opaque (and export a fully opaque mask)")
            b.toggled.connect(self._on_ignore_alpha)
            self.ignore_alpha_buttons.append(b)
            return b

        # Original: Import, Ignore Alpha, alpha cutoff.
        imp = W.pill("Import", tooltip="Open an image (Ctrl+O)")
        imp.clicked.connect(self.open_image_dialog)
        panes["Original"].add_option(imp)
        panes["Original"].add_option(ignore_alpha_pill())
        self.alpha_group = W.PillGroup("Alpha cutoff:")
        self.alpha_spin = QSpinBox()
        self.alpha_spin.setRange(0, 255)
        self.alpha_spin.setValue(8)
        self.alpha_spin.setToolTip("Pixels with alpha below this are treated as transparent: "
                                   "ignored when assigning, and their alpha is kept in the mask")
        self.alpha_spin.editingFinished.connect(self._on_alpha_cutoff)
        self.alpha_group.row.addWidget(self.alpha_spin)
        panes["Original"].add_option(self.alpha_group)

        # Color Map: Channels stepper, Detail slider, Auto Assign, Ignore Alpha.
        self.k_stepper = W.Stepper("Channels:", 1, MAX_GROUPS, 8,
                                   tooltip="How many channels Auto Assign creates")
        self.k_stepper.valueChanged.connect(lambda k: self.auto_assign(k=k))
        self.detail = W.LabeledSlider(
            "Detail:", 2.0, 0.1, 1.0,
            tooltip="Lower keeps more detail (grain, borders); higher keeps channel colors "
                    "closer to the originals. 1.0 balances both.")
        self.detail.committed.connect(lambda v: self.auto_assign(detail=v))
        auto = W.pill("Auto Assign", tooltip="Re-sort all colors into channels (undo with Ctrl+Z)")
        auto.clicked.connect(lambda: self.auto_assign())
        for w in (self.k_stepper, self.detail, auto, ignore_alpha_pill()):
            panes["Color Map"].add_option(w)

        # Reconstruction: Export.
        exp = W.pill("Export", tooltip="Write the mask and the colors (Ctrl+S)")
        exp.clicked.connect(self.export_dialog)
        panes["Reconstruction"].add_option(exp)
        self.option_widgets = [imp, self.alpha_group, self.k_stepper, self.detail, auto, exp,
                               *self.ignore_alpha_buttons]

        for pane in panes.values():
            pane.view.pixelClicked.connect(self._on_pixel_clicked)

    def _connect_channel_panel(self) -> None:
        c = self.channels
        c.selectRequested.connect(self.select)
        c.slotRequested.connect(lambda g, s: self._edit("set_slot", g, s))
        c.mergeRequested.connect(self._merge)
        c.splitRequested.connect(self._split)
        c.moveColorRequested.connect(self._move_color)
        c.hexClicked.connect(self._on_hex_clicked)
        c.resetColorRequested.connect(self._reset_color)

    # --------------------------------------------------------- preferences --

    def apply_preferences(self) -> None:
        """(Re)build the stylesheet from the preferences and resize things."""
        pal, m = self.prefs.palette(), self.prefs.metrics()
        self.setProperty("theme", self.prefs.theme)
        app = QApplication.instance()
        if isinstance(app, QApplication):
            app.setStyleSheet(build_stylesheet(pal, m))
        gap = m.px(24)
        self.body.setContentsMargins(gap, m.px(18), gap, m.px(20))
        self.splitter.setHandleWidth(m.px(22))
        pad = m.px(17)
        self.view_col.setContentsMargins(pad, pad, pad, pad)
        self.status_row.setContentsMargins(gap, m.px(4), gap, m.px(4))
        self.status_bar.setMinimumHeight(m.status_h)
        self.side_col.setContentsMargins(0, 0, m.px(5), 0)    # scrollbar clear of the edge
        self.sidebar_corners.set_look(pal.window, m)
        self.viewport.apply_metrics(m, pal)
        for g in (self.alpha_group, self.k_stepper, self.detail):
            g.set_margins(m)
        self.title_bar.apply_theme(m, pal)
        self.channels.apply_theme(m, pal)
        self._restore_sidebar()
        W.restyle(self)

    def preferences_dialog(self) -> None:
        dlg = PreferencesDialog(self.prefs, self.apply_preferences, self)
        dlg.setProperty("theme", self.prefs.theme)
        dlg.exec()

    # ------------------------------------------------------------- status --

    def set_status(self, text: str) -> None:
        self.status.setText(text)

    def _project_status(self) -> str:
        p = self.project
        if p is None:
            return "Import an image to start (File > Import image, or Ctrl+O)."
        name = p.source_path.name if p.source_path else "image"
        return (f"{name}   {p.width}\u00d7{p.height}, {len(p.colors):,} colors, "
                f"{p.num_groups} channels   |   {p.fidelity_text()}")

    def _on_busy(self, busy: bool) -> None:
        """While a job changes the project, nothing else may: disable controls."""
        for w in (self.channels, *self.option_widgets):
            w.setEnabled(not busy)
        for act in (self.act_open, self.act_load, self.act_export, self.act_undo, self.act_auto):
            act.setEnabled(not busy)
        if busy:
            QGuiApplication.setOverrideCursor(Qt.CursorShape.BusyCursor)
            self.set_status(self.jobs.label)
        else:
            QGuiApplication.restoreOverrideCursor()

    def _job_failed(self, what: str):
        def handler(exc: Exception) -> None:
            QMessageBox.critical(self, APP_NAME, f"{what} failed:\n{exc}")
            self.set_status(self._project_status())
        return handler

    # ------------------------------------------------------------ refresh --

    def refresh(self, rebuild_panel: bool = True) -> None:
        """Redraw everything from the project."""
        p = self.project
        if rebuild_panel:
            self.channels.show_project(p, self.selected)
        else:
            self.channels.set_selected(self.selected)
        has = p is not None
        for name in ("Color Map", "Reconstruction"):
            self.viewport.panes[name].options.setVisible(has)
        self.act_export.setEnabled(has)
        self.act_undo.setEnabled(has and bool(self.undo_stack))
        if p is not None:
            s = p.settings
            for b in self.ignore_alpha_buttons:
                b.blockSignals(True)
                b.setChecked(s.ignore_alpha)
                b.blockSignals(False)
            self.alpha_spin.blockSignals(True)
            self.alpha_spin.setValue(s.alpha_threshold)
            self.alpha_spin.blockSignals(False)
            self.alpha_group.setVisible(not s.ignore_alpha)
            self.k_stepper.setValue(s.k)
            self.detail.setValue(s.detail_balance)
        for pane in self.viewport.panes.values():
            pane.set_hint("" if has else "Import an image to start.")
        self.viewport.panes["Original"].options.adjustSize()
        self.set_status(self._project_status())
        self.request_render()

    def _render_input(self) -> RenderInput | None:
        p = self.project
        if p is None:
            return None
        recon = getattr(p, "output_rgb", p.representative_rgb)
        return RenderInput(
            rgba=p.rgba, inverse=p.inverse, labels=p.labels.copy(),
            mask_lut=np.array([palette.SLOT_RGB[s] for s in p.group_slot], dtype=np.uint8),
            recon_lut=np.array([recon(g) for g in range(p.num_groups)], dtype=np.uint8),
            ignore_alpha=p.settings.ignore_alpha, selected=self.selected,
            views=tuple(self.viewport.visible_names()), generation=self._generation)

    def request_render(self) -> None:
        """Render the visible views in the background (latest request wins)."""
        self._generation += 1
        if self.project is None:
            for pane in self.viewport.panes.values():
                pane.view.set_image(None)
            return
        if self.renders.busy:
            self._render_again = True       # render once more when this one ends
            return
        inp = self._render_input()
        if inp is None:
            return
        self.renders.run(lambda: render_views(inp), self._show_render,
                         self._job_failed("Drawing the image"), "Drawing...")

    def _show_render(self, result: dict) -> None:
        if self._render_again or result["generation"] != self._generation:
            self._render_again = False
            self._generation -= 1           # request_render bumps it again
            self.request_render()
            return
        overlay = result.get("overlay")
        for name, pane in self.viewport.panes.items():
            if name in result:
                if not pane.view.set_image(result[name]):
                    pane.set_hint("This image is too large for the graphics driver to show "
                                  "(it can still be processed and exported).")
                pane.view.set_overlay(overlay)
        # A newly shown pane joins the others' zoom and position.
        for name in self.viewport.visible_names():
            self.viewport.sync.match(self.viewport.panes[name].view)
            break

    def fit_views(self) -> None:
        for name in self.viewport.visible_names():
            self.viewport.panes[name].view.fit()

    def _apply_tabs(self) -> None:
        names = [n for n, b in self.tab_buttons.items() if b.isChecked()]
        self.viewport.set_visible_panes(names)

    def _on_tab_toggled(self, name: str, on: bool) -> None:
        if not on and not any(b.isChecked() for b in self.tab_buttons.values()):
            # At least one view stays on: undo the click that turned off the last one.
            b = self.tab_buttons[name]
            b.blockSignals(True)
            b.setChecked(True)
            b.blockSignals(False)
            return
        if not hasattr(self, "viewport"):
            return                          # still building the window
        self._apply_tabs()
        if on:
            self.request_render()

    # -------------------------------------------------------- open / save --

    def _start_dir(self) -> str:
        if self.project and self.project.source_path:
            return str(self.project.source_path.parent)
        return self.prefs.last_dir

    def open_image_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import image", self._start_dir(), IMAGE_FILTER)
        if path:
            self.open_image(path)

    def open_image(self, path: str | Path) -> None:
        """Load and auto-assign on a worker thread (big images take seconds)."""
        settings = Settings(image_format=self.prefs.export_format)
        if self.project is not None:          # keep the user's alpha/channel choices
            s = self.project.settings
            settings = Settings(k=s.k, alpha_threshold=s.alpha_threshold,
                                ignore_alpha=s.ignore_alpha, detail_balance=s.detail_balance,
                                image_format=s.image_format)

        def work() -> ColorMaskProject:
            project = ColorMaskProject.from_file(path, settings)
            project.auto_group()
            project.fidelity_report()          # computes and caches the slow part here
            return project

        def done(project: ColorMaskProject) -> None:
            self.project = project
            self.selected = None
            self.undo_stack = []
            self.prefs.last_dir = str(Path(path).parent)
            for pane in self.viewport.panes.values():
                pane.view.set_image(None)       # the next image fits itself to the view
            self.refresh()

        self.jobs.run(work, done, self._job_failed(f"Opening {Path(path).name}"),
                      f"Opening {Path(path).name}...")

    def load_project_dialog(self) -> None:
        if not self.project:
            QMessageBox.information(self, APP_NAME, "Import the image first, then load its project.")
            return
        path, _ = QFileDialog.getOpenFileName(self, "Load project", self._start_dir(),
                                              "ColorMask projects (*.cmproj.json);;All files (*.*)")
        if not path:
            return
        self._push_undo()
        try:
            missing = self.project.apply_project(path)
        except Exception as exc:
            self.undo_stack.pop()
            QMessageBox.critical(self, APP_NAME, f"Could not load the project:\n{exc}")
            return
        self.selected = None
        self.refresh()
        self.set_status(f"Project applied. {missing} colors not in the project were "
                        "matched to the nearest channel.   |   " + self.project.fidelity_text())

    def export_dialog(self) -> None:
        p = self.project
        if p is None:
            return
        dlg = ExportDialog(self._start_dir(), p.settings.image_format, self)
        dlg.setProperty("theme", self.prefs.theme)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        folder, fmt, rle, recon = dlg.values()
        if not folder:
            return
        self.jobs.run(
            lambda: p.export(folder, save_project=True, save_reconstruction=recon,
                             image_format=fmt, tga_rle=rle),
            lambda paths: self._exported(folder, paths),
            self._job_failed("Export"), "Exporting...")

    def _exported(self, folder: str, paths: dict) -> None:
        names = ", ".join(p.name for p in paths.values())
        self.set_status(f"Exported to {folder}: {names}.   Paste the hex values from "
                        f"{paths['colors_txt'].name} into the material.")

    # -------------------------------------------------------------- edits --

    def _push_undo(self) -> None:
        if self.project is not None:
            self.undo_stack.append(self.project.snapshot())
            del self.undo_stack[:-UNDO_LIMIT]

    def _edit(self, method: str, *args) -> bool:
        """Run a project edit with undo; show problems in the status bar."""
        p = self.project
        if p is None or self.jobs.busy:
            return False
        self._push_undo()
        try:
            getattr(p, method)(*args)
        except ValueError as exc:            # e.g. "all 8 channels are in use"
            self.undo_stack.pop()
            self.set_status(str(exc))
            return False
        self.refresh()
        return True

    def _merge(self, src: int, dst: int) -> None:
        # After the merge, channel numbers above src shift down by one.
        target = dst - 1 if dst > src else dst
        if self._edit("merge_groups", src, dst):
            self.select(target)

    def _split(self, g: int) -> None:
        if self._edit("split_group", g):
            self.select(g)

    def _move_color(self, color_index: int, dst: int) -> None:
        if dst < 0:
            if self._edit("new_group_from_colors", [color_index]) and self.project:
                self.select(int(self.project.labels[color_index]))
        else:
            self._edit("move_color", color_index, dst)

    def undo(self) -> None:
        if self.project is None or not self.undo_stack or self.jobs.busy:
            return
        self.project.restore(self.undo_stack.pop())
        if self.selected is not None and self.selected >= self.project.num_groups:
            self.selected = None
        self.refresh()

    def auto_assign(self, k: int | None = None, detail: float | None = None) -> None:
        p = self.project
        if p is None:
            return
        self._push_undo()
        self.selected = None

        def work() -> None:
            p.auto_group(k=k, detail_balance=detail)
            p.fidelity_report()

        def failed(exc: Exception) -> None:
            self.undo_stack.pop()
            self._job_failed("Auto Assign")(exc)
            self.refresh()

        if not self.jobs.run(work, lambda _r: self.refresh(), failed, "Assigning channels..."):
            self.undo_stack.pop()

    def _on_ignore_alpha(self, on: bool) -> None:
        if self.project is None:
            return
        self.project.set_alpha_options(ignore_alpha=on)
        self.refresh()

    def _on_alpha_cutoff(self) -> None:
        p = self.project
        if p is None or p.settings.alpha_threshold == self.alpha_spin.value():
            return
        p.set_alpha_options(alpha_threshold=self.alpha_spin.value())
        self.refresh()

    # ---------------------------------------------------------- selection --

    def select(self, g: int | None) -> None:
        if self.project is None or (g is not None and not 0 <= g < self.project.num_groups):
            g = None
        self.selected = None if g == self.selected else g
        self.refresh(rebuild_panel=False)

    def _on_pixel_clicked(self, x: int, y: int) -> None:
        if self.project is not None:
            g = self.project.group_at_pixel(x, y)
            self.selected = None             # clicking always selects (never toggles off)
            self.select(g)

    # ------------------------------------------------------ channel colors --

    def _on_hex_clicked(self, g: int, modifiers) -> None:
        p = self.project
        if p is None:
            return
        out = getattr(p, "output_rgb", p.representative_rgb)
        hex_code = palette.rgb_to_hex(out(g))
        if modifiers & Qt.KeyboardModifier.ShiftModifier:
            QGuiApplication.clipboard().setText(hex_code)
            self.set_status(f"Copied {hex_code} ({palette.SLOT_PARAM[p.group_slot[g]]}) "
                            "to the clipboard.")
        else:
            self.edit_channel_color(g)

    def edit_channel_color(self, g: int) -> None:
        """Pick a new output color for a channel (implemented with color editing)."""
        self.set_status("Shift+click a color to copy its hex.")

    def _reset_color(self, g: int) -> None:
        pass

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
        self.channels.preview.hide()
        self.jobs.wait(30_000)                # let a running export finish writing
        self.renders.wait(30_000)
        super().closeEvent(event)


HELP_TEXT = """\
1. File > Import image (PNG, TGA, JPG, BMP, TIFF...). Its colors are sorted
   into up to 8 channels automatically.

2. Adjust the channels on the left:
   - Merge Channel / Split Channel.
   - Hover a color swatch to see it bigger; click it to move that color to
     another channel.
   - Click a channel's letter badge to change which mask color it uses.
   - Shift+click the hex card to copy the hex code.

3. The tabs at the top right show the Original, the Color Map (the mask) and
   the Reconstruction (the final look). Turn on several to compare them side
   by side. Click a pixel to select its channel.

4. File > Export (Ctrl+S). Import the _mask image into Unreal and paste each
   hex from _colors.txt into its material parameter.

Viewport: mouse wheel zooms, middle-drag or Shift+drag pans, F fits.
Ctrl+Z undoes."""
