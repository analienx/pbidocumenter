"""Which folders the CLIs treat as projects, from layouts people actually have."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pbip_documenter import bootstrap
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
