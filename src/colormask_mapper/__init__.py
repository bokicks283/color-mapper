"""colormask_mapper - turn any texture into an 8-color RGBCMYWK material-ID mask.

This file makes ``src/colormask_mapper`` a Python *package* (a folder you can
``import``). It is also the **single source of truth for the version number**:

* ``pyproject.toml`` reads ``__version__`` from here when building/installing.
* ``updater.py`` compares it with the newest GitHub release.
* ``scripts/release.ps1`` rewrites this line when you cut a release.

Versions follow Semantic Versioning (https://semver.org), ``MAJOR.MINOR.PATCH``:
PATCH for bug fixes, MINOR for new features, MAJOR for breaking changes.
While MAJOR is 0, breaking changes raise MINOR instead. What counts as
breaking is listed in ``docs/PUBLISHING.md``.
"""

__version__ = "0.3.0"

# The GitHub repository ("owner/name") that releases are published to.
# The update checker asks GitHub's API for the latest release of this repo.
GITHUB_REPO = "bokicks283/colormask-mapper"

APP_NAME = "ColorMask Mapper"
