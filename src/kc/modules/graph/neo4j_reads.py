"""Fixed, tenant-scoped Neo4j Cypher read queries for multi-hop reasoning and analytics.

Security invariants:
- No free-form or LLM-generated Cypher: every function uses a fixed parameterized template.
- Every query binds `project_uuid` AND Postgres-computed `allowed_ids` across all path nodes.
- All edge and node types are allowlisted against `gateway.ALLOWED_EDGE_TYPES` / `ALLOWED_NODE_TYPES`.
- All returned UUIDs are post-filtered against `allowed_ids` as defense-in-depth.
"""
from __future__ import annotations

import inspect
from collections.abc import Sequence
from typing import Any, Literal

from src.kc.core.config import settings
from src.kc.modules.graph.aura import AuraUnavailableError, get_driver
from src.kc.modules.graph.gateway import ALLOWED_EDGE_TYPES, ALLOWED_NODE_TYPES

IMPACT_EDGE_TYPES: tuple[str, ...] = (
    "RELIES_ON",
    "JUSTIFIES",
    "SATISFIES",
    "FLOWS_TO",
    "DECOMPOSES_INTO",
    "READS",
    "WRITES",
    "HOSTS",
    "SUPERSEDES",
)

WHY_LAYER_EDGE_TYPES = {
    "SUPERSEDES",
    "RESOLVES",
    "JUSTIFIES",
    "SATISFIES",
    "RELIES_ON",
    "REJECTED_FOR",
}


def validate_edge_types(
    edge_types: Sequence[str] | None,
    *,
    default: Sequence[str] = IMPACT_EDGE_TYPES,
) -> list[str]:
    """Return an ordered, deduplicated list of allowlisted edge types."""
    if not edge_types:
        return [t for t in default if t in ALLOWED_EDGE_TYPES]
    out: list[str] = []
    seen: set[str] = set()
    invalid: list[str] = []
    for raw in edge_types:
        val = str(raw).strip()
        if val in ALLOWED_EDGE_TYPES:
            if val not in seen:
                seen.add(val)
                out.append(val)
        elif val:
            invalid.append(val)
    if invalid and not out:
        raise ValueError(f"Unsupported edge types: {invalid}")
    return out


def validate_target_types(target_types: Sequence[str] | None) -> list[str] | None:
    """Return an ordered list of allowlisted node types, or None if unfiltered."""
    if not target_types:
        return None
    out: list[str] = []
    seen: set[str] = set()
    invalid: list[str] = []
    for raw in target_types:
        val = str(raw).strip()
        if val in ALLOWED_NODE_TYPES:
            if val not in seen:
                seen.add(val)
                out.append(val)
        elif val:
            invalid.append(val)
    if invalid and not out:
        raise ValueError(f"Unsupported target node types: {invalid}")
    return out or None


def clamp_hops(max_hops: int, *, low: int = 1, high: int = 5) -> int:
    return max(low, min(int(max_hops), high))


def canonical_cycle_key(cycle_nodes: Sequence[str]) -> tuple[str, ...]:
    """Canonicalize a closed cycle `[a, b, c, a]` to minimal lexicographical rotation `(a, b, c)`."""
    nodes = [str(n) for n in cycle_nodes if n is not None]
    if len(nodes) >= 2 and nodes[0] == nodes[-1]:
        nodes = nodes[:-1]
    if not nodes:
        return ()
    rotations = [tuple(nodes[i:] + nodes[:i]) for i in range(len(nodes))]
    return min(rotations)


async def _run_cypher_data(neo_session: Any, query: str, **params: Any) -> list[dict[str, Any]]:
    result = await neo_session.run(query, **params)
    if result is None:
        return []
    if hasattr(result, "data"):
        rows = result.data()
        if inspect.isawaitable(rows):
            rows = await rows
        return [dict(r) for r in (rows or [])]
    if isinstance(result, list):
        return [dict(r) for r in result]
    return [dict(r) for r in result]


def _normalize_edge(rel: dict[str, Any]) -> dict[str, Any]:
    src = str(rel.get("src_node") or "")
    dst = str(rel.get("dst_node") or "")
    e_type = str(rel.get("edge_type") or rel.get("type") or "")
    e_uuid = str(rel.get("edge_uuid") or f"{src}:{e_type}:{dst}")
    return {
        "edge_uuid": e_uuid,
        "src_node": src,
        "dst_node": dst,
        "edge_type": e_type,
        "kind": rel.get("kind"),
        "scope": rel.get("scope"),
        "aspects": list(rel.get("aspects") or []),
    }


def _edges_allowed(path_edges: list[dict[str, Any]], allowed_ids: set[str]) -> bool:
    return all(e["src_node"] in allowed_ids and e["dst_node"] in allowed_ids for e in path_edges)


async def neo4j_impact_analysis(
    project_uuid: str,
    node_uuid: str,
    allowed_ids: set[str],
    *,
    direction: Literal["both", "incoming", "outgoing"] = "both",
    max_hops: int = 4,
    edge_types: Sequence[str] | None = None,
    max_nodes: int = 30,
) -> dict[str, Any]:
    """Traverse up to `max_hops` from `node_uuid` in Neo4j within `(project_uuid, allowed_ids)`."""
    root_id = str(node_uuid)
    if root_id not in allowed_ids:
        return {
            "root_node_uuid": root_id,
            "impacted": [],
            "node_uuids": [],
            "relationships": [],
        }

    hops = clamp_hops(max_hops, low=1, high=5)
    valid_edges = validate_edge_types(edge_types, default=IMPACT_EDGE_TYPES)
    rel_spec = "|".join(valid_edges)
    allowed_list = sorted(allowed_ids)

    if direction == "incoming":
        pattern = (
            f"p = (impacted:Node {{project_uuid: $project_uuid}})-[r:{rel_spec}*1..{hops}]->"
            "(start:Node {project_uuid: $project_uuid, node_uuid: $node_uuid})"
        )
    elif direction == "outgoing":
        pattern = (
            "(start:Node {project_uuid: $project_uuid, node_uuid: $node_uuid})"
            f"-[r:{rel_spec}*1..{hops}]->(impacted:Node {{project_uuid: $project_uuid}})"
        )
        pattern = f"p = {pattern}"
    else:
        pattern = (
            "(start:Node {project_uuid: $project_uuid, node_uuid: $node_uuid})"
            f"-[r:{rel_spec}*1..{hops}]-(impacted:Node {{project_uuid: $project_uuid}})"
        )
        pattern = f"p = {pattern}"

    cypher = f"""
    MATCH {pattern}
    WHERE impacted.node_uuid <> $node_uuid
      AND ALL(x IN nodes(p) WHERE x.project_uuid = $project_uuid AND x.node_uuid IN $allowed_ids)
    RETURN impacted.node_uuid AS impacted_uuid,
           length(p) AS hop_distance,
           [x IN nodes(p) | x.node_uuid] AS path_nodes,
           [rel IN relationships(p) | {{
               edge_uuid: coalesce(rel.edge_uuid, ''),
               src_node: startNode(rel).node_uuid,
               dst_node: endNode(rel).node_uuid,
               edge_type: type(rel),
               kind: rel.kind,
               scope: rel.scope,
               aspects: coalesce(rel.aspects, [])
           }}] AS path_edges
    ORDER BY hop_distance ASC
    LIMIT 200
    """

    try:
        driver = get_driver()
        async with driver.session(database=settings.neo4j_database) as neo:
            rows = await _run_cypher_data(
                neo,
                cypher,
                project_uuid=str(project_uuid),
                node_uuid=root_id,
                allowed_ids=allowed_list,
            )
    except AuraUnavailableError:
        raise
    except Exception as exc:
        raise AuraUnavailableError(f"Neo4j impact analysis failed: {exc}") from exc

    best_by_node: dict[str, dict[str, Any]] = {}
    rels_by_id: dict[str, dict[str, Any]] = {}
    cap = max(1, min(int(max_nodes), 100))

    for row in rows:
        target_id = str(row.get("impacted_uuid") or "")
        path_nodes = [str(n) for n in (row.get("path_nodes") or [])]
        if not target_id or target_id not in allowed_ids:
            continue
        if not path_nodes or any(n not in allowed_ids for n in path_nodes):
            continue
        raw_edges = [_normalize_edge(e) for e in (row.get("path_edges") or [])]
        if not _edges_allowed(raw_edges, allowed_ids):
            continue

        hop_dist = int(row.get("hop_distance") or len(raw_edges) or 1)
        prev = best_by_node.get(target_id)
        if prev is None and len(best_by_node) >= cap:
            continue
        if prev is None or hop_dist < prev["hop_distance"]:
            best_by_node[target_id] = {
                "node_uuid": target_id,
                "hop_distance": hop_dist,
                "sample_path": path_nodes,
                "path_edges": raw_edges,
            }

    kept_nodes = set(best_by_node.keys()) | {root_id}
    for entry in best_by_node.values():
        for edge in entry["path_edges"]:
            if edge["src_node"] in kept_nodes and edge["dst_node"] in kept_nodes:
                rels_by_id[edge["edge_uuid"]] = edge

    ordered_impacted = sorted(
        best_by_node.values(),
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


async def neo4j_architecture_lint(
    project_uuid: str,
    allowed_ids: set[str],
) -> list[dict[str, Any]]:
    """Run 5 fixed architectural drift & consistency checks against Neo4j within `(project_uuid, allowed_ids)`."""
    if not allowed_ids:
        return []

    p_str = str(project_uuid)
    allowed_list = sorted(allowed_ids)

    superseded_cypher = """
    MATCH (a:Node {project_uuid: $project_uuid})-[r:RELIES_ON|JUSTIFIES|SATISFIES|FLOWS_TO]->(b:Node {project_uuid: $project_uuid})
    WHERE a.node_uuid IN $allowed_ids
      AND b.node_uuid IN $allowed_ids
      AND coalesce(a.status, 'agreed') NOT IN ['superseded', 'rejected']
      AND (
        b.status = 'superseded'
        OR EXISTS {
          MATCH (sup:Node {project_uuid: $project_uuid})-[sup_rel:SUPERSEDES]->(b)
          WHERE sup.node_uuid IN $allowed_ids
            AND coalesce(sup.status, 'agreed') <> 'rejected'
            AND coalesce(sup_rel.scope, 'full') = 'full'
        }
      )
    RETURN a.node_uuid AS source_uuid, b.node_uuid AS target_uuid, type(r) AS edge_type
    LIMIT 100
    """

    unmet_cypher = """
    MATCH (req:Node {project_uuid: $project_uuid})
    WHERE req.node_uuid IN $allowed_ids
      AND req.type IN ['Requirement', 'Constraint']
      AND coalesce(req.status, 'agreed') NOT IN ['rejected', 'superseded', 'resolved']
      AND NOT EXISTS {
        MATCH (sat:Node {project_uuid: $project_uuid})-[:SATISFIES]->(req)
        WHERE sat.node_uuid IN $allowed_ids
          AND coalesce(sat.status, 'agreed') NOT IN ['rejected', 'superseded']
      }
    RETURN req.node_uuid AS node_uuid
    LIMIT 100
    """

    unjustified_cypher = """
    MATCH (d:Node {project_uuid: $project_uuid})
    WHERE d.node_uuid IN $allowed_ids
      AND d.type = 'Decision'
      AND coalesce(d.status, 'agreed') IN ['open', 'agreed']
      AND NOT EXISTS {
        MATCH (d)-[:JUSTIFIES|SATISFIES|RELIES_ON]-(other:Node {project_uuid: $project_uuid})
        WHERE other.node_uuid IN $allowed_ids
      }
    RETURN d.node_uuid AS node_uuid
    LIMIT 100
    """

    blocking_cypher = """
    MATCH (q:Node {project_uuid: $project_uuid})-[r]-(target:Node {project_uuid: $project_uuid})
    WHERE q.node_uuid IN $allowed_ids
      AND target.node_uuid IN $allowed_ids
      AND q.type = 'Question'
      AND coalesce(q.status, 'open') = 'open'
      AND target.type IN ['Decision', 'Module', 'Requirement']
      AND coalesce(target.status, 'agreed') = 'agreed'
    RETURN q.node_uuid AS question_uuid, target.node_uuid AS target_uuid, type(r) AS edge_type
    LIMIT 100
    """

    cycles_cypher = """
    MATCH p = (n:Node {project_uuid: $project_uuid})-[:FLOWS_TO|RELIES_ON|DECOMPOSES_INTO*2..5]->(n)
    WHERE n.node_uuid IN $allowed_ids
      AND ALL(x IN nodes(p) WHERE x.project_uuid = $project_uuid AND x.node_uuid IN $allowed_ids)
    RETURN [x IN nodes(p) | x.node_uuid] AS cycle_nodes,
           [rel IN relationships(p) | type(rel)] AS cycle_edges
    LIMIT 25
    """

    try:
        driver = get_driver()
        async with driver.session(database=settings.neo4j_database) as neo:
            sup_rows = await _run_cypher_data(neo, superseded_cypher, project_uuid=p_str, allowed_ids=allowed_list)
            unmet_rows = await _run_cypher_data(neo, unmet_cypher, project_uuid=p_str, allowed_ids=allowed_list)
            unjust_rows = await _run_cypher_data(neo, unjustified_cypher, project_uuid=p_str, allowed_ids=allowed_list)
            block_rows = await _run_cypher_data(neo, blocking_cypher, project_uuid=p_str, allowed_ids=allowed_list)
            cycle_rows = await _run_cypher_data(neo, cycles_cypher, project_uuid=p_str, allowed_ids=allowed_list)
    except AuraUnavailableError:
        raise
    except Exception as exc:
        raise AuraUnavailableError(f"Neo4j architecture lint failed: {exc}") from exc

    issues: list[dict[str, Any]] = []

    seen_sup: set[tuple[str, str, str]] = set()
    for r in sup_rows:
        src = str(r.get("source_uuid") or "")
        dst = str(r.get("target_uuid") or "")
        etype = str(r.get("edge_type") or "")
        if src in allowed_ids and dst in allowed_ids and (src, dst, etype) not in seen_sup:
            seen_sup.add((src, dst, etype))
            issues.append(
                {
                    "rule": "superseded_still_relied_on",
                    "severity": "high",
                    "node_uuids": [src, dst],
                    "edge_types": [etype] if etype else [],
                    "detail": f"Active entity still links via {etype} to a superseded entity.",
                }
            )

    for r in unmet_rows:
        nid = str(r.get("node_uuid") or "")
        if nid in allowed_ids:
            issues.append(
                {
                    "rule": "unmet_requirements",
                    "severity": "medium",
                    "node_uuids": [nid],
                    "edge_types": ["SATISFIES"],
                    "detail": "Requirement or Constraint has no active SATISFIES edge.",
                }
            )

    for r in unjust_rows:
        nid = str(r.get("node_uuid") or "")
        if nid in allowed_ids:
            issues.append(
                {
                    "rule": "unjustified_decisions",
                    "severity": "low",
                    "node_uuids": [nid],
                    "edge_types": [],
                    "detail": "Decision is not connected by JUSTIFIES, SATISFIES, or RELIES_ON.",
                }
            )

    seen_block: set[tuple[str, str, str]] = set()
    for r in block_rows:
        qid = str(r.get("question_uuid") or "")
        tid = str(r.get("target_uuid") or "")
        etype = str(r.get("edge_type") or "")
        if qid in allowed_ids and tid in allowed_ids and (qid, tid, etype) not in seen_block:
            seen_block.add((qid, tid, etype))
            issues.append(
                {
                    "rule": "blocking_open_questions",
                    "severity": "high",
                    "node_uuids": [qid, tid],
                    "edge_types": [etype] if etype else [],
                    "detail": "Open Question is attached to an agreed Decision, Module, or Requirement.",
                }
            )

    seen_cycles: set[tuple[str, ...]] = set()
    for r in cycle_rows:
        raw_nodes = [str(n) for n in (r.get("cycle_nodes") or [])]
        if len(raw_nodes) < 3 or any(n not in allowed_ids for n in raw_nodes):
            continue
        key = canonical_cycle_key(raw_nodes)
        if not key or len(key) < 2 or len(set(key)) != len(key):
            continue
        if key in seen_cycles:
            continue
        seen_cycles.add(key)
        edges = [str(e) for e in (r.get("cycle_edges") or []) if e]
        issues.append(
            {
                "rule": "dependency_cycles",
                "severity": "high",
                "node_uuids": list(key),
                "edge_types": edges,
                "detail": f"Directed dependency cycle of length {len(key)} detected.",
            }
        )

    return issues


async def neo4j_fetch_scoped_topology(
    project_uuid: str,
    allowed_ids: set[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Fetch scoped nodes and directed edges from Neo4j for centrality and clustering."""
    if not allowed_ids:
        return [], []

    p_str = str(project_uuid)
    allowed_list = sorted(allowed_ids)

    nodes_cypher = """
    MATCH (n:Node {project_uuid: $project_uuid})
    WHERE n.node_uuid IN $allowed_ids
    RETURN n.node_uuid AS node_uuid,
           n.type AS type,
           n.layer AS layer,
           n.status AS status
    """

    edges_cypher = """
    MATCH (s:Node {project_uuid: $project_uuid})-[r]->(d:Node {project_uuid: $project_uuid})
    WHERE s.node_uuid IN $allowed_ids
      AND d.node_uuid IN $allowed_ids
    RETURN coalesce(r.edge_uuid, '') AS edge_uuid,
           s.node_uuid AS src_node,
           d.node_uuid AS dst_node,
           type(r) AS edge_type,
           r.kind AS kind,
           r.scope AS scope,
           coalesce(r.aspects, []) AS aspects
    """

    try:
        driver = get_driver()
        async with driver.session(database=settings.neo4j_database) as neo:
            raw_nodes = await _run_cypher_data(neo, nodes_cypher, project_uuid=p_str, allowed_ids=allowed_list)
            raw_edges = await _run_cypher_data(neo, edges_cypher, project_uuid=p_str, allowed_ids=allowed_list)
    except AuraUnavailableError:
        raise
    except Exception as exc:
        raise AuraUnavailableError(f"Neo4j topology fetch failed: {exc}") from exc

    nodes = [
        {
            "node_uuid": str(n["node_uuid"]),
            "type": n.get("type"),
            "layer": n.get("layer"),
            "status": n.get("status"),
        }
        for n in raw_nodes
        if str(n.get("node_uuid") or "") in allowed_ids
    ]
    edges = [
        _normalize_edge(e)
        for e in raw_edges
        if str(e.get("src_node") or "") in allowed_ids and str(e.get("dst_node") or "") in allowed_ids
    ]
    return nodes, edges


async def neo4j_path_between(
    project_uuid: str,
    start_node_uuid: str,
    end_node_uuid: str,
    allowed_ids: set[str],
    *,
    max_hops: int = 5,
) -> list[dict[str, Any]]:
    """Find shortest path up to `max_hops` between two allowed nodes without skipping blocked intermediates."""
    start_id = str(start_node_uuid)
    end_id = str(end_node_uuid)
    if start_id not in allowed_ids or end_id not in allowed_ids:
        return []
    if start_id == end_id:
        return [{"node_uuid": start_id, "edge": None}]

    hops = clamp_hops(max_hops, low=1, high=6)
    allowed_list = sorted(allowed_ids)

    cypher = f"""
    MATCH p = (a:Node {{project_uuid: $project_uuid, node_uuid: $start}})-[*1..{hops}]-(b:Node {{project_uuid: $project_uuid, node_uuid: $end}})
    WHERE ALL(x IN nodes(p) WHERE x.project_uuid = $project_uuid AND x.node_uuid IN $allowed_ids)
    RETURN [x IN nodes(p) | x.node_uuid] AS node_uuids,
           [rel IN relationships(p) | {{
               edge_uuid: coalesce(rel.edge_uuid, ''),
               type: type(rel),
               kind: rel.kind,
               src_node: startNode(rel).node_uuid,
               dst_node: endNode(rel).node_uuid
           }}] AS edges
    ORDER BY length(p) ASC
    LIMIT 1
    """

    try:
        driver = get_driver()
        async with driver.session(database=settings.neo4j_database) as neo:
            rows = await _run_cypher_data(
                neo,
                cypher,
                project_uuid=str(project_uuid),
                start=start_id,
                end=end_id,
                allowed_ids=allowed_list,
            )
    except AuraUnavailableError:
        raise
    except Exception as exc:
        raise AuraUnavailableError(f"Neo4j path_between failed: {exc}") from exc

    if not rows:
        return []

    row = rows[0]
    node_uuids = [str(n) for n in (row.get("node_uuids") or [])]
    edges = [dict(e) for e in (row.get("edges") or [])]
    if not node_uuids or any(n not in allowed_ids for n in node_uuids):
        return []
    for edge in edges:
        if str(edge.get("src_node") or "") not in allowed_ids or str(edge.get("dst_node") or "") not in allowed_ids:
            return []

    steps: list[dict[str, Any]] = [{"node_uuid": node_uuids[0], "edge": None}]
    for idx, nid in enumerate(node_uuids[1:]):
        e = edges[idx] if idx < len(edges) else None
        edge_info = (
            {
                "edge_uuid": str(e.get("edge_uuid") or ""),
                "type": e.get("type"),
                "kind": e.get("kind"),
                "src_node": str(e.get("src_node") or ""),
                "dst_node": str(e.get("dst_node") or ""),
            }
            if e
            else None
        )
        steps.append({"node_uuid": nid, "edge": edge_info})
    return steps


async def neo4j_multi_hop_traverse(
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
    """Deep multi-hop traversal from `seed_node_uuids` across `project_uuid` within `allowed_ids`."""
    seeds = [str(s) for s in dict.fromkeys(str(x) for x in seed_node_uuids) if str(s) in allowed_ids]
    if not seeds:
        return {"node_uuids": [], "hop_by_node": {}, "relationships": [], "paths": []}

    hops = clamp_hops(max_hops, low=1, high=5)
    valid_edges = validate_edge_types(edge_types, default=sorted(ALLOWED_EDGE_TYPES))
    valid_targets = validate_target_types(target_types)
    rel_spec = "|".join(valid_edges)
    allowed_list = sorted(allowed_ids)

    target_filter = "AND target.type IN $target_types" if valid_targets else ""
    cypher = f"""
    MATCH p = (seed:Node {{project_uuid: $project_uuid}})-[r:{rel_spec}*1..{hops}]-(target:Node {{project_uuid: $project_uuid}})
    WHERE seed.node_uuid IN $seeds
      AND target.node_uuid <> seed.node_uuid
      AND ALL(x IN nodes(p) WHERE x.project_uuid = $project_uuid AND x.node_uuid IN $allowed_ids)
      {target_filter}
    RETURN seed.node_uuid AS seed_uuid,
           target.node_uuid AS target_uuid,
           target.type AS target_type,
           target.layer AS target_layer,
           length(p) AS hop_distance,
           [x IN nodes(p) | x.node_uuid] AS path_nodes,
           [rel IN relationships(p) | {{
               edge_uuid: coalesce(rel.edge_uuid, ''),
               src_node: startNode(rel).node_uuid,
               dst_node: endNode(rel).node_uuid,
               edge_type: type(rel),
               kind: rel.kind,
               scope: rel.scope,
               aspects: coalesce(rel.aspects, [])
           }}] AS path_edges
    ORDER BY hop_distance ASC
    LIMIT 250
    """

    params: dict[str, Any] = {
        "project_uuid": str(project_uuid),
        "seeds": seeds,
        "allowed_ids": allowed_list,
    }
    if valid_targets:
        params["target_types"] = valid_targets

    try:
        driver = get_driver()
        async with driver.session(database=settings.neo4j_database) as neo:
            rows = await _run_cypher_data(neo, cypher, **params)
    except AuraUnavailableError:
        raise
    except Exception as exc:
        raise AuraUnavailableError(f"Neo4j multi-hop traversal failed: {exc}") from exc

    node_cap = max(len(seeds), min(int(max_nodes), 100))
    path_cap = max(1, min(int(max_paths), 50))
    hop_by_node: dict[str, int] = {s: 0 for s in seeds}
    selected_nodes: list[str] = list(seeds)
    selected_set: set[str] = set(seeds)

    ranked_rows: list[tuple[tuple[int, int, str], dict[str, Any]]] = []
    for row in rows:
        path_nodes = [str(n) for n in (row.get("path_nodes") or [])]
        raw_edges = [_normalize_edge(e) for e in (row.get("path_edges") or [])]
        target_id = str(row.get("target_uuid") or "")
        if not path_nodes or not target_id or any(n not in allowed_ids for n in path_nodes):
            continue
        if not _edges_allowed(raw_edges, allowed_ids):
            continue
        hop_dist = int(row.get("hop_distance") or len(raw_edges) or 1)
        is_why = 0 if (row.get("target_layer") == "Why" or any(e["edge_type"] in WHY_LAYER_EDGE_TYPES for e in raw_edges)) else 1
        ranked_rows.append(((hop_dist, is_why, target_id), {**row, "path_nodes": path_nodes, "path_edges": raw_edges, "hop_distance": hop_dist}))

    ranked_rows.sort(key=lambda item: item[0])

    paths_out: list[dict[str, Any]] = []
    rels_by_id: dict[str, dict[str, Any]] = {}
    seen_path_sigs: set[tuple[str, ...]] = set()

    for _, row in ranked_rows:
        p_nodes = row["path_nodes"]
        missing = [n for n in p_nodes if n not in selected_set]
        if len(selected_nodes) + len(missing) > node_cap:
            continue
        for idx, nid in enumerate(p_nodes):
            if nid not in selected_set:
                selected_set.add(nid)
                selected_nodes.append(nid)
            hop_est = idx
            if nid not in hop_by_node or hop_est < hop_by_node[nid]:
                hop_by_node[nid] = hop_est

        for edge in row["path_edges"]:
            rels_by_id[edge["edge_uuid"]] = edge

        sig = tuple(p_nodes)
        if sig not in seen_path_sigs and len(paths_out) < path_cap:
            seen_path_sigs.add(sig)
            paths_out.append(
                {
                    "seed_uuid": str(row.get("seed_uuid") or p_nodes[0]),
                    "target_uuid": str(row.get("target_uuid") or p_nodes[-1]),
                    "hop_distance": row["hop_distance"],
                    "node_uuids": p_nodes,
                    "edge_types": [e["edge_type"] for e in row["path_edges"]],
                }
            )

    return {
        "node_uuids": selected_nodes,
        "hop_by_node": hop_by_node,
        "relationships": list(rels_by_id.values()),
        "paths": paths_out,
    }


async def neo4j_project_graph_stats(project_uuid: str) -> dict[str, Any]:
    """Return total nodes, relationships, and type breakdowns for `project_uuid` from Neo4j."""
    p_str = str(project_uuid)
    node_cypher = """
    MATCH (n:Node {project_uuid: $project_uuid})
    RETURN coalesce(n.type, 'Other') AS node_type, count(n) AS cnt
    """
    rel_cypher = """
    MATCH (:Node {project_uuid: $project_uuid})-[r]->(:Node {project_uuid: $project_uuid})
    RETURN type(r) AS rel_type, count(r) AS cnt
    """
    try:
        driver = get_driver()
        async with driver.session(database=settings.neo4j_database) as neo:
            node_rows = await _run_cypher_data(neo, node_cypher, project_uuid=p_str)
            rel_rows = await _run_cypher_data(neo, rel_cypher, project_uuid=p_str)
    except AuraUnavailableError:
        raise
    except Exception as exc:
        raise AuraUnavailableError(f"Graph stats query failed: {exc}") from exc

    node_types: dict[str, int] = {}
    for row in node_rows:
        nt = str(row.get("node_type") or "Other")
        cnt = int(row.get("cnt") or 0)
        if cnt > 0:
            node_types[nt] = node_types.get(nt, 0) + cnt

    relationship_types: dict[str, int] = {}
    for row in rel_rows:
        rt = str(row.get("rel_type") or "RELATED")
        cnt = int(row.get("cnt") or 0)
        if cnt > 0:
            relationship_types[rt] = relationship_types.get(rt, 0) + cnt

    return {
        "total_nodes": sum(node_types.values()),
        "total_relationships": sum(relationship_types.values()),
        "node_types": node_types,
        "relationship_types": relationship_types,
    }
