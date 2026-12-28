"""``python -m fastmrz``: the same as the ``fastmrz`` command."""
import sys

from .cli import main

sys.exit(main())
