"""__main__.py - what runs for ``python -m colormask_mapper`` and for the .exe.

Rule: **no arguments -> open the GUI; any arguments -> run the CLI.**
So teammates can double-click ColorMaskMapper.exe for the editor, or type
``ColorMaskMapper.exe texture.png -o out`` in a terminal for batch work.

The console-window trick (Windows)
----------------------------------
The .exe is built as a *console* program so terminal output works normally
(the shell waits for it and shows its prints). The downside: double-clicking
a console program opens a black console window next to the GUI.

Fix: when launching the GUI we ask Windows how many processes share our
console. If it's only us, nobody launched us from a terminal (it was a
double-click), so we hide that window. If a terminal started us, we leave
it alone.
"""

from __future__ import annotations

import sys


def _hide_own_console_window() -> None:
    """Hide the console window if this process is its only user (Windows only)."""
    if sys.platform != "win32":
        return
    try:
        import ctypes  # standard library: lets Python call Windows DLL functions

        kernel32 = ctypes.windll.kernel32
        # GetConsoleProcessList fills an array with the IDs of processes
        # attached to our console and returns how many there are.
        pids = (ctypes.c_uint32 * 4)()
        if kernel32.GetConsoleProcessList(pids, 4) == 1:
            hwnd = kernel32.GetConsoleWindow()
            if hwnd:
                ctypes.windll.user32.ShowWindow(hwnd, 0)  # 0 = SW_HIDE
    except Exception:
        pass  # purely cosmetic; never fail because of it


def main() -> int:
    if len(sys.argv) > 1:
        from .cli import main as cli_main
        return cli_main()
    _hide_own_console_window()
    from .gui import main as gui_main
    gui_main()
    return 0


if __name__ == "__main__":
    sys.exit(main())
