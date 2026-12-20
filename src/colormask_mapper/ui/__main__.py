"""``python -m colormask_mapper.ui [image]`` opens the Qt editor."""

import sys

from .app import main

if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else None))
