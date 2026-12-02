"""Sub-agent runner with fixed harness, tool allowlist, evidence verification, and single escalation (spec §7.6)."""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import (
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.tools import BaseTool, StructuredTool
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from src.kc.core.llm import scrub_secrets
from src.kc.core.models import ainvoke_metered
from src.kc.modules.chat.tools import (
    TurnToolContext,
    build_turn_tools,
    execute_tool_calls,
    extract_all_tool_calls,
)
from src.kc.modules.research.evidence import ledger_from_tool_context, verify_findings
from src.kc.modules.research.prompts import (
    SUBAGENT_SUBMIT_NOW_PROMPT,
    build_subagent_system_prompt,
    build_subagent_task_brief,
)
from src.kc.modules.research.schema import (
    EvidenceItem,
    FindingsV1,
    Requirement,
    ResearchTask,
)

SUBMIT_FINDINGS_TOOL = "submit_findings"

_NON_GRAPH_TOOL_NAMES = frozenset({"search", "web_search", "web_fetch", "create_document", "tree_of_thoughts"})
_FORBIDDEN_SUBAGENT_TOOLS = frozenset({"create_document", "tree_of_thoughts"})


def _make_submit_findings_tool() -> StructuredTool:
    async def _submit_noop(
        task_id: str,
        status: Literal["complete", "partial", "blocked", "failed"],
        findings: list[Any],
        criteria: list[Any],
        gaps: list[str] | None = None,
        conflicts: list[str] | None = None,
        suggested_followups: list[str] | None = None,
    ) -> str:
        return "FINDINGS_RECORDED"

    return StructuredTool.from_function(
        coroutine=_submit_noop,
        name=SUBMIT_FINDINGS_TOOL,
        description=(
            "Submit the final verified findings for this research task in strict FindingsV1 format. "
            "Cite only evidence IDs returned by tools during this run with verbatim quotes."
        ),
        args_schema=FindingsV1,
    )


_SUBMIT_FINDINGS_TOOL_INSTANCE = _make_submit_findings_tool()


@dataclass
class SubagentOutcome:
    task_id: str
    result: FindingsV1
    evidence: list[EvidenceItem]
    llm_calls: int
    escalated: bool


def _filter_subagent_tools(ctx: TurnToolContext, allowed_entries: list[str]) -> list[BaseTool]:
    """Filter `build_turn_tools(ctx)` strictly to `task.tools`; never expose spawn/create_document/tree_of_thoughts."""
    allowed = set(allowed_entries)
    filtered: list[BaseTool] = []
    for tool in build_turn_tools(ctx):
        name = tool.name
        if name in _FORBIDDEN_SUBAGENT_TOOLS or "spawn" in name.lower():
            continue
        if name == "search":
            if "search" in allowed:
                filtered.append(tool)
        elif name == "web_search":
            if "web_search" in allowed and ctx.allow_web:
                filtered.append(tool)
        elif name == "web_fetch":
            if "web_fetch" in allowed and ctx.allow_web:
                filtered.append(tool)
        elif name not in _NON_GRAPH_TOOL_NAMES and "graph_search_tools" in allowed:
            filtered.append(tool)
    return filtered


def _clone_fresh_context(ctx: TurnToolContext, *, max_tool_calls: int) -> TurnToolContext:
    """Create a fresh TurnToolContext with the same scope/settings and empty evidence/call state."""
    return TurnToolContext(
        project_uuid=ctx.project_uuid,
        user_uuid=ctx.user_uuid,
        convo_uuid=ctx.convo_uuid,
        session=ctx.session,
        source_scope=list(ctx.source_scope),
        excluded_docs=list(ctx.excluded_docs),
        search_mode=ctx.search_mode,
        allow_web=ctx.allow_web,
        serp_api_key=ctx.serp_api_key,
        search_limits_override=dict(ctx.search_limits_override) if ctx.search_limits_override is not None else None,
        mode=ctx.mode,
        byok_api_key=ctx.byok_api_key,
        base_url=ctx.base_url,
        model=ctx.model,
        use_graph=ctx.use_graph,
        docs_meta=dict(ctx.docs_meta),
        max_tool_calls=max_tool_calls,
        enforce_empty_scope=ctx.enforce_empty_scope,
    )


def _handle_terminal_submissions(
    terminal_calls: list[tuple[str, str, dict[str, Any]]],
    *,
    task_id: str,
) -> tuple[list[ToolMessage], FindingsV1 | None, str | None]:
    """Validate every terminal `submit_findings` call, answering every call_id with exactly one ToolMessage."""
    msgs: list[ToolMessage] = []
    last_valid: FindingsV1 | None = None
    last_err: str | None = None

    for call_id, t_name, args in terminal_calls:
        try:
            validated = FindingsV1.model_validate(args)
            last_valid = validated.model_copy(update={"task_id": task_id})
            msgs.append(ToolMessage(content="FINDINGS_RECORDED", tool_call_id=call_id, name=t_name))
        except ValidationError as exc:
            err_text = scrub_secrets(str(exc))
            last_err = err_text
            msgs.append(
                ToolMessage(
                    content=f"TOOL_ERROR: invalid {t_name} arguments: {err_text}",
                    tool_call_id=call_id,
                    name=t_name,
                    status="error",
                )
            )
    return msgs, last_valid, last_err


async def _run_attempt(
    *,
    task: ResearchTask,
    system_prompt: str,
    task_brief: str,
    attempt_ctx: TurnToolContext,
    model: BaseChatModel,
    session: AsyncSession | None,
    emit: Callable[[str, dict[str, Any]], Awaitable[None]],
    meter_standalone: bool = False,
) -> tuple[FindingsV1 | None, int, str | None]:
    max_tool_calls = max(0, int(task.budget.max_tool_calls))
    attempt_ctx.max_tool_calls = max_tool_calls

    turn_tools = _filter_subagent_tools(attempt_ctx, task.tools)
    all_tools: list[BaseTool] = [*turn_tools, _SUBMIT_FINDINGS_TOOL_INSTANCE]
    submit_only_tools: list[BaseTool] = [_SUBMIT_FINDINGS_TOOL_INSTANCE]
    tools_by_name = {t.name: t for t in turn_tools}

    tool_choice_relaxed = False
    bound_all = model.bind_tools(all_tools, tool_choice="any")
    llm_calls = 0
    step_num = 0

    def next_step() -> int:
        nonlocal step_num
        step_num += 1
        return step_num

    async def emit_tool_trace(step: dict[str, Any]) -> None:
        await emit("subagent_tool", {"task_id": task.task_id, **step})

    async def invoke(active_tools: list[BaseTool], msgs: list[BaseMessage], *, use_all: bool) -> Any:
        nonlocal bound_all, tool_choice_relaxed, llm_calls
        if use_all:
            runnable = bound_all
        elif tool_choice_relaxed:
            runnable = model.bind_tools(active_tools)
        else:
            runnable = model.bind_tools(active_tools, tool_choice="any")

        try:
            reply = await ainvoke_metered(
                runnable, msgs, session=session, meter_standalone=meter_standalone
            )
        except Exception as exc:
            if "tool_choice" not in str(exc).lower() or tool_choice_relaxed:
                raise
            tool_choice_relaxed = True
            relaxed = model.bind_tools(active_tools)
            if use_all:
                bound_all = relaxed
            reply = await ainvoke_metered(
                relaxed, msgs, session=session, meter_standalone=meter_standalone
            )
        llm_calls += 1
        return reply

    messages: list[BaseMessage] = [
        SystemMessage(content=system_prompt),
        HumanMessage(content=task_brief),
    ]
    max_rounds = max_tool_calls + 2
    round_num = 0

    while attempt_ctx.total_calls < max_tool_calls and round_num < max_rounds:
        round_num += 1
        ai_msg = await invoke(all_tools, messages, use_all=True)
        messages.append(ai_msg)

        all_calls = extract_all_tool_calls(ai_msg)
        if not all_calls:
            return None, llm_calls, "model returned no tool calls"

        tool_messages, terminal_calls = await execute_tool_calls(
            all_calls,
            tools_by_name=tools_by_name,
            emit_trace=emit_tool_trace,
            step_counter=next_step,
            terminal_tools={SUBMIT_FINDINGS_TOOL},
        )
        term_msgs, submitted, val_err = _handle_terminal_submissions(terminal_calls, task_id=task.task_id)
        tool_messages.extend(term_msgs)
        messages.extend(tool_messages)

        has_non_submit = any(c["name"] != SUBMIT_FINDINGS_TOOL for c in all_calls)
        has_submit_error = val_err is not None or any(
            m.name == SUBMIT_FINDINGS_TOOL and m.status == "error" for m in tool_messages
        )
        if has_submit_error and not has_non_submit:
            return None, llm_calls, val_err or "invalid submit_findings arguments"

        if submitted is not None and not has_non_submit and not any(m.status == "error" for m in tool_messages):
            return submitted, llm_calls, None

    # Tool budget or round limit spent: one final submit-now turn.
    messages.append(HumanMessage(content=SUBAGENT_SUBMIT_NOW_PROMPT))
    ai_msg = await invoke(submit_only_tools, messages, use_all=False)
    messages.append(ai_msg)

    all_calls = extract_all_tool_calls(ai_msg)
    if not all_calls:
        return None, llm_calls, "model returned no submit_findings after tool budget exhausted"

    tool_messages, terminal_calls = await execute_tool_calls(
        all_calls,
        tools_by_name={},
        emit_trace=emit_tool_trace,
        step_counter=next_step,
        terminal_tools={SUBMIT_FINDINGS_TOOL},
    )
    term_msgs, submitted, val_err = _handle_terminal_submissions(terminal_calls, task_id=task.task_id)
    tool_messages.extend(term_msgs)
    messages.extend(tool_messages)

    if submitted is not None and val_err is None:
        return submitted, llm_calls, None
    return None, llm_calls, val_err or "invalid submit_findings after tool budget exhausted"


async def run_subagent(
    task: ResearchTask,
    *,
    requirements: list[Requirement],
    read_context: str,
    ctx: TurnToolContext,
    model_factory: Callable[[Literal["subagent", "subagent_escalated"]], BaseChatModel],
    session: AsyncSession | None,
    emit: Callable[[str, dict[str, Any]], Awaitable[None]],
    meter_standalone: bool = False,
) -> SubagentOutcome:
    """Run one research sub-agent task with fixed harness, single escalation retry, and ledger verification."""
    system_prompt = build_subagent_system_prompt(task.specialty)
    task_brief = build_subagent_task_brief(task, requirements, read_context)

    await emit("subagent_started", {"task_id": task.task_id, "specialty": task.specialty})

    model = model_factory("subagent")
    raw_result, calls_1, fail_reason = await _run_attempt(
        task=task,
        system_prompt=system_prompt,
        task_brief=task_brief,
        attempt_ctx=ctx,
        model=model,
        session=session,
        emit=emit,
        meter_standalone=meter_standalone,
    )
    total_llm_calls = calls_1
    active_ctx = ctx
    escalated = False

    if raw_result is None:
        escalated = True
        await emit(
            "subagent_escalated",
            {"task_id": task.task_id, "reason": scrub_secrets(fail_reason or "invalid findings")},
        )
        retry_ctx = _clone_fresh_context(ctx, max_tool_calls=max(0, int(task.budget.max_tool_calls)))
        escalated_model = model_factory("subagent_escalated")
        raw_result, calls_2, _ = await _run_attempt(
            task=task,
            system_prompt=system_prompt,
            task_brief=task_brief,
            attempt_ctx=retry_ctx,
            model=escalated_model,
            session=session,
            emit=emit,
            meter_standalone=meter_standalone,
        )
        total_llm_calls += calls_2
        active_ctx = retry_ctx

    evidence = ledger_from_tool_context(active_ctx)
    if raw_result is None:
        final_result = FindingsV1(task_id=task.task_id, status="failed", findings=[], criteria=[])
    else:
        ledger = {item.id: item for item in evidence}
        verified = verify_findings(raw_result.findings, ledger)
        final_result = raw_result.model_copy(update={"task_id": task.task_id, "findings": verified})

    await emit(
        "subagent_finished",
        {
            "task_id": task.task_id,
            "status": final_result.status,
            "verified_findings": len(final_result.findings),
            "escalated": escalated,
            "llm_calls": total_llm_calls,
        },
    )
    return SubagentOutcome(
        task_id=task.task_id,
        result=final_result,
        evidence=evidence,
        llm_calls=total_llm_calls,
        escalated=escalated,
    )
