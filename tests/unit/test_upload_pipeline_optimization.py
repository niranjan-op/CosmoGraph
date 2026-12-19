from __future__ import annotations

import asyncio
import time
from io import BytesIO

import pytest
from fastapi import UploadFile

from src.kc.core import storage, trigger
from src.kc.core.config import Settings


def _base_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@127.0.0.1:5433/appdb")
    monkeypatch.setenv("FIREBASE_PROJECT_ID", "demo-proj")
    monkeypatch.setenv("S3_ENDPOINT", "http://127.0.0.1:9000")
    monkeypatch.setenv("S3_BUCKET", "kc-test")


def test_settings_allows_ingest_workers_in_api_with_cloudrun(monkeypatch: pytest.MonkeyPatch) -> None:
    _base_env(monkeypatch)
    monkeypatch.setenv("QUEUE_DISPATCHER", "cloudrun")
    monkeypatch.setenv("CLOUD_RUN_REGION", "us-central1")
    monkeypatch.setenv("CLOUD_RUN_JOB_NAME", "kc-worker")
    monkeypatch.setenv("RUN_LOCAL_WORKERS", "false")
    monkeypatch.setenv("RUN_INGEST_WORKERS_IN_API", "true")
    monkeypatch.setenv("INGEST_WORKER_CONCURRENCY", "2")

    cfg = Settings(_env_file=None)  # pyright: ignore[reportCallIssue]
    assert cfg.run_ingest_workers_in_api is True
    assert cfg.ingest_worker_concurrency == 2


def test_settings_still_rejects_run_local_workers_with_cloudrun(monkeypatch: pytest.MonkeyPatch) -> None:
    _base_env(monkeypatch)
    monkeypatch.setenv("QUEUE_DISPATCHER", "cloudrun")
    monkeypatch.setenv("CLOUD_RUN_REGION", "us-central1")
    monkeypatch.setenv("CLOUD_RUN_JOB_NAME", "kc-worker")
    monkeypatch.setenv("RUN_LOCAL_WORKERS", "true")

    with pytest.raises(ValueError, match="RUN_LOCAL_WORKERS"):
        Settings(_env_file=None)  # pyright: ignore[reportCallIssue]


def test_upload_byte_handoff_stash_take_evict_and_oversized() -> None:
    handoff = storage._UploadByteHandoff(max_bytes=10, ttl_seconds=60.0)
    handoff.stash("p/a.txt", b"123456")
    assert handoff.take("p/a.txt") == b"123456"
    # Single-consume: second take is a miss
    assert handoff.take("p/a.txt") is None

    # Evicts oldest when exceeding max_bytes
    handoff.stash("p/1.txt", b"123456")
    handoff.stash("p/2.txt", b"abcdef")
    assert handoff.take("p/1.txt") is None
    assert handoff.take("p/2.txt") == b"abcdef"

    # Oversized entry (> max_bytes) is silently ignored without crashing
    handoff.stash("p/huge.bin", b"x" * 20)
    assert handoff.take("p/huge.bin") is None


def test_upload_byte_handoff_ttl_expiry(monkeypatch: pytest.MonkeyPatch) -> None:
    now = 1000.0
    monkeypatch.setattr(time, "monotonic", lambda: now)
    handoff = storage._UploadByteHandoff(max_bytes=1024, ttl_seconds=5.0)
    handoff.stash("p/a.txt", b"hello")
    now = 1006.0
    assert handoff.take("p/a.txt") is None


@pytest.mark.asyncio
async def test_upload_file_stashes_bytes_for_handoff(monkeypatch: pytest.MonkeyPatch) -> None:
    storage.clear_upload_byte_cache()
    uploaded: list[tuple[bytes, str]] = []

    def _fake_upload_bytes_sync(data: bytes, content_type: str | None, path: str) -> None:
        uploaded.append((data, path))

    monkeypatch.setattr(storage, "_upload_bytes_sync", _fake_upload_bytes_sync)
    up = UploadFile(filename="note.txt", file=BytesIO(b"hello handoff"))
    await storage.upload_file(up, "proj/doc.txt")

    assert uploaded == [(b"hello handoff", "proj/doc.txt")]
    assert storage.take_cached_upload_bytes("proj/doc.txt") == b"hello handoff"
    assert storage.take_cached_upload_bytes("proj/doc.txt") is None


@pytest.mark.asyncio
async def test_trigger_worker_background_returns_immediately_and_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    called = asyncio.Event()

    async def _fake_trigger() -> None:
        await asyncio.sleep(0.01)
        called.set()

    monkeypatch.setattr(trigger.settings, "queue_dispatcher", "cloudrun")
    monkeypatch.setattr(trigger, "trigger_worker", _fake_trigger)

    task = trigger.trigger_worker_background()
    assert task is not None
    assert not called.is_set()
    await asyncio.wait_for(called.wait(), timeout=1.0)
    await task


# --- Task 2: Priority lanes, instant wakeup, stage+cancel, and pooler guard ---

from src.kc.modules.ingestion.parsers import parse as parse_mod
from src.kc.worker import __main__ as worker_main
from src.kc.worker import runner as runner_mod


@pytest.mark.asyncio
async def test_claim_filters_by_job_types_and_prioritizes_ingest(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[tuple[str, dict]] = []

    class _FakeRes:
        def mappings(self):
            return self

        def first(self):
            return None

    class _FakeSess:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def execute(self, stmt, params=None):
            captured.append((" ".join(str(stmt).split()), dict(params or {})))
            return _FakeRes()

        async def commit(self):
            pass

    monkeypatch.setattr(parse_mod, "SessionLocal", lambda: _FakeSess())

    await parse_mod.claim("w-fast", job_types=parse_mod.INGEST_JOB_TYPES)
    assert "type = ANY(:types)" in captured[-1][0]
    assert captured[-1][1]["types"] == ["ingest"]

    await parse_mod.claim("w-all")
    assert "CASE WHEN type = 'ingest' THEN 0 ELSE 1 END" in captured[-1][0]


@pytest.mark.asyncio
async def test_set_job_stage_and_check_cancel_returns_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    class _FakeRes:
        def __init__(self, val):
            self._val = val

        def scalar_one_or_none(self):
            return self._val

    class _FakeSess:
        def __init__(self, flag):
            self._flag = flag

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def execute(self, stmt, params=None):
            assert "UPDATE jobs" in str(stmt) and "SET stage = :st" in str(stmt)
            return _FakeRes(self._flag)

        async def commit(self):
            pass

    monkeypatch.setattr(parse_mod, "SessionLocal", lambda: _FakeSess(False))
    assert await parse_mod.set_job_stage_and_check_cancel("job-1", "parsing") is False

    monkeypatch.setattr(parse_mod, "SessionLocal", lambda: _FakeSess(True))
    assert await parse_mod.set_job_stage_and_check_cancel("job-1", "embedding") is True


@pytest.mark.asyncio
async def test_run_worker_wakes_immediately_on_notify_job_enqueued(monkeypatch: pytest.MonkeyPatch) -> None:
    stop = asyncio.Event()
    claimed_calls = 0
    woke_fast = asyncio.Event()

    async def _fake_setup_cp():
        return None

    async def _fake_cb(bypass_cache: bool = False):
        return {"shutdown": False}

    async def _fake_requeue():
        return None

    async def _fake_reap():
        return None

    async def _fake_claim(worker_id: str, *, job_types=None):
        nonlocal claimed_calls
        claimed_calls += 1
        if claimed_calls >= 2:
            woke_fast.set()
            stop.set()

    monkeypatch.setattr(runner_mod, "setup_checkpointer", _fake_setup_cp)
    monkeypatch.setattr(runner_mod, "get_circuit_breaker_status", _fake_cb)
    monkeypatch.setattr(runner_mod, "requeue_due_paused_runs", _fake_requeue)
    monkeypatch.setattr(runner_mod, "reap", _fake_reap)
    monkeypatch.setattr(runner_mod, "claim", _fake_claim)

    ev = asyncio.Event()
    parse_mod.register_lane_wakeup("ingest", ev)
    try:
        worker_task = asyncio.create_task(
            runner_mod.run_worker(
                "w-ingest-0",
                exit_when_empty=False,
                stop=stop,
                job_types=parse_mod.INGEST_JOB_TYPES,
                wakeup_event=ev,
            )
        )
        await asyncio.sleep(0.05)
        t0 = time.monotonic()
        parse_mod.notify_job_enqueued("ingest")
        await asyncio.wait_for(woke_fast.wait(), timeout=0.5)
        elapsed = time.monotonic() - t0
        assert elapsed < 0.4, f"Worker took {elapsed:.3f}s instead of waking immediately"
        await asyncio.wait_for(worker_task, timeout=1.0)
    finally:
        parse_mod.unregister_lane_wakeup("ingest", ev)


def test_is_transaction_pooler_detection() -> None:
    assert worker_main._is_transaction_pooler(
        "postgresql://postgres.ref:pw@aws-1-ap-southeast-2.pooler.supabase.com:6543/postgres"
    )
    assert worker_main._is_transaction_pooler(
        "postgresql://u:p@db.example.com:5432/appdb?pgbouncer=true"
    )
    assert not worker_main._is_transaction_pooler(
        "postgresql+psycopg://kc:pw@127.0.0.1:5433/appdb"
    )
    assert not worker_main._is_transaction_pooler(
        "postgresql+psycopg://kc_app:pw@/appdb?host=/cloudsql/proj:us-central1:kc-pg"
    )


# --- Task 3: Single-pass Smart-Skip PDF and warm length-sorted ONNX embedder ---

import numpy as np
from fpdf import FPDF

from src.kc.modules.ingestion import embedder as embedder_mod
from src.kc.modules.ingestion.parsers import pdf_local


def _make_simple_pdf_bytes() -> bytes:
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 18)
    pdf.cell(0, 12, "Architecture Overview", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 11)
    pdf.multi_cell(0, 6, "Knowledge Cartographer indexes documents into chunks for hybrid retrieval.")
    return bytes(pdf.output())


def test_single_pass_smart_skip_opens_pdfplumber_once_and_matches_two_pass(monkeypatch: pytest.MonkeyPatch) -> None:
    import pdfplumber

    pdf_bytes = _make_simple_pdf_bytes()
    expected_report = pdf_local.inspect_pdf_complexity(pdf_bytes)
    assert expected_report.is_simple_text_only is True
    expected_doc = pdf_local.parse_pdf_local(
        pdf_bytes,
        "simple.pdf",
        complexity=expected_report,
        include_vision_crops=False,
        parser_tier="local_smart_skip",
    )

    open_count = 0
    real_open = pdfplumber.open

    def _counting_open(*args, **kwargs):
        nonlocal open_count
        open_count += 1
        return real_open(*args, **kwargs)

    monkeypatch.setattr(pdfplumber, "open", _counting_open)
    report, parsed = pdf_local.inspect_and_maybe_parse_simple_pdf(pdf_bytes, "simple.pdf")

    assert open_count == 1
    assert report.is_simple_text_only is True
    assert parsed is not None
    assert parsed.parser_tier == "local_smart_skip"
    assert [p.markdown for p in parsed.pages] == [p.markdown for p in expected_doc.pages]


def test_embedder_length_sorted_minibatching_preserves_order_and_splits_batches(monkeypatch: pytest.MonkeyPatch) -> None:
    batch_sizes: list[int] = []

    class _FakeEncoding:
        def __init__(self, text: str) -> None:
            val = sum(ord(c) for c in text) % 1000
            self.ids = [val, len(text)]
            self.attention_mask = [1, 1]
            self.type_ids = [0, 0]

    class _FakeTokenizer:
        def encode_batch(self, batch: list[str]):
            batch_sizes.append(len(batch))
            return [_FakeEncoding(t) for t in batch]

    class _FakeSession:
        def run(self, _outputs, feed):
            ids = feed["input_ids"]
            out = np.zeros((ids.shape[0], 1, embedder_mod.EMBED_DIMS), dtype=np.float32)
            for i in range(ids.shape[0]):
                out[i, 0, 0] = float(ids[i, 0]) + 1.0
                out[i, 0, 1] = float(ids[i, 1]) + 1.0
            return [out]

    monkeypatch.setattr(
        embedder_mod,
        "_get_local_embedder",
        lambda _m: (_FakeTokenizer(), _FakeSession(), {"input_ids", "attention_mask"}),
    )

    texts = ["long " * 40, "a", "medium text here", "bb", *([f"chunk-{i}" for i in range(18)])]
    vecs = embedder_mod._encode_texts_sync(texts, "BAAI/bge-base-en-v1.5")

    assert len(vecs) == len(texts)
    assert batch_sizes == [8, 8, 6]
    assert vecs[0][1] > vecs[1][1]


# --- Task 4: Fast chunker (byte handoff, bulk UNNEST insert, coalesced DB, deferred describe) ---

from src.kc.modules.graph import extractor as extractor_mod
from src.kc.modules.ingestion.parsers import ingestion as ingestion_mod


async def _async_val(v):
    return v


@pytest.mark.asyncio
async def test_chunker_uses_byte_handoff_bulk_unnest_and_skips_blocking_describe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    executed_sql: list[tuple[str, dict]] = []
    describe_called = False
    download_called = False

    class _FakeRes:
        def __init__(self, row=None):
            self._row = row

        def mappings(self):
            return self

        def first(self):
            return self._row

        def scalar_one_or_none(self):
            return self._row

    class _FakeSess:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def execute(self, stmt, params=None):
            sql = " ".join(str(stmt).split())
            executed_sql.append((sql, dict(params or {}) if isinstance(params, dict) else {}))
            if "SELECT filename" in sql:
                return _FakeRes(
                    {
                        "filename": "notes.md",
                        "mime_type": "text/markdown",
                        "size_bytes": 64,
                        "storage_path": "p1/d-fast.md",
                    }
                )
            return _FakeRes()

        async def commit(self):
            executed_sql.append(("COMMIT", {}))

    async def _fail_download(_path: str) -> bytes:
        nonlocal download_called
        download_called = True
        raise AssertionError("download_file should not be called when upload byte handoff hits")

    async def _fail_describe(*_a, **_kw) -> str:
        nonlocal describe_called
        describe_called = True
        raise AssertionError("describe_document must not block status='ready' when graph_sync is queued")

    async def _fake_parse(data, fn, mt, doc_uuid, storage_path=None, user_uuid=None):
        assert data == b"# Fast Doc\n\nBody text"
        return {
            "page_count": 1,
            "doc_kind": "other",
            "description": "Parsed notes.md (1 pages, 1 chunks)",
            "chunks": [
                {
                    "chunk_id": "c1",
                    "ordinal": 0,
                    "kind": "text",
                    "heading_path": "Fast Doc",
                    "page_start": 1,
                    "page_end": 1,
                    "text": "Body text",
                    "embed_text": "Fast Doc\n\nBody text",
                    "text_hash": "h1",
                    "payload": {"para_start": 1, "para_end": 1},
                }
            ],
        }

    queued_jobs: list[dict] = []

    async def _fake_enqueue(session, **kwargs):
        queued_jobs.append(kwargs)
        return "graph-job-1"

    async def _fake_summary(session, **kwargs):
        return {"job_id": "sum-1", "already_queued": False}

    storage.clear_upload_byte_cache()
    storage.stash_upload_bytes("p1/d-fast.md", b"# Fast Doc\n\nBody text")

    monkeypatch.setattr(ingestion_mod, "SessionLocal", lambda: _FakeSess())
    monkeypatch.setattr(ingestion_mod, "download_file", _fail_download)
    monkeypatch.setattr(ingestion_mod, "parse_and_chunk", _fake_parse)
    monkeypatch.setattr(ingestion_mod, "embed_document", lambda _t: _async_val([0.1] * 768))
    monkeypatch.setattr(ingestion_mod, "describe_document", _fail_describe)
    monkeypatch.setattr(ingestion_mod, "enqueue_job", _fake_enqueue)
    monkeypatch.setattr(ingestion_mod, "enqueue_project_summary_refresh", _fake_summary)
    monkeypatch.setattr(ingestion_mod, "set_job_stage_and_check_cancel", lambda _j, _s: _async_val(False))
    monkeypatch.setattr(ingestion_mod, "trigger_worker_background", lambda: None)

    await ingestion_mod.chunker({"job_id": "j1", "project_uuid": "p1", "user_uuid": "u1", "doc_uuid": "d-fast"})

    assert download_called is False
    assert describe_called is False
    inserts = [(sql, p) for sql, p in executed_sql if "INSERT INTO chunks" in sql]
    assert len(inserts) == 1
    assert "unnest(" in inserts[0][0].lower()
    assert inserts[0][1]["chunk_ids"] == ["c1"]
    assert queued_jobs[0]["job_type"] == "graph_sync"
    assert queued_jobs[0]["payload"]["needs_description"] is True


@pytest.mark.asyncio
async def test_chunker_aborts_when_stage_update_reports_cancel(monkeypatch: pytest.MonkeyPatch) -> None:
    class _FakeRes:
        def __init__(self, row=None):
            self._row = row

        def mappings(self):
            return self

        def first(self):
            return self._row

    class _FakeSess:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def execute(self, stmt, params=None):
            if "SELECT filename" in str(stmt):
                return _FakeRes(
                    {"filename": "a.txt", "mime_type": "text/plain", "size_bytes": 5, "storage_path": "p/a.txt"}
                )
            return _FakeRes()

        async def commit(self):
            pass

    storage.clear_upload_byte_cache()
    storage.stash_upload_bytes("p/a.txt", b"hello")
    monkeypatch.setattr(ingestion_mod, "SessionLocal", lambda: _FakeSess())
    monkeypatch.setattr(ingestion_mod, "set_job_stage_and_check_cancel", lambda _j, _s: _async_val(True))

    with pytest.raises(parse_mod.JobCancelledError):
        await ingestion_mod.chunker({"job_id": "j-cancel", "project_uuid": "p1", "user_uuid": "u1", "doc_uuid": "d1"})


@pytest.mark.asyncio
async def test_graph_sync_job_enriches_description_and_tolerates_describe_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    updated_descriptions: list[str] = []

    class _FakeRes:
        def __init__(self, rows=None):
            self._rows = rows or []

        def mappings(self):
            return self

        def all(self):
            return self._rows

    class _FakeSess:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def execute(self, stmt, params=None):
            sql = " ".join(str(stmt).split())
            if "FROM chunks" in sql:
                return _FakeRes([{"chunk_id": "c1", "heading_path": "H1", "text": "System uses Postgres."}])
            if "UPDATE documents SET description" in sql:
                updated_descriptions.append(params["desc"])
            return _FakeRes()

        async def commit(self):
            pass

    monkeypatch.setattr(extractor_mod, "SessionLocal", lambda: _FakeSess())
    monkeypatch.setattr(
        extractor_mod,
        "extract_and_sync_document_graph",
        lambda **_kw: _async_val({"nodes_processed": 2, "edges_processed": 1, "synced": 1}),
    )
    monkeypatch.setattr(
        extractor_mod,
        "describe_document",
        lambda _fn, _chunks, fallback="": _async_val("Concise architecture summary."),
    )

    res = await extractor_mod.run_document_graph_sync_job(
        {
            "project_uuid": "p1",
            "user_uuid": "u1",
            "doc_uuid": "d1",
            "payload": {"doc_uuid": "d1", "filename": "arch.md", "needs_description": True},
        }
    )
    assert res["nodes_processed"] == 2
    assert updated_descriptions == ["Concise architecture summary."]

    async def _boom(*_a, **_kw):
        raise RuntimeError("openrouter 429")

    monkeypatch.setattr(extractor_mod, "describe_document", _boom)
    res2 = await extractor_mod.run_document_graph_sync_job(
        {
            "project_uuid": "p1",
            "user_uuid": "u1",
            "doc_uuid": "d1",
            "payload": {"doc_uuid": "d1", "filename": "arch.md", "needs_description": True},
        }
    )
    assert res2["nodes_processed"] == 2


# --- Final Review Fix Pass: Important #2 (single trigger + savepoint isolation) ---

from contextlib import asynccontextmanager

from src.kc.modules.chat import project_summary as project_summary_mod


@pytest.mark.asyncio
async def test_chunker_post_ready_single_bg_trigger_and_savepoint_isolation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    committed_statements: list[str] = []
    bg_triggers = 0
    sync_triggers = 0
    inline_graph_called = False

    class _FakeRes:
        def __init__(self, row=None):
            self._row = row

        def mappings(self):
            return self

        def first(self):
            return self._row

        def scalar_one_or_none(self):
            return self._row

    class _FakeTxSess:
        fail_summary = False

        def __init__(self) -> None:
            self.pending: list[str] = []
            self.aborted = False

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        @asynccontextmanager
        async def begin_nested(self):
            snap = list(self.pending)
            try:
                yield self
            except Exception:
                self.pending = snap
                self.aborted = False
                raise

        async def execute(self, stmt, params=None):
            if self.aborted:
                raise RuntimeError("InFailedSQLTransactionError")
            sql = " ".join(str(stmt).split())
            if "SELECT filename" in sql:
                return _FakeRes(
                    {
                        "filename": "spec.md",
                        "mime_type": "text/markdown",
                        "size_bytes": 32,
                        "storage_path": "p1/d-sp.md",
                    }
                )
            if self.fail_summary and "type = 'project_summary'" in sql:
                self.aborted = True
                raise RuntimeError("transient summary DB failure")
            self.pending.append(sql)
            if "INSERT INTO jobs" in sql:
                return _FakeRes("job-new-1")
            return _FakeRes(None)

        async def commit(self):
            if self.aborted:
                raise RuntimeError("PendingRollbackError")
            committed_statements.extend(self.pending)
            self.pending.clear()

    async def _fake_parse(data, fn, mt, doc_uuid, storage_path=None, user_uuid=None):
        return {
            "page_count": 1,
            "doc_kind": "other",
            "description": "Parsed spec.md",
            "chunks": [
                {
                    "chunk_id": "c1",
                    "ordinal": 0,
                    "kind": "text",
                    "heading_path": "H",
                    "page_start": 1,
                    "page_end": 1,
                    "text": "hello",
                    "embed_text": "hello",
                    "text_hash": "h1",
                    "payload": {},
                }
            ],
        }

    async def _fail_sync_trigger():
        nonlocal sync_triggers
        sync_triggers += 1
        raise AssertionError("enqueue_project_summary_refresh must not call blocking trigger_worker() from chunker()")

    def _count_bg_trigger():
        nonlocal bg_triggers
        bg_triggers += 1

    async def _fail_get_summary(*_a, **_kw):
        raise AssertionError("chunker() should not trigger an extra get_project_summary() SELECT")

    monkeypatch.setattr(ingestion_mod, "SessionLocal", lambda: _FakeTxSess())
    monkeypatch.setattr(ingestion_mod, "parse_and_chunk", _fake_parse)
    monkeypatch.setattr(ingestion_mod, "embed_document", lambda _t: _async_val([0.1] * 768))
    monkeypatch.setattr(ingestion_mod, "set_job_stage_and_check_cancel", lambda _j, _s: _async_val(False))
    monkeypatch.setattr(ingestion_mod, "trigger_worker_background", _count_bg_trigger)
    monkeypatch.setattr(project_summary_mod, "trigger_worker", _fail_sync_trigger)
    monkeypatch.setattr(project_summary_mod, "get_project_summary", _fail_get_summary)

    # Case 1: normal path -> zero blocking trigger_worker calls, exactly 1 background trigger, no extra summary SELECT
    storage.clear_upload_byte_cache()
    storage.stash_upload_bytes("p1/d-sp.md", b"# Spec\nhello")
    await ingestion_mod.chunker({"job_id": "j1", "project_uuid": "p1", "user_uuid": "u1", "doc_uuid": "d-sp"})
    assert sync_triggers == 0
    assert bg_triggers == 1

    # Case 2: summary enqueue fails -> savepoint rolls back only summary, graph_sync still commits cleanly
    committed_statements.clear()
    _FakeTxSess.fail_summary = True
    storage.stash_upload_bytes("p1/d-sp.md", b"# Spec\nhello")

    # Ensure inline graph fallback is NOT triggered
    orig_extract = ingestion_mod.extract_and_sync_document_graph

    async def _spy_inline_graph(**kwargs):
        nonlocal inline_graph_called
        inline_graph_called = True
        return await orig_extract(**kwargs)

    # Keep __module__ == "src.kc.modules.graph.extractor" so chunker takes the queued path
    _spy_inline_graph.__module__ = "src.kc.modules.graph.extractor"
    monkeypatch.setattr(ingestion_mod, "extract_and_sync_document_graph", _spy_inline_graph)

    await ingestion_mod.chunker({"job_id": "j2", "project_uuid": "p1", "user_uuid": "u1", "doc_uuid": "d-sp"})
    assert inline_graph_called is False
    assert any("INSERT INTO jobs" in s for s in committed_statements)
