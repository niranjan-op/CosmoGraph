"""Render an ExportDocument to a .docx file (python-docx)."""
from __future__ import annotations

import io
from dataclasses import replace
from typing import cast

from docx import Document
from docx.document import Document as DocxDocument
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.opc.constants import RELATIONSHIP_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.oxml.xmlchemy import BaseOxmlElement
from docx.shared import Cm, Pt, RGBColor
from docx.styles.style import ParagraphStyle
from docx.text.paragraph import Paragraph as DocxParagraph

from src.kc.modules.exports.markdown_model import (
    Block,
    CodeBlock,
    ExportDocument,
    Heading,
    ListBlock,
    Paragraph,
    Quote,
    Rule,
    Run,
    Table,
)

_ACCENT_HEX = "0284C7"
_CLEAN_ACCENT_HEX = "1E3A5F"
_HEADING_RGB = RGBColor(0x0F, 0x17, 0x2A)
_TEXT_RGB = RGBColor(0x1C, 0x1F, 0x26)
_MUTED = RGBColor(0x5B, 0x61, 0x6E)
_CODE_FILL = "F1F3F7"
_HEAD_FILL = "EEF2F8"
_ALT_ROW_FILL = "F8FAFC"
_RULE_HEX = "C8CDD6"
_MONO = "Consolas"
_INDENT_CM = 0.75
_ALIGN = {"left": WD_ALIGN_PARAGRAPH.LEFT, "center": WD_ALIGN_PARAGRAPH.CENTER, "right": WD_ALIGN_PARAGRAPH.RIGHT}


def _add_page_number_fields(p: DocxParagraph) -> None:
    """Append 'Page X of Y' dynamic Word fields to a footer paragraph."""
    p.alignment = WD_ALIGN_PARAGRAPH.RIGHT

    def _run_text(txt: str) -> None:
        r = p.add_run(txt)
        r.font.size = Pt(8.5)
        r.font.color.rgb = _MUTED

    def _field(instr: str) -> None:
        r = p.add_run()
        r.font.size = Pt(8.5)
        r.font.color.rgb = _MUTED
        fld_begin = OxmlElement("w:fldChar")
        fld_begin.set(qn("w:fldCharType"), "begin")
        instr_el = OxmlElement("w:instrText")
        instr_el.set(qn("xml:space"), "preserve")
        instr_el.text = f" {instr} "
        fld_sep = OxmlElement("w:fldChar")
        fld_sep.set(qn("w:fldCharType"), "separate")
        fld_end = OxmlElement("w:fldChar")
        fld_end.set(qn("w:fldCharType"), "end")
        r._r.append(fld_begin)
        r._r.append(instr_el)
        r._r.append(fld_sep)
        r._r.append(fld_end)

    _run_text("Page ")
    _field("PAGE")
    _run_text(" of ")
    _field("NUMPAGES")


def _configure_clean_styles(out: DocxDocument) -> None:
    normal = cast(ParagraphStyle, out.styles["Normal"])
    normal.font.name = "Calibri"
    normal.font.size = Pt(10.5)
    normal.font.color.rgb = _TEXT_RGB
    normal.paragraph_format.line_spacing = 1.15
    normal.paragraph_format.space_after = Pt(5)

    for level, size_pt, before_pt, after_pt in (
        ("Heading 1", 15, 14, 4),
        ("Heading 2", 13, 12, 3),
        ("Heading 3", 11.5, 9, 2),
        ("Heading 4", 10.5, 6, 2),
    ):
        if level in out.styles:
            st = cast(ParagraphStyle, out.styles[level])
            st.font.name = "Calibri"
            st.font.size = Pt(size_pt)
            st.font.bold = True
            st.font.color.rgb = _HEADING_RGB
            st.paragraph_format.space_before = Pt(before_pt)
            st.paragraph_format.space_after = Pt(after_pt)
            st.paragraph_format.keep_with_next = True


def render_docx(doc: ExportDocument) -> bytes:
    out = Document()
    out.core_properties.title = doc.title
    out.core_properties.author = doc.author or ""
    out.core_properties.comments = ""

    section = out.sections[0]
    section.page_width, section.page_height = Cm(21.0), Cm(29.7)
    for side in ("left_margin", "right_margin", "top_margin", "bottom_margin"):
        setattr(section, side, Cm(2.2))

    if doc.branded:
        normal = cast(ParagraphStyle, out.styles["Normal"])
        normal.font.name = "Calibri"
        normal.font.size = Pt(11)
        out.add_heading(doc.title, level=0)
        if doc.meta:
            meta = out.add_paragraph()
            meta_run = meta.add_run(doc.meta)
            meta_run.italic = True
            meta_run.font.size = Pt(9.5)
            meta_run.font.color.rgb = _MUTED
    else:
        _configure_clean_styles(out)
        section.different_first_page_header_footer = True
        hdr_p = section.header.paragraphs[0]
        hdr_run = hdr_p.add_run(doc.title[:90])
        hdr_run.font.size = Pt(8.5)
        hdr_run.font.color.rgb = _MUTED
        _add_page_number_fields(section.footer.paragraphs[0])
        _add_page_number_fields(section.first_page_footer.paragraphs[0])

        title_p = out.add_paragraph()
        title_p.paragraph_format.space_before = Pt(0)
        title_p.paragraph_format.space_after = Pt(4)
        title_p.paragraph_format.keep_with_next = True
        t_run = title_p.add_run(doc.title)
        t_run.bold = True
        t_run.font.size = Pt(20)
        t_run.font.color.rgb = _HEADING_RGB

        if doc.subtitle:
            sub_p = out.add_paragraph()
            sub_p.paragraph_format.space_after = Pt(4)
            sub_p.paragraph_format.keep_with_next = True
            sub_run = sub_p.add_run(doc.subtitle)
            sub_run.italic = True
            sub_run.font.size = Pt(11)
            sub_run.font.color.rgb = _MUTED

        meta_parts: list[str] = []
        if doc.author:
            meta_parts.append(f"Author: {doc.author}")
        if doc.organization:
            meta_parts.append(doc.organization)
        if doc.version:
            meta_parts.append(f"Version {doc.version}" if not doc.version.lower().startswith("v") else doc.version)
        if doc.date_label:
            meta_parts.append(doc.date_label)
        meta_line = "   |   ".join(meta_parts) if meta_parts else doc.meta
        if meta_line:
            meta_p = out.add_paragraph()
            meta_p.paragraph_format.space_after = Pt(8)
            meta_run = meta_p.add_run(meta_line)
            meta_run.font.size = Pt(9.5)
            meta_run.font.color.rgb = _MUTED
        _rule(out, color=_CLEAN_ACCENT_HEX, size="10")

    _blocks(out, doc.blocks, indent=0, quote=False)

    if doc.sources:
        h = out.add_heading(doc.sources_heading or "Sources", level=2)
        h.paragraph_format.keep_with_next = True
        for idx, src in enumerate(doc.sources, start=1):
            p = out.add_paragraph()
            p.paragraph_format.space_after = Pt(2)
            p.add_run(f"[{idx}] ").bold = True
            if src.url:
                _add_hyperlink(p, src.url, src.label)
            else:
                p.add_run(src.label)
            if src.detail:
                detail = p.add_run(f" — {src.detail}")
                detail.font.color.rgb = _MUTED

    buf = io.BytesIO()
    out.save(buf)
    return buf.getvalue()


def _blocks(out: DocxDocument, blocks: list[Block], *, indent: int, quote: bool) -> None:
    for block in blocks:
        if isinstance(block, Heading):
            h = out.add_heading(level=min(max(block.level, 1), 4))
            h.paragraph_format.keep_with_next = True
            _runs(h, block.runs)
        elif isinstance(block, Paragraph):
            p = out.add_paragraph(style="Quote" if quote else None)
            _indent(p, indent)
            _runs(p, block.runs)
        elif isinstance(block, CodeBlock):
            _code(out, block, indent)
        elif isinstance(block, Quote):
            _blocks(out, block.blocks, indent=indent, quote=True)
        elif isinstance(block, ListBlock):
            _list(out, block, indent=indent, quote=quote)
        elif isinstance(block, Table):
            _table(out, block)
        elif isinstance(block, Rule):
            _rule(out)


def _list(out: DocxDocument, block: ListBlock, *, indent: int, quote: bool) -> None:
    for number, item in enumerate(block.items, start=block.start):
        marker = f"{number}." if block.ordered else "•"
        first, rest = (item[0], item[1:]) if item and isinstance(item[0], Paragraph) else (None, item)
        p = out.add_paragraph(style="Quote" if quote else None)
        fmt = p.paragraph_format
        fmt.left_indent = Cm(_INDENT_CM * (indent + 1))
        fmt.first_line_indent = Cm(-0.5)
        fmt.space_after = Pt(2)
        p.add_run(f"{marker} ")
        if first is not None:
            _runs(p, first.runs)
        _blocks(out, rest, indent=indent + 1, quote=quote)


def _runs(p: DocxParagraph, runs: list[Run]) -> None:
    for r in runs:
        if r.link:
            _add_hyperlink(p, r.link, r.text)
            continue
        run = p.add_run(r.text)
        if r.bold:
            run.bold = True
        if r.italic:
            run.italic = True
        if r.strike:
            run.font.strike = True
        if r.code:
            run.font.name = _MONO
            run.font.size = Pt(9.5)
            # rPr children are order-sensitive; shading goes after font/size, so append last.
            run._r.get_or_add_rPr().append(_shading(_CODE_FILL))


def _code(out: DocxDocument, block: CodeBlock, indent: int) -> None:
    p = out.add_paragraph()
    # pPr children are order-sensitive: add shading before python-docx inserts spacing/indent.
    p._p.get_or_add_pPr().append(_shading(_CODE_FILL))
    _indent(p, indent)
    p.paragraph_format.space_before = Pt(4)
    p.paragraph_format.space_after = Pt(6)
    run = p.add_run(block.text or " ")
    run.font.name = _MONO
    run.font.size = Pt(9)


def _table(out: DocxDocument, block: Table) -> None:
    cols = block.column_count
    if cols == 0:
        return
    table = out.add_table(rows=0, cols=cols)
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.LEFT
    rows = ([block.header] if block.header else []) + block.rows
    for row_idx, row in enumerate(rows):
        is_header = bool(block.header) and row_idx == 0
        docx_row = table.add_row()
        tr_pr = docx_row._tr.get_or_add_trPr()
        tr_pr.append(OxmlElement("w:cantSplit"))
        if is_header:
            tr_pr.append(OxmlElement("w:tblHeader"))
        for col_idx, cell in enumerate(docx_row.cells):
            runs = row[col_idx] if col_idx < len(row) else []
            p = cell.paragraphs[0]
            p.paragraph_format.space_before = Pt(2)
            p.paragraph_format.space_after = Pt(2)
            align = block.aligns[col_idx] if col_idx < len(block.aligns) else "left"
            p.alignment = _ALIGN.get(align, WD_ALIGN_PARAGRAPH.LEFT)
            _runs(p, [replace(r, bold=True) for r in runs] if is_header else runs)
            if is_header:
                cell._tc.get_or_add_tcPr().append(_shading(_HEAD_FILL))
            elif row_idx % 2 == 0:
                cell._tc.get_or_add_tcPr().append(_shading(_ALT_ROW_FILL))
    out.add_paragraph()


def _rule(out: DocxDocument, *, color: str = _RULE_HEX, size: str = "6") -> None:
    p = out.add_paragraph()
    border = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    for key, val in (("w:val", "single"), ("w:sz", size), ("w:space", "1"), ("w:color", color)):
        bottom.set(qn(key), val)
    border.append(bottom)
    p._p.get_or_add_pPr().append(border)


def _indent(p: DocxParagraph, indent: int) -> None:
    if indent:
        p.paragraph_format.left_indent = Cm(_INDENT_CM * indent)


def _shading(fill: str) -> BaseOxmlElement:
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    return shd


def _add_hyperlink(p: DocxParagraph, url: str, text: str) -> None:
    rel_id = p.part.relate_to(url, RELATIONSHIP_TYPE.HYPERLINK, is_external=True)
    link = OxmlElement("w:hyperlink")
    link.set(qn("r:id"), rel_id)
    run = OxmlElement("w:r")
    props = OxmlElement("w:rPr")
    color = OxmlElement("w:color")
    color.set(qn("w:val"), _ACCENT_HEX)
    underline = OxmlElement("w:u")
    underline.set(qn("w:val"), "single")
    props.append(color)
    props.append(underline)
    run.append(props)
    node = OxmlElement("w:t")
    node.set(qn("xml:space"), "preserve")
    node.text = text
    run.append(node)
    link.append(run)
    p._p.append(link)
