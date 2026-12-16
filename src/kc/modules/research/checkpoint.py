"""Process-wide Postgres checkpointer pool for LangGraph deep research (spec §7.11)."""
from __future__ import annotations

import asyncio
import re
from collections.abc import AsyncIterator, Mapping, Sequence
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import (
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
    DeltaChannelHistory,
)
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.checkpoint.postgres.base import BasePostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool, ConnectionPool

from src.kc.core.config import settings

_DRIVER_SUFFIX_RE = re.compile(r"^(postgres(?:ql)?)\+[a-z0-9_]+://", re.IGNORECASE)


class _ThreadedPostgresSaver(PostgresSaver):
    """Async-compatible PostgresSaver backed by a sync psycopg ConnectionPool.

    Psycopg3's async driver cannot run on Windows' ProactorEventLoop (which uvicorn
    uses by default on Windows without `--reload`). Subclassing `PostgresSaver` keeps
    `with_allowlist`, `serde`, `get_next_version`, and SQL migrations identical to
    `AsyncPostgresSaver` while executing pool I/O on worker threads.
    """

    async def asetup(self) -> None:
        await asyncio.to_thread(self.setup)

    async def aget_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        return await asyncio.to_thread(self.get_tuple, config)

    async def alist(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> AsyncIterator[CheckpointTuple]:
        items = await asyncio.to_thread(
            lambda: list(self.list(config, filter=filter, before=before, limit=limit))
        )
        for item in items:
            yield item

    async def aput(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        return await asyncio.to_thread(self.put, config, checkpoint, metadata, new_versions)

    async def aput_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        await asyncio.to_thread(self.put_writes, config, writes, task_id, task_path)

    async def adelete_thread(self, thread_id: str) -> None:
        await asyncio.to_thread(self.delete_thread, thread_id)

    async def aprune(
        self,
        thread_ids: Sequence[str],
        *,
        strategy: str = "keep_latest",
    ) -> None:
        await asyncio.to_thread(self.prune, thread_ids, strategy=strategy)

    async def aget_delta_channel_history(
        self,
        *,
        config: RunnableConfig,
        channels: Sequence[str],
    ) -> Mapping[str, DeltaChannelHistory]:
        return await asyncio.to_thread(
            self.get_delta_channel_history,
            config=config,
            channels=channels,
        )


_pool: AsyncConnectionPool[Any] | ConnectionPool[Any] | None = None
_saver: AsyncPostgresSaver | _ThreadedPostgresSaver | None = None
_setup_done: bool = False
_lock: asyncio.Lock | None = None
_lock_loop: asyncio.AbstractEventLoop | None = None


_NON_LIBPQ_QUERY_PARAMS = frozenset({"pgbouncer", "connection_limit", "pool_timeout"})


def checkpoint_conninfo(database_url: str | None = None) -> str:
    """Normalize SQLAlchemy DATABASE_URL for psycopg (strip `+psycopg`/`+asyncpg` and non-libpq params, keep `?host=/cloudsql/...`)."""
    raw = (database_url if database_url is not None else settings.database_url).strip()
    normalized = _DRIVER_SUFFIX_RE.sub(r"\1://", raw, count=1)
    parts = urlsplit(normalized)
    if not parts.query:
        return normalized
    filtered = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if k.lower() not in _NON_LIBPQ_QUERY_PARAMS
    ]
    return urlunsplit(parts._replace(query=urlencode(filtered, safe="/:")))


def _is_proactor_loop() -> bool:
    proactor_cls = getattr(asyncio, "ProactorEventLoop", None)
    if proactor_cls is None:
        return False
    try:
        return isinstance(asyncio.get_running_loop(), proactor_cls)
    except RuntimeError:
        return False


def _get_lock() -> asyncio.Lock:
    global _lock, _lock_loop
    loop = asyncio.get_running_loop()
    if _lock is None or _lock_loop is not loop:
        _lock = asyncio.Lock()
        _lock_loop = loop
    return _lock


async def _close_pool(pool: AsyncConnectionPool[Any] | ConnectionPool[Any]) -> None:
    if isinstance(pool, ConnectionPool):
        await asyncio.to_thread(pool.close)
    else:
        await pool.close()


async def get_checkpointer(*, ensure_setup: bool = True) -> BasePostgresSaver:
    """Return the process-wide Postgres checkpointer backed by a lazily-opened pool."""
    global _pool, _saver, _setup_done
    async with _get_lock():
        created = False
        if _pool is None or _saver is None:
            max_size = max(1, int(settings.research_checkpoint_pool_size))
            conn_kwargs: dict[str, Any] = {
                "autocommit": True,
                # psycopg3: `None` disables server-side prepared statements (required for Supavisor/PgBouncer
                # transaction poolers on port 6543; `0` would prepare every statement immediately).
                "prepare_threshold": None,
                "row_factory": dict_row,
            }
            if _is_proactor_loop():
                sync_pool: ConnectionPool[Any] = ConnectionPool(
                    conninfo=checkpoint_conninfo(),
                    min_size=1,
                    max_size=max_size,
                    kwargs=conn_kwargs,
                    open=False,
                )
                try:
                    await asyncio.to_thread(sync_pool.open, wait=True)
                except Exception:
                    await asyncio.to_thread(sync_pool.close)
                    raise
                _pool = sync_pool
                _saver = _ThreadedPostgresSaver(sync_pool)
            else:
                async_pool: AsyncConnectionPool[Any] = AsyncConnectionPool(
                    conninfo=checkpoint_conninfo(),
                    min_size=1,
                    max_size=max_size,
                    kwargs=conn_kwargs,
                    open=False,
                )
                try:
                    await async_pool.open(wait=True)
                except Exception:
                    await async_pool.close()
                    raise
                _pool = async_pool
                _saver = AsyncPostgresSaver(async_pool)
            _setup_done = False
            created = True

        saver = _saver
        assert saver is not None
        if ensure_setup and not _setup_done:
            try:
                if isinstance(saver, _ThreadedPostgresSaver):
                    await saver.asetup()
                else:
                    await saver.setup()
            except Exception:
                if created and _pool is not None:
                    pool_to_close = _pool
                    _pool = None
                    _saver = None
                    _setup_done = False
                    await _close_pool(pool_to_close)
                raise
            _setup_done = True
        return saver


async def setup_checkpointer() -> BasePostgresSaver:
    """Open the checkpointer pool and run setup migrations once at API lifespan / worker start."""
    return await get_checkpointer(ensure_setup=True)


async def close_checkpointer() -> None:
    """Close the process-wide checkpointer pool cleanly on shutdown."""
    global _pool, _saver, _setup_done, _lock, _lock_loop
    pool = _pool
    _pool = None
    _saver = None
    _setup_done = False
    _lock = None
    _lock_loop = None
    if pool is not None:
        await _close_pool(pool)
