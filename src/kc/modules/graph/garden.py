"""Serverless background Knowledge Graph gardening sweeps (D033 §2).

Designed to run inside the existing drain-and-exit Cloud Run Job (`src/kc/worker/runner.py`)
triggered periodically by Cloud Scheduler so idle infrastructure costs nothing:
  - Cursor-gated on `graph_changes.change_id` so unchanged projects consume 0 LLM calls.
  - Pass 1 (0 LLM): deterministic 5-rule `architecture_lint` + orphan node audit.
  - Pass 2 (`pgvector` + optional light-tier verification): near-duplicate node merge proposals.
  - Pass 3 (bounded medium-tier): cross-source contradiction sweep against agreed Decisions/Constraints.
  - Pass 4: AuraDB sync reconciliation + stale project summary refresh (skipped in dry-run).
"""
from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.kc.core.config import settings
from src.kc.core.db import SessionLocal
from src.kc.core.llm import call_with_retries, scrub_secrets
from src.kc.core.models import active_managed_set, build_chat_model, resolve_model
from src.kc.modules.graph import analytics as graph_analytics
from src.kc.modules.graph.aura import AuraUnavailableError
from src.kc.modules.graph.curation import create_pending_proposal
from src.kc.modules.graph.sync import sync_project_to_aura_if_pending
from src.kc.modules.ingestion.parsers.parse import (
    enqueue_job,
    set_job_stage,
)
from src.kc.modules.usage.budget import (
    AppShutdownError,
    consume_global_resource,
    get_circuit_breaker_status,
    usd_to_micros,
)

logger = logging.getLogger(__name__)


class _DuplicateCheckVerdict(BaseModel):
    is_duplicate: bool = Field(description="True only if both nodes represent the exact same entity/decision")
    canonical_name: str = Field(default="", description="Preferred canonical name to keep")
    rationale: str = Field(default="", description="Short reason for merge or keep-separate")


class _GardenContradictionFinding(BaseModel):
    candidate_node_uuid: str
    agreed_node_uuid: str
    severity: str = Field(default="warning")
    explanation: str


class _GardenContradictionReport(BaseModel):
    contradictions: list[_GardenContradictionFinding] = Field(default_factory=list)


async def _record_audit(
    session: AsyncSession,
    *,
    project_uuid: str,
    action: str,
    dry_run: bool,
    details: dict[str, Any] | None = None,
) -> None:
    safe_details = json.loads(scrub_secrets(json.dumps(details or {}, default=str)))
    await session.execute(
        text(
            """
            INSERT INTO graph_garden_audit (project_uuid, action, dry_run, details)
            VALUES (CAST(:p AS uuid), :act, :dry, CAST(:det AS jsonb))
            """
        ),
        {
            "p": str(project_uuid),
            "act": action,
            "dry": bool(dry_run),
            "det": json.dumps(safe_details),
        },
    )


async def _find_semantic_duplicate_pairs(
    session: AsyncSession,
    *,
    project_uuid: str,
    threshold: float,
    limit: int = 8,
) -> list[dict[str, Any]]:
    """Query same-(project_uuid, type) pairs with pgvector cosine similarity >= threshold."""
    try:
        rows = (
            await session.execute(
                text(
                    """
                    SELECT
                        a.node_uuid::text AS a_uuid,
                        a.name AS a_name,
                        a.type AS node_type,
                        a.status AS a_status,
                        COALESCE(a.summary, '') AS a_summary,
                        b.node_uuid::text AS b_uuid,
                        b.name AS b_name,
                        b.status AS b_status,
                        COALESCE(b.summary, '') AS b_summary,
                        (1 - (a.embedding <=> b.embedding)) AS similarity
                    FROM nodes a
                    JOIN nodes b
                      ON a.project_uuid = b.project_uuid
                     AND a.type = b.type
                     AND a.node_uuid < b.node_uuid
                    WHERE a.project_uuid = CAST(:p AS uuid)
                      AND a.embedding IS NOT NULL
                      AND b.embedding IS NOT NULL
                      AND (1 - (a.embedding <=> b.embedding)) >= :thr
                    ORDER BY similarity DESC
                    LIMIT :lim
                    """
                ),
                {"p": str(project_uuid), "thr": float(threshold), "lim": int(limit)},
            )
        ).mappings().all()
        return [dict(r) for r in rows]
    except Exception as exc:  # noqa: BLE001
        logger.debug("Semantic duplicate query skipped for %s: %s", project_uuid, exc)
        if hasattr(session, "rollback"):
            try:
                await session.rollback()
            except Exception:  # noqa: BLE001, S110
                pass
        return []


async def _count_orphan_nodes(session: AsyncSession, *, project_uuid: str) -> int:
    try:
        cnt = (
            await session.execute(
                text(
                    """
                    SELECT count(*)
                    FROM nodes n
                    WHERE n.project_uuid = CAST(:p AS uuid)
                      AND NOT EXISTS (
                          SELECT 1 FROM edges e
                          WHERE e.project_uuid = n.project_uuid
                            AND (e.src_node = n.node_uuid OR e.dst_node = n.node_uuid)
                      )
                    """
                ),
                {"p": str(project_uuid)},
            )
        ).scalar_one()
        return int(cnt or 0)
    except Exception:  # noqa: BLE001
        return 0


async def _consume_garden_llm_slot(
    session: AsyncSession,
    *,
    llm_calls_used: int,
    max_llm_calls: int,
) -> bool:
    if llm_calls_used >= max_llm_calls:
        return False
    status = await get_circuit_breaker_status(bypass_cache=True)
    if status.get("shutdown"):
        return False
    try:
        await consume_global_resource(
            session,
            kind="llm_call",
            amount=1,
            cap=settings.global_daily_llm_calls,
            cost_micros=usd_to_micros(settings.llm_min_cost_per_call_usd),
        )
        if hasattr(session, "commit"):
            await session.commit()
        return True
    except AppShutdownError:
        return False


async def run_graph_garden_sweep(
    session: AsyncSession,
    *,
    project_uuid: str,
    dry_run: bool | None = None,
    force: bool = False,
    max_llm_calls: int | None = None,
    light_model: BaseChatModel | None = None,
    medium_model: BaseChatModel | None = None,
) -> dict[str, Any]:
    """Run the 4-pass Knowledge Graph gardening sweep for one project."""
    p_str = str(project_uuid)
    effective_dry_run = settings.garden_dry_run if dry_run is None else bool(dry_run)
    llm_cap = max(0, int(settings.garden_max_llm_calls_per_sweep if max_llm_calls is None else max_llm_calls))
    llm_calls_used = 0

    breaker = await get_circuit_breaker_status(bypass_cache=True)
    if breaker.get("shutdown"):
        await _record_audit(
            session,
            project_uuid=p_str,
            action="sweep_skipped",
            dry_run=effective_dry_run,
            details={"reason": "circuit_breaker_tripped", "code": breaker.get("reason_code")},
        )
        if hasattr(session, "commit"):
            await session.commit()
        return {"project_uuid": p_str, "status": "skipped", "reason": "circuit_breaker_tripped"}

    # Check cursor against graph_changes
    cursor_row = (
        await session.execute(
            text(
                """
                SELECT
                    COALESCE((SELECT MAX(change_id) FROM graph_changes WHERE project_uuid = CAST(:p AS uuid)), 0) AS latest_change_id,
                    COALESCE((SELECT last_gardened_change_id FROM graph_garden_state WHERE project_uuid = CAST(:p AS uuid)), 0) AS last_gardened_change_id
                """
            ),
            {"p": p_str},
        )
    ).mappings().first()
    latest_change_id = int((cursor_row or {}).get("latest_change_id") or 0)
    last_gardened_change_id = int((cursor_row or {}).get("last_gardened_change_id") or 0)

    if not force and latest_change_id <= last_gardened_change_id:
        await _record_audit(
            session,
            project_uuid=p_str,
            action="sweep_skipped",
            dry_run=effective_dry_run,
            details={"reason": "no_new_changes", "cursor": last_gardened_change_id},
        )
        if hasattr(session, "commit"):
            await session.commit()
        return {
            "project_uuid": p_str,
            "status": "skipped",
            "reason": "no_new_changes",
            "last_gardened_change_id": last_gardened_change_id,
            "llm_calls": 0,
        }

    await _record_audit(
        session,
        project_uuid=p_str,
        action="sweep_started",
        dry_run=effective_dry_run,
        details={"from_change_id": last_gardened_change_id, "to_change_id": latest_change_id},
    )

    # Pass 1: Deterministic 5-rule architecture lint + orphan node count (0 LLM calls)
    lint_report = await graph_analytics.architecture_lint(p_str)
    orphan_count = await _count_orphan_nodes(session, project_uuid=p_str)
    findings_summary: dict[str, Any] = {
        "lint": lint_report,
        "orphan_nodes": orphan_count,
        "duplicate_proposals": 0,
        "contradiction_proposals": 0,
        "swept_at": datetime.now(UTC).isoformat(),
    }
    await _record_audit(
        session,
        project_uuid=p_str,
        action="lint_persisted",
        dry_run=effective_dry_run,
        details={
            "orphan_nodes": orphan_count,
            "issue_count": int((lint_report.get("summary") or {}).get("total_issues", 0)),
        },
    )

    # Pass 2: Semantic near-duplicate discovery via pgvector (+ light-tier verification required for proposals)
    sweep_errors: list[str] = []
    dup_pairs = await _find_semantic_duplicate_pairs(
        session,
        project_uuid=p_str,
        threshold=settings.garden_duplicate_cosine_threshold,
        limit=6,
    )
    proposed_duplicates: list[dict[str, Any]] = []
    for pair in dup_pairs:
        a_uuid = str(pair["a_uuid"])
        b_uuid = str(pair["b_uuid"])
        sim = round(float(pair.get("similarity") or 0.0), 4)
        should_propose = effective_dry_run
        rationale = f"High vector similarity ({sim:.2f}) between same-type {pair['node_type']} nodes."
        canonical_name = str(pair["a_name"])

        if not effective_dry_run and await _consume_garden_llm_slot(
            session, llm_calls_used=llm_calls_used, max_llm_calls=llm_cap
        ):
            llm_calls_used += 1
            try:
                mdl = light_model or build_chat_model(
                    resolve_model(tier="light", set_name=active_managed_set()),
                    reasoning=False,
                )
                structured = mdl.with_structured_output(_DuplicateCheckVerdict)
                dup_msgs = [
                    SystemMessage(
                        content=(
                            "Decide whether two Knowledge Graph nodes represent the EXACT same entity or decision. "
                            "Be conservative: distinct modules or separate requirements are NOT duplicates."
                        )
                    ),
                    HumanMessage(
                        content=(
                            f"Type: {pair['node_type']}\n"
                            f"Node A: {pair['a_name']} — {pair['a_summary']}\n"
                            f"Node B: {pair['b_name']} — {pair['b_summary']}"
                        )
                    ),
                ]
                verdict_raw = await call_with_retries(
                    lambda _s=structured, _m=dup_msgs: _s.ainvoke(_m)
                )
                verdict = (
                    verdict_raw
                    if isinstance(verdict_raw, _DuplicateCheckVerdict)
                    else _DuplicateCheckVerdict.model_validate(verdict_raw)
                )
                should_propose = bool(verdict.is_duplicate)
                if verdict.canonical_name.strip():
                    canonical_name = verdict.canonical_name.strip()[:120]
                if verdict.rationale.strip():
                    rationale = verdict.rationale.strip()[:280]
            except Exception as exc:  # noqa: BLE001
                logger.warning("Garden duplicate LLM verification failed for %s/%s: %s", a_uuid, b_uuid, exc)
                sweep_errors.append(f"duplicate_check:{exc}")
                should_propose = False

        if not should_propose:
            continue

        # Preserve agreed node as keep target when one is agreed and the other is open/proposed
        keep_uuid, keep_name, drop_uuid, drop_name = (
            (b_uuid, str(pair["b_name"]), a_uuid, str(pair["a_name"]))
            if str(pair.get("b_status")) == "agreed" and str(pair.get("a_status")) != "agreed"
            else (a_uuid, canonical_name, b_uuid, str(pair["b_name"]))
        )
        prop_record = {
            "keep_uuid": keep_uuid,
            "keep_name": keep_name,
            "drop_uuid": drop_uuid,
            "drop_name": drop_name,
            "node_type": str(pair["node_type"]),
            "similarity": sim,
            "rationale": rationale,
        }
        proposed_duplicates.append(prop_record)
        if not effective_dry_run:
            await create_pending_proposal(
                session,
                project_uuid=p_str,
                source_kind="garden_duplicate",
                source_ref=f"garden:{latest_change_id}",
                title=f"Merge duplicate {pair['node_type']}: '{drop_name}' → '{keep_name}'",
                summary=rationale,
                payload={"merge": prop_record},
                idempotency_key=f"garden:dup:{min(a_uuid, b_uuid)}:{max(a_uuid, b_uuid)}",
            )
        await _record_audit(
            session,
            project_uuid=p_str,
            action="duplicate_proposed",
            dry_run=effective_dry_run,
            details=prop_record,
        )

    findings_summary["duplicate_proposals"] = len(proposed_duplicates)

    # Pass 3: Bounded cross-source contradiction sweep against agreed Decisions/Constraints
    proposed_contradictions: list[dict[str, Any]] = []
    if not effective_dry_run and llm_calls_used < llm_cap:
        agreed_rows = (
            await session.execute(
                text(
                    """
                    SELECT node_uuid::text AS node_uuid, type, name, COALESCE(summary, '') AS summary
                    FROM nodes
                    WHERE project_uuid = CAST(:p AS uuid)
                      AND type IN ('Decision', 'Constraint')
                      AND coalesce(status, 'agreed') = 'agreed'
                    ORDER BY updated_at DESC NULLS LAST
                    LIMIT 20
                    """
                ),
                {"p": p_str},
            )
        ).mappings().all()
        recent_rows = (
            await session.execute(
                text(
                    """
                    SELECT node_uuid::text AS node_uuid, type, name, COALESCE(summary, '') AS summary, status
                    FROM nodes
                    WHERE project_uuid = CAST(:p AS uuid)
                      AND node_uuid IN (
                          SELECT DISTINCT CAST(payload->>'node_uuid' AS uuid)
                          FROM graph_changes
                          WHERE project_uuid = CAST(:p AS uuid)
                            AND change_id > :since_id
                            AND payload ? 'node_uuid'
                      )
                    LIMIT 15
                    """
                ),
                {"p": p_str, "since_id": last_gardened_change_id},
            )
        ).mappings().all()

        if agreed_rows and recent_rows and await _consume_garden_llm_slot(
            session, llm_calls_used=llm_calls_used, max_llm_calls=llm_cap
        ):
            llm_calls_used += 1
            try:
                mdl = medium_model or build_chat_model(
                    resolve_model(tier="medium", set_name=active_managed_set()),
                    reasoning=False,
                )
                structured = mdl.with_structured_output(_GardenContradictionReport)
                agreed_block = "\n".join(
                    f"- [{r['node_uuid']}] ({r['type']}) {r['name']}: {r['summary']}" for r in agreed_rows
                )
                recent_block = "\n".join(
                    f"- [{r['node_uuid']}] ({r['type']}, {r['status']}) {r['name']}: {r['summary']}"
                    for r in recent_rows
                )
                raw_report = await call_with_retries(
                    lambda: structured.ainvoke(
                        [
                            SystemMessage(
                                content=(
                                    "Compare recently updated project graph nodes against agreed Decisions and Constraints. "
                                    "Return ONLY genuine logical contradictions or supersessions between distinct node UUIDs."
                                )
                            ),
                            HumanMessage(
                                content=f"Agreed Nodes:\n{agreed_block}\n\nRecently Updated Nodes:\n{recent_block}"
                            ),
                        ]
                    )
                )
                report = (
                    raw_report
                    if isinstance(raw_report, _GardenContradictionReport)
                    else _GardenContradictionReport.model_validate(raw_report)
                )
                agreed_ids = {str(r["node_uuid"]) for r in agreed_rows}
                recent_ids = {str(r["node_uuid"]) for r in recent_rows}
                for item in report.contradictions[:5]:
                    if (
                        item.agreed_node_uuid in agreed_ids
                        and item.candidate_node_uuid in recent_ids
                        and item.agreed_node_uuid != item.candidate_node_uuid
                    ):
                        c_dict = item.model_dump()
                        proposed_contradictions.append(c_dict)
                        await create_pending_proposal(
                            session,
                            project_uuid=p_str,
                            source_kind="garden_contradiction",
                            source_ref=f"garden:{latest_change_id}",
                            title="Potential contradiction detected during graph sweep",
                            summary=item.explanation[:300],
                            payload={
                                "contradiction": c_dict,
                                "nodes": [],
                                "edges": [
                                    {
                                        "src_uuid": item.candidate_node_uuid,
                                        "dst_uuid": item.agreed_node_uuid,
                                        "type": "SUPERSEDES",
                                        "scope": "partial",
                                        "aspects": [item.explanation[:120]],
                                        "quote": item.explanation[:240],
                                    }
                                ],
                            },
                            idempotency_key=f"garden:conflict:{item.candidate_node_uuid}:{item.agreed_node_uuid}",
                        )
                        await _record_audit(
                            session,
                            project_uuid=p_str,
                            action="contradiction_proposed",
                            dry_run=effective_dry_run,
                            details=c_dict,
                        )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Garden contradiction sweep failed: %s", exc)
                sweep_errors.append(f"contradiction_sweep:{exc}")

    findings_summary["contradiction_proposals"] = len(proposed_contradictions)

    # Pass 4: AuraDB sync reconciliation (skipped in dry-run)
    aura_synced = 0
    if not effective_dry_run:
        try:
            sync_res = await sync_project_to_aura_if_pending(p_str)
            aura_synced = int((sync_res or {}).get("applied", 0))
            if aura_synced > 0:
                await _record_audit(
                    session,
                    project_uuid=p_str,
                    action="aura_synced",
                    dry_run=False,
                    details={"applied": aura_synced},
                )
        except (AuraUnavailableError, Exception) as exc:  # noqa: BLE001
            logger.warning("Garden Aura sync failed for %s: %s", p_str, exc)

    # Do not advance cursor or mark 'ok' if Pass 2/3 experienced errors so changes are retried cleanly.
    next_cursor = last_gardened_change_id if (effective_dry_run or sweep_errors) else latest_change_id
    final_status = "error" if sweep_errors else "ok"
    final_error = "; ".join(sweep_errors)[:500] if sweep_errors else None
    await session.execute(
        text(
            """
            INSERT INTO graph_garden_state (
                project_uuid, last_gardened_change_id, last_gardened_at,
                last_status, last_findings, last_error, updated_at
            )
            VALUES (
                CAST(:p AS uuid), :cid, now(), :st, CAST(:findings AS jsonb), :err, now()
            )
            ON CONFLICT (project_uuid) DO UPDATE
            SET last_gardened_change_id = EXCLUDED.last_gardened_change_id,
                last_gardened_at = now(),
                last_status = EXCLUDED.last_status,
                last_findings = EXCLUDED.last_findings,
                last_error = EXCLUDED.last_error,
                updated_at = now()
            """
        ),
        {
            "p": p_str,
            "cid": next_cursor,
            "st": final_status,
            "findings": json.dumps(findings_summary, default=str),
            "err": final_error,
        },
    )
    await _record_audit(
        session,
        project_uuid=p_str,
        action="sweep_completed",
        dry_run=effective_dry_run,
        details={
            "llm_calls": llm_calls_used,
            "duplicate_proposals": len(proposed_duplicates),
            "contradiction_proposals": len(proposed_contradictions),
            "aura_synced": aura_synced,
        },
    )
    if hasattr(session, "commit"):
        await session.commit()

    return {
        "project_uuid": p_str,
        "status": "ok",
        "dry_run": effective_dry_run,
        "last_gardened_change_id": next_cursor,
        "llm_calls": llm_calls_used,
        "findings": findings_summary,
        "aura_synced": aura_synced,
    }


async def get_graph_garden_status(
    session: AsyncSession,
    *,
    project_uuid: str,
    audit_limit: int = 20,
) -> dict[str, Any]:
    """Return latest gardening cursor/findings and recent immutable audit log rows."""
    state_row = (
        await session.execute(
            text(
                """
                SELECT project_uuid, last_gardened_change_id, last_gardened_at,
                       last_status, last_findings, last_error, updated_at
                FROM graph_garden_state
                WHERE project_uuid = CAST(:p AS uuid)
                """
            ),
            {"p": str(project_uuid)},
        )
    ).mappings().first()

    audit_rows = (
        await session.execute(
            text(
                """
                SELECT audit_id, action, dry_run, details, created_at
                FROM graph_garden_audit
                WHERE project_uuid = CAST(:p AS uuid)
                ORDER BY created_at DESC
                LIMIT :lim
                """
            ),
            {"p": str(project_uuid), "lim": max(1, min(int(audit_limit), 50))},
        )
    ).mappings().all()

    state_dict: dict[str, Any]
    if state_row is None:
        state_dict = {
            "project_uuid": str(project_uuid),
            "last_gardened_change_id": 0,
            "last_gardened_at": None,
            "last_status": "idle",
            "last_findings": {},
            "last_error": None,
        }
    else:
        raw_findings = state_row.get("last_findings")
        findings = json.loads(raw_findings) if isinstance(raw_findings, str) else (raw_findings or {})
        state_dict = {
            "project_uuid": str(state_row["project_uuid"]),
            "last_gardened_change_id": int(state_row.get("last_gardened_change_id") or 0),
            "last_gardened_at": (
                state_row["last_gardened_at"].isoformat() if state_row.get("last_gardened_at") else None
            ),
            "last_status": str(state_row.get("last_status") or "idle"),
            "last_findings": findings,
            "last_error": state_row.get("last_error"),
        }

    audit_list = [
        {
            "audit_id": int(r["audit_id"]),
            "action": str(r["action"]),
            "dry_run": bool(r.get("dry_run")),
            "details": json.loads(r["details"]) if isinstance(r.get("details"), str) else (r.get("details") or {}),
            "created_at": r["created_at"].isoformat() if r.get("created_at") else None,
        }
        for r in audit_rows
    ]
    return {"state": state_dict, "audit": audit_list}


async def enqueue_due_garden_jobs(
    session: AsyncSession,
    *,
    dry_run: bool | None = None,
    limit: int = 25,
) -> list[dict[str, Any]]:
    """Find active projects with un-gardened `graph_changes` and enqueue idempotent `graph_garden` jobs."""
    rows = (
        await session.execute(
            text(
                """
                SELECT p.project_uuid::text AS project_uuid, p.created_by::text AS user_uuid,
                       MAX(gc.change_id) AS latest_change_id
                FROM projects p
                JOIN graph_changes gc ON gc.project_uuid = p.project_uuid
                LEFT JOIN graph_garden_state gs ON gs.project_uuid = p.project_uuid
                WHERE p.deleted_at IS NULL
                GROUP BY p.project_uuid, p.created_by, gs.last_gardened_change_id
                HAVING MAX(gc.change_id) > COALESCE(gs.last_gardened_change_id, 0)
                ORDER BY MAX(gc.change_id) DESC
                LIMIT :lim
                """
            ),
            {"lim": max(1, min(int(limit), 100))},
        )
    ).mappings().all()

    day_tag = datetime.now(UTC).strftime("%Y-%m-%d")
    enqueued: list[dict[str, Any]] = []
    for row in rows:
        p_uuid = str(row["project_uuid"])
        u_uuid = str(row["user_uuid"]) if row.get("user_uuid") else None
        if not u_uuid:
            continue
        job_id = await enqueue_job(
            session,
            project_uuid=p_uuid,
            user_uuid=u_uuid,
            job_type="graph_garden",
            payload={"project_uuid": p_uuid, "dry_run": dry_run, "force": False},
            idempotency_key=f"garden:{p_uuid}:{day_tag}",
        )
        enqueued.append({"project_uuid": p_uuid, "job_id": str(job_id or "")})
    return enqueued


async def run_graph_garden_job(job: dict[str, Any]) -> None:
    """Worker handler for `jobs.type == 'graph_garden'` (D025, D033)."""
    job_id = str(job["job_id"])
    payload = job.get("payload") or {}
    if isinstance(payload, str):
        payload = json.loads(payload)
    project_uuid = str(payload.get("project_uuid") or job["project_uuid"])
    dry_run = payload.get("dry_run")
    force = bool(payload.get("force", False))

    async with SessionLocal() as session:
        try:
            await set_job_stage(job_id, "sweeping")
            await run_graph_garden_sweep(
                session,
                project_uuid=project_uuid,
                dry_run=dry_run,
                force=force,
            )
            await session.commit()
            await set_job_stage(job_id, "completed")
        except Exception:
            logger.exception("Graph garden job %s failed for project %s", job_id, project_uuid)
            await session.rollback()
            raise
