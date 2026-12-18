"""Checkpointed deep-research v2 service: lifecycle, quotas, interrupts, detached BYOK runner, and worker hook."""
from __future__ import annotations

import asyncio
import json
import logging
import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, cast

from langchain_core.runnables import RunnableConfig
from langgraph.types import Command
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.kc.core.config import settings
from src.kc.core.db import SessionLocal
from src.kc.core.llm import scrub_secrets
from src.kc.core.models import SetName
from src.kc.core.trigger import trigger_worker
from src.kc.modules.chat.conversations import (
    compute_source_scope,
    create_conversation,
    verify_project_membership,
)
from src.kc.modules.chat.manifest import build_workspace_manifest
from src.kc.modules.ingestion.parsers.parse import enqueue_job
from src.kc.modules.research import events
from src.kc.modules.research.checkpoint import get_checkpointer
from src.kc.modules.research.graph import build_research_graph
from src.kc.modules.research.policy import load_user_tier_map
from src.kc.modules.research.state import ResearchContext

logger = logging.getLogger(__name__)

_VALID_MODEL_SETS = frozenset({"nvidia"})
_EXPORT_FORMAT_PATTERNS: tuple[tuple[re.Pattern[str], Literal["pdf", "docx", "txt", "md"]], ...] = (
    (re.compile(r"(?:\b|\.)pdf\b", re.IGNORECASE), "pdf"),
    (re.compile(r"(?:\b|\.)docx\b|\bword\s+doc(?:ument)?\b", re.IGNORECASE), "docx"),
    (re.compile(r"(?:\b|\.)txt\b|\bplain\s+text\b", re.IGNORECASE), "txt"),
    (re.compile(r"(?:\b|\.)md\b|\bmarkdown\b", re.IGNORECASE), "md"),
)


def _infer_preferred_format(
    question: str,
    clarifications: list[dict[str, Any]] | None = None,
) -> Literal["txt", "md", "pdf", "docx"]:
    haystack = " ".join(
        [
            str(question or ""),
            *(str(c.get("answer") or "") for c in (clarifications or []) if isinstance(c, dict)),
        ]
    )
    for pattern, fmt in _EXPORT_FORMAT_PATTERNS:
        if pattern.search(haystack):
            return fmt
    return "md"


class ResearchConflictError(RuntimeError):
    """Raised (HTTP 409) when a research run cannot accept the requested state transition (e.g. double approval)."""


class InvalidInterruptPayloadError(ValueError):
    """Raised (HTTP 422) when a respond/keys payload does not match the run's pending_interrupt.type."""


class ResearchQuotaError(RuntimeError):
    """Raised (HTTP 402) when monthly deep-research quota or daily plan-draft limit is exhausted."""

    def __init__(self, message: str, *, resets_at: str, code: str = "RESEARCH_QUOTA_EXCEEDED") -> None:
        self.resets_at = resets_at
        self.code = code
        super().__init__(message)

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": str(self), "resets_at": self.resets_at}


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _next_utc_day_reset_iso(now: datetime | None = None) -> str:
    cur = now or _utc_now()
    return datetime.combine(cur.date() + timedelta(days=1), datetime.min.time(), tzinfo=UTC).isoformat()


def _next_utc_month_reset_iso(now: datetime | None = None) -> str:
    cur = now or _utc_now()
    if cur.month == 12:
        nxt = datetime(cur.year + 1, 1, 1, tzinfo=UTC)
    else:
        nxt = datetime(cur.year, cur.month + 1, 1, tzinfo=UTC)
    return nxt.isoformat()


def _parse_json(val: Any) -> Any:
    if isinstance(val, str):
        try:
            return json.loads(val)
        except ValueError:
            return None
    return val


def _iso_or_none(val: Any) -> str | None:
    if val is None:
        return None
    if hasattr(val, "isoformat"):
        return str(val.isoformat())
    return str(val)


def _build_clarification_pairs(questions: Any, resume_payload: dict[str, Any]) -> list[dict[str, str]]:
    """Pair user clarification answers with their corresponding questions for persistence/UI display."""
    if resume_payload.get("action") == "skip":
        return []
    raw_answers = resume_payload.get("answers")
    if not isinstance(raw_answers, list):
        return []
    q_list = [str(q).strip() for q in questions] if isinstance(questions, list) else []
    pairs: list[dict[str, str]] = []
    for idx, item in enumerate(raw_answers):
        if isinstance(item, dict):
            q = str(item.get("question") or (q_list[idx] if idx < len(q_list) else "")).strip()
            a = str(item.get("answer") or "").strip()
        else:
            q = q_list[idx] if idx < len(q_list) else f"Question {idx + 1}"
            a = str(item or "").strip()
        if a:
            pairs.append({"question": q, "answer": a})
    return pairs


def _serialize_run(row: Any) -> dict[str, Any]:
    plan_meta = _parse_json(row.get("plan"))
    raw_clarifications = plan_meta.get("clarifications") if isinstance(plan_meta, dict) else []
    clarifications = raw_clarifications if isinstance(raw_clarifications, list) else []
    return {
        "run_uuid": str(row["run_uuid"]),
        "project_uuid": str(row["project_uuid"]),
        "convo_uuid": str(row["convo_uuid"]),
        "user_uuid": str(row["user_uuid"]),
        "question": row["question"],
        "status": row["status"],
        "mode": row["mode"],
        "model_set": row.get("model_set"),
        "web_enabled": bool(row.get("web_enabled", False)),
        "source_scope": _parse_json(row.get("source_scope")) or [],
        "pending_interrupt": _parse_json(row.get("pending_interrupt")),
        "clarifications": clarifications,
        "report": _parse_json(row.get("report")),
        "stop_reason": row.get("stop_reason"),
        "approved_at": _iso_or_none(row.get("approved_at")),
        "quota_consumed_at": _iso_or_none(row.get("quota_consumed_at")),
        "quota_refunded_at": _iso_or_none(row.get("quota_refunded_at")),
        "resume_after": _iso_or_none(row.get("resume_after")),
        "created_at": _iso_or_none(row.get("created_at")),
        "updated_at": _iso_or_none(row.get("updated_at")),
        "finished_at": _iso_or_none(row.get("finished_at")),
        "expires_at": _iso_or_none(row.get("expires_at")),
    }


class _DetachedRunRegistry:
    """Tracks in-process detached tasks for BYOK / user-SerpApi runs (keys live ONLY in memory)."""

    def __init__(self) -> None:
        self._tasks: dict[str, asyncio.Task[Any]] = {}

    def launch(
        self,
        run_uuid: str,
        *,
        resume: dict[str, Any] | None,
        keys: dict[str, str | None],
    ) -> asyncio.Task[Any]:
        prev = self._tasks.get(run_uuid)
        if prev is not None and not prev.done():
            prev.cancel()

        async def _runner() -> None:
            try:
                await advance_run(run_uuid, resume=resume, keys=dict(keys))
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                logger.warning("Detached research run %s failed: %s", run_uuid, scrub_secrets(str(exc)))
            finally:
                if self._tasks.get(run_uuid) is asyncio.current_task():
                    self._tasks.pop(run_uuid, None)

        task = asyncio.create_task(_runner(), name=f"research-detached-{run_uuid[:8]}")
        self._tasks[run_uuid] = task
        return task

    def cancel(self, run_uuid: str) -> None:
        task = self._tasks.pop(run_uuid, None)
        if task is not None and not task.done():
            task.cancel()

    async def shutdown(self) -> None:
        active_ids = list(self._tasks.keys())
        tasks = [self._tasks.pop(rid) for rid in active_ids if rid in self._tasks]
        for task in tasks:
            if not task.done():
                task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        # Mark any interrupted in-process BYOK/SerpApi runs paused with keys_required so user can resume.
        for rid in active_ids:
            try:
                await _mark_keys_required(rid)
            except Exception as exc:  # noqa: BLE001
                logger.debug("Could not mark run %s keys_required on shutdown: %s", rid, scrub_secrets(str(exc)))


detached_research_runner = _DetachedRunRegistry()


async def _mark_keys_required(run_uuid: str) -> None:
    async with SessionLocal() as session:
        await session.execute(
            text(
                """
                UPDATE research_runs
                SET status = 'paused',
                    pending_interrupt = CAST(:pi AS jsonb),
                    updated_at = now()
                WHERE run_uuid = :r AND status IN ('drafting', 'running')
                """
            ),
            {"r": str(run_uuid), "pi": json.dumps({"type": "keys_required"})},
        )
        await session.commit()


def _has_ephemeral_keys(
    mode: str,
    *,
    byok_api_key: str | None,
    serp_api_key: str | None,
) -> bool:
    return mode == "byok" or bool((byok_api_key or "").strip() or (serp_api_key or "").strip())


async def create_run(
    session: AsyncSession,
    *,
    project_uuid: str,
    user_uuid: str,
    convo_uuid: str | None,
    question: str,
    model_set: str | None,
    mode: Literal["managed", "byok"] = "managed",
    web_enabled: bool = False,
    excluded_docs: list[str] | None = None,
    byok_model: str | None = None,
    byok_api_key: str | None = None,
    base_url: str | None = None,
    serp_api_key: str | None = None,
    dispatch: bool = True,
) -> dict[str, Any]:
    """Create a deep-research v2 run, enforce daily draft limit, store fixed source_scope, and dispatch."""
    await verify_project_membership(session, project_uuid=str(project_uuid), user_uuid=str(user_uuid))

    clean_q = (question or "").strip()
    if not clean_q:
        raise ValueError("Research question must not be empty")
    if not model_set or model_set not in _VALID_MODEL_SETS:
        raise ValueError("model_set is required and must be 'nvidia' or 'gemini'")
    if mode not in ("managed", "byok"):
        raise ValueError("mode must be 'managed' or 'byok'")
    if mode == "byok" and not (byok_api_key or "").strip():
        raise ValueError("BYOK mode requires a non-empty API key")

    now = _utc_now()
    day_start = datetime.combine(now.date(), datetime.min.time(), tzinfo=UTC)
    draft_count = int(
        (
            await session.execute(
                text(
                    """
                    SELECT COUNT(*) FROM research_runs
                    WHERE user_uuid = :u
                      AND approved_at IS NULL
                      AND created_at >= :day_start
                    """
                ),
                {"u": str(user_uuid), "day_start": day_start},
            )
        ).scalar_one()
        or 0
    )
    if draft_count >= settings.research_plan_drafts_per_day:
        raise ResearchQuotaError(
            f"Daily plan draft limit ({settings.research_plan_drafts_per_day}) reached",
            resets_at=_next_utc_day_reset_iso(now),
            code="PLAN_DRAFT_LIMIT_EXCEEDED",
        )

    effective_convo = str(convo_uuid) if convo_uuid else None
    if not effective_convo:
        created_convo = await create_conversation(
            session,
            project_uuid=str(project_uuid),
            user_uuid=str(user_uuid),
            title=clean_q[:80],
        )
        effective_convo = str(created_convo["convo_uuid"])

    source_scope, _eff_excluded, _docs_meta = await compute_source_scope(
        session,
        project_uuid=str(project_uuid),
        convo_uuid=effective_convo,
        request_excluded_docs=excluded_docs,
    )

    search_source = (
        "serpapi"
        if (web_enabled and (serp_api_key or "").strip())
        else ("vertex" if web_enabled else "none")
    )
    expires_at = now + timedelta(days=7)

    row = (
        await session.execute(
            text(
                """
                INSERT INTO research_runs (
                    project_uuid, convo_uuid, user_uuid, question, status, mode,
                    model_set, web_enabled, source_scope, search_source, expires_at
                )
                VALUES (
                    :p, :c, :u, :q, 'drafting', :mode,
                    :ms, :web, CAST(:scope AS jsonb), :ss, :exp
                )
                RETURNING *
                """
            ),
            {
                "p": str(project_uuid),
                "c": effective_convo,
                "u": str(user_uuid),
                "q": clean_q,
                "mode": mode,
                "ms": model_set,
                "web": bool(web_enabled),
                "scope": json.dumps(source_scope),
                "ss": search_source,
                "exp": expires_at,
            },
        )
    ).mappings().one()
    run_uuid = str(row["run_uuid"])

    if dispatch:
        if _has_ephemeral_keys(mode, byok_api_key=byok_api_key, serp_api_key=serp_api_key):
            detached_research_runner.launch(
                run_uuid,
                resume=None,
                keys={
                    "byok_model": byok_model,
                    "byok_api_key": byok_api_key,
                    "base_url": base_url,
                    "serp_api_key": serp_api_key,
                },
            )
        else:
            await enqueue_job(
                session,
                project_uuid=str(project_uuid),
                user_uuid=str(user_uuid),
                job_type="research",
                payload={"run_uuid": run_uuid},
                idempotency_key=f"research:{run_uuid}:start",
            )
            await trigger_worker()

    return _serialize_run(row)


async def _load_owned_run(
    session: AsyncSession,
    *,
    run_uuid: str,
    user_uuid: str,
    for_update: bool = False,
) -> dict[str, Any]:
    suffix = " FOR UPDATE" if for_update else ""
    row = (
        await session.execute(
            text(f"SELECT * FROM research_runs WHERE run_uuid = :r{suffix}"),
            {"r": str(run_uuid)},
        )
    ).mappings().first()
    if row is None:
        raise LookupError("Research run not found")
    if str(row["user_uuid"]) != str(user_uuid):
        raise PermissionError("Not authorized to access this research run")
    await verify_project_membership(session, project_uuid=str(row["project_uuid"]), user_uuid=str(user_uuid))
    return dict(row)


def _validate_interrupt_payload(
    pending: dict[str, Any],
    payload: dict[str, Any],
    *,
    expected_interrupt: str | None = None,
) -> tuple[str, dict[str, Any]]:
    """Validate user response against pending_interrupt.type; return `(kind, normalized_resume_payload)`."""
    intr_type = str(pending.get("type") or "")
    if expected_interrupt is not None and intr_type != expected_interrupt:
        raise InvalidInterruptPayloadError(
            f"Run is awaiting {intr_type!r}, not {expected_interrupt!r}"
        )
    if intr_type == "clarify":
        if payload.get("action") == "skip" or payload.get("answers") == "skip":
            return "clarify", {"action": "skip"}
        answers = payload.get("answers")
        if isinstance(answers, list):
            return "clarify", {"answers": list(answers)}
        raise InvalidInterruptPayloadError("Invalid payload for clarify interrupt: expected 'answers' list or 'skip'")

    if intr_type == "approve_plan":
        action = payload.get("action")
        if action == "approve":
            return "approve_plan_approve", {"action": "approve"}
        if action == "edit":
            reqs = payload.get("requirements")
            if reqs is not None and not isinstance(reqs, list):
                raise InvalidInterruptPayloadError("Invalid payload for approve_plan edit: 'requirements' must be a list")
            out: dict[str, Any] = {"action": "edit"}
            if reqs is not None:
                out["requirements"] = reqs
            if payload.get("note") is not None:
                out["note"] = str(payload["note"])
            return "approve_plan_edit", out
        raise InvalidInterruptPayloadError("Invalid payload for approve_plan interrupt: expected action 'approve' or 'edit'")

    if intr_type == "cap_hit":
        allowed = {str(o).strip().lower() for o in (pending.get("options") or [])}
        raw_choice = payload.get("action") or payload.get("choice") or ""
        choice = str(raw_choice).strip().lower()
        if not choice or choice not in allowed:
            raise InvalidInterruptPayloadError(
                f"Invalid payload for cap_hit interrupt: choice {choice!r} not in {sorted(allowed)}"
            )
        return f"cap_hit_{choice}", {"action": choice}

    if intr_type == "resolve_conflicts":
        action = str(payload.get("action") or "").strip().lower()
        if action in ("skip", "proceed"):
            out_rc: dict[str, Any] = {"action": "proceed"}
            if payload.get("source_priority"):
                out_rc["source_priority"] = str(payload["source_priority"]).strip()
            return "resolve_conflicts", out_rc
        resolutions = payload.get("resolutions")
        source_priority = str(payload.get("source_priority") or "").strip()
        if isinstance(resolutions, list) or source_priority:
            out_rc = {}
            if isinstance(resolutions, list):
                out_rc["resolutions"] = list(resolutions)
            if source_priority:
                out_rc["source_priority"] = source_priority
            return "resolve_conflicts", out_rc
        raise InvalidInterruptPayloadError(
            "Invalid payload for resolve_conflicts interrupt: expected 'resolutions', 'source_priority', or action 'proceed'"
        )

    if intr_type == "keys_required":
        return "keys_required", {}

    raise ResearchConflictError(f"Unsupported pending interrupt type: {intr_type!r}")


def _parse_iso_dt(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    parsed = datetime.fromisoformat(str(value))
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


async def respond(
    session: AsyncSession,
    *,
    run_uuid: str,
    user_uuid: str,
    payload: dict[str, Any],
    byok_model: str | None = None,
    byok_api_key: str | None = None,
    base_url: str | None = None,
    serp_api_key: str | None = None,
    dispatch: bool = True,
    expected_interrupt: str | None = None,
) -> dict[str, Any]:
    """Validate an interrupt reply, consume monthly quota on managed approval, and dispatch next advance."""
    row = await _load_owned_run(session, run_uuid=run_uuid, user_uuid=user_uuid, for_update=True)
    pending = _parse_json(row.get("pending_interrupt"))

    if not isinstance(pending, dict) or not pending.get("type"):
        if payload.get("action") == "approve" and row.get("approved_at") is not None:
            raise ResearchConflictError("Research run is already approved")
        raise ResearchConflictError("Research run is not awaiting input")

    kind, resume_payload = _validate_interrupt_payload(
        pending, payload, expected_interrupt=expected_interrupt
    )
    mode = str(row.get("mode") or "managed")
    now = _utc_now()

    if kind == "approve_plan_approve":
        if row.get("approved_at") is not None:
            raise ResearchConflictError("Research run is already approved")

        if mode == "managed":
            # Ruling 3: serialize monthly quota check per user with FOR UPDATE lock in the same transaction.
            await session.execute(
                text("SELECT 1 FROM users WHERE user_uuid = :u FOR UPDATE"),
                {"u": str(user_uuid)},
            )
            month_start = datetime(now.year, now.month, 1, tzinfo=UTC)
            used = int(
                (
                    await session.execute(
                        text(
                            """
                            SELECT COUNT(*) FROM research_runs
                            WHERE user_uuid = :u
                              AND quota_consumed_at >= :month_start
                              AND quota_refunded_at IS NULL
                            """
                        ),
                        {"u": str(user_uuid), "month_start": month_start},
                    )
                ).scalar_one()
                or 0
            )
            if used >= settings.research_monthly_runs:
                raise ResearchQuotaError(
                    f"Monthly deep research quota ({settings.research_monthly_runs} run/month) exhausted",
                    resets_at=_next_utc_month_reset_iso(now),
                    code="MONTHLY_RESEARCH_QUOTA_EXCEEDED",
                )
            updated = (
                await session.execute(
                    text(
                        """
                        UPDATE research_runs
                        SET approved_at = now(),
                            quota_consumed_at = now(),
                            status = 'running',
                            pending_interrupt = NULL,
                            resume_after = NULL,
                            updated_at = now()
                        WHERE run_uuid = :r
                        RETURNING *
                        """
                    ),
                    {"r": str(run_uuid)},
                )
            ).mappings().one()
        else:
            # BYOK runs never consume the managed monthly quota.
            updated = (
                await session.execute(
                    text(
                        """
                        UPDATE research_runs
                        SET approved_at = now(),
                            status = 'running',
                            pending_interrupt = NULL,
                            resume_after = NULL,
                            updated_at = now()
                        WHERE run_uuid = :r
                        RETURNING *
                        """
                    ),
                    {"r": str(run_uuid)},
                )
            ).mappings().one()

    elif kind == "cap_hit_wait":
        raw_reset = pending.get("resets_at") or _next_utc_day_reset_iso(now)
        resume_after_dt = _parse_iso_dt(raw_reset)
        updated = (
            await session.execute(
                text(
                    """
                    UPDATE research_runs
                    SET status = 'paused',
                        pending_interrupt = NULL,
                        resume_after = :ra,
                        updated_at = now()
                    WHERE run_uuid = :r
                    RETURNING *
                    """
                ),
                {"r": str(run_uuid), "ra": resume_after_dt},
            )
        ).mappings().one()
        await events.emit(
            str(run_uuid),
            "run_paused_for_reset",
            {"resets_at": resume_after_dt.isoformat()},
            session=session,
        )
        return _serialize_run(updated)

    elif kind == "keys_required":
        if mode == "byok" and not (byok_api_key or "").strip():
            raise InvalidInterruptPayloadError("BYOK run requires X-LLM-Api-Key header to resume")
        updated = (
            await session.execute(
                text(
                    """
                    UPDATE research_runs
                    SET status = 'running',
                        pending_interrupt = NULL,
                        resume_after = NULL,
                        updated_at = now()
                    WHERE run_uuid = :r
                    RETURNING *
                    """
                ),
                {"r": str(run_uuid)},
            )
        ).mappings().one()
        if dispatch:
            detached_research_runner.launch(
                str(run_uuid),
                resume=None,
                keys={
                    "byok_model": byok_model,
                    "byok_api_key": byok_api_key,
                    "base_url": base_url,
                    "serp_api_key": serp_api_key,
                },
            )
        return _serialize_run(updated)

    elif kind == "clarify":
        clarifications = _build_clarification_pairs(pending.get("questions"), resume_payload)
        plan_patch = json.dumps({"clarifications": clarifications})
        updated = (
            await session.execute(
                text(
                    """
                    UPDATE research_runs
                    SET status = 'drafting',
                        pending_interrupt = NULL,
                        resume_after = NULL,
                        plan = COALESCE(plan, '{}'::jsonb) || CAST(:plan_patch AS jsonb),
                        updated_at = now()
                    WHERE run_uuid = :r
                    RETURNING *
                    """
                ),
                {"r": str(run_uuid), "plan_patch": plan_patch},
            )
        ).mappings().one()

    else:
        next_status = "running" if (kind == "cap_hit_report_now" or row.get("approved_at") is not None) else "drafting"
        updated = (
            await session.execute(
                text(
                    """
                    UPDATE research_runs
                    SET status = :st,
                        pending_interrupt = NULL,
                        resume_after = NULL,
                        updated_at = now()
                    WHERE run_uuid = :r
                    RETURNING *
                    """
                ),
                {"r": str(run_uuid), "st": next_status},
            )
        ).mappings().one()

    if dispatch:
        if _has_ephemeral_keys(mode, byok_api_key=byok_api_key, serp_api_key=serp_api_key):
            detached_research_runner.launch(
                str(run_uuid),
                resume=resume_payload,
                keys={
                    "byok_model": byok_model,
                    "byok_api_key": byok_api_key,
                    "base_url": base_url,
                    "serp_api_key": serp_api_key,
                },
            )
        else:
            step_token = uuid.uuid4().hex[:12]
            await enqueue_job(
                session,
                project_uuid=str(row["project_uuid"]),
                user_uuid=str(user_uuid),
                job_type="research",
                payload={"run_uuid": str(run_uuid), "resume": resume_payload},
                idempotency_key=f"research:{run_uuid}:{step_token}",
            )
            await trigger_worker()

    return _serialize_run(updated)


async def stop_run(session: AsyncSession, *, run_uuid: str, user_uuid: str) -> dict[str, Any]:
    """Cancel a research run and any queued/running jobs or in-process detached task."""
    await _load_owned_run(session, run_uuid=run_uuid, user_uuid=user_uuid)
    detached_research_runner.cancel(str(run_uuid))
    await session.execute(
        text(
            """
            UPDATE jobs
            SET cancel_requested = true,
                status = CASE WHEN status = 'queued' THEN 'cancelled' ELSE status END,
                finished_at = CASE WHEN status = 'queued' THEN now() ELSE finished_at END
            WHERE type = 'research'
              AND payload->>'run_uuid' = :r
              AND status IN ('queued', 'running')
            """
        ),
        {"r": str(run_uuid)},
    )
    row = (
        await session.execute(
            text(
                """
                UPDATE research_runs
                SET status = CASE WHEN status = 'completed' THEN status ELSE 'cancelled' END,
                    pending_interrupt = NULL,
                    resume_after = NULL,
                    finished_at = COALESCE(finished_at, now()),
                    updated_at = now()
                WHERE run_uuid = :r
                RETURNING *
                """
            ),
            {"r": str(run_uuid)},
        )
    ).mappings().one()
    return _serialize_run(row)


async def get_run(session: AsyncSession, *, run_uuid: str, user_uuid: str) -> dict[str, Any]:
    row = await _load_owned_run(session, run_uuid=run_uuid, user_uuid=user_uuid)
    return _serialize_run(row)


async def list_runs(
    session: AsyncSession,
    *,
    project_uuid: str,
    user_uuid: str,
    convo_uuid: str | None = None,
) -> list[dict[str, Any]]:
    await verify_project_membership(session, project_uuid=str(project_uuid), user_uuid=str(user_uuid))
    if convo_uuid:
        rows = (
            await session.execute(
                text(
                    """
                    SELECT * FROM research_runs
                    WHERE project_uuid = :p AND user_uuid = :u AND convo_uuid = :c
                    ORDER BY created_at DESC
                    LIMIT 50
                    """
                ),
                {"p": str(project_uuid), "u": str(user_uuid), "c": str(convo_uuid)},
            )
        ).mappings().all()
    else:
        rows = (
            await session.execute(
                text(
                    """
                    SELECT * FROM research_runs
                    WHERE project_uuid = :p AND user_uuid = :u
                    ORDER BY created_at DESC
                    LIMIT 50
                    """
                ),
                {"p": str(project_uuid), "u": str(user_uuid)},
            )
        ).mappings().all()
    return [_serialize_run(r) for r in rows]


async def advance_run(
    run_uuid: str,
    *,
    resume: dict[str, Any] | None,
    keys: dict[str, str | None],
) -> None:
    """Advance a checkpointed research run to its next interrupt or completion.

    NEVER reads API keys from the DB: managed runs pass `keys={}`; BYOK runs require keys in memory
    and pause with `pending_interrupt={"type": "keys_required"}` if keys are absent.
    """
    async with SessionLocal() as session:
        row = (
            await session.execute(
                text("SELECT * FROM research_runs WHERE run_uuid = :r"),
                {"r": str(run_uuid)},
            )
        ).mappings().first()
        if row is None:
            return
        run = dict(row)
        if run["status"] in ("completed", "cancelled", "failed"):
            return

        mode = cast(Literal["managed", "byok"], str(run.get("mode") or "managed"))
        if mode == "byok" and not (keys.get("byok_api_key") or "").strip():
            await session.execute(
                text(
                    """
                    UPDATE research_runs
                    SET status = 'paused',
                        pending_interrupt = CAST(:pi AS jsonb),
                        updated_at = now()
                    WHERE run_uuid = :r AND status NOT IN ('completed', 'cancelled', 'failed')
                    """
                ),
                {"r": str(run_uuid), "pi": json.dumps({"type": "keys_required"})},
            )
            await session.commit()
            return

        model_set = cast(SetName, str(run.get("model_set") or "nvidia"))
        tier_map = await load_user_tier_map(session, user_uuid=str(run["user_uuid"]), set_name=model_set)
        stored_scope = [str(d) for d in (_parse_json(run.get("source_scope")) or [])]
        _all_scope, _conv_excl, docs_meta = await compute_source_scope(
            session,
            project_uuid=str(run["project_uuid"]),
            convo_uuid=str(run["convo_uuid"]),
        )
        excluded_docs = [did for did in docs_meta if did not in set(stored_scope)]
        workspace_manifest = await build_workspace_manifest(
            session,
            project_uuid=str(run["project_uuid"]),
            user_uuid=str(run["user_uuid"]),
            docs_meta=docs_meta,
            source_scope=stored_scope,
        )

        active_status = "running" if run.get("approved_at") is not None else "drafting"
        claimed = (
            await session.execute(
                text(
                    """
                    UPDATE research_runs
                    SET status = :st,
                        resume_after = NULL,
                        updated_at = now()
                    WHERE run_uuid = :r AND status NOT IN ('completed', 'cancelled', 'failed')
                    RETURNING run_uuid
                    """
                ),
                {"r": str(run_uuid), "st": active_status},
            )
        ).first()
        await session.commit()
        if claimed is None:
            return  # stopped between the read above and this update

    ctx = ResearchContext(
        run_uuid=str(run_uuid),
        project_uuid=str(run["project_uuid"]),
        user_uuid=str(run["user_uuid"]),
        convo_uuid=str(run["convo_uuid"]),
        mode=mode,
        model_set=model_set,
        tier_map=tier_map,
        byok_model=keys.get("byok_model"),
        byok_api_key=keys.get("byok_api_key"),
        base_url=keys.get("base_url"),
        serp_api_key=keys.get("serp_api_key"),
        web_enabled=bool(run.get("web_enabled", False)),
        source_scope=stored_scope,
        excluded_docs=excluded_docs,
        docs_meta=docs_meta,
        meter_global=(mode == "managed"),
        workspace_manifest=workspace_manifest,
    )

    try:
        checkpointer = await get_checkpointer()
        graph = build_research_graph(checkpointer)
        cfg: RunnableConfig = {"configurable": {"thread_id": str(run_uuid)}}

        if resume is not None:
            # If a worker crashed mid-superstep AFTER consuming this interrupt, a reaped job
            # carries the original `resume` payload. Resume with `None` so LangGraph replays
            # only unfinished superstep tasks from checkpoint_writes instead of re-sending a
            # stale `Command(resume=...)`.
            state_snap = await graph.aget_state(cfg)
            if state_snap.next and not state_snap.interrupts:
                graph_input: Any = None
            else:
                graph_input = Command(resume=resume)
        else:
            existing_cp = await checkpointer.aget_tuple(cfg)
            graph_input = None if existing_cp is not None else {"question": str(run["question"])}

        result = await graph.ainvoke(graph_input, config=cfg, context=ctx)
    except asyncio.CancelledError:
        if mode == "byok":
            await _mark_keys_required(str(run_uuid))
        raise
    except Exception as exc:  # noqa: BLE001
        err_msg = scrub_secrets(str(exc))
        logger.warning("Research run %s failed: %s", run_uuid, err_msg)
        async with SessionLocal() as session:
            await session.execute(
                text(
                    """
                    UPDATE research_runs
                    SET status = 'failed',
                        pending_interrupt = NULL,
                        stop_reason = :sr,
                        finished_at = now(),
                        quota_refunded_at = CASE
                            WHEN quota_consumed_at IS NOT NULL
                             AND quota_refunded_at IS NULL
                             AND report IS NULL
                            THEN now()
                            ELSE quota_refunded_at
                        END,
                        updated_at = now()
                    WHERE run_uuid = :r AND status NOT IN ('completed', 'cancelled', 'failed')
                    """
                ),
                {"r": str(run_uuid), "sr": "error"},
            )
            await session.commit()
        await events.emit(str(run_uuid), "run_failed", {"error": err_msg[:300]})
        return

    res_map = result if isinstance(result, dict) else {}
    interrupts = res_map.get("__interrupt__") or []
    async with SessionLocal() as session:
        if interrupts:
            intr_val = interrupts[0].value
            await session.execute(
                text(
                    """
                    UPDATE research_runs
                    SET status = 'awaiting_input',
                        pending_interrupt = CAST(:pi AS jsonb),
                        updated_at = now()
                    WHERE run_uuid = :r AND status NOT IN ('completed', 'cancelled', 'failed')
                    """
                ),
                {"r": str(run_uuid), "pi": json.dumps(intr_val, default=str)},
            )
        else:
            report = res_map.get("report")
            stop_reason = str(res_map.get("stop_reason") or "satisfied")
            if isinstance(report, dict) and str(report.get("markdown") or "").strip():
                plan_meta = _parse_json(run.get("plan"))
                run_clarifications = plan_meta.get("clarifications") if isinstance(plan_meta, dict) else []
                pref_fmt = _infer_preferred_format(str(run.get("question") or ""), run_clarifications)
                try:
                    from src.kc.modules.artifacts.service import (
                        generate_project_artifact,
                    )

                    art = await generate_project_artifact(
                        session,
                        project_uuid=str(run["project_uuid"]),
                        user_uuid=str(run["user_uuid"]),
                        artifact_type="report",
                        title=str(report.get("title") or "").strip() or None,
                        instructions=str(run.get("question") or ""),
                        preferred_format=pref_fmt,
                        prewritten_content=str(report.get("deliverable_markdown") or report["markdown"]),
                        convo_uuid=str(run["convo_uuid"]) if run.get("convo_uuid") else None,
                        mode=mode,
                        model=keys.get("byok_model") if mode == "byok" else tier_map.get("reasoning"),
                        consume_quota=False,
                    )
                    report = {
                        **report,
                        "artifact_uuid": str(art["artifact_uuid"]),
                        "preferred_format": art.get("preferred_format", pref_fmt),
                    }
                except Exception as art_exc:  # noqa: BLE001
                    logger.warning(
                        "Auto-saving downloadable artifact for research run %s skipped: %s",
                        run_uuid,
                        scrub_secrets(str(art_exc)),
                    )
                if isinstance(session, AsyncSession):
                    try:
                        from src.kc.modules.graph.curation import (
                            curate_from_research_run,
                        )

                        async with session.begin_nested():
                            await curate_from_research_run(
                                session,
                                project_uuid=str(run["project_uuid"]),
                                run_uuid=str(run_uuid),
                                user_uuid=str(run["user_uuid"]) if run.get("user_uuid") else None,
                                question=str(run.get("question") or ""),
                                report=report,
                            )
                    except Exception as cur_exc:  # noqa: BLE001
                        logger.debug(
                            "Research graph curation skipped for run %s: %s",
                            run_uuid,
                            scrub_secrets(str(cur_exc)),
                        )
            await session.execute(
                text(
                    """
                    UPDATE research_runs
                    SET status = 'completed',
                        pending_interrupt = NULL,
                        report = CAST(:rep AS jsonb),
                        stop_reason = :sr,
                        finished_at = now(),
                        updated_at = now()
                    WHERE run_uuid = :r AND status NOT IN ('completed', 'cancelled', 'failed')
                    """
                ),
                {
                    "r": str(run_uuid),
                    "rep": json.dumps(report, default=str) if report is not None else None,
                    "sr": stop_reason,
                },
            )
        await session.commit()


async def run_research_job(job: dict[str, Any]) -> None:
    """Worker handler for `jobs` rows of type `'research'` (managed runs only; keys={})."""
    raw_payload = job.get("payload")
    payload = raw_payload if isinstance(raw_payload, dict) else {}
    run_uuid = str(payload.get("run_uuid") or "").strip()
    if not run_uuid:
        raise ValueError("Research job missing run_uuid in payload")
    resume = payload.get("resume")
    await advance_run(run_uuid, resume=resume if isinstance(resume, dict) else None, keys={})


async def requeue_due_paused_runs(session: AsyncSession | None = None) -> int:
    """Scheduler-tick hook: enqueue `advance_run` jobs for managed runs paused past `resume_after`."""
    async def _run(sess: AsyncSession) -> int:
        rows = (
            await sess.execute(
                text(
                    """
                    SELECT run_uuid, project_uuid, user_uuid, resume_after
                    FROM research_runs
                    WHERE status = 'paused'
                      AND mode = 'managed'
                      AND resume_after IS NOT NULL
                      AND resume_after <= now()
                    """
                )
            )
        ).mappings().all()
        queued = 0
        for row in rows:
            rid = str(row["run_uuid"])
            ra = _iso_or_none(row["resume_after"]) or ""
            idem_key = f"research-resume:{rid}:{ra}"
            jid = await enqueue_job(
                sess,
                project_uuid=str(row["project_uuid"]),
                user_uuid=str(row["user_uuid"]),
                job_type="research",
                payload={"run_uuid": rid, "resume": {"action": "wait"}},
                idempotency_key=idem_key,
            )
            if jid is not None:
                queued += 1
        return queued

    if session is not None:
        return await _run(session)
    async with SessionLocal() as sess:
        count = await _run(sess)
        await sess.commit()
        return count
