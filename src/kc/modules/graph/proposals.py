"""Chat-to-Decision graph proposals with mandatory human approval gate (D017, T089)."""
from __future__ import annotations

import logging
from typing import Any, Literal

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from src.kc.core.llm import call_with_retries
from src.kc.core.models import (
    active_managed_set,
    build_chat_model,
    chat_model_for_request,
    resolve_model,
)
from src.kc.modules.graph.aura import AuraUnavailableError
from src.kc.modules.graph.gateway import (
    ALLOWED_EDGE_TYPES,
    ALLOWED_NODE_TYPES,
    create_edge,
    create_or_merge_node,
)
from src.kc.modules.graph.read_tools import invalidate_allowed_nodes_cache
from src.kc.modules.graph.sync import sync_project_to_aura
from src.kc.modules.usage.budget import assert_not_shutdown_sync

logger = logging.getLogger(__name__)

PROPOSAL_SYSTEM_PROMPT = """\
Extract candidate architectural Knowledge Graph updates (Decisions, Questions, Alternatives,
Requirements, Constraints) discussed in the conversation excerpt.
Only propose items clearly stated in the text and include a verbatim quote for each.
"""


class ProposedNode(BaseModel):
    name: str = Field(description="Short canonical entity title (2-6 words)")
    type: Literal[
        "Decision", "Alternative", "Constraint", "Requirement", "Assumption",
        "Question", "Module", "DataStore", "DataObject", "Runtime", "ExternalEntity",
    ]
    status: Literal["open", "agreed", "deferred", "rejected", "superseded", "resolved"] = "agreed"
    summary: str = Field(description="One-sentence summary of the entity")
    description: str = Field(default="", description="Detailed rationale or context")
    quote: str = Field(description="Verbatim excerpt from the chat message supporting this proposal")
    aliases: list[str] = Field(default_factory=list)


class ProposedEdge(BaseModel):
    src_name: str
    dst_name: str
    type: str = Field(description="Graph Schema v1.1 edge type (e.g., JUSTIFIES, SUPERSEDES, RESOLVES, REJECTED_FOR)")
    scope: Literal["full", "partial", "none"] = "none"
    aspects: list[str] = Field(default_factory=list)
    quote: str = Field(default="")


class ProposalExtraction(BaseModel):
    nodes: list[ProposedNode] = Field(default_factory=list)
    edges: list[ProposedEdge] = Field(default_factory=list)


async def propose_from_conversation(
    *,
    project_uuid: str,
    convo_uuid: str,
    transcript_text: str,
    model: BaseChatModel | str | None = None,
) -> dict[str, Any]:
    """Extract candidate nodes and edges from chat text WITHOUT writing to Postgres or Aura (T089)."""
    clean_text = transcript_text.strip()
    if not clean_text:
        raise ValueError("Conversation text must not be empty")
    assert_not_shutdown_sync()

    if isinstance(model, BaseChatModel):
        chat_model = model
    elif isinstance(model, str) and model.strip():
        chat_model, _ = chat_model_for_request(mode="managed", model=model, tier="medium")
    else:
        spec = resolve_model(tier="medium", set_name=active_managed_set())
        chat_model = build_chat_model(spec)

    structured = chat_model.with_structured_output(ProposalExtraction)
    messages = [
        SystemMessage(content=PROPOSAL_SYSTEM_PROMPT),
        HumanMessage(content=clean_text),
    ]
    raw_parsed = await call_with_retries(lambda: structured.ainvoke(messages))
    if isinstance(raw_parsed, ProposalExtraction):
        parsed = raw_parsed
    elif raw_parsed is None:
        parsed = ProposalExtraction()
    else:
        parsed = ProposalExtraction.model_validate(raw_parsed)
    return {
        "project_uuid": str(project_uuid),
        "convo_uuid": str(convo_uuid),
        "proposed_nodes": [n.model_dump() for n in parsed.nodes],
        "proposed_edges": [e.model_dump() for e in parsed.edges if e.type in ALLOWED_EDGE_TYPES],
    }


async def approve_graph_proposal(
    *,
    project_uuid: str,
    user_uuid: str,
    convo_uuid: str | None = None,
    message_uuid: str | None = None,
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Commit user-approved chat proposals with `kind='chat'` evidence and sync to Aura."""
    ref_str = f"convo:{convo_uuid or 'manual'}:msg:{message_uuid or 'approved'}"
    created_nodes: list[dict[str, Any]] = []
    name_to_uuid: dict[str, str] = {}

    for node in nodes:
        n_type = str(node.get("type") or "Decision")
        if n_type not in ALLOWED_NODE_TYPES:
            continue
        name = str(node.get("name") or "").strip()
        if not name:
            continue
        quote = str(node.get("quote") or node.get("summary") or name)[:300]
        ev = [{"kind": "chat", "ref": ref_str, "excerpt": quote}]

        res = await create_or_merge_node(
            project_uuid=str(project_uuid),
            node_type=n_type,
            name=name,
            summary=str(node.get("summary") or quote),
            body_text=str(node.get("description") or node.get("summary") or quote),
            aliases=list(node.get("aliases") or []),
            status=node.get("status"),
            created_by=str(user_uuid),
            convo_uuid=str(convo_uuid) if convo_uuid else None,
            evidence=ev,
            action="create_new" if node.get("force_new") else "check",
        )
        if res.get("status") == "duplicate_candidates" and res.get("candidates"):
            if res.get("match_kind") == "exact":
                target_uuid = str(res["candidates"][0]["node_uuid"])
                res = await create_or_merge_node(
                    project_uuid=str(project_uuid),
                    node_type=n_type,
                    name=name,
                    summary=str(node.get("summary") or quote),
                    body_text=str(node.get("description") or node.get("summary") or quote),
                    aliases=list(node.get("aliases") or []),
                    status=node.get("status"),
                    created_by=str(user_uuid),
                    convo_uuid=str(convo_uuid) if convo_uuid else None,
                    evidence=ev,
                    action="merge_into",
                    merge_into_uuid=target_uuid,
                )
            else:
                res = await create_or_merge_node(
                    project_uuid=str(project_uuid),
                    node_type=n_type,
                    name=name,
                    summary=str(node.get("summary") or quote),
                    body_text=str(node.get("description") or node.get("summary") or quote),
                    aliases=list(node.get("aliases") or []),
                    status=node.get("status"),
                    created_by=str(user_uuid),
                    convo_uuid=str(convo_uuid) if convo_uuid else None,
                    evidence=ev,
                    action="create_new",
                )
        node_uuid = str(res["node_uuid"])
        name_to_uuid[name.lower()] = node_uuid
        created_nodes.append({"name": name, "node_uuid": node_uuid, "result": res.get("status")})

    # Preload existing project nodes so edges referencing existing nodes by name resolve cleanly.
    if edges:
        from sqlalchemy import text as _sqla_text

        from src.kc.core.db import SessionLocal

        try:
            async with SessionLocal() as lookup_sess:
                rows = (
                    await lookup_sess.execute(
                        _sqla_text("SELECT node_uuid, name, aliases FROM nodes WHERE project_uuid = CAST(:p AS uuid)"),
                        {"p": str(project_uuid)},
                    )
                ).mappings().all()
                for r in rows:
                    nu = str(r["node_uuid"])
                    nm = str(r["name"] or "").strip().lower()
                    if nm and nm not in name_to_uuid:
                        name_to_uuid[nm] = nu
                    for al in r.get("aliases") or []:
                        alk = str(al).strip().lower()
                        if alk and alk not in name_to_uuid:
                            name_to_uuid[alk] = nu
        except Exception as lookup_exc:  # noqa: BLE001
            logger.debug("Existing node lookup skipped during proposal approval: %s", lookup_exc)

    created_edges: list[dict[str, Any]] = []
    skipped_edges: list[str] = []
    for edge in edges or []:
        e_type = str(edge.get("type") or "")
        if e_type not in ALLOWED_EDGE_TYPES:
            skipped_edges.append(f"invalid_type:{e_type}")
            continue
        src_uuid = str(edge.get("src_uuid") or name_to_uuid.get(str(edge.get("src_name") or "").strip().lower()) or "")
        dst_uuid = str(edge.get("dst_uuid") or name_to_uuid.get(str(edge.get("dst_name") or "").strip().lower()) or "")
        if not src_uuid or not dst_uuid or src_uuid == dst_uuid:
            skipped_edges.append(f"unresolved:{edge.get('src_name') or edge.get('src_uuid')}->{edge.get('dst_name') or edge.get('dst_uuid')}")
            continue
        scope: Literal["full", "partial"] | None = None
        aspects = [str(a) for a in (edge.get("aspects") or []) if str(a).strip()]
        if e_type == "SUPERSEDES":
            raw_scope = str(edge.get("scope") or "full").strip().lower()
            if raw_scope == "partial":
                if not aspects:
                    skipped_edges.append(f"partial_supersedes_missing_aspects:{src_uuid}->{dst_uuid}")
                    continue
                scope = "partial"
            else:
                scope = "full"
        quote = str(edge.get("quote") or f"{e_type} approved from chat")[:300]
        edge_res = await create_edge(
            project_uuid=str(project_uuid),
            src_node=src_uuid,
            dst_node=dst_uuid,
            edge_type=e_type,
            scope=scope,
            aspects=aspects,
            actor_user=str(user_uuid),
            convo_uuid=str(convo_uuid) if convo_uuid else None,
            evidence=[{"kind": "chat", "ref": ref_str, "excerpt": quote}],
        )
        created_edges.append({"edge_uuid": edge_res.get("edge_uuid"), "type": e_type, "result": edge_res.get("status")})

    invalidate_allowed_nodes_cache(str(project_uuid))
    synced = 0
    try:
        sync_res = await sync_project_to_aura(str(project_uuid))
        synced = int(sync_res.get("applied", 0))
    except AuraUnavailableError as exc:
        logger.warning("Aura sync deferred after proposal approval for %s: %s", project_uuid, exc)

    return {
        "nodes_committed": created_nodes,
        "edges_committed": created_edges,
        "skipped_edges": skipped_edges,
        "aura_synced": synced,
    }
