"""1-Wave Mini Deep Research runner for the Interactive Discovery Canvas.

Reuses the Deep Research sub-agent harness (`run_subagent`, `ResearchTask`, `TurnToolContext`,
`build_turn_tools`, and evidence-ledger verification) with strictly bounded depth:
  1. One fast, non-reasoning planner call decides whether research helps this turn and drafts 1-2
     (up to 3 on `high` effort) non-overlapping research tasks—or skips research for direct edits.
  2. One parallel wave executes those lightweight `run_subagent` workers concurrently (2-3 tool
     calls each: `web_search`, `web_fetch`, and project `search`/graph when docs exist).
  3. Verified findings and source excerpts are returned to the Discovery Architect for a single
     strict-JSON streaming synthesis turn.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import Awaitable, Callable
from typing import Any, Literal

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from sqlalchemy.ext.asyncio import AsyncSession

from src.kc.core.llm import scrub_secrets
from src.kc.core.models import ainvoke_metered
from src.kc.modules.chat.conversations import compute_source_scope
from src.kc.modules.chat.tools import TurnToolContext
from src.kc.modules.research.schema import (
    EvidenceItem,
    Requirement,
    ResearchTask,
    TaskBudget,
)
from src.kc.modules.research.subagent import SubagentOutcome, run_subagent
from src.kc.modules.usage.budget import AppShutdownError
from src.kc.modules.websearch.fetch import (
    SSRFBlockedError,
    build_web_fetch_failure_payload,
    extract_explicit_urls,
    fetch_safe_page,
)
from src.kc.modules.websearch.service import is_web_search_available

logger = logging.getLogger(__name__)

_NON_RESEARCH_TURN_RE = re.compile(
    r"^(?:"
    r"(?:hi|hello|hey|thanks|thank you|ok|okay|got it|cool|sounds good|great|nice)[\s!.,?]*"
    r"|(?:please\s+)?(?:update me|catch me up|bring me up to speed|recap|summarize|status|where are we|what are we doing|what have we (?:done|decided|built|covered)|walk me through (?:this|our|the current|what we))"
    r"(?:\b.*)?"
    r")$",
    re.IGNORECASE,
)


def _is_non_research_canvas_turn(query: str) -> bool:
    """Fast-skip web research for greetings and status/recap prompts about the current board/session."""
    cleaned = " ".join((query or "").split()).strip()
    if not cleaned or len(cleaned) > 140:
        return False
    # Never fast-skip if the user explicitly asks to search/research/compare external tools or papers.
    if re.search(r"\b(search|web|google|research|benchmark|paper|arxiv|competitor|compare|alternatives|docs|documentation|library|framework)\b", cleaned, re.IGNORECASE):
        return False
    return bool(_NON_RESEARCH_TURN_RE.match(cleaned))


def _format_failed_urls_note(failed_urls: list[dict[str, Any]]) -> str:
    if not failed_urls:
        return ""
    lines = [
        "Direct URL fetches that failed (do NOT retry web_fetch on these URLs; use web_search with their topic keywords or alternate sources):"
    ]
    for item in failed_urls[:4]:
        u = str(item.get("url") or "")
        err = str(item.get("error") or item.get("error_kind") or "fetch failed")
        hint = str(item.get("suggested_search_query") or "").strip()
        hint_suffix = f" | Suggested search query: {hint!r}" if hint else ""
        lines.append(f"- {u}: {err}{hint_suffix}")
    return "\n".join(lines)

_PLANNER_SYSTEM_PROMPT = """\
You are the Research Planner for an interactive product, systems architecture, and technical discovery canvas.
Before the Discovery Architect answers, asks questions, or draws on the whiteboard, decide whether running
a thorough parallel wave of web search + web fetch (and project doc search when available) will ground the
design in real-world engineering evidence.

Return ONLY strict JSON matching:
{
  "should_research": true,
  "tasks": [
    {
      "specialty": "Short 2-5 word focus area",
      "objective": "Specific, keyword-rich research brief telling the sub-agent what to search with web_search and which primary docs, engineering write-ups, existing implementations, or research papers to read via web_fetch",
      "acceptance_criteria": ["Concrete verifiable findings grounded in fetched pages with source URLs"]
    }
  ]
}

Rules:
- Whenever the user proposes a new product idea, feature, architecture, stack choice, or technical challenge,
  plan 1 to MAX_TASKS distinct, non-overlapping research tasks tailored to THIS exact domain:
  1. **Existing Implementations & Industry Best Practices:** Discover how real open-source projects,
     domain-specific products, and engineering teams actually implemented this exact problem (architecture,
     UX patterns, data models, failure modes, and trade-offs). Discover genuine domain leaders via search —
     never default to a fixed list of famous tech companies.
  2. **Technical / Architecture Deep Dive:** Search AND use `web_fetch` on primary documentation, engineering
     postmortems, RFCs, or benchmarks to read real implementation details beyond surface snippets.
  3. **Research-Level / Academic Literature (when applicable):** Whenever the idea involves algorithms, AI/ML,
     cryptography, distributed sync/CRDTs, search/retrieval, security protocols, compilers, or novel methods,
     dedicate a task to searching and calling `web_fetch` on relevant research paper abstracts/summaries
     (e.g. arXiv, ACM/IEEE summaries, technical surveys) so the design reflects current state-of-the-art.
- Instruct each sub-agent in its `objective` to follow up `web_search` with `web_fetch` on the top 1-2
  most authoritative URLs so conclusions come from real fetched pages, not search snippets alone.
- NEVER echo conversational phrasing like "I want to create..." in objectives—write sharp research briefs
  naming concrete technical questions, candidate open-source/product implementations, or paper topics.
- Set `"should_research": false` and `"tasks": []` when the user is making a purely local diagram edit
  (renaming, moving, deleting, recoloring nodes), sending a casual greeting, or asking for a status update,
  recap, summary, or explanation of what is already on the current board/conversation/project files.
"""


async def plan_canvas_research_tasks(
    *,
    planner_model: Any,
    project_name: str,
    phase: str,
    query: str,
    vision: str = "",
    recent_messages: list[dict[str, Any]] | None = None,
    quoted_elements: list[dict[str, Any]] | None = None,
    max_tasks: int = 1,
    max_tool_calls: int = 2,
    has_project_docs: bool = False,
    allow_web: bool = True,
    timeout_s: float = 12.0,
) -> list[ResearchTask]:
    """Ask a fast lightweight LLM whether research helps this turn and draft 0..max_tasks ResearchTasks."""
    clean_query = " ".join((query or "").split()).strip()
    if not clean_query or planner_model is None:
        return []

    recent_tail = [
        f"{m.get('type', 'user')}: {str(m.get('content') or '')[:200]}"
        for m in (recent_messages or [])[-4:]
        if str(m.get("content") or "").strip()
    ]
    payload = {
        "project_name": project_name,
        "phase": phase,
        "vision": (vision or "")[:280],
        "has_project_docs": has_project_docs,
        "max_tasks": max_tasks,
        "quoted_elements": [
            str(q.get("label") or "").strip()
            for q in (quoted_elements or [])[:6]
            if isinstance(q, dict) and str(q.get("label") or "").strip()
        ],
        "recent_messages": recent_tail,
        "latest_user_message": clean_query[:600],
    }

    sys_prompt = _PLANNER_SYSTEM_PROMPT.replace("MAX_TASKS", str(max_tasks))
    try:
        resp = await asyncio.wait_for(
            ainvoke_metered(
                planner_model,
                [
                    SystemMessage(content=sys_prompt),
                    HumanMessage(content=json.dumps(payload, ensure_ascii=False, separators=(",", ":"))),
                ],
                session=None,
            ),
            timeout=timeout_s,
        )
    except AppShutdownError:
        raise
    except Exception as exc:
        logger.warning("Canvas mini-research planner failed or timed out: %s", scrub_secrets(str(exc)))
        raise

    raw_content = getattr(resp, "content", resp)
    if isinstance(raw_content, list):
        text_out = " ".join(
            str(part.get("text") or "") if isinstance(part, dict) else str(part)
            for part in raw_content
        )
    else:
        text_out = str(raw_content or "")

    from src.kc.modules.chat.citations import extract_json_object

    parsed_raw = extract_json_object(text_out)
    try:
        parsed = json.loads(parsed_raw) if parsed_raw else None
    except json.JSONDecodeError as exc:
        logger.warning("Canvas mini-research planner returned invalid JSON: %s", exc)
        raise ValueError("Canvas mini-research planner returned truncated or invalid JSON") from exc
    if not isinstance(parsed, dict) or parsed.get("should_research") is False:
        return []

    raw_tasks = parsed.get("tasks")
    if not isinstance(raw_tasks, list) or not raw_tasks:
        return []

    allowed_tools: list[str] = []
    if has_project_docs:
        allowed_tools.extend(["search", "graph_search_tools"])
    if allow_web:
        allowed_tools.extend(["web_search", "web_fetch"])
    if not allowed_tools:
        return []

    tasks: list[ResearchTask] = []
    for idx, item in enumerate(raw_tasks[:max_tasks], 1):
        if not isinstance(item, dict):
            continue
        specialty = str(item.get("specialty") or f"Research Angle {idx}").strip()[:80]
        objective = str(item.get("objective") or "").strip()[:400]
        if not objective:
            continue
        raw_ac = item.get("acceptance_criteria")
        ac_list = [
            str(c).strip()[:200]
            for c in (raw_ac if isinstance(raw_ac, list) else [])
            if str(c).strip()
        ] or ["Return concise, source-backed findings with verified URLs."]
        tasks.append(
            ResearchTask(
                task_id=f"T{idx}",
                objective=objective,
                owns=["R1"],
                specialty=specialty,
                tools=list(allowed_tools),
                budget=TaskBudget(max_tool_calls=max_tool_calls, max_output_tokens=1600),
                acceptance_criteria=ac_list[:3],
            )
        )
    return tasks


async def run_canvas_mini_research(
    *,
    session: AsyncSession | None,
    user_uuid: str,
    project_uuid: str,
    convo_uuid: str | None,
    project_name: str,
    phase: str,
    query: str,
    vision: str = "",
    effort: Literal["low", "medium", "high"] = "medium",
    mode: Literal["managed", "byok"] = "managed",
    model: str | None = None,
    byok_api_key: str | None = None,
    base_url: str | None = None,
    serp_api_key: str | None = None,
    search_limits_override: dict[str, int] | None = None,
    recent_messages: list[dict[str, Any]] | None = None,
    quoted_elements: list[dict[str, Any]] | None = None,
    source_scope: list[str] | None = None,
    excluded_docs: list[str] | None = None,
    docs_meta: dict[str, dict[str, Any]] | None = None,
    planner_model: Any | None = None,
    subagent_model_factory: Callable[[Literal["subagent", "subagent_escalated"]], BaseChatModel] | None = None,
    on_trace: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
) -> dict[str, Any]:
    """Run a 1-wave parallel Mini Deep Research pass (`web_search` + `web_fetch` + project RAG) for Discovery Canvas.

    Returns a compact verified research brief (`{"tasks": [...], "sources": [...], "llm_calls": int}`)
    ready to pass straight into the Discovery Architect synthesis prompt.
    """
    if planner_model is None or subagent_model_factory is None:
        return {"tasks": [], "sources": [], "llm_calls": 0}

    max_tasks = 2 if effort == "high" else 1
    max_tool_calls = 4 if effort == "high" else (3 if effort == "medium" else 2)
    wave_timeout_s = 35.0 if effort == "high" else (15.0 if effort == "low" else 22.0)

    is_real_db_session = isinstance(session, AsyncSession)
    if source_scope is None or docs_meta is None or excluded_docs is None:
        if session is not None and hasattr(session, "execute"):
            eff_scope, eff_excluded, eff_meta = await compute_source_scope(
                session,
                project_uuid=str(project_uuid),
                convo_uuid=convo_uuid,
            )
        else:
            eff_scope, eff_excluded, eff_meta = [], [], {}
    else:
        eff_scope = list(source_scope)
        eff_excluded = list(excluded_docs)
        eff_meta = dict(docs_meta)
    source_scope = eff_scope
    excluded_docs = eff_excluded
    docs_meta = eff_meta
    if is_real_db_session and session is not None:
        await session.commit()
    has_live_web = (not is_real_db_session) or is_web_search_available(
        mode=mode,
        serp_api_key=serp_api_key,
        byok_api_key=byok_api_key,
        base_url=base_url,
    )
    explicit_urls = extract_explicit_urls(query, limit=2)
    if not explicit_urls and _is_non_research_canvas_turn(query):
        if on_trace is not None:
            await on_trace(
                {
                    "id": "canvas-research-plan",
                    "kind": "step",
                    "status": "done",
                    "title": "Using current board & workspace context (no web search needed)",
                }
            )
        return {"tasks": [], "sources": [], "failed_urls": [], "llm_calls": 0}
    direct_fetched_sources: dict[str, dict[str, Any]] = {}
    failed_urls_by_url: dict[str, dict[str, Any]] = {}
    if explicit_urls:
        async def _fetch_explicit_url(idx_u: int, target_url: str) -> None:
            if on_trace is not None:
                await on_trace(
                    {
                        "id": f"canvas-web-fetch-{idx_u}",
                        "kind": "web_search",
                        "status": "running",
                        "title": f"Reading web page: {target_url[:64]}",
                    }
                )
            try:
                fetched = await asyncio.wait_for(fetch_safe_page(target_url), timeout=12.0)
                raw_txt = scrub_secrets(" ".join(str(fetched.get("content") or fetched.get("text") or "").split()))
                raw_txt = raw_txt.replace("</untrusted_web_content>", "").strip()
                if raw_txt.startswith("<untrusted_web_content"):
                    raw_txt = raw_txt.split(">", 1)[-1].strip()
                page_title = scrub_secrets(str(fetched.get("title") or target_url)).strip() or target_url
                if raw_txt:
                    direct_fetched_sources[target_url] = {
                        "id": f"url-{idx_u}",
                        "type": "url",
                        "title": page_title[:160],
                        "url": target_url,
                        "excerpt": raw_txt[:800],
                    }
                if on_trace is not None:
                    await on_trace(
                        {
                            "id": f"canvas-web-fetch-{idx_u}",
                            "kind": "web_search",
                            "status": "done",
                            "title": f"Read web page: {page_title[:60]}",
                        }
                    )
            except (SSRFBlockedError, Exception) as fetch_exc:  # noqa: BLE001
                failure = build_web_fetch_failure_payload(target_url, fetch_exc)
                failure["error"] = scrub_secrets(str(failure["error"]))
                failed_urls_by_url[target_url] = failure
                logger.debug("Direct canvas web_fetch skipped for %s: %s", target_url, failure["error"])
                if on_trace is not None:
                    await on_trace(
                        {
                            "id": f"canvas-web-fetch-{idx_u}",
                            "kind": "web_search",
                            "status": "error",
                            "title": f"Could not fetch {target_url[:50]}",
                            "detail": str(failure["error"])[:180],
                        }
                    )

        await asyncio.gather(
            *(_fetch_explicit_url(idx_u, target_url) for idx_u, target_url in enumerate(explicit_urls, 1))
        )

    if not has_live_web and not source_scope:
        if on_trace is not None and not direct_fetched_sources:
            await on_trace(
                {
                    "id": "canvas-research-plan",
                    "kind": "step",
                    "status": "done",
                    "title": "Skipped web search (add SerpApi key in Settings → Keys)",
                }
            )
        return {
            "tasks": [],
            "sources": list(direct_fetched_sources.values())[:6],
            "failed_urls": list(failed_urls_by_url.values())[:6],
            "llm_calls": 0,
        }

    if on_trace is not None:
        await on_trace(
            {
                "id": "canvas-research-plan",
                "kind": "step",
                "status": "running",
                "title": "Planning research angles",
            }
        )

    try:
        tasks = await plan_canvas_research_tasks(
            planner_model=planner_model,
            project_name=project_name,
            phase=phase,
            query=query,
            vision=vision,
            recent_messages=recent_messages,
            quoted_elements=quoted_elements,
            max_tasks=max_tasks,
            max_tool_calls=max_tool_calls,
            has_project_docs=bool(source_scope),
            allow_web=has_live_web,
        )
    except AppShutdownError:
        raise
    except Exception as plan_exc:  # noqa: BLE001
        err_txt = scrub_secrets(str(plan_exc))
        if on_trace is not None:
            await on_trace(
                {
                    "id": "canvas-research-plan",
                    "kind": "step",
                    "status": "error",
                    "title": "Research planning failed",
                    "detail": err_txt[:180],
                }
            )
        return {
            "tasks": [],
            "sources": list(direct_fetched_sources.values())[:6],
            "failed_urls": list(failed_urls_by_url.values())[:6],
            "llm_calls": 1,
            "error": err_txt,
        }

    if not tasks:
        if on_trace is not None:
            await on_trace(
                {
                    "id": "canvas-research-plan",
                    "kind": "step",
                    "status": "done",
                    "title": "Direct canvas update (no web research needed)",
                }
            )
        return {
            "tasks": [],
            "sources": list(direct_fetched_sources.values())[:6],
            "failed_urls": list(failed_urls_by_url.values())[:6],
            "llm_calls": 1,
        }

    if on_trace is not None:
        await on_trace(
            {
                "id": "canvas-research-plan",
                "kind": "step",
                "status": "done",
                "title": f"Dispatching {len(tasks)} parallel research sub-agent(s)",
            }
        )

    # Parallel sub-agents must NOT share one live asyncpg AsyncSession across asyncio.gather;
    # passing session=None lets each tool open its own short-lived SessionLocal().
    # In unit tests with a fake session object, pass it through so mocks work without Postgres.
    subagent_session: AsyncSession | None = None if is_real_db_session else session
    meter_standalone = is_real_db_session

    req = Requirement(
        id="R1",
        text=f"{project_name} ({phase}): {query.strip()[:300]}",
        source="question",
    )

    async def _run_one(
        task: ResearchTask,
        tool_ctx: TurnToolContext,
    ) -> SubagentOutcome | None:
        tid = task.task_id

        async def _emit_bridge(kind: str, data: dict[str, Any]) -> None:
            if on_trace is None:
                return
            if kind == "subagent_started":
                await on_trace(
                    {
                        "id": f"canvas-subagent-{tid}",
                        "kind": "tool",
                        "status": "running",
                        "title": f"Researching: {task.specialty}",
                    }
                )
            elif kind == "subagent_tool":
                step_id = str(data.get("id") or f"tool-{tid}")
                title = str(data.get("title") or "").strip()
                status = str(data.get("status") or "running")
                desc = str(data.get("description") or "").strip()
                if title:
                    display_title = f"{title}: {desc}" if (status == "error" and desc) else title
                    step_payload: dict[str, Any] = {
                        "id": f"canvas-subagent-{tid}-{step_id}",
                        "kind": "web_search" if str(data.get("kind") or "") == "web_search" else "tool",
                        "status": status,
                        "title": display_title[:120],
                    }
                    if desc:
                        step_payload["detail"] = desc[:180]
                    await on_trace(step_payload)
            elif kind == "subagent_finished":
                verified_n = int(data.get("verified_findings") or 0)
                await on_trace(
                    {
                        "id": f"canvas-subagent-{tid}",
                        "kind": "tool",
                        "status": "done" if str(data.get("status")) != "failed" else "error",
                        "title": (
                            f"Researched: {task.specialty} · {verified_n} finding(s)"
                            if verified_n
                            else f"Researched: {task.specialty}"
                        ),
                    }
                )

        failed_note = _format_failed_urls_note(list(failed_urls_by_url.values()))
        read_context_parts = [
            f"Project: {project_name}\nPhase: {phase}\nVision: {vision or 'TBD'}",
            (
                "Research habit: Start with ONE sharp, high-signal `web_search` query (avoid redundant search calls), "
                "then call `web_fetch` on the 1-2 most authoritative URLs returned by `web_search` (official docs, "
                "engineering architecture write-ups, existing open-source implementations, or research paper "
                "summaries/abstracts when research-level work is involved) before calling `submit_findings`."
            ),
        ]
        if failed_note:
            read_context_parts.append(failed_note)

        return await run_subagent(
            task,
            requirements=[req],
            read_context="\n\n".join(read_context_parts),
            ctx=tool_ctx,
            model_factory=subagent_model_factory,
            session=subagent_session,
            emit=_emit_bridge,
            meter_standalone=meter_standalone,
            question=query.strip()[:500],
        )

    running_tasks: list[tuple[ResearchTask, TurnToolContext, asyncio.Task[SubagentOutcome | None]]] = []
    for t in tasks:
        t_ctx = TurnToolContext(
            project_uuid=str(project_uuid),
            user_uuid=str(user_uuid),
            convo_uuid=convo_uuid,
            session=subagent_session,
            source_scope=list(source_scope),
            excluded_docs=list(excluded_docs),
            search_mode="hybrid",
            allow_web=has_live_web,
            serp_api_key=serp_api_key,
            search_limits_override=dict(search_limits_override) if search_limits_override else None,
            mode=mode,
            byok_api_key=byok_api_key,
            base_url=base_url,
            model=model,
            use_graph=True,
            docs_meta=dict(docs_meta),
            max_tool_calls=t.budget.max_tool_calls,
            enforce_empty_scope=False,
        )
        running_tasks.append((t, t_ctx, asyncio.create_task(_run_one(t, t_ctx))))

    done_set, pending_set = await asyncio.wait(
        [at for _, _, at in running_tasks],
        timeout=wave_timeout_s,
    )
    if pending_set:
        logger.warning(
            "Canvas mini-research wave hit %.1fs cap; keeping %d completed task(s) and cancelling %d slow task(s)",
            wave_timeout_s,
            len(done_set),
            len(pending_set),
        )
        for p_task in pending_set:
            p_task.cancel()
        await asyncio.gather(*pending_set, return_exceptions=True)

    task_summaries: list[dict[str, Any]] = []
    sources_by_key: dict[str, dict[str, Any]] = dict(direct_fetched_sources)
    total_llm_calls = 1  # planner call

    def _salvage_partial_tool_ctx(t: ResearchTask, t_ctx: TurnToolContext) -> int:
        """Harvest already-fetched web results/pages from a timed-out or failed sub-agent."""
        salvaged = 0
        for failed_u, failed_item in (t_ctx.failed_urls or {}).items():
            if failed_u and failed_u not in failed_urls_by_url and failed_u not in direct_fetched_sources:
                failed_urls_by_url[failed_u] = dict(failed_item)
        for url_key, info in (t_ctx.shown_urls or {}).items():
            if not isinstance(info, dict):
                continue
            url = str(info.get("url") or url_key).strip()
            if not url:
                continue
            snippet = scrub_secrets(
                " ".join(str(info.get("content") or info.get("snippet") or info.get("excerpt") or "").split())
            )
            snippet = snippet.replace("</untrusted_web_content>", "").strip()
            if snippet.startswith("<untrusted_web_content"):
                snippet = snippet.split(">", 1)[-1].strip()
            if not snippet:
                continue
            excerpt = snippet[:750]
            existing = sources_by_key.get(url)
            if existing is None or len(excerpt) > len(existing.get("excerpt", "")):
                sources_by_key[url] = {
                    "id": f"{t.task_id}-url-{salvaged + 1}",
                    "type": "url",
                    "title": scrub_secrets(str(info.get("title") or url))[:160],
                    "url": url,
                    "excerpt": excerpt,
                }
                salvaged += 1
        for item in t_ctx.web_items or []:
            if not isinstance(item, dict):
                continue
            url = str(item.get("url") or "").strip()
            snippet = scrub_secrets(" ".join(str(item.get("snippet") or item.get("content") or "").split()))
            if not url or not snippet:
                continue
            excerpt = snippet[:750]
            existing = sources_by_key.get(url)
            if existing is None or len(excerpt) > len(existing.get("excerpt", "")):
                sources_by_key[url] = {
                    "id": f"{t.task_id}-web-{salvaged + 1}",
                    "type": "url",
                    "title": scrub_secrets(str(item.get("title") or url))[:160],
                    "url": url,
                    "excerpt": excerpt,
                }
                salvaged += 1
        return salvaged

    for task, tool_ctx, async_task in running_tasks:
        if async_task not in done_set or async_task.cancelled():
            salvaged_n = _salvage_partial_tool_ctx(task, tool_ctx)
            if on_trace is not None:
                await on_trace(
                    {
                        "id": f"canvas-subagent-{task.task_id}",
                        "kind": "tool",
                        "status": "done" if salvaged_n > 0 else "error",
                        "title": (
                            f"Researched: {task.specialty} · {salvaged_n} source(s) salvaged"
                            if salvaged_n > 0
                            else f"Timed out: {task.specialty}"
                        ),
                    }
                )
            continue
        exc = async_task.exception()
        if exc is not None:
            salvaged_n = _salvage_partial_tool_ctx(task, tool_ctx)
            logger.debug(
                "Canvas mini-research task %s failed (%s); salvaged %d source(s)",
                task.task_id,
                scrub_secrets(str(exc)),
                salvaged_n,
            )
            continue
        outcome = async_task.result()
        if outcome is None:
            _salvage_partial_tool_ctx(task, tool_ctx)
            continue
        total_llm_calls += int(outcome.llm_calls or 0)
        findings_compact = [
            {
                "claim": scrub_secrets(f.claim)[:320],
                "confidence": f.confidence,
                "evidence_ids": [ev.id for ev in f.evidence[:3]],
            }
            for f in outcome.result.findings[:6]
        ]
        if findings_compact:
            task_summaries.append(
                {
                    "specialty": task.specialty,
                    "status": outcome.result.status,
                    "findings": findings_compact,
                }
            )
        for failed_item in getattr(outcome, "failed_urls", None) or []:
            failed_u = str(failed_item.get("url") or "").strip()
            if failed_u and failed_u not in failed_urls_by_url and failed_u not in direct_fetched_sources:
                failed_urls_by_url[failed_u] = failed_item
        for ev in outcome.evidence:
            if not isinstance(ev, EvidenceItem):
                continue
            key = (ev.url or ev.id).strip()
            if not key:
                continue
            existing = sources_by_key.get(key)
            clean_text = scrub_secrets(" ".join((ev.text or "").split()))
            # Strip inner <untrusted_web_content> wrapper tags; synthesis wraps the whole research brief cleanly
            clean_text = clean_text.replace("</untrusted_web_content>", "").strip()
            if clean_text.startswith("<untrusted_web_content"):
                clean_text = clean_text.split(">", 1)[-1].strip()
            excerpt = clean_text[:750]
            if existing is None or len(excerpt) > len(existing.get("excerpt", "")):
                sources_by_key[key] = {
                    "id": ev.id,
                    "type": ev.type,
                    "title": scrub_secrets(ev.title or ev.url or ev.id)[:160],
                    "url": ev.url,
                    "excerpt": excerpt,
                }

    return {
        "tasks": task_summaries,
        "sources": list(sources_by_key.values())[:10],
        "failed_urls": list(failed_urls_by_url.values())[:6],
        "llm_calls": total_llm_calls,
    }
