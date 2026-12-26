"""Reads a semantic model folder into the structure of Microsoft's ``model.bim``.

``model.bim`` is that structure already. TMDL text is read by its published grammar
(https://learn.microsoft.com/analysis-services/tmdl/tmdl-overview), which holds for any object and any property. So what
Power BI adds later is read as well; ``unknown_names`` lists it, because the document does not describe it yet.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Iterable
from pathlib import Path
from typing import Any

# Every name in Microsoft's format is on one of these two lists; scripts/ci_public_projects.py compares them with
# Microsoft's own schema. A name on neither list is newer than this reader.
DESCRIBED = frozenset("""
    alternateOf associatedColumn associatedColumns baseColumn baseTable calculationGroup calculationItems
    calendarColumnGroups calendars caption column columnPermissions columns compatibilityLevel crossFilteringBehavior
    culture cultures dataCategory dataCoverageDefinition dataSource dataSources dataType defaultDataView
    defaultDetailRowsDefinition defaultMode defaultPowerBIDataSourceVersion description detailRowsDefinition
    displayFolder entityName excludeFromModelRefresh expression expressionSource expressions filterExpression folder
    formatString formatStringDefinition fromCardinality fromColumn fromTable functions hierarchies includeAll
    incrementalGranularity incrementalPeriods incrementalPeriodsOffset isActive isHidden isKey joinOnDateBehavior kpi
    levels measures members metadataPermission mode model modelPermission multipleOrEmptySelectionExpression name
    noSelectionExpression ordinal parameterValuesColumn partitions perspectives pollingExpression precedence
    primaryColumn query queryGroup queryGroups refreshPolicy relationships relyOnReferentialIntegrity roles
    rollingWindowGranularity rollingWindowPeriods schemaName securityFilteringBehavior sortByColumn source sourceColumn
    sourceExpression statusExpression summarization summarizeBy tablePermissions tables targetExpression timeUnit
    toCardinality toColumn toTable translatedCaption translatedDescription translatedDisplayFolder translations
    trendExpression type
""".split())  # noqa: SIM905
# Technical settings, internal marks, and what must not end up in a document (credentials, connection strings, members).
LEFT_OUT = frozenset("""
    account alignment alternateSourcePrecedence annotations attributeHierarchy attributes automaticAggregationOptions
    changedProperties collation columnOriginColumn columnOriginTable connectionDetails connectionString
    contextExpression credential dataAccessOptions dataSourceDefaultMaxConnections
    dataSourceVariablesOverrideBehavior dataView defaultDirectLakeIndexingBehavior defaultMeasure directLakeBehavior
    directLakeIndexingBehavior disableAutoExists discourageCompositeModels discourageImplicitMeasures displayOrdinal
    encodingHint end errorMessage excludeFromAutomaticAggregations extendedProperties forceUniqueNames fullTextIndex
    fullTextIndexingBehavior granularity hideMembers identityProvider impersonationMode isAvailableInMdx
    isDataTypeInferred isDefaultImage isDefaultLabel isNameInferred isNullable isolation isPrivate isSimpleMeasure
    isUnique keepUniqueRows kind lineageTag linguisticMetadata mAttributes maxConnections maxParallelismPerQuery
    maxParallelismPerRefresh memberId memberName memberType modifiedTime options password policyType provider
    refreshBookmark refreshedTime relatedColumnDetails remoteParameterName retainDataTillForceCalculate
    selectionExpressionBehavior showAsVariationsOnly sourceLineageTag sourceProviderType sourceQueryCulture start
    state statusDescription statusGraphic storageLocation stringIndex stringIndexingBehavior structureModifiedTime
    systemManaged table tableDetailPosition targetDescription targetFormatString timeout trendDescription trendGraphic
    valueFilterBehavior variations
""".split())  # noqa: SIM905
# Preview features that the document does not describe yet. A model that has one gets a remark about it.
NOT_YET = frozenset("""
    analyticsAIMetadata bindingInfoCollection excludedArtifacts expressionContext measureAnalysisDefinition
    metadataAccessPolicy packages
""".split())  # noqa: SIM905

_KNOWN = DESCRIBED | LEFT_OUT
_SPELLING = {name.lower(): name for name in _KNOWN | NOT_YET}  # reading is case-insensitive
_NAME = r"'(?:[^']|'')*'|[^\s=:'][^\s=:]*"
_PROPERTY = re.compile(r"(\w+)\s*:\s*(.*)")
_OBJECT = re.compile(rf"(ref\s+)?(\w+)(?:\s+({_NAME}))?\s*(?:(=)\s*(.*))?")
_FENCE = "```"

# An object's collection in model.bim, and the property that its "=" sets there.
_OBJECTS = {
    "table": ("tables", ""),
    "column": ("columns", "expression"),
    "measure": ("measures", "expression"),
    "hierarchy": ("hierarchies", ""),
    "calculationitem": ("calculationItems", "expression"),
    "member": ("members", "memberType"),
    "tablepermission": ("tablePermissions", "filterExpression"),
    "columnpermission": ("columnPermissions", "metadataPermission"),
    "expression": ("expressions", "expression"),
    "function": ("functions", "expression"),
    "perspectivetable": ("tables", ""),
    "perspectivecolumn": ("columns", ""),
    "perspectivemeasure": ("measures", ""),
    "perspectivehierarchy": ("hierarchies", ""),
    "cultureinfo": ("cultures", ""),
    "datasource": ("dataSources", "type"),
    "extendedproperty": ("extendedProperties", ""),
    "querygroup": ("queryGroups", ""),
}  # any other kind is kept under its own name with an "s"
# Objects without a name, and the property that their "=" sets.
_PARTS = {
    "formatstringdefinition": "expression",
    "detailrowsdefinition": "expression",
    "defaultdetailrowsdefinition": "expression",
    "datacoveragedefinition": "expression",
    "noselectionexpression": "expression",
    "multipleoremptyselectionexpression": "expression",
    "linguisticmetadata": "content",
}
# Properties that name another object: quotes around that name are not part of it.
_REFERENCES = {"sortByColumn", "column", "expressionSource", "queryGroup", "primaryColumn", "dataSource"}
_TRANSLATED = {"caption": "translatedCaption", "description": "translatedDescription",
               "displayFolder": "translatedDisplayFolder"}


def unquote(name: str) -> str:
    return name[1:-1].replace("''", "'") if len(name) > 1 and name[0] == name[-1] == "'" else name


def split_reference(reference: str) -> tuple[str, str] | None:
    """The two names in ``Table.Column``; one that holds a dot or a space is quoted."""
    match = re.fullmatch(r"('(?:[^']|'')+'|[^.'\s]+)\.('(?:[^']|'')+'|[^'\s]+)", reference.strip())
    return (unquote(match[1]), unquote(match[2])) if match else None


def read_model(folder: Path) -> tuple[dict[str, Any], list[str]]:
    """The model in this ``.SemanticModel`` or ``.Dataset`` folder, and what could not be read."""
    definition, single = folder / "definition", folder / "model.bim"
    if not definition.is_dir() and single.is_file():
        try:
            database = json.loads(single.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            database = None
        if not isinstance(database, dict) or not isinstance(database.get("model"), dict):
            return {"model": {}}, ["model.bim is not readable"]
        return database, []
    texts, problems = [], []
    for file in sorted(definition.rglob("*.tmdl")):
        try:
            texts.append((file.relative_to(definition).as_posix(), file.read_text(encoding="utf-8-sig")))
        except (OSError, UnicodeError):
            problems.append(f"{file.name} is not readable")
    database, unread = read_tmdl(texts)
    return database, problems + unread


def read_tmdl(texts: Iterable[tuple[str, str]]) -> tuple[dict[str, Any], list[str]]:
    """The model that these (file name, TMDL text) pairs describe together; an object may be spread over several."""
    reader, problems = _Reader(), []
    for name, text in texts:
        unread = reader.read(text)
        if unread:
            problems.append(f"{name}: {unread} line{'s' * (unread > 1)} could not be read")
    _finish(reader.model)
    return reader.database, problems


def unknown_names(item: dict[str, Any]) -> Counter[str]:
    """What the model contains that is neither described nor left out on purpose, and how often."""
    found: Counter[str] = Counter()
    for key, value in item.items():
        children = value if isinstance(value, list) else [value]
        if key not in _KNOWN:
            found[key] += len(children)
        elif key in DESCRIBED:
            for child in children:
                if isinstance(child, dict):
                    found += unknown_names(child)
    return found


class _Reader:
    """One pass over the lines, with the objects that are open at each level of indentation."""

    def __init__(self) -> None:
        self.model: dict[str, Any] = {}
        self.database: dict[str, Any] = {"model": self.model}
        self._named: dict[tuple[int, str], dict[str, Any]] = {}  # (id of the collection, name) -> object

    def read(self, text: str) -> int:
        """Add the objects in one text to the model. Returns how many lines are no TMDL."""
        lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        # A level is one tab, or as many spaces as the first indented line has.
        unit = next((len(s) - len(s.lstrip(" ")) for s in lines if s[:1] == " " and s.strip()), 1)
        above: list[tuple[int, dict[str, Any]]] = []  # (level, object), from the outermost to the current one
        description: list[str] = []
        unread = position = 0
        while position < len(lines):
            line = lines[position]
            position += 1
            statement = line.strip()
            if not statement:
                continue
            if statement.startswith("///"):
                description.append(statement[3:].strip())
                continue
            level = _level(line, unit)
            while above and above[-1][0] >= level:
                above.pop()
            parent = above[-1][1] if above else self.model
            if found := _PROPERTY.fullmatch(statement):
                _set(parent, found[1], found[2].strip())
            elif found := _OBJECT.fullmatch(statement):
                reference, kind, name, equals, value = found.groups()
                if equals:
                    # "source = ..." is no object but a property, so everything that is deeper belongs to it.
                    has_properties = bool(name) or kind.lower() in _PARTS
                    value, position = _expression(lines, position, value.rstrip(), level + 1, unit, has_properties)
                item = self._object(parent, kind, name, value, bool(reference))
                if description and not reference:
                    item["description"] = "\n".join(description).strip()
                above.append((level, item))
            else:
                unread += 1
            description = []
        return unread

    def _object(self, parent: dict[str, Any], kind: str, name: str | None, value: str | None,
                reference: bool) -> dict[str, Any]:
        """The object that a declaration starts or continues, in the place where model.bim has it."""
        low = kind.lower()
        if low == "database":
            return self.database
        if low == "model":  # inside a translation it is the model's translation
            at_top = parent is self.model or parent is self.database
            return self.model if at_top else _part(parent, kind, None)
        if not name:
            return _part(parent, kind, value)
        collection, default = _OBJECTS.get(low, (f"{kind}s", ""))
        items, label = parent.setdefault(collection, []), unquote(name)
        item = self._named.get((id(items), label.lower()))
        if item is None:
            item = self._named[id(items), label.lower()] = {"folder" if low == "querygroup" else "name": label}
            if reference:
                item["_reference"] = True  # a mere reference: what is never declared does not exist
            items.append(item)
        if not reference:
            item.pop("_reference", None)
        if value is not None and low == "partition":
            item.setdefault("source", {})["type"] = value
        elif value is not None:
            item[default or "value"] = value
            if low == "column":
                item["type"] = "calculated"
        return item


def _level(line: str, unit: int) -> int:
    tabs = len(line) - len(line.lstrip("\t"))
    return tabs or (len(line) - len(line.lstrip(" "))) // unit


def _expression(lines: list[str], position: int, first: str, deep: int, unit: int,
                has_properties: bool) -> tuple[str, int]:
    """The text after "=", which goes on over the next lines that are ``deep`` enough; and the position after it.

    Power BI indents an expression one level more than the object's properties. Written by hand, it often stands at the
    same level: then it starts right after a bare "=" and ends at the first line that is a property.
    """
    if first == _FENCE:  # verbatim up to the closing fence, whose own indentation is the left edge
        end = next((i for i in range(position, len(lines)) if lines[i].strip() == _FENCE), len(lines))
        closing = lines[end] if end < len(lines) else ""
        edge = len(closing) - len(closing.lstrip())
        return "\n".join(_cut(line, edge) for line in lines[position:end]), end + 1
    end = position
    same_level = not has_properties
    for i in range(position, len(lines)):
        if not lines[i].strip():
            continue
        level = _level(lines[i], unit)
        if has_properties and level == deep and (not (same_level or (end == position and not first))
                                                 or _is_property(lines[i].strip())):
            break
        if level < deep:
            break
        same_level = same_level or level == deep
        end = i + 1
    block = lines[position:end]
    edge = next((len(line) - len(line.lstrip()) for line in block if line.strip()), 0)
    text = [first] * bool(first) + [_cut(line, edge) for line in block]
    return "\n".join(line.rstrip() for line in text).strip("\n"), end


def _is_property(statement: str) -> bool:
    """Whether this line is a property or a part of an object, and not DAX or M."""
    if found := _PROPERTY.fullmatch(statement):
        return found[1].lower() in _SPELLING
    if statement.startswith("///") or statement.lower() in _SPELLING:
        return True
    if found := _OBJECT.fullmatch(statement):
        kind = found[2].lower()
        return kind in _PARTS or bool(found[3]) and kind in ("annotation", "extendedproperty", "changedproperty")
    return False


def _cut(line: str, edge: int) -> str:
    """The line without its first ``edge`` characters, as far as these are blank."""
    return line[min(edge, len(line) - len(line.lstrip())):]


def _set(item: dict[str, Any], key: str, value: str) -> None:
    key = _SPELLING.get(key.lower(), key)
    if re.fullmatch(r'"(?:[^"]|"")*"', value):
        item[key] = value[1:-1].replace('""', '"')
    elif key in ("fromColumn", "toColumn") and (ends := split_reference(value)):
        item[key.replace("Column", "Table")], item[key] = ends
    elif key == "associatedColumn" or (key == "column" and "columns" in item):  # one line for each column
        item.setdefault(f"{key}s", []).append(unquote(value))
    elif key in _REFERENCES:
        item[key] = unquote(value)
    else:
        item[key] = {"true": True, "false": False}.get(value.lower(), value)


def _part(parent: dict[str, Any], kind: str, value: str | None) -> dict[str, Any]:
    """Something without a name: a flag, an expression, or an object of which there is one."""
    low = kind.lower()
    if low == "changedproperty":
        return {}
    if low == "calendarcolumngroup":
        group: dict[str, Any] = {"timeUnit": value} if value else {"columns": []}
        parent.setdefault("calendarColumnGroups", []).append(group)
        return group
    key, default = _SPELLING.get(low, kind), "expression" if low == "source" else _PARTS.get(low)
    if value is not None and default is None:
        parent[key] = value
        return {}
    part = parent.get(key)
    if not isinstance(part, dict):
        part = parent[key] = {}
    if value is not None and default is not None:
        part[default] = value
    return part


def _finish(item: dict[str, Any], translated: bool = False) -> None:
    """Turn a bare word that nothing followed (``isHidden``) into true, and drop what was only referred to."""
    for key, value in list(item.items()):
        if value == {}:
            item[key] = True
        elif isinstance(value, dict):
            _finish(value, translated or key == "translations")
        elif isinstance(value, list):
            item[key] = [child for child in value if not isinstance(child, dict) or "_reference" not in child
                         or len(child) > 2]
            for child in item[key]:
                if isinstance(child, dict):
                    child.pop("_reference", None)
                    _finish(child, translated)
        elif translated and key in _TRANSLATED:
            item[_TRANSLATED[key]] = item.pop(key)
