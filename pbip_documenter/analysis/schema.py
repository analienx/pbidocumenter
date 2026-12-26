"""Relationship figures: an overview matrix, then one star per table that other tables filter.

Every relationship is drawn once, in the star of its "from" (many) table, with that table in the middle and the
tables that filter it in a column on either side. Lines of one side share a trunk, so they cannot cross each other or
run through a box. `plan_schema_views` decides what is drawn and `star_geometry` where; both are pure functions.
"""

from __future__ import annotations

import re
import textwrap
import typing
import unicodedata
from collections import defaultdict

from docx.enum.text import WD_ALIGN_PARAGRAPH

from pbip_documenter.config import _SCHEMA_MATRIX_COLUMNS, _SCHEMA_MATRIX_ROWS, _SCHEMA_MAX_DIAGRAMS, CW, C
from pbip_documenter.docx_render.diagrams import (
    TINT,
    _diagram_legend,
    _dml_connector,
    _dml_shape,
    _emu,
    _insert_diagram,
    next_figure,
)
from pbip_documenter.docx_render.tables import data_table
from pbip_documenter.docx_render.typography import body, callout
from pbip_documenter.ui import plural

ROWS_PER_SIDE = 10  # more tables than two full columns continue in a second figure
# Inches. The canvas is the text width of a portrait page.
CANVAS_W, SIDE_W, ANCHOR_W = 6.9, 2.25, 1.7
BOX_H, TALL_H, GAP_H, ANCHOR_H = 0.42, 0.58, 0.11, 0.62

ROLE_LABEL = {
    "fact": "Fact", "dim": "Dimension", "date": "Date", "plan": "Planning", "helper": "Helper / other",
}
_HELPER = ("rls", "security", "selector", "param", "threshold", "refresh", "freshness", "mapping", "datasource",
           "landing page")
_BOTH = ("both", "bi", "bidirectional", "bothdirections")  # TMDL writes the last; older models and REST the others


def _norm(n: typing.Any) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (n or "").lower()).strip()


def _role(t: typing.Any, many: typing.Collection[str], one: typing.Collection[str]) -> str:
    """What a table is, from its name; a name that says nothing is judged by its side of the relationships."""
    name = t.get("name")
    n = _norm(t.get("name", ""))
    words = set(n.split())
    if any(x in n for x in _HELPER):
        return "helper"
    if words & {"date", "dates", "calendar", "cal"}:
        return "date"
    if n.startswith("dim"):
        return "dim"
    if words & {"deviation", "forecast", "plan", "budget", "target"} and "fact" not in words:
        return "plan"
    if "fact" in n or n.startswith("fct") or name in many:
        return "fact"
    return "dim" if name in one else "helper"


def table_kinds(sm: typing.Any) -> dict[str, str]:
    """The kind of every table (a key of ROLE_LABEL), the same in all figures."""
    rels = sm.get("relationships") or []
    many, one = {r.get("from_table") for r in rels}, {r.get("to_table") for r in rels}
    return {t["name"]: _role(t, many, one) for t in sm.get("tables") or [] if t.get("name")}


def _columns(r: typing.Any) -> tuple[str, str]:
    """The joined columns, whichever way the parser spelled them."""
    ends = []
    for side in ("from", "to"):
        value = r.get(f"{side}_field") or r.get(f"{side}_column") or ""
        ends.append(str(value).rsplit(".", 1)[-1].strip("'\"[] "))
    return ends[0], ends[1]


def plan_schema_views(summary: typing.Any) -> dict[str, typing.Any]:
    """What to draw: ``stars`` (one figure each), the ``matrix``, and ``left_out``, the relationships in no figure."""
    sm = summary.get("semantic_model") or {}
    tables = {t["name"]: t for t in sm.get("tables") or [] if t.get("name")}
    rels = [r for r in sm.get("relationships") or []
            if r.get("from_table") in tables and r.get("to_table") in tables]
    # Several relationships between the same two tables are one line that names every join.
    pairs: dict[str, dict[str, list[typing.Any]]] = defaultdict(lambda: defaultdict(list))
    left_out = 0
    for r in sorted(rels, key=lambda r: (not r.get("is_active", True), _columns(r), str(r.get("name") or ""))):
        if r["from_table"] == r["to_table"]:
            left_out += 1
        else:
            pairs[r["from_table"]][r["to_table"]].append(r)

    anchors = sorted(pairs, key=lambda n: (-len(pairs[n]), -len(tables[n].get("measures") or []), n))
    roles = table_kinds(sm)
    order = {"date": 0, "dim": 1, "plan": 2, "fact": 3, "helper": 4}
    stars: list[dict[str, typing.Any]] = []
    for anchor in anchors:
        names = sorted(pairs[anchor], key=lambda n: (order[roles[n]], n.casefold(), n))
        size = 2 * ROWS_PER_SIDE
        for part, start in enumerate(range(0, len(names), size), 1):
            chunk = names[start : start + size]
            lines: list[dict[str, typing.Any]] = [
                {
                    "table": n, "role": roles[n],
                    "joins": list(dict.fromkeys(_columns(r) for r in pairs[anchor][n])),
                    "active": any(r.get("is_active", True) for r in pairs[anchor][n]),
                    "both": any((r.get("cross_filtering") or "").lower() in _BOTH for r in pairs[anchor][n]),
                    "count": len(pairs[anchor][n]),
                }
                for n in chunk
            ]
            if len(stars) == _SCHEMA_MAX_DIAGRAMS:
                left_out += sum(line["count"] for line in lines)
                continue
            stars.append({"anchor": anchor, "part": part, "parts": -(-len(names) // size), "lines": lines})

    one = {n for targets in pairs.values() for n in targets}
    uses = {n: sum(n in targets for targets in pairs.values()) for n in one}
    rows = sorted(one, key=lambda n: (-uses[n], n.casefold(), n))
    matrix: dict[str, typing.Any] = {
        "columns": anchors[:_SCHEMA_MATRIX_COLUMNS], "rows": rows[:_SCHEMA_MATRIX_ROWS],
        "hidden_columns": max(0, len(anchors) - _SCHEMA_MATRIX_COLUMNS),
        "hidden_rows": max(0, len(rows) - _SCHEMA_MATRIX_ROWS),
        "cells": {(n, a): any(r.get("is_active", True) for r in rs)
                  for a, targets in pairs.items() for n, rs in targets.items()},
    }
    return {"tables": tables, "stars": stars, "matrix": matrix, "left_out": left_out}


def _wrap(s: typing.Any, w: int) -> list[str]:
    """At most two lines that fit ``w`` average letters; full-width scripts take the room of two."""
    text = str(s).replace("_", " ")
    if any(unicodedata.east_asian_width(c) in "WF" for c in text):
        w //= 2
    lines = textwrap.wrap(text, width=w, break_long_words=True, break_on_hyphens=False) or [""]
    return lines if len(lines) <= 2 else [lines[0], lines[1][: max(0, w - 3)] + "..."]


def _detail(line: typing.Any) -> str:
    """The second line of a table's box: the columns it joins on."""
    joins = [f if f == t else f"{f} = {t}" for f, t in line["joins"] if f or t]
    text = ", ".join(joins[:2]) + (f" +{len(joins) - 2}" if len(joins) > 2 else "")
    room = 38 if line["active"] else 27
    if len(text) > room:
        text = text[: room - 3] + "..."
    return text if line["active"] else f"{text} (inactive)".strip()


def star_geometry(star: typing.Any) -> dict[str, typing.Any]:
    """Boxes as (x, y, width, height) in inches: the anchor in the middle, its tables left and right."""
    lines = star["lines"]
    left = (len(lines) + 1) // 2
    row_h = TALL_H if any(len(_wrap(line["table"], 26)) > 1 for line in lines) else BOX_H
    height = max(left * (row_h + GAP_H) - GAP_H, ANCHOR_H)
    anchor_x = (CANVAS_W - ANCHOR_W) / 2
    boxes = {}
    for side, x, part in ((0, 0.0, lines[:left]), (1, CANVAS_W - SIDE_W, lines[left:])):
        top = (height - (len(part) * (row_h + GAP_H) - GAP_H)) / 2
        for i, line in enumerate(part):
            boxes[line["table"]] = (x, top + i * (row_h + GAP_H), SIDE_W, row_h, side)
    # With tables on one side only, the canvas ends at the anchor so that the figure stays centred.
    width = CANVAS_W if len(lines) > 1 else anchor_x + ANCHOR_W
    return {"width": width, "height": height, "boxes": boxes,
            "anchor": (anchor_x, (height - ANCHOR_H) / 2, ANCHOR_W, ANCHOR_H)}


def _render_star(doc: typing.Any, star: typing.Any, tables: typing.Any) -> None:
    figure = next_figure()
    geometry = star_geometry(star)
    base = figure * 10000
    anchor = star["anchor"]
    ax, ay, aw, ah = geometry["anchor"]
    middle = _emu(ay + ah / 2)
    shapes: list[typing.Any] = []
    for i, line in enumerate(star["lines"], 1):
        x, y, w, h, side = geometry["boxes"][line["table"]]
        ends = (_emu(ax), _emu(x + w)) if side == 0 else (_emu(ax + aw), _emu(x))
        shapes.append(_dml_connector(
            ends[0], middle, ends[1], _emu(y + h / 2),
            color="7A879B", dashed=not line["active"], route="elbow",
            start_arrow=True,  # filters flow from the "one" side to the "many" side, where the line starts
            end_arrow=line["both"],
            connector_id=base + 2000 + i, start_shape_id=base + 1000, end_shape_id=base + 1000 + i,
            start_idx="1" if side == 0 else "3", end_idx="3" if side == 0 else "1",
        ))
    for i, line in enumerate(star["lines"], 1):
        x, y, w, h, _ = geometry["boxes"][line["table"]]
        fill, border = TINT[line["role"]]
        text = [{"text": t, "sz": 18, "bold": True, "color": C.CHARCOAL} for t in _wrap(line["table"], 26)]
        text.append({"text": _detail(line), "sz": 15, "color": C.DGRAY})
        shapes.append(_dml_shape(_emu(x), _emu(y), _emu(w), _emu(h), fill, text, border_color=border,
                                 border_w="9525", shape_id=base + 1000 + i, shape_name=line["table"]))
    table = tables[anchor]
    size = f"{len(table.get('columns') or [])} columns" + (
        f", {len(table['measures'])} measures" if table.get("measures") else "")
    text = [{"text": t, "sz": 20, "bold": True, "color": C.WHITE} for t in _wrap(anchor, 18)]
    shapes.append(_dml_shape(_emu(ax), _emu(ay), _emu(aw), _emu(ah), C.PACIFIC,
                             [*text, {"text": size, "sz": 15, "color": C.WHITE}],
                             shape_id=base + 1000, shape_name=anchor))
    count = sum(line["count"] for line in star["lines"])
    part = f", part {star['part']} of {star['parts']}" if star["parts"] > 1 else ""
    _insert_diagram(
        doc, shapes, _emu(geometry["width"]), _emu(geometry["height"]),
        caption=f"Figure {figure} \u2014 {anchor} and the tables that filter it"
                f" ({count} relationship{'' if count == 1 else 's'}{part})",
        keep_with_caption=True,
    )


HIERARCHY_LEVELS, HIERARCHY_ROWS = 5, 10  # what fits across a page, and in one figure


def insert_hierarchies(doc: typing.Any, found: typing.Any) -> list[typing.Any]:
    """Draw (table, hierarchy) pairs as rows from the first level to the last.

    Returns those that the figure does not show in full: too many levels, or a name too long for its box.
    """
    shortened = []

    def fit(value: str, width: int, lines: int = 2) -> list[str]:
        """The value as lines of a box; remembers the hierarchy when that is not exactly what the model says."""
        shown = _wrap(value, width)[:lines]
        if " ".join(shown) != value and pair not in shortened:
            shortened.append(pair)
        return shown

    drawn = [pair for pair in found if 0 < len(pair[1].get("levels") or []) <= HIERARCHY_LEVELS]
    for start in range(0, len(drawn), HIERARCHY_ROWS):
        figure, part = next_figure(), drawn[start:start + HIERARCHY_ROWS]
        base, gap, height = figure * 10000, 0.24, 0.48
        most = max(3, *(len(h["levels"]) for _, h in part))
        level_w = min(1.4, (CANVAS_W - ANCHOR_W) / most - gap)
        shapes: list[typing.Any] = []
        for row, pair in enumerate(part):
            table, hierarchy = pair
            y, number = row * (height + GAP_H), base + 1000 + row * 10
            hidden = ", hidden" if hierarchy.get("is_hidden") else ""
            text = [*({"text": t, "sz": 17, "bold": True, "color": C.WHITE} for t in fit(hierarchy["name"], 22)),
                    {"text": fit(table + hidden, 28, 1)[0], "sz": 14, "color": C.WHITE}]
            shapes.append(_dml_shape(0, _emu(y), _emu(ANCHOR_W), _emu(height), C.PACIFIC, text, shape_id=number,
                                     shape_name=hierarchy["name"]))
            right = ANCHOR_W
            for i, level in enumerate(hierarchy["levels"], 1):
                x, name = right + gap, level.get("name") or level.get("column") or "?"
                shapes.append(_dml_connector(
                    _emu(right), _emu(y + height / 2), _emu(x), _emu(y + height / 2), color="7A879B",
                    connector_id=base + 2000 + row * 10 + i, start_shape_id=number + i - 1, end_shape_id=number + i,
                ))
                text = [{"text": t, "sz": 16, "bold": True, "color": C.CHARCOAL}
                        for t in fit(name, int(level_w * 14))]
                if level.get("column") not in (None, name):
                    if len(text) == 1:
                        column = fit(level["column"], int(level_w * 17), 1)[0]
                        text.append({"text": column, "sz": 14, "color": C.DGRAY})
                    elif pair not in shortened:
                        shortened.append(pair)
                shapes.append(_dml_shape(_emu(x), _emu(y), _emu(level_w), _emu(height), TINT["dim"][0], text,
                                         border_color=TINT["dim"][1], border_w="9525", shape_id=number + i,
                                         shape_name=name))
                right = x + level_w
        _insert_diagram(
            doc, shapes, _emu(ANCHOR_W + most * (gap + level_w)), _emu(len(part) * (height + GAP_H) - GAP_H),
            caption=f"Figure {figure} \u2014 Hierarchies, from the first level to the last", keep_with_caption=True,
        )
    return [pair for pair in found if pair not in drawn or pair in shortened]


def _render_matrix(doc: typing.Any, matrix: typing.Any) -> None:
    columns = matrix["columns"]
    first = 2600
    width = min(1500, (CW - first) // len(columns))
    cells = matrix["cells"]
    rows = [[n, *({True: "\u25cf", False: "\u25cb", None: ""}[cells.get((n, c))] for c in columns)]
            for n in matrix["rows"]]
    table = data_table(doc, ["Filters from", *columns], rows, [first, *[width] * len(columns)],
                       repeat_header=True, title="Which table filters which: \u25cf active, \u25cb inactive")
    for row in table.rows:
        for cell in row.cells[1:]:
            cell.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
    if matrix["hidden_rows"] or matrix["hidden_columns"]:
        body(doc, f"The overview shows the best connected tables and leaves out {plural(matrix['hidden_rows'], 'row')} "
                  f"and {plural(matrix['hidden_columns'], 'column')}. The Relationships table is complete.")


def insert_star_schema(doc: typing.Any, summary: typing.Any) -> None:
    plan = plan_schema_views(summary)
    if not plan["tables"]:
        callout(doc, "No semantic model tables found - relationship diagram cannot be generated.")
        return
    if not plan["stars"]:
        callout(doc, "No relationships between tables - relationship diagram cannot be generated.")
        return
    if len(plan["matrix"]["columns"]) > 1:
        _render_matrix(doc, plan["matrix"])
        doc.add_paragraph()
    for star in plan["stars"]:
        _render_star(doc, star, plan["tables"])
    shown = [line for star in plan["stars"] for line in star["lines"]]
    roles = {line["role"] for line in shown}
    items = [("Filtered table", C.PACIFIC, C.PACIFIC)]
    items += [(label, *TINT[role]) for role, label in ROLE_LABEL.items() if role in roles]
    notes = ["Arrows show the direction filters flow."]
    if any(not line["active"] for line in shown):
        notes.append("Dashed lines are inactive relationships.")
    _diagram_legend(doc, items, " ".join(notes))
    if plan["left_out"]:
        body(doc, f"Not drawn: {plural(plan['left_out'], 'relationship')}. The Relationships table lists every one.")
