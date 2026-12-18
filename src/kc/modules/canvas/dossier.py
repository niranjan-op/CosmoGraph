"""Hidden Agile Discovery Dossier persisted in `canvas_sessions.state_json`."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from src.kc.modules.canvas.schemas import (
    FeatureItem,
    maybe_parse_json_list,
    slug_semantic_id,
)

DimensionStatus = Literal["unknown", "partial", "agreed"]
StoryPriority = Literal["mvp_now", "next_sprint", "later", "dropped"]
StoryStatus = Literal["open", "agreed", "deferred", "rejected"]

DEFAULT_DIMENSIONS: dict[str, DimensionStatus] = {
    # Inception track
    "problem_and_personas": "unknown",
    "walking_skeleton_flow": "unknown",
    "mvp_scope_and_slicing": "unknown",
    "edge_cases_and_rules": "unknown",
    # System Design track (captured non-linearly whenever mentioned)
    "budget_and_constraints": "unknown",
    "scale_and_reliability": "unknown",
    "stack_and_hosting": "unknown",
    "data_and_auth": "unknown",
    "ui_ux_direction": "unknown",
}

_VALID_DIM_STATUS = {"unknown", "partial", "agreed"}
_VALID_PRIORITIES = {"mvp_now", "next_sprint", "later", "dropped"}
_VALID_STORY_STATUS = {"open", "agreed", "deferred", "rejected"}
_STATUS_RANK = {"unknown": 0, "partial": 1, "agreed": 2}


class PersonaRecord(BaseModel):
    id: str = Field(..., min_length=1, max_length=64)
    name: str = Field(..., min_length=1, max_length=100)
    goal: str = Field(default="", max_length=240)
    pain_point: str = Field(default="", max_length=240)

    @model_validator(mode="before")
    @classmethod
    def _coerce(cls, data: Any) -> Any:
        if isinstance(data, str):
            raw = data.strip()
            return {"id": slug_semantic_id(raw, "persona"), "name": raw[:100]}
        if isinstance(data, dict):
            d = dict(data)
            name = str(d.get("name") or d.get("role") or d.get("title") or "User").strip()
            d["id"] = slug_semantic_id(str(d.get("id") or name), "persona")
            d["name"] = name[:100]
            d["goal"] = str(d.get("goal") or "")[:240]
            d["pain_point"] = str(d.get("pain_point") or "")[:240]
            return d
        return data


class AgileStory(BaseModel):
    id: str = Field(..., min_length=1, max_length=64)
    epic: str = Field(default="Core", max_length=80)
    title: str = Field(..., min_length=1, max_length=140)
    description: str = Field(default="", max_length=400)
    priority: StoryPriority = "mvp_now"
    status: StoryStatus = "open"
    acceptance_criteria: list[str] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _coerce(cls, data: Any) -> Any:
        if isinstance(data, str):
            raw = data.strip()
            return {"id": slug_semantic_id(raw, "story"), "title": raw[:140]}
        if isinstance(data, dict):
            d = dict(data)
            title = str(d.get("title") or d.get("name") or d.get("label") or "Story").strip()
            d["id"] = slug_semantic_id(str(d.get("id") or title), "story")
            d["epic"] = str(d.get("epic") or "Core")[:80]
            d["title"] = title[:140]
            d["description"] = str(d.get("description") or "")[:400]
            prio = str(d.get("priority") or "mvp_now").strip().lower()
            d["priority"] = prio if prio in _VALID_PRIORITIES else "mvp_now"
            st = str(d.get("status") or "open").strip().lower()
            d["status"] = st if st in _VALID_STORY_STATUS else "open"
            ac = maybe_parse_json_list(d.get("acceptance_criteria") or [])
            d["acceptance_criteria"] = [str(item)[:200] for item in (ac or []) if str(item).strip()][:6]
            return d
        return data


class DiscoveryGap(BaseModel):
    id: str = Field(..., min_length=1, max_length=64)
    dimension: str = Field(default="walking_skeleton_flow", max_length=64)
    question_intent: str = Field(..., min_length=1, max_length=240)
    priority: Literal["high", "medium", "low"] = "medium"
    rationale: str = Field(default="", max_length=240)

    @model_validator(mode="before")
    @classmethod
    def _coerce(cls, data: Any) -> Any:
        if isinstance(data, str):
            raw = data.strip()
            return {
                "id": slug_semantic_id(raw[:36], "gap"),
                "question_intent": raw[:240],
            }
        if isinstance(data, dict):
            d = dict(data)
            intent = str(d.get("question_intent") or d.get("question") or d.get("summary") or "Clarify scope").strip()
            d["id"] = slug_semantic_id(str(d.get("id") or intent[:36]), "gap")
            d["dimension"] = str(d.get("dimension") or "walking_skeleton_flow")[:64]
            d["question_intent"] = intent[:240]
            prio = str(d.get("priority") or "medium").strip().lower()
            d["priority"] = prio if prio in {"high", "medium", "low"} else "medium"
            d["rationale"] = str(d.get("rationale") or "")[:240]
            return d
        return data


class PivotRecord(BaseModel):
    summary: str = Field(..., min_length=1, max_length=240)
    replaced_choice: str = Field(default="", max_length=160)
    new_direction: str = Field(default="", max_length=160)
    turn_index: int = 0


class AgileDiscoveryDossier(BaseModel):
    original_user_prompt: str = Field(default="", max_length=2000)
    vision: str = Field(default="", max_length=600)
    personas: list[PersonaRecord] = Field(default_factory=list)
    walking_skeleton_summary: str = Field(default="", max_length=600)
    stories: list[AgileStory] = Field(default_factory=list)
    dimensions: dict[str, DimensionStatus] = Field(default_factory=lambda: dict(DEFAULT_DIMENSIONS))
    constraints_notes: list[str] = Field(default_factory=list)
    open_gaps: list[DiscoveryGap] = Field(default_factory=list)
    pivots: list[PivotRecord] = Field(default_factory=list)
    turn_count: int = 0

    @model_validator(mode="after")
    def _ensure_all_dimensions(self) -> AgileDiscoveryDossier:
        merged = dict(DEFAULT_DIMENSIONS)
        for k, v in (self.dimensions or {}).items():
            if k in merged and v in _VALID_DIM_STATUS:
                merged[k] = v
        self.dimensions = merged
        return self


class AnalystDossierPatch(BaseModel):
    """Structured delta produced by Wave 1 (`agile_analyst`)."""

    vision: str | None = None
    walking_skeleton_summary: str | None = None
    upsert_personas: list[PersonaRecord] = Field(default_factory=list)
    upsert_stories: list[AgileStory] = Field(default_factory=list)
    dimension_updates: dict[str, str] = Field(default_factory=dict)
    add_constraints: list[str] = Field(default_factory=list)
    open_gaps: list[DiscoveryGap] = Field(default_factory=list)
    pivot_detected: bool = False
    pivot_summary: str = ""
    replaced_choice: str = ""
    new_direction: str = ""

    @model_validator(mode="before")
    @classmethod
    def _coerce(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return {}
        d = dict(data)
        for key in ("upsert_personas", "upsert_stories", "add_constraints", "open_gaps"):
            if key in d:
                d[key] = maybe_parse_json_list(d[key]) or []
        if "add_constraints" in d:
            d["add_constraints"] = [str(c).strip()[:240] for c in d["add_constraints"] if str(c).strip()]
        if not isinstance(d.get("dimension_updates"), dict):
            d["dimension_updates"] = {}
        d["pivot_detected"] = bool(d.get("pivot_detected", False))
        d["pivot_summary"] = str(d.get("pivot_summary") or "")[:240]
        d["replaced_choice"] = str(d.get("replaced_choice") or "")[:160]
        d["new_direction"] = str(d.get("new_direction") or "")[:160]
        if d.get("vision") is not None:
            d["vision"] = str(d["vision"]).strip()[:600] or None
        if d.get("walking_skeleton_summary") is not None:
            d["walking_skeleton_summary"] = str(d["walking_skeleton_summary"]).strip()[:600] or None
        return d


def load_dossier_from_state(state: dict[str, Any] | None) -> AgileDiscoveryDossier:
    """Hydrate `AgileDiscoveryDossier` from `canvas_sessions.state_json` with back-compat."""
    raw_state = state or {}
    raw_dossier = raw_state.get("dossier")
    if isinstance(raw_dossier, dict):
        try:
            dossier = AgileDiscoveryDossier.model_validate(raw_dossier)
        except ValueError as exc:
            import logging as _logging

            _logging.getLogger(__name__).warning("Canvas dossier validation error (salvaging valid fields): %s", exc)
            salvaged: dict[str, Any] = {}
            for key in ("original_user_prompt", "vision", "walking_skeleton_summary", "turn_count"):
                if key in raw_dossier:
                    salvaged[key] = raw_dossier[key]
            try:
                dossier = AgileDiscoveryDossier.model_validate(salvaged)
            except ValueError:
                dossier = AgileDiscoveryDossier()
    else:
        dossier = AgileDiscoveryDossier()

    # Backfill stories from legacy `state["features"]` if dossier stories are empty
    if not dossier.stories and isinstance(raw_state.get("features"), list):
        for feat in raw_state["features"]:
            try:
                f_obj = FeatureItem.model_validate(feat)
            except ValueError:
                continue
            dossier.stories.append(
                AgileStory(
                    id=f_obj.id,
                    title=f_obj.title,
                    description=f_obj.description,
                    status=f_obj.status,
                    priority="later" if f_obj.status == "deferred" else ("dropped" if f_obj.status == "rejected" else "mvp_now"),
                )
            )
    return dossier


def apply_analyst_update(
    dossier: AgileDiscoveryDossier,
    patch: AnalystDossierPatch,
    *,
    user_query: str = "",
) -> AgileDiscoveryDossier:
    """Apply an Agile Analyst delta non-linearly to the living Dossier."""
    updated = dossier.model_copy(deep=True)
    updated.turn_count += 1

    if not updated.original_user_prompt and user_query.strip():
        updated.original_user_prompt = user_query.strip()[:2000]

    if patch.vision:
        updated.vision = patch.vision
    if patch.walking_skeleton_summary:
        updated.walking_skeleton_summary = patch.walking_skeleton_summary

    personas_by_id = {p.id: p for p in updated.personas}
    for persona in patch.upsert_personas:
        personas_by_id[persona.id] = persona
    updated.personas = list(personas_by_id.values())[-10:]

    stories_by_id = {s.id: s for s in updated.stories}
    for story in patch.upsert_stories:
        stories_by_id[story.id] = story
    updated.stories = list(stories_by_id.values())[-40:]

    for dim_key, dim_val in patch.dimension_updates.items():
        clean_val = str(dim_val).strip().lower()
        if dim_key in updated.dimensions and clean_val in _VALID_DIM_STATUS:
            updated.dimensions[dim_key] = clean_val  # type: ignore[assignment]

    existing_constraints = {c.lower() for c in updated.constraints_notes}
    for note in patch.add_constraints:
        if note.lower() not in existing_constraints:
            updated.constraints_notes.append(note)
            existing_constraints.add(note.lower())
    updated.constraints_notes = updated.constraints_notes[-20:]

    if patch.open_gaps:
        # Rank high -> medium -> low
        prio_order = {"high": 0, "medium": 1, "low": 2}
        ranked = sorted(patch.open_gaps, key=lambda g: prio_order.get(g.priority, 1))
        updated.open_gaps = ranked[:6]

    if patch.pivot_detected and patch.pivot_summary:
        updated.pivots.append(
            PivotRecord(
                summary=patch.pivot_summary,
                replaced_choice=patch.replaced_choice,
                new_direction=patch.new_direction,
                turn_index=updated.turn_count,
            )
        )
        updated.pivots = updated.pivots[-12:]

    return updated


def project_dossier_to_features(dossier: AgileDiscoveryDossier) -> list[dict[str, Any]]:
    """Project Agile stories back into the flat `features` checklist shape used by the UI."""
    projected: list[dict[str, Any]] = []
    for story in dossier.stories:
        status = story.status
        if story.priority == "later" and status == "open":
            status = "deferred"
        elif story.priority == "dropped":
            status = "rejected"
        prefix = f"[{story.epic}] " if story.epic and story.epic.lower() != "core" else ""
        desc = story.description or ("; ".join(story.acceptance_criteria[:2]) if story.acceptance_criteria else "")
        projected.append(
            FeatureItem(
                id=story.id,
                title=f"{prefix}{story.title}"[:140],
                description=desc[:400],
                status=status,
            ).model_dump()
        )
    return projected
