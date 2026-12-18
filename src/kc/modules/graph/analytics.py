"""Dual-backend (Neo4j-first with automatic Postgres fallback) graph analytics and multi-hop reasoning.

Provides 4 graph-intelligence capabilities across both Neo4j AuraDB and Postgres:
1. `impact_analysis`: Variable-depth blast-radius traversal across dependencies/justifications.
2. `architecture_lint`: 5 architectural drift rules (superseded deps, unmet requirements,
   unjustified decisions, blocking open questions, directed dependency cycles).
3. `structural_importance`: Pure-Python PageRank, degree centrality, and deterministic clustering.
4. `multi_hop_reasoning`: Deep typed multi-hop traversal + shortest reasoning chains.

All results hydrate node text/summary and evidence exclusively from Postgres within
per-conversation `allowed_ids` and `excluded_docs` scope.
"""
from __future__ import annotations

import logging
from collections import deque
from collections.abc import Awaitable, Callable, Sequence
from typing import Any, Literal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.kc.core.config import settings
from src.kc.core.db import SessionLocal
from src.kc.modules.graph import neo4j_reads, read_tools, sync
from src.kc.modules.graph.aura import AuraUnavailableError, is_aura_configured
from src.kc.modules.graph.gateway import ALLOWED_EDGE_TYPES

logger = logging.getLogger(__name__)

_CYCLE_EDGE_TYPES = {"FLOWS_TO", "RELIES_ON", "DECOMPOSES_INTO"}
_SUPERSEDED_LINK_TYPES = {"RELIES_ON", "JUSTIFIES", "SATISFIES", "FLOWS_TO"}
_JUSTIFY_LINK_TYPES = {"JUSTIFIES", "SATISFIES", "RELIES_ON"}


def _resolve_backend(backend: str | None) -> Literal["auto", "neo4j", "postgres"]:
    if backend is not None and backend != "auto":
        raw = backend
    else:
        if not settings.neo4j_enabled:
            return "postgres"
        raw = settings.graph_read_backend
    if raw in ("neo4j", "aura"):
        return "neo4j"
    if raw == "postgres":
        return "postgres"
    return "auto"


def _should_try_neo4j(resolved_backend: Literal["auto", "neo4j", "postgres"]) -> bool:
    if resolved_backend == "postgres":
        return False
    if resolved_backend == "neo4j":
        return True
    return bool(settings.neo4j_enabled)


async def _run_with_backend_fallback[T](
    *,
    project_uuid: str,
    backend: str | None,
    neo4j_fn: Callable[[], Awaitable[T]],
    postgres_fn: Callable[[], Awaitable[T]],
) -> tuple[T, Literal["neo4j", "postgres"], str | None]:
    resolved = _resolve_backend(backend)
    if _should_try_neo4j(resolved):
        try:
            try:
                await sync.sync_project_to_aura_if_pending(str(project_uuid))
            except AuraUnavailableError:
                raise
            except Exception as sync_exc:  # noqa: BLE001
                logger.debug("Skipping pre-read Aura sync check: %s", sync_exc)
            result = await neo4j_fn()
            return result, "neo4j", None
        except AuraUnavailableError as exc:
            if resolved == "neo4j":
                raise
            pg_result = await postgres_fn()
            return pg_result, "postgres", str(exc)

    pg_result = await postgres_fn()
    return pg_result, "postgres", None


async def _hydrate_nodes_with_evidence(
    project_uuid: str,
    node_uuids: Sequence[str],
    excluded_docs: list[str] | None = None,
) -> tuple[dict[str, dict[str, Any]], dict[str, list[dict[str, Any]]]]:
    """Hydrate allowed node descriptions and non-excluded evidence strictly from Postgres."""
    unique_ids = list(dict.fromkeys(str(n) for n in node_uuids if n))
    if not unique_ids:
        return {}, {}

    excluded_set = {str(d) for d in (excluded_docs or [])}
    async with SessionLocal() as session:
        hydrated_map = await read_tools.hydrate_nodes(session, project_uuid, unique_ids, excluded_docs)
        if not hydrated_map:
            return {}, {}

        ev_rows = (
            await session.execute(
                text(
                    """
                    SELECT ne.node_uuid, e.kind, e.ref, e.doc_uuid, e.excerpt
                    FROM node_evidence ne
                    JOIN evidence e ON e.id = ne.evidence_id
                    LEFT JOIN documents d ON d.project_uuid = e.project_uuid AND d.doc_uuid = e.doc_uuid
                    WHERE ne.node_uuid = ANY(CAST(:nids AS uuid[]))
                      AND (e.doc_uuid IS NULL OR d.deleted_at IS NULL)
                    """
                ),
                {"nids": list(hydrated_map.keys())},
            )
        ).mappings().all()

    evidence_by_node: dict[str, list[dict[str, Any]]] = {nid: [] for nid in hydrated_map}
    for ev in ev_rows:
        nid = str(ev["node_uuid"])
        if nid not in evidence_by_node:
            continue
        doc_id = str(ev["doc_uuid"]) if ev.get("doc_uuid") else None
        if doc_id and doc_id in excluded_set:
            continue
        evidence_by_node[nid].append(
            {
                "kind": ev["kind"],
                "ref": ev["ref"],
                "doc_uuid": doc_id,
                "excerpt": ev["excerpt"],
            }
        )

    for nid, node_obj in hydrated_map.items():
        node_obj["evidence"] = evidence_by_node.get(nid, [])

    return hydrated_map, evidence_by_node


async def _pg_fetch_scoped_topology(
    project_uuid: str,
    allowed_ids: set[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Fetch scoped nodes and edges from Postgres strictly filtered by `project_uuid` and `allowed_ids`."""
    if not allowed_ids:
        return [], []

    p_str = str(project_uuid)
    allowed_list = sorted(allowed_ids)

    async with SessionLocal() as session:
        node_rows = (
            await session.execute(
                text(
                    """
                    SELECT node_uuid, type, layer, status
                    FROM nodes
                    WHERE project_uuid = :p
                      AND node_uuid = ANY(CAST(:allowed AS uuid[]))
                    """
                ),
                {"p": p_str, "allowed": allowed_list},
            )
        ).mappings().all()

        edge_rows = (
            await session.execute(
                text(
                    """
                    SELECT edge_uuid, src_node, dst_node, type, kind, scope, aspects
                    FROM edges
                    WHERE project_uuid = :p
                    """
                ),
                {"p": p_str},
            )
        ).mappings().all()

    nodes = [
        {
            "node_uuid": str(r["node_uuid"]),
            "type": r["type"],
            "layer": r.get("layer"),
            "status": r.get("status"),
        }
        for r in node_rows
        if str(r["node_uuid"]) in allowed_ids
    ]
    present_ids = {n["node_uuid"] for n in nodes} or allowed_ids

    edges: list[dict[str, Any]] = []
    for idx, r in enumerate(edge_rows):
        src = str(r["src_node"])
        dst = str(r["dst_node"])
        if src not in allowed_ids or dst not in allowed_ids:
            continue
        if src not in present_ids or dst not in present_ids:
            continue
        etype = str(r["type"])
        eid = str(r.get("edge_uuid") or f"{src}:{etype}:{dst}:{idx}")
        edges.append(
            {
                "edge_uuid": eid,
                "src_node": src,
                "dst_node": dst,
                "edge_type": etype,
                "kind": r.get("kind"),
                "scope": r.get("scope"),
                "aspects": list(r.get("aspects") or []),
            }
        )
    return nodes, edges


async def _pg_impact_analysis(
    project_uuid: str,
    node_uuid: str,
    allowed_ids: set[str],
    *,
    direction: Literal["both", "incoming", "outgoing"] = "both",
    max_hops: int = 4,
    edge_types: Sequence[str] | None = None,
    max_nodes: int = 30,
) -> dict[str, Any]:
    root_id = str(node_uuid)
    if root_id not in allowed_ids:
        return {"root_node_uuid": root_id, "impacted": [], "node_uuids": [], "relationships": []}

    hops = neo4j_reads.clamp_hops(max_hops, low=1, high=5)
    valid_edges = set(neo4j_reads.validate_edge_types(edge_types, default=neo4j_reads.IMPACT_EDGE_TYPES))
    cap = max(1, min(int(max_nodes), 100))

    _, edges = await _pg_fetch_scoped_topology(project_uuid, allowed_ids)

    adj: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    for e in edges:
        if e["edge_type"] not in valid_edges:
            continue
        u, v = e["src_node"], e["dst_node"]
        if direction == "outgoing":
            adj.setdefault(u, []).append((v, e))
        elif direction == "incoming":
            adj.setdefault(v, []).append((u, e))
        else:
            adj.setdefault(u, []).append((v, e))
            if v != u:
                adj.setdefault(v, []).append((u, e))

    queue: deque[tuple[str, int, list[str], list[dict[str, Any]]]] = deque([(root_id, 0, [root_id], [])])
    visited: set[str] = {root_id}
    impacted_map: dict[str, dict[str, Any]] = {}
    rels_by_id: dict[str, dict[str, Any]] = {}

    while queue:
        curr, dist, p_nodes, p_edges = queue.popleft()
        if dist >= hops:
            continue
        for nxt, edge_obj in sorted(adj.get(curr, []), key=lambda item: (item[0], item[1]["edge_uuid"])):
            if nxt in visited or nxt not in allowed_ids:
                continue
            visited.add(nxt)
            next_dist = dist + 1
            if direction == "incoming":
                sample_path = [nxt, *p_nodes]
            else:
                sample_path = [*p_nodes, nxt]
            next_edges = [*p_edges, edge_obj]

            if len(impacted_map) < cap:
                impacted_map[nxt] = {
                    "node_uuid": nxt,
                    "hop_distance": next_dist,
                    "sample_path": sample_path,
                    "path_edges": next_edges,
                }
                for rel in next_edges:
                    rels_by_id[rel["edge_uuid"]] = rel

            queue.append((nxt, next_dist, [*p_nodes, nxt] if direction != "incoming" else sample_path, next_edges))

    ordered_impacted = sorted(
        impacted_map.values(),
        key=lambda item: (item["hop_distance"], item["node_uuid"]),
    )
    return {
        "root_node_uuid": root_id,
        "impacted": [
            {
                "node_uuid": item["node_uuid"],
                "hop_distance": item["hop_distance"],
                "sample_path": item["sample_path"],
            }
            for item in ordered_impacted
        ],
        "node_uuids": [root_id, *[item["node_uuid"] for item in ordered_impacted]],
        "relationships": list(rels_by_id.values()),
    }


async def _pg_architecture_lint(
    project_uuid: str,
    allowed_ids: set[str],
) -> list[dict[str, Any]]:
    if not allowed_ids:
        return []

    nodes, edges = await _pg_fetch_scoped_topology(project_uuid, allowed_ids)
    node_map = {n["node_uuid"]: n for n in nodes}

    # Nodes targeted by a non-rejected SUPERSEDES edge are effectively superseded even if status wasn't updated.
    superseded_ids: set[str] = {
        nid for nid, n in node_map.items() if (n.get("status") or "agreed") == "superseded"
    }
    for e in edges:
        if e["edge_type"] == "SUPERSEDES" and (e.get("scope") or "full") == "full":
            src_status = (node_map.get(e["src_node"], {}).get("status") or "agreed")
            if src_status != "rejected":
                superseded_ids.add(e["dst_node"])

    issues: list[dict[str, Any]] = []

    # 1. Superseded nodes still relied on
    seen_sup: set[tuple[str, str, str]] = set()
    for e in edges:
        if e["edge_type"] not in _SUPERSEDED_LINK_TYPES:
            continue
        src, dst = e["src_node"], e["dst_node"]
        src_status = (node_map.get(src, {}).get("status") or "agreed")
        if src_status not in ("superseded", "rejected") and dst in superseded_ids:
            key = (src, dst, e["edge_type"])
            if key not in seen_sup:
                seen_sup.add(key)
                issues.append(
                    {
                        "rule": "superseded_still_relied_on",
                        "severity": "high",
                        "node_uuids": [src, dst],
                        "edge_types": [e["edge_type"]],
                        "detail": f"Active entity still links via {e['edge_type']} to a superseded entity.",
                    }
                )

    # 2. Unmet Requirements / Constraints
    satisfied_targets: set[str] = set()
    for e in edges:
        if e["edge_type"] == "SATISFIES":
            src_status = (node_map.get(e["src_node"], {}).get("status") or "agreed")
            if src_status not in ("rejected", "superseded"):
                satisfied_targets.add(e["dst_node"])

    for nid, n in sorted(node_map.items()):
        if n.get("type") in ("Requirement", "Constraint"):
            st = (n.get("status") or "agreed")
            if st not in ("rejected", "superseded", "resolved") and nid not in satisfied_targets:
                issues.append(
                    {
                        "rule": "unmet_requirements",
                        "severity": "medium",
                        "node_uuids": [nid],
                        "edge_types": ["SATISFIES"],
                        "detail": "Requirement or Constraint has no active SATISFIES edge.",
                    }
                )

    # 3. Unjustified Decisions
    justified_nodes: set[str] = set()
    for e in edges:
        if e["edge_type"] in _JUSTIFY_LINK_TYPES:
            justified_nodes.add(e["src_node"])
            justified_nodes.add(e["dst_node"])

    for nid, n in sorted(node_map.items()):
        if n.get("type") == "Decision":
            st = (n.get("status") or "agreed")
            if st in ("open", "agreed") and nid not in justified_nodes:
                issues.append(
                    {
                        "rule": "unjustified_decisions",
                        "severity": "low",
                        "node_uuids": [nid],
                        "edge_types": [],
                        "detail": "Decision is not connected by JUSTIFIES, SATISFIES, or RELIES_ON.",
                    }
                )

    # 4. Blocking open Questions attached to agreed Decisions/Modules/Requirements
    seen_block: set[tuple[str, str, str]] = set()
    for e in edges:
        for qid, tid in ((e["src_node"], e["dst_node"]), (e["dst_node"], e["src_node"])):
            qn = node_map.get(qid)
            tn = node_map.get(tid)
            if not qn or not tn:
                continue
            if (
                qn.get("type") == "Question"
                and (qn.get("status") or "open") == "open"
                and tn.get("type") in ("Decision", "Module", "Requirement")
                and (tn.get("status") or "agreed") == "agreed"
            ):
                bkey = (qid, tid, e["edge_type"])
                if bkey not in seen_block:
                    seen_block.add(bkey)
                    issues.append(
                        {
                            "rule": "blocking_open_questions",
                            "severity": "high",
                            "node_uuids": [qid, tid],
                            "edge_types": [e["edge_type"]],
                            "detail": "Open Question is attached to an agreed Decision, Module, or Requirement.",
                        }
                    )

    # 5. Directed dependency cycles (length 2..5)
    cycle_adj: dict[str, list[tuple[str, str]]] = {}
    for e in edges:
        if e["edge_type"] in _CYCLE_EDGE_TYPES:
            cycle_adj.setdefault(e["src_node"], []).append((e["dst_node"], e["edge_type"]))

    seen_cycles: set[tuple[str, ...]] = set()

    def _dfs(start_node: str, curr: str, path: list[str], etypes: list[str]) -> None:
        if len(seen_cycles) >= 25:
            return
        for nxt, et in sorted(cycle_adj.get(curr, [])):
            if nxt == start_node and 2 <= len(path) <= 5:
                key = neo4j_reads.canonical_cycle_key(path)
                if key and len(key) >= 2 and key not in seen_cycles:
                    seen_cycles.add(key)
                    issues.append(
                        {
                            "rule": "dependency_cycles",
                            "severity": "high",
                            "node_uuids": list(key),
                            "edge_types": [*etypes, et],
                            "detail": f"Directed dependency cycle of length {len(key)} detected.",
                        }
                    )
            elif nxt not in path and nxt > start_node and len(path) < 5:
                _dfs(start_node, nxt, [*path, nxt], [*etypes, et])

    for start in sorted(cycle_adj.keys()):
        _dfs(start, start, [start], [])

    return issues


async def _pg_multi_hop_traverse(
    project_uuid: str,
    seed_node_uuids: Sequence[str],
    allowed_ids: set[str],
    *,
    max_hops: int = 3,
    edge_types: Sequence[str] | None = None,
    target_types: Sequence[str] | None = None,
    max_nodes: int = 25,
    max_paths: int = 20,
) -> dict[str, Any]:
    seeds = [str(s) for s in dict.fromkeys(str(x) for x in seed_node_uuids) if str(s) in allowed_ids]
    if not seeds:
        return {"node_uuids": [], "hop_by_node": {}, "relationships": [], "paths": []}

    hops = neo4j_reads.clamp_hops(max_hops, low=1, high=5)
    valid_edges = set(neo4j_reads.validate_edge_types(edge_types, default=sorted(ALLOWED_EDGE_TYPES)))
    valid_targets = set(neo4j_reads.validate_target_types(target_types) or [])
    node_cap = max(len(seeds), min(int(max_nodes), 100))
    path_cap = max(1, min(int(max_paths), 50))

    nodes, edges = await _pg_fetch_scoped_topology(project_uuid, allowed_ids)
    node_map = {n["node_uuid"]: n for n in nodes}

    adj: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    for e in edges:
        if e["edge_type"] not in valid_edges:
            continue
        u, v = e["src_node"], e["dst_node"]
        adj.setdefault(u, []).append((v, e))
        if v != u:
            adj.setdefault(v, []).append((u, e))

    candidate_paths: list[tuple[tuple[int, int, str], dict[str, Any]]] = []
    for seed in seeds:
        queue: deque[tuple[str, list[str], list[dict[str, Any]]]] = deque([(seed, [seed], [])])
        best_dist: dict[str, int] = {seed: 0}
        while queue:
            curr, p_nodes, p_edges = queue.popleft()
            dist = len(p_edges)
            if dist >= hops:
                continue
            for nxt, edge_obj in sorted(adj.get(curr, []), key=lambda item: (item[0], item[1]["edge_uuid"])):
                if nxt in p_nodes or nxt not in allowed_ids:
                    continue
                next_dist = dist + 1
                if nxt in best_dist and next_dist > best_dist[nxt]:
                    continue
                best_dist[nxt] = next_dist
                new_nodes = [*p_nodes, nxt]
                new_edges = [*p_edges, edge_obj]

                target_meta = node_map.get(nxt, {})
                if nxt != seed and (not valid_targets or target_meta.get("type") in valid_targets):
                    is_why = (
                        0
                        if (
                            target_meta.get("layer") == "Why"
                            or any(rel["edge_type"] in neo4j_reads.WHY_LAYER_EDGE_TYPES for rel in new_edges)
                        )
                        else 1
                    )
                    candidate_paths.append(
                        (
                            (next_dist, is_why, nxt),
                            {
                                "seed_uuid": seed,
                                "target_uuid": nxt,
                                "hop_distance": next_dist,
                                "path_nodes": new_nodes,
                                "path_edges": new_edges,
                            },
                        )
                    )
                queue.append((nxt, new_nodes, new_edges))

    candidate_paths.sort(key=lambda item: item[0])

    hop_by_node: dict[str, int] = {s: 0 for s in seeds}
    selected_nodes: list[str] = list(seeds)
    selected_set: set[str] = set(seeds)
    rels_by_id: dict[str, dict[str, Any]] = {}
    paths_out: list[dict[str, Any]] = []
    seen_sigs: set[tuple[str, ...]] = set()

    for _, row in candidate_paths:
        p_nodes = row["path_nodes"]
        missing = [n for n in p_nodes if n not in selected_set]
        if len(selected_nodes) + len(missing) > node_cap:
            continue
        for idx, nid in enumerate(p_nodes):
            if nid not in selected_set:
                selected_set.add(nid)
                selected_nodes.append(nid)
            if nid not in hop_by_node or idx < hop_by_node[nid]:
                hop_by_node[nid] = idx
        for rel in row["path_edges"]:
            rels_by_id[rel["edge_uuid"]] = rel

        sig = tuple(p_nodes)
        if sig not in seen_sigs and len(paths_out) < path_cap:
            seen_sigs.add(sig)
            paths_out.append(
                {
                    "seed_uuid": row["seed_uuid"],
                    "target_uuid": row["target_uuid"],
                    "hop_distance": row["hop_distance"],
                    "node_uuids": p_nodes,
                    "edge_types": [rel["edge_type"] for rel in row["path_edges"]],
                }
            )

    return {
        "node_uuids": selected_nodes,
        "hop_by_node": hop_by_node,
        "relationships": list(rels_by_id.values()),
        "paths": paths_out,
    }


def _compute_pagerank(
    node_ids: Sequence[str],
    directed_edges: Sequence[dict[str, Any]],
    *,
    damping: float = 0.85,
    iterations: int = 25,
) -> dict[str, float]:
    """Deterministic pure-Python PageRank over directed edges (handling dangling sinks)."""
    nodes = list(dict.fromkeys(str(n) for n in node_ids))
    n_count = len(nodes)
    if n_count == 0:
        return {}

    node_set = set(nodes)
    out_neighbors: dict[str, list[str]] = {nid: [] for nid in nodes}
    in_neighbors: dict[str, list[str]] = {nid: [] for nid in nodes}
    for e in directed_edges:
        u, v = str(e["src_node"]), str(e["dst_node"])
        if u in node_set and v in node_set:
            out_neighbors[u].append(v)
            in_neighbors[v].append(u)

    ranks = {nid: 1.0 / n_count for nid in nodes}
    base = (1.0 - damping) / n_count

    for _ in range(iterations):
        dangling_sum = sum(ranks[nid] for nid in nodes if not out_neighbors[nid])
        dangling_share = damping * dangling_sum / n_count
        next_ranks: dict[str, float] = {}
        for nid in nodes:
            inflow = sum(ranks[src] / len(out_neighbors[src]) for src in in_neighbors[nid])
            next_ranks[nid] = base + dangling_share + damping * inflow
        ranks = next_ranks

    total = sum(ranks.values()) or 1.0
    return {nid: round(ranks[nid] / total, 6) for nid in nodes}


def _compute_clusters(
    node_ids: Sequence[str],
    undirected_adj: dict[str, set[str]],
    pagerank_scores: dict[str, float],
    *,
    max_iters: int = 15,
) -> list[list[str]]:
    """Weakly connected components with deterministic weighted label propagation for large (>8) components."""
    nodes = sorted(dict.fromkeys(str(n) for n in node_ids))
    if not nodes:
        return []

    visited: set[str] = set()
    components: list[list[str]] = []
    for root in nodes:
        if root in visited:
            continue
        comp: list[str] = []
        queue: deque[str] = deque([root])
        visited.add(root)
        while queue:
            curr = queue.popleft()
            comp.append(curr)
            for nb in sorted(undirected_adj.get(curr, set())):
                if nb not in visited:
                    visited.add(nb)
                    queue.append(nb)
        components.append(sorted(comp))

    clusters: list[list[str]] = []
    for comp in components:
        if len(comp) <= 8:
            clusters.append(comp)
            continue

        labels: dict[str, str] = {nid: nid for nid in comp}
        for _ in range(max_iters):
            changed = False
            for nid in comp:
                nbs = undirected_adj.get(nid, set())
                if not nbs:
                    continue
                scores: dict[str, float] = {}
                for nb in nbs:
                    if nb not in labels:
                        continue
                    lbl = labels[nb]
                    scores[lbl] = scores.get(lbl, 0.0) + 1.0 + pagerank_scores.get(nb, 0.0)
                if not scores:
                    continue
                best_lbl = max(
                    scores.keys(),
                    key=lambda lbl: (scores[lbl], pagerank_scores.get(lbl, 0.0), lbl),
                )
                if best_lbl != labels[nid]:
                    labels[nid] = best_lbl
                    changed = True
            if not changed:
                break

        grouped: dict[str, list[str]] = {}
        for nid, lbl in labels.items():
            grouped.setdefault(lbl, []).append(nid)
        for members in grouped.values():
            clusters.append(sorted(members))

    clusters = [
        sorted(members, key=lambda nid: (-pagerank_scores.get(nid, 0.0), nid))
        for members in clusters
        if members
    ]
    clusters.sort(
        key=lambda c: (-len(c), -pagerank_scores.get(c[0], 0.0), c[0])
    )
    return clusters


async def impact_analysis(
    project_uuid: str,
    node_uuid: str,
    *,
    excluded_docs: list[str] | None = None,
    convo_uuid: str | None = None,
    direction: Literal["both", "incoming", "outgoing"] = "both",
    max_hops: int = 4,
    edge_types: Sequence[str] | None = None,
    max_nodes: int = 30,
    backend: Literal["auto", "neo4j", "aura", "postgres"] = "auto",
) -> dict[str, Any]:
    """Compute multi-hop blast-radius / impact subgraph from `node_uuid`."""
    p_str = str(project_uuid)
    root_id = str(node_uuid)
    allowed_ids = await read_tools.get_allowed_node_ids(p_str, excluded_docs, convo_uuid=convo_uuid)

    if root_id not in allowed_ids:
        return {
            "root_node_uuid": root_id,
            "impacted": [],
            "nodes": [],
            "relationships": [],
            "evidence_by_node": {},
            "graph_source": "none",
            "fallback_reason": None,
        }

    raw, graph_source, fallback_reason = await _run_with_backend_fallback(
        project_uuid=p_str,
        backend=backend,
        neo4j_fn=lambda: neo4j_reads.neo4j_impact_analysis(
            p_str,
            root_id,
            allowed_ids,
            direction=direction,
            max_hops=max_hops,
            edge_types=edge_types,
            max_nodes=max_nodes,
        ),
        postgres_fn=lambda: _pg_impact_analysis(
            p_str,
            root_id,
            allowed_ids,
            direction=direction,
            max_hops=max_hops,
            edge_types=edge_types,
            max_nodes=max_nodes,
        ),
    )

    node_ids = list(dict.fromkeys(raw.get("node_uuids") or [root_id]))
    hydrated_map, evidence_by_node = await _hydrate_nodes_with_evidence(p_str, node_ids, excluded_docs)

    ordered_nodes: list[dict[str, Any]] = []
    hop_lookup = {item["node_uuid"]: item["hop_distance"] for item in (raw.get("impacted") or [])}
    for nid in node_ids:
        if nid in hydrated_map:
            node_obj = dict(hydrated_map[nid])
            node_obj["is_root"] = nid == root_id
            node_obj["hop_distance"] = 0 if nid == root_id else hop_lookup.get(nid, 1)
            ordered_nodes.append(node_obj)

    hydrated_ids = set(hydrated_map.keys())
    impacted_enriched: list[dict[str, Any]] = []
    for item in raw.get("impacted") or []:
        nid = str(item["node_uuid"])
        if nid not in hydrated_ids:
            continue
        impacted_enriched.append(
            {
                **item,
                "node": hydrated_map[nid],
            }
        )

    relationships = [
        rel
        for rel in (raw.get("relationships") or [])
        if rel["src_node"] in hydrated_ids and rel["dst_node"] in hydrated_ids
    ]

    return {
        "root_node_uuid": root_id,
        "impacted": impacted_enriched,
        "nodes": ordered_nodes,
        "relationships": relationships,
        "evidence_by_node": evidence_by_node,
        "graph_source": graph_source,
        "fallback_reason": fallback_reason,
    }


async def architecture_lint(
    project_uuid: str,
    *,
    excluded_docs: list[str] | None = None,
    convo_uuid: str | None = None,
    backend: Literal["auto", "neo4j", "aura", "postgres"] = "auto",
) -> dict[str, Any]:
    """Detect architectural drift, unmet requirements, blocking questions, and dependency cycles."""
    p_str = str(project_uuid)
    allowed_ids = await read_tools.get_allowed_node_ids(p_str, excluded_docs, convo_uuid=convo_uuid)

    if not allowed_ids:
        return {
            "issues": [],
            "summary": {"total": 0, "total_issues": 0, "by_severity": {}, "by_rule": {}},
            "evidence_by_node": {},
            "graph_source": "none",
            "fallback_reason": None,
        }

    raw_issues, graph_source, fallback_reason = await _run_with_backend_fallback(
        project_uuid=p_str,
        backend=backend,
        neo4j_fn=lambda: neo4j_reads.neo4j_architecture_lint(p_str, allowed_ids),
        postgres_fn=lambda: _pg_architecture_lint(p_str, allowed_ids),
    )

    all_nids = [
        str(nid)
        for issue in raw_issues
        for nid in (issue.get("node_uuids") or [])
    ]
    hydrated_map, evidence_by_node = await _hydrate_nodes_with_evidence(p_str, all_nids, excluded_docs)

    hydrated_issues: list[dict[str, Any]] = []
    by_severity: dict[str, int] = {}
    by_rule: dict[str, int] = {}
    for issue in raw_issues:
        issue_nids = [str(n) for n in (issue.get("node_uuids") or []) if str(n) in hydrated_map]
        if not issue_nids:
            continue
        sev = str(issue.get("severity") or "medium")
        rule = str(issue.get("rule") or "unknown")
        by_severity[sev] = by_severity.get(sev, 0) + 1
        by_rule[rule] = by_rule.get(rule, 0) + 1
        hydrated_issues.append(
            {
                "rule": rule,
                "severity": sev,
                "node_uuids": issue_nids,
                "nodes": [hydrated_map[n] for n in issue_nids],
                "edge_types": list(issue.get("edge_types") or []),
                "detail": str(issue.get("detail") or ""),
            }
        )

    sev_order = {"high": 0, "medium": 1, "low": 2}
    hydrated_issues.sort(key=lambda item: (sev_order.get(item["severity"], 9), item["rule"]))

    return {
        "issues": hydrated_issues,
        "summary": {
            "total": len(hydrated_issues),
            "total_issues": len(hydrated_issues),
            "by_severity": by_severity,
            "by_rule": by_rule,
        },
        "evidence_by_node": evidence_by_node,
        "graph_source": graph_source,
        "fallback_reason": fallback_reason,
    }


async def structural_importance(
    project_uuid: str,
    *,
    excluded_docs: list[str] | None = None,
    convo_uuid: str | None = None,
    top_k: int = 8,
    backend: Literal["auto", "neo4j", "aura", "postgres"] = "auto",
) -> dict[str, Any]:
    """Compute PageRank hubs, degree centrality, and subsystem clusters over the allowed project graph."""
    p_str = str(project_uuid)
    allowed_ids = await read_tools.get_allowed_node_ids(p_str, excluded_docs, convo_uuid=convo_uuid)

    if not allowed_ids:
        return {
            "top_nodes": [],
            "clusters": [],
            "total_nodes": 0,
            "total_edges": 0,
            "evidence_by_node": {},
            "graph_source": "none",
            "fallback_reason": None,
        }

    topology, graph_source, fallback_reason = await _run_with_backend_fallback(
        project_uuid=p_str,
        backend=backend,
        neo4j_fn=lambda: neo4j_reads.neo4j_fetch_scoped_topology(p_str, allowed_ids),
        postgres_fn=lambda: _pg_fetch_scoped_topology(p_str, allowed_ids),
    )

    nodes_meta, edges = topology
    node_ids = [n["node_uuid"] for n in nodes_meta] or sorted(allowed_ids)
    node_meta_map = {n["node_uuid"]: n for n in nodes_meta}

    in_deg: dict[str, int] = {nid: 0 for nid in node_ids}
    out_deg: dict[str, int] = {nid: 0 for nid in node_ids}
    undirected_adj: dict[str, set[str]] = {nid: set() for nid in node_ids}
    for e in edges:
        u, v = e["src_node"], e["dst_node"]
        if u in out_deg and v in in_deg:
            out_deg[u] += 1
            in_deg[v] += 1
            undirected_adj[u].add(v)
            undirected_adj[v].add(u)

    ranks = _compute_pagerank(node_ids, edges)
    clusters_raw = _compute_clusters(node_ids, undirected_adj, ranks)

    k_cap = max(1, min(int(top_k), 25))
    ranked_ids = sorted(
        node_ids,
        key=lambda nid: (-ranks.get(nid, 0.0), -(in_deg.get(nid, 0) + out_deg.get(nid, 0)), nid),
    )[:k_cap]

    # Hydrate all top hubs plus representative nodes of top 10 clusters
    top_clusters = clusters_raw[:10]
    needed_ids = list(
        dict.fromkeys([*ranked_ids, *[nid for cl in top_clusters for nid in cl[:10]]])
    )
    hydrated_map, evidence_by_node = await _hydrate_nodes_with_evidence(p_str, needed_ids, excluded_docs)

    top_hubs: list[dict[str, Any]] = []
    for nid in ranked_ids:
        if nid not in hydrated_map:
            continue
        i_d = in_deg.get(nid, 0)
        o_d = out_deg.get(nid, 0)
        top_hubs.append(
            {
                "node_uuid": nid,
                "pagerank": ranks.get(nid, 0.0),
                "degree": i_d + o_d,
                "in_degree": i_d,
                "out_degree": o_d,
                "node": hydrated_map[nid],
            }
        )

    clusters_out: list[dict[str, Any]] = []
    for idx, cl_nids in enumerate(top_clusters):
        hydrated_members = [hydrated_map[nid] for nid in cl_nids if nid in hydrated_map]
        if not hydrated_members:
            continue
        layer_counts: dict[str, int] = {}
        for nid in cl_nids:
            lyr = (
                hydrated_map.get(nid, {}).get("layer")
                or node_meta_map.get(nid, {}).get("layer")
                or "What"
            )
            layer_counts[str(lyr)] = layer_counts.get(str(lyr), 0) + 1
        dominant_layer = max(layer_counts.items(), key=lambda item: (item[1], item[0]))[0]
        hub_id = cl_nids[0]
        hub_node = hydrated_map.get(hub_id)
        clusters_out.append(
            {
                "cluster_id": f"cluster-{idx + 1}",
                "size": len(cl_nids),
                "hub_node_uuid": hub_id,
                "hub_name": (hub_node or {}).get("name") or hub_id,
                "node_uuids": cl_nids,
                "nodes": hydrated_members,
                "dominant_layer": dominant_layer,
            }
        )

    return {
        "top_nodes": top_hubs,
        "clusters": clusters_out,
        "total_nodes": len(node_ids),
        "total_edges": len(edges),
        "evidence_by_node": evidence_by_node,
        "graph_source": graph_source,
        "fallback_reason": fallback_reason,
    }


async def multi_hop_reasoning(
    project_uuid: str,
    seed_node_uuids: Sequence[str],
    *,
    excluded_docs: list[str] | None = None,
    convo_uuid: str | None = None,
    max_hops: int = 3,
    edge_types: Sequence[str] | None = None,
    target_types: Sequence[str] | None = None,
    max_nodes: int = 25,
    max_paths: int = 20,
    backend: Literal["auto", "neo4j", "aura", "postgres"] = "auto",
) -> dict[str, Any]:
    """Perform deep multi-hop traversal from `seed_node_uuids` using Neo4j first with Postgres fallback."""
    p_str = str(project_uuid)
    allowed_ids = await read_tools.get_allowed_node_ids(p_str, excluded_docs, convo_uuid=convo_uuid)
    seeds = [str(s) for s in dict.fromkeys(str(x) for x in seed_node_uuids) if str(s) in allowed_ids]

    if not seeds:
        return {
            "seeds": [],
            "nodes": [],
            "relationships": [],
            "paths": [],
            "hop_by_node": {},
            "evidence_by_node": {},
            "graph_source": "none",
            "fallback_reason": None,
        }

    raw, graph_source, fallback_reason = await _run_with_backend_fallback(
        project_uuid=p_str,
        backend=backend,
        neo4j_fn=lambda: neo4j_reads.neo4j_multi_hop_traverse(
            p_str,
            seeds,
            allowed_ids,
            max_hops=max_hops,
            edge_types=edge_types,
            target_types=target_types,
            max_nodes=max_nodes,
            max_paths=max_paths,
        ),
        postgres_fn=lambda: _pg_multi_hop_traverse(
            p_str,
            seeds,
            allowed_ids,
            max_hops=max_hops,
            edge_types=edge_types,
            target_types=target_types,
            max_nodes=max_nodes,
            max_paths=max_paths,
        ),
    )

    node_ids = list(dict.fromkeys(raw.get("node_uuids") or seeds))
    hydrated_map, evidence_by_node = await _hydrate_nodes_with_evidence(p_str, node_ids, excluded_docs)

    hydrated_ids = set(hydrated_map.keys())
    seed_set = set(seeds)
    hop_by_node = dict(raw.get("hop_by_node") or {})

    ordered_nodes: list[dict[str, Any]] = []
    for nid in node_ids:
        if nid in hydrated_map:
            node_obj = dict(hydrated_map[nid])
            node_obj["is_seed"] = nid in seed_set
            node_obj["hop_distance"] = int(hop_by_node.get(nid, 0 if nid in seed_set else 1))
            ordered_nodes.append(node_obj)

    relationships = [
        rel
        for rel in (raw.get("relationships") or [])
        if rel["src_node"] in hydrated_ids and rel["dst_node"] in hydrated_ids
    ]
    paths = [
        p
        for p in (raw.get("paths") or [])
        if all(nid in hydrated_ids for nid in (p.get("node_uuids") or []))
    ]

    return {
        "seeds": [s for s in seeds if s in hydrated_ids],
        "nodes": ordered_nodes,
        "relationships": relationships,
        "paths": paths,
        "hop_by_node": {nid: hop_by_node[nid] for nid in ordered_nodes_ids(ordered_nodes) if nid in hop_by_node},
        "evidence_by_node": evidence_by_node,
        "graph_source": graph_source,
        "fallback_reason": fallback_reason,
    }


def ordered_nodes_ids(ordered_nodes: list[dict[str, Any]]) -> list[str]:
    return [str(n["node_uuid"]) for n in ordered_nodes if n.get("node_uuid")]


async def get_project_knowledge_base_stats(
    session: AsyncSession,
    *,
    project_uuid: str,
) -> dict[str, Any]:
    """Return project Knowledge Base corpus & graph statistics with safe Aura -> Postgres fallback.

    Never exposes underlying vendor/technology names in returned user-facing fields.
    """
    p_str = str(project_uuid)

    doc_row = (
        await session.execute(
            text(
                """
                SELECT
                    count(*) AS total_documents,
                    count(*) FILTER (WHERE status = 'ready') AS ready_documents,
                    coalesce(sum(coalesce(page_count, 0)), 0) AS total_pages,
                    coalesce(sum(coalesce(size_bytes, 0)), 0) AS total_size_bytes
                FROM documents
                WHERE project_uuid = :p
                  AND deleted_at IS NULL
                """
            ),
            {"p": p_str},
        )
    ).mappings().first() or {}

    chunk_row = (
        await session.execute(
            text(
                """
                SELECT count(*) AS total_passages
                FROM chunks c
                JOIN documents d ON d.project_uuid = c.project_uuid AND d.doc_uuid = c.doc_uuid
                WHERE c.project_uuid = :p
                  AND d.deleted_at IS NULL
                """
            ),
            {"p": p_str},
        )
    ).mappings().first() or {}

    art_row = (
        await session.execute(
            text(
                """
                SELECT count(*) AS total_artifacts
                FROM artifacts
                WHERE project_uuid = :p
                  AND deleted_at IS NULL
                """
            ),
            {"p": p_str},
        )
    ).mappings().first() or {}

    pg_node_rows = (
        await session.execute(
            text(
                """
                SELECT coalesce(type, 'Other') AS node_type, count(*) AS cnt
                FROM nodes
                WHERE project_uuid = :p
                GROUP BY type
                """
            ),
            {"p": p_str},
        )
    ).mappings().all()

    pg_edge_rows = (
        await session.execute(
            text(
                """
                SELECT coalesce(type, 'RELATED') AS rel_type, count(*) AS cnt
                FROM edges
                WHERE project_uuid = :p
                GROUP BY type
                """
            ),
            {"p": p_str},
        )
    ).mappings().all()

    node_types: dict[str, int] = {}
    for row in pg_node_rows:
        nt = str(row.get("node_type") or "Other")
        cnt = int(row.get("cnt") or 0)
        if cnt > 0:
            node_types[nt] = node_types.get(nt, 0) + cnt

    relationship_types: dict[str, int] = {}
    for row in pg_edge_rows:
        rt = str(row.get("rel_type") or "RELATED")
        cnt = int(row.get("cnt") or 0)
        if cnt > 0:
            relationship_types[rt] = relationship_types.get(rt, 0) + cnt

    total_nodes = sum(node_types.values())
    total_relationships = sum(relationship_types.values())
    graph_status = "ready"

    if is_aura_configured() and _resolve_backend(None) != "postgres":
        try:
            aura_stats = await neo4j_reads.neo4j_project_graph_stats(p_str)
            aura_nodes = int(aura_stats.get("total_nodes") or 0)
            aura_rels = int(aura_stats.get("total_relationships") or 0)
            if aura_nodes > 0 or total_nodes == 0:
                total_nodes = aura_nodes
                total_relationships = aura_rels
                node_types = dict(aura_stats.get("node_types") or {})
                relationship_types = dict(aura_stats.get("relationship_types") or {})
                graph_status = "synced"
        except Exception as exc:  # noqa: BLE001
            logger.debug("Graph stats fell back cleanly to primary store for %s: %s", p_str, exc)

    return {
        "project_uuid": p_str,
        "total_nodes": total_nodes,
        "total_relationships": total_relationships,
        "node_types_count": len(node_types),
        "node_types": node_types,
        "relationship_types": relationship_types,
        "total_passages": int(chunk_row.get("total_passages") or 0),
        "total_documents": int(doc_row.get("total_documents") or 0),
        "ready_documents": int(doc_row.get("ready_documents") or 0),
        "total_pages": int(doc_row.get("total_pages") or 0),
        "total_size_bytes": int(doc_row.get("total_size_bytes") or 0),
        "total_artifacts": int(art_row.get("total_artifacts") or 0),
        "graph_status": graph_status,
    }
