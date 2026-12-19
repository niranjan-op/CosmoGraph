"""Unit tests verifying agentic latency optimizations, live chat token streaming, pooling, and parallel tools."""
from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator
from typing import Any

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult
from langchain_core.tools import BaseTool, StructuredTool

from src.kc.core.models import (
    ModelSpec,
    build_chat_model,
    close_shared_llm_http_clients,
)
from src.kc.core.rate_limit import RateLimiter
from src.kc.modules.chat import agent as agent_mod
from src.kc.modules.chat import compaction as compaction_mod
from src.kc.modules.chat import tools as tools_mod
from src.kc.modules.chat.simple_agent import run_simple_agent
from src.kc.modules.chat.tools import (
    TurnToolContext,
    build_turn_tools,
    execute_tool_calls,
)
from src.kc.modules.chat.turns import _MAX_FINISHED_TURNS, ChatTurnManager


class _StreamingFakeChatModel(BaseChatModel):
    """Fake streaming chat model yielding scripted `AIMessageChunk` sequences."""

    turns: list[list[AIMessageChunk]]
    turn_idx: int = 0

    @property
    def _llm_type(self) -> str:
        return "streaming-fake"

    def bind_tools(self, tools: Any, *, tool_choice: Any = None, **kwargs: Any) -> Any:
        return self

    def _generate(self, messages: list[BaseMessage], stop=None, run_manager=None, **kwargs: Any) -> ChatResult:
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=""))])

    async def _agenerate(self, messages: list[BaseMessage], stop=None, run_manager=None, **kwargs: Any) -> ChatResult:
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=""))])

    async def _astream(
        self, messages: list[BaseMessage], stop=None, run_manager=None, **kwargs: Any
    ) -> AsyncIterator[ChatGenerationChunk]:
        chunks = self.turns[self.turn_idx]
        self.turn_idx += 1
        for chunk in chunks:
            yield ChatGenerationChunk(message=chunk)


@pytest.mark.asyncio
async def test_simple_agent_streams_submit_answer_tokens_live_and_resets_on_citation_retry():
    # Turn 1: uncited project claim -> streamed live, then reset when citation gate rejects it.
    # Turn 2: final answer without project facts -> streamed live and accepted.
    turn_1_chunks = [
        AIMessageChunk(
            content="",
            tool_call_chunks=[{"name": "submit_answer", "args": '{"answer": "Uncited ', "id": "sub-1", "index": 0}],
        ),
        AIMessageChunk(
            content="",
            tool_call_chunks=[
                {
                    "name": None,
                    "args": 'draft answer.", "cited_chunk_ids": [], "uses_project_facts": true}',
                    "id": None,
                    "index": 0,
                }
            ],
        ),
    ]
    turn_2_chunks = [
        AIMessageChunk(
            content="",
            tool_call_chunks=[{"name": "submit_answer", "args": '{"answer": "Hello ', "id": "sub-2", "index": 0}],
        ),
        AIMessageChunk(
            content="",
            tool_call_chunks=[
                {
                    "name": None,
                    "args": 'world!\\nAll clear.", "cited_chunk_ids": [], "uses_project_facts": false}',
                    "id": None,
                    "index": 0,
                }
            ],
        ),
    ]

    model = _StreamingFakeChatModel(turns=[turn_1_chunks, turn_2_chunks])
    ctx = TurnToolContext(
        project_uuid="proj-1",
        user_uuid="user-1",
        convo_uuid="convo-1",
        session=None,
        source_scope=["doc-1"],
        excluded_docs=[],
        search_mode="hybrid",
        allow_web=False,
        serp_api_key=None,
        search_limits_override=None,
        mode="managed",
        byok_api_key=None,
        base_url=None,
        model=None,
    )

    events: list[tuple[str, str]] = []

    async def on_token(delta: str) -> None:
        events.append(("token", delta))

    async def on_token_reset() -> None:
        events.append(("reset", ""))

    res = await run_simple_agent(
        model=model,
        ctx=ctx,
        system_prompt="You are Rustin AI.",
        history=[],
        query="Test streaming",
        on_trace=None,
        session=None,
        on_token=on_token,
        on_token_reset=on_token_reset,
    )

    assert res.citation_retry_used is True
    assert res.streamed_tokens is True
    assert res.answer.answer == "Hello world!\nAll clear."
    assert ("reset", "") in events
    reset_idx = events.index(("reset", ""))
    after_reset = "".join(val for kind, val in events[reset_idx + 1 :] if kind == "token")
    assert after_reset == "Hello world!\nAll clear."


@pytest.mark.asyncio
async def test_execute_tool_calls_runs_read_only_tools_concurrently_and_preserves_order():
    async def slow_a(q: str) -> str:
        await asyncio.sleep(0.08)
        return f"A:{q}"

    async def slow_b(q: str) -> str:
        await asyncio.sleep(0.08)
        return f"B:{q}"

    tools: dict[str, BaseTool] = {
        "search": StructuredTool.from_function(coroutine=slow_a, name="search", description="a"),
        "search_nodes": StructuredTool.from_function(coroutine=slow_b, name="search_nodes", description="b"),
    }
    counter = iter(range(1, 10))
    t0 = time.monotonic()
    msgs, terminal = await execute_tool_calls(
        [
            {"id": "c1", "name": "search", "args": {"q": "first"}},
            {"id": "c2", "name": "search_nodes", "args": {"q": "second"}},
        ],
        tools_by_name=tools,
        emit_trace=None,
        step_counter=lambda: next(counter),
        terminal_tools=set(),
    )
    elapsed = time.monotonic() - t0

    assert terminal == []
    assert [(m.tool_call_id, m.content) for m in msgs] == [("c1", "A:first"), ("c2", "B:second")]
    # Concurrent execution takes ~0.08s instead of >=0.16s sequential.
    assert elapsed < 0.14


@pytest.mark.asyncio
async def test_search_tool_compacts_llm_json_while_preserving_shown_chunks(monkeypatch):
    async def fake_search_chunks(session, project_uuid, query, *, k=8, excluded_docs=None, search_mode="hybrid"):
        return [
            {
                "chunk_id": "chk-1",
                "doc_uuid": "doc-1",
                "ordinal": 2,
                "kind": "paragraph",
                "heading_path": "Architecture",
                "page_start": 4,
                "page_end": 4,
                "text": "Postgres is source of truth.",
                "payload": {"para_start": 3, "para_end": 3, "extra_blob": "x" * 200},
                "score": 0.91,
                "vec_rank": 1,
                "kw_rank": 2,
                "keyword_engine": "bm25",
            }
        ]

    class _DummySessionCtx:
        async def __aenter__(self):
            return object()

        async def __aexit__(self, *args):
            return None

    monkeypatch.setattr(tools_mod, "search_chunks", fake_search_chunks)
    monkeypatch.setattr(tools_mod, "SessionLocal", lambda: _DummySessionCtx())

    ctx = TurnToolContext(
        project_uuid="proj-1",
        user_uuid="user-1",
        convo_uuid="convo-1",
        session=None,
        source_scope=["doc-1"],
        excluded_docs=[],
        search_mode="hybrid",
        allow_web=False,
        serp_api_key=None,
        search_limits_override=None,
        mode="managed",
        byok_api_key=None,
        base_url=None,
        model=None,
        use_graph=False,
        docs_meta={"doc-1": {"filename": "spec.pdf"}},
    )
    search_tool = next(t for t in build_turn_tools(ctx) if t.name == "search")
    raw_out = await search_tool.ainvoke({"query": "postgres"})
    parsed = json.loads(raw_out)

    assert len(parsed) == 1
    assert parsed[0]["chunk_id"] == "chk-1"
    assert parsed[0]["cite_as"] == "(spec.pdf, p. 4, ¶ 3)"
    assert "payload" not in parsed[0]
    assert "vec_rank" not in parsed[0]
    assert "kw_rank" not in parsed[0]
    assert "keyword_engine" not in parsed[0]
    assert "score" not in parsed[0]
    # Full metadata remains in shown_chunks for downstream citation formatting.
    assert ctx.shown_chunks["chk-1"]["payload"]["para_start"] == 3


@pytest.mark.asyncio
async def test_shared_llm_http_client_reused_and_closed():
    await close_shared_llm_http_clients()
    try:
        m1 = build_chat_model(ModelSpec("openrouter", "nvidia/a:free"), api_key="sk-or-test-key-111111")
        m2 = build_chat_model(ModelSpec("openrouter", "nvidia/b:free"), api_key="sk-or-test-key-222222")
        c1 = getattr(m1, "http_async_client", None)
        c2 = getattr(m2, "http_async_client", None)
        assert c1 is not None
        assert c1 is c2
        assert not c1.is_closed
    finally:
        await close_shared_llm_http_clients()
    assert c1.is_closed


@pytest.mark.asyncio
async def test_chat_turn_manager_buffers_replays_and_caps_finished_turns():
    mgr = ChatTurnManager()
    h = mgr.register(turn_id="t-live", project_uuid="p1", convo_uuid="c1", user_uuid="u1")
    mgr.publish_token("t-live", "Hello ")
    mgr.publish_token("t-live", "world")
    assert h.streaming_text == "Hello world"

    # Reconnecting mid-turn replays buffered tokens before finishing.
    seen: list[tuple[str, Any]] = []

    async def _consumer() -> None:
        async for ev in mgr.stream_events(h, keepalive_seconds=1.0):
            seen.append(ev)

    task = asyncio.create_task(_consumer())
    await asyncio.sleep(0.02)
    mgr.finish_done("t-live", {"answer": "Hello world"})
    await task

    assert any(kind == "token" and payload == {"delta": "Hello world"} for kind, payload in seen)
    assert seen[-1][0] == "done"

    # Finished turns are bounded by _MAX_FINISHED_TURNS.
    for idx in range(_MAX_FINISHED_TURNS + 15):
        tid = f"t-fin-{idx}"
        mgr.register(turn_id=tid, project_uuid="p1", convo_uuid="c1", user_uuid="u1")
        mgr.finish_done(tid, {"answer": "ok"})
    mgr.cleanup_expired()
    assert len(mgr._turns) <= _MAX_FINISHED_TURNS


def test_rate_limiter_prunes_stale_keys():
    rl = RateLimiter(max_requests=5, window_seconds=0.05)
    for i in range(520):
        assert rl.allow(f"user-{i}") is True
    time.sleep(0.08)
    assert rl.allow("fresh-user") is True
    assert len(rl._events) <= 2


def test_human_query_avoids_duplicating_ephemeral_text():
    body = "SECRET_PAYLOAD_TEXT_" + ("x" * 500)
    q = agent_mod._build_turn_human_query(
        "Summarize this",
        text_items=[{"name": "notes.txt", "content": body}],
        image_items=[],
    )
    assert "notes.txt" in q
    assert "SECRET_PAYLOAD_TEXT_" not in q


@pytest.mark.asyncio
async def test_compaction_uses_reasoning_false(monkeypatch):
    from datetime import UTC, datetime, timedelta

    from langchain_core.messages import AIMessage

    from tests.unit.fakes import ScriptedChatModel

    captured_kwargs: dict[str, Any] = {}

    def fake_chat_model_for_request(**kwargs: Any):
        captured_kwargs.update(kwargs)
        return (
            ScriptedChatModel(
                responses=[AIMessage(content="## Goals & Context\nFast compaction.")]
            ),
            "light-model",
        )

    monkeypatch.setattr(compaction_mod, "chat_model_for_request", fake_chat_model_for_request)
    monkeypatch.setattr(compaction_mod.settings, "chat_compact_trigger_messages", 4)
    monkeypatch.setattr(compaction_mod.settings, "chat_recent_history_messages", 2)

    from tests.unit.test_conversation_compaction import (
        CONVO_ID,
        PROJECT_ID,
        USER_ID,
        InMemoryCompactionSession,
    )

    base = datetime.now(UTC) - timedelta(minutes=5)
    msgs = [
        {
            "message_uuid": f"00000000-0000-0000-0000-00000000000{i}",
            "convo_uuid": CONVO_ID,
            "type": "human" if i % 2 == 0 else "ai",
            "status": "answered",
            "content": f"Message {i}",
            "created_at": base + timedelta(seconds=i),
        }
        for i in range(6)
    ]
    sess = InMemoryCompactionSession(initial_messages=msgs)
    res = await compaction_mod.compact_conversation(
        sess,  # type: ignore[arg-type]
        project_uuid=PROJECT_ID,
        convo_uuid=CONVO_ID,
        user_uuid=USER_ID,
        mode="byok",
        byok_api_key="sk-or-test-key",
        force=False,
    )
    assert res["compacted"] is True
    assert captured_kwargs.get("reasoning") is False


@pytest.mark.asyncio
async def test_canvas_mini_research_fast_skips_status_recap_turns():
    from src.kc.modules.canvas.mini_research import (
        _is_non_research_canvas_turn,
        run_canvas_mini_research,
    )

    assert _is_non_research_canvas_turn("Update me with whatever we're doing") is True
    assert _is_non_research_canvas_turn("Catch me up on where we are") is True
    assert _is_non_research_canvas_turn("Compare local-first CRDT libraries") is False
    assert _is_non_research_canvas_turn("I want to build a notes app") is False

    called = False

    class _FailIfCalledModel:
        async def ainvoke(self, *a, **kw):
            nonlocal called
            called = True
            raise AssertionError("Planner LLM should not be invoked for a recap turn")

    brief = await run_canvas_mini_research(
        session=None,
        user_uuid="u1",
        project_uuid="p1",
        convo_uuid="c1",
        project_name="Notes App",
        phase="inception",
        query="Update me with whatever we're doing",
        effort="medium",
        planner_model=_FailIfCalledModel(),
        subagent_model_factory=lambda _step: _FailIfCalledModel(),  # type: ignore[arg-type,return-value]
    )
    assert called is False
    assert brief["tasks"] == []
    assert brief["llm_calls"] == 0


@pytest.mark.asyncio
async def test_graph_extractor_stratifies_batches_runs_in_parallel_and_deduplicates(monkeypatch):
    from src.kc.modules.graph import extractor

    # 1. Stratified sampling caps book-length docs to max_batches while preserving start and end.
    big_chunks = [
        {"chunk_id": f"c{i}", "heading_path": f"Ch {i}", "text": f"Section {i}: " + ("word " * 400)}
        for i in range(60)
    ]
    batches = extractor._build_extraction_batches("novel.pdf", big_chunks, max_chars=8_000, max_batches=6)
    assert len(batches) == 6
    assert "CHUNK_ID: c0" in batches[0]
    assert "CHUNK_ID: c59" in batches[-1]

    # 2. Parallel execution + in-memory node/edge deduplication across batches.
    small_chunks = [
        {"chunk_id": f"c{i}", "heading_path": f"Part {i}", "text": f"Alpha links to Beta in part {i} " + ("x" * 180)}
        for i in range(4)
    ]
    monkeypatch.setattr(
        extractor,
        "_build_extraction_batches",
        lambda fn, ch, **_k: [f"batch-{i}" for i in range(4)],
    )

    in_flight = 0
    max_in_flight = 0

    async def fake_llm(prompt: str):
        nonlocal in_flight, max_in_flight
        in_flight += 1
        max_in_flight = max(max_in_flight, in_flight)
        idx = int(prompt.split("-")[1])
        await asyncio.sleep(0.03)
        in_flight -= 1
        return extractor.GraphExtraction(
            nodes=[
                extractor.ExtractedNode(
                    name="Alpha Engine",
                    type="Module",
                    status="agreed",
                    summary=f"Summary {idx}",
                    description=f"Detailed description from batch {idx}" + ("!" * idx),
                    aliases=["Alpha"],
                    chunk_id=f"c{idx}",
                    excerpt=f"Alpha links to Beta in part {idx}",
                ),
                extractor.ExtractedNode(
                    name="Beta Store",
                    type="DataStore",
                    status="agreed",
                    summary="Stores state",
                    description="Persistent state store.",
                    aliases=[],
                    chunk_id=f"c{idx}",
                    excerpt=f"Alpha links to Beta in part {idx}",
                ),
            ],
            edges=[
                extractor.ExtractedEdge(
                    src_name="Alpha Engine",
                    dst_name="Beta Store",
                    type="WRITES",
                    chunk_id=f"c{idx}",
                    excerpt=f"Alpha links to Beta in part {idx}",
                )
            ],
        )

    node_writes: list[dict[str, Any]] = []
    edge_writes: list[dict[str, Any]] = []

    async def fake_create_node(**kw: Any):
        node_writes.append(kw)
        return {"status": "created", "node_uuid": f"uuid-{kw['name']}"}

    async def fake_create_edge(**kw: Any):
        edge_writes.append(kw)
        return {"status": "created", "edge_uuid": "e1"}

    async def fake_sync(_p: str):
        return {"applied": 0}

    monkeypatch.setattr(extractor, "_call_graph_llm", fake_llm)
    monkeypatch.setattr(extractor, "create_or_merge_node", fake_create_node)
    monkeypatch.setattr(extractor, "create_edge", fake_create_edge)
    monkeypatch.setattr(extractor, "sync_project_to_aura", fake_sync)

    res = await extractor.extract_and_sync_document_graph(
        project_uuid="p1",
        doc_uuid="d1",
        user_uuid="u1",
        filename="book.pdf",
        chunks=small_chunks,
    )

    assert max_in_flight >= 2, f"Expected parallel batch extraction, saw max_in_flight={max_in_flight}"
    # 4 batches emitted 8 raw nodes & 4 raw edges, deduplicated to 2 unique nodes & 1 unique edge!
    assert res["nodes_processed"] == 2
    assert res["edges_processed"] == 1
    assert len(node_writes) == 2
    assert len(edge_writes) == 1
    assert len(node_writes[0]["evidence"]) == 4


