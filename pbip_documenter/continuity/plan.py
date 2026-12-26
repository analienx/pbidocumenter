"""Deterministic continuity planning: find the previous document, decide each owner field, apply it.

No AI and no fuzzy matching: identity is the report logical ID (or the project name when there
is none), ownership persists through stored hashes, and anything uncertain is carried and flagged.
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Collection
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from docx.oxml.ns import qn

from pbip_documenter.cli_artifacts import file_sha256
from pbip_documenter.config import VERSION
from pbip_documenter.continuity import package
from pbip_documenter.continuity.fields import (
    DOC,
    EXCLUDED_SECTIONS,
    FIELDS,
    MARKER,
    Extra,
    Field,
    Place,
    add_anchors,
    block_extent,
    content_text,
    has_marker,
    has_tracked_changes,
    history_rows,
    locate,
    owner_sections,
    regions,
    section_hashes,
    shape_of,
)
from pbip_documenter.continuity.transfer import notice, transfer
from pbip_documenter.docx_render.template import ASSETS

_VERSION = re.compile(r"(\d+)\.(\d+)")
_MAX_FILES, _MAX_BYTES = 200, 100 * 1024 * 1024
_NO_ID = {"", "—", "(not found)"}
GROUPS_VERSION = 3  # of the rules in compute_groups
# The release whose documents last changed for an unchanged source. A document from an older one is refreshed on the
# next plain run. Raise it when figures, tables or wording change; never above the package version.
OUTPUT_CHANGED_IN = (6, 3, 0)
# The built-in template counts as this one value whatever its bytes, so that restyling it is a release change
# (above) and not a changed setting. It is the hash the 6.0 to 6.1 documents recorded for it.
_BUILT_IN_TEMPLATE = "890fe306e1be59aee3be73e44ff5c2d1c8994bbf65b7b5ce80f8dc59497bc616"
_REVISED = {"data_sources": 3, "roles": 3}  # GROUPS_VERSION in which a rule last changed: older values say nothing
_CONNECTOR = re.compile(r"\b([A-Z][A-Za-z0-9]*\.[A-Z][A-Za-z0-9]*)\s*\(\s*(\"[^\"\n]*\")?")
_TRANSFORMS = {"Table", "List", "Text", "Number", "Date", "DateTime", "DateTimeZone", "Duration", "Record", "Value",
               "Binary", "Json", "Csv", "Splitter", "Combiner", "Replacer", "Comparer", "Logical", "Time",
               "Currency", "Percentage", "Int64", "Double", "Function", "Expression", "Uri", "Lines", "Error",
               "Action", "Diagnostics", "Variable", "Type", "Single", "Decimal", "Byte", "Guid", "Culture"}


class ContinuityError(Exception):
    """An actionable, user-resolvable continuity problem with a stable diagnostic code."""

    def __init__(self, code: str, message: str, file: str | None = None) -> None:
        super().__init__(message)
        self.code, self.message, self.file = code, message, file


def valid_id(value: Any) -> bool:
    return isinstance(value, str) and value.strip() not in _NO_ID


def identity_of(summary: dict[str, Any], project_name: str) -> str:
    logical = (summary.get("report") or {}).get("logical_id")
    return f"report:{logical}" if valid_id(logical) else f"name:{project_name.casefold()}"


def _digest(value: Any) -> str:
    return package.sha256_text(json.dumps(value, sort_keys=True, default=str, separators=(",", ":")))


def compute_groups(summary: dict[str, Any]) -> dict[str, str]:
    """Coarse source fingerprints; a change prompts an owner review of the fields that depend on them."""
    model, report = summary.get("semantic_model") or {}, summary.get("report") or {}
    tables = model.get("tables") or []
    sources_m = [str(part.get("m_expression", "")) for t in tables for part in t.get("partitions") or []]
    sources_m += [str(e.get("expression", "")) for e in model.get("expressions") or []]  # shared queries too
    connectors = sorted({
        # The first literal argument is the server, workspace or endpoint: moving to another one is a change
        # the owner must see, not just swapping one connector function for another.
        f"{m.group(1)}({m.group(2) or ''})"
        for text in sources_m for m in _CONNECTOR.finditer(text)
        if m.group(1).split(".")[0] not in _TRANSFORMS
    })
    sources = {
        "declared": sorted(map(str, model.get("data_sources") or [])),
        "expressions": sorted((str(e.get("name")), sorted(map(str, e.get("data_sources") or [])))
                              for e in model.get("expressions") or []),
        "partitions": sorted((str(t.get("name")), str(p.get("type")), str(p.get("mode")))
                             for t in tables for p in t.get("partitions") or []),
        "connectors": connectors,
    }
    return {
        "pages": _digest(sorted(str(p.get("id") or p.get("display_name")) for p in report.get("pages") or [])),
        "tables": _digest(sorted(str(t.get("name")) for t in tables)),
        "data_sources": _digest(sources),
        "connectivity": _digest(report.get("dataset_mode")),
        "roles": _digest([
            [str(role.get("name")), role.get("model_permission"),
             [[p.get("table"), " ".join(str(p.get("expression")).split())]
              for p in role.get("table_permissions") or []],
             [[h.get("table"), h.get("column")] for h in role.get("hidden_objects") or []]]
            for role in model.get("roles") or []]),
    }


def config_sha(mode: str, template: Path | None, logo: Path | None) -> str:
    built_in = template is not None and template.resolve().parent == ASSETS
    return _digest({
        "mode": mode,
        "template": _BUILT_IN_TEMPLATE if built_in else
                    file_sha256(template) if template and template.is_file() else None,
        "logo": file_sha256(logo) if logo and logo.is_file() else None,
    })


def _written_before_output_changed(meta: dict[str, Any]) -> bool:
    numbers = re.findall(r"\d+", str(meta.get("generator_version") or ""))[:3]
    return tuple(map(int, numbers)) < OUTPUT_CHANGED_IN


def _version_tuple(text: str) -> tuple[int, int] | None:
    m = _VERSION.fullmatch(text.strip())
    return (int(m.group(1)), int(m.group(2))) if m else None


@dataclass
class Previous:
    path: Path
    sha256: str
    meta: dict[str, Any] | None
    version: str
    edited: bool
    document_sha: str
    doc: Any = None


def _open(path: Path) -> Any:
    from docx import Document

    try:
        return Document(str(path))
    except Exception as error:
        raise ContinuityError("PREDECESSOR_UNREADABLE", "The previous document is not a readable Word file",
                              path.name) from error


def _row_text(doc: Any, label: str) -> str:
    target = locate(regions(doc), Place("row", DOC, label))
    return content_text(target.items) if target else ""


def _legacy_matches(doc: Any, logical_id: str | None, report_name: str) -> bool:
    cmdb = _row_text(doc, "Report ID") or _row_text(doc, "Project / CMDB ID")
    if valid_id(logical_id) and valid_id(cmdb):
        return cmdb == logical_id
    return _row_text(doc, "Solution / Report Name").casefold() == report_name.casefold()


def _describe(path: Path) -> Previous:
    try:
        meta, actual = package.read_meta(path)
    except package.UnsupportedMetadata as error:
        raise ContinuityError("PREDECESSOR_METADATA_UNSUPPORTED",
                              "The previous document was written by a newer PBIP Documenter", path.name) from error
    except package.PackageError as error:
        raise ContinuityError("PREDECESSOR_UNREADABLE", "The previous document is not a readable Word file",
                              path.name) from error
    doc = _open(path)
    version = meta["document_version"] if meta else _row_text(doc, "Version")
    return Previous(path, file_sha256(path), meta, version,
                    edited=True if meta is None else meta["document_xml_sha256"] != actual,
                    document_sha=actual, doc=doc)


def _candidates(
    search_dir: Path, identities: Collection[str], logical_id: str | None, report_name: str
) -> list[Previous]:
    if not search_dir.is_dir():
        return []
    found: list[Previous] = []
    unsupported: list[str] = []
    usable = [p for p in search_dir.glob("*.docx")
              if not p.name.startswith(("~$", ".pbipdoc-")) and p.is_file() and not p.is_symlink()
              and p.stat().st_size <= _MAX_BYTES]
    # Newest first, so a shared folder holding more documents than the cap still offers the real predecessor.
    files = sorted(usable, key=lambda p: (-p.stat().st_mtime, p.name))[:_MAX_FILES]
    for path in files:
        try:
            meta, _ = package.read_meta(path)
        except package.UnsupportedMetadata:
            unsupported.append(path.name)
            continue
        except package.PackageError:
            continue
        if meta is not None:
            if meta["identity"] in identities:
                found.append(_describe(path))
        elif "_DesignSpecification_" in path.name:
            try:
                candidate = _describe(path)
            except ContinuityError:
                continue
            if _legacy_matches(candidate.doc, logical_id, report_name):
                found.append(candidate)
    if not found and unsupported:
        raise ContinuityError("PREDECESSOR_METADATA_UNSUPPORTED",
                              "A previous document was written by a newer PBIP Documenter", unsupported[0])
    return found


# ..._full_v1.2, ..._default, and the copies Windows and OneDrive make: "... (2)", "... - Copy", "... - Copy (2)".
_NAMED_MODE = re.compile(r"_(default|full)(?:_v\d+\.\d+)?(?:\s*-\s*Copy|\s*\(\d+\))*$", re.IGNORECASE)


def _mode_of(candidate: Previous) -> str | None:
    """Which document this is, concise or full.

    Documents written before continuity existed carry no metadata, and those are exactly the ones a first
    upgrade run meets, so the generated file name is read when the metadata cannot say.
    """
    recorded = (candidate.meta or {}).get("mode")
    if recorded:
        return str(recorded)
    named = _NAMED_MODE.search(candidate.path.stem)
    return named.group(1).lower() if named else None


def choose_head(candidates: list[Previous], mode: str | None = None) -> Previous | None:
    """Highest version wins; identical copies collapse; this mode's copy, else an edited copy; else ambiguous."""
    if not candidates:
        return None
    ranked = sorted(candidates, key=lambda c: _version_tuple(c.version) or (-1, -1), reverse=True)
    top = [c for c in ranked if _version_tuple(c.version) == _version_tuple(ranked[0].version)]
    unique = list({c.document_sha: c for c in top}.values())
    if len(unique) > 1:
        # A concise and a full document of the same version are different documents, not rival copies:
        # the run already knows which one it is writing, so it continues that one even when both were
        # edited. Only when the mode cannot tell them apart does an edited copy win.
        same_mode = [c for c in unique if _mode_of(c) == mode] if mode else []
        pool = same_mode or unique
        edited = [c for c in pool if c.edited]
        unique = edited or pool
    if len(unique) != 1:
        raise ContinuityError("PREDECESSOR_AMBIGUOUS",
                              "Several divergent previous documents share the latest version: "
                              + ", ".join(sorted(c.path.name for c in top)))
    return unique[0]


def _moved_from(
    search_dir: Path, identity: str, report_name: str, mode: str, others: Collection[str]
) -> Previous | None:
    """The report's document in a sibling output folder, for a project folder that was renamed since.

    Only a certain match counts: the same report identifier and name, in exactly one folder that belongs to no
    other project of this run. Anything less starts a new document, as before.
    """
    if not identity.startswith("report:") or not search_dir.parent.is_dir():
        return None
    skip = {name.casefold() for name in (search_dir.name, *others)}
    matches: list[Previous] = []
    for folder in sorted(search_dir.parent.iterdir()):
        if folder.name.casefold() in skip or not folder.is_dir() or folder.is_symlink():
            continue
        if not any(folder.glob("*_DesignSpecification_*.docx")):
            continue
        try:
            head = choose_head([c for c in _candidates(folder, (identity,), None, report_name) if c.meta], mode)
        except ContinuityError:
            return None
        if head and _row_text(head.doc, "Solution / Report Name").casefold() == report_name.casefold():
            matches.append(head)
    return matches[0] if len(matches) == 1 else None


@dataclass
class Decision:
    key: str
    action: str  # carry | default | reset | missing
    items: list[Any] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)  # review reasons, shown to the owner
    marker: str | None = None  # new review marker to insert (None when carried text already has one)


@dataclass
class Inherit:
    source: Any
    source_version: str
    decisions: dict[str, Decision]
    history: list[list[str]]
    modified: list[str]
    unrecognised: list[str]
    extras: list[Extra] = field(default_factory=list)
    not_carried: int = 0
    not_located: list[str] = field(default_factory=list)
    refresh: bool = False  # the source is unchanged; only the generator is newer


def _as_written(now: str, stored: Any) -> bool:
    """True when an area holds no more than the generator put there.

    A document written before shapes were recorded only promises that nobody pasted a picture or a table:
    its links cannot be told apart from the generated ones, so they are left out of the comparison.
    """
    if isinstance(stored, str) and ":" in stored:
        return now == stored
    return now.startswith("0:")


def _label(f: Field) -> str:
    place = f.places[0]
    return place.label or place.scope


def inherit_from(prev: Previous, now: dict[str, str], extra_defaults: dict[str, tuple[str, ...]],
                 keep: Collection[str] = ()) -> Inherit:
    """What the new version takes over. Groups in ``keep`` are compared even if their rule has changed."""
    found = regions(prev.doc)
    meta = prev.meta
    stored = (meta or {}).get("fields", {})
    old_groups = (meta or {}).get("groups", {})
    if meta is not None and (stored_version := meta.get("groups_version") or 1) < GROUPS_VERSION:
        # Only the rules that changed are dropped: every other group still reports a real change. A list that was
        # empty before 3 may only mean that the older file formats were not read then.
        old_groups = {g: v for g, v in old_groups.items() if g in keep
                      or (stored_version >= _REVISED.get(g, 0) and (stored_version >= 3 or v != _digest([])))}
    decisions: dict[str, Decision] = {}
    blocked: list[str] = []
    missing: list[str] = []
    for f in FIELDS:
        if f.reset:
            decisions[f.key] = Decision(f.key, "reset")
            continue
        # Legacy places are a fallback for documents that predate a field; never an addition to a current one.
        targets = [(p, t) for p in f.places if not p.legacy if (t := locate(found, p)) is not None]
        if not targets and meta is None:
            targets = [(p, t) for p in f.places if p.legacy if (t := locate(found, p)) is not None]
        if not targets:
            decisions[f.key] = Decision(f.key, "missing")
            if (meta is None and not f.introduced) or f.key in stored:
                missing.append(_label(f))
            continue
        humans: list[tuple[Place, Any]] = []
        for place, target in targets:
            text = content_text(target.items)
            if has_tracked_changes(target.items):
                blocked.append(_label(f))
            record = stored.get(f.key)
            # A picture pasted beside the untouched suggestion is owner content, so the text alone cannot
            # decide: an area that gained anything since it was written belongs to the owner.
            shape = shape_of(target.items)
            if meta is not None and isinstance(record, dict):
                untouched = (_as_written(shape, record.get("shape")) and record.get("origin") == "default"
                             and package.sha256_text(text) == record.get("written"))
            else:
                patterns = f.defaults + extra_defaults.get(f.key, ())
                untouched = _as_written(shape, None) and any(re.fullmatch(rx, text) for rx in patterns)
            if not untouched:
                humans.append((place, target))
        if not humans:
            decisions[f.key] = Decision(f.key, "default")
            continue
        candidates = humans
        record = stored.get(f.key)
        if len(humans) > 1 and isinstance(record, dict):
            # Several places hold owner text: one edited since generation is the newest and wins outright.
            edited = [h for h in humans if package.sha256_text(content_text(h[1].items)) != record.get("written")]
            candidates = edited or humans
        chosen_place, chosen = candidates[0]  # several fresh edits: the first place in the document is kept
        rivals = [(p, t) for p, t in candidates[1:] if content_text(t.items) != content_text(chosen.items)]
        decision = Decision(f.key, "carry", chosen.items)
        changed = [g for g in f.groups if g in old_groups and old_groups[g] != now.get(g)]
        fresh: list[str] = []  # reasons that need a new review line; an open one already has its line
        if has_marker(chosen.items):
            decision.reasons.append("review requested in the previous version is still open")
        # Independent of that older flag: a change since the last version always gets its own line, or the
        # owner would never learn about it while an earlier review stays open.
        if meta is None:
            fresh.append("recovered from an earlier document; confirm it is still correct")
        elif changed:
            fresh.append(f"{', '.join(g.replace('_', ' ') for g in changed)} changed since version {prev.version}")
        if rivals:
            fresh.append(f"edited differently in {chosen_place.scope} and {rivals[0][0].scope}; "
                         f"kept {chosen_place.scope}")
        decision.reasons.extend(fresh)
        if fresh:
            note = "; ".join(fresh)
            if rivals:  # the other text is shown in the document only, never in the JSON result
                other = " / ".join(content_text(rivals[0][1].items).splitlines())[:200]
                note += f" (the other text was: {other})"
            decision.marker = f"{MARKER} {note} — delete this line once confirmed]"
        decisions[f.key] = decision
    extras: list[Extra] = []
    unrecognised: list[str] = []
    if meta is not None:
        known = set(meta.get("sections", {})) | {p.scope for f in FIELDS for p in f.places} | EXCLUDED_SECTIONS
        extras, unrecognised = owner_sections(found, known)
        blocked.extend(e.names[0] for e in extras if has_tracked_changes(e.items))
    if blocked:
        raise ContinuityError("PREDECESSOR_TRACKED_CHANGES",
                              "Accept or reject tracked changes in: " + ", ".join(sorted(set(blocked))),
                              prev.path.name)
    modified: list[str] = []
    if meta is not None:
        current, recorded = section_hashes(found), meta.get("sections", {})
        modified = [h for h, digest in recorded.items() if h in current and current[h] != digest]
    inherit = Inherit(prev.doc, prev.version, decisions, history_rows(found), modified, unrecognised, extras)
    inherit.not_located = missing
    return inherit


@dataclass
class Plan:
    project: str
    status: str  # initial | continue | current
    output: Path
    version: str
    identity: str
    report_logical_id: str | None
    model_logical_id: str | None
    source_sha256: str
    config_sha256: str
    groups: dict[str, str]
    mode: str = "default"
    previous: Previous | None = None
    inherit: Inherit | None = None
    moved: bool = False  # found in the output folder of the project's earlier name
    held: str | None = None  # why an up-to-date document was not given the current layout

    def context(self) -> Context:
        return Context(self.version, self.inherit, self.mode)

    def meta(self, ctx: Context) -> dict[str, Any]:
        prev_meta = self.previous.meta if self.previous else None
        return {
            "schema": package.SCHEMA, "tool": "pbip-documenter", "generator_version": VERSION,
            "lineage_id": prev_meta["lineage_id"] if prev_meta else str(uuid.uuid4()),
            "generation_id": str(uuid.uuid4()),
            "parent_generation_id": prev_meta["generation_id"] if prev_meta else None,
            "parent_document_sha256": self.previous.sha256 if self.previous else None,
            "document_version": self.version, "mode": ctx.mode, "identity": self.identity,
            "report_logical_id": self.report_logical_id, "model_logical_id": self.model_logical_id,
            "source_sha256": self.source_sha256, "config_sha256": self.config_sha256,
            "generated_at_utc": datetime.now(timezone.utc).isoformat(),
            "groups": self.groups, "groups_version": GROUPS_VERSION,
            "fields": ctx.records, "sections": ctx.sections,
            "not_carried": self.inherit.not_carried if self.inherit else 0,
        }

    def report(self) -> dict[str, Any]:
        """JSON-safe summary: counts and field keys only, never business text."""
        out: dict[str, Any] = {
            "project": self.project, "status": self.status, "output_version": self.version,
            "previous_document": str(self.previous.path) if self.previous else None,
            "previous_version": self.previous.version if self.previous else None,
            "identity_match": self.identity.split(":")[0] if self.previous else None,
            "legacy_import": bool(self.previous and self.previous.meta is None),
        }
        if self.inherit:
            decisions = list(self.inherit.decisions.values())
            out["contributions"] = {
                "carried": sum(d.action == "carry" for d in decisions),
                "needs_review": sum(bool(d.reasons) for d in decisions),
                "reset": sum(d.action == "reset" for d in decisions),
                "not_carried": self.inherit.not_carried,
                "not_located": len(self.inherit.not_located),
            }
            labels = {f.key: _label(f) for f in FIELDS}
            out["review_items"] = [{"field": d.key, "label": labels[d.key], "reason": "; ".join(d.reasons)}
                                   for d in decisions if d.reasons]
            out["edited_generated_sections"] = len(self.inherit.modified)
            out["edited_section_names"] = self.inherit.modified[:20]  # generated headings, never owner text
            out["not_located_fields"] = list(self.inherit.not_located)
            out["unrecognised_sections"] = len(self.inherit.unrecognised)
            out["owner_sections_carried"] = sum(len(e.names) for e in self.inherit.extras)
        return out


def _bump(version: str) -> str:
    parsed = _version_tuple(version)
    if parsed is None:
        raise ContinuityError("VERSION_REQUIRED", f"Previous version '{version}' is not major.minor; "
                              "pass --document-version")
    return f"{parsed[0]}.{parsed[1] + 1}"


def make_plan(
    *, project_name: str, summary: dict[str, Any], source_sha256: str, mode: str, template: Path | None,
    logo: Path | None, search_dir: Path, explicit_output: Path | None, previous: Path | None, fresh: bool,
    force: bool, document_version: str | None, no_overwrite: bool = False, others: Collection[str] = (),
    older_sha256: str | None = None,
) -> Plan:
    report = summary.get("report") or {}
    logical = report.get("logical_id") if valid_id(report.get("logical_id")) else None
    report_name = report.get("display_name", summary.get("project_name", ""))  # as the document's title cell
    identity = identity_of(summary, project_name)
    # A document written before the report had an ID, or before its ID was read, goes by the project's name.
    identities = (identity, identity_of({}, project_name))
    groups, config = compute_groups(summary), config_sha(mode, template, logo)
    chosen: Previous | None = None
    moved = False
    if template and template.is_file():
        try:
            embedded, _ = package.read_meta(template)
        except package.PackageError:
            embedded = None
        if embedded is not None:
            raise ContinuityError("TEMPLATE_INVALID", "Template already contains PBIP Documenter continuity data",
                                  template.name)
    if not fresh:
        if previous is not None:
            chosen = _describe(previous)
            if chosen.meta is not None and chosen.meta["identity"] not in identities:
                raise ContinuityError("PREDECESSOR_IDENTITY_MISMATCH",
                                      "The previous document belongs to a different report", previous.name)
            if chosen.meta is None and not _legacy_matches(chosen.doc, logical, report_name):
                raise ContinuityError("PREDECESSOR_IDENTITY_MISMATCH",
                                      "The previous document belongs to a different report", previous.name)
        else:
            chosen = choose_head(_candidates(search_dir, identities, logical, report_name), mode)
            if chosen is None and explicit_output is None:
                chosen = _moved_from(search_dir, identity, report_name, mode, others)
                moved = chosen is not None
    if document_version is not None:
        wanted = _version_tuple(document_version)
        if wanted is None:
            raise ContinuityError("VERSION_INVALID", "Document version must look like 1.3")
        old = _version_tuple(chosen.version) if chosen else None
        if old is not None and wanted <= old:
            raise ContinuityError("VERSION_NOT_INCREASING",
                                  f"Document version must be greater than the previous {old[0]}.{old[1]}")
        version = document_version
    else:
        version = _bump(chosen.version) if chosen else "1.0"
    slug = re.sub(r"[^a-zA-Z0-9_-]", "_", project_name)
    output = explicit_output or search_dir / f"{slug}_DesignSpecification_{mode}_v{version}.docx"
    plan = Plan(project_name, "initial", output, version, identity, logical,
                (summary.get("semantic_model") or {}).get("logical_id"), source_sha256, config, groups, mode)
    if chosen is None:
        return plan
    plan.previous, plan.moved = chosen, moved
    meta = chosen.meta
    wanted_elsewhere = explicit_output is not None and explicit_output.resolve() != chosen.path.resolve()
    unchanged = bool(meta and not force and document_version is None
                     and meta["source_sha256"] in (source_sha256, older_sha256)
                     and meta["config_sha256"] == config and not wanted_elsewhere)
    refresh = unchanged and meta is not None and _written_before_output_changed(meta)
    extra = {"doc.cmdb_id": tuple(re.escape(v) for v in (logical, "—", "(not found)") if v)}
    # Documents before 6.3 said "all data" about a role that hides tables or columns: have the owner look at it.
    roles = (summary.get("semantic_model") or {}).get("roles") or []
    keep = ("roles",) if any(role.get("hidden_objects") for role in roles) else ()
    if refresh:
        # Nobody asked for this new version, so whatever stands in its way leaves the document as it is
        # instead of failing a run that has nothing else to do.
        if output.exists() and (no_overwrite or check_replaceable(output, no_overwrite=False)):
            plan.held = "the existing document was edited or must not be replaced"
        elif open_in_word(chosen.path):
            plan.held = "it is open in Word"
        else:
            try:
                plan.inherit = inherit_from(chosen, groups, extra, keep)
                plan.inherit.refresh = True
            except ContinuityError as error:
                plan.held = error.message
    if unchanged and plan.inherit is None:
        plan.status, plan.version = "current", chosen.version
        plan.output = chosen.path
        return plan
    if plan.inherit is None:
        plan.inherit = inherit_from(chosen, groups, extra, keep)
    plan.status = "continue"
    return plan


def plan_notes(plan: Plan) -> list[tuple[str, str]]:
    """(code, message) for what a plain run decided by itself; both commands print these."""
    notes: list[tuple[str, str]] = []
    if plan.previous and plan.moved:
        folder = plan.previous.path.parent.name
        notes.append(("PREDECESSOR_MOVED", f"Continuing this report's document from the folder '{folder}'"))
    if plan.held:
        notes.append(("LAYOUT_NOT_REFRESHED", f"The document keeps its older layout: {plan.held}"))
    elif plan.inherit and plan.inherit.refresh:
        notes.append(("LAYOUT_REFRESHED", "The source is unchanged; this version brings the document to the "
                      f"layout of PBIP Documenter {VERSION}"))
    return notes


def open_in_word(path: Path) -> bool:
    """Word keeps a hidden owner file (``~$`` plus the file name) beside a document while it is open."""
    # Word drops no character of a short name, one of a seven-character stem, two of a longer one.
    name = path.name
    return any((path.parent / f"~${rest}").exists() for rest in (name, name[1:], name[2:]))


def check_replaceable(path: Path, *, no_overwrite: bool) -> ContinuityError | None:
    """An existing output may only be replaced when it is an unedited generated document."""
    if no_overwrite or not path.exists() or package.is_unedited(path):
        return None
    return ContinuityError("OUTPUT_EDITED", "Existing document was edited or is not a generated document",
                           str(path))


def _place_extra(doc: Any, extra: Extra, clones: list[Any]) -> None:
    """Put an owner-added section back just before the generated heading it preceded (else after its predecessor)."""
    found = regions(doc)
    body = doc.element.body
    anchor: Any = None
    by_text = {r.text: i for i, r in reversed(list(enumerate(found)))}  # the first heading of each text wins
    if extra.before in by_text and by_text[extra.before] > 0:
        previous = found[by_text[extra.before] - 1]
        anchor = previous.items[-1] if previous.items else previous.heading
    elif extra.after in by_text:
        index = by_text[extra.after]
        block = block_extent(found, index)
        anchor = block[-1] if block else found[index].heading
    if anchor is None:
        tail = body.find(qn("w:sectPr"))
        for clone in clones:
            body.append(clone) if tail is None else tail.addprevious(clone)
        return
    for clone in clones:
        anchor.addnext(clone)
        anchor = clone


class Context:
    """What build_doc needs: the document version, inherited content, and what it ends up writing."""

    def __init__(self, version: str, inherit: Inherit | None, mode: str = "default") -> None:
        self.version, self.inherit, self.mode = version, inherit, mode
        self.records: dict[str, dict[str, str]] = {}
        self.sections: dict[str, str] = {}
        self._anchor: Any = None

    def history(self) -> list[list[str]]:
        today = datetime.now().strftime("%Y-%m-%d")
        if self.inherit is None:
            return [[self.version, today, "[Document Owner]", "Initial version"], ["", "", "", ""]]
        what = f"Layout updated by PBIP Documenter {VERSION}, source unchanged" if self.inherit.refresh else (
            "Regenerated from PBIP source")
        change = f"{what} (derived from version {self.inherit.source_version})"
        return [*self.inherit.history, [self.version, today, "[Document Owner]", change], ["", "", "", ""]]

    def mark_summary(self, doc: Any) -> None:
        if self.inherit is not None:
            self._anchor = doc.add_paragraph()._p

    def field_text(self, doc: Any, key: str) -> str:
        """Current text of an owner field in ``doc`` (empty when its place is missing)."""
        field = next(f for f in FIELDS if f.key == key)
        target = locate(regions(doc), field.places[0])
        return content_text(target.items) if target else ""

    def finish(self, doc: Any) -> None:
        carried: set[str] = set()
        if self.inherit is not None:
            for f in FIELDS:
                decision = self.inherit.decisions[f.key]
                if decision.action != "carry":
                    continue
                for index, place in enumerate(p for p in f.places if not p.legacy):
                    target = locate(regions(doc), place)
                    if target is None:
                        continue
                    clones, skipped = transfer(decision.items, self.inherit.source, doc, self.inherit.source_version)
                    if index == 0:  # one field written into two places is still one set of skipped items
                        self.inherit.not_carried += skipped
                    if decision.marker:
                        clones.insert(0, notice(decision.marker, color="C00000"))
                    target.replace(clones)
                    carried.add(f.key)
        if self.inherit is not None:
            for extra in self.inherit.extras:
                clones, skipped = transfer(extra.items, self.inherit.source, doc, self.inherit.source_version)
                self.inherit.not_carried += skipped
                _place_extra(doc, extra, clones)
        add_anchors(doc)
        found = regions(doc)
        for f in FIELDS:
            first = next((p for p in f.places if not p.legacy), None)
            target = locate(found, first) if first else None
            if target is not None:
                self.records[f.key] = {"origin": "human" if f.key in carried else "default",
                                       "written": package.sha256_text(content_text(target.items)),
                                       "shape": shape_of(target.items)}
        self.sections = section_hashes(regions(doc))
        if self.inherit is not None:  # owner sections are never "generated": they keep being carried
            for extra in self.inherit.extras:
                for name in extra.names:
                    self.sections.pop(name, None)
        if self.inherit is not None and self._anchor is not None:
            self._summary(doc)

    def _summary(self, doc: Any) -> None:
        from pbip_documenter.docx_render.typography import bullet_item, callout

        inherit = self.inherit
        assert inherit is not None
        decisions = list(inherit.decisions.values())
        review = [(f, inherit.decisions[f.key]) for f in FIELDS if inherit.decisions[f.key].reasons]
        existing = set(doc.element.body)
        callout(doc, f"Document continuity — version {self.version}, derived from version "
                     f"{inherit.source_version}. {sum(d.action == 'carry' for d in decisions)} owner contribution(s) "
                     f"carried forward, {len(review)} to review, {inherit.not_carried} not carried.")
        callout(doc, "Technical information was regenerated from the current PBIP source. Carried owner content "
                     "has not been independently approved.")
        for f, d in review[:20]:
            bullet_item(doc, f"{_label(f)} — {d.reasons[0]}")
        if inherit.modified:
            bullet_item(doc, "Edited outside the owner fields in the previous version (not carried, see that "
                             "document): " + ", ".join(inherit.modified[:10]))
        if inherit.extras:
            bullet_item(doc, "Sections added by the owner (carried forward): "
                             + ", ".join(n for e in inherit.extras for n in e.names[:10]))
        if inherit.unrecognised:
            bullet_item(doc, "Sections added in the previous version (not carried; they sit inside generated "
                             "content): "
                             + ", ".join(inherit.unrecognised[:10]))
        if inherit.not_located:
            bullet_item(doc, "Not found in the previous document: " + ", ".join(inherit.not_located[:10]))
        added = [e for e in doc.element.body if e not in existing]
        anchor = self._anchor
        for element in added:
            anchor.addnext(element)
            anchor = element
        self._anchor.getparent().remove(self._anchor)
        self._anchor = None

