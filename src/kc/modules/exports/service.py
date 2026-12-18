"""Build a downloadable document from one answered agent message."""
from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any, Literal

from src.kc.modules.exports.markdown_model import (
    Block,
    ExportDocument,
    Heading,
    SourceRef,
    parse_markdown,
    runs_text,
    safe_link,
)

ExportFormat = Literal["pdf", "docx"]
ArtifactExportFormat = Literal["txt", "md", "pdf", "docx"]
ExportVariant = Literal["clean", "audit"]

MEDIA_TYPES: dict[str, str] = {
    "txt": "text/plain; charset=utf-8",
    "md": "text/markdown; charset=utf-8",
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
_DEFAULT_TITLE = "CosmoGraph answer"
_TITLE_MAX = 120


class MessageNotExportableError(Exception):
    """The message exists but is not a finished AI answer (pending, failed, or a human turn)."""


def build_message_export(detail: dict[str, Any], message_uuid: str) -> ExportDocument:
    """Turn a conversation detail payload (see `get_conversation_detail`) into an ExportDocument.

    The title is the question that prompted the answer, which names the document far better
    than the answer's first sentence."""
    messages: list[dict[str, Any]] = list(detail.get("messages") or [])
    index = next((i for i, m in enumerate(messages) if str(m.get("message_uuid")) == str(message_uuid)), None)
    if index is None:
        raise LookupError("Message not found in this conversation")
    message = messages[index]
    if message.get("type") != "ai" or message.get("status") != "answered" or not (message.get("content") or "").strip():
        raise MessageNotExportableError("Only completed agent answers can be exported")

    question = next(
        (str(m.get("content") or "") for m in reversed(messages[:index]) if m.get("type") == "human"),
        "",
    )
    title = " ".join(question.split())
    if len(title) > _TITLE_MAX:
        title = title[: _TITLE_MAX - 1].rstrip() + "…"

    exported = datetime.now(UTC).strftime("%d %b %Y")
    convo_title = str(detail.get("title") or "Untitled conversation")
    meta = f"Conversation: {convo_title}    Exported {exported}    Model: {message.get('model') or 'unknown'}"

    return ExportDocument(
        title=title or _DEFAULT_TITLE,
        meta=meta,
        blocks=parse_markdown(str(message["content"])),
        sources=[_source_ref(c) for c in message.get("citations") or []],
    )


def _source_ref(citation: dict[str, Any]) -> SourceRef:
    kind = citation.get("source_kind")
    label = str(citation.get("filename") or citation.get("source_id") or "Source")
    if kind == "url":
        return SourceRef(label=label, detail="Web", url=safe_link(str(citation.get("source_id") or "")))
    parts = [str(citation.get(k)) for k in ("heading_path", "page_label") if citation.get(k)]
    return SourceRef(label=label, detail=", ".join(parts))


def _strip_leading_duplicate_h1(blocks: list[Block], title: str) -> list[Block]:
    """Drop a leading H1 block only when it exactly matches the normalized document header title."""
    if not blocks or not isinstance(blocks[0], Heading) or blocks[0].level != 1:
        return blocks
    h1_norm = re.sub(r"[^a-z0-9]+", " ", runs_text(blocks[0].runs).lower()).strip()
    title_norm = re.sub(r"[^a-z0-9]+", " ", (title or "").lower()).strip()
    if h1_norm and title_norm and h1_norm == title_norm:
        return blocks[1:]
    return blocks


def _strip_sources_blocks(blocks: list[Block]) -> list[Block]:
    """Remove a `## Sources` section from parsed Markdown blocks without deleting subsequent sections."""
    out: list[Block] = []
    skipping = False
    for blk in blocks:
        if isinstance(blk, Heading) and blk.level <= 2:
            heading_norm = runs_text(blk.runs).strip().lower()
            if blk.level == 2 and heading_norm == "sources":
                skipping = True
                continue
            skipping = False
        if not skipping:
            out.append(blk)
    return out


def _clean_opt_text(value: str | None, *, max_len: int = 120) -> str:
    cleaned = " ".join((value or "").split()).strip()
    return cleaned[:max_len]


def _clean_reference_sources(citations: list[Any]) -> list[SourceRef]:
    """Build formal References list (real document titles & web URLs only; no internal labels)."""
    seen: set[str] = set()
    refs: list[SourceRef] = []
    for item in citations or []:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("type") or "").strip().lower()
        if kind in ("user", "node"):
            continue
        if kind == "url":
            url = safe_link(str(item.get("url") or item.get("id") or ""))
            label = str(item.get("title") or url or "").strip()
            if not label:
                continue
            dedupe_key = f"url:{(url or label).lower()}"
            if dedupe_key in seen:
                continue
            seen.add(dedupe_key)
            refs.append(SourceRef(label=label, detail="", url=url))
        else:
            label = str(item.get("title") or "").strip()
            item_id = str(item.get("id") or "").strip()
            if not label or label == item_id and label.lower().startswith(("chunk", "ev-", "user_context")):
                continue
            dedupe_key = f"doc:{label.lower()}"
            if dedupe_key in seen:
                continue
            seen.add(dedupe_key)
            refs.append(SourceRef(label=label, detail=""))
    return refs


def _audit_sources(citations: list[Any]) -> list[SourceRef]:
    sources: list[SourceRef] = []
    for item in citations or []:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("type") or "")
        label = str(item.get("title") or item.get("url") or item.get("id") or "Source")
        if kind == "url":
            sources.append(SourceRef(label=label, detail="Web", url=safe_link(str(item.get("url") or item.get("id") or ""))))
        elif kind == "user":
            sources.append(SourceRef(label=label, detail="User prompt / clarifications"))
        else:
            page = item.get("page")
            detail = f"p. {page}" if page is not None else ("Knowledge graph" if kind == "node" else "Passage")
            sources.append(SourceRef(label=label, detail=detail))
    return sources


def _resolve_research_title_and_body(
    run: dict[str, Any],
    *,
    variant: ExportVariant,
) -> tuple[str, str, dict[str, Any]]:
    report = run.get("report")
    if not isinstance(report, dict):
        raise MessageNotExportableError("Only completed deep research runs with a report can be exported")
    raw_audit_md = str(report.get("markdown") or "").strip()
    raw_deliverable_md = str(report.get("deliverable_markdown") or "").strip()
    if not raw_audit_md and not raw_deliverable_md:
        raise MessageNotExportableError("Deep research report is empty")

    raw_title = str(report.get("title") or run.get("question") or "Technical Report")
    if variant == "clean":
        title = " ".join(raw_title.split()).strip("# ") or "Technical Report"
        body_md = raw_deliverable_md or raw_audit_md
    else:
        title = " ".join(raw_title.split()) or "Deep Research Report"
        body_md = raw_audit_md or raw_deliverable_md

    if len(title) > _TITLE_MAX:
        title = title[: _TITLE_MAX - 1].rstrip() + "…"
    return title, body_md, report


def build_research_report_markdown(
    run: dict[str, Any],
    *,
    variant: ExportVariant = "clean",
    include_references: bool = False,
    author: str | None = None,
    organization: str | None = None,
    version: str | None = None,
) -> tuple[str, str]:
    """Build standalone Markdown for download (clean deliverable or annotated audit copy)."""
    title, body_md, report = _resolve_research_title_and_body(run, variant=variant)
    if variant == "audit":
        return title, body_md

    clean_author = _clean_opt_text(author)
    clean_org = _clean_opt_text(organization)
    clean_ver = _clean_opt_text(version, max_len=40)
    date_label = datetime.now(UTC).strftime("%B %d, %Y")

    # Ensure a single clean title header + optional formal metadata block.
    lines = body_md.splitlines()
    first_h1_norm = (
        re.sub(r"[^a-z0-9]+", " ", lines[0].strip()[2:].lower()).strip()
        if lines and lines[0].strip().startswith("# ")
        else ""
    )
    title_norm = re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()
    if first_h1_norm and first_h1_norm == title_norm:
        body_without_h1 = "\n".join(lines[1:]).lstrip()
    else:
        body_without_h1 = body_md

    header_parts = [f"# {title}"]
    subtitle = str(report.get("subtitle") or "").strip()
    if subtitle and subtitle.lower() != title.lower():
        header_parts.append(f"*{subtitle}*")
    meta_bits: list[str] = []
    if clean_author:
        meta_bits.append(f"**Author:** {clean_author}")
    if clean_org:
        meta_bits.append(f"**Organization:** {clean_org}")
    if clean_ver:
        meta_bits.append(f"**Version:** {clean_ver}")
    if clean_author or clean_org or clean_ver:
        meta_bits.append(f"**Date:** {date_label}")
        header_parts.append(" | ".join(meta_bits))

    parts = ["\n\n".join(header_parts), body_without_h1]
    if include_references:
        refs = _clean_reference_sources(list(report.get("citations") or []))
        if refs:
            ref_lines = [
                f"{idx}. [{r.label}]({r.url})" if r.url else f"{idx}. {r.label}"
                for idx, r in enumerate(refs, start=1)
            ]
            parts.append("## References\n\n" + "\n".join(ref_lines))
    return title, "\n\n".join(p for p in parts if p.strip()).strip() + "\n"


def build_research_report_export(
    run: dict[str, Any],
    *,
    variant: ExportVariant = "clean",
    include_references: bool = False,
    author: str | None = None,
    organization: str | None = None,
    version: str | None = None,
) -> ExportDocument:
    """Turn a completed deep-research run payload into an ExportDocument for TXT/PDF/DOCX rendering."""
    title, body_md, report = _resolve_research_title_and_body(run, variant=variant)

    if variant == "clean":
        date_label = datetime.now(UTC).strftime("%B %d, %Y")
        subtitle = str(report.get("subtitle") or "").strip()
        if subtitle.lower() == title.lower():
            subtitle = ""
        blocks = _strip_leading_duplicate_h1(parse_markdown(body_md), title)
        sources = _clean_reference_sources(list(report.get("citations") or [])) if include_references else []
        return ExportDocument(
            title=title,
            meta="",
            blocks=blocks,
            sources=sources,
            subtitle=subtitle,
            author=_clean_opt_text(author),
            organization=_clean_opt_text(organization),
            version=_clean_opt_text(version, max_len=40),
            date_label=date_label,
            branded=False,
            sources_heading="References",
        )

    exported = datetime.now(UTC).strftime("%d %b %Y")
    suite = str(run.get("model_set") or run.get("mode") or "managed")
    meta = f"Deep Research Report    Exported {exported}    Suite: {suite}"
    blocks = _strip_leading_duplicate_h1(_strip_sources_blocks(parse_markdown(body_md)), title)
    return ExportDocument(
        title=title or "Deep Research Report",
        meta=meta,
        blocks=blocks,
        sources=_audit_sources(list(report.get("citations") or [])),
        branded=True,
        sources_heading="Sources",
    )


def export_filename(title: str, fmt: str, *, branded: bool = True) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:60].rstrip("-")
    clean_fmt = fmt.strip().lstrip(".").lower() or "md"
    if not branded:
        return f"{slug or 'document'}.{clean_fmt}"
    return f"kc-{slug or 'answer'}.{clean_fmt}"
