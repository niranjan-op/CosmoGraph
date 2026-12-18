"""Zero-credit local parsers for non-PDF formats: TXT, CSV, Markdown, DOCX, XLSX.

All dependencies are permissive open-source (MIT/BSD): stdlib, `markdown-it-py`, `python-docx`,
`openpyxl`, and `Pillow`.
"""
from __future__ import annotations

import csv
import hashlib
import io
import logging
import re
from typing import Any

from PIL import Image

logger = logging.getLogger(__name__)

from src.kc.modules.ingestion.parsers.models import (
    ParsedDocument,
    ParsedFigure,
    ParsedPage,
    ParsedTable,
    format_markdown_table,
    make_chunk_id,
    safe_text,
)

MIN_FIGURE_DIM_PX = 100
MAX_FIGURE_ASPECT_RATIO = 6.0


def _normalize_image_bytes(raw_bytes: bytes) -> bytes | None:
    """Validate an embedded image, filter decorative tiny/banner icons, and re-encode as PNG."""
    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            w, h = img.size
            if w < MIN_FIGURE_DIM_PX or h < MIN_FIGURE_DIM_PX:
                return None
            ratio = max(w, h) / max(1, min(w, h))
            if ratio > MAX_FIGURE_ASPECT_RATIO:
                return None
            buf = io.BytesIO()
            img.convert("RGB").save(buf, format="PNG")
            return buf.getvalue()
    except Exception:  # noqa: BLE001
        return None


def parse_txt(data: bytes, filename: str, doc_uuid: str, max_chars: int = 1400) -> dict[str, Any]:
    text_content = data.decode("utf-8", errors="replace").strip()
    raw_paragraphs = [p.strip() for p in text_content.split("\n\n") if p.strip()]
    if not raw_paragraphs and text_content:
        raw_paragraphs = [text_content]

    # Split oversized single paragraphs so chunks stay within the 512-token embedding window.
    paragraphs: list[str] = []
    for p in raw_paragraphs:
        if len(p) <= max_chars:
            paragraphs.append(p)
        else:
            start = 0
            while start < len(p):
                end = min(len(p), start + max_chars)
                if end < len(p):
                    cut = p.rfind(" ", start + max_chars // 2, end)
                    if cut > start:
                        end = cut
                piece = p[start:end].strip()
                if piece:
                    paragraphs.append(piece)
                start = end

    grouped: list[tuple[str, int, int]] = []
    current: list[str] = []
    current_start_para = 1
    current_len = 0
    for idx, para in enumerate(paragraphs, start=1):
        if current and current_len + len(para) + 2 > max_chars:
            grouped.append(("\n\n".join(current), current_start_para, idx - 1))
            current = [para]
            current_start_para = idx
            current_len = len(para)
        else:
            if not current:
                current_start_para = idx
            current.append(para)
            current_len += len(para) + 2
    if current:
        grouped.append(("\n\n".join(current), current_start_para, len(paragraphs)))

    seen_hashes: set[str] = set()
    chunks: list[dict[str, Any]] = []
    for raw_block, para_start, para_end in grouped:
        text_hash = hashlib.sha256(raw_block.encode("utf-8")).hexdigest()
        if text_hash in seen_hashes:
            continue
        seen_hashes.add(text_hash)
        ordinal = len(chunks)
        chunks.append(
            {
                "chunk_id": make_chunk_id(doc_uuid, "", text_hash, 0),
                "ordinal": ordinal,
                "kind": "text",
                "heading_path": "",
                "page_start": 1,
                "page_end": 1,
                "text": raw_block,
                "embed_text": raw_block,
                "text_hash": text_hash,
                "payload": {"para_start": para_start, "para_end": para_end},
            }
        )

    return {
        "page_count": 1,
        "doc_kind": "other",
        "description": f"Text document {filename} ({len(chunks)} chunks)",
        "parser_tier": "local_txt",
        "chunks": chunks,
    }


def parse_csv(data: bytes, filename: str, doc_uuid: str, rows_per_chunk: int = 20) -> dict[str, Any]:
    decoded = data.decode("utf-8", errors="replace")
    reader = list(csv.reader(io.StringIO(decoded)))
    if not reader:
        return {
            "page_count": 1,
            "doc_kind": "table",
            "description": f"Empty CSV {filename}",
            "parser_tier": "local_csv",
            "chunks": [],
        }

    headers = [safe_text(col) for col in reader[0]]
    data_rows = [[safe_text(cell) for cell in row] for row in reader[1:] if any(safe_text(c) for c in row)]

    chunks: list[dict[str, Any]] = []
    for start in range(0, max(1, len(data_rows)), rows_per_chunk):
        batch = data_rows[start : start + rows_per_chunk]
        md_table = format_markdown_table(headers, batch)
        body = f"[Table: {filename} (rows {start + 1}-{start + len(batch)})]\n{md_table}"
        text_hash = hashlib.sha256(body.encode("utf-8")).hexdigest()
        ordinal = len(chunks)
        chunks.append(
            {
                "chunk_id": make_chunk_id(doc_uuid, filename, text_hash, ordinal),
                "ordinal": ordinal,
                "kind": "table",
                "heading_path": filename,
                "page_start": 1,
                "page_end": 1,
                "text": body,
                "embed_text": body,
                "text_hash": text_hash,
                "payload": {
                    "para_start": ordinal + 1,
                    "para_end": ordinal + 1,
                    "table": {"columns": headers, "rows": batch},
                },
            }
        )

    return {
        "page_count": 1,
        "doc_kind": "table",
        "description": f"CSV table {filename} ({len(data_rows)} rows, {len(headers)} columns)",
        "parser_tier": "local_csv",
        "chunks": chunks,
    }


def parse_markdown_doc(data: bytes, filename: str) -> ParsedDocument:
    """Parse Markdown locally (0 API credits); headings and tables stay intact for the shared chunker."""
    text_content = data.decode("utf-8", errors="replace").strip()
    return ParsedDocument(
        filename=filename,
        page_count=1,
        pages=[ParsedPage(page_no=1, markdown=text_content)],
        doc_kind="other",
        parser_tier="local_markdown",
    )


_DOCX_HEADING_RE = re.compile(r"^heading\s*(\d+)$", re.IGNORECASE)


def parse_docx_doc(data: bytes, filename: str) -> ParsedDocument:
    """Parse DOCX locally via `python-docx`, preserving heading order, tables, and embedded images."""
    from docx import Document
    from docx.oxml.table import CT_Tbl
    from docx.oxml.text.paragraph import CT_P
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    doc = Document(io.BytesIO(data))
    md_parts: list[str] = []
    tables: list[ParsedTable] = []
    table_idx = 0

    for child in doc.element.body.iterchildren():
        if isinstance(child, CT_P):
            para = Paragraph(child, doc)
            txt = para.text.strip()
            if not txt:
                continue
            style_name = safe_text(getattr(para.style, "name", ""))
            m = _DOCX_HEADING_RE.match(style_name)
            if m:
                level = max(1, min(6, int(m.group(1))))
                md_parts.append(f"{'#' * level} {txt}")
            elif style_name.lower() == "title":
                md_parts.append(f"# {txt}")
            elif "list" in style_name.lower():
                md_parts.append(f"- {txt}")
            else:
                md_parts.append(txt)
        elif isinstance(child, CT_Tbl):
            tbl = Table(child, doc)
            matrix: list[list[str]] = []
            for row in tbl.rows:
                vals = [safe_text(cell.text).replace("\n", " ") for cell in row.cells]
                if any(vals):
                    matrix.append(vals)
            if not matrix:
                continue
            columns = matrix[0]
            rows = matrix[1:]
            md_tbl = format_markdown_table(columns, rows)
            if md_tbl:
                md_parts.append(md_tbl)
                tables.append(
                    ParsedTable(
                        table_id=f"#/tables/{table_idx}",
                        page_no=1,
                        columns=columns,
                        rows=rows,
                        markdown=md_tbl,
                    )
                )
                table_idx += 1

    # Extract non-decorative embedded images from document relationships (deduplicated by SHA-256)
    figures: list[ParsedFigure] = []
    seen_img_hashes: set[str] = set()
    for rel in doc.part.rels.values():
        reltype = getattr(rel, "reltype", "")
        if "image" not in str(reltype):
            continue
        try:
            blob = rel.target_part.blob
        except Exception as exc:  # noqa: BLE001
            logger.debug("Skipping unreadable DOCX image relationship: %s", exc)
            continue
        png_bytes = _normalize_image_bytes(blob)
        if not png_bytes:
            continue
        img_hash = hashlib.sha256(png_bytes).hexdigest()
        if img_hash in seen_img_hashes:
            continue
        seen_img_hashes.add(img_hash)
        figures.append(
            ParsedFigure(
                picture_id=f"#/pictures/{len(figures)}",
                page_no=1,
                caption="",
                png_bytes=png_bytes,
                source="docx_embedded",
            )
        )

    return ParsedDocument(
        filename=filename,
        page_count=1,
        pages=[ParsedPage(page_no=1, markdown="\n\n".join(md_parts), tables=tables, figures=figures)],
        doc_kind="other",
        parser_tier="local_docx",
    )


def parse_xlsx_doc(data: bytes, filename: str, rows_per_chunk: int = 50) -> ParsedDocument:
    """Parse XLSX locally via `openpyxl`, converting each sheet into batched structured tables."""
    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    pages: list[ParsedPage] = []
    try:
        for sheet_idx, sheet_name in enumerate(wb.sheetnames, start=1):
            ws = wb[sheet_name]
            all_rows: list[list[str]] = []
            for raw_row in ws.iter_rows(values_only=True):
                cleaned = [safe_text(cell) for cell in raw_row]
                if any(cleaned):
                    all_rows.append(cleaned)
            if not all_rows:
                continue

            # Trim trailing completely empty columns across the sheet
            max_col = max((max((idx for idx, v in enumerate(r) if v), default=-1) + 1) for r in all_rows)
            if max_col <= 0:
                continue
            trimmed = [r[:max_col] + [""] * max(0, max_col - len(r)) for r in all_rows]
            headers = trimmed[0]
            data_rows = trimmed[1:]

            sheet_tables: list[ParsedTable] = []
            if not data_rows:
                md = format_markdown_table(headers, [])
                sheet_tables.append(
                    ParsedTable(
                        table_id=f"#/sheets/{sheet_idx}/0",
                        page_no=sheet_idx,
                        caption=sheet_name,
                        columns=headers,
                        rows=[],
                        markdown=md,
                    )
                )
            else:
                for start in range(0, len(data_rows), rows_per_chunk):
                    batch = data_rows[start : start + rows_per_chunk]
                    md = format_markdown_table(headers, batch)
                    caption = f"{sheet_name} (rows {start + 1}-{start + len(batch)})"
                    sheet_tables.append(
                        ParsedTable(
                            table_id=f"#/sheets/{sheet_idx}/{start}",
                            page_no=sheet_idx,
                            caption=caption,
                            columns=headers,
                            rows=batch,
                            markdown=md,
                        )
                    )

            pages.append(
                ParsedPage(
                    page_no=sheet_idx,
                    markdown=f"# {sheet_name}",
                    tables=sheet_tables,
                )
            )
    finally:
        wb.close()

    return ParsedDocument(
        filename=filename,
        page_count=max(1, len(pages)),
        pages=pages or [ParsedPage(page_no=1, markdown="")],
        doc_kind="table",
        parser_tier="local_xlsx",
    )
