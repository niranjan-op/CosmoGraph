"""Deterministic stop/continue decision for the research wave loop (spec 7.8)."""
from dataclasses import dataclass, field
from typing import Literal

from src.kc.core.config import settings
from src.kc.modules.research.schema import (
    Finding,
    FindingsV1,
    Requirement,
    ResearchTask,
)


@dataclass
class StopDecision:
    done: bool
    reason: Literal["satisfied", "no_progress", "max_waves", "budget", "continue"]
    unmet: list[str] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)


def assess(
    requirements: list[Requirement],
    tasks: list[ResearchTask],
    findings: list[Finding],
    *,
    wave: int,
    new_verified_this_wave: int,
    llm_calls_used: int,
    open_conflicts: list[str] | None = None,
    results: dict[str, FindingsV1] | None = None,
) -> StopDecision:
    covered = {f.requirement for f in findings if f.verified}
    unmet = [r.id for r in requirements if r.id not in covered]
    conflicts = list(open_conflicts or [])
    results = results or {}
    completed_reqs = {
        req_id
        for t in tasks
        if t.status == "complete"
        and all(c.met for c in (results[t.task_id].criteria if t.task_id in results else []))
        for req_id in t.owns
    }

    def _superseded(task: ResearchTask) -> bool:
        return bool(task.owns) and all(req_id in completed_reqs for req_id in task.owns)

    has_unresolved_failure = any(
        t.status in ("failed", "blocked") and not _superseded(t)
        for t in tasks
    )
    criteria_met = (not has_unresolved_failure) and all(
        c.met
        for t in tasks
        if t.status in ("complete", "partial")
        and (t.status == "complete" or not _superseded(t))
        and t.task_id in results
        for c in results[t.task_id].criteria
    )

    def stop(reason) -> StopDecision:
        return StopDecision(True, reason, unmet, conflicts)

    if not unmet and criteria_met and not conflicts:
        return stop("satisfied")
    if llm_calls_used >= settings.research_max_llm_calls_per_run:
        return stop("budget")
    if wave >= settings.research_max_waves:
        return stop("max_waves")
    if wave >= 1 and new_verified_this_wave < settings.research_min_new_findings_per_wave:
        return stop("no_progress")
    return StopDecision(False, "continue", unmet, conflicts)
