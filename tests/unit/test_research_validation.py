from src.kc.core.config import settings
from src.kc.modules.research.prompts import build_plan_prompt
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


def test_ready_tasks_unblocks_when_upstream_is_blocked_or_failed():
    tasks_blocked = [task(1, ["R1"], status="blocked"), task(2, ["R2"], deps=["T1"])]
    assert [t.task_id for t in ready_tasks(tasks_blocked)] == ["T2"]
    tasks_failed = [task(1, ["R1"], status="failed"), task(2, ["R2"], deps=["T1"])]
    assert [t.task_id for t in ready_tasks(tasks_failed)] == ["T2"]


def test_web_fetch_requires_web_search_or_upstream_web_search_reader():
    web_tools = {"search", "graph_search_tools", "web_search", "web_fetch"}
    # web_fetch alone without web_search or upstream reader -> violation
    v_bad = validate_plan([req(1)], [task(1, ["R1"], tools=["web_fetch"])], allowed_tools=web_tools)
    assert rules(v_bad) == ["tools"] and "web_fetch" in v_bad[0].detail

    # web_fetch paired with web_search -> valid
    assert validate_plan([req(1)], [task(1, ["R1"], tools=["web_search", "web_fetch"])], allowed_tools=web_tools) == []

    # web_fetch reading an upstream task that uses web_search -> valid
    tasks_chain = [
        task(1, ["R1"], tools=["web_search"]),
        task(2, ["R2"], deps=["T1"], reads=["T1"], tools=["web_fetch"]),
    ]
    assert validate_plan([req(1), req(2)], tasks_chain, allowed_tools=web_tools) == []


def test_zero_tool_task_requires_upstream_reads():
    v_bad = validate_plan([req(1)], [task(1, ["R1"], tools=[], calls=0)], allowed_tools=TOOLS)
    assert rules(v_bad) == ["tools"] and "reads" in v_bad[0].detail

    tasks_ok = [
        task(1, ["R1"], tools=["search"], calls=4),
        task(2, ["R2"], deps=["T1"], reads=["T1"], tools=[], calls=0),
    ]
    assert validate_plan([req(1), req(2)], tasks_ok, allowed_tools=TOOLS) == []


def test_plan_prompt_explains_tool_roles():
    prompt = build_plan_prompt(
        question="Generate SRS",
        requirements=[req(1)],
        manifest="- final.pdf",
        allowed_tools=["graph_search_tools", "search", "web_fetch", "web_search"],
        max_tasks=8,
        max_tool_calls_per_task=8,
        max_dependency_depth=3,
        violations=[],
        user_note=None,
    )
    assert "passages" in prompt.lower() or "chunks" in prompt.lower()
    assert "graph_search_tools" in prompt
    assert "web_search" in prompt and "web_fetch" in prompt


def test_dedupe_ownership_keeps_one_owner_preferring_retrieval_tasks():
    from src.kc.modules.research.validation import dedupe_ownership

    tasks = [
        task(1, ["R1", "R2"], tools=[], calls=0, reads=["T2"], deps=["T2"]),  # synthesis task listed first
        task(2, ["R1", "R3"]),
        task(3, ["R3", "R2", "R2"]),
    ]
    out = dedupe_ownership(tasks)
    assert [t.owns for t in out] == [[], ["R1", "R3"], ["R2"]]
    assert "exclusivity" not in rules(validate_plan([req(1), req(2), req(3)], out, allowed_tools=TOOLS))


def test_plan_repair_prompt_shows_previous_plan_and_defines_depth():
    from src.kc.modules.research.schema import PlanViolation

    prev = [task(1, ["R1"]), task(2, ["R1"], deps=["T1"], reads=["T1"])]
    kwargs = {
        "question": "q",
        "requirements": [req(1)],
        "manifest": "- a.pdf",
        "allowed_tools": ["search"],
        "max_tasks": 8,
        "max_tool_calls_per_task": 8,
        "max_dependency_depth": 3,
        "user_note": None,
        "previous_tasks": prev,
    }
    repair = build_plan_prompt(
        violations=[PlanViolation(rule="exclusivity", detail="R1 is owned by multiple tasks")], **kwargs
    )
    assert "Previous plan attempt" in repair
    assert "- T2: owns=['R1'], depends_on=['T1']" in repair
    assert "T1 -> T2 -> T3 is the deepest allowed" in repair
    # First attempt (no violations) never shows a previous plan.
    assert "Previous plan attempt" not in build_plan_prompt(violations=[], **kwargs)


def test_at_most_one_task_without_retrieval_tools():
    """Run c482b49a: T1 searched and T2-T6 (no tools) only rewrote its 22 quotes."""
    reqs = [req(1), req(2), req(3)]
    one_synth = [
        task(1, ["R1"]),
        task(2, ["R2"]),
        task(3, ["R3"], deps=["T1", "T2"], reads=["T1", "T2"], tools=[], calls=0),
    ]
    assert validate_plan(reqs, one_synth, allowed_tools=TOOLS) == []

    rewriters = [
        task(1, ["R1"]),
        task(2, ["R2"], deps=["T1"], reads=["T1"], tools=[], calls=0),
        task(3, ["R3"], deps=["T1"], reads=["T1"], tools=["search"], calls=0),  # tools but no budget
    ]
    violations = [v for v in validate_plan(reqs, rewriters, allowed_tools=TOOLS) if v.rule == "tools"]
    assert len(violations) == 1
    assert violations[0].task_ids == ["T2", "T3"]


def test_report_writer_receives_clarification_answers():
    from src.kc.modules.research.prompts import build_report_writer_prompt

    prompt = build_report_writer_prompt(
        question="Generate an SRS of this project in IEEE format",
        requirements=[req(1)],
        verified_findings=[],
        unmet_requirements=[],
        open_conflicts=[],
        stop_reason="satisfied",
        clarifications=[{"question": "Which IEEE standard?", "answer": "ISO/IEC/IEEE 29148:2018"}],
    )
    assert "A: ISO/IEC/IEEE 29148:2018" in prompt
