"""app.py - start the Qt editor: create the application, load fonts, show the window.

Every Qt program has exactly one ``QApplication``. It owns the *event loop*:
``app.exec()`` waits for events (clicks, key presses, timers, repaint
requests), hands each to the right widget, and returns only when the last
window closes. All our code runs inside that loop, in response to events,
so anything slow must run on a worker thread (see workers.py) or the window
freezes until it's done.
"""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFontDatabase, QGuiApplication, QIcon
from PySide6.QtWidgets import QApplication

from .. import APP_NAME
from .errors import ErrorHook
from .widgets import RoundToolTips

FONT_DIR = Path(__file__).resolve().parent / "fonts"
# The app's icon, drawn by scripts/make_icon.py. The .ico holds every size.
ICON = Path(__file__).resolve().parent / "icons" / "app.ico"


def app_icon() -> QIcon:
    return QIcon(str(ICON))


def load_fonts() -> list[str]:
    """Register the bundled .ttf fonts with Qt; return the family names.

    ``addApplicationFont`` makes a font usable by name in this process only:
    nothing is installed on the user's system. The fonts are *variable*
    fonts (one file holds every weight), so "Roboto" at weight Bold works.
    """
    families: list[str] = []
    for path in sorted(FONT_DIR.glob("*.ttf")):
        font_id = QFontDatabase.addApplicationFont(str(path))
        if font_id >= 0:
            families += QFontDatabase.applicationFontFamilies(font_id)
    return families


def make_app(argv: list[str] | None = None) -> QApplication:
    """Return the QApplication, creating it on first call (tests reuse it)."""
    existing = QApplication.instance()
    if isinstance(existing, QApplication):
        return existing
    # Crisp rendering on high-DPI screens at fractional scales (125%, 150%):
    # pass the exact factor through instead of rounding it.
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(argv if argv is not None else sys.argv[:1])
    app.setApplicationName(APP_NAME)
    app.setOrganizationName("ColorMapper")
    app.setStyle("Fusion")    # a neutral base style that follows our stylesheet closely
    app.setWindowIcon(app_icon())    # the taskbar, and every window of the app
    load_fonts()
    app.installEventFilter(RoundToolTips(app))
    return app


def main(image: str | None = None) -> int:
    """Open the editor (optionally with a texture or a .cmap project) and run
    until it's closed."""
    app = make_app()
    from .main_window import MainWindow   # after the app exists (fonts loaded)
    window = MainWindow()
    # Errors nothing else handles: into error.log, and a message (errors.py).
    ErrorHook(lambda: window).install()
    window.show()
    if image:
        window.open_image(image)
    QTimer.singleShot(800, window.check_file_type)      # once the window is up
    return app.exec()
