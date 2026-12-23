"""Data lineage diagram generation."""

import math
import re
import typing
from collections.abc import Collection, Container

from pbip_documenter.analysis.connectors import _scan_all_sources
from pbip_documenter.analysis.registries import table_role
from pbip_documenter.config import _LINEAGE_MAX_ROWS, C
from pbip_documenter.docx_render.diagrams import (
    _diagram_legend,
    _dml_connector,
    _dml_header_label,
    _dml_shape,
    _emu,
    _insert_diagram,
)
from pbip_documenter.docx_render.typography import body, page_break

# A comment, a quoted identifier, text, a [Column] access, or a plain identifier: only identifiers can name a query.
_M_TOKEN = re.compile(
    r'''//[^\n]*|/\*.*?\*/|\#"((?:[^"]|"")*)"|"(?:[^"]|"")*"|\[[^\[\]"=,{}]*\]|([^\W\d][\w.]*)''', re.DOTALL)
_M_ASSIGNS = re.compile(r"\s*=(?!>)")


def _references(code: str, queries: Container[str]) -> set[str]:
    """The queries an M expression uses. A step of the expression's own that has a query's name hides that query."""
    used: set[str] = set()
    own: set[str] = set()
    for token in _M_TOKEN.finditer(code):
        name = token.group(2) if token.group(1) is None else token.group(1).replace('""', '"')
        if name is not None and name in queries:
            (own if _M_ASSIGNS.match(code, token.end()) else used).add(name)
    return used - own


def _lineage_links(
    expressions: list[dict[str, typing.Any]],
    tables: list[dict[str, typing.Any]],
    staging: list[str],
    sources: dict[str, set[str]],
) -> list[tuple[str, str]]:
    """(from, to) for every source or query that feeds a staging query or a table, as the M code states it.

    Functions and parameters are not in the diagram, so what they use counts as used by whoever calls them.
    """
    code = {str(e.get("name") or ""): str(e.get("expression") or "") for e in expressions}
    loaded = [str(t.get("name") or "?") for t in tables]
    for name, table in zip(loaded, tables, strict=True):
        code[name] = "\n".join(str(p.get("m_expression") or "") for p in table.get("partitions") or [])
    uses = {name: _references(text, code) for name, text in code.items()}
    shown = {*staging, *loaded}
    links: list[tuple[str, str]] = []
    for name in [*staging, *loaded]:
        feeding: set[str] = set()
        through, pending = {name}, [name]
        while pending:
            for used in uses[pending.pop()] - through:
                if used in shown:
                    feeding.add(used)
                else:
                    through.add(used)
                    pending.append(used)
        links += [(label, name) for label, users in sources.items() if users & through]
        links += [(query, name) for query in sorted(feeding)]
    return links


def _lineage_one_slice(
    doc: typing.Any,
    src_slice: typing.Any,
    stg_slice: typing.Any,
    tbl_slice: typing.Any,
    caption: typing.Any,
    part_label: typing.Any = None,
    links: Collection[tuple[str, str]] = (),
    tbl_pg_map: typing.Any = None,
) -> set[tuple[str, str]]:
    """Draw one figure and return the links it shows: those between neighbouring columns."""
    drawn: set[tuple[str, str]] = set()
    E = _emu
    LW = E(6.5)
    BADGE_W = E(0.55)
    row_h = E(0.34)
    row_gap = E(0.07)
    hdr_h = E(0.22)
    banner_h = (E(0.20) + E(0.05)) if part_label else 0
    y_start = banner_h + hdr_h + E(0.08)
    PIPE: list[typing.Any] = [
        ("Data Sources", C.RUBINE, src_slice),
        ("Staging Queries", C.MARIGOLD, stg_slice),
        ("Loaded Tables", C.PACIFIC, tbl_slice),
    ]
    active = [(lbl, clr, data) for lbl, clr, data in PIPE if data]
    if not active:
        return drawn
    n_cols = len(active)
    col_gap = E(0.28)
    pipe_w = LW - BADGE_W - E(0.12)
    col_bw = (pipe_w - (n_cols - 1) * col_gap) // n_cols
    col_x = [i * (col_bw + col_gap) for i in range(n_cols)]
    badge_x = pipe_w + E(0.12)
    max_rows = max(len(d) for _, _, d in active)
    LH = y_start + max_rows * (row_h + row_gap) + E(0.1)
    shapes: list[typing.Any] = []
    if part_label:
        shapes.append(_dml_header_label(0, 0, LW, E(0.20), part_label, C.DGRAY))
    for i, (lbl, clr, _) in enumerate(active):
        title_color = C.CHARCOAL if clr == C.MARIGOLD else clr  # yellow text on white is unreadable
        shapes.append(_dml_header_label(col_x[i], banner_h, col_bw, hdr_h, lbl, title_color))
    shapes.append(_dml_header_label(badge_x, banner_h, BADGE_W, hdr_h, "# Pages", C.DGRAY))
    col_pts: list[typing.Any] = []
    col_lbls: list[typing.Any] = []
    for ci, (lbl, color, data) in enumerate(active):
        pts: list[typing.Any] = []
        lbls: list[typing.Any] = []
        for ri, item in enumerate(data):
            y = y_start + ri * (row_h + row_gap)
            if lbl == "Data Sources":
                text = item
                lines = [{"text": text[:24], "sz": 16, "bold": True}]
                bc = color
            elif lbl == "Staging Queries":
                text = item
                lines = [{"text": item[:24], "sz": 14, "bold": True, "color": C.CHARCOAL}]
                bc = color
            else:
                t, tc = item
                text = t.get("name") or "?"
                lines = [{"text": text[:24], "sz": 14, "bold": True}]
                bc = tc
                pg_count = len(tbl_pg_map.get(text, set())) if tbl_pg_map else 0
                bf = "DDDDDD" if not pg_count else C.SKY
                bcol = "AAAAAA" if not pg_count else C.WHITE
                shapes.append(
                    _dml_shape(
                        badge_x,
                        y,
                        BADGE_W,
                        row_h,
                        bf,
                        [{"text": str(pg_count) if pg_count else "\u2014", "sz": 16, "bold": True, "color": bcol}],
                        lIns="18000",
                        rIns="18000",
                        tIns="9000",
                        bIns="9000",
                        anchor="ctr",
                    )
                )
            shapes.append(_dml_shape(col_x[ci], y, col_bw, row_h, bc, lines))
            pts.append((col_x[ci] + col_bw, y + row_h // 2))
            lbls.append(text)
        col_pts.append(pts)
        col_lbls.append(lbls)
    ag = E(0.03)
    for ci in range(n_cols - 1):
        lpts = col_pts[ci]
        llbls = col_lbls[ci]
        rpts = col_pts[ci + 1]
        rlbls = col_lbls[ci + 1]
        rx_start = col_x[ci + 1]
        for left, (lx, ly) in zip(llbls, lpts, strict=True):
            for right, (_, ry) in zip(rlbls, rpts, strict=True):
                if (left, right) in links:
                    shapes.append(_dml_connector(lx + ag, ly, rx_start - ag, ry))
                    drawn.add((left, right))
    _insert_diagram(doc, shapes, LW, LH, caption)
    return drawn


def insert_lineage_diagram(doc: typing.Any, summary: typing.Any) -> typing.Any:
    sm = summary.get("semantic_model") or {}
    rpt = summary.get("report") or {}
    tables = sm.get("tables", [])
    pages = rpt.get("pages", [])
    all_sources_data = _scan_all_sources(sm.get("expressions", []), tables)
    src_label_map: dict[str, set[str]] = {}
    for s in all_sources_data:
        lbl = s["label"]
        srv = s["server"]
        if srv and srv != "(auto-detect)":
            if "fabric.microsoft.com" in srv:
                hint = "Fabric"
            elif "snowflakecomputing.com" in srv:
                hint = srv.split(".")[0][:10]
            elif "powerplatform" in srv.lower() or "dataflow" in srv.lower():
                hint = ""
            else:
                hint = srv.split(".")[0][:10]
            if hint:
                lbl = f"{lbl} ({hint})"
        display = lbl[:28]
        src_label_map.setdefault(display, set()).update(n.split(":", 1)[1] for n in s["table_names"])
    src_labels = list(src_label_map.keys())
    staging = [e["name"] for e in sm.get("expressions", []) if e.get("result_type") == "Table"]
    facts = [t for t in tables if table_role(t.get("name") or "") == "Fact"]
    dims = [t for t in tables if table_role(t.get("name") or "") == "Dimension"]
    others = [t for t in tables if t not in facts and t not in dims]
    all_t = [(t, C.PACIFIC) for t in facts] + [(t, C.EVERGREEN) for t in dims] + [(t, C.TEAL) for t in others]
    tbl_pg_map: dict[typing.Any, typing.Any] = {}
    for pg in pages:
        for v in pg.get("visuals", []):
            for f in v.get("fields", []):
                ent = f.get("entity", "")
                if ent and ent != ".":
                    tbl_pg_map.setdefault(ent, set()).add(pg.get("display_name", "?"))
    links = _lineage_links(sm.get("expressions", []), tables, staging, src_label_map)
    drawn: set[tuple[str, str]] = set()
    max_rows = max(len(src_labels), len(staging) or 1, len(all_t), 1)
    if max_rows <= _LINEAGE_MAX_ROWS:
        drawn |= _lineage_one_slice(
            doc,
            src_labels,
            staging,
            all_t,
            caption="Figure 1 \u2014 Data lineage: source systems to loaded tables",
            links=set(links),
            tbl_pg_map=tbl_pg_map,
        )
    else:
        n = math.ceil(max_rows / _LINEAGE_MAX_ROWS)
        slices = [
            (
                src_labels[i * _LINEAGE_MAX_ROWS : (i + 1) * _LINEAGE_MAX_ROWS],
                staging[i * _LINEAGE_MAX_ROWS : (i + 1) * _LINEAGE_MAX_ROWS],
                all_t[i * _LINEAGE_MAX_ROWS : (i + 1) * _LINEAGE_MAX_ROWS],
            )
            for i in range(n)
        ]
        slices = [s for s in slices if any(s)]
        for si, (ss, st, stbl) in enumerate(slices):
            tn = ", ".join((t.get("name") or "?") for t, _ in stbl[:3])
            if len(stbl) > 3:
                tn += f" ... +{len(stbl) - 3}"
            cap = f"Figure 1.{si + 1} \u2014 Data lineage part {si + 1}/{len(slices)}"
            if stbl:
                cap += f" | tables: {tn}"
            drawn |= _lineage_one_slice(
                doc,
                ss,
                st,
                stbl,
                caption=cap,
                part_label=f"Lineage diagram \u2014 part {si + 1} / {len(slices)}",
                links=set(links),
                tbl_pg_map=tbl_pg_map,
            )
            if si < len(slices) - 1:
                page_break(doc)
    _diagram_legend(
        doc,
        [
            ("\u25a0 Sources", C.RUBINE),
            ("\u25a0 Staging", C.MARIGOLD),
            ("\u25a0 Facts", C.PACIFIC),
            ("\u25a0 Dims", C.EVERGREEN),
            ("\u25a0 Utility", C.TEAL),
            ("\u25a0 # Pages", C.SKY),
        ],
    )
    rest: dict[str, list[str]] = {}
    for left, right in links:
        if (left, right) not in drawn:
            rest.setdefault(left, []).append(right)
    if rest:  # links that skip the staging column, stay within a column, or cross two parts of a split figure
        body(doc, "Further links: " + "; ".join(f"{left} \u2192 {', '.join(names)}" for left, names in rest.items()) + ".")
