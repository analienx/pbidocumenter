"""Data lineage: which source or query feeds which staging query and table.

`plan_lineage` decides what is drawn and `lineage_geometry` where; both are pure functions.
"""

import re
import typing
from collections.abc import Container

from pbip_documenter.analysis.connectors import _scan_all_sources
from pbip_documenter.analysis.schema import BOX_H, GAP_H, ROLE_LABEL, TALL_H, _wrap, table_kinds
from pbip_documenter.config import _LINEAGE_MAX_LISTED, _LINEAGE_MAX_PARTS, _LINEAGE_MAX_ROWS, CW, C
from pbip_documenter.docx_render.diagrams import (
    TINT,
    _diagram_legend,
    _dml_connector,
    _dml_header_label,
    _dml_shape,
    _emu,
    _insert_diagram,
    next_figure,
)
from pbip_documenter.docx_render.tables import data_table
from pbip_documenter.docx_render.typography import body
from pbip_documenter.ui import plural

HEADER_H = 0.3  # inches, above the boxes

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


def table_pages(report: typing.Any) -> dict[str, set[str]]:
    """Table name -> the report pages with a visual that uses it."""
    used: dict[str, set[str]] = {}
    for page in report.get("pages") or []:
        for visual in page.get("visuals") or []:
            for f in visual.get("fields") or []:
                if f.get("entity") and f["entity"] != ".":
                    used.setdefault(f["entity"], set()).add(page.get("display_name", "?"))
    return used


def plan_lineage(
    links: list[tuple[str, str]], sources: list[str], staging: list[str], tables: list[str]
) -> dict[str, typing.Any]:
    """``figures`` with their columns of names, ``lists`` for what would take too many figures, and what is said in
    words: ``rest`` (links), ``unused`` (queries) and ``unfed`` (tables).

    Tables that come through staging queries and tables that load straight from a source are separate figures, so
    that no line has to pass behind a column. Each figure repeats the sources and queries its own tables need.
    """
    feeds: dict[str, list[str]] = {}
    for left, right in links:
        feeds.setdefault(right, []).append(left)
    rank = {name: i for i, name in enumerate([*sources, *staging, *tables])}
    queries = set(staging)

    def feeding(names: list[str], among: Container[str] = rank) -> list[str]:
        """What feeds these, each as near as possible to the height of what it feeds."""
        rows: dict[str, list[int]] = {}
        for row, name in enumerate(names):
            for left in feeds.get(name, []):
                if left in among:
                    rows.setdefault(left, []).append(row)
        return sorted(rows, key=lambda n: (sum(rows[n]) / len(rows[n]), rank[n]))

    def columns(chunk: list[str], staged: bool) -> list[list[str]]:
        near = feeding(chunk, queries) if staged else feeding(chunk)
        return [c for c in (feeding(near) if staged else [], near, chunk) if c]

    figures: list[dict[str, typing.Any]] = []
    lists: list[dict[str, typing.Any]] = []
    drawn: set[tuple[str, str]] = set()
    for staged in (True, False):
        group = [t for t in tables if t in feeds and any(f in queries for f in feeds[t]) == staged]
        # Tables with the same origin stand together, which keeps lines from crossing.
        origin = {t: [rank[c[0]] for c in columns([t], staged)] for t in group}
        chunks: list[list[str]] = []
        for name in sorted(group, key=lambda t: origin[t]):
            if chunks and all(len(c) <= _LINEAGE_MAX_ROWS for c in columns([*chunks[-1], name], staged)):
                chunks[-1].append(name)
            else:
                chunks.append([name])
        if len(chunks) > _LINEAGE_MAX_PARTS:
            near = feeding(group, queries) if staged else feeding(group)
            lists.append({"staged": staged, "rows": [
                (n, feeds.get(n, []) if staged else [], [t for t in group if n in feeds[t]]) for n in near]})
            drawn |= {(n, t) for n, _, loads in lists[-1]["rows"] for t in loads}
            drawn |= {(f, n) for n, fed_by, _ in lists[-1]["rows"] for f in fed_by}
            continue
        for part, chunk in enumerate(chunks, 1):
            cols = [c[:_LINEAGE_MAX_ROWS] for c in columns(chunk, staged)]
            shown = [(left, right) for left, right in links
                     if any(left in a and right in b for a, b in zip(cols, cols[1:], strict=False))]
            figures.append({"staged": staged, "part": part, "parts": len(chunks), "columns": cols, "links": shown})

    reached: set[str] = set()
    pending = list(tables)
    while pending:
        for left in feeds.get(pending.pop(), []):
            if left not in reached:
                reached.add(left)
                pending.append(left)
    unused = [q for q in staging if q not in reached]
    drawn |= {link for figure in figures for link in figure["links"]}
    return {"figures": figures, "lists": lists, "unused": unused, "unfed": [t for t in tables if t not in feeds],
            "rest": [link for link in links if link not in drawn and link[1] not in unused]}


def _spread(wanted: list[float], rows: int) -> list[float]:
    """Row positions as near as possible to the wanted ones, at least one row apart and inside the figure."""
    placed: list[float] = []
    for want in wanted:
        placed.append(max(want, placed[-1] + 1 if placed else 0))
    limit = float(rows - 1)
    for i in reversed(range(len(placed))):
        placed[i] = min(placed[i], limit)
        limit = placed[i] - 1
    return placed


def lineage_geometry(figure: typing.Any) -> dict[str, typing.Any]:
    """Boxes as (x, y, width, height) in inches, one dict per column; ``elbow`` says which gaps have tidy trunks."""
    cols, links = figure["columns"], figure["links"]
    box_w, gap = (1.95, 0.525) if len(cols) == 3 else (2.7, 1.0)
    width = len(cols) * box_w + (len(cols) - 1) * gap
    letters = int(box_w * 11)
    row_h = TALL_H if any(len(_wrap(n, letters)) > 1 for c in cols for n in c) else BOX_H
    rows = max(map(len, cols))
    at = [{name: i + (rows - len(cols[-1])) / 2 for i, name in enumerate(cols[-1])}]
    elbow: list[bool] = []
    for col in reversed(cols[:-1]):
        ends = {n: [at[0][r] for left, r in links if left == n and r in at[0]] for n in col}
        at.insert(0, dict(zip(col, _spread([sum(e) / len(e) for e in ends.values()], rows), strict=True)))
        # Lines share a trunk only where no two trunks can touch: one feeder per box, and no overlapping spans.
        spans = [(min(*e, at[0][n]), max(*e, at[0][n])) for n, e in ends.items()]
        single = sum(map(len, ends.values())) == len({r for e in ends.values() for r in e})
        elbow.insert(0, single and all(a[1] < b[0] for a, b in zip(spans, spans[1:], strict=False)))
    pitch = row_h + GAP_H
    boxes = [{n: (i * (box_w + gap), HEADER_H + row * pitch, box_w, row_h) for n, row in col.items()}
             for i, col in enumerate(at)]
    return {"width": width, "height": HEADER_H + rows * pitch - GAP_H, "boxes": boxes, "elbow": elbow,
            "letters": letters}


def _render(doc: typing.Any, figure: typing.Any, pages: dict[str, set[str]]) -> None:
    number = next_figure()
    base = number * 10000
    g = lineage_geometry(figure)
    loaded = len(figure["columns"]) - 1
    ids = [{name: base + 1000 + 100 * c + i for i, name in enumerate(col)} for c, col in enumerate(g["boxes"])]
    shapes: list[typing.Any] = []
    for i, (left, right) in enumerate(figure["links"], 1):
        for c in range(loaded):
            if left not in g["boxes"][c] or right not in g["boxes"][c + 1]:
                continue
            x, y, w, h = g["boxes"][c][left]
            x2, y2, _, h2 = g["boxes"][c + 1][right]
            shapes.append(_dml_connector(
                _emu(x + w), _emu(y + h / 2), _emu(x2), _emu(y2 + h2 / 2), color="7A879B",
                route="elbow" if g["elbow"][c] else "straight", connector_id=base + 2000 + 1000 * c + i,
                start_shape_id=ids[c][left], end_shape_id=ids[c + 1][right], start_idx="3", end_idx="1",
            ))
    for c, col in enumerate(g["boxes"]):
        kinds = figure["kinds"][c]
        names = set(kinds.values())
        title = "Loaded tables" if c == loaded else "Staging queries" if names == {"staging"} else (
            "Sources" if names == {"source"} else "Sources and queries")
        x, _, w, _ = next(iter(col.values()))
        shapes.append(_dml_header_label(_emu(x), 0, _emu(w), _emu(0.22), title, C.PACIFIC))
        for name, (x, y, w, h) in col.items():
            fill, border = TINT[kinds[name]]
            text = [{"text": t, "sz": 18, "bold": True, "color": C.CHARCOAL} for t in _wrap(name, g["letters"])]
            if c == loaded and pages.get(name):
                text.append({"text": f"on {plural(len(pages[name]), 'report page')}", "sz": 15, "color": C.DGRAY})
            shapes.append(_dml_shape(_emu(x), _emu(y), _emu(w), _emu(h), fill, text, border_color=border,
                                     border_w="9525", shape_id=ids[c][name], shape_name=name))
    what = "tables loaded through staging queries" if figure["staged"] else "tables loaded straight from their source"
    part = f", part {figure['part']} of {figure['parts']}" if figure["parts"] > 1 else ""
    _insert_diagram(doc, shapes, _emu(g["width"]), _emu(g["height"]),
                    caption=f"Figure {number} \u2014 Data lineage: {what}{part}", keep_with_caption=True)


def _listed(names: list[str]) -> str:
    return ", ".join(names[:_LINEAGE_MAX_LISTED]) + (
        f" and {len(names) - _LINEAGE_MAX_LISTED} more" if len(names) > _LINEAGE_MAX_LISTED else "")


def insert_lineage_diagram(doc: typing.Any, summary: typing.Any) -> None:
    sm = summary.get("semantic_model") or {}
    tables = [t for t in sm.get("tables") or [] if t.get("name")]
    if not tables:
        return
    expressions = sm.get("expressions") or []
    sources: dict[str, set[str]] = {}
    for s in _scan_all_sources(expressions, tables):
        server = s["server"] or ""
        hint = "" if server in ("", "(auto-detect)") or "powerplatform" in server.lower() or (
            "dataflow" in server.lower()) else "Fabric" if "fabric.microsoft.com" in server else server.split(".")[0]
        label = f"{s['label']} ({hint})" if hint else s["label"]
        sources.setdefault(label, set()).update(n.split(":", 1)[1] for n in s["table_names"])
    staging = [e["name"] for e in expressions if e.get("result_type") == "Table"]
    loaded = table_kinds(sm)  # a table may have the name of a source, so the two are kept apart
    kinds = {**loaded, **dict.fromkeys(staging, "staging"), **dict.fromkeys(sources, "source")}
    order = list(ROLE_LABEL)
    names = sorted((t["name"] for t in tables), key=lambda n: (order.index(loaded[n]), n.casefold(), n))
    plan = plan_lineage(_lineage_links(expressions, tables, staging, sources), list(sources), staging, names)
    pages = table_pages(summary.get("report") or {})
    for figure in plan["figures"]:
        figure["kinds"] = [*({n: kinds[n] for n in c} for c in figure["columns"][:-1]),
                           {n: loaded[n] for n in figure["columns"][-1]}]
        _render(doc, figure, pages)
    notes = []
    if plan["figures"]:
        shown = {kind for figure in plan["figures"] for col in figure["kinds"] for kind in col.values()}
        labels = {"source": "Source", "staging": "Staging query", **ROLE_LABEL}
        _diagram_legend(doc, [(label, *TINT[kind]) for kind, label in labels.items() if kind in shown])
    for listed in plan["lists"]:
        rows = [[n, ", ".join(fed_by), ", ".join(loads)] for n, fed_by, loads in listed["rows"]]
        if listed["staged"]:
            data_table(doc, ["Staging query", "Fed by", "Loads tables"], rows, [2600, 2600, CW - 5200], compact=True,
                       repeat_header=True, title="Data lineage: tables loaded through staging queries")
        else:
            data_table(doc, ["Source", "Loads tables"], [[a, c] for a, _, c in rows], [2600, CW - 2600], compact=True,
                       repeat_header=True, title="Data lineage: tables loaded straight from their source")
        doc.add_paragraph()
    if plan["figures"] or plan["lists"]:
        if plan["unfed"]:
            notes.append(f"No source or staging query was detected for: {_listed(plan['unfed'])}.")
    else:
        notes.append("Data lineage: the Power Query code names no data source or staging query that feeds a table, "
                     "so there is no lineage to draw.")
    if plan["unused"]:
        notes.append(f"Staging queries that no table uses: {_listed(plan['unused'])}.")
    rest: dict[str, list[str]] = {}
    for left, right in plan["rest"]:
        rest.setdefault(left, []).append(right)
    if rest:
        notes.append("Further links: " + "; ".join(f"{a} \u2192 {_listed(b)}" for a, b in rest.items()) + ".")
    for note in notes:
        body(doc, note)
