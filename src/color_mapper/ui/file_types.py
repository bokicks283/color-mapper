"""file_types.py - tell Windows that .cmap files belong to Color Mapper.

How Windows knows which program opens a file type
--------------------------------------------------
The registry holds it, in a few keys under ``Software\\Classes``:

- ``.cmap`` names a *ProgID*, here ``ColorMapper.Project``: "files ending in
  .cmap are of this type".
- The ProgID says what the type is called in Explorer, which icon its files
  get (``DefaultIcon``), and which command opens them
  (``shell\\open\\command``). Windows puts the file's path where ``%1`` is.

Installers write these keys for all users, which needs admin rights. This
app has no installer, so it writes them for the current user only
(``HKEY_CURRENT_USER``), which needs no rights and never asks. The keys point
to the exe that wrote them. That's why the app writes them again on every
start while the option is on: after the exe was moved, the next start
fixes them.

Then the app tells Explorer (``SHChangeNotify``), so the icons change at
once instead of after the next sign-in.

Only the exe does this. Run from source, the "exe" would be python.exe.
"""

from __future__ import annotations

import sys
from pathlib import Path

from ..core import PROJECT_SUFFIX

PROG_ID = "ColorMapper.Project"
TYPE_NAME = "Color Mapper project"
# Where the keys go, under HKEY_CURRENT_USER. Tests use a key of their own.
CLASSES = r"Software\Classes"


def _winreg():
    import winreg                                # (Windows only)
    return winreg


def _set(path: str, value: str) -> None:
    winreg = _winreg()
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, path) as key:
        winreg.SetValueEx(key, "", 0, winreg.REG_SZ, value)


def _get(path: str) -> str | None:
    winreg = _winreg()
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            return str(winreg.QueryValueEx(key, "")[0])
    except OSError:
        return None


def _delete_tree(path: str) -> None:
    """Delete a key and everything in it (a key with subkeys can't be
    deleted in one go)."""
    winreg = _winreg()
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            while True:
                try:
                    child = winreg.EnumKey(key, 0)
                except OSError:
                    break                        # no more subkeys
                _delete_tree(rf"{path}\{child}")
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path)
    except FileNotFoundError:
        pass


def open_command(exe: Path) -> str:
    return f'"{exe}" "%1"'


def is_registered(exe: Path) -> bool:
    """Do .cmap files open with ``exe``?"""
    return (_get(rf"{CLASSES}\{PROJECT_SUFFIX}") == PROG_ID
            and _get(rf"{CLASSES}\{PROG_ID}\shell\open\command") == open_command(exe))


def register(exe: Path) -> None:
    """Make .cmap files open with ``exe``, with its icon."""
    if is_registered(exe) and _get(rf"{CLASSES}\{PROG_ID}\DefaultIcon") == f'"{exe}",0':
        return                                   # (nothing to do: Explorer needn't redraw)
    _set(rf"{CLASSES}\{PROJECT_SUFFIX}", PROG_ID)
    _set(rf"{CLASSES}\{PROG_ID}", TYPE_NAME)
    _set(rf"{CLASSES}\{PROG_ID}\DefaultIcon", f'"{exe}",0')
    _set(rf"{CLASSES}\{PROG_ID}\shell\open\command", open_command(exe))
    _tell_explorer()


def unregister() -> None:
    """Undo :func:`register`. ``.cmap`` stays alone if another program took it."""
    if _get(rf"{CLASSES}\{PROJECT_SUFFIX}") == PROG_ID:
        _delete_tree(rf"{CLASSES}\{PROJECT_SUFFIX}")
    _delete_tree(rf"{CLASSES}\{PROG_ID}")
    _tell_explorer()


def _tell_explorer() -> None:
    if sys.platform != "win32" or CLASSES != r"Software\Classes":
        return                                   # (tests don't need Explorer to redraw)
    import ctypes
    SHCNE_ASSOCCHANGED, SHCNF_IDLIST = 0x08000000, 0
    ctypes.windll.shell32.SHChangeNotify(SHCNE_ASSOCCHANGED, SHCNF_IDLIST, None, None)


def sync(exe: Path | None, on: bool) -> None:
    """Make the registry match the preference. Errors are ignored: a locked
    registry is no reason to stop the app from starting."""
    if exe is None or sys.platform != "win32":
        return
    try:
        if on:
            register(exe)
        elif _get(rf"{CLASSES}\{PROG_ID}") is not None:
            unregister()
    except OSError:
        pass
