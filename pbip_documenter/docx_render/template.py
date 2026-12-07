"""Template loading and header manipulation."""

import typing

from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.shared import Pt

from pbip_documenter.config import C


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


def _set_header_ids(doc: typing.Any, document_id: str, cmdb_id: str) -> None:
    """Fill the template header's "Document ID:" and "CMDB ID:" boxes (merged cells repeat in ``row.cells``)."""
    values = {"Document ID": document_id, "CMDB ID": cmdb_id}
    for sec in doc.sections:
        if not sec.header.tables:
            continue
        for row in sec.header.tables[0].rows:
            cells: list[typing.Any] = []
            for cell in row.cells:
                if all(cell._tc is not seen._tc for seen in cells):
                    cells.append(cell)
            label = cells[0].text.strip().rstrip(":").strip()
            if label in values and len(cells) > 1:
                p = cells[1].paragraphs[0]
                p.clear()
                p.alignment = WD_ALIGN_PARAGRAPH.LEFT
                run = p.add_run(values[label])
                run.font.name = "Arial"
                run.font.size = Pt(8)
        break


def _update_template_header(
    doc: typing.Any,
    report_name: typing.Any,
    doc_id: typing.Any = "",
    cmdb_id: typing.Any = "",
    version: str = "1.0",
) -> typing.Any:
    for sec in doc.sections:
        hdr = sec.header
        if not hdr.tables:
            continue
        for row in hdr.tables[0].rows:
            for cell in row.cells:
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
        break
