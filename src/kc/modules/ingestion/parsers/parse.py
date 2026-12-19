import asyncio
import json
import logging
from typing import Any, Literal

from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession

from src.kc.core.config import settings
from src.kc.core.db import SessionLocal

INGEST_JOB_TYPES: tuple[str, ...] = ("ingest",)
BACKGROUND_JOB_TYPES: tuple[str, ...] = (
    "graph_sync",
    "project_summary",
    "artifact",
    "research",
    "vault_export",
    "vault_import",
    "graph_garden",
)

_LANE_WAKEUPS: dict[str, set[asyncio.Event]] = {
    "ingest": set(),
    "background": set(),
}


def lane_for_job_type(job_type: str) -> str:
    return "ingest" if job_type in INGEST_JOB_TYPES else "background"


def register_lane_wakeup(lane: str, event: asyncio.Event) -> None:
    _LANE_WAKEUPS.setdefault(lane, set()).add(event)


def unregister_lane_wakeup(lane: str, event: asyncio.Event) -> None:
    bucket = _LANE_WAKEUPS.get(lane)
    if bucket is not None:
        bucket.discard(event)


def notify_job_enqueued(job_type: str) -> None:
    """Wake in-process worker tasks listening on the matching priority lane."""
    lane = lane_for_job_type(job_type)
    for ev in list(_LANE_WAKEUPS.get(lane, ())):
        ev.set()


def is_transaction_pooler_url(database_url: str) -> bool:
    raw = (database_url or "").strip()
    if not raw:
        return False
    if raw.startswith("postgres://"):
        raw = "postgresql://" + raw[len("postgres://") :]
    url = make_url(raw)
    host = (url.host or "").lower()
    return bool(url.query.get("pgbouncer")) or host.endswith(".pooler.supabase.com") or url.port == 6543


async def emit_pg_job_notify(session: AsyncSession, job_type: str) -> None:
    """Best-effort Postgres NOTIFY inside the enqueue transaction for cross-process VM daemon workers."""
    if not isinstance(session, AsyncSession):
        return
    if is_transaction_pooler_url(settings.database_url):
        return
    try:
        await session.execute(
            text("SELECT pg_notify('kc_jobs', :lane)"),
            {"lane": lane_for_job_type(job_type)},
        )
    except Exception as exc:  # noqa: BLE001
        logging.getLogger(__name__).debug("Postgres NOTIFY kc_jobs skipped: %s", exc)


class JobCancelledError(RuntimeError):
    """Raised by a worker handler when `jobs.cancel_requested` is set by the user."""


class TerminalJobError(RuntimeError):
    """Raised by a worker handler for non-retryable terminal failures (e.g. corrupt/unsafe archive)."""


class TaskRegistry:
    """Tracks in-process detached asyncio tasks keyed by job ID with clean cancel and shutdown."""

    def __init__(self) -> None:
        self._tasks: dict[str, asyncio.Task[None]] = {}

    def start(self, job_id: str, coro) -> asyncio.Task[None]:
        key = str(job_id)
        task = asyncio.create_task(coro)
        self._tasks[key] = task

        def _cleanup(_t: asyncio.Task[None]) -> None:
            if self._tasks.get(key) is _t:
                self._tasks.pop(key, None)

        task.add_done_callback(_cleanup)
        return task

    def cancel(self, job_id: str) -> bool:
        task = self._tasks.get(str(job_id))
        if task is not None and not task.done():
            task.cancel()
            return True
        return False

    async def shutdown(self) -> None:
        active = [t for t in self._tasks.values() if not t.done()]
        for t in active:
            t.cancel()
        if active:
            await asyncio.gather(*active, return_exceptions=True)


async def claim(worker_id: str, *, job_types: tuple[str, ...] | None = None):
    # Lease must outlast a full ingest (cloud parsing + graph extraction on large PDFs); otherwise a
    # sibling worker's reap() requeues a still-running job and it gets processed twice.
    async with SessionLocal() as session:
        if job_types:
            sql = """
              UPDATE jobs
              SET status = 'running', locked_by = :w,
                  locked_until = now() + make_interval(secs => :lease),
                  attempts = attempts + 1,
                  started_at = coalesce(started_at, now())
              WHERE job_id = (
                  SELECT job_id FROM jobs
                  WHERE status = 'queued' AND cancel_requested = false AND run_after <= now()
                    AND type = ANY(:types)
                  ORDER BY run_after
                  LIMIT 1
                  FOR UPDATE SKIP LOCKED
              )
              RETURNING job_id, project_uuid, user_uuid, doc_uuid, type, payload, attempts, max_attempts
            """
            params: dict[str, Any] = {
                "w": worker_id,
                "lease": settings.worker_lease_seconds,
                "types": list(job_types),
            }
        else:
            sql = """
              UPDATE jobs
              SET status = 'running', locked_by = :w,
                  locked_until = now() + make_interval(secs => :lease),
                  attempts = attempts + 1,
                  started_at = coalesce(started_at, now())
              WHERE job_id = (
                  SELECT job_id FROM jobs
                  WHERE status = 'queued' AND cancel_requested = false AND run_after <= now()
                  ORDER BY CASE WHEN type = 'ingest' THEN 0 ELSE 1 END, run_after
                  LIMIT 1
                  FOR UPDATE SKIP LOCKED
              )
              RETURNING job_id, project_uuid, user_uuid, doc_uuid, type, payload, attempts, max_attempts
            """
            params = {"w": worker_id, "lease": settings.worker_lease_seconds}
        row = (await session.execute(text(sql), params)).mappings().first()
        await session.commit()
        return row          # None when the queue is empty


async def renew_lease(job_id, worker_id: str) -> Literal["ok", "cancelled", "lost"]:
    """Heartbeat for a running job: extend its lease and report whether it should stop.

    "lost" means the lease expired and reap()/another worker took the job, so this worker
    must stop without touching the job row.
    """
    async with SessionLocal() as session:
        cancel = (
            await session.execute(
                text(
                    """
                    UPDATE jobs
                    SET locked_until = now() + make_interval(secs => :lease)
                    WHERE job_id = :j AND locked_by = :w AND status = 'running'
                    RETURNING cancel_requested
                    """
                ),
                {"j": job_id, "w": worker_id, "lease": settings.worker_lease_seconds},
            )
        ).scalar_one_or_none()
        await session.commit()
    if cancel is None:
        return "lost"
    return "cancelled" if cancel else "ok"


async def is_cancel_requested(job_id) -> bool:
    if not job_id:
        return False
    async with SessionLocal() as session:
        flag = (
            await session.execute(
                text("SELECT cancel_requested OR status = 'cancelled' FROM jobs WHERE job_id = :j"),
                {"j": job_id},
            )
        ).scalar_one_or_none()
        return bool(flag)


async def set_job_stage(job_id, stage: str) -> None:
    if not job_id:
        return
    async with SessionLocal() as session:
        await session.execute(
            text("UPDATE jobs SET stage = :st WHERE job_id = :j"),
            {"j": job_id, "st": stage[:120]},
        )
        await session.commit()


async def set_job_stage_and_check_cancel(job_id, stage: str) -> bool:
    """Update `jobs.stage` and return True if cancellation was requested, in a single DB round-trip."""
    if not job_id:
        return False
    async with SessionLocal() as session:
        flag = (
            await session.execute(
                text(
                    """
                    UPDATE jobs
                    SET stage = :st
                    WHERE job_id = :j
                    RETURNING cancel_requested OR status = 'cancelled'
                    """
                ),
                {"j": job_id, "st": stage[:120]},
            )
        ).scalar_one_or_none()
        await session.commit()
        return bool(flag)


async def mark_cancelled(job_id, error: str = "Cancelled by user") -> None:
    async with SessionLocal() as session:
        row = (
            await session.execute(
                text(
                    """
                    UPDATE jobs
                    SET status = 'cancelled',
                        cancel_requested = true,
                        finished_at = now(),
                        locked_by = NULL,
                        locked_until = NULL,
                        error = :e
                    WHERE job_id = :j
                    RETURNING doc_uuid
                    """
                ),
                {"j": job_id, "e": error},
            )
        ).first()
        if row and row.doc_uuid:
            await session.execute(
                text("UPDATE documents SET status = 'failed', error = :e WHERE doc_uuid = :d AND status <> 'ready'"),
                {"e": error, "d": row.doc_uuid},
            )
        await session.commit()


async def request_job_cancel(
    session: AsyncSession,
    *,
    job_id: str,
    project_uuid: str,
    reason: str = "Cancelled by user",
) -> dict[str, Any] | None:
    """Flag a job for cancellation. Queued jobs transition to `cancelled` immediately; running jobs stop at next checkpoint."""
    row = (
        await session.execute(
            text(
                """
                UPDATE jobs
                SET cancel_requested = true,
                    status = CASE WHEN status = 'queued' THEN 'cancelled' ELSE status END,
                    finished_at = CASE WHEN status = 'queued' THEN now() ELSE finished_at END,
                    locked_by = CASE WHEN status = 'queued' THEN NULL ELSE locked_by END,
                    locked_until = CASE WHEN status = 'queued' THEN NULL ELSE locked_until END,
                    error = CASE WHEN status = 'queued' THEN :reason ELSE error END
                WHERE job_id = :j AND project_uuid = :p
                RETURNING job_id, project_uuid, doc_uuid, type, status, stage, cancel_requested,
                          attempts, max_attempts, error, created_at, started_at, finished_at
                """
            ),
            {"j": str(job_id), "p": str(project_uuid), "reason": reason},
        )
    ).mappings().first()
    if row is None:
        return None
    if row["status"] == "cancelled" and row["doc_uuid"]:
        await session.execute(
            text("UPDATE documents SET status = 'failed', error = :reason WHERE doc_uuid = :d AND status <> 'ready'"),
            {"reason": reason, "d": row["doc_uuid"]},
        )
    return _serialize_job_row(row)


async def enqueue_job(
    session: AsyncSession,
    *,
    project_uuid: str,
    user_uuid: str,
    job_type: str,
    payload: dict[str, Any] | None = None,
    doc_uuid: str | None = None,
    idempotency_key: str | None = None,
    initial_status: str = "queued",
    locked_by: str | None = None,
    stage: str | None = None,
) -> str | None:
    """Insert or re-queue a durable job row in Postgres `jobs`."""
    payload_json = json.dumps(payload) if payload is not None else None
    if idempotency_key:
        sql = """
            INSERT INTO jobs (project_uuid, user_uuid, doc_uuid, type, payload, status, stage, locked_by, idempotency_key, started_at)
            VALUES (:pid, :uid, :docid, :jtype, CAST(:payload AS jsonb), :st, :stage, :lb, :key,
                    CASE WHEN :st = 'running' THEN now() ELSE NULL END)
            ON CONFLICT (idempotency_key) DO UPDATE
            SET status = EXCLUDED.status,
                payload = EXCLUDED.payload,
                stage = EXCLUDED.stage,
                locked_by = EXCLUDED.locked_by,
                cancel_requested = false,
                attempts = 0,
                run_after = now(),
                error = NULL,
                finished_at = NULL,
                started_at = CASE WHEN EXCLUDED.status = 'running' THEN now() ELSE NULL END
            WHERE jobs.status IN ('failed', 'dead', 'cancelled', 'succeeded')
            RETURNING job_id
        """
    else:
        sql = """
            INSERT INTO jobs (project_uuid, user_uuid, doc_uuid, type, payload, status, stage, locked_by, started_at)
            VALUES (:pid, :uid, :docid, :jtype, CAST(:payload AS jsonb), :st, :stage, :lb,
                    CASE WHEN :st = 'running' THEN now() ELSE NULL END)
            RETURNING job_id
        """
    params = {
        "pid": str(project_uuid),
        "uid": str(user_uuid),
        "docid": str(doc_uuid) if doc_uuid else None,
        "jtype": job_type,
        "payload": payload_json,
        "st": initial_status,
        "stage": stage,
        "lb": locked_by,
        "key": idempotency_key,
    }
    jid = (await session.execute(text(sql), params)).scalar_one_or_none()
    return str(jid) if jid is not None else None


def _sanitize_job_payload(raw_payload: Any) -> dict[str, Any] | None:
    if not isinstance(raw_payload, dict):
        return None
    cleaned = {k: v for k, v in raw_payload.items() if k != "storage_path"}
    if isinstance(cleaned.get("result"), dict):
        cleaned["result"] = {k: v for k, v in cleaned["result"].items() if k != "storage_path"}
    return cleaned


def _serialize_job_row(row: Any) -> dict[str, Any]:
    return {
        "job_id": str(row["job_id"]),
        "project_uuid": str(row["project_uuid"]),
        "doc_uuid": str(row["doc_uuid"]) if row.get("doc_uuid") else None,
        "type": row["type"],
        "status": row["status"],
        "stage": row.get("stage"),
        "cancel_requested": bool(row.get("cancel_requested", False)),
        "attempts": int(row.get("attempts") or 0),
        "max_attempts": int(row.get("max_attempts") or 3),
        "error": row.get("error"),
        "payload": _sanitize_job_payload(row.get("payload")),
        "created_at": row["created_at"].isoformat() if row.get("created_at") else None,
        "started_at": row["started_at"].isoformat() if row.get("started_at") else None,
        "finished_at": row["finished_at"].isoformat() if row.get("finished_at") else None,
    }


async def list_project_jobs(
    session: AsyncSession,
    *,
    project_uuid: str,
    active_only: bool = True,
    limit: int = 40,
) -> list[dict[str, Any]]:
    where_extra = "AND status IN ('queued', 'running')" if active_only else ""
    rows = (
        await session.execute(
            text(
                f"""
                SELECT job_id, project_uuid, doc_uuid, type, payload, status, stage,
                       cancel_requested, attempts, max_attempts, error,
                       created_at, started_at, finished_at
                FROM jobs
                WHERE project_uuid = :p {where_extra}
                ORDER BY created_at DESC
                LIMIT :lim
                """
            ),
            {"p": str(project_uuid), "lim": max(1, min(limit, 100))},
        )
    ).mappings().all()
    return [_serialize_job_row(r) for r in rows]


async def complete(job_id):
    async with SessionLocal() as session:
        await session.execute(text("""
            UPDATE jobs SET status = 'succeeded', finished_at = now(),
                            locked_by = NULL, locked_until = NULL
            WHERE job_id = :j
        """), {"j": job_id})
        await session.commit()


async def _mark_docs_failed(session, rows):
    # rows: (doc_uuid, error) of jobs that just went 'dead'
    for doc_uuid, error in rows:
        await session.execute(text(
            "UPDATE documents SET status = 'failed', error = :e WHERE doc_uuid = :d"),
            {"e": error, "d": doc_uuid})


async def mark_failed_terminal(job_id, error: str) -> None:
    """Mark a detached or non-retryable job as terminally `failed` (never requeuing it for a worker)."""
    async with SessionLocal() as session:
        await session.execute(
            text(
                """
                UPDATE jobs
                SET status = 'failed',
                    finished_at = now(),
                    locked_by = NULL,
                    locked_until = NULL,
                    error = :e
                WHERE job_id = :j
                """
            ),
            {"j": job_id, "e": error},
        )
        await session.commit()


async def fail(job_id, error: str):
    """Retry with backoff while attempts remain, otherwise mark the job dead and the document failed."""
    async with SessionLocal() as session:
        row = (await session.execute(text("""
            UPDATE jobs SET
                status = CASE WHEN attempts < max_attempts THEN 'queued' ELSE 'dead' END,
                run_after = now() + interval '30 seconds' * attempts,
                finished_at = CASE WHEN attempts < max_attempts THEN NULL ELSE now() END,
                locked_by = NULL, locked_until = NULL, error = :e
            WHERE job_id = :j
            RETURNING status, doc_uuid
        """), {"e": error, "j": job_id})).first()
        if row and row.status == "dead" and row.doc_uuid:
            await _mark_docs_failed(session, [(row.doc_uuid, error)])
        await session.commit()


async def requeue_without_penalty(job_id) -> None:
    """Release a claimed job back to the queue without incrementing its failure attempts (e.g., daily budget shutdown)."""
    async with SessionLocal() as session:
        await session.execute(
            text("""
                UPDATE jobs SET
                    status = 'queued',
                    locked_by = NULL,
                    locked_until = NULL,
                    attempts = GREATEST(0, attempts - 1)
                WHERE job_id = :j
            """),
            {"j": job_id},
        )
        await session.commit()


async def reap():
    """Requeue jobs whose worker died (lease expired); jobs out of attempts go dead."""
    async with SessionLocal() as session:
        rows = (await session.execute(text("""
            UPDATE jobs SET
                status = CASE WHEN attempts < max_attempts THEN 'queued' ELSE 'dead' END,
                finished_at = CASE WHEN attempts < max_attempts THEN NULL ELSE now() END,
                locked_by = NULL, locked_until = NULL, error = 'lease expired'
            WHERE status = 'running' AND locked_until < now()
            RETURNING status, doc_uuid
        """))).all()
        await _mark_docs_failed(session, [(r.doc_uuid, "lease expired") for r in rows if r.status == "dead" and r.doc_uuid])
        await session.commit()
