"""main_window.py - the editor window: title bar, channel panel, toolbar, views, status bar.

Layout, top to bottom (following the Figma design)::

    File  Edit  Help  Update                                        (-) (o) (x)
    +- sidebar ---------------+  toolbar  [Original][Color Map][Reconstruction][Alpha]
    | channel cards (scroll)  |<>+-------------------------------------------+
    |                         |  | (a view's own tools)                      |
    |                         |  |                 image(s)                  |
    +-------------------------+  +-------------------------------------------+
    status bar

The ``<>`` is a splitter: dragging it resizes the sidebar.

The window holds no copy of the image data. Every action calls a method of
the open :class:`~color_mapper.core.ColorMapProject` and then
:meth:`MainWindow.refresh` redraws from the project, the same rule the old
tkinter editor followed: there's never a second copy that could get out of
sync. (In the code a channel is still called a "group": that's the name the
project files use, so old projects keep loading.)

Threads
-------
Slow work runs on worker threads (workers.py):

- ``self.jobs``: opening, Auto Assign and export. These change or read the
  whole project, so the controls are disabled while one runs.
- ``self.renders`` (the viewport images), ``self.overlays`` (the darkening
  around a selection) and ``self.stats`` (the "detail kept" numbers). These
  only get *copies* of the small arrays they need (labels, colors), so the
  user can keep editing while they run; if something changed meanwhile,
  they simply run again.
"""

from __future__ import annotations

import threading
import webbrowser
from collections.abc import Callable, Iterable
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
from PySide6.QtCore import QEvent, QObject, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import (QAction, QCloseEvent, QGuiApplication, QImage, QKeyEvent, QKeySequence,
                           QPixmap, QResizeEvent, QShowEvent)
from PySide6.QtWidgets import (QApplication, QFileDialog, QHBoxLayout, QMainWindow, QMenu,
                               QToolButton, QVBoxLayout, QWidget)

from .. import APP_NAME, __version__, palette, updater
from ..core import (MAX_GROUPS, OLD_PROJECT_SUFFIX, PROJECT_SUFFIX, AlphaEdit, ColorMapProject,
                    Settings, Snapshot)
from . import file_types, theme
from . import widgets as W
from .channel_panel import ChannelPanel, badge_icon, move_menu, swatch_info
from .color_list import ALL, ColorListDialog
from .color_tools import AlphaPanel, ColorPicker, ColorShiftDialog
from .dialogs import ExportDialog, choose, inform
from .errors import log_error
from .preferences import Prefs, PreferencesDialog
from .render import render_input, render_overlays, render_views
from .selection import Selection
from .theme import build_stylesheet
from .titlebar import TitleBar, native_frame_for
from .toolbar import PICK, SIMILAR, HeadRow, TabBar, ToolBar, ViewTools
from .update_dialog import UpdateDialog
from .viewport import ViewportArea
from .workers import JobRunner

IMAGES = "*.png *.tga *.jpg *.jpeg *.bmp *.tif *.tiff *.webp"
OPEN_FILTER = (f"Images and projects ({IMAGES} *{PROJECT_SUFFIX});;Images ({IMAGES});;"
               f"Projects (*{PROJECT_SUFFIX});;All files (*.*)")
PROJECT_FILTER = f"Color Mapper projects (*{PROJECT_SUFFIX})"
# For "Use channels from a project": projects from before 1.0 work there too.
CHANNELS_FILTER = (f"Projects (*{PROJECT_SUFFIX} *{OLD_PROJECT_SUFFIX});;"
                   "All files (*.*)")
TABS = {                        # the views, and what they show
    "Original": "the image as it is",
    "Color Map": "the mask that goes into Unreal",
    "Reconstruction": "the final look: the mask with each channel's color",
    "Alpha": "the image's alpha as it goes into the mask (black = 0, white = 255)",
}
UNDO_LIMIT = 50


def change_text(change: float) -> str:
    """0.12 -> "+12.0%", -0.161 -> "\u221216.1%" (with a real minus sign)."""
    percent = round(change * 100, 1)
    sign = "+" if percent > 0 else "\u2212" if percent < 0 else ""
    return f"{sign}{abs(percent):.1f}%"


def is_shift(mods: Qt.KeyboardModifier) -> bool:
    return bool(mods & Qt.KeyboardModifier.ShiftModifier)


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
        self.project: ColorMapProject | None = None
        self.selection = Selection()
        # The last Select similar click: the selection before it, the color
        # clicked, and whether Shift was held. Moving the slider redoes it.
        self._similar: tuple[Selection, int, bool] | None = None
        self.undo_stack: list[Snapshot] = []
        self.redo_stack: list[Snapshot] = []
        # "Detail kept" and the other results (core.fidelity_report); {} = being worked out.
        self.fidelity: dict[str, float] = {}
        self.color_list: ColorListDialog | None = None
        self.color_shift: ColorShiftDialog | None = None
        # Shown in the views, but not (yet) part of the project:
        self.preview_colors: dict[int, palette.RGBA] = {}    # channel -> output color, opacity
        self._preview_edits: list[AlphaEdit] | None = None   # alpha being dragged
        self.project_path: Path | None = None
        self.export_names: dict[str, str] = {}               # file names chosen for this image
        self._saved: Snapshot | None = None                  # the state last saved or opened
        self.update_info: updater.UpdateInfo | None = None
        self.jobs = JobRunner(self)
        self.renders = JobRunner(self)
        self.overlays = JobRunner(self)
        self.stats = JobRunner(self)
        self._stale: set[str] = set()  # views that need to be drawn again
        self._overlay_again = False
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
        self._build_title_bar()
        self.channels = ChannelPanel(m, pal)
        self._build_toolbar()
        self._build_body()
        self._connect_views()
        self._build_status_bar()
        self._connect_channel_panel()

        self.native_frame = native_frame_for(self, self.title_bar)
        self.apply_preferences()
        self._apply_tabs()
        self.refresh()

        self._update_signals = _UpdateSignals()
        self._update_signals.found.connect(self._on_update_result)
        # Delete the previous version after an update (it may still be closing).
        threading.Thread(target=updater.clean_up, args=(updater.running_exe(),), daemon=True).start()
        if check_updates:
            QTimer.singleShot(1500, lambda: self.check_updates(quiet=True))

    # ------------------------------------------------------------ building --

    def _menu_pill(self, text: str, menu: QMenu, tooltip: str) -> QToolButton:
        """A top-bar pill that opens ``menu`` on click."""
        b = QToolButton()
        b.setText(text)
        b.setToolTip(tooltip)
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

    def _build_title_bar(self) -> None:
        file_menu, edit_menu, help_menu = (W.RoundMenu(self) for _ in range(3))
        self.act_open = self._action(file_menu, "Open...", self.open_image_dialog, "Ctrl+O")
        self.act_load = self._action(file_menu, "Use channels from a project...",
                                     self.load_project_dialog)
        self.act_save = self._action(file_menu, "Save project", self.save_project, "Ctrl+S")
        self.act_save_as = self._action(file_menu, "Save project as...", self.save_project_as,
                                        "Ctrl+Shift+S")
        file_menu.addSeparator()
        self.act_export = self._action(file_menu, "Export...", self.export_dialog, "Ctrl+E")
        file_menu.addSeparator()
        self._action(file_menu, "Preferences...", self.preferences_dialog, "Ctrl+,")
        file_menu.addSeparator()
        self._action(file_menu, "Exit", self.close)

        self.act_undo = self._action(edit_menu, "Undo", self.undo, "Ctrl+Z")
        self.act_redo = self._action(edit_menu, "Redo", self.redo, "Ctrl+Y")
        edit_menu.addSeparator()
        self.act_auto = self._action(edit_menu, "Auto Assign", lambda: self.auto_assign())
        self.act_shift = self._action(edit_menu, "Color Shift...", self.show_color_shift)
        self.act_alpha = self._action(edit_menu, "Alpha edits...", self.show_alpha_panel)
        edit_menu.addSeparator()
        self._action(edit_menu, "Deselect", self._on_escape, "Esc")
        self.act_fit = self._action(edit_menu, "Fit image to view", self.fit_views, "F")

        self._action(help_menu, "How to use", self.show_help, "F1")
        self._action(help_menu, "Check for updates", lambda: self.check_updates(quiet=False))
        self._action(help_menu, f"About {APP_NAME}", self.show_about)

        self.file_pill = self._menu_pill("File", file_menu, "Open, save, export, preferences")
        self.edit_pill = self._menu_pill("Edit", edit_menu, "Undo, redo, Auto Assign")
        self.help_pill = self._menu_pill("Help", help_menu, "How to use the app, updates")
        self.update_pill = W.pill("Update", tooltip="Check for a newer version", kind="flat")
        self.update_pill.clicked.connect(self.on_update_clicked)
        self.title_bar = TitleBar(self, [self.file_pill, self.edit_pill, self.help_pill,
                                         self.update_pill])
        self.root.addWidget(self.title_bar)

    def _build_toolbar(self) -> None:
        t = self.toolbar = ToolBar()
        t.import_button.clicked.connect(self.open_image_dialog)
        t.export_button.clicked.connect(self.export_dialog)
        t.undo_button.clicked.connect(self.undo)
        t.redo_button.clicked.connect(self.redo)
        t.toolChanged.connect(self._on_tool)
        t.toleranceChanged.connect(self._on_tolerance)
        t.colors_button.clicked.connect(lambda: self.show_color_list(ALL))
        t.fit_button.clicked.connect(self.fit_views)
        t.split_button.clicked.connect(self._toggle_split)
        t.alpha_mode.currentTextChanged.connect(
            lambda text: self._change_alpha(mode=text.lower()))

        v = self.view_tools = ViewTools()
        v.detail.committed.connect(lambda value: self.auto_assign(detail=value))
        v.auto_button.clicked.connect(lambda: self.auto_assign())
        v.cutoff.committed.connect(lambda value: self._change_alpha(alpha_threshold=round(value)))
        v.alpha_button.clicked.connect(self.show_alpha_panel)
        v.shift_button.clicked.connect(self.show_color_shift)
        v.reset_button.clicked.connect(
            lambda: self.project and self.reset_colors(self._targets()))

    def _build_body(self) -> None:
        """The sidebar and the viewport container, with a splitter between."""
        self.sidebar = W.InsetPanel()
        self.side_col = QVBoxLayout(self.sidebar)
        self.side_col.setSpacing(0)
        # Above the list, not in it: it stays put while the channels scroll.
        self.k_stepper = W.Stepper(
            "Channels:", 1, MAX_GROUPS, 8,
            tooltip="How many channels Auto Assign creates.\nChanging it sorts all colors again and "
                    "replaces your edits (Ctrl+Z brings them back).")
        self.k_stepper.valueChanged.connect(lambda k: self.auto_assign(k=k))
        self.side_head = QHBoxLayout()
        self.side_head.addWidget(self.k_stepper)
        self.side_head.addStretch(1)
        self.side_col.addLayout(self.side_head)
        self.side_col.addWidget(self.channels, 1)
        self.sidebar_corners = W.CornerOverlay(self.sidebar)

        self.view_card = QWidget()                # no background of its own: the window shows
        self.view_col = QVBoxLayout(self.view_card)
        self.view_col.setContentsMargins(0, 0, 0, 0)
        self.view_col.setSpacing(0)
        self.tabs = TabBar(TABS, self.prefs.tab_order)
        self.tab_buttons = self.tabs.buttons
        self.tab_buttons["Original"].setChecked(True)
        self.tabs.toggled.connect(self._on_tab_toggled)
        self.tabs.orderChanged.connect(self._on_tabs_moved)
        self.head = HeadRow(self.toolbar, self.tabs)
        self.view_col.addWidget(self.head)
        self.viewport = ViewportArea(list(TABS))
        for name, tools in self.view_tools.by_view.items():
            self.viewport.panes[name].add_tools(tools)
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
        self.status = W.StatusBar()
        self.root.addWidget(self.status)

    def _on_sidebar_dragged(self, _pos: int, _index: int) -> None:
        self.prefs.sidebar_width = self.sidebar.width()

    def _limit_sidebar(self) -> None:
        """Between "a row just fits" and about a third the window."""
        least = self.channels.needed_width()
        self.sidebar.setMinimumWidth(least)
        self.sidebar.setMaximumWidth(max(least, self.width() // 3))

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

    def _connect_views(self) -> None:
        self.alpha_panel = AlphaPanel(self)
        self.alpha_panel.moved.connect(self._preview_alpha)
        self.alpha_panel.committed.connect(self._commit_alpha)
        self.alpha_panel.closed.connect(self._update_overlay)        # all dimming comes back
        self.alpha_panel.badges.channelToggled.connect(self._toggle_target)
        self.alpha_panel.badges.allClicked.connect(self.clear_selection)
        for name, pane in self.viewport.panes.items():
            pane.view.pixelClicked.connect(
                lambda x, y, mods, n=name: self._on_pixel_clicked(n, x, y, mods))
            pane.view.emptyClicked.connect(self._on_empty_clicked)
            pane.view.boxSelected.connect(self._on_box)
        bar = self.viewport.selection_bar
        bar.moveRequested.connect(self._move_selected_menu)
        bar.newChannelRequested.connect(lambda: self._move_selected(-1))
        bar.mergeRequested.connect(lambda: self._merge(list(self.selection.channels)))
        bar.clearRequested.connect(self.clear_selection)

    def _connect_channel_panel(self) -> None:
        c = self.channels
        c.channelClicked.connect(self._on_channel_clicked)
        c.colorsClicked.connect(self._on_colors_clicked)
        c.slotRequested.connect(
            lambda g, s: (p := self.project) and self._change(lambda: p.set_slot(g, s)))
        c.splitRequested.connect(
            lambda g: (p := self.project) and self._change(lambda: p.split_group(g)))
        c.mergeRequested.connect(lambda src, dst: self._merge([dst, src]))
        c.moveColorsRequested.connect(self._move_colors)
        c.seeAllRequested.connect(self.show_color_list)
        c.hexClicked.connect(self._on_hex_clicked)
        c.resetColorRequested.connect(lambda g: self.reset_colors([g]))
        c.reorderRequested.connect(
            lambda g, place: (p := self.project) and self._change(lambda: p.move_group(g, place)))

    # --------------------------------------------------------- preferences --

    def apply_preferences(self) -> None:
        """(Re)build the stylesheet from the preferences and resize things."""
        pal, m = self.prefs.palette(), self.prefs.metrics()
        theme.set_current(pal, m, self.prefs.code_style)
        app = QApplication.instance()
        if isinstance(app, QApplication):
            app.setStyleSheet(build_stylesheet(pal, m))
        gap = m.px(24)
        self.body.setContentsMargins(gap, m.px(18), gap, m.px(20))
        self.splitter.setHandleWidth(m.px(22))
        for b in self.tab_buttons.values():      # the design's soft shadow to the right
            W.add_shadow(b, m, "#26000000", dx=3, dy=0)
        self.status.apply_theme(m)
        self.side_col.setContentsMargins(0, 0, m.px(5), 0)    # scrollbar clear of the edge
        self.side_head.setContentsMargins(m.px(14), m.px(14), m.px(8), 0)
        self.sidebar.apply_theme()
        self.sidebar_corners.set_look(pal.window, m)
        self.viewport.apply_metrics(m, pal)
        self.alpha_panel.apply_theme()
        self.title_bar.apply_theme(m, pal)
        self.toolbar.apply_theme()
        self.head.apply_theme()
        self.channels.apply_theme(m, pal)
        # The window must have room for a channel row and the tabs side by side.
        needed = (self.channels.needed_width() + self.splitter.handleWidth()
                  + self.head.minimumWidth() + 2 * gap)
        self.setMinimumSize(min(max(1000, needed), self.screen().availableGeometry().width()), 640)
        self._restore_sidebar()
        if self.color_list is not None:
            self.color_list.apply_theme()
        if self.color_shift is not None:
            self.color_shift.apply_theme()
        W.restyle(self)

    def size_key(self, event: QKeyEvent) -> bool:
        """Ctrl and +/- change the UI size, with Shift the text size. Returns
        whether ``event`` was one of them.

        These aren't ``QAction`` shortcuts, because on many keyboards "+" is
        itself Shift and "=". Qt would see Ctrl+Shift+= as "Ctrl and +" too,
        and couldn't tell the two apart.
        """
        mods, key = event.modifiers(), event.key()
        if not mods & Qt.KeyboardModifier.ControlModifier or mods & Qt.KeyboardModifier.AltModifier:
            return False
        step = (10 if key in (Qt.Key.Key_Plus, Qt.Key.Key_Equal) else
                -10 if key in (Qt.Key.Key_Minus, Qt.Key.Key_Underscore) else 0)
        if not step:
            return False
        p = self.prefs
        if is_shift(mods):
            p.font_percent = max(70, min(200, p.font_percent + step))
        else:
            p.ui_percent = max(60, min(200, p.ui_percent + step))
        self.apply_preferences()
        self.set_status(f"Text size {p.font_percent}%" if is_shift(mods) else f"UI size {p.ui_percent}%")
        return True

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if not self.size_key(event):
            super().keyPressEvent(event)

    def check_file_type(self) -> None:
        """At the start of the exe: ask once whether .cmap files should open
        with it, and keep the registry pointing at this exe if so. Closing the
        question without an answer asks again on the next start."""
        exe = updater.running_exe()
        if exe is None:
            return
        if not self.prefs.file_type:
            answer = choose(self, "Project files",
                            "Open .cmap project files with Color Mapper when you double-click them?\n\n"
                            "This is only for your Windows user. You can change it in Preferences.",
                            ["Not now", "Yes"])
            if not answer:
                return                           # closed: no answer yet
            self.prefs.file_type = "on" if answer == "Yes" else "off"
        file_types.sync(exe, self.prefs.file_type == "on")

    def preferences_dialog(self) -> None:
        PreferencesDialog(self.prefs, self.apply_preferences, self).exec()

    # ------------------------------------------------------------- status --

    def set_status(self, text: str) -> None:
        """Show a message in the status bar, until the next :meth:`show_status`."""
        self.status.show_message(text)

    def show_status(self) -> None:
        """What the status bar says when there's nothing special to report."""
        if self.project is None:
            self.set_status("Open a texture or a project to start (File > Open, or Ctrl+O).")
        else:
            self.status.show_pills(self._status_pills(self.project))

    def _status_pills(self, p: ColorMapProject) -> list[tuple[str, str]]:
        """The (text, tooltip) of each pill: about the selected color if it's
        just one, else about the image and the result."""
        if len(self.selection.colors) == 1 and not self.selection.channels:
            ci = next(iter(self.selection.colors))
            code, alpha, _average = swatch_info(p, np.array([ci]))
            slot = palette.SLOT_NAMES[p.group_slot[int(p.labels[ci])]]
            pills = [(code, "The selected color, as it is in your texture."),
                     (W.pixels_text(int(p.counts[ci]), p.total_counted),
                      "How many pixels have this color, and their share of all pixels that count.")]
            if alpha:
                pills.append((alpha, "How solid this color is on average (100% = solid).\n"
                                     "In brackets: the range, if its pixels differ."))
            return pills + [(f"{slot} channel", "The channel this color belongs to.")]

        total = p.width * p.height
        compared = ("\nCompares your texture with the Reconstruction in the channels' original "
                    "colors.\nPicked colors and Color Shift don't change it.")
        f = self.fidelity                        # (empty while it's being measured)
        return [
            (p.source_path.name if p.source_path else "image",
             f"The image you imported:\n{p.source_path}" if p.source_path else
             "The image you imported."),
            (f"{p.width}\u00d7{p.height}, {total:,} pixel{'s' * (total != 1)}, "
             f"{len(p.colors):,} color{'s' * (len(p.colors) != 1)}, "
             f"{p.num_groups} channel{'s' * (p.num_groups != 1)}", ""),        # (says it all)
            (f"Detail kept {f['detail_kept']:.1%}" if f else "Detail kept ...",
             "Of all neighboring pixels that differ in your texture, how many are still in\n"
             "different channels. Higher keeps more grain, borders and scratches.\n"
             "Invisible differences count too, so a noisy texture can score low and still\n"
             "look good. A lower Detail setting usually raises it." + compared),
            (f"Contrast {change_text(f['contrast_kept'] - 1)}" if f else "Contrast ...",
             "How much stronger or weaker the differences between neighboring pixels are than\n"
             "in your texture. 0% is the same overall, minus looks flatter, plus looks harsher.\n"
             "It's flatter when neighbors end up in the same channel, and harsher when similar\n"
             "neighbors end up in channels with very different colors. Both can cancel out, so\n"
             "also look at Detail kept." + compared),
            (f"Color error \u0394E {f['mean_delta_e']:.2f}, worst 5%: {f['p95_delta_e']:.2f}+"
             if f else "Color error ...",
             "How far a pixel's color is from your texture. \u0394E is the size of the difference:\n"
             "0 is identical, and below about 1 you can't see it. The first number is the average\n"
             "of all pixels. The second is for the worst 5%: they are off by that much or more.\n"
             "If it's much higher than the average, some areas are clearly off." + compared)]

    def _update_fidelity(self) -> None:
        """Work out the "detail kept" numbers and how see-through each color
        is: right away when that's quick, else in the background on a copy, so
        edits never wait for it."""
        p = self.project
        if p is None:
            return
        if p.fidelity_is_quick and p.color_alpha_is_quick:
            self.fidelity = p.fidelity_report()
            return
        self.fidelity = {}
        if self.stats.busy:                      # _fidelity_done starts the next round
            return
        copy = p.detached()

        def work() -> dict[str, float]:
            copy.color_alpha()
            return copy.fidelity_report()
        self.stats.run(work, lambda report: self._fidelity_done(p, copy, report), lambda _exc: None)

    def _fidelity_done(self, p: ColorMapProject, copy: ColorMapProject,
                       report: dict[str, float]) -> None:
        if p is self.project and np.array_equal(p.labels, copy.labels) and \
                p.counted_mask is copy.counted_mask:
            self.fidelity = report
            p.adopt_caches(copy)
            if p.is_see_through:                 # now the swatches can show it
                self.channels.show_alpha()
                if self.color_list is not None:
                    self.color_list.grid.viewport().update()
        else:                                    # edited meanwhile: measure again
            if p is self.project:
                p.adopt_caches(copy)
            self._update_fidelity()
        if self.status.has_pills():              # don't replace a message
            self.show_status()

    def _on_busy(self, busy: bool) -> None:
        """While a job changes the project, nothing else may: disable controls."""
        self._sync_actions()
        if busy:
            QGuiApplication.setOverrideCursor(Qt.CursorShape.BusyCursor)
            self.set_status(self.jobs.label)
        else:
            QGuiApplication.restoreOverrideCursor()

    def _sync_actions(self) -> None:
        """Enable exactly what makes sense right now."""
        idle, has = not self.jobs.busy, self.project is not None
        p, t, v = self.project, self.toolbar, self.view_tools
        for w in (self.channels, self.viewport.selection_bar, self.alpha_panel):
            w.setEnabled(idle)
        see_through = p is not None and p.settings.alpha_mode == "transparency"
        for on, *actions in ((idle, self.act_open),
                             (idle and has, self.act_load, self.act_export, self.act_auto,
                              self.act_save, self.act_save_as, self.act_shift),
                             (idle and see_through, self.act_alpha),
                             (idle and bool(self.undo_stack), self.act_undo),
                             (idle and bool(self.redo_stack), self.act_redo),
                             (has, self.act_fit)):
            for action in actions:
                action.setEnabled(on)
        # Buttons also say why they're off.
        wait = "" if idle else "Busy, one moment"
        need = wait if has else "Open a texture first"
        edited = p is not None and any(p.is_output_edited(g) for g in range(p.num_groups))
        for on, why, *widgets in (
                (idle, wait, t.import_button),
                (idle and has, need, t.export_button, t.alpha_mode, self.k_stepper, v.detail,
                 v.auto_button, v.shift_button),
                (has, need, t.similar_button, t.box_button, t.fit_button, t.colors_button, t.tolerance),
                (idle and bool(self.undo_stack), wait or "Nothing to undo", t.undo_button),
                (idle and bool(self.redo_stack), wait or "Nothing to redo", t.redo_button),
                (idle and see_through, need or "Only in Transparency mode", v.cutoff, v.alpha_button),
                (idle and edited, need or "Every channel has its original color", v.reset_button)):
            for w in widgets:
                W.set_available(w, on, why)

    def _job_failed(self, what: str):
        def handler(exc: Exception) -> None:
            # Into the log too: the message shows only the last line.
            log_error(f"{what} failed:\n" + getattr(exc, "__traceback_text__", repr(exc)))
            inform(self, APP_NAME, f"{what} failed:\n{exc}")
            self.show_status()
        return handler

    # ------------------------------------------------------------ refresh --

    def refresh(self) -> None:
        """Redraw everything from the project (after any edit)."""
        p = self.project
        self.channels.show_project(p, self.selection)
        has = p is not None
        if p is not None:
            s, v = p.settings, self.view_tools
            self.toolbar.alpha_mode.show_text(s.alpha_mode.capitalize())
            v.cutoff.setValue(s.alpha_threshold)
            v.alpha_button.setText("Alpha edits*" if p.alpha_edited else "Alpha edits")
            self.k_stepper.setValue(s.k)
            v.detail.setValue(s.detail_balance)
        for pane in self.viewport.panes.values():
            pane.set_hint("" if has else "Open a texture or a project to start.")
        self._sync_actions()
        self._update_fidelity()
        if self.color_list is not None and self.color_list.isVisible() and p is not None:
            self.color_list.show_channel(p, self.color_list.channel, self.selection)
        self.preview_colors = {}                 # an edit may have renumbered the channels...
        self._selection_changed()                # ...this previews an open Color Shift again
        self.request_render()

    # ---------------------------------------------------------- rendering --

    def request_render(self, views: Iterable[str] = tuple(TABS)) -> None:
        """Redraw these views in the background. Requests add up: whatever is
        asked for while a render runs is drawn once when it ends, and a view
        that isn't showing waits until its tab is turned on."""
        self._stale.update(views)
        self._render_next()

    def _render_next(self) -> None:
        p = self.project
        if p is None:
            self.viewport.clear_images()
            return
        views = tuple(n for n in self.viewport.visible_names() if n in self._stale)
        if self.renders.busy or not views:
            return
        self._stale.difference_update(views)
        inp = render_input(p, views, self.preview_colors, self._preview_edits)
        self.renders.run(lambda: render_views(inp), lambda result: self._show_render(p, result),
                         self._job_failed("Drawing the image"), "Drawing...")

    def _show_render(self, p: ColorMapProject, result: dict[str, QImage]) -> None:
        if p is self.project:                    # (not if another image was opened meanwhile)
            for name, image in result.items():
                pane = self.viewport.panes[name]
                if not pane.view.set_image(image):
                    pane.set_hint("This image is too large for the graphics driver to show "
                                  "(it can still be processed and exported).")
            self.viewport.sync.arrange()         # a new one joins the others' zoom and position
        self._render_next()

    def _update_overlay(self) -> None:
        """Fade everything that isn't selected (latest request wins)."""
        p = self.project
        views = tuple(self.viewport.visible_names()) if self.selection else ()
        if self.alpha_panel.isVisible():
            # The dimming shows selected pixels solid, which would hide what
            # the panel does. Only in the Alpha view they stay as they are.
            views = tuple(n for n in views if n == "Alpha")
        dim = p is not None and bool(views)
        for name, pane in self.viewport.panes.items():
            if not dim or name not in views:
                pane.view.set_overlay(None)
        if self.overlays.busy:
            self._overlay_again = True           # once more when this one ends
        elif p is not None and dim:
            lit, counts = self.selection.lit(p.labels), p.counts
            inp = render_input(p, views, self.preview_colors, self._preview_edits)
            self.overlays.run(lambda: render_overlays(inp, lit, counts, p.alpha_hist),
                              self._show_overlay, self._job_failed("Drawing the selection"))

    def _show_overlay(self, images: dict[str, QImage]) -> None:
        if self._overlay_again:                  # the selection changed: this one is outdated
            self._overlay_again = False
            self._update_overlay()
            return
        pixmaps = {id(image): QPixmap.fromImage(image) for image in images.values()}
        for name, image in images.items():       # (views often share one)
            self.viewport.panes[name].view.set_overlay(pixmaps[id(image)])

    def fit_views(self) -> None:
        self.viewport.sync.fit()

    def _apply_tabs(self) -> None:
        """Lay out the views whose tabs are on."""
        names, stacked = self.tabs.on(), self.prefs.stacked_views
        self.viewport.set_layout(names, stacked)
        split = self.toolbar.split_button
        split.icon_name = "rows" if stacked else "columns"
        split.update()
        W.set_available(split, len(names) == 2, "Turn on exactly two views")

    def _toggle_split(self) -> None:
        self.prefs.stacked_views = not self.prefs.stacked_views
        self._apply_tabs()

    def _on_tabs_moved(self, order: list[str]) -> None:
        self.prefs.tab_order = order
        self._apply_tabs()

    def _on_tab_toggled(self, name: str, on: bool) -> None:
        if not on and not any(b.isChecked() for b in self.tab_buttons.values()):
            # At least one view stays on: undo the click that turned off the last one.
            b = self.tab_buttons[name]
            b.blockSignals(True)
            b.setChecked(True)
            b.blockSignals(False)
            return
        self._apply_tabs()
        if on:
            self._render_next()             # draws it if it's out of date
            self._update_overlay()

    # -------------------------------------------------------- open / save --

    def _start_dir(self) -> str:
        if self.project and self.project.source_path:
            return str(self.project.source_path.parent)
        return self.prefs.last_dir

    def open_image_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Open", self._start_dir(), OPEN_FILTER)
        if path and self.may_discard():
            self.open_image(path)

    def open_image(self, path: str | Path) -> None:
        """Open a texture, or a project (.cmap). For a texture, Auto Assign
        runs right away. Both on a worker thread: big images take seconds."""
        name = Path(path).name
        if name.lower().endswith(PROJECT_SUFFIX):
            self.jobs.run(lambda: ColorMapProject.open_project(path),
                          lambda project: self._opened(project, path, Path(path)),
                          self._job_failed(f"Opening {name}"), f"Opening {name}...")
            return
        if name.lower().endswith(OLD_PROJECT_SUFFIX):
            inform(self, APP_NAME, f"{name} is a project from before 1.0, without its texture.\n\n"
                   "Open the texture first, then use File > Use channels from a project.")
            return
        settings = Settings(image_format=self.prefs.export_format)
        if self.project is not None:          # keep the user's alpha/channel choices
            s = self.project.settings
            settings = Settings(k=s.k, alpha_threshold=s.alpha_threshold,    # (not the alpha edits)
                                alpha_mode=s.alpha_mode, detail_balance=s.detail_balance,
                                image_format=s.image_format)

        def work() -> ColorMapProject:
            project = ColorMapProject.from_file(path, settings)
            project.auto_group()
            return project

        self.jobs.run(work, lambda project: self._opened(project, path, None),
                      self._job_failed(f"Opening {name}"), f"Opening {name}...")

    def _opened(self, project: ColorMapProject, path: str | Path, project_path: Path | None) -> None:
        """Show a texture or project that was just opened. ``project_path``:
        the .cmap it came from, where Ctrl+S saves."""
        self.project = project
        self.selection.clear()
        self._similar = None
        self.undo_stack, self.redo_stack = [], []
        self.close_color_shift()
        self.project_path, self._saved = project_path, project.snapshot()
        self.export_names = {}
        if self.color_list is not None:
            self.color_list.hide()
        self.prefs.last_dir = str(Path(path).parent)
        self.viewport.clear_images()
        self.refresh()

    def load_project_dialog(self) -> None:
        if not self.project:
            inform(self, APP_NAME, "Open a texture first, then use the channels of a project on it.")
            return
        path, _ = QFileDialog.getOpenFileName(self, "Use channels from a project", self._start_dir(),
                                              CHANNELS_FILTER)
        if not path:
            return
        self.load_project(path)

    def load_project(self, path: str | Path) -> None:
        """Use the channels, colors and settings of a project on the open
        texture (one undo step). Colors it doesn't know go to the closest."""
        p = self.project
        if p is None:
            return

        def apply() -> int:
            try:
                return p.apply_project(path)
            except (ValueError, KeyError, TypeError, AttributeError, OSError) as exc:
                raise RuntimeError(f"{Path(path).name} can't be used: {exc}") from exc

        def loaded(missing: int) -> None:
            self.selection.clear()
            # After the window has redrawn, which sets its own status text.
            QTimer.singleShot(0, lambda: self.set_status(
                f"Channels of {Path(path).name} applied. {missing:,} colors not in it were "
                "matched to the nearest channel."))

        self._change(apply, loaded, background=self._is_big(), label="Applying the channels...")

    def export_dialog(self) -> None:
        p = self.project
        if p is None or self.jobs.busy:
            return
        self._apply_open_shift()                 # export what the preview shows
        dlg = ExportDialog(p, self._start_dir(), self.prefs.export_files, self.export_names, self)
        dlg.copyRequested.connect(self.copy_all_hex)
        if dlg.exec() == ExportDialog.DialogCode.Accepted:
            self.prefs.export_files = dlg.files()
            self.export_names = dlg.file_names()     # for the next export of this image
            self.export(dlg.options())
        dlg.deleteLater()

    def export(self, options: dict) -> None:
        """Write the files in the background (see ``ColorMapProject.export``)."""
        if (p := self.project) is not None:
            self.jobs.run(lambda: p.export(**options),
                          lambda paths: self.set_status(
                              f"Exported to {options['out_dir']}: "
                              + ", ".join(path.name for path in paths.values())),
                          self._job_failed("Export"), "Exporting...")

    def copy_all_hex(self) -> None:
        p = self.project
        if p is None:
            return
        by_slot = {slot: g for g, slot in enumerate(p.group_slot)}
        lines = [f"{palette.SLOT_PARAM[slot]}\t{self._code(by_slot[slot])}"
                 for slot in palette.SLOT_KEYS if slot in by_slot]
        QGuiApplication.clipboard().setText("\n".join(lines))
        self.set_status(f"Copied {len(lines)} color codes to the clipboard.")

    def _code(self, g: int) -> str:
        """Channel ``g``'s output color as text."""
        assert self.project is not None
        r, green, b, alpha = self.project.output_rgba(g)
        return theme.code((r, green, b), alpha)

    # ------------------------------------------------------- project files --

    def is_unsaved(self) -> bool:
        """Are there edits that only exist in this window? (Comparing with the
        last saved state means undoing everything counts as saved again.)"""
        if self.project is None or self._saved is None:
            return False
        now, saved = self.project.snapshot(), self._saved
        return not (np.array_equal(now.labels, saved.labels)
                    and now.group_slot == saved.group_slot
                    and now.output_colors == saved.output_colors
                    and now.output_alpha == saved.output_alpha
                    and now.alpha_edits == saved.alpha_edits and now.order == saved.order
                    # the export file type isn't an edit
                    and replace(now.settings, image_format="png")
                    == replace(saved.settings, image_format="png"))

    def save_project(self) -> bool:
        """Save to the file used last, or ask for one. False if cancelled."""
        return self._write_project(self.project_path) if self.project_path else self.save_project_as()

    def save_project_as(self) -> bool:
        p = self.project
        if p is None:
            return False
        start = self.project_path or \
            Path(self._start_dir()) / ((p.source_path.stem if p.source_path else "image") + PROJECT_SUFFIX)
        name, _ = QFileDialog.getSaveFileName(self, "Save project", str(start), PROJECT_FILTER)
        if not name:
            return False
        if not name.lower().endswith(PROJECT_SUFFIX):
            name += PROJECT_SUFFIX
        return self._write_project(Path(name))

    def _write_project(self, path: Path) -> bool:
        p = self.project
        if p is None or self.jobs.busy:
            return False
        self._apply_open_shift()
        try:
            with W.busy_cursor():                # (a big texture takes a moment)
                p.save_project(path)
        except OSError as exc:
            inform(self, APP_NAME, f"Could not save the project:\n{exc}")
            return False
        self.project_path, self._saved = path, p.snapshot()
        self.set_status(f"Saved {path}")
        return True

    def may_discard(self) -> bool:
        """Before the current work goes away: offer to save it. False = stay."""
        if not self.is_unsaved():
            return True
        answer = choose(self, "Unsaved changes", "Save your changes to this project first?",
                        ["Cancel", "Don't save", "Save"])
        return answer == "Don't save" or (answer == "Save" and self.save_project())

    # -------------------------------------------------------------- edits --

    def _change(self, edit: Callable[[], Any], then: Callable[[Any], None] | None = None,
                background: bool = False, label: str = "Updating...") -> None:
        """Run ``edit()`` (which changes the project) as one undo step.

        If it raises, the project goes back to how it was and the message is
        shown. ``background``: run it on a worker thread, with the controls
        disabled meanwhile. ``then(result)`` runs before the window redraws.
        """
        p = self.project
        if p is None or self.jobs.busy:
            return
        before = p.snapshot()

        def done(result: Any) -> None:
            self.undo_stack.append(before)
            del self.undo_stack[:-UNDO_LIMIT]
            self.redo_stack.clear()
            self._follow(before.labels)
            if then is not None:
                then(result)
            self.refresh()

        def failed(exc: Exception) -> None:
            p.restore(before)
            self._sync_actions()
            if isinstance(exc, ValueError):      # a rule, e.g. "all 8 channels are in use"
                self.set_status(str(exc))
            else:
                self._job_failed("This change")(exc)

        if background:
            self.jobs.run(edit, done, failed, label)
            return
        try:
            result = edit()
        except Exception as exc:
            failed(exc)
        else:
            done(result)

    def _is_big(self) -> bool:
        """Do steps that look at every pixel take noticeably long?"""
        return self.project is not None and self.project.width * self.project.height > 4_000_000

    def _moves_are_slow(self) -> bool:
        """Does moving colors to another channel take noticeably long? If the
        channels' alpha edits differ, the pixels have to be counted again."""
        return self._is_big() and self.project is not None and self.project.alpha_edits_differ

    def _follow(self, old_labels: np.ndarray) -> None:
        """Keep the same things selected (and listed) though channel numbers moved."""
        assert self.project is not None
        self.selection.follow(old_labels, self.project.labels)
        self._similar = None
        if self.color_list is not None and self.color_list.channel != ALL:
            listed = Selection([self.color_list.channel])
            listed.follow(old_labels, self.project.labels)
            if listed.channels:
                self.color_list.channel = listed.channels[0]

    def _step(self, source: list[Snapshot], target: list[Snapshot]) -> None:
        """Undo and redo: swap the current state with one from ``source``."""
        p = self.project
        if p is None or not source or self.jobs.busy:
            return
        now, goal = p.snapshot(), source.pop()

        def done(_result: Any = None) -> None:
            target.append(now)
            self._follow(now.labels)
            self.refresh()

        if self._is_big() and p.would_recount(goal):
            self.jobs.run(lambda: p.restore(goal), done, self._job_failed("Undo"), "Updating...")
        else:
            p.restore(goal)
            done()

    def undo(self) -> None:
        self._step(self.undo_stack, self.redo_stack)

    def redo(self) -> None:
        self._step(self.redo_stack, self.undo_stack)

    def _merge(self, groups: list[int]) -> None:
        """Merge channels into the first one."""
        if (p := self.project) is not None:
            self._change(lambda: p.merge_many(groups), background=self._moves_are_slow())

    def _move_colors(self, idx: np.ndarray, dst: int) -> None:
        """Move colors to a channel (-1 = a new one)."""
        if (p := self.project) is not None:
            self._change(lambda: p.new_group_from_colors(idx) if dst < 0 else p.move_colors(idx, dst),
                         background=self._moves_are_slow())

    def _move_selected(self, dst: int) -> None:
        if len(idx := self._selected_colors()):
            self._move_colors(idx, dst)

    def _move_selected_menu(self, button: QWidget) -> None:
        if self.project is not None and len(idx := self._selected_colors()):
            move_menu(self, self.project, idx,
                      lambda dst: self._move_colors(idx, dst)).show_below(button)

    def auto_assign(self, k: int | None = None, detail: float | None = None) -> None:
        if (p := self.project) is not None:
            self._change(lambda: p.auto_group(k=k, detail_balance=detail),
                         lambda _r: self.selection.clear(),
                         background=True, label="Assigning channels...")

    def _change_alpha(self, **options) -> None:
        """Cutoff or alpha mode: one undo step, unless nothing changes.
        (``options``: see ``ColorMapProject.set_alpha_options``.)"""
        p = self.project
        if p is None:
            return
        s = p.settings
        now = {"mode": s.alpha_mode, "alpha_threshold": s.alpha_threshold}
        if any(now[name] != value for name, value in options.items()):
            self._change(lambda: p.set_alpha_options(**options), background=self._is_big())

    # ---------------------------------------------------------- selection --

    def _selection_changed(self, reveal: int | None = None) -> None:
        """Show the selection everywhere. ``reveal``: scroll to this channel."""
        p = self.project
        if p is None:
            self.selection.clear()
        self.channels.set_selection(self.selection, reveal)
        if self.color_list is not None and self.color_list.isVisible():
            self.color_list.set_selection(self.selection)
        text = ""
        if p is not None and self.selection:
            n = int(p.counts[self.selection.lit(p.labels)].sum())
            text = f"{self.selection.describe()}, {W.pixels_text(n, p.total_counted)}"
        self.viewport.show_selection(text, can_merge=len(self.selection.channels) > 1)
        if p is not None and self._shift_open() and self.color_shift is not None:
            self.color_shift.badges.show_channels(p, self._targets())
            self._update_shift()
        if p is not None:
            self.alpha_panel.show_edits(p, self._targets())
        self._update_overlay()
        self.show_status()

    def _selected_colors(self) -> np.ndarray:
        """Every color that's selected, by itself or through its channel."""
        if self.project is None or not self.selection:
            return np.zeros(0, dtype=np.int64)
        return np.flatnonzero(self.selection.lit(self.project.labels))

    def clear_selection(self) -> None:
        self.selection.clear()
        self._similar = None
        self._selection_changed()

    def _on_escape(self) -> None:
        """Esc: first deselect, then put the tool away."""
        if self.selection:
            self.clear_selection()
        else:
            self.toolbar.set_tool(PICK)

    def _on_channel_clicked(self, g: int, mods: Qt.KeyboardModifier) -> None:
        self._similar = None
        self.selection.click_channel(g, add=is_shift(mods))
        self._selection_changed()

    def _on_colors_clicked(self, idx: np.ndarray, mods: Qt.KeyboardModifier) -> None:
        if self.project is not None:
            self._similar = None
            self.selection.click_colors(self.project.labels, idx, add=is_shift(mods),
                                        via_channel=False)
            self._selection_changed()

    def _on_pixel_clicked(self, view: str, x: int, y: int, mods: Qt.KeyboardModifier) -> None:
        p = self.project
        if p is None or self.jobs.busy:
            return
        ci, add = p.color_at_pixel(x, y), is_shift(mods)
        g = int(p.labels[ci])
        if self.toolbar.tool() == SIMILAR:
            before = Selection(list(self.selection.channels), set(self.selection.colors))
            self._similar = (before, ci, add)
            self._pick_similar()
        elif view == "Original" and not self._shift_open():
            self._similar = None
            self.selection.click_colors(p.labels, [ci], add=add)
        else:
            self._similar = None
            self.selection.click_channel(g, add=add)
        self._selection_changed(reveal=g if self.selection else None)

    def _pick_similar(self) -> None:
        """(Re)do the last Select similar click with the slider's tolerance."""
        if self.project is None or self._similar is None:
            return
        before, ci, add = self._similar
        self.selection = Selection(list(before.channels), set(before.colors))
        self.selection.click_colors(
            self.project.labels, self.project.similar_colors(ci, self.toolbar.tolerance.value()),
            add=add, only_add=True, via_channel=False)

    def _on_tolerance(self, _value: float) -> None:
        if self._similar is not None:
            # Dragging the slider should widen the pick, never clear it.
            before, ci, add = self._similar
            self._similar = (before if add else Selection(), ci, add)
            self._pick_similar()
            self._selection_changed()

    def _on_box(self, x0: int, y0: int, x1: int, y1: int, mods: Qt.KeyboardModifier) -> None:
        p = self.project
        if p is None or self.jobs.busy:
            return
        self._similar = None
        if not is_shift(mods):
            self.selection.clear()               # a new box always starts over
        self.selection.click_colors(p.labels, p.colors_in_box(x0, y0, x1, y1), add=True, only_add=True)
        self._selection_changed()

    def _on_empty_clicked(self, mods: Qt.KeyboardModifier) -> None:
        if self.selection and not is_shift(mods):
            self.clear_selection()

    def _on_tool(self, tool: str) -> None:
        for pane in self.viewport.panes.values():
            pane.view.set_tool(tool)

    def show_color_list(self, g: int) -> None:
        """The window with all colors of channel ``g``, or of the image (``ALL``)."""
        if self.project is None:
            return
        if self.color_list is None:
            d = self.color_list = ColorListDialog(self)
            d.colorsClicked.connect(self._on_colors_clicked)
            d.clearRequested.connect(self.clear_selection)
            d.moveRequested.connect(self._move_selected_menu)
            d.menuRequested.connect(self._color_menu_at)
        self.color_list.search.clear()
        self.color_list.show_channel(self.project, g, self.selection)
        self.color_list.show()
        self.color_list.raise_()

    def _color_menu_at(self, idx: np.ndarray, pos: QPoint) -> None:
        if self.project is not None:
            menu = move_menu(self, self.project, idx, lambda dst: self._move_colors(idx, dst))
            menu.exec(pos)
            menu.deleteLater()

    # ------------------------------------------------------ channel colors --

    def _on_hex_clicked(self, g: int, modifiers: Qt.KeyboardModifier) -> None:
        p = self.project
        if p is None:
            return
        if is_shift(modifiers):
            hex_code = self._code(g)
            QGuiApplication.clipboard().setText(hex_code)
            self.set_status(f"Copied {hex_code} ({palette.SLOT_PARAM[p.group_slot[g]]}) "
                            "to the clipboard.")
        else:
            self.edit_channel_color(g)

    def edit_channel_color(self, g: int) -> None:
        """Open the color picker for a channel, with a live preview."""
        p = self.project
        if p is None or self.jobs.busy:
            return
        self.close_color_shift()                 # two previews at once would fight
        picker = ColorPicker(f"{palette.SLOT_NAMES[p.group_slot[g]]} channel color",
                             p.output_rgb(g), p.representative_rgb(g), self, p.output_alpha[g])
        picker.bar.set_icon(badge_icon(p.group_slot[g]))
        picker.changed.connect(lambda rgba: self._preview_colors({g: rgba}))

        def sample(x: int, y: int) -> palette.RGB | None:
            """What the dropper takes: the texture's own color, also where a
            selection dims the view. Invisible pixels have none."""
            red, green, blue = (int(c) for c in p.rgba[y, x, :3])
            return (red, green, blue) if p.alpha_at_pixel(x, y) else None
        picker.add_dropper(self.viewport.panes["Original"].view, sample,
                           lambda: self.tab_buttons["Original"].setChecked(True))
        picked = picker.exec() == ColorPicker.DialogCode.Accepted
        rgb, alpha = picker.color(), picker.alpha()
        picker.deleteLater()
        self._preview_colors({})

        def edit() -> None:
            p.set_output_color(g, None if rgb == p.representative_rgb(g) else rgb)
            p.set_output_alpha(g, alpha)
        if picked and (*rgb, alpha) != p.output_rgba(g):
            self._change(edit)

    def _preview_colors(self, colors: dict[int, palette.RGBA]) -> None:
        """Show other output colors without changing the project ({} = stop)."""
        p = self.project
        if p is None or colors == self.preview_colors:
            return
        self.preview_colors = colors
        for g in range(p.num_groups):
            self.channels.show_output_color(g, colors.get(g) or p.output_rgba(g),
                                            g in colors or p.is_output_edited(g))
        self.request_render(("Reconstruction",))
        if self.selection:                       # it can contain the color itself
            self._update_overlay()

    def reset_colors(self, groups: list[int]) -> None:
        """Give channels their original, solid color back."""
        p = self.project
        if p is None:
            return
        edited = [g for g in groups if p.is_output_edited(g)]
        if not edited:
            self.set_status("Nothing to reset: the original color is in use.")
            return

        def edit() -> None:
            for g in edited:
                p.reset_output(g)
        self._change(edit)

    def _shift_open(self) -> bool:
        return self.color_shift is not None and self.color_shift.isVisible()

    def _targets(self) -> list[int]:
        """The channels that Color Shift, Reset colors and Alpha edits work
        on: the selected ones, or all."""
        assert self.project is not None
        return self.selection.channels or list(range(self.project.num_groups))

    def show_color_shift(self) -> None:
        if self.project is None:
            return
        d = self.color_shift
        if d is None:
            d = self.color_shift = ColorShiftDialog(self)
            d.changed.connect(self._update_shift)
            d.badges.channelToggled.connect(self._toggle_target)
            d.badges.allClicked.connect(self.clear_selection)
            d.accepted.connect(self._apply_shift)
            d.rejected.connect(self._drop_shift)
        self.tab_buttons["Reconstruction"].setChecked(True)      # the view that shows the result
        self.selection.colors.clear()            # it works on channels only
        d.reset()
        d.show()
        # Beside the picture rather than on top of it.
        corner = self.mapToGlobal(self.rect().bottomRight())
        d.move(corner.x() - d.width() - 30, corner.y() - d.height() - 60)
        self._selection_changed()

    def close_color_shift(self) -> None:
        if self.color_shift is not None and self.color_shift.isVisible():
            self.color_shift.reject()

    def _toggle_target(self, g: int) -> None:
        """A channel badge in Color Shift or Alpha edits was clicked."""
        if not self.selection.channels and self.project is not None:
            self.selection.channels = list(range(self.project.num_groups))      # "all", spelled out
        self.selection.click_channel(g, add=True)
        self._selection_changed()

    def _update_shift(self) -> None:
        """Preview the shift on the chosen channels, always starting from
        their applied colors, so moving a slider back and forth adds up to nothing."""
        p, d = self.project, self.color_shift
        if p is None or d is None or not d.isVisible():
            return
        shift, targets = d.shift(), self._targets()
        self._preview_colors({g: (*rgb, p.output_alpha[g]) for g in targets
                              if (rgb := shift.apply(p.output_rgb(g))) != p.output_rgb(g)})

    def _apply_shift(self) -> None:
        p, colors = self.project, self.preview_colors
        self._drop_shift()
        if p is None or not colors:
            return

        def edit() -> None:
            for g, (red, green, blue, _alpha) in colors.items():
                p.set_output_color(g, (red, green, blue))
        self._change(edit)

    def _drop_shift(self) -> None:
        self._preview_colors({})

    def _apply_open_shift(self) -> None:
        if self.color_shift is not None and self.color_shift.isVisible():
            self.color_shift.accept()

    # ------------------------------------------------------------- alpha --

    def show_alpha_panel(self) -> None:
        """Open the panel under its button (the Alpha view may be off)."""
        self.tab_buttons["Alpha"].setChecked(True)
        self.viewport.panes["Alpha"].place_tools()
        self.selection.colors.clear()            # it works on channels only
        self._selection_changed()
        pill = self.view_tools.alpha_button
        self.alpha_panel.adjustSize()
        self.alpha_panel.move(pill.mapToGlobal(QPoint(0, pill.height() + 6)))
        self.alpha_panel.show()
        self._update_overlay()                   # (less dimming while it's open)

    def _edited_alpha(self, changes: dict) -> list[AlphaEdit]:
        """Every channel's alpha edits, with ``changes`` made to the chosen channels."""
        assert self.project is not None
        targets = self._targets()
        return [replace(e, **changes) if g in targets else e
                for g, e in enumerate(self.project.alpha_edits)]

    def _preview_alpha(self, changes: dict) -> None:
        if self.project is not None:
            self._preview_edits = self._edited_alpha(changes)
            self.request_render()

    def _commit_alpha(self, changes: dict) -> None:
        """One undo step, unless nothing changes."""
        self._preview_edits = None
        p = self.project
        if p is not None and self._edited_alpha(changes) != p.alpha_edits:
            targets = self._targets()
            self._change(lambda: p.set_alpha_edit(targets, **changes), background=self._is_big())

    # ------------------------------------------------------------- help ----

    def show_help(self) -> None:
        inform(self, "How to use", HELP_TEXT)

    def show_about(self) -> None:
        inform(self, f"About {APP_NAME}",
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
            inform(self, APP_NAME, f"Could not check for updates:\n{info}")
            return
        self.update_info = info
        self.update_pill.setProperty("attention", info is not None)
        W.restyle(self.update_pill)
        if info is not None:
            self.update_pill.setToolTip(f"Version {info.latest_version} is available")
            if not quiet:
                self.on_update_clicked()
        elif not quiet:
            inform(self, APP_NAME, f"You're up to date ({__version__}).")

    def on_update_clicked(self) -> None:
        if self.update_info is None:
            self.check_updates(quiet=False)
            return
        info, exe = self.update_info, updater.running_exe()
        news = f"Version {info.latest_version} is available (you have {__version__})."
        problem = updater.why_not_here(info, exe)
        if problem or exe is None:
            if choose(self, "Update", f"{news}\n\n{problem} Please download it yourself.",
                      ["Not now", "Open page"]) == "Open page":
                webbrowser.open(info.url)
            return
        answer = choose(self, "Update", f"{news}\n\nUpdate now? The app restarts when it's done.",
                        ["Not now", "What's new", "Update"])
        if answer == "What's new":
            webbrowser.open(info.url)
        elif answer == "Update" and self.may_discard():
            dlg = UpdateDialog(info, exe, self)
            if dlg.exec() == UpdateDialog.DialogCode.Accepted:
                self._saved = None               # already asked: don't ask again when closing
                self.close()
            elif dlg.error:
                inform(self, "Update", dlg.error)

    def closeEvent(self, event: QCloseEvent) -> None:
        if not self.may_discard():
            event.ignore()
            return
        self.channels.preview.hide()
        for window in (self.color_list, self.color_shift):
            if window is not None:
                window.close()
        self.jobs.wait(30_000)                # let a running export finish writing
        super().closeEvent(event)


HELP_TEXT = """\
1. File > Open a texture (PNG, TGA, JPG, BMP, TIFF...). Its colors are sorted
   into up to 8 channels automatically.

2. Adjust the channels on the left:
   - Channels: how many to sort the colors into. This replaces your edits.
   - Merge Channel / Split Channel.
   - Hover a color swatch to see it bigger, click it to highlight its pixels,
     right-click it to move it to another channel.
   - Click a channel's letter badge to change which mask color it uses.
   - Click the hex card to change the channel's color and opacity, Shift+click
     it to copy the color code, right-click it to reset. The dropper in the
     color window takes a color from the Original view.
   - Drag a channel up or down to reorder the list. The mask stays the same.

3. The tabs at the top right show the Original, the Color Map (the mask), the
   Reconstruction (the final look) and the Alpha. Turn on several to compare
   them, and drag a tab to change the order. Click a pixel in the Original to
   highlight its color, or in the other views to select its channel.
   Shift+click selects several. Click it again, beside the image, or press Esc
   to deselect.

4. The toolbar beside the tabs works on the whole image: import, export, undo,
   select similar colors or a box, list all colors, say what the alpha means.
   Other tools are on the view they change: the detail on the Color Map, Color
   Shift on the Reconstruction, the cutoff and the alpha edits on the Alpha
   view. Color Shift and Alpha edits change the selected channels, or all if
   none is selected. Hover a tool to see what it does.

5. File > Export (Ctrl+E). Import the _mask image into Unreal and paste each
   channel's color code into its material parameter.

6. File > Save project (Ctrl+S) writes a .cmap file with the texture, the
   channels and the colors. Open it later to go on, or double-click it.
   File > Use channels from a project puts its channels on another texture.

Viewport: mouse wheel zooms, middle-drag or Shift+drag pans, F fits.
Ctrl+Z undoes, Ctrl+Y redoes. Ctrl and + or - changes the UI size, with
Shift the text size."""
