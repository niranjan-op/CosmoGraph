"""Simple chat agent: model-decided retrieval with a structured submit_answer tool and citation gate (D029 §6)."""
from __future__ import annotations

import inspect
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from src.kc.core.config import settings
from src.kc.core.models import (
    ainvoke_metered,
    extract_message_usage_tokens,
    message_text,
)
from src.kc.modules.chat.citations import (
    GroundedAgentAnswer,
    has_citation_block,
    parse_answer_with_citations,
)
from src.kc.modules.chat.tools import (
    TurnToolContext,
    build_turn_tools,
    execute_tool_calls,
    extract_all_tool_calls,
)

logger = logging.getLogger(__name__)

SUBMIT_ANSWER_TOOL = "submit_answer"

_TOOL_BUDGET_EXHAUSTED_PROMPT = (
    "[TOOL BUDGET EXHAUSTED] No more tool calls are available this turn. Answer the user now in plain text "
    "using only what you already retrieved, and say clearly what you could not find."
)
_LOOP_FALLBACK_ANSWER = (
    "I couldn't finish this answer within this turn's tool budget. Please try rephrasing the question "
    "or narrowing it to specific files."
)

_SUBMIT_REQUIRED_PROMPT = (
    "[SUBMIT REQUIRED] Finish by calling submit_answer with your answer, the exact ids you cite, and "
    "uses_project_facts. If the answer states facts about this project and you have not retrieved them "
    "this turn, call search or a graph tool first."
)

_CITATION_REQUIRED_PROMPT = (
    "[CITATION REQUIRED] Your answer states facts about this project but cites nothing retrieved this turn. "
    "Call search or a graph tool first, then answer with citations."
)


class _SubmitAnswerArgs(BaseModel):
    answer: str = Field(description="Final Markdown answer addressed directly to the user")
    cited_chunk_ids: list[str] = Field(
        default_factory=list,
        description="Exact chunk_id values from retrieved passages supporting claims in `answer`",
    )
    cited_node_uuids: list[str] = Field(
        default_factory=list,
        description="Exact node_uuid values from retrieved graph nodes supporting claims in `answer`",
    )
    cited_urls: list[str] = Field(
        default_factory=list,
        description="Exact URLs from web_search or web_fetch results supporting claims in `answer`",
    )
    uses_project_facts: bool = Field(
        default=False,
        description="True if `answer` makes factual claims about this project, its files, or its decisions",
    )


def _make_submit_answer_tool() -> StructuredTool:
    async def _submit_noop(
        answer: str,
        cited_chunk_ids: list[str] | None = None,
        cited_node_uuids: list[str] | None = None,
        cited_urls: list[str] | None = None,
        uses_project_facts: bool = False,
    ) -> str:
        return "ANSWER_RECORDED"

    return StructuredTool.from_function(
        coroutine=_submit_noop,
        name=SUBMIT_ANSWER_TOOL,
        description=(
            "Submit your final grounded answer to the user along with exact cited source IDs "
            "and whether the answer relies on project-specific facts."
        ),
        args_schema=_SubmitAnswerArgs,
    )


_SUBMIT_TOOL_INSTANCE = _make_submit_answer_tool()


@dataclass
class SimpleAgentResult:
    answer: GroundedAgentAnswer
    llm_calls: int
    input_tokens: int
    output_tokens: int
    citation_retry_used: bool


@dataclass
class _SimpleAgentRuntime:
    model: BaseChatModel
    bound_model: Any
    all_tools: list[BaseTool]
    ctx: TurnToolContext
    tools_by_name: dict[str, BaseTool]
    on_trace: Callable[[dict[str, Any]], Awaitable[None] | None] | None
    session: AsyncSession | None
    pre_reserved_calls: int = 0
    max_rounds: int = 10
    llm_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    tool_step_counter: int = 0
    plan_round: int = 0
    final_answer: GroundedAgentAnswer | None = None
    citation_retry_used: bool = False
    tool_choice_relaxed: bool = False
    has_ephemeral_attachments: bool = False

    async def emit_trace(self, step: dict[str, Any]) -> None:
        if self.on_trace is None:
            return
        res = self.on_trace(dict(step))
        if inspect.isawaitable(res):
            await res


async def _run_agent_step(messages: list[BaseMessage], rt: _SimpleAgentRuntime) -> tuple[AIMessage, bool]:
    rt.plan_round += 1
    plan_id = f"tr-plan-{rt.plan_round}"
    await rt.emit_trace(
        {
            "id": plan_id,
            "kind": "reasoning",
            "status": "running",
            "title": "Deciding next step",
            "description": rt.ctx.model or None,
        }
    )

    # First call may already be covered by caller's `check_and_consume_quota`; meter subsequent calls directly.
    meter_session = rt.session if rt.llm_calls >= rt.pre_reserved_calls else None
    # Every round costs at least one tool call, but invalid/unknown calls and LIMIT_REACHED replies do not
    # consume tool caps, so a looping model is bounded by rounds: past the budget, answer without tools.
    budget_exhausted = rt.plan_round > rt.max_rounds
    t0 = time.monotonic()
    if budget_exhausted:
        ai_msg = await ainvoke_metered(
            rt.model,
            [*messages, HumanMessage(content=_TOOL_BUDGET_EXHAUSTED_PROMPT)],
            session=meter_session,
        )
        ai_msg = AIMessage(content=message_text(ai_msg), usage_metadata=getattr(ai_msg, "usage_metadata", None))
    else:
        try:
            ai_msg = await ainvoke_metered(rt.bound_model, list(messages), session=meter_session)
        except Exception as exc:
            # Some BYOK providers reject a forced tool choice; fall back to `auto` once and keep going
            # (the plain-text gate still covers models that then answer without submit_answer).
            if "tool_choice" not in str(exc).lower() or rt.tool_choice_relaxed:
                raise
            rt.tool_choice_relaxed = True
            rt.bound_model = rt.model.bind_tools(rt.all_tools)
            ai_msg = await ainvoke_metered(rt.bound_model, list(messages), session=meter_session)
    elapsed_ms = int((time.monotonic() - t0) * 1000)

    rt.llm_calls += 1
    in_tok, out_tok = extract_message_usage_tokens(ai_msg)
    rt.input_tokens += in_tok
    rt.output_tokens += out_tok

    all_calls = extract_all_tool_calls(ai_msg)
    non_submit_names = [c["name"] for c in all_calls if c["name"] != SUBMIT_ANSWER_TOOL]
    done_title = (
        f"Selected tools: {', '.join(non_submit_names[:4])}"
        if non_submit_names
        else "Drafted answer"
    )
    await rt.emit_trace(
        {
            "id": plan_id,
            "kind": "reasoning",
            "title": done_title,
            "description": f"{elapsed_ms} ms",
        }
    )
    return ai_msg, budget_exhausted


async def _run_tools_step(
    ai_msg: AIMessage, rt: _SimpleAgentRuntime
) -> tuple[list[ToolMessage], GroundedAgentAnswer | None]:
    all_calls = extract_all_tool_calls(ai_msg)

    def next_step() -> int:
        rt.tool_step_counter += 1
        return rt.tool_step_counter

    tool_messages, terminal_calls = await execute_tool_calls(
        all_calls,
        tools_by_name=rt.tools_by_name,
        emit_trace=rt.emit_trace,
        step_counter=next_step,
        terminal_tools={SUBMIT_ANSWER_TOOL},
    )
    # Any non-submit call or any error (coercion, unknown tool, failed tool) needs another agent step.
    had_non_submit_or_error = any(c["name"] != SUBMIT_ANSWER_TOOL for c in all_calls) or any(
        m.status == "error" for m in tool_messages
    )

    submitted: GroundedAgentAnswer | None = None
    for call_id, _t_name, submit_args in terminal_calls:
        try:
            validated = _SubmitAnswerArgs.model_validate(submit_args)
            submitted = GroundedAgentAnswer(
                answer=validated.answer,
                cited_chunk_ids=list(validated.cited_chunk_ids),
                cited_node_uuids=list(validated.cited_node_uuids),
                cited_urls=list(validated.cited_urls),
                uses_project_facts=bool(validated.uses_project_facts),
            )
            tool_messages.append(
                ToolMessage(content="ANSWER_RECORDED", tool_call_id=call_id, name=SUBMIT_ANSWER_TOOL)
            )
        except ValidationError as exc:
            had_non_submit_or_error = True
            tool_messages.append(
                ToolMessage(
                    content=f"TOOL_ERROR: invalid submit_answer arguments: {exc}",
                    tool_call_id=call_id,
                    name=SUBMIT_ANSWER_TOOL,
                    status="error",
                )
            )

    # Only forward submitted_answer to gate if no other tool calls or validation errors need another agent step.
    effective_submitted = submitted if (submitted is not None and not had_non_submit_or_error) else None
    return tool_messages, effective_submitted


async def _run_gate_step(
    messages: list[BaseMessage],
    candidate: GroundedAgentAnswer | None,
    citation_retry: bool,
    rt: _SimpleAgentRuntime,
) -> tuple[HumanMessage | None, bool]:
    if candidate is None:
        ai_msg = next((m for m in reversed(messages) if isinstance(m, AIMessage)), None)
        raw_text = message_text(ai_msg) if ai_msg is not None else ""
        candidate = parse_answer_with_citations(raw_text)
        if not has_citation_block(raw_text) and not citation_retry:
            rt.citation_retry_used = True
            await rt.emit_trace(
                {
                    "id": "tr-citation-gate",
                    "kind": "reasoning",
                    "title": "Requesting a structured answer",
                    "description": "Reply had no citation data; asking the model to submit it",
                }
            )
            return HumanMessage(content=_SUBMIT_REQUIRED_PROMPT), True

    has_verified_citation = any(cid in rt.ctx.shown_chunks for cid in candidate.cited_chunk_ids) or any(
        nid in rt.ctx.shown_nodes for nid in candidate.cited_node_uuids
    )
    if (
        candidate.uses_project_facts
        and not has_verified_citation
        and not rt.has_ephemeral_attachments
        and not citation_retry
    ):
        rt.citation_retry_used = True
        await rt.emit_trace(
            {
                "id": "tr-citation-gate",
                "kind": "reasoning",
                "title": "Requiring project citations before answering",
                "description": "Project-specific claim had no retrieved citations; prompting retrieval",
            }
        )
        return HumanMessage(content=_CITATION_REQUIRED_PROMPT), True

    rt.final_answer = candidate
    return None, citation_retry


async def run_simple_agent(
    *,
    model: BaseChatModel,
    ctx: TurnToolContext,
    system_prompt: str,
    history: list[BaseMessage],
    query: str,
    on_trace: Callable[[dict[str, Any]], Awaitable[None] | None] | None,
    session: AsyncSession | None,
    pre_reserved_calls: int = 0,
    extra_tools: list[BaseTool] | None = None,
    image_data_urls: list[str] | None = None,
    has_ephemeral_attachments: bool = False,
) -> SimpleAgentResult:
    """Execute one chat turn with structured submit_answer and a citation gate."""
    turn_tools = build_turn_tools(ctx) if extra_tools is None else list(extra_tools)
    all_tools: list[BaseTool] = [*turn_tools, _SUBMIT_TOOL_INSTANCE]
    # Force a tool call every step so the model always finishes through `submit_answer` (structured
    # citations and `uses_project_facts`) instead of free text; avoids a resubmit round-trip.
    bound_model = model.bind_tools(all_tools, tool_choice="any")

    rt = _SimpleAgentRuntime(
        model=model,
        bound_model=bound_model,
        all_tools=all_tools,
        ctx=ctx,
        tools_by_name={t.name: t for t in turn_tools},
        on_trace=on_trace,
        session=session,
        pre_reserved_calls=pre_reserved_calls,
        has_ephemeral_attachments=has_ephemeral_attachments,
    )

    valid_images = [u for u in (image_data_urls or []) if isinstance(u, str) and u.startswith("data:image/")]
    if valid_images:
        human_content: str | list[str | dict[str, Any]] = [
            {"type": "text", "text": query},
            *({"type": "image_url", "image_url": {"url": url}} for url in valid_images),
        ]
    else:
        human_content = query

    messages: list[BaseMessage] = [
        SystemMessage(content=system_prompt),
        *history,
        HumanMessage(content=human_content),
    ]
    max_calls = int(ctx.max_tool_calls if ctx.max_tool_calls is not None else settings.agent_max_tool_calls_per_turn)
    rt.max_rounds = max_calls + 2
    citation_retry = False

    for _ in range(rt.max_rounds + 3):
        ai_msg, budget_exhausted = await _run_agent_step(messages, rt)
        messages.append(ai_msg)
        if budget_exhausted:
            citation_retry = True

        submitted: GroundedAgentAnswer | None = None
        if extract_all_tool_calls(ai_msg):
            tool_messages, submitted = await _run_tools_step(ai_msg, rt)
            messages.extend(tool_messages)
            if submitted is None:
                continue

        retry_msg, citation_retry = await _run_gate_step(messages, submitted, citation_retry, rt)
        if rt.final_answer is not None:
            break
        if retry_msg is not None:
            messages.append(retry_msg)
    else:
        logger.warning("Simple agent hit round limit after %d LLM calls", rt.llm_calls)
        if rt.final_answer is None:
            rt.final_answer = GroundedAgentAnswer(answer=_LOOP_FALLBACK_ANSWER)

    final_ans = rt.final_answer or GroundedAgentAnswer(answer="")
    return SimpleAgentResult(
        answer=final_ans,
        llm_calls=rt.llm_calls,
        input_tokens=rt.input_tokens,
        output_tokens=rt.output_tokens,
        citation_retry_used=rt.citation_retry_used,
    )
