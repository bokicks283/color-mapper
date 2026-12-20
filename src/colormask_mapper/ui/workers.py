"""workers.py - run slow work (open, Auto Assign, export, rendering) off the GUI thread.

Why: Qt redraws the window and reacts to clicks on the *GUI thread*. If that
thread spends 5 seconds grouping an 8k texture, the window freezes for 5
seconds ("Not responding"). So slow functions run on a worker thread from
Qt's shared ``QThreadPool``, and their result is handed back to the GUI
thread with a signal.

The rule that keeps this safe: while a job runs, the window doesn't let the
user change the project (``busyChanged`` disables the controls), so the
worker is the only code touching the project. Widgets themselves are only
ever touched on the GUI thread, in the ``on_done`` callback.
"""

from __future__ import annotations

import traceback
from typing import Any, Callable

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal
from shiboken6 import isValid


class _JobSignals(QObject):
    # Emitted on the worker thread. Because this QObject lives on the GUI
    # thread, Qt *queues* the call and runs the slots on the GUI thread.
    done = Signal(object)
    failed = Signal(object)


class _Job(QRunnable):
    def __init__(self, fn: Callable[[], Any]):
        super().__init__()
        self.fn = fn
        self.signals = _JobSignals()

    def run(self) -> None:          # runs on a worker thread
        try:
            result = self.fn()
        except Exception as exc:     # hand every error to the GUI, never crash the thread
            exc.__traceback_text__ = traceback.format_exc()  # type: ignore[attr-defined]
            self.signals.failed.emit(exc)
        else:
            self.signals.done.emit(result)


class JobRunner(QObject):
    """Runs one job at a time and reports when it's busy.

    ``busyChanged(True)`` is emitted when a job starts and ``False`` when it
    ends; ``finished`` after the job's own callback ran (tests wait on it).
    """

    busyChanged = Signal(bool)
    finished = Signal()

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self.pool = QThreadPool.globalInstance()
        self._job: _Job | None = None
        self.label = ""

    @property
    def busy(self) -> bool:
        return self._job is not None

    def run(self, fn: Callable[[], Any], on_done: Callable[[Any], None],
            on_error: Callable[[Exception], None], label: str = "Working...") -> bool:
        """Start ``fn()`` on a worker thread. Returns False if a job is
        already running (the caller should simply try again later)."""
        if self._job is not None:
            return False
        job = _Job(fn)
        self._job = job              # keep a reference while it runs
        self.label = label

        def finish(callback: Callable, value: Any) -> None:
            if not isValid(self):        # the window was closed meanwhile
                return
            self._job = None
            self.busyChanged.emit(False)
            try:
                callback(value)
            finally:
                self.finished.emit()

        job.signals.done.connect(lambda result: finish(on_done, result))
        job.signals.failed.connect(lambda exc: finish(on_error, exc))
        self.busyChanged.emit(True)
        self.pool.start(job)
        return True

    def wait(self, msecs: int = 60_000) -> bool:
        """Block until all jobs are done (for closing the window and tests)."""
        return self.pool.waitForDone(msecs)
