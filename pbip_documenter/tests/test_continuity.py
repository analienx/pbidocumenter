"""Document continuity: owner-maintained Word content survives regeneration."""

from __future__ import annotations

import base64
import io
import json
import os
import shutil
import zipfile
from pathlib import Path
from typing import Any

import pytest
from docx import Document
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn

from pbip_documenter import bootstrap, cli
from pbip_documenter.continuity import package
from pbip_documenter.continuity import plan as plan_module
from pbip_documenter.continuity.fields import Place, content_text, locate, regions, section_hashes
from pbip_documenter.continuity.transfer import notice, transfer
from pbip_documenter.docx_render.tables import _add_hyperlink
from pbip_documenter.tests.helpers import add_table, mini_project

LEGACY = Path(__file__).parent / "data" / "legacy_sales_5.13.docx"

OWNER = Place("row", "Document control", "Document Owner")
REFRESH = Place("row", "2.2 Connectivity and refresh", "Refresh schedule")
PURPOSE = Place("block", "1.1 Purpose")
SCOPE = Place("block", "Business scope")
CMDB = Place("row", "Document control", "CMDB ID")
DOCID = Place("row", "Document control", "Document ID")
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
MC_NS = "http://schemas.openxmlformats.org/markup-compatibility/2006"
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def gen(
    capsys: pytest.CaptureFixture[str], project: Path, out: Path | None, *extra: str
) -> tuple[int, dict[str, Any]]:
    destination = ["--output-dir", str(out)] if out else []
    code = bootstrap.main(["generate", str(project), *destination, "--json", *extra])
    result = json.loads(capsys.readouterr().out)
    assert result["exit_code"] == code
    return code, dict(result)


def edit(path: Path, dest: Path, values: dict[Place, list[str]]) -> Path:
    doc = Document(str(path))
    for place, lines in values.items():
        target = locate(regions(doc), place)
        assert target is not None, place
        target.replace([notice(line) for line in lines])
    doc.save(str(dest))
    return dest


def field(path: Path, place: Place) -> str:
    target = locate(regions(Document(str(path))), place)
    assert target is not None, place
    return content_text(target.items)


def ours(entries: dict[str, bytes]) -> str:
    """The continuity part; templates may carry other customXml items."""
    return next(n for n, data in entries.items() if n.startswith("customXml/item") and b"pbipd" in data)


def only(result: dict[str, Any]) -> dict[str, Any]:
    (item,) = result["continuity"]
    return dict(item)


@pytest.fixture
def project(tmp_path: Path) -> Path:
    return mini_project(tmp_path / "src", "Sales")


def test_owner_content_survives_many_releases_and_renamed_copies(
    tmp_path: Path, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "out"
    code, first = gen(capsys, project, out)
    v10 = Path(first["outputs"][0])
    assert code == 0 and v10.name == "Sales_DesignSpecification_default_v1.0.docx"
    assert only(first)["status"] == "initial"
    original = v10.read_bytes()

    # The owner completes fields in Word and saves under another name.
    edit(v10, out / "Sales" / "Sales reviewed by finance.docx", {
        OWNER: ["Jane Owner"], PURPOSE: ["Monitor profitability.", "Second paragraph."],
        SCOPE: ["European retail only."], REFRESH: ["Daily 06:00"],
    })
    add_table(project, "Budget")
    code, second = gen(capsys, project, out)
    v11 = Path(second["outputs"][0])
    assert code == 0 and v11.name.endswith("_v1.1.docx")
    report = only(second)
    assert report["status"] == "continue" and report["previous_version"] == "1.0"
    assert report["contributions"]["carried"] == 4 and report["contributions"]["not_carried"] == 0
    # Only the field that depends on the changed table set needs review; refresh does not.
    assert [item["field"] for item in report["review_items"]] == ["scope"]
    assert field(v11, OWNER) == "Jane Owner"
    assert field(v11, PURPOSE) == "Monitor profitability.\nSecond paragraph."
    assert field(v11, REFRESH) == "Daily 06:00"
    assert "[REVIEW:" in "\n".join(p.text for p in Document(str(v11)).paragraphs)
    assert v10.read_bytes() == original

    # Ownership persists although the owner never touched v1.1 again; the open review stays open.
    latest = v11
    for expected in ("1.2", "1.3", "1.4"):
        code, again = gen(capsys, project, out, "--force")
        latest = Path(again["outputs"][0])
        assert code == 0 and latest.name.endswith(f"_v{expected}.docx")
        assert field(latest, PURPOSE) == "Monitor profitability.\nSecond paragraph."
        assert field(latest, OWNER) == "Jane Owner"
    rows = [[c.text for c in r.cells] for r in Document(str(latest)).tables[-1].rows][1:]
    assert [r[0] for r in rows if r[0]] == ["1.0", "1.1", "1.2", "1.3", "1.4"]
    assert only(again)["review_items"] == [{
        "field": "scope", "label": "Business scope", "reason": "review requested in the previous version is still open"
    }]


def test_unchanged_source_is_current_and_mode_change_keeps_contributions(
    tmp_path: Path, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "out"
    _, first = gen(capsys, project, out)
    v10 = Path(first["outputs"][0])
    code, again = gen(capsys, project, out)
    assert code == 0 and again["outputs"] == [] and only(again)["status"] == "current"
    assert sorted(p.name for p in (out / "Sales").glob("*.docx")) == [v10.name]
    assert [d["code"] for d in again["diagnostics"]] == ["SOURCE_UNCHANGED"]

    edit(v10, v10, {OWNER: ["Jane Owner"]})
    code, full = gen(capsys, project, out, "--mode", "full")
    assert code == 0 and full["outputs"][0].endswith("DesignSpecification_full_v1.1.docx")
    assert field(Path(full["outputs"][0]), OWNER) == "Jane Owner"


def test_cleared_field_is_not_resurrected(
    tmp_path: Path, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "out"
    _, first = gen(capsys, project, out)
    v10 = Path(first["outputs"][0])
    edit(v10, v10, {OWNER: ["Jane Owner"]})
    _, second = gen(capsys, project, out, "--force")
    v11 = Path(second["outputs"][0])
    edit(v11, v11, {OWNER: []})
    _, third = gen(capsys, project, out, "--force")
    assert field(Path(third["outputs"][0]), OWNER) == ""


def test_documents_without_metadata_are_recovered_conservatively(
    tmp_path: Path, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "out"
    _, first = gen(capsys, project, out)
    v10 = edit(Path(first["outputs"][0]), Path(first["outputs"][0]), {PURPOSE: ["Owner purpose."]})
    # A sanitiser removed the continuity part: the document is now a legacy, unmanaged file.
    with zipfile.ZipFile(v10) as z:
        entries = {i.filename: z.read(i) for i in z.infolist()}
    entries[ours(entries)] = b'<?xml version="1.0"?><other xmlns="urn:other"/>'
    with zipfile.ZipFile(v10, "w") as z:
        for name, data in entries.items():
            z.writestr(name, data)
    code, second = gen(capsys, project, out)
    report = only(second)
    assert code == 0 and report["legacy_import"] is True
    assert field(Path(second["outputs"][0]), PURPOSE).startswith("Owner purpose.")
    # Only the edited field is carried; untouched current defaults are regenerated without spurious reviews.
    assert [item["field"] for item in report["review_items"]] == ["purpose"]
    assert report["review_items"][0]["reason"].startswith("recovered from an earlier document")
    assert report["contributions"]["carried"] == 1 and report["contributions"]["not_located"] == 0
    assert field(Path(second["outputs"][0]), OWNER).startswith("[To be confirmed]")  # untouched: regenerated


def test_divergent_copies_require_an_explicit_choice(
    tmp_path: Path, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "out"
    _, first = gen(capsys, project, out)
    v10 = Path(first["outputs"][0])
    edit(v10, out / "Sales" / "copy A.docx", {OWNER: ["A"]})
    edit(v10, out / "Sales" / "copy B.docx", {OWNER: ["B"]})
    before = sorted(p.name for p in (out / "Sales").glob("*"))
    code, failed = gen(capsys, project, out, "--force")
    assert code == 2 and failed["outputs"] == []
    assert [d["code"] for d in failed["diagnostics"]] == ["PREDECESSOR_AMBIGUOUS"]
    assert sorted(p.name for p in (out / "Sales").glob("*")) == before
    code, chosen = gen(capsys, project, out, "--force", "--previous", str(out / "Sales" / "copy B.docx"))
    assert code == 0 and field(Path(chosen["outputs"][0]), OWNER) == "B"


def test_previous_document_of_another_report_is_refused(
    tmp_path: Path, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    other = mini_project(tmp_path / "src", "Finance")
    _, first = gen(capsys, project, tmp_path / "out")
    code, failed = gen(capsys, other, tmp_path / "out2", "--previous", first["outputs"][0])
    assert code == 2 and failed["diagnostics"][0]["code"] == "PREDECESSOR_IDENTITY_MISMATCH"
    assert not (tmp_path / "out2").exists()


def test_unresolved_tracked_changes_block_generation(
    tmp_path: Path, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "out"
    _, first = gen(capsys, project, out)
    v10 = Path(first["outputs"][0])
    doc = Document(str(v10))
    target = locate(regions(doc), PURPOSE)
    assert target is not None
    insertion = OxmlElement("w:ins")
    insertion.set(qn("w:id"), "1")
    insertion.set(qn("w:author"), "Reviewer")
    insertion.append(notice("Proposed purpose")._p if hasattr(notice("x"), "_p") else notice("Proposed purpose")[0])
    paragraph = OxmlElement("w:p")
    paragraph.append(insertion)
    target.replace([paragraph])
    doc.save(str(v10))
    code, failed = gen(capsys, project, out, "--force")
    assert code == 2 and failed["diagnostics"][0]["code"] == "PREDECESSOR_TRACKED_CHANGES"
    assert failed["outputs"] == []


def test_dry_run_plans_without_writing_or_exposing_business_text(
    tmp_path: Path, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "out"
    _, first = gen(capsys, project, out)
    edit(Path(first["outputs"][0]), Path(first["outputs"][0]), {OWNER: ["Confidential Person"]})
    before = {p.name: p.read_bytes() for p in (out / "Sales").iterdir()}
    code = bootstrap.main(["generate", str(project), "--output-dir", str(out), "--force", "--dry-run", "--json"])
    raw = capsys.readouterr().out
    result = json.loads(raw)
    assert code == 0 and only(result)["status"] == "continue" and only(result)["contributions"]["carried"] == 1
    assert result["planned_outputs"][0].endswith("_v1.1.docx") and not Path(result["planned_outputs"][0]).exists()
    assert {p.name: p.read_bytes() for p in (out / "Sales").iterdir()} == before
    assert "Confidential Person" not in raw


def test_previous_document_saved_during_generation_prevents_publication(
    tmp_path: Path, project: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "out"
    _, first = gen(capsys, project, out)
    v10 = Path(first["outputs"][0])
    real = cli.build_doc

    def build_then_user_saves(*args: Any, **kwargs: Any) -> Any:
        doc = real(*args, **kwargs)
        edit(v10, v10, {OWNER: ["Saved while generating"]})
        return doc

    monkeypatch.setattr(cli, "build_doc", build_then_user_saves)
    code, failed = gen(capsys, project, out, "--force")
    assert code == 3 and failed["diagnostics"][0]["code"] == "PREDECESSOR_CHANGED"
    assert not list((out / "Sales").glob("*_v1.1.docx"))


def test_edited_or_unmanaged_output_is_never_replaced(
    tmp_path: Path, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = tmp_path / "spec.docx"
    code, first = gen(capsys, project, None, "--output", str(target))
    assert code == 0 and first["outputs"] == [str(target.resolve())]
    edit(target, target, {OWNER: ["Jane Owner"]})
    edited = target.read_bytes()
    code, refused = gen(capsys, project, None, "--output", str(target), "--force")
    assert code == 2 and refused["diagnostics"][0]["code"] == "OUTPUT_EDITED"
    code, refused = gen(capsys, project, None, "--output", str(target), "--no-overwrite", "--force")
    assert code == 2 and "OUTPUT_EXISTS" in {d["code"] for d in refused["diagnostics"]}
    assert target.read_bytes() == edited
    # A continuation goes to a new path and inherits the edits.
    code, ok = gen(capsys, project, None, "--output", str(tmp_path / "next.docx"),
                   "--previous", str(target), "--force")
    assert code == 0 and field(tmp_path / "next.docx", OWNER) == "Jane Owner"


def test_metadata_part_survives_a_word_style_round_trip(
    tmp_path: Path, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, first = gen(capsys, project, tmp_path / "out")
    path = Path(first["outputs"][0])
    Document(str(path)).save(str(path))
    meta, _ = package.read_meta(path)
    assert meta is not None and meta["document_version"] == "1.0" and meta["identity"] == "name:sales"
    assert "Jane" not in json.dumps(meta)


def test_future_metadata_schema_is_reported_not_guessed(
    tmp_path: Path, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "out"
    _, first = gen(capsys, project, out)
    path = Path(first["outputs"][0])
    with zipfile.ZipFile(path) as z:
        entries = {i.filename: z.read(i) for i in z.infolist()}
    name = ours(entries)
    entries[name] = entries[name].replace(b'"schema":1', b'"schema":99')
    with zipfile.ZipFile(path, "w") as z:
        for member, data in entries.items():
            z.writestr(member, data)
    code, failed = gen(capsys, project, out, "--force")
    assert code == 2 and failed["diagnostics"][0]["code"] == "PREDECESSOR_METADATA_UNSUPPORTED"


def test_transfer_remaps_links_and_images_and_leaves_unsafe_content_behind() -> None:
    src, dst = Document(), Document()
    paragraph = src.add_paragraph("See ")
    _add_hyperlink(paragraph, "runbook", "https://example.test/runbook")
    bookmark = OxmlElement("w:bookmarkStart")
    bookmark.set(qn("w:id"), "7")
    bookmark.set(qn("w:name"), "stale")
    paragraph._p.append(bookmark)
    src.add_picture(io.BytesIO(PNG))
    chart = src.add_paragraph("object")
    chart._p.append(OxmlElement("w:object"))
    clones, skipped = transfer([p._p for p in src.paragraphs], src, dst, "1.2")
    assert skipped == 1
    for clone in clones:
        dst.element.body.insert(0, clone)
    assert not list(dst.element.body.iter(qn("w:bookmarkStart")))
    targets = [r.target_ref for r in dst.part.rels.values() if r.is_external]
    assert targets == ["https://example.test/runbook"]
    assert len(dst.inline_shapes) == 1
    assert "[NOT CARRIED]" in dst.element.body.xpath("string(.)") and "version 1.2" in dst.element.body.xpath("string(.)")
    stream = io.BytesIO()
    dst.save(stream)
    Document(io.BytesIO(stream.getvalue()))  # still a valid Word package


def test_real_report_identity_follows_logical_id_across_folder_rename(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    example = Path(__file__).parents[2] / "examples" / "contoso-retail"
    first_copy = tmp_path / "one" / "Contoso"
    shutil.copytree(example, first_copy)
    out = tmp_path / "out"
    _, first = gen(capsys, first_copy, out)
    edit(Path(first["outputs"][0]), Path(first["outputs"][0]), {OWNER: ["Jane Owner"]})
    renamed = tmp_path / "two" / "Contoso"
    shutil.copytree(example, renamed)
    code, second = gen(capsys, renamed, out, "--force")
    assert code == 0 and only(second)["identity_match"] == "report"
    assert field(Path(second["outputs"][0]), OWNER) == "Jane Owner"


def test_real_document_from_the_previous_generator_is_continued(
    tmp_path: Path, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The fixture was generated by 5.13.0 (before continuity existed) and is not derived from current output."""
    old = tmp_path / "out" / "Sales" / "Sales_DesignSpecification_default.docx"
    old.parent.mkdir(parents=True)
    shutil.copy(LEGACY, old)
    edit(old, old, {PURPOSE: ["Owner purpose written in Word."]})
    before = old.read_bytes()
    code, result = gen(capsys, project, tmp_path / "out")
    report = only(result)
    assert code == 0 and report["legacy_import"] is True and report["output_version"] == "1.1"
    assert [item["field"] for item in report["review_items"]] == ["purpose"]
    assert report["contributions"]["carried"] == 1 and report["contributions"]["not_located"] == 0
    new = Path(result["outputs"][0])
    assert field(new, PURPOSE) == "Owner purpose written in Word."
    assert field(new, OWNER) == "[To be confirmed]" and field(new, SCOPE).startswith("[SUGGESTED]")
    assert old.read_bytes() == before
    rows = [[c.text for c in r.cells] for r in Document(str(new)).tables[-1].rows][1:]
    assert [r[0] for r in rows if r[0]] == ["1.0", "1.1"]


def test_newest_owner_edit_wins_when_a_field_appears_twice(
    tmp_path: Path, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    control = Place("row", "Document control", "Business Owner")
    support = Place("row", "4.1 Support contacts", "Business Owner")
    out = tmp_path / "out"
    _, first = gen(capsys, project, out)
    v10 = Path(first["outputs"][0])
    edit(v10, v10, {control: ["Owner A"]})
    _, second = gen(capsys, project, out, "--force")
    v11 = Path(second["outputs"][0])
    assert field(v11, control) == field(v11, support) == "Owner A"
    edit(v11, v11, {support: ["Owner B"]})  # the owner later corrected only the support contacts table
    _, third = gen(capsys, project, out, "--force")
    v12 = Path(third["outputs"][0])
    assert field(v12, control) == field(v12, support) == "Owner B"


def test_unsupported_image_format_is_left_behind_not_a_crash() -> None:
    from docx.opc.constants import RELATIONSHIP_TYPE as RT
    from docx.opc.packuri import PackURI
    from docx.opc.part import Part

    src, dst = Document(), Document()
    emf = Part(PackURI("/word/media/image9.emf"), "image/x-emf", b"not a raster image", src.part.package)
    paragraph = src.add_paragraph("Pasted from Excel")
    run = OxmlElement("w:r")
    run.set(qn("r:embed"), src.part.relate_to(emf, RT.IMAGE))
    paragraph._p.append(run)
    clones, skipped = transfer([paragraph._p], src, dst, "1.0")
    assert skipped == 1 and "image in an unsupported format" in clones[0].xpath("string(.)")


def test_page_header_follows_the_owners_document_and_cmdb_ids(
    tmp_path: Path, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def header(path: Path) -> str:
        rows = Document(str(path)).sections[0].header.tables[0].rows
        return " | ".join(cell.text for row in rows for cell in row.cells)

    out = tmp_path / "out"
    _, first = gen(capsys, project, out)
    v10 = Path(first["outputs"][0])
    assert "[To be confirmed]" in header(v10) and "Revision: 1.0" in header(v10)
    edit(v10, v10, {CMDB: ["CI0012345"], DOCID: ["DOC-2026-0042"]})
    _, second = gen(capsys, project, out, "--force")
    v11 = Path(second["outputs"][0])
    text = header(v11)
    assert "CI0012345" in text and "DOC-2026-0042" in text and "Revision: 1.1" in text
    assert "[To be confirmed]" not in text
    assert field(v11, DOCID) == "DOC-2026-0042" and field(v11, CMDB) == "CI0012345"  # and in the body
    assert field(v11, Place("row", "Document control", "Report ID"))  # the generated technical ID stays visible


def test_text_box_copies_added_by_word_are_not_counted_as_text() -> None:
    """Word saves every text box twice (DrawingML plus a VML fallback); both are one piece of text."""
    paragraph = parse_xml(
        f'<w:p xmlns:w="{W_NS}" xmlns:mc="{MC_NS}"><w:r><w:t>Label</w:t></w:r><mc:AlternateContent>'
        "<mc:Choice><w:r><w:t>Box</w:t></w:r></mc:Choice>"
        "<mc:Fallback><w:r><w:t>Box</w:t></w:r></mc:Fallback></mc:AlternateContent></w:p>"
    )
    assert content_text([paragraph]) == "LabelBox"


def test_whitespace_reflow_by_word_is_not_an_edit() -> None:
    def fingerprint(text: str) -> str:
        doc = Document()
        doc.add_heading("Report page — Stores", level=2)
        doc.add_paragraph(text)
        return section_hashes(regions(doc))["Report page — Stores"]

    assert fingerprint("Sales per Active Bar") == fingerprint("Sales per ActiveBar")  # Word dropped a space
    assert fingerprint("Sales per Active Bar") != fingerprint("Sales per Passive Bar")  # a changed word is an edit


def test_word_list_items_keep_their_bullets_and_levels() -> None:
    src, dst = Document(), Document()
    numbering = src.part.numbering_part.element
    for num_id, fmt in (("91", "bullet"), ("92", "decimal")):
        numbering.append(parse_xml(
            f'<w:abstractNum xmlns:w="{W_NS}" w:abstractNumId="{num_id}"><w:lvl w:ilvl="0"><w:numFmt w:val="{fmt}"/>'
            "</w:lvl></w:abstractNum>"))
        numbering.append(parse_xml(
            f'<w:num xmlns:w="{W_NS}" w:numId="{num_id}"><w:abstractNumId w:val="{num_id}"/></w:num>'))

    def item(text: str, num_id: str, level: int) -> Any:
        paragraph = src.add_paragraph(text, style="List Paragraph")  # what Word calls every list item
        paragraph._p.get_or_add_pPr().append(parse_xml(
            f'<w:numPr xmlns:w="{W_NS}"><w:ilvl w:val="{level}"/><w:numId w:val="{num_id}"/></w:numPr>'))
        return paragraph._p

    clones, skipped = transfer([item("a", "91", 0), item("b", "91", 1), item("c", "92", 0), item("d", "0", 0)],
                               src, dst, "1.0")
    names = {style.style_id: style.name for style in dst.styles}
    used = [names[c.find(qn("w:pPr")).find(qn("w:pStyle")).get(qn("w:val"))] for c in clones]
    assert skipped == 0
    assert used == ["List Bullet", "List Bullet 2", "List Number", "List Paragraph"]
    # bullets and the destination's own styles carry their markers; a numbered list gets its own restarted instance
    assert [c.find(qn("w:pPr")).find(qn("w:numPr")) is not None for c in clones] == [False, False, True, False]



def test_damaged_continuity_part_is_treated_like_a_document_without_metadata(
    tmp_path: Path, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "out"
    _, first = gen(capsys, project, out)
    v10 = Path(first["outputs"][0])
    edit(v10, v10, {PURPOSE: ["Owner purpose."]})
    with zipfile.ZipFile(v10) as zin:
        entries = {n: zin.read(n) for n in zin.namelist()}
    part = ours(entries)
    entries[part] = entries[part].replace(b'"schema":1', b'"schema":1,}')  # no longer valid JSON
    with zipfile.ZipFile(v10, "w", zipfile.ZIP_DEFLATED) as zout:
        for name, data in entries.items():
            zout.writestr(name, data)
    assert package.read_meta(v10)[0] is None  # recoverable, not an error
    code, second = gen(capsys, project, out)
    assert code == 0 and only(second)["legacy_import"] is True
    assert field(Path(second["outputs"][0]), PURPOSE) == "Owner purpose."


def test_locked_output_is_a_clear_refusal_not_a_crash(
    tmp_path: Path, project: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    real = os.replace

    def locked(src: Any, dst: Any) -> None:
        if not str(src).endswith(".stamp"):
            raise PermissionError(13, "The process cannot access the file")
        real(src, dst)

    monkeypatch.setattr(os, "replace", locked)
    code, result = gen(capsys, project, tmp_path / "out")
    assert code == 2 and result["diagnostics"][0]["code"] == "OUTPUT_LOCKED"
    assert "Word" in result["diagnostics"][0]["message"] and result["diagnostics"][0]["hint"]
    assert not list((tmp_path / "out").rglob("*.docx"))


def test_previous_document_open_in_word_is_warned_about(
    tmp_path: Path, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "out"
    _, first = gen(capsys, project, out)
    v10 = Path(first["outputs"][0])
    (v10.parent / ("~$" + v10.name[2:])).write_bytes(b"owner file")  # what Word leaves next to an open document
    code, second = gen(capsys, project, out, "--force")
    assert code == 0 and Path(second["outputs"][0]).is_file()
    warning = next(d for d in second["diagnostics"] if d["code"] == "PREDECESSOR_OPEN")
    assert warning["severity"] == "warning" and "unsaved" in warning["message"]


def test_unexpected_failures_say_what_failed(
    tmp_path: Path, project: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(**_: Any) -> Any:
        raise KeyError("lineage")

    monkeypatch.setattr("pbip_documenter.cli_v1.make_plan", boom)
    code, result = gen(capsys, project, tmp_path / "out")
    assert code == 5 and result["diagnostics"][0]["code"] == "UNEXPECTED_ERROR"
    assert "KeyError" in result["diagnostics"][0]["message"] and "lineage" in result["diagnostics"][0]["message"]


def _insert_after(doc: Any, anchor: Any, *paragraphs: tuple[str, str | None]) -> None:
    for text, style in paragraphs:
        element = doc.add_paragraph(text, style=style)._p
        anchor.addnext(element)
        anchor = element


def test_sections_added_by_the_owner_come_back_where_they_were(
    tmp_path: Path, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "out"
    _, first = gen(capsys, project, out)
    v10 = Path(first["outputs"][0])
    doc = Document(str(v10))
    anchor = locate(regions(doc), Place("block", "1.5 Assumptions, dependencies and limitations")).items[-1]  # type: ignore[union-attr]
    _insert_after(doc, anchor, ("1.6 Risks", "Heading 2"), ("Vendor lock-in is accepted.", None))
    doc.add_heading("Appendix A", level=1)
    doc.add_paragraph("Decision log.")
    doc.save(str(v10))

    _, second = gen(capsys, project, out, "--force")
    report = only(second)
    assert report["owner_sections_carried"] == 2 and report["unrecognised_sections"] == 0

    def layout(path: str) -> list[tuple[str, str]]:
        return [(p.style.name if p.style else "", p.text) for p in Document(path).paragraphs if p.text.strip()]

    lines = layout(second["outputs"][0])
    texts = [t for _, t in lines]
    risks = texts.index("1.6 Risks")
    assert texts.index("Vendor lock-in is accepted.") == risks + 1
    assert any("1.5 Assumptions" in t for t in texts[:risks]) and "Solution and operations" in " ".join(texts[risks + 2:risks + 4])
    assert texts[-2:] == ["Appendix A", "Decision log."]

    _, third = gen(capsys, project, out, "--force")  # carried again, never duplicated, never "edited generated"
    again = only(third)
    assert again["owner_sections_carried"] == 2 and again["edited_generated_sections"] == 0
    assert [t for _, t in layout(third["outputs"][0])].count("1.6 Risks") == 1


def test_a_heading_inserted_inside_generated_content_is_reported_not_moved(
    tmp_path: Path, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "out"
    _, first = gen(capsys, project, out)
    v10 = Path(first["outputs"][0])
    doc = Document(str(v10))
    meta, _ = package.read_meta(v10)
    assert meta is not None
    found = regions(doc)
    generated = next(r for i, r in enumerate(found[:-1]) if r.text in meta["sections"] and found[i + 1].text in meta["sections"])
    _insert_after(doc, generated.heading, ("Stray note", "Heading 3"), ("Typed into the middle of generated text.", None))
    doc.save(str(v10))
    _, second = gen(capsys, project, out, "--force")
    assert only(second)["unrecognised_sections"] == 1 and only(second)["owner_sections_carried"] == 0
    lines = [(p.style.name if p.style else "", p.text) for p in Document(second["outputs"][0]).paragraphs]
    assert not any(style.startswith("Heading") and text == "Stray note" for style, text in lines)  # not carried
    assert "Typed into the middle of generated text." not in [text for _, text in lines]
    assert any("Stray note" in text and "not carried" in text for _, text in lines)  # but named in the summary


def test_each_carried_numbered_list_restarts_at_one() -> None:
    src, dst = Document(), Document()
    numbering = src.part.numbering_part.element
    for num_id in ("92", "93"):
        numbering.append(parse_xml(
            f'<w:abstractNum xmlns:w="{W_NS}" w:abstractNumId="{num_id}"><w:lvl w:ilvl="0"><w:numFmt w:val="decimal"/>'
            "</w:lvl></w:abstractNum>"))
        numbering.append(parse_xml(
            f'<w:num xmlns:w="{W_NS}" w:numId="{num_id}"><w:abstractNumId w:val="{num_id}"/></w:num>'))

    def step(text: str, num_id: str) -> Any:
        paragraph = src.add_paragraph(text, style="List Paragraph")
        paragraph._p.get_or_add_pPr().append(parse_xml(
            f'<w:numPr xmlns:w="{W_NS}"><w:ilvl w:val="0"/><w:numId w:val="{num_id}"/></w:numPr>'))
        return paragraph._p

    first, _ = transfer([step("a", "92"), step("b", "92"), step("c", "93")], src, dst, "1.0")
    second, _ = transfer([step("d", "92")], src, dst, "1.0")  # another owner area, carried separately

    def used(element: Any) -> str:
        return str(element.find(qn("w:pPr")).find(qn("w:numPr")).find(qn("w:numId")).get(qn("w:val")))

    ids = [used(c) for c in [*first, *second]]
    assert ids[0] == ids[1]  # one list stays one list
    assert len(set(ids)) == 3  # a second list, and the same list in another area, each get their own instance
    registered = dst.part.numbering_part.element
    for num_id in set(ids):
        starts = registered.xpath(f'w:num[@w:numId="{num_id}"]/w:lvlOverride/w:startOverride/@w:val')
        assert starts and set(starts) == {"1"}  # every level of the carried list starts again, nested ones included


def test_two_places_edited_differently_keep_the_first_and_show_the_other_in_the_document(
    tmp_path: Path, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    doc_owner = Place("row", "Document control", "Business Owner")
    support_owner = Place("row", "4.1 Support contacts", "Business Owner")
    out = tmp_path / "out"
    _, first = gen(capsys, project, out)
    v10 = Path(first["outputs"][0])
    edit(v10, v10, {doc_owner: ["Owner A"], support_owner: ["Owner B"]})

    _, second = gen(capsys, project, out, "--force")
    v11 = Path(second["outputs"][0])
    review = next(i for i in only(second)["review_items"] if i["field"] == "business_owner")
    assert "edited differently" in review["reason"] and "Owner B" not in json.dumps(second)  # no text in the JSON
    assert field(v11, doc_owner) == field(v11, support_owner) == "Owner A"
    lines = [p.text for t in Document(str(v11)).tables for r in t.rows for c in r.cells for p in c.paragraphs]
    assert any(t.startswith("[REVIEW:") and "Owner B" in t for t in lines)  # shown where the owner will see it

    edit(v11, v11, {support_owner: ["Owner C"]})  # the owner settles it by editing one place
    _, third = gen(capsys, project, out, "--force")
    v12 = Path(third["outputs"][0])
    assert field(v12, doc_owner) == field(v12, support_owner) == "Owner C"
    assert not any("edited differently" in i["reason"] for i in only(third)["review_items"])


def test_text_output_lists_what_needs_review_and_what_to_do(
    tmp_path: Path, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "out"
    _, first = gen(capsys, project, out)
    v10 = Path(first["outputs"][0])
    edit(v10, v10, {PURPOSE: ["Owner purpose."], SCOPE: ["Owner scope."]})
    add_table(project, "Budget")
    assert bootstrap.main(["generate", str(project), "--output-dir", str(out)]) == 0
    text = capsys.readouterr().out
    assert "UPDATED" in text and "v1.0" in text and "v1.1" in text and "Carried forward   2 owner areas" in text
    assert "To review (1)" in text and "Business scope  tables changed since version 1.0" in text
    assert "delete the line once confirmed" in text and "1 to review" in text
    assert chr(27) not in text  # captured output carries no colour codes


def test_text_output_for_a_recovered_document_says_so(
    tmp_path: Path, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    old = tmp_path / "out" / "Sales" / "Sales_DesignSpecification_default.docx"
    old.parent.mkdir(parents=True)
    shutil.copy(LEGACY, old)
    edit(old, old, {PURPOSE: ["Owner purpose written in Word."]})
    assert bootstrap.main(["generate", str(project), "--output-dir", str(tmp_path / "out")]) == 0
    text = capsys.readouterr().out
    assert "Recovered from a document without continuity data" in text and "1.1 Purpose" in text


def _retitle(paragraph: Any, text: str) -> None:
    """Retype a heading or label the way Word does: the text changes, a collapsed bookmark stays."""
    runs = paragraph.runs
    runs[0].text = text
    for run in runs[1:]:
        run._r.getparent().remove(run._r)


def _heading(doc: Any, text: str) -> Any:
    return next(p for p in doc.paragraphs if p.text.strip() == text)


def _label_cell(doc: Any, label: str) -> Any:
    return next(r.cells[0] for t in doc.tables for r in t.rows if r.cells[0].text.strip() == label)


def test_renamed_headings_and_labels_still_find_their_owner_content(
    tmp_path: Path, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "out"
    _, first = gen(capsys, project, out)
    v10 = Path(first["outputs"][0])
    edit(v10, v10, {PURPOSE: ["Owner purpose."], REFRESH: ["Daily 06:00."], SCOPE: ["Owner scope."]})
    doc = Document(str(v10))
    _retitle(_heading(doc, "1.1 Purpose"), "1.1 Why this exists")  # different words
    _retitle(_heading(doc, "Business scope"), "What is covered")
    _retitle(_label_cell(doc, "Refresh schedule").paragraphs[0], "Refresh cadence")
    _retitle(_heading(doc, "2.2 Connectivity and refresh"), "2.2 Data refresh")  # the table's own heading
    doc.save(str(v10))

    _, second = gen(capsys, project, out, "--force")
    report = only(second)
    assert report["contributions"]["carried"] == 3 and report["contributions"]["not_located"] == 0
    assert report["owner_sections_carried"] == 0 and report["unrecognised_sections"] == 0  # no duplicated section
    v11 = Path(second["outputs"][0])
    assert field(v11, PURPOSE) == "Owner purpose." and field(v11, REFRESH) == "Daily 06:00."
    assert field(v11, SCOPE) == "Owner scope."
    texts = [p.text.strip() for p in Document(str(v11)).paragraphs]
    assert "1.1 Purpose" in texts and "1.1 Why this exists" not in texts  # standard structure is restored


def test_older_documents_without_anchors_tolerate_renumbering_but_report_real_renames(
    tmp_path: Path, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "out"
    _, first = gen(capsys, project, out)
    v10 = Path(first["outputs"][0])
    edit(v10, v10, {PURPOSE: ["Owner purpose."], REFRESH: ["Daily 06:00."]})
    doc = Document(str(v10))
    for mark in list(doc.element.body.iter(qn("w:bookmarkStart"))):  # as written before anchors existed
        if (mark.get(qn("w:name")) or "").startswith("_pbipd_"):
            mark.getnext().getparent().remove(mark.getnext())
            mark.getparent().remove(mark)
    _retitle(_heading(doc, "1.1 Purpose"), "1.9  PURPOSE")  # renumbered and re-cased: still the same words
    _retitle(_label_cell(doc, "Refresh schedule").paragraphs[0], "Refresh cadence")  # new words: cannot be known
    doc.save(str(v10))

    _, second = gen(capsys, project, out, "--force")
    report = only(second)
    assert field(Path(second["outputs"][0]), PURPOSE) == "Owner purpose."
    assert report["not_located_fields"] == ["Refresh schedule"] and report["contributions"]["not_located"] == 1


def _report_project(root: Path, name: str, logical_id: str) -> Path:
    """A project whose report has an identifier, which is what lets a renamed folder be recognised."""
    folder = mini_project(root, name)
    report = folder / "Sales.Report"
    pages = report / "definition" / "pages"
    pages.mkdir(parents=True)
    (pages / "pages.json").write_text('{"pageOrder": []}', encoding="utf-8")
    (report / "definition" / "report.json").write_text("{}", encoding="utf-8")
    (report / "definition.pbir").write_text('{"version": "4.0"}', encoding="utf-8")
    (report / ".platform").write_text(json.dumps({
        "metadata": {"type": "Report", "displayName": "Sales"}, "config": {"logicalId": logical_id},
    }), encoding="utf-8")
    return folder


def _older_release(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(plan_module, "VERSION", "6.1.2")
    monkeypatch.setattr(plan_module, "OUTPUT_CHANGED_IN", (6, 1, 0))


def test_a_plain_run_after_an_upgrade_refreshes_the_document_once(
    tmp_path: Path, project: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "out"
    with monkeypatch.context() as older:
        _older_release(older)
        _, first = gen(capsys, project, out)
        v10 = Path(first["outputs"][0])
        edit(v10, v10, {OWNER: ["Jane Owner"], SCOPE: ["European retail only."]})
        assert only(gen(capsys, project, out)[1])["status"] == "current"
    before = v10.read_bytes()
    code, second = gen(capsys, project, out)
    v11 = Path(second["outputs"][0])
    assert code == 0 and v11.name.endswith("_v1.1.docx") and v10.read_bytes() == before
    assert [d["code"] for d in second["diagnostics"]] == ["LAYOUT_REFRESHED"]
    assert only(second)["review_items"] == [] and field(v11, OWNER) == "Jane Owner"
    history = Document(str(v11)).tables[-1]
    assert any("source unchanged" in cell.text for row in history.rows for cell in row.cells)
    assert only(gen(capsys, project, out)[1])["status"] == "current"


def test_saved_dax_queries_do_not_count_as_a_change_after_an_upgrade(
    tmp_path: Path, project: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Releases before 6.3 left these files out of the fingerprint that they stored."""
    out = tmp_path / "out"
    with monkeypatch.context() as older:
        _older_release(older)
        gen(capsys, project, out)
    (next(project.glob("*.SemanticModel")) / "DAXQueries").mkdir()
    query = next(project.glob("*.SemanticModel")) / "DAXQueries" / "Query 1.dax"
    query.write_text("EVALUATE Sales", encoding="utf-8")
    assert [d["code"] for d in gen(capsys, project, out)[1]["diagnostics"]] == ["LAYOUT_REFRESHED"]
    query.write_text("EVALUATE Orders", encoding="utf-8")
    assert only(gen(capsys, project, out)[1])["status"] == "continue"


def test_a_report_that_gets_an_id_keeps_its_document(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    project, out = _report_project(tmp_path, "sales", "1b2c3d4e-0000-4000-8000-000000000001"), tmp_path / "out"
    platform = project / "Sales.Report" / ".platform"
    known = platform.read_bytes()
    platform.unlink()
    first = Path(gen(capsys, project, out)[1]["outputs"][0])
    edit(first, first, {OWNER: ["Jane Owner"]})
    platform.write_bytes(known)
    code, second = gen(capsys, project, out)
    assert code == 0 and field(Path(second["outputs"][0]), OWNER) == "Jane Owner"
    assert second["outputs"][0].endswith("_v1.1.docx")


def test_a_real_document_of_an_earlier_release_is_continued_by_a_plain_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The published 6.1.2 sample, filled in by an owner. The project has gained a table and a role since."""
    contoso = Path(__file__).resolve().parents[2] / "examples" / "contoso-retail"
    out = tmp_path / "out"
    v10 = out / "contoso-retail" / "contoso-retail_DesignSpecification_full_v1.0.docx"
    v10.parent.mkdir(parents=True)
    values = {OWNER: ["Jane Owner"], CMDB: ["CI-4711"], REFRESH: ["Daily 06:00"], PURPOSE: ["Monitor profit."],
              SCOPE: ["European retail only."]}
    edit(LEGACY.with_name("contoso_full_6.1.2.docx"), v10, values)
    doc = Document(str(v10))
    chapter = next(p for p in doc.paragraphs if p.text.startswith("2. ") and "Solution" in p.text
                   and str(p.style and p.style.name).startswith("Heading"))
    chapter.insert_paragraph_before("Glossary", style="Heading 2")
    chapter.insert_paragraph_before("GM means gross margin.")
    doc.save(str(v10))
    before = v10.read_bytes()

    code, result = gen(capsys, contoso, out, "--mode", "full")
    v11 = Path(result["outputs"][0])
    assert code == 0 and v11.name == "contoso-retail_DesignSpecification_full_v1.1.docx"
    report = only(result)
    assert [item["field"] for item in report["review_items"]] == ["scope"]
    assert report["contributions"]["not_carried"] == 0
    assert {place: field(v11, place) for place in values} == {place: lines[0] for place, lines in values.items()}
    text = [p.text for p in Document(str(v11)).paragraphs]
    assert text.count("Glossary") == 1 and text.count("GM means gross margin.") == 1
    assert sum("REVIEW:" in t for t in text) == 1 and not any("local-only mode" in t for t in text)
    assert v10.read_bytes() == before
    assert only(gen(capsys, contoso, out, "--mode", "full")[1])["status"] == "current"


def test_a_document_open_in_word_is_not_refreshed_behind_the_owners_back(
    tmp_path: Path, project: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "out"
    with monkeypatch.context() as older:
        _older_release(older)
        v10 = Path(gen(capsys, project, out)[1]["outputs"][0])
    lock = v10.with_name("~$" + v10.name[2:])
    lock.write_bytes(b"")
    code, result = gen(capsys, project, out)
    assert code == 0 and only(result)["status"] == "current" and result["outputs"] == []
    assert "LAYOUT_NOT_REFRESHED" in [d["code"] for d in result["diagnostics"]]
    lock.unlink()
    assert len(gen(capsys, project, out)[1]["outputs"]) == 1


def test_an_upgrade_never_turns_an_up_to_date_run_into_a_failure(
    tmp_path: Path, project: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "spec.docx"
    out = tmp_path / "out"
    with monkeypatch.context() as older:
        _older_release(older)
        gen(capsys, project, None, "--output", str(target))
        edit(target, target, {OWNER: ["Jane Owner"]})
        v10 = Path(gen(capsys, project, out)[1]["outputs"][0])
    doc = Document(str(v10))
    purpose = locate(regions(doc), PURPOSE)
    assert purpose is not None
    insertion, paragraph = OxmlElement("w:ins"), OxmlElement("w:p")
    insertion.set(qn("w:id"), "1")
    insertion.set(qn("w:author"), "Reviewer")
    run = OxmlElement("w:r")
    insertion.append(run)
    paragraph.append(insertion)
    purpose.replace([paragraph])
    doc.save(str(v10))
    for destination, args in ((None, ("--output", str(target))), (out, ())):
        code, result = gen(capsys, project, destination, *args)
        assert code == 0 and only(result)["status"] == "current" and result["outputs"] == []
        assert [d["code"] for d in result["diagnostics"]] == ["LAYOUT_NOT_REFRESHED", "SOURCE_UNCHANGED"]


def test_a_renamed_project_folder_keeps_its_document(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out, source = tmp_path / "out", tmp_path / "src"
    old = _report_project(source, "Sales", "0f0f0f0f-1111-2222-3333-444444444444")
    v10 = Path(gen(capsys, old, out)[1]["outputs"][0])
    edit(v10, v10, {OWNER: ["Jane Owner"]})
    renamed = old.rename(source / "Sales 2026")
    add_table(renamed, "Budget")
    code, moved = gen(capsys, renamed, out)
    v11 = Path(moved["outputs"][0])
    assert code == 0 and v11.parent.name == "Sales 2026" and v11.name.endswith("_v1.1.docx")
    assert field(v11, OWNER) == "Jane Owner"
    assert "PREDECESSOR_MOVED" in [d["code"] for d in moved["diagnostics"]]


def test_a_copied_project_in_the_same_run_does_not_take_the_originals_document(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out, source = tmp_path / "out", tmp_path / "src"
    original = _report_project(source, "Sales", "0f0f0f0f-1111-2222-3333-444444444444")
    gen(capsys, original, out)
    shutil.copytree(original, source / "Sales copy")
    _, both = gen(capsys, source, out)
    assert {item["project"]: item["status"] for item in both["continuity"]} == {
        "Sales": "current", "Sales copy": "initial"}


def test_the_layout_release_is_never_ahead_of_the_package() -> None:
    from pbip_documenter.version import __version__

    assert tuple(int(part) for part in __version__.split(".")) >= plan_module.OUTPUT_CHANGED_IN
