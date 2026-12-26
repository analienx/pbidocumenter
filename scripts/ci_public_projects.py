"""Check what is read from public Power BI projects against what is really in them.

Models are compared with Microsoft's own reader (scripts/model_judge). Microsoft offers none for reports, so those are
compared with plain counts over the raw files. The projects in scripts/public_projects.txt are downloaded for the check
only: the output holds repository names, positions and counts, never the projects' content.

    python scripts/ci_public_projects.py check --part 1/4 --judge judge/model_judge.dll --out counts.json
    python scripts/ci_public_projects.py total counts/*/counts.json
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
import zipfile
from collections import Counter
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from functools import cache
from pathlib import Path, PurePosixPath
from typing import Any
from xml.etree import ElementTree

from copiloter import PbipProject, SemanticModelExtractor, build_project_summary
from pbip_documenter import cli
from pbip_documenter.analysis import tmdl
from pbip_documenter.analysis.registries import automatic_date_table

PROJECTS = Path(__file__).with_name("public_projects.txt")
ROOT = Path(__file__).resolve().parents[1]
INVENTED = {
    ROOT / "pbip_documenter/tests/data/everything": "Everything",
    ROOT / "examples/contoso-retail": "Contoso Retail",
}
KEEP = {".pbip", ".pbir", ".pbism", ".pbidataset", ".tmdl", ".bim", ".json", ".dax"}
MODEL, REPORT = (".SemanticModel", ".Dataset"), ".Report"
MAX_FILE = 30_000_000
ENOUGH = {"reports": 150, "models": 130}  # fewer than this proves too little


class Facts(dict[str, dict[tuple[Any, ...], str]]):
    """kind of fact -> the fact itself -> where it was found."""

    def add(self, kind: str, where: str, *fact: Any) -> None:
        self.setdefault(kind, {})[fact] = where


def last_part(name: str) -> str:
    """Microsoft's library cuts Half.Of down to Of when the file has no quotes around it. The document keeps it all."""
    return name.rpartition(".")[2]


def words(value: Any) -> str:
    """The text on one line, so that only the words count."""
    return " ".join(layout(value).split())


def layout(value: Any) -> str:
    """The text with the author's line breaks and indentation."""
    text = "\n".join(map(str, value)) if isinstance(value, list) else str(value or "")
    return "\n".join(line.rstrip() for line in text.replace("\r\n", "\n").split("\n")).strip("\n")


# ---- models ------------------------------------------------------------------------------------------------------


def microsoft_model(database: dict[str, Any]) -> Facts:
    """The facts in a model as Microsoft's reader sees it."""
    facts, model = Facts(), database.get("model") or {}

    def described(kind: str, where: str, item: dict[str, Any], *path: str) -> None:
        if item.get("description"):
            facts.add("descriptions", where, kind, *path, words(item["description"]))

    described("model", "model", model)
    for i, table in enumerate(model.get("tables") or []):
        at, name = f"tables[{i}]", table["name"]
        facts.add("tables", at, name)
        described("table", at, table, name)
        if table.get("isHidden"):
            facts.add("hidden tables", at, name)
        for j, column in enumerate(table.get("columns") or []):
            if column.get("type") == "rowNumber":
                continue
            here, key = f"{at}.columns[{j}]", (name, column["name"])
            facts.add("columns", here, *key)
            described("column", here, column, *key)
            if column.get("dataType"):
                facts.add("column types", here, *key, column["dataType"])
            if column.get("isHidden"):
                facts.add("hidden columns", here, *key)
            if column.get("type") == "calculated":
                facts.add("calculated columns", here, *key, words(column.get("expression")))
            for setting in ("formatString", "summarizeBy", "sortByColumn", "displayFolder", "dataCategory"):
                if column.get(setting):
                    facts.add("column settings", here, *key, setting, words(column[setting]))
        for j, measure in enumerate(table.get("measures") or []):
            here, key = f"{at}.measures[{j}]", (name, measure["name"])
            facts.add("measures", here, *key)
            described("measure", here, measure, *key)
            facts.add("measure formulas", here, *key, words(measure.get("expression")))
            facts.add("formula layout", here, *key, layout(measure.get("expression")))
            for setting in ("formatString", "displayFolder", "isHidden"):
                if measure.get(setting):
                    facts.add("measure settings", here, *key, setting, words(measure[setting]))
            for kind, part in (("dynamic formats", "formatStringDefinition"), ("detail rows", "detailRowsDefinition")):
                if measure.get(part):
                    facts.add(kind, here, *key, words(measure[part].get("expression")))
            if measure.get("kpi"):
                facts.add("KPIs", here, *key, *(words(measure["kpi"].get(f"{part}Expression"))
                                                for part in ("target", "status", "trend")))
        for j, partition in enumerate(table.get("partitions") or []):
            here, source = f"{at}.partitions[{j}]", partition.get("source") or {}
            if source.get("type") == "calculationGroup":
                continue  # holds nothing, and the library adds it where the file has none
            facts.add("partitions", here, name, partition["name"], source.get("type"), partition.get("mode"))
            if source.get("expression"):
                facts.add("table queries", here, name, partition["name"], words(source["expression"]))
        for j, hierarchy in enumerate(table.get("hierarchies") or []):
            for k, level in enumerate(hierarchy.get("levels") or []):
                facts.add("hierarchy levels", f"{at}.hierarchies[{j}].levels[{k}]", name, hierarchy["name"],
                          level["name"], level.get("column"))
        group = table.get("calculationGroup") or {}
        for j, item in enumerate(group.get("calculationItems") or []):
            shown_as = (item.get("formatStringDefinition") or {}).get("expression")
            facts.add("calculation items", f"{at}.calculationGroup.calculationItems[{j}]", name, item["name"],
                      words(item.get("expression")), words(shown_as))
        if table.get("refreshPolicy"):
            policy = table["refreshPolicy"]
            facts.add("refresh policies", at, name, *(str(policy.get(key)) for key in (
                "rollingWindowPeriods", "rollingWindowGranularity", "incrementalPeriods", "incrementalGranularity")))
    for i, link in enumerate(model.get("relationships") or []):
        ends = (link["fromTable"], link["fromColumn"], link["toTable"], link["toColumn"])
        facts.add("relationships", f"relationships[{i}]", *ends)
        facts.add("relationship settings", f"relationships[{i}]", *ends, link.get("fromCardinality", "many"),
                  link.get("toCardinality", "one"), link.get("isActive", True),
                  link.get("crossFilteringBehavior", "oneDirection"))
    for i, role in enumerate(model.get("roles") or []):
        at, name = f"roles[{i}]", role["name"]
        facts.add("roles", at, name, role.get("modelPermission"))
        described("role", at, role, name)
        if role.get("members"):
            facts.add("role members", at, name, len(role["members"]))
        for j, permission in enumerate(role.get("tablePermissions") or []):
            here = f"{at}.tablePermissions[{j}]"
            if permission.get("filterExpression"):
                facts.add("row filters", here, name, permission["name"], words(permission["filterExpression"]))
            if permission.get("metadataPermission") == "none":
                facts.add("hidden by a role", here, name, permission["name"], None)
            for column in permission.get("columnPermissions") or []:
                if column.get("metadataPermission") == "none":
                    facts.add("hidden by a role", here, name, permission["name"], column["name"])
    for kind, collection in (("shared queries", "expressions"), ("DAX functions", "functions")):
        for i, item in enumerate(model.get(collection) or []):
            name = last_part(item["name"]) if collection == "functions" else item["name"]
            facts.add(kind, f"{collection}[{i}]", name, words(item.get("expression")))
            described(collection, f"{collection}[{i}]", item, name)
    for i, perspective in enumerate(model.get("perspectives") or []):
        for table in perspective.get("tables") or []:
            for kind in ("columns", "measures", "hierarchies"):
                for item in table.get(kind) or []:
                    facts.add("perspective items", f"perspectives[{i}]", perspective["name"], table["name"], kind,
                              item["name"])
    for i, culture in enumerate(model.get("cultures") or []):
        for path, texts in _translated((culture.get("translations") or {}).get("model") or {}, ()):
            for kind, text in texts:
                facts.add("translations", f"cultures[{i}]", culture["name"], *path, kind, words(text))
    return facts


def _translated(item: dict[str, Any], path: tuple[str, ...]) -> Iterator[tuple[tuple[str, ...], list[tuple[str, str]]]]:
    texts = [(kind, item[f"translated{kind}"]) for kind in ("Caption", "Description", "DisplayFolder")
             if item.get(f"translated{kind}")]
    if texts:
        yield path, texts
    for kind in ("tables", "columns", "measures", "hierarchies", "levels"):
        for child in item.get(kind) or []:
            yield from _translated(child, (*path, kind, child["name"]))


def unlisted_names(schema: dict[str, Any]) -> list[str]:
    """What Microsoft's format can hold that the reader neither describes nor leaves out on purpose."""
    found: set[str] = set()

    def look(part: Any) -> None:
        if isinstance(part, dict):
            for name, value in (part.get("properties") or {}).items():
                if name not in tmdl.DESCRIBED | tmdl.LEFT_OUT | tmdl.NOT_YET:
                    found.add(name)
                if name not in tmdl.LEFT_OUT | tmdl.NOT_YET:
                    look(value)
            for key, value in part.items():
                if key != "properties":
                    look(value)
        elif isinstance(part, list):
            for value in part:
                look(value)

    look(schema)
    return sorted(found)


def our_model(sm: dict[str, Any]) -> Facts:
    """The same facts as our summary holds them."""
    facts = Facts()

    def described(kind: str, item: dict[str, Any], *path: str) -> None:
        if item.get("description"):
            facts.add("descriptions", "", kind, *path, words(item["description"]))

    described("model", sm.get("model") or {})
    for table in sm.get("tables") or []:
        name = table.get("name")
        facts.add("tables", "", name)
        described("table", table, name)
        if table.get("is_hidden"):
            facts.add("hidden tables", "", name)
        for column in table.get("columns") or []:
            key = (name, column["name"])
            facts.add("columns", "", *key)
            described("column", column, *key)
            if column.get("data_type"):
                facts.add("column types", "", *key, column["data_type"])
            if column.get("is_hidden"):
                facts.add("hidden columns", "", *key)
            if column.get("expression"):
                facts.add("calculated columns", "", *key, words(column["expression"]))
            for setting, ours in (("formatString", "format_string"), ("summarizeBy", "summarize_by"),
                                  ("sortByColumn", "sort_by_column"), ("displayFolder", "display_folder"),
                                  ("dataCategory", "data_category")):
                if column.get(ours):
                    facts.add("column settings", "", *key, setting, words(column[ours]))
        for measure in table.get("measures") or []:
            key = (name, measure["name"])
            facts.add("measures", "", *key)
            described("measure", measure, *key)
            facts.add("measure formulas", "", *key, words(measure.get("expression")))
            facts.add("formula layout", "", *key, layout(measure.get("expression")))
            for setting, ours in (("formatString", "format_string"), ("displayFolder", "display_folder"),
                                  ("isHidden", "is_hidden")):
                if measure.get(ours):
                    facts.add("measure settings", "", *key, setting, words(measure[ours]))
            for kind, ours in (("dynamic formats", "format_expression"), ("detail rows", "detail_rows")):
                if measure.get(ours):
                    facts.add(kind, "", *key, words(measure[ours]))
            if measure.get("kpi"):
                facts.add("KPIs", "", *key, *(words(measure["kpi"].get(p)) for p in ("target", "status", "trend")))
        for part in (p for p in table.get("partitions") or [] if p.get("type") != "calculationGroup"):
            facts.add("partitions", "", name, part["name"], part.get("type"), part.get("mode"))
            query = part.get("m_expression") or part.get("calculated_dax")
            if query:
                facts.add("table queries", "", name, part["name"], words(query))
        for hierarchy in table.get("hierarchies") or []:
            for level in hierarchy.get("levels") or []:
                facts.add("hierarchy levels", "", name, hierarchy["name"], level["name"], level.get("column"))
        for item in table.get("calculation_items") or []:
            facts.add("calculation items", "", name, item["name"], words(item.get("expression")),
                      words(item.get("format_string_expression")))
        if table.get("refresh_policy"):
            policy = table["refresh_policy"]
            facts.add("refresh policies", "", name, *(str(policy.get(key)) for key in (
                "rollingWindowPeriods", "rollingWindowGranularity", "incrementalPeriods", "incrementalGranularity")))
    for link in sm.get("relationships") or []:
        ends = (link.get("from_table"), link.get("from_field"), link.get("to_table"), link.get("to_field"))
        facts.add("relationships", "", *ends)
        facts.add("relationship settings", "", *ends, link.get("from_cardinality"), link.get("to_cardinality"),
                  link.get("is_active", True), link.get("cross_filtering", "oneDirection"))
    for role in sm.get("roles") or []:
        name = role.get("name")
        facts.add("roles", "", name, role.get("model_permission"))
        described("role", role, name)
        if role.get("member_count"):
            facts.add("role members", "", name, role["member_count"])
        for permission in role.get("table_permissions") or []:
            facts.add("row filters", "", name, permission["table"], words(permission["expression"]))
        for hidden in role.get("hidden_objects") or []:
            facts.add("hidden by a role", "", name, hidden["table"], hidden.get("column"))
    for kind, ours, body in (("shared queries", "expressions", "expression"), ("DAX functions", "functions", "body")):
        for item in sm.get(ours) or []:
            name = last_part(item["name"]) if ours == "functions" else item["name"]
            facts.add(kind, "", name, words(item.get(body)))
            described(ours, item, name)
    for perspective in sm.get("perspectives") or []:
        for table in perspective["tables"]:
            for kind in ("columns", "measures", "hierarchies"):
                for item in table.get(kind) or []:
                    facts.add("perspective items", "", perspective["name"], table["name"], kind, item)
    for text in sm.get("translations") or []:
        facts.add("translations", "", text["culture"], *text["path"], text["kind"], words(text["text"]))
    return facts


# ---- reports -----------------------------------------------------------------------------------------------------


def load(source: Any, default: Any = None) -> Any:
    """JSON from a file, or from the text that the old report format keeps inside its JSON."""
    if isinstance(source, Path):
        return json.loads(source.read_text("utf-8-sig"))
    return json.loads(source) if isinstance(source, str) else source if source is not None else default


def literal(properties: dict[str, Any], name: str) -> str:
    value = ((properties.get(name) or {}).get("expr") or {}).get("Literal", {}).get("Value")
    text = str(value or "")
    return text[1:-1].replace("''", "'") if text[:1] == "'" else text


def pairs(node: Any, aliases: dict[str, str] | None = None) -> Iterator[tuple[str, str]]:
    """Every table and field named anywhere below this node."""
    if isinstance(node, list):
        for item in node:
            yield from pairs(item, aliases)
    elif isinstance(node, dict):
        if isinstance(node.get("From"), list):
            named = {f["Name"]: f["Entity"] for f in node["From"] if "Name" in f and "Entity" in f}
            aliases = {**(aliases or {}), **named}
        inner = node.get("Expression")
        if "Property" in node and isinstance(inner, dict) and isinstance(inner.get("SourceRef"), dict):
            source = inner["SourceRef"]
            table = source.get("Entity") or (aliases or {}).get(source.get("Source", ""))
            if table:
                yield table, node["Property"]
        for value in node.values():
            yield from pairs(value, aliases)


def _new_format(report: Path) -> dict[str, Any]:
    definition, pages = report / "definition", []
    for file in sorted(definition.glob("pages/*/page.json")):
        page, visuals = load(file), []
        for visual in map(load, sorted(file.parent.glob("visuals/*/visual.json"))):
            inside = visual.get("visual") or {}
            state = (inside.get("query") or {}).get("queryState") or {}
            visuals.append({
                "id": visual["name"], "group": visual.get("visualGroup"), "parent": visual.get("parentGroupName"),
                "hidden": bool(visual.get("isHidden")), "at": visual.get("position") or {}, "raw": visual,
                "frame": inside.get("visualContainerObjects") or {}, "filters": visual.get("filterConfig") or {},
                "fields": [p.get("field") for role in state.values() for p in role.get("projections") or []],
                "sync": (inside.get("syncGroup") or {}).get("groupName"),
            })
        pages.append({"id": page["name"], "hidden": page.get("visibility") == "HiddenInViewMode", "raw": page,
                      "filters": page.get("filterConfig") or {}, "visuals": visuals,
                      "mobile": any(file.parent.glob("visuals/*/mobile.json"))})
    whole = load(definition / "report.json") if (definition / "report.json").is_file() else {}
    marks = [load(f) for f in sorted(definition.glob("bookmarks/*.bookmark.json"))]
    order = definition / "bookmarks" / "bookmarks.json"
    groups = [item for item in (load(order).get("items") or [] if order.is_file() else []) if item.get("children")]
    extra = definition / "reportExtensions.json"
    return {
        "pages": pages, "filters": whole.get("filterConfig") or {}, "raw": [whole, marks],
        "bookmarks": [(m["name"], m.get("displayName")) for m in marks],
        "grouped": [(g.get("displayName"), child) for g in groups for child in g["children"]],
        "measures": (load(extra) if extra.is_file() else {}).get("entities") or [],
    }


def _old_format(report: Path) -> dict[str, Any]:
    whole = load(report / "report.json")
    settings, pages = load(whole.get("config"), {}), []
    for section in whole.get("sections") or []:
        config, visuals = load(section.get("config"), {}), []
        for container in section.get("visualContainers") or []:
            inside = load(container.get("config"), {})
            single, group = inside.get("singleVisual") or {}, inside.get("singleVisualGroup")
            query = single.get("prototypeQuery") or {}
            named = {s.get("Name"): s for s in query.get("Select") or []}
            asked = [p.get("queryRef") for role in (single.get("projections") or {}).values() for p in role]
            hidden = (single.get("display") or {}).get("mode") == "hidden" or bool((group or {}).get("isHidden"))
            visuals.append({
                "id": inside.get("name"), "group": group, "parent": inside.get("parentGroupName"), "hidden": hidden,
                "at": container, "raw": [inside, load(container.get("filters"), [])],
                "frame": single.get("vcObjects") or {}, "filters": {"filters": load(container.get("filters"), [])},
                "fields": [{"From": query.get("From"), "field": named[ref]} for ref in asked if ref in named],
                "sync": (single.get("syncGroup") or {}).get("groupName"),
            })
        pages.append({"id": section["name"], "hidden": config.get("visibility") == 1, "visuals": visuals,
                      "raw": [config, load(section.get("filters"), [])],
                      "filters": {"filters": load(section.get("filters"), [])},
                      "mobile": any(entry.get("id") == 1 for c in section.get("visualContainers") or []
                                    for entry in load(c.get("config"), {}).get("layouts") or [])})
    marks = settings.get("bookmarks") or []
    single_marks = [m for m in marks if not m.get("children")] + [c for m in marks for c in m.get("children") or []]
    return {
        "pages": pages, "filters": {"filters": load(whole.get("filters"), [])},
        "raw": [settings, load(whole.get("filters"), []),
                *(load(pod.get("parameters")) for pod in whole.get("pods") or [])],
        "bookmarks": [(m["name"], m.get("displayName")) for m in single_marks],
        "grouped": [(m.get("displayName"), child["name"]) for m in marks for child in m.get("children") or []],
        "measures": [e for x in settings.get("modelExtensions") or [] for e in x.get("entities") or []],
    }


def raw_report(report: Path) -> Facts:
    """The facts in a report, counted straight from its files."""
    is_new = (report / "definition" / "pages").is_dir()
    source, facts = (_new_format if is_new else _old_format)(report), Facts()

    def filters(where: str, holder: dict[str, Any], *owner: Any) -> None:
        for n in range(sum(bool(f.get("filter")) for f in holder.get("filters") or [])):
            facts.add("filters with a condition", where, *owner, n)

    filters("report", source["filters"], "report")
    for i, page in enumerate(source["pages"]):
        at, by_id = f"pages[{i}]", {v["id"]: v for v in page["visuals"]}
        facts.add("pages", at, page["id"])
        if page["hidden"]:
            facts.add("hidden pages", at, page["id"])
        if page["mobile"]:
            facts.add("mobile layouts", at, page["id"])
        filters(at, page["filters"], page["id"])
        for j, visual in enumerate(page["visuals"]):
            here, key = f"{at}.visuals[{j}]", (page["id"], visual["id"])
            facts.add("visual groups" if visual["group"] else "visuals", here, *key)
            chain = [visual]
            while chain[-1]["parent"] in by_id and len(chain) < 50:
                chain.append(by_id[chain[-1]["parent"]])
            if visual["group"]:
                continue
            if any(v["hidden"] for v in chain):
                facts.add("hidden visuals", here, *key)
            facts.add("visual positions", here, *key, *(round(sum(v["at"].get(axis) or 0 for v in chain))
                                                        for axis in ("x", "y")))
            filters(here, visual["filters"], *key)
            for table, field in {p for f in visual["fields"] for p in pairs(f)}:
                facts.add("fields in visuals", here, *key, table, field)
            title = next((e.get("properties") or {} for e in visual["frame"].get("title") or []), {})
            if words(literal(title, "text")) and literal(title, "show") != "false":
                facts.add("visual titles", here, *key, words(literal(title, "text")))
            link = next((e.get("properties") or {} for e in visual["frame"].get("visualLink") or []), {})
            if literal(link, "bookmark") and literal(link, "show") == "true" and literal(link, "type") == "Bookmark":
                facts.add("bookmark buttons", here, *key, literal(link, "bookmark"))
            if visual["sync"]:
                facts.add("synced slicers", here, *key, visual["sync"])
    for table, field in set(pairs(source["raw"])) | {
            p for page in source["pages"] for part in (page, *page["visuals"]) for p in pairs(part["raw"])}:
        facts.add("fields used anywhere", "", table, field)
    for i, mark in enumerate(source["bookmarks"]):
        facts.add("bookmarks", f"bookmarks[{i}]", *mark)
    for i, grouped in enumerate(source["grouped"]):
        facts.add("grouped bookmarks", f"bookmark groups[{i}]", *grouped)
    for i, entity in enumerate(source["measures"]):
        for j, measure in enumerate(entity.get("measures") or []):
            facts.add("report measures", f"entities[{i}].measures[{j}]", entity["name"], measure["name"],
                      words(measure.get("expression")))
    return facts


def our_report(report: dict[str, Any]) -> Facts:
    """The same facts as our summary holds them."""
    facts = Facts()

    def filters(holder: list[dict[str, Any]], *owner: Any) -> None:
        for n, item in enumerate(f for f in holder if f.get("condition")):
            facts.add("filters with a condition", "", *owner, n)
            if item.get("condition_unknown"):
                facts.add("filters not put into words", "", *owner, n)

    filters(report.get("report_filters") or [], "report")
    for page in report.get("pages") or []:
        facts.add("pages", "", page["id"])
        if page.get("is_hidden"):
            facts.add("hidden pages", "", page["id"])
        if page.get("mobile_visuals"):
            facts.add("mobile layouts", "", page["id"])
        filters(page.get("filters") or [], page["id"])
        for group in page.get("groups") or []:
            facts.add("visual groups", "", page["id"], group["id"])
        for visual in page.get("visuals") or []:
            key = (page["id"], visual["id"])
            facts.add("visuals", "", *key)
            if visual.get("is_hidden"):
                facts.add("hidden visuals", "", *key)
            position = visual.get("position") or {}
            facts.add("visual positions", "", *key, *(round(position.get(axis) or 0) for axis in ("x", "y")))
            filters(visual.get("filters") or [], *key)
            for field in visual.get("fields") or []:
                for table, name in field["references"]:
                    facts.add("fields in visuals", "", *key, table, name)
            if visual.get("title") and not visual.get("title_from_field"):
                facts.add("visual titles", "", *key, words(visual["title"]))
            action = visual.get("action") or {}
            if action.get("target_bookmark_id"):
                facts.add("bookmark buttons", "", *key, action["target_bookmark_id"])
            if visual.get("sync_group"):
                facts.add("synced slicers", "", *key, visual["sync_group"])
    for table, field in report.get("used_fields") or []:
        facts.add("fields used anywhere", "", table, field)
    for mark in report.get("bookmarks") or []:
        facts.add("bookmarks", "", mark["id"], mark.get("display_name"))
        if mark.get("group"):
            facts.add("grouped bookmarks", "", mark["group"], mark["id"])
    for measure in report.get("report_measures") or []:
        facts.add("report measures", "", measure["table"], measure["name"], words(measure.get("expression")))
    return facts


# ---- the check ---------------------------------------------------------------------------------------------------


def compare(wanted: Facts, found: Facts) -> tuple[dict[str, list[int]], list[str]]:
    """Per kind: how many there are, how many we have right, how many we made up; and where the others are."""
    counts, problems = {}, []
    for kind in wanted.keys() | found.keys():
        want, have = wanted.get(kind, {}), found.get(kind, {})
        missing, extra = [want[fact] for fact in want.keys() - have.keys()], len(have.keys() - want.keys())
        counts[kind] = [len(want), len(want) - len(missing), extra]
        if missing or extra:
            shown = ", ".join(sorted(filter(None, missing))[:3])
            problems.append(f"{kind}: {len(missing)} missing, {extra} extra" + (f" ({shown})" if shown else ""))
    return counts, problems


def fetch(repository: str, commit: str, target: Path) -> bool:
    """Download the Power BI files of one repository; False when it is no longer there."""
    url = f"https://codeload.github.com/{repository}/tar.gz/{commit}"
    try:
        with urllib.request.urlopen(url, timeout=90) as response, \
                tarfile.open(fileobj=response, mode="r|gz") as archive:
            for member in archive:
                path = PurePosixPath(member.name)
                if not member.isfile() or member.size > MAX_FILE or path.is_absolute() or ".." in path.parts:
                    continue
                inside = any(part.endswith((*MODEL, REPORT)) for part in path.parts[:-1])
                if path.suffix == ".pbip" or inside and (path.suffix.lower() in KEEP or path.name == ".platform"):
                    file = target.joinpath(*path.parts[1:])
                    file.parent.mkdir(parents=True, exist_ok=True)
                    content = archive.extractfile(member)
                    file.write_bytes(content.read() if content else b"")
    except OSError as error:
        print(f"SKIPPED {repository}: {type(error).__name__}")
        return False
    return True


def judge(folders: list[Path], program: Path) -> dict[str, dict[str, Any]]:
    """Every model as Microsoft's reader sees it, by folder."""
    run = subprocess.run(["dotnet", str(program)], input="\n".join(map(str, folders)), capture_output=True, text=True,
                         check=True, timeout=600)
    return {answer["folder"]: answer for answer in map(json.loads, run.stdout.splitlines())}


def check_model(folder: Path, answer: dict[str, Any]) -> tuple[dict[str, list[int]], list[str]]:
    try:
        summary = SemanticModelExtractor(folder).extract()
    except Exception as error:
        return {}, [f"reading failed: {type(error).__name__}"]
    if answer["error"]:  # not a valid model for Microsoft's reader either: reading it must only not fail
        return {"models Microsoft's reader rejects": [1, 1, 0]}, []
    wanted = microsoft_model(json.loads(answer["model"]))
    counts, problems = compare(wanted, our_model(summary))
    problems += [warning.partition(": ")[2] for warning in summary["warnings"] if "could not be read" in warning]
    # The same model in the older file format must give the same result.
    with tempfile.TemporaryDirectory(suffix=".Dataset") as older:
        Path(older, "model.bim").write_text(answer["model"], "utf-8")
        same, different = compare(wanted, our_model(SemanticModelExtractor(Path(older)).extract()))
    counts["facts read again from model.bim"] = [sum(n[i] for n in same.values()) for i in range(3)]
    return counts, problems + [f"as model.bim: {problem}" for problem in different]


def check_invented(program: Path) -> list[str]:
    """Our own projects must be what Microsoft's software would accept. Their content may be printed."""
    from jsonschema import Draft7Validator
    from referencing import Registry, Resource

    def schema(address: str) -> Resource[Any]:
        with urllib.request.urlopen(address, timeout=60) as response:
            return Resource.from_contents(json.load(response))

    registry: Registry[Any] = Registry(retrieve=cache(schema))
    problems = []
    for project, name in INVENTED.items():
        for file in sorted(path for path in project.rglob("*") if path.is_file()):
            if file.suffix not in (".json", ".pbip", ".pbir", ".pbism") and file.name != ".platform":
                continue
            content = load(file)
            address = content.get("$schema", "")
            if address.startswith("https://developer.microsoft.com/"):
                errors = Draft7Validator({"$ref": address}, registry=registry).iter_errors(content)
                problems += [f"{file.relative_to(project)}: {e.json_path}: {e.message[:200]}" for e in errors]
        folder = project / f"{name}.SemanticModel"
        answer = judge([folder], program)[str(folder)]
        if answer["error"]:
            problems.append(f"{name} rejected by Microsoft's reader: {answer['error']} {answer['message']}")
            continue
        summary = build_project_summary(PbipProject(project))
        for wanted, ours in ((microsoft_model(json.loads(answer["model"])), our_model(summary["semantic_model"])),
                             (raw_report(project / f"{name}.Report"), our_report(summary["report"]))):
            for kind in wanted.keys() | ours.keys():
                want, have = wanted.get(kind, {}).keys(), ours.get(kind, {}).keys()
                problems += [f"{name}: {kind}: missing {fact}" for fact in want - have]
                problems += [f"{name}: {kind}: made up {fact}" for fact in have - want]
    return problems


def expected_text(summary: dict[str, Any], mode: str) -> Facts:
    """What a document of this project has to say, by kind. Power BI's own date tables are only counted in it."""
    facts, model, report = Facts(), summary.get("semantic_model") or {}, summary.get("report") or {}

    def say(kind: str, *texts: Any) -> None:
        for text in filter(None, map(words, texts)):
            facts.add(f"{kind} in the {mode} document", "", text)

    tables, pages = model.get("tables") or [], report.get("pages") or []
    detailed = [t for t in tables if not automatic_date_table(t["name"])]
    visuals = [v for page in pages for v in page["visuals"]]
    measures = [m for t in tables for m in t["measures"]] + (report.get("report_measures") or [])
    say("names", *(i["name"] for i in [*tables, *measures]),
        *(i["name"] for kind in ("roles", "functions", "perspectives") for i in model.get(kind) or []),
        *(b["group"] for b in report.get("bookmarks") or [] if b.get("group")),
        *(i["name"] for t in tables for i in t["calculation_items"]), *(page["display_name"] for page in pages),
        *(c["name"] for t in detailed for c in t["columns"] if mode == "full" or c.get("expression")),
        *(c["name"] for v in visuals for c in v.get("calculations") or []),
        *(name for t in detailed for h in t.get("hierarchies") or [] if mode == "full"
          for name in (h["name"], *(part for level in h["levels"] for part in (level["name"], level.get("column"))))),
        *(b["display_name"] for b in report.get("bookmarks") or []))
    say("descriptions", *(i.get("description") for i in [*tables, *measures, *(model.get("roles") or [])]),
        *(i.get("description") for t in tables for i in t["calculation_items"]),
        *(c.get("description") for t in detailed for c in t["columns"] if mode == "full" or c.get("expression")))
    say("filters", *(f.get("condition") for holder in ({"filters": report.get("report_filters")}, *pages,
                                                      *(visuals if mode == "full" else []))
                     for f in holder.get("filters") or []))
    say("visual titles", *(v.get("title") for v in visuals if v.get("fields") and mode == "full"))
    if mode == "full":
        say("formulas", *(m.get("expression") for m in measures), *(m.get("format_expression") for m in measures),
            *(c.get("expression") for t in detailed for c in t["columns"]),
            *(i.get("expression") for t in tables for i in t["calculation_items"]),
            *(p["expression"] for r in model.get("roles") or [] for p in r["table_permissions"]),
            *(q["expression"] for q in model.get("dax_queries") or []))
    return facts


def missing_text(document: Path, wanted: Facts) -> dict[str, list[int]]:
    """How much of the wanted text a Word document has."""
    with zipfile.ZipFile(document) as package:
        root = ElementTree.fromstring(package.read("word/document.xml"))
    parts = []
    for node in root.iter():
        kind = node.tag.rpartition("}")[2]
        parts.append(node.text or "" if kind == "t" else " " if kind in ("p", "br", "tab") else "")
    text = words("".join(parts))
    return {kind: [len(facts), sum(fact[0] in text for fact in facts), 0] for kind, facts in wanted.items()}


def check_report(folder: Path, output: Path) -> tuple[dict[str, list[int]], list[str], float]:
    try:
        wanted, readable = raw_report(folder), True
    except (ValueError, KeyError, TypeError, AttributeError):  # broken JSON, or not a report at all
        wanted, readable = Facts(), False
    slowest, counts, problems, summary = 0.0, {}, [], {}
    try:
        summary = build_project_summary(PbipProject(folder))
        if readable:
            report = summary.get("report") or {}
            counts, problems = compare(wanted, our_report(report))
            if report.get("unknown_items"):
                problems.append(f"not put into words: {report['unknown_items']}")
    except Exception as error:
        problems.append(f"reading failed: {type(error).__name__}")
    # A page folder that has lost its page.json: the tool must refuse, not leave the page out.
    incomplete = any(not (page / "page.json").is_file() for page in (folder / "definition" / "pages").glob("*/"))
    for mode in ("default", "full"):
        started, printed = time.perf_counter(), io.StringIO()
        try:
            with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(printed):
                code = cli.main([str(folder), "--mode", mode, "--fresh", "--output", str(output / f"{mode}.docx")])
        except Exception as error:
            code = type(error).__name__
        slowest = max(slowest, time.perf_counter() - started)
        if incomplete:
            counts[f"{mode} documents refused for a lost page"] = [1, int(code == 3), 0]
            continue
        counts[f"{mode} documents"] = [1, int(code == 0), 0]
        if code != 0 and readable:
            problems.append(f"{mode} document: exit code {code}")
        elif code == 0:
            said = missing_text(output / f"{mode}.docx", expected_text(summary, mode))
            problems += [f"{kind}: {n - there} missing" for kind, (n, there, _) in said.items() if n != there]
            counts.update(said)
    return counts, problems, slowest


def check(part: str, program: Path, out: Path) -> None:
    index, parts = map(int, part.split("/"))
    lines = [line.split() for line in PROJECTS.read_text("utf-8").splitlines() if line and line[0] != "#"]
    chosen, counts, problems, slowest = lines[index - 1::parts], Counter[str](), [], (0.0, "")
    facts: dict[str, list[int]] = {}

    def add(label: str, new: dict[str, list[int]], found: list[str]) -> None:
        for kind, numbers in new.items():
            facts[kind] = [a + b for a, b in zip(facts.get(kind, [0, 0, 0]), numbers, strict=True)]
        problems.extend(f"{label}: {problem}" for problem in found)

    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        with ThreadPoolExecutor(8) as pool:
            there = list(pool.map(lambda n: fetch(*chosen[n][:2], root / str(n)), range(len(chosen))))
        models, reports = [], []
        for n, (repository, *_) in enumerate(chosen):
            folders = sorted(d for d in (root / str(n)).rglob("*") if d.is_dir())
            found = [d for d in folders if d.suffix in MODEL
                     and ((d / "model.bim").is_file() or any((d / "definition").glob("*.tmdl")))]
            models += [(d, f"{repository} model {i}") for i, d in enumerate(found)]
            found = [d for d in folders if d.suffix == REPORT
                     and ((d / "report.json").is_file() or (d / "definition" / "pages").is_dir())]
            reports += [(d, f"{repository} report {i}") for i, d in enumerate(found)]
        counts.update(repositories=sum(there), unavailable=len(there) - sum(there), models=len(models),
                      reports=len(reports))
        answers = judge([d for d, _ in models], program)
        if index == 1:
            schema = subprocess.run(["dotnet", str(program), "--schema"], capture_output=True, text=True, check=True,
                                    timeout=120).stdout
            problems += [f"invented: {problem}" for problem in check_invented(program)]
            if names := unlisted_names(json.loads(schema)):
                problems.append(f"Microsoft's format: {len(names)} names on neither list: {', '.join(names)}")
        with ProcessPoolExecutor() as pool:
            jobs = [pool.submit(check_model, d, answers[str(d)]) for d, _ in models]
            for (_, label), job in zip(models, jobs, strict=True):
                add(label, *job.result())
            outputs = [root / f"out{i}" for i in range(len(reports))]
            waiting = [pool.submit(check_report, d, o) for (d, _), o in zip(reports, outputs, strict=True)]
            for (_, label), later in zip(reports, waiting, strict=True):
                new, found_problems, seconds = later.result()
                add(label, new, found_problems)
                slowest = max(slowest, (seconds, label))
    out.write_text(json.dumps({"counts": counts, "facts": facts, "problems": problems, "slowest": slowest}), "utf-8")
    print(f"{dict(counts)}; slowest document {slowest[0]:.1f} s ({slowest[1]})")
    print("\n".join(problems) or "No differences")


def total(files: list[Path]) -> int:
    """Add the parts up into one table; the exit code is the verdict."""
    parts = [json.loads(file.read_text("utf-8")) for file in files]
    counts: Counter[str] = sum((Counter(part["counts"]) for part in parts), Counter())
    facts: dict[str, list[int]] = {}
    for part in parts:
        for kind, numbers in part["facts"].items():
            facts[kind] = [a + b for a, b in zip(facts.get(kind, [0, 0, 0]), numbers, strict=True)]
    problems = [problem for part in parts for problem in part["problems"]]
    slowest = max(part["slowest"] for part in parts)
    print(f"### {counts['reports']} reports and {counts['models']} models from {counts['repositories']} public "
          f"repositories ({counts['unavailable']} unavailable)\n")
    print("| What | In the projects | Read correctly | Not in the projects |\n|---|--:|--:|--:|")
    for kind, (there, right, extra) in sorted(facts.items()):
        print(f"| {kind} | {there:,} | {right:,}{'' if right == there else ' :x:'} | {extra or ''} |")
    print(f"\nSlowest document: {slowest[0]:.1f} s ({slowest[1]}). Projects with differences: "
          f"{len({p.split(':')[0] for p in problems})}")
    short = [f"only {counts[kind]} {kind} could be read" for kind, least in ENOUGH.items() if counts[kind] < least]
    print("\n".join(f"- {line}" for line in short + problems[:150]))
    return int(bool(short or problems))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("check")
    one.add_argument("--part", default="1/1")
    one.add_argument("--judge", type=Path, required=True)
    one.add_argument("--out", type=Path, required=True)
    commands.add_parser("total").add_argument("files", type=Path, nargs="+")
    arguments = parser.parse_args()
    if arguments.command == "total":
        return total(arguments.files)
    check(arguments.part, arguments.judge, arguments.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
