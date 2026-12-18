"""Event-driven Knowledge Graph curation triggers and persistent pending proposal queue (D033).

Preserves D011/D017 safety boundaries: automated triggers NEVER silently overwrite agreed
Decisions or Constraints. Instead, they enqueue idempotent pending proposals into `graph_proposals`
for explicit user review and approval (or dismissal).
"""
from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Any, Literal

from langchain_core.language_models.chat_models import BaseChatModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.kc.core.llm import scrub_secrets
from src.kc.modules.graph.aura import AuraUnavailableError
from src.kc.modules.graph.gateway import (
    ALLOWED_EDGE_TYPES,
    ALLOWED_NODE_TYPES,
    create_or_merge_node,
)
from src.kc.modules.graph.proposals import (
    approve_graph_proposal,
    propose_from_conversation,
)
from src.kc.modules.graph.read_tools import invalidate_allowed_nodes_cache
from src.kc.modules.graph.sync import sync_project_to_aura

logger = logging.getLogger(__name__)

ProposalSourceKind = Literal[
    "research",
    "compaction",
    "artifact",
    "chat_tool",
    "upload_conflict",
    "garden_duplicate",
    "garden_contradiction",
    "canvas",
]


def _iso_ts(val: Any) -> str | None:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.isoformat()
    return str(val)


def _serialize_proposal_row(row: Any) -> dict[str, Any]:
    raw_payload = row.get("payload")
    if isinstance(raw_payload, str):
        try:
            payload = json.loads(raw_payload)
        except ValueError:
            payload = {}
    elif isinstance(raw_payload, dict):
        payload = dict(raw_payload)
    else:
        payload = {}
    return {
        "proposal_uuid": str(row["proposal_uuid"]),
        "project_uuid": str(row["project_uuid"]),
        "source_kind": str(row["source_kind"]),
        "source_ref": str(row.get("source_ref") or ""),
        "title": str(row["title"]),
        "summary": str(row.get("summary") or ""),
        "payload": payload,
        "status": str(row.get("status") or "pending"),
        "created_by": str(row["created_by"]) if row.get("created_by") else None,
        "reviewed_by": str(row["reviewed_by"]) if row.get("reviewed_by") else None,
        "idempotency_key": row.get("idempotency_key"),
        "created_at": _iso_ts(row.get("created_at")),
        "reviewed_at": _iso_ts(row.get("reviewed_at")),
    }


async def create_pending_proposal(
    session: AsyncSession,
    *,
    project_uuid: str,
    source_kind: ProposalSourceKind,
    source_ref: str,
    title: str,
    summary: str,
    payload: dict[str, Any],
    created_by: str | None = None,
    idempotency_key: str | None = None,
) -> dict[str, Any] | None:
    """Persist an idempotent pending graph proposal into `graph_proposals`."""
    clean_title = scrub_secrets((title or "").strip())[:160]
    clean_summary = scrub_secrets((summary or "").strip())[:600]
    if not clean_title:
        return None
    safe_payload = json.loads(scrub_secrets(json.dumps(payload, default=str)))

    row = (
        await session.execute(
            text(
                """
                INSERT INTO graph_proposals (
                    project_uuid, source_kind, source_ref, title, summary,
                    payload, status, created_by, idempotency_key
                )
                VALUES (
                    CAST(:p AS uuid), :kind, :ref, :title, :summary,
                    CAST(:payload AS jsonb), 'pending', CAST(:u AS uuid), :ikey
                )
                ON CONFLICT (idempotency_key) DO NOTHING
                RETURNING proposal_uuid, project_uuid, source_kind, source_ref, title, summary,
                          payload, status, created_by, reviewed_by, idempotency_key, created_at, reviewed_at
                """
            ),
            {
                "p": str(project_uuid),
                "kind": source_kind,
                "ref": str(source_ref or "")[:240],
                "title": clean_title,
                "summary": clean_summary,
                "payload": json.dumps(safe_payload),
                "u": str(created_by) if created_by else None,
                "ikey": idempotency_key,
            },
        )
    ).mappings().first()

    if row is not None:
        return _serialize_proposal_row(row)

    if idempotency_key:
        existing = (
            await session.execute(
                text(
                    """
                    SELECT proposal_uuid, project_uuid, source_kind, source_ref, title, summary,
                           payload, status, created_by, reviewed_by, idempotency_key, created_at, reviewed_at
                    FROM graph_proposals
                    WHERE idempotency_key = :ikey
                    """
                ),
                {"ikey": idempotency_key},
            )
        ).mappings().first()
        if existing is not None:
            return _serialize_proposal_row(existing)
    return None


async def list_pending_proposals(
    session: AsyncSession,
    *,
    project_uuid: str,
    status: Literal["pending", "approved", "dismissed", "all"] = "pending",
    limit: int = 50,
) -> list[dict[str, Any]]:
    """List graph proposals for a project filtered by status."""
    clamped_limit = max(1, min(int(limit), 100))
    if status == "all":
        rows = (
            await session.execute(
                text(
                    """
                    SELECT proposal_uuid, project_uuid, source_kind, source_ref, title, summary,
                           payload, status, created_by, reviewed_by, idempotency_key, created_at, reviewed_at
                    FROM graph_proposals
                    WHERE project_uuid = CAST(:p AS uuid)
                    ORDER BY created_at DESC
                    LIMIT :lim
                    """
                ),
                {"p": str(project_uuid), "lim": clamped_limit},
            )
        ).mappings().all()
    else:
        rows = (
            await session.execute(
                text(
                    """
                    SELECT proposal_uuid, project_uuid, source_kind, source_ref, title, summary,
                           payload, status, created_by, reviewed_by, idempotency_key, created_at, reviewed_at
                    FROM graph_proposals
                    WHERE project_uuid = CAST(:p AS uuid) AND status = :st
                    ORDER BY created_at DESC
                    LIMIT :lim
                    """
                ),
                {"p": str(project_uuid), "st": status, "lim": clamped_limit},
            )
        ).mappings().all()
    return [_serialize_proposal_row(r) for r in rows]


async def _apply_duplicate_merge(
    session: AsyncSession,
    *,
    project_uuid: str,
    user_uuid: str,
    merge_spec: dict[str, Any],
) -> dict[str, Any]:
    """Merge a duplicate node into its canonical target node and re-point edges/evidence."""
    keep_uuid = str(merge_spec.get("keep_uuid") or "").strip()
    drop_uuid = str(merge_spec.get("drop_uuid") or "").strip()
    if not keep_uuid or not drop_uuid or keep_uuid == drop_uuid:
        raise ValueError("Invalid duplicate merge specification")

    drop_row = (
        await session.execute(
            text(
                """
                SELECT node_uuid, type, name, summary, text, aliases
                FROM nodes
                WHERE project_uuid = CAST(:p AS uuid) AND node_uuid = CAST(:d AS uuid)
                """
            ),
            {"p": str(project_uuid), "d": drop_uuid},
        )
    ).mappings().first()
    if drop_row is None:
        return {"merged": False, "reason": "duplicate_node_missing"}

    merged_aliases = [str(drop_row["name"])] + [
        str(a) for a in (drop_row.get("aliases") or []) if str(a).strip()
    ]
    await create_or_merge_node(
        project_uuid=str(project_uuid),
        node_type=str(drop_row["type"]),
        name=str(merge_spec.get("keep_name") or drop_row["name"]),
        summary=str(drop_row.get("summary") or ""),
        body_text=str(drop_row.get("text") or ""),
        aliases=merged_aliases,
        created_by=str(user_uuid),
        action="merge_into",
        merge_into_uuid=keep_uuid,
    )

    # Re-point non-self edges and log upsert_edge changes so AuraDB preserves re-pointed edges before delete_node.
    repointed_src = (
        await session.execute(
            text(
                """
                UPDATE edges
                SET src_node = CAST(:keep AS uuid)
                WHERE project_uuid = CAST(:p AS uuid)
                  AND src_node = CAST(:drop AS uuid)
                  AND dst_node <> CAST(:keep AS uuid)
                RETURNING edge_uuid, src_node, dst_node, type, kind, scope, aspects, status
                """
            ),
            {"keep": keep_uuid, "drop": drop_uuid, "p": str(project_uuid)},
        )
    ).mappings().all()
    repointed_dst = (
        await session.execute(
            text(
                """
                UPDATE edges
                SET dst_node = CAST(:keep AS uuid)
                WHERE project_uuid = CAST(:p AS uuid)
                  AND dst_node = CAST(:drop AS uuid)
                  AND src_node <> CAST(:keep AS uuid)
                RETURNING edge_uuid, src_node, dst_node, type, kind, scope, aspects, status
                """
            ),
            {"keep": keep_uuid, "drop": drop_uuid, "p": str(project_uuid)},
        )
    ).mappings().all()
    for er in [*repointed_src, *repointed_dst]:
        await session.execute(
            text(
                """
                INSERT INTO graph_changes (project_uuid, op, payload, actor_user)
                VALUES (CAST(:p AS uuid), 'upsert_edge', CAST(:payload AS jsonb), CAST(:u AS uuid))
                """
            ),
            {
                "p": str(project_uuid),
                "payload": json.dumps(
                    {
                        "edge_uuid": str(er["edge_uuid"]),
                        "project_uuid": str(project_uuid),
                        "src_node": str(er["src_node"]),
                        "dst_node": str(er["dst_node"]),
                        "type": str(er["type"]),
                        "kind": er.get("kind"),
                        "scope": er.get("scope"),
                        "aspects": list(er.get("aspects") or []),
                        "status": str(er.get("status") or "active"),
                    }
                ),
                "u": str(user_uuid),
            },
        )
    await session.execute(
        text(
            """
            DELETE FROM edges
            WHERE project_uuid = CAST(:p AS uuid)
              AND (src_node = CAST(:drop AS uuid) OR dst_node = CAST(:drop AS uuid))
            """
        ),
        {"drop": drop_uuid, "p": str(project_uuid)},
    )
    await session.execute(
        text(
            """
            INSERT INTO node_evidence (node_uuid, evidence_id)
            SELECT CAST(:keep AS uuid), evidence_id
            FROM node_evidence
            WHERE node_uuid = CAST(:drop AS uuid)
            ON CONFLICT DO NOTHING
            """
        ),
        {"keep": keep_uuid, "drop": drop_uuid},
    )
    await session.execute(
        text("DELETE FROM node_evidence WHERE node_uuid = CAST(:drop AS uuid)"),
        {"drop": drop_uuid},
    )
    await session.execute(
        text(
            """
            DELETE FROM nodes
            WHERE project_uuid = CAST(:p AS uuid) AND node_uuid = CAST(:drop AS uuid)
            """
        ),
        {"p": str(project_uuid), "drop": drop_uuid},
    )
    await session.execute(
        text(
            """
            INSERT INTO graph_changes (project_uuid, op, payload, actor_user)
            VALUES (CAST(:p AS uuid), 'delete_node', CAST(:payload AS jsonb), CAST(:u AS uuid))
            """
        ),
        {
            "p": str(project_uuid),
            "payload": json.dumps({"node_uuid": drop_uuid, "project_uuid": str(project_uuid)}),
            "u": str(user_uuid),
        },
    )
    invalidate_allowed_nodes_cache(str(project_uuid))
    return {"merged": True, "keep_uuid": keep_uuid, "drop_uuid": drop_uuid, "needs_aura_sync": True}


async def resolve_pending_proposal(
    session: AsyncSession,
    *,
    project_uuid: str,
    proposal_uuid: str,
    user_uuid: str,
    decision: Literal["approve", "dismiss"],
) -> dict[str, Any]:
    """Approve (committing nodes/edges or duplicate merge) or dismiss a pending graph proposal."""
    row = (
        await session.execute(
            text(
                """
                SELECT proposal_uuid, project_uuid, source_kind, source_ref, title, summary,
                       payload, status, created_by, reviewed_by, idempotency_key, created_at, reviewed_at
                FROM graph_proposals
                WHERE project_uuid = CAST(:p AS uuid) AND proposal_uuid = CAST(:id AS uuid)
                """
            ),
            {"p": str(project_uuid), "id": str(proposal_uuid)},
        )
    ).mappings().first()
    if row is None:
        raise LookupError("Graph proposal not found")

    proposal = _serialize_proposal_row(row)
    if proposal["status"] != "pending":
        return {"proposal": proposal, "already_resolved": True}

    commit_result: dict[str, Any] | None = None
    next_status: Literal["approved", "dismissed"] = "dismissed"
    if decision == "approve":
        next_status = "approved"
        payload = proposal["payload"]
        if isinstance(payload.get("merge"), dict):
            commit_result = await _apply_duplicate_merge(
                session,
                project_uuid=str(project_uuid),
                user_uuid=str(user_uuid),
                merge_spec=payload["merge"],
            )
        else:
            nodes = [n for n in (payload.get("nodes") or []) if isinstance(n, dict)]
            edges = [e for e in (payload.get("edges") or []) if isinstance(e, dict)]
            if nodes or edges:
                commit_result = await approve_graph_proposal(
                    project_uuid=str(project_uuid),
                    user_uuid=str(user_uuid),
                    convo_uuid=payload.get("convo_uuid"),
                    message_uuid=payload.get("message_uuid"),
                    nodes=nodes,
                    edges=edges,
                )

    updated = (
        await session.execute(
            text(
                """
                UPDATE graph_proposals
                SET status = :st,
                    reviewed_by = CAST(:u AS uuid),
                    reviewed_at = now()
                WHERE proposal_uuid = CAST(:id AS uuid)
                RETURNING proposal_uuid, project_uuid, source_kind, source_ref, title, summary,
                          payload, status, created_by, reviewed_by, idempotency_key, created_at, reviewed_at
                """
            ),
            {"st": next_status, "u": str(user_uuid), "id": str(proposal_uuid)},
        )
    ).mappings().first()
    if hasattr(session, "commit"):
        await session.commit()

    # Sync Aura strictly AFTER session.commit() so the fresh sync session sees the committed merge changes.
    if isinstance(commit_result, dict) and commit_result.pop("needs_aura_sync", False):
        synced = 0
        try:
            sync_res = await sync_project_to_aura(str(project_uuid))
            synced = int(sync_res.get("applied", 0))
        except AuraUnavailableError as exc:
            logger.warning("Aura sync deferred after duplicate merge for %s: %s", project_uuid, exc)
        commit_result["aura_synced"] = synced

    return {
        "proposal": _serialize_proposal_row(updated) if updated is not None else {**proposal, "status": next_status},
        "commit_result": commit_result,
        "already_resolved": False,
    }


# ---------------------------------------------------------------------------
# Event-Driven Curation Triggers (D033 §1)
# ---------------------------------------------------------------------------


async def curate_from_research_run(
    session: AsyncSession,
    *,
    project_uuid: str,
    run_uuid: str,
    user_uuid: str | None,
    question: str,
    report: dict[str, Any],
) -> dict[str, Any] | None:
    """Trigger 1: Convert verified Deep Research findings into a pending graph proposal."""
    if not isinstance(report, dict):
        return None
    title = str(report.get("title") or question or "Deep Research Findings").strip()[:120]
    exec_summary = str(report.get("executive_summary") or "").strip()
    sections = report.get("sections") or []
    evidence_gaps = report.get("evidence_gaps") or []

    proposed_nodes: list[dict[str, Any]] = []
    if exec_summary:
        proposed_nodes.append(
            {
                "name": title[:80],
                "type": "Decision",
                "status": "open",
                "summary": exec_summary[:280],
                "description": exec_summary[:1000],
                "quote": exec_summary[:240],
            }
        )
    for sec in sections[:6]:
        if not isinstance(sec, dict):
            continue
        heading = str(sec.get("heading") or "").strip()
        sentences = sec.get("sentences") or []
        first_txt = ""
        for sent in sentences:
            if isinstance(sent, dict) and str(sent.get("text") or "").strip():
                first_txt = str(sent["text"]).strip()
                break
        if heading and first_txt:
            proposed_nodes.append(
                {
                    "name": heading[:80],
                    "type": "Requirement",
                    "status": "open",
                    "summary": first_txt[:260],
                    "description": first_txt[:800],
                    "quote": first_txt[:240],
                }
            )
    for gap in evidence_gaps[:3]:
        gap_txt = str(gap.get("gap") if isinstance(gap, dict) else gap).strip()
        if gap_txt:
            proposed_nodes.append(
                {
                    "name": f"Open Gap: {gap_txt[:60]}",
                    "type": "Question",
                    "status": "open",
                    "summary": gap_txt[:260],
                    "quote": gap_txt[:240],
                }
            )

    if not proposed_nodes:
        return None

    return await create_pending_proposal(
        session,
        project_uuid=str(project_uuid),
        source_kind="research",
        source_ref=f"research:{run_uuid}",
        title=f"Deep Research: {title}",
        summary=f"{len(proposed_nodes)} verified finding(s) ready to review and commit to the Knowledge Graph.",
        payload={"run_uuid": str(run_uuid), "nodes": proposed_nodes, "edges": []},
        created_by=user_uuid,
        idempotency_key=f"research:{run_uuid}",
    )


async def curate_from_compaction(
    session: AsyncSession,
    *,
    project_uuid: str,
    convo_uuid: str,
    aged_out_messages: list[dict[str, Any]],
    watermark_iso: str,
    user_uuid: str | None = None,
    model: BaseChatModel | str | None = None,
) -> dict[str, Any] | None:
    """Trigger 2: Extract graph proposals from newly aged-out turns at the compaction boundary."""
    if len(aged_out_messages) < 2:
        return None
    lines: list[str] = []
    for msg in aged_out_messages[-24:]:
        role = "User" if str(msg.get("type") or "").lower() in ("human", "user") else "Assistant"
        body = " ".join(str(msg.get("content") or "").split())[:500]
        if body:
            lines.append(f"{role}: {body}")
    transcript = "\n".join(lines).strip()
    if len(transcript) < 60:
        return None

    extracted = await propose_from_conversation(
        project_uuid=str(project_uuid),
        convo_uuid=str(convo_uuid),
        transcript_text=transcript,
        model=model,
    )
    nodes = extracted.get("proposed_nodes") or []
    edges = extracted.get("proposed_edges") or []
    if not nodes and not edges:
        return None

    return await create_pending_proposal(
        session,
        project_uuid=str(project_uuid),
        source_kind="compaction",
        source_ref=f"convo:{convo_uuid}",
        title=f"Conversation Decisions ({len(nodes)} node{'s' if len(nodes) != 1 else ''})",
        summary=f"Extracted from {len(aged_out_messages)} compacted chat turns before context rollover.",
        payload={"convo_uuid": str(convo_uuid), "nodes": nodes, "edges": edges},
        created_by=user_uuid,
        idempotency_key=f"compaction:{convo_uuid}:{watermark_iso}",
    )


async def curate_from_artifact(
    session: AsyncSession,
    *,
    project_uuid: str,
    artifact_uuid: str,
    version: int,
    title: str,
    artifact_type: str,
    content: str,
    user_uuid: str | None = None,
    model: BaseChatModel | str | None = None,
) -> dict[str, Any] | None:
    """Trigger 3: Extract graph proposals when an artifact is finalized or promoted to the KB."""
    clean_body = (content or "").strip()
    if len(clean_body) < 80:
        return None
    excerpt = f"Artifact ({artifact_type}): {title}\n\n{clean_body[:6000]}"
    extracted = await propose_from_conversation(
        project_uuid=str(project_uuid),
        convo_uuid=str(artifact_uuid),
        transcript_text=excerpt,
        model=model,
    )
    nodes = extracted.get("proposed_nodes") or []
    edges = extracted.get("proposed_edges") or []
    if not nodes and not edges:
        return None

    return await create_pending_proposal(
        session,
        project_uuid=str(project_uuid),
        source_kind="artifact",
        source_ref=f"artifact:{artifact_uuid}:v{version}",
        title=f"Artifact: {title[:100]}",
        summary=f"Extracted {len(nodes)} entity proposal(s) from finalized {artifact_type} v{version}.",
        payload={
            "artifact_uuid": str(artifact_uuid),
            "version": int(version),
            "nodes": nodes,
            "edges": edges,
        },
        created_by=user_uuid,
        idempotency_key=f"artifact:{artifact_uuid}:v{version}",
    )


async def curate_from_upload_conflicts(
    session: AsyncSession,
    *,
    project_uuid: str,
    doc_uuid: str,
    conflicts: list[dict[str, Any]],
    user_uuid: str | None = None,
) -> dict[str, Any] | None:
    """Trigger 5: Persist upload contradiction findings into the pending proposal review queue."""
    valid = [c for c in conflicts if isinstance(c, dict) and c.get("node_uuid")]
    if not valid:
        return None
    high_cnt = sum(1 for c in valid if str(c.get("severity") or "").lower() == "high")
    proposed_nodes = [
        {
            "name": f"Conflict: {str(c.get('node_name') or c['node_uuid'])[:64]}",
            "type": "Question",
            "status": "open",
            "summary": str(c.get("explanation") or "Potential contradiction with uploaded document.")[:280],
            "quote": str(c.get("explanation") or "")[:240],
        }
        for c in valid[:5]
    ]
    return await create_pending_proposal(
        session,
        project_uuid=str(project_uuid),
        source_kind="upload_conflict",
        source_ref=f"doc:{doc_uuid}",
        title=f"Upload Conflict Check ({len(valid)} finding{'s' if len(valid) != 1 else ''})",
        summary=f"Detected {len(valid)} potential conflict(s) ({high_cnt} high severity) against agreed nodes.",
        payload={"doc_uuid": str(doc_uuid), "conflicts": valid, "nodes": proposed_nodes, "edges": []},
        created_by=user_uuid,
        idempotency_key=f"conflict:{doc_uuid}",
    )


def normalize_chat_tool_proposal_items(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Validate candidate nodes/edges passed to the gated `propose_graph_update` chat tool."""
    clean_nodes: list[dict[str, Any]] = []
    for raw in nodes[:8]:
        if not isinstance(raw, dict):
            continue
        name = str(raw.get("name") or "").strip()[:120]
        n_type = str(raw.get("type") or "Decision").strip()
        if not name or n_type not in ALLOWED_NODE_TYPES:
            continue
        summary = str(raw.get("summary") or name).strip()[:300]
        clean_nodes.append(
            {
                "name": name,
                "type": n_type,
                "status": str(raw.get("status") or ("open" if n_type == "Question" else "agreed")).strip().lower(),
                "summary": summary,
                "description": str(raw.get("description") or summary).strip()[:800],
                "quote": str(raw.get("quote") or summary).strip()[:280],
            }
        )
    clean_edges: list[dict[str, Any]] = []
    for raw_e in (edges or [])[:12]:
        if not isinstance(raw_e, dict):
            continue
        e_type = str(raw_e.get("type") or "").strip().upper()
        src = str(raw_e.get("src_name") or "").strip()
        dst = str(raw_e.get("dst_name") or "").strip()
        if not src or not dst or src.lower() == dst.lower() or e_type not in ALLOWED_EDGE_TYPES:
            continue
        clean_edges.append(
            {
                "src_name": src,
                "dst_name": dst,
                "type": e_type,
                "quote": str(raw_e.get("quote") or f"{src} {e_type} {dst}")[:240],
            }
        )
    return clean_nodes, clean_edges
