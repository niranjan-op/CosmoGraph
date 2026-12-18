"""Tests for per-turn scoped, capped, deduplicated LangChain chat tools (Plan 1 Task 5)."""
from __future__ import annotations

import json
from typing import Any

from src.kc.modules.chat import tools as tools_mod
from src.kc.modules.chat.tools import TurnToolContext, build_turn_tools


def _make_ctx(**overrides: Any) -> TurnToolContext:
    defaults: dict[str, Any] = {
        "project_uuid": "proj-1",
        "user_uuid": "user-1",
        "convo_uuid": "convo-1",
        "session": None,
        "source_scope": ["doc-A", "doc-B"],
        "excluded_docs": ["doc-X"],
        "search_mode": "hybrid",
        "allow_web": False,
        "serp_api_key": None,
        "search_limits_override": None,
        "mode": "managed",
        "byok_api_key": None,
        "base_url": None,
        "model": None,
    }
    defaults.update(overrides)
    return TurnToolContext(**defaults)


def _tool_by_name(tools: list[Any], name: str) -> Any:
    return next(t for t in tools if t.name == name)


async def test_search_files_narrows_to_ticked_docs(monkeypatch):
    calls: list[dict[str, Any]] = []

    async def fake_search_chunks(session, project_uuid, query, *, k=12, excluded_docs=None, search_mode="hybrid"):
        calls.append(
            {
                "project_uuid": project_uuid,
                "query": query,
                "k": k,
                "excluded_docs": list(excluded_docs or []),
                "search_mode": search_mode,
            }
        )
        return [{"chunk_id": "c1", "doc_uuid": "doc-A", "text": "Matched text"}]

    class _DummySessionCtx:
        async def __aenter__(self):
            return object()

        async def __aexit__(self, *args):
            return None

    monkeypatch.setattr(tools_mod, "search_chunks", fake_search_chunks)
    monkeypatch.setattr(tools_mod, "SessionLocal", lambda: _DummySessionCtx())

    ctx = _make_ctx(source_scope=["doc-A", "doc-B"], excluded_docs=["doc-X"])
    search_tool = _tool_by_name(build_turn_tools(ctx), "search")

    raw = await search_tool.ainvoke({"query": "architecture", "files": ["doc-A", "doc-Z"]})
    parsed = json.loads(raw)

    assert len(parsed) == 1
    assert len(calls) == 1
    assert "doc-B" in calls[0]["excluded_docs"]
    assert "doc-X" in calls[0]["excluded_docs"]
    assert "doc-A" not in calls[0]["excluded_docs"]
    assert "doc-Z" not in calls[0]["excluded_docs"]


async def test_search_files_all_foreign_returns_empty(monkeypatch):
    called = False

    async def fake_search_chunks(*args, **kwargs):
        nonlocal called
        called = True
        return [{"chunk_id": "c1", "doc_uuid": "doc-A", "text": "nope"}]

    monkeypatch.setattr(tools_mod, "search_chunks", fake_search_chunks)

    ctx = _make_ctx(source_scope=["doc-A", "doc-B"], excluded_docs=[])
    search_tool = _tool_by_name(build_turn_tools(ctx), "search")

    raw = await search_tool.ainvoke({"query": "anything", "files": ["doc-Z"]})
    assert json.loads(raw) == []
    assert called is False


async def test_semantic_mode_maps_to_vector(monkeypatch):
    seen_modes: list[str] = []

    async def fake_search_chunks(session, project_uuid, query, *, k=12, excluded_docs=None, search_mode="hybrid"):
        seen_modes.append(search_mode)
        return []

    class _DummySessionCtx:
        async def __aenter__(self):
            return object()

        async def __aexit__(self, *args):
            return None

    monkeypatch.setattr(tools_mod, "search_chunks", fake_search_chunks)
    monkeypatch.setattr(tools_mod, "SessionLocal", lambda: _DummySessionCtx())

    ctx = _make_ctx()
    search_tool = _tool_by_name(build_turn_tools(ctx), "search")

    await search_tool.ainvoke({"query": "embeddings", "mode": "semantic"})
    assert seen_modes == ["vector"]


def test_web_tools_absent_when_not_allowed():
    ctx = _make_ctx(allow_web=False)
    names = {t.name for t in build_turn_tools(ctx)}
    assert "web_search" not in names
    assert "web_fetch" not in names

    ctx_web = _make_ctx(allow_web=True)
    names_web = {t.name for t in build_turn_tools(ctx_web)}
    assert "web_search" in names_web
    assert "web_fetch" in names_web


async def test_web_fetch_rejects_unseen_url(monkeypatch):
    called = False

    async def fake_fetch(url: str):
        nonlocal called
        called = True
        return {"url": url, "content": "ok"}

    monkeypatch.setattr(tools_mod, "fetch_safe_page", fake_fetch)

    ctx = _make_ctx(allow_web=True)
    ctx.web_items.append({"url": "https://docs.example.com/allowed", "title": "Allowed"})
    fetch_tool = _tool_by_name(build_turn_tools(ctx), "web_fetch")

    res = await fetch_tool.ainvoke({"url": "https://evil.example.com/unseen"})
    assert called is False
    assert "not returned by web_search" in res.lower() or "error" in res.lower()


async def test_per_tool_cap_returns_limit_message(monkeypatch):
    async def fake_search_chunks(session, project_uuid, query, *, k=12, excluded_docs=None, search_mode="hybrid"):
        return [{"chunk_id": f"c-{query}", "doc_uuid": "doc-A", "text": query}]

    class _DummySessionCtx:
        async def __aenter__(self):
            return object()

        async def __aexit__(self, *args):
            return None

    monkeypatch.setattr(tools_mod, "search_chunks", fake_search_chunks)
    monkeypatch.setattr(tools_mod, "SessionLocal", lambda: _DummySessionCtx())

    ctx = _make_ctx()
    search_tool = _tool_by_name(build_turn_tools(ctx), "search")

    for i in range(4):
        out = await search_tool.ainvoke({"query": f"q{i}"})
        assert not out.startswith("LIMIT_REACHED")

    fifth = await search_tool.ainvoke({"query": "q4"})
    assert fifth.startswith("LIMIT_REACHED:")


async def test_turn_total_cap(monkeypatch):
    async def fake_search_chunks(session, project_uuid, query, *, k=12, excluded_docs=None, search_mode="hybrid"):
        return []

    async def fake_bound(name, args, **kwargs):
        return {"nodes": [], "relationships": []}, 0

    async def fake_web(session, **kwargs):
        return {"results": [{"url": "https://example.com", "title": "Ex", "snippet": "hi"}], "source": "web"}

    class _DummySessionCtx:
        async def __aenter__(self):
            return object()

        async def __aexit__(self, *args):
            return None

    monkeypatch.setattr(tools_mod, "search_chunks", fake_search_chunks)
    monkeypatch.setattr(tools_mod, "SessionLocal", lambda: _DummySessionCtx())
    monkeypatch.setattr(tools_mod.graph_rag, "_execute_bound_tool", fake_bound)
    monkeypatch.setattr(tools_mod, "route_and_execute_web_search", fake_web)

    ctx = _make_ctx(allow_web=True, session=object())
    tools = build_turn_tools(ctx)
    search_tool = _tool_by_name(tools, "search")
    graph_tool = _tool_by_name(tools, "search_nodes")
    web_tool = _tool_by_name(tools, "web_search")

    for i in range(4):
        assert not (await search_tool.ainvoke({"query": f"s{i}"})).startswith("LIMIT_REACHED")
    for i in range(4):
        assert not (await graph_tool.ainvoke({"query": f"g{i}"})).startswith("LIMIT_REACHED")

    ninth = await web_tool.ainvoke({"query": "w0"})
    assert ninth.startswith("LIMIT_REACHED:")


async def test_identical_call_deduplicated(monkeypatch):
    count = 0

    async def fake_search_chunks(session, project_uuid, query, *, k=12, excluded_docs=None, search_mode="hybrid"):
        nonlocal count
        count += 1
        return [{"chunk_id": "c1", "doc_uuid": "doc-A", "text": "same"}]

    class _DummySessionCtx:
        async def __aenter__(self):
            return object()

        async def __aexit__(self, *args):
            return None

    monkeypatch.setattr(tools_mod, "search_chunks", fake_search_chunks)
    monkeypatch.setattr(tools_mod, "SessionLocal", lambda: _DummySessionCtx())

    ctx = _make_ctx()
    search_tool = _tool_by_name(build_turn_tools(ctx), "search")

    r1 = await search_tool.ainvoke({"query": "dup", "mode": "hybrid", "k": 12})
    r2 = await search_tool.ainvoke({"query": "dup", "mode": "hybrid", "k": 12})
    assert count == 1
    assert r1 == r2


async def test_results_indexed_for_citations(monkeypatch):
    async def fake_search_chunks(session, project_uuid, query, *, k=12, excluded_docs=None, search_mode="hybrid"):
        return [
            {
                "chunk_id": "chunk-99",
                "doc_uuid": "doc-A",
                "filename": "spec.pdf",
                "page_start": 2,
                "text": "The quota is 50 requests/day.",
            }
        ]

    class _DummySessionCtx:
        async def __aenter__(self):
            return object()

        async def __aexit__(self, *args):
            return None

    monkeypatch.setattr(tools_mod, "search_chunks", fake_search_chunks)
    monkeypatch.setattr(tools_mod, "SessionLocal", lambda: _DummySessionCtx())

    ctx = _make_ctx()
    search_tool = _tool_by_name(build_turn_tools(ctx), "search")
    await search_tool.ainvoke({"query": "quota"})

    assert "chunk-99" in ctx.shown_chunks
    assert ctx.shown_chunks["chunk-99"]["doc_uuid"] == "doc-A"


async def test_tree_of_thoughts_prunes_impossible_and_enforces_cap():
    ctx = _make_ctx()
    tot_tool = _tool_by_name(build_turn_tools(ctx), "tree_of_thoughts")

    raw = await tot_tool.ainvoke(
        {
            "problem": "Evaluate swapping the job queue to an external broker",
            "branches": [
                {
                    "id": "A",
                    "hypothesis": "Adopt external broker directly",
                    "verdict": "IMPOSSIBLE",
                    "evidence_or_risk": "Violates zero-extra-infra budget cap",
                },
                {
                    "id": "B",
                    "hypothesis": "Tune existing transactional job table",
                    "verdict": "SURE",
                    "evidence_or_risk": "Preserves atomic transactions and budget",
                },
                {
                    "id": "C",
                    "hypothesis": "Check whether throughput limits require partitioning",
                    "verdict": "MAYBE",
                    "evidence_or_risk": "Need to check peak load figures in docs",
                    "next_check": "search(query='peak throughput job queue')",
                },
            ],
            "selected_branch": "B",
            "cot_steps": ["Check peak throughput", "Verify constraints", "Recommend incremental tuning"],
        }
    )
    parsed = json.loads(raw)

    assert parsed["branch_count"] == 3
    assert parsed["verdict_counts"] == {"SURE": 1, "MAYBE": 1, "IMPOSSIBLE": 1}
    assert [b["id"] for b in parsed["kept_branches"]] == ["B", "C"]
    assert [b["id"] for b in parsed["pruned_branches"]] == ["A"]
    assert len(parsed["pending_verifications"]) == 1
    assert parsed["pending_verifications"][0]["branch_id"] == "C"
    assert ctx.shown_chunks == {}
    assert ctx.shown_nodes == {}

    # Trace metadata & summary render cleanly for the UI Trace accordion
    kind, run_title, done_title, hint = tools_mod._tool_trace_meta(
        "tree_of_thoughts", {"problem": "Evaluate swapping the job queue"}
    )
    assert kind == "reasoning"
    assert "Tree of Thoughts" in run_title
    assert "ToT" in done_title
    assert "job queue" in hint

    desc, preview = tools_mod._summarize_tool_result("tree_of_thoughts", {}, parsed, 2)
    assert "3 branches (1 SURE, 1 MAYBE, 1 IMPOSSIBLE)" in desc
    assert "Selected: B" in desc
    assert preview is not None and "[IMPOSSIBLE] A:" in preview

    # Second distinct call succeeds; third hits per-tool cap (2)
    second = await tot_tool.ainvoke(
        {
            "problem": "Second check",
            "branches": [
                {"id": "A", "hypothesis": "H1", "verdict": "SURE"},
                {"id": "B", "hypothesis": "H2", "verdict": "IMPOSSIBLE"},
            ],
            "selected_branch": "A",
        }
    )
    assert not second.startswith("LIMIT_REACHED")

    third = await tot_tool.ainvoke(
        {
            "problem": "Third check",
            "branches": [
                {"id": "A", "hypothesis": "H1", "verdict": "SURE"},
                {"id": "B", "hypothesis": "H2", "verdict": "IMPOSSIBLE"},
            ],
            "selected_branch": "A",
        }
    )
    assert third.startswith("LIMIT_REACHED:")


def test_search_args_accept_free_model_spellings_of_files():
    from src.kc.modules.chat.tools import _SearchArgs

    assert _SearchArgs(query="q", files="None").files is None
    assert _SearchArgs(query="q", files="null").files is None
    assert _SearchArgs(query="q", files="").files is None
    assert _SearchArgs(query="q", files="doc-1, doc-2").files == ["doc-1", "doc-2"]
    assert _SearchArgs(query="q", files=["doc-1"]).files == ["doc-1"]


async def test_web_fetch_normalizes_trailing_slash_handles_http_errors_and_traces_status(monkeypatch):
    import httpx

    from src.kc.modules.chat.tools import execute_tool_calls

    fetched_urls: list[str] = []

    async def fake_fetch(url: str):
        fetched_urls.append(url)
        if "timeout" in url:
            raise httpx.ReadTimeout("timed out reading page")
        return {"url": url, "title": "Example Docs", "content": "<untrusted_web_content>ok</untrusted_web_content>"}

    monkeypatch.setattr(tools_mod, "fetch_safe_page", fake_fetch)

    ctx = _make_ctx(allow_web=True)
    ctx.web_items.append({"url": "https://docs.example.com/guide/", "title": "Guide"})
    ctx.web_items.append({"url": "https://slow.example.com/timeout", "title": "Slow"})
    tools = build_turn_tools(ctx)
    tools_by_name = {t.name: t for t in tools}

    traces: list[dict] = []

    async def emit_trace(step: dict) -> None:
        traces.append(step)

    step_n = 0

    def next_step() -> int:
        nonlocal step_n
        step_n += 1
        return step_n

    # 1. Trailing-slash / fragment variant succeeds and emits status="done"
    msgs_ok, _ = await execute_tool_calls(
        [{"id": "c1", "name": "web_fetch", "args": {"url": "https://docs.example.com/guide#intro"}}],
        tools_by_name=tools_by_name,
        emit_trace=emit_trace,
        step_counter=next_step,
        terminal_tools=set(),
    )
    assert len(fetched_urls) == 1
    assert msgs_ok[0].status == "success"
    assert traces[-1]["status"] == "done"

    # 2. httpx.ReadTimeout is caught cleanly into {"error": ...} and surfaces as status="error" trace
    msgs_err, _ = await execute_tool_calls(
        [{"id": "c2", "name": "web_fetch", "args": {"url": "https://slow.example.com/timeout"}}],
        tools_by_name=tools_by_name,
        emit_trace=emit_trace,
        step_counter=next_step,
        terminal_tools=set(),
    )
    assert "timed out reading page" in str(msgs_err[0].content)
    assert traces[-1]["status"] == "error"
    assert "timed out reading page" in str(traces[-1].get("description") or "")


async def test_serpapi_search_commits_cache_and_fetch_rejects_http_403(monkeypatch):
    import socket

    import httpx
    import pytest

    from src.kc.modules.websearch import fetch as web_fetch
    from src.kc.modules.websearch import service as web_svc
    from tests.unit.test_agentic_backend import InMemoryUsageSession

    class CommitTrackingSession(InMemoryUsageSession):
        def __init__(self) -> None:
            super().__init__()
            self.commits = 0

        async def commit(self) -> None:
            self.commits += 1

    sess = CommitTrackingSession()
    transport = httpx.MockTransport(
        lambda _req: httpx.Response(
            200,
            json={"organic_results": [{"title": "T", "link": "https://example.com/a", "snippet": "S"}]},
        )
    )
    res = await web_svc.route_and_execute_web_search(
        sess,  # type: ignore[arg-type]
        user_uuid="u1",
        project_uuid="p1",
        query="adaptive learning roadmap",
        mode="byok",
        serp_api_key="serp_test_key_999999",
        transport=transport,
    )
    assert res["cached"] is False
    # Commit #1 after quota deduction, Commit #2 after store_cached_search
    assert sess.commits == 2

    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, *a, **kw: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))],
    )
    err_transport = httpx.MockTransport(lambda _req: httpx.Response(403, text="Forbidden"))
    with pytest.raises(ValueError, match="HTTP 403"):
        await web_fetch.fetch_safe_page("https://blocked.example.com/page", transport=err_transport)


async def test_web_fetch_http_403_returns_structured_fallback_guidance(monkeypatch):
    import json

    from src.kc.modules.chat.tools import execute_tool_calls
    from src.kc.modules.websearch.fetch import WebFetchError

    blocked_url = (
        "https://medium.com/@k.balu124/"
        "the-complete-version-control-guide-for-technical-writers-in-docs-as-code-a79f1d1aa556"
    )

    async def fake_fetch(url: str):
        raise WebFetchError(f"HTTP 403 (Forbidden) fetching {url}", url=url, status_code=403)

    monkeypatch.setattr(tools_mod, "fetch_safe_page", fake_fetch)

    ctx = _make_ctx(allow_web=True)
    ctx.shown_urls[blocked_url] = {"url": blocked_url, "title": blocked_url, "source": "user_prompt"}
    tools_by_name = {t.name: t for t in build_turn_tools(ctx)}

    traces: list[dict] = []

    async def emit_trace(step: dict) -> None:
        traces.append(step)

    step_n = 0

    def next_step() -> int:
        nonlocal step_n
        step_n += 1
        return step_n

    msgs, _ = await execute_tool_calls(
        [{"id": "c-403", "name": "web_fetch", "args": {"url": blocked_url}}],
        tools_by_name=tools_by_name,
        emit_trace=emit_trace,
        step_counter=next_step,
        terminal_tools=set(),
    )

    payload = json.loads(str(msgs[0].content))
    assert msgs[0].status == "error"
    assert traces[-1]["status"] == "error"
    assert payload["accessible"] is False
    assert payload["http_status"] == 403
    assert payload["error_kind"] == "access_blocked"
    assert payload["retry_recommended"] is False
    assert "version control guide for technical writers" in payload["suggested_search_query"]
    assert "Do NOT retry web_fetch" in payload["next_step"]
    assert blocked_url in ctx.failed_urls

