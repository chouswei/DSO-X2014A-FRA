"""Entry script of the single exe: the frozen twin of ``python -m fra`` (GUI by default, CLI by subcommand).

No GUI toolkit is imported here; ``fra.app.run`` imports it lazily, so the CLI path stays Qt free.
"""
from __future__ import annotations

import sys

from fra.app import run

if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
