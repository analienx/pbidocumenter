"""Copy owner-authored Word content into a freshly generated document.

Content is scanned first and the destination is only changed for items that can be
carried safely. Anything else becomes a visible "[NOT CARRIED]" notice; the previous
document is never modified, so the original remains the recovery copy.
"""

from __future__ import annotations

import copy
import io
from typing import Any

from docx.image.image import Image
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

from pbip_documenter.continuity.fields import W_P, W_SDT

_R_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_W14 = "{http://schemas.microsoft.com/office/word/2010/wordml}"
_UNSUPPORTED = ("w:object", "w:control", "w:altChunk", "w:subDoc", "w:footnoteReference", "w:endnoteReference")
_DROP = ("w:bookmarkStart", "w:bookmarkEnd", "w:commentRangeStart", "w:commentRangeEnd", "w:permStart",
         "w:permEnd", "w:proofErr")


def _unwrap(item: Any) -> list[Any]:
    if item.tag != W_SDT:
        return [item]
    content = item.find(qn("w:sdtContent"))
    return [child for c in (content if content is not None else []) for child in _unwrap(c)]


def _unsupported_reason(item: Any, src: Any) -> str | None:
    for tag in _UNSUPPORTED:
        if next(item.iter(qn(tag)), None) is not None:
            return "embedded or linked object"
    rels = src.part.rels
    for element in item.iter():
        for name, rid in element.attrib.items():
            if not name.startswith(_R_NS):
                continue
            if rid not in rels:
                return "content with a missing relationship"
            rel = rels[rid]
            if rel.is_external:
                continue
            if not rel.reltype.endswith("/image"):
                return "chart or embedded part"
            try:
                Image.from_blob(rel.target_part.blob)  # EMF, WMF and SVG cannot be re-embedded
            except Exception:
                return "image in an unsupported format"
    return None


def _list_style(src: Any, num_id: str | None) -> str:
    try:
        numbering = src.part.numbering_part.element
        # python-docx's xpath already binds the w: prefix
        abstract = numbering.xpath(f'w:num[@w:numId="{num_id}"]/w:abstractNumId/@w:val')
        fmt = numbering.xpath(f'w:abstractNum[@w:abstractNumId="{abstract[0]}"]/w:lvl[@w:ilvl="0"]/w:numFmt/@w:val')
        return "List Bullet" if fmt[0] == "bullet" else "List Number"
    except (KeyError, NotImplementedError, IndexError):
        return "List Bullet"


_BEFORE_NUMPR = tuple(qn(f"w:{t}") for t in ("pStyle", "keepNext", "keepLines", "pageBreakBefore", "framePr",
                                              "widowControl"))


def _restarted_number_list(dst: Any, names: dict[str, str]) -> str | None:
    """A new numbering instance of the destination's "List Number" list that starts again at 1."""
    try:
        style = dst.styles["List Number"].element
        base = style.xpath("w:pPr/w:numPr/w:numId/@w:val")[0]
        numbering = dst.part.numbering_part.element
        abstract = numbering.xpath(f'w:num[@w:numId="{base}"]/w:abstractNumId/@w:val')[0]
        existing = numbering.xpath("w:num")
        new_id = str(max(int(n.get(qn("w:numId")) or 0) for n in existing) + 1)
    except (KeyError, IndexError, ValueError):
        return None
    num = OxmlElement("w:num")
    num.set(qn("w:numId"), new_id)
    ref = OxmlElement("w:abstractNumId")
    ref.set(qn("w:val"), abstract)
    num.append(ref)
    override = OxmlElement("w:lvlOverride")
    override.set(qn("w:ilvl"), "0")
    start = OxmlElement("w:startOverride")
    start.set(qn("w:val"), "1")
    override.append(start)
    num.append(override)
    existing[-1].addnext(num)
    return new_id


def _clean(
    item: Any, src: Any, dst: Any, style_ids: set[str], names: dict[str, str], restarts: dict[str, str | None]
) -> None:
    for tag in _DROP:
        for element in list(item.iter(qn(tag))):
            element.getparent().remove(element)
    for ref in list(item.iter(qn("w:commentReference"))):
        run = ref.getparent()
        if run.getparent() is not None:
            run.getparent().remove(run)
    for sect in list(item.iter(qn("w:sectPr"))):
        if sect.getparent().tag == qn("w:pPr"):
            sect.getparent().remove(sect)
    for element in item.iter():
        for name in [n for n in element.attrib if n in (f"{_W14}paraId", f"{_W14}textId")]:
            del element.attrib[name]
        for name, rid in list(element.attrib.items()):
            if not name.startswith(_R_NS):
                continue
            rel = src.part.rels[rid]
            if rel.is_external:
                element.set(name, dst.part.relate_to(rel.target_ref, rel.reltype, is_external=True))
            else:
                element.set(name, dst.part.get_or_add_image(io.BytesIO(rel.target_part.blob))[0])
    for tag in ("w:pStyle", "w:rStyle", "w:tblStyle"):
        for element in list(item.iter(qn(tag))):
            if element.get(qn("w:val")) not in style_ids:
                element.getparent().remove(element)
    for p in item.iter(W_P):
        pr = p.find(qn("w:pPr"))
        numbering = pr.find(qn("w:numPr")) if pr is not None else None
        if numbering is None:
            continue
        num_id = numbering.find(qn("w:numId"))
        num_value = num_id.get(qn("w:val")) if num_id is not None else None
        pr.remove(numbering)
        if num_value == "0":  # Word's way of saying "not a list"
            continue
        wanted = _list_style(src, num_value)
        level = numbering.find(qn("w:ilvl"))
        depth = int(level.get(qn("w:val")) or 0) if level is not None and (level.get(qn("w:val")) or "0").isdigit() else 0
        if depth and f"{wanted} {depth + 1}" in names:
            wanted = f"{wanted} {depth + 1}"
        if wanted in names:
            # Word marks list items "List Paragraph"; only the destination's own list style carries a bullet or number.
            for old in pr.findall(qn("w:pStyle")):
                pr.remove(old)
            style = OxmlElement("w:pStyle")
            style.set(qn("w:val"), names[wanted])
            pr.insert(0, style)
            if wanted == "List Number" and num_value is not None:
                # Each carried list starts at 1 instead of continuing the destination's numbering.
                if num_value not in restarts:
                    restarts[num_value] = _restarted_number_list(dst, names)
                if restarts[num_value]:
                    list_pr = OxmlElement("w:numPr")
                    list_id = OxmlElement("w:numId")
                    list_id.set(qn("w:val"), restarts[num_value] or "")
                    list_pr.append(list_id)
                    pr.insert(sum(1 for c in pr if c.tag in _BEFORE_NUMPR), list_pr)


def notice(text: str, color: str | None = None) -> Any:
    p = OxmlElement("w:p")
    run = OxmlElement("w:r")
    properties = OxmlElement("w:rPr")
    properties.append(OxmlElement("w:i"))
    if color:
        tint = OxmlElement("w:color")
        tint.set(qn("w:val"), color)
        properties.append(tint)
    run.append(properties)
    t = OxmlElement("w:t")
    t.text = text
    t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    run.append(t)
    p.append(run)
    return p


def transfer(items: list[Any], src: Any, dst: Any, source_version: str) -> tuple[list[Any], int]:
    """Return independent copies of ``items`` ready for ``dst`` plus the number left behind."""
    style_ids = {s.style_id for s in dst.styles}
    names = {s.name: s.style_id for s in dst.styles}
    next_id = max((int(e.get("id", "0")) for e in dst.element.body.iter(qn("wp:docPr"))
                   if (e.get("id") or "0").isdigit()), default=0) + 1
    clones: list[Any] = []
    restarts: dict[str, str | None] = {}  # source list id -> its restarted copy in the destination
    skipped = 0
    for original in items:
        for item in (copy.deepcopy(o) for o in _unwrap(original)):
            reason = _unsupported_reason(item, src)
            if reason:
                skipped += 1
                clones.append(notice(f"[NOT CARRIED] {reason} — see version {source_version} of this document"))
                continue
            _clean(item, src, dst, style_ids, names, restarts)
            for doc_pr in item.iter(qn("wp:docPr")):
                doc_pr.set("id", str(next_id))
                next_id += 1
            clones.append(item)
    return clones, skipped
