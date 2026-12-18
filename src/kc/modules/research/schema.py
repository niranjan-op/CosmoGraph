"""Pydantic contracts for the deep-research orchestrator (plan, sub-agent output, evidence)."""
from __future__ import annotations

import json
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

_BULLET_PREFIX_RE = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+")
_REQ_ID_PREFIX_RE = re.compile(r"^\s*\[?\s*(R\d+)\b", re.IGNORECASE)


_LENIENT_JSON = json.JSONDecoder(strict=False)


def _loads_leading_json(s: str) -> Any:
    """Parse the JSON value at the start of `s`, or return None.

    Models often leak tool-call markup after the value (e.g. `]\\n</parameter=findings>`) and put raw
    newlines inside strings; strict `json.loads` rejects both, so only the leading value is decoded
    and control characters are allowed.
    """
    try:
        return _LENIENT_JSON.raw_decode(s)[0]
    except json.JSONDecodeError:
        return None


def _coerce_json_list(value: Any, *, none_as_empty: bool = False) -> Any:
    """Coerce JSON-encoded array strings emitted by OpenRouter/free models into Python lists."""
    if value is None and none_as_empty:
        return []
    if isinstance(value, str):
        s = value.strip()
        if not s or s.lower() in ("none", "null"):
            return []
        if s.startswith("["):
            parsed = _loads_leading_json(s)
            if isinstance(parsed, list):
                return parsed
    return value


def _coerce_str_list(value: Any) -> Any:
    """Coerce None, JSON-encoded string arrays, or bullet-list strings into list[str]."""
    if value is None:
        return []
    if isinstance(value, str):
        s = value.strip()
        if not s or s.lower() in ("none", "null", "[]"):
            return []
        if s.startswith("["):
            parsed = _loads_leading_json(s)
            if isinstance(parsed, list):
                return [str(item).strip() for item in parsed if str(item).strip()]
            return value
        lines = [_BULLET_PREFIX_RE.sub("", line).strip() for line in s.splitlines()]
        return [line for line in lines if line]
    return value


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
    confidence: Literal["high", "medium", "low"] = "medium"
    verified: bool = False

    @field_validator("requirement", mode="before")
    @classmethod
    def _normalize_requirement_id(cls, value: Any) -> Any:
        if isinstance(value, str):
            m = _REQ_ID_PREFIX_RE.match(value)
            if m:
                return m.group(1).upper()
        return value

    @field_validator("evidence", mode="before")
    @classmethod
    def _lenient_evidence(cls, value: Any) -> Any:
        return _coerce_json_list(value)

    @field_validator("confidence", mode="before")
    @classmethod
    def _lenient_confidence(cls, value: Any) -> Any:
        if value is None or (isinstance(value, str) and not value.strip()):
            return "medium"
        if isinstance(value, str):
            return value.strip().lower()
        return value


class CriterionResult(_Strict):
    criterion: str
    met: bool
    note: str = ""

    @field_validator("note", mode="before")
    @classmethod
    def _lenient_note(cls, value: Any) -> Any:
        return "" if value is None else value


class FindingsV1(_Strict):
    task_id: str
    status: Literal["complete", "partial", "blocked", "failed"]
    findings: list[Finding]
    criteria: list[CriterionResult] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    conflicts: list[str] = Field(default_factory=list)
    suggested_followups: list[str] = Field(default_factory=list)

    @field_validator("findings", mode="before")
    @classmethod
    def _lenient_findings(cls, value: Any) -> Any:
        return _coerce_json_list(value)

    @field_validator("criteria", mode="before")
    @classmethod
    def _lenient_criteria(cls, value: Any) -> Any:
        return _coerce_json_list(value, none_as_empty=True)

    @field_validator("gaps", "conflicts", "suggested_followups", mode="before")
    @classmethod
    def _lenient_str_lists(cls, value: Any) -> Any:
        return _coerce_str_list(value)


class EvidenceItem(_Strict):
    id: str
    type: Literal["chunk", "node", "url", "user"]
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
