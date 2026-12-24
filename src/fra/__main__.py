"""``python -m fra``: the one entry point of the GUI and the CLI subcommand (FRA-CLI-09)."""
from __future__ import annotations

import sys

from fra import app

if __name__ == "__main__":
    sys.exit(app.run(sys.argv[1:]))
