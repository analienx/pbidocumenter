"""Shared helpers for tests that need generated-style (managed) Word documents."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from docx import Document

from pbip_documenter.continuity import package


def managed_docx(path: Path, *, identity: str = "name:unrelated", version: str = "1.0", **extra: Any) -> Path:
    """Write a minimal unedited generated document, as the CLI would have left it."""
    doc = Document()
    doc.add_paragraph("previous generated document")
    doc.save(str(path))
    meta = {
        "schema": package.SCHEMA, "identity": identity, "document_version": version, "lineage_id": "lineage",
        "generation_id": "generation", "source_sha256": "0" * 64, "config_sha256": "1" * 64,
        "fields": {}, "groups": {}, "sections": {}, **extra,
    }
    assert package.stamp(path, meta)
    return path


def mini_project(root: Path, name: str) -> Path:
    tables = root / name / f"{name}.SemanticModel" / "definition" / "tables"
    tables.mkdir(parents=True)
    (tables / "Fact.tmdl").write_text("table Fact\n\tcolumn ID\n\t\tdataType: int64\n", encoding="utf-8")
    return root / name


def add_table(project: Path, name: str) -> None:
    folder = next(project.rglob("tables"))
    (folder / f"{name}.tmdl").write_text(f"table {name}\n\tcolumn ID\n\t\tdataType: int64\n", encoding="utf-8")
