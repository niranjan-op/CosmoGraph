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
