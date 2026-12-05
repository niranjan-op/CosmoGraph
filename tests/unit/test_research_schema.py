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


def test_findings_v1_coerces_json_strings_null_lists_and_default_fields():
    raw = {
        "task_id": "T2",
        "status": "complete",
        "findings": json.dumps(
            [
                {
                    "claim": "ProofPath uses BKT.",
                    "requirement": "R3",
                    "evidence": [{"id": "n1", "quote": "Bayesian Knowledge Tracing"}],
                }
            ]
        ),
        "criteria": json.dumps([{"criterion": "Extract architecture", "met": True, "note": None}]),
        "gaps": "- Missing latency target\n- Missing SLA",
        "conflicts": None,
        "suggested_followups": json.dumps(["Verify SLA with stakeholders"]),
    }
    parsed = FindingsV1.model_validate(raw)
    assert len(parsed.findings) == 1
    assert parsed.findings[0].confidence == "medium"
    assert len(parsed.criteria) == 1
    assert parsed.criteria[0].note == ""
    assert parsed.gaps == ["Missing latency target", "Missing SLA"]
    assert parsed.conflicts == []
    assert parsed.suggested_followups == ["Verify SLA with stakeholders"]

    # Omitted criteria defaults to empty list (seen on Nvidia Suite T4)
    minimal = FindingsV1.model_validate({"task_id": "T4", "status": "partial", "findings": "[]"})
    assert minimal.criteria == []
    assert minimal.findings == []


def test_finding_normalizes_descriptive_requirement_id():
    f1 = Finding(
        claim="SkillGraph-Align aligns student and job profiles.",
        requirement="R11 - skill graph alignment methodologies",
        evidence=[EvidenceRef(id="c1", quote="multi-source profile alignment")],
        confidence="high",
    )
    f2 = Finding(
        claim="Coverage check.",
        requirement="[r3]: Scope management",
        evidence=[EvidenceRef(id="c1", quote="scope")],
        confidence="medium",
    )
    assert f1.requirement == "R11"
    assert f2.requirement == "R3"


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


def test_findings_v1_coerces_json_strings_with_trailing_tool_tags_and_raw_newlines():
    """Shapes seen in run c482b49a: the model leaked `</parameter=...>` after the JSON array and put
    raw newlines inside string values. Both made strict json.loads fail, so 5/6 sub-agents escalated."""
    finding = '{"claim": "ProofPath tracks\nskill mastery.", "requirement": "R3", "evidence": [{"id": "n1", "quote": "BKT"}]}'
    raw = {
        "task_id": "T1",
        "status": "complete",
        "findings": f"[{finding}]\n</parameter=findings>",
        "criteria": '[{"criterion": "Validation\ncriteria defined", "met": true}]\n</parameter=criteria>',
        "gaps": '["Missing SLA"]</parameter=gaps>',
    }
    parsed = FindingsV1.model_validate(raw)
    assert len(parsed.findings) == 1
    assert parsed.findings[0].claim == "ProofPath tracks\nskill mastery."
    assert parsed.criteria[0].met is True
    assert parsed.gaps == ["Missing SLA"]
