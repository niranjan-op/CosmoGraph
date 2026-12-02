"""LangGraph simple agent: model-decided retrieval with a structured submit_answer tool and citation gate (D029 §6)."""
from __future__ import annotations

import inspect
import json
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Annotated, Any, TypedDict

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import BaseTool, StructuredTool
from langgraph.errors import GraphRecursionError
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from src.kc.core.config import settings
from src.kc.core.llm import scrub_secrets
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
    _summarize_tool_result,
    _tool_trace_meta,
    build_turn_tools,
)
from src.kc.modules.usage.budget import AppShutdownError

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


class _SimpleAgentState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]
    citation_retry: bool
    submitted_answer: GroundedAgentAnswer | None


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

    async def emit_trace(self, step: dict[str, Any]) -> None:
        if self.on_trace is None:
            return
        res = self.on_trace(dict(step))
        if inspect.isawaitable(res):
            await res


def _get_runtime(config: RunnableConfig) -> _SimpleAgentRuntime:
    configurable = config.get("configurable") or {}
    rt = configurable.get("runtime")
    assert isinstance(rt, _SimpleAgentRuntime)
    return rt


def _extract_all_tool_calls(msg: AIMessage) -> list[dict[str, Any]]:
    """Collect both parsed `tool_calls` and recoverable `invalid_tool_calls` (e.g. JSON string args)."""
    calls: list[dict[str, Any]] = []
    for idx, tc in enumerate(getattr(msg, "tool_calls", None) or []):
        calls.append(
            {
                "id": str(tc.get("id") or f"call-{idx}"),
                "name": str(tc.get("name") or ""),
                "args": tc.get("args"),
            }
        )
    for idx, itc in enumerate(getattr(msg, "invalid_tool_calls", None) or []):
        calls.append(
            {
                "id": str(itc.get("id") or f"invalid-call-{idx}"),
                "name": str(itc.get("name") or ""),
                "args": itc.get("args"),
                "parse_error": itc.get("error"),
            }
        )
    return calls


def _coerce_tool_args(raw_args: Any) -> tuple[dict[str, Any] | None, str | None]:
    if raw_args is None:
        return {}, None
    if isinstance(raw_args, dict):
        return raw_args, None
    if isinstance(raw_args, str):
        text_in = raw_args.strip()
        if not text_in:
            return {}, None
        try:
            parsed = json.loads(text_in)
        except json.JSONDecodeError as exc:
            return None, f"invalid JSON tool arguments: {exc}"
        if not isinstance(parsed, dict):
            return None, "tool arguments JSON must be an object"
        return parsed, None
    return None, f"unsupported tool arguments type: {type(raw_args).__name__}"


async def _agent_node(state: _SimpleAgentState, config: RunnableConfig) -> dict[str, Any]:
    rt = _get_runtime(config)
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
            [*state["messages"], HumanMessage(content=_TOOL_BUDGET_EXHAUSTED_PROMPT)],
            session=meter_session,
        )
        ai_msg = AIMessage(content=message_text(ai_msg), usage_metadata=getattr(ai_msg, "usage_metadata", None))
    else:
        try:
            ai_msg = await ainvoke_metered(rt.bound_model, list(state["messages"]), session=meter_session)
        except Exception as exc:
            # Some BYOK providers reject a forced tool choice; fall back to `auto` once and keep going
            # (the plain-text gate still covers models that then answer without submit_answer).
            if "tool_choice" not in str(exc).lower() or rt.tool_choice_relaxed:
                raise
            rt.tool_choice_relaxed = True
            rt.bound_model = rt.model.bind_tools(rt.all_tools)
            ai_msg = await ainvoke_metered(rt.bound_model, list(state["messages"]), session=meter_session)
    elapsed_ms = int((time.monotonic() - t0) * 1000)

    rt.llm_calls += 1
    in_tok, out_tok = extract_message_usage_tokens(ai_msg)
    rt.input_tokens += in_tok
    rt.output_tokens += out_tok

    all_calls = _extract_all_tool_calls(ai_msg)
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
    update: dict[str, Any] = {"messages": [ai_msg], "submitted_answer": None}
    if budget_exhausted:
        update["citation_retry"] = True  # no further gate retries once the budget is spent
    return update


async def _tools_node(state: _SimpleAgentState, config: RunnableConfig) -> dict[str, Any]:
    rt = _get_runtime(config)
    last_msg = state["messages"][-1]
    assert isinstance(last_msg, AIMessage)
    all_calls = _extract_all_tool_calls(last_msg)

    tool_messages: list[ToolMessage] = []
    submitted: GroundedAgentAnswer | None = None
    had_non_submit_or_error = False

    for call in all_calls:
        call_id = call["id"]
        t_name = call["name"]
        coerced_args, coerce_err = _coerce_tool_args(call.get("args"))

        if coerce_err is not None or coerced_args is None:
            had_non_submit_or_error = True
            tool_messages.append(
                ToolMessage(
                    content=f"TOOL_ERROR: {coerce_err}",
                    tool_call_id=call_id,
                    name=t_name or "unknown",
                    status="error",
                )
            )
            continue

        if t_name == SUBMIT_ANSWER_TOOL:
            try:
                validated = _SubmitAnswerArgs.model_validate(coerced_args)
                submitted = GroundedAgentAnswer(
                    answer=validated.answer,
                    cited_chunk_ids=list(validated.cited_chunk_ids),
                    cited_node_uuids=list(validated.cited_node_uuids),
                    cited_urls=list(validated.cited_urls),
                    uses_project_facts=bool(validated.uses_project_facts),
                )
                tool_messages.append(
                    ToolMessage(
                        content="ANSWER_RECORDED",
                        tool_call_id=call_id,
                        name=SUBMIT_ANSWER_TOOL,
                    )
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
            continue

        had_non_submit_or_error = True
        tool_obj = rt.tools_by_name.get(t_name)
        if tool_obj is None:
            tool_messages.append(
                ToolMessage(
                    content=f"TOOL_ERROR: unknown tool {t_name!r}",
                    tool_call_id=call_id,
                    name=t_name or "unknown",
                    status="error",
                )
            )
            continue

        rt.tool_step_counter += 1
        step_id = f"tr-tool-{rt.tool_step_counter}"
        trace_kind, running_title, done_title, arg_hint = _tool_trace_meta(t_name, coerced_args)
        await rt.emit_trace(
            {
                "id": step_id,
                "kind": trace_kind,
                "status": "running",
                "title": running_title,
                "description": arg_hint or None,
            }
        )

        t0 = time.monotonic()
        tool_error: str | None = None
        output_text: str = ""
        parsed_result: Any = None
        try:
            raw_out = await tool_obj.ainvoke(coerced_args)
            output_text = raw_out if isinstance(raw_out, str) else json.dumps(raw_out, default=str)
            try:
                parsed_result = json.loads(output_text)
            except (ValueError, TypeError):
                parsed_result = output_text
        except AppShutdownError:
            raise
        except (ValidationError, ValueError, TypeError) as exc:
            tool_error = scrub_secrets(str(exc))
            output_text = f"TOOL_ERROR: {tool_error}"
        except Exception as exc:  # noqa: BLE001
            tool_error = scrub_secrets(str(exc))
            output_text = f"TOOL_ERROR: {tool_error}"
            logger.warning("Simple agent tool %s failed: %s", t_name, tool_error)

        elapsed_ms = int((time.monotonic() - t0) * 1000)
        res_desc, res_preview = _summarize_tool_result(t_name, coerced_args, parsed_result, elapsed_ms)
        done_step: dict[str, Any] = {
            "id": step_id,
            "kind": trace_kind,
            "title": f"{done_title} failed" if tool_error else done_title,
            "description": tool_error[:180] if tool_error else res_desc,
        }
        if tool_error:
            done_step["status"] = "error"
            done_step["output"] = tool_error
        elif res_preview:
            done_step["output"] = res_preview
        await rt.emit_trace(done_step)

        tool_messages.append(
            ToolMessage(
                content=output_text,
                tool_call_id=call_id,
                name=t_name,
                status="error" if tool_error else "success",
            )
        )

    # Only forward submitted_answer to gate if no other tool calls or validation errors need another agent step.
    effective_submitted = submitted if (submitted is not None and not had_non_submit_or_error) else None
    return {"messages": tool_messages, "submitted_answer": effective_submitted}


async def _gate_node(state: _SimpleAgentState, config: RunnableConfig) -> dict[str, Any]:
    rt = _get_runtime(config)
    candidate = state.get("submitted_answer")
    if candidate is None:
        # Plain-text fallback: inspect the latest AIMessage
        ai_msg = next((m for m in reversed(state["messages"]) if isinstance(m, AIMessage)), None)
        raw_text = message_text(ai_msg) if ai_msg is not None else ""
        candidate = parse_answer_with_citations(raw_text)
        if not has_citation_block(raw_text) and not state.get("citation_retry", False):
            # No structured trailer, so `uses_project_facts` is unknown: ask once for a proper submission.
            # Shares the single gate retry, so a plain-text greeting costs at most one extra call.
            rt.citation_retry_used = True
            await rt.emit_trace(
                {
                    "id": "tr-citation-gate",
                    "kind": "reasoning",
                    "title": "Requesting a structured answer",
                    "description": "Reply had no citation data; asking the model to submit it",
                }
            )
            return {
                "messages": [HumanMessage(content=_SUBMIT_REQUIRED_PROMPT)],
                "citation_retry": True,
                "submitted_answer": None,
            }

    has_verified_citation = any(cid in rt.ctx.shown_chunks for cid in candidate.cited_chunk_ids) or any(
        nid in rt.ctx.shown_nodes for nid in candidate.cited_node_uuids
    )
    if candidate.uses_project_facts and not has_verified_citation and not state.get("citation_retry", False):
        rt.citation_retry_used = True
        await rt.emit_trace(
            {
                "id": "tr-citation-gate",
                "kind": "reasoning",
                "title": "Requiring project citations before answering",
                "description": "Project-specific claim had no retrieved citations; prompting retrieval",
            }
        )
        return {
            "messages": [HumanMessage(content=_CITATION_REQUIRED_PROMPT)],
            "citation_retry": True,
            "submitted_answer": None,
        }

    rt.final_answer = candidate
    return {"submitted_answer": candidate}


def _route_after_agent(state: _SimpleAgentState) -> str:
    last_msg = state["messages"][-1]
    if isinstance(last_msg, AIMessage) and _extract_all_tool_calls(last_msg):
        return "tools"
    return "gate"


def _route_after_tools(state: _SimpleAgentState) -> str:
    if state.get("submitted_answer") is not None:
        return "gate"
    return "agent"


def _route_after_gate(state: _SimpleAgentState, config: RunnableConfig) -> str:
    rt = _get_runtime(config)
    if rt.final_answer is not None:
        return END
    return "agent"


def _compile_simple_agent_graph():
    builder: StateGraph[Any] = StateGraph(_SimpleAgentState)
    builder.add_node("agent", _agent_node)
    builder.add_node("tools", _tools_node)
    builder.add_node("gate", _gate_node)
    builder.add_edge(START, "agent")
    builder.add_conditional_edges("agent", _route_after_agent, {"tools": "tools", "gate": "gate"})
    builder.add_conditional_edges("tools", _route_after_tools, {"gate": "gate", "agent": "agent"})
    builder.add_conditional_edges("gate", _route_after_gate, {"agent": "agent", END: END})
    return builder.compile()


_SIMPLE_AGENT_GRAPH = _compile_simple_agent_graph()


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
) -> SimpleAgentResult:
    """Execute one chat turn through the compiled LangGraph simple agent."""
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
    )

    initial_messages: list[BaseMessage] = [
        SystemMessage(content=system_prompt),
        *history,
        HumanMessage(content=query),
    ]
    max_calls = int(ctx.max_tool_calls if ctx.max_tool_calls is not None else settings.agent_max_tool_calls_per_turn)
    rt.max_rounds = max_calls + 2
    # agent+tools per round, one final no-tools agent call, up to two gate passes, plus headroom.
    recursion_limit = 2 * (rt.max_rounds + 1) + 6

    try:
        await _SIMPLE_AGENT_GRAPH.ainvoke(
            {
                "messages": initial_messages,
                "citation_retry": False,
                "submitted_answer": None,
            },
            config={"configurable": {"runtime": rt}, "recursion_limit": recursion_limit},
        )
    except GraphRecursionError:
        logger.warning("Simple agent hit recursion limit after %d LLM calls", rt.llm_calls)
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
