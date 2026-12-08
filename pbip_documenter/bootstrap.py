"""Application bootstrap."""

from __future__ import annotations

import sys
import typing
from collections.abc import Sequence


def main(argv: Sequence[str] | None = None) -> typing.Any:
    """Hand control to the installed CLI without modifying the environment."""
    from pbip_documenter.cli_v1 import main as cli_main

    for stream in (sys.stdout, sys.stderr):  # a project name a legacy console cannot encode must not crash a run
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    result = cli_main(argv)
    return result if isinstance(result, int) else 0
