"""Where PBIP projects are found. Both CLIs use this, so they always agree."""

from __future__ import annotations

import sys
from pathlib import Path

from copiloter import PbipProject

MAX_DEPTH = 3  # Reports/<group>/<project>/<project>.pbip is still found


def _is_self_contained(project: PbipProject) -> bool:
    """Strong evidence that this folder IS a project rather than a folder of projects.

    A stray `.Report` or `.SemanticModel` folder is not enough: a Reports folder that holds
    one of those next to ten project folders must still document the ten.
    """
    return bool(project.pbip_file) or project.report_dir == project.project_dir


def _holds_several_reports(project: PbipProject) -> bool:
    """A Fabric Git folder: many `.Report` folders and no `.pbip` that says which one is the project."""
    if _is_self_contained(project):
        return False
    return sum(d.is_dir() and d.name.endswith(".Report") for d in project.project_dir.iterdir()) > 1


def _scan(root: Path, depth: int) -> tuple[list[PbipProject], list[str]]:
    try:
        children = sorted(d for d in root.iterdir() if d.is_dir() and not d.name.startswith("."))
    except OSError:
        return [], []
    valid: list[PbipProject] = []
    skipped: list[str] = []
    for child in children:
        try:
            project = PbipProject(child)
            single = project.is_valid and not _holds_several_reports(project)
        except OSError:  # one folder that cannot be opened must not hide the readable ones
            skipped.append(child.name)
            continue
        if single:
            valid.append(project)
            continue
        if depth > 1:
            nested, nested_skipped = _scan(child, depth - 1)
            if nested:
                valid.extend(nested)
                skipped.extend(nested_skipped)
                continue
        if project.is_valid:
            valid.append(project)
        else:
            skipped.append(child.name)
    return valid, skipped


def find_projects(root: Path) -> tuple[list[PbipProject], list[str]]:
    """The projects under `root`, and the folders that were looked at but are not projects.

    A folder that carries its own `.pbip` (or is itself a `.Report`) is the project. Otherwise the
    folders inside it are searched up to `MAX_DEPTH` levels deep; valid projects are not descended into.
    """
    project = PbipProject(root)
    if _is_self_contained(project):
        return [project], []
    projects, skipped = _scan(root, MAX_DEPTH)
    if project.is_valid and not projects:
        return [project], []
    if [p.project_dir for p in projects] == [project.report_dir] and not projects[0].semantic_model_dir and (
        project.semantic_model_dir
    ):
        return [project], []  # one report and one model that nothing links: together they are the project
    used = {p.semantic_model_dir.name for p in projects if p.semantic_model_dir}
    return projects, [name for name in skipped if name not in used]


def same_output_folder(projects: list[PbipProject]) -> str | None:
    """The clash, when two projects have one name and would therefore share an output folder."""
    seen: dict[str, PbipProject] = {}
    for project in projects:
        key = project.name.casefold() if sys.platform in ("win32", "darwin") else project.name
        if key in seen:
            return (f"Two projects are named {project.name} and would share one output folder: "
                    f"{seen[key].project_dir} and {project.project_dir}")
        seen[key] = project
    return None
