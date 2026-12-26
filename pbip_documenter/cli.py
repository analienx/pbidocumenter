"""
Command-line interface for the PBI Design Specification generator.

This module provides the main entry point for generating Word documents
from Power BI project (PBIP) files.
"""

import argparse
import os
import sys
import tempfile
import time
import typing
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from pbip_documenter.cli_artifacts import file_sha256, publish
from pbip_documenter.cli_validation import REMEDIATION_HINTS, logo_problem, source_fingerprint, template_problem
from pbip_documenter.config import VERSION
from pbip_documenter.continuity import package
from pbip_documenter.continuity.plan import (
    ContinuityError,
    Plan,
    check_replaceable,
    make_plan,
    open_in_word,
    plan_notes,
)
from pbip_documenter.dependencies import augmentation_enabled
from pbip_documenter.discovery import find_projects, same_output_folder
from pbip_documenter.docx_render.template import ASSETS, LOGO_SUFFIXES, shows_placeholder_logo
from pbip_documenter.services.document_service import build_doc
from pbip_documenter.ui import Console, plural, review_block


def _get_bundle_dir() -> typing.Any:
    if hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    if getattr(sys, "frozen", False):
        return Path(sys.argv[0]).resolve().parent
    return Path(__file__).resolve().parent.parent


BUNDLE_DIR = _get_bundle_dir()


# Import from copiloter (sibling script, or bundled via PyInstaller)
sys.path.insert(0, str(BUNDLE_DIR))

try:
    from copiloter import VERSION as COP_VER
    from copiloter import PbipProject, _resolve_reports_dir, build_project_summary
except ImportError:
    print("ERROR: copiloter.py not found alongside pbip_documenter/")
    sys.exit(1)


def _search_bases() -> list[Path]:
    """Where a template or logo is looked for, nearest first; ASSETS is what the package itself ships."""
    return [Path.cwd(), Path.cwd() / "Templates", BUNDLE_DIR, BUNDLE_DIR / "Templates", ASSETS]


def find_template(explicit: typing.Any = None) -> str | None:
    """The explicit template, else one left in the working folder, else the built-in one."""
    if explicit:
        return str(explicit)
    for name in [
        "Design Specification Template.docx",
        "Design_Specification_Roman_Template.docx",
        "Design_Specification.docx",
    ]:
        for base in _search_bases():
            candidate = base / name
            if candidate.is_file():
                return str(candidate)
    return None


def find_logo(explicit: typing.Any = None) -> str | None:
    """The explicit logo, else a ``logo.png`` (or .jpg ...) left in the working folder or ``Templates``.

    None means the built-in MyCorp placeholder. Names are tried in a fixed order so the same folder always gives the
    same logo, and the name is matched however it is capitalised, as Windows would.
    """
    if explicit:
        return str(explicit)
    wanted = {f"logo{suffix}": index for index, suffix in enumerate(LOGO_SUFFIXES)}
    for folder in _search_bases():
        try:
            found = sorted(((wanted[p.name.lower()], p) for p in folder.iterdir()
                            if p.is_file() and p.name.lower() in wanted), key=lambda pair: (pair[0], pair[1].name))
        except OSError:
            continue
        if found:
            return str(found[0][1])
    return None


@dataclass(frozen=True)
class GenerationOutcome:
    """Typed result of rendering, stamping, and atomically publishing one project document."""

    exit_code: int
    output: Path
    error_code: str | None = None
    error_message: str | None = None
    counts: dict[str, int] | None = None


def generate_project_document(
    proj: PbipProject,
    summary: dict[str, typing.Any],
    plan: Plan,
    *,
    mode: str,
    logo_path: str | None,
    template_path: str | None,
    no_overwrite: bool = False,
    expect_source_sha256: str | None = None,
    expect_previous_sha256: str | None = None,
) -> GenerationOutcome:
    """Render, stamp, verify, and atomically publish a single project specification.

    Shared by both the legacy CLI (``cli.main``) and the v1 CLI (``cli_v1``) so
    project extraction, continuity planning, and DOCX stamping execute once.
    """
    op = plan.output
    if expect_previous_sha256 and (plan.previous is None or plan.previous.sha256 != expect_previous_sha256):
        return GenerationOutcome(
            exit_code=3,
            output=op,
            error_code="PREDECESSOR_CHANGED",
            error_message=f"Previous document changed before generation: {proj.name}",
        )

    augmentation = None
    if augmentation_enabled():
        # pandas and the Parquet engine are optional in local-only mode.
        from pbip_documenter.augmentation.service import build_augmentation_bundle

        augmentation = build_augmentation_bundle(summary)

    ctx = plan.context()
    doc = build_doc(summary, mode, logo_path, template_path, augmentation=augmentation, continuity=ctx)
    counts = plan.report()["contributions"] if plan.inherit else None

    if no_overwrite and op.exists():
        return GenerationOutcome(
            exit_code=2,
            output=op,
            error_code="OUTPUT_EXISTS",
            error_message=f"Output already exists (no-overwrite enabled): {op}",
        )

    # Save into the destination directory and publish atomically. Failed
    # generation must not replace the previously valid specification.
    try:
        op.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary_path = tempfile.mkstemp(prefix=".pbipdoc-", suffix=".docx", dir=op.parent)
    except OSError as error:
        return GenerationOutcome(
            exit_code=2,
            output=op,
            error_code="OUTPUT_DIRECTORY_INVALID",
            error_message=f"Cannot write to {op.parent}: {error.strerror or error}",
        )
    os.close(fd)
    try:
        doc.save(temporary_path)
        stamped = package.stamp(Path(temporary_path), plan.meta(ctx))
        if plan.previous and file_sha256(plan.previous.path) != plan.previous.sha256:
            return GenerationOutcome(
                exit_code=3,
                output=op,
                error_code="PREDECESSOR_CHANGED",
                error_message=f"Previous document changed during generation: {proj.name}",
            )
        if not no_overwrite and check_replaceable(op, no_overwrite=False):
            return GenerationOutcome(
                exit_code=2,
                output=op,
                error_code="OUTPUT_EDITED",
                error_message=f"Output was edited during generation: {op}",
            )
        if expect_source_sha256 and source_fingerprint(proj) != expect_source_sha256:
            # Detect edits made while Word was being assembled, BEFORE
            # replacing a previous document with an inconsistent result.
            return GenerationOutcome(
                exit_code=3,
                output=op,
                error_code="SOURCE_CHANGED",
                error_message=f"Project source changed during generation: {proj.name}",
            )
        if not stamped:  # checked last so a changed source or predecessor is reported first
            return GenerationOutcome(
                exit_code=5,
                output=op,
                error_code="STAMP_FAILED",
                error_message=f"Could not embed continuity data in {op.name}",
            )
        publish(Path(temporary_path), op, no_overwrite=no_overwrite)
    except FileExistsError:
        return GenerationOutcome(
            exit_code=2,
            output=op,
            error_code="OUTPUT_EXISTS",
            error_message=f"Output was created during generation: {op}",
        )
    except PermissionError:
        return GenerationOutcome(
            exit_code=2,
            output=op,
            error_code="OUTPUT_LOCKED",
            error_message=f"Cannot write {op}; close it in Word or choose another --output",
        )
    finally:
        Path(temporary_path).unlink(missing_ok=True)

    return GenerationOutcome(exit_code=0, output=op, counts=counts)


def _refuse(con: Console, code: str, message: str, indent: int = 0) -> None:
    """One coded error line, and what to do about it."""
    con.error(f"{' ' * indent}ERROR [{code}]: {message}")
    if hint := REMEDIATION_HINTS.get(code):
        con.line(" " * (indent + 2) + con.paint("Next:", "dim") + " " + hint)


def main(argv: Sequence[str] | None = None) -> typing.Any:
    """
    Main entry point for the CLI.

    Parses command-line arguments and processes all PBIP projects
    in the specified reports directory.
    """
    ap = argparse.ArgumentParser(description="Generate PBI Design Spec .docx from PBIP")
    ap.add_argument("reports_dir", nargs="?", default=None, help="One PBIP project folder, or a folder holding "
                    "project folders (searched up to 3 levels deep). Default: ./Reports")
    ap.add_argument(
        "--mode",
        choices=["default", "full"],
        default="default",
        help="Documentation detail level (default: concise, full: complete)",
    )
    ap.add_argument(
        "--output",
        "-o",
        type=str,
        default=None,
        help="Output DOCX path (default: Exported Documents/<ProjectName>/ under the working directory)",
    )
    ap.add_argument("--logo", type=str, default=None, help="Path to logo image for document header")
    ap.add_argument("--template", "-t", type=str, default=None, help="Path to Word template (.docx)")
    ap.add_argument("--no-overwrite", action="store_true", help="Refuse to replace an existing DOCX")
    lineage = ap.add_mutually_exclusive_group()
    lineage.add_argument("--previous", type=Path, default=None,
                         help="Previous generated DOCX to carry owner content from")
    lineage.add_argument("--fresh", action="store_true", help="Ignore any previous document; generate version 1.0")
    ap.add_argument("--force", action="store_true", help="Write a new version even when nothing changed")
    ap.add_argument("--document-version", default=None, help="Explicit document version, for example 2.0")
    ap.add_argument("--expect-source-sha256", default=None, help=argparse.SUPPRESS)
    ap.add_argument("--expect-previous-sha256", default=None, help=argparse.SUPPRESS)
    ap.add_argument("--version", action="version", version=f"%(prog)s {VERSION}")
    args = ap.parse_args(argv)

    # Resolve reports directory
    REPORTS_DIR = _resolve_reports_dir(args.reports_dir)

    template_path = find_template(args.template)
    logo_path = find_logo(args.logo)

    started = time.perf_counter()
    con = Console.stdout()
    con.banner(VERSION)
    # Both CLIs refuse the same templates and logos, so a direct run cannot crash mid-build on a file the
    # planner would have rejected.
    checks = [("--template", template_problem(Path(template_path))) if args.template and template_path else None,
              ("--logo", logo_problem(Path(logo_path))) if logo_path else None]
    for argument, problem in [c for c in checks if c]:
        if problem:
            _refuse(con, problem["code"], f"{problem['message']} ({argument})")
            return 2
    if not (template_path and os.path.isfile(template_path)):
        template_path = None
    if logo_path:
        where = Path(logo_path).parent.resolve()
        source = "" if args.logo else f"  (found in {'this folder' if where == Path.cwd() else where})"
        logo_note = Path(logo_path).name + source
    elif not shows_placeholder_logo(template_path, None):
        logo_note = "as in the template"
    else:
        logo_note = "MyCorp placeholder  (your own: --logo file, or save logo.png in this folder)"
    con.facts(
        [
            ("Template", Path(template_path).name if template_path else "none (building from scratch)"),
            ("Logo", logo_note),
            ("Mode", args.mode),
            ("Reports", str(REPORTS_DIR)),
            ("Versions", con.paint(f"documenter {VERSION} + copiloter {COP_VER}", "dim")),
        ],
        indent=2,
    )
    con.line()

    if not REPORTS_DIR.is_dir():
        _refuse(con, "PATH_NOT_FOUND", f"Reports folder not found at {REPORTS_DIR}")
        return 2

    valid_projects, skipped = find_projects(REPORTS_DIR)
    if not valid_projects:
        _refuse(con, "NO_PROJECTS", f"No PBIP projects found in {REPORTS_DIR}")
        return 2
    for name in skipped:
        con.line("  " + con.paint("skipped", "dim") + f" {name}  " + con.paint("(not a PBIP project)", "dim"))

    explicit = Path(args.output).expanduser() if args.output else None
    previous = args.previous.expanduser() if args.previous else None
    if explicit and explicit.suffix.lower() != ".docx":
        _refuse(con, "OUTPUT_INVALID", "Word output filename must end with .docx")
        return 2

    # Never replace a user-supplied Word template with generated output.
    # Regular reruns to the same output DOCX remain supported.
    if explicit and template_path and explicit.resolve() == Path(template_path).resolve():
        _refuse(con, "TEMPLATE_OUTPUT_COLLISION", "--output must not overwrite the Word template "
                "specified by --template.")
        return 2

    if len(valid_projects) > 1 and (explicit or previous):
        _refuse(con, "MULTIPLE_PROJECTS", f"{'--output' if explicit else '--previous'} needs a single project, "
                f"but {len(valid_projects)} were found.")
        return 2

    if clash := same_output_folder(valid_projects):
        _refuse(con, "DUPLICATE_OUTPUT", clash)
        return 2

    generated = 0
    failures: list[tuple[str, int]] = []  # one project that cannot be documented does not stop the others
    for proj in valid_projects:
        con.line("  " + con.paint(proj.name, "bold"))
        try:
            summary = build_project_summary(proj)
        except Exception as error:
            _refuse(con, "GENERATION_FAILED", f"Could not read {proj.name}: {type(error).__name__}: {error}", indent=2)
            failures.append((proj.name, 5))
            continue
        extraction_errors = [
            warning for warning in (summary.get("report") or {}).get("warnings", [])
            if str(warning).startswith("ERROR:")
        ]
        if extraction_errors:
            for warning in extraction_errors:
                print(f"  {warning}")
            _refuse(con, "PBIR_INVALID", "Invalid PBIR source definitions; refusing an incomplete "
                    "specification.", indent=2)
            failures.append((proj.name, 3))
            continue
        for warning in proj.warnings:
            con.line("    " + con.paint(f"Note: {warning}", "yellow"))
        con.line("    " + con.paint("Completeness", "dim") + f"   {summary.get('completeness', {}).get('score', '?')}")

        try:
            plan = make_plan(
                project_name=proj.name, summary=summary, source_sha256=source_fingerprint(proj), mode=args.mode,
                template=Path(template_path) if template_path else None, logo=Path(logo_path) if logo_path else None,
                search_dir=explicit.parent if explicit else Path.cwd() / "Exported Documents" / proj.name,
                explicit_output=explicit, previous=previous, fresh=args.fresh, force=args.force,
                document_version=args.document_version, no_overwrite=args.no_overwrite,
                others=[p.name for p in valid_projects], older_sha256=source_fingerprint(proj, before_6_3=True),
            )
            if plan.status != "current":
                blocked = check_replaceable(plan.output, no_overwrite=args.no_overwrite)
                if blocked:
                    raise blocked
        except ContinuityError as error:
            _refuse(con, error.code, error.message, indent=2)
            failures.append((proj.name, 2))
            continue
        except Exception as error:
            _refuse(con, "GENERATION_FAILED", f"Could not plan {proj.name}: {type(error).__name__}: {error}", indent=2)
            failures.append((proj.name, 5))
            continue
        op = plan.output
        for _, note in plan_notes(plan):
            con.line("    " + con.paint(f"Note: {note}", "dim"))
        if plan.status == "current":
            con.line(f"    {con.paint(con.glyph('ok'), 'green')} Already up to date (version {plan.version})")
            con.line("    " + con.paint(str(op), "dim") + "\n")
            generated += 1
            continue
        if plan.previous:
            con.line(f"    Continuing from version {plan.previous.version} {con.glyph('arrow')} {plan.version}"
                     + con.paint(f"  ({plan.previous.path.name})", "dim"))
            if open_in_word(plan.previous.path):
                con.line("    " + con.paint("WARNING [PREDECESSOR_OPEN]: The previous document is open in Word; "
                                            "unsaved edits are not carried", "yellow"))
        con.line(f"    Building the {args.mode} document...")

        try:
            outcome = generate_project_document(
                proj,
                summary,
                plan,
                mode=args.mode,
                logo_path=logo_path,
                template_path=template_path,
                no_overwrite=args.no_overwrite,
                expect_source_sha256=args.expect_source_sha256,
                expect_previous_sha256=args.expect_previous_sha256,
            )
        except Exception as error:  # a double-clicked build must explain itself, not show a traceback
            _refuse(con, "GENERATION_FAILED", f"Could not build {op.name}: {type(error).__name__}: {error}", indent=2)
            failures.append((proj.name, 5))
            continue
        if outcome.exit_code != 0:
            _refuse(con, str(outcome.error_code), str(outcome.error_message), indent=2)
            failures.append((proj.name, outcome.exit_code))
            continue
        counts = outcome.counts
        if counts and (counts["carried"] or counts["needs_review"] or counts["not_carried"]):
            con.line(f"    Carried {plural(counts['carried'], 'owner contribution')} {con.glyph('dot')} "
                     f"{counts['needs_review']} to review {con.glyph('dot')} {counts['not_carried']} not carried")
        generated += 1
        con.line(f"    {con.paint(con.glyph('ok'), 'green')} Saved  {op}"
                 + con.paint(f"  ({op.stat().st_size / 1024:,.0f} KB)", "dim"))
        # Counts alone leave the owner hunting through the document for what changed.
        review_block(con, plan.report().get("review_items", []))
        con.line()

    if failures:
        con.line()
        con.error(f"  {con.glyph('fail')} {plural(len(failures), 'project')} not documented: "
                  + ", ".join(name for name, _ in failures))
        if generated:
            con.line(f"  {con.paint(con.glyph('ok'), 'green')} {plural(generated, 'project')} documented or up to date")
        return failures[0][1]
    con.line(f"  {con.paint(con.glyph('ok'), 'green')} {con.paint('Done', 'bold')}   "
             f"{plural(generated, 'project')} {con.glyph('dot')} {time.perf_counter() - started:.1f} s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
