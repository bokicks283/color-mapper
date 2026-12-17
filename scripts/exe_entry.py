"""Entry script that PyInstaller turns into ColorMaskMapper.exe.

PyInstaller needs a plain *script* to start from. We can't hand it
``src/colormask_mapper/__main__.py`` directly: that file uses relative imports
(``from .cli import ...``), which only work when it's run as part of the
package. This tiny wrapper imports the package normally instead.
"""

import sys

from colormask_mapper.__main__ import main

if __name__ == "__main__":
    sys.exit(main())
