"""OpenRouter adapter exposing the subset of the google-genai Interactions surface the app uses.

Call sites invoke `client.aio.interactions.create(model=, system_instruction=, input=, tools=,
response_format=, ...)` and read `.outputs`, `.output_text` and `.usage`. This adapter translates
those calls to OpenRouter's OpenAI-compatible Chat Completions API so reasoning-heavy paths
(chat agent, query rewrite, deep research) can run on OpenRouter models without touching callers.

Structured output: many OpenRouter models (including free variants) do not support
`response_format`, so the JSON schema is put in the system prompt and the JSON object is
extracted from the reply. Callers still validate it with Pydantic.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from types import SimpleNamespace
from typing import Any

import httpx

from src.kc.modules.usage.budget import assert_not_shutdown_sync

logger = logging.getLogger(__name__)

_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)

FREE_MODEL_FALLBACKS: tuple[str, ...] = (
    "nvidia/nemotron-3.5-lightning:free",
    "nvidia/nemotron-3.5-super-vl:free",
    "nvidia/nemotron-3-ultra-550b-a55b:free",
    "baidu/ernie-5.5-flash-preview:free",
)


def _rate_limit_user_message(model_name: str) -> str:
    return (
        f"{model_name} is temporarily rate-limited upstream on OpenRouter's shared free pool. "
        "Please switch to another model or retry in a few moments."
    )


def _build_reasoning_payload(effort: str | None) -> dict[str, Any] | None:
    if effort is None:
        return None
    clean = effort.strip().lower()
    if clean in ("none", "low"):
        return {"enabled": False}
    if clean == "medium":
        return {"effort": "low", "exclude": True}
    if clean == "high":
        return {"effort": "medium", "exclude": True}
    return {"effort": clean, "exclude": True}


class OpenRouterError(RuntimeError):
    """Non-2xx OpenRouter response. The status code is kept in the message so
    `call_with_retries` treats 429/503 as transient."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        user_message: str | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.user_message = user_message


def _to_chat_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": t["name"],
                "description": t.get("description", ""),
                "parameters": t.get("parameters") or {"type": "object", "properties": {}},
            },
        }
        for t in tools
    ]


def _input_to_text(input_items: Any) -> str:
    if isinstance(input_items, str):
        return input_items
    parts = [str(item.get("text", "")) for item in input_items or [] if item.get("type") == "text"]
    return "\n\n".join(p for p in parts if p)


def extract_json_object(text: str) -> str:
    """Return the JSON object embedded in a model reply (fenced or bare), else the stripped text."""
    candidate = text.strip()
    fence = _FENCE_RE.search(candidate)
    if fence:
        candidate = fence.group(1).strip()
    start, end = candidate.find("{"), candidate.rfind("}")
    if start != -1 and end > start:
        return candidate[start : end + 1]
    return candidate


class _Interactions:
    def __init__(self, owner: OpenRouterClient) -> None:
        self._owner = owner

    async def create(
        self,
        *,
        model: str,
        input: Any,
        system_instruction: str | None = None,
        tools: list[dict[str, Any]] | None = None,
        response_format: dict[str, Any] | None = None,
        generation_config: dict[str, Any] | None = None,
        **_ignored: Any,  # store/stream are genai-specific
    ) -> SimpleNamespace:
        assert_not_shutdown_sync()
        owner = self._owner
        # Callers may pass Gemini model IDs (UI default, stored plans); OpenRouter IDs contain "/".
        resolved_model = model if model and "/" in model else owner.default_model

        system_text = system_instruction or ""
        schema = (response_format or {}).get("schema")
        if schema:
            system_text += (
                "\n\n<output_format>\nReturn ONLY one JSON object that conforms to this JSON Schema. "
                "No prose, no markdown fences.\n"
                f"{json.dumps(schema)}\n</output_format>"
            )

        messages: list[dict[str, Any]] = []
        if system_text:
            messages.append({"role": "system", "content": system_text})
        messages.append({"role": "user", "content": _input_to_text(input)})

        payload: dict[str, Any] = {"model": resolved_model, "messages": messages}
        max_tokens = (generation_config or {}).get("max_output_tokens")
        if max_tokens:
            payload["max_tokens"] = int(max_tokens)
        eff = (generation_config or {}).get("reasoning_effort") or owner.reasoning_effort
        reasoning_cfg = _build_reasoning_payload(eff)
        if reasoning_cfg is not None:
            payload["reasoning"] = reasoning_cfg
        if tools:
            payload["tools"] = _to_chat_tools(tools)
            payload["tool_choice"] = "auto"

        candidate_models = [resolved_model]
        if resolved_model.endswith(":free"):
            candidate_models.extend([m for m in FREE_MODEL_FALLBACKS if m != resolved_model][:2])

        data: dict[str, Any] = {}
        active_model = resolved_model
        for idx, candidate_model in enumerate(candidate_models):
            attempt_payload = dict(payload)
            attempt_payload["model"] = candidate_model
            has_fallback = idx < len(candidate_models) - 1
            if idx > 0:
                attempt_payload["reasoning"] = {"enabled": False}
                if isinstance(attempt_payload.get("max_tokens"), int) and attempt_payload["max_tokens"] > 8192:
                    attempt_payload["max_tokens"] = 8192
            attempt_timeout = (
                min(owner.timeout_seconds, 40.0)
                if idx == 0 and candidate_model == "nvidia/nemotron-3-ultra-550b-a55b:free" and has_fallback
                else owner.timeout_seconds
            )
            try:
                async with httpx.AsyncClient(timeout=attempt_timeout) as http:
                    # Enforce a total wall-clock cap; OpenRouter's 3s whitespace keepalives reset httpx's read timer.
                    resp = await asyncio.wait_for(
                        http.post(
                            f"{owner.base_url}/chat/completions",
                            headers={
                                "Authorization": f"Bearer {owner.api_key}",
                                "Content-Type": "application/json",
                                "X-Title": "CosmoGraph",
                            },
                            json=attempt_payload,
                        ),
                        timeout=attempt_timeout,
                    )
            except TimeoutError as exc:
                if has_fallback:
                    logger.warning(
                        "OpenRouter model %s timed out after %.0fs; falling back to %s",
                        candidate_model,
                        attempt_timeout,
                        candidate_models[idx + 1],
                    )
                    continue
                if resolved_model.endswith(":free"):
                    raise OpenRouterError(
                        f"OpenRouter timeout on {resolved_model} (and fallbacks)",
                        status_code=504,
                        user_message=(
                            f"{resolved_model} took too long to respond on OpenRouter's free pool. "
                            "Try Nemotron 3.5 Lightning or set Reasoning Effort to Low."
                        ),
                    ) from exc
                raise

            if resp.status_code in (429, 503) and has_fallback:
                logger.warning(
                    "OpenRouter model %s returned HTTP %s; falling back to %s",
                    candidate_model,
                    resp.status_code,
                    candidate_models[idx + 1],
                )
                continue
            if resp.status_code >= 400:
                user_msg = _rate_limit_user_message(resolved_model) if resp.status_code == 429 else None
                raise OpenRouterError(
                    f"OpenRouter HTTP {resp.status_code}: {resp.text[:500]}",
                    status_code=resp.status_code,
                    user_message=user_msg,
                )
            data = resp.json()
            if data.get("error"):
                err = data["error"]
                err_code = err.get("code")
                if err_code in (429, 503, "429", "503") and has_fallback:
                    logger.warning(
                        "OpenRouter model %s returned error %s; falling back to %s",
                        candidate_model,
                        err_code,
                        candidate_models[idx + 1],
                    )
                    continue
                parsed_code = int(err_code) if str(err_code).isdigit() else 502
                user_msg = (
                    _rate_limit_user_message(resolved_model)
                    if parsed_code == 429
                    else str(err.get("message") or "OpenRouter provider error")
                )
                raise OpenRouterError(
                    f"OpenRouter error {err_code}: {err.get('message')}",
                    status_code=parsed_code,
                    user_message=user_msg,
                )
            raw_choices = data.get("choices") or []
            raw_msg = (raw_choices[0].get("message") or {}) if raw_choices else {}
            if not (raw_msg.get("content") or "").strip() and not (raw_msg.get("tool_calls") or []) and has_fallback:
                logger.warning(
                    "OpenRouter model %s returned empty content; falling back to %s",
                    candidate_model,
                    candidate_models[idx + 1],
                )
                continue
            active_model = candidate_model
            break

        choices = data.get("choices") or []
        if not choices:
            raise OpenRouterError(f"OpenRouter returned no choices: {str(data)[:300]}")
        message = choices[0].get("message") or {}
        text = message.get("content") or ""
        if schema and text:
            text = extract_json_object(text)

        outputs: list[SimpleNamespace] = [
            SimpleNamespace(
                type="function_call",
                name=(call.get("function") or {}).get("name", ""),
                arguments=(call.get("function") or {}).get("arguments") or "{}",
            )
            for call in message.get("tool_calls") or []
        ]
        if text:
            outputs.append(SimpleNamespace(type="text", text=text))

        usage = data.get("usage") or {}
        return SimpleNamespace(
            outputs=outputs,
            output_text=text,
            model=data.get("model", active_model),
            usage=SimpleNamespace(
                input_tokens=int(usage.get("prompt_tokens") or 0),
                output_tokens=int(usage.get("completion_tokens") or 0),
            ),
        )


class OpenRouterClient:
    """Drop-in for `genai.Client` on the `client.aio.interactions.create` path."""

    def __init__(
        self,
        *,
        api_key: str,
        default_model: str,
        base_url: str = "https://openrouter.ai/api/v1",
        reasoning_effort: str | None = "medium",
        timeout_seconds: float = 65.0,
    ) -> None:
        self.api_key = api_key
        self.default_model = default_model
        self.base_url = base_url.rstrip("/")
        self.reasoning_effort = reasoning_effort
        self.timeout_seconds = timeout_seconds
        self.aio = SimpleNamespace(interactions=_Interactions(self))
