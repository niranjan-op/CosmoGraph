"""Render an ExportDocument to PDF (fpdf2).

fpdf2's built-in fonts are Latin-1 only, while model output routinely contains curly quotes,
dashes, arrows and non-English text. A Unicode TTF family is used when one is found
(`EXPORT_PDF_FONT_DIR` with DejaVu files, system DejaVu on Linux, Arial/Consolas on Windows,
Arial on macOS); otherwise text is transliterated to Latin-1 for the core fonts.
"""
from __future__ import annotations

import logging
import os
from functools import lru_cache
from pathlib import Path

from fpdf import FPDF
from fpdf.enums import XPos, YPos
from fpdf.errors import FPDFException
from fpdf.fonts import FontFace

from src.kc.core.config import settings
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
    runs_text,
)

logger = logging.getLogger(__name__)

_TEXT = (28, 31, 38)
_HEADING = (15, 23, 42)
_MUTED = (91, 97, 110)
_ACCENT = (2, 132, 199)
_CLEAN_ACCENT = (30, 58, 95)
_CODE_BG = (241, 243, 247)
_HEAD_BG = (238, 242, 248)
_ALT_ROW_BG = (248, 250, 252)
_RULE = (200, 205, 214)

_BODY_SIZE = 10.5
_LINE_H = 5.6
_INDENT_MM = 6.0
_HEADING_SIZES = {1: 16.5, 2: 14.0, 3: 12.0, 4: 11.0, 5: 10.5, 6: 10.5}

_LATIN1_MAP = str.maketrans(
    {
        "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-",
        "\u2026": "...", "\u2022": "-", "\u2192": "->", "\u2190": "<-", "\u2194": "<->",
        "\u21d2": "=>", "\u2264": "<=", "\u2265": ">=", "\u2260": "!=", "\u2713": "v",
        "\u2714": "v", "\u2717": "x", "\u00a0": " ", "\u2009": " ", "\u200b": "",
    }
)

# (regular, bold, italic, bold-italic, mono) file names, tried per directory.
_FAMILIES: list[tuple[str, str, str, str, str]] = [
    ("DejaVuSans.ttf", "DejaVuSans-Bold.ttf", "DejaVuSans-Oblique.ttf", "DejaVuSans-BoldOblique.ttf", "DejaVuSansMono.ttf"),
    ("arial.ttf", "arialbd.ttf", "ariali.ttf", "arialbi.ttf", "consola.ttf"),
    ("Arial.ttf", "Arial Bold.ttf", "Arial Italic.ttf", "Arial Bold Italic.ttf", "Courier New.ttf"),
]


def _font_dirs() -> list[Path]:
    dirs = [
        Path("/usr/share/fonts/truetype/dejavu"),
        Path("/usr/share/fonts/dejavu"),
        Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts",
        Path("/System/Library/Fonts/Supplemental"),
    ]
    if settings.export_pdf_font_dir:
        dirs.insert(0, Path(settings.export_pdf_font_dir))
    return dirs


@lru_cache(maxsize=1)
def _unicode_font_files() -> tuple[Path, ...] | None:
    for directory in _font_dirs():
        for family in _FAMILIES:
            paths = tuple(directory / name for name in family)
            if all(p.is_file() for p in paths):
                return paths
    logger.warning("No Unicode TTF fonts found for PDF export; falling back to Latin-1 core fonts")
    return None


class _KcPdf(FPDF):
    body_family = "helvetica"
    branded = True
    running_title = ""

    def header(self) -> None:
        if self.branded or self.page_no() <= 1 or not self.running_title:
            return
        self.set_y(10)
        self.set_font(self.body_family, "", 8)
        self.set_text_color(*_MUTED)
        self.cell(0, 4, self.running_title[:90], align="L")
        y = 15.2
        self.set_draw_color(*_RULE)
        self.set_line_width(0.2)
        self.line(self.l_margin, y, self.w - self.r_margin, y)
        self.set_y(18)

    def footer(self) -> None:
        self.set_y(-12)
        self.set_font(self.body_family, "", 8)
        self.set_text_color(*_MUTED)
        if self.branded:
            self.cell(0, 5, f"CosmoGraph   {self.page_no()}", align="R")
        else:
            self.cell(0, 5, f"Page {self.page_no()} of {{nb}}", align="R")


class _PdfRenderer:
    def __init__(self, *, branded: bool = True) -> None:
        pdf = _KcPdf(format="A4", unit="mm")
        pdf.branded = branded
        pdf.set_margins(20, 18, 20)
        pdf.set_auto_page_break(True, margin=18)
        pdf.alias_nb_pages()
        fonts = _unicode_font_files()
        if fonts:
            for style, path in zip(("", "B", "I", "BI"), fonts[:4], strict=True):
                pdf.add_font("KcBody", style, str(path))
            pdf.add_font("KcMono", "", str(fonts[4]))
            self.body, self.mono, self.unicode = "KcBody", "KcMono", True
        else:
            self.body, self.mono, self.unicode = "helvetica", "courier", False
        pdf.body_family = self.body
        if branded:
            pdf.set_title("CosmoGraph answer")
        else:
            pdf.set_creator("")
        pdf.add_page()
        self.pdf = pdf
        self.branded = branded
        self.base_left = pdf.l_margin

    # --- helpers -------------------------------------------------------------------------
    def t(self, text: str) -> str:
        if self.unicode:
            return text
        return text.translate(_LATIN1_MAP).encode("latin-1", "replace").decode("latin-1")

    def _left(self, indent: float) -> None:
        self.pdf.set_left_margin(self.base_left + indent)
        self.pdf.set_x(self.pdf.l_margin)

    def _runs(self, runs: list[Run], *, size: float = _BODY_SIZE, line_h: float = _LINE_H,
              bold: bool = False, italic: bool = False, color: tuple[int, int, int] = _TEXT) -> None:
        pdf = self.pdf
        for r in runs:
            if not r.text:
                continue
            if r.code:
                pdf.set_font(self.mono, "", size - 1.2)
                pdf.set_text_color(*_TEXT)
            else:
                style = ("B" if (r.bold or bold) else "") + ("I" if (r.italic or italic) else "")
                pdf.set_font(self.body, style + ("U" if r.link else ""), size)
                pdf.set_text_color(*(_ACCENT if r.link else color))
            pdf.write(line_h, self.t(r.text), link=r.link or "")

    # --- document ------------------------------------------------------------------------
    def header_block(self, doc: ExportDocument) -> None:
        pdf = self.pdf
        accent = _ACCENT if doc.branded else _CLEAN_ACCENT
        pdf.set_font(self.body, "B", 18 if doc.branded else 20)
        pdf.set_text_color(*(_TEXT if doc.branded else _HEADING))
        pdf.multi_cell(0, 8.6, self.t(doc.title), new_x=XPos.LMARGIN, new_y=YPos.NEXT)

        if not doc.branded and doc.subtitle:
            pdf.ln(1.2)
            pdf.set_font(self.body, "I", 11)
            pdf.set_text_color(*_MUTED)
            pdf.multi_cell(0, 5.2, self.t(doc.subtitle), new_x=XPos.LMARGIN, new_y=YPos.NEXT)

        meta_parts: list[str] = []
        if not doc.branded:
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
            pdf.ln(1.8)
            pdf.set_font(self.body, "", 9)
            pdf.set_text_color(*_MUTED)
            pdf.multi_cell(0, 4.6, self.t(meta_line), new_x=XPos.LMARGIN, new_y=YPos.NEXT)

        pdf.ln(2.8)
        y = pdf.get_y()
        if doc.branded:
            pdf.set_draw_color(*accent)
            pdf.set_line_width(0.6)
            pdf.line(pdf.l_margin, y, pdf.l_margin + 24, y)
        else:
            pdf.set_draw_color(*_RULE)
            pdf.set_line_width(0.25)
            pdf.line(pdf.l_margin, y, pdf.w - pdf.r_margin, y)
            pdf.set_draw_color(*accent)
            pdf.set_line_width(0.8)
            pdf.line(pdf.l_margin, y, pdf.l_margin + 32, y)
        pdf.ln(6.5)

    def blocks(self, blocks: list[Block], indent: float = 0.0, quote: bool = False) -> None:
        for block in blocks:
            if isinstance(block, Heading):
                self.heading(block, indent)
            elif isinstance(block, Paragraph):
                self.paragraph(block.runs, indent, quote)
            elif isinstance(block, CodeBlock):
                self.code(block, indent)
            elif isinstance(block, Quote):
                self.quote(block, indent)
            elif isinstance(block, ListBlock):
                self.list_block(block, indent, quote)
            elif isinstance(block, Table):
                self.table(block, indent)
            elif isinstance(block, Rule):
                self.rule()
        self._left(0)

    def heading(self, block: Heading, indent: float) -> None:
        size = _HEADING_SIZES.get(block.level, _BODY_SIZE)
        # Keep headings with the content below them instead of orphaning near the page bottom.
        remaining = self.pdf.h - self.pdf.b_margin - self.pdf.get_y()
        if remaining < (28 if block.level <= 2 else 22):
            self.pdf.add_page()
        self.pdf.ln(4.2 if block.level <= 2 else 2.4)
        self._left(indent)
        color = _TEXT if self.branded else _HEADING
        self._runs(block.runs, size=size, line_h=size * 0.5, bold=True, color=color)
        self.pdf.ln(size * 0.5 + 2.2)

    def paragraph(self, runs: list[Run], indent: float, quote: bool = False) -> None:
        self._left(indent)
        self._runs(runs, italic=quote, color=_MUTED if quote else _TEXT)
        self.pdf.ln(_LINE_H + 2.2)

    def list_block(self, block: ListBlock, indent: float, quote: bool) -> None:
        pdf = self.pdf
        item_indent = indent + _INDENT_MM
        for number, item in enumerate(block.items, start=block.start):
            marker = f"{number}." if block.ordered else ("\u2022" if self.unicode else "-")
            first, rest = (item[0], item[1:]) if item and isinstance(item[0], Paragraph) else (None, item)
            self._left(item_indent)
            pdf.set_x(pdf.l_margin - _INDENT_MM)
            pdf.set_font(self.body, "", _BODY_SIZE)
            pdf.set_text_color(*_MUTED)
            pdf.cell(_INDENT_MM, _LINE_H, marker)
            if first is not None:
                self._runs(first.runs, italic=quote, color=_MUTED if quote else _TEXT)
            pdf.ln(_LINE_H + 1.2)
            if rest:
                self.blocks(rest, item_indent, quote)
        pdf.ln(1.2)

    def code(self, block: CodeBlock, indent: float) -> None:
        pdf = self.pdf
        self._left(indent)
        pdf.set_font(self.mono, "", 8.6)
        pdf.set_text_color(*_TEXT)
        pdf.set_fill_color(*_CODE_BG)
        pdf.ln(0.8)
        pdf.multi_cell(0, 4.3, self.t(block.text) or " ", fill=True, padding=(2, 3),
                       new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.ln(3)

    def quote(self, block: Quote, indent: float) -> None:
        pdf = self.pdf
        start_y, start_page = pdf.get_y(), pdf.page
        self.blocks(block.blocks, indent + 5, quote=True)
        end_y = pdf.get_y() - 2.2
        if pdf.page == start_page and end_y > start_y:
            x = self.base_left + indent + 1.2
            pdf.set_draw_color(*_ACCENT)
            pdf.set_line_width(0.5)
            pdf.line(x, start_y, x, end_y)

    def table(self, block: Table, indent: float) -> None:
        cols = block.column_count
        if cols == 0:
            return
        pdf = self.pdf
        rows = ([block.header] if block.header else []) + block.rows
        aligns = tuple((block.aligns[i] if i < len(block.aligns) else "left").upper() for i in range(cols))
        self._left(indent)
        pdf.set_font(self.body, "", 9)
        pdf.set_text_color(*_TEXT)
        pdf.set_draw_color(*_RULE)
        pdf.set_line_width(0.2)
        try:
            with pdf.table(
                text_align=aligns,
                line_height=4.8,
                first_row_as_headings=bool(block.header),
                headings_style=FontFace(emphasis="BOLD", color=_HEADING, fill_color=_HEAD_BG),
                cell_fill_color=_ALT_ROW_BG,
                cell_fill_mode="ROWS",
                borders_layout="HORIZONTAL_LINES",
                padding=1.6,
            ) as pdf_table:
                for row in rows:
                    pdf_row = pdf_table.row()
                    for i in range(cols):
                        pdf_row.cell(self.t(runs_text(row[i]) if i < len(row) else ""))
        except FPDFException as exc:
            # Very wide tables can leave columns too narrow for a single glyph; keep the data.
            logger.info("PDF table fell back to text rows: %s", exc)
            for row in rows:
                self.paragraph([Run("  |  ".join(runs_text(c) for c in row))], indent)
        pdf.ln(3)

    def rule(self) -> None:
        pdf = self.pdf
        pdf.ln(1.5)
        y = pdf.get_y()
        pdf.set_draw_color(*_RULE)
        pdf.set_line_width(0.3)
        pdf.line(self.base_left, y, pdf.w - pdf.r_margin, y)
        pdf.ln(4)

    def sources(self, doc: ExportDocument) -> None:
        if not doc.sources:
            return
        self.heading(Heading(2, [Run(doc.sources_heading or "Sources")]), 0)
        for idx, src in enumerate(doc.sources, start=1):
            self._left(0)
            runs = [Run(f"[{idx}] ", bold=True), Run(src.label, link=src.url)]
            if src.detail:
                runs.append(Run(f" — {src.detail}"))
            self._runs(runs, size=9.5, line_h=5)
            self.pdf.ln(6)


def render_pdf(doc: ExportDocument) -> bytes:
    renderer = _PdfRenderer(branded=doc.branded)
    renderer.pdf.running_title = renderer.t(doc.title)
    renderer.pdf.set_title(renderer.t(doc.title))
    if doc.author:
        renderer.pdf.set_author(renderer.t(doc.author))
    renderer.header_block(doc)
    renderer.blocks(doc.blocks)
    renderer.sources(doc)
    return bytes(renderer.pdf.output())
