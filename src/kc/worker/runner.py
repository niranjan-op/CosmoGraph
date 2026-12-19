import asyncio
import logging
import time

from src.kc.core.cache import invalidate_project_cache, read_response_cache
from src.kc.core.config import settings
from src.kc.modules.artifacts.service import run_artifact_job
from src.kc.modules.chat.project_summary import run_project_summary_job
from src.kc.modules.graph.extractor import run_document_graph_sync_job
from src.kc.modules.graph.garden import run_graph_garden_job
from src.kc.modules.ingestion.parsers.parse import (
    JobCancelledError,
    TerminalJobError,
    claim,
    complete,
    fail,
    mark_cancelled,
    mark_failed_terminal,
    reap,
    renew_lease,
    requeue_without_penalty,
)
from src.kc.modules.research.checkpoint import setup_checkpointer
from src.kc.modules.research.service import requeue_due_paused_runs, run_research_job
from src.kc.modules.usage.budget import (
    AppShutdownError,
    consume_global_resource,
    get_circuit_breaker_status,
    record_post_call_spend,
    trip_circuit_breaker,
    usd_to_micros,
)
from src.kc.modules.vault.jobs import run_vault_export_job, run_vault_import_job

logger = logging.getLogger(__name__)

class LeaseLostError(RuntimeError):
    """The job's lease expired and it was reaped, so another worker may now own it."""


async def _run_with_heartbeat(handler, job, worker_id: str) -> None:
    """Run a job handler while renewing its lease and watching for a user Stop.

    Handlers like deep research have no cancellation checkpoints of their own and can outlive
    the lease, so the heartbeat both keeps reap() off a live job and cancels the handler task
    when `cancel_requested` is set.
    """
    task = asyncio.create_task(handler(job))
    try:
        while True:
            done, _ = await asyncio.wait({task}, timeout=settings.worker_heartbeat_seconds)
            if done:
                return task.result()
            try:
                state = await renew_lease(job["job_id"], worker_id)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Lease renewal failed for job %s: %s", job["job_id"], exc)
                continue
            if state == "ok":
                continue
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            if state == "lost":
                raise LeaseLostError(f"Lease lost for job {job['job_id']}")
            raise JobCancelledError("Cancelled by user")
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


async def _run_ingest(job):
    # Lazy-import ingestion modules so FastAPI/Uvicorn binds PORT=8080 immediately on cold start.
    from src.kc.modules.ingestion.parsers.ingestion import chunker

    return await chunker(job)


HANDLERS = {
    "ingest": _run_ingest,
    "graph_sync": run_document_graph_sync_job,
    "research": run_research_job,
    "artifact": run_artifact_job,
    "vault_export": run_vault_export_job,
    "vault_import": run_vault_import_job,
    "project_summary": run_project_summary_job,
    "graph_garden": run_graph_garden_job,
}


def _warm_embedder_safe() -> None:
    try:
        from src.kc.modules.ingestion.embedder import warm_embedder

        warm_embedder()
    except Exception as exc:  # noqa: BLE001
        logger.debug("Background ONNX embedder warmup skipped: %s", exc)


async def _sleep_or_wake(
    seconds: float,
    wakeup_event: asyncio.Event | None,
    stop: asyncio.Event | None,
) -> None:
    if wakeup_event is None and stop is None:
        await asyncio.sleep(seconds)
        return
    waiters: list[asyncio.Task[object]] = []
    if wakeup_event is not None:
        waiters.append(asyncio.create_task(wakeup_event.wait()))
    if stop is not None:
        waiters.append(asyncio.create_task(stop.wait()))
    try:
        _, pending = await asyncio.wait(waiters, timeout=seconds, return_when=asyncio.FIRST_COMPLETED)
        for p in pending:
            p.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        if wakeup_event is not None and wakeup_event.is_set():
            wakeup_event.clear()
    except asyncio.CancelledError:
        for w in waiters:
            w.cancel()
        await asyncio.gather(*waiters, return_exceptions=True)
        raise


async def run_worker(
    worker_id: str,
    exit_when_empty: bool = False,
    stop: asyncio.Event | None = None,
    *,
    job_types: tuple[str, ...] | None = None,
    wakeup_event: asyncio.Event | None = None,
    warm_embedder_on_start: bool = False,
):
    """Claim and run jobs one at a time. Local/daemon: poll with instant wakeup. Cloud Run Job: drain & exit."""
    needs_research_infra = job_types is None or "research" in job_types
    if needs_research_infra:
        try:
            await setup_checkpointer()
        except Exception as exc:  # noqa: BLE001
            logger.warning("Worker checkpointer setup skipped/failed: %s", exc)

    warm_task: asyncio.Task[None] | None = None
    if warm_embedder_on_start:
        warm_task = asyncio.create_task(asyncio.to_thread(_warm_embedder_safe))

    last_maintenance_at = 0.0
    idle_streak = 0

    try:
        while not (stop and stop.is_set()):
            now_mono = time.monotonic()
            run_maintenance = exit_when_empty or (now_mono - last_maintenance_at >= 30.0)
            try:
                status = await get_circuit_breaker_status(bypass_cache=run_maintenance)
                if status.get("shutdown"):
                    logger.warning("Worker stopping due to global daily limit (%s)", status.get("reason_code"))
                    if exit_when_empty:
                        return
                    await _sleep_or_wake(60.0, None, stop)
                    continue
            except Exception as exc:  # noqa: BLE001
                logger.warning("Worker circuit breaker check failed (failing closed): %s", exc)
                if exit_when_empty:
                    return
                await _sleep_or_wake(5.0, None, stop)
                continue

            if run_maintenance:
                last_maintenance_at = now_mono
                if needs_research_infra:
                    # Scheduler-tick requeue: resume paused managed deep-research runs whose daily reset has passed.
                    try:
                        await requeue_due_paused_runs()
                    except Exception as exc:  # noqa: BLE001
                        logger.warning("Paused research run requeue check failed: %s", exc)

            if exit_when_empty:
                job = await (claim(worker_id, job_types=job_types) if job_types is not None else claim(worker_id))
            else:
                try:
                    if run_maintenance:
                        await reap()
                    job = await (claim(worker_id, job_types=job_types) if job_types is not None else claim(worker_id))
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Worker reap/claim failed: %s", exc)
                    await _sleep_or_wake(3.0, None, stop)
                    continue
            if job is None:
                if exit_when_empty:
                    return
                idle_streak = min(idle_streak + 1, 3)
                sleep_s = 0.5 if idle_streak == 1 else (2.0 if idle_streak == 2 else 5.0)
                await _sleep_or_wake(sleep_s, wakeup_event, stop)
                continue
            idle_streak = 0

            try:
                await consume_global_resource(
                    None,
                    kind="worker_run",
                    amount=1,
                    cap=settings.global_daily_worker_runs,
                    cost_micros=0,
                )
            except AppShutdownError as exc:
                logger.warning("Worker run cap reached (%s); requeueing job %s", exc.reason_code, job["job_id"])
                await requeue_without_penalty(job["job_id"])
                if exit_when_empty:
                    return
                await _sleep_or_wake(60.0, None, stop)
                continue

            t0 = time.monotonic()
            try:
                handler = HANDLERS.get(job["type"])
                if handler is None:
                    raise ValueError(f"Unknown job type: {job['type']!r}")
                await _run_with_heartbeat(handler, job, worker_id)
                await complete(job["job_id"])
            except LeaseLostError as exc:
                # Another worker owns the job now; touching its row would corrupt that run.
                logger.warning("%s; abandoning without updating the job", exc)
            except JobCancelledError as exc:
                logger.info("Job %s cancelled by user: %s", job["job_id"], exc)
                await mark_cancelled(job["job_id"], str(exc) or "Cancelled by user")
            except TerminalJobError as exc:
                logger.warning("Job %s failed terminally: %s", job["job_id"], exc)
                await mark_failed_terminal(job["job_id"], str(exc) or "Terminal job failure")
            except AppShutdownError as exc:
                logger.warning("Worker hit daily shutdown mid-job %s (%s); requeueing", job["job_id"], exc.reason_code)
                await requeue_without_penalty(job["job_id"])
                if exit_when_empty:
                    return
                await _sleep_or_wake(60.0, None, stop)
            except Exception as e:  # noqa: BLE001
                await fail(job["job_id"], repr(e))
            finally:
                proj_id = job.get("project_uuid")
                if proj_id:
                    invalidate_project_cache(str(proj_id))
                    read_response_cache.invalidate_tag("global:projects")
                elapsed_s = max(1, round(time.monotonic() - t0))
                try:
                    await consume_global_resource(
                        None,
                        kind="worker_seconds",
                        amount=elapsed_s,
                        cap=settings.global_daily_worker_seconds,
                        cost_micros=0,
                    )
                except AppShutdownError:
                    pass
                except Exception as exc:  # noqa: BLE001
                    logger.debug("Could not record worker_seconds: %s", exc)
                try:
                    worker_cost = usd_to_micros(elapsed_s * float(settings.cost_per_worker_second_usd))
                    await record_post_call_spend(
                        None,
                        extra_cost_micros=worker_cost,
                        reason_detail="Global daily budget reached during ingestion worker execution.",
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.debug("Could not record worker USD spend: %s", exc)
                try:
                    post_status = await get_circuit_breaker_status(bypass_cache=True)
                    if post_status.get("shutdown"):
                        await trip_circuit_breaker(
                            str(post_status.get("reason_code") or "DAILY_LIMIT_REACHED"),
                            str(post_status.get("detail") or "Daily limit reached."),
                            persist_db=False,
                        )
                except Exception as exc:  # noqa: BLE001
                    logger.debug("Could not refresh post-job circuit breaker status: %s", exc)
    finally:
        if warm_task is not None and not warm_task.done():
            warm_task.cancel()
            await asyncio.gather(warm_task, return_exceptions=True)
