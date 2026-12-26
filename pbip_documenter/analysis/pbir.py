"""Reads a report folder, and puts its field references and filters into words.

Power BI has two report formats. The current one (PBIR) has a file for each page and visual
(https://learn.microsoft.com/power-bi/developer/projects/projects-report). The older one keeps everything in one
``report.json``, partly as JSON inside JSON. ``read_report`` brings the older one into the shape of the current one, so
the rest of the code knows only that.
"""

from __future__ import annotations

import functools
import json
import re
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

_AGGREGATIONS = ("Sum", "Average", "Distinct count", "Minimum", "Maximum", "Count", "Median", "Standard deviation",
                 "Variance")
_OPERATORS = ("+", "-", "\u00d7", "/")
_UNITS = ("day", "week", "month", "year", "decade", "second", "minute", "hour")
_MANY = 12  # a filter can name hundreds of values; this many are written out


def at(node: Any, *path: str | int) -> Any:
    """The value at the end of this path of keys and positions, or None where the path ends early."""
    for step in path:
        if isinstance(node, dict):
            node = node.get(step)
        elif isinstance(node, list) and isinstance(step, int) and step < len(node):
            node = node[step]
        else:
            return None
    return node


def items(node: Any, *path: str | int) -> list[dict[str, Any]]:
    """The objects in the list at the end of this path."""
    found = at(node, *path)
    return [item for item in found if isinstance(item, dict)] if isinstance(found, list) else []


def _json(source: Any) -> Any:
    """JSON from a file, or from the text that the older format keeps inside its JSON. None when it is not JSON."""
    try:
        if isinstance(source, Path):
            return json.loads(source.read_text(encoding="utf-8-sig"))
        return json.loads(source) if isinstance(source, str) else source
    except (OSError, ValueError):
        return None


# ---- the two formats ---------------------------------------------------------------------------------------------


def read_report(folder: Path) -> dict[str, Any]:
    """``report``, ``pages`` in their order, ``bookmarks``, ``entities`` (with report measures), ``raw`` and more.

    A page is ``{"page": page.json, "visuals": [visual.json, ...], "mobile": number of visuals in the phone layout}``.
    ``raw`` is all JSON that can refer to a field, for ``references`` and ``hierarchies``.
    """
    definition = folder / "definition"
    whole = None if (definition / "pages").is_dir() else _json(folder / "report.json")
    if isinstance(whole, dict) and "sections" in whole:
        return _older_format(whole)

    problems: list[str] = []
    order = _json(definition / "pages" / "pages.json")
    pages: list[dict[str, Any]] = []
    if not (definition / "pages").is_dir():
        problems.append("pages directory not found")
    for page_folder in sorted(p for p in (definition / "pages").glob("*") if p.is_dir()):
        file = page_folder / "page.json"
        page, visuals = _json(file), []
        if not isinstance(page, dict) or not page:
            problems.append(f"ERROR: Could not read page.json in {page_folder.name}")
            continue
        for visual_folder in sorted(p for p in (file.parent / "visuals").glob("*") if p.is_dir()):
            visual = _json(visual_folder / "visual.json")
            if isinstance(visual, dict) and visual:
                visuals.append({"name": visual_folder.name, **visual})
            else:
                where = (visual_folder / "visual.json").relative_to(folder).as_posix()
                problems.append(f"ERROR: Invalid or missing PBIR visual definition: {where}")
        pages.append({"page": {"name": file.parent.name, **page}, "visuals": visuals,
                      "mobile": len(list(file.parent.glob("visuals/*/mobile.json")))})
    wanted = {name: i for i, name in enumerate(at(order, "pageOrder") or [])}
    pages.sort(key=lambda p: wanted.get(p["page"]["name"], len(wanted)))

    marks = {}
    for file in sorted(definition.glob("bookmarks/*.bookmark.json")):
        mark = _json(file)
        if isinstance(mark, dict):
            marks[mark.get("name") or file.name.removesuffix(".bookmark.json")] = mark
    bookmarks = []
    for item in items(_json(definition / "bookmarks" / "bookmarks.json"), "items"):
        children = item.get("children")
        for name in children or [item.get("name")]:
            if name in marks:
                bookmarks.append({"bookmark": marks.pop(name), "group": item if children else {}})
    bookmarks += [{"bookmark": mark, "group": {}} for mark in marks.values()]

    report = _json(definition / "report.json")
    if not isinstance(report, dict):
        problems.append("report.json missing or unreadable")
    return {
        "report": report if isinstance(report, dict) else {},
        "version": at(_json(definition / "version.json"), "version"),
        "active_page": at(order, "activePageName"),
        "pages": pages, "bookmarks": bookmarks,
        "entities": items(_json(definition / "reportExtensions.json"), "entities"),
        "raw": [report, pages, bookmarks],
        "problems": problems,
    }


def _older_format(whole: dict[str, Any]) -> dict[str, Any]:
    config = _json(whole.get("config")) or {}
    pods = {pod.get("boundSection"): pod for pod in items(whole, "pods")}
    raw = [config, _json(whole.get("filters")), *(_json(pod.get("parameters")) for pod in pods.values())]
    pages = []
    for section in sorted(items(whole, "sections"), key=lambda s: s.get("ordinal") or 0):
        inside, pod = _json(section.get("config")) or {}, pods.get(section.get("name")) or {}
        binding = {1: "Drillthrough", 2: "Tooltip"}.get(pod.get("type") or 0)
        page = {
            "name": section.get("name"), "displayName": section.get("displayName"),
            "width": section.get("width"), "height": section.get("height"),
            "displayOption": {0: "DeprecatedDynamic", 1: "FitToPage", 2: "FitToWidth", 3: "ActualSize"}.get(
                section.get("displayOption") or 0),
            "filterConfig": _older_filters(section.get("filters")),
            "visualInteractions": [
                {**link, "type": {1: "DataFilter", 2: "HighlightFilter", 3: "NoFilter"}.get(link.get("type") or 0,
                                                                                         "Default")}
                for link in items(inside, "relationships")],
        }
        if inside.get("visibility") == 1:
            page["visibility"] = "HiddenInViewMode"
        if binding:
            page["pageBinding"] = {"type": binding, "parameters": _json(pod.get("parameters")) or []}
        if inside.get("type") == 1:
            page["type"] = "Tooltip"
        containers = [(c, _json(c.get("config")) or {}) for c in items(section, "visualContainers")]
        raw += [inside, _json(section.get("filters")), *(inner for _, inner in containers),
                *(_json(c.get("filters")) for c, _ in containers)]
        pages.append({"page": page, "visuals": [_older_visual(c, inner) for c, inner in containers],
                      "mobile": sum(any(entry.get("id") == 1 for entry in items(inner, "layouts"))
                                    for _, inner in containers)})
    bookmarks = []
    for mark in items(config, "bookmarks"):
        if children := items(mark, "children"):
            bookmarks += [{"bookmark": child, "group": mark} for child in children]
        else:
            bookmarks.append({"bookmark": mark, "group": {}})
    active = config.get("activeSectionIndex") or 0
    return {
        "report": {
            "themeCollection": config.get("themeCollection") or {}, "settings": config.get("settings") or {},
            "filterConfig": _older_filters(whole.get("filters")),
            "publicCustomVisuals": whole.get("publicCustomVisuals") or [],
            "resourcePackages": [at(p, "resourcePackage") or p for p in items(whole, "resourcePackages")],
        },
        "version": config.get("version"),
        "active_page": at(pages, active, "page", "name") if isinstance(active, int) else None,
        "pages": pages, "bookmarks": bookmarks,
        "entities": [entity for extension in items(config, "modelExtensions")
                     for entity in items(extension, "entities")],
        "raw": raw,
        "problems": [],
    }


def _older_filters(text: Any) -> dict[str, Any]:
    made = ("Auto", "User", "Drill", "Include", "Exclude", "Drillthrough")
    return {"filters": [
        {**item, "field": item.get("expression"),
         "howCreated": made[how] if isinstance(how := item.get("howCreated"), int) and how < len(made) else how}
        for item in items(_json(text))]}


def _older_visual(container: dict[str, Any], inside: dict[str, Any]) -> dict[str, Any]:
    visual: dict[str, Any] = {
        "name": inside.get("name"),
        "position": {axis: container.get(axis) for axis in ("x", "y", "width", "height")},
        "filterConfig": _older_filters(container.get("filters")),
    }
    if inside.get("parentGroupName"):
        visual["parentGroupName"] = inside["parentGroupName"]
    if group := inside.get("singleVisualGroup"):
        visual["visualGroup"], visual["isHidden"] = group, bool(group.get("isHidden"))
        return visual
    single = inside.get("singleVisual") or {}
    query = single.get("prototypeQuery") or {}
    tables = _aliases(query)
    selected = {item.get("Name"): _full({k: v for k, v in item.items() if k not in ("Name", "NativeReferenceName")},
                                        tables) for item in items(query, "Select")}
    state = {}
    for role in single.get("projections") or {}:
        state[role] = {"projections": [
            {"field": selected.get(p.get("queryRef")) or {}, "queryRef": p.get("queryRef"),
             "displayName": at(single, "columnProperties", str(p.get("queryRef")), "displayName")}
            for p in items(single, "projections", role)]}
    visual["isHidden"] = at(single, "display", "mode") == "hidden"
    visual["visual"] = {
        "visualType": single.get("visualType"),
        "query": {"queryState": state, "sortDefinition": {"sort": [
            {"field": _full(item.get("Expression"), tables),
             "direction": "Descending" if item.get("Direction") == 2 else "Ascending"}
            for item in items(query, "OrderBy")]}},
        "objects": single.get("objects") or {},
        "visualContainerObjects": single.get("vcObjects") or {},
        "syncGroup": single.get("syncGroup"),
    }
    return visual


# ---- fields ------------------------------------------------------------------------------------------------------


def _aliases(query: Any) -> dict[str, Any]:
    """Short name -> table, or -> the query inside the query that it stands for."""
    return {str(f["Name"]): f.get("Entity") or at(f, "Expression", "Subquery", "Query")
            for f in items(query, "From") if "Name" in f}


def _full(node: Any, tables: dict[str, Any]) -> Any:
    """The expression with table names in place of a query's short names."""
    if isinstance(node, dict):
        table = tables.get(str(node["Source"])) if "Source" in node else None
        return {"Entity": table} if isinstance(table, str) else {k: _full(v, tables) for k, v in node.items()}
    return [_full(item, tables) for item in node] if isinstance(node, list) else node


def references(node: Any, tables: dict[str, Any] | None = None) -> Iterator[tuple[str, str]]:
    """Every (table, column or measure) that is named anywhere below this node."""
    if isinstance(node, list):
        for item in node:
            yield from references(item, tables)
    elif isinstance(node, dict):
        if isinstance(node.get("From"), list):
            tables = {**(tables or {}), **_aliases(node)}
        source = at(node, "Expression", "SourceRef")
        if isinstance(node.get("Property"), str) and isinstance(source, dict):
            table = source.get("Entity") or (tables or {}).get(str(source.get("Source")))
            if isinstance(table, str):
                yield table, node["Property"]
        for value in node.values():
            yield from references(value, tables)


def hierarchies(node: Any, tables: dict[str, Any] | None = None) -> Iterator[tuple[str, str]]:
    """Every (table, hierarchy) that is used below this node."""
    if isinstance(node, list):
        for item in node:
            yield from hierarchies(item, tables)
    elif isinstance(node, dict):
        if isinstance(node.get("From"), list):
            tables = {**(tables or {}), **_aliases(node)}
        source = at(node, "Expression", "SourceRef")
        if isinstance(node.get("Hierarchy"), str) and isinstance(source, dict):
            table = source.get("Entity") or (tables or {}).get(str(source.get("Source")))
            if isinstance(table, str):
                yield table, node["Hierarchy"]
        for value in node.values():
            yield from hierarchies(value, tables)


class NoWords(Exception):
    """An expression or condition that is newer than this reader."""


def _or_no_words(read: Callable[[Any], str]) -> Callable[[Any], str]:
    """A number outside our lists, or JSON of another shape, must not stop the whole document."""
    @functools.wraps(read)
    def safe(node: Any) -> str:
        try:
            return read(node)
        except (LookupError, TypeError, ValueError, AttributeError):
            raise NoWords("in an unexpected form") from None
    return safe


def _kind(node: Any) -> tuple[str, dict[str, Any]]:
    """An expression has one key, its kind. "Name" and "Annotations" may stand beside it."""
    for key, value in node.items() if isinstance(node, dict) else ():
        if key[:1].isupper() and isinstance(value, dict) and key != "Annotations":
            return key, value
    raise NoWords(next(iter(node), "nothing") if isinstance(node, dict) else "nothing")


@_or_no_words
def label(node: Any) -> str:
    """A field expression in words: ``Sum of Sales[Quantity]``. Raises NoWords for a kind that is unknown."""
    kind, inner = _kind(node)
    table = at(inner, "Expression", "SourceRef", "Entity")
    if kind in ("Column", "Measure", "GroupRef", "PropertyVariationSource"):
        return f"{table or '?'}[{inner.get('Property')}]"
    if kind == "Aggregation":
        number = inner.get("Function") or 0
        if not isinstance(number, int) or number >= len(_AGGREGATIONS):
            raise NoWords(f"Aggregation {number}")
        return f"{_AGGREGATIONS[number]} of {label(inner.get('Expression'))}"
    if kind == "HierarchyLevel":
        return f"{label(inner.get('Expression'))} {inner.get('Level')}"
    if kind == "Hierarchy":  # one of the model's own, or the one that Power BI makes for a date
        return f"{table}[{inner.get('Hierarchy')}]" if table else label(inner.get("Expression"))
    if kind in ("NativeVisualCalculation", "NativeMeasure"):
        return str(inner.get("Name") or inner.get("ProposedName"))
    if kind == "Arithmetic":
        left, right, number = inner.get("Left"), inner.get("Right"), inner.get("Operator") or 0
        if number == 3 and at(right, "ScopedEval", "Expression") == left:
            return f"{label(left)} as % of the total"
        return f"{label(left)} {_OPERATORS[number]} {label(right)}"
    if kind == "ScopedEval":
        return f"{label(inner.get('Expression'))} in total"
    if kind == "SparklineData":
        return f"{label(inner.get('Measure'))} as a sparkline"
    if kind == "Percentile":
        return f"Percentile of {label(inner.get('Expression'))}"
    raise NoWords(kind)


# ---- filters -----------------------------------------------------------------------------------------------------


@_or_no_words
def condition(item: Any) -> str:
    """What a filter lets through, without the name of its own field: ``is Bikes or Helmets``. Raises NoWords."""
    tables = _aliases(item.get("filter"))
    parts = [_full(part.get("Condition"), tables) for part in items(item, "filter", "Where")]
    if not parts:
        raise NoWords("a filter without a condition")
    return " and ".join(_words(part, item.get("field"), tables, inside=len(parts) > 1) for part in parts)


def _words(node: Any, own: Any, tables: dict[str, Any], *, negative: bool = False, inside: bool = False) -> str:
    kind, inner = _kind(node)
    no = "not " if negative else ""

    def about(field: Any) -> str:
        return "" if field == own else f"{label(field)} "  # the filter's own field stands beside the condition

    if kind == "Not":
        return _words(inner.get("Expression"), own, tables, negative=not negative, inside=inside)
    if kind in ("And", "Or"):
        word = " and " if (kind == "And") != negative else " or "
        text = word.join(_words(inner.get(side), own, tables, negative=negative, inside=True)
                         for side in ("Left", "Right"))
        return f"({text})" if inside else text
    if kind == "In":
        fields = inner.get("Expressions") or []
        names = "" if fields == [own] else f"{' / '.join(map(label, fields))} "
        if "Table" in inner:
            return f"{names}is {no}in {_top(tables.get(str(at(inner, 'Table', 'SourceRef', 'Source'))))}"
        values = [" / ".join(map(_value, row)) for row in inner.get("Values") or []]
        if len(values) > _MANY:
            values = [*values[:_MANY], f"{len(values) - _MANY} more"]
        joined = ", ".join(values[:-1]) + " or " * (len(values) > 1) + values[-1] if values else "nothing"
        return f"{names}is {no}{joined}"
    if kind == "Comparison":
        number, right = inner.get("ComparisonKind") or 0, _value(inner.get("Right"))
        if negative and number:
            number = {1: 4, 2: 3, 3: 2, 4: 1}[number]
            no = ""
        signs = (f"is {no}", "is more than ", "is at least ", "is less than ", "is at most ")
        return about(inner.get("Left")) + signs[number] + right
    if kind == "Between":
        lower, upper = inner.get("LowerBound"), inner.get("UpperBound")
        period = _period(lower, upper) or f"from {_value(lower)} to {_value(upper)}"
        return f"{about(inner.get('Expression'))}is {no}{period}"
    verbs = {"Contains": ("contains", "does not contain"), "StartsWith": ("starts with", "does not start with"),
             "EndsWith": ("ends with", "does not end with")}
    if kind in verbs:
        return f"{about(inner.get('Left'))}{verbs[kind][negative]} {_value(inner.get('Right'))}"
    raise NoWords(kind)


def _top(query: Any) -> str:
    """"the top 10 by ...", from the query inside the query."""
    order, number = at(query, "OrderBy", 0), at(query, "Top")
    if not isinstance(number, int) or not isinstance(order, dict):
        raise NoWords("TopN")
    side = "top" if order.get("Direction") == 2 else "bottom"
    return f"the {side} {number} by {label(_full(order.get('Expression'), _aliases(query)))}"


def _value(node: Any) -> str:
    kind, inner = _kind(node)
    if kind == "Literal":
        return plain(inner.get("Value"))
    if kind == "DateSpan" and "Literal" in (inner.get("Expression") or {}):
        return _value(inner["Expression"])
    if (shift := _shift(node)) is not None:
        span = kind == "DateSpan" and shift not in ([(-1, 0)], [(1, 0)])  # those are "yesterday" and "tomorrow"
        return (_period(node, node) if span else None) or _moment(shift)
    return label(node)


def plain(value: Any) -> str:
    """A literal as Power BI shows it: ``'text'``, ``24L``, ``2.5D``, ``datetime'2024-01-01T00:00:00'``, ``null``."""
    text = str(value)
    if text == "null":
        return "blank"
    if found := re.fullmatch(r"'(.*)'", text, re.DOTALL):
        return found[1].replace("''", "'") or "empty"
    if found := re.fullmatch(r"(\w+)'(.*)'", text):
        return found[2].removesuffix("T00:00:00")
    if found := re.fullmatch(r"(-?[\d.]+(?:E[-+]?\d+)?)[LDM]", text):
        return found[1]
    return text


def _shift(node: Any) -> list[tuple[int, int]] | None:
    """How far a moment is from now: ``[(-12, 2)]`` is 12 months ago. None when it does not count from now."""
    kind, inner = _kind(node)
    if kind == "Now":
        return []
    if kind == "DateSpan":
        return _shift(inner.get("Expression"))
    if kind == "DateAdd" and (before := _shift(inner.get("Expression"))) is not None:
        return [*before, (int(inner.get("Amount") or 0), int(inner.get("TimeUnit") or 0))]
    return None


def _count(number: int, unit: int) -> str:
    return f"{number} {_UNITS[unit]}{'s' * (number != 1)}"


def _moment(shift: list[tuple[int, int]]) -> str:
    if not shift:
        return "today"
    if shift in ([(-1, 0)], [(1, 0)]):
        return "yesterday" if shift[0][0] < 0 else "tomorrow"
    return " and ".join(_count(abs(n), unit) + (" ago" if n < 0 else " from now") for n, unit in shift)


def _period(lower: Any, upper: Any) -> str | None:
    """A period that moves with today's date, or None when these are not its two ends."""
    first, last = _shift(lower), _shift(upper)
    if first is None or last is None:
        return None
    unit = int(at(lower, "DateSpan", "TimeUnit") or 0)
    if not first and not last:
        return "today" if unit == 0 else f"in this {_UNITS[unit]}"
    if len(first) > 1 and first[0] == (1, 0):  # counted from tomorrow, so that today belongs to it
        first = first[1:]
    if len(last) > 1 and last[0] == (-1, 0):
        last = last[1:]
    if len(first) == 1 and first[0][0] < 0 and (not last or last[0][0] == -1 and len(last) == 1):
        until = "" if not last else f", without {'today' if last[0][1] == 0 else f'this {_UNITS[last[0][1]]}'}"
        return f"in the last {_count(-first[0][0], first[0][1])}{until}"
    if len(last) == 1 and last[0][0] > 0 and (not first or first[0][0] == 1 and len(first) == 1):
        since = "" if not first else f", without {'today' if first[0][1] == 0 else f'this {_UNITS[first[0][1]]}'}"
        return f"in the next {_count(last[0][0], last[0][1])}{since}"
    return None


# ---- formatting properties ---------------------------------------------------------------------------------------


def properties(objects: Any, name: str) -> dict[str, Any]:
    """The properties of a formatting card such as ``title``: of the entry that has any, for the visual as a whole."""
    return next((entry["properties"] for entry in items(objects, name)
                 if isinstance(entry.get("properties"), dict) and entry["properties"]), {})


def setting(card: dict[str, Any], name: str) -> str | None:
    """A property's fixed value as text; None when it is not set, or worked out from a field."""
    value = at(card, name, "expr", "Literal", "Value")
    if value is None:
        return None
    text = str(value)
    return text[1:-1].replace("''", "'") if len(text) > 1 and text[0] == text[-1] == "'" else text


def title(visual: dict[str, Any]) -> tuple[str, bool]:
    """The visual's title, and whether a measure or column decides it. Empty without a title of its own."""
    card = properties(at(visual, "visual", "visualContainerObjects"), "title")
    if setting(card, "show") == "false":
        return "", False
    if text := setting(card, "text"):
        return " ".join(text.split()), False
    try:
        return label(at(card, "text", "expr")), True
    except NoWords:
        return "", False
