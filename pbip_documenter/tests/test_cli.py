"""End-to-end checks for public CLI behavior."""

import typing
from pathlib import Path

import pytest

from copiloter import PbipProject, build_project_summary
from pbip_documenter.cli import main

EXAMPLE_DIR = Path(__file__).parents[2] / "examples" / "contoso-retail"


def test_generates_document_for_direct_project_path(tmp_path: Path) -> typing.Any:
    output = tmp_path / "contoso.docx"

    assert main([str(EXAMPLE_DIR), "--mode", "default", "--output", str(output)]) == 0
    assert output.is_file()
    assert output.stat().st_size > 10_000


def test_contoso_sample_models_a_star_schema() -> typing.Any:
    summary = build_project_summary(PbipProject(EXAMPLE_DIR))
    model = summary["semantic_model"]
    table_names = {table["name"] for table in model["tables"]}

    # The showcase model intentionally expands beyond the original five-table
    # star schema. Keep the core-star regression while allowing new dimensions
    # and facts to be added by the active Contoso expansion work.
    assert None not in table_names
    assert {
        "Dim Customer",
        "Dim Date",
        "Dim Product",
        "Dim Store",
        "Fact Sales",
    } <= table_names
    assert model["relationship_count"] >= 4
    assert model["total_measures"] >= 6


def test_returns_error_for_empty_directory(tmp_path: Path) -> typing.Any:
    assert main([str(tmp_path)]) == 2



def test_default_output_is_written_under_current_directory(tmp_path: Path, monkeypatch: typing.Any) -> None:
    monkeypatch.chdir(tmp_path)
    assert main([str(EXAMPLE_DIR), "--mode", "default"]) == 0
    documents = list((tmp_path / "Exported Documents").rglob("*.docx"))
    assert len(documents) == 1
    assert documents[0].stat().st_size > 10_000


def test_multi_project_explicit_filename_fails_before_overwrite(tmp_path: Path, monkeypatch: typing.Any) -> None:
    from pbip_documenter import cli

    project_root = tmp_path / "projects"
    (project_root / "First").mkdir(parents=True)
    (project_root / "Second").mkdir()

    class FakeProject:
        def __init__(self, path: Path) -> None:
            self.name = path.name
            self.is_valid = self.name in {"First", "Second"}

    monkeypatch.setattr(cli, "PbipProject", FakeProject)
    output = tmp_path / "existing.docx"
    original = b"preserve-user-file"
    output.write_bytes(original)

    assert cli.main([str(project_root), "--output", str(output)]) == 2
    assert output.read_bytes() == original



def test_generated_scope_does_not_invent_business_exclusions(tmp_path: Path) -> None:
    from docx import Document

    output = tmp_path / "scope.docx"
    assert main([str(EXAMPLE_DIR), "--output", str(output)]) == 0
    doc = Document(str(output))
    content = "\n".join(p.text for p in doc.paragraphs)

    assert "These exclusions cannot be established from PBIP source alone." in content
    assert "No budget/forecast comparisons" not in content
    assert "No real-time or streaming refresh" not in content

    from docx.oxml.ns import qn

    linked = {
        anchor
        for node in doc.element.body.xpath(".//w:hyperlink")
        if (anchor := node.get(qn("w:anchor"))) and anchor.startswith("toc_")
    }
    targets = {node.get(qn("w:name")) for node in doc.element.body.xpath(".//w:bookmarkStart")}
    required = {
        "toc_control", "toc_scope", "toc_operations", "toc_technical", "toc_support", "toc_revision"
    }
    assert required <= targets
    if linked:
        assert required <= linked


def test_a_render_crash_is_reported_not_traced(tmp_path: Path, capsys: typing.Any,
                                               monkeypatch: typing.Any) -> None:
    """The double-clicked build prints one coded line; a traceback would look like a broken tool."""
    from pbip_documenter import cli

    def explode(*args: object, **kwargs: object) -> object:
        raise RuntimeError("render failed")

    monkeypatch.setattr(cli, "build_doc", explode)
    code = cli.main([str(EXAMPLE_DIR), "--output", str(tmp_path / "doc.docx")])
    out = capsys.readouterr()
    assert code == 5
    assert "ERROR [GENERATION_FAILED]" in out.out + out.err
    assert "Traceback" not in out.out + out.err
    assert not list(tmp_path.glob("*.docx"))


def test_legacy_cli_refuses_previous_in_batch_and_duplicate_nested_names(
    tmp_path: Path, capsys: typing.Any, monkeypatch: typing.Any
) -> None:
    from pbip_documenter import cli
    from pbip_documenter.tests.helpers import mini_project

    monkeypatch.chdir(tmp_path)
    batch = tmp_path / "batch"
    mini_project(batch, "Alpha")
    mini_project(batch, "Beta")
    prev = tmp_path / "prev.docx"
    prev.write_bytes(b"placeholder")
    code = cli.main([str(batch), "--previous", str(prev)])
    assert code == 2
    assert "MULTIPLE_PROJECTS" in capsys.readouterr().out

    dup = tmp_path / "dup"
    mini_project(dup / "2025", "Sales")
    mini_project(dup / "2026", "Sales")
    code = cli.main([str(dup)])
    assert code == 2
    assert "DUPLICATE_OUTPUT" in capsys.readouterr().out


def test_without_a_path_the_reports_folder_of_the_working_directory_is_used(
    tmp_path: Path, monkeypatch: typing.Any
) -> None:
    """An installed package looked beside itself, in site-packages, whatever the documentation said."""
    from pbip_documenter import bootstrap
    from pbip_documenter.tests.helpers import mini_project

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("PBIP_REPORTS", raising=False)
    mini_project(tmp_path / "Reports", "Alpha")
    assert bootstrap.main([]) == 0
    assert len(list((tmp_path / "Exported Documents" / "Alpha").glob("*.docx"))) == 1


@pytest.mark.parametrize("step", ["build_project_summary", "source_fingerprint", "build_doc"])
def test_one_project_that_fails_does_not_stop_the_others(
    tmp_path: Path, capsys: typing.Any, monkeypatch: typing.Any, step: str
) -> None:
    from pbip_documenter import cli
    from pbip_documenter.tests.helpers import mini_project

    monkeypatch.chdir(tmp_path)
    for name in ("Alpha", "Beta", "Gamma"):
        mini_project(tmp_path / "Reports", name)
    real = getattr(cli, step)

    def explode_for_beta(subject: typing.Any, *args: typing.Any, **kwargs: typing.Any) -> typing.Any:
        if (subject["project_name"] if isinstance(subject, dict) else subject.name) == "Beta":
            raise RuntimeError("it failed")
        return real(subject, *args, **kwargs)

    monkeypatch.setattr(cli, step, explode_for_beta)
    assert cli.main([]) == 5
    out = capsys.readouterr().out
    assert "ERROR [GENERATION_FAILED]" in out and "1 project not documented: Beta" in out and "Next:" in out
    assert sorted(p.parent.name for p in (tmp_path / "Exported Documents").rglob("*.docx")) == ["Alpha", "Gamma"]


def test_the_historical_command_refuses_an_output_that_is_not_docx(tmp_path: Path, capsys: typing.Any) -> None:
    assert main([str(EXAMPLE_DIR), "--output", str(tmp_path / "spec.pdf")]) == 2
    assert "OUTPUT_INVALID" in capsys.readouterr().out and not list(tmp_path.iterdir())


def test_only_a_window_opened_for_the_run_waits_for_a_key(tmp_path: Path, monkeypatch: typing.Any) -> None:
    from pbip_documenter import bootstrap

    waited: list[bool] = []
    monkeypatch.chdir(tmp_path)  # no Reports folder: the error is what the owner has to be able to read
    monkeypatch.delenv("PBIP_REPORTS", raising=False)
    monkeypatch.setattr(bootstrap, "_wait_for_key", lambda: waited.append(True))
    assert bootstrap.main(["--version"]) == 0 and not waited
    monkeypatch.setattr(bootstrap, "_owns_console", lambda: True)
    monkeypatch.setattr("copiloter.SCRIPT_DIR", tmp_path)
    assert bootstrap.main([]) == 2 and waited == [True]
