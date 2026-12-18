"""Shared intermediate representation and table/text utilities for all document parsers."""
from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any


def safe_text(value: Any) -> str:
    if value is None:
        return ""
    try:
        if isinstance(value, float) and math.isnan(value):
            return ""
    except (TypeError, ValueError):
        pass
    return str(value).strip()


def make_chunk_id(doc_uuid: str, heading_path: str, text_hash: str, occurrence: int = 0) -> str:
    seed = f"{doc_uuid}||{heading_path}||{text_hash}||{occurrence}"
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:32]


def format_markdown_table(columns: list[str], rows: list[list[str]]) -> str:
    """Format columns + rows into a clean GFM Markdown table."""
    if not columns and not rows:
        return ""
    col_count = max(len(columns), max((len(r) for r in rows), default=0))
    if col_count == 0:
        return ""

    norm_cols = [safe_text(columns[i]).replace("|", "\\|").replace("\n", " ") if i < len(columns) else "" for i in range(col_count)]
    header_line = "| " + " | ".join(norm_cols) + " |"
    sep_line = "| " + " | ".join(["---"] * col_count) + " |"
    md_rows: list[str] = []
    for row in rows:
        norm_row = [
            safe_text(row[i]).replace("|", "\\|").replace("\n", " ") if i < len(row) else ""
            for i in range(col_count)
        ]
        if any(cell for cell in norm_row):
            md_rows.append("| " + " | ".join(norm_row) + " |")
    return "\n".join([header_line, sep_line, *md_rows])


_MD_TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$")


def _split_md_row(line: str) -> list[str]:
    stripped = line.strip()
    stripped = stripped.removeprefix("|")
    if stripped.endswith("|") and not stripped.endswith("\\|"):
        stripped = stripped[:-1]
    # Split only on unescaped pipes so `\|` inside a cell stays in the same column.
    cells = re.split(r"(?<!\\)\|", stripped)
    return [cell.strip().replace("\\|", "|") for cell in cells]


def parse_markdown_table_block(lines: list[str]) -> tuple[list[str], list[list[str]]] | None:
    """Parse a contiguous GFM Markdown table block into `(columns, rows)`."""
    non_empty = [ln.strip() for ln in lines if ln.strip()]
    if len(non_empty) < 2:
        return None
    if not _MD_TABLE_SEP_RE.match(non_empty[1]):
        return None
    columns = _split_md_row(non_empty[0])
    if not columns or not any(columns):
        return None
    rows: list[list[str]] = []
    for raw_row in non_empty[2:]:
        if "|" not in raw_row:
            break
        cells = _split_md_row(raw_row)
        if len(cells) < len(columns):
            cells.extend([""] * (len(columns) - len(cells)))
        elif len(cells) > len(columns):
            # Merge trailing overflow cells into the last column rather than silently dropping data.
            cells = [*cells[: len(columns) - 1], " | ".join(cells[len(columns) - 1 :])]
        if any(cells):
            rows.append(cells)
    return columns, rows


class _HtmlTableParser(HTMLParser):
    """Minimal stdlib HTML `<table>` extractor for providers that emit HTML tables."""

    def __init__(self) -> None:
        super().__init__()
        self.rows: list[list[str]] = []
        self._in_cell = False
        self._cur_row: list[str] | None = None
        self._cur_cell: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t == "tr":
            self._cur_row = []
        elif t in ("td", "th") and self._cur_row is not None:
            self._in_cell = True
            self._cur_cell = []

    def handle_data(self, data: str) -> None:
        if self._in_cell:
            self._cur_cell.append(data)

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("td", "th") and self._in_cell and self._cur_row is not None:
            self._cur_row.append(" ".join("".join(self._cur_cell).split()))
            self._in_cell = False
            self._cur_cell = []
        elif t == "tr" and self._cur_row is not None:
            if any(self._cur_row):
                self.rows.append(self._cur_row)
            self._cur_row = None


def parse_html_table(html_str: str) -> tuple[list[str], list[list[str]]] | None:
    """Parse an HTML `<table>` snippet into `(columns, rows)`."""
    parser = _HtmlTableParser()
    parser.feed(html_str)
    if not parser.rows:
        return None
    return parser.rows[0], parser.rows[1:]


@dataclass
class ParsedTable:
    table_id: str
    page_no: int = 1
    caption: str = ""
    columns: list[str] = field(default_factory=list)
    rows: list[list[str]] = field(default_factory=list)
    markdown: str = ""

    def as_markdown(self) -> str:
        if self.markdown.strip():
            return self.markdown.strip()
        return format_markdown_table(self.columns, self.rows)


@dataclass
class ParsedFigure:
    picture_id: str
    page_no: int = 1
    caption: str = ""
    png_bytes: bytes | None = None
    description: str = ""
    doc_kind: str = ""
    mermaid: str | None = None
    needs_raw_image: bool = False
    source: str = "crop"


@dataclass
class ParsedPage:
    page_no: int
    markdown: str = ""
    tables: list[ParsedTable] = field(default_factory=list)
    figures: list[ParsedFigure] = field(default_factory=list)


@dataclass
class ParsedDocument:
    filename: str
    page_count: int
    pages: list[ParsedPage] = field(default_factory=list)
    doc_kind: str = "other"
    parser_tier: str = "local"
    description: str = ""


@dataclass
class PdfComplexityReport:
    page_count: int
    is_simple_text_only: bool
    reasons: list[str] = field(default_factory=list)
    scanned_pages: list[int] = field(default_factory=list)
    diagram_pages: list[int] = field(default_factory=list)
    raster_image_pages: list[int] = field(default_factory=list)
    table_pages: list[int] = field(default_factory=list)
    multi_column_pages: list[int] = field(default_factory=list)
