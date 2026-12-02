"""Process-wide AsyncPostgresSaver checkpointer pool for LangGraph deep research (spec §7.11)."""
from __future__ import annotations

import asyncio
import re
from typing import Any

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from src.kc.core.config import settings

_DRIVER_SUFFIX_RE = re.compile(r"^(postgres(?:ql)?)\+[a-z0-9_]+://", re.IGNORECASE)

_pool: AsyncConnectionPool[Any] | None = None
_saver: AsyncPostgresSaver | None = None
_setup_done: bool = False
_lock: asyncio.Lock | None = None


def checkpoint_conninfo(database_url: str | None = None) -> str:
    """Normalize SQLAlchemy DATABASE_URL for psycopg (strip `+psycopg`/`+asyncpg`, keep `?host=/cloudsql/...`)."""
    raw = (database_url if database_url is not None else settings.database_url).strip()
    return _DRIVER_SUFFIX_RE.sub(r"\1://", raw, count=1)


def _get_lock() -> asyncio.Lock:
    global _lock
    if _lock is None:
        _lock = asyncio.Lock()
    return _lock


async def get_checkpointer(*, ensure_setup: bool = False) -> AsyncPostgresSaver:
    """Return the process-wide `AsyncPostgresSaver` backed by a lazily-opened `AsyncConnectionPool`."""
    global _pool, _saver, _setup_done
    async with _get_lock():
        if _pool is None or _saver is None:
            max_size = max(1, int(settings.research_checkpoint_pool_size))
            pool: AsyncConnectionPool[Any] = AsyncConnectionPool(
                conninfo=checkpoint_conninfo(),
                min_size=1,
                max_size=max_size,
                kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
                open=False,
            )
            await pool.open()
            _pool = pool
            _saver = AsyncPostgresSaver(pool)
            _setup_done = False
        saver = _saver
        assert saver is not None
        if ensure_setup and not _setup_done:
            await saver.setup()
            _setup_done = True
        return saver


async def setup_checkpointer() -> AsyncPostgresSaver:
    """Open the checkpointer pool and run `await saver.setup()` once at API lifespan / worker start."""
    return await get_checkpointer(ensure_setup=True)


async def close_checkpointer() -> None:
    """Close the process-wide checkpointer pool cleanly on shutdown."""
    global _pool, _saver, _setup_done, _lock
    if _pool is not None:
        await _pool.close()
    _pool = None
    _saver = None
    _setup_done = False
    _lock = None
