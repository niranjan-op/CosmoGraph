"""Unit & route tests for deliverables #1, #5, #10, #17, #19, and #20."""
from __future__ import annotations

from datetime import UTC, datetime
import json
from types import SimpleNamespace
import uuid

import httpx
import pytest

import main
from src.kc.core.auth import get_current_user
from src.kc.core.config import settings
from src.kc.core.db import get_session
from src.kc.modules.artifacts import service as artifacts_svc
from src.kc.modules.chat import agent, byok, prompts, titles
from src.kc.modules.exports import MEDIA_TYPES
from src.kc.modules.exports.markdown_model import ExportDocument, SourceRef, parse_markdown
from src.kc.modules.exports.txt_renderer import render_txt
from src.kc.modules.graph import analytics as graph_analytics, aura, neo4j_reads, read_tools
from src.kc.modules.search import graph_rag
from src.kc.modules.usage import service as usage_svc


class _ScalarRes:
    def __init__(self, *, one=None, one_or_none=None, mapping=None, mappings_list=None, scalars_list=None):
        self._one = one
        self._one_or_none = one_or_none
        self._mapping = mapping
        self._mappings_list = mappings_list or []
        self._scalars_list = scalars_list or []

    def scalar_one(self):
        return self._one

    def scalar_one_or_none(self):
        return self._one_or_none

    def mappings(self):
        return self

    def first(self):
        if self._mapping is not None:
            return self._mapping
        return self._mappings_list[0] if self._mappings_list else None

    def one(self):
        return self._mapping

    def all(self):
        return self._mappings_list if self._mappings_list else self._scalars_list

    def scalars(self):
        return self


# ---------------------------------------------------------------------------
# 1. Item #1 — Actual Usage & Limits API (`GET /usage`)
# ---------------------------------------------------------------------------


async def test_get_user_usage_summary_returns_actual_usage_limits_totals_and_resources(monkeypatch):
    user_id = str(uuid.uuid4())

    async def fake_cb_status(*, session=None):
        return {"shutdown": False, "budget": {"daily_budget_usd": 6.0, "spent_usd": 0.42}}

    monkeypatch.setattr(usage_svc, "get_circuit_breaker_status", fake_cb_status)

    class FullUsageSession:
        async def execute(self, stmt, params=None):
            sql = " ".join(str(stmt).split())
            if "FROM usage WHERE scope_type = 'user'" in sql:
                return _ScalarRes(
                    mappings_list=[
                        {"kind": "llm_call", "used": 12},
                        {"kind": "doc_upload", "used": 3},
                        {"kind": "web_search", "used": 4},
                        {"kind": "serp_search", "used": 6},
                    ]
                )
            if "FROM search_limits WHERE user_uuid" in sql:
                return _ScalarRes(mapping={"serp_per_hour": 15, "serp_per_day": 30, "serp_per_month": 180})
            if "FROM usage_events WHERE user_uuid = :u AND kind = 'serp_search'" in sql:
                return _ScalarRes(mapping={"used_hour": 2, "used_month": 41})
            if "FROM usage_events WHERE user_uuid = :u AND refunded_at IS NULL" in sql:
                return _ScalarRes(
                    mapping={
                        "llm_calls": 95,
                        "doc_uploads": 14,
                        "web_searches": 19,
                        "serp_searches": 55,
                    }
                )
            if "FROM messages m JOIN conversations c" in sql:
                return _ScalarRes(
                    mapping={
                        "today_input_tokens": 4200,
                        "today_output_tokens": 1800,
                        "total_input_tokens": 52000,
                        "total_output_tokens": 23000,
                        "today_messages_sent": 9,
                        "total_messages": 64,
                    }
                )
            if "FROM research_runs" in sql:
                return _ScalarRes(mapping={"total_runs": 5, "today_runs": 2, "active_runs": 1})
            if "FROM documents WHERE uploaded_by" in sql:
                return _ScalarRes(mapping={"total_docs": 11, "total_bytes": 2_500_000, "today_bytes": 450_000})
            if "total_artifacts" in sql and "total_conversations" in sql:
                return _ScalarRes(
                    mapping={
                        "total_artifacts": 7,
                        "today_artifacts": 2,
                        "total_conversations": 10,
                        "today_conversations": 3,
                    }
                )
            return _ScalarRes()

    summary = await usage_svc.get_user_usage_summary(FullUsageSession(), user_id)  # type: ignore[arg-type]

    assert summary["day"] == "today_utc"
    assert isinstance(summary["resets_at"], str) and "T" in summary["resets_at"]

    # Backward-compatible + expanded daily_used
    du = summary["daily_used"]
    assert du["llm_call"] == 12
    assert du["doc_upload"] == 3
    assert du["web_search"] == 4
    assert du["serp_search"] == 6
    assert du["deep_research_runs"] == 2
    assert du["llm_input_tokens"] == 4200
    assert du["llm_output_tokens"] == 1800
    assert du["llm_total_tokens"] == 6000
    assert du["artifacts_created"] == 2
    assert du["messages_sent"] == 9
    assert du["upload_bytes"] == 450_000

    # Expanded daily_limits
    dl = summary["daily_limits"]
    assert dl["llm_call"] == settings.user_daily_llm_calls
    assert dl["doc_upload"] == settings.user_daily_uploads
    assert dl["web_search"] == settings.user_daily_web_searches
    assert dl["serp_search"] == 30
    assert dl["active_research_runs"] == 1
    assert dl["max_messages_per_conversation"] == settings.chat_max_messages_per_conversation

    # Totals & structured resources[]
    totals = summary["totals"]
    assert totals["llm_calls"] == 95
    assert totals["llm_total_tokens"] == 75000
    assert totals["serp_used_hour"] == 2
    assert totals["serp_used_month"] == 41
    assert totals["deep_research_runs"] == 5
    assert totals["active_research_runs"] == 1
    assert totals["documents_uploaded"] == 14
    assert totals["storage_bytes"] == 2_500_000
    assert totals["artifacts_created"] == 7
    assert totals["conversations"] == 10
    assert totals["messages"] == 64

    resource_keys = {r["key"] for r in summary["resources"]}
    assert {
        "llm_call",
        "llm_tokens",
        "doc_upload",
        "storage_bytes",
        "web_search",
        "serp_search_day",
        "serp_search_hour",
        "serp_search_month",
        "deep_research",
        "artifacts",
        "conversations",
        "messages",
    }.issubset(resource_keys)


# ---------------------------------------------------------------------------
# 2. Item #5 — Cheap 1B/Small LLM Chat Title Generation & Fallback
# ---------------------------------------------------------------------------


async def test_chat_title_generation_openrouter_1b_fallback_and_sanitization(monkeypatch):
    from langchain_core.messages import AIMessage
    from tests.unit.fakes import ScriptedChatModel

    assert titles.is_default_conversation_title("New conversation") is True
    assert titles.is_default_conversation_title("How does the transactional outbox...", "How does the transactional outbox pattern prevent dual writes?") is True
    assert titles.is_default_conversation_title("Outbox Dual-Write Strategy", "How does the transactional outbox pattern prevent dual writes?") is False
    assert titles.sanitize_chat_title('Title: **"Distributed Outbox Reliability Guide."**', "fallback") == "Distributed Outbox Reliability Guide"
    assert titles.sanitize_chat_title("One Two Three Four Five Six", "fallback") == "One Two Three Four"
    assert "3 words" in titles.TITLE_SYSTEM_PROMPT and "4 words" in titles.TITLE_SYSTEM_PROMPT

    scripted = ScriptedChatModel(responses=[AIMessage(content='"Idempotent Outbox Architecture"')])
    gen = await titles.generate_conversation_title(
        user_query="Explain how our idempotent outbox handles retries",
        assistant_answer="Your write path uses an idempotency key...",
        model=scripted,
    )
    assert gen == "Idempotent Outbox Architecture"
    assert len(scripted.calls) == 1

    # Total upstream failure degrades cleanly to sanitized deterministic fallback (<= 4 words) without raising
    failing_model = ScriptedChatModel(responses=[TimeoutError("all models timed out")])
    fallback = await titles.generate_conversation_title(
        user_query="How do circuit breakers protect downstream payment APIs from cascading failures?",
        model=failing_model,
    )
    assert fallback == "How do circuit breakers"


# ---------------------------------------------------------------------------
# 3. Item #10 — Knowledge Base Graph Stats API + Zero Tech-Name Leaks
# ---------------------------------------------------------------------------


async def test_knowledge_base_stats_aura_and_postgres_fallback_with_zero_tech_leaks(monkeypatch):
    proj_id = str(uuid.uuid4())
    user_id = str(uuid.uuid4())

    class StatsSession:
        async def execute(self, stmt, params=None):
            sql = " ".join(str(stmt).split())
            if "SELECT role FROM project_members" in sql:
                return _ScalarRes(one_or_none="owner")
            if "FROM documents WHERE project_uuid" in sql:
                return _ScalarRes(
                    mapping={
                        "total_documents": 4,
                        "ready_documents": 3,
                        "total_pages": 28,
                        "total_size_bytes": 512_000,
                    }
                )
            if "FROM chunks c JOIN documents d" in sql:
                return _ScalarRes(mapping={"total_passages": 86})
            if "FROM artifacts WHERE project_uuid" in sql:
                return _ScalarRes(mapping={"total_artifacts": 2})
            if "FROM nodes WHERE project_uuid" in sql:
                return _ScalarRes(
                    mappings_list=[
                        {"node_type": "Decision", "cnt": 5},
                        {"node_type": "Module", "cnt": 8},
                    ]
                )
            if "FROM edges WHERE project_uuid" in sql:
                return _ScalarRes(
                    mappings_list=[
                        {"rel_type": "RELIES_ON", "cnt": 11},
                        {"rel_type": "SATISFIES", "cnt": 4},
                    ]
                )
            return _ScalarRes()

    # Case A: Aura configured and raises -> graceful fallback to primary store (`status='ready'`, zero crash)
    monkeypatch.setattr(graph_analytics, "is_aura_configured", lambda: True)

    async def broken_aura(_p):
        raise aura.AuraUnavailableError("Aura unreachable")

    monkeypatch.setattr(neo4j_reads, "neo4j_project_graph_stats", broken_aura)

    async def override_user():
        return {"user_uuid": user_id, "email": "dev@example.com"}

    async def override_sess():
        yield StatsSession()

    main.app.dependency_overrides[get_current_user] = override_user
    main.app.dependency_overrides[get_session] = override_sess
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as ac:
            resp = await ac.get(f"/projects/{proj_id}/knowledge-base/stats")
            assert resp.status_code == 200
            data = resp.json()
            assert data == {
                "project_uuid": proj_id,
                "total_nodes": 13,
                "total_relationships": 15,
                "node_types_count": 2,
                "node_types": {"Decision": 5, "Module": 8},
                "relationship_types": {"RELIES_ON": 11, "SATISFIES": 4},
                "total_passages": 86,
                "total_documents": 4,
                "ready_documents": 3,
                "total_pages": 28,
                "total_size_bytes": 512_000,
                "total_artifacts": 2,
                "graph_status": "ready",
            }
            dumped = json.dumps(data).lower()
            for forbidden in ("neo4j", "pgvector", "postgres", "postgresql", "vertex", "openrouter"):
                assert forbidden not in dumped

            # Case B: Aura configured and online -> returns synced stats
            async def healthy_aura(_p):
                return {
                    "total_nodes": 14,
                    "total_relationships": 17,
                    "node_types": {"Decision": 6, "Module": 8},
                    "relationship_types": {"RELIES_ON": 13, "SATISFIES": 4},
                }

            monkeypatch.setattr(neo4j_reads, "neo4j_project_graph_stats", healthy_aura)
            resp2 = await ac.get(f"/projects/{proj_id}/knowledge-base/stats")
            assert resp2.status_code == 200
            assert resp2.json()["graph_status"] == "synced"
            assert resp2.json()["total_nodes"] == 14
    finally:
        main.app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# 4. Items #5 & #17 — Agent `create_document` Tool + First-Turn `conversation_title`
# ---------------------------------------------------------------------------


async def test_agent_create_document_tool_and_first_turn_title_in_turn_response(monkeypatch):
    proj_id = str(uuid.uuid4())
    convo_id = str(uuid.uuid4())
    user_id = str(uuid.uuid4())
    doc_id = str(uuid.uuid4())
    art_id = str(uuid.uuid4())
    saved_titles: list[str] = []

    class TurnSession:
        async def commit(self):
            pass

        async def rollback(self):
            pass

        async def execute(self, stmt, params=None):
            sql = " ".join(str(stmt).split())
            p = params or {}
            if "FROM documents WHERE project_uuid = :p" in sql:
                return _ScalarRes(
                    mappings_list=[
                        {
                            "doc_uuid": doc_id,
                            "filename": "spec.pdf",
                            "doc_kind": "other",
                            "status": "ready",
                            "description": "Spec",
                            "page_count": 4,
                        }
                    ]
                )
            if "SELECT doc_uuid FROM conversation_excluded_sources" in sql:
                return _ScalarRes(scalars_list=[])
            if "SELECT c.summary" in sql or "FROM conversations c WHERE c.convo_uuid" in sql:
                return _ScalarRes(
                    mapping={
                        "summary": None,
                        "compacted_through_created_at": None,
                        "compacted_message_count": 0,
                        "total_messages": 0,
                    }
                )
            if "SELECT type, content FROM messages" in sql:
                return _ScalarRes(mappings_list=[])
            if "INSERT INTO messages" in sql:
                return _ScalarRes(one=str(uuid.uuid4()))
            if "SELECT title FROM conversations WHERE convo_uuid" in sql:
                return _ScalarRes(mapping={"title": "New conversation"})
            if "UPDATE conversations SET title = :t" in sql:
                saved_titles.append(str(p["t"]))
                return _ScalarRes()
            return _ScalarRes()

    async def fake_retrieve_context(**_kw):
        return {
            "chunks": [
                {"chunk_id": f"c{i}", "doc_uuid": doc_id, "heading_path": "Auth", "page_start": 2, "page_end": 2, "text": "mTLS auth flow", "score": 0.9}
                for i in range(4)
            ],
            "graph": {"nodes": [], "relationships": [], "evidence_by_node": {}, "graph_source": "postgres"},
            "embed_queries": 1,
        }

    async def fake_generate_artifact(_session, **kwargs):
        return {
            "artifact_uuid": art_id,
            "project_uuid": kwargs["project_uuid"],
            "convo_uuid": kwargs.get("convo_uuid"),
            "type": "other",
            "title": kwargs["title"] or "mTLS Security Brief",
            "status": "draft",
            "format": kwargs["preferred_format"],
            "preferred_format": kwargs["preferred_format"],
            "version": 1,
            "current_version": 1,
            "content": "# mTLS Security Brief\n\nGrounded summary.",
            "source_refs": {"chunk_ids": ["c0"], "node_uuids": [], "preferred_format": kwargs["preferred_format"]},
            "model": "gemini-3.1-flash-lite",
            "mode": "managed",
        }

    monkeypatch.setattr(graph_rag, "retrieve_context", fake_retrieve_context)
    from src.kc.core import models as models_mod

    monkeypatch.setattr(read_tools, "get_allowed_node_ids", lambda *_a, **_kw: _async_val(set()))
    monkeypatch.setattr(artifacts_svc, "generate_project_artifact", fake_generate_artifact)
    monkeypatch.setattr(agent, "check_and_consume_quota", lambda *_a, **_kw: _async_val("ev-1"))
    monkeypatch.setattr(models_mod, "consume_global_resource", lambda *_a, **_kw: _async_val(1))
    monkeypatch.setattr(agent, "reconcile_llm_token_cost", lambda *_a, **_kw: _async_val(None))
    monkeypatch.setattr(agent, "compact_conversation", lambda *_a, **_kw: _async_val({"compacted": False}))

    from langchain_core.messages import AIMessage
    from tests.unit.fakes import ScriptedChatModel

    scripted = ScriptedChatModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "create_document",
                        "args": {
                            "title": "mTLS Security Brief",
                            "prompt": "Summarize mTLS authentication flow",
                            "format": "pdf",
                        },
                        "id": "call-art-1",
                    }
                ],
                usage_metadata={"input_tokens": 40, "output_tokens": 15, "total_tokens": 55},
            ),
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "submit_answer",
                        "args": {
                            "answer": "I have created **mTLS Security Brief** and saved it to your Artifacts panel for download.",
                            "cited_chunk_ids": [],
                            "cited_node_uuids": [],
                            "cited_urls": [],
                            "uses_project_facts": False,
                        },
                        "id": "call-sub-1",
                    }
                ],
                usage_metadata={"input_tokens": 80, "output_tokens": 30, "total_tokens": 110},
            ),
        ]
    )
    monkeypatch.setattr(agent, "chat_model_for_request", lambda **kw: (scripted, "nvidia/nemotron-3.5-lightning:free"))

    title_scripted = ScriptedChatModel(responses=[AIMessage(content="mTLS Security Architecture Brief")])
    monkeypatch.setattr(titles, "build_chat_model", lambda spec, **kw: title_scripted)

    res = await agent.run_agentic_turn(
        session=TurnSession(),  # type: ignore[arg-type]
        project_uuid=proj_id,
        user_uuid=user_id,
        convo_uuid=convo_id,
        query="Please create a PDF report summarizing our mTLS authentication architecture",
        mode="managed",
        use_tools=True,
    )

    assert res["conversation_title"] == "mTLS Security Architecture Brief"
    assert saved_titles == ["mTLS Security Architecture Brief"]
    assert len(res["created_artifacts"]) == 1
    assert res["created_artifacts"][0]["artifact_uuid"] == art_id
    assert res["created_artifacts"][0]["preferred_format"] == "pdf"
    assert res["created_artifacts"][0]["format"] == "pdf"
    assert res["artifacts"] == res["created_artifacts"]
    trace_dump = json.dumps(res["trace_steps"]).lower()
    assert "neo4j" not in trace_dump and "postgres" not in trace_dump


# ---------------------------------------------------------------------------
# 5. Item #19 — Direct Format-Based Artifact Generation & Plain-Text `.txt` Export
# ---------------------------------------------------------------------------


def test_render_txt_strips_markdown_cleanly():
    md = (
        "# System Overview\n\n"
        "The **idempotency key** prevents *duplicate* writes via `outbox_events`. "
        "See [RFC 9110](https://www.rfc-editor.org/rfc/rfc9110).\n\n"
        "- Zero data loss\n"
        "- Atomic commit\n\n"
        "| Service | Timeout |\n"
        "| --- | --- |\n"
        "| Gateway | 30s |\n"
    )
    doc = ExportDocument(
        title="Architecture Brief",
        meta="Document · v1",
        blocks=parse_markdown(md),
        sources=[SourceRef(label="design.pdf", detail="p. 2, ¶ 1")],
    )
    txt = render_txt(doc).decode("utf-8")
    assert "Architecture Brief" in txt
    assert "**" not in txt
    assert "`outbox_events`" not in txt
    assert "outbox_events" in txt
    assert "RFC 9110 (https://www.rfc-editor.org/rfc/rfc9110)" in txt
    assert "- Zero data loss" in txt
    assert "Gateway | 30s" in txt
    assert "[1] design.pdf — p. 2, ¶ 1" in txt


async def test_post_artifact_prompt_only_and_export_txt_route(monkeypatch):
    proj_id = str(uuid.uuid4())
    user_id = str(uuid.uuid4())
    art_id = str(uuid.uuid4())
    now = datetime.now(UTC)
    stored: dict = {}

    class ArtifactRouteSession:
        async def commit(self):
            pass

        async def rollback(self):
            pass

        async def execute(self, stmt, params=None):
            sql = " ".join(str(stmt).split())
            p = params or {}
            if "SELECT role FROM project_members" in sql:
                return _ScalarRes(one_or_none="owner")
            if "INSERT INTO artifacts" in sql:
                stored.update(
                    {
                        "artifact_uuid": art_id,
                        "project_uuid": p["p"],
                        "convo_uuid": p["c"],
                        "created_by": p["u"],
                        "type": p["t"],
                        "title": p["title"],
                        "status": "draft",
                        "current_version": 1,
                        "created_at": now,
                        "updated_at": now,
                    }
                )
                return _ScalarRes(mapping=stored)
            if "INSERT INTO artifact_versions" in sql:
                stored["version_row"] = {
                    "version": p["v"],
                    "content": p["content"],
                    "source_refs": json.loads(p["refs"]),
                    "model": p["model"],
                    "mode": p["mode"],
                    "created_at": now,
                }
                return _ScalarRes()
            if "FROM artifacts WHERE artifact_uuid = :a" in sql:
                return _ScalarRes(mapping=stored if stored else None)
            if "FROM artifact_versions WHERE artifact_uuid = :a" in sql:
                return _ScalarRes(mappings_list=[stored["version_row"]] if "version_row" in stored else [])
            if "FROM artifacts a WHERE a.project_uuid = :p" in sql:
                row = {**stored, "preferred_format": stored["version_row"]["source_refs"]["preferred_format"]}
                return _ScalarRes(mappings_list=[row])
            return _ScalarRes()

    monkeypatch.setattr(
        graph_rag,
        "retrieve_context",
        lambda **_kw: _async_val({"chunks": [], "graph": {"nodes": []}, "embed_queries": 0}),
    )
    monkeypatch.setattr(artifacts_svc, "check_and_consume_quota", lambda *_a, **_kw: _async_val("ev-art"))
    monkeypatch.setattr(main, "consume_global_resource", lambda *_a, **_kw: _async_val(1))
    from langchain_core.messages import AIMessage
    from tests.unit.fakes import ScriptedChatModel

    monkeypatch.setattr(
        artifacts_svc,
        "chat_model_for_request",
        lambda **_kw: (
            ScriptedChatModel(
                responses=[AIMessage(content="## Key Takeaways\n\nUse **circuit breakers** for resilience.")]
            ),
            "nvidia/nemotron-3.5-lightning:free",
        ),
    )

    async def override_user():
        return {"user_uuid": user_id, "email": "dev@example.com"}

    async def override_sess():
        yield ArtifactRouteSession()

    main.app.dependency_overrides[get_current_user] = override_user
    main.app.dependency_overrides[get_session] = override_sess
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as ac:
            # Only prompt + format provided (no title, no ADR/PRD classification required)
            create_res = await ac.post(
                f"/projects/{proj_id}/artifacts",
                json={"prompt": "Create a txt summary covering service resilience patterns", "format": "txt"},
            )
            assert create_res.status_code == 200
            created = create_res.json()
            assert created["preferred_format"] == "txt"
            assert created["format"] == "txt"
            assert created["type"] == "other"
            assert "resilience patterns" in created["title"].lower()

            list_res = await ac.get(f"/projects/{proj_id}/artifacts")
            assert list_res.status_code == 200
            assert list_res.json()[0]["preferred_format"] == "txt"

            exp_txt = await ac.get(f"/projects/{proj_id}/artifacts/{art_id}/export?format=txt")
            assert exp_txt.status_code == 200
            assert exp_txt.headers["content-type"] == MEDIA_TYPES["txt"]
            assert '.txt"' in exp_txt.headers["content-disposition"]
            body_txt = exp_txt.content.decode("utf-8")
            assert "Key Takeaways" in body_txt
            assert "circuit breakers" in body_txt
            assert "**circuit breakers**" not in body_txt
    finally:
        main.app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# 6. Item #20 — Rustin AI Personality & Zero Internal Vendor Mentions in Examples
# ---------------------------------------------------------------------------


def test_rustin_ai_personality_in_prompts():
    core = prompts.AGENT_CORE_PROMPT
    assert "Rustin AI" in core
    assert "thinking partner" in core
    assert "Knowledge Graph" in core
    assert "create_document" in prompts.AGENT_TOOL_SYSTEM_PROMPT
    # Contrast example & tool examples must not prime internal DB vendor names
    examples_slice = prompts.AGENT_TOOL_PHASE_PROMPT.lower()
    assert "postgresql" not in examples_slice
    assert "pgvector" not in examples_slice


async def _async_val(val):
    return val
