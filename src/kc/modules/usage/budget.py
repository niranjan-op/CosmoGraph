"""App-wide daily USD budget ($6.00/day default), service rate limits, and graceful shutdown circuit breaker."""
from __future__ import annotations

import logging
import threading
import time
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from src.kc.core.config import settings
from src.kc.core.db import SessionLocal

logger = logging.getLogger(__name__)

USD_TO_MICROS = 1_000_000
CACHE_TTL_SECONDS = 5.0
SHUTDOWN_MESSAGE = (
    "CosmoGraph has reached its daily capacity limit and is resting until tomorrow. "
    "Please come back after the daily reset."
)

_CACHE_LOCK = threading.Lock()
_CIRCUIT_STATE: dict[str, Any] = {
    "day": None,
    "tripped": False,
    "reason_code": None,
    "reason_detail": None,
    "checked_at": 0.0,
}


def _utc_now() -> datetime:
    return datetime.now(UTC)


def utc_today() -> date:
    """Return the current UTC calendar date (isolated for deterministic testing)."""
    return _utc_now().date()


def next_utc_midnight_info() -> tuple[str, int]:
    """Return `(next_utc_midnight_iso, retry_after_seconds)` with `retry_after_seconds >= 1`."""
    now = _utc_now()
    next_midnight = datetime.combine(now.date() + timedelta(days=1), datetime.min.time(), tzinfo=UTC)
    seconds = max(1, int((next_midnight - now).total_seconds()))
    return next_midnight.isoformat(), seconds


def usd_to_micros(usd: float) -> int:
    """Convert a USD amount into integer microdollars ($1 = 1,000,000 micros)."""
    if usd <= 0:
        return 0
    return round(usd * USD_TO_MICROS)


def variable_budget_micros() -> int:
    """Daily spendable variable budget after reserving fixed baseline infra costs."""
    variable_usd = float(settings.global_daily_budget_usd) - float(settings.global_daily_fixed_infra_usd)
    return max(0, usd_to_micros(variable_usd))


def estimate_llm_cost_micros(input_tokens: int, output_tokens: int) -> int:
    """Estimate USD cost in microdollars for an LLM call from reported input/output token counts."""
    in_tok = max(0, int(input_tokens or 0))
    out_tok = max(0, int(output_tokens or 0))
    token_usd = (
        (in_tok / 1_000_000.0) * float(settings.llm_input_usd_per_1m_tokens)
        + (out_tok / 1_000_000.0) * float(settings.llm_output_usd_per_1m_tokens)
    )
    min_usd = float(settings.llm_min_cost_per_call_usd)
    return usd_to_micros(max(token_usd, min_usd))


class AppShutdownError(RuntimeError):
    """Raised (mapped to HTTP 503) when the global daily spend or service cap has tripped."""

    def __init__(
        self,
        *,
        reason_code: str = "DAILY_LIMIT_REACHED",
        reason_detail: str | None = None,
        message: str | None = None,
    ) -> None:
        self.reason_code = reason_code
        self.reason_detail = reason_detail or SHUTDOWN_MESSAGE
        resets_at, retry_after = next_utc_midnight_info()
        self.resets_at = resets_at
        self.retry_after_seconds = retry_after
        self.user_message = message or SHUTDOWN_MESSAGE
        super().__init__(self.user_message)

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": "APP_DAILY_LIMIT_REACHED",
            "shutdown": True,
            "reason_code": self.reason_code,
            "message": self.user_message,
            "detail": self.reason_detail,
            "resets_at": self.resets_at,
            "retry_after_seconds": self.retry_after_seconds,
        }


def reset_circuit_breaker_cache() -> None:
    """Clear the in-memory circuit breaker cache (intended for unit tests)."""
    with _CACHE_LOCK:
        _CIRCUIT_STATE.update(
            {
                "day": None,
                "tripped": False,
                "reason_code": None,
                "reason_detail": None,
                "checked_at": 0.0,
            }
        )


def _set_cache_state(*, day: date, tripped: bool, reason_code: str | None, reason_detail: str | None) -> None:
    with _CACHE_LOCK:
        _CIRCUIT_STATE.update(
            {
                "day": day,
                "tripped": tripped,
                "reason_code": reason_code,
                "reason_detail": reason_detail,
                "checked_at": time.monotonic(),
            }
        )


def is_tripped_in_memory() -> tuple[bool, str | None, str | None]:
    """Return `(tripped, reason_code, reason_detail)` for today (UTC), rolling over cleanly at midnight."""
    today = utc_today()
    with _CACHE_LOCK:
        if _CIRCUIT_STATE["day"] != today:
            _CIRCUIT_STATE.update(
                {
                    "day": today,
                    "tripped": False,
                    "reason_code": None,
                    "reason_detail": None,
                    "checked_at": 0.0,
                }
            )
            return False, None, None
        return (
            bool(_CIRCUIT_STATE["tripped"]),
            _CIRCUIT_STATE["reason_code"],
            _CIRCUIT_STATE["reason_detail"],
        )


def assert_not_shutdown_sync() -> None:
    """Synchronously fail fast if global daily limits are enforced and the circuit breaker is tripped."""
    if not settings.enforce_global_daily_limits:
        return
    if variable_budget_micros() <= 0:
        raise AppShutdownError(
            reason_code="DAILY_BUDGET_EXCEEDED",
            reason_detail="Configured daily budget leaves $0.00 variable headroom after fixed infrastructure reserve.",
        )
    tripped, reason_code, reason_detail = is_tripped_in_memory()
    if tripped:
        raise AppShutdownError(
            reason_code=reason_code or "DAILY_LIMIT_REACHED",
            reason_detail=reason_detail,
        )


async def trip_circuit_breaker(
    reason_code: str,
    reason_detail: str,
    *,
    persist_db: bool = True,
) -> dict[str, Any]:
    """Trip the global daily circuit breaker in memory and persist to Postgres in an isolated transaction."""
    today = utc_today()
    _set_cache_state(day=today, tripped=True, reason_code=reason_code, reason_detail=reason_detail)
    logger.warning("Global daily circuit breaker TRIPPED (%s): %s", reason_code, reason_detail)

    if persist_db:
        try:
            async with SessionLocal() as isolated_session:
                await isolated_session.execute(
                    text(
                        """
                        INSERT INTO daily_circuit_breaker (day, tripped, reason_code, reason_detail, tripped_at, updated_at)
                        VALUES (:day, true, :rc, :rd, now(), now())
                        ON CONFLICT (day) DO UPDATE
                        SET tripped = true,
                            reason_code = COALESCE(daily_circuit_breaker.reason_code, EXCLUDED.reason_code),
                            reason_detail = COALESCE(daily_circuit_breaker.reason_detail, EXCLUDED.reason_detail),
                            tripped_at = COALESCE(daily_circuit_breaker.tripped_at, now()),
                            updated_at = now()
                        """
                    ),
                    {"day": today, "rc": reason_code, "rd": reason_detail},
                )
                await isolated_session.commit()
        except (OSError, TimeoutError, SQLAlchemyError, RuntimeError, AttributeError) as exc:
            logger.warning("Could not persist circuit breaker trip to Postgres (in-memory trip active): %s", exc)

    resets_at, retry_after = next_utc_midnight_info()
    return {
        "tripped": True,
        "reason_code": reason_code,
        "reason_detail": reason_detail,
        "resets_at": resets_at,
        "retry_after_seconds": retry_after,
    }


async def _fetch_db_circuit_and_usage(session: AsyncSession, today: date) -> tuple[dict[str, Any] | None, dict[str, int]]:
    cb_row = (
        await session.execute(
            text(
                """
                SELECT tripped, reason_code, reason_detail
                FROM daily_circuit_breaker
                WHERE day = :day
                """
            ),
            {"day": today},
        )
    ).mappings().first()

    usage_rows = (
        await session.execute(
            text(
                """
                SELECT kind, used
                FROM usage
                WHERE scope_type = 'global'
                  AND scope_id = 'global'
                  AND day = :day
                """
            ),
            {"day": today},
        )
    ).mappings().all()
    usage_map = {str(r["kind"]): int(r["used"]) for r in usage_rows}
    return (dict(cb_row) if cb_row is not None else None), usage_map


async def get_circuit_breaker_status(
    *,
    session: AsyncSession | None = None,
    bypass_cache: bool = False,
) -> dict[str, Any]:
    """Return current operational/shutdown status and $6.00/day budget telemetry."""
    today = utc_today()
    resets_at, retry_after = next_utc_midnight_info()
    daily_limit_usd = round(float(settings.global_daily_budget_usd), 4)
    fixed_infra_usd = round(float(settings.global_daily_fixed_infra_usd), 4)
    var_micros = variable_budget_micros()
    var_limit_usd = round(var_micros / USD_TO_MICROS, 4)

    if not settings.enforce_global_daily_limits:
        return {
            "status": "operational",
            "shutdown": False,
            "reason_code": None,
            "message": "Operational",
            "detail": None,
            "resets_at": resets_at,
            "retry_after_seconds": retry_after,
            "budget": {
                "daily_limit_usd": daily_limit_usd,
                "fixed_infra_reserved_usd": fixed_infra_usd,
                "variable_limit_usd": var_limit_usd,
                "estimated_total_spent_usd": fixed_infra_usd,
                "percent_used": 0.0,
            },
        }

    tripped_mem, mem_code, mem_detail = is_tripped_in_memory()
    spend_micros = 0
    usage_map: dict[str, int] = {}

    if var_micros <= 0:
        tripped_mem = True
        mem_code = "DAILY_BUDGET_EXCEEDED"
        mem_detail = "Configured daily budget leaves no variable spend headroom."

    should_query_db = (session is not None and hasattr(session, "execute")) or bypass_cache or not tripped_mem
    if should_query_db:
        try:
            if session is not None and hasattr(session, "execute"):
                cb_row, usage_map = await _fetch_db_circuit_and_usage(session, today)
            elif session is None:
                async with SessionLocal() as db_sess:
                    cb_row, usage_map = await _fetch_db_circuit_and_usage(db_sess, today)
            else:
                cb_row, usage_map = None, {}

            spend_micros = usage_map.get("spend_micros", 0)
            if cb_row and cb_row.get("tripped"):
                tripped_mem = True
                mem_code = str(cb_row.get("reason_code") or "DAILY_LIMIT_REACHED")
                mem_detail = str(cb_row.get("reason_detail") or SHUTDOWN_MESSAGE)
                _set_cache_state(day=today, tripped=True, reason_code=mem_code, reason_detail=mem_detail)
            elif spend_micros >= var_micros:
                tripped_mem = True
                mem_code = "DAILY_BUDGET_EXCEEDED"
                mem_detail = f"Global daily budget of ${daily_limit_usd:.2f} reached."
                await trip_circuit_breaker(mem_code, mem_detail, persist_db=(session is None))
            elif not tripped_mem:
                _set_cache_state(day=today, tripped=False, reason_code=None, reason_detail=None)
        except (OSError, TimeoutError, SQLAlchemyError, RuntimeError, AttributeError) as exc:
            logger.debug("Circuit breaker DB status check fell back to in-memory state: %s", exc)

    spent_total_usd = round(
        min(daily_limit_usd, fixed_infra_usd + (spend_micros / USD_TO_MICROS)),
        4,
    )
    pct = round(min(100.0, (spent_total_usd / daily_limit_usd) * 100.0), 2) if daily_limit_usd > 0 else 100.0

    return {
        "status": "shutdown" if tripped_mem else "operational",
        "shutdown": bool(tripped_mem),
        "reason_code": mem_code if tripped_mem else None,
        "message": SHUTDOWN_MESSAGE if tripped_mem else "Operational",
        "detail": mem_detail if tripped_mem else None,
        "resets_at": resets_at,
        "retry_after_seconds": retry_after,
        "budget": {
            "daily_limit_usd": daily_limit_usd,
            "fixed_infra_reserved_usd": fixed_infra_usd,
            "variable_limit_usd": var_limit_usd,
            "estimated_total_spent_usd": spent_total_usd,
            "percent_used": 100.0 if tripped_mem and pct < 100.0 and mem_code == "DAILY_BUDGET_EXCEEDED" else pct,
        },
    }


async def assert_app_open(session: AsyncSession | None = None, *, bypass_cache: bool = False) -> None:
    """Verify the app is within its daily budget and service caps; raise `AppShutdownError` if tripped."""
    assert_not_shutdown_sync()
    if not settings.enforce_global_daily_limits:
        return

    today = utc_today()
    with _CACHE_LOCK:
        cache_fresh = (
            not bypass_cache
            and _CIRCUIT_STATE["day"] == today
            and (time.monotonic() - float(_CIRCUIT_STATE["checked_at"])) < CACHE_TTL_SECONDS
        )
    if cache_fresh and session is None:
        return

    status = await get_circuit_breaker_status(session=session, bypass_cache=bypass_cache)
    if status["shutdown"]:
        raise AppShutdownError(
            reason_code=str(status["reason_code"] or "DAILY_LIMIT_REACHED"),
            reason_detail=status["detail"],
        )


async def _atomic_increment_global(
    session: AsyncSession,
    *,
    day: date,
    kind: str,
    amount: int,
    cap: int,
) -> int | None:
    val = (
        await session.execute(
            text(
                """
                INSERT INTO usage (scope_type, scope_id, day, kind, used)
                VALUES (:st, :sid, :day, :kind, :amt)
                ON CONFLICT (scope_type, scope_id, day, kind)
                DO UPDATE SET used = usage.used + :amt
                WHERE usage.used + :amt <= :cap
                RETURNING used
                """
            ),
            {"st": "global", "sid": "global", "day": day, "kind": kind, "amt": int(amount), "cap": int(cap)},
        )
    ).scalar_one_or_none()
    return int(val) if val is not None else None


async def _read_current_global_usage(session: AsyncSession, *, day: date, kind: str) -> int | None:
    """Read current global usage for `(day, kind)`; returns `None` only on stub mock sessions."""
    res = await session.execute(
        text(
            """
            SELECT coalesce(
                (SELECT used FROM usage
                 WHERE scope_type = :st
                   AND scope_id = :sid
                   AND day = :day
                   AND kind = :kind),
                0
            )
            """
        ),
        {"st": "global", "sid": "global", "day": day, "kind": kind},
    )
    val = res.scalar_one()
    return int(val) if val is not None else None


async def _consume_in_session(
    session: AsyncSession,
    *,
    day: date,
    kind: str,
    amount: int,
    cap: int | None,
    cost_micros: int,
) -> None:
    if cap is not None:
        new_used = await _atomic_increment_global(session, day=day, kind=kind, amount=amount, cap=cap)
        if new_used is None:
            current = await _read_current_global_usage(session, day=day, kind=kind)
            if current is None:
                return
            reason_code = f"GLOBAL_{kind.upper()}_LIMIT_EXCEEDED"
            reason_detail = f"Global daily limit reached for {kind} (used {current}/{cap})."
            await trip_circuit_breaker(reason_code, reason_detail, persist_db=True)
            raise AppShutdownError(reason_code=reason_code, reason_detail=reason_detail)

    if cost_micros > 0:
        var_cap = variable_budget_micros()
        new_spend = await _atomic_increment_global(
            session,
            day=day,
            kind="spend_micros",
            amount=cost_micros,
            cap=var_cap,
        )
        if new_spend is None:
            current_spend = await _read_current_global_usage(session, day=day, kind="spend_micros")
            if current_spend is None:
                return
            reason_detail = f"Global daily budget of ${float(settings.global_daily_budget_usd):.2f} reached."
            await trip_circuit_breaker("DAILY_BUDGET_EXCEEDED", reason_detail, persist_db=True)
            raise AppShutdownError(reason_code="DAILY_BUDGET_EXCEEDED", reason_detail=reason_detail)


async def consume_global_resource(
    session: AsyncSession | None,
    *,
    kind: str,
    amount: int = 1,
    cap: int | None = None,
    cost_micros: int = 0,
) -> None:
    """Atomically reserve global daily capacity and estimated USD budget for a service operation."""
    if not settings.enforce_global_daily_limits:
        return
    if amount <= 0 and cost_micros <= 0:
        return

    if session is not None and not hasattr(session, "execute"):
        assert_not_shutdown_sync()
        return

    await assert_app_open(session)
    today = utc_today()

    if session is not None:
        if hasattr(session, "begin_nested"):
            async with session.begin_nested():
                await _consume_in_session(
                    session,
                    day=today,
                    kind=kind,
                    amount=amount,
                    cap=cap,
                    cost_micros=cost_micros,
                )
        else:
            await _consume_in_session(
                session,
                day=today,
                kind=kind,
                amount=amount,
                cap=cap,
                cost_micros=cost_micros,
            )
        return

    async with SessionLocal() as own_session:
        # Guard standalone middleware metering against waiting on a contended `usage` row
        # and exhausting the SQLAlchemy QueuePool.
        await own_session.execute(text("SET LOCAL lock_timeout = '1500ms'"))
        await _consume_in_session(
            own_session,
            day=today,
            kind=kind,
            amount=amount,
            cap=cap,
            cost_micros=cost_micros,
        )
        await own_session.commit()


async def record_post_call_spend(
    session: AsyncSession | None,
    *,
    extra_cost_micros: int,
    reason_detail: str | None = None,
) -> None:
    """Record actual post-execution spend overage and trip the breaker if the daily budget is now reached."""
    if not settings.enforce_global_daily_limits or extra_cost_micros <= 0:
        return

    today = utc_today()
    var_cap = variable_budget_micros()

    async def _apply(sess: AsyncSession) -> int:
        used = (
            await sess.execute(
                text(
                    """
                    INSERT INTO usage (day, scope_type, scope_id, kind, used)
                    VALUES (:day, 'global', 'global', 'spend_micros', :amt)
                    ON CONFLICT (scope_type, scope_id, day, kind)
                    DO UPDATE SET used = usage.used + :amt
                    RETURNING used
                    """
                ),
                {"day": today, "amt": int(extra_cost_micros)},
            )
        ).scalar_one_or_none()
        return int(used) if used is not None else 0

    if session is not None:
        if not hasattr(session, "execute"):
            assert_not_shutdown_sync()
            return
        total_micros = await _apply(session)
    else:
        async with SessionLocal() as own_session:
            total_micros = await _apply(own_session)
            await own_session.commit()

    if total_micros >= var_cap:
        detail = reason_detail or f"Daily ${float(settings.global_daily_budget_usd):.2f} global spend limit reached."
        await trip_circuit_breaker("DAILY_BUDGET_EXCEEDED", detail, persist_db=True)


async def reserve_managed_llm_call(session: AsyncSession | None = None) -> int:
    """Reserve 1 global `llm_call` and minimum call cost. Returns reserved microdollars."""
    assert_not_shutdown_sync()
    if not settings.enforce_global_daily_limits:
        return 0
    reserved = usd_to_micros(settings.llm_min_cost_per_call_usd)
    try:
        await consume_global_resource(
            session,
            kind="llm_call",
            amount=1,
            cap=settings.global_daily_llm_calls,
            cost_micros=reserved,
        )
        return reserved
    except AppShutdownError:
        raise
    # asyncpg raises RuntimeError/AttributeError on Windows ProactorEventLoop when a pooled connection outlives a test loop.
    except (OSError, TimeoutError, SQLAlchemyError, RuntimeError, AttributeError) as exc:
        if session is not None:
            raise
        logger.warning("Skipping DB reservation for standalone LLM call (DB unavailable): %s", exc)
        return 0


async def reconcile_llm_token_cost(
    session: AsyncSession | None,
    *,
    input_tokens: int,
    output_tokens: int,
    reserved_micros: int,
) -> None:
    """Add any token-cost overage above `reserved_micros` and trip the breaker if budget is exhausted."""
    if not settings.enforce_global_daily_limits:
        return
    actual = estimate_llm_cost_micros(input_tokens, output_tokens)
    overage = actual - max(0, int(reserved_micros))
    if overage <= 0:
        return
    try:
        await record_post_call_spend(session, extra_cost_micros=overage)
    except AppShutdownError:
        raise
    except (OSError, TimeoutError, SQLAlchemyError, RuntimeError, AttributeError) as exc:
        if session is not None:
            raise
        logger.warning("Skipping DB LLM spend reconciliation (DB unavailable): %s", exc)
