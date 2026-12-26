"""
DAX pattern detection and M-code transform helpers.

This module provides lightweight analysis of DAX measures and M code
to identify common patterns for summary documentation.
"""

import re
import typing

# Transform keywords for summarizing M code operations
_TRANSFORM_KEYWORDS: list[typing.Any] = [
    ("NestedJoin", "merge"),
    ("Pivot", "pivot"),
    ("ExpandListColumn", "expand"),
    ("SelectRows", "filter"),
    ("AddColumn", "add col"),
    ("RenameColumns", "rename"),
    ("RemoveColumns", "remove cols"),
    ("Group", "group"),
    ("SplitColumn", "split"),
]

# DAX function patterns for categorizing measures
_DAX_KEYWORDS: list[typing.Any] = [
    ("CALCULATE", "CALCULATE"),
    ("DATEADD", "Time Intel"),
    ("DIVIDE", "DIVIDE"),
    ("DISTINCTCOUNT", "Distinct Count"),
    ("AVERAGEX", "AVERAGEX"),
    ("DATEDIFF", "DATEDIFF"),
    ("SELECTEDVALUE", "SELECTEDVALUE"),
    ("NAMEOF", "Field Param"),
    ("ALLEXCEPT", "ALLEXCEPT"),
]


def _transforms(m_code: str | None) -> typing.Any:
    """
    Summarize M code transforms into a comma-separated list.

    Identifies common data transformation operations in Power Query M code
    for quick reference in documentation tables.

    Args:
        m_code: Raw M code string from a partition/expression

    Returns:
        Comma-separated list of detected transforms, or em-dash if none

    Example:
        >>> _transforms('Table.NestedJoin(...)')
        'merge'
        >>> _transforms('Table.SelectRows(Table.AddColumn(...))')
        'filter, add col'
    """
    if not m_code:
        return "\u2014"

    detected = [label for kw, label in _TRANSFORM_KEYWORDS if kw in m_code]

    return ", ".join(detected)[:50] or "\u2014"


def _dax_pattern(dax_expr: str | None) -> typing.Any:
    """
    Classify DAX expression by its primary pattern category.

    Identifies common DAX patterns for quick categorization in
    measure summary tables.

    Args:
        dax_expr: DAX measure expression

    Returns:
        Comma-separated list of detected patterns, or "Basic" if none

    Example:
        >>> _dax_pattern('CALCULATE(SUM(Sales[Amount]), ...)')
        'CALCULATE'
        >>> _dax_pattern('DISTINCTCOUNT(Customers[ID])')
        'Distinct Count'
    """
    if not dax_expr:
        return "\u2014"

    upper = dax_expr.upper()
    detected = [label for kw, label in _DAX_KEYWORDS if kw in upper]

    return ", ".join(detected)[:40] or "Basic"


_NOT_CODE = re.compile(r'"(?:[^"]|"")*"|//[^\n]*|--[^\n]*|/\*.*?\*/', re.DOTALL)
_REFERENCE = re.compile(r"(?:'((?:[^']|'')+)'|([^\W\d][\w.]*))?\s*\[((?:[^\]]|\]\])+)\]")


def dax_references(code: str | None) -> set[tuple[str | None, str]]:
    """The (table, column or measure) pairs that a DAX expression names; no table where it names none."""
    return {
        ((table or "").replace("''", "'") or word or None, name.replace("]]", "]"))
        for table, word, name in _REFERENCE.findall(_NOT_CODE.sub(" ", code or ""))
    }


def used_items(model: dict[str, typing.Any], report: dict[str, typing.Any]) -> set[tuple[str, str]]:
    """Every (table, column or measure) that the report or the model itself needs, directly or through others.

    Names are in lower case, because DAX does not tell upper from lower case. When in doubt, an item counts as used.
    """
    def low(item: dict[str, typing.Any], key: str = "name") -> str:
        return str(item.get(key)).lower()

    tables = model.get("tables") or []
    names = {low(t) for t in tables}
    homes: dict[str, set[str]] = {}  # name of a measure or column -> the tables that have one
    code: dict[tuple[str, str], list[str | None]] = {}  # item -> the expressions that it needs
    sorted_by: dict[tuple[str, str], str] = {}
    always: list[str | None] = [f.get("body") for f in model.get("functions") or []]
    for t in tables:
        queries = [p.get("calculated_dax") for p in t.get("partitions") or []]
        for m in t.get("measures") or []:
            code[low(t), low(m)] = [m.get("expression"), m.get("format_expression"), m.get("detail_rows"),
                                    *(m.get("kpi") or {}).values()]
        for c in t.get("columns") or []:
            # The fields that a field parameter offers are used where the parameter is used.
            code[low(t), low(c)] = [c.get("expression"), *(queries if t.get("is_field_parameter") else [])]
            if c.get("sort_by_column"):
                sorted_by[low(t), low(c)] = low(c, "sort_by_column")
        always += [t.get("detail_rows"), *([] if t.get("is_field_parameter") else queries)]
        always += [i.get(part) for i in t.get("calculation_items") or []
                   for part in ("expression", "format_string_expression")]
    for table, name in code:
        homes.setdefault(name, set()).add(table)
    always += [p.get("expression") for r in model.get("roles") or [] for p in r.get("table_permissions") or []]
    always += [m.get("expression") for m in report.get("report_measures") or []]

    def named(expression: str | None) -> typing.Iterator[tuple[str, str]]:
        for owner, name in dax_references(expression):
            if owner and owner.lower() in names:
                yield owner.lower(), name.lower()
            else:  # "[Name]", perhaps after a word such as RETURN: whatever has this name
                yield from ((table, name.lower()) for table in homes.get(name.lower(), ()))

    levels = {(t.get("name"), h.get("name")): [(low(t), low(level, "column")) for level in h.get("levels") or []]
              for t in tables for h in t.get("hierarchies") or []}
    pending = [(table.lower(), field.lower()) for table, field in report.get("used_fields") or []]
    pending += [level for table, hierarchy in report.get("used_hierarchies") or []
                for level in levels.get((table, hierarchy), [])]
    pending += [(low(r, f"{end}_table"), low(r, f"{end}_field"))
                for r in model.get("relationships") or [] for end in ("from", "to")]
    pending += [item for expression in always for item in named(expression)]
    used: set[tuple[str, str]] = set()
    while pending:
        item = pending.pop()
        if item in used or item not in code:
            continue
        used.add(item)
        pending += [other for expression in code[item] for other in named(expression)]
        if item in sorted_by:
            pending.append((item[0], sorted_by[item]))
    return used
