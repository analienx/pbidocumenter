"""Table and card widgets for the Word document."""

import typing
from urllib.parse import urlsplit

import docx
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.opc.constants import RELATIONSHIP_TYPE
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Pt
from docx.text.paragraph import Paragraph

from pbip_documenter.config import BEAUTIFY, CW, FONT, FONT_CODE, C
from pbip_documenter.docx_render.styles import (
    _margins,
    _set_borders,
    _set_table_borders,
    _set_w,
    _shading,
)
from pbip_documenter.docx_render.typography import _run, h4

# Mutable counters (module-level state)
_OBS_CARD_COUNTER: list[typing.Any] = [0]


def doc_control_table(doc: typing.Any, pairs: typing.Any) -> typing.Any:
    t = doc.add_table(rows=len(pairs), cols=2)
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    _set_table_borders(t)
    for i, (k, v) in enumerate(pairs):
        c0, c1 = t.rows[i].cells
        _form_row(c0, c1, k)
        _form_value(c1.paragraphs[0], v)
    return t


def _form_row(label: typing.Any, value: typing.Any, text: typing.Any) -> None:
    """One row of a two-column form: a shaded label, and an even space around both."""
    _shading(label, C.HEAD)
    _set_w(label, 3000)
    _set_w(value, CW - 3000)
    for cell in (label, value):
        _margins(cell, 70, 70, 100, 80)
        cell.paragraphs[0].paragraph_format.space_before = cell.paragraphs[0].paragraph_format.space_after = Pt(0)
        cell.paragraphs[0].paragraph_format.line_spacing = 1.0
    _run(label.paragraphs[0], str(text), size=9, bold=True, color=C.CHARCOAL)


def _form_value(paragraph: typing.Any, value: typing.Any) -> None:
    text = str(value or "")
    if text.startswith(("[To be confirmed]", "[Enter")):  # what the owner still has to fill in
        _run(paragraph, text, size=9, bold=True, color=C.RUBINE, italic=True)
    else:
        _run(paragraph, text, size=9, color=C.CHARCOAL)


def kpi_strip(doc: typing.Any, metrics: typing.Any) -> typing.Any:
    n = len(metrics)
    w = CW // n
    t = doc.add_table(rows=1, cols=n)
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, m in enumerate(metrics):
        cell = t.rows[0].cells[i]
        _set_w(cell, w)
        _margins(cell, 90, 90, 80, 80)
        _set_borders(cell, top=("single", 12, C.PACIFIC), bottom=("single", 4, C.LINE))
        p1 = cell.paragraphs[0]
        p2 = cell.add_paragraph()
        for p in (p1, p2):
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.space_before = p.paragraph_format.space_after = Pt(0)
        _run(p1, m["value"], size=17, bold=True, color=C.PACIFIC)
        _run(p2, m["label"], size=8, color=C.MUTED)
    return t


def _add_hyperlink(
    paragraph: typing.Any,
    text: typing.Any,
    url: typing.Any,
    size: typing.Any = 9,
    bold: typing.Any = False,
    color: typing.Any = C.CHARCOAL,
) -> typing.Any:
    """Add a clickable hyperlink to a paragraph (safe http/https/mailto URLs only).

    Returns the hyperlink element, or the plain run when the URL scheme is unsafe.
    """
    scheme = urlsplit(str(url or "").strip()).scheme.lower()
    if scheme not in {"http", "https", "mailto"}:
        return _run(paragraph, str(text or ""), size=size, bold=bold, color=color)

    # Create the hyperlink element
    part = paragraph.part
    r_id = part.relate_to(url, RELATIONSHIP_TYPE.HYPERLINK, is_external=True)

    # Create the w:hyperlink element
    hyperlink = OxmlElement("w:hyperlink")
    hyperlink.set(docx.oxml.ns.qn("r:id"), r_id)

    # Create the w:r element
    run_element = OxmlElement("w:r")

    # Create the rPr element (run properties)
    rPr = OxmlElement("w:rPr")

    # Add color
    color_elem = OxmlElement("w:color")
    color_elem.set(docx.oxml.ns.qn("w:val"), color)
    rPr.append(color_elem)

    # Add underline style for hyperlinks
    u_elem = OxmlElement("w:u")
    u_elem.set(docx.oxml.ns.qn("w:val"), "single")
    rPr.append(u_elem)

    # Add font size
    sz_elem = OxmlElement("w:sz")
    sz_elem.set(docx.oxml.ns.qn("w:val"), str(size * 2))  # size in half-points
    rPr.append(sz_elem)

    # Add bold if needed
    if bold:
        b_elem = OxmlElement("w:b")
        rPr.append(b_elem)

    run_element.append(rPr)

    # Add the text content
    t_elem = OxmlElement("w:t")
    t_elem.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    t_elem.text = text
    run_element.append(t_elem)

    hyperlink.append(run_element)
    paragraph._p.append(hyperlink)

    return hyperlink


def prop_table(doc: typing.Any, pairs: typing.Any) -> typing.Any:
    """Build a property table with optional hyperlinks.

    Each value in pairs can be:
    - A string: rendered as plain text
    - A tuple (link_text, url): rendered as a clickable hyperlink
    - A list of strings/tuples: each on a new line
    """

    t = doc.add_table(rows=len(pairs), cols=2)
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    _set_table_borders(t)
    for i, (k, v) in enumerate(pairs):
        c0, c1 = t.rows[i].cells
        _form_row(c0, c1, k)

        # Handle value - could be string, tuple (text, url), or list of either
        cell_paragraph = c1.paragraphs[0]
        cell_paragraph.clear()  # Clear default paragraph

        values = v if isinstance(v, list) else [v]

        for idx, val in enumerate(values):
            if idx > 0:
                # Add line break between items
                cell_paragraph.add_run().add_break()

            if isinstance(val, tuple) and len(val) == 2:
                # It's a hyperlink tuple: (text, url)
                link_text, url = val
                _add_hyperlink(cell_paragraph, link_text, url, size=9, color=C.PACIFIC)
            else:
                # Plain text
                _form_value(cell_paragraph, val)
    return t


def obs_card(doc: typing.Any, title: typing.Any, detail: typing.Any, accent: typing.Any = None) -> typing.Any:
    accent = accent or C.RUBINE
    if BEAUTIFY:
        _OBS_CARD_COUNTER[0] += 1
        BADGE_W = 520
        CONTENT_W = CW - BADGE_W
        t = doc.add_table(rows=1, cols=2)
        t.alignment = WD_TABLE_ALIGNMENT.CENTER
        tpr = t._tbl.tblPr if t._tbl.tblPr is not None else parse_xml(f"<w:tblPr {nsdecls('w')}/>")
        for old in [tpr.find(qn(x)) for x in ("w:tblW", "w:tblBorders")]:
            if old is not None:
                tpr.remove(old)
        tpr.append(parse_xml(f'<w:tblW {nsdecls("w")} w:w="{CW}" w:type="dxa"/>'))
        cb, cc = t.rows[0].cells
        _set_w(cb, BADGE_W)
        _shading(cb, accent)
        _margins(cb, 80, 80, 30, 30)
        _set_borders(cb, bottom=("single", 4, accent))
        pb = cb.paragraphs[0]
        pb.alignment = WD_ALIGN_PARAGRAPH.CENTER
        pb.paragraph_format.space_before = pb.paragraph_format.space_after = Pt(0)
        r = pb.add_run(str(_OBS_CARD_COUNTER[0]))
        r.font.name = FONT
        r.font.size = Pt(10)
        r.font.bold = True
        r.font.color.rgb = C.rgb(C.CHARCOAL if accent == C.MARIGOLD else C.WHITE)  # white on yellow is unreadable
        _set_w(cc, CONTENT_W)
        _shading(cc, C.SUBTLE)
        _margins(cc, 70, 70, 160, 120)
        _set_borders(cc, left=("single", 18, accent), bottom=("single", 4, C.BORDER))
        pt = cc.paragraphs[0]
        pt.paragraph_format.space_before = Pt(0)
        pt.paragraph_format.space_after = Pt(3)
        rt = pt.add_run(title)
        rt.font.name = FONT
        rt.font.size = Pt(9)
        rt.font.bold = True
        rt.font.color.rgb = C.rgb(C.CHARCOAL)
        pd = cc.add_paragraph()
        pd.paragraph_format.space_before = pd.paragraph_format.space_after = Pt(0)
        rd = pd.add_run(detail)
        rd.font.name = FONT
        rd.font.size = Pt(8.5)
        rd.font.color.rgb = C.rgb(C.DGRAY)
        return t
    # plain style
    t = doc.add_table(rows=1, cols=1)
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    tpr = t._tbl.tblPr if t._tbl.tblPr is not None else parse_xml(f"<w:tblPr {nsdecls('w')}/>")
    old_w = tpr.find(qn("w:tblW"))
    if old_w is not None:
        tpr.remove(old_w)
    tpr.append(parse_xml(f'<w:tblW {nsdecls("w")} w:w="{CW}" w:type="dxa"/>'))
    cell = t.rows[0].cells[0]
    _shading(cell, C.CARD_BG)
    _margins(cell, 80, 80, 200, 140)
    _set_borders(cell, left=("single", 36, accent), bottom=("single", 4, C.BLIGHT))
    p = cell.paragraphs[0]
    p.paragraph_format.space_after = Pt(3)
    _run(p, title, size=9, bold=True, color=C.CHARCOAL)
    p2 = cell.add_paragraph()
    p2.paragraph_format.space_before = Pt(0)
    _run(p2, detail, size=9, color=C.DGRAY)
    return t


def data_table(
    doc: typing.Any,
    headers: typing.Any,
    rows: typing.Any,
    widths: typing.Any = None,
    compact: typing.Any = False,
    repeat_header: typing.Any = False,
    title: typing.Any = None,
) -> typing.Any:
    if title:
        tp = doc.add_paragraph()
        tp.paragraph_format.space_before = Pt(0)
        tp.paragraph_format.space_after = Pt(2)
        tp.paragraph_format.keep_with_next = True
        tr = tp.add_run(title)
        tr.font.name = FONT
        tr.font.size = Pt(7.5)
        tr.font.italic = True
        tr.font.color.rgb = C.rgb(C.DGRAY)
    ws = widths or [CW // len(headers)] * len(headers)
    t = doc.add_table(rows=1 + len(rows), cols=len(headers))
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    _set_table_borders(t)
    htb = 20 if compact else 50
    rtb = 24 if compact else 40
    plr = 40 if compact else 70
    fsz = (7 if BEAUTIFY else 8) if compact else 9
    hr = t.rows[0]
    if repeat_header:
        trPr = hr._tr.get_or_add_trPr()
        trPr.append(OxmlElement("w:tblHeader"))
    for i, hdr in enumerate(headers):
        c = hr.cells[i]
        _shading(c, C.HEAD)
        _set_borders(c, bottom=("single", 8, C.PACIFIC))
        _set_w(c, ws[i])
        _margins(c, htb, htb, plr, plr)
        p = c.paragraphs[0]
        p.paragraph_format.space_before = p.paragraph_format.space_after = Pt(0)
        p.paragraph_format.line_spacing = 1.0
        p.paragraph_format.keep_with_next = True  # never a heading row alone at the foot of a page
        _run(p, hdr, size=fsz, bold=True, color=C.PACIFIC)
    # Asking the table for each cell anew is slow.
    for ri, (table_row, row) in enumerate(zip(list(t.rows)[1:], rows, strict=True)):
        lines = max((sum(1 + len(line) * 90 // width for line in str(val or "").split("\n"))
                     for val, width in zip(row, ws, strict=False)), default=0)
        if lines < 40:  # a row stays on one page, unless it could be longer than a page: Word may cut that off
            table_row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        for ci, (c, val) in enumerate(zip(table_row.cells, row, strict=False)):
            _set_w(c, ws[ci])
            _margins(c, rtb, rtb, plr, plr)
            p = c.paragraphs[0]
            p.paragraph_format.space_before = p.paragraph_format.space_after = Pt(0)
            p.paragraph_format.line_spacing = 1.0
            if ri < len(rows) - 1 and ri in (0, len(rows) - 2):  # neither end of a table is alone on a page
                p.paragraph_format.keep_with_next = True
            if val:
                _run(p, str(val), size=fsz, color=C.CHARCOAL)
            else:  # an empty cell has the height of its paragraph mark, which is larger than the text
                p._p.get_or_add_pPr().append(
                    parse_xml(f'<w:rPr {nsdecls("w")}><w:sz w:val="{int(fsz * 2)}"/></w:rPr>'))
    return t


def code_block(doc: typing.Any, code: typing.Any, label: typing.Any = None) -> typing.Any:
    if label:
        h4(doc, label)
    p = None
    lines = code.strip().split("\n")
    for i, line in enumerate(lines):
        if p is None:
            p = doc.add_paragraph()
        else:  # add_paragraph() searches the whole document for its end, which is slow for thousands of lines
            following: typing.Any = OxmlElement("w:p")
            p._p.addnext(following)
            p = Paragraph(following, p._parent)
        pPr = p._p.get_or_add_pPr()
        pPr.append(
            parse_xml(
                f'<w:pBdr {nsdecls("w")}><w:left w:val="single" w:sz="16" w:space="4" w:color="{C.BORDER}"/></w:pBdr>'
            )
        )
        pPr.append(parse_xml(f'<w:shd {nsdecls("w")} w:fill="{C.LGRAY}" w:val="clear"/>'))
        _run(p, line, font=FONT_CODE, size=8, color=C.CHARCOAL)
        if i < min(3, len(lines) - 1):  # the heading and the first lines stay together
            p.paragraph_format.keep_with_next = True
        p.paragraph_format.space_after = p.paragraph_format.space_before = Pt(0)
