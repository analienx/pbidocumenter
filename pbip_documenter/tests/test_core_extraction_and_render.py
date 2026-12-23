"""Regression tests for TMDL extraction, analysis observations, and Word DrawingML rendering."""

from __future__ import annotations

import io
from typing import Any

from docx import Document
from docx.oxml.ns import qn

from copiloter import TmdlParser, generate_copilot_input_md
from pbip_documenter.analysis.lineage import _lineage_links, _references, insert_lineage_diagram
from pbip_documenter.analysis.observations import generate_observations
from pbip_documenter.analysis.registries import storage_mode, table_role
from pbip_documenter.analysis.schema import insert_star_schema
from pbip_documenter.docx_render import diagrams
from pbip_documenter.docx_render.tables import _add_hyperlink
from pbip_documenter.docx_render.template import ASSETS, rebuild_contents
from pbip_documenter.docx_render.wireframe import insert_page_layout
from pbip_documenter.services.document_service import build_doc


def test_tmdl_parser_rls_expression_and_complexity() -> None:
    role_tmdl = (
        "role RegionManager\n"
        "\tmodelPermission: read\n"
        "\ttablePermission 'Dim Region' = [Email] = USERPRINCIPALNAME()\n"
        "\ttablePermission 'Fact Sales' =\n"
        "\t\tVAR CurrentUser = USERPRINCIPALNAME()\n"
        "\t\tRETURN [Owner] = CurrentUser && [Active] = TRUE()\n"
    )
    parsed = TmdlParser.parse_role(role_tmdl)
    assert parsed["name"] == "RegionManager"
    assert len(parsed["table_permissions"]) == 2
    assert parsed["table_permissions"][0]["expression"] == "[Email] = USERPRINCIPALNAME()"
    assert parsed["table_permissions"][0]["filter"] == "[Email] = USERPRINCIPALNAME()"
    assert parsed["role_filter_complexity"] == "high"

    # Observations must see dynamic RLS (USERPRINCIPALNAME) and NOT flag static explosion.
    roles = [{**parsed, "name": f"Role{i}"} for i in range(6)]
    obs = generate_observations({"tables": [], "relationships": [], "expressions": [], "roles": roles}, {"pages": []})
    titles = [title for title, *_ in obs]
    assert "Potential static RLS role explosion" not in titles


def test_tmdl_parser_calculated_columns_partitions_hidden_and_dotted_relationships() -> None:
    table_tmdl = (
        "table 'Sales.2026'\n"
        "\tlineageTag: 11111111-1111-1111-1111-111111111111\n"
        "\tcolumn OrderID\n"
        "\t\tdataType: int64\n"
        "\t\tchangedProperty = IsHidden\n"
        "\t\tdataCategory: PostalCode\n"
        "\tcolumn 'Full Name' = [First] & \" \" & [Last]\n"
        "\t\tdataType: string\n"
        "\tpartition 'Sales.2026' = calculated\n"
        "\t\tmode: import\n"
        "\t\tsource =\n"
        "\t\t\tSUMMARIZE(\n"
        "\n"
        "\t\t\t\t'Raw', 'Raw'[OrderID]\n"
        "\t\t\t)"
    )
    parsed = TmdlParser.parse_table(table_tmdl)
    assert parsed["name"] == "Sales.2026"
    # Column-level properties must not leak up to table level.
    assert not parsed.get("is_hidden")
    assert parsed["data_category"] is None
    assert [c["name"] for c in parsed["columns"]] == ["OrderID", "Full Name"]
    assert parsed["columns"][1]["data_type"] == "string"
    part = parsed["partitions"][0]
    assert part["type"] == "calculated"
    assert "SUMMARIZE(" in part["calculated_dax"]
    assert "m_expression" not in part

    rel_tmdl = (
        "relationship rel-1\n"
        "\tfromColumn: 'Sales.2026'.'Order.ID'\n"
        "\ttoColumn: 'Dim.Customer'.'Cust.ID'\n"
        "\tcrossFilteringBehavior: bothDirections\n"
        "\tsecurityFilteringBehavior: oneDirection"
    )
    rels = TmdlParser.parse_relationships(rel_tmdl)
    assert len(rels) == 1
    assert rels[0]["from_table"] == "Sales.2026"
    assert rels[0]["from_field"] == "Order.ID"
    assert rels[0]["to_table"] == "Dim.Customer"
    assert rels[0]["to_field"] == "Cust.ID"


def test_tmdl_parser_table_level_is_hidden_and_multiline_m_partition() -> None:
    table_tmdl = (
        "table _Measures\n"
        "\tisHidden\n"
        "\tpartition _Measures = m\n"
        "\t\tmode: directQuery\n"
        "\t\tsource =\n"
        "\t\t\tlet\n"
        "\n"
        "\t\t\t    Source = Sql.Database(\"srv\", \"db\")\n"
        "\t\t\tin\n"
        "\t\t\t    Source"
    )
    parsed = TmdlParser.parse_table(table_tmdl)
    assert parsed.get("is_hidden") is True
    assert parsed["partitions"][0]["mode"] == "directQuery"
    assert 'Sql.Database("srv", "db")' in parsed["partitions"][0]["m_expression"]
    assert "Source" in parsed["partitions"][0]["m_expression"].splitlines()[-1]


def test_copilot_markdown_handles_missing_table_name_and_partial_positions() -> None:
    summary: dict[str, Any] = {
        "project_name": "Edge",
        "_generated_at": "2026-01-01T00:00:00Z",
        "completeness": {"score": "1/1", "percent": 100},
        "semantic_model": {
            "tables": [{"name": None, "columns": [], "measures": [], "partitions": []}],
            "relationships": [],
            "expressions": [],
            "roles": [],
        },
        "report": {
            "pages": [
                {
                    "id": "p1",
                    "display_name": "P1",
                    "visuals": [{"id": "v1", "visual_type": "card", "position": {"x": 10, "y": None}}],
                }
            ]
        },
    }
    md = generate_copilot_input_md(summary)
    assert "# Edge" in md
    assert "**card** [v1]" in md


def test_registries_table_role_and_storage_mode() -> None:
    assert table_role("Fact Sales") == "Fact"
    assert table_role("FactSales") == "Fact"
    assert table_role("DimCustomer") == "Dimension"
    assert table_role("Dim_Date") == "Dimension"
    assert table_role("Sales") == "Other"
    assert storage_mode({"partitions": [{"type": "calculated", "mode": "import"}]}) == "Calculated"
    assert storage_mode({"partitions": [{"type": "m", "mode": "directQuery"}]}) == "DirectQuery"
    assert storage_mode({"partitions": [{"type": "entity", "mode": "directLake"}]}) == "DirectLake"
    assert storage_mode({"partitions": [{"type": "m", "mode": "import"}, {"type": "m", "mode": "dual"}]}) == "Mixed"


def test_observations_security_filtering_core_visuals_and_bookmark_groups() -> None:
    sm = {
        "tables": [],
        "relationships": [
            {
                "from_table": "Fact Sales",
                "to_table": "Dim Customer",
                "security_filtering": "oneDirection",
                "cross_filtering": "bothDirections",
            }
        ],
        "expressions": [],
        "roles": [],
    }
    rpt = {
        "pages": [
            {
                "display_name": "Overview",
                "visuals": [
                    {"visual_type": "cardVisual"},
                    {"visual_type": "listSlicer"},
                    {"visual_type": "funnelChart"},
                    {"visual_type": "group"},
                ],
            }
        ],
        "bookmarks": [
            {"id": "b1", "display_name": "View A", "parent_group_id": "grp1"},
            {"id": "b2", "display_name": "View B", "parent_group_id": "grp1"},
        ],
    }
    obs = generate_observations(sm, rpt)
    by_title = {title: detail for title, detail, *_ in obs}
    assert "Non-default relationship security filtering" not in by_title
    assert "Custom visual dependency" not in by_title
    assert "Pages dominated by custom visuals" not in by_title
    assert "1 group(s)" in by_title["Bookmark navigation configured"]


def test_schema_draws_bidirectional_arrow_for_tmdl_both_directions() -> None:
    doc = Document()
    summary = {
        "semantic_model": {
            "tables": [
                {"name": "Fact Sales", "columns": [{"name": "CustID"}], "measures": []},
                {"name": "Dim Customer", "columns": [{"name": "CustID"}], "measures": []},
            ],
            "relationships": [
                {
                    "from_table": "Fact Sales",
                    "from_field": "CustID",
                    "to_table": "Dim Customer",
                    "to_field": "CustID",
                    "cross_filtering": "bothDirections",
                    "is_active": True,
                }
            ],
        },
        "report": {"pages": []},
    }
    insert_star_schema(doc, summary)
    xml = doc.element.body.xml
    assert "tailEnd" in xml and "headEnd" in xml


def test_diagrams_valid_xml_space_no_double_escaping_and_dry_run_isolation() -> None:
    diagrams.reset_diagram_state()
    shape = diagrams._dml_shape(0, 0, 1000, 1000, "1B4298", [{"text": "R&D <1>"}])
    t = next(shape.iter(qn("w:t")))
    assert t.get("{http://www.w3.org/XML/1998/namespace}space") == "preserve"
    assert t.get(qn("w:space")) is None
    assert t.text == "R&D <1>"

    join_lbl = diagrams._dml_join_label(0, 0, 1000, 500, "R&D -> A<B")
    assert next(join_lbl.iter(qn("w:t"))).text == "R&D -> A<B"
    hdr_lbl = diagrams._dml_header_label(0, 0, 1000, 500, "P&L & Margin", "1B4298")
    assert next(hdr_lbl.iter(qn("w:t"))).text == "P&L & Margin"

    # Dry-run wireframe must not pollute global shape registry or advance shape IDs.
    diagrams.reset_diagram_state()
    id_before = diagrams._AUTO_SHAPE_ID
    page = {
        "display_name": "Sales",
        "width": 1280,
        "height": 720,
        "visuals": [
            {"visual_type": "barChart", "position": {"x": 10, "y": None, "width": 400, "height": 300}},
            {"visual_type": "listSlicer", "position": {"x": 420, "y": 10, "width": 200, "height": 80}},
        ],
    }
    height = insert_page_layout(Document(), page, 3, dry_run=True)
    assert height > 0
    assert diagrams._AUTO_SHAPE_REGISTRY == []
    assert id_before == diagrams._AUTO_SHAPE_ID


def test_hyperlink_rejects_unsafe_url_schemes() -> None:
    doc = Document()
    p = doc.add_paragraph()
    _add_hyperlink(p, "Safe", "https://example.test/doc")
    _add_hyperlink(p, "BadScript", "javascript:alert(1)")
    _add_hyperlink(p, "BadFile", "file:///C:/Windows/System32/cmd.exe")
    external_targets = [r.target_ref for r in doc.part.rels.values() if r.is_external]
    assert external_targets == ["https://example.test/doc"]
    assert "BadScript" in p.text and "BadFile" in p.text


def test_build_doc_deterministic_ids_nonnegative_decorative_and_rls_expressions() -> None:
    summary: dict[str, Any] = {
        "project_name": "SalesDemo",
        "semantic_model": {
            "display_name": "SalesDemo",
            "tables": [
                {
                    "name": "Fact Sales",
                    "columns": [{"name": "OrderID", "data_type": "int64"}],
                    "measures": [{"name": "Revenue", "expression": "SUM('Fact Sales'[OrderID])"}],
                    "partitions": [{"name": "p1", "type": "m", "mode": "directQuery", "m_expression": ""}],
                },
                {
                    "name": "Dim Region",
                    "columns": [{"name": "Region", "data_type": "string"}],
                    "measures": [],
                    "partitions": [{"name": "p2", "type": "calculated", "mode": "import", "calculated_dax": "ROW(\"Region\", \"EU\")"}],
                },
            ],
            "relationships": [
                {
                    "from_table": "Fact Sales",
                    "from_field": "OrderID",
                    "to_table": "Dim Region",
                    "to_field": "Region",
                    "cross_filtering": "bothDirections",
                    "is_active": True,
                }
            ],
            "expressions": [],
            "data_sources": [],
            "roles": [
                {
                    "name": "EUOnly",
                    "model_permission": "read",
                    "table_permissions": [{"table": "Dim Region", "expression": "[Region] = \"EU\"", "filter": "[Region] = \"EU\""}],
                    "tables": ["Dim Region"],
                    "filtered_table_count": 1,
                    "role_filter_complexity": "low",
                    "file": "EUOnly.tmdl",
                }
            ],
        },
        "report": {
            "display_name": "SalesDemo",
            "dataset_mode": "Import",
            "pages": [
                {
                    "id": "p1",
                    "display_name": "Overview",
                    "type": "Standard",
                    "width": 1280,
                    "height": 720,
                    "visual_count": 4,
                    "visual_type_summary": {"barChart": 2, "slicer": 1, "listSlicer": 1},
                    "visuals": [
                        {"id": "v1", "visual_type": "barChart", "position": {"x": 0, "y": 0, "width": 500, "height": 300}},
                        {"id": "v2", "visual_type": "barChart", "position": {"x": 520, "y": 0, "width": 500, "height": 300}},
                        {"id": "v3", "visual_type": "slicer", "position": {"x": 0, "y": 320, "width": 200, "height": 80}},
                        {"id": "v4", "visual_type": "listSlicer", "position": {"x": 220, "y": 320, "width": 200, "height": 80}},
                    ],
                }
            ],
            "bookmarks": [],
        },
    }

    doc1 = build_doc(summary, mode="full")
    doc2 = build_doc(summary, mode="full")
    buf1, buf2 = io.BytesIO(), io.BytesIO()
    doc1.save(buf1)
    doc2.save(buf2)
    # Deterministic shape/diagram IDs across consecutive in-process builds.
    assert doc1.element.body.xml == doc2.element.body.xml

    # Table inventory shows DirectQuery & Calculated (not hardcoded Import) and Fact/Dimension roles.
    inv_rows = [
        [c.text.strip() for c in r.cells]
        for t in doc1.tables
        if t.rows and [c.text.strip() for c in t.rows[0].cells[:3]] == ["Table", "Role", "Storage Mode"]
        for r in t.rows[1:]
    ]
    by_tbl = {r[0]: r for r in inv_rows}
    assert by_tbl["Fact Sales"][1:3] == ["Fact", "DirectQuery"]
    assert by_tbl["Dim Region"][1:3] == ["Dimension", "Calculated"]

    # Report structure table: 4 total = 2 data + 2 slicers + 0 decorative (never negative).
    pg_rows = [
        [c.text.strip() for c in r.cells]
        for t in doc1.tables
        if t.rows and [c.text.strip() for c in t.rows[0].cells[:3]] == ["Page", "Page Type", "Total Visuals"]
        for r in t.rows[1:]
    ]
    assert pg_rows == [["Overview", "Standard", "4", "2", "2", "0"]]

    # Full-mode RLS filter expression renders actual DAX, not "—".
    full_text = "\n".join(p.text for p in doc1.paragraphs)
    assert '[Region] = "EU"' in full_text


def test_query_references_ignore_text_comments_columns_and_local_steps() -> None:
    queries = {"stgSales", "Sales Plan", "Region", "Costs"}
    assert _references('let Source = Table.Combine({stgSales, #"Sales Plan"}) in Source', queries) == {
        "stgSales", "Sales Plan"}
    assert _references('// stgSales\n/* Costs */ "stgSales" & [Region] & stgSalesOld & Costs.Total', queries) == set()
    assert _references("let Region = stgSales, Out = Table.Distinct(Region) in Out", queries) == {"stgSales"}


def _query(name: str, code: str, kind: str = "Table") -> dict[str, Any]:
    return {"name": name, "result_type": kind, "expression": code}


def _loaded(name: str, code: str) -> dict[str, Any]:
    return {"name": name, "partitions": [{"m_expression": code}]}


LINEAGE_MODEL: dict[str, Any] = {
    "expressions": [
        _query("stgOrders", 'let Source = Sql.Database("erp", "db") in Source'),
        _query("stgUnused", "#table({}, {})"),
        _query("fnClean", "(t) => Table.Combine({t, stgOrders})", "Function"),
    ],
    "tables": [
        _loaded("Fact Alone", "#table({}, {})"),
        _loaded("Fact Sales", "let Source = fnClean(#table({}, {})) in Source"),
        _loaded("Dim Site", 'let Source = Sql.Database("erp", "db") in Source'),
    ],
}


def test_lineage_links_are_the_ones_the_power_query_code_states() -> None:
    links = _lineage_links(
        LINEAGE_MODEL["expressions"], LINEAGE_MODEL["tables"], ["stgOrders", "stgUnused"],
        {"SQL": {"stgOrders", "Dim Site"}})
    assert sorted(links) == [("SQL", "Dim Site"), ("SQL", "stgOrders"), ("stgOrders", "Fact Sales")]


def test_the_lineage_diagram_draws_no_invented_link_and_points_downstream() -> None:
    """Every query without a match used to get an arrow to whichever table happened to be beside it."""
    diagrams.reset_diagram_state()
    doc = Document()
    insert_lineage_diagram(doc, {"semantic_model": LINEAGE_MODEL, "report": {"pages": []}})
    lines = list(doc.element.body.iter("{http://schemas.openxmlformats.org/drawingml/2006/main}ln"))
    arrows = [end for line in lines for end in line if end.tag.endswith(("headEnd", "tailEnd"))]
    assert [end.tag.rsplit("}", 1)[1] for end in arrows] == ["tailEnd"] * 3  # source > staging > table, source > table
    text = [p.text for p in doc.paragraphs]
    assert [t for t in text if t.startswith("Figure")] == [
        "Figure 1 \u2014 Data lineage: tables loaded through staging queries",
        "Figure 2 \u2014 Data lineage: tables loaded straight from their source"]
    assert "No source or staging query was detected for: Fact Alone." in text
    assert "Staging queries that no table uses: stgUnused." in text
    assert not any(t.startswith("Further links") for t in text)


def test_previewers_that_size_columns_by_the_grid_see_the_intended_widths() -> None:
    doc = build_doc({"semantic_model": LINEAGE_MODEL, "report": {"pages": []}, "project_name": "Sales"}, "default")
    table = next(t for t in doc.tables if t.cell(0, 0).text == "Solution / Report Name")
    grid = [int(c.get(qn("w:w"))) for c in table._tbl.tblGrid.findall(qn("w:gridCol"))]
    assert grid == [3000, 7034]


def test_the_stored_contents_list_names_and_links_the_real_headings() -> None:
    """Only Word rebuilds the list; a PDF converter shows it as stored, once with the template's page numbers."""
    [template] = ASSETS.glob("*.docx")
    summary = {"semantic_model": LINEAGE_MODEL, "report": {"pages": []}, "project_name": "Sales"}
    doc = build_doc(summary, "full", template_path=str(template))
    entries = [p for p in doc.element.body.iter(qn("w:p")) if p.style in ("TOC1", "TOC2", "TOC3")]
    listed = ["".join(t.text for t in p.iter(qn("w:t"))) for p in entries]
    headings = [p for p in doc.paragraphs if p.style.name in ("Heading 1", "Heading 2")]
    assert listed == [" ".join(p.text.split()) for p in headings] and "3.5 Data security" in listed
    anchors = [link.get(qn("w:anchor")) for p in entries for link in p.iter(qn("w:hyperlink"))]
    for heading, anchor in zip(headings, anchors, strict=True):
        assert anchor in [m.get(qn("w:name")) for m in heading._p.iter(qn("w:bookmarkStart"))]
    kinds = [c.get(qn("w:fldCharType")) for c in doc.element.body.iter(qn("w:fldChar"))]
    assert kinds.count("begin") == kinds.count("end") == kinds.count("separate")
    para_ids = [v for e in doc.element.body.iter(qn("w:p")) for a, v in e.attrib.items() if a.endswith("}paraId")]
    assert len(para_ids) == len(set(para_ids))


def test_a_contents_field_that_ends_inside_an_entry_is_left_alone() -> None:
    [template] = ASSETS.glob("*.docx")
    doc = Document(str(template))
    entries = [p for p in doc.element.body.iter(qn("w:p")) if p.style in ("TOC1", "TOC2", "TOC3")]
    [end] = entries[-1].getnext().xpath("w:r[w:fldChar/@w:fldCharType='end']")
    entries[-1].append(end)
    before = doc.element.body.xml
    rebuild_contents(doc)
    assert doc.element.body.xml == before
