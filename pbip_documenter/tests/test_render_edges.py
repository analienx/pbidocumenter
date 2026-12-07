"""Rendering edge cases found by review: duplicate contents headings and page-break removal."""

from __future__ import annotations

from typing import Any

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

from pbip_documenter.docx_render.navigation import NAVIGATION, bookmark_navigation_targets
from pbip_documenter.docx_render.typography import _is_page_break_paragraph, _remove_unnecessary_breaks


def _with_every_contents_heading() -> Any:
    doc = Document()
    for title, _, _ in NAVIGATION:
        doc.add_heading(title, level=1)
    return doc


def test_a_section_the_owner_added_may_repeat_a_contents_heading() -> None:
    """A carried owner section can be called "4. Handover and support" too; that must not stop generation."""
    doc = _with_every_contents_heading()
    doc.add_heading("4. Handover and support", level=1)
    bookmark_navigation_targets(doc)
    names = [m.get(qn("w:name")) for m in doc.element.body.iter(qn("w:bookmarkStart"))]
    assert sorted(names) == sorted(anchor for _, _, anchor in NAVIGATION)
    first = next(p for p in doc.paragraphs if p.text == "4. Handover and support")
    assert next(first._p.iter(qn("w:bookmarkStart")), None) is not None  # the contents entry points at the first


def test_contents_bookmarks_do_not_reuse_an_id_already_in_the_document() -> None:
    doc = _with_every_contents_heading()
    mark = OxmlElement("w:bookmarkStart")
    mark.set(qn("w:id"), "15003")
    mark.set(qn("w:name"), "_pbipd_purpose_0")
    doc.paragraphs[0]._p.append(mark)
    bookmark_navigation_targets(doc)
    ids = [m.get(qn("w:id")) for m in doc.element.body.iter(qn("w:bookmarkStart"))]
    assert len(ids) == len(set(ids))


def test_a_paragraph_that_holds_text_and_a_page_break_is_kept() -> None:
    """The owner's words can share a paragraph with a break; removing the layout must not remove the words."""
    doc = Document()
    doc.add_heading("Heading", level=1)
    mixed = doc.add_paragraph("Owner wrote this")
    mixed.add_run()._r.append(OxmlElement("w:br"))
    next(mixed.runs[-1]._r.iter(qn("w:br"))).set(qn("w:type"), "page")
    assert not _is_page_break_paragraph(mixed)

    alone = doc.add_paragraph()
    alone.add_run()._r.append(OxmlElement("w:br"))
    next(alone.runs[-1]._r.iter(qn("w:br"))).set(qn("w:type"), "page")
    assert _is_page_break_paragraph(alone)

    _remove_unnecessary_breaks(doc)
    assert "Owner wrote this" in [p.text for p in doc.paragraphs]
