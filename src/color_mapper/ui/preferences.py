"""preferences.py - user preferences (theme, sizes, export type) and their dialog.

Preferences are stored with ``QSettings``, Qt's cross-platform settings
store. On Windows it writes to the registry under
``HKEY_CURRENT_USER\\Software\\ColorMapper``, so they survive updates
and don't need a file next to the exe. Before 1.0 the app was called
ColorMask Mapper: its preferences are copied over once (:func:`take_over_old`). Tests pass their own ``QSettings``
pointing at a temporary .ini file, so they never touch the real registry.
"""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QWidget

from .. import updater
from ..core import IMAGE_FORMATS
from ..palette import CODE_STYLES
from . import file_types
from .dialogs import AppDialog, form_grid
from .theme import THEMES, Metrics, Palette
from .widgets import PillSelect, Stepper, Toggle

ORG = APP = "ColorMapper"
OLD_NAME = "ColorMaskMapper"                     # the app's name before 1.0


def take_over_old(new: QSettings, old: QSettings) -> bool:
    """Copy the preferences of ColorMask Mapper, if there are none of our
    own yet. Returns whether anything was copied. The old ones stay, so
    0.x copies keep theirs."""
    if new.allKeys() or not old.allKeys():
        return False
    for key in old.allKeys():
        new.setValue(key, old.value(key))
    new.sync()
    return True


def default_settings() -> QSettings:
    store = QSettings(ORG, APP)
    take_over_old(store, QSettings(OLD_NAME, OLD_NAME))
    return store


class Prefs:
    """Typed access to the stored preferences, with defaults.

    ``QSettings.value`` returns whatever was stored (often a string, since
    the registry and .ini files store text), so every getter converts and
    clamps to a safe range: a hand-edited registry value can't break the app.
    """

    def __init__(self, store: QSettings | None = None):
        self.store = store or default_settings()

    def _get(self, key: str, default):
        return self.store.value(key, default)

    def _num(self, key: str, default: int, lo: int, hi: int) -> int:
        try:
            return max(lo, min(hi, int(str(self._get(key, default)))))
        except (TypeError, ValueError):
            return default

    # -- look ---------------------------------------------------------------
    @property
    def theme(self) -> str:
        value = str(self._get("theme", "dark"))
        return value if value in THEMES else "dark"

    @theme.setter
    def theme(self, value: str) -> None:
        self.store.setValue("theme", value)

    @property
    def font_percent(self) -> int:
        return self._num("font_percent", 100, 70, 200)

    @font_percent.setter
    def font_percent(self, value: int) -> None:
        self.store.setValue("font_percent", int(value))

    @property
    def ui_percent(self) -> int:
        return self._num("ui_percent", 100, 60, 200)

    @ui_percent.setter
    def ui_percent(self, value: int) -> None:
        self.store.setValue("ui_percent", int(value))

    def palette(self) -> Palette:
        return THEMES[self.theme]

    def metrics(self) -> Metrics:
        return Metrics(ui_scale=self.ui_percent / 100, font_scale=self.font_percent / 100)

    @property
    def code_style(self) -> str:
        """How color codes are shown and copied (a key of palette.CODE_STYLES)."""
        value = str(self._get("code_style", "hex"))
        return value if value in CODE_STYLES else "hex"

    @code_style.setter
    def code_style(self, value: str) -> None:
        self.store.setValue("code_style", value)

    # -- work ---------------------------------------------------------------
    @property
    def export_format(self) -> str:
        """Default export file type for images that have no project yet."""
        value = str(self._get("export_format", "png")).lower()
        return value if value in IMAGE_FORMATS else "png"

    @export_format.setter
    def export_format(self, value: str) -> None:
        self.store.setValue("export_format", value)

    @property
    def export_files(self) -> set[str]:
        """Which files the Export window has ticked (names from dialogs.EXPORT_FILES)."""
        return {name for name in str(self._get("export_files", "mask")).split("+") if name}

    @export_files.setter
    def export_files(self, names: set[str]) -> None:
        self.store.setValue("export_files", "+".join(sorted(names)))

    @property
    def sidebar_width(self) -> int:
        """Width of the channel sidebar in pixels; 0 = as narrow as fits."""
        return self._num("sidebar_width", 0, 0, 10_000)

    @sidebar_width.setter
    def sidebar_width(self, value: int) -> None:
        self.store.setValue("sidebar_width", int(value))

    @property
    def tab_order(self) -> list[str]:
        """The views' tabs from left to right. May be incomplete (see toolbar.TabBar)."""
        return str(self._get("tab_order", "")).split("+")

    @tab_order.setter
    def tab_order(self, names: list[str]) -> None:
        self.store.setValue("tab_order", "+".join(names))

    @property
    def stacked_views(self) -> bool:
        """With two views on: one above the other instead of side by side."""
        return bool(self._num("stacked_views", 0, 0, 1))

    @stacked_views.setter
    def stacked_views(self, on: bool) -> None:
        self.store.setValue("stacked_views", int(on))

    @property
    def file_type(self) -> str:
        """Should .cmap files open with this app? "on", "off", or "" while
        the user wasn't asked yet (see ui/file_types.py)."""
        value = str(self._get("file_type", ""))
        return value if value in ("on", "off") else ""

    @file_type.setter
    def file_type(self, value: str) -> None:
        self.store.setValue("file_type", value)

    @property
    def last_dir(self) -> str:
        return str(self._get("last_dir", ""))

    @last_dir.setter
    def last_dir(self, value: str) -> None:
        self.store.setValue("last_dir", value)


class PreferencesDialog(AppDialog):
    """Edit the preferences. Changes are applied live (``on_change``) and
    kept on OK; Cancel restores the values the dialog started with."""

    def __init__(self, prefs: Prefs, on_change: Callable[[], None],
                 parent: QWidget | None = None):
        super().__init__("Preferences", parent)
        self.prefs = prefs
        self.on_change = on_change
        self._start = (prefs.theme, prefs.font_percent, prefs.ui_percent, prefs.export_format,
                       prefs.code_style)

        self.theme_box = PillSelect(["Dark", "Light"], prefs.theme.capitalize(),
                                    tooltip="The colors of the app")
        self.font_box = Stepper("", 70, 200, prefs.font_percent, step=10, suffix=" %",
                                tooltip="Only the text (Ctrl+Shift and + or -)")
        self.ui_box = Stepper("", 60, 200, prefs.ui_percent, step=10, suffix=" %",
                              tooltip="Everything, text included (Ctrl and + or -)")
        self.code_box = PillSelect(
            list(CODE_STYLES.values()), CODE_STYLES[prefs.code_style],
            tooltip="How color codes are shown and copied.\nThe last two of 8 digits are the alpha, "
                    "as in Unreal (FF = solid).\nA channel that isn't solid always shows them.")
        self.fmt_box = PillSelect([f.upper() for f in IMAGE_FORMATS], prefs.export_format.upper(),
                                  tooltip="The file type the Export window starts with")
        self.file_box = Toggle(
            "Open .cmap files with this app", prefs.file_type == "on",
            tooltip="Project files then show this app's icon and open with a double-click.\n"
                    "Only for your Windows user, and only for the exe.")
        self.file_box.setEnabled(updater.running_exe() is not None)
        self.body.addLayout(form_grid([("Theme", self.theme_box), ("Text size", self.font_box),
                                       ("UI size (zoom)", self.ui_box),
                                       ("Color codes", self.code_box),
                                       ("Default export type", self.fmt_box),
                                       ("Project files", self.file_box)]))
        self.add_buttons()

        self.theme_box.currentTextChanged.connect(self._apply)
        self.font_box.valueChanged.connect(self._apply)
        self.ui_box.valueChanged.connect(self._apply)
        self.fmt_box.currentTextChanged.connect(self._apply)
        self.code_box.currentTextChanged.connect(self._apply)

    def _apply(self, *_args) -> None:
        self.prefs.theme = self.theme_box.currentText().lower()
        self.prefs.font_percent = self.font_box.value()
        self.prefs.ui_percent = self.ui_box.value()
        self.prefs.export_format = self.fmt_box.currentText().lower()
        self.prefs.code_style = next(k for k, v in CODE_STYLES.items()
                                     if v == self.code_box.currentText())
        self.on_change()
        self.apply_theme()                       # this window follows along
        self.theme_box.refresh()
        self.fmt_box.refresh()
        self.code_box.refresh()
        self.adjustSize()

    def accept(self) -> None:
        # Only on OK: this one changes Windows, not just the app.
        on = self.file_box.isChecked()
        if self.file_box.isEnabled() and (self.prefs.file_type == "on") != on:
            self.prefs.file_type = "on" if on else "off"
            file_types.sync(updater.running_exe(), on)
        super().accept()

    def reject(self) -> None:
        theme, font, ui, fmt, self.prefs.code_style = self._start
        self.prefs.theme, self.prefs.font_percent = theme, font
        self.prefs.ui_percent, self.prefs.export_format = ui, fmt
        self.on_change()
        super().reject()
