"""updater.py - "is there a newer version?" check using GitHub Releases.

How this fits in
----------------
Every release is published on GitHub (``scripts/release.ps1`` does it) with a
tag like ``v1.2.0`` and the .exe attached. GitHub exposes the newest release at
a public JSON endpoint::

    https://api.github.com/repos/<owner>/<repo>/releases/latest

We fetch that, compare its tag with our own ``__version__``, and if it's newer
the GUI/CLI tells the user and offers the download page. We never download or
replace files automatically: the user stays in control.

Only the standard library is used (``urllib``), so this adds no dependency.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass

from . import GITHUB_REPO, __version__

API_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{GITHUB_REPO}/releases/latest"


@dataclass
class UpdateInfo:
    latest_version: str
    url: str          # release page a person can open in the browser
    notes: str        # release notes (markdown) - may be empty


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
        "User-Agent": f"colormask-mapper/{__version__}",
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
        return UpdateInfo(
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
