"""Deterministic plan validation and scheduling over the research schema (spec 7.5)."""
from collections import defaultdict

from src.kc.core.config import settings
from src.kc.modules.research.schema import PlanViolation, Requirement, ResearchTask

_DONE = {"complete", "partial", "blocked", "failed"}


def _has_upstream_web_search(task: ResearchTask, all_tasks: dict[str, ResearchTask]) -> bool:
    """Return True if any task transitively read by `task` includes `web_search`."""
    seen: set[str] = {task.task_id}
    queue = list(task.reads)
    while queue:
        tid = queue.pop(0)
        if tid in seen:
            continue
        seen.add(tid)
        upstream = all_tasks.get(tid)
        if upstream is None:
            continue
        if "web_search" in upstream.tools:
            return True
        queue.extend(upstream.reads)
    return False


def _can_retrieve(t: ResearchTask) -> bool:
    return bool(t.tools) and t.budget.max_tool_calls > 0


def dedupe_ownership(tasks: list[ResearchTask]) -> list[ResearchTask]:
    """Give each requirement exactly one owner so planner slips can't trigger the exclusivity rule.

    Duplicate owners would research the same requirement in parallel and burn the run budget.
    The owner kept is the first task that can retrieve evidence itself (tools plus tool budget),
    else the first owner in plan order; other tasks still keep their objectives and reads.
    """

    owner: dict[str, int] = {}
    for idx, t in enumerate(tasks):
        for rid in t.owns:
            cur = owner.get(rid)
            if cur is None or (_can_retrieve(t) and not _can_retrieve(tasks[cur])):
                owner[rid] = idx
    return [
        t.model_copy(update={"owns": [rid for rid in dict.fromkeys(t.owns) if owner[rid] == idx]})
        for idx, t in enumerate(tasks)
    ]


def validate_plan(
    requirements: list[Requirement],
    tasks: list[ResearchTask],
    *,
    allowed_tools: set[str],
    existing_tasks: dict[str, ResearchTask] | None = None,
) -> list[PlanViolation]:
    """Return every rule violation in the plan (empty list means valid)."""
    out: list[PlanViolation] = []
    req_ids = {r.id for r in requirements}
    task_ids = {t.task_id for t in tasks}
    all_tasks: dict[str, ResearchTask] = {**(existing_tasks or {}), **{t.task_id: t for t in tasks}}
    all_task_ids = set(all_tasks)

    owners: dict[str, list[str]] = defaultdict(list)
    for t in tasks:
        for rid in t.owns:
            owners[rid].append(t.task_id)

    unknown = sorted(set(owners) - req_ids)
    if unknown:
        out.append(PlanViolation(
            rule="completeness", detail=f"Tasks own unknown requirements: {unknown}",
            task_ids=sorted({tid for r in unknown for tid in owners[r]}), requirement_ids=unknown))
    missing = sorted(req_ids - set(owners))
    if missing:
        out.append(PlanViolation(
            rule="completeness", detail=f"Requirements owned by no task: {missing}", requirement_ids=missing))
    for rid in sorted(r for r in req_ids if len(owners[r]) > 1):
        out.append(PlanViolation(
            rule="exclusivity", detail=f"{rid} is owned by multiple tasks: {owners[rid]}",
            task_ids=owners[rid], requirement_ids=[rid]))

    for t in tasks:
        for dep in t.depends_on:
            if dep == t.task_id:
                out.append(PlanViolation(
                    rule="dependency", detail=f"{t.task_id} depends on itself", task_ids=[t.task_id]))
            elif dep not in all_task_ids:
                out.append(PlanViolation(
                    rule="dependency", detail=f"{t.task_id} depends on unknown task {dep}", task_ids=[t.task_id]))
        for ref in t.reads:
            if ref not in all_task_ids:
                out.append(PlanViolation(
                    rule="dependency", detail=f"{t.task_id} reads unknown task {ref}", task_ids=[t.task_id]))
    out.extend(_graph_violations(tasks, task_ids))

    if len(tasks) > settings.research_max_tasks:
        out.append(PlanViolation(
            rule="budget", detail=f"{len(tasks)} tasks exceeds the limit of {settings.research_max_tasks}"))
    for t in tasks:
        if t.budget.max_tool_calls > settings.research_max_tool_calls_per_task:
            out.append(PlanViolation(
                rule="budget", task_ids=[t.task_id],
                detail=f"{t.task_id} max_tool_calls {t.budget.max_tool_calls} exceeds "
                       f"{settings.research_max_tool_calls_per_task}"))
        bad = sorted(set(t.tools) - allowed_tools)
        if bad:
            out.append(PlanViolation(
                rule="tools", task_ids=[t.task_id], detail=f"{t.task_id} uses disallowed tools: {bad}"))
        if "web_fetch" in t.tools and "web_search" not in t.tools and not _has_upstream_web_search(t, all_tasks):
            out.append(PlanViolation(
                rule="tools", task_ids=[t.task_id],
                detail=f"{t.task_id} uses 'web_fetch' without 'web_search' or an upstream read task with 'web_search'"))
        if (not t.tools or t.budget.max_tool_calls <= 0) and not t.reads:
            out.append(PlanViolation(
                rule="tools", task_ids=[t.task_id],
                detail=f"{t.task_id} has no retrieval tools and empty reads; assign tools or upstream reads"))

    # One searcher feeding several tool-less "rewrite" tasks starves the run of evidence; the
    # orchestrator already has a dedicated report writer, so at most one synthesis task is allowed.
    no_tool = [t.task_id for t in tasks if not _can_retrieve(t)]
    if len(no_tool) > 1:
        out.append(PlanViolation(
            rule="tools", task_ids=no_tool,
            detail=f"{len(no_tool)} tasks have no retrieval tools ({', '.join(no_tool)}); at most 1 synthesis "
                   "task is allowed. Give the others `search` and their own slice of the sources."))
    return out


def _graph_violations(tasks: list[ResearchTask], task_ids: set[str]) -> list[PlanViolation]:
    """Cycle and depth check over depends_on edges (unknown ids and self-edges are ignored)."""
    deps = {t.task_id: [d for d in t.depends_on if d in task_ids and d != t.task_id] for t in tasks}
    state: dict[str, int] = {}  # 1 = on stack, 2 = done
    depth: dict[str, int] = {}
    cycle: list[str] = []

    def visit(n: str, path: list[str]) -> int:
        if state.get(n) == 2:
            return depth[n]
        if state.get(n) == 1:
            if not cycle:
                cycle.extend(path[path.index(n):] + [n])
            return 0
        state[n] = 1
        d = 1 + max((visit(m, path + [n]) for m in deps[n]), default=0)
        state[n] = 2
        depth[n] = d
        return d

    for n in deps:
        visit(n, [])
    if cycle:
        return [PlanViolation(
            rule="dependency", detail=f"Dependency cycle: {' -> '.join(cycle)}", task_ids=sorted(set(cycle)))]
    longest = max(depth.values(), default=0)
    if longest > settings.research_max_dependency_depth:
        return [PlanViolation(
            rule="dependency",
            detail=f"Dependency depth {longest} exceeds the limit of {settings.research_max_dependency_depth}")]
    return []


def ready_tasks(tasks: list[ResearchTask]) -> list[ResearchTask]:
    """Pending tasks whose dependencies all exist and are complete/partial."""
    status = {t.task_id: t.status for t in tasks}
    return [t for t in tasks if t.status == "pending" and all(status.get(d) in _DONE for d in t.depends_on)]
