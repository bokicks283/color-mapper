"""updater.py - find, download and install a newer version from GitHub Releases.

How this fits in
----------------
Every release is published on GitHub (``scripts/release.ps1`` does it) with a
tag like ``v1.2.0`` and the .exe attached. GitHub exposes the newest release at
a public JSON endpoint::

    https://api.github.com/repos/<owner>/<repo>/releases/latest

We fetch that, compare its tag with our own ``__version__``, and if it's newer
the GUI/CLI tells the user. Nothing is downloaded or replaced until the user
says so.

Replacing a program while it runs
---------------------------------
Windows won't let anyone overwrite or delete an .exe that's running, but it
does allow *renaming* it. So the editor updates itself like this:

1. :func:`download` the new exe next to the old one, as ``....new.exe``, and
   compare its SHA-256 checksum with the one published in the release. A
   broken or tampered download has a different checksum and is thrown away.
2. :func:`test_run` it once with ``--version``.
3. :func:`install`: rename the running exe to ``....old.exe`` and the new one
   to the real name. If the second rename fails, the first is undone.
4. :func:`start` the new version and quit. On its next start the app deletes
   the ``.old.exe`` (:func:`clean_up`), which isn't running anymore by then.

When that can't work (:func:`why_not_here`), the GUI opens the release page
in the browser instead.

Only the standard library is used (``urllib``), so this adds no dependency.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from . import GITHUB_REPO, __version__

API_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{GITHUB_REPO}/releases/latest"
EXE_NAME = "ColorMapper.exe"                     # as uploaded by release.ps1...
CHECKSUM_NAME = EXE_NAME + ".sha256"             # ...with its checksum next to it
# Before 1.0 the app was called ColorMask Mapper, and those copies look for
# this name. release.ps1 uploads the same exe under it too, so they can update.
OLD_EXE_NAME = "ColorMaskMapper.exe"


class UpdateError(Exception):
    """The update didn't work. The message says why, in words for the user."""


@dataclass
class UpdateInfo:
    latest_version: str
    url: str                  # release page a person can open in the browser
    notes: str                # release notes (markdown) - may be empty
    exe_url: str = ""         # direct downloads ("" if the release has no such file)
    checksum_url: str = ""


def parse_version(text: str) -> tuple[int, ...]:
    """``"v1.10.2"`` -> ``(1, 10, 2)``.

    Comparing tuples compares element by element, so ``(1, 10, 2) > (1, 9, 9)``
    is True - unlike comparing the strings, where "1.10" < "1.9"!
    Anything after the numbers (e.g. "-beta") is ignored.
    """
    m = re.match(r"^\s*v?(\d+(?:\.\d+)*)", text)
    if not m:
        raise ValueError(f"Not a version: {text!r}")
    return tuple(int(p) for p in m.group(1).split("."))


def is_newer(candidate: str, current: str = __version__) -> bool:
    """True if ``candidate`` is a higher version than ``current``."""
    a, b = parse_version(candidate), parse_version(current)
    # Pad with zeros so "1.2" and "1.2.0" compare equal.
    width = max(len(a), len(b))
    return a + (0,) * (width - len(a)) > b + (0,) * (width - len(b))


def fetch_latest(timeout: float = 4.0) -> dict:
    """Download the latest-release JSON from GitHub. Raises on network errors."""
    req = urllib.request.Request(API_URL, headers={
        "Accept": "application/vnd.github+json",
        # GitHub's API requires a User-Agent; a generic tool name is enough.
        "User-Agent": f"color-mapper/{__version__}",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.load(resp)


def check_for_update(timeout: float = 4.0, fetch=fetch_latest) -> UpdateInfo | None:
    """Return :class:`UpdateInfo` if a newer release exists, else None.

    Args:
        timeout: Seconds to wait for GitHub before giving up.
        fetch: The function that downloads the JSON. Tests pass a fake one
            here ("dependency injection") so they never touch the network.

    Raises:
        OSError / ValueError: if GitHub can't be reached or answers oddly.
            Callers decide whether to show or ignore that.
    """
    data = fetch(timeout=timeout)
    tag = data.get("tag_name", "")
    if tag and is_newer(tag):
        files = {a.get("name"): a.get("browser_download_url") or "" for a in data.get("assets") or []}
        return UpdateInfo(
            exe_url=files.get(EXE_NAME, ""),
            checksum_url=files.get(CHECKSUM_NAME, ""),
            latest_version=tag.lstrip("v"),
            url=data.get("html_url") or RELEASES_PAGE,
            notes=data.get("body") or "",
        )
    return None


def check_quietly(timeout: float = 3.0) -> UpdateInfo | None:
    """Like :func:`check_for_update` but never raises (offline? just None)."""
    try:
        return check_for_update(timeout=timeout)
    except (OSError, ValueError, urllib.error.URLError):
        return None


# ---------------------------------------------------------------------------
# Installing
# ---------------------------------------------------------------------------

def running_exe() -> Path | None:
    """The .exe we're running as, or None when running from source.
    (PyInstaller sets ``sys.frozen`` in the programs it builds.)"""
    return Path(sys.executable) if getattr(sys, "frozen", False) else None


def _side_file(exe: Path, kind: str) -> Path:
    """``Tool.exe`` -> ``Tool.new.exe`` / ``Tool.old.exe``, in the same folder:
    renaming is only instant (all or nothing) within one drive."""
    return exe.with_name(f"{exe.stem}.{kind}{exe.suffix}")


def why_not_here(info: UpdateInfo, exe: Path | None) -> str:
    """Why this copy can't update itself, or "" if it can."""
    if exe is None:
        return "The app is running from its source code."
    if not (info.exe_url.startswith("https://") and info.checksum_url.startswith("https://")):
        return "This release has no checksum to verify the download with."
    try:                                         # the only sure test is to try
        with tempfile.TemporaryFile(dir=exe.parent):
            pass
    except OSError:
        return f"The folder {exe.parent} is read-only."
    return ""


def open_url(url: str):
    """Open a URL for reading; a context manager like ``open``."""
    req = urllib.request.Request(url, headers={"User-Agent": f"color-mapper/{__version__}"})
    return urllib.request.urlopen(req, timeout=30)


def download(info: UpdateInfo, exe: Path, progress: Callable[[int, int], bool],
             opener: Callable = open_url) -> Path:
    """Download the new version next to ``exe`` and verify it; return its path.

    Args:
        progress: Called with (bytes so far, total bytes or 0). Returning
            False cancels the download.
        opener: What opens a URL. Tests pass a fake one.

    Raises:
        UpdateError: cancelled, network trouble, or a wrong checksum. No file
            is left behind in that case.
    """
    target = _side_file(exe, "new")
    try:
        with opener(info.checksum_url) as resp:
            # The file holds "<64 hex digits>  ColorMapper.exe".
            words = resp.read(1000).decode("ascii", "replace").split()
        expected = words[0].lower() if words else ""
        if not re.fullmatch(r"[0-9a-f]{64}", expected):
            raise UpdateError("The release's checksum file can't be read.")
        digest, done = hashlib.sha256(), 0
        with opener(info.exe_url) as resp, open(target, "wb") as out:
            total = int(resp.headers.get("Content-Length") or 0)
            while block := resp.read(256 * 1024):
                out.write(block)
                digest.update(block)
                done += len(block)
                if not progress(done, total):
                    raise UpdateError("Cancelled.")
        if digest.hexdigest() != expected:
            raise UpdateError("The download is damaged (its checksum is wrong). "
                              "Nothing was changed. Please try again later.")
    except UpdateError:
        _delete(target)
        raise
    except (OSError, ValueError) as exc:         # URLError is an OSError
        _delete(target)
        raise UpdateError(f"The download failed: {exc}") from exc
    return target


def test_run(new: Path, version: str) -> None:
    """Start the new exe once with ``--version``, before relying on it."""
    try:
        out = subprocess.run([str(new), "--version"], capture_output=True, text=True, timeout=120,
                             env=_clean_env(), creationflags=_NO_WINDOW).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        _delete(new)
        raise UpdateError(f"The new version doesn't start: {exc}") from exc
    if version not in out:
        _delete(new)
        raise UpdateError("The new version didn't answer as expected. Nothing was changed.")


def install(new: Path, exe: Path, rename: Callable[[Path, Path], None] | None = None) -> None:
    """Put ``new`` in the place of the (running) ``exe``.

    If that fails, ``exe`` is put back, so there's always a working program
    under the usual name. ``rename`` is replaced in tests.
    """
    move = rename or _rename
    old = _side_file(exe, "old")
    try:
        old.unlink(missing_ok=True)
        move(exe, old)
        try:
            move(new, exe)
        except OSError:
            move(old, exe)
            raise
    except OSError as exc:
        _delete(new)
        raise UpdateError(f"The files couldn't be replaced: {exc}") from exc


def undo_install(exe: Path) -> None:
    """Go back to the previous version (the new one didn't start)."""
    old = _side_file(exe, "old")
    if old.exists():
        exe.unlink(missing_ok=True)
        _rename(old, exe)


def start(exe: Path) -> None:
    """Start ``exe`` independently of this process."""
    subprocess.Popen([str(exe)], env=_clean_env(), cwd=str(exe.parent), close_fds=True)


def clean_up(exe: Path | None, patience: float = 20.0) -> None:
    """Delete what an earlier update left behind. The old version may still be
    shutting down, so keep trying for ``patience`` seconds."""
    if exe is None:
        return
    until = time.monotonic() + patience
    for path in (_side_file(exe, "old"), _side_file(exe, "new")):
        while path.exists():
            _delete(path)
            if not path.exists() or time.monotonic() > until:
                break
            time.sleep(0.5)


_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)          # (Windows only)


def _clean_env() -> dict[str, str]:
    """The environment for a program that isn't part of this one.

    The one-file exe unpacks itself to a temp folder and tells its child
    processes about it through environment variables. A new version must
    unpack its own files instead; PyInstaller has this variable for that.
    """
    return {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}


def _rename(a: Path, b: Path) -> None:
    """Rename, trying for a few seconds: virus scanners often hold a fresh
    .exe open for a moment."""
    for attempt in range(10):
        try:
            a.rename(b)
            return
        except PermissionError:
            if attempt == 9:
                raise
            time.sleep(0.5)


def _delete(path: Path) -> None:
    with contextlib.suppress(OSError):
        path.unlink(missing_ok=True)
