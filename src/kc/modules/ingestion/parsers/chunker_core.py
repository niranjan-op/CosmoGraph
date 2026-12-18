"""Unified structure-aware chunker shared by all parsing tiers (local, LlamaParse, Reducto).

Converts any `ParsedDocument` into the normalized chunk schema expected by `ingestion.py`,
enriching up to `MAX_FIGURES_PER_DOC` embedded figures via `describe_image`.
"""
from __future__ import annotations

import asyncio
import hashlib
import re
from typing import Any

from src.kc.modules.ingestion.images import describe_image
from src.kc.modules.ingestion.parsers.models import (
    ParsedDocument,
    ParsedFigure,
    ParsedTable,
    format_markdown_table,
    make_chunk_id,
    parse_html_table,
    parse_markdown_table_block,
    safe_text,
)

MAX_FIGURES_PER_DOC = 10
DEFAULT_MAX_CHUNK_CHARS = 1800

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_TOC_DOT_LEADER_RE = re.compile(r"\.{4,}\s*\d+\s*$")
_MD_TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$")


def _clean_heading_title(raw: str) -> str:
    title = safe_text(raw)
    while len(title) >= 4 and (
        (title.startswith("**") and title.endswith("**"))
        or (title.startswith("__") and title.endswith("__"))
    ):
        title = title[2:-2].strip()
    return title


def _is_toc_block(text: str, heading_path: str) -> bool:
    """Detect Table of Contents / document index blocks so they don't pollute semantic search."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        return True
    dot_leader_lines = sum(1 for ln in lines if _TOC_DOT_LEADER_RE.search(ln))
    if dot_leader_lines >= 2 and dot_leader_lines >= len(lines) * 0.5:
        return True
    lower_heading = heading_path.lower()
    return bool(any(tok in lower_heading for tok in ("table of contents", "contents")) and dot_leader_lines >= 1)


def _split_markdown_into_blocks(markdown: str) -> list[dict[str, Any]]:
    """Split page Markdown into ordered heading, prose, code, and table blocks."""
    lines = markdown.splitlines()
    blocks: list[dict[str, Any]] = []
    i = 0
    n = len(lines)

    while i < n:
        line = lines[i]
        stripped = line.strip()
        if not stripped:
            i += 1
            continue

        # 1. ATX heading
        heading_match = _HEADING_RE.match(stripped)
        if heading_match:
            level = len(heading_match.group(1))
            title = _clean_heading_title(heading_match.group(2))
            if title:
                blocks.append({"type": "heading", "level": level, "text": title})
            i += 1
            continue

        # 2. Fenced code block (kept intact)
        if stripped.startswith(("```", "~~~")):
            fence = stripped[:3]
            code_lines = [line]
            i += 1
            while i < n:
                code_lines.append(lines[i])
                if lines[i].strip().startswith(fence):
                    i += 1
                    break
                i += 1
            blocks.append({"type": "text", "text": "\n".join(code_lines).strip()})
            continue

        # 2b. Inline HTML `<table>...</table>` emitted by LlamaParse / Reducto markdown
        if stripped.lower().startswith("<table"):
            html_lines = [line]
            i += 1
            while i < n and "</table>" not in html_lines[-1].lower():
                html_lines.append(lines[i])
                i += 1
            html_str = "\n".join(html_lines).strip()
            parsed_html = parse_html_table(html_str)
            if parsed_html is not None:
                cols, rows = parsed_html
                md_tbl = format_markdown_table(cols, rows)
                if md_tbl:
                    blocks.append({"type": "table", "text": md_tbl, "columns": cols, "rows": rows})
                    continue
            blocks.append({"type": "text", "text": html_str})
            continue

        # 3. GFM Markdown table
        if "|" in stripped and i + 1 < n and _MD_TABLE_SEP_RE.match(lines[i + 1].strip()):
            table_lines = [lines[i], lines[i + 1]]
            i += 2
            while i < n and lines[i].strip() and "|" in lines[i]:
                table_lines.append(lines[i])
                i += 1
            parsed = parse_markdown_table_block(table_lines)
            if parsed is not None:
                columns, rows = parsed
                blocks.append(
                    {
                        "type": "table",
                        "text": "\n".join(table_lines).strip(),
                        "columns": columns,
                        "rows": rows,
                    }
                )
            else:
                blocks.append({"type": "text", "text": "\n".join(table_lines).strip()})
            continue

        # 4. Standard paragraph / list block until blank line or structural break
        para_lines = [line]
        i += 1
        while i < n:
            nxt = lines[i]
            nxt_s = nxt.strip()
            if not nxt_s:
                break
            if _HEADING_RE.match(nxt_s) or nxt_s.startswith(("```", "~~~")) or nxt_s.lower().startswith("<table"):
                break
            if "|" in nxt_s and i + 1 < n and _MD_TABLE_SEP_RE.match(lines[i + 1].strip()):
                break
            para_lines.append(nxt)
            i += 1
        text_block = "\n".join(para_lines).strip()
        if text_block:
            blocks.append({"type": "text", "text": text_block})

    return blocks


def _split_oversized_text(text: str, max_chars: int) -> list[str]:
    if len(text) <= max_chars:
        return [text]
    pieces: list[str] = []
    remaining = text
    while len(remaining) > max_chars:
        cut = remaining.rfind("\n", 0, max_chars)
        if cut < max_chars // 2:
            cut = remaining.rfind(". ", 0, max_chars)
            if cut >= max_chars // 2:
                cut += 1
        if cut < max_chars // 3:
            cut = remaining.rfind(" ", 0, max_chars)
        if cut <= 0:
            cut = max_chars
        part = remaining[:cut].strip()
        if part:
            pieces.append(part)
        remaining = remaining[cut:].strip()
    if remaining:
        pieces.append(remaining)
    return pieces


def _contextualize(heading_path: str, body: str) -> str:
    if not heading_path or body.startswith(heading_path):
        return body
    return f"{heading_path}\n\n{body}"


def _table_signature(columns: list[str], rows: list[list[str]]) -> str:
    sample = "|".join(safe_text(c).lower() for c in columns)
    first_row = "|".join(safe_text(c).lower() for c in (rows[0] if rows else []))
    return f"{sample}||{first_row}||{len(rows)}"


async def _enrich_figures(
    figures: list[ParsedFigure],
    filename: str,
    storage_path: str | None,
) -> dict[str, dict[str, Any]]:
    """Describe up to `MAX_FIGURES_PER_DOC` non-decorative image crops with the vision LLM."""
    picture_lookup: dict[str, dict[str, Any]] = {}
    llm_candidates = [fig for fig in figures if fig.png_bytes and not fig.description][:MAX_FIGURES_PER_DOC]
    sem = asyncio.Semaphore(4)

    async def _describe_one(fig: ParsedFigure) -> None:
        assert fig.png_bytes is not None
        async with sem:
            label = await describe_image(fig.png_bytes, "image/png", f"{filename}:{fig.picture_id}")
            entry: dict[str, Any] = {
                "picture_id": fig.picture_id,
                "caption": fig.caption,
                "doc_kind": label.doc_kind,
                "description": label.description,
                "needs_raw_image": label.needs_raw_image,
            }
            if label.mermaid:
                entry["mermaid"] = label.mermaid
            elif label.doc_kind == "architecture_diagram":
                entry["mermaid_status"] = "failed"
            if label.needs_raw_image and storage_path:
                entry["storage_path"] = storage_path
            picture_lookup[fig.picture_id] = entry

    if llm_candidates:
        await asyncio.gather(*(_describe_one(fig) for fig in llm_candidates))

    for fig in figures:
        if fig.picture_id not in picture_lookup:
            entry: dict[str, Any] = {
                "picture_id": fig.picture_id,
                "caption": fig.caption,
                "description": fig.description,
            }
            if fig.doc_kind:
                entry["doc_kind"] = fig.doc_kind
            if fig.mermaid:
                entry["mermaid"] = fig.mermaid
            if fig.needs_raw_image:
                entry["needs_raw_image"] = True
                if storage_path:
                    entry["storage_path"] = storage_path
            picture_lookup[fig.picture_id] = entry

    return picture_lookup


async def build_chunks_from_document(
    document: ParsedDocument,
    doc_uuid: str,
    storage_path: str | None = None,
    *,
    max_chars: int = DEFAULT_MAX_CHUNK_CHARS,
) -> dict[str, Any]:
    """Turn a normalized `ParsedDocument` into deduplicated, heading-contextualized chunks."""
    all_figures = [fig for page in document.pages for fig in page.figures]
    picture_lookup = await _enrich_figures(all_figures, document.filename, storage_path)

    heading_stack: list[tuple[int, str]] = []
    raw_records: list[dict[str, Any]] = []

    def _current_heading_path() -> str:
        return " > ".join(title for _, title in heading_stack)

    # Active text buffer accumulates prose paragraphs under the same heading across pages.
    buf_texts: list[str] = []
    buf_len = 0
    buf_heading = ""
    buf_pages: set[int] = set()

    def _flush_text_buffer() -> None:
        nonlocal buf_texts, buf_len, buf_heading, buf_pages
        if not buf_texts:
            return
        body = "\n\n".join(buf_texts).strip()
        if body and not _is_toc_block(body, buf_heading):
            raw_records.append(
                {
                    "kind": "text",
                    "heading_path": buf_heading,
                    "pages": sorted(buf_pages) if buf_pages else [1],
                    "text": _contextualize(buf_heading, body),
                    "embed_text": _contextualize(buf_heading, body),
                    "payload": {},
                }
            )
        buf_texts = []
        buf_len = 0
        buf_pages = set()

    for page in document.pages:
        page_no = max(1, int(page.page_no))
        seen_table_sigs: set[str] = set()

        for block in _split_markdown_into_blocks(page.markdown or ""):
            btype = block["type"]
            if btype == "heading":
                _flush_text_buffer()
                level = int(block["level"])
                title = str(block["text"])
                while heading_stack and heading_stack[-1][0] >= level:
                    heading_stack.pop()
                heading_stack.append((level, title))
                buf_heading = _current_heading_path()
                continue

            if btype == "table":
                _flush_text_buffer()
                heading = _current_heading_path()
                columns: list[str] = block["columns"]
                rows: list[list[str]] = block["rows"]
                seen_table_sigs.add(_table_signature(columns, rows))
                table_md = _contextualize(heading, str(block["text"]))
                raw_records.append(
                    {
                        "kind": "table",
                        "heading_path": heading,
                        "pages": [page_no],
                        "text": table_md,
                        "embed_text": table_md,
                        "payload": {"table": {"columns": columns, "rows": rows}},
                    }
                )
                continue

            # Prose text block
            text_val = str(block["text"]).strip()
            if not text_val:
                continue
            cur_heading = _current_heading_path()
            if _is_toc_block(text_val, cur_heading):
                continue

            if buf_texts and buf_heading != cur_heading:
                _flush_text_buffer()
            buf_heading = cur_heading

            for piece in _split_oversized_text(text_val, max_chars):
                if buf_texts and buf_len + len(piece) + 2 > max_chars:
                    _flush_text_buffer()
                    buf_heading = cur_heading
                buf_texts.append(piece)
                buf_len += len(piece) + 2
                buf_pages.add(page_no)

        # Flush before appending explicit structured tables or figures for this page
        if page.tables or page.figures:
            _flush_text_buffer()

        cur_heading = _current_heading_path()

        for tbl in page.tables:
            _append_structured_table(raw_records, tbl, cur_heading, page_no, seen_table_sigs)

        for fig in page.figures:
            fig_entry = picture_lookup.get(fig.picture_id)
            if not fig_entry:
                continue
            extra_embed: list[str] = []
            extra_text: list[str] = []
            if fig_entry.get("caption"):
                extra_embed.append(f"Figure caption: {fig_entry['caption']}")
                extra_text.append(f"Figure caption: {fig_entry['caption']}")
            if fig_entry.get("description"):
                extra_embed.append(f"Figure description: {fig_entry['description']}")
                extra_text.append(f"Figure description: {fig_entry['description']}")
            if fig_entry.get("mermaid"):
                extra_text.append(f"```mermaid\n{fig_entry['mermaid']}\n```")

            if not extra_embed and not extra_text:
                continue

            embed_body = _contextualize(cur_heading, "\n".join(extra_embed or extra_text))
            text_body = _contextualize(cur_heading, "\n".join(extra_text))
            fig_payload: dict[str, Any] = {"figures": [fig_entry]}
            if fig_entry.get("needs_raw_image"):
                fig_payload["needs_raw_image"] = True
                if storage_path:
                    fig_payload["storage_path"] = storage_path
            raw_records.append(
                {
                    "kind": "figure_context",
                    "heading_path": cur_heading,
                    "pages": [page_no],
                    "text": text_body,
                    "embed_text": embed_body,
                    "payload": fig_payload,
                }
            )

    _flush_text_buffer()

    seen_hashes: set[str] = set()
    occurrence_counts: dict[tuple[str, str], int] = {}
    page_para_counters: dict[int, int] = {}
    chunks: list[dict[str, Any]] = []

    for rec in raw_records:
        embed_body = rec["embed_text"].strip()
        text_body = rec["text"].strip()
        if not embed_body:
            continue

        text_hash = hashlib.sha256(embed_body.encode("utf-8")).hexdigest()
        if text_hash in seen_hashes:
            continue
        seen_hashes.add(text_hash)

        heading_path = rec["heading_path"]
        key = (heading_path, text_hash)
        occ = occurrence_counts.get(key, 0)
        occurrence_counts[key] = occ + 1

        pages = rec["pages"]
        page_start = pages[0] if pages else 1
        page_end = pages[-1] if pages else page_start

        para_blocks = [p.strip() for p in text_body.split("\n\n") if p.strip()]
        span_count = max(1, len(para_blocks))
        prev_para = page_para_counters.get(page_start, 0)
        para_start = prev_para + 1
        para_end = prev_para + span_count
        page_para_counters[page_start] = para_end

        payload = dict(rec["payload"])
        payload["para_start"] = para_start
        payload["para_end"] = para_end

        chunks.append(
            {
                "chunk_id": make_chunk_id(doc_uuid, heading_path, text_hash, occ),
                "ordinal": len(chunks),
                "kind": rec["kind"],
                "heading_path": heading_path,
                "page_start": page_start,
                "page_end": page_end,
                "text": text_body,
                "embed_text": embed_body,
                "text_hash": text_hash,
                "payload": payload,
            }
        )

    page_count = max(1, int(document.page_count or len(document.pages) or 1))
    description = document.description or f"Parsed {document.filename} ({page_count} pages, {len(chunks)} chunks)"
    return {
        "page_count": page_count,
        "doc_kind": document.doc_kind or "other",
        "description": description,
        "parser_tier": document.parser_tier,
        "chunks": chunks,
    }


def _append_structured_table(
    raw_records: list[dict[str, Any]],
    tbl: ParsedTable,
    heading_path: str,
    page_no: int,
    seen_sigs: set[str],
) -> None:
    sig = _table_signature(tbl.columns, tbl.rows)
    if sig in seen_sigs:
        return
    md = tbl.as_markdown()
    if not md:
        return
    seen_sigs.add(sig)
    prefix = f"[Table: {tbl.caption}]\n" if tbl.caption else ""
    body = _contextualize(heading_path, f"{prefix}{md}")
    raw_records.append(
        {
            "kind": "table",
            "heading_path": heading_path,
            "pages": [tbl.page_no or page_no],
            "text": body,
            "embed_text": body,
            "payload": {"table": {"columns": tbl.columns, "rows": tbl.rows}},
        }
    )
