"""Automatic background Knowledge Graph sync for Discovery Canvas sessions."""
from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.kc.modules.canvas.schemas import CanvasCard
from src.kc.modules.graph.aura import AuraUnavailableError
from src.kc.modules.graph.gateway import (
    ALLOWED_EDGE_TYPES,
    ALLOWED_NODE_TYPES,
    ALLOWED_STATUSES,
    NODE_TYPE_META,
    create_edge,
    create_or_merge_node,
)
from src.kc.modules.graph.read_tools import invalidate_allowed_nodes_cache
from src.kc.modules.graph.sync import sync_project_to_aura

logger = logging.getLogger(__name__)
_BG_SYNC_TASKS: set[asyncio.Task[Any]] = set()

_CANONICAL_WORD_MAP: dict[str, str] = {
    "application": "app",
    "applications": "app",
    "database": "store",
    "databases": "store",
    "datastore": "store",
    "datastores": "store",
    "db": "store",
    "storage": "store",
    "entry": "item",
    "entries": "item",
    "users": "user",
    "audience": "user",
}

_EDGE_TYPE_ALIASES: dict[str, str] = {
    "DEPENDS_ON": "RELIES_ON",
    "USES": "RELIES_ON",
    "REQUIRES": "RELIES_ON",
    "CONSTRAINS": "JUSTIFIES",
    "DRIVES": "JUSTIFIES",
    "MOTIVATES": "JUSTIFIES",
    "IMPLEMENTS": "SATISFIES",
    "FULFILLS": "SATISFIES",
    "CONTAINS": "DECOMPOSES_INTO",
    "INCLUDES": "DECOMPOSES_INTO",
    "STORES": "WRITES",
    "SAVES": "WRITES",
    "PERSISTS": "WRITES",
    "QUERIES": "READS",
    "FETCHES": "READS",
    "ANSWERS": "RESOLVES",
    "REPLACES": "SUPERSEDES",
}


def normalize_graph_node_key(name: str) -> str:
    """Canonical lexical key for deduplicating trivial variants (e.g. 'Notes Application' == 'Notes App')."""
    tokens: list[str] = re.findall(r"[a-z0-9]+", (name or "").lower())
    # Collapse two-word 'data store' into 'store'
    collapsed: list[str] = []
    i = 0
    while i < len(tokens):
        if i + 1 < len(tokens) and tokens[i] == "data" and tokens[i + 1] == "store":
            collapsed.append("store")
            i += 2
            continue
        raw_tok = tokens[i]
        tok = _CANONICAL_WORD_MAP.get(raw_tok, raw_tok)
        if len(tok) > 4 and tok.endswith("s") and not tok.endswith("ss"):
            tok = tok[:-1]
        collapsed.append(tok)
        i += 1
    return " ".join(collapsed)


def normalize_graph_edge_type(raw_type: str) -> str | None:
    """Map common LLM edge-type synonyms onto Graph Schema v1.1 `ALLOWED_EDGE_TYPES`."""
    cleaned = str(raw_type or "").strip().upper().replace(" ", "_").replace("-", "_")
    if cleaned in ALLOWED_EDGE_TYPES:
        return cleaned
    return _EDGE_TYPE_ALIASES.get(cleaned)


async def load_project_graph_summary(
    session: AsyncSession,
    *,
    project_uuid: str,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """Return existing project graph nodes so the Canvas Architect reuses names and attaches edges."""
    rows = (
        await session.execute(
            text(
                """
                SELECT name, type, status, summary
                FROM nodes
                WHERE project_uuid = :p
                ORDER BY updated_at DESC NULLS LAST, created_at DESC NULLS LAST
                LIMIT :lim
                """
            ),
            {"p": str(project_uuid), "lim": max(1, min(limit, 80))},
        )
    ).mappings().all()
    return [
        {
            "name": str(r["name"]),
            "type": str(r["type"]),
            "status": str(r.get("status") or "agreed"),
            "summary": str(r.get("summary") or "")[:120],
        }
        for r in rows
        if r.get("name")
    ]


async def _load_existing_node_map(
    session: AsyncSession,
    *,
    project_uuid: str,
) -> tuple[dict[str, str], dict[str, str]]:
    """Load exact-lower and canonical-key -> node_uuid maps for the project in ONE query."""
    rows = (
        await session.execute(
            text(
                """
                SELECT node_uuid, name, aliases
                FROM nodes
                WHERE project_uuid = :p
                """
            ),
            {"p": str(project_uuid)},
        )
    ).mappings().all()
    exact_map: dict[str, str] = {}
    canon_map: dict[str, str] = {}
    for row in rows:
        nid = str(row["node_uuid"])
        name = str(row.get("name") or "").strip()
        if name:
            exact_map[name.lower()] = nid
            ck = normalize_graph_node_key(name)
            if ck and ck not in canon_map:
                canon_map[ck] = nid
        for alias in row.get("aliases") or []:
            a = str(alias).strip()
            if a:
                exact_map.setdefault(a.lower(), nid)
                ck = normalize_graph_node_key(a)
                if ck and ck not in canon_map:
                    canon_map[ck] = nid
    return exact_map, canon_map


async def count_project_graph_nodes(session: AsyncSession, *, project_uuid: str) -> int:
    try:
        cnt = (
            await session.execute(
                text("SELECT count(*) FROM nodes WHERE project_uuid = :p"),
                {"p": str(project_uuid)},
            )
        ).scalar_one()
        return int(cnt or 0)
    except Exception:  # noqa: BLE001
        return 0


async def _best_effort_aura_sync(project_uuid: str) -> None:
    invalidate_allowed_nodes_cache(project_uuid)
    try:
        await sync_project_to_aura(str(project_uuid))
    except (AuraUnavailableError, Exception) as exc:  # noqa: BLE001
        logger.debug("Non-blocking Aura sync skipped for %s: %s", project_uuid, exc)


def _schedule_aura_sync(project_uuid: str) -> None:
    """Invalidate local cache immediately and replay AuraDB sync in the background."""
    invalidate_allowed_nodes_cache(project_uuid)
    try:
        task = asyncio.create_task(_best_effort_aura_sync(project_uuid))
    except RuntimeError:
        return
    _BG_SYNC_TASKS.add(task)
    task.add_done_callback(_BG_SYNC_TASKS.discard)


async def sync_canvas_graph_updates(
    session: AsyncSession,
    *,
    project_uuid: str,
    session_uuid: str,
    message_uuid: str | None,
    user_uuid: str | None,
    convo_uuid: str | None,
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
) -> dict[str, Any]:
    """Persist structured graph nodes and edges via `gateway.py` with `chat` canvas provenance."""
    p_str = str(project_uuid)
    ref = f"canvas:{session_uuid}:msg:{message_uuid or 'turn'}"
    existing_exact, existing_canon = await _load_existing_node_map(session, project_uuid=p_str)
    if isinstance(session, AsyncSession):
        await session.commit()
    name_to_uuid: dict[str, str] = dict(existing_exact)
    canon_to_uuid: dict[str, str] = dict(existing_canon)
    synced_nodes: list[dict[str, Any]] = []
    synced_edges: list[dict[str, Any]] = []
    warnings: list[str] = []

    prepared_nodes: list[dict[str, Any]] = []
    seen_batch_keys: set[str] = set()
    for raw_node in nodes:
        name = str(raw_node.get("name") or "").strip()
        ntype = str(raw_node.get("type") or "Requirement").strip()
        if not name or ntype not in ALLOWED_NODE_TYPES:
            warnings.append(f"Skipped invalid graph node {name!r} ({ntype!r})")
            continue
        ck = normalize_graph_node_key(name)
        if not ck or ck in seen_batch_keys:
            continue
        seen_batch_keys.add(ck)
        status = str(raw_node.get("status") or "agreed").strip().lower()
        if status not in ALLOWED_STATUSES:
            status = "agreed"
        if ntype == "Question" and status not in ("open", "resolved"):
            status = "open"
        elif ntype != "Question" and status == "resolved":
            status = "agreed"
        summary = str(raw_node.get("summary") or "").strip()
        body_text = str(raw_node.get("description") or raw_node.get("text") or "").strip()
        aliases = [str(a).strip() for a in (raw_node.get("aliases") or []) if str(a).strip()]
        existing_uuid = existing_exact.get(name.lower()) or existing_canon.get(ck)
        prepared_nodes.append(
            {
                "name": name,
                "canon_key": ck,
                "ntype": ntype,
                "status": status,
                "summary": summary,
                "body_text": body_text,
                "aliases": aliases,
                "existing_uuid": existing_uuid,
            }
        )

    # Keep concurrency bounded below Cloud Run's DB pool size (5) and skip synchronous local Torch
    # embeddings during live canvas SSE turns so CPU/GIL starvation never stalls concurrent requests.
    sem = asyncio.Semaphore(2)

    async def _upsert_one_node(item: dict[str, Any]) -> dict[str, Any] | None:
        evidence = [
            {
                "kind": "chat",
                "ref": ref,
                "excerpt": (item["summary"] or item["name"])[:240],
            }
        ]
        async with sem:
            try:
                if item["existing_uuid"]:
                    res = await create_or_merge_node(
                        project_uuid=p_str,
                        node_type=item["ntype"],
                        name=item["name"],
                        summary=item["summary"],
                        body_text=item["body_text"],
                        aliases=item["aliases"],
                        status=item["status"],
                        created_by=user_uuid,
                        convo_uuid=convo_uuid,
                        evidence=evidence,
                        action="merge_into",
                        merge_into_uuid=item["existing_uuid"],
                    )
                else:
                    # Use gateway's semantic vector similarity check before inserting a new node
                    res = await create_or_merge_node(
                        project_uuid=p_str,
                        node_type=item["ntype"],
                        name=item["name"],
                        summary=item["summary"],
                        body_text=item["body_text"],
                        aliases=item["aliases"],
                        status=item["status"],
                        created_by=user_uuid,
                        convo_uuid=convo_uuid,
                        evidence=evidence,
                        action="check",
                        skip_embedding=True,
                    )
                    if res.get("status") == "duplicate_candidates" and res.get("candidates"):
                        top_uuid = str(res["candidates"][0]["node_uuid"])
                        res = await create_or_merge_node(
                            project_uuid=p_str,
                            node_type=item["ntype"],
                            name=item["name"],
                            summary=item["summary"],
                            body_text=item["body_text"],
                            aliases=item["aliases"],
                            status=item["status"],
                            created_by=user_uuid,
                            convo_uuid=convo_uuid,
                            evidence=evidence,
                            action="merge_into",
                            merge_into_uuid=top_uuid,
                        )
                return {
                    "node_uuid": str(res["node_uuid"]),
                    "name": item["name"],
                    "canon_key": item["canon_key"],
                    "type": item["ntype"],
                    "layer": NODE_TYPE_META[item["ntype"]][0],
                    "status": item["status"],
                    "action": res.get("status"),
                }
            except Exception as exc:  # noqa: BLE001
                warnings.append(f"Node sync failed for {item['name']!r}: {exc}")
                return None

    node_results = await asyncio.gather(*(_upsert_one_node(item) for item in prepared_nodes))
    for entry in node_results:
        if entry is not None:
            name_to_uuid[entry["name"].lower()] = entry["node_uuid"]
            canon_to_uuid[entry["canon_key"]] = entry["node_uuid"]
            synced_nodes.append({k: v for k, v in entry.items() if k != "canon_key"})

    async def _upsert_one_edge(raw_edge: dict[str, Any]) -> dict[str, Any] | None:
        src_name = str(raw_edge.get("src_name") or "").strip()
        dst_name = str(raw_edge.get("dst_name") or "").strip()
        etype = normalize_graph_edge_type(str(raw_edge.get("type") or "JUSTIFIES"))
        if not src_name or not dst_name or etype is None:
            warnings.append(f"Skipped invalid edge {src_name!r} -> {dst_name!r} ({raw_edge.get('type')!r})")
            return None

        src_uuid = name_to_uuid.get(src_name.lower()) or canon_to_uuid.get(normalize_graph_node_key(src_name))
        dst_uuid = name_to_uuid.get(dst_name.lower()) or canon_to_uuid.get(normalize_graph_node_key(dst_name))
        if not src_uuid or not dst_uuid or src_uuid == dst_uuid:
            warnings.append(f"Could not resolve endpoints for edge {src_name!r} -> {dst_name!r}")
            return None

        scope_val = raw_edge.get("scope")
        if etype == "SUPERSEDES" and scope_val not in ("full", "partial"):
            scope_val = "full"
        elif scope_val not in ("full", "partial"):
            scope_val = None

        async with sem:
            try:
                eres = await create_edge(
                    project_uuid=p_str,
                    src_node=src_uuid,
                    dst_node=dst_uuid,
                    edge_type=etype,
                    scope=scope_val,
                    aspects=list(raw_edge.get("aspects") or []),
                    status="agreed",
                    actor_user=user_uuid,
                    convo_uuid=convo_uuid,
                    evidence=[{"kind": "chat", "ref": ref, "excerpt": f"{src_name} {etype} {dst_name}"}],
                )
                return {"edge_uuid": str(eres["edge_uuid"]), "type": etype}
            except Exception as exc:  # noqa: BLE001
                warnings.append(f"Edge sync failed ({src_name} -> {dst_name}): {exc}")
                return None

    edge_results = await asyncio.gather(*(_upsert_one_edge(e) for e in edges))
    synced_edges.extend(entry for entry in edge_results if entry is not None)

    if synced_nodes or synced_edges:
        _schedule_aura_sync(p_str)

    total_nodes = await count_project_graph_nodes(session, project_uuid=p_str)
    return {
        "synced_nodes": synced_nodes,
        "synced_edges": synced_edges,
        "total_nodes": total_nodes,
        "warnings": warnings,
    }


async def sync_card_action_to_graph(
    session: AsyncSession,
    *,
    project_uuid: str,
    session_uuid: str,
    user_uuid: str | None,
    convo_uuid: str | None,
    card: CanvasCard,
    action: str,
    option_id: str | None = None,
) -> dict[str, Any]:
    """Commit immediate Why-layer graph decisions when a user Adopts or Skips a canvas card."""
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []

    if card.kind == "tradeoff" and card.tradeoff_options:
        if action == "adopt":
            chosen = next(
                (o for o in card.tradeoff_options if o.id == option_id),
                card.tradeoff_options[0],
            )
            decision_name = f"{card.title}: {chosen.name}"
            nodes.append(
                {
                    "name": decision_name,
                    "type": "Decision",
                    "status": "agreed",
                    "summary": f"Selected {chosen.name} ({chosen.cost_tier or 'standard tier'}) for {card.category or card.title}.",
                    "description": f"Pros: {'; '.join(chosen.pros)}. Cons: {'; '.join(chosen.cons)}.",
                }
            )
            for opt in card.tradeoff_options:
                if opt.id != chosen.id:
                    alt_name = f"{card.title}: {opt.name}"
                    nodes.append(
                        {
                            "name": alt_name,
                            "type": "Alternative",
                            "status": "rejected",
                            "summary": f"Evaluated and rejected in favor of {chosen.name}.",
                            "description": f"Pros: {'; '.join(opt.pros)}. Cons: {'; '.join(opt.cons)}.",
                        }
                    )
                    edges.append({"src_name": alt_name, "dst_name": decision_name, "type": "REJECTED_FOR"})
        elif action == "skip":
            nodes.append(
                {
                    "name": card.title,
                    "type": "Question",
                    "status": "open",
                    "summary": f"User skipped trade-off selection for {card.title}; revisit before build.",
                }
            )

    elif card.kind == "inspiration":
        if action == "adopt":
            nodes.append(
                {
                    "name": f"UI Pattern: {card.title}",
                    "type": "Decision",
                    "status": "agreed",
                    "summary": card.why_it_fits or card.summary or f"Adopted {card.title} ({card.source_library or 'UI reference'}).",
                    "description": f"Source: {card.source_library or 'Web'} | URL: {card.url or 'N/A'}",
                }
            )
        elif action == "skip":
            nodes.append(
                {
                    "name": f"UI Pattern: {card.title}",
                    "type": "Alternative",
                    "status": "rejected",
                    "summary": f"Skipped UI inspiration {card.title}.",
                }
            )

    elif card.kind == "analogy" and action == "adopt":
        chosen = next(
            (o for o in card.analogy_options if o.id == option_id),
            card.analogy_options[0] if card.analogy_options else None,
        )
        label = chosen.label if chosen else (card.reference_product or card.title)
        nodes.append(
            {
                "name": f"UX Model: {label}",
                "type": "Requirement",
                "status": "agreed",
                "summary": (chosen.description if chosen else card.summary) or card.title,
                "description": f"Reference analogy: {chosen.reference_product if chosen else card.reference_product or ''}",
            }
        )

    if not nodes:
        return {"synced_nodes": [], "synced_edges": [], "total_nodes": await count_project_graph_nodes(session, project_uuid=project_uuid), "warnings": []}

    return await sync_canvas_graph_updates(
        session,
        project_uuid=project_uuid,
        session_uuid=session_uuid,
        message_uuid=card.message_uuid,
        user_uuid=user_uuid,
        convo_uuid=convo_uuid,
        nodes=nodes,
        edges=edges,
    )


async def update_project_graph_node(
    session: AsyncSession,
    *,
    project_uuid: str,
    node_uuid: str,
    user_uuid: str | None,
    name: str | None = None,
    summary: str | None = None,
    status: str | None = None,
) -> dict[str, Any]:
    """Update a captured Knowledge Graph node's name, summary, or status and queue AuraDB sync."""
    p_str = str(project_uuid)
    n_str = str(node_uuid)
    existing = (
        await session.execute(
            text(
                """
                SELECT node_uuid, type, role, layer, name, summary, status, aliases
                FROM nodes
                WHERE project_uuid = :p AND node_uuid = :n
                """
            ),
            {"p": p_str, "n": n_str},
        )
    ).mappings().first()
    if existing is None:
        raise LookupError("Graph node not found")

    next_name = name.strip() if name is not None else str(existing["name"])
    next_summary = summary.strip() if summary is not None else str(existing["summary"] or "")
    next_status = status if status is not None else str(existing["status"] or "agreed")
    if next_status not in ALLOWED_STATUSES:
        raise ValueError(f"Invalid status: {next_status}")

    await session.execute(
        text(
            """
            UPDATE nodes
            SET name = :name, summary = :summary, status = :status, updated_at = now()
            WHERE project_uuid = :p AND node_uuid = :n
            """
        ),
        {
            "p": p_str,
            "n": n_str,
            "name": next_name,
            "summary": next_summary,
            "status": next_status,
        },
    )
    change_payload = {
        "node_uuid": n_str,
        "project_uuid": p_str,
        "type": existing["type"],
        "role": existing["role"],
        "layer": existing["layer"],
        "name": next_name,
        "status": next_status,
        "aliases": list(existing.get("aliases") or []),
    }
    await session.execute(
        text(
            """
            INSERT INTO graph_changes (project_uuid, op, payload, actor_user)
            VALUES (:p, 'upsert_node', CAST(:payload AS jsonb), :u)
            """
        ),
        {"p": p_str, "payload": json.dumps(change_payload), "u": user_uuid},
    )
    await session.commit()
    _schedule_aura_sync(p_str)
    return {
        "node_uuid": n_str,
        "name": next_name,
        "summary": next_summary,
        "status": next_status,
    }


async def delete_project_graph_node(
    session: AsyncSession,
    *,
    project_uuid: str,
    node_uuid: str,
    user_uuid: str | None,
) -> dict[str, Any]:
    """Delete a Knowledge Graph node, cascade its edges/evidence links, and queue AuraDB deletion."""
    p_str = str(project_uuid)
    n_str = str(node_uuid)
    existing = (
        await session.execute(
            text("SELECT node_uuid FROM nodes WHERE project_uuid = :p AND node_uuid = :n"),
            {"p": p_str, "n": n_str},
        )
    ).scalar_one_or_none()
    if existing is None:
        raise LookupError("Graph node not found")

    edge_rows = (
        await session.execute(
            text("SELECT edge_uuid FROM edges WHERE project_uuid = :p AND (src_node = :n OR dst_node = :n)"),
            {"p": p_str, "n": n_str},
        )
    ).scalars().all()
    edge_ids = [str(eid) for eid in edge_rows]

    if edge_ids:
        await session.execute(
            text("DELETE FROM node_evidence WHERE edge_uuid = ANY(CAST(:eids AS uuid[]))"),
            {"eids": edge_ids},
        )
        await session.execute(
            text("DELETE FROM edges WHERE project_uuid = :p AND edge_uuid = ANY(CAST(:eids AS uuid[]))"),
            {"p": p_str, "eids": edge_ids},
        )
    await session.execute(
        text("DELETE FROM node_evidence WHERE node_uuid = :n"),
        {"n": n_str},
    )
    await session.execute(
        text("DELETE FROM nodes WHERE project_uuid = :p AND node_uuid = :n"),
        {"p": p_str, "n": n_str},
    )
    await session.execute(
        text(
            """
            INSERT INTO graph_changes (project_uuid, op, payload, actor_user)
            VALUES (:p, 'delete_node', CAST(:payload AS jsonb), :u)
            """
        ),
        {"p": p_str, "payload": json.dumps({"node_uuid": n_str, "project_uuid": p_str}), "u": user_uuid},
    )
    await session.commit()
    _schedule_aura_sync(p_str)
    return {"deleted": True, "node_uuid": n_str, "deleted_edges": len(edge_ids)}
