"""Versioned workspace artifacts (architecture_plan, adr, prd, report, diagram, other) grounded in chunks & graph (T099)."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
from datetime import UTC, datetime
from typing import Any, Literal

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.kc.core.config import settings
from src.kc.core.db import SessionLocal
from src.kc.core.llm import scrub_secrets
from src.kc.core.models import ainvoke_metered, chat_model_for_request, message_text
from src.kc.modules.chat.conversations import compute_source_scope
from src.kc.modules.graph.read_tools import invalidate_allowed_nodes_cache
from src.kc.modules.ingestion.embedder import EMBED_DIMS
from src.kc.modules.ingestion.parsers.parse import (
    JobCancelledError,
    is_cancel_requested,
    set_job_stage,
)
from src.kc.modules.ingestion.parsers.parse import (
    complete as complete_job,
)
from src.kc.modules.ingestion.parsers.parse import (
    fail as fail_job,
)
from src.kc.modules.ingestion.parsers.parse import (
    mark_cancelled as mark_job_cancelled,
)
from src.kc.modules.search import graph_rag
from src.kc.modules.usage.budget import (
    AppShutdownError,
    assert_not_shutdown_sync,
    consume_global_resource,
    usd_to_micros,
)
from src.kc.modules.usage.service import check_and_consume_quota

logger = logging.getLogger(__name__)

ARTIFACT_TYPE_MAP: dict[str, str] = {
    "architecture_plan": "architecture_plan",
    "adr": "adr",
    "prd": "prd",
    "report": "report",
    "diagram": "diagram",
    "mermaid": "diagram",
    "markdown": "other",
    "document": "other",
    "doc": "other",
    "file": "other",
    "text": "other",
    "txt": "other",
    "md": "other",
    "pdf": "other",
    "docx": "other",
    "other": "other",
}

ARTIFACT_FORMAT_MAP: dict[str, Literal["txt", "md", "pdf", "docx"]] = {
    "txt": "txt",
    "text": "txt",
    "plain": "txt",
    "md": "md",
    "markdown": "md",
    "pdf": "pdf",
    "docx": "docx",
    "doc": "docx",
    "word": "docx",
}

_TITLE_LEAD_IN_RE = re.compile(
    r"^(?:please\s+)?(?:can\s+you\s+|could\s+you\s+)?"
    r"(?:create|generate|write|draft|build|make|prepare|produce|compile|export|save)\s+"
    r"(?:me\s+)?(?:a|an|the)?\s*"
    r"(?:(?:detailed|comprehensive|concise|brief|short|full|complete|new|downloadable)\s+)*"
    r"(?:(?:txt|text|md|markdown|pdf|docx|word)\s+)?"
    r"(?:document|doc|file|artifact|report|summary|guide|plan|spec|specification|brief|notes?)\s*"
    r"(?:about|on|for|of|covering|regarding|summarizing|explaining|detailing)?\s*",
    re.IGNORECASE,
)

_TITLE_FORMAT_TAIL_RE = re.compile(
    r"\s+(?:as|in|to)\s+(?:a\s+|an\s+)?(?:\.?txt|\.?md|\.?pdf|\.?docx|text|plain\s+text|markdown|word(?:\s+doc(?:ument)?)?)(?:\s+format|\s+file)?\s*$",
    re.IGNORECASE,
)


def normalize_artifact_type(artifact_type: str | None) -> str:
    key = (artifact_type or "document").strip().lower()
    if not key:
        return "other"
    if key not in ARTIFACT_TYPE_MAP:
        raise ValueError(f"Unsupported artifact_type: {artifact_type!r}")
    return ARTIFACT_TYPE_MAP[key]


def normalize_artifact_format(preferred_format: str | None) -> Literal["txt", "md", "pdf", "docx"]:
    key = (preferred_format or "md").strip().lstrip(".").lower()
    if not key:
        return "md"
    if key not in ARTIFACT_FORMAT_MAP:
        raise ValueError(f"Unsupported artifact format: {preferred_format!r}. Choose one of: txt, md, pdf, docx.")
    return ARTIFACT_FORMAT_MAP[key]


def derive_artifact_title(prompt: str, explicit_title: str | None = None) -> str:
    """Return `explicit_title` when non-empty, otherwise derive a clean concise title from `prompt`."""
    if explicit_title and explicit_title.strip():
        return " ".join(explicit_title.strip().split())[:120]
    cleaned = " ".join((prompt or "").strip().split())
    if not cleaned:
        return "Project Document"
    first_line = cleaned.splitlines()[0].strip()
    stripped = _TITLE_LEAD_IN_RE.sub("", first_line).strip()
    stripped = _TITLE_FORMAT_TAIL_RE.sub("", stripped).strip()
    candidate = stripped or first_line
    candidate = re.sub(r"^[\"'`#*\-\s:]+|[\"'`\s.!?;:,]+$", "", candidate).strip()
    words = candidate.split()
    if len(words) > 8:
        candidate = " ".join(words[:8])
    if len(candidate) > 72:
        candidate = candidate[:72].rsplit(" ", 1)[0].strip() or candidate[:72].strip()
    if not candidate:
        return "Project Document"
    first_word = candidate.split()[0]
    if any(ch.isupper() for ch in first_word):
        return candidate
    return candidate[0].upper() + candidate[1:]


def _extract_preferred_format(source_refs: Any, fallback: str = "md") -> Literal["txt", "md", "pdf", "docx"]:
    if isinstance(source_refs, str):
        try:
            source_refs = json.loads(source_refs)
        except (ValueError, TypeError):
            source_refs = {}
    if isinstance(source_refs, dict):
        raw = source_refs.get("preferred_format") or source_refs.get("format")
        if raw:
            try:
                return normalize_artifact_format(str(raw))
            except ValueError:
                pass
    try:
        return normalize_artifact_format(fallback)
    except ValueError:
        return "md"


async def generate_project_artifact(
    session: AsyncSession,
    *,
    project_uuid: str,
    user_uuid: str,
    artifact_type: str | None = "document",
    title: str | None = None,
    instructions: str = "",
    preferred_format: str | None = "md",
    prewritten_content: str | None = None,
    convo_uuid: str | None = None,
    artifact_uuid: str | None = None,
    mode: Literal["managed", "byok"] = "managed",
    byok_api_key: str | None = None,
    base_url: str | None = None,
    model: BaseChatModel | str | None = None,
    consume_quota: bool = True,
    excluded_docs: list[str] | None = None,
) -> dict[str, Any]:
    """Generate a structured document artifact citing retrieved chunks and graph nodes,
    and persist it as v1 or the next incremented version in `artifacts` + `artifact_versions`."""
    norm_type = normalize_artifact_type(artifact_type)
    norm_format = normalize_artifact_format(preferred_format)
    clean_instructions = (instructions or "").strip()
    explicit_title = (title or "").strip()
    if not explicit_title and not clean_instructions and not (prewritten_content or "").strip():
        raise ValueError("Provide a prompt or title to generate a document")
    clean_title = derive_artifact_title(clean_instructions or (prewritten_content or ""), explicit_title)
    assert_not_shutdown_sync()

    chunk_ids: list[str] = []
    node_uuids: list[str] = []
    content = (prewritten_content or "").strip()
    resolved_model: str = model if isinstance(model, str) and model.strip() else settings.chat_model

    if not content:
        if isinstance(model, BaseChatModel):
            chat_model = model
            resolved_model = getattr(model, "model_name", None) or getattr(model, "model", None) or settings.chat_model
        else:
            chat_model, resolved_model = chat_model_for_request(
                mode=mode,
                model=model,
                byok_api_key=byok_api_key,
                base_url=base_url,
                tier="light",
            )

        quota_event_uuid: str | None = None
        if mode == "managed":
            if consume_quota:
                quota_event_uuid = await check_and_consume_quota(
                    session,
                    user_uuid=str(user_uuid),
                    project_uuid=str(project_uuid),
                    kind="llm_call",
                    amount=1,
                )
            else:
                await consume_global_resource(
                    session,
                    kind="llm_call",
                    amount=1,
                    cap=settings.global_daily_llm_calls,
                    cost_micros=usd_to_micros(settings.llm_min_cost_per_call_usd),
                )
            # Release row locks on `usage` immediately so the LLM call never holds an
            # open transaction blocking global_daily_limit_middleware or other requests.
            if hasattr(session, "commit"):
                await session.commit()

        # Source scope (D022/D023) is computed here, not trusted from callers, so every path
        # (agent tool, API route, background job) honours unticked documents.
        scope_excluded = list(excluded_docs or [])
        if hasattr(session, "execute"):
            _, scope_excluded, _ = await compute_source_scope(
                session,
                project_uuid=str(project_uuid),
                convo_uuid=str(convo_uuid) if convo_uuid else None,
                request_excluded_docs=scope_excluded or None,
            )

        search_q = f"{clean_title} {clean_instructions}".strip()
        ctx = await graph_rag.retrieve_context(
            project_uuid=str(project_uuid),
            query=search_q,
            convo_uuid=str(convo_uuid) if convo_uuid else None,
            k_chunks=10,
            k_nodes=8,
            search_mode="hybrid",
            use_graph=True,
            excluded_docs=scope_excluded or None,
        )
        chunks = list(ctx.get("chunks") or [])
        graph = dict(ctx.get("graph") or {})
        chunk_ids = [str(c["chunk_id"]) for c in chunks if c.get("chunk_id")]
        node_uuids = [str(n["node_uuid"]) for n in (graph.get("nodes") or []) if n.get("node_uuid")]

        formatted_ctx = graph_rag.format_context_within_budget(chunks, graph)
        prompt = (
            f"Title: {clean_title}\n"
            f"Target Export Format: .{norm_format}\n"
            + (f"Prompt / Instructions: {clean_instructions}\n\n" if clean_instructions else "\n")
            + formatted_ctx
        )

        try:
            art_sys = (
                "You are Rustin AI, a sharp, warm, technically rigorous thinking partner and document author. "
                "Write a clean, well-structured Markdown document grounded strictly in the provided project "
                "passages and context (and clearly noting any gaps when information is unavailable). "
                "Always name the exact technical terms, acronyms, and mechanisms first, then clarify them "
                "in plain language using concise, accurate analogies—never dilute technical concepts into "
                "vague layman-only prose. Reference source documents naturally with their section, page, "
                "and paragraph numbers (e.g., `(design.pdf, p. 2, ¶ 1)`), never expose raw internal UUIDs or "
                "CosmoGraph's underlying database, vector, or graph infrastructure vendor names, "
                "use clean headings, bullet lists, and tables that render cleanly to .txt, .md, .pdf, and .docx, "
                "and close with a `## Breaking Down Every Point in Detail` section when covering complex technical topics."
            )
            msg = await ainvoke_metered(
                chat_model,
                [
                    SystemMessage(content=art_sys),
                    HumanMessage(content=prompt),
                ],
                session=None,
            )
            content = message_text(msg).strip()
        except (asyncio.CancelledError, AppShutdownError):
            if quota_event_uuid is not None:
                try:
                    from src.kc.modules.usage.service import refund_usage_event

                    await refund_usage_event(session, quota_event_uuid)
                    if hasattr(session, "commit"):
                        await session.commit()
                except Exception as refund_exc:  # noqa: BLE001
                    logger.warning("Artifact quota refund failed: %s", scrub_secrets(str(refund_exc)))
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("Artifact LLM call fell back to deterministic template: %s", scrub_secrets(str(exc)))

        if not content:
            node_lines = "\n".join(
                f"- **{n.get('type')}: {n.get('name')}** ({n.get('status')}) — {n.get('summary') or ''}"
                for n in (graph.get("nodes") or [])[:8]
            )
            content = (
                f"# {clean_title}\n\n"
                + (f"## Overview\n{clean_instructions}\n\n" if clean_instructions else "")
                + f"## Grounded Project Elements\n{node_lines or '- No project elements retrieved'}\n"
            )

    source_refs: dict[str, Any] = {
        "chunk_ids": chunk_ids,
        "node_uuids": node_uuids,
        "preferred_format": norm_format,
    }

    if artifact_uuid is None:
        art_row = (
            await session.execute(
                text(
                    """
                    INSERT INTO artifacts (project_uuid, convo_uuid, created_by, type, title, current_version)
                    VALUES (:p, :c, :u, :t, :title, 1)
                    RETURNING artifact_uuid, project_uuid, convo_uuid, type, title, status, current_version, created_at, updated_at
                    """
                ),
                {
                    "p": str(project_uuid),
                    "c": str(convo_uuid) if convo_uuid else None,
                    "u": str(user_uuid),
                    "t": norm_type,
                    "title": clean_title,
                },
            )
        ).mappings().one()
        resolved_art_uuid = str(art_row["artifact_uuid"])
        version = 1
    else:
        art_row = (
            await session.execute(
                text(
                    """
                    UPDATE artifacts
                    SET current_version = current_version + 1,
                        title = :title,
                        updated_at = now()
                    WHERE artifact_uuid = :a AND project_uuid = :p AND deleted_at IS NULL
                    RETURNING artifact_uuid, project_uuid, convo_uuid, type, title, status, current_version, created_at, updated_at
                    """
                ),
                {"a": str(artifact_uuid), "p": str(project_uuid), "title": clean_title},
            )
        ).mappings().first()
        if art_row is None:
            raise LookupError("Artifact not found in project")
        resolved_art_uuid = str(art_row["artifact_uuid"])
        version = int(art_row["current_version"])

    await session.execute(
        text(
            """
            INSERT INTO artifact_versions (artifact_uuid, version, content, source_refs, model, mode)
            VALUES (:a, :v, :content, CAST(:refs AS jsonb), :model, :mode)
            """
        ),
        {
            "a": resolved_art_uuid,
            "v": version,
            "content": content,
            "refs": json.dumps(source_refs),
            "model": resolved_model,
            "mode": mode,
        },
    )

    created_at_val = art_row.get("created_at")
    updated_at_val = art_row.get("updated_at")
    return {
        "artifact_uuid": resolved_art_uuid,
        "project_uuid": str(art_row["project_uuid"]),
        "convo_uuid": str(art_row["convo_uuid"]) if art_row.get("convo_uuid") else None,
        "created_by": str(user_uuid),
        "type": art_row["type"],
        "title": art_row["title"],
        "status": art_row["status"],
        "format": norm_format,
        "preferred_format": norm_format,
        "version": version,
        "current_version": int(art_row["current_version"]),
        "content": content,
        "source_refs": source_refs,
        "model": resolved_model,
        "mode": mode,
        "created_at": created_at_val.isoformat() if hasattr(created_at_val, "isoformat") else None,
        "updated_at": updated_at_val.isoformat() if hasattr(updated_at_val, "isoformat") else None,
    }


async def list_project_artifacts(session: AsyncSession, *, project_uuid: str) -> list[dict[str, Any]]:
    rows = (
        await session.execute(
            text(
                """
                SELECT a.artifact_uuid, a.project_uuid, a.convo_uuid, a.created_by, a.type, a.title,
                       a.status, a.current_version, a.created_at, a.updated_at,
                       (
                           SELECT av.source_refs->>'preferred_format'
                           FROM artifact_versions av
                           WHERE av.artifact_uuid = a.artifact_uuid
                           ORDER BY av.version DESC
                           LIMIT 1
                       ) AS preferred_format
                FROM artifacts a
                WHERE a.project_uuid = :p AND a.deleted_at IS NULL
                ORDER BY a.updated_at DESC
                """
            ),
            {"p": str(project_uuid)},
        )
    ).mappings().all()
    out: list[dict[str, Any]] = []
    for r in rows:
        pref_fmt = _extract_preferred_format({"preferred_format": r.get("preferred_format")})
        out.append(
            {
                "artifact_uuid": str(r["artifact_uuid"]),
                "project_uuid": str(r["project_uuid"]),
                "convo_uuid": str(r["convo_uuid"]) if r["convo_uuid"] else None,
                "created_by": str(r["created_by"]),
                "type": r["type"],
                "title": r["title"],
                "status": r["status"],
                "format": pref_fmt,
                "preferred_format": pref_fmt,
                "current_version": int(r["current_version"]),
                "created_at": r["created_at"].isoformat() if r["created_at"] else None,
                "updated_at": r["updated_at"].isoformat() if r["updated_at"] else None,
            }
        )
    return out


async def get_artifact_detail(
    session: AsyncSession,
    *,
    project_uuid: str,
    artifact_uuid: str,
) -> dict[str, Any]:
    art = (
        await session.execute(
            text(
                """
                SELECT artifact_uuid, project_uuid, convo_uuid, created_by, type, title,
                       status, current_version, created_at, updated_at
                FROM artifacts
                WHERE artifact_uuid = :a AND project_uuid = :p AND deleted_at IS NULL
                """
            ),
            {"a": str(artifact_uuid), "p": str(project_uuid)},
        )
    ).mappings().first()
    if art is None:
        raise LookupError("Artifact not found in project")

    ver_rows = (
        await session.execute(
            text(
                """
                SELECT version, content, source_refs, model, mode, created_at
                FROM artifact_versions
                WHERE artifact_uuid = :a
                ORDER BY version DESC
                """
            ),
            {"a": str(artifact_uuid)},
        )
    ).mappings().all()

    pref_fmt = _extract_preferred_format(ver_rows[0]["source_refs"] if ver_rows else None)
    return {
        "artifact_uuid": str(art["artifact_uuid"]),
        "project_uuid": str(art["project_uuid"]),
        "convo_uuid": str(art["convo_uuid"]) if art["convo_uuid"] else None,
        "type": art["type"],
        "title": art["title"],
        "status": art["status"],
        "format": pref_fmt,
        "preferred_format": pref_fmt,
        "current_version": int(art["current_version"]),
        "versions": [
            {
                "version": int(v["version"]),
                "content": v["content"],
                "source_refs": v["source_refs"],
                "model": v["model"],
                "mode": v["mode"],
                "created_at": v["created_at"].isoformat() if v["created_at"] else None,
            }
            for v in ver_rows
        ],
    }


async def delete_project_artifact(
    session: AsyncSession,
    *,
    project_uuid: str,
    artifact_uuid: str,
) -> dict[str, Any]:
    """Soft-delete an artifact in `project_uuid`."""
    deleted = (
        await session.execute(
            text(
                """
                UPDATE artifacts
                SET deleted_at = now(), updated_at = now()
                WHERE artifact_uuid = :a AND project_uuid = :p AND deleted_at IS NULL
                RETURNING artifact_uuid
                """
            ),
            {"a": str(artifact_uuid), "p": str(project_uuid)},
        )
    ).scalar_one_or_none()
    if deleted is None:
        raise LookupError("Artifact not found in project")
    return {"deleted": True, "artifact_uuid": str(deleted)}


def build_artifact_export(detail: dict[str, Any]) -> Any:
    """Convert an artifact detail payload into an `ExportDocument` for PDF or DOCX rendering."""
    from src.kc.modules.exports.markdown_model import ExportDocument, parse_markdown

    versions = list(detail.get("versions") or [])
    if not versions:
        raise LookupError("Artifact has no versions to export")
    latest = versions[0]
    content = str(latest.get("content") or "").strip()
    title = str(detail.get("title") or "Project Artifact")
    art_type = str(detail.get("type") or "other")
    type_label = "Document" if art_type in ("other", "document") else f"Artifact ({art_type})"
    ver_num = int(latest.get("version") or detail.get("current_version") or 1)
    exported = datetime.now(UTC).strftime("%d %b %Y")
    meta = f"{type_label} · v{ver_num} · Exported {exported} · Model: {latest.get('model') or 'managed'}"
    return ExportDocument(
        title=title,
        meta=meta,
        blocks=parse_markdown(content),
        sources=[],
    )


async def add_artifact_to_knowledge_base(
    session: AsyncSession,
    *,
    project_uuid: str,
    artifact_uuid: str,
    user_uuid: str,
) -> dict[str, Any]:
    """Promote a generated artifact into the project's Knowledge Base (`documents` + `chunks` RAG + Graph)."""
    detail = await get_artifact_detail(
        session,
        project_uuid=str(project_uuid),
        artifact_uuid=str(artifact_uuid),
    )
    versions = list(detail.get("versions") or [])
    if not versions:
        raise LookupError("Artifact has no content to add to Knowledge Base")

    latest = versions[0]
    content = str(latest.get("content") or "").strip()
    title = str(detail.get("title") or "Artifact")
    art_type = str(detail.get("type") or "other")
    ver_num = int(latest.get("version") or detail.get("current_version") or 1)

    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:48].rstrip("-") or "artifact"
    filename = f"{slug}-v{ver_num}.md"
    full_md = content if content.startswith("#") else f"# {title}\n\n{content}"
    data_bytes = full_md.encode("utf-8")
    doc_hash = hashlib.sha256(data_bytes).hexdigest()
    size_bytes = len(data_bytes)
    description = f"Generated {art_type} artifact (v{ver_num}): {title}"

    doc_row = (
        await session.execute(
            text(
                """
                INSERT INTO documents (
                    project_uuid, filename, doc_hash, mime_type, size_bytes,
                    uploaded_by, status, doc_kind, description, page_count
                )
                VALUES (:p, :fn, :doc_hash, 'text/markdown', :size, :u, 'ready', 'other', :desc, 1)
                ON CONFLICT (project_uuid, doc_hash) DO UPDATE
                SET deleted_at = NULL,
                    status = 'ready',
                    filename = EXCLUDED.filename,
                    description = EXCLUDED.description,
                    error = NULL
                RETURNING doc_uuid, project_uuid, filename, doc_hash, uploaded_by, mime_type,
                          size_bytes, storage_path, status, doc_kind, description, page_count,
                          error, created_at
                """
            ),
            {
                "p": str(project_uuid),
                "fn": filename,
                "doc_hash": doc_hash,
                "size": size_bytes,
                "u": str(user_uuid),
                "desc": description,
            },
        )
    ).mappings().one()

    doc_uuid_str = str(doc_row["doc_uuid"])
    from src.kc.modules.ingestion.parsers.docling_parser import parse_txt

    parsed_txt = parse_txt(data_bytes, filename, doc_uuid_str)
    chunks = parsed_txt.get("chunks", []) if isinstance(parsed_txt, dict) else parsed_txt

    if chunks:
        from src.kc.modules.ingestion.parsers.ingestion import _embed_chunks

        try:
            embeddings = await _embed_chunks(chunks)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Artifact KB embedding fallback used: %s", scrub_secrets(str(exc)))
            embeddings = [[0.01] * EMBED_DIMS for _ in chunks]

        await session.execute(
            text("DELETE FROM chunks WHERE project_uuid = :p AND doc_uuid = :d"),
            {"p": str(project_uuid), "d": doc_uuid_str},
        )
        for chunk, embedding in zip(chunks, embeddings, strict=True):
            await session.execute(
                text(
                    """
                    INSERT INTO chunks (chunk_id, project_uuid, doc_uuid, ordinal, kind, heading_path,
                                        page_start, page_end, text, embed_text, text_hash,
                                        payload, embedding, embed_model, dims)
                    VALUES (:chunk_id, :p, :d, :ordinal, :kind, :heading_path,
                            :page_start, :page_end, :text, :embed_text, :text_hash,
                            CAST(:payload AS jsonb), CAST(:embedding AS vector), :embed_model, :dims)
                    """
                ),
                {
                    "p": str(project_uuid),
                    "d": doc_uuid_str,
                    "chunk_id": chunk["chunk_id"],
                    "ordinal": chunk["ordinal"],
                    "kind": chunk["kind"],
                    "heading_path": chunk.get("heading_path", ""),
                    "page_start": chunk.get("page_start", 1),
                    "page_end": chunk.get("page_end", 1),
                    "text": chunk["text"],
                    "embed_text": chunk["embed_text"],
                    "text_hash": chunk["text_hash"],
                    "payload": json.dumps(chunk["payload"]),
                    "embedding": str(embedding),
                    "embed_model": settings.embed_model,
                    "dims": EMBED_DIMS,
                },
            )

    invalidate_allowed_nodes_cache(str(project_uuid))
    created_at_val = doc_row.get("created_at")
    return {
        "doc_uuid": doc_uuid_str,
        "project_uuid": str(doc_row.get("project_uuid") or project_uuid),
        "filename": str(doc_row.get("filename") or filename),
        "doc_hash": str(doc_row.get("doc_hash") or doc_hash),
        "uploaded_by": str(doc_row.get("uploaded_by") or user_uuid),
        "mime_type": str(doc_row.get("mime_type") or "text/markdown"),
        "size_bytes": int(doc_row.get("size_bytes") or size_bytes),
        "storage_path": doc_row.get("storage_path"),
        "status": str(doc_row.get("status") or "ready"),
        "doc_kind": str(doc_row.get("doc_kind") or "other"),
        "description": str(doc_row.get("description") or description),
        "page_count": int(doc_row.get("page_count") or 1),
        "error": doc_row.get("error"),
        "created_at": created_at_val.isoformat() if hasattr(created_at_val, "isoformat") else None,
        "chunks_indexed": len(chunks),
    }


# ---------------------------------------------------------------------------
# Durable Background Artifact Jobs (Queue Worker + Detached BYOK Runner)
# ---------------------------------------------------------------------------


class _ArtifactTaskRegistry:
    def __init__(self) -> None:
        self._tasks: dict[str, asyncio.Task[None]] = {}

    def start(self, job_id: str, coro) -> asyncio.Task[None]:
        key = str(job_id)
        task = asyncio.create_task(coro)
        self._tasks[key] = task

        def _cleanup(_t: asyncio.Task[None]) -> None:
            if self._tasks.get(key) is _t:
                self._tasks.pop(key, None)

        task.add_done_callback(_cleanup)
        return task

    def cancel(self, job_id: str) -> bool:
        task = self._tasks.get(str(job_id))
        if task is not None and not task.done():
            task.cancel()
            return True
        return False

    async def shutdown(self) -> None:
        active = [t for t in self._tasks.values() if not t.done()]
        for t in active:
            t.cancel()
        if active:
            await asyncio.gather(*active, return_exceptions=True)


artifact_task_registry = _ArtifactTaskRegistry()


async def run_artifact_job(job: dict[str, Any]) -> None:
    """Postgres worker handler (`HANDLERS['artifact']`) for durable managed artifact generation."""
    job_id = str(job.get("job_id")) if job.get("job_id") else None
    if job_id and await is_cancel_requested(job_id):
        raise JobCancelledError("Artifact generation cancelled by user.")
    payload = job.get("payload") or {}
    if isinstance(payload, str):
        payload = json.loads(payload)
    if job_id:
        await set_job_stage(job_id, "synthesizing")
    async with SessionLocal() as session:
        await generate_project_artifact(
            session,
            project_uuid=str(job["project_uuid"]),
            user_uuid=str(job["user_uuid"]),
            artifact_type=str(payload.get("artifact_type") or "document"),
            title=payload.get("title"),
            instructions=str(payload.get("prompt") or payload.get("instructions") or ""),
            preferred_format=str(payload.get("format") or payload.get("preferred_format") or "md"),
            convo_uuid=str(payload["convo_uuid"]) if payload.get("convo_uuid") else None,
            artifact_uuid=str(payload["artifact_uuid"]) if payload.get("artifact_uuid") else None,
            mode="managed",
            base_url=payload.get("base_url"),
            model=payload.get("model"),
        )
        if job_id and await is_cancel_requested(job_id):
            await session.rollback()
            raise JobCancelledError("Artifact generation cancelled by user.")
        await session.commit()


def launch_detached_artifact_job(
    *,
    job_id: str,
    project_uuid: str,
    user_uuid: str,
    artifact_type: str | None = "document",
    title: str | None = None,
    instructions: str = "",
    preferred_format: str | None = "md",
    convo_uuid: str | None = None,
    artifact_uuid: str | None = None,
    mode: Literal["managed", "byok"] = "managed",
    byok_api_key: str | None = None,
    base_url: str | None = None,
    model: str | None = None,
) -> asyncio.Task[None]:
    """Run an artifact synthesis task detached from the HTTP request (used for BYOK or local fallback)."""

    async def _runner() -> None:
        try:
            await set_job_stage(job_id, "synthesizing")
            async with SessionLocal() as session:
                await generate_project_artifact(
                    session,
                    project_uuid=project_uuid,
                    user_uuid=user_uuid,
                    artifact_type=artifact_type,
                    title=title,
                    instructions=instructions,
                    preferred_format=preferred_format,
                    convo_uuid=convo_uuid,
                    artifact_uuid=artifact_uuid,
                    mode=mode,
                    byok_api_key=byok_api_key,
                    base_url=base_url,
                    model=model,
                )
                if await is_cancel_requested(job_id):
                    await session.rollback()
                    raise JobCancelledError("Artifact generation cancelled by user.")
                await session.commit()
            await complete_job(job_id)
        except (asyncio.CancelledError, JobCancelledError):
            try:
                await mark_job_cancelled(job_id, "Cancelled by user")
            except Exception as cancel_exc:  # noqa: BLE001
                logger.warning("Could not mark artifact job %s cancelled: %s", job_id, scrub_secrets(str(cancel_exc)))
        except Exception as exc:  # noqa: BLE001
            try:
                await fail_job(job_id, scrub_secrets(str(exc)))
            except Exception as fail_exc:  # noqa: BLE001
                logger.warning("Could not mark artifact job %s failed: %s", job_id, scrub_secrets(str(fail_exc)))

    return artifact_task_registry.start(job_id, _runner())
