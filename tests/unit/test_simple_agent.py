"""Tests for the LangGraph simple agent, citation gate, fenced JSON fallback, and 8-hex citation cleanup."""
from __future__ import annotations

from typing import Any

from langchain_core.messages import AIMessage, ToolMessage

from src.kc.modules.chat import agent as agent_mod
from src.kc.modules.chat import citations as citations_mod
from src.kc.modules.chat import tools as tools_mod
from src.kc.modules.chat.simple_agent import run_simple_agent
from src.kc.modules.chat.tools import TurnToolContext
from tests.unit.fakes import ScriptedChatModel


def _make_ctx(**overrides: Any) -> TurnToolContext:
    defaults: dict[str, Any] = {
        "project_uuid": "proj-1",
        "user_uuid": "user-1",
        "convo_uuid": "convo-1",
        "session": None,
        "source_scope": ["doc-1"],
        "excluded_docs": [],
        "search_mode": "hybrid",
        "allow_web": False,
        "serp_api_key": None,
        "search_limits_override": None,
        "mode": "managed",
        "byok_api_key": None,
        "base_url": None,
        "model": None,
        "docs_meta": {"doc-1": {"filename": "design.pdf", "doc_kind": "pdf", "page_count": 5}},
    }
    defaults.update(overrides)
    return TurnToolContext(**defaults)


def _submit_call(
    *,
    answer: str,
    cited_chunk_ids: list[str] | None = None,
    cited_node_uuids: list[str] | None = None,
    cited_urls: list[str] | None = None,
    uses_project_facts: bool = False,
    call_id: str = "sub-1",
) -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[
            {
                "name": "submit_answer",
                "args": {
                    "answer": answer,
                    "cited_chunk_ids": cited_chunk_ids or [],
                    "cited_node_uuids": cited_node_uuids or [],
                    "cited_urls": cited_urls or [],
                    "uses_project_facts": uses_project_facts,
                },
                "id": call_id,
            }
        ],
    )


async def test_greeting_makes_zero_tool_calls():
    model = ScriptedChatModel(
        responses=[_submit_call(answer="Hey! How can I help?", uses_project_facts=False)]
    )
    ctx = _make_ctx()
    traces: list[dict[str, Any]] = []

    async def on_trace(step: dict[str, Any]) -> None:
        traces.append(step)

    res = await run_simple_agent(
        model=model,
        ctx=ctx,
        system_prompt="You are Rustin AI.",
        history=[],
        query="Hello brother what can you do?",
        on_trace=on_trace,
        session=None,
    )

    assert res.llm_calls == 1
    assert res.citation_retry_used is False
    assert res.answer.answer == "Hey! How can I help?"
    assert ctx.total_calls == 0


async def test_uncited_project_claim_triggers_one_retrieval_round(monkeypatch):
    async def fake_search_chunks(session, project_uuid, query, *, k=12, excluded_docs=None, search_mode="hybrid"):
        return [
            {
                "chunk_id": "abc12345deadbeef0011223344556677",
                "doc_uuid": "doc-1",
                "page_start": 3,
                "ordinal": 1,
                "text": "Daily quota is 50 LLM calls per user.",
            }
        ]

    class _DummySessionCtx:
        async def __aenter__(self):
            return object()

        async def __aexit__(self, *args):
            return None

    monkeypatch.setattr(tools_mod, "search_chunks", fake_search_chunks)
    monkeypatch.setattr(tools_mod, "SessionLocal", lambda: _DummySessionCtx())

    model = ScriptedChatModel(
        responses=[
            # 1st attempt: uncited project claim -> rejected by citation gate
            _submit_call(
                answer="The daily quota is 50 LLM calls.",
                cited_chunk_ids=[],
                uses_project_facts=True,
                call_id="sub-1",
            ),
            # 2nd call: calls search
            AIMessage(
                content="",
                tool_calls=[{"name": "search", "args": {"query": "daily quota"}, "id": "call-search-1"}],
            ),
            # 3rd call: grounded answer citing returned chunk
            _submit_call(
                answer="The daily quota is 50 LLM calls (design.pdf, p. 3, ¶ 2).",
                cited_chunk_ids=["abc12345deadbeef0011223344556677"],
                uses_project_facts=True,
                call_id="sub-2",
            ),
        ]
    )
    ctx = _make_ctx()
    res = await run_simple_agent(
        model=model,
        ctx=ctx,
        system_prompt="You are Rustin AI.",
        history=[],
        query="What is the daily LLM quota?",
        on_trace=None,
        session=None,
    )

    assert res.citation_retry_used is True
    assert res.llm_calls == 3
    assert res.answer.cited_chunk_ids == ["abc12345deadbeef0011223344556677"]
    assert "abc12345deadbeef0011223344556677" in ctx.shown_chunks


async def test_gate_allows_second_uncited_answer_through():
    model = ScriptedChatModel(
        responses=[
            _submit_call(answer="First uncited claim.", uses_project_facts=True, call_id="sub-1"),
            _submit_call(answer="Second uncited claim.", uses_project_facts=True, call_id="sub-2"),
        ]
    )
    ctx = _make_ctx()
    res = await run_simple_agent(
        model=model,
        ctx=ctx,
        system_prompt="You are Rustin AI.",
        history=[],
        query="Tell me about the architecture",
        on_trace=None,
        session=None,
    )

    assert res.citation_retry_used is True
    assert res.llm_calls == 2
    assert res.answer.answer == "Second uncited claim."


async def test_unknown_tool_name_returns_tool_error_and_continues():
    model = ScriptedChatModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[{"name": "nonexistent_tool", "args": {"x": 1}, "id": "bad-1"}],
            ),
            _submit_call(answer="Recovered gracefully.", uses_project_facts=False, call_id="sub-1"),
        ]
    )
    ctx = _make_ctx()
    res = await run_simple_agent(
        model=model,
        ctx=ctx,
        system_prompt="You are Rustin AI.",
        history=[],
        query="Check something",
        on_trace=None,
        session=None,
    )

    assert res.answer.answer == "Recovered gracefully."
    assert len(model.calls) == 2
    tool_msgs = [m for m in model.calls[1] if isinstance(m, ToolMessage)]
    assert len(tool_msgs) == 1
    assert str(tool_msgs[0].content).startswith("TOOL_ERROR:")


async def test_json_string_tool_args_are_accepted(monkeypatch):
    seen_queries: list[str] = []

    async def fake_search_chunks(session, project_uuid, query, *, k=12, excluded_docs=None, search_mode="hybrid"):
        seen_queries.append(query)
        return [{"chunk_id": "c-json", "doc_uuid": "doc-1", "page_start": 1, "text": "Found it"}]

    class _DummySessionCtx:
        async def __aenter__(self):
            return object()

        async def __aexit__(self, *args):
            return None

    monkeypatch.setattr(tools_mod, "search_chunks", fake_search_chunks)
    monkeypatch.setattr(tools_mod, "SessionLocal", lambda: _DummySessionCtx())

    # Simulate a free model whose tool_call arrives in invalid_tool_calls or with JSON-string args
    raw_tool_msg = AIMessage(
        content="",
        tool_calls=[],
        invalid_tool_calls=[
            {"name": "search", "args": '{"query": "from json string"}', "id": "str-1", "error": "string args"}
        ],
    )
    model = ScriptedChatModel(
        responses=[
            raw_tool_msg,
            _submit_call(
                answer="Found it (design.pdf, p. 1, ¶ 1).",
                cited_chunk_ids=["c-json"],
                uses_project_facts=True,
                call_id="sub-1",
            ),
        ]
    )
    ctx = _make_ctx()
    res = await run_simple_agent(
        model=model,
        ctx=ctx,
        system_prompt="You are Rustin AI.",
        history=[],
        query="Find it",
        on_trace=None,
        session=None,
    )

    assert seen_queries == ["from json string"]
    assert res.answer.cited_chunk_ids == ["c-json"]


async def test_zero_scope_search_returns_empty_and_answer_completes():
    model = ScriptedChatModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[{"name": "search", "args": {"query": "anything"}, "id": "s-1"}],
            ),
            _submit_call(
                answer="No sources are selected in this conversation.",
                cited_chunk_ids=[],
                uses_project_facts=False,
                call_id="sub-1",
            ),
        ]
    )
    ctx = _make_ctx(source_scope=[], excluded_docs=["doc-1"])
    res = await run_simple_agent(
        model=model,
        ctx=ctx,
        system_prompt="You are Rustin AI.",
        history=[],
        query="What is in the file?",
        on_trace=None,
        session=None,
    )

    assert res.answer.answer == "No sources are selected in this conversation."
    assert ctx.shown_chunks == {}


async def test_trace_events_keep_shape(monkeypatch):
    async def fake_search_chunks(session, project_uuid, query, *, k=12, excluded_docs=None, search_mode="hybrid"):
        return [{"chunk_id": "c1", "doc_uuid": "doc-1", "page_start": 1, "text": "Detail"}]

    class _DummySessionCtx:
        async def __aenter__(self):
            return object()

        async def __aexit__(self, *args):
            return None

    monkeypatch.setattr(tools_mod, "search_chunks", fake_search_chunks)
    monkeypatch.setattr(tools_mod, "SessionLocal", lambda: _DummySessionCtx())

    model = ScriptedChatModel(
        responses=[
            AIMessage(content="", tool_calls=[{"name": "search", "args": {"query": "detail"}, "id": "s-1"}]),
            _submit_call(answer="Done", cited_chunk_ids=["c1"], uses_project_facts=True),
        ]
    )
    traces: list[dict[str, Any]] = []

    async def on_trace(step: dict[str, Any]) -> None:
        traces.append(step)

    await run_simple_agent(
        model=model,
        ctx=_make_ctx(),
        system_prompt="You are Rustin AI.",
        history=[],
        query="Tell me the detail",
        on_trace=on_trace,
        session=None,
    )

    assert len(traces) >= 2
    for step in traces:
        assert step.get("id")
        assert step.get("kind")
        assert step.get("title")


def test_plain_text_answer_with_fenced_json_citations_is_parsed():
    raw = (
        "Revenue grew 12% year-over-year (report.pdf, p. 4, ¶ 1).\n\n"
        "```json\n"
        '{"chunk_ids": ["chunk-abc"], "node_uuids": [], "urls": [], "uses_project_facts": true}\n'
        "```"
    )
    parsed = agent_mod.parse_answer_with_citations(raw)
    assert parsed.cited_chunk_ids == ["chunk-abc"]
    assert parsed.uses_project_facts is True
    assert "```json" not in parsed.answer
    assert "chunk-abc" not in parsed.answer
    assert "Revenue grew 12%" in parsed.answer


def test_bare_8_hex_chunk_prefix_removed():
    full_id = "8f3a2b1c99887766554433221100aabb"
    shown = {
        full_id: {
            "chunk_id": full_id,
            "doc_uuid": "doc-1",
            "filename": "10k.pdf",
            "page_start": 7,
            "ordinal": 2,
        }
    }
    out = citations_mod.humanize_answer_references(
        "Operating margin was 18.4% (8f3a2b1c).",
        shown_chunks=shown,
        docs_meta={"doc-1": {"filename": "10k.pdf"}},
    )
    assert "8f3a2b1c" not in out
    assert "(10k.pdf, p. 7, ¶ 3)" in out


def test_strengthened_prompts_include_cot_tot_cove_and_onboarding():
    from src.kc.modules.chat.prompts import (
        RESEARCH_PLAN_SYSTEM_PROMPT,
        SIMPLE_AGENT_SYSTEM_PROMPT,
        build_reasoning_effort_directive,
    )

    assert "Tree of Thoughts" in SIMPLE_AGENT_SYSTEM_PROMPT
    assert "Chain of Thought" in SIMPLE_AGENT_SYSTEM_PROMPT
    assert "Chain-of-Verification" in SIMPLE_AGENT_SYSTEM_PROMPT
    assert "tree_of_thoughts" in SIMPLE_AGENT_SYSTEM_PROMPT
    assert "<conversation_and_onboarding>" in SIMPLE_AGENT_SYSTEM_PROMPT
    assert "<workspace_manifest>" in SIMPLE_AGENT_SYSTEM_PROMPT
    assert "Breaking Down Every Point in Detail" not in SIMPLE_AGENT_SYSTEM_PROMPT
    assert "SURE" in RESEARCH_PLAN_SYSTEM_PROMPT and "IMPOSSIBLE" in RESEARCH_PLAN_SYSTEM_PROMPT

    low_dir = build_reasoning_effort_directive("low")
    med_dir = build_reasoning_effort_directive("medium")
    high_dir = build_reasoning_effort_directive("high")
    assert 'effort="low"' in low_dir
    assert 'effort="medium"' in med_dir
    assert 'effort="high"' in high_dir
    assert "tree_of_thoughts" in high_dir


async def test_tree_of_thoughts_does_not_bypass_citation_gate_and_emits_trace(monkeypatch):
    async def fake_search_chunks(session, project_uuid, query, *, k=12, excluded_docs=None, search_mode="hybrid"):
        return [
            {
                "chunk_id": "tot-chunk-1",
                "doc_uuid": "doc-1",
                "page_start": 2,
                "ordinal": 0,
                "text": "Architecture enforces a single transactional queue.",
            }
        ]

    class _DummySessionCtx:
        async def __aenter__(self):
            return object()

        async def __aexit__(self, *args):
            return None

    monkeypatch.setattr(tools_mod, "search_chunks", fake_search_chunks)
    monkeypatch.setattr(tools_mod, "SessionLocal", lambda: _DummySessionCtx())

    model = ScriptedChatModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "tree_of_thoughts",
                        "args": {
                            "problem": "Check queue design constraints",
                            "branches": [
                                {"id": "A", "hypothesis": "Single transactional queue", "verdict": "MAYBE"},
                                {"id": "B", "hypothesis": "External broker", "verdict": "MAYBE"},
                            ],
                            "selected_branch": "VERIFY_FIRST",
                            "cot_steps": ["Search queue constraint", "Evaluate conflict"],
                        },
                        "id": "tot-1",
                    }
                ],
            ),
            # Uncited project claim after ToT only -> citation gate MUST still reject once
            _submit_call(
                answer="The system uses a single transactional queue.",
                cited_chunk_ids=[],
                uses_project_facts=True,
                call_id="sub-1",
            ),
            AIMessage(
                content="",
                tool_calls=[{"name": "search", "args": {"query": "transactional queue"}, "id": "s-1"}],
            ),
            _submit_call(
                answer="The architecture enforces a single transactional queue (design.pdf, p. 2, ¶ 1).",
                cited_chunk_ids=["tot-chunk-1"],
                uses_project_facts=True,
                call_id="sub-2",
            ),
        ]
    )
    traces: list[dict[str, Any]] = []

    async def on_trace(step: dict[str, Any]) -> None:
        traces.append(step)

    res = await run_simple_agent(
        model=model,
        ctx=_make_ctx(),
        system_prompt="You are Rustin AI.",
        history=[],
        query="Should we switch to an external queue?",
        on_trace=on_trace,
        session=None,
    )

    assert res.citation_retry_used is True
    assert res.answer.cited_chunk_ids == ["tot-chunk-1"]
    assert any("ToT" in str(t.get("title") or "") for t in traces)


async def test_run_agentic_turn_injects_effort_directive(monkeypatch):
    from langchain_core.messages import SystemMessage

    model = ScriptedChatModel(
        responses=[_submit_call(answer="Here is how I can help.", uses_project_facts=False)]
    )
    monkeypatch.setattr(agent_mod, "chat_model_for_request", lambda **kwargs: (model, "fake/model"))

    res = await agent_mod.run_agentic_turn(
        session=None,
        project_uuid="proj-1",
        user_uuid="user-1",
        query="How can you help?",
        effort="high",
        consume_quota=False,
    )

    assert res["effort"] == "high"
    sys_msg = next(m for m in model.calls[0] if isinstance(m, SystemMessage))
    assert '<reasoning_mode effort="high">' in str(sys_msg.content)


async def test_looping_unknown_tool_calls_end_gracefully_without_recursion_error():
    """A free model that keeps calling a nonexistent tool must still end the turn with an answer."""
    looping = [
        AIMessage(content="", tool_calls=[{"name": "nope", "args": {}, "id": f"c{i}"}]) for i in range(5)
    ]  # max_tool_calls (3) + 2 rounds with tools bound
    final = AIMessage(content="I could not find that in the selected files.")
    model = ScriptedChatModel(responses=[*looping, final])
    ctx = _make_ctx(max_tool_calls=3)

    res = await run_simple_agent(
        model=model, ctx=ctx, system_prompt="sys", history=[], query="q", on_trace=None, session=None
    )

    assert res.answer.answer == "I could not find that in the selected files."
    # rounds = max_tool_calls + 2 bound calls, then one final call without tools
    assert res.llm_calls == 3 + 2 + 1


async def test_plain_text_reply_without_citation_data_gets_one_resubmit_request():
    model = ScriptedChatModel(
        responses=[
            AIMessage(content="The queue is stored in Postgres."),
            _submit_call(answer="Hello! How can I help?", uses_project_facts=False),
        ]
    )
    res = await run_simple_agent(
        model=model, ctx=_make_ctx(), system_prompt="sys", history=[], query="hi", on_trace=None, session=None
    )
    assert res.llm_calls == 2
    assert res.citation_retry_used is True
    assert res.answer.answer == "Hello! How can I help?"
    assert "[SUBMIT REQUIRED]" in str(model.calls[1][-1].content)


def test_trailing_fenced_citations_parsed_after_earlier_fenced_block():
    raw = (
        "Config:\n```json\n{\"a\": 1}\n```\nMore text.\n\n"
        "```json\n{\"chunk_ids\": [\"c1\"], \"node_uuids\": [], \"urls\": []}\n```"
    )
    parsed = citations_mod.parse_answer_with_citations(raw)
    assert parsed.cited_chunk_ids == ["c1"]
    assert "chunk_ids" not in parsed.answer
    assert '{"a": 1}' in parsed.answer


def test_humanizer_keeps_unresolvable_hex_and_digit_content():
    shown = {"3f2b6c1e-8a4d-4b7e-9c1f-0d2e3a4b5c6d": {"doc_uuid": "d1", "page_start": 1, "page_end": 1}}
    md5 = "9e107d9d372bb6826bd81d3542a419d6"
    text = f"checksum (MD5) is {md5}. Build chunk 20240115 failed; we have 3 docs 1234567 total."
    out = citations_mod.humanize_answer_references(text, shown_chunks=shown, docs_meta={"d1": {"filename": "a.pdf"}})
    assert md5 in out
    assert "chunk 20240115" in out
    assert "docs 1234567" in out


def test_humanizer_still_removes_unknown_full_uuids():
    out = citations_mod.humanize_answer_references(
        "See 99999999-9999-4999-8999-999999999999 for details.", shown_chunks={}
    )
    assert "99999999-9999" not in out


async def test_agent_forces_tool_choice_so_answers_are_structured():
    model = ScriptedChatModel(responses=[_submit_call(answer="Hi!", uses_project_facts=False)])
    res = await run_simple_agent(
        model=model, ctx=_make_ctx(), system_prompt="sys", history=[], query="hi", on_trace=None, session=None
    )
    assert model.tool_choice == "any"
    assert res.llm_calls == 1


async def test_provider_rejecting_tool_choice_falls_back_to_auto():
    class _RejectsForced(ScriptedChatModel):
        async def _agenerate(self, messages, stop=None, run_manager=None, **kwargs):
            if getattr(self, "tool_choice", None) == "any":
                raise ValueError("400: tool_choice is not supported by this provider")
            return await super()._agenerate(messages, stop=stop, run_manager=run_manager, **kwargs)

    model = _RejectsForced(responses=[_submit_call(answer="Hi!", uses_project_facts=False)])
    res = await run_simple_agent(
        model=model, ctx=_make_ctx(), system_prompt="sys", history=[], query="hi", on_trace=None, session=None
    )
    assert res.answer.answer == "Hi!"
    assert model.tool_choice is None


async def test_duplicate_submit_answer_calls_produce_two_tool_messages():
    dual_submit = AIMessage(
        content="",
        tool_calls=[
            {
                "name": "submit_answer",
                "args": {
                    "answer": "First draft.",
                    "cited_chunk_ids": [],
                    "cited_node_uuids": [],
                    "cited_urls": [],
                    "uses_project_facts": True,
                },
                "id": "sub-1",
            },
            {
                "name": "submit_answer",
                "args": {
                    "answer": "Second draft.",
                    "cited_chunk_ids": [],
                    "cited_node_uuids": [],
                    "cited_urls": [],
                    "uses_project_facts": True,
                },
                "id": "sub-2",
            },
        ],
    )
    model = ScriptedChatModel(
        responses=[
            dual_submit,
            # Gate asks for citations; model responds with two valid general-knowledge submits.
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "submit_answer",
                        "args": {"answer": "Draft A", "uses_project_facts": False},
                        "id": "sub-3",
                    },
                    {
                        "name": "submit_answer",
                        "args": {"answer": "Draft B", "uses_project_facts": False},
                        "id": "sub-4",
                    },
                ],
            ),
        ]
    )
    res = await run_simple_agent(
        model=model, ctx=_make_ctx(), system_prompt="sys", history=[], query="hi", on_trace=None, session=None
    )
    tool_msgs = [m for m in model.calls[1] if isinstance(m, ToolMessage)]
    assert [m.tool_call_id for m in tool_msgs] == ["sub-1", "sub-2"]
    assert all(m.content == "ANSWER_RECORDED" for m in tool_msgs)
    assert res.answer.answer == "Draft B"
