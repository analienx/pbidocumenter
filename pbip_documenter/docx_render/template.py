"""Template loading and header manipulation."""

import copy
import typing
from collections.abc import Iterator
from pathlib import Path

from docx import Document
from docx.enum.table import WD_ALIGN_VERTICAL
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.image.image import Image as DocxImage
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt

from pbip_documenter.config import C

ASSETS = Path(__file__).resolve().parent.parent / "assets"  # what ships inside the package
DEFAULT_LOGO = ASSETS / "default_logo.png"
LOGO_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tif", ".tiff")
_LOGO_BOX = (Inches(1.85), Inches(0.48))  # the largest picture the template's logo cell holds without growing the row
_PLACEHOLDER_HEIGHT = Inches(0.27)  # a placeholder should not dominate the page


def _clear_template_body(doc: typing.Any) -> typing.Any:
    """Remove all body content from the template while preserving headers/footers intact."""
    body = doc.element.body
    for child in list(body):
        tag = child.tag.split("}")[-1] if "}" in child.tag else child.tag
        if tag not in ("sdt", "sectPr"):
            body.remove(child)
    # NOTE: Header/footer drawings are intentionally NOT stripped here.
    # The previous code removed drawings containing "Proprietary" or "Organon"
    # text, which inadvertently stripped the template logo/header image.
    return doc


def _header_tables(doc: typing.Any) -> Iterator[typing.Any]:
    """The first table of every header a page can show: default, first page and even pages.

    A header that inherits from the previous section is skipped rather than asked for its table, because
    python-docx would create an empty definition for it and blank that page's header.
    """
    for sec in doc.sections:
        for header in (sec.header, sec.first_page_header, sec.even_page_header):
            if header is sec.header or not header.is_linked_to_previous:
                if header.tables:
                    yield header.tables[0]


def _unique_cells(row: typing.Any) -> list[typing.Any]:
    """The row's cells, each once: a merged cell is repeated in ``row.cells`` for every column it spans."""
    cells: list[typing.Any] = []
    for cell in row.cells:
        if all(cell._tc is not seen._tc for seen in cells):
            cells.append(cell)
    return cells


def mark_toc_dirty(doc: typing.Any) -> bool:
    """Ask Word to rebuild the template's table of contents when the document is opened.

    The template carries a TOC field with the entries of the template itself. Without this the generated
    document shows those stale entries until somebody presses F9.
    """
    marked = False
    for instruction in doc.element.body.iter(qn("w:instrText")):
        if "TOC" not in (instruction.text or ""):
            continue
        run = instruction.getparent()
        previous = run.getprevious() if run is not None else None
        while previous is not None:
            begin = previous.find(qn("w:fldChar"))
            if begin is not None and begin.get(qn("w:fldCharType")) == "begin":
                begin.set(qn("w:dirty"), "true")
                marked = True
                break
            previous = previous.getprevious()
    return marked


def rebuild_contents(doc: typing.Any) -> None:
    """Fill the template's contents list with this document's own headings, linked to them.

    Word rebuilds the list on opening, page numbers included. LibreOffice, PDF converters and previewers show what is
    stored, which was the template's headings with the template's page numbers. The stored list has no page numbers:
    only a layout engine knows them.
    """
    entries = [p for p in doc.element.body.iter(qn("w:p"))
               if (p.style or "") in ("TOC1", "TOC2", "TOC3") and p.xpath("w:hyperlink/w:r/w:t")]
    if not entries or any(p.xpath("w:r/w:fldChar[@w:fldCharType='end']") for p in entries[1:]):
        return  # no list, or one whose field ends inside an entry: removing that entry would leave the field open
    models = {p.style: p for p in reversed(entries)}
    used = [int(m.get(qn("w:id")) or 0) for m in doc.element.body.iter(qn("w:bookmarkStart"))
            if (m.get(qn("w:id")) or "").isdigit()]
    next_id = max([*used, 16000]) + 1
    fresh: list[typing.Any] = []
    for heading in doc.paragraphs:
        text = " ".join(heading.text.split())
        if heading.style.name not in ("Heading 1", "Heading 2") or not text:
            continue
        name = f"_Toc{900000 + len(fresh)}"
        start, end = OxmlElement("w:bookmarkStart"), OxmlElement("w:bookmarkEnd")
        for mark in (start, end):
            mark.set(qn("w:id"), str(next_id))
        next_id += 1
        start.set(qn("w:name"), name)
        heading._p.insert(1 if heading._p.pPr is not None else 0, start)
        start.addnext(end)

        entry = copy.deepcopy(models.get("TOC" + heading.style.name[-1], entries[0]))
        for name_id in [a for a in entry.attrib if a.endswith(("}paraId", "}textId"))]:
            del entry.attrib[name_id]  # Word wants these unique
        link = entry.find(qn("w:hyperlink"))
        for child in list(entry):
            if child is not link and child.tag != qn("w:pPr"):
                entry.remove(child)
        link.set(qn("w:anchor"), name)
        label = link.xpath("w:r[w:t]")[0]
        for child in list(link):
            if child is not label:
                link.remove(child)
        label.find(qn("w:t")).text = text
        fresh.append(entry)
    if not fresh:
        return
    # The first entry's paragraph also holds the start of the contents field, so only its link is replaced.
    first = entries[0]
    first.replace(first.find(qn("w:hyperlink")), fresh[0].find(qn("w:hyperlink")))
    for old in entries[1:]:
        old.getparent().remove(old)
    for entry in reversed(fresh[1:]):
        first.addnext(entry)


def _set_header_ids(doc: typing.Any, document_id: str, cmdb_id: str) -> None:
    """Fill the template header's "Document ID:" and "CMDB ID:" boxes."""
    values = {"Document ID": document_id, "CMDB ID": cmdb_id}
    for table in _header_tables(doc):
        for row in table.rows:
            cells = _unique_cells(row)
            label = cells[0].text.strip().rstrip(":").strip()
            if label in values and len(cells) > 1:
                p = cells[1].paragraphs[0]
                p.clear()
                p.alignment = WD_ALIGN_PARAGRAPH.LEFT
                run = p.add_run(values[label])
                run.font.name = "Arial"
                run.font.size = Pt(8)


def _logo_placeholder(table: typing.Any) -> typing.Any:
    """The header cell that says "ORG logo", if the template has one."""
    return next((c for row in table.rows for c in _unique_cells(row)
                 if "".join(c.text.split()).casefold() == "orglogo"), None)


def shows_placeholder_logo(template: typing.Any, logo: typing.Any) -> bool:
    """True when the document would carry the invented MyCorp logo because the owner supplied none."""
    if logo or not template or not Path(template).is_file():
        return False
    return any(_logo_placeholder(table) is not None for table in _header_tables(Document(str(template))))


def _set_logo(doc: typing.Any, logo: typing.Any = None) -> None:
    """Put a picture in the header's logo cell: the supplied logo, else the MyCorp placeholder over "ORG logo".

    A template that already carries its own logo (no placeholder text) is left alone unless a logo is supplied.
    """
    for table in _header_tables(doc):
        placeholder = _logo_placeholder(table)
        picture = Path(logo) if logo else (DEFAULT_LOGO if placeholder is not None and DEFAULT_LOGO.is_file()
                                           else None)
        if picture is None:
            continue
        cell = placeholder if placeholder is not None else _unique_cells(table.rows[0])[0]
        size = DocxImage.from_file(str(picture))
        if not size.px_width or not size.px_height:  # a header image of no size would divide by zero
            return
        height = _PLACEHOLDER_HEIGHT if picture is DEFAULT_LOGO else _LOGO_BOX[1]
        width = round(height * size.px_width / size.px_height)
        if width > _LOGO_BOX[0]:
            width, height = _LOGO_BOX[0], round(_LOGO_BOX[0] * size.px_height / size.px_width)
        for extra in cell.paragraphs[1:]:
            extra._p.getparent().remove(extra._p)
        p = cell.paragraphs[0]
        p.clear()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_before = p.paragraph_format.space_after = Pt(0)
        p.paragraph_format.line_spacing = 1.0  # the template's 0.9 spacing would crop a picture
        p.add_run().add_picture(str(picture), width=width, height=height)
        cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        fill = cell._tc.get_or_add_tcPr().find(qn("w:shd"))
        if fill is not None:  # the grey placeholder box: white suits transparent and white-background logos alike
            for name in ("w:themeFill", "w:themeFillShade", "w:themeFillTint"):
                fill.attrib.pop(qn(name), None)
            fill.set(qn("w:fill"), "FFFFFF")


def _update_template_header(
    doc: typing.Any,
    report_name: typing.Any,
    doc_id: typing.Any = "",
    cmdb_id: typing.Any = "",
    version: str = "1.0",
    logo: typing.Any = None,
) -> typing.Any:
    _set_logo(doc, logo)
    for table in _header_tables(doc):
        for row in table.rows:
            for cell in _unique_cells(row):
                for p in cell.paragraphs:
                    # The template prints a fixed "Revision: 1.0" on every page; keep it true to the document.
                    if p.runs and p.text.strip().startswith("Revision:"):
                        p.runs[0].text = f"Revision: {version}"
                        for extra in p.runs[1:]:
                            extra.text = ""
                if "Specification for:" in cell.text or "Specification for" in cell.text:
                    for p in cell.paragraphs:
                        p.clear()
                    p = cell.paragraphs[0]
                    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    p.paragraph_format.space_before = p.paragraph_format.space_after = Pt(2)
                    r = p.add_run("Power BI Solution Design and Configuration Specification for:")
                    r.font.name = "Arial"
                    r.font.size = Pt(8)
                    r.font.bold = True
                    br = OxmlElement("w:br")
                    r._r.addnext(br)
                    r2 = p.add_run(report_name)
                    r2.font.name = "Arial"
                    r2.font.size = Pt(9)
                    r2.font.bold = True
                    r2.font.color.rgb = C.rgb(C.PACIFIC)
