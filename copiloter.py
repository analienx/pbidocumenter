#!/usr/bin/env python3
"""
copiloter.py - Non-interactive PBIP/PBIR preprocessor for Copilot-friendly documentation.

Scans the Reports subfolder next to this script, detects PBIP-style Power BI
project structures, extracts best-effort report and semantic model metadata,
and generates standardized documentation files:
  - project-summary.json   (structured metadata)
  - project-summary.md     (human-readable markdown)
  - copilot-input.md       (Copilot-optimized context)
  - manifest.json          (inventory of generated outputs)

Handles incomplete projects gracefully. Never fabricates missing values.
Supports both PBIP (legacy single report.json) and PBIR (per-page/per-visual files).
"""

import contextlib
import hashlib
import json
import os
import re
import sys
import typing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pbip_documenter.analysis import tmdl


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
def _get_script_dir() -> typing.Any:
    if getattr(sys, "frozen", False):
        return Path(sys.argv[0]).resolve().parent
    return Path(__file__).resolve().parent


SCRIPT_DIR = _get_script_dir()


def _resolve_reports_dir(cli_arg: str | None = None) -> typing.Any:
    """Resolve the reports directory from (in priority order):
    1. CLI argument / explicit path passed in
    2. PBIP_REPORTS env variable
    3. ./Reports in the working folder, else the one beside the script or executable
    """
    if cli_arg:
        return Path(cli_arg).expanduser().resolve()
    env = os.environ.get("PBIP_REPORTS", "").strip()
    if env:
        return Path(env).expanduser().resolve()
    here, beside = Path.cwd() / "Reports", SCRIPT_DIR / "Reports"
    # For an installed package "beside the script" is site-packages, where nobody keeps reports.
    return beside if beside.is_dir() and not here.is_dir() else here


REPORTS_DIR = _resolve_reports_dir()  # default; overridden by main() after arg parse


def _get_exe_dir() -> typing.Any:
    if getattr(sys, "frozen", False):
        return Path(sys.argv[0]).resolve().parent
    return SCRIPT_DIR


EXE_DIR = _get_exe_dir()


def _resolve_export_root(cli_arg: str | None = None) -> typing.Any:
    """Resolve export root in repository root (next to the EXE/script)."""
    if cli_arg:
        return Path(cli_arg).expanduser().resolve()
    return EXE_DIR / EXPORT_DIR_NAME


EXPORT_DIR_NAME = "Exported Documents"
UNKNOWN = "(not found)"
VERSION = "1.2.0"
EMIT_JSON = True  # Set True to also write project-summary.json
EMIT_MANIFEST = False  # Set True to also write manifest.json

# ---------------------------------------------------------------------------
# Utility helpers
# ---------------------------------------------------------------------------


def safe_read_json(path: Path) -> typing.Any:
    """Read a JSON file, return None on any failure."""
    try:
        with open(path, encoding="utf-8-sig") as f:
            return json.load(f)
    except Exception:
        return None


def safe_read_text(path: Path) -> typing.Any:
    """Read a text file, return None on any failure."""
    try:
        with open(path, encoding="utf-8-sig") as f:
            return f.read()
    except Exception:
        return None


def read_identity(folder: Path) -> dict[typing.Any, typing.Any]:
    """Name, type and ID of a report or model folder: from .platform, or from the two files that came before it."""
    platform = safe_read_json(folder / ".platform")
    if platform:
        about, config = platform.get("metadata", {}), platform.get("config", {})
    else:
        about, config = (safe_read_json(folder / f"item.{part}.json") or {} for part in ("metadata", "config"))
        if not about and not config:
            return {}
    return {"display_name": about.get("displayName", UNKNOWN), "type": about.get("type", UNKNOWN),
            "logical_id": config.get("logicalId", UNKNOWN)}


def file_hash(path: Path) -> typing.Any:
    """SHA-256 of a file for manifest integrity tracking."""
    try:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(8192), b""):
                h.update(chunk)
        return h.hexdigest()
    except Exception:
        return None


def timestamp_iso() -> typing.Any:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def write_json(path: Path, data: Any) -> typing.Any:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False, default=str)


def write_text(path: Path, text: str) -> typing.Any:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def rel(path: Path, base: Path = SCRIPT_DIR) -> typing.Any:
    """Return a portable relative-to-script-dir path string (always forward slashes)."""
    try:
        return path.resolve().relative_to(base.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


# Common first names (US/UK) for personal name detection
COMMON_FIRST_NAMES = frozenset(
    [
        "james",
        "john",
        "robert",
        "michael",
        "william",
        "david",
        "richard",
        "joseph",
        "thomas",
        "charles",
        "christopher",
        "daniel",
        "matthew",
        "anthony",
        "mark",
        "donald",
        "steven",
        "paul",
        "andrew",
        "joshua",
        "kenneth",
        "kevin",
        "brian",
        "george",
        "timothy",
        "ronald",
        "jason",
        "edward",
        "jeffrey",
        "ryan",
        "jacob",
        "gary",
        "nicholas",
        "eric",
        "jonathan",
        "stephen",
        "larry",
        "justin",
        "scott",
        "brandon",
        "benjamin",
        "samuel",
        "gregory",
        "frank",
        "alexander",
        "raymond",
        "patrick",
        "jack",
        "dennis",
        "jerry",
        "mary",
        "patricia",
        "jennifer",
        "linda",
        "elizabeth",
        "barbara",
        "susan",
        "jessica",
        "sarah",
        "karen",
        "nancy",
        "lisa",
        "betty",
        "margaret",
        "sandra",
        "ashley",
        "kimberly",
        "emily",
        "donna",
        "michelle",
        "dorothy",
        "carol",
        "amanda",
        "melissa",
        "deborah",
        "stephanie",
        "rebecca",
        "laura",
        "sharon",
        "cynthia",
        "kathleen",
        "amy",
        "shirley",
        "angela",
        "helen",
        "anna",
        "brenda",
        "pamela",
        "nicole",
        "samantha",
        "katherine",
        "emma",
        "ruth",
        "christine",
        "catherine",
        "debra",
        "rachel",
        "carolyn",
        "janet",
        "kathryn",
        "miranda",
        "taylor",
    ]
)


def looks_like_personal_name(name: str) -> typing.Any:
    """Heuristic to detect if a role name looks like a personal name rather than a functional role.

    Returns True if the name appears to be a person's name (e.g., 'Jane Doe', 'J. Smith')
    rather than a functional role name (e.g., 'Manager', 'Admin', 'Readers').

    Detection criteria:
    - Contains two or more capitalized words (firstname lastname pattern)
    - Contains a common first name
    - Not in UPPERCASE (functional roles often are)
    - Not a single word that looks like an acronym
    """
    if not name or len(name) < 2:
        return False

    name_lower = name.lower()
    words = name.split()

    # Single word names: check if it's a common first name AND not all uppercase
    if len(words) == 1:
        return name_lower in COMMON_FIRST_NAMES and not name.isupper()

    # Multiple words: check for personal name patterns
    # Pattern 1: Two or more capitalized words (Firstname Lastname)
    has_multiple_caps = sum(1 for w in words if w and w[0].isupper()) >= 2

    # Pattern 2: Contains a known first name
    has_first_name = any(w.lower() in COMMON_FIRST_NAMES for w in words)

    # Pattern 3: Not all uppercase (functional roles tend to be UPPERCASE)
    not_uppercase = not name.isupper()

    # Pattern 4: Average word length > 3 (acronyms tend to be short)
    avg_word_len = sum(len(w) for w in words) / len(words) if words else 0
    not_acronym_style = avg_word_len > 3

    # It's likely a personal name if it has multiple capitalized words OR contains a first name,
    # AND it doesn't look like an uppercase functional role
    return (has_multiple_caps or has_first_name) and not_uppercase and not_acronym_style


def estimate_parser_confidence(sm: dict) -> typing.Any:
    """Best-effort confidence label for semantic-model extraction coverage."""
    if not sm:
        return "low"
    warnings = len(sm.get("warnings", []) or [])
    tables = sm.get("table_count", 0) or 0
    cols = sm.get("total_columns", 0) or 0
    meas = sm.get("total_measures", 0) or 0
    rels = sm.get("relationship_count", 0) or 0
    score = 0
    if tables > 0:
        score += 2
    if cols > 0:
        score += 1
    if meas > 0:
        score += 1
    if rels > 0:
        score += 1
    score -= min(3, warnings)
    if score >= 4:
        return "high"
    if score >= 2:
        return "medium"
    return "low"


# ---------------------------------------------------------------------------
# Semantic model: from Microsoft's structure (see analysis/tmdl.py) to ours
# ---------------------------------------------------------------------------


def _text(value: Any) -> str:
    """Text or code; model.bim writes several lines as a list. The author's indentation stays."""
    text = "\n".join(map(str, value)) if isinstance(value, list) else str("" if value is None else value)
    return "\n".join(line.rstrip() for line in text.replace("\r\n", "\n").split("\n")).strip("\n")


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _pick(item: dict[str, Any], **names: str) -> dict[str, Any]:
    """The texts that are set, under our names: ``_pick(column, data_type="dataType")``."""
    return {ours: text for ours, theirs in names.items() if (text := _text(item.get(theirs)))}


def _code(item: dict[str, Any], part: str) -> str:
    """The expression in a part such as ``formatStringDefinition``."""
    return _text(_dict(item.get(part)).get("expression"))


def _column(column: dict[str, Any]) -> dict[str, Any]:
    result = {"name": column.get("name"), **_pick(
        column, description="description", data_type="dataType", format_string="formatString",
        source_column="sourceColumn", summarize_by="summarizeBy", sort_by_column="sortByColumn",
        data_category="dataCategory", display_folder="displayFolder")}
    if column.get("type") == "calculated":
        result["expression"] = _text(column.get("expression"))
    for ours, theirs in (("is_key", "isKey"), ("is_hidden", "isHidden")):
        if column.get(theirs):
            result[ours] = True
    if base := _dict(column.get("alternateOf")):  # this column holds a detail table's column, already added up
        result["aggregates"] = " ".join(filter(None, (
            _text(base.get("summarization")), ".".join(filter(None, map(_text, (
                base.get("baseTable"), base.get("baseColumn"))))))))
    return result


def _measure(measure: dict[str, Any]) -> dict[str, Any]:
    result = {"name": measure.get("name"), "expression": _text(measure.get("expression")), **_pick(
        measure, description="description", format_string="formatString", display_folder="displayFolder",
        data_category="dataCategory")}
    if measure.get("isHidden"):
        result["is_hidden"] = True
    for ours, theirs in (("format_expression", "formatStringDefinition"), ("detail_rows", "detailRowsDefinition")):
        if code := _code(measure, theirs):
            result[ours] = code
    if measure.get("kpi") is not None:
        result["has_kpi"] = True
        result["kpi"] = _pick(_dict(measure["kpi"]), target="targetExpression", status="statusExpression",
                              trend="trendExpression")
    return result


def _partition(partition: dict[str, Any]) -> dict[str, Any]:
    source = _dict(partition.get("source"))
    kind = _text(source.get("type"))
    result = {"name": partition.get("name"), "type": kind, **_pick(partition, mode="mode"),
              **_pick(source, native_query="query", expression_source="expressionSource")}
    if code := _text(source.get("expression")):
        result["calculated_dax" if kind == "calculated" else "m_expression"] = code
    if entity := _text(source.get("entityName")):  # Direct Lake and composite models name a table instead of a query
        result["entity"] = ".".join(filter(None, (_text(source.get("schemaName")), entity)))
    if coverage := _code(partition, "dataCoverageDefinition"):
        result["data_coverage"] = coverage
    return result


def _is_field_parameter(table: dict[str, Any]) -> bool:
    for column in table.get("columns") or []:
        for mark in column.get("extendedProperties") or []:
            if mark.get("name") == "ParameterMetadata":
                try:
                    value = mark["value"] if isinstance(mark.get("value"), dict) else json.loads(_text(mark["value"]))
                    return bool(value["kind"] == 2)
                except (KeyError, TypeError, ValueError):
                    return False
    return False


def _table(table: dict[str, Any]) -> dict[str, Any]:
    group = _dict(table.get("calculationGroup"))
    result: dict[str, Any] = {
        "name": table.get("name"),
        "data_category": _text(table.get("dataCategory")) or None,
        **_pick(table, description="description"),
        "columns": [_column(c) for c in table.get("columns") or [] if c.get("type") != "rowNumber"],
        "measures": [_measure(m) for m in table.get("measures") or []],
        "partitions": [_partition(p) for p in table.get("partitions") or []],
        "hierarchies": [
            {"name": h.get("name"), **_pick(h, description="description"), "is_hidden": bool(h.get("isHidden")),
             "levels": [{"name": i.get("name"), **_pick(i, column="column")} for i in h.get("levels") or []]}
            for h in table.get("hierarchies") or []],
        "calculation_items": [
            {"name": i.get("name"), "expression": _text(i.get("expression")), **_pick(i, description="description"),
             **({"format_string_expression": code} if (code := _code(i, "formatStringDefinition")) else {})}
            for i in group.get("calculationItems") or []],
        "is_calculation_group": table.get("calculationGroup") is not None,
        "calendars": [
            {"name": c.get("name"), **_pick(c, description="description"), "groups": [
                {"unit": _text(g.get("timeUnit")),
                 "columns": [*filter(None, [g.get("primaryColumn")]), *(g.get("associatedColumns") or []),
                             *(g.get("columns") or [])]}
                for g in c.get("calendarColumnGroups") or []]}
            for c in table.get("calendars") or []],
    }
    if table.get("isHidden"):
        result["is_hidden"] = True
    if table.get("excludeFromModelRefresh"):
        result["excluded_from_refresh"] = True
    if _is_field_parameter(table):
        result["is_field_parameter"] = True
    if result["is_calculation_group"]:
        result["calculation_group"] = {
            **_pick(group, precedence="precedence"),
            # What the group does when none, or several, of its items are selected.
            **{ours: code for ours, theirs in (("no_selection", "noSelectionExpression"),
                                               ("several_selected", "multipleOrEmptySelectionExpression"))
               if (code := _code(group, theirs))}}
    if code := _code(table, "defaultDetailRowsDefinition"):
        result["detail_rows"] = code
    if policy := _dict(table.get("refreshPolicy")):
        result["refresh_policy"] = {key: _text(value) for key, value in policy.items()}
    result["hierarchy_count"] = len(result["hierarchies"])
    result["calculation_item_count"] = len(result["calculation_items"])
    return result


def _relationship(link: dict[str, Any]) -> dict[str, Any]:
    result = {
        "id": link.get("name"),
        "from_table": link.get("fromTable"), "from_field": link.get("fromColumn"),
        "to_table": link.get("toTable"), "to_field": link.get("toColumn"),
        "from_cardinality": _text(link.get("fromCardinality")) or "many",
        "to_cardinality": _text(link.get("toCardinality")) or "one",
        **_pick(link, cross_filtering="crossFilteringBehavior", security_filtering="securityFilteringBehavior",
                join_on_date_behavior="joinOnDateBehavior"),
        "is_active": link.get("isActive") is not False,
    }
    result["cardinality"] = f"{result['from_cardinality']}-to-{result['to_cardinality']}"
    if link.get("relyOnReferentialIntegrity"):
        result["assumes_integrity"] = True
    return result


def _expression(expression: dict[str, Any]) -> dict[str, Any]:
    code = _text(expression.get("expression"))
    marks = {a.get("name"): _text(a.get("value")) for a in expression.get("annotations") or []}
    result = {"name": expression.get("name"), "expression": code, **_pick(
        expression, description="description", query_group="queryGroup", bound_to="parameterValuesColumn")}
    if marks.get("PBI_ResultType"):
        result["result_type"] = marks["PBI_ResultType"]
    if urls := re.findall(r'https?://[^\s"\')\]]+', code):
        result["data_sources"] = sorted(set(urls))
    return result


_PARAMETERS = re.compile(r"\s*(?:(?://[^\n]*\n|/\*.*?\*/)\s*)*\(([^)]*)\)\s*=>", re.DOTALL)


def _function(function: dict[str, Any]) -> dict[str, Any]:
    body = _text(function.get("expression"))
    parameters = _PARAMETERS.match(body)
    return {"name": function.get("name"), "params": " ".join(parameters[1].split()) if parameters else "",
            "body": body, **_pick(function, description="description")}


def _filter_complexity(permissions: list[dict[str, Any]]) -> str:
    score = 0
    for permission in permissions:
        code = permission["expression"].upper()
        if "VAR " in code or " RETURN" in code:
            score += 3
        elif any(sign in code for sign in ("CALCULATE(", "FILTER(", "&&", "||", " IN {")):
            score += 2
        else:
            score += 1
    return "high" if score >= 3 else "medium" if score == 2 else "low" if score else "none"


def _role(role: dict[str, Any]) -> dict[str, Any]:
    """A role's row filters and what it hides. Its members are only counted: their names stay out of the document."""
    name = role.get("name")
    filters, hidden = [], []
    for permission in role.get("tablePermissions") or []:
        table = permission.get("name")
        if code := _text(permission.get("filterExpression")):
            filters.append({"table": table, "expression": code, "filter": code})
        if permission.get("metadataPermission") == "none":
            hidden.append({"table": table, "column": None})
        hidden += [{"table": table, "column": column.get("name")}
                   for column in permission.get("columnPermissions") or []
                   if column.get("metadataPermission") == "none"]
    return {
        "name": name,
        **_pick(role, description="description"),
        "model_permission": _text(role.get("modelPermission")) or None,
        "table_permissions": filters,
        "tables": [f["table"] for f in filters],
        "hidden_objects": hidden,
        "member_count": len(role.get("members") or []),
        "looks_like_personal_name": looks_like_personal_name(name) if name else False,
        "filtered_table_count": len(filters),
        "has_rls": bool(filters),
        "role_filter_complexity": _filter_complexity(filters),
    }


def _model(model: dict[str, Any]) -> dict[str, Any]:
    marks = {a.get("name"): _text(a.get("value")) for a in model.get("annotations") or []}
    try:
        order = json.loads(marks.get("PBI_QueryOrder") or "[]")
    except ValueError:
        order = []
    return {
        "culture": _text(model.get("culture")) or None,
        **_pick(model, description="description", default_mode="defaultMode", default_data_view="defaultDataView"),
        "data_source_version": _text(model.get("defaultPowerBIDataSourceVersion")) or None,
        "table_refs": [t.get("name") for t in model.get("tables") or []],
        "query_groups": [g.get("folder") for g in model.get("queryGroups") or []],
        "query_order": order,
    }


def _translations(culture: str, item: dict[str, Any], path: list[str]) -> list[dict[str, Any]]:
    """Every translated name, description and folder, with the way to the object it belongs to."""
    found = [{"culture": culture, "path": path, "kind": kind, "text": text}
             for kind in ("Caption", "Description", "DisplayFolder") if (text := _text(item.get(f"translated{kind}")))]
    for kind in ("tables", "columns", "measures", "hierarchies", "levels"):
        for child in item.get(kind) or []:
            found += _translations(culture, child, [*path, kind, child.get("name")])
    return found


class TmdlParser:
    """One TMDL text by itself, for callers that hold a single file."""

    @staticmethod
    def _read(text: str | None, collection: str) -> list[dict[str, Any]]:
        database, _ = tmdl.read_tmdl([("", text or "")])
        return database["model"].get(collection) or []

    @staticmethod
    def parse_table(text: str) -> dict[str, Any]:
        return _table(next(iter(TmdlParser._read(text, "tables")), {}))

    @staticmethod
    def parse_role(text: str) -> dict[str, Any]:
        return _role(next(iter(TmdlParser._read(text, "roles")), {}))

    @staticmethod
    def parse_relationships(text: str) -> list[dict[str, Any]]:
        return [_relationship(link) for link in TmdlParser._read(text, "relationships")]


# ---------------------------------------------------------------------------
# PBIP Project Scanner
# ---------------------------------------------------------------------------


MODEL_FOLDERS = (".SemanticModel", ".Dataset")  # the second is the name that older versions of Power BI gave it


class PbipProject:
    """Represents one detected PBIP or PBIR project folder.

    Supports two layouts:
      A) Full PBIP:           folder contains *.pbip + Name.Report/ + Name.SemanticModel/ (or Name.Dataset/)
      B) Standalone .Report:  the folder *is* the .Report
    and two report formats: ``definition/pages/<name>/page.json`` with a file for each page and visual (PBIR), or
    one ``report.json`` with everything in it, as Power BI wrote it before.
    """

    def __init__(self: typing.Any, project_dir: Path) -> None:
        self.project_dir = project_dir
        self.name = project_dir.name
        self.pbip_file: Path | None = None
        self.pbip_data: dict | None = None
        self.pbir_file: Path | None = None  # definition.pbir inside .Report
        self.report_dir: Path | None = None
        self.semantic_model_dir: Path | None = None
        self.report_format: str = "unknown"  # "pbir" | "legacy" | "unknown"
        self.errors: list[str] = []
        self.warnings: list[str] = []
        self._detect_structure()

    def _detect_structure(self: typing.Any) -> typing.Any:
        """Walk the project directory and locate PBIP/PBIR artifacts."""

        # ── Layout B: this folder itself IS a .Report ──────────────────────
        if self.project_dir.name.endswith(".Report") and any(
            (self.project_dir / marker).exists()
            for marker in (".platform", "definition.pbir", "definition", "report.json")
        ):
            self.report_dir = self.project_dir
            self._detect_report_format()
            self.warnings.append("Standalone .Report folder (no .pbip wrapper)")
            # Fabric Git folders keep the model beside the report, with no .pbip to tie them together.
            self.semantic_model_dir = self._linked_model(self.project_dir.parent)
            return

        # ── Layout A: full PBIP/PBIR project ──────────────────────────────
        # .pbip file
        pbip_files = sorted(self.project_dir.glob("*.pbip"))
        if pbip_files:
            self.pbip_file = pbip_files[0]
            data = safe_read_json(self.pbip_file)
            self.pbip_data = data if isinstance(data, dict) else None
            if not self.pbip_data:
                self.warnings.append(f"Could not parse {self.pbip_file.name}")
        else:
            self.warnings.append("No .pbip file found")

        # .Report folder
        report_dirs = sorted(d for d in self.project_dir.iterdir() if d.is_dir() and d.name.endswith(".Report"))
        if report_dirs:
            named = self._report_named_in_pbip()
            self.report_dir = next((d for d in report_dirs if d.name == named), report_dirs[0])
            self._detect_report_format()
            others = [d.name for d in report_dirs if d != self.report_dir]
            if others:
                self.warnings.append(
                    f"Only {self.report_dir.name} is documented; this folder also holds {', '.join(others)}. "
                    "Pass a .Report folder to document that report"
                )
        else:
            self.warnings.append("No .Report folder found")

        # .SemanticModel folder
        sm_dirs = sorted((d for d in self.project_dir.iterdir() if d.is_dir() and d.name.endswith(MODEL_FOLDERS)),
                         key=lambda d: (d.suffix != MODEL_FOLDERS[0], d.name))
        if sm_dirs:
            # With several models in one folder, the report says which one is its own.
            linked = self._linked_model(self.project_dir) if len(sm_dirs) > 1 else None
            self.semantic_model_dir = linked or sm_dirs[0]
        else:
            self.warnings.append("No .SemanticModel folder found")

    def _report_named_in_pbip(self: typing.Any) -> str | None:
        """Folder name of the report the .pbip file points at."""
        artifacts = (self.pbip_data or {}).get("artifacts")
        for artifact in artifacts if isinstance(artifacts, list) else []:
            report = artifact.get("report") if isinstance(artifact, dict) else None
            path = report.get("path") if isinstance(report, dict) else None
            if isinstance(path, str) and path:
                return Path(path.replace("\\", "/")).name
        return None

    def _linked_model(self: typing.Any, inside: Path) -> Path | None:
        """The local model folder that definition.pbir references, only if it lies directly in ``inside``.

        The reference comes from the project file, so it must not be able to point the reader anywhere else on disk.
        """
        data = safe_read_json(self.pbir_file) if self.pbir_file else None
        reference = data.get("datasetReference") if isinstance(data, dict) else None
        by_path = reference.get("byPath") if isinstance(reference, dict) else None
        path = by_path.get("path") if isinstance(by_path, dict) else None
        if not isinstance(path, str) or not path:
            return None  # a live connection has no local model
        try:
            target = (self.report_dir / path.replace("\\", "/")).resolve()
        except (OSError, ValueError):  # not a path this system can express
            return None
        if target.name.endswith(MODEL_FOLDERS) and target.parent == inside.resolve() and target.is_dir():
            found: Path = inside / target.name
            return found
        self.warnings.append(f"The report's semantic model was not found at {path}; its tables and measures are missing")
        return None

    def _detect_report_format(self: typing.Any) -> typing.Any:
        """Find out which of the two formats the report has. Sets self.report_format and self.pbir_file."""
        if not self.report_dir:
            return

        # Check for definition.pbir (present in PBIR format)
        pbir_candidate = self.report_dir / "definition.pbir"
        if pbir_candidate.exists():
            self.pbir_file = pbir_candidate

        defn = self.report_dir / "definition"
        pages_dir = defn / "pages"

        # PBIR: pages directory with subfolders containing page.json
        if pages_dir.is_dir():
            page_subdirs = [d for d in pages_dir.iterdir() if d.is_dir() and (d / "page.json").exists()]
            if page_subdirs:
                self.report_format = "pbir"
                return

        # The older format: one report.json, beside definition.pbir, that holds the pages as "sections"
        whole = safe_read_json(self.report_dir / "report.json")
        if isinstance(whole, dict) and "sections" in whole:
            self.report_format = "legacy"
        elif (defn / "report.json").exists():
            self.report_format = "pbir"  # a report without pages
        else:
            self.warnings.append("Could not determine report format (no page subfolders or report.json sections)")

    @property
    def is_valid(self: typing.Any) -> typing.Any:
        """A project is valid if it has at least a .pbip/.pbir or .Report or .SemanticModel."""
        return bool(self.pbip_file or self.pbir_file or self.report_dir or self.semantic_model_dir)


# ---------------------------------------------------------------------------
# Report Metadata Extractor
# ---------------------------------------------------------------------------


class ReportExtractor:
    """Extracts metadata from a .Report folder.

    Transparently handles both:
    - PBIR format: individual page.json + visual.json files per page/visual
    - Legacy PBIP format: single monolithic definition/report.json with sections[]
    """

    def __init__(self: typing.Any, report_dir: Path, report_format: str = "pbir") -> None:
        self.report_dir = report_dir
        self.report_format = report_format
        self.pbir: dict | None = None
        self.report_json: dict | None = None
        self.version_json: dict | None = None
        self.pages_meta: dict | None = None
        self.pages: list[dict] = []
        self.warnings: list[str] = []

    def extract(self: typing.Any) -> typing.Any:
        """Run full extraction, return structured dict."""
        self.pbir = safe_read_json(self.report_dir / "definition.pbir")
        defn = self.report_dir / "definition"
        self.report_json = safe_read_json(defn / "report.json")
        self.version_json = safe_read_json(defn / "version.json")
        self.pages_meta = safe_read_json(defn / "pages" / "pages.json")

        result: dict[typing.Any, typing.Any] = read_identity(self.report_dir)
        if not result:
            self.warnings.append(".platform file missing or unreadable")

        # Dataset reference
        if self.pbir:
            ds_ref = self.pbir.get("datasetReference", {})
            by_path = ds_ref.get("byPath", {})
            if by_path:
                result["dataset_reference_path"] = by_path.get("path", UNKNOWN)
                result["dataset_mode"] = "local"
            by_conn = ds_ref.get("byConnection", {})
            if by_conn:
                result["dataset_mode"] = "live_connection"
                result["dataset_connection"] = {
                    "connection_type": by_conn.get("connectionType", UNKNOWN),
                    "name": by_conn.get("name", UNKNOWN),
                }
                conn_str = by_conn.get("connectionString", "")
                if conn_str:
                    # Do not persist raw connection strings: PBIR may include
                    # credentials, tokens or user identifiers. Only extract
                    # the non-secret source/catalog details below.
                    cat = re.search(r'Initial Catalog="?([^";]+)"?', conn_str, re.IGNORECASE)
                    if cat:
                        result["dataset_connection"]["catalog"] = cat.group(1)
                    ds_match = re.search(r'Data Source="?([^";]+)"?', conn_str, re.IGNORECASE)
                    if ds_match:
                        result["dataset_connection"]["data_source"] = ds_match.group(1)
                    smid = re.search(r'semanticmodelid=([^";]+)', conn_str, re.IGNORECASE)
                    if smid:
                        result["dataset_connection"]["semantic_model_id"] = smid.group(1)
                pbi_db = by_conn.get("pbiModelDatabaseName")
                if pbi_db:
                    result["dataset_connection"]["pbi_model_database"] = pbi_db
            if not by_path and not by_conn:
                result["dataset_reference_path"] = UNKNOWN
        else:
            # Legacy: try to infer dataset reference from report.json
            if self.report_json:
                ds_ref = self.report_json.get("datasetReference", {})
                if ds_ref:
                    result["dataset_reference_path"] = ds_ref.get("byPath", {}).get("path", UNKNOWN)
                    result["dataset_mode"] = "local"
            self.warnings.append("definition.pbir missing — using legacy report.json for dataset ref")

        # Report settings
        if self.report_json:
            result["themes"] = self._extract_themes()
            result["report_filters"] = self._extract_report_filters()
            result["settings"] = self.report_json.get("settings", {})
            result["resource_packages"] = self._extract_resource_packages()
            # Custom visuals
            pcv = self.report_json.get("publicCustomVisuals", [])
            if pcv:
                result["public_custom_visuals"] = pcv
        else:
            self.warnings.append("report.json missing or unreadable")

        # Version
        if self.version_json:
            result["definition_version"] = self.version_json.get("version", UNKNOWN)

        # Pages — route by format
        if self.report_format == "legacy" and self.report_json and "sections" in self.report_json:
            self._extract_pages_legacy(self.report_json)
        else:
            self._extract_pages_pbir(defn / "pages")

        # Pages metadata (page order) from pages.json if available
        if self.pages_meta:
            result["page_order"] = self.pages_meta.get("pageOrder", [])
            result["active_page"] = self.pages_meta.get("activePageName", UNKNOWN)
        result["pages"] = self.pages
        result["total_pages"] = len(self.pages)
        result["total_visuals"] = sum(len(p.get("visuals", [])) for p in self.pages)

        result["bookmarks"] = self._extract_bookmarks(defn / "bookmarks")
        result["dax_queries"] = self._extract_dax_queries(self.report_dir / "DAXQueries")
        result["warnings"] = self.warnings
        result["_report_format"] = self.report_format

        # Cross-reference: which visuals trigger which bookmarks
        self._cross_reference_bookmarks(result["bookmarks"], result.get("pages", []))

        return result

    def _cross_reference_bookmarks(self: typing.Any, bookmarks: list, pages: list) -> typing.Any:
        """Add triggered_by to each bookmark based on visual actions."""
        if not bookmarks:
            return
        bm_map = {bm["id"]: bm for bm in bookmarks}
        for page in pages:
            page_id = page.get("id", "")
            page_name = page.get("display_name", "")
            for visual in page.get("visuals", []):
                action = visual.get("action")
                if not action:
                    continue
                if action.get("type") == "Bookmark":
                    bm_id = action.get("target_bookmark_id", "")
                    if bm_id and bm_id in bm_map:
                        trigger: dict[typing.Any, typing.Any] = {
                            "visual_id": visual.get("id", ""),
                            "visual_type": visual.get("visual_type", ""),
                            "page_id": page_id,
                            "page_name": page_name,
                        }
                        if visual.get("button_text"):
                            trigger["button_text"] = visual["button_text"]
                        if "triggered_by" not in bm_map[bm_id]:
                            bm_map[bm_id]["triggered_by"] = []
                        bm_map[bm_id]["triggered_by"].append(trigger)

    # ── PBIR format: per-page folders ──────────────────────────────────────

    def _extract_pages_pbir(self: typing.Any, pages_dir: Path) -> typing.Any:
        """Extract pages from PBIR-style per-folder structure."""
        if not pages_dir.is_dir():
            self.warnings.append("pages directory not found")
            return
        page_order: list[typing.Any] = []
        if self.pages_meta:
            page_order = self.pages_meta.get("pageOrder", [])
        page_folders = [d for d in pages_dir.iterdir() if d.is_dir()]
        order_map = {pid: idx for idx, pid in enumerate(page_order)}
        page_folders.sort(key=lambda d: order_map.get(d.name, 999))

        for pf in page_folders:
            page_json = safe_read_json(pf / "page.json")
            if not isinstance(page_json, dict) or not page_json:
                self.warnings.append(f"ERROR: Could not read page.json in {pf.name}")
                continue
            page: dict[typing.Any, typing.Any] = {
                "id": page_json.get("name", pf.name),
                "display_name": page_json.get("displayName", UNKNOWN),
                "type": page_json.get("type", "Standard"),
                "display_option": page_json.get("displayOption", UNKNOWN),
                "width": page_json.get("width"),
                "height": page_json.get("height"),
            }
            fc = page_json.get("filterConfig", {})
            filters = fc.get("filters", [])
            if filters:
                page["filters"] = self._summarize_filters(filters)
            pb = page_json.get("pageBinding", {})
            if pb:
                page["page_binding_type"] = pb.get("type", UNKNOWN)
            page["visuals"] = self._extract_visuals_pbir(pf / "visuals")
            page["visual_count"] = len(page["visuals"])
            type_counts: dict[typing.Any, typing.Any] = {}
            for v in page["visuals"]:
                vt = v.get("visual_type", "unknown")
                type_counts[vt] = type_counts.get(vt, 0) + 1
            page["visual_type_summary"] = type_counts
            vi_raw = page_json.get("visualInteractions", [])
            if vi_raw:
                page["visual_interactions"] = vi_raw
                vi_types: dict[typing.Any, typing.Any] = {}
                for vi in vi_raw:
                    vt = vi.get("type", "unknown")
                    vi_types[vt] = vi_types.get(vt, 0) + 1
                page["visual_interaction_summary"] = vi_types
            self.pages.append(page)

    def _extract_visual_link(self: typing.Any, vis: dict) -> typing.Any:
        """Extract visual link / action from visualContainerObjects.visualLink."""
        vco = vis.get("visualContainerObjects", {})
        vlinks = vco.get("visualLink", [])
        if not vlinks:
            return None
        vl = vlinks[0]
        props = vl.get("properties", {})

        # Check if show is true
        show_val = ""
        with contextlib.suppress(Exception):
            show_val = props.get("show", {}).get("expr", {}).get("Literal", {}).get("Value", "")
        if show_val.strip("'\"") != "true":
            return None

        action: dict[typing.Any, typing.Any] = {}

        # Action type
        try:
            action["type"] = props.get("type", {}).get("expr", {}).get("Literal", {}).get("Value", "").strip("'\"")
        except Exception:
            action["type"] = ""
        if not action["type"]:
            return None

        # Tooltip
        try:
            tooltip = props.get("tooltip", {}).get("expr", {}).get("Literal", {}).get("Value", "")
            if tooltip:
                action["tooltip"] = tooltip.strip("'\"")
        except Exception:
            pass

        # PageNavigation target
        if action["type"] == "PageNavigation":
            try:
                nav = (
                    props.get("navigationSection", {}).get("expr", {}).get("Literal", {}).get("Value", "").strip("'\"")
                )
                if nav:
                    action["target_page_id"] = nav
            except Exception:
                pass

        # Bookmark target
        if action["type"] == "Bookmark":
            try:
                bm = props.get("bookmarks", {}).get("expr", {}).get("Literal", {}).get("Value", "").strip("'\"")
                if bm:
                    action["target_bookmark_id"] = bm
            except Exception:
                pass

        # DataFunction
        if action["type"] == "DataFunction":
            try:
                df_meta = props.get("dataFunction", {}).get("metadata", {}).get("dataFunction", {})
                action["function_name"] = df_meta.get("name", "")
                action["auto_refresh"] = df_meta.get("autoRefresh", False)
                params: list[typing.Any] = []
                for p in df_meta.get("parameters", []):
                    param: dict[typing.Any, typing.Any] = {
                        "name": p.get("name", ""),
                        "data_type": p.get("dataType", ""),
                        "is_optional": p.get("isOptional", False),
                    }
                    # Extract value binding (Measure/Column/Literal)
                    val_expr = p.get("value", {}).get("expr", {})
                    if "Measure" in val_expr:
                        m = val_expr["Measure"]
                        src = m.get("Expression", {}).get("SourceRef", {}).get("Entity", "")
                        prop = m.get("Property", "")
                        param["value"] = f"Measure: {src}.{prop}" if src and prop else "Measure"
                    elif "Column" in val_expr:
                        c = val_expr["Column"]
                        src = c.get("Expression", {}).get("SourceRef", {}).get("Entity", "")
                        prop = c.get("Property", "")
                        param["value"] = f"Column: {src}.{prop}" if src and prop else "Column"
                    elif "Literal" in val_expr:
                        param["value"] = val_expr["Literal"].get("Value", "")
                    else:
                        param["value"] = ""
                    params.append(param)
                if params:
                    action["parameters"] = params
            except Exception:
                pass

        return action

    def _extract_button_text(self: typing.Any, vis: dict) -> typing.Any:
        """Extract button text label from visual.objects.text[]."""
        try:
            text_objs = vis.get("objects", {}).get("text", [])
            for to in text_objs:
                txt = to.get("properties", {}).get("text", {}).get("expr", {}).get("Literal", {}).get("Value", "")
                if txt:
                    return txt.strip("'\"")
        except Exception:
            pass
        return ""

    def _extract_visuals_pbir(self: typing.Any, visuals_dir: Path) -> typing.Any:
        """Extract visuals from PBIR-style per-folder structure."""
        visuals: list[typing.Any] = []
        if not visuals_dir.is_dir():
            return visuals
        for vf in sorted(visuals_dir.iterdir()):
            if not vf.is_dir():
                continue
            vj = safe_read_json(vf / "visual.json")
            if not isinstance(vj, dict) or not vj:
                self.warnings.append(
                    f"ERROR: Invalid or missing PBIR visual definition: {(vf / 'visual.json').relative_to(self.report_dir)}"
                )
                continue
            vis = vj.get("visual", {})
            visual: dict[typing.Any, typing.Any] = {
                "id": vj.get("name", vf.name),
                "visual_type": vis.get("visualType", UNKNOWN),
            }
            pos = vj.get("position", {})
            if pos:
                visual["position"] = {
                    "x": pos.get("x"),
                    "y": pos.get("y"),
                    "width": pos.get("width"),
                    "height": pos.get("height"),
                }
            query = vis.get("query", {})
            qs = query.get("queryState", {})
            fields_used: list[typing.Any] = []
            for role_name, role_data in qs.items():
                projections = role_data.get("projections", [])
                for proj in projections:
                    field = proj.get("field", {})
                    qref = proj.get("queryRef", "")
                    field_info: dict[typing.Any, typing.Any] = {
                        "role": role_name,
                        "query_ref": qref,
                        "native_ref": proj.get("nativeQueryRef", ""),
                    }
                    for ftype in ("Column", "Measure"):
                        if ftype in field:
                            expr = field[ftype].get("Expression", {})
                            src = expr.get("SourceRef", {})
                            field_info["entity"] = src.get("Entity", UNKNOWN)
                            field_info["property"] = field[ftype].get("Property", UNKNOWN)
                            field_info["field_type"] = ftype.lower()
                            break
                    fields_used.append(field_info)
            if fields_used:
                visual["fields"] = fields_used
            if (vis.get("visualType") or "").lower() in ("slicer", "advancedslicervisual", "listslicer"):
                mode_val = ""
                with contextlib.suppress(Exception):
                    mode_val = (
                        vis.get("objects", {})
                        .get("data", [{}])[0]
                        .get("properties", {})
                        .get("mode", {})
                        .get("expr", {})
                        .get("Literal", {})
                        .get("Value", "")
                    )
                visual["slicer_mode"] = mode_val.strip("'\"") if mode_val else "List"
            vfc = vj.get("filterConfig", {})
            vfilters = vfc.get("filters", [])
            if vfilters:
                visual["filters"] = self._summarize_filters(vfilters)
            # Extract visual link / action
            action = self._extract_visual_link(vis)
            if action:
                visual["action"] = action
            # Extract button text for action buttons
            if (vis.get("visualType") or "").lower() in ("actionbutton", "button"):
                btn_text = self._extract_button_text(vis)
                if btn_text:
                    visual["button_text"] = btn_text
            visuals.append(visual)
            # Recurse into group children so bookmark targets can resolve their real IDs
            if visual.get("visual_type") == "group":
                for child in vis.get("children", []):
                    cid = child.get("name", "")
                    if not cid:
                        continue
                    child_vis: dict[typing.Any, typing.Any] = {
                        "id": cid,
                        "visual_type": child.get("visualType", UNKNOWN),
                    }
                    if (child.get("visualType") or "").lower() in ("actionbutton", "button"):
                        btn_text = self._extract_button_text(child)
                        if btn_text:
                            child_vis["button_text"] = btn_text
                    visuals.append(child_vis)
        return visuals

    # ── Legacy format: monolithic report.json with sections[] ──────────────

    def _extract_pages_legacy(self: typing.Any, report_json: dict) -> typing.Any:
        """Extract pages and visuals from old-style monolithic report.json.

        In the legacy format all pages live in report_json["sections"] and
        each page's visuals are in section["visualContainers"].  The visual
        type and query bindings are serialised as JSON-inside-JSON strings
        in the "config" and "query" fields of each visualContainer.
        """
        sections = report_json.get("sections", [])
        for sec in sections:
            page: dict[typing.Any, typing.Any] = {
                "id": sec.get("name", UNKNOWN),
                "display_name": sec.get("displayName", UNKNOWN),
                "type": sec.get("displayOption", "Standard"),
                "display_option": sec.get("displayOption", UNKNOWN),
                "width": sec.get("width"),
                "height": sec.get("height"),
            }

            # Page-level filters — stored as JSON string in "filters" field
            raw_filters = sec.get("filters", "[]")
            try:
                filter_list = json.loads(raw_filters) if isinstance(raw_filters, str) else raw_filters
                if filter_list:
                    page["filters"] = self._summarize_filters_legacy(filter_list)
            except Exception:
                pass

            visuals: list[typing.Any] = []
            for vc in sec.get("visualContainers", []):
                visual = self._parse_legacy_visual_container(vc)
                if visual:
                    visuals.append(visual)

            page["visuals"] = visuals
            page["visual_count"] = len(visuals)
            type_counts: dict[typing.Any, typing.Any] = {}
            for v in visuals:
                vt = v.get("visual_type", "unknown")
                type_counts[vt] = type_counts.get(vt, 0) + 1
            page["visual_type_summary"] = type_counts

            # Visual interactions (stored at section level in legacy)
            raw_vi = sec.get("visualInteractions", "[]")
            try:
                vi_list = json.loads(raw_vi) if isinstance(raw_vi, str) else raw_vi
                if vi_list:
                    page["visual_interactions"] = vi_list
                    vi_types: dict[typing.Any, typing.Any] = {}
                    for vi in vi_list:
                        vt = vi.get("type", "unknown")
                        vi_types[vt] = vi_types.get(vt, 0) + 1
                    page["visual_interaction_summary"] = vi_types
            except Exception:
                pass

            self.pages.append(page)

    def _parse_legacy_visual_container(self: typing.Any, vc: dict) -> typing.Any:
        """Parse one visualContainer from legacy report.json.

        The config, query, and dataTransforms fields are JSON-encoded strings.
        """
        # Config: contains visualType, name, etc.
        config_raw = vc.get("config", "{}")
        try:
            config = json.loads(config_raw) if isinstance(config_raw, str) else config_raw
        except Exception:
            config = {}

        visual_type = UNKNOWN
        visual_id = UNKNOWN

        # Type lives at config.singleVisual.visualType
        sv = config.get("singleVisual", {})
        if sv:
            visual_type = sv.get("visualType", UNKNOWN)
        visual_id = config.get("name", vc.get("id", UNKNOWN))

        visual: dict[typing.Any, typing.Any] = {
            "id": visual_id,
            "visual_type": visual_type,
            "position": {
                "x": vc.get("x"),
                "y": vc.get("y"),
                "width": vc.get("width"),
                "height": vc.get("height"),
            },
        }

        # Query bindings — in "query" field as JSON string
        query_raw = vc.get("query", "{}")
        try:
            query_obj = json.loads(query_raw) if isinstance(query_raw, str) else query_raw
        except Exception:
            query_obj = {}

        fields_used: list[typing.Any] = []
        qs = query_obj.get("Commands", [])
        # Also try the queryState path used by some legacy versions
        for cmd in qs:
            query_state = cmd.get("SemanticQueryDataShapeCommand", {}).get("Query", {}).get("Select", [])
            for sel in query_state:
                prop = UNKNOWN
                entity = UNKNOWN
                role = sel.get("Name", "")
                if "Column" in sel:
                    col = sel["Column"]
                    prop = col.get("Property", UNKNOWN)
                    entity = col.get("Expression", {}).get("SourceRef", {}).get("Entity", UNKNOWN)
                    field_type = "column"
                elif "Measure" in sel:
                    meas = sel["Measure"]
                    prop = meas.get("Property", UNKNOWN)
                    entity = meas.get("Expression", {}).get("SourceRef", {}).get("Entity", UNKNOWN)
                    field_type = "measure"
                else:
                    continue
                fields_used.append(
                    {
                        "role": role,
                        "entity": entity,
                        "property": prop,
                        "field_type": field_type,
                        "query_ref": f"{entity}.{prop}",
                    }
                )
        if fields_used:
            visual["fields"] = fields_used

        if (visual_type or "").lower() in ("slicer", "advancedslicervisual", "listslicer"):
            mode_val = ""
            with contextlib.suppress(Exception):
                mode_val = (
                    sv.get("objects", {})
                    .get("data", [{}])[0]
                    .get("properties", {})
                    .get("mode", {})
                    .get("expr", {})
                    .get("Literal", {})
                    .get("Value", "")
                )
            visual["slicer_mode"] = mode_val.strip("'\"") if mode_val else "List"

        # Visual-level filters
        vf_raw = vc.get("filters", "[]")
        try:
            vf_list = json.loads(vf_raw) if isinstance(vf_raw, str) else vf_raw
            if vf_list:
                visual["filters"] = self._summarize_filters_legacy(vf_list)
        except Exception:
            pass

        # Visual link / action from config
        try:
            vlinks = sv.get("visualContainerObjects", {}).get("visualLink", [])
            if vlinks:
                vl = vlinks[0]
                props = vl.get("properties", {})
                show_val = props.get("show", {}).get("expr", {}).get("Literal", {}).get("Value", "")
                if show_val.strip("'\"") == "true":
                    action: dict[typing.Any, typing.Any] = {
                        "type": props.get("type", {}).get("expr", {}).get("Literal", {}).get("Value", "").strip("'\"")
                    }
                    if action["type"] == "PageNavigation":
                        nav = (
                            props.get("navigationSection", {})
                            .get("expr", {})
                            .get("Literal", {})
                            .get("Value", "")
                            .strip("'\"")
                        )
                        if nav:
                            action["target_page_id"] = nav
                    elif action["type"] == "Bookmark":
                        bm = props.get("bookmarks", {}).get("expr", {}).get("Literal", {}).get("Value", "").strip("'\"")
                        if bm:
                            action["target_bookmark_id"] = bm
                    elif action["type"] == "DataFunction":
                        df_meta = props.get("dataFunction", {}).get("metadata", {}).get("dataFunction", {})
                        action["function_name"] = df_meta.get("name", "")
                        action["auto_refresh"] = df_meta.get("autoRefresh", False)
                        params: list[typing.Any] = []
                        for p in df_meta.get("parameters", []):
                            param: dict[typing.Any, typing.Any] = {
                                "name": p.get("name", ""),
                                "data_type": p.get("dataType", ""),
                                "is_optional": p.get("isOptional", False),
                            }
                            val_expr = p.get("value", {}).get("expr", {})
                            if "Measure" in val_expr:
                                m = val_expr["Measure"]
                                src = m.get("Expression", {}).get("SourceRef", {}).get("Entity", "")
                                prop = m.get("Property", "")
                                param["value"] = f"Measure: {src}.{prop}" if src and prop else "Measure"
                            elif "Column" in val_expr:
                                c = val_expr["Column"]
                                src = c.get("Expression", {}).get("SourceRef", {}).get("Entity", "")
                                prop = c.get("Property", "")
                                param["value"] = f"Column: {src}.{prop}" if src and prop else "Column"
                            elif "Literal" in val_expr:
                                param["value"] = val_expr["Literal"].get("Value", "")
                            else:
                                param["value"] = ""
                            params.append(param)
                        if params:
                            action["parameters"] = params
                    if action.get("type"):
                        visual["action"] = action
        except Exception:
            pass

        # Button text from config
        try:
            text_objs = sv.get("objects", {}).get("text", [])
            for to in text_objs:
                txt = to.get("properties", {}).get("text", {}).get("expr", {}).get("Literal", {}).get("Value", "")
                if txt:
                    visual["button_text"] = txt.strip("'\"")
                    break
        except Exception:
            pass

        return visual

    def _summarize_filters_legacy(self: typing.Any, filters: list) -> typing.Any:
        """Summarise filters from legacy JSON-in-JSON format."""
        summaries: list[typing.Any] = []
        for f in filters:
            # Legacy filters have "expression" as a nested object
            expr = f.get("expression", {})
            s: dict[typing.Any, typing.Any] = {"type": f.get("howCreated", f.get("type", UNKNOWN))}
            for ftype in ("Column", "Measure"):
                if ftype in expr:
                    src = expr[ftype].get("Expression", {}).get("SourceRef", {})
                    s["entity"] = src.get("Entity", UNKNOWN)
                    s["property"] = expr[ftype].get("Property", UNKNOWN)
                    s["field_type"] = ftype.lower()
                    break
            summaries.append(s)
        return summaries

    # ── Shared helpers ──────────────────────────────────────────────────────

    def _summarize_filters(self: typing.Any, filters: list) -> typing.Any:
        """Summarise filters from PBIR format."""
        summaries: list[typing.Any] = []
        for f in filters:
            s: dict[typing.Any, typing.Any] = {"type": f.get("type", UNKNOWN)}
            field = f.get("field", {})
            for ftype in ("Column", "Measure"):
                if ftype in field:
                    expr = field[ftype].get("Expression", {})
                    src = expr.get("SourceRef", {})
                    s["entity"] = src.get("Entity", UNKNOWN)
                    s["property"] = field[ftype].get("Property", UNKNOWN)
                    s["field_type"] = ftype.lower()
                    break
            if f.get("howCreated"):
                s["how_created"] = f["howCreated"]
            if f.get("isHiddenInViewMode"):
                s["hidden"] = True
            summaries.append(s)
        return summaries

    def _extract_bookmarks(self: typing.Any, bookmarks_dir: Path) -> typing.Any:
        bookmarks: list[typing.Any] = []
        if not bookmarks_dir.is_dir():
            return bookmarks
        meta = safe_read_json(bookmarks_dir / "bookmarks.json")

        # Build group lookup from metadata
        group_map: dict[typing.Any, typing.Any] = {}  # bookmark_id -> group_name
        child_to_parent: dict[typing.Any, typing.Any] = {}  # child_id -> parent_id

        if meta:
            for group in meta.get("groups", []):
                gid = group.get("name", "")
                gname = group.get("displayName", gid)
                for child in group.get("children", []):
                    cid = child.get("name", "")
                    group_map[cid] = gname
                    child_to_parent[cid] = gid

        for bf in sorted(bookmarks_dir.glob("*.bookmark.json")):
            bdata = safe_read_json(bf)
            if not bdata:
                continue
            bm: dict[typing.Any, typing.Any] = {
                "id": bdata.get("name", bf.stem),
                "display_name": bdata.get("displayName", UNKNOWN),
            }
            opts = bdata.get("options", {})
            targets = opts.get("targetVisualNames", [])
            if targets:
                bm["target_visuals"] = targets
            exp = bdata.get("explorationState", {})
            if exp.get("activeSection"):
                bm["active_section"] = exp["activeSection"]
            filters = exp.get("filters") or {}
            filter_entities = set()
            for fgroup in (filters.get("byExpr") or []) + (filters.get("byColumn") or []):
                expr = fgroup.get("expression", {})
                for ftype in ("Column", "Measure"):
                    if ftype in expr:
                        src = expr[ftype].get("Expression", {}).get("SourceRef", {})
                        ent = src.get("Entity")
                        if ent:
                            filter_entities.add(ent)
            if filter_entities:
                bm["filter_entities"] = sorted(filter_entities)
            # Group info
            bid = bm["id"]
            if bid in group_map:
                bm["group"] = group_map[bid]
            if bid in child_to_parent:
                bm["parent_group_id"] = child_to_parent[bid]
            # triggered_by populated later by _cross_reference_bookmarks
            bookmarks.append(bm)
        return bookmarks

    def _extract_dax_queries(self: typing.Any, dax_dir: Path) -> typing.Any:
        queries: list[typing.Any] = []
        if not dax_dir.is_dir():
            return queries
        for df in sorted(dax_dir.glob("*.dax")):
            content = safe_read_text(df)
            q: dict[typing.Any, typing.Any] = {"name": df.stem, "file": df.name}
            if content:
                lines = [l for l in content.strip().split("\n") if not l.strip().startswith("//")]
                q["expression"] = "\n".join(lines).strip()
                q["total_lines"] = len(content.strip().split("\n"))
            queries.append(q)
        return queries

    def _extract_themes(self: typing.Any) -> typing.Any:
        tc = self.report_json.get("themeCollection", {})
        themes: dict[typing.Any, typing.Any] = {}
        bt = tc.get("baseTheme", {})
        if bt:
            themes["base_theme"] = bt.get("name", UNKNOWN)
        ct = tc.get("customTheme", {})
        if ct:
            themes["custom_theme"] = ct.get("name", UNKNOWN)
        return themes

    def _extract_report_filters(self: typing.Any) -> typing.Any:
        fc = self.report_json.get("filterConfig", {})
        return self._summarize_filters(fc.get("filters", []))

    def _extract_resource_packages(self: typing.Any) -> typing.Any:
        rps = self.report_json.get("resourcePackages", [])
        summaries: list[typing.Any] = []
        for rp in rps:
            pkg: dict[typing.Any, typing.Any] = {"name": rp.get("name"), "type": rp.get("type")}
            items: list[typing.Any] = []
            for item in rp.get("items", []):
                items.append({"name": item.get("name"), "type": item.get("type")})
            pkg["items"] = items
            summaries.append(pkg)
        return summaries


# ---------------------------------------------------------------------------
# Semantic Model Extractor
# ---------------------------------------------------------------------------


class SemanticModelExtractor:
    """Extracts metadata from a .SemanticModel folder, or a .Dataset folder as it was called before."""

    def __init__(self: typing.Any, sm_dir: Path) -> None:
        self.sm_dir = sm_dir
        self.warnings: list[str] = []

    def extract(self: typing.Any) -> typing.Any:
        result: dict[typing.Any, typing.Any] = read_identity(self.sm_dir)
        if not result:
            self.warnings.append(".platform file missing or unreadable in SemanticModel")
        settings = next(filter(None, (safe_read_json(self.sm_dir / f"definition.{suffix}")
                                      for suffix in ("pbism", "pbidataset"))), None)
        if settings:
            result["pbism_version"] = settings.get("version", UNKNOWN)
        else:
            self.warnings.append("definition.pbism missing or unreadable")

        database, problems = tmdl.read_model(self.sm_dir)
        model = database["model"]
        self.warnings += problems
        level = _text(database.get("compatibilityLevel"))
        if level.isdigit():
            result["compatibility_level"] = int(level)
        else:
            self.warnings.append("The model's compatibility level was not found")

        def by_name(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
            return sorted(items, key=lambda item: str(item["name"]).casefold())

        result["model"] = _model(model)
        result["tables"] = by_name([_table(t) for t in model.get("tables") or []])
        result["relationships"] = [_relationship(r) for r in model.get("relationships") or []]
        result["expressions"] = [_expression(e) for e in model.get("expressions") or []]
        result["functions"] = [_function(f) for f in model.get("functions") or []]
        result["roles"] = by_name([_role(r) for r in model.get("roles") or []])
        result["perspectives"] = [
            {"name": p.get("name"), **_pick(p, description="description"), "tables": [
                {"name": t.get("name"), "include_all": bool(t.get("includeAll")), **{
                    kind: [i.get("name") for i in t.get(kind) or []]
                    for kind in ("columns", "measures", "hierarchies")}}
                for t in p.get("tables") or []]}
            for p in model.get("perspectives") or []]
        result["cultures"] = [c.get("name") for c in model.get("cultures") or []]
        result["translations"] = [
            text for c in model.get("cultures") or []
            for text in _translations(str(c.get("name")), _dict(_dict(c.get("translations")).get("model")), [])]
        sources = {url for expression in result["expressions"] for url in expression.get("data_sources", [])}
        for source in model.get("dataSources") or []:  # only where it is: never the login or a connection string
            address = _dict(_dict(source.get("connectionDetails")).get("address"))
            place = "/".join(filter(None, (_text(address.get(part)) for part in ("server", "database", "url", "path"))))
            sources.add(place or str(source.get("name")))
        result["data_sources"] = sorted(sources)
        if not result["tables"]:
            self.warnings.append("No tables found in the semantic model")

        tables = result["tables"]
        result["table_count"] = len(tables)
        result["total_columns"] = sum(len(t["columns"]) for t in tables)
        result["total_measures"] = sum(len(t["measures"]) for t in tables)
        result["partition_count"] = sum(len(t["partitions"]) for t in tables)
        result["hierarchy_count"] = sum(len(t["hierarchies"]) for t in tables)
        result["calculation_item_count"] = sum(len(t["calculation_items"]) for t in tables)
        result["relationship_count"] = len(result["relationships"])
        result["expression_count"] = len(result["expressions"])
        result["function_count"] = len(result["functions"])
        result["role_count"] = len(result["roles"])
        result["has_rls"] = any(r["table_permissions"] for r in result["roles"])

        result["unknown_items"] = dict(sorted(tmdl.unknown_names(database).items()))
        if result["unknown_items"]:
            self.warnings.append("The semantic model also has items that this version does not describe: " + ", ".join(
                f"{name} ({count})" for name, count in result["unknown_items"].items()))
        result["parser_mode"] = "python_fallback"
        result["parser_warnings"] = list(self.warnings)
        result["parser_confidence"] = estimate_parser_confidence(result)

        diagram = safe_read_json(self.sm_dir / "diagramLayout.json")
        if diagram:
            nodes: list[typing.Any] = []
            for d in diagram.get("diagrams", []):
                for n in d.get("nodes", []):
                    nodes.append(n.get("nodeIndex", UNKNOWN))
            result["diagram_tables"] = nodes

        result["warnings"] = self.warnings
        return result


# ---------------------------------------------------------------------------
# Output Generators
# ---------------------------------------------------------------------------


def build_project_summary(project: PbipProject) -> typing.Any:
    """Build the full project-summary structure."""
    summary: dict[typing.Any, typing.Any] = {
        "_generator": "copiloter.py",
        "_version": VERSION,
        "_generated_at": timestamp_iso(),
        "project_name": project.name,
        "project_path": rel(project.project_dir),
        "pbip_file": project.pbip_file.name if project.pbip_file else None,
    }

    if project.pbip_data:
        summary["pbip_schema"] = project.pbip_data.get("$schema")
        summary["pbip_version"] = project.pbip_data.get("version")
        summary["pbip_artifacts"] = project.pbip_data.get("artifacts", [])
        settings = project.pbip_data.get("settings", {})
        if settings:
            summary["pbip_settings"] = settings

    if project.report_dir:
        extractor: typing.Any = ReportExtractor(project.report_dir, project.report_format)
        summary["report"] = extractor.extract()
    else:
        summary["report"] = None

    if project.semantic_model_dir:
        extractor = SemanticModelExtractor(project.semantic_model_dir)
        summary["semantic_model"] = extractor.extract()
    else:
        summary["semantic_model"] = None

    sm = summary.get("semantic_model") or {}
    if sm:
        sm.setdefault("parser_mode", "python_fallback")
        sm.setdefault("parser_warnings", list(sm.get("warnings", []) or []))
        sm.setdefault("parser_confidence", estimate_parser_confidence(sm))
        sm.setdefault("partition_count", sum(len(t.get("partitions", [])) for t in sm.get("tables", [])))
        sm.setdefault("hierarchy_count", sum(len(t.get("hierarchies", [])) for t in sm.get("tables", [])))
        sm.setdefault("calculation_item_count", sum(len(t.get("calculation_items", [])) for t in sm.get("tables", [])))
        sm.setdefault("has_rls", any((r.get("table_permissions") or []) for r in sm.get("roles", [])))
        for role in sm.get("roles", []):
            role.setdefault("tables", [tp.get("table") for tp in role.get("table_permissions", []) if tp.get("table")])
            role.setdefault("filtered_table_count", len(role.get("table_permissions", []) or []))
            role.setdefault("has_rls", bool(role.get("table_permissions")))
            role.setdefault("role_filter_complexity", "low" if role.get("table_permissions") else "none")
        for table in sm.get("tables", []):
            table.setdefault("hierarchies", [])
            table.setdefault("calculation_items", [])
            table.setdefault("hierarchy_count", len(table.get("hierarchies", [])))
            table.setdefault("calculation_item_count", len(table.get("calculation_items", [])))
            table.setdefault("is_calculation_group", bool(table.get("calculation_items")))

    summary["completeness"] = assess_completeness(summary)
    summary["project_warnings"] = project.warnings

    return summary


def assess_completeness(summary: dict) -> typing.Any:
    checks: dict[typing.Any, typing.Any] = {}
    rpt = summary.get("report")
    sm = summary.get("semantic_model")
    dataset_mode = (rpt or {}).get("dataset_mode", "unknown")

    if dataset_mode != "live_connection":
        checks["has_pbip_file"] = summary.get("pbip_file") is not None
        checks["has_semantic_model"] = sm is not None
    checks["has_report"] = rpt is not None

    if rpt:
        checks["has_report_pages"] = rpt.get("total_pages", 0) > 0
        checks["has_report_visuals"] = rpt.get("total_visuals", 0) > 0
        has_path = rpt.get("dataset_reference_path", UNKNOWN) != UNKNOWN
        has_conn = bool(rpt.get("dataset_connection"))
        checks["has_dataset_reference"] = has_path or has_conn
        checks["has_themes"] = bool(rpt.get("themes"))
        if rpt.get("bookmarks"):
            checks["has_bookmarks"] = True
        if rpt.get("dax_queries"):
            checks["has_dax_queries"] = True

    if sm:
        checks["has_tables"] = sm.get("table_count", 0) > 0
        checks["has_measures"] = sm.get("total_measures", 0) > 0
        checks["has_relationships"] = sm.get("relationship_count", 0) > 0
        checks["has_expressions"] = sm.get("expression_count", 0) > 0
        checks["has_data_sources"] = len(sm.get("data_sources", [])) > 0

    found = sum(1 for v in checks.values() if v)
    total = len(checks)
    checks["score"] = f"{found}/{total}"
    checks["percent"] = round(found / total * 100) if total else 0
    return checks


# ---------------------------------------------------------------------------
# Markdown Generators
# ---------------------------------------------------------------------------


def generate_copilot_input_md(summary: dict) -> typing.Any:
    """Generate copilot-input.md — optimized for AI/Copilot consumption."""
    rpt = summary.get("report") or {}
    sm = summary.get("semantic_model") or {}

    lines: list[typing.Any] = []
    lines.append(f"# {summary['project_name']}")
    lines.append("")
    lines.append(f"Generated by copiloter.py v{VERSION} on {summary['_generated_at']}")
    if rpt.get("_report_format"):
        lines.append(f"Report format: {rpt['_report_format']}")
    lines.append("")

    comp = summary.get("completeness", {})
    lines.append(f"## Completeness: {comp.get('score', '?')} ({comp.get('percent', 0)}%)")
    lines.append("")
    for k, v in comp.items():
        if k in ("score", "percent"):
            continue
        icon = "+" if v else "-"
        lines.append(f"  {icon} {k}")
    lines.append("")

    warnings = summary.get("project_warnings", [])
    rpt_warnings = rpt.get("warnings", [])
    sm_warnings = sm.get("warnings", [])
    all_warnings = warnings + rpt_warnings + sm_warnings
    if all_warnings:
        lines.append("## Warnings")
        lines.append("")
        for w in all_warnings:
            lines.append(f"- {w}")
        lines.append("")

    lines.append("## Project Configuration")
    lines.append("")
    lines.append(f"- PBIP file: {summary.get('pbip_file', 'N/A')}")
    lines.append(f"- PBIP version: {summary.get('pbip_version', 'N/A')}")
    if rpt:
        lines.append(f"- Report display name: {rpt.get('display_name', UNKNOWN)}")
        lines.append(f"- Report logical ID: {rpt.get('logical_id', UNKNOWN)}")
        lines.append(f"- Definition version: {rpt.get('definition_version', UNKNOWN)}")
        themes = rpt.get("themes", {})
        if themes:
            lines.append(f"- Base theme: {themes.get('base_theme', UNKNOWN)}")
            lines.append(f"- Custom theme: {themes.get('custom_theme', UNKNOWN)}")
        dc = rpt.get("dataset_connection", {})
        if dc:
            lines.append("- Dataset mode: live_connection")
            if dc.get("catalog"):
                lines.append(f"- Remote catalog: {dc['catalog']}")
            if dc.get("data_source"):
                lines.append(f"- Remote data source: {dc['data_source']}")
            if dc.get("connection_type"):
                lines.append(f"- Connection type: {dc['connection_type']}")
            if dc.get("semantic_model_id"):
                lines.append(f"- Semantic model ID: {dc['semantic_model_id']}")
            if dc.get("pbi_model_database"):
                lines.append(f"- PBI model database: {dc['pbi_model_database']}")
        elif rpt.get("dataset_reference_path"):
            lines.append("- Dataset mode: local")
            lines.append(f"- Dataset reference: {rpt.get('dataset_reference_path')}")
    if sm:
        lines.append(f"- Semantic model display name: {sm.get('display_name', UNKNOWN)}")
        lines.append(f"- Semantic model logical ID: {sm.get('logical_id', UNKNOWN)}")
        lines.append(f"- Compatibility level: {sm.get('compatibility_level', UNKNOWN)}")
        lines.append(f"- Culture: {sm.get('model', {}).get('culture', UNKNOWN)}")
        cultures = sm.get("cultures", [])
        if cultures:
            lines.append(f"- Cultures: {', '.join(cultures)}")
    lines.append("")

    lines.append("## Quick Facts")
    lines.append("")
    lines.append(f"- Report pages: {rpt.get('total_pages', 0)}")
    lines.append(f"- Total visuals: {rpt.get('total_visuals', 0)}")
    lines.append(f"- Semantic model tables: {sm.get('table_count', 0)}")
    lines.append(f"- Total columns: {sm.get('total_columns', 0)}")
    lines.append(f"- DAX measures: {sm.get('total_measures', 0)}")
    lines.append(f"- Relationships: {sm.get('relationship_count', 0)}")
    lines.append(f"- M/Power Query expressions: {sm.get('expression_count', 0)}")
    lines.append(f"- Bookmarks: {len(rpt.get('bookmarks', []))}")
    lines.append(f"- DAX queries: {len(rpt.get('dax_queries', []))}")
    mode = rpt.get("dataset_mode", "unknown")
    lines.append(f"- Dataset mode: {mode}")
    dc = rpt.get("dataset_connection", {})
    if dc.get("catalog"):
        lines.append(f"- Remote catalog: {dc['catalog']}")
    if dc.get("data_source"):
        lines.append(f"- Remote data source: {dc['data_source']}")
    ds = sm.get("data_sources", [])
    if ds:
        lines.append(f"- Data sources: {', '.join(ds)}")
    lines.append("")

    if sm.get("tables"):
        lines.append("## Data Model Schema")
        lines.append("")
        dims, facts, others = [], [], []
        for t in sm["tables"]:
            name = t.get("name") or "?"
            if name.upper().startswith("DIM"):
                dims.append(t)
            elif name.upper().startswith("FACT"):
                facts.append(t)
            else:
                others.append(t)

        def _render_table_block(tables: typing.Any, label: typing.Any) -> typing.Any:
            lines.append(f"### {label}")
            lines.append("")
            for t in tables:
                hidden = " [HIDDEN]" if t.get("is_hidden") else ""
                cat = f" [DataCategory: {t['data_category']}]" if t.get("data_category") else ""
                lines.append(f"#### {t['name']}{hidden}{cat}")
                lines.append("")
                cols = t.get("columns", [])
                if cols:
                    lines.append("| Column | Type | Key | SummarizeBy |")
                    lines.append("|--------|------|-----|-------------|")
                    for c in cols:
                        key = "PK" if c.get("is_key") else ""
                        sbc = c.get("sort_by_column", "")
                        sb = c.get("summarize_by", "")
                        extra = f" (sort: {sbc})" if sbc else ""
                        lines.append(f"| {c['name']} | {c.get('data_type', '?')} | {key} | {sb}{extra} |")
                    lines.append("")
                meas = t.get("measures", [])
                if meas:
                    lines.append(f"Measures: {', '.join(m['name'] for m in meas)}")
                    lines.append("")

        if facts:
            _render_table_block(facts, "Fact Tables")
        if dims:
            _render_table_block(dims, "Dimension Tables")
        if others:
            _render_table_block(others, "Other Tables")

    roles = sm.get("roles", [])
    if roles:
        lines.append("## Row Level Security (RLS)")
        lines.append("")
        lines.append(f"**Total Roles:** {len(roles)}")
        lines.append("")
        for role in roles:
            role_name = role.get("name", "Unnamed")
            model_perm = role.get("model_permission", "read")
            lines.append(f"### Role: {role_name}")
            lines.append("")
            lines.append(f"- **Model Permission:** {model_perm}")
            table_perms = role.get("table_permissions", [])
            if table_perms:
                lines.append("- **Table Filters:**")
                for tp in table_perms:
                    table_name = tp.get("table", "Unknown")
                    filter_expr = tp.get("filter", "None")
                    # Check if expression is multi-line
                    if "\n" in filter_expr:
                        lines.append(f"  - `{table_name}`:")
                        lines.append("    ```dax")
                        # Indent each line for proper markdown code block
                        for line in filter_expr.split("\n"):
                            lines.append(f"    {line}")
                        lines.append("    ```")
                    else:
                        lines.append(f"  - `{table_name}`: `{filter_expr}`")
            else:
                lines.append("- **Table Filters:** None (full access to all tables)")
            lines.append("")

    rels = sm.get("relationships", [])
    if rels:
        lines.append("## Relationships")
        lines.append("")
        for r in rels:
            fr = f"{r.get('from_table', '?')}.{r.get('from_field', '?')}"
            to = f"{r.get('to_table', '?')}.{r.get('to_field', '?')}"
            lines.append(f"- {fr} -> {to}")
        lines.append("")

    all_measures: list[typing.Any] = []
    for t in sm.get("tables", []):
        for m_item in t.get("measures", []):
            all_measures.append({**m_item, "table": t.get("name", "?")})
    if all_measures:
        lines.append("## DAX Measures")
        lines.append("")
        for m_item in all_measures:
            fmt_str = f" [{m_item['format_string']}]" if m_item.get("format_string") else ""
            lines.append(f"### {m_item['table']}.{m_item['name']}{fmt_str}")
            lines.append("")
            if m_item.get("expression"):
                lines.append("```dax")
                lines.append(m_item["expression"])
                lines.append("```")
                lines.append("")

    if rpt.get("pages"):
        lines.append("## Report Pages & Visuals")
        lines.append("")
        for page in rpt["pages"]:
            ptype_str = f" [{page['type']}]" if page.get("type", "Standard") != "Standard" else ""
            lines.append(f"### {page['display_name']}{ptype_str}")
            lines.append("")
            lines.append(f"- ID: {page['id']}")
            lines.append(f"- Dimensions: {page.get('width')}x{page.get('height')}, {page.get('display_option', '?')}")
            if page.get("page_binding_type"):
                lines.append(f"- Page binding: {page['page_binding_type']}")
            vts = page.get("visual_type_summary", {})
            if vts:
                lines.append(f"- Visual composition: {', '.join(f'{t}({c})' for t, c in sorted(vts.items()))}")
            lines.append("")

            pf = page.get("filters", [])
            if pf:
                lines.append("Page filters:")
                for flt in pf:
                    ent = flt.get("entity", "")
                    prop = flt.get("property", "")
                    lines.append(f"  - {ent}.{prop} ({flt.get('type', '?')})")
                lines.append("")

            vis_int = page.get("visual_interaction_summary", {})
            if vis_int:
                lines.append(f"Cross-filter overrides: {', '.join(f'{t}({c})' for t, c in sorted(vis_int.items()))}")
                lines.append("")
            vi_list = page.get("visual_interactions", [])
            if vi_list:
                for vi in vi_list:
                    lines.append(f"  {vi.get('source', '?')} -> {vi.get('target', '?')}: {vi.get('type', '?')}")
                lines.append("")

            for vis in page.get("visuals", []):
                vtype = vis.get("visual_type", "?")
                vid = vis.get("id", "?")
                pos = vis.get("position", {})
                pos_str = ""
                if pos and all(pos.get(k) is not None for k in ("x", "y", "width", "height")):
                    pos_str = f" @ ({pos.get('x', 0):.0f},{pos.get('y', 0):.0f} {pos.get('width', 0):.0f}x{pos.get('height', 0):.0f})"
                if vis.get("fields"):
                    field_strs: list[typing.Any] = []
                    for f in vis["fields"]:
                        entity = f.get("entity", "")
                        prop = f.get("property", "")
                        role = f.get("role", "")
                        field_strs.append(f"{entity}.{prop} ({role})")
                    lines.append(f"- **{vtype}** [{vid}]{pos_str}: {'; '.join(field_strs)}")
                else:
                    lines.append(f"- **{vtype}** [{vid}]{pos_str} (no data bindings)")
                vf = vis.get("filters", [])
                if vf:
                    for flt in vf:
                        ent = flt.get("entity", "")
                        prop = flt.get("property", "")
                        lines.append(f"    filter: {ent}.{prop} ({flt.get('type', '?')})")
            lines.append("")

    if sm.get("tables"):
        has_partitions = any(
            p.get("m_expression") or p.get("calculated_dax") for t in sm["tables"] for p in t.get("partitions", [])
        )
        if has_partitions:
            lines.append("## Table Load Queries (M / DAX)")
            lines.append("")
            for t in sm["tables"]:
                for p in t.get("partitions", []):
                    m_code = p.get("m_expression", "")
                    calc_dax = p.get("calculated_dax", "")
                    if m_code:
                        mode = p.get("mode", "?")
                        lines.append(f"### {t['name']} (partition: {p['name']}, mode: {mode})")
                        lines.append("")
                        lines.append("```m")
                        lines.append(m_code)
                        lines.append("```")
                        lines.append("")
                    elif calc_dax:
                        lines.append(f"### {t['name']} (calculated table)")
                        lines.append("")
                        lines.append("```dax")
                        lines.append(calc_dax)
                        lines.append("```")
                        lines.append("")

    bmarks = rpt.get("bookmarks", [])
    if bmarks:
        lines.append("## Bookmarks")
        lines.append("")
        for bm in bmarks:
            fe = f" -- filters: {', '.join(bm['filter_entities'])}" if bm.get("filter_entities") else ""
            lines.append(f"- **{bm['display_name']}**{fe}")
        lines.append("")

    dqs = rpt.get("dax_queries", [])
    if dqs:
        lines.append("## DAX Queries (authored)")
        lines.append("")
        for dq in dqs:
            lines.append(f"### {dq['name']}")
            if dq.get("expression"):
                lines.append("```dax")
                lines.append(dq["expression"])
                lines.append("```")
            lines.append("")

    exprs = sm.get("expressions", [])
    if exprs:
        lines.append("## Power Query / M Expressions")
        lines.append("")
        for expr in exprs:
            rt = f" [{expr['result_type']}]" if expr.get("result_type") else ""
            lines.append(f"### {expr['name']}{rt}")
            if expr.get("data_sources"):
                lines.append(f"  Sources: {', '.join(expr['data_sources'])}")
            if expr.get("expression"):
                lines.append("```m")
                lines.append(expr["expression"])
                lines.append("```")
            lines.append("")

    rps = rpt.get("resource_packages", [])
    if rps:
        lines.append("## Resource Packages")
        lines.append("")
        for rp in rps:
            lines.append(f"- **{rp.get('name')}** ({rp.get('type')})")
            for item in rp.get("items", []):
                lines.append(f"  - {item.get('name')} [{item.get('type')}]")
        lines.append("")

    return "\n".join(lines)


def generate_manifest(project_name: str, output_dir: Path, files_written: list) -> typing.Any:
    manifest: dict[typing.Any, typing.Any] = {
        "_generator": "copiloter.py",
        "_version": VERSION,
        "_generated_at": timestamp_iso(),
        "project_name": project_name,
        "output_directory": rel(output_dir),
        "files": [],
    }
    for fpath in files_written:
        p = Path(fpath)
        entry: dict[typing.Any, typing.Any] = {
            "filename": p.name,
            "path": rel(p),
            "size_bytes": p.stat().st_size if p.exists() else 0,
            "sha256": file_hash(p),
        }
        manifest["files"].append(entry)
    return manifest


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------


def process_project(project_dir: Path, emit_files: bool = False, export_root: Path | None = None) -> typing.Any:
    """Process a single PBIP/PBIR project folder.

    Default behavior is metadata-only (no sidecar files written).
    When emit_files=True, files are written under:
        <repo-root>/Exported Documents/<ProjectName>/
    """
    project = PbipProject(project_dir)
    if not project.is_valid:
        print(f"  SKIP: {project.name} (not a valid PBIP/PBIR project)")
        return {"project": project.name, "status": "skipped", "reason": "not a valid PBIP/PBIR structure"}

    fmt = f" [{project.report_format}]" if project.report_format != "unknown" else ""
    print(f"  Processing: {project.name}{fmt}")

    summary = build_project_summary(project)
    files_written: list[typing.Any] = []
    output_dir = None

    if emit_files:
        resolved_export_root = export_root or _resolve_export_root()
        output_dir = resolved_export_root / project.name
        output_dir.mkdir(parents=True, exist_ok=True)

        if EMIT_JSON:
            json_path = output_dir / "project-summary.json"
            write_json(json_path, summary)
            files_written.append(json_path)
            print(f"    -> {json_path.name}")

        copilot_path = output_dir / "copilot-input.md"
        copilot_content = generate_copilot_input_md(summary)
        write_text(copilot_path, copilot_content)
        files_written.append(copilot_path)
        print(f"    -> {copilot_path.name}")

        if EMIT_MANIFEST:
            manifest_path = output_dir / "manifest.json"
            manifest = generate_manifest(project.name, output_dir, files_written)
            write_json(manifest_path, manifest)
            files_written.append(manifest_path)
            print(f"    -> {manifest_path.name}")

    comp = summary.get("completeness", {})
    print(f"    Completeness: {comp.get('score', '?')} ({comp.get('percent', 0)}%)")
    if project.warnings:
        for w in project.warnings:
            print(f"    WARNING: {w}")

    return {
        "project": project.name,
        "status": "ok",
        "output_dir": rel(output_dir) if output_dir else None,
        "files": [rel(f) for f in files_written],
        "completeness": comp,
    }


def main() -> typing.Any:
    import argparse as _ap

    parser = _ap.ArgumentParser(description="PBIP/PBIR metadata extractor")
    parser.add_argument(
        "reports_dir",
        nargs="?",
        default=None,
        help="Path to folder containing PBIP project subfolders (default: ./Reports/ next to script, or $PBIP_REPORTS env var)",
    )
    parser.add_argument(
        "--emit-files",
        action="store_true",
        help="Write Copiloter sidecar outputs to <repo-root>/Exported Documents/<ProjectName>/",
    )
    parser.add_argument(
        "--export-root", default=None, help="Override the default export root (default: <repo-root>/Exported Documents)"
    )
    args = parser.parse_args()

    global REPORTS_DIR
    REPORTS_DIR = _resolve_reports_dir(args.reports_dir)
    export_root = _resolve_export_root(args.export_root)

    print(f"copiloter.py v{VERSION}")
    print(f"Script directory: {SCRIPT_DIR}")
    print(f"Reports directory: {REPORTS_DIR}")
    if args.emit_files:
        print(f"Export root: {export_root}")
    else:
        print("Export root: disabled (metadata-only mode; no files written)")
    print()

    if not REPORTS_DIR.is_dir():
        print(f"ERROR: Reports folder not found at {REPORTS_DIR}")
        print("Options:")
        print("  1. Pass path as argument:  python copiloter.py /path/to/reports")
        print("  2. Set env variable:       PBIP_REPORTS=/path/to/reports python copiloter.py")
        print("  3. Place projects in:      ./Reports/ next to this script")
        sys.exit(1)

    def _is_component_folder(d: Path) -> typing.Any:
        name = d.name
        for suffix in (".Report", ".SemanticModel"):
            if name.endswith(suffix):
                base_name = name[: -len(suffix)]
                return (d.parent / f"{base_name}.pbip").exists()
        return False

    all_dirs = [d for d in sorted(REPORTS_DIR.iterdir()) if d.is_dir()]
    project_dirs = [d for d in all_dirs if not _is_component_folder(d)]
    if not project_dirs:
        print("No project folders found in Reports/")
        sys.exit(0)

    print(f"Found {len(project_dirs)} folder(s) to scan:")
    print()

    results: list[typing.Any] = []
    for pd in project_dirs:
        result = process_project(pd, emit_files=args.emit_files, export_root=export_root)
        results.append(result)
        print()

    ok = sum(1 for r in results if r["status"] == "ok")
    skipped = sum(1 for r in results if r["status"] == "skipped")
    print("=" * 60)
    print(f"Done. Processed: {ok}, Skipped: {skipped}, Total: {len(results)}")
    print("=" * 60)


if __name__ == "__main__":
    main()
