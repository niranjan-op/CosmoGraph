from src.kc.core.config import settings
from src.kc.modules.research.schema import Requirement, ResearchTask, TaskBudget
from src.kc.modules.research.validation import ready_tasks, validate_plan

TOOLS = {"search", "read"}


def req(i):
    return Requirement(id=f"R{i}", text="q", source="question")


def task(i, owns, deps=(), reads=(), tools=("search",), calls=5, status="pending"):
    return ResearchTask(
        task_id=f"T{i}", objective="o", owns=list(owns), reads=list(reads), depends_on=list(deps),
        specialty="s", tools=list(tools), budget=TaskBudget(max_tool_calls=calls, max_output_tokens=100),
        acceptance_criteria=["c"], status=status,
    )


def rules(violations):
    return [v.rule for v in violations]


def test_valid_plan_has_no_violations():
    reqs = [req(1), req(2)]
    tasks = [task(1, ["R1"]), task(2, ["R2"], deps=["T1"], reads=["T1"])]
    assert validate_plan(reqs, tasks, allowed_tools=TOOLS) == []


def test_completeness_reports_missing_requirement():
    v = validate_plan([req(1), req(2)], [task(1, ["R1"])], allowed_tools=TOOLS)
    assert rules(v) == ["completeness"] and v[0].requirement_ids == ["R2"]


def test_owned_id_must_exist():
    v = validate_plan([req(1)], [task(1, ["R1", "R9"])], allowed_tools=TOOLS)
    assert rules(v) == ["completeness"] and v[0].requirement_ids == ["R9"]


def test_exclusivity_reports_both_tasks():
    v = validate_plan([req(1)], [task(1, ["R1"]), task(2, ["R1"])], allowed_tools=TOOLS)
    assert rules(v) == ["exclusivity"]
    assert v[0].task_ids == ["T1", "T2"] and v[0].requirement_ids == ["R1"]


def test_missing_dependency_and_reads():
    v = validate_plan([req(1)], [task(1, ["R1"], deps=["T7"], reads=["T8"])], allowed_tools=TOOLS)
    assert rules(v) == ["dependency", "dependency"]


def test_self_reference():
    v = validate_plan([req(1)], [task(1, ["R1"], deps=["T1"])], allowed_tools=TOOLS)
    assert "dependency" in rules(v)


def test_cycle_detected():
    tasks = [task(1, ["R1"], deps=["T2"]), task(2, ["R2"], deps=["T1"])]
    v = validate_plan([req(1), req(2)], tasks, allowed_tools=TOOLS)
    assert rules(v) == ["dependency"] and "cycle" in v[0].detail


def test_depth_limit(monkeypatch):
    monkeypatch.setattr(settings, "research_max_dependency_depth", 3)
    tasks = [task(1, ["R1"])] + [task(i, [f"R{i}"], deps=[f"T{i - 1}"]) for i in (2, 3, 4)]
    reqs = [req(i) for i in (1, 2, 3, 4)]
    v = validate_plan(reqs, tasks, allowed_tools=TOOLS)
    assert rules(v) == ["dependency"] and "depth" in v[0].detail
    monkeypatch.setattr(settings, "research_max_dependency_depth", 4)
    assert validate_plan(reqs, tasks, allowed_tools=TOOLS) == []


def test_budget_tool_calls(monkeypatch):
    monkeypatch.setattr(settings, "research_max_tool_calls_per_task", 5)
    v = validate_plan([req(1)], [task(1, ["R1"], calls=6)], allowed_tools=TOOLS)
    assert rules(v) == ["budget"] and v[0].task_ids == ["T1"]


def test_budget_task_count(monkeypatch):
    monkeypatch.setattr(settings, "research_max_tasks", 1)
    v = validate_plan([req(1), req(2)], [task(1, ["R1"]), task(2, ["R2"])], allowed_tools=TOOLS)
    assert rules(v) == ["budget"]


def test_tools_must_be_allowed():
    v = validate_plan([req(1)], [task(1, ["R1"], tools=["search", "shell"])], allowed_tools=TOOLS)
    assert rules(v) == ["tools"] and "shell" in v[0].detail


def test_reports_all_violations():
    v = validate_plan([req(1), req(2)], [task(1, ["R1"], tools=["x"], deps=["T9"])], allowed_tools=TOOLS)
    assert set(rules(v)) == {"completeness", "tools", "dependency"}


def test_ready_tasks_respects_dependencies():
    tasks = [task(1, ["R1"]), task(2, ["R2"], deps=["T1"]), task(3, ["R3"], deps=["T9"])]
    assert [t.task_id for t in ready_tasks(tasks)] == ["T1"]
    tasks[0].status = "complete"
    assert [t.task_id for t in ready_tasks(tasks)] == ["T2"]


def test_ready_tasks_treats_partial_as_done():
    tasks = [task(1, ["R1"], status="partial"), task(2, ["R2"], deps=["T1"])]
    assert [t.task_id for t in ready_tasks(tasks)] == ["T2"]
