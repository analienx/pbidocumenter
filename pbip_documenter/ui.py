"""Terminal output: colour and Unicode only where the stream can show them, plain ASCII everywhere else.

One ``Console`` per stream, decided once. Output that is captured (a pipe, a file, the generator's output read back
by the wrapper) is always plain, so ``ERROR [CODE]: message`` lines stay parseable and logs hold no escape codes.
Standard library only.
"""

from __future__ import annotations

import os
import shutil
import sys
import textwrap
from collections.abc import Mapping, Sequence
from typing import TextIO

_STYLES = {"bold": "1", "dim": "2", "red": "31", "green": "32", "yellow": "33", "cyan": "36"}
# name: (Unicode, ASCII). The ASCII column is what a cp437/cp1252 console or a log file gets.
_GLYPHS = {
    "ok": ("√", "+"),  # square root sign: in Consolas, Cascadia and code page 437
    "fail": ("×", "x"),
    "warn": ("!", "!"),
    "dot": ("·", "|"),
    "arrow": ("→", "->"),
}
_ART = (
    "██████╗ ██████╗ ██╗██████╗",
    "██╔══██╗██╔══██╗██║██╔══██╗",
    "██████╔╝██████╔╝██║██████╔╝",
    "██╔═══╝ ██╔══██╗██║██╔═══╝",
    "██║     ██████╔╝██║██║",
    "╚═╝     ╚═════╝ ╚═╝╚═╝",
)


def plural(count: int, noun: str) -> str:
    """``1 owner area`` / ``2 owner areas``."""
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


def _enable_vt(stream: TextIO) -> bool:
    """Ask a Windows console to understand colour codes; True where that is not needed."""
    if sys.platform != "win32":
        return True
    try:
        import ctypes

        kernel = ctypes.windll.kernel32
        handle = kernel.GetStdHandle(-12 if stream is sys.stderr else -11)
        mode = ctypes.c_ulong()
        return bool(kernel.GetConsoleMode(handle, ctypes.byref(mode)) and kernel.SetConsoleMode(handle, mode.value | 4))
    except (AttributeError, OSError):
        return False


def _encodable(stream: TextIO) -> bool:
    encoding = getattr(stream, "encoding", None)
    if not encoding:
        return False
    try:
        ("".join(g[0] for g in _GLYPHS.values()) + "".join(_ART)).encode(encoding)
    except (UnicodeEncodeError, LookupError):
        return False
    return True


class Console:
    """Writes to one stream and knows what that stream can show."""

    def __init__(self, stream: TextIO | None = None, env: Mapping[str, str] | None = None, force: bool = False) -> None:
        self.stream = stream if stream is not None else sys.stdout
        env = os.environ if env is None else env
        tty = bool(getattr(self.stream, "isatty", lambda: False)())
        wanted = not env.get("NO_COLOR") and env.get("TERM") != "dumb"
        self.color = bool(wanted and (force or (tty and _enable_vt(self.stream))))
        self.unicode = _encodable(self.stream)
        self.width = min(shutil.get_terminal_size((100, 24)).columns, 110) if tty else 0  # 0: never wrap

    @classmethod
    def stdout(cls, env: Mapping[str, str] | None = None) -> Console:
        """The real standard output; FORCE_COLOR applies only here, never to captured output."""
        env = os.environ if env is None else env
        forced = sys.stdout is sys.__stdout__ and env.get("FORCE_COLOR", "0") not in ("", "0")
        return cls(sys.stdout, env, force=forced)

    def paint(self, text: str, *styles: str) -> str:
        if not self.color or not styles:
            return text
        return f"\x1b[{';'.join(_STYLES[s] for s in styles)}m{text}\x1b[0m"

    def glyph(self, name: str) -> str:
        return _GLYPHS[name][0 if self.unicode else 1]

    def line(self, text: str = "") -> None:
        """Print one line; a character the stream cannot encode is replaced, never raised."""
        try:
            print(text, file=self.stream)
        except UnicodeEncodeError:
            encoding = getattr(self.stream, "encoding", None) or "ascii"
            print(text.encode(encoding, "replace").decode(encoding), file=self.stream)

    def error(self, text: str) -> None:
        self.line(self.paint(text, "red"))

    def hang(self, prefix: str, shown: int, text: str) -> list[str]:
        """``prefix`` (``shown`` columns wide once colour codes are ignored), then ``text`` wrapped under itself."""
        if not self.width:
            return [prefix + text]
        room = self.width - 1 - shown
        if room >= 24:
            parts = textwrap.wrap(text, room) or [""]
            return [prefix + parts[0], *(" " * shown + part for part in parts[1:])]
        # A long label or a narrow terminal leaves no room beside the prefix: wrap below it instead of past
        # the right edge.
        parts = textwrap.wrap(text, max(self.width - 7, 20)) or [""]
        return [prefix.rstrip(), *(" " * 6 + part for part in parts)]

    def facts(self, rows: Sequence[tuple[str, str]], indent: int = 4) -> None:
        """Aligned label/value rows; labels are quiet, values are what to read."""
        pad = max((len(label) for label, _ in rows), default=0)
        for label, value in rows:
            self.line(" " * indent + self.paint(label.ljust(pad), "dim") + "   " + value)

    def banner(self, version: str) -> None:
        """The block-letter mark on a capable terminal, one plain line anywhere else."""
        if self.width and self.unicode:
            self.line()
            for row in _ART:
                self.line("  " + self.paint(row, "cyan"))
            self.line("  " + self.paint(f"Power BI design specifications  v{version}", "bold"))
            self.line()
        else:
            self.line(f"PBIP Documenter {version}")


def review_block(con: Console, items: Sequence[Mapping[str, object]], limit: int = 12) -> None:
    """What the owner has to look at, and why: the same list from both commands."""
    if not items:
        return
    con.line()
    con.line("    " + con.paint(f"To review ({len(items)})", "bold", "yellow"))
    first = list(items)[:limit]
    labels = [str(entry.get("label") or entry.get("field", "")) for entry in first]
    pad = min(max(len(label) for label in labels), 30)
    for number, (entry, label) in enumerate(zip(first, labels, strict=True), 1):
        prefix = f"      {number:>2}  " + con.paint(label.ljust(pad), "bold") + "  "
        # Measured from the label actually printed: one longer than the column still wraps under itself.
        for text in con.hang(prefix, 6 + 4 + max(len(label), pad) + 2, str(entry.get("reason", ""))):
            con.line(text)
    if len(items) > limit:
        con.line(f"      ... and {len(items) - limit} more (see the summary at the top of the document)")
    con.line()
    prefix = "    " + con.paint("Next", "dim") + "   "
    for text in con.hang(prefix, 4 + 4 + 3, "Open the new document in Word, check each red [REVIEW: ...] line, "
                         "then delete the line once confirmed."):
        con.line(text)
