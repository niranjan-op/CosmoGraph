"""Persisted LLM-generated project summaries refreshed asynchronously in the background.

Summaries are stored on `projects` and restored immediately when a user opens a workspace—
never generated synchronously on page load. Refreshes are enqueued automatically after
document ingestion or deletion and can also be triggered manually.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.kc.core.db import SessionLocal
from src.kc.core.llm import scrub_secrets
from src.kc.core.models import (
    active_managed_set,
    ainvoke_metered,
    build_chat_model,
    message_text,
    resolve_model,
)
from src.kc.core.trigger import trigger_worker
from src.kc.modules.ingestion.parsers.parse import complete as complete_job
from src.kc.modules.ingestion.parsers.parse import enqueue_job, set_job_stage
from src.kc.modules.ingestion.parsers.parse import fail as fail_job
from src.kc.modules.usage.budget import AppShutdownError, reserve_managed_llm_call

logger = logging.getLogger(__name__)

MAX_DOCS_IN_PROMPT = 30
MAX_NODES_IN_PROMPT = 25
MAX_ARTIFACTS_IN_PROMPT = 10
MAX_SUMMARY_CHARS = 4000

PROJECT_SUMMARY_SYSTEM_PROMPT = """You write concise, grounded executive briefings for a software or research project workspace.

Rules:
- Base every claim strictly on the provided project metadata, uploaded source documents, knowledge graph nodes, and artifacts. Never invent facts, metrics, dates, or decisions not present in the context.
- Write for a narrow workspace sidebar (~320px wide): keep paragraphs short (2-3 sentences max) and bullets crisp (1 line each).
- Total length: 140-260 words.
- Use clean Markdown with these sections only (omit a section if there is nothing grounded to put in it):
  1. A short opening paragraph (no heading above it) summarizing the project's purpose and current scope.
  2. `### Key themes & decisions` — 3 to 5 tight bullet points highlighting the main topics, agreed decisions, or architecture choices. Reference source filenames naturally where helpful.
  3. `### Open questions` — 2 to 3 tight bullet points ONLY if open questions, alternatives, or unresolved conflicts appear in the sources or graph.
- Avoid filler phrases ("This project aims to", "Based on the provided documents", "In summary"). Start directly with the substance.
"""

_detached_summary_tasks: dict[str, asyncio.Task[Any]] = {}


def serialize_project_summary(row: dict[str, Any] | Any) -> dict[str, Any]:
    """Return a clean JSON-serializable summary payload from a project row."""
    updated_at = row.get("summary_updated_at")
    return {
        "project_uuid": str(row["project_uuid"]),
        "summary_md": row.get("summary_md"),
        "summary_updated_at": updated_at.isoformat() if hasattr(updated_at, "isoformat") else updated_at,
        "summary_status": str(row.get("summary_status") or "idle"),
        "summary_error": row.get("summary_error"),
        "summary_source_count": int(row.get("summary_source_count") or 0),
    }


async def get_project_summary(session: AsyncSession, project_uuid: str) -> dict[str, Any] | None:
    row = (
        await session.execute(
            text(
                """
                SELECT project_uuid, summary_md, summary_updated_at,
                       summary_status, summary_error, summary_source_count
                FROM projects
                WHERE project_uuid = :p AND deleted_at IS NULL
                """
            ),
            {"p": str(project_uuid)},
        )
    ).mappings().first()
    if not row:
        return None
    return serialize_project_summary(dict(row))


async def enqueue_project_summary_refresh(
    session: AsyncSession,
    *,
    project_uuid: str,
    user_uuid: str | None,
    trigger: str = "auto",
    use_queue_worker: bool = True,
    commit: bool = True,
    trigger_dispatch: bool = True,
    return_summary: bool = True,
) -> dict[str, Any]:
    """Queue an asynchronous project summary refresh, deduplicating already-queued jobs."""
    pid = str(project_uuid)

    # Resolve an acting user_uuid (required by jobs.user_uuid FK) if caller didn't supply one.
    resolved_user = str(user_uuid) if user_uuid else None
    if not resolved_user:
        owner_row = (
            await session.execute(
                text("SELECT created_by FROM projects WHERE project_uuid = :p AND deleted_at IS NULL"),
                {"p": pid},
            )
        ).first()
        if owner_row and owner_row[0]:
            resolved_user = str(owner_row[0])

    # Avoid spamming duplicate queued jobs when several documents finish ingesting together.
    existing = (
        await session.execute(
            text(
                """
                SELECT job_id, status
                FROM jobs
                WHERE project_uuid = :p
                  AND type = 'project_summary'
                  AND status IN ('queued', 'running')
                ORDER BY created_at DESC
                LIMIT 1
                """
            ),
            {"p": pid},
        )
    ).mappings().first()

    job_id: str | None = str(existing["job_id"]) if existing else None
    already_queued = existing is not None

    if not already_queued and resolved_user:
        job_id = await enqueue_job(
            session,
            project_uuid=pid,
            user_uuid=resolved_user,
            job_type="project_summary",
            payload={"trigger": trigger},
            stage="queued" if use_queue_worker else "generating",
            initial_status="queued" if use_queue_worker else "running",
        )
        await session.execute(
            text(
                """
                UPDATE projects
                SET summary_status = 'queued',
                    summary_error = NULL
                WHERE project_uuid = :p AND deleted_at IS NULL
                """
            ),
            {"p": pid},
        )

    if commit:
        await session.commit()

    if trigger_dispatch and not already_queued and job_id:
        if use_queue_worker:
            try:
                await trigger_worker()
            except Exception as exc:  # noqa: BLE001
                logger.debug("Could not trigger worker for project summary %s: %s", pid, exc)
        else:
            launch_detached_project_summary_job(job_id=job_id, project_uuid=pid, user_uuid=resolved_user)

    summary = await get_project_summary(session, pid) if return_summary else None
    return {
        "job_id": job_id,
        "already_queued": already_queued,
        **(summary or {"project_uuid": pid, "summary_status": "queued"}),
    }


def launch_detached_project_summary_job(
    *,
    job_id: str,
    project_uuid: str,
    user_uuid: str | None,
) -> None:
    """Fallback local runner when no separate worker process is configured."""
    pid = str(project_uuid)
    prev = _detached_summary_tasks.get(pid)
    if prev and not prev.done():
        return

    async def _runner() -> None:
        try:
            await generate_project_summary(
                project_uuid=pid,
                user_uuid=user_uuid,
                job_id=job_id,
            )
            await complete_job(job_id)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Detached project summary job %s failed: %s", job_id, scrub_secrets(str(exc)))
            try:
                await fail_job(job_id, scrub_secrets(repr(exc)))
            except Exception as fail_exc:  # noqa: BLE001
                logger.debug("Could not mark detached summary job %s failed: %s", job_id, fail_exc)
        finally:
            _detached_summary_tasks.pop(pid, None)

    _detached_summary_tasks[pid] = asyncio.create_task(_runner())


async def _collect_project_context(session: AsyncSession, project_uuid: str) -> dict[str, Any] | None:
    proj = (
        await session.execute(
            text(
                """
                SELECT project_uuid, name, description
                FROM projects
                WHERE project_uuid = :p AND deleted_at IS NULL
                """
            ),
            {"p": project_uuid},
        )
    ).mappings().first()
    if not proj:
        return None

    docs = (
        await session.execute(
            text(
                """
                SELECT d.doc_uuid, d.filename, d.doc_kind, d.description, d.page_count,
                       (
                           SELECT left(c.text, 320)
                           FROM chunks c
                           WHERE c.doc_uuid = d.doc_uuid
                           ORDER BY c.ordinal ASC NULLS LAST, c.page_start ASC NULLS LAST
                           LIMIT 1
                       ) AS lead_excerpt
                FROM documents d
                WHERE d.project_uuid = :p
                  AND d.deleted_at IS NULL
                  AND d.status = 'ready'
                ORDER BY d.created_at DESC
                LIMIT :lim
                """
            ),
            {"p": project_uuid, "lim": MAX_DOCS_IN_PROMPT},
        )
    ).mappings().all()

    total_ready_docs = (
        await session.execute(
            text(
                """
                SELECT count(*) FROM documents
                WHERE project_uuid = :p AND deleted_at IS NULL AND status = 'ready'
                """
            ),
            {"p": project_uuid},
        )
    ).scalar_one()

    nodes = (
        await session.execute(
            text(
                """
                SELECT name, type, status, summary
                FROM nodes
                WHERE project_uuid = :p
                ORDER BY
                  CASE status
                    WHEN 'agreed' THEN 1
                    WHEN 'open' THEN 2
                    WHEN 'deferred' THEN 3
                    ELSE 4
                  END,
                  CASE type
                    WHEN 'Decision' THEN 1
                    WHEN 'Question' THEN 2
                    WHEN 'Alternative' THEN 3
                    ELSE 4
                  END,
                  created_at DESC
                LIMIT :lim
                """
            ),
            {"p": project_uuid, "lim": MAX_NODES_IN_PROMPT},
        )
    ).mappings().all()

    artifacts = (
        await session.execute(
            text(
                """
                SELECT title, type
                FROM artifacts
                WHERE project_uuid = :p AND deleted_at IS NULL
                ORDER BY updated_at DESC
                LIMIT :lim
                """
            ),
            {"p": project_uuid, "lim": MAX_ARTIFACTS_IN_PROMPT},
        )
    ).mappings().all()

    return {
        "name": str(proj["name"] or "").strip(),
        "description": str(proj["description"] or "").strip(),
        "total_ready_docs": int(total_ready_docs or 0),
        "docs": [dict(d) for d in docs],
        "nodes": [dict(n) for n in nodes],
        "artifacts": [dict(a) for a in artifacts],
    }


def _build_summary_prompt(ctx: dict[str, Any]) -> str:
    lines: list[str] = [f"Project name: {ctx['name']}"]
    if ctx["description"]:
        lines.append(f"Project description: {ctx['description'][:600]}")

    docs = ctx["docs"]
    if docs:
        lines.append(f"\nUploaded sources ({ctx['total_ready_docs']} total, showing up to {len(docs)}):")
        for d in docs:
            desc = (d.get("description") or "").strip()
            if not desc:
                desc = " ".join((d.get("lead_excerpt") or "").split())[:220]
            kind = d.get("doc_kind") or "document"
            pages = f", {d['page_count']}p" if d.get("page_count") else ""
            lines.append(f"- {d['filename']} ({kind}{pages}): {desc or 'No excerpt available.'}")

    nodes = ctx["nodes"]
    if nodes:
        lines.append(f"\nKnowledge graph highlights ({len(nodes)}):")
        for n in nodes:
            n_sum = " ".join((n.get("summary") or "").split())[:180]
            status_tag = f" · {n['status']}" if n.get("status") else ""
            lines.append(f"- [{n['type']}{status_tag}] {n['name']}" + (f": {n_sum}" if n_sum else ""))

    artifacts = ctx["artifacts"]
    if artifacts:
        lines.append("\nGenerated workspace artifacts:")
        for a in artifacts:
            lines.append(f"- {a['title']} ({a['type']})")

    return "\n".join(lines)


async def generate_project_summary(
    *,
    project_uuid: str,
    user_uuid: str | None = None,
    job_id: str | None = None,
) -> dict[str, Any] | None:
    """Generate and persist the LLM summary for a project."""
    pid = str(project_uuid)

    try:
        async with SessionLocal() as session:
            await session.execute(
                text(
                    """
                    UPDATE projects
                    SET summary_status = 'generating',
                        summary_error = NULL
                    WHERE project_uuid = :p AND deleted_at IS NULL
                    """
                ),
                {"p": pid},
            )
            await session.commit()

            if job_id:
                await set_job_stage(job_id, "collecting_context")

            ctx = await _collect_project_context(session, pid)
            if ctx is None:
                return None

            # Empty project: clear summary without spending an LLM call.
            if not ctx["docs"] and not ctx["nodes"] and not ctx["description"]:
                await session.execute(
                    text(
                        """
                        UPDATE projects
                        SET summary_md = NULL,
                            summary_updated_at = now(),
                            summary_status = 'idle',
                            summary_error = NULL,
                            summary_source_count = 0
                        WHERE project_uuid = :p AND deleted_at IS NULL
                        """
                    ),
                    {"p": pid},
                )
                await session.commit()
                return await get_project_summary(session, pid)

        prompt = _build_summary_prompt(ctx)

        if job_id:
            await set_job_stage(job_id, "synthesizing_summary")

        set_name = active_managed_set()
        try:
            spec = resolve_model(tier="medium", set_name=set_name)
        except Exception:  # noqa: BLE001
            spec = resolve_model(tier="light", set_name=set_name)

        model = build_chat_model(spec, max_output_tokens=650, reasoning=False)
        await reserve_managed_llm_call(None)
        msg = await ainvoke_metered(
            model,
            [
                SystemMessage(content=PROJECT_SUMMARY_SYSTEM_PROMPT),
                HumanMessage(content=prompt),
            ],
            session=None,
        )
        summary_md = message_text(msg).strip()
        if not summary_md:
            raise ValueError("Model returned an empty project summary.")
        summary_md = summary_md[:MAX_SUMMARY_CHARS]

        async with SessionLocal() as session:
            await session.execute(
                text(
                    """
                    UPDATE projects
                    SET summary_md = :md,
                        summary_updated_at = now(),
                        summary_status = 'ready',
                        summary_error = NULL,
                        summary_source_count = :cnt
                    WHERE project_uuid = :p AND deleted_at IS NULL
                    """
                ),
                {
                    "md": summary_md,
                    "cnt": ctx["total_ready_docs"],
                    "p": pid,
                },
            )
            await session.commit()
            return await get_project_summary(session, pid)

    except AppShutdownError:
        async with SessionLocal() as session:
            await session.execute(
                text(
                    """
                    UPDATE projects
                    SET summary_status = 'queued'
                    WHERE project_uuid = :p AND deleted_at IS NULL
                    """
                ),
                {"p": pid},
            )
            await session.commit()
        raise
    except Exception as exc:
        safe_err = scrub_secrets(str(exc))[:300] or "Summary generation failed."
        logger.warning("Project summary generation failed for %s: %s", pid, safe_err)
        async with SessionLocal() as session:
            await session.execute(
                text(
                    """
                    UPDATE projects
                    SET summary_status = 'failed',
                        summary_error = :err
                    WHERE project_uuid = :p AND deleted_at IS NULL
                    """
                ),
                {"err": safe_err, "p": pid},
            )
            await session.commit()
        raise


async def run_project_summary_job(job: dict[str, Any]) -> None:
    """Worker handler for `project_summary` jobs."""
    await generate_project_summary(
        project_uuid=str(job["project_uuid"]),
        user_uuid=str(job["user_uuid"]) if job.get("user_uuid") else None,
        job_id=str(job["job_id"]) if job.get("job_id") else None,
    )
