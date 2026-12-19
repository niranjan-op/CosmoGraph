"""Regression tests for Cloud Run port-8080 startup and Supabase DATABASE_URL handling."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from src.kc.core.config import Settings
from src.kc.core.db import build_asyncpg_engine_args
from src.kc.modules.research.checkpoint import checkpoint_conninfo


def test_settings_accepts_s3_access_key_id_aliases(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("S3_ACCESS_KEY", raising=False)
    monkeypatch.delenv("S3_SECRET_KEY", raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@127.0.0.1:5433/appdb")
    monkeypatch.setenv("FIREBASE_PROJECT_ID", "demo-proj")
    monkeypatch.setenv("S3_ENDPOINT", "https://example.storage.supabase.co/storage/v1/s3")
    monkeypatch.setenv("S3_BUCKET", "CosmoGraph")
    monkeypatch.setenv("S3_ACCESS_KEY_ID", "test-access-key-id-32chars")
    monkeypatch.setenv("S3_SECRET_ACCESS_KEY", "test-secret-access-key-64chars")

    cfg = Settings(_env_file=None)  # pyright: ignore[reportCallIssue]
    assert cfg.s3_access_key == "test-access-key-id-32chars"
    assert cfg.s3_secret_key == "test-secret-access-key-64chars"
    assert cfg.s3_bucket == "CosmoGraph"


def test_checkpoint_conninfo_strips_pgbouncer_and_preserves_cloudsql_socket() -> None:
    assert (
        checkpoint_conninfo(
            "postgresql+psycopg://postgres.ref:pw@aws-0-ap-south-1.pooler.supabase.com:6543/postgres?pgbouncer=true&sslmode=require"
        )
        == "postgresql://postgres.ref:pw@aws-0-ap-south-1.pooler.supabase.com:6543/postgres?sslmode=require"
    )
    assert (
        checkpoint_conninfo(
            "postgresql+psycopg://kc_app:secret@/appdb?host=/cloudsql/proj:us-central1:kc-pg"
        )
        == "postgresql://kc_app:secret@/appdb?host=/cloudsql/proj:us-central1:kc-pg"
    )


def test_build_asyncpg_engine_args_supabase_session_pooler() -> None:
    url, connect_args = build_asyncpg_engine_args(
        "postgresql://postgres.projref:p%40ss@aws-0-ap-south-1.pooler.supabase.com:5432/postgres?sslmode=require"
    )
    assert url.drivername == "postgresql+asyncpg"
    assert url.host == "aws-0-ap-south-1.pooler.supabase.com"
    assert url.port == 5432
    assert "sslmode" not in url.query
    assert connect_args == {"ssl": "require", "statement_cache_size": 0}


def test_build_asyncpg_engine_args_supabase_transaction_pooler_postgres_scheme() -> None:
    url, connect_args = build_asyncpg_engine_args(
        "postgres://postgres.projref:pw@aws-0-us-east-1.pooler.supabase.com:6543/postgres?sslmode=verify-full&pgbouncer=true"
    )
    assert url.drivername == "postgresql+asyncpg"
    assert "sslmode" not in url.query
    assert "pgbouncer" not in url.query
    assert connect_args == {"ssl": "verify-full", "statement_cache_size": 0}


def test_build_asyncpg_engine_args_cloudsql_socket_preserved() -> None:
    url, connect_args = build_asyncpg_engine_args(
        "postgresql+psycopg://kc_app:secret@/appdb?host=/cloudsql/proj:us-central1:kc-pg"
    )
    assert url.drivername == "postgresql+asyncpg"
    assert url.query["host"] == "/cloudsql/proj:us-central1:kc-pg"
    assert connect_args == {}


def test_build_asyncpg_engine_args_local_ssl_disable() -> None:
    url, connect_args = build_asyncpg_engine_args(
        "postgresql+psycopg://kc_app:secret@127.0.0.1:5433/appdb?sslmode=disable"
    )
    assert url.drivername == "postgresql+asyncpg"
    assert "sslmode" not in url.query
    assert connect_args == {"ssl": False}


@pytest.mark.asyncio
async def test_lifespan_starts_without_connecting_to_postgres(monkeypatch: pytest.MonkeyPatch) -> None:
    """FastAPI lifespan must not block port binding on Postgres checkpointer setup."""
    import main
    from src.kc.modules.research import checkpoint as cp_mod

    def _boom(*_args, **_kwargs):
        raise AssertionError("lifespan must not open Postgres checkpointer eagerly during startup")

    monkeypatch.setattr(cp_mod, "get_checkpointer", _boom)
    monkeypatch.setattr(cp_mod, "setup_checkpointer", _boom)
    monkeypatch.setattr(main.settings, "run_local_workers", False)

    async def _noop() -> None:
        return None

    monkeypatch.setattr(main, "engine", SimpleNamespace(dispose=_noop))

    async with main.lifespan(main.app):
        pass


@pytest.mark.asyncio
async def test_get_current_user_relinks_verified_email_on_users_email_key_conflict(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verified sign-in under a new Firebase UID must relink the existing email row instead of 500ing."""
    from fastapi import HTTPException
    from fastapi.security import HTTPAuthorizationCredentials
    from sqlalchemy.exc import IntegrityError

    from src.kc.core import auth as auth_mod

    monkeypatch.setattr(
        auth_mod.auth,
        "verify_id_token",
        lambda _tok: {
            "uid": "new-firebase-uid",
            "email": "user@example.com",
            "name": "Example User",
            "email_verified": True,
        },
    )

    class _FakeMappings:
        def __init__(self, row: dict | None) -> None:
            self._row = row

        def one(self) -> dict:
            assert self._row is not None
            return self._row

        def one_or_none(self) -> dict | None:
            return self._row

    class _FakeResult:
        def __init__(self, row: dict | None) -> None:
            self._row = row

        def mappings(self) -> _FakeMappings:
            return _FakeMappings(self._row)

    class _FakeSession:
        def __init__(self, relink_row: dict | None) -> None:
            self.calls = 0
            self.rolled_back = False
            self.committed = False
            self.relink_row = relink_row
            self.relink_params: dict | None = None

        async def execute(self, _stmt, params: dict):
            self.calls += 1
            if self.calls == 1:
                raise IntegrityError("INSERT INTO users", params, Exception('duplicate key value violates unique constraint "users_email_key"'))
            self.relink_params = params
            return _FakeResult(self.relink_row)

        async def rollback(self) -> None:
            self.rolled_back = True

        async def commit(self) -> None:
            self.committed = True

    creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials="firebase-jwt")
    existing = {"user_uuid": "u-123", "email": "user@example.com", "display_name": "Example User", "deleted_at": None}
    sess = _FakeSession(relink_row=existing)
    row = await auth_mod.get_current_user(creds=creds, session=sess)
    assert row["user_uuid"] == "u-123"
    assert sess.rolled_back is True
    assert sess.committed is True
    assert sess.relink_params is not None and sess.relink_params["can_relink"] is True

    # Unverified token when existing row is not a dev_ user -> 409 Conflict instead of 500
    monkeypatch.setattr(
        auth_mod.auth,
        "verify_id_token",
        lambda _tok: {
            "uid": "other-uid",
            "email": "user@example.com",
            "name": "Other",
            "email_verified": False,
        },
    )
    sess2 = _FakeSession(relink_row=None)
    with pytest.raises(HTTPException) as exc_info:
        await auth_mod.get_current_user(creds=creds, session=sess2)
    assert exc_info.value.status_code == 409

    # Explicit local dev-token mode allows dev: tokens to relink existing local email rows
    monkeypatch.setattr(auth_mod.settings, "allow_dev_auth_tokens", True)
    dev_creds = HTTPAuthorizationCredentials(
        scheme="Bearer",
        credentials="dev:dev_user_1:user@example.com:Example User",
    )
    sess3 = _FakeSession(relink_row=existing)
    row3 = await auth_mod.get_current_user(creds=dev_creds, session=sess3)
    assert row3["user_uuid"] == "u-123"
    assert sess3.relink_params is not None and sess3.relink_params["can_relink"] is True


@pytest.mark.asyncio
async def test_lifespan_spawns_ingest_workers_when_run_ingest_workers_in_api_enabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import main
    from src.kc.worker import runner as runner_mod

    started: list[tuple[str, tuple[str, ...] | None, bool]] = []

    async def _fake_run_worker(
        worker_id,
        exit_when_empty=False,
        stop=None,
        *,
        job_types=None,
        wakeup_event=None,
        warm_embedder_on_start=False,
    ):
        started.append((worker_id, job_types, warm_embedder_on_start))
        await asyncio.sleep(10)

    async def _noop() -> None:
        return None

    monkeypatch.setattr(main.settings, "run_local_workers", False)
    monkeypatch.setattr(main.settings, "run_ingest_workers_in_api", True)
    monkeypatch.setattr(main.settings, "ingest_worker_concurrency", 2)
    monkeypatch.setattr(runner_mod, "run_worker", _fake_run_worker)
    monkeypatch.setattr(main, "engine", SimpleNamespace(dispose=_noop))

    async with main.lifespan(main.app):
        await asyncio.sleep(0.02)
        assert len(started) == 2
        assert all(jt == ("ingest",) and warm for _, jt, warm in started)

