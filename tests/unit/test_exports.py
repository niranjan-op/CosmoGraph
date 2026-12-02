"""Agent answer parsing, Markdown -> DOCX/PDF export, and the export endpoint."""
from __future__ import annotations

import io
import uuid
from typing import Any

import pytest
from docx import Document
from fastapi.testclient import TestClient

from src.kc.modules.chat import agent
from src.kc.modules.exports import (
    MessageNotExportableError,
    build_message_export,
    export_filename,
    render_docx,
    render_pdf,
)
from src.kc.modules.exports.markdown_model import (
    CodeBlock,
    Heading,
    ListBlock,
    Paragraph,
    Quote,
    Table,
    parse_markdown,
)

RICH_MARKDOWN = """\
**Cloud SQL** replaced the VM-hosted Postgres in `D026` — it cut ops work “significantly”.

## Trade-offs

| Option | Cost / month | Ops load |
|:--|--:|:-:|
| VM Postgres | 18 | High |
| Cloud SQL | 42 | Low |

### Migration steps

1. Export with `pg_dump`
2. Restore:
   ```bash
   pg_restore -d kc dump.sql
   ```
3. Cut over → verify

- Nested parent
  - Nested child with a [link](https://cloud.google.com/sql) and ~~old~~ text

> Cloud SQL is the current decision.

<script>alert(1)</script>

---

Final line.
"""

ANSWER_ID = str(uuid.uuid4())


def _detail(status: str = "answered", msg_type: str = "ai", content: str = RICH_MARKDOWN) -> dict:
    return {
        "title": "Database choices",
        "messages": [
            {"message_uuid": str(uuid.uuid4()), "type": "human", "status": "answered",
             "content": "Why did we move to Cloud SQL?", "citations": []},
            {
                "message_uuid": ANSWER_ID,
                "type": msg_type,
                "status": status,
                "content": content,
                "model": "gemini-3.1-flash-lite",
                "citations": [
                    {"source_kind": "chunk", "source_id": "c1", "filename": "arch.md",
                     "heading_path": "Infra > DB", "page_label": "p. 3"},
                    {"source_kind": "node", "source_id": "n1", "filename": "Decision: D026",
                     "heading_path": "Knowledge Graph > Why > Decision", "page_label": "agreed"},
                    {"source_kind": "url", "source_id": "https://cloud.google.com/sql",
                     "filename": "https://cloud.google.com/sql"},
                ],
            },
        ],
    }


# --- answer contract -----------------------------------------------------------------------


def test_parse_answer_with_valid_citation_block():
    parsed = agent.parse_answer_with_citations(
        '## Answer\n\nBody text.\n\n<citations>{"chunk_ids": ["c1"], "node_uuids": ["n1"], '
        '"urls": ["https://x.example"]}</citations>\n'
    )
    assert parsed.answer == "## Answer\n\nBody text."
    assert parsed.cited_chunk_ids == ["c1"]
    assert parsed.cited_node_uuids == ["n1"]
    assert parsed.cited_urls == ["https://x.example"]


def test_parse_answer_without_block_keeps_everything():
    parsed = agent.parse_answer_with_citations("Just an answer with `code`.")
    assert parsed.answer == "Just an answer with `code`."
    assert parsed.cited_chunk_ids == []


@pytest.mark.parametrize(
    "tail",
    [
        "<citations>{not json}</citations>",
        '<citations>{"chunk_ids": ["c1"]',  # cut off at the output token cap
        "<citations>[1, 2]</citations>",
    ],
)
def test_parse_answer_with_broken_block_drops_citations_not_answer(tail):
    parsed = agent.parse_answer_with_citations(f"Long answer.\n\n{tail}")
    assert parsed.answer == "Long answer."
    assert parsed.cited_chunk_ids == [] and parsed.cited_urls == []


def test_parse_answer_ignores_non_string_ids():
    parsed = agent.parse_answer_with_citations(
        'A.\n<citations>{"chunk_ids": ["c1", null, {"x": 1}, "  "], "node_uuids": "n1"}</citations>'
    )
    assert parsed.cited_chunk_ids == ["c1"]
    assert parsed.cited_node_uuids == []


def test_tool_budget_raised_to_eight():
    assert agent.MAX_TOOL_CALLS_PER_TURN == 8


async def test_openrouter_forwards_max_output_tokens(monkeypatch):
    from src.kc.core import openrouter

    captured: dict = {}

    class FakeResp:
        status_code = 200

        def json(self):
            return {"choices": [{"message": {"content": "ok"}}], "usage": {}}

    class FakeHttp:
        def __init__(self, **_kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_a):
            return False

        async def post(self, _url, headers=None, json=None):
            captured.update(json or {})
            return FakeResp()

    monkeypatch.setattr(openrouter.httpx, "AsyncClient", FakeHttp)
    client = openrouter.OpenRouterClient(api_key="sk-or-test", default_model="a/b")
    await client.aio.interactions.create(
        model="a/b", input="hi", generation_config={"max_output_tokens": 40000}
    )
    assert captured["max_tokens"] == 40000


async def test_openrouter_enforces_wall_clock_timeout(monkeypatch):
    import asyncio

    from src.kc.core import openrouter

    closed = False

    class StallingHttp:
        def __init__(self, **_kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_a):
            nonlocal closed
            closed = True
            return False

        async def post(self, _url, headers=None, json=None):
            await asyncio.sleep(5)

    monkeypatch.setattr(openrouter.httpx, "AsyncClient", StallingHttp)
    client = openrouter.OpenRouterClient(
        api_key="sk-or-test", default_model="a/b", timeout_seconds=0.02
    )
    with pytest.raises(TimeoutError):
        await client.aio.interactions.create(model="a/b", input="hi")
    assert closed


async def test_openrouter_free_model_falls_back_on_429(monkeypatch):
    from src.kc.core import openrouter

    models_tried: list[str] = []

    class Resp429:
        status_code = 429
        text = '{"error":{"code":429,"message":"rate-limited upstream"}}'

        def json(self):
            return {"error": {"code": 429, "message": "rate-limited upstream"}}

    class RespOk:
        status_code = 200
        text = ""

        def json(self):
            return {"choices": [{"message": {"content": "fallback ok"}}], "usage": {}}

    class FallbackHttp:
        def __init__(self, **_kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_a):
            return False

        async def post(self, _url, headers=None, json=None):
            requested = str((json or {}).get("model") or "")
            models_tried.append(requested)
            if requested == "baidu/ernie-5.5-flash-preview:free":
                return Resp429()
            return RespOk()

    monkeypatch.setattr(openrouter.httpx, "AsyncClient", FallbackHttp)
    client = openrouter.OpenRouterClient(
        api_key="sk-or-test", default_model="nvidia/nemotron-3.5-super-vl:free"
    )
    res = await client.aio.interactions.create(
        model="baidu/ernie-5.5-flash-preview:free", input="hi"
    )
    assert models_tried == [
        "baidu/ernie-5.5-flash-preview:free",
        "nvidia/nemotron-3.5-lightning:free",
    ]
    assert res.output_text == "fallback ok"
    assert res.model == "nvidia/nemotron-3.5-lightning:free"


async def test_openrouter_429_exhausted_maps_to_http_429(monkeypatch):
    from fastapi import HTTPException

    import main
    from src.kc.core import openrouter

    class Always429Resp:
        status_code = 429
        text = '{"error":{"code":429,"message":"rate-limited upstream"}}'

        def json(self):
            return {"error": {"code": 429, "message": "rate-limited upstream"}}

    class Always429Http:
        def __init__(self, **_kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_a):
            return False

        async def post(self, _url, headers=None, json=None):
            return Always429Resp()

    monkeypatch.setattr(openrouter.httpx, "AsyncClient", Always429Http)
    client = openrouter.OpenRouterClient(
        api_key="sk-or-test", default_model="nvidia/nemotron-3.5-super-vl:free"
    )
    with pytest.raises(openrouter.OpenRouterError) as exc_info:
        await client.aio.interactions.create(
            model="baidu/ernie-5.5-flash-preview:free", input="hi"
        )
    exc = exc_info.value
    assert exc.status_code == 429
    assert exc.user_message and "rate-limited upstream" in exc.user_message

    with pytest.raises(HTTPException) as http_exc:
        main._raise_domain_http_error(exc)
    assert http_exc.value.status_code == 429
    detail: Any = http_exc.value.detail
    assert isinstance(detail, dict)
    assert detail["code"] == "UPSTREAM_RATE_LIMITED"


async def test_openrouter_free_model_falls_back_on_timeout(monkeypatch):
    from src.kc.core import openrouter

    models_tried: list[str] = []
    payloads_sent: list[dict] = []

    class RespOk:
        status_code = 200
        text = ""

        def json(self):
            return {"choices": [{"message": {"content": "lightning ok"}}], "usage": {}}

    class TimeoutFallbackHttp:
        def __init__(self, **_kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_a):
            return False

        async def post(self, _url, headers=None, json=None):
            payload = dict(json or {})
            payloads_sent.append(payload)
            requested = str(payload.get("model") or "")
            models_tried.append(requested)
            if requested == "nvidia/nemotron-3-ultra-550b-a55b:free":
                raise TimeoutError("simulated upstream stall")
            return RespOk()

    monkeypatch.setattr(openrouter.httpx, "AsyncClient", TimeoutFallbackHttp)
    client = openrouter.OpenRouterClient(
        api_key="sk-or-test", default_model="nvidia/nemotron-3.5-lightning:free"
    )
    res = await client.aio.interactions.create(
        model="nvidia/nemotron-3-ultra-550b-a55b:free",
        input="hi",
        generation_config={"max_output_tokens": 40000, "reasoning_effort": "high"},
    )
    assert models_tried == [
        "nvidia/nemotron-3-ultra-550b-a55b:free",
        "nvidia/nemotron-3.5-lightning:free",
    ]
    assert payloads_sent[0]["reasoning"] == {"effort": "medium", "exclude": True}
    assert payloads_sent[1]["reasoning"] == {"enabled": False}
    assert payloads_sent[1]["max_tokens"] <= 8192
    assert res.output_text == "lightning ok"
    assert res.model == "nvidia/nemotron-3.5-lightning:free"


async def test_timeout_not_retried_and_maps_to_504():
    from fastapi import HTTPException

    import main
    from src.kc.core import llm

    attempts = 0

    async def always_times_out():
        nonlocal attempts
        attempts += 1
        raise TimeoutError("stalled")

    with pytest.raises(TimeoutError):
        await llm.call_with_retries(always_times_out, max_attempts=3)
    assert attempts == 1

    with pytest.raises(HTTPException) as http_exc:
        main._raise_domain_http_error(TimeoutError("stalled"))
    assert http_exc.value.status_code == 504
    detail: Any = http_exc.value.detail
    assert isinstance(detail, dict)
    assert detail["code"] == "UPSTREAM_TIMEOUT"


# --- markdown model ------------------------------------------------------------------------


def test_parse_markdown_builds_expected_blocks():
    blocks = parse_markdown(RICH_MARKDOWN)
    kinds = [type(b).__name__ for b in blocks]
    assert kinds[:3] == ["Paragraph", "Heading", "Table"]
    table = next(b for b in blocks if isinstance(b, Table))
    assert table.aligns == ["left", "right", "center"]
    assert len(table.rows) == 2 and table.column_count == 3
    ordered = next(b for b in blocks if isinstance(b, ListBlock) and b.ordered)
    assert any(isinstance(child, CodeBlock) for child in ordered.items[1])
    nested = next(b for b in blocks if isinstance(b, ListBlock) and not b.ordered)
    inner = next(c for c in nested.items[0] if isinstance(c, ListBlock))
    inner_first = inner.items[0][0]
    assert isinstance(inner_first, Paragraph)
    link_runs = [r for r in inner_first.runs if r.link]
    assert link_runs and link_runs[0].link == "https://cloud.google.com/sql"
    assert any(isinstance(b, Quote) for b in blocks)
    assert any(isinstance(b, Heading) and b.level == 3 for b in blocks)


def test_parse_markdown_drops_unsafe_links_and_keeps_html_as_text():
    blocks = parse_markdown("[click](javascript:alert(1))\n\n<b>bold?</b>")
    first, second = blocks[0], blocks[1]
    assert isinstance(first, Paragraph) and isinstance(second, Paragraph)
    assert all(r.link is None for r in first.runs)
    assert "<b>bold?</b>" in "".join(r.text for r in second.runs)


# --- export building + rendering -----------------------------------------------------------


def test_build_message_export_uses_question_as_title_and_maps_sources():
    doc = build_message_export(_detail(), ANSWER_ID)
    assert doc.title == "Why did we move to Cloud SQL?"
    assert "Database choices" in doc.meta and "gemini-3.1-flash-lite" in doc.meta
    assert [s.label for s in doc.sources] == ["arch.md", "Decision: D026", "https://cloud.google.com/sql"]
    assert doc.sources[0].detail == "Infra > DB, p. 3"
    assert doc.sources[2].url == "https://cloud.google.com/sql"


@pytest.mark.parametrize("status,msg_type", [("pending", "ai"), ("failed", "ai"), ("answered", "human")])
def test_build_message_export_rejects_unfinished_messages(status, msg_type):
    with pytest.raises(MessageNotExportableError):
        build_message_export(_detail(status=status, msg_type=msg_type), ANSWER_ID)


def test_build_message_export_unknown_message():
    with pytest.raises(LookupError):
        build_message_export(_detail(), str(uuid.uuid4()))


def test_export_filename_slug():
    assert export_filename("Why did we move to Cloud SQL?", "pdf") == "kc-why-did-we-move-to-cloud-sql.pdf"
    assert export_filename("???", "docx") == "kc-answer.docx"


def test_render_docx_round_trip():
    data = render_docx(build_message_export(_detail(), ANSWER_ID))
    doc = Document(io.BytesIO(data))
    text = "\n".join(p.text for p in doc.paragraphs)
    headings = [
        p.text for p in doc.paragraphs if p.style is not None and (p.style.name or "").startswith("Heading")
    ]
    assert "Trade-offs" in headings and "Migration steps" in headings and "Sources" in headings
    assert "pg_restore -d kc dump.sql" in text
    assert "<script>alert(1)</script>" in text  # literal text, never markup
    assert len(doc.tables) == 1
    assert [c.text for c in doc.tables[0].rows[0].cells] == ["Option", "Cost / month", "Ops load"]
    assert "[1] arch.md — Infra > DB, p. 3" in text


def test_render_pdf_produces_valid_document():
    data = render_pdf(build_message_export(_detail(), ANSWER_ID))
    assert data.startswith(b"%PDF")
    assert data.rstrip().endswith(b"%%EOF")
    assert len(data) > 2000


def test_render_pdf_handles_long_and_wide_content():
    wide = "| " + " | ".join(f"c{i}" for i in range(14)) + " |\n|" + "--|" * 14 + "\n| " + " | ".join(
        "x" * 30 for _ in range(14)
    ) + " |\n"
    long_body = "\n\n".join(f"Paragraph {i} " + "lorem ipsum " * 40 for i in range(60))
    data = render_pdf(build_message_export(_detail(content=wide + "\n" + long_body), ANSWER_ID))
    assert data.startswith(b"%PDF")


def test_render_pdf_latin1_fallback(monkeypatch):
    from src.kc.modules.exports import pdf_renderer

    monkeypatch.setattr(pdf_renderer, "_unicode_font_files", lambda: None)
    data = render_pdf(build_message_export(_detail(), ANSWER_ID))
    assert data.startswith(b"%PDF")


# --- endpoint ------------------------------------------------------------------------------


@pytest.fixture
def export_client(monkeypatch):
    import main
    from src.kc.core.auth import get_current_user
    from src.kc.core.db import get_session

    state: dict = {"detail": _detail(), "member": True}

    async def fake_member(_session, *, project_uuid, user_uuid, require_write=False):
        if not state["member"]:
            raise main.HTTPException(403, "Not a project member")
        return "owner"

    async def fake_detail(_session, **_kw):
        if isinstance(state["detail"], Exception):
            raise state["detail"]
        return state["detail"]

    async def override_user():
        return {"user_uuid": str(uuid.uuid4())}

    async def override_session():
        yield object()

    monkeypatch.setattr(main, "_ensure_member", fake_member)
    monkeypatch.setattr(main, "get_conversation_detail", fake_detail)
    main.app.dependency_overrides[get_current_user] = override_user
    main.app.dependency_overrides[get_session] = override_session
    try:
        yield TestClient(main.app), state
    finally:
        main.app.dependency_overrides.clear()


def _url(message_id: str = ANSWER_ID, fmt: str = "pdf") -> str:
    return f"/projects/{uuid.uuid4()}/conversations/{uuid.uuid4()}/messages/{message_id}/export?format={fmt}"


def test_export_endpoint_pdf_and_docx(export_client):
    client, _ = export_client
    pdf = client.get(_url(fmt="pdf"))
    assert pdf.status_code == 200
    assert pdf.headers["content-type"] == "application/pdf"
    assert 'filename="kc-why-did-we-move-to-cloud-sql.pdf"' in pdf.headers["content-disposition"]
    assert pdf.content.startswith(b"%PDF")

    docx = client.get(_url(fmt="docx"))
    assert docx.status_code == 200
    assert docx.headers["content-type"].startswith("application/vnd.openxmlformats")
    assert Document(io.BytesIO(docx.content)).tables


def test_export_endpoint_errors(export_client):
    client, state = export_client
    assert client.get(_url(fmt="txt")).status_code == 422
    assert client.get(_url(message_id=str(uuid.uuid4()))).status_code == 404

    state["detail"] = _detail(status="pending")
    assert client.get(_url()).status_code == 409

    state["detail"] = PermissionError("Private conversation belongs to another user")
    assert client.get(_url()).status_code == 403

    state["member"] = False
    assert client.get(_url()).status_code == 403


async def test_agent_turn_emits_live_trace_events(monkeypatch):
    from types import SimpleNamespace

    from src.kc.modules.chat import byok
    from src.kc.modules.graph import read_tools
    from src.kc.modules.search import graph_rag

    async def fake_retrieve(**_kw):
        return {
            "chunks": [
                {
                    "chunk_id": "c1",
                    "doc_uuid": "d1",
                    "heading_path": "DB",
                    "page_start": 1,
                    "page_end": 1,
                    "text": "Postgres stores source records.",
                    "score": 0.9,
                }
            ],
            "graph": {"nodes": [], "relationships": [], "evidence_by_node": {}, "graph_source": "neo4j"},
            "embed_queries": 1,
        }

    async def fake_tool(_name, _args, **_kw):
        return (
            {
                "nodes": [{"node_uuid": "n1", "name": "Cloud SQL"}],
                "edges": [{"type": "READS"}],
                "graph_source": "neo4j",
            },
            0,
        )

    async def empty_allowed(*_a, **_kw):
        return set()

    from langchain_core.messages import AIMessage
    from tests.unit.fakes import ScriptedChatModel

    scripted = ScriptedChatModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[
                    {"name": "analyze_impact", "args": {"node_uuid": "n-cloud-sql"}, "id": "call-imp-1"}
                ],
                usage_metadata={"input_tokens": 20, "output_tokens": 10, "total_tokens": 30},
            ),
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "submit_answer",
                        "args": {
                            "answer": "Cloud SQL holds core tables.",
                            "cited_chunk_ids": [],
                            "cited_node_uuids": [],
                            "cited_urls": [],
                            "uses_project_facts": False,
                        },
                        "id": "call-sub-1",
                    }
                ],
                usage_metadata={"input_tokens": 40, "output_tokens": 15, "total_tokens": 55},
            ),
        ]
    )

    monkeypatch.setattr(graph_rag, "_execute_bound_tool", fake_tool)
    monkeypatch.setattr(read_tools, "get_allowed_node_ids", empty_allowed)
    monkeypatch.setattr(agent, "chat_model_for_request", lambda **kw: (scripted, "nvidia/nemotron-3.5-lightning:free"))

    emitted: list[dict] = []
    res = await agent.run_agentic_turn(
        project_uuid=str(uuid.uuid4()),
        user_uuid=str(uuid.uuid4()),
        query="What breaks if we change Cloud SQL?",
        mode="managed",
        use_tools=True,
        on_trace=lambda step: emitted.append(step),
    )

    pairs = [(s["id"], s.get("status")) for s in emitted]
    assert ("tr-plan-1", "running") in pairs
    assert ("tr-plan-1", None) in pairs
    assert ("tr-tool-1", "running") in pairs
    assert ("tr-tool-1", None) in pairs
    tool_done = next(s for s in emitted if s["id"] == "tr-tool-1" and s.get("status") is None)
    assert "impact analysis" in tool_done["title"].lower()
    assert "neo4j" not in tool_done["title"].lower()
    assert "postgres" not in tool_done["title"].lower()
    assert all(s.get("status") != "running" for s in res["trace_steps"])


async def test_messages_stream_endpoint_emits_trace_and_done_events(monkeypatch):
    import json

    import httpx

    import main
    from src.kc.core.auth import get_current_user
    from src.kc.core.db import get_session
    from src.kc.core.openrouter import OpenRouterError

    proj_id = str(uuid.uuid4())
    convo_id = str(uuid.uuid4())
    user_id = str(uuid.uuid4())

    class StreamFakeSession:
        async def commit(self):
            pass

        async def rollback(self):
            pass

    async def override_user():
        return {"user_uuid": user_id, "email": "dev@example.com"}

    async def override_sess():
        yield StreamFakeSession()

    async def fake_member(*_a, **_kw):
        return "owner"

    async def fake_convo(*_a, **_kw):
        return {"convo_uuid": convo_id}

    mode_flag = {"fail": False}

    async def fake_turn(**kwargs):
        cb = kwargs.get("on_trace")
        if cb:
            await cb({"id": "tr-hybrid", "kind": "rag_hybrid", "status": "running", "title": "Searching sources"})
            await cb({"id": "tr-tool-1", "kind": "reasoning", "title": "Ran multi-hop impact analysis (neo4j)"})
        if mode_flag["fail"]:
            raise OpenRouterError("upstream 429", status_code=429, user_message="Model rate-limited")
        return {
            "answer": "Streamed answer.",
            "trace_steps": [{"id": "tr-tool-1", "kind": "reasoning", "title": "Ran multi-hop impact analysis (neo4j)"}],
            "citations": {"chunk_ids": [], "node_uuids": [], "urls": []},
            "citation_details": [],
        }

    monkeypatch.setattr(main, "_ensure_member", fake_member)
    monkeypatch.setattr(main, "get_accessible_conversation", fake_convo)
    monkeypatch.setattr(main, "run_agentic_turn", fake_turn)
    monkeypatch.setattr(main.query_rate_limiter, "allow", lambda _u: True)
    main.app.dependency_overrides[get_current_user] = override_user
    main.app.dependency_overrides[get_session] = override_sess
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app), base_url="http://test"
        ) as client:
            resp = await client.post(
                f"/projects/{proj_id}/conversations/{convo_id}/messages/stream",
                json={"query": "Inspect blast radius", "mode": "managed"},
            )
            assert resp.status_code == 200
            assert resp.headers["content-type"].startswith("text/event-stream")
            assert "event: trace" in resp.text
            assert "Ran multi-hop impact analysis (neo4j)" in resp.text
            assert "event: done" in resp.text
            done_line = next(
                line for line in resp.text.splitlines() if line.startswith("data: ") and "Streamed answer." in line
            )
            assert json.loads(done_line[6:])["answer"] == "Streamed answer."

            mode_flag["fail"] = True
            err_resp = await client.post(
                f"/projects/{proj_id}/conversations/{convo_id}/messages/stream",
                json={"query": "Inspect blast radius", "mode": "managed"},
            )
            assert err_resp.status_code == 200
            assert "event: error" in err_resp.text
            err_line = next(
                line for line in err_resp.text.splitlines() if line.startswith("data: ") and "UPSTREAM_RATE_LIMITED" in line
            )
            assert json.loads(err_line[6:])["status"] == 429
    finally:
        main.app.dependency_overrides.clear()


def test_humanize_answer_references_cleans_abbreviated_hex_and_duplicate_coords():
    from src.kc.modules.chat.citations import humanize_answer_references

    doc_id = "e69824e8-1111-4444-8888-000000000001"
    chunk_a = "a7467fc4-2222-4444-8888-000000000002"
    chunk_b = "7ecebfee-3333-4444-8888-000000000003"
    hex32 = "2fefb439cb1a32d540f3d6112f8222f2"
    shown_chunks = {
        chunk_a: {"chunk_id": chunk_a, "doc_uuid": doc_id, "page_start": 10, "page_end": 10, "para_start": 2, "para_end": 2},
        chunk_b: {"chunk_id": chunk_b, "doc_uuid": doc_id, "page_start": 12, "page_end": 12, "para_start": 5, "para_end": 5},
    }
    docs_meta = {doc_id: {"doc_uuid": doc_id, "filename": "final.pdf"}}

    sample = (
        "Platform (doc e69824e8, chunks a7467fc4, 7ecebfee). "
        "Decision ((final.pdf, pp. 23–24, ¶ 40), pp. 23–24, ¶ 40). "
        f"Gap [(source_chunk_id={hex32} (final.pdf))]. "
        "Note (; final.pdf, p. 6, ¶ 55)."
    )
    cleaned = humanize_answer_references(sample, shown_chunks=shown_chunks, docs_meta=docs_meta)
    assert "e69824e8" not in cleaned
    assert "a7467fc4" not in cleaned
    assert hex32 not in cleaned
    assert "source_chunk_id" not in cleaned
    assert "(final.pdf, p. 10, ¶ 2; final.pdf, p. 12, ¶ 5)" in cleaned
    assert cleaned.count("pp. 23–24, ¶ 40") == 1
    assert "(final.pdf)" in cleaned
    assert "(; " not in cleaned


async def test_research_report_synthesis_retries_and_humanizes(monkeypatch):
    from types import SimpleNamespace

    from src.kc.core.openrouter import OpenRouterClient
    from src.kc.modules.research import service as research_svc

    doc_uuid = "d1111111-1111-4444-8888-000000000001"
    chunk_uuid = "c2222222-2222-4444-8888-000000000002"
    docs_meta = {doc_uuid: {"doc_uuid": doc_uuid, "filename": "architecture.pdf"}}
    chunks = [
        {
            "chunk_id": chunk_uuid,
            "doc_uuid": doc_uuid,
            "heading_path": "Database",
            "page_start": 4,
            "page_end": 4,
            "para_start": 3,
            "para_end": 3,
            "text": "Postgres replaces Redis for jobs.",
        }
    ]

    or_client = OpenRouterClient(api_key="sk-or-test", default_model="nvidia/nemotron-3.5-lightning:free")
    calls: list[dict] = []

    async def fake_post(model: str, system_instruction: str | None = None, input=None, generation_config=None, **_kw):
        calls.append({"model": model, "input": input, "generation_config": generation_config, "sys": system_instruction})
        if len(calls) == 1:
            return SimpleNamespace(output_text=f"Uses Postgres [chunk_id={chunk_uuid}].", usage=None)
        if len(calls) == 2:
            # First final report synthesis fails/empty -> triggers retry
            return SimpleNamespace(output_text="", usage=None)
        return SimpleNamespace(
            output_text="## Executive Summary\nGrounded report (architecture.pdf, p. 4, ¶ 3).\n\n## Breaking Down Every Point in Detail\nAll points explained.",
            usage=None,
        )

    monkeypatch.setattr(or_client.aio.interactions, "create", fake_post)

    step_note = await research_svc._synthesize_step_summary(
        llm_client=or_client,
        model="nvidia/nemotron-3.5-lightning:free",
        sub_question="What DB is used?",
        chunks=chunks,
        graph={"nodes": [], "relationships": [], "evidence_by_node": {}},
        web_results=[],
        docs_meta=docs_meta,
    )
    assert chunk_uuid not in step_note
    assert "architecture.pdf, p. 4, ¶ 3" in step_note
    assert "architecture.pdf" in str(calls[0]["input"])
    assert calls[0]["generation_config"]["reasoning_effort"] == "none"

    report_res = await research_svc._synthesize_final_report(
        llm_client=or_client,
        model="nvidia/nemotron-3.5-lightning:free",
        question="# Audit Project\nLong multi-line prompt instructions...",
        plan={"findings": [{"step_index": 0, "sub_question": "Q1", "summary": step_note}], "shown_chunks": {chunk_uuid: chunks[0]}, "shown_nodes": {}, "shown_urls": {}},
        allowed_doc_set={doc_uuid},
        excluded_docs=set(),
        docs_meta=docs_meta,
    )
    assert len(calls) == 3
    assert "## Executive Summary" in report_res["report"]

    # When both primary and retry calls fail, heading uses short single line only
    async def always_empty(**_kw):
        return SimpleNamespace(output_text="", usage=None)

    monkeypatch.setattr(or_client.aio.interactions, "create", always_empty)
    fallback_res = await research_svc._synthesize_final_report(
        llm_client=or_client,
        model="nvidia/nemotron-3.5-lightning:free",
        question="# Audit All Sources\nSecond line details",
        plan={"findings": [{"step_index": 0, "sub_question": "Q1", "summary": step_note}], "shown_chunks": {chunk_uuid: chunks[0]}, "shown_nodes": {}, "shown_urls": {}},
        allowed_doc_set={doc_uuid},
        excluded_docs=set(),
        docs_meta=docs_meta,
    )
    assert fallback_res["report"].startswith("# Audit All Sources\n\n### Step 1:")
