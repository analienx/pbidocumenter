"""The model and report readers on an invented project with one of everything (tests/data/everything).

That Microsoft's own reader and schemas accept the project, and see the same in it, is checked in
scripts/ci_public_projects.py.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from docx import Document
from docx.oxml.ns import qn

from copiloter import (
    PbipProject,
    ReportExtractor,
    SemanticModelExtractor,
    build_project_summary,
    generate_copilot_input_md,
    looks_like_personal_name,
)
from pbip_documenter import cli
from pbip_documenter.analysis import pbir, tmdl
from pbip_documenter.analysis.dax import dax_references, used_items
from pbip_documenter.analysis.schema import insert_hierarchies
from pbip_documenter.docx_render.tables import data_table

EVERYTHING = Path(__file__).parent / "data" / "everything"


@pytest.fixture(scope="module")
def summary() -> dict[str, Any]:
    result: dict[str, Any] = build_project_summary(PbipProject(EVERYTHING))
    return result


def named(items: list[dict[str, Any]], name: str) -> dict[str, Any]:
    return next(item for item in items if name in (item.get("name"), item.get("id")))


def test_nothing_in_the_project_is_unknown(summary: dict[str, Any]) -> None:
    for part in ("semantic_model", "report"):
        assert summary[part]["unknown_items"] == {}
        assert summary[part]["warnings"] == []


def test_a_measure_keeps_its_description_layout_and_extras(summary: dict[str, Any]) -> None:
    measures = named(summary["semantic_model"]["tables"], "Orders")["measures"]
    goal = named(measures, "Revenue vs. goal")
    assert goal["description"] == "Revenue against its goal.\nThe goal is ten percent more than last year."
    assert goal["expression"] == "VAR Goal = [Hidden goal]\n\nRETURN\n    DIVIDE ( [Revenue], Goal )"
    assert goal["format_expression"] == 'IF ( [Revenue] > 1, "0 %", "0.0 %" )'
    assert goal["kpi"] == {
        "target": "[Hidden goal]", "status": "IF ( [Revenue] > [Hidden goal], 1, -1 )", "trend": "1"}
    assert named(measures, "Hidden goal")["is_hidden"] is True
    assert named(measures, "Revenue")["detail_rows"].startswith("SELECTCOLUMNS")


def test_an_expression_written_by_hand_ends_where_the_properties_start() -> None:
    text = "table T\n\tmeasure M =\n\t\tVAR One = 1\n\t\tRETURN One\n\t\tformatString: 0\n\n\tmeasure N =\n\t\tisHidden\n"
    (table,) = tmdl.read_tmdl([("T.tmdl", text)])[0]["model"]["tables"]
    assert table["measures"] == [{"name": "M", "expression": "VAR One = 1\nRETURN One", "formatString": "0"},
                                 {"name": "N", "expression": "", "isHidden": True}]


def test_what_a_role_hides_and_how_tables_relate(summary: dict[str, Any]) -> None:
    model = summary["semantic_model"]
    assert named(model["roles"], "Auditor")["hidden_objects"] == [{"table": "Time view", "column": None}]
    assert named(model["roles"], "Seller")["hidden_objects"] == [{"table": "Customer's home", "column": "Street"}]
    assert [r["cardinality"] for r in model["relationships"]] == ["many-to-one", "many-to-many", "many-to-one"]
    time_view = named(model["tables"], "Time view")
    assert [i["name"] for i in time_view["calculation_items"]] == ["Now", "Last year"]
    assert named(model["tables"], "Show by")["is_field_parameter"] is True


def test_what_is_newer_than_the_reader_is_named_and_nothing_else_is_lost() -> None:
    text = "table T\n\tsparkle: yes\n\n\tcolumn C\n\t\tdataType: string\n\n\trocket R\n\t\tfuel: much\n"
    database, problems = tmdl.read_tmdl([("T.tmdl", text)])
    assert problems == []
    assert tmdl.unknown_names(database) == {"sparkle": 1, "rockets": 1}
    assert database["model"]["tables"][0]["columns"] == [{"name": "C", "dataType": "string"}]


def test_logins_and_members_stay_out_of_the_summary(tmp_path: Path) -> None:
    model = tmp_path / "Old.Dataset"
    model.mkdir()
    (model / "model.bim").write_text(json.dumps({"compatibilityLevel": 1500, "model": {
        "tables": [{"name": "T", "columns": [{"name": "C", "dataType": "string"}],
                    "measures": [{"name": "M", "expression": ["VAR a = 1", "RETURN", "    a"]}]}],
        "roles": [{"name": "R", "modelPermission": "read", "members": [{"memberName": "ann@example.invalid"}]}],
        "dataSources": [{"type": "structured", "name": "S", "credential": {"Username": "ann-login"},
                         "connectionDetails": {"address": {"server": "db.example.invalid", "database": "shop"}}},
                        {"name": "Old", "connectionString": "Password=hunter2", "account": "ann-login"}],
    }}), encoding="utf-8")
    result = SemanticModelExtractor(model).extract()
    assert result["tables"][0]["measures"][0]["expression"] == "VAR a = 1\nRETURN\n    a"
    assert result["roles"][0]["member_count"] == 1
    assert result["data_sources"] == ["Old", "db.example.invalid/shop"]
    text = json.dumps(result)
    assert not any(secret in text for secret in ("ann@", "ann-login", "hunter2"))


def test_filters_in_words(summary: dict[str, Any]) -> None:
    report = summary["report"]
    pages = report["pages"]
    assert [f["condition"] for f in report["report_filters"]] == ["is Home or Abroad"]
    assert [f.get("condition") for f in pages[0]["filters"]] == ["is in the last 3 months", None]
    visuals = pages[0]["visuals"]
    assert [f["condition"] for f in named(visuals, "chart")["filters"]] == [
        "is in the top 3 by Orders[Revenue]", "is more than 1000"]
    assert named(pages[1]["visuals"], "list")["filters"][0]["condition"] == "is not false or blank"


def test_visuals_in_groups_are_placed_and_hidden_like_their_group(summary: dict[str, Any]) -> None:
    overview, orders, hint = summary["report"]["pages"]
    button = named(overview["visuals"], "open")
    assert (button["position"]["x"], button["position"]["y"]) == (700, 165)
    assert button["is_hidden"] is True
    assert button["action"]["target_bookmark_id"] == "best"
    assert (orders["type"], hint["type"]) == ("Drillthrough", "Tooltip")
    assert orders["is_hidden"] is True
    assert orders["binding_fields"] == ["Region[Region]"]


def test_a_visual_in_words(summary: dict[str, Any]) -> None:
    chart = named(summary["report"]["pages"][0]["visuals"], "chart")
    assert chart["title"] == "Revenue in the 'best' regions"
    assert [f["label"] for f in chart["fields"]] == [
        "Region[Place] Region", "Orders[Revenue]", "Average of Orders[Amount]", "So far"]
    assert chart["calculations"] == [{"name": "So far", "expression": "RUNNINGSUM ( [Revenue] )"}]
    assert chart["sort"] == ["Orders[Revenue], descending"]
    assert chart["alt_text"] == "Columns with the revenue of each region"


def test_bookmarks_keep_their_order_and_group(summary: dict[str, Any]) -> None:
    bookmarks = summary["report"]["bookmarks"]
    assert [(b["display_name"], b.get("group")) for b in bookmarks] == [
        ("Best customers", "Customers"), ("Everybody", "Customers"), ("Orders only", None)]
    assert bookmarks[0]["triggered_by"][0]["button_text"] == "Best customers"


def literal(value: str) -> dict[str, Any]:
    return {"Literal": {"Value": value}}


COLUMN = {"Column": {"Expression": {"SourceRef": {"Source": "t"}}, "Property": "C"}}
FIELD = {"Column": {"Expression": {"SourceRef": {"Entity": "T"}}, "Property": "C"}}


def moment(*shifts: tuple[int, int], unit: int = 0) -> dict[str, Any]:
    node: dict[str, Any] = {"Now": {}}
    for amount, size in shifts:
        node = {"DateAdd": {"Expression": node, "Amount": amount, "TimeUnit": size}}
    return {"DateSpan": {"Expression": node, "TimeUnit": unit}}


@pytest.mark.parametrize(("where", "words"), [
    ({"In": {"Expressions": [COLUMN], "Values": [[literal("'it''s'")], [literal("null")], [literal("''")]]}},
     "is it's, blank or empty"),
    ({"Not": {"Expression": {"Comparison": {"ComparisonKind": 0, "Left": COLUMN, "Right": literal("null")}}}},
     "is not blank"),
    ({"Not": {"Expression": {"Comparison": {"ComparisonKind": 2, "Left": COLUMN, "Right": literal("5L")}}}},
     "is less than 5"),
    ({"And": {"Left": {"Comparison": {"ComparisonKind": 2, "Left": COLUMN, "Right": literal("1.5D")}},
              "Right": {"Not": {"Expression": {"Contains": {"Left": COLUMN, "Right": literal("'x'")}}}}}},
     "is at least 1.5 and does not contain x"),
    ({"Not": {"Expression": {"Or": {"Left": {"StartsWith": {"Left": COLUMN, "Right": literal("'a'")}},
                                    "Right": {"StartsWith": {"Left": COLUMN, "Right": literal("'b'")}}}}}},
     "does not start with a and does not start with b"),
    ({"Between": {"Expression": COLUMN, "LowerBound": literal("datetime'2024-01-01T00:00:00'"),
                  "UpperBound": literal("datetime'2024-12-31T00:00:00'")}}, "is from 2024-01-01 to 2024-12-31"),
    ({"Between": {"Expression": COLUMN, "LowerBound": moment(unit=3), "UpperBound": moment(unit=3)}},
     "is in this year"),
    ({"Between": {"Expression": COLUMN, "LowerBound": moment(), "UpperBound": moment((-1, 0), (7, 0))}},
     "is in the next 7 days"),
    ({"Comparison": {"ComparisonKind": 1, "Left": COLUMN, "Right": moment((-1, 0))["DateSpan"]["Expression"]}},
     "is more than yesterday"),
    ({"Comparison": {"ComparisonKind": 0, "Left": COLUMN, "Right": moment((-1, 2), unit=2)}},
     "is in the last 1 month, without this month"),
])
def test_a_condition_in_words(where: dict[str, Any], words: str) -> None:
    item = {"field": FIELD, "filter": {"From": [{"Name": "t", "Entity": "T"}], "Where": [{"Condition": where}]}}
    assert pbir.condition(item) == words


def test_a_condition_that_is_newer_than_the_reader_is_reported_and_not_guessed() -> None:
    reader = ReportExtractor(Path("."))
    (entry,) = reader._filters({"filterConfig": {"filters": [
        {"field": FIELD, "filter": {"From": [], "Where": [{"Condition": {"Sounds": {"Like": 1}}}]}}]}})
    assert entry["condition_unknown"] is True
    assert reader.unknown == {"filter Sounds": 1}


@pytest.mark.parametrize("node", [
    {"Comparison": {"ComparisonKind": 9, "Left": COLUMN, "Right": literal("1L")}},
    {"Not": {"Expression": {"Comparison": {"ComparisonKind": 9, "Left": COLUMN, "Right": literal("1L")}}}},
    {"Comparison": {"ComparisonKind": 1, "Left": COLUMN, "Right": moment((-2, 99))}},
    {"Comparison": {"ComparisonKind": 1, "Left": COLUMN, "Right": moment((-2, "soon"))}},  # type: ignore[arg-type]
    {"In": {"Expressions": [{"Arithmetic": {"Left": COLUMN, "Right": COLUMN, "Operator": 9}}], "Values": []}},
])
def test_a_number_outside_the_lists_never_stops_the_document(node: dict[str, Any]) -> None:
    with pytest.raises(pbir.NoWords):
        pbir.condition({"field": FIELD, "filter": {"From": [], "Where": [{"Condition": node}]}})


def test_a_hierarchy_is_found_behind_the_short_name_of_a_query() -> None:
    level = {"HierarchyLevel": {"Expression": {"Hierarchy": {
        "Expression": {"SourceRef": {"Source": "d"}}, "Hierarchy": "Calendar"}}, "Level": "Year"}}
    query = {"From": [{"Name": "d", "Entity": "Date"}], "Select": [level]}
    assert list(pbir.hierarchies([{"prototypeQuery": query}])) == [("Date", "Calendar")]


def test_a_role_that_hides_something_is_not_called_full_access(summary: dict[str, Any]) -> None:
    text = generate_copilot_input_md(summary)
    assert "**Hidden From This Role:**" in text and "home[Street]" in text


def test_the_older_report_format_gives_the_same_kind_of_result(tmp_path: Path) -> None:
    def text(value: Any) -> str:
        return json.dumps(value)

    query = {"From": [{"Name": "t", "Entity": "T"}], "OrderBy": [{"Direction": 2, "Expression": COLUMN}],
             "Select": [{"Aggregation": {"Expression": COLUMN, "Function": 0}, "Name": "Sum(T.C)"}]}
    single = {"visualType": "card", "projections": {"Values": [{"queryRef": "Sum(T.C)"}]}, "prototypeQuery": query,
              "vcObjects": {"title": [{"properties": {"text": {"expr": literal("'Total'")}}}]}}
    where = [{"Condition": {"In": {"Expressions": [COLUMN], "Values": [[literal("'a'")]]}}}]
    report = {
        "config": text({"version": "5.4", "bookmarks": [
            {"name": "g", "displayName": "Group", "children": [{"name": "b", "displayName": "Mark"}]}]}),
        "sections": [{
            "name": "s", "displayName": "Page", "width": 1280, "height": 720, "displayOption": 1, "ordinal": 0,
            "config": text({"visibility": 1}),
            "filters": text([{"expression": FIELD, "type": "Categorical", "howCreated": 1, "filter": {
                "From": [{"Name": "t", "Entity": "T"}], "Where": where}}]),
            "visualContainers": [
                {"x": 100, "y": 50, "width": 300, "height": 200, "filters": "[]", "config": text(
                    {"name": "g1", "singleVisualGroup": {"displayName": "Box", "isHidden": True}})},
                {"x": 10, "y": 5, "width": 50, "height": 40, "filters": "[]", "config": text(
                    {"name": "v1", "parentGroupName": "g1", "singleVisual": single})},
            ]}],
    }
    folder = tmp_path / "Old.Report"
    folder.mkdir()
    (folder / "report.json").write_text(text(report), encoding="utf-8")
    result = ReportExtractor(folder, "legacy").extract()
    (page,) = result["pages"]
    (visual,) = page["visuals"]
    assert (page["is_hidden"], page["display_option"]) == (True, "FitToPage")
    assert page["filters"][0]["condition"] == "is a"
    assert (visual["position"]["x"], visual["position"]["y"], visual["is_hidden"]) == (110, 55, True)
    assert (visual["title"], visual["fields"][0]["label"], visual["sort"]) == (
        "Total", "Sum of T[C]", ["T[C], descending"])
    assert (result["bookmarks"][0]["display_name"], result["bookmarks"][0]["group"]) == ("Mark", "Group")
    assert result["used_fields"] == [("T", "C")]


def test_the_references_in_dax() -> None:
    code = """SUMX ( 'It''s'[A ]] b], Sales[C] ) + [M] // [comment]
        & "[text]" /* 'T'[no] */ -- [no]"""
    assert dax_references(code) == {("It's", "A ] b"), ("Sales", "C"), (None, "M")}


def test_what_counts_as_used(summary: dict[str, Any]) -> None:
    """Through other measures, sorting, hierarchies, roles, field parameters and measures of the report."""
    used = used_items(summary["semantic_model"], summary["report"])
    assert {("orders", "hidden goal"), ("orders", "ordered on"), ("orders", "is large"), ("region", "region key"),
            ("orders", "amount"), ("orders", "region"), ("time view", "view")} - used == {("time view", "view")}
    assert ("customer's home", "street") not in used  # only a field parameter that no visual shows offers it
    parameter = {**summary["report"], "used_fields": [("Show by", "Show by")]}
    assert ("customer's home", "street") in used_items(summary["semantic_model"], parameter)


def test_hierarchies_are_drawn_when_their_levels_fit_across_the_page() -> None:
    def hierarchy(count: int) -> dict[str, Any]:
        return {"name": f"With {count}", "levels": [{"name": f"Level {i}", "column": "C"} for i in range(count)]}

    doc = Document()
    long = ("Region", hierarchy(6))
    wordy = ("Region", {"name": "Places", "levels": [{"name": "Every_region of the known world " * 2}]})
    pairs = [("Region", hierarchy(2)), long, wordy, *[("Date", hierarchy(5))] * 9]
    assert insert_hierarchies(doc, pairs) == [long, wordy]  # what is not shown in full is also listed in a table
    tags = [str(element.tag).rpartition("}")[2] for element in doc.element.iter()]
    text = "".join(element.text or "" for element in doc.element.iter())
    assert tags.count("wgp") == 2 and tags.count("stCxn") == tags.count("endCxn") == 2 + 1 + 9 * 5
    assert "With 2" in text and "With 6" not in text


@pytest.mark.parametrize(("name", "person"), [
    ("Emily Doe", True), ("J. Smith", True), ("Smith John", True), ("Doe, Emily", True), ("A Team", False),
    ("Regional Manager", False), ("Sales Team", False), ("ADMIN", False)])
def test_only_names_of_people_are_called_so(name: str, person: bool) -> None:
    assert bool(looks_like_personal_name(name)) is person


def test_only_a_row_that_fits_on_a_page_is_kept_together() -> None:
    table = data_table(Document(), ["Name", "Fields"], [["a", "short"], ["b", "Sales[Amount], " * 900]], [2000, 6000])
    kept = [row._tr.trPr is not None and row._tr.trPr.find(qn("w:cantSplit")) is not None for row in table.rows]
    assert kept == [False, True, False]


@pytest.mark.parametrize("mode", ["default", "full"])
def test_the_document_holds_what_was_read(tmp_path: Path, mode: str) -> None:
    output = tmp_path / "everything.docx"
    assert cli.main([str(EVERYTHING), "--mode", mode, "--fresh", "--output", str(output)]) == 0
    text = " ".join("".join(t.text or "" for t in p.iter() if t.tag.endswith(("}t", "}br")))
                    for p in Document(str(output)).element.body.iter() if p.tag.endswith("}p"))
    expected = [
        "Money that customers paid, without tax.", "Every order line,", "Lives in the report, not in the model.",
        "Average order", "So far", "Is large", "Last year", "many-to-many", "is in the last 3 months",
        "Region[Region]", "offered, nothing selected", "Hidden from readers", "Hides Customer's home[Street]",
        "Hides table Time view", "keeps 5 years, refreshes the last 10 days", "Largest orders", "Money.WithMargin",
        "Average of Orders[Amount]", "Revenue in the 'best' regions", "Opened by drillthrough on Region[Region]",
        "Field parameter", "Customers",
    ]
    if mode == "full":
        expected += [
            "What the customer paid.", "Dynamic format string", "KPI target", "RUNNINGSUM ( [Revenue] )",
            "Bestellungen", "What it shows", "is in the top 3 by Orders[Revenue]",
            "Sorted by Orders[Revenue], descending", "Alt text: Columns with the revenue of each region",
            "TOPN ( 10, Orders, Orders[Amount] )", "Query for one period", "Assumes that every value has a match",
            "AVERAGE ( Orders[Amount] )", "In the group Buttons",
        ]
    assert [phrase for phrase in expected if phrase not in text] == []
