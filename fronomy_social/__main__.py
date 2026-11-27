"""Entry point for `python -m fronomy_social`."""

import sys

from .pipeline import main

if __name__ == "__main__":
    sys.exit(main())
