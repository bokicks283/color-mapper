"""preferences.py - user preferences (theme, sizes, export type) and their dialog.

Preferences are stored with ``QSettings``, Qt's cross-platform settings
store. On Windows it writes to the registry under
``HKEY_CURRENT_USER\\Software\\ColorMaskMapper``, so they survive updates
and don't need a file next to the exe. Tests pass their own ``QSettings``
pointing at a temporary .ini file, so they never touch the real registry.
"""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFormLayout, QSpinBox,
                               QVBoxLayout, QWidget)

from ..core import IMAGE_FORMATS
from .theme import THEMES, Metrics, Palette

ORG = APP = "ColorMaskMapper"


def default_settings() -> QSettings:
    return QSettings(ORG, APP)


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
        value = str(self._get("theme", "light"))
        return value if value in THEMES else "light"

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
    def sidebar_width(self) -> int:
        """Width of the channel sidebar in pixels; 0 = as narrow as fits."""
        return self._num("sidebar_width", 0, 0, 10_000)

    @sidebar_width.setter
    def sidebar_width(self, value: int) -> None:
        self.store.setValue("sidebar_width", int(value))

    @property
    def last_dir(self) -> str:
        return str(self._get("last_dir", ""))

    @last_dir.setter
    def last_dir(self, value: str) -> None:
        self.store.setValue("last_dir", value)


class PreferencesDialog(QDialog):
    """Edit the preferences. Changes are applied live (``on_change``) and
    kept on OK; Cancel restores the values the dialog started with."""

    def __init__(self, prefs: Prefs, on_change: Callable[[], None],
                 parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("Preferences")
        self.prefs = prefs
        self.on_change = on_change
        self._start = (prefs.theme, prefs.font_percent, prefs.ui_percent, prefs.export_format)

        self.theme_box = QComboBox()
        self.theme_box.addItems(["Light", "Dark"])
        self.theme_box.setCurrentIndex(0 if prefs.theme == "light" else 1)
        self.font_box = QSpinBox()
        self.font_box.setRange(70, 200)
        self.font_box.setSingleStep(10)
        self.font_box.setSuffix(" %")
        self.font_box.setValue(prefs.font_percent)
        self.ui_box = QSpinBox()
        self.ui_box.setRange(60, 200)
        self.ui_box.setSingleStep(10)
        self.ui_box.setSuffix(" %")
        self.ui_box.setValue(prefs.ui_percent)
        self.fmt_box = QComboBox()
        self.fmt_box.addItems([f.upper() for f in IMAGE_FORMATS])
        self.fmt_box.setCurrentText(prefs.export_format.upper())

        form = QFormLayout()
        form.addRow("Theme", self.theme_box)
        form.addRow("Font size", self.font_box)
        form.addRow("UI size (zoom)", self.ui_box)
        form.addRow("Default export type", self.fmt_box)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok |
                                   QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(buttons)

        self.theme_box.currentIndexChanged.connect(self._apply)
        # editingFinished / valueChanged: spin boxes apply as you click the arrows.
        self.font_box.valueChanged.connect(self._apply)
        self.ui_box.valueChanged.connect(self._apply)
        self.fmt_box.currentTextChanged.connect(self._apply)

    def _apply(self, *_args) -> None:
        self.prefs.theme = "light" if self.theme_box.currentIndex() == 0 else "dark"
        self.prefs.font_percent = self.font_box.value()
        self.prefs.ui_percent = self.ui_box.value()
        self.prefs.export_format = self.fmt_box.currentText().lower()
        self.on_change()

    def reject(self) -> None:
        theme, font, ui, fmt = self._start
        self.prefs.theme, self.prefs.font_percent = theme, font
        self.prefs.ui_percent, self.prefs.export_format = ui, fmt
        self.on_change()
        super().reject()
