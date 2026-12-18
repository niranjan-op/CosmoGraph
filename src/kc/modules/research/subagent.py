"""Sub-agent runner with fixed harness, tool allowlist, evidence verification, and single escalation (spec §7.6)."""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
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
    _GRAPH_TOOL_SCHEMAS,
    TurnToolContext,
    build_turn_tools,
    execute_tool_calls,
    extract_all_tool_calls,
)
from src.kc.modules.research.evidence import (
    ledger_from_tool_context,
    merge_ledger,
    verify_findings_detailed,
)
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

_ALLOWED_GRAPH_TOOL_NAMES = frozenset(_GRAPH_TOOL_SCHEMAS.keys())
_FORBIDDEN_SUBAGENT_TOOLS = frozenset({"create_document", "propose_graph_update"})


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
    failed_urls: list[dict[str, Any]] = field(default_factory=list)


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
        elif name in _ALLOWED_GRAPH_TOOL_NAMES and "graph_search_tools" in allowed:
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
        tool_limits_override=dict(ctx.tool_limits_override) if ctx.tool_limits_override is not None else None,
        enforce_empty_scope=ctx.enforce_empty_scope,
    )


def _with_upstream(
    live: list[EvidenceItem],
    upstream_ledger: dict[str, EvidenceItem] | None,
) -> dict[str, EvidenceItem]:
    """Live evidence plus upstream evidence. Live chunks win; for urls merge_ledger keeps the
    longer text, so the 280-char snippet seeded by _seed_upstream_urls never replaces the
    full upstream page text a citation's quote is checked against."""
    return merge_ledger({item.id: item for item in live}, list((upstream_ledger or {}).values()))


def _seed_upstream_urls(
    ctx: TurnToolContext,
    upstream_ledger: dict[str, EvidenceItem] | None,
    allowed_tools: list[str],
) -> None:
    """Expose upstream web_search URLs to `web_fetch` when this task reads prior web tasks."""
    if not upstream_ledger or "web_fetch" not in allowed_tools:
        return
    for item in upstream_ledger.values():
        if item.type == "url" and item.url and item.url not in ctx.shown_urls:
            ctx.shown_urls[item.url] = {
                "title": item.title or item.url,
                "url": item.url,
                "snippet": item.text[:280],
                "source": "upstream",
            }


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
    upstream_ledger: dict[str, EvidenceItem] | None = None,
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
    fruitless_rounds = 0
    repaired_submit = False
    repaired_citations = False

    def _can_repair_submit(term_calls: list[tuple[str, str, dict[str, Any]]]) -> bool:
        if repaired_submit:
            return False
        has_evidence = bool(
            attempt_ctx.total_calls > 0
            or attempt_ctx.shown_chunks
            or attempt_ctx.shown_nodes
            or attempt_ctx.shown_urls
        )
        if not has_evidence:
            return False
        return any(
            isinstance(args, dict) and "task_id" in args and "status" in args
            for _, _, args in term_calls
        )

    async def _try_repair_submit() -> tuple[FindingsV1 | None, str | None]:
        nonlocal repaired_submit
        repaired_submit = True
        repair_msg = await invoke(submit_only_tools, messages, use_all=False)
        messages.append(repair_msg)
        repair_calls = extract_all_tool_calls(repair_msg)
        if not repair_calls:
            return None, "model returned no submit_findings on schema repair"
        r_tool_msgs, r_term_calls = await execute_tool_calls(
            repair_calls,
            tools_by_name={},
            emit_trace=emit_tool_trace,
            step_counter=next_step,
            terminal_tools={SUBMIT_FINDINGS_TOOL},
        )
        r_term_msgs, r_submitted, r_err = _handle_terminal_submissions(r_term_calls, task_id=task.task_id)
        r_tool_msgs.extend(r_term_msgs)
        messages.extend(r_tool_msgs)
        if r_submitted is not None and r_err is None:
            return r_submitted, None
        return None, r_err or "invalid submit_findings on schema repair"

    async def _maybe_repair_zero_verified(
        submitted_payload: FindingsV1,
        sent_tool_msgs: list[ToolMessage],
    ) -> FindingsV1:
        """If every submitted finding failed citation verification while evidence exists, give 1 repair turn."""
        nonlocal repaired_citations
        if repaired_citations or not submitted_payload.findings:
            return submitted_payload
        live_evidence = ledger_from_tool_context(attempt_ctx)
        live_ledger = _with_upstream(live_evidence, upstream_ledger)
        if not live_ledger:
            return submitted_payload
        verified_now, _reasons, samples = verify_findings_detailed(
            submitted_payload.findings, live_ledger
        )
        if verified_now:
            return submitted_payload

        repaired_citations = True
        sample_valid_ids = list(live_ledger.keys())[:5]
        err_detail = (
            f"TOOL_ERROR: 0 of {len(submitted_payload.findings)} findings passed citation verification "
            f"({'; '.join(samples) or 'invalid id or non-verbatim quote'}). "
            f"Use exact retrieved chunk_id/node_uuid/URL in evidence[].id (e.g. {', '.join(sample_valid_ids)}) "
            "— never filenames or '(file, p. N)' labels — with verbatim quotes copied from the tool outputs, "
            "and call submit_findings again."
        )
        # Replace the last submit_findings ToolMessage with the actionable citation error before repair.
        for idx in range(len(messages) - 1, -1, -1):
            msg = messages[idx]
            if isinstance(msg, ToolMessage) and msg.name == SUBMIT_FINDINGS_TOOL:
                messages[idx] = ToolMessage(
                    content=err_detail,
                    tool_call_id=msg.tool_call_id,
                    name=msg.name,
                    status="error",
                )
                break
        else:
            if sent_tool_msgs:
                messages.append(HumanMessage(content=err_detail))

        repaired, _repair_err = await _try_repair_submit()
        return repaired if repaired is not None else submitted_payload

    while turn_tools and attempt_ctx.total_calls < max_tool_calls and round_num < max_rounds:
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
            if _can_repair_submit(terminal_calls):
                repaired, repair_err = await _try_repair_submit()
                if repaired is not None:
                    return repaired, llm_calls, None
                return None, llm_calls, repair_err or val_err or "invalid submit_findings arguments"
            return None, llm_calls, val_err or "invalid submit_findings arguments"

        if submitted is not None and not has_non_submit and not any(m.status == "error" for m in tool_messages):
            checked = await _maybe_repair_zero_verified(submitted, tool_messages)
            return checked, llm_calls, None

        non_submit_msgs = [m for m in tool_messages if m.name != SUBMIT_FINDINGS_TOOL]
        if non_submit_msgs and all(
            m.status == "error" or str(m.content).startswith(("LIMIT_REACHED:", "ERROR: URL "))
            for m in non_submit_msgs
        ):
            fruitless_rounds += 1
            if fruitless_rounds >= 2:
                break
        elif non_submit_msgs:
            fruitless_rounds = 0

    # Tool budget or round limit spent (or synthesis-only task with no retrieval tools): final submit turn.
    if round_num > 0:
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
        checked = await _maybe_repair_zero_verified(submitted, tool_messages)
        return checked, llm_calls, None
    if val_err is not None and _can_repair_submit(terminal_calls):
        repaired, repair_err = await _try_repair_submit()
        if repaired is not None:
            checked = await _maybe_repair_zero_verified(repaired, tool_messages)
            return checked, llm_calls, None
        return None, llm_calls, repair_err or val_err
    return None, llm_calls, val_err or "invalid submit_findings after tool budget exhausted"


def _build_user_context_evidence(
    question: str | None,
    clarifications: list[dict[str, str]] | None = None,
) -> EvidenceItem | None:
    parts: list[str] = []
    if question and question.strip():
        parts.append(question.strip())
    for item in clarifications or []:
        q_txt = str(item.get("question") or "").strip()
        a_txt = str(item.get("answer") or "").strip()
        if a_txt:
            parts.append(f"{q_txt}: {a_txt}" if q_txt else a_txt)
    if not parts:
        return None
    return EvidenceItem(
        id="user_context",
        type="user",
        title="User-provided context",
        text="\n".join(parts),
    )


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
    upstream_ledger: dict[str, EvidenceItem] | None = None,
    question: str | None = None,
    clarifications: list[dict[str, str]] | None = None,
    source_priority: str | None = None,
) -> SubagentOutcome:
    """Run one research sub-agent task with fixed harness, single escalation retry, and ledger verification."""
    system_prompt = build_subagent_system_prompt(task.specialty)
    task_brief = build_subagent_task_brief(
        task,
        requirements,
        read_context,
        question=question,
        clarifications=clarifications,
        source_priority=source_priority,
    )
    effective_upstream = dict(upstream_ledger or {})
    user_ev = _build_user_context_evidence(question, clarifications)
    if user_ev is not None and user_ev.id not in effective_upstream:
        effective_upstream[user_ev.id] = user_ev
    _seed_upstream_urls(ctx, effective_upstream or None, task.tools)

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
        upstream_ledger=effective_upstream or None,
    )
    total_llm_calls = calls_1
    active_ctx = ctx
    escalated = False

    attempt_1_evidence = ledger_from_tool_context(ctx)
    zero_verified_1 = False
    if raw_result is not None and raw_result.findings:
        v1, _dr1, _s1 = verify_findings_detailed(
            raw_result.findings, _with_upstream(attempt_1_evidence, effective_upstream or None)
        )
        if not v1:
            zero_verified_1 = True
            fail_reason = "all submitted findings failed evidence verification"

    if raw_result is None or zero_verified_1:
        escalated = True
        await emit(
            "subagent_escalated",
            {"task_id": task.task_id, "reason": scrub_secrets(fail_reason or "invalid findings")},
        )
        retry_ctx = _clone_fresh_context(ctx, max_tool_calls=max(0, int(task.budget.max_tool_calls)))
        _seed_upstream_urls(retry_ctx, effective_upstream or None, task.tools)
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
            upstream_ledger=effective_upstream or None,
        )
        total_llm_calls += calls_2
        active_ctx = retry_ctx

    evidence = ledger_from_tool_context(active_ctx)
    dropped_findings = 0
    drop_reasons: dict[str, int] = {}
    if raw_result is None:
        final_result = FindingsV1(task_id=task.task_id, status="failed", findings=[], criteria=[])
    else:
        combined_ledger = _with_upstream(evidence, effective_upstream or None)
        verified, drop_reasons, _samples = verify_findings_detailed(raw_result.findings, combined_ledger)
        dropped_findings = len(raw_result.findings) - len(verified)
        effective_status = raw_result.status
        if raw_result.findings and not verified and effective_status == "complete":
            effective_status = "partial"
        final_result = raw_result.model_copy(
            update={"task_id": task.task_id, "status": effective_status, "findings": verified}
        )

    await emit(
        "subagent_finished",
        {
            "task_id": task.task_id,
            "status": final_result.status,
            "verified_findings": len(final_result.findings),
            "dropped_findings": dropped_findings,
            "drop_reasons": drop_reasons,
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
        failed_urls=list(active_ctx.failed_urls.values()),
    )
