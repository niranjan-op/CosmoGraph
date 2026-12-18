"""Atomic global + per-user quota tracking for managed cloud PDF parsers (LlamaParse, Reducto).

- LlamaParse (`llamaparse_credits`): monthly UTC window (resets on the 1st of every UTC month).
  Defaults: 10,000 credits/month global, 400 credits/month per user.
- Reducto (`reducto_micros`): fixed-pool grant tracked under sentinel date `1970-01-01`.
  Defaults: $150.00 global pool, $6.00 per user.

Reservations are atomic across user + global scopes inside a single transaction/savepoint so
concurrency never over-spends either cap, and failed external API calls refund cleanly.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any, Literal

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from src.kc.core.config import settings
from src.kc.core.db import SessionLocal
from src.kc.modules.usage.budget import USD_TO_MICROS, usd_to_micros

logger = logging.getLogger(__name__)

ParserProvider = Literal["llamaparse", "reducto"]

# Fixed sentinel `day` value in `usage` for non-resetting grant pools (Reducto $150 signup credit).
LIFETIME_POOL_DAY = date(1970, 1, 1)

LLAMAPARSE_CREDITS_PER_PAGE: dict[str, int] = {
    "fast": 1,
    "cost_effective": 3,
    "agentic": 10,
    "agentic_plus": 25,
}

REDUCTO_USD_PER_PAGE: dict[str, float] = {
    "r-1": 0.01,
    "r-1-mini": 0.001,
}


@dataclass
class ParserQuotaReservation:
    provider: ParserProvider
    kind: str
    window_day: date
    user_uuid: str | None
    amount: int
    refunded: bool = False


def utc_month_start() -> date:
    """Return the first day of the current UTC calendar month (isolated for deterministic testing)."""
    now = datetime.now(UTC)
    return date(now.year, now.month, 1)


def llamaparse_credits_for_pages(page_count: int, tier: str | None = None) -> int:
    pages = max(1, int(page_count))
    resolved_tier = (tier or settings.llamaparse_tier or "cost_effective").strip().lower()
    per_page = LLAMAPARSE_CREDITS_PER_PAGE.get(resolved_tier, 3)
    return pages * per_page


def reducto_micros_for_pages(page_count: int, model: str | None = None) -> int:
    pages = max(1, int(page_count))
    resolved_model = (model or settings.reducto_model or "r-1").strip().lower()
    usd_per_page = REDUCTO_USD_PER_PAGE.get(resolved_model, 0.01)
    return usd_to_micros(pages * usd_per_page)


def _provider_policy(provider: ParserProvider) -> tuple[str, date, int, int]:
    """Return `(usage_kind, window_day, global_cap, user_cap)` for `provider`."""
    if provider == "llamaparse":
        return (
            "llamaparse_credits",
            utc_month_start(),
            max(0, int(settings.llamaparse_global_monthly_credits)),
            max(0, int(settings.llamaparse_user_monthly_credits)),
        )
    if provider == "reducto":
        return (
            "reducto_micros",
            LIFETIME_POOL_DAY,
            usd_to_micros(float(settings.reducto_global_budget_usd)),
            usd_to_micros(float(settings.reducto_user_budget_usd)),
        )
    raise ValueError(f"Unknown parser provider: {provider!r}")


async def _atomic_increment_bucket(
    session: AsyncSession,
    *,
    scope_type: str,
    scope_id: str,
    window_day: date,
    kind: str,
    amount: int,
    cap: int,
) -> int | None:
    """Atomically add `amount` to `(scope_type, scope_id, window_day, kind)` iff result <= `cap`."""
    if cap <= 0 or amount > cap:
        return None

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
            {
                "st": scope_type,
                "sid": scope_id,
                "day": window_day,
                "kind": kind,
                "amt": int(amount),
                "cap": int(cap),
            },
        )
    ).scalar_one_or_none()
    return int(val) if val is not None else None


async def _reserve_in_session(
    session: AsyncSession,
    *,
    provider: ParserProvider,
    kind: str,
    window_day: date,
    user_uuid: str | None,
    amount: int,
    global_cap: int,
    user_cap: int,
) -> ParserQuotaReservation | None:
    if amount <= 0 or global_cap <= 0 or amount > global_cap:
        return None
    if user_uuid and (user_cap <= 0 or amount > user_cap):
        return None

    class _QuotaDenied(Exception):
        pass

    async def _do_increments() -> None:
        if user_uuid:
            user_val = await _atomic_increment_bucket(
                session,
                scope_type="user",
                scope_id=str(user_uuid),
                window_day=window_day,
                kind=kind,
                amount=amount,
                cap=user_cap,
            )
            if user_val is None:
                raise _QuotaDenied()

        global_val = await _atomic_increment_bucket(
            session,
            scope_type="global",
            scope_id="global",
            window_day=window_day,
            kind=kind,
            amount=amount,
            cap=global_cap,
        )
        if global_val is None:
            raise _QuotaDenied()

    try:
        if hasattr(session, "begin_nested"):
            async with session.begin_nested():
                await _do_increments()
        else:
            await _do_increments()
    except _QuotaDenied:
        return None

    return ParserQuotaReservation(
        provider=provider,
        kind=kind,
        window_day=window_day,
        user_uuid=str(user_uuid) if user_uuid else None,
        amount=int(amount),
    )


async def reserve_parser_quota(
    provider: ParserProvider,
    *,
    user_uuid: str | None,
    amount: int,
    session: AsyncSession | None = None,
) -> ParserQuotaReservation | None:
    """Atomically reserve `amount` against both per-user and global caps for `provider`.

    Returns a `ParserQuotaReservation` on success, or `None` if either cap would be exceeded
    (or if Postgres is unreachable — fail closed so external credits are never spent unmetered).
    """
    if amount <= 0:
        return None

    kind, window_day, global_cap, user_cap = _provider_policy(provider)
    if global_cap <= 0 or amount > global_cap:
        return None
    if user_uuid and (user_cap <= 0 or amount > user_cap):
        return None

    try:
        if session is not None:
            return await _reserve_in_session(
                session,
                provider=provider,
                kind=kind,
                window_day=window_day,
                user_uuid=user_uuid,
                amount=amount,
                global_cap=global_cap,
                user_cap=user_cap,
            )

        async with SessionLocal() as own_session:
            await own_session.execute(text("SET LOCAL lock_timeout = '1500ms'"))
            reservation = await _reserve_in_session(
                own_session,
                provider=provider,
                kind=kind,
                window_day=window_day,
                user_uuid=user_uuid,
                amount=amount,
                global_cap=global_cap,
                user_cap=user_cap,
            )
            if reservation is not None:
                await own_session.commit()
            else:
                await own_session.rollback()
            return reservation
    except (OSError, TimeoutError, SQLAlchemyError, RuntimeError, AttributeError) as exc:
        logger.warning("Parser quota reservation failed closed for %s (DB unavailable): %s", provider, exc)
        return None


async def refund_parser_quota(
    reservation: ParserQuotaReservation | None,
    *,
    session: AsyncSession | None = None,
) -> bool:
    """Refund a prior `ParserQuotaReservation` once (e.g. when a cloud parser call fails)."""
    if reservation is None or reservation.refunded or reservation.amount <= 0:
        return False

    scopes: list[tuple[str, str]] = [("global", "global")]
    if reservation.user_uuid:
        scopes.append(("user", reservation.user_uuid))

    async def _apply(sess: AsyncSession) -> None:
        for scope_type, scope_id in scopes:
            await sess.execute(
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
                    "amt": int(reservation.amount),
                    "st": scope_type,
                    "sid": scope_id,
                    "day": reservation.window_day,
                    "kind": reservation.kind,
                },
            )

    try:
        if session is not None:
            await _apply(session)
        else:
            async with SessionLocal() as own_session:
                await _apply(own_session)
                await own_session.commit()
        reservation.refunded = True
        return True
    except (OSError, TimeoutError, SQLAlchemyError, RuntimeError, AttributeError) as exc:
        logger.warning("Parser quota refund failed for %s: %s", reservation.provider, exc)
        return False


async def get_parser_quota_status(
    user_uuid: str | None = None,
    *,
    session: AsyncSession | None = None,
) -> dict[str, Any]:
    """Return current global and optional per-user usage/remaining headroom for LlamaParse & Reducto."""
    lp_kind, lp_day, lp_global_cap, lp_user_cap = _provider_policy("llamaparse")
    rd_kind, rd_day, rd_global_cap, rd_user_cap = _provider_policy("reducto")

    async def _read(sess: AsyncSession) -> dict[tuple[str, str], int]:
        scopes = [("global", "global")]
        if user_uuid:
            scopes.append(("user", str(user_uuid)))
        out: dict[tuple[str, str], int] = {}
        for scope_type, scope_id in scopes:
            for kind, day in ((lp_kind, lp_day), (rd_kind, rd_day)):
                val = (
                    await sess.execute(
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
                        {"st": scope_type, "sid": scope_id, "day": day, "kind": kind},
                    )
                ).scalar_one()
                out[(scope_type, kind)] = int(val or 0)
        return out

    if session is not None:
        counts = await _read(session)
    else:
        async with SessionLocal() as own_session:
            counts = await _read(own_session)

    lp_global_used = counts.get(("global", lp_kind), 0)
    rd_global_used = counts.get(("global", rd_kind), 0)
    status: dict[str, Any] = {
        "llamaparse": {
            "window": "monthly_utc",
            "window_start": lp_day.isoformat(),
            "global_used_credits": lp_global_used,
            "global_limit_credits": lp_global_cap,
            "global_remaining_credits": max(0, lp_global_cap - lp_global_used),
        },
        "reducto": {
            "window": "grant_pool",
            "global_used_usd": round(rd_global_used / USD_TO_MICROS, 4),
            "global_limit_usd": round(rd_global_cap / USD_TO_MICROS, 4),
            "global_remaining_usd": round(max(0, rd_global_cap - rd_global_used) / USD_TO_MICROS, 4),
        },
    }
    if user_uuid:
        lp_user_used = counts.get(("user", lp_kind), 0)
        rd_user_used = counts.get(("user", rd_kind), 0)
        status["llamaparse"].update(
            {
                "user_used_credits": lp_user_used,
                "user_limit_credits": lp_user_cap,
                "user_remaining_credits": max(0, lp_user_cap - lp_user_used),
            }
        )
        status["reducto"].update(
            {
                "user_used_usd": round(rd_user_used / USD_TO_MICROS, 4),
                "user_limit_usd": round(rd_user_cap / USD_TO_MICROS, 4),
                "user_remaining_usd": round(max(0, rd_user_cap - rd_user_used) / USD_TO_MICROS, 4),
            }
        )
    return status
