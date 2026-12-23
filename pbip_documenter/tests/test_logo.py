"""The header logo: the MyCorp placeholder by default, the owner's when supplied or left in the working folder."""

from __future__ import annotations

import hashlib
import re
import struct
import zipfile
import zlib
from pathlib import Path
from typing import Any

import pytest
from docx import Document

from pbip_documenter.config import C
from pbip_documenter.docx_render.template import DEFAULT_LOGO
from pbip_documenter.tests.helpers import mini_project
from pbip_documenter.tests.test_continuity import gen, only

PNG_SIGNATURE = bytes([0x89]) + b"PNG" + bytes([13, 10, 26, 10])


@pytest.fixture
def project(tmp_path: Path) -> Path:
    return mini_project(tmp_path / "src", "Sales")


@pytest.fixture(autouse=True)
def _quiet_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Discovery looks in the working folder: keep it empty unless a test puts a logo there."""
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)


def _picture(path: Path, size: tuple[int, int] = (300, 100)) -> Path:
    """A solid red PNG, written by hand so the tests need no imaging library."""
    width, height = size

    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    rows = b"".join(bytes([0]) + bytes([0xC0, 0x39, 0x2B]) * width for _ in range(height))
    path.write_bytes(
        PNG_SIGNATURE + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")
    )
    return path


def _header_pictures(docx: Path) -> list[bytes]:
    """Every picture the header parts of a document use, as bytes."""
    with zipfile.ZipFile(docx) as z:
        found = []
        for name in sorted(z.namelist()):
            if name.startswith("word/header") and name.endswith(".xml"):
                rels = f"word/_rels/{name.split('/')[-1]}.rels"
                if rels in z.namelist():
                    for target in re.findall(r'Target="(media/[^"]+)"', z.read(rels).decode()):
                        found.append(z.read(f"word/{target}"))
        return found


def _header_text(docx: Path) -> str:
    with zipfile.ZipFile(docx) as z:
        return "".join(
            re.sub(r"<[^>]+>", "", z.read(n).decode()) for n in z.namelist() if n.startswith("word/header")
        )


def test_default_mark_replaces_the_placeholder_text(tmp_path: Path, project: Path, capsys: Any) -> None:
    _, result = gen(capsys, project, tmp_path / "out")
    docx = Path(result["outputs"][0])
    assert _header_pictures(docx) == [DEFAULT_LOGO.read_bytes()]
    assert "ORG" not in _header_text(docx)
    assert _logo_size(docx)[1] < 0.3 * 914400  # a placeholder stays smaller than a supplied logo


def _logo_size(docx: Path) -> tuple[int, int]:
    with zipfile.ZipFile(docx) as z:
        header = next(z.read(n).decode() for n in z.namelist() if n.startswith("word/header") and b"<wp:extent" in z.read(n))
    cx, cy = re.search(r'<wp:extent cx="(\d+)" cy="(\d+)"', header).groups()  # type: ignore[union-attr]
    return int(cx), int(cy)


def test_supplied_logo_is_used_and_fits_the_header_cell(tmp_path: Path, project: Path, capsys: Any) -> None:
    logo = _picture(tmp_path / "wide.png", (1200, 200))  # a wide wordmark must shrink to the cell, not overflow it
    _, result = gen(capsys, project, tmp_path / "out", "--logo", str(logo))
    docx = Path(result["outputs"][0])
    assert _header_pictures(docx) == [logo.read_bytes()]
    cx, cy = _logo_size(docx)
    assert cx <= 1.85 * 914400 + 1 and cy <= 0.48 * 914400 + 1 and abs(cx / cy - 6) < 0.05


def test_logo_left_in_the_working_folder_is_found_without_any_option(
    tmp_path: Path, project: Path, capsys: Any
) -> None:
    logo = _picture(Path.cwd() / "logo.png")
    _, result = gen(capsys, project, tmp_path / "out")
    assert _header_pictures(Path(result["outputs"][0])) == [logo.read_bytes()]


def test_changing_the_logo_makes_a_new_version_and_the_same_logo_does_not(
    tmp_path: Path, project: Path, capsys: Any
) -> None:
    out = tmp_path / "out"
    gen(capsys, project, out)
    code, again = gen(capsys, project, out)
    assert only(again)["status"] == "current"  # nothing changed, nothing written
    _picture(Path.cwd() / "logo.png")
    _, changed = gen(capsys, project, out)
    assert only(changed)["status"] == "continue" and changed["outputs"][0].endswith("_v1.1.docx")
    assert hashlib.sha256(Path(changed["outputs"][0]).read_bytes()) != hashlib.sha256(
        Path(changed["outputs"][0].replace("_v1.1", "_v1.0")).read_bytes()
    )


@pytest.mark.parametrize(
    ("name", "content", "fragment"),
    [
        ("logo.svg", b"<svg/>", "SVG logos are not supported"),
        ("logo.png", b"this is not an image", "not a readable"),
        ("logo.webp", b"RIFF....WEBP", "not a readable"),
    ],
)
def test_unusable_logos_are_refused_before_anything_is_written(
    tmp_path: Path, project: Path, capsys: Any, name: str, content: bytes, fragment: str
) -> None:
    bad = tmp_path / name
    bad.write_bytes(content)
    code, result = gen(capsys, project, tmp_path / "out", "--logo", str(bad))
    assert code == 2 and not (tmp_path / "out").exists()
    assert [d["code"] for d in result["diagnostics"]] == ["LOGO_INVALID"]
    assert fragment in result["diagnostics"][0]["message"] and name in result["diagnostics"][0]["message"]


def test_a_corrupt_logo_found_in_the_folder_is_refused_the_same_way(
    tmp_path: Path, project: Path, capsys: Any
) -> None:
    (Path.cwd() / "logo.png").write_bytes(b"corrupt")
    code, result = gen(capsys, project, tmp_path / "out")
    assert code == 2 and [d["code"] for d in result["diagnostics"]] == ["LOGO_INVALID"]


def test_the_shipped_template_has_the_colours_of_the_document() -> None:
    styles = Document(str(next(DEFAULT_LOGO.parent.glob("*.docx")))).styles
    assert {str(styles[f"Heading {level}"].font.color.rgb) for level in (1, 2, 3)} == {C.PACIFIC}  # the contents title


def test_the_shipped_placeholder_is_a_sharp_wordmark_without_a_background() -> None:
    data = DEFAULT_LOGO.read_bytes()
    width, height, _, colour_type = struct.unpack(">IIBB", data[16:26])
    assert data[:8] == PNG_SIGNATURE and colour_type == 6  # RGBA: no box around it
    assert 3 < width / height < 1.85 / 0.48 and height >= 200


def test_a_run_says_when_the_document_carries_the_placeholder(tmp_path: Path, project: Path, capsys: Any) -> None:
    from pbip_documenter import bootstrap

    _, result = gen(capsys, project, tmp_path / "out")
    assert result["placeholder_logo"] is True
    assert bootstrap.main(["generate", str(project), "--output-dir", str(tmp_path / "text")]) == 0
    assert "MyCorp placeholder" in capsys.readouterr().out
    _picture(Path.cwd() / "logo.png")
    _, own = gen(capsys, project, tmp_path / "out")
    assert own["placeholder_logo"] is False


def test_a_template_with_its_own_logo_is_left_alone_unless_one_is_supplied(
    tmp_path: Path, project: Path, capsys: Any
) -> None:
    from docx import Document

    from pbip_documenter.cli import find_template

    template = Document(str(find_template()))
    cell = template.sections[0].header.tables[0].rows[0].cells[0]
    cell.paragraphs[0].runs[0].text = "Acme Corp"  # the owner's own wording in place of the placeholder
    for run in cell.paragraphs[0].runs[1:]:
        run.text = ""
    own = tmp_path / "own.docx"
    template.save(str(own))
    _, result = gen(capsys, project, tmp_path / "out", "--template", str(own))
    docx = Path(result["outputs"][0])
    assert _header_pictures(docx) == [] and "Acme Corp" in _header_text(docx)
    logo = _picture(tmp_path / "mine.png")
    _, again = gen(capsys, project, tmp_path / "out2", "--template", str(own), "--logo", str(logo))
    assert _header_pictures(Path(again["outputs"][0])) == [logo.read_bytes()]


def test_a_logo_file_is_found_whatever_its_capitalisation(tmp_path: Path, project: Path, capsys: Any) -> None:
    """Windows ignores case in file names; a case-sensitive filesystem must not change which logo is used."""
    from pbip_documenter.cli import find_logo

    logo = _picture(Path.cwd() / "Logo.PNG")
    assert find_logo() == str(logo)
    _, result = gen(capsys, project, tmp_path / "out")
    assert _header_pictures(Path(result["outputs"][0])) == [logo.read_bytes()]


def test_the_word_template_ships_with_the_package(tmp_path: Path, project: Path, capsys: Any) -> None:
    """A pip install has no repository beside it: the built-in template must come from the package itself."""
    from pbip_documenter.cli import find_template
    from pbip_documenter.docx_render.template import ASSETS

    found = find_template()
    assert found is not None and Path(found).parent == ASSETS
    _, result = gen(capsys, project, tmp_path / "out")
    assert _header_pictures(Path(result["outputs"][0]))  # the header, and therefore the logo, survived


def test_a_template_in_the_working_folder_wins_over_the_built_in_one(tmp_path: Path) -> None:
    from docx import Document

    from pbip_documenter.cli import find_template

    mine = Path.cwd() / "Design Specification Template.docx"
    Document().save(str(mine))
    assert find_template() == str(mine)


def test_the_generator_refuses_an_unusable_template_or_logo_on_its_own(
    tmp_path: Path, project: Path, capsys: Any
) -> None:
    """The historical command is also reachable directly: it must refuse what the planner would refuse."""
    from pbip_documenter import cli

    broken = tmp_path / "broken.docx"
    broken.write_bytes(b"not a docx")
    assert cli.main([str(project), "--output", str(tmp_path / "out.docx"), "--template", str(broken)]) == 2
    assert "ERROR [TEMPLATE_INVALID]" in capsys.readouterr().out
    bad_logo = tmp_path / "logo.svg"
    bad_logo.write_text("<svg/>", encoding="utf-8")
    assert cli.main([str(project), "--output", str(tmp_path / "out.docx"), "--logo", str(bad_logo)]) == 2
    assert "ERROR [LOGO_INVALID]" in capsys.readouterr().out
    assert not (tmp_path / "out.docx").exists()
