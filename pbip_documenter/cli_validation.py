"""Conservative, source-grounded PBIP validation for the agent-first CLI.

This is a *structural* validation of supported PBIP/PBIR/TMDL inputs. It is
not a full TMDL grammar compiler and never implies complete Power BI support.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any
from zipfile import BadZipFile, ZipFile

from copiloter import PbipProject, TmdlParser, build_project_summary

SCHEMA_VERSION = "1.0"


REMEDIATION_HINTS = {
    "OUTPUT_LOCKED": "Close the document in Word (or choose another --output) and rerun.",
    "PREDECESSOR_OPEN": "Save and close the previous document in Word, then rerun; unsaved edits cannot be read.",
    "UNEXPECTED_ERROR": "Rerun without --json to see the full traceback, and report it with the failing project layout.",
    "PATH_NOT_FOUND": "Choose an existing local PBIP project folder.",
    "NO_PROJECTS": "Pass a .pbip wrapper directory or a recognizable .Report / .SemanticModel project.",
    "INVALID_PROJECT": "Check the PBIP project structure and required component folders.",
    "PBIR_INVALID": "Repair the named PBIR page or visual JSON, then rerun validate.",
    "PBIP_INVALID": "Repair the .pbip JSON file before generating.",
    "PBIR_REFERENCE_INVALID": "Repair definition.pbir JSON before generating.",
    "REPORT_FORMAT_UNKNOWN": "Ensure the report contains a supported PBIR pages tree or legacy report.json.",
    "TMDL_TABLE_UNPARSED": "Inspect the named TMDL file for a recognized table declaration.",
    "TMDL_RELATIONSHIPS_UNPARSED": "Inspect relationships.tmdl and confirm syntax with Power BI tooling.",
    "TMDL_PARSER_WARNING": "Review parser uncertainty; validate with Power BI Desktop or official model tooling.",
    "SOURCE_UNREADABLE": "Verify the source file is accessible and UTF-8 encoded.",
    "SOURCE_EMPTY": "Restore the missing content of this required source file.",
    "TEMPLATE_NOT_FOUND": "Provide an existing .docx template or omit --template.",
    "LOGO_NOT_FOUND": "Provide an existing logo file or omit --logo.",
    "MULTIPLE_PROJECTS": "Use --output-dir for batch generation or pass one project with --output.",
    "OUTPUT_EXISTS": "Choose another path or remove --no-overwrite to replace the existing output.",
    "SOURCE_CHANGED": "Stop edits to the PBIP while generating, then retry.",
    "TEMPLATE_INVALID": "Choose a valid Word .docx template.",
    "LOGO_INVALID": "Choose a PNG, JPEG or supported raster logo.",
    "OUTPUT_INVALID": "Provide a filename ending in .docx.",
    "OUTPUT_DIRECTORY_INVALID": "Choose an existing directory or a new path, not a file.",
    "GENERATION_FAILED": "Nothing was published and the previous document is untouched. Fix the reason shown and rerun.",
    "OUTPUT_MISSING": "The generator reported success but the file is missing or empty; rerun and check disk space.",
    "OUTPUT_EDITED": "Edited or non-generated Word files are never replaced: choose another --output or move the file.",
    "PREDECESSOR_AMBIGUOUS": "Pass --previous with the document to continue from, or --fresh to start a new lineage.",
    "PREDECESSOR_IDENTITY_MISMATCH": "Choose the previous document of this report, or use --fresh.",
    "PREDECESSOR_METADATA_UNSUPPORTED": "Upgrade PBIP Documenter, or pass --fresh to ignore that document.",
    "PREDECESSOR_UNREADABLE": "Open the previous document in Word and save it again, or pass --fresh.",
    "PREDECESSOR_CHANGED": "The previous document was saved during generation. Close Word and retry.",
    "PREDECESSOR_TRACKED_CHANGES": "Accept or reject the tracked changes in Word, save, and retry.",
    "VERSION_INVALID": "Use a document version such as 1.3 or 2.0.",
    "VERSION_NOT_INCREASING": "Choose a document version greater than the previous document's version.",
    "VERSION_REQUIRED": "The previous version is not major.minor; pass --document-version.",
    "SOURCE_UNCHANGED": "Use --force to regenerate anyway.",
}


def diagnostic(code: str, severity: str, message: str, file: str | None = None) -> dict[str, str]:
    item = {"code": code, "severity": severity, "message": message}
    if file is not None:
        item["file"] = file
    hint = REMEDIATION_HINTS.get(code)
    if hint:
        item["hint"] = hint
    return item


def _text(path: Path, project_root: Path, issues: list[dict[str, str]]) -> str | None:
    location = str(path.relative_to(project_root)) if path.is_relative_to(project_root) else path.name
    try:
        content = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        issues.append(diagnostic("SOURCE_UNREADABLE", "error", "Unable to read source text as UTF-8", location))
        return None
    if not content.strip():
        issues.append(diagnostic("SOURCE_EMPTY", "error", "Required source file is empty", location))
        return None
    return content


def validate_project(project: PbipProject, *, strict: bool = False) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return a stable validation result and the shared extractor's summary."""
    root = project.project_dir.resolve()
    findings: list[dict[str, str]] = []
    if not project.is_valid:
        findings.append(diagnostic("INVALID_PROJECT", "error", "Not a recognizable PBIP/PBIR project"))
        return _result(project, findings, strict, None), {}

    # Preserve PBIR extraction diagnostics, including malformed page/visual
    # definitions. The same errors block the existing Word generator.
    summary = build_project_summary(project)
    report = summary.get("report") or {}
    for warning in report.get("warnings") or []:
        value = str(warning)
        if value.startswith("ERROR:"):
            findings.append(diagnostic("PBIR_INVALID", "error", value[6:].strip()))
        else:
            findings.append(diagnostic("PBIR_WARNING", "warning", value))

    if project.report_dir and project.report_format == "unknown":
        findings.append(diagnostic("REPORT_FORMAT_UNKNOWN", "error", "Report definition format could not be identified"))

    if project.pbip_file:
        file = project.pbip_file
        try:
            value = json.loads(file.read_text(encoding="utf-8-sig"))
            if not isinstance(value, dict):
                findings.append(diagnostic("PBIP_INVALID", "error", "PBIP root must be a JSON object", file.name))
        except (OSError, UnicodeError, ValueError):
            findings.append(diagnostic("PBIP_INVALID", "error", "Cannot parse PBIP root JSON", file.name))

    if project.pbir_file:
        file = project.pbir_file
        try:
            value = json.loads(file.read_text(encoding="utf-8-sig"))
            if not isinstance(value, dict):
                findings.append(diagnostic("PBIR_REFERENCE_INVALID", "error", "PBIR reference must be a JSON object", file.name))
        except (OSError, UnicodeError, ValueError):
            findings.append(diagnostic("PBIR_REFERENCE_INVALID", "error", "Cannot parse PBIR reference JSON", file.name))

    model = summary.get("semantic_model") or {}
    if project.semantic_model_dir:
        definition = project.semantic_model_dir / "definition"
        table_dir = definition / "tables"
        tables = sorted(table_dir.glob("*.tmdl")) if table_dir.is_dir() else []
        if not definition.is_dir():
            findings.append(diagnostic("TMDL_DEFINITION_MISSING", "warning", "No TMDL definition directory; model may use another serialization"))
        elif not tables:
            findings.append(diagnostic("TMDL_TABLES_MISSING", "warning", "No table TMDL files found"))
        for table in tables:
            content = _text(table, root, findings)
            if content is None:
                continue
            parsed = TmdlParser.parse_table(content)
            if not parsed.get("name"):
                findings.append(diagnostic("TMDL_TABLE_UNPARSED", "error", "No recognized table declaration", str(table.relative_to(root))))
        relationships = definition / "relationships.tmdl"
        if relationships.is_file():
            content = _text(relationships, root, findings)
            if content and "relationship " in content and not TmdlParser.parse_relationships(content):
                findings.append(diagnostic("TMDL_RELATIONSHIPS_UNPARSED", "error", "Relationship declarations could not be parsed", str(relationships.relative_to(root))))
        for warning in model.get("parser_warnings") or []:
            findings.append(diagnostic("TMDL_PARSER_WARNING", "warning", str(warning)))

    if project.warnings:
        for warning in project.warnings:
            findings.append(diagnostic("PROJECT_WARNING", "info", str(warning)))

    # Strict mode is intentionally transparent: parser warnings indicate
    # uncertainty, not proof of malformed TMDL. Treat such warnings as
    # validation failures rather than pretending to compile all TMDL syntax.
    return _result(project, findings, strict, summary), summary


def _result(
    project: PbipProject, findings: list[dict[str, str]], strict: bool, summary: dict[str, Any] | None
) -> dict[str, Any]:
    blocking = any(f["severity"] == "error" or (strict and f["severity"] == "warning") for f in findings)
    model = (summary or {}).get("semantic_model") or {}
    counts = {severity: sum(f["severity"] == severity for f in findings) for severity in ("error", "warning", "info")}
    return {
        "project": project.name,
        "path": str(project.project_dir.resolve()),
        "diagnostic_counts": counts,
        "valid": not blocking,
        "strict": strict,
        "parser": {
            "mode": model.get("parser_mode", "python_fallback" if project.semantic_model_dir else "none"),
            "confidence": model.get("parser_confidence"),
            "full_tmdl_grammar_verified": False,
        },
        "diagnostics": findings,
    }


def inventory(summary: dict[str, Any], *, details: bool = False) -> dict[str, Any]:
    """Publish non-secret counts and optional names, never raw DAX or connection strings."""
    model = summary.get("semantic_model") or {}
    report = summary.get("report") or {}
    tables = model.get("tables") or []
    pages = report.get("pages") or []
    result: dict[str, Any] = {
        "tables": len(tables),
        "measures": sum(len(table.get("measures") or []) for table in tables),
        "relationships": len(model.get("relationships") or []),
        "roles": len(model.get("roles") or []),
        "report_pages": len(pages),
        "report_visuals": report.get("total_visuals", 0),
        "completeness": (summary.get("completeness") or {}).get("score"),
    }
    if details:
        result["table_names"] = sorted(str(t.get("name")) for t in tables if t.get("name"))
        result["page_names"] = [str(p.get("display_name") or p.get("name") or "") for p in pages]
    return result


_SOURCE_SUFFIXES = {".pbip", ".pbir", ".pbism", ".tmdl", ".bim"}  # .bim: the legacy single-file model
_SOURCE_JSON = {"diagramLayout.json", "report.json", "model.json", "dataModelSchema.json"}


def logo_problem(logo: Path) -> dict[str, str] | None:
    """Why this logo cannot be placed in the header, checked before anything is written."""
    from docx.image.image import Image as DocxImage

    from pbip_documenter.docx_render.template import LOGO_SUFFIXES

    if not logo.is_file():
        return diagnostic("LOGO_NOT_FOUND", "error", "Logo path does not exist", str(logo))
    if logo.suffix.lower() == ".svg":
        return diagnostic("LOGO_INVALID", "error", f"{logo.name}: SVG logos are not supported; export a PNG")
    try:
        if logo.suffix.lower() not in LOGO_SUFFIXES:
            raise ValueError(logo.suffix)
        DocxImage.from_file(str(logo))
    except Exception:
        return diagnostic("LOGO_INVALID", "error", f"{logo.name} is not a readable PNG, JPEG, GIF, BMP or TIFF image")
    return None


def template_problem(template: Path) -> dict[str, str] | None:
    """Why this Word template cannot be used; both CLIs refuse the same files."""
    if not template.is_file():
        return diagnostic("TEMPLATE_NOT_FOUND", "error", "Explicit Word template does not exist", str(template))
    if template.suffix.lower() != ".docx":
        return diagnostic("TEMPLATE_INVALID", "error", "Template must be a .docx file", str(template))
    try:
        with ZipFile(template) as package:
            if "word/document.xml" not in package.namelist():
                return diagnostic("TEMPLATE_INVALID", "error", "Template is not a valid Word document",
                                  str(template))
    except (OSError, BadZipFile):
        return diagnostic("TEMPLATE_INVALID", "error", "Template is not a valid DOCX archive", str(template))
    return None


def _source_files(project: PbipProject) -> list[Path]:
    """Collect supported PBIP sources, excluding artifacts and symlink escapes."""
    root = project.project_dir.resolve()
    result: list[Path] = []
    for folder, subfolders, names in os.walk(root):
        # Prune hidden trees (.git above all) instead of walking them and filtering afterwards.
        subfolders[:] = sorted(d for d in subfolders if not d.startswith("."))
        for name in sorted(names):
            path = Path(folder) / name
            if not path.is_file():
                continue
            relative = path.relative_to(root)
            if any(part.startswith(".") and part != ".platform" for part in relative.parts):
                continue
            if not path.resolve().is_relative_to(root):
                continue
            suffix = path.suffix.lower()
            if suffix not in _SOURCE_SUFFIXES:
                # Report and theme JSON belong to the source; everything else beside it does not.
                reported = suffix == ".json" and (
                    "definition" in relative.parts or name in _SOURCE_JSON
                    or "RegisteredResources" in relative.parts or relative.parts[-2:-1] == ("StaticResources",)
                )
                if name != ".platform" and not reported:
                    continue
            result.append(path)
    return sorted(result, key=lambda path: path.relative_to(root).as_posix())


def source_fingerprint(project: PbipProject) -> str:
    """SHA256 over PBIP source paths and bytes, excluding unrelated files."""
    digest = hashlib.sha256()
    root = project.project_dir.resolve()
    for file in _source_files(project):
        relative = file.relative_to(root).as_posix().encode("utf-8")
        # Length-delimited, so no combination of a file name and its content can imitate another pair.
        digest.update(f"{len(relative)}:{file.stat().st_size}:".encode())
        digest.update(relative)
        with file.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
    return digest.hexdigest()
