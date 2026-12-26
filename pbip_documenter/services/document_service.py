"""Document builder — assembles the full specification document."""

import os
import re
import typing
from datetime import datetime

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Cm, Emu, Pt

from pbip_documenter.analysis.connectors import _detect_connectors, _scan_all_sources
from pbip_documenter.analysis.dax import _dax_pattern, _transforms
from pbip_documenter.analysis.lineage import insert_lineage_diagram, table_pages
from pbip_documenter.analysis.observations import generate_observations
from pbip_documenter.analysis.registries import (
    _DECO_VTS,
    _SLICER_VTS,
    _VD,
    automatic_date_table,
    storage_mode,
    table_role,
)
from pbip_documenter.analysis.schema import ROLE_LABEL, insert_hierarchies, insert_star_schema, table_kinds
from pbip_documenter.config import CW, C
from pbip_documenter.continuity.fields import SCOPE_DEFAULT, SUPPORT_CUSTOM_DEFAULT
from pbip_documenter.continuity.plan import Context
from pbip_documenter.docx_render.diagrams import next_figure, reset_diagram_state
from pbip_documenter.docx_render.navigation import add_navigation, bookmark_navigation_targets
from pbip_documenter.docx_render.pagination import (
    _BLOCK_BUFFER_IN,
    _BODY_IN,
    _H3_IN,
    _H4_IN,
    estimate_table_block_h,
    estimate_wireframe_block_h,
    should_page_break,
    usable_page_height_in,
)
from pbip_documenter.docx_render.styles import match_column_grid
from pbip_documenter.docx_render.tables import (
    _OBS_CARD_COUNTER,
    code_block,
    data_table,
    doc_control_table,
    kpi_strip,
    obs_card,
    prop_table,
)
from pbip_documenter.docx_render.template import (
    _clear_template_body,
    _set_header_ids,
    _update_template_header,
    mark_toc_dirty,
    rebuild_contents,
)
from pbip_documenter.docx_render.typography import (
    _remove_unnecessary_breaks,
    _run,
    body,
    bullet_item,
    callout,
    h1,
    h2,
    h3,
    h4,
    page_break,
    placeholder,
    suggested,
    suggested_bullet,
)
from pbip_documenter.docx_render.wireframe import insert_page_layout


def _schema_has_relationship_diagrams(summary: typing.Any) -> typing.Any:
    sm = summary.get("semantic_model") or {}
    tables = {t.get("name") for t in (sm.get("tables", []) or []) if t.get("name")}
    return any(
        r.get("from_table") in tables and r.get("to_table") in tables for r in (sm.get("relationships", []) or [])
    )


# TWEAK: naming convention observation rules
# Flags low-signal object names for the Technical observations section.
# Add or remove terms in `exact` if local naming standards differ.
def _is_generic_name(name: typing.Any, kind: typing.Any = "object") -> typing.Any:
    norm = " ".join(str(name or "").strip().lower().replace("_", " ").replace("-", " ").split())
    exact: set[typing.Any] = {
        "table",
        "table1",
        "table 1",
        "new table",
        "query",
        "query1",
        "sheet1",
        "sheet 1",
        "column",
        "column1",
        "column 1",
        "field",
        "field1",
        "value",
        "values",
        "data",
        "measure",
        "measure1",
        "new measure",
        "calculation",
        "calc",
        "name",
        "description",
    }
    if norm in exact:
        return True
    if kind == "table" and norm.startswith(("table ", "query ", "sheet ")):
        return True
    return bool(kind in ("column", "measure") and norm.startswith(("column ", "field ", "measure ")))


def _naming_convention_observations(sm: typing.Any) -> typing.Any:
    tables = sm.get("tables", []) or []
    observations: list[typing.Any] = []
    generic_tables = [t.get("name", "") for t in tables if _is_generic_name(t.get("name"), "table")]
    generic_columns: list[typing.Any] = []
    generic_measures: list[typing.Any] = []
    table_prefixes: dict[typing.Any, typing.Any] = {"fact": 0, "dim": 0, "other": 0}
    inconsistent_examples: list[typing.Any] = []
    for t in tables:
        tname = str(t.get("name", "") or "")
        low = tname.lower().strip()
        if low.startswith(("fact", "fct")):
            table_prefixes["fact"] += 1
        elif low.startswith(("dim", "dimension")):
            table_prefixes["dim"] += 1
        else:
            table_prefixes["other"] += 1
            if len(inconsistent_examples) < 5:
                inconsistent_examples.append(tname)
        for c in t.get("columns", []) or []:
            if _is_generic_name(c.get("name", ""), "column"):
                generic_columns.append(f"{tname}.{c.get('name', '')}")
        for m in t.get("measures", []) or []:
            if _is_generic_name(m.get("name", ""), "measure"):
                generic_measures.append(f"{tname}.{m.get('name', '')}")
    if generic_tables:
        sample = ", ".join(generic_tables[:8]) + ("..." if len(generic_tables) > 8 else "")
        observations.append(
            (
                "Generic table names detected",
                f"Some tables use low-signal names ({sample}). Prefer business/domain names such as DimCustomer, FactSales, or ForecastSnapshot so lineage and support handover are easier to interpret.",
                C.MARIGOLD,
                "Warnings",
            )
        )
    if generic_columns:
        sample = ", ".join(generic_columns[:8]) + ("..." if len(generic_columns) > 8 else "")
        observations.append(
            (
                "Generic column names detected",
                f"Some columns use generic names ({sample}). Prefer descriptive business terms and avoid names like Column, Field, Value or Data unless they are intentionally generic staging artifacts.",
                C.MARIGOLD,
                "Warnings",
            )
        )
    if generic_measures:
        sample = ", ".join(generic_measures[:8]) + ("..." if len(generic_measures) > 8 else "")
        observations.append(
            (
                "Generic measure names detected",
                f"Some measures use low-signal names ({sample}). Prefer action-oriented names such as Net Sales, Units Sold, Forecast Accuracy, or YoY Growth.",
                C.MARIGOLD,
                "Warnings",
            )
        )
    total = sum(table_prefixes.values())
    if (
        total >= 8
        and table_prefixes["other"] >= max(3, total // 3)
        and (table_prefixes["fact"] or table_prefixes["dim"])
    ):
        sample = ", ".join([x for x in inconsistent_examples if x][:5])
        observations.append(
            (
                "Mixed table naming convention",
                f"The model mixes prefixed tables (Fact/Dim) with unprefixed tables. Examples without convention: {sample or 'n/a'}. Consider a consistent naming scheme for facts, dimensions, helpers, and snapshots.",
                C.SKY,
                "Info",
            )
        )
    if not generic_tables and not generic_columns and not generic_measures:
        observations.append(
            (
                "Naming conventions look serviceable",
                "No obviously generic table, column, or measure names were detected by the metadata scan. Continue to validate business terminology with report owners.",
                C.EVERGREEN,
                "Good Practices",
            )
        )
    return observations


def _join_list(values: typing.Any, empty: typing.Any = "—") -> typing.Any:
    vals = [str(v) for v in (values or []) if v not in (None, "", "(not found)")]
    return ", ".join(vals) if vals else empty


def _render_semantic_model_notes(doc: typing.Any, sm: typing.Any) -> typing.Any:
    """Render concise semantic-model metadata for richer full-mode output."""
    parser_warnings = sm.get("parser_warnings") or sm.get("warnings") or []
    model = sm.get("model") or {}
    confidence = sm.get("parser_confidence", "unknown")
    rows = [
        ("Description", model.get("description")),
        ("Culture", model.get("culture")),
        ("Default data source version", model.get("data_source_version")),
        ("Default mode", model.get("default_mode")),
        ("Default data view", model.get("default_data_view")),
        ("Query groups", _join_list(model.get("query_groups", []), "")),
        ("Hierarchies", sm.get("hierarchy_count")),
        ("Calculation items", sm.get("calculation_item_count")),
        ("Partitions", sm.get("partition_count")),
        ("Parser confidence", confidence if confidence != "high" else ""),
    ]
    if known := [(name, str(value)) for name, value in rows if value and value != "(not found)"]:
        h3(doc, "Model properties")
        prop_table(doc, known)

    if sm.get("data_sources"):
        h3(doc, "Detected data source endpoints")
        for src in sm.get("data_sources", []):
            bullet_item(doc, src)

    if parser_warnings:
        callout(
            doc,
            "Parsing warnings: "
            + "; ".join(str(w) for w in parser_warnings[:8])
            + ("; ..." if len(parser_warnings) > 8 else ""),
            kind="warn",
        )


def _table_with_extras(
    doc: typing.Any, headers: list[str], widths: list[int], rows: list[list[typing.Any]], extras: dict[str, int],
) -> None:
    """A compact table. The last columns, named in ``extras`` with their share of the width, are left out when empty."""
    kept = list(range(len(headers)))
    for i, (name, width) in enumerate(extras.items(), start=len(headers)):
        if any(row[i] for row in rows):
            kept.append(i)
            headers, widths = [*headers, name], [*widths, width]
    scale = CW / sum(widths)
    data_table(doc, headers, [[row[i] for i in kept] for row in rows], [int(w * scale) for w in widths],
               compact=True, repeat_header=True)


def _code_part(doc: typing.Any, name: str, code: str | None) -> None:
    """A small line that says what the code below it is for."""
    if code:
        line = doc.add_paragraph()
        line.paragraph_format.space_before, line.paragraph_format.space_after = Pt(4), Pt(1)
        line.paragraph_format.keep_with_next = True
        _run(line, name, size=7.5, bold=True, color=C.MUTED)
        code_block(doc, code)


def _formula(
    doc: typing.Any, owner: str, item: dict[str, typing.Any], code: str | None, note: str = "", details: str = "",
) -> None:
    """The one look of everything with code: where it lives, its name, what it is for, then the code."""
    h4(doc, f"[{owner}]  {item['name']}{'  ' + note if note else ''}").paragraph_format.keep_with_next = True
    if item.get("description"):
        body(doc, item["description"]).paragraph_format.keep_with_next = True
    if details:
        body(doc, details, italic=True, color=C.DGRAY).paragraph_format.keep_with_next = True
    code_block(doc, code or "\u2014 no expression \u2014")


def _render_columns(doc: typing.Any, tables: typing.Any) -> None:
    """One table per model table, all with the same columns; settings are named only where somebody set them."""
    described = any(c.get("description") for t in tables for c in t.get("columns", []))
    for t in tables:
        rows = []
        for c in t.get("columns", []):
            summarized = str(c.get("summarize_by") or "none")
            settings = [
                "Key" if c.get("is_key") else "",
                "Calculated" if c.get("expression") else "",
                "Hidden" if c.get("is_hidden") else "",
                f"Summarized by {summarized}" if summarized not in ("none", "?", "(not found)") else "",
                f"Sorted by {c['sort_by_column']}" if c.get("sort_by_column") else "",
                f"Format: {c['format_string']}" if c.get("format_string") else "",
                f"Category: {c['data_category']}" if c.get("data_category") else "",
                f"Folder: {c['display_folder']}" if c.get("display_folder") else "",
                f"Holds {c['aggregates']}" if c.get("aggregates") else "",
            ]
            rows.append([c.get("name", ""), c.get("data_type", "?"), " \u00b7 ".join(filter(None, settings)),
                         c.get("description")][: 4 if described else 3])
        if rows:
            title = f"[Table]  {t.get('name', '?')}{'  [hidden]' if t.get('is_hidden') else ''}"
            h4(doc, title).paragraph_format.keep_with_next = True
            data_table(doc, ["Column", "Data Type", "Settings", "Description"][: 4 if described else 3], rows,
                       [2400, 1000, 3000, 3634] if described else [3000, 1200, 5834], compact=True, repeat_header=True)


def _render_calculated_columns(doc: typing.Any, tables: typing.Any, mode: typing.Any) -> None:
    found = [(t, c) for t in tables for c in t.get("columns", []) if c.get("expression")]
    if not found:
        return
    h3(doc, "Calculated columns").paragraph_format.keep_with_next = True
    if mode == "full":
        for t, c in found:
            _formula(doc, t["name"], c, c["expression"])
    else:
        _table_with_extras(doc, ["Table", "Calculated Column"], [2300, 2500],
                           [[t["name"], c["name"], c.get("description")] for t, c in found], {"Description": 5234})


def _render_hierarchies(doc: typing.Any, tables: typing.Any) -> None:
    found = [(t["name"], h) for t in tables for h in t.get("hierarchies") or []]
    if not found:
        return
    h3(doc, "Hierarchies").paragraph_format.keep_with_next = True
    listed = insert_hierarchies(doc, found)
    rows = [[table, h["name"] + (" (hidden)" if h.get("is_hidden") else ""),
             " \u203a ".join(level.get("name") or "?" if level.get("column") in (None, level.get("name"))
                             else f"{level.get('name') or '?'} ({level['column']})" for level in h.get("levels") or []),
             h.get("description")] for table, h in found if h.get("description") or (table, h) in listed]
    if rows:
        _table_with_extras(doc, ["Table", "Hierarchy", "Levels"], [1800, 1800, 3000], rows, {"Description": 3434})


def _render_calculation_groups(doc: typing.Any, tables: typing.Any, mode: typing.Any) -> None:
    groups = [t for t in tables if t.get("is_calculation_group")]
    if not groups:
        return
    h3(doc, "Calculation groups").paragraph_format.keep_with_next = True
    for t in groups:
        settings, items = t.get("calculation_group") or {}, t.get("calculation_items") or []
        if mode != "full":
            h4(doc, f"[Calculation group]  {t['name']}").paragraph_format.keep_with_next = True
            _table_with_extras(doc, ["Calculation Item"], [2900], [[i["name"], i.get("description")] for i in items],
                               {"Description": 7134})
            continue
        precedence = f"(precedence {settings['precedence']})" if settings.get("precedence") else ""
        for item in items:
            _formula(doc, t["name"], item, item.get("expression"), precedence)
            _code_part(doc, "Format string", item.get("format_string_expression"))
        _code_part(doc, f"{t['name']}: when no item is selected", settings.get("no_selection"))
        _code_part(doc, f"{t['name']}: when several items are selected", settings.get("several_selected"))


def _render_table_extras(doc: typing.Any, tables: typing.Any) -> None:
    """Calendars and detail rows, which few models have."""
    rows = [[t["name"], c.get("name"), g["unit"] or "Other columns", ", ".join(map(str, g["columns"])),
             c.get("description")] for t in tables for c in t.get("calendars") or [] for g in c["groups"]]
    if rows:
        h3(doc, "Calendars").paragraph_format.keep_with_next = True
        _table_with_extras(doc, ["Table", "Calendar", "Unit", "Columns"], [2000, 1800, 1300, 2900], rows,
                           {"Description": 2000})
    detailed = [t for t in tables if t.get("detail_rows")]
    if detailed:
        h3(doc, "Default detail rows").paragraph_format.keep_with_next = True
        for t in detailed:
            _code_part(doc, t["name"], t["detail_rows"])


def _render_perspectives_and_translations(doc: typing.Any, sm: typing.Any) -> None:
    if sm.get("perspectives"):
        h3(doc, "Perspectives").paragraph_format.keep_with_next = True
        rows = []
        for perspective in sm["perspectives"]:
            for table in perspective["tables"]:
                shown = ", ".join(str(n) for kind in ("columns", "measures", "hierarchies") for n in table[kind])
                rows.append([perspective["name"], table["name"], "Everything" if table["include_all"] else shown])
        data_table(doc, ["Perspective", "Table", "What it shows"], rows, [2200, 2200, 5634], compact=True,
                   repeat_header=True)
    if sm.get("translations"):
        h3(doc, "Translations").paragraph_format.keep_with_next = True
        kinds = {"Caption": "Name", "DisplayFolder": "Folder"}
        data_table(
            doc, ["Language", "Item", "What", "Translation"],
            [[t["culture"], " \u203a ".join(map(str, t["path"][1::2])) or "Model", kinds.get(t["kind"], t["kind"]),
              t["text"]] for t in sm["translations"]],
            [1000, 3400, 1200, 4434], compact=True, repeat_header=True)


_DIRECTIONS = {"oneDirection": "single", "bothDirections": "both"}


def _render_relationship_details(doc: typing.Any, rels: typing.Any) -> None:
    """Settings that few relationships have."""
    rows = []
    for i, r in enumerate(rels, start=1):
        settings = [
            {"bothDirections": "Row filters apply in both directions",
             "oneDirection": "Row filters apply in one direction"}.get(r.get("security_filtering"), ""),
            "Dates are matched without their time" if r.get("join_on_date_behavior") == "datePartOnly" else "",
            "Assumes that every value has a match (referential integrity)" if r.get("assumes_integrity") else "",
        ]
        if any(settings):
            rows.append([str(i), f"{r.get('from_table')}[{r.get('from_field')}] \u2192 {r.get('to_table')}"
                                 f"[{r.get('to_field')}]", "; ".join(filter(None, settings))])
    if rows:
        h3(doc, "Relationship settings").paragraph_format.keep_with_next = True
        data_table(doc, ["#", "Relationship", "Setting"], rows, [400, 5000, 4634], compact=True, repeat_header=True)


def _refresh_policy(policy: dict[str, str]) -> str:
    """An incremental refresh policy in one sentence."""
    def period(kind: str) -> str:
        number, unit = policy.get(f"{kind}Periods", "?"), policy.get(f"{kind}Granularity", "period")
        return f"{number} {unit}{'' if number == '1' else 's'}"

    text = f"keeps {period('rollingWindow')}, refreshes the last {period('incremental')}"
    if policy.get("mode") == "hybrid":
        text += ", reads the newest data directly from the source"
    offset = policy.get("incrementalPeriodsOffset", "0")
    if offset not in ("0", ""):
        text += f" (shifted by {offset})"
    return text


def _render_incremental_refresh(doc: typing.Any, tables: typing.Any) -> None:
    refreshed = [t for t in tables if t.get("refresh_policy")]
    if not refreshed:
        return
    h3(doc, "Incremental refresh").paragraph_format.keep_with_next = True
    for t in refreshed:
        policy = t["refresh_policy"]
        h4(doc, f"[Table]  {t['name']}").paragraph_format.keep_with_next = True
        body(doc, f"The table {_refresh_policy(policy)}.")
        _code_part(doc, "Query for one period", policy.get("sourceExpression"))
        _code_part(doc, "A period is refreshed again when this changes", policy.get("pollingExpression"))


def _render_rls_details(doc: typing.Any, roles: typing.Any) -> None:
    filters = [(role, permission) for role in roles for permission in role.get("table_permissions") or []]
    if filters:
        h3(doc, "Row filters").paragraph_format.keep_with_next = True
    for role, permission in filters:
        _formula(doc, role.get("name") or "?", {"name": permission["table"]}, permission["expression"])


def _hidden_names(role: typing.Any) -> list[str]:
    """The tables and columns that a role hides."""
    return [f"{h['table']}[{h['column']}]" if h.get("column") else f"table {h['table']}"
            for h in role.get("hidden_objects") or []]


def _render_user_defined_functions(doc: typing.Any, functions: typing.Any, mode: typing.Any) -> None:
    if not functions:
        return
    h3(doc, "User-defined DAX functions").paragraph_format.keep_with_next = True
    if mode == "full":
        for f in functions:
            _formula(doc, "DAX function", f, f.get("body"), f"({f['params']})" if f.get("params") else "")
    else:
        _table_with_extras(doc, ["Function Name", "Parameters"], [2800, 3600],
                           [[f["name"], f.get("params", ""), f.get("description")] for f in functions],
                           {"Description": 3634})


def _render_measure_table(doc: typing.Any, measures: list[dict[str, typing.Any]], mode: typing.Any) -> None:
    """The short document explains each measure here; in the full one the description stands above the formula."""
    explained = mode != "full" and any(m.get("description") for m in measures)
    rows = [
        [str(i), m["name"] + (" (hidden)" if m.get("is_hidden") else ""), m["table"],
         m.get("format_string") or ("dynamic" if m.get("format_expression") else "\u2014"),
         m.get("description") if explained else _dax_pattern(m.get("expression", ""))]
        for i, m in enumerate(measures, start=1)
    ]
    last = "Description" if explained else "DAX Pattern"
    data_table(doc, ["#", "Measure Name", "Source Table", "Format String", last], rows,
               [400, 2500, 1700, 1300, 4134] if explained else [400, 3500, 2500, 1800, 1834],
               compact=True, repeat_header=True)


def _render_measure_code(doc: typing.Any, measures: list[dict[str, typing.Any]]) -> None:
    for m in measures:
        owner = f"{m['table']} \u203a {m['display_folder']}" if m.get("display_folder") else m["table"]
        details = ["Hidden" if m.get("is_hidden") else "",
                   f"Category: {m['data_category']}" if m.get("data_category") else ""]
        _formula(doc, owner, m, m.get("expression"), f"[{m['format_string']}]" if m.get("format_string") else "",
                 " \u00b7 ".join(filter(None, details)))
        _code_part(doc, "Dynamic format string", m.get("format_expression"))
        _code_part(doc, "Detail rows", m.get("detail_rows"))
        for part in ("target", "status", "trend"):
            _code_part(doc, f"KPI {part}", (m.get("kpi") or {}).get(part))


def _render_report_calculations(doc: typing.Any, rpt: typing.Any, mode: typing.Any) -> None:
    """Measures and calculations that live in the report, so that nobody finds them in the model."""
    measures = rpt.get("report_measures") or []
    if measures:
        h3(doc, "Report measures").paragraph_format.keep_with_next = True
        body(doc, "These measures belong to the report, not to the semantic model.")
        if mode == "full":
            _render_measure_code(doc, measures)
        else:
            _render_measure_table(doc, measures, mode)
    calculations = [(page, visual, c) for page in rpt.get("pages") or [] for visual in page.get("visuals") or []
                    for c in visual.get("calculations") or []]
    if calculations:
        h3(doc, "Visual calculations").paragraph_format.keep_with_next = True
        if mode == "full":
            for page, visual, c in calculations:
                _formula(doc, f"{page['display_name']} \u203a {_visual_name(visual)}", c, c["expression"])
        else:
            data_table(doc, ["Page", "Visual", "Calculation"],
                       [[page["display_name"], _visual_name(v), c["name"]] for page, v, c in calculations],
                       [3000, 4034, 3000], compact=True, repeat_header=True)


def _words(name: str) -> str:
    """``clusteredBarChart`` as "Clustered bar chart"."""
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name).capitalize()


def _visual_name(visual: typing.Any) -> str:
    kind = visual.get("visual_type") or "?"
    if kind in _VD:
        kind = _VD[kind][0]
    elif kind == "(not found)" or len(kind) > 40 or any(c.isdigit() for c in kind):  # the identifier of a custom visual
        kind = "Custom visual"
    else:
        kind = _words(kind)
    name = visual.get("title") or visual.get("button_text")
    return f"{name} ({kind})" if name else str(kind)


def _filter_rows(filters: typing.Any) -> list[list[typing.Any]]:
    rows = []
    for f in filters or []:
        name = f.get("label") or f.get("display_name") or "?"
        if f.get("display_name") and f["display_name"] != name:
            name = f"{f['display_name']} ({name})"
        passed_on = f.get("how_created") == "Drillthrough"
        text = f.get("condition") or (
            "value is passed on by drillthrough" if passed_on else "offered, nothing selected")
        notes = [word for key, word in (("hidden", "hidden from readers"), ("locked", "locked")) if f.get(key)]
        rows.append([name, text, ", ".join(notes)])
    return rows


def _render_filter_table(doc: typing.Any, rows: list[list[typing.Any]]) -> None:
    _table_with_extras(doc, ["Filter On", "Condition"], [3400, 4834], rows, {"Notes": 1800})


_ONE_VALUE = {"card", "gauge"}  # they show a single value, but Power BI stores a sort order all the same


def _visual_details(visual: typing.Any, with_group: bool = True) -> str:
    """What the full document adds about a visual, a line each: only what somebody has set."""
    sort = visual.get("sort") if visual.get("visual_type") not in _ONE_VALUE else None
    return "\n".join([
        *(f"Filter: {name} {text}" for f in visual.get("filters") or [] if f.get("condition")
          for name, text, _ in _filter_rows([f])),
        *([f"Sorted by {'; '.join(sort)}"] if sort else []),
        *([f"In the group {visual['group']}"] if with_group and visual.get("group") else []),
        *([f"Alt text: {visual['alt_text']}"] if visual.get("alt_text") else []),
    ])


def _fields(visual: typing.Any, mode: typing.Any) -> str:
    """The fields of a visual by what they are used for. The short document leaves out tooltips and very long lists."""
    roles: dict[str, list[str]] = {}
    for field in visual.get("fields") or []:
        text = field.get("label") or "?"
        if field.get("display_name"):
            text += f' as "{field["display_name"]}"'
        roles.setdefault(field.get("role") or "", []).append(text)
    if mode != "full" and len(roles) > 1:
        roles.pop("Tooltips", None)
    alone = len(roles) == 1 and next(iter(roles)) in ("", "Values", "Data")
    text = ("\n" if mode == "full" else "; ").join(
        (f"{_words(role)}: " if role and not alone else "") + ", ".join(names) for role, names in roles.items())
    if mode != "full" and len(text) > 200:
        text = (text[:200].rpartition(",")[0] or text[:200]) + ", ..."
    return text or "\u2014"


def _n_lines(rows: list[list[typing.Any]]) -> int:
    """Lines that a table needs at least, for the estimate of its height."""
    return sum(max(str(cell or "").count("\n") + 1 for cell in row) for row in rows)


def _page_notes(page: typing.Any) -> list[str]:
    notes = ["Hidden from readers"] if page.get("is_hidden") else []
    if page.get("page_binding_type") == "Drillthrough" and page.get("binding_fields"):
        notes.append(f"Opened by drillthrough on {', '.join(page['binding_fields'])}")
    if page.get("mobile_visuals"):
        notes.append(f"Phone layout with {page['mobile_visuals']} visual(s)")
    return notes


def _render_visual_actions(
    doc: typing.Any, visuals: typing.Any, pages_map: typing.Any, bookmarks_map: typing.Any, mode: typing.Any
) -> typing.Any:
    """Render visual actions / links for a single page."""
    actions = [v for v in visuals if v.get("action")]
    if not actions:
        return

    rows: list[typing.Any] = []
    for v in actions:
        act = v["action"]
        act_type = act.get("type", "?")
        visual_label = v.get("button_text", "") or v.get("visual_type", "?")

        target = "\u2014"
        detail = "\u2014"

        if act_type == "PageNavigation":
            page_id = act.get("target_page_id", "")
            target = pages_map.get(page_id, page_id) if page_id else "\u2014"
            detail = f"Navigate to page: {target}"
        elif act_type == "Bookmark":
            bm_id = act.get("target_bookmark_id", "")
            target = bookmarks_map.get(bm_id, bm_id) if bm_id else "\u2014"
            detail = f"Apply bookmark: {target}"
        elif act_type == "DataFunction":
            fn = act.get("function_name", "?")
            target = fn
            params = act.get("parameters", [])
            if params:
                param_summary = "; ".join(f"{p['name']}={p.get('value', '?')}" for p in params)
                detail = f"DataFunction: {fn}({param_summary})"
            else:
                detail = f"DataFunction: {fn}()"
        elif act_type == "ClearAllSlicers":
            target = "All slicers"
            detail = "Reset all slicers on this page"
        elif act_type == "Drillthrough":
            target = pages_map.get(act.get("target_page_id"), "\u2014")
            detail = f"Drill through to page: {target}"
        elif act_type == "WebUrl":
            target = act.get("web_url") or "\u2014"
            detail = act.get("tooltip", "Open a web page")
        elif act_type == "Back":
            target = "Previous page"
            detail = act.get("tooltip", "Return to previous page")
        else:
            detail = act.get("tooltip", "")

        rows.append([visual_label, act_type, target, detail])

    p_h4 = h4(doc, "Actions & Navigation")
    p_h4.paragraph_format.keep_with_next = True
    data_table(doc, ["Visual", "Action Type", "Target", "Details"], rows, [2000, 1800, 2000, 4234], compact=True)

    if mode == "full":
        for v in actions:
            act = v["action"]
            if act.get("type") == "DataFunction" and act.get("parameters"):
                fn = act.get("function_name", "?")
                p_h4_df = h4(doc, f"[DataFunction] {fn}")
                p_h4_df.paragraph_format.keep_with_next = True
                param_rows: list[typing.Any] = []
                for p in act["parameters"]:
                    param_rows.append(
                        [
                            p.get("name", "?"),
                            p.get("data_type", "?"),
                            "Yes" if p.get("is_optional") else "No",
                            p.get("value", "\u2014"),
                        ]
                    )
                data_table(
                    doc,
                    ["Parameter", "Data Type", "Optional", "Value Binding"],
                    param_rows,
                    [2000, 1600, 1200, 5234],
                    compact=True,
                )


def _render_bookmarks_section(
    doc: typing.Any,
    bookmarks: typing.Any,
    mode: typing.Any,
    pages_map: typing.Any = None,
    visuals_map: typing.Any = None,
) -> typing.Any:
    """Render dedicated bookmarks section."""
    if not bookmarks:
        return

    h2(doc, "3.4.1 Bookmarks")

    if mode != "full":
        body(
            doc,
            f"{len(bookmarks)} bookmark(s) configured. The table below provides an overview of each bookmark's target visuals, filters, and triggers.",
        )
        rows: list[typing.Any] = []
        has_groups = any(bm.get("group") for bm in bookmarks)
        for bm in bookmarks:
            name = bm.get("display_name", bm.get("id", "?"))
            group = bm.get("group") or "\u2014"

            # Standard mode: summarise target count + page instead of raw IDs
            tv = bm.get("target_visuals", [])
            if tv:
                n = len(tv)
                page_id = bm.get("active_section", "")
                page_name = pages_map.get(page_id, page_id) if pages_map else page_id
                page_label = f"{page_name} ({page_id})" if page_name and page_name != page_id else page_id or "—"
                targets = f"{n} visual(s) on {page_label}" if page_id else f"{n} visual(s)"
            else:
                targets = "\u2014"

            filters = ", ".join(bm.get("filter_entities", [])) or "\u2014"
            triggered = bm.get("triggered_by", [])
            if triggered:
                trigger_summary = "; ".join(
                    f"{t.get('button_text', t.get('visual_type', '?'))} on {t.get('page_name', '?')}"
                    for t in triggered[:3]
                )
                if len(triggered) > 3:
                    trigger_summary += f" (+{len(triggered) - 3} more)"
            else:
                trigger_summary = "\u2014"
            row = (
                [name, group, targets, filters, trigger_summary]
                if has_groups
                else [name, targets, filters, trigger_summary]
            )
            rows.append(row)

        headers: list[typing.Any]
        widths: list[typing.Any]
        if has_groups:
            headers = ["Bookmark", "Group", "Target Visuals", "Filter Entities", "Triggered By"]
            widths = [2000, 1600, 2400, 2000, 2034]
        else:
            headers = ["Bookmark", "Target Visuals", "Filter Entities", "Triggered By"]
            widths = [2400, 2800, 2400, 2434]
        data_table(doc, headers, rows, widths, compact=True, repeat_header=True, title="Bookmarks")
        return

    # Full mode: detailed per-bookmark blocks
    from collections import Counter, defaultdict

    for bm in bookmarks:
        name = bm.get("display_name", bm.get("id", "?"))
        p_h3 = h3(doc, f"[Bookmark] {name}")
        p_h3.paragraph_format.keep_with_next = True

        # Metadata
        details: list[typing.Any] = [("Group", bm["group"])] if bm.get("group") else []
        if bm.get("active_section"):
            active_id = bm["active_section"]
            active_name = pages_map.get(active_id, active_id) if pages_map else active_id
            active_label = f"{active_name} ({active_id})" if active_name and active_name != active_id else active_id
            details.append(("Active section", active_label))
        if bm.get("filter_entities"):
            details.append(("Filter entities", ", ".join(bm["filter_entities"])))
        if bm.get("triggered_by"):
            triggers = "; ".join(
                f"{t.get('button_text', t.get('visual_type', '?'))} ({t.get('visual_id', '?')[:8]}) on {t.get('page_name', '?')}"
                for t in bm["triggered_by"]
            )
            details.append(("Triggered by", triggers))

        if details:
            prop_table(doc, details)
        else:
            body(doc, "No additional details available.")

        # Target visuals
        tv = bm.get("target_visuals", [])
        if tv:
            counts: Counter[str] = Counter()
            named: list[typing.Any] = []
            ids_by_type = defaultdict(list)
            for v_id in tv:
                vis_info = visuals_map.get(v_id) if visuals_map else None
                v_type = vis_info.get("visual_type", "") if vis_info else ""
                if not v_type or v_type == "not found" or v_type == "(not found)":
                    v_type = "Other"
                counts[v_type] += 1
                ids_by_type[v_type].append(v_id)
                btn = vis_info.get("button_text", "") if vis_info else ""
                if btn:
                    named.append(f"{btn} ({v_type})")

            body(doc, "")

            p_h4_targets = h4(doc, "Target visuals")
            p_h4_targets.paragraph_format.keep_with_next = True

            if counts:
                summary_rows: list[typing.Any] = []
                for vtype, cnt in counts.most_common():
                    ids_str = ", ".join(ids_by_type[vtype])
                    summary_rows.append([vtype, str(cnt), ids_str])
                data_table(doc, ["Visual Type", "Count", "Visual IDs"], summary_rows, [2400, 1200, 5434], compact=True)

            # Gap between count table and named visuals
            body(doc, "")

            if named:
                p_h4_named = h4(doc, "Named visuals")
                p_h4_named.paragraph_format.keep_with_next = True
                for item in named:
                    bullet_item(doc, item)
        else:
            body(doc, "No target visuals configured.")

        # Spacer between bookmark blocks
        body(doc, "")


def _render_custom_visuals_section(doc: typing.Any, custom_visuals: typing.Any) -> typing.Any:
    """Render dedicated custom visuals section."""
    if not custom_visuals:
        return

    h2(doc, "3.4.2 Custom Visuals")
    body(
        doc,
        "The following third-party custom visuals are used in this report. These are not part of the standard Power BI visual library and may require additional licensing or maintenance.",
    )

    for cv in custom_visuals:
        name = cv
        if len(cv) > 32:
            for prefix in ["upSetJSVenn", "textSearchSlicer"]:
                if cv.startswith(prefix):
                    name = f"{prefix} ({cv})"
                    break
        bullet_item(doc, name)


def _collect_data_functions(pages: typing.Any) -> typing.Any:
    """Aggregate all DataFunction actions across report pages."""
    from collections import defaultdict

    func_map: defaultdict[str, dict[str, typing.Any]] = defaultdict(
        lambda: {
            "function_name": "",
            "auto_refresh": False,
            "usages": 0,
            "pages": set(),
            "visuals": [],
            "parameters": [],
        }
    )

    for pg in pages:
        pg_name = pg.get("display_name", pg.get("id", "?"))
        for v in pg.get("visuals", []):
            act = v.get("action")
            if not act or act.get("type") != "DataFunction":
                continue
            fn = act.get("function_name", "?")
            if not fn or fn == "?":
                continue
            entry = func_map[fn]
            entry["function_name"] = fn
            entry["auto_refresh"] = act.get("auto_refresh", False)
            entry["usages"] += 1
            entry["pages"].add(pg_name)
            entry["visuals"].append(
                {
                    "page": pg_name,
                    "visual_type": v.get("visual_type", "?"),
                    "button_text": v.get("button_text", "") or v.get("visual_type", "?"),
                    "id": v.get("id", "")[:8],
                }
            )
            if not entry["parameters"] and act.get("parameters"):
                entry["parameters"] = act["parameters"]

    result: list[typing.Any] = []
    for fn in sorted(func_map.keys()):
        entry = func_map[fn]
        entry["pages"] = sorted(entry["pages"])
        result.append(entry)
    return result


def _render_data_functions_section(doc: typing.Any, data_functions: typing.Any, mode: typing.Any) -> typing.Any:
    """Render dedicated Data Functions section."""
    if not data_functions:
        return

    h2(doc, "3.4.3 Data Functions")
    body(
        doc,
        "The following data functions are invoked by report visuals. These functions typically perform write-back, alerting, or other interactive operations against the data source.",
    )

    rows: list[typing.Any] = []
    for df in data_functions:
        rows.append(
            [
                df["function_name"],
                str(df["usages"]),
                "Yes" if df["auto_refresh"] else "No",
                ", ".join(df["pages"]),
                str(len(df["parameters"])),
            ]
        )
    data_table(
        doc,
        ["Function Name", "Usages", "Auto-Refresh", "Pages Used", "Parameters"],
        rows,
        [2800, 1000, 1400, 3034, 1800],
        compact=True,
        repeat_header=True,
        title="Data functions",
    )

    callout(
        doc,
        "Data functions perform write-back or alerting operations. Review security, audit, and data-integrity implications before deployment.",
        kind="warn",
    )

    if mode == "full":
        for df in data_functions:
            fn = df["function_name"]
            p_h4 = h4(doc, f"[DataFunction]  {fn}")
            p_h4.paragraph_format.keep_with_next = True

            prop_table(
                doc,
                [
                    ("Function name", fn),
                    ("Auto-refresh", "Yes" if df["auto_refresh"] else "No"),
                    ("Total usages", str(df["usages"])),
                    ("Pages used", ", ".join(df["pages"])),
                ],
            )

            if df["parameters"]:
                param_rows: list[typing.Any] = []
                for p in df["parameters"]:
                    param_rows.append(
                        [
                            p.get("name", "?"),
                            p.get("data_type", "?"),
                            "Yes" if p.get("is_optional") else "No",
                            p.get("value", "\u2014"),
                        ]
                    )
                data_table(
                    doc,
                    ["Parameter", "Data Type", "Optional", "Value Binding"],
                    param_rows,
                    [2000, 1600, 1200, 5234],
                    compact=True,
                    title=f"Parameters for {fn}",
                )
            else:
                body(doc, "No parameters defined.")

            usage_rows: list[typing.Any] = []
            for v in df["visuals"]:
                usage_rows.append(
                    [
                        v["page"],
                        v["visual_type"],
                        v["button_text"],
                        v["id"],
                    ]
                )
            data_table(
                doc,
                ["Page", "Visual Type", "Button Text", "Visual ID"],
                usage_rows,
                [2800, 1600, 3034, 2600],
                compact=True,
                title=f"Usages of {fn}",
            )


def build_doc(
    summary: typing.Any,
    mode: typing.Any = "default",
    logo_path: typing.Any = None,
    template_path: typing.Any = None,
    augmentation: typing.Any = None,
    continuity: typing.Any = None,
) -> typing.Any:
    reset_diagram_state()
    if continuity is None:
        continuity = Context("1.0", None, mode)
    LOCAL_ONLY = os.environ.get("PBIP_DOCUMENTER_LOCAL_ONLY", "1").lower() not in ("0", "false", "no")
    if LOCAL_ONLY:
        augmentation = None
    sm = summary.get("semantic_model") or {}
    rpt = summary.get("report") or {}
    tables = sm.get("tables", [])
    rels = sm.get("relationships", [])
    exprs = sm.get("expressions", [])
    pages = rpt.get("pages", [])
    report_name = rpt.get("display_name", summary.get("project_name", ""))
    culture = sm.get("model", {}).get("culture", "\u2014")
    compatibility_level = sm.get("compatibility_level", "\u2014")

    if template_path and os.path.isfile(template_path):
        doc = Document(template_path)
        _clear_template_body(doc)
        mark_toc_dirty(doc)
        _update_template_header(
            doc, report_name, rpt.get("logical_id", ""), sm.get("logical_id", ""), version=continuity.version,
            logo=logo_path,
        )
        # Capture template header/footer refs immediately while intact —
        # before any section breaks overwrite them.

    else:
        doc = Document()
        sec = doc.sections[0]
        sec.page_width = Emu(11906 * 635)
        sec.page_height = Emu(16838 * 635)
        sec.top_margin = Cm(1.78)
        sec.left_margin = Cm(1.78)
        sec.right_margin = Cm(1.52)
        sec.bottom_margin = Cm(1.52)
        hp = sec.header.paragraphs[0]
        hp.alignment = WD_ALIGN_PARAGRAPH.LEFT
        hp2 = sec.header.add_paragraph()
        hp2.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        _run(hp2, f"{report_name} \u2014 Design Specification", size=8, italic=True, color=C.DGRAY)
        h1(doc, "Table of Contents")
        callout(doc, "Select a section below to navigate directly to its heading in Word.")
        add_navigation(doc)
        page_break(doc)

    h1(doc, "Document control")
    doc_control_table(
        doc,
        [
            ("Solution / Report Name", report_name),
            ("Report ID", rpt.get("logical_id", "\u2014")),
            ("Document ID", "[To be confirmed]"),
            ("CMDB ID", "[To be confirmed]"),
            ("Version", continuity.version),
            ("Document Date", datetime.now().strftime("%Y-%m-%d")),
            ("Document Owner", "[To be confirmed]"),
            ("Business Owner", "[To be confirmed]"),
            ("Classification / GxP", "[To be confirmed]"),
            ("Related Change / Release", "[To be confirmed]"),
        ],
    )
    continuity.mark_summary(doc)

    h1(doc, "1. Purpose and scope")
    callout(
        doc,
        "Content below was inferred from PBIP metadata. Items marked [SUGGESTED] should be reviewed and confirmed by the business owner.",
    )
    if augmentation and augmentation.warning:
        callout(doc, augmentation.warning)
    h2(doc, "1.1 Purpose")
    if augmentation and augmentation.requirement:
        body(doc, augmentation.requirement.text)
    else:
        suggested(doc, "Describe the business problem this report solves and the intended outcome.")
    h2(doc, "1.2 Users and usage")
    suggested(doc, "List user groups, the pages they use, and decisions they make.")
    h2(doc, "1.3 In scope")
    total_m = sum(len(t.get("measures", [])) for t in tables)
    body(
        doc,
        f"Automatically documented coverage: {len(pages)} pages \u2014 "
        f"{', '.join(p.get('display_name', '?') for p in pages)}. "
        f"{len(tables)} tables, {total_m} measures. Data from {len(set(sm.get('data_sources', [])))} source(s).",
    )
    h3(doc, "Business scope")
    suggested(doc, SCOPE_DEFAULT.removeprefix("[SUGGESTED] "))
    h2(doc, "1.4 Out of scope")
    # PBIP metadata does not establish business exclusions or deployment SLAs.
    # In particular, generic exclusions can contradict model facts such as a
    # budget table, even when presented as a suggestion. Request owner input.
    suggested(
        doc,
        "Confirm out-of-scope capabilities, excluded user scenarios, "
        "refresh SLAs, and integration limits with the report owner. "
        "These exclusions cannot be established from PBIP source alone.",
    )
    h2(doc, "1.5 Assumptions, dependencies and limitations")
    if augmentation and augmentation.requirement and augmentation.requirement.assumptions:
        for item in augmentation.requirement.assumptions:
            suggested_bullet(doc, item)
        for item in augmentation.requirement.missing_information:
            suggested_bullet(doc, item)
    else:
        suggested(doc, "List assumptions, dependencies (e.g. SharePoint sites, mapping files), and limitations.")
    page_break(doc)

    h1(doc, "2. Solution and operations summary")
    h2(doc, "2.1 Delivered artifacts")
    # Use augmentation data if available, otherwise fall back to placeholders
    workspace_display: typing.Any = "[To be confirmed]"
    app_display: typing.Any = report_name
    jira_links: list[typing.Any] = []

    if augmentation and augmentation.report_context:
        ctx = augmentation.report_context

        # Build workspace display with link - using tuple (text, url) for hyperlinks
        if ctx.get("workspace_name"):
            workspace_name = ctx.get("workspace_name")
            workspace_url = ctx.get("workspace_url") or ctx.get("web_url")
            workspace_display = [(workspace_name, workspace_url)] if workspace_url else workspace_name

        # Build app/report display with link - using tuple (text, url) for hyperlinks
        if ctx.get("app_name"):
            app_name = ctx.get("app_name")
            app_url = ctx.get("app_url")
            report_url = ctx.get("web_url")
            if app_url:
                app_display = [f"{app_name} / {report_name}", ("Open in Power BI App", app_url)]
            elif report_url:
                app_display = [f"{app_name} / {report_name}", ("Open Report", report_url)]
            else:
                app_display = f"{app_name} / {report_name}"
        elif ctx.get("web_url"):
            web_url = ctx.get("web_url")
            app_display = [report_name, ("Open Report", web_url)]

        # Build Jira links from matched issues - using tuple (text, url) for hyperlinks
        matched_jira = ctx.get("matched_jira", [])
        if matched_jira:
            for jira_match in matched_jira[:3]:  # Top 3 matches
                issue_key = jira_match.get("issue_key")
                jira_url = jira_match.get("jira_url")
                jira_summary = jira_match.get("summary", "")
                if jira_url and issue_key:
                    # Display as: KEY-123: Summary text (clickable)
                    display_text = f"{issue_key}: {jira_summary}" if jira_summary else issue_key
                    jira_links.append((display_text, jira_url))
                elif issue_key:
                    jira_links.append(f"{issue_key}: {jira_summary}" if jira_summary else issue_key)

    # Build artifacts table rows
    artifact_rows: list[typing.Any] = [
        ("Workspace(s)", workspace_display),
        ("App / Report(s)", app_display),
        ("Semantic model(s)", sm.get("display_name", "\u2014")),
        (
            "Related assets",
            ", ".join(
                filter(None, [rpt.get("themes", {}).get("custom_theme"), rpt.get("themes", {}).get("base_theme")])
            ),
        ),
    ]

    # Add Jira references if available
    if jira_links:
        artifact_rows.append(("Jira References", jira_links))

    artifact_rows.append(("Deployment path", "[To be confirmed]"))

    prop_table(doc, artifact_rows)
    h2(doc, "2.2 Connectivity and refresh")
    policies = [f"{t['name']} {_refresh_policy(t['refresh_policy'])}" for t in tables if t.get("refresh_policy")]
    prop_table(
        doc,
        [
            ("Connectivity mode", rpt.get("dataset_mode", "Import")),
            ("Refresh schedule", "[To be confirmed]"),
            ("Refresh owner / monitor", "[To be confirmed]"),
            ("Gateway / special connectivity", "[To be confirmed]"),
            (
                "Operational notes",
                f"Culture: {culture}, Compatibility level: {compatibility_level}",
            ),
            *([("Incremental refresh", policies)] if policies else []),
        ],
    )
    h2(doc, "2.3 Access and security summary")
    suggested_bullet(
        doc,
        "Development and testing in a dedicated Power BI workspace. Published via Power BI App with audience-based access.",
    )
    roles_exist = sm.get("roles") and len(sm.get("roles", [])) > 0
    suggested_bullet(
        doc,
        f"{'RLS' if sm.get('has_rls') else 'Security'} roles present \u2014 see Section 3.5."
        if roles_exist
        else "No RLS roles defined \u2014 all app users see the same dataset.",
    )
    h2(doc, "2.4 References")
    placeholder(doc, "Backlog / demand record")
    placeholder(doc, "Support runbook / access document")
    page_break(doc)

    h1(doc, "3. Technical specifications")
    callout(
        doc, f"Mode: {'Full' if mode == 'full' else 'Default (concise)'}. All statements derived from PBIP metadata."
    )
    if augmentation:
        callout(
            doc, "Technical narrative may include cache-backed generated context and must be reviewed before approval."
        )
    insert_lineage_diagram(doc, summary)

    h2(doc, "3.1 Semantic model overview")
    total_cols = sum(len(t.get("columns", [])) for t in tables)
    total_meas = sum(len(t.get("measures", [])) for t in tables)
    kpi_strip(
        doc,
        [
            {"label": "Tables", "value": str(len(tables))},
            {"label": "Columns", "value": str(total_cols)},
            {"label": "Measures", "value": str(total_meas)},
            {"label": "Relationships", "value": str(len(rels))},
            {"label": "Pages", "value": str(len(pages))},
            {"label": "Visuals", "value": str(sum(len(p.get("visuals", [])) for p in pages))},
        ],
    )
    if _schema_has_relationship_diagrams(summary):
        h3(doc, "Semantic model relationship diagrams").paragraph_format.keep_with_next = True
    insert_star_schema(doc, summary)
    body(
        doc,
        (
            f'Model: "{sm.get("display_name", report_name)}". {rpt.get("dataset_mode", "Import")} mode, '
            f"compatibility level {compatibility_level}. "
            f"{len(tables)} tables \u00b7 {total_cols} columns \u00b7 {total_meas} measures \u00b7 "
            f"{len(rels)} relationships."
        ),
    )
    languages = sorted({t["culture"] for t in sm.get("translations") or []})
    if mode != "full" and (sm.get("perspectives") or languages):
        named = ", ".join(str(p["name"]) for p in sm.get("perspectives") or [])
        body(doc, " \u00b7 ".join(filter(None, [f"Perspectives: {named}." if named else "",
                                              f"Translated into: {', '.join(languages)}." if languages else ""])))
    if mode == "full":
        _render_semantic_model_notes(doc, sm)

    h3(doc, "3.1.1 Table inventory")
    trows: list[typing.Any] = []
    kinds, on_pages = table_kinds(sm), table_pages(rpt)
    for t in tables:
        n = t.get("name") or "?"
        role = table_role(n)
        if role == "Other" and kinds.get(n) in ("fact", "dim"):  # the name says nothing, the relationships do
            role = ROLE_LABEL[kinds[n]]
        if t.get("is_calculation_group") or t.get("is_field_parameter"):
            role = "Calculation group" if t.get("is_calculation_group") else "Field parameter"
        trows.append(
            [
                n,
                role,
                storage_mode(t),
                str(len(t.get("columns", []))),
                str(len(t.get("measures", []))),
                str(len(on_pages.get(n, ()))),
                "Yes" if t.get("is_hidden") else "",
                t.get("data_category", ""),
                t.get("description"),
            ]
        )
    _table_with_extras(doc, ["Table", "Role", "Storage Mode", "Columns", "Measures", "Report Pages"],
                       [2000, 1100, 800, 750, 800, 700], trows,
                       {"Hidden": 600, "Data Category": 800, "Description": 3400})
    detailed = [t for t in tables if not automatic_date_table(t.get("name"))]
    if len(detailed) < len(tables):
        body(doc, f"{len(tables) - len(detailed)} of these are date tables that Power BI makes by itself for "
                  "date columns. Their columns and formulas are always the same and are not repeated below.")
    if mode == "full":
        h3(doc, "3.1.2 Column detail")
        _render_columns(doc, detailed)
        _render_hierarchies(doc, detailed)
        _render_table_extras(doc, tables)
    _render_calculated_columns(doc, detailed, mode)
    _render_calculation_groups(doc, tables, mode)
    if mode == "full":
        _render_perspectives_and_translations(doc, sm)
    h3(doc, "3.1.3 Relationships" if mode == "full" else "Relationships")
    rrows = [
        [
            str(i + 1),
            r.get("from_table", "?"),
            r.get("from_field", "?"),
            r.get("to_table", "?"),
            r.get("to_field", "?"),
            r.get("cardinality", "\u2014"),
            _DIRECTIONS.get(r.get("cross_filtering", "oneDirection"), r.get("cross_filtering")),
            "Yes" if r.get("is_active", True) else "No",
        ]
        for i, r in enumerate(rels)
    ]
    data_table(
        doc,
        ["#", "From Table", "From Column", "To Table", "To Column", "Cardinality", "Direction", "Active"],
        rrows,
        [400, 1900, 1700, 1900, 1700, 1134, 700, 600],
        compact=True,
        repeat_header=True,
    )
    if mode == "full":
        _render_relationship_details(doc, rels)
    page_break(doc)

    h2(doc, "3.2 Data sources and Power Query overview")
    h3(doc, "Source systems")
    all_sources = _scan_all_sources(exprs, tables)
    srows = [
        [
            src["fn"].split(".")[0],
            f"{src['label']} ({src['cat']})",
            src["server"] if src["server"] != "(auto-detect)" else "\u2014",
            f"{src['table_count']} table(s)",
        ]
        for src in all_sources
    ] or [["(none detected)", "\u2014", "No data source calls found", "\u2014"]]
    data_table(doc, ["Connector", "Type", "Server / URL", "Tables"], srows, [1600, 2000, 5234, 1200], compact=True)
    h3(doc, "Query inventory")
    kinds_of_query = {"calculated": "Calc Table", "calculationGroup": "Calculation group", "entity": "Table link",
                      "query": "Native query"}
    qrows = [
        [
            t.get("name") or "?",
            kinds_of_query.get(p.get("type"), "Partition"),
            "Yes, not refreshed" if t.get("excluded_from_refresh") else "Yes",
            p.get("mode") or "\u2014",
            f"from {p['entity']}" if p.get("entity") else _transforms(p.get("m_expression", "")),
        ]
        for t in tables
        for p in t.get("partitions", [])
    ]
    qrows += [[e.get("name") or "?", f"Expr ({e.get('result_type', '?')})", "No", "\u2014", ""] for e in exprs]
    data_table(
        doc,
        ["Query / Expression", "Category", "Loaded", "Storage Mode", "Transforms Applied"],
        qrows,
        [2600, 1400, 800, 800, 4434],
        compact=True,
        repeat_header=True,
    )
    if mode == "full":
        shared_exprs = [e for e in exprs if e.get("name")]
        if shared_exprs:
            h3(doc, "Shared expressions and parameters")
            erows: list[typing.Any] = []
            for e in shared_exprs:
                preview = (e.get("expression", "") or "—").replace("\n", " ")
                if len(preview) > 90:
                    preview = preview[:87] + "..."
                bound = f"Set by the column {e['bound_to']}" if e.get("bound_to") else ""
                erows.append([e.get("name", "?"), e.get("result_type", "—"), e.get("query_group", "—"), preview,
                              "\n".join(filter(None, [e.get("description"), bound]))])
            _table_with_extras(doc, ["Expression", "Result Type", "Query Group", "Preview"], [2200, 1200, 1600, 5034],
                               erows, {"Description": 3000})
        h3(doc, "Full M / Power Query code")
        for t in detailed:
            for p in t.get("partitions", []):
                mc = p.get("m_expression", "")
                cd = p.get("calculated_dax", "")
                if mc:
                    _h4 = h4(doc, f"[Table]  {t['name']}  ({p.get('mode', '?')})")
                    _h4.paragraph_format.keep_with_next = True
                    code_block(doc, mc)
                elif cd:
                    _h4 = h4(doc, f"[Table]  {t['name']}  (calculated)")
                    _h4.paragraph_format.keep_with_next = True
                    code_block(doc, cd)
                elif p.get("native_query"):
                    h4(doc, f"[Table]  {t['name']}  (native query)").paragraph_format.keep_with_next = True
                    code_block(doc, p["native_query"])
                _code_part(doc, f"{t['name']}: the data that DirectQuery covers", p.get("data_coverage"))
        for e in exprs:
            if e.get("expression"):
                _h4 = h4(doc, f"[Expression]  {e['name']}  ({e.get('result_type', '?')})")
                _h4.paragraph_format.keep_with_next = True
                code_block(doc, e["expression"])
        _render_incremental_refresh(doc, tables)
    else:
        with_code = sum(bool(p.get("m_expression") or p.get("calculated_dax") or p.get("native_query"))
                        for t in detailed for p in t.get("partitions", []))
        callout(doc, f"Full M code for {len(exprs)} expressions and {with_code} partitions available in Full mode.")
    page_break(doc)

    h2(doc, "3.3 Measures and calculations")
    all_m = [{**m, "table": t.get("name") or "?"} for t in tables for m in t.get("measures", [])]
    _render_measure_table(doc, all_m, mode)
    if mode == "full":
        h3(doc, "Full DAX code")
        _render_measure_code(doc, all_m)
    else:
        callout(doc, f"Full DAX for all {len(all_m)} measures available in Full mode.")
    _render_report_calculations(doc, rpt, mode)
    page_break(doc)

    # 3.3.1 User-defined DAX functions
    functions = sm.get("functions", [])
    _render_user_defined_functions(doc, functions, mode)

    h2(doc, "3.4 Report structure")
    pgrows: list[typing.Any] = []
    for pg in pages:
        vts = pg.get("visual_type_summary", {})
        tot = pg.get("visual_count", len(pg.get("visuals", [])))
        # Slicers are counted once, in their own column; Decorative is what is left after both.
        dv = sum(v for k, v in vts.items() if k not in _SLICER_VTS and k not in _DECO_VTS)
        sl = sum(v for k, v in vts.items() if k in _SLICER_VTS)
        pgrows.append(
            [pg.get("display_name", "?"), pg.get("type", "Standard"), str(tot), str(dv), str(sl), str(tot - dv - sl),
             "; ".join(_page_notes(pg))]
        )
    _table_with_extras(doc, ["Page", "Page Type", "Total Visuals", "Data Visuals", "Slicers", "Decorative"],
                       [2400, 1400, 800, 800, 1000, 1000], pgrows, {"Notes": 3200})
    if rpt.get("report_filters"):
        h3(doc, "Filters on all pages").paragraph_format.keep_with_next = True
        _render_filter_table(doc, _filter_rows(rpt["report_filters"]))

    # Build lookup maps for action resolution
    pages_map = {pg.get("id", ""): pg.get("display_name", pg.get("id", "")) for pg in pages}
    bookmarks_map = {bm.get("id", ""): bm.get("display_name", bm.get("id", "")) for bm in rpt.get("bookmarks", [])}
    visuals_map: dict[typing.Any, typing.Any] = {}
    for pg in pages:
        p_name = pg.get("display_name", pg.get("id", ""))
        p_id = pg.get("id", "")
        for vis in pg.get("visuals", []):
            v_id = vis.get("id", "")
            if v_id:
                visuals_map[v_id] = {
                    "visual_type": vis.get("visual_type", "?"),
                    "button_text": vis.get("button_text", ""),
                    "page_name": p_name,
                    "page_id": p_id,
                }

    # The row pipeline is intentionally staged so that page-break decisions are
    # made before the heading of each block is rendered, not after.
    _page_h = usable_page_height_in(doc)
    _y = 0.0  # cursor: estimated inches consumed on the current page

    _prev_compact = False
    _COMPACT_VC = 4

    def _is_compact(pg: typing.Any) -> typing.Any:
        return pg.get("visual_count", len(pg.get("visuals", []))) <= _COMPACT_VC or (
            pg.get("type", "") or ""
        ).lower() in ("tooltip",)

    for pg_idx, pg in enumerate(pages):
        is_compact = _is_compact(pg)
        pg_type = pg.get("type", "Standard")
        pg_name = pg.get("display_name", "Page")
        pg_label = (
            f"Report page \u2014 {pg_name}{(' [' + pg_type + ']') if pg_type and pg_type.lower() != 'standard' else ''}"
        )
        visuals = pg.get("visuals", [])
        slicers = [v for v in visuals if v.get("visual_type", "") in _SLICER_VTS]
        dvis = [
            v
            for v in visuals
            if v.get("visual_type", "") not in _SLICER_VTS and v.get("visual_type", "") not in _DECO_VTS
        ]

        # --- PAGE BREAK DECISION (before heading is rendered) ---
        # We decide the page break before rendering the heading because compact
        # blocks such as wireframes and small tables should stay with their
        # heading whenever they fit on one page.
        # Dry-run gives exact canvas height using the real layout geometry —
        # a rough estimate would be too inaccurate for tall wireframes with
        # table rows (1.2–3.5") or multi-zone layouts.
        wf_exact_emu = insert_page_layout(doc, pg, 0, dry_run=True)
        block_h = estimate_wireframe_block_h(wf_exact_emu)

        if should_page_break(_page_h - _y, block_h, _page_h):
            # Block fits on a page but not in the remaining space: break first.
            page_break(doc)
            _y = 0.0
            _prev_compact = is_compact
        elif not is_compact:
            page_break(doc)
            _y = 0.0
            _prev_compact = False
        elif not _prev_compact or pg_idx == 0:
            page_break(doc)
            _y = 0.0
            _prev_compact = True
        else:
            p_div = doc.add_paragraph()
            p_div.paragraph_format.space_before = Pt(10)
            p_div.paragraph_format.space_after = Pt(0)
            _run(p_div, "\u2500" * 60, size=7, color=C.BLIGHT)
            _prev_compact = True
            _y += 0.10

        # --- RENDER REPORT-PAGE SECTION ---
        # keep_with_next chains h3 → h4 → wireframe so Word doesn't orphan
        # the headings if the diagram still doesn't fit after the break.
        p_h3 = h3(doc, pg_label)
        p_h3.paragraph_format.keep_with_next = True
        _y += _H3_IN

        if notes := _page_notes(pg):
            line = body(doc, " \u00b7 ".join(notes) + ".")
            line.paragraph_format.keep_with_next = True
            _y += _BODY_IN

        # The wireframe height is dynamic, so the cursor is updated with the
        # actual rendered height returned by insert_page_layout().
        p_h4 = h4(doc, "Wireframe")
        p_h4.paragraph_format.keep_with_next = True
        _y += _H4_IN
        actual_wf_h = insert_page_layout(doc, pg, next_figure())
        _y += actual_wf_h / 914400 + _BLOCK_BUFFER_IN

        if page_filters := _filter_rows(pg.get("filters")):
            tbl_h = estimate_table_block_h(len(page_filters), compact=True, has_heading=True)
            if should_page_break(_page_h - _y, tbl_h, _page_h):
                page_break(doc)
                _y = 0.0
            h4(doc, "Page filters").paragraph_format.keep_with_next = True
            _render_filter_table(doc, page_filters)
            _y += tbl_h

        if slicers:
            frows: list[typing.Any] = []
            for s in slicers:
                notes = [s.get("slicer_mode") or "\u2014"]
                if s.get("sync_group"):
                    notes.append("synced between pages")
                if s.get("is_hidden"):
                    notes.append("hidden")
                labels = ", ".join(f.get("label") or "?" for f in s.get("fields") or [])
                frows.append([labels or "\u2014", ", ".join(notes), s.get("title"),
                              _visual_details(s) if mode == "full" else ""])
            # Small tables should stay with their heading when they fit on one page.
            tbl_h = estimate_table_block_h(_n_lines(frows), compact=True, has_heading=True)
            if should_page_break(_page_h - _y, tbl_h, _page_h):
                page_break(doc)
                _y = 0.0
            p_h4_f = h4(doc, "Slicers")
            p_h4_f.paragraph_format.keep_with_next = True
            _table_with_extras(doc, ["Slicer Field", "Slicer Type"], [3400, 2400], frows,
                               {"Title": 1800, "Filters and more": 2434})
            _y += tbl_h

        if dvis:
            dvr = [[_visual_name(v) + (" (hidden)" if v.get("is_hidden") else ""), _fields(v, mode),
                    _visual_details(v) if mode == "full" else "", (v.get("id") or "")[:12] if mode == "full" else ""]
                   for v in dvis]
            tbl_h = estimate_table_block_h(_n_lines(dvr), compact=True, has_heading=True)
            if should_page_break(_page_h - _y, tbl_h, _page_h):
                page_break(doc)
                _y = 0.0
            p_h4_d = h4(doc, "Data Visuals")
            p_h4_d.paragraph_format.keep_with_next = True
            _table_with_extras(doc, ["Visual", "Fields"], [2500, 3900], dvr,
                               {"Filters, sorting and more": 2500, "Visual ID": 1134})
            _y += tbl_h

        others = [[_visual_name(v), details] for v in visuals if v not in slicers and v not in dvis
                  and (details := _visual_details(v, with_group=False))]
        if others and mode == "full":
            tbl_h = estimate_table_block_h(_n_lines(others), compact=True, has_heading=True)
            if should_page_break(_page_h - _y, tbl_h, _page_h):
                page_break(doc)
                _y = 0.0
            h4(doc, "Other visuals").paragraph_format.keep_with_next = True
            data_table(doc, ["Visual", "Filters and more"], others, [3000, 7034], compact=True)
            _y += tbl_h

        vi = pg.get("visual_interactions", [])
        if vi:
            vs: dict[typing.Any, typing.Any] = {}
            for r in vi:
                vs[r.get("type", "?")] = vs.get(r.get("type", "?"), 0) + 1
            callout(
                doc,
                f"Interaction overrides: {', '.join(f'{k}: {v}' for k, v in vs.items())}."
                + (" Detail in Full mode." if mode != "full" else ""),
            )
            if mode == "full":
                tm = {v.get("id", ""): v.get("visual_type", "?") for v in visuals}
                data_table(
                    doc,
                    ["Source", "Target", "Rule"],
                    [
                        [
                            f"{tm.get(r.get('source', ''), '?')} ({r.get('source', '')[:8]})",
                            f"{tm.get(r.get('target', ''), '?')} ({r.get('target', '')[:8]})",
                            r.get("type", "?"),
                        ]
                        for r in vi
                    ],
                    [3500, 3500, 3034],
                )
        # Render visual actions / navigation links
        _render_visual_actions(doc, visuals, pages_map, bookmarks_map, mode)

    # Bookmarks section (report-scoped, after all pages)
    bookmarks = rpt.get("bookmarks", [])
    if bookmarks:
        page_break(doc)
        _render_bookmarks_section(doc, bookmarks, mode, pages_map, visuals_map)

    # Custom visuals section (report-scoped)
    custom_visuals = rpt.get("public_custom_visuals", [])
    if custom_visuals:
        page_break(doc)
        _render_custom_visuals_section(doc, custom_visuals)

    # Data Functions section (report-scoped)
    data_functions = _collect_data_functions(pages)
    if data_functions:
        page_break(doc)
        _render_data_functions_section(doc, data_functions, mode)

    page_break(doc)
    # 3.5 Model security (RLS) — dynamic rendering based on extracted roles
    roles = sm.get("roles", [])
    role_count = sm.get("role_count", len(roles))
    if roles:
        h2(doc, "3.5 Data security")
        filtering = sum(bool(r.get("table_permissions")) for r in roles)
        hiding = sum(bool(r.get("hidden_objects")) for r in roles)
        bullet_item(doc, f"{role_count} role(s): {filtering} with row filters (Row Level Security), "
                         f"{hiding} hiding tables or columns (Object Level Security)")

        personal_name_roles = [r.get("name") for r in roles if r.get("looks_like_personal_name") and r.get("name")]
        if personal_name_roles:
            callout(
                doc,
                f"[Warning: Roles appear to be personal names rather than functional roles: {', '.join(personal_name_roles)}. Consider using functional role names like 'Manager', 'Admin' for better maintainability.]",
                kind="warn",
            )

        rows: list[typing.Any] = []
        for role in roles:
            filtered = [str(f["table"]) for f in role.get("table_permissions") or []]
            scope = [f"Rows filtered in {len(filtered)} table(s): {', '.join(filtered)}"] if filtered else []
            if hidden := _hidden_names(role):
                scope.append(f"Hides {', '.join(hidden)}")
            if role.get("member_count"):
                scope.append(f"{role['member_count']} member(s) named in the model")
            if not (filtered or hidden):
                scope.insert(0, "All data (no row filters, nothing hidden)")
            name = f"{role.get('name') or '?'}{' ⚠️' if role.get('looks_like_personal_name') else ''}"
            rows.append([name, role.get("model_permission") or "read", "\n".join(scope), role.get("description")])
        _table_with_extras(doc, ["Role Name", "Permission", "What it sees"], [2400, 1100, 4934], rows,
                           {"Description": 2600})
        if mode == "full":
            _render_rls_details(doc, roles)
    else:
        h2(doc, "3.5 Data security")
        body(doc, "No RLS roles were detected in the local semantic model. Effective workspace access and any external row/object security require separate confirmation.")

    page_break(doc)
    h2(doc, "3.6 Technical observations")
    unknown = {**(sm.get("unknown_items") or {}), **(rpt.get("unknown_items") or {})}
    if unknown:
        callout(doc, "This project also contains items that this version of PBIP Documenter does not describe: "
                + ", ".join(f"{name} ({count})" for name, count in unknown.items()) + ".", kind="warn")
    obs_list = generate_observations(sm, rpt)
    obs_list.extend(_naming_convention_observations(sm))
    limit = len(obs_list) if mode == "full" else min(12, len(obs_list))
    _OBS_CARD_COUNTER[0] = 0
    cats: dict[typing.Any, typing.Any] = {}
    for title, detail, accent, cat in obs_list[:limit]:
        cats.setdefault(cat, []).append((title, detail, accent))
    cat_colors: dict[typing.Any, typing.Any] = {
        "Risks": C.RUBINE,
        "Warnings": C.MARIGOLD,
        "Info": C.SKY,
        "Good Practices": C.EVERGREEN,
    }
    for cat_name, items in cats.items():
        p_obs_h3 = h3(doc, cat_name)
        p_obs_h3.paragraph_format.keep_with_next = True
        for title, detail, _ in items:
            obs_card(doc, title, detail, cat_colors.get(cat_name, C.SKY))
        doc.add_paragraph()

    if mode == "default":
        h2(doc, "3.7 Optional appendix on request")
        for item in [
            "Detailed table/column inventory",
            "Full DAX export",
            "Full M scripts",
            "Relationship list",
            "Visual inventory by page",
        ]:
            bullet_item(doc, item)
    queries = sm.get("dax_queries") or []
    if queries and mode == "full":
        h2(doc, "3.7 Saved DAX queries")
        for query in queries:
            h4(doc, f"[DAX query]  {query['name']}").paragraph_format.keep_with_next = True
            code_block(doc, query["expression"] or "\u2014 empty \u2014")
    elif queries:
        h3(doc, "Saved DAX queries").paragraph_format.keep_with_next = True
        body(doc, ", ".join(query["name"] for query in queries) + ". Full mode shows them.")
    page_break(doc)

    h1(doc, "4. Handover and support")
    h2(doc, "4.1 Support contacts")
    prop_table(
        doc,
        [
            ("Business Owner", "[To be confirmed]"),
            ("Technical Owner", "[To be confirmed]"),
            ("Support Queue", "[To be confirmed]"),
        ],
    )

    h2(doc, "4.2 Typical support scenarios")
    suggested(doc, "Top scenarios below generated from PBIP analysis. Confirm, modify, or add.")
    dc = _detect_connectors(exprs, tables)
    fns = {fn for fn, _, _ in dc}
    cats_set = {cat for _, _, cat in dc}
    srcs = set(sm.get("data_sources", []))
    SCENARIOS: list[typing.Any] = [
        (
            "SharePoint" in cats_set or any("sharepoint" in s.lower() for s in srcs),
            [
                [
                    "Refresh failure (SharePoint)",
                    "Source list/library schema changed",
                    "Compare SharePoint schema against Power Query column references; update affected queries",
                ],
                [
                    "Missing or incomplete data",
                    "SharePoint list view threshold exceeded (>5,000 items)",
                    "Check list item count; use API pagination or filtered queries if over threshold",
                ],
            ],
        ),
        (
            "SharePoint.Files" in fns,
            [
                [
                    "SharePoint file not found",
                    "Mapping or parameter file moved, renamed, or permissions changed",
                    "Verify file path in Power Query; check SharePoint library permissions",
                ],
            ],
        ),
        (
            any(fn in fns for fn in ("Excel.Workbook", "Excel.CurrentWorkbook"))
            or any("xlsx" in str(e.get("expression", "")).lower() for e in exprs),
            [
                [
                    "Mapping file error",
                    "Excel file moved, renamed, or column structure changed",
                    "Verify file exists at expected path with correct column names",
                ],
                [
                    "New dimension values show as unmatched",
                    "New codes/IDs not yet added to mapping file",
                    "Business user adds new rows to mapping Excel file; refresh dataset",
                ],
            ],
        ),
        (
            any(fn in fns for fn in ("Sql.Database", "Sql.Databases", "AzureSQL.Database")),
            [
                [
                    "Refresh timeout (SQL)",
                    "Source query performance degraded or database maintenance window",
                    "Check SQL query execution time; coordinate with DBA",
                ],
                [
                    "Credential expiry (SQL)",
                    "Service account password rotated without updating gateway",
                    "Re-enter SQL credentials in Power BI service",
                ],
            ],
        ),
        (
            "Snowflake.Databases" in fns,
            [
                [
                    "Snowflake refresh failure",
                    "Virtual warehouse suspended or role permissions changed",
                    "Check warehouse status; verify role grants; whitelist gateway IP",
                ],
                [
                    "Snowflake query timeout",
                    "Complex query hitting credit limits or cold cache",
                    "Review query complexity; consider result caching or materialised views",
                ],
            ],
        ),
        (
            any("Databricks" in fn for fn in fns),
            [
                [
                    "Databricks cluster not running",
                    "Auto-terminating cluster shut down before scheduled refresh",
                    "Set cluster to always-on or schedule warm-up job before refresh window",
                ],
                [
                    "Databricks schema drift",
                    "Delta table schema evolved without updating Power Query",
                    "Re-run Power Query schema detection; update column references",
                ],
            ],
        ),
        (
            "OData.Feed" in fns,
            [
                [
                    "OData feed change",
                    "Service endpoint URL changed or API version deprecated",
                    "Update OData URL; check service changelog for breaking changes",
                ]
            ],
        ),
        (
            "Web.Contents" in fns,
            [
                [
                    "REST API failure",
                    "API key expired, rate limit hit, or endpoint URL changed",
                    "Refresh API credentials; check rate-limit headers; verify endpoint URL",
                ]
            ],
        ),
        (
            "Oracle.Database" in fns,
            [
                [
                    "Oracle gateway error",
                    "On-premises data gateway driver mismatch or Oracle client not installed",
                    "Verify Oracle ODAC client version on gateway machine",
                ]
            ],
        ),
        (
            any(fn in fns for fn in ("SapHana.Database", "SapBusinessWarehouse.Cubes")),
            [
                [
                    "SAP connection failure",
                    "SAP logon tickets expired or network route blocked",
                    "Re-authenticate SAP credentials; verify RFC/BAPI network path",
                ]
            ],
        ),
        (
            "PowerBI.Datasets" in fns,
            [
                [
                    "Composite model out of sync",
                    "Source Power BI dataset refreshed at a different cadence",
                    "Align refresh schedules; check dataset endorsement status",
                ]
            ],
        ),
    ]
    scenarios = [row for cond, rows in SCENARIOS if cond for row in rows]
    scenarios += [
        [
            "Stale data after expected refresh",
            "Scheduled refresh failed silently or credentials expired",
            "Check refresh history; re-enter credentials if expired",
        ],
        [
            "Access request for new user",
            "User needs access to workspace or published app",
            "Add user to Entra ID security group or app audience",
        ],
        [
            "Visual not filtering as expected",
            "Cross-filter interaction rules or report-level filters blocking",
            "Check visual interaction settings; review page and report filters",
        ],
        [
            "Performance degradation",
            "Model size growth, complex DAX, or gateway contention",
            "Monitor model size; review DAX performance; check gateway health",
        ],
    ]
    if rpt.get("dataset_mode", "Import") == "Import":
        scenarios.append(
            [
                "Data shows as of wrong date",
                "Report shows last-refresh timestamp, user expects real-time",
                "Educate user on Import mode refresh schedule",
            ]
        )
    data_table(doc, ["Scenario", "Likely Cause", "Resolution"], scenarios, [2200, 3800, 4034], compact=True)
    h3(doc, "Organisation-specific support scenarios")
    suggested(doc, SUPPORT_CUSTOM_DEFAULT.removeprefix("[SUGGESTED] "))

    h2(doc, "4.3 Manual maintenance activities")
    suggested_bullet(doc, "Update region mapping file when new company codes are added")
    suggested_bullet(doc, "Provision workspace/app access for new users via Entra ID groups")
    h2(doc, "4.4 Related evidence and documents")
    placeholder(doc, "Testing evidence")
    placeholder(doc, "Release notes / change record")
    placeholder(doc, "Access document")

    h1(doc, "5. Revision history")
    data_table(
        doc,
        ["Version", "Date", "Author", "Change"],
        continuity.history(),
        [1200, 1800, 2500, 4534],
        compact=True,
    )

    match_column_grid(doc)  # before the owner's own tables are carried in: those keep their layout
    continuity.finish(doc)
    if template_path:  # the header repeats the IDs, so it must follow the carried-forward owner value
        _set_header_ids(doc, continuity.field_text(doc, "doc.id"), continuity.field_text(doc, "doc.cmdb_id"))
    _remove_unnecessary_breaks(doc)
    bookmark_navigation_targets(doc)
    rebuild_contents(doc)
    return doc
