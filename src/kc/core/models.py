"""Tiered model sets, allowlisted catalog, LangChain chat-model factory, and metered invocation (D029)."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any, Literal, cast

import httpx
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.runnables import Runnable
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_openai import ChatOpenAI
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

from src.kc.core.config import settings
from src.kc.core.llm import call_with_retries, register_secret_for_redaction
from src.kc.modules.chat.byok import BYOKConfigurationError, validate_llm_base_url
from src.kc.modules.usage.budget import (
    assert_not_shutdown_sync,
    consume_global_resource,
    usd_to_micros,
)

Tier = Literal["light", "medium", "reasoning"]
SetName = Literal["nvidia", "gemini"]
ProviderName = Literal["openrouter", "vertex", "gemini_api"]

_SHARED_LLM_HTTP_CLIENTS: dict[int, httpx.AsyncClient] = {}


def _get_shared_llm_http_client() -> httpx.AsyncClient | None:
    """Return a loop-scoped pooled `httpx.AsyncClient` so `ChatOpenAI` reuses TLS/TCP connections
    across turns instead of leaking a fresh client and paying handshake latency per call."""
    try:
        loop_id = id(asyncio.get_running_loop())
    except RuntimeError:
        return None
    client = _SHARED_LLM_HTTP_CLIENTS.get(loop_id)
    if client is None or client.is_closed:
        client = httpx.AsyncClient(
            timeout=httpx.Timeout(120.0, connect=15.0),
            limits=httpx.Limits(max_connections=64, max_keepalive_connections=32, keepalive_expiry=60.0),
        )
        _SHARED_LLM_HTTP_CLIENTS[loop_id] = client
    return client


async def close_shared_llm_http_clients() -> None:
    """Close all pooled LLM `httpx.AsyncClient` instances cleanly during server shutdown."""
    clients = list(_SHARED_LLM_HTTP_CLIENTS.values())
    _SHARED_LLM_HTTP_CLIENTS.clear()
    for client in clients:
        if not client.is_closed:
            try:
                await client.aclose()
            except Exception:  # noqa: BLE001, S110
                pass


@dataclass(frozen=True)
class ModelSpec:
    provider: ProviderName
    model: str
    supports_vision: bool = False


def model_supports_vision(model_id: str | None) -> bool:
    """Return whether `model_id` is configured as a vision-capable model."""
    clean = (model_id or "").strip()
    if not clean:
        return False
    vision_ids: set[str] = {settings.image_model.strip()}
    for tiers in settings.model_sets.values():
        v_id = (tiers.get("vision") or "").strip()
        if v_id:
            vision_ids.add(v_id)
    if clean in vision_ids:
        return True
    low = clean.lower()
    return any(tok in low for tok in ("-vl", "vl:", "vision"))


class ModelNotAllowedError(ValueError):
    """Raised when a managed request specifies a model ID outside the configured catalog."""


def _provider_for_set(set_name: str) -> ProviderName:
    if set_name == "nvidia":
        return "openrouter"
    return "vertex" if settings.google_genai_use_vertexai else "gemini_api"


def active_managed_set() -> SetName:
    """Return the active managed provider set (`nvidia` while Vertex AI / Gemini is disabled)."""
    if "nvidia" in settings.model_sets:
        return "nvidia"
    return "gemini"


def resolve_model(*, tier: Tier | Literal["vision"], set_name: SetName) -> ModelSpec:
    """Resolve `(set_name, tier)` into a concrete `ModelSpec` from `settings.model_sets`."""
    family = settings.model_sets.get(set_name)
    if not family or tier not in family:
        raise KeyError(f"Unknown model set/tier: {set_name!r}/{tier!r}")
    model_id = family[tier]
    return ModelSpec(
        provider=_provider_for_set(set_name),
        model=model_id,
        supports_vision=(tier == "vision" or model_supports_vision(model_id)),
    )


def catalog() -> dict[str, ModelSpec]:
    """Return the allowlisted managed model catalog (`model_id -> ModelSpec`) across all configured sets."""
    out: dict[str, ModelSpec] = {}
    for set_name, tiers in settings.model_sets.items():
        provider = _provider_for_set(set_name)
        vision_id = (tiers.get("vision") or "").strip()
        for tier_name, model_id in tiers.items():
            clean_id = (model_id or "").strip()
            if clean_id and clean_id not in out:
                out[clean_id] = ModelSpec(
                    provider=provider,
                    model=clean_id,
                    supports_vision=(tier_name == "vision" or clean_id == vision_id or model_supports_vision(clean_id)),
                )
    return out


def allowed_models_for_set(set_name: SetName) -> set[str]:
    """Model ids a user may map onto tiers of `set_name`: the set's configured ids plus `model_catalog_extra`."""
    configured = settings.model_sets.get(set_name, {})
    ids = {m.strip() for m in configured.values() if m and m.strip()}
    return ids | set(settings.model_catalog_extra.get(set_name, []))


def build_chat_model(
    spec: ModelSpec,
    *,
    api_key: str | None = None,
    base_url: str | None = None,
    max_output_tokens: int | None = None,
    reasoning: bool = True,
    reasoning_effort: Literal["low", "medium", "high"] | None = None,
    fallback_models: list[str] | None = None,
) -> BaseChatModel:
    """Instantiate a LangChain `BaseChatModel` for `spec`.

    `reasoning=False` disables hidden reasoning on OpenRouter models. Use it for tiny-budget tasks
    (titles, one-line descriptions): reasoning models otherwise spend the whole output budget thinking
    and return empty content (`finish_reason=length`)."""
    if spec.provider == "openrouter":
        clean_key = (api_key if api_key is not None else (settings.openrouter_api_key or "")).strip()
        if not clean_key:
            raise ValueError("OPENROUTER_API_KEY is required for OpenRouter chat models")
        register_secret_for_redaction(clean_key)
        effective_base = (base_url or settings.openrouter_base_url).rstrip("/")
        kwargs: dict[str, Any] = {
            "model": spec.model,
            "base_url": effective_base,
            "api_key": SecretStr(clean_key),
            "timeout": 120.0,
            "max_retries": 0,
        }
        shared_http = _get_shared_llm_http_client()
        if shared_http is not None:
            kwargs["http_async_client"] = shared_http
        if max_output_tokens is not None:
            kwargs["max_tokens"] = int(max_output_tokens)
        extra_body: dict[str, Any] = {}
        if not reasoning:
            extra_body["reasoning"] = {"enabled": False}
        elif reasoning_effort is not None:
            extra_body["reasoning"] = {"effort": reasoning_effort}
        if fallback_models:
            extra_body["models"] = list(fallback_models)  # OpenRouter provider-side fallback on 429
        if extra_body:
            kwargs["extra_body"] = extra_body
        return ChatOpenAI(**kwargs)

    if spec.provider == "vertex":
        clean_vertex_key = (
            api_key
            if api_key is not None
            else (settings.vertex_api_key or settings.google_api_key or settings.gemini_api_key or "")
        ).strip()
        v_kwargs: dict[str, Any] = {
            "model": spec.model,
            "vertexai": True,
        }
        if clean_vertex_key:
            register_secret_for_redaction(clean_vertex_key)
            v_kwargs["api_key"] = SecretStr(clean_vertex_key)
        else:
            v_kwargs["project"] = settings.google_cloud_project
            v_kwargs["location"] = settings.google_cloud_location
        if max_output_tokens is not None:
            v_kwargs["max_output_tokens"] = int(max_output_tokens)
        return ChatGoogleGenerativeAI(**v_kwargs)

    # gemini_api
    clean_gemini_key = (
        api_key if api_key is not None else (settings.gemini_api_key or settings.google_api_key or "")
    ).strip()
    if clean_gemini_key:
        register_secret_for_redaction(clean_gemini_key)
    g_kwargs: dict[str, Any] = {"model": spec.model}
    if clean_gemini_key:
        g_kwargs["api_key"] = SecretStr(clean_gemini_key)
    if base_url:
        g_kwargs["base_url"] = base_url.rstrip("/")
    if max_output_tokens is not None:
        g_kwargs["max_output_tokens"] = int(max_output_tokens)
    return ChatGoogleGenerativeAI(**g_kwargs)


def chat_model_for_request(
    *,
    mode: Literal["managed", "byok"] = "managed",
    model: str | None = None,
    byok_api_key: str | None = None,
    base_url: str | None = None,
    tier: Tier = "light",
    max_output_tokens: int | None = None,
    reasoning: bool = True,
    reasoning_effort: Literal["low", "medium", "high"] | None = None,
) -> tuple[BaseChatModel, str]:
    """Build the request-scoped chat model and return `(chat_model, resolved_model_id)`.

    - In `managed` mode: defaults to `(active_managed_set(), tier)`; explicit `model` must exist in `catalog()`.
    - In `byok` mode: requires a non-empty `byok_api_key`, validates `base_url` against `ALLOWED_LLM_HOSTS`,
      scrubs the key from logs, and allows any model ID on the user's own key.
    """
    requested = (model or "").strip()

    if mode == "byok":
        clean_key = (byok_api_key or "").strip()
        if not clean_key:
            raise BYOKConfigurationError(
                "BYOK mode requires a non-empty X-LLM-Api-Key header and will not fall back to the managed key."
            )
        register_secret_for_redaction(clean_key)
        clean_base_url = validate_llm_base_url(base_url)
        is_openrouter = clean_key.startswith("sk-or-") or bool(
            clean_base_url and "openrouter.ai" in clean_base_url.lower()
        )
        if is_openrouter:
            default_family = settings.model_sets.get("nvidia") or next(iter(settings.model_sets.values()), {})
            model_id = requested or default_family.get(tier) or settings.chat_model
            spec = ModelSpec("openrouter", model_id, supports_vision=model_supports_vision(model_id))
            return (
                build_chat_model(
                    spec,
                    api_key=clean_key,
                    base_url=clean_base_url or settings.openrouter_base_url,
                    max_output_tokens=max_output_tokens,
                    reasoning=reasoning,
                    reasoning_effort=reasoning_effort,
                ),
                model_id,
            )
        model_id = requested or settings.model_sets.get("gemini", {}).get(tier) or settings.chat_model
        provider: ProviderName = "vertex" if clean_key.startswith("AQ.") else "gemini_api"
        spec = ModelSpec(provider, model_id, supports_vision=model_supports_vision(model_id))
        return (
            build_chat_model(
                spec,
                api_key=clean_key,
                base_url=clean_base_url,
                max_output_tokens=max_output_tokens,
                reasoning=reasoning,
                reasoning_effort=reasoning_effort,
            ),
            model_id,
        )

    if requested:
        allowed = catalog()
        if requested not in allowed:
            raise ModelNotAllowedError(
                f"Model {requested!r} is not in the managed model catalog. Allowed: {sorted(allowed)}"
            )
        spec = allowed[requested]
    else:
        spec = resolve_model(tier=tier, set_name=active_managed_set())

    fallback_models: list[str] | None = None
    if spec.provider == "openrouter":
        # OpenRouter native server-side failover on 429/502/503 (up to 3 models: primary + 2 fallbacks)
        candidates: list[str] = [spec.model]
        for set_tiers in settings.model_sets.values():
            for tier_key in ("medium", "light", "reasoning"):
                m_id = (set_tiers.get(tier_key) or "").strip()
                if m_id and m_id not in candidates:
                    candidates.append(m_id)
        if len(candidates) > 1:
            fallback_models = candidates[:3]

    return (
        build_chat_model(
            spec,
            max_output_tokens=max_output_tokens,
            reasoning=reasoning,
            reasoning_effort=reasoning_effort,
            fallback_models=fallback_models,
        ),
        spec.model,
    )


def extract_message_usage_tokens(msg: Any) -> tuple[int, int]:
    """Extract `(input_tokens, output_tokens)` from a LangChain `AIMessage`."""
    meta = getattr(msg, "usage_metadata", None)
    if isinstance(meta, dict):
        in_tok = int(meta.get("input_tokens") or meta.get("prompt_tokens") or 0)
        out_tok = int(meta.get("output_tokens") or meta.get("completion_tokens") or 0)
        return in_tok, out_tok
    resp_meta = getattr(msg, "response_metadata", None)
    if isinstance(resp_meta, dict):
        tu = resp_meta.get("token_usage") or resp_meta.get("usage_metadata") or {}
        if isinstance(tu, dict):
            in_tok = int(tu.get("prompt_tokens") or tu.get("input_tokens") or 0)
            out_tok = int(tu.get("completion_tokens") or tu.get("output_tokens") or 0)
            return in_tok, out_tok
    return 0, 0


def message_text(msg: Any) -> str:
    """Normalize a LangChain message's `.content` (str or list of content parts) into plain text."""
    content = getattr(msg, "content", "")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and item.get("type") == "text":
                parts.append(str(item.get("text") or ""))
        return "".join(parts)
    return str(content or "")


async def ainvoke_metered(
    model: BaseChatModel | Runnable[Any, Any],
    messages: list[BaseMessage],
    *,
    session: AsyncSession | None = None,
    meter_standalone: bool = False,
) -> AIMessage:
    """Invoke a LangChain chat model under concurrency/retry guards and optional global metering.

    When `session` is provided, meters within that session. When `session` is None and
    `meter_standalone=True` (e.g. parallel LangGraph sub-agents), calls `consume_global_resource(None, ...)`
    which uses its own short concurrency-safe DB session.
    """
    assert_not_shutdown_sync()
    if session is not None or meter_standalone:
        # On live AsyncSession instances, meter in a standalone short-lived transaction so
        # `usage` row locks and QueuePool connections are never held across slow LLM HTTP calls.
        meter_sess = None if isinstance(session, AsyncSession) else session
        await consume_global_resource(
            meter_sess,
            kind="llm_call",
            amount=1,
            cap=settings.global_daily_llm_calls,
            cost_micros=usd_to_micros(settings.llm_min_cost_per_call_usd),
        )
    result = await call_with_retries(lambda: model.ainvoke(messages))
    return cast(AIMessage, result)
