"""Managed cloud PDF parser adapters for Tier 1 (LlamaParse) and Tier 2 (Reducto).

Both communicate directly over `httpx.AsyncClient` (no heavy third-party SDK dependencies)
and normalize responses into `ParsedDocument` so the shared structural chunker produces
identical chunk shapes across all tiers.
"""
from __future__ import annotations

import asyncio
import json
import time
from typing import Any

import httpx

from src.kc.modules.ingestion.parsers.models import (
    ParsedDocument,
    ParsedPage,
    ParsedTable,
    format_markdown_table,
    parse_html_table,
    parse_markdown_table_block,
    safe_text,
)

LLAMAPARSE_POLL_TIMEOUT_SECONDS = 180.0
REDUCTO_REQUEST_TIMEOUT_SECONDS = 180.0


class CloudParserError(RuntimeError):
    """Raised when a managed PDF parser fails, times out, or rejects due to quota/credits."""

    def __init__(
        self,
        provider: str,
        message: str,
        *,
        status_code: int | None = None,
        quota_exceeded: bool = False,
    ) -> None:
        self.provider = provider
        self.status_code = status_code
        self.quota_exceeded = quota_exceeded
        super().__init__(f"[{provider}] {message}")


def _parse_table_content(raw_text: str, explicit_rows: list[list[Any]] | None = None) -> tuple[list[str], list[list[str]]] | None:
    if explicit_rows:
        norm = [[safe_text(c) for c in row] for row in explicit_rows if row and any(safe_text(c) for c in row)]
        if norm:
            return norm[0], norm[1:]

    stripped = raw_text.strip()
    if not stripped:
        return None

    if "<table" in stripped.lower() or "<tr" in stripped.lower():
        parsed_html = parse_html_table(stripped)
        if parsed_html is not None:
            return parsed_html

    parsed_md = parse_markdown_table_block(stripped.splitlines())
    if parsed_md is not None:
        return parsed_md
    return None


def _raise_for_http_error(provider: str, resp: httpx.Response, step: str) -> None:
    if resp.is_success:
        return
    code = resp.status_code
    detail = resp.text[:300].strip() if resp.text else resp.reason_phrase
    quota_flag = code in (402, 429) or "credit" in detail.lower() or "quota" in detail.lower()
    raise CloudParserError(
        provider,
        f"{step} failed with HTTP {code}: {detail}",
        status_code=code,
        quota_exceeded=quota_flag,
    )


def _extract_llamaparse_pages(payload: dict[str, Any]) -> list[ParsedPage]:
    """Normalize LlamaParse v2 `expand=markdown,items` (or `markdown_full`) payload into `ParsedPage`s."""
    root = payload.get("job") if isinstance(payload.get("job"), dict) else payload
    if not isinstance(root, dict):
        return []

    pages_by_no: dict[int, ParsedPage] = {}

    # 1. Per-page markdown (`markdown.pages` or top-level `pages`)
    md_section = payload.get("markdown") or root.get("markdown")
    md_pages: list[Any] = []
    if isinstance(md_section, dict) and isinstance(md_section.get("pages"), list):
        md_pages = md_section["pages"]
    elif isinstance(md_section, list):
        md_pages = md_section
    elif isinstance(payload.get("pages"), list):
        md_pages = payload["pages"]

    for idx, page_obj in enumerate(md_pages, start=1):
        if isinstance(page_obj, dict):
            page_no = int(page_obj.get("page_number") or page_obj.get("page") or idx)
            md_text = safe_text(page_obj.get("markdown") or page_obj.get("md") or page_obj.get("text"))
        else:
            page_no = idx
            md_text = safe_text(page_obj)
        pages_by_no[page_no] = ParsedPage(page_no=page_no, markdown=md_text)

    # Fallback: full markdown string
    if not pages_by_no:
        full_md = safe_text(
            payload.get("markdown_full")
            or root.get("markdown_full")
            or (md_section if isinstance(md_section, str) else "")
            or (payload.get("result", {}).get("markdown") if isinstance(payload.get("result"), dict) else "")
        )
        if full_md:
            pages_by_no[1] = ParsedPage(page_no=1, markdown=full_md)

    # 2. Structured items (`items.pages[].items[]`) for explicit tables
    items_section = payload.get("items") or root.get("items")
    item_pages: list[Any] = []
    if isinstance(items_section, dict) and isinstance(items_section.get("pages"), list):
        item_pages = items_section["pages"]
    elif isinstance(items_section, list):
        item_pages = items_section

    table_counter = 0
    for idx, item_page in enumerate(item_pages, start=1):
        if not isinstance(item_page, dict):
            continue
        page_no = int(item_page.get("page_number") or item_page.get("page") or idx)
        raw_items = item_page.get("items")
        if not isinstance(raw_items, list):
            # Some shapes put items flat in a list with `page` on each item
            raw_items = [item_page]
        for item in raw_items:
            if not isinstance(item, dict):
                continue
            itype = str(item.get("type") or "").lower()
            if itype != "table":
                continue
            raw_rows = item.get("rows") if isinstance(item.get("rows"), list) else None
            raw_md = safe_text(item.get("md") or item.get("markdown") or item.get("value"))
            parsed_tbl = _parse_table_content(raw_md, raw_rows)
            if parsed_tbl is None:
                continue
            cols, rows = parsed_tbl
            md_formatted = format_markdown_table(cols, rows)
            pg = pages_by_no.setdefault(page_no, ParsedPage(page_no=page_no, markdown=""))
            pg.tables.append(
                ParsedTable(
                    table_id=f"#/llamaparse/tables/{table_counter}",
                    page_no=page_no,
                    columns=cols,
                    rows=rows,
                    markdown=md_formatted,
                )
            )
            table_counter += 1

    return [pages_by_no[p] for p in sorted(pages_by_no.keys())]


async def parse_pdf_llamaparse(
    data: bytes,
    filename: str,
    *,
    api_key: str,
    tier: str = "cost_effective",
    base_url: str = "https://api.cloud.llamaindex.ai",
    expected_page_count: int = 1,
    poll_timeout_s: float = LLAMAPARSE_POLL_TIMEOUT_SECONDS,
    client: httpx.AsyncClient | None = None,
) -> ParsedDocument:
    """Tier 1 cloud PDF parser via LlamaParse v2 REST API."""
    headers = {
        "Authorization": f"Bearer {api_key}",
        "accept": "application/json",
    }
    own_client = client is None
    http = client or httpx.AsyncClient(base_url=base_url.rstrip("/"), timeout=60.0)
    try:
        # 1. Upload & kick off parse job (LlamaParse v2 requires JSON in the `configuration` multipart field)
        from src.kc.core.config import settings

        try:
            upload_resp = await http.post(
                "/api/v2/parse/upload",
                headers=headers,
                files={"file": (filename, data, "application/pdf")},
                data={
                    "configuration": json.dumps(
                        {"tier": tier, "version": settings.llamaparse_api_version}
                    )
                },
            )
        except httpx.HTTPError as exc:
            raise CloudParserError("llamaparse", f"upload network error: {exc}") from exc
        _raise_for_http_error("llamaparse", upload_resp, "upload")
        upload_json = upload_resp.json()
        job_id = upload_json.get("id") or (upload_json.get("job") or {}).get("id")
        if not job_id:
            raise CloudParserError("llamaparse", "upload response missing job id")

        # 2. Poll until completion
        deadline = time.monotonic() + poll_timeout_s
        poll_delay = 1.0
        while True:
            try:
                status_resp = await http.get(f"/api/v2/parse/{job_id}", headers=headers)
            except httpx.HTTPError as exc:
                raise CloudParserError("llamaparse", f"status poll error: {exc}") from exc
            _raise_for_http_error("llamaparse", status_resp, "status")
            status_json = status_resp.json()
            status_val = str(
                status_json.get("status") or (status_json.get("job") or {}).get("status") or ""
            ).upper()

            if status_val in ("SUCCESS", "COMPLETED"):
                break
            if status_val in ("ERROR", "FAILED", "CANCELLED"):
                err_msg = safe_text(
                    status_json.get("error_message")
                    or (status_json.get("job") or {}).get("error_message")
                    or status_val
                )
                raise CloudParserError("llamaparse", f"job ended with status {status_val}: {err_msg}")
            if time.monotonic() >= deadline:
                raise CloudParserError("llamaparse", f"job {job_id} timed out after {poll_timeout_s:.0f}s")

            await asyncio.sleep(poll_delay)
            poll_delay = min(3.0, poll_delay + 0.5)

        # 3. Retrieve normalized markdown + structured items
        try:
            result_resp = await http.get(
                f"/api/v2/parse/{job_id}",
                headers=headers,
                params={"expand": "markdown,items"},
            )
        except httpx.HTTPError as exc:
            raise CloudParserError("llamaparse", f"result fetch error: {exc}") from exc
        _raise_for_http_error("llamaparse", result_resp, "result")
        pages = _extract_llamaparse_pages(result_resp.json())
        if not pages:
            raise CloudParserError("llamaparse", "parsed result contained no pages or text")

        return ParsedDocument(
            filename=filename,
            page_count=max(expected_page_count, len(pages)),
            pages=pages,
            doc_kind="other",
            parser_tier="llamaparse",
        )
    finally:
        if own_client:
            await http.aclose()


def _extract_reducto_pages(result_obj: dict[str, Any]) -> list[ParsedPage]:
    """Normalize Reducto `result.chunks[].blocks[]` into ordered `ParsedPage` objects."""
    chunks = result_obj.get("chunks")
    if not isinstance(chunks, list):
        return []

    page_parts: dict[int, list[str]] = {}
    page_tables: dict[int, list[ParsedTable]] = {}
    table_counter = 0

    for chunk in chunks:
        if not isinstance(chunk, dict):
            continue
        blocks = chunk.get("blocks")
        if isinstance(blocks, list) and blocks:
            for block in blocks:
                if not isinstance(block, dict):
                    continue
                bbox_raw = block.get("bbox")
                bbox: dict[str, Any] = bbox_raw if isinstance(bbox_raw, dict) else {}
                page_no = max(1, int(bbox.get("page") or 1))
                btype = str(block.get("type") or "").strip().lower()
                content = safe_text(block.get("content") or block.get("text"))
                if not content and btype != "table":
                    continue

                if btype in ("title", "section header", "header"):
                    prefix = "#" if btype == "title" else "##"
                    page_parts.setdefault(page_no, []).append(f"{prefix} {content}")
                elif btype == "table":
                    explicit_rows = None
                    tbl_meta = block.get("table")
                    if isinstance(tbl_meta, dict) and isinstance(tbl_meta.get("rows"), list):
                        explicit_rows = tbl_meta["rows"]
                    parsed_tbl = _parse_table_content(content, explicit_rows)
                    if parsed_tbl is not None:
                        cols, rows = parsed_tbl
                        md_tbl = format_markdown_table(cols, rows)
                        page_tables.setdefault(page_no, []).append(
                            ParsedTable(
                                table_id=f"#/reducto/tables/{table_counter}",
                                page_no=page_no,
                                columns=cols,
                                rows=rows,
                                markdown=md_tbl,
                            )
                        )
                        table_counter += 1
                    elif content:
                        page_parts.setdefault(page_no, []).append(content)
                elif btype == "list item":
                    line = content if content.startswith(("-", "*", "•")) else f"- {content}"
                    page_parts.setdefault(page_no, []).append(line)
                elif btype in ("page header", "page footer"):
                    continue
                else:
                    page_parts.setdefault(page_no, []).append(content)
        else:
            fallback_content = safe_text(chunk.get("content"))
            if fallback_content:
                page_parts.setdefault(1, []).append(fallback_content)

    all_page_nos = sorted(set(page_parts.keys()) | set(page_tables.keys()))
    return [
        ParsedPage(
            page_no=pno,
            markdown="\n\n".join(page_parts.get(pno, [])),
            tables=page_tables.get(pno, []),
        )
        for pno in all_page_nos
    ]


async def parse_pdf_reducto(
    data: bytes,
    filename: str,
    *,
    api_key: str,
    model: str = "r-1",
    base_url: str = "https://platform.reducto.ai",
    expected_page_count: int = 1,
    timeout_s: float = REDUCTO_REQUEST_TIMEOUT_SECONDS,
    client: httpx.AsyncClient | None = None,
) -> ParsedDocument:
    """Tier 2 cloud PDF parser via Reducto REST API (`/upload` -> `/parse`)."""
    headers = {"Authorization": f"Bearer {api_key}"}
    own_client = client is None
    http = client or httpx.AsyncClient(base_url=base_url.rstrip("/"), timeout=timeout_s)
    try:
        # 1. Upload file
        try:
            upload_resp = await http.post(
                "/upload",
                headers=headers,
                files={"file": (filename, data, "application/pdf")},
            )
        except httpx.HTTPError as exc:
            raise CloudParserError("reducto", f"upload network error: {exc}") from exc
        _raise_for_http_error("reducto", upload_resp, "upload")
        upload_json = upload_resp.json()
        file_id = safe_text(upload_json.get("file_id"))
        if not file_id:
            raise CloudParserError("reducto", "upload response missing file_id")
        doc_input = file_id if file_id.startswith("reducto://") else f"reducto://{file_id}"

        # 2. Parse document
        try:
            parse_resp = await http.post(
                "/parse",
                headers=headers,
                json={"input": doc_input, "settings": {"model": model}},
            )
        except httpx.HTTPError as exc:
            raise CloudParserError("reducto", f"parse network error: {exc}") from exc
        _raise_for_http_error("reducto", parse_resp, "parse")
        parse_json = parse_resp.json()

        result_obj = parse_json.get("result")
        if not isinstance(result_obj, dict):
            raise CloudParserError("reducto", "parse response missing result payload")

        if result_obj.get("type") == "url" and result_obj.get("url"):
            try:
                dl_resp = await http.get(str(result_obj["url"]))
            except httpx.HTTPError as exc:
                raise CloudParserError("reducto", f"result download error: {exc}") from exc
            _raise_for_http_error("reducto", dl_resp, "result_download")
            result_obj = dl_resp.json()

        pages = _extract_reducto_pages(result_obj)
        if not pages:
            raise CloudParserError("reducto", "parsed result contained no chunks or text")

        usage = parse_json.get("usage") if isinstance(parse_json.get("usage"), dict) else {}
        reported_pages = int(usage.get("num_pages") or 0)
        return ParsedDocument(
            filename=filename,
            page_count=max(expected_page_count, reported_pages, len(pages)),
            pages=pages,
            doc_kind="other",
            parser_tier="reducto",
        )
    finally:
        if own_client:
            await http.aclose()
