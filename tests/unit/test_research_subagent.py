"""Unit tests for the deep-research sub-agent runner and fixed harness (Plan 2 Task 6)."""
from __future__ import annotations

from typing import Any

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from src.kc.modules.chat import tools as tools_mod
from src.kc.modules.chat.tools import TurnToolContext
from src.kc.modules.research.prompts import SUBAGENT_HARNESS_PROMPT
from src.kc.modules.research.schema import (
    EvidenceItem,
    FindingsV1,
    Requirement,
    ResearchTask,
    TaskBudget,
)
from src.kc.modules.research.subagent import SubagentOutcome, run_subagent
from tests.unit.fakes import ScriptedChatModel


class _DummySessionCtx:
    async def __aenter__(self) -> object:
        return object()

    async def __aexit__(self, *args: object) -> None:
        return None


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


def _make_task(**overrides: Any) -> ResearchTask:
    defaults: dict[str, Any] = {
        "task_id": "T1",
        "objective": "Verify daily quota limits in the architecture docs.",
        "owns": ["R1"],
        "reads": [],
        "depends_on": [],
        "specialty": "Systems architect reviewing quota enforcement",
        "tools": ["search"],
        "budget": TaskBudget(max_tool_calls=4, max_output_tokens=2000),
        "acceptance_criteria": ["Identify the daily LLM call cap"],
        "out_of_scope": ["Frontend UI styling"],
    }
    defaults.update(overrides)
    return ResearchTask(**defaults)


def _reqs() -> list[Requirement]:
    return [Requirement(id="R1", text="What is the global daily LLM call cap?", source="question")]


def _submit_findings_msg(payload: dict[str, Any], *, call_id: str = "sub-1") -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[{"name": "submit_findings", "args": payload, "id": call_id}],
    )


def _valid_findings_payload(
    *,
    task_id: str = "T1",
    evidence_id: str = "chunk-1",
    quote: str = "Daily quota is 500 LLM calls globally.",
    extra_findings: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    findings: list[dict[str, Any]] = [
        {
            "claim": "The global daily cap is 500 LLM calls.",
            "requirement": "R1",
            "evidence": [{"id": evidence_id, "quote": quote}],
            "confidence": "high",
        }
    ]
    if extra_findings:
        findings.extend(extra_findings)
    return {
        "task_id": task_id,
        "status": "complete",
        "findings": findings,
        "criteria": [{"criterion": "Identify the daily LLM call cap", "met": True, "note": "Verified in design.pdf"}],
        "gaps": [],
        "conflicts": [],
        "suggested_followups": [],
    }


def _patch_search(monkeypatch: pytest.MonkeyPatch, chunks: list[dict[str, Any]]) -> None:
    async def fake_search_chunks(session, project_uuid, query, *, k=12, excluded_docs=None, search_mode="hybrid"):
        return list(chunks)

    monkeypatch.setattr(tools_mod, "search_chunks", fake_search_chunks)
    monkeypatch.setattr(tools_mod, "SessionLocal", lambda: _DummySessionCtx())


@pytest.mark.asyncio
async def test_subagent_submits_verified_findings(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_search(
        monkeypatch,
        [
            {
                "chunk_id": "chunk-1",
                "doc_uuid": "doc-1",
                "page_start": 2,
                "ordinal": 0,
                "text": "Global limits: Daily quota is 500 LLM calls globally.",
            }
        ],
    )
    model = ScriptedChatModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[{"name": "search", "args": {"query": "daily quota"}, "id": "c-search-1"}],
            ),
            _submit_findings_msg(_valid_findings_payload()),
        ]
    )
    requested_steps: list[str] = []
    events: list[tuple[str, dict[str, Any]]] = []

    def factory(step: str) -> ScriptedChatModel:
        requested_steps.append(step)
        return model

    async def emit(kind: str, payload: dict[str, Any]) -> None:
        events.append((kind, payload))

    outcome = await run_subagent(
        _make_task(),
        requirements=_reqs(),
        read_context="Prior note: focus on global limits.",
        ctx=_make_ctx(),
        model_factory=factory,
        session=None,
        emit=emit,
    )

    assert isinstance(outcome, SubagentOutcome)
    assert outcome.task_id == "T1"
    assert outcome.escalated is False
    assert outcome.llm_calls == 2
    assert requested_steps == ["subagent"]
    assert outcome.result.status == "complete"
    assert len(outcome.result.findings) == 1
    assert outcome.result.findings[0].verified is True
    assert outcome.result.findings[0].evidence[0].id == "chunk-1"
    assert [e.id for e in outcome.evidence] == ["chunk-1"]
    assert model.tool_choice == "any"
    # System prompt carries the fixed harness and specialty heading.
    sys_msg = str(model.calls[0][0].content)
    assert SUBAGENT_HARNESS_PROMPT in sys_msg
    assert "Systems architect reviewing quota enforcement" in sys_msg
    assert any(kind == "subagent_finished" for kind, _ in events)


@pytest.mark.asyncio
async def test_subagent_drops_findings_citing_unretrieved_ids(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_search(
        monkeypatch,
        [
            {
                "chunk_id": "chunk-real",
                "doc_uuid": "doc-1",
                "page_start": 1,
                "ordinal": 0,
                "text": "Daily quota is 500 LLM calls globally.",
            }
        ],
    )
    payload = _valid_findings_payload(
        evidence_id="chunk-real",
        extra_findings=[
            {
                "claim": "Fabricated claim about monthly budget.",
                "requirement": "R1",
                "evidence": [{"id": "chunk-never-retrieved", "quote": "Monthly budget is $999."}],
                "confidence": "high",
            },
            {
                "claim": "Misquoted claim on real chunk.",
                "requirement": "R1",
                "evidence": [{"id": "chunk-real", "quote": "This text does not appear anywhere in chunk."}],
                "confidence": "medium",
            },
        ],
    )
    model = ScriptedChatModel(
        responses=[
            AIMessage(content="", tool_calls=[{"name": "search", "args": {"query": "quota"}, "id": "s1"}]),
            _submit_findings_msg(payload),
        ]
    )

    async def emit(kind: str, data: dict[str, Any]) -> None:
        pass

    outcome = await run_subagent(
        _make_task(),
        requirements=_reqs(),
        read_context="",
        ctx=_make_ctx(),
        model_factory=lambda _step: model,
        session=None,
        emit=emit,
    )

    assert outcome.escalated is False
    assert len(outcome.result.findings) == 1
    assert outcome.result.findings[0].evidence[0].id == "chunk-real"
    assert outcome.result.findings[0].verified is True


@pytest.mark.asyncio
async def test_subagent_escalates_once_on_invalid_output(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_search(
        monkeypatch,
        [
            {
                "chunk_id": "chunk-1",
                "doc_uuid": "doc-1",
                "page_start": 1,
                "ordinal": 0,
                "text": "Daily quota is 500 LLM calls globally.",
            }
        ],
    )
    first_model = ScriptedChatModel(
        responses=[
            _submit_findings_msg({"task_id": "T1", "status": "bogus_status", "findings": [], "criteria": []}),
        ]
    )
    escalated_model = ScriptedChatModel(
        responses=[
            AIMessage(content="", tool_calls=[{"name": "search", "args": {"query": "quota"}, "id": "s2"}]),
            _submit_findings_msg(_valid_findings_payload()),
        ]
    )
    steps_called: list[str] = []

    def factory(step: str) -> ScriptedChatModel:
        steps_called.append(step)
        return first_model if step == "subagent" else escalated_model

    async def emit(kind: str, data: dict[str, Any]) -> None:
        pass

    outcome = await run_subagent(
        _make_task(),
        requirements=_reqs(),
        read_context="",
        ctx=_make_ctx(),
        model_factory=factory,
        session=None,
        emit=emit,
    )

    assert steps_called == ["subagent", "subagent_escalated"]
    assert outcome.escalated is True
    assert outcome.llm_calls == 3
    assert outcome.result.status == "complete"
    assert len(outcome.result.findings) == 1
    assert outcome.result.findings[0].verified is True


@pytest.mark.asyncio
async def test_subagent_failed_after_escalation() -> None:
    first_model = ScriptedChatModel(
        responses=[
            _submit_findings_msg({"not_a_valid_field": 123}),
        ]
    )
    escalated_model = ScriptedChatModel(
        responses=[
            AIMessage(content="I forgot to call submit_findings."),
        ]
    )
    steps_called: list[str] = []

    def factory(step: str) -> ScriptedChatModel:
        steps_called.append(step)
        return first_model if step == "subagent" else escalated_model

    async def emit(kind: str, data: dict[str, Any]) -> None:
        pass

    outcome = await run_subagent(
        _make_task(task_id="T7"),
        requirements=_reqs(),
        read_context="",
        ctx=_make_ctx(),
        model_factory=factory,
        session=None,
        emit=emit,
    )

    assert steps_called == ["subagent", "subagent_escalated"]
    assert outcome.escalated is True
    assert outcome.llm_calls == 2
    assert outcome.task_id == "T7"
    assert outcome.result == FindingsV1(task_id="T7", status="failed", findings=[], criteria=[])


@pytest.mark.asyncio
async def test_subagent_tools_limited_to_task_allowlist() -> None:
    # Even when ctx has allow_web=True, use_graph=True, and a session (which enables create_document),
    # a task listing only ["search"] gets ONLY search + submit_findings.
    model_search_only = ScriptedChatModel(
        responses=[
            _submit_findings_msg(
                {"task_id": "T1", "status": "complete", "findings": [], "criteria": []},
            )
        ]
    )

    async def emit(kind: str, data: dict[str, Any]) -> None:
        pass

    await run_subagent(
        _make_task(tools=["search", "unknown_invented_tool"]),
        requirements=_reqs(),
        read_context="",
        ctx=_make_ctx(allow_web=True, use_graph=True, session=object()),  # type: ignore[arg-type]
        model_factory=lambda _step: model_search_only,
        session=None,
        emit=emit,
    )
    names_search_only = {t.name for t in model_search_only.bound_tools}
    assert names_search_only == {"search", "submit_findings"}

    # With graph_search_tools + web_search (and allow_web=False), web_search must NOT be bound,
    # graph tools MUST be bound, and create_document / tree_of_thoughts must NEVER be bound.
    model_graph = ScriptedChatModel(
        responses=[
            _submit_findings_msg(
                {"task_id": "T1", "status": "complete", "findings": [], "criteria": []},
            )
        ]
    )
    await run_subagent(
        _make_task(tools=["graph_search_tools", "web_search", "web_fetch"]),
        requirements=_reqs(),
        read_context="",
        ctx=_make_ctx(allow_web=False, use_graph=True, session=object()),  # type: ignore[arg-type]
        model_factory=lambda _step: model_graph,
        session=None,
        emit=emit,
    )
    names_graph = {t.name for t in model_graph.bound_tools}
    assert "search_nodes" in names_graph
    assert "submit_findings" in names_graph
    assert "search" not in names_graph
    assert "web_search" not in names_graph
    assert "web_fetch" not in names_graph
    assert "create_document" not in names_graph
    assert "tree_of_thoughts" not in names_graph

    # With allow_web=True and web_search in task.tools, web_search IS bound (but not web_fetch).
    model_web = ScriptedChatModel(
        responses=[
            _submit_findings_msg(
                {"task_id": "T1", "status": "complete", "findings": [], "criteria": []},
            )
        ]
    )
    await run_subagent(
        _make_task(tools=["web_search"]),
        requirements=_reqs(),
        read_context="",
        ctx=_make_ctx(allow_web=True, use_graph=True, session=object()),  # type: ignore[arg-type]
        model_factory=lambda _step: model_web,
        session=None,
        emit=emit,
    )
    assert {t.name for t in model_web.bound_tools} == {"web_search", "submit_findings"}


@pytest.mark.asyncio
async def test_subagent_has_no_spawn_tool() -> None:
    model = ScriptedChatModel(
        responses=[
            _submit_findings_msg(
                {"task_id": "T1", "status": "complete", "findings": [], "criteria": []},
            )
        ]
    )

    async def emit(kind: str, data: dict[str, Any]) -> None:
        pass

    await run_subagent(
        _make_task(tools=["search", "graph_search_tools", "web_search", "web_fetch", "spawn_subagent", "spawn"]),
        requirements=_reqs(),
        read_context="",
        ctx=_make_ctx(allow_web=True, use_graph=True, session=object()),  # type: ignore[arg-type]
        model_factory=lambda _step: model,
        session=None,
        emit=emit,
    )
    bound_names = {t.name for t in model.bound_tools}
    assert not any("spawn" in name.lower() for name in bound_names)
    assert "create_document" not in bound_names
    assert "tree_of_thoughts" not in bound_names


@pytest.mark.asyncio
async def test_subagent_escalation_uses_fresh_context_no_evidence_leak(monkeypatch: pytest.MonkeyPatch) -> None:
    call_count = 0

    async def fake_search_chunks(session, project_uuid, query, *, k=12, excluded_docs=None, search_mode="hybrid"):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return [
                {
                    "chunk_id": "chunk-from-failed-attempt",
                    "doc_uuid": "doc-1",
                    "page_start": 1,
                    "text": "Stale evidence from attempt one.",
                }
            ]
        return [
            {
                "chunk_id": "chunk-from-retry",
                "doc_uuid": "doc-1",
                "page_start": 4,
                "text": "Fresh evidence from escalated attempt.",
            }
        ]

    monkeypatch.setattr(tools_mod, "search_chunks", fake_search_chunks)
    monkeypatch.setattr(tools_mod, "SessionLocal", lambda: _DummySessionCtx())

    first_model = ScriptedChatModel(
        responses=[
            AIMessage(content="", tool_calls=[{"name": "search", "args": {"query": "q1"}, "id": "s1"}]),
            _submit_findings_msg({"bad": True}),
        ]
    )
    # Escalated model retrieves chunk-from-retry, then tries to cite BOTH chunk-from-failed-attempt and chunk-from-retry.
    escalated_model = ScriptedChatModel(
        responses=[
            AIMessage(content="", tool_calls=[{"name": "search", "args": {"query": "q2"}, "id": "s2"}]),
            _submit_findings_msg(
                _valid_findings_payload(
                    evidence_id="chunk-from-retry",
                    quote="Fresh evidence from escalated attempt.",
                    extra_findings=[
                        {
                            "claim": "Leaked claim from attempt 1.",
                            "requirement": "R1",
                            "evidence": [
                                {"id": "chunk-from-failed-attempt", "quote": "Stale evidence from attempt one."}
                            ],
                            "confidence": "high",
                        }
                    ],
                )
            ),
        ]
    )

    async def emit(kind: str, data: dict[str, Any]) -> None:
        pass

    outcome = await run_subagent(
        _make_task(),
        requirements=_reqs(),
        read_context="",
        ctx=_make_ctx(),
        model_factory=lambda step: first_model if step == "subagent" else escalated_model,
        session=None,
        emit=emit,
    )

    assert outcome.escalated is True
    assert [e.id for e in outcome.evidence] == ["chunk-from-retry"]
    assert len(outcome.result.findings) == 1
    assert outcome.result.findings[0].evidence[0].id == "chunk-from-retry"


@pytest.mark.asyncio
async def test_subagent_tool_choice_falls_back_to_auto_once() -> None:
    class _RejectsForced(ScriptedChatModel):
        async def _agenerate(self, messages, stop=None, run_manager=None, **kwargs):
            if getattr(self, "tool_choice", None) == "any":
                raise ValueError("400: tool_choice=any is not supported")
            return await super()._agenerate(messages, stop=stop, run_manager=run_manager, **kwargs)

    model = _RejectsForced(
        responses=[
            _submit_findings_msg({"task_id": "T1", "status": "complete", "findings": [], "criteria": []}),
        ]
    )

    async def emit(kind: str, data: dict[str, Any]) -> None:
        pass

    outcome = await run_subagent(
        _make_task(),
        requirements=_reqs(),
        read_context="",
        ctx=_make_ctx(),
        model_factory=lambda _step: model,
        session=None,
        emit=emit,
    )

    assert outcome.escalated is False
    assert outcome.result.status == "complete"
    assert model.tool_choice is None


@pytest.mark.asyncio
async def test_subagent_budget_exhausted_triggers_final_submit_now(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_search(
        monkeypatch,
        [
            {
                "chunk_id": "chunk-1",
                "doc_uuid": "doc-1",
                "page_start": 1,
                "text": "Daily quota is 500 LLM calls globally.",
            }
        ],
    )
    model = ScriptedChatModel(
        responses=[
            AIMessage(content="", tool_calls=[{"name": "search", "args": {"query": "quota"}, "id": "s1"}]),
            # Tool budget (max_tool_calls=1) is now spent -> runner asks for final submit_findings.
            _submit_findings_msg(_valid_findings_payload()),
        ]
    )

    async def emit(kind: str, data: dict[str, Any]) -> None:
        pass

    outcome = await run_subagent(
        _make_task(budget=TaskBudget(max_tool_calls=1, max_output_tokens=2000)),
        requirements=_reqs(),
        read_context="",
        ctx=_make_ctx(),
        model_factory=lambda _step: model,
        session=None,
        emit=emit,
    )

    assert outcome.llm_calls == 2
    assert outcome.result.status == "complete"
    assert len(outcome.result.findings) == 1
    assert {t.name for t in model.bound_tools} == {"submit_findings"}


@pytest.mark.asyncio
async def test_subagent_answers_every_duplicate_submit_findings_id(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_search(
        monkeypatch,
        [
            {
                "chunk_id": "chunk-1",
                "doc_uuid": "doc-1",
                "page_start": 1,
                "text": "Daily quota is 500 LLM calls globally.",
            }
        ],
    )
    # First turn emits a search AND two submit_findings calls; runner must answer ALL three call IDs
    # before invoking the model again so OpenAI-compatible APIs never see an unanswered tool_call_id.
    first_turn = AIMessage(
        content="",
        tool_calls=[
            {"name": "search", "args": {"query": "quota"}, "id": "s1"},
            {
                "name": "submit_findings",
                "args": {"task_id": "T1", "status": "partial", "findings": [], "criteria": []},
                "id": "sub-1",
            },
            {
                "name": "submit_findings",
                "args": {"task_id": "T1", "status": "partial", "findings": [], "criteria": []},
                "id": "sub-2",
            },
        ],
    )
    model = ScriptedChatModel(
        responses=[
            first_turn,
            _submit_findings_msg(_valid_findings_payload()),
        ]
    )

    async def emit(kind: str, data: dict[str, Any]) -> None:
        pass

    outcome = await run_subagent(
        _make_task(),
        requirements=_reqs(),
        read_context="",
        ctx=_make_ctx(),
        model_factory=lambda _step: model,
        session=None,
        emit=emit,
    )

    assert outcome.result.status == "complete"
    tool_msgs = [m for m in model.calls[1] if isinstance(m, ToolMessage)]
    assert [m.tool_call_id for m in tool_msgs] == ["s1", "sub-1", "sub-2"]


@pytest.mark.asyncio
async def test_subagent_can_cite_upstream_ledger_for_synthesis_task() -> None:
    upstream = {
        "chunk-up-1": EvidenceItem(
            id="chunk-up-1",
            type="chunk",
            doc_uuid="doc-1",
            page=3,
            title="final.pdf",
            text="ProofPath uses Bayesian Knowledge Tracing to track skill mastery.",
        )
    }
    model = ScriptedChatModel(
        responses=[
            _submit_findings_msg(
                _valid_findings_payload(
                    task_id="T6",
                    evidence_id="chunk-up-1",
                    quote="ProofPath uses Bayesian Knowledge Tracing to track skill mastery.",
                )
            )
        ]
    )

    async def emit(kind: str, data: dict[str, Any]) -> None:
        pass

    outcome = await run_subagent(
        _make_task(
            task_id="T6",
            reads=["T1"],
            depends_on=["T1"],
            tools=[],
            budget=TaskBudget(max_tool_calls=0, max_output_tokens=2000),
        ),
        requirements=_reqs(),
        read_context="### Task T1 (complete)\n- [R1] ProofPath uses BKT (evidence: chunk-up-1)",
        ctx=_make_ctx(max_tool_calls=0),
        model_factory=lambda _step: model,
        session=None,
        emit=emit,
        upstream_ledger=upstream,
    )

    assert outcome.escalated is False
    assert outcome.result.status == "complete"
    assert len(outcome.result.findings) == 1
    assert outcome.result.findings[0].verified is True
    assert outcome.result.findings[0].evidence[0].id == "chunk-up-1"


@pytest.mark.asyncio
async def test_subagent_web_fetch_can_fetch_upstream_urls(monkeypatch: pytest.MonkeyPatch) -> None:
    fetched_url = "https://example.org/ieee-830"
    upstream = {
        fetched_url: EvidenceItem(
            id=fetched_url,
            type="url",
            url=fetched_url,
            title="IEEE 830 Guide",
            text="Short snippet from T1 web_search.",
        )
    }

    async def fake_fetch(url: str) -> dict[str, Any]:
        return {
            "url": url,
            "content": "IEEE 830 mandates Section 1 Introduction, Section 2 Overall Description, and Section 3 Specific Requirements.",
        }

    monkeypatch.setattr(tools_mod, "fetch_safe_page", fake_fetch)

    model = ScriptedChatModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[{"name": "web_fetch", "args": {"url": fetched_url}, "id": "wf-1"}],
            ),
            _submit_findings_msg(
                _valid_findings_payload(
                    task_id="T5",
                    evidence_id=fetched_url,
                    quote="Section 1 Introduction, Section 2 Overall Description, and Section 3 Specific Requirements.",
                )
            ),
        ]
    )

    async def emit(kind: str, data: dict[str, Any]) -> None:
        pass

    outcome = await run_subagent(
        _make_task(
            task_id="T5",
            reads=["T1"],
            depends_on=["T1"],
            tools=["web_fetch"],
            budget=TaskBudget(max_tool_calls=4, max_output_tokens=2000),
        ),
        requirements=_reqs(),
        read_context=f"### Task T1 (complete)\nURL: {fetched_url}",
        ctx=_make_ctx(allow_web=True),
        model_factory=lambda _step: model,
        session=None,
        emit=emit,
        upstream_ledger=upstream,
    )

    assert outcome.escalated is False
    assert len(outcome.result.findings) == 1
    assert outcome.result.findings[0].verified is True
    assert outcome.result.findings[0].evidence[0].id == fetched_url


@pytest.mark.asyncio
async def test_subagent_tool_limits_override_respects_task_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_search(
        monkeypatch,
        [
            {
                "chunk_id": "chunk-1",
                "doc_uuid": "doc-1",
                "page_start": 1,
                "text": "Daily quota is 500 LLM calls globally.",
            }
        ],
    )
    # 6 distinct search calls exceed chat's agent_tool_limits["search"] == 4,
    # but MUST succeed when tool_limits_override={} and task budget max_tool_calls=6.
    ctx = _make_ctx(max_tool_calls=6, tool_limits_override={})
    tools = tools_mod.build_turn_tools(ctx)
    search_tool = next(t for t in tools if t.name == "search")
    for i in range(6):
        out = await search_tool.ainvoke({"query": f"query-{i}"})
        assert not out.startswith("LIMIT_REACHED"), f"call {i + 1} hit chat cap: {out}"
    seventh = await search_tool.ainvoke({"query": "query-6"})
    assert seventh.startswith("LIMIT_REACHED:")


@pytest.mark.asyncio
async def test_subagent_breaks_out_of_repeated_limit_reached_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_search(
        monkeypatch,
        [{"chunk_id": "chunk-1", "doc_uuid": "doc-1", "page_start": 1, "text": "Daily quota is 500 LLM calls globally."}],
    )
    # Chat cap allows 1 search, task budget says 6; model keeps requesting searches -> runner stops spinning.
    ctx = _make_ctx(max_tool_calls=6, tool_limits_override={"search": 1})
    model = ScriptedChatModel(
        responses=[
            AIMessage(content="", tool_calls=[{"name": "search", "args": {"query": "q1"}, "id": "s1"}]),
            AIMessage(content="", tool_calls=[{"name": "search", "args": {"query": "q2"}, "id": "s2"}]),
            AIMessage(content="", tool_calls=[{"name": "search", "args": {"query": "q3"}, "id": "s3"}]),
            _submit_findings_msg(_valid_findings_payload()),
        ]
    )

    async def emit(kind: str, data: dict[str, Any]) -> None:
        pass

    outcome = await run_subagent(
        _make_task(budget=TaskBudget(max_tool_calls=6, max_output_tokens=2000)),
        requirements=_reqs(),
        read_context="",
        ctx=ctx,
        model_factory=lambda _step: model,
        session=None,
        emit=emit,
    )

    assert outcome.result.status == "complete"
    assert outcome.llm_calls == 4
    assert len(outcome.result.findings) == 1


@pytest.mark.asyncio
async def test_subagent_repairs_minor_submit_schema_error_without_losing_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_search(
        monkeypatch,
        [
            {
                "chunk_id": "chunk-1",
                "doc_uuid": "doc-1",
                "page_start": 1,
                "text": "Daily quota is 500 LLM calls globally.",
            }
        ],
    )
    # Turn 1 retrieves evidence; Turn 2 submits FindingsV1 with an empty evidence list (validation error);
    # Runner gives the same model ONE in-context repair turn instead of discarding retrieved evidence.
    first_model = ScriptedChatModel(
        responses=[
            AIMessage(content="", tool_calls=[{"name": "search", "args": {"query": "quota"}, "id": "s1"}]),
            _submit_findings_msg(
                {
                    "task_id": "T1",
                    "status": "complete",
                    "findings": [
                        {
                            "claim": "The global daily cap is 500 LLM calls.",
                            "requirement": "R1",
                            "evidence": [],
                            "confidence": "high",
                        }
                    ],
                    "criteria": [],
                }
            ),
            _submit_findings_msg(_valid_findings_payload()),
        ]
    )
    steps_called: list[str] = []

    def factory(step: str) -> ScriptedChatModel:
        steps_called.append(step)
        return first_model

    async def emit(kind: str, data: dict[str, Any]) -> None:
        pass

    outcome = await run_subagent(
        _make_task(),
        requirements=_reqs(),
        read_context="",
        ctx=_make_ctx(),
        model_factory=factory,
        session=None,
        emit=emit,
    )

    assert steps_called == ["subagent"]
    assert outcome.escalated is False
    assert outcome.llm_calls == 3
    assert outcome.result.status == "complete"
    assert len(outcome.result.findings) == 1
    assert outcome.result.findings[0].verified is True
    assert outcome.result.findings[0].evidence[0].id == "chunk-1"


@pytest.mark.asyncio
async def test_subagent_repairs_citations_when_all_findings_fail_verification(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_search(
        monkeypatch,
        [
            {
                "chunk_id": "chunk-abc123",
                "doc_uuid": "doc-1",
                "page_start": 5,
                "text": "Daily quota is 500 LLM calls globally across all projects.",
            }
        ],
    )
    # Turn 1 retrieves chunk-abc123; Turn 2 submits finding citing "(design.pdf, p. 5)" instead of chunk_id;
    # Runner rejects with actionable TOOL_ERROR and gives 1 in-context repair turn so the model fixes the ID.
    model = ScriptedChatModel(
        responses=[
            AIMessage(content="", tool_calls=[{"name": "search", "args": {"query": "quota"}, "id": "s1"}]),
            _submit_findings_msg(
                _valid_findings_payload(
                    evidence_id="(design.pdf, p. 5)",
                    quote="Daily quota is 500 LLM calls globally.",
                )
            ),
            _submit_findings_msg(
                _valid_findings_payload(
                    evidence_id="chunk-abc123",
                    quote="Daily quota is 500 LLM calls globally",
                )
            ),
        ]
    )
    emitted: list[tuple[str, dict[str, Any]]] = []

    async def emit(kind: str, data: dict[str, Any]) -> None:
        emitted.append((kind, data))

    outcome = await run_subagent(
        _make_task(),
        requirements=_reqs(),
        read_context="",
        ctx=_make_ctx(),
        model_factory=lambda _step: model,
        session=None,
        emit=emit,
    )

    assert outcome.escalated is False
    assert outcome.llm_calls == 3
    assert len(outcome.result.findings) == 1
    assert outcome.result.findings[0].verified is True
    assert outcome.result.findings[0].evidence[0].id == "chunk-abc123"
    # Verify the model actually received the citation error ToolMessage before its repair turn.
    repair_turn_msgs = model.calls[2]
    assert any(
        isinstance(m, ToolMessage) and "chunk-abc123" in str(m.content) and "citation" in str(m.content).lower()
        for m in repair_turn_msgs
    )


@pytest.mark.asyncio
async def test_subagent_keeps_full_upstream_page_text_when_urls_are_seeded() -> None:
    """Seeding upstream urls for web_fetch stores a 280-char snippet; it must not shadow the full
    upstream text, or a quote past char 280 is wrongly rejected as quote_mismatch."""
    url = "https://example.org/long-page"
    deep_quote = "The retention window for audit logs is exactly 400 days."
    upstream = {
        url: EvidenceItem(id=url, type="url", url=url, title="Long page", text=("Preamble. " * 40) + deep_quote)
    }
    model = ScriptedChatModel(
        responses=[
            _submit_findings_msg(_valid_findings_payload(task_id="T7", evidence_id=url, quote=deep_quote))
        ]
    )

    async def emit(kind: str, data: dict[str, Any]) -> None:
        pass

    outcome = await run_subagent(
        _make_task(
            task_id="T7",
            reads=["T1"],
            depends_on=["T1"],
            tools=["web_fetch"],
            budget=TaskBudget(max_tool_calls=4, max_output_tokens=2000),
        ),
        requirements=_reqs(),
        read_context=f"### Task T1 (complete)\nURL: {url}",
        ctx=_make_ctx(allow_web=True),
        model_factory=lambda _step: model,
        session=None,
        emit=emit,
        upstream_ledger=upstream,
    )

    assert len(outcome.result.findings) == 1
    assert outcome.result.findings[0].verified is True
    assert len(model.calls) == 1  # no citation-repair turn was needed


@pytest.mark.asyncio
async def test_subagent_search_accepts_filenames_and_cites_user_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen_excluded: list[list[str] | None] = []

    async def fake_search_chunks(session, project_uuid, query, *, k=12, excluded_docs=None, search_mode="hybrid"):
        seen_excluded.append(list(excluded_docs) if excluded_docs is not None else None)
        return [{"chunk_id": "chunk-1", "doc_uuid": "doc-1", "page_start": 1, "text": "Uses Postgres."}]

    monkeypatch.setattr(tools_mod, "search_chunks", fake_search_chunks)
    monkeypatch.setattr(tools_mod, "SessionLocal", lambda: _DummySessionCtx())

    ctx = _make_ctx(
        source_scope=["doc-1", "doc-2"],
        docs_meta={
            "doc-1": {"filename": "design.pdf", "doc_kind": "pdf", "page_count": 5},
            "doc-2": {"filename": "notes.pdf", "doc_kind": "pdf", "page_count": 2},
        },
    )
    model = ScriptedChatModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[
                    {"name": "search", "args": {"query": "database", "files": ["design.pdf"]}, "id": "s-file"}
                ],
            ),
            _submit_findings_msg(
                _valid_findings_payload(
                    evidence_id="user_context",
                    quote="Our system targets 10k concurrent users.",
                )
            ),
        ]
    )

    async def emit(kind: str, data: dict[str, Any]) -> None:
        pass

    outcome = await run_subagent(
        _make_task(),
        requirements=_reqs(),
        read_context="",
        ctx=ctx,
        model_factory=lambda _step: model,
        session=None,
        emit=emit,
        question="Design our backend. Our system targets 10k concurrent users.",
    )
    assert seen_excluded == [["doc-2"]]
    assert len(outcome.result.findings) == 1
    assert outcome.result.findings[0].verified is True
    assert outcome.result.findings[0].evidence[0].id == "user_context"
