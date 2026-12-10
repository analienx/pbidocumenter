"""Continuity edge cases found by review: content that is not text, stacked reviews, renames and discovery."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from typing import Any

import pytest
from docx import Document
from docx.oxml.ns import qn
from docx.shared import Inches
from docx.text.paragraph import Paragraph

from pbip_documenter.cli_validation import source_fingerprint
from pbip_documenter.continuity import package
from pbip_documenter.continuity.fields import HISTORY_SCOPE, Place, history_rows, locate, regions
from pbip_documenter.continuity.plan import (
    GROUPS_VERSION,
    Previous,
    choose_head,
    compute_groups,
    open_in_word,
)
from pbip_documenter.tests.helpers import add_table, managed_docx, mini_project
from pbip_documenter.tests.test_continuity import PNG, PURPOSE, SCOPE, _retitle, edit, field, gen, only

ASSUMPTIONS = Place("block", "1.5 Assumptions, dependencies and limitations")


@pytest.fixture
def project(tmp_path: Path) -> Path:
    return mini_project(tmp_path / "src", "Sales")


def _pictures(path: Path, place: Place) -> int:
    target = locate(regions(Document(str(path))), place)
    assert target is not None
    return sum(1 for item in target.items for _ in item.iter(qn("w:drawing")))


def test_a_picture_pasted_beside_the_untouched_suggestion_is_carried(
    tmp_path: Path, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The owner pastes a screenshot and leaves the suggested wording: hashing text alone would drop the image."""
    out = tmp_path / "out"
    _, first = gen(capsys, project, out)
    v10 = Path(first["outputs"][0])
    doc = Document(str(v10))
    target = locate(regions(doc), PURPOSE)
    assert target is not None
    before = "".join(p.text for p in Document(str(v10)).paragraphs)
    Paragraph(target.items[0], doc).add_run().add_picture(io.BytesIO(PNG), width=Inches(0.5))
    doc.save(str(v10))
    assert "".join(p.text for p in Document(str(v10)).paragraphs) == before  # the words did not change

    _, second = gen(capsys, project, out, "--force")
    v11 = Path(second["outputs"][0])
    assert _pictures(v11, PURPOSE) == 1
    assert only(second)["contributions"]["carried"] >= 1


def test_a_new_source_change_is_reported_while_an_older_review_is_still_open(
    tmp_path: Path, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "out"
    _, first = gen(capsys, project, out)
    edit(Path(first["outputs"][0]), Path(first["outputs"][0]), {SCOPE: ["Owner scope."]})
    add_table(project, "Budget")
    _, second = gen(capsys, project, out)
    assert [r["field"] for r in only(second)["review_items"]] == ["scope"]

    add_table(project, "Forecast")  # a second change, with the first review line still in the document
    _, third = gen(capsys, project, out)
    (item,) = [r for r in only(third)["review_items"] if r["field"] == "scope"]
    assert "still open" in item["reason"] and "tables changed since version 1.1" in item["reason"]
    v12 = Path(third["outputs"][0])
    target = locate(regions(Document(str(v12))), SCOPE)
    assert target is not None
    markers = [p for p in target.items if "[REVIEW:" in "".join(t.text or "" for t in p.iter(qn("w:t")))]
    assert len(markers) == 2 and field(v12, SCOPE) == "Owner scope."


def test_an_explicit_output_path_is_written_even_when_the_folder_holds_a_current_document(
    tmp_path: Path, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "out"
    _, first = gen(capsys, project, out)
    current = Path(first["outputs"][0])
    wanted = current.parent / "for-the-review-board.docx"

    code, second = gen(capsys, project, None, "--output", str(wanted))
    assert code == 0 and wanted.is_file(), second["diagnostics"]
    assert only(second)["status"] == "continue" and second["outputs"] == [str(wanted.resolve())]


def test_the_initial_version_the_caller_asked_for_is_the_one_in_the_revision_history(
    tmp_path: Path, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, result = gen(capsys, project, tmp_path / "out", "--document-version", "2.0")
    rows = history_rows(regions(Document(result["outputs"][0])))
    assert rows and rows[0][0] == "2.0"


def test_the_revision_history_survives_a_renumbered_heading(
    tmp_path: Path, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "out"
    _, first = gen(capsys, project, out)
    v10 = Path(first["outputs"][0])
    doc = Document(str(v10))
    _retitle(next(p for p in doc.paragraphs if " ".join(p.text.split()) == HISTORY_SCOPE), "6. Revision history")
    doc.save(str(v10))

    _, second = gen(capsys, project, out, "--force")
    rows = history_rows(regions(Document(second["outputs"][0])))
    assert [r[0] for r in rows if r[0]] == ["1.0", "1.1"]  # the first release is still listed


def test_a_section_the_owner_added_under_a_renamed_heading_is_still_carried(
    tmp_path: Path, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "out"
    _, first = gen(capsys, project, out)
    v10 = Path(first["outputs"][0])
    doc = Document(str(v10))
    purpose = next(p for p in doc.paragraphs if p.text.strip() == "1.1 Purpose")
    body = purpose._p.getnext()
    assert body is not None
    heading = doc.add_heading("Local background", level=2)
    note = doc.add_paragraph("Why this report exists here.")
    body.addnext(note._p)
    body.addnext(heading._p)
    _retitle(purpose, "1.1 Why this exists")
    doc.save(str(v10))

    _, second = gen(capsys, project, out, "--force")
    report = only(second)
    assert report["owner_sections_carried"] == 1 and report["unrecognised_sections"] == 0
    texts = [p.text.strip() for p in Document(second["outputs"][0]).paragraphs]
    assert "Local background" in texts and "Why this report exists here." in texts


def test_the_source_fingerprint_sees_a_legacy_report_json_and_a_theme(tmp_path: Path, project: Path) -> None:
    from copiloter import PbipProject

    handle = PbipProject(project)
    report = project / "Sales.Report"
    (report / "StaticResources" / "RegisteredResources").mkdir(parents=True)
    (report / "report.json").write_text('{"sections": []}', encoding="utf-8")
    theme = report / "StaticResources" / "RegisteredResources" / "theme.json"
    theme.write_text('{"name": "blue"}', encoding="utf-8")
    first = source_fingerprint(handle)
    (report / "report.json").write_text('{"sections": [1]}', encoding="utf-8")
    second = source_fingerprint(handle)
    theme.write_text('{"name": "red"}', encoding="utf-8")
    assert len({first, second, source_fingerprint(handle)}) == 3


def _summary(expression: str, partition: str) -> dict[str, Any]:
    return {
        "report": {"pages": []},
        "semantic_model": {
            "tables": [{"name": "Fact", "partitions": [{"name": "Fact", "type": "m", "m_expression": partition}]}],
            "expressions": [{"name": "Source", "expression": expression}],
        },
    }


def test_a_moved_server_or_a_shared_query_changes_the_data_source_fingerprint() -> None:
    base = _summary('Sql.Database("prod-a", "db")', 'let x = Sql.Database("warehouse-1", "db") in x')
    moved_partition = _summary('Sql.Database("prod-a", "db")', 'let x = Sql.Database("warehouse-2", "db") in x')
    moved_shared = _summary('Sql.Database("prod-b", "db")', 'let x = Sql.Database("warehouse-1", "db") in x')
    same = _summary('Sql.Database("prod-a", "db")', 'let x = Table.Buffer(Sql.Database("warehouse-1", "db")) in x')
    digests = {name: compute_groups(s)["data_sources"]
               for name, s in (("base", base), ("partition", moved_partition), ("shared", moved_shared))}
    assert len(set(digests.values())) == 3, digests
    assert compute_groups(same)["data_sources"] == digests["base"]  # a transform is not a data source


def test_two_untouched_copies_of_one_version_pick_the_mode_being_generated(tmp_path: Path) -> None:
    def copy(name: str, mode: str) -> Previous:
        path = managed_docx(tmp_path / name, identity="name:sales", mode=mode)
        meta, actual = package.read_meta(path)
        assert meta is not None
        return Previous(path, "sha", meta, "1.0", edited=False, document_sha=actual + name)

    candidates = [copy("concise.docx", "default"), copy("full.docx", "full")]
    assert choose_head(candidates, "full") is candidates[1]
    assert choose_head(candidates, "default") is candidates[0]


def test_word_owner_files_are_recognised_for_every_name_length(tmp_path: Path) -> None:
    for stem, owner in (("ab", "~$ab.docx"), ("abcdefg", "~$bcdefg.docx"), ("abcdefgh", "~$cdefgh.docx")):
        document = tmp_path / f"{stem}.docx"
        document.write_bytes(b"x")
        assert not open_in_word(document)
        (tmp_path / owner).write_bytes(b"x")
        assert open_in_word(document), owner
        (tmp_path / owner).unlink()


def test_metadata_that_only_looks_like_schema_one_is_not_trusted(tmp_path: Path) -> None:
    path = managed_docx(tmp_path / "odd.docx", schema=True)
    meta, _ = package.read_meta(path)
    assert meta is None and not package.is_unedited(path)


def test_stamping_a_document_that_already_holds_other_custom_parts_keeps_them(tmp_path: Path) -> None:
    import zipfile

    path = managed_docx(tmp_path / "twice.docx")
    with zipfile.ZipFile(path) as archive:
        before = [n for n in archive.namelist() if n.startswith("customXml/")]
    meta, _ = package.read_meta(path)
    assert meta is not None
    assert package.stamp(path, dict(meta, generation_id="second"))
    with zipfile.ZipFile(path) as archive:
        after = [n for n in archive.namelist() if n.startswith("customXml/")]
        assert archive.testzip() is None
    assert set(before) < set(after) and len(after) == len(before) + 3  # a second set beside the template's own


def test_an_empty_table_cell_is_filled_instead_of_raising(tmp_path: Path) -> None:
    from docx.oxml import parse_xml

    from pbip_documenter.continuity.fields import _row_target

    xml = (
        '<w:tbl xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:tr><w:tc><w:p><w:r><w:t>Document Owner</w:t></w:r></w:p></w:tc><w:tc/></w:tr></w:tbl>"
    )
    cell = parse_xml(xml).findall(qn("w:tr"))[0].findall(qn("w:tc"))[1]
    target = _row_target(cell)
    target.replace([])
    assert [child.tag for child in cell] == [qn("w:p")]


def test_text_in_the_same_run_as_a_comment_marker_survives(tmp_path: Path) -> None:
    from docx.oxml import parse_xml

    from pbip_documenter.continuity.transfer import transfer

    src, dst = Document(), Document()
    src.add_paragraph("placeholder")
    body = src.element.body
    item = parse_xml(
        '<w:p xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:r><w:t>keep this</w:t><w:commentReference w:id=\"1\"/></w:r></w:p>"
    )
    body.append(item)
    clones, skipped = transfer([item], src, dst, "1.0")
    assert skipped == 0
    assert "".join(t.text or "" for c in clones for t in c.iter(qn("w:t"))) == "keep this"
    assert next(clones[0].iter(qn("w:commentReference")), None) is None


def test_a_change_is_still_reported_when_the_previous_fingerprint_rule_is_older(
    tmp_path: Path, project: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Upgrading one fingerprint rule must not switch off the page, table and role comparisons."""
    out = tmp_path / "out"
    _, first = gen(capsys, project, out)
    v10 = Path(first["outputs"][0])
    edit(v10, v10, {SCOPE: ["Owner scope."]})
    add_table(project, "Budget")
    # The document was written under the rule in force now; this run believes a newer one applies.
    monkeypatch.setattr("pbip_documenter.continuity.plan.GROUPS_VERSION", GROUPS_VERSION + 1)
    _, second = gen(capsys, project, out)
    (item,) = [r for r in only(second)["review_items"] if r["field"] == "scope"]
    assert "tables changed" in item["reason"]


def test_content_that_cannot_be_carried_is_counted_in_the_result_and_the_metadata(
    tmp_path: Path, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The count is produced while the document is built; it must still reach the JSON result and the stamp."""
    from docx.oxml import parse_xml

    out = tmp_path / "out"
    _, first = gen(capsys, project, out)
    v10 = Path(first["outputs"][0])
    edit(v10, v10, {PURPOSE: ["Owner purpose."]})
    doc = Document(str(v10))
    target = locate(regions(doc), PURPOSE)
    assert target is not None
    embedded = parse_xml(
        '<w:p xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:r><w:object w:dxaOrig="1440" w:dyaOrig="1440"/></w:r></w:p>'
    )
    target.items[-1].addnext(embedded)
    doc.save(str(v10))

    _, second = gen(capsys, project, out, "--force")
    report = only(second)
    assert report["contributions"]["not_carried"] == 1, report["contributions"]
    v11 = Path(second["outputs"][0])
    meta, _ = package.read_meta(v11)
    assert meta is not None and meta["not_carried"] == 1
    assert "[NOT CARRIED]" in Document(str(v11)).element.body.xpath("string(.)")
    carried = field(v11, PURPOSE)
    assert carried.startswith("Owner purpose.") and "[NOT CARRIED] embedded or linked object" in carried


def test_the_mode_picks_its_own_predecessor_when_both_were_edited(
    tmp_path: Path, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A concise and a full document of the same version are two documents, not rival copies of one.

    Both edited, the run used to refuse with PREDECESSOR_AMBIGUOUS; it now continues the one it is writing.
    """
    out = tmp_path / "out"
    _, concise = gen(capsys, project, out)
    _, full = gen(capsys, project, out, "--mode", "full", "--fresh")
    first, second = Path(concise["outputs"][0]), Path(full["outputs"][0])
    assert only(full)["output_version"] == "1.0", "both documents must share a version for the tie"
    edit(first, first, {PURPOSE: ["Concise purpose."]})
    edit(second, second, {PURPOSE: ["Full purpose."]})

    add_table(project, "Budget")
    _, run = gen(capsys, project, out, "--mode", "full")
    report = only(run)
    assert report["previous_document"] == str(second), report["previous_document"]
    assert field(Path(run["outputs"][0]), PURPOSE).startswith("Full purpose.")


def test_the_historical_command_lists_what_needs_review(
    tmp_path: Path, project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """It printed "2 to review" and left the owner hunting through the document for the two."""
    from pbip_documenter import cli

    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    assert cli.main([str(project)]) == 0
    first = next(work.rglob("*_v1.0.docx"))
    edit(first, first, {PURPOSE: ["Monitor profitability."], SCOPE: ["European retail only."]})

    add_table(project, "Budget")
    capsys.readouterr()
    assert cli.main([str(project)]) == 0
    printed = capsys.readouterr().out
    assert "To review (" in printed
    assert "Business scope" in printed and "tables changed since version 1.0" in printed
    assert "[REVIEW:" in printed, "the owner is told what to do with the flagged lines"


def strip_continuity(path: Path) -> Path:
    """Make a document look like one written before continuity existed."""
    with zipfile.ZipFile(path) as archive:
        entries = {item.filename: archive.read(item) for item in archive.infolist()}
    for name in [n for n in entries if n.startswith("customXml/item") and b"pbip-documenter" in entries[n]]:
        entries[name] = b'<?xml version="1.0"?><other xmlns="urn:other"/>'
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
    return path


def test_documents_from_before_continuity_are_told_apart_by_their_names(
    tmp_path: Path, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The first upgrade run meets exactly these: a concise and a full document, neither carrying metadata."""
    out = tmp_path / "out"
    _, concise = gen(capsys, project, out)
    _, full = gen(capsys, project, out, "--mode", "full", "--fresh")
    first, second = Path(concise["outputs"][0]), Path(full["outputs"][0])
    edit(first, first, {PURPOSE: ["Concise purpose."]})
    edit(second, second, {PURPOSE: ["Full purpose."]})
    strip_continuity(first)
    strip_continuity(second)

    _, run = gen(capsys, project, out, "--mode", "full")
    report = only(run)
    assert report["previous_document"] == str(second), report["previous_document"]
    assert report["legacy_import"] is True
    assert field(Path(run["outputs"][0]), PURPOSE).startswith("Full purpose.")


def test_a_copy_of_the_full_document_is_still_recognised_as_the_full_one(
    tmp_path: Path, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """OneDrive and Windows leave "(2)" and "- Copy" beside the original; the mode is still in the name."""
    out = tmp_path / "out"
    _, concise = gen(capsys, project, out)
    _, full = gen(capsys, project, out, "--mode", "full", "--fresh")
    first = Path(concise["outputs"][0])
    copy = Path(full["outputs"][0]).rename(Path(full["outputs"][0]).with_stem(
        Path(full["outputs"][0]).stem + " (2)"))
    edit(first, first, {PURPOSE: ["Concise purpose."]})
    edit(copy, copy, {PURPOSE: ["Full purpose."]})
    strip_continuity(first)
    strip_continuity(copy)

    _, run = gen(capsys, project, out, "--mode", "full")
    assert only(run)["previous_document"] == str(copy)
    assert field(Path(run["outputs"][0]), PURPOSE).startswith("Full purpose.")


def test_windows_double_copy_suffix_still_resolves_mode(
    tmp_path: Path, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Windows Explorer names a second copy '... - Copy (2).docx'; legacy mode lookup must still match it."""
    out = tmp_path / "out"
    _, concise = gen(capsys, project, out)
    _, full = gen(capsys, project, out, "--mode", "full", "--fresh")
    first = Path(concise["outputs"][0])
    copy = Path(full["outputs"][0]).rename(
        Path(full["outputs"][0]).with_stem(Path(full["outputs"][0]).stem + " - Copy (2)")
    )
    edit(first, first, {PURPOSE: ["Concise purpose."]})
    edit(copy, copy, {PURPOSE: ["Full purpose."]})
    strip_continuity(first)
    strip_continuity(copy)

    _, run = gen(capsys, project, out, "--mode", "full")
    assert only(run)["previous_document"] == str(copy)
    assert field(Path(run["outputs"][0]), PURPOSE).startswith("Full purpose.")

