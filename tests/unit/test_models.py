"""Tests for tiered model sets, catalog allowlist, chat-model factory, and metered invocation."""
from __future__ import annotations

from typing import Any

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_openai import ChatOpenAI

from src.kc.core import models as models_mod
from src.kc.core.config import settings
from src.kc.core.llm import clear_redacted_secrets_for_tests, scrub_secrets
from src.kc.core.models import (
    ModelNotAllowedError,
    ModelSpec,
    active_managed_set,
    ainvoke_metered,
    catalog,
    chat_model_for_request,
    resolve_model,
)
from src.kc.modules.chat.byok import BYOKConfigurationError


class _MiniScriptedChatModel(BaseChatModel):
    reply: AIMessage

    @property
    def _llm_type(self) -> str:
        return "mini-scripted"

    def _generate(self, messages: list[BaseMessage], stop=None, run_manager=None, **kwargs: Any) -> ChatResult:
        return ChatResult(generations=[ChatGeneration(message=self.reply)])

    async def _agenerate(self, messages: list[BaseMessage], stop=None, run_manager=None, **kwargs: Any) -> ChatResult:
        return ChatResult(generations=[ChatGeneration(message=self.reply)])


def test_resolve_model_maps_tier_and_set(monkeypatch):
    monkeypatch.setattr(settings, "google_genai_use_vertexai", True)
    assert resolve_model(tier="light", set_name="nvidia") == ModelSpec(
        "openrouter", settings.model_sets["nvidia"]["light"]
    )
    assert resolve_model(tier="vision", set_name="nvidia") == ModelSpec(
        "openrouter", settings.model_sets["nvidia"]["vision"], supports_vision=True
    )
    assert resolve_model(tier="reasoning", set_name="gemini") == ModelSpec(
        "vertex", settings.model_sets["gemini"]["reasoning"]
    )
    monkeypatch.setattr(settings, "google_genai_use_vertexai", False)
    assert resolve_model(tier="light", set_name="gemini") == ModelSpec(
        "gemini_api", settings.model_sets["gemini"]["light"]
    )


def test_active_set_follows_openrouter_key(monkeypatch):
    monkeypatch.setattr(settings, "openrouter_api_key", "sk-or-managed-key")
    assert active_managed_set() == "nvidia"
    monkeypatch.setattr(settings, "openrouter_api_key", None)
    assert active_managed_set() == "gemini"
    monkeypatch.setattr(settings, "openrouter_api_key", "   ")
    assert active_managed_set() == "gemini"


def test_managed_rejects_model_outside_catalog(monkeypatch):
    monkeypatch.setattr(settings, "openrouter_api_key", "sk-or-managed-key")
    with pytest.raises(ModelNotAllowedError):
        chat_model_for_request(
            mode="managed",
            model="openai/gpt-5",
            byok_api_key=None,
            base_url=None,
        )


def test_managed_default_is_active_set_light(monkeypatch):
    monkeypatch.setattr(settings, "openrouter_api_key", "sk-or-managed-key")
    model, model_id = chat_model_for_request(
        mode="managed",
        model=None,
        byok_api_key=None,
        base_url=None,
    )
    assert model_id == settings.model_sets[active_managed_set()]["light"]
    assert isinstance(model, ChatOpenAI)
    assert model_id in catalog()


def test_byok_requires_key():
    with pytest.raises(BYOKConfigurationError):
        chat_model_for_request(
            mode="byok",
            model="any/model",
            byok_api_key="",
            base_url=None,
        )


def test_byok_openrouter_key_builds_openai_client():
    clear_redacted_secrets_for_tests()
    try:
        model, model_id = chat_model_for_request(
            mode="byok",
            model="any/model",
            byok_api_key="sk-or-test",
            base_url=None,
        )
        assert isinstance(model, ChatOpenAI)
        assert model.openai_api_base == settings.openrouter_base_url
        assert model_id == "any/model"
        assert scrub_secrets("leaked sk-or-test token") == "leaked [REDACTED_KEY] token"
    finally:
        clear_redacted_secrets_for_tests()


def test_byok_disallowed_host_rejected():
    with pytest.raises(BYOKConfigurationError):
        chat_model_for_request(
            mode="byok",
            model="any/model",
            byok_api_key="sk-or-test",
            base_url="https://evil.example",
        )


async def test_ainvoke_metered_consumes_global_llm_call(monkeypatch):
    recorded: list[dict[str, Any]] = []

    async def fake_consume(session, *, kind: str, amount: int = 1, cap: int | None = None, cost_micros: int = 0):
        recorded.append({"session": session, "kind": kind, "amount": amount, "cap": cap, "cost_micros": cost_micros})

    monkeypatch.setattr(models_mod, "consume_global_resource", fake_consume)
    fake_session = object()
    scripted = _MiniScriptedChatModel(reply=AIMessage(content="hello"))

    res = await ainvoke_metered(scripted, [HumanMessage(content="hi")], session=fake_session)  # type: ignore[arg-type]

    assert res.content == "hello"
    assert len(recorded) == 1
    assert recorded[0]["session"] is fake_session
    assert recorded[0]["kind"] == "llm_call"
    assert recorded[0]["amount"] == 1
    assert recorded[0]["cap"] == settings.global_daily_llm_calls


async def test_extractor_and_images_work_without_gemini_key(monkeypatch):
    from langchain_openai import ChatOpenAI

    from src.kc.core import llm as llm_mod
    from src.kc.modules.graph import extractor
    from src.kc.modules.ingestion import images

    monkeypatch.setattr(settings, "openrouter_api_key", "sk-or-only-key")
    monkeypatch.setattr(settings, "gemini_api_key", None)
    monkeypatch.setattr(settings, "google_api_key", None)
    monkeypatch.setattr(settings, "google_genai_use_vertexai", False)

    def fail_gemini():
        raise AssertionError("google.genai client must not be constructed when OpenRouter is active")

    monkeypatch.setattr(llm_mod, "client", fail_gemini)

    built_models: list[tuple[str, Any]] = []
    real_build = models_mod.build_chat_model

    def spy_build(spec, **kw):
        m = real_build(spec, **kw)
        built_models.append((spec.provider, m))
        return m

    monkeypatch.setattr(extractor, "build_chat_model", spy_build)
    monkeypatch.setattr(images, "build_chat_model", spy_build)

    ext_model = extractor._build_extractor_model()
    img_model = images._build_vision_model()

    assert isinstance(ext_model, ChatOpenAI)
    assert isinstance(img_model, ChatOpenAI)
    assert all(prov == "openrouter" for prov, _ in built_models)


async def test_image_description_uses_structured_output(monkeypatch):
    from src.kc.modules.ingestion import images
    from tests.unit.fakes import ScriptedChatModel

    scripted = ScriptedChatModel(
        responses=[
            images.ImageLabel(
                doc_kind="architecture_diagram",
                description="API Gateway connects to Cloud SQL.",
                mermaid="flowchart LR\n  API --> DB",
            )
        ]
    )
    monkeypatch.setattr(images, "_build_vision_model", lambda: scripted)

    label = await images.describe_image(b"\x89PNG", "image/png", "arch.png")

    assert scripted.structured_schema is images.ImageLabel
    assert label.doc_kind == "architecture_diagram"
    assert label.description == "API Gateway connects to Cloud SQL."
    assert label.mermaid == "flowchart LR\n  API --> DB"


async def test_title_uses_light_tier(monkeypatch):
    from src.kc.modules.chat import titles
    from tests.unit.fakes import ScriptedChatModel

    seen_tiers: list[str] = []
    real_resolve = models_mod.resolve_model

    def spy_resolve(*, tier, set_name):
        seen_tiers.append(tier)
        return real_resolve(tier=tier, set_name=set_name)

    scripted = ScriptedChatModel(responses=[AIMessage(content="Database Migration Strategy")])
    monkeypatch.setattr(titles, "resolve_model", spy_resolve)
    monkeypatch.setattr(titles, "build_chat_model", lambda spec, **kw: scripted)
    monkeypatch.setattr(titles, "reserve_managed_llm_call", lambda session=None: _async_zero())

    out = await titles.generate_conversation_title(
        user_query="How should we migrate our database to Cloud SQL?",
        assistant_answer="Use logical replication...",
    )

    assert seen_tiers == ["light"]
    assert out == "Database Migration Strategy"


async def _async_zero():
    return 0


def test_reasoning_off_sets_openrouter_extra_body():
    from src.kc.core.models import ModelSpec, build_chat_model

    m = build_chat_model(ModelSpec("openrouter", "nvidia/x:free"), api_key="sk-or-test", max_output_tokens=28, reasoning=False)
    assert m.extra_body == {"reasoning": {"enabled": False}}
    m_default = build_chat_model(ModelSpec("openrouter", "nvidia/x:free"), api_key="sk-or-test")
    assert not m_default.extra_body


def test_vertex_express_api_key_used_and_redacted(monkeypatch):
    from langchain_google_genai import ChatGoogleGenerativeAI

    from src.kc.core import llm as llm_mod
    from src.kc.core.models import ModelSpec, build_chat_model

    clear_redacted_secrets_for_tests()
    llm_mod.client.cache_clear()
    try:
        monkeypatch.setattr(settings, "google_genai_use_vertexai", True)
        monkeypatch.setattr(settings, "vertex_api_key", "AQ.test-vertex-express-key")
        monkeypatch.setattr(settings, "google_cloud_project", "ignored-when-api-key")
        monkeypatch.setattr(settings, "google_cloud_location", "us-central1")

        m = build_chat_model(ModelSpec("vertex", "gemini-3.1-flash-lite"))
        assert isinstance(m, ChatGoogleGenerativeAI)
        assert m.vertexai is True
        assert m.project is None
        assert m.location is None
        assert scrub_secrets("err AQ.test-vertex-express-key") == "err [REDACTED_KEY]"

        c = llm_mod.client()
        assert c._api_client.vertexai is True
        assert c._api_client.api_key == "AQ.test-vertex-express-key"

        byok_m, byok_id = chat_model_for_request(
            mode="byok",
            model="gemini-3.8-flash",
            byok_api_key="AQ.byok-vertex-key-999",
            base_url=None,
        )
        assert isinstance(byok_m, ChatGoogleGenerativeAI)
        assert byok_m.vertexai is True
        assert byok_id == "gemini-3.8-flash"
        assert scrub_secrets("err AQ.byok-vertex-key-999") == "err [REDACTED_KEY]"
    finally:
        llm_mod.client.cache_clear()
        clear_redacted_secrets_for_tests()
