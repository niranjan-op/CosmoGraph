"""Unit tests for OpenRouter built-in web search (`openrouter:web_search` tool & plugin fallback)."""
from __future__ import annotations

import json
import uuid
from typing import Any
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from src.kc.modules.websearch.service import (
    WebSearchRestrictedError,
    _execute_openrouter_web_search,
    _extract_openrouter_search_results,
    is_openrouter_base_url,
    resolve_web_search_source,
    route_and_execute_web_search,
)


class _FakeCacheSession:
    def __init__(self) -> None:
        self.cache: dict[str, list[dict[str, Any]]] = {}
        self.committed = False

    async def execute(self, stmt: Any, params: dict[str, Any] | None = None):
        sql = " ".join(str(stmt).split())
        p = params or {}

        class _Res:
            def __init__(self, val: Any = None) -> None:
                self._val = val

            def scalar_one_or_none(self) -> Any:
                return self._val

        if "SELECT results FROM search_cache" in sql:
            return _Res(self.cache.get(str(p.get("h"))))
        if "INSERT INTO search_cache" in sql:
            self.cache[str(p["h"])] = json.loads(str(p["res"]))
            return _Res()
        return _Res()

    async def commit(self) -> None:
        self.committed = True


def test_openrouter_base_url_and_source_resolution(monkeypatch):
    assert is_openrouter_base_url(None) is True
    assert is_openrouter_base_url("") is True
    assert is_openrouter_base_url("https://openrouter.ai/api/v1") is True
    assert is_openrouter_base_url("https://api.openai.com/v1") is False

    from src.kc.modules.websearch import service as ws_mod

    monkeypatch.setattr(ws_mod.settings, "openrouter_web_search_enabled", True)
    monkeypatch.setattr(ws_mod.settings, "openrouter_api_key", "sk-or-managed-test")
    monkeypatch.setattr(ws_mod.settings, "google_genai_use_vertexai", False)

    # SerpApi key always takes priority in both modes
    assert (
        resolve_web_search_source(
            mode="managed", serp_api_key="serp-123", byok_api_key="sk-or-user"
        )
        == "serpapi"
    )
    assert (
        resolve_web_search_source(
            mode="byok", serp_api_key="serp-123", byok_api_key="sk-or-user"
        )
        == "serpapi"
    )
    # BYOK OpenRouter key -> openrouter
    assert (
        resolve_web_search_source(mode="byok", byok_api_key="sk-or-user", base_url=None)
        == "openrouter"
    )
    # BYOK non-OpenRouter key without SerpApi -> none
    assert (
        resolve_web_search_source(
            mode="byok",
            byok_api_key="sk-openai-user",
            base_url="https://api.openai.com/v1",
        )
        == "none"
    )
    # Managed with flag enabled -> openrouter
    assert resolve_web_search_source(mode="managed") == "openrouter"

    # Managed with flag disabled and Vertex disabled -> none
    monkeypatch.setattr(ws_mod.settings, "openrouter_web_search_enabled", False)
    assert resolve_web_search_source(mode="managed") == "none"


def test_extract_openrouter_url_citations_and_markdown_fallback():
    annotated_payload = {
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": "Godot 4.3 adds new 2D physics improvements.",
                    "annotations": [
                        {
                            "type": "url_citation",
                            "url_citation": {
                                "url": "https://godotengine.org/releases/4.3/",
                                "title": "Godot 4.3 Release Notes",
                                "content": "Godot 4.3 introduces improved 2D physics interpolation.",
                            },
                        },
                        {
                            "type": "url_citation",
                            "url_citation": {
                                "url": "https://godotengine.org/releases/4.3/",
                                "title": "Duplicate",
                                "content": "Short",
                            },
                        },
                    ],
                }
            }
        ]
    }
    res = _extract_openrouter_search_results(annotated_payload, max_results=5)
    assert len(res) == 1
    assert res[0]["url"] == "https://godotengine.org/releases/4.3/"
    assert res[0]["title"] == "Godot 4.3 Release Notes"
    assert "physics interpolation" in res[0]["snippet"]

    md_fallback_payload = {
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": "- See [OpenRouter Web Search Docs](https://openrouter.ai/docs/guides/features/web-search) for pricing details.",
                }
            }
        ]
    }
    res_md = _extract_openrouter_search_results(md_fallback_payload, max_results=5)
    assert len(res_md) == 1
    assert res_md[0]["url"] == "https://openrouter.ai/docs/guides/features/web-search"
    assert res_md[0]["title"] == "OpenRouter Web Search Docs"


@pytest.mark.asyncio
async def test_execute_openrouter_web_search_uses_server_tool_and_falls_back_to_plugins():
    seen_bodies: list[dict[str, Any]] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        seen_bodies.append(body)
        # First call with `openrouter:web_search` returns 400 -> triggers legacy `plugins` fallback
        if "tools" in body:
            return httpx.Response(400, json={"error": {"message": "server tool unsupported"}})
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": "Found docs.",
                            "annotations": [
                                {
                                    "type": "url_citation",
                                    "url_citation": {
                                        "url": "https://example.com/guide",
                                        "title": "Example Guide",
                                        "content": "Authoritative guide content.",
                                    },
                                }
                            ],
                        }
                    }
                ]
            },
        )

    results = await _execute_openrouter_web_search(
        "latest steam launch checklist",
        api_key="sk-or-secret-key",
        engine="exa",
        max_results=3,
        transport=httpx.MockTransport(_handler),
    )
    assert len(seen_bodies) == 2
    assert seen_bodies[0]["tools"][0]["type"] == "openrouter:web_search"
    assert seen_bodies[0]["tools"][0]["parameters"] == {"max_results": 3, "engine": "exa"}
    assert seen_bodies[1]["plugins"] == [{"id": "web", "max_results": 3, "engine": "exa"}]
    assert len(results) == 1
    assert results[0]["url"] == "https://example.com/guide"


@pytest.mark.asyncio
async def test_route_and_execute_web_search_byok_and_managed_openrouter_caching_and_refund(monkeypatch):
    from src.kc.modules.websearch import service as ws_mod

    monkeypatch.setattr(ws_mod.settings, "openrouter_web_search_enabled", True)
    monkeypatch.setattr(ws_mod.settings, "openrouter_api_key", "sk-or-managed-server")
    monkeypatch.setattr(ws_mod.settings, "google_genai_use_vertexai", False)

    uid = str(uuid.uuid4())
    pid = str(uuid.uuid4())
    sess = _FakeCacheSession()

    call_count = 0

    def _ok_transport(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": "Answer",
                            "annotations": [
                                {
                                    "type": "url_citation",
                                    "url_citation": {
                                        "url": "https://docs.example.com/a",
                                        "title": "Docs A",
                                        "content": "Snippet A",
                                    },
                                }
                            ],
                        }
                    }
                ]
            },
        )

    transport = httpx.MockTransport(_ok_transport)

    # 1. BYOK with OpenRouter key executes without consuming managed quota and caches for 24h
    with patch("src.kc.modules.websearch.service.check_and_consume_quota", new_callable=AsyncMock) as mock_quota:
        r1 = await route_and_execute_web_search(
            sess,  # type: ignore[arg-type]
            user_uuid=uid,
            project_uuid=pid,
            query="Godot Steam SDK integration",
            mode="byok",
            byok_api_key="sk-or-user-byok",
            transport=transport,
        )
        assert r1["source"] == "openrouter"
        assert r1["cached"] is False
        assert r1["queries_metered"] == 0
        assert len(r1["results"]) == 1
        mock_quota.assert_not_awaited()

        # Second identical query hits 24h cache
        r2 = await route_and_execute_web_search(
            sess,  # type: ignore[arg-type]
            user_uuid=uid,
            project_uuid=pid,
            query="  godot  steam sdk integration ",
            mode="byok",
            byok_api_key="sk-or-user-byok",
            transport=transport,
        )
        assert r2["cached"] is True
        assert call_count == 1

    # 2. BYOK with non-OpenRouter base_url and no SerpApi key raises WebSearchRestrictedError
    with pytest.raises(WebSearchRestrictedError):
        await route_and_execute_web_search(
            sess,  # type: ignore[arg-type]
            user_uuid=uid,
            project_uuid=pid,
            query="blocked query",
            mode="byok",
            byok_api_key="sk-openai-only",
            base_url="https://api.openai.com/v1",
        )

    # 3. Managed OpenRouter meters quota and refunds automatically on 402 insufficient credits
    def _402_transport(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(402, json={"error": {"message": "Insufficient credits"}})

    with (
        patch("src.kc.modules.websearch.service.check_and_consume_quota", new_callable=AsyncMock, return_value="ev-123") as mock_q,
        patch("src.kc.modules.websearch.service.refund_usage_event", new_callable=AsyncMock) as mock_refund,
    ):
        with pytest.raises(RuntimeError, match="requires credits"):
            await route_and_execute_web_search(
                sess,  # type: ignore[arg-type]
                user_uuid=uid,
                project_uuid=pid,
                query="managed failing query",
                mode="managed",
                transport=httpx.MockTransport(_402_transport),
            )
        mock_q.assert_awaited_once()
        mock_refund.assert_awaited_once_with(sess, "ev-123")
