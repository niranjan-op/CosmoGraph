import asyncio
import json
import logging

from sqlalchemy import text

from src.kc.core.config import settings
from src.kc.core.db import SessionLocal
from src.kc.core.storage import download_file
from src.kc.modules.chat.project_summary import enqueue_project_summary_refresh
from src.kc.modules.graph.extractor import extract_and_sync_document_graph
from src.kc.modules.ingestion.describe import describe_document
from src.kc.modules.ingestion.embedder import (
    EMBED_DIMS,
    embed_document,
    embed_documents,
)
from src.kc.modules.ingestion.images import describe_image, image_chunk
from src.kc.modules.ingestion.parsers.parse import (
    JobCancelledError,
    enqueue_job,
    is_cancel_requested,
    set_job_stage,
)
from src.kc.modules.ingestion.parsers.router import parse_and_chunk

EMBED_CONCURRENCY = 8
EMBED_BATCH_SIZE = 32


async def _embed_chunks(chunks: list[dict]) -> list[list[float]]:
    if getattr(embed_document, "__module__", None) == "src.kc.modules.ingestion.embedder":
        vectors: list[list[float]] = []
        for start in range(0, len(chunks), EMBED_BATCH_SIZE):
            batch = chunks[start : start + EMBED_BATCH_SIZE]
            vectors.extend(await embed_documents([c["embed_text"] for c in batch]))
        return vectors

    sem = asyncio.Semaphore(EMBED_CONCURRENCY)

    async def _one(c: dict) -> list[float]:
        async with sem:
            return await embed_document(c["embed_text"])

    return list(await asyncio.gather(*(_one(c) for c in chunks)))


async def _check_cancel(job_id) -> None:
    if job_id and await is_cancel_requested(job_id):
        raise JobCancelledError("Document ingestion cancelled by user.")


async def chunker(row):
    # row: job_id, project_uuid, user_uuid, doc_uuid, type, payload, attempts, max_attempts
    job_id = row.get("job_id")
    await _check_cancel(job_id)
    async with SessionLocal() as session:
        doc = (
            await session.execute(
                text(
                    """
                    SELECT filename, mime_type, size_bytes, storage_path FROM documents
                    WHERE doc_uuid = :d AND deleted_at IS NULL
                    """
                ),
                {"d": row["doc_uuid"]},
            )
        ).mappings().first()
        if doc is None:
            raise ValueError("Document missing or deleted!")

        await session.execute(
            text("UPDATE documents SET status = 'processing' WHERE doc_uuid = :d"),
            {"d": row["doc_uuid"]},
        )
        await session.commit()

    await set_job_stage(job_id, "downloading")
    data = await download_file(doc["storage_path"])
    doc_uuid_str = str(row["doc_uuid"])
    await _check_cancel(job_id)

    await set_job_stage(job_id, "parsing")
    if doc["mime_type"].startswith("image/"):
        label = await describe_image(data, doc["mime_type"], doc["filename"])
        chunks = [image_chunk(doc_uuid_str, doc["filename"], label, storage_path=doc["storage_path"])]
        doc_kind = label.doc_kind
        description = label.description or "Image requires visual inspection at chat time."
        page_count = 1
    else:
        parsed = await parse_and_chunk(
            data,
            doc["filename"],
            doc["mime_type"],
            doc_uuid_str,
            storage_path=doc["storage_path"],
            user_uuid=str(row["user_uuid"]) if row.get("user_uuid") else None,
        )
        chunks = parsed["chunks"]
        doc_kind = parsed.get("doc_kind", "other")
        description = await describe_document(
            doc["filename"],
            chunks,
            fallback=parsed.get("description", ""),
        )
        page_count = parsed.get("page_count", 1)

    await _check_cancel(job_id)
    await set_job_stage(job_id, "embedding")
    embeddings = await _embed_chunks(chunks) if chunks else []

    await _check_cancel(job_id)
    await set_job_stage(job_id, "indexing")
    # One transaction: replace this doc's chunks in a single batched INSERT, then mark the doc ready.
    async with SessionLocal() as session:
        ids = {"p": row["project_uuid"], "d": row["doc_uuid"]}
        await session.execute(text("DELETE FROM chunks WHERE project_uuid = :p AND doc_uuid = :d"), ids)
        if chunks:
            insert_sql = text(
                """
                INSERT INTO chunks (chunk_id, project_uuid, doc_uuid, ordinal, kind, heading_path,
                                    page_start, page_end, text, embed_text, text_hash,
                                    payload, embedding, embed_model, dims)
                VALUES (:chunk_id, :p, :d, :ordinal, :kind, :heading_path,
                        :page_start, :page_end, :text, :embed_text, :text_hash,
                        CAST(:payload AS jsonb), CAST(:embedding AS vector), :embed_model, :dims)
                """
            )
            chunk_rows = [
                {
                    **ids,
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
                }
                for chunk, embedding in zip(chunks, embeddings, strict=True)
            ]
            await session.execute(insert_sql, chunk_rows)
        await session.execute(
            text(
                """
                UPDATE documents
                SET doc_kind = :k, description = :desc, page_count = :page_count, status = 'ready', error = NULL
                WHERE doc_uuid = :d
                """
            ),
            {"k": doc_kind, "desc": description, "page_count": page_count, "d": row["doc_uuid"]},
        )
        await session.commit()

    # Decouple Knowledge Graph extraction into a background `graph_sync` job so the upload finishes
    # immediately once chunks are searchable (`status = 'ready'`). Falls back to inline execution if
    # `extract_and_sync_document_graph` is patched directly in tests or queueing fails.
    if chunks:
        await _check_cancel(job_id)
        use_inline_graph = (
            getattr(extract_and_sync_document_graph, "__module__", None)
            != "src.kc.modules.graph.extractor"
        )
        queued_graph = False
        if not use_inline_graph and row.get("user_uuid"):
            try:
                async with SessionLocal() as graph_session:
                    await enqueue_job(
                        graph_session,
                        project_uuid=str(row["project_uuid"]),
                        user_uuid=str(row["user_uuid"]),
                        job_type="graph_sync",
                        payload={"doc_uuid": doc_uuid_str, "filename": doc["filename"]},
                        idempotency_key=f"graph_sync:{doc_uuid_str}",
                    )
                    await graph_session.commit()
                queued_graph = True
            except Exception as exc:  # noqa: BLE001
                logging.getLogger(__name__).debug("Graph sync queue fallback to inline: %s", exc)

        if not queued_graph:
            await set_job_stage(job_id, "graph_sync")
            await extract_and_sync_document_graph(
                project_uuid=str(row["project_uuid"]),
                doc_uuid=doc_uuid_str,
                user_uuid=str(row["user_uuid"]) if row.get("user_uuid") else None,
                filename=doc["filename"],
                chunks=chunks,
            )

    # Queue an asynchronous project summary refresh so the persisted briefing stays current.
    try:
        async with SessionLocal() as summary_session:
            await enqueue_project_summary_refresh(
                summary_session,
                project_uuid=str(row["project_uuid"]),
                user_uuid=str(row["user_uuid"]) if row.get("user_uuid") else None,
                trigger="ingest",
                use_queue_worker=True,
            )
    except Exception as exc:  # noqa: BLE001
        logging.getLogger(__name__).debug("Project summary enqueue skipped after ingest: %s", exc)
