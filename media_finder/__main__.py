"""Allow running the finder with ``python -m media_finder``."""

import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())
