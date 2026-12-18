"""Unit tests for the deep-research orchestrator planning graph (Plan 2 Task 7)."""
from __future__ import annotations

import json
from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from src.kc.modules.research import events as events_mod
from src.kc.modules.research import graph as graph_mod
from src.kc.modules.research.graph import (
    AnalyseOutput,
    PlanOutput,
    PlanQAOutput,
    ReportDraftOutput,
    ReportSection,
    ReportSentence,
    ReportVerificationOutput,
    RequirementsOutput,
    build_research_graph,
)
from src.kc.modules.research.schema import (
    CriterionResult,
    EvidenceItem,
    EvidenceRef,
    Finding,
    FindingsV1,
    PlanViolation,
    Requirement,
    ResearchTask,
    TaskBudget,
)
from src.kc.modules.research.state import ResearchContext, merge_by_key
from src.kc.modules.research.subagent import SubagentOutcome
from tests.unit.fakes import ScriptedChatModel


def _make_context(**overrides: Any) -> ResearchContext:
    defaults: dict[str, Any] = {
        "run_uuid": "11111111-1111-4111-8111-111111111111",
        "project_uuid": "proj-1",
        "user_uuid": "user-1",
        "convo_uuid": "convo-1",
        "mode": "managed",
        "model_set": "nvidia",
        "tier_map": {"light": "L", "medium": "M", "reasoning": "R"},
        "byok_model": None,
        "byok_api_key": None,
        "base_url": None,
        "serp_api_key": None,
        "web_enabled": False,
        "source_scope": ["doc-1"],
        "excluded_docs": [],
        "docs_meta": {"doc-1": {"filename": "arch.pdf", "doc_kind": "pdf", "page_count": 10}},
    }
    defaults.update(overrides)
    return ResearchContext(**defaults)


def _req(rid: str = "R1", text: str = "Check database engine", source: str = "question") -> Requirement:
    return Requirement(id=rid, text=text, source=source)  # type: ignore[arg-type]


def _task(
    tid: str = "T1",
    owns: list[str] | None = None,
    tools: list[str] | None = None,
    depends_on: list[str] | None = None,
) -> ResearchTask:
    return ResearchTask(
        task_id=tid,
        objective=f"Investigate {tid}",
        owns=owns if owns is not None else ["R1"],
        reads=[],
        depends_on=depends_on or [],
        specialty="Backend systems analyst",
        tools=tools if tools is not None else ["search"],
        budget=TaskBudget(max_tool_calls=4, max_output_tokens=2000),
        acceptance_criteria=[f"Verify {tid}"],
    )


def _patch_graph_deps(
    monkeypatch: pytest.MonkeyPatch,
    models_by_step: dict[str, ScriptedChatModel],
) -> tuple[list[tuple[str, str, dict[str, Any]]], list[tuple[str, bool]]]:
    emitted: list[tuple[str, str, dict[str, Any]]] = []
    step_calls: list[tuple[str, bool]] = []

    async def fake_emit(run_uuid: str, kind: str, payload: dict[str, Any]) -> None:
        emitted.append((run_uuid, kind, payload))

    def fake_model_for_step(step: str, **kwargs: Any) -> ScriptedChatModel:
        step_calls.append((step, bool(kwargs.get("reasoning", True))))
        return models_by_step[step]

    monkeypatch.setattr(events_mod, "emit", fake_emit)
    monkeypatch.setattr(graph_mod, "model_for_step", fake_model_for_step)
    return emitted, step_calls


def test_merge_by_key_merges_dicts() -> None:
    assert merge_by_key({"T1": "a"}, {"T2": "b"}) == {"T1": "a", "T2": "b"}
    assert merge_by_key({"T1": "a"}, {"T1": "updated"}) == {"T1": "updated"}


def _fake_subagent_factory():
    async def _fake_subagent(task: ResearchTask, **kwargs: Any) -> SubagentOutcome:
        rid = task.owns[0] if task.owns else "R1"
        ev_id = f"ev-{task.task_id}"
        return SubagentOutcome(
            task_id=task.task_id,
            result=FindingsV1(
                task_id=task.task_id,
                status="complete",
                findings=[
                    Finding(
                        claim=f"Verified claim for {rid}",
                        requirement=rid,
                        evidence=[EvidenceRef(id=ev_id, quote="Verified source quote.")],
                        confidence="high",
                        verified=True,
                    )
                ],
                criteria=[CriterionResult(criterion=f"Verify {task.task_id}", met=True)],
            ),
            evidence=[EvidenceItem(id=ev_id, type="chunk", doc_uuid="doc-1", page=1, title="arch.pdf", text="Verified source quote.")],
            llm_calls=1,
            escalated=False,
        )

    return _fake_subagent


@pytest.mark.asyncio
async def test_no_questions_skips_clarify_interrupt(monkeypatch: pytest.MonkeyPatch) -> None:
    models = {
        "analyse": ScriptedChatModel(responses=[AnalyseOutput(questions=[])]),
        "requirements": ScriptedChatModel(responses=[RequirementsOutput(requirements=[_req("R1")])]),
        "plan": ScriptedChatModel(responses=[PlanOutput(tasks=[_task("T1", owns=["R1"])])]),
        "plan_qa": ScriptedChatModel(responses=[PlanQAOutput(violations=[])]),
        "report": ScriptedChatModel(
            responses=[
                ReportDraftOutput(
                    title="Report",
                    executive_summary="Summary.",
                    sections=[
                        ReportSection(
                            requirement_id="R1",
                            heading="DB",
                            sentences=[ReportSentence(text="Uses Postgres.", evidence_ids=["ev-T1"])],
                        )
                    ],
                )
            ]
        ),
        "verify": ScriptedChatModel(responses=[ReportVerificationOutput(verdicts=[])]),
    }
    emitted, step_calls = _patch_graph_deps(monkeypatch, models)
    monkeypatch.setattr(graph_mod, "run_subagent", _fake_subagent_factory())

    graph = build_research_graph(InMemorySaver())
    cfg = {"configurable": {"thread_id": "run-skip-clarify"}}
    ctx = _make_context()

    out = await graph.ainvoke({"question": "What DB does this project use?"}, config=cfg, context=ctx)
    interrupts = out.get("__interrupt__") or []
    assert len(interrupts) == 1
    assert interrupts[0].value["type"] == "approve_plan"
    assert len(interrupts[0].value["requirements"]) == 1
    assert len(interrupts[0].value["tasks"]) == 1
    assert interrupts[0].value["violations"] == []
    # plan_qa MUST build with reasoning=False (Ruling 3).
    assert ("plan_qa", False) in step_calls
    assert any(kind == "analyse_completed" for _, kind, _ in emitted)
    assert not any(kind == "clarify_completed" for _, kind, _ in emitted)

    # Approve advances through execution + verified report cleanly.
    final = await graph.ainvoke(Command(resume={"action": "approve"}), config=cfg, context=ctx)
    assert "__interrupt__" not in final
    assert final["stop_reason"] == "satisfied"
    assert final["llm_calls"] == 7  # 4 planning + 1 subagent + 1 report + 1 verify


@pytest.mark.asyncio
async def test_clarify_interrupt_and_resume(monkeypatch: pytest.MonkeyPatch) -> None:
    models = {
        "analyse": ScriptedChatModel(
            responses=[AnalyseOutput(questions=["Which environment?", "Include cost estimates?"])]
        ),
        "requirements": ScriptedChatModel(
            responses=[
                RequirementsOutput(
                    requirements=[
                        _req("R1", "Analyze prod database", source="question"),
                        _req("R2", "Include monthly cost estimates", source="clarification"),
                    ]
                )
            ]
        ),
        "plan": ScriptedChatModel(
            responses=[PlanOutput(tasks=[_task("T1", owns=["R1"]), _task("T2", owns=["R2"])])]
        ),
        "plan_qa": ScriptedChatModel(responses=[PlanQAOutput(violations=[])]),
    }
    emitted, _ = _patch_graph_deps(monkeypatch, models)

    graph = build_research_graph(InMemorySaver())
    cfg = {"configurable": {"thread_id": "run-clarify"}}
    ctx = _make_context()

    paused = await graph.ainvoke({"question": "Audit our DB setup"}, config=cfg, context=ctx)
    interrupts = paused.get("__interrupt__") or []
    assert len(interrupts) == 1
    assert interrupts[0].value == {
        "type": "clarify",
        "questions": ["Which environment?", "Include cost estimates?"],
    }

    resumed = await graph.ainvoke(
        Command(resume={"answers": ["Production", "Yes, monthly"]}),
        config=cfg,
        context=ctx,
    )
    interrupts2 = resumed.get("__interrupt__") or []
    assert len(interrupts2) == 1
    assert interrupts2[0].value["type"] == "approve_plan"
    assert len(resumed["clarifications"]) == 2
    assert resumed["clarifications"][0]["answer"] == "Production"
    assert any(kind == "clarify_completed" for _, kind, _ in emitted)

    # Requirements prompt must include the clarification answers.
    req_prompt = str(models["requirements"].calls[0][-1].content)
    assert "Production" in req_prompt
    assert "Yes, monthly" in req_prompt


@pytest.mark.asyncio
async def test_invalid_plan_repaired_then_approval_interrupt(monkeypatch: pytest.MonkeyPatch) -> None:
    # First plan violates completeness (misses R2) and uses disallowed web_search (web_enabled=False).
    # Second plan fixes deterministic issues, then fails plan_qa independence check.
    # Third plan passes both deterministic validation and plan_qa.
    models = {
        "analyse": ScriptedChatModel(responses=[AnalyseOutput(questions=[])]),
        "requirements": ScriptedChatModel(
            responses=[RequirementsOutput(requirements=[_req("R1"), _req("R2", "Check caching")])]
        ),
        "plan": ScriptedChatModel(
            responses=[
                PlanOutput(tasks=[_task("T1", owns=["R1"], tools=["search", "web_search"])]),
                PlanOutput(
                    tasks=[
                        _task("T1", owns=["R1"]),
                        _task("T2", owns=["R2"]),
                        _task("T3", owns=[]),  # extra task to prove replan replaces old tasks
                    ]
                ),
                PlanOutput(tasks=[_task("T1", owns=["R1"]), _task("T2", owns=["R2"])]),
            ]
        ),
        "plan_qa": ScriptedChatModel(
            responses=[
                PlanQAOutput(
                    violations=[
                        PlanViolation(
                            rule="independence",
                            detail="T3 overlaps with T1 and owns no requirements.",
                            task_ids=["T1", "T3"],
                        )
                    ]
                ),
                PlanQAOutput(violations=[]),
            ]
        ),
    }
    _patch_graph_deps(monkeypatch, models)

    graph = build_research_graph(InMemorySaver())
    cfg = {"configurable": {"thread_id": "run-repair"}}
    ctx = _make_context(web_enabled=False)

    out = await graph.ainvoke({"question": "Compare DB and cache"}, config=cfg, context=ctx)
    interrupts = out.get("__interrupt__") or []
    assert len(interrupts) == 1
    payload = interrupts[0].value
    assert payload["type"] == "approve_plan"
    assert payload["violations"] == []
    # Stale T3 from repair round 1 must NOT linger after repair round 2 replaced tasks.
    assert sorted(t["task_id"] for t in payload["tasks"]) == ["T1", "T2"]
    assert len(models["plan"].calls) == 3
    # Second planner call received the deterministic violations in its prompt.
    assert "R2" in str(models["plan"].calls[1][-1].content)
    assert "web_search" in str(models["plan"].calls[1][-1].content)


@pytest.mark.asyncio
async def test_repair_limit_returns_plan_with_violations(monkeypatch: pytest.MonkeyPatch) -> None:
    # Review Focus 3: planner never fixes completeness; after research_max_repair_rounds (2),
    # approval interrupt returns with violations attached (never a 500 or infinite loop).
    bad_plan = PlanOutput(tasks=[_task("T1", owns=["R1"])])
    models = {
        "analyse": ScriptedChatModel(responses=[AnalyseOutput(questions=[])]),
        "requirements": ScriptedChatModel(
            responses=[RequirementsOutput(requirements=[_req("R1"), _req("R2", "Missing req")])]
        ),
        "plan": ScriptedChatModel(responses=[bad_plan, bad_plan, bad_plan]),
        "plan_qa": ScriptedChatModel(responses=[]),
    }
    _patch_graph_deps(monkeypatch, models)

    graph = build_research_graph(InMemorySaver())
    cfg = {"configurable": {"thread_id": "run-repair-limit"}}
    ctx = _make_context()

    out = await graph.ainvoke({"question": "Audit all layers"}, config=cfg, context=ctx)
    interrupts = out.get("__interrupt__") or []
    assert len(interrupts) == 1
    payload = interrupts[0].value
    assert payload["type"] == "approve_plan"
    assert len(models["plan"].calls) == 3  # initial + 2 repair rounds
    assert len(payload["violations"]) >= 1
    assert any(v["rule"] == "completeness" and "R2" in v["requirement_ids"] for v in payload["violations"])


@pytest.mark.asyncio
async def test_edit_requirements_replans(monkeypatch: pytest.MonkeyPatch) -> None:
    models = {
        "analyse": ScriptedChatModel(responses=[AnalyseOutput(questions=[])]),
        "requirements": ScriptedChatModel(responses=[RequirementsOutput(requirements=[_req("R1", "Check DB")])]),
        "plan": ScriptedChatModel(
            responses=[
                PlanOutput(tasks=[_task("T1", owns=["R1"])]),
                # After user edit (adds R2, edits R1): first replan is invalid, second fixes it
                # proving repair_round was reset to 0 on edit.
                PlanOutput(tasks=[_task("T1", owns=["R1"])]),
                PlanOutput(tasks=[_task("T1", owns=["R1"]), _task("T2", owns=["R2"])]),
            ]
        ),
        "plan_qa": ScriptedChatModel(
            responses=[
                PlanQAOutput(violations=[]),
                PlanQAOutput(violations=[]),
            ]
        ),
    }
    _patch_graph_deps(monkeypatch, models)

    graph = build_research_graph(InMemorySaver())
    cfg = {"configurable": {"thread_id": "run-edit"}}
    ctx = _make_context()

    first_pause = await graph.ainvoke({"question": "Check DB"}, config=cfg, context=ctx)
    assert first_pause["__interrupt__"][0].value["type"] == "approve_plan"

    second_pause = await graph.ainvoke(
        Command(
            resume={
                "action": "edit",
                "requirements": [
                    {"id": "R1", "text": "Check DB and connection pooling", "source": "question"},
                    {"id": "R2", "text": "Check Redis TTL settings", "source": "question"},
                ],
                "note": "Focus on production latency.",
            }
        ),
        config=cfg,
        context=ctx,
    )
    interrupts = second_pause.get("__interrupt__") or []
    assert len(interrupts) == 1
    payload = interrupts[0].value
    assert payload["type"] == "approve_plan"
    assert payload["violations"] == []
    assert sorted(t["task_id"] for t in payload["tasks"]) == ["T1", "T2"]
    # Changed and newly added requirements are marked source="user_edit".
    assert all(r["source"] == "user_edit" for r in payload["requirements"])
    assert "Focus on production latency." in str(models["plan"].calls[1][-1].content)


@pytest.mark.asyncio
async def test_state_and_checkpoint_contain_no_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    byok_secret = "sk-or-SECRET-NEVER-PERSIST"
    serp_secret = "serp-SECRET-NEVER-PERSIST"

    models = {
        "analyse": ScriptedChatModel(responses=[AnalyseOutput(questions=["Scope?"])]),
        "requirements": ScriptedChatModel(responses=[RequirementsOutput(requirements=[_req("R1")])]),
        "plan": ScriptedChatModel(responses=[PlanOutput(tasks=[_task("T1", owns=["R1"])])]),
        "plan_qa": ScriptedChatModel(responses=[PlanQAOutput(violations=[])]),
        "report": ScriptedChatModel(
            responses=[
                ReportDraftOutput(
                    title="Security Report",
                    executive_summary="Summary.",
                    sections=[
                        ReportSection(
                            requirement_id="R1",
                            heading="Security",
                            sentences=[ReportSentence(text="No leaks.", evidence_ids=["ev-T1"])],
                        )
                    ],
                )
            ]
        ),
        "verify": ScriptedChatModel(responses=[ReportVerificationOutput(verdicts=[])]),
    }
    emitted, _ = _patch_graph_deps(monkeypatch, models)
    monkeypatch.setattr(graph_mod, "run_subagent", _fake_subagent_factory())

    checkpointer = InMemorySaver()
    graph = build_research_graph(checkpointer)
    cfg = {"configurable": {"thread_id": "run-no-secrets"}}
    ctx = _make_context(
        mode="byok",
        byok_model="custom/model",
        byok_api_key=byok_secret,
        serp_api_key=serp_secret,
        web_enabled=True,
    )

    r1 = await graph.ainvoke({"question": "Audit security"}, config=cfg, context=ctx)
    r2 = await graph.ainvoke(Command(resume={"answers": ["API only"]}), config=cfg, context=ctx)
    r3 = await graph.ainvoke(Command(resume={"action": "approve"}), config=cfg, context=ctx)

    # Check final returned states, emitted events, and EVERY checkpoint/metadata/pending_writes entry.
    blobs = [
        json.dumps(r1, default=str),
        json.dumps(r2, default=str),
        json.dumps(r3, default=str),
        json.dumps(emitted, default=str),
    ]
    checkpoints = [cp async for cp in checkpointer.alist(cfg)]
    assert len(checkpoints) >= 3
    for cp in checkpoints:
        blobs.append(json.dumps(cp.checkpoint, default=str))
        blobs.append(json.dumps(cp.metadata, default=str))
        blobs.append(json.dumps(cp.pending_writes, default=str))

    combined = "\n".join(blobs)
    assert byok_secret not in combined
    assert serp_secret not in combined


@pytest.mark.asyncio
async def test_clarify_skip_and_edit_preserves_unchanged_source_and_returns_violations(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bad_plan = PlanOutput(tasks=[_task("T1", owns=["R1"])])
    models = {
        "analyse": ScriptedChatModel(responses=[AnalyseOutput(questions=["Any constraints?"])]),
        "requirements": ScriptedChatModel(
            responses=[RequirementsOutput(requirements=[_req("R1", "Original R1", source="question")])]
        ),
        "plan": ScriptedChatModel(
            responses=[
                # Initial plan passes.
                PlanOutput(tasks=[_task("T1", owns=["R1"])]),
                # After edit adding R2, planner fails all 3 attempts (initial + 2 repairs).
                bad_plan,
                bad_plan,
                bad_plan,
            ]
        ),
        "plan_qa": ScriptedChatModel(responses=[PlanQAOutput(violations=[])]),
    }
    _patch_graph_deps(monkeypatch, models)

    graph = build_research_graph(InMemorySaver())
    cfg = {"configurable": {"thread_id": "run-skip-and-bad-edit"}}
    ctx = _make_context()

    p1 = await graph.ainvoke({"question": "Check R1"}, config=cfg, context=ctx)
    assert p1["__interrupt__"][0].value["type"] == "clarify"

    # Skip clarify -> reaches approve_plan.
    p2 = await graph.ainvoke(Command(resume="skip"), config=cfg, context=ctx)
    assert p2["clarifications"] == []
    assert p2["__interrupt__"][0].value["type"] == "approve_plan"

    # Edit: keep R1 unchanged, add R2; planner fails repair limit -> approve_plan returns with violations.
    p3 = await graph.ainvoke(
        Command(
            resume={
                "action": "edit",
                "requirements": [
                    {"id": "R1", "text": "Original R1", "source": "question"},
                    {"id": "R2", "text": "New unplannable req", "source": "question"},
                ],
                "note": "Please include R2",
            }
        ),
        config=cfg,
        context=ctx,
    )
    payload = p3["__interrupt__"][0].value
    assert payload["type"] == "approve_plan"
    sources = {r["id"]: r["source"] for r in payload["requirements"]}
    assert sources == {"R1": "question", "R2": "user_edit"}
    assert any(v["rule"] == "completeness" and "R2" in v["requirement_ids"] for v in payload["violations"])


@pytest.mark.asyncio
async def test_multi_source_adds_order_of_relevance_question_unless_already_provided(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    models = {
        "analyse": ScriptedChatModel(
            responses=[
                AnalyseOutput(questions=["Q1?", "Q2?", "Q3?", "Q4?", "Q5?"]),
                AnalyseOutput(questions=[], source_priority="spec_v2.pdf overrides notes.pdf"),
            ]
        ),
        "requirements": ScriptedChatModel(
            responses=[
                RequirementsOutput(requirements=[_req("R1")]),
                RequirementsOutput(requirements=[_req("R1")]),
            ]
        ),
        "plan": ScriptedChatModel(
            responses=[
                PlanOutput(tasks=[_task("T1", owns=["R1"])]),
                PlanOutput(tasks=[_task("T1", owns=["R1"])]),
            ]
        ),
        "plan_qa": ScriptedChatModel(
            responses=[PlanQAOutput(violations=[]), PlanQAOutput(violations=[])]
        ),
    }
    _patch_graph_deps(monkeypatch, models)
    ctx_multi = _make_context(
        source_scope=["doc-1", "doc-2"],
        docs_meta={
            "doc-1": {"filename": "spec_v2.pdf", "doc_kind": "pdf", "page_count": 5},
            "doc-2": {"filename": "notes.pdf", "doc_kind": "pdf", "page_count": 3},
        },
    )

    # Case 1: multiple sources -> preserves the model's clarification questions without regex hijacking.
    g1 = build_research_graph(InMemorySaver())
    cfg1 = {"configurable": {"thread_id": "prio-q-1"}}
    p1 = await g1.ainvoke({"question": "Write an SRS for our platform"}, config=cfg1, context=ctx_multi)
    intr = p1["__interrupt__"][0].value
    assert intr["type"] == "clarify"
    assert len(intr["questions"]) == 5
    assert intr["questions"] == ["Q1?", "Q2?", "Q3?", "Q4?", "Q5?"]

    resumed = await g1.ainvoke(
        Command(resume={"answers": ["", "", "", "", "Prioritize spec_v2.pdf over notes.pdf"]}),
        config=cfg1,
        context=ctx_multi,
    )
    assert resumed["clarifications"] == [
        {"question": "Q5?", "answer": "Prioritize spec_v2.pdf over notes.pdf"}
    ]

    # Case 2: priority already provided -> does NOT force a clarify interrupt.
    g2 = build_research_graph(InMemorySaver())
    cfg2 = {"configurable": {"thread_id": "prio-q-2"}}
    p2 = await g2.ainvoke(
        {"question": "Write an SRS; prioritize spec_v2.pdf over notes.pdf if conflicts occur."},
        config=cfg2,
        context=ctx_multi,
    )
    assert p2["__interrupt__"][0].value["type"] == "approve_plan"
    assert p2["source_priority"] == "spec_v2.pdf overrides notes.pdf"
