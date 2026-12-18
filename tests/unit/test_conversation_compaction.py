"""Unit tests for chat window limits, rolling conversation compaction, carry-over, and endpoints."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import httpx
import pytest

import main
from src.kc.core.auth import get_current_user
from src.kc.core.db import get_session
from src.kc.modules.chat import agent, compaction
from src.kc.modules.graph import read_tools
from src.kc.modules.search import graph_rag
from src.kc.modules.usage.budget import AppShutdownError

PROJECT_ID = str(uuid.UUID("22222222-2222-2222-2222-222222222222"))
CONVO_ID = str(uuid.UUID("33333333-3333-3333-3333-333333333333"))
USER_ID = str(uuid.UUID("44444444-4444-4444-4444-444444444444"))


class _FakeResult:
    def __init__(self, *, rows=None, mapping=None, scalar=None, scalars_list=None):
        self._rows = rows or []
        self._mapping = mapping
        self._scalar = scalar
        self._scalars = scalars_list or []

    def mappings(self):
        return self

    def all(self):
        return self._rows if self._rows else self._scalars

    def first(self):
        if self._mapping is not None:
            return self._mapping
        return self._rows[0] if self._rows else None

    def one(self):
        return self._mapping or (self._rows[0] if self._rows else {})

    def scalar_one_or_none(self):
        return self._scalar

    def scalar_one(self):
        return self._scalar

    def scalars(self):
        return self


class InMemoryCompactionSession:
    """In-memory AsyncSession simulating conversations, messages, usage, and source scope."""

    def __init__(self, *, initial_messages: list[dict] | None = None, summary: str | None = None) -> None:
        self.convo = {
            "convo_uuid": CONVO_ID,
            "project_uuid": PROJECT_ID,
            "created_by": USER_ID,
            "title": "Architecture chat",
            "visibility": "shared",
            "summary": summary,
            "compacted_through_created_at": None,
            "compacted_message_count": 0,
            "compacted_at": None,
            "created_at": datetime.now(UTC),
            "updated_at": datetime.now(UTC),
        }
        self.messages: list[dict] = list(initial_messages or [])
        self.created_convos: list[dict] = []
        self.global_usage: dict[str, int] = {}

    def begin_nested(self):
        class _Tx:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                pass

        return _Tx()

    async def commit(self):
        pass

    async def rollback(self):
        pass

    async def execute(self, stmt, params=None):
        sql = " ".join(str(stmt).split())
        p = params or {}

        if "FROM project_members" in sql:
            return _FakeResult(scalar="owner")

        if "SELECT doc_uuid, filename" in sql and "FROM documents" in sql:
            return _FakeResult(
                rows=[
                    {
                        "doc_uuid": "d1",
                        "filename": "design.pdf",
                        "doc_kind": "other",
                        "status": "indexed",
                        "description": "Design notes",
                        "page_count": 3,
                    }
                ]
            )

        if "FROM conversation_excluded_sources" in sql:
            return _FakeResult(scalars_list=[])

        if "INSERT INTO conversations" in sql:
            new_row = {
                "convo_uuid": str(uuid.uuid4()),
                "project_uuid": str(p["p"]),
                "created_by": str(p["u"]),
                "title": p.get("t", "New conversation"),
                "visibility": p.get("v", "shared"),
                "summary": p.get("sum"),
                "compacted_message_count": int(p.get("cnt", 0) or 0),
                "compacted_at": datetime.now(UTC) if p.get("sum") else None,
                "created_at": datetime.now(UTC),
                "updated_at": datetime.now(UTC),
            }
            self.created_convos.append(new_row)
            return _FakeResult(mapping=new_row)

        if "FROM conversations" in sql and "SELECT summary, compacted_through_created_at" in sql:
            return _FakeResult(mapping=self.convo)

        if "FROM conversations" in sql and "WHERE convo_uuid = :c" in sql:
            return _FakeResult(mapping=self.convo)

        if "AS total_messages" in sql and "FROM messages" in sql:
            wm = p.get("wm")
            answered = [
                m
                for m in self.messages
                if m["status"] == "answered"
                and m.get("content") is not None
                and (wm is None or m["created_at"] > wm)
            ]
            return _FakeResult(
                mapping={
                    "total_messages": len(self.messages),
                    "uncompacted_messages": len(answered),
                    "uncompacted_chars": sum(len(str(m["content"])) for m in answered),
                }
            )

        if "SELECT message_uuid, type, content, created_at FROM messages" in sql:
            wm = p.get("wm")
            filtered = [
                m
                for m in self.messages
                if m["status"] == "answered"
                and m.get("content") is not None
                and (wm is None or m["created_at"] > wm)
            ]
            filtered.sort(key=lambda m: (m["created_at"], m["message_uuid"]))
            return _FakeResult(rows=filtered)

        if "SELECT type, content FROM messages" in sql:
            wm = p.get("wm")
            filtered = [
                m
                for m in self.messages
                if m["status"] == "answered"
                and m.get("content") is not None
                and (wm is None or m["created_at"] > wm)
            ]
            filtered.sort(key=lambda m: m["created_at"], reverse=True)
            lim = int(p.get("lim", 6))
            return _FakeResult(rows=[{"type": m["type"], "content": m["content"]} for m in filtered[:lim]])

        if "INSERT INTO messages" in sql:
            mid = str(uuid.uuid4())
            self.messages.append(
                {
                    "message_uuid": mid,
                    "convo_uuid": str(p["c"]),
                    "type": "human" if "'human'" in sql else "ai",
                    "status": "answered" if "'human'" in sql else "pending",
                    "content": p.get("content", ""),
                    "created_at": datetime.now(UTC) + timedelta(milliseconds=len(self.messages) + 1),
                }
            )
            return _FakeResult(scalar=mid)

        if "UPDATE messages SET status" in sql:
            for m in self.messages:
                if m["message_uuid"] == str(p["m"]):
                    m["status"] = p["st"]
                    if p.get("content") is not None:
                        m["content"] = p["content"]
            return _FakeResult()

        if "UPDATE conversations SET summary" in sql:
            self.convo["summary"] = p["s"]
            self.convo["compacted_through_created_at"] = p["wm"]
            self.convo["compacted_message_count"] = int(self.convo.get("compacted_message_count") or 0) + int(p["cnt"])
            self.convo["compacted_at"] = datetime.now(UTC)
            return _FakeResult(
                mapping={
                    "summary": self.convo["summary"],
                    "compacted_message_count": self.convo["compacted_message_count"],
                    "compacted_at": self.convo["compacted_at"],
                }
            )

        if "INSERT INTO usage (scope_type, scope_id" in sql:
            kind = str(p.get("kind") or "llm_call")
            self.global_usage[kind] = self.global_usage.get(kind, 0) + int(p.get("amt", 1))
            return _FakeResult(scalar=self.global_usage[kind])

        return _FakeResult()


def _make_messages(count: int, *, body_prefix: str = "Turn message") -> list[dict]:
    base = datetime.now(UTC) - timedelta(minutes=10)
    out: list[dict] = []
    for idx in range(count):
        out.append(
            {
                "message_uuid": str(uuid.UUID(int=idx + 1)),
                "convo_uuid": CONVO_ID,
                "type": "human" if idx % 2 == 0 else "ai",
                "status": "answered",
                "content": f"{body_prefix} #{idx + 1}",
                "created_at": base + timedelta(seconds=idx + 1),
            }
        )
    return out


# ---------------------------------------------------------------------------
# 1. Query Length Cap & Conversation Window Cap
# ---------------------------------------------------------------------------


async def test_query_char_limit_and_window_full_enforcement(monkeypatch):
    monkeypatch.setattr(agent.settings, "chat_max_query_chars", 8000)
    monkeypatch.setattr(agent.settings, "chat_max_messages_per_conversation", 200)

    # Empty/oversized query rejected cleanly before LLM calls
    with pytest.raises(ValueError, match="8000"):
        await agent.run_agentic_turn(
            project_uuid=PROJECT_ID,
            user_uuid=USER_ID,
            query="x" * 8001,
            mode="byok",
            byok_api_key="test-key-1234567890",
        )

    # Full conversation window (>= max_messages) raises ConversationWindowFullError -> HTTP 409
    full_msgs = _make_messages(200)
    sess = InMemoryCompactionSession(initial_messages=full_msgs, summary="Prior goals preserved.")
    with pytest.raises(compaction.ConversationWindowFullError) as exc_info:
        await compaction.assert_conversation_within_window_limit(sess, CONVO_ID, max_messages=200)  # type: ignore[arg-type]
    err_dict = exc_info.value.to_dict()
    assert err_dict["code"] == "CONVERSATION_WINDOW_FULL"
    assert err_dict["message_count"] == 200
    assert err_dict["has_summary"] is True

    # Route enforcement: > 8000 chars -> 422, window full -> 409
    async def override_user():
        return {"user_uuid": USER_ID, "email": "dev@example.com"}

    async def override_sess():
        yield sess

    main.app.dependency_overrides[get_current_user] = override_user
    main.app.dependency_overrides[get_session] = override_sess
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as client:
            r_too_long = await client.post(
                f"/projects/{PROJECT_ID}/conversations/{CONVO_ID}/messages",
                json={"query": "a" * 8001, "mode": "managed"},
            )
            assert r_too_long.status_code == 422

            r_full = await client.post(
                f"/projects/{PROJECT_ID}/conversations/{CONVO_ID}/messages",
                json={"query": "One more question", "mode": "byok"},
                headers={"X-LLM-Api-Key": "sk-test-byok-key-12345"},
            )
            assert r_full.status_code == 409
            assert r_full.json()["detail"]["code"] == "CONVERSATION_WINDOW_FULL"
    finally:
        main.app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# 2. Automatic & Forced Rolling Compaction + Deterministic Fallback
# ---------------------------------------------------------------------------


async def test_rolling_compaction_triggers_preserves_recent_and_handles_fallback(monkeypatch):
    monkeypatch.setattr(compaction.settings, "chat_compact_trigger_messages", 10)
    monkeypatch.setattr(compaction.settings, "chat_compact_trigger_chars", 5000)
    monkeypatch.setattr(compaction.settings, "chat_recent_history_messages", 6)
    monkeypatch.setattr(compaction, "reconcile_llm_token_cost", lambda *a, **kw: _async_val(None))
    monkeypatch.setattr(compaction, "consume_global_resource", lambda *a, **kw: _async_val(1))

    # Below threshold + force=False -> skipped
    small_sess = InMemoryCompactionSession(initial_messages=_make_messages(4))
    skip_res = await compaction.compact_conversation(
        small_sess,  # type: ignore[arg-type]
        project_uuid=PROJECT_ID,
        convo_uuid=CONVO_ID,
        user_uuid=USER_ID,
        mode="byok",
        byok_api_key="test-key-12345",
        force=False,
    )
    assert skip_res["compacted"] is False

    # 12 messages -> compacts oldest 6, keeps newest 6 verbatim
    from langchain_core.messages import AIMessage
    from tests.unit.fakes import ScriptedChatModel

    msgs_12 = _make_messages(12)
    sess = InMemoryCompactionSession(initial_messages=msgs_12)
    compact_model = ScriptedChatModel(
        responses=[
            AIMessage(
                content=(
                    "## Goals & Context\nKeep budget under $6/day.\n"
                    "## User Constraints & Assumptions\nPostgres 17 + Neo4j.\n"
                    "## Key Decisions & Findings Discussed\nD027 accepted.\n"
                    "## Open Threads\nBenchmarks pending."
                ),
                usage_metadata={"input_tokens": 110, "output_tokens": 45, "total_tokens": 155},
            )
        ]
    )
    res = await compaction.compact_conversation(
        sess,  # type: ignore[arg-type]
        project_uuid=PROJECT_ID,
        convo_uuid=CONVO_ID,
        user_uuid=USER_ID,
        model=compact_model,
        mode="managed",
        force=False,
    )
    assert res["compacted"] is True
    assert res["newly_compacted_messages"] == 6
    assert res["compacted_message_count"] == 6
    assert res["remaining_recent_messages"] == 6
    assert "D027 accepted" in (sess.convo["summary"] or "")
    first_prompt = str(compact_model.calls[0][1].content)
    assert "#1" in first_prompt and "#6" in first_prompt
    assert "#7" not in first_prompt

    # Char-based trigger: when LLM fails on background compaction (force=False), do NOT fabricate a fallback or advance pointer
    long_msgs = _make_messages(8, body_prefix="Constraint notes " + ("x" * 900))
    char_sess = InMemoryCompactionSession(initial_messages=long_msgs, summary="## Goals & Context\nZero extra VMs.")

    fb_res = await compaction.compact_conversation(
        char_sess,  # type: ignore[arg-type]
        project_uuid=PROJECT_ID,
        convo_uuid=CONVO_ID,
        user_uuid=USER_ID,
        model=ScriptedChatModel(responses=[RuntimeError("Transient provider timeout")]),
        mode="byok",
        force=False,
    )
    assert fb_res["compacted"] is False
    assert fb_res["newly_compacted_messages"] == 0
    assert char_sess.convo["compacted_through_created_at"] is None

    # Shutdown error must NOT be swallowed into fallback
    with pytest.raises(AppShutdownError):
        await compaction.compact_conversation(
            InMemoryCompactionSession(initial_messages=msgs_12),  # type: ignore[arg-type]
            project_uuid=PROJECT_ID,
            convo_uuid=CONVO_ID,
            user_uuid=USER_ID,
            model=ScriptedChatModel(
                responses=[AppShutdownError(reason_code="GLOBAL_BUDGET_EXCEEDED", reason_detail="Over $6")]
            ),
            mode="byok",
            force=True,
        )


# ---------------------------------------------------------------------------
# 3. Agent Memory Injection (<conversation_memory>) & Rewriter Summary Support
# ---------------------------------------------------------------------------


async def test_agent_turn_injects_compacted_memory_and_auto_compacts(monkeypatch):
    msgs_12 = _make_messages(12)
    sess = InMemoryCompactionSession(
        initial_messages=msgs_12,
        summary="## User Constraints & Assumptions\nStay under $6/day and zero Redis.",
    )
    # Mark first 6 already compacted so recent_history loads the newer turns
    sess.convo["compacted_through_created_at"] = msgs_12[5]["created_at"]
    sess.convo["compacted_message_count"] = 6

    async def fake_retrieve_context(**kwargs):
        return {
            "chunks": [
                {"chunk_id": "c1", "doc_uuid": "d1", "heading_path": "Stack", "page_start": 1, "page_end": 1, "text": "Cloud SQL + Cloud Run", "score": 0.9},
                {"chunk_id": "c2", "doc_uuid": "d1", "heading_path": "Queue", "page_start": 2, "page_end": 2, "text": "Postgres SKIP LOCKED queue", "score": 0.85},
                {"chunk_id": "c3", "doc_uuid": "d1", "heading_path": "Budget", "page_start": 3, "page_end": 3, "text": "Daily budget $6", "score": 0.8},
            ],
            "graph": {"nodes": [], "relationships": [], "evidence_by_node": {}, "graph_source": "postgres"},
            "embed_queries": 1,
        }

    from langchain_core.messages import AIMessage
    from tests.unit.fakes import ScriptedChatModel

    monkeypatch.setattr(read_tools, "get_allowed_node_ids", lambda *a, **kw: _async_val(set()))
    monkeypatch.setattr(agent.settings, "chat_compact_trigger_messages", 8)
    monkeypatch.setattr(agent.settings, "chat_recent_history_messages", 4)
    monkeypatch.setattr(agent, "reconcile_llm_token_cost", lambda *a, **kw: _async_val(None))
    monkeypatch.setattr(compaction, "reconcile_llm_token_cost", lambda *a, **kw: _async_val(None))
    monkeypatch.setattr(compaction, "consume_global_resource", lambda *a, **kw: _async_val(1))

    scripted = ScriptedChatModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "submit_answer",
                        "args": {
                            "answer": "We keep everything in Postgres.",
                            "cited_chunk_ids": [],
                            "cited_node_uuids": [],
                            "cited_urls": [],
                            "uses_project_facts": False,
                        },
                        "id": "sub-1",
                    }
                ],
                usage_metadata={"input_tokens": 100, "output_tokens": 40, "total_tokens": 140},
            )
        ]
    )
    monkeypatch.setattr(agent, "chat_model_for_request", lambda **kw: (scripted, "custom/model"))

    compact_scripted = ScriptedChatModel(
        responses=[
            AIMessage(
                content="## Goals & Context\nStay under $6/day and zero Redis.\n## Open Threads\nConfirmed Cloud Run queue.",
                usage_metadata={"input_tokens": 80, "output_tokens": 30, "total_tokens": 110},
            )
        ]
    )
    monkeypatch.setattr(
        compaction,
        "chat_model_for_request",
        lambda **kw: (compact_scripted, "custom/model"),
    )

    res = await agent.run_agentic_turn(
        session=sess,  # type: ignore[arg-type]
        project_uuid=PROJECT_ID,
        user_uuid=USER_ID,
        query="Wait, does our job queue fit our budget constraints?",
        convo_uuid=CONVO_ID,
        mode="byok",
        byok_api_key="test-key-12345",
        use_tools=True,
    )

    # 1. Simple agent system prompt received `<conversation_memory>` containing compacted summary
    sys_prompt = str(scripted.calls[0][0].content)
    assert "<conversation_memory>" in sys_prompt
    assert "zero Redis" in sys_prompt
    # 2. Auto-compaction ran at end of turn and updated window metadata
    assert res["compaction"]["compacted"] is True
    assert res["window"]["has_summary"] is True
    assert any("Compacted older conversation turns" in step["title"] for step in res["trace_steps"])


# ---------------------------------------------------------------------------
# 4. FastAPI Manual Compact & Carry-Over Routes
# ---------------------------------------------------------------------------


async def test_manual_compact_and_carry_over_routes(monkeypatch):
    sess = InMemoryCompactionSession(
        initial_messages=_make_messages(4),
        summary=None,
    )

    from langchain_core.messages import AIMessage
    from tests.unit.fakes import ScriptedChatModel

    route_model = ScriptedChatModel(
        responses=[
            AIMessage(
                content="## Goals & Context\nMigrating thread cleanly with summary preserved.",
                usage_metadata={"input_tokens": 60, "output_tokens": 20, "total_tokens": 80},
            ),
            AIMessage(
                content="## Goals & Context\nMigrating thread cleanly with summary preserved (all messages carried over).",
                usage_metadata={"input_tokens": 80, "output_tokens": 25, "total_tokens": 105},
            ),
        ]
    )
    monkeypatch.setattr(compaction, "chat_model_for_request", lambda **kw: (route_model, "nvidia/nemotron-3.5-lightning:free"))

    async def override_user():
        return {"user_uuid": USER_ID, "email": "dev@example.com"}

    async def override_sess():
        yield sess

    main.app.dependency_overrides[get_current_user] = override_user
    main.app.dependency_overrides[get_session] = override_sess
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as client:
            r_compact = await client.post(
                f"/projects/{PROJECT_ID}/conversations/{CONVO_ID}/compact",
                json={"mode": "byok", "force": True},
                headers={"X-LLM-Api-Key": "sk-byok-route-key-1234"},
            )
            assert r_compact.status_code == 200
            comp_data = r_compact.json()
            assert comp_data["compacted"] is True
            assert "Migrating thread cleanly" in comp_data["summary"]

            r_new = await client.post(
                f"/projects/{PROJECT_ID}/conversations",
                json={
                    "title": "Continued thread",
                    "visibility": "shared",
                    "carry_over_from_convo_uuid": CONVO_ID,
                },
                headers={"X-LLM-Api-Key": "sk-byok-route-key-1234"},
            )
            assert r_new.status_code == 200
            new_data = r_new.json()
            assert "Migrating thread cleanly" in (new_data.get("summary") or "")
            assert new_data["compacted_message_count"] >= 2
    finally:
        main.app.dependency_overrides.clear()


async def _async_val(val):
    return val
