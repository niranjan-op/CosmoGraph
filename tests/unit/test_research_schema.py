import json
from contextlib import asynccontextmanager

import pytest
from pydantic import ValidationError

from src.kc.core.llm import register_secret_for_redaction
from src.kc.modules.research import events
from src.kc.modules.research.schema import (
    CriterionResult,
    EvidenceRef,
    Finding,
    FindingsV1,
    Requirement,
    ResearchTask,
    TaskBudget,
)


def _task(**kw):
    base = {
        "task_id": "T1", "objective": "o", "owns": ["R1"], "specialty": "s", "tools": ["search"],
        "budget": TaskBudget(max_tool_calls=4, max_output_tokens=1000), "acceptance_criteria": ["c"],
    }
    return ResearchTask(**{**base, **kw})


def test_task_ids_and_requirement_ids_are_pattern_checked():
    Requirement(id="R12", text="x", source="question")
    for bad in ("r1", "R", "R1a", "1"):
        with pytest.raises(ValidationError):
            Requirement(id=bad, text="x", source="question")
    for bad in ("T", "t1", "TT1", "T1x"):
        with pytest.raises(ValidationError):
            _task(task_id=bad)
    with pytest.raises(ValidationError):
        _task(acceptance_criteria=[])


def test_task_rejects_model_tier_field():
    with pytest.raises(ValidationError):
        _task(model_tier="reasoning")


def test_finding_requires_evidence():
    with pytest.raises(ValidationError):
        Finding(claim="c", requirement="R1", evidence=[], confidence="high")


def test_findings_v1_round_trip():
    f = FindingsV1(
        task_id="T1", status="complete",
        findings=[Finding(claim="c", requirement="R1",
                          evidence=[EvidenceRef(id="e1", quote="q")], confidence="low")],
        criteria=[CriterionResult(criterion="c", met=True)],
    )
    assert FindingsV1.model_validate(json.loads(f.model_dump_json())) == f


@pytest.mark.asyncio
async def test_emit_scrubs_secrets(monkeypatch):
    register_secret_for_redaction("sk-test-secret-123")
    captured = {}

    class FakeSession:
        async def execute(self, stmt, params):
            captured.update(params)

        async def commit(self):
            captured["committed"] = True

    @asynccontextmanager
    async def fake_factory():
        yield FakeSession()

    monkeypatch.setattr(events, "SessionLocal", fake_factory)
    await events.emit("run-1", "note", {"a": "key sk-test-secret-123", "n": [1, {"b": "sk-test-secret-123"}]})
    assert "sk-test-secret-123" not in captured["payload"]
    assert "[REDACTED_KEY]" in captured["payload"]
    assert captured["committed"]
