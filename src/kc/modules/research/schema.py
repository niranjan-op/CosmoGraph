"""Pydantic contracts for the deep-research orchestrator (plan, sub-agent output, evidence)."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Requirement(_Strict):
    id: str = Field(pattern=r"^R\d+$")
    text: str
    source: Literal["question", "clarification", "user_edit"]


class TaskBudget(_Strict):
    max_tool_calls: int
    max_output_tokens: int


class ResearchTask(_Strict):
    task_id: str = Field(pattern=r"^T\d+$")
    objective: str
    owns: list[str]
    reads: list[str] = []
    depends_on: list[str] = []
    specialty: str
    tools: list[str]
    budget: TaskBudget
    acceptance_criteria: list[str] = Field(min_length=1)
    out_of_scope: list[str] = []
    output_schema: Literal["findings_v1"] = "findings_v1"
    status: Literal["pending", "running", "complete", "partial", "blocked", "failed"] = "pending"


class EvidenceRef(_Strict):
    id: str
    quote: str


class Finding(_Strict):
    claim: str
    requirement: str
    evidence: list[EvidenceRef] = Field(min_length=1)
    confidence: Literal["high", "medium", "low"]
    verified: bool = False


class CriterionResult(_Strict):
    criterion: str
    met: bool
    note: str = ""


class FindingsV1(_Strict):
    task_id: str
    status: Literal["complete", "partial", "blocked", "failed"]
    findings: list[Finding]
    criteria: list[CriterionResult]
    gaps: list[str] = []
    conflicts: list[str] = []
    suggested_followups: list[str] = []


class EvidenceItem(_Strict):
    id: str
    type: Literal["chunk", "node", "url"]
    doc_uuid: str | None = None
    page: int | None = None
    url: str | None = None
    title: str | None = None
    text: str


class PlanViolation(_Strict):
    rule: Literal["completeness", "exclusivity", "dependency", "budget", "tools", "independence", "coverage"]
    detail: str
    task_ids: list[str] = []
    requirement_ids: list[str] = []
