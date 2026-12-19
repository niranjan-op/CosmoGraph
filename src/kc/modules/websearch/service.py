"""Managed (OpenRouter / Vertex Google Search) vs BYOK (SerpApi / OpenRouter) web search routing,
24h search_cache, and quota metering (D019, D020, T095, T096)."""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
from typing import Any, Literal
from urllib.parse import urlparse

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
from src.kc.modules.usage.budget import assert_not_shutdown_sync
from src.kc.modules.usage.service import (
    QuotaExceededError,
    check_and_consume_quota,
    check_serp_window_limits,
    get_search_limits,
    refund_usage_event,
    validate_search_limits,
)


class WebSearchRestrictedError(PermissionError):
    """Raised when web search is invoked without an enabled search provider or user key."""


_MARKDOWN_LINK_RE = re.compile(r"\[([^\]]{1,160})\]\((https?://[^\s)]+)\)")
_SHARED_WEBSEARCH_HTTP_CLIENTS: dict[int, httpx.AsyncClient] = {}


def _get_shared_websearch_http_client() -> httpx.AsyncClient | None:
    try:
        loop_id = id(asyncio.get_running_loop())
    except RuntimeError:
        return None
    client = _SHARED_WEBSEARCH_HTTP_CLIENTS.get(loop_id)
    if client is None or client.is_closed:
        client = httpx.AsyncClient(
            timeout=httpx.Timeout(10.0, connect=5.0),
            limits=httpx.Limits(max_connections=32, max_keepalive_connections=16, keepalive_expiry=60.0),
        )
        _SHARED_WEBSEARCH_HTTP_CLIENTS[loop_id] = client
    return client


async def close_shared_websearch_http_clients() -> None:
    clients = list(_SHARED_WEBSEARCH_HTTP_CLIENTS.values())
    _SHARED_WEBSEARCH_HTTP_CLIENTS.clear()
    for client in clients:
        if not client.is_closed:
            try:
                await client.aclose()
            except Exception:  # noqa: BLE001, S110
                pass


def is_openrouter_base_url(base_url: str | None) -> bool:
    """Return True when `base_url` is unset (defaults to OpenRouter) or targets `openrouter.ai`."""
    raw = (base_url or "").strip()
    if not raw:
        return True
    try:
        host = (urlparse(raw).hostname or "").lower()
    except ValueError:
        return False
    return host == "openrouter.ai" or host.endswith(".openrouter.ai")


def is_vertex_web_search_configured() -> bool:
    return bool(
        settings.google_genai_use_vertexai
        and (
            settings.vertex_api_key
            or settings.google_api_key
            or settings.gemini_api_key
            or settings.google_cloud_project
        )
    )


def is_openrouter_managed_web_search_configured() -> bool:
    return bool(
        settings.openrouter_web_search_enabled
        and (settings.openrouter_api_key or "").strip()
    )


def is_byok_openrouter_web_search_available(
    byok_api_key: str | None,
    base_url: str | None = None,
) -> bool:
    return bool((byok_api_key or "").strip()) and is_openrouter_base_url(base_url)


def resolve_web_search_source(
    *,
    mode: Literal["managed", "byok"] = "managed",
    serp_api_key: str | None = None,
    byok_api_key: str | None = None,
    base_url: str | None = None,
) -> Literal["serpapi", "openrouter", "vertex", "none"]:
    """Determine which web search backend will execute for the given request credentials."""
    if (serp_api_key or "").strip():
        return "serpapi"
    if mode == "byok":
        return (
            "openrouter"
            if is_byok_openrouter_web_search_available(byok_api_key, base_url)
            else "none"
        )
    if is_openrouter_managed_web_search_configured():
        return "openrouter"
    if is_vertex_web_search_configured():
        return "vertex"
    return "none"


def is_web_search_available(
    *,
    mode: Literal["managed", "byok"] = "managed",
    serp_api_key: str | None = None,
    byok_api_key: str | None = None,
    base_url: str | None = None,
) -> bool:
    return (
        resolve_web_search_source(
            mode=mode,
            serp_api_key=serp_api_key,
            byok_api_key=byok_api_key,
            base_url=base_url,
        )
        != "none"
    )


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
    params = {"q": query, "api_key": serp_api_key, "num": 5, "engine": "google"}
    shared_http = _get_shared_websearch_http_client() if transport is None else None
    if shared_http is not None:
        resp = await shared_http.get("https://serpapi.com/search.json", params=params)
    else:
        async with httpx.AsyncClient(timeout=10.0, transport=transport) as http:
            resp = await http.get("https://serpapi.com/search.json", params=params)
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
    search_model = settings.web_search_grounding_model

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

    response = await call_with_retries(_call, max_attempts=2)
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

    return results, max(1, queries_executed)


def _extract_openrouter_search_results(
    payload: dict[str, Any],
    *,
    max_results: int = 5,
) -> list[dict[str, Any]]:
    """Normalize OpenRouter `url_citation` annotations (with markdown-link fallback) into search items."""
    choices = payload.get("choices") or []
    message = choices[0].get("message") if choices and isinstance(choices[0], dict) else {}
    if not isinstance(message, dict):
        message = {}
    content = str(message.get("content") or "")

    annotations = message.get("annotations") or payload.get("annotations") or []
    by_url: dict[str, dict[str, Any]] = {}
    order: list[str] = []

    def _add(url: str, title: str, snippet: str) -> None:
        clean_url = url.strip().rstrip(".,;)")
        if not clean_url.startswith(("http://", "https://")):
            return
        clean_title = title.strip()[:180] or clean_url
        clean_snippet = " ".join(snippet.split()).strip()[:500]
        if clean_url not in by_url:
            order.append(clean_url)
            by_url[clean_url] = {
                "title": clean_title,
                "url": clean_url,
                "snippet": clean_snippet,
            }
        else:
            existing = by_url[clean_url]
            if len(clean_snippet) > len(existing["snippet"]):
                existing["snippet"] = clean_snippet
            if existing["title"] == clean_url and clean_title != clean_url:
                existing["title"] = clean_title

    if isinstance(annotations, list):
        for ann in annotations:
            if not isinstance(ann, dict):
                continue
            if ann.get("type") == "url_citation" and isinstance(ann.get("url_citation"), dict):
                uc = ann["url_citation"]
                _add(
                    str(uc.get("url") or ""),
                    str(uc.get("title") or ""),
                    str(uc.get("content") or uc.get("snippet") or ""),
                )
            elif ann.get("url"):
                _add(
                    str(ann.get("url") or ""),
                    str(ann.get("title") or ""),
                    str(ann.get("content") or ann.get("snippet") or ""),
                )

    # Secondary: Perplexity-style `citations` array or inline markdown links when annotations are absent
    if not order:
        for m in _MARKDOWN_LINK_RE.finditer(content):
            title, url = m.group(1), m.group(2)
            start = max(0, m.start() - 120)
            end = min(len(content), m.end() + 180)
            excerpt = content[start:end]
            _add(url, title, excerpt)

    if not order and isinstance(payload.get("citations"), list):
        for raw_url in payload["citations"]:
            if isinstance(raw_url, str):
                _add(raw_url, raw_url, content[:300])

    return [by_url[u] for u in order[: max(1, max_results)]]


async def _execute_openrouter_web_search(
    query: str,
    *,
    api_key: str,
    base_url: str | None = None,
    model: str | None = None,
    engine: str | None = None,
    max_results: int | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> list[dict[str, Any]]:
    """Run OpenRouter built-in web search via `openrouter:web_search` server tool (with `plugins` fallback)."""
    register_secret_for_redaction(api_key)
    eff_base = (base_url or settings.openrouter_base_url or "https://openrouter.ai/api/v1").strip().rstrip("/")
    endpoint = f"{eff_base}/chat/completions"
    eff_model = (model or settings.openrouter_web_search_model or settings.chat_model).strip()
    eff_engine = (engine or settings.openrouter_web_search_engine or "auto").strip().lower()
    eff_max = max(1, min(10, int(max_results or settings.openrouter_web_search_max_results or 5)))

    messages = [
        {
            "role": "system",
            "content": (
                "Search the web for authoritative, current sources answering the query. "
                "Return concise factual bullets with inline markdown links [Title](url) for each source."
            ),
        },
        {"role": "user", "content": query},
    ]
    tool_params: dict[str, Any] = {"max_results": eff_max}
    if eff_engine and eff_engine != "auto":
        tool_params["engine"] = eff_engine
    primary_body: dict[str, Any] = {
        "model": eff_model,
        "messages": messages,
        "tools": [{"type": "openrouter:web_search", "parameters": tool_params}],
        "max_tokens": 512,
        "temperature": 0.0,
    }
    plugin_cfg: dict[str, Any] = {"id": "web", "max_results": eff_max}
    if eff_engine and eff_engine != "auto":
        plugin_cfg["engine"] = eff_engine
    fallback_body: dict[str, Any] = {
        "model": eff_model,
        "messages": messages,
        "plugins": [plugin_cfg],
        "max_tokens": 512,
        "temperature": 0.0,
    }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": settings.app_public_url or "http://localhost:5173",
        "X-Title": "CosmoGraph",
    }

    async with httpx.AsyncClient(timeout=25.0, transport=transport) as http:
        resp = await http.post(endpoint, headers=headers, json=primary_body)
        if resp.status_code in (400, 422):
            resp = await http.post(endpoint, headers=headers, json=fallback_body)

    payload: dict[str, Any] = {}
    try:
        parsed = resp.json()
        if isinstance(parsed, dict):
            payload = parsed
    except ValueError:
        payload = {}

    if resp.status_code == 402:
        raise RuntimeError(
            "OpenRouter web search requires credits on the OpenRouter API key (insufficient credits)."
        )
    if resp.status_code >= 400:
        err_obj = payload.get("error")
        err_msg = (
            str(err_obj.get("message") if isinstance(err_obj, dict) else err_obj)
            if err_obj
            else (resp.text[:200] or resp.reason_phrase or "Request failed")
        )
        raise RuntimeError(f"OpenRouter web search HTTP {resp.status_code}: {scrub_secrets(err_msg)}")

    return _extract_openrouter_search_results(payload, max_results=eff_max)


async def route_and_execute_web_search(
    session: AsyncSession,
    *,
    user_uuid: str,
    project_uuid: str | None,
    query: str,
    mode: Literal["managed", "byok"] = "managed",
    serp_api_key: str | None = None,
    byok_api_key: str | None = None,
    base_url: str | None = None,
    openrouter_model: str | None = None,
    search_limits_override: dict[str, int | None] | None = None,
    run_searches_used: int = 0,
    run_search_budget: int | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """Execute a web search following routing and billing rules:
    1. Enforces per-run `run_search_budget` if provided.
    2. If the user's request-scoped `serp_api_key` (`X-SerpApi-Key`) is present (in either
       `managed` or `byok` mode), routes via SerpApi subject to optional user-configured
       `search_limits` and 24h cache. SerpApi keys are never loaded from server `.env`.
    3. Else if `mode == 'byok'`:
       - If an OpenRouter BYOK key is supplied (`base_url` unset or `openrouter.ai`), routes via
         OpenRouter built-in web search billed to the user's OpenRouter key (24h cached, no managed quota).
       - Otherwise refuses search (`WebSearchRestrictedError`).
    4. Else (`mode == 'managed'`):
       - If `OPENROUTER_WEB_SEARCH_ENABLED=true` and `OPENROUTER_API_KEY` is set, routes via
         OpenRouter built-in web search with 24h cache and `web_search` daily/global metering.
       - Otherwise routes via Vertex/Gemini grounded search with 24h cache and `web_search` metering.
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
        clean_byok = (byok_api_key or "").strip()
        if is_byok_openrouter_web_search_available(clean_byok, base_url):
            register_secret_for_redaction(clean_byok)
            q_hash, norm_q = normalize_query_hash("openrouter", query)
            cached = await get_cached_search(session, q_hash)
            if cached is not None:
                return {
                    "source": "openrouter",
                    "cached": True,
                    "results": cached,
                    "queries_metered": 0,
                }
            results = await _execute_openrouter_web_search(
                norm_q,
                api_key=clean_byok,
                base_url=base_url,
                model=openrouter_model,
                transport=transport,
            )
            if results:
                await store_cached_search(
                    session,
                    query_hash=q_hash,
                    source="openrouter",
                    query=norm_q,
                    results=results,
                )
                if hasattr(session, "commit"):
                    await session.commit()
            return {
                "source": "openrouter",
                "cached": False,
                "results": results,
                "queries_metered": 0,
            }
        raise WebSearchRestrictedError(
            "Web search in BYOK mode requires an OpenRouter API key (with credits) or a user-supplied X-SerpApi-Key header."
        )

    # Managed OpenRouter built-in web search (when explicitly enabled in env)
    if is_openrouter_managed_web_search_configured():
        q_hash, norm_q = normalize_query_hash("openrouter", query)
        cached = await get_cached_search(session, q_hash)
        if cached is not None:
            return {
                "source": "openrouter",
                "cached": True,
                "results": cached,
                "queries_metered": 0,
            }

        usage_ev_uuid = await check_and_consume_quota(
            session,
            user_uuid=str(user_uuid),
            project_uuid=project_uuid,
            kind="web_search",
            amount=1,
            user_limit=settings.user_daily_web_searches,
        )
        if hasattr(session, "commit"):
            await session.commit()
        try:
            results = await _execute_openrouter_web_search(
                norm_q,
                api_key=(settings.openrouter_api_key or "").strip(),
                base_url=settings.openrouter_base_url,
                model=openrouter_model,
                transport=transport,
            )
        except Exception:
            if usage_ev_uuid is not None:
                await refund_usage_event(session, usage_ev_uuid)
                if hasattr(session, "commit"):
                    await session.commit()
            raise

        if results:
            await store_cached_search(
                session,
                query_hash=q_hash,
                source="openrouter",
                query=norm_q,
                results=results,
            )
            if hasattr(session, "commit"):
                await session.commit()
        return {
            "source": "openrouter",
            "cached": False,
            "results": results,
            "queries_metered": 1,
        }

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

    usage_ev_uuid = await check_and_consume_quota(
        session,
        user_uuid=str(user_uuid),
        project_uuid=project_uuid,
        kind="web_search",
        amount=1,
        user_limit=settings.user_daily_web_searches,
    )
    if hasattr(session, "commit"):
        await session.commit()
    try:
        results, actual_queries = await _execute_vertex_grounded_search(norm_q)
    except Exception:
        if usage_ev_uuid is not None:
            await refund_usage_event(session, usage_ev_uuid)
            if hasattr(session, "commit"):
                await session.commit()
        raise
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
        except QuotaExceededError:
            pass

    if results:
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
