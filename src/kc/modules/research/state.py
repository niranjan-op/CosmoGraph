"""Shared LangGraph state and non-persisted runtime context for deep research (spec §7.2)."""
from __future__ import annotations

import operator
from dataclasses import dataclass
from typing import Annotated, Any, Literal, TypedDict

from sqlalchemy.ext.asyncio import AsyncSession

from src.kc.core.models import SetName, Tier
from src.kc.modules.research.evidence import merge_ledger
from src.kc.modules.research.schema import (
    EvidenceItem,
    Finding,
    FindingsV1,
    PlanViolation,
    Requirement,
    ResearchTask,
)

_REPLACE_SENTINEL = "__replace__"


def merge_by_key(left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any]:
    """Keyed merge reducer for `tasks` and `results` so parallel sub-agents write only their own slot.

    When `right` carries `_REPLACE_SENTINEL: True` (used on replanning), replaces `left` completely
    and strips the sentinel so stale tasks from an earlier plan never linger.
    """
    if right.get(_REPLACE_SENTINEL):
        return {k: v for k, v in right.items() if k != _REPLACE_SENTINEL}
    return {**left, **right}


def replace_map(mapping: dict[str, Any]) -> dict[str, Any]:
    """Wrap a dict update for `merge_by_key` so the reducer replaces the prior map completely."""
    return {_REPLACE_SENTINEL: True, **mapping}


def _keep_latest(_left: Any, right: Any) -> Any:
    """Last-write-wins reducer for optional flags that parallel sub-agents may set in one superstep."""
    return right


class ResearchState(TypedDict, total=False):
    """Checkpointed orchestrator state: plain data only, never secrets or model objects."""

    question: str
    clarifying_questions: list[str]
    clarifications: list[dict[str, Any]]
    requirements: list[Requirement]
    tasks: Annotated[dict[str, ResearchTask], merge_by_key]
    results: Annotated[dict[str, FindingsV1], merge_by_key]
    findings: Annotated[list[Finding], operator.add]
    ledger: Annotated[dict[str, EvidenceItem], merge_ledger]
    violations: list[PlanViolation]
    repair_round: int
    wave: int
    wave_baseline_verified: int
    open_conflicts: list[str]
    reconciled_conflict_keys: list[str]
    conflicts_asked_keys: list[str]
    conflict_resolutions: list[dict[str, str]]
    source_priority: str | None
    cap_hit: Annotated[dict[str, Any] | None, _keep_latest]
    llm_calls: Annotated[int, operator.add]
    stop_reason: str | None
    draft_report: dict[str, Any] | None
    report: dict[str, Any] | None
    user_note: str | None


@dataclass
class ResearchContext:
    """Per-invocation runtime context passed via LangGraph `context=...`; never persisted."""

    run_uuid: str
    project_uuid: str
    user_uuid: str
    convo_uuid: str | None
    mode: Literal["managed", "byok"]
    model_set: SetName
    tier_map: dict[Tier, str]
    byok_model: str | None
    byok_api_key: str | None
    base_url: str | None
    serp_api_key: str | None
    web_enabled: bool
    source_scope: list[str]
    excluded_docs: list[str]
    docs_meta: dict[str, dict[str, Any]]
    session: AsyncSession | None = None
    meter_global: bool = False
    workspace_manifest: str | None = None
