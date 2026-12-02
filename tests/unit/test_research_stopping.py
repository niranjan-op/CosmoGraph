from src.kc.core.config import settings
from src.kc.modules.research.schema import (
    CriterionResult,
    EvidenceRef,
    Finding,
    FindingsV1,
    Requirement,
    ResearchTask,
    TaskBudget,
)
from src.kc.modules.research.stopping import assess

REQS = [Requirement(id="R1", text="q", source="question"), Requirement(id="R2", text="q", source="question")]


def f(req, verified=True):
    return Finding(claim="c", requirement=req, evidence=[EvidenceRef(id="a", quote="q")], confidence="high",
                   verified=verified)


def task(status="complete"):
    return ResearchTask(task_id="T1", objective="o", owns=["R1"], specialty="s", tools=["search"],
                        budget=TaskBudget(max_tool_calls=1, max_output_tokens=1), acceptance_criteria=["a"],
                        status=status)


def run(findings, **kw):
    args = {"wave": 1, "new_verified_this_wave": 5, "llm_calls_used": 0}
    args.update(kw)
    return assess(REQS, [task()], findings, **args)


def test_assess_satisfied():
    d = run([f("R1"), f("R2")])
    assert d.done and d.reason == "satisfied" and d.unmet == []


def test_assess_continue_when_requirement_unmet_and_progress():
    d = run([f("R1"), f("R2", verified=False)])
    assert not d.done and d.reason == "continue" and d.unmet == ["R2"]


def test_assess_stops_on_no_progress():
    assert run([f("R1")], new_verified_this_wave=0).reason == "no_progress"


def test_assess_stops_on_max_waves():
    assert run([f("R1")], wave=settings.research_max_waves).reason == "max_waves"


def test_assess_stops_on_budget():
    assert run([f("R1")], llm_calls_used=settings.research_max_llm_calls_per_run).reason == "budget"


def test_open_conflict_prevents_satisfied():
    d = run([f("R1"), f("R2")], open_conflicts=["A vs B"])
    assert not d.done and d.conflicts == ["A vs B"]


def test_unmet_criterion_prevents_satisfied():
    res = {"T1": FindingsV1(task_id="T1", status="complete", findings=[],
                            criteria=[CriterionResult(criterion="a", met=False)])}
    assert not run([f("R1"), f("R2")], results=res).done
