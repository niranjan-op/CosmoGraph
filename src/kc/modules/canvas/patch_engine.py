"""Semantic patch validation and deterministic Mermaid mirroring for canvas boards."""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from src.kc.modules.canvas.schemas import (
    SemanticBoardPatch,
    SemanticEdge,
    SemanticFrame,
    SemanticNode,
    infer_semantic_node_kind,
)

MAX_BOARD_NODES = 80
MAX_BOARD_EDGES = 140


@dataclass
class TopologyLintReport:
    passed: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    normalized_index: dict[str, Any] = field(default_factory=dict)


def _longest_simple_chain_depth(node_ids: list[str], edges: list[dict[str, Any]]) -> int:
    adj: dict[str, list[str]] = defaultdict(list)
    indeg: dict[str, int] = {nid: 0 for nid in node_ids}
    node_set = set(node_ids)
    for edge in edges:
        src = str(edge.get("source") or "")
        dst = str(edge.get("target") or "")
        if src in node_set and dst in node_set and src != dst:
            adj[src].append(dst)
            indeg[dst] = indeg.get(dst, 0) + 1

    roots = [nid for nid in node_ids if indeg.get(nid, 0) == 0] or node_ids[:1]
    best = 1

    def _dfs(curr: str, visited: set[str], depth: int) -> None:
        nonlocal best
        best = max(best, depth)
        if depth >= 16:
            return
        for nxt in adj.get(curr, []):
            if nxt not in visited:
                visited.add(nxt)
                _dfs(nxt, visited, depth + 1)
                visited.remove(nxt)

    for root in roots[:6]:
        _dfs(root, {root}, 1)
    return best


def lint_semantic_board(index: dict[str, Any]) -> TopologyLintReport:
    """Deterministically audit a semantic board for layout & architectural clarity.

    Applies safe auto-fixes (heuristic kind enrichment, LR->TB flip on long linear chains)
    and flags error-level topology smells (flat 1D sausages, monotone kinds, missing frames)
    so the Diagram Architect can run a targeted repair pass when needed.
    """
    normalized = {
        "direction": "TB" if str(index.get("direction") or "LR").upper() == "TB" else "LR",
        "frames": [dict(f) for f in (index.get("frames") or []) if isinstance(f, dict) and f.get("id")],
        "nodes": [dict(n) for n in (index.get("nodes") or []) if isinstance(n, dict) and n.get("id")],
        "edges": [dict(e) for e in (index.get("edges") or []) if isinstance(e, dict) and e.get("id")],
    }
    errors: list[str] = []
    warnings: list[str] = []

    nodes = normalized["nodes"]
    edges = normalized["edges"]
    frames = normalized["frames"]
    frame_ids = {str(f["id"]) for f in frames}
    node_ids = [str(n["id"]) for n in nodes]
    node_set = set(node_ids)

    # Safe auto-fix 1: heuristic kind enrichment on generic 'process' nodes with clear signals
    for node in nodes:
        if str(node.get("kind") or "process") == "process":
            inferred = infer_semantic_node_kind(str(node["id"]), str(node.get("label") or ""), "process")
            node["kind"] = inferred
        if node.get("group_id") and str(node["group_id"]) not in frame_ids:
            node["group_id"] = None

    # Clean dangling edges
    valid_edges: list[dict[str, Any]] = []
    for edge in edges:
        src = str(edge.get("source") or "")
        dst = str(edge.get("target") or "")
        if src in node_set and dst in node_set and src != dst:
            valid_edges.append(edge)
    normalized["edges"] = valid_edges

    if len(nodes) == 0:
        normalized["mermaid"] = ""
        return TopologyLintReport(passed=True, errors=[], warnings=[], normalized_index=normalized)

    out_deg: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for edge in valid_edges:
        out_deg[str(edge["source"])].append(edge)

    distinct_kinds = {str(n.get("kind") or "process") for n in nodes}
    max_out = max((len(out_deg[nid]) for nid in node_ids), default=0)
    has_decision_or_store = any(str(n.get("kind")) in ("decision", "store") for n in nodes)
    grouped_count = sum(1 for n in nodes if n.get("group_id") in frame_ids)

    # Rule 1: Anti-Sausage (flat 1D chain with >= 5 nodes, no branching/stores, no frames)
    if len(nodes) >= 5 and len(frames) == 0 and not has_decision_or_store and max_out <= 1:
        errors.append(
            "Flat 1D chain detected: break the flow into 2-4 named frames (swimlanes/stages) "
            "and include distinct node kinds (actor, decision branch, or data store)."
        )

    # Rule 2: Kind Diversity (>= 4 nodes all identical kind)
    if len(nodes) >= 4 and len(distinct_kinds) == 1:
        only_kind = next(iter(distinct_kinds))
        errors.append(
            f"All {len(nodes)} nodes use the same kind ({only_kind!r}). Differentiate actors, "
            "processes, decisions, data stores, modules, or external services."
        )

    # Rule 3: Compound Frame Grouping (>= 5 nodes should use frames)
    if len(nodes) >= 5 and (len(frames) == 0 or grouped_count < len(nodes) * 0.5):
        errors.append(
            "Boards with 5+ nodes should organize at least half of nodes into 2-4 named `frames` "
            "(using `group_id`) so the layout forms clear stages or architectural tiers."
        )

    # Rule 4: Decision branches should carry clear labels
    for node in nodes:
        if str(node.get("kind")) == "decision":
            outs = out_deg.get(str(node["id"]), [])
            if len(outs) >= 2 and any(not str(e.get("label") or "").strip() for e in outs):
                warnings.append(
                    f"Decision node {node.get('label')!r} has unlabeled outgoing branches (add Yes/No or condition labels)."
                )

    # Rule 5: Verbose node labels
    for node in nodes:
        lbl = str(node.get("label") or "")
        if len(lbl) > 42:
            warnings.append(f"Node label {lbl!r} exceeds 42 chars; shorten to 2-5 words.")

    # Rule 6: Direction / aspect-ratio auto-fix ONLY for unframed deep linear chains
    chain_depth = _longest_simple_chain_depth(node_ids, valid_edges)
    branching_factor = (len(valid_edges) / max(1, len(nodes))) if nodes else 1.0
    if len(frames) == 0 and normalized["direction"] == "LR" and chain_depth > 5 and branching_factor < 1.35:
        normalized["direction"] = "TB"
        warnings.append("Auto-switched layout direction from LR to TB for balanced vertical aspect ratio.")

    normalized["mermaid"] = semantic_index_to_mermaid(normalized)
    return TopologyLintReport(
        passed=len(errors) == 0,
        errors=errors,
        warnings=warnings,
        normalized_index=normalized,
    )


def auto_frame_semantic_index(index: dict[str, Any]) -> dict[str, Any]:
    """Deterministically group ungrouped 5+ node boards into logical swimlane frames.

    Avoids firing a slow second LLM repair pass just to add compound frames.
    """
    nodes = [dict(n) for n in (index.get("nodes") or []) if isinstance(n, dict) and n.get("id")]
    frames = [dict(f) for f in (index.get("frames") or []) if isinstance(f, dict) and f.get("id")]
    edges = [dict(e) for e in (index.get("edges") or []) if isinstance(e, dict) and e.get("id")]
    frame_ids = {str(f["id"]) for f in frames}
    grouped_count = sum(1 for n in nodes if n.get("group_id") in frame_ids)

    # Also auto-split when 6+ nodes are all crammed into a single flat frame
    single_flat_frame = len(nodes) >= 6 and len(frames) <= 1
    if len(nodes) < 5 or (not single_flat_frame and frames and grouped_count >= len(nodes) * 0.5):
        return index
    if single_flat_frame:
        frames = []
        frame_ids = set()
        for n in nodes:
            n["group_id"] = None

    # Partition nodes by topological BFS distance from roots into 2-3 clean stages
    node_ids = [str(n["id"]) for n in nodes]
    node_set = set(node_ids)
    adj: dict[str, list[str]] = defaultdict(list)
    indeg: dict[str, int] = {nid: 0 for nid in node_ids}
    for edge in edges:
        src = str(edge.get("source") or "")
        dst = str(edge.get("target") or "")
        if src in node_set and dst in node_set and src != dst:
            adj[src].append(dst)
            indeg[dst] += 1

    depth: dict[str, int] = {}
    queue = [nid for nid in node_ids if indeg[nid] == 0] or [node_ids[0]]
    for nid in queue:
        depth[nid] = 0
    idx = 0
    while idx < len(queue):
        curr = queue[idx]
        idx += 1
        for nxt in adj.get(curr, []):
            if nxt not in depth:
                depth[nxt] = depth[curr] + 1
                queue.append(nxt)
    for pos, nid in enumerate(node_ids):
        depth.setdefault(nid, pos)

    ordered = sorted(nodes, key=lambda n: (depth[str(n["id"])], node_ids.index(str(n["id"]))))
    stage_count = 3 if len(ordered) >= 6 else 2
    stage_defs = (
        [("stage_entry", "1. Entry & Trigger"), ("stage_core", "2. Core Flow"), ("stage_data", "3. Outcome & Data")]
        if stage_count == 3
        else [("stage_entry", "1. Entry & Flow"), ("stage_outcome", "2. Processing & Data")]
    )
    chunk_size = max(1, (len(ordered) + stage_count - 1) // stage_count)
    used_stages: set[str] = set()
    for pos, node in enumerate(ordered):
        if node.get("group_id") in frame_ids:
            continue
        # Place dedicated data stores/external integrations in the final stage when 3 stages exist
        if stage_count == 3 and str(node.get("kind")) in ("store", "external"):
            sid = stage_defs[-1][0]
        else:
            sid = stage_defs[min(pos // chunk_size, stage_count - 1)][0]
        node["group_id"] = sid
        used_stages.add(sid)

    existing_frame_ids = {str(f["id"]) for f in frames}
    for sid, label in stage_defs:
        if sid in used_stages and sid not in existing_frame_ids:
            frames.append({"id": sid, "label": label})

    updated = {
        "direction": "LR",
        "frames": frames,
        "nodes": ordered,
        "edges": edges,
    }
    updated["mermaid"] = semantic_index_to_mermaid(updated)
    return updated


def _sanitize_mermaid_id(raw_id: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_]", "_", raw_id.strip())
    if not cleaned or cleaned[0].isdigit():
        cleaned = f"n_{cleaned}"
    return cleaned[:48]


def _sanitize_mermaid_label(raw_label: str, max_len: int = 56) -> str:
    cleaned = re.sub(r'["`\[\](){}<>|;\r\n]+', " ", raw_label)
    cleaned = " ".join(cleaned.split())
    return cleaned[:max_len] if cleaned else "Item"


def semantic_index_to_mermaid(index: dict[str, Any]) -> str:
    """Render a board's semantic index dict into a valid Mermaid flowchart diagram."""
    raw_nodes = list(index.get("nodes") or [])[:MAX_BOARD_NODES]
    if not raw_nodes:
        return ""

    direction = "TB" if str(index.get("direction") or "LR").upper() == "TB" else "LR"
    lines: list[str] = [f"flowchart {direction}"]

    frames = {
        str(f.get("id")): _sanitize_mermaid_label(str(f.get("label") or f.get("id") or "Group"), 40)
        for f in (index.get("frames") or [])
        if isinstance(f, dict) and f.get("id")
    }

    nodes_by_id: dict[str, dict[str, Any]] = {}
    grouped: dict[str, list[dict[str, Any]]] = {}
    ungrouped: list[dict[str, Any]] = []
    for raw in raw_nodes:
        if not isinstance(raw, dict) or not raw.get("id"):
            continue
        nid = str(raw["id"])
        nodes_by_id[nid] = raw
        gid = str(raw.get("group_id") or "").strip()
        if gid and gid in frames:
            grouped.setdefault(gid, []).append(raw)
        else:
            ungrouped.append(raw)

    def _node_line(node: dict[str, Any], indent: str = "    ") -> str:
        mid = _sanitize_mermaid_id(str(node["id"]))
        lbl = _sanitize_mermaid_label(str(node.get("label") or node["id"]))
        kind = str(node.get("kind") or "process")
        if kind == "store":
            return f'{indent}{mid}[("{lbl}")]'
        if kind in ("actor", "external"):
            return f'{indent}{mid}(["{lbl}"])'
        if kind == "decision":
            return f'{indent}{mid}{{"{lbl}"}}'
        if kind == "runtime":
            return f'{indent}{mid}[["{lbl}"]]'
        return f'{indent}{mid}["{lbl}"]'

    for gid, items in grouped.items():
        lines.append(f'    subgraph {_sanitize_mermaid_id(gid)}["{frames[gid]}"]')
        for item in items:
            lines.append(_node_line(item, "        "))
        lines.append("    end")

    for item in ungrouped:
        lines.append(_node_line(item))

    edge_count = 0
    for raw_edge in (index.get("edges") or []):
        if not isinstance(raw_edge, dict):
            continue
        src = str(raw_edge.get("source") or "")
        dst = str(raw_edge.get("target") or "")
        if src not in nodes_by_id or dst not in nodes_by_id or src == dst:
            continue
        src_m = _sanitize_mermaid_id(src)
        dst_m = _sanitize_mermaid_id(dst)
        lbl = _sanitize_mermaid_label(str(raw_edge.get("label") or ""), 40)
        dashed = str(raw_edge.get("style") or "solid") == "dashed"
        if lbl:
            arrow = f"-. {lbl} .->" if dashed else f"-->|{lbl}|"
        else:
            arrow = "-.->" if dashed else "-->"
        lines.append(f"    {src_m} {arrow} {dst_m}")
        edge_count += 1
        if edge_count >= MAX_BOARD_EDGES:
            break

    return "\n".join(lines)


def apply_semantic_patch_to_index(
    current_index: dict[str, Any] | None,
    patch: SemanticBoardPatch,
) -> tuple[dict[str, Any], list[str]]:
    """Apply a validated `SemanticBoardPatch` to a board's semantic index dict.

    Returns `(updated_index, warnings)`. Dangling edges (referencing missing nodes) are dropped
    and reported in `warnings` so callers can inform the agent without corrupting board state.
    """
    base = dict(current_index or {})
    warnings: list[str] = []

    frames_map: dict[str, dict[str, Any]] = {
        str(f["id"]): dict(f)
        for f in (base.get("frames") or [])
        if isinstance(f, dict) and f.get("id")
    }
    nodes_map: dict[str, dict[str, Any]] = {
        str(n["id"]): dict(n)
        for n in (base.get("nodes") or [])
        if isinstance(n, dict) and n.get("id")
    }
    edges_map: dict[str, dict[str, Any]] = {
        str(e["id"]): dict(e)
        for e in (base.get("edges") or [])
        if isinstance(e, dict) and e.get("id")
    }

    remove_set = {rid.strip() for rid in patch.remove_ids if rid and rid.strip()}
    for rid in remove_set:
        frames_map.pop(rid, None)
        nodes_map.pop(rid, None)
        edges_map.pop(rid, None)

    # Clear group_id references to removed frames
    for node in nodes_map.values():
        if node.get("group_id") in remove_set:
            node["group_id"] = None

    for frame in patch.upsert_frames:
        f_obj = frame if isinstance(frame, SemanticFrame) else SemanticFrame.model_validate(frame)
        frames_map[f_obj.id] = f_obj.model_dump()

    for node in patch.upsert_nodes:
        n_obj = node if isinstance(node, SemanticNode) else SemanticNode.model_validate(node)
        existing = nodes_map.get(n_obj.id, {})
        merged = n_obj.model_dump()
        if not merged.get("graph_node_uuid") and existing.get("graph_node_uuid"):
            merged["graph_node_uuid"] = existing["graph_node_uuid"]
        nodes_map[n_obj.id] = merged

    for edge in patch.upsert_edges:
        e_obj = edge if isinstance(edge, SemanticEdge) else SemanticEdge.model_validate(edge)
        if e_obj.source == e_obj.target:
            warnings.append(f"Skipped self-loop edge {e_obj.id!r} on {e_obj.source!r}")
            continue
        edges_map[e_obj.id] = e_obj.model_dump()

    # Cap nodes BEFORE validating edges so dropped nodes never leave dangling edges.
    if len(nodes_map) > MAX_BOARD_NODES:
        warnings.append(f"Board node cap ({MAX_BOARD_NODES}) reached; truncated excess nodes")
        kept_node_items = list(nodes_map.items())[:MAX_BOARD_NODES]
        nodes_map = dict(kept_node_items)

    # Validate edge endpoints after all node additions/removals/capping
    valid_edges: list[dict[str, Any]] = []
    for edge_id, edge in edges_map.items():
        src = str(edge.get("source") or "")
        dst = str(edge.get("target") or "")
        if src not in nodes_map or dst not in nodes_map:
            warnings.append(f"Dropped dangling edge {edge_id!r} ({src!r} -> {dst!r})")
            continue
        valid_edges.append(edge)

    if len(valid_edges) > MAX_BOARD_EDGES:
        warnings.append(f"Board edge cap ({MAX_BOARD_EDGES}) reached; truncated excess edges")
        valid_edges = valid_edges[:MAX_BOARD_EDGES]

    updated = {
        "direction": patch.direction,
        "frames": list(frames_map.values()),
        "nodes": list(nodes_map.values()),
        "edges": valid_edges,
    }
    updated["mermaid"] = semantic_index_to_mermaid(updated)
    return updated, warnings
