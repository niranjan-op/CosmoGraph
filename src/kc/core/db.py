from typing import Any

from sqlalchemy.engine import URL, make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from src.kc.core.config import settings

_VALID_ASYNCPG_SSL_MODES = frozenset({"disable", "allow", "prefer", "require", "verify-ca", "verify-full"})


def build_asyncpg_engine_args(database_url: str) -> tuple[URL, dict[str, Any]]:
    """Normalize DATABASE_URL for SQLAlchemy+asyncpg (local, Cloud SQL sockets, and Supabase poolers)."""
    raw = database_url.strip()
    if raw.startswith("postgres://"):
        raw = "postgresql://" + raw[len("postgres://") :]

    url = make_url(raw)
    if url.drivername in ("postgresql", "postgresql+psycopg", "postgresql+psycopg2"):
        url = url.set(drivername="postgresql+asyncpg")

    query = dict(url.query)
    connect_args: dict[str, Any] = {}

    # asyncpg rejects psycopg's `sslmode` query parameter; translate it to `connect_args["ssl"]`.
    sslmode = query.pop("sslmode", None)
    if isinstance(sslmode, tuple):
        sslmode = sslmode[-1] if sslmode else None
    if isinstance(sslmode, str):
        cleaned_mode = sslmode.strip().lower()
        if cleaned_mode in _VALID_ASYNCPG_SSL_MODES:
            connect_args["ssl"] = False if cleaned_mode == "disable" else cleaned_mode

    # Supabase/PgBouncer poolers (Supavisor) can recycle backend connections; disable asyncpg's
    # prepared-statement cache so transaction/session pooler URLs never hit DuplicatePreparedStatementError.
    pgbouncer = query.pop("pgbouncer", None)
    query.pop("connection_limit", None)
    query.pop("pool_timeout", None)
    host = (url.host or "").lower()
    is_pooler = bool(pgbouncer) or host.endswith(".pooler.supabase.com") or url.port == 6543
    if is_pooler:
        connect_args["statement_cache_size"] = 0

    url = url.set(query=query)
    return url, connect_args


# Alembic uses the sync psycopg URL; the app uses asyncpg (psycopg async breaks on Windows' default event loop).
_async_url, _connect_args = build_asyncpg_engine_args(settings.database_url)
engine = create_async_engine(
    _async_url,
    connect_args=_connect_args,
    pool_pre_ping=settings.db_pool_pre_ping,
    pool_recycle=300,
    pool_size=settings.db_pool_size,
    max_overflow=settings.db_max_overflow,
)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)


async def get_session():
    async with SessionLocal() as session:
        yield session
