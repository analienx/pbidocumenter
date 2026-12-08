"""Terminal output: colour and Unicode only where the stream can show them, plain ASCII everywhere else."""

from __future__ import annotations

import io
import os
import re
import sys
from pathlib import Path
from typing import Any

import pytest

from pbip_documenter import bootstrap, ui
from pbip_documenter.tests.helpers import add_table, mini_project
from pbip_documenter.ui import Console, plural

ESC = chr(27)


class Terminal(io.StringIO):
    """A stand-in for an interactive UTF-8 terminal."""

    encoding = "utf-8"

    def isatty(self) -> bool:
        return True


def legacy_console() -> io.TextIOWrapper:
    """An old Windows code-page console that rejects any character it cannot show."""
    return io.TextIOWrapper(io.BytesIO(), encoding="cp1252", errors="strict")


@pytest.fixture(autouse=True)
def _terminal_basics(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ui, "_enable_vt", lambda stream: True)
    monkeypatch.setattr(ui.shutil, "get_terminal_size", lambda fallback=(100, 24): os.terminal_size((80, 24)))


def test_a_terminal_gets_colour_and_a_pipe_gets_none() -> None:
    tty, pipe = Console(Terminal(), {}), Console(io.StringIO(), {})
    assert tty.color and tty.paint("hi", "bold", "red") == f"{ESC}[1;31mhi{ESC}[0m"
    assert not pipe.color and pipe.paint("hi", "bold", "red") == "hi"


def test_no_color_and_dumb_terminals_switch_colour_off_even_when_forced() -> None:
    assert not Console(Terminal(), {"NO_COLOR": "1"}).color
    assert not Console(Terminal(), {"TERM": "dumb"}).color
    assert not Console(Terminal(), {"NO_COLOR": "1"}, force=True).color  # NO_COLOR wins over FORCE_COLOR
    assert Console(io.StringIO(), {}, force=True).color


def test_force_color_reaches_only_the_real_standard_output(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "stdout", io.StringIO())  # what the wrapper does while it reads the generator's output
    assert not Console.stdout({"FORCE_COLOR": "1"}).color
    monkeypatch.setattr(sys, "__stdout__", sys.stdout)
    assert Console.stdout({"FORCE_COLOR": "1"}).color
    assert not Console.stdout({"FORCE_COLOR": "0"}).color


def test_a_console_that_cannot_show_unicode_gets_ascii_everywhere() -> None:
    old = Console(legacy_console(), {})
    assert not old.unicode and [old.glyph(n) for n in ("ok", "fail", "arrow", "dot")] == ["+", "x", "->", "|"]
    new = Console(Terminal(), {})
    assert new.unicode and new.glyph("ok") == "√"
    capture = io.StringIO()
    Console(legacy_console(), {}).banner("1.0")
    Console(capture, {}).banner("1.0")
    assert capture.getvalue() == "PBIP Documenter 1.0\n"  # the block-letter art only where it can be drawn


def test_the_block_letter_banner_appears_on_a_capable_terminal() -> None:
    stream = Terminal()
    Console(stream, {}).banner("5.13.0")
    assert "█" in stream.getvalue() and "v5.13.0" in stream.getvalue()


def test_text_a_stream_cannot_encode_is_replaced_not_raised() -> None:
    stream = legacy_console()
    Console(stream, {}).line("Projekt žluťoučký ✓")
    stream.flush()
    assert stream.buffer.getvalue().decode("cp1252").startswith("Projekt ")  # type: ignore[attr-defined]


def test_hanging_indent_keeps_wrapped_text_under_itself() -> None:
    lines = Console(Terminal(), {}).hang("    1  Name  ", 13, "word " * 30)
    assert len(lines) > 1 and all(line.startswith(" " * 13) for line in lines[1:])
    assert all(len(line) <= 80 for line in lines)
    assert Console(io.StringIO(), {}).hang("> ", 2, "word " * 30) == ["> " + "word " * 30]  # never wrapped when piped


def test_facts_align_their_values() -> None:
    stream = io.StringIO()
    Console(stream, {}).facts([("Carried forward", "4"), ("Not carried", "1")])
    assert stream.getvalue().splitlines() == ["    Carried forward   4", "    Not carried       1"]


def test_plural() -> None:
    assert [plural(1, "owner area"), plural(0, "owner area"), plural(3, "item")] == [
        "1 owner area", "0 owner areas", "3 items"]


def test_a_run_on_an_old_code_page_console_neither_crashes_nor_prints_unicode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The legacy banner used box-drawing characters unconditionally and raised on cp1252 and cp437 streams."""
    project = mini_project(tmp_path / "src", "Sales")
    stream = legacy_console()
    monkeypatch.setattr(sys, "stdout", stream)
    assert bootstrap.main([str(project.parent), "--output", str(tmp_path / "legacy.docx")]) == 0
    assert bootstrap.main(["generate", str(project), "--output-dir", str(tmp_path / "out")]) == 0
    stream.flush()
    text = stream.buffer.getvalue().decode("cp1252")  # type: ignore[attr-defined]
    assert "Done" in text and "█" not in text and (tmp_path / "legacy.docx").is_file()


def test_the_wrapper_still_reads_refusals_from_the_generators_plain_output(
    tmp_path: Path, capsys: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The generator runs with its output captured; colour codes there would break ERROR [CODE] parsing."""
    monkeypatch.setenv("FORCE_COLOR", "1")
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.delenv("TERM", raising=False)
    monkeypatch.setattr(sys, "__stdout__", sys.stdout)  # as if standard output really were the terminal
    real = os.replace

    def locked(src: Any, dst: Any) -> None:
        if not str(src).endswith(".stamp"):
            raise PermissionError(13, "The process cannot access the file")
        real(src, dst)

    monkeypatch.setattr(os, "replace", locked)
    project = mini_project(tmp_path / "src", "Sales")
    code = bootstrap.main(["generate", str(project), "--output-dir", str(tmp_path / "out")])
    text = capsys.readouterr().out
    assert code == 2 and "OUTPUT_LOCKED" in text and ESC in text  # the summary is coloured, the parsing was not


@pytest.mark.parametrize("dry_run", [False, True])
def test_each_project_shows_its_own_path_when_one_is_up_to_date(
    tmp_path: Path, capsys: Any, monkeypatch: pytest.MonkeyPatch, dry_run: bool
) -> None:
    """Alpha is unchanged (no new file); Beta gains a table. The one path printed belongs under Beta."""
    monkeypatch.chdir(tmp_path)
    src = tmp_path / "src"
    mini_project(src, "Alpha")
    beta = mini_project(src, "Beta")
    out = tmp_path / "out"
    assert bootstrap.main(["generate", str(src), "--output-dir", str(out)]) == 0
    add_table(beta, "Budget")
    capsys.readouterr()
    extra = ["--dry-run"] if dry_run else []
    assert bootstrap.main(["generate", str(src), "--output-dir", str(out), *extra]) == 0
    text = capsys.readouterr().out
    paths = re.findall(r"(?:Would write|Saved)\s+(\S.*)", text)
    assert len(paths) == 1 and "Beta_DesignSpecification" in paths[0] and "_v1.1" in paths[0]
    assert re.search(r"Alpha\s+UP TO DATE", text) and re.search(r"Beta\s+UPDATED", text)
    assert text.index(paths[0]) > re.search(r"Beta\s+UPDATED", text).start()  # type: ignore[union-attr]
    assert text.index("Alpha") < text.index("Beta") and (dry_run != (out / "Beta" / paths[0].rsplit(os.sep, 1)[-1]).exists())


def test_a_long_label_never_pushes_the_wrapped_reason_past_the_window() -> None:
    """The review list aligns on the label column; a label longer than it must still wrap inside the window."""
    con = Console(Terminal(), {})
    assert con.width == 80
    prefix = "      " + " 1  " + "1.5 Assumptions, dependencies and limitations" + "  "
    lines = con.hang(prefix, len(prefix), "pages, tables changed since version 1.1 " * 3)
    assert all(len(line) < 80 for line in lines), lines
    assert lines[0].startswith("      ") and len(lines) > 1
