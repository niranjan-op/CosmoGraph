"""Unit tests for the deep-research orchestrator execution half: waves, caps, and verified report (Plan 2 Task 8)."""
from __future__ import annotations

import asyncio
from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from src.kc.core.config import settings
from src.kc.modules.research import events as events_mod
from src.kc.modules.research import graph as graph_mod
from src.kc.modules.research.graph import (
    AnalyseOutput,
    FollowupPlanOutput,
    PlanOutput,
    PlanQAOutput,
    ReportDraftOutput,
    ReportSection,
    ReportSentence,
    ReportVerificationOutput,
    RequirementsOutput,
    SentenceVerdict,
    build_research_graph,
)
from src.kc.modules.research.schema import (
    CriterionResult,
    EvidenceItem,
    EvidenceRef,
    Finding,
    FindingsV1,
    Requirement,
    ResearchTask,
    TaskBudget,
)
from src.kc.modules.research.state import ResearchContext
from src.kc.modules.research.subagent import SubagentOutcome
from src.kc.modules.usage.budget import AppShutdownError
from tests.unit.fakes import ScriptedChatModel


def _make_context(**overrides: Any) -> ResearchContext:
    defaults: dict[str, Any] = {
        "run_uuid": "22222222-2222-4222-8222-222222222222",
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


def _req(rid: str, text: str = "Requirement") -> Requirement:
    return Requirement(id=rid, text=text, source="question")


def _task(
    tid: str,
    *,
    owns: list[str],
    depends_on: list[str] | None = None,
    reads: list[str] | None = None,
    tools: list[str] | None = None,
) -> ResearchTask:
    return ResearchTask(
        task_id=tid,
        objective=f"Research {tid}",
        owns=owns,
        reads=reads or [],
        depends_on=depends_on or [],
        specialty="Domain analyst",
        tools=tools or ["search"],
        budget=TaskBudget(max_tool_calls=4, max_output_tokens=2000),
        acceptance_criteria=[f"Complete {tid}"],
    )


def _outcome(
    tid: str,
    *,
    req_id: str | None = None,
    ev_id: str = "c1",
    quote: str = "Verified passage quote text.",
    verified: bool = True,
    status: str = "complete",
    conflicts: list[str] | None = None,
    llm_calls: int = 2,
) -> SubagentOutcome:
    findings = []
    evidence = []
    if req_id is not None:
        findings.append(
            Finding(
                claim=f"Verified claim for {req_id}",
                requirement=req_id,
                evidence=[EvidenceRef(id=ev_id, quote=quote)],
                confidence="high",
                verified=verified,
            )
        )
        evidence.append(
            EvidenceItem(
                id=ev_id,
                type="chunk",
                doc_uuid="doc-1",
                page=2,
                title="arch.pdf",
                text=f"Source text: {quote}",
            )
        )
    return SubagentOutcome(
        task_id=tid,
        result=FindingsV1(
            task_id=tid,
            status=status,  # type: ignore[arg-type]
            findings=findings,
            criteria=[CriterionResult(criterion=f"Complete {tid}", met=(status == "complete"))],
            conflicts=conflicts or [],
        ),
        evidence=evidence,
        llm_calls=llm_calls,
        escalated=False,
    )


def _simple_report_draft(
    req_ids: list[str],
    ev_by_req: dict[str, list[str]],
    *,
    gaps: list[str] | None = None,
    conflicts: list[str] | None = None,
) -> ReportDraftOutput:
    sections = [
        ReportSection(
            requirement_id=rid,
            heading=f"Findings for {rid}",
            sentences=[ReportSentence(text=f"Fact about {rid}.", evidence_ids=ev_by_req.get(rid, []))],
        )
        for rid in req_ids
        if ev_by_req.get(rid)
    ]
    return ReportDraftOutput(
        title="Deep Research Report",
        executive_summary="Summary of verified findings.",
        sections=sections,
        evidence_gaps=gaps or [],
        conflicts=conflicts or [],
    )


def _patch_deps(
    monkeypatch: pytest.MonkeyPatch,
    models_by_step: dict[str, ScriptedChatModel],
    fake_run_subagent: Any | None = None,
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
    if fake_run_subagent is not None:
        monkeypatch.setattr(graph_mod, "run_subagent", fake_run_subagent)
    return emitted, step_calls


async def _run_past_approval(
    graph: Any,
    cfg: dict[str, Any],
    ctx: ResearchContext,
    question: str = "Deep dive",
) -> dict[str, Any]:
    paused = await graph.ainvoke({"question": question}, config=cfg, context=ctx)
    assert paused["__interrupt__"][0].value["type"] == "approve_plan"
    return await graph.ainvoke(Command(resume={"action": "approve"}), config=cfg, context=ctx)


@pytest.mark.asyncio
async def test_parallel_wave_runs_ready_tasks_together(monkeypatch: pytest.MonkeyPatch) -> None:
    started: set[str] = set()
    both_started = asyncio.Event()

    async def fake_subagent(task: ResearchTask, **kwargs: Any) -> SubagentOutcome:
        started.add(task.task_id)
        if started == {"T1", "T2"}:
            both_started.set()
        await asyncio.wait_for(both_started.wait(), timeout=2.0)
        rid = task.owns[0]
        return _outcome(task.task_id, req_id=rid, ev_id=f"ev-{task.task_id}")

    models = {
        "analyse": ScriptedChatModel(responses=[AnalyseOutput(questions=[])]),
        "requirements": ScriptedChatModel(responses=[RequirementsOutput(requirements=[_req("R1"), _req("R2")])]),
        "plan": ScriptedChatModel(responses=[PlanOutput(tasks=[_task("T1", owns=["R1"]), _task("T2", owns=["R2"])])]),
        "plan_qa": ScriptedChatModel(responses=[PlanQAOutput(violations=[])]),
        "report": ScriptedChatModel(
            responses=[_simple_report_draft(["R1", "R2"], {"R1": ["ev-T1"], "R2": ["ev-T2"]})]
        ),
        "verify": ScriptedChatModel(responses=[ReportVerificationOutput(verdicts=[])]),
    }
    _patch_deps(monkeypatch, models, fake_subagent)

    graph = build_research_graph(InMemorySaver())
    final = await _run_past_approval(graph, {"configurable": {"thread_id": "par-1"}}, _make_context())

    assert started == {"T1", "T2"}
    assert final["stop_reason"] == "satisfied"
    assert final["report"] is not None
    assert len(final["report"]["sections"]) == 2


@pytest.mark.asyncio
async def test_dependent_task_waits_for_dependency(monkeypatch: pytest.MonkeyPatch) -> None:
    order: list[str] = []
    seen_read_ctx: dict[str, str] = {}
    seen_upstream: dict[str, dict[str, EvidenceItem]] = {}

    async def fake_subagent(
        task: ResearchTask,
        *,
        read_context: str,
        upstream_ledger: dict[str, EvidenceItem] | None = None,
        **kwargs: Any,
    ) -> SubagentOutcome:
        order.append(task.task_id)
        seen_read_ctx[task.task_id] = read_context
        seen_upstream[task.task_id] = dict(upstream_ledger or {})
        return _outcome(task.task_id, req_id=task.owns[0], ev_id=f"ev-{task.task_id}")

    models = {
        "analyse": ScriptedChatModel(responses=[AnalyseOutput(questions=[])]),
        "requirements": ScriptedChatModel(responses=[RequirementsOutput(requirements=[_req("R1"), _req("R2")])]),
        "plan": ScriptedChatModel(
            responses=[
                PlanOutput(
                    tasks=[
                        _task("T1", owns=["R1"]),
                        _task("T2", owns=["R2"], depends_on=["T1"], reads=["T1"]),
                    ]
                )
            ]
        ),
        "plan_qa": ScriptedChatModel(responses=[PlanQAOutput(violations=[])]),
        "report": ScriptedChatModel(
            responses=[_simple_report_draft(["R1", "R2"], {"R1": ["ev-T1"], "R2": ["ev-T2"]})]
        ),
        "verify": ScriptedChatModel(responses=[ReportVerificationOutput(verdicts=[])]),
    }
    _patch_deps(monkeypatch, models, fake_subagent)

    graph = build_research_graph(InMemorySaver())
    final = await _run_past_approval(graph, {"configurable": {"thread_id": "dep-1"}}, _make_context())

    assert order == ["T1", "T2"]
    assert "Verified claim for R1" in seen_read_ctx["T2"]
    assert "Verified passage quote text." in seen_read_ctx["T2"]
    assert "ev-T1" in seen_upstream["T2"]
    assert seen_upstream["T1"] == {}
    assert final["stop_reason"] == "satisfied"


@pytest.mark.asyncio
async def test_resume_after_crash_does_not_rerun_finished_tasks(monkeypatch: pytest.MonkeyPatch) -> None:
    # Review Focus 1: T1 and T2 finish before T3 crashes; resuming on the same InMemorySaver
    # replays pending writes so T1 and T2 are NOT re-executed, only T3 runs again.
    call_counts = {"T1": 0, "T2": 0, "T3": 0}
    finished_siblings = 0
    siblings_done = asyncio.Event()
    crashed_once = False

    async def fake_subagent(task: ResearchTask, **kwargs: Any) -> SubagentOutcome:
        nonlocal finished_siblings, crashed_once
        call_counts[task.task_id] += 1
        if task.task_id == "T3" and not crashed_once:
            await asyncio.wait_for(siblings_done.wait(), timeout=2.0)
            await asyncio.sleep(0.02)
            crashed_once = True
            raise RuntimeError("simulated worker crash mid-wave")
        out = _outcome(task.task_id, req_id=task.owns[0], ev_id=f"ev-{task.task_id}")
        if task.task_id in ("T1", "T2"):
            finished_siblings += 1
            if finished_siblings == 2:
                siblings_done.set()
        return out

    models = {
        "analyse": ScriptedChatModel(responses=[AnalyseOutput(questions=[])]),
        "requirements": ScriptedChatModel(
            responses=[RequirementsOutput(requirements=[_req("R1"), _req("R2"), _req("R3")])]
        ),
        "plan": ScriptedChatModel(
            responses=[
                PlanOutput(
                    tasks=[
                        _task("T1", owns=["R1"]),
                        _task("T2", owns=["R2"]),
                        _task("T3", owns=["R3"]),
                    ]
                )
            ]
        ),
        "plan_qa": ScriptedChatModel(responses=[PlanQAOutput(violations=[])]),
        "report": ScriptedChatModel(
            responses=[
                _simple_report_draft(
                    ["R1", "R2", "R3"],
                    {"R1": ["ev-T1"], "R2": ["ev-T2"], "R3": ["ev-T3"]},
                )
            ]
        ),
        "verify": ScriptedChatModel(responses=[ReportVerificationOutput(verdicts=[])]),
    }
    _patch_deps(monkeypatch, models, fake_subagent)

    checkpointer = InMemorySaver()
    graph = build_research_graph(checkpointer)
    cfg = {"configurable": {"thread_id": "crash-resume-1"}}
    ctx = _make_context()

    paused = await graph.ainvoke({"question": "Three parallel topics"}, config=cfg, context=ctx)
    assert paused["__interrupt__"][0].value["type"] == "approve_plan"

    with pytest.raises(RuntimeError, match="simulated worker crash"):
        await graph.ainvoke(Command(resume={"action": "approve"}), config=cfg, context=ctx)

    assert call_counts == {"T1": 1, "T2": 1, "T3": 1}

    # Re-invoke the same thread with the same checkpointer: T1 and T2 must NOT re-run.
    final = await graph.ainvoke(None, config=cfg, context=ctx)
    assert call_counts == {"T1": 1, "T2": 1, "T3": 2}
    assert final["stop_reason"] == "satisfied"
    assert final["report"] is not None


@pytest.mark.asyncio
async def test_followup_wave_targets_unmet_requirements_only(monkeypatch: pytest.MonkeyPatch) -> None:
    ran_tasks: list[tuple[str, list[str]]] = []

    async def fake_subagent(task: ResearchTask, **kwargs: Any) -> SubagentOutcome:
        ran_tasks.append((task.task_id, list(task.owns)))
        if task.task_id == "T1":
            return _outcome("T1", req_id="R1", ev_id="ev-T1")
        if task.task_id == "T2":
            # Wave 1 T2 yields 0 verified findings -> R2 stays unmet.
            return _outcome("T2", req_id=None, status="partial")
        return _outcome(task.task_id, req_id="R2", ev_id="ev-T3")

    models = {
        "analyse": ScriptedChatModel(responses=[AnalyseOutput(questions=[])]),
        "requirements": ScriptedChatModel(responses=[RequirementsOutput(requirements=[_req("R1"), _req("R2")])]),
        "plan": ScriptedChatModel(responses=[PlanOutput(tasks=[_task("T1", owns=["R1"]), _task("T2", owns=["R2"])])]),
        "plan_qa": ScriptedChatModel(responses=[PlanQAOutput(violations=[])]),
        "assess": ScriptedChatModel(responses=[FollowupPlanOutput(tasks=[_task("T3", owns=["R2"])])]),
        "report": ScriptedChatModel(
            responses=[_simple_report_draft(["R1", "R2"], {"R1": ["ev-T1"], "R2": ["ev-T3"]})]
        ),
        "verify": ScriptedChatModel(responses=[ReportVerificationOutput(verdicts=[])]),
    }
    _patch_deps(monkeypatch, models, fake_subagent)

    graph = build_research_graph(InMemorySaver())
    final = await _run_past_approval(graph, {"configurable": {"thread_id": "followup-1"}}, _make_context())

    assert ran_tasks == [("T1", ["R1"]), ("T2", ["R2"]), ("T3", ["R2"])]
    assert final["stop_reason"] == "satisfied"
    # Assess prompt asked specifically about unmet R2, not R1.
    assess_prompt = str(models["assess"].calls[0][-1].content)
    assert "R2" in assess_prompt


@pytest.mark.asyncio
async def test_stops_after_max_waves_with_evidence_gaps(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "research_max_waves", 2)
    wave_counter = 0

    async def fake_subagent(task: ResearchTask, **kwargs: Any) -> SubagentOutcome:
        nonlocal wave_counter
        wave_counter += 1
        # Always yields a new verified finding for R1 (so progress >= 1), leaving R2 unmet.
        return _outcome(task.task_id, req_id="R1", ev_id=f"ev-{wave_counter}")

    models = {
        "analyse": ScriptedChatModel(responses=[AnalyseOutput(questions=[])]),
        "requirements": ScriptedChatModel(
            responses=[RequirementsOutput(requirements=[_req("R1", "Req one"), _req("R2", "Hard-to-find req")])]
        ),
        "plan": ScriptedChatModel(responses=[PlanOutput(tasks=[_task("T1", owns=["R1"]), _task("T2", owns=["R2"])])]),
        "plan_qa": ScriptedChatModel(responses=[PlanQAOutput(violations=[])]),
        "assess": ScriptedChatModel(responses=[FollowupPlanOutput(tasks=[_task("T3", owns=["R2"])])]),
        "report": ScriptedChatModel(
            responses=[_simple_report_draft(["R1"], {"R1": ["ev-1"]}, gaps=["R2: Hard-to-find req"])]
        ),
        "verify": ScriptedChatModel(responses=[ReportVerificationOutput(verdicts=[])]),
    }
    _patch_deps(monkeypatch, models, fake_subagent)

    graph = build_research_graph(InMemorySaver())
    final = await _run_past_approval(graph, {"configurable": {"thread_id": "maxwaves-1"}}, _make_context())

    assert final["stop_reason"] == "max_waves"
    assert final["wave"] == 2
    assert any("R2" in gap for gap in final["report"]["evidence_gaps"])


@pytest.mark.asyncio
async def test_global_cap_interrupt_offers_wait_and_report_now(monkeypatch: pytest.MonkeyPatch) -> None:
    # Part 1: global cap hit mid-wave -> offers ["report_now", "wait"] with resets_at; choosing "wait" resumes.
    hit_once = False

    async def fake_subagent_wait(task: ResearchTask, **kwargs: Any) -> SubagentOutcome:
        nonlocal hit_once
        if not hit_once:
            hit_once = True
            raise AppShutdownError(reason_code="GLOBAL_DAILY_LLM_CALLS")
        return _outcome(task.task_id, req_id="R1", ev_id="ev-T1")

    models_wait = {
        "analyse": ScriptedChatModel(responses=[AnalyseOutput(questions=[])]),
        "requirements": ScriptedChatModel(responses=[RequirementsOutput(requirements=[_req("R1")])]),
        "plan": ScriptedChatModel(responses=[PlanOutput(tasks=[_task("T1", owns=["R1"])])]),
        "plan_qa": ScriptedChatModel(responses=[PlanQAOutput(violations=[])]),
        "report": ScriptedChatModel(responses=[_simple_report_draft(["R1"], {"R1": ["ev-T1"]})]),
        "verify": ScriptedChatModel(responses=[ReportVerificationOutput(verdicts=[])]),
    }
    _patch_deps(monkeypatch, models_wait, fake_subagent_wait)

    graph = build_research_graph(InMemorySaver())
    cfg = {"configurable": {"thread_id": "global-cap-wait"}}
    ctx = _make_context()

    paused_cap = await _run_past_approval(graph, cfg, ctx)
    intr = paused_cap["__interrupt__"][0].value
    assert intr["type"] == "cap_hit"
    assert intr["reason"] == "global"
    assert intr["options"] == ["report_now", "wait"]
    assert isinstance(intr["resets_at"], str) and "T" in intr["resets_at"]

    resumed_wait = await graph.ainvoke(Command(resume="wait"), config=cfg, context=ctx)
    assert resumed_wait["stop_reason"] == "satisfied"
    assert resumed_wait["report"] is not None

    # Part 2: choosing "report_now" skips retrying the capped subagent and writes report immediately.
    subagent_calls = 0

    async def fake_subagent_report_now(task: ResearchTask, **kwargs: Any) -> SubagentOutcome:
        nonlocal subagent_calls
        subagent_calls += 1
        raise AppShutdownError(reason_code="GLOBAL_DAILY_LLM_CALLS")

    models_now = {
        "analyse": ScriptedChatModel(responses=[AnalyseOutput(questions=[])]),
        "requirements": ScriptedChatModel(responses=[RequirementsOutput(requirements=[_req("R1")])]),
        "plan": ScriptedChatModel(responses=[PlanOutput(tasks=[_task("T1", owns=["R1"])])]),
        "plan_qa": ScriptedChatModel(responses=[PlanQAOutput(violations=[])]),
        "report": ScriptedChatModel(responses=[_simple_report_draft([], {}, gaps=["R1: not researched yet"])]),
        "verify": ScriptedChatModel(responses=[ReportVerificationOutput(verdicts=[])]),
    }
    _patch_deps(monkeypatch, models_now, fake_subagent_report_now)

    graph2 = build_research_graph(InMemorySaver())
    cfg2 = {"configurable": {"thread_id": "global-cap-now"}}
    paused_cap2 = await _run_past_approval(graph2, cfg2, ctx)
    assert paused_cap2["__interrupt__"][0].value["reason"] == "global"
    assert subagent_calls == 1

    resumed_now = await graph2.ainvoke(Command(resume="report_now"), config=cfg2, context=ctx)
    assert subagent_calls == 1  # did NOT re-run the capped subagent
    assert resumed_now["stop_reason"] == "global_cap"
    assert resumed_now["report"] is not None


@pytest.mark.asyncio
async def test_run_budget_interrupt_offers_report_now_only(monkeypatch: pytest.MonkeyPatch) -> None:
    # Planning takes 4 LLM calls; set cap to 6 so wave 1 (2 calls -> total 6) hits per-run budget with R2 unmet.
    monkeypatch.setattr(settings, "research_max_llm_calls_per_run", 6)

    async def fake_subagent(task: ResearchTask, **kwargs: Any) -> SubagentOutcome:
        if task.task_id == "T1":
            return _outcome("T1", req_id="R1", ev_id="ev-T1", llm_calls=1)
        return _outcome("T2", req_id=None, status="partial", llm_calls=1)

    models = {
        "analyse": ScriptedChatModel(responses=[AnalyseOutput(questions=[])]),
        "requirements": ScriptedChatModel(responses=[RequirementsOutput(requirements=[_req("R1"), _req("R2")])]),
        "plan": ScriptedChatModel(responses=[PlanOutput(tasks=[_task("T1", owns=["R1"]), _task("T2", owns=["R2"])])]),
        "plan_qa": ScriptedChatModel(responses=[PlanQAOutput(violations=[])]),
        "report": ScriptedChatModel(responses=[_simple_report_draft(["R1"], {"R1": ["ev-T1"]}, gaps=["R2"])]),
        "verify": ScriptedChatModel(responses=[ReportVerificationOutput(verdicts=[])]),
    }
    _patch_deps(monkeypatch, models, fake_subagent)

    graph = build_research_graph(InMemorySaver())
    cfg = {"configurable": {"thread_id": "budget-cap-1"}}
    ctx = _make_context()

    paused = await _run_past_approval(graph, cfg, ctx)
    intr = paused["__interrupt__"][0].value
    assert intr == {
        "type": "cap_hit",
        "reason": "run_budget",
        "options": ["report_now"],
    }

    final = await graph.ainvoke(Command(resume="report_now"), config=cfg, context=ctx)
    assert final["stop_reason"] == "budget"
    assert final["report"] is not None


@pytest.mark.asyncio
async def test_report_cites_only_verified_findings(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_subagent(task: ResearchTask, **kwargs: Any) -> SubagentOutcome:
        return _outcome("T1", req_id="R1", ev_id="ev-verified")

    # Writer emits 3 sentences:
    # 0: cites ev-verified (verified -> kept)
    # 1: cites ev-fabricated (not in verified ledger -> stripped deterministically)
    # 2: cites ev-verified, but verify_report marks it unsupported -> stripped by verify_report
    draft = ReportDraftOutput(
        title="Audit Report",
        executive_summary="Supported summary point. Invented summary claim.",
        sections=[
            ReportSection(
                requirement_id="R1",
                heading="Database",
                sentences=[
                    ReportSentence(text="Supported fact from arch.pdf.", evidence_ids=["ev-verified"]),
                    ReportSentence(text="Fabricated fact with fake citation.", evidence_ids=["ev-fabricated"]),
                    ReportSentence(text="Overclaimed sentence on real chunk.", evidence_ids=["ev-verified"]),
                ],
            )
        ],
        evidence_gaps=[],
        conflicts=[],
    )
    models = {
        "analyse": ScriptedChatModel(responses=[AnalyseOutput(questions=[])]),
        "requirements": ScriptedChatModel(responses=[RequirementsOutput(requirements=[_req("R1")])]),
        "plan": ScriptedChatModel(responses=[PlanOutput(tasks=[_task("T1", owns=["R1"])])]),
        "plan_qa": ScriptedChatModel(responses=[PlanQAOutput(violations=[])]),
        "report": ScriptedChatModel(responses=[draft]),
        "verify": ScriptedChatModel(
            responses=[
                ReportVerificationOutput(
                    verdicts=[
                        SentenceVerdict(section_index=0, sentence_index=0, supported=True),
                        # After deterministic filtering, sentence index 1 is "Overclaimed sentence..."
                        SentenceVerdict(section_index=0, sentence_index=1, supported=False, reason="Not in quote"),
                        # Executive-summary sentences are verified in the same call as section=-1.
                        SentenceVerdict(section_index=-1, sentence_index=1, supported=False, reason="Unsupported"),
                    ]
                )
            ]
        ),
    }
    _, step_calls = _patch_deps(monkeypatch, models, fake_subagent)

    graph = build_research_graph(InMemorySaver())
    final = await _run_past_approval(graph, {"configurable": {"thread_id": "report-verify-1"}}, _make_context())

    # verify_report MUST build with reasoning=False (Ruling 2).
    assert ("verify", False) in step_calls
    report = final["report"]
    kept_texts = [s["text"] for sec in report["sections"] for s in sec["sentences"]]
    assert kept_texts == ["Supported fact from arch.pdf."]
    assert [c["id"] for c in report["citations"]] == ["ev-verified"]
    assert "Fabricated fact" not in report["markdown"]
    assert "Overclaimed sentence" not in report["markdown"]
    assert report["executive_summary"] == "Supported summary point."
    assert "Invented summary claim" not in report["markdown"]
    assert len(models["verify"].calls) == 1  # summary shares the single verifier call


@pytest.mark.asyncio
async def test_open_conflicts_spawn_at_most_one_reconciliation_task_and_report(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # When order of relevance / source priority is ALREADY provided, conflicts proceed automatically
    # without pausing, spawn at most ONE reconciliation task, and report any persistent conflict.
    ran_ids: list[str] = []

    async def fake_subagent(task: ResearchTask, **kwargs: Any) -> SubagentOutcome:
        ran_ids.append(task.task_id)
        if task.task_id == "T1":
            return _outcome("T1", req_id="R1", ev_id="ev-T1", conflicts=["Doc A says 50ms; Doc B says 500ms"])
        # Reconciliation task T2 runs once and cannot resolve the contradiction.
        return _outcome("T2", req_id=None, status="complete", conflicts=["Doc A says 50ms; Doc B says 500ms"])

    models = {
        "analyse": ScriptedChatModel(
            responses=[AnalyseOutput(questions=[], source_priority="Prefer Doc A over Doc B")]
        ),
        "requirements": ScriptedChatModel(responses=[RequirementsOutput(requirements=[_req("R1")])]),
        "plan": ScriptedChatModel(responses=[PlanOutput(tasks=[_task("T1", owns=["R1"])])]),
        "plan_qa": ScriptedChatModel(responses=[PlanQAOutput(violations=[])]),
        "assess": ScriptedChatModel(responses=[FollowupPlanOutput(tasks=[_task("T2", owns=[])])]),
        "report": ScriptedChatModel(
            responses=[
                _simple_report_draft(
                    ["R1"],
                    {"R1": ["ev-T1"]},
                    conflicts=["Doc A says 50ms; Doc B says 500ms"],
                )
            ]
        ),
        "verify": ScriptedChatModel(responses=[ReportVerificationOutput(verdicts=[])]),
    }
    _patch_deps(monkeypatch, models, fake_subagent)

    graph = build_research_graph(InMemorySaver())
    final = await _run_past_approval(graph, {"configurable": {"thread_id": "conflict-1"}}, _make_context())

    assert ran_ids == ["T1", "T2"]
    assert len(models["assess"].calls) == 1  # spawned at most ONE reconciliation task
    assert final["stop_reason"] == "satisfied"
    assert "Doc A says 50ms; Doc B says 500ms" in final["report"]["conflicts"]
    assert "Conflicts" in final["report"]["markdown"]


@pytest.mark.asyncio
async def test_open_conflicts_interrupt_user_when_no_source_priority_and_resume(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_subagent(task: ResearchTask, **kwargs: Any) -> SubagentOutcome:
        return _outcome(
            task.task_id,
            req_id="R1",
            ev_id="ev-T1",
            conflicts=["Doc A says 50ms; Doc B says 500ms"],
        )

    models = {
        "analyse": ScriptedChatModel(responses=[AnalyseOutput(questions=[])]),
        "requirements": ScriptedChatModel(responses=[RequirementsOutput(requirements=[_req("R1")])]),
        "plan": ScriptedChatModel(responses=[PlanOutput(tasks=[_task("T1", owns=["R1"])])]),
        "plan_qa": ScriptedChatModel(responses=[PlanQAOutput(violations=[])]),
        "report": ScriptedChatModel(responses=[_simple_report_draft(["R1"], {"R1": ["ev-T1"]})]),
        "verify": ScriptedChatModel(responses=[ReportVerificationOutput(verdicts=[])]),
    }
    emitted, _ = _patch_deps(monkeypatch, models, fake_subagent)

    graph = build_research_graph(InMemorySaver())
    cfg = {"configurable": {"thread_id": "conflict-ask-1"}}
    ctx = _make_context()

    paused = await _run_past_approval(graph, cfg, ctx)
    intr = paused["__interrupt__"][0].value
    assert intr == {
        "type": "resolve_conflicts",
        "conflicts": ["Doc A says 50ms; Doc B says 500ms"],
    }
    assert any(kind == "conflicts_detected" for _, kind, _ in emitted)

    final = await graph.ainvoke(
        Command(
            resume={
                "source_priority": "Prefer Doc A (production spec)",
                "resolutions": [
                    {"conflict": "Doc A says 50ms; Doc B says 500ms", "resolution": "Use 50ms from Doc A"}
                ],
            }
        ),
        config=cfg,
        context=ctx,
    )
    assert "__interrupt__" not in final
    assert final["stop_reason"] == "satisfied"
    assert final["report"]["conflicts"] == []
    report_prompt = str(models["report"].calls[0][-1].content)
    assert "Use 50ms from Doc A" in report_prompt
    assert "Prefer Doc A (production spec)" in report_prompt


@pytest.mark.asyncio
async def test_report_synthesizes_from_given_context_and_normalizes_evidence_ids(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_subagent(task: ResearchTask, **kwargs: Any) -> SubagentOutcome:
        if task.task_id == "T1":
            return _outcome("T1", req_id="R1", ev_id="ev-T1")
        # T2 finds no new chunk for R2, but user provided context directly in the question.
        return _outcome("T2", req_id=None, status="partial")

    draft = ReportDraftOutput(
        title="Platform Spec",
        executive_summary="Platform uses Postgres and targets 10k daily users.",
        sections=[
            ReportSection(
                requirement_id="R1",
                heading="Storage",
                sentences=[ReportSentence(text="Uses Postgres.", evidence_ids=["chunk_id: ev-T1"])],
            ),
            ReportSection(
                requirement_id="R2",
                heading="Target Scale",
                sentences=[ReportSentence(text="Targets 10k daily users.", evidence_ids=["user_context"])],
            ),
        ],
        evidence_gaps=[],
        conflicts=[],
    )
    models = {
        "analyse": ScriptedChatModel(responses=[AnalyseOutput(questions=[])]),
        "requirements": ScriptedChatModel(
            responses=[RequirementsOutput(requirements=[_req("R1", "Storage"), _req("R2", "Target scale")])]
        ),
        "plan": ScriptedChatModel(
            responses=[PlanOutput(tasks=[_task("T1", owns=["R1"]), _task("T2", owns=["R2"])])]
        ),
        "plan_qa": ScriptedChatModel(responses=[PlanQAOutput(violations=[])]),
        "assess": ScriptedChatModel(responses=[FollowupPlanOutput(tasks=[])]),
        "report": ScriptedChatModel(responses=[draft]),
        "verify": ScriptedChatModel(responses=[ReportVerificationOutput(verdicts=[])]),
    }
    _patch_deps(monkeypatch, models, fake_subagent)

    graph = build_research_graph(InMemorySaver())
    final = await _run_past_approval(
        graph,
        {"configurable": {"thread_id": "given-ctx-1"}},
        _make_context(),
        question="Write a spec. Our platform targets 10k daily users.",
    )
    report = final["report"]
    kept_texts = [s["text"] for sec in report["sections"] for s in sec["sentences"]]
    assert kept_texts == ["Uses Postgres.", "Targets 10k daily users."]
    assert report["evidence_gaps"] == []
    assert {c["id"] for c in report["citations"]} == {"ev-T1", "user_context"}


@pytest.mark.asyncio
async def test_write_report_preserves_verified_requirements_omitted_by_writer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_subagent(task: ResearchTask, **kwargs: Any) -> SubagentOutcome:
        return _outcome(task.task_id, req_id=task.owns[0], ev_id=f"ev-{task.task_id}")

    # Writer only drafts R1 and silently omits R2 even though T2 verified findings for R2.
    models = {
        "analyse": ScriptedChatModel(responses=[AnalyseOutput(questions=[])]),
        "requirements": ScriptedChatModel(
            responses=[RequirementsOutput(requirements=[_req("R1", "Vision"), _req("R2", "Non-functional reqs")])]
        ),
        "plan": ScriptedChatModel(
            responses=[PlanOutput(tasks=[_task("T1", owns=["R1"]), _task("T2", owns=["R2"])])]
        ),
        "plan_qa": ScriptedChatModel(responses=[PlanQAOutput(violations=[])]),
        "report": ScriptedChatModel(responses=[_simple_report_draft(["R1"], {"R1": ["ev-T1"]})]),
        "verify": ScriptedChatModel(responses=[ReportVerificationOutput(verdicts=[])]),
    }
    _patch_deps(monkeypatch, models, fake_subagent)

    graph = build_research_graph(InMemorySaver())
    final = await _run_past_approval(graph, {"configurable": {"thread_id": "preserve-r2"}}, _make_context())
    sec_ids = [sec["requirement_id"] for sec in final["report"]["sections"]]
    assert sec_ids == ["R1", "R2"]
    assert "Verified claim for R2" in final["report"]["markdown"]


@pytest.mark.asyncio
async def test_approved_plan_deeper_than_max_waves_still_runs_every_task(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A 4-deep chain approved despite the depth warning must not silently skip T4 at the wave cap;
    otherwise T4's requirement is reported as an evidence gap without ever being researched."""
    monkeypatch.setattr(settings, "research_max_waves", 3)
    ran: list[str] = []

    async def fake_subagent(task: ResearchTask, **kwargs: Any) -> SubagentOutcome:
        ran.append(task.task_id)
        return _outcome(task.task_id, req_id=task.owns[0], ev_id=f"ev-{task.task_id}", llm_calls=1)

    chain = [
        _task("T1", owns=["R1"]),
        _task("T2", owns=["R2"], depends_on=["T1"], reads=["T1"]),
        _task("T3", owns=["R3"], depends_on=["T2"], reads=["T2"]),
        _task("T4", owns=["R4"], depends_on=["T3"], reads=["T3"]),
    ]
    reqs = [_req(f"R{i}") for i in range(1, 5)]
    models = {
        "analyse": ScriptedChatModel(responses=[AnalyseOutput(questions=[])]),
        "requirements": ScriptedChatModel(responses=[RequirementsOutput(requirements=reqs)]),
        # Initial attempt + both repair rounds keep the too-deep chain, so it reaches approval.
        "plan": ScriptedChatModel(responses=[PlanOutput(tasks=chain)] * 3),
        "report": ScriptedChatModel(
            responses=[_simple_report_draft([r.id for r in reqs], {f"R{i}": [f"ev-T{i}"] for i in range(1, 5)})]
        ),
        "verify": ScriptedChatModel(responses=[ReportVerificationOutput(verdicts=[])]),
    }
    _patch_deps(monkeypatch, models, fake_subagent)

    graph = build_research_graph(InMemorySaver())
    final = await _run_past_approval(graph, {"configurable": {"thread_id": "deep-chain-1"}}, _make_context())

    assert ran == ["T1", "T2", "T3", "T4"]
    assert final["stop_reason"] == "satisfied"
    assert not any("R4" in g for g in final["report"]["evidence_gaps"])
