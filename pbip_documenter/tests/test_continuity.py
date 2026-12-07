"""Document continuity: owner-maintained Word content survives regeneration."""

from __future__ import annotations

import base64
import io
import json
import shutil
import zipfile
from pathlib import Path
from typing import Any

import pytest
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

from pbip_documenter import bootstrap, cli
from pbip_documenter.continuity import package
from pbip_documenter.continuity.fields import Place, content_text, locate, regions
from pbip_documenter.continuity.transfer import notice, transfer
from pbip_documenter.docx_render.tables import _add_hyperlink
from pbip_documenter.tests.helpers import add_table, mini_project

LEGACY = Path(__file__).parent / "data" / "legacy_sales_5.13.docx"

OWNER = Place("row", "Document control", "Document Owner")
REFRESH = Place("row", "2.2 Connectivity and refresh", "Refresh schedule")
PURPOSE = Place("block", "1.1 Purpose")
SCOPE = Place("block", "Business scope")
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
        "field": "scope", "reason": "review requested in the previous version is still open"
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
