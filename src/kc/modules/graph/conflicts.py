"""Upload conflict detector comparing a document's chunks against agreed project Decisions/Constraints (T100)."""
from __future__ import annotations

import logging
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.kc.core.llm import call_with_retries, scrub_secrets
from src.kc.core.models import (
    active_managed_set,
    build_chat_model,
    chat_model_for_request,
    resolve_model,
)
from src.kc.modules.usage.budget import (
    AppShutdownError,
    assert_not_shutdown_sync,
    reserve_managed_llm_call,
)

logger = logging.getLogger(__name__)


class ConflictFinding(BaseModel):
    node_uuid: str
    node_name: str
    chunk_id: str
    severity: str = Field(default="warning", description="'high' or 'warning'")
    explanation: str


class ConflictReport(BaseModel):
    conflicts: list[ConflictFinding] = Field(default_factory=list)


async def check_document_conflicts(
    session: AsyncSession,
    *,
    project_uuid: str,
    doc_uuid: str,
    use_llm: bool = True,
    model: BaseChatModel | str | None = None,
) -> dict[str, Any]:
    """Inspect a document's chunks against agreed Decision/Constraint nodes WITHOUT mutating the graph."""
    node_rows = (
        await session.execute(
            text(
                """
                SELECT node_uuid, type, name, summary, text, status
                FROM nodes
                WHERE project_uuid = :p
                  AND type IN ('Decision', 'Constraint')
                  AND coalesce(status, 'agreed') = 'agreed'
                ORDER BY created_at DESC
                LIMIT 30
                """
            ),
            {"p": str(project_uuid)},
        )
    ).mappings().all()

    chunk_rows = (
        await session.execute(
            text(
                """
                SELECT chunk_id, heading_path, text
                FROM chunks
                WHERE project_uuid = :p AND doc_uuid = :d
                ORDER BY ordinal ASC
                LIMIT 40
                """
            ),
            {"p": str(project_uuid), "d": str(doc_uuid)},
        )
    ).mappings().all()

    if not node_rows or not chunk_rows:
        return {"project_uuid": str(project_uuid), "doc_uuid": str(doc_uuid), "conflicts": []}

    nodes = [dict(r, node_uuid=str(r["node_uuid"])) for r in node_rows]
    chunks = [dict(c) for c in chunk_rows]

    if not use_llm:
        return {"project_uuid": str(project_uuid), "doc_uuid": str(doc_uuid), "conflicts": []}

    assert_not_shutdown_sync()
    if isinstance(model, BaseChatModel):
        chat_model = model
    elif isinstance(model, str) and model.strip():
        chat_model, _ = chat_model_for_request(mode="managed", model=model, tier="medium")
    else:
        spec = resolve_model(tier="medium", set_name=active_managed_set())
        chat_model = build_chat_model(spec)

    if not isinstance(model, BaseChatModel):
        await reserve_managed_llm_call(None)

    nodes_block = "\n".join(
        f"- [{n['node_uuid']}] ({n['type']}: {n['name']}): {n.get('summary') or n.get('text') or ''}"
        for n in nodes
    )
    chunks_block = "\n".join(
        f"- [{c['chunk_id']}] ({c.get('heading_path') or 'root'}): {str(c['text'])[:1200]}"
        for c in chunks
    )

    structured = chat_model.with_structured_output(ConflictReport)
    messages = [
        SystemMessage(
            content=(
                "Compare the document chunks against the agreed project Decisions and Constraints. "
                "Report ONLY clear contradictions or policy/architecture conflicts."
            )
        ),
        HumanMessage(
            content=f"Agreed Project Nodes:\n{nodes_block}\n\nDocument Chunks:\n{chunks_block}"
        ),
    ]
    try:
        parsed = await call_with_retries(lambda: structured.ainvoke(messages))
        report = parsed if isinstance(parsed, ConflictReport) else ConflictReport.model_validate(parsed)
    except AppShutdownError:
        raise
    except Exception as exc:
        logger.warning("LLM conflict check failed for doc %s: %s", doc_uuid, scrub_secrets(str(exc)))
        raise

    valid_node_ids = {n["node_uuid"] for n in nodes}
    valid_chunk_ids = {c["chunk_id"] for c in chunks}
    filtered = [
        c.model_dump()
        for c in report.conflicts
        if c.node_uuid in valid_node_ids and c.chunk_id in valid_chunk_ids
    ]
    return {"project_uuid": str(project_uuid), "doc_uuid": str(doc_uuid), "conflicts": filtered}
