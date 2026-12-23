"""Which folders the CLIs treat as projects, from layouts people actually have."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from copiloter import PbipProject
from pbip_documenter import bootstrap
from pbip_documenter.cli_validation import source_fingerprint, validate_project
from pbip_documenter.discovery import find_projects
from pbip_documenter.tests.helpers import mini_project


def standalone_report(folder: Path, name: str = "Stray") -> Path:
    """A `.Report` folder with no `.pbip` wrapper, the layout that used to swallow a whole batch."""
    report = folder / f"{name}.Report"
    page = report / "definition" / "pages" / "P1"
    page.mkdir(parents=True)
    (report / ".platform").write_text(json.dumps({"metadata": {"displayName": name}}), encoding="utf-8")
    (report / "definition.pbir").write_text(json.dumps({"datasetReference": {}}), encoding="utf-8")
    (page / "page.json").write_text(json.dumps({"name": "P1", "displayName": "Page 1"}), encoding="utf-8")
    return report


def test_a_folder_of_projects_is_a_batch(tmp_path: Path) -> None:
    for name in ("Alpha", "Beta", "Gamma"):
        mini_project(tmp_path, name)
    projects, skipped = find_projects(tmp_path)
    assert [p.name for p in projects] == ["Alpha", "Beta", "Gamma"] and skipped == []


def test_a_stray_report_folder_does_not_swallow_the_projects_beside_it(tmp_path: Path) -> None:
    """A loose `.Report` made the parent look like one project, so the ten inside it were never documented."""
    for name in ("Alpha", "Beta"):
        mini_project(tmp_path, name)
    standalone_report(tmp_path)
    projects, _ = find_projects(tmp_path)
    assert [p.name for p in projects] == ["Alpha", "Beta", "Stray.Report"]


def test_a_project_folder_is_itself_one_project(tmp_path: Path) -> None:
    project = mini_project(tmp_path, "Alpha")
    (project / "Alpha.pbip").write_text(json.dumps({"version": "1.0"}), encoding="utf-8")
    (project / "Alpha.Report").mkdir()
    projects, _ = find_projects(project)
    assert [p.name for p in projects] == ["Alpha"]


def test_a_standalone_report_folder_is_itself_one_project(tmp_path: Path) -> None:
    report = standalone_report(tmp_path, "Sales")
    projects, _ = find_projects(report)
    assert [p.name for p in projects] == ["Sales.Report"]


def test_projects_nested_under_a_grouping_folder_are_found(tmp_path: Path) -> None:
    (tmp_path / "2026").mkdir()
    mini_project(tmp_path / "2026", "Alpha")
    mini_project(tmp_path / "2026", "Beta")
    projects, _ = find_projects(tmp_path)
    assert [p.name for p in projects] == ["Alpha", "Beta"]


def test_folders_that_are_not_projects_are_reported_not_documented(tmp_path: Path) -> None:
    mini_project(tmp_path, "Alpha")
    (tmp_path / "Notes").mkdir()
    (tmp_path / "Notes" / "readme.txt").write_text("not a project", encoding="utf-8")
    projects, skipped = find_projects(tmp_path)
    assert [p.name for p in projects] == ["Alpha"] and skipped == ["Notes"]


def test_a_folder_with_nothing_in_it_is_no_project(tmp_path: Path) -> None:
    assert find_projects(tmp_path) == ([], [])


def test_the_cli_documents_every_project_in_the_folder(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    reports = tmp_path / "Reports"
    reports.mkdir()
    for name in ("Alpha", "Beta"):
        mini_project(reports, name)
    standalone_report(reports)
    code = bootstrap.main(["generate", str(reports), "--output-dir", str(tmp_path / "out"), "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert code == 0
    assert [p["project"] for p in payload["projects"]] == ["Alpha", "Beta", "Stray.Report"]
    assert len(payload["outputs"]) == 3


def test_mixed_depth_layout_finds_direct_and_grouped_projects(tmp_path: Path) -> None:
    """A direct project beside a grouping folder must not hide the projects inside the grouping folder."""
    mini_project(tmp_path, "Alpha")
    (tmp_path / "Finance").mkdir()
    mini_project(tmp_path / "Finance", "Quarterly")
    (tmp_path / "Notes").mkdir()
    (tmp_path / "Notes" / "readme.txt").write_text("not a project", encoding="utf-8")
    projects, skipped = find_projects(tmp_path)
    assert [p.name for p in projects] == ["Alpha", "Quarterly"]
    assert skipped == ["Notes"]


def model(folder: Path, name: str) -> Path:
    tables = folder / f"{name}.SemanticModel" / "definition" / "tables"
    tables.mkdir(parents=True)
    (tables / "Fact.tmdl").write_text(f"table {name}Fact\n\tcolumn ID\n\t\tdataType: int64\n", encoding="utf-8")
    return folder / f"{name}.SemanticModel"


def link(report: Path, path: str) -> None:
    reference = {"datasetReference": {"byPath": {"path": path}}}
    (report / "definition.pbir").write_text(json.dumps(reference), encoding="utf-8")


def test_a_fabric_git_folder_documents_every_report_with_its_own_model(tmp_path: Path) -> None:
    """No `.pbip` anywhere: the models used to be left out of the documents without a word."""
    for name in ("Alpha", "Beta"):
        model(tmp_path, name)
        link(standalone_report(tmp_path, name), f"../{name}.SemanticModel")
    projects, skipped = find_projects(tmp_path)
    assert [p.name for p in projects] == ["Alpha.Report", "Beta.Report"] and skipped == []
    assert [p.semantic_model_dir.name for p in projects if p.semantic_model_dir] == ["Alpha.SemanticModel", "Beta.SemanticModel"]

    alpha, beta = projects
    result, summary = validate_project(alpha)
    assert result["valid"] and [t["name"] for t in summary["semantic_model"]["tables"]] == ["AlphaFact"]
    before = source_fingerprint(alpha), source_fingerprint(beta)
    table = tmp_path / "Alpha.SemanticModel" / "definition" / "tables" / "Fact.tmdl"
    table.write_text(table.read_text(encoding="utf-8") + "\tcolumn Amount\n", encoding="utf-8")
    assert source_fingerprint(alpha) != before[0], "a model change must count as a source change"
    assert source_fingerprint(beta) == before[1]


def test_a_fabric_git_folder_inside_reports_is_not_reduced_to_its_first_report(tmp_path: Path) -> None:
    workspace = tmp_path / "Workspace"
    workspace.mkdir()
    for name in ("Alpha", "Beta"):
        standalone_report(workspace, name)
    projects, _ = find_projects(tmp_path)
    assert [p.name for p in projects] == ["Alpha.Report", "Beta.Report"]


@pytest.mark.parametrize("linked", [False, True])
def test_one_report_with_its_model_is_one_project_wherever_the_search_starts(tmp_path: Path, linked: bool) -> None:
    """The name decides the output folder, and with it which previous document is continued."""
    folder = tmp_path / "Sales"
    folder.mkdir()
    model(folder, "Sales")
    report = standalone_report(folder, "Sales")
    if linked:
        link(report, "../Sales.SemanticModel")
    for start in (folder, tmp_path):
        projects, _ = find_projects(start)
        assert [p.name for p in projects] == ["Sales"]
        assert projects[0].report_dir and projects[0].semantic_model_dir


@pytest.mark.parametrize("path", ["../../Elsewhere.SemanticModel", "../Missing.SemanticModel", "../Notes", "\0"])
def test_a_model_reference_cannot_leave_the_folder_and_a_missing_one_is_reported(tmp_path: Path, path: str) -> None:
    model(tmp_path, "Elsewhere")
    inner = tmp_path / "inner"
    (inner / "Notes").mkdir(parents=True)
    report = standalone_report(inner, "Sales")
    link(report, path)
    project = PbipProject(report)
    assert project.semantic_model_dir is None
    if path != "\0":
        assert any("semantic model was not found" in warning for warning in project.warnings)


def test_a_folder_with_two_reports_documents_the_one_its_pbip_names_and_says_so(tmp_path: Path) -> None:
    for name in ("Alpha", "Beta"):
        model(tmp_path, name)
        link(standalone_report(tmp_path, name), f"../{name}.SemanticModel")
    pbip = {"version": "1.0", "artifacts": [{"report": {"path": "Beta.Report"}}]}
    (tmp_path / "Beta.pbip").write_text(json.dumps(pbip), encoding="utf-8")
    [project], _ = find_projects(tmp_path)
    assert project.report_dir and project.report_dir.name == "Beta.Report"
    assert project.semantic_model_dir and project.semantic_model_dir.name == "Beta.SemanticModel"
    assert any("Alpha.Report" in warning for warning in project.warnings)


def test_a_pbip_that_is_not_an_object_is_a_finding_not_a_crash(tmp_path: Path) -> None:
    project = mini_project(tmp_path, "Alpha")
    (project / "Alpha.pbip").write_text("[1]", encoding="utf-8")
    result, _ = validate_project(PbipProject(project))
    assert "PBIP_INVALID" in [d["code"] for d in result["diagnostics"]]


def test_skipped_folders_are_named_in_the_json_result(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    mini_project(tmp_path, "Alpha")
    (tmp_path / "Notes").mkdir()
    assert bootstrap.main(["validate", str(tmp_path), "--json"]) == 0
    [found] = json.loads(capsys.readouterr().out)["diagnostics"]
    assert (found["code"], found["severity"]) == ("FOLDER_SKIPPED", "info") and "Notes" in found["message"]
