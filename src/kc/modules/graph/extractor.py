"""Extract Knowledge Graph nodes and edges (Graph Schema v1.1 / D017) and sync to Neo4j AuraDB."""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Literal

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field
from sqlalchemy import text

from src.kc.core.cache import invalidate_project_cache
from src.kc.core.db import SessionLocal
from src.kc.core.llm import call_with_retries
from src.kc.core.models import active_managed_set, build_chat_model, resolve_model
from src.kc.modules.graph.aura import (
    AuraUnavailableError,
    init_aura_schema,
    is_aura_configured,
)
from src.kc.modules.graph.gateway import create_edge, create_or_merge_node
from src.kc.modules.graph.sync import sync_project_to_aura
from src.kc.modules.ingestion.describe import describe_document
from src.kc.modules.usage.budget import (
    assert_not_shutdown_sync,
    reserve_managed_llm_call,
)

logger = logging.getLogger(__name__)

GRAPH_EXTRACTION_MAX_CHARS = 48_000
GRAPH_EXTRACTION_MAX_BATCHES = 12
GRAPH_EXTRACTION_CONCURRENCY = 4
GRAPH_NODE_WRITE_CONCURRENCY = 4
GRAPH_EDGE_WRITE_CONCURRENCY = 4

EXTRACTION_SYSTEM_PROMPT = """\
You extract structured Knowledge Graph nodes and edges from project and architecture documentation
following Graph Schema v1.1 (Why layer + What layer).
Only extract entities and relationships that are explicitly supported by the provided chunks.

Node types (pick the exact type):
Why layer (plan, rationale, constraints, open items):
- Decision: An architectural, algorithmic, or product choice made for the system.
- Alternative: A competing option or baseline that was considered, compared, or rejected.
- Constraint: A technical limit, hardware limit, free-tier quota, or environmental constraint.
- Requirement: A functional or non-functional goal or requirement the system must satisfy.
- Assumption: A premise or hypothesis the design relies on.
- Question: An open question, future work item, or unresolved issue.

What layer (system structure and data flow):
- Module: A software module, subsystem, pipeline stage, model, or processing component.
- ExternalEntity: An external user, actor, sensor, hardware device, or third-party API.
- DataStore: A database, file store, vector index, or persistent state repository.
- DataObject: A payload, signal, document format, or data structure carried between modules.
- Runtime: A execution environment, hardware board, server, or deployment target.

Edge types (pick the exact relationship type connecting src_name -> dst_name):
- DECOMPOSES_INTO: Parent Module decomposes into child Module.
- FLOWS_TO: Data/signal flows from src (ExternalEntity/Module/DataObject) to dst (Module/DataObject).
- READS: Module reads from DataStore or DataObject.
- WRITES: Module writes to DataStore or DataObject.
- HOSTS: Runtime hosts Module or DataStore.
- JUSTIFIES: Constraint, Requirement, or finding justifies a Decision or Module.
- REJECTED_FOR: Alternative was rejected in favor of dst Decision or Module.
- SUPERSEDES: New Decision supersedes old Decision (set scope='full' or 'partial', with aspects if partial).
- SATISFIES: Module or Decision satisfies a Requirement or Constraint.
- RELIES_ON: Decision or Module relies on an Assumption, Concept, or Module.
- RESOLVES: Decision or Module resolves a Question.

Rules:
- Every node MUST include both a concise 1-sentence `summary` AND a detailed multi-sentence `description`
  (stored in Postgres `nodes.text`) explaining what it does, its parameters, or why it matters.
- Extract 8 to 15 high-value nodes and 8 to 20 edges connecting them. Every node should participate in at least one edge where supported by the text.
- `src_name` and `dst_name` in `edges` MUST exactly match the `name` of a node in your `nodes` list.
- Every node and edge MUST cite a valid `chunk_id` from the input and a short verbatim `excerpt` (<=160 chars).
"""

_AURA_SCHEMA_INITIALIZED = False

NodeTypeLiteral = Literal[
    "Decision",
    "Alternative",
    "Constraint",
    "Requirement",
    "Assumption",
    "Question",
    "Module",
    "ExternalEntity",
    "DataStore",
    "DataObject",
    "Runtime",
]

EdgeTypeLiteral = Literal[
    "DECOMPOSES_INTO",
    "FLOWS_TO",
    "READS",
    "WRITES",
    "HOSTS",
    "JUSTIFIES",
    "REJECTED_FOR",
    "SUPERSEDES",
    "SATISFIES",
    "RELIES_ON",
    "RESOLVES",
]


class ExtractedNode(BaseModel):
    name: str = Field(description="Canonical entity name (2-6 words)")
    type: NodeTypeLiteral
    status: Literal["open", "agreed", "deferred", "rejected", "superseded", "resolved"] = Field(
        description="Status ('open' or 'resolved' for Question; 'agreed'/'rejected'/'open' for others)",
    )
    summary: str = Field(description="One-sentence summary of this entity")
    description: str = Field(
        description="Detailed 2-4 sentence description stored in Postgres (architecture role, details, rationale)"
    )
    aliases: list[str] = Field(description="Alternate names or abbreviations for this entity (empty list if none)")
    chunk_id: str = Field(description="Exact chunk_id where this entity is evidenced")
    excerpt: str = Field(description="Short verbatim quote from the chunk supporting this entity")


class ExtractedEdge(BaseModel):
    src_name: str = Field(description="Exact name of the source node from the nodes list")
    dst_name: str = Field(description="Exact name of the destination node from the nodes list")
    type: EdgeTypeLiteral
    kind: str = Field(default="", description="Optional data flow label or sub-kind (empty string if none)")
    scope: Literal["none", "full", "partial"] = Field(
        default="none",
        description="Use 'full' or 'partial' ONLY when type is 'SUPERSEDES', otherwise 'none'",
    )
    aspects: list[str] = Field(default_factory=list, description="Aspects when SUPERSEDES scope is 'partial'")
    chunk_id: str = Field(description="Exact chunk_id where this relationship is evidenced")
    excerpt: str = Field(description="Short verbatim quote from the chunk supporting this relationship")


class GraphExtraction(BaseModel):
    nodes: list[ExtractedNode] = Field(description="Extracted knowledge graph nodes (8-15 nodes)")
    edges: list[ExtractedEdge] = Field(
        description="Extracted directed edges connecting src_name -> dst_name from the nodes list (MUST NOT be empty when nodes are related)"
    )


def _build_extractor_model() -> BaseChatModel:
    spec = resolve_model(tier="light", set_name=active_managed_set())
    # Use the fast light tier with hidden reasoning disabled so structured entity extraction
    # completes in seconds instead of stalling on slower/vision tiers.
    return build_chat_model(spec, reasoning=False)


async def _call_graph_llm(
    prompt: str,
    *,
    model: BaseChatModel | None = None,
    meter_managed: bool = True,
) -> GraphExtraction:
    assert_not_shutdown_sync()
    if meter_managed:
        await reserve_managed_llm_call(None)
    chat_model = model or _build_extractor_model()
    structured = chat_model.with_structured_output(GraphExtraction)
    messages = [
        SystemMessage(content=EXTRACTION_SYSTEM_PROMPT),
        HumanMessage(content=prompt),
    ]
    parsed = await call_with_retries(lambda: structured.ainvoke(messages))
    if isinstance(parsed, GraphExtraction):
        return parsed
    if parsed is None:
        return GraphExtraction(nodes=[], edges=[])
    return GraphExtraction.model_validate(parsed)


def _build_extraction_batches(
    filename: str,
    chunks: list[dict[str, Any]],
    max_chars: int = GRAPH_EXTRACTION_MAX_CHARS,
    max_batches: int = GRAPH_EXTRACTION_MAX_BATCHES,
) -> list[str]:
    """Partition document chunks into prompt batches <= `max_chars`.

    For book-length documents exceeding `max_batches`, uses uniform stratified sampling
    across the full document (always keeping opening and closing sections) so graph
    extraction completes in tens of seconds while covering the whole work.
    """
    batches: list[str] = []
    header = f"Document: {filename}\n"
    parts = [header]
    used = len(header)
    for c in chunks:
        block = f"--- CHUNK_ID: {c['chunk_id']} (Heading: {c.get('heading_path') or 'root'}) ---\n{c['text']}\n"
        if used + len(block) > max_chars and len(parts) > 1:
            batches.append("\n".join(parts))
            parts = [header, block]
            used = len(header) + len(block)
        else:
            parts.append(block)
            used += len(block)
    if len(parts) > 1:
        batches.append("\n".join(parts))

    if max_batches > 0 and len(batches) > max_batches:
        if max_batches == 1:
            return [batches[0]]
        total = len(batches)
        indices = [
            round(i * (total - 1) / (max_batches - 1))
            for i in range(max_batches)
        ]
        # Preserve strictly increasing unique indices
        dedup_indices = list(dict.fromkeys(indices))
        batches = [batches[idx] for idx in dedup_indices]
    return batches


def _build_extraction_prompt(
    filename: str,
    chunks: list[dict[str, Any]],
    max_chars: int = GRAPH_EXTRACTION_MAX_CHARS,
) -> str:
    batches = _build_extraction_batches(filename, chunks, max_chars=max_chars)
    return batches[0] if batches else f"Document: {filename}\n"


def _deduplicate_extracted_nodes(
    raw_nodes: list[ExtractedNode],
    *,
    doc_uuid: str,
    resolve_chunk_id: Any,
) -> list[tuple[ExtractedNode, list[dict[str, Any]]]]:
    """Collapse duplicate nodes across parallel extraction batches before Postgres/ONNX writes."""
    merged: list[tuple[ExtractedNode, list[dict[str, Any]]]] = []
    key_to_idx: dict[str, int] = {}

    for node in raw_nodes:
        cid = resolve_chunk_id(node.chunk_id, node.excerpt)
        if cid is None:
            logger.warning("Skipping extracted node %r with ungrounded chunk_id %r", node.name, node.chunk_id)
            continue
        ev_item = {"kind": "chunk", "ref": cid, "doc_uuid": str(doc_uuid), "excerpt": node.excerpt[:300]}
        norm_name = node.name.strip().lower()
        if not norm_name:
            continue

        match_idx = key_to_idx.get(norm_name)
        if match_idx is None:
            for alias in node.aliases:
                norm_a = alias.strip().lower()
                if norm_a and norm_a in key_to_idx:
                    match_idx = key_to_idx[norm_a]
                    break

        if match_idx is None:
            idx = len(merged)
            merged.append((node, [ev_item]))
            key_to_idx[norm_name] = idx
            for alias in node.aliases:
                norm_a = alias.strip().lower()
                if norm_a:
                    key_to_idx.setdefault(norm_a, idx)
        else:
            prev_node, prev_ev = merged[match_idx]
            seen_refs = {str(e["ref"]) for e in prev_ev}
            if cid not in seen_refs and len(prev_ev) < 6:
                prev_ev.append(ev_item)
            merged_aliases = list(
                dict.fromkeys(
                    a.strip()
                    for a in [*prev_node.aliases, *node.aliases]
                    if a and a.strip() and a.strip().lower() != prev_node.name.strip().lower()
                )
            )
            best_summary = prev_node.summary if len(prev_node.summary) >= len(node.summary) else node.summary
            best_desc = prev_node.description if len(prev_node.description) >= len(node.description) else node.description
            updated_node = prev_node.model_copy(
                update={
                    "summary": best_summary,
                    "description": best_desc,
                    "aliases": merged_aliases,
                }
            )
            merged[match_idx] = (updated_node, prev_ev)
            key_to_idx.setdefault(norm_name, match_idx)
            for alias in merged_aliases:
                key_to_idx.setdefault(alias.lower(), match_idx)

    return merged


async def _set_graph_job_stage(job_id: Any, stage: str) -> None:
    if not job_id:
        return
    try:
        async with SessionLocal() as stage_sess:
            await stage_sess.execute(
                text("UPDATE jobs SET stage = :st WHERE job_id = :j"),
                {"st": stage, "j": job_id},
            )
            await stage_sess.commit()
    except Exception as exc:  # noqa: BLE001
        logger.debug("Could not update graph_sync stage to %s: %s", stage, exc)


async def extract_and_sync_document_graph(
    project_uuid: str,
    doc_uuid: str,
    user_uuid: str | None,
    filename: str,
    chunks: list[dict[str, Any]],
    *,
    model: BaseChatModel | None = None,
    meter_managed: bool = True,
    job_id: Any = None,
) -> dict[str, Any]:
    global _AURA_SCHEMA_INITIALIZED
    if not chunks:
        return {"nodes_processed": 0, "edges_processed": 0, "synced": 0}

    valid_chunk_ids = {str(c["chunk_id"]) for c in chunks}
    chunk_text_by_id = {str(c["chunk_id"]): str(c.get("text") or "").lower() for c in chunks}

    def _resolve_chunk_id(raw_cid: str, excerpt: str) -> str | None:
        if raw_cid in valid_chunk_ids:
            return raw_cid
        clean_ex = " ".join((excerpt or "").lower().split())[:120]
        if len(clean_ex) >= 12:
            for cid, ctxt in chunk_text_by_id.items():
                if clean_ex in " ".join(ctxt.split()):
                    return cid
        return None

    await _set_graph_job_stage(job_id, "extracting_graph")
    prompts = _build_extraction_batches(filename, chunks)
    extract_sem = asyncio.Semaphore(GRAPH_EXTRACTION_CONCURRENCY)

    async def _run_batch(batch_idx: int, prompt: str) -> GraphExtraction:
        async with extract_sem:
            try:
                if model is None and meter_managed:
                    return await _call_graph_llm(prompt)
                return await _call_graph_llm(prompt, model=model, meter_managed=meter_managed)
            except Exception as exc:
                from src.kc.modules.usage.budget import AppShutdownError

                if isinstance(exc, AppShutdownError) or len(prompts) == 1:
                    raise
                logger.warning(
                    "Graph extraction batch %d/%d failed for %s (continuing with remaining batches): %s",
                    batch_idx + 1,
                    len(prompts),
                    filename,
                    exc,
                )
                return GraphExtraction(nodes=[], edges=[])

    batch_results = await asyncio.gather(*(_run_batch(i, p) for i, p in enumerate(prompts)))
    all_nodes: list[ExtractedNode] = []
    all_edges: list[ExtractedEdge] = []
    for batch_extracted in batch_results:
        all_nodes.extend(batch_extracted.nodes)
        all_edges.extend(batch_extracted.edges)

    deduped_nodes = _deduplicate_extracted_nodes(
        all_nodes,
        doc_uuid=str(doc_uuid),
        resolve_chunk_id=_resolve_chunk_id,
    )

    await _set_graph_job_stage(job_id, "writing_graph")
    name_to_uuid: dict[str, str] = {}
    batch_created_uuids: set[str] = set()
    node_sem = asyncio.Semaphore(GRAPH_NODE_WRITE_CONCURRENCY)

    async def _write_node(node: ExtractedNode, ev: list[dict[str, Any]]) -> int:
        node_status = node.status
        if node.type == "Question" and node_status not in ("open", "resolved"):
            node_status = "open"
        elif node.type != "Question" and node_status == "resolved":
            node_status = "agreed"

        async with node_sem:
            try:
                res = await create_or_merge_node(
                    project_uuid=str(project_uuid),
                    node_type=node.type,
                    name=node.name,
                    summary=node.summary,
                    body_text=node.description,
                    aliases=node.aliases,
                    status=node_status,
                    created_by=str(user_uuid) if user_uuid else None,
                    evidence=ev,
                    action="check",
                )
                if res["status"] == "duplicate_candidates" and res.get("candidates"):
                    top_cand = res["candidates"][0]
                    top_uuid = str(top_cand["node_uuid"])
                    # Only auto-merge on exact name/alias match; similarity-only hits are created cleanly for garden review.
                    if res.get("match_kind") == "exact":
                        merged = await create_or_merge_node(
                            project_uuid=str(project_uuid),
                            node_type=node.type,
                            name=node.name,
                            summary=node.summary,
                            body_text=node.description,
                            aliases=node.aliases,
                            status=node_status,
                            created_by=str(user_uuid) if user_uuid else None,
                            evidence=ev,
                            action="merge_into",
                            merge_into_uuid=top_uuid,
                        )
                        node_uuid = str(merged["node_uuid"])
                    else:
                        created = await create_or_merge_node(
                            project_uuid=str(project_uuid),
                            node_type=node.type,
                            name=node.name,
                            summary=node.summary,
                            body_text=node.description,
                            aliases=node.aliases,
                            status=node_status,
                            created_by=str(user_uuid) if user_uuid else None,
                            evidence=ev,
                            action="create_new",
                        )
                        node_uuid = str(created["node_uuid"])
                        batch_created_uuids.add(node_uuid)
                else:
                    node_uuid = str(res["node_uuid"])
                    batch_created_uuids.add(node_uuid)

                name_to_uuid[node.name.strip().lower()] = node_uuid
                for alias in node.aliases:
                    if alias.strip():
                        name_to_uuid[alias.strip().lower()] = node_uuid
                return 1
            except Exception as exc:  # noqa: BLE001
                logger.warning("Skipping extracted node %r: %s", node.name, exc)
                return 0

    node_results = (
        await asyncio.gather(*(_write_node(node, ev) for node, ev in deduped_nodes))
        if deduped_nodes
        else []
    )
    nodes_processed = sum(node_results)

    # Deduplicate edges in memory before writing to Postgres
    deduped_edges: list[tuple[ExtractedEdge, str, str, list[dict[str, Any]]]] = []
    edge_key_to_idx: dict[tuple[str, str, str], int] = {}
    for edge in all_edges:
        src_uuid = name_to_uuid.get(edge.src_name.strip().lower())
        dst_uuid = name_to_uuid.get(edge.dst_name.strip().lower())
        if not src_uuid or not dst_uuid or src_uuid == dst_uuid:
            logger.warning("Skipping extracted edge with unresolved endpoints: %r -> %r", edge.src_name, edge.dst_name)
            continue
        cid = _resolve_chunk_id(edge.chunk_id, edge.excerpt)
        if cid is None:
            logger.warning("Skipping extracted edge %r -> %r with ungrounded chunk_id %r", edge.src_name, edge.dst_name, edge.chunk_id)
            continue
        ev_item = {"kind": "chunk", "ref": cid, "doc_uuid": str(doc_uuid), "excerpt": edge.excerpt[:300]}
        ek = (src_uuid, edge.type, dst_uuid)
        if ek not in edge_key_to_idx:
            edge_key_to_idx[ek] = len(deduped_edges)
            deduped_edges.append((edge, src_uuid, dst_uuid, [ev_item]))
        else:
            prev_ev = deduped_edges[edge_key_to_idx[ek]][3]
            if cid not in {str(e["ref"]) for e in prev_ev} and len(prev_ev) < 6:
                prev_ev.append(ev_item)

    edge_sem = asyncio.Semaphore(GRAPH_EDGE_WRITE_CONCURRENCY)

    async def _write_edge(
        edge: ExtractedEdge,
        src_uuid: str,
        dst_uuid: str,
        ev: list[dict[str, Any]],
    ) -> int:
        scope: Literal["full", "partial"] | None = None
        aspects = list(edge.aspects or [])
        if edge.type == "SUPERSEDES":
            scope = "partial" if edge.scope == "partial" and aspects else "full"

        async with edge_sem:
            try:
                await create_edge(
                    project_uuid=str(project_uuid),
                    src_node=src_uuid,
                    dst_node=dst_uuid,
                    edge_type=edge.type,
                    kind=edge.kind.strip() or None,
                    scope=scope,
                    aspects=aspects,
                    actor_user=str(user_uuid) if user_uuid else None,
                    evidence=ev,
                )
                return 1
            except Exception as exc:  # noqa: BLE001
                logger.warning("Skipping extracted edge %r -> %r: %s", edge.src_name, edge.dst_name, exc)
                return 0

    edge_results = (
        await asyncio.gather(*(_write_edge(e, s, d, ev) for e, s, d, ev in deduped_edges))
        if deduped_edges
        else []
    )
    edges_processed = sum(edge_results)

    if nodes_processed or edges_processed:
        invalidate_project_cache(str(project_uuid))

    await _set_graph_job_stage(job_id, "syncing_aura")
    synced_count = 0
    if is_aura_configured() and not _AURA_SCHEMA_INITIALIZED:
        try:
            await init_aura_schema()
            _AURA_SCHEMA_INITIALIZED = True
        except AuraUnavailableError as exc:
            logger.warning("Aura schema init skipped for project %s: %s", project_uuid, exc)
    try:
        sync_res = await sync_project_to_aura(str(project_uuid))
        synced_count = int(sync_res.get("applied", 0))
    except AuraUnavailableError as exc:
        # Changes remain safely in Postgres `graph_changes`; the next successful sync replays them.
        logger.warning(
            "Neo4j sync deferred for project %s (doc %s): %s", project_uuid, doc_uuid, exc
        )

    return {
        "nodes_processed": nodes_processed,
        "edges_processed": edges_processed,
        "synced": synced_count,
    }


async def run_document_graph_sync_job(job: dict[str, Any]) -> dict[str, Any]:
    """Worker handler for decoupled `graph_sync` jobs queued after document chunk indexing."""
    raw_payload = job.get("payload")
    payload: dict[str, Any] = raw_payload if isinstance(raw_payload, dict) else {}
    doc_uuid = str(payload.get("doc_uuid") or job.get("doc_uuid") or "").strip()
    project_uuid = str(job["project_uuid"])
    user_uuid = str(job["user_uuid"]) if job.get("user_uuid") else None
    filename = str(payload.get("filename") or "")

    if not doc_uuid:
        return {"nodes_processed": 0, "edges_processed": 0, "synced": 0}

    async with SessionLocal() as session:
        if not filename:
            filename = str(
                (
                    await session.execute(
                        text("SELECT filename FROM documents WHERE doc_uuid = :d AND deleted_at IS NULL"),
                        {"d": doc_uuid},
                    )
                ).scalar_one_or_none()
                or ""
            )
        rows = (
            await session.execute(
                text(
                    """
                    SELECT chunk_id, heading_path, text
                    FROM chunks
                    WHERE project_uuid = :p AND doc_uuid = :d
                    ORDER BY ordinal ASC
                    """
                ),
                {"p": project_uuid, "d": doc_uuid},
            )
        ).mappings().all()

    chunks = [
        {
            "chunk_id": str(r["chunk_id"]),
            "heading_path": str(r["heading_path"] or ""),
            "text": str(r["text"] or ""),
        }
        for r in rows
    ]
    if not chunks:
        return {"nodes_processed": 0, "edges_processed": 0, "synced": 0}

    async def _maybe_enrich_description() -> None:
        if not payload.get("needs_description"):
            return
        try:
            desc = await describe_document(filename or doc_uuid, chunks, fallback="")
            if desc:
                async with SessionLocal() as desc_session:
                    await desc_session.execute(
                        text(
                            """
                            UPDATE documents
                            SET description = :desc
                            WHERE doc_uuid = :d AND deleted_at IS NULL
                            """
                        ),
                        {"desc": desc, "d": doc_uuid},
                    )
                    await desc_session.commit()
                invalidate_project_cache(project_uuid)
        except Exception as exc:  # noqa: BLE001
            logger.debug("Deferred document description skipped for %s: %s", doc_uuid, exc)

    graph_result, _ = await asyncio.gather(
        extract_and_sync_document_graph(
            project_uuid=project_uuid,
            doc_uuid=doc_uuid,
            user_uuid=user_uuid,
            filename=filename or doc_uuid,
            chunks=chunks,
            job_id=job.get("job_id"),
        ),
        _maybe_enrich_description(),
    )
    return graph_result
