"""Graph-RAG context assembly, exact node vector search, bounded tool follow-up loop,
and two-phase structured-citation answer synthesis (D003, D007, D017, D019, D022, D023)."""
from __future__ import annotations

import json
import uuid
from typing import Any, Literal

from sqlalchemy import text

from src.kc.core.config import settings
from src.kc.core.db import SessionLocal
from src.kc.modules.graph import analytics, read_tools
from src.kc.modules.ingestion.embedder import EMBED_DIMS, embed_query
from src.kc.modules.search.hybrid import search_chunks

MAX_CONTEXT_CHARS = 24000
MAX_TOOL_CALLS_PER_TURN = 4


TOOL_DECLARATIONS: list[dict[str, Any]] = [
    {
        "type": "function",
        "name": "search_chunks",
        "description": "Run hybrid (BM25 + HNSW + RRF) search over the project's document chunks for a specific follow-up query.",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search query for document chunks"},
                "k": {"type": "integer", "description": "Number of chunks to retrieve (1-10)", "default": 5},
            },
            "required": ["query"],
        },
    },
    {
        "type": "function",
        "name": "search_nodes",
        "description": "Search knowledge graph nodes by semantic vector similarity and expand 1-hop relationships.",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Concept, decision, or module to search in graph nodes"},
                "k": {"type": "integer", "description": "Number of seed nodes to retrieve (1-10)", "default": 5},
            },
            "required": ["query"],
        },
    },
    {
        "type": "function",
        "name": "get_node_neighbours",
        "description": "Fetch 1-hop incoming and outgoing relationships and neighbour nodes for a specific node_uuid.",
        "parameters": {
            "type": "object",
            "properties": {
                "node_uuid": {"type": "string", "description": "UUID of the graph node"},
            },
            "required": ["node_uuid"],
        },
    },
    {
        "type": "function",
        "name": "get_why_decision",
        "description": "Fetch the rationale, supporting evidence excerpts, and related nodes for a Decision node_uuid.",
        "parameters": {
            "type": "object",
            "properties": {
                "node_uuid": {"type": "string", "description": "UUID of the Decision node"},
            },
            "required": ["node_uuid"],
        },
    },
    {
        "type": "function",
        "name": "get_path_between",
        "description": "Find the shortest multi-hop path (up to 5 hops) between two node_uuids in the project knowledge graph.",
        "parameters": {
            "type": "object",
            "properties": {
                "start_node_uuid": {"type": "string", "description": "Start node UUID"},
                "end_node_uuid": {"type": "string", "description": "End node UUID"},
            },
            "required": ["start_node_uuid", "end_node_uuid"],
        },
    },
    {
        "type": "function",
        "name": "analyze_impact",
        "description": "Trace multi-hop upstream/downstream blast radius (1-5 hops) from a decision, assumption, requirement, or module node_uuid.",
        "parameters": {
            "type": "object",
            "properties": {
                "node_uuid": {"type": "string", "description": "Root node_uuid to analyze blast radius from"},
                "direction": {
                    "type": "string",
                    "description": "Traversal direction: 'both', 'incoming' (what relies on it), or 'outgoing' (what it affects)",
                    "default": "both",
                },
                "max_hops": {"type": "integer", "description": "Maximum traversal depth (1-5)", "default": 4},
            },
            "required": ["node_uuid"],
        },
    },
    {
        "type": "function",
        "name": "audit_architecture_drift",
        "description": "Run 5 architectural drift checks across the graph: superseded dependencies, unmet requirements, unjustified decisions, blocking open questions, and dependency cycles.",
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "type": "function",
        "name": "analyze_graph_structure",
        "description": "Compute PageRank centrality and subsystem clusters to find the most load-bearing decisions, modules, and architecture communities.",
        "parameters": {
            "type": "object",
            "properties": {
                "top_k": {"type": "integer", "description": "Number of top ranked hub nodes to return (1-20)", "default": 8},
            },
        },
    },
    {
        "type": "function",
        "name": "trace_multi_hop_context",
        "description": "Run deep multi-hop reasoning (2-5 hops) from one or more seed node_uuids to uncover indirect paths, rationales, and cross-layer chains.",
        "parameters": {
            "type": "object",
            "properties": {
                "seed_node_uuids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Starting node_uuids from the current graph context",
                },
                "max_hops": {"type": "integer", "description": "Maximum traversal depth (1-5)", "default": 3},
                "edge_types": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional edge type allowlist (e.g. RELIES_ON, JUSTIFIES, SUPERSEDES, FLOWS_TO)",
                },
                "target_types": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional target node type filter (e.g. Decision, Module, Requirement, Constraint)",
                },
            },
            "required": ["seed_node_uuids"],
        },
    },
    {
        "type": "function",
        "name": "get_superseded_by",
        "description": "Check which Decision node(s) supersede a given node_uuid (full or partial scope).",
        "parameters": {
            "type": "object",
            "properties": {
                "node_uuid": {"type": "string", "description": "UUID of the node to check"},
            },
            "required": ["node_uuid"],
        },
    },
    {
        "type": "function",
        "name": "get_open_questions",
        "description": "List all currently open Question nodes in the project's knowledge graph.",
        "parameters": {"type": "object", "properties": {}},
    },
]


async def search_nodes_by_vector(
    session: Any,
    project_uuid: str,
    query_embedding: list[float],
    allowed_ids: set[str],
    k_nodes: int = 5,
) -> list[tuple[str, float]]:
    """Exact cosine distance scan over `nodes` in `project_uuid` filtered to `allowed_ids`.
    Accepts `embed_model IS NULL` and `dims IS NULL` so pre-migration nodes remain searchable."""
    if not allowed_ids or k_nodes <= 0:
        return []
    p_str = str(uuid.UUID(str(project_uuid)))
    allowed_list = [str(uuid.UUID(str(nid))) for nid in allowed_ids]

    rows = (
        await session.execute(
            text(
                """
                SELECT node_uuid, 1 - (embedding <=> CAST(:vec AS vector)) AS similarity
                FROM nodes
                WHERE project_uuid = :p
                  AND embedding IS NOT NULL
                  AND (embed_model IS NULL OR embed_model = :model)
                  AND (dims IS NULL OR dims = :dims)
                  AND node_uuid = ANY(CAST(:allowed AS uuid[]))
                ORDER BY embedding <=> CAST(:vec AS vector) ASC
                LIMIT :k
                """
            ),
            {
                "p": p_str,
                "vec": str(query_embedding),
                "model": settings.embed_model,
                "dims": EMBED_DIMS,
                "allowed": allowed_list,
                "k": int(k_nodes),
            },
        )
    ).all()
    return [(str(r.node_uuid), float(r.similarity)) for r in rows]


async def _find_chunk_linked_nodes(
    session: Any,
    project_uuid: str,
    chunks: list[dict[str, Any]],
    allowed_ids: set[str],
) -> list[str]:
    """Collect `node_uuid`s linked to the retrieved chunks via `chunks.node_uuid` or `node_evidence`,
    explicitly intersected with `allowed_ids`."""
    if not chunks or not allowed_ids:
        return []
    direct = [str(c["node_uuid"]) for c in chunks if c.get("node_uuid") and str(c["node_uuid"]) in allowed_ids]
    chunk_ids = [str(c["chunk_id"]) for c in chunks]
    rows = (
        await session.execute(
            text(
                """
                SELECT DISTINCT ne.node_uuid
                FROM node_evidence ne
                JOIN evidence e ON e.id = ne.evidence_id
                WHERE e.project_uuid = :p
                  AND e.kind = 'chunk'
                  AND e.ref = ANY(:cids)
                  AND ne.node_uuid IS NOT NULL
                """
            ),
            {"p": str(project_uuid), "cids": chunk_ids},
        )
    ).scalars().all()
    evidenced = [str(nid) for nid in rows if str(nid) in allowed_ids]
    return list(dict.fromkeys([*direct, *evidenced]))


def format_context_within_budget(
    chunks: list[dict[str, Any]],
    graph: dict[str, Any],
    tool_outputs: list[dict[str, Any]] | None = None,
    max_chars: int = MAX_CONTEXT_CHARS,
    doc_names: dict[str, str] | None = None,
) -> str:
    """Assemble retrieved chunks, seed nodes, relationships, neighbour nodes, and tool outputs
    within `max_chars`, prioritizing chunks and seed nodes first.

    Each chunk header carries a ready-made human `cite_as` reference (filename, page, paragraph)
    so the model cites what the user can see instead of internal identifiers."""
    from src.kc.modules.chat.citations import format_page_paragraph_label

    names = doc_names or {}
    sections: list[str] = []
    used = 0

    def _try_append(block: str) -> bool:
        nonlocal used
        if used + len(block) > max_chars and sections:
            return False
        sections.append(block)
        used += len(block)
        return True

    if chunks:
        _try_append("=== RETRIEVED DOCUMENT CHUNKS ===")
        for c in chunks:
            heading = c.get("heading_path") or "root"
            p_start = c.get("page_start") or 1
            p_end = c.get("page_end") or p_start
            pages = f"{p_start}-{p_end}"
            payload = c.get("payload") or {}
            para_s = c.get("para_start") or payload.get("para_start") or (int(c.get("ordinal") or 0) + 1)
            para_e = c.get("para_end") or payload.get("para_end") or para_s
            paras = f"{para_s}-{para_e}"
            filename = c.get("filename") or names.get(str(c.get("doc_uuid"))) or "source document"
            cite_as = f"({filename}, {format_page_paragraph_label(c)[0]})"
            block = (
                f"[CHUNK chunk_id={c['chunk_id']} doc_uuid={c['doc_uuid']} source={filename!r} "
                f"heading={heading!r} pages={pages} paragraphs={paras} cite_as={cite_as!r}]\n{c['text']}\n"
            )
            if not _try_append(block):
                break

    nodes = graph.get("nodes") or []
    rels = graph.get("relationships") or []
    ev_by_node = graph.get("evidence_by_node") or {}

    if nodes:
        _try_append("\n=== SYNTHESIZED ARCHITECTURAL CONTEXT (Backed by Document Chunks) ===")
        # Seeds are already ordered first by expand_subgraph
        for n in nodes:
            nid = n["node_uuid"]
            evs = ev_by_node.get(nid) or n.get("evidence") or []
            ev_text = "; ".join(
                f"(source_chunk_id={e['ref']} doc_uuid={e.get('doc_uuid')}) {e.get('excerpt') or ''}"
                for e in evs[:3]
            )
            desc = n.get("text") or n.get("summary") or "(summary omitted due to mixed source selection)"
            block = (
                f"[NODE node_uuid={nid} type={n['type']} layer={n.get('layer')} "
                f"name={n['name']!r} status={n.get('status')} seed={n.get('is_seed', False)}]\n"
                f"Description: {desc}\n"
                + (f"Source Document Evidence: {ev_text}\n" if ev_text else "")
            )
            if not _try_append(block):
                break

    if rels:
        _try_append("\n=== KNOWLEDGE GRAPH RELATIONSHIPS ===")
        for r in rels:
            scope_str = f" scope={r['scope']} aspects={r.get('aspects')}" if r.get("scope") else ""
            line = f"[EDGE {r['src_node']} -[{r['edge_type']}{scope_str}]-> {r['dst_node']}]"
            if not _try_append(line):
                break

    if tool_outputs:
        _try_append("\n=== FOLLOW-UP TOOL OUTPUTS ===")
        for item in tool_outputs:
            result = item.get("result")
            is_empty_result = (
                result == []
                or (
                    isinstance(result, dict)
                    and not result.get("nodes")
                    and not result.get("relationships")
                    and set(result.keys()).issubset({"nodes", "relationships"})
                )
            )
            rendered_result = "(no matching records found)" if is_empty_result else json.dumps(result)
            block = (
                f'<tool_output name="{item["tool"]}" args={json.dumps(item["args"])}>\n'
                f"{rendered_result}\n"
                "</tool_output>\n"
            )
            if not _try_append(block):
                break

    return "\n".join(sections)


async def retrieve_context(
    project_uuid: str,
    query: str,
    excluded_docs: list[str] | None = None,
    convo_uuid: str | None = None,
    k_chunks: int = 8,
    k_nodes: int = 5,
    search_mode: Literal["hybrid", "vector", "keyword"] = "hybrid",
    use_graph: bool = True,
) -> dict[str, Any]:
    """Run deterministic initial retrieval:
    1. Embed query once (when needed by chunk vector/hybrid search or graph node vector search).
    2. Retrieve top-`k_chunks` via `search_chunks`.
    3. If `use_graph=True`, resolve `allowed_ids`, search `nodes.embedding`, intersect chunk-linked
       nodes with `allowed_ids`, and expand 1-hop subgraph with seed-first caps and Postgres hydration."""
    clean_q = query.strip()
    if not clean_q:
        raise ValueError("Query must not be empty")

    needs_embedding = (search_mode in ("hybrid", "vector")) or use_graph
    q_emb = await embed_query(clean_q) if needs_embedding else None
    embed_queries = 1 if needs_embedding else 0

    async with SessionLocal() as session:
        chunks = await search_chunks(
            session,
            project_uuid,
            clean_q,
            query_embedding=q_emb,
            k=k_chunks,
            excluded_docs=excluded_docs,
            search_mode=search_mode,
        )

        if not use_graph:
            return {
                "chunks": chunks,
                "graph": {
                    "nodes": [],
                    "relationships": [],
                    "evidence_by_node": {},
                    "graph_source": "none",
                },
                "embed_queries": embed_queries,
            }

        allowed_ids = await read_tools.get_allowed_node_ids(
            project_uuid,
            excluded_docs=excluded_docs,
            convo_uuid=convo_uuid,
        )
        assert q_emb is not None
        vec_node_hits = await search_nodes_by_vector(
            session,
            project_uuid,
            q_emb,
            allowed_ids=allowed_ids,
            k_nodes=k_nodes,
        )
        vec_seeds = [nid for nid, _ in vec_node_hits if nid in allowed_ids]
        chunk_seeds = await _find_chunk_linked_nodes(session, project_uuid, chunks, allowed_ids)

    # Explicit intersection with allowed_ids + strict seed cap: vector seeds first, then chunk-linked seeds
    max_seeds = min(k_nodes * 2, read_tools.MAX_SUBGRAPH_NODES)
    seed_node_uuids = [
        nid
        for nid in dict.fromkeys([*vec_seeds, *chunk_seeds])
        if nid in allowed_ids
    ][:max_seeds]

    subgraph = await read_tools.expand_subgraph(
        project_uuid=project_uuid,
        seed_node_uuids=seed_node_uuids,
        excluded_docs=excluded_docs,
        convo_uuid=convo_uuid,
    )

    return {
        "chunks": chunks,
        "graph": subgraph,
        "embed_queries": embed_queries,
    }


async def _execute_bound_tool(
    name: str,
    args: dict[str, Any],
    *,
    project_uuid: str,
    excluded_docs: list[str] | None,
    convo_uuid: str | None,
    search_mode: Literal["hybrid", "vector", "keyword"],
) -> tuple[Any, int]:
    """Execute a read-only tool with `project_uuid` and `excluded_docs` strictly bound server-side.
    Returns `(tool_result, extra_embed_queries)`."""
    if name == "search_chunks":
        q = str(args.get("query") or "").strip()
        k = max(1, min(int(args.get("k", 5)), 10))
        if not q:
            return [], 0
        async with SessionLocal() as session:
            rows = await search_chunks(
                session,
                project_uuid,
                q,
                k=k,
                excluded_docs=excluded_docs,
                search_mode=search_mode,
            )
        return rows, (1 if search_mode in ("hybrid", "vector") else 0)

    if name == "search_nodes":
        q = str(args.get("query") or "").strip()
        k = max(1, min(int(args.get("k", 5)), 10))
        if not q:
            return {"nodes": [], "relationships": []}, 0
        q_emb = await embed_query(q)
        allowed_ids = await read_tools.get_allowed_node_ids(project_uuid, excluded_docs, convo_uuid=convo_uuid)
        async with SessionLocal() as session:
            hits = await search_nodes_by_vector(session, project_uuid, q_emb, allowed_ids, k_nodes=k)
        sub = await read_tools.expand_subgraph(
            project_uuid,
            [nid for nid, _ in hits],
            excluded_docs=excluded_docs,
            convo_uuid=convo_uuid,
        )
        return sub, 1

    if name == "get_node_neighbours":
        nid = str(args.get("node_uuid") or "")
        return await read_tools.neighbours(project_uuid, nid, excluded_docs=excluded_docs), 0

    if name == "get_why_decision":
        nid = str(args.get("node_uuid") or "")
        return await read_tools.why_decision(project_uuid, nid, excluded_docs=excluded_docs), 0

    if name == "get_path_between":
        s_id = str(args.get("start_node_uuid") or "")
        e_id = str(args.get("end_node_uuid") or "")
        return await read_tools.path_between(project_uuid, s_id, e_id, excluded_docs=excluded_docs), 0

    if name == "get_superseded_by":
        nid = str(args.get("node_uuid") or "")
        return await read_tools.superseded_by(project_uuid, nid, excluded_docs=excluded_docs), 0

    if name == "get_open_questions":
        return await read_tools.open_questions(project_uuid, excluded_docs=excluded_docs), 0

    if name == "analyze_impact":
        nid = str(args.get("node_uuid") or "").strip()
        raw_dir = str(args.get("direction") or "both").strip().lower()
        direction: Literal["both", "incoming", "outgoing"] = (
            raw_dir if raw_dir in ("both", "incoming", "outgoing") else "both"  # type: ignore[assignment]
        )
        max_hops = max(1, min(int(args.get("max_hops") or 4), 5))
        return (
            await analytics.impact_analysis(
                project_uuid,
                nid,
                excluded_docs=excluded_docs,
                convo_uuid=convo_uuid,
                direction=direction,
                max_hops=max_hops,
            ),
            0,
        )

    if name == "audit_architecture_drift":
        return (
            await analytics.architecture_lint(
                project_uuid,
                excluded_docs=excluded_docs,
                convo_uuid=convo_uuid,
            ),
            0,
        )

    if name == "analyze_graph_structure":
        top_k = max(1, min(int(args.get("top_k") or 8), 20))
        return (
            await analytics.structural_importance(
                project_uuid,
                excluded_docs=excluded_docs,
                convo_uuid=convo_uuid,
                top_k=top_k,
            ),
            0,
        )

    if name == "trace_multi_hop_context":
        raw_seeds = args.get("seed_node_uuids") or []
        seeds = [str(s).strip() for s in raw_seeds if str(s).strip()] if isinstance(raw_seeds, list) else []
        max_hops = max(1, min(int(args.get("max_hops") or 3), 5))
        raw_edges = args.get("edge_types")
        edge_types = [str(e).strip() for e in raw_edges] if isinstance(raw_edges, list) else None
        raw_targets = args.get("target_types")
        target_types = [str(t).strip() for t in raw_targets] if isinstance(raw_targets, list) else None
        return (
            await analytics.multi_hop_reasoning(
                project_uuid,
                seeds,
                excluded_docs=excluded_docs,
                convo_uuid=convo_uuid,
                max_hops=max_hops,
                edge_types=edge_types,
                target_types=target_types,
            ),
            0,
        )

    return {"error": f"Unknown tool: {name}"}, 0

