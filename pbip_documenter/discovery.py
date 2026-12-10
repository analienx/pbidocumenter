"""Where PBIP projects are found. Both CLIs use this, so they always agree."""

from __future__ import annotations

from pathlib import Path

from copiloter import PbipProject

MAX_DEPTH = 3  # Reports/<group>/<project>/<project>.pbip is still found


def _is_component(root: Path, candidate: Path) -> bool:
    """A `X.Report` or `X.SemanticModel` folder belonging to the `X.pbip` beside it."""
    for extension in (".Report", ".SemanticModel"):
        if candidate.name.endswith(extension):
            return (root / f"{candidate.name[: -len(extension)]}.pbip").exists()
    return False


def _is_self_contained(project: PbipProject) -> bool:
    """Strong evidence that this folder IS a project rather than a folder of projects.

    A stray `.Report` or `.SemanticModel` folder is not enough: a Reports folder that holds
    one of those next to ten project folders must still document the ten.
    """
    return bool(project.pbip_file) or project.report_dir == project.project_dir


def _scan(root: Path, depth: int) -> tuple[list[PbipProject], list[str]]:
    try:
        children = sorted(d for d in root.iterdir() if d.is_dir() and not d.name.startswith("."))
    except OSError:
        return [], []
    children = [d for d in children if not _is_component(root, d)]
    valid: list[PbipProject] = []
    skipped: list[str] = []
    for child in children:
        project = PbipProject(child)
        if project.is_valid:
            valid.append(project)
            continue
        if depth > 1:
            nested, nested_skipped = _scan(child, depth - 1)
            if nested:
                valid.extend(nested)
                skipped.extend(nested_skipped)
                continue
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
    if projects:
        return projects, skipped
    return ([project], []) if project.is_valid else ([], skipped)
