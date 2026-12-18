"""Regression tests for httpx URL API-key redaction, OpenRouter 503 failover, and mini-research salvage."""
from __future__ import annotations

import asyncio
import logging
from typing import Any
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from src.kc.core.llm import (
    RedactSecretsFilter,
    clear_redacted_secrets_for_tests,
    install_secret_redaction_filter,
    scrub_secrets,
)
from src.kc.core.models import chat_model_for_request
from src.kc.modules.canvas.mini_research import run_canvas_mini_research
from src.kc.modules.research.schema import ResearchTask, TaskBudget


def test_redact_secrets_filter_scrubs_httpx_url_api_key_query_param():
    clear_redacted_secrets_for_tests()
    url = httpx.URL(
        "https://serpapi.com/search.json?q=notes+app&api_key=super_secret_serp_key_12345&num=5"
    )
    record = logging.LogRecord(
        name="httpx",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg='HTTP Request: %s %s "%s %d %s"',
        args=("GET", url, "HTTP/1.1", 200, "OK"),
        exc_info=None,
    )
    flt = RedactSecretsFilter()
    assert flt.filter(record) is True
    rendered = record.getMessage()
    assert "super_secret_serp_key_12345" not in rendered
    assert "api_key=[REDACTED_KEY]" in rendered
    assert "q=notes+app" in rendered
    assert "super_secret_serp_key_12345" not in scrub_secrets(str(url))


def test_install_secret_redaction_filter_attaches_to_httpx_loggers():
    install_secret_redaction_filter()
    for name in ("", "httpx", "httpx2", "httpcore"):
        assert any(isinstance(f, RedactSecretsFilter) for f in logging.getLogger(name).filters)


def test_chat_model_for_request_sets_openrouter_fallback_models(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("src.kc.core.config.settings.openrouter_api_key", "sk-or-test-key-123456")
    captured: dict[str, Any] = {}

    def _fake_build(spec: Any, **kwargs: Any) -> object:
        captured["spec"] = spec
        captured["kwargs"] = kwargs
        return object()

    with patch("src.kc.core.models.build_chat_model", side_effect=_fake_build):
        _, model_id = chat_model_for_request(mode="managed", tier="medium")

    fallbacks = captured["kwargs"].get("fallback_models")
    assert isinstance(fallbacks, list)
    assert fallbacks[0] == model_id
    assert len(fallbacks) >= 2
    assert len(set(fallbacks)) == len(fallbacks)


@pytest.mark.asyncio
async def test_mini_research_salvages_web_results_when_subagent_hits_wave_cap():
    task = ResearchTask(
        task_id="T1",
        objective="Research local-first note encryption",
        owns=["R1"],
        specialty="Local Encryption",
        tools=["web_search", "web_fetch"],
        budget=TaskBudget(max_tool_calls=3, max_output_tokens=800),
        acceptance_criteria=["Find architecture patterns"],
    )

    async def _slow_subagent(*args: Any, **kwargs: Any) -> Any:
        ctx = kwargs["ctx"]
        ctx.web_items.append(
            {
                "title": "Local-First Encryption Guide",
                "url": "https://example.org/local-first-notes",
                "snippet": "AES-GCM with IndexedDB encrypted blobs and PBKDF2/Argon2 key derivation.",
            }
        )
        # Simulate hanging on follow-up web_fetch / slow LLM call until wave timeout cancels us
        await asyncio.sleep(5.0)
        return None

    traces: list[dict[str, Any]] = []

    async def _on_trace(ev: dict[str, Any]) -> None:
        traces.append(ev)

    real_wait = asyncio.wait

    async def _short_wait(fs: Any, *, timeout: float | None = None) -> Any:
        return await real_wait(fs, timeout=0.05)

    with (
        patch(
            "src.kc.modules.canvas.mini_research.plan_canvas_research_tasks",
            AsyncMock(return_value=[task]),
        ),
        patch(
            "src.kc.modules.canvas.mini_research.run_subagent",
            side_effect=_slow_subagent,
        ),
        patch("src.kc.modules.canvas.mini_research.asyncio.wait", side_effect=_short_wait),
    ):

        res = await run_canvas_mini_research(
            session=None,
            user_uuid="u1",
            project_uuid="p1",
            convo_uuid="c1",
            project_name="Notes App",
            phase="inception",
            query="Design local encrypted notes app",
            effort="medium",
            planner_model=object(),
            subagent_model_factory=lambda _step: object(),  # type: ignore[arg-type, return-value]
            on_trace=_on_trace,
        )

    assert len(res["sources"]) == 1
    assert res["sources"][0]["url"] == "https://example.org/local-first-notes"
    assert "AES-GCM" in res["sources"][0]["excerpt"]
    assert any("salvaged" in str(t.get("title") or "") for t in traces)


def test_onnx_embedder_uses_local_cache_without_network_calls():
    from src.kc.modules.ingestion.embedder import _download_onnx_assets

    calls: list[dict[str, Any]] = []

    def _fake_download(*, repo_id: str, filename: str, local_files_only: bool) -> str:
        calls.append({"repo_id": repo_id, "filename": filename, "local_files_only": local_files_only})
        return f"/local/cache/{filename}"

    with patch("huggingface_hub.hf_hub_download", side_effect=_fake_download):
        model_p, tok_p = _download_onnx_assets("Qdrant/bge-base-en-v1.5-onnx-Q", "model_optimized.onnx")

    assert model_p == "/local/cache/model_optimized.onnx"
    assert tok_p == "/local/cache/tokenizer.json"
    assert all(c["local_files_only"] is True for c in calls)
    assert len(calls) == 2


def test_onnx_embedder_falls_back_to_network_on_cache_miss(monkeypatch: pytest.MonkeyPatch):
    from src.kc.modules.ingestion.embedder import _download_onnx_assets

    monkeypatch.delenv("HF_HUB_OFFLINE", raising=False)
    calls: list[bool] = []

    def _fake_download(*, repo_id: str, filename: str, local_files_only: bool) -> str:
        calls.append(local_files_only)
        if local_files_only:
            raise FileNotFoundError("not cached yet")
        return f"/downloaded/{filename}"

    with patch("huggingface_hub.hf_hub_download", side_effect=_fake_download):
        model_p, tok_p = _download_onnx_assets("Qdrant/bge-base-en-v1.5-onnx-Q", "model_optimized.onnx")

    assert model_p == "/downloaded/model_optimized.onnx"
    assert tok_p == "/downloaded/tokenizer.json"
    assert calls == [True, False, False]
