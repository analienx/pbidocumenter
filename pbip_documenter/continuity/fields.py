"""Owner-maintained field registry and the Word body locators shared by reader and writer.

Fields are found by their generated heading and row labels, so the same code reads
documents produced by this version and by earlier versions.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from docx.oxml import OxmlElement
from docx.oxml.ns import qn

from pbip_documenter.continuity.package import sha256_text

MARKER = "[REVIEW:"
SCOPE_DEFAULT = "[SUGGESTED] Describe the business capabilities this solution covers, maintained by the document owner."
SUPPORT_CUSTOM_DEFAULT = "[SUGGESTED] Add procedures specific to your organisation; they are carried into later versions."
W_P, W_TBL, W_TR, W_TC, W_SDT, W_T = (qn(t) for t in ("w:p", "w:tbl", "w:tr", "w:tc", "w:sdt", "w:t"))
_TRACKED = tuple(qn(t) for t in ("w:ins", "w:del", "w:moveFrom", "w:moveTo"))


@dataclass(frozen=True)
class Place:
    kind: str  # "row" (value cell of a labelled table row) or "block" (content under a heading)
    scope: str  # heading text that owns the row or block
    label: str = ""
    legacy: bool = False  # only used to read documents that carry no continuity metadata


@dataclass(frozen=True)
class Field:
    key: str
    places: tuple[Place, ...]
    groups: tuple[str, ...] = ()  # source groups whose change should prompt an owner review
    reset: bool = False  # release-specific: never inherited
    defaults: tuple[str, ...] = ()  # regexes matching the untouched text of older documents
    introduced: bool = False  # did not exist in documents written before continuity


def _row(scope: str, label: str) -> Place:
    return Place("row", scope, label)


TBC = r"\[To be confirmed\]"
DOC = "Document control"
OPS1, OPS2, SUP = "2.1 Delivered artifacts", "2.2 Connectivity and refresh", "4.1 Support contacts"
FIELDS: tuple[Field, ...] = (
    Field("doc.owner", (_row(DOC, "Document Owner"),), defaults=(TBC,)),
    Field("business_owner", (_row(DOC, "Business Owner"), _row(SUP, "Business Owner")), defaults=(TBC,)),
    Field("doc.classification", (_row(DOC, "Classification / GxP"),), defaults=(TBC,)),
    Field("doc.id", (_row(DOC, "Document ID"),), defaults=(TBC,), introduced=True),
    Field("doc.cmdb_id", (_row(DOC, "CMDB ID"), Place("row", DOC, "Project / CMDB ID", legacy=True)),
          defaults=(TBC,)),
    Field("doc.release", (_row(DOC, "Related Change / Release"),), reset=True),
    Field("purpose", (Place("block", "1.1 Purpose"),),
          defaults=(r"\[SUGGESTED\] Describe the business problem this report solves and the intended outcome\.",)),
    Field("users", (Place("block", "1.2 Users and usage"),), groups=("pages",),
          defaults=(r"\[SUGGESTED\] List user groups, the pages they use, and decisions they make\.",)),
    Field("scope", (Place("block", "Business scope"), Place("block", "1.3 In scope", legacy=True)),
          groups=("pages", "tables"),
          defaults=(re.escape(SCOPE_DEFAULT), r"\[SUGGESTED\] \d+ pages? — .* \d+ tables, \d+ measures\. Data from \d+ source\(s\)\.",)),
    Field("out_of_scope", (Place("block", "1.4 Out of scope"),), groups=("pages", "tables"),
          defaults=(r"\[SUGGESTED\] Confirm out-of-scope capabilities, excluded user scenarios, refresh SLAs, "
                    r"and integration limits with the report owner\. "
                    r"These exclusions cannot be established from PBIP source alone\.",)),
    Field("assumptions", (Place("block", "1.5 Assumptions, dependencies and limitations"),),
          groups=("data_sources",),
          defaults=(r"\[SUGGESTED\] List assumptions, dependencies \(e\.g\. SharePoint sites, mapping files\), "
                    r"and limitations\.",)),
    Field("ops.workspace", (_row(OPS1, "Workspace(s)"),), defaults=(TBC,)),
    Field("ops.deployment", (_row(OPS1, "Deployment path"),), defaults=(TBC,)),
    Field("ops.refresh", (_row(OPS2, "Refresh schedule"),), groups=("connectivity", "data_sources"), defaults=(TBC,)),
    Field("ops.refresh_owner", (_row(OPS2, "Refresh owner / monitor"),), defaults=(TBC,)),
    Field("ops.gateway", (_row(OPS2, "Gateway / special connectivity"),), groups=("connectivity", "data_sources"),
          defaults=(TBC,)),
    Field("access", (Place("block", "2.3 Access and security summary"),), groups=("roles",),
          defaults=(r"\[SUGGESTED\] Development and testing in a dedicated Power BI workspace\. "
                    r"Published via Power BI App with audience-based access\.\n\[SUGGESTED\] "
                    r"((?:RLS|Security) roles present — see Section 3\.5\.|"
                    r"No RLS roles defined — all app users see the same dataset\.)",)),
    Field("references", (Place("block", "2.4 References"),),
          defaults=(TBC + r" Backlog / demand record\n" + TBC + r" Support runbook / access document",)),
    Field("support.technical_owner", (_row(SUP, "Technical Owner"),), defaults=(TBC,)),
    Field("support.queue", (_row(SUP, "Support Queue"),), defaults=(TBC,)),
    Field("support.custom", (Place("block", "Organisation-specific support scenarios"),),
          defaults=(re.escape(SUPPORT_CUSTOM_DEFAULT),), introduced=True),
    Field("maintenance", (Place("block", "4.3 Manual maintenance activities"),), groups=("data_sources",),
          defaults=(r"\[SUGGESTED\] Update region mapping file when new company codes are added\n\[SUGGESTED\] "
                    r"Provision workspace/app access for new users via Entra ID groups",)),
    Field("evidence", (Place("block", "4.4 Related evidence and documents"),), reset=True),
)
HISTORY_SCOPE = "5. Revision history"
EXCLUDED_SECTIONS = {HISTORY_SCOPE, DOC}
ANCHOR_PREFIX = "_pbipd_"  # a leading underscore makes the bookmark hidden in Word's own dialog
_SECTION_NUMBER = re.compile(r"^\s*\d+(?:\.\d+)*\.?\s+")
_ANCHORS: dict[Place, str] = {
    place: f"{ANCHOR_PREFIX}{f.key.replace('.', '_')}_{n}"
    for f in FIELDS for n, place in enumerate(p for p in f.places if not p.legacy)
}


def norm(text: str) -> str:
    return " ".join(text.split())


MC_FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"


def _descend(element: Any, tag: str) -> Iterator[Any]:
    """Elements named ``tag`` in ``element`` (itself included), skipping the VML copies Word adds to text boxes."""
    if element.tag == tag:
        yield element
    for child in element.iterchildren():
        if child.tag != MC_FALLBACK:
            yield from _descend(child, tag)


def text_of(element: Any) -> str:
    return "".join(t.text or "" for t in _descend(element, W_T))


def content_text(items: list[Any]) -> str:
    """Normalised visible text, one line per non-empty paragraph, ignoring review markers."""
    lines = [norm(text_of(p)) for item in items for p in _descend(item, W_P)]
    return "\n".join(line for line in lines if line and not line.startswith(MARKER))


_MEDIA = tuple(qn(t) for t in ("w:drawing", "w:pict", "w:object", "w:tbl"))
_LINK = qn("w:hyperlink")


def shape_of(items: list[Any]) -> str:
    """How much of an area is not text: pictures, tables and objects, then links.

    The generator writes plain paragraphs into owner areas, and a link into a few of them when Power BI or Jira
    data is available. So a picture is always the owner's, and a link is theirs when there is one more than the
    generator wrote. Comparing this with what was written keeps a pasted screenshot from being dropped as if the
    area still held nothing but the untouched suggestion.
    """
    media = sum(1 for item in items for _ in item.iter(*_MEDIA))
    links = sum(1 for item in items for _ in item.iter(_LINK))
    return f"{media}:{links}"


def has_marker(items: list[Any]) -> bool:
    return any(norm(text_of(p)).startswith(MARKER) for item in items for p in _descend(item, W_P))


def has_tracked_changes(items: list[Any]) -> bool:
    return any(next(item.iter(*_TRACKED), None) is not None for item in items)


def _is_inert(p: Any) -> bool:
    """Trailing page-break-only paragraphs or section carriers are layout, not content."""
    if p.tag != W_P:
        return False
    if p.find(f"{qn('w:pPr')}/{qn('w:sectPr')}") is not None:
        return True
    breaks = [b for b in p.iter(qn("w:br")) if b.get(qn("w:type")) == "page"]
    return bool(breaks) and not text_of(p).strip()


@dataclass
class Region:
    """Content between one heading and the next heading of any level."""

    heading: Any
    level: int
    text: str
    items: list[Any]


class Regions(list[Region]):
    """The heading regions of a document, plus the hidden owner-area anchors found in it."""

    anchors: dict[str, Any]


def regions(doc: Any) -> Regions:
    names = {s.style_id: s.name or "" for s in doc.styles}
    found = Regions()
    found.anchors = {}
    for mark in doc.element.body.iter(qn("w:bookmarkStart")):
        name = mark.get(qn("w:name")) or ""
        if name.startswith(ANCHOR_PREFIX):
            found.anchors.setdefault(name, mark)
    for child in doc.element.body:
        if child.tag not in (W_P, W_TBL, W_SDT):
            continue
        level = 0
        if child.tag == W_P:
            style = child.find(f"{qn('w:pPr')}/{qn('w:pStyle')}")
            name = names.get(style.get(qn("w:val")), "") if style is not None else ""
            if name.startswith("Heading ") and name[8:].isdigit():
                level = int(name[8:])
        if level:
            found.append(Region(child, level, norm(text_of(child)), []))
        elif found:
            found[-1].items.append(child)
    for region in found:
        while region.items and _is_inert(region.items[-1]):
            region.items.pop()
    return found


@dataclass
class Target:
    """A located field: the value cell of a row, or the extent of a block under its heading."""

    heading: Any | None  # block anchor
    cell: Any | None  # row value cell
    items: list[Any]

    def replace(self, clones: list[Any]) -> None:
        if self.cell is not None:
            for old in self.items:
                self.cell.remove(old)
            for clone in clones:
                self.cell.append(clone)
            if len(self.cell) == 0 or self.cell[-1].tag != W_P:
                self.cell.append(OxmlElement("w:p"))
            return
        for old in self.items:
            old.getparent().remove(old)
        anchor = self.heading
        assert anchor is not None
        for clone in clones:
            anchor.addnext(clone)
            anchor = clone


def _extent_end(found: list[Region], index: int) -> int:
    """Index after the last region that belongs to ``found[index]``: its deeper subsections."""
    end = index + 1
    while end < len(found) and found[end].level > found[index].level:
        end += 1
    return end


def block_extent(found: list[Region], index: int) -> list[Any]:
    """Heading's own items plus owner-added deeper subsections, up to the next equal-or-higher heading."""
    items = list(found[index].items)
    for follower in found[index + 1:_extent_end(found, index)]:
        items.append(follower.heading)
        items.extend(follower.items)
    while items and _is_inert(items[-1]):
        items.pop()
    return items


def _find_row(items: list[Any], label: str, loose: bool = False) -> Any | None:
    for item in items:
        if item.tag != W_TBL:
            continue
        for row in item.findall(W_TR):
            cells = row.findall(W_TC)
            if len(cells) < 2:
                continue
            text = norm(text_of(cells[0]))
            if (_loose(text) == _loose(label)) if loose else (text == label):
                return cells[1]
    return None


def _loose(text: str) -> str:
    """Heading or label without its section number, case or trailing colon: a rename that kept the words."""
    return norm(_SECTION_NUMBER.sub("", text)).casefold().rstrip(":").strip()


def _row_target(cell: Any) -> Target:
    return Target(None, cell, [c for c in cell if c.tag in (W_P, W_TBL, W_SDT)])


def _resolve(found: list[Region], place: Place) -> tuple[int, Target] | None:
    """Where an owner area is: by its hidden anchor, else by exact text, else by text without numbering and case.

    Never fuzzy: the same document always resolves the same way. The index is the heading region that holds it.
    """
    mark = getattr(found, "anchors", {}).get(_ANCHORS.get(place, ""))
    if mark is not None:
        paragraph = next(mark.iterancestors(W_P), None)
        if place.kind == "block":
            for index, region in enumerate(found):
                if region.heading is paragraph:
                    return index, Target(region.heading, None, block_extent(found, index))
        elif paragraph is not None and paragraph.getparent() is not None and paragraph.getparent().tag == W_TC:
            label = paragraph.getparent()
            cells = label.getparent().findall(W_TC)
            position = cells.index(label)
            if position + 1 < len(cells):
                top = next((a for a in label.iterancestors() if a.getparent() is not None
                            and a.getparent().tag == qn("w:body")), None)
                owner = next((i for i, r in enumerate(found) if any(item is top for item in r.items)), -1)
                return owner, _row_target(cells[position + 1])
    for loose in (False, True):
        for index, region in enumerate(found):
            if (_loose(region.text) != _loose(place.scope)) if loose else (region.text != place.scope):
                continue
            items = block_extent(found, index)
            if place.kind == "block":
                return index, Target(region.heading, None, items)
            cell = _find_row(items, place.label, loose)
            if cell is not None:
                return index, _row_target(cell)
    return None


def locate(found: list[Region], place: Place) -> Target | None:
    resolved = _resolve(found, place)
    return resolved[1] if resolved else None


def add_anchors(doc: Any) -> None:
    """Hidden, zero-length bookmarks on each owner area's heading or row label.

    Probed in Word: a bookmark spanning the text is deleted when the text is replaced, and one at the start moves
    when Enter is pressed there. A collapsed one after the last character survived every retype and edit tried, so an
    owner who renames or renumbers an area does not lose their content. Not found is still reported, never guessed.
    """
    found = regions(doc)
    taken = [int(m.get(qn("w:id")) or 0) for m in doc.element.body.iter(qn("w:bookmarkStart"))
             if (m.get(qn("w:id")) or "").isdigit()]
    next_id = max([*taken, 15100]) + 1
    for place, name in _ANCHORS.items():
        resolved = _resolve(found, place)
        if name in found.anchors or resolved is None:
            continue
        target = resolved[1]
        if place.kind == "block":
            paragraph = target.heading
        else:
            label = target.cell.getprevious() if target.cell is not None else None
            paragraph = label.find(W_P) if label is not None else None
        if paragraph is None:
            continue
        start, end = OxmlElement("w:bookmarkStart"), OxmlElement("w:bookmarkEnd")
        for element in (start, end):
            element.set(qn("w:id"), str(next_id))
        start.set(qn("w:name"), name)
        paragraph.append(start)
        start.addnext(end)
        next_id += 1


@dataclass
class Extra:
    """Sections the owner added between two generated ones, carried back to the same position."""

    names: list[str]
    items: list[Any]  # headings and content, in document order
    before: str | None  # the next generated heading: where the section goes back to
    after: str | None  # the generated heading it followed: the fallback position


def owner_sections(found: list[Region], known: set[str]) -> tuple[list[Extra], list[str]]:
    """Headings the generator never wrote and no owner area contains.

    A group is carried only where its position is unambiguous: it follows an owner area, or comes after the
    last generated section. A heading inserted in the middle of generated content cannot be separated from the
    generated text below it, so it is reported instead of moved.
    """
    owned = {p.scope for f in FIELDS for p in f.places}
    covered: set[int] = set()
    canonical: dict[int, str] = {}  # region index -> the generated heading it is, even when the owner renamed it
    for f in FIELDS:
        for place in f.places:
            resolved = _resolve(found, place)
            if resolved is not None and resolved[0] >= 0:
                canonical.setdefault(resolved[0], place.scope)
                covered.update(range(resolved[0], _extent_end(found, resolved[0])))
    for index, region in enumerate(found):
        if region.text in owned:
            canonical.setdefault(index, region.text)
            covered.update(range(index, _extent_end(found, index)))

    def recognised(index: int) -> bool:
        return index in canonical or found[index].text in known

    def name_of(index: int) -> str:
        return canonical.get(index, found[index].text)

    foreign = [i for i, r in enumerate(found) if not recognised(i) and i not in covered]
    carried: list[Extra] = []
    left: list[str] = []
    seen = 0
    while seen < len(foreign):
        start = end = foreign[seen]
        while seen < len(foreign) and foreign[seen] == end:
            end += 1
            seen += 1
        group = found[start:end]
        names = [r.text for r in group]
        # A renamed owner heading still counts as its generated self, so a section the owner added under it
        # is placed back there instead of being reported as sitting inside generated content.
        previous_index = next((k for k in range(start - 1, -1, -1) if recognised(k)), None)
        next_index = next((k for k in range(end, len(found)) if recognised(k)), None)
        after = name_of(previous_index) if previous_index is not None else None
        before = name_of(next_index) if next_index is not None else None
        if after is not None and (after in owned or before is None):
            items = [element for r in group for element in (r.heading, *r.items)]
            carried.append(Extra(names, items, before, after))
        else:
            left.extend(names)
    return carried, left


def history_rows(found: list[Region]) -> list[list[str]]:
    """Rows of the revision-history table that carry any text, also when the owner renumbered the heading."""
    for loose in (False, True):
        for index, region in enumerate(found):
            matches = (_loose(region.text) == _loose(HISTORY_SCOPE)) if loose else (region.text == HISTORY_SCOPE)
            if not matches:
                continue
            for item in block_extent(found, index):
                if item.tag == W_TBL:
                    rows = [[norm(text_of(c)) for c in r.findall(W_TC)] for r in item.findall(W_TR)][1:]
                    return [(r + [""] * 4)[:4] for r in rows if any(r)]
    return []


def section_hashes(found: list[Region]) -> dict[str, str]:
    """Fingerprint every generated heading section, to report edits made outside the owner fields."""
    owned = {p.scope for f in FIELDS for p in f.places if not p.legacy} | EXCLUDED_SECTIONS
    hashes: dict[str, str] = {}
    for region in found:
        if region.text in owned or region.text in hashes:
            continue
        geometry = "".join(
            f"{e.get('x')},{e.get('y')},{e.get('cx')},{e.get('cy')};"
            for item in region.items for e in item.iter(qn("a:off"), qn("a:ext"))
        )
        squeezed = "".join(content_text(region.items).split())
        hashes[region.text] = sha256_text(squeezed + "|" + geometry)
    return hashes
