"""errors.py - errors nobody expected: write them down and say so.

The exe is a windowed program without a console. An error that no code
handles would normally be printed to the console, which doesn't exist, so it
would vanish: the app carries on, maybe half-broken, and nobody knows why.

:class:`ErrorHook` replaces Python's ``sys.excepthook``, the function that
gets every such error (also those raised in Qt's callbacks, such as a
button's click). It writes the details to ``error.log`` and shows a message
with buttons to copy them or open the log's folder. A second error while the
message is open only goes into the log, so a broken loop can't open hundreds
of windows.
"""

from __future__ import annotations

import datetime
import os
import sys
import traceback
from collections.abc import Callable
from pathlib import Path
from types import TracebackType

from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QWidget

from .. import APP_NAME, __version__

LOG_NAME = "error.log"
LOG_LIMIT = 256 * 1024          # bytes; older entries are dropped beyond this


def log_folder() -> Path:
    """``%LOCALAPPDATA%\\ColorMapper``, where Windows keeps a user's app data."""
    return Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "ColorMapper"


def log_error(details: str, folder: Path | None = None) -> Path | None:
    """Add an entry to the log; return its path (None if it can't be written)."""
    folder = folder or log_folder()
    path = folder / LOG_NAME
    stamp = datetime.datetime.now().isoformat(timespec="seconds")
    entry = f"=== {stamp}  {APP_NAME} {__version__}\n{details.rstrip()}\n\n"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        old = path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""
        text = old + entry
        if len(text) > LOG_LIMIT:                # keep the newest entries
            text = text[-LOG_LIMIT:]
            text = text[text.find("=== "):]
        path.write_text(text, encoding="utf-8")
        return path
    except OSError:
        return None


class ErrorHook:
    """Install with :meth:`install`. ``parent`` gives the window the message
    belongs to (it can change, or not exist yet)."""

    def __init__(self, parent: Callable[[], QWidget | None], folder: Path | None = None):
        self.parent, self.folder = parent, folder
        self.showing = False
        self.shown = 0                           # (for tests)

    def install(self) -> None:
        sys.excepthook = self.handle

    def handle(self, kind: type[BaseException], exc: BaseException,
               tb: TracebackType | None) -> None:
        if issubclass(kind, KeyboardInterrupt):  # Ctrl+C in a terminal: just stop
            sys.__excepthook__(kind, exc, tb)
            return
        details = "".join(traceback.format_exception(kind, exc, tb))
        if sys.stderr is not None:               # (from source, show it there too)
            sys.stderr.write(details)
        path = log_error(details, self.folder)
        if self.showing:
            return
        self.showing = True
        try:
            self.shown += 1
            self.tell(f"{kind.__name__}: {exc}", details, path)
        finally:
            self.showing = False

    def tell(self, short: str, details: str, path: Path | None) -> None:
        from .dialogs import choose               # (dialogs needs a QApplication)
        where = f"\n\nThe details are in {path}." if path else ""
        answer = choose(self.parent(), "Something went wrong",
                        "Something went wrong. Your work is still open: save the project as a new "
                        f"file to be safe.\n\n{short}{where}",
                        ["Open log folder", "Copy details", "OK"])
        if answer == "Copy details":
            QGuiApplication.clipboard().setText(details)
        elif answer == "Open log folder" and path is not None and sys.platform == "win32":
            os.startfile(path.parent)            # (opens it in Explorer)
