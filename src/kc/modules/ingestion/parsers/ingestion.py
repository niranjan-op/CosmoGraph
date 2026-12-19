import asyncio
import gc
import json
import logging
from contextlib import nullcontext

from sqlalchemy import text

from src.kc.core.cache import invalidate_project_cache
from src.kc.core.config import settings
from src.kc.core.db import SessionLocal
from src.kc.core.storage import download_file, take_cached_upload_bytes
from src.kc.core.trigger import trigger_worker_background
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
    emit_pg_job_notify,
    enqueue_job,
    is_cancel_requested,
    notify_job_enqueued,
    set_job_stage,
    set_job_stage_and_check_cancel,
)
from src.kc.modules.ingestion.parsers.router import parse_and_chunk

EMBED_CONCURRENCY = 8
EMBED_BATCH_SIZE = 32
CHUNK_INSERT_BATCH_SIZE = 200

_BULK_INSERT_CHUNKS_SQL = text(
    """
    INSERT INTO chunks (
        chunk_id, project_uuid, doc_uuid, ordinal, kind, heading_path,
        page_start, page_end, text, embed_text, text_hash,
        payload, embedding, embed_model, dims
    )
    SELECT
        t.chunk_id, :p, :d, t.ordinal, t.kind, t.heading_path,
        t.page_start, t.page_end, t.text, t.embed_text, t.text_hash,
        CAST(t.payload AS jsonb), CAST(t.embedding AS vector), :embed_model, :dims
    FROM unnest(
        CAST(:chunk_ids AS text[]),
        CAST(:ordinals AS int[]),
        CAST(:kinds AS text[]),
        CAST(:heading_paths AS text[]),
        CAST(:page_starts AS int[]),
        CAST(:page_ends AS int[]),
        CAST(:texts AS text[]),
        CAST(:embed_texts AS text[]),
        CAST(:text_hashes AS text[]),
        CAST(:payloads AS text[]),
        CAST(:embeddings AS text[])
    ) AS t(
        chunk_id, ordinal, kind, heading_path,
        page_start, page_end, text, embed_text, text_hash,
        payload, embedding
    )
    """
)


async def _embed_chunks(chunks: list[dict], *, job_id: object = None) -> list[list[float]]:
    if getattr(embed_document, "__module__", None) == "src.kc.modules.ingestion.embedder":
        vectors: list[list[float]] = []
        for batch_num, start in enumerate(range(0, len(chunks), EMBED_BATCH_SIZE)):
            if job_id and batch_num > 0 and batch_num % 4 == 0:
                await _check_cancel(job_id)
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


async def _advance_stage(job_id, stage: str) -> None:
    if not job_id:
        return
    if await set_job_stage_and_check_cancel(job_id, stage):
        raise JobCancelledError("Document ingestion cancelled by user.")


async def _bulk_insert_chunks(
    session,
    *,
    project_uuid,
    doc_uuid,
    chunks: list[dict],
    embeddings: list[list[float]],
) -> None:
    for start in range(0, len(chunks), CHUNK_INSERT_BATCH_SIZE):
        c_slice = chunks[start : start + CHUNK_INSERT_BATCH_SIZE]
        e_slice = embeddings[start : start + CHUNK_INSERT_BATCH_SIZE]
        await session.execute(
            _BULK_INSERT_CHUNKS_SQL,
            {
                "p": project_uuid,
                "d": doc_uuid,
                "embed_model": settings.embed_model,
                "dims": EMBED_DIMS,
                "chunk_ids": [c["chunk_id"] for c in c_slice],
                "ordinals": [int(c["ordinal"]) for c in c_slice],
                "kinds": [str(c["kind"]) for c in c_slice],
                "heading_paths": [str(c.get("heading_path", "")) for c in c_slice],
                "page_starts": [int(c.get("page_start", 1)) for c in c_slice],
                "page_ends": [int(c.get("page_end", 1)) for c in c_slice],
                "texts": [str(c["text"]) for c in c_slice],
                "embed_texts": [str(c["embed_text"]) for c in c_slice],
                "text_hashes": [str(c["text_hash"]) for c in c_slice],
                "payloads": [json.dumps(c["payload"]) for c in c_slice],
                "embeddings": [str(e) for e in e_slice],
            },
        )


async def chunker(row):
    # row: job_id, project_uuid, user_uuid, doc_uuid, type, payload, attempts, max_attempts
    job_id = row.get("job_id")
    proj_id_str = str(row["project_uuid"])
    doc_uuid_str = str(row["doc_uuid"])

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
        if job_id:
            await session.execute(
                text("UPDATE jobs SET stage = :st WHERE job_id = :j"),
                {"j": job_id, "st": "downloading"},
            )
        await session.commit()
    invalidate_project_cache(proj_id_str)

    data = take_cached_upload_bytes(doc["storage_path"])
    if data is None:
        data = await download_file(doc["storage_path"])

    await _advance_stage(job_id, "parsing")
    is_image = str(doc["mime_type"] or "").startswith("image/")
    if is_image:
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
        page_count = parsed.get("page_count", 1)
        # Use immediate fallback description so status='ready' never waits on an LLM call;
        # deferred LLM summarization runs concurrently inside the background `graph_sync` job.
        description = (
            parsed.get("description")
            or f"Parsed {doc['filename']} ({page_count} pages, {len(chunks)} chunks)"
        )
        del parsed

    # Release raw file bytes & parser intermediates before ONNX embedding allocates tensors.
    del data
    gc.collect()

    await _advance_stage(job_id, "embedding")
    embeddings = await _embed_chunks(chunks, job_id=job_id) if chunks else []

    await _advance_stage(job_id, "indexing")
    # One transaction: replace this doc's chunks in a single bulk UNNEST INSERT, then mark the doc ready.
    async with SessionLocal() as session:
        ids = {"p": row["project_uuid"], "d": row["doc_uuid"]}
        await session.execute(text("DELETE FROM chunks WHERE project_uuid = :p AND doc_uuid = :d"), ids)
        if chunks:
            await _bulk_insert_chunks(
                session,
                project_uuid=row["project_uuid"],
                doc_uuid=row["doc_uuid"],
                chunks=chunks,
                embeddings=embeddings,
            )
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
    invalidate_project_cache(proj_id_str)

    # Decouple Knowledge Graph extraction + LLM document description into background `graph_sync`,
    # coalesced with `project_summary` enqueueing to avoid extra WAN DB sessions.
    queued_graph = False
    summary_enqueued = False
    if chunks:
        use_inline_graph = (
            getattr(extract_and_sync_document_graph, "__module__", None)
            != "src.kc.modules.graph.extractor"
        )
        if not use_inline_graph and row.get("user_uuid"):
            try:
                async with SessionLocal() as post_session:
                    await enqueue_job(
                        post_session,
                        project_uuid=proj_id_str,
                        user_uuid=str(row["user_uuid"]),
                        job_type="graph_sync",
                        payload={
                            "doc_uuid": doc_uuid_str,
                            "filename": doc["filename"],
                            "needs_description": not is_image,
                        },
                        idempotency_key=f"graph_sync:{doc_uuid_str}",
                    )
                    try:
                        sp = post_session.begin_nested() if hasattr(post_session, "begin_nested") else nullcontext()
                        async with sp:
                            await enqueue_project_summary_refresh(
                                post_session,
                                project_uuid=proj_id_str,
                                user_uuid=str(row["user_uuid"]),
                                trigger="ingest",
                                use_queue_worker=True,
                                commit=False,
                                trigger_dispatch=False,
                                return_summary=False,
                            )
                        summary_enqueued = True
                    except Exception as sum_exc:  # noqa: BLE001
                        logging.getLogger(__name__).debug("Project summary enqueue skipped after ingest: %s", sum_exc)
                    await emit_pg_job_notify(post_session, "graph_sync")
                    await post_session.commit()
                queued_graph = True
                notify_job_enqueued("graph_sync")
                if summary_enqueued:
                    notify_job_enqueued("project_summary")
                trigger_worker_background()
            except Exception as exc:  # noqa: BLE001
                logging.getLogger(__name__).debug("Graph sync queue fallback to inline: %s", exc)

        if not queued_graph:
            await set_job_stage(job_id, "graph_sync")
            if not is_image:
                try:
                    enriched = await describe_document(doc["filename"], chunks, fallback=description)
                    if enriched and enriched != description:
                        async with SessionLocal() as desc_session:
                            await desc_session.execute(
                                text("UPDATE documents SET description = :desc WHERE doc_uuid = :d"),
                                {"desc": enriched, "d": row["doc_uuid"]},
                            )
                            await desc_session.commit()
                except Exception as exc:  # noqa: BLE001
                    logging.getLogger(__name__).debug("Inline document description fallback skipped: %s", exc)
            await extract_and_sync_document_graph(
                project_uuid=proj_id_str,
                doc_uuid=doc_uuid_str,
                user_uuid=str(row["user_uuid"]) if row.get("user_uuid") else None,
                filename=doc["filename"],
                chunks=chunks,
            )

    if not summary_enqueued and not queued_graph:
        try:
            async with SessionLocal() as summary_session:
                await enqueue_project_summary_refresh(
                    summary_session,
                    project_uuid=proj_id_str,
                    user_uuid=str(row["user_uuid"]) if row.get("user_uuid") else None,
                    trigger="ingest",
                    use_queue_worker=True,
                    trigger_dispatch=False,
                    return_summary=False,
                )
            notify_job_enqueued("project_summary")
            trigger_worker_background()
        except Exception as exc:  # noqa: BLE001
            logging.getLogger(__name__).debug("Project summary enqueue skipped after ingest: %s", exc)
