"""LangGraph deep-research orchestrator graph: planning, parallel waves, stopping, caps, and verified report."""
from __future__ import annotations

import asyncio
import logging
import re
from typing import Any, Literal, cast

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime
from langgraph.types import Command, Send, interrupt
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from src.kc.core.config import settings
from src.kc.core.models import ainvoke_metered
from src.kc.modules.chat.citations import humanize_answer_references
from src.kc.modules.chat.manifest import build_workspace_manifest
from src.kc.modules.chat.tools import TurnToolContext
from src.kc.modules.research import events
from src.kc.modules.research.deslop import (
    clean_document_title,
    deslop_markdown,
    infer_document_genre,
    strip_internal_report_sections,
)
from src.kc.modules.research.evidence import _lookup_ledger_item
from src.kc.modules.research.policy import Step, model_for_step
from src.kc.modules.research.prompts import (
    ANALYSE_SYSTEM_PROMPT,
    FOLLOWUP_PLAN_SYSTEM_PROMPT,
    PLAN_QA_SYSTEM_PROMPT,
    PLAN_SYSTEM_PROMPT,
    REPORT_POLISH_SYSTEM_PROMPT,
    REPORT_VERIFIER_SYSTEM_PROMPT,
    REPORT_WRITER_SYSTEM_PROMPT,
    REQUIREMENTS_SYSTEM_PROMPT,
    build_analyse_prompt,
    build_followup_plan_prompt,
    build_plan_prompt,
    build_plan_qa_prompt,
    build_report_polish_prompt,
    build_report_verifier_prompt,
    build_report_writer_prompt,
    build_requirements_prompt,
)
from src.kc.modules.research.schema import (
    EvidenceItem,
    FindingsV1,
    PlanViolation,
    Requirement,
    ResearchTask,
)
from src.kc.modules.research.state import ResearchContext, ResearchState, replace_map
from src.kc.modules.research.stopping import assess as assess_stopping
from src.kc.modules.research.subagent import run_subagent
from src.kc.modules.research.validation import (
    dedupe_ownership,
    ready_tasks,
    validate_plan,
)
from src.kc.modules.usage.budget import AppShutdownError, next_utc_midnight_info

_RUN_SEMAPHORES: dict[str, asyncio.Semaphore] = {}


def _get_run_semaphore(run_uuid: str) -> asyncio.Semaphore:
    sem = _RUN_SEMAPHORES.get(run_uuid)
    if sem is None:
        limit = settings.research_max_parallel_subagents or settings.llm_max_concurrency
        sem = asyncio.Semaphore(max(1, int(limit)))
        _RUN_SEMAPHORES[run_uuid] = sem
    return sem


def _drop_run_semaphore(run_uuid: str) -> None:
    _RUN_SEMAPHORES.pop(run_uuid, None)


_PRIORITY_HINT_RE = re.compile(
    r"\b(priority|prioritiz\w*|precedence|order of relevance|relevance order|"
    r"supersede\w*|authoritative|source\s+ranking|conflicting\s+sources?|if\s+sources?\s+conflict)\b",
    re.IGNORECASE,
)
_DEFAULT_PRIORITY_QUESTION = (
    "If sources contain conflicting information, what order of relevance or source priority "
    "should take precedence?"
)


class AnalyseOutput(BaseModel):
    questions: list[str] = Field(default_factory=list, max_length=5)
    rationale: str = ""
    source_priority: str = ""


class RequirementsOutput(BaseModel):
    requirements: list[Requirement] = Field(min_length=1)


class PlanOutput(BaseModel):
    tasks: list[ResearchTask] = Field(min_length=1)


class PlanQAOutput(BaseModel):
    violations: list[PlanViolation] = Field(default_factory=list)


class FollowupPlanOutput(BaseModel):
    tasks: list[ResearchTask] = Field(default_factory=list)


class ReportSentence(BaseModel):
    text: str
    evidence_ids: list[str] = Field(default_factory=list)


class ReportSection(BaseModel):
    requirement_id: str
    heading: str
    sentences: list[ReportSentence] = Field(default_factory=list)


class ReportDraftOutput(BaseModel):
    title: str
    executive_summary: str
    sections: list[ReportSection] = Field(default_factory=list)
    evidence_gaps: list[str] = Field(default_factory=list)
    conflicts: list[str] = Field(default_factory=list)


class SentenceVerdict(BaseModel):
    section_index: int
    sentence_index: int
    supported: bool
    reason: str = ""


class ReportVerificationOutput(BaseModel):
    verdicts: list[SentenceVerdict] = Field(default_factory=list)


class PolishedDocumentOutput(BaseModel):
    title: str
    subtitle: str = ""
    document_type: str = ""
    markdown: str


logger = logging.getLogger(__name__)


def allowed_tools_for_context(ctx: ResearchContext) -> set[str]:
    """Allowed planner/sub-agent tool keys for this run (spec §9.8)."""
    tools = {"search", "graph_search_tools"}
    if ctx.web_enabled:
        tools.update({"web_search", "web_fetch"})
    return tools


def _build_model(
    step: Step,
    ctx: ResearchContext,
    *,
    reasoning: bool = True,
    max_output_tokens: int | None = None,
) -> BaseChatModel:
    kwargs: dict[str, Any] = {
        "tier_map": ctx.tier_map,
        "set_name": ctx.model_set,
        "mode": ctx.mode,
        "byok_model": ctx.byok_model,
        "byok_api_key": ctx.byok_api_key,
        "base_url": ctx.base_url,
        "reasoning": reasoning,
    }
    if max_output_tokens is not None:
        kwargs["max_output_tokens"] = max_output_tokens
    return model_for_step(step, **kwargs)


async def invoke_structured[TModel: BaseModel](
    model: BaseChatModel,
    schema: type[TModel],
    messages: list[BaseMessage],
    *,
    session: AsyncSession | None = None,
    meter_standalone: bool = False,
) -> TModel:
    """Invoke `model.with_structured_output(schema)` through `ainvoke_metered` for metering and retries."""
    structured = model.with_structured_output(schema)
    result = await ainvoke_metered(
        cast(BaseChatModel, structured),
        messages,
        session=session,
        meter_standalone=meter_standalone,
    )
    if isinstance(result, schema):
        return result
    if isinstance(result, dict):
        return schema.model_validate(result)
    return schema.model_validate_json(str(getattr(result, "content", result)))


async def _workspace_manifest(ctx: ResearchContext) -> str:
    if ctx.workspace_manifest is not None:
        return ctx.workspace_manifest
    return await build_workspace_manifest(
        ctx.session,
        project_uuid=ctx.project_uuid,
        user_uuid=ctx.user_uuid,
        docs_meta=ctx.docs_meta,
        source_scope=ctx.source_scope,
    )


async def _global_cap_command(
    ctx: ResearchContext,
    exc: AppShutdownError,
    *,
    return_node: str,
) -> Command[Any]:
    await events.emit(
        ctx.run_uuid,
        "cap_hit",
        {"reason": "global", "resets_at": exc.resets_at, "node": return_node},
    )
    return Command(
        goto="cap_hit",
        update={
            "cap_hit": {
                "reason": "global",
                "resets_at": exc.resets_at,
                "return_node": return_node,
            }
        },
    )


def _normalize_clarifications(questions: list[str], resume_val: Any) -> list[dict[str, str]]:
    if resume_val == "skip":
        return []
    if isinstance(resume_val, dict):
        if resume_val.get("action") == "skip":
            return []
        raw_answers = resume_val.get("answers")
        if raw_answers == "skip" or not raw_answers:
            return []
    elif isinstance(resume_val, list):
        raw_answers = resume_val
    else:
        return []

    if not isinstance(raw_answers, list):
        return []

    out: list[dict[str, str]] = []
    for idx, item in enumerate(raw_answers):
        if isinstance(item, dict):
            q = str(item.get("question") or (questions[idx] if idx < len(questions) else "")).strip()
            a = str(item.get("answer") or "").strip()
            if a:
                out.append({"question": q, "answer": a})
        else:
            a = str(item or "").strip()
            if a:
                q = questions[idx] if idx < len(questions) else f"Question {idx + 1}"
                out.append({"question": q, "answer": a})
    return out


def _apply_requirement_edits(
    existing: list[Requirement],
    raw_reqs: Any,
) -> list[Requirement]:
    if not isinstance(raw_reqs, list):
        return list(existing)
    prev_by_id = {r.id: r for r in existing}
    updated: list[Requirement] = []
    for item in raw_reqs:
        if isinstance(item, Requirement):
            rid, rtext = item.id, item.text
        elif isinstance(item, dict):
            rid = str(item["id"]).strip()
            rtext = str(item["text"]).strip()
        else:
            continue
        prev = prev_by_id.get(rid)
        if prev is None or prev.text != rtext:
            source: Literal["question", "clarification", "user_edit"] = "user_edit"
        else:
            source = prev.source
        updated.append(Requirement(id=rid, text=rtext, source=source))
    return updated or list(existing)


def _build_read_context(
    task: ResearchTask,
    results: dict[str, FindingsV1],
    ledger: dict[str, EvidenceItem] | None = None,
) -> str:
    """Compact summary of prior tasks listed in `task.reads` (never the whole orchestrator state)."""
    if not task.reads:
        return ""
    blocks: list[str] = []
    for tid in task.reads:
        res = results.get(tid)
        if res is None:
            continue
        lines = [f"### Task {tid} ({res.status})"]
        for f in res.findings:
            if f.verified:
                ev_bits = [f"{e.id} ({e.quote!r})" if e.quote else e.id for e in f.evidence]
                lines.append(f"- [{f.requirement}] {f.claim} (evidence: {', '.join(ev_bits)})")
        if res.gaps:
            lines.append("Gaps: " + "; ".join(res.gaps))
        if res.conflicts:
            lines.append("Conflicts: " + "; ".join(res.conflicts))
        blocks.append("\n".join(lines))
    if ledger and "web_fetch" in task.tools:
        urls = [item.url for item in ledger.values() if item.type == "url" and item.url]
        if urls:
            blocks.append("### Upstream Web URLs Available for `web_fetch`\n" + "\n".join(f"- {u}" for u in urls[:20]))
    return "\n\n".join(blocks)


def _build_user_context_item(
    question: str,
    clarifications: list[dict[str, Any]] | None = None,
    *,
    source_priority: str | None = None,
    conflict_resolutions: list[dict[str, str]] | None = None,
) -> EvidenceItem | None:
    parts: list[str] = []
    if question and question.strip():
        parts.append(question.strip())
    for item in clarifications or []:
        q_txt = str(item.get("question") or "").strip()
        a_txt = str(item.get("answer") or "").strip()
        if a_txt:
            parts.append(f"{q_txt}: {a_txt}" if q_txt else a_txt)
    if source_priority and source_priority.strip():
        parts.append(f"Source priority: {source_priority.strip()}")
    for res in conflict_resolutions or []:
        c_txt = str(res.get("conflict") or "").strip()
        r_txt = str(res.get("resolution") or "").strip()
        if r_txt:
            parts.append(f"Conflict resolution ({c_txt}): {r_txt}" if c_txt else f"Conflict resolution: {r_txt}")
    if not parts:
        return None
    return EvidenceItem(
        id="user_context",
        type="user",
        title="User-provided context",
        text="\n".join(parts),
    )


def _normalize_conflict_resolutions(
    conflicts: list[str],
    resume_val: Any,
) -> tuple[list[dict[str, str]], str | None]:
    if resume_val in ("skip", "proceed") or resume_val is None:
        return [], None
    source_priority: str | None = None
    raw_resolutions: Any = None
    if isinstance(resume_val, dict):
        if str(resume_val.get("action") or "").strip().lower() in ("skip", "proceed"):
            sp = str(resume_val.get("source_priority") or "").strip()
            return [], sp or None
        sp = str(resume_val.get("source_priority") or "").strip()
        if sp:
            source_priority = sp
        raw_resolutions = resume_val.get("resolutions")
    elif isinstance(resume_val, list):
        raw_resolutions = resume_val
    elif isinstance(resume_val, str) and resume_val.strip():
        source_priority = resume_val.strip()

    out: list[dict[str, str]] = []
    if isinstance(raw_resolutions, list):
        for idx, item in enumerate(raw_resolutions):
            if isinstance(item, dict):
                c_txt = str(item.get("conflict") or (conflicts[idx] if idx < len(conflicts) else "")).strip()
                r_txt = str(item.get("resolution") or item.get("answer") or "").strip()
                if r_txt:
                    out.append({"conflict": c_txt, "resolution": r_txt})
            else:
                r_txt = str(item or "").strip()
                if r_txt:
                    c_txt = conflicts[idx] if idx < len(conflicts) else f"Conflict {idx + 1}"
                    out.append({"conflict": c_txt, "resolution": r_txt})
    return out, source_priority


def _collect_open_conflicts(results: dict[str, FindingsV1]) -> list[str]:
    conflicts: list[str] = []
    for res in results.values():
        for c in res.conflicts:
            clean = str(c).strip()
            if clean and clean not in conflicts:
                conflicts.append(clean)
    return conflicts


def _validate_followup_tasks(
    followup_tasks: list[ResearchTask],
    *,
    unmet_requirements: list[Requirement],
    existing_tasks: dict[str, ResearchTask],
    allowed_tools: set[str],
    has_unreconciled_conflicts: bool,
) -> list[ResearchTask]:
    """Validate follow-up tasks against unmet requirements, existing tasks, and conflict caps."""
    if not followup_tasks:
        return []
    existing_ids = set(existing_tasks)
    unmet_ids = {r.id for r in unmet_requirements}
    new_ids = {t.task_id for t in followup_tasks}
    if len(new_ids) != len(followup_tasks) or (new_ids & existing_ids):
        return []

    # Cap reconciliation tasks (tasks with owns=[]) to at most ONE.
    recon_seen = 0
    filtered: list[ResearchTask] = []
    for t in followup_tasks:
        if not t.owns:
            if not has_unreconciled_conflicts or recon_seen >= 1:
                continue
            recon_seen += 1
        elif not set(t.owns).issubset(unmet_ids):
            return []
        filtered.append(t)

    if not filtered:
        return []

    # Check refs against existing + new task ids, and validate with existing_tasks visible for reads checks.
    all_valid_refs = existing_ids | {t.task_id for t in filtered}
    val_copies: list[ResearchTask] = []
    for t in filtered:
        if not set(t.depends_on).issubset(all_valid_refs) or not set(t.reads).issubset(all_valid_refs):
            return []
        if any(
            d in existing_tasks and existing_tasks[d].status == "pending"
            for d in t.depends_on
        ):
            return []
        val_copies.append(
            t.model_copy(
                update={
                    "depends_on": [d for d in t.depends_on if d not in existing_ids],
                }
            )
        )

    violations = validate_plan(
        unmet_requirements,
        val_copies,
        allowed_tools=allowed_tools,
        existing_tasks=existing_tasks,
    )
    if violations:
        return []
    return filtered


def _render_report_markdown(
    *,
    title: str,
    executive_summary: str,
    sections: list[dict[str, Any]],
    evidence_gaps: list[str],
    conflicts: list[str],
    citations: list[dict[str, Any]],
) -> str:
    parts = [f"# {title}", executive_summary]
    for sec in sections:
        body = " ".join(s["text"] for s in sec["sentences"] if s.get("text"))
        if body:
            parts.append(f"## {sec['heading']}\n\n{body}")
    if evidence_gaps:
        parts.append("## Evidence Gaps\n\n" + "\n".join(f"- {g}" for g in evidence_gaps))
    if conflicts:
        parts.append("## Conflicts\n\n" + "\n".join(f"- {c}" for c in conflicts))
    if citations:
        src_lines: list[str] = []
        for c in citations:
            label = c.get("title") or c.get("url") or c.get("id")
            if c.get("page") is not None:
                src_lines.append(f"- {label} (p. {c['page']})")
            elif c.get("url"):
                src_lines.append(f"- {label}: {c['url']}")
            else:
                src_lines.append(f"- {label}")
        parts.append("## Sources\n\n" + "\n".join(src_lines))
    return "\n\n".join(p for p in parts if p)


# ---- Planning nodes ----


async def _analyse_node(
    state: ResearchState,
    runtime: Runtime[ResearchContext],
) -> dict[str, Any] | Command[Literal["cap_hit"]]:
    ctx = runtime.context
    question_str = str(state.get("question") or "")
    manifest = await _workspace_manifest(ctx)
    model = _build_model("analyse", ctx)
    try:
        out = await invoke_structured(
            model,
            AnalyseOutput,
            [
                SystemMessage(content=ANALYSE_SYSTEM_PROMPT),
                HumanMessage(content=build_analyse_prompt(question_str, manifest)),
            ],
            session=ctx.session,
            meter_standalone=ctx.meter_global,
        )
    except AppShutdownError as exc:
        return await _global_cap_command(ctx, exc, return_node="analyse")

    questions = [q.strip() for q in out.questions if q and q.strip()][:5]
    source_priority: str | None = (out.source_priority or "").strip() or None
    if source_priority is None and _PRIORITY_HINT_RE.search(question_str):
        # User already stated source priority / order of relevance directly in their prompt.
        source_priority = question_str.strip()

    has_multiple_sources = len(ctx.source_scope) >= 2 or (len(ctx.source_scope) >= 1 and ctx.web_enabled)
    if (
        source_priority is None
        and has_multiple_sources
        and not any(_PRIORITY_HINT_RE.search(q) for q in questions)
    ):
        # Guarantee an order-of-relevance question (within the 5-question cap) when multiple sources exist.
        questions = [*questions[:4], _DEFAULT_PRIORITY_QUESTION] if len(questions) >= 5 else [*questions, _DEFAULT_PRIORITY_QUESTION]

    await events.emit(
        ctx.run_uuid,
        "analyse_completed",
        {
            "question_count": len(questions),
            "questions": questions,
            "has_source_priority": source_priority is not None,
        },
    )
    return {
        "clarifying_questions": questions,
        "source_priority": source_priority,
        "llm_calls": 1,
    }


def _route_after_analyse(state: ResearchState) -> Literal["clarify", "extract_requirements"]:
    if state.get("clarifying_questions"):
        return "clarify"
    return "extract_requirements"


async def _clarify_node(state: ResearchState, runtime: Runtime[ResearchContext]) -> dict[str, Any]:
    ctx = runtime.context
    questions = list(state.get("clarifying_questions") or [])
    await events.emit(ctx.run_uuid, "clarify_requested", {"questions": questions})
    resume_val = interrupt({"type": "clarify", "questions": questions})
    clarifications = _normalize_clarifications(questions, resume_val)
    source_priority = state.get("source_priority")
    for item in clarifications:
        if _PRIORITY_HINT_RE.search(item.get("question", "")) and item.get("answer", "").strip():
            source_priority = item["answer"].strip()
            break
    await events.emit(
        ctx.run_uuid,
        "clarify_completed",
        {
            "skipped": len(clarifications) == 0,
            "answer_count": len(clarifications),
            "clarifications": clarifications,
            "has_source_priority": bool(source_priority),
        },
    )
    return {"clarifications": clarifications, "source_priority": source_priority}


async def _extract_requirements_node(
    state: ResearchState,
    runtime: Runtime[ResearchContext],
) -> dict[str, Any] | Command[Literal["cap_hit"]]:
    ctx = runtime.context
    manifest = await _workspace_manifest(ctx)
    model = _build_model("requirements", ctx)
    try:
        out = await invoke_structured(
            model,
            RequirementsOutput,
            [
                SystemMessage(content=REQUIREMENTS_SYSTEM_PROMPT),
                HumanMessage(
                    content=build_requirements_prompt(
                        str(state.get("question") or ""),
                        list(state.get("clarifications") or []),
                        manifest,
                    )
                ),
            ],
            session=ctx.session,
            meter_standalone=ctx.meter_global,
        )
    except AppShutdownError as exc:
        return await _global_cap_command(ctx, exc, return_node="extract_requirements")

    reqs = list(out.requirements)
    await events.emit(
        ctx.run_uuid,
        "requirements_extracted",
        {"count": len(reqs), "requirements": [r.model_dump() for r in reqs]},
    )
    return {"requirements": reqs, "repair_round": 0, "violations": [], "llm_calls": 1}


async def _plan_node(
    state: ResearchState,
    runtime: Runtime[ResearchContext],
) -> dict[str, Any] | Command[Literal["cap_hit"]]:
    ctx = runtime.context
    manifest = await _workspace_manifest(ctx)
    requirements = list(state.get("requirements") or [])
    violations = list(state.get("violations") or [])
    repair_round = int(state.get("repair_round") or 0)
    allowed_tools = sorted(allowed_tools_for_context(ctx))

    model = _build_model("plan", ctx)
    try:
        out = await invoke_structured(
            model,
            PlanOutput,
            [
                SystemMessage(content=PLAN_SYSTEM_PROMPT),
                HumanMessage(
                    content=build_plan_prompt(
                        question=str(state.get("question") or ""),
                        requirements=requirements,
                        manifest=manifest,
                        allowed_tools=allowed_tools,
                        max_tasks=settings.research_max_tasks,
                        max_tool_calls_per_task=settings.research_max_tool_calls_per_task,
                        max_dependency_depth=settings.research_max_dependency_depth,
                        violations=violations,
                        user_note=state.get("user_note"),
                        previous_tasks=list((state.get("tasks") or {}).values()) if violations else None,
                    )
                ),
            ],
            session=ctx.session,
            meter_standalone=ctx.meter_global,
        )
    except AppShutdownError as exc:
        return await _global_cap_command(ctx, exc, return_node="plan")

    task_map = {t.task_id: t for t in dedupe_ownership(list(out.tasks))}
    await events.emit(
        ctx.run_uuid,
        "plan_created",
        {
            "repair_round": repair_round,
            "task_count": len(out.tasks),
            "task_ids": [t.task_id for t in out.tasks],
        },
    )
    return {"tasks": replace_map(task_map), "violations": [], "llm_calls": 1}


async def _validate_node(
    state: ResearchState,
    runtime: Runtime[ResearchContext],
) -> Command[Literal["plan", "approve", "cap_hit"]]:
    ctx = runtime.context
    requirements = list(state.get("requirements") or [])
    tasks = list((state.get("tasks") or {}).values())
    repair_round = int(state.get("repair_round") or 0)

    det_violations = validate_plan(
        requirements,
        tasks,
        allowed_tools=allowed_tools_for_context(ctx),
    )

    qa_violations: list[PlanViolation] = []
    qa_calls = 0
    if not det_violations:
        # Light-tier QA check disables hidden reasoning (Ruling 3) and caps output tokens
        # so a runaway structured-output loop cannot stall or crash the run.
        qa_model = _build_model("plan_qa", ctx, reasoning=False, max_output_tokens=2048)
        try:
            qa_out = await invoke_structured(
                qa_model,
                PlanQAOutput,
                [
                    SystemMessage(content=PLAN_QA_SYSTEM_PROMPT),
                    HumanMessage(
                        content=build_plan_qa_prompt(
                            question=str(state.get("question") or ""),
                            requirements=requirements,
                            tasks=tasks,
                        )
                    ),
                ],
                session=ctx.session,
                meter_standalone=ctx.meter_global,
            )
            qa_violations = list(qa_out.violations)
            qa_calls = 1
        except AppShutdownError as exc:
            return await _global_cap_command(ctx, exc, return_node="validate")
        except Exception as exc:  # noqa: BLE001
            logger.warning("Advisory plan_qa skipped after error: %s", exc)

    all_violations = [*det_violations, *qa_violations]
    should_repair = bool(all_violations) and repair_round < settings.research_max_repair_rounds
    next_round = repair_round + 1 if should_repair else repair_round

    await events.emit(
        ctx.run_uuid,
        "plan_validated",
        {
            "valid": len(all_violations) == 0,
            "repair_round": next_round,
            "violation_count": len(all_violations),
            "violations": [v.model_dump() for v in all_violations],
        },
    )
    target: Literal["plan", "approve"] = "plan" if should_repair else "approve"
    return Command(
        goto=target,
        update={
            "violations": all_violations,
            "repair_round": next_round,
            "llm_calls": qa_calls,
        },
    )


async def _approve_node(
    state: ResearchState,
    runtime: Runtime[ResearchContext],
) -> Command[Literal["plan", "dispatch"]]:
    ctx = runtime.context
    requirements = list(state.get("requirements") or [])
    tasks = list((state.get("tasks") or {}).values())
    violations = list(state.get("violations") or [])

    await events.emit(
        ctx.run_uuid,
        "approval_requested",
        {
            "requirement_count": len(requirements),
            "task_count": len(tasks),
            "violation_count": len(violations),
        },
    )
    decision = interrupt(
        {
            "type": "approve_plan",
            "requirements": [r.model_dump() for r in requirements],
            "tasks": [t.model_dump() for t in tasks],
            "violations": [v.model_dump() for v in violations],
        }
    )

    if isinstance(decision, dict) and decision.get("action") == "edit":
        updated_reqs = _apply_requirement_edits(requirements, decision.get("requirements"))
        note = decision.get("note")
        clean_note = str(note).strip() if note is not None and str(note).strip() else None
        await events.emit(
            ctx.run_uuid,
            "plan_edited",
            {"requirement_count": len(updated_reqs), "has_note": clean_note is not None},
        )
        return Command(
            goto="plan",
            update={
                "requirements": updated_reqs,
                "user_note": clean_note,
                "repair_round": 0,
                "violations": [],
            },
        )

    await events.emit(ctx.run_uuid, "plan_approved", {"task_count": len(tasks)})
    return Command(
        goto="dispatch",
        update={
            "violations": violations,
            "wave": 0,
            "wave_baseline_verified": 0,
            "open_conflicts": [],
            "reconciled_conflict_keys": [],
            "conflicts_asked_keys": [],
            "conflict_resolutions": [],
            "cap_hit": None,
        },
    )


# ---- Execution, assessment, cap handling, and report nodes ----


async def _dispatch_node(state: ResearchState, runtime: Runtime[ResearchContext]) -> dict[str, Any]:
    ctx = runtime.context
    tasks = list((state.get("tasks") or {}).values())
    ready = ready_tasks(tasks)
    llm_calls = int(state.get("llm_calls") or 0)
    if ready and llm_calls >= settings.research_max_llm_calls_per_run:
        await events.emit(ctx.run_uuid, "cap_hit", {"reason": "run_budget", "llm_calls": llm_calls})
        return {"cap_hit": {"reason": "run_budget", "return_node": "dispatch"}}

    verified_count = sum(1 for f in (state.get("findings") or []) if f.verified)
    if ready:
        await events.emit(
            ctx.run_uuid,
            "wave_dispatched",
            {"wave": int(state.get("wave") or 0) + 1, "task_ids": [t.task_id for t in ready]},
        )
    return {"wave_baseline_verified": verified_count, "cap_hit": None}


def _route_after_dispatch(state: ResearchState) -> list[Send] | Literal["assess", "cap_hit"]:
    if state.get("cap_hit"):
        return "cap_hit"
    tasks = list((state.get("tasks") or {}).values())
    ready = ready_tasks(tasks)
    if not ready:
        return "assess"
    requirements = list(state.get("requirements") or [])
    results = dict(state.get("results") or {})
    ledger = dict(state.get("ledger") or {})
    question = str(state.get("question") or "")
    clarifications = list(state.get("clarifications") or [])
    source_priority = state.get("source_priority")
    return [
        Send(
            "subagent",
            {
                "task_id": t.task_id,
                "task": t,
                "requirements": [r for r in requirements if r.id in t.owns],
                "read_context": _build_read_context(t, results, ledger=ledger),
                "upstream_ledger": ledger if t.reads else {},
                "question": question,
                "clarifications": clarifications,
                "source_priority": source_priority,
            },
        )
        for t in ready
    ]


async def _subagent_node(payload: dict[str, Any], runtime: Runtime[ResearchContext]) -> dict[str, Any]:
    ctx = runtime.context
    task: ResearchTask = payload["task"]
    reqs: list[Requirement] = list(payload.get("requirements") or [])
    read_context: str = str(payload.get("read_context") or "")
    upstream_ledger: dict[str, EvidenceItem] = dict(payload.get("upstream_ledger") or {})
    question: str = str(payload.get("question") or "")
    clarifications: list[dict[str, str]] = list(payload.get("clarifications") or [])
    source_priority: str | None = payload.get("source_priority")

    tool_ctx = TurnToolContext(
        project_uuid=ctx.project_uuid,
        user_uuid=ctx.user_uuid,
        convo_uuid=ctx.convo_uuid,
        session=ctx.session,
        source_scope=list(ctx.source_scope),
        excluded_docs=list(ctx.excluded_docs),
        search_mode="hybrid",
        allow_web=ctx.web_enabled,
        serp_api_key=ctx.serp_api_key,
        search_limits_override=None,
        mode=ctx.mode,
        byok_api_key=ctx.byok_api_key,
        base_url=ctx.base_url,
        model=ctx.byok_model if ctx.mode == "byok" else ctx.tier_map.get("medium"),
        use_graph=True,
        docs_meta=dict(ctx.docs_meta),
        max_tool_calls=task.budget.max_tool_calls,
        tool_limits_override={},
    )

    async def _emit_sub(kind: str, data: dict[str, Any]) -> None:
        await events.emit(ctx.run_uuid, kind, data)

    def _factory(step: Literal["subagent", "subagent_escalated"]) -> BaseChatModel:
        return _build_model(step, ctx)

    sem = _get_run_semaphore(ctx.run_uuid)
    try:
        async with sem:
            outcome = await run_subagent(
                task,
                requirements=reqs,
                read_context=read_context,
                ctx=tool_ctx,
                model_factory=_factory,
                session=ctx.session,
                emit=_emit_sub,
                meter_standalone=ctx.meter_global,
                upstream_ledger=upstream_ledger or None,
                question=question or None,
                clarifications=clarifications or None,
                source_priority=source_priority,
            )
    except AppShutdownError as exc:
        await events.emit(
            ctx.run_uuid,
            "cap_hit",
            {"reason": "global", "resets_at": exc.resets_at, "task_id": task.task_id},
        )
        return {
            "cap_hit": {
                "reason": "global",
                "resets_at": exc.resets_at,
                "return_node": "dispatch",
            }
        }

    updated_task = task.model_copy(update={"status": outcome.result.status})
    verified_only = [f for f in outcome.result.findings if f.verified]
    return {
        "tasks": {task.task_id: updated_task},
        "results": {task.task_id: outcome.result},
        "findings": verified_only,
        "ledger": outcome.evidence,
        "llm_calls": outcome.llm_calls,
    }


async def _assess_node(
    state: ResearchState,
    runtime: Runtime[ResearchContext],
) -> Command[Literal["dispatch", "resolve_conflicts", "write_report", "cap_hit"]]:
    ctx = runtime.context
    # If any sub-agent hit the global cap during the wave, pause immediately without advancing wave count.
    if state.get("cap_hit"):
        return Command(goto="cap_hit")

    requirements = list(state.get("requirements") or [])
    tasks_map: dict[str, ResearchTask] = dict(state.get("tasks") or {})
    results_map: dict[str, FindingsV1] = dict(state.get("results") or {})
    all_findings = [f for f in (state.get("findings") or []) if f.verified]

    all_conflicts = _collect_open_conflicts(results_map)
    reconciled_keys = list(state.get("reconciled_conflict_keys") or [])
    reconciled_set = set(reconciled_keys)
    unreconciled_conflicts = [c for c in all_conflicts if c not in reconciled_set]
    asked_keys = list(state.get("conflicts_asked_keys") or [])
    unasked_conflicts = [c for c in unreconciled_conflicts if c not in set(asked_keys)]
    source_priority = (state.get("source_priority") or "").strip() or None

    # Pause and ask the user whenever conflicting responses are found and no order of relevance was provided.
    if unasked_conflicts and not source_priority:
        await events.emit(
            ctx.run_uuid,
            "conflicts_detected",
            {"conflicts": unasked_conflicts, "count": len(unasked_conflicts)},
        )
        return Command(
            goto="resolve_conflicts",
            update={"open_conflicts": all_conflicts},
        )

    wave = int(state.get("wave") or 0) + 1
    baseline = int(state.get("wave_baseline_verified") or 0)
    new_verified = max(0, len(all_findings) - baseline)
    llm_calls = int(state.get("llm_calls") or 0)

    # Planned tasks whose dependencies just finished always run next (budget permitting): the plan
    # was approved, and skipping its deepest tasks would report their requirements as evidence gaps.
    # `research_max_waves` only bounds follow-up rounds; planned work is bounded by the task count.
    pending_ready = ready_tasks(list(tasks_map.values()))
    if pending_ready:
        if llm_calls >= settings.research_max_llm_calls_per_run:
            await events.emit(ctx.run_uuid, "cap_hit", {"reason": "run_budget", "llm_calls": llm_calls})
            return Command(
                goto="cap_hit",
                update={
                    "wave": wave,
                    "open_conflicts": all_conflicts,
                    "cap_hit": {"reason": "run_budget", "return_node": "dispatch"},
                },
            )
        await events.emit(
            ctx.run_uuid,
            "wave_assessed",
            {
                "wave": wave,
                "done": False,
                "reason": "pending_dependencies_ready",
                "ready_tasks": [t.task_id for t in pending_ready],
            },
        )
        return Command(
            goto="dispatch",
            update={"wave": wave, "open_conflicts": all_conflicts},
        )

    decision = assess_stopping(
        requirements,
        list(tasks_map.values()),
        all_findings,
        wave=wave,
        new_verified_this_wave=new_verified,
        llm_calls_used=llm_calls,
        open_conflicts=unreconciled_conflicts,
        results=results_map,
    )
    await events.emit(
        ctx.run_uuid,
        "wave_assessed",
        {
            "wave": wave,
            "done": decision.done,
            "reason": decision.reason,
            "unmet": decision.unmet,
            "conflicts": all_conflicts,
            "new_verified": new_verified,
        },
    )

    if decision.done:
        if decision.reason == "budget":
            await events.emit(ctx.run_uuid, "cap_hit", {"reason": "run_budget", "llm_calls": llm_calls})
            return Command(
                goto="cap_hit",
                update={
                    "wave": wave,
                    "open_conflicts": all_conflicts,
                    "cap_hit": {"reason": "run_budget", "return_node": "assess"},
                },
            )
        return Command(
            goto="write_report",
            update={
                "wave": wave,
                "open_conflicts": all_conflicts,
                "stop_reason": decision.reason,
            },
        )

    # decision.reason == "continue": spawn targeted follow-up tasks for unmet requirements & unreconciled conflicts.
    unmet_reqs = [r for r in requirements if r.id in set(decision.unmet)]
    gaps_summary = [g for res in results_map.values() for g in res.gaps]
    allowed_tools = allowed_tools_for_context(ctx)
    remaining_slots = max(1, settings.research_max_tasks - len(tasks_map))

    model = _build_model("assess", ctx)
    try:
        followup_out = await invoke_structured(
            model,
            FollowupPlanOutput,
            [
                SystemMessage(content=FOLLOWUP_PLAN_SYSTEM_PROMPT),
                HumanMessage(
                    content=build_followup_plan_prompt(
                        question=str(state.get("question") or ""),
                        unmet_requirements=unmet_reqs,
                        open_conflicts=unreconciled_conflicts,
                        existing_task_ids=sorted(tasks_map),
                        allowed_tools=sorted(allowed_tools),
                        max_new_tasks=remaining_slots,
                        max_tool_calls_per_task=settings.research_max_tool_calls_per_task,
                        gaps_summary=gaps_summary,
                        source_priority=source_priority,
                    )
                ),
            ],
            session=ctx.session,
            meter_standalone=ctx.meter_global,
        )
    except AppShutdownError as exc:
        return await _global_cap_command(ctx, exc, return_node="assess")

    valid_followups = _validate_followup_tasks(
        list(followup_out.tasks),
        unmet_requirements=unmet_reqs,
        existing_tasks=tasks_map,
        allowed_tools=allowed_tools,
        has_unreconciled_conflicts=bool(unreconciled_conflicts),
    )
    if not valid_followups:
        return Command(
            goto="write_report",
            update={
                "wave": wave,
                "open_conflicts": all_conflicts,
                "stop_reason": "no_progress",
                "llm_calls": 1,
            },
        )

    next_reconciled = list(dict.fromkeys([*reconciled_keys, *unreconciled_conflicts]))
    await events.emit(
        ctx.run_uuid,
        "followup_tasks_created",
        {"wave": wave, "task_ids": [t.task_id for t in valid_followups]},
    )
    return Command(
        goto="dispatch",
        update={
            "wave": wave,
            "tasks": {t.task_id: t for t in valid_followups},
            "open_conflicts": all_conflicts,
            "reconciled_conflict_keys": next_reconciled,
            "llm_calls": 1,
        },
    )


async def _resolve_conflicts_node(
    state: ResearchState,
    runtime: Runtime[ResearchContext],
) -> Command[Literal["assess"]]:
    ctx = runtime.context
    all_conflicts = list(state.get("open_conflicts") or [])
    asked_keys = list(state.get("conflicts_asked_keys") or [])
    reconciled_keys = list(state.get("reconciled_conflict_keys") or [])
    pending_conflicts = [c for c in all_conflicts if c not in set(asked_keys)]

    resume_val = interrupt({"type": "resolve_conflicts", "conflicts": pending_conflicts})
    new_resolutions, new_priority = _normalize_conflict_resolutions(pending_conflicts, resume_val)

    merged_resolutions = [*list(state.get("conflict_resolutions") or []), *new_resolutions]
    effective_priority = new_priority or state.get("source_priority")
    next_asked = list(dict.fromkeys([*asked_keys, *pending_conflicts]))
    next_reconciled = list(dict.fromkeys([*reconciled_keys, *pending_conflicts]))

    await events.emit(
        ctx.run_uuid,
        "conflicts_resolved",
        {
            "resolved_count": len(new_resolutions),
            "has_source_priority": bool(effective_priority),
            "proceeded": len(new_resolutions) == 0 and not new_priority,
        },
    )
    return Command(
        goto="assess",
        update={
            "conflicts_asked_keys": next_asked,
            "reconciled_conflict_keys": next_reconciled,
            "conflict_resolutions": merged_resolutions,
            "source_priority": effective_priority,
        },
    )


async def _cap_hit_node(
    state: ResearchState,
    runtime: Runtime[ResearchContext],
) -> Command[
    Literal[
        "analyse",
        "extract_requirements",
        "plan",
        "validate",
        "dispatch",
        "assess",
        "write_report",
        "verify_report",
        "polish_report",
    ]
]:
    ctx = runtime.context
    info = dict(state.get("cap_hit") or {})
    reason = str(info.get("reason") or "run_budget")
    return_node = str(info.get("return_node") or "dispatch")

    if reason == "global":
        resets_at = str(info.get("resets_at") or next_utc_midnight_info()[0])
        payload: dict[str, Any] = {
            "type": "cap_hit",
            "reason": "global",
            "resets_at": resets_at,
            "options": ["report_now", "wait"],
        }
    else:
        payload = {
            "type": "cap_hit",
            "reason": "run_budget",
            "options": ["report_now"],
        }

    resume_val = interrupt(payload)
    if isinstance(resume_val, dict):
        raw_choice = resume_val.get("action") or resume_val.get("choice") or "report_now"
    else:
        raw_choice = resume_val or "report_now"
    choice = str(raw_choice).strip().lower()

    await events.emit(
        ctx.run_uuid,
        "cap_hit_resolved",
        {"reason": reason, "choice": choice},
    )

    if reason == "global" and choice == "wait":
        return Command(goto=cast(Any, return_node), update={"cap_hit": None})

    stop_reason = "budget" if reason == "run_budget" else "global_cap"
    return Command(
        goto="write_report",
        update={"cap_hit": None, "stop_reason": stop_reason},
    )


async def _write_report_node(
    state: ResearchState,
    runtime: Runtime[ResearchContext],
) -> dict[str, Any] | Command[Literal["cap_hit"]]:
    ctx = runtime.context
    question_str = str(state.get("question") or "")
    clarifications = list(state.get("clarifications") or [])
    requirements = list(state.get("requirements") or [])
    verified_findings = [f for f in (state.get("findings") or []) if f.verified]
    covered_reqs = {f.requirement for f in verified_findings}
    unmet_reqs = [r for r in requirements if r.id not in covered_reqs]
    open_conflicts = list(state.get("open_conflicts") or [])
    source_priority = (state.get("source_priority") or "").strip() or None
    conflict_resolutions = list(state.get("conflict_resolutions") or [])
    stop_reason = str(state.get("stop_reason") or "satisfied")
    ledger = dict(state.get("ledger") or {})

    model = _build_model("report", ctx)
    try:
        draft = await invoke_structured(
            model,
            ReportDraftOutput,
            [
                SystemMessage(content=REPORT_WRITER_SYSTEM_PROMPT),
                HumanMessage(
                    content=build_report_writer_prompt(
                        question=question_str,
                        requirements=requirements,
                        verified_findings=verified_findings,
                        unmet_requirements=unmet_reqs,
                        open_conflicts=open_conflicts,
                        stop_reason=stop_reason,
                        clarifications=clarifications,
                        ledger=ledger,
                        source_priority=source_priority,
                        conflict_resolutions=conflict_resolutions,
                    )
                ),
            ],
            session=ctx.session,
            meter_standalone=ctx.meter_global,
        )
    except AppShutdownError as exc:
        return await _global_cap_command(ctx, exc, return_node="write_report")

    # Ensure no requirement with verified findings is silently dropped if the writer stops early.
    drafted_req_ids = {
        sec.requirement_id
        for sec in draft.sections
        if any(s.text.strip() for s in sec.sentences)
    }
    sections_list = list(draft.sections)
    for req in requirements:
        if req.id in covered_reqs and req.id not in drafted_req_ids:
            req_findings = [f for f in verified_findings if f.requirement == req.id]
            fallback_sentences = [
                ReportSentence(
                    text=f.claim.strip(),
                    evidence_ids=[e.id for e in f.evidence],
                )
                for f in req_findings
                if f.claim.strip() and f.evidence
            ]
            if fallback_sentences:
                sections_list.append(
                    ReportSection(
                        requirement_id=req.id,
                        heading=f"{req.id}: {req.text[:100].rstrip('.')}",
                        sentences=fallback_sentences,
                    )
                )
                drafted_req_ids.add(req.id)

    gaps = list(draft.evidence_gaps)
    existing_gaps_blob = "\n".join(gaps)
    for req in unmet_reqs:
        if req.id not in drafted_req_ids and req.id not in existing_gaps_blob:
            gaps.append(f"{req.id}: {req.text} (limited source coverage)")

    # Drop conflicts that the user explicitly resolved; keep unresolved conflicts documented.
    resolved_conflict_keys = {
        str(r.get("conflict") or "").strip()
        for r in conflict_resolutions
        if str(r.get("resolution") or "").strip()
    }
    remaining_open = [c for c in open_conflicts if c not in resolved_conflict_keys]
    conflicts = list(dict.fromkeys([*draft.conflicts, *remaining_open]))

    normalized = draft.model_copy(
        update={"sections": sections_list, "evidence_gaps": gaps, "conflicts": conflicts}
    )
    await events.emit(
        ctx.run_uuid,
        "report_drafted",
        {
            "section_count": len(normalized.sections),
            "gap_count": len(normalized.evidence_gaps),
            "conflict_count": len(normalized.conflicts),
        },
    )
    return {"draft_report": normalized.model_dump(), "llm_calls": 1}


async def _verify_report_node(
    state: ResearchState,
    runtime: Runtime[ResearchContext],
) -> dict[str, Any] | Command[Literal["cap_hit"]]:
    ctx = runtime.context
    draft = ReportDraftOutput.model_validate(state.get("draft_report") or {})
    ledger: dict[str, EvidenceItem] = dict(state.get("ledger") or {})
    user_ev = _build_user_context_item(
        str(state.get("question") or ""),
        list(state.get("clarifications") or []),
        source_priority=state.get("source_priority"),
        conflict_resolutions=list(state.get("conflict_resolutions") or []),
    )
    if user_ev is not None and user_ev.id not in ledger:
        ledger[user_ev.id] = user_ev

    # Step 1: Deterministic ledger gate strips any sentence citing unretrieved/fabricated evidence IDs,
    # while allowing normalized IDs from the retrieved evidence ledger and user-provided context.
    pre_sections: list[dict[str, Any]] = []
    candidates: list[dict[str, object]] = []
    removed_count = 0

    for sec_idx, sec in enumerate(draft.sections):
        surviving: list[dict[str, Any]] = []
        for sent in sec.sentences:
            valid_ids: list[str] = []
            for raw_eid in sent.evidence_ids:
                hit = _lookup_ledger_item(str(raw_eid), ledger)
                if hit is not None and hit[0] not in valid_ids:
                    valid_ids.append(hit[0])
            if not valid_ids:
                removed_count += 1
                continue
            cand_idx = len(surviving)
            surviving.append({"text": sent.text, "evidence_ids": valid_ids})
            candidates.append(
                {
                    "section_index": sec_idx,
                    "sentence_index": cand_idx,
                    "text": sent.text,
                    "evidence_ids": valid_ids,
                }
            )
        pre_sections.append(
            {
                "requirement_id": sec.requirement_id,
                "heading": sec.heading,
                "sentences": surviving,
            }
        )

    # The executive summary has no per-sentence citations, so it is verified in the same call against
    # the evidence that survived the ledger gate. With no surviving evidence it has no support.
    summary_sentences = (
        [t for t in re.split(r"(?<=[.!?])\s+", draft.executive_summary.strip()) if t] if candidates else []
    )
    summary_evidence_ids = sorted({str(eid) for c in candidates for eid in c["evidence_ids"]})  # type: ignore[union-attr]

    # Step 2: Light-tier LLM verification with reasoning=False (Ruling 2).
    llm_calls = 0
    rejected_pairs: set[tuple[int, int]] = set()
    if candidates:
        verify_model = _build_model("verify", ctx, reasoning=False, max_output_tokens=4096)
        try:
            ver_out = await invoke_structured(
                verify_model,
                ReportVerificationOutput,
                [
                    SystemMessage(content=REPORT_VERIFIER_SYSTEM_PROMPT),
                    HumanMessage(
                        content=build_report_verifier_prompt(
                            candidates=candidates,
                            ledger=ledger,
                            summary_sentences=summary_sentences,
                            summary_evidence_ids=summary_evidence_ids,
                        )
                    ),
                ],
                session=ctx.session,
                meter_standalone=ctx.meter_global,
            )
            llm_calls = 1
            for verdict in ver_out.verdicts:
                if not verdict.supported:
                    rejected_pairs.add((verdict.section_index, verdict.sentence_index))
        except AppShutdownError as exc:
            return await _global_cap_command(ctx, exc, return_node="verify_report")
        except Exception as exc:  # noqa: BLE001
            logger.warning("Report LLM verifier fell back to ledger gate after error: %s", exc)

    verified_sections: list[dict[str, Any]] = []
    used_evidence_ids: set[str] = set()
    kept_count = 0

    shown_chunks: dict[str, dict[str, Any]] = {}
    shown_nodes: dict[str, dict[str, Any]] = {}
    for eid, item in ledger.items():
        if item.type == "chunk":
            shown_chunks[eid] = {
                "chunk_id": eid,
                "doc_uuid": item.doc_uuid,
                "page_start": item.page,
                "filename": item.title,
            }
        elif item.type == "node":
            shown_nodes[eid] = {
                "node_uuid": eid,
                "name": item.title,
                "filename": item.title,
            }

    for sec_idx, sec in enumerate(pre_sections):
        final_sentences: list[dict[str, Any]] = []
        for sent_idx, sent in enumerate(sec["sentences"]):
            if (sec_idx, sent_idx) in rejected_pairs:
                removed_count += 1
                continue
            human_text = humanize_answer_references(
                str(sent["text"]),
                shown_chunks=shown_chunks,
                shown_nodes=shown_nodes,
                docs_meta=ctx.docs_meta,
            )
            final_sentences.append({"text": human_text, "evidence_ids": list(sent["evidence_ids"])})
            used_evidence_ids.update(sent["evidence_ids"])
            kept_count += 1
        verified_sections.append(
            {
                "requirement_id": sec["requirement_id"],
                "heading": sec["heading"],
                "sentences": final_sentences,
            }
        )

    verified_summary = " ".join(t for i, t in enumerate(summary_sentences) if (-1, i) not in rejected_pairs)
    human_summary = humanize_answer_references(
        verified_summary,
        shown_chunks=shown_chunks,
        shown_nodes=shown_nodes,
        docs_meta=ctx.docs_meta,
    )
    citations = [ledger[eid].model_dump() for eid in sorted(used_evidence_ids) if eid in ledger]
    markdown = _render_report_markdown(
        title=draft.title,
        executive_summary=human_summary,
        sections=verified_sections,
        evidence_gaps=list(draft.evidence_gaps),
        conflicts=list(draft.conflicts),
        citations=citations,
    )

    verified_report = {
        "title": draft.title,
        "executive_summary": human_summary,
        "sections": verified_sections,
        "evidence_gaps": list(draft.evidence_gaps),
        "conflicts": list(draft.conflicts),
        "citations": citations,
        "markdown": markdown,
    }
    await events.emit(
        ctx.run_uuid,
        "report_verified",
        {
            "kept_sentences": kept_count,
            "removed_sentences": removed_count,
            "citation_count": len(citations),
        },
    )
    return {"draft_report": verified_report, "llm_calls": llm_calls}


def _render_clean_deliverable_fallback(
    *,
    title: str,
    executive_summary: str,
    sections: list[dict[str, Any]],
) -> str:
    """Deterministic fallback deliverable when the LLM polish pass is unavailable."""
    parts: list[str] = []
    if title.strip():
        parts.append(f"# {title.strip()}")
    if executive_summary.strip():
        parts.append(f"## Executive Summary\n\n{executive_summary.strip()}")
    for sec in sections:
        heading = re.sub(r"^R\d+\s*[:\-–—]\s*", "", str(sec.get("heading") or "").strip(), flags=re.IGNORECASE)
        sents = [str(s.get("text") or "").strip() for s in (sec.get("sentences") or []) if str(s.get("text") or "").strip()]
        if not sents:
            continue
        # Group into readable 3-sentence paragraphs instead of one giant wall of text.
        paragraphs = [" ".join(sents[i : i + 3]) for i in range(0, len(sents), 3)]
        body = "\n\n".join(paragraphs)
        parts.append(f"## {heading or 'Overview'}\n\n{body}")
    return deslop_markdown(strip_internal_report_sections("\n\n".join(parts)))


async def _polish_report_node(
    state: ResearchState,
    runtime: Runtime[ResearchContext],
) -> dict[str, Any] | Command[Literal["cap_hit"]]:
    ctx = runtime.context
    report = dict(state.get("draft_report") or {})
    question_str = str(state.get("question") or "")
    clarifications = list(state.get("clarifications") or [])
    verified_sections = list(report.get("sections") or [])
    summary = str(report.get("executive_summary") or "").strip()
    raw_title = str(report.get("title") or question_str or "Technical Report")
    genre = infer_document_genre(question_str, raw_title, clarifications)
    clean_title = clean_document_title(raw_title, fallback=raw_title or genre)

    deliverable_md = _render_clean_deliverable_fallback(
        title=clean_title,
        executive_summary=summary,
        sections=verified_sections,
    )
    subtitle = ""
    doc_type = genre
    used_llm = False
    llm_calls = 0

    if verified_sections or summary:
        try:
            polish_model = _build_model("polish", ctx, reasoning=False)
        except KeyError:
            polish_model = None

        if polish_model is not None:
            try:
                polished = await invoke_structured(
                    polish_model,
                    PolishedDocumentOutput,
                    [
                        SystemMessage(content=REPORT_POLISH_SYSTEM_PROMPT),
                        HumanMessage(
                            content=build_report_polish_prompt(
                                question=question_str,
                                title=clean_title,
                                document_type=genre,
                                executive_summary=summary,
                                sections=verified_sections,
                                clarifications=clarifications,
                            )
                        ),
                    ],
                    session=ctx.session,
                    meter_standalone=ctx.meter_global,
                )
                llm_calls = 1
                candidate_body = deslop_markdown(strip_internal_report_sections(polished.markdown))
                if candidate_body:
                    clean_title = clean_document_title(polished.title or clean_title, fallback=clean_title)
                    subtitle = deslop_markdown(polished.subtitle or "").strip()
                    if subtitle.lower() == clean_title.lower():
                        subtitle = ""
                    doc_type = (polished.document_type or "").strip() or genre
                    # Ensure Markdown begins with a single clean H1 title for standalone `.md` & preview.
                    first_line = candidate_body.splitlines()[0].strip() if candidate_body else ""
                    if first_line.startswith("# "):
                        deliverable_md = candidate_body
                    else:
                        deliverable_md = f"# {clean_title}\n\n{candidate_body}"
                    used_llm = True
            except AppShutdownError as exc:
                return await _global_cap_command(ctx, exc, return_node="polish_report")
            except Exception as exc:  # noqa: BLE001
                logger.warning("Report polish pass fell back to deterministic formatting: %s", exc)

    updated_report = {
        **report,
        "title": clean_title,
        "subtitle": subtitle,
        "document_type": doc_type,
        "deliverable_markdown": deliverable_md,
    }
    await events.emit(
        ctx.run_uuid,
        "report_polished",
        {"document_type": doc_type, "llm_polished": used_llm},
    )
    return {"draft_report": updated_report, "llm_calls": llm_calls}


async def _finish_node(state: ResearchState, runtime: Runtime[ResearchContext]) -> dict[str, Any]:
    ctx = runtime.context
    report = dict(state.get("draft_report") or {})
    stop_reason = str(state.get("stop_reason") or "satisfied")
    _drop_run_semaphore(ctx.run_uuid)
    await events.emit(
        ctx.run_uuid,
        "run_finished",
        {
            "stop_reason": stop_reason,
            "citation_count": len(report.get("citations") or []),
            "gap_count": len(report.get("evidence_gaps") or []),
        },
    )
    return {"report": report, "stop_reason": stop_reason}


def build_research_graph(checkpointer: Any) -> CompiledStateGraph[ResearchState, ResearchContext, Any, Any]:
    """Compile the full deep-research StateGraph with `ResearchContext` as runtime context."""
    builder: StateGraph[Any, Any, Any, Any] = StateGraph(ResearchState, context_schema=ResearchContext)
    builder.add_node("analyse", _analyse_node)
    builder.add_node("clarify", _clarify_node)
    builder.add_node("extract_requirements", _extract_requirements_node)
    builder.add_node("plan", _plan_node)
    builder.add_node("validate", _validate_node)
    builder.add_node("approve", _approve_node)
    builder.add_node("dispatch", _dispatch_node)
    builder.add_node("subagent", cast(Any, _subagent_node))
    builder.add_node("assess", _assess_node)
    builder.add_node("resolve_conflicts", _resolve_conflicts_node)
    builder.add_node("cap_hit", _cap_hit_node)
    builder.add_node("write_report", _write_report_node)
    builder.add_node("verify_report", _verify_report_node)
    builder.add_node("polish_report", _polish_report_node)
    builder.add_node("finish", _finish_node)

    builder.add_edge(START, "analyse")
    builder.add_conditional_edges(
        "analyse",
        _route_after_analyse,
        {"clarify": "clarify", "extract_requirements": "extract_requirements"},
    )
    builder.add_edge("clarify", "extract_requirements")
    builder.add_edge("extract_requirements", "plan")
    builder.add_edge("plan", "validate")
    builder.add_conditional_edges(
        "dispatch",
        _route_after_dispatch,
        ["subagent", "assess", "cap_hit"],
    )
    builder.add_edge("subagent", "assess")
    builder.add_edge("write_report", "verify_report")
    builder.add_edge("verify_report", "polish_report")
    builder.add_edge("polish_report", "finish")
    builder.add_edge("finish", END)

    return builder.compile(checkpointer=checkpointer)
