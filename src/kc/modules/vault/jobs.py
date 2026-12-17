"""Durable background jobs & detached runners for Project State Vault export and import."""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import text

from src.kc.core.db import SessionLocal
from src.kc.core.llm import register_secret_for_redaction, scrub_secrets
from src.kc.core.storage import download_file, upload_bytes
from src.kc.modules.ingestion.parsers.parse import (
    JobCancelledError,
    is_cancel_requested,
    mark_failed_terminal,
    set_job_stage,
)
from src.kc.modules.ingestion.parsers.parse import (
    complete as complete_job,
)
from src.kc.modules.ingestion.parsers.parse import (
    mark_cancelled as mark_job_cancelled,
)
from src.kc.modules.vault.exporter import (
    analyze_vault_graph,
    collect_project_vault_state,
    package_vault_zip,
    render_deterministic_vault,
    synthesize_ai_vault_files,
)
from src.kc.modules.vault.importer import VaultArchiveError, import_project_vault
from src.kc.modules.vault.schema import slugify

logger = logging.getLogger(__name__)


class _VaultTaskRegistry:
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


vault_task_registry = _VaultTaskRegistry()


async def _save_job_result(job_id: str, result_obj: dict[str, Any]) -> None:
    async with SessionLocal() as session:
        await session.execute(
            text(
                """
                UPDATE jobs
                SET payload = COALESCE(payload, '{}'::jsonb) || jsonb_build_object('result', CAST(:res AS jsonb))
                WHERE job_id = :j
                """
            ),
            {"j": str(job_id), "res": json.dumps(result_obj, default=str)},
        )
        await session.commit()


async def _check_cancel(job_id: str | None) -> None:
    if job_id and await is_cancel_requested(job_id):
        raise JobCancelledError("Vault job cancelled by user.")


async def _execute_vault_export(
    *,
    job_id: str,
    project_uuid: str,
    user_uuid: str,
    include_ai_synthesis: bool,
    include_research: bool,
    include_conversations: bool,
    mode: Literal["managed", "byok"],
    byok_api_key: str | None = None,
    base_url: str | None = None,
    model: str | None = None,
) -> dict[str, Any]:
    if byok_api_key:
        register_secret_for_redaction(byok_api_key)

    async def on_stage(st: str) -> None:
        await set_job_stage(job_id, st)

    async def check_cancel() -> None:
        await _check_cancel(job_id)

    await check_cancel()
    await on_stage("collecting_state")
    async with SessionLocal() as session:
        state = await collect_project_vault_state(
            session,
            project_uuid=project_uuid,
            include_research=include_research,
            include_conversations=include_conversations,
        )

    await check_cancel()
    await on_stage("analyzing_graph")
    analytics = await analyze_vault_graph(project_uuid, state)

    await check_cancel()
    await on_stage("rendering_vault")
    files, stats = render_deterministic_vault(
        state,
        analytics,
        include_ai_synthesis=include_ai_synthesis,
        include_research=include_research,
        include_conversations=include_conversations,
    )

    ai_meta: dict[str, Any] = {"implementation_brief": False, "custom_agents_md": False, "model": None}
    warnings: list[str] = []
    if include_ai_synthesis:
        async with SessionLocal() as session:
            files, ai_meta, warnings = await synthesize_ai_vault_files(
                files,
                state,
                analytics,
                session=session,
                user_uuid=user_uuid,
                mode=mode,
                model=model,
                byok_api_key=byok_api_key,
                base_url=base_url,
                on_stage=on_stage,
                check_cancel=check_cancel,
            )

    await check_cancel()
    await on_stage("packaging_zip")
    slug = slugify(state.name, max_len=48)
    date_tag = datetime.now(UTC).strftime("%Y%m%d")
    root_folder = f"{slug}-vault"
    filename = f"{slug}-vault-{date_tag}.zip"
    zip_bytes = package_vault_zip(root_folder, files)

    storage_path = f"exports/{project_uuid}/{job_id}/{filename}"
    await upload_bytes(zip_bytes, "application/zip", storage_path)

    result_obj = {
        "filename": filename,
        "storage_path": storage_path,
        "size_bytes": len(zip_bytes),
        "file_count": len(files),
        "ai_synthesized": ai_meta,
        "stats": {
            "node_count": stats.get("node_count", 0),
            "edge_count": stats.get("edge_count", 0),
            "lint_issue_count": stats.get("lint_issue_count", 0),
            "document_count": stats.get("document_count", 0),
            "diagram_count": stats.get("diagram_count", 0),
            "artifact_count": stats.get("artifact_count", 0),
            "research_count": stats.get("research_count", 0),
            "conversation_count": stats.get("conversation_count", 0),
        },
        "warnings": warnings,
    }
    await _save_job_result(job_id, result_obj)
    await on_stage("ready")
    return result_obj


async def run_vault_export_job(job: dict[str, Any]) -> None:
    """Postgres worker handler (`HANDLERS['vault_export']`) for managed vault export jobs."""
    job_id = str(job["job_id"])
    payload = job.get("payload") or {}
    if isinstance(payload, str):
        payload = json.loads(payload)
    await _execute_vault_export(
        job_id=job_id,
        project_uuid=str(job["project_uuid"]),
        user_uuid=str(job["user_uuid"]),
        include_ai_synthesis=bool(payload.get("include_ai_synthesis", True)),
        include_research=bool(payload.get("include_research", True)),
        include_conversations=bool(payload.get("include_conversations", False)),
        mode="managed",
        base_url=payload.get("base_url"),
        model=payload.get("model"),
    )


def launch_detached_vault_export_job(
    *,
    job_id: str,
    project_uuid: str,
    user_uuid: str,
    include_ai_synthesis: bool = True,
    include_research: bool = True,
    include_conversations: bool = False,
    mode: Literal["managed", "byok"] = "managed",
    byok_api_key: str | None = None,
    base_url: str | None = None,
    model: str | None = None,
) -> asyncio.Task[None]:
    """Run a vault export job detached from the HTTP request (BYOK or local dev without worker)."""

    async def _runner() -> None:
        try:
            await _execute_vault_export(
                job_id=job_id,
                project_uuid=project_uuid,
                user_uuid=user_uuid,
                include_ai_synthesis=include_ai_synthesis,
                include_research=include_research,
                include_conversations=include_conversations,
                mode=mode,
                byok_api_key=byok_api_key,
                base_url=base_url,
                model=model,
            )
            await complete_job(job_id)
        except (asyncio.CancelledError, JobCancelledError):
            try:
                await mark_job_cancelled(job_id, "Cancelled by user")
            except Exception as cancel_exc:  # noqa: BLE001
                logger.warning("Could not mark vault export job %s cancelled: %s", job_id, scrub_secrets(str(cancel_exc)))
        except Exception as exc:  # noqa: BLE001
            try:
                await mark_failed_terminal(job_id, scrub_secrets(str(exc)))
            except Exception as fail_exc:  # noqa: BLE001
                logger.warning("Could not mark vault export job %s failed: %s", job_id, scrub_secrets(str(fail_exc)))

    return vault_task_registry.start(job_id, _runner())


async def _execute_vault_import(
    *,
    job_id: str,
    project_uuid: str,
    user_uuid: str,
    storage_path: str,
    mode: Literal["managed", "byok"],
    byok_api_key: str | None = None,
    base_url: str | None = None,
    model: str | None = None,
) -> dict[str, Any]:
    if byok_api_key:
        register_secret_for_redaction(byok_api_key)

    async def on_stage(st: str) -> None:
        await set_job_stage(job_id, st)

    async def check_cancel() -> None:
        await _check_cancel(job_id)

    await check_cancel()
    await on_stage("validating_archive")
    zip_bytes = await download_file(storage_path)

    async with SessionLocal() as session:
        result_obj = await import_project_vault(
            session,
            project_uuid=project_uuid,
            user_uuid=user_uuid,
            zip_bytes=zip_bytes,
            mode=mode,
            byok_api_key=byok_api_key,
            base_url=base_url,
            model=model,
            on_stage=on_stage,
            check_cancel=check_cancel,
        )
        await session.commit()

    await _save_job_result(job_id, result_obj)
    await on_stage("ready")
    return result_obj


async def run_vault_import_job(job: dict[str, Any]) -> None:
    """Postgres worker handler (`HANDLERS['vault_import']`) for managed vault import jobs."""
    job_id = str(job["job_id"])
    payload = job.get("payload") or {}
    if isinstance(payload, str):
        payload = json.loads(payload)
    storage_path = str(payload.get("storage_path") or "")
    if not storage_path:
        raise ValueError("Vault import job missing storage_path")
    try:
        await _execute_vault_import(
            job_id=job_id,
            project_uuid=str(job["project_uuid"]),
            user_uuid=str(job["user_uuid"]),
            storage_path=storage_path,
            mode="managed",
            base_url=payload.get("base_url"),
            model=payload.get("model"),
        )
    except VaultArchiveError as exc:
        await mark_failed_terminal(job_id, scrub_secrets(str(exc)))
        return


def launch_detached_vault_import_job(
    *,
    job_id: str,
    project_uuid: str,
    user_uuid: str,
    storage_path: str,
    mode: Literal["managed", "byok"] = "managed",
    byok_api_key: str | None = None,
    base_url: str | None = None,
    model: str | None = None,
) -> asyncio.Task[None]:
    """Run a vault import job detached from the HTTP request (BYOK or local dev without worker)."""

    async def _runner() -> None:
        try:
            await _execute_vault_import(
                job_id=job_id,
                project_uuid=project_uuid,
                user_uuid=user_uuid,
                storage_path=storage_path,
                mode=mode,
                byok_api_key=byok_api_key,
                base_url=base_url,
                model=model,
            )
            await complete_job(job_id)
        except (asyncio.CancelledError, JobCancelledError):
            try:
                await mark_job_cancelled(job_id, "Cancelled by user")
            except Exception as cancel_exc:  # noqa: BLE001
                logger.warning("Could not mark vault import job %s cancelled: %s", job_id, scrub_secrets(str(cancel_exc)))
        except Exception as exc:  # noqa: BLE001
            try:
                await mark_failed_terminal(job_id, scrub_secrets(str(exc)))
            except Exception as fail_exc:  # noqa: BLE001
                logger.warning("Could not mark vault import job %s failed: %s", job_id, scrub_secrets(str(fail_exc)))

    return vault_task_registry.start(job_id, _runner())
