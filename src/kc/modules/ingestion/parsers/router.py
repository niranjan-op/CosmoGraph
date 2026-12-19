"""Tiered document parsing router: Smart Skip -> LlamaParse -> Reducto -> Local + Vision LLM.

- Non-PDF formats (`.txt`, `.csv`, `.md`, `.docx`, `.xlsx`) always parse locally at 0 API credits.
- PDFs run a fast local pre-flight (`inspect_pdf_complexity`):
  - Text-only / simple PDFs -> Smart Skip directly to local `pdfplumber` (0 credits).
  - Complex PDFs (embedded images, vector architecture diagrams, tables, multi-column, or scans):
    1. Tier 1: LlamaParse (global monthly pool + per-user monthly credit cap)
    2. Tier 2: Reducto (fallback when LlamaParse quota exhausted or errors; global + per-user USD pool)
    3. Tier 3: Local `pdfplumber` + `pypdfium2` + existing `describe_image` Vision LLM (always available)
"""
from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any

from src.kc.core.config import settings
from src.kc.core.llm import register_secret_for_redaction, scrub_secrets
from src.kc.modules.ingestion.parsers.chunker_core import build_chunks_from_document
from src.kc.modules.ingestion.parsers.local_formats import (
    parse_csv,
    parse_docx_doc,
    parse_markdown_doc,
    parse_txt,
    parse_xlsx_doc,
)
from src.kc.modules.ingestion.parsers.models import ParsedDocument, PdfComplexityReport
from src.kc.modules.ingestion.parsers.pdf_cloud import (
    CloudParserError,
    parse_pdf_llamaparse,
    parse_pdf_reducto,
)
from src.kc.modules.ingestion.parsers.pdf_local import (
    inspect_and_maybe_parse_simple_pdf,
    inspect_pdf_complexity,
    parse_pdf_local,
)
from src.kc.modules.usage.parser_quota import (
    llamaparse_credits_for_pages,
    reducto_micros_for_pages,
    refund_parser_quota,
    reserve_parser_quota,
)

logger = logging.getLogger(__name__)


async def _parse_pdf_tiered(
    data: bytes,
    filename: str,
    *,
    user_uuid: str | None = None,
) -> ParsedDocument:
    use_single_pass = (
        settings.pdf_smart_skip_enabled
        and getattr(inspect_pdf_complexity, "__module__", None) == "src.kc.modules.ingestion.parsers.pdf_local"
        and getattr(parse_pdf_local, "__module__", None) == "src.kc.modules.ingestion.parsers.pdf_local"
    )
    if use_single_pass:
        complexity, simple_doc = await asyncio.to_thread(
            inspect_and_maybe_parse_simple_pdf,
            data,
            filename,
            allow_smart_skip=True,
        )
        if simple_doc is not None:
            logger.info(
                "PDF smart-skip -> single-pass local parser (%s, %d pages, text-only)",
                filename,
                complexity.page_count,
            )
            return simple_doc
    else:
        complexity = await asyncio.to_thread(inspect_pdf_complexity, data)

        # Smart Skip: clean text-only PDFs bypass cloud parsers completely (0 credits).
        if settings.pdf_smart_skip_enabled and complexity.is_simple_text_only:
            logger.info(
                "PDF smart-skip -> local parser (%s, %d pages, text-only)",
                filename,
                complexity.page_count,
            )
            return await asyncio.to_thread(
                parse_pdf_local,
                data,
                filename,
                complexity=complexity,
                include_vision_crops=False,
                parser_tier="local_smart_skip",
            )

    logger.info(
        "PDF requires complex parsing (%s, %d pages): %s",
        filename,
        complexity.page_count,
        ", ".join(complexity.reasons) or "smart_skip_disabled",
    )

    # Tier 1: LlamaParse (global monthly credits + per-user monthly credits)
    lp_key = (settings.llamaparse_api_key or "").strip()
    if lp_key:
        register_secret_for_redaction(lp_key)
        credits_needed = llamaparse_credits_for_pages(complexity.page_count, settings.llamaparse_tier)
        reservation = await reserve_parser_quota(
            "llamaparse",
            user_uuid=user_uuid,
            amount=credits_needed,
        )
        if reservation is not None:
            try:
                return await parse_pdf_llamaparse(
                    data,
                    filename,
                    api_key=lp_key,
                    tier=settings.llamaparse_tier,
                    base_url=settings.llamaparse_base_url,
                    expected_page_count=complexity.page_count,
                )
            except (CloudParserError, Exception) as exc:
                from src.kc.modules.ingestion.parsers.parse import JobCancelledError
                from src.kc.modules.usage.budget import AppShutdownError

                if isinstance(exc, (JobCancelledError, AppShutdownError)):
                    await refund_parser_quota(reservation)
                    raise
                logger.warning(
                    "Tier-1 LlamaParse failed for %s (%s); refunding %d credits and falling back to Tier 2",
                    filename,
                    scrub_secrets(str(exc)),
                    credits_needed,
                )
                await refund_parser_quota(reservation)
        else:
            logger.info(
                "Tier-1 LlamaParse quota exhausted/denied for %s (%d credits); falling back to Tier 2",
                filename,
                credits_needed,
            )

    # Tier 2: Reducto (global grant pool + per-user budget cap)
    rd_key = (settings.reducto_api_key or "").strip()
    if rd_key:
        register_secret_for_redaction(rd_key)
        micros_needed = reducto_micros_for_pages(complexity.page_count, settings.reducto_model)
        reservation = await reserve_parser_quota(
            "reducto",
            user_uuid=user_uuid,
            amount=micros_needed,
        )
        if reservation is not None:
            try:
                return await parse_pdf_reducto(
                    data,
                    filename,
                    api_key=rd_key,
                    model=settings.reducto_model,
                    base_url=settings.reducto_base_url,
                    expected_page_count=complexity.page_count,
                )
            except (CloudParserError, Exception) as exc:
                from src.kc.modules.ingestion.parsers.parse import JobCancelledError
                from src.kc.modules.usage.budget import AppShutdownError

                if isinstance(exc, (JobCancelledError, AppShutdownError)):
                    await refund_parser_quota(reservation)
                    raise
                logger.warning(
                    "Tier-2 Reducto failed for %s (%s); refunding reservation and falling back to Tier 3",
                    filename,
                    scrub_secrets(str(exc)),
                )
                await refund_parser_quota(reservation)
        else:
            logger.info(
                "Tier-2 Reducto budget exhausted/denied for %s; falling back to Tier 3",
                filename,
            )

    # Tier 3: Local pdfplumber + pypdfium2 + Vision LLM (`describe_image`) fallback
    logger.info("Tier-3 local + vision PDF parser active for %s (%d pages)", filename, complexity.page_count)
    return await asyncio.to_thread(
        parse_pdf_local,
        data,
        filename,
        complexity=complexity,
        include_vision_crops=True,
        parser_tier="local_vision_fallback",
    )


async def parse_and_chunk(
    data: bytes,
    filename: str,
    mime_type: str,
    doc_uuid: str,
    storage_path: str | None = None,
    user_uuid: str | None = None,
) -> dict[str, Any]:
    """Parse any supported non-image document and return normalized chunks."""
    ext = Path(filename or "").suffix.lower()
    mime = (mime_type or "").lower()

    # Match explicit file extensions BEFORE generic `text/plain` MIME so `.md`/`.csv` uploaded as `text/plain` keep structure.
    if ext == ".csv" or mime == "text/csv":
        return parse_csv(data, filename, doc_uuid)
    if ext == ".md" or mime == "text/markdown":
        parsed_doc = parse_markdown_doc(data, filename)
    elif (
        ext == ".docx"
        or mime == "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    ):
        parsed_doc = await asyncio.to_thread(parse_docx_doc, data, filename)
    elif (
        ext == ".xlsx"
        or mime == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    ):
        parsed_doc = await asyncio.to_thread(parse_xlsx_doc, data, filename)
    elif ext == ".pdf" or mime == "application/pdf":
        parsed_doc = await _parse_pdf_tiered(data, filename, user_uuid=user_uuid)
    elif ext == ".txt" or mime == "text/plain":
        return parse_txt(data, filename, doc_uuid)
    else:
        raise ValueError(f"Unsupported document format: filename={filename!r}, mime_type={mime_type!r}")

    return await build_chunks_from_document(parsed_doc, doc_uuid, storage_path=storage_path)
