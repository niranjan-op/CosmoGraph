"""Atomic daily usage & quota service, usage event refunds, and SerpApi search limits (D018, D019, D020, T051, T061, T096)."""
from __future__ import annotations

from contextlib import nullcontext
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.kc.core.config import settings
from src.kc.modules.ingestion.parsers.types import MAX_FILE_SIZE
from src.kc.modules.usage.budget import (
    AppShutdownError,
    assert_not_shutdown_sync,
    get_circuit_breaker_status,
    next_utc_midnight_info,
    trip_circuit_breaker,
    usd_to_micros,
    variable_budget_micros,
)

DEFAULT_SEARCH_LIMITS: dict[str, int | None] = {
    "serp_per_hour": None,
    "serp_per_day": None,
    "serp_per_month": None,
}

VALID_USAGE_KINDS = {
    "llm_call",
    "doc_upload",
    "embed_query",
    "web_search",
    "serp_search",
    "upload_bytes",
    "worker_run",
    "worker_seconds",
    "api_request",
    "doc_export",
    "spend_micros",
    "llamaparse_credits",
    "reducto_micros",
}


class QuotaExceededError(Exception):
    """Raised when a user, project, global, or per-run quota cap is exceeded."""

    def __init__(
        self,
        *,
        kind: str,
        scope_type: str,
        scope_id: str,
        limit: int,
        used: int,
        byok_available: bool = False,
        message: str | None = None,
    ) -> None:
        self.kind = kind
        self.scope_type = scope_type
        self.scope_id = scope_id
        self.limit = limit
        self.used = used
        self.byok_available = byok_available
        super().__init__(
            message
            or f"{kind} quota exceeded for {scope_type} ({used}/{limit})."
            + (" You can supply a BYOK API key to continue." if byok_available else "")
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": "QUOTA_EXCEEDED",
            "kind": self.kind,
            "scope": self.scope_type,
            "scope_id": self.scope_id,
            "limit": self.limit,
            "used": self.used,
            "byok_available": self.byok_available,
            "message": str(self),
        }


def _normalize_kind(kind: str) -> str:
    if kind == "upload":
        return "doc_upload"
    if kind not in VALID_USAGE_KINDS:
        raise ValueError(f"Unsupported usage kind: {kind!r}")
    return kind


def validate_search_limits(
    *,
    serp_per_hour: int | None,
    serp_per_day: int | None,
    serp_per_month: int | None,
) -> None:
    """Validate user-configurable SerpApi limits (None means uncapped; D020)."""
    for label, val in (
        ("serp_per_hour", serp_per_hour),
        ("serp_per_day", serp_per_day),
        ("serp_per_month", serp_per_month),
    ):
        if val is None:
            continue
        if not isinstance(val, int) or isinstance(val, bool) or val < 0:
            raise ValueError(f"{label} must be a non-negative integer or null")


async def get_search_limits(session: AsyncSession, user_uuid: str) -> dict[str, int | None]:
    """Return stored SerpApi limits for `user_uuid`, or uncapped defaults if none configured."""
    row = (
        await session.execute(
            text(
                """
                SELECT serp_per_hour, serp_per_day, serp_per_month
                FROM search_limits
                WHERE user_uuid = :u
                """
            ),
            {"u": str(user_uuid)},
        )
    ).mappings().first()
    if row is None:
        return dict(DEFAULT_SEARCH_LIMITS)
    return {
        "serp_per_hour": int(row["serp_per_hour"]) if row["serp_per_hour"] is not None else None,
        "serp_per_day": int(row["serp_per_day"]) if row["serp_per_day"] is not None else None,
        "serp_per_month": int(row["serp_per_month"]) if row["serp_per_month"] is not None else None,
    }


async def upsert_search_limits(
    session: AsyncSession,
    user_uuid: str,
    *,
    serp_per_hour: int | None = None,
    serp_per_day: int | None = None,
    serp_per_month: int | None = None,
) -> dict[str, int | None]:
    """Validate and store per-user SerpApi limits (None means no cap on that window)."""
    validate_search_limits(
        serp_per_hour=serp_per_hour,
        serp_per_day=serp_per_day,
        serp_per_month=serp_per_month,
    )
    await session.execute(
        text(
            """
            INSERT INTO search_limits (user_uuid, serp_per_hour, serp_per_day, serp_per_month, updated_at)
            VALUES (:u, :h, :d, :m, now())
            ON CONFLICT (user_uuid) DO UPDATE
            SET serp_per_hour = EXCLUDED.serp_per_hour,
                serp_per_day = EXCLUDED.serp_per_day,
                serp_per_month = EXCLUDED.serp_per_month,
                updated_at = now()
            """
        ),
        {
            "u": str(user_uuid),
            "h": serp_per_hour,
            "d": serp_per_day,
            "m": serp_per_month,
        },
    )
    return {
        "serp_per_hour": serp_per_hour,
        "serp_per_day": serp_per_day,
        "serp_per_month": serp_per_month,
    }


async def _resolve_default_limits(
    session: AsyncSession,
    *,
    kind: str,
    project_uuid: str | None,
    user_limit: int | None,
    project_limit: int | None,
    global_limit: int | None,
) -> tuple[int | None, int | None, int | None]:
    resolved_user = user_limit
    resolved_project = project_limit
    resolved_global = global_limit

    if kind == "llm_call":
        if resolved_user is None:
            resolved_user = settings.user_daily_llm_calls
        if resolved_global is None:
            resolved_global = settings.global_daily_llm_calls
        if project_uuid is not None and resolved_project is None:
            db_proj_cap = (
                await session.execute(
                    text("SELECT daily_llm_calls FROM projects WHERE project_uuid = :p"),
                    {"p": str(project_uuid)},
                )
            ).scalar_one_or_none()
            resolved_project = (
                int(db_proj_cap)
                if db_proj_cap is not None
                else settings.project_default_daily_llm_calls
            )
    elif kind == "doc_upload":
        if resolved_user is None:
            resolved_user = settings.user_daily_uploads
        if resolved_global is None:
            resolved_global = settings.global_daily_uploads
        if project_uuid is not None and resolved_project is None:
            db_proj_cap = (
                await session.execute(
                    text("SELECT daily_uploads FROM projects WHERE project_uuid = :p"),
                    {"p": str(project_uuid)},
                )
            ).scalar_one_or_none()
            resolved_project = (
                int(db_proj_cap)
                if db_proj_cap is not None
                else settings.project_default_daily_uploads
            )
    elif kind == "web_search":
        if resolved_user is None:
            resolved_user = settings.user_daily_web_searches
        if resolved_global is None:
            resolved_global = settings.global_daily_web_searches
    elif kind == "serp_search":
        if resolved_user is None:
            resolved_user = DEFAULT_SEARCH_LIMITS["serp_per_day"]

    return resolved_user, resolved_project, resolved_global


async def _increment_scope_atomic(
    session: AsyncSession,
    *,
    scope_type: str,
    scope_id: str,
    kind: str,
    amount: int,
    cap: int | None,
) -> int:
    if cap is None:
        new_used = (
            await session.execute(
                text(
                    """
                    INSERT INTO usage (scope_type, scope_id, day, kind, used)
                    VALUES (:st, :sid, (now() AT TIME ZONE 'UTC')::date, :kind, :amt)
                    ON CONFLICT (scope_type, scope_id, day, kind)
                    DO UPDATE SET used = usage.used + :amt
                    RETURNING used
                    """
                ),
                {
                    "st": scope_type,
                    "sid": scope_id,
                    "kind": kind,
                    "amt": amount,
                },
            )
        ).scalar_one_or_none()
        return int(new_used or 0)

    new_used = (
        await session.execute(
            text(
                """
                INSERT INTO usage (scope_type, scope_id, day, kind, used)
                VALUES (:st, :sid, (now() AT TIME ZONE 'UTC')::date, :kind, :amt)
                ON CONFLICT (scope_type, scope_id, day, kind)
                DO UPDATE SET used = usage.used + :amt
                WHERE usage.used + :amt <= :cap
                RETURNING used
                """
            ),
            {
                "st": scope_type,
                "sid": scope_id,
                "kind": kind,
                "amt": amount,
                "cap": cap,
            },
        )
    ).scalar_one_or_none()

    if new_used is None:
        current_used = (
            await session.execute(
                text(
                    """
                    SELECT coalesce(
                        (SELECT used FROM usage
                         WHERE scope_type = :st
                           AND scope_id = :sid
                           AND day = (now() AT TIME ZONE 'UTC')::date
                           AND kind = :kind),
                        0
                    )
                    """
                ),
                {"st": scope_type, "sid": scope_id, "kind": kind},
            )
        ).scalar_one()
        raise QuotaExceededError(
            kind=kind,
            scope_type=scope_type,
            scope_id=scope_id,
            limit=cap,
            used=int(current_used),
            byok_available=kind in ("llm_call", "web_search"),
        )
    return int(new_used)


def _unit_cost_micros_for_kind(norm_kind: str, amount: int) -> int:
    if norm_kind == "llm_call":
        return usd_to_micros(float(settings.llm_min_cost_per_call_usd)) * amount
    if norm_kind == "doc_upload":
        return usd_to_micros(float(settings.cost_per_upload_usd)) * amount
    if norm_kind == "web_search":
        return usd_to_micros(float(settings.cost_per_web_search_usd)) * amount
    return 0


async def check_and_consume_quota(
    session: AsyncSession,
    *,
    user_uuid: str,
    project_uuid: str | None = None,
    kind: str,
    amount: int = 1,
    user_limit: int | None = None,
    project_limit: int | None = None,
    global_limit: int | None = None,
    job_uuid: str | None = None,
    message_uuid: str | None = None,
) -> str:
    """Atomically verify and increment `user` -> `project` -> `global` daily quota counters
    inside a savepoint so failure at any scope rolls back earlier increments cleanly (D018).
    """
    if amount <= 0:
        raise ValueError("amount must be >= 1")
    norm_kind = _normalize_kind(kind)
    assert_not_shutdown_sync()

    cap_user, cap_proj, cap_global = await _resolve_default_limits(
        session,
        kind=norm_kind,
        project_uuid=project_uuid,
        user_limit=user_limit,
        project_limit=project_limit,
        global_limit=global_limit,
    )

    trip_on_global_failure = global_limit is None and settings.enforce_global_daily_limits
    cost_micros = _unit_cost_micros_for_kind(norm_kind, amount) if (cap_global is not None and trip_on_global_failure) else 0

    savepoint = session.begin_nested() if hasattr(session, "begin_nested") else nullcontext()
    async with savepoint:
        if cap_user is not None or norm_kind == "serp_search":
            await _increment_scope_atomic(
                session,
                scope_type="user",
                scope_id=str(user_uuid),
                kind=norm_kind,
                amount=amount,
                cap=cap_user,
            )
        if project_uuid is not None and cap_proj is not None:
            await _increment_scope_atomic(
                session,
                scope_type="project",
                scope_id=str(project_uuid),
                kind=norm_kind,
                amount=amount,
                cap=cap_proj,
            )
        if cap_global is not None:
            try:
                await _increment_scope_atomic(
                    session,
                    scope_type="global",
                    scope_id="global",
                    kind=norm_kind,
                    amount=amount,
                    cap=cap_global,
                )
            except QuotaExceededError as exc:
                if trip_on_global_failure:
                    await trip_circuit_breaker(f"GLOBAL_{norm_kind.upper()}_LIMIT_EXCEEDED", str(exc))
                raise

        if cost_micros > 0:
            try:
                await _increment_scope_atomic(
                    session,
                    scope_type="global",
                    scope_id="global",
                    kind="spend_micros",
                    amount=cost_micros,
                    cap=variable_budget_micros(),
                )
            except QuotaExceededError as exc:
                detail = f"Global daily budget of ${float(settings.global_daily_budget_usd):.2f} reached."
                await trip_circuit_breaker("DAILY_BUDGET_EXCEEDED", detail)
                raise AppShutdownError(reason_code="DAILY_BUDGET_EXCEEDED", reason_detail=detail) from exc

        event_uuid = (
            await session.execute(
                text(
                    """
                    INSERT INTO usage_events (user_uuid, project_uuid, job_uuid, message_uuid, kind, amount)
                    VALUES (:u, :p, :j, :m, :kind, :amt)
                    RETURNING event_uuid
                    """
                ),
                {
                    "u": str(user_uuid),
                    "p": str(project_uuid) if project_uuid is not None else None,
                    "j": str(job_uuid) if job_uuid is not None else None,
                    "m": str(message_uuid) if message_uuid is not None else None,
                    "kind": norm_kind,
                    "amt": amount,
                },
            )
        ).scalar_one()

    return str(event_uuid)


async def refund_usage_event(session: AsyncSession, event_uuid: str) -> bool:
    """Refund a pre-consumed `usage_events` row once (idempotent via `refunded_at IS NULL`, D018)."""
    row = (
        await session.execute(
            text(
                """
                UPDATE usage_events
                SET refunded_at = now()
                WHERE event_uuid = :e AND refunded_at IS NULL
                RETURNING user_uuid, project_uuid, kind, amount, (created_at AT TIME ZONE 'UTC')::date AS day
                """
            ),
            {"e": str(event_uuid)},
        )
    ).mappings().first()
    if row is None:
        return False

    scopes: list[tuple[str, str]] = [
        ("user", str(row["user_uuid"])),
        ("global", "global"),
    ]
    if row["project_uuid"] is not None:
        scopes.append(("project", str(row["project_uuid"])))

    for scope_type, scope_id in scopes:
        await session.execute(
            text(
                """
                UPDATE usage
                SET used = GREATEST(0, used - :amt)
                WHERE scope_type = :st
                  AND scope_id = :sid
                  AND day = :day
                  AND kind = :kind
                """
            ),
            {
                "amt": int(row["amount"]),
                "st": scope_type,
                "sid": scope_id,
                "day": row["day"],
                "kind": row["kind"],
            },
        )
    # Also refund estimated USD spend_micros so refunded failed calls do not prematurely trip the daily budget breaker.
    refund_cost = _unit_cost_micros_for_kind(str(row["kind"]), int(row["amount"]))
    if refund_cost > 0:
        await session.execute(
            text(
                """
                UPDATE usage
                SET used = GREATEST(0, used - :amt)
                WHERE scope_type = :st
                  AND scope_id = :sid
                  AND day = :day
                  AND kind = :kind
                """
            ),
            {
                "amt": int(refund_cost),
                "st": "global",
                "sid": "global",
                "day": row["day"],
                "kind": "spend_micros",
            },
        )
    return True


async def check_serp_window_limits(
    session: AsyncSession,
    *,
    user_uuid: str,
    limits: dict[str, int | None],
) -> None:
    """Enforce optional rolling 1-hour and calendar-month SerpApi caps against `usage_events` (`D020`)."""
    hour_limit = limits.get("serp_per_hour")
    month_limit = limits.get("serp_per_month")
    if hour_limit is None and month_limit is None:
        return

    counts = (
        await session.execute(
            text(
                """
                SELECT
                    coalesce(sum(amount) FILTER (WHERE created_at >= now() - interval '1 hour'), 0) AS used_hour,
                    coalesce(sum(amount) FILTER (WHERE date_trunc('month', created_at AT TIME ZONE 'UTC') = date_trunc('month', now() AT TIME ZONE 'UTC')), 0) AS used_month
                FROM usage_events
                WHERE user_uuid = :u
                  AND kind = 'serp_search'
                  AND refunded_at IS NULL
                """
            ),
            {"u": str(user_uuid)},
        )
    ).mappings().first()
    if counts is None:
        return

    used_hour = int(counts["used_hour"] or 0)
    used_month = int(counts["used_month"] or 0)
    if hour_limit is not None and used_hour >= hour_limit:
        raise QuotaExceededError(
            kind="serp_search",
            scope_type="user_hour",
            scope_id=str(user_uuid),
            limit=hour_limit,
            used=used_hour,
            byok_available=False,
            message=(
                f"SerpApi hourly limit reached ({used_hour}/{hour_limit}). "
                "Raise or clear your limit in Settings → Keys or wait for the hourly window to roll over."
            ),
        )
    if month_limit is not None and used_month >= month_limit:
        raise QuotaExceededError(
            kind="serp_search",
            scope_type="user_month",
            scope_id=str(user_uuid),
            limit=month_limit,
            used=used_month,
            byok_available=False,
            message=(
                f"SerpApi monthly limit reached ({used_month}/{month_limit}). "
                "Update or clear your limit in Settings → Keys."
            ),
        )


async def get_user_usage_summary(session: AsyncSession, user_uuid: str) -> dict[str, Any]:
    """Return today's and cumulative per-user usage breakdown and active limits across all tracked resources."""
    uid = str(user_uuid)
    rows = (
        await session.execute(
            text(
                """
                SELECT kind, used
                FROM usage
                WHERE scope_type = 'user'
                  AND scope_id = :u
                  AND day = (now() AT TIME ZONE 'UTC')::date
                """
            ),
            {"u": uid},
        )
    ).mappings().all()
    used_map = {str(r["kind"]): int(r["used"]) for r in rows}
    limits = await get_search_limits(session, uid)
    global_status = await get_circuit_breaker_status(session=session)
    resets_at, _ = next_utc_midnight_info()

    serp_win = (
        await session.execute(
            text(
                """
                SELECT
                    coalesce(sum(amount) FILTER (WHERE created_at >= now() - interval '1 hour'), 0) AS used_hour,
                    coalesce(sum(amount) FILTER (WHERE date_trunc('month', created_at AT TIME ZONE 'UTC') = date_trunc('month', now() AT TIME ZONE 'UTC')), 0) AS used_month
                FROM usage_events
                WHERE user_uuid = :u
                  AND kind = 'serp_search'
                  AND refunded_at IS NULL
                """
            ),
            {"u": uid},
        )
    ).mappings().first() or {}

    ev_totals = (
        await session.execute(
            text(
                """
                SELECT
                    coalesce(sum(amount) FILTER (WHERE kind = 'llm_call'), 0) AS llm_calls,
                    coalesce(sum(amount) FILTER (WHERE kind = 'doc_upload'), 0) AS doc_uploads,
                    coalesce(sum(amount) FILTER (WHERE kind = 'web_search'), 0) AS web_searches,
                    coalesce(sum(amount) FILTER (WHERE kind = 'serp_search'), 0) AS serp_searches
                FROM usage_events
                WHERE user_uuid = :u
                  AND refunded_at IS NULL
                """
            ),
            {"u": uid},
        )
    ).mappings().first() or {}

    msg_stats = (
        await session.execute(
            text(
                """
                SELECT
                    coalesce(sum(coalesce(m.input_tokens, 0)) FILTER (WHERE (m.created_at AT TIME ZONE 'UTC')::date = (now() AT TIME ZONE 'UTC')::date), 0) AS today_input_tokens,
                    coalesce(sum(coalesce(m.output_tokens, 0)) FILTER (WHERE (m.created_at AT TIME ZONE 'UTC')::date = (now() AT TIME ZONE 'UTC')::date), 0) AS today_output_tokens,
                    coalesce(sum(coalesce(m.input_tokens, 0)), 0) AS total_input_tokens,
                    coalesce(sum(coalesce(m.output_tokens, 0)), 0) AS total_output_tokens,
                    count(*) FILTER (WHERE m.type = 'human' AND (m.created_at AT TIME ZONE 'UTC')::date = (now() AT TIME ZONE 'UTC')::date) AS today_messages_sent,
                    count(*) AS total_messages
                FROM messages m
                JOIN conversations c ON c.convo_uuid = m.convo_uuid
                WHERE c.deleted_at IS NULL
                  AND (m.user_uuid = :u OR (m.type = 'ai' AND c.created_by = :u))
                """
            ),
            {"u": uid},
        )
    ).mappings().first() or {}

    research_stats = (
        await session.execute(
            text(
                """
                SELECT
                    count(*) AS total_runs,
                    count(*) FILTER (WHERE (created_at AT TIME ZONE 'UTC')::date = (now() AT TIME ZONE 'UTC')::date) AS today_runs,
                    count(*) FILTER (WHERE status IN ('drafting', 'awaiting_input', 'running')) AS active_runs,
                    count(*) FILTER (
                        WHERE quota_consumed_at IS NOT NULL
                          AND quota_refunded_at IS NULL
                          AND date_trunc('month', quota_consumed_at AT TIME ZONE 'UTC') = date_trunc('month', now() AT TIME ZONE 'UTC')
                    ) AS monthly_runs
                FROM research_runs
                WHERE user_uuid = :u
                """
            ),
            {"u": uid},
        )
    ).mappings().first() or {}

    doc_stats = (
        await session.execute(
            text(
                """
                SELECT
                    count(*) AS total_docs,
                    coalesce(sum(coalesce(size_bytes, 0)), 0) AS total_bytes,
                    coalesce(sum(coalesce(size_bytes, 0)) FILTER (WHERE (created_at AT TIME ZONE 'UTC')::date = (now() AT TIME ZONE 'UTC')::date), 0) AS today_bytes
                FROM documents
                WHERE uploaded_by = :u
                  AND deleted_at IS NULL
                """
            ),
            {"u": uid},
        )
    ).mappings().first() or {}

    workspace_stats = (
        await session.execute(
            text(
                """
                SELECT
                    (SELECT count(*) FROM artifacts WHERE created_by = :u AND deleted_at IS NULL) AS total_artifacts,
                    (SELECT count(*) FROM artifacts WHERE created_by = :u AND deleted_at IS NULL AND (created_at AT TIME ZONE 'UTC')::date = (now() AT TIME ZONE 'UTC')::date) AS today_artifacts,
                    (SELECT count(*) FROM conversations WHERE created_by = :u AND deleted_at IS NULL) AS total_conversations,
                    (SELECT count(*) FROM conversations WHERE created_by = :u AND deleted_at IS NULL AND (created_at AT TIME ZONE 'UTC')::date = (now() AT TIME ZONE 'UTC')::date) AS today_conversations
                """
            ),
            {"u": uid},
        )
    ).mappings().first() or {}

    llm_used_today = used_map.get("llm_call", 0)
    doc_upload_today = used_map.get("doc_upload", 0)
    web_search_today = used_map.get("web_search", 0)
    serp_search_today = used_map.get("serp_search", 0)

    serp_used_hour = int(serp_win.get("used_hour") or 0)
    serp_used_month = max(int(serp_win.get("used_month") or 0), serp_search_today)

    today_in_tokens = int(msg_stats.get("today_input_tokens") or 0)
    today_out_tokens = int(msg_stats.get("today_output_tokens") or 0)
    today_total_tokens = today_in_tokens + today_out_tokens
    total_in_tokens = int(msg_stats.get("total_input_tokens") or 0)
    total_out_tokens = int(msg_stats.get("total_output_tokens") or 0)
    total_tokens = total_in_tokens + total_out_tokens
    today_messages_sent = int(msg_stats.get("today_messages_sent") or 0)
    total_messages = int(msg_stats.get("total_messages") or 0)

    total_research_runs = int(research_stats.get("total_runs") or 0)
    today_research_runs = int(research_stats.get("today_runs") or 0)
    active_research_runs = int(research_stats.get("active_runs") or 0)

    total_docs = int(doc_stats.get("total_docs") or 0)
    total_storage_bytes = int(doc_stats.get("total_bytes") or 0)
    today_storage_bytes = int(doc_stats.get("today_bytes") or 0)

    total_artifacts = int(workspace_stats.get("total_artifacts") or 0)
    today_artifacts = int(workspace_stats.get("today_artifacts") or 0)
    total_conversations = int(workspace_stats.get("total_conversations") or 0)
    today_conversations = int(workspace_stats.get("today_conversations") or 0)

    total_llm_calls = max(int(ev_totals.get("llm_calls") or 0), llm_used_today)
    total_doc_uploads = max(int(ev_totals.get("doc_uploads") or 0), doc_upload_today, total_docs)
    total_web_searches = max(int(ev_totals.get("web_searches") or 0), web_search_today)
    total_serp_searches = max(int(ev_totals.get("serp_searches") or 0), serp_used_month, serp_search_today)

    resources: list[dict[str, Any]] = [
        {
            "key": "llm_call",
            "label": "AI Model Calls",
            "category": "ai",
            "used": llm_used_today,
            "limit": settings.user_daily_llm_calls,
            "window": "daily",
            "unit": "calls",
            "total_used": total_llm_calls,
        },
        {
            "key": "llm_tokens",
            "label": "AI Tokens Processed",
            "category": "ai",
            "used": today_total_tokens,
            "limit": None,
            "window": "daily",
            "unit": "tokens",
            "input_used": today_in_tokens,
            "output_used": today_out_tokens,
            "total_used": total_tokens,
            "total_input_used": total_in_tokens,
            "total_output_used": total_out_tokens,
        },
        {
            "key": "doc_upload",
            "label": "Document Uploads",
            "category": "storage",
            "used": doc_upload_today,
            "limit": settings.user_daily_uploads,
            "window": "daily",
            "unit": "files",
            "total_used": total_doc_uploads,
        },
        {
            "key": "storage_bytes",
            "label": "Document Storage",
            "category": "storage",
            "used": total_storage_bytes,
            "limit": None,
            "window": "total",
            "unit": "bytes",
            "today_used": today_storage_bytes,
            "max_file_bytes": MAX_FILE_SIZE,
        },
        {
            "key": "web_search",
            "label": "Managed Web Searches",
            "category": "search",
            "used": web_search_today,
            "limit": settings.user_daily_web_searches,
            "window": "daily",
            "unit": "searches",
            "total_used": total_web_searches,
        },
        {
            "key": "serp_search_day",
            "label": "Web Search API (Daily)",
            "category": "search",
            "used": serp_search_today,
            "limit": limits["serp_per_day"],
            "window": "daily",
            "unit": "searches",
            "total_used": total_serp_searches,
        },
        {
            "key": "serp_search_hour",
            "label": "Web Search API (Hourly)",
            "category": "search",
            "used": serp_used_hour,
            "limit": limits["serp_per_hour"],
            "window": "hourly",
            "unit": "searches",
        },
        {
            "key": "serp_search_month",
            "label": "Web Search API (Monthly)",
            "category": "search",
            "used": serp_used_month,
            "limit": limits["serp_per_month"],
            "window": "monthly",
            "unit": "searches",
        },
        {
            "key": "deep_research",
            "label": "Deep Research Runs",
            "category": "research",
            "used": int(research_stats.get("monthly_runs") or 0),
            "limit": settings.research_monthly_runs,
            "window": "monthly",
            "unit": "runs",
            "active_used": active_research_runs,
            "today_used": today_research_runs,
            "total_used": total_research_runs,
        },
        {
            "key": "artifacts",
            "label": "Generated Artifacts",
            "category": "workspace",
            "used": total_artifacts,
            "limit": None,
            "window": "total",
            "unit": "artifacts",
            "today_used": today_artifacts,
        },
        {
            "key": "conversations",
            "label": "Conversations",
            "category": "workspace",
            "used": total_conversations,
            "limit": None,
            "window": "total",
            "unit": "threads",
            "today_used": today_conversations,
        },
        {
            "key": "messages",
            "label": "Conversation Messages",
            "category": "workspace",
            "used": total_messages,
            "limit": None,
            "window": "total",
            "unit": "messages",
            "today_used": today_messages_sent,
            "max_per_conversation": settings.chat_max_messages_per_conversation,
        },
    ]

    return {
        "day": "today_utc",
        "resets_at": resets_at,
        "daily_used": {
            "llm_call": llm_used_today,
            "doc_upload": doc_upload_today,
            "web_search": web_search_today,
            "serp_search": serp_search_today,
            "deep_research_runs": today_research_runs,
            "llm_input_tokens": today_in_tokens,
            "llm_output_tokens": today_out_tokens,
            "llm_total_tokens": today_total_tokens,
            "artifacts_created": today_artifacts,
            "messages_sent": today_messages_sent,
            "upload_bytes": today_storage_bytes,
        },
        "daily_limits": {
            "llm_call": settings.user_daily_llm_calls,
            "doc_upload": settings.user_daily_uploads,
            "web_search": settings.user_daily_web_searches,
            "serp_search": limits["serp_per_day"],
            "active_research_runs": settings.research_max_active_runs_per_user,
            "max_file_size_bytes": MAX_FILE_SIZE,
            "max_messages_per_conversation": settings.chat_max_messages_per_conversation,
            "max_query_chars": settings.chat_max_query_chars,
            "query_rate_per_minute": settings.query_rate_limit_per_minute,
            "global_daily_exports": settings.global_daily_exports,
            "global_daily_upload_mb": settings.global_daily_upload_mb,
        },
        "totals": {
            "llm_calls": total_llm_calls,
            "llm_input_tokens": total_in_tokens,
            "llm_output_tokens": total_out_tokens,
            "llm_total_tokens": total_tokens,
            "web_searches": total_web_searches,
            "serp_searches": total_serp_searches,
            "serp_used_hour": serp_used_hour,
            "serp_used_month": serp_used_month,
            "deep_research_runs": total_research_runs,
            "active_research_runs": active_research_runs,
            "documents_uploaded": total_doc_uploads,
            "storage_bytes": total_storage_bytes,
            "artifacts_created": total_artifacts,
            "conversations": total_conversations,
            "messages": total_messages,
        },
        "resources": resources,
        "search_limits": limits,
        "web_search_status": {
            "vertex_enabled": bool(
                settings.google_genai_use_vertexai
                and (
                    settings.vertex_api_key
                    or settings.google_api_key
                    or settings.gemini_api_key
                    or settings.google_cloud_project
                )
            ),
            "openrouter_enabled": bool(
                settings.openrouter_web_search_enabled
                and (settings.openrouter_api_key or "").strip()
            ),
        },
        "global_budget": global_status.get("budget"),
    }
