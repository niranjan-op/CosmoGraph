import pytest
from fastapi.testclient import TestClient
from langchain_openai import ChatOpenAI

import main
from main import app
from src.kc.core.auth import get_current_user
from src.kc.core.db import get_session
from src.kc.core.models import allowed_models_for_set
from src.kc.modules.research import policy
from src.kc.modules.research.policy import (
    STEP_TIERS,
    load_user_tier_map,
    model_for_step,
)

NV = {"light": "L", "medium": "M", "reasoning": "R"}


def test_step_tiers_policy_table():
    assert STEP_TIERS == {
        "analyse": "reasoning", "clarify": "reasoning", "requirements": "reasoning",
        "plan": "reasoning", "assess": "reasoning", "report": "reasoning",
        "subagent": "medium", "subagent_escalated": "reasoning",
        "plan_qa": "light", "verify": "light", "summarize": "light",
    }


class _Rows:
    def __init__(self, rows):
        self._rows = rows

    def mappings(self):
        return self

    def all(self):
        return self._rows


class _Session:
    def __init__(self, rows=()):
        self.rows = list(rows)

    async def execute(self, stmt, params=None):
        return _Rows(self.rows)

    async def commit(self):
        pass


@pytest.mark.asyncio
async def test_user_override_applied():
    s = _Session([{"tier": "medium", "model": "custom-m"}])
    out = await load_user_tier_map(s, user_uuid="u", set_name="gemini")
    assert out["medium"] == "custom-m"
    assert out["light"] == main.settings.model_sets["gemini"]["light"]


def test_put_rejects_model_outside_set():
    session = _Session()

    async def _sess():
        yield session

    app.dependency_overrides[get_current_user] = lambda: {"user_uuid": "u1"}
    app.dependency_overrides[get_session] = _sess
    try:
        c = TestClient(app)
        assert c.put("/me/model-sets/gemini", json={"light": "not-a-real-model"}).status_code == 422
        assert c.put("/me/model-sets/gemini", json={"bogus": "x"}).status_code == 422
        assert c.put("/me/model-sets/nope", json={}).status_code == 422
        ok = min(allowed_models_for_set("gemini"))
        assert c.put("/me/model-sets/gemini", json={"light": ok}).status_code == 200
        assert c.get("/me/model-sets").status_code == 200
        assert c.delete("/me/model-sets/gemini").json() == {"deleted": True}
    finally:
        app.dependency_overrides.clear()


def test_byok_uses_single_model_for_all_steps(monkeypatch):
    calls = []

    def fake(**kw):
        calls.append(kw)
        return object(), "m"

    monkeypatch.setattr(policy, "chat_model_for_request", fake)
    for step in STEP_TIERS:
        model_for_step(step, tier_map=NV, set_name="nvidia", mode="byok", byok_model="mine",
                       byok_api_key="k", base_url=None)
    assert len(calls) == len(STEP_TIERS)
    assert {c["model"] for c in calls} == {"mine"} and all(c["mode"] == "byok" for c in calls)


def test_openrouter_fallback_models_excludes_self_and_lower_tiers(monkeypatch):
    monkeypatch.setattr(main.settings, "openrouter_api_key", "sk-or-x")
    kw = {"set_name": "nvidia", "mode": "managed", "byok_model": None, "byok_api_key": None, "base_url": None}
    m = model_for_step("subagent", tier_map=NV, **kw)
    assert isinstance(m, ChatOpenAI) and m.model_name == "M"
    assert m.extra_body == {"models": ["R"]}
    assert model_for_step("verify", tier_map=NV, **kw).extra_body == {"models": ["M", "R"]}
    assert model_for_step("plan", tier_map=NV, **kw).extra_body is None


def test_model_for_step_reasoning_false_passthrough(monkeypatch):
    monkeypatch.setattr(main.settings, "openrouter_api_key", "sk-or-x")
    kw = {"set_name": "nvidia", "mode": "managed", "byok_model": None, "byok_api_key": None, "base_url": None}
    m = model_for_step("plan_qa", tier_map=NV, reasoning=False, **kw)
    assert isinstance(m, ChatOpenAI)
    assert m.extra_body is not None
    assert m.extra_body.get("reasoning") == {"enabled": False}
    assert m.extra_body.get("models") == ["M", "R"]


def test_models_catalog_requires_auth():
    session = _Session()

    async def _sess():
        yield session

    app.dependency_overrides.clear()
    app.dependency_overrides[get_session] = _sess
    try:
        c = TestClient(app)
        resp = c.get("/models/catalog")
        assert resp.status_code in (401, 403)
    finally:
        app.dependency_overrides.clear()


def test_models_catalog_returns_allowed_models_and_extras(monkeypatch):
    app.dependency_overrides[get_current_user] = lambda: {"user_uuid": "u1"}
    monkeypatch.setattr(
        main.settings,
        "model_catalog_extra",
        {"nvidia": ["nvidia/extra-beta:free"], "gemini": ["gemini-2.5-flash-extra"]},
    )
    try:
        c = TestClient(app)
        resp = c.get("/models/catalog")
        assert resp.status_code == 200
        body = resp.json()
        assert set(body.keys()) == {"nvidia", "gemini"}
        for set_name in ("nvidia", "gemini"):
            expected = sorted(allowed_models_for_set(set_name))
            assert body[set_name] == {
                "light": expected,
                "medium": expected,
                "reasoning": expected,
            }
        assert "nvidia/extra-beta:free" in body["nvidia"]["light"]
        assert "nvidia/extra-beta:free" not in body["gemini"]["light"]
        assert "gemini-2.5-flash-extra" in body["gemini"]["reasoning"]
        assert "gemini-2.5-flash-extra" not in body["nvidia"]["reasoning"]
    finally:
        app.dependency_overrides.clear()
