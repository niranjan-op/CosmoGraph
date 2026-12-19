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
        return None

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
