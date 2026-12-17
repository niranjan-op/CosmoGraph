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
from collections.abc import Awaitable, Callable
from typing import Any, Literal

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.kc.core.config import settings
from src.kc.core.llm import scrub_secrets
from src.kc.modules.chat.citations import extract_json_object
from src.kc.modules.chat.tools import TurnToolContext
from src.kc.modules.research.schema import (
    EvidenceItem,
    Requirement,
    ResearchTask,
    TaskBudget,
)
from src.kc.modules.research.subagent import SubagentOutcome, run_subagent

logger = logging.getLogger(__name__)

_PLANNER_SYSTEM_PROMPT = """\
You are the Research Planner for an interactive product & architecture discovery canvas.
Given the project state and the user's latest message, decide whether running 1 fast parallel wave
of research sub-agents will materially improve the architect's response.

Return ONLY strict JSON matching:
{
  "should_research": true,
  "tasks": [
    {
      "specialty": "Short 2-5 word focus area",
      "objective": "Specific, keyword-rich research brief telling the sub-agent what concrete apps, UX patterns, libraries, architecture trade-offs, or benchmarks to investigate",
      "acceptance_criteria": ["Concrete verifiable output expected with source URLs"]
    }
  ]
}

Rules:
- Every real-world software product is a composition of proven design choices borrowed from existing apps.
  When designing a new app, feature, UX workflow, or technical architecture, plan 1 to MAX_TASKS distinct,
  non-overlapping tasks (e.g. Task 1: real-world competitor/reference app UX patterns & feature teardowns;
  Task 2: modern web/architecture implementation patterns, libraries, sync/auth/pricing trade-offs).
- NEVER echo conversational phrasing like "I want to create..." in objectives—write sharp research briefs
  naming concrete domains, candidate reference apps, or technical decisions to investigate.
- Set `"should_research": false` and `"tasks": []` when the user is only making a simple diagram edit
  (renaming, moving, deleting, recoloring nodes), greeting, or giving a minor tweak that needs no lookup.
"""


async def _load_project_doc_scope(
    session: AsyncSession | None,
    project_uuid: str,
) -> tuple[list[str], dict[str, dict[str, Any]]]:
    """Load uploaded project document UUIDs/metadata if any exist, so sub-agents can cite project docs too."""
    if session is None:
        return [], {}
    try:
        res = await session.execute(
            text(
                """
                SELECT doc_uuid::text AS doc_uuid, filename, COALESCE(mime_type, '') AS mime_type
                FROM documents
                WHERE project_uuid = CAST(:p AS uuid)
                  AND status = 'ready'
                  AND deleted_at IS NULL
                ORDER BY created_at DESC
                LIMIT 30
                """
            ),
            {"p": str(project_uuid)},
        )
        rows = [dict(r) for r in res.mappings().all()]
    except Exception as exc:  # noqa: BLE001
        logger.debug("Canvas mini-research doc scope lookup skipped: %s", exc)
        if hasattr(session, "rollback"):
            try:
                await session.rollback()
            except Exception:  # noqa: BLE001, S110
                pass
        return [], {}

    scope: list[str] = []
    meta: dict[str, dict[str, Any]] = {}
    for row in rows:
        did = str(row.get("doc_uuid") or "").strip()
        if not did:
            continue
        scope.append(did)
        meta[did] = {
            "doc_uuid": did,
            "filename": str(row.get("filename") or did),
            "mime_type": str(row.get("mime_type") or ""),
        }
    return scope, meta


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
            planner_model.ainvoke(
                [
                    SystemMessage(content=sys_prompt),
                    HumanMessage(content=json.dumps(payload, ensure_ascii=False, separators=(",", ":"))),
                ]
            ),
            timeout=timeout_s,
        )
    except Exception as exc:  # noqa: BLE001
        logger.debug("Canvas mini-research planner failed or timed out (skipping wave): %s", exc)
        return []

    raw_content = getattr(resp, "content", resp)
    if isinstance(raw_content, list):
        text_out = " ".join(
            str(part.get("text") or "") if isinstance(part, dict) else str(part)
            for part in raw_content
        )
    else:
        text_out = str(raw_content or "")

    parsed_raw = extract_json_object(text_out)
    try:
        parsed = json.loads(parsed_raw) if parsed_raw else None
    except json.JSONDecodeError:
        parsed = None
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
    planner_model: Any | None = None,
    subagent_model_factory: Callable[[Literal["subagent", "subagent_escalated"]], BaseChatModel] | None = None,
    on_trace: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
) -> dict[str, Any]:
    """Run a 1-wave parallel Mini Deep Research pass for Discovery Canvas.

    Returns a compact verified research brief (`{"tasks": [...], "sources": [...], "llm_calls": int}`)
    ready to pass straight into the Discovery Architect synthesis prompt.
    """
    if effort == "low" or planner_model is None or subagent_model_factory is None:
        return {"tasks": [], "sources": [], "llm_calls": 0}

    max_tasks = 2 if effort == "high" else 1
    max_tool_calls = 3 if effort == "high" else 2
    wave_timeout_s = 35.0 if effort == "high" else 22.0

    source_scope, docs_meta = await _load_project_doc_scope(session, project_uuid)
    is_real_db_session = isinstance(session, AsyncSession)
    has_live_web = bool((serp_api_key or "").strip()) or (
        not is_real_db_session
    ) or bool(
        settings.google_genai_use_vertexai
        and settings.chat_model.lower().startswith("gemini")
        and (settings.vertex_api_key or settings.google_api_key or settings.gemini_api_key)
    )
    if not has_live_web and not source_scope:
        if on_trace is not None:
            await on_trace(
                {
                    "id": "canvas-research-plan",
                    "kind": "step",
                    "status": "done",
                    "title": "Skipped web research (add SerpApi key in Settings → Keys)",
                }
            )
        return {"tasks": [], "sources": [], "llm_calls": 0}

    if on_trace is not None:
        await on_trace(
            {
                "id": "canvas-research-plan",
                "kind": "step",
                "status": "running",
                "title": "Planning research angles",
            }
        )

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
        return {"tasks": [], "sources": [], "llm_calls": 1}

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

    async def _run_one(task: ResearchTask) -> SubagentOutcome | None:
        tid = task.task_id
        tool_ctx = TurnToolContext(
            project_uuid=str(project_uuid),
            user_uuid=str(user_uuid),
            convo_uuid=convo_uuid,
            session=subagent_session,
            source_scope=list(source_scope),
            excluded_docs=[],
            search_mode="hybrid",
            allow_web=has_live_web,
            serp_api_key=serp_api_key,
            search_limits_override=dict(search_limits_override) if search_limits_override else None,
            mode=mode,
            byok_api_key=byok_api_key,
            base_url=base_url,
            model=model,
            use_graph=bool(source_scope),
            docs_meta=dict(docs_meta),
            max_tool_calls=task.budget.max_tool_calls,
            enforce_empty_scope=False,
        )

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
                if title:
                    await on_trace(
                        {
                            "id": f"canvas-subagent-{tid}-{step_id}",
                            "kind": "tool",
                            "status": str(data.get("status") or "running"),
                            "title": title[:80],
                        }
                    )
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

        return await run_subagent(
            task,
            requirements=[req],
            read_context=f"Project: {project_name}\nPhase: {phase}\nVision: {vision or 'TBD'}",
            ctx=tool_ctx,
            model_factory=subagent_model_factory,
            session=subagent_session,
            emit=_emit_bridge,
            meter_standalone=meter_standalone,
            question=query.strip()[:500],
        )

    running_tasks: list[tuple[ResearchTask, asyncio.Task[SubagentOutcome | None]]] = [
        (t, asyncio.create_task(_run_one(t))) for t in tasks
    ]
    done_set, pending_set = await asyncio.wait(
        [at for _, at in running_tasks],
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
    sources_by_key: dict[str, dict[str, Any]] = {}
    total_llm_calls = 1  # planner call

    for task, async_task in running_tasks:
        if async_task not in done_set or async_task.cancelled():
            continue
        exc = async_task.exception()
        if exc is not None:
            logger.debug("Canvas mini-research task %s skipped: %s", task.task_id, exc)
            continue
        outcome = async_task.result()
        if outcome is None:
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
            excerpt = clean_text[:500]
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
        "sources": list(sources_by_key.values())[:6],
        "llm_calls": total_llm_calls,
    }
