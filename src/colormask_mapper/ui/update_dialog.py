"""update_dialog.py - the window that downloads and installs an update.

The work itself is in ../updater.py; this only runs it on a worker thread and
shows how far it is. After it was accepted, the new version is already
started and the main window closes itself.
"""

from __future__ import annotations

import threading
from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QProgressBar, QWidget

from .. import updater
from . import theme
from . import widgets as W
from .dialogs import AppDialog
from .workers import JobRunner


class UpdateDialog(AppDialog):
    # Emitted on the worker thread; Qt delivers them on the GUI thread.
    _progress = Signal(int, int)         # megabytes don't fit an int: these are kilobytes
    _stage = Signal(str)

    def __init__(self, info: updater.UpdateInfo, exe: Path, parent: QWidget | None = None):
        super().__init__("Update", parent)
        self.info, self.exe = info, exe
        self.error = ""
        self._cancelled = threading.Event()      # a flag both threads can use safely
        self.text = W.label(f"Downloading version {info.latest_version}...")
        self.bar_widget = QProgressBar()
        self.bar_widget.setTextVisible(False)
        self.bar_widget.setRange(0, 0)           # "busy" until the size is known
        self.body.addWidget(self.text)
        self.body.addWidget(self.bar_widget)
        self.cancel_button = W.pill("Cancel")
        self.cancel_button.clicked.connect(self.reject)
        self.footer.addStretch(1)
        self.footer.addWidget(self.cancel_button)
        self.setMinimumWidth(theme.current()[1].px(460))
        self._progress.connect(self._show_progress)
        self._stage.connect(self._show_stage)
        self.jobs = JobRunner(self)
        self.jobs.run(self._work, lambda _r: self.accept(), self._failed)

    def _work(self) -> None:                     # (worker thread)
        def progress(done: int, total: int) -> bool:
            self._progress.emit(done // 1024, total // 1024)
            return not self._cancelled.is_set()
        new = updater.download(self.info, self.exe, progress)
        self._stage.emit("Checking the new version...")
        updater.test_run(new, self.info.latest_version)
        self._stage.emit("Installing...")
        updater.install(new, self.exe)
        try:
            updater.start(self.exe)
        except OSError as exc:
            updater.undo_install(self.exe)
            raise updater.UpdateError(f"The new version doesn't start: {exc}") from exc

    def _show_progress(self, done: int, total: int) -> None:
        self.bar_widget.setRange(0, total)
        self.bar_widget.setValue(done)
        self.text.setText(f"Downloading version {self.info.latest_version}: "
                          f"{done / 1024:.0f} of {total / 1024:.0f} MB" if total else
                          f"Downloading version {self.info.latest_version}: {done / 1024:.0f} MB")

    def _show_stage(self, text: str) -> None:
        self.text.setText(text)
        self.bar_widget.setRange(0, 0)
        self.cancel_button.setEnabled(False)     # from here on it takes only seconds
        self.bar.close_button.setEnabled(False)

    def _failed(self, exc: Exception) -> None:
        self.error = "" if self._cancelled.is_set() else str(exc)
        super().reject()

    def reject(self) -> None:
        """Cancel: tell the download to stop; _failed closes the window then."""
        if self.cancel_button.isEnabled():
            self._cancelled.set()
            self.text.setText("Cancelling...")
