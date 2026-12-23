"""Relationship and lineage figures: every relationship once, nothing overlapping, the same result for the same model."""

from __future__ import annotations

import random
import re
from pathlib import Path
from typing import Any

import pytest
from docx import Document
from docx.oxml.ns import qn

from copiloter import PbipProject, build_project_summary
from pbip_documenter.analysis import lineage, schema
from pbip_documenter.docx_render.diagrams import TINT, reset_diagram_state
from pbip_documenter.services.document_service import build_doc
from pbip_documenter.tests.helpers import SIZES, model_of_size

CONTOSO = Path(__file__).resolve().parents[2] / "examples" / "contoso-retail"


def _summary(case: str) -> dict[str, Any]:
    return dict(build_project_summary(PbipProject(CONTOSO))) if case == "contoso" else model_of_size(SIZES[case])


def _model(*rels: tuple[str, str], **extra: Any) -> dict[str, Any]:
    names = sorted({n for pair in rels for n in pair})
    return {"semantic_model": {
        "tables": [{"name": n, "columns": [], "measures": []} for n in names],
        "relationships": [{"from_table": a, "from_field": "Key", "to_table": b, "to_field": "Key", **extra}
                          for a, b in rels],
    }}


@pytest.mark.parametrize("case", [*SIZES, "contoso"])
def test_every_relationship_is_drawn_once_or_counted(case: str) -> None:
    summary = _summary(case)
    plan = schema.plan_schema_views(summary)
    pairs = [(s["anchor"], line["table"]) for s in plan["stars"] for line in s["lines"]]
    assert len(pairs) == len(set(pairs))
    drawn = sum(line["count"] for s in plan["stars"] for line in s["lines"])
    assert drawn + plan["left_out"] == len(summary["semantic_model"]["relationships"])
    if case in ("small", "medium", "contoso"):
        assert plan["left_out"] == 0


@pytest.mark.parametrize("case", [*SIZES, "contoso"])
def test_boxes_stay_apart_and_inside_the_canvas(case: str) -> None:
    for star in schema.plan_schema_views(_summary(case))["stars"]:
        geometry = schema.star_geometry(star)
        boxes = [box[:4] for box in geometry["boxes"].values()] + [geometry["anchor"]]
        assert len(boxes) == len(star["lines"]) + 1
        for i, (x, y, w, h) in enumerate(boxes):
            assert x >= -1e-6 and y >= -1e-6 and x + w <= geometry["width"] + 1e-6
            assert y + h <= geometry["height"] + 1e-6 and geometry["height"] < 7.5  # with its caption on one page
            for x2, y2, w2, h2 in boxes[i + 1 :]:
                assert x + w < x2 or x2 + w2 < x or y + h < y2 or y2 + h2 < y


def test_the_order_of_the_source_does_not_change_the_figures() -> None:
    summary = model_of_size(48)
    expected = schema.plan_schema_views(summary)
    for seed in range(3):
        for part in ("tables", "relationships"):
            random.Random(seed).shuffle(summary["semantic_model"][part])
        shuffled = schema.plan_schema_views(summary)
        assert (shuffled["stars"], shuffled["matrix"]) == (expected["stars"], expected["matrix"])


def test_tables_with_plain_names_get_their_kind_from_the_relationships() -> None:
    summary = _model(("Sales", "Customer"), ("Sales", "Date"), ("Customer", "Region"))
    summary["semantic_model"]["tables"].append({"name": "Notes"})
    assert schema.table_kinds(summary["semantic_model"]) == {
        "Sales": "fact", "Customer": "fact", "Date": "date", "Region": "dim", "Notes": "helper",
    }


def test_several_joins_between_two_tables_are_one_line_that_names_them() -> None:
    summary = _model(("Sales", "Date"))
    summary["semantic_model"]["relationships"] = [
        {"from_table": "Sales", "from_field": f, "to_table": "Date", "to_field": "Date", "is_active": active}
        for f, active in (("Ship Date", False), ("Order Date", True))
    ]
    [star] = schema.plan_schema_views(summary)["stars"]
    [line] = star["lines"]
    assert line["active"] and line["count"] == 2
    assert schema._detail(line) == "Order Date = Date, Ship Date = Date"  # the active join comes first


def test_long_names_fit_their_box() -> None:
    names = ("Fact_ExtremelyLongCustomerTransactionsWithoutAnyNaturalWordBreak", "\u8868" * 40, "X" * 1500)
    for name in names:
        lines = schema._wrap(name, 26)
        assert len(lines) == 2 and lines[1].endswith("...") or len(name) < 70
        assert all(len(line) <= (13 if "\u8868" in name else 26) for line in lines)


def test_lines_start_at_the_filtered_table_and_carry_its_arrow() -> None:
    reset_diagram_state()
    doc = Document()
    schema.insert_star_schema(doc, _model(("Sales", "Customer"), ("Sales", "Date"), ("Sales", "Store"),
                                          is_active=False, cross_filtering="bothDirections"))
    body = doc.element.body
    lines = [e for e in body.iter() if e.tag.endswith("}cNvCnPr")]
    assert len(lines) == 3
    ids = {e.get("name"): e.get("id") for e in body.iter() if e.tag.endswith("}cNvPr")}
    assert {line[0].get("id") for line in lines} == {ids["Sales"]}  # stCxn
    assert {line[1].get("id") for line in lines} == {ids["Customer"], ids["Date"], ids["Store"]}  # endCxn
    tags = [e.tag.rsplit("}", 1)[-1] for e in body.iter()]
    assert tags.count("headEnd") == tags.count("tailEnd") == tags.count("prstDash") == 3
    text = "\n".join(p.text for p in doc.paragraphs)
    assert "Figure 1 \u2014 Sales and the tables that filter it (3 relationships)" in text
    assert "Dashed lines are inactive" in text and "Planning" not in text  # the legend lists what is shown


def test_the_overview_marks_who_filters_whom() -> None:
    doc = Document()
    schema.insert_star_schema(doc, _model(("Sales", "Date"), ("Returns", "Date"), ("Returns", "Reason")))
    rows = [[cell.text for cell in row.cells] for row in doc.tables[0].rows]
    assert rows == [["Filters from", "Returns", "Sales"], ["Date", "\u25cf", "\u25cf"], ["Reason", "\u25cf", ""]]
    empty = Document()
    schema.insert_star_schema(empty, {})
    assert "cannot be generated" in empty.paragraphs[-1].text


def test_box_text_is_readable_on_its_fill() -> None:
    def light(hexa: str) -> float:
        parts = [int(hexa[i : i + 2], 16) / 255 for i in (0, 2, 4)]
        r, g, b = (p / 12.92 if p <= 0.03928 else ((p + 0.055) / 1.055) ** 2.4 for p in parts)
        return float(0.2126 * r + 0.7152 * g + 0.0722 * b)

    for fill, _ in TINT.values():
        assert (light(fill) + 0.05) / (light("4A4A4A") + 0.05) >= 4.5


def test_figures_are_numbered_in_one_series() -> None:
    doc = build_doc(_summary("contoso"))
    numbers = [int(m.group(1)) for p in doc.paragraphs if (m := re.match(r"Figure (\d+) ", p.text))]
    assert numbers == list(range(1, len(numbers) + 1)) and len(numbers) == 9  # 4 stars, 5 pages
    assert not any(s.get(qn("w:orient")) == "landscape" for s in doc.element.body.iter(qn("w:pgSz")))


def _many_tables(count: int) -> tuple[list[tuple[str, str]], list[str], list[str], list[str]]:
    sources, staging = ["SQL", "Files"], [f"stg{i}" for i in range(count // 3)]
    tables = [f"T{i:02d}" for i in range(count)]
    links = [(sources[i % 2], q) for i, q in enumerate(staging)]
    links += [(staging[i], t) if i < len(staging) else (sources[i % 2], t) for i, t in enumerate(tables[:-1])]
    return links, sources, staging, tables


@pytest.mark.parametrize("count", [3, 12, 40, 90])
def test_lineage_draws_every_link_and_keeps_boxes_apart(count: int) -> None:
    links, sources, staging, tables = _many_tables(count)
    plan = lineage.plan_lineage(links, sources, staging, tables)
    drawn = {link for figure in plan["figures"] for link in figure["links"]}
    assert bool(plan["lists"]) == (count == 90)  # 59 tables straight from two sources would take six figures
    listed = {(source, t) for part in plan["lists"] for source, _, loads in part["rows"] for t in loads}
    assert drawn | listed == set(links) and not drawn & listed
    assert plan["rest"] == [] and plan["unused"] == [] and plan["unfed"] == [tables[-1]]
    for figure in plan["figures"]:
        g = lineage.lineage_geometry(figure)
        assert g["width"] <= schema.CANVAS_W and g["height"] < 7.5 and all(g["elbow"])
        for col in g["boxes"]:
            tops = [(y, h) for _, y, _, h in col.values()]
            assert all(a + h < b for (a, h), (b, _) in zip(tops, tops[1:], strict=False))
            assert tops[0][0] >= lineage.HEADER_H and sum(tops[-1]) <= g["height"] + 1e-6


def test_lineage_uses_straight_lines_where_trunks_would_run_together() -> None:
    links = [("A", "X"), ("B", "X"), ("A", "Y"), ("B", "Y")]
    [figure] = lineage.plan_lineage(links, ["A", "B"], [], ["X", "Y"])["figures"]
    assert lineage.lineage_geometry(figure)["elbow"] == [False] and len(figure["links"]) == 4


def test_a_table_may_have_the_name_of_its_source() -> None:
    doc = Document()
    lineage.insert_lineage_diagram(doc, {"semantic_model": {"tables": [{
        "name": "SQL Server (erp)", "partitions": [{"m_expression": 'let Source = Sql.Database("erp", "db") in Source'}],
    }]}})
    assert "Figure" in "".join(p.text for p in doc.paragraphs)
    assert sum(e.tag.endswith("}cNvCnPr") for e in doc.element.body.iter()) == 1


def test_a_query_that_feeds_another_query_is_drawn_left_of_it() -> None:
    links = [("SQL", "raw"), ("raw", "clean"), ("clean", "Sales"), ("SQL", "Sales")]
    plan = lineage.plan_lineage(links, ["SQL"], ["raw", "clean"], ["Sales"])
    assert plan["figures"][0]["columns"] == [["raw"], ["clean"], ["Sales"]]
    assert plan["rest"] == [("SQL", "raw"), ("SQL", "Sales")]
