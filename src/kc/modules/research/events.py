"""Append-only research run event log (drives the progress stream)."""
from __future__ import annotations

import json
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.kc.core.db import SessionLocal
from src.kc.core.llm import scrub_secrets


def _scrub(value: Any) -> Any:
    if isinstance(value, str):
        return scrub_secrets(value)
    if isinstance(value, dict):
        return {k: _scrub(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_scrub(v) for v in value]
    return value


async def emit(
    run_uuid: str,
    kind: str,
    payload: dict[str, Any],
    *,
    session: AsyncSession | None = None,
) -> None:
    """Insert one event.

    When `session` is provided, executes inside the caller's open transaction without
    committing (avoiding Postgres FK self-deadlocks when the caller holds a lock on
    `research_runs`). Otherwise opens its own short session and commits immediately.
    """
    body = json.dumps(_scrub(payload), default=str)
    stmt = text(
        "INSERT INTO research_events (run_uuid, kind, payload) "
        "VALUES (CAST(:run AS uuid), :kind, CAST(:payload AS jsonb))"
    )
    params = {"run": run_uuid, "kind": scrub_secrets(kind), "payload": body}
    if session is not None:
        await session.execute(stmt, params)
        return
    async with SessionLocal() as own_session:
        await own_session.execute(stmt, params)
        await own_session.commit()


async def read_events(session, *, run_uuid: str, after_id: int, limit: int = 200) -> list[dict]:
    rows = await session.execute(
        text(
            "SELECT event_id, created_at, kind, payload FROM research_events "
            "WHERE run_uuid = CAST(:run AS uuid) AND event_id > :after "
            "ORDER BY event_id LIMIT :limit"
        ),
        {"run": run_uuid, "after": after_id, "limit": limit},
    )
    return [dict(r) for r in rows.mappings()]
