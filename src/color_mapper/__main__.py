"""__main__.py - what runs for ``python -m color_mapper`` and for the .exe.

Rule: **no arguments, or a single .cmap project -> open the editor window;
anything else -> run the CLI.** So people can double-click ColorMapper.exe
or a project file for the editor, or type ``ColorMapper.exe texture.png -o out``
in a terminal for batch work. (Double-clicking a .cmap makes Windows start
``ColorMapper.exe "C:\\...\\crate.cmap"``, see ui/file_types.py.)

One exe, no console window (Windows)
------------------------------------
Windows programs are built either as *console* programs (Windows gives them a
black terminal window) or as *GUI* programs (no terminal). Up to 0.2 the exe
was a console program that tried to hide its own window on double-click.
That didn't work in the one-file exe: it runs as two processes (PyInstaller's
small unpacker plus Python), both attached to the console, so the "am I the
only one here?" check never said yes. The window stayed, and closing it
killed the editor.

Now the exe is built as a GUI program (PyInstaller ``--windowed``), so a
double-click never shows a terminal. A GUI program starts with no standard
output at all (``sys.stdout`` is None), so when it's run *with arguments*
from a terminal, :func:`_attach_parent_console` asks Windows to attach it to
the terminal that started it and reopens the output streams on it. (That
terminal is our *grandparent*: the one-file exe's unpacker sits in between.) The CLI's
prints then appear in that terminal as before.

One quirk of GUI programs: PowerShell and cmd don't wait for them, so the
prompt can come back before the output has finished printing. To make the
terminal wait, pipe the output (``ColorMapper.exe tex.png | Out-Host``),
or use ``Start-Process -Wait``.
"""

from __future__ import annotations

import sys


def _ancestor_pids(limit: int) -> list[int]:
    """Process IDs of our parent, grandparent, ... (at most ``limit``; Windows).

    Windows has no "parent of process X" call, but a *Toolhelp snapshot*
    lists every running process with its parent's ID, so we look ours up,
    then our parent's, and so on.
    """
    import ctypes
    from ctypes import wintypes

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
                    ("th32ProcessID", wintypes.DWORD), ("th32DefaultHeapID", ctypes.c_size_t),
                    ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                    ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", ctypes.c_long),
                    ("dwFlags", wintypes.DWORD), ("szExeFile", ctypes.c_wchar * 260)]

    kernel32 = ctypes.windll.kernel32
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    snapshot = kernel32.CreateToolhelp32Snapshot(0x2, 0)    # 0x2 = all processes
    parent_of: dict[int, int] = {}
    entry = PROCESSENTRY32W()
    entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
    try:
        ok = kernel32.Process32FirstW(wintypes.HANDLE(snapshot), ctypes.byref(entry))
        while ok:
            parent_of[entry.th32ProcessID] = entry.th32ParentProcessID
            ok = kernel32.Process32NextW(wintypes.HANDLE(snapshot), ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(wintypes.HANDLE(snapshot))
    chain, pid = [], kernel32.GetCurrentProcessId()
    while len(chain) < limit and parent_of.get(pid):
        pid = parent_of[pid]
        chain.append(pid)
    return chain


def _attach_parent_console() -> None:
    """Send print() output to the terminal that started us, if any (Windows).

    Only needed when Python has no stdout/stderr, i.e. in the windowed exe.
    When output is redirected to a file or pipe, Windows already hands us
    those handles and nothing needs doing.
    """
    if sys.platform != "win32" or (sys.stdout is not None and sys.stderr is not None):
        return
    try:
        import ctypes  # standard library: lets Python call Windows DLL functions

        kernel32 = ctypes.windll.kernel32
        # The one-file exe runs Python as a child of PyInstaller's unpacker,
        # which has no console of its own; the terminal is one level further
        # up. So try our parent, then its parent, and so on.
        attached = False
        for pid in _ancestor_pids(limit=4):
            if kernel32.AttachConsole(pid):
                attached = True
                break
        if not attached:
            return              # started without a terminal (e.g. from a shortcut)
        # "CONOUT$" is Windows' name for "the console's output".
        # line buffering = each line appears as soon as it's printed.
        if sys.stdout is None:
            sys.stdout = open("CONOUT$", "w", encoding="utf-8", buffering=1)
        if sys.stderr is None:
            sys.stderr = open("CONOUT$", "w", encoding="utf-8", buffering=1)
        # The shell printed its prompt already (it didn't wait for us), so
        # start on a fresh line.
        sys.stdout.write("\n")
    except Exception:
        pass                    # output is a nicety; never fail because of it


def opens_editor(args: list[str]) -> bool:
    """Does this command line mean "open the editor"?"""
    from .core import PROJECT_SUFFIX
    return not args or (len(args) == 1 and args[0].lower().endswith(PROJECT_SUFFIX))


def main() -> int:
    args = sys.argv[1:]
    if not opens_editor(args):
        _attach_parent_console()
        from .cli import main as cli_main
        return cli_main()
    from .ui.app import main as gui_main      # the Qt editor
    return gui_main(args[0] if args else None)


if __name__ == "__main__":
    sys.exit(main())
