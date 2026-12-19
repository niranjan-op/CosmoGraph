"""Simple chat agent: model-decided retrieval with a structured submit_answer tool and citation gate (D029 §6)."""
from __future__ import annotations

import asyncio
import inspect
import logging
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, cast

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    AIMessageChunk,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.tools import BaseTool, StructuredTool
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from src.kc.core.config import settings
from src.kc.core.llm import _get_llm_semaphore, _is_transient_llm_error, scrub_secrets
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
from src.kc.modules.usage.budget import (
    AppShutdownError,
    assert_not_shutdown_sync,
    consume_global_resource,
    usd_to_micros,
)

logger = logging.getLogger(__name__)

SUBMIT_ANSWER_TOOL = "submit_answer"

_TOOL_BUDGET_EXHAUSTED_PROMPT = (
    "[TOOL BUDGET EXHAUSTED] No more tool calls are available this turn. Answer the user now in plain text "
    "using only what you already retrieved, and say clearly what you could not find."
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


class _SubmitAnswerFieldStreamer:
    """Incrementally decodes the JSON `"answer"` string field from streamed `submit_answer` tool-call chunks."""

    _KEY_RE = re.compile(r'"answer"\s*:\s*"')

    def __init__(self, holdback: int = 32) -> None:
        self._holdback = holdback
        self._seek_buf = ""
        self._out_buf = ""
        self._state: str = "seeking"
        self._escape = False
        self._unicode_buf: str | None = None
        self.emitted_any = False

    def feed(self, fragment: str) -> str:
        if not fragment or self._state == "done":
            return ""
        if self._state == "seeking":
            self._seek_buf += fragment
            match = self._KEY_RE.search(self._seek_buf)
            if not match:
                return ""
            self._state = "reading"
            remainder = self._seek_buf[match.end() :]
            self._seek_buf = ""
            return self._decode_and_emit(remainder)
        return self._decode_and_emit(fragment)

    def _decode_and_emit(self, part: str) -> str:
        decoded: list[str] = []
        for ch in part:
            if self._unicode_buf is not None:
                self._unicode_buf += ch
                if len(self._unicode_buf) == 4:
                    try:
                        decoded.append(chr(int(self._unicode_buf, 16)))
                    except ValueError:
                        decoded.append("\\u" + self._unicode_buf)
                    self._unicode_buf = None
                continue
            if self._escape:
                self._escape = False
                if ch == "n":
                    decoded.append("\n")
                elif ch == "t":
                    decoded.append("\t")
                elif ch == "r":
                    decoded.append("\r")
                elif ch == "u":
                    self._unicode_buf = ""
                else:
                    decoded.append(ch)
                continue
            if ch == "\\":
                self._escape = True
                continue
            if ch == '"':
                self._state = "done"
                break
            decoded.append(ch)

        if decoded:
            self._out_buf += "".join(decoded)
        if self._state == "done":
            return self.flush()
        if len(self._out_buf) > self._holdback:
            safe = scrub_secrets(self._out_buf)
            emit_now = safe[: -self._holdback]
            self._out_buf = safe[-self._holdback :]
            if emit_now:
                self.emitted_any = True
            return emit_now
        return ""

    def flush(self) -> str:
        if not self._out_buf:
            return ""
        tail = scrub_secrets(self._out_buf)
        self._out_buf = ""
        if tail:
            self.emitted_any = True
        return tail


def _can_stream_chat_model(model: BaseChatModel) -> bool:
    """Enable live token streaming for ChatOpenAI and models with a custom `_astream` override."""
    if isinstance(model, ChatOpenAI):
        return True
    return type(model)._astream is not BaseChatModel._astream


async def _astream_metered_step(
    runnable: Any,
    messages: list[BaseMessage],
    *,
    session: AsyncSession | None,
    on_token: Callable[[str], Awaitable[None]],
    stream_plain_text: bool = False,
) -> tuple[AIMessage, bool]:
    """Stream one chat-model round, forwarding live `submit_answer.answer` (or plain-text) deltas."""
    assert_not_shutdown_sync()
    if session is not None:
        meter_sess = None if isinstance(session, AsyncSession) else session
        await consume_global_resource(
            meter_sess,
            kind="llm_call",
            amount=1,
            cap=settings.global_daily_llm_calls,
            cost_micros=usd_to_micros(settings.llm_min_cost_per_call_usd),
        )

    sem = _get_llm_semaphore()
    last_exc: BaseException | None = None
    for attempt in range(1, 4):
        assert_not_shutdown_sync()
        emitted_any = False
        acc: AIMessageChunk | None = None
        answer_streamer = _SubmitAnswerFieldStreamer(holdback=32)
        submit_indices: set[int] = set()
        submit_ids: set[str] = set()
        plain_holdback = ""

        try:
            async with sem:
                stream_iter = runnable.astream(messages).__aiter__()
                while True:
                    try:
                        chunk = await asyncio.wait_for(stream_iter.__anext__(), timeout=90.0)
                    except StopAsyncIteration:
                        break
                    if isinstance(chunk, AIMessageChunk):
                        acc = chunk if acc is None else cast(AIMessageChunk, acc + chunk)
                    elif isinstance(chunk, AIMessage):
                        return chunk, False

                    if stream_plain_text:
                        txt = message_text(chunk)
                        if txt:
                            plain_holdback += txt
                            if len(plain_holdback) > 32:
                                safe = scrub_secrets(plain_holdback)
                                emit_now = safe[:-32]
                                plain_holdback = safe[-32:]
                                if emit_now:
                                    emitted_any = True
                                    await on_token(emit_now)
                    else:
                        for tc_chunk in getattr(chunk, "tool_call_chunks", None) or []:
                            tc_name = str(tc_chunk.get("name") or "")
                            tc_idx = tc_chunk.get("index")
                            tc_id = str(tc_chunk.get("id") or "")
                            if tc_name == SUBMIT_ANSWER_TOOL:
                                if tc_idx is not None:
                                    submit_indices.add(int(tc_idx))
                                if tc_id:
                                    submit_ids.add(tc_id)
                            is_submit = (
                                tc_name == SUBMIT_ANSWER_TOOL
                                or (tc_idx is not None and int(tc_idx) in submit_indices)
                                or (bool(tc_id) and tc_id in submit_ids)
                            )
                            if is_submit:
                                frag = tc_chunk.get("args")
                                if isinstance(frag, str) and frag:
                                    delta = answer_streamer.feed(frag)
                                    if delta:
                                        emitted_any = True
                                        await on_token(delta)

            if stream_plain_text and plain_holdback:
                tail = scrub_secrets(plain_holdback)
                if tail:
                    emitted_any = True
                    await on_token(tail)
            else:
                tail = answer_streamer.flush()
                if tail:
                    emitted_any = True
                    await on_token(tail)

            if acc is None:
                return AIMessage(content=""), emitted_any
            ai_msg = AIMessage(
                content=acc.content,
                tool_calls=list(getattr(acc, "tool_calls", None) or []),
                invalid_tool_calls=list(getattr(acc, "invalid_tool_calls", None) or []),
                usage_metadata=getattr(acc, "usage_metadata", None),
                response_metadata=dict(getattr(acc, "response_metadata", None) or {}),
            )
            return ai_msg, emitted_any
        except AppShutdownError:
            raise
        except Exception as exc:
            last_exc = exc
            if emitted_any or attempt >= 3 or not _is_transient_llm_error(exc):
                raise
            await asyncio.sleep(0.5 * (2 ** (attempt - 1)))

    assert last_exc is not None
    raise last_exc


@dataclass
class SimpleAgentResult:
    answer: GroundedAgentAnswer
    llm_calls: int
    input_tokens: int
    output_tokens: int
    citation_retry_used: bool
    streamed_tokens: bool = False


@dataclass
class _SimpleAgentRuntime:
    model: BaseChatModel
    bound_model: Any
    all_tools: list[BaseTool]
    ctx: TurnToolContext
    tools_by_name: dict[str, BaseTool]
    on_trace: Callable[[dict[str, Any]], Awaitable[None] | None] | None
    session: AsyncSession | None
    routing_model: BaseChatModel | None = None
    bound_routing_model: Any = None
    on_token: Callable[[str], Awaitable[None] | None] | None = None
    on_token_reset: Callable[[], Awaitable[None] | None] | None = None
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
    streamed_any_tokens: bool = False

    async def emit_trace(self, step: dict[str, Any]) -> None:
        if self.on_trace is None:
            return
        res = self.on_trace(dict(step))
        if inspect.isawaitable(res):
            await res

    async def emit_token(self, delta: str) -> None:
        if self.on_token is None or not delta:
            return
        self.streamed_any_tokens = True
        res = self.on_token(delta)
        if inspect.isawaitable(res):
            await res

    async def emit_token_reset(self) -> None:
        if not self.streamed_any_tokens:
            return
        self.streamed_any_tokens = False
        if self.on_token_reset is None:
            return
        res = self.on_token_reset()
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
    # Use the lightweight low/no-reasoning routing model on round 1 when retrieval tools exist so
    # initial tool selection doesn't burn slow reasoning tokens before the first search even starts.
    use_routing_step = (
        not budget_exhausted
        and rt.plan_round == 1
        and rt.bound_routing_model is not None
        and bool(rt.tools_by_name)
    )
    active_bound: Any = (
        rt.bound_routing_model
        if (use_routing_step and rt.bound_routing_model is not None)
        else rt.bound_model
    )
    active_base = rt.routing_model if (use_routing_step and rt.routing_model is not None) else rt.model
    can_stream = rt.on_token is not None and _can_stream_chat_model(active_base)

    t0 = time.monotonic()
    if budget_exhausted:
        prompt_msgs = [*messages, HumanMessage(content=_TOOL_BUDGET_EXHAUSTED_PROMPT)]
        if can_stream:
            ai_msg, _ = await _astream_metered_step(
                rt.model,
                prompt_msgs,
                session=meter_session,
                on_token=rt.emit_token,
                stream_plain_text=True,
            )
        else:
            ai_msg = await ainvoke_metered(rt.model, prompt_msgs, session=meter_session)
        ai_msg = AIMessage(content=message_text(ai_msg), usage_metadata=getattr(ai_msg, "usage_metadata", None))
    else:
        try:
            if can_stream:
                ai_msg, _ = await _astream_metered_step(
                    active_bound,
                    list(messages),
                    session=meter_session,
                    on_token=rt.emit_token,
                    stream_plain_text=False,
                )
            else:
                ai_msg = await ainvoke_metered(active_bound, list(messages), session=meter_session)
        except Exception as exc:
            # Some BYOK providers reject a forced tool choice; fall back to `auto` once and keep going
            # (the plain-text gate still covers models that then answer without submit_answer).
            if "tool_choice" not in str(exc).lower() or rt.tool_choice_relaxed:
                raise
            rt.tool_choice_relaxed = True
            rt.bound_model = rt.model.bind_tools(rt.all_tools)
            if rt.routing_model is not None:
                rt.bound_routing_model = rt.routing_model.bind_tools(rt.all_tools)
            relaxed_bound = rt.bound_routing_model if use_routing_step and rt.bound_routing_model is not None else rt.bound_model
            if can_stream:
                ai_msg, _ = await _astream_metered_step(
                    relaxed_bound,
                    list(messages),
                    session=meter_session,
                    on_token=rt.emit_token,
                    stream_plain_text=False,
                )
            else:
                ai_msg = await ainvoke_metered(relaxed_bound, list(messages), session=meter_session)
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
        and bool(rt.ctx.source_scope)
        and not has_verified_citation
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
    routing_model: BaseChatModel | None = None,
    on_token: Callable[[str], Awaitable[None] | None] | None = None,
    on_token_reset: Callable[[], Awaitable[None] | None] | None = None,
) -> SimpleAgentResult:
    """Execute one chat turn with structured submit_answer, live token streaming, and a citation gate."""
    turn_tools = build_turn_tools(ctx) if extra_tools is None else list(extra_tools)
    all_tools: list[BaseTool] = [*turn_tools, _SUBMIT_TOOL_INSTANCE]
    # Force a tool call every step so the model always finishes through `submit_answer` (structured
    # citations and `uses_project_facts`) instead of free text; avoids a resubmit round-trip.
    bound_model = model.bind_tools(all_tools, tool_choice="any")
    bound_routing_model = (
        routing_model.bind_tools(all_tools, tool_choice="any")
        if routing_model is not None and turn_tools
        else None
    )

    rt = _SimpleAgentRuntime(
        model=model,
        bound_model=bound_model,
        all_tools=all_tools,
        ctx=ctx,
        tools_by_name={t.name: t for t in turn_tools},
        on_trace=on_trace,
        session=session,
        routing_model=routing_model,
        bound_routing_model=bound_routing_model,
        on_token=on_token,
        on_token_reset=on_token_reset,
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
                await rt.emit_token_reset()
                continue

        retry_msg, citation_retry = await _run_gate_step(messages, submitted, citation_retry, rt)
        if rt.final_answer is not None:
            break
        if retry_msg is not None:
            await rt.emit_token_reset()
            messages.append(retry_msg)
    else:
        logger.warning("Simple agent hit round limit after %d LLM calls", rt.llm_calls)
        if rt.final_answer is None:
            raise RuntimeError(
                "Agent reached its tool round limit without submitting a final answer. Please retry or narrow the question."
            )

    final_ans = rt.final_answer or GroundedAgentAnswer(answer="")
    return SimpleAgentResult(
        answer=final_ans,
        llm_calls=rt.llm_calls,
        input_tokens=rt.input_tokens,
        output_tokens=rt.output_tokens,
        citation_retry_used=rt.citation_retry_used,
        streamed_tokens=rt.streamed_any_tokens,
    )
