"""Plain-text (.txt) renderer for ExportDocument, stripping raw Markdown syntax cleanly."""
from __future__ import annotations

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


def _format_runs(runs: list[Run]) -> str:
    parts: list[str] = []
    for run in runs:
        txt = run.text
        if run.link and run.link not in txt:
            parts.append(f"{txt} ({run.link})")
        else:
            parts.append(txt)
    return "".join(parts)


def _render_blocks(blocks: list[Block], *, indent: str = "") -> list[str]:
    out: list[str] = []
    for block in blocks:
        if isinstance(block, Heading):
            heading_txt = _format_runs(block.runs).strip()
            if not heading_txt:
                continue
            if block.level == 1:
                out.append(f"{indent}{heading_txt.upper()}")
                out.append(f"{indent}{'=' * min(len(heading_txt), 72)}")
            elif block.level == 2:
                out.append(f"{indent}{heading_txt}")
                out.append(f"{indent}{'-' * min(len(heading_txt), 72)}")
            else:
                out.append(f"{indent}{heading_txt}")
            out.append("")
        elif isinstance(block, Paragraph):
            para_txt = _format_runs(block.runs).strip()
            if para_txt:
                for line in para_txt.splitlines():
                    out.append(f"{indent}{line.strip()}")
                out.append("")
        elif isinstance(block, CodeBlock):
            code_lines = block.text.splitlines() or [""]
            for line in code_lines:
                out.append(f"{indent}    {line}")
            out.append("")
        elif isinstance(block, Quote):
            quoted = _render_blocks(block.blocks, indent="")
            for line in quoted:
                if line:
                    out.append(f"{indent}> {line}")
            out.append("")
        elif isinstance(block, ListBlock):
            for idx, item_blocks in enumerate(block.items, start=block.start):
                marker = f"{idx}. " if block.ordered else "- "
                sub_lines = _render_blocks(item_blocks, indent="")
                non_empty = [ln for ln in sub_lines if ln != ""]
                if not non_empty:
                    continue
                out.append(f"{indent}{marker}{non_empty[0]}")
                cont_indent = indent + (" " * len(marker))
                for cont in non_empty[1:]:
                    out.append(f"{cont_indent}{cont}")
            out.append("")
        elif isinstance(block, Table):
            all_rows: list[list[str]] = []
            if block.header:
                all_rows.append([_format_runs(cell).strip() for cell in block.header])
            for row in block.rows:
                all_rows.append([_format_runs(cell).strip() for cell in row])
            if not all_rows:
                continue
            col_count = max(len(r) for r in all_rows)
            widths = [
                max((len(r[c]) if c < len(r) else 0) for r in all_rows)
                for c in range(col_count)
            ]
            for r_idx, row_cells in enumerate(all_rows):
                padded = [
                    (row_cells[c] if c < len(row_cells) else "").ljust(widths[c])
                    for c in range(col_count)
                ]
                out.append(f"{indent}{' | '.join(padded).rstrip()}")
                if r_idx == 0 and block.header:
                    sep = "-+-".join("-" * max(w, 3) for w in widths)
                    out.append(f"{indent}{sep}")
            out.append("")
        elif isinstance(block, Rule):
            out.append(f"{indent}{'-' * 40}")
            out.append("")
    return out


def render_txt(doc: ExportDocument) -> bytes:
    """Render an `ExportDocument` as clean UTF-8 plain text with Markdown syntax stripped."""
    lines: list[str] = []
    title = (doc.title or "").strip()
    if title:
        lines.append(title)
        lines.append("=" * min(len(title), 72))
    subtitle = (doc.subtitle or "").strip()
    if subtitle:
        lines.append(subtitle)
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
    meta = " | ".join(meta_parts) if meta_parts else (doc.meta or "").strip()
    if meta:
        lines.append(meta)
    if title or subtitle or meta:
        lines.append("")

    lines.extend(_render_blocks(doc.blocks))

    if doc.sources:
        heading = doc.sources_heading or "Sources"
        lines.append(heading)
        lines.append("-" * len(heading))
        for idx, src in enumerate(doc.sources, start=1):
            parts = [src.label]
            if src.detail:
                parts.append(src.detail)
            if src.url and src.url not in src.label:
                parts.append(src.url)
            lines.append(f"[{idx}] {' — '.join(parts)}")
        lines.append("")

    # Collapse consecutive blank lines cleanly
    compact: list[str] = []
    prev_blank = False
    for line in lines:
        is_blank = line.strip() == ""
        if is_blank and prev_blank:
            continue
        compact.append("" if is_blank else line.rstrip())
        prev_blank = is_blank

    body = "\n".join(compact).strip() + "\n"
    return body.encode("utf-8")
