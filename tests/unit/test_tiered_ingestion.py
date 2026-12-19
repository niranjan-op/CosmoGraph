"""Unit tests for the tiered document ingestion pipeline (Smart Skip, LlamaParse, Reducto, Local+Vision, Quotas)."""
from __future__ import annotations

import io
from datetime import date
from typing import Any

import httpx
import openpyxl
import pytest
from docx import Document
from fpdf import FPDF
from PIL import Image

from src.kc.core.config import settings
from src.kc.modules.ingestion import images
from src.kc.modules.ingestion.parsers import (
    chunker_core,
    ingestion,
    local_formats,
    pdf_cloud,
    pdf_local,
    router,
)
from src.kc.modules.ingestion.parsers.models import (
    ParsedDocument,
    ParsedPage,
    ParsedTable,
    PdfComplexityReport,
)
from src.kc.modules.usage import parser_quota


def _make_png(width: int, height: int, color: tuple[int, int, int] = (40, 120, 200)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buf, format="PNG")
    return buf.getvalue()


def _make_text_only_pdf(lines: list[str]) -> bytes:
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 18)
    pdf.cell(0, 10, "Architecture Overview", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", size=11)
    for line in lines:
        pdf.multi_cell(0, 6, line)
        pdf.ln(2)
    return bytes(pdf.output())


def _make_pdf_with_image() -> bytes:
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=11)
    pdf.multi_cell(0, 6, "System topology diagram shown below for service routing and queue ingestion.")
    img_stream = io.BytesIO(_make_png(240, 180))
    pdf.image(img_stream, x=20, y=40, w=80, h=60)
    return bytes(pdf.output())


def _make_pdf_with_vector_diagram() -> bytes:
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=11)
    pdf.multi_cell(0, 6, "Vector architecture diagram with boxes and connecting arrows.")
    # Draw >= 40 vector primitives (rectangles + connector lines) simulating a diagram
    for idx in range(25):
        x = 15 + (idx % 5) * 32
        y = 35 + (idx // 5) * 28
        pdf.rect(x, y, 22, 14)
        pdf.line(x + 22, y + 7, x + 30, y + 7)
    return bytes(pdf.output())


def test_parse_txt_splits_paragraphs_and_deduplicates():
    raw = b"# Overview\nFirst paragraph about Auth.\n\nSecond paragraph about Postgres.\n\n# Overview\nFirst paragraph about Auth."
    parsed = local_formats.parse_txt(raw, "notes.txt", "doc-txt", max_chars=40)

    assert parsed["page_count"] == 1
    chunks = parsed["chunks"]
    assert len(chunks) == 2
    assert chunks[0]["kind"] == "text"
    assert "First paragraph about Auth." in chunks[0]["text"]
    assert chunks[0]["ordinal"] == 0
    assert chunks[1]["ordinal"] == 1


def test_parse_csv_repeats_headers_and_stores_table_payload():
    csv_lines = ["service,port,protocol"] + [f"svc-{i},{8000 + i},grpc" for i in range(65)]
    raw = "\n".join(csv_lines).encode("utf-8")

    parsed = local_formats.parse_csv(raw, "services.csv", "doc-csv", rows_per_chunk=30)

    chunks = parsed["chunks"]
    assert len(chunks) == 3  # 30 + 30 + 5 rows
    for c in chunks:
        assert c["kind"] == "table"
        assert "service | port | protocol" in c["text"]
        assert c["payload"]["table"]["columns"] == ["service", "port", "protocol"]
    assert len(chunks[0]["payload"]["table"]["rows"]) == 30
    assert len(chunks[2]["payload"]["table"]["rows"]) == 5


async def test_parse_markdown_extracts_headings_tables_and_skips_toc():
    md = (
        b"# Table of Contents\n"
        b"1. Intro ...... 1\n"
        b"2. Database ...... 3\n\n"
        b"# **Architecture**\n"
        b"## Database\n"
        b"Primary storage is Postgres with pgvector.\n\n"
        b"<table><thead><tr><th>Service</th><th>Target</th><th>Port</th></tr></thead>"
        b"<tbody><tr><td>Auth</td><td>Postgres</td><td>5432</td></tr></tbody></table>\n"
    )

    result = await router.parse_and_chunk(md, "design.md", "text/markdown", "doc-md-1")

    assert result["parser_tier"] == "local_markdown"
    chunks = result["chunks"]
    assert len(chunks) == 3  # TOC preserved (no dot-leader deletion) + 1 text chunk + 1 table chunk
    assert chunks[0]["heading_path"] == "Table of Contents"
    assert chunks[1]["kind"] == "text"
    assert chunks[1]["heading_path"] == "Architecture > Database"
    assert "<table" not in chunks[1]["text"]
    assert chunks[2]["kind"] == "table"
    assert "| Service | Target | Port |" in chunks[2]["text"]
    assert chunks[2]["payload"]["table"] == {"columns": ["Service", "Target", "Port"], "rows": [["Auth", "Postgres", "5432"]]}


async def test_parse_docx_extracts_headings_tables_and_non_decorative_images(monkeypatch):
    doc = Document()
    doc.add_heading("Platform Design", level=1)
    doc.add_heading("Services", level=2)
    doc.add_paragraph("Gateway routes traffic to Auth and Search.")
    tbl = doc.add_table(rows=2, cols=2)
    tbl.rows[0].cells[0].text = "Service"
    tbl.rows[0].cells[1].text = "Port"
    tbl.rows[1].cells[0].text = "Gateway"
    tbl.rows[1].cells[1].text = "8080"

    # Tiny icon (32x32) should be filtered out; diagram (200x160) should be sent to describe_image
    doc.add_picture(io.BytesIO(_make_png(32, 32, (200, 0, 0))))
    doc.add_picture(io.BytesIO(_make_png(200, 160, (0, 120, 220))))
    buf = io.BytesIO()
    doc.save(buf)

    described_calls: list[str] = []

    async def fake_describe_image(data: bytes, mime_type: str, filename: str):
        described_calls.append(filename)
        return images.ImageLabel(
            doc_kind="architecture_diagram",
            description="Gateway forwards requests to Auth.",
            mermaid="flowchart LR\n  Gateway --> Auth",
        )

    monkeypatch.setattr(chunker_core, "describe_image", fake_describe_image)

    result = await router.parse_and_chunk(
        buf.getvalue(),
        "platform.docx",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "doc-docx-1",
        storage_path="p1/platform.docx",
    )

    assert result["parser_tier"] == "local_docx"
    assert len(described_calls) == 1  # Tiny 32x32 icon skipped
    kinds = [c["kind"] for c in result["chunks"]]
    assert kinds == ["text", "table", "figure_context"]
    assert result["chunks"][1]["payload"]["table"] == {"columns": ["Service", "Port"], "rows": [["Gateway", "8080"]]}
    fig_chunk = result["chunks"][2]
    assert "Gateway forwards requests to Auth." in fig_chunk["embed_text"]
    assert "```mermaid" not in fig_chunk["embed_text"]
    assert "```mermaid\nflowchart LR" in fig_chunk["text"]


async def test_parse_xlsx_batches_sheets_into_table_chunks():
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Endpoints"
    ws.append(["Method", "Path", "Auth"])
    for idx in range(60):
        ws.append(["GET", f"/api/v1/item/{idx}", "Bearer"])
    buf = io.BytesIO()
    wb.save(buf)

    result = await router.parse_and_chunk(
        buf.getvalue(),
        "api.xlsx",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "doc-xlsx-1",
    )

    assert result["parser_tier"] == "local_xlsx"
    assert result["doc_kind"] == "table"
    table_chunks = [c for c in result["chunks"] if c["kind"] == "table"]
    assert len(table_chunks) == 2  # 50 + 10 rows
    assert table_chunks[0]["heading_path"] == "Endpoints"
    assert table_chunks[0]["payload"]["table"]["columns"] == ["Method", "Path", "Auth"]
    assert len(table_chunks[0]["payload"]["table"]["rows"]) == 50
    assert len(table_chunks[1]["payload"]["table"]["rows"]) == 10


def test_pdf_smart_skip_classifies_text_only_vs_images_vs_vector_diagrams():
    text_pdf = _make_text_only_pdf(
        [
            "Knowledge Cartographer indexes project specifications and architecture notes for fast retrieval.",
            "Every document is chunked cleanly by section heading and stored with pgvector embeddings.",
        ]
    )
    simple_report = pdf_local.inspect_pdf_complexity(text_pdf)
    assert simple_report.page_count == 1
    assert simple_report.is_simple_text_only is True
    assert simple_report.reasons == []

    img_pdf = _make_pdf_with_image()
    img_report = pdf_local.inspect_pdf_complexity(img_pdf)
    assert img_report.is_simple_text_only is False
    assert img_report.raster_image_pages == [1]

    vec_pdf = _make_pdf_with_vector_diagram()
    vec_report = pdf_local.inspect_pdf_complexity(vec_pdf)
    assert vec_report.is_simple_text_only is False
    assert vec_report.diagram_pages == [1]


async def test_router_smart_skips_text_only_pdf_with_zero_cloud_calls(monkeypatch):
    text_pdf = _make_text_only_pdf(
        [
            "This is a pure text design specification with zero images, tables, or vector diagrams.",
            "Smart skip should parse this locally using pdfplumber without burning cloud credits.",
        ]
    )
    monkeypatch.setattr(settings, "pdf_smart_skip_enabled", True)
    monkeypatch.setattr(settings, "llamaparse_api_key", "lp-test-key")
    monkeypatch.setattr(settings, "reducto_api_key", "rd-test-key")

    cloud_called = False

    async def fail_if_called(*args, **kwargs):
        nonlocal cloud_called
        cloud_called = True
        raise AssertionError("Cloud parser must not be called for simple text-only PDFs")

    monkeypatch.setattr(router, "parse_pdf_llamaparse", fail_if_called)
    monkeypatch.setattr(router, "parse_pdf_reducto", fail_if_called)
    monkeypatch.setattr(router, "reserve_parser_quota", fail_if_called)

    result = await router.parse_and_chunk(
        text_pdf, "simple.pdf", "application/pdf", "doc-simple-pdf", user_uuid="user-1"
    )

    assert not cloud_called
    assert result["parser_tier"] == "local_smart_skip"
    assert len(result["chunks"]) >= 1
    assert any("Smart skip should parse this locally" in c["text"] for c in result["chunks"])


async def test_router_cascade_llamaparse_error_refunds_and_falls_back_to_reducto(monkeypatch):
    complex_report = PdfComplexityReport(
        page_count=4,
        is_simple_text_only=False,
        reasons=["vector_diagram_pages=[2]"],
        diagram_pages=[2],
    )
    monkeypatch.setattr(router, "inspect_pdf_complexity", lambda _data: complex_report)
    monkeypatch.setattr(settings, "llamaparse_api_key", "lp-secret-123")
    monkeypatch.setattr(settings, "llamaparse_tier", "cost_effective")
    monkeypatch.setattr(settings, "reducto_api_key", "rd-secret-456")
    monkeypatch.setattr(settings, "reducto_model", "r-1")

    reserved: list[tuple[str, int]] = []
    refunded: list[str] = []

    async def fake_reserve(provider, *, user_uuid, amount, session=None):
        reserved.append((provider, amount))
        return parser_quota.ParserQuotaReservation(
            provider=provider,
            kind="llamaparse_credits" if provider == "llamaparse" else "reducto_micros",
            window_day=date(2026, 12, 1),
            user_uuid=user_uuid,
            amount=amount,
        )

    async def fake_refund(reservation, *, session=None):
        refunded.append(reservation.provider)
        reservation.refunded = True
        return True

    async def fail_llamaparse(*args, **kwargs):
        raise pdf_cloud.CloudParserError("llamaparse", "quota exceeded", status_code=402, quota_exceeded=True)

    async def ok_reducto(*args, **kwargs):
        return ParsedDocument(
            filename="arch.pdf",
            page_count=4,
            pages=[
                ParsedPage(
                    page_no=2,
                    markdown="## Topology\nGateway routes to Worker.",
                    tables=[
                        ParsedTable(
                            table_id="#/reducto/tables/0",
                            page_no=2,
                            columns=["Component", "Role"],
                            rows=[["Gateway", "Ingress"]],
                        )
                    ],
                )
            ],
            parser_tier="reducto",
        )

    monkeypatch.setattr(router, "reserve_parser_quota", fake_reserve)
    monkeypatch.setattr(router, "refund_parser_quota", fake_refund)
    monkeypatch.setattr(router, "parse_pdf_llamaparse", fail_llamaparse)
    monkeypatch.setattr(router, "parse_pdf_reducto", ok_reducto)

    result = await router.parse_and_chunk(
        b"%PDF-1.7 complex", "arch.pdf", "application/pdf", "doc-cascade-1", user_uuid="user-1"
    )

    # 4 pages * 3 credits/page = 12 credits; 4 pages * $0.01 = 40,000 micros
    assert reserved == [("llamaparse", 12), ("reducto", 40_000)]
    assert refunded == ["llamaparse"]
    assert result["parser_tier"] == "reducto"
    assert len(result["chunks"]) == 2
    assert result["chunks"][1]["kind"] == "table"
    assert result["chunks"][1]["payload"]["table"] == {"columns": ["Component", "Role"], "rows": [["Gateway", "Ingress"]]}


async def test_router_cascade_falls_back_to_tier3_vision_when_both_quotas_exhausted(monkeypatch):
    vec_pdf = _make_pdf_with_vector_diagram()
    monkeypatch.setattr(settings, "llamaparse_api_key", "lp-key")
    monkeypatch.setattr(settings, "reducto_api_key", "rd-key")

    async def deny_quota(provider, *, user_uuid, amount, session=None):
        return None

    described: list[str] = []

    async def fake_describe_image(data: bytes, mime_type: str, filename: str):
        described.append(filename)
        return images.ImageLabel(
            doc_kind="architecture_diagram",
            description="Five tiers of boxes connected left to right.",
            mermaid="flowchart LR\n  A --> B",
        )

    monkeypatch.setattr(router, "reserve_parser_quota", deny_quota)
    monkeypatch.setattr(chunker_core, "describe_image", fake_describe_image)

    result = await router.parse_and_chunk(
        vec_pdf, "diagram.pdf", "application/pdf", "doc-tier3-1", storage_path="p1/diagram.pdf", user_uuid="user-1"
    )

    assert result["parser_tier"] == "local_vision_fallback"
    assert len(described) == 1
    assert any(c["kind"] == "figure_context" and "```mermaid\nflowchart LR" in c["text"] for c in result["chunks"])


class _InMemoryQuotaSession:
    """In-memory mock AsyncSession supporting atomic savepoints for `parser_quota` tests."""

    def __init__(self) -> None:
        self.usage: dict[tuple[str, str, date, str], int] = {}

    def begin_nested(self):
        session = self

        class _Savepoint:
            def __init__(self) -> None:
                self._snapshot: dict[tuple[str, str, date, str], int] = {}

            async def __aenter__(self):
                self._snapshot = dict(session.usage)
                return self

            async def __aexit__(self, exc_type, exc, tb):
                if exc_type is not None:
                    session.usage = self._snapshot
                return False

        return _Savepoint()

    async def execute(self, stmt, params: dict[str, Any] | None = None):
        sql = " ".join(str(stmt).split())
        p = params or {}

        class _Res:
            def __init__(self, val: Any = None) -> None:
                self._val = val

            def scalar_one_or_none(self):
                return self._val

            def scalar_one(self):
                return self._val

        if "INSERT INTO usage" in sql:
            key = (p["st"], p["sid"], p["day"], p["kind"])
            cur = self.usage.get(key, 0)
            nxt = cur + int(p["amt"])
            if nxt > int(p["cap"]):
                return _Res(None)
            self.usage[key] = nxt
            return _Res(nxt)

        if "UPDATE usage SET used = GREATEST(0, used - :amt)" in sql:
            key = (p["st"], p["sid"], p["day"], p["kind"])
            if key in self.usage:
                self.usage[key] = max(0, self.usage[key] - int(p["amt"]))
            return _Res(None)

        if "SELECT coalesce(" in sql:
            key = (p["st"], p["sid"], p["day"], p["kind"])
            return _Res(self.usage.get(key, 0))

        return _Res(None)


async def test_parser_quota_enforces_user_and_global_caps_atomically_and_refunds(monkeypatch):
    sess = _InMemoryQuotaSession()
    monkeypatch.setattr(settings, "llamaparse_global_monthly_credits", 500)
    monkeypatch.setattr(settings, "llamaparse_user_monthly_credits", 400)
    monkeypatch.setattr(parser_quota, "utc_month_start", lambda: date(2026, 12, 1))

    # User A consumes 300 credits -> succeeds (user A: 300/400, global: 300/500)
    res_a = await parser_quota.reserve_parser_quota("llamaparse", user_uuid="u-a", amount=300, session=sess)  # type: ignore[arg-type]
    assert res_a is not None

    # User A asks for 150 more -> exceeds user cap (450 > 400); global MUST stay at 300
    denied_user = await parser_quota.reserve_parser_quota("llamaparse", user_uuid="u-a", amount=150, session=sess)  # type: ignore[arg-type]
    assert denied_user is None
    assert sess.usage[("global", "global", date(2026, 12, 1), "llamaparse_credits")] == 300

    # User B asks for 250 -> passes user cap (250 <= 400) but exceeds global (550 > 500) -> rolls back user B too!
    denied_global = await parser_quota.reserve_parser_quota("llamaparse", user_uuid="u-b", amount=250, session=sess)  # type: ignore[arg-type]
    assert denied_global is None
    assert ("user", "u-b", date(2026, 12, 1), "llamaparse_credits") not in sess.usage
    assert sess.usage[("global", "global", date(2026, 12, 1), "llamaparse_credits")] == 300

    # Refunding User A restores both buckets and is idempotent
    assert await parser_quota.refund_parser_quota(res_a, session=sess) is True  # type: ignore[arg-type]
    assert await parser_quota.refund_parser_quota(res_a, session=sess) is False  # type: ignore[arg-type]
    assert sess.usage[("user", "u-a", date(2026, 12, 1), "llamaparse_credits")] == 0
    assert sess.usage[("global", "global", date(2026, 12, 1), "llamaparse_credits")] == 0


async def test_llamaparse_and_reducto_http_adapters():
    # 1. Mock LlamaParse v2 lifecycle: upload -> PENDING -> SUCCESS -> expand=markdown,items
    poll_count = 0

    def lp_handler(request: httpx.Request) -> httpx.Response:
        nonlocal poll_count
        if request.method == "POST" and request.url.path == "/api/v2/parse/upload":
            body_text = request.content.decode("utf-8", errors="ignore")
            assert 'name="configuration"' in body_text
            assert '"tier": "cost_effective"' in body_text
            return httpx.Response(200, json={"id": "pjb-123", "status": "PENDING"})
        if request.method == "GET" and request.url.path == "/api/v2/parse/pjb-123":
            if request.url.params.get("expand"):
                return httpx.Response(
                    200,
                    json={
                        "markdown": {"pages": [{"page_number": 1, "markdown": "# Spec\nGateway overview."}]},
                        "items": {
                            "pages": [
                                {
                                    "page_number": 1,
                                    "items": [{"type": "table", "rows": [["K", "V"], ["Timeout", "30s"]]}],
                                }
                            ]
                        },
                    },
                )
            poll_count += 1
            return httpx.Response(200, json={"id": "pjb-123", "status": "SUCCESS"})
        return httpx.Response(404)

    async with httpx.AsyncClient(base_url="https://api.cloud.llamaindex.ai", transport=httpx.MockTransport(lp_handler)) as client:
        lp_doc = await pdf_cloud.parse_pdf_llamaparse(
            b"%PDF-1.7", "spec.pdf", api_key="lp-test", tier="cost_effective", client=client
        )

    assert poll_count == 1
    assert lp_doc.parser_tier == "llamaparse"
    assert len(lp_doc.pages) == 1
    assert lp_doc.pages[0].tables[0].columns == ["K", "V"]

    # 2. Mock Reducto lifecycle: /upload -> /parse (inline chunks + blocks)
    def rd_handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/upload":
            return httpx.Response(200, json={"file_id": "abc-999"})
        if request.method == "POST" and request.url.path == "/parse":
            return httpx.Response(
                200,
                json={
                    "job_id": "job-1",
                    "usage": {"num_pages": 2, "credits": 2.0},
                    "result": {
                        "type": "full",
                        "chunks": [
                            {
                                "content": "Combined",
                                "blocks": [
                                    {"type": "Title", "content": "API Architecture", "bbox": {"page": 1}},
                                    {"type": "Text", "content": "Services communicate over gRPC.", "bbox": {"page": 1}},
                                    {
                                        "type": "Table",
                                        "content": "<table><tr><th>Svc</th><th>Lang</th></tr><tr><td>API</td><td>Python</td></tr></table>",
                                        "bbox": {"page": 2},
                                    },
                                ],
                            }
                        ],
                    },
                },
            )
        return httpx.Response(404)

    async with httpx.AsyncClient(base_url="https://platform.reducto.ai", transport=httpx.MockTransport(rd_handler)) as client:
        rd_doc = await pdf_cloud.parse_pdf_reducto(b"%PDF-1.7", "api.pdf", api_key="rd-test", model="r-1", client=client)

    assert rd_doc.parser_tier == "reducto"
    assert rd_doc.page_count == 2
    assert "# API Architecture" in rd_doc.pages[0].markdown
    assert rd_doc.pages[1].tables[0].columns == ["Svc", "Lang"]
    assert rd_doc.pages[1].tables[0].rows == [["API", "Python"]]

    # 3. Verify HTTP 402 raises CloudParserError(quota_exceeded=True)
    async with httpx.AsyncClient(
        base_url="https://platform.reducto.ai",
        transport=httpx.MockTransport(lambda _req: httpx.Response(402, text="Insufficient credits")),
    ) as client:
        with pytest.raises(pdf_cloud.CloudParserError) as exc_info:
            await pdf_cloud.parse_pdf_reducto(b"%PDF-1.7", "api.pdf", api_key="rd-test", client=client)
        assert exc_info.value.quota_exceeded is True


async def test_ingestion_chunker_forwards_user_uuid_and_stores_chunks(monkeypatch):
    executed_sql: list[tuple[str, dict]] = []
    captured_parse_kwargs: dict[str, Any] = {}

    class FakeResult:
        def __init__(self, row=None):
            self._row = row

        def mappings(self):
            return self

        def first(self):
            return self._row

    class FakeSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def execute(self, stmt, params=None):
            sql = str(stmt).strip()
            executed_sql.append((sql, params or {}))
            if "SELECT filename" in sql:
                return FakeResult(
                    {
                        "filename": "spec.pdf",
                        "mime_type": "application/pdf",
                        "size_bytes": 1024,
                        "storage_path": "p1/d1.pdf",
                    }
                )
            return FakeResult()

        async def commit(self):
            executed_sql.append(("COMMIT", {}))

    async def fake_parse_and_chunk(data, fn, mt, doc_uuid, storage_path=None, user_uuid=None):
        captured_parse_kwargs["user_uuid"] = user_uuid
        captured_parse_kwargs["storage_path"] = storage_path
        return {
            "page_count": 4,
            "doc_kind": "other",
            "description": "Parsed spec.pdf (2 chunks)",
            "chunks": [
                {
                    "chunk_id": "c1",
                    "ordinal": 0,
                    "kind": "text",
                    "heading_path": "Intro",
                    "page_start": 1,
                    "page_end": 1,
                    "text": "Hello world",
                    "embed_text": "Hello world",
                    "text_hash": "h1",
                    "payload": {},
                },
                {
                    "chunk_id": "c2",
                    "ordinal": 1,
                    "kind": "table",
                    "heading_path": "Limits",
                    "page_start": 2,
                    "page_end": 2,
                    "text": "| A | B |",
                    "embed_text": "Limits: A is B",
                    "text_hash": "h2",
                    "payload": {"table": {"columns": ["A"], "rows": [["B"]]}},
                },
            ],
        }

    monkeypatch.setattr(ingestion, "SessionLocal", lambda: FakeSession())
    monkeypatch.setattr(ingestion, "download_file", lambda path: _async_val(b"%PDF-1.7"))
    monkeypatch.setattr(ingestion, "parse_and_chunk", fake_parse_and_chunk)
    monkeypatch.setattr(ingestion, "embed_document", lambda text: _async_val([0.1] * 768))
    graph_synced: list[str] = []

    async def fake_extract_graph(**kwargs):
        graph_synced.append(kwargs["doc_uuid"])
        return {"nodes_processed": 1, "edges_processed": 0, "synced": 1}

    monkeypatch.setattr(ingestion, "extract_and_sync_document_graph", fake_extract_graph)
    monkeypatch.setattr(ingestion, "_check_cancel", lambda job_id: _async_val(None))
    monkeypatch.setattr(ingestion, "set_job_stage", lambda job_id, stage: _async_val(None))
    monkeypatch.setattr(ingestion, "set_job_stage_and_check_cancel", lambda job_id, stage: _async_val(False))
    monkeypatch.setattr(ingestion, "describe_document", lambda filename, chunks, fallback: _async_val(fallback))

    await ingestion.chunker({"job_id": 1, "project_uuid": "p1", "user_uuid": "u1", "doc_uuid": "d1"})

    assert captured_parse_kwargs["user_uuid"] == "u1"
    inserts = [p for sql, p in executed_sql if "INSERT INTO chunks" in sql]
    assert len(inserts) == 1
    assert isinstance(inserts[0], dict) and inserts[0]["chunk_ids"] == ["c1", "c2"]
    updates = [p for sql, p in executed_sql if "UPDATE documents" in sql and "status = 'ready'" in sql]
    assert len(updates) == 1
    assert updates[0]["page_count"] == 4
    assert graph_synced == ["d1"]


async def _async_val(v):
    return v
