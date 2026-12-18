"""Sync worker and full replay from Postgres source-of-truth to Neo4j AuraDB (D003, D017).

AuraDB holds ONLY the graph structure (nodes + edges); node descriptions (`summary`, `text`)
and `evidence` stay in Postgres.
"""
from __future__ import annotations

from typing import Any, cast

from sqlalchemy import text

from src.kc.core.config import settings
from src.kc.core.db import SessionLocal
from src.kc.modules.graph.aura import AuraUnavailableError, get_driver
from src.kc.modules.graph.gateway import ALLOWED_EDGE_TYPES

UPSERT_NODE_CYPHER = """
MERGE (n:Node {project_uuid: $project_uuid, node_uuid: $node_uuid})
SET n.type = $type,
    n.role = $role,
    n.layer = $layer,
    n.name = $name,
    n.status = $status,
    n.aliases = $aliases
REMOVE n.summary, n.text, n.source_doc_uuids
"""

BATCH_UPSERT_NODES_CYPHER = """
UNWIND $rows AS row
MERGE (n:Node {project_uuid: row.project_uuid, node_uuid: row.node_uuid})
SET n.type = row.type,
    n.role = row.role,
    n.layer = row.layer,
    n.name = row.name,
    n.status = row.status,
    n.aliases = row.aliases
REMOVE n.summary, n.text, n.source_doc_uuids
"""

DELETE_NODE_CYPHER = """
MATCH (n:Node {node_uuid: $node_uuid, project_uuid: $project_uuid})
DETACH DELETE n
"""

DELETE_EDGE_CYPHER = """
MATCH (:Node {project_uuid: $project_uuid})-[r {edge_uuid: $edge_uuid}]->(:Node {project_uuid: $project_uuid})
DELETE r
"""

DELETE_PROJECT_CYPHER = """
MATCH (n:Node {project_uuid: $project_uuid})
DETACH DELETE n
"""


def _edge_cypher(rel_type: str) -> str:
    if rel_type not in ALLOWED_EDGE_TYPES:
        raise ValueError(f"Refusing to sync unsupported edge type to AuraDB: {rel_type!r}")
    safe_rel = rel_type
    return f"""
    MATCH (s:Node {{node_uuid: $src_node, project_uuid: $project_uuid}})
    MATCH (d:Node {{node_uuid: $dst_node, project_uuid: $project_uuid}})
    MERGE (s)-[r:{safe_rel} {{edge_uuid: $edge_uuid}}]->(d)
    SET r.project_uuid = $project_uuid,
        r.type = $type,
        r.kind = $kind,
        r.scope = $scope,
        r.aspects = $aspects,
        r.status = $status
    """


def _batch_edge_cypher(rel_type: str) -> str:
    if rel_type not in ALLOWED_EDGE_TYPES:
        raise ValueError(f"Refusing to batch-sync unsupported edge type to AuraDB: {rel_type!r}")
    safe_rel = rel_type
    return f"""
    UNWIND $rows AS row
    MATCH (s:Node {{node_uuid: row.src_node, project_uuid: row.project_uuid}})
    MATCH (d:Node {{node_uuid: row.dst_node, project_uuid: row.project_uuid}})
    MERGE (s)-[r:{safe_rel} {{edge_uuid: row.edge_uuid}}]->(d)
    SET r.project_uuid = row.project_uuid,
        r.type = row.type,
        r.kind = row.kind,
        r.scope = row.scope,
        r.aspects = row.aspects,
        r.status = row.status
    """


def _node_row_params(payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "node_uuid": str(payload["node_uuid"]),
        "project_uuid": str(payload["project_uuid"]),
        "type": payload.get("type", "Module"),
        "role": payload.get("role", "Structure"),
        "layer": payload.get("layer", "What"),
        "name": payload.get("name", ""),
        "status": payload.get("status", "agreed"),
        "aliases": payload.get("aliases") or [],
    }


def _edge_row_params(payload: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    edge_type = str(payload.get("type", "JUSTIFIES"))
    return edge_type, {
        "edge_uuid": str(payload["edge_uuid"]),
        "project_uuid": str(payload["project_uuid"]),
        "src_node": str(payload["src_node"]),
        "dst_node": str(payload["dst_node"]),
        "type": edge_type,
        "kind": payload.get("kind"),
        "scope": payload.get("scope"),
        "aspects": payload.get("aspects") or [],
        "status": payload.get("status", "agreed"),
    }


async def _apply_change(neo_session: Any, op: str, payload: dict[str, Any]) -> None:
    if op == "upsert_node":
        await neo_session.run(
            UPSERT_NODE_CYPHER,
            node_uuid=str(payload["node_uuid"]),
            project_uuid=str(payload["project_uuid"]),
            type=payload.get("type", "Module"),
            role=payload.get("role", "Structure"),
            layer=payload.get("layer", "What"),
            name=payload.get("name", ""),
            status=payload.get("status", "agreed"),
            aliases=payload.get("aliases") or [],
        )
    elif op == "upsert_edge":
        edge_type = str(payload.get("type", "JUSTIFIES"))
        await neo_session.run(
            _edge_cypher(edge_type),
            edge_uuid=str(payload["edge_uuid"]),
            project_uuid=str(payload["project_uuid"]),
            src_node=str(payload["src_node"]),
            dst_node=str(payload["dst_node"]),
            type=edge_type,
            kind=payload.get("kind"),
            scope=payload.get("scope"),
            aspects=payload.get("aspects") or [],
            status=payload.get("status", "agreed"),
        )
    elif op == "delete_node":
        await neo_session.run(
            DELETE_NODE_CYPHER,
            node_uuid=str(payload["node_uuid"]),
            project_uuid=str(payload["project_uuid"]),
        )
    elif op == "delete_edge":
        await neo_session.run(
            DELETE_EDGE_CYPHER,
            edge_uuid=str(payload["edge_uuid"]),
            project_uuid=str(payload["project_uuid"]),
        )


async def sync_project_to_aura(project_uuid: str) -> dict[str, Any]:
    """Apply pending `graph_changes` rows for `project_uuid` in order and advance `graph_sync_state`."""
    if not settings.neo4j_enabled:
        return {
            "applied": 0,
            "last_applied_change_id": 0,
            "skipped": True,
            "backend": "postgres",
            "reason": "neo4j_disabled",
        }
    async with SessionLocal() as pg:
        last_id = (
            await pg.execute(
                text("SELECT last_applied_change_id FROM graph_sync_state WHERE project_uuid = :p"),
                {"p": project_uuid},
            )
        ).scalar_one_or_none() or 0

        changes = (
            await pg.execute(
                text(
                    """
                    SELECT change_id, op, payload
                    FROM graph_changes
                    WHERE project_uuid = :p AND change_id > :last_id
                    ORDER BY change_id ASC
                    """
                ),
                {"p": project_uuid, "last_id": last_id},
            )
        ).mappings().all()

    if not changes:
        return {"applied": 0, "last_applied_change_id": last_id}

    try:
        driver = get_driver()
        async with driver.session(database=settings.neo4j_database) as neo:
            # Batch contiguous runs of >=2 `upsert_node` or same-type `upsert_edge` ops into UNWIND
            # calls to eliminate WAN round-trip amplification while preserving exact change ordering.
            i = 0
            total = len(changes)
            while i < total:
                op = changes[i]["op"]
                if op == "upsert_node":
                    j = i
                    while j < total and changes[j]["op"] == "upsert_node":
                        j += 1
                    if j - i >= 2:
                        rows = [_node_row_params(changes[k]["payload"]) for k in range(i, j)]
                        await neo.run(BATCH_UPSERT_NODES_CYPHER, rows=rows)
                    else:
                        await _apply_change(neo, op, changes[i]["payload"])
                    i = j
                elif op == "upsert_edge":
                    first_type = str(changes[i]["payload"].get("type", "JUSTIFIES"))
                    j = i
                    while (
                        j < total
                        and changes[j]["op"] == "upsert_edge"
                        and str(changes[j]["payload"].get("type", "JUSTIFIES")) == first_type
                    ):
                        j += 1
                    if j - i >= 2:
                        rows = [_edge_row_params(changes[k]["payload"])[1] for k in range(i, j)]
                        await neo.run(cast(Any, _batch_edge_cypher(first_type)), rows=rows)
                    else:
                        await _apply_change(neo, op, changes[i]["payload"])
                    i = j
                else:
                    await _apply_change(neo, op, changes[i]["payload"])
                    i += 1
    except Exception as exc:
        raise AuraUnavailableError(f"Failed to sync changes to AuraDB: {exc}") from exc

    new_last_id = int(changes[-1]["change_id"])
    async with SessionLocal() as pg:
        await pg.execute(
            text(
                """
                INSERT INTO graph_sync_state (project_uuid, last_applied_change_id, updated_at)
                VALUES (:p, :last_id, now())
                ON CONFLICT (project_uuid) DO UPDATE
                SET last_applied_change_id = EXCLUDED.last_applied_change_id, updated_at = now()
                """
            ),
            {"p": project_uuid, "last_id": new_last_id},
        )
        await pg.commit()

    return {"applied": len(changes), "last_applied_change_id": new_last_id}


async def sync_project_to_aura_if_pending(project_uuid: str) -> dict[str, Any]:
    """Sync pending `graph_changes` to Aura only when new changes exist beyond `graph_sync_state`."""
    if not settings.neo4j_enabled:
        return {
            "applied": 0,
            "last_applied_change_id": 0,
            "skipped": True,
            "backend": "postgres",
            "reason": "neo4j_disabled",
        }
    async with SessionLocal() as pg:
        row = (
            await pg.execute(
                text(
                    """
                    SELECT
                        coalesce((SELECT max(change_id) FROM graph_changes WHERE project_uuid = :p), 0) AS max_change_id,
                        coalesce((SELECT last_applied_change_id FROM graph_sync_state WHERE project_uuid = :p), 0) AS last_id
                    """
                ),
                {"p": project_uuid},
            )
        ).mappings().first()

    max_change_id = int(row["max_change_id"] or 0) if row else 0
    last_id = int(row["last_id"] or 0) if row else 0
    if max_change_id <= last_id:
        return {"applied": 0, "last_applied_change_id": last_id}
    return await sync_project_to_aura(project_uuid)


async def purge_project_from_aura(project_uuid: str) -> dict[str, Any]:
    """Remove all projected nodes/edges for `project_uuid` from AuraDB and clear `graph_sync_state`."""
    if not settings.neo4j_enabled:
        return {
            "purged": False,
            "skipped": True,
            "project_uuid": str(project_uuid),
            "backend": "postgres",
            "reason": "neo4j_disabled",
        }
    try:
        driver = get_driver()
        async with driver.session(database=settings.neo4j_database) as neo:
            await neo.run(DELETE_PROJECT_CYPHER, project_uuid=str(project_uuid))
    except Exception as exc:
        raise AuraUnavailableError(f"Failed to purge project from AuraDB: {exc}") from exc

    async with SessionLocal() as pg:
        await pg.execute(
            text("DELETE FROM graph_sync_state WHERE project_uuid = :p"),
            {"p": str(project_uuid)},
        )
        await pg.commit()
    return {"purged": True, "project_uuid": str(project_uuid)}
