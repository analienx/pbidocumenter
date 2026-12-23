"""Application bootstrap."""

from __future__ import annotations

import sys
import time
import typing
from collections.abc import Sequence

_PAUSE_SECONDS = 300  # an unattended run in its own console must end by itself


def _owns_console() -> bool:
    """Whether this window was opened for this run alone (a double-click) and will close with it."""
    if sys.platform != "win32":
        return False
    if not getattr(sys, "frozen", False) or not (sys.stdin and sys.stdin.isatty() and sys.stdout.isatty()):
        return False
    import ctypes

    # The one-file build is two processes, its launcher and itself. A third one is the shell or .bat that started it.
    return 0 < ctypes.windll.kernel32.GetConsoleProcessList((ctypes.c_uint * 8)(), 8) <= 2


def _wait_for_key() -> None:
    if sys.platform != "win32":
        return
    import msvcrt

    print("\n  Press any key to close this window...", flush=True)
    deadline = time.monotonic() + _PAUSE_SECONDS
    while not msvcrt.kbhit() and time.monotonic() < deadline:
        time.sleep(0.1)


def main(argv: Sequence[str] | None = None) -> typing.Any:
    """Hand control to the installed CLI without modifying the environment."""
    from pbip_documenter.cli_v1 import main as cli_main

    for stream in (sys.stdout, sys.stderr):  # a project name a legacy console cannot encode must not crash a run
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    double_clicked = not (sys.argv[1:] if argv is None else argv) and _owns_console()
    try:
        result = cli_main(argv)
    except Exception:
        if not double_clicked:
            raise
        import traceback

        traceback.print_exc()
        result = 5
    if double_clicked:  # otherwise the window vanishes with the result, and with any error
        _wait_for_key()
    return result if isinstance(result, int) else 0
