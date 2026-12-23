"""Shared helpers for tests that need generated-style (managed) Word documents."""

from __future__ import annotations

import random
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


SIZES = {"small": 6, "medium": 14, "large": 48, "very-large": 160}


def model_of_size(count: int, seed: int = 73) -> dict[str, Any]:
    """The summary of an invented model with ``count`` tables: one busy fact, more facts, shared dimensions."""
    rng = random.Random(seed + count)
    facts = [f"Fact {i + 1:02d}" for i in range(max(1, (count + 6) // 9))]
    dims = [f"Dim {i + 1:03d}" for i in range(count - len(facts))]
    pairs = {(facts[0] if count < 15 or rng.random() < 0.6 else rng.choice(facts), dim) for dim in dims}
    for fact in facts[1:]:
        pairs |= {(fact, dim) for dim in rng.sample(dims, max(2, round(0.12 * len(dims))))}
    pairs |= {(dims[i], dims[i + 3]) for i in range(min(10, len(dims) // 7))}  # a few snowflaked dimensions

    def load(name: str) -> str:
        if name in facts:
            return f'#"stg {name}"'
        return 'Sql.Database("warehouse", "sales")' if int(name[-3:]) % 3 else 'Excel.Workbook("masterdata.xlsx")'

    return {
        "project_name": f"Model {count}",
        "semantic_model": {
            "tables": [{"name": n, "columns": [{"name": "Key"}, {"name": "Amount"}],
                        "measures": [{"name": f"{n} total {j}", "expression": "1"} for j in range(5)]
                        if n in facts else [],
                        "partitions": [{"m_expression": f"let Source = {load(n)} in Source"}]} for n in facts + dims],
            "expressions": [{"name": f"stg {n}", "result_type": "Table",
                             "expression": 'let Source = Sql.Database("warehouse", "sales") in Source'} for n in facts],
            "relationships": [{"from_table": a, "from_field": f"{b} Key", "to_table": b, "to_field": f"{b} Key",
                               "is_active": i % 9 != 4, "cross_filtering": "single"}
                              for i, (a, b) in enumerate(sorted(pairs))],
        },
        "report": {"pages": []},
    }
