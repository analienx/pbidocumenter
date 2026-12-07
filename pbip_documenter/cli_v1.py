"""Agent-first CLI: predictable subcommands and one machine-readable contract.

The historical pbip-documenter [path] syntax remains delegated to cli.main.
Generation delegates to that exact same document engine; no second renderer.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import re
import sys
import time
import traceback
from collections.abc import Sequence
from importlib import metadata
from pathlib import Path
from typing import Any, NoReturn
from zipfile import BadZipFile, ZipFile

from docx.image.image import Image as DocxImage

from copiloter import PbipProject, _resolve_reports_dir
from pbip_documenter.cli_artifacts import artifact_record, file_sha256, manifest_path, write_manifest
from pbip_documenter.cli_validation import SCHEMA_VERSION, diagnostic, inventory, source_fingerprint, validate_project
from pbip_documenter.config import VERSION
from pbip_documenter.continuity import package as continuity_package
from pbip_documenter.continuity.plan import ContinuityError, Plan, check_replaceable, make_plan, open_in_word
from pbip_documenter.docx_render.template import LOGO_SUFFIXES
from pbip_documenter.ui import Console, plural

COMMANDS = {"generate", "validate", "inspect", "doctor"}
EXIT_OK = 0
EXIT_USAGE = 2
EXIT_VALIDATION = 3
EXIT_ENVIRONMENT = 4
EXIT_INTERNAL = 5


class _ArgumentError(ValueError):
    """Invalid CLI syntax, handled through the same JSON response contract."""


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        raise _ArgumentError(message)


def _parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog="pbip-documenter",
        description="Generate and validate source-grounded Power BI Word documentation.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {VERSION}")
    sub = parser.add_subparsers(dest="command", required=True, parser_class=_Parser)
    for command in ("generate", "validate", "inspect"):
        p = sub.add_parser(command, help={
            "generate": "Validate and generate native, editable Word specifications",
            "validate": "Check source integrity and report parser diagnostics",
            "inspect": "Read safe model and report metadata without document generation",
        }[command])
        p.add_argument("reports_dir", nargs="?", default=None, help="One PBIP project or a directory of projects")
        p.add_argument("--strict", action="store_true", help="Treat parser uncertainty warnings as validation failures")
        p.add_argument("--json", action="store_true", help="Emit one JSON result on stdout (all diagnostics included)")
        if command == "generate":
            p.add_argument("--mode", choices=["default", "full"], default="default")
            p.add_argument("-o", "--output", type=Path, help="A single DOCX output path")
            p.add_argument("--template", "-t", type=Path)
            p.add_argument("--logo", type=Path)
            p.add_argument("--output-dir", type=Path, help="Batch output directory, one DOCX per project")
            p.add_argument("--dry-run", action="store_true", help="Preview destinations without writing files")
            p.add_argument("--no-overwrite", action="store_true", help="Reject existing documents or manifests")
            p.add_argument("--manifest", action="store_true", help="Write source and DOCX SHA-256 evidence beside output")
            p.add_argument("--previous", type=Path, help="Previous generated DOCX to carry owner content from")
            p.add_argument("--fresh", action="store_true", help="Ignore any previous document; generate version 1.0")
            p.add_argument("--force", action="store_true", help="Regenerate even if source and settings are unchanged")
            p.add_argument("--document-version", help="Explicit document version, for example 2.0")
        elif command == "inspect":
            p.add_argument("--details", action="store_true", help="Show model table and report page names (no source code)")
    doctor = sub.add_parser("doctor", help="Check basic installed CLI and document dependencies")
    doctor.add_argument("--json", action="store_true")
    doctor.add_argument("--template", type=Path)
    return parser


def _component(root: Path, candidate: Path) -> bool:
    for extension in (".Report", ".SemanticModel"):
        if candidate.name.endswith(extension):
            return (root / f"{candidate.name[:-len(extension)]}.pbip").exists()
    return False


def _discover(raw: str | None) -> tuple[list[PbipProject], list[dict[str, str]]]:
    root = _resolve_reports_dir(raw)
    if not root.is_dir():
        return [], [diagnostic("PATH_NOT_FOUND", "error", "Project path is not a readable directory", str(root))]
    project = PbipProject(root)
    if project.is_valid:
        return [project], []
    candidates = [
        d for d in sorted(root.iterdir())
        if d.is_dir() and not _component(root, d) and not d.name.startswith(".")
    ]
    found = [PbipProject(d) for d in candidates]
    valid = [p for p in found if p.is_valid]
    if not valid:
        return [], [diagnostic("NO_PROJECTS", "error", "No PBIP/PBIR projects found", str(root))]
    return valid, []


_T0 = time.perf_counter()  # reset when a command starts; the footer reports the time since
_SEVERITY = {"error": "red", "warning": "yellow", "info": "dim"}


def _print_continuity(con: Console, item: dict[str, Any]) -> None:
    """What moved, what needs the owner, and what was left behind."""
    counts = item["contributions"]
    if item.get("legacy_import"):
        con.line("    " + con.paint(
            "Recovered from a document without continuity data; every carried item is marked for review.", "yellow"))
    carried = plural(counts["carried"], "owner area")
    if item.get("owner_sections_carried"):
        carried += f" and {plural(item['owner_sections_carried'], 'owner-added section')}"
    rows = [("Carried forward", carried)] if counts["carried"] or item.get("owner_sections_carried") else []
    left = []
    if counts.get("not_carried"):
        left.append(plural(counts["not_carried"], "item") + " with unsupported content")
    if item.get("unrecognised_sections"):
        left.append(plural(item["unrecognised_sections"], "section") + " typed inside generated content")
    if item.get("not_located_fields"):
        left.append("not found in the previous document: " + ", ".join(item["not_located_fields"][:6]))
    if left:
        rows.append(("Not carried", con.paint("; ".join(left), "yellow")))
    if item.get("edited_section_names"):
        rows.append(("Edited sections", ", ".join(item["edited_section_names"][:6])
                     + " (regenerated from source; your edits stay in the previous document)"))
    con.facts(rows)
    review = item.get("review_items", [])
    if not review:
        return
    if rows:
        con.line()
    con.line("    " + con.paint(f"To review ({len(review)})", "bold", "yellow"))
    shown = review[:12]
    labels = [str(entry.get("label", entry["field"])) for entry in shown]
    pad = min(max(len(label) for label in labels), 30)
    for number, (entry, label) in enumerate(zip(shown, labels, strict=True), 1):
        prefix = f"      {number:>2}  " + con.paint(label.ljust(pad), "bold") + "  "
        for text in con.hang(prefix, 6 + 4 + pad + 2, entry["reason"]):
            con.line(text)
    if len(review) > 12:
        con.line(f"      ... and {len(review) - 12} more (see the summary at the top of the document)")
    con.line()
    prefix = "    " + con.paint("Next", "dim") + "   "
    for text in con.hang(prefix, 4 + 4 + 3, "Open the new document in Word, check each red [REVIEW: ...] line, "
                         "then delete the line once confirmed."):
        con.line(text)


def _heading(con: Console, name: str, valid: bool, entry: dict[str, Any] | None, show_plan: bool) -> str:
    mark = con.paint(con.glyph("ok" if valid else "fail"), "green" if valid else "red")
    if entry is None or not show_plan:
        state = con.paint("valid", "green") if valid else con.paint("invalid", "red")
    elif entry["status"] == "initial":
        state = con.paint("NEW", "bold", "green") + f"  v{entry['output_version']}"
    elif entry["status"] == "continue":
        state = (con.paint("UPDATED", "bold", "cyan")
                 + f"  v{entry['previous_version']} {con.glyph('arrow')} v{entry['output_version']}")
    else:
        state = con.paint("UP TO DATE", "dim") + f"  v{entry['output_version']}"
    return f"  {mark} " + con.paint(name, "bold") + "  " + state


def _footer(con: Console, payload: dict[str, Any], elapsed: float) -> None:
    ok = payload["exit_code"] == EXIT_OK
    entries = payload.get("continuity", [])
    bits = [plural(len(payload["projects"]), "project")] if payload.get("projects") else []
    if ok and payload["command"] == "generate":
        for status, word in (("initial", "new"), ("continue", "updated"), ("current", "up to date")):
            count = sum(entry["status"] == status for entry in entries)
            if count:
                bits.append(f"{count} {word}")
        review = sum(len(entry.get("review_items", [])) for entry in entries)
        if review:
            bits.append(con.paint(f"{review} to review", "yellow"))
        if payload.get("dry_run"):
            bits.append("dry run, no files written")
    if payload["command"] == "doctor":
        bits.append(plural(len(payload.get("checks", [])), "check"))
    bits.append(f"{elapsed:.1f} s")
    if ok:
        head = con.paint(con.glyph("ok"), "green") + " " + con.paint("Done", "bold")
    else:
        failed = f"Failed (exit {payload['exit_code']})"
        head = con.paint(con.glyph("fail"), "red") + " " + con.paint(failed, "bold", "red")
    con.line()
    con.line("  " + head + "   " + f" {con.glyph('dot')} ".join(bits))


def _diagnostic_lines(con: Console, diag: dict[str, Any], indent: int) -> None:
    label = f"{diag['severity'].upper()} [{diag['code']}]"
    con.line(" " * indent + con.paint(label, _SEVERITY.get(diag["severity"], "bold")) + ": " + diag["message"])
    if diag.get("hint"):
        con.line(" " * (indent + 2) + con.paint("Next:", "dim") + " " + diag["hint"])


def _format(payload: dict[str, Any], *, json_output: bool) -> None:
    if json_output:
        print(json.dumps(payload, ensure_ascii=True, sort_keys=True, separators=(",", ":")))
        return
    con = Console.stdout()
    ok = payload["exit_code"] == EXIT_OK
    con.line(con.paint(f"PBIP Documenter {VERSION}", "bold") + f" {con.glyph('dot')} {payload['command']}")
    con.line()
    entries = {item["project"]: item for item in payload.get("continuity", [])}
    planned = payload.get("planned_outputs", [])  # one path per project, up to date or not
    written = iter(payload.get("outputs", []))  # only the documents actually written, in project order
    for index, item in enumerate(payload.get("projects", [])):
        entry = entries.get(item["project"])
        if index:
            con.line()
        con.line(_heading(con, item["project"], item["valid"], entry, show_plan=ok))
        if ok and entry and entry["status"] != "current":
            if payload.get("dry_run"):
                path = planned[index] if len(planned) == len(payload["projects"]) else None
            else:
                path = next(written, None)
            if path:
                label = "Would write" if payload.get("dry_run") else "Saved"
                con.line("    " + con.paint(label, "dim") + "   " + path)
        if "inventory" in item:
            data = item["inventory"]
            con.line("    " + f" {con.glyph('dot')} ".join([
                f"{data['tables']} tables", f"{data['measures']} measures", f"{data['relationships']} relationships",
                f"{data['report_pages']} pages", f"{data['report_visuals']} visuals"]))
        for diag in item["diagnostics"]:
            _diagnostic_lines(con, diag, 4)
        if ok and entry and entry.get("contributions") and entry["status"] != "current":
            _print_continuity(con, entry)
    if payload.get("diagnostics"):
        con.line()
    for finding in payload.get("diagnostics", []):
        _diagnostic_lines(con, finding, 2)
    for artifact in payload.get("artifacts", []):
        if artifact.get("manifest"):
            con.line("  " + con.paint("Provenance manifest", "dim") + "   " + artifact["manifest"])
    for check in payload.get("checks", []):
        mark = con.paint(con.glyph("ok" if check["ok"] else "fail"), "green" if check["ok"] else "red")
        con.line(f"  {mark} {check['name']:<10} " + con.paint(str(check["detail"]), "dim"))
    _footer(con, payload, time.perf_counter() - _T0)


def _result(command: str, exit_code: int, **fields: Any) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION, "command": command,
        "status": "ok" if exit_code == EXIT_OK else "error", "exit_code": exit_code,
        **fields,
    }


def _preflight(
    command: str, args: argparse.Namespace
) -> tuple[list[PbipProject], list[dict[str, Any]], list[dict[str, str]], int, list[dict[str, Any]]]:
    projects, discovery = _discover(args.reports_dir)
    if discovery:
        return [], [], discovery, EXIT_USAGE, []
    results: list[dict[str, Any]] = []
    summaries: list[dict[str, Any]] = []
    for project in projects:
        # Capture stray output from optional parsers so --json is never polluted.
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            validation, summary = validate_project(project, strict=args.strict)
        summaries.append(summary)
        if command == "inspect":
            validation["inventory"] = inventory(summary, details=args.details)
        if command in {"inspect", "generate"}:
            validation["source_sha256"] = source_fingerprint(project)
        results.append(validation)
    code = EXIT_VALIDATION if any(not item["valid"] for item in results) else EXIT_OK
    return projects, results, [], code, summaries


def _generation_paths(projects: list[PbipProject], args: argparse.Namespace) -> list[str]:
    if args.output:
        return [str(args.output.expanduser().resolve())]
    base = args.output_dir.expanduser().resolve() if args.output_dir else Path.cwd() / "Exported Documents"
    paths: list[str] = []
    for project in projects:
        slug = re.sub(r"[^a-zA-Z0-9_-]", "_", project.name)
        path = base / project.name / f"{slug}_DesignSpecification_{args.mode}.docx"
        paths.append(str(path.resolve()))
    return paths


def _plan_all(
    args: argparse.Namespace, projects: list[PbipProject], results: list[dict[str, Any]],
    summaries: list[dict[str, Any]],
) -> tuple[list[Plan], list[dict[str, str]]]:
    """Plan every project before anything is written, so one ambiguity stops the whole batch."""
    base = args.output_dir.expanduser().resolve() if args.output_dir else Path.cwd() / "Exported Documents"
    explicit = args.output.expanduser().resolve() if args.output else None
    plans: list[Plan] = []
    problems: list[dict[str, str]] = []
    from pbip_documenter.cli import find_template

    found = find_template(args.template)
    template = Path(found) if found else None  # same resolution as the generator, or fingerprints diverge
    logo = _resolved_logo(args)
    for project, result, summary in zip(projects, results, summaries, strict=True):
        try:
            plan = make_plan(
                project_name=project.name, summary=summary, source_sha256=result["source_sha256"], mode=args.mode,
                template=template, logo=logo, search_dir=explicit.parent if explicit else base / project.name,
                explicit_output=explicit, previous=args.previous.expanduser().resolve() if args.previous else None,
                fresh=args.fresh, force=args.force, document_version=args.document_version,
            )
            blocked = None if plan.status == "current" else check_replaceable(plan.output, no_overwrite=args.no_overwrite)
            if blocked:
                raise blocked
        except ContinuityError as error:
            problems.append(diagnostic(error.code, "error", error.message, error.file or project.name))
            continue
        if plan.status == "current":
            problems.append(diagnostic("SOURCE_UNCHANGED", "info",
                                       "Documentation is already current; no new version generated", project.name))
        if plan.previous and open_in_word(plan.previous.path):
            problems.append(diagnostic("PREDECESSOR_OPEN", "warning",
                                       "The previous document is open in Word; unsaved edits are not carried",
                                       plan.previous.path.name))
        plans.append(plan)
    return plans, problems


def _resolved_logo(args: argparse.Namespace) -> Path | None:
    """The logo exactly as the generator will resolve it, so the planner's fingerprint and the document agree."""
    from pbip_documenter.cli import find_logo

    found = find_logo(args.logo)
    return Path(found) if found else None


def _logo_problem(logo: Path) -> dict[str, str] | None:
    if not logo.is_file():
        return diagnostic("LOGO_NOT_FOUND", "error", "Logo path does not exist")
    if logo.suffix.lower() == ".svg":
        return diagnostic("LOGO_INVALID", "error", f"{logo.name}: SVG logos are not supported; export a PNG")
    try:
        if logo.suffix.lower() not in LOGO_SUFFIXES:
            raise ValueError(logo.suffix)
        DocxImage.from_file(str(logo))
    except Exception:
        return diagnostic("LOGO_INVALID", "error", f"{logo.name} is not a readable PNG, JPEG, GIF, BMP or TIFF image")
    return None


def _generate_precheck(
    args: argparse.Namespace, projects: list[PbipProject], paths: list[str], plans: list[Plan]
) -> list[dict[str, str]]:
    problems: list[dict[str, str]] = []
    if args.output and args.output_dir:
        problems.append(diagnostic("OUTPUT_CONFLICT", "error", "Choose --output or --output-dir, not both"))
    if args.output and len(projects) > 1:
        problems.append(diagnostic("MULTIPLE_PROJECTS", "error", "--output requires exactly one project"))
    if args.template and not args.template.is_file():
        problems.append(diagnostic("TEMPLATE_NOT_FOUND", "error", "Explicit Word template does not exist"))
    elif args.template:
        if args.template.suffix.lower() != ".docx":
            problems.append(diagnostic("TEMPLATE_INVALID", "error", "Template must be a .docx file"))
        else:
            try:
                with ZipFile(args.template) as package:
                    if "word/document.xml" not in package.namelist():
                        problems.append(diagnostic("TEMPLATE_INVALID", "error", "Template is not a valid Word document"))
            except (OSError, BadZipFile):
                problems.append(diagnostic("TEMPLATE_INVALID", "error", "Template is not a valid DOCX archive"))
    logo = _resolved_logo(args)
    if logo and (problem := _logo_problem(logo)):
        problems.append(problem)
    if args.output and args.output.suffix.lower() != ".docx":
        problems.append(diagnostic("OUTPUT_INVALID", "error", "Word output filename must end with .docx"))
    if args.output_dir and args.output_dir.exists() and not args.output_dir.is_dir():
        problems.append(diagnostic("OUTPUT_DIRECTORY_INVALID", "error", "Output directory path points to a file"))
    if args.template:
        template = args.template.expanduser().resolve()
        if any(Path(path) == template for path in paths):
            problems.append(diagnostic("TEMPLATE_OUTPUT_COLLISION", "error", "Output must not replace the input template"))
    if len({str(Path(path)).casefold() if sys.platform == "win32" else path for path in paths}) != len(paths):
        problems.append(diagnostic("DUPLICATE_OUTPUT", "error", "Multiple projects resolve to the same output path"))
    if args.no_overwrite:
        current = {path for path, plan in zip(paths, plans, strict=False) if plan.status == "current"}
        for path in paths:
            if path in current:
                continue  # nothing will be written for an already-current project
            docx = Path(path)
            targets = (docx, manifest_path(docx)) if args.manifest else (docx,)
            for target in targets:
                if target.exists():
                    problems.append(diagnostic("OUTPUT_EXISTS", "error", "Target already exists", str(target)))
    return problems


def _run_generate(
    args: argparse.Namespace, projects: list[PbipProject],
    results: list[dict[str, Any]], paths: list[str], plans: list[Plan],
) -> tuple[int, list[str], list[dict[str, str]], list[dict[str, Any]]]:
    from pbip_documenter import cli

    if any(not item["valid"] for item in results):
        return EXIT_VALIDATION, [], [], []
    if args.dry_run:
        return EXIT_OK, [], [], []

    outputs: list[str] = []
    artifacts: list[dict[str, Any]] = []
    for project, result, raw_path, plan in zip(projects, results, paths, plans, strict=True):
        if plan.status == "current":
            continue
        document = Path(raw_path)
        legacy_args = [
            str(project.project_dir), "--mode", args.mode, "--output", str(document),
            "--expect-source-sha256", result["source_sha256"], "--document-version", plan.version,
        ]
        if plan.previous:
            legacy_args += ["--previous", str(plan.previous.path), "--expect-previous-sha256", plan.previous.sha256]
        else:
            legacy_args += ["--fresh"]
        if args.template:
            legacy_args += ["--template", str(args.template)]
        if logo := _resolved_logo(args):
            legacy_args += ["--logo", str(logo)]
        if args.no_overwrite:
            legacy_args += ["--no-overwrite"]
        captured = io.StringIO()
        with contextlib.redirect_stdout(captured), contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(legacy_args)
        if code:
            coded = re.search(r"ERROR \[([A-Z_]+)\]: (.*)", captured.getvalue())
            if code == EXIT_VALIDATION and plan.previous and file_sha256(plan.previous.path) != plan.previous.sha256:
                return EXIT_VALIDATION, outputs, [
                    diagnostic("PREDECESSOR_CHANGED", "error", "Previous document changed during generation",
                               project.name)
                ], artifacts
            if code == EXIT_VALIDATION:
                return EXIT_VALIDATION, outputs, [
                    diagnostic("SOURCE_CHANGED", "error", "Source changed during generation", project.name)
                ], artifacts
            if coded and code == EXIT_USAGE:  # a specific, actionable refusal from the generator
                return EXIT_USAGE, outputs, [diagnostic(coded.group(1), "error", coded.group(2).strip())], artifacts
            reason = coded.group(2).strip() if coded else ""
            return EXIT_INTERNAL, outputs, [
                diagnostic("GENERATION_FAILED", "error", f"Generation failed for {project.name}"
                           + (f": {reason}" if reason else ""))
            ], artifacts
        if not document.is_file() or document.stat().st_size <= 0:
            return EXIT_INTERNAL, outputs, [
                diagnostic("OUTPUT_MISSING", "error", "Generated document could not be verified", raw_path)
            ], artifacts
        if source_fingerprint(project) != result["source_sha256"]:
            return EXIT_INTERNAL, outputs, [
                diagnostic("SOURCE_CHANGED", "error", "Source changed during generation", project.name)
            ], artifacts
        record = artifact_record(
            document, project=project.name, source_sha256=result["source_sha256"],
            mode=args.mode, parser=result["parser"]
        )
        record["document_version"] = plan.version
        if args.manifest:
            sidecar = manifest_path(document)
            write_manifest(sidecar, record, no_overwrite=args.no_overwrite)
            record["manifest"] = str(sidecar.resolve())
        artifacts.append(record)
        outputs.append(str(document.resolve()))
    return EXIT_OK, outputs, [], artifacts


def _finish_report(plan: Plan, document: Path) -> None:
    """Replace the planning-time estimate with what the generator actually wrote."""
    if plan.inherit is None or plan.status == "current":
        return
    try:
        meta, _ = continuity_package.read_meta(document)
    except continuity_package.PackageError:
        return
    if meta is not None:
        plan.inherit.not_carried = int(meta.get("not_carried", 0))


def _doctor(template: Path | None) -> dict[str, Any]:
    from importlib.util import find_spec

    checks: list[dict[str, Any]] = []
    for module, package in (("docx", "python-docx"), ("lxml", "lxml"), ("copiloter", "pbip-documenter")):
        installed = find_spec(module) is not None
        try:
            version = metadata.version(package)
        except metadata.PackageNotFoundError:
            version = "not installed as a distribution"
        checks.append({"name": module, "ok": installed, "detail": version})
    checks.append({"name": "python", "ok": sys.version_info[:2] >= (3, 10),
                   "detail": ".".join(map(str, sys.version_info[:3]))})
    if template:
        checks.append({"name": "template", "ok": template.is_file(),
                       "detail": str(template.expanduser().resolve())})
    code = EXIT_OK if all(check["ok"] for check in checks) else EXIT_ENVIRONMENT
    return _result("doctor", code, checks=checks, projects=[], diagnostics=[], outputs=[])


def main(argv: Sequence[str] | None = None) -> int:
    global _T0
    _T0 = time.perf_counter()
    tokens = list(argv) if argv is not None else sys.argv[1:]
    if not tokens or (tokens[0] not in COMMANDS and tokens[0] not in {"-h", "--help", "--version"}):
        # Legacy entry point remains unchanged, including existing syntax.
        from pbip_documenter.cli import main as legacy_main

        return int(legacy_main(tokens))
    if tokens == ["--version"]:
        print(f"pbip-documenter {VERSION}")
        return EXIT_OK
    if tokens and tokens[0] in {"-h", "--help"}:
        _parser().print_help()
        return EXIT_OK
    parser = _parser()
    try:
        args = parser.parse_args(tokens)
    except _ArgumentError as error:
        if "--json" in tokens:
            payload = _result(
                tokens[0] if tokens and tokens[0] in COMMANDS else "unknown",
                EXIT_USAGE,
                diagnostics=[diagnostic("ARGUMENT_INVALID", "error", str(error))],
                projects=[],
                outputs=[],
            )
            _format(payload, json_output=True)
        else:
            parser.print_usage(sys.stderr)
            print(f"error: {error}", file=sys.stderr)
        return EXIT_USAGE
    if args.command == "doctor":
        result = _doctor(args.template)
        _format(result, json_output=args.json)
        return int(result["exit_code"])

    try:
        projects, results, errors, code, summaries = _preflight(args.command, args)
        planned = _generation_paths(projects, args) if args.command == "generate" and projects else []
        artifacts: list[dict[str, Any]] = []
        outputs: list[str] = []
        plans: list[Plan] = []
        if args.command == "generate" and projects and code == EXIT_OK:
            plans, plan_problems = _plan_all(args, projects, results, summaries)
            errors.extend(plan_problems)
            if len(plans) == len(projects):
                planned = [str(plan.output.resolve()) for plan in plans]
        if args.command == "generate":
            precheck = _generate_precheck(args, projects, planned, plans) if projects else []
            blocking = [d for d in errors if d["severity"] == "error"]
            if precheck or (blocking and code == EXIT_OK):
                errors.extend(precheck)
                code = EXIT_USAGE
            elif code == EXIT_OK and not args.dry_run:
                code, outputs, generation_errors, artifacts = _run_generate(args, projects, results, planned, plans)
                errors.extend(generation_errors)
                for plan, path in zip(plans, planned, strict=True):
                    _finish_report(plan, Path(path))
        payload = _result(
            args.command, code, projects=results, diagnostics=errors, outputs=outputs,
            **({"planned_outputs": planned, "dry_run": args.dry_run, "artifacts": artifacts,
                "continuity": [plan.report() for plan in plans]}
               if args.command == "generate" else {}),
        )
    except Exception as error:  # the contract promises a JSON result and an exit code, never a raw traceback
        if not args.json:
            traceback.print_exc()
        payload = _result(
            args.command, EXIT_INTERNAL, projects=[], outputs=[],
            diagnostics=[diagnostic("UNEXPECTED_ERROR", "error",
                                    f"Processing failed ({type(error).__name__}): {str(error)[:300]}")],
        )
    _format(payload, json_output=args.json)
    return int(payload["exit_code"])


if __name__ == "__main__":
    raise SystemExit(main())
