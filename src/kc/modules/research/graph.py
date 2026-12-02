"""LangGraph deep-research orchestrator graph (planning half: clarify -> requirements -> plan -> validate -> approve)."""
from __future__ import annotations

from typing import Any, Literal, cast

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime
from langgraph.types import Command, interrupt
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from src.kc.core.config import settings
from src.kc.core.models import ainvoke_metered
from src.kc.modules.chat.manifest import build_workspace_manifest
from src.kc.modules.research import events
from src.kc.modules.research.policy import Step, model_for_step
from src.kc.modules.research.prompts import (
    ANALYSE_SYSTEM_PROMPT,
    PLAN_QA_SYSTEM_PROMPT,
    PLAN_SYSTEM_PROMPT,
    REQUIREMENTS_SYSTEM_PROMPT,
    build_analyse_prompt,
    build_plan_prompt,
    build_plan_qa_prompt,
    build_requirements_prompt,
)
from src.kc.modules.research.schema import PlanViolation, Requirement, ResearchTask
from src.kc.modules.research.state import ResearchContext, ResearchState, replace_map
from src.kc.modules.research.validation import validate_plan


class AnalyseOutput(BaseModel):
    questions: list[str] = Field(default_factory=list, max_length=5)
    rationale: str = ""


class RequirementsOutput(BaseModel):
    requirements: list[Requirement] = Field(min_length=1)


class PlanOutput(BaseModel):
    tasks: list[ResearchTask] = Field(min_length=1)


class PlanQAOutput(BaseModel):
    violations: list[PlanViolation] = Field(default_factory=list)


def allowed_tools_for_context(ctx: ResearchContext) -> set[str]:
    """Allowed planner/sub-agent tool keys for this run (spec §9.8)."""
    tools = {"search", "graph_search_tools"}
    if ctx.web_enabled:
        tools.update({"web_search", "web_fetch"})
    return tools


def _build_model(step: Step, ctx: ResearchContext, *, reasoning: bool = True) -> BaseChatModel:
    return model_for_step(
        step,
        tier_map=ctx.tier_map,
        set_name=ctx.model_set,
        mode=ctx.mode,
        byok_model=ctx.byok_model,
        byok_api_key=ctx.byok_api_key,
        base_url=ctx.base_url,
        reasoning=reasoning,
    )


async def invoke_structured[TModel: BaseModel](
    model: BaseChatModel,
    schema: type[TModel],
    messages: list[BaseMessage],
    *,
    session: AsyncSession | None = None,
) -> TModel:
    """Invoke `model.with_structured_output(schema)` through `ainvoke_metered` for metering and retries."""
    structured = model.with_structured_output(schema)
    result = await ainvoke_metered(cast(BaseChatModel, structured), messages, session=session)
    if isinstance(result, schema):
        return result
    if isinstance(result, dict):
        return schema.model_validate(result)
    return schema.model_validate_json(str(getattr(result, "content", result)))


async def _workspace_manifest(ctx: ResearchContext) -> str:
    return await build_workspace_manifest(
        ctx.session,
        project_uuid=ctx.project_uuid,
        user_uuid=ctx.user_uuid,
        docs_meta=ctx.docs_meta,
        source_scope=ctx.source_scope,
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


async def _analyse_node(state: ResearchState, runtime: Runtime[ResearchContext]) -> dict[str, Any]:
    ctx = runtime.context
    manifest = await _workspace_manifest(ctx)
    model = _build_model("analyse", ctx)
    out = await invoke_structured(
        model,
        AnalyseOutput,
        [
            SystemMessage(content=ANALYSE_SYSTEM_PROMPT),
            HumanMessage(content=build_analyse_prompt(state["question"], manifest)),
        ],
        session=ctx.session,
    )
    questions = [q.strip() for q in out.questions if q and q.strip()][:5]
    await events.emit(
        ctx.run_uuid,
        "analyse_completed",
        {"question_count": len(questions), "questions": questions},
    )
    return {"clarifying_questions": questions, "llm_calls": 1}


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
    await events.emit(
        ctx.run_uuid,
        "clarify_completed",
        {"skipped": len(clarifications) == 0, "answer_count": len(clarifications)},
    )
    return {"clarifications": clarifications}


async def _extract_requirements_node(state: ResearchState, runtime: Runtime[ResearchContext]) -> dict[str, Any]:
    ctx = runtime.context
    manifest = await _workspace_manifest(ctx)
    model = _build_model("requirements", ctx)
    out = await invoke_structured(
        model,
        RequirementsOutput,
        [
            SystemMessage(content=REQUIREMENTS_SYSTEM_PROMPT),
            HumanMessage(
                content=build_requirements_prompt(
                    state["question"],
                    list(state.get("clarifications") or []),
                    manifest,
                )
            ),
        ],
        session=ctx.session,
    )
    reqs = list(out.requirements)
    await events.emit(
        ctx.run_uuid,
        "requirements_extracted",
        {"count": len(reqs), "requirements": [r.model_dump() for r in reqs]},
    )
    return {"requirements": reqs, "repair_round": 0, "violations": [], "llm_calls": 1}


async def _plan_node(state: ResearchState, runtime: Runtime[ResearchContext]) -> dict[str, Any]:
    ctx = runtime.context
    manifest = await _workspace_manifest(ctx)
    requirements = list(state.get("requirements") or [])
    violations = list(state.get("violations") or [])
    repair_round = int(state.get("repair_round") or 0)
    allowed_tools = sorted(allowed_tools_for_context(ctx))

    model = _build_model("plan", ctx)
    out = await invoke_structured(
        model,
        PlanOutput,
        [
            SystemMessage(content=PLAN_SYSTEM_PROMPT),
            HumanMessage(
                content=build_plan_prompt(
                    question=state["question"],
                    requirements=requirements,
                    manifest=manifest,
                    allowed_tools=allowed_tools,
                    max_tasks=settings.research_max_tasks,
                    max_tool_calls_per_task=settings.research_max_tool_calls_per_task,
                    max_dependency_depth=settings.research_max_dependency_depth,
                    violations=violations,
                    user_note=state.get("user_note"),
                )
            ),
        ],
        session=ctx.session,
    )
    task_map = {t.task_id: t for t in out.tasks}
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
) -> Command[Literal["plan", "approve"]]:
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
        # Light-tier QA check disables hidden reasoning (Ruling 3).
        qa_model = _build_model("plan_qa", ctx, reasoning=False)
        qa_out = await invoke_structured(
            qa_model,
            PlanQAOutput,
            [
                SystemMessage(content=PLAN_QA_SYSTEM_PROMPT),
                HumanMessage(
                    content=build_plan_qa_prompt(
                        question=state["question"],
                        requirements=requirements,
                        tasks=tasks,
                    )
                ),
            ],
            session=ctx.session,
        )
        qa_violations = list(qa_out.violations)
        qa_calls = 1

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
) -> Command[Literal["plan", "__end__"]]:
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
    return Command(goto=END, update={"violations": violations})


def build_research_graph(checkpointer: Any) -> CompiledStateGraph:
    """Compile the deep-research StateGraph with `ResearchContext` as runtime context."""
    builder: StateGraph[Any, Any, Any, Any] = StateGraph(ResearchState, context_schema=ResearchContext)
    builder.add_node("analyse", _analyse_node)
    builder.add_node("clarify", _clarify_node)
    builder.add_node("extract_requirements", _extract_requirements_node)
    builder.add_node("plan", _plan_node)
    builder.add_node("validate", _validate_node)
    builder.add_node("approve", _approve_node)

    builder.add_edge(START, "analyse")
    builder.add_conditional_edges(
        "analyse",
        _route_after_analyse,
        {"clarify": "clarify", "extract_requirements": "extract_requirements"},
    )
    builder.add_edge("clarify", "extract_requirements")
    builder.add_edge("extract_requirements", "plan")
    builder.add_edge("plan", "validate")

    return builder.compile(checkpointer=checkpointer)
