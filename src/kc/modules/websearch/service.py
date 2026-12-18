"""Managed (Vertex/Gemini Google Search) vs BYOK (SerpApi) web search routing, 24h search_cache,
and quota metering (D019, D020, T095, T096)."""
from __future__ import annotations

import asyncio
import hashlib
import json
from typing import Any, Literal

import httpx
from google.genai import types as genai_types
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.kc.core.config import settings
from src.kc.core.llm import (
    call_with_retries,
    register_secret_for_redaction,
    scrub_secrets,
)
from src.kc.core.llm import client as _gemini_client
from src.kc.modules.usage.budget import AppShutdownError, assert_not_shutdown_sync
from src.kc.modules.usage.service import (
    QuotaExceededError,
    check_and_consume_quota,
    check_serp_window_limits,
    get_search_limits,
    refund_usage_event,
    validate_search_limits,
)


class WebSearchRestrictedError(PermissionError):
    """Raised when web search is invoked in BYOK mode without a user-supplied SerpApi key."""


def normalize_query_hash(source: str, query: str) -> tuple[str, str]:
    """Normalize whitespace/casing and return `(sha256_hash, normalized_query)` scoped to `source`."""
    normalized = " ".join(query.lower().strip().split())
    if not normalized:
        raise ValueError("Search query must not be empty")
    digest = hashlib.sha256(f"{source}:{normalized}".encode()).hexdigest()
    return digest, normalized


async def get_cached_search(session: AsyncSession, query_hash: str) -> list[dict[str, Any]] | None:
    """Return cached search results if present and within the 24h TTL."""
    raw = (
        await session.execute(
            text(
                """
                SELECT results
                FROM search_cache
                WHERE query_hash = :h AND expires_at > now()
                """
            ),
            {"h": query_hash},
        )
    ).scalar_one_or_none()
    if raw is None:
        return None
    if isinstance(raw, str):
        parsed = json.loads(raw)
        return list(parsed) if isinstance(parsed, list) else []
    return list(raw) if isinstance(raw, list) else []


async def store_cached_search(
    session: AsyncSession,
    *,
    query_hash: str,
    source: str,
    query: str,
    results: list[dict[str, Any]],
) -> None:
    """Upsert web search results into `search_cache` with a 24-hour TTL."""
    await session.execute(
        text(
            """
            INSERT INTO search_cache (query_hash, source, query, results, fetched_at, expires_at)
            VALUES (:h, :src, :q, CAST(:res AS jsonb), now(), now() + interval '24 hours')
            ON CONFLICT (query_hash) DO UPDATE
            SET source = EXCLUDED.source,
                query = EXCLUDED.query,
                results = EXCLUDED.results,
                fetched_at = now(),
                expires_at = now() + interval '24 hours'
            """
        ),
        {
            "h": query_hash,
            "src": source,
            "q": query,
            "res": json.dumps(results),
        },
    )


async def _execute_serpapi_http(
    query: str,
    serp_api_key: str,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> list[dict[str, Any]]:
    async with httpx.AsyncClient(timeout=10.0, transport=transport) as http:
        resp = await http.get(
            "https://serpapi.com/search.json",
            params={"q": query, "api_key": serp_api_key, "num": 5, "engine": "google"},
        )
    payload: dict[str, Any] = {}
    try:
        parsed = resp.json()
        if isinstance(parsed, dict):
            payload = parsed
    except ValueError:
        payload = {}

    if resp.status_code >= 400:
        err_msg = str(payload.get("error") or resp.text[:200] or resp.reason_phrase or "Request failed")
        raise RuntimeError(f"SerpApi HTTP {resp.status_code}: {scrub_secrets(err_msg)}")
    if payload.get("error"):
        raise RuntimeError(f"SerpApi error: {scrub_secrets(str(payload['error']))}")

    organic = payload.get("organic_results") or []
    normalized: list[dict[str, Any]] = []
    for item in organic[:5]:
        normalized.append(
            {
                "title": str(item.get("title") or "").strip(),
                "url": str(item.get("link") or item.get("url") or "").strip(),
                "snippet": str(item.get("snippet") or "").strip(),
            }
        )
    if not normalized:
        answer_box = payload.get("answer_box")
        if isinstance(answer_box, dict):
            ab_snippet = str(answer_box.get("answer") or answer_box.get("snippet") or "").strip()
            ab_url = str(answer_box.get("link") or "").strip()
            if ab_snippet or ab_url:
                normalized.append(
                    {
                        "title": str(answer_box.get("title") or "Answer Box").strip(),
                        "url": ab_url,
                        "snippet": ab_snippet,
                    }
                )
        kg = payload.get("knowledge_graph")
        if isinstance(kg, dict):
            kg_source = kg.get("source")
            kg_desc = str(kg.get("description") or "").strip()
            kg_url = str(
                kg.get("website")
                or (kg_source.get("link") if isinstance(kg_source, dict) else "")
                or ""
            ).strip()
            if kg_desc or kg_url:
                normalized.append(
                    {
                        "title": str(kg.get("title") or "Knowledge Graph").strip(),
                        "url": kg_url,
                        "snippet": kg_desc,
                    }
                )
    return [r for r in normalized if r["url"] or r["snippet"]]


async def _execute_vertex_grounded_search(query: str) -> tuple[list[dict[str, Any]], int]:
    """Run Gemini GenerateContent grounded Google Search (managed mode only)."""
    search_model = settings.chat_model if (settings.chat_model or "").startswith("gemini-") else "gemini-2.5-flash"

    async def _call() -> Any:
        return await asyncio.wait_for(
            _gemini_client().aio.models.generate_content(
                model=search_model,
                contents=f"Search the web and summarize key factual sources for: {query}",
                config=genai_types.GenerateContentConfig(
                    tools=[genai_types.Tool(google_search=genai_types.GoogleSearch())],
                    max_output_tokens=512,
                ),
            ),
            timeout=15.0,
        )

    response = await call_with_retries(_call, max_attempts=1)
    results: list[dict[str, Any]] = []
    queries_executed = 0

    candidates = getattr(response, "candidates", None) or []
    gm = getattr(candidates[0], "grounding_metadata", None) if candidates else None
    web_queries = getattr(gm, "web_search_queries", None) or []
    queries_executed = len(web_queries)

    # Map chunk index -> supporting text excerpts when available
    chunk_snippets: dict[int, list[str]] = {}
    for sup in getattr(gm, "grounding_supports", None) or []:
        seg = getattr(sup, "segment", None)
        seg_text = str(getattr(seg, "text", None) or "").strip()
        if not seg_text:
            continue
        for idx in getattr(sup, "grounding_chunk_indices", None) or []:
            chunk_snippets.setdefault(int(idx), []).append(seg_text)

    for idx, ch in enumerate(getattr(gm, "grounding_chunks", None) or []):
        web = getattr(ch, "web", None)
        if web is None and isinstance(ch, dict):
            web = ch.get("web")
        if web is None:
            continue
        url = str(getattr(web, "uri", None) or (web.get("uri") if isinstance(web, dict) else "") or "").strip()
        title = str(getattr(web, "title", None) or (web.get("title") if isinstance(web, dict) else "") or "").strip()
        snippet = " ".join(chunk_snippets.get(idx, [])).strip()[:500]
        if url or snippet:
            results.append({"title": title or url, "url": url, "snippet": snippet})

    output_text = str(getattr(response, "text", "") or "").strip()
    if not results and output_text:
        results.append({"title": "Grounded Web Summary", "url": "", "snippet": output_text[:600]})

    return results, max(1, queries_executed)


async def route_and_execute_web_search(
    session: AsyncSession,
    *,
    user_uuid: str,
    project_uuid: str | None,
    query: str,
    mode: Literal["managed", "byok"] = "managed",
    serp_api_key: str | None = None,
    search_limits_override: dict[str, int | None] | None = None,
    run_searches_used: int = 0,
    run_search_budget: int | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """Execute a web search following D019/D020 routing and billing rules (T095, T096):
    1. Enforces per-run `run_search_budget` if provided.
    2. If the user's request-scoped `serp_api_key` (`X-SerpApi-Key`) is present (in either
       `managed` or `byok` mode), routes via SerpApi subject to optional user-configured
       `search_limits` (no upper ceiling; `None` means uncapped) and 24h cache.
       SerpApi keys are never loaded from server `.env`.
    3. Else if `mode == 'byok'`, refuses search (`WebSearchRestrictedError`) — managed Vertex
       search is never billed on behalf of a BYOK session.
    4. Else (`mode == 'managed'`), routes via Vertex/Gemini grounded search with 24h cache
       and `web_search` daily/global metering (`15/user/day`, `150/global/day`).
    """
    if run_search_budget is not None and run_searches_used >= run_search_budget:
        raise QuotaExceededError(
            kind="web_search",
            scope_type="run",
            scope_id="run",
            limit=run_search_budget,
            used=run_searches_used,
            byok_available=False,
            message=f"Deep research search budget exhausted ({run_searches_used}/{run_search_budget}).",
        )

    assert_not_shutdown_sync()

    clean_serp = (serp_api_key or "").strip()
    if clean_serp:
        register_secret_for_redaction(clean_serp)
        q_hash, norm_q = normalize_query_hash("serpapi", query)
        cached = await get_cached_search(session, q_hash)
        if cached is not None:
            return {
                "source": "serpapi",
                "cached": True,
                "results": cached,
                "queries_metered": 0,
            }

        raw_limits = (
            dict(search_limits_override)
            if search_limits_override is not None
            else await get_search_limits(session, str(user_uuid))
        )
        limits: dict[str, int | None] = {
            "serp_per_hour": int(raw_limits["serp_per_hour"]) if raw_limits.get("serp_per_hour") is not None else None,
            "serp_per_day": int(raw_limits["serp_per_day"]) if raw_limits.get("serp_per_day") is not None else None,
            "serp_per_month": int(raw_limits["serp_per_month"]) if raw_limits.get("serp_per_month") is not None else None,
        }
        validate_search_limits(
            serp_per_hour=limits["serp_per_hour"],
            serp_per_day=limits["serp_per_day"],
            serp_per_month=limits["serp_per_month"],
        )
        await check_serp_window_limits(session, user_uuid=str(user_uuid), limits=limits)
        serp_event_uuid = await check_and_consume_quota(
            session,
            user_uuid=str(user_uuid),
            project_uuid=project_uuid,
            kind="serp_search",
            amount=1,
            user_limit=limits["serp_per_day"],
        )
        if hasattr(session, "commit"):
            await session.commit()

        try:
            results = await _execute_serpapi_http(norm_q, clean_serp, transport=transport)
        except Exception:
            await refund_usage_event(session, serp_event_uuid)
            if hasattr(session, "commit"):
                await session.commit()
            raise

        await store_cached_search(
            session,
            query_hash=q_hash,
            source="serpapi",
            query=norm_q,
            results=results,
        )
        if hasattr(session, "commit"):
            await session.commit()
        return {
            "source": "serpapi",
            "cached": False,
            "results": results,
            "queries_metered": 1,
        }

    if mode == "byok":
        raise WebSearchRestrictedError(
            "Web search in BYOK mode requires a user-supplied X-SerpApi-Key header."
        )

    # Managed Vertex/Gemini grounded search
    q_hash, norm_q = normalize_query_hash("vertex", query)
    cached = await get_cached_search(session, q_hash)
    if cached is not None:
        return {
            "source": "vertex",
            "cached": True,
            "results": cached,
            "queries_metered": 0,
        }

    await check_and_consume_quota(
        session,
        user_uuid=str(user_uuid),
        project_uuid=project_uuid,
        kind="web_search",
        amount=1,
        user_limit=settings.user_daily_web_searches,
    )
    if hasattr(session, "commit"):
        await session.commit()
    results, actual_queries = await _execute_vertex_grounded_search(norm_q)
    extra_queries = max(0, actual_queries - 1)
    if extra_queries > 0:
        try:
            await check_and_consume_quota(
                session,
                user_uuid=str(user_uuid),
                project_uuid=project_uuid,
                kind="web_search",
                amount=extra_queries,
                user_limit=settings.user_daily_web_searches,
            )
        except (QuotaExceededError, AppShutdownError):
            pass

    await store_cached_search(
        session,
        query_hash=q_hash,
        source="vertex",
        query=norm_q,
        results=results,
    )
    if hasattr(session, "commit"):
        await session.commit()
    return {
        "source": "vertex",
        "cached": False,
        "results": results,
        "queries_metered": actual_queries,
    }
